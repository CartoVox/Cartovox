"""
Biome classification.

A Koeppen-style decision tree drives the top-level split (does water limit
life here, or does cold?), then temperature, seasonality and terrain refine it
into something a story can use. Seasonality matters as much as totals: 900 mm
spread evenly is temperate forest, the same 900 mm dumped in one season is
savanna.
"""

import numpy as np

from .sphere import smoothstep

# id, name, rgb, short description. No two swatches are near-twins: every
# pair stays at least dE 9.5 apart (tests/test_map_colour_vision.py).
BIOMES = [
    ("ocean",              "Open ocean",              (24, 52, 98)),
    ("shelf",              "Shelf sea",               (46, 96, 152)),
    ("reef",               "Warm reef shallows",      (74, 162, 174)),
    # Fresh or saline: the saved lake regime says which.
    ("lake",               "Lake",                    (78, 134, 190)),
    ("salt_pan",           "Salt pan",                (214, 209, 196)),
    ("ice_cap",            "Ice cap",                 (246, 249, 252)),
    ("polar_desert",       "Polar desert",            (206, 214, 222)),
    ("tundra",             "Tundra",                  (150, 158, 136)),
    ("alpine",             "Alpine zone",             (176, 172, 170)),
    ("taiga",              "Boreal forest",           (44, 86, 68)),
    ("cold_steppe",        "Cold steppe",             (158, 156, 112)),
    ("cold_desert",        "Cold desert",             (188, 172, 146)),
    ("temperate_forest",   "Temperate broadleaf forest", (78, 124, 60)),
    ("temperate_rain",     "Temperate rainforest",    (36, 100, 72)),
    ("temperate_grass",    "Temperate grassland",     (154, 172, 88)),
    ("mediterranean",      "Mediterranean woodland",  (132, 146, 74)),
    ("hot_desert",         "Subtropical desert",      (232, 202, 132)),
    ("semi_arid",          "Semi-arid scrub",         (197, 179, 106)),
    ("savanna",            "Tropical savanna",        (176, 172, 76)),
    ("monsoon_forest",     "Monsoon forest",          (96, 146, 62)),
    ("tropical_rain",      "Tropical rainforest",     (30, 104, 52)),
    ("marsh",              "Marsh",                   (96, 132, 112)),
    ("mangrove",           "Mangrove coast",          (74, 139, 113)),
    # Appended, never inserted: saved worlds, palettes and every reader index
    # this table by position. See `wetland_classes` for what decides each.
    ("swamp",              "Swamp forest",            (74, 108, 82)),
    ("bog",                "Bog and fen",             (116, 100, 104)),
    ("salt_marsh",         "Salt marsh",              (122, 152, 140)),
    # Append only: older worlds persist every earlier biome's numeric id.
    ("sand_dunes",         "Sand dune desert",         (217, 175, 108)),
    ("tall_grass_prairie",  "Tall-grass prairie",       (137, 179, 84)),
    ("short_grass_prairie", "Short-grass prairie",      (172, 173, 109)),
    ("flooded_grassland",   "Flooded grassland",        (112, 160, 128)),
    ("montane_grassland",   "Montane grassland",        (144, 166, 118)),
    # Paved stone an author built (world/built_islands.py): never classified
    # from the climate, only set where a built island stands.
    ("built_ground",        "Built ground",             (148, 140, 130)),
]
# The slots an author's own biomes take (world/custom_biomes.py), last so
# every generated biome keeps its saved number. A world's config says what
# each holds; an empty slot keeps its placeholder and is never classified.
from .custom_biomes import PLACEHOLDER_COLOUR as _SLOT_COLOUR, PLACEHOLDER_NAMES as _SLOT_NAMES, SLOT_KEYS as _SLOT_KEYS
BIOMES += [(key, name, _SLOT_COLOUR) for key, name in zip(_SLOT_KEYS, _SLOT_NAMES)]
#: The table of a world with no biomes of its own, every slot a placeholder.
GENERATED_BIOMES = tuple(BIOMES)

BIOME_INDEX = {b[0]: i for i, b in enumerate(GENERATED_BIOMES)}
# The rows, names, colours and hosts are those of the world at work: each
# world's own biomes fill the slots of its own table (world/custom_biomes.py
# BiomeTable), so two worlds read at once never see each other's. They read
# as the tuple and arrays they stand for; the keys and numbers never change.
from .custom_biomes import table_array as _table_array, table_rows as _table_rows  # noqa: E402
BIOMES = _table_rows("biomes")
BIOME_NAMES = _table_rows("names")
BIOME_COLORS = _table_array(lambda table: table.colors)
#: The generated biome each biome behaves like: itself, except an author's,
#: which reads as its kind's host wherever ground is asked what it is like.
BIOME_HOSTS = _table_array(lambda table: table.hosts)

# Open vegetation interpretations, not a fire, grazing or plant-height solve.
GRASSLAND_CLASSES = ("cold_steppe", "temperate_grass", "savanna",
                     "tall_grass_prairie", "short_grass_prairie",
                     "flooded_grassland", "montane_grassland")
PRAIRIE_SHORT_MAX_MM = 350.0
PRAIRIE_TALL_MIN_MM = 500.0
PRAIRIE_WARM_RAIN_MIN_SHARE = 0.5
MONTANE_MIN_ELEVATION_M = 1000.0
MONTANE_TREE_MARGIN_M = 700.0
MONTANE_MAX_WARMEST_C = 22.0
MONTANE_MAX_SLOPE = 0.12
FLOODED_GRASS_DRY_WET_MAX_RATIO = 0.4


def refine_grasslands(out, *, elev, treeline_m, slope, climate, aridity,
                      seasonal_flood=None, polar_warmest_c=None, above_line=None):
    """Refine open hosts; retain mixed grass, cold steppe and dry savanna.

    Rain thresholds are authoring approximations within already open,
    nonpolar hosts, not a global replacement for fire/grazing ecology. The
    middle rainfall band stays temperate grassland. Upland grass requires a
    growing summer and gentler terrain near the local treeline. Flooded grass
    uses a broad river/delta footprint plus a wet/dry climate contrast; it is
    seasonal inundation *potential*, not observed flood duration.

    ``above_line`` is ground over the tree line's height that a warm summer
    kept out of the alpine zone (`treeline_height_m`): near the line it is
    upland grass as the alpine ground there would have been.
    """
    idx = BIOME_INDEX
    out = np.asarray(out, dtype=np.int16).copy()
    temperate = out == idx["temperate_grass"]
    rain = np.asarray(climate.precip_annual)
    warm_rain = np.asarray(climate.precip_warm_season)
    cold_rain = np.asarray(climate.precip_cold_season)
    share = getattr(climate, "precip_warm_half_share", None)
    if share is None:
        share = warm_rain / np.maximum(warm_rain + cold_rain, 1e-9)
    out[temperate & (rain <= PRAIRIE_SHORT_MAX_MM)] = idx["short_grass_prairie"]
    out[temperate & (rain >= PRAIRIE_TALL_MIN_MM)
        & (share >= PRAIRIE_WARM_RAIN_MIN_SHARE)] = idx["tall_grass_prairie"]
    open_host = np.isin(out, [idx[key] for key in GRASSLAND_CLASSES
                            if key != "flooded_grassland"])
    upland_host = open_host | (out == idx["alpine"])
    if above_line is not None:
        upland_host = upland_host | np.asarray(above_line, dtype=bool)
    montane = (upland_host & (elev >= MONTANE_MIN_ELEVATION_M)
               & (treeline_m > 300.0)
               & (elev >= treeline_m - MONTANE_TREE_MARGIN_M)
               & (elev <= treeline_m + MONTANE_TREE_MARGIN_M)
               & (climate.temp_warmest >= (POLAR_WARMEST_C if polar_warmest_c is None
                                           else polar_warmest_c))
               & (climate.temp_warmest < MONTANE_MAX_WARMEST_C)
               & (slope < MONTANE_MAX_SLOPE) & (aridity >= 0.5))
    out[montane] = idx["montane_grassland"]
    if seasonal_flood is not None:
        out[(out == idx["marsh"]) & seasonal_flood] = idx["flooded_grassland"]
    return out

#: Standing-water, peat and tidal wetland classes. Seasonal flooded-grassland
#: potential remains an open grass interpretation; its partial waterlogging
#: is declared separately in biome_traits, not evidence of permanent marsh.
WETLAND_CLASSES = ("marsh", "swamp", "bog", "salt_marsh", "mangrove")

