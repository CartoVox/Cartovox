"""Travel grid preparation, road costs and spherical route search."""

from __future__ import annotations

import math
from typing import Any, Dict, List, Mapping, Tuple

import numpy as np

from .route_kinds import (
    RAIL_KINDS,
    ROAD_KIND_PRIORITY,
    ROAD_KIND_SLOPE_RELIEF,
    ROAD_KIND_WET_RELIEF,
    rail_kind,
    road_factor,
    road_kind,
)
from .sphere import Grid
from world.travel_settings import MODES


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
        from .transport_facts import saved_transport_features
        features = saved_transport_features(world_dir)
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
                       rail_code: np.ndarray, *, weights=None) -> List[Dict[str, Any]]:
    """Infrastructure shares, weighted by traversed distance when supplied."""
    weights = np.ones(len(path)) if weights is None else np.asarray(weights)
    total = float(weights.sum()) or 1.
    counts: Dict[Tuple[str, str], float] = {}
    for cell, weight in zip(path, weights):
        if rail_code[cell] >= 0:
            kind = RAIL_KINDS[int(rail_code[cell])]
            key = ("railway", kind)
        elif road_code[cell] >= 0:
            key = ("road", ROAD_KIND_PRIORITY[int(road_code[cell])])
        else:
            continue
        counts[key] = counts.get(key, 0) + float(weight)
    from .route_kinds import route_label
    return [{"type": kind_type, "kind": kind, "label": route_label(kind_type, kind),
             "share": round(count / total, 3)}
            for (kind_type, kind), count in sorted(counts.items(), key=lambda item: -item[1])]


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
    directional = _current_factor(grid, start, end, current_u, current_v)
    return edge_km * 0.5 * (
        float(cell_cost[row, col]) + float(cell_cost[rr, cc])) * directional


def _current_factor(grid, start, end, current_u, current_v, bearing=None):
    """A sailed step's time against still water. ``bearing`` is the way the
    step runs, (east, north), where that is not from cell to cell (a drawn
    line, world/travel_drawn.py)."""
    if current_u is None or current_v is None:
        return 1.
    if bearing is not None:
        east, north = bearing
    elif hasattr(grid, "bearing"):
        east, north = grid.bearing(start, end)
    else:
        # The same spherical bearing for callers providing a simulation Grid.
        row, col = start
        rr, cc = end
        delta = grid.lon[cc] - grid.lon[col]
        east = math.cos(grid.lat[rr]) * math.sin(delta)
        north = math.cos(grid.lat[row]) * math.sin(grid.lat[rr]) - math.sin(grid.lat[row]) * math.cos(grid.lat[rr]) * math.cos(delta)
        norm = math.hypot(east, north) or 1.
        east, north = east / norm, north / norm
    u, v = float(current_u[start]), float(current_v[start])
    if not math.isfinite(u) or not math.isfinite(v):
        raise ValueError("Saved current directions must be finite")
    norm = math.hypot(u, v)
    if norm <= 1e-9:
        return 1.
    alignment = (u * east + v * north) / norm
    return 1. - .23 * min(1., max(-1., alignment))


def _path_effective_distance(grid: Grid, path: List[Tuple[int, int]],
                             cell_cost: np.ndarray, current_u=None,
                             current_v=None, *, edge_factor=None) -> float:
    """Evaluate a chosen path with the common physical movement model."""
    return float(_physical_edge_costs(grid, path, cell_cost, current_u, current_v,
                                      edge_factor=edge_factor).sum())


def _edge_distances(grid, path):
    """Each step's km: from cell to cell on a found route, along the line
    itself on a drawn one (world/travel_drawn.py ``DrawnPath``)."""
    drawn = getattr(path, "edge_km", None)
    if drawn is not None:
        return drawn
    if len(path) < 2:
        return np.empty(0)
    cells = np.asarray(path, dtype=int)
    xyz = grid.xyz[cells[:, 0], cells[:, 1]]
    return np.asarray(grid.great_circle_km(xyz[:-1], xyz[1:]))


