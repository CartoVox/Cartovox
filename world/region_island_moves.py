"""Move island on a region map (Sculpt on a region, as the World map's Move
island tool, world/island_moves.py).

The author clicks an island on a region map, drags it and turns it, and
Apply makes it one edit of the world's list. Which edit depends on what the
island is:

- **A world landmass.** The island is the region's view of land the world
  holds: the fine land on that landmass's world cells is mostly this island
  (:data:`WORLD_SHARE`). The edit is the world's own ``island_move`` record,
  its outline traced on the world's cells as the Sculptor traces one
  (:func:`trace_landmass`, web/sculpt-engine.js ``traceLandmass``), with
  ``made_on`` naming the region. The region follows the world when it is
  brought up to date.
- **An island only the region holds.** Too small for the world's cells to
  show. The edit is a region fold (world/continent_sculpt.py) with
  ``tool: "move_island"`` and a ``move``: the island's ground, its share of
  each cell (1 on the island, fading over a shelf of sea round it) and the
  sea floor under it, kept on the region's finest cells (the ones its map
  shows), in the region's own plane. Laid on any map's cells (:func:`lay`), the old site is
  lowered to the floor round it and the island's ground is set down at the
  new place through one rotation of the sphere, as a world move's is; ground
  already higher stays. Its change, averaged over each world cell, is the
  fold, so every step keeps each cell above's mean exactly as a stroke does,
  and the cells it sets down as land (``set_down``) stand even where the step
  above is open sea (world/continent_terrain.py ``tile_ground``).

Nothing here writes a file.
"""

from __future__ import annotations

import base64
import math
from collections import deque
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

import numpy as np

from . import continent_sculpt as cs
from . import island_moves
from . import region_maps as rm

#: The fold tool of a region island move.
TOOL = "move_island"
#: An island is the world's landmass when at least this share of the fine
#: land on that landmass's world cells is the island.
WORLD_SHARE = 0.5
#: The shelf taken with a region island, in cells of the step it is picked
#: at: a quarter of the island's width, at least and at most.
MIN_SHELF_CELLS = 2
MAX_SHELF_CELLS = 12
#: Most cells a moved island's stamp may hold.
MAX_STAMP_CELLS = 250_000
#: A coarser map's cell is sampled this many times across at most.
MAX_SUPERSAMPLE = 8
#: Sea cells round the old site its floor is interpolated from.
RING_SAMPLES = 128
#: Corners of a traced outline (web/sculpt-engine.js MOVE_OUTLINE_CORNERS).
OUTLINE_CORNERS = 360
#: The finest step is read round a click this many cells either way at
#: first, doubling until the island and its shelf fit, at most this far.
FIRST_REACH_CELLS = 256
MAX_REACH_CELLS = 2048


def _js_round(value: float) -> float:
    """To four decimals as the browser's ``Math.round`` rounds."""
    return math.floor(value * 10000.0 + 0.5) / 10000.0


def is_move_fold(operation: Any) -> bool:
    return cs.is_fold(operation) and str(operation.get("tool") or "") == TOOL


# ---------------------------------------------------------------------------
# The world's landmass, traced as the Sculptor traces one
# ---------------------------------------------------------------------------

def _world_component(land: np.ndarray, start: int) -> np.ndarray:
    """The four-connected land (``land``, world/island_moves._land) holding
    flat cell ``start``, longitude wrapping; flat indices in the order found."""
    h, w = land.shape
    flat = land.reshape(-1)
    inside = np.zeros(h * w, dtype=bool)
    inside[start] = True
    cells = [start]
    queue = deque([start])
    while queue:
        i = queue.popleft()
        row, col = divmod(i, w)
        around = (i - w if row > 0 else -1, i + w if row < h - 1 else -1,
                  row * w + (col + 1) % w, row * w + (col - 1) % w)
        for j in around:
            if j >= 0 and not inside[j] and flat[j]:
                inside[j] = True
                cells.append(j)
                queue.append(j)
    return np.asarray(cells, dtype=np.int64)


def _simplify_run(points: List[Tuple[float, float]], tolerance: float):
    if len(points) < 3:
        return list(points)
    ax, ay = points[0]
    bx, by = points[-1]
    length = math.hypot(bx - ax, by - ay) or 1e-12
    worst = -1.0
    index = 0
    for k in range(1, len(points) - 1):
        px, py = points[k]
        away = abs((bx - ax) * (ay - py) - (ax - px) * (by - ay)) / length
        if away > worst:
            worst = away
            index = k
    if worst <= tolerance:
        return [points[0], points[-1]]
    left = _simplify_run(points[:index + 1], tolerance)
    right = _simplify_run(points[index:], tolerance)
    return left[:-1] + right


def _simplify_loop(points, limit: int):
    far = 0
    best = -1.0
    for k in range(1, len(points)):
        away = math.hypot(points[k][0] - points[0][0], points[k][1] - points[0][1])
        if away > best:
            best = away
            far = k
    tolerance = 0.5
    loop = points
    while len(loop) > limit and tolerance < 1e6:
        one = _simplify_run(points[:far + 1], tolerance)
        two = _simplify_run(points[far:] + [points[0]], tolerance)
        loop = one[:-1] + two[:-1]
        tolerance *= 1.5
    return loop


def _outer_loop(mask: np.ndarray):
    """The cell-edge loop round the cells of ``mask`` with the largest area
    going round the right way (a lake inside goes round the other way), as
    (x, row) corners, fewer of them on a long coast; None when there is
    none. The edges are chained in the order web/sculpt-engine.js
    ``traceLandmass`` chains them, so the two give the same outline."""
    rows, cols = mask.shape
    occupied = zip(*np.nonzero(mask))
    return _outer_cells(cols, occupied,
                        lambda r, x: 0 <= r < rows and 0 <= x < cols and mask[r, x])


