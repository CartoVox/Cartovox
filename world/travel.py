"""Author-facing travel routes over a committed simulated world.

The generator already saves the fields a route planner needs: elevation,
biomes, hydrology, roads, currents, realms, resources and seasonal runoff.
This module turns those archives into a deliberately approximate story tool.
It answers "what would this journey cost and what would shape it?" without
pretending to be turn-by-turn navigation.
"""

from __future__ import annotations

import heapq
import json
import math
import os
from typing import Any, Dict, Iterable, List, Mapping, Tuple

import numpy as np

from .biomes import BIOME_INDEX, BIOME_NAMES
from .manifest import read_json
from .resources import RESOURCE_NAMES
from .route_kinds import (RAIL_KINDS, RAIL_SPEED_KM_DAY,
                          ROAD_KIND_PRIORITY, ROAD_KIND_SLOPE_RELIEF,
                          ROAD_KIND_WET_RELIEF, rail_kind, road_factor, road_kind)
from .sphere import Grid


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
}
#: The overland mode a rail journey walks at off the line.
RAIL_WALK = "foot"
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


def _load_json(path: str, default):
    try:
        with open(path, "r", encoding="utf-8") as handle:
            return json.load(handle)
    except (OSError, ValueError, TypeError):
        return default


def _place_rows(summary: Mapping[str, Any]) -> Iterable[Tuple[str, str, dict]]:
    groups = (
        ("C", "Capital", summary.get("cradles") or []),
        ("s", "Regional centre", summary.get("secondary_centres") or []),
        ("t", "Town", summary.get("towns") or []),
    )
    for prefix, tier, rows in groups:
        for index, row in enumerate(rows, 1):
            if isinstance(row, Mapping):
                yield f"{prefix}{index}", tier, dict(row)


def travel_places(world_dir: str, town_limit: int = 90,
                  include: Iterable[str] = (), *, year=None, history_branch="canon") -> Dict[str, Any]:
    """List named route endpoints and the modes each can support.

    Towns beyond the ``town_limit`` most suitable are listed only when
    ``include`` names them: a journey a book makes to a small town can
    still be shown without every town crowding the pickers."""
    summary = _load_json(os.path.join(world_dir, "world_summary.json"), {})
    if not summary:
        raise FileNotFoundError("This world has no saved summary")
    names = summary.get("names") or {}
    city_names = names.get("cities") or {}
    realm_names = names.get("realms") or {}

    rows = list(_place_rows(summary))
    railed = _has_railways(world_dir)
    fixed = [item for item in rows if not item[0].startswith("t")]
    towns = sorted(
        (item for item in rows if item[0].startswith("t")),
        key=lambda item: float(item[2].get("suitability") or 0.0),
        reverse=True)
    wanted = {str(place_id) for place_id in include or ()}
    towns = towns[:max(0, int(town_limit))] + [
        item for item in towns[max(0, int(town_limit)):] if item[0] in wanted]

    places = []
    for place_id, tier, row in fixed + towns:
        coast_value = row.get("coast_distance_km")
        coast = float(coast_value) if coast_value is not None else 1.0e9
        port = bool(row.get("port"))
        realm_id = row.get("realm_id")
        realm = row.get("realm")
        if realm is None and isinstance(realm_id, (int, float)):
            realm = realm_names.get(f"C{int(realm_id) + 1}")
        modes = list(LAND_COSTS)
        if port or coast <= 80.0:
            modes.append("ship")
        if railed:
            modes.append("rail")
        places.append({
            "id": place_id,
            "name": str(city_names.get(place_id) or row.get("name") or place_id),
            "tier": tier,
            "kind": str(row.get("kind") or "settlement"),
            "lat": float(row.get("lat") or 0.0),
            "lon": float(row.get("lon") or 0.0),
            "row": int(row.get("row") or 0),
            "col": int(row.get("col") or 0),
            "port": port,
            "coast_distance_km": round(coast, 1) if coast < 1.0e8 else None,
            "realm": realm,
            "modes": modes,
        })
    from .historical_state import HistoricalState, choices, scene_year
    historical_year = scene_year(year)
    history = None
    if historical_year is not None:
        history = HistoricalState(world_dir, historical_year, history_branch, places=places)
        if history.metadata["status"] == "unavailable":
            places = []
        else:
            places = [copy for copy in history.places.values() if copy.get("presence") != "absent"]
            railed = any(str((row.get("properties") or {}).get("type") or '').lower() == "railway" for row in history.routes)
            for row in places:
                row["modes"] = [mode for mode in row.get("modes", LAND_COSTS) if mode != "rail"]
                if railed:
                    row["modes"].append("rail")
                row["realm"] = history.place_facts(row["id"]).get("realm")
    return {
        "places": places,
        "modes": [{"id": key, **value} for key, value in MODES.items()
                  if key != "rail" or railed],
        "seasons": [{"id": key, "label": value} for key, value in SEASONS.items()],
        "profiles": [{"id": key, **value} for key, value in PROFILES.items()],
        "history_branches": choices(world_dir),
        "history": history.metadata if history else None,
        "note": "Routes use the saved physical simulation and are story-scale estimates, not turn-by-turn navigation.",
    }


