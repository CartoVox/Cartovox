"""
Illustrated atlas rendering — the hand-drawn fantasy map style.

The other renderer draws the world the way a satellite sees it. This one draws
it the way a cartographer would: a painted parchment base, inked coastlines, and
terrain built from individual stamped symbols — mountain peaks along the ridges,
trees where the canopy closes, dunes in the ergs, cones on the volcanoes.

Nothing here invents geography. Every symbol is placed from the simulated
fields: peaks follow the orogenic belts, forests follow canopy density, dunes
follow aridity, volcanoes follow arc and hotspot volcanism. The illustration is
a costume over physics that has already been solved.

Symbols are drawn back-to-front by latitude so the southern ones overlap the
northern ones, which is what gives a stamped map its sense of depth.
"""

import dataclasses
import functools
import inspect
import os
import threading

import numpy as np
from PIL import Image, ImageDraw

from .biomes import BIOME_NAMES
from .brushes import BrushLibrary
from .glyph_fallback import draw_text as draw_fallback_text
from .glyph_fallback import font_covers
from .glyph_fallback import text_bbox as fallback_text_bbox
from .plates import WORLD_PLATE_FILENAME, WORLD_UNLABELLED_FILENAME
from .settlement_site import site_cell
from .sheet_files import save_sheet

_LIB_CACHE = {}

# Every plate's label audit, keyed by the file it was written to. The renderer
# already knows how many names it clipped, overlapped or had to drop; parking
# the answer here is what lets verify.py assert on it without re-deriving
# anything or changing render_atlas's return type.
PLATE_AUDITS = {}

LABEL_MODES = {"full", "none"}


def _library(seed, variants):
    """One library per (seed, variants); building the stamps is not free."""
    key = (seed, variants)
    if key not in _LIB_CACHE:
        _LIB_CACHE[key] = BrushLibrary(seed=seed, variants=variants)
    return _LIB_CACHE[key]


def release_plate_caches():
    """Drop the stamp and glyph images sized for the plate just drawn.

    Both caches are keyed by pixel size, which follows each plate's scale, so a
    plate set kept adding to them: 2 GiB of resized stamps by the twelfth
    plate of a Full atlas (docs/scientific-evidence/atlas-memory-2026-10-16).
    Every entry is redrawn identically when asked for again. A plate drawn
    side by side with this one simply redraws the copies it still wants.
    """
    from .allocator import release_freed_blocks
    from .labels import LabelPlacer
    for library in list(_LIB_CACHE.values()):
        library.release_sizes()
    LabelPlacer._GLYPH_CACHE.clear()
    release_freed_blocks()


def _releases_plate_caches(render):
    @functools.wraps(render)
    def wrapper(*args, **kwargs):
        try:
            return render(*args, **kwargs)
        finally:
            release_plate_caches()
    return wrapper


# Default supersampling factor; overridden per render from cfg.atlas_supersample.
# Drawn big, then resolved down, which is what gives a stamped edge its
# antialiasing. Cost in both time and memory is quadratic in this.
SS = 3


