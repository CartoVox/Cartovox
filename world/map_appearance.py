"""Shared map appearance: elevation ramps and coordinated class swatches.

Only presentation changes. Elevation breakpoints and category IDs retain
exactly the same meaning in every style.
"""
from __future__ import annotations

import numpy as np
from PIL import ImageColor

APPEARANCE_VERSION = 3
DEFAULT_MAP_STYLE = "natural"

LAND_RAMP_STOPS = (
    (0.0,    (128, 158, 106)),
    (150.0,  (150, 172, 112)),
    (400.0,  (176, 184, 122)),
    (900.0,  (192, 176, 122)),
    (1600.0, (186, 154, 112)),
    (2400.0, (168, 132, 104)),
    (3200.0, (150, 124, 112)),
    (4200.0, (176, 168, 168)),
    (5200.0, (199, 207, 211)),
    (9000.0, (222, 228, 230)),
)


SEA_RAMP_STOPS = (
    (-11000.0, (6, 18, 46)),
    (-6000.0,  (12, 32, 70)),
    (-4000.0,  (20, 50, 96)),
    (-2000.0,  (30, 72, 124)),
    (-600.0,   (44, 98, 152)),
    (-200.0,   (66, 130, 176)),
    (-60.0,    (108, 168, 200)),
    (0.0,      (146, 196, 216)),
)


#: How the sea next to a coast is coloured. The ramp is palest at 0 m, which
#: reads as a broad shallow shelf on a generated world. An imported silhouette
#: has no shelf of its own -- its first ocean cells sit a few metres deep --
#: so the same colour draws a thin bright ring around every coast (Delta V1
#: feedback: "the seam outside the ocean borders"). Each option is the depth
#: the colour ramp starts from, and how much of the seafloor's relief shading
#: shows (an imported shelf is steep, so its lit slope glows too); "flat"
#: paints every sea one colour.
SHALLOWS = {
    "glow": {"label": "Shelf glow", "note": "Shallow water is palest, deep water darkest.",
             "floor_m": 0.0, "relief": 1.0},
    "soft": {"label": "Soft shallows", "note": "The open sea keeps its depths; no bright ring hugs the coast.",
             "floor_m": 2000.0, "relief": 0.35},
    "flat": {"label": "Flat sea", "note": "Every sea one colour: no shelf, no depth.",
             "floor_m": None, "relief": 0.0},
    # The hand-drawn chart's water lines: soft shallows, and lines that
    # follow every coast out to sea, each fainter than the last (the World
    # map's relief tiles, world/map_tiles._ripples).
    "ripples": {"label": "Ripple lines",
                "note": "Soft shallows, with lines that follow every coast out to sea, as on a hand-drawn chart.",
                "floor_m": 2000.0, "relief": 0.35, "ripples": 4},
}
DEFAULT_SHALLOWS = "glow"
#: The depth whose colour a flat sea takes.
FLAT_SEA_DEPTH_M = -1500.0


def normalise_shallows(value) -> str:
    key = str(value or "").strip().lower()
    return key if key in SHALLOWS else DEFAULT_SHALLOWS


def shallows_options():
    return [{"id": key, "label": spec["label"], "note": spec["note"]}
            for key, spec in SHALLOWS.items()]


def sea_colour_depth(elevation, shallows=DEFAULT_SHALLOWS, *, sea_detail_px=0.0):
    """The depth each sea cell is coloured as, under a shallows choice.

    Only the colour moves: the saved bathymetry, the land mask and every
    reading of depth are untouched.
    """
    depth = np.minimum(np.asarray(elevation, dtype=float), 0.0)
    choice = normalise_shallows(shallows)
    floor = SHALLOWS[choice]["floor_m"]
    if floor is None:
        return np.full_like(depth, FLAT_SEA_DEPTH_M)
    if choice == "soft" and sea_detail_px > 0.0:
        from .seafloor_detail import soft_shallows_depth
        return soft_shallows_depth(depth, floor, sea_detail_px)
    return np.minimum(depth, -floor) if floor else shelf_step(depth)


#: The shelf as a bathymetric chart draws it (``shelf_step``): the depths
#: the shelf's tone runs between at the coast and at its edge, where the
#: step down starts and ends, and the depth the slope below it takes.
SHELF_COAST_M = 105.0
SHELF_EDGE_M = 205.0
SHELF_BREAK_M = (100.0, 260.0)
SLOPE_M = 750.0


