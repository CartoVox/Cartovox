"""Regional depression routing, inherited catchments and river corridors."""

from __future__ import annotations

import heapq
import math
from typing import Any, Dict, Mapping, Tuple

import numpy as np

from . import downscale as ds
from world.regional_refinement_geometry import _neighbourhood, on_ground
from world.regional_refinement_settings import (
    CORRIDOR_DEPTH_DETAIL,
    CORRIDOR_DEPTH_FLOOR_M,
    CORRIDOR_HALF_WIDTH_CELLS,
    CORRIDOR_WARP_CELLS,
    FLOOR_TEXTURE,
    FLOW_PATH_MIN_CELLS,
    FLOW_PATH_WEIGHT,
    _OFFSETS,
)


def _channel_receivers(fields: Mapping[str, np.ndarray]) -> np.ndarray:
    """Where each parent cell's channel goes, as a flat index (-1: nowhere).

    The saved world keeps the receiver each cell's channel follows, and its
    drainage area adds up along it; a lake's own cells are sinks here, as
    the world's split flow ends at standing water, and the lake's water
    leaves at its outlet (`lake_release`). Worlds without it follow the
    larger of the two split-flow shares, then the neighbour with the most
    catchment.
    """
    channel = fields.get("channel_receiver")
    if channel is not None:
        channel = np.asarray(channel, dtype=np.int64)
        lake = fields.get("lake")
        return channel if lake is None else np.where(np.asarray(lake, dtype=bool), -1, channel)
    receiver_a = fields.get("flow_receiver_a")
    if receiver_a is not None:
        receiver_b = fields.get("flow_receiver_b", receiver_a)
        share_a = fields.get("flow_fraction_a")
        share_b = fields.get("flow_fraction_b")
        if share_a is not None and share_b is not None:
            return np.where(np.asarray(share_b) > np.asarray(share_a),
                            receiver_b, receiver_a).astype(np.int64)
        return np.asarray(receiver_a, dtype=np.int64)
    drainage = np.asarray(fields.get("drainage_km2",
                                     np.zeros(fields["elevation"].shape)), dtype=float)
    height, width = drainage.shape
    best = drainage.copy()
    receiver = np.full(drainage.shape, -1, dtype=np.int64)
    rows, cols = np.indices(drainage.shape)
    for dy, dx in _OFFSETS:
        ny = np.clip(rows + dy, 0, height - 1)
        nx = (cols + dx) % width
        value = drainage[ny, nx]
        better = value > best
        best = np.where(better, value, best)
        receiver = np.where(better, ny * width + nx, receiver)
    return receiver


# ---------------------------------------------------------------------------
# Routing on a bounded patch
# ---------------------------------------------------------------------------