#: Mediterranean woodland grows where the soil's water balance has the
#: Mediterranean shape (Thornthwaite and Mather 1955): the warmest season
#: leaves at least this share of its demand unmet (Csa and Csb sit at a
#: median 0.6-0.8 in the Earth-like cohort; the summer-wet Cwa at zero) ...
MEDITERRANEAN_SUMMER_DEFICIT = 0.7
#: ... and the coldest season's rain holds the soil at least this full, on
#: average over the season: the summer starts from a winter's store.
MEDITERRANEAN_WINTER_STORAGE = 0.5
#: Canopy closes with the share of the year's evaporative demand the soil
#: meets: open below the first, closed above the second. Closed forest
#: holds its year's deficit to a small share of demand (Stephenson 1990,
#: *American Naturalist* 135:649).
#: These three and :data:`PEAT_SUMMER_DEFICIT_MAX` were set on the bucket
#: that only overflowed; the soil that feeds the rivers sheds saturated
#: water before it can evaporate, so it reads drier. They were moved to keep
#: the Köppen agreement, the Cs recall and the mean canopy of four test
#: worlds (docs/scientific-evidence/runoff-ratio-2026-10-16). The demand
#: became Priestley and Taylor's, from the season's net radiation, which asks
#: more of a sunny summer than Thornthwaite's temperature index did and less
#: of a cloudy one; they were moved again for the same three
#: (docs/scientific-evidence/land-evaporation-2026-10-16).
CANOPY_EVAPORATIVE_FRACTION = (0.17, 0.68)

#: Köppen's polar line: where no month reaches this (°C) the classification
#: draws tundra, polar desert or ice, and no crop ripens
#: (civilization.too_cold_to_farm reads the same line).
POLAR_WARMEST_C = 10.0
#: Köppen's ice-cap line (EF, world/koppen.py): where the warmest season
#: stays below this (°C) the ground is ice, on the polar lowlands and above
#: the tree line alike. The lowlands once waited for -2 °C, so a cell whose
#: summer stayed a degree below freezing was labelled an ice-cap climate
#: and drawn as green tundra (docs/scientific-evidence/ice-line-2026-11-12).
ICE_CAP_WARMEST_C = 0.0
#: How far over the polar line (°C) a summer may run and still stand above
#: the tree line. The alpine zone is drawn where the ground rises past a
#: height that falls with latitude (`alpine_ground`), which is Earth's tree
#: line only while Earth's summers come with it: on a desert planet the
#: plains at 70° are 1,100 m high with 21 °C summers, and the height rule
#: drew a belt of bare alpine rock round both poles; a pangaea's lake-strewn
#: lowlands at 68° (Dwa, 22 °C summers) went the same way. Real tree lines
#: sit near a 10 °C warmest month; five degrees over it no summer is cold
#: enough to keep the trees out, so the ground keeps its climate's class.
ALPINE_SUMMER_MARGIN_C = 5.0
#: The classes drawn only where no month reaches ``POLAR_WARMEST_C``.
POLAR_CLASSES = ("tundra", "polar_desert", "ice_cap")
#: Warm of the polar line, a coldest month below this (°C) is the boreal
#: zone (taiga, cold steppe, cold desert) rather than the temperate one.
BOREAL_COLDEST_C = -8.0
#: Köppen's cold steppe (BSk) between the boreal line and the temperate
#: grassland: open ground that is Köppen-dry (aridity under 1, rain alone
#: short of the dry line, not grass only because trees close in slowly)
#: and cold, by a winter month under Köppen's snowy-winter line or no month
#: reaching his cool-summer 18 °C (k′). The Kazakh and Mongolian steppes,
#: the northern Great Plains and the Patagonian steppe, whose winters are
#: mild but whose summers never warm, are cold steppe; the short-grass
#: prairie of a mild-wintered plain is not.
COLD_STEPPE_COLDEST_C = -3.0
COLD_STEPPE_WARMEST_C = 18.0


def cold_steppe_climate(t_cold, t_hot):
    """Where open, dry ground warm of the boreal line is cold steppe rather
    than temperate grassland (``COLD_STEPPE_COLDEST_C``,
    ``COLD_STEPPE_WARMEST_C``)."""
    return ((np.asarray(t_cold) < COLD_STEPPE_COLDEST_C)
            | (np.asarray(t_hot) < COLD_STEPPE_WARMEST_C))


#: Classes the classification draws on both sides of the line: bare rock
#: above the tree line, and the wetlands a cool summer still grows (bog and
#: salt marsh need a 5 °C summer, a marsh only standing water). Every other
#: land class needs a month at or above ``POLAR_WARMEST_C``.
EITHER_SIDE_CLASSES = ("alpine", "marsh", "bog", "salt_marsh")
_POLAR_CLASS_IDS = frozenset(BIOME_INDEX[key] for key in POLAR_CLASSES)
_EITHER_SIDE_IDS = frozenset(BIOME_INDEX[key] for key in EITHER_SIDE_CLASSES)


def too_cold_to_farm_cells(warmest, biome_id=None):
    """Cells too cold to ripen a crop: no month reaches ``POLAR_WARMEST_C``,
    or the map draws tundra, polar desert or ice there. The cell-by-cell
    form of civilization.too_cold_to_farm, which the settlement kind, its
    goods and its city plan read; the Agricultural calendar reads this."""
    cold = np.asarray(warmest, dtype=float) < POLAR_WARMEST_C
    if biome_id is not None:
        cold = cold | np.isin(np.asarray(biome_id), list(_POLAR_CLASS_IDS))
    return cold


def on_polar_side(biome_ids, polar):
    """Whether each class is one the classification draws on the polar
    (``polar`` true) or the warm side of the polar line. ``polar`` is one
    flag for every class, or a mask beside them, cell by cell (regional
    refinement's fine cells, each with its own warmest month)."""
    ids = np.asarray(biome_ids)
    polar_class = np.isin(ids, list(_POLAR_CLASS_IDS))
    return np.isin(ids, list(_EITHER_SIDE_IDS)) | (polar_class == np.asarray(polar, dtype=bool))


def _smooth_compiled(grid, out, mutable, polar, first_land, passes):
    """The passes below, compiled (world/ground_kernel.py), on a globe's
    own grid, whose eight neighbours the surface topology already holds;
    None to run them in NumPy."""
    from . import ground_kernel
    from .sphere import Grid
    if type(grid) is not Grid or out.shape != (grid.h, grid.w) or not ground_kernel.available():
        return None
    from .surface_topology import neighbours
    side = np.array([0 if polar is None or biome in _EITHER_SIDE_IDS
                     else 1 if biome in _POLAR_CLASS_IDS else 2
                     for biome in range(first_land, len(BIOMES))], dtype=np.uint8)
    return ground_kernel.biome_smooth(neighbours(grid)[:8], out, mutable, polar, first_land,
                                      len(BIOMES), side, passes)


def smooth_biome_boundaries(grid, biome_id, mutable_land, passes=1, polar=None):
    """Remove isolated categorical pixels without moving physical coastlines.

    This is deliberately not a blur. A cell changes only when at most one of
    its eight neighbours agrees and a plurality of at least three neighbours
    agrees on a single *land* biome. Oceans, lakes and salt pans therefore
    cannot eat small islands, while coherent narrow ecotones and mountain belts
    survive because their cells agree along the feature.

    ``polar`` marks the cells where no month reaches ``POLAR_WARMEST_C``.
    Given it, a cell only takes a class drawn on its own side of that line:
    tundra, polar desert and ice only where it is polar, and the classes that
    need a month at 10 °C (forest, steppe, desert, ...) only where it is not.
    Without it a lone cell a few tenths of a degree above the line took the
    tundra around it, and one just below it the forest around it, so the map
    and the cell's own climate disagreed about whether anything could ripen.
    """
    out = np.asarray(biome_id, dtype=np.int16).copy()
    mutable = np.asarray(mutable_land, dtype=bool)
    first_land = BIOME_INDEX["ice_cap"]
    if polar is not None:
        polar = np.asarray(polar, dtype=bool)
    compiled = _smooth_compiled(grid, out, mutable, polar, first_land, passes)
    if compiled is not None:
        return compiled
    for _ in range(max(0, int(passes))):
        neighbours = grid.neighbors8(out)
        agreement = (neighbours == out[None, :, :]).sum(axis=0, dtype=np.uint8)
        # A count fits eight neighbours. Keep the first maximum (the old
        # stack's argmax) without holding a count plane for every biome.
        winner_count = np.zeros(out.shape, dtype=np.uint8)
        winner = np.full_like(out, first_land)
        for biome in range(first_land, len(BIOMES)):
            count = (neighbours == biome).sum(axis=0, dtype=np.uint8)
            if polar is not None and biome not in _EITHER_SIDE_IDS:
                own_side = polar if biome in _POLAR_CLASS_IDS else ~polar
                count[~own_side] = 0
            better = count > winner_count
            np.copyto(winner_count, count, where=better)
            winner[better] = biome
        replace = mutable & (agreement <= 1) & (winner_count >= 3)
        if not replace.any():
            break
        out = np.where(replace, winner, out).astype(np.int16)
    return out