def shelf_step(depth):
    """The depth a sea is coloured as under Shelf glow: one pale shelf, a
    soft step at its edge, the open sea below.

    Coloured as measured, a broad shelf whose floor wanders between 40 m
    and 600 m was a field of pale clouds, the palest tones of the ramp
    spent on noise in the shelf's floor. A chart draws the shelf as one
    tone, palest against the coast, and steps down at its edge. Only the
    colour moves; every depth that is read stays the saved one.
    """
    d = -np.minimum(np.asarray(depth, dtype=float), 0.0)
    shelf = SHELF_COAST_M + (SHELF_EDGE_M - SHELF_COAST_M) * np.clip(d / SHELF_BREAK_M[0], 0.0, 1.0)
    low, high = SHELF_BREAK_M
    t = np.clip((d - low) / (high - low), 0.0, 1.0)
    t = t * t * (3.0 - 2.0 * t)
    return -(shelf * (1.0 - t) + np.maximum(d, SLOPE_M) * t)


def coast_ripples(shallows=DEFAULT_SHALLOWS) -> int:
    """How many water lines follow each coast out to sea (0 for none)."""
    return int(SHALLOWS[normalise_shallows(shallows)].get("ripples") or 0)


def sea_relief_shading(shallows=DEFAULT_SHALLOWS) -> float:
    """How much seafloor relief shows through the sea colour (0 for flat)."""
    return float(SHALLOWS[normalise_shallows(shallows)]["relief"])


