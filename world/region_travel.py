"""Travel on a region world's region (docs/region-worlds.md, phase R5).

The planet's Travel (world/travel.py) routes over the world's own cells,
tens of kilometres across, between the world's towns. A region world's home
map is a region settled with its own towns, villages, hamlets and castles
and the roads between them (world/region_peoples.py). This module plans a
journey there, on the region's working ground (the same cells its peoples
were placed and its roads laid on, a few hundred metres across):

* **Where.** From and To are the region's places. A journey runs from a
  place's cell to the other's.
* **How.** On foot, on horseback and by cart over the ground, faster on a
  main road than a road, on a road than a track, and slowest off the roads;
  forest, wet ground, snow and seasonal mud slow the open ground. Slope
  slows the way by Tobler's hiking function (steeper for a horse, steeper
  again for a cart, which cannot climb what a walker can). A river is
  crossed where a road crosses it, by the bridge, ford or ferry the road
  has there, or forded off the road where it is narrow enough; a broad
  river cannot be crossed off the road. By river boat on the region's
  navigable rivers and lakes, faster downstream than up, and by ship along
  the coast between harbours, walking to the first and from the last.
* **Times** are hours of travel and the days they make, a day being the
  hours a mode travels in daylight (fewer in midwinter at high latitudes).
* **Weather.** The planet's year of storms and seasons along the route, with
  temperatures read on the region's own ground (:func:`route_weather`).

A* over the working cells, eight-connected, never cutting a corner past
water or impassable ground. Nothing is written.
"""

from __future__ import annotations

import heapq
import math
import os
import threading
from collections import OrderedDict
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

import numpy as np

from .travel_settings import season_choices
from .ui_text import Figure, Joined, Text

#: The ways to travel a region. Speeds are km/h on level ground in good
#: going: walkers about 5 km/h on a made road (Naismith, Tobler), a horse at
#: a walk and trot about 8, a laden cart about 4. ``slope`` is the steepness
#: of the mode's Tobler curve (3.5 is Tobler's own), ``max_slope`` the
#: steepest gradient it climbs off a road (twice that on a road's hairpins),
#: ``ford_m`` the widest stream it fords off a road.
MODES: Dict[str, Dict[str, Any]] = {
    "foot": {"label": "On foot", "kind": "land", "hours_per_day": 8.0,
             "speeds": {"main_road": 5.0, "road": 4.8, "track": 4.3, "open": 3.4},
             "slope": 3.5, "max_slope": 0.7, "ford_m": 30.0},
    "horse": {"label": "Horseback", "kind": "land", "hours_per_day": 8.0,
              "speeds": {"main_road": 8.0, "road": 7.5, "track": 6.5, "open": 5.0},
              "slope": 4.5, "max_slope": 0.45, "ford_m": 30.0},
    "cart": {"label": "Cart", "kind": "land", "hours_per_day": 8.0,
             "speeds": {"main_road": 4.5, "road": 4.0, "track": 3.2, "open": 1.6},
             "slope": 6.0, "max_slope": 0.18, "ford_m": 12.0},
    # Rowed, poled or sailed: a river's current helps it down and holds it
    # back going up; a lake is still water.
    "boat": {"label": "River boat", "kind": "river", "hours_per_day": 10.0,
             "downstream": 7.0, "upstream": 2.5, "still": 4.5},
    # A coaster under sail averages about four knots, putting in at night.
    "ship": {"label": "Ship along the coast", "kind": "sea", "hours_per_day": 12.0,
             "speed": 7.5},
}
#: The mode a door-to-door journey walks to the water and from it.
APPROACH = "foot"
SEASONS = {"annual": "Typical year", "midwinter": "Midwinter", "spring": "Spring",
           "midsummer": "Midsummer", "autumn": "Autumn"}
#: The sun's declination on each season's day, as a share of the tilt the
#: seasons see (northern solstices); the world's own tilt sets it.
DECLINATION = {"annual": 0.0, "midwinter": -1.0, "spring": 0.0, "midsummer": 1.0,
               "autumn": 0.0}
#: Earth's, for a world with no tilt or day saved.
EARTH_TILT_DEG = 23.44
EARTH_DAY_HOURS = 24.0

#: Crossing a river where a road does: a bridge at the road's pace, a ford
#: at a wade, a ferry at a crossing's pace after a wait for it; fording off
#: the road is a slower wade with a search for the place to cross.
FORD_KMH = 2.0
FERRY_KMH = 3.0
FERRY_WAIT_H = 0.5
ROAD_FORD_WAIT_H = 0.1
OPEN_FORD_KMH = 1.5
OPEN_FORD_WAIT_H = 0.25
#: A river boat needs a river this wide (bankfull, m) or a lake; a place
#: takes a boat or a ship from water within these reaches of it (km).
NAVIGABLE_M = 8.0
LANDING_KM = 2.5
QUAY_KM = 3.0
#: Harbours tried at each end of a ship journey, nearest first.
HARBOUR_CHOICES = 2
#: Snow lies where the season's mean is below this (°C).
SNOW_C = -2.0

#: The route options, as on the planet (world/travel_settings.py PROFILES)
#: read on a region's roads and ground. Balanced takes the quickest way.
#: Fastest presses on: ``press`` is each mode's pace against its own on open
#: ground, a track, a road and a main road (a horse ridden at a trot and
#: canter; walkers and carts hurry only where a made road lets them), so
#: the quickest way keeps to the roads. Safer and Trade road count an hour
#: by where it is spent: ``weights`` by the same ranks, ``wild`` more on
#: forest, stony and wet ground off the roads, ``steep`` a gradient past
#: its threshold, ``open_ford`` a river waded off the road, ``towns`` less
#: near places of those classes. The hours reported are always the hours
#: the way takes.
PROFILES: Dict[str, Dict[str, Any]] = {
    "balanced": {"label": "Balanced",
                 "description": "The quickest way the ground and the roads allow."},
    "fastest": {"label": "Fastest",
                "description": "Pressing on: horses ridden at a trot and canter, walkers and carts "
                               "hurrying on the roads, so the way keeps to them.",
                "press": {"foot": (1.0, 1.05, 1.1, 1.12), "horse": (1.1, 1.2, 1.3, 1.35),
                          "cart": (1.0, 1.0, 1.1, 1.15)}},
    "safer": {"label": "Safer",
              "description": "Keeps off wild ground and steep slopes, to the main roads and "
                             "through the towns.",
              "weights": (2.0, 1.35, 1.1, 1.0), "wild": 1.0, "steep": (0.08, 6.0),
              "open_ford": 2.5,
              "towns": {"classes": ("capital", "city", "town", "castle"), "km": 1.5, "weight": 0.85}},
    "trade": {"label": "Trade road",
              "description": "Keeps to the main roads and calls at the market towns.",
              "weights": (2.4, 1.7, 1.25, 1.0),
              "towns": {"classes": ("capital", "city", "town"), "km": 1.5, "weight": 0.8}},
}

ROAD_RANKS = ("track", "road", "main_road")
ROAD_LABELS = {"main_road": "Main road", "road": "Road", "track": "Track", "open": "Open country",
               "water": "On the water"}

_LOCK = threading.Lock()
_GROUNDS: "OrderedDict[tuple, Dict[str, Any]]" = OrderedDict()
_KEPT = 2


class RegionTravelError(ValueError):
    """A journey that cannot be planned, said plainly."""


class RegionRouteUnavailable(RegionTravelError):
    """Valid places and options with no route on the saved ground."""


# ---------------------------------------------------------------------------
# The region and its ground
# ---------------------------------------------------------------------------

def home_region(world_dir: str) -> Tuple[str, str]:
    """The region a region world opens on, and its level."""
    from .region_worlds import home
    record = home(world_dir)
    return str(record["region"]), str(record["level"])