#: The two classes a small, isolated dry patch is folded out of.
DESERT_CLASSES = ("hot_desert", "cold_desert")
_RING = np.array([(dy, dx) for dy in (-1, 0, 1) for dx in (-1, 0, 1) if dy or dx])


def fold_small_deserts(grid, biome_id, mutable_land, steppe_for, min_area_km2,
                       polar=None):
    """Deserts too small to be a region become the dry country around them.

    Köppen's dry threshold is a knife edge, and an interior whose rainfall
    hovers near it comes out as a mosaic: county-sized patches of desert
    speckled through steppe and grassland, dozens to a continent. On a map
    of a world those are not deserts, they are the dry heart of the steppe.
    Each connected desert patch smaller than ``min_area_km2`` takes the
    plurality class of the land touching it, or its zone's steppe when
    nothing but water or desert touches it. Large deserts are untouched,
    and so are the physical fields this reads: the aridity index is exact
    everywhere, this is the classification's own scale of coherence.

    ``polar`` (cells where no month reaches ``POLAR_WARMEST_C``), given, keeps
    the fold on the patch's side of the polar line, as in
    `smooth_biome_boundaries`: a cold desert with a 10 °C summer does not
    become the polar desert or tundra beside it.
    """
    from .analysis import label_components
    out = np.asarray(biome_id, dtype=np.int16).copy()
    if min_area_km2 <= 0.0:
        return out
    mutable = np.asarray(mutable_land, dtype=bool)
    desert = mutable & np.isin(out, [BIOME_INDEX[name] for name in DESERT_CLASSES])
    if not desert.any():
        return out
    labels, components = label_components(grid, desert)
    height, width = out.shape
    for component in components:
        if component["area_km2"] >= min_area_km2:
            continue
        cells = component["cells"]
        rows = cells[:, 0][:, None] + _RING[:, 0][None, :]
        cols = (cells[:, 1][:, None] + _RING[:, 1][None, :]) % width
        inside = (rows >= 0) & (rows < height)
        rows, cols = rows[inside], cols[inside]
        ring = (labels[rows, cols] != component["id"]) & mutable[rows, cols] & ~desert[rows, cols]
        around = out[rows[ring], cols[ring]]
        if polar is not None:
            around = around[on_polar_side(around, bool(np.mean(polar[cells[:, 0], cells[:, 1]]) > 0.5))]
        if around.size:
            winner = int(np.bincount(around).argmax())
        else:
            winner = int(np.bincount(steppe_for[cells[:, 0], cells[:, 1]]).argmax())
        out[cells[:, 0], cells[:, 1]] = winner
    return out


KOPPEN_WARM_HALF_SHARE = 0.70
KOPPEN_COLD_HALF_SHARE = 0.70


def koppen_offset(cfg, climate):
    """The seasonality term in Köppen's dry-climate threshold R = 20T + offset.

    Köppen asks a single question: does at least 70% of the year's rain fall in
    the warm half-year, at least 70% in the cold half-year, or neither? Warm-wet
    ground needs far more rain to escape being classed as dry, because it
    evaporates as it lands; cold-wet ground needs none of that allowance.

    The original implementation asked a different question and mapped the answer
    to the wrong constant:

        warm_biased = p_wet > 1.7 * p_dry                       # seasonality
        offset = where(warm_biased, 280, 140)
        offset = where(p_dry > 0.85 * p_wet, 0, offset)         # evenness -> 0

    The second test is true exactly when the driest season is within 15% of the
    wettest — the definition of an *even* distribution — yet it assigned the
    cold-season constant of 0. Evenly-watered ground therefore got the lowest
    possible threshold and came out systematically wetter than Köppen would
    have it, while genuinely cold-season-wet ground never got the 0 at all.
    Neither test looked at when the rain actually arrived, which is the only
    thing the rule is about.
    """
    share = getattr(climate, "precip_warm_half_share", None)
    if share is None:
        # A climate object from before the half-year split existed. Fall back
        # to "evenly distributed", the middle constant, rather than guessing.
        return np.full(np.shape(climate.precip_annual),
                       float(cfg.koppen_offset_even_mm))
    return np.where(
        share >= KOPPEN_WARM_HALF_SHARE, cfg.koppen_offset_summer_mm,
        np.where(share <= 1.0 - KOPPEN_COLD_HALF_SHARE,
                 cfg.koppen_offset_winter_mm, cfg.koppen_offset_even_mm))


def dry_line(cfg, climate, temp=None):
    """Köppen's dry-climate threshold ``R = 20T + offset`` in mm a year,
    floored at 60 and scaled by ``dry_line_scale``. Rain under half of it is
    desert and under all of it steppe. Every reader of the dryness test takes
    the line from here, so moving it moves the deserts, the desert ground and
    the dunes together; at 1 it is Köppen's own line. ``temp`` stands in for
    the climate's annual mean where a caller has steered it."""
    t = climate.temp_annual if temp is None else temp
    line = np.maximum(20.0 * t + koppen_offset(cfg, climate), 60.0)
    return line * float(getattr(cfg, "dry_line_scale", 1.0))


#: Where the biomes draw their lines, as Advanced's Rules of the world name
#: them (world/config.py), with the constant each one stands for at Earth's
#: default: the module constants stay the reference the other readers use.
BIOME_LINE_FIELDS = {
    "tundra": ("tundra_line_c", POLAR_WARMEST_C),
    "ice": ("ice_line_c", ICE_CAP_WARMEST_C),
    "boreal": ("boreal_line_c", BOREAL_COLDEST_C),
    "tropical": ("tropical_line_c", 17.0),
    "hot_desert": ("hot_desert_line_c", 12.0),
    "mediterranean": ("mediterranean_summer_c", 19.0),
    "desert": ("desert_line_share", 0.5),
    "grassland": ("grassland_line_share", 1.0),
}


def biome_lines(cfg):
    """The classifier's boundary lines for ``cfg``, each at its Earth value
    where the config does not say. Ice stays below the tundra line and the
    desert line below the grassland one, whatever an author sets."""
    lines = {
        "tundra": float(getattr(cfg, "tundra_line_c", POLAR_WARMEST_C)),
        "ice": float(getattr(cfg, "ice_line_c", ICE_CAP_WARMEST_C)),
        "boreal": float(getattr(cfg, "boreal_line_c", BOREAL_COLDEST_C)),
        "tropical": float(getattr(cfg, "tropical_line_c", 17.0)),
        "hot_desert": float(getattr(cfg, "hot_desert_line_c", 12.0)),
        "mediterranean": float(getattr(cfg, "mediterranean_summer_c", 19.0)),
        "desert": float(getattr(cfg, "desert_line_share", 0.5)),
        "grassland": float(getattr(cfg, "grassland_line_share", 1.0)),
    }
    lines["ice"] = min(lines["ice"], lines["tundra"])
    lines["desert"] = min(lines["desert"], lines["grassland"])
    return lines


def treeline_height_m(grid, cfg, t_hot=None) -> np.ndarray:
    """The height (m) the alpine zone starts above: ``treeline_base_m`` at
    the equator, less ``treeline_fall_m_per_deg`` each degree, and nowhere
    where the warmest season ``t_hot`` is :data:`ALPINE_SUMMER_MARGIN_C`
    over the world's polar line (see that constant)."""
    from .disc_shape import treeline_lat_deg
    height = (float(cfg.treeline_base_m) - float(cfg.treeline_fall_m_per_deg)
              * treeline_lat_deg(grid.lat2d_deg, cfg))
    if t_hot is None:
        return height
    warm = np.asarray(t_hot, dtype=float) >= biome_lines(cfg)["tundra"] + ALPINE_SUMMER_MARGIN_C
    return np.where(warm, np.inf, height)


#: The map-reading classes a biome guide can set, and how much each one
#: thickens (above 1) or thins (below 1) the canopy under it.
PAINTED_WOODLAND = {"forest": 3.0, "wetland": 1.2, "grassland": 0.45,
                    "desert": 0.2, "tundra": 0.35, "ice": 0.1}