def _outer_cells(cols, occupied, at):
    """Trace the occupied cells in row order, including sparsely unwrapped strips."""
    stride = cols + 1
    following: Dict[int, List[int]] = {}

    def add(r0, x0, r1, x1):
        following.setdefault(r0 * stride + x0, []).append(r1 * stride + x1)

    for row, x in occupied:
        row, x = int(row), int(x)
        if not at(row - 1, x):
            add(row, x, row, x + 1)
        if not at(row, x + 1):
            add(row, x + 1, row + 1, x + 1)
        if not at(row + 1, x):
            add(row + 1, x + 1, row + 1, x)
        if not at(row, x - 1):
            add(row + 1, x, row, x)
    outer = None
    outer_area = 0
    for first in list(following):
        while following.get(first):
            loop = [first]
            vertex = following[first].pop()
            while vertex != first:
                loop.append(vertex)
                out = following.get(vertex)
                if not out:
                    break
                vertex = out.pop()
            twice = 0
            for k in range(len(loop)):
                a = loop[k]
                b = loop[(k + 1) % len(loop)]
                twice += (a % stride) * (b // stride) - (b % stride) * (a // stride)
            if twice > outer_area:
                outer_area = twice
                outer = loop
    if outer is None:
        return None
    points = [(key % stride, key // stride) for key in outer]
    # Corners only, then fewer of them on a long coast.
    n = len(points)
    points = [p for k, p in enumerate(points)
              if (p[0] - points[k - 1][0]) * (points[(k + 1) % n][1] - p[1])
              != (p[1] - points[k - 1][1]) * (points[(k + 1) % n][0] - p[0])]
    if len(points) > OUTLINE_CORNERS:
        points = _simplify_loop(points, OUTLINE_CORNERS)
    return points


def _band_outline(mask: np.ndarray, limit: int):
    """The outline of cells that reach all the way round the world (every
    column holds some of ``mask``), as web/sculpt-engine.js ``bandOutline``
    traces it: the cell-edge loop round their north side, from the west
    edge of the map to the east (a cell-edge row along the pole where they
    reach it), then the loop round their south side back, as (x, row)
    corners with x from 0 to the map's width; None when they are not one
    band (two such loops)."""
    rows, cols = mask.shape
    following: Dict[int, List[Tuple[int, int]]] = {}

    def at(r, x):
        return 0 <= r < rows and bool(mask[r, x % cols])

    def add(r0, x0, r1, x1, dx):
        following.setdefault(r0 * cols + x0 % cols, []).append((r1 * cols + x1 % cols, dx))

    for row in range(rows):
        for x in range(cols):
            if not at(row, x):
                continue
            if not at(row - 1, x):
                add(row, x, row, x + 1, 1)
            if not at(row, x + 1):
                add(row, x + 1, row + 1, x + 1, 0)
            if not at(row + 1, x):
                add(row + 1, x + 1, row + 1, x, -1)
            if not at(row, x - 1):
                add(row + 1, x, row, x, 0)
    bands = []
    for first in list(following):
        while following.get(first):
            loop = [first]
            steps = []
            vertex, dx = following[first].pop()
            steps.append(dx)
            while vertex != first:
                loop.append(vertex)
                out = following.get(vertex)
                if not out:
                    break
                vertex, dx = out.pop()
                steps.append(dx)
            if abs(sum(steps)) == cols:
                bands.append((loop, steps))
    if len(bands) != 2:
        return None

    def run(loop, steps):
        # From the loop's first corner on the map's west edge, unwrapped.
        start = next(k for k, key in enumerate(loop) if key % cols == 0)
        loop = loop[start:] + loop[:start]
        steps = steps[start:] + steps[:start]
        x = 0
        points = []
        for key, dx in zip(loop, steps):
            points.append((x, key // cols))
            x += dx
        points.append((x, loop[0] // cols))
        if x < 0:
            points = [(px + cols, py) for px, py in points]
        return points

    north, south = sorted((run(*band) for band in bands),
                          key=lambda points: sum(py for _px, py in points) / len(points))
    if north[0][0] != 0:
        north = north[::-1]
    if south[0][0] == 0:
        south = south[::-1]

    def corners(points):
        return [p for k, p in enumerate(points)
                if k in (0, len(points) - 1)
                or (p[0] - points[k - 1][0]) * (points[k + 1][1] - p[1])
                != (p[1] - points[k - 1][1]) * (points[k + 1][0] - p[0])]

    north, south = corners(north), corners(south)
    tolerance = 0.5
    one, two = north, south
    while len(one) + len(two) > limit and tolerance < 1e6:
        one = _simplify_run(north, tolerance)
        two = _simplify_run(south, tolerance)
        tolerance *= 1.5

    def dense(points):
        # No two corners a quarter of the world apart, or more: an outline
        # read corner to corner takes the shorter way round between them,
        # and along a pole the band's edge is one straight run.
        out = [points[0]]
        for x, r in points[1:]:
            px, pr = out[-1]
            pieces = max(1, math.ceil(abs(x - px) * 4 / cols))
            for k in range(1, pieces):
                out.append((px + (x - px) * k / pieces, pr + (r - pr) * k / pieces))
            out.append((x, r))
        return out

    return dense(one) + dense(two)


def trace_landmass(grid, field: np.ndarray, lat: float, lon: float) -> Dict[str, Any]:
    """The landmass under (lat, lon) on the world's cells, as
    web/sculpt-engine.js ``traceLandmass`` finds it: its cells, area, centre
    on the sphere and an outline one cell out from its coast; or
    ``{"error": "sea" | "wraps"}``."""
    h, w = grid.h, grid.w
    row = min(max(int(math.floor((90.0 - lat) / 180.0 * h)), 0), h - 1)
    col = int(math.floor((lon + 180.0) / 360.0 * w)) % w
    start = row * w + col
    land = island_moves._land(grid, field)
    if not land.reshape(-1)[start]:
        return {"error": "sea"}
    cells = _world_component(land, start)
    areas = grid.cell_area_km2.reshape(-1)[cells]
    xyz = grid.xyz.reshape(-1, 3)[cells]
    total = (areas[:, None] * xyz).sum(axis=0)
    norm = float(np.sqrt(np.dot(total, total))) or 1.0
    centre = {"lat": math.degrees(math.asin(max(-1.0, min(1.0, float(total[2]) / norm)))),
              "lon": math.degrees(math.atan2(float(total[1]), float(total[0])))}
    area = float(areas.sum())
    inside = np.zeros(h * w, dtype=bool)
    inside[cells] = True
    grown = island_moves._grow(inside.reshape(h, w))
    used = grown.any(axis=0)
    if used.all():
        # All the way round the world: the band between its north and south
        # sides (the pole, where it reaches one), and its middle on its own
        # mean latitude, where it was picked up (world/island_moves.py
        # moves it by a shift, not a rotation).
        points = _band_outline(grown, OUTLINE_CORNERS)
        if points is None:
            # Every column holds some of it, but it may not close round
            # the world: then it is laid out flat as its cells join, and
            # outlined as any island is.
            strip = _open_strip(grown)
            if strip is None:
                return {"error": "wraps", "cells": cells, "area_km2": area, "centre": centre}
            points, width, shift = strip
            if points is None:
                return {"error": "sea"}
            return {"cells": cells, "area_km2": area, "centre": centre,
                    "outline": _world_outline(_open_strip_loop(points, width, w), shift, h, w)}
        lat_of = np.asarray(grid.lat_deg, dtype=np.float64)[cells // w]
        middle = {"lat": float((areas * lat_of).sum() / max(float(areas.sum()), 1e-12)),
                  "lon": float(np.asarray(grid.lon_deg, dtype=np.float64)[start % w])}
        outline = [{"lat": _js_round(min(90.0, max(-90.0, 90.0 - (r * 180.0) / h))),
                    "lon": _js_round(-180.0 + (x * 360.0) / w)} for x, r in points]
        return {"cells": cells, "area_km2": area, "centre": middle, "outline": outline,
                "wraps": True}
    # Columns counted from the one after an empty column: nothing crosses
    # the edge of that strip, so the outline is one plain loop.
    shift = int(np.flatnonzero(~used)[0]) + 1
    strip = np.roll(grown, -shift, axis=1)
    points = _outer_loop(strip)
    if points is None:
        return {"error": "sea"}
    return {"cells": cells, "area_km2": area, "centre": centre,
            "outline": _world_outline(points, shift, h, w)}


def _world_outline(points, shift: int, h: int, w: int) -> List[Dict[str, float]]:
    """(x, row) corners on a strip whose column 0 is the world's column
    ``shift``, as latitudes and longitudes."""
    outline = []
    for x, r in points:
        lon_deg = -180.0 + ((x + shift) * 360.0) / w
        outline.append({"lat": _js_round(min(90.0, max(-90.0, 90.0 - (r * 180.0) / h))),
                        "lon": _js_round(lon_deg - 360.0 * math.floor((lon_deg + 180.0) / 360.0))})
    return outline


def _open_strip(grown: np.ndarray):
    """Cells that every column holds some of but that do not close round the
    world, laid out flat as they join (four-connected, columns wrapping)
    from the first cell. Return its sparsely traced outline, lifted width
    and first world column, or None if the component closes around the world."""
    h, w = grown.shape
    flat = grown.reshape(-1)
    held = np.flatnonzero(flat)
    if not held.size:
        return None
    first = int(held[0])
    placed = {first: first % w}
    queue = deque([first])
    order = [first]
    while queue:
        i = queue.popleft()
        row = i // w
        x = placed[i]
        for dr, dx in ((-1, 0), (1, 0), (0, 1), (0, -1)):
            r = row + dr
            if not 0 <= r < h:
                continue
            j = r * w + (x + dx) % w
            if not flat[j]:
                continue
            if j not in placed:
                placed[j] = x + dx
                queue.append(j)
                order.append(j)
            elif placed[j] != x + dx:
                return None
    low, high = min(placed.values()), max(placed.values())
    width = high - low + 1
    # A long spiral may cover several turns. Keep just its occupied cells
    # instead of allocating a rectangle of height times unwrapped width.
    occupied = {(i // w, placed[i] - low) for i in order}
    points = _outer_cells(width, sorted(occupied), lambda r, x: (r, x) in occupied)
    return points, width, low


def _open_strip_loop(points, width: int, w: int):
    """An open strip's outline (``points``, (x, row) on a strip ``width``
    wide on a world ``w`` wide) started at the corner nearest its middle and
    with no two corners a quarter of the world apart, or more: read corner
    to corner it takes the shorter way round between them, and its parts
    start near the centre of the lifted strip. As web/sculpt-engine.js
    ``openStripLoop`` gives it."""
    start = 0
    for k in range(1, len(points)):
        if abs(points[k][0] - width / 2) < abs(points[start][0] - width / 2):
            start = k
    loop = list(points[start:]) + list(points[:start])
    out = []
    for k, (x, r) in enumerate(loop):
        nx, nr = loop[(k + 1) % len(loop)]
        out.append((x, r))
        pieces = max(1, math.ceil(abs(nx - x) * 4 / w))
        for j in range(1, pieces):
            out.append((x + (nx - x) * j / pieces, r + (nr - r) * j / pieces))
    return out


# ---------------------------------------------------------------------------
# The region's island
# ---------------------------------------------------------------------------

def _plan(world_dir: str, rid: str, level: str) -> Dict[str, Any]:
    """The level's plan, once it is built and up to date."""
    from .region_generation import level_status
    spec = rm.read_spec(world_dir, rid)
    plan = rm.plan_level(world_dir, spec, level)
    status = level_status(world_dir, spec, level, plan)["status"]
    if status != "generated":
        raise LookupError("Update this region map before sculpting on it"
                          if status == "out_of_date"
                          else "Build this region map before sculpting on it")
    return plan


def _cell_of(frame, lat: float, lon: float) -> Optional[Tuple[int, int]]:
    x, y = frame.forward_km(np.array([lat]), np.array([lon]))
    if not (np.isfinite(x[0]) and np.isfinite(y[0])):
        return None
    col = int(math.floor((float(x[0]) - frame.x_min_km) / frame.cell_km))
    row = int(math.floor((frame.y_max_km - float(y[0])) / frame.cell_km))
    if not (0 <= row < frame.h and 0 <= col < frame.w):
        return None
    return row, col


def _island(z: np.ndarray, known: np.ndarray, cell: Tuple[int, int]) -> np.ndarray:
    """The four-connected land holding ``cell``."""
    import cv2
    land = known & (z > 0.0)
    _count, labels = cv2.connectedComponents(land.astype(np.uint8), connectivity=4)
    return labels == labels[cell]




def _grow(mask: np.ndarray) -> np.ndarray:
    """``mask`` and its eight neighbours, on a plane (no wrap)."""
    grown = mask.copy()
    grown[1:, :] |= mask[:-1, :]
    grown[:-1, :] |= mask[1:, :]
    side = grown.copy()
    side[:, 1:] |= grown[:, :-1]
    side[:, :-1] |= grown[:, 1:]
    return side


def _world_heights(world_dir: str) -> np.ndarray:
    import os
    with np.load(os.path.join(world_dir, "world_data.npz"), allow_pickle=False) as data:
        return np.asarray(data["elevation"], dtype=np.float64)


def _world_landmass(grid, field: np.ndarray, sf, z: np.ndarray, known: np.ndarray,
                    island: np.ndarray) -> Optional[np.ndarray]:
    """The world landmass (its flat cells) this island is the region's view
    of, or None when the island is only the region's: of the fine land on
    a landmass's world cells, at least :data:`WORLD_SHARE` is the island."""
    every = cs.world_cells(grid, np.nan_to_num(sf.frame.lat_deg), np.nan_to_num(sf.frame.lon_deg))
    land = island_moves._land(grid, field)
    world_land = land.reshape(-1)
    under = np.unique(every[island])
    fine_land = known & (z > 0.0)
    seen = np.zeros(field.size, dtype=bool)
    best, best_share = None, 0.0
    for start in under[world_land[under]]:
        if seen[start]:
            continue
        cells = _world_component(land, int(start))
        seen[cells] = True
        on = np.isin(every, cells)
        land_there = int((fine_land & on).sum())
        share = int((island & on).sum()) / land_there if land_there else 0.0
        if share > best_share:
            best, best_share = cells, share
    return best if best is not None and best_share >= WORLD_SHARE else None


def _outline(mask: np.ndarray) -> List[Tuple[int, int]]:
    """The cell-edge loop one cell out round ``mask``, as (x, row) corners."""
    return _outer_loop(_grow(mask)) or []


def on_cells(frame, points_latlon: Sequence[Tuple[float, float]]) -> List[List[float]]:
    """Points as ``frame``'s cells, x then y."""
    lat = np.array([p[0] for p in points_latlon], dtype=float)
    lon = np.array([p[1] for p in points_latlon], dtype=float)
    x, y = frame.forward_km(lat, lon)
    return [[round(float((a - frame.x_min_km) / frame.cell_km), 3),
             round(float((frame.y_max_km - b) / frame.cell_km), 3)]
            for a, b in zip(x, y) if np.isfinite(a) and np.isfinite(b)]


def _on_finest(steps, points_latlon: Sequence[Tuple[float, float]]) -> List[List[float]]:
    """Points as the viewer's cells (the finest step's), x then y."""
    return on_cells(steps[-1].frame, points_latlon)


def _plane_centre(frame, mask: np.ndarray, row0: int = 0, col0: int = 0) -> Dict[str, float]:
    """The middle of a mask of cells (its corner at ``row0``, ``col0`` of
    ``frame``), on the equal-area plane."""
    rows, cols = np.nonzero(mask)
    x = frame.x_min_km + (col0 + cols.mean() + 0.5) * frame.cell_km
    y = frame.y_max_km - (row0 + rows.mean() + 0.5) * frame.cell_km
    lat, lon = frame.inverse_km(np.array([x]), np.array([y]))
    return {"lat": round(float(lat[0]), 5), "lon": round(float(lon[0]), 5)}


def _whole(island: np.ndarray, known: np.ndarray) -> None:
    """``ValueError`` when the island runs off the region's ground."""
    edge = island[0].any() or island[-1].any() or island[:, 0].any() or island[:, -1].any()
    if edge or (_grow(island) & ~known).any():
        raise ValueError("This island runs off the edge of the region, so it cannot be "
                         "moved as one piece here")


def _picked(world_dir: str, rid: str, level: str, lat: float, lon: float) -> Dict[str, Any]:
    """The island under (lat, lon). Whether it is the world's is read on
    the finest simulated step (:func:`_world_landmass`); an island only the
    region holds is read on the finest step, the one the map shows, round
    the point: :data:`FIRST_REACH_CELLS` either way, doubling until the
    island and its shelf fit (``ValueError`` past :data:`MAX_REACH_CELLS`)."""
    from .region_sculpt import paint_step, stored_ground
    plan = _plan(world_dir, rid, level)
    steps = plan["steps"]
    k = paint_step(steps)
    painted = steps[k]
    cell = _cell_of(painted.frame, lat, lon)
    if cell is not None:
        z, known = stored_ground(world_dir, rid, level, painted,
                                 (0, painted.frame.h, 0, painted.frame.w))
        if known[cell] and z[cell] > 0.0:
            world = _world_landmass(plan["grid"], _world_heights(world_dir), painted, z, known,
                                    _island(z, known, cell))
            if world is not None:
                return {"plan": plan, "steps": steps, "world": world, "painted": k}
    sf = steps[-1]
    frame = sf.frame
    cell = _cell_of(frame, lat, lon)
    if cell is None:
        raise ValueError("Click on land to pick up an island")
    reach = FIRST_REACH_CELLS
    margin = MAX_SHELF_CELLS + 2
    while True:
        bounds = (max(0, cell[0] - reach), min(frame.h, cell[0] + reach + 1),
                  max(0, cell[1] - reach), min(frame.w, cell[1] + reach + 1))
        z, known = stored_ground(world_dir, rid, level, sf, bounds)
        at = (cell[0] - bounds[0], cell[1] - bounds[2])
        if not (known[at] and z[at] > 0.0):
            raise ValueError("Click on land to pick up an island")
        island = _island(z, known, at)
        rows, cols = np.nonzero(island)
        cramped = ((rows.min() < margin and bounds[0] > 0)
                   or (rows.max() >= z.shape[0] - margin and bounds[1] < frame.h)
                   or (cols.min() < margin and bounds[2] > 0)
                   or (cols.max() >= z.shape[1] - margin and bounds[3] < frame.w))
        if not cramped:
            break
        if reach >= MAX_REACH_CELLS:
            raise ValueError("This island is too large to move on the region: move it on "
                             "the World map")
        reach *= 2
    return {"plan": plan, "steps": steps, "world": None, "step": len(steps) - 1, "sf": sf,
            "bounds": bounds, "z": z, "known": known, "island": island}


#: What Move together takes: one island, its whole chain, or one island for good.
SCOPES = ("one", "group", "detach")


def chain_scope(value: Any) -> str:
    return str(value) if value in SCOPES else "one"


def _refuse_chain() -> None:
    from .ui_text import Text
    raise ValueError(Text("Pick an island in a chain."))


def _chain(world_dir: str, grid, landmass: np.ndarray, scope: str) -> Optional[Dict[str, Any]]:
    """The authored chain the world's landmass is an island of, as the
    Sculptor's Move together reads it (web/editor.js pickChain): how many
    islands it has and the ``family_selection`` that takes ``scope`` of it.
    None for land in no chain."""
    from .island_families import UNKNOWN, of_world
    from .ui_text import Text
    rows = [row for row in of_world(world_dir, grid=grid) if row["runs"]]
    cells = np.sort(landmass)

    def on(row) -> bool:
        return any(np.searchsorted(cells, start) < np.searchsorted(cells, start + count)
                   for start, count in row["runs"])

    picked = next((row for row in rows if on(row)), None)
    if picked is None:
        if rows and scope != "one":
            _refuse_chain()
        return None
    members = [row for row in rows if row["group"] == picked["group"]]
    if picked["status"] == UNKNOWN:
        return {"count": len(members), "scope": "one", "unknown": True}
    chosen = members if scope == "group" else [picked]
    if any(row["status"] == "joined" for row in chosen):
        if scope != "one":
            raise ValueError(Text("This chain touches other land. Separate it with Paint sea and rebuild first."))
        return None
    runs = sorted(run for row in chosen for run in row["runs"])
    return {"count": len(members), "scope": scope, "selection": {
        "id": picked["group"] if scope == "group" else picked["id"], "detach": scope == "detach",
        "width": int(grid.w), "height": int(grid.h), "runs": runs}}


def _chain_outlines(grid, selection: Mapping[str, Any]) -> List[List[Dict[str, float]]]:
    """Every island of a selection outlined, one cell out from its coast."""
    from .island_families import selected
    left = selected(grid, selection)
    out = []
    while left.any():
        start = int(np.flatnonzero(left)[0])
        cells = _world_component(left, start)
        field = np.full(left.shape, -1000.0)
        field.reshape(-1)[cells] = 1.0
        left.reshape(-1)[cells] = False
        row, col = divmod(start, grid.w)
        trace = trace_landmass(grid, field, 90.0 - (row + 0.5) * 180.0 / grid.h,
                               -180.0 + (col + 0.5) * 360.0 / grid.w)
        if trace.get("outline"):
            out.append(trace["outline"])
    return out


def world_pick(world_dir: str, grid, landmass: np.ndarray, where: Mapping[str, Any],
               frame, scope: str = "one") -> Dict[str, Any]:
    """The world's landmass (its flat cells) picked up on a finer map: the
    ``island_move`` record to set down, made on ``where``, and its outline
    and middle in the viewer's cells (``frame``'s). An island of an authored
    chain says so (``chain``), and with ``scope`` "group" the record takes
    the whole chain: ``chain_cells`` outlines each of its islands."""
    row, col = divmod(int(landmass[0]), grid.w)
    trace = trace_landmass(grid, _world_heights(world_dir),
                           90.0 - (row + 0.5) * 180.0 / grid.h,
                           -180.0 + (col + 0.5) * 360.0 / grid.w)
    if trace.get("error") == "wraps":
        from .ui_text import Text
        raise ValueError(Text("This coastline has no single move outline. Use Paint sea to separate the land, then move each part."))
    if trace.get("error"):
        raise ValueError("Click on land to pick up an island")
    source = {"lat": _js_round(trace["centre"]["lat"]), "lon": _js_round(trace["centre"]["lon"])}
    record = {"mode": island_moves.MODE, "label": "move island", "polygon": trace["outline"],
              "source": source, "target": dict(source), "rotation_deg": 0,
              "lat": source["lat"], "lon": source["lon"],
              "area_km2": int(round(trace["area_km2"])), "made_on": dict(where)}
    if trace.get("wraps"):
        record["wraps"] = True
    chain = _chain(world_dir, grid, landmass, scope)
    more = {}
    if chain is not None:
        selection = chain.pop("selection", None)
        more["chain"] = chain
        if selection:
            record["family_selection"] = selection
        if selection and scope == "group":
            areas = np.asarray(grid.cell_area_km2, dtype=float)
            areas = np.broadcast_to(areas.reshape(-1, 1) if areas.ndim == 1 else areas, (grid.h, grid.w)).reshape(-1)
            record["area_km2"] = int(round(sum(float(areas[start:start + count].sum())
                                               for start, count in selection["runs"])))
            more["chain_cells"] = [on_cells(frame, [(p["lat"], p["lon"]) for p in outline])
                                   for outline in _chain_outlines(grid, selection)]
    return {"kind": "world", "record": record, "area_km2": record["area_km2"], **more,
            "outline_cells": on_cells(frame, [(p["lat"], p["lon"]) for p in trace["outline"]]),
            "centre_cells": (on_cells(frame, [(source["lat"], source["lon"])]) or [None])[0]}


def pick(world_dir: str, rid: str, level: str, lat: float, lon: float,
         scope: str = "one") -> Dict[str, Any]:
    """The island under (lat, lon) on region ``rid``'s map, picked up.

    ``kind`` "world": the world's own landmass, with the ``island_move``
    record to set down (its target and turn filled in by the move). ``kind``
    "region": an island only the region holds; :func:`move` makes its edit.
    Both give the outline to hold it by, one cell out from its coast, and its
    middle, in the viewer's cells (the finest step's). ``scope`` is what of
    an authored chain goes along (:data:`SCOPES`). Reads only."""
    found = _picked(world_dir, rid, level, float(lat), float(lon))
    steps = found["steps"]
    if found["world"] is not None:
        painted = steps[found["painted"]]
        where = {"map": "region", "region": rid, "level": level, "step": int(found["painted"]),
                 "detail_km": round(float(painted.frame.cell_km), 6)}
        return world_pick(world_dir, found["plan"]["grid"], found["world"], where,
                          steps[-1].frame, chain_scope(scope))
    if chain_scope(scope) != "one":
        _refuse_chain()
    sf = found["sf"]
    island = found["island"]
    _whole(island, found["known"])
    row0, _r1, col0, _c1 = found["bounds"]
    source = _plane_centre(sf.frame, island, row0, col0)
    where = {"map": "region", "region": rid, "level": level, "step": int(found["step"]),
             "detail_km": round(float(sf.frame.cell_km), 6)}
    return {"kind": "region", "pick": {"lat": float(lat), "lon": float(lon)},
            "source": source, "made_on": where,
            "area_km2": round(float(island.sum()) * sf.frame.cell_km ** 2, 3),
            "outline_cells": [[x + col0, r + row0] for x, r in _outline(island)],
            "centre_cells": _on_finest(steps, [(source["lat"], source["lon"])])[0]}


# ---------------------------------------------------------------------------
# A region island's stamp: its ground, its share and the floor under it
# ---------------------------------------------------------------------------

def _footprint(z: np.ndarray, known: np.ndarray, island: np.ndarray
               ) -> Tuple[np.ndarray, np.ndarray]:
    """(share, reached): 1 on the island, fading to 0 over a shelf of sea a
    quarter of its width across, never crossing other land."""
    steps = int(min(MAX_SHELF_CELLS, max(MIN_SHELF_CELLS,
                                         math.floor(0.25 * math.sqrt(island.sum()) + 0.5))))
    sea = known & ~(z > 0.0)
    level = np.zeros(island.shape, dtype=np.int32)
    reached = island.copy()
    frontier = island
    for k in range(1, steps + 1):
        added = _grow(frontier) & sea & ~reached
        if not added.any():
            break
        level[added] = k
        reached |= added
        frontier = added
    share = island.astype(np.float64)
    band = level > 0
    s = 1.0 - level[band] / float(steps + 1)
    share[band] = s * s * (3.0 - 2.0 * s)
    return share, reached


def _floor(z: np.ndarray, known: np.ndarray, reached: np.ndarray, cell_km: float) -> np.ndarray:
    """The sea floor under the old site, as island_moves interpolates it:
    the inverse-distance mean of the sea cells round it, never shallower
    than ``FILL_CEILING_M``."""
    ring = _grow(reached) & ~reached & known & ~(z > 0.0)
    rows, cols = np.nonzero(reached)
    ring_rows, ring_cols = np.nonzero(ring)
    count = ring_rows.size
    if not count:
        return np.full(rows.size, island_moves.EMPTY_FLOOR_M)
    samples = min(count, RING_SAMPLES)
    picked = (np.arange(samples, dtype=np.int64) * count) // samples
    rr, rc = ring_rows[picked], ring_cols[picked]
    ring_z = z[rr, rc]
    out = np.empty(rows.size)
    for start in range(0, rows.size, 8192):
        dr = rows[start:start + 8192, None] - rr[None, :]
        dc = cols[start:start + 8192, None] - rc[None, :]
        weights = 1.0 / ((dr * dr + dc * dc) * cell_km * cell_km + 1e-12)
        out[start:start + 8192] = (weights * ring_z).sum(axis=1) / weights.sum(axis=1)
    return np.minimum(out, island_moves.FILL_CEILING_M)


def _b64(values: np.ndarray, dtype: str) -> str:
    return base64.b64encode(np.ascontiguousarray(values, dtype=dtype).tobytes()).decode("ascii")


#: The island's rocks a moved island takes with it, kept in its stamp and
#: laid on the land it sets down (:func:`lay_rocks`): read where it now
#: stands, an islet took the rocks and deposits of the sea floor it landed
#: on.
ROCK_FIELDS = ("bedrock_id", "lithology_id", "rock_family_id")


def _stamp(frame, z: np.ndarray, known: np.ndarray, island: np.ndarray, row0: int = 0,
           col0: int = 0, rocks: Optional[Mapping[str, np.ndarray]] = None) -> Dict[str, Any]:
    """The ``move`` a region island's edit keeps: the step's cells round it
    (``z`` a window of ``frame`` with its corner at ``row0``, ``col0``), and
    the island's rocks when ``rocks`` (:data:`ROCK_FIELDS`, the same window)
    are given."""
    share, reached = _footprint(z, known, island)
    rows, cols = np.nonzero(reached)
    r0, r1, c0, c1 = int(rows.min()), int(rows.max()) + 1, int(cols.min()), int(cols.max()) + 1
    if (r1 - r0) * (c1 - c0) > MAX_STAMP_CELLS:
        raise ValueError("This island is too large to move on the region: move it on the "
                         "World map")
    floor = np.zeros(z.shape)
    floor[reached] = _floor(z, known, reached, frame.cell_km)
    box = (slice(r0, r1), slice(c0, c1))
    held = np.where(reached, share, 0.0)[box]
    # 255 is the island's own land; its shelf fades below it.
    code = np.where(island[box], 255, np.clip(np.floor(held * 254.0 + 0.5), 0, 254))
    stamp = {
        "plane": {"lat0": float(frame.lat0), "lon0": float(frame.lon0),
                  "radius_km": float(frame.radius_km)},
        "box": {"x_min_km": float(frame.x_min_km + (col0 + c0) * frame.cell_km),
                "y_max_km": float(frame.y_max_km - (row0 + r0) * frame.cell_km),
                "cell_km": float(frame.cell_km), "rows": r1 - r0, "cols": c1 - c0},
        "share_u8": _b64(code, "u1"),
        "ground_f32": _b64(np.where(reached, z, 0.0)[box], "<f4"),
        "floor_f32": _b64(floor[box], "<f4"),
        "area_km2": round(float(island.sum()) * frame.cell_km ** 2, 2),
    }
    if rocks and all(name in rocks for name in ROCK_FIELDS):
        stack = np.stack([np.where(island, np.asarray(rocks[name]), -1)[box]
                          for name in ROCK_FIELDS])
        stamp["rocks_i16"] = _b64(stack, "<i2")
    return stamp


def _decode(text: Any, dtype: str, count: int) -> np.ndarray:
    try:
        raw = base64.b64decode(str(text), validate=True)
    except (ValueError, TypeError) as exc:
        raise ValueError("A moved island's ground could not be read") from exc
    values = np.frombuffer(raw, dtype=dtype)
    if values.size != count:
        raise ValueError("A moved island's ground does not fit its box")
    return values.astype(np.float64)


def validate_move(operation: Mapping[str, Any]) -> Dict[str, Any]:
    """A region island move's parameters (its stamp decoded, the plane it
    is kept on, the rotation and the points it reaches), or ``ValueError``."""
    from .frames import LAEAFrame
    move = operation.get("move")
    if not isinstance(move, Mapping):
        raise ValueError("A moved region island keeps its ground")
    plane = move.get("plane") or {}
    box = move.get("box") or {}
    try:
        lat0, lon0, radius = (float(plane[k]) for k in ("lat0", "lon0", "radius_km"))
        x_min, y_max, cell = (float(box[k]) for k in ("x_min_km", "y_max_km", "cell_km"))
        rows, cols = int(box["rows"]), int(box["cols"])
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError("A moved region island names the plane and box of its ground") from exc
    if not (all(math.isfinite(v) for v in (lat0, lon0, radius, x_min, y_max, cell))
            and abs(lat0) <= 90.0 and radius > 0.0 and cell > 0.0
            and rows > 0 and cols > 0 and rows * cols <= MAX_STAMP_CELLS):
        raise ValueError("A moved region island names the plane and box of its ground")
    count = rows * cols
    share = _decode(move.get("share_u8"), "u1", count).reshape(rows, cols)
    ground = _decode(move.get("ground_f32"), "<f4", count).reshape(rows, cols)
    floor = _decode(move.get("floor_f32"), "<f4", count).reshape(rows, cols)
    if not (np.all(np.isfinite(ground)) and np.all(np.isfinite(floor))
            and np.all(np.abs(ground) <= 20000.0) and np.all(np.abs(floor) <= 20000.0)):
        raise ValueError("A moved region island's ground is finite metres")
    source = island_moves._point(operation.get("source"), "source")
    target = island_moves._point(operation.get("target"), "target")
    turn = island_moves.rotation_deg(operation)
    frame = LAEAFrame(lat0, lon0, cell, cols, rows, radius, x_min_km=x_min, y_max_km=y_max)
    if frame.sheet is not None:
        target = _on_sheet(frame.sheet, target)
    matrix = island_moves.rotation(source, target, turn)
    corners_x = np.array([x_min, x_min + cols * cell, x_min + cols * cell, x_min])
    corners_y = np.array([y_max, y_max, y_max - rows * cell, y_max - rows * cell])
    lat, lon = frame.inverse_km(corners_x, corners_y)
    if not (np.all(np.isfinite(lat)) and np.all(np.isfinite(lon))):
        raise ValueError("A moved region island's ground lies off its plane")
    points = [(float(a), float(b)) for a, b in zip(lat, lon)]
    if frame.sheet is not None:
        moved = _sheet_carry(frame.sheet, source, target, turn, lat, lon)
        points += [(float(a), float(b)) for a, b in zip(*moved)]
    else:
        points += [island_moves.move_point(matrix, a, b) for a, b in points]
    rocks = None
    if move.get("rocks_i16") is not None:
        rocks = _decode(move.get("rocks_i16"), "<i2", len(ROCK_FIELDS) * count).reshape(
            len(ROCK_FIELDS), rows, cols).astype(np.int16)
    return {"tool": TOOL, "frame": frame, "matrix": matrix, "share": share / 255.0,
            "island": share >= 255, "ground": ground, "floor": floor,
            "source": source, "target": target, "rotation_deg": turn,
            "polygon": points, "radius_km": cell, "rocks": rocks}


def _on_sheet(sheet, point: Tuple[float, float]) -> Tuple[float, float]:
    """A move's target held to a flat sheet: round a join it wraps, on its
    edge where it does not (world/frames.py ``sheet_degrees``)."""
    from .frames import sheet_degrees
    lat, lon = sheet_degrees(sheet, point[0], point[1], 0.0, 0.0)
    return float(lat), float(lon)


def _turned(east, north, turn_deg: float, back: bool = False):
    """(east, north) km turned ``turn_deg`` clockwise, as seen on the map
    with north up (anticlockwise when ``back``)."""
    a = math.radians(-turn_deg if back else turn_deg)
    c, s = math.cos(a), math.sin(a)
    return east * c + north * s, north * c - east * s


def _sheet_carry(sheet, source, target, turn_deg: float, lat, lon):
    """Frame points carried by a move on a flat sheet: a rigid move in the
    sheet's own km, from ``source`` to ``target`` and turned about it, so
    an island keeps its shape and area at any latitude and near the
    sheet's ends (on a globe it is a rotation of the sphere)."""
    from .frames import sheet_degrees
    east, north = sheet.offsets(source[0], source[1], lat, lon)
    east, north = _turned(east, north, turn_deg)
    return sheet_degrees(sheet, target[0], target[1], east, north)


def _came_from(params, lat: np.ndarray, lon: np.ndarray):
    """Where on the stamp's plane each cell's ground came from through the
    move (plane km): read back through the rotation on a globe, back
    through the rigid move in the sheet's km on a flat sheet."""
    frame = params["frame"]
    sheet = frame.sheet
    if sheet is not None:
        source, target = params["source"], params["target"]
        east, north = sheet.offsets(target[0], target[1], lat, lon)
        east, north = _turned(east, north, params["rotation_deg"], back=True)
        sx, sy = frame.forward_km(source[0], source[1])
        return sx + east, sy + north
    v = cs._unit(lat, lon) @ params["matrix"]
    back_lat = np.degrees(np.arcsin(np.clip(v[..., 2], -1.0, 1.0)))
    back_lon = np.degrees(np.arctan2(v[..., 1], v[..., 0]))
    return frame.forward_km(back_lat, back_lon)


def lay_rocks(edits: Sequence[Mapping[str, Any]], lat: np.ndarray, lon: np.ndarray,
              land: np.ndarray, geology: Dict[str, np.ndarray]) -> None:
    """The rocks of each island a region or continent map moved (``edits``
    that move one and kept its rocks), laid in place in ``geology`` on the
    ``land`` it set down: each cell (at ``lat``, ``lon``) on the island
    reads the stamp cell its centre came from through the move."""
    for op in edits or ():
        if not cs._moves_island(op):
            continue
        try:
            params = validate_move(op)
        except ValueError:
            continue
        rocks = params.get("rocks")
        if rocks is None:
            continue
        frame = params["frame"]
        ok = np.isfinite(lat) & np.isfinite(lon) & np.asarray(land, dtype=bool)
        bx, by = _came_from(params, np.nan_to_num(lat), np.nan_to_num(lon))
        with np.errstate(invalid="ignore"):
            rows = np.floor((frame.y_max_km - by) / frame.cell_km)
            cols = np.floor((bx - frame.x_min_km) / frame.cell_km)
        ok &= np.isfinite(rows) & np.isfinite(cols)
        ok &= (rows >= 0) & (rows < frame.h) & (cols >= 0) & (cols < frame.w)
        r = np.where(ok, rows, 0).astype(np.int64)
        c = np.where(ok, cols, 0).astype(np.int64)
        ok &= params["island"][r, c] & (rocks[0][r, c] >= 0)
        if not ok.any():
            continue
        for k, name in enumerate(ROCK_FIELDS):
            if name in geology:
                field = np.asarray(geology[name])
                geology[name] = np.where(ok, rocks[k][r, c], field).astype(field.dtype)


def _corners(params, xs: np.ndarray, ys: np.ndarray):
    """The four stamp cells round each plane point and their weights; cells
    off the stamp have weight 0."""
    frame = params["frame"]
    rows = (frame.y_max_km - ys) / frame.cell_km - 0.5
    cols = (xs - frame.x_min_km) / frame.cell_km - 0.5
    r0 = np.floor(rows)
    c0 = np.floor(cols)
    tr = rows - r0
    tc = cols - c0
    out = []
    for dr, dc, k in ((0, 0, (1 - tr) * (1 - tc)), (0, 1, (1 - tr) * tc),
                      (1, 0, tr * (1 - tc)), (1, 1, tr * tc)):
        r = r0 + dr
        c = c0 + dc
        valid = (r >= 0) & (r < frame.h) & (c >= 0) & (c < frame.w)
        index = (np.clip(r, 0, frame.h - 1).astype(np.int64),
                 np.clip(c, 0, frame.w - 1).astype(np.int64))
        out.append((index, np.where(valid, k, 0.0)))
    return out


def _sample(params, xs: np.ndarray, ys: np.ndarray):
    """(share, floor x share, ground x share, ground, on the island) at
    plane points.

    A point is on the island where the stamp cell nearest it is, so the
    island keeps its cells wherever it is set down (a one-cell islet read
    between four cells would hold a quarter of each, and vanish); its
    ground is read between its own cells only, and off it between the rest,
    as island_moves._ground keeps a coast."""
    share = np.zeros(xs.shape)
    floored = np.zeros(xs.shape)
    grounded = np.zeros(xs.shape)
    land_weight = np.zeros(xs.shape)
    land_sum = np.zeros(xs.shape)
    rest_sum = np.zeros(xs.shape)
    nearest = np.zeros(xs.shape)
    on_land = np.zeros(xs.shape, dtype=bool)
    for index, k in _corners(params, xs, ys):
        s = params["share"][index]
        mark = params["island"][index] & (k > 0.0)
        g = params["ground"][index]
        share += k * s
        floored += k * s * params["floor"][index]
        grounded += k * s * g
        land_weight += k * mark
        land_sum += k * g * mark
        rest_sum += k * g * ~mark
        closer = k > nearest
        on_land = np.where(closer, mark, on_land)
        nearest = np.where(closer, k, nearest)
    with np.errstate(divide="ignore", invalid="ignore"):
        ground = np.where(on_land, land_sum / land_weight, rest_sum / (1.0 - land_weight))
    return share, floored, grounded, np.nan_to_num(ground), on_land


def _near_box(params, x: np.ndarray, y: np.ndarray, margin: float) -> np.ndarray:
    f = params["frame"]
    with np.errstate(invalid="ignore"):
        return ((x >= f.x_min_km - margin) & (x <= f.x_min_km + f.w * f.cell_km + margin)
                & (y <= f.y_max_km + margin) & (y >= f.y_max_km - f.h * f.cell_km - margin))


def lay(params: Mapping[str, Any], z: np.ndarray, lat: np.ndarray, lon: np.ndarray,
        cell_km: float, reached: Optional[np.ndarray] = None,
        lifted: Optional[np.ndarray] = None) -> Tuple[np.ndarray, np.ndarray]:
    """``z`` (cells of ``cell_km`` at ``lat``, ``lon``) with the island moved:
    the old site lowered to the floor round it as its shelf was taken, then
    the island's ground set down at the new place through the rotation,
    ground already higher kept. A cell coarser than the stamp's is the mean
    of up to :data:`MAX_SUPERSAMPLE` squared points across it, and at the
    old site takes the island's own change there (its floor less its
    ground, by its share), never its own height to the floor. Returns the
    heights and the cells set down as the island's land. ``lifted``, when
    given, is marked where the island's land stood at its old site (at
    least half of each cell), the cells it was lifted off."""
    z = np.asarray(z, dtype=np.float64)
    out = z.copy()
    set_down = np.zeros(z.shape, dtype=bool)
    frame = params["frame"]
    n = int(min(MAX_SUPERSAMPLE, max(1, math.ceil(float(cell_km) / frame.cell_km - 1e-6))))
    offsets = ((np.arange(n) + 0.5) / n - 0.5) * float(cell_km)
    dx = np.tile(offsets, n)
    dy = np.repeat(offsets, n)
    ok = np.isfinite(lat) & np.isfinite(lon)
    if reached is not None:
        ok &= reached
    lat = np.nan_to_num(lat)
    lon = np.nan_to_num(lon)
    margin = float(cell_km) + frame.cell_km
    # The old site.
    x, y = frame.forward_km(lat, lon)
    old = ok & _near_box(params, x, y, margin)
    if old.any():
        xs = x[old][:, None] + dx[None, :]
        ys = y[old][:, None] - dy[None, :]
        share, floored, grounded, _ground, on_island = _sample(params, xs, ys)
        if lifted is not None:
            lifted[old] |= on_island.mean(axis=1) >= 0.5
        held = out[old]
        if n > 1:
            # A coarser map's cell takes the island's own change, its mean
            # over the cell: its ground is the coarser step's, read before
            # that step's means are put back, often far below the finer
            # sea floor beside a steep coast. Taken to that floor, the cell
            # rose where the island was lifted off, and the world's coast
            # could choose it as the land its cell keeps.
            out[old] = held + floored.mean(axis=1) - grounded.mean(axis=1)
        else:
            out[old] = held + floored.mean(axis=1) - share.mean(axis=1) * held
    # The new site: each cell reads the old site through the move.
    bx, by = _came_from(params, lat, lon)
    new = ok & _near_box(params, bx, by, margin)
    if new.any():
        xs = bx[new][:, None] + dx[None, :]
        ys = by[new][:, None] - dy[None, :]
        share, _floored, _grounded, ground, on_land = _sample(params, xs, ys)
        weight = np.where(on_land, 1.0, share)
        current = out[new]
        out[new] = current + (weight * np.maximum(0.0, ground - current[:, None])).mean(axis=1)
        set_down[new] = on_land.mean(axis=1) >= 0.5
    return out, set_down


def _boxes(frame, params) -> List[Tuple[slice, slice]]:
    """The windows of ``frame`` a move reaches: round its old site and round
    its new one, one window when they meet."""
    old = cs.box_on(frame, {**params, "polygon": params["polygon"][:4]}, 0, frame.h, 0, frame.w)
    new = cs.box_on(frame, {**params, "polygon": params["polygon"][4:]}, 0, frame.h, 0, frame.w)
    boxes = [box for box in (old, new) if box is not None]
    if len(boxes) == 2:
        (ar, ac), (br, bc) = boxes
        if ar.start < br.stop and br.start < ar.stop and ac.start < bc.stop and bc.start < ac.stop:
            boxes = [(slice(min(ar.start, br.start), max(ar.stop, br.stop)),
                      slice(min(ac.start, bc.start), max(ac.stop, bc.stop)))]
    for rows, cols in boxes:
        if (rows.stop - rows.start) * (cols.stop - cols.start) > cs.MAX_BOX_CELLS:
            raise ValueError("This island is too large to move on the region: move it on "
                             "the World map")
    return boxes


def move(world_dir: str, rid: str, level: str, raw: Mapping[str, Any],
         pending: Sequence[Mapping[str, Any]] = ()) -> Dict[str, Any]:
    """A region island picked at ``raw["pick"]`` set down at ``raw["target"]``,
    turned ``raw["rotation_deg"]``: the world's edit (a fold with its
    ``move``, kept on the finest step's cells), as
    :func:`world.region_sculpt.fold` makes one for a stroke, and what it
    comes to on both maps. Reads only."""
    from .region_sculpt import stored_ground, world_counts
    if not isinstance(raw, Mapping):
        raise ValueError("A region edit is an object")
    picked = island_moves._point(raw.get("pick"), "picked")
    found = _picked(world_dir, rid, level, *picked)
    if found["world"] is not None:
        raise ValueError("This island is the world's own landmass: it moves with the world")
    _whole(found["island"], found["known"])
    sf = found["sf"]
    frame = sf.frame
    grid = found["plan"]["grid"]
    row0, _r1, col0, _c1 = found["bounds"]
    where = {"map": "region", "region": rid, "level": level, "step": int(found["step"]),
             "detail_km": round(float(frame.cell_km), 6)}
    from .region_generation import level_fields
    # Its rocks, as the finest simulated step holds them under it.
    rocks = level_fields(world_dir, rid, level, ROCK_FIELDS, window=found["bounds"],
                         plan=found["plan"])
    edit = move_edit(frame, found["z"], found["known"], found["island"], row0, col0, where, raw,
                     rocks)
    counts = world_counts(world_dir, rid, level, sf, grid)
    from .craters import world_gravity_ms2
    summary = folded(edit, frame, grid, counts, pending,
                     lambda rows, cols: stored_ground(world_dir, rid, level, sf,
                                                      (rows.start, rows.stop,
                                                       cols.start, cols.stop)),
                     world_gravity_ms2(world_dir))
    supplied = str(raw.get("id") or "")
    edit["id"] = supplied if supplied.startswith("edit_") \
        else cs._edit_id(edit).replace("edit_continent_", "edit_region_")
    return {"record": edit, "summary": {**summary, "step": int(found["step"])}}


def move_edit(frame, z: np.ndarray, known: np.ndarray, island: np.ndarray, row0: int,
              col0: int, where: Mapping[str, Any], raw: Mapping[str, Any],
              rocks: Optional[Mapping[str, np.ndarray]] = None) -> Dict[str, Any]:
    """The fold record (without its fold) of an island of ``frame``'s ground
    (``z`` a window with its corner at ``row0``, ``col0``) set down at
    ``raw["target"]`` and turned ``raw["rotation_deg"]``, made on
    ``where``; ``rocks`` (:data:`ROCK_FIELDS` over the same window) go with
    it."""
    stamp = _stamp(frame, z, known, island, row0, col0, rocks)
    target = island_moves._point(raw.get("target"), "target")
    return {
        "mode": cs.FOLD_MODE, "domain": "terrain", "action": "reshape", "tool": TOOL,
        "label": "move island", "made_on": dict(where), "move": stamp,
        "source": _plane_centre(frame, island, row0, col0),
        "target": {"lat": round(target[0], 5), "lon": round(target[1], 5)},
        "rotation_deg": round(island_moves.rotation_deg(raw), 2),
        "lat": round(target[0], 5), "lon": round(target[1], 5),
        "area_km2": stamp["area_km2"],
    }


def folded(edit: Dict[str, Any], frame, grid, counts: np.ndarray,
           pending: Sequence[Mapping[str, Any]], ground,
           gravity_ms2: Optional[float] = None) -> Dict[str, Any]:
    """A moved island's ``fold`` (its change, with the edits still pending
    before it laid on first, averaged over each world cell), put on
    ``edit``, and what it comes to on both maps. ``ground(rows, cols)`` is
    ``frame``'s stored heights over those rows and columns and which of
    them are stored; ``counts`` how many stored cells each world cell
    holds; ``gravity_ms2`` the planet's (a pending impact crater reads
    it)."""
    from .region_sculpt import _cell_centres
    params = validate_move(edit)
    changes, owners = [], []
    set_down = 0
    for rows, cols in _boxes(frame, params):
        z, known = ground(rows, cols)
        lat, lon = _cell_centres(frame, rows, cols)
        reached = known & np.isfinite(lat) & np.isfinite(lon)
        lat, lon = np.nan_to_num(lat), np.nan_to_num(lon)
        for earlier in list(pending)[:cs.MAX_PENDING]:
            if not cs.is_fold(earlier):
                continue
            before = cs.edit_params(earlier, grid.radius_km, gravity_ms2)
            if cs.box_on(frame, before, rows.start, rows.stop, cols.start, cols.stop) is None:
                continue
            z, _land = cs.lay_record(before, z, lat, lon, frame.cell_km, reached=reached)
        after, land = lay(params, z, lat, lon, frame.cell_km, reached)
        changes.append(np.where(reached, after - z, 0.0).ravel())
        owners.append(np.where(reached, cs.world_cells(grid, lat, lon), 0).ravel())
        set_down += int(land.sum())
    change = np.concatenate(changes)
    cells, means = cs.fold_change(change, np.concatenate(owners), counts)
    if cells.size > cs.MAX_FOLD_CELLS:
        raise ValueError("The move changes too much of the world")
    edit["fold"] = {"grid": [int(grid.h), int(grid.w)], "cells": cells.astype(int).tolist(),
                    "delta_m": [float(v) for v in means]}
    return {
        "area_km2": edit["move"]["area_km2"],
        "set_down_cells": set_down,
        "fine_raised_m": round(float(change.max()), 1) if change.size else 0.0,
        "fine_lowered_m": round(float(-change.min()), 1) if change.size else 0.0,
        "world_cells": int(cells.size),
        "world_raised_m": round(float(means.max()), 2) if means.size else 0.0,
        "world_lowered_m": round(float(-means.min()), 2) if means.size else 0.0,
        "detail_km": round(float(frame.cell_km), 4),
    }