def face_region(world_dir: str, face: Any = "front") -> Tuple[str, str]:
    """The region Travel reads: a region world's own, or for ``face`` "back"
    the other side of a two-sided disc (world/disc_faces.py)."""
    rid, level = home_region(world_dir)
    if face != "back":
        return rid, level
    back = _back_face(world_dir)
    if back is None:
        raise RegionTravelError(Text("This world has no back to travel on"))
    return back["region"], level


def is_region_world(world_dir: str) -> bool:
    try:
        home_region(world_dir)
    except (FileNotFoundError, KeyError):
        return False
    return True


def _rasterise_roads(record: Mapping[str, Any], shape: Tuple[int, int]) -> np.ndarray:
    """Each working cell's best road rank (1 track, 2 road, 3 main road; 0
    none), drawn four-connected so a road never steps diagonally past a
    river."""
    import cv2
    out = np.zeros(shape, dtype=np.uint8)
    for road in record.get("roads") or []:
        rank = ROAD_RANKS.index(road["rank"]) + 1 if road.get("rank") in ROAD_RANKS else 1
        layer = np.zeros(shape, dtype=np.uint8)
        points = [(int(c), int(r)) for r, c in road.get("work_path") or []]
        for a, b in zip(points[:-1], points[1:]):
            cv2.line(layer, a, b, 1, thickness=1, lineType=4)
        np.maximum(out, layer * rank, out=out)
    return out


def _crossing_kinds(record: Mapping[str, Any], river: np.ndarray, roads: np.ndarray) -> np.ndarray:
    """Each river cell a road crosses: the kind of the crossing the region's
    roads have there (0 none, 1 bridge, 2 ford, 3 ferry), the nearest within
    a few cells; a bridge where the record names none."""
    kinds = np.zeros(river.shape, dtype=np.uint8)
    rows, cols = np.nonzero(river & (roads > 0))
    if not len(rows):
        return kinds
    crossings = record.get("crossings") or []
    code = {"bridge": 1, "ford": 2, "ferry": 3}
    if not crossings:
        kinds[rows, cols] = 1
        return kinds
    at = np.array([x["work_cell"] for x in crossings], dtype=np.float64)
    kind = np.array([code.get(x["kind"], 1) for x in crossings], dtype=np.uint8)
    for r, c in zip(rows.tolist(), cols.tolist()):
        d = np.hypot(at[:, 0] - r, at[:, 1] - c)
        k = int(np.argmin(d))
        kinds[r, c] = kind[k] if d[k] <= 4.0 else 1
    return kinds


def ground(world_dir: str, rid: str, level: str) -> Dict[str, Any]:
    """The region's working ground as a journey needs it, with its peoples'
    record; kept for the regions planned last."""
    import cv2
    from . import region_peoples as rp
    record = rp.read(world_dir, rid, level)
    key = (os.path.realpath(world_dir), rid, level, record.get("inputs"))
    with _LOCK:
        held = _GROUNDS.get(key)
        if held is not None:
            _GROUNDS.move_to_end(key)
            return held
    g = rp.Ground(world_dir, rid, level)
    if (g.h, g.w) != (record["work"]["height"], record["work"]["width"]):
        raise RegionTravelError(Text("This region's peoples were settled on other ground; reopen the region"))
    roads = _rasterise_roads(record, (g.h, g.w))
    river = g.river & g.inside
    navigable = (g.river & (g.river_width_m >= NAVIGABLE_M)) | g.lake
    water_parts = cv2.connectedComponents(navigable.astype(np.uint8), connectivity=8)[1]
    sea_parts = cv2.connectedComponents(g.sea.astype(np.uint8), connectivity=8)[1]
    canopy = np.clip(np.asarray(g.world.get("canopy", np.zeros(g.elevation.shape)),
                                dtype=np.float64), 0.0, 1.0)
    rock = np.clip(np.asarray(g.world.get("soil_rockiness", np.zeros(g.elevation.shape)),
                              dtype=np.float64), 0.0, 1.0)
    wet = np.asarray(g.fields.get("wetland_water", np.zeros(g.elevation.shape)), dtype=np.float64)
    held = {
        "g": g, "record": record, "roads": roads, "river": river,
        "crossing": _crossing_kinds(record, river, roads),
        "navigable": navigable, "water_parts": water_parts, "sea_parts": sea_parts,
        # Off the roads: forest, stony ground and wet ground slow the way.
        "terrain": np.clip((1.0 - 0.35 * canopy) * (1.0 - 0.2 * rock)
                           * np.where(wet > 0, 0.55, 1.0), 0.25, 1.0),
        "places": {p["id"]: p for p in record["places"]},
        "sky": world_sky(world_dir), "always_day": always_day(world_dir),
    }
    with _LOCK:
        _GROUNDS[key] = held
        while len(_GROUNDS) > _KEPT:
            _GROUNDS.popitem(last=False)
    return held


# ---------------------------------------------------------------------------
# The catalogue: From, To and the ways to go
# ---------------------------------------------------------------------------

def _nearest(mask: np.ndarray, cell: Sequence[int], reach_cells: float) -> Optional[Tuple[int, int]]:
    """The cell of ``mask`` nearest ``cell`` within ``reach_cells``."""
    r, c = int(cell[0]), int(cell[1])
    k = int(math.ceil(reach_cells))
    top, left = max(0, r - k), max(0, c - k)
    window = mask[top:r + k + 1, left:c + k + 1]
    rows, cols = np.nonzero(window)
    if not len(rows):
        return None
    d = np.hypot(rows + top - r, cols + left - c)
    i = int(np.argmin(d))
    if d[i] > reach_cells:
        return None
    return int(rows[i] + top), int(cols[i] + left)


def _place_modes(held: Mapping[str, Any], place: Mapping[str, Any], harbours: int) -> List[str]:
    g = held["g"]
    modes = ["foot", "horse", "cart"]
    if _nearest(held["navigable"], place["work_cell"], LANDING_KM / g.cell_km) is not None:
        modes.append("boat")
    if harbours >= 2:
        modes.append("ship")
    return modes


def catalog(world_dir: str) -> Dict[str, Any]:
    """From and To for a region world's Travel: every place of its region,
    with the ways each can be left by, the modes, the seasons, and the frame
    the browser places them on."""
    from .region_views import _frame_fields
    rid, level = home_region(world_dir)
    held = ground(world_dir, rid, level)
    record = held["record"]
    g = held["g"]
    ports = [p for p in record["places"] if p.get("port")]
    tier = {"capital": "Capital", "city": "City", "town": "Town", "village": "Village",
            "hamlet": "Hamlet", "castle": "Castle"}
    places = []
    for p in record["places"]:
        places.append({
            "id": p["id"], "name": p["name"], "tier": tier.get(p["class"], p["class"].title()),
            "class": p["class"], "kind": tier.get(p["class"], p["class"]).lower(),
            "lat": p["lat"], "lon": p["lon"], "at": p["at"], "port": bool(p.get("port")),
            "population": p.get("population"),
            "division": p.get("division"), "modes": _place_modes(held, p, len(ports)),
        })
    # A two-sided disc's back (world/disc_faces.py): its places are offered
    # too, named apart from the front's, and a journey to one crosses the
    # Edge (:func:`solve_across`).
    back = _back_face(world_dir)
    faces = {}
    if back is not None:
        for row in places:
            row["face"] = "front"
        back_held = ground(world_dir, back["region"], level)
        # Each side's own map: Travel shows either.
        faces = {"faces": {"front": _frame_fields(g.finest.frame),
                           "back": _frame_fields(back_held["g"].finest.frame)}}
        back_ports = [p for p in back_held["record"]["places"] if p.get("port")]
        for p in back_held["record"]["places"]:
            places.append({
                "id": BACK_PREFIX + p["id"], "name": p["name"],
                "tier": tier.get(p["class"], p["class"].title()), "class": p["class"],
                "kind": tier.get(p["class"], p["class"]).lower(),
                "lat": p["lat"], "lon": p["lon"], "at": p["at"], "port": bool(p.get("port")),
                "population": p.get("population"), "division": p.get("division"),
                "modes": _place_modes(back_held, p, len(back_ports)), "face": "back"})
    from .region_maps import read_spec
    note = Text("Journeys across the region's own ground and roads, {size} m cells. "
                "Times are estimates in hours and days.", size=Figure(g.cell_km * 1000, ".0f"))
    if record.get("wild"):
        # A wild land (Create's None/wild) says so: no towns, at most hamlets.
        note = Text("There are no towns in this region: it is wild land. Journeys run between "
                    "its hamlets over tracks and open ground; times are estimates in hours "
                    "and days.") if len(places) > 1 else \
            Text("There are no towns in this region: it is wild land, with no places to "
                 "travel between.")
    elif len(places) < 2:
        note = Text("This region has no two places to travel between.")
    return {
        "scope": "region", "region": rid, "level": level,
        "name": read_spec(world_dir, rid).get("name"),
        "frame": _frame_fields(g.finest.frame), **faces,
        "places": places,
        "modes": [{"id": key, "label": row["label"], "hours_per_day": row["hours_per_day"]}
                  for key, row in MODES.items()],
        "seasons": season_choices(world_dir),
        "profiles": [{"id": key, "label": row["label"], "description": row["description"]}
                     for key, row in PROFILES.items()],
        "history_branches": [{"id": "canon", "title": "Canon"}],
        "history": None,
        "wild": bool(record.get("wild")),
        "note": note,
        "i18n": {"note": note.message()},
    }