def painted_woodland(classes, class_ids):
    """A woodland multiplier from a biome guide's classes (1 where it says
    nothing), so painted forest closes its canopy and painted desert opens it."""
    from .map_reading import cover_class
    raster = np.asarray(classes)
    factor = np.ones(raster.shape, dtype=float)
    for index, name in enumerate(class_ids or ()):
        # A Köppen guide's zone thickens or thins the canopy as its cover does.
        name = cover_class(name)
        if name in PAINTED_WOODLAND:
            factor[raster == index] = PAINTED_WOODLAND[name]
    return factor


def follow_painted(out, mutable, classes, class_ids, *, t_ann, t_hot, t_cold,
                   p_ann, p_dry, summer_dry, cfg, moisture=None):
    """Biomes where a biome guide painted them.

    The class says what grows; the simulated climate says which kind: painted
    forest is taiga in the cold, rainforest or monsoon forest in the tropics,
    temperate rainforest, Mediterranean woodland or broadleaf forest between.
    Mountains, water and unclassed land are left to the simulation.
    """
    from .map_reading import cover_class
    raster = np.asarray(classes)
    lines = biome_lines(cfg)
    polar = t_hot < lines["tundra"]
    boreal = ~polar & (t_cold < lines["boreal"])
    tropical = t_cold >= lines["tropical"]
    temperate = ~polar & ~boreal & ~tropical
    idx = BIOME_INDEX
    for index, name in enumerate(class_ids or ()):
        cells = mutable & (raster == index)
        if not cells.any():
            continue
        # A Köppen guide's zone ("koppen:Dfb") is followed as its cover.
        name = cover_class(name)
        if name == "ice":
            chosen = np.full(out.shape, idx["ice_cap"])
        elif name == "tundra":
            chosen = np.where(p_ann < 150.0, idx["polar_desert"], idx["tundra"])
        elif name == "desert":
            chosen = np.where(t_ann < lines["hot_desert"], idx["cold_desert"], idx["hot_desert"])
        elif name == "grassland":
            cold = polar | boreal | cold_steppe_climate(t_cold, t_hot)
            chosen = np.where(tropical, idx["savanna"],
                              np.where(cold, idx["cold_steppe"], idx["temperate_grass"]))
        elif name == "forest":
            tropical_forest = np.where(p_dry < cfg.tropical_wet_floor_mm,
                                       idx["monsoon_forest"], idx["tropical_rain"])
            temperate_forest = np.where(
                p_ann > cfg.temperate_rain_mm, idx["temperate_rain"],
                np.where(summer_dry & (t_hot > lines["mediterranean"]), idx["mediterranean"],
                         idx["temperate_forest"]))
            chosen = np.where(polar | boreal, idx["taiga"],
                              np.where(tropical, tropical_forest, temperate_forest))
        elif name == "wetland":
            # The guide says waterlogged; the climate says which kind, by the
            # same rule the simulation uses on its own wetlands.
            chosen = wetland_kind(out, t_hot=t_hot, moisture=moisture)
        else:
            continue
        out = np.where(cells, chosen, out)
    return out


# ---- wetlands ---------------------------------------------------------------
#
# A wetland is ground where water sits at or above the surface long enough to
# decide what grows, and the four kinds are told apart by two questions
# (Keddy, *Wetland Ecology*, 2010; the Canadian Wetland Classification System,
# National Wetlands Working Group 1997): does the water come from rain alone or
# from rivers, lakes and the sea, and does it grow trees or not?
#
#   bog         peat built by a climate that rains more than it can evaporate,
#               cool enough that dead plants rot slower than they grow
#   marsh       herbaceous: reeds and sedges on floodplains, lake shores, deltas
#   swamp       forested: the same flooded ground where the climate grows trees
#               and summers are hot
#   salt marsh  the vegetated upper tidal flat where mangroves do not grow
#
# A fen is a peatland fed by groundwater rather than rain. Bog and fen lie side
# by side in one mire complex -- a raised bog and the lagg fen round its edge --
# a few hundred metres apart, and telling them apart takes the water's
# chemistry, which no field here carries. On a grid whose cells are tens of
# kilometres across that is one class, so fens are counted with bogs, and a
# river-fed wetland outside peat country is a marsh.

#: Holdridge's potential evapotranspiration: 58.93 mm a year per degree of
#: biotemperature (Holdridge 1947, *Science* 105:367; *Life Zone Ecology*
#: 1967). It asks only for temperature, which is what makes it usable here,
#: and it is the ratio behind Holdridge's humidity provinces.
HOLDRIDGE_PET_MM_PER_C = 58.93
#: Peat builds where the year's rain outruns what warmth can evaporate by
#: half again: Holdridge's humid province spans indices 1-2 and his per-humid
#: 2-4. By this measure the raised bogs of the north German plain and the West
#: Siberian lowland sit near 1.5 and the blanket bogs of western Ireland and
#: Scotland above 2 (our estimates from their station normals), so 1.5 is the
#: floor for a bog on flat ground.
BOG_MOISTURE_INDEX = 1.5
#: A summer whose soil cannot meet this share of its demand dries the peat,
#: however wet the year: the raised bog's water table stays within a few
#: decimetres of the surface through the summer (Charman 2002, *Peatlands
#: and Environmental Change*), and no bog builds under a Mediterranean one.
PEAT_SUMMER_DEFICIT_MAX = 0.4
#: Blanket bog climbs slopes only in a hyper-oceanic climate (Lindsay et al.
#: 1988, *The Flow Country*); above this index a bog may lie on twice the grade.
BLANKET_BOG_MOISTURE_INDEX = 2.5
#: Grades, in m/m across a cell, below which rain cannot drain faster than it
#: arrives. Measured on a twelve-world cohort, bogs then cover a median
#: quarter (13-34%) of the boreal, tundra and bog country, against about a
#: sixth for peatland across Earth's northern lands (Hugelius et al. 2020,
#: *PNAS* 117:20438; Xu et al. 2018, *Catena* 160:134); see
#: docs/scientific-evidence/wetlands-2026-09-28.
BOG_MAX_SLOPE = 0.0015
BLANKET_BOG_MAX_SLOPE = 0.003
#: A bog needs a growing season to make peat at all: below this warmest-month
#: mean the ground is high-Arctic tundra or polar desert, where plants add too
#: little each summer to build a peat layer.
BOG_WARMEST_MIN_C = 5.0
#: Hot summers (Köppen's "a" subtype) are where flooded ground grows swamp
#: forest -- cypress and tupelo, the tropical swamp forests -- rather than
#: peat; cooler-summer floodplains are marsh, or bog and fen where it rains
#: enough to make peat.
SWAMP_WARMEST_MIN_C = 22.0
#: Tropical peat-swamp domes form only on the flattest coastal and interfluve
#: plains (Page et al. 2011, *Global Change Biology* 17:798).
PEAT_SWAMP_MAX_SLOPE = 0.0005
#: A floodplain is a wetland where it covers a real share of the country and
#: the river has almost no fall left: the Sudd, the Pantanal and the Amazon's
#: várzea fall a few centimetres to a few tens of centimetres a kilometre
#: (10^-5 to 10^-4). The floodplain width is the hydrology's own
#: (`Hydrology._characterize_reaches`), which already grows with discharge and
#: shrinks with confinement; see `floodplain_share` for the reach.
FLOODPLAIN_WETLAND_SHARE = 0.12
FLOODPLAIN_REACH_KM = 60.0
FLOODPLAIN_WETLAND_SLOPE = 0.0006
#: Through a desert a river keeps a marsh only on the flattest ground on
#: Earth: the Mesopotamian marshes and the inner Niger delta fall a few
#: centimetres a kilometre, while the Nile through Nubia, steeper and confined
#: in its valley, has none.
DESERT_FLOODPLAIN_SLOPE = 0.0002
#: A lake's flat, low shore grows a fringe of reed and sedge.
LAKE_FRINGE_MAX_SLOPE = 0.001
#: Settled water (lake routing model 2) that spreads level over at least this
#: share of a cell -- a closed hollow's flat floor, or a lake's shore at
#: exactly its level -- without the depth to draw as open water. Water
#: standing over most of the ground is a wetland, whatever grade it sits on.
STANDING_WATER_WETLAND_SHARE = 0.5
#: A delta plain is wetland from its mouth inland across its fan, where it is
#: still within a few tens of metres of the sea.
DELTA_PLAIN_MAX_ELEVATION_M = 25.0
DELTA_PLAIN_MAX_SLOPE = 0.002
#: Salt marsh is widest on meso- and macro-tidal coasts, where the tide
#: carries mud onto a broad flat (Allen 2000, *Quaternary Science Reviews*
#: 19:1155), and in estuaries, where a river brings the mud itself. Global salt
#: marsh is about 55,000 km^2 (Mcowen et al. 2017, *Biodiversity Data Journal*
#: 5:e11764), so only those coasts dominate a map cell.
SALT_MARSH_MIN_RANGE_M = 2.0
ESTUARY_MIN_RANGE_M = 1.0

