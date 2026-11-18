"""The colours and keys of the Settlement and Landmarks sheets.

Kept apart from world/render.py, which draws the sheets, so the map
catalogue can hand their keys to the app's key panel without importing the
renderer (and matplotlib with it) on a catalogue read.
"""

from .route_kinds import MPL_STYLE as ROAD_MPL_STYLE

#: The Settlement sheet's roads by kind, (width, style, colour, alpha), and
#: its sea lanes: world/sharpen_views.py draws a sharpened window's in the
#: same ink. Widths are in points, as they were on the chart the sheet once
#: was; world/render.py `_sheet_unit` turns them into the sheet's pixels.
CIVILIZATION_ROAD_STYLE = {
    "trunk": (1.45, "-", "#60462e", 0.86),
    "spur": (0.95, "-", "#73583d", 0.76),
    "track": (0.72, "--", "#82694e", 0.66),
    **ROAD_MPL_STYLE,
}
CIVILIZATION_SEA_LANE_STYLE = (0.8, (0, (4, 3)), "#287492", 0.68)

#: The paper the sheets are printed on: the sea, the band of shallower
#: water along every coast, the coast's ink, lakes, rivers and the halo
#: every name wears.
SHEET_SEA = (212, 225, 228)
SHEET_SHORE = (192, 212, 218)
SHEET_COAST = (62, 58, 52)
SHEET_LAKE = (186, 208, 218)
SHEET_RIVER = (72, 128, 178, 170)
SHEET_HALO = (248, 243, 231, 235)

#: Settlement suitability on land, poorest to best: paper, wheat, ochre,
#: terracotta. The Settlement view's key is painted from the same stops.
SUITABILITY_STOPS = (
    (0.0, (240, 235, 219)),
    (0.3, (236, 220, 172)),
    (0.55, (226, 182, 118)),
    (0.78, (205, 128, 80)),
    (1.0, (158, 72, 52)),
)
#: The Landmarks sheet's ground: a quiet paper hypsometry over fixed heights
#: in metres, so a colour means the same height on every world.
LANDMARK_GROUND_STOPS = (
    (0.0, (214, 222, 190)),
    (300.0, (224, 224, 188)),
    (1000.0, (220, 204, 162)),
    (2200.0, (196, 176, 146)),
    (3600.0, (178, 168, 160)),
    (5000.0, (238, 236, 232)),
)
LANDMARK_GROUND_TOP_M = LANDMARK_GROUND_STOPS[-1][0]

#: Settlement symbols, (fill, ring) in sRGB: a capital, a regional centre,
#: a town; the landmarks sheet's places of power, the author's own
#: landmarks and the held passes.
CAPITAL_MARK = ((233, 190, 84), (36, 30, 24))
CENTRE_MARK = ((250, 246, 236), (36, 30, 24))
TOWN_MARK = ((246, 239, 224), (58, 48, 38))
POWER_MARK = ((150, 98, 176), (44, 26, 52))
AUTHOR_MARK = ((196, 86, 70), (52, 24, 20))
PASS_MARK = ((120, 150, 78), (30, 40, 24))


def _gradient_stops(stops, low, high):
    """A ramp as CSS gradient stops across ``low``..``high``, for a key."""
    return ["#%02x%02x%02x %.1f%%" % (*colour, (value - low) / (high - low) * 100.0)
            for value, colour in stops]


def _hex(colour):
    return "#%02x%02x%02x" % tuple(int(v) for v in colour[:3])


def settlement_key():
    """The Settlement view's key for the app's key panel: the suitability
    ramp and the marks and lines the sheet draws."""
    return {
        "label": "Settlement suitability", "unit": "", "minimum": 0.0, "maximum": 1.0,
        "gradient": _gradient_stops(SUITABILITY_STOPS, 0.0, 1.0), "log": False,
        "swatches": [
            {"label": "Capital", "colour": _hex(CAPITAL_MARK[0])},
            {"label": "Regional centre", "colour": _hex(CENTRE_MARK[1])},
            {"label": "Road", "colour": CIVILIZATION_ROAD_STYLE["trunk"][2]},
            {"label": "Sea lane", "colour": CIVILIZATION_SEA_LANE_STYLE[2]},
        ],
    }


def landmarks_key():
    """The Landmarks & routes view's key: the ground's heights and the
    marks and lines the sheet draws."""
    return {
        "label": "Elevation", "unit": "m", "minimum": 0.0, "maximum": LANDMARK_GROUND_TOP_M,
        "gradient": _gradient_stops(LANDMARK_GROUND_STOPS, 0.0, LANDMARK_GROUND_TOP_M),
        "log": False,
        "swatches": [
            {"label": "Capital", "colour": _hex(CAPITAL_MARK[0])},
            {"label": "Road", "colour": CIVILIZATION_ROAD_STYLE["trunk"][2]},
            {"label": "Sea lane", "colour": CIVILIZATION_SEA_LANE_STYLE[2]},
            {"label": "Place of power", "colour": _hex(POWER_MARK[0])},
            {"label": "Author landmark", "colour": _hex(AUTHOR_MARK[0])},
            {"label": "Held pass", "colour": _hex(PASS_MARK[0])},
        ],
    }