_LAND_HEIGHTS = [value for value, _ in LAND_RAMP_STOPS]
_SEA_DEPTHS = [value for value, _ in SEA_RAMP_STOPS]
MAP_STYLES = {
    "natural": {
        "label": "Natural", "note": "Sage lowlands, sandstone ridges and deep teal seas.",
        "land": ["#7f9f80", "#a3b38c", "#c2c29b", "#d3c5a3", "#c4aa88", "#aa8d78", "#a39a91", "#b9bcb5", "#cbd4d4", "#dee5e4"],
        # The shallowest water a step deeper than the near-white it was, so
        # a broad shelf reads as sea under the shelf glow, not as a blotch.
        "sea": ["#101f35", "#19374a", "#22546a", "#307387", "#508f9c", "#76acb4", "#9cc4c6", "#b7d5d2"],
    },
    "verdant": {
        "label": "Verdant", "note": "Forest greens, golden uplands and luminous blue water.",
        "land": ["#477e68", "#75a17c", "#a6bd86", "#ced29e", "#d4bc89", "#b49c76", "#96968b", "#bfc9c0", "#e6efe8", "#f8fcf9"],
        "sea": ["#10293f", "#18445f", "#236582", "#328aa0", "#56acb6", "#80c7c6", "#b1ddcf", "#d6ecdc"],
    },
    "graphical": {
        "label": "Graphical relief",
        "note": "Rich landcover, carved terrain, dark ocean and luminous coasts from saved world fields.",
        "land": ["#315f37", "#527545", "#7c8750", "#a29264", "#a28368", "#887263", "#716b68", "#999a96", "#e3e5e3", "#fbfcfb"],
        "sea": ["#061426", "#08243d", "#0a3555", "#0c4c70", "#126c8c", "#2b91ad", "#68bac4", "#afe3d8"],
        "lake": "#41b9c4", "river": "#56c8cf", "river_casing": "#185f72",
    },
    "shaded_atlas": {
        "label": "Shaded atlas",
        "note": "Swiss-style relief: a warm north-west sun, cool indigo shadows, carved valleys and benched height colours.",
        "land": ["#6f9a5c", "#8db269", "#b4c17a", "#d6c88a", "#d2a66e", "#b9805c", "#9a7462", "#a9a29c", "#d8dbde", "#f6f7f8"],
        "sea": ["#16304f", "#1d4066", "#26527c", "#326890", "#4583a8", "#62a0be", "#8cc3d4", "#b5dfe4"],
        "lake": "#5e9fbc", "river": "#4a8fb0", "river_casing": "#285c78",
    },
    "parchment": {
        "label": "Parchment", "note": "Warm paper, olive plains and muted ink-blue seas.",
        "land": ["#999d77", "#b8b28a", "#d2c49b", "#dfcca5", "#cbb18e", "#b69a7b", "#a38b7d", "#c3b4a1", "#e6dcc7", "#f4ecd9"],
        "sea": ["#384952", "#4c6470", "#64828c", "#7c9a9f", "#99b1ae", "#b4c5bc", "#cdd5c6", "#e2e1cc"],
    },
    "dusk": {
        "label": "Dusk", "note": "Cool slate water, eucalyptus land and rose-tinted peaks.",
        "land": ["#718d8b", "#99a79a", "#b9b9a3", "#c9b6a2", "#bd9d91", "#aa8690", "#9291a1", "#b6bbc8", "#e0e6ed", "#f5f6fa"],
        "sea": ["#1d233b", "#303c59", "#455772", "#60748b", "#7e99a8", "#9bb7bf", "#bfd3d2", "#dce8df"],
    },
    "tropical": {
        "label": "Tropical", "note": "Vivid emerald plains, sunlit gold ridges and turquoise-to-cobalt seas.",
        "land": ["#159b60", "#51be61", "#a3d05b", "#e3cd62", "#e6ac4c", "#ce793c", "#a76855", "#c5b3a2", "#edf4e9", "#fbfff9"],
        "sea": ["#061747", "#092d76", "#075298", "#087fae", "#0ba7bb", "#34c9c6", "#82e2d0", "#c3f2dc"],
    },
    "ember": {
        "label": "Ember", "note": "Golden grasslands and fiery copper mountains against rich sapphire water.",
        "land": ["#6caa43", "#aac54b", "#ddd054", "#f2bd4b", "#ee8d38", "#d95735", "#a8414a", "#c58b89", "#f3ddd0", "#fff5e6"],
        "sea": ["#10153f", "#17276d", "#234995", "#316fba", "#4999d1", "#73bcdf", "#a6dce8", "#d2eef0"],
    },
    "aurora": {
        "label": "Aurora", "note": "Jade and mint lowlands, violet ridges and electric blue seas.",
        "land": ["#15987e", "#49be95", "#9dd6a0", "#d5d191", "#daa579", "#c97481", "#a45b9d", "#b591d1", "#e8dff6", "#faf5ff"],
        "sea": ["#151044", "#262276", "#304aab", "#2879cc", "#2babd5", "#54cfdf", "#93e6e3", "#cdf5ec"],
    },
    "classic": {
        "label": "Classic", "note": "The original CartoVox elevation colors and relief lighting.",
        "land": [color for _, color in LAND_RAMP_STOPS],
        "sea": [color for _, color in SEA_RAMP_STOPS],
    },
    # Layer tints: the land in stepped height bands and the sea in stepped
    # depth bands, flat, as a classic atlas colours them. ``tints`` is how
    # many bands each step of the ramp is cut into.
    "tints": {
        "label": "Layer tints", "note": "Stepped height and depth bands, flat, as in an atlas.",
        "tints": 1,
        "land": ["#6e9e62", "#8db470", "#b5c784", "#dcd99a", "#e8cf91", "#d9ac76", "#bf8a60", "#a8806a", "#cfc6c0", "#ffffff"],
        "sea": ["#1f3f6e", "#2a5288", "#3a67a0", "#5583b8", "#7aa3cd", "#a3c3e0", "#c4daee", "#dbe9f5"],
    },
    "tints_fine": {
        "label": "Layer tints, fine", "note": "Twice as many height and depth bands.",
        "tints": 2,
        "land": ["#6e9e62", "#8db470", "#b5c784", "#dcd99a", "#e8cf91", "#d9ac76", "#bf8a60", "#a8806a", "#cfc6c0", "#ffffff"],
        "sea": ["#1f3f6e", "#2a5288", "#3a67a0", "#5583b8", "#7aa3cd", "#a3c3e0", "#c4daee", "#dbe9f5"],
    },
    "fantasy": {
        "label": "Pastel fantasy", "note": "Mint plains, lemon uplands and peach peaks above soft blue seas.",
        "land": ["#69bba5", "#88c8aa", "#b7dfa0", "#e6efa0", "#fff2a6", "#fbd18b", "#eeac79", "#df9376", "#f1ded0", "#fffaf0"],
        "sea": ["#536f9a", "#617fa9", "#7292ba", "#86a4c8", "#9ab6d3", "#aec7de", "#c3d7e5", "#d7e5ee"],
    },
    "paper": {
        "label": "Old paper", "note": "Cream and sepia terrain with quiet parchment seas.",
        "land": ["#e8d9b6", "#e4d2a9", "#dfc99b", "#d8bc89", "#caaa77", "#b99768", "#a88861", "#b49b7c", "#e4d6bc", "#fff5df"],
        "sea": ["#b8b7a4", "#c1c1ab", "#cccbb2", "#d3d1b9", "#dcd8bf", "#e4dec6", "#eae3ce", "#f2ead7"],
        # Water in the same faded inks as the seas: the classic saturated
        # blue lakes read as stickers on cream paper.
        "lake": "#8fa5a2", "river": "#6f8a8c", "river_casing": "#4c5b55",
    },
    "illustrated": {
        "label": "Illustrated", "note": "Storybook greens, olive uplands and luminous cyan shallows over sapphire deeps.",
        "land": ["#5f9a4a", "#78ab4f", "#98b657", "#b3b862", "#bba86a", "#a99070", "#9c8f83", "#b9bcb2", "#e6ebe6", "#f9fbf8"],
        "sea": ["#0a2a6e", "#0d3b8a", "#0f55a8", "#1878c0", "#1f9fcd", "#33c4d2", "#5fdfd6", "#a8f0e4"],
        "lake": "#3fd8d6", "river": "#3fd8d6", "river_casing": "#1d8ea0",
    },
    # Photographic natural colour from saved land cover, snow and seas
    # (world/satellite.py paints the relief sheet). This ramp is what the
    # other sheets' shaded backgrounds and the relief key take in this look.
    "satellite": {
        "label": "Satellite", "note": "The world as photographed from orbit: forests, deserts, ice and seas in natural colour.",
        "land": ["#425430", "#4e5c36", "#646842", "#7c7450", "#86765a", "#807466", "#827c76", "#b0b0b0", "#e8ecf0", "#f6f8fa"],
        "sea": ["#051028", "#081a3c", "#0b244c", "#0e305a", "#124066", "#165270", "#1e6478", "#2c7680"],
    },
    # Four looks after the atlas traditions an author asks for by name: the
    # hand-tinted school atlas, East Asian ink and wash, the pale reference
    # basemap of a modern web map, and its dark night-mode counterpart.
    "vintage": {
        "label": "Vintage atlas", "note": "Hand-tinted greens, buff uplands and terracotta ranges over soft powder-blue seas.",
        "land": ["#a9bf8e", "#b9c795", "#d2d0a0", "#e0cf9c", "#d9b783", "#c99a6e", "#b48668", "#b9a59a", "#e8e0d8", "#f6f2ea"],
        "sea": ["#5f8aa0", "#6f97aa", "#82a6b5", "#97b7c2", "#adc8cf", "#bfd5d8", "#cfe0df", "#dde9e5"],
    },
    "ink_wash": {
        "label": "Ink and wash", "note": "Rice-paper lowlands darkening to ink-grey peaks, with a pale grey wash for the sea.",
        "land": ["#efe9da", "#e8e2d2", "#dcd6c6", "#c9c3b3", "#ada79a", "#8d887d", "#6f6b63", "#57544f", "#6b6862", "#8b8882"],
        "sea": ["#a9b0b2", "#b4babb", "#c0c5c4", "#cdd1ce", "#d8dad5", "#e1e2dc", "#e8e8e1", "#eeede5"],
    },
    "minimal": {
        "label": "Modern minimal", "note": "Quiet warm-grey land and pale blue-grey water that leave the names and lines to speak.",
        "land": ["#f4f2ee", "#f0eee9", "#ebe8e2", "#e4e0d9", "#dbd6ce", "#d0cbc2", "#c5c0b8", "#bdb9b3", "#e6e5e2", "#f7f7f6"],
        "sea": ["#9fb3c2", "#a9bccb", "#b3c4d1", "#bfcdd8", "#cad6df", "#d3dde4", "#dbe3e9", "#e2e8ed"],
    },
    "night": {
        "label": "Night atlas", "note": "Slate land on near-black water, for dark rooms and bright names.",
        "land": ["#2e3238", "#343840", "#3b3f47", "#43474f", "#4c5058", "#565a62", "#61656c", "#6d7178", "#8c9096", "#b4b7bb"],
        "sea": ["#07090d", "#0a0d12", "#0d1117", "#10151c", "#141a22", "#182029", "#1d2631", "#232d39"],
    },
    "blueprint": {
        "label": "Blueprint", "note": "Deep navy water and cool blue terrain for pale survey linework.",
        "land": ["#234b65", "#29546e", "#315e78", "#3b6a83", "#46768d", "#528098", "#608da1", "#769caf", "#9db9c7", "#d8e8ed"],
        "sea": ["#0d223b", "#112a44", "#15314b", "#193752", "#1d3d58", "#22435d", "#2a4c65", "#32566c"],
    },
    # Four print traditions the art directions of the same names are built
    # on (world/cartography.py ART_DIRECTIONS). Each ramp is only the ground:
    # the linework, lettering, paper and furniture that make the look are the
    # direction's.
    #
    # A woodcut is cut in one block and printed in black on bare paper: the
    # land keeps the paper's colour, darkening only a little uphill (the
    # hatching carries the relief), and the sea is a greyer paper the water
    # lines are cut into.
    "woodcut": {
        "label": "Woodcut", "note": "Bare cream paper for land and a grey paper sea, for bold black linework.",
        "land": ["#f1e6cc", "#efe3c6", "#ece0c0", "#e8dab8", "#e2d2ad", "#dac8a2", "#d0bd97", "#c8b592", "#e9e1cf", "#f6f0e2"],
        "sea": ["#c9cbc2", "#cfd1c8", "#d4d6cc", "#d9dad0", "#dddfd4", "#e1e2d7", "#e4e5da", "#e7e7dc"],
        "lake": "#cfd1c8", "river": "#2a2420", "river_casing": "#2a2420",
    },
    # Transparent washes: luminous sap greens, raw sienna uplands and rose
    # madder peaks over a cerulean sea that pales to the shore.
    "watercolour": {
        "label": "Watercolour", "note": "Soft sap-green and sienna washes, rose peaks and a cerulean sea that pales to the shore.",
        "land": ["#a8cf9a", "#b9d69c", "#cfdc9f", "#e3dca2", "#e9c995", "#e0ad8e", "#c99a9c", "#b8a9bd", "#e6e3ee", "#fbfaf7"],
        "sea": ["#5a86b4", "#6693bd", "#76a2c6", "#89b2cf", "#9fc3d9", "#b5d3e2", "#cae1ea", "#ddedf0"],
        "lake": "#7fb3d3", "river": "#5d93c0", "river_casing": "#3d6fa3",
    },
    # A medieval sea chart drawn on a calf's skin: land and sea both the
    # vellum, the land a little warmer, its interior left almost blank.
    "portolan": {
        "label": "Portolan vellum", "note": "Warm vellum for land and sea alike, the interior left almost blank, as on a medieval sea chart.",
        "land": ["#e9d6aa", "#e8d4a6", "#e5cf9f", "#e0c897", "#d9bf8d", "#cfb383", "#c4a87c", "#bba07a", "#e2d5bd", "#f2e8d4"],
        "sea": ["#d9cfae", "#ddd3b3", "#e1d7b8", "#e4dbbd", "#e7dec2", "#eae2c7", "#ede5cc", "#efe8d1"],
        "lake": "#9fb4a8", "river": "#5f7f86", "river_casing": "#3f4f4c",
    },
    # A hydrographic office's chart: buff land, deep water left white and
    # the shallows tinted blue, palest where it is deepest -- the reverse of
    # every other look, because on a chart danger is what gets the ink.
    "admiralty": {
        "label": "Admiralty chart", "note": "Buff land, white deep water and blue shallows, as a sea chart prints them.",
        "land": ["#e9d9a6", "#e6d49f", "#e2ce97", "#ddc68e", "#d6bc85", "#ccb07d", "#c1a577", "#b89e76", "#ddd2bd", "#f1ebdf"],
        "sea": ["#fbfcfb", "#fafcfb", "#f7fbfb", "#e8f3f7", "#c8e2ee", "#a9d2e7", "#90c5e0", "#7fbcdc"],
        "lake": "#acd4e7", "river": "#3c6f93", "river_casing": "#24435a",
    },
}