#: What each wetland does to the canopy over it. A swamp is forest standing in
#: water; a bog carries scattered, stunted trees at most; a marsh is reeds;
#: a salt marsh is bare of trees.
WETLAND_CANOPY = {"marsh": 0.3, "bog": 0.5, "salt_marsh": 0.1}

#: Classes a bog may form in: cold and cool-temperate country with trees or
#: tundra over it. Deserts, ice, bare rock above the tree line and the tropics
#: are not bog country.
_BOG_HOSTS = ("tundra", "taiga", "cold_steppe", "temperate_forest",
              "temperate_rain", "temperate_grass")
#: Classes whose climate grows closed forest: flooded, they are swamp.
_FOREST_HOSTS = ("temperate_forest", "temperate_rain", "monsoon_forest",
                 "tropical_rain")
#: Classes no river-fed wetland replaces: ice, polar desert, bare rock above
#: the tree line, and the wetlands already there.
_NOT_WETLAND = ("ice_cap", "polar_desert", "alpine", "mangrove", "marsh",
                "swamp", "bog", "salt_marsh")


def biotemperature(climate):
    """Holdridge's biotemperature, °C: the year's mean with cold seasons at 0.

    From the solved seasons when the climate has them, weighted by their
    length; otherwise from the coldest, mean and warmest months. Seasons above
    30 °C are held at 30, where a longer growing day stops meaning more
    evaporation.
    """
    seasons = getattr(climate, "seasons", None)
    if seasons:
        temps = np.stack([np.asarray(season["temperature"], dtype=float)
                          for season in seasons.values()])
        weights = getattr(climate, "season_weights", None)
        weights = np.asarray(np.ones(len(temps)) if weights is None else weights,
                             dtype=float)
        weights = weights / max(float(weights.sum()), 1e-9)
        return np.tensordot(weights, np.clip(temps, 0.0, 30.0), axes=1)
    samples = (climate.temp_coldest, climate.temp_annual,
               climate.temp_warmest, climate.temp_annual)
    return np.mean([np.clip(np.asarray(t, dtype=float), 0.0, 30.0)
                    for t in samples], axis=0)


def moisture_index(climate, summer_deficit=None):
    """Rain over Holdridge's potential evapotranspiration, dimensionless.

    Above 1 the year brings more water than warmth can lift back out; a bog
    needs about 1.5. This is not the Köppen aridity ratio the classifier
    uses for deserts, which measures dryness against a threshold and says
    nothing about a surplus.

    ``summer_deficit`` is the share of the warmest season's demand its soil
    cannot meet (world/soil_water.py). Peat needs its water table through
    the summer; where the soil cannot meet half of it, the surplus a wet
    winter brings runs off and the index is held at 1: no lasting surplus.
    """
    pet = HOLDRIDGE_PET_MM_PER_C * biotemperature(climate)
    index = np.asarray(climate.precip_annual, dtype=float) / np.maximum(pet, 30.0)
    if summer_deficit is not None:
        index = np.where(np.asarray(summer_deficit) >= PEAT_SUMMER_DEFICIT_MAX,
                         np.minimum(index, 1.0), index)
    return index


def wetland_kind(host, *, t_hot, moisture=None):
    """Which wetland flooded ground becomes, from the climate over it.

    ``host`` is the class the ground would be dry. A cool, per-humid climate
    makes peat (bog and fen); hot summers under forest make swamp; anything
    else floods as marsh.
    """
    idx = BIOME_INDEX
    host = np.asarray(host)
    t_hot = np.asarray(t_hot, dtype=float)
    humid = (np.ones(host.shape, dtype=bool) if moisture is None
             else np.asarray(moisture) >= BOG_MOISTURE_INDEX)
    peat = (humid & (t_hot < SWAMP_WARMEST_MIN_C) & (t_hot >= BOG_WARMEST_MIN_C)
            & np.isin(host, [idx[k] for k in _BOG_HOSTS]))
    swamp = (t_hot >= SWAMP_WARMEST_MIN_C) & np.isin(
        host, [idx[k] for k in _FOREST_HOSTS])
    return np.where(peat, idx["bog"],
                    np.where(swamp, idx["swamp"], idx["marsh"])).astype(np.int16)


def floodplain_share(grid, river, floodplain_km, cell_km, land):
    """The share of the country around each cell that is river floodplain.

    A river's floodplain is ``floodplain_km`` wide along the channel crossing
    a cell ``cell_km`` across, so it covers that ratio of the cell; averaged
    over the land within ``FLOODPLAIN_REACH_KM`` it is the share of the
    country that floods. Averaging, rather than asking each channel cell,
    is what makes a wetland a region: an inland delta, where channels crowd
    a flat plain, rather than a one-cell ribbon traced along every river.
    It also holds the same at any grid: the reach is kilometres, not cells.
    """
    share = np.where(river, np.asarray(floodplain_km, dtype=float) / cell_km, 0.0)
    ground = np.asarray(land, dtype=float)
    around = grid.smooth_km(share * ground, FLOODPLAIN_REACH_KM)
    return np.where(land, around / np.maximum(
        grid.smooth_km(ground, FLOODPLAIN_REACH_KM), 1e-6), 0.0)


def _delta_plains(grid, land, elev, slope, deltas):
    """Land within reach of a simulated delta's mouth, low and flat."""
    out = np.zeros(land.shape, dtype=bool)
    if not deltas:
        return out
    lat = np.radians(grid.lat2d_deg)
    lon = np.radians(grid.lon2d_deg)
    radius = float(getattr(grid, "radius_km", 6371.0))
    near_sea_level = land & (elev < DELTA_PLAIN_MAX_ELEVATION_M) \
        & (slope < DELTA_PLAIN_MAX_SLOPE)
    # Only the low, flat land can be a delta plain, so each mouth's distance
    # is measured to those cells alone, with their sines and cosines taken
    # once for every mouth: each cell's distance is the same expression.
    cells = np.flatnonzero(near_sea_level)
    if not cells.size:
        return out
    lat_c, lon_c = lat.reshape(-1)[cells], lon.reshape(-1)[cells]
    sin_c, cos_c = np.sin(lat_c), np.cos(lat_c)
    plain = np.zeros(cells.size, dtype=bool)
    for delta in deltas:
        row, col = int(delta["row"]), int(delta["col"])
        lat0, lon0 = lat[row, col], lon[row, col]
        cos_angle = (sin_c * np.sin(lat0)
                     + cos_c * np.cos(lat0) * np.cos(lon_c - lon0))
        distance = radius * np.arccos(np.clip(cos_angle, -1.0, 1.0))
        plain |= distance <= float(delta.get("reach_km", 0.0))
    out.reshape(-1)[cells] = plain
    return out


