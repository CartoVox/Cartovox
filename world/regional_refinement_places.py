"""Realms, roads and city plans on a refined child map's ground.

A refinement (world/regional_refinement.py) re-simulates a child map's
terrain, rivers and climate on a grid 2 to 16 times finer than its world.
The world's realms, roads and towns were placed on the coarse grid; this
module sets them on the refined ground, under the same rule the rest of the
refinement keeps: the world decides *what* and *where to within a cell*,
the fine ground decides the exact line, and at the window's rim everything
meets the world outside it.

* **Realm borders.** A fine cell whose parent cell and all eight around it
  belong to one realm keeps it, and so does the fine cell at the centre of
  every parent land cell, so a realm one parent cell wide keeps its ground.
  In the band of parent cells along a border,
  the realms grow outward from those cores across the fine ground at a
  cost, and the cost is high on ridges and across rivers, so where two
  fronts meet -- the border -- is where the ground divides them. A fine cell
  can only take a realm its parent cell or a neighbour has, so a border
  moves at most one parent cell. The window's outer ring of parent cells
  keeps the world's realms exactly, so borders leave the window where the
  world's do.
* **Roads.** Every world road crossing the window is routed again on the
  fine ground between the same two places: a town at its refined site, or
  the exact point where the world's road crosses the window's rim, so a
  road entering the window stays joined to the world outside. The cost is
  the world's own road cost (slope, height, river crossings, water) read on
  the fine ground, and the route stays within a corridor of the world's
  line, so it is the same road, choosing its valleys and fords.
* **City plans.** A capital or seat on a refined map is planned
  (world/city_plans.py) from the refined cells around its refined site:
  its coast, river, lake shore and relief at the fine cell size.
"""

from __future__ import annotations

import heapq
import math
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

import numpy as np

from . import downscale as ds

#: Border costs: a fine cell costs 1 to cross, plus this much on a ridge
#: crest (scaled by how far it stands above its surroundings) and this much
#: on a river (scaled by its size), and a lake is not crossed at all.
BORDER_RIDGE_COST = 8.0
BORDER_RIVER_COST = 12.0
#: A crest is a cell standing this many standard deviations of local
#: relief above the mean of the ground within one parent cell of it.
CREST_SIGMA = 0.6

#: Roads: how far from the world's line a refined road may run, in parent
#: cells, and the road costs on the fine ground (the world's own terms in
#: world/settlement.py `_cost_field`, with slope read at the fine cell).
ROAD_CORRIDOR_CELLS = 1.25
ROAD_SLOPE_COST = 22.0
ROAD_SLOPE_FULL = 0.12
ROAD_HEIGHT_COST = 6.0
ROAD_RIVER_COST = 3.0
ROAD_WATER_COST = 260.0
ROAD_MAX_EXPANSIONS = 400_000


def _neighbourhood(field: np.ndarray, reducer) -> np.ndarray:
    padded = np.pad(field, 1, mode="edge")
    height, width = field.shape
    stack = [padded[1 + dy:1 + dy + height, 1 + dx:1 + dx + width]
             for dy in (-1, 0, 1) for dx in (-1, 0, 1)]
    return reducer(np.stack(stack), axis=0)


def _box_mean(field: np.ndarray, radius: int) -> np.ndarray:
    """Mean over a (2r+1) square, edges repeated, by summed-area table."""
    radius = max(1, int(radius))
    padded = np.pad(np.asarray(field, dtype=float), radius, mode="edge")
    table = np.pad(padded.cumsum(0).cumsum(1), ((1, 0), (1, 0)))
    size = 2 * radius + 1
    height, width = field.shape
    total = (table[size:size + height, size:size + width] - table[:height, size:size + width]
             - table[size:size + height, :width] + table[:height, :width])
    return total / (size * size)


