"""Illustrated terrain art for Render Studio.

Painted land cover, hand-drawn mountains and hills, forests of tree stamps
and mountain mist, drawn from the saved fields the way an illustrator reads a
physical map. Everything here is decoration: a tree stamp stands where the
saved canopy is dense and a mountain glyph where the saved elevation rises
above its surroundings, but nothing is written back and no glyph changes a
measured value.

Placement, stamp shapes and paint mottling are computed in absolute sheet
space from the world's own seed, so every tile of a sheet agrees with its
neighbours and a small preview shows the composition the full sheet carries.
The stamps are original procedural artwork; no third-party assets are used.
"""
from __future__ import annotations

import functools
import json
import math
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

from .biomes import BIOME_INDEX, BIOMES, GENERATED_BIOMES

# ---------------------------------------------------------------------------
# Tunables
# ---------------------------------------------------------------------------

#: Stamps are drawn at this multiple of their final size and reduced with a
#: Lanczos filter, which is what gives ink lines and snow caps smooth edges.
SUPERSAMPLE = 3

#: Sheet widths per tree height and per mountain width at style size 1. Both
#: are fractions of the sheet, so a 1K preview and a 16K export carry the same
#: forests and ranges, only larger.
TREE_HEIGHT_DIVISOR = 330.0
MOUNTAIN_WIDTH_DIVISOR = 66.0

#: Candidate lattice columns across the sheet at size 1 and density 1.
TREE_COLUMNS = 330
RELIEF_COLUMNS = 150

#: A watercolour's soft washes swallow stamps drawn at the usual fraction of
#: a whole-world sheet: its trees read as specks and its ranges as grit. On a
#: whole-world watercolour sheet they are drawn this much larger (and, since
#: the lattice spacing follows the size, that much fewer), so they read.
WATERCOLOUR_WHOLE_SHEET_SCALE = {"forests": 1.8, "mountains": 1.35}

#: Smallest stamp worth drawing, in pixels.
MIN_TREE_PX = 3
MIN_RELIEF_PX = 6

VARIANTS = 4
TREE_KINDS = ("pine", "broadleaf", "tropical", "dead", "marsh")
RELIEF_KINDS = ("mountain", "hill", "volcano")
SNOW_LEVELS = 4

#: Ice floes and salt polygons: cell size of the crack network, in simulation
#: cells, and the crack width as a fraction of that cell.
CRACK_CELL = 4.0
CRACK_WIDTH = 0.1

#: Dune ridges across the sheet height, so a 1K preview and a 16K export
#: ripple the same deserts.
DUNE_ROWS = 260.0
#: Over a dune field (world/dune_fields): the chance a lattice point carries
#: a painted dune, and the gap between crest rows in dune widths.
ERG_DUNE_CHANCE = 0.45
DUNE_ROW_SPACING = 0.8
#: Along a coastal dune belt: painted dunes stand on the shore this many dune
#: widths apart, a stretch carries one at this chance, and they are this much
#: smaller than a sand sea's, foredunes being low.
COASTAL_DUNE_SPACING = 0.6
COASTAL_DUNE_CHANCE = 0.85
COASTAL_DUNE_SIZE = 0.9
#: Fixed ridge directions the painted crests are cross-faded between.
CREST_DIRECTIONS = 8

#: Tectonic boundary codes that carry volcanoes (see tectonics.py).
VOLCANIC_BOUNDARIES = (2, 3)

#: Bounds on a stamp cache so a 16K sheet with a low size factor cannot hold
#: thousands of large sprites at once.
STAMP_CACHE_LIMIT = 1200

# Noise streams, distinct from the sub-cell detail field's stream 0.
MOTTLE_STREAM = 41
CLOUD_STREAM = 42
CRACK_STREAM = 43
STREAK_STREAM = 44
TREE_STREAM = 101
RELIEF_STREAM = 202
STAMP_STREAM = 303
COAST_DUNE_STREAM = 304

_PAINT = {
    "ocean": (70, 150, 150), "shelf": (70, 150, 150), "reef": (70, 150, 150),
    "lake": (98, 150, 108), "salt_pan": (224, 218, 198),
    "ice_cap": (241, 245, 246), "polar_desert": (214, 218, 214),
    "tundra": (168, 176, 140), "alpine": (160, 164, 150),
    "taiga": (74, 120, 72), "cold_steppe": (160, 166, 96), "cold_desert": (190, 178, 134),
    "temperate_forest": (94, 152, 66), "temperate_rain": (68, 130, 68),
    "temperate_grass": (148, 182, 82), "mediterranean": (140, 162, 74),
    "hot_desert": (218, 198, 134), "semi_arid": (186, 180, 102), "savanna": (172, 178, 86),
    "monsoon_forest": (112, 162, 72), "tropical_rain": (62, 134, 60),
    "marsh": (106, 148, 106), "mangrove": (90, 136, 98),
    "swamp": (76, 124, 88), "bog": (146, 134, 118), "salt_marsh": (132, 164, 142),
    "sand_dunes": (224, 193, 123),
    "tall_grass_prairie": (136, 176, 76), "short_grass_prairie": (182, 182, 112),
    "flooded_grassland": (114, 160, 128), "montane_grassland": (144, 166, 118),
    "built_ground": (160, 152, 140),
}
PAINT_COLORS = np.array([_PAINT.get(key, rgb) for key, _, rgb in GENERATED_BIOMES], dtype=np.float64)

#: Height, in metres, above which a biome's peaks carry permanent snow. The
#: painted snow and the stamps' snow caps read this so they agree.
_SNOWLINE = {
    "ice_cap": 0.0, "polar_desert": 300.0, "tundra": 700.0, "alpine": 900.0,
    "taiga": 1500.0, "cold_steppe": 1900.0, "cold_desert": 2200.0,
    "temperate_forest": 2400.0, "temperate_rain": 2200.0, "temperate_grass": 2500.0,
    "mediterranean": 2800.0, "hot_desert": 3600.0, "semi_arid": 3300.0, "savanna": 3800.0,
    "monsoon_forest": 3800.0, "tropical_rain": 4000.0, "marsh": 2600.0, "mangrove": 4000.0,
    "swamp": 3400.0, "bog": 1500.0, "salt_marsh": 2400.0,
    "tall_grass_prairie": 2500.0, "short_grass_prairie": 2500.0,
    "flooded_grassland": 2600.0, "montane_grassland": 2600.0,
}
SNOWLINE_M = np.array([_SNOWLINE.get(key, 2600.0) for key, _, _ in GENERATED_BIOMES], dtype=np.float64)

_TREE_KIND = {
    "taiga": 0, "alpine": 0, "tundra": 0, "polar_desert": 0, "cold_desert": 0, "cold_steppe": 0,
    "temperate_forest": 1, "temperate_grass": 1, "mediterranean": 1, "marsh": 1, "semi_arid": 1,
    "swamp": 1, "bog": 0, "salt_marsh": 1,
    "tall_grass_prairie": 1, "short_grass_prairie": 1,
    "flooded_grassland": 1, "montane_grassland": 0,
    "temperate_rain": 1, "lake": 1, "salt_pan": 1,
    "tropical_rain": 2, "monsoon_forest": 2, "mangrove": 2, "savanna": 2, "hot_desert": 2,
}
TREE_KIND_BY_BIOME = np.array([_TREE_KIND.get(key, 1) for key, _, _ in GENERATED_BIOMES], dtype=np.int64)
#: Biomes whose forests mix conifers into the broadleaf canopy.
_MIXED = np.zeros(len(BIOMES), dtype=bool)
for _key in ("temperate_forest", "temperate_rain", "marsh", "swamp", "mediterranean"):
    _MIXED[BIOME_INDEX[_key]] = True
#: Biomes that never carry trees regardless of a stray canopy value.
_TREELESS = np.zeros(len(BIOMES), dtype=bool)
for _key in ("ocean", "shelf", "reef", "ice_cap", "salt_marsh", "sand_dunes", "built_ground"):
    _TREELESS[BIOME_INDEX[_key]] = True


def _biome_set(*keys):
    mask = np.zeros(len(BIOMES), dtype=bool)
    for key in keys:
        mask[BIOME_INDEX[key]] = True
    return mask


#: Dry country where a rare dead tree stands; sand seas that ripple; grass
#: that streaks; wetlands that carry reed tufts.
_DRY = _biome_set("hot_desert", "cold_desert", "semi_arid", "cold_steppe", "tundra", "polar_desert", "salt_pan", "sand_dunes")
_DUNES = _biome_set("hot_desert", "cold_desert", "sand_dunes")
_SCRUB = _biome_set("semi_arid")
_GRASS = _biome_set("temperate_grass", "savanna", "cold_steppe", "tundra", "semi_arid",
                    "tall_grass_prairie", "short_grass_prairie", "flooded_grassland", "montane_grassland")
_MARSH = _biome_set("marsh", "mangrove", "swamp", "bog", "salt_marsh")
_SWAMPY = _biome_set("swamp", "mangrove")
_REEF = BIOME_INDEX["reef"]
_SALT = BIOME_INDEX["salt_pan"]

#: What an author's map symbol asks of the painted ground: a tree kind
#: (0 pine, 1 broadleaf, 2 tropical), or the texture its stamps carry.
_SYMBOL_TREE = {"conifer": 0, "broadleaf": 1, "palm": 2}
_SYMBOL_TEXTURE = {"grass": "_GRASS", "reed": "_MARSH", "dune": "_DUNES", "shrub": "_SCRUB"}
_TEXTURE_TABLES = ("_DRY", "_DUNES", "_SCRUB", "_GRASS", "_MARSH", "_SWAMPY", "_MIXED")


#: The per-biome tables an author's biome fills its slot of. Each name is a
#: view of the table for the world at work (world/custom_biomes.py), the
#: generated table's being these very arrays.
_FOLLOWED = ("PAINT_COLORS", "SNOWLINE_M", "TREE_KIND_BY_BIOME", "_TREELESS") + _TEXTURE_TABLES
_GENERATED_TABLES = {name: globals()[name] for name in _FOLLOWED}
for _array in _GENERATED_TABLES.values():
    _array.flags.writeable = False


def _follow_custom_biomes(table) -> Dict[str, np.ndarray]:
    """A world's per-biome tables: an author's biome paints in its own
    colour and otherwise draws as the biome it behaves like, unless its map
    symbol asks for its own trees or texture (world/custom_biomes.py)."""
    if not table.specs:
        return _GENERATED_TABLES
    from .custom_biomes import slot_ids
    tables = {name: array.copy() for name, array in _GENERATED_TABLES.items()}
    for index in slot_ids():
        host = int(table.hosts[index])
        spec = table.spec_for(index)
        tables["PAINT_COLORS"][index] = table.colors[index] if spec else tables["PAINT_COLORS"][host]
        for name in _FOLLOWED[1:]:
            tables[name][index] = tables[name][host]
        symbol = (spec or {}).get("symbol", "none")
        if symbol in _SYMBOL_TREE:
            tables["TREE_KIND_BY_BIOME"][index] = _SYMBOL_TREE[symbol]
            tables["_TREELESS"][index] = False
        elif symbol in ("rock", "snow"):
            tables["_TREELESS"][index] = True
        if symbol in _SYMBOL_TEXTURE:
            tables[_SYMBOL_TEXTURE[symbol]][index] = True
    for array in tables.values():
        array.flags.writeable = False
    return tables


def _followed(name):
    from .custom_biomes import table_array
    return table_array(lambda table: table.derived("map_illustration", _follow_custom_biomes)[name])


PAINT_COLORS = _followed("PAINT_COLORS")
SNOWLINE_M = _followed("SNOWLINE_M")
TREE_KIND_BY_BIOME = _followed("TREE_KIND_BY_BIOME")
_TREELESS = _followed("_TREELESS")
_DRY = _followed("_DRY")
_DUNES = _followed("_DUNES")
_SCRUB = _followed("_SCRUB")
_GRASS = _followed("_GRASS")
_MARSH = _followed("_MARSH")
_SWAMPY = _followed("_SWAMPY")
_MIXED = _followed("_MIXED")