def wetland_classes(grid, out, land, *, elev, climate, hydro, aridity,
                    moisture=None, cover=1.0, sources=None):
    """Bogs, marshes, swamps and salt marshes over the dry-land classes.

    ``cover`` is `wetland_cover`: how readily water stands. It scales every
    grade a wetland tolerates and the floodplain share it needs, never the
    climate that decides the kind, so at 1 nothing moves.

    ``sources`` is what keeps the ground wet where the water was routed
    elsewhere (a continent map's tiles, world/continent_hydrology.py
    ``WETLAND_SOURCES``: 1 flood, 2 lakeside, 3 delta), found there by these
    same rules; given, the river-, lake- and delta-fed ground is read from
    it rather than measured again here.

    Returns the class map with wetlands written in, and each driver as a mask
    (for the evidence packet and the tests): ``flood`` (a wide floodplain at
    almost no gradient), ``lakeside``, ``delta``, ``paludified`` (a rain-fed
    surplus on ground too flat to shed it), ``tidal`` and ``standing``
    (settled water over most of a cell, too shallow to draw as a lake).
    """
    idx = BIOME_INDEX
    shape = np.shape(out)
    L = np.asarray(land, dtype=bool)
    lake = np.asarray(getattr(hydro, "lake", np.zeros(shape, bool)), dtype=bool)
    salt = np.asarray(getattr(hydro, "salt_pan", np.zeros(shape, bool)), dtype=bool)
    ground = L & ~lake & ~salt
    elev = np.asarray(elev, dtype=float)
    slope = np.asarray(hydro.max_slope, dtype=float)
    t_hot = np.asarray(climate.temp_warmest, dtype=float)
    if moisture is None:
        moisture = moisture_index(climate)
    area = np.broadcast_to(np.asarray(grid.cell_area_km2, dtype=float), shape)
    cell_km = np.sqrt(np.maximum(area, 1e-9))
    open_to_wet = ground & ~np.isin(out, [idx[k] for k in _NOT_WETLAND])

    # River-fed: the floodplain the hydrology already measured.
    river = np.asarray(getattr(hydro, "is_river", np.zeros(shape, bool)), dtype=bool)
    cover = max(float(cover), 1e-6)
    if sources is not None:
        sources = np.asarray(sources)
        flood = sources == 1
        lakeside = (sources == 2) & ~lake
        delta = (sources == 3) & ground
    else:
        floodplain = np.asarray(getattr(hydro, "floodplain_width_km",
                                        np.zeros(shape)), dtype=float)
        flood_grade = cover * np.where(aridity < 0.5, DESERT_FLOODPLAIN_SLOPE,
                                       FLOODPLAIN_WETLAND_SLOPE)
        flood = (floodplain_share(grid, river & L, floodplain, cell_km, L)
                 >= FLOODPLAIN_WETLAND_SHARE / cover) & (slope < flood_grade)
        # A lake's shore, where the country is not a desert: a desert lake is
        # ringed by salt and bare flats, not reeds.
        lakeside = (np.any(grid.neighbors8(lake), axis=0) & ~lake
                    & (slope < cover * LAKE_FRINGE_MAX_SLOPE) & (aridity >= 0.5))
        delta = _delta_plains(grid, ground, elev, slope / cover,
                              getattr(hydro, "deltas", None))
    fed = open_to_wet & (flood | lakeside | delta)
    # Standing water the settled lakes leave too shallow to draw. Bare rock
    # above the tree line holds a high marsh too; ice and polar desert hold
    # it frozen, and a desert's shallow water is salt, not reeds.
    wet_share = np.asarray(getattr(hydro, "shoreline_wet_fraction", np.zeros(shape)),
                           dtype=float)
    standing = (ground & (wet_share >= STANDING_WATER_WETLAND_SHARE) & (aridity >= 0.5)
                & ~np.isin(out, [idx[k] for k in _NOT_WETLAND if k != "alpine"]))

    # Rain-fed: a surplus on ground too flat to shed it. Blanket bog climbs
    # twice the grade in a hyper-oceanic climate; a tropical peat swamp needs
    # the flattest plains there are.
    warm = t_hot >= SWAMP_WARMEST_MIN_C
    # A region map's ground holds its rain in patches finer than the world's
    # cells (region_surface.peat_ground); the world's own ground does not say.
    patches = getattr(hydro, "peat_ground", None)
    kept, wet_grade, warmth = patches or (1.0, 1.0, 0.0)
    surplus = moisture * kept
    grade = np.where(surplus >= BLANKET_BOG_MOISTURE_INDEX,
                     BLANKET_BOG_MAX_SLOPE, BOG_MAX_SLOPE)
    grade = cover * np.where(warm, PEAT_SWAMP_MAX_SLOPE, grade) * wet_grade
    paludified = open_to_wet & (surplus >= BOG_MOISTURE_INDEX) & (slope < grade)

    kind = wetland_kind(out, t_hot=t_hot, moisture=moisture)
    result = np.asarray(out, dtype=np.int16).copy()
    # River- and lake-fed ground takes whichever kind its climate grows.
    result = np.where(fed | standing, kind, result)
    # Rain alone makes a wetland only where it makes peat: bog in the cool
    # country, peat-swamp forest in the hot. A rain-fed surplus on open
    # tropical ground is a wet savanna, not a marsh.
    grown = kind if patches is None else wetland_kind(out, t_hot=t_hot + warmth, moisture=surplus)
    rain_fed = paludified & (grown != idx["marsh"])
    result = np.where(rain_fed, grown, result)

    # The tide: salt marsh on the coasts mangrove does not reach -- temperate
    # and cold ones, and tropical ones too dry for it, as behind the
    # mangroves of north-west Australia (the mangrove rule runs after this
    # and takes the warm, wet ones) -- where the country is not a desert: a
    # desert's tidal flat is a salt crust.
    tidal = np.zeros(shape, dtype=bool)
    tides = getattr(hydro, "tides", None)
    if tides is not None and getattr(tides, "enabled", False):
        tide_range = np.asarray(tides.coastal_range_m, dtype=float)
        mouth = river & (tide_range >= ESTUARY_MIN_RANGE_M)
        tidal = (ground & np.asarray(tides.intertidal, dtype=bool)
                 & ((tide_range >= SALT_MARSH_MIN_RANGE_M) | mouth)
                 & (aridity >= 0.5) & (t_hot >= BOG_WARMEST_MIN_C)
                 & ~np.isin(out, [idx["ice_cap"], idx["polar_desert"], idx["alpine"]]))
        result = np.where(tidal, idx["salt_marsh"], result)
    drivers = {"flood": flood & open_to_wet, "lakeside": lakeside & open_to_wet,
               "delta": delta & open_to_wet, "paludified": rain_fed,
               "tidal": tidal, "standing": standing & ~tidal}
    return result.astype(np.int16), drivers


#: What a drawn region can ask the ground to be, coded 1.. in a raster (0 is
#: nothing). "wetland" leaves the kind to the climate.
WETLAND_WISHES = ("wetland", "marsh", "swamp", "bog", "salt_marsh", "mangrove")


def follow_wetland_wish(out, mutable, wish, *, aridity, t_hot, moisture):
    """Wetlands where an author's words asked for them.

    The words name the kind ("a peat bog", "a cypress swamp"), or leave it to
    the climate ("wetland", "mire"). They are the author's, so they hold on
    any slope, but not over a desert or an ice sheet: a bog written over a
    desert stays a desert, as a forest written over one does, and the region
    reading says so.
    """
    wish = np.asarray(wish)
    idx = BIOME_INDEX
    allowed = (np.asarray(mutable, dtype=bool) & (wish > 0) & (aridity >= 0.5)
               & ~np.isin(out, [idx["ice_cap"], idx["polar_desert"]]))
    if not allowed.any():
        return out
    climate_kind = wetland_kind(out, t_hot=t_hot, moisture=moisture)
    named = np.array([idx[key] if key in idx else -1 for key in WETLAND_WISHES],
                     dtype=np.int16)
    code = np.clip(wish.astype(np.int64) - 1, 0, len(WETLAND_WISHES) - 1)
    chosen = np.where(named[code] >= 0, named[code], climate_kind)
    return np.where(allowed, chosen, out).astype(np.int16)


def _canopy_by_biome(canopy, biome):
    # Open wetlands thin the canopy after smoothing, so a reed bed does
    # not bleed into woodland beside it.
    for key, factor in WETLAND_CANOPY.items():
        canopy = np.where(biome == BIOME_INDEX[key], canopy * factor, canopy)
    return np.where(biome == BIOME_INDEX["flooded_grassland"], canopy * 0.15, canopy)