def normalise_map_style(value):
    key = str(value or DEFAULT_MAP_STYLE).strip().lower()
    return key if key in MAP_STYLES else DEFAULT_MAP_STYLE


def ramp_stops(style=DEFAULT_MAP_STYLE, custom=None):
    """Land and sea colour stops: the style's, or the author's own ramp."""
    if custom:
        return (tuple((float(h), ImageColor.getrgb(c)) for h, c in custom["land"]),
                tuple((float(d), ImageColor.getrgb(c)) for d, c in custom["sea"]))
    spec = MAP_STYLES[normalise_map_style(style)]
    def rgb(value):
        return ImageColor.getrgb(value) if isinstance(value, str) else value
    return (tuple(zip(_LAND_HEIGHTS, map(rgb, spec["land"]))),
            tuple(zip(_SEA_DEPTHS, map(rgb, spec["sea"]))))


def tint_steps(style=DEFAULT_MAP_STYLE) -> int:
    """How many bands a layer-tint look cuts each ramp step into; 0 when smooth."""
    return int(MAP_STYLES[normalise_map_style(style)].get("tints") or 0)


def cut_stops(stops, steps=1):
    """Ramp stops with ``steps`` evenly spaced stops per step, colours from the ramp."""
    stops = tuple(stops)
    if steps <= 1:
        return stops
    out = []
    for (low, _colour), (high, _next) in zip(stops, stops[1:]):
        for k in range(steps):
            height = low + (high - low) * k / steps
            out.append((height, tuple(ramp(np.array([height]), stops)[0])))
    out.append(stops[-1])
    return tuple(out)