def _block_mean(values: np.ndarray, factor: int) -> np.ndarray:
    values = np.asarray(values)
    h, w = values.shape
    ph = int(math.ceil(h / factor) * factor)
    pw = int(math.ceil(w / factor) * factor)
    padded = np.pad(values.astype(float), ((0, ph - h), (0, pw - w)), mode="edge")
    return padded.reshape(ph // factor, factor, pw // factor, factor).mean(axis=(1, 3))


def _block_mode(values: np.ndarray, factor: int) -> np.ndarray:
    values = np.asarray(values)
    h, w = values.shape
    ph = int(math.ceil(h / factor) * factor)
    pw = int(math.ceil(w / factor) * factor)
    padded = np.pad(values, ((0, ph - h), (0, pw - w)), mode="edge")
    blocks = padded.reshape(ph // factor, factor, pw // factor, factor)
    flat = blocks.transpose(0, 2, 1, 3).reshape(ph // factor, pw // factor, -1)
    categories = np.unique(flat)
    counts = np.stack([(flat == value).sum(axis=2) for value in categories])
    return categories[np.argmax(counts, axis=0)].astype(values.dtype)


def _line_cells(geometry: Mapping[str, Any], height: int, width: int):
    """Every routing cell a LineString or MultiLineString runs through."""
    lines = geometry.get("coordinates") or []
    if geometry.get("type") == "LineString":
        lines = [lines]
    for line in lines:
        cells = []
        for lon, lat, *_ in line:
            row = int(np.clip(
                (90.0 - float(lat)) / 180.0 * height, 0, height - 1))
            col = int(((float(lon) + 180.0) / 360.0 * width) % width)
            cells.append((row, col))
        for (r0, c0), (r1, c1) in zip(cells, cells[1:]):
            dc = ((c1 - c0 + width // 2) % width) - width // 2
            steps = max(abs(r1 - r0), abs(dc), 1)
            for step in range(steps + 1):
                t = step / steps
                yield int(round(r0 + (r1 - r0) * t)), int(round(c0 + dc * t)) % width


def _route_layers(world_dir: str, height: int, width: int, *, features=None
                  ) -> Tuple[np.ndarray, np.ndarray]:
    """The saved roads and railways on the routing grid.

    Returns ``(road_kind, rail_kind)``: per cell, the index of the best road
    kind there in :data:`world.route_kinds.ROAD_KIND_PRIORITY` (-1 for none),
    and of the best railway in :data:`world.route_kinds.RAIL_KINDS`.
    """
    road = np.full((height, width), len(ROAD_KIND_PRIORITY), dtype=np.int16)
    rail = np.full((height, width), len(RAIL_KINDS), dtype=np.int16)
    if features is None:
        features = (_load_json(os.path.join(world_dir, "world_features.geojson"), {}).get("features") or [])
    for feature in features:
        geometry = feature.get("geometry") or {}
        properties = feature.get("properties") or {}
        feature_type = str(properties.get("type", "")).lower()
        if geometry.get("type") not in {"LineString", "MultiLineString"}:
            continue
        if feature_type == "railway":
            target, code = rail, RAIL_KINDS.index(rail_kind(properties.get("route_class")))
        elif "road" in feature_type or "highway" in feature_type:
            kind = road_kind(properties.get("road_kind")
                             or properties.get("route_class"))
            target, code = road, ROAD_KIND_PRIORITY.index(kind)
        else:
            continue
        for row, col in _line_cells(geometry, height, width):
            if code < target[row, col]:
                target[row, col] = code
    road[road == len(ROAD_KIND_PRIORITY)] = -1
    rail[rail == len(RAIL_KINDS)] = -1
    return road, rail


def _road_mask(world_dir: str, height: int, width: int) -> np.ndarray:
    return _route_layers(world_dir, height, width)[0] >= 0


def _has_railways(world_dir: str) -> bool:
    """Whether the world has a railway a train can take."""
    features = _load_json(os.path.join(world_dir, "world_features.geojson"), {})
    return any(str((feature.get("properties") or {}).get("type") or "").casefold() == "railway"
               for feature in features.get("features") or [] if isinstance(feature, Mapping))


def _road_going(cell_cost: np.ndarray, road_code: np.ndarray, mode: str, *,
                climb: np.ndarray, wet: np.ndarray) -> np.ndarray:
    """The going on the roads: each kind gives its share of a made road's
    saving (world/route_kinds.py); a pass road eases the climb, a causeway
    lifts the traveller off the wet ground."""
    out = np.asarray(cell_cost, dtype=float).copy()
    base = float(MODES[mode]["road"])
    for index, kind in enumerate(ROAD_KIND_PRIORITY):
        on = road_code == index
        if not on.any():
            continue
        ground = out[on]
        ground = ground - ROAD_KIND_SLOPE_RELIEF.get(kind, 0.0) * climb[on]
        ground = ground - ROAD_KIND_WET_RELIEF.get(kind, 0.0) * wet[on]
        out[on] = ground * road_factor(mode, base, kind)
    return out


def _route_kinds_along(path: List[Tuple[int, int]], road_code: np.ndarray,
                       rail_code: np.ndarray) -> List[Dict[str, Any]]:
    """Which roads and railways a route runs on, by share of its cells."""
    total = max(1, len(path))
    counts: Dict[Tuple[str, str], int] = {}
    for cell in path:
        if rail_code[cell] >= 0:
            kind = RAIL_KINDS[int(rail_code[cell])]
            key = ("railway", kind)
        elif road_code[cell] >= 0:
            key = ("road", ROAD_KIND_PRIORITY[int(road_code[cell])])
        else:
            continue
        counts[key] = counts.get(key, 0) + 1
    from .route_kinds import route_label
    return [{"type": kind_type, "kind": kind, "label": route_label(kind_type, kind),
             "share": round(count / total, 3)}
            for (kind_type, kind), count in sorted(counts.items(), key=lambda item: -item[1])]


#: How the day's account names a road of a kind that is not a rank.
ROAD_KIND_WORDS = {"royal": "the royal road", "cart": "a cart road", "pass": "the pass road",
                   "causeway": "a causeway", "footpath": "a footpath", "old": "an old road"}


def _road_words(cells, road_code, how: str) -> str:
    """"on a made road", or the kind the day's road mostly is."""
    kind = None
    if road_code is not None:
        codes = [int(road_code[c]) for c in cells if road_code[c] >= 0]
        if codes:
            kind = ROAD_KIND_PRIORITY[max(set(codes), key=codes.count)]
    words = ROAD_KIND_WORDS.get(kind)
    if how == "on":
        return f"on {words}" if words else "on a made road"
    return f"part of the way on {words}" if words else "part of the way by road"


def _nearest(mask: np.ndarray, row: int, col: int, radius: int = 12) -> Tuple[int, int]:
    h, w = mask.shape
    if mask[row, col]:
        return row, col
    best = None
    for reach in range(1, max(1, radius) + 1):
        for dy in range(-reach, reach + 1):
            for dx in (-reach, reach):
                rr, cc = row + dy, (col + dx) % w
                if 0 <= rr < h and mask[rr, cc]:
                    distance = dy * dy + dx * dx
                    best = min(best, (distance, rr, cc)) if best else (distance, rr, cc)
        for dx in range(-reach + 1, reach):
            for dy in (-reach, reach):
                rr, cc = row + dy, (col + dx) % w
                if 0 <= rr < h and mask[rr, cc]:
                    distance = dy * dy + dx * dx
                    best = min(best, (distance, rr, cc)) if best else (distance, rr, cc)
        if best:
            return best[1], best[2]
    raise ValueError("No passable route surface lies near that endpoint")


def _edge_cost_km(grid: Grid, start: Tuple[int, int], end: Tuple[int, int],
                  cell_cost: np.ndarray, current_u=None,
                  current_v=None) -> float:
    """Return one edge's effective physical distance.

    ``cell_cost`` contains actual going: slope, surface, temperature, roads,
    seasonal wetness, sea ice, and other mode-specific effects.  Authorial
    route preferences never belong here.  Keeping this calculation shared by
    A* and fixed-path evaluation prevents a selected route from being timed by
    a different physical model than the one the solver searched.
    """
    row, col = start
    rr, cc = end
    edge_km = float(grid.great_circle_km(
        grid.xyz[row, col], grid.xyz[rr, cc]))
    directional = 1.0
    if current_u is not None and current_v is not None:
        width = cell_cost.shape[1]
        dx = ((cc - col + width // 2) % width) - width // 2
        dy = rr - row
        norm = math.hypot(dx, dy) or 1.0
        flow_norm = math.hypot(float(current_u[row, col]),
                               float(current_v[row, col])) or 1.0
        alignment = ((float(current_u[row, col]) / flow_norm) * dx / norm
                     + (float(current_v[row, col]) / flow_norm) * (-dy) / norm)
        directional = 1.0 - 0.23 * float(np.clip(alignment, -1.0, 1.0))
    return edge_km * 0.5 * (
        float(cell_cost[row, col]) + float(cell_cost[rr, cc])) * directional


def _path_effective_distance(grid: Grid, path: List[Tuple[int, int]],
                             cell_cost: np.ndarray, current_u=None,
                             current_v=None) -> float:
    """Evaluate a chosen path with the common physical movement model."""
    return float(sum(
        _edge_cost_km(grid, start, end, cell_cost, current_u, current_v)
        for start, end in zip(path, path[1:])
    ))


def _astar(passable: np.ndarray, cell_cost: np.ndarray, grid: Grid,
           start: Tuple[int, int], goal: Tuple[int, int],
           current_u=None, current_v=None) -> Tuple[List[Tuple[int, int]], float]:
    h, w = passable.shape
    start_i, goal_i = start[0] * w + start[1], goal[0] * w + goal[1]
    total = h * w
    distance = np.full(total, np.inf, dtype=float)
    parent = np.full(total, -1, dtype=np.int32)
    distance[start_i] = 0.0
    goal_xyz = grid.xyz[goal]

    def heuristic(row, col):
        # Roads can reduce cost to 0.55 of raw distance, so 0.5 remains an
        # admissible lower bound and keeps the search focused.
        return 0.5 * float(grid.great_circle_km(grid.xyz[row, col], goal_xyz))

    queue = [(heuristic(*start), 0.0, start_i)]
    visited = np.zeros(total, dtype=bool)
    offsets = ((-1, -1), (-1, 0), (-1, 1), (0, -1),
               (0, 1), (1, -1), (1, 0), (1, 1))
    while queue:
        _priority, score, node = heapq.heappop(queue)
        if visited[node]:
            continue
        visited[node] = True
        if node == goal_i:
            break
        row, col = divmod(node, w)
        for dy, dx in offsets:
            rr, cc = row + dy, (col + dx) % w
            if rr < 0 or rr >= h or not passable[rr, cc]:
                continue
            neighbour = rr * w + cc
            if visited[neighbour]:
                continue
            candidate = score + _edge_cost_km(
                grid, (row, col), (rr, cc), cell_cost, current_u, current_v)
            if candidate < distance[neighbour]:
                distance[neighbour] = candidate
                parent[neighbour] = node
                heapq.heappush(
                    queue, (candidate + heuristic(rr, cc), candidate, neighbour))

    if not np.isfinite(distance[goal_i]):
        raise ValueError("No route connects those places in this travel mode")
    nodes = []
    cursor = goal_i
    while cursor >= 0:
        nodes.append(divmod(int(cursor), w))
        if cursor == start_i:
            break
        cursor = int(parent[cursor])
    if not nodes or nodes[-1] != start:
        raise ValueError("The route solver could not reconstruct a connected path")
    nodes.reverse()
    return nodes, float(distance[goal_i])


def _route_distance(grid: Grid, path: List[Tuple[int, int]]) -> float:
    return float(sum(
        grid.great_circle_km(grid.xyz[a], grid.xyz[b])
        for a, b in zip(path, path[1:])))


def _realm_boundary_mask(realm: np.ndarray, land: np.ndarray) -> np.ndarray:
    boundary = np.zeros(realm.shape, dtype=bool)
    for dy, dx in ((-1, 0), (1, 0), (0, -1), (0, 1)):
        shifted = np.roll(realm, (dy, dx), axis=(0, 1))
        valid = (realm >= 0) & (shifted >= 0) & (realm != shifted) & land
        if dy < 0:
            valid[-1, :] = False
        elif dy > 0:
            valid[0, :] = False
        boundary |= valid
    return boundary


def _profile_cost(base: np.ndarray, profile: str, *, mode: str,
                  roads: np.ndarray, fantasy: np.ndarray,
                  temperature: np.ndarray, boundary: np.ndarray,
                  suitability: np.ndarray, resources: np.ndarray,
                  slope: np.ndarray) -> np.ndarray:
    cost = np.asarray(base, dtype=float).copy()
    if profile == "fastest":
        # The physical cost is the definition of fastest.  An earlier version
        # compressed terrain penalties here, then divided this preference
        # score by speed and presented it as elapsed time.  That let Trade road
        # appear faster than Fastest for identical geometry.
        return np.clip(cost, 0.55, None)
    if profile == "safer":
        cost += 1.10 * np.clip(fantasy, 0.0, 1.0)
        cost += 0.58 * np.clip((np.abs(temperature - 17.0) - 13.0) / 25.0,
                              0.0, 1.0)
        cost += (0.55 if mode != "ship" else 0.18) * boundary
        if mode != "ship":
            cost += 1.35 * np.clip(slope - .035, 0.0, .2)
    elif profile == "trade":
        settled = np.clip(suitability, 0.0, 1.0)
        cost *= np.where(roads, 0.76, 1.0)
        cost *= 1.0 - 0.18 * settled
        cost *= np.where(resources > 0, 0.94, 1.0)
        cost += 0.10 * boundary
    # _astar's 0.5× great-circle heuristic remains admissible while still
    # letting established corridors materially outperform raw ground.
    return np.clip(cost, 0.55, None)


def _display_coordinates(grid: Grid, path: List[Tuple[int, int]],
                         limit: int = 260) -> list[list[float]]:
    stride = max(1, int(math.ceil(len(path) / float(limit))))
    sampled = path[::stride]
    if sampled[-1] != path[-1]:
        sampled.append(path[-1])
    return [[float(grid.lon2d_deg[cell]), float(grid.lat2d_deg[cell])]
            for cell in sampled]


def _elevation_profile(grid: Grid, path: List[Tuple[int, int]],
                       elevation: np.ndarray) -> Dict[str, Any]:
    cumulative = [0.0]
    values = [float(elevation[path[0]])]
    ascent = 0.0
    descent = 0.0
    for a, b in zip(path, path[1:]):
        cumulative.append(cumulative[-1] + float(
            grid.great_circle_km(grid.xyz[a], grid.xyz[b])))
        value = float(elevation[b])
        delta = value - values[-1]
        ascent += max(0.0, delta)
        descent += max(0.0, -delta)
        values.append(value)
    stride = max(1, int(math.ceil(len(path) / 90.0)))
    indexes = list(range(0, len(path), stride))
    if indexes[-1] != len(path) - 1:
        indexes.append(len(path) - 1)
    return {
        "ascent_m": round(ascent),
        "descent_m": round(descent),
        "highest_m": round(max(values)),
        "lowest_m": round(min(values)),
        "samples": [{"distance_km": round(cumulative[index], 1),
                     "elevation_m": round(values[index])}
                    for index in indexes],
    }


def _current_advantage(path: List[Tuple[int, int]], current_u: np.ndarray,
                       current_v: np.ndarray, mode: str,
                       width: int) -> Dict[str, Any] | None:
    if mode != "ship" or len(path) < 2:
        return None
    alignments = []
    magnitudes = []
    for (row, col), (next_row, next_col) in zip(path, path[1:]):
        dx = ((next_col - col + width // 2) % width) - width // 2
        dy = next_row - row
        travel_norm = math.hypot(dx, dy) or 1.0
        u, v = float(current_u[row, col]), float(current_v[row, col])
        magnitude = math.hypot(u, v)
        if magnitude <= 1.0e-9:
            continue
        alignments.append((u * dx + v * (-dy)) / (magnitude * travel_norm))
        magnitudes.append(magnitude)
    mean = float(np.mean(alignments)) if alignments else 0.0
    help_share = float(np.mean(np.asarray(alignments) > .2)) if alignments else 0.0
    hinder_share = float(np.mean(np.asarray(alignments) < -.2)) if alignments else 0.0
    return {
        "mean_alignment": round(mean, 3),
        "estimated_speed_effect_pct": round(mean * 23.0, 1),
        "helping_share": round(help_share, 3),
        "opposing_share": round(hinder_share, 3),
        "mean_current_strength": round(float(np.mean(magnitudes)), 3) if magnitudes else 0.0,
        "interpretation": ("currents generally assist this passage" if mean > .12 else
                           "currents generally oppose this passage" if mean < -.12 else
                           "currents are mixed along this passage"),
    }


def _wind_advantage(path: List[Tuple[int, int]], wind_u: np.ndarray,
                    wind_v: np.ndarray, mode: str,
                    width: int) -> Dict[str, Any] | None:
    """Summarise route-relative prevailing wind without claiming a sail plan."""
    if mode != "ship" or len(path) < 2:
        return None
    alignments = []
    speeds = []
    for (row, col), (next_row, next_col) in zip(path, path[1:]):
        dx = ((next_col - col + width // 2) % width) - width // 2
        dy = next_row - row
        travel_norm = math.hypot(dx, dy) or 1.0
        u, v = float(wind_u[row, col]), float(wind_v[row, col])
        speed = math.hypot(u, v)
        if speed <= 1.0e-9:
            continue
        alignments.append((u * dx + v * (-dy)) / (speed * travel_norm))
        speeds.append(speed)
    mean = float(np.mean(alignments)) if alignments else 0.0
    return {
        "mean_alignment": round(mean, 3),
        "estimated_speed_effect_pct": round(mean * 18.0, 1),
        "helping_share": round(float(np.mean(np.asarray(alignments) > .2)), 3)
        if alignments else 0.0,
        "opposing_share": round(float(np.mean(np.asarray(alignments) < -.2)), 3)
        if alignments else 0.0,
        "mean_wind_speed": round(float(np.mean(speeds)), 2) if speeds else 0.0,
        "interpretation": ("prevailing winds generally assist this passage" if mean > .12 else
                           "prevailing winds generally oppose this passage" if mean < -.12 else
                           "prevailing winds are mixed or mostly cross-route"),
    }


def _nautical_plan(path: List[Tuple[int, int]], grid: Grid,
                   land_share: np.ndarray, temperature: np.ndarray,
                   fantasy: np.ndarray, wind_u: np.ndarray, wind_v: np.ndarray,
                   catalog: Mapping[str, Any], factor: int, party_size: int,
                   travel_days: float, route_distance_km: float) -> Dict[str, Any]:
    """Produce sea-specific logistics and exposure metrics for story planning."""
    cumulative = [0.0]
    for a, b in zip(path, path[1:]):
        cumulative.append(cumulative[-1] + float(
            grid.great_circle_km(grid.xyz[a], grid.xyz[b])))

    open_threshold = .02
    longest_open = current_open = 0.0
    for index, (a, b) in enumerate(zip(path, path[1:])):
        segment = cumulative[index + 1] - cumulative[index]
        if float(land_share[b]) <= open_threshold:
            current_open += segment
            longest_open = max(longest_open, current_open)
        else:
            current_open = 0.0
    open_share = float(np.mean([land_share[cell] <= open_threshold for cell in path]))

    # Named ports within one coarse routing cell or roughly 180 km become
    # plausible calls. Endpoints are always included as embarkation/arrival.
    port_calls = []
    for place in catalog.get("places") or []:
        coast_distance = place.get("coast_distance_km")
        near_coast = (coast_distance is not None
                      and float(coast_distance) <= 80.0)
        if not (place.get("port") or near_coast):
            continue
        row = int(np.clip(int(place["row"]) // factor, 0, grid.h - 1))
        col = int(int(place["col"]) // factor) % grid.w
        distances = np.asarray([
            float(grid.great_circle_km(grid.xyz[row, col], grid.xyz[cell]))
            for cell in path
        ])
        route_index = int(np.argmin(distances))
        if float(distances[route_index]) <= 180.0:
            port_calls.append({
                "id": place["id"], "name": place["name"],
                "distance_along_route_km": round(cumulative[route_index]),
                "distance_from_route_km": round(float(distances[route_index])),
            })
    for endpoint, position in ((catalog.get("_start"), 0.0),
                               (catalog.get("_end"), route_distance_km)):
        if endpoint and not any(row["id"] == endpoint["id"] for row in port_calls):
            port_calls.append({"id": endpoint["id"], "name": endpoint["name"],
                               "distance_along_route_km": round(position),
                               "distance_from_route_km": 0})
    port_calls.sort(key=lambda row: (row["distance_along_route_km"], row["name"]))
    deduped = []
    for row in port_calls:
        if not deduped or row["id"] != deduped[-1]["id"]:
            deduped.append(row)
    intervals = [b["distance_along_route_km"] - a["distance_along_route_km"]
                 for a, b in zip(deduped, deduped[1:])]
    longest_interval = max(intervals, default=route_distance_km)

    winds = np.asarray([math.hypot(float(wind_u[cell]), float(wind_v[cell]))
                        for cell in path])
    cold_share = float(np.mean([temperature[cell] < -2.0 for cell in path]))
    uncanny_share = float(np.mean([fantasy[cell] > .28 for cell in path]))
    hazards = []
    if cold_share >= .02:
        hazards.append({"label": "sea ice and freezing spray", "share": round(cold_share, 3)})
    if winds.size and float(np.percentile(winds, 85)) >= 12.0:
        hazards.append({"label": "strong prevailing-wind exposure",
                        "share": round(float(np.mean(winds >= 12.0)), 3)})
    if uncanny_share >= .02:
        hazards.append({"label": "supernatural waters", "share": round(uncanny_share, 3)})
    if open_share >= .55:
        hazards.append({"label": "long open-ocean exposure", "share": round(open_share, 3)})

    displacement_t = max(35.0, party_size * 3.5)
    cargo_t = displacement_t * .42
    potable_l = max(party_size * 4.0 * 30.0, party_size * 120.0)
    return {
        "open_water_distance_km": round(route_distance_km * open_share),
        "open_water_share": round(open_share, 3),
        "longest_open_water_leg_km": round(longest_open),
        "longest_open_water_leg_days": round(longest_open / MODES["ship"]["speed_km_day"], 1),
        "longest_port_interval_km": round(longest_interval),
        "longest_port_interval_days": round(longest_interval / MODES["ship"]["speed_km_day"], 1),
        "port_calls": deduped[:20],
        "estimated_displacement_tonnes": round(displacement_t),
        "estimated_cargo_capacity_tonnes": round(cargo_t, 1),
        "potable_water_capacity_l": round(potable_l),
        "food_kg": round(travel_days * party_size * .72),
        "daily_water_l": round(party_size * 4.0, 1),
        "hazards": hazards,
        "note": "Capacity assumes a modest sailing vessel and is an authoring estimate; weather, hull, crew and cargo choices remain yours.",
    }


def _supply_plan(path: List[Tuple[int, int]], grid: Grid, mode: str,
                 party_size: int, travel_days: float, biome: np.ndarray,
                 runoff: np.ndarray, vocabulary: str = "terran", *, railways=None
                 ) -> Dict[str, Any]:
    # "Which biomes are deserts" is a question about the ground, not about
    # this planet's particular vocabulary.
    from .biome_traits import get_vocabulary
    parched = get_vocabulary(vocabulary or "terran").mask(biome, "parched")
    land_runoff = runoff[np.isfinite(runoff)]
    dry_threshold = float(np.nanpercentile(land_runoff, 28)) if land_runoff.size else 0.0
    longest_km = current_km = longest_days = current_days = 0.0
    speed = float(MODES[mode]["speed_km_day"])
    def pace(cell):
        return (float(MODES[RAIL_WALK]['speed_km_day'])
                if mode == 'rail' and (railways is None or not railways[cell]) else speed)
    for a, b in zip(path, path[1:]):
        segment = float(grid.great_circle_km(grid.xyz[a], grid.xyz[b]))
        dry = bool(parched[b]) or float(runoff[b]) <= dry_threshold
        current_km = current_km + segment if dry else 0.0
        segment_days = segment * .5 * (1 / pace(a) + 1 / pace(b))
        current_days = current_days + segment_days if dry else 0.0
        longest_km = max(longest_km, current_km)
        longest_days = max(longest_days, current_days)
    dry_days = longest_days
    water_l_day = 4.5 if mode != "ship" else 3.5
    reserve_days = min(7.0, max(2.0, dry_days * 1.2))
    food_kg_day = _land(mode)["food"] if mode in LAND_COSTS else .72
    per_person = _land(mode)["animals"] if mode in LAND_COSTS else 0.0
    animals = math.ceil(party_size * per_person) if per_person else 0
    return {
        "party_size": party_size,
        "food_kg": round(travel_days * party_size * food_kg_day),
        "water_l_per_day": round(party_size * water_l_day, 1),
        "recommended_water_reserve_l": round(party_size * water_l_day * reserve_days),
        "water_required_for_dry_stretch_l": round(party_size * water_l_day * dry_days),
        "longest_dry_stretch_km": round(longest_km),
        "longest_dry_stretch_days": round(dry_days, 1),
        "pack_animals": int(animals),
        "fodder_kg_per_day": round(animals * 5.5, 1),
        "resupply_warning": (
            "This dry leg exceeds a practical seven-day reserve; plan caches, wells, guides or a different route."
            if dry_days > 7.0 else None),
        "note": "Food is a whole-route planning estimate; water is a reserve between likely resupply, not cargo for every day.",
    }


def _journal(path: List[Tuple[int, int]], grid: Grid, *, mode: str,
             days: float, biome: np.ndarray, elevation: np.ndarray,
             rivers: np.ndarray, realm: np.ndarray, roads: np.ndarray,
             runoff: np.ndarray, land: np.ndarray, places, factor: int,
             realm_name, vocabulary: str = "terran",
             max_entries: int = 40, road_code: Any = None,
             rail_code: Any = None) -> List[Dict[str, Any]]:
    """A day-by-day account of the route, written from the cells crossed.

    Each entry is what a traveller would have noticed that day: the ground
    underfoot, a climb or a descent, a river forded, a border crossed, a road
    taken, water running short, a settlement passed. It is derived from the
    same fields the route was solved on, so the log and the cost agree.
    """
    if len(path) < 2 or days <= 0:
        return []
    from .biome_traits import get_vocabulary
    terrain = get_vocabulary(vocabulary or "terran")
    parched = terrain.mask(biome, "parched")
    land_runoff = runoff[np.isfinite(runoff)]
    dry_threshold = float(np.nanpercentile(land_runoff, 28)) if land_runoff.size else 0.0
    total_days = max(1, int(math.ceil(days)))
    span = max(1, int(math.ceil(total_days / max_entries)))
    h, w = land.shape
    sea = ~np.asarray(land, bool)
    coastal = np.zeros_like(sea)
    for dy, dx in ((1, 0), (-1, 0), (0, 1), (0, -1)):
        coastal |= np.roll(np.roll(sea, dy, 0), dx, 1)
    coastal &= ~sea
    # Cells each day covers, by share of the path: the route is solved at a
    # uniform pace in effective distance, so equal slices are a fair proxy.
    cut = np.linspace(0, len(path) - 1, total_days + 1).round().astype(int)
    place_cells = []
    for place in places or []:
        row = int(np.clip(int(place.get("row", 0)) // factor, 0, h - 1))
        col = int(int(place.get("col", 0)) // factor) % w
        place_cells.append((place, grid.xyz[row, col]))
    entries = []
    previous_realm = int(realm[path[0]]) if realm[path[0]] >= 0 else None
    previous_elev = float(elevation[path[0]])
    for first_day in range(0, total_days, span):
        last_day = min(total_days, first_day + span)
        cells = path[cut[first_day]:cut[last_day] + 1]
        if not cells:
            continue
        notes = []
        biomes = np.asarray([int(biome[c]) for c in cells])
        counts = np.bincount(biomes, minlength=len(BIOME_NAMES))
        dominant = int(np.argmax(counts))
        ground = BIOME_NAMES[dominant] if 0 <= dominant < len(BIOME_NAMES) else "open country"
        elev = np.asarray([float(elevation[c]) for c in cells])
        climb = float(elev.max() - previous_elev)
        drop = float(previous_elev - elev.min())
        if mode == "ship":
            near_shore = float(np.mean([coastal[c] or land[c] for c in cells]))
            notes.append("coasting within sight of land" if near_shore > 0.35
                         else "open water, no land in sight")
        else:
            notes.append(f"through {ground.lower()}")
            if climb > 900.0:
                notes.append(f"a hard climb of {int(round(climb / 100.0) * 100)} m"
                             + (" over a high pass" if elev.max() > 2500.0 else ""))
            elif drop > 900.0:
                notes.append(f"a long descent of {int(round(drop / 100.0) * 100)} m")
            fords = sum(bool(rivers[b]) and not bool(rivers[a])
                        for a, b in zip(cells, cells[1:]))
            if fords == 1:
                notes.append("a river to ford")
            elif fords > 1:
                notes.append(f"{fords} rivers to ford")
            rail = (float(np.mean([rail_code[c] >= 0 for c in cells]))
                    if rail_code is not None else 0.0)
            road = float(np.mean([roads[c] for c in cells]))
            if rail > 0.6:
                notes.append("by rail")
            elif rail > 0.25:
                notes.append("part of the way by rail")
            elif road > 0.6:
                notes.append(_road_words(cells, road_code, "on"))
            elif road > 0.25:
                notes.append(_road_words(cells, road_code, "part"))
            dry = float(np.mean([bool(parched[c]) or float(runoff[c]) <= dry_threshold
                                 for c in cells]))
            if dry > 0.6:
                notes.append("water scarce, carry a reserve")
            if any(coastal[c] for c in cells) and dominant not in (0, 1):
                notes.append("along the coast")
        realm_now = [int(realm[c]) for c in cells if realm[c] >= 0]
        if realm_now and realm_now[-1] != previous_realm:
            notes.append(f"crossed into {realm_name(realm_now[-1])}")
            previous_realm = realm_now[-1]
        passed = []
        for place, xyz in place_cells:
            distance = min(float(grid.great_circle_km(xyz, grid.xyz[c]))
                           for c in cells[::max(1, len(cells) // 12)])
            if distance <= 45.0:
                passed.append(place.get("name", "a settlement"))
        if passed:
            notes.append("passed " + ", ".join(passed[:2]))
        previous_elev = float(elev[-1])
        mid = cells[len(cells) // 2]
        # Degrees, like every other coordinate CartoVox hands out; this was
        # radians, which nothing read until the journey became a CSV.
        lat = round(float(grid.lat2d_deg[mid]), 4) if hasattr(grid, "lat2d_deg") else None
        lon = round(float(grid.lon2d_deg[mid]), 4) if hasattr(grid, "lon2d_deg") else None
        title = (f"Day {first_day + 1}" if last_day - first_day == 1
                 else f"Days {first_day + 1}–{last_day}")
        entries.append({
            "day": first_day + 1, "until": last_day, "title": title,
            "text": "; ".join(notes[:1]).capitalize()
                    + ("; " + "; ".join(notes[1:]) if len(notes) > 1 else "") + ".",
            "ground": ground, "lat": lat, "lon": lon,
            "distance_km": round(_route_distance(grid, cells), 1) if len(cells) > 1 else 0.0,
        })
    if entries:
        entries[-1]["text"] = entries[-1]["text"].rstrip(".") + "; journey's end."
    return entries


def solve_travel_route(world_dir: str, start_id: str, end_id: str,
                       mode: str = "foot", season: str = "annual",
                       profile: str = "balanced",
                       party_size: int = 4, *, year=None, history_branch="canon") -> Dict[str, Any]:
    """Solve and explain a route between two named saved-world settlements."""
    if mode not in MODES:
        raise ValueError("Unknown travel mode")
    if season not in SEASONS:
        raise ValueError("Unknown travel season")
    if profile not in PROFILES:
        raise ValueError("Unknown travel objective")
    party_size = max(1, min(50, int(party_size)))
    from .historical_state import HistoricalState, scene_year, branch_id
    year, history_branch = scene_year(year), branch_id(history_branch)
    temporal = HistoricalState(world_dir, year, history_branch) if year is not None else None
    if temporal and temporal.metadata["status"] == "unavailable":
        raise ValueError(temporal.metadata["note"])
    catalog = travel_places(world_dir, include=(start_id, end_id), **({"year": year, "history_branch": history_branch} if year is not None else {}))
    by_id = {row["id"]: row for row in catalog["places"]}
    if start_id == end_id:
        raise ValueError("Choose two different places")
    if start_id not in by_id or end_id not in by_id:
        if temporal and any((temporal.place(pid) or {}).get("presence") == "absent" for pid in (start_id, end_id)):
            raise ValueError("A route endpoint did not stand in the selected historical year")
        raise ValueError("Unknown route endpoint")
    start_place, end_place = by_id[start_id], by_id[end_id]
    if mode == "ship" and (mode not in start_place["modes"]
                           or mode not in end_place["modes"]):
        raise ValueError("Sailing routes require two ports or near-coastal settlements")

    data_path = os.path.join(world_dir, "world_data.npz")
    if not os.path.isfile(data_path):
        raise FileNotFoundError("This world has no saved simulation grid")
    config = read_json(os.path.join(world_dir, "world_config.json"), {}) or {}
    radius = float(config.get("radius_km") or 6371.0)
    with np.load(data_path, allow_pickle=False) as data:
        land_full = np.asarray(data["land"], dtype=bool)
        elevation_full = np.asarray(data["elevation"], dtype=float)
        h0, w0 = land_full.shape
        factor = max(1, int(math.ceil(max(h0 / 240.0, w0 / 480.0))))
        land_share = _block_mean(land_full, factor)
        land = land_share >= 0.28
        lakes = (_block_mean(np.asarray(data["lake"], dtype=bool), factor) >= 0.24
                 if "lake" in data else np.zeros(land.shape, dtype=bool))
        elevation = _block_mean(elevation_full, factor)
        biome = _block_mode(np.asarray(data["biome_id"]), factor)
        realm = _block_mode(np.asarray(data["realm"]), factor) \
            if "realm" in data else np.full(land.shape, -1, dtype=np.int16)
        rivers = _block_mean(np.asarray(data["is_river"], dtype=bool), factor) > 0.08 \
            if "is_river" in data else np.zeros(land.shape, dtype=bool)
        resources = _block_mode(np.asarray(data["resource_primary_id"]), factor) \
            if "resource_primary_id" in data else np.zeros(land.shape, dtype=np.int16)
        fantasy = _block_mean(np.asarray(data["fantasy_intensity"]), factor) \
            if "fantasy_intensity" in data else np.zeros(land.shape, dtype=float)
        suitability = _block_mean(np.asarray(data["suitability"]), factor) \
            if "suitability" in data else np.zeros(land.shape, dtype=float)
        rockiness = _block_mean(np.asarray(data["soil_rockiness"]), factor) \
            if "soil_rockiness" in data else np.zeros(land.shape, dtype=float)
        current_u = _block_mean(np.asarray(data["current_u"]), factor) \
            if "current_u" in data else np.zeros(land.shape, dtype=float)
        current_v = _block_mean(np.asarray(data["current_v"]), factor) \
            if "current_v" in data else np.zeros(land.shape, dtype=float)
        wind_u = _block_mean(np.asarray(data["wind_u"]), factor) \
            if "wind_u" in data else np.zeros(land.shape, dtype=float)
        wind_v = _block_mean(np.asarray(data["wind_v"]), factor) \
            if "wind_v" in data else np.zeros(land.shape, dtype=float)
        temp_key = ("temp_coldest" if season == "midwinter" else
                    "temp_warmest" if season == "midsummer" else "temp_annual")
        temperature = _block_mean(np.asarray(data[temp_key]), factor)
        runoff_key = f"runoff_{season}_mm"
        runoff = (_block_mean(np.asarray(data[runoff_key]), factor)
                  if runoff_key in data else
                  _block_mean(np.asarray(data.get("runoff_annual_mm",
                                                   data["precip_annual"])), factor))

    h, w = land.shape
    grid = Grid(w, h, radius)
    if temporal:
        realm, _known_realms = temporal.realm_grid(h, w)
        # Historical-only towns use the saved grid's geometry too.
        for place in catalog["places"]:
            place["row"] = int(np.clip((90 - place["lat"]) / 180 * h0, 0, h0 - 1))
            place["col"] = int(((place["lon"] + 180) / 360 * w0) % w0)
    road_code, rail_code = _route_layers(world_dir, h, w, **({"features": temporal.routes} if temporal else {}))
    roads = road_code >= 0
    rails = rail_code >= 0
    if mode == "rail" and not rails.any():
        raise ValueError("No railway is established in this historical year" if temporal else
                         "This world has no railway; draw one with the Road tool")
    gy, gx = np.gradient(elevation)
    dy_m = max(np.pi * radius / h * 1000.0, 1.0)
    dx_m = np.maximum(2.0 * np.pi * radius * np.cos(grid.lat2d) / w * 1000.0, 1.0)
    slope = np.hypot(gy / dy_m, gx / dx_m)

    if mode == "ship":
        passable = ~land
        cell_cost = np.ones_like(elevation, dtype=float)
        # Sea ice and violent magical waters are navigable but costly.
        cell_cost += np.clip((-temperature - 2.0) / 25.0, 0.0, 1.5)
        cell_cost += 0.55 * np.clip(fantasy, 0.0, 1.0)
    else:
        passable = land & ~lakes
        # A rail journey walks to and from the line.
        gait = RAIL_WALK if mode == "rail" else mode
        costs = _land(gait)
        climb = costs["slope"] * np.clip(slope, 0.0, 0.25)
        cell_cost = 1.0 + climb
        cell_cost += costs["rock"] * rockiness
        # Soft waterlogged ground and impassable cold, by trait rather than
        # by name: a caravan is slowed by the going, not by the label.
        from .biome_traits import get_vocabulary
        terrain = get_vocabulary(config.get("biome_vocabulary") or "terran")
        wet = terrain.weight(biome, "waterlogged") * costs["waterlogged"]
        cell_cost += wet
        cell_cost += terrain.weight(biome, "impassable_cold") * costs["cold"]
        cell_cost += np.clip((temperature - 34.0) / 12.0, 0.0, 1.0) * 0.45
        cell_cost += np.clip((-temperature - 12.0) / 22.0, 0.0, 1.0) * 0.7
        wet_scale = np.clip(runoff / max(float(np.nanpercentile(runoff[land], 90))
                                         if land.any() else 1.0, 1.0), 0.0, 2.0)
        if season in {"spring", "autumn"}:
            cell_cost += wet_scale * costs["mud"]
        cell_cost = _road_going(cell_cost, road_code, gait, climb=climb, wet=wet)
        if mode == "rail":
            # On the line a train runs at its own pace: a main line's is the
            # mode's speed, a branch line's slower; off it, the walk's pace
            # in the train's terms.
            walk = cell_cost * (MODES["rail"]["speed_km_day"]
                                / MODES[RAIL_WALK]["speed_km_day"])
            on_line = np.ones_like(walk)
            for index, kind in enumerate(RAIL_KINDS):
                on_line[rail_code == index] = (MODES["rail"]["speed_km_day"]
                                               / RAIL_SPEED_KM_DAY[kind])
            cell_cost = np.where(rails, on_line, walk)
            passable = passable | rails

    def endpoint(place):
        row = int(np.clip(int(place["row"]) // factor, 0, h - 1))
        col = int(int(place["col"]) // factor) % w
        return _nearest(passable, row, col, radius=14 if mode == "ship" else 5)

    start, goal = endpoint(start_place), endpoint(end_place)
    boundary = _realm_boundary_mask(realm, land)
    selected_cost = _profile_cost(
        cell_cost, profile, mode=mode, roads=roads, fantasy=fantasy,
        temperature=temperature, boundary=boundary,
        suitability=suitability, resources=resources, slope=slope)
    path, routing_score = _astar(
        passable, selected_cost, grid, start, goal,
        current_u=current_u if mode == "ship" else None,
        current_v=current_v if mode == "ship" else None)
    distance_km = _route_distance(grid, path)
    effective_distance_km = _path_effective_distance(
        grid, path, cell_cost,
        current_u=current_u if mode == "ship" else None,
        current_v=current_v if mode == "ship" else None)
    speed = float(MODES[mode]["speed_km_day"])
    days = effective_distance_km / speed

    path_realms = [int(realm[cell]) for cell in path if int(realm[cell]) >= 0]
    realm_sequence = []
    for realm_id in path_realms:
        if not realm_sequence or realm_sequence[-1] != realm_id:
            realm_sequence.append(realm_id)
    border_crossings = max(0, len(realm_sequence) - 1)
    summary = _load_json(os.path.join(world_dir, "world_summary.json"), {})
    realm_names = (summary.get("names") or {}).get("realms") or {}
    realm_name = lambda value: str(temporal.realm_names.get(int(value), "Unknown realm") if temporal else
                                  realm_names.get(f"C{int(value) + 1}") or f"Realm {int(value) + 1}")
    border_legs = [
        {"from": realm_name(a), "to": realm_name(b)}
        for a, b in zip(realm_sequence, realm_sequence[1:])
    ]
    path_biomes = np.asarray([int(biome[cell]) for cell in path], dtype=int)
    path_resources = sorted({int(resources[cell]) for cell in path
                             if 0 < int(resources[cell]) < len(RESOURCE_NAMES)})
    hazards = []
    # Named hazards are prose, so they stay keyed by name — but a vocabulary
    # without mangroves simply has no mangrove hazard rather than a KeyError.
    for key, label in (("alpine", "high mountain ground"),
                       ("ice_cap", "permanent ice"),
                       ("marsh", "marsh crossings"),
                       ("swamp", "flooded swamp forest"),
                       ("bog", "bog and fen underfoot"),
                       ("salt_marsh", "tidal salt-marsh creeks"),
                       ("mangrove", "tidal mangrove")):
        if key not in BIOME_INDEX:
            continue
        share = float(np.mean(path_biomes == BIOME_INDEX[key])) if len(path) else 0.0
        if share >= 0.025:
            hazards.append({"label": label, "share": round(share, 3)})
    fantasy_share = float(np.mean([fantasy[cell] > 0.28 for cell in path]))
    if fantasy_share >= 0.02:
        hazards.append({"label": "supernatural exposure", "share": round(fantasy_share, 3)})
    river_crossings = sum(bool(rivers[b]) and not bool(rivers[a])
                          for a, b in zip(path, path[1:])) if mode != "ship" else 0

    elevation_profile = (_elevation_profile(grid, path, elevation)
                         if mode != "ship" else None)
    current_effect = _current_advantage(path, current_u, current_v, mode, w)
    wind_effect = _wind_advantage(path, wind_u, wind_v, mode, w)
    supplies = (_supply_plan(path, grid, mode, party_size, days, biome, runoff,
                             config.get("biome_vocabulary") or "terran",
                             railways=rails if mode == 'rail' else None)
                if mode != "ship" else None)
    nautical_catalog = {**catalog, "_start": start_place, "_end": end_place}
    nautical = (_nautical_plan(
        path, grid, land_share, temperature, fantasy, wind_u, wind_v,
        nautical_catalog, factor, party_size, days, distance_km)
        if mode == "ship" else None)
    if nautical:
        hazards = nautical["hazards"]

    resource_counts: Dict[int, int] = {}
    for cell in path:
        resource_id = int(resources[cell])
        if 0 < resource_id < len(RESOURCE_NAMES):
            resource_counts[resource_id] = resource_counts.get(resource_id, 0) + 1
    market_opportunities = []
    for resource_id, count in sorted(resource_counts.items(),
                                     key=lambda item: item[1], reverse=True):
        resource_name = RESOURCE_NAMES[resource_id]
        market_opportunities.append({
            "source": resource_name,
            "goods": RESOURCE_TRADE_GOODS.get(resource_name, resource_name.lower()),
            "route_share": round(count / max(1, len(path)), 3),
        })
    if not market_opportunities:
        path_biome_counts = np.bincount(path_biomes, minlength=len(BIOME_NAMES))
        dominant = int(np.argmax(path_biome_counts)) if path_biome_counts.size else 0
        from .biome_traits import get_vocabulary
        _goods = get_vocabulary(config.get("biome_vocabulary") or "terran")
        biome_goods = {index: _goods.goods_for(index)
                       for index in range(len(BIOME_NAMES))
                       if _goods.goods_for(index)}
        if dominant in biome_goods:
            market_opportunities.append({
                "source": BIOME_NAMES[dominant], "goods": biome_goods[dominant],
                "route_share": round(float(path_biome_counts[dominant] / max(1, len(path))), 3),
            })

    route_sample = path[::max(1, len(path) // 120)]
    market_stops = []
    for place in catalog["places"]:
        if place["id"] in {start_id, end_id}:
            continue
        row = int(np.clip(int(place["row"]) // factor, 0, h - 1))
        col = int(int(place["col"]) // factor) % w
        distance = min(float(grid.great_circle_km(grid.xyz[row, col], grid.xyz[cell]))
                       for cell in route_sample)
        if distance <= 180.0:
            market_stops.append({
                "id": place["id"], "name": place["name"],
                "realm": place.get("realm"), "distance_from_route_km": round(distance),
                "port": bool(place.get("port")),
            })
    market_stops.sort(key=lambda row: (row["distance_from_route_km"], row["name"]))

    toll_factor = _land(mode)["toll"] if mode in LAND_COSTS else 5.0
    toll_units = border_crossings * toll_factor * max(1, party_size)
    tolls = {
        "border_crossings": int(border_crossings),
        "border_legs": border_legs,
        "estimated_delay_days": round(border_crossings * (
            _land(mode)["delay"] if mode in LAND_COSTS else .28), 1),
        "suggested_trade_units": round(toll_units),
        "pressure": ("none" if border_crossings == 0 else "light" if border_crossings <= 2
                     else "material" if border_crossings <= 5 else "heavy"),
        "note": "Trade units are an abstract authoring budget, not a generated currency or guaranteed tariff.",
    }

    coordinates = _display_coordinates(grid, path)
    journal = _journal(
        path, grid, mode=mode, days=days, biome=biome, elevation=elevation,
        rivers=rivers, realm=realm, roads=roads, runoff=runoff, land=land,
        places=[p for p in catalog["places"] if p["id"] not in {start_id, end_id}],
        factor=factor, realm_name=realm_name,
        vocabulary=config.get("biome_vocabulary") or "terran",
        road_code=road_code, rail_code=rail_code)
    primary_cells = set(path)
    alternatives = []
    for alternate_profile in PROFILES:
        if alternate_profile == profile:
            continue
        alternate_cost = _profile_cost(
            cell_cost, alternate_profile, mode=mode, roads=roads,
            fantasy=fantasy, temperature=temperature, boundary=boundary,
            suitability=suitability, resources=resources, slope=slope)
        alternate_path, alternate_routing_score = _astar(
            passable, alternate_cost, grid, start, goal,
            current_u=current_u if mode == "ship" else None,
            current_v=current_v if mode == "ship" else None)
        alternate_effective_distance_km = _path_effective_distance(
            grid, alternate_path, cell_cost,
            current_u=current_u if mode == "ship" else None,
            current_v=current_v if mode == "ship" else None)
        alternate_realms = [int(realm[cell]) for cell in alternate_path
                            if int(realm[cell]) >= 0]
        compressed = []
        for realm_id in alternate_realms:
            if not compressed or compressed[-1] != realm_id:
                compressed.append(realm_id)
        alternative_cells = set(alternate_path)
        shared = len(primary_cells & alternative_cells) / max(1, len(primary_cells | alternative_cells))
        alternate_profile_elevation = (_elevation_profile(grid, alternate_path, elevation)
                                       if mode != "ship" else None)
        alternatives.append({
            "profile": alternate_profile,
            "profile_label": PROFILES[alternate_profile]["label"],
            "description": PROFILES[alternate_profile]["description"],
            "distance_km": round(_route_distance(grid, alternate_path), 1),
            "effective_distance_km": round(alternate_effective_distance_km, 1),
            "routing_score": round(alternate_routing_score, 1),
            "travel_days": round(alternate_effective_distance_km / speed, 1),
            "border_crossings": max(0, len(compressed) - 1),
            "road_share": (round(float(np.mean([roads[cell] for cell in alternate_path])), 3)
                           if mode != "ship" else None),
            "ascent_m": (alternate_profile_elevation["ascent_m"]
                         if alternate_profile_elevation else None),
            "route_difference_pct": round((1.0 - shared) * 100),
            "route": {"type": "LineString",
                      "coordinates": _display_coordinates(grid, alternate_path)},
        })
    return {
        "start": start_place,
        "end": end_place,
        "mode": mode,
        "mode_label": MODES[mode]["label"],
        "season": season,
        "season_label": SEASONS[season],
        "profile": profile,
        "profile_label": PROFILES[profile]["label"],
        "profile_description": PROFILES[profile]["description"],
        "party_size": party_size,
        "year": year,
        "history_branch": history_branch,
        "history": temporal.metadata if temporal else {"status": "current", "basis": "current_world", "year": None,
                    "branch_id": history_branch, "note": "No year selected; using the current saved world."},
        "distance_km": round(distance_km, 1),
        "effective_distance_km": round(effective_distance_km, 1),
        "routing_score": round(routing_score, 1),
        "travel_days": round(days, 1),
        "border_crossings": int(border_crossings),
        "river_crossings": int(river_crossings),
        "road_share": (round(float(np.mean([roads[cell] for cell in path])), 3)
                       if mode != "ship" else None),
        # Which roads and railways the route runs on, by share of its length.
        "route_kinds": (_route_kinds_along(path, road_code, rail_code)
                        if mode != "ship" else []),
        "rail_share": (round(float(np.mean([rails[cell] for cell in path])), 3)
                       if mode == "rail" else None),
        "hazards": hazards,
        "resources_encountered": [RESOURCE_NAMES[index] for index in path_resources],
        "elevation_profile": elevation_profile,
        "current_advantage": current_effect,
        "wind_advantage": wind_effect,
        "nautical": nautical,
        "supplies": supplies,
        "border_legs": border_legs if mode != "ship" else [],
        "tolls": tolls if mode != "ship" and not temporal else None,
        "market_opportunities": market_opportunities[:6] if not temporal else [],
        "market_stops": market_stops[:10] if not temporal else [],
        "journal": journal,
        "alternatives": alternatives,
        "route": {"type": "LineString", "coordinates": coordinates},
        "grid_note": (
            f"Solved on a {w}×{h} story-scale routing grid derived from the "
            f"saved {w0}×{h0} simulation; estimates preserve major terrain, "
            "water, roads, seasons, realms and currents."),
    }