def classify(grid, cfg, elev, land, climate, hydro, woodland=None, painted=None,
             wetland_wish=None, soil_water=None, wetland_sources=None, *,
             signature_ground=None, habitat_plane=None):
    """Returns (biome_id_map, canopy_density, aridity_index).

    ``woodland`` is an optional per-cell multiplier on ``cfg.forest_cover``:
    where a described region or a painted stroke asks for more forest (above 1)
    or a clearing (below 1).

    ``painted`` is a biome guide's class raster on this grid,
    ``{"classes": uint8 raster, "class_ids": [...]}``: its classes become the
    biomes (see follow_painted), after the simulation's own smoothing so a
    small painted desert is not folded away.

    ``wetland_wish`` is where drawn regions asked for a wetland: a raster of
    codes into ``WETLAND_WISHES`` (0 where nothing was asked), see
    `follow_wetland_wish`.

    ``soil_water`` is the year's soil-water balance (world/soil_water.py),
    solved here from the climate's seasons when not given. Köppen's dry line
    stays the desert and steppe test; the balance decides what the humid side
    grows: a Mediterranean summer drought, how closed the canopy is, and
    whether a wet year still has the summer water table peat needs.

    ``wetland_sources`` is what keeps the ground wet, routed elsewhere (see
    `wetland_classes`).

    ``signature_ground`` receives the pre-author biome and canopy for range
    readers when signature rules are active. ``habitat_plane`` supplies the
    physical spacing of a fine frame or a flat map.
    """
    if soil_water is None:
        from .soil_water import solve as solve_soil_water
        soil_water = solve_soil_water(grid, cfg, climate, land)
    t_ann = climate.temp_annual
    t_hot = climate.temp_warmest
    t_cold = climate.temp_coldest
    p_ann = climate.precip_annual
    p_dry = climate.precip_driest
    p_wet = climate.precip_wettest

    b = np.full(elev.shape, BIOME_INDEX["ocean"], dtype=np.int16)

    # ---- water ---------------------------------------------------------
    sea = ~land
    shelf = sea & (elev > -cfg.shelf_sea_depth_m)
    reef = shelf & (elev > -cfg.reef_max_depth_m) & (climate.temp_annual > cfg.reef_min_temp_c)
    b[sea] = BIOME_INDEX["ocean"]
    b[shelf] = BIOME_INDEX["shelf"]
    b[reef] = BIOME_INDEX["reef"]

    # ---- how dry is it, really -----------------------------------------
    threshold = dry_line(cfg, climate, t_ann)
    aridity = p_ann / np.maximum(threshold, 1e-6)     # <0.5 desert, <1 steppe

    # How readily trees close in (``forest_cover``, and anything an author
    # painted): it scales the moisture woodland sees, never the desert test,
    # so a greener world keeps its deserts and at 1 nothing moves.
    wood = float(getattr(cfg, "forest_cover", 1.0))
    if woodland is not None:
        wood = wood * np.asarray(woodland, dtype=float)
    wooded_aridity = aridity * wood

    # Where the biomes draw their lines (Advanced, Rules of the world; at
    # their defaults Köppen's and Earth's). Rain under ``desert_line_share``
    # of the dry line is desert, under ``grassland_line_share`` of it (as
    # the woodland sees it) open steppe and grass rather than forest.
    lines = biome_lines(cfg)
    desert = aridity < lines["desert"]
    steppe = (aridity >= lines["desert"]) & (wooded_aridity < lines["grassland"])

    seasonality = (p_wet - p_dry) / np.maximum(p_wet + p_dry, 1e-6)

    # ---- the tree ------------------------------------------------------
    polar = t_hot < lines["tundra"]
    boreal = ~polar & (t_cold < lines["boreal"])
    tropical = t_cold >= lines["tropical"]
    temperate = ~polar & ~boreal & ~tropical

    L = land
    out = b

    # Polar
    ice = L & polar & (t_hot < lines["ice"])
    out = np.where(L & polar, BIOME_INDEX["tundra"], out)
    out = np.where(L & polar & desert, BIOME_INDEX["polar_desert"], out)
    out = np.where(ice, BIOME_INDEX["ice_cap"], out)

    # Boreal
    out = np.where(L & boreal, BIOME_INDEX["taiga"], out)
    out = np.where(L & boreal & steppe, BIOME_INDEX["cold_steppe"], out)
    out = np.where(L & boreal & desert, BIOME_INDEX["cold_desert"], out)

    # Which season the rain arrives in, as the soil carries it: the
    # Mediterranean signature is a winter that refills the soil and a summer
    # it cannot carry. Monsoon country, wet in summer and dry in winter, and
    # even rain of the same total both fail it.
    summer_dry = ((soil_water.summer_deficit_share >= MEDITERRANEAN_SUMMER_DEFICIT)
                  & (soil_water.winter_storage >= MEDITERRANEAN_WINTER_STORAGE))

    # Temperate
    med = temperate & summer_dry & (t_hot > lines["mediterranean"])
    wet_temp = temperate & (p_ann > cfg.temperate_rain_mm)
    out = np.where(L & temperate, BIOME_INDEX["temperate_forest"], out)
    out = np.where(L & wet_temp, BIOME_INDEX["temperate_rain"], out)
    out = np.where(L & med, BIOME_INDEX["mediterranean"], out)
    out = np.where(L & temperate & steppe, BIOME_INDEX["temperate_grass"], out)
    cold_open = temperate & cold_steppe_climate(t_cold, t_hot)
    out = np.where(L & cold_open & steppe & (aridity < lines["grassland"]),
                   BIOME_INDEX["cold_steppe"], out)
    out = np.where(L & temperate & desert & (t_ann < lines["hot_desert"]),
                   BIOME_INDEX["cold_desert"], out)
    out = np.where(L & temperate & desert & (t_ann >= lines["hot_desert"]),
                   BIOME_INDEX["hot_desert"], out)

    # Tropical, following Koeppen's A-group split. The distinction is absolute,
    # not proportional: rainforest survives because even its driest season stays
    # above roughly 60 mm/month, however much falls in the wet season. A ratio
    # test instead classifies the entire equatorial belt as monsoon, because the
    # ITCZ crossing overhead twice a year always leaves a relative minimum.
    wet_floor = cfg.tropical_wet_floor_mm       # mm/yr rate ~ 60 mm/month
    out = np.where(L & tropical, BIOME_INDEX["tropical_rain"], out)
    out = np.where(L & tropical & (p_dry < wet_floor), BIOME_INDEX["monsoon_forest"], out)
    out = np.where(L & tropical & (p_dry < wet_floor) & (p_ann * wood < cfg.savanna_max_precip_mm),
                   BIOME_INDEX["savanna"], out)
    out = np.where(L & tropical & steppe, BIOME_INDEX["semi_arid"], out)
    out = np.where(L & tropical & desert, BIOME_INDEX["hot_desert"], out)

    # ---- terrain overrides ---------------------------------------------
    # Alpine: above the local tree line, which falls roughly linearly with
    # latitude (~4,300 m at the equator, ~1,000 m at 60°, sea level by ~78°).
    # It must fall gently: a steeper law drives the treeline underground in the
    # subpolar zone and mislabels every cold upland as alpine rock, which wipes
    # out tundra and taiga entirely. A warm summer lifts it out of reach.
    treeline_m = treeline_height_m(grid, cfg, t_hot)
    # Only meaningful where trees could grow at all; past that latitude the
    # polar branch above already has the right answer.
    alpine = L & (elev > treeline_m) & (treeline_m > 300.0)
    out = np.where(alpine, BIOME_INDEX["alpine"], out)
    out = np.where(alpine & (t_hot < lines["ice"]), BIOME_INDEX["ice_cap"], out)

    # Wetlands: bogs where a cool climate's rain has nowhere to go, marshes
    # and swamps on floodplains, lake shores and deltas, salt marsh on the
    # temperate tidal coast (see `wetland_classes`).
    slope = hydro.max_slope
    moisture = moisture_index(climate, soil_water.summer_deficit_share)
    grass_before_wetland = np.isin(out, [BIOME_INDEX[key] for key in
                                        ("temperate_grass", "cold_steppe", "savanna")])
    out, _drivers = wetland_classes(grid, out, L, elev=elev, climate=climate,
                                    hydro=hydro, aridity=aridity,
                                    moisture=moisture,
                                    cover=getattr(cfg, "wetland_cover", 1.0),
                                    sources=wetland_sources)

    # Mangrove: tropical, genuinely intertidal, and essentially at sea level.
    # Older worlds without a tide layer retain the elevation fallback.
    tides = getattr(hydro, "tides", None)
    if tides is not None and tides.enabled:
        coastal = L & tides.intertidal & (tides.coastal_range_m >= 0.25)
    else:
        coastal = L & (elev < 12.0)
    mangrove = coastal & (t_cold > 16.0) & (p_ann > 900.0)
    out = np.where(mangrove, BIOME_INDEX["mangrove"], out)

    # Preserve the simulated thresholds, but remove one-cell categorical
    # artifacts before water receives its authoritative final labels.
    # Standing-water wetlands are held like the water itself: often a single
    # cell, they are not a categorical artifact to smooth away. Nothing is
    # smoothed across the polar line: whether a month reaches 10 °C is the
    # cell's own climate, not its neighbours'.
    mutable_land = L & ~hydro.lake & ~hydro.salt_pan & ~_drivers["standing"]
    out = smooth_biome_boundaries(
        grid, out, mutable_land,
        passes=getattr(cfg, "biome_smoothing_passes", 1), polar=polar)
    # A desert is a region, not a county. Patches below the map's scale of
    # coherence fold into the steppe of their zone, on their own side of the
    # polar line.
    steppe_for = np.where(
        tropical, BIOME_INDEX["semi_arid"],
        np.where(temperate & ~cold_open, BIOME_INDEX["temperate_grass"],
                 np.where(temperate | boreal, BIOME_INDEX["cold_steppe"],
                          BIOME_INDEX["tundra"]))
    ).astype(np.int16)
    out = fold_small_deserts(grid, out, mutable_land, steppe_for,
                             float(cfg.desert_min_area_km2), polar=polar)
    if painted is not None:
        out = follow_painted(
            out, mutable_land, painted["classes"], painted["class_ids"],
            t_ann=t_ann, t_hot=t_hot, t_cold=t_cold, p_ann=p_ann, p_dry=p_dry,
            summer_dry=summer_dry, cfg=cfg, moisture=moisture)
    if wetland_wish is not None:
        out = follow_wetland_wish(out, mutable_land, wetland_wish,
                                  aridity=aridity, t_hot=t_hot,
                                  moisture=moisture)

    seasonal_flood = (grass_before_wetland & (_drivers["flood"] | _drivers["delta"])
                      & ~_drivers["standing"] & ~_drivers["tidal"]
                      & (p_wet > 0.0)
                      & (p_dry < FLOODED_GRASS_DRY_WET_MAX_RATIO * p_wet))
    if wetland_wish is not None:
        seasonal_flood &= np.asarray(wetland_wish) == 0
    if painted is not None:
        for code, key in enumerate(painted["class_ids"]):
            if key == "wetland":
                seasonal_flood &= np.asarray(painted["classes"]) != code
    # Upland grass hugs the height line itself (its own summer test keeps it
    # off ground too warm or too cold for it).
    height_line = treeline_height_m(grid, cfg)
    out = refine_grasslands(out, elev=elev, treeline_m=height_line, slope=slope,
                           above_line=L & (elev > height_line) & ~alpine,
                           climate=climate, aridity=aridity,
                           seasonal_flood=seasonal_flood,
                           polar_warmest_c=lines["tundra"])

    # Standing water is immutable during author biome assignment.
    out = np.where(hydro.lake, BIOME_INDEX["lake"], out)
    out = np.where(hydro.salt_pan, BIOME_INDEX["salt_pan"], out)
    # Past the runaway-greenhouse edge with the switch on, the ground is too
    # hot for anything to grow and the old sea floor is crusted with salt
    # (world/runaway_greenhouse.py); every other world is left as it is.
    from .runaway_greenhouse import barren_ground
    out = barren_ground(cfg, out, L, elev, t_hot, hydro.lake | hydro.salt_pan)

    # ---- canopy density -------------------------------------------------
    # How closed the forest is, 0 (bare) to 1 (full canopy). Drives how the
    # woodland actually reads on the ground rather than just its label.
    warmth = smoothstep(-6.0, 12.0, t_ann) * smoothstep(46.0, 30.0, t_hot)
    # The share of the year's demand the soil meets, not the year's rain:
    # the same total closes a canopy under even rain that a summer drought
    # or a long dry season holds open.
    water = smoothstep(*CANOPY_EVAPORATIVE_FRACTION, soil_water.evaporative_fraction * wood)
    steep = smoothstep(0.06, 0.012, slope)
    # The canopy thins up to the height line itself, as it always has: a warm
    # summer keeps the class, not a closed forest on the heights.
    above_treeline = smoothstep(0.0, 700.0, height_line - elev)
    canopy = warmth * water * (0.55 + 0.45 * steep) * above_treeline
    canopy = np.where(L, np.clip(canopy, 0.0, 1.0), 0.0)
    canopy = grid.smooth(canopy, passes=2, weight=0.35) * L

    from . import custom_biomes
    custom = custom_biomes.from_config(cfg)
    custom_biomes.install(custom)
    custom_canopy = None
    if custom:
        masks = None
        mutable = L & ~hydro.lake & ~hydro.salt_pan
        if custom_biomes.signature_ids(custom):
            from .built_islands import apply_biome
            from .decision_maps import RELIABLE_WATER_FIELDS

            sealed = getattr(hydro, "sealed", None)
            base, base_canopy = apply_biome(out, _canopy_by_biome(canopy, out), L, sealed)
            fields = {"elevation": elev, "land": L, "temp_annual": t_ann,
                      "temp_warmest": t_hot, "temp_coldest": t_cold, "precip_annual": p_ann,
                      "biome_id": base, "canopy": base_canopy, "lake": hydro.lake,
                      **{name: getattr(hydro, name) for name in ("is_river", *RELIABLE_WATER_FIELDS)
                         if getattr(hydro, name, None) is not None}}
            if habitat_plane is None and getattr(grid, "plane", False):
                habitat_plane = grid
            eligible = mutable_land if sealed is None else mutable_land & ~sealed
            masks = custom_biomes.signature_masks(custom, cfg, fields, mutable=eligible,
                                                  radius_km=grid.radius_km, plane=habitat_plane)
            if signature_ground is not None:
                signature_ground.update(signature_base_biome=base.astype(np.int16, copy=False),
                                        signature_base_canopy=base_canopy.astype(np.float32))
        out, custom_canopy = custom_biomes.assign(out, mutable, custom, {
            "temp_mean_c": t_ann, "temp_warmest_c": t_hot, "temp_coldest_c": t_cold,
            "rain_mm": p_ann, "seasonality": seasonality, "elevation_m": elev,
            "wetness": soil_water.evaporative_fraction}, signature_masks=masks)

    canopy = _canopy_by_biome(canopy, out)
    if custom_canopy is not None:
        canopy = canopy * custom_canopy

    return out.astype(np.int16), canopy, aridity