def band_ramp_stops(style=DEFAULT_MAP_STYLE):
    """The stops whose bands a sheet in this look is stepped into."""
    land, sea = ramp_stops(style)
    steps = tint_steps(style)
    return cut_stops(land, steps), cut_stops(sea, steps)


def band_table(stops):
    """(low, high, colour) per band of a ramp, each band coloured at its middle.

    The vector map's elevation bands and sea depths and the raster layer tints
    both read this, so a band is the same colour in either.
    """
    heights = [float(height) for height, _colour in stops]
    out = []
    for index, low in enumerate(heights):
        high = heights[index + 1] if index + 1 < len(heights) else None
        middle = low if high is None else (low + high) / 2.0
        colour = tuple(int(round(float(v))) for v in ramp(np.array([middle]), stops)[0][:3])
        out.append((low, high, colour))
    return out


def band_fill(values, stops):
    """Each value's band colour: flat steps, no blend between them."""
    table = band_table(stops)
    lows = np.array([low for low, _high, _colour in table])
    colours = np.array([colour for _low, _high, colour in table], dtype=np.float64)
    index = np.clip(np.searchsorted(lows, np.asarray(values, dtype=np.float64), side="right") - 1,
                    0, len(lows) - 1)
    return colours[index]


#: An author's own colours by height (Render Studio): each ramp is 2-16 stops,
#: heights strictly rising, land 0 to 9,000 m and sea -11,000 to 0 m. Beyond
#: the first and last stop the end colour holds, as every style's ramp does.
#: ``web/render-ramp.js`` applies the same rules.
RAMP_LIMITS = {"land": (0.0, 9000.0), "sea": (-11000.0, 0.0)}
MAX_RAMP_STOPS = 16