# ---------------------------------------------------------------------------
# The search
# ---------------------------------------------------------------------------

def tobler(slope: float, k: float) -> float:
    """Tobler's hiking function as a share of the level pace: 1 on the
    level, a little more on a gentle descent, falling off up and down."""
    return math.exp(-k * abs(slope + 0.05)) / math.exp(-k * 0.05)


def daylight_hours(lat: float, season: str, tilt: float = EARTH_TILT_DEG,
                   day_hours: float = EARTH_DAY_HOURS) -> float:
    """Hours between sunrise and sunset on the season's day, on a world whose
    seasons see ``tilt`` degrees and whose day is ``day_hours`` long."""
    phi = math.radians(max(-89.0, min(89.0, lat)))
    delta = math.radians(DECLINATION.get(season, 0.0) * tilt)
    x = -math.tan(phi) * math.tan(delta)
    if x <= -1.0:
        return day_hours
    if x >= 1.0:
        return 0.0
    return day_hours / math.pi * math.acos(x)


def world_sky(world_dir: str) -> Tuple[float, float]:
    """The tilt the world's seasons see and its day's length in hours."""
    from .gazetteer import season_tilt
    from .manifest import read_json
    cfg = read_json(os.path.join(world_dir, "world_config.json"), {}) or {}
    try:
        day = float(cfg.get("day_length_hours") or EARTH_DAY_HOURS)
    except (TypeError, ValueError):
        day = EARTH_DAY_HOURS
    return season_tilt({}, cfg, default=EARTH_TILT_DEG), day if day > 0 else EARTH_DAY_HOURS


def always_day(world_dir: str) -> bool:
    """Whether the sun never sets on the world: a disc whose sun stands
    over its hub has no night and no seasons (world/disc_worlds.py)."""
    from .manifest import read_json
    cfg = read_json(os.path.join(world_dir, "world_config.json"), {}) or {}
    return cfg.get("world_shape") == "disc" and cfg.get("illumination_mode") == "fixed"


def hours_per_day(mode: str, lat: float, season: str,
                  sky: Tuple[float, float] = (EARTH_TILT_DEG, EARTH_DAY_HOURS),
                  sunlit: bool = False) -> float:
    """The hours of a travelling day: the mode's own, fewer when daylight is
    short (two hours kept for making and breaking camp); the mode's own
    always where the sun never sets (``sunlit``, :func:`always_day`)."""
    base = float(MODES[mode]["hours_per_day"])
    if season == "annual" or sunlit:
        return base
    return round(max(3.0, min(base, daylight_hours(lat, season, *sky) - 2.0)), 2)


def _season_fields(held: Mapping[str, Any], season: str) -> Dict[str, np.ndarray]:
    g = held["g"]
    name = "temp_annual" if season == "annual" else f"season_{season}_temperature"
    temperature = np.asarray(g.fields.get(name, g.fields["temp_annual"]), dtype=np.float64)
    return {"snow": temperature < SNOW_C,
            "mud": season in ("spring", "autumn")}


def _press(mode: str, profile: str) -> Tuple[float, float, float, float]:
    """A route option's pace against the mode's own, on open ground, a
    track, a road and a main road."""
    return PROFILES[profile].get("press", {}).get(mode, (1.0, 1.0, 1.0, 1.0))


def land_speeds(held: Mapping[str, Any], mode: str, season: str,
                profile: str = "balanced") -> np.ndarray:
    """Each working cell's pace for an overland mode (km/h, 0 impassable)
    before slope: by road rank, or the open ground's going; at a river by
    its crossing."""
    g = held["g"]
    spec = MODES[mode]
    speeds = spec["speeds"]
    roads = held["roads"]
    season_at = _season_fields(held, season)
    by_rank = np.array([speeds["open"], speeds["track"], speeds["road"], speeds["main_road"]])
    if profile != "balanced":
        by_rank = by_rank * np.array(_press(mode, profile))
    pace = by_rank[roads]
    off = roads == 0
    pace = np.where(off, pace * held["terrain"], pace)
    # Snow and mud: the open ground and the tracks suffer, made roads less.
    snow = season_at["snow"]
    soft = np.where(off | (roads == 1), 0.65, 0.88)
    pace = np.where(snow, pace * soft, pace)
    if season_at["mud"]:
        pace = pace * np.where(off | (roads == 1), 0.6 if mode == "cart" else 0.82, 0.95)
    passable = g.dry & g.inside
    river = held["river"]
    kinds = held["crossing"]
    crossing = np.select([kinds == 1, kinds == 2, kinds == 3], [pace, FORD_KMH, FERRY_KMH], 0.0)
    fordable = river & (kinds == 0) & (g.river_width_m <= spec["ford_m"])
    pace = np.where(river, np.where(kinds > 0, crossing, np.where(fordable, OPEN_FORD_KMH, 0.0)),
                    pace)
    return np.where(passable, pace, 0.0)


def _wait_on_entering(held: Mapping[str, Any]) -> np.ndarray:
    """Hours spent at the water's edge before a river cell: a ferry's wait,
    finding a ford."""
    kinds = held["crossing"]
    river = held["river"]
    wait = np.select([kinds == 2, kinds == 3], [ROAD_FORD_WAIT_H, FERRY_WAIT_H], 0.0)
    return np.where(river & (kinds == 0), OPEN_FORD_WAIT_H, wait)


def _near_places(held: Mapping[str, Any], classes: Sequence[str], reach_km: float) -> np.ndarray:
    """Working cells within ``reach_km`` of a place of these classes."""
    import cv2
    g = held["g"]
    mask = np.zeros((g.h, g.w), dtype=np.uint8)
    radius = max(1, int(round(reach_km / g.cell_km)))
    for place in held["record"].get("places") or []:
        if place.get("class") in classes:
            r, c = _cell(place)
            cv2.circle(mask, (c, r), radius, 1, thickness=-1)
    return mask.astype(bool)