def explain_wetland(key, *, warmest_c, coldest_c, annual_c, precip_mm,
                    river=False, lake_shore=False, coast=False, hollow=False):
    """One sentence on why a cell is the wetland it is, or None.

    For the cell inspector, from what a saved world keeps: the moisture index
    is estimated from the warmest, mean and coldest months rather than the
    solved seasons, so it is quoted as "about".
    """
    if key not in WETLAND_CLASSES:
        return None
    climate = type("Saved", (), {})()
    climate.temp_coldest, climate.temp_annual = coldest_c, annual_c
    climate.temp_warmest, climate.precip_annual = warmest_c, precip_mm
    try:
        index = float(moisture_index(climate))
        warmest = float(warmest_c)
    except (TypeError, ValueError):
        return None
    if key == "bog":
        if index < BOG_MOISTURE_INDEX:
            return ("Bog and fen: peat laid down where an author asked for it; "
                    f"the rain here is only about {index:.1f} times what warmth "
                    "can evaporate, short of the 1.5 a bog builds on by itself.")
        return (f"Bog and fen: the year's rain is about {index:.1f} times what "
                f"warmth can evaporate, and under summers peaking near "
                f"{warmest:z.0f} °C dead moss rots slower than it grows, so the "
                "ground, too flat to shed the water, has built up peat.")
    source = ("a closed hollow's floor, where its settled water stands shallow"
              if hollow else "the river's floodplain" if river else "the lake's shore"
              if lake_shore else "the tidal shore" if coast else "flat ground")
    if key == "swamp":
        return (f"Swamp forest: trees standing in water on {source}, where "
                f"summers reach {warmest:z.0f} °C and the climate grows closed "
                "forest.")
    if key == "marsh":
        why = ("summers too cool for swamp forest and too little rain for peat"
               if warmest < SWAMP_WARMEST_MIN_C
               else "a climate too dry or open for closed forest")
        return f"Marsh: reeds and sedge on {source}, which floods; {why}."
    if key == "salt_marsh":
        why = ("too cool for mangroves" if float(coldest_c) <= 16.0
               else "too dry for mangroves")
        return ("Salt marsh: turf on the upper tidal flat, flooded by the "
                f"highest tides and cut by creeks, on a coast {why}.")
    return ("Mangrove coast: trees rooted in the tidal mud of a coast warm all "
            "year.")


def explain_grassland(key):
    """The saved classification's interpretation, without inventing local drivers."""
    return {
        "cold_steppe": "Cold steppe: open grass and shrub on ground too dry for closed forest, where a winter month falls below −3 °C or no month reaches 18 °C, as on the Kazakh, Mongolian and Patagonian steppes. Grazing and fire are not simulated.",
        "tall_grass_prairie": "Tall-grass prairie: an already open temperate host with at least 500 mm annual rain and at least half its rain in the warm half-year. A vegetation potential, not measured grass height; fire and grazing are not simulated.",
        "short_grass_prairie": "Short-grass prairie: an already open temperate host with at most 350 mm annual rain. A dry prairie interpretation, not measured grass height; fire and grazing are not simulated.",
        "montane_grassland": "Montane grassland: open, gentler upland near the local tree line, at least 1,000 m high, with a growing summer below 22 °C. This does not identify actual plant species or meadow soils.",
        "flooded_grassland": "Flooded grassland: open grassland on a broad river or delta plain with a strong wet/dry seasonal contrast. Seasonal inundation potential is inferred; flood duration is not measured, and permanent standing-water wetlands retain their own classes.",
    }.get(key)