def clean_custom_ramp(value):
    import math
    import re
    if value is None:
        return None
    if not isinstance(value, dict) or set(value) != {"land", "sea"}:
        raise ValueError("colours by height need a land ramp and a sea ramp")
    out = {}
    for key, (low, high) in RAMP_LIMITS.items():
        stops = value[key]
        if not isinstance(stops, list) or not 2 <= len(stops) <= MAX_RAMP_STOPS:
            raise ValueError(f"the {key} ramp needs 2 to {MAX_RAMP_STOPS} stops")
        clean = []
        for stop in stops:
            if (not isinstance(stop, list) or len(stop) != 2 or isinstance(stop[0], bool)
                    or not isinstance(stop[0], (int, float)) or not math.isfinite(stop[0])
                    or not isinstance(stop[1], str) or not re.fullmatch(r"#[0-9a-fA-F]{6}", stop[1])):
                raise ValueError(f"each {key} stop is a height in metres and a six-digit colour")
            height = float(stop[0])
            if not low <= height <= high:
                raise ValueError(f"{key} stops lie between {low:,.0f} and {high:,.0f} m")
            if clean and height <= clean[-1][0]:
                raise ValueError(f"{key} stops must rise in height, each above the one before")
            clean.append([height, stop[1].lower()])
        out[key] = clean
    return out


def ramp(values, stops):
    positions, colors = zip(*stops)
    colors = np.asarray(colors)
    # Each channel is written into the one array: stacked, a sheet's three
    # colour planes were held twice over.
    out = np.empty(np.shape(values) + (3,))
    for c in range(3):
        out[..., c] = np.interp(values, positions, colors[:, c])
    return out


#: How much darker (OKLab lightness) land below the sea's level is drawn than
#: the lowest land. A dry depression -- Death Valley, the Qattara -- or the
#: shore of a lake that evaporation holds below the datum, as the Dead Sea's,
#: takes one band of its own, as on Earth's atlases: the lowland colour,
#: deeper, so the hollow reads lower than any coast. Every ramp starts at
#: 0 m, so without it such ground took the colour of a beach.
BELOW_SEA_LAND_DARKEN = 0.11


def lake_colour(style):
    """A lake's water on the relief of a continent or region map, 0..255: the
    World map relief's own (web/map-gpu.js), at one depth whatever its bed."""
    if style == "classic":
        return np.array([66.0, 122.0, 182.0], dtype=np.float32)
    depth = -600.0 if style == "graphical" else -200.0
    return ramp(np.array([depth]), ramp_stops(style)[1])[0].astype(np.float32)


def below_sea_land_colour(land_stops):
    """The colour land below the datum is drawn in under these land stops."""
    lab = _to_oklab(np.asarray([land_stops[0][1]], dtype=float)[:, :3])
    lab[:, 0] -= BELOW_SEA_LAND_DARKEN
    # Give dry hollows an earthy ochre cast. Neutral print palettes keep
    # their own ink, and a saturated palette retains its original character.
    chroma = min(1.0, float(np.hypot(lab[0, 1], lab[0, 2])) / .08)
    lab[0, 1] = lab[0, 1] * (1 - .65 * chroma) + .028 * chroma
    lab[0, 2] = lab[0, 2] * (1 - .35 * chroma) + .030 * chroma
    return np.clip(_from_oklab(lab)[0], 0.0, 255.0)


def land_ramp(values, stops):
    """Land colours by height, ground below the datum in its own band."""
    values = np.asarray(values, dtype=float)
    rgb = ramp(np.maximum(values, 0.0), stops)
    below = values < 0.0
    if np.any(below):
        rgb[below] = below_sea_land_colour(stops)
    return rgb


