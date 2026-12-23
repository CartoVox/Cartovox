"""Declared travel modes, seasons, route profiles and trade vocabulary."""

from __future__ import annotations

from typing import Dict, List

from .route_kinds import RAIL_SPEED_KM_DAY


MODES = {
    "foot": {"label": "On foot", "speed_km_day": 27.0, "road": 0.82},
    "horse": {"label": "Horseback", "speed_km_day": 46.0, "road": 0.66},
    "caravan": {"label": "Caravan", "speed_km_day": 24.0, "road": 0.55},
    # An ox wagon keeps to the road wherever there is one: heavy, slow, and
    # the worst of all on a slope or in mud.
    # (A mode's pace on a made road is its speed divided by its road factor:
    # about 29 km a day for the wagon, 160 for a relay, 24 for a column.)
    "wagon": {"label": "Ox wagon", "speed_km_day": 16.0, "road": 0.55},
    # Riders changing horses at posts. Fast on a made road, where the posts
    # are; across open country a relay has nothing to change to.
    "courier": {"label": "Relay courier", "speed_km_day": 80.0, "road": 0.5},
    # A column on the march: slower than a walker, it still carries its food
    # and baggage, and it keeps to roads where it can.
    "march": {"label": "Marching column", "speed_km_day": 18.0, "road": 0.75},
    "ship": {"label": "Sailing ship", "speed_km_day": 175.0, "road": 1.0},
    # A train on the author's railways: a main line's pace, a branch line's
    # slower, and on foot to and from the line (world/route_kinds.py).
    # Offered only on a world that has a railway.
    "rail": {"label": "By rail", "speed_km_day": RAIL_SPEED_KM_DAY["mainline"], "road": 1.0},
    # A boat on the world's navigable rivers and lakes, rowed, poled or
    # sailed: its pace is on still water, the current carries it down
    # and holds it back going up, and it is carried round falls and
    # between waters at a porter's pace. Ten hours a day at the region
    # planner's 4.5 km/h (world/region_travel.py).
    "riverboat": {"label": "River boat", "speed_km_day": 45.0, "road": 1.0},
    # Down a portal, through the tunnels, halls and sunless seas of the
    # Underworld (world/underworld.py), and up another: lightless, roped and
    # slow, but under every mountain, border and desert. On foot to and from
    # the portals.
    "underworld": {"label": "Through the Underworld", "speed_km_day": 14.0, "road": 1.0,
                   "underground": True},
    # A ring's rim transit (world/ringworld.py): a maglev along each rim
    # wall at the pace the author set for the world (``ring_transit_kmh``;
    # this is the default's day), on foot to and from the line and by boat
    # across the rim seas. Offered only on a ring.
    "rim": {"label": "Rim transit", "speed_km_day": 600.0 * 24, "road": 1.0},
    # Mounts and craft of the air: they fly over sea and land alike, turn
    # aside from peaks above their ceiling, and the season's winds help or
    # hinder them. Speed is cruising pace times hours aloft a day.
    "griffon": {"label": "Griffon", "speed_km_day": 240.0, "road": 1.0,
                "flying": True, "ceiling_m": 4500.0, "hours_aloft": 8},
    "dragon": {"label": "Dragon", "speed_km_day": 420.0, "road": 1.0,
               "flying": True, "ceiling_m": 7000.0, "hours_aloft": 7},
    "airship": {"label": "Airship", "speed_km_day": 560.0, "road": 1.0,
                "flying": True, "ceiling_m": 3000.0, "hours_aloft": 20},
}

#: The modes that fly, in the order the planner offers them.
FLYING = tuple(key for key, value in MODES.items() if value.get("flying"))

#: A river boat needs a channel this wide (bankfull, m) or a lake, as on a
#: region world (world/region_travel.py NAVIGABLE_M).
NAVIGABLE_M = 8.0

#: Carrying a boat round a fall or across to the next water, against the
#: boat's still-water pace: half a walker's day on foot.
PORTAGE_KM_DAY = 13.5


def is_flying(mode: str) -> bool:
    return bool(MODES.get(mode, {}).get("flying"))


#: The overland mode a rail journey walks at off the line.
RAIL_WALK = "foot"

#: The overland mode a rim-transit journey walks at off the line.
RIM_WALK = "foot"

#: How a door-to-door sea journey reaches its first port and leaves its last.
APPROACH_WALK = "foot"


#: How each overland mode meets the ground: climb and rock, bog and cold,
#: seasonal mud, and at borders and in camp. The first three rows are the
#: values the planner has always used.
LAND_COSTS = {
    #          slope  rock  wet-ground cold  mud   toll  delay food  animals
    "foot":    (13.0, 0.25, 0.55, 0.45, 0.08, 1.0, 0.18, 0.78, 0.0),
    "horse":   (24.0, 0.55, 1.05, 0.9, 0.15, 1.8, 0.18, 0.78, 1.0),
    "caravan": (31.0, 0.85, 1.55, 1.3, 0.25, 7.5, 0.35, 0.92, 0.5),
    "wagon":   (38.0, 1.0, 1.9, 1.5, 0.35, 6.0, 0.4, 0.92, 0.5),
    "courier": (22.0, 0.5, 1.0, 0.9, 0.15, 1.8, 0.1, 0.78, 2.0),
    "march":   (16.0, 0.35, 0.75, 0.6, 0.12, 1.0, 0.3, 0.9, 0.25),
}


def _land(mode: str) -> Dict[str, float]:
    slope, rock, wet, cold, mud, toll, delay, food, animals = LAND_COSTS[mode]
    return {"slope": slope, "rock": rock, "waterlogged": wet, "cold": cold, "mud": mud,
            "toll": toll, "delay": delay, "food": food, "animals": animals}


SEASONS = {
    "annual": "Typical year",
    "midwinter": "Midwinter",
    "spring": "Spring",
    "midsummer": "Midsummer",
    "autumn": "Autumn",
}


def season_choices(world_dir: str) -> List[Dict[str, str]]:
    """The seasons a journey may be planned in: only the typical year where
    the sun keeps one path and no part of the year differs."""
    from .calendar import seasonless
    from .grid_for import world_config
    still = seasonless(world_config(world_dir) or {}, world_dir)
    return [{"id": key, "label": value} for key, value in SEASONS.items()
            if key == "annual" or not still]


PROFILES = {
    "balanced": {"label": "Balanced", "description": "A practical compromise between time, exposure and infrastructure."},
    "fastest": {"label": "Fastest", "description": "Accepts harder ground when it shortens the journey."},
    "safer": {"label": "Safer", "description": "Avoids extreme climate, supernatural exposure and unstable frontiers."},
    "trade": {"label": "Trade road", "description": "Favours roads, settled corridors and resource provinces."},
}


RESOURCE_TRADE_GOODS = {
    "Hydrocarbon basin": "pitch, lamp fuel and sealing oils",
    "Coal-bearing basin": "fuel, coke and black pigments",
    "Iron province": "ore, tools and worked iron",
    "Copper and base-metal belt": "copperware, bronze feedstock and pigments",
    "Precious-metal province": "bullion, jewellery and mint metal",
    "Salt and evaporite basin": "salt, potash and preserved provisions",
    "Strategic-mineral province": "rare minerals, glassmaking flux and specialist ores",
    "Geothermal province": "sulphur, hot-spring salts and heat-intensive crafts",
}