def crest_strength(z: np.ndarray, land: np.ndarray, factor: int) -> np.ndarray:
    """How much each fine cell stands out as a ridge, 0 to 1.

    The height above the mean of the ground within one parent cell, in
    units of that ground's spread: a divide between two valleys stands
    well above both.
    """
    radius = max(1, factor // 2 + 1)
    mean = _box_mean(z, radius)
    spread = np.sqrt(np.maximum(_box_mean(z * z, radius) - mean * mean, 0.0))
    above = (z - mean) / np.maximum(spread, 1.0)
    return np.where(land, np.clip(above / (2.0 * CREST_SIGMA), 0.0, 1.0), 0.0)


# ---------------------------------------------------------------------------
# Realm borders
# ---------------------------------------------------------------------------

def refine_realms(coarse_realm: np.ndarray, factor: int, z: np.ndarray, land: np.ndarray,
                  lake: np.ndarray, rivers: np.ndarray, drainage: np.ndarray,
                  step_km: Sequence[np.ndarray], dy_km: float,
                  coarse_land: Optional[np.ndarray] = None) -> np.ndarray:
    """Each fine cell's realm (-1: none), borders set on the fine ground."""
    coarse = np.asarray(coarse_realm, dtype=np.int64)
    rows, cols = coarse.shape
    shape = z.shape
    home = ds._expand(coarse, factor)
    # The realms a fine cell may take: its parent cell's and its eight
    # neighbours', as (9, H, W) candidates.
    padded = np.pad(coarse, 1, mode="edge")
    candidates = np.stack([ds._expand(padded[1 + dy:1 + dy + rows, 1 + dx:1 + dx + cols], factor)
                           for dy in (-1, 0, 1) for dx in (-1, 0, 1)])
    uniform = (candidates == home[None]).all(axis=0)
    # The window's outer ring keeps the world's realms: borders leave the
    # window where the world's do.
    rim = np.zeros((rows, cols), dtype=bool)
    rim[0, :] = rim[-1, :] = rim[:, 0] = rim[:, -1] = True
    # Every parent land cell keeps its realm at its centre: without it a
    # realm one or two parent cells wide, which has no uniform core, would
    # be grown over by its neighbours.
    centre = np.zeros(shape, dtype=bool)
    if coarse_land is not None:
        middle = factor // 2
        centre[middle::factor, middle::factor] = np.asarray(coarse_land, dtype=bool)
        centre &= land & ~lake
    pinned = uniform | ds._expand(rim, factor).astype(bool) | ~land | centre
    out = np.where(land, home, -1)
    band = land & ~pinned
    if not band.any():
        return out.astype(np.int32)

    crest = crest_strength(z, land, factor)
    size = np.zeros(shape)
    if rivers.any():
        smallest = float(drainage[rivers].min())
        size = np.where(rivers, np.clip(np.log10(np.maximum(drainage, smallest)
                                                 / max(smallest, 1e-6)) / 2.0 + 0.5, 0.5, 1.0), 0.0)
    cost = 1.0 + BORDER_RIDGE_COST * crest + BORDER_RIVER_COST * size
    cost = np.where(lake, np.inf, cost)

    height, width = shape
    flat_cost = cost.ravel().tolist()
    flat_band = band.ravel()
    flat_out = out.ravel().copy()
    band_cells = np.flatnonzero(flat_band)
    allowed: Dict[int, frozenset] = {
        int(index): frozenset(values) for index, values in
        zip(band_cells.tolist(), candidates.reshape(9, -1)[:, band_cells].T.tolist())}
    settled = (~flat_band).tolist()
    steps = [(np.asarray(step, dtype=float) / dy_km).ravel().tolist() for step in step_km]
    offsets = ((-1, -1), (-1, 0), (-1, 1), (0, -1), (0, 1), (1, -1), (1, 0), (1, 1))
    # Multi-source Dijkstra: each band cell takes the realm that reaches it
    # at least cost, among the realms it may take. Seeds are the pinned
    # land cells beside the band.
    grown = _neighbourhood(band, np.max) & land & pinned
    heap: List[Tuple[float, int, int]] = [
        (0.0, int(flat_out[index]), int(index)) for index in np.flatnonzero(grown.ravel())]
    heapq.heapify(heap)
    best = [math.inf] * z.size
    pop, push = heapq.heappop, heapq.heappush
    while heap:
        spent, realm, index = pop(heap)
        if flat_band[index]:
            if settled[index]:
                continue
            settled[index] = True
            flat_out[index] = realm
        row, col = divmod(index, width)
        here = flat_cost[index]
        for k, (dy, dx) in enumerate(offsets):
            r, c = row + dy, col + dx
            if r < 0 or r >= height or c < 0 or c >= width:
                continue
            other = r * width + c
            if settled[other] or realm not in allowed[other]:
                continue
            there = flat_cost[other]
            if there == math.inf:
                continue
            value = spent + 0.5 * (here + there) * steps[k][index]
            if value < best[other]:
                best[other] = value
                push(heap, (value, realm, other))
    return flat_out.reshape(shape).astype(np.int32)


def _borders(owner: np.ndarray, land: np.ndarray) -> np.ndarray:
    """Land cells beside a land cell of another realm (4-neighbours)."""
    out = np.zeros(owner.shape, dtype=bool)
    east = (owner[:, 1:] != owner[:, :-1]) & land[:, 1:] & land[:, :-1]
    south = (owner[1:, :] != owner[:-1, :]) & land[1:, :] & land[:-1, :]
    out[:, 1:] |= east
    out[:, :-1] |= east
    out[1:, :] |= south
    out[:-1, :] |= south
    return out


def realm_agreement(fine_realm: np.ndarray, coarse_realm: np.ndarray, factor: int, fine,
                    z: np.ndarray, land: np.ndarray, rivers: np.ndarray,
                    dy_km: float) -> Dict[str, Any]:
    """Do the refined borders keep the world's realms and follow the ground?

    * the share of fine land cells in their parent cell's realm;
    * the share of border cells on a ridge crest or a river, for the
      refined borders and for the world's (its cell edges drawn at the fine
      size), with the share of all land that is one -- what a border drawn
      anywhere would score;
    * how far a refined border lies from the world's, in km.
    """
    home_all = ds._expand(np.asarray(coarse_realm, dtype=np.int64), factor)
    home = home_all[fine]
    owner = np.asarray(fine_realm)[fine]
    ground = land[fine]
    if not ground.any():
        return {}
    near = ((crest_strength(z, land, factor) >= 0.5) | rivers)[fine]
    refined = _borders(owner, ground)
    parent = _borders(home, ground)
    out: Dict[str, Any] = {
        "same_as_parent_cell_share": round(float(np.mean(owner[ground] == home[ground])), 4),
        "chance_on_ridge_or_river_share": round(float(near[ground].mean()), 3),
    }
    if parent.any():
        out["parent_border_on_ridge_or_river_share"] = round(float(near[parent].mean()), 3)
    if refined.any():
        out["refined_border_on_ridge_or_river_share"] = round(float(near[refined].mean()), 3)
    if parent.any() and refined.any():
        try:
            import cv2
            # To the world's borders anywhere in the window, not only
            # inside the child map: one just past its edge still counts.
            world_borders = _borders(home_all, land)
            distance = cv2.distanceTransform(np.where(world_borders, 0, 255).astype(np.uint8),
                                             cv2.DIST_L2, 5)[fine]
            values = distance[refined] * dy_km
            out["border_offset_p95_km"] = round(float(np.percentile(values, 95)), 2)
            out["border_offset_max_km"] = round(float(values.max()), 2)
            out["parent_cell_km"] = round(dy_km * factor, 2)
        except ImportError:  # pragma: no cover - cv2 ships with the app
            pass
    return out


def realm_rings(fine_realm: np.ndarray, value: int, window: Mapping[str, Any]) -> List[list]:
    """A realm's outline on the refined grid, as [lon, lat] rings.

    Rings are traced round the realm's fine cells inside the window; where
    the realm runs on past the window, the ring runs along the window's rim,
    which lies outside the child map and is never seen.
    """
    from .realm_shapes import _rings, _simplify

    mask = np.asarray(fine_realm) == int(value)
    if not mask.any():
        return []
    factor = int(window["factor"])
    rings = []
    for ring in _rings(mask):
        simple = _simplify([(float(y), float(x)) for y, x in ring], 0.6)
        if len(simple) < 3:
            continue
        rings.append([[round(-180.0 + (window["col0"] + x / factor) * window["dlon"], 4),
                       round(90.0 - (window["row0"] + y / factor) * window["dlat"], 4)]
                      for y, x in simple])
    return rings


# ---------------------------------------------------------------------------
# Roads
# ---------------------------------------------------------------------------

def _to_fine(window: Mapping[str, Any], lon: float, lat: float,
             near: Optional[float] = None) -> Tuple[float, float]:
    """A longitude/latitude as continuous fine-grid (row, col); cell k spans [k, k+1).

    The longitude is taken nearest the window's middle, or nearest `near`.
    """
    factor = int(window["factor"])
    middle = (-180.0 + (window["col0"] + window["col1"]) / 2.0 * window["dlon"]
              if near is None else float(near))
    lon = float(lon)
    while lon < middle - 180.0:
        lon += 360.0
    while lon > middle + 180.0:
        lon -= 360.0
    return (((90.0 - float(lat)) / window["dlat"] - window["row0"]) * factor,
            ((lon + 180.0) / window["dlon"] - window["col0"]) * factor)


def _joined_at_seam(lines: Sequence[Sequence[Sequence[float]]]) -> List[list]:
    """A road's lines with the cuts at +/-180 longitude closed again.

    A saved road is cut where it crosses the date line (world/line_geometry
    `split_longitude`): one line ends on one side of the seam where the next
    begins on the other. A child map is one frame across the seam, and near
    the poles one is wide enough to hold it often, so the road is routed as
    the one path it is rather than as two met at a forced point.
    """
    out: List[list] = []
    for line in lines:
        line = [list(point) for point in line]
        if out and line:
            (end_lon, end_lat), (start_lon, start_lat) = out[-1][-1], line[0]
            if (abs(abs(end_lon) - 180.0) < 1e-9 and abs(end_lon + start_lon) < 1e-9
                    and abs(end_lat - start_lat) < 1e-9):
                out[-1].extend(line[1:])
                continue
        out.append(line)
    return out


def _line_to_fine(window: Mapping[str, Any], line) -> List[Tuple[float, float]]:
    """A polyline in fine coordinates, unwrapped along the line.

    The first point is taken nearest the window's middle as `_to_fine` does;
    each next one nearest the point before it, so a line crossing the seam,
    or running more than half way round a polar circle, stays one line.
    """
    reference = -180.0 + (window["col0"] + window["col1"]) / 2.0 * window["dlon"]
    points: List[Tuple[float, float]] = []
    for lon, lat in line:
        lon = float(lon)
        while lon < reference - 180.0:
            lon += 360.0
        while lon > reference + 180.0:
            lon -= 360.0
        points.append(_to_fine(window, lon, lat, near=lon))
        reference = lon
    return points


def _to_lonlat(window: Mapping[str, Any], row: float, col: float) -> List[float]:
    factor = int(window["factor"])
    lon = -180.0 + (window["col0"] + col / factor) * window["dlon"]
    return [round(((lon + 180.0) % 360.0) - 180.0, 5),
            round(90.0 - (window["row0"] + row / factor) * window["dlat"], 5)]


def _clip_pieces(points: Sequence[Tuple[float, float]], height: float, width: float):
    """The runs of a polyline inside [0, height) x [0, width).

    Each run is (points, starts_at_rim, ends_at_rim); a rim end is the exact
    point where the line crosses the window's edge.
    """
    pieces = []
    current: List[Tuple[float, float]] = []
    start_rim = False
    eps = 1e-6
    for (y0, x0), (y1, x1) in zip(points[:-1], points[1:]):
        # Liang-Barsky clip of one segment.
        dy, dx = y1 - y0, x1 - x0
        t0, t1 = 0.0, 1.0
        ok = True
        for p, q in ((-dy, y0), (dy, height - eps - y0), (-dx, x0), (dx, width - eps - x0)):
            if abs(p) < 1e-12:
                if q < 0:
                    ok = False
                    break
                continue
            r = q / p
            if p < 0:
                t0 = max(t0, r)
            else:
                t1 = min(t1, r)
        if not ok or t0 > t1:
            if current:
                pieces.append((current, start_rim, True))
                current = []
            continue
        a = (y0 + t0 * dy, x0 + t0 * dx)
        b = (y0 + t1 * dy, x0 + t1 * dx)
        if not current:
            current = [a]
            start_rim = t0 > 0.0
        elif t0 > 0.0:
            # Re-entered after leaving (the previous run was closed above).
            pieces.append((current, start_rim, True))
            current = [a]
            start_rim = True
        current.append(b)
        if t1 < 1.0:
            pieces.append((current, start_rim, True))
            current = []
    if current:
        pieces.append((current, start_rim, False))
    return [piece for piece in pieces if len(piece[0]) >= 2]


def road_cost(z: np.ndarray, land: np.ndarray, lake: np.ndarray, rivers: np.ndarray,
              dy_km: float, dx_km: np.ndarray) -> np.ndarray:
    """The world's road cost (world/settlement.py `_cost_field`) on fine ground."""
    gy, gx = np.gradient(z)
    slope = np.hypot(gy / (dy_km * 1000.0), gx / (np.asarray(dx_km)[:, None] * 1000.0))
    t = np.clip((z - 700.0) / 2500.0, 0.0, 1.0)
    cost = (1.0 + ROAD_SLOPE_COST * np.clip(slope / ROAD_SLOPE_FULL, 0.0, 1.0)
            + ROAD_HEIGHT_COST * t * t * (3.0 - 2.0 * t) + ROAD_RIVER_COST * rivers)
    return np.where(land & ~lake, cost, ROAD_WATER_COST)


def _polyline_distance(shape, box, points, dy_km: float, dx_km: np.ndarray) -> np.ndarray:
    """Distance in km from each cell of `box` to a polyline in fine coords."""
    top, bottom, left, right = box
    yy, xx = np.mgrid[top:bottom, left:right].astype(float)
    yy += 0.5
    xx += 0.5
    dx = np.asarray(dx_km)[np.clip(np.arange(top, bottom), 0, len(dx_km) - 1)][:, None]
    best = np.full(yy.shape, np.inf)
    for (ay, ax), (by, bx) in zip(points[:-1], points[1:]):
        vy, vx = by - ay, bx - ax
        length = vy * vy + vx * vx
        t = np.zeros_like(yy) if length <= 0 else np.clip(
            ((yy - ay) * vy + (xx - ax) * vx) / length, 0.0, 1.0)
        distance = np.hypot((yy - (ay + t * vy)) * dy_km, (xx - (ax + t * vx)) * dx)
        np.minimum(best, distance, out=best)
    return best


def _shortest_path(cost: np.ndarray, allowed: np.ndarray, start: Tuple[int, int],
                   goal: Tuple[int, int], dy_km: float, dx_km: np.ndarray):
    """A* over the allowed cells, 8-connected, steps in km; None if cut off."""
    height, width = cost.shape
    flat_cost = cost.ravel().tolist()
    flat_allowed = allowed.ravel().tolist()
    dx = np.asarray(dx_km, dtype=float).tolist()
    start_index = start[0] * width + start[1]
    goal_index = goal[0] * width + goal[1]
    gy, gx = goal
    came: Dict[int, int] = {start_index: -1}
    spent = {start_index: 0.0}
    heap = [(0.0, start_index)]
    offsets = ((-1, -1), (-1, 0), (-1, 1), (0, -1), (0, 1), (1, -1), (1, 0), (1, 1))
    expansions = 0
    closed = set()
    while heap:
        _estimate, index = heapq.heappop(heap)
        if index in closed:
            continue
        if index == goal_index:
            break
        closed.add(index)
        expansions += 1
        if expansions > ROAD_MAX_EXPANSIONS:
            return None
        row, col = divmod(index, width)
        here = flat_cost[index]
        for dy, dx_ in offsets:
            r, c = row + dy, col + dx_
            if r < 0 or r >= height or c < 0 or c >= width:
                continue
            other = r * width + c
            if not flat_allowed[other] or other in closed:
                continue
            step = math.hypot(dy * dy_km, dx_ * dx[row])
            value = spent[index] + 0.5 * (here + flat_cost[other]) * step
            if value < spent.get(other, math.inf):
                spent[other] = value
                came[other] = index
                remaining = math.hypot((r - gy) * dy_km, (c - gx) * dx[r])
                heapq.heappush(heap, (value + remaining, other))
    if goal_index not in came:
        return None
    path = []
    index = goal_index
    while index >= 0:
        path.append(divmod(index, width))
        index = came[index]
    return path[::-1], spent[goal_index]


def _simplify_line(points: List[Tuple[float, float]], tolerance: float) -> List[Tuple[float, float]]:
    """Douglas-Peucker, ends fixed."""
    if len(points) < 3:
        return list(points)
    keep = [False] * len(points)
    keep[0] = keep[-1] = True
    stack = [(0, len(points) - 1)]
    while stack:
        first, last = stack.pop()
        (ay, ax), (by, bx) = points[first], points[last]
        vy, vx = by - ay, bx - ax
        length = math.hypot(vy, vx)
        worst, at = 0.0, -1
        for index in range(first + 1, last):
            py, px = points[index]
            if length < 1e-12:
                distance = math.hypot(py - ay, px - ax)
            else:
                distance = abs(vx * (py - ay) - vy * (px - ax)) / length
            if distance > worst:
                worst, at = distance, index
        if at >= 0 and worst > tolerance:
            keep[at] = True
            stack.append((first, at))
            stack.append((at, last))
    return [point for point, kept in zip(points, keep) if kept]


def _chaikin(points: List[Tuple[float, float]]) -> List[Tuple[float, float]]:
    """One pass of corner cutting, ends fixed: a road turns, it does not kink."""
    if len(points) < 3:
        return list(points)
    out = [points[0]]
    for (ay, ax), (by, bx) in zip(points[:-1], points[1:]):
        out.append((0.75 * ay + 0.25 * by, 0.75 * ax + 0.25 * bx))
        out.append((0.25 * ay + 0.75 * by, 0.25 * ax + 0.75 * bx))
    out[1] = points[0]
    out[-1] = points[-1]
    return _dedupe(out)


def _dedupe(points):
    out = [points[0]]
    for point in points[1:]:
        if point != out[-1]:
            out.append(point)
    return out


def _line_cost(cost: np.ndarray, points, dy_km: float, dx_km: np.ndarray):
    """A line's cost and length over the fine ground, sampled every half cell."""
    height, width = cost.shape
    total = length = 0.0
    crossings = 0
    previous_water = None
    for (ay, ax), (by, bx) in zip(points[:-1], points[1:]):
        steps = max(1, int(math.ceil(2.0 * math.hypot(by - ay, bx - ax))))
        for k in range(steps):
            y0 = ay + (by - ay) * k / steps
            x0 = ax + (bx - ax) * k / steps
            y1 = ay + (by - ay) * (k + 1) / steps
            x1 = ax + (bx - ax) * (k + 1) / steps
            row = int(min(max((y0 + y1) / 2, 0), height - 1))
            col = int(min(max((x0 + x1) / 2, 0), width - 1))
            piece = math.hypot((y1 - y0) * dy_km, (x1 - x0) * float(dx_km[row]))
            total += piece * float(cost[row, col])
            length += piece
    return total, length


def refine_roads(roads: Sequence[Mapping[str, Any]], window: Mapping[str, Any],
                 z: np.ndarray, land: np.ndarray, lake: np.ndarray, rivers: np.ndarray,
                 dy_km: float, dx_km: np.ndarray, sites: Mapping[str, Any]) -> List[Dict[str, Any]]:
    """The world's roads through the window, routed again on the fine ground."""
    factor = int(window["factor"])
    height, width = z.shape
    cost = road_cost(z, land, lake, rivers, dy_km, dx_km)
    corridor_km = ROAD_CORRIDOR_CELLS * factor * dy_km
    site_cells = {}
    for key, site in (sites or {}).items():
        site_cells[str(key)] = (_to_fine(window, site["lon"], site["lat"]),
                                _to_fine(window, site.get("from_lon", site["lon"]),
                                         site.get("from_lat", site["lat"])))
    out = []
    for road in roads:
        endpoints = [str(value) for value in road.get("endpoints") or []]
        lines = _joined_at_seam(road.get("lines") or [])
        for line_index, line in enumerate(lines):
            points = _line_to_fine(window, line)
            for piece, start_rim, end_rim in _clip_pieces(points, height, width):
                if road.get("category") == "railways":
                    # Author alignment is evidence. A walking cost model must
                    # never bend a railway or pull it to a relocated town.
                    _cost, length = _line_cost(cost, piece, dy_km, np.asarray(dx_km))
                    routed = (piece, ("rim" if start_rim else "line", "rim" if end_rim else "line"),
                              {"length_km": round(length, 1), "world_length_km": round(length, 1),
                               "cost_ratio": 1.0, "max_offset_km": 0.0, "world_line_kept": True})
                else:
                    routed = _route_piece(piece, start_rim, end_rim, line, endpoints, line_index,
                                      len(lines), site_cells, cost, land,
                                      dy_km, dx_km, corridor_km, factor, height, width)
                if routed is None:
                    continue
                path, ends, measures = routed
                out.append({
                    "id": str(road.get("id")), "name": str(road.get("name") or ""),
                    "kind": str(road.get("kind") or "road"), "endpoints": endpoints,
                    "category": road.get("category", "roads"),
                    "coordinates": [_to_lonlat(window, y, x) for y, x in path],
                    "from": ends[0], "to": ends[1], **measures,
                })
    return out


def _route_piece(piece, start_rim, end_rim, line, endpoints, line_index, line_count,
                 site_cells, cost, land, dy_km, dx_km, corridor_km, factor, height, width):
    reach = 1.5 * factor

    def end_point(point, at_rim, first):
        """Where this end of the refined road is, and what it is."""
        if at_rim:
            return point, "rim"
        # The world's road ends at a town: its refined site when it has one.
        named = None
        if endpoints and ((first and line_index == 0) or (not first and line_index == line_count - 1)):
            named = endpoints[0] if first else endpoints[-1]
        candidates = [named] if named in site_cells else []
        if not candidates:
            near = [(math.hypot(origin[0] - point[0], origin[1] - point[1]), key)
                    for key, (_site, origin) in site_cells.items()]
            near = [row for row in near if row[0] <= reach]
            candidates = [min(near)[1]] if near else []
        if candidates:
            site, _origin = site_cells[candidates[0]]
            return site, candidates[0]
        return point, "line"

    start, start_kind = end_point(piece[0], start_rim, True)
    goal, goal_kind = end_point(piece[-1], end_rim, False)
    clamp = lambda p: (int(min(max(math.floor(p[0]), 0), height - 1)),
                       int(min(max(math.floor(p[1]), 0), width - 1)))
    start_cell, goal_cell = clamp(start), clamp(goal)
    reference = [start] + list(piece[1:-1]) + [goal]
    margin = int(math.ceil(corridor_km / dy_km)) + 2
    top = max(0, int(min(p[0] for p in reference)) - margin)
    bottom = min(height, int(max(p[0] for p in reference)) + margin + 1)
    # East-west cells shrink towards the poles: the corridor spans more.
    narrowest = float(np.min(np.asarray(dx_km)[top:bottom]))
    across = int(math.ceil(corridor_km / max(narrowest, 1e-6))) + 2
    left = max(0, int(min(p[1] for p in reference)) - across)
    right = min(width, int(max(p[1] for p in reference)) + across + 1)
    distance = _polyline_distance(cost.shape, (top, bottom, left, right), reference, dy_km, dx_km)
    allowed = distance <= corridor_km
    local_start = (start_cell[0] - top, start_cell[1] - left)
    local_goal = (goal_cell[0] - top, goal_cell[1] - left)
    allowed[local_start] = allowed[local_goal] = True
    sub_cost = cost[top:bottom, left:right]
    found = _shortest_path(sub_cost, allowed, local_start, local_goal, dy_km,
                           np.asarray(dx_km)[top:bottom])
    parent_cost, parent_length = _line_cost(cost, reference, dy_km, np.asarray(dx_km))
    if found is None:
        # Cut off (a ferry crossing wider than the corridor): the world's line.
        path = reference
        refined_cost, refined_length = parent_cost, parent_length
        kept = True
    else:
        cells, _spent = found
        centres = [(r + top + 0.5, c + left + 0.5) for r, c in cells]
        # The exact ends: the world's crossing of the rim, or the town.
        raw = [start] + centres[1:-1] + [goal] if len(centres) > 2 else [start, goal]
        # Smoothed for drawing, unless smoothing cuts a corner across
        # costlier ground (a lake shore, a gorge side) than the route took:
        # then the least costly of the smoothed, simplified and cell-by-cell
        # lines, measured the same way as the world's.
        simple = _simplify_line(raw, 0.45)
        options = [_chaikin(simple), simple, raw]
        costs = [_line_cost(cost, option, dy_km, np.asarray(dx_km)) for option in options]
        best = min(range(len(options)), key=lambda index: (costs[index][0] > 1.02 * costs[0][0], costs[index][0]))
        path = options[best]
        refined_cost, refined_length = costs[best]
        kept = False
    # How far the refined road strays from the world's line (to the towns'
    # refined sites: the world's road ends on its coarse lattice, up to a
    # cell or two from the town itself).
    offsets = _polyline_distance(cost.shape, (top, bottom, left, right), reference, dy_km, dx_km)
    along = [offsets[int(min(max(y - top, 0), bottom - top - 1)),
                     int(min(max(x - left, 0), right - left - 1))] for y, x in path]
    measures = {
        "length_km": round(refined_length, 1), "world_length_km": round(parent_length, 1),
        "cost_ratio": round(refined_cost / max(parent_cost, 1e-6), 3),
        "max_offset_km": round(float(max(along)) if along else 0.0, 1),
        "world_line_kept": kept,
    }
    return path, (start_kind, goal_kind), measures


# ---------------------------------------------------------------------------
# City plans
# ---------------------------------------------------------------------------

#: The world's D8 directions (world/hydrology.py): 0 is north, clockwise.
_D8_DY = (-1, -1, 0, 1, 1, 1, 0, -1)
_D8_DX = (0, 1, 1, 1, 0, -1, -1, -1)


def flow_angle(receiver: np.ndarray) -> np.ndarray:
    """Each fine cell's flow direction as the world stores it (radians)."""
    height, width = receiver.shape
    target = receiver.ravel()
    index = np.arange(target.size)
    dy = np.where(target >= 0, target // width - index // width, 0)
    dx = np.where(target >= 0, target % width - index % width, 0)
    angle = np.zeros(target.size)
    for direction, (ddy, ddx) in enumerate(zip(_D8_DY, _D8_DX)):
        angle[(dy == ddy) & (dx == ddx)] = direction * math.pi / 4.0
    return angle.reshape(receiver.shape)


def plan_fields(result: Mapping[str, Any], radius_km: float) -> Dict[str, Any]:
    """The fields a city plan reads (world/city_plans.py), on the fine grid."""
    return {
        "radius_km": float(radius_km),
        "land": np.asarray(result["land"], bool),
        "elevation": np.asarray(result["elevation"], float),
        "is_river": np.asarray(result["is_river"], bool),
        "lake": np.asarray(result["lake"], bool),
        "flow_angle": flow_angle(np.asarray(result["receiver"])),
        "canopy": np.asarray(result["canopy"], float) if result.get("canopy") is not None
        else np.zeros(np.shape(result["land"])),
    }


def refined_site(site: Mapping[str, Any], placed: Mapping[str, Any], result: Mapping[str, Any],
                 fields: Mapping[str, Any]) -> Dict[str, Any]:
    """A city plan's site record moved to its refined cell, with the fine
    cell sizes and the distance to the refined sea."""
    window = result["window"]
    factor = int(window["factor"])
    row, col = _to_fine(window, placed["lon"], placed["lat"])
    height, width = np.shape(fields["land"])
    row = int(min(max(math.floor(row), 0), height - 1))
    col = int(min(max(math.floor(col), 0), width - 1))
    dy_km = float(result["dy_km"])
    dx_km = np.asarray(result["dx_km"], dtype=float)
    land = fields["land"]
    # The nearest sea cell within four parent cells, in km.
    reach = 4 * factor
    top, bottom = max(0, row - reach), min(height, row + reach + 1)
    left, right = max(0, col - reach * 4), min(width, col + reach * 4 + 1)
    rows, cols = np.nonzero(~land[top:bottom, left:right])
    coast = None
    if rows.size:
        distance = np.hypot((rows + top - row) * dy_km, (cols + left - col) * dx_km[row])
        coast = round(float(distance.min()), 2)
    return {**site, "row": row, "col": col, "lat": float(placed["lat"]),
            "lon": float(placed["lon"]), "coast_distance_km": coast,
            "cell_ns_km": dy_km, "cell_ew_km": float(dx_km[row])}


def plan_summary(site: Mapping[str, Any], plan: Mapping[str, Any]) -> Dict[str, Any]:
    from .city_plans import _why

    return {"key": site["key"], "name": site["name"], "role": site["role"],
            "why": _why(dict(site), dict(plan)), "port": bool(plan.get("port")),
            "river": bool(plan.get("river")), "shore": plan.get("shore_kind"),
            "archetype": plan.get("archetype"), "walled": bool(plan.get("walled", True)),
            "radius_km": round(float(plan.get("radius_km") or 0.0), 2),
            "lat": round(float(site["lat"]), 5), "lon": round(float(site["lon"]), 5)}