def route_weights(held: Mapping[str, Any], profile: str) -> Optional[np.ndarray]:
    """Each working cell's weight on an hour spent there for a route option
    (:data:`PROFILES`), or None for the options that take the quickest way."""
    spec = PROFILES[profile]
    by_rank = spec.get("weights")
    if not by_rank:
        return None
    roads = held["roads"]
    weight = np.array(by_rank, dtype=np.float64)[roads]
    off = roads == 0
    if spec.get("wild"):
        # Forest, stony and wet ground (``terrain`` down to 0.25) count
        # up to ``1 + wild`` times open grass.
        wildness = (1.0 - held["terrain"]) / 0.75
        weight = np.where(off, weight * (1.0 + spec["wild"] * wildness), weight)
    if spec.get("open_ford"):
        weight = np.where(held["river"] & (held["crossing"] == 0), weight * spec["open_ford"], weight)
    towns = spec.get("towns")
    if towns:
        weight = np.where(_near_places(held, towns["classes"], towns["km"]),
                          weight * towns["weight"], weight)
    return weight


STEPS8 = ((-1, 0), (1, 0), (0, -1), (0, 1), (-1, -1), (-1, 1), (1, -1), (1, 1))


def search(held: Mapping[str, Any], mode: str, start: Tuple[int, int], goal: Tuple[int, int],
           *, season: str = "annual", profile: str = "balanced") -> Tuple[List[int], float]:
    """The path a route option takes between two working cells for a mode,
    and its hours.

    Overland, an edge's time is its length at the mean pace of its two cells
    times Tobler's share for its gradient, plus the wait at a river's edge;
    no diagonal step passes a river or impassable ground at its corner. On
    a river the current decides the pace (downhill is downstream); at sea
    the pace is the ship's. Balanced and Fastest take the quickest way;
    Safer and Trade road the way whose hours, weighted by where they are
    spent (:func:`route_weights`), are fewest.
    """
    g = held["g"]
    h, w = g.h, g.w
    km = g.cell_km
    spec = MODES[mode]
    kind = spec["kind"]
    z = g.elevation.ravel().tolist()
    weights = None
    steep = None
    least = 1.0
    if kind == "land":
        pace = land_speeds(held, mode, season, profile).ravel().tolist()
        wait = _wait_on_entering(held).ravel().tolist()
        river = held["river"].ravel().tolist()
        on_road = (held["roads"] > 0).ravel().tolist()
        k = float(spec["slope"])
        limit = float(spec["max_slope"])
        fastest = max(spec["speeds"].values()) * max(_press(mode, profile)) * tobler(-0.05, k)
        weighted = route_weights(held, profile)
        if weighted is not None:
            least = float(weighted.min())
            weights = weighted.ravel().tolist()
            steep = PROFILES[profile].get("steep")
    elif kind == "river":
        water = held["navigable"].ravel().tolist()
        fastest = float(spec["downstream"])
    else:
        water = held["g"].sea.ravel().tolist()
        fastest = float(spec["speed"])
    source = start[0] * w + start[1]
    target = goal[0] * w + goal[1]
    gr, gc = goal
    # The estimate never counts an hour for less than the lightest weight.
    per_km = least / fastest

    def estimate(r, c):
        return math.hypot(r - gr, c - gc) * km * per_km

    # ``best`` is the weighted cost of reaching a cell, ``taken`` its hours
    # (the same when the option takes the quickest way).
    best = {source: 0.0}
    taken = {source: 0.0}
    parent = {source: -1}
    heap = [(estimate(*start), 0.0, source)]
    closed = set()
    diagonal = km * math.sqrt(2.0)
    while heap:
        _f, spent, cell = heapq.heappop(heap)
        if cell in closed:
            continue
        if cell == target:
            path = [cell]
            while parent[path[-1]] >= 0:
                path.append(parent[path[-1]])
            return path[::-1], taken[cell]
        closed.add(cell)
        r, c = divmod(cell, w)
        for dr, dc in STEPS8:
            rr, cc = r + dr, c + dc
            if rr < 0 or rr >= h or cc < 0 or cc >= w:
                continue
            other = rr * w + cc
            if other in closed:
                continue
            step = diagonal if dr and dc else km
            if kind == "land":
                if pace[other] <= 0.0:
                    continue
                if dr and dc:
                    a, b = r * w + cc, rr * w + c
                    if pace[a] <= 0.0 or pace[b] <= 0.0 or river[a] or river[b]:
                        continue
                slope = (z[other] - z[cell]) / (step * 1000.0)
                steepest = limit * (2.0 if on_road[cell] and on_road[other] else 1.0)
                if abs(slope) > steepest and not (river[cell] or river[other]):
                    continue
                share = tobler(max(-steepest, min(steepest, slope)), k)
                hours = step * 0.5 * (1.0 / pace[cell] + 1.0 / pace[other]) / share
                if river[other] and not river[cell]:
                    hours += wait[other]
                if weights is not None:
                    weight = 0.5 * (weights[cell] + weights[other])
                    if steep is not None and abs(slope) > steep[0]:
                        weight *= 1.0 + steep[1] * (abs(slope) - steep[0])
                    cost = hours * weight
            else:
                if not water[other]:
                    continue
                if kind == "river":
                    drop = z[other] - z[cell]
                    speed = (spec["downstream"] if drop < -0.5 else spec["upstream"] if drop > 0.5
                             else spec["still"])
                else:
                    speed = spec["speed"]
                hours = step / speed
            value = spent + (cost if weights is not None else hours)
            if value < best.get(other, math.inf):
                best[other] = value
                taken[other] = taken[cell] + hours
                parent[other] = cell
                heapq.heappush(heap, (value + estimate(rr, cc), value, other))
    raise RegionRouteUnavailable(_unreachable(mode))


def _unreachable(mode: str) -> Text:
    if mode == "boat":
        return Text("No river or lake joins these two places by boat")
    if mode == "ship":
        return Text("No sea lane joins these harbours")
    if mode == "cart":
        return Text("A cart cannot reach that place: the way is too steep or crosses a broad river "
                    "with no road over it")
    return Text("No way over the ground joins these places: a broad river or the sea lies between "
                "them with no road across")


# ---------------------------------------------------------------------------
# A journey
# ---------------------------------------------------------------------------

def _path_km(g, path: Sequence[int]) -> float:
    total = 0.0
    for a, b in zip(path[:-1], path[1:]):
        ar, ac = divmod(a, g.w)
        br, bc = divmod(b, g.w)
        total += g.cell_km * (math.sqrt(2.0) if ar != br and ac != bc else 1.0)
    return total


def _geometry(g, path: Sequence[int]) -> Dict[str, Any]:
    from .region_peoples import _simplify
    cells = _simplify([divmod(int(cell), g.w) for cell in path], tolerance=0.45)
    coordinates = []
    fractions = []
    for r, c in cells:
        lat, lon = g.latlon(r, c)
        coordinates.append([lon, lat])
        fractions.append(g.fraction(r, c))
    return {"type": "LineString", "coordinates": coordinates, "fractions": fractions}


def _leg(held, mode: str, path: Sequence[int], hours: float, season: str, lat: float,
         *, start: Optional[str] = None, end: Optional[str] = None) -> Dict[str, Any]:
    g = held["g"]
    day = hours_per_day(mode, lat, season, held["sky"], held.get("always_day", False))
    return {"mode": mode, "mode_label": MODES[mode]["label"], "kind": MODES[mode]["kind"],
            "from": start, "to": end,
            "distance_km": round(_path_km(g, path), 2), "travel_hours": round(hours, 2),
            "hours_per_day": day, "travel_days": round(hours / day, 2),
            "path": list(path)}


