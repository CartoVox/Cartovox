"""The colours and keys of the Settlement, Landmarks, Ocean currents and
Winds sheets.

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
#: terracotta. Start at the Old paper relief's lowland colour, so the
#: poorest ground still looks like land. The key uses these same stops.
SUITABILITY_STOPS = (
    (0.0, (232, 217, 182)),
    (0.3, (229, 208, 162)),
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

#: The Ocean currents and Winds sheets' land: one quiet paper under the
#: shared light, so the flow is what the eye follows.
FLOW_LAND = (238, 233, 219)
#: The sea-surface anomaly of currents and upwelling, °C, cold to warm: a
#: quiet wash on the sea, pale where a current changes nothing. The World
#: map's tiles and the continent maps paint the view with the same stops.
CURRENT_ANOMALY_STOPS = (
    (-6.0, (70, 108, 156)),
    (-3.0, (132, 166, 198)),
    (-1.0, (192, 211, 223)),
    (0.0, (221, 228, 228)),
    (1.0, (233, 216, 199)),
    (3.0, (219, 166, 130)),
    (6.0, (174, 90, 66)),
)
CURRENT_ANOMALY_LIMIT_C = 6.0
#: A current's streamline, by the anomaly it carries: cold, neither, warm.
CURRENT_COLD_INK = (28, 76, 142)
CURRENT_PLAIN_INK = (62, 70, 80)
CURRENT_WARM_INK = (170, 50, 34)
#: The season's sea-level pressure anomaly, hPa, low to high: a faint tint
#: under the winds, not a weather chart. Its sea takes PRESSURE_SEA_WASH of
#: it and its land PRESSURE_LAND_WASH, so the land keeps its own lit ground.
PRESSURE_STOPS = (
    (-16.0, (122, 146, 178)),
    (-8.0, (166, 188, 208)),
    (-2.0, (214, 222, 227)),
    (0.0, (228, 229, 225)),
    (2.0, (233, 226, 213)),
    (8.0, (222, 198, 170)),
    (16.0, (196, 156, 128)),
)
PRESSURE_LIMIT_HPA = 16.0
PRESSURE_SEA_WASH = 0.75
PRESSURE_LAND_WASH = 0.3
#: Isobars every this many hPa on a whole-world picture and a World map at
#: fit, and every ISOBAR_FINE_STEP_HPA once the World map is zoomed until
#: the world is ISOBAR_FINE_FROM_PX screen pixels across; and the inks of
#: the winds, the isobars, the highs' and lows' letters and the season's
#: heavy rain.
ISOBAR_STEP_HPA = 8.0
ISOBAR_FINE_STEP_HPA = 4.0
ISOBAR_FINE_FROM_PX = 4000.0
WIND_INK = (30, 36, 52)
ISOBAR_INK = (112, 108, 118)
HIGH_INK = (150, 76, 52)
LOW_INK = (48, 82, 140)
RAIN_INK = (34, 112, 124)
#: Seasonal rain, mm a year at the season's rate, from which the sheet
#: stipples it, and at which the stipple is full.
RAIN_FROM_MM = 1500.0
RAIN_FULL_MM = 3200.0


def _gradient_stops(stops, low, high):
    """A ramp as CSS gradient stops across ``low``..``high``, for a key."""
    return ["#%02x%02x%02x %.1f%%" % (*colour, (value - low) / (high - low) * 100.0)
            for value, colour in stops]


def ramp_colours(stops, values):
    """``values`` in a ramp's colours, float RGB 0 to 255, held at its ends."""
    import numpy as np
    values = np.asarray(values, dtype=np.float64)
    at = [value for value, _colour in stops]
    return np.stack([np.interp(values, at, [colour[c] for _value, colour in stops])
                     for c in range(3)], axis=-1)


def ramp_gradient(stops):
    """A ramp as the key's gradient across its whole range."""
    return _gradient_stops(stops, stops[0][0], stops[-1][0])


def _hex(colour):
    return "#%02x%02x%02x" % tuple(int(v) for v in colour[:3])


def settlement_key():
    """The Settlement view's key for the app's key panel: the suitability
    ramp and the marks and lines the sheet draws."""
    return {
        "label": "Settlement suitability", "unit": "", "minimum": 0.0, "maximum": 1.0,
        "gradient": _gradient_stops(SUITABILITY_STOPS, 0.0, 1.0), "log": False,
        "swatches": [
            {"label": "Capital", "colour": _hex(CAPITAL_MARK[0]), "symbol": "capital"},
            {"label": "Regional centre", "colour": _hex(CENTRE_MARK[0]), "symbol": "dot"},
            {"label": "Town", "colour": _hex(TOWN_MARK[0]), "symbol": "dot"},
            {"label": "Road", "colour": CIVILIZATION_ROAD_STYLE["trunk"][2], "symbol": "line"},
            {"label": "Sea lane", "colour": CIVILIZATION_SEA_LANE_STYLE[2], "symbol": "dashed"},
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
            {"label": "Capital", "colour": _hex(CAPITAL_MARK[0]), "symbol": "capital"},
            {"label": "Regional centre", "colour": _hex(CENTRE_MARK[0]), "symbol": "dot"},
            {"label": "Road", "colour": CIVILIZATION_ROAD_STYLE["trunk"][2], "symbol": "line"},
            {"label": "Sea lane", "colour": CIVILIZATION_SEA_LANE_STYLE[2], "symbol": "dashed"},
            {"label": "Place of power", "colour": _hex(POWER_MARK[0])},
            {"label": "Author landmark", "colour": _hex(AUTHOR_MARK[0])},
            {"label": "Held pass", "colour": _hex(PASS_MARK[0])},
        ],
    }


def currents_key():
    """The Ocean currents view's key: the sea-surface anomaly the sea is
    washed with, and the inks of its warm and cold currents."""
    limit = CURRENT_ANOMALY_LIMIT_C
    return {
        "label": "Sea warmer or colder than its latitude (°C)", "unit": "",
        "minimum": -limit, "maximum": limit,
        "gradient": _gradient_stops(CURRENT_ANOMALY_STOPS, -limit, limit), "log": False,
        "swatches": [
            {"label": "Warm current", "colour": _hex(CURRENT_WARM_INK)},
            {"label": "Cold current", "colour": _hex(CURRENT_COLD_INK)},
        ],
    }


def winds_key():
    """A Winds view's key: the season's pressure the sheet is washed with,
    and the inks of its winds and isobars: what the World map's tiles draw
    as the sheet does. The sheet's H and L letters and its rain stipple are
    the published picture's alone."""
    limit = PRESSURE_LIMIT_HPA
    return {
        "label": "Pressure above or below average (hPa)", "unit": "",
        "minimum": -limit, "maximum": limit,
        "gradient": _gradient_stops(PRESSURE_STOPS, -limit, limit), "log": False,
        "swatches": [
            {"label": "Prevailing wind", "colour": _hex(WIND_INK)},
            {"label": "Isobar, every 8 hPa (4 hPa zoomed in)", "colour": _hex(ISOBAR_INK)},
        ],
    }