def priority_flood(z: np.ndarray, land: np.ndarray, seeds: np.ndarray
                   ) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Priority-Flood (Barnes, Lehman and Mulla 2014) on a bounded patch.

    Floods inward from `seeds` (land cells whose water leaves the patch: the
    coast, the parent's outlets on the rim, the parent's closed basins),
    raising every depression to its spill level. Equal levels are taken in
    the order they were reached, so water crosses a flat towards its outlet
    rather than in parallel lines. A basin no seed reaches is closed: its
    lowest cell becomes a sink of its own.

    Returns the filled surface, each cell's flood parent (flat index, -1 for
    a seed) and the order cells were taken in, which is a valid upstream-last
    order for accumulation.
    """
    height, width = z.shape
    stride = width + 2
    padded = np.full((height + 2, width + 2), np.inf)
    padded[1:-1, 1:-1] = z
    padded_land = np.zeros((height + 2, width + 2), dtype=bool)
    padded_land[1:-1, 1:-1] = land
    offsets = tuple(dy * stride + dx for dy, dx in _OFFSETS)
    starts = np.flatnonzero(seeds.ravel() & land.ravel())
    from . import flood_kernel
    # The compiled flood (world/flood_kernel.py) is the loop below, cell for
    # cell; without the library the loop runs.
    swept = flood_kernel.patch_flood(padded.ravel(), (~padded_land).ravel(), offsets,
                                     (starts // width + 1) * stride + starts % width + 1)
    if swept is not None:
        filled, parent, order = swept
    else:
        filled, parent, order = _flood_loop(padded, padded_land, offsets, starts, width)

    def unpad(values):
        grid = np.asarray(values).reshape(height + 2, width + 2)[1:-1, 1:-1]
        return grid

    filled_grid = np.where(land, unpad(filled), z)
    padded_parent = np.asarray(parent, dtype=np.int64)
    parent_row, parent_col = np.divmod(np.maximum(padded_parent, 0), stride)
    parent_flat = np.where(padded_parent >= 0,
                           (parent_row - 1) * width + (parent_col - 1), -1)
    order_array = np.asarray(order, dtype=np.int64)
    order_row, order_col = np.divmod(order_array, stride)
    return (filled_grid, unpad(parent_flat).astype(np.int64),
            (order_row - 1) * width + (order_col - 1))


def _flood_loop(padded: np.ndarray, padded_land: np.ndarray, offsets, starts: np.ndarray,
                width: int):
    """:func:`priority_flood`'s flood in Python, on the padded patch: the
    filled levels, the flood parents and the order cells were taken in, all
    as padded cells."""
    stride = width + 2
    level = padded.ravel().tolist()
    closed = bytearray((~padded_land).ravel().astype(np.uint8).tobytes())
    parent = [-1] * len(level)
    filled = list(level)
    order = []
    counter = 0
    heap: list = []

    def to_padded(index):
        row, col = divmod(int(index), width)
        return (row + 1) * stride + col + 1

    for index in starts:
        cell = to_padded(index)
        closed[cell] = 1
        heap.append((level[cell], counter, cell))
        counter += 1
    heapq.heapify(heap)
    push, pop = heapq.heappush, heapq.heappop
    while True:
        while heap:
            height_here, _count, cell = pop(heap)
            order.append(cell)
            for offset in offsets:
                other = cell + offset
                if closed[other]:
                    continue
                closed[other] = 1
                value = level[other]
                if value < height_here:
                    value = height_here
                filled[other] = value
                parent[other] = cell
                counter += 1
                push(heap, (value, counter, other))
        # Land no seed reached drains to its own lowest cell.
        remaining = np.frombuffer(bytes(closed), dtype=np.uint8) == 0
        if not remaining.any():
            break
        candidates = np.flatnonzero(remaining)
        cell = int(candidates[np.argmin(np.asarray(level)[candidates])])
        closed[cell] = 1
        heap.append((level[cell], counter, cell))
        counter += 1

    return filled, parent, order


def _steps_km(shape, dy_km: float, dx_km: np.ndarray) -> list:
    """Length of each of the eight moves out of every cell, in km."""
    height, width = shape
    dx = np.broadcast_to(np.asarray(dx_km, dtype=float).reshape(-1, 1), shape)
    return [np.hypot(dy * dy_km, dx_ * dx) for dy, dx_ in _OFFSETS]


def breach(z: np.ndarray, land: np.ndarray, filled: np.ndarray, parent: np.ndarray,
           seeds: np.ndarray, *, blocked=None) -> np.ndarray:
    """A routing surface with every pit cut through rather than filled.

    Filling a depression leaves a flat, and water crossing a flat runs in
    parallel lines to its outlet: the hatching a filled fractal surface
    draws. Breaching (Lindsay 2016, *Hydrological Processes* 30, 846-857)
    instead lowers the least-cost path out of each pit, which the flood
    parents already are, so the water in a hollow gathers at its lowest
    point and leaves by one channel. Only the routing surface is cut; the
    ground drawn is the ground simulated (erosion then cuts it for real).
    """
    routing = np.where(land, z, filled).astype(float).ravel()
    flat_parent = parent.ravel()
    flat_seed = seeds.ravel()
    height, width = z.shape
    padded = np.full((height + 2, width + 2), np.inf)
    padded[1:-1, 1:-1] = np.where(land, z, -np.inf)
    if blocked is not None:
        padded[1:-1, 1:-1][blocked] = np.inf
    lowest = np.full(z.shape, np.inf)
    for dy, dx in _OFFSETS:
        np.minimum(lowest, padded[1 + dy:1 + dy + height, 1 + dx:1 + dx + width], out=lowest)
    pits = np.flatnonzero((land & ~seeds & (lowest >= z)).ravel())
    if not pits.size:
        return routing.reshape(z.shape)
    values = routing.tolist()
    parents = flat_parent.tolist()
    step = 1e-3
    for pit in pits[np.argsort(routing[pits], kind="stable")].tolist():
        level = values[pit]
        cell = parents[pit]
        while cell >= 0:
            level -= step
            if values[cell] <= level:
                break
            values[cell] = level
            if flat_seed[cell]:
                break
            cell = parents[cell]
    return np.asarray(values).reshape(z.shape)


def receivers(routing: np.ndarray, land: np.ndarray, parent: np.ndarray,
              exits: np.ndarray, steps: list, sea_level: float, *, blocked=None) -> np.ndarray:
    """Steepest descent on the routing surface, to land or to the sea.

    Cells marked in `exits` send their water out of the patch. A cell with
    no lower neighbour left after breaching (rare: an exact tie) follows its
    flood parent when that is no higher, and otherwise keeps its water.
    """
    height, width = routing.shape
    padded = np.full((height + 2, width + 2), np.inf)
    padded[1:-1, 1:-1] = routing
    padded_land = np.zeros((height + 2, width + 2), dtype=bool)
    padded_land[1:-1, 1:-1] = land
    inside = np.zeros((height + 2, width + 2), dtype=bool)
    inside[1:-1, 1:-1] = True if blocked is None else ~blocked
    best = np.zeros(routing.shape)
    receiver = np.full(routing.shape, -1, dtype=np.int64)
    rows, cols = np.indices(routing.shape)
    for k, (dy, dx) in enumerate(_OFFSETS):
        window = (slice(1 + dy, 1 + dy + height), slice(1 + dx, 1 + dx + width))
        neighbour = padded[window]
        target_is_land = padded_land[window]
        target_sea = inside[window] & ~target_is_land
        drop = np.where(target_is_land & (neighbour < routing),
                        (routing - neighbour) / steps[k], 0.0)
        drop = np.where(target_sea, np.maximum(routing - float(sea_level), 1e-6) / steps[k],
                        drop)
        better = drop > best
        best = np.where(better, drop, best)
        receiver = np.where(better, (rows + dy) * width + (cols + dx), receiver)
    flat = routing.ravel()
    fallback = np.where((parent >= 0) & (flat[np.maximum(parent, 0)] <= routing), parent, -1)
    receiver = np.where(best > 0.0, receiver, fallback)
    receiver = np.where(exits, -1, receiver)
    return np.where(land, receiver, -1)


def _downstream_order(routing: np.ndarray, flood_order: np.ndarray) -> np.ndarray:
    """Cells from highest to lowest routing level: upstream before downstream."""
    rank = np.empty(routing.size, dtype=np.int64)
    rank[flood_order] = np.arange(flood_order.size)
    unreached = np.ones(routing.size, dtype=bool)
    unreached[flood_order] = False
    rank[unreached] = -1
    # Ascending routing level, later-flooded first among equals; accumulate()
    # walks this backwards.
    return np.lexsort((-rank, routing.ravel()))


def prune_stubs(rivers: np.ndarray, receiver: np.ndarray, drainage: np.ndarray,
                min_cells: int) -> np.ndarray:
    """Drop headwater streams shorter than `min_cells` from a channel mask."""
    if min_cells <= 1 or not rivers.any():
        return rivers
    flat_rivers = rivers.ravel()
    target = receiver.ravel()
    cells = np.flatnonzero(flat_rivers)
    feeders = np.zeros(rivers.size, dtype=np.int64)
    downstream = target[cells]
    joins = downstream[(downstream >= 0)]
    joins = joins[flat_rivers[joins]]
    np.add.at(feeders, joins, 1)
    # Walk each headwater down until it meets another channel (a junction)
    # or ends; a run shorter than the minimum is removed.
    keep = flat_rivers.copy()
    for head in cells[feeders[cells] == 0].tolist():
        run = [head]
        cell = head
        while True:
            nxt = int(target[cell])
            if nxt < 0 or not flat_rivers[nxt] or feeders[nxt] > 1 or len(run) >= min_cells:
                break
            run.append(nxt)
            cell = nxt
        if len(run) < min_cells:
            nxt = int(target[run[-1]])
            # A short stream that joins a river is a stub; one standing
            # alone (a short coastal stream) is kept.
            if nxt >= 0 and flat_rivers[nxt]:
                keep[run] = False
    return keep.reshape(rivers.shape)


def accumulate(weight: np.ndarray, receiver: np.ndarray, order: np.ndarray,
               land: np.ndarray) -> np.ndarray:
    """Pass every cell's water to its receiver, upstream cells first."""
    from . import tile_kernel
    # The compiled sweep (world/tile_kernel.py) is the loop below, cell for
    # cell; without the library the loop runs.
    swept = tile_kernel.accumulate(weight, receiver, order)
    if swept is not None:
        return np.where(land, swept.reshape(land.shape), 0.0)
    total = np.asarray(weight, dtype=float).ravel().tolist()
    target = receiver.ravel().tolist()
    for index in order[::-1].tolist():
        downstream = target[index]
        if downstream >= 0:
            total[downstream] += total[index]
    return np.where(land, np.asarray(total).reshape(land.shape), 0.0)