def _crossings(held, path: Sequence[int]) -> List[Dict[str, Any]]:
    """Each river the path crosses on land, once per run of river cells, by
    the crossing it takes there."""
    g = held["g"]
    river = held["river"].ravel()
    kinds = held["crossing"].ravel()
    width = g.river_width_m.ravel()
    names = {0: "ford", 1: "bridge", 2: "ford", 3: "ferry"}
    out, run = [], []
    for cell in list(path) + [-1]:
        if cell >= 0 and river[cell]:
            run.append(cell)
            continue
        if run:
            widest = max(run, key=lambda q: (width[q], q))
            r, c = divmod(int(widest), g.w)
            lat, lon = g.latlon(r, c)
            out.append({"kind": names[int(kinds[widest])], "on_road": bool(kinds[widest]),
                        "river_width_m": round(float(width[widest]), 1),
                        "at": g.fraction(r, c), "lat": lat, "lon": lon})
            run = []
    return out


def _road_shares(held, path: Sequence[int], steps: Optional[Sequence[float]] = None) -> List[Dict[str, Any]]:
    """Which roads a path runs on, by share; ``steps`` is each step's km
    where that is not from cell to cell (a drawn line)."""
    g = held["g"]
    roads = held["roads"].ravel()
    lengths: Dict[str, float] = {}
    for i, (a, b) in enumerate(zip(path[:-1], path[1:])):
        ar, ac = divmod(a, g.w)
        br, bc = divmod(b, g.w)
        step = (float(steps[i]) if steps is not None else
                g.cell_km * (math.sqrt(2.0) if ar != br and ac != bc else 1.0))
        rank = min(int(roads[a]), int(roads[b]))
        key = ROAD_RANKS[rank - 1] if rank else "open"
        lengths[key] = lengths.get(key, 0.0) + step
    total = sum(lengths.values()) or 1.0
    return [{"kind": key, "label": ROAD_LABELS[key], "share": round(value / total, 3),
             "distance_km": round(value, 2)}
            for key, value in sorted(lengths.items(), key=lambda kv: -kv[1])]