def _physical_edge_costs(grid, path, cell_cost, current_u=None, current_v=None, *,
                         edge_factor=None):
    """Each step's effective km; ``edge_factor(a, b)`` is a directional
    multiplier in place of the sea currents (a flyer's wind, a river's
    current)."""
    if len(path) < 2:
        return np.empty(0)
    cells = np.asarray(path, dtype=int)
    cost = cell_cost[cells[:, 0], cells[:, 1]]
    effective = _edge_distances(grid, path) * .5 * (cost[:-1] + cost[1:])
    if edge_factor is not None:
        effective *= [edge_factor(a, b) for a, b in zip(path, path[1:])]
    elif current_u is not None and current_v is not None:
        effective *= [_current_factor(grid, a, b, current_u, current_v) for a, b in zip(path, path[1:])]
    return effective


def _edge_factors(edge_factor, path):
    """Each step's directional multiplier, by the way a drawn line runs."""
    bearings = getattr(path, "bearings", None)
    if bearings is None:
        return [edge_factor(a, b) for a, b in zip(path, path[1:])]
    return [edge_factor(a, b, bearing) for a, b, bearing in zip(path, path[1:], bearings)]


def _cell_distance_weights(grid, path):
    weights = np.zeros(len(path))
    edge = _edge_distances(grid, path) / 2
    weights[:-1] += edge
    weights[1:] += edge
    return weights


class TravelRouteUnavailable(ValueError):
    """The saved travel surface has no path between the requested places."""


def _astar(passable: np.ndarray, cell_cost: np.ndarray, grid: Grid,
           start: Tuple[int, int], goal: Tuple[int, int],
           current_u=None, current_v=None, *, router=None,
           edge_factor=None, min_factor=1.) -> Tuple[List[Tuple[int, int]], float]:
    from .travel_geometry import travel_router
    router = router if router is not None else travel_router(grid, passable)
    currents = current_u is not None and current_v is not None
    multiplier = (lambda a, b: _current_factor(grid, a, b, current_u, current_v)) if currents else None
    bound = .77 if currents else 1.
    if edge_factor is not None:
        multiplier, bound = edge_factor, min_factor
    path = router.solve(cell_cost, start, goal, edge_multiplier=multiplier,
                        min_multiplier=bound)
    if path is None:
        raise TravelRouteUnavailable("No route connects those places in this travel mode")
    return path, _path_effective_distance(grid, path, cell_cost, current_u, current_v,
                                          edge_factor=edge_factor)


#: The sailing search's bounds on a step's multiplier
#: (world/decision_routing.py ``sailing_cost_surface``).
SAILING_FACTOR_BOUNDS = (.55, 1.75)


def _sailing_factor(grid, wind_u, wind_v, current_u, current_v, current_scale):
    """The sailing search's directional step multiplier, as a function of
    two cells: the wind and current along the step, the wind read against
    12 m/s and the current against ``current_scale``. The planner's flying
    and river-boat journeys use it so a single journey and the reach map
    (world/travel_reach.py), which runs that search, time a step alike."""
    low, high = SAILING_FACTOR_BOUNDS

    def factor(left, right, bearing=None):
        east, north = grid.bearing(left, right) if bearing is None else bearing
        wind = max(-1., min(1., (.5 * (wind_u[left] + wind_u[right]) * east
                                 + .5 * (wind_v[left] + wind_v[right]) * north) / 12.))
        current = max(-1., min(1., (.5 * (current_u[left] + current_u[right]) * east
                                    + .5 * (current_v[left] + current_v[right]) * north) / current_scale))
        return max(low, min(high, 1. - .28 * wind - .22 * current))
    return factor


def _route_distance(grid: Grid, path: List[Tuple[int, int]]) -> float:
    return float(_edge_distances(grid, path).sum())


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
        return cost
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
    # Preference floors are separate from elapsed time. A* derives its lower
    # bound from the actual selected costs and any current assistance.
    return np.clip(cost, 0.55, None)