def land_band_fill(values, stops):
    """:func:`band_fill` for land, ground below the datum in its own band."""
    values = np.asarray(values, dtype=float)
    rgb = band_fill(np.maximum(values, 0.0), stops)
    below = values < 0.0
    if not np.any(below):
        return rgb
    return np.where(below[..., None], below_sea_land_colour(stops), rgb)


_OKLAB_LMS = np.array([[0.4122214708, 0.5363325363, 0.0514459929],
                       [0.2119034982, 0.6806995451, 0.1073969566],
                       [0.0883024619, 0.2817188376, 0.6299787005]])
_OKLAB_LAB = np.array([[0.2104542553, 0.7936177850, -0.0040720468],
                       [1.9779984951, -2.4285922050, 0.4505937099],
                       [0.0259040371, 0.7827717662, -0.8086757660]])


def _to_oklab(rgb):
    c = np.asarray(rgb, dtype=float) / 255.0
    linear = np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)
    return np.cbrt(linear @ _OKLAB_LMS.T) @ _OKLAB_LAB.T


def _from_oklab(lab):
    linear = ((np.asarray(lab, dtype=float) @ np.linalg.inv(_OKLAB_LAB).T) ** 3) @ np.linalg.inv(_OKLAB_LMS).T
    linear = np.clip(linear, 0.0, 1.0)
    return np.where(linear <= 0.0031308, 12.92 * linear,
                    1.055 * linear ** (1 / 2.4) - 0.055) * 255.0


#: How far, in OKLab units, a stop's move reaches when shifting colours from
#: one ramp to another. Small enough that a white peak follows the snow stop
#: and not the green lowlands; large enough that a tree's dark green, which
#: matches no stop exactly, still moves with the lowland stops beside it.
SHIFT_REACH = 0.06


def shift_colors(colors, source_stops, target_stops, reach=SHIFT_REACH):
    """Carry colours painted against one ramp across to another.

    Each pair of stops says how one colour of the source ramp became its
    counterpart in the target. A colour moves by a blend of those moves,
    weighted by how close it sits to each source stop in OKLab, so a forest's
    dark green moves as the lowlands did and a snow cap as the peaks did. The
    blend is a convex one: no colour moves further than some stop moved, which
    keeps accents that match no stop from being thrown out of gamut.
    """
    colors = np.asarray(colors, dtype=float)
    source = _to_oklab(np.asarray(source_stops, dtype=float))
    moves = _to_oklab(np.asarray(target_stops, dtype=float)) - source
    lab = _to_oklab(colors.reshape(-1, 3))
    distance = ((lab[:, None, :] - source[None]) ** 2).sum(axis=-1)
    weight = np.exp(-(distance - distance.min(axis=1, keepdims=True)) / (2 * reach ** 2))
    weight /= weight.sum(axis=1, keepdims=True)
    return np.clip(_from_oklab(lab + weight @ moves), 0, 255).reshape(colors.shape)


def grade_colors(colors, style=DEFAULT_MAP_STYLE):
    """Coordinate categorical swatches and continuous map colors."""
    colors = np.asarray(colors, dtype=float)
    style = normalise_map_style(style)
    if style in {"natural", "classic", "tints", "tints_fine", "satellite"}:
        return colors.copy()
    # Vibrant styles use more chroma with much less of the pale paper wash.
    # Keep the existing styles' grading unchanged for saved worlds.
    paper_mix = .025 if style in {
        "tropical", "ember", "aurora", "illustrated", "graphical", "shaded_atlas"
    } else .12
    paper, saturation, ink = {
        "verdant": ((232, 247, 227), .94, (0, 4, 1)),
        "graphical": ((222, 244, 222), 1.12, (-6, 0, -2)),
        "shaded_atlas": ((238, 240, 228), .98, (2, 1, -2)),
        "parchment": ((237, 219, 185), .74, (8, 1, -6)),
        "dusk": ((210, 216, 241), .83, (2, -1, 9)),
        "tropical": ((222, 255, 232), 1.24, (-3, 4, 1)),
        "ember": ((255, 224, 177), 1.22, (8, 1, -4)),
        "aurora": ((220, 230, 255), 1.26, (1, -2, 9)),
        "fantasy": ((246, 244, 223), .82, (2, 4, 4)),
        "paper": ((239, 224, 185), .48, (9, 2, -9)),
        "blueprint": ((124, 167, 192), .6, (-10, 0, 12)),
        "vintage": ((236, 224, 196), .7, (6, 2, -6)),
        "ink_wash": ((240, 234, 220), .18, (4, 2, -4)),
        "minimal": ((244, 243, 240), .45, (0, 0, 0)),
        "night": ((40, 46, 56), .55, (-6, -4, 4)),
        "illustrated": ((226, 244, 220), 1.08, (-2, 4, 0)),
        "woodcut": ((240, 230, 206), .5, (4, 1, -4)),
        "watercolour": ((250, 246, 236), .9, (2, 2, 0)),
        "portolan": ((236, 220, 186), .6, (8, 2, -8)),
        "admiralty": ((246, 240, 222), .8, (0, 0, 0)),
    }[style]
    luminance = np.sum(colors * [0.2126, 0.7152, 0.0722], axis=-1, keepdims=True)
    return np.clip((colors * saturation + luminance * (1 - saturation)) * (1 - paper_mix)
                   + np.array(paper) * paper_mix + np.array(ink), 0, 255)


