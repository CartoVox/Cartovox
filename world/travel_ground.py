"""Travel grid preparation, road costs and spherical route search."""

from __future__ import annotations

import math
import os
from typing import Any, Dict, List, Mapping, Tuple

import numpy as np

from .graph_routes import shortest_paths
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
from world.travel_inputs import _load_json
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
    goal_xyz = grid.xyz[goal]

    def heuristic(node):
        row, col = divmod(node, w)
        # Keep Travel's established heuristic and physical edge model.
        return 0.5 * float(grid.great_circle_km(grid.xyz[row, col], goal_xyz))

    offsets = ((-1, -1), (-1, 0), (-1, 1), (0, -1),
               (0, 1), (1, -1), (1, 0), (1, 1))

    def neighbors(node):
        row, col = divmod(node, w)
        for dy, dx in offsets:
            rr, cc = row + dy, (col + dx) % w
            if rr < 0 or rr >= h or not passable[rr, cc]:
                continue
            # The router skips settled targets before measuring an edge.
            yield rr * w + cc, lambda start=(row, col), end=(rr, cc): _edge_cost_km(
                grid, start, end, cell_cost, current_u, current_v)

    routes = shortest_paths(h * w, [start_i], neighbors, goal=goal_i,
                            heuristic=heuristic)
    distance, parent = routes.distance, routes.previous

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