#: Fantasy region codes from fantasy.py: 0 is none, then the FANTASY_TYPES order.
FANTASY_FIRELANDS = 6
FANTASY_ASHLAND = 2
FANTASY_BLIGHT = (1, 2, 7)
#: Under an ice cap the sheet is painted white; only dramatic relief gets a peak.
_ICE_CAP = BIOME_INDEX["ice_cap"]

TREE_PALETTES = {
    # fill, lit, ink, trunk
    "pine": ((62, 108, 58), (98, 146, 78), (30, 58, 34), (78, 58, 40)),
    "broadleaf": ((92, 148, 62), (138, 186, 84), (38, 72, 36), (92, 66, 44)),
    "tropical": ((120, 168, 66), (166, 204, 92), (48, 84, 36), (104, 78, 50)),
    "dead": ((124, 110, 94), (150, 136, 118), (62, 50, 42), (96, 82, 68)),
    "marsh": ((110, 146, 72), (146, 176, 92), (58, 84, 46), (80, 150, 150)),
}
VOLCANO_LIT = (104, 88, 82)
VOLCANO_SHADE = (54, 46, 44)
VOLCANO_INK = (34, 26, 24)
LAVA = (236, 104, 36)
LAVA_CORE = (255, 196, 84)
SMOKE = (214, 212, 216)
ASH = np.array([108, 100, 96], dtype=np.float64)
EMBER = np.array([150, 70, 48], dtype=np.float64)
CRACK = np.array([150, 178, 196], dtype=np.float64)
REEF = np.array([196, 240, 224], dtype=np.float64)
ROCK_LIT = (178, 186, 174)
ROCK_SHADE = (104, 112, 104)
ROCK_FOOT = (124, 154, 104)
SNOW_LIT = (223, 232, 234)
SNOW_SHADE = (173, 192, 202)
ROCK_INK = (52, 60, 56)
HILL_LIT = (172, 198, 112)
HILL_SHADE = (130, 158, 84)
HILL_INK = (70, 92, 52)
CLOUD = (250, 251, 248)
SEA_ICE = (238, 244, 246)
#: The bare gravel of a braided river's bars, between its threads.
GRAVEL_BAR = (214, 204, 178)
SHORE_GLOW = (176, 242, 236)
WATER_WASH = (222, 250, 246)
FOREST_FLOOR = np.array([52, 96, 44], dtype=np.float64)
UPLAND = np.array([152, 160, 108], dtype=np.float64)
ROCK = np.array([166, 170, 164], dtype=np.float64)
SNOW = np.array([213, 225, 229], dtype=np.float64)

#: The look every colour above was painted for. Under any other look, or the
#: author's own colours by height, the artwork's colours move with the ramps
#: (see `look_colours`), so paint, ink, mountains and forests read as the same
#: map as the land and sea beneath them.
NATIVE_LOOK = "illustrated"
#: Which ramp each colour moves with. Water glows follow the sea's shallows;
#: sea ice and mist follow the land's snow. Lava keeps its glow in every look:
#: it is a light on the sheet, not a colour of the ground.
_LAND_COLOURS = ("UPLAND", "ROCK", "FOREST_FLOOR", "SNOW", "ASH", "EMBER", "CRACK",
                 "ROCK_LIT", "ROCK_SHADE", "ROCK_FOOT", "SNOW_LIT", "SNOW_SHADE", "ROCK_INK",
                 "HILL_LIT", "HILL_SHADE", "HILL_INK", "VOLCANO_LIT", "VOLCANO_SHADE",
                 "VOLCANO_INK", "SMOKE", "CLOUD", "SEA_ICE", "GRAVEL_BAR")
_SEA_COLOURS = ("WATER_WASH", "SHORE_GLOW", "REEF")
DEFAULT_COLOURS: Dict[str, Any] = {
    **{name.lower(): globals()[name] for name in _LAND_COLOURS + _SEA_COLOURS},
    "paint": PAINT_COLORS, "trees": TREE_PALETTES,
}


def look_colours(plan) -> Dict[str, Any]:
    """The artwork's colours under the sheet's look.

    The native look gets the constants themselves, untouched, so an
    Illustrated realm sheet is the same picture it always was. Any other look
    carries each colour across by how the native ramps became the chosen ones
    (`map_appearance.shift_colors`), stop for stop at the same heights.
    """
    move = look_mover(plan)
    if move is None:
        return DEFAULT_COLOURS
    colours = {name.lower(): move(globals()[name], "land") for name in _LAND_COLOURS}
    colours.update({name.lower(): move(globals()[name], "sea") for name in _SEA_COLOURS})
    colours["paint"] = move(np.asarray(PAINT_COLORS), "land")
    colours["trees"] = {kind: tuple(move(color, "land") for color in palette)
                        for kind, palette in TREE_PALETTES.items()}
    return colours


def look_mover(plan):
    """How a colour painted for the Illustrated look moves to the sheet's look.

    Returns ``move(colour, ramp)``, ``ramp`` being "land" or "sea", or None
    under the Illustrated look itself, where nothing moves. Artwork with
    colours of its own (the painted stamps) moves them with this, so they
    follow the look exactly as the colours above do.
    """
    from .map_appearance import normalise_map_style, ramp, ramp_stops, shift_colors

    style = normalise_map_style(plan.get("map_style"))
    custom = (plan.get("appearance") or {}).get("custom_ramp")
    if style == NATIVE_LOOK and not custom:
        return None
    pairs = {}
    for name, native, chosen in zip(("land", "sea"), ramp_stops(NATIVE_LOOK), ramp_stops(style, custom)):
        heights = np.array([height for height, _ in native], dtype=np.float64)
        pairs[name] = (np.array([color for _, color in native], dtype=np.float64), ramp(heights, chosen))

    def move(value, which):
        moved = np.rint(shift_colors(np.asarray(value, dtype=np.float64), *pairs[which]))
        return moved if isinstance(value, np.ndarray) else tuple(int(v) for v in moved)
    return move


#: The layers whose presence makes a sheet an illustrated one, and the ink
#: the Illustrated realm recipe gives it (world/cartography.py RECIPES), each
#: with the ramp it takes its colour from and whether it is a stroke that
#: must stand off the land. The coast's teal is a colour of the water; the
#: lettering and its halo are drawn over the land.
ARTWORK_LAYERS = frozenset(("paint", "mountains", "forests", "clouds"))
_RECIPE_INK = (("coastline", "color", "sea", True), ("labels", "color", "land", False),
               ("labels", "halo_color", "land", False))
_WATER_INK = ("lake", "river", "river_casing")
#: The least lightness, in OKLab, a coast or river keeps from the lowlands.
_STAND_OFF = 0.12


def _lowland_lightness(stops) -> float:
    """How light a look's lowlands are, in OKLab: where most names and rivers sit."""
    from .map_appearance import _to_oklab
    return float(_to_oklab(np.array([color for _, color in stops[:5]], dtype=np.float64))[:, 0].mean())


@functools.lru_cache(maxsize=32)
def _moved_ink(style: str, custom_key: str) -> Dict[str, Any]:
    """The recipe's ink and the Illustrated look's water, under another look.

    Each colour takes its hue from the chosen look's ramp where the
    Illustrated ramp had the stop nearest it, as saturated against that stop
    as it was against the native one, so the neutral lettering stays neutral
    and the glowing rivers take the chosen look's shallows. Lightness keeps
    how much darker or lighter than the lowlands each was drawn, so dark
    names in a pale halo stay legible on a darker or paler look; a coast or
    river with no room left on that side goes to the other, never onto the
    land's own lightness.
    """
    from PIL import ImageColor
    from .cartography import RECIPES
    from .map_appearance import MAP_STYLES, SHIFT_REACH, _from_oklab, _to_oklab, ramp, ramp_stops

    custom = json.loads(custom_key) if custom_key else None
    native_stops, chosen_stops = ramp_stops(NATIVE_LOOK), ramp_stops(style, custom)
    pairs = {}
    for name, native, chosen in zip(("land", "sea"), native_stops, chosen_stops):
        heights = np.array([height for height, _ in native], dtype=np.float64)
        pairs[name] = (_to_oklab(np.array([color for _, color in native], dtype=np.float64)),
                       _to_oklab(ramp(heights, chosen)))
    native_ground, chosen_ground = _lowland_lightness(native_stops[0]), _lowland_lightness(chosen_stops[0])

    def lightness_of(hex_colour: str) -> float:
        return float(_to_oklab(np.array(ImageColor.getrgb(hex_colour)[:3], dtype=np.float64))[0])

    def move(hex_colour: str, ramp_name: str, stroke: bool, against=None) -> str:
        """``against``: the (native, chosen) lightness it keeps its distance
        from, the lowlands' unless given."""
        native_under, chosen_under = against or (native_ground, chosen_ground)
        lab = _to_oklab(np.array(ImageColor.getrgb(hex_colour)[:3], dtype=np.float64))
        source, target = pairs[ramp_name]
        distance = ((source - lab) ** 2).sum(axis=-1)
        weight = np.exp(-(distance - distance.min()) / (2 * SHIFT_REACH ** 2))
        weight /= weight.sum()
        chroma = float(np.hypot(*lab[1:]))
        ratio = np.clip(chroma / np.maximum(np.hypot(source[:, 1], source[:, 2]), 1e-3), 0.0, 1.5)
        ab = (weight[:, None] * target[:, 1:] * ratio[:, None]).sum(axis=0)
        offset = float(lab[0]) - native_under
        if stroke:
            offset = math.copysign(max(abs(offset), _STAND_OFF), offset)
            if not 0.03 <= chosen_under + offset <= 0.97:
                offset = -offset
        lightness = float(np.clip(chosen_under + offset, 0.0, 1.0))
        rgb = np.rint(np.clip(_from_oklab(np.array([lightness, *ab])), 0, 255))
        return "#" + "".join(f"{int(v):02x}" for v in rgb)

    recipe = next(row for row in RECIPES if row["id"] == NATIVE_LOOK)["appearance"]["layer_styles"]
    ink = {}
    for layer, key, ramp_name, stroke in _RECIPE_INK:
        native = str(recipe[layer][key]).lower()
        ink[(layer, key)] = (native, move(native, ramp_name, stroke))
    # The casing keeps its distance from the river it edges, not the land.
    native_water = {key: MAP_STYLES[NATIVE_LOOK][key] for key in _WATER_INK}
    river = move(native_water["river"], "sea", True)
    casing = move(native_water["river_casing"], "sea", True,
                  against=(lightness_of(native_water["river"]), lightness_of(river)))
    water = {"lake": ImageColor.getrgb(move(native_water["lake"], "sea", True))[:3],
             "river": ImageColor.getrgb(river)[:3], "river_casing": ImageColor.getrgb(casing)[:3]}
    return {"ink": ink, "water": water}


#: A braided river on an illustrated sheet or a hex map: a gravel corridor
#: this many times the river's stroke, with this many threads wandering
#: across it, each this share of the stroke wide.
BRAID_CORRIDOR = 1.8
BRAID_THREADS = 3
BRAID_THREAD_SHARE = 0.45


def braid_threads(corridor_px: np.ndarray, width: float, seed: int,
                  corridor: float = BRAID_CORRIDOR) -> List[np.ndarray]:
    """Threads across a braided corridor (sheet pixels): each swings from bank
    to bank over its own wavelength, crossing the others between the bars,
    and they gather into the one channel at both ends of the stretch."""
    steps = np.hypot(*np.diff(corridor_px, axis=0).T)
    along = np.concatenate([[0.0], np.cumsum(steps)])
    length = float(along[-1])
    if length < 4.0:
        return []
    spacing = max(1.0, width * 0.4)
    s = np.linspace(0.0, length, max(int(length / spacing) + 1, 4))
    x = np.interp(s, along, corridor_px[:, 0])
    y = np.interp(s, along, corridor_px[:, 1])
    tx, ty = np.gradient(x), np.gradient(y)
    norm = np.hypot(tx, ty)
    norm[norm == 0] = 1.0
    nx, ny = -ty / norm, tx / norm
    wave = max(10.0, width * 6.0)
    taper = np.clip(np.minimum(s, length - s) / wave, 0.0, 1.0)
    reach = width * corridor * 0.5 * 0.7
    rng = np.random.default_rng(seed)
    threads = []
    for index in range(BRAID_THREADS):
        phase = rng.uniform(0.0, 2.0 * math.pi)
        wavelength = wave * (0.8 + 0.37 * index) * rng.uniform(0.85, 1.15)
        swing = reach * rng.uniform(0.6, 1.0)
        offset = swing * taper * np.sin(2.0 * math.pi * s / wavelength + phase)
        threads.append(np.column_stack([x + nx * offset, y + ny * offset]))
    return threads