# ---------------------------------------------------------------------------
# Boundary conditions from the parent
# ---------------------------------------------------------------------------

def _local(index: int, window, width: int) -> Tuple[float, float, bool]:
    """A parent cell's row and unwrapped column in the window's frame."""
    row, col = divmod(int(index), width)
    if "source_origin" in window:
        row += window["source_origin"][0]
        col += window["source_origin"][1]
        width = window["source_width"]
    local_row = row - window["row0"]
    # Of the column's representations one world apart, the one nearest the
    # window's middle: a cell just west of the window is at -1, not width-1.
    local_col = (col - window["col0"]) % width
    if local_col >= (window["col1"] - window["col0"]) / 2.0 + width / 2.0:
        local_col -= width
    inside = (0 <= local_row < window["row1"] - window["row0"]
              and 0 <= local_col < window["col1"] - window["col0"])
    return local_row, local_col, inside


def _segment_closeness(shape, a, b, reach: float, weight: float, out: np.ndarray) -> None:
    """Raise `out` to `weight` x (1 - distance/reach)^2 around segment a-b."""
    height, width = shape
    (ay, ax), (by, bx) = a, b
    top = max(0, int(math.floor(min(ay, by) - reach)))
    bottom = min(height, int(math.ceil(max(ay, by) + reach)) + 1)
    left = max(0, int(math.floor(min(ax, bx) - reach)))
    right = min(width, int(math.ceil(max(ax, bx) + reach)) + 1)
    if top >= bottom or left >= right:
        return
    yy, xx = np.mgrid[top:bottom, left:right].astype(float)
    yy += 0.5
    xx += 0.5
    vy, vx = by - ay, bx - ax
    length = vy * vy + vx * vx
    t = np.zeros_like(yy) if length <= 0 else np.clip(
        ((yy - ay) * vy + (xx - ax) * vx) / length, 0.0, 1.0)
    distance = np.hypot(yy - (ay + t * vy), xx - (ax + t * vx))
    closeness = float(weight) * np.clip(1.0 - distance / reach, 0.0, 1.0) ** 2
    region = out[top:bottom, left:right]
    np.maximum(region, closeness, out=region)