def frame_widths(width, sheet_height):
    """A plate's frame in pixels: its outer band and the band plus the thin
    inner rule inside it, for a sheet ``width`` by ``sheet_height`` (the map
    and any title band below it). The Library's cover of a plate cuts the
    frame off by the same measure (world/title_picture.py)."""
    pad = max(2, int(min(width, sheet_height) * 0.006))
    return pad, pad + max(1, pad // 3)


# ---------------------------------------------------------------------------
# Painted palettes.
#
# The parchment ramp below was the original: everything shifted toward the
# paper, which is pleasant on its own and useless at a distance -- grassland,
# savanna and desert land within a few points of each other in value, so the
# climate the simulation worked out is invisible at thumbnail size.
#
# The atlas ramp is built on a deliberate value ladder instead: desert lightest,
# tropical rainforest darkest, with hue separating the pairs that share a value
# (cold steppe is grey where grassland is ochre; savanna is gold where
# semi-arid is orange). The parchment stays in the paper -- the vignette, the
# tooth, the margin -- rather than in the ground colours.
# ---------------------------------------------------------------------------

PAPER = (232, 219, 190)
INK = (58, 46, 34)

_PARCHMENT_PAINT = {
    "Temperate grassland":        (178, 188, 122),
    "Tall-grass prairie":         (158, 182, 116),
    "Short-grass prairie":        (198, 192, 144),
    "Flooded grassland":          (142, 174, 152),
    "Montane grassland":          (166, 182, 148),
    "Temperate broadleaf forest": (140, 164, 104),
    "Temperate rainforest":       (104, 140, 100),
    "Boreal forest":              (120, 146, 118),
    "Tropical savanna":           (200, 192, 122),
    "Monsoon forest":             (150, 172, 100),
    "Tropical rainforest":        (116, 154, 92),
    "Mangrove coast":             (126, 150, 112),
    "Subtropical desert":         (226, 204, 150),
    "Semi-arid scrub":            (212, 196, 138),
    "Cold desert":                (206, 192, 162),
    "Cold steppe":                (196, 190, 146),
    "Mediterranean woodland":     (188, 186, 118),
    "Tundra":                     (180, 182, 158),
    "Alpine zone":                (186, 178, 166),
    "Polar desert":               (222, 222, 218),
    "Ice cap":                    (242, 246, 250),
    "Marsh":                      (150, 166, 126),
    "Swamp forest":               (118, 142, 112),
    "Bog and fen":                (168, 154, 140),
    "Salt marsh":                 (160, 178, 158),
    "Salt pan":                   (234, 228, 212),
    "Lake":                       (122, 158, 172),
    "Built ground":               (176, 168, 156),
}

_ATLAS_PAINT = {
    # dry ground: light, warm, separated by hue
    "Subtropical desert":         (240, 214, 158),   # value 215, sand
    "Salt pan":                   (238, 234, 220),
    "Cold desert":                (204, 200, 180),   # 199, neutral
    "Semi-arid scrub":            (228, 190, 130),   # 194, orange
    "Cold steppe":                (196, 198, 166),   # 194, grey-green
    "Temperate grassland":        (186, 196, 124),   # 185, ochre-green
    "Tall-grass prairie":         (158, 186, 108),
    "Short-grass prairie":        (206, 198, 142),
    "Flooded grassland":          (132, 174, 148),
    "Montane grassland":          (164, 182, 140),
    "Tropical savanna":           (212, 174,  92),   # 176, gold
    # cold ground
    "Ice cap":                    (246, 249, 252),
    "Polar desert":               (224, 226, 224),
    "Alpine zone":                (190, 182, 174),
    "Tundra":                     (178, 182, 160),
    # wooded ground: a descending value ramp, coolest at the top of it
    "Mediterranean woodland":     (164, 168,  96),   # 158, olive
    "Salt marsh":                 (158, 184, 164),   # 176, sea-grey
    "Bog and fen":                (160, 146, 140),   # 150, peat mauve
    "Marsh":                      (132, 158, 122),   # 146
    "Monsoon forest":             (124, 158,  78),   # 139
    "Temperate broadleaf forest": (108, 142,  80),   # 125
    "Swamp forest":               ( 94, 126, 104),   # 118, teal-dark
    "Mangrove coast":             ( 96, 132,  96),   # 117
    "Boreal forest":              ( 92, 122, 106),   # 111, cool
    "Temperate rainforest":       ( 74, 116,  86),   # 100
    "Tropical rainforest":        ( 56, 106,  62),   # 86, darkest
    "Lake":                       (104, 148, 172),
    # paved stone an author built: a cool grey no ground grows
    "Built ground":               (158, 152, 144),
}

def _derived_paint(paint, lightness, spread, chroma, paper):
    """The atlas ramp redrawn for another print look, in OKLab.

    Each biome keeps its place on the value ladder -- desert lightest,
    rainforest darkest -- but the ladder is squeezed to ``spread`` of its
    height round ``lightness``, and its colour cut to ``chroma`` of itself
    with the rest taken from the look's paper, so a woodcut's land stays
    near the bare sheet and a watercolour's keeps its washes.
    """
    from .map_appearance import _from_oklab, _to_oklab
    names = list(paint)
    lab = _to_oklab(np.array([paint[name] for name in names], dtype=float))
    tint = _to_oklab(np.array([paper], dtype=float))[0]
    middle = float(lab[:, 0].mean())
    lab[:, 0] = lightness + (lab[:, 0] - middle) * spread
    lab[:, 1:] = lab[:, 1:] * chroma + tint[1:] * (1.0 - chroma)
    rgb = np.clip(np.rint(_from_oklab(lab)), 0, 255).astype(int)
    return {name: tuple(int(v) for v in rgb[i]) for i, name in enumerate(names)}


#: Each look's ground: the biome paint, the colour a biome missing from it
#: takes, and the sea's deep, middle and shallow tones. The four print looks
#: after the first two are the atlas side of the Render Studio art
#: directions of the same names (world/cartography.py ART_DIRECTIONS).
PALETTES = {
    "atlas": (_ATLAS_PAINT, (176, 182, 132),
              (54, 84, 106), (86, 120, 142), (130, 168, 182)),
    "parchment": (_PARCHMENT_PAINT, (176, 182, 132),
                  (78, 106, 122), (104, 134, 148), (150, 180, 186)),
    "woodcut": (_derived_paint(_ATLAS_PAINT, 0.9, 0.3, 0.12, (239, 227, 198)), (236, 225, 197),
                (222, 220, 206), (228, 225, 210), (234, 230, 214)),
    "watercolour": (_derived_paint(_ATLAS_PAINT, 0.84, 0.8, 0.9, (251, 247, 238)), (208, 214, 160),
                    (104, 150, 194), (136, 180, 212), (198, 224, 234)),
    "portolan": (_derived_paint(_ATLAS_PAINT, 0.86, 0.32, 0.3, (232, 212, 166)), (226, 206, 160),
                 (217, 207, 174), (225, 215, 184), (233, 224, 197)),
    "admiralty": (_derived_paint(_ATLAS_PAINT, 0.86, 0.28, 0.35, (230, 212, 159)), (226, 208, 156),
                  (251, 252, 251), (232, 243, 247), (144, 197, 224)),
    # The Admiralty chart by night: dark slate land, navy water deepening
    # offshore, the linework in cyan.
    "admiralty_navy": (_derived_paint(_ATLAS_PAINT, 0.38, 0.2, 0.15, (54, 70, 84)), (50, 66, 80),
                       (8, 24, 44), (14, 38, 64), (34, 78, 112)),
    # Slate land on near-black water: the ladder kept, all of it dark.
    "night": (_derived_paint(_ATLAS_PAINT, 0.36, 0.45, 0.18, (64, 70, 82)), (62, 68, 78),
              (12, 16, 22), (18, 25, 33), (34, 48, 60)),
}

#: Each look's paper and inks: the sheet's paper (its margin and the halo
#: under its lettering), the ink of coast, type and furniture, and the sea's
#: linework -- the offshore hachures, the depth contours, the shelf break,
#: the pale shelf just inside the shore and the rhumb web -- then the
#: rivers, the lakes' shallow, deep and shore colours, the wash under a
#: forest, and how far the terrain stamps are printed in the look's two
#: inks rather than their own colours (``stamp_tone``, 0 to 1): all the way
#: for a woodcut, part way for the vellum and the chart. A look with a pale
#: sea draws its sea lines in ink, where a dark sea takes them pale.
ATLAS_INKS = {
    "atlas": {"paper": (232, 219, 190), "ink": (58, 46, 34), "sea_line": (224, 239, 242),
              "depth": (236, 246, 250), "shelf": (40, 66, 84), "shore": (250, 250, 240), "rhumb": (232, 242, 248),
              "river": (64, 104, 132, 255), "river_case": (38, 62, 82, 165),
              "lake": ((132, 174, 192), (58, 104, 134), (44, 74, 92)), "forest": (46, 74, 48)},
    "woodcut": {"paper": (241, 230, 204), "ink": (27, 23, 20), "sea_line": (42, 36, 32),
                "depth": (42, 36, 32), "shelf": (42, 36, 32), "shore": (250, 244, 228), "rhumb": (42, 36, 32),
                "river": (34, 30, 28, 255), "river_case": (34, 30, 28, 165), "stamp_tone": 1.0,
                "lake": ((212, 214, 204), (190, 192, 182), (27, 23, 20)), "forest": (60, 52, 44)},
    "watercolour": {"paper": (251, 247, 238), "ink": (74, 58, 44), "sea_line": (236, 244, 248),
                    "depth": (236, 244, 248), "shelf": (52, 86, 124), "shore": (252, 250, 240), "rhumb": (236, 244, 248),
                    "river": (84, 108, 156, 195), "river_case": (52, 72, 120, 100),
                    "lake": ((176, 206, 226), (128, 170, 204), (70, 104, 150)), "forest": (52, 96, 56)},
    "portolan": {"paper": (239, 227, 200), "ink": (43, 33, 26), "sea_line": (96, 74, 52),
                 "depth": (96, 74, 52), "shelf": (96, 74, 52), "shore": (246, 236, 212), "rhumb": (168, 50, 30),
                 "river": (63, 111, 134, 255), "river_case": (43, 33, 26, 150), "stamp_tone": 0.55,
                 "lake": ((176, 192, 176), (126, 150, 140), (60, 66, 56)), "forest": (74, 92, 56)},
    "admiralty": {"paper": (246, 241, 227), "ink": (28, 35, 40), "sea_line": (60, 111, 147),
                  "depth": (60, 111, 147), "shelf": (60, 111, 147), "shore": (250, 248, 238), "rhumb": (163, 48, 122),
                  "river": (60, 111, 147, 255), "river_case": (36, 67, 90, 165), "stamp_tone": 0.35,
                  "lake": ((172, 212, 231), (127, 188, 220), (36, 67, 90)), "forest": (70, 96, 64)},
    "admiralty_navy": {"paper": (12, 24, 40), "ink": (200, 236, 242), "sea_line": (110, 214, 230),
                       "depth": (110, 214, 230), "shelf": (110, 214, 230), "shore": (40, 64, 86),
                       "rhumb": (224, 112, 192), "river": (92, 200, 230, 255), "river_case": (10, 20, 34, 150),
                       "stamp_tone": 0.85, "lake": ((30, 66, 96), (18, 44, 70), (110, 214, 230)),
                       "forest": (30, 50, 50)},
    # A dark sheet inverts the duotone: the stamps' linework comes out pale
    # on the slate, as chalk on a board.
    "night": {"paper": (20, 26, 34), "ink": (226, 222, 210), "sea_line": (111, 214, 230),
              "depth": (70, 120, 140), "shelf": (90, 160, 180), "shore": (70, 82, 96), "rhumb": (111, 214, 230),
              "river": (88, 184, 220, 255), "river_case": (14, 20, 28, 150), "stamp_tone": 0.85,
              "lake": ((40, 70, 88), (22, 40, 54), (111, 214, 230)), "forest": (26, 44, 40)},
}
ATLAS_INKS["parchment"] = ATLAS_INKS["atlas"]

#: How a look draws, beyond its colours (read by world/atlas_stages.py and
#: ``_draw_labels``). Every key a look leaves out draws as the CartoVox
#: atlas always has, so the two default looks are unchanged.
#:
#: ``ground``: ``paint`` (the biome colours), ``flat`` (one tone of the
#: look's land, a little darker uphill; the stamps, hatching or hachures
#: carry the terrain) or ``wash`` (the biome colours as watercolour: bled
#: edges that dry darker, and pigment granulating in the paper).
#: ``relief``: ``shade`` (a lit surface), ``hatch`` (engraved strokes on
#: the shadowed slopes, thicker where it is darker) or ``hachure`` (short
#: strokes down the fall line, heavier where the ground is steeper).
#: ``relief_strength`` scales the lit surface. ``sea``: ``tint`` or
#: ``lines`` (cut horizontal lines, close inshore and opening out).
#: ``coast``: ``ink``, ``red`` (inked and edged inside with red, as a
#: portolan colours its shores) or ``wet`` (no hard line: a soft darker
#: edge where the wash dried). ``coast_weight`` scales the inked shore;
#: ``coast_lines`` overrides how many lines echo it offshore.
#: ``forest_wash`` scales the wash under forests; ``stamps`` keeps a share
#: of each stamp group (world/atlas_plate_edits.py ``KIND_GROUP``) and
#: ``stamp_inks`` prints a group in its own colour; ``rivers`` scales their
#: width and ``river_case`` draws their dark bank. ``rhumb_roses`` draws a
#: web of rhumb lines from that many wind roses over the sea; ``isobaths``
#: are depth contours in metres and ``soundings`` scatters depths over the
#: sea in fathoms, as a chart does. ``realm_wash`` scales the realms' tint
#: and ``border_ink`` rules every frontier in one colour; ``uphill`` scales
#: the warmth the highlands are painted with and ``paper_mix`` lets the
#: paper through the land's paint. ``stamp_cut`` cuts the stamps to two
#: hard tones, as a block prints them; ``stamp_duo`` is the dark and light
#: a look tones its stamps between in place of its ink and paper, and
#: ``stamp_alpha`` lets the ground show through them. ``coast_names``
#: writes coastal places at right angles to the shore.
#:
#: Watercolour's own: ``sea`` ``wash`` lays the sea as glazes by distance
#: from the shore, each drying with a pooled edge; ``blooms`` scatters
#: cauliflower backruns through the washes; ``paper_lights`` leaves bare
#: paper on the sunlit slopes and in a ragged margin inside the coast;
#: ``stamp_wash`` paints each stamp group as a pale transparent wash in its
#: own tint (group -> dark tint; other groups keep their colours) and ``stamp_bleed``
#: softens their edges by that share of a stamp's width; ``border_band``
#: colours a band inside each frontier in place of a ruled line, and
#: ``road_ink`` draws each road as one fine line in that ink. ``hachure_ink``
#: is the colour a chart's hachures are drawn in.
PLATE_STYLE_DEFAULT = {
    "ground": "paint", "relief": "shade", "relief_strength": 1.0, "sea": "tint",
    "coast": "ink", "coast_weight": 1.0, "coast_lines": None, "forest_wash": 1.0,
    "stamps": {}, "stamp_inks": {}, "rivers": 1.0, "river_case": True,
    "rhumb_roses": 0, "isobaths": (), "soundings": False,
    "realm_wash": 1.0, "border_ink": None, "uphill": 1.0, "paper_mix": 0.0, "coast_names": False,
    "stamp_cut": False, "stamp_duo": None, "duo_tone": 1.0, "stamp_alpha": 1.0,
    "blooms": 0.0, "paper_lights": 0.0, "stamp_wash": None, "stamp_bleed": 0.0,
    "border_band": False, "road_ink": None, "hachure_ink": (104, 82, 58),
}
PLATE_STYLES = {
    "woodcut": {"ground": "flat", "relief": "hatch", "relief_strength": 0.0, "sea": "lines",
                "coast_weight": 1.7, "coast_lines": 4, "forest_wash": 0.0,
                "stamps": {"forest": 0.55, "mountain": 0.8}, "stamp_cut": True,
                "stamp_inks": {"settlement": (178, 54, 31)}, "rivers": 0.42, "river_case": False,
                "realm_wash": 0.0, "border_ink": (178, 54, 31), "uphill": 0.0},
    "watercolour": {"ground": "wash", "relief_strength": 0.55, "sea": "wash", "coast": "wet",
                    "coast_lines": 0, "forest_wash": 0.25, "rivers": 0.45, "river_case": False,
                    "paper_mix": 0.38, "stamp_alpha": 0.72, "duo_tone": 0.0,
                    "stamp_wash": {"mountain": (100, 94, 124), "forest": (64, 110, 70)},
                    "stamp_bleed": 0.025, "stamps": {"forest": 0.8},
                    "blooms": 1.0, "paper_lights": 1.0, "realm_wash": 0.5, "border_band": True,
                    "road_ink": (122, 88, 62, 190), "uphill": 0.3},
    "portolan": {"ground": "flat", "relief_strength": 0.35, "coast": "red", "coast_weight": 1.15,
                 "coast_lines": 0, "forest_wash": 0.0,
                 "stamps": {"forest": 0.12, "mountain": 0.4},
                 "stamp_inks": {"settlement": (168, 50, 30)}, "rivers": 0.55, "river_case": False,
                 "rhumb_roses": 9, "realm_wash": 0.0, "border_ink": (168, 50, 30), "uphill": 0.25,
                 "coast_names": True},
    "admiralty": {"ground": "flat", "relief": "hachure", "relief_strength": 0.0, "coast_lines": 0,
                  "forest_wash": 0.0, "stamps": {"forest": 0.0, "mountain": 0.0},
                  "rivers": 0.6, "river_case": False,
                  "isobaths": (-20.0, -50.0, -100.0, -200.0, -1000.0, -2000.0), "soundings": True,
                  "realm_wash": 0.0, "border_ink": (163, 48, 122), "uphill": 0.0},
    "night": {"relief_strength": 1.2, "forest_wash": 0.7, "uphill": 0.0, "realm_wash": 0.25,
              "stamp_duo": ((10, 14, 20), (150, 160, 174)),
              "stamp_inks": {"settlement": (255, 211, 107)}},
}

PLATE_STYLES["admiralty_navy"] = {**PLATE_STYLES["admiralty"], "border_ink": (224, 112, 192),
                                  "hachure_ink": (96, 170, 188),
                                  "stamp_duo": ((8, 18, 30), (150, 196, 210))}

#: The plate's lettering and margin by look: each name's ink and halo, the
#: margin, frame and rule, ``faces`` mapping a ladder's face to the look's
#: own (``display@900`` is a face at that weight), ``scale`` on every name
#: and ``profile`` the label budget (world/labels.py) the look letters to.
#: The default entries are the colours the atlas always lettered in.
LETTERING_DEFAULT = {
    "sea": (234, 242, 248), "sea_halo": (36, 60, 80),
    "continent": (56, 42, 28), "continent_halo": (246, 238, 216),
    "realm": (94, 70, 48), "realm_halo": (248, 242, 224),
    "halo": (248, 242, 226), "own": (88, 52, 70),
    "land": (84, 66, 44), "forest": (44, 72, 40), "wetland": (40, 76, 74), "sand": (122, 86, 42),
    "range": (60, 46, 30), "wall": (52, 44, 38),
    "power": (88, 48, 88), "power_halo": (246, 236, 246), "built_halo": (246, 240, 228),
    "town_halo": (250, 245, 230), "capital": (32, 24, 16), "capital_leader": (70, 56, 40, 200),
    "city": (52, 40, 28), "city_leader": (92, 76, 58, 170),
    "village": (70, 58, 44), "village_leader": (110, 92, 70, 150),
    "water": (30, 66, 94), "water_halo": (228, 240, 246),
    "lane": (96, 78, 46), "lane_halo": (238, 240, 232),
    "margin": (238, 228, 202), "frame": (124, 111, 88), "frame_inner": (206, 194, 164),
    "rule": (190, 178, 148), "subtitle": (96, 78, 56),
    "mark": (58, 46, 34), "mark_halo": (250, 244, 226),
    "locator_sea": (196, 210, 214), "locator_land": (212, 196, 160),
    "faces": {}, "scale": 1.0, "profile": None,
}


def _lettering(ink, halo, red, water, water_halo, margin, frame, **more):
    """A look's lettering: one ink and halo for the land's names, a second
    colour for what it marks out, and its water's ink and halo."""
    out = {"sea": water, "sea_halo": water_halo, "continent": ink, "continent_halo": halo,
           "realm": red, "realm_halo": halo, "halo": halo, "own": red,
           "land": ink, "forest": ink, "wetland": ink, "sand": ink, "range": ink, "wall": ink,
           "power": red, "power_halo": halo, "built_halo": halo, "town_halo": halo,
           "capital": ink, "capital_leader": (*ink, 200), "city": ink, "city_leader": (*ink, 170),
           "village": ink, "village_leader": (*ink, 150), "water": water, "water_halo": water_halo,
           "lane": ink, "lane_halo": water_halo, "margin": margin, "frame": frame,
           "frame_inner": margin, "rule": frame, "subtitle": ink, "mark": ink, "mark_halo": halo}
    out.update(more)
    return out


LETTERINGS = {
    # Woodtype capitals cut heavy, black on the land and the sea alike, the
    # realms and capitals in the second colour; fewer names, larger.
    "woodcut": _lettering((27, 23, 20), (241, 230, 204), (150, 40, 24), (27, 23, 20), (232, 233, 224),
                          (241, 230, 204), (27, 23, 20), capital=(150, 40, 24),
                          locator_sea=(212, 214, 204), locator_land=(241, 230, 204),
                          faces={"display": "display@900", "body": "display@800",
                                 "italic": "display@700"},
                          scale=1.12, profile="quiet"),
    # A light italic hand in sepia, the waters lettered in their own blue.
    "watercolour": _lettering((92, 70, 52), (251, 247, 238), (146, 78, 92), (52, 92, 132), (246, 249, 248),
                              (251, 247, 238), (150, 128, 104), sea=(52, 92, 132),
                              forest=(64, 98, 60), wetland=(52, 98, 98), sand=(140, 96, 52),
                              locator_sea=(181, 211, 226), locator_land=(227, 220, 170),
                              faces={"display": "italic@400", "body": "italic@380"}),
    # Red and black: the great ports and the waters in red, the rest black,
    # in the chart-maker's hand.
    "portolan": _lettering((43, 33, 26), (239, 227, 200), (168, 50, 30), (168, 50, 30), (239, 227, 200),
                           (239, 227, 200), (96, 74, 52), capital=(168, 50, 30),
                           locator_sea=(225, 215, 184), locator_land=(232, 212, 166),
                           faces={"body": "italic@500"}, profile="quiet"),
    # Chart conventions: upright roman for the land, sloping for the water,
    # in black and a hydrographic navy.
    "admiralty": _lettering((28, 35, 40), (246, 241, 227), (28, 35, 40), (36, 67, 90), (251, 252, 251),
                            (246, 241, 227), (28, 35, 40), power=(163, 48, 122),
                            locator_sea=(232, 243, 247), locator_land=(230, 212, 159),
                            faces={"display": "body@600"}),
    # The chart by night: pale cyan names on navy halos, the waters cyan.
    "admiralty_navy": _lettering((200, 236, 242), (10, 22, 38), (200, 236, 242), (110, 214, 230), (8, 22, 40),
                                 (12, 24, 40), (110, 180, 196), power=(224, 112, 192),
                                 mark=(200, 236, 242), mark_halo=(10, 22, 38), rule=(40, 72, 96),
                                 locator_sea=(14, 38, 64), locator_land=(50, 66, 80),
                                 faces={"display": "body@600"}),
    # Pale names on dark halos, the realms in a soft gold.
    "night": _lettering((234, 230, 218), (13, 17, 23), (232, 196, 120), (140, 204, 224), (10, 14, 20),
                        (20, 26, 34), (90, 104, 120), capital=(255, 222, 140), mark=(255, 211, 107),
                        mark_halo=(13, 17, 23), rule=(60, 72, 86),
                        locator_sea=(18, 25, 33), locator_land=(66, 72, 82)),
}
PLATE_STYLE = dict(PLATE_STYLE_DEFAULT)
LETTERING = dict(LETTERING_DEFAULT)


def _look_profile(profile):
    """The label budget a plate letters to: the author's, unless they left
    the default and the look letters to its own (``LETTERING["profile"]``)."""
    return LETTERING["profile"] if LETTERING["profile"] and profile == "balanced" else profile

# Module-level defaults, rebound per render by `_use_palette`.
LAND_PAINT = _ATLAS_PAINT
SEA_DEEP, SEA_MID, SEA_SHALLOW = PALETTES["atlas"][2:]
_FALLBACK_PAINT = PALETTES["atlas"][1]
SEA_LINE, DEPTH_LINE, SHELF_LINE, SHORE_GLOW, RHUMB = (
    ATLAS_INKS["atlas"][key] for key in ("sea_line", "depth", "shelf", "shore", "rhumb"))


def _use_palette(key):
    """Select the ground ramp, paper and inks for this plate; unknown names
    fall back to atlas."""
    global LAND_PAINT, SEA_DEEP, SEA_MID, SEA_SHALLOW, _FALLBACK_PAINT
    global PAPER, INK, SEA_LINE, DEPTH_LINE, SHELF_LINE, SHORE_GLOW, RHUMB
    global RIVER_INK, RIVER_CASE, STAMP_TONE, LAKE_INKS, FOREST_WASH, PLATE_STYLE, LETTERING
    key = key if key in PALETTES else "atlas"
    PLATE_STYLE = {**PLATE_STYLE_DEFAULT, **PLATE_STYLES.get(key, {})}
    LETTERING = {**LETTERING_DEFAULT, **LETTERINGS.get(key, {})}
    paint, fallback, deep, mid, shallow = PALETTES[key]
    LAND_PAINT = paint
    _FALLBACK_PAINT = fallback
    SEA_DEEP, SEA_MID, SEA_SHALLOW = deep, mid, shallow
    inks = ATLAS_INKS[key]
    PAPER, INK = inks["paper"], inks["ink"]
    SEA_LINE, DEPTH_LINE, SHELF_LINE, SHORE_GLOW, RHUMB = (
        inks[name] for name in ("sea_line", "depth", "shelf", "shore", "rhumb"))
    RIVER_INK, RIVER_CASE = inks["river"], inks["river_case"]
    STAMP_TONE = float(inks.get("stamp_tone", 0.0))
    LAKE_INKS, FOREST_WASH = inks["lake"], inks["forest"]


def toned_stamp(sprite, group=None):
    """A terrain stamp printed in the plate look's ink on its paper.

    Each pixel's lightness picks its colour between the two, so the
    drawing's shading and linework survive and only its colours go;
    ``STAMP_TONE`` is how far. A stamp group the look prints in its own
    colour (``PLATE_STYLE["stamp_inks"]``) takes that ink all the way. The
    stamp itself is returned under a look that keeps its colours.
    """
    own = PLATE_STYLE["stamp_inks"].get(group)
    washes = PLATE_STYLE["stamp_wash"]
    if washes is not None and sprite is not None and own is None:
        # Terrain in pale washes; a town keeps its body colour, as a
        # painter picks the towns out in gouache over the washes.
        return _washed_stamp(sprite, washes[group]) if group in washes else sprite
    duo = PLATE_STYLE["stamp_duo"]
    tone = 1.0 if own is not None else PLATE_STYLE["duo_tone"] if duo is not None else STAMP_TONE
    alpha = float(PLATE_STYLE["stamp_alpha"])
    if (tone <= 0.0 and alpha >= 1.0) or sprite is None:
        return sprite
    dark, light = duo if duo is not None and own is None else (own if own is not None else INK, PAPER)
    pixels = np.asarray(sprite.convert("RGBA"), dtype=np.float32)
    grey = (pixels[..., :3] @ np.array([0.299, 0.587, 0.114], np.float32)) / 255.0
    grey = np.clip((grey - 0.12) / 0.8, 0.0, 1.0)
    if PLATE_STYLE["stamp_cut"]:
        # Cut, not shaded: each pixel is ink or bare paper, with a pixel's
        # width of softening so the edge is crisp but not jagged. The
        # drawing's painted grain is smoothed first, or it cuts to speckle.
        from PIL import ImageFilter
        smooth = Image.fromarray(np.rint(grey * 255).astype(np.uint8)).filter(
            ImageFilter.GaussianBlur(max(0.8, sprite.width / 70.0)))
        grey = np.asarray(smooth, dtype=np.float32) / 255.0
        grey = np.clip((grey - 0.3) / 0.08 + 0.5, 0.0, 1.0)
        pixels[..., 3] = np.clip((pixels[..., 3] - 150.0) / 30.0 + 0.5, 0.0, 1.0) * 255.0
    grey = grey[..., None]
    duotone = np.array(dark, np.float32) + (np.array(light, np.float32) - np.array(dark, np.float32)) * grey
    pixels[..., :3] = pixels[..., :3] * (1.0 - tone) + duotone * tone
    pixels[..., 3] *= alpha
    return Image.fromarray(np.clip(np.rint(pixels), 0, 255).astype(np.uint8), "RGBA")


def _washed_stamp(sprite, tint):
    """A stamp painted as a pale transparent wash in ``tint``
    (world/map_print_looks.py ``wash_stamp``), its edge run a little
    (``stamp_bleed``) and the ground showing through (``stamp_alpha``)."""
    from PIL import ImageFilter
    from .map_print_looks import wash_stamp
    pixels = wash_stamp(np.asarray(sprite.convert("RGBA")), tint)
    pixels[..., 3] *= float(PLATE_STYLE["stamp_alpha"])
    image = Image.fromarray(np.clip(np.rint(pixels), 0, 255).astype(np.uint8), "RGBA")
    bleed = float(PLATE_STYLE["stamp_bleed"]) * sprite.width
    if bleed >= 0.4:
        image = image.filter(ImageFilter.GaussianBlur(bleed))
    return image


def _paint_for(name):
    if name not in LAND_PAINT:
        # An author's own biome paints in its own colour, softened toward
        # the plate's paper like the ramp beside it (world/custom_biomes.py).
        from .custom_biomes import active, rgb
        for row in active():
            if row["name"] == name:
                return tuple(int(round(0.75 * c + 0.25 * f))
                             for c, f in zip(rgb(row["colour"]), _FALLBACK_PAINT))
    return LAND_PAINT.get(name, _FALLBACK_PAINT)


# ---------------------------------------------------------------------------
# Sampling helper
# ---------------------------------------------------------------------------

def _meander(pts, amplitude, wavelength, phase):
    """
    Put the wander back into a channel that D8 routing straightened.

    Flow can only leave a cell in one of eight directions, so on smooth ground
    a river comes out as a dead-straight run -- and a plate full of parallel
    straight lines reads as a comb, which is the one thing a river never looks
    like. The displacement here is perpendicular to the local direction and its
    amplitude is a fraction of a grid cell, so it stays inside the tolerance the
    simulation actually resolves: this is drawing the same channel, not moving
    it. Phase comes from the river's own identity, so it is deterministic.
    """
    if len(pts) < 4 or amplitude <= 0:
        return pts
    a = np.asarray(pts, float)
    seg = np.hypot(*(a[1:] - a[:-1]).T)
    s = np.concatenate([[0.0], np.cumsum(seg)])
    d = np.gradient(a, axis=0)
    n = np.stack([-d[:, 1], d[:, 0]], axis=-1)
    ln = np.hypot(n[:, 0], n[:, 1])
    n = n / np.maximum(ln, 1e-6)[:, None]
    # Two wavelengths, so the wander is not itself a regular wave.
    off = (np.sin(s / wavelength + phase)
           + 0.45 * np.sin(s / (wavelength * 0.41) + phase * 2.3)) * amplitude
    # Pin the ends: the mouth and the headwater are where the simulation is
    # certain, and a river that leaves its own mouth is a bug, not a meander.
    taper = np.clip(np.minimum(s, s[-1] - s) / max(s[-1] * 0.12, 1e-6), 0, 1)
    out = a + n * (off * taper)[:, None]
    # Pillow's line drawing wants plain tuples, not rows of an array.
    return [(float(x), float(y)) for x, y in out]


def _chaikin(pts, iterations=2):
    """
    Corner-cutting subdivision.

    D8 flow routing can only leave a cell in one of eight directions, so a
    channel comes out as long straight runs meeting at 45-degree kinks. Cutting
    the corners turns that staircase back into something a river would do.
    """
    for _ in range(iterations):
        if len(pts) < 3:
            break
        out = [pts[0]]
        for a, b in zip(pts[:-1], pts[1:]):
            out.append((a[0] * 0.75 + b[0] * 0.25, a[1] * 0.75 + b[1] * 0.25))
            out.append((a[0] * 0.25 + b[0] * 0.75, a[1] * 0.25 + b[1] * 0.75))
        out.append(pts[-1])
        pts = out
    return pts


def _dashed(d, pts, fill, width, dash=16, gap=11):
    """A broken stroke, for sea lanes."""
    if len(pts) < 2:
        return
    pts = _chaikin(pts, 2)
    acc = 0.0
    on = True
    for a, b in zip(pts[:-1], pts[1:]):
        dx, dy = b[0] - a[0], b[1] - a[1]
        seg = float(np.hypot(dx, dy))
        if seg < 1e-6:
            continue
        t = 0.0
        while t < 1.0:
            left = (dash if on else gap) - acc
            step = left / seg
            t1 = min(1.0, t + step)
            if on:
                x0 = a[0] + dx * t
                y0 = a[1] + dy * t
                x1 = a[0] + dx * t1
                y1 = a[1] + dy * t1
                d.line([(x0, y0), (x1, y1)], fill=fill, width=int(width))
            used = (t1 - t) * seg
            acc += used
            t = t1
            if acc >= (dash if on else gap) - 1e-6:
                acc = 0.0
                on = not on


# Rebound per render by `_use_palette`, with the look's other inks.
RIVER_INK = (64, 104, 132, 255)
RIVER_CASE = (38, 62, 82, 165)
STAMP_TONE = 0.0
LAKE_INKS = ((132, 174, 192), (58, 104, 134), (44, 74, 92))
FOREST_WASH = (46, 74, 48)


def _stroke(d, pts, widths, fill=None, case=None,
            case_extra=0.0, refine=True):
    """
    Draw a river as overlapping round segments, so it tapers smoothly.

    `case_extra` widens a darker line drawn underneath. A single flat stroke
    reads as a pen scratch at any width; a channel with a casing reads as a
    trough cut into the ground, which is what makes a trunk river look like the
    main stem instead of a thicker tributary.
    """
    if len(pts) < 2:
        return
    # The plate's look's river ink, read when drawn (``_use_palette``).
    fill = RIVER_INK if fill is None else fill
    case = RIVER_CASE if case is None else case
    n0 = len(pts)
    pts = _chaikin(pts) if refine else list(pts)
    # Resample the widths onto the subdivided polyline.
    if n0 > 1 and len(pts) != n0:
        idx = np.linspace(0, n0 - 1, len(pts))
        widths = list(np.interp(idx, np.arange(n0), widths))

    passes = ((case, case_extra), (fill, 0.0)) if case_extra > 0 else ((fill, 0.0),)
    for colour, extra in passes:
        for i in range(len(pts) - 1):
            w = max(1.0, (widths[i] + widths[i + 1]) * 0.5 + extra)
            d.line([pts[i], pts[i + 1]], fill=colour, width=int(round(w)))
            r = w * 0.5
            x, y = pts[i + 1]
            d.ellipse([x - r, y - r, x + r, y + r], fill=colour)


def _shade(col, f):
    return tuple(int(np.clip(c * f, 0, 255)) for c in col)


# ---------------------------------------------------------------------------
# Painterly helpers
# ---------------------------------------------------------------------------

def _value_noise_compact(rng, shape, scale, octaves=4, gain=0.5):
    """Build fBm at its reduced working resolution and return ``(small, shape)``.

    Callers that need the field again in a later stage (``canvas.drift``) can
    keep the tiny ``small`` plane between stages and expand it on demand with
    :func:`_expand_noise` to obtain bit-identical pixels without holding a full
    supersampled float32 plane across unrelated stages.
    """
    H, W = shape
    # Work at a resolution that still resolves the smallest octave.
    finest = float(scale) * (0.5 ** (octaves - 1))
    step = max(1, int(min(finest / 2.0, 8.0)))
    wh, ww_ = max(4, H // step), max(4, W // step)

    total = np.zeros((wh, ww_), np.float32)
    amp, norm, sc = 1.0, 0.0, float(scale) / step
    for _ in range(octaves):
        hh = max(2, int(wh / max(sc, 1)))
        wl = max(2, int(ww_ / max(sc, 1)))
        lay = rng.normal(0, 1, (hh, wl)).astype(np.float32)
        # Accumulated a band at a time: fine noise works at the plate's own
        # size, where a whole ``lay * amp`` temporary is another full plane.
        im_lay = Image.fromarray(lay, mode="F").resize((ww_, wh), Image.BICUBIC)
        lay = np.asarray(im_lay, dtype=np.float32)
        im_lay.close()
        if amp == 1.0:
            total += lay
        else:
            for y0 in range(0, wh, 512):
                y1 = min(wh, y0 + 512)
                total[y0:y1] += lay[y0:y1] * amp
        del lay, im_lay
        norm += amp
        amp *= gain
        sc *= 0.5
    total /= max(norm, 1e-6)
    return total, (H, W)


def _expand_noise(small, shape):
    """Expand a compact noise plane from :func:`_value_noise_compact` to ``shape``."""
    H, W = shape
    if small.shape == (H, W):
        return small
    return np.asarray(Image.fromarray(small, mode="F")
                      .resize((W, H), Image.BICUBIC), np.float32)


def _value_noise(rng, shape, scale, octaves=4, gain=0.5):
    """
    Cheap fBm by upsampling white noise at halving scales.

    Octaves are summed at a reduced working size and the sum is enlarged once
    at the end. Enlarging every octave to the full supersampled plate first --
    which is what this used to do -- allocated four buffers the size of the
    sheet to produce one, and on a continent plate that was gigabytes of
    transient for a field whose finest detail is several pixels across anyway.
    """
    small, target = _value_noise_compact(rng, shape, scale, octaves=octaves, gain=gain)
    return _expand_noise(small, target)


def _brush(rng, shape, scale, angle_deg=38.0):
    """
    Directional streaks, like the drag of a loaded brush.

    Built by generating noise that is stretched along one axis and then rotated,
    which is what separates a painted wash from uniform grain.
    """
    # Built on a reduced square and enlarged once. The rotation needs a canvas
    # 1.5x the long edge to avoid clipping its own corners, so doing it at full
    # supersampled size meant a buffer more than twice the area of the plate --
    # for a texture whose finest feature is `scale` pixels wide.
    H, W = shape
    step = max(1, int(min(scale, 6.0)))
    wh, ww_ = max(8, H // step), max(8, W // step)
    big = int(max(wh, ww_) * 1.5)
    sc = max(1.0, scale / step)
    n = rng.normal(0, 1, (max(2, int(big // (sc * 6))), max(2, int(big // sc)))
                   ).astype(np.float32)
    im = Image.fromarray(n, mode="F").resize((big, big), Image.BICUBIC)
    im = im.rotate(angle_deg, resample=Image.BILINEAR)
    arr = np.asarray(im)[(big - wh) // 2:(big - wh) // 2 + wh,
                         (big - ww_) // 2:(big - ww_) // 2 + ww_]
    del im, n
    arr = (arr - arr.mean()) / (arr.std() + 1e-6)
    if arr.shape != (H, W):
        arr = np.asarray(Image.fromarray(np.ascontiguousarray(arr, np.float32),
                                         mode="F").resize((W, H), Image.BICUBIC),
                         np.float32)
    return arr


def _box(a, k):
    """
    Two passes of a separable box filter, radius `k` cells.

    Written to hold as few full-size temporaries as it can: on a supersampled
    continent plate one array is a couple of hundred megabytes, and the naive
    pad/cumsum/vstack form kept four of them alive at once for every blur in
    the renderer.
    """
    # The compiled passes (world/plate_kernel.py): the same running sums in
    # the same order, without the padded scratch planes.
    from .plate_kernel import box
    compiled = box(a, k)
    if compiled is not None:
        return compiled
    out = np.asarray(a, np.float32)
    win = 2 * k + 1
    # Scratch: one padded running-sum plane per axis, reused by the second
    # pass, and two result planes used alternately, so the four axis passes
    # cost four allocations rather than eight. Each is a full plate.
    scratch = {}
    results = [None, None]
    step = 0
    for _ in range(2):
        for axis in (0, 1):
            n = out.shape[axis]
            # One scratch buffer with the leading zero row/column built in, so
            # the running sum needs neither a pad nor a stack.
            shape = ((n + 2 * k + 1, out.shape[1]) if axis == 0
                     else (out.shape[0], n + 2 * k + 1))
            c = scratch.get(axis)
            if c is None:
                c = scratch[axis] = np.empty(shape, np.float32)
            if axis == 0:
                c[0] = 0.0
                c[1:k + 1] = out[0]
                c[k + 1:k + 1 + n] = out
                c[k + 1 + n:] = out[-1]
            else:
                c[:, 0] = 0.0
                c[:, 1:k + 1] = out[:, :1]
                c[:, k + 1:k + 1 + n] = out
                c[:, k + 1 + n:] = out[:, -1:]
            np.cumsum(c, axis=axis, out=c)
            result = results[step % 2]
            if result is None:
                result = results[step % 2] = np.empty(out.shape, np.float32)
            if axis == 0:
                np.subtract(c[win:], c[:-win], out=result)
            else:
                np.subtract(c[:, win:], c[:, :-win], out=result)
            out = result
            out /= win
            step += 1
    return out


def _soft(a, r, exact=False):
    """
    Box blur on a float array (Pillow's blur rejects mode 'F').

    Wide blurs are computed on a decimated copy and enlarged back. This is not
    a speed trade: a box filter of radius r *is* a low-pass filter, so it has
    already discarded everything finer than r, and evaluating it on a grid many
    times finer than its own kernel carries no information. On a supersampled
    continent plate the widest of these has a radius near a thousand pixels,
    and doing it exactly cost more memory than the rest of the renderer put
    together.

    Pass `exact` where the answer *is* the shape -- the sub-cell smoothing the
    coastline is built from -- rather than a smooth field about to be
    thresholded. A bare radius test cannot tell those apart: the same shoreline
    blur is 6 px on a world sheet and 24 px on a regional one.
    """
    k = max(1, int(round(r)))
    a = np.asarray(a, np.float32)
    if exact or k < 16:
        return _box(a, k)
    h, w = a.shape
    f = int(np.clip(k // 8, 1, 16))
    if f <= 1:
        return _box(a, k)
    hh, ww = max(4, h // f), max(4, w // f)
    # BOX on the way down is an area average, which is the correct prefilter
    # before decimating; BILINEAR there leaves aliasing along the edges that
    # then shows up as a percent-level error against the exact answer.
    small = np.asarray(Image.fromarray(a, mode="F").resize((ww, hh), Image.BOX))
    small = _box(np.ascontiguousarray(small), max(1, int(round(k / f))))
    return np.asarray(Image.fromarray(small, mode="F")
                      .resize((w, h), Image.BILINEAR), np.float32)


# ---------------------------------------------------------------------------
# Symbols
# ---------------------------------------------------------------------------

def _mountain(d, x, y, size, snow, rock=(126, 116, 108), rng=None):
    """A peak: lit left face, shadowed right face, optional snow cap."""
    hgt = size * 1.35
    base = size
    left = (x - base, y)
    right = (x + base, y)
    apex = (x + (rng.random() - 0.5) * size * 0.3 if rng is not None else x, y - hgt)

    d.polygon([left, apex, (x, y)], fill=_shade(rock, 1.18), outline=None)
    d.polygon([(x, y), apex, right], fill=_shade(rock, 0.74), outline=None)
    d.line([left, apex, right], fill=_shade(rock, 0.45), width=max(1, int(size / 7)))

    if snow > 0.02:
        capy = y - hgt * (0.45 + 0.35 * snow)
        t = (capy - y) / (-hgt)
        lx = x - base * (1 - t)
        rx = x + base * (1 - t)
        d.polygon([(lx, capy), apex, (rx, capy),
                   (x + (rx - x) * 0.35, capy + size * 0.22),
                   (x - (x - lx) * 0.45, capy - size * 0.05)],
                  fill=(246, 248, 250))


def _hill(d, x, y, size, col):
    d.pieslice([x - size, y - size, x + size, y + size], 180, 360,
               fill=_shade(col, 0.86), outline=_shade(col, 0.6))


def _conifer(d, x, y, size, col):
    dark = _shade(col, 0.62)
    d.line([(x, y), (x, y - size * 0.35)], fill=_shade(col, 0.45), width=max(1, int(size / 4)))
    for i, f in enumerate((1.0, 0.72, 0.46)):
        top = y - size * (0.55 + 0.55 * i)
        wdt = size * 0.62 * f
        d.polygon([(x - wdt, top + size * 0.42), (x, top - size * 0.15),
                   (x + wdt, top + size * 0.42)], fill=dark if i % 2 else _shade(col, 0.74))


def _broadleaf(d, x, y, size, col):
    d.line([(x, y), (x, y - size * 0.5)], fill=_shade(col, 0.42), width=max(1, int(size / 4)))
    r = size * 0.55
    for dx, dy, f in ((-0.5, -0.55, 0.85), (0.5, -0.55, 0.85), (0, -0.95, 1.0)):
        cx, cy = x + dx * r, y + dy * r * 1.5
        d.ellipse([cx - r * f, cy - r * f, cx + r * f, cy + r * f],
                  fill=_shade(col, 0.7 + 0.2 * f))


def _palm(d, x, y, size, col):
    d.line([(x, y), (x + size * 0.2, y - size * 1.1)], fill=(120, 96, 62),
           width=max(1, int(size / 5)))
    tipx, tipy = x + size * 0.2, y - size * 1.1
    for a in (-2.6, -2.0, -1.1, -0.5, 0.2):
        ex = tipx + np.cos(a) * size * 0.85
        ey = tipy + np.sin(a) * size * 0.6
        d.line([(tipx, tipy), (ex, ey)], fill=_shade(col, 0.65), width=max(1, int(size / 5)))


def _dune(d, x, y, size, col):
    d.arc([x - size, y - size * 0.6, x + size, y + size * 0.6], 190, 350,
          fill=_shade(col, 0.72), width=max(1, int(size / 4)))
    d.arc([x - size * 0.5, y - size * 0.25, x + size * 0.5, y + size * 0.5], 195, 345,
          fill=_shade(col, 0.8), width=max(1, int(size / 5)))


def _marsh(d, x, y, size, col):
    for i in (-1, 0, 1):
        d.line([(x + i * size * 0.4, y), (x + i * size * 0.4, y - size * 0.9)],
               fill=_shade(col, 0.55), width=max(1, int(size / 5)))
    d.line([(x - size, y + size * 0.3), (x + size, y + size * 0.3)],
           fill=(126, 158, 168), width=max(1, int(size / 5)))


def _volcano(d, x, y, size, rng):
    base, hgt = size * 1.15, size * 1.3
    d.polygon([(x - base, y), (x - size * 0.3, y - hgt), (x + size * 0.3, y - hgt),
               (x + base, y)], fill=(72, 62, 60))
    d.polygon([(x - base, y), (x - size * 0.3, y - hgt), (x, y - hgt), (x, y)],
              fill=(96, 84, 80))
    d.ellipse([x - size * 0.34, y - hgt - size * 0.16, x + size * 0.34, y - hgt + size * 0.16],
              fill=(196, 70, 34))
    for _ in range(2):
        sx = x + (rng.random() - 0.5) * size * 0.5
        d.line([(sx, y - hgt), (sx + (rng.random() - 0.5) * size, y)],
               fill=(214, 96, 30), width=max(1, int(size / 6)))


def _ice_floe(d, x, y, size):
    d.ellipse([x - size, y - size * 0.6, x + size, y + size * 0.6], fill=(246, 250, 253),
              outline=(196, 214, 226))



# --- fantasy terrain -------------------------------------------------------

def _mushroom(d, x, y, size, col):
    stalk = _shade(col, 0.55)
    d.line([(x, y), (x, y - size * 0.85)], fill=stalk, width=max(1, int(size / 3)))
    d.pieslice([x - size * 0.8, y - size * 1.45, x + size * 0.8, y - size * 0.35],
               180, 360, fill=col, outline=_shade(col, 0.6))
    for dx in (-0.35, 0.2):
        d.ellipse([x + dx * size - size * 0.13, y - size * 1.15,
                   x + dx * size + size * 0.13, y - size * 0.92],
                  fill=_shade(col, 1.35))


def _deadtree(d, x, y, size, col):
    d.line([(x, y), (x, y - size * 1.1)], fill=col, width=max(1, int(size / 4)))
    for a, l in ((-0.9, 0.6), (0.8, 0.55), (-0.5, 0.4), (0.4, 0.45)):
        ty = y - size * (0.55 + l * 0.5)
        d.line([(x, ty), (x + np.sin(a) * size * l, ty - np.cos(a) * size * l * 0.5)],
               fill=col, width=max(1, int(size / 6)))


def _crystal(d, x, y, size, col):
    for k, (dx, h, w) in enumerate(((0.0, 1.25, 0.30), (-0.42, 0.85, 0.22), (0.40, 0.95, 0.24))):
        bx = x + dx * size
        d.polygon([(bx - w * size, y), (bx, y - h * size), (bx + w * size, y)],
                  fill=_shade(col, 1.0 + 0.18 * (k % 2)))
        d.line([(bx, y - h * size), (bx, y)], fill=_shade(col, 0.72),
               width=max(1, int(size / 7)))


def _lava(d, x, y, size, rng):
    d.ellipse([x - size, y - size * 0.55, x + size, y + size * 0.55], fill=(58, 44, 42))
    for _ in range(3):
        ax = x + (rng.random() - 0.5) * size * 1.5
        ay = y + (rng.random() - 0.5) * size * 0.8
        r = size * (0.16 + rng.random() * 0.24)
        d.ellipse([ax - r, ay - r * 0.6, ax + r, ay + r * 0.6],
                  fill=(226, 108, 34) if rng.random() > 0.4 else (248, 178, 62))


def _floating(d, x, y, size, col):
    """An isle hanging in the air: rock, a hint of green, and its own shadow."""
    d.ellipse([x - size * 1.2, y + size * 0.55, x + size * 1.2, y + size * 1.0],
              fill=(0, 0, 0, 60))
    d.polygon([(x - size, y), (x + size, y), (x + size * 0.35, y + size * 0.75),
               (x - size * 0.25, y + size * 0.6)], fill=(126, 112, 104))
    d.ellipse([x - size, y - size * 0.42, x + size, y + size * 0.34], fill=col)


def _ice_spire(d, x, y, size):
    d.polygon([(x - size * 0.4, y), (x, y - size * 1.35), (x + size * 0.4, y)],
              fill=(228, 242, 250), outline=(176, 202, 220))


def _whirl(d, x, y, size):
    for k in range(3):
        r = size * (1.0 - k * 0.27)
        d.arc([x - r, y - r, x + r, y + r], 20 + k * 110, 320 + k * 110,
              fill=(226, 236, 242), width=max(1, int(size / 7)))


# --- works of people -------------------------------------------------------

def _city(d, x, y, size, tier=2):
    """tier 0 = hamlet, 1 = town, 2 = city, 3 = capital."""
    wall = (86, 70, 58)
    roof = (150, 78, 62)
    if tier <= 0:
        d.rectangle([x - size * 0.35, y - size * 0.45, x + size * 0.35, y],
                    fill=(212, 200, 178), outline=wall)
        d.polygon([(x - size * 0.45, y - size * 0.45), (x, y - size * 0.85),
                   (x + size * 0.45, y - size * 0.45)], fill=roof)
        return
    r = size * (0.62 if tier == 1 else 0.85)
    d.ellipse([x - r, y - r * 0.72, x + r, y + r * 0.5], fill=(214, 202, 180),
              outline=wall, width=max(1, int(size / 6)))
    n = 3 if tier == 1 else 5
    for k in range(n):
        a = np.pi * (0.15 + 0.7 * k / max(n - 1, 1))
        tx = x - np.cos(a) * r * 0.72
        ty = y - np.sin(a) * r * 0.5 - r * 0.2
        d.rectangle([tx - size * 0.13, ty - size * 0.5, tx + size * 0.13, ty],
                    fill=(226, 216, 196), outline=wall)
        d.polygon([(tx - size * 0.2, ty - size * 0.5), (tx, ty - size * 0.85),
                   (tx + size * 0.2, ty - size * 0.5)], fill=roof)
    if tier >= 3:
        # a crown of rays, so the seat of a realm reads at a glance
        for k in range(8):
            a = 2 * np.pi * k / 8
            d.line([(x + np.cos(a) * r * 1.15, y + np.sin(a) * r * 0.8),
                    (x + np.cos(a) * r * 1.5, y + np.sin(a) * r * 1.05)],
                   fill=(196, 152, 60), width=max(1, int(size / 7)))


def _ruin(d, x, y, size):
    col = (176, 168, 150)
    for dx, h in ((-0.5, 0.9), (0.0, 0.55), (0.55, 1.05)):
        d.rectangle([x + dx * size - size * 0.16, y - size * h,
                     x + dx * size + size * 0.16, y], fill=col, outline=(112, 104, 92))


# ---------------------------------------------------------------------------
# Decoration
# ---------------------------------------------------------------------------

def _compass(d, cx, cy, r, north=0.):
    d.ellipse([cx - r, cy - r, cx + r, cy + r], outline=_shade(INK, 1.6), width=max(2, int(r / 18)))
    d.ellipse([cx - r * 0.76, cy - r * 0.76, cx + r * 0.76, cy + r * 0.76],
              outline=_shade(INK, 2.0), width=max(1, int(r / 26)))
    for k in range(4):
        a = north + np.pi / 2 * k
        tip = (cx + np.sin(a) * r * 0.92, cy - np.cos(a) * r * 0.92)
        l = (cx + np.sin(a + np.pi / 2) * r * 0.17, cy - np.cos(a + np.pi / 2) * r * 0.17)
        rr = (cx + np.sin(a - np.pi / 2) * r * 0.17, cy - np.cos(a - np.pi / 2) * r * 0.17)
        d.polygon([tip, l, (cx, cy)], fill=_shade(INK, 1.35))
        d.polygon([tip, rr, (cx, cy)], fill=_shade(INK, 0.75))
    for k in range(4):
        a = north + np.pi / 2 * k + np.pi / 4
        tip = (cx + np.sin(a) * r * 0.55, cy - np.cos(a) * r * 0.55)
        l = (cx + np.sin(a + np.pi / 2) * r * 0.11, cy - np.cos(a + np.pi / 2) * r * 0.11)
        rr = (cx + np.sin(a - np.pi / 2) * r * 0.11, cy - np.cos(a - np.pi / 2) * r * 0.11)
        d.polygon([tip, l, (cx, cy)], fill=_shade(INK, 1.15))
        d.polygon([tip, rr, (cx, cy)], fill=_shade(INK, 0.65))


def _scalebar(d, x, y, px_per_km, width_px, font=None):
    # Choose the largest round distance that fits the allotted width.
    best = 50
    for km in (50, 100, 200, 250, 500, 1000, 2000, 2500, 5000, 10000):
        if km * px_per_km <= width_px:
            best = km
    if best * px_per_km > width_px:
        from .map_furniture import _nice
        best = _nice(width_px / px_per_km)
    seg = best / 5.0
    h = max(4, int(width_px * 0.018))
    for i in range(5):
        x0 = x + i * seg * px_per_km
        x1 = x0 + seg * px_per_km
        d.rectangle([x0, y, x1, y + h],
                    fill=_shade(INK, 1.4) if i % 2 else PAPER, outline=_shade(INK, 1.2))
    if font:
        # Baseline-anchored above the bar. Anchored from the top, a 39 px face
        # hung 22 px above a 9 px bar lands squarely on it -- which is what the
        # sheet used to show.
        #
        # The midpoint label is dropped when the bar is too short to hold it.
        # A round distance that fits the allotted width says nothing about
        # whether three numbers fit above it, and on a continent sheet they did
        # not: "500" and "1,000 km" printed on top of each other.
        ty = y - h * 0.7
        bar = best * px_per_km
        end = f"{best:,g} km"
        mid = f"{best / 2:,g}"
        try:
            w_zero = d.textlength("0", font=font)
            w_end = d.textlength(end, font=font)
            w_mid = d.textlength(mid, font=font)
        except Exception:
            w_zero = w_end = w_mid = bar
        d.text((x, ty), "0", fill=INK, font=font, anchor="lb")
        d.text((x + bar, ty), end, fill=INK, font=font, anchor="rb")
        gap = bar - w_zero - w_end - w_mid
        if gap > w_mid * 1.4:
            d.text((x + bar * 0.5, ty), mid, fill=INK, font=font, anchor="mb")


_FONT_CACHE = {}
_FACE_CACHE = {}

# Papyrus is the single loudest "amateur fantasy map" tell. A restrained didone
# for display and a workhorse serif for labels is what published plates
# actually use.
#
# Faces are looked for in three places, in order:
#
#   1. assets/fonts/ in the repo -- drop EB Garamond, IM Fell or Cinzel in here
#      and every plate picks them up, on any machine, with no code change.
#   2. the host's own library, which on a Mac has Didot and Baskerville.
#   3. the faces matplotlib installs, which are always present because
#      matplotlib is already a dependency. STIXGeneral is a Times-alike with a
#      real italic, so the plate degrades to something a reader would accept
#      rather than to Pillow's bitmap default.
#
# The last rung is what makes this honest: the atlas never silently loses its
# italics because a machine has no Supplemental folder.
_ASSET_FONT_DIR = os.path.join(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))), "assets", "fonts")

#: The faces shipped with the studio (web/vendor/fonts, OFL). They come
#: after an author's own assets and before whatever the host machine has,
#: so an illustrated sheet letters the same on every platform.
_VENDOR_FONT_DIR = os.path.join(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))), "web", "vendor", "fonts")
_VENDOR_FACES = {
    "display": ["Cinzel-Variable.ttf"],
    "body": ["Newsreader-Variable.ttf"],
    "italic": ["Newsreader-Italic-Variable.ttf"],
    "sans": ["Archivo-Variable.ttf"],
}


def _face_candidates(style):
    """Every file the style would try, in order: assets, bundled, host, matplotlib."""
    assets, system, bundled = _FACE_STACKS.get(style, _FACE_STACKS["body"])
    candidates = [os.path.join(_ASSET_FONT_DIR, n) for n in assets]
    candidates += [os.path.join(_VENDOR_FONT_DIR, n)
                   for n in _VENDOR_FACES.get(style, _VENDOR_FACES["body"])]
    candidates += system
    mpl = _mpl_font_dir()
    if mpl:
        candidates += [os.path.join(mpl, n) for n in bundled]
    return candidates


def _mpl_font_dir():
    try:
        import matplotlib
        return os.path.join(matplotlib.get_data_path(), "fonts", "ttf")
    except Exception:
        return None


_FACE_STACKS = {
    "sans": ([], ["/System/Library/Fonts/Supplemental/Arial.ttf"], ["DejaVuSans.ttf"]),
    "display": (["EBGaramond-SemiBold.ttf", "Cinzel-Regular.ttf",
                 "IMFellEnglish-Regular.ttf", "EBGaramond-Regular.ttf"],
                ["/System/Library/Fonts/Supplemental/Didot.ttc",
                 "/System/Library/Fonts/Supplemental/Baskerville.ttc",
                 "/System/Library/Fonts/Supplemental/Georgia.ttf"],
                ["STIXGeneral.ttf", "DejaVuSerifDisplay.ttf", "DejaVuSerif.ttf"]),
    "body": (["EBGaramond-Regular.ttf", "IMFellEnglish-Regular.ttf",
              "Cinzel-Regular.ttf"],
             ["/System/Library/Fonts/Supplemental/Georgia.ttf",
              "/System/Library/Fonts/Supplemental/Charter.ttc",
              "/System/Library/Fonts/Supplemental/Baskerville.ttc"],
             ["STIXGeneral.ttf", "DejaVuSerif.ttf"]),
    "italic": (["EBGaramond-Italic.ttf", "IMFellEnglish-Italic.ttf"],
               ["/System/Library/Fonts/Supplemental/Georgia Italic.ttf",
                "/System/Library/Fonts/Supplemental/Baskerville.ttc"],
               ["STIXGeneralItalic.ttf", "DejaVuSerif-Italic.ttf"]),
}


def _face_path(style):
    """First readable file for this style, searched assets -> system -> bundled."""
    from . import author_fonts
    if author_fonts.is_author_font(style):
        path = author_fonts.font_path(style)
        if path:
            return path
        style = "body"
    if style in _FACE_CACHE:
        return _FACE_CACHE[style]
    from PIL import ImageFont
    for path in _face_candidates(style):
        try:
            ImageFont.truetype(path, 16)
        except Exception:
            continue
        _FACE_CACHE[style] = path
        return path
    _FACE_CACHE[style] = None
    return None


def lettering_faces():
    """Which face letters each role on a plate drawn now, and where it came from.

    Recorded with every named plate, so a sheet says whether it was lettered
    with an author's own face, the faces bundled with CartoVox, the host's
    library or Matplotlib's fallback -- the search order a machine without the
    first two falls through silently.
    """
    mpl = _mpl_font_dir()
    roots = ((_ASSET_FONT_DIR, "author assets"), (_VENDOR_FONT_DIR, "bundled"),
             (mpl, "matplotlib"))
    faces = {}
    for style in ("display", "body", "italic"):
        path = _face_path(style)
        if not path:
            faces[style] = {"file": None, "source": "Pillow default"}
            continue
        absolute = os.path.abspath(path)
        source = next((label for root, label in roots
                       if root and absolute.startswith(os.path.abspath(root) + os.sep)),
                      "host")
        faces[style] = {"file": os.path.basename(path), "source": source}
    return faces


def _font(size, style="body"):
    """A face at a size. ``style`` may carry a weight, ``display@900``: the
    bundled faces are variable, and a look that letters heavy or light sets
    its weight rather than shipping another file."""
    from PIL import ImageFont
    from . import author_fonts
    if author_fonts.is_author_font(style):
        path = author_fonts.font_path(style)
        if path:
            try:
                return ImageFont.truetype(path, int(size))
            except Exception:
                pass
        style = "body"
    key = (int(size), style)
    if key in _FONT_CACHE:
        return _FONT_CACHE[key]
    face, _, weight = str(style).partition("@")
    path = _face_path(face)
    out = None
    if path:
        try:
            out = ImageFont.truetype(path, int(size))
        except Exception:
            out = None
    if out is not None and weight:
        try:
            axes = out.get_variation_axes()
            out.set_variation_by_axes([
                float(weight) if bytes(axis.get("name") or b"").lower() in (b"weight", b"wght")
                else axis.get("default", axis["minimum"]) for axis in axes])
        except Exception:
            # A face that is not variable letters at its own weight.
            pass
    if out is None:
        try:
            out = ImageFont.load_default(int(size))
        except Exception:
            out = ImageFont.load_default()
    _FONT_CACHE[key] = out
    return out


# ---------------------------------------------------------------------------
# Main entry
# ---------------------------------------------------------------------------

def _ridge_points(elev, mask, rng, min_sep_px, tiers=(1.0, 0.62, 0.40),
                  broad_px=48, crest=None):
    """
    Peaks along the crest of a range, not on a lattice.

    ``crest`` is an optional plate-space mask of solved ridge centerlines
    (see ``world.ridge_skeleton``).  When present, the largest tier of peaks
    is drawn from the centerline band first so a range reads as the
    continuous structural system the simulation found; worlds saved without
    a skeleton fall back to the ridgeness walk unchanged.

    A jittered grid over the elevation mask gives a rectangular field of
    identical mountains -- the "wallpaper" problem. A range reads as a range
    because the big peaks follow the ridgeline, smaller ones sit on the
    shoulders, and the valleys are left empty. `ridgeness` is the elevation
    above its own local mean, which is positive exactly on crests; greedy
    selection in descending order with a spacing rule then walks that crest.
    """
    if not mask.any():
        return []
    # Read in place: a float32 plane is never written here, so a copy of it
    # was a plate-sized allocation for nothing.
    e = np.asarray(elev, np.float32)
    broad = _soft(e, broad_px)
    ridgeness = (e - broad) * mask

    out = []
    crest_band = None
    if crest is not None:
        crest_band = np.asarray(crest, dtype=bool) & mask
        if not crest_band.any():
            crest_band = None
    for tier_i, frac in enumerate(tiers):
        thr = np.percentile(ridgeness[mask], [88, 62, 30][min(tier_i, 2)])
        cand = mask & (ridgeness > thr)
        if tier_i == 0 and crest_band is not None:
            # The centerline decides where the big peaks stand; ridgeness
            # only orders them along it.
            crest_thr = np.percentile(ridgeness[mask], 40)
            cand = crest_band & (ridgeness > crest_thr)
            if not cand.any():
                cand = crest_band
        if not cand.any():
            continue
        ys, xs = np.nonzero(cand)
        order = np.argsort(-(ridgeness[ys, xs] + e[ys, xs] * 1e-4))
        ys, xs = ys[order], xs[order]
        sep = min_sep_px * (1.0 if tier_i == 0 else 0.72 if tier_i == 1 else 0.6)
        step = max(1, len(ys) // 40000)
        # Spacing tested against a spatial hash rather than against the last few
        # hundred picks. The linear scan was quadratic in the number of peaks and
        # also *wrong* once a range had more than a few hundred of them, because
        # anything older than the window stopped counting.
        cell = max(1.0, sep)
        gh = int(e.shape[0] / cell) + 2
        gw = int(e.shape[1] / cell) + 2
        occ = {}
        for y, x in zip(ys[::step], xs[::step]):
            gy, gx = int(y / cell), int(x / cell)
            ok = True
            for dy in (-1, 0, 1):
                for dx in (-1, 0, 1):
                    for ty, tx in occ.get((gy + dy, gx + dx), ()):
                        if (y - ty) ** 2 + (x - tx) ** 2 < sep * sep:
                            ok = False
                            break
                    if not ok:
                        break
                if not ok:
                    break
            if ok:
                occ.setdefault((gy, gx), []).append((y, x))
                out.append((int(y), int(x), frac))
    return out


def _poisson(rng, mask, weight, min_sep_px, tries=18):
    """
    Bridson-style blue-noise scatter, restricted to a mask.

    The jittered lattice this replaces is still visibly a lattice at regional
    scale; blue noise has no preferred direction, so a forest looks sown rather
    than planted in rows.
    """
    H, W = mask.shape
    cell = max(1.0, min_sep_px / np.sqrt(2))
    gh, gw = int(H / cell) + 1, int(W / cell) + 1
    grid = -np.ones((gh, gw), np.int32)
    pts = []

    ys, xs = np.nonzero(mask)
    if len(ys) == 0:
        return np.zeros((0, 2), int)
    n_target = int(min(len(ys) * 0.5, (H * W) / (min_sep_px * min_sep_px) * 1.6))
    if n_target <= 0:
        return np.zeros((0, 2), int)
    pick = rng.choice(len(ys), size=min(len(ys), n_target * 6), replace=False)

    for k in pick:
        y, x = int(ys[k]), int(xs[k])
        if rng.random() > weight[y, x]:
            continue
        gy, gx = int(y / cell), int(x / cell)
        ok = True
        for dy in (-2, -1, 0, 1, 2):
            for dx in (-2, -1, 0, 1, 2):
                ny, nx = gy + dy, gx + dx
                if 0 <= ny < gh and 0 <= nx < gw and grid[ny, nx] >= 0:
                    py, px = pts[grid[ny, nx]]
                    if (y - py) ** 2 + (x - px) ** 2 < min_sep_px * min_sep_px:
                        ok = False
                        break
            if not ok:
                break
        if ok:
            grid[gy, gx] = len(pts)
            pts.append((y, x))
    return np.array(pts, int) if pts else np.zeros((0, 2), int)


def _mask_edge(mask, width=2):
    """Cells on the inside boundary of a mask."""
    m = mask.astype(np.uint8)
    # The minimum of the four shifted copies, folded in one at a time rather
    # than stacked: the same values, without four copies of the plate at once.
    er = None
    for ax in (0, 1):
        for k in (-width, width):
            if er is None:
                er = np.roll(m, k, ax)
            else:
                np.minimum(er, np.roll(m, k, ax), out=er)
    return mask & (er == 0)


#: The smallest place of power the world sheet letters; smaller ones read only
#: on continent and regional sheets. Shared with the rebuild's plate
#: fingerprint (world/stage_checkpoint.py), which must know what a sheet reads.
WORLD_POWER_MIN_AREA_KM2 = 2.0e5


def plate_window(grid, region):
    """The cell window a plate's region crops to, as ``(r0, r1, c0, c1)``.

    Shared with the memory preflight so the announcement made before the atlas
    stage describes the same plates the renderer will actually build.

    A window across the date line has its eastern edge past 180 degrees (or
    east of its western one), and its columns run on past ``grid.w``: ``c1``
    is then up to ``c0 + grid.w``, and column ``grid.w + k`` is column ``k``
    again (``world.atlas_stages.PlateWindow``). Every other window is the
    run of columns it always was.
    """
    if region is None:
        return 0, grid.h, 0, grid.w
    lat_min, lat_max, lon_min, lon_max = region
    r0 = int(np.clip((90 - lat_max) / 180 * grid.h, 0, grid.h - 2))
    r1 = int(np.clip((90 - lat_min) / 180 * grid.h, r0 + 2, grid.h))
    if lon_max < lon_min:
        lon_max += 360.0
    if lon_min < -180.0:
        lon_min, lon_max = lon_min + 360.0, lon_max + 360.0
    elif lon_min >= 180.0:
        lon_min, lon_max = lon_min - 360.0, lon_max - 360.0
    if lon_max > 180.0 and lon_min > -180.0:
        # Across the date line: the window runs on east from its western
        # edge, at most once round.
        c0 = int(np.clip((lon_min + 180) / 360 * grid.w, 0, grid.w - 1))
        c1 = int(np.clip((lon_max + 180) / 360 * grid.w, c0 + 2, c0 + grid.w))
        if c1 > grid.w:
            return r0, r1, c0, c1
    c0 = int(np.clip((lon_min + 180) / 360 * grid.w, 0, grid.w - 2))
    c1 = int(np.clip((lon_max + 180) / 360 * grid.w, c0 + 2, grid.w))
    return r0, r1, c0, c1


def _plate_window_on(grid, r0, r1, c0, c1):
    """The window ``plate_window`` returned, able to count past the date line."""
    from .atlas_stages import PlateWindow
    return PlateWindow(int(r0), int(r1), int(c0), int(c1), int(grid.w))


def plan_plates(grid, cfg, plates, budget_bytes=None):
    """Preflight every plate at once, for the report shown before the stage.

    The author is told what the atlas will cost and what it will give up
    *before* forty minutes of rendering, rather than after a plate dies.
    """
    planned = []
    if not budget_bytes and plates and bool(getattr(cfg, "atlas_memory_guard", True)):
        # One reading of the free memory for the whole plan. Every reading
        # on macOS starts vm_stat, and beside a world in memory a dozen
        # plates spent a second starting it to read the same machine; each
        # plate is still sized against the memory free when it is planned.
        from .plate_memory import memory_budget_bytes
        budget_bytes = memory_budget_bytes(float(getattr(cfg, "atlas_memory_headroom", 0.70))) or None
    for plate in plates:
        r0, r1, c0, c1 = plate_window(grid, plate.get("region"))
        planned.append((plate, _preflight(cfg, plate.get("width_px") or 2600,
                                          r1 - r0, c1 - c0, report=lambda _p: None,
                                          budget_bytes=budget_bytes,
                                          source_shape=(grid.h, grid.w))))
    return planned


def atlas_memory_report(grid, cfg, plates, budget_bytes=None):
    """What the atlas stage will cost, and what it has already given up.

    Returned as both prose for the live generation log and a record for
    ``world_summary.json``, so the dashboard can show the same numbers after
    the fact that the author watched go past during the run.
    """
    from .plate_memory import machine_memory

    planned = plan_plates(grid, cfg, plates, budget_bytes=budget_bytes)
    guard_enabled = bool(getattr(cfg, "atlas_memory_guard", True))
    # A fixed-resource build deliberately opts out of machine-dependent plate
    # sizing.  Do not reintroduce host state through the informational report:
    # this path is used by the cross-process reproducibility gate, and a live
    # free-memory reading would make an otherwise identical world_summary.json
    # differ from one process to the next.
    available, total = machine_memory() if guard_enabled else (0, 0)
    peak = max((plan.peak_bytes for _plate, plan in planned), default=0)
    reduced = [(plate, plan) for plate, plan in planned if plan.reduced]

    lines = []
    if not planned:
        return {"plates": [], "lines": lines, "peak_bytes": 0,
                "available_bytes": available, "total_bytes": total,
                "reduced_count": 0}

    headline = (f"atlas memory: the largest of {len(planned)} plates needs about "
                f"{peak / 1e9:.1f} GB")
    if total:
        headline += (f"; this machine has {available / 1e9:.1f} GB free of "
                     f"{total / 1e9:.1f} GB")
    elif not guard_enabled:
        headline += "; adaptive memory guard is disabled"
    else:
        # Saying "unknown" is the honest version of the old behaviour, which
        # silently skipped the check on any platform it could not read.
        headline += "; free memory could not be read on this platform"
    if budget_bytes:
        headline += f"; the memory allowance is {budget_bytes / 1e9:.0f} GB"
    lines.append(headline)
    if budget_bytes and available and peak > available:
        # The allowance is the author's call and keeps plates the same from
        # run to run, so it is not cut to what is free -- only said.
        lines.append(f"the allowance is more than the {available / 1e9:.1f} GB free now: "
                     "close other programs, or plates may be slow or be left for later")
    for plate, plan in reduced:
        lines.append(f"{plate.get('file', 'plate')}: {plan.describe()}")
    if not reduced and total:
        lines.append("every plate fits at its requested size")

    return {
        "plates": [{"file": plate.get("file"), **plan.as_dict()}
                   for plate, plan in planned],
        "lines": lines,
        "peak_bytes": peak,
        "peak_gb": round(peak / 1e9, 2),
        "available_bytes": available,
        "total_bytes": total,
        "reduced_count": len(reduced),
    }


def _preflight(cfg, width_px, nrow, ncol, report=None, budget_bytes=None,
               source_shape=None):
    """Decide what this plate will actually be, before anything is allocated.

    The old guard only *warned*, only knew how to read Unix memory, and warned
    once per (width, factor) pair -- so on Windows it said nothing at all, and
    the run died in the middle of the second continent plate with the world
    already forty-three minutes old. This one measures the machine on every
    supported platform and returns a plate that fits.
    """
    from .plate_memory import memory_budget_bytes, plan_plate

    supersample = max(1, int(getattr(cfg, "atlas_supersample", 3)))
    if not bool(getattr(cfg, "atlas_memory_guard", True)):
        from .plate_memory import PlatePlan, estimate_peak_bytes, plate_height
        peak = estimate_peak_bytes(width_px, nrow, ncol, supersample)
        return PlatePlan(int(width_px), supersample,
                         plate_height(width_px, nrow, ncol), peak,
                         int(width_px), supersample, peak, 0, (),
                         requested_height_px=plate_height(width_px, nrow, ncol))

    plan = plan_plate(
        width_px, nrow, ncol, supersample,
        # A memory allowance (world.performance) is a fixed budget; without
        # one, the plate is sized against the memory free right now.
        budget_bytes=(int(budget_bytes) if budget_bytes else memory_budget_bytes(
            float(getattr(cfg, "atlas_memory_headroom", 0.70)))),
        max_dimension=int(getattr(cfg, "plate_max_dimension", 12000)),
        source_shape=source_shape,
    )
    if report is not None:
        report(plan)
    elif plan.reduced:
        print(f"    note: {plan.describe()}", flush=True)
    return plan


#: Plates are drawn side by side on threads (world/override.py
#: ``_render_plates``), and a plate's look is module state (``_use_palette``).
#: Plates in one look share it; a plate in another waits for them to finish.
_LOOK_GATE = threading.Condition()
_LOOK_HELD = {"key": None, "count": 0}


def plate_palette(cfg, out_path, furniture=True, plate_edits=None):
    """The look a plate is drawn in: the author's for that plate, or the atlas's."""
    from .atlas_plate_edits import PlateLook
    if plate_edits is not None:
        look = plate_edits
    elif furniture:
        look = PlateLook.for_plate(getattr(cfg, "out_dir", None), out_path)
    else:
        look = None
    return getattr(look, "palette", None) or getattr(cfg, "palette", "atlas")


def _in_plate_look(render):
    """Draw a plate with its look's paint and inks bound, and no plate in
    another look drawn beside it while they are."""
    signature = inspect.signature(render)

    @functools.wraps(render)
    def wrapper(*args, **kwargs):
        bound = signature.bind(*args, **kwargs)
        bound.apply_defaults()
        values = bound.arguments
        key = plate_palette(values["cfg"], values["out_path"], values["furniture"],
                            values["plate_edits"])
        key = key if key in PALETTES else "atlas"
        with _LOOK_GATE:
            while _LOOK_HELD["count"] and _LOOK_HELD["key"] != key:
                _LOOK_GATE.wait()
            if not _LOOK_HELD["count"]:
                _use_palette(key)
                _LOOK_HELD["key"] = key
            _LOOK_HELD["count"] += 1
        try:
            return render(*args, **kwargs)
        finally:
            with _LOOK_GATE:
                _LOOK_HELD["count"] -= 1
                if not _LOOK_HELD["count"]:
                    # Whatever is drawn between plates (the key page, a
                    # legend) keeps the inks it always had.
                    _use_palette("atlas")
                    _LOOK_HELD["key"] = None
                _LOOK_GATE.notify_all()
    return wrapper


@_releases_plate_caches
@_in_plate_look
def render_atlas(grid, cfg, elev, land, hydro, biome_id, canopy, out_path,
                 civ=None, fantasy=None, settle=None, tec=None, names=None,
                 region=None, width_px=2600, title=None, seed=0, mode=None,
                 memory_report=None, label_mode="full", companion_path=None,
                 progress=None, budget_bytes=None, veil=None, projection=None,
                 subject=None, source_grid_limit=True, label_edits=None,
                 furniture=True, ground=None, warp=None, rotation=0.0,
                 plate_edits=None):
    """
    region: (lat_min, lat_max, lon_min, lon_max), or None for the whole world.

    A regional crop is where this style belongs -- stamped symbols need room to
    read, and at whole-planet scale a mountain glyph would be smaller than the
    range it stands for.

    memory_report: called with the PlatePlan once the preflight has run, before
    any supersampled plane is allocated. Returns that plan, so a caller can
    record what was actually drawn.

    source_grid_limit: automatic coarse-source pages use a smaller delivered
    long edge, with the requested finish still recorded. False preserves an
    existing edition's dimensions for companions, lettering or explicit
    denser artwork; the machine memory guard continues to apply.

    label_mode: ``full`` draws the normal names, named legend, and cartouche;
    ``none`` omits every name-bearing overlay while retaining the thin frame
    and the same geographic field. Both carry the optional compass and scale
    when enabled in the frame editor for a continent or region.

    projection: an explicit world-sheet projection, independent of the live
    map's presentation. Omitted, the saved presentation continues to apply.

    companion_path: when supplied with ``label_mode="full"``, finalize a
    no-label companion from the same expensive painted/stamped base.  This is
    intentionally a finalization pass, not a second atlas render.

    progress: called with ``(fraction, label)`` as each drawing stage begins,
    ``fraction`` in 0..1 across this plate, so a caller can move a bar inside
    a plate that takes a minute or more.

    budget_bytes: plan the plate against this many bytes rather than the
    memory free when it starts (a memory allowance, ``world.performance``).

    veil: called as ``veil(img, (r0, r1, c0, c1), grid)`` on the finished,
    lettered map before the paper, projection and frame, returning the image
    to carry on with. A player's copy lays its campaign's fog here, so the
    fog is projected and framed with the map it covers. The window unpacks
    as ``(r0, r1, c0, c1)``; on a plate across the date line ``c1`` is past
    ``grid.w`` (see :func:`plate_window`).

    subject: a grid mask of the land the plate is about (a regional plate's
    realm, :func:`world.plates.subject_mask`). Its border is drawn and the
    land beyond it quieted (``atlas_stages.stage_subject``); omitted, the
    plate is drawn exactly as before.

    label_edits: the author's lettering corrections
    (world/atlas_label_edits.py), as the saved document. Omitted, they are
    read from the world folder (``cfg.out_dir``), so every redraw -- the
    Atlas screen's, an export's, the bound atlas's -- honours them.

    furniture: False draws the map and its names alone -- no frame, key,
    locator or cartouche -- and writes no file: a closer look at part of a
    plate (world/plate_zoom.py) lies inside the plate's own frame. Use it
    with ``cfg.atlas_margin`` off.

    ground: finer ground over exactly the plate's window of cells
    (world/plate_zoom_finer.py ``FinerGround``), for a closer look drawn
    where a built continent or region map, or the World map's sharpened
    ground, knows the land better than the saved cells: the heights, coast,
    biomes, forests, lakes and rivers are drawn from it, the settlements are
    set on its land, and realms, roads, names and the rest keep to the saved
    world. Omitted, the plate is drawn from the saved cells alone. River
    names are set along its rivers (``FinerGround.snap_course``).

    warp: lays the painted, stamped map onto another sheet before its names
    are set -- a curved world sheet's closer look (world/plate_zoom.py
    ``CurvedBlock``): ``warp.image(img)`` returns the picture the names are
    set on, ``warp.label_frame(r0, r1, c0, c1)`` where a cell lies on it,
    as world sheets on a curved projection set theirs. Use it with
    ``furniture`` off and ``projection="equirectangular"``.

    rotation: degrees anticlockwise the map is turned in its frame
    (an author's frame edit, world/atlas_plate_edits.py). ``region`` is
    then the frame itself: a window wide enough to fill it turned is drawn,
    turned and cut back to it, and the names are set upright on the turned
    map. Not on a world sheet, which keeps its projection's frame.

    plate_edits: the author's edits to this plate
    (world/atlas_plate_edits.py ``PlateLook``): its stamps, the layers it
    shows, its title and subtitle. Omitted, they are read from the world
    folder for the plate ``out_path`` names, so every redraw honours them;
    a closer look (``furniture`` off) has none unless given them.
    """
    label_mode = str(label_mode or "full").lower()
    if label_mode not in LABEL_MODES:
        raise ValueError("label_mode must be 'full' or 'none'")
    if companion_path is not None and label_mode != "full":
        raise ValueError("a companion can only be produced beside the full plate")
    # A failed retry must never inherit an audit from an earlier render of the
    # same path in this process.
    PLATE_AUDITS.pop(str(out_path), None)
    if companion_path is not None:
        PLATE_AUDITS.pop(str(companion_path), None)
    from .fantasy import FANTASY_COLOR, FANTASY_INDEX
    from .atlas_plate_edits import PlateLook, TurnedSheet
    rng = np.random.default_rng(seed + 991)
    if plate_edits is not None:
        look = plate_edits
    elif furniture:
        look = PlateLook.for_plate(getattr(cfg, "out_dir", None), out_path)
    else:
        look = PlateLook()
    # The author's title, on the cartouche and the names' own heading.
    title = look.title or title
    turn = float(rotation or 0.0) if furniture and warp is None and region is not None else 0.0
    frame_region = region
    turn_share = 1.0
    if turn:
        # Drawn over the window the turned frame cuts from, at the frame's
        # own scale, then turned and cut back (TurnedSheet).
        south, north, west, east = (float(v) for v in region)
        if east < west:
            east += 360.0
        rows = (north - south) * grid.h / 180.0
        cols = (east - west) * grid.w / 360.0
        big_rows, big_cols = TurnedSheet.drawn_extent(rows, cols, turn)
        mid_lat, mid_lon = (south + north) / 2.0, (west + east) / 2.0
        half_lat = min(89.5, big_rows * 90.0 / grid.h)
        half_lon = min(180.0, big_cols * 180.0 / grid.w)
        region = (max(-90.0, mid_lat - half_lat), min(90.0, mid_lat + half_lat),
                  mid_lon - half_lon, mid_lon + half_lon)
        turn_share = cols / max(big_cols, 1e-6)
        width_px = int(round(width_px / turn_share))

    from .atlas_stages import (
        PlateGeometry, PlateWindow, Resampler, StageTimer, prepare_fields,
        stage_base_paint, stage_coast_and_sea, stage_hydrography, stage_soundings,
        stage_leylines, stage_realms, stage_roads, stage_subject,
        stage_symbols, stage_terrain_wash, stage_walls)

    timer = StageTimer(progress=progress)
    with timer.stage("preflight"):
        # ---- window -------------------------------------------------------
        r0, r1, c0, c1 = plate_window(grid, region)
        if ground is not None and tuple(ground.whole) != (r0, r1, c0, c1):
            raise ValueError("The finer ground is not over this plate's cells")

        nrow, ncol = r1 - r0, c1 - c0
        # Everything below allocates against W, H and SS, so the preflight has
        # to come first and its answer has to be the one that is used.
        plan = _preflight(cfg, width_px, nrow, ncol, report=memory_report,
                          budget_bytes=budget_bytes,
                          source_shape=(grid.h, grid.w) if source_grid_limit else None)
        if (plan.source_max_dimension
                and max(plan.width_px, plan.height_px) > plan.source_max_dimension):
            # An extreme narrow frame cannot fit at the renderer's usable
            # width floor. Defer it before any working planes are allocated.
            raise MemoryError(
                "This crop cannot fit the coarse source-grid atlas limit at "
                "the smallest usable width; choose a wider frame or a finer source grid")
        W = plan.width_px
        H = plan.height_px
        SS = plan.supersample
        Wp, Hp = W * SS, H * SS

    window = PlateWindow(r0, r1, c0, c1, grid.w)
    resampler = Resampler(window, Wp, Hp)
    px_per_cell = Wp / ncol
    # Nominal symbol size, in *final* pixels. It has to be derived from the
    # delivered width, not the supersampled one: keyed to Wp, raising
    # atlas_supersample silently made every mountain and town bigger, so the
    # setting changed what was drawn instead of only how cleanly it was drawn.
    # The constant reproduces the long-standing look at the old factor of 2.
    sym = max(7.0, W / 82.5)
    # A flat world's sheet (world/planar_grid.py) has square cells of one
    # size and no projection: a pixel is the same ground everywhere on it.
    flat_sheet = getattr(grid, "plane", False)
    if flat_sheet:
        km_per_px = float(grid.cell_km) * ncol / W
    else:
        km_per_px = (2 * np.pi * grid.radius_km / grid.w) * ncol / W
    # The drawing language is chosen by scale here rather than further down,
    # because the coast, the rivers and the symbols all need to know it.
    if mode is None:
        mode = ("world" if km_per_px > 12.0
                else "continent" if km_per_px > 4.0 else "region")
    if turn and mode == "world":
        # A world sheet keeps its projection's frame; a turned frame is a
        # continent's sheet at the most.
        mode = "continent"
    geometry = PlateGeometry(W, H, SS, Wp, Hp, px_per_cell, sym, km_per_px, mode)

    with timer.stage("fields"):
        fields = prepare_fields(
            resampler, geometry, cfg, grid, elev, land, hydro, biome_id,
            canopy, fantasy, settle, names, rng, ground=ground)
    if ground is not None:
        # The settlements stand on the finer ground's land, their names with them.
        civ = ground.placed(civ)
    FID = fields.FID
    with timer.stage("base_paint"):
        canvas = stage_base_paint(fields, geometry, resampler, cfg,
                                  magic=look.shows("magic"))
    with timer.stage("terrain_wash"):
        stage_terrain_wash(canvas, fields, geometry, rng)
    with timer.stage("coast_and_sea"):
        stage_coast_and_sea(canvas, fields, geometry, resampler, cfg)
    # Each full supersampled plane is let go as soon as its last reader is
    # done: the shore ramp after the coast, the canvas and the shoreline
    # distance at the hand-over to Pillow, the paint drift after the rivers,
    # the working-size image after the downsample and the rest after the
    # subject. Held to the end of the plate they were gigabytes for nothing.
    fields = dataclasses.replace(fields, Lf=None)
    with timer.stage("realms"):
        world_dir = getattr(cfg, "out_dir", None)
        from .colour_ramps import realm_palette_colours
        from .nations import author_colours
        plate_pal_id = look.realm_palette or None
        stage_realms(canvas, fields, geometry, resampler, cfg, settle, rng,
                     wash=look.shows("realms"), borders=look.shows("borders"),
                     realm_colours=author_colours(world_dir) if world_dir else None,
                     realm_palette=realm_palette_colours(world_dir, plate_pal_id))

    # Raster run over: release the shoreline distance before allocating the
    # RGBA Pillow image, then hand the float canvas back to the OS before
    # hydrography allocates its lake planes.
    from .allocator import release_freed_blocks
    drift = canvas.drift
    canvas.sd = None
    canvas.drift = None
    img = canvas.to_image()
    canvas.rgb = None
    release_freed_blocks()

    with timer.stage("hydrography"):
        img = stage_hydrography(
            img, fields, geometry, resampler, cfg, grid, hydro, drift, rng,
            rivers=None if ground is None else ground.reaches,
            draw_rivers=look.shows("rivers"))
        if PLATE_STYLE["soundings"]:
            stage_soundings(img, fields, geometry)
    drift = None
    with timer.stage("roads"):
        if look.shows("roads"):
            stage_roads(img, geometry, resampler, settle)
    with timer.stage("symbols"):
        img, town_marks, drawn_stamps = stage_symbols(
            img, fields, geometry, resampler, cfg, seed, rng, tec, civ,
            settle, fantasy, look=look, grid=grid if furniture else None, names=names)
        # The author's walls stand over the forests and hills the symbols
        # stamped, over sea and land alike; a plate without one is unchanged.
        stage_walls(img, geometry, resampler, settle, grid)
    with timer.stage("leylines"):
        if look.shows("magic"):
            stage_leylines(img, geometry, resampler, cfg, grid, fantasy)

    # ---- downsample ----------------------------------------------------
    # This is the end of the expensive geometry, paint, and stamp pass.  Both
    # world variants are finalized from this one immutable base so asking for
    # the companion does not double the atlas-render cost.
    # Convert RGBA -> RGB then release the full supersampled RGBA image before
    # Lanczos allocates its working buffers; pixels are bit-identical to
    # ``img.convert("RGB").resize((W, H), Image.LANCZOS)``.
    rgb_img = img.convert("RGB")
    img = None
    release_freed_blocks()
    base_img = rgb_img.resize((W, H), Image.LANCZOS)
    del rgb_img
    release_freed_blocks()
    if subject is not None:
        with timer.stage("subject"):
            base_img = stage_subject(base_img, fields, geometry, window, cfg,
                                     subject)
    fields = None

    # The stamps drawn, in the delivered plate's pixels, for the Atlas
    # screen's stamp editor (world/atlas_plate_edits.py); kept beside the
    # sheet, not in its record.
    stamp_rows = [[key, kind, group, x / SS, y / SS, w / SS, h / SS, flags]
                  for key, kind, group, x, y, w, h, flags in drawn_stamps["rows"]]
    turned = None
    if turn:
        if look.shows("grid"):
            # Its lines turn with the map.
            _graticule(base_img, grid, W, H, r0, r1, c0, c1)
        # The frame's own size, as the plate unturned would be drawn.
        sr0, sr1, sc0, sc1 = plate_window(grid, frame_region)
        frame_w = max(8, int(round(W * turn_share)))
        frame_h = max(8, int(frame_w * (sr1 - sr0) / (sc1 - sc0)))
        turned = TurnedSheet((W, H), (min(W, frame_w), min(H, frame_h)), turn)
        base_img = turned.image(base_img)
        kept_rows = []
        for row in stamp_rows:
            tx, ty = turned.to_sheet(row[3], row[4])
            if 0 <= tx < turned.w and 0 <= ty < turned.h:
                kept_rows.append(row[:3] + [float(tx), float(ty)] + row[5:])
        stamp_rows = kept_rows
        W, H = turned.w, turned.h
    stamp_audit = {"rows": [[key, kind, group, round(x, 1), round(y, 1), round(w, 1),
                             round(h, 1), flags]
                            for key, kind, group, x, y, w, h, flags in stamp_rows],
                   "missing": list(drawn_stamps["missing"])}

    # The named legend determines the shared sheet height.  The unlabelled
    # plate deliberately keeps that same canvas and geographic field so the
    # pair can be overlaid pixel-for-pixel; it simply does not draw the named
    # rows into the apparatus band.
    all_legend_entries = (_legend_entries(fantasy, names, FID, grid, r0, r1, c0, c1)
                          if look.shows("magic") else [])
    plate_projection = "equirectangular"
    label_xy, cell_lookup, label_ppc = None, None, None
    label_box_on_sheet = None
    atlas_projection_frame = None
    if turned is not None:
        plate_projection = "turned"
        label_xy, cell_lookup, label_ppc = turned.label_frame(
            turned.big_w / ncol, r0, r1, c0, c1, grid.w)
    elif mode == "world" and not flat_sheet:
        # A flat world's sheet is drawn as it lies: no projection to choose.
        from .presentation import (load_presentation, normalise_projection, project_band,
                                   with_world_meridian)
        plate_projection = normalise_projection(projection or (
            load_presentation(cfg.out_dir)["projection"]
            if getattr(cfg, "out_dir", None) else "equirectangular"))
        # The world plate is opened about the world's own central meridian,
        # as the World map is, so its main continent is not cut in two.
        plate_projection = with_world_meridian(getattr(cfg, "out_dir", None) or "", plate_projection)
        if plate_projection != "equirectangular" and veil is None:
            band_south = 90.0 - r1 * 180.0 / grid.h
            band_north = 90.0 - r0 * 180.0 / grid.h
            # Paint and stamp once, then project the shared geography. Names
            # are placed afterwards, at projected positions, without warping
            # their letter shapes or their collision checks.
            base_img = project_band(base_img, plate_projection, band_south, band_north,
                                    background=LETTERING["margin"])
            from .atlas_projections import EXTENTS, fraction_box_on_sheet
            from .presentation import projection_base
            base = projection_base(plate_projection)
            if base in EXTENTS:
                to_sheet, from_sheet = projected_sheet(plate_projection, W, H, band_south, band_north)
                left, top = to_sheet(0, 0)
                right, bottom = to_sheet(1, 1)
                atlas_projection_frame = (left, top, right - left, bottom - top)

                def label_box_on_sheet(box):
                    x0, y0 = from_sheet(*box[:2])
                    x1, y1 = from_sheet(*box[2:])
                    return fraction_box_on_sheet(base, (x0, y0, x1, y1))

            label_xy, cell_lookup, label_ppc = _projected_label_frame(
                grid, plate_projection, W, H, r0, r1, c0, c1,
                band_south, band_north)
    if warp is not None:
        # Painted and stamped once, then laid onto the curved sheet; the
        # names are set afterwards at their places on it, unwarped.
        base_img = warp.image(base_img)
        label_xy, cell_lookup, label_ppc = warp.label_frame(r0, r1, c0, c1)
    names_w, names_h = (W, H) if warp is None else base_img.size

    def key_px(row, col):
        """A frame cell's place on the delivered plate, projected or not."""
        if label_xy is not None:
            return label_xy(row + r0 - 0.5, col + c0 - 0.5)
        return col * W / ncol, row * H / nrow

    # Measured as drawn: a patch the projection squeezes to a hairline is
    # not keyed (world/atlas_key.py drawn_key).
    from .atlas_key import drawn_key
    all_legend_entries = drawn_key(all_legend_entries, key_px, W)
    # Continent and regional sheets carry a locator inset at the right of
    # the margin band: a whole-world silhouette with this sheet's frame on
    # it, so a reader always knows where the sheet lies.
    locator_w = int(W * 0.115) if (mode != "world" and cfg.atlas_margin) else 0
    locator_h = (max(8, int(locator_w * grid.height_km / grid.width_km)) if flat_sheet
                 else locator_w // 2)
    legend_rows = _legend_layout(
        all_legend_entries, W, _legend_font(W),
        reserve=(locator_w + int(W * 0.02)) if locator_w else 0)[1]
    # The margin key's heading is a row of its own above the swatches.
    band = max(38, int(W * 0.045),
               int(24 + (legend_rows + (1 if all_legend_entries else 0)) * W * 0.018),
               int((locator_h * 1.3 if flat_sheet else locator_w * 0.65) + 12)) \
        if cfg.atlas_margin else 0
    frame_pad = frame_widths(W, H + band)[0]

    def finalize(active_label_mode, target_path):
        img = base_img.copy()
        has_names = active_label_mode == "full"

        # ---- graticule --------------------------------------------------
        # Drawn under the names so type always wins, and on both lettering
        # variants: a coordinate net is geography, not a label. Its degrees
        # are set after the names, where no name stands: a name placed over
        # a degree hid both.
        degrees = []
        # Not on a curved sheet's closer look: its net is not straight.
        if flat_sheet and warp is None and turned is None and look.shows("grid"):
            # A flat world has no meridians: a grid of round km from the
            # sheet's middle, on the world sheet too (it is not projected).
            _km_grid(img, grid, W, H, r0, r1, c0, c1, inset=frame_pad * 1.7,
                     letters=degrees)
        elif atlas_projection_frame is not None and look.shows("grid"):
            _projected_graticule(img, plate_projection, atlas_projection_frame)
        elif mode != "world" and warp is None and turned is None and look.shows("grid"):
            _graticule(img, grid, W, H, r0, r1, c0, c1,
                       inset=frame_pad * 1.7, letters=degrees)

        # ---- labels -----------------------------------------------------
        # Drawn after the downsample so type is crisp rather than resampled,
        # and in descending importance so the big names claim space first.
        plate_edits = None
        taken = []
        if has_names and names is not None:
            from .atlas_label_edits import PlateEdits
            from .atlas_label_edits import load as load_label_edits
            if isinstance(label_edits, PlateEdits):
                # A closer look's own view of its plate's edits
                # (world/plate_zoom.py ``look_edits``).
                plate_edits = label_edits
            else:
                edits_doc = (label_edits if label_edits is not None
                             else load_label_edits(getattr(cfg, "out_dir", None)))
                plate_edits = PlateEdits(edits_doc, target_path)
            audit = _draw_labels(
                img, grid, cfg, names, mode, names_w, names_h, ncol, nrow,
                r0, r1, c0, c1, land, elev, hydro, civ, settle,
                fantasy, biome_id, km_per_px, title=title,
                margin=frame_pad * 1.7,
                plate=os.path.basename(str(target_path)),
                ridge_skeleton=(getattr(tec, "ridge_skeleton_mask", None)
                                if tec is not None else None),
                projected_xy=label_xy, cell_lookup=cell_lookup,
                label_ppc=label_ppc, label_edits=plate_edits,
                river_course=None if ground is None else ground.snap_course,
                own_regions=look.shows("own_regions"), box_on_sheet=label_box_on_sheet,
                taken=taken)
            audit["label_mode"] = "full"
            audit["lettering_faces"] = lettering_faces()
            PLATE_AUDITS[str(target_path)] = audit
            if audit and (audit.get("dropped_count", 0) or audit["clipped"]
                          or audit["overlaps"] or audit["misplaced"]):
                tag = os.path.basename(str(target_path))
                print(f"    labels {tag}: {audit['placed']} set, "
                      f"{audit.get('dropped_count', len(audit['dropped']))} dropped, "
                      f"{audit['clipped']} clipped, {audit['overlaps']} overlapping, "
                      f"{len(audit['misplaced'])} off their feature",
                      flush=True)
                tally = {
                    label_class: row["dropped"]
                    for label_class, row in audit.get("by_class", {}).items()
                    if row.get("dropped")
                }
                print("      dropped: "
                      + ", ".join(f"{k}x{v}" for k, v in sorted(tally.items())),
                      flush=True)
                major = [k for k, _w in audit["dropped"]
                         if not k.startswith(("city ", "town ", "village ",
                                              "lane "))]
                for key in major[:10]:
                    print(f"        {key}", flush=True)
        else:
            PLATE_AUDITS[str(target_path)] = {
                "schema_version": 1,
                "profile": str(getattr(cfg, "atlas_label_profile", "balanced")),
                "mode": mode,
                "label_mode": "none",
                "offered": 0,
                "placed": 0,
                "dropped_count": 0,
                "by_class": {},
                "dropped": [],
                "clipped": 0,
                "overlaps": 0,
                "misplaced": [],
            }
        if degrees:
            _letter_degrees(ImageDraw.Draw(img, "RGBA"), degrees, taken)

        if veil is not None:
            img = veil(img, window, grid)
            # Campaign veils operate in saved-cell space and cover the names
            # too. Preserve that contract before projecting the veiled copy.
            if mode == "world" and plate_projection != "equirectangular":
                img = project_band(img, plate_projection,
                                   90.0 - r1 * 180.0 / grid.h,
                                   90.0 - r0 * 180.0 / grid.h,
                                   background=LETTERING["margin"])

        if not furniture:
            return img
        if flat_sheet and mode == "world":
            # The scale holds everywhere on a flat sheet, and north is its top.
            _sheet_scale(img, W, H, km_per_px, inset=frame_pad * 1.7)

        # ---- lay the plate onto a sheet with a margin ------------------
        navigation = (max(34, int(round(W * .04))) if look.compass_scale
                      and mode in ("continent", "region") else 0)
        sheet_height = H + band + navigation
        if band or navigation:
            sheet = Image.new("RGB", (W, sheet_height), LETTERING["margin"])
            sheet.paste(img, (0, 0))
            img = sheet
        d = ImageDraw.Draw(img, "RGBA")

        # ---- thin frame and optional named apparatus -------------------
        pad = frame_pad
        plate_border = getattr(look, "plate_border", None)
        if plate_border:
            from .furniture_designs import paint_border
            border_band = max(6.0, pad * 2.2)
            paint_border(img, 0, 0, W - 1, sheet_height - 1, border_band,
                         max(1.0, pad * 0.35), plate_border)
        else:
            d.rectangle([0, 0, W - 1, sheet_height - 1],
                        outline=LETTERING["frame"], width=pad)
            d.rectangle([pad, pad, W - pad - 1, sheet_height - pad - 1],
                        outline=LETTERING["frame_inner"],
                        width=frame_widths(W, H + band)[1] - pad)

        f = _legend_font(W)
        if band or navigation:
            d.line([(pad, H), (W - pad, H)], fill=LETTERING["rule"], width=1)
        if navigation:
            _navigation(d, W, H, navigation, grid, window, turned, rose=getattr(look, "compass_rose", None), image=img)
            if band:
                d.line([(pad, H + navigation), (W - pad, H + navigation)],
                       fill=LETTERING["rule"], width=1)

        if has_names and fantasy is not None:
            _legend(d, W, sheet_height if band else H, pad, f, all_legend_entries, band=band,
                    reserve=(locator_w + int(W * 0.02)) if locator_w else 0)
        # Where the map lies on the sheet and on the world, and what its key
        # names with where each is, for the Atlas screen's key and editor.
        plate_audit = PLATE_AUDITS[str(target_path)]
        if has_names:
            plate_audit["frame"] = _plate_frame(grid, W, H, sheet_height, plate_projection,
                                                r0, r1, c0, c1)
            if turned is not None:
                # Where the turned map's pixels were drawn, for the editor
                # to turn a point back into a place (TurnedSheet.to_drawn).
                plate_audit["frame"].update(
                    rotation=turned.degrees, drawn_width=turned.big_w,
                    drawn_height=turned.big_h, crop_left=turned.left, crop_top=turned.top)
        if stamp_audit["rows"] or stamp_audit["missing"]:
            plate_audit["stamps"] = stamp_audit
        if has_names and fantasy is not None:
            from .atlas_key import key_record
            from .fantasy import FANTASY_NAME

            plate_audit["key"] = [key_record(row, key_px, FANTASY_COLOR.get(row["fid"]),
                                             FANTASY_NAME.get(row["fid"], ""))
                                  for row in all_legend_entries]
            key_refs = {row["ref"] for row in all_legend_entries if row.get("ref")}
            if key_refs:
                plate_audit["name_refs"] = sorted(key_refs.union(plate_audit.get("name_refs", ())))
        if locator_w:
            _locator(img, land, grid, W, sheet_height, band, pad, locator_w,
                     r0, r1, c0, c1, ih=locator_h, lake=getattr(hydro, "lake", None),
                     elevation=elev)

        # ---- cartouche -------------------------------------------------
        world_name = (names or {}).get("world") if names else None
        if has_names and (title or world_name):
            cap = band if band else int(H * 0.10)
            author_face = getattr(plate_edits, "font", "") or ""
            display_face = author_face or "display"
            sub_face = author_face or "italic"
            ft = _font(max(16, int(min(W * 0.024, cap * 0.34))), display_face)
            fs = _font(max(10, int(min(W * 0.0105, cap * 0.15))), sub_face)
            head, title_ref = _plate_heading(title, names, mode, civ, r0, r1, c0, c1,
                                             grid.w)
            if title_ref:
                plate_audit["title_ref"] = title_ref
            # Keep long authored names inside their own footer column.
            title_width = W * (0.35 if all_legend_entries else 0.78)
            size = max(16, int(min(W * 0.024, cap * 0.34)))
            while size > 9 and d.textlength(head.upper(), font=ft) > title_width:
                size -= 1
                ft = _font(size, display_face)
            sub = {"world": "the known world",
                   "continent": "a continent of " + str(world_name),
                   "region": "a region of " + str(world_name)}.get(mode, "")
            if not world_name or head == world_name:
                sub = "the known world" if mode == "world" else ""
            if mode == "world" and flat_sheet:
                sub = (f"the whole sheet, {grid.width_km:,.0f} \u00d7 {grid.height_km:,.0f} km, "
                       "drawn flat")
            elif mode == "world":
                from .presentation import describe
                sub = describe(plate_projection)["label"]
            if sub and subject is not None:
                # The key to the outline (atlas_stages.stage_subject).
                sub += " \u00b7 its border drawn in red"
            if look.subtitle:
                sub = look.subtitle
            tx = pad * 3
            ty = ((sheet_height - band + int(band * 0.30))
                  if band else pad * 3)
            plate_cartouche = getattr(look, "cartouche", None)
            if plate_cartouche:
                from .furniture_designs import paint_cartouche
                cw = min(W * (0.36 if all_legend_entries else 0.44), max(220.0, title_width))
                ch = max(48.0, (band * 0.80) if band else (cap * 0.85))
                cx = tx + cw / 2.0
                cy = (sheet_height - band / 2.0) if band else (pad * 3 + ch / 2.0)
                paint_cartouche(img, cx, cy, cw, ch, plate_cartouche,
                                title=head.upper(), subtitle=sub)
            else:
                draw_fallback_text(d, (tx, ty), head.upper(), ft, INK, anchor="lm")
                if sub:
                    draw_fallback_text(d, (tx, ty + int(cap * 0.26)), sub, fs,
                                       LETTERING["subtitle"], anchor="lm")

        save_sheet(img, target_path)
        return img

    with timer.stage("finalize"):
        result = finalize(label_mode, out_path)
    PLATE_AUDITS[str(out_path)].update(timer.report())
    PLATE_AUDITS[str(out_path)]["render_plan"] = {
        **plan.as_dict(), "delivered_height_px": result.height}
    if companion_path is not None:
        with timer.stage("finalize"):
            companion = finalize("none", companion_path)
        PLATE_AUDITS[str(companion_path)].update(timer.report())
        PLATE_AUDITS[str(companion_path)]["render_plan"] = {
            **plan.as_dict(), "delivered_height_px": companion.height}
    return result


def _graticule_step(span_deg, want=6):
    """The degree interval that gives about ``want`` lines across a span."""
    for step in (0.5, 1.0, 2.0, 5.0, 10.0, 15.0, 20.0, 30.0):
        if span_deg / step <= want:
            return step
    return 30.0


def _projected_graticule(img, projection, box):
    """Lines on the projected plate, cut by the same lens as vector maps."""
    from .vector_map import Lens
    lens = Lens(projection, 0, box, 0.2)
    parallels = [np.column_stack([np.linspace(-180, 180, 361), np.full(361, lat)])
                 for lat in range(-60, 90, 30)]
    meridians = [np.array([[lon, -90], [lon, 90]]) for lon in range(-180, 180, 30)]
    draw = ImageDraw.Draw(img, "RGBA")
    for line in lens.lines(parallels + meridians):
        draw.line([tuple(point) for point in line], fill=(*INK[:3], 54),
                  width=max(1, round(box[2] / 1900)))


def _graticule(img, grid, W, H, r0, r1, c0, c1, inset=0.0, letters=None):
    """A faint coordinate net with degree labels along two edges.

    Parallels are labelled at the left edge and meridians along the bottom,
    inside the neatline with a paper halo, so the sheet carries its own
    coordinates without stealing margin from the cartouche.

    On a sheet across the date line the meridians count on past 180 degrees
    and are lettered as the longitudes they are: 170°E, 180°, 170°W.

    ``letters``: a list to hold the degrees (``_letter_degrees``) rather
    than set them now, so a sheet's names can be set first.
    """
    lat_top = 90.0 - r0 * 180.0 / grid.h
    lat_bot = 90.0 - r1 * 180.0 / grid.h
    lon_left = c0 * 360.0 / grid.w - 180.0
    lon_right = c1 * 360.0 / grid.w - 180.0
    lat_span = lat_top - lat_bot
    lon_span = lon_right - lon_left
    if lat_span <= 0 or lon_span <= 0:
        return
    step = _graticule_step(min(lat_span, lon_span * 0.7))
    d = ImageDraw.Draw(img, "RGBA")
    line = (INK[0], INK[1], INK[2], 54)
    width = max(1, int(round(W / 1900)))
    font = _font(max(9, int(W * 0.0085)), "italic")
    halo = PAPER
    # Past the frame the finalize pass draws over the edge, or the labels
    # would be painted and then covered.
    inset = int(max(4, W * 0.006) + inset)

    def letter(xy, text, anchor):
        degree = (xy, text, anchor, font, halo)
        if letters is None:
            _letter_degrees(d, [degree])
        else:
            letters.append(degree)

    def fmt(value, positive, negative):
        text = f"{abs(value):g}°"
        return text + (positive if value > 0 else negative if value < 0 else "")

    def fmt_lon(value):
        # Past the date line a meridian is the longitude it lands on west of
        # it; the line itself is neither east nor west.
        if value > 180.0 + 1e-9:
            value -= 360.0
        elif abs(value - 180.0) <= 1e-9:
            return "180°"
        return fmt(value, "E", "W")

    lat = np.ceil(lat_bot / step) * step
    while lat < lat_top - 1e-9:
        y = (lat_top - lat) / lat_span * H
        d.line([(0, y), (W, y)], fill=line, width=width)
        if 0.04 * H < y < 0.96 * H:
            letter((inset, y), fmt(lat, "N", "S"), "lm")
        lat += step
    lon = np.ceil(lon_left / step) * step
    while lon < lon_right - 1e-9:
        x = (lon - lon_left) / lon_span * W
        d.line([(x, 0), (x, H)], fill=line, width=width)
        if 0.05 * W < x < 0.95 * W:
            letter((x, H - inset), fmt_lon(lon), "mb")
        lon += step


def _letter_degrees(d, letters, taken=()):
    """Set the graticule's degrees (``_graticule``, ``_km_grid``), each
    but those a name already covers. A name is the map's; a degree is only
    where it is, and its line still crosses the sheet."""
    for xy, text, anchor, font, halo in letters:
        box = d.textbbox(xy, text, font=font, anchor=anchor, stroke_width=2)
        if any(not (box[2] < b[0] or box[0] > b[2] or box[3] < b[1] or box[1] > b[3])
               for b in taken):
            continue
        d.text(xy, text, font=font, fill=INK, anchor=anchor, stroke_width=2,
               stroke_fill=halo)


def _km_grid(img, grid, W, H, r0, r1, c0, c1, inset=0.0, letters=None):
    """A flat world's coordinate net: faint lines at round km from the
    sheet's middle, the middle's own a little darker, lettered in km east
    or west and north or south of it along two edges (``_graticule`` on a
    sheet, which has no latitude)."""
    from .map_furniture import _nice
    cell = float(grid.cell_km)
    x_left = c0 * cell - grid.width_km / 2.0
    x_right = c1 * cell - grid.width_km / 2.0
    y_top = grid.height_km / 2.0 - r0 * cell
    y_bottom = grid.height_km / 2.0 - r1 * cell
    span_x, span_y = x_right - x_left, y_top - y_bottom
    if span_x <= 0 or span_y <= 0:
        return
    step = _nice(min(span_x, span_y * 1.4) / 5.0)
    d = ImageDraw.Draw(img, "RGBA")
    width = max(1, int(round(W / 1900)))
    font = _font(max(9, int(W * 0.0085)), "italic")
    inset = int(max(4, W * 0.006) + inset)

    def letter(xy, text, anchor):
        degree = (xy, text, anchor, font, PAPER)
        if letters is None:
            _letter_degrees(d, [degree])
        else:
            letters.append(degree)

    def words(value, positive, negative):
        if abs(value) < 1e-6:
            return "0 km"
        return f"{abs(value):,.0f} km " + (positive if value > 0 else negative)

    y_km = np.ceil(y_bottom / step) * step
    while y_km < y_top - 1e-9:
        y = (y_top - y_km) / span_y * H
        middle = abs(y_km) < 1e-6
        d.line([(0, y), (W, y)], fill=(INK[0], INK[1], INK[2], 96 if middle else 54),
               width=width * (2 if middle else 1))
        if 0.04 * H < y < 0.96 * H:
            letter((inset, y), words(y_km, "N", "S"), "lm")
        y_km += step
    x_km = np.ceil(x_left / step) * step
    while x_km < x_right - 1e-9:
        x = (x_km - x_left) / span_x * W
        middle = abs(x_km) < 1e-6
        d.line([(x, 0), (x, H)], fill=(INK[0], INK[1], INK[2], 96 if middle else 54),
               width=width * (2 if middle else 1))
        if 0.05 * W < x < 0.95 * W:
            letter((x, H - inset), words(x_km, "E", "W"), "mb")
        x_km += step


def _navigation(draw, width, height, band, grid, window, turned, rose=None, image=None):
    """A compass and horizontal distance scale at the centre of a closer plate.
    ``rose`` is the author's own design for the compass (world/
    furniture_designs.py), drawn from the shapes a Render Studio sheet uses."""
    r0, r1, c0, c1 = window.r0, window.r1, window.c0, window.c1
    source_w, source_h = (turned.big_w, turned.big_h) if turned else (width, height)
    north = -np.deg2rad(turned.degrees) if turned else 0.
    dx = (c1 - c0) / source_w
    dy = (r1 - r0) / source_h
    if getattr(grid, "plane", False):
        east_km, north_km = dx * grid.cell_km, dy * grid.cell_km
    else:
        lat = 90. - (r0 + r1) * 90. / grid.h
        east_km = dx * 2 * np.pi * grid.radius_km / grid.w * np.cos(np.deg2rad(lat))
        north_km = dy * np.pi * grid.radius_km / grid.h
    km_per_px = np.hypot(east_km * np.cos(north), north_km * np.sin(north))
    font = _font(max(10, int(band * .26)))
    cx, cy, radius = width * .37, height + band * .52, band * .22
    if rose and image is not None:
        from .furniture_designs import paint_rose
        paint_rose(image, cx, cy, radius * 1.15, rose, north, letter=max(9.0, band * .2))
    else:
        _compass(draw, cx, cy, radius, north)
        draw.text((cx + np.sin(north) * radius * 1.53, cy - np.cos(north) * radius * 1.53),
                  "N", fill=INK, font=font, anchor="mm")
    _scalebar(draw, width * .42, height + band * .66, 1. / km_per_px, width * .24, font)


def _sheet_scale(img, W, H, km_per_px, inset=0.0):
    """A flat world's scale bar in km and its north, the sheet's top, on a
    paper card in the map's top right corner. A sheet has no projection, so
    one bar is true everywhere on it."""
    d = ImageDraw.Draw(img, "RGBA")
    font = _font(max(10, int(W * 0.0105)))
    inset = int(max(4, W * 0.006) + inset)
    bar_w = W * 0.18
    pad = max(4, int(W * 0.008))
    card_w = int(bar_w + W * 0.05 + pad * 3)
    card_h = int(W * 0.05)
    x1 = W - inset
    x0 = x1 - card_w
    y0 = inset
    d.rectangle([x0, y0, x1, y0 + card_h], fill=(*PAPER, 226),
                outline=_shade(INK, 1.4), width=max(1, int(W / 1500)))
    _scalebar(d, x0 + pad * 2, y0 + card_h * 0.62, 1.0 / max(km_per_px, 1e-9), bar_w, font=font)
    # North: an arrow to the sheet's top, lettered N.
    cx = x1 - pad - W * 0.018
    top, bottom = y0 + card_h * 0.36, y0 + card_h * 0.86
    half = W * 0.008
    d.polygon([(cx, top), (cx - half, bottom), (cx, bottom - (bottom - top) * 0.28),
               (cx + half, bottom)], fill=_shade(INK, 1.1))
    d.text((cx, top - 2), "N", font=font, fill=INK, anchor="mb")


def _locator(img, land, grid, W, sheet_height, band, pad, iw, r0, r1, c0, c1, ih=None,
             lake=None, elevation=None):
    """A whole-world silhouette in the margin with this sheet's frame on it,
    ``ih`` high (half its width, a globe's frame, when not given).

    ``lake`` is water too: a world of one landmass (a desert planet) had a
    blank inset, land from edge to edge, and nothing to find the frame by.
    Where the inset is still nearly all land, ``elevation`` shades its
    highlands a tone darker, so the ranges the plates draw place the frame."""
    ih = max(8, iw // 2) if ih is None else max(8, int(ih))
    x1 = W - pad * 3
    x0 = x1 - iw
    y0 = sheet_height - band + max(0, (band - ih) // 2)
    dry = np.asarray(land, bool)
    if lake is not None:
        dry = dry & ~np.asarray(lake, bool)
    silhouette = Image.fromarray(dry.astype(np.uint8) * 255)
    silhouette = silhouette.resize((iw, ih), Image.BILINEAR)
    mask = np.asarray(silhouette) > 96
    tile = np.empty((ih, iw, 3), dtype=np.uint8)
    tile[...] = LETTERING["locator_sea"]
    tile[mask] = LETTERING["locator_land"]
    if elevation is not None and mask.mean() > 0.9:
        heights = np.asarray(elevation, np.float32)[np.asarray(land, bool)]
        low, high = np.percentile(heights, (75, 95)) if heights.size else (0.0, 0.0)
        if high > low:
            lifted = np.asarray(Image.fromarray(
                np.where(land, elevation, low).astype(np.float32), mode="F")
                .resize((iw, ih), Image.BILINEAR))
            upland = (np.clip((lifted - low) / (high - low), 0, 1) * 0.5)[..., None]
            plain = np.array(LETTERING["locator_land"], np.float32)
            tone = np.array(_shade(LETTERING["locator_land"], 0.8), np.float32)
            shaded = plain * (1 - upland) + tone * upland
            tile[mask] = np.clip(np.rint(shaded[mask]), 0, 255).astype(np.uint8)
    img.paste(Image.fromarray(tile), (x0, y0))
    d = ImageDraw.Draw(img, "RGBA")
    d.rectangle([x0, y0, x0 + iw - 1, y0 + ih - 1],
                outline=_shade(INK, 1.4), width=max(1, pad // 6))
    fx0 = x0 + c0 / grid.w * iw
    fx1 = x0 + c1 / grid.w * iw
    fy0 = y0 + r0 / grid.h * ih
    fy1 = y0 + r1 / grid.h * ih
    frame = (168, 44, 36, 230)
    weight = max(1, int(W / 900))
    if c1 <= grid.w:
        d.rectangle([fx0, fy0, max(fx0 + 2, fx1), max(fy0 + 2, fy1)],
                    outline=frame, width=weight)
        return
    # A sheet across the date line is framed where it lies: open at the
    # inset's east edge and carried on from its west edge, the way the sheet
    # itself runs on.
    fy1 = max(fy0 + 2, fy1)
    east = x0 + iw - 1
    west = x0 + (c1 - grid.w) / grid.w * iw
    for xa, xb, open_side in ((fx0, east, "east"), (x0, west, "west")):
        d.line([(xa, fy0), (xb, fy0)], fill=frame, width=weight)
        d.line([(xa, fy1), (xb, fy1)], fill=frame, width=weight)
        edge = xa if open_side == "east" else xb
        d.line([(edge, fy0), (edge, fy1)], fill=frame, width=weight)


def _plate_frame(grid, W, H, sheet_height, projection, r0, r1, c0, c1):
    """The map's place on its sheet and on the world.

    ``width`` x ``height`` is the map, from the sheet's top left corner;
    ``sheet_height`` adds the margin band below it. The bounds are the
    window's edges in degrees (``east`` past 180 on a sheet across the date
    line), which is what turns a point on a plate-carree sheet into the
    latitude and longitude a moved name is kept at.
    """
    frame = {"width": int(W), "height": int(H), "sheet_height": int(sheet_height),
             "projection": str(projection),
             "north": round(90.0 - r0 * 180.0 / grid.h, 5),
             "south": round(90.0 - r1 * 180.0 / grid.h, 5),
             "west": round(-180.0 + c0 * 360.0 / grid.w, 5),
             "east": round(-180.0 + c1 * 360.0 / grid.w, 5)}
    if getattr(grid, "plane", False):
        # A flat world's: the same edges in km from the sheet's middle, and
        # the sheet, so the plate editor frames and reads it in km.
        from .flat_atlas import frame_km
        frame["km"] = frame_km(grid, (frame["south"], frame["north"], frame["west"],
                                      frame["east"]))
        frame["sheet_km"] = [round(float(grid.width_km), 1), round(float(grid.height_km), 1)]
    return frame


def _plate_heading(title, names, mode, civ, r0, r1, c0, c1, grid_w=0):
    """
    A regional plate is titled for the country it shows, not for the planet:
    "a region of X" under the heading "X" says nothing.
    """
    if title:
        return title, None
    world_name = (names or {}).get("world") if names else None
    fallback = (world_name, "world") if world_name else ("the world", None)
    if mode == "world" or civ is None or not names:
        return fallback
    from .atlas_stages import PlateWindow
    window = PlateWindow(r0, r1, c0, c1, int(grid_w))
    best = None
    for i, c in enumerate(civ.cradles, 1):
        if not window.contains(c["row"], c["col"]):
            continue
        dy = c["row"] - (r0 + r1) / 2
        dx = window.col(c["col"]) - (c0 + c1) / 2
        dd = dy * dy + dx * dx
        if best is None or dd < best[0]:
            best = (dd, f"C{i}")
    if best and (name := names.get("realms", {}).get(best[1])):
        return name, f"realms:{best[1]}"
    return fallback


def projected_sheet(projection, W, H, lat_south, lat_north):
    """Where ``project_band`` lays a whole-world sheet's fractions on a
    ``W`` by ``H`` plate of the band from ``lat_south`` to ``lat_north``:
    ``to_sheet(fx, fy)`` gives plate pixels, ``from_sheet(x, y)`` the
    fractions back. Shared with a curved sheet's closer looks
    (world/plate_zoom.py), which find their ground through it."""
    import math
    from .presentation import forward_fraction, plate_map_box, projection_base, sheet_aspect
    projected_h = max(1, int(round(W / sheet_aspect(projection))))
    from .atlas_projections import EXTENTS
    base = projection_base(projection)
    if base in EXTENTS or base in ("gott", "icosahedron", "dymaxion"):
        # The whole sheet fitted into the plate, as project_band draws it.
        aspect = W / projected_h
        fw = min(W, int(round(aspect * H)))
        fh = max(1, int(round(fw / aspect)))
        left, top = (W - fw) // 2, (H - fh) // 2

        def to_sheet(fx, fy):
            return left + fx * fw, top + fy * fh

        def from_sheet(x, y):
            return (x - left) / fw, (y - top) / fh
    else:
        _, north = forward_fraction(projection, 0.0, lat_north)
        _, south = forward_fraction(projection, 0.0, lat_south)
        top = max(0, min(projected_h - 2, int(math.floor(float(north) * projected_h))))
        bottom = max(top + 2, min(projected_h, int(math.ceil(float(south) * projected_h))))

        left, inset_y, right, base_y = plate_map_box(projection, W, H, lat_south, lat_north)
        map_w, map_h = right - left, base_y - inset_y

        def to_sheet(fx, fy):
            return left + fx * map_w, inset_y + (fy * projected_h - top) * map_h / (bottom - top)

        def from_sheet(x, y):
            return (x - left) / map_w, (top + (y - inset_y) * (bottom - top) / map_h) / projected_h

    return to_sheet, from_sheet


def projected_cell_positions(grid, projection, to_sheet):
    """Map world cell centres into the projected plate's pixel frame."""
    from .presentation import forward_fraction

    def xy(row, col):
        lon = -180.0 + (np.asarray(col) + 0.5) * 360.0 / grid.w
        lat = 90.0 - (np.asarray(row) + 0.5) * 180.0 / grid.h
        fx, fy = forward_fraction(projection, lon, lat)
        x, y = to_sheet(fx, fy)
        return float(x), float(y)

    return xy


def _projected_label_frame(grid, projection, W, H, r0, r1, c0, c1,
                           lat_south, lat_north):
    """Point positions and inverse subject lookup matching ``project_band``.

    A bounded lookup keeps label placement independent of publication pixel
    counts; one sample per original cell, with a 720-column floor, is enough
    to retain the geographic checks without allocating a full-size field for
    each named feature.
    """
    from .presentation import inverse_fraction
    to_sheet, from_sheet = projected_sheet(projection, W, H, lat_south, lat_north)
    xy = projected_cell_positions(grid, projection, to_sheet)

    mw = min(W, max(720, c1 - c0))
    mh = max(1, int(np.ceil(H * mw / W)))
    ppc = W / mw
    yy, xx = np.mgrid[:mh, :mw]
    fx, fy = from_sheet((xx + 0.5) * ppc, (yy + 0.5) * ppc)
    lon, lat, valid = inverse_fraction(projection, fx, fy)
    rows = np.floor((90.0 - lat) / 180.0 * grid.h).astype(int) - r0
    cols = np.floor((lon + 180.0) / 360.0 * grid.w).astype(int) - c0
    valid &= (rows >= 0) & (rows < r1 - r0) & (cols >= 0) & (cols < c1 - c0)
    rows = np.clip(rows, 0, r1 - r0 - 1)
    cols = np.clip(cols, 0, c1 - c0 - 1)
    return xy, (rows, cols, valid), ppc


def _draw_labels(img, grid, cfg, names, mode, W, H, ncol, nrow,
                 r0, r1, c0, c1, land, elev, hydro, civ, settle, fantasy,
                 biome_id, km_per_px, title=None, margin=0.0, plate="",
                 ridge_skeleton=None, projected_xy=None, cell_lookup=None,
                 label_ppc=None, label_edits=None, river_course=None,
                 own_regions=True, box_on_sheet=None, taken=None):
    """
    Set every name on the plate, strongest first.

    ``taken``: a list given the rectangles every name set covers.

    The order is the hierarchy (world/atlas_label_edits.py ``CATEGORIES``):
    capitals, realm names, regional names (every named region the plate can
    show, largest first: world/atlas_regions.py), the seas, continents,
    cities, towns, and the minor features --
    lakes, rivers and sea lanes -- last. Whatever is placed first owns its
    ground, so when the sheet runs out of room it is always the least
    important name that goes. A capital is never one of them: it is set
    whatever its class's share, and where no clear room is found it is set
    beside its symbol anyway.

    ``label_edits`` (a :class:`world.atlas_label_edits.PlateEdits`) carries
    the author's corrections: a category resized, hidden or moved along the
    order; a name moved, turned, resized, hidden or shown always. Names the
    author placed or marked "always" are set before all the others, so the
    placer works round them.

    ``river_course`` moves a river's run of saved cells onto the river as
    the plate draws it, when that is finer ground's own course
    (world/plate_zoom_finer.py ``FinerGround.snap_course``).

    ``own_regions`` False leaves the author's own regions unlettered (a
    plate whose author turned that layer off, world/atlas_plate_edits.py).

    Returns the placer's audit, with every name it set (``labels``: id,
    category, text and box), the ones the author hid and the ones it could
    not set, so the Atlas screen can offer them for editing.
    """
    from .atlas_label_edits import PlateEdits
    from .labels import (LabelBudgetLedger, LabelPlacer, clear_run, dilate,
                         interior_points, label_budget_contract, spine)

    edits = label_edits if label_edits is not None else PlateEdits()
    ppc = W / ncol                      # output pixels per grid cell
    # Columns are counted on past the date line on a sheet that crosses it,
    # so a name is set where its place lies on the sheet.
    window = _plate_window_on(grid, r0, r1, c0, c1)

    def xy(row, col):
        if projected_xy is not None:
            return projected_xy(row, col)
        return ((window.col(col) - c0 + 0.5) * ppc, (row - r0 + 0.5) * ppc)

    def site_xy(place):
        """A place where it stands in its cell (world/settlement_site.py),
        counted on past the date line with its cell."""
        row, col = site_cell(place)
        if projected_xy is not None:
            return projected_xy(row, col)
        return ((window.col(place["col"]) + col - place["col"] - c0 + 0.5) * ppc,
                (row - r0 + 0.5) * ppc)

    def edit_xy(edit):
        """Where the author put a name: a latitude and longitude, or a share
        of a projected sheet."""
        if edit.get("at"):
            lat, lon = edit["at"]
            return xy((90.0 - lat) / 180.0 * grid.h - 0.5,
                      (lon + 180.0) / 360.0 * grid.w - 0.5)
        if edit.get("xy"):
            return (edit["xy"][0] * W, edit["xy"][1] * H)
        return None

    def inside(row, col):
        return window.contains(row, col) and (box_on_sheet is None or np.isfinite(xy(row, col)).all())

    crop = window.crop

    LANDC = crop(land)
    # Water as the reader sees it: sea, lake and salt pan. Rivers are left out
    # on purpose — a city on a river is still on land, and counting them would
    # starve every river town of a label.
    WET = (~LANDC) | crop(hydro.lake) | crop(hydro.salt_pan)

    lp = LabelPlacer(img, margin=margin, water=WET,
                     ppc=label_ppc or ppc, cell_lookup=cell_lookup, box_on_sheet=box_on_sheet)
    budget = label_budget_contract(
        mode,
        _look_profile(getattr(cfg, "atlas_label_profile", "balanced")),
        width_px=W,
        height_px=H,
        margin_px=margin,
        km_per_px=km_per_px,
        village_density=getattr(cfg, "atlas_village_label_density", 0.55),
    )
    # A category's priority widens or narrows its share of the sheet, as it
    # moves it along the order (world/atlas_label_edits.py ``shares``).
    budget["limits"] = edits.shares(budget["limits"])
    ledger = LabelBudgetLedger(budget)

    # Four sizes and three treatments, applied consistently: water always
    # italic, political always tracked caps, physical always small caps. That
    # consistency is what lets a reader rank a name without reading it.
    base = max(11, int(W * 0.0115 * LETTERING["scale"]))

    def F(mul, style="body"):
        chosen = edits.font if edits.font else LETTERING["faces"].get(style, style)
        return _font(max(8, int(base * mul)), chosen)

    # Each ladder is (size, face, tracking, small-caps size) tried in order: a
    # name that will not fit at full measure is set tighter, then smaller,
    # before it is given up on. ``ladder`` scales one by the author's size.
    S_CONT = ((1.9, "display", 1, None), (1.9, "display", 0, None),
              (1.6, "display", 1, None), (1.35, "display", 0, None))
    S_REALM = ((1.32, "display", 2, None), (1.32, "display", 1, None),
               (1.08, "display", 1, None))
    S_SEA = ((1.6, "italic", 1, None), (1.4, "italic", 1, None),
             (1.2, "italic", 0, None))
    S_BAY = ((1.05, "italic", 0, None), (0.88, "italic", 0, None))
    S_RANGE = ((1.18, "display", 1, 0.90), (1.18, "display", 0, 0.90),
               (0.95, "display", 0, 0.74), (0.78, "display", 0, 0.60))
    S_RIVER = ((0.98, "italic", 0, None), (0.82, "italic", 0, None),
               (0.68, "italic", 0, None))
    S_POWER = ((1.05, "italic", 0, None), (0.86, "italic", 0, None))
    S_LANE = ((0.82, "italic", 0, None), (0.68, "italic", 0, None))
    S_WALL = ((0.86, "body", 1, None), (0.72, "body", 0, None))
    S_CITY = ((1.28, "body", 0, None),)
    S_TOWN = ((1.0, "body", 0, None),)
    S_VILLAGE = ((0.82, "body", 0, None),)

    def ladder(spec, k=1.0):
        return [(F(size * k, face), track, F(small * k, face) if small else None)
                for size, face, track, small in spec]

    INK_LAND = LETTERING["city"]
    INK_WATER = LETTERING["water"]
    HALO_WATER = LETTERING["water_halo"]

    # Which pass is running: the author's pinned names first, then the rest.
    phase = ["pinned"]
    named = {}        # placer key -> (id, category, text, anchor point)
    hidden, authored, forced_keys = [], set(), set()
    drawn_refs = set()

    def set_label(label_class, key, draw, *, ref, category, text, at=None,
                  spec=S_POWER, colours=(INK, None, 2), anchor="centre", related_refs=()):
        """Apply the author's edits and the editorial budget before asking the
        geometric placer.

        ``draw(k)`` asks the placer at size ``k``; ``at``, ``spec`` and
        ``colours`` set the name by hand when the author placed it, or when
        it must appear and the placer found no room. ``label_class`` is the
        budget class, or None for author canon the budget does not hold.
        """
        if edits.pinned(ref) != (phase[0] == "pinned"):
            return False
        if edits.hidden(category, ref):
            # Listed for the editor only when hidden one by one: a hidden
            # category is shown again by its own switch.
            if edits.label(ref).get("hidden"):
                hidden.append({"ref": ref, "category": category, "text": text,
                               "at": _rounded(at)})
            return False
        named[key] = (ref, category, text, at)
        k = edits.size(category, ref)
        edit = edits.label(ref)
        fill, halo, halo_w = colours
        where = edit_xy(edit)
        if edits.placed_by_author(ref) and (where or at) is not None:
            if label_class:
                ledger.admit(label_class)
            box = lp.fixed(where or at, text, ladder(spec, k), edit.get("angle", 0.0),
                           fill=fill, halo=halo, halo_w=halo_w,
                           anchor="centre" if where else anchor, key=key)
            authored.add(key)
            if label_class:
                ledger.record(label_class, bool(box))
            if box:
                drawn_refs.update((ref, *related_refs))
            return box
        must = category == "capital" or bool(edit.get("always"))
        if label_class:
            if must:
                ledger.admit(label_class)
            elif not ledger.offer(label_class):
                return False
        drops_before = len(lp.dropped)
        placed = draw(k)
        if not placed and must and at is not None:
            # Set anyway, beside its symbol or on its ground: the reasons it
            # was refused are no longer true of the plate.
            del lp.dropped[drops_before:]
            placed = lp.fixed(at, text, ladder(spec, k), 0.0, fill=fill, halo=halo,
                              halo_w=halo_w, anchor=anchor, key=key)
            forced_keys.add(key)
        if label_class:
            ledger.record(label_class, bool(placed))
        if not placed and len(lp.dropped) == drops_before:
            lp._drop(key, "no valid placement at this plate scale")
        if placed:
            drawn_refs.update((ref, *related_refs))
        return placed

    def sub_mask(cells):
        m = np.zeros((nrow, ncol), bool)
        cells = np.asarray(cells)
        cols = window.col(cells[:, 1])
        sel = ((cells[:, 0] >= r0) & (cells[:, 0] < r1)
               & (cols >= c0) & (cols < c1))
        if sel.any():
            m[cells[sel, 0] - r0, cols[sel] - c0] = True
        return m

    # Which measured rank each feature number names, when a rebuild kept
    # the numbers of features that moved down the ranking.
    from .analysis import numbered
    order = names.get("feature_order") or {}

    # --- the seas ------------------------------------------------------
    def letter_seas():
        # An ocean name may sit over an island in its own basin, but never
        # over the continent beyond it, so the subject mask is the basin.
        sea_colours = (LETTERING["sea"], LETTERING["sea_halo"], 2)
        if mode in ("world", "continent"):
            for index, site in enumerate(names.get("ocean_sites", []), 1):
                if not inside(site["row"], site["col"]):
                    continue
                key = "ocean " + site["name"]
                at = xy(site["row"], site["col"])
                set_label("water", key, lambda k, at=at, site=site, key=key: lp.area(
                    [at], site["name"], ladder(S_SEA, k),
                    fill=LETTERING["sea"], halo=LETTERING["sea_halo"], halo_w=2,
                    pad=12, want="water", wet_max=0.10, key=key),
                    ref=f"oceans:O{index}", category="ocean", text=site["name"],
                    at=at, spec=S_SEA, colours=sea_colours)

        for index, site in enumerate(names.get("water_sites", []) if names else [], 1):
            if not inside(site["row"], site["col"]):
                continue
            if mode == "world" and site.get("area_km2", 0.0) < 1.0e6:
                continue
            key = "water " + site["name"]
            at = xy(site["row"], site["col"])
            set_label("water", key, lambda k, at=at, site=site, key=key: lp.area(
                [at], site["name"], ladder(S_BAY, k),
                fill=LETTERING["sea"], halo=LETTERING["sea_halo"], halo_w=2, pad=6,
                want="water", wet_max=0.25, key=key),
                ref=f"waters:W{index}", category="ocean", text=site["name"],
                at=at, spec=S_BAY, colours=sea_colours)

    # --- continents ----------------------------------------------------
    def letter_continents():
        if mode not in ("world", "continent"):
            return
        from .analysis import CONTINENT_MIN_AREA_KM2, label_components
        _, comps = label_components(grid, land,
                                    min_area_km2=CONTINENT_MIN_AREA_KM2)
        for i, c in numbered(comps, order.get("continents"), 8):
            nm = names.get("continents", {}).get(f"L{i}")
            if not nm:
                continue
            # A continent plate names itself, not the neighbours that leaked
            # into the frame.
            if mode == "continent" and title and nm.lower() != str(title).lower():
                continue
            m = sub_mask(c["cells"])
            if m.sum() < 20:
                continue
            cands = [xy(y + r0, x + c0) for y, x, _ in interior_points(m, n=3)]
            if cands:
                key = "continent " + nm
                subject = dilate(m, 2)
                set_label("continent", key,
                          lambda k, cands=cands, nm=nm, key=key,
                          subject=subject: lp.area(
                              cands, nm, ladder(S_CONT, k), fill=LETTERING["continent"],
                              halo=LETTERING["continent_halo"], halo_w=2, pad=12,
                              on=subject, on_min=0.80, key=key),
                          ref=f"continents:L{i}", category="continent", text=nm,
                          at=cands[0], spec=S_CONT,
                          colours=(LETTERING["continent"], LETTERING["continent_halo"], 2))

    # --- realms --------------------------------------------------------
    def letter_realms():
        realm_limit = budget["limits"]["realm"]
        if (settle is None or getattr(settle, "realm", None) is None
                or not (realm_limit or phase[0] == "pinned")):
            return
        realm = crop(settle.realm)
        realm_names = names.get("realms", {})
        order_realms = list(range(len(civ.cradles if civ else [])))
        if mode == "region" and title:
            # A region plate names its own realm first. Offered in founding
            # order, an older neighbour in the frame took a region sheet's
            # one realm name, and the Isles of Manajinn's own sheet had no
            # "Isles of Manajinn" on it.
            own = str(title).lower()
            order_realms.sort(key=lambda i: str(realm_names.get(f"C{i+1}") or "").lower() != own)
        for i in order_realms:
            nm = realm_names.get(f"C{i+1}")
            if not nm:
                continue
            m = (realm == i) & LANDC
            if m.sum() < 80:
                continue
            cands = [xy(y + r0, x + c0) for y, x, _ in interior_points(m, n=3)]
            if cands:
                key = "realm " + nm
                subject = dilate(m, 1)
                set_label("realm", key,
                          lambda k, cands=cands, nm=nm, key=key,
                          subject=subject: lp.area(
                              cands, nm, ladder(S_REALM, k), fill=LETTERING["realm"],
                              halo=LETTERING["realm_halo"], halo_w=2, pad=9,
                              on=subject, on_min=0.80, key=key),
                          ref=f"realms:C{i+1}", category="realm", text=nm,
                          at=cands[0], spec=S_REALM,
                          colours=(LETTERING["realm"], LETTERING["realm_halo"], 2))

    # --- regional names ----------------------------------------------
    # Everything named that is a region (world/atlas_regions.py): the
    # natural regions, the author's own regions, ranges, deserts and sand
    # seas, forests and wetlands, places of power, walls and built islands.
    # Each kind offers its names to one list, and they are set largest
    # first, so a sheet short of room loses the smallest region's name.
    # A region is offered only when its ground on the plate is large enough
    # to read, by the rule the key uses for a patch (world/atlas_key.py).
    from .atlas_key import min_patch_cells
    from . import atlas_regions
    legible_cells = min_patch_cells(ncol)
    AREA = crop(np.asarray(grid.cell_area_km2, dtype=float))
    offers, gathered = [], []

    def offer(area, *args, **kwargs):
        offers.append((area, (args, kwargs)))

    def ground_km2(m):
        return float(AREA[m].sum())

    # The author's own regions, in italic capitals over their ground, land
    # or sea.
    S_OWN = ((1.12, "italic", 2, None), (0.96, "italic", 1, None))
    # Natural regions, by kind: open land in spaced small capitals, woods
    # and wetlands in italic, deserts and sand seas in spaced small capitals
    # the colour of sand.
    S_LAND = ((1.0, "display", 3, 0.80), (1.0, "display", 2, 0.80),
              (0.86, "display", 1, 0.68), (0.74, "display", 0, 0.60))
    S_WOOD = ((1.0, "italic", 1, None), (0.86, "italic", 1, None), (0.74, "italic", 0, None))
    S_SAND = ((1.04, "display", 3, 0.82), (1.04, "display", 2, 0.82),
              (0.88, "display", 1, 0.70), (0.76, "display", 0, 0.62))
    REGION_STYLES = {
        "land": (S_LAND, LETTERING["land"]), "forest": (S_WOOD, LETTERING["forest"]),
        "wetland": (S_WOOD, LETTERING["wetland"]), "sand": (S_SAND, LETTERING["sand"]),
    }
    HALO_LAND = LETTERING["halo"]

    def offer_area(m, nm, key, ref, spec, fill, *, wet_max=0.30, on_min=0.75):
        """A region named over its own ground, at its deepest points."""
        cands = [xy(y + r0, x + c0) for y, x, _ in interior_points(m, n=3)]
        if not cands:
            return
        subject = dilate(m, 1)
        offer(ground_km2(m), "region", key,
              lambda k, cands=cands, nm=nm, key=key, subject=subject, spec=spec, fill=fill: lp.area(
                  cands, nm, ladder(spec, k), fill=fill, halo=HALO_LAND, halo_w=2, pad=9,
                  wet_max=wet_max, on=subject, on_min=on_min, key=key),
              ref=ref, category="region", text=nm, at=cands[0], spec=spec,
              colours=(fill, HALO_LAND, 2))

    def letter_own_regions():
        own_dir = getattr(cfg, "out_dir", None)
        if not own_regions or not own_dir or not os.path.isfile(os.path.join(own_dir, "own_regions.json")):
            return
        from .own_regions import load as load_own_regions, region_mask
        try:
            own_rows = load_own_regions(own_dir)["regions"]
        except (OSError, ValueError):
            return
        for own in own_rows:
            m = crop(region_mask(own, grid.w, grid.h))
            if m.sum() < legible_cells:
                continue
            offer_area(m, own["name"].upper(), "own region " + own["name"],
                       f"own_regions:{own.get('id', own['name'])}", S_OWN, LETTERING["own"],
                       wet_max=1.0)

    def letter_natural_regions():
        rows, region_map = atlas_regions.natural_regions(getattr(cfg, "out_dir", None),
                                                         (grid.h, grid.w))
        if region_map is None:
            return
        regions_here = crop(region_map)
        for row in rows:
            m = (regions_here == row["number"]) & LANDC
            if m.sum() < legible_cells:
                continue
            spec, fill = REGION_STYLES[row["style"]]
            offer_area(m, row["name"], "natural region " + row["id"], f"lands:{row['id']}",
                       spec, fill)

    def letter_deserts():
        desert_names = names.get("deserts") or {}
        if not desert_names:
            return
        for i, c in atlas_regions.desert_components(grid, land, biome_id, order):
            nm = desert_names.get(f"D{i}")
            if not nm:
                continue
            m = sub_mask(c["cells"])
            if m.sum() < legible_cells:
                continue
            spec, fill = REGION_STYLES["sand"]
            offer_area(m, nm, "desert " + nm, f"deserts:D{i}", spec, fill)

    def letter_ranges():
        # Small caps along the crest.
        rng_names = names.get("ranges", {})
        if not rng_names:
            return
        from .analysis import label_components
        _, rcomps = label_components(grid, land & (elev > 1800.0),
                                     min_area_km2=25000.0)
        skeleton_crop = (crop(np.asarray(ridge_skeleton, dtype=bool))
                         if ridge_skeleton is not None else None)
        # Every visible named range is audited. The profile budget, rather than
        # an unrelated hard-coded cap, decides how many reach the placer.
        for i, c in numbered(rcomps, order.get("ranges"), 40):
            nm = rng_names.get(f"M{i}")
            if not nm:
                continue
            m = sub_mask(c["cells"])
            if m.sum() < legible_cells:
                continue
            # The name may overhang the crest onto the range's own foothills,
            # but it must not wander out to sea or across a neighbour. The
            # allowance is measured in type heights, not cells, so it holds at
            # every plate scale.
            near = dilate(m, max(2, int(round(base * 1.1 / ppc)))) & LANDC
            cells = np.argwhere(m)
            # A solved centerline sets the name along the crest itself; a
            # world without one keeps the component spine.
            crest_cells = (np.argwhere(m & skeleton_crop)
                           if skeleton_crop is not None else cells[:0])
            spine_cells = crest_cells if len(crest_cells) >= 4 else cells
            line = [xy(y + r0, x + c0) for y, x in spine(spine_cells)]
            key = "range " + nm

            def draw_range(k, line=line, nm=nm, near=near, m=m, cells=cells,
                           key=key):
                box = False
                fonts = ladder(S_RANGE, k)
                if len(line) >= 4:
                    box = lp.curve(
                        line, nm, fonts, fill=LETTERING["range"],
                        halo=HALO_LAND, halo_w=2, pad=6, want="land",
                        wet_max=0.22, on=near, on_min=0.40, key=key)
                if not box:
                    pts = interior_points(m, n=1)
                    if pts:
                        yy = cells[:, 0] - cells[:, 0].mean()
                        xx = cells[:, 1] - cells[:, 1].mean()
                        ang = float(np.degrees(np.arctan2(
                            -(yy * xx).sum(),
                            (xx * xx).sum() - (yy * yy).sum()) / 2.0))
                        box = lp.straight(
                            xy(pts[0][0] + r0, pts[0][1] + c0), nm,
                            fonts, max(-45, min(45, ang)),
                            fill=LETTERING["range"], halo=HALO_LAND, halo_w=2,
                            want="land", wet_max=0.25, key=key)
                return box

            # Set by hand, a range's name stands on the middle of its crest.
            offer(ground_km2(m), "range", key, draw_range, ref=f"ranges:M{i}",
                  category="region", text=nm,
                  at=line[len(line) // 2] if line else None, spec=S_RANGE,
                  colours=(LETTERING["range"], HALO_LAND, 2))

    def letter_walls():
        # The author's walls, named along their length. Author canon
        # (world/walls.py), so not held to a class's share of the sheet; the
        # placer still drops a name it cannot set clear of others. A wall has
        # no ground, so it is offered after every region that has.
        wall_names = list(getattr(settle, "wall_names", None) or []) if settle is not None else []
        for cells, name in zip(getattr(settle, "walls", None) or [], wall_names):
            if not name:
                continue
            runs, cur = [], []
            for y, x in np.asarray(cells, dtype=int).reshape(-1, 2):
                if inside(y, x):
                    cur.append(xy(y, x))
                elif cur:
                    runs.append(cur)
                    cur = []
            if cur:
                runs.append(cur)
            run = max(runs, key=len) if runs else []
            if len(run) >= 3:
                key = "wall " + str(name)
                offer(0.0, None, key, lambda k, run=run, name=name, key=key: lp.curve(
                    run, str(name), ladder(S_WALL, k), fill=LETTERING["wall"],
                    halo=HALO_LAND, pad=4, key=key),
                    ref=f"walls:{name}", category="region", text=str(name),
                    at=run[len(run) // 2], spec=S_WALL,
                    colours=(LETTERING["wall"], HALO_LAND, 3))

    def letter_powers():
        # The most evocative names the world owns, ranked with the regions
        # by the ground they hold.
        if fantasy is None:
            return
        for i, r in enumerate(getattr(fantasy, "regions", []), 1):
            nm = names.get("powers", {}).get(f"P{i}")
            if not nm:
                continue
            if mode == "world" and r.get("area_km2", 0.0) < WORLD_POWER_MIN_AREA_KM2:
                continue
            ry = int(np.clip((90 - r["lat"]) / 180 * grid.h, 0, grid.h - 1))
            rx = int(np.clip((r["lon"] + 180) / 360 * grid.w, 0, grid.w - 1))
            if inside(ry, rx):
                key = "power " + nm
                at = xy(ry, rx)
                offer(float(r.get("area_km2") or 0.0), "power", key,
                      lambda k, at=at, nm=nm, key=key: lp.area(
                          [at], nm, ladder(S_POWER, k),
                          fill=LETTERING["power"], halo=LETTERING["power_halo"],
                          halo_w=2, pad=6, key=key),
                      ref=f"powers:P{i}", category="region", text=nm, at=at,
                      spec=S_POWER, colours=(LETTERING["power"], LETTERING["power_halo"], 2))

    def letter_built():
        # The author's manmade islands (world/built_islands.py), named as
        # places are; they share the places of power's budget.
        for site in names.get("built_sites") or []:
            nm = (names.get("built") or {}).get(site.get("id")) or site.get("name")
            if not nm or not inside(site["row"], site["col"]):
                continue
            key = "built " + nm
            at = xy(site["row"], site["col"])
            offer(float(site.get("area_km2") or 0.0), "power", key,
                  lambda k, at=at, nm=nm, key=key: lp.area(
                      [at], nm, ladder(S_POWER, k),
                      fill=INK, halo=LETTERING["built_halo"], halo_w=2, pad=6, key=key),
                  ref=f"built:{site.get('id') or nm}", category="region", text=nm,
                  at=at, spec=S_POWER, colours=(INK, LETTERING["built_halo"], 2))

    def letter_regions():
        # Offered once, set in each phase: the author's pinned names first,
        # then the rest (``set_label`` skips the other phase's names).
        if not gathered:
            gathered.append(True)
            letter_own_regions()
            letter_natural_regions()
            letter_deserts()
            letter_ranges()
            letter_walls()
            letter_powers()
            letter_built()
        for args, kwargs in atlas_regions.ranked(offers):
            set_label(*args, **kwargs)

    # --- settlements ---------------------------------------------------
    city_names = names.get("cities", {})
    rad = max(6.0, W * (0.0075 if mode == "world" else 0.010))

    # A portolan writes its coastal places at right angles to the shore,
    # reading inland from the water, the ports in red: the land behind the
    # coast is left nearly blank, the coast itself a fringe of names.
    shore = None
    if PLATE_STYLE["coast_names"] and projected_xy is None:
        land_share = _soft(LANDC.astype(np.float32), 1.6)
        shore = (land_share, *np.gradient(land_share))

    def coast_name(c, sx, sy, name, spec, radius, key, fill):
        """The draw call that writes a coastal place across its shore, or
        None for a place inland."""
        rr = int(c["row"]) - r0
        cc = int(window.col(c["col"])) - c0
        if shore is None or not (0 <= rr < LANDC.shape[0] and 0 <= cc < LANDC.shape[1]):
            return None
        share, gy_, gx_ = shore
        if share[rr, cc] > 0.93:
            return None
        norm = float(np.hypot(gx_[rr, cc], gy_[rr, cc]))
        if norm < 1e-4:
            return None
        nx, ny = float(gx_[rr, cc]) / norm, float(gy_[rr, cc]) / norm
        angle = float(np.degrees(np.arctan2(-ny, nx)))
        if angle > 90.0:
            angle -= 180.0
        elif angle < -90.0:
            angle += 180.0
        port_fill = LETTERING["capital"] if c.get("port") else fill

        def draw(k):
            fonts = ladder(spec, k)
            reach = lp.d.textlength(str(name), font=fonts[0][0]) * 0.5 + radius * 1.1
            return lp.straight((sx + nx * reach, sy + ny * reach), str(name), fonts, angle,
                               fill=port_fill, halo=LETTERING["town_halo"], halo_w=2,
                               want="land", wet_max=0.5, key=key)
        return draw

    def letter_settlements(rows, prefix, label_class, category, spec, fill,
                           radius, leader):
        for i, c in rows:
            if not inside(c["row"], c["col"]):
                continue
            name = city_names.get(f"{prefix}{i}", "")
            if not name:
                continue
            key = {"capital": "capital ", "city": "city "}.get(label_class, "village ") + str(name)
            sx, sy = site_xy(c)
            if box_on_sheet is not None and not np.isfinite([sx, sy]).all():
                continue
            across = coast_name(c, sx, sy, name, spec, radius, key, fill)
            if across is not None:
                set_label(label_class, key, across,
                          ref=f"cities:{prefix}{i}", category=category, text=str(name),
                          at=(sx + radius, sy - 0.35 * radius), spec=spec,
                          colours=(fill, LETTERING["town_halo"], 2), anchor="left")
                continue
            set_label(label_class, key,
                      lambda k, sx=sx, sy=sy, name=name, key=key: lp.point(
                          (sx, sy), name, ladder(spec, k)[0][0],
                          fill=fill, halo=LETTERING["town_halo"],
                          radius=radius, halo_w=2, leader=leader, key=key),
                      ref=f"cities:{prefix}{i}", category=category, text=str(name),
                      at=(sx + radius, sy - 0.35 * radius), spec=spec,
                      colours=(fill, LETTERING["town_halo"], 2), anchor="left")

    from .nations import settlement_roles
    roles = settlement_roles(names)
    city_groups = (("C", "Capital", getattr(civ, "cradles", []) or []),
                   ("s", "City", getattr(civ, "secondary", []) or []),
                   ("t", "Town", getattr(civ, "towns", []) or []))

    def letter_tier(tier, *style):
        for prefix, default_tier, places in city_groups:
            rows = [(i, place) for i, place in enumerate(places, 1)
                    if roles.get(f"{prefix}{i}", default_tier) == tier]
            if tier == "Town":
                rows.sort(key=lambda item: -float(item[1].get("suitability", 0.0)))
            letter_settlements(rows, prefix, *style)

    def letter_capitals():
        letter_tier("Capital", "capital", "capital", S_CITY, LETTERING["capital"],
                    rad, LETTERING["capital_leader"])

    def letter_cities():
        letter_tier("City", "city", "city", S_TOWN, INK_LAND, rad * 0.75, LETTERING["city_leader"])

    def letter_towns():
        letter_tier("Town", "village", "town", S_VILLAGE, LETTERING["village"],
                    rad * 0.6, LETTERING["village_leader"])

    # --- lakes and rivers ----------------------------------------------
    riv_names = names.get("rivers", {})
    from .river_courses import course_stretches, numbered_courses
    # Nor across built ground, where the river runs under the streets.
    culvert = getattr(hydro, "channel_exclusion_mask", None)

    def longest_run(path):
        # Longest run of channel that stays inside the frame: a river that
        # leaves and re-enters must not have its name set across the gap.
        runs, cur = [], []
        for f in path:
            y, x = divmod(int(f), grid.w)
            if inside(y, x) and not (culvert is not None and culvert[y, x]):
                cur.append((y, x))
            elif cur:
                runs.append(cur)
                cur = []
        if cur:
            runs.append(cur)
        if not runs:
            return []
        run = max(runs, key=len)
        if river_course is not None:
            # On finer ground the name follows the river drawn there.
            run = river_course(run)
        return [xy(y, x) for y, x in run]

    def legible(run):
        # A channel that crosses less than a fourteenth of the sheet cannot
        # carry legible type. Attempting it produces a drop report per river
        # and no map, so it is skipped rather than tried.
        return not (len(run) < 10 or (len(run) * ppc) < W * 0.07)

    # A river that runs through lakes is one river under one name, lettered
    # on its lowest stretch in the frame (or the stretch above its lake where
    # that one cannot hold the name) and again on each other stretch, above
    # and below its lakes, that can hold it clear of where it is already set.
    # Those are set after every other name on the sheet, from what is left of
    # the rivers' share of it, so a repeat never costs another name its place.
    again = []

    def letter_waterways():
        # Lakes. A named lake is the difference between a landmark and a blue
        # smudge; on the world sheet only the ones large enough to read, the
        # same rule the enclosed seas follow.
        for index, site in enumerate(names.get("lake_sites", []) if names else [], 1):
            if not inside(site["row"], site["col"]):
                continue
            if mode == "world" and site.get("area_km2", 0.0) < 1.2e5:
                continue
            # A lake name is nearly always wider than its lake, so demanding
            # that the type sit *inside* the water drops almost all of them --
            # fifteen of sixteen on one continent sheet. Atlases do not do
            # that either: "Lake Geneva" runs out over the shore. The name only
            # has to touch its own water, which is what makes it that lake's
            # name and not the next one's.
            key = "lake " + site["name"]
            at = xy(site["row"], site["col"])
            set_label("water", key, lambda k, at=at, site=site, key=key: lp.area(
                [at], site["name"], ladder(S_BAY, k),
                fill=INK_WATER, halo=HALO_WATER, halo_w=2, pad=5,
                want="water", wet_max=0.82, key=key),
                ref=f"lakes:K{index}", category="river", text=site["name"],
                at=at, spec=S_BAY, colours=(INK_WATER, HALO_WATER, 2))

        for i, riv in numbered_courses(hydro, order.get("rivers")):
            nm = riv_names.get(f"R{i}") if i <= 60 else None
            if not nm:
                continue
            runs = [run for run in (longest_run(path) for path in course_stretches(hydro, riv))
                    if legible(run)]
            if not runs:
                continue
            # Name the lower river, where it is widest and the eye follows it
            # down to the sea, rather than the headwaters.
            run = runs[0][len(runs[0]) // 4:]
            # A frontier river carries a name on each bank. Both are set only
            # where there is room to read them.
            far = (names.get("rivers_far", {}) or {}).get(f"R{i}")
            label = f"{nm} / {far}" if (far and mode == "region") else nm
            key = "river " + nm
            ref = f"rivers:R{i}"
            set_at = []

            def draw_river(k, run=run, label=label, key=key, set_at=set_at):
                box = lp.curve(run, label, ladder(S_RIVER, k), fill=INK_WATER,
                               halo=HALO_WATER, pad=4, key=key)
                if box:
                    set_at.append(box)
                return box

            if set_label("river", key, draw_river, ref=ref, category="river",
                         text=label, at=run[len(run) // 2], spec=S_RIVER,
                         related_refs=(f"rivers_far:R{i}",) if mode == "region" else (),
                         colours=(INK_WATER, HALO_WATER, 3)) and len(runs) > 1 and set_at:
                again.append((label, key, runs[1:], set_at, edits.size("river", ref)))

    # --- the trade routes worth naming ---------------------------------
    def letter_lanes():
        # A dotted line across the sea is a graphic; the same line called the
        # something-something passage is a thing a character can be sailing on.
        if settle is None or mode not in ("world", "continent"):
            return
        by_cell = {}
        for prefix, tier in (("C", "cradles"), ("s", "secondary")):
            for i, c in enumerate(getattr(civ, tier, []) or [], 1):
                ident = f"{prefix}{i}"
                by_cell[(c["row"], c["col"])] = city_names.get(ident), f"cities:{ident}"
        lanes = list(zip(getattr(settle, "sea_lanes", []) or [],
                         getattr(settle, "sea_lane_ends", []) or []))
        given = list(getattr(settle, "sea_lane_names", []) or [])
        lanes = [(lane, ends, given[index] if index < len(given) else None)
                 for index, (lane, ends) in enumerate(lanes)]
        lanes.sort(key=lambda t: -t[1][2])          # the longest hauls first
        for lane, (pa, pb, _dist), own in lanes:
            # A lane the author drew or imported may end at a town or in open
            # water (no harbour record), and goes by its own name if it has one.
            na, ra = (by_cell.get((pa["row"], pa["col"]), (None, None))
                      if isinstance(pa, dict) else (None, None))
            nb, rb = (by_cell.get((pb["row"], pb["col"]), (None, None))
                      if isinstance(pb, dict) else (None, None))
            if not own and (not na or not nb):
                continue
            run = [xy(y, x) for y, x in lane if inside(y, x)]
            if len(run) < 12:
                continue
            ident = own or f"{na}-{nb}"
            key = f"lane {ident}"
            label = own or f"the {na}–{nb} passage"
            set_label("lane", key,
                      lambda k, run=run, label=label, key=key: lp.curve(
                          run, label, ladder(S_LANE, k), fill=LETTERING["lane"],
                          halo=LETTERING["lane_halo"], pad=5, key=key),
                      ref=f"lanes:{ident}", category="lane", text=label,
                      related_refs=() if own else (ra, rb),
                      at=run[len(run) // 2], spec=S_LANE,
                      colours=(LETTERING["lane"], LETTERING["lane_halo"], 3))

    passes = {"capital": letter_capitals, "realm": letter_realms,
              "region": letter_regions, "ocean": letter_seas,
              "continent": letter_continents, "city": letter_cities,
              "town": letter_towns, "river": letter_waterways,
              "lane": letter_lanes}
    sequence = edits.order()
    pinned = edits.pinned_categories()
    for category in sequence:
        if category in pinned:
            passes[category]()
    phase[0] = "normal"
    for category in sequence:
        passes[category]()

    # --- a river through lakes, again on its other stretches ------------
    # Last of all, so a second setting of a name never takes the place of
    # any name set the first time.
    for label, key, runs, set_at, k in again:
        for run in runs:
            # Clear of the name's other settings by twice the length of the
            # longest of them, and never closer than a twelfth of the sheet.
            apart = max(W / 12.0, 2.0 * max(max(b[2] - b[0], b[3] - b[1]) for b in set_at))
            piece = clear_run(run, [((b[0] + b[2]) / 2.0, (b[1] + b[3]) / 2.0) for b in set_at], apart)
            if not legible(piece) or not ledger.room("river"):
                continue
            box = lp.curve(piece[len(piece) // 4:], label, ladder(S_RIVER, k), fill=INK_WATER,
                           halo=HALO_WATER, pad=4, key=f"{key} ({len(set_at) + 1})")
            if box:
                set_at.append(box)
                ledger.offer("river")
                ledger.record("river", True)

    lp.flush()
    if taken is not None:
        taken.extend(box for box, _group in lp.boxes)
    audit = lp.audit()
    budget_audit = ledger.audit()
    # Preserve the original geometric measurements and raw drop reasons while
    # adding the editorial profile, per-class counts, and resolved limits.
    audit.update({key: value for key, value in budget_audit.items()
                  if key != "placed"})
    audit["placed"] = budget_audit["placed"]
    audit["placer_placed"] = len(lp.placed)
    audit["plate"] = str(plate or "")
    # What the Atlas screen edits: every name set, with its box on the plate,
    # the ones the author hid and the ones there was no room for.
    set_keys = set(lp.placed)
    audit["labels"] = [
        {"ref": named[key][0], "category": named[key][1], "text": named[key][2],
         "box": _rounded(lp.extent[key]), "placed_by": (
             "author" if key in authored else "forced" if key in forced_keys else "placer")}
        for key in dict.fromkeys(lp.placed) if key in named and key in lp.extent]
    audit["name_refs"] = sorted(drawn_refs)
    audit["hidden_labels"] = hidden
    # The names with no room, most important first and no more than the
    # editor can list: a world sheet offers thousands of towns.
    rank = {category: index for index, category in enumerate(sequence)}
    unplaced = sorted(((rank.get(category, len(rank)), index, ref, category, text, at)
                       for index, (key, (ref, category, text, at)) in enumerate(named.items())
                       if key not in set_keys), key=lambda row: row[:2])
    audit["unplaced_labels"] = [
        {"ref": ref, "category": category, "text": text, "at": _rounded(at)}
        for _rank, _index, ref, category, text, at in unplaced[:UNPLACED_LISTED]]
    return audit


#: How many names with no room a plate's audit lists for the label editor.
UNPLACED_LISTED = 80


def _rounded(values):
    """Pixel figures for an audit, to a tenth of a pixel; None stays None."""
    if values is None:
        return None
    return [round(float(v), 1) for v in values]


def _legend_entries(fantasy, names, FID, grid, r0, r1, c0, c1):
    """
    The rows the key should carry: one per place of power whose ground is
    visibly painted inside this window, named, with the colour of its class
    and the patches it shows (world/atlas_key.py).

    Two places of the same class get two rows sharing a swatch, which is right
    -- they are two different places. A class whose visible ground has no
    named place behind it falls back to the class name so the colour is still
    explained. A place whose anchor is in the frame but whose ground is not,
    or whose ground is too small to see at this scale, is not keyed: the key
    never names what the reader cannot find.
    """
    from .atlas_key import min_patch_cells, plate_key
    from .fantasy import FANTASY_NAME
    if fantasy is None:
        return []
    window = _plate_window_on(grid, r0, r1, c0, c1)
    powers = (names or {}).get("powers", {}) if names else {}

    def anchor_of(region):
        row = (90 - region["lat"]) / 180 * grid.h
        col = (region["lon"] + 180) / 360 * grid.w
        return row - r0, window.col(col) - c0

    return plate_key(getattr(fantasy, "regions", []) or [], powers, FID,
                     anchor_of, FANTASY_NAME, min_patch_cells(c1 - c0))


def _key_text(row):
    """A key row's words on the plate: a kind keyed without a place of its
    own says how many patches of it the plate shows."""
    if row.get("ref") is None and row.get("count", 1) > 1:
        return f"{row['label']} \u00d7{row['count']}"
    return row["label"]


def _legend_font(W):
    return _font(max(11, int(W * 0.011)))


def _legend_layout(entries, W, font, reserve=0):
    """
    Columns, rows, column pitch and swatch size for the margin key.

    The pitch is measured from the actual place names rather than assumed.
    They run from "Reer" to "The Drowned Sea of Nauzar", and a fixed pitch
    sized for the average walks the long ones into the next swatch. Everything
    here is derived from the sheet width, not from the margin height, so the
    band can be sized from the row count without the two defining each other.
    """
    if not entries:
        return 0, 0, 0, 0
    fh = max(11, int(W * 0.011))
    # A locator inset at the right of the band takes its room off the key.
    avail = int(W * 0.96) - int(W * 0.40) - int(reserve)
    widest = 0
    for row in entries:
        label = _key_text(row)
        try:
            box = (fallback_text_bbox(ImageDraw.Draw(Image.new("L", (1, 1))), (0, 0),
                                      label, font)
                   if any(not font_covers(font, ch) for ch in label)
                   else font.getbbox(label))
            widest = max(widest, box[2] - box[0])
        except Exception:
            widest = max(widest, int(len(label) * fh * 0.55))
    pitch = int(widest + fh * 1.9)
    cols = max(1, min(len(entries), avail // max(pitch, 1)))
    rows = int(np.ceil(len(entries) / cols))
    return cols, rows, pitch, fh


def _legend(d, W, H, pad, font, entries, band=0, reserve=0):
    """
    A key for the impossible things, since nothing else on the map explains
    them. Only what is actually inside this window: keying the whole world's
    inventory on a regional sheet lists a dozen places the reader cannot see.
    """
    from .fantasy import FANTASY_COLOR
    if not entries:
        return
    rows = len(entries)
    if band:
        # Laid out horizontally along the margin, so it never covers geography.
        cols, _rows, pitch, fh = _legend_layout(entries, W, font, reserve)
        x0 = int(W * 0.40)
        y0 = H - band + int(band * 0.17) + int(fh * 1.25)
        draw_fallback_text(d, (x0, y0 - fh * 1.25), "Places of Power", font, INK)
        for k, row in enumerate(entries):
            cx = x0 + (k % cols) * pitch
            cy = y0 + (k // cols) * int(fh * 1.50)
            d.rectangle([cx, cy, cx + fh * 0.7, cy + fh * 0.7],
                        fill=FANTASY_COLOR[row["fid"]], outline=_shade(INK, 1.3))
            draw_fallback_text(d, (cx + fh, cy + fh * 0.1), _key_text(row), font, INK)
        return
    bw = int(W * 0.20)
    bh = int(rows * W * 0.017 + W * 0.030)
    x0 = W - pad * 3 - bw
    y0 = H - pad * 3 - bh
    d.rectangle([x0, y0, x0 + bw, y0 + bh], fill=(*LETTERING["margin"], 232),
                outline=_shade(INK, 1.4), width=max(1, pad // 6))
    fh = int(W * 0.017)
    draw_fallback_text(d, (x0 + fh * 0.5, y0 + fh * 0.4), "Places of Power", font, INK)
    for k, row in enumerate(entries):
        yy = y0 + fh * (1.5 + k)
        d.rectangle([x0 + fh * 0.5, yy, x0 + fh * 1.2, yy + fh * 0.7],
                    fill=FANTASY_COLOR[row["fid"]], outline=_shade(INK, 1.3))
        draw_fallback_text(d, (x0 + fh * 1.6, yy - fh * 0.05), _key_text(row), font, INK)