def illustrated_sheet(plan) -> bool:
    """Whether a sheet carries illustrated artwork (any of ARTWORK_LAYERS)."""
    return bool(ARTWORK_LAYERS.intersection((plan or {}).get("layer_ids") or ()))


def _sheet_ink(plan) -> Optional[Dict[str, Any]]:
    """The moved ink for an illustrated sheet under another look; None for the
    Illustrated look itself (the recipe's ink as it is) or a sheet without
    illustrated artwork, whose ink is its recipe's or the author's."""
    from .map_appearance import normalise_map_style
    appearance = plan.get("appearance") or {}
    style = normalise_map_style(plan.get("map_style"))
    custom = appearance.get("custom_ramp")
    if (style == NATIVE_LOOK and not custom) or not ARTWORK_LAYERS.intersection(plan.get("layer_ids") or ()):
        return None
    return _moved_ink(style, json.dumps(custom, sort_keys=True) if custom else "")


def look_ink(plan, layer: str, spec: Dict[str, Any]) -> Dict[str, Any]:
    """A layer's style with the Illustrated recipe's ink carried to the look.

    Only ink the recipe gave is moved: a colour the author chose for
    themselves is theirs under any look. Anything else is ``spec`` itself.
    """
    if not spec or layer not in ("coastline", "labels"):
        return spec
    moved = _sheet_ink(plan)
    if moved is None:
        return spec
    out = spec
    for (ink_layer, key), (native, colour) in moved["ink"].items():
        if ink_layer == layer and str(spec.get(key) or "").lower() == native:
            out = dict(out) if out is spec else out
            out[key] = colour
    return out


def look_water(plan) -> Optional[Dict[str, Tuple[int, int, int]]]:
    """Lake, river and river casing for an illustrated sheet under another
    look: the Illustrated look's own glowing water, carried across like its
    ink. None where the look's own water inks apply."""
    moved = _sheet_ink(plan)
    return dict(moved["water"]) if moved is not None else None


def _colours(window, cache: Dict[str, Any]) -> Dict[str, Any]:
    if "illustration_colours" not in cache:
        cache["illustration_colours"] = look_colours(window.plan)
    return cache["illustration_colours"]


# ---------------------------------------------------------------------------
# Deterministic randomness and grid-level fields
# ---------------------------------------------------------------------------

def _rng(seed: int, *streams: int) -> np.random.Generator:
    return np.random.default_rng([int(seed) & 0xFFFFFFFF, *[int(s) for s in streams]])


def _periodic_noise(seed: int, stream: int, shape: Tuple[int, int],
                    scale: float, octaves: int) -> np.ndarray:
    """Value noise in roughly [-1, 1] that continues across the sheet's seam."""
    from .subcell import value_noise

    rows, columns = shape
    overlap = max(4, int(columns * 0.06))
    raw = value_noise(_rng(seed, stream), (rows, columns + overlap), scale, octaves)
    raw = np.array(raw, dtype=np.float32, copy=True)
    raw /= max(float(raw.std()), 1e-6) * 2.2
    field = raw[:, :columns].copy()
    ramp = np.linspace(0.0, 1.0, overlap, dtype=np.float32)[None, :]
    field[:, :overlap] = ramp * field[:, :overlap] + (1.0 - ramp) * raw[:, columns:columns + overlap]
    return np.clip(field, -1.0, 1.0)