def _entry_cell(shape, source, target) -> Tuple[int, int]:
    """The first fine cell inside the patch on the way from source to target."""
    height, width = shape
    (sy, sx), (ty, tx) = source, target
    for t in np.linspace(0.0, 1.0, 64):
        y = sy + (ty - sy) * t
        x = sx + (tx - sx) * t
        if 0 <= y < height and 0 <= x < width:
            return int(y), int(x)
    return int(min(max(ty, 0), height - 1)), int(min(max(tx, 0), width - 1))


def world_neighbours(row: int, col: int, height: int, width: int):
    """A parent cell's eight neighbours as the world routes between them
    (world/sphere.py, neighbors8): longitude wraps, and past a pole the
    neighbour is on the same row half way round the world."""
    half = width // 2
    for dy, dx in _OFFSETS:
        r = row + dy
        if r < 0 or r >= height:
            yield row, (col + dx - half) % width
        else:
            yield r, (col + dx) % width


def crosses_pole(index: int, target: int, width: int, height: int) -> bool:
    """Whether a parent link runs over a pole: both ends on the first (or the
    last) row, more than one column apart. Such a link leaves the child map at
    its pole edge, whichever column it comes down on."""
    row, col = divmod(int(index), width)
    t_row, t_col = divmod(int(target), width)
    if row != t_row or row not in (0, height - 1):
        return False
    return abs((t_col - col + width // 2) % width - width // 2) > 1


def lake_release(fields, row: int, col: int, cell_area_km2: float) -> float:
    """Catchment a parent cell gathers that none of its neighbours sends it, km2.

    At a lake's outlet that is the lake's own catchment, which the world
    lets out there (world/settled_water.py): what is left of the outlet's
    catchment after its own ground and the shares its neighbours' flow
    receivers send it. Nothing for a cell whose water all arrives by them.
    """
    height, width = fields["elevation"].shape
    drainage = fields["drainage_km2"]
    index = row * width + col
    if fields.get("channel_receiver") is not None:
        receiver = _channel_receivers(fields)
        arriving = 0.0
        for r, c in set(world_neighbours(row, col, height, width)):
            if int(receiver[r, c]) == index:
                arriving += float(drainage[r, c])
        return max(0.0, float(drainage[row, col]) - arriving - cell_area_km2)
    receiver_a = fields.get("flow_receiver_a")
    if receiver_a is None:
        return 0.0
    receiver_b = fields.get("flow_receiver_b", receiver_a)
    share_a = fields.get("flow_fraction_a")
    share_b = fields.get("flow_fraction_b")
    arriving = 0.0
    for r, c in set(world_neighbours(row, col, height, width)):
        if int(receiver_a[r, c]) == index:
            arriving += float(drainage[r, c]) * (1.0 if share_a is None else float(share_a[r, c]))
        if share_b is not None and int(receiver_b[r, c]) == index:
            arriving += float(drainage[r, c]) * float(share_b[r, c])
    return max(0.0, float(drainage[row, col]) - arriving - cell_area_km2)


def parent_boundary(fields, window, coarse_land, cell_area) -> Dict[str, Any]:
    """Parent rivers, outlets and inflows expressed on the fine patch.

    * `segments`: every parent flow link inside the window, and every one
      that enters it, as a weighted segment between cell centres in fine
      cells: a river at full weight, any other link that already gathers
      FLOW_PATH_MIN_CELLS of catchment at FLOW_PATH_WEIGHT. The second kind
      keeps the parent's basins: without it the fine relief can tip the
      water of a whole parent valley into its neighbour's.
    * `exits`: rim cells where the parent's water leaves the window, and the
      lowest cell of every closed parent basin inside it.
    * `inflow_area` / `inflow_discharge`: the catchment and mean discharge of
      every parent cell outside the window that drains into it, injected
      where its channel crosses the rim, and of every lake the world lets
      out at an outlet in the window, injected there.

    A child map whose window reaches a pole has that pole for its edge. The
    world's water crosses it from the first row to the same row half way
    round the world, so a link over the pole leaves at the pole edge above
    the cell it starts from, and comes back in (with its catchment) at the
    pole edge above the cell it reaches, wherever the two lie.
    """
    height, width = fields["elevation"].shape
    factor = window["factor"]
    shape = window["shape"]
    receiver = _channel_receivers(fields)
    rivers = np.asarray(fields.get("is_river", np.zeros((height, width), bool)), dtype=bool)
    land = np.asarray(fields["land"], dtype=bool) if "land" in fields else \
        np.asarray(fields["elevation"]) > 0.0
    drainage = np.asarray(fields.get("drainage_km2", np.zeros((height, width))), dtype=float)
    discharge = np.asarray(fields.get("discharge_mean_m3s", np.zeros((height, width))), dtype=float)
    outlets = fields.get("lake_outlet")

    def centre(local_row, local_col):
        return ((local_row + 0.5) * factor, (local_col + 0.5) * factor)

    polar = "source_origin" not in window
    rows_window = window["row1"] - window["row0"]
    pole_rows = [row for row, at_edge in ((0, window["row0"] == 0),
                                          (height - 1, window["row1"] == height))
                 if polar and at_edge]

    def over_pole(local_row, local_col):
        """The point on the pole edge above (or below) a cell, in fine cells."""
        y = 0.0 if local_row == 0 else float(rows_window * factor)
        return (y, (local_col + 0.5) * factor)

    def link_weight(global_row, global_col, local_row):
        if rivers[global_row, global_col]:
            return 1.0
        if drainage[global_row, global_col] >= FLOW_PATH_MIN_CELLS * float(cell_area[local_row]):
            return FLOW_PATH_WEIGHT
        return 0.0

    segments = []
    exits = np.zeros(shape, dtype=bool)
    inflow_area = np.zeros(shape)
    inflow_discharge = np.zeros(shape)
    sinks = []
    rows = window["row1"] - window["row0"]
    cols = window["col1"] - window["col0"]

    for local_row in range(rows):
        for local_col in range(cols):
            if not coarse_land[local_row, local_col]:
                continue
            global_row = window["rows"][local_row]
            global_col = window["cols"][local_col]
            target = int(receiver[global_row, global_col])
            here = centre(local_row, local_col)
            if outlets is not None and outlets[global_row, global_col]:
                # A lake's outlet: the world's flow stops at standing water
                # and the lake's water leaves again here, so the fine patch
                # releases it here too (the lake's own cells are sinks, as
                # the world's are).
                release = lake_release(fields, global_row, global_col,
                                       float(cell_area[local_row]))
                if release > 0.0:
                    y = int(min(max(here[0], 0), shape[0] - 1))
                    x = int(min(max(here[1], 0), shape[1] - 1))
                    inflow_area[y, x] += release
                    inflow_discharge[y, x] += float(discharge[global_row, global_col]) * release \
                        / max(float(drainage[global_row, global_col]), 1e-9)
            if target < 0:
                # A closed parent basin: its water ends here, so the fine
                # patch needs a sink here too (placed at the block's lowest
                # cell once the fine terrain exists).
                sinks.append((local_row, local_col))
                continue
            if polar and crosses_pole(global_row * width + global_col, target, width, height):
                continue        # over the pole: below, with the links coming back
            target_row, target_col, inside = _local(target, window, width)
            there = centre(target_row, target_col)
            weight = link_weight(global_row, global_col, local_row)
            if weight:
                segments.append((here, there, weight))
            if not inside and land[global_row, global_col]:
                # The parent's water leaves the window here.
                y, x = _entry_cell(shape, there, here)
                exits[y, x] = True
    # Parent cells just outside the window that drain into it.
    ring = set()
    for local_row in range(-1, rows + 1):
        for local_col in (-1, cols):
            ring.add((local_row, local_col))
    for local_col in range(0, cols):
        ring.add((-1, local_col))
        ring.add((rows, local_col))
    for local_row, local_col in sorted(ring):
        global_row = window["row0"] + local_row
        if "source_origin" in window:
            global_row -= window["source_origin"][0]
        if not 0 <= global_row < height:
            continue
        if "source_origin" in window:
            global_col = window["col0"] + local_col - window["source_origin"][1]
            if not 0 <= global_col < width:
                continue
        else:
            global_col = (window["col0"] + local_col) % width
        if not land[global_row, global_col]:
            continue
        target = int(receiver[global_row, global_col])
        if target < 0 or (polar and crosses_pole(global_row * width + global_col, target, width, height)):
            continue
        target_row, target_col, inside = _local(target, window, width)
        if not inside:
            continue
        here = centre(local_row, local_col)
        there = centre(target_row, target_col)
        weight = link_weight(global_row, global_col, min(max(local_row, 0), rows - 1))
        if weight:
            segments.append((here, there, weight))
        # Injected at the centre of the parent cell it drains into, on its
        # corridor, rather than on the rim: a rim cell sits beside the rim
        # cells where the world's other water leaves, and a large river
        # injected there could leave by one of them at once.
        y = int(min(max(there[0], 0), shape[0] - 1))
        x = int(min(max(there[1], 0), shape[1] - 1))
        inflow_area[y, x] += float(drainage[global_row, global_col])
        inflow_discharge[y, x] += float(discharge[global_row, global_col])
    # Over the pole: out at the pole edge above the cell a link starts from,
    # back in at the pole edge above the cell it reaches.
    for pole_row in pole_rows:
        for global_col in range(width):
            if not land[pole_row, global_col]:
                continue
            source = pole_row * width + global_col
            target = int(receiver[pole_row, global_col])
            if target < 0 or not crosses_pole(source, target, width, height):
                continue
            weight = link_weight(pole_row, global_col, pole_row - window["row0"])
            local_row, local_col, inside = _local(source, window, width)
            if inside:
                here = centre(local_row, local_col)
                edge = over_pole(local_row, local_col)
                if weight:
                    segments.append((here, edge, weight))
                y, x = _entry_cell(shape, (edge[0] - 0.5 if local_row == 0 else edge[0] + 0.5, edge[1]), here)
                exits[y, x] = True
            target_row, target_col, inside = _local(target, window, width)
            if inside:
                there = centre(target_row, target_col)
                if weight:
                    segments.append((over_pole(target_row, target_col), there, weight))
                y = int(min(max(there[0], 0), shape[0] - 1))
                x = int(min(max(there[1], 0), shape[1] - 1))
                inflow_area[y, x] += float(drainage[pole_row, global_col])
                inflow_discharge[y, x] += float(discharge[pole_row, global_col])
    return {"segments": segments, "exits": exits, "sinks": sinks,
            "inflow_area": inflow_area, "inflow_discharge": inflow_discharge}


def corridor_depth(shape, segments, factor: int, detail_amplitude: np.ndarray,
                   rng, spread=None, warp_noise=None, fixed=()) -> np.ndarray:
    """How deep each fine cell sits in a parent river's corridor, in metres.

    The parent's course is a chain of straight links between cell centres.
    The corridor is laid along it through a smooth generated warp of up to
    a third of a parent cell, so it bends as a valley does and the river
    in it does not run ruler-straight for a whole parent cell. Near the
    poles the warp is laid out on the ground (`spread`, see
    regional_refinement_geometry.ground_spread), as the relief is.
    ``warp_noise`` is the pair of noise fields (rows, columns) to warp by,
    when the caller draws them (a continent tile, from continent-wide
    coordinates); otherwise they are drawn from ``rng``.

    ``fixed`` segments (a drawn course, ``continent_terrain.course_segments``)
    bend already and are laid where they are, without the warp.
    """
    reach = max(1.0, CORRIDOR_HALF_WIDTH_CELLS * factor)
    padding = int(math.ceil(factor * 0.4)) + 1
    grown = (shape[0] + 2 * padding, shape[1] + 2 * padding)
    from . import tile_kernel
    # The compiled corridors (world/tile_kernel.py) lay the links below one
    # after another, cell for cell; without the library the loop runs.
    segments = list(segments)
    closeness = tile_kernel.closeness(grown, segments, reach, padding) if segments else None
    if closeness is None:
        closeness = np.zeros(grown)
        for (ay, ax), (by, bx), weight in segments:
            _segment_closeness(grown, (ay + padding, ax + padding),
                               (by + padding, bx + padding), reach, weight, closeness)
    start = max(2, int(round(max(shape) / max(factor, 1))))
    warp = CORRIDOR_WARP_CELLS * factor
    spread = np.ones(shape[0]) if spread is None else spread
    if warp_noise is None:
        warp_noise = (on_ground(ds._fbm(rng, shape, octaves=3, start=start), spread),
                      on_ground(ds._fbm(rng, shape, octaves=3, start=start), spread))
    rows = (np.arange(shape[0]) + padding)[:, None] + warp * warp_noise[0]
    cols = (np.arange(shape[1]) + padding)[None, :] + warp * warp_noise[1]
    rows = np.clip(np.round(rows).astype(int), 0, grown[0] - 1)
    cols = np.clip(np.round(cols).astype(int), 0, grown[1] - 1)
    closeness = closeness[rows, cols]
    if fixed:
        fixed = list(fixed)
        laid = tile_kernel.closeness(shape, fixed, reach)
        if laid is None:
            laid = np.zeros(shape)
            for a, b, weight in fixed:
                _segment_closeness(shape, a, b, reach, weight, laid)
        closeness = np.maximum(closeness, laid)
    return closeness * (CORRIDOR_DEPTH_DETAIL * detail_amplitude + CORRIDOR_DEPTH_FLOOR_M)


def catchments_entering_paving(receiver, land, paved):
    """Unbuilt cells whose downstream path meets a town, or None if none do."""
    if paved is None or not paved.any():
        return None
    down = receiver.ravel()
    built = paved.ravel()
    incoming = (~built & land.ravel() & (down >= 0) & built[np.maximum(down, 0)])
    if not incoming.any():
        return None
    cell = np.arange(down.size)
    stop = np.where(built | (down < 0), cell, down)
    for _ in range(down.size.bit_length()):
        jump = stop[stop]
        if np.array_equal(jump, stop):
            break
        stop = jump
    return (built[stop] & ~built).reshape(land.shape)


def divert_built_catchments(z, land, exits, steps, sea_level, receiver, paved):
    """Replace the parts of a bounded forest whose water would enter paving.

    A catchment draining elsewhere keeps every receiver. Once a diversion
    rejoins that forest it cannot turn back into the diverted catchment.
    Rain already on a roof keeps its local drain to the edge of the town.
    """
    affected = catchments_entering_paving(receiver, land, paved)
    if affected is None:
        return None
    natural = land & ~paved
    # Only real shores drain to sea. A basin surrounded by paving keeps
    # its own sink if it cannot reach the rim or a natural coast.
    coast = land & ~_neighbourhood(land, np.min)
    seeds = natural & (coast | exits)
    filled, parent, _ = priority_flood(z, natural, seeds)
    surface = breach(z, natural, filled, parent, seeds, blocked=paved)
    diverted = receivers(surface, natural, parent, exits, steps, sea_level, blocked=paved)
    return np.where(affected, diverted, receiver), affected, filled


def _route(z, land, exits, steps, sea_level, area, inflow_area, floor=None, *, paved=None):
    """Route the fine ground; `floor` fills the routing surface only.

    The floor is the world's own depression conditioning: inside a hollow
    the world routes its water across, the fine ground is filled to the
    world's routing level (less the river corridors), so the water crosses
    it where the world's rivers do instead of wandering over the fine
    relief of its floor to whichever rim cell is lowest. A share of the
    fine relief is kept on the fill: a plane drains in parallel lines, and
    a floor with texture gathers its water into branching channels. The
    ground itself is not raised.
    """
    if floor is not None:
        lifted, level, smooth = floor
        z = np.where(lifted, np.maximum(z, level + FLOOR_TEXTURE * (z - smooth)), z)
    coast = land & ~_neighbourhood(land, np.min)
    seeds = (coast | exits) & land
    filled, parent, flood_order = priority_flood(z, land, seeds)
    routing = breach(z, land, filled, parent, seeds)
    receiver = receivers(routing, land, parent, exits, steps, sea_level)
    diversion = divert_built_catchments(z, land, exits, steps, sea_level, receiver, paved)
    if diversion is None:
        order = _downstream_order(routing, flood_order)
    else:
        from .channel_wander import upstream_first
        receiver, affected, natural_fill = diversion
        filled = np.where(affected, natural_fill, filled)
        order = upstream_first(receiver.ravel())[::-1]
    drainage = accumulate(np.where(land, area, 0.0) + inflow_area, receiver, order, land)
    return filled, receiver, order, drainage


def _slope_to_receiver(z, receiver, dy_km, dx_km):
    height, width = z.shape
    flat = z.ravel()
    target = receiver.ravel()
    valid = target >= 0
    rows, cols = np.divmod(np.arange(z.size), width)
    t_rows, t_cols = np.divmod(np.where(valid, target, 0), width)
    dx = np.asarray(dx_km)[rows]
    distance = np.hypot((t_rows - rows) * dy_km, (t_cols - cols) * dx) * 1000.0
    drop = np.where(valid, flat - flat[np.where(valid, target, 0)], 0.0)
    return np.clip(drop / np.maximum(distance, 1.0), 0.0, None).reshape(z.shape)