def _profile(held, path: Sequence[int], steps: Optional[Sequence[float]] = None) -> Dict[str, Any]:
    g = held["g"]
    z = g.elevation.ravel()
    heights = [float(max(z[cell], 0.0)) for cell in path]
    ascent = sum(max(0.0, b - a) for a, b in zip(heights[:-1], heights[1:]))
    descent = sum(max(0.0, a - b) for a, b in zip(heights[:-1], heights[1:]))
    every = max(1, len(path) // 80)
    samples, along = [], 0.0
    for i, cell in enumerate(path):
        if i:
            along += float(steps[i - 1]) if steps is not None else _path_km(g, path[i - 1:i + 1])
        if i % every == 0 or i == len(path) - 1:
            samples.append({"distance_km": round(along, 2), "elevation_m": round(heights[i], 0)})
    return {"ascent_m": round(ascent), "descent_m": round(descent),
            "highest_m": round(max(heights)), "lowest_m": round(min(heights)),
            "samples": samples}


def _cell(place: Mapping[str, Any]) -> Tuple[int, int]:
    r, c = place["work_cell"]
    return int(r), int(c)


def _shore(held, water_cell: Tuple[int, int], toward: Tuple[int, int]) -> Optional[Tuple[int, int]]:
    """The dry cell beside a water cell nearest a place: where a boat is
    boarded."""
    g = held["g"]
    passable = g.dry & g.inside & ~held["river"]
    r, c = water_cell
    best = None
    for dr in (-1, 0, 1):
        for dc in (-1, 0, 1):
            rr, cc = r + dr, c + dc
            if 0 <= rr < g.h and 0 <= cc < g.w and passable[rr, cc]:
                d = math.hypot(rr - toward[0], cc - toward[1])
                if best is None or d < best[0]:
                    best = (d, (rr, cc))
    return best[1] if best else None


def _approach(held, place, water_mask: np.ndarray, reach_km: float, season: str,
              profile: str = "balanced"):
    """A walk from a place to the water nearest it: the water cell, the walk's
    path and hours. None when no water is within reach."""
    g = held["g"]
    water = _nearest(water_mask, _cell(place), reach_km / g.cell_km)
    if water is None:
        return None
    shore = _shore(held, water, _cell(place))
    if shore is None:
        return None
    if shore == _cell(place):
        return water, [shore[0] * g.w + shore[1]], 0.0
    path, hours = search(held, APPROACH, _cell(place), shore, season=season, profile=profile)
    # The step from the shore onto the water at the walker's pace.
    hours += g.cell_km / MODES[APPROACH]["speeds"]["open"]
    return water, path, hours


def _by_water(held, mode: str, start, end, season: str, profile: str = "balanced"):
    """A boat or ship journey door to door: walk to the water, the passage,
    walk from the water, the walks by the route option. Returns the legs."""
    g = held["g"]
    lat = float(start["lat"])
    if mode == "boat":
        first = _approach(held, start, held["navigable"], LANDING_KM, season, profile)
        last = _approach(held, end, held["navigable"], LANDING_KM, season, profile)
        if first is None or last is None:
            raise RegionTravelError(Text("A river boat needs a navigable river or a lake beside both places"))
        parts = held["water_parts"]
        if parts[first[0]] != parts[last[0]]:
            raise RegionRouteUnavailable(_unreachable("boat"))
        pairs = [(first, last)]
    else:
        ports = [p for p in held["record"]["places"] if p.get("port")]

        def harbours(place):
            if place.get("port"):
                return [place]
            here = _cell(place)
            ranked = sorted(ports, key=lambda p: (math.hypot(_cell(p)[0] - here[0],
                                                             _cell(p)[1] - here[1]), p["id"]))
            return ranked[:HARBOUR_CHOICES]

        pairs = []
        for a in harbours(start):
            for b in harbours(end):
                if a["id"] == b["id"]:
                    continue
                pairs.append((a, b))
        if not pairs:
            raise RegionTravelError(Text("These places share their nearest harbour; go overland"))
    best = None
    for a, b in pairs:
        try:
            if mode == "boat":
                (wa, walk_a, hours_a), (wb, walk_b, hours_b) = a, b
                walk_a_from, walk_b_to = start, end
            else:
                walk_a = walk_b = None
                hours_a = hours_b = 0.0
                if a["id"] != start["id"]:
                    walk_a, hours_a = search(held, APPROACH, _cell(start), _cell(a), season=season,
                                             profile=profile)
                if b["id"] != end["id"]:
                    walk_b, hours_b = search(held, APPROACH, _cell(b), _cell(end), season=season,
                                             profile=profile)
                quay_a = _nearest(g.sea, _cell(a), QUAY_KM / g.cell_km)
                quay_b = _nearest(g.sea, _cell(b), QUAY_KM / g.cell_km)
                if quay_a is None or quay_b is None or held["sea_parts"][quay_a] != held["sea_parts"][quay_b]:
                    continue
                wa, wb = quay_a, quay_b
                walk_a_from, walk_b_to = a, b
            passage, sail = search(held, mode, wa, wb, season=season)
        except RegionTravelError:
            continue
        total = hours_a + sail + hours_b
        if best is None or total < best[0]:
            best = (total, (walk_a, hours_a), (passage, sail), (walk_b, hours_b), walk_a_from, walk_b_to)
    if best is None:
        raise RegionRouteUnavailable(_unreachable(mode))
    _total, (walk_a, hours_a), (passage, sail), (walk_b, hours_b), via_a, via_b = best
    legs = []
    if walk_a and len(walk_a) > 1:
        legs.append(_leg(held, APPROACH, walk_a, hours_a, season, lat, start=start["name"],
                         end=None if mode == "boat" else via_a["name"]))
    legs.append(_leg(held, mode, passage, sail, season, lat,
                     start=None if mode == "boat" else via_a["name"],
                     end=None if mode == "boat" else via_b["name"]))
    if walk_b and len(walk_b) > 1:
        legs.append(_leg(held, APPROACH, walk_b, hours_b, season, lat,
                         start=None if mode == "boat" else via_b["name"], end=end["name"]))
    return legs


def solve(world_dir: str, start_id: str, end_id: str, mode: str = "foot",
          season: str = "annual", party_size: int = 4, profile: str = "balanced",
          **_ignored) -> Dict[str, Any]:
    """A journey between two of a region world's places by a route option
    (:data:`PROFILES`)."""
    if mode not in MODES:
        raise RegionTravelError(Text("Unknown travel mode for a region"))
    if season not in SEASONS:
        raise RegionTravelError(Text("Unknown travel season"))
    if profile not in PROFILES:
        raise RegionTravelError(Text("Unknown route option"))
    if start_id == end_id:
        raise RegionTravelError(Text("Choose two different places"))
    sides = [str(place).startswith(BACK_PREFIX) for place in (start_id, end_id)]
    if sides[0] != sides[1]:
        return solve_across(world_dir, start_id, end_id, mode, season, party_size, profile)
    # Between two places on the back, on the back's own ground.
    face, prefix = ("back", BACK_PREFIX) if sides[0] else ("front", "")
    start_id, end_id = str(start_id)[len(prefix):], str(end_id)[len(prefix):]
    rid, level = face_region(world_dir, face)
    held = ground(world_dir, rid, level)
    g = held["g"]
    places = held["places"]
    if start_id not in places or end_id not in places:
        raise RegionTravelError(Text("Unknown route endpoint"))
    start, end = places[start_id], places[end_id]
    lat = float(start["lat"])
    if MODES[mode]["kind"] == "land":
        path, hours = search(held, mode, _cell(start), _cell(end), season=season, profile=profile)
        legs = [_leg(held, mode, path, hours, season, lat, start=start["name"], end=end["name"])]
    else:
        legs = _by_water(held, mode, start, end, season, profile)
    full: List[int] = []
    for leg in legs:
        full.extend(leg["path"] if not full else leg["path"][1:] if leg["path"][0] == full[-1]
                    else leg["path"])
    land_cells = [cell for leg in legs if leg["kind"] == "land" for cell in leg["path"]]
    hours = sum(leg["travel_hours"] for leg in legs)
    days = sum(leg["travel_days"] for leg in legs)
    distance = sum(leg["distance_km"] for leg in legs)
    (sr, sc), (er, ec) = _cell(start), _cell(end)
    straight = math.hypot(sr - er, sc - ec) * g.cell_km
    crossings = []
    for leg in legs:
        if leg["kind"] == "land":
            crossings.extend(_crossings(held, leg["path"]))
    counts = {kind: sum(1 for x in crossings if x["kind"] == kind)
              for kind in ("bridge", "ford", "ferry")}
    shares = _road_shares(held, land_cells) if len(land_cells) > 1 else []
    on_road = sum(row["share"] for row in shares if row["kind"] != "open")
    for leg in legs:
        leg["route"] = _geometry(g, leg.pop("path"))
    tier = {"capital": "Capital", "city": "City", "town": "Town", "village": "Village",
            "hamlet": "Hamlet", "castle": "Castle"}

    def endpoint(p):
        return {"id": prefix + p["id"], "name": p["name"], "tier": tier.get(p["class"], p["class"]),
                "class": p["class"], "lat": p["lat"], "lon": p["lon"], "at": p["at"],
                "port": bool(p.get("port"))}

    water = MODES[mode]["kind"] != "land"
    grid_note = Text("Solved on the region's own {width}×{height} ground of {size} m cells, "
                     "on its roads and tracks. Times are estimates.",
                     width=g.w, height=g.h, size=Figure(g.cell_km * 1000, ".0f"))
    return {
        "scope": "region", "region": rid, "level": level, **({"face": face} if prefix else {}),
        "start": endpoint(start), "end": endpoint(end),
        "mode": mode, "mode_label": MODES[mode]["label"],
        "season": season, "season_label": SEASONS[season],
        "profile": profile, "profile_label": PROFILES[profile]["label"],
        "profile_description": PROFILES[profile]["description"],
        "party_size": max(1, min(50, int(party_size or 4))),
        "year": None, "history_branch": "canon",
        "distance_km": round(distance, 2), "straight_km": round(straight, 2),
        "travel_hours": round(hours, 2), "travel_days": round(days, 2),
        "hours_per_day": hours_per_day(mode, lat, season, held["sky"],
                                       held.get("always_day", False)),
        "crossings": crossings, "crossing_counts": counts,
        "river_crossings": len(crossings),
        "road_share": round(on_road, 3) if shares else None,
        "route_kinds": [row for row in shares if row["kind"] != "open"],
        "ground_kinds": shares,
        "elevation_profile": _profile(held, land_cells) if len(land_cells) > 1 else None,
        "legs": legs,
        "door_to_door": ({"legs": legs, "distance_km": round(distance, 2),
                          "travel_hours": round(hours, 2), "travel_days": round(days, 2)}
                         if water and len(legs) > 1 else None),
        "route": _geometry(g, full),
        "journal": [], "alternatives": [], "hazards": [],
        "grid_note": grid_note,
        "i18n": {"grid_note": grid_note.message()},
    }


# ---------------------------------------------------------------------------
# Over the Edge of a two-sided disc
# ---------------------------------------------------------------------------

#: A place on a two-sided disc's back is named with this before its id.
BACK_PREFIX = "back:"
#: Working a ship over the Edge, from one face's rim sea to the other's:
#: hours lost to the falls or the ice on top of the sailing.
EDGE_CROSSING_HOURS = 24.0


def _back_face(world_dir: str) -> Optional[Dict[str, Any]]:
    """A two-sided disc's record with its back's region, or None."""
    from .disc_worlds import disc_of, two_sided
    disc = disc_of(world_dir)
    if not two_sided(disc) or not disc.get("back_region"):
        return None
    return {**disc, "region": str(disc["back_region"]), "front": str(disc["region"])}


def _rim_cells(held, disc: Mapping[str, Any]) -> Dict[int, Tuple[int, int]]:
    """The open-water cells at the rim, by whole longitude (every second degree)."""
    g = held["g"]
    side = -1.0 if held["back_face"] else 1.0
    cells = {}
    for lon in range(-180, 180, 2):
        cell = g.cell_of(side * (90.0 - float(disc["rim_deg"])), float(lon))
        cell = cell and _nearest(g.sea, cell, 2)
        if cell is not None:
            cells[lon] = cell
    return cells


#: How far up an inlet or a river mouth a port may stand from the open sea:
#: the working ground closes water narrower than its own cells.
INLET_KM = 20.0


def _quay(held, port: Mapping[str, Any], disc: Mapping[str, Any]) -> Optional[Tuple[int, int]]:
    """Where a port meets the sea that reaches the rim; None for a port on
    a sea shut in by land."""
    parts = held["sea_parts"]
    rim = {int(parts[cell]) for cell in _rim_cells(held, disc).values()}
    return _nearest(np.isin(parts, sorted(rim)), _cell(port), INLET_KM / held["g"].cell_km)


def _ranked_harbours(held, place: Mapping[str, Any], disc: Mapping[str, Any]):
    """The harbours a journey over the Edge may take ship at from ``place``,
    nearest first by plane km: itself alone if it is a port on water that
    reaches the rim, else every port on such water."""
    from .disc_worlds import plane_km

    if place.get("port") and _quay(held, place, disc):
        return [place]
    x0, y0 = plane_km(disc, float(place["lat"]), float(place["lon"]))
    ranked = sorted((p for p in held["record"]["places"] if p.get("port")),
                    key=lambda p: math.hypot(*(np.subtract(
                        plane_km(disc, float(p["lat"]), float(p["lon"])), (x0, y0)))))
    return [p for p in ranked if _quay(held, p, disc)]


def _harbour(held, place: Mapping[str, Any], disc: Mapping[str, Any]):
    """The harbour a journey over the Edge takes ship at from ``place``:
    itself if it is a port on water that reaches the rim, else the nearest
    such port, by plane km."""
    ranked = _ranked_harbours(held, place, disc)
    return ranked[0] if ranked else None


def _overland_label(held, mode: str, start: Tuple[int, int], season: str,
                    profile: str) -> Tuple[np.ndarray, int]:
    """The connected passable ground from ``start``, labelled as one part:
    eight-connected cells a land journey may stand on. Slope can still keep
    :func:`search` from a cell this marks, so a harbour here is tried and
    the next nearest taken if the walk fails."""
    import cv2
    pace = land_speeds(held, mode, season, profile)
    labels = cv2.connectedComponents((pace > 0.0).astype(np.uint8), connectivity=8)[1]
    return labels, int(labels[start])


#: The sea is weighed at about this many cells across to choose where a ship
#: goes over the Edge; the way itself is then found on the working ground.
CROSSING_CELLS = 250


def _sea_cells_from(held, quay: Tuple[int, int], disc: Mapping[str, Any]) -> Dict[int, float]:
    """The sailing km from a quay to the rim at each of its longitudes,
    round the land, on a coarser sea."""
    g = held["g"]
    k = max(1, math.ceil(max(g.h, g.w) / CROSSING_CELLS))
    h, w = math.ceil(g.h / k), math.ceil(g.w / k)
    part = held["sea_parts"] == held["sea_parts"][quay]
    padded = np.zeros((h * k, w * k), dtype=bool)
    padded[:g.h, :g.w] = part & g.sea
    water = padded.reshape(h, k, w, k).any(axis=(1, 3))
    done: Dict[Tuple[int, int], float] = {}
    heap = [(0.0, (quay[0] // k, quay[1] // k))]
    while heap:
        km, cell = heapq.heappop(heap)
        if cell in done:
            continue
        done[cell] = km
        for dr, dc in STEPS8:
            r, c = cell[0] + dr, cell[1] + dc
            if 0 <= r < h and 0 <= c < w and water[r, c] and (r, c) not in done:
                heapq.heappush(heap, (km + k * g.cell_km * math.hypot(dr, dc), (r, c)))
    return {lon: done[r // k, c // k] for lon, (r, c) in _rim_cells(held, disc).items()
            if part[r, c] and (r // k, c // k) in done}


def edge_km(disc: Mapping[str, Any]) -> float:
    """The band between the rims, the disc's thickness: its globe's arc there."""
    return math.radians(180.0 - 2.0 * float(disc["rim_deg"])) * float(disc["globe_radius_km"])


def sail_over(disc: Mapping[str, Any], sides: Sequence[Mapping[str, Any]],
              harbours: Sequence[Mapping[str, Any]]) -> Dict[str, Any]:
    """The sea way between harbours on opposite faces: round the land out to
    the rim, over the Edge at the longitude that makes the whole way shortest,
    and in round the land of the other face. ``coordinates`` are [longitude,
    latitude] points on the disc's globe (the front north of its equator, the
    back south of it)."""
    quays = [_quay(side, port, disc) for side, port in zip(sides, harbours)]
    out, home = (_sea_cells_from(side, quay, disc) for side, quay in zip(sides, quays))
    both = sorted(set(out) & set(home))
    if not both:
        raise RegionRouteUnavailable(_unreachable("ship"))
    lon = min(both, key=lambda at: (out[at] + home[at], at))
    ways = []
    for side, port, quay in zip(sides, harbours, quays):
        path, _hours = search(side, "ship", quay, _rim_cells(side, disc)[lon])
        inlet = math.dist(_cell(port), quay) * side["g"].cell_km
        ways.append((inlet + _path_km(side["g"], path), _geometry(side["g"], path)["coordinates"]))
    rim = 90.0 - float(disc["rim_deg"])
    facing = -1.0 if sides[0]["back_face"] else 1.0
    ends = [[float(port["lon"]), float(port["lat"])] for port in harbours]
    coordinates = [ends[0], *ways[0][1], [float(lon), facing * rim],
                   [float(lon), -facing * rim], *reversed(ways[1][1]), ends[1]]
    return {"out_km": round(ways[0][0], 1), "edge_km": round(edge_km(disc), 1),
            "in_km": round(ways[1][0], 1), "lon": float(lon),
            "coordinates": [p for k, p in enumerate(coordinates) if not k or p != coordinates[k - 1]]}


def _whole_way(legs: Sequence[Mapping[str, Any]], sea: Sequence[Sequence[float]]) -> Dict[str, Any]:
    """A journey over the Edge from door to door, both faces and the sea
    between, with the share of its days each leg takes (world/weather_route.py
    reads the weather by them: a day's walk is a short way and a day's sail a
    long one)."""
    days = sum(leg["travel_days"] for leg in legs)
    coordinates: List[List[float]] = []
    stages = []
    for leg in legs:
        points = [list(p) for p in (leg["route"]["coordinates"] if leg["route"] else sea)]
        before = len(coordinates)
        coordinates.extend(points[1:] if coordinates and coordinates[-1] == points[0] else points)
        if len(coordinates) > max(before, 1) and leg["travel_days"] > 0:
            stages.append({"last": len(coordinates) - 1, "share": leg["travel_days"] / days,
                           "sea": leg["kind"] == "sea"})
        elif stages:
            stages[-1]["last"] = len(coordinates) - 1
    total = sum(row["share"] for row in stages)
    for row in stages:
        row["share"] = round(row["share"] / total, 6)
    return {"type": "LineString", "coordinates": coordinates, "stages": stages}


def solve_across(world_dir: str, start_id: str, end_id: str, mode: str = "foot",
                 season: str = "annual", party_size: int = 4,
                 profile: str = "balanced") -> Dict[str, Any]:
    """A journey between places on a two-sided disc's faces
    (world/disc_faces.py): over land to the nearest harbour on the first
    face that can be reached over the ground, by sea out to the rim and
    over the Edge, which costs :data:`EDGE_CROSSING_HOURS` more, then to a
    harbour on the other face and over land again. Places on the same face
    are routed on that face alone. Where the author made the faces' peoples
    unaware of each other the way is still planned, with a warning that it
    is unknown country."""
    back = _back_face(world_dir)
    if back is None:
        raise RegionTravelError(Text("Unknown route endpoint"))
    level = home_region(world_dir)[1]
    faces = []
    for place_id in (start_id, end_id):
        on_back = str(place_id).startswith(BACK_PREFIX)
        rid = back["region"] if on_back else back["front"]
        held = ground(world_dir, rid, level)
        own = str(place_id)[len(BACK_PREFIX):] if on_back else str(place_id)
        if own not in held["places"]:
            raise RegionTravelError(Text("Unknown route endpoint"))
        held = {**held, "back_face": on_back}
        faces.append({"held": held, "place": held["places"][own],
                      "face": "back" if on_back else "front"})
    if faces[0]["face"] == faces[1]["face"]:
        raise RegionTravelError(Text("Choose places on the two faces to cross the Edge, "
                                     "or two places on one face"))
    land = mode if MODES[mode]["kind"] == "land" else APPROACH
    legs: List[Dict[str, Any]] = []
    harbours = []
    for k, side in enumerate(faces):
        ranked = _ranked_harbours(side["held"], side["place"], back)
        if not ranked:
            raise RegionRouteUnavailable(
                Text("No harbour on the back of the disc to sail over the Edge from")
                if side["face"] == "back" else
                Text("No harbour on the front of the disc to sail over the Edge from"))
        port = None
        found = None
        labels = None
        label = 0
        for candidate in ranked:
            if candidate["id"] == side["place"]["id"]:
                port = candidate
                break
            if labels is None:
                labels, label = _overland_label(side["held"], land, _cell(side["place"]),
                                                season, profile)
            cell = _cell(candidate)
            if label == 0 or int(labels[cell]) != label:
                continue
            ends = (side["place"], candidate) if k == 0 else (candidate, side["place"])
            try:
                path, hours = search(side["held"], land, _cell(ends[0]), _cell(ends[1]),
                                     season=season, profile=profile)
            except RegionRouteUnavailable:
                continue
            port = candidate
            found = (path, hours, ends)
            break
        if port is None:
            raise RegionRouteUnavailable(_unreachable(land))
        harbours.append(port)
        if found is None:
            continue
        path, hours, ends = found
        leg = _leg(side["held"], land, path, hours, season, float(ends[0]["lat"]),
                   start=ends[0]["name"], end=ends[1]["name"])
        leg["route"] = _geometry(side["held"]["g"], leg.pop("path"))
        leg["face"] = side["face"]
        legs.append(leg)
    sea = sail_over(back, [side["held"] for side in faces], harbours)
    sea_way = sea.pop("coordinates")
    sea_km = sea["out_km"] + sea["edge_km"] + sea["in_km"]
    ship = MODES["ship"]
    sail_hours = sea_km / ship["speed"] + EDGE_CROSSING_HOURS
    sea_leg = {"mode": "ship", "mode_label": ship["label"], "kind": "sea",
               "from": harbours[0]["name"], "to": harbours[1]["name"],
               "distance_km": round(sea_km, 2), "travel_hours": round(sail_hours, 2),
               "hours_per_day": ship["hours_per_day"],
               "travel_days": round(sail_hours / ship["hours_per_day"], 2),
               "edge": dict(sea, crossing_hours=EDGE_CROSSING_HOURS), "face": "edge",
               "route": None}
    # The sea leg sits between the first face's land leg and the other's.
    first = [leg for leg in legs if leg["face"] == faces[0]["face"]]
    legs = first + [sea_leg] + [leg for leg in legs if leg["face"] != faces[0]["face"]]
    hours = sum(leg["travel_hours"] for leg in legs)
    days = sum(leg["travel_days"] for leg in legs)
    distance = sum(leg["distance_km"] for leg in legs)
    notes = [Text("This journey crosses the Edge: by sea out to the rim, over the Edge to the "
                  "other face ({edge} km of it, a day's hard work for the ship) and in to the "
                  "far harbour.", edge=Figure(sea["edge_km"], ",.0f"))]
    if back.get("unaware"):
        notes.append(Text("Unknown country: the peoples of the two faces do not know each other "
                          "exists. No chart, road or harbour-master on the far face expects you."))
    note = Joined(notes, " ")

    def endpoint(side):
        p = side["place"]
        return {"id": (BACK_PREFIX if side["face"] == "back" else "") + p["id"],
                "name": p["name"], "class": p["class"], "lat": p["lat"], "lon": p["lon"],
                "at": p["at"], "port": bool(p.get("port")), "face": side["face"]}

    # Each side's map draws the leg on it; the whole way is what the
    # journey's weather is read along and what a campaign keeps.
    route = _whole_way(legs, sea_way)
    return {
        "scope": "region", "region": back["front"], "level": level, "across_edge": True,
        "start": endpoint(faces[0]), "end": endpoint(faces[1]),
        "mode": mode, "mode_label": MODES[mode]["label"],
        "season": season, "season_label": SEASONS[season],
        "profile": profile, "profile_label": PROFILES[profile]["label"],
        "profile_description": PROFILES[profile]["description"],
        "party_size": max(1, min(50, int(party_size or 4))),
        "year": None, "history_branch": "canon",
        # No crow flies through the disc: the way round is the shortest.
        "distance_km": round(distance, 2), "straight_km": round(distance, 2),
        "travel_hours": round(hours, 2), "travel_days": round(days, 2),
        "hours_per_day": ship["hours_per_day"],
        "crossings": [], "crossing_counts": {"bridge": 0, "ford": 0, "ferry": 0},
        "river_crossings": 0, "road_share": None, "route_kinds": [], "ground_kinds": [],
        "elevation_profile": None, "legs": legs,
        "door_to_door": {"legs": legs, "distance_km": round(distance, 2),
                         "travel_hours": round(hours, 2), "travel_days": round(days, 2)},
        "route": route,
        "edge": dict(sea, crossing_hours=EDGE_CROSSING_HOURS),
        "unknown_country": bool(back.get("unaware")),
        "journal": [], "alternatives": [], "hazards": [],
        "grid_note": note,
        "i18n": {"grid_note": note.message()},
    }


# ---------------------------------------------------------------------------
# Weather along a region journey
# ---------------------------------------------------------------------------

#: The calendar's (northern) seasons as they fall south of the equator.
SOUTHERN_SEASONS = {"spring": "autumn", "summer": "winter", "autumn": "spring",
                    "winter": "summer"}

def route_weather(world_dir: str, *, face: str = "front", **options: Any) -> Dict[str, Any]:
    """The planet's year along a region journey (world/weather_route.py),
    read on the region's own ground: whether a day is at sea is the
    region's coast, not the world cell's (a planet cell a region's coast
    lies in may be sea or land whole), and each day's temperature is the
    region's: its warmth there against the planet's at the same place moves
    the planet's day by the difference (a valley's warmth, a fell's cold).
    ``face`` "edge" is a journey over the Edge of a two-sided disc, read on
    each side's own ground."""
    import cv2
    from .weather_route import route_weather as planet_weather, say_dates
    from .weather_year import season_words
    faces = ("front", "back") if face == "edge" else (face,)
    rid, level = face_region(world_dir, faces[0])
    grounds = [ground(world_dir, *face_region(world_dir, side))["g"] for side in faces]

    # By ship a day is at sea off the land; on foot or horse a day on the
    # shore, or a cell off it, is still a day ashore.
    ship = str(options.get("mode") or "ship") == "ship"
    lands = [g.land if ship else cv2.dilate(g.land.astype(np.uint8), np.ones((3, 3), np.uint8)) > 0
             for g in grounds]

    def side_of(lat: float) -> int:
        return 1 if len(grounds) > 1 and lat < 0.0 else 0

    def sea_at(lat: float, lon: float) -> Optional[bool]:
        k = side_of(float(lat))
        cell = grounds[k].cell_of(float(lat), float(lon))
        return None if cell is None else not bool(lands[k][cell])

    result = planet_weather(world_dir, sea_at=sea_at, **options)
    if not result.get("available"):
        return result
    with np.load(os.path.join(world_dir, "world_data.npz"), allow_pickle=False) as data:
        from .region_peoples import _sample_world
        offsets = [np.asarray(g.fields["temp_annual"], dtype=np.float64)
                   - _sample_world(data, "temp_annual", g.lat, g.lon, False) for g in grounds]
    from .disc_worlds import disc_of
    other_half = "back" if disc_of(world_dir) is not None else "southern"
    rows = (result.get("chosen") or {}).get("timeline") or []
    for row in rows:
        k = side_of(float(row["lat"]))
        cell = grounds[k].cell_of(float(row["lat"]), float(row["lon"]))
        if cell is not None:
            shift = float(offsets[k][cell])
            row["temperature_c"] = round(float(row["temperature_c"]) + shift, 1)
            row["region_offset_c"] = round(shift, 1)
        elif face != "edge":
            continue
        # The season as the region's people name it: south of the equator
        # the northern calendar's summer is their winter.
        northern = row.get("northern_season")
        local = SOUTHERN_SEASONS.get(northern, northern) if float(row["lat"]) < 0 else northern
        row["season"] = local
        if northern and local != northern:
            date = row.get("date", "")
            if isinstance(date, Joined) and date.parts:
                # The date's last piece is its season (weather_year.date_label).
                row["date"] = Joined([*date.parts[:-1], season_words(other_half, local, bool(row.get("by_light")))],
                                     date.separator)
            else:
                row["date"] = str(date).replace("northern " + northern, "southern " + local)
    say_dates(result)
    result["region"] = rid
    result["note"] = (result.get("note", "") + " Temperatures are read on the region's own "
                      "ground; the seasons and storms are the planet's.").strip()
    return result
