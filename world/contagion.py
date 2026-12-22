"""A plague, a heresy, the printing press, gunpowder or a rumour let loose in
one town on a Chronicle date, spreading town to town over the saved ground.

The towns are the Journey Lab's (world/travel_inputs.py), each with the
people the build gave it (world/settlement_population.py). They are joined
the way the ground joins them: one search from every town at once over the
carrier's going (world/travel.py ``mode_surface``, searched as the reach map
searches it, world/travel_reach.py) divides the land into each town's
catchment, and two towns whose catchments touch are neighbours, the days
between them the quickest way through the edge where they touch. Ports are
joined the same way over the sea by ship, timed from their quays. So a pass,
a desert or a mountain wall is a long link or none, and a wave crossing a
continent goes town by town along its roads and rivers.

Plagues use the existing SEIR compartments. Rumours use a deterministic
Maki–Thompson approximation: tellers retire after a repeat contact.
Ideas use a neighbourhood adoption threshold. The origin has committed
pioneers; other towns adopt only after the travel-weighted share of adopters
reaches the chosen threshold. Adopters retain the idea. All three models
use the saved routes, travel days and border choices.

It may also be carried along a line the author draws on the journey map
(``way``): a party sets out from the first town the line goes by and brings
it to every town near the line on the day it passes, by the line's own
ground, roads and water (world/travel_drawn.py), whatever borders are shut.
From each of them it spreads as it does from any other town.

Nothing is saved: a run is reckoned again from its settings. Logging it
writes dated events into the Chronicle through the Chronicle's own edit
(world/historical_maps.py ``write_events``), taken back by one Undo.
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import math
import os
import threading
from collections import OrderedDict
from typing import Any, Dict, List, Mapping, Optional, Tuple

import numpy as np

from .travel_settings import APPROACH_WALK, MODES, SEASONS
from .ui_text import Text, say

#: What can spread, with the settings each starts from. ``spread`` is how
#: many others one carrier passes it to in a town where everyone could take
#: it; ``incubation`` and ``contagious`` are days; ``mortality`` is the
#: percent of the sick who die; ``maritime`` multiplies the traffic on a sea
#: link; ``mobility`` is the share of a town's dealings with a neighbour a
#: day's travel away, which ``traffic`` scales; ``seed`` the people who carry
#: it on the first day.
KINDS: Dict[str, Dict[str, Any]] = {
    "plague": {"label": "A plague", "carrier": "caravan", "spread": 2.2, "incubation": 5.0, "contagious": 8.0,
               "mortality": 35.0, "maritime": 1.5, "traffic": 1.0, "horizon": 540, "mobility": 0.03, "seed": 3.0,
               "event_type": "disaster"},
    "heresy": {"label": "A heresy", "carrier": "foot", "spread": 2.5, "incubation": 21.0, "contagious": 90.0,
               "mortality": 0.0, "maritime": 0.8, "traffic": 1.0, "horizon": 1460, "mobility": 0.03, "seed": 5.0,
               "event_type": "other"},
    "printing": {"label": "The printing press", "carrier": "caravan", "spread": 2.6, "incubation": 45.0,
                 "contagious": 180.0, "mortality": 0.0, "maritime": 1.3, "traffic": 1.0, "horizon": 7300,
                 "mobility": 0.02, "seed": 2.0, "event_type": "other"},
    "gunpowder": {"label": "Gunpowder", "carrier": "march", "spread": 2.4, "incubation": 30.0, "contagious": 120.0,
                  "mortality": 0.0, "maritime": 1.0, "traffic": 1.0, "horizon": 3650, "mobility": 0.025,
                  "seed": 2.0, "event_type": "other"},
    "rumour": {"label": "A rumour", "carrier": "courier", "spread": 3.0, "incubation": 0.5, "contagious": 4.0,
               "mortality": 0.0, "maritime": 1.0, "traffic": 1.0, "horizon": 60, "mobility": 0.08, "seed": 3.0,
               "event_type": "politics"},
}
#: The overland ways a thing can travel (world/travel_settings.py MODES).
CARRIERS = ("foot", "horse", "caravan", "courier", "march", "riverboat")
#: When a quarantined realm shuts its borders: from the first day, or once
#: the thing has reached one of its towns.
CLOSINGS = ("start", "arrival")
#: The bounds of every number a run takes: (lowest, highest).
IDEAS = frozenset(("heresy", "printing", "gunpowder"))
LIMITS = {"threshold": (1.0, 100.0), "spread": (0.1, 12.0), "incubation": (0.0, 400.0), "contagious": (0.5, 4000.0),
          "mortality": (0.0, 100.0), "maritime": (0.0, 5.0), "traffic": (0.1, 10.0),
          "horizon": (7, 36500), "strictness": (0.0, 100.0)}

#: The people a place of each tier holds when the build saved none.
TIER_PEOPLE = {"Capital": 12000.0, "City": 6000.0, "Regional centre": 3000.0, "Town": 800.0,
               "Village": 220.0, "Hamlet": 60.0, "Castle": 180.0}
#: Traffic between two towns falls by e for every this many days apart.
DECAY_DAYS = 20.0
#: The most steps a run takes; a longer horizon steps several days at once.
MAX_STEPS = 1500
#: The most frames the scrubber and an animation get.
MAX_FRAMES = 160
#: The most arrival events one Chronicle log writes.
MAX_EVENTS = 60
#: How near a drawn way a town must lie to be brought it, in km, or this many
#: of the world's cells where those are larger.
WAY_KM = 30.0
WAY_CELLS = 1.5
#: Towns in one cell are this many days apart.
SAME_CELL_DAYS = 0.25
#: How far from a port's own cell its quay may be, in cells.
QUAY_CELLS = 3

_STEPS = ((-1, -1), (-1, 0), (-1, 1), (0, -1), (0, 1), (1, -1), (1, 0), (1, 1))


# --- the settings ------------------------------------------------------------

def _number(value: Any, default: float, name: str) -> float:
    low, high = LIMITS[name]
    if value in (None, ""):
        return float(default)
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(Text("{name} must be a number", name=name)) from exc
    if not math.isfinite(number):
        raise ValueError(Text("{name} must be a number", name=name))
    return float(min(max(number, low), high))


def clean_subject(raw: Any) -> str:
    """Optional closer-map subject: ``""`` (whole planet), ``"continent:<N>"``,
    ``"region"`` (region world's home map), or ``"region:<id>:<level>"``."""
    text = str(raw or "").strip()
    if not text:
        return ""
    if text == "region":
        return "region"
    parts = text.split(":")
    if parts[0] == "continent" and len(parts) == 2 and parts[1].isdigit():
        return f"continent:{int(parts[1])}"
    if parts[0] == "region" and len(parts) in (2, 3):
        rid = parts[1].strip()
        level = (parts[2].strip() if len(parts) == 3 else "standard") or "standard"
        if rid and all(c.isalnum() or c in "_-" for c in rid) and all(c.isalnum() or c in "_-" for c in level):
            return f"region:{rid}:{level}"
    return ""


def clean_way(raw: Any) -> str:
    """A drawn way as "lon,lat;lon,lat;…", checked; "" when there is none."""
    from .travel_drawn import drawn_points
    if not raw:
        return ""
    rows = [row.split(",") for row in str(raw).split(";") if row] if isinstance(raw, str) else raw
    return ";".join(f"{lon:.4f},{lat:.4f}" for lon, lat in drawn_points(rows))


def _way_points(way: str) -> List[Tuple[float, float]]:
    return [tuple(float(value) for value in row.split(",")) for row in way.split(";")]


def settings(values: Mapping[str, Any]) -> Dict[str, Any]:
    """A run's settings from the panel's, each checked and kept in bounds;
    what is left out is the kind's own."""
    kind = str(values.get("kind") or "plague")
    if kind not in KINDS:
        raise ValueError(Text("Choose a plague, a heresy, the printing press, gunpowder or a rumour"))
    preset = KINDS[kind]
    origin = str(values.get("origin") or "").strip()
    subject = clean_subject(values.get("subject"))
    way = clean_way(values.get("way"))
    if way and subject:
        raise ValueError(Text("A drawn route carries it over the whole planet's map only"))
    if not origin and not way:
        raise ValueError(Text("Choose the town it starts in"))
    season = str(values.get("season") or "annual")
    if season not in SEASONS:
        raise ValueError(Text("Unknown travel season"))
    carrier = str(values.get("carrier") or preset["carrier"])
    if carrier not in CARRIERS:
        raise ValueError(Text("Unknown travel mode"))
    closing = str(values.get("closing") or "start")
    if closing not in CLOSINGS:
        closing = "start"
    quarantine = values.get("quarantine") or []
    if isinstance(quarantine, str):
        quarantine = quarantine.split("|")
    try:
        year = int(float(values.get("year") if values.get("year") not in (None, "") else 1))
        day = int(float(values.get("day") if values.get("day") not in (None, "") else 1))
    except (TypeError, ValueError) as exc:
        raise ValueError(Text("The starting date must be a year and a day")) from exc
    out = {"kind": kind, "origin": origin, "season": season, "carrier": carrier, "closing": closing,
           "year": max(-10_000_000, min(10_000_000, year)), "day": max(1, day),
           "quarantine": sorted({str(name).strip() for name in quarantine if str(name).strip()})[:200],
           "subject": subject, **({"way": way} if way else {})}
    for name in ("spread", "incubation", "contagious", "mortality", "maritime", "traffic"):
        out[name] = round(_number(values.get(name), preset[name], name), 3)
    if kind in IDEAS:
        out["threshold"] = round(_number(values.get("threshold"), 25.0, "threshold"), 3)
    out["horizon"] = int(round(_number(values.get("horizon"), preset["horizon"], "horizon")))
    out["strictness"] = round(_number(values.get("strictness"), 90.0, "strictness"), 3)
    return out


def run_key(chosen: Mapping[str, Any]) -> str:
    """A short name for one run's settings, the same whenever they are."""
    return hashlib.sha1(json.dumps(dict(chosen), sort_keys=True).encode("utf-8")).hexdigest()[:12]


# --- the network ---------------------------------------------------------------

def _shift(values: np.ndarray, dr: int, dc: int, fill, wraps: bool) -> np.ndarray:
    """``values[r + dr, c + dc]`` at every (r, c); ``fill`` off the grid."""
    h, w = values.shape
    out = np.full(values.shape, fill, dtype=values.dtype)
    into = slice(max(0, -dr), h - max(0, dr))
    taken = slice(max(0, dr), h - max(0, -dr))
    if wraps:
        out[into] = np.roll(values, -dc, axis=1)[taken]
    else:
        cols_into = slice(max(0, -dc), w - max(0, dc))
        cols_taken = slice(max(0, dc), w - max(0, -dc))
        out[into, cols_into] = values[taken, cols_taken]
    return out


def _catchments(days: np.ndarray, seed_cells: np.ndarray, seed_towns: np.ndarray, wraps: bool) -> np.ndarray:
    """Which town each cell is nearest to over the ground, -1 where none
    reaches: each cell looks to its lowest neighbour on the days field, the
    way back to the town it was reached from, followed to its end."""
    h, w = days.shape
    index = np.arange(h * w, dtype=np.int64).reshape(h, w)
    best = days.copy()
    toward = index.copy()
    for dr, dc in _STEPS:
        near = _shift(days, dr, dc, np.inf, wraps)
        lower = near < best
        best = np.where(lower, near, best)
        toward = np.where(lower, _shift(index, dr, dc, -1, wraps), toward)
    toward = toward.ravel()
    for _ in range(int(math.ceil(math.log2(max(h * w, 2)))) + 1):
        onward = toward[toward]
        if np.array_equal(onward, toward):
            break
        toward = onward
    owner = np.full(h * w, -1, dtype=np.int64)
    owner[seed_cells] = seed_towns
    label = owner[toward]
    label[~np.isfinite(days.ravel())] = -1
    return label.reshape(h, w)


def _step_km(grid, h: int) -> Tuple[np.ndarray, float]:
    """A step's km east from each row, and a step's km north."""
    if getattr(grid, "plane", False):
        return np.full(h, float(grid.cell_km)), float(grid.cell_km)
    north = math.pi * float(grid.radius_km) / h
    east = 2.0 * math.pi * float(grid.radius_km) * np.cos(np.radians(np.asarray(grid.lat_deg, dtype=float))) / grid.w
    return np.maximum(east, 1e-3), north


def _links(days, label, cost, speed, grid, wraps, offsets=None) -> Dict[Tuple[int, int], float]:
    """The days between every two towns whose catchments touch, by the
    quickest way through the edge where they do."""
    h, _w = days.shape
    east, north = _step_km(grid, h)
    found: Dict[Tuple[int, int], float] = {}
    pieces = []
    for dr, dc in ((0, 1), (1, 0), (1, 1), (1, -1)):
        other = _shift(label, dr, dc, -1, wraps)
        touch = (label >= 0) & (other >= 0) & (label != other)
        if not touch.any():
            continue
        rows, cols = np.nonzero(touch)
        far = _shift(days, dr, dc, np.inf, wraps)[rows, cols]
        far_cost = _shift(cost, dr, dc, np.nan, wraps)[rows, cols]
        km = east[rows] if dr == 0 else (np.full(rows.size, north) if dc == 0 else np.hypot(east[rows], north))
        step = km * 0.5 * (cost[rows, cols] + far_cost) / float(speed)
        total = days[rows, cols] + far + np.nan_to_num(step, nan=np.inf)
        a, b = label[rows, cols], other[rows, cols]
        pieces.append((np.minimum(a, b), np.maximum(a, b), total))
    if not pieces:
        return found
    low = np.concatenate([piece[0] for piece in pieces])
    high = np.concatenate([piece[1] for piece in pieces])
    total = np.concatenate([piece[2] for piece in pieces])
    keep = np.isfinite(total)
    low, high, total = low[keep], high[keep], total[keep]
    if offsets is not None:
        total = total + offsets[low] + offsets[high]
    key = low * (int(label.max()) + 2) + high
    order = np.lexsort((total, key))
    _keys, first = np.unique(key[order], return_index=True)
    for at in order[first]:
        found[(int(low[at]), int(high[at]))] = float(total[at])
    return found


def _cell(place, shape) -> Tuple[int, int]:
    h, w = shape
    return int(np.clip(int(place["row"]), 0, h - 1)), int(place["col"]) % w


def _land_links(ground, towns, carrier, season) -> Dict[Tuple[int, int], float]:
    from .travel import mode_surface
    from .travel_reach import _search
    surface = mode_surface(ground, carrier)
    passable = surface["passable"]
    shape = passable.shape
    wraps = not getattr(ground.grid, "plane", False) or bool(getattr(ground.grid, "wraps", False))
    first: Dict[Tuple[int, int], int] = {}
    links: Dict[Tuple[int, int], float] = {}
    for index, place in enumerate(towns):
        cell = _cell(place, shape)
        if not passable[cell]:
            continue
        if cell in first:
            # Two towns in one cell: next door to each other.
            links[(first[cell], index)] = SAME_CELL_DAYS
            continue
        first[cell] = index
    if not first:
        return links
    seeds = sorted(first)
    days, _km = _search(ground, surface, seeds, MODES[carrier]["speed_km_day"])
    flat = np.array([row * shape[1] + col for row, col in seeds], dtype=np.int64)
    label = _catchments(days, flat, np.array([first[cell] for cell in seeds], dtype=np.int64), wraps)
    cost = np.where(passable, np.asarray(surface["cost"], dtype=np.float64), np.inf)
    for pair, value in _links(days, label, cost, MODES[carrier]["speed_km_day"], ground.grid, wraps).items():
        links[pair] = min(value, links.get(pair, math.inf))
    return links


def _sea_links(ground, towns) -> Dict[Tuple[int, int], float]:
    """The days by ship between ports whose waters touch, each port timed
    from its nearest quay and the walk down to it."""
    from .travel import mode_surface
    from .travel_reach import _search, _ship_ground
    surface = dict(mode_surface(ground, "ship"), planes=_ship_ground(ground))
    water = surface["passable"]
    h, w = water.shape
    wraps = not getattr(ground.grid, "plane", False) or bool(getattr(ground.grid, "wraps", False))
    east, north = _step_km(ground.grid, h)
    walk = float(MODES[APPROACH_WALK]["speed_km_day"])
    first: Dict[Tuple[int, int], int] = {}
    offsets = np.zeros(len(towns))
    links: Dict[Tuple[int, int], float] = {}
    for index, place in enumerate(towns):
        if "ship" not in place.get("modes", ()):
            continue
        row, col = _cell(place, (h, w))
        best = None
        for dr in range(-QUAY_CELLS, QUAY_CELLS + 1):
            rr = row + dr
            if not 0 <= rr < h:
                continue
            for dc in range(-QUAY_CELLS, QUAY_CELLS + 1):
                cc = col + dc
                if not wraps and not 0 <= cc < w:
                    continue
                cc %= w
                if water[rr, cc]:
                    km = math.hypot(dr * north, dc * float(east[row]))
                    if best is None or km < best[0]:
                        best = (km, (rr, cc))
        if best is None:
            continue
        offsets[index] = best[0] / walk
        if best[1] in first:
            other = first[best[1]]
            links[(min(other, index), max(other, index))] = offsets[other] + offsets[index]
            continue
        first[best[1]] = index
    if len(first) < 2:
        return links
    seeds = sorted(first)
    days, _km = _search(ground, surface, seeds, MODES["ship"]["speed_km_day"])
    flat = np.array([row * w + col for row, col in seeds], dtype=np.int64)
    label = _catchments(days, flat, np.array([first[cell] for cell in seeds], dtype=np.int64), wraps)
    cost = np.where(water, np.asarray(surface["cost"], dtype=np.float64), np.inf)
    found = _links(days, label, cost, MODES["ship"]["speed_km_day"], ground.grid, wraps, offsets=offsets)
    for pair, value in found.items():
        links[pair] = min(value, links.get(pair, math.inf))
    return links


#: The last few networks, keyed by the saved files they read, the carrier
#: and the season, so scrubbing settings does not search the ground again.
_KEPT: "OrderedDict[tuple, Dict[str, Any]]" = OrderedDict()
_LOCK = threading.Lock()


def _people(world_dir: str) -> Dict[str, float]:
    """Each place's people as the build saved them, by its travel id."""
    from .manifest import read_json
    from .travel_inputs import _place_rows
    summary = read_json(os.path.join(world_dir, "world_summary.json"), {}) or {}
    out = {}
    for place_id, _tier, row in _place_rows(summary):
        try:
            value = float(row.get("population") or 0.0)
        except (TypeError, ValueError):
            value = 0.0
        if value > 0 and math.isfinite(value):
            out[place_id] = value
    return out


_REGION_CARRIER_MODE = {
    "foot": "foot",
    "horse": "horse",
    "caravan": "cart",
    "courier": "horse",
    "march": "foot",
    "riverboat": "boat",
}

_REGION_TIER_LABEL = {
    "capital": "Capital", "city": "City", "town": "Town",
    "village": "Village", "hamlet": "Hamlet", "castle": "Castle",
}


def _haversine_km(lat0: float, lon0: float, lat1: float, lon1: float, radius_km: float = 6371.0) -> float:
    p0, p1 = math.radians(lat0), math.radians(lat1)
    dp, dl = p1 - p0, math.radians(lon1 - lon0)
    s = math.sin(dp / 2.0) ** 2 + math.cos(p0) * math.cos(p1) * math.sin(dl / 2.0) ** 2
    return 2.0 * radius_km * math.asin(math.sqrt(min(max(s, 0.0), 1.0)))


def _resolve_region_subject(world_dir: str, subject: str) -> Optional[Tuple[str, str]]:
    if subject == "region":
        try:
            from .region_travel import home_region
            return home_region(world_dir)
        except (FileNotFoundError, KeyError, OSError):
            return None
    parts = subject.split(":")
    if len(parts) == 3 and parts[0] == "region":
        return parts[1], parts[2]
    return None


def _region_network(world_dir: str, rid: str, level: str, carrier: str, season: str) -> Dict[str, Any]:
    """Contagion town & link network built from a region map's own places,
    roads, harbours, and regional travel speeds (world/region_travel.py)."""
    from . import region_peoples as rp
    from . import region_travel as rt
    from .region_views import _frame_fields

    record = rp.read(world_dir, rid, level, build_missing=False)
    raw_places = record.get("places") or []
    if not raw_places:
        raise LookupError(Text("This region has no settled towns or villages for a contagion map."))

    rmode = _REGION_CARRIER_MODE.get(carrier, "foot")
    mode_spec = rt.MODES.get(rmode, rt.MODES["foot"])
    sky = rt.world_sky(world_dir)
    always = rt.always_day(world_dir)

    towns: List[Dict[str, Any]] = []
    by_id: Dict[str, int] = {}
    for idx, p in enumerate(raw_places):
        cls = str(p.get("class") or p.get("tier") or "village").lower()
        tier = _REGION_TIER_LABEL.get(cls, cls.title())
        pop = float(p.get("population") or 0.0)
        if not (pop > 0 and math.isfinite(pop)):
            pop = TIER_PEOPLE.get(tier, 220.0)
        div = p.get("division")
        realm = str(div.get("name") if isinstance(div, Mapping) else (p.get("realm") or div or "")).strip() or None
        pid = str(p["id"])
        by_id[pid] = idx
        towns.append({
            "id": pid,
            "name": str(p.get("name") or pid),
            "tier": tier,
            "realm": realm,
            "lat": float(p["lat"]),
            "lon": float(p["lon"]),
            "at": list(p["at"]) if isinstance(p.get("at"), (list, tuple)) and len(p["at"]) == 2 else None,
            "port": bool(p.get("port")),
            "modes": ["ship"] if p.get("port") else [],
            "population": pop,
        })

    mean_lat = sum(t["lat"] for t in towns) / max(1, len(towns))
    land_hours = max(4.0, float(rt.hours_per_day(rmode if rmode in ("foot", "horse", "cart") else "foot",
                                                 mean_lat, season, sky, always)))
    speeds = mode_spec.get("speeds") or rt.MODES["foot"]["speeds"]
    open_kph = float(speeds.get("open", 3.4))
    boat_kph = float(rt.MODES["boat"]["still"])
    ship_kph = float(rt.MODES["ship"]["speed"])
    ship_hours = max(6.0, float(rt.hours_per_day("ship", mean_lat, season, sky, always)))

    land_links: Dict[Tuple[int, int], float] = {}
    for road in record.get("roads") or []:
        ends = road.get("endpoints") or []
        if len(ends) != 2:
            continue
        ia, ib = by_id.get(str(ends[0])), by_id.get(str(ends[1]))
        if ia is None or ib is None or ia == ib:
            continue
        pair = (min(ia, ib), max(ia, ib))
        rank = str(road.get("rank") or "track")
        kph = float(speeds.get(rank, open_kph)) if rmode != "boat" else boat_kph
        km = float(road.get("length_km") or 0.0)
        if not (km > 0 and math.isfinite(km)):
            km = _haversine_km(towns[ia]["lat"], towns[ia]["lon"], towns[ib]["lat"], towns[ib]["lon"])
        days = max(SAME_CELL_DAYS, km / max(0.5, kph * land_hours))
        land_links[pair] = min(days, land_links.get(pair, math.inf))

    # Connect any off-road villages/hamlets to their nearest neighbour over open ground.
    connected = {i for pair in land_links for i in pair}
    if len(towns) >= 2:
        for i in range(len(towns)):
            if i in connected:
                continue
            best_j, best_km = -1, math.inf
            for j in range(len(towns)):
                if i == j:
                    continue
                km = _haversine_km(towns[i]["lat"], towns[i]["lon"], towns[j]["lat"], towns[j]["lon"])
                if km < best_km:
                    best_km, best_j = km, j
            if best_j >= 0:
                pair = (min(i, best_j), max(i, best_j))
                days = max(SAME_CELL_DAYS, best_km / max(0.5, open_kph * land_hours))
                land_links[pair] = min(days, land_links.get(pair, math.inf))

    sea_links: Dict[Tuple[int, int], float] = {}
    ports = [i for i, t in enumerate(towns) if t["port"]]
    for pi in range(len(ports)):
        for pj in range(pi + 1, len(ports)):
            ia, ib = ports[pi], ports[pj]
            km = _haversine_km(towns[ia]["lat"], towns[ia]["lon"], towns[ib]["lat"], towns[ib]["lon"])
            days = max(SAME_CELL_DAYS, (km * 1.15) / max(1.0, ship_kph * ship_hours))
            sea_links[(min(ia, ib), max(ia, ib))] = days

    frame_meta = None
    try:
        from . import region_maps as rm
        spec = rm.read_spec(world_dir, rid)
        plan = rm.plan_level(world_dir, spec, level)
        frame_meta = _frame_fields(plan["steps"][-1].frame)
    except Exception:  # noqa: BLE001
        pass

    links = [(a, b, days, "land") for (a, b), days in sorted(land_links.items())]
    links += [(a, b, days, "sea") for (a, b), days in sorted(sea_links.items())]
    return {"towns": towns, "links": links, "carrier": carrier, "season": season,
            "scope": "region", "subject": f"region:{rid}:{level}", "frame": frame_meta}


def _continent_network(world_dir: str, number: int, carrier: str, season: str) -> Dict[str, Any]:
    """Contagion town & link network restricted to a continent map's own towns
    and travel links (using the continent's LAEA frame and saved places)."""
    from . import continent_generation as gen
    from . import continent_peoples as cp
    from . import continents as cn
    from .manifest import read_json

    analysis = cn.analyse(world_dir)
    frame = cn._find(analysis, number)["frames"][gen.LEVEL].frame

    def on_continent(lat: float, lon: float) -> bool:
        if hasattr(frame, "forward_km") and hasattr(frame, "x_min_km") and hasattr(frame, "y_max_km"):
            x, y = frame.forward_km(lat, lon)
            if not (math.isfinite(float(x)) and math.isfinite(float(y))):
                return False
            col = (float(x) - float(frame.x_min_km)) / float(frame.cell_km)
            row = (float(frame.y_max_km) - float(y)) / float(frame.cell_km)
            return 0.0 <= row < float(frame.h) and 0.0 <= col < float(frame.w)
        return True

    full = network(world_dir, carrier, season, subject="")
    kept_indices = [i for i, t in enumerate(full["towns"]) if on_continent(t["lat"], t["lon"])]
    if not kept_indices:
        raise LookupError(Text("This continent map has no settled towns for a contagion map."))

    remap = {old: new for new, old in enumerate(kept_indices)}
    towns = [dict(full["towns"][old]) for old in kept_indices]
    links = [
        (remap[a], remap[b], days, by)
        for a, b, days, by in full["links"]
        if a in remap and b in remap
    ]

    # Incorporate any extra settlements from the continent's saved places.json.
    try:
        rec = read_json(cp.record_path(world_dir, number), {}) or {}
        seen_names = {t["name"].casefold() for t in towns}
        walk_km_day = float(MODES.get(carrier, MODES["foot"])["speed_km_day"])
        for p in rec.get("places") or []:
            if not isinstance(p, Mapping):
                continue
            pname = str(p.get("name") or "").strip()
            if not pname or pname.casefold() in seen_names or p.get("lat") is None or p.get("lon") is None:
                continue
            plat, plon = float(p["lat"]), float(p["lon"])
            if not (math.isfinite(plat) and math.isfinite(plon)) or not on_continent(plat, plon):
                continue
            seen_names.add(pname.casefold())
            idx = len(towns)
            towns.append({
                "id": str(p.get("id") or f"c{number}_{idx}"),
                "name": pname,
                "tier": str(p.get("class") or p.get("tier") or "Village").title(),
                "realm": str(p.get("realm") or "") or None,
                "lat": plat,
                "lon": plon,
                "port": bool(p.get("port")),
                "modes": [],
                "population": float(p.get("population") or 220.0),
            })
            best_j = min(range(idx), key=lambda j: _haversine_km(plat, plon, towns[j]["lat"], towns[j]["lon"]))
            km = _haversine_km(plat, plon, towns[best_j]["lat"], towns[best_j]["lon"])
            links.append((best_j, idx, max(SAME_CELL_DAYS, km / max(5.0, walk_km_day)), "land"))
    except Exception:  # noqa: BLE001
        pass

    return {"towns": towns, "links": links, "carrier": carrier, "season": season,
            "scope": "continent", "subject": f"continent:{number}", "frame": None}


def closer_places(world_dir: str, subject: str = "") -> Dict[str, Any]:
    """Return the selectable towns/villages, modes, seasons, and scope for
    starting a contagion on the planet or on a continent/region map."""
    subj = clean_subject(subject)
    seasons = [{"id": key, "label": label} for key, label in SEASONS.items()]
    modes = [{"id": key, "label": MODES[key]["label"]} for key in CARRIERS]
    if not subj:
        from .travel_reach import kept_places
        cat = kept_places(world_dir)
        return {"scope": "planet", "subject": "", "places": cat["places"], "modes": modes, "seasons": seasons}
    net = network(world_dir, "caravan", "annual", subject=subj)
    return {
        "scope": net.get("scope") or "planet",
        "subject": net.get("subject") or subj,
        "frame": net.get("frame"),
        "places": [
            {k: row.get(k) for k in ("id", "name", "tier", "realm", "lat", "lon", "at", "port")}
            for row in net["towns"]
        ],
        "modes": modes,
        "seasons": seasons,
    }


def network(world_dir: str, carrier: str = "caravan", season: str = "annual", subject: str = "") -> Dict[str, Any]:
    """The towns and the links between them, by land for ``carrier`` and by
    sea: ``links`` rows of (town a, town b, days, "land" or "sea")."""
    from .travel import load_ground
    from .travel_reach import _stamp, kept_places
    if carrier not in CARRIERS:
        raise ValueError(Text("Unknown travel mode"))
    if season not in SEASONS:
        raise ValueError(Text("Unknown travel season"))
    subj = clean_subject(subject)
    key = (os.path.realpath(world_dir), _stamp(world_dir), carrier, season, subj)
    with _LOCK:
        if key in _KEPT:
            _KEPT.move_to_end(key)
            return _KEPT[key]
    if subj:
        reg = _resolve_region_subject(world_dir, subj)
        if reg is not None:
            found = _region_network(world_dir, reg[0], reg[1], carrier, season)
        elif subj.startswith("continent:"):
            found = _continent_network(world_dir, int(subj.split(":")[1]), carrier, season)
        else:
            found = network(world_dir, carrier, season, subject="")
        with _LOCK:
            _KEPT[key] = found
            while len(_KEPT) > 6:
                _KEPT.popitem(last=False)
        return found
    catalog = kept_places(world_dir)
    people = _people(world_dir)
    towns = []
    for place in catalog["places"]:
        towns.append({**{name: place.get(name) for name in ("id", "name", "tier", "realm", "lat", "lon",
                                                            "row", "col", "port")},
                      "modes": list(place.get("modes") or ()),
                      "population": float(people.get(place["id"]) or TIER_PEOPLE.get(place.get("tier"), 800.0))})
    ground = load_ground(world_dir, season)
    links = [(a, b, days, "land") for (a, b), days in sorted(_land_links(ground, towns, carrier, season).items())]
    links += [(a, b, days, "sea") for (a, b), days in sorted(_sea_links(ground, towns).items())]
    found = {"towns": towns, "links": links, "carrier": carrier, "season": season,
             "scope": "planet", "subject": "", "frame": None}
    with _LOCK:
        _KEPT[key] = found
        while len(_KEPT) > 6:
            _KEPT.popitem(last=False)
    return found


# --- the spread ------------------------------------------------------------------

def _calendar_days(world_dir: str) -> Tuple[Optional[Mapping[str, Any]], float]:
    from .campaign import world_calendar
    calendar = world_calendar(world_dir)
    try:
        year_days = float(calendar["year"]["days"]) if calendar else 365.0
    except (KeyError, TypeError, ValueError):
        year_days = 365.0
    return calendar, (year_days if year_days > 0 and math.isfinite(year_days) else 365.0)


def _dating(calendar, year_days: float, year: int, day: int):
    """A day of the run as the Chronicle dates it: (year, day of the year,
    the date in words)."""
    from .calendar import date_for_day
    start = min(day, int(math.ceil(year_days))) - 1

    def when(offset: int) -> Tuple[int, int, Text]:
        absolute = start + int(offset)
        index = int(math.floor(absolute / year_days))
        into = absolute - index * year_days
        civil = year + index
        label = Text("year {year}, day {day}", year=civil, day=int(math.floor(into)) + 1)
        if calendar:
            try:
                date = date_for_day(calendar, into)
            except (KeyError, TypeError, ValueError):
                date = {}
            if "month_index" in date:
                label = Text("year {year}, month {month}, day {day}", year=civil, month=int(date["month_index"]) + 1,
                             day=int(math.floor(date["day_of_month"])) + 1)
        return civil, int(math.floor(into)) + 1, label

    return when


def _weights(towns, links, chosen, preset, step: int):
    """Each link both ways: (from, to, delay in steps, traffic, by sea)."""
    people = np.array([town["population"] for town in towns], dtype=np.float64)
    source, target, delay, traffic, sea = [], [], [], [], []
    for a, b, days, by in links:
        for one, other in ((a, b), (b, a)):
            source.append(one)
            target.append(other)
            delay.append(max(1, int(round(days / step))))
            size = float(np.clip(math.sqrt(people[one] / max(people[other], 1.0)), 0.1, 10.0))
            weight = preset["mobility"] * chosen["traffic"] * math.exp(-days / DECAY_DAYS) * size
            if by == "sea":
                weight *= chosen["maritime"]
            traffic.append(weight)
            sea.append(by == "sea")
    return (np.array(source, dtype=np.int64), np.array(target, dtype=np.int64), np.array(delay, dtype=np.int64),
            np.array(traffic, dtype=np.float64), np.array(sea, dtype=bool), people)


def _way_stops(world_dir: str, chosen: Mapping[str, Any], towns) -> List[Tuple[int, int]]:
    """The towns the drawn way goes by and the whole day of the run its party
    comes to each, the first on day 0."""
    from .travel import load_ground
    from .travel_drawn import passing
    ground = load_ground(world_dir, chosen["season"])
    cell_km = float(getattr(ground.grid, "cell_km", 0.0) or ground.grid.dlat_km)
    found = passing(ground, _way_points(chosen["way"]), chosen["carrier"], towns,
                    max(WAY_KM, WAY_CELLS * cell_km))
    if not found:
        raise ValueError(Text("Your route passes no town; draw it by the towns that should be reached"))
    first = found[0][1]
    return [(town, int(round(day - first))) for town, day in found]


def simulate(world_dir: str, values: Mapping[str, Any]) -> Dict[str, Any]:
    """The run: every town's arrival, peak and toll, and the frames the
    scrubber plays (each town's share infectious and share reached)."""
    chosen = settings(values)
    preset = KINDS[chosen["kind"]]
    net = network(world_dir, chosen["carrier"], chosen["season"], subject=chosen.get("subject", ""))
    towns, links = net["towns"], net["links"]
    by_id = {town["id"]: index for index, town in enumerate(towns)}
    stops = _way_stops(world_dir, chosen, towns) if chosen.get("way") else []
    if stops:
        # It sets out from the first town on the drawn way.
        chosen["origin"] = towns[stops[0][0]]["id"]
    if chosen["origin"] not in by_id:
        raise LookupError(Text("Unknown town"))
    origin = by_id[chosen["origin"]]
    n = len(towns)
    step = max(1, int(math.ceil(chosen["horizon"] / MAX_STEPS)))
    steps = int(math.ceil(chosen["horizon"] / step))
    source, target, delay, traffic, sea, people = _weights(towns, links, chosen, preset, step)
    # Links grouped by the town they reach, for who brought it there.
    incoming: List[List[int]] = [[] for _ in range(n)]
    for at, town in enumerate(target.tolist()):
        incoming[town].append(at)

    realms = sorted({town["realm"] for town in towns if town.get("realm")})
    realm_index = {name: index for index, name in enumerate(realms)}
    realm_of = np.array([realm_index.get(town.get("realm"), -1) for town in towns], dtype=np.int64)
    shut = np.array([name in chosen["quarantine"] for name in realms] + [False], dtype=bool)
    crossing = realm_of[source] != realm_of[target]
    let_through = 1.0 - chosen["strictness"] / 100.0

    beta = chosen["spread"] / chosen["contagious"]
    onset = 1.0 if chosen["incubation"] <= 0 else 1.0 - math.exp(-step / chosen["incubation"])
    leave = 1.0 - math.exp(-step / chosen["contagious"])
    deadly = chosen["mortality"] / 100.0

    kind = chosen["kind"]
    idea = kind in IDEAS
    if kind == "rumour":
        beta = chosen["spread"]  # conversations per teller per day
    if idea:
        # Baseline weights leave closed or delayed neighbours in the denominator.
        contacts = np.bincount(target, weights=traffic, minlength=n)
        adoption_rate = 1.0 - math.exp(-step * chosen["traffic"] / max(1, chosen["incubation"]))

    S = people.copy()
    E = np.zeros(n)
    I = np.zeros(n)
    dead = np.zeros(n)
    caught = np.zeros(n)
    waiting = np.zeros(n)
    reached = np.zeros(n, dtype=bool)
    arrival = np.full(n, -1, dtype=np.int64)
    brought = np.full(n, -1, dtype=np.int64)
    peak = np.zeros(n)
    peak_step = np.zeros(n, dtype=np.int64)
    seed = min(preset["seed"], people[origin])
    S[origin] -= seed
    I[origin] += seed
    caught[origin] = seed
    reached[origin] = True
    arrival[origin] = 0
    realm_reached = np.zeros(len(realms) + 1, dtype=bool)
    # The party on the drawn way: the towns still to come to by step, and
    # who brought it to each.
    coming: Dict[int, List[Tuple[int, int]]] = {}
    along: Dict[int, int] = {}
    pioneers = np.zeros(n, dtype=bool)
    pioneers[origin] = True
    for (before, _day), (town, day) in zip(stops, stops[1:]):
        coming.setdefault(max(1, int(math.ceil(day / step))), []).append((town, before))
    if realm_of[origin] >= 0:
        realm_reached[realm_of[origin]] = True

    frame_steps = np.unique(np.linspace(0, steps, min(MAX_FRAMES, steps + 1)).round().astype(np.int64))
    want = {int(value): index for index, value in enumerate(frame_steps)}
    infectious = np.zeros((len(frame_steps), n), dtype=np.float32)
    totals = []
    history = np.zeros((steps + 1, n), dtype=np.float32)
    ended = None
    last_telling = 0

    def record(at: int) -> None:
        index = want.get(at)
        if index is None:
            return
        infectious[index] = I / people
        totals.append({"day": at * step, "towns": int(reached.sum()), "cases": int(round(caught.sum())),
                       "sick": int(round(I.sum())), "dead": int(round(dead.sum()))})

    for t in range(steps + 1):
        share = I / people
        history[t] = share
        record(t)
        if kind == "rumour" and I.sum() >= 0.5:
            last_telling = t
        if t == steps:
            break
        if kind == "plague" and ended is None and I.sum() + E.sum() < 0.5 and not any(at > t for at in coming):
            # It has burnt out: nothing more happens.
            ended = t * step
        if ended is not None:
            continue
        back = t - delay
        live = back >= 0
        flow = np.zeros(source.size)
        flow[live] = traffic[live] * history[back[live], source[live]]
        if crossing.any() and shut.any():
            closed = shut if chosen["closing"] == "start" else (shut & realm_reached)
            barred = crossing & (closed[realm_of[source]] | closed[realm_of[target]])
            flow = np.where(barred, flow * let_through, flow)
        pressure = np.bincount(target, weights=flow, minlength=n) if source.size else np.zeros(n)
        if idea:
            # Granovetter (1978), doi:10.1086/226707. Neighbour adoption
            # shares arrive after the trip. Residents retain their decision.
            neighbours = np.divide(pressure, contacts, out=np.zeros(n), where=contacts > 0)
            persuaded = np.maximum(neighbours, share) >= chosen["threshold"] / 100
            persuaded |= pioneers
            catch = np.where(persuaded, S * adoption_rate, 0.0)
        else:
            catch = S * (1.0 - np.exp(-beta * step * (share + pressure)))
        # Reached towns take what they catch; the others hold it at the gate
        # until it amounts to a person.
        waiting[~reached] += catch[~reached]
        catch[~reached] = 0.0
        fresh = np.nonzero((~reached) & (waiting >= 1.0))[0]
        for town in fresh.tolist():
            catch[town] = min(waiting[town], S[town])
            reached[town] = True
            arrival[town] = (t + 1) * step
            if incoming[town]:
                brought[town] = max(incoming[town], key=lambda at: (flow[at], -at))
            if realm_of[town] >= 0:
                realm_reached[realm_of[town]] = True
        if kind == "rumour":
            # Maki–Thompson: only the person telling falls silent on meeting
            # someone who already knows (Junior et al., arXiv:2005.11440).
            known_others = np.maximum(caught - 1, 0) / np.maximum(people - 1, 1)
            stifled = I * (1.0 - np.exp(-step * beta * known_others))
            I += catch - stifled
        elif idea:
            I += catch
        else:
            onsets = E * onset
            leaving = I * leave
            E += catch - onsets
            I += onsets - leaving
            dead += leaving * deadly
        S -= catch
        caught += catch
        for town, before in coming.get(t + 1, ()):
            pioneers[town] = True
            sown = min(preset["seed"], S[town])
            S[town] -= sown
            I[town] += sown
            caught[town] += sown
            if reached[town]:
                continue
            along[town] = before
            reached[town] = True
            arrival[town] = (t + 1) * step
            if realm_of[town] >= 0:
                realm_reached[realm_of[town]] = True
        rising = I / people > peak
        peak = np.where(rising, I / people, peak)
        peak_step = np.where(rising, t + 1, peak_step)

    if kind == "rumour" and last_telling < steps:
        # A distant conversation can arrive after local tellers fall silent.
        ended = (last_telling + 1) * step
    calendar, year_days = _calendar_days(world_dir)
    when = _dating(calendar, year_days, chosen["year"], chosen["day"])
    rows = []
    for index, town in enumerate(towns):
        came = int(arrival[index])
        link = int(brought[index])
        row = {"id": town["id"], "name": town["name"], "realm": town.get("realm"), "tier": town.get("tier"),
               "lat": town["lat"], "lon": town["lon"], "port": bool(town.get("port")),
               **({"at": town["at"]} if town.get("at") is not None else {}),
               "population": int(round(people[index])), "day": came if came >= 0 else None,
               "date": when(came)[2] if came >= 0 else None,
               "from": (towns[along[index]]["id"] if index in along else
                        towns[int(source[link])]["id"] if link >= 0 else None),
               "by": ("way" if index in along else
                      ("sea" if sea[link] else "land") if link >= 0 else None),
               "peak_day": int(peak_step[index]) * step if came >= 0 else None,
               "peak_share": round(float(peak[index]) * 100.0, 1),
               "cases": int(round(caught[index])), "dead": int(round(dead[index])),
               "share": round(float(caught[index] / people[index]) * 100.0, 1)}
        rows.append(row)
    order = sorted(range(n), key=lambda index: (rows[index]["day"] is None, rows[index]["day"] or 0,
                                                rows[index]["name"]))
    by_realm: Dict[str, Dict[str, Any]] = {}
    for row in rows:
        if row["day"] is None or not row["realm"]:
            continue
        entry = by_realm.setdefault(row["realm"], {"realm": row["realm"], "day": row["day"], "towns": 0,
                                                   "cases": 0, "dead": 0})
        entry["day"] = min(entry["day"], row["day"])
        entry["towns"] += 1
        entry["cases"] += row["cases"]
        entry["dead"] += row["dead"]
    arrived = [row["day"] for row in rows if row["day"] is not None]
    town = towns[origin]
    return {
        "settings": chosen, "key": run_key(chosen), "kind": chosen["kind"], "kind_label": preset["label"],
        "scope": net.get("scope") or "planet", "subject": net.get("subject") or chosen.get("subject") or "",
        "frame": net.get("frame"),
        "carrier_label": MODES[chosen["carrier"]]["label"], "season_label": SEASONS[chosen["season"]],
        "origin": {name: town.get(name) for name in ("id", "name", "realm", "lat", "lon")},
        **({"way": {"points": [list(point) for point in _way_points(chosen["way"])], "towns": len(stops)}}
           if stops else {}),
        "start_date": when(0)[2], "step_days": step, "year_days": year_days,
        "realms": realms,
        "links": {"land": sum(1 for row in links if row[3] == "land"), "sea": sum(1 for row in links if row[3] == "sea")},
        "towns": [rows[index] for index in order],
        "frames": {"days": [int(value) * step for value in frame_steps],
                   "order": [rows[index]["id"] for index in order],
                   # Per frame, each town in ``order``: tenths of a percent.
                   "infectious": np.rint(infectious[:, order] * 1000).astype(int).tolist(),
                   "totals": totals},
        "totals": {"towns": len(arrived), "of": n, "cases": int(round(caught.sum())), "dead": int(round(dead.sum())),
                   "last_day": max(arrived) if arrived else 0, "ended_day": ended,
                   "last_date": when(max(arrived) if arrived else 0)[2]},
        "by_realm": sorted(by_realm.values(), key=lambda row: (row["day"], row["realm"])),
        "note": ("Each town's people from the build; towns are joined where their ground meets, by the quickest "
                 "way the carrier can go, and ports by ship. No chance is in it: the same settings give the same "
                 "spread."),
    }


# --- what it leaves behind -------------------------------------------------------

#: How each kind's Chronicle events read: its outbreak, its arrival in a
#: town, and its reckoning.
WORDS = {
    "plague": ("Plague breaks out in {town}", "The plague reaches {town}",
               "The plague has passed through {towns} towns; {dead} are dead"),
    "heresy": ("A heresy is first preached in {town}", "The heresy reaches {town}",
               "The heresy has reached {towns} towns and won {people} people"),
    "printing": ("The first press is set up in {town}", "Printing reaches {town}",
                 "Printing has reached {towns} towns and {people} people"),
    "gunpowder": ("Gunpowder is first made in {town}", "Gunpowder reaches {town}",
                  "Gunpowder has reached {towns} towns"),
    "rumour": ("A rumour starts in {town}", "The rumour reaches {town}",
               "The rumour has reached {towns} towns and {people} people"),
}


def chronicle_record(world_dir: str, result: Mapping[str, Any], language: str = "en") -> Dict[str, Any]:
    """The run as one Chronicle era: the outbreak, its arrival in every
    capital and regional centre and the first town of each realm, and its
    reckoning, each dated; said in ``language``."""
    chosen = result["settings"]
    kind = chosen["kind"]
    outbreak, arrives, reckoning = WORDS[kind]
    calendar, year_days = _calendar_days(world_dir)
    when = _dating(calendar, year_days, chosen["year"], chosen["day"])
    stem = f"spread:{result['key']}"
    event_type = KINDS[kind]["event_type"]
    events = []

    def add(key: str, day: int, title: Text, description: str, place: Mapping[str, Any]) -> None:
        year, day_of_year, _label = when(day)
        events.append({"id": f"{stem}:{key}"[:100], "source_event_id": f"{stem}:{key}"[:120], "type": event_type,
                       "title": say(title, language)[:180], "description": description,
                       "geometry": {"type": "point", "coordinates": [float(place["lon"]), float(place["lat"])]},
                       "participants": [place["realm"]] if place.get("realm") else [], "year": year,
                       "day_of_year": day_of_year, "canon_status": "author_canon"})

    origin = next(row for row in result["towns"] if row["id"] == chosen["origin"])
    add("outbreak", 0, Text(outbreak, town=origin["name"]),
        say(Text("Carried by {carrier}, {season}.", carrier=Text(result["carrier_label"]),
                 season=Text(result["season_label"])), language), origin)
    first_in_realm = set()
    chosen_rows = []
    for row in result["towns"]:
        if row["day"] is None or row["id"] == origin["id"]:
            continue
        first = row["realm"] and row["realm"] not in first_in_realm
        if first:
            first_in_realm.add(row["realm"])
        if first or row["tier"] in ("Capital", "Regional centre"):
            chosen_rows.append(row)
    for row in chosen_rows[:MAX_EVENTS]:
        source = next((other["name"] for other in result["towns"] if other["id"] == row["from"]), "?")
        description = say(Text("Carried along the drawn route from {town}.", town=source) if row["by"] == "way" else
                          Text("By {way} from {town}.", way=Text("sea" if row["by"] == "sea" else "land"),
                               town=source), language)
        if kind == "plague":
            description += " " + say(Text("{dead} of {people} die.", dead=row["dead"], people=row["population"]),
                                     language)
        add(f"town:{row['id']}", row["day"], Text(arrives, town=row["name"]), description, row)
    totals = result["totals"]
    end = totals["ended_day"] if totals["ended_day"] is not None else totals["last_day"]
    add("reckoning", int(end), Text(reckoning, towns=totals["towns"], dead=totals["dead"], people=totals["cases"]),
        say(Text("Reckoned by the contagion map in the Journey Lab."), language), origin)
    events.sort(key=lambda row: (row["year"], row["day_of_year"], row["id"]))
    years = [row["year"] for row in events]
    title = say(Text("{thing} from {town}", thing=Text(KINDS[kind]["label"]), town=origin["name"]), language)
    era = {"id": f"era_{stem.replace(':', '_')}"[:100], "title": title[:160],
           "year_label": f"{min(years)}" + (f"–{max(years)}" if max(years) > min(years) else ""),
           "start_year": min(years), "end_year": max(years) + 1,
           "summary": say(Text("{towns} of {of} towns reached.", towns=totals["towns"], of=totals["of"]), language)}
    return {"era": era, "events": events}


def spread_csv(result: Mapping[str, Any]) -> str:
    out = io.StringIO()
    writer = csv.writer(out)
    names = {row["id"]: row["name"] for row in result["towns"]}
    writer.writerow(["town", "realm", "population", "arrives day", "arrives", "from", "by", "peak day",
                     "peak infectious %", "cases", "dead", "share %"])
    for row in result["towns"]:
        writer.writerow([row["name"], row.get("realm") or "", row["population"],
                         "" if row["day"] is None else row["day"], row["date"] or "",
                         names.get(row["from"], ""), row["by"] or "",
                         "" if row["peak_day"] is None else row["peak_day"], row["peak_share"],
                         row["cases"], row["dead"], row["share"]])
    return out.getvalue()


#: The wave's colours on a picture: a plague's red, an idea's gold.
WAVE = {"plague": ((214, 64, 52), (120, 24, 24)), "rumour": ((235, 170, 70), (150, 90, 30))}
IDEA = ((240, 196, 92), (90, 120, 170))


def animation_frames(world_dir: str, values: Mapping[str, Any], frames: int, width: int):
    """``frames`` pictures of the run, ``width`` wide on the plate's frame,
    with the caption each needs: the export's frames
    (world/animation_exports.py)."""
    from PIL import Image, ImageDraw
    result = simulate(world_dir, values)
    with np.load(os.path.join(world_dir, "world_data.npz"), allow_pickle=False) as archive:
        elevation = np.asarray(archive["elevation"], dtype=np.float32)
        land = np.asarray(archive["land"], dtype=bool)
    shade = np.clip(elevation, 0, None)
    shade = shade / max(float(np.nanmax(shade)), 1.0)
    base = np.empty((*land.shape, 3), dtype=np.uint8)
    base[:] = (24, 32, 44)
    base[land] = (55 + shade[land, None] * np.array([70, 65, 55])).astype(np.uint8)
    height = width // 2
    plate = Image.fromarray(base).resize((width, height), Image.BILINEAR)
    hot, cold = WAVE.get(result["kind"], IDEA)
    order = result["frames"]["order"]
    towns = {row["id"]: row for row in result["towns"]}
    biggest = max((row["population"] for row in result["towns"]), default=1) or 1

    def point(row):
        return (float(row["lon"]) + 180.0) * width / 360.0, (90.0 - float(row["lat"])) * height / 180.0

    way = [point({"lon": lon, "lat": lat}) for lon, lat in (result.get("way") or {}).get("points", ())]
    when = _dating(*_calendar_days(world_dir), result["settings"]["year"], result["settings"]["day"])
    count = len(result["frames"]["days"])
    picked = np.unique(np.linspace(0, count - 1, max(2, min(frames, count))).round().astype(int)).tolist()
    while len(picked) < frames:
        picked.append(picked[-1])
    for index in picked[:frames]:
        day = result["frames"]["days"][index]
        picture = plate.copy()
        draw = ImageDraw.Draw(picture)
        for (ax, ay), (bx, by) in zip(way, way[1:]):
            # Drawn the short way, out one side of the map and in at the other.
            turn = width * round((bx - ax) / width)
            draw.line((ax, ay, bx - turn, by), fill=(250, 244, 230), width=2)
            if turn:
                draw.line((ax + turn, ay, bx, by), fill=(250, 244, 230), width=2)
        for town_id in order:
            row = towns[town_id]
            if row["day"] is None or row["day"] > day or not row["from"] or row["by"] == "way":
                continue
            x, y = point(row)
            fx, fy = point(towns[row["from"]])
            if abs(fx - x) < width / 2:
                draw.line((fx, fy, x, y), fill=(200, 190, 160), width=1)
        for position, town_id in enumerate(order):
            row = towns[town_id]
            x, y = point(row)
            radius = 1.5 + 4.5 * math.sqrt(row["population"] / biggest)
            if row["day"] is None or row["day"] > day:
                draw.ellipse((x - 1.2, y - 1.2, x + 1.2, y + 1.2), fill=(150, 150, 140))
                continue
            share = min(1.0, result["frames"]["infectious"][index][position] / 1000.0 * 8.0)
            colour = tuple(int(cold[c] + (hot[c] - cold[c]) * share) for c in range(3))
            draw.ellipse((x - radius, y - radius, x + radius, y + radius), fill=colour, outline=(250, 244, 230))
        origin = towns[result["origin"]["id"]]
        x, y = point(origin)
        draw.polygon([(x, y - 6), (x + 6, y), (x, y + 6), (x - 6, y)], outline=(250, 244, 230))
        total = result["frames"]["totals"][index]
        date = when(day)[2]
        toll = (f" | {total['dead']:,} dead" if result["kind"] == "plague"
                else f" | {total['cases']:,} people")
        text = f"{result['kind_label']} from {result['origin']['name']} | {date} | {total['towns']} towns{toll}"
        yield picture, text