def _block_reduce(field: np.ndarray, k: int, how: str) -> np.ndarray:
    rows, columns = field.shape
    pad_r, pad_c = (-rows) % k, (-columns) % k
    padded = np.pad(field, ((0, pad_r), (0, pad_c)), mode="edge")
    blocks = padded.reshape(padded.shape[0] // k, k, padded.shape[1] // k, k)
    return blocks.min(axis=(1, 3)) if how == "min" else blocks.mean(axis=(1, 3))


def _smooth3(field: np.ndarray) -> np.ndarray:
    """A 3x3 mean, wrapping in longitude and replicating at the poles."""
    padded = np.pad(field, ((1, 1), (0, 0)), mode="edge")
    padded = np.concatenate([padded[:, -1:], padded, padded[:, :1]], axis=1)
    total = np.zeros_like(field, dtype=np.float32)
    for dy in range(3):
        for dx in range(3):
            total += padded[dy:dy + field.shape[0], dx:dx + field.shape[1]]
    return total / 9.0


def _upsample(field: np.ndarray, shape: Tuple[int, int], k: int) -> np.ndarray:
    rows, columns = shape
    image = Image.fromarray(np.asarray(field, dtype=np.float32), mode="F")
    grown = image.resize((field.shape[1] * k, field.shape[0] * k), Image.Resampling.BILINEAR)
    return np.asarray(grown, dtype=np.float32)[:rows, :columns]


def _block_size(columns: int) -> int:
    return max(2, int(columns) // 160)


def local_relief(elevation: np.ndarray) -> np.ndarray:
    """Height of each cell above the smoothed local base level, in metres.

    A peak on a plateau is drawn by how far it stands above its surroundings,
    not by its absolute height, which is how a physical map reads too.
    """
    elevation = np.asarray(elevation, dtype=np.float32)
    k = _block_size(elevation.shape[1])
    base = _smooth3(_block_reduce(elevation, k, "min"))
    return np.maximum(elevation - _upsample(base, elevation.shape, k), 0.0)


def snow_cover(elevation: np.ndarray, biome_id: np.ndarray) -> np.ndarray:
    """Fraction of permanent snow, 0 below a biome's snowline and 1 well above it."""
    biome = np.clip(np.asarray(biome_id, dtype=np.int64), 0, len(BIOMES) - 1)
    line = SNOWLINE_M[biome]
    return np.clip((np.asarray(elevation, dtype=np.float32) - line) / 900.0, 0.0, 1.0).astype(np.float32)


def crack_gap(seed: int, shape: Tuple[int, int], cell: float = CRACK_CELL) -> np.ndarray:
    """Distance between the nearest and second-nearest Worley seeds, in cells.

    Thresholding the gap draws the borders between cells: ice floes on a cap,
    salt polygons on a pan. Seeds sit one per cell of a jittered lattice that
    wraps in longitude, so the network continues across the sheet's seam.
    """
    rows, columns = shape
    across = max(4, int(round(columns / cell)))
    size = columns / across
    down = int(math.ceil(rows / size)) + 2
    rng = _rng(seed, CRACK_STREAM)
    jitter = rng.random((down, across, 2)).astype(np.float32)
    seed_y = (np.arange(down, dtype=np.float32)[:, None] - 1.0 + jitter[..., 0]) * size
    seed_x = (np.arange(across, dtype=np.float32)[None, :] + jitter[..., 1]) * size
    yy = np.arange(rows, dtype=np.float32)[:, None] + 0.5
    xx = np.arange(columns, dtype=np.float32)[None, :] + 0.5
    cell_y = np.floor(yy / size).astype(np.int64) + 1
    cell_x = np.floor(xx / size).astype(np.int64)
    first = np.full((rows, columns), np.inf, dtype=np.float32)
    second = np.full((rows, columns), np.inf, dtype=np.float32)
    for dy in (-1, 0, 1):
        for dx in (-1, 0, 1):
            iy = np.clip(cell_y + dy, 0, down - 1)
            ix = (cell_x + dx) % across
            offset_x = xx - seed_x[iy, ix]
            offset_x -= np.rint(offset_x / columns) * columns
            distance = np.sqrt((yy - seed_y[iy, ix]) ** 2 + offset_x ** 2)
            closer = distance < first
            second = np.where(closer, first, np.minimum(second, distance))
            first = np.where(closer, distance, first)
    return np.asarray(second - first, dtype=np.float32)


def volcanic_ground(source) -> np.ndarray:
    """Where volcanoes belong: arc and subduction seams, hotspot provinces and
    the Firelands and Ashlands of the fantasy layer. 0 is ordinary country."""
    rows, columns = source.elevation.shape
    k = _block_size(columns)
    seam = np.isin(np.asarray(source.boundary_type), VOLCANIC_BOUNDARIES).astype(np.float32)
    near = _upsample(_smooth3(_block_reduce(seam, k, "mean")), (rows, columns), k)
    ground = np.maximum(np.clip(near * 6.0, 0.0, 1.0), np.clip(np.asarray(source.igneous, dtype=np.float32) * 1.3, 0.0, 1.0))
    fantasy = np.asarray(source.fantasy_id)
    ground = np.where(fantasy == FANTASY_FIRELANDS, 1.0, ground)
    ground = np.where(fantasy == FANTASY_ASHLAND, np.maximum(ground, 0.7), ground)
    return np.asarray(ground, dtype=np.float32)


def fields(source, cache: Dict[str, Any]) -> Dict[str, np.ndarray]:
    """Grid-level fields built once per render and sampled per tile."""
    key = "illustration_fields"
    if key in cache:
        return cache[key]
    rows, columns = source.elevation.shape
    k = _block_size(columns)
    # Snow, relief and mist read the ground as it is seen: an ice sheet's
    # surface (world/ice_sheets), not the rock under it.
    surface = getattr(source, "surface", source.elevation)
    high = np.clip((surface - 1600.0) / 1400.0, 0.0, 1.0).astype(np.float32)
    high = _upsample(_smooth3(_block_reduce(high, k, "mean")), (rows, columns), k)
    # Grass streaks: noise generated narrow and stretched eight times across.
    narrow = _periodic_noise(source.seed, STREAK_STREAM, (rows * 2, max(8, columns // 4)), 3.0, 2)
    streak = np.asarray(Image.fromarray(narrow, mode="F").resize((columns * 2, rows * 2), Image.Resampling.BILINEAR), dtype=np.float32)
    built = {
        "mottle": _periodic_noise(source.seed, MOTTLE_STREAM, (rows * 2, columns * 2), 7.0, 3),
        "cloud": _periodic_noise(source.seed, CLOUD_STREAM, (rows * 2, columns * 2), 16.0, 3),
        "streak": streak,
        "gap": crack_gap(source.seed, (rows, columns)),
        "snow": snow_cover(surface, source.biome_id),
        "local_relief": local_relief(surface),
        "high": np.clip(high * 1.4, 0.0, 1.0),
        "volcanic": volcanic_ground(source),
    }
    cache[key] = built
    return built


def _sample2(window, field: np.ndarray) -> np.ndarray:
    from .render_studio import sample_continuous
    box = tuple(v * 2.0 for v in window.box)
    return sample_continuous(field, box, window.size)


def _blur_mask(mask: np.ndarray, radius: float) -> np.ndarray:
    """A Gaussian blur of a 0..1 mask, through an 8-bit image.

    The reach of the blur must stay inside the tile halo for the tiles to
    agree; callers size the radius from the sheet width, and the halo grows
    with the sheet width, so the ratio holds at every resolution.
    """
    image = Image.fromarray(np.rint(np.clip(mask, 0, 1) * 255).astype(np.uint8), "L")
    if radius > 0.3:
        image = image.filter(ImageFilter.GaussianBlur(float(radius)))
    return np.asarray(image, dtype=np.float32) / 255.0


# ---------------------------------------------------------------------------
# Placement
# ---------------------------------------------------------------------------

def _lattice(seed: int, stream: int, columns: int, draws: int = 5):
    """A jittered lattice in sheet fractions, with per-point random draws."""
    columns = int(max(8, min(columns, 1600)))
    rows = max(4, columns // 2)
    rng = _rng(seed, stream, columns)
    jitter = rng.uniform(-0.45, 0.45, (rows, columns, 2)).astype(np.float64)
    extra = rng.random((rows, columns, draws)).astype(np.float64)
    i = np.arange(columns, dtype=np.float64)[None, :]
    j = np.arange(rows, dtype=np.float64)[:, None]
    fx = (i + 0.5 + jitter[..., 0] + 0.5 * (j % 2)) / columns % 1.0
    fy = np.clip((j + 0.5 + jitter[..., 1]) / rows, 0.0, 0.999999)
    return fx.ravel(), fy.ravel(), extra.reshape(-1, draws)


def _window_cells(source, plan):
    """``(x0, y0, x1, y1)``: the source cells a sheet covers, the whole
    world unless its plan names a regional window."""
    cells = (plan.get("window") or {}).get("cells")
    if cells:
        return tuple(float(value) for value in cells)
    return 0.0, 0.0, float(source.columns), float(source.rows)


def _grid_index(source, fx: np.ndarray, fy: np.ndarray, plan):
    """The cell under each sheet fraction ``fx``, ``fy``. A regional sheet's
    fractions span its own window: its stamps stand on the ground it shows,
    not on the whole world's squeezed into it."""
    x0, y0, x1, y1 = _window_cells(source, plan)
    col = np.floor(x0 + fx * (x1 - x0)).astype(np.int64) % source.columns
    row = np.clip(np.floor(y0 + fy * (y1 - y0)).astype(np.int64), 0, source.rows - 1)
    return row, col


def _wraps(plan) -> Tuple[int, ...]:
    """The sheet-width shifts a stamp near the edge is repeated at: either
    side on a whole-world sheet, none on a regional one."""
    from .cartography import sheet_wraps
    width = int(plan["resolution"]["width"])
    return (-width, 0, width) if sheet_wraps(plan) else (0,)


def _style(plan, layer: str) -> Tuple[float, float]:
    from .cartography import style
    from .map_print_looks import look_of
    spec = style(plan, layer)
    size = float(spec.get("size", 1))
    if look_of(plan) == "watercolour" and (plan.get("window") or {}).get("whole_world", True):
        size *= WATERCOLOUR_WHOLE_SHEET_SCALE.get(layer, 1.0)
    return size, float(spec.get("density", 1))


def tree_placements(source, plan, cache: Dict[str, Any]) -> Dict[str, np.ndarray]:
    """Where the trees stand, sorted top to bottom so nearer trees overlap farther ones."""
    key = "illustration_trees"
    if key in cache:
        return cache[key]
    width = plan["resolution"]["width"]
    height = plan["resolution"]["height"]
    size, density = _style(plan, "forests")
    base_height = max(width / TREE_HEIGHT_DIVISOR * size, float(MIN_TREE_PX))
    fx, fy, draws = _lattice(source.seed, TREE_STREAM, int(round(TREE_COLUMNS * density / size)))
    row, col = _grid_index(source, fx, fy, plan)
    grid = fields(source, cache)
    elevation = source.elevation[row, col]
    canopy = np.clip(source.canopy[row, col], 0.0, 1.0)
    biome = np.clip(np.asarray(source.biome_id, dtype=np.int64)[row, col], 0, len(BIOMES) - 1)
    snow = grid["snow"][row, col]
    water = (elevation <= 0.0) | source.lake[row, col] | source.salt_pan[row, col]
    volcanic = grid["volcanic"][row, col]
    fantasy = np.asarray(source.fantasy_id)[row, col]
    chance = np.clip(canopy, 0, 1) ** 0.85 * 1.1 * (1.0 - snow) * (1.0 - 0.7 * volcanic)
    live = ~water & ~_TREELESS[biome] & (canopy > 0.1) & (draws[:, 0] < chance)
    kind = TREE_KIND_BY_BIOME[biome]
    kind = np.where(_MIXED[biome] & (draws[:, 3] < 0.3), 0, kind)
    # Dead trees: on ash, in blighted country, a rare one in dry country, and
    # a few at the treeline where the snow begins.
    dead_chance = (np.where(volcanic > 0.3, 0.28 * volcanic, 0.0)
                   + np.where(_DRY[biome] & (canopy < 0.3), 0.045, 0.0)
                   + np.where(np.isin(fantasy, FANTASY_BLIGHT), 0.3, 0.0)
                   + np.where((snow > 0.3) & (snow < 0.75) & (canopy > 0.2), 0.12, 0.0))
    dead = ~water & ~live & ~_TREELESS[biome] & (draws[:, 3] < dead_chance)
    marsh = ~water & ~live & ~dead & _MARSH[biome] & (canopy < 0.55) & (draws[:, 3] < 0.6)
    kind = np.where(dead, 3, np.where(marsh, 4, kind))
    keep = live | dead | marsh
    tree_height = base_height * (0.7 + 0.6 * draws[:, 1]) * np.where(live, 0.85 + 0.3 * canopy, 0.8)
    if _painted(plan):
        # The painted set has two more subjects: drooping swamp trees where
        # the ground is waterlogged and tufts of grass in open grassland.
        from .map_painted_stamps import GRASS_TUFT, SWAMP_TREE
        kind = np.where(live & _SWAMPY[biome], SWAMP_TREE, kind)
        tuft = ~water & ~keep & _GRASS[biome] & (canopy < 0.35) & (snow < 0.3) & (draws[:, 3] < 0.16)
        kind = np.where(tuft, GRASS_TUFT, kind)
        tree_height = np.where(tuft, tree_height * 0.6, tree_height)
        keep = keep | tuft
        keep &= ~_cleared(source, plan, cache, fx * width, fy * height, tree_height * 0.4, tree_height)
    placed = {
        "x": (fx * width)[keep], "y": (fy * height)[keep],
        "height": np.maximum(np.rint(tree_height[keep]), MIN_TREE_PX).astype(np.int64),
        "kind": kind[keep].astype(np.int64),
        "variant": (draws[keep, 2] * VARIANTS).astype(np.int64) % VARIANTS,
        "mirror": draws[keep, 4] < 0.5,
    }
    if _painted(plan):
        placed["variant"] = _painted_variant(draws[keep, 2])
    order = np.lexsort((placed["x"], placed["y"]))
    cache[key] = {name: values[order] for name, values in placed.items()}
    return cache[key]


def _cleared(source, plan, cache: Dict[str, Any], x: np.ndarray, y: np.ndarray,
             half: np.ndarray, tall: np.ndarray) -> np.ndarray:
    """Which candidate stamps (feet at ``x``, ``y``, ``half`` their width
    to either side and ``tall`` high, in sheet pixels) would stand in a
    painted settlement's buildings: a town is drawn in its clearing, not
    under the trees or behind a mountain. On a sheet whose settlements
    are not painted places, none of them."""
    from .cartography import painted_settlement_stamps, painted_settlements_shown
    out = np.zeros(np.shape(x), dtype=bool)
    if not painted_settlements_shown(plan):
        return out
    width = plan["resolution"]["width"]
    for stamp in painted_settlement_stamps(source, plan, cache):
        x0, y0, x1, y1 = stamp["box"]
        # The clearing reaches a little past the buildings, most of all in
        # front of them, where a stamp's crown or peak would hide a roof.
        reach = stamp["width"] * 0.08
        for shift in _wraps(plan):
            out |= ((x + half > x0 + shift - reach) & (x - half < x1 + shift + reach)
                    & (y > y0 - reach) & (y - tall < y1 + reach))
    return out


def _painted_variant(draw: np.ndarray) -> np.ndarray:
    """The painted set has more drawings per subject than the drawn one."""
    from .map_painted_stamps import VARIANTS as PAINTED_VARIANTS
    return (draw * PAINTED_VARIANTS).astype(np.int64) % PAINTED_VARIANTS


def relief_placements(source, plan, cache: Dict[str, Any]) -> Dict[str, np.ndarray]:
    """Mountain and hill glyphs, sorted top to bottom."""
    key = "illustration_relief"
    if key in cache:
        return cache[key]
    width = plan["resolution"]["width"]
    height = plan["resolution"]["height"]
    size, density = _style(plan, "mountains")
    base_width = max(width / MOUNTAIN_WIDTH_DIVISOR * size, float(MIN_RELIEF_PX))
    fx, fy, draws = _lattice(source.seed, RELIEF_STREAM, int(round(RELIEF_COLUMNS * density / size)))
    row, col = _grid_index(source, fx, fy, plan)
    grid = fields(source, cache)
    elevation = source.elevation[row, col]
    rise = grid["local_relief"][row, col]
    snow = grid["snow"][row, col]
    water = (elevation <= 0.0) | source.lake[row, col] | source.salt_pan[row, col]
    # Glyphs read an ice sheet's surface, not the rock under it, and none
    # stands on the sheet itself: its dome is smooth, and the ranges higher
    # than it stand through it bare (world/ice_sheets).
    elevation = getattr(source, "surface", source.elevation)[row, col]
    ice = getattr(source, "ice_thickness", None)
    bare = ~water if ice is None else ~water & ~(np.asarray(ice)[row, col] > 0.0)
    biome = np.clip(np.asarray(source.biome_id, dtype=np.int64)[row, col], 0, len(BIOMES) - 1)
    icy = biome == _ICE_CAP
    score = np.clip(rise / 700.0, 0.0, 1.0) * np.clip((elevation - 250.0) / 400.0, 0.0, 1.0)
    score = np.where(icy, score * np.clip((rise - 900.0) / 900.0, 0.0, 1.0), score)
    mountain = bare & (score > 0.22) & (draws[:, 0] < score * 1.15)
    hill_chance = np.clip((rise - 60.0) / 350.0, 0.0, 1.0) * 0.9 * ~icy
    hill = bare & ~mountain & (elevation > 20.0) & (score <= 0.5) & (draws[:, 0] < hill_chance)
    # Volcanoes: a few of the peaks on volcanic ground, and the odd shield
    # cone rising from a hotspot plain or island.
    volcanic = grid["volcanic"][row, col]
    volcano = ((mountain & (volcanic > 0.35) & (draws[:, 3] < 0.2 * volcanic))
               | (bare & ~mountain & (volcanic > 0.6) & (elevation > 100.0) & (draws[:, 3] < 0.05)))
    mountain &= ~volcano
    hill &= ~volcano
    dune = np.zeros_like(mountain)
    erg = np.zeros_like(mountain)
    if _painted(plan):
        # Painted sand seas carry dunes as stamps as well as ridged paint,
        # thickest over the dune fields themselves.
        dune_type = getattr(source, "dune_type", None)
        if dune_type is not None:
            # A coastal dune belt is a strip of the shore, not the cell.
            from .dune_fields import in_sand_sea
            erg = in_sand_sea(dune_type)[row, col]
        dune = ~water & ~mountain & ~hill & ~volcano & (_DUNES[biome] | erg) \
            & (draws[:, 3] < np.where(erg, ERG_DUNE_CHANCE, 0.22)) & (grid["snow"][row, col] < 0.2)
    keep = mountain | hill | volcano | dune
    glyph_width = np.where(
        mountain | volcano,
        base_width * (0.55 + 0.75 * np.clip(rise / 1600.0, 0.0, 1.0)) * (0.85 + 0.3 * draws[:, 1]),
        base_width * 0.45 * (0.8 + 0.4 * draws[:, 1]))
    glyph_width = np.where(volcano, np.maximum(glyph_width * 1.25, base_width * 1.15), glyph_width)
    level = np.select([snow < 0.08, snow < 0.4, snow < 0.75], [0, 1, 2], 3)
    if _painted(plan):
        # Only a peak whose foot is among the buildings goes: the town is
        # drawn over the range behind it, and a volcano is never moved.
        keep &= ~(_cleared(source, plan, cache, fx * width, fy * height, 0.0, 0.0) & ~volcano)
    placed = {
        "x": (fx * width)[keep], "y": (fy * height)[keep],
        "width": np.maximum(np.rint(glyph_width[keep]), MIN_RELIEF_PX).astype(np.int64),
        "kind": np.select([mountain, hill], [0, 1], 2)[keep].astype(np.int64),
        "snow": np.where(mountain, level, 0)[keep].astype(np.int64),
        "variant": (draws[keep, 2] * VARIANTS).astype(np.int64) % VARIANTS,
        "mirror": draws[keep, 4] < 0.5,
    }
    if _painted(plan):
        placed["variant"] = _painted_variant(draws[keep, 2])
        placed["kind"] = np.where(dune[keep], 3, placed["kind"])
        dune_width = base_width * 0.5 * (0.8 + 0.4 * draws[:, 1])
        placed["width"] = np.where(dune[keep], np.maximum(np.rint(dune_width[keep]), MIN_RELIEF_PX),
                                   placed["width"]).astype(np.int64)
        if erg.any():
            _orient_dunes(source, placed, (dune & erg)[keep], row[keep], col[keep])
        shore = _coastal_dunes(source, plan, cache, base_width)
        if shore is not None:
            placed = {name: np.concatenate([values, shore[name]]) for name, values in placed.items()}
    order = np.lexsort((placed["x"], placed["y"]))
    cache[key] = {name: values[order] for name, values in placed.items()}
    return cache[key]


def _orient_dunes(source, placed: Dict[str, np.ndarray], chosen: np.ndarray,
                  row: np.ndarray, col: np.ndarray) -> None:
    """Turn the dunes standing on a dune field to its drift, in place.

    A painted dune is drawn with its long windward back to the west and its
    steep slip face to the east, so a dune whose sand drifts west is drawn
    mirrored. Transverse and linear dunes are lined up along their crests:
    each is moved across the crest line, by under half a stamp, to the
    nearest of a set of parallel lines a stamp's width apart.
    """
    from .dune_fields import DUNE_INDEX, DUNE_TYPES, crest_bearing
    if not chosen.any():
        return
    kinds = np.asarray(source.dune_type)[row, col]
    drift = np.asarray(source.dune_drift, dtype=float)[row, col]
    eastward = np.sin(np.radians(drift))
    star = kinds == DUNE_INDEX["star"]
    turn = chosen & ~star & (np.abs(eastward) > 0.05)
    placed["mirror"] = np.where(turn, eastward < 0.0, placed["mirror"])
    for index in np.flatnonzero(chosen):
        key = DUNE_TYPES[int(kinds[index])][0]
        if key not in ("transverse", "linear"):
            continue
        across = np.radians(crest_bearing(key, float(drift[index])) + 90.0)
        nx, ny = math.sin(across), -math.cos(across)
        spacing = float(placed["width"][index]) * DUNE_ROW_SPACING
        offset = placed["x"][index] * nx + placed["y"][index] * ny
        shift = round(offset / spacing) * spacing - offset
        placed["x"][index] += shift * nx
        placed["y"][index] += shift * ny


def _coastal_dunes(source, plan, cache: Dict[str, Any],
                   base_width: float) -> Optional[Dict[str, np.ndarray]]:
    """Painted dunes along each coastal dune belt, or None without one.

    A belt is a strip of beach and foredunes a few kilometres wide, far
    narrower than a cell (world/dune_fields), so its dunes are not scattered
    over the cell as a sand sea's are. They stand in a row just inland of the
    drawn coast wherever the land behind it is a belt, turned to the belt's
    onshore drift. Spacing is in dune widths, which are fractions of the
    sheet, so a 1K preview and a 16K export carry the same dunes.
    """
    from .dune_fields import COASTAL
    from .render_studio import coast_polylines
    from .sea_basins import land_heights
    types = getattr(source, "dune_type", None)
    if types is None:
        return None
    belt = np.asarray(types) == COASTAL
    if not belt.any():
        return None
    width = plan["resolution"]["width"]
    height = plan["resolution"]["height"]
    x0, y0, x1, y1 = _window_cells(source, plan)
    pixels = width / max(x1 - x0, 1e-9)
    pixels_y = height / max(y1 - y0, 1e-9)
    dune_width = base_width * 0.5 * COASTAL_DUNE_SIZE
    step = dune_width * COASTAL_DUNE_SPACING / pixels
    land = land_heights(source) > 0.0
    rows, columns = land.shape

    def cells(points):
        return (np.clip(np.rint(points[:, 1]).astype(np.int64), 0, rows - 1),
                np.rint(points[:, 0]).astype(np.int64) % columns)

    feet, inland = [], []
    # The coast the sheet draws (render_studio.coast_polylines at its scale).
    for line in coast_polylines(source, cache, plan):
        line = np.asarray(line, dtype=np.float64)
        seams = np.flatnonzero(np.abs(np.diff(line[:, 0])) > columns / 2.0) + 1
        for piece in np.split(line, seams):
            if len(piece) < 2:
                continue
            along = np.concatenate([[0.0], np.cumsum(np.hypot(*np.diff(piece, axis=0).T))])
            if along[-1] < step:
                continue
            at = np.arange(0.5 * step, along[-1], step)
            point = np.column_stack([np.interp(at, along, piece[:, 0]), np.interp(at, along, piece[:, 1])])
            ahead = np.column_stack([np.interp(at + 0.25 * step, along, piece[:, 0]),
                                     np.interp(at + 0.25 * step, along, piece[:, 1])])
            behind = np.column_stack([np.interp(at - 0.25 * step, along, piece[:, 0]),
                                      np.interp(at - 0.25 * step, along, piece[:, 1])])
            tangent = ahead - behind
            normal = np.column_stack([-tangent[:, 1], tangent[:, 0]])
            normal /= np.maximum(np.hypot(normal[:, 0], normal[:, 1]), 1e-9)[:, None]
            # The land side is the one whose cell is land and whose opposite is not.
            one = land[cells(point + 0.45 * normal)]
            other = land[cells(point - 0.45 * normal)]
            side = np.where(one & ~other, 1.0, np.where(other & ~one, -1.0, 0.0))
            feet.append(point)
            inland.append(normal * side[:, None])
    if not feet:
        return None
    point, inland = np.concatenate(feet), np.concatenate(inland)
    row, col = cells(point + 0.45 * inland)
    draws = _rng(source.seed, COAST_DUNE_STREAM, len(point)).random((len(point), 5))
    grid = fields(source, cache)
    chosen = (np.any(inland != 0.0, axis=1) & belt[row, col] & ~source.lake[row, col]
              & ~source.salt_pan[row, col] & (grid["snow"][row, col] < 0.2)
              & (draws[:, 0] < COASTAL_DUNE_CHANCE))
    size = dune_width * (0.8 + 0.4 * draws[:, 1])
    # Cell centres are whole numbers in a contour and half a cell in on the
    # sheet; the foot steps a third of a dune inland of the shore.
    if (x1 - x0) < columns - 1e-6:
        # A regional box may run beyond the date line: the nearest copy.
        point = point.copy()
        point[:, 0] += np.round(((x0 + x1) / 2.0 - point[:, 0]) / columns) * columns
    x = (point[:, 0] + 0.5 - x0) * pixels + inland[:, 0] * 0.35 * size
    y = (point[:, 1] + 0.5 - y0) * pixels_y + inland[:, 1] * 0.35 * size
    if (x1 - x0) < columns - 1e-6:
        chosen &= (x >= 0) & (x <= width) & (y >= 0) & (y <= height)
    chosen &= ~_cleared(source, plan, cache, x, y, 0.0, 0.0)
    if not chosen.any():
        return None
    drift = np.asarray(source.dune_drift, dtype=float)[row, col]
    eastward = np.sin(np.radians(drift))
    mirror = np.where(np.abs(eastward) > 0.05, eastward < 0.0, draws[:, 4] < 0.5)
    return {
        "x": ((x % width) if (x1 - x0) >= columns - 1e-6 else x)[chosen],
        "y": np.clip(y, 0.0, height - 1e-6)[chosen],
        "width": np.maximum(np.rint(size), MIN_RELIEF_PX).astype(np.int64)[chosen],
        "kind": np.full(int(chosen.sum()), 3, dtype=np.int64),
        "snow": np.zeros(int(chosen.sum()), dtype=np.int64),
        "variant": _painted_variant(draws[:, 2])[chosen],
        "mirror": mirror[chosen],
    }


# ---------------------------------------------------------------------------
# Stamps
# ---------------------------------------------------------------------------

def _line_width(unit: float, fraction: float) -> int:
    return max(1, int(round(unit * SUPERSAMPLE * fraction)))


def _mask(size: Tuple[int, int], polygon) -> Image.Image:
    mask = Image.new("L", size, 0)
    ImageDraw.Draw(mask).polygon(polygon, fill=255)
    return mask


def _paint_mask(image: Image.Image, mask: Image.Image, color) -> None:
    layer = Image.new("RGBA", image.size, tuple(color) + (255,))
    image.paste(layer, (0, 0), mask)


def _feather_bottom(image: Image.Image, start: float, end: float, floor: float) -> Image.Image:
    """Fade a stamp's alpha towards its base so it settles into the paint."""
    width, height = image.size
    rows = (np.arange(height) + 0.5) / height
    fade = 1.0 - (1.0 - floor) * np.clip((rows - start) / max(end - start, 1e-6), 0.0, 1.0)
    alpha = np.asarray(image.getchannel("A"), dtype=np.float32) * fade[:, None]
    image.putalpha(Image.fromarray(np.clip(alpha, 0, 255).astype(np.uint8), "L"))
    return image


def _shadow_layer(size: Tuple[int, int], box, blur: float, strength: int) -> Image.Image:
    layer = Image.new("RGBA", size, (0, 0, 0, 0))
    ImageDraw.Draw(layer).ellipse(box, fill=(20, 30, 20, strength))
    return layer.filter(ImageFilter.GaussianBlur(float(blur))) if blur > 0.3 else layer


def _finish(big: Image.Image, target: Tuple[int, int]) -> Image.Image:
    return big.resize(target, Image.Resampling.LANCZOS)


class Stamps:
    """Procedural sprites, rendered once per size and shape and reused."""

    def __init__(self, seed: int, colours: Optional[Dict[str, Any]] = None):
        self.seed = int(seed)
        self.colours = DEFAULT_COLOURS if colours is None else colours
        self.cache: Dict[Any, Tuple[Image.Image, int, int]] = {}

    def _store(self, key, value):
        if len(self.cache) >= STAMP_CACHE_LIMIT:
            self.cache.clear()
        self.cache[key] = value
        return value

    def _mirrored(self, key, builder):
        base_key = key[:-1]
        if key in self.cache:
            return self.cache[key]
        if base_key not in self.cache:
            self._store(base_key, builder())
        image, ax, ay = self.cache[base_key]
        if not key[-1]:
            return image, ax, ay
        flipped = image.transpose(Image.Transpose.FLIP_LEFT_RIGHT)
        return self._store(key, (flipped, image.width - 1 - ax, ay))

    # -- trees ------------------------------------------------------------

    def tree(self, kind: int, variant: int, height: int, mirror: bool):
        key = ("tree", int(kind), int(variant), int(height), bool(mirror))
        return self._mirrored(key, lambda: self._draw_tree(int(kind), int(variant), int(height)))

    def _draw_tree(self, kind: int, variant: int, height: int):
        name = TREE_KINDS[kind]
        fill, lit, ink, trunk = self.colours["trees"][name]
        rng = _rng(self.seed, STAMP_STREAM, kind, variant)
        target = (max(2, int(round(height * 1.55))), max(2, int(round(height * 1.25))))
        anchor = (int(round(height * 0.7)), int(round(height * 1.0)))
        h = height * SUPERSAMPLE
        size = (target[0] * SUPERSAMPLE, target[1] * SUPERSAMPLE)

        def at(x, y):
            return ((x + 0.7) * h, (y + 0.02) * h)

        image = _shadow_layer(size, [at(0.05 - 0.42, 0.93), at(0.05 + 0.42, 1.12)], h * 0.05,
                              92 if name not in ("dead", "marsh") else 50)
        draw = ImageDraw.Draw(image)
        line = _line_width(height, 0.045)
        if name == "dead":
            # A bare, tapering trunk with a few forked branches.
            lean = rng.uniform(-0.08, 0.08)
            trunk_points = [at(-0.07, 1.0), at(0.07, 1.0), at(0.03 + lean, 0.12), at(-0.02 + lean, 0.12)]
            draw.polygon(trunk_points, fill=fill + (255,), outline=ink + (255,), width=max(1, line // 2))
            draw.line([at(-0.04, 1.0), at(-0.01 + lean, 0.15)], fill=lit + (255,), width=max(1, line // 2))
            for index in range(3 + variant % 2):
                y = 0.22 + index * 0.17 + rng.uniform(-0.04, 0.04)
                side = -1 if (index + variant) % 2 else 1
                x0 = lean * (1 - y)
                x1 = x0 + side * rng.uniform(0.22, 0.4)
                y1 = y - rng.uniform(0.12, 0.24)
                draw.line([at(x0, y), at(x1, y1)], fill=ink + (255,), width=max(1, int(line * 0.8)))
                x2 = x1 + side * rng.uniform(0.05, 0.14)
                draw.line([at((x0 + x1) / 2, (y + y1) / 2), at(x2, y1 - rng.uniform(0.02, 0.1))], fill=ink + (230,), width=max(1, line // 2))
                draw.line([at(x1, y1), at(x1 + side * 0.06, y1 - 0.09)], fill=ink + (230,), width=max(1, line // 2))
            draw.line([at(lean, 0.12), at(lean + rng.uniform(-0.1, 0.1), -0.02)], fill=ink + (255,), width=max(1, line // 2))
        elif name == "marsh":
            # A tuft of reeds over a dash of standing water.
            draw.line([at(-0.32, 1.02), at(0.36, 1.02)], fill=trunk + (150,), width=max(1, line // 2))
            blades = 7 + variant % 3
            for index in range(blades):
                x1 = -0.42 + 0.84 * index / (blades - 1) + rng.uniform(-0.04, 0.04)
                y1 = rng.uniform(0.15, 0.5)
                colour = lit if index % 2 else fill
                draw.line([at(rng.uniform(-0.08, 0.08), 1.0), at(x1 * 0.6, (1.0 + y1) / 2), at(x1, y1)],
                          fill=colour + (255,), width=max(1, int(line * 0.8)), joint="curve")
            draw.line([at(0.0, 1.0), at(0.02, 0.22)], fill=ink + (200,), width=max(1, line // 2))
        elif name == "pine":
            tiers = 3 + (variant % 2)
            ys = np.linspace(0.0, 0.9, tiers + 1)
            widths = np.linspace(0.0, 0.42, tiers + 1) * rng.uniform(0.9, 1.1, tiers + 1)
            left, right = [], []
            for index in range(1, tiers + 1):
                y, w = ys[index], widths[index]
                inner = 0.55 + 0.1 * rng.random()
                left += [at(-w, y), at(-w * inner, y)]
                right += [at(w, y), at(w * inner, y)]
            left = left[:-1] + [at(-0.06, 0.9), at(-0.06, 1.0)]
            right = right[:-1] + [at(0.06, 0.9), at(0.06, 1.0)]
            outline = [at(0.0, 0.0)] + left + right[::-1]
            draw.polygon(outline, fill=fill + (255,), outline=ink + (255,), width=line)
            silhouette = _mask(size, outline)
            lit_half = _mask(size, [at(-0.5, -0.1), at(0.02, -0.1), at(0.02, 0.9), at(-0.5, 0.9)])
            lit_mask = Image.fromarray(np.minimum(np.asarray(silhouette), np.asarray(lit_half)))
            inner_lit = Image.new("RGBA", size, lit + (255,))
            inner_lit.putalpha(lit_mask.filter(ImageFilter.MinFilter(max(3, line | 1))))
            image.alpha_composite(inner_lit)
            draw.line([at(-0.06, 0.9), at(-0.06, 1.0), at(0.06, 1.0), at(0.06, 0.9)], fill=trunk + (255,), width=line)
            for index in range(1, tiers):
                y = ys[index] + 0.05
                draw.line([at(0.0, y - 0.12), at(0.12 + 0.04 * index, y + 0.03)], fill=ink + (140,), width=max(1, line // 2))
        else:
            wide = 1.0 if name == "broadleaf" else 1.25
            crowns = [(0.0, 0.38, 0.3), (-0.24 * wide, 0.5, 0.22), (0.24 * wide, 0.5, 0.22), (0.0, 0.18, 0.24),
                      (-0.17 * wide, 0.28, 0.2), (0.17 * wide, 0.28, 0.2), (-0.36 * wide, 0.6, 0.15), (0.36 * wide, 0.6, 0.15)]
            crowns = [(x + rng.uniform(-0.04, 0.04), y + rng.uniform(-0.03, 0.03), r * rng.uniform(0.92, 1.08))
                      for x, y, r in crowns]
            trunk_top = 0.7 if name == "broadleaf" else 0.62
            draw.line([at(0.0, trunk_top), at(0.03, 1.0)], fill=trunk + (255,), width=max(2, int(line * 1.6)))
            union = Image.new("L", size, 0)
            union_draw = ImageDraw.Draw(union)
            for x, y, r in crowns:
                x0, y0 = at(x - r, y - r)
                x1, y1 = at(x + r, y + r)
                union_draw.ellipse([x0, y0, x1, y1], fill=255)
            outline_mask = union.filter(ImageFilter.MaxFilter(max(3, line | 1)))
            _paint_mask(image, outline_mask, ink)
            _paint_mask(image, union, fill)
            highlight = Image.new("L", size, 0)
            highlight_draw = ImageDraw.Draw(highlight)
            for x, y, r in crowns:
                x0, y0 = at(x - r * 0.72 - 0.07, y - r * 0.72 - 0.07)
                x1, y1 = at(x + r * 0.72 - 0.07, y + r * 0.72 - 0.07)
                highlight_draw.ellipse([x0, y0, x1, y1], fill=255)
            shade = Image.new("L", size, 0)
            shade_draw = ImageDraw.Draw(shade)
            for x, y, r in crowns:
                x0, y0 = at(x - r * 0.9 + 0.08, y - r * 0.9 + 0.12)
                x1, y1 = at(x + r * 0.9 + 0.08, y + r * 0.9 + 0.12)
                shade_draw.ellipse([x0, y0, x1, y1], fill=255)
            inner = union.filter(ImageFilter.MinFilter(max(3, line | 1)))
            dark = tuple(int(c * 0.72) for c in fill)
            _paint_mask(image, Image.fromarray(np.minimum(np.asarray(shade), np.asarray(inner))), dark)
            _paint_mask(image, Image.fromarray(np.minimum(np.asarray(highlight), np.asarray(inner))), lit)
            if name == "tropical":
                for angle in np.linspace(-2.6, -0.5, 4) + rng.uniform(-0.15, 0.15, 4):
                    x, y = 0.0, 0.34
                    draw.line([at(x, y), at(x + math.cos(angle) * 0.42, y + math.sin(angle) * 0.3 + 0.05)],
                              fill=ink + (150,), width=max(1, line // 2))
        return _finish(image, target), anchor[0], anchor[1]

    # -- mountains and hills ----------------------------------------------

    def mountain(self, variant: int, width: int, snow: int, mirror: bool):
        key = ("mountain", int(variant), int(width), int(snow), bool(mirror))
        return self._mirrored(key, lambda: self._draw_mountain(int(variant), int(width), int(snow)))

    def hill(self, variant: int, width: int, mirror: bool):
        key = ("hill", int(variant), int(width), bool(mirror))
        return self._mirrored(key, lambda: self._draw_hill(int(variant), int(width)))

    def volcano(self, variant: int, width: int, mirror: bool):
        key = ("volcano", int(variant), int(width), bool(mirror))
        return self._mirrored(key, lambda: self._draw_volcano(int(variant), int(width)))

    def _draw_volcano(self, variant: int, width: int):
        rng = _rng(self.seed, STAMP_STREAM, 30, variant)
        target = (max(2, int(round(width * 1.24))), max(2, int(round(width * 1.44))))
        anchor = (int(round(width * 0.62)), int(round(width * 1.26)))
        w = width * SUPERSAMPLE
        size = (target[0] * SUPERSAMPLE, target[1] * SUPERSAMPLE)
        base_y = 0.72
        top = 0.28 + rng.uniform(-0.04, 0.04)
        crater = 0.09 + rng.uniform(0.0, 0.04)

        def at(x, y):
            return ((x + 0.62) * w, (y + 0.54) * w)

        def flank(sign):
            points = []
            for t, y in ((0.32, 0.6), (0.2, 0.46), (0.13, 0.36)):
                points.append((sign * (t + rng.uniform(-0.02, 0.02)), y + rng.uniform(-0.02, 0.02)))
            return points

        left = [(-0.5, base_y)] + flank(-1) + [(-crater, top)]
        right = [(crater, top)] + flank(1)[::-1] + [(0.5, base_y)]
        crease_x = rng.uniform(0.0, 0.08)
        silhouette = left + right
        left_face = left + [(crease_x, base_y)]
        right_face = right + [(crease_x, base_y), (crease_x * 0.4, top)]
        to_px = lambda pts: [at(x, y) for x, y in pts]

        image = _shadow_layer(size, [at(-0.5, base_y - 0.05), at(0.56, base_y + 0.12)], w * 0.04, 84)
        # Smoke first, so the cone sits in front of its own plume.
        plume = Image.new("RGBA", size, (0, 0, 0, 0))
        plume_draw = ImageDraw.Draw(plume)
        drift = rng.uniform(0.15, 0.35)
        for t in np.linspace(0.0, 1.0, 6):
            cx, cy = drift * t + rng.uniform(-0.03, 0.03), top - 0.04 - 0.5 * t
            r = 0.08 + 0.2 * t
            plume_draw.ellipse([at(cx - r, cy - r * 0.8), at(cx + r, cy + r * 0.8)], fill=self.colours["smoke"] + (int(235 - 110 * t),))
        image.alpha_composite(plume.filter(ImageFilter.GaussianBlur(float(w * 0.025))))
        _paint_mask(image, _mask(size, to_px(left_face)), self.colours["volcano_lit"])
        _paint_mask(image, _mask(size, to_px(right_face)), self.colours["volcano_shade"])
        rows = (np.arange(size[1]) + 0.5) / w - 0.54
        foot = np.clip((rows - 0.5) / (base_y - 0.5), 0.0, 1.0) ** 1.3 * 0.7
        foot_mask = Image.fromarray(np.rint(np.broadcast_to(foot[:, None], size[::-1]) * 255).astype(np.uint8), "L")
        foot_layer = Image.new("RGBA", size, self.colours["rock_foot"] + (255,))
        foot_layer.putalpha(Image.fromarray(np.minimum(np.asarray(foot_mask), np.asarray(_mask(size, to_px(silhouette))))))
        image.alpha_composite(foot_layer)
        draw = ImageDraw.Draw(image)
        line = _line_width(width, 0.013)
        # Lava down the flanks, then the glowing crater.
        for sign in (-1, 1):
            for _ in range(1 + rng.integers(0, 2)):
                x0 = sign * crater * rng.uniform(0.3, 0.9)
                length = rng.uniform(0.12, 0.3)
                x1 = x0 + sign * length * rng.uniform(0.5, 0.9)
                draw.line([at(x0, top + 0.01), at(x1, top + length)], fill=LAVA + (220,), width=max(1, int(line * 1.4)), joint="curve")
        glow = Image.new("RGBA", size, (0, 0, 0, 0))
        ImageDraw.Draw(glow).ellipse([at(-crater * 2.2, top - 0.1), at(crater * 2.2, top + 0.12)], fill=LAVA + (150,))
        image.alpha_composite(glow.filter(ImageFilter.GaussianBlur(float(w * 0.03))))
        draw.ellipse([at(-crater * 1.15, top - 0.045), at(crater * 1.15, top + 0.045)], fill=LAVA + (255,))
        draw.ellipse([at(-crater * 0.55, top - 0.022), at(crater * 0.55, top + 0.022)], fill=LAVA_CORE + (255,))
        draw.line(to_px(silhouette), fill=self.colours["volcano_ink"] + (215,), width=line, joint="curve")
        draw.line(to_px([(crease_x * 0.4, top + 0.03), (crease_x, base_y)]), fill=self.colours["volcano_ink"] + (140,), width=line)
        for t in np.linspace(0.25, 0.8, 3):
            x0 = crease_x * t
            y0 = top + (base_y - top) * t
            draw.line([at(x0, y0), at(x0 + rng.uniform(0.1, 0.2), min(y0 + rng.uniform(0.04, 0.1), base_y - 0.03))],
                      fill=self.colours["volcano_ink"] + (80,), width=max(1, line // 2))
        image = _feather_bottom(image, 0.84, 0.92, 0.22)
        return _finish(image, target), anchor[0], anchor[1]

    def _draw_mountain(self, variant: int, width: int, snow: int):
        rng = _rng(self.seed, STAMP_STREAM, 10, variant)
        target = (max(2, int(round(width * 1.24))), max(2, int(round(width * 0.94))))
        anchor = (int(round(width * 0.62)), int(round(width * 0.76)))
        w = width * SUPERSAMPLE
        size = (target[0] * SUPERSAMPLE, target[1] * SUPERSAMPLE)
        base_y = 0.72

        def at(x, y):
            return ((x + 0.62) * w, (y + 0.04) * w)

        summit = (rng.uniform(-0.2, 0.2), rng.uniform(0.0, 0.22))
        shoulders = 3 + variant % 2
        bump_side, bump_at = rng.integers(0, 2), rng.integers(1, shoulders)

        def ridge(x_start, x_end, y_start, y_end, side):
            points = []
            for index in range(1, shoulders + 1):
                t = index / (shoulders + 1)
                x = x_start + (x_end - x_start) * t + rng.uniform(-0.03, 0.03)
                y = y_start + (y_end - y_start) * (t ** 1.3) + rng.uniform(-0.05, 0.04)
                if side == bump_side and index == bump_at:
                    y -= rng.uniform(0.08, 0.16)
                points.append((x, min(max(y, 0.02), base_y - 0.02)))
            return points

        left_ridge = ridge(-0.5, summit[0], base_y, summit[1], 0)
        right_ridge = ridge(0.5, summit[0], base_y, summit[1], 1)[::-1]
        crease_x = summit[0] + rng.uniform(0.08, 0.16)
        crease = [(summit[0] + (crease_x - summit[0]) * t + rng.uniform(-0.03, 0.03), summit[1] + (base_y - summit[1]) * t)
                  for t in (0.3, 0.6, 0.85)]
        silhouette = [(-0.5, base_y)] + left_ridge + [summit] + right_ridge + [(0.5, base_y)]
        left_face = [(-0.5, base_y)] + left_ridge + [summit] + crease + [(crease_x, base_y)]
        right_face = [summit] + right_ridge + [(0.5, base_y), (crease_x, base_y)] + crease[::-1]
        to_px = lambda pts: [at(x, y) for x, y in pts]

        image = _shadow_layer(size, [at(-0.5, base_y - 0.05), at(0.56, base_y + 0.12)], w * 0.04, 84)
        left_mask = _mask(size, to_px(left_face))
        right_mask = _mask(size, to_px(right_face))
        _paint_mask(image, left_mask, self.colours["rock_lit"])
        _paint_mask(image, right_mask, self.colours["rock_shade"])
        # Green foot: the rock takes the colour of the land it stands on.
        rows = (np.arange(size[1]) + 0.5) / w - 0.04
        foot = np.clip((rows - 0.42) / (base_y - 0.42), 0.0, 1.0) ** 1.3 * 0.85
        foot_mask = Image.fromarray(np.rint(np.broadcast_to(foot[:, None], size[::-1]) * 255).astype(np.uint8), "L")
        silhouette_mask = _mask(size, to_px(silhouette))
        foot_layer = Image.new("RGBA", size, self.colours["rock_foot"] + (255,))
        foot_layer.putalpha(Image.fromarray(np.minimum(np.asarray(foot_mask), np.asarray(silhouette_mask))))
        image.alpha_composite(foot_layer)
        if snow > 0:
            line_y = {1: 0.2, 2: 0.36, 3: 0.6}[min(snow, 3)]
            jag = [(x, line_y + (0.05 if index % 2 else -0.03) + rng.uniform(-0.02, 0.02))
                   for index, x in enumerate(np.linspace(0.6, -0.6, 14))]
            snow_region = _mask(size, to_px([(-0.6, -0.1), (0.6, -0.1)] + jag))
            snow_left = np.minimum(np.asarray(snow_region), np.asarray(left_mask))
            snow_right = np.minimum(np.asarray(snow_region), np.asarray(right_mask))
            _paint_mask(image, Image.fromarray(snow_left), self.colours["snow_lit"])
            _paint_mask(image, Image.fromarray(snow_right), self.colours["snow_shade"])
        draw = ImageDraw.Draw(image)
        line = _line_width(width, 0.013)
        draw.line(to_px(silhouette), fill=self.colours["rock_ink"] + (215,), width=line, joint="curve")
        draw.line(to_px([summit] + crease + [(crease_x, base_y)]), fill=self.colours["rock_ink"] + (150,), width=line, joint="curve")
        for x, y in left_ridge[1:] + right_ridge[:-1]:
            end = (x + rng.uniform(-0.06, 0.06), min(y + rng.uniform(0.12, 0.22), base_y - 0.03))
            draw.line([at(x, y), at(*end)], fill=self.colours["rock_ink"] + (95,), width=max(1, line // 2))
        # Hatching down the shaded face gives the rock its grain.
        for t in np.linspace(0.2, 0.8, 4):
            x0 = summit[0] + (crease_x - summit[0]) * t
            y0 = summit[1] + (base_y - summit[1]) * t
            x1 = x0 + rng.uniform(0.1, 0.22)
            y1 = min(y0 + rng.uniform(0.04, 0.1), base_y - 0.03)
            draw.line([at(x0, y0), at(x1, y1)], fill=self.colours["rock_ink"] + (70,), width=max(1, line // 2))
        image = _feather_bottom(image, 0.62, 0.8, 0.22)
        return _finish(image, target), anchor[0], anchor[1]

    def _draw_hill(self, variant: int, width: int):
        rng = _rng(self.seed, STAMP_STREAM, 20, variant)
        target = (max(2, int(round(width * 1.1))), max(2, int(round(width * 0.5))))
        anchor = (int(round(width * 0.55)), int(round(width * 0.38)))
        w = width * SUPERSAMPLE
        size = (target[0] * SUPERSAMPLE, target[1] * SUPERSAMPLE)
        base_y = 0.34

        def at(x, y):
            return ((x + 0.55) * w, (y + 0.04) * w)

        dome = []
        for t in np.linspace(0.0, 1.0, 13):
            angle = math.pi * (1.0 - t)
            x = math.cos(angle) * 0.5
            y = base_y - math.sin(angle) * (0.3 + rng.uniform(-0.03, 0.03))
            dome.append((x, y))
        crest_x = rng.uniform(-0.05, 0.1)
        left = [(-0.5, base_y)] + [p for p in dome if p[0] <= crest_x] + [(crest_x, base_y)]
        right = [p for p in dome if p[0] > crest_x] + [(0.5, base_y), (crest_x, base_y)]
        image = _shadow_layer(size, [at(-0.45, base_y - 0.04), at(0.55, base_y + 0.1)], w * 0.03, 64)
        _paint_mask(image, _mask(size, [at(x, y) for x, y in left]), self.colours["hill_lit"])
        _paint_mask(image, _mask(size, [at(x, y) for x, y in right]), self.colours["hill_shade"])
        draw = ImageDraw.Draw(image)
        line = _line_width(width, 0.012)
        draw.line([at(x, y) for x, y in dome], fill=self.colours["hill_ink"] + (140,), width=line, joint="curve")
        image = _feather_bottom(image, 0.55, 0.8, 0.15)
        return _finish(image, target), anchor[0], anchor[1]


def _painted(plan) -> bool:
    """Whether the sheet asks for the painted stamps (``map_painted_stamps``)."""
    return ((plan or {}).get("appearance") or {}).get("stamp_style") == "painted"


def stamps(window, cache: Dict[str, Any]) -> Stamps:
    if "illustration_stamps" not in cache:
        if ((window.plan or {}).get("appearance") or {}).get("stamp_style") == "line_art":
            # Pen and ink: the line-art symbol family (world/line_art_stamps.py).
            from .line_art_stamps import LineArtStamps
            cache["illustration_stamps"] = LineArtStamps(window.source.seed)
        elif _painted(window.plan):
            from .map_painted_stamps import PaintedStamps, painted_colours
            cache["illustration_stamps"] = PaintedStamps(window.source.seed, painted_colours(window.plan))
        else:
            cache["illustration_stamps"] = Stamps(window.source.seed, _colours(window, cache))
        pack = ((window.plan or {}).get("appearance") or {}).get("symbol_pack")
        if pack:
            # The author's own pictures where their pack has that subject.
            from .symbol_packs import PackStamps
            cache["illustration_stamps"] = PackStamps(pack, cache["illustration_stamps"],
                                                      window.plan.get("map_style"))
    return cache["illustration_stamps"]


# ---------------------------------------------------------------------------
# Drawing stamps onto a tile
# ---------------------------------------------------------------------------

def _blit(image: Image.Image, sprite: Image.Image, left: int, top: int) -> None:
    """Composite a sprite at absolute window coordinates, clipping at the edge."""
    x0, y0 = max(left, 0), max(top, 0)
    x1, y1 = min(left + sprite.width, image.width), min(top + sprite.height, image.height)
    if x1 <= x0 or y1 <= y0:
        return
    piece = sprite if (x0 == left and y0 == top and x1 - x0 == sprite.width and y1 - y0 == sprite.height) \
        else sprite.crop((x0 - left, y0 - top, x1 - left, y1 - top))
    image.alpha_composite(piece, dest=(x0, y0))


def _draw_placed(window, placed: Dict[str, np.ndarray], reach: np.ndarray, fetch) -> np.ndarray:
    """Draw every placed stamp whose extent reaches this tile, in stored order.

    Positions are rounded in absolute sheet pixels before the window origin is
    subtracted, so a stamp that straddles two tiles lands on the same pixels in
    both. Stamps near the seam are repeated one sheet width to either side.
    """
    width = window.plan["resolution"]["width"]
    ox, oy = window.origin
    image = Image.new("RGBA", window.size, (0, 0, 0, 0))
    if not len(placed["x"]):
        return np.asarray(image)
    x, y = placed["x"], placed["y"]
    inside_y = (y + reach >= oy) & (y - reach <= oy + window.size[1])
    for shift in _wraps(window.plan):
        sx = x + shift
        chosen = np.nonzero(inside_y & (sx + reach >= ox) & (sx - reach <= ox + window.size[0]))[0]
        for index in chosen:
            sprite, ax, ay = fetch(index)
            left = int(round(sx[index])) - ax - ox
            top = int(round(y[index])) - ay - oy
            _blit(image, sprite, left, top)
    return np.asarray(image)


def render_forests(window, cache: Dict[str, Any]) -> np.ndarray:
    placed = tree_placements(window.source, window.plan, cache)
    sprites = stamps(window, cache)
    reach = placed["height"] * 1.6 + 2

    def fetch(index):
        return sprites.tree(placed["kind"][index], placed["variant"][index],
                            placed["height"][index], placed["mirror"][index])
    return _draw_placed(window, placed, reach, fetch)


def render_mountains(window, cache: Dict[str, Any]) -> np.ndarray:
    placed = relief_placements(window.source, window.plan, cache)
    sprites = stamps(window, cache)
    reach = placed["width"] * np.where(placed["kind"] == 2, 1.8, 1.3) + 2

    def fetch(index):
        kind = placed["kind"][index]
        if kind == 0:
            return sprites.mountain(placed["variant"][index], placed["width"][index],
                                    placed["snow"][index], placed["mirror"][index])
        if kind == 2:
            return sprites.volcano(placed["variant"][index], placed["width"][index], placed["mirror"][index])
        if kind == 3:
            return sprites.dune(placed["variant"][index], placed["width"][index], placed["mirror"][index])
        return sprites.hill(placed["variant"][index], placed["width"][index], placed["mirror"][index])
    return _draw_placed(window, placed, reach, fetch)


# ---------------------------------------------------------------------------
# Painted land cover and mist
# ---------------------------------------------------------------------------

def _crest_field(window) -> Optional[Tuple[np.ndarray, np.ndarray]]:
    """Crest bearing (degrees, 0..180) per pixel over the dune fields, and
    how fully each pixel is in one (0..1), or None in a world without.

    The bearing is carried as a doubled angle and sampled smoothly, so 179°
    and 1° average to north, not east, and a field's edge fades out.
    """
    from .dune_fields import DUNE_TYPES, crest_bearing
    from .render_studio import sample_continuous
    types = getattr(window.source, "dune_type", None)
    drift = getattr(window.source, "dune_drift", None)
    if types is None or drift is None or not np.any(types):
        return None
    types = np.asarray(types)
    doubled = np.zeros(types.shape, dtype=np.float64)
    east = np.zeros_like(doubled)
    north = np.zeros_like(doubled)
    for index, (key, _label, _colour) in enumerate(DUNE_TYPES[1:], 1):
        offset = crest_bearing(key, 0.0)
        mask = types == index
        if offset is None or not mask.any():
            continue
        doubled[mask] = np.radians(2.0 * (np.asarray(drift, dtype=float)[mask] + offset))
        east[mask], north[mask] = np.sin(doubled[mask]), np.cos(doubled[mask])
    east = sample_continuous(east.astype(np.float32), window.box, window.size)
    north = sample_continuous(north.astype(np.float32), window.box, window.size)
    bearing = (np.degrees(np.arctan2(east, north)) / 2.0) % 180.0
    return bearing, np.clip(np.hypot(east, north), 0.0, 1.0)


def _crest_ridges(bearing, weight, fx, fy, width, height, mottle, default):
    """Ridges running along the crests, cross-faded between eight fixed
    directions: a pattern laid across the whole sheet in one direction stays
    continuous, where one turned pixel by pixel would shear into blocks."""
    step = 180.0 / CREST_DIRECTIONS
    position = bearing / step
    low = np.floor(position).astype(np.int64) % CREST_DIRECTIONS
    blend = position - np.floor(position)
    ridges = np.zeros_like(bearing)
    for k in np.unique(np.concatenate([low.ravel(), ((low + 1) % CREST_DIRECTIONS).ravel()])):
        share = np.where(low == k, 1.0 - blend, 0.0) + np.where((low + 1) % CREST_DIRECTIONS == k, blend, 0.0)
        if not share.any():
            continue
        across = math.radians(k * step + 90.0)
        along = fx[None, :] * width * math.sin(across) - fy[:, None] * height * math.cos(across)
        phase = along * DUNE_ROWS / height + 0.6 * mottle
        ridges += share * (0.5 + 0.5 * np.sin(phase * 2.0 * math.pi)) ** 2
    return default * (1.0 - weight) + ridges * weight


def render_paint(window, cache: Dict[str, Any]) -> np.ndarray:
    """Watercolour land cover, wet banks, a luminous shoreline and sea ice."""
    from .render_studio import _rgba, sample_categorical, sample_continuous, sample_mask

    grid = fields(window.source, cache)
    colours = _colours(window, cache)
    width = window.plan["resolution"]["width"]
    detail = float(window.plan.get("detail", 0.0) or 0.0)
    biome = np.clip(window.biome, 0, len(BIOMES) - 1)
    elevation = np.maximum(getattr(window, "surface", window.elevation), 0.0)
    land = window.land
    canopy = window.canopy
    mottle = _sample2(window, grid["mottle"])
    snow = np.clip(sample_continuous(grid["snow"], window.box, window.size), 0.0, 1.0)
    fine = window.noise if window.noise is not None else np.zeros(window.size[::-1])

    rgb = colours["paint"][biome].astype(np.float64)
    upland = np.clip((elevation - 900.0) / 1500.0, 0.0, 1.0)[..., None] * 0.35
    rock = np.clip((elevation - 2200.0) / 1500.0, 0.0, 1.0)[..., None] * 0.7
    rgb = rgb * (1.0 - upland) + colours["upland"] * upland
    rgb = rgb * (1.0 - rock) + colours["rock"] * rock
    floor = (0.28 * canopy)[..., None]
    rgb = rgb * (1.0 - floor) + colours["forest_floor"] * floor
    snowy = snow[..., None]
    if snow.any():
        from .relief_light import flat_light
        # The glacier fill is an opaque paint layer. Carry the sheet's
        # terrain light into its paint so that ridges remain legible.
        light = np.clip(window.light() - flat_light(), -.6, .4)
        glacier = colours["snow"] * (0.96 + .22 * light[..., None])
        rgb = rgb * (1.0 - snowy) + glacier * snowy
    # Ash and cinders on volcanic ground; embers in the Firelands.
    volcanic = np.clip(sample_continuous(grid["volcanic"], window.box, window.size), 0.0, 1.0)
    ashen = (0.4 * volcanic * (1.0 - snow))[..., None]
    rgb = rgb * (1.0 - ashen) + colours["ash"] * ashen
    fantasy = sample_categorical(np.asarray(window.source.fantasy_id, dtype=np.int64), window.box, window.size)
    ember = (0.35 * (fantasy == FANTASY_FIRELANDS))[..., None]
    rgb = rgb * (1.0 - ember) + colours["ember"] * ember
    # Sand an author described: white gypsum, black volcanic, red...
    sand = getattr(window.source, "ground_surface", None)
    if sand is not None:
        from .desert_ground import tint_pixels
        ids = sample_categorical(np.asarray(sand, dtype=np.int64), window.box, window.size)
        rgb = tint_pixels(rgb, ids, land * (1.0 - snow), 0.92)
    grain = 1.0 + 0.09 * mottle + 0.07 * detail * fine
    rgb = rgb * grain[..., None]
    # Textures that read at any size: dune ridges are counted across the
    # sheet, streaks and cracks come from fields built once on the grid.
    fy = (np.arange(window.size[1]) + window.origin[1] + 0.5) / window.plan["resolution"]["height"]
    fx = (np.arange(window.size[0]) + window.origin[0] + 0.5) / width
    phase = fy[:, None] * DUNE_ROWS + fx[None, :] * 40.0 + 0.6 * mottle
    dune_strength = np.where(_DUNES[biome], 1.0, np.where(_SCRUB[biome], 0.5, 0.0))
    ridges = (0.5 + 0.5 * np.sin(phase * 2.0 * math.pi)) ** 2
    crest = _crest_field(window)
    if crest is not None:
        # Over a dune field the ridges run along its crests.
        bearing, inside = crest
        ridges = _crest_ridges(bearing, inside, fx, fy, width, window.plan["resolution"]["height"],
                               mottle, ridges)
        dune_strength = np.maximum(dune_strength, inside)
    rgb = rgb * (1.0 - 0.08 * ridges * dune_strength)[..., None]
    streak = _sample2(window, grid["streak"])
    rgb = rgb * (1.0 + 0.06 * streak * _GRASS[biome])[..., None]
    gap = np.maximum(sample_continuous(grid["gap"], window.box, window.size), 0.0)
    crack = np.clip(1.0 - gap / (CRACK_WIDTH * CRACK_CELL), 0.0, 1.0) ** 0.7
    floe_edge = np.clip(1.0 - gap / (0.5 * CRACK_CELL), 0.0, 1.0) * 0.5
    frozen = (biome == BIOME_INDEX["ice_cap"]) | (snow > 0.85)
    cracked = np.clip(0.55 * crack + 0.12 * floe_edge, 0.0, 1.0) * frozen
    rgb = rgb * (1.0 - cracked)[..., None] + colours["crack"] * cracked[..., None]
    rgb = rgb * (1.0 - 0.14 * crack * window.salt_pan)[..., None]

    # Wet banks beside every kind of water, and a glow on the water side of
    # the shore. Both radii scale with the sheet so tiles keep agreeing.
    river = sample_mask(window.source.is_river, window.box, window.size) & land
    water = ~land | window.lake | window.salt_pan
    wet = _blur_mask((water | river).astype(np.float32), width / 600.0)
    bank = np.clip(wet * 1.5, 0.0, 1.0) * land
    rgb = rgb * (1.0 - 0.22 * bank)[..., None]

    glow = np.clip(_blur_mask(land.astype(np.float32), width / 300.0) * 1.6, 0.0, 1.0) * (~land)
    wash = 0.12 * (0.5 + 0.5 * mottle) * (~land)
    reef = (0.34 * (0.6 + 0.4 * mottle)) * ((biome == _REEF) & ~land)
    reef_rgb = colours["reef"]
    appearance = window.plan.get("appearance", {})
    if appearance.get("art_direction") == "adventure":
        from .map_appearance import ramp, ramp_stops

        # The open shelf still reads as water. Keep the luminous accent
        # by the coast, and shade distant reef in the sea's own palette.
        sea = ramp_stops(window.plan.get("map_style"), appearance.get("custom_ramp"))[1]
        reef_rgb = reef_rgb * 0.45 + ramp(np.array(-600.0), sea) * 0.55
        reef *= 0.38 + 0.62 * glow
    water_alpha = np.clip(wash + 0.55 * glow + reef, 0.0, 1.0)
    glow_share = np.where(water_alpha > 0, (0.55 * glow) / np.maximum(water_alpha, 1e-6), 0.0)[..., None]
    reef_share = np.where(water_alpha > 0, reef / np.maximum(water_alpha, 1e-6), 0.0)[..., None]
    water_rgb = (np.asarray(colours["water_wash"], dtype=np.float64) * (1.0 - glow_share - reef_share)
                 + np.asarray(colours["shore_glow"], dtype=np.float64) * glow_share + reef_rgb * reef_share)

    # Sea ice: floes cracked along the same network as the caps.
    ice = np.clip(sample_continuous(window.source.ice, window.box, window.size), 0.0, 1.0)
    ice_alpha = np.clip((ice - 0.2) / 0.4, 0.0, 1.0) * (0.86 + 0.14 * mottle) * (~land)
    floes = np.clip(0.6 * crack + 0.15 * floe_edge, 0.0, 1.0)[..., None]
    ice_rgb = np.asarray(colours["sea_ice"], dtype=np.float64) * (1.0 + 0.04 * mottle)[..., None]
    ice_rgb = ice_rgb * (1.0 - floes) + colours["crack"] * floes

    alpha = np.where(land, 1.0, np.maximum(water_alpha, ice_alpha))
    out = np.where(land[..., None], rgb,
                   np.where((ice_alpha > water_alpha)[..., None], ice_rgb, water_rgb))
    return _rgba(out, alpha)


def render_clouds(window, cache: Dict[str, Any]) -> np.ndarray:
    """Soft mist gathered over the highest ground."""
    from .render_studio import _rgba, sample_continuous

    grid = fields(window.source, cache)
    noise = _sample2(window, grid["cloud"]) * 0.5 + 0.5
    high = np.clip(sample_continuous(grid["high"], window.box, window.size), 0.0, 1.0)
    threshold = 0.99 - 0.5 * high
    alpha = np.clip((noise - threshold) / 0.24, 0.0, 1.0) ** 0.9 * 0.86
    if window.noise is not None:
        alpha = alpha * (0.85 + 0.15 * np.clip(window.noise, -1.0, 1.0))
    shade = np.clip((noise - threshold) / 0.6, 0.0, 1.0)[..., None]
    rgb = np.asarray(_colours(window, cache)["cloud"], dtype=np.float64) * (0.93 + 0.07 * shade)
    return _rgba(np.broadcast_to(rgb, window.size[::-1] + (3,)), alpha)


# ---------------------------------------------------------------------------
# Availability
# ---------------------------------------------------------------------------

def availability(source, report: Dict[str, Dict[str, Any]]) -> None:
    """Say, before rendering, which illustrated layers this world can carry."""
    from .sea_basins import land_heights
    land = land_heights(source) > 0.0
    scratch: Dict[str, Any] = {}
    if not bool(np.any(land)) and float(np.max(source.ice)) < 0.2:
        report["paint"].update(available=False, reason="this world has no land or sea ice to paint")
    else:
        report["paint"]["source"] = "saved biomes, elevation, canopy and sea ice"
    canopy = float(np.max(source.canopy[land])) if np.any(land) else 0.0
    if canopy <= 0.1:
        report["forests"].update(available=False, reason="no saved canopy is dense enough for trees")
    else:
        report["forests"]["source"] = "tree stamps placed by saved canopy density and biome"
    rise = fields(source, scratch)["local_relief"]
    if not bool(np.any(land & (rise > 60.0))):
        report["mountains"].update(available=False, reason="no land stands above its surroundings")
    else:
        report["mountains"]["source"] = "mountain and hill glyphs placed by saved relief"
    if float(np.max(getattr(source, "surface", source.elevation))) < 1700.0:
        report["clouds"].update(available=False, reason="no ground is high enough to gather mist")
    else:
        report["clouds"]["source"] = "mist over the highest saved ground"