def grade_hex(color, style):
    rgb = np.rint(grade_colors(ImageColor.getrgb(color), style)).astype(int)
    return "#%02x%02x%02x" % tuple(rgb)


#: One categorical palette family per look (``categorical_colors``): the
#: band of OKLab lightness a class's colour is set in, and the chroma it
#: approaches but never passes. Every class keeps its own hue, so Köppen's
#: deserts stay warm and its ice cold, and the order of their lightness; but
#: no class shouts over another, and a realm, a tongue, a faith and a climate
#: are set in the same weight of ink on the same paper and sea.
PALETTE_FAMILIES = {
    "atlas": {"lightness": (0.50, 0.86), "chroma": 0.12},
    "vivid": {"lightness": (0.48, 0.86), "chroma": 0.16},
    "paper": {"lightness": (0.60, 0.90), "chroma": 0.09},
    "dark": {"lightness": (0.42, 0.72), "chroma": 0.10},
}
#: The looks in each family; the rest are "atlas".
PALETTE_FAMILY_OF = {
    **{look: "vivid" for look in ("tropical", "ember", "aurora", "illustrated", "graphical",
                                  "verdant")},
    **{look: "paper" for look in ("parchment", "paper", "vintage", "ink_wash", "minimal",
                                  "fantasy", "woodcut", "watercolour", "portolan", "admiralty")},
    **{look: "dark" for look in ("night", "blueprint")},
}
#: The source lightness the band is laid over: darker or paler than these,
#: a class is set at the band's end.
_SOURCE_LIGHTNESS = (0.25, 0.97)


def palette_family(style=DEFAULT_MAP_STYLE) -> dict:
    """The categorical palette family a look sets its classes in."""
    return PALETTE_FAMILIES[PALETTE_FAMILY_OF.get(normalise_map_style(style), "atlas")]


def categorical_colors(colors, style=DEFAULT_MAP_STYLE):
    """Class colours (RGB, 0..255, any leading shape) set in the look's
    palette family, then graded as the look grades every colour
    (``grade_colors``): the same hue, its lightness laid into the family's
    band in order, its chroma eased under the family's ceiling."""
    colors = np.asarray(colors, dtype=float)
    family = palette_family(style)
    lab = _to_oklab(colors)
    lightness = lab[..., 0]
    chroma = np.hypot(lab[..., 1], lab[..., 2])
    hue = np.arctan2(lab[..., 2], lab[..., 1])
    low, high = family["lightness"]
    source_low, source_high = _SOURCE_LIGHTNESS
    share = np.clip((lightness - source_low) / (source_high - source_low), 0.0, 1.0)
    ceiling = family["chroma"]
    eased = ceiling * np.tanh(chroma / ceiling)
    out = np.stack([low + (high - low) * share, eased * np.cos(hue), eased * np.sin(hue)], axis=-1)
    return grade_colors(_from_oklab(out), style)


def categorical_hex(color, style):
    """``categorical_colors`` of one ``#rrggbb``."""
    rgb = np.rint(categorical_colors(ImageColor.getrgb(color), style)).astype(int)
    return "#%02x%02x%02x" % tuple(rgb)


def style_options():
    def stops(rows):
        return [[height, "#%02x%02x%02x" % tuple(color)] for height, color in rows]
    return [{"id": key, "label": spec["label"], "note": spec["note"],
             # Layer tints step the colours and have no shelf glow.
             "tints": tint_steps(key),
             # The Satellite look colours its own water from depth and warmth,
             # so the shallows choice has nothing to change there.
             "own_water": key == "satellite",
             "swatches": ["#%02x%02x%02x" % tuple(color)
                          for _, color in (ramp_stops(key)[1][2:6:2]
                                           + ramp_stops(key)[0][::3])],
             # The whole ramp, so colours by height can start from this style.
             "ramp": {"land": stops(ramp_stops(key)[0]), "sea": stops(ramp_stops(key)[1])}}
            for key, spec in MAP_STYLES.items()]
