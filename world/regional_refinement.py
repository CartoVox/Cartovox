"""Regional refinement: a finer simulation of one child map, nested in its world.

The HD region (`world.downscale`) answers "what might this rectangle look
like closer up?" for as long as the author looks at it. A refinement is the
same idea made into part of the world: a regional child map re-simulated at
2, 4 or 8 times the parent's resolution, saved with the child map, and drawn
from its own data -- relief, rivers, rainfall and biomes -- wherever that
child map is shown.

What makes it a *nested* simulation rather than a sharper picture is that
the parent world supplies its boundary conditions, and the refinement is
checked against them:

* **Terrain.** Sub-cell relief is generated (fractal detail scaled by the
  relief the parent already has there), cut by stream-power erosion at the
  fine cell size, and corrected so every parent cell's mean height survives.
  The correction is spread smoothly, not per block, so no cell edges show.
* **Coast.** Wherever a parent cell and all its neighbours are land (or all
  sea) the fine cells stay land (or sea). Only the band of parent cells that
  touch the coast is free, so the refined shoreline stays within one parent
  cell of the parent's and gains its bays and headlands there.
* **Rivers.** Every parent river's course is burned into the fine terrain as
  a shallow corridor half a parent cell wide (the AGREE method), so the
  trunk rivers run where the world says they do while the fine relief picks
  the exact line. Water leaves the window only where the parent's water
  leaves it; a river entering from outside brings its whole upstream
  catchment and discharge with it. Tributaries are not drawn: they are
  where water goes on the refined ground.
* **Climate.** Temperature follows the fine terrain by the world's own lapse
  rate; rainfall is redistributed onto windward slopes and away from lee
  slopes. Both are conserved per parent cell, so the refinement agrees with
  the parent at its edges and only moves heat and water about inside a cell.
* **Biomes.** Each fine cell takes whichever biome of its parent cell and the
  eight around it has the climate closest to the fine cell's own (analogue
  downscaling). A boundary therefore moves to where the finer climate puts
  it, but no biome the parent does not have nearby is invented. The one
  exception is the tree line, which the fine relief genuinely resolves.
* **Settlements.** Each town stays in its parent cell and is placed on the
  best ground inside it: by a river if one runs there, on the gentlest
  slope, at the coast if it is a port.

The whole refinement is seeded on the world, the child map's bounds and the
factor, so refining the same child map twice gives the same arrays. It
reads the parent and never writes it: the parent's files are the same bytes
before and after.
"""

from __future__ import annotations

import heapq
import json
import math
import os
import re
import shutil
import time
from typing import Any, Dict, Mapping, Optional, Tuple

import numpy as np

from . import downscale as ds

SCHEMA_VERSION = 1
ALGORITHM = "cartovox-regional-refinement-v1"

#: Refinement factors an author may choose. Past eight the generated detail
#: outweighs what the parent simulation contributed to a fine cell.
FACTORS = (2, 4, 8)
DEFAULT_FACTOR = 4

#: Parent cells carried around the child map on every side. The erosion,
#: the river corridors and the biome analogues look one or two cells out;
#: nothing in the margin is reported, only drawn where the sheet reaches it.
MARGIN_CELLS = 3

#: Fine cells one refinement may hold, margin included. A child map too big
#: for its factor is refined at the next coarser one, and says so.
MAX_FINE_CELLS = 600_000

#: Stream-power erosion passes over the generated relief, and the share of
#: the window's relief the most active channels may remove in total. The
#: same detachment-limited law as the HD region (`downscale.erode`).
EROSION_PASSES = 5
EROSION_STRENGTH = 0.22

#: River corridors: half-width in parent cells, and depth as a multiple of
#: the local generated detail (plus a floor in metres). Deep enough that the
#: fine noise cannot turn a trunk river out of its parent's course; shallow
#: and wide enough that the fine ground, not a ruler, draws its line.
CORRIDOR_HALF_WIDTH_CELLS = 0.5
CORRIDOR_WARP_CELLS = 0.3

#: The parent's flow paths that are not drawn rivers but already gather this
#: many cells of catchment are laid in as corridors too, at this share of a
#: river corridor's depth (see parent_boundary).
FLOW_PATH_MIN_CELLS = 3.0
FLOW_PATH_WEIGHT = 0.5

#: Fewest fine cells of catchment a drawn channel needs. The parent's own
#: threshold (9,000 km2) is about this many cells at the Full tier.
MIN_CHANNEL_CELLS = 12

#: A headwater stream shorter than this many fine cells is not drawn: at the
#: size a child map is read it is a hair on the side of its river, and
#: dropping it is the usual cartographic pruning of a drainage network. The
#: water it carries is still in the river below.
MIN_HEAD_CELLS = 3
CORRIDOR_DEPTH_DETAIL = 1.1
CORRIDOR_DEPTH_FLOOR_M = 8.0

#: Biome analogues: how far apart two climates are, in degrees and in the
#: log of rainfall, before the nearer parent cell stops winning.
ANALOGUE_TEMPERATURE_C = 1.5
ANALOGUE_LOG_RAIN = 0.18
ANALOGUE_DISTANCE_WEIGHT = 1.0

#: Where a child map's refinement is kept, beside the world it refines. It is
#: a cache: the record in `regional_projects.json` is the child map's, and
#: the arrays can be simulated again from it bit for bit.
CACHE_DIR = ".regional-refinements"

#: The child map views drawn from refined data. Realm territories are the
#: parent's; they are not re-simulated and keep the ordinary lens.
REFINED_VIEWS = ("relief", "biomes", "precipitation")

SHEET_WIDTH = 1800

PARENT_FIELDS = (
    "elevation", "land", "is_river", "lake", "drainage_km2",
    "flow_receiver_a", "flow_receiver_b", "flow_fraction_a", "flow_fraction_b",
    "discharge_mean_m3s", "temp_annual", "temp_warmest", "temp_coldest",
    "precip_annual", "runoff_annual_mm", "wind_u", "wind_v", "biome_id",
)

_OFFSETS = ((-1, -1), (-1, 0), (-1, 1), (0, -1), (0, 1), (1, -1), (1, 0), (1, 1))


# ---------------------------------------------------------------------------
# The window
# ---------------------------------------------------------------------------

def _rng(seed: int, bounds, factor: int):
    """One stream per world, child-map bounds and factor, and nothing else."""
    south, north, west, east = (int(round(float(value) * 1000)) for value in bounds)
    key = (int(seed) * 0x9E3779B97F4A7C15 + south * 0xBF58476D1CE4E5B9
           + north * 0x94D049BB133111EB + west * 0x2545F4914F6CDD1D
           + east * 0xD6E8FEB86659FD93 + int(factor) * 0xA0761D6478BD642F
           + 0x5EED_A24)
    return np.random.default_rng(key % (2 ** 63))


def fit_factor(bounds, factor: int, height: int, width: int,
               margin: int = MARGIN_CELLS) -> int:
    """The factor asked for, or the coarser one the cell budget allows."""
    factor = int(factor)
    if factor not in FACTORS:
        raise ValueError(f"Refinement must be one of {FACTORS}, not {factor!r}")
    south, north, west, east = bounds
    rows = (north - south) / (180.0 / height) + 2 * margin + 1
    cols = (east - west) / (360.0 / width) + 2 * margin + 1
    while factor > FACTORS[0] and rows * cols * factor * factor > MAX_FINE_CELLS:
        factor //= 2
    return factor


def _window(bounds, height: int, width: int, factor: int,
            margin: int = MARGIN_CELLS) -> Dict[str, Any]:
    """Coarse rows and columns under a child map, with its margin.

    Columns are kept unwrapped (a window over the date line runs past 180)
    and taken modulo the grid when read, as the child map's bounds are.
    """
    south, north, west, east = (float(value) for value in bounds)
    dlat = 180.0 / height
    dlon = 360.0 / width
    row0 = max(0, int(math.floor((90.0 - north) / dlat)) - margin)
    row1 = min(height, int(math.ceil((90.0 - south) / dlat)) + margin)
    col0 = int(math.floor((west + 180.0) / dlon)) - margin
    col1 = int(math.ceil((east + 180.0) / dlon)) + margin
    if row1 - row0 < 3 or col1 - col0 < 3:
        raise ValueError("This child map is too small to refine")
    if col1 - col0 > width:
        raise ValueError("This child map is wider than the world")
    # The parent cells whose centres lie inside the child map: what is
    # measured. A lens smaller than a cell measures the cell under its centre.
    centres_lat = 90.0 - (np.arange(row0, row1) + 0.5) * dlat
    centres_lon = -180.0 + (np.arange(col0, col1) + 0.5) * dlon
    inner_rows = np.flatnonzero((centres_lat <= north) & (centres_lat >= south))
    inner_cols = np.flatnonzero((centres_lon >= west) & (centres_lon <= east))
    if not inner_rows.size:
        inner_rows = np.array([int(np.argmin(np.abs(centres_lat - (north + south) / 2)))])
    if not inner_cols.size:
        inner_cols = np.array([int(np.argmin(np.abs(centres_lon - (west + east) / 2)))])
    return {
        "row0": row0, "row1": row1, "col0": col0, "col1": col1,
        "rows": np.arange(row0, row1), "cols": np.arange(col0, col1) % width,
        "dlat": dlat, "dlon": dlon, "factor": int(factor),
        "inner": (int(inner_rows[0]), int(inner_rows[-1]) + 1,
                  int(inner_cols[0]), int(inner_cols[-1]) + 1),
        "shape": ((row1 - row0) * factor, (col1 - col0) * factor),
    }


def _take(fields: Mapping[str, np.ndarray], name: str, window, dtype=float):
    field = fields.get(name)
    if field is None:
        return None
    return np.asarray(field)[np.ix_(window["rows"], window["cols"])].astype(dtype)


def _channel_receivers(fields: Mapping[str, np.ndarray]) -> np.ndarray:
    """Where each parent cell's channel goes, as a flat index (-1: nowhere).

    The saved world keeps the two cells its flow is split between; the
    channel follows the larger share, as the parent's own river graph does.
    Worlds without them fall back on the neighbour with the most catchment.
    """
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
# Conservative resampling
# ---------------------------------------------------------------------------

def conserve(fine: np.ndarray, coarse: np.ndarray, factor: int, *,
             multiplicative: bool = False, iterations: int = 6) -> np.ndarray:
    """Make every block of `fine` average to its `coarse` cell, smoothly.

    A per-block correction is exact but steps at every block edge, which a
    hillshade shows as a grid. Spreading the correction bilinearly is smooth
    but only nearly exact, so it is iterated (each pass removes most of what
    is left) and the last hair of residual is taken out per block.
    """
    out = np.asarray(fine, dtype=float).copy()
    coarse = np.asarray(coarse, dtype=float)
    for _ in range(int(iterations)):
        mean = ds._block_mean(out, factor)
        if multiplicative:
            ratio = np.where(mean > 1e-9, coarse / np.maximum(mean, 1e-9), 1.0)
            out *= np.clip(ds._bilinear(ratio, factor), 0.0, None)
        else:
            out += ds._bilinear(coarse - mean, factor)
    mean = ds._block_mean(out, factor)
    if multiplicative:
        out *= ds._expand(np.where(mean > 1e-9, coarse / np.maximum(mean, 1e-9), 1.0), factor)
    else:
        out += ds._expand(coarse - mean, factor)
    return out


def _neighbourhood(field: np.ndarray, reducer) -> np.ndarray:
    """3 x 3 reduction with the window's edges repeated outward."""
    padded = np.pad(field, 1, mode="edge")
    height, width = field.shape
    stack = [padded[1 + dy:1 + dy + height, 1 + dx:1 + dx + width]
             for dy in (-1, 0, 1) for dx in (-1, 0, 1)]
    return reducer(np.stack(stack), axis=0)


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
    level = padded.ravel().tolist()
    closed = bytearray((~padded_land).ravel().astype(np.uint8).tobytes())
    parent = [-1] * len(level)
    filled = list(level)
    offsets = tuple(dy * stride + dx for dy, dx in _OFFSETS)
    order = []
    counter = 0
    heap: list = []

    def to_padded(index):
        row, col = divmod(int(index), width)
        return (row + 1) * stride + col + 1

    for index in np.flatnonzero(seeds.ravel() & land.ravel()):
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


def _steps_km(shape, dy_km: float, dx_km: np.ndarray) -> list:
    """Length of each of the eight moves out of every cell, in km."""
    height, width = shape
    dx = np.broadcast_to(np.asarray(dx_km, dtype=float).reshape(-1, 1), shape)
    return [np.hypot(dy * dy_km, dx_ * dx) for dy, dx_ in _OFFSETS]


def breach(z: np.ndarray, land: np.ndarray, filled: np.ndarray, parent: np.ndarray,
           seeds: np.ndarray) -> np.ndarray:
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
              exits: np.ndarray, steps: list, sea_level: float) -> np.ndarray:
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
    inside[1:-1, 1:-1] = True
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
    local_row = row - window["row0"]
    local_col = (col - window["col0"]) % width
    if local_col > (window["col1"] - window["col0"]) + width / 2:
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
      where its channel crosses the rim.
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

    def centre(local_row, local_col):
        return ((local_row + 0.5) * factor, (local_col + 0.5) * factor)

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
            if target < 0:
                # A closed parent basin: its water ends here, so the fine
                # patch needs a sink here too (placed at the block's lowest
                # cell once the fine terrain exists).
                sinks.append((local_row, local_col))
                continue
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
        if not 0 <= global_row < height:
            continue
        global_col = (window["col0"] + local_col) % width
        if not land[global_row, global_col]:
            continue
        target = int(receiver[global_row, global_col])
        if target < 0:
            continue
        target_row, target_col, inside = _local(target, window, width)
        if not inside:
            continue
        here = centre(local_row, local_col)
        there = centre(target_row, target_col)
        weight = link_weight(global_row, global_col, min(max(local_row, 0), rows - 1))
        if weight:
            segments.append((here, there, weight))
        y, x = _entry_cell(shape, here, there)
        inflow_area[y, x] += float(drainage[global_row, global_col])
        inflow_discharge[y, x] += float(discharge[global_row, global_col])
    return {"segments": segments, "exits": exits, "sinks": sinks,
            "inflow_area": inflow_area, "inflow_discharge": inflow_discharge}


def corridor_depth(shape, segments, factor: int, detail_amplitude: np.ndarray,
                   rng) -> np.ndarray:
    """How deep each fine cell sits in a parent river's corridor, in metres.

    The parent's course is a chain of straight links between cell centres.
    The corridor is laid along it through a smooth generated warp of up to
    a third of a parent cell, so it bends as a valley does and the river
    in it does not run ruler-straight for a whole parent cell.
    """
    reach = max(1.0, CORRIDOR_HALF_WIDTH_CELLS * factor)
    padding = int(math.ceil(factor * 0.4)) + 1
    grown = (shape[0] + 2 * padding, shape[1] + 2 * padding)
    closeness = np.zeros(grown)
    for (ay, ax), (by, bx), weight in segments:
        _segment_closeness(grown, (ay + padding, ax + padding),
                           (by + padding, bx + padding), reach, weight, closeness)
    start = max(2, int(round(max(shape) / max(factor, 1))))
    warp = CORRIDOR_WARP_CELLS * factor
    rows = (np.arange(shape[0]) + padding)[:, None] + warp * ds._fbm(
        rng, shape, octaves=3, start=start)
    cols = (np.arange(shape[1]) + padding)[None, :] + warp * ds._fbm(
        rng, shape, octaves=3, start=start)
    rows = np.clip(np.round(rows).astype(int), 0, grown[0] - 1)
    cols = np.clip(np.round(cols).astype(int), 0, grown[1] - 1)
    return closeness[rows, cols] * (CORRIDOR_DEPTH_DETAIL * detail_amplitude
                                    + CORRIDOR_DEPTH_FLOOR_M)


# ---------------------------------------------------------------------------
# The simulation
# ---------------------------------------------------------------------------

def _grid_geometry(window, planet_radius_km: float, height: int):
    factor = window["factor"]
    fine_rows = window["shape"][0]
    dy_km = math.pi * float(planet_radius_km) / height / factor
    lat = 90.0 - (window["row0"] + (np.arange(fine_rows) + 0.5) / factor) * window["dlat"]
    # The grid is equirectangular with square cells at the equator (width
    # twice height), so an east-west step shrinks with the cosine of latitude.
    ratio = (window["dlon"] / window["dlat"])
    dx_km = dy_km * ratio * np.cos(np.deg2rad(np.clip(lat, -89.9, 89.9)))
    return dy_km, np.maximum(dx_km, dy_km * 0.02), lat


def _route(z, land, exits, steps, sea_level, area, inflow_area):
    coast = land & ~_neighbourhood(land, np.min)
    seeds = (coast | exits) & land
    filled, parent, flood_order = priority_flood(z, land, seeds)
    routing = breach(z, land, filled, parent, seeds)
    receiver = receivers(routing, land, parent, exits, steps, sea_level)
    order = _downstream_order(routing, flood_order)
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


def simulate(fields: Mapping[str, np.ndarray], cfg, bounds, factor: int, seed: int,
             *, settlements=(), timings: Optional[Dict[str, float]] = None
             ) -> Dict[str, Any]:
    """Refine one child map's window. Pure: reads `fields`, returns arrays."""
    timings = {} if timings is None else timings
    clock = time.perf_counter()

    def lap(name):
        nonlocal clock
        now = time.perf_counter()
        timings[name] = round(timings.get(name, 0.0) + now - clock, 3)
        clock = now

    elevation = np.asarray(fields["elevation"], dtype=float)
    height, width = elevation.shape
    factor = fit_factor(bounds, factor, height, width)
    window = _window(bounds, height, width, factor)
    sea_level = float(getattr(cfg, "sea_level_m", 0.0))
    radius_km = float(getattr(cfg, "radius_km", 6100.0))
    dy_km, dx_km, fine_lat = _grid_geometry(window, radius_km, height)
    shape = window["shape"]
    steps = _steps_km(shape, dy_km, dx_km)
    area = np.broadcast_to((dy_km * dx_km).reshape(-1, 1), shape).copy()
    rng = _rng(seed, bounds, factor)

    coarse_z = _take(fields, "elevation", window)
    coarse_land = (_take(fields, "land", window, bool) if "land" in fields
                   else coarse_z > sea_level)

    # -- terrain: generated detail, scaled by the relief already there -----
    relief = ds._bilinear(ds._coarse_relief(coarse_z), factor)
    octaves = max(1, int(round(math.log2(factor))) + 2)
    noise = ds._fbm(rng, shape, octaves=octaves, start=max(coarse_z.shape))
    detail = noise * relief * ds.DETAIL_FRACTION / ds._FBM_RANGE
    z = conserve(ds._bilinear(coarse_z, factor) + detail, coarse_z, factor)
    detail_amplitude = ds._bilinear(ds._block_mean(np.abs(detail), factor), factor)

    # -- coast: interior land stays land, open sea stays sea ----------------
    keep_land = ds._expand(_neighbourhood(coarse_land, np.min), factor).astype(bool)
    keep_sea = ds._expand(~_neighbourhood(coarse_land, np.max), factor).astype(bool)

    def guard(values):
        values = np.where(keep_land, np.maximum(values, sea_level + 1.0), values)
        return np.where(keep_sea, np.minimum(values, sea_level - 1.0), values)

    z = guard(z)
    lap("terrain")

    # -- rivers: the parent's courses as corridors, its outlets and inflows -
    coarse_area = (dy_km * factor) * (dx_km[::factor] * factor)
    boundary = parent_boundary(fields, window, coarse_land, coarse_area)
    burn = corridor_depth(shape, boundary["segments"], factor, detail_amplitude, rng)
    above_sea = z > sea_level
    z = np.where(above_sea, np.maximum(z - burn, sea_level + 0.5), z)
    exits = boundary["exits"].copy()
    for row, col in boundary["sinks"]:
        block = z[row * factor:(row + 1) * factor, col * factor:(col + 1) * factor]
        low = np.unravel_index(int(np.argmin(block)), block.shape)
        exits[row * factor + low[0], col * factor + low[1]] = True
    lap("boundary")

    # -- erosion at the fine cell size ---------------------------------------
    land = z > sea_level
    if land.any():
        window_relief = float(np.percentile(z[land], 97) - np.percentile(z[land], 3))
        for _ in range(EROSION_PASSES):
            filled, receiver, _order, drainage = _route(
                z, land, exits & land, steps, sea_level, area, boundary["inflow_area"])
            slope = _slope_to_receiver(filled, receiver, dy_km, dx_km)
            power = np.sqrt(np.maximum(drainage, 0.0)) * slope
            peak = float(np.percentile(power[land], 99)) if land.any() else 0.0
            if peak <= 0.0:
                break
            cut = power / peak * window_relief * EROSION_STRENGTH / EROSION_PASSES
            z = np.where(land, np.maximum(z - cut, sea_level + 0.5), z)
    lap("erosion")

    # Put the parent's cell means back, then the coast guard again.
    z = guard(conserve(z, coarse_z, factor))
    land = z > sea_level
    lap("conservation")

    # -- climate ------------------------------------------------------------
    lapse = float(getattr(cfg, "lapse_rate_c_per_km", 6.2))
    lifted = (np.maximum(z, sea_level) - ds._bilinear(np.maximum(coarse_z, sea_level), factor)) / 1000.0
    climate = {}
    for name in ("temp_annual", "temp_warmest", "temp_coldest"):
        coarse = _take(fields, name, window)
        if coarse is None:
            continue
        climate[name] = conserve(ds._bilinear(coarse, factor) - lifted * lapse, coarse, factor)
    coarse_rain = _take(fields, "precip_annual", window)
    rain = None
    if coarse_rain is not None:
        base = np.maximum(ds._bilinear(coarse_rain, factor), 0.0)
        wind_u = _take(fields, "wind_u", window)
        wind_v = _take(fields, "wind_v", window)
        if wind_u is not None and wind_v is not None:
            u = ds._bilinear(wind_u, factor)
            v = ds._bilinear(wind_v, factor)
            speed = np.maximum(np.hypot(u, v), 1e-6)
            grad_y, grad_x = np.gradient(np.maximum(z, sea_level))
            # Rows run south, so a northward wind climbs against the row index.
            ascent = (grad_x / (dx_km[:, None] * 1000.0) * u
                      - grad_y / (dy_km * 1000.0) * v) / speed
            factor_rain = np.clip(1.0 + ascent * ds.OROGRAPHIC_GAIN_PER_M * 1000.0,
                                  ds.RAIN_SHADOW_MIN, ds.OROGRAPHIC_MAX)
            base = base * np.where(speed > 1e-3, factor_rain, 1.0)
        rain = conserve(base, np.maximum(coarse_rain, 0.0), factor, multiplicative=True)
    runoff = None
    coarse_runoff = _take(fields, "runoff_annual_mm", window)
    if coarse_runoff is not None:
        scale = (np.ones(shape) if rain is None else
                 rain / np.maximum(ds._bilinear(np.maximum(coarse_rain, 0.0), factor), 1e-6))
        runoff = conserve(np.maximum(ds._bilinear(coarse_runoff, factor), 0.0) * np.clip(scale, 0.0, 6.0),
                          np.maximum(coarse_runoff, 0.0), factor, multiplicative=True)
    lap("climate")

    # -- water on the finished ground -----------------------------------------
    # A parent lake keeps its place and its size; the fine ground decides its
    # shore: inside the lake's smoothed footprint the lower ground floods
    # first, so the shoreline follows the refined valleys and spurs.
    coarse_lake = _take(fields, "lake", window, float)
    if coarse_lake is not None and coarse_lake.any():
        depth_cue = ((ds._bilinear(coarse_z, factor) - z)
                     / (2.0 * detail_amplitude + CORRIDOR_DEPTH_FLOOR_M))
        lake = land & (ds._bilinear(coarse_lake, factor) + 0.5 * np.clip(depth_cue, -1.0, 1.0) > 0.5)
    else:
        lake = np.zeros(shape, dtype=bool)
    coarse_shown = _take(fields, "lake_displayed", window, float)
    lake_shown = (lake & (ds._bilinear(coarse_shown, factor) > 0.3)) if coarse_shown is not None \
        else lake
    filled, receiver, order, drainage = _route(
        z, land, exits & land, steps, sea_level, area, boundary["inflow_area"])
    seconds_year = (float(getattr(cfg, "year_length_days", 365.25))
                    * float(getattr(cfg, "day_length_hours", 24.0)) * 3600.0)
    if runoff is not None:
        local_q = runoff / 1000.0 * area * 1.0e6 / seconds_year
    else:
        local_q = np.zeros(shape)
    discharge = accumulate(np.where(land, local_q, 0.0) + boundary["inflow_discharge"],
                           receiver, order, land)
    # A channel is drawn where the catchment and the flow would be drawn on
    # the parent at the parent's own cell count: the map's density of rivers
    # on the page stays the same and the streams it shows get smaller. On a
    # coarse parent that would mean a channel in nearly every fine cell, so
    # a channel also needs MIN_CHANNEL_CELLS of catchment, which is what the
    # Full tier's own threshold comes to. Both stay far above a real channel
    # head (under a square kilometre), so no stream is drawn that the ground
    # could not carry.
    parent_area = float(getattr(cfg, "river_threshold_km2", 9000.0))
    area_threshold = max(parent_area / factor ** 2,
                         MIN_CHANNEL_CELLS * float(np.median(area)))
    flow_threshold = (float(getattr(cfg, "river_min_mean_discharge_m3s", 6.0))
                      * area_threshold / max(parent_area, 1e-6))
    channels = land & (drainage >= area_threshold) & (
        discharge >= flow_threshold if runoff is not None else True)
    rivers = prune_stubs(channels & ~lake, receiver, drainage, MIN_HEAD_CELLS)
    # The relief sheet leaves out the small lakes the parent's relief leaves
    # out, so there a river is drawn on through them.
    drawn = prune_stubs(channels & ~lake_shown & ~_lake_backwater(lake & ~lake_shown, drainage),
                        receiver, drainage, MIN_HEAD_CELLS)
    lap("hydrology")

    # -- biomes -------------------------------------------------------------
    biome = _downscale_biomes(fields, window, cfg, z, land, lake, climate, rain,
                              fine_lat, rng)
    lap("biomes")

    placed = _site_settlements(settlements, window, z, land, lake, rivers, drainage,
                               dy_km, dx_km, width)
    lap("settlements")

    return {
        "window": window, "factor": factor, "dy_km": dy_km, "dx_km": dx_km,
        "fine_lat": fine_lat, "sea_level": sea_level,
        "elevation": z, "land": land, "lake": lake, "lake_shown": lake_shown, "filled": filled,
        "receiver": receiver, "drainage_km2": drainage, "discharge_m3s": discharge,
        "is_river": rivers, "river_drawn": drawn,
        "temperature_c": climate.get("temp_annual"), "precip_mm": rain,
        "biome_id": biome, "settlements": placed, "boundary": boundary,
        "thresholds": {"area_km2": area_threshold, "discharge_m3s": flow_threshold},
    }


def _lake_backwater(lake: np.ndarray, drainage: np.ndarray) -> np.ndarray:
    """Lake cells off the river that runs through each lake.

    A lake floor is flat, and the water crossing it runs in several parallel
    lines to its outlet. Where a lake is not drawn, only the through-flow is:
    the cells carrying at least half of the most any cell of that lake
    carries.
    """
    if not lake.any():
        return np.zeros(lake.shape, dtype=bool)
    try:
        import cv2
    except ImportError:  # pragma: no cover - cv2 ships with the app
        return lake.copy()
    count, labels = cv2.connectedComponents(lake.astype(np.uint8), connectivity=8)
    largest = np.zeros(count)
    np.maximum.at(largest, labels[lake], drainage[lake])
    return lake & (drainage < 0.5 * largest[labels])


def _downscale_biomes(fields, window, cfg, z, land, lake, climate, rain, fine_lat, rng):
    """Analogue downscaling of the parent's biomes onto the fine climate."""
    from .biomes import BIOME_INDEX

    factor = window["factor"]
    shape = z.shape
    coarse = _take(fields, "biome_id", window, np.int64)
    if coarse is None:
        return np.zeros(shape, dtype=np.int16)
    coarse_temp = _take(fields, "temp_annual", window)
    coarse_rain = _take(fields, "precip_annual", window)
    fine_temp = climate.get("temp_annual")
    rows, cols = coarse.shape
    first_land = BIOME_INDEX["ice_cap"]
    water_classes = {BIOME_INDEX["lake"], BIOME_INDEX["salt_pan"]}

    # Where each fine cell sits in its parent cell, warped a little by
    # generated noise so an ecotone the climate says nothing about is not a
    # straight line along the parent grid.
    fine_rows, fine_cols = np.indices(shape).astype(float)
    warp = 0.35 * factor
    fine_rows += ds._fbm(rng, shape, octaves=3, start=max(rows, cols)) * warp
    fine_cols += ds._fbm(rng, shape, octaves=3, start=max(rows, cols)) * warp
    home_row = np.clip((np.arange(shape[0]) // factor), 0, rows - 1)
    home_col = np.clip((np.arange(shape[1]) // factor), 0, cols - 1)
    home_row = np.broadcast_to(home_row[:, None], shape)
    home_col = np.broadcast_to(home_col[None, :], shape)

    best_cost = np.full(shape, np.inf)
    best = np.full(shape, -1, dtype=np.int64)
    log_rain = None if rain is None else np.log(np.maximum(rain, 1.0))
    for dy in (-1, 0, 1):
        for dx in (-1, 0, 1):
            source_row = np.clip(home_row + dy, 0, rows - 1)
            source_col = np.clip(home_col + dx, 0, cols - 1)
            candidate = coarse[source_row, source_col]
            usable = (candidate >= first_land) & ~np.isin(candidate, list(water_classes))
            centre_row = (source_row + 0.5) * factor
            centre_col = (source_col + 0.5) * factor
            cost = ANALOGUE_DISTANCE_WEIGHT * (
                (fine_rows + 0.5 - centre_row) ** 2 + (fine_cols + 0.5 - centre_col) ** 2) / factor ** 2
            if fine_temp is not None and coarse_temp is not None:
                cost = cost + ((fine_temp - coarse_temp[source_row, source_col])
                               / ANALOGUE_TEMPERATURE_C) ** 2
            if log_rain is not None and coarse_rain is not None:
                cost = cost + ((log_rain - np.log(np.maximum(
                    coarse_rain[source_row, source_col], 1.0))) / ANALOGUE_LOG_RAIN) ** 2
            better = usable & (cost < best_cost)
            best_cost = np.where(better, cost, best_cost)
            best = np.where(better, candidate, best)

    # The tree line is the one boundary the fine relief genuinely resolves.
    treeline = (float(getattr(cfg, "treeline_base_m", 4300.0))
                - float(getattr(cfg, "treeline_fall_m_per_deg", 55.0)) * np.abs(fine_lat))[:, None]
    alpine = land & (z > treeline) & (treeline > 300.0)
    below = land & (best == BIOME_INDEX["alpine"]) & (z < treeline - 150.0)
    if below.any():
        # A valley under a parent alpine cell takes the best non-alpine
        # neighbour, when the parent has one there.
        second = _best_excluding(coarse, home_row, home_col, fine_rows, fine_cols, factor,
                                 fine_temp, coarse_temp, log_rain, coarse_rain,
                                 first_land, water_classes, BIOME_INDEX["alpine"])
        best = np.where(below & (second >= 0), second, best)
    best = np.where(alpine, BIOME_INDEX["alpine"], best)
    warm = climate.get("temp_warmest")
    if warm is not None:
        best = np.where(alpine & (warm < 0.0), BIOME_INDEX["ice_cap"], best)
    parent_block = coarse[home_row, home_col]
    best = np.where(land & (best < 0), np.maximum(parent_block, first_land), best)

    # Water: the sea by depth, as the world's own classifier does it.
    out = np.where(land, best, BIOME_INDEX["ocean"])
    sea = ~land
    shelf = sea & (z > -float(getattr(cfg, "shelf_sea_depth_m", 220.0)))
    out = np.where(shelf, BIOME_INDEX["shelf"], out)
    if fine_temp is not None:
        reef = shelf & (z > -float(getattr(cfg, "reef_max_depth_m", 70.0))) & (
            fine_temp > float(getattr(cfg, "reef_min_temp_c", 21.0)))
        out = np.where(reef, BIOME_INDEX["reef"], out)
    out = np.where(lake, BIOME_INDEX["lake"], out)
    return out.astype(np.int16)


def _best_excluding(coarse, home_row, home_col, fine_rows, fine_cols, factor,
                    fine_temp, coarse_temp, log_rain, coarse_rain, first_land,
                    water_classes, excluded):
    rows, cols = coarse.shape
    best_cost = np.full(home_row.shape, np.inf)
    best = np.full(home_row.shape, -1, dtype=np.int64)
    for dy in (-1, 0, 1):
        for dx in (-1, 0, 1):
            source_row = np.clip(home_row + dy, 0, rows - 1)
            source_col = np.clip(home_col + dx, 0, cols - 1)
            candidate = coarse[source_row, source_col]
            usable = ((candidate >= first_land) & (candidate != excluded)
                      & ~np.isin(candidate, list(water_classes)))
            cost = ((fine_rows + 0.5 - (source_row + 0.5) * factor) ** 2
                    + (fine_cols + 0.5 - (source_col + 0.5) * factor) ** 2) / factor ** 2
            if fine_temp is not None and coarse_temp is not None:
                cost = cost + ((fine_temp - coarse_temp[source_row, source_col])
                               / ANALOGUE_TEMPERATURE_C) ** 2
            if log_rain is not None and coarse_rain is not None:
                cost = cost + ((log_rain - np.log(np.maximum(
                    coarse_rain[source_row, source_col], 1.0))) / ANALOGUE_LOG_RAIN) ** 2
            better = usable & (cost < best_cost)
            best_cost = np.where(better, cost, best_cost)
            best = np.where(better, candidate, best)
    return best


# ---------------------------------------------------------------------------
# Settlements on the refined ground
# ---------------------------------------------------------------------------

def _site_settlements(settlements, window, z, land, lake, rivers, drainage,
                      dy_km, dx_km, width):
    """Each town on the best ground inside its own parent cell."""
    factor = window["factor"]
    height_f, width_f = z.shape
    placed = {}
    if not settlements:
        return placed
    gy, gx = np.gradient(z)
    slope = np.hypot(gy / (dy_km * 1000.0), gx / (dx_km[:, None] * 1000.0))
    land_slope = slope[land]
    steep = float(np.percentile(land_slope, 90)) if land_slope.size else 1.0
    by_river = _neighbourhood(rivers, np.max)
    by_sea = land & _neighbourhood(~land, np.max)
    biggest = float(np.log1p(drainage[rivers].max())) if rivers.any() else 1.0
    for row in settlements:
        try:
            lat = float(row["lat"])
            lon = float(row["lon"])
        except (KeyError, TypeError, ValueError):
            continue
        local_row = int(math.floor((90.0 - lat) / window["dlat"])) - window["row0"]
        col = int(math.floor((lon + 180.0) / window["dlon"]))
        local_col = (col - window["col0"]) % int(round(360.0 / window["dlon"]))
        if not (0 <= local_row < window["row1"] - window["row0"]
                and 0 <= local_col < window["col1"] - window["col0"]):
            continue
        rows_ = slice(local_row * factor, (local_row + 1) * factor)
        cols_ = slice(local_col * factor, (local_col + 1) * factor)
        ground = land[rows_, cols_] & ~lake[rows_, cols_]
        if not ground.any():
            continue
        block_z = z[rows_, cols_]
        span = max(float(block_z[ground].max() - block_z[ground].min()), 1.0)
        score = (-np.clip(slope[rows_, cols_] / max(steep, 1e-6), 0.0, 3.0)
                 - 0.3 * (block_z - block_z[ground].min()) / span)
        river_here = by_river[rows_, cols_] & ~rivers[rows_, cols_]
        score = score + np.where(river_here, 2.0 + 0.5 * np.log1p(
            _neighbourhood(np.where(rivers, drainage, 0.0), np.max)[rows_, cols_]) / biggest, 0.0)
        if row.get("port"):
            score = score + np.where(by_sea[rows_, cols_], 1.5, 0.0)
        score = np.where(ground, score, -np.inf)
        best = np.unravel_index(int(np.argmax(score)), score.shape)
        fine_row = local_row * factor + best[0]
        fine_col = local_col * factor + best[1]
        new_lat = 90.0 - (window["row0"] + (fine_row + 0.5) / factor) * window["dlat"]
        new_lon = -180.0 + (window["col0"] + (fine_col + 0.5) / factor) * window["dlon"]
        new_lon = ((new_lon + 180.0) % 360.0) - 180.0
        moved = math.hypot((lat - new_lat) * 111.2,
                           (((lon - new_lon + 180.0) % 360.0) - 180.0) * 111.2
                           * math.cos(math.radians(lat)))
        placed[str(row["id"])] = {
            "lat": round(new_lat, 5), "lon": round(new_lon, 5),
            "from_lat": round(lat, 5), "from_lon": round(lon, 5),
            "moved_km": round(moved, 1),
            "by_river": bool(by_river[fine_row, fine_col]),
            "by_sea": bool(by_sea[fine_row, fine_col]),
        }
    return placed


# ---------------------------------------------------------------------------
# Measurements
# ---------------------------------------------------------------------------

def _round(value, digits=3):
    if value is None or not np.isfinite(value):
        return None
    return round(float(value), digits)


def _channel_length_km(rivers, receiver, dy_km, dx_km, width):
    rows, cols = np.nonzero(rivers)
    target = receiver[rows, cols]
    valid = target >= 0
    t_rows, t_cols = np.divmod(np.where(valid, target, 0), width)
    dx = np.asarray(dx_km)[rows] if np.ndim(dx_km) else np.full(rows.shape, float(dx_km))
    step = np.hypot((t_rows - rows) * dy_km, (t_cols - cols) * dx)
    # A channel that ends at the window edge still ran half a cell.
    return float(np.where(valid, step, 0.5 * dy_km).sum())


def _spacing_km(rivers, land, dx_km):
    """Mean east-west gap between channels crossed on a land transect."""
    gaps = []
    for row in range(rivers.shape[0]):
        cols = np.flatnonzero(rivers[row])
        if cols.size < 2:
            continue
        step = float(dx_km[row]) if np.ndim(dx_km) else float(dx_km)
        for a, b in zip(cols[:-1], cols[1:]):
            if b - a > 1 and land[row, a:b].all():
                gaps.append((b - a) * step)
    return (float(np.mean(gaps)) if gaps else None), len(gaps)


def measure(result: Mapping[str, Any], fields: Mapping[str, np.ndarray]) -> Dict[str, Any]:
    """What the refinement added, and how well it agrees with its parent."""
    window = result["window"]
    factor = result["factor"]
    height, width = fields["elevation"].shape
    r0, r1, c0, c1 = window["inner"]
    fine = (slice(r0 * factor, r1 * factor), slice(c0 * factor, c1 * factor))
    dy_km = result["dy_km"]
    dx_fine = result["dx_km"][fine[0]]
    dx_coarse = dx_fine[::factor] * factor
    fine_w = result["elevation"].shape[1]

    coarse_z = _take(fields, "elevation", window)[r0:r1, c0:c1]
    coarse_land = (_take(fields, "land", window, bool) if "land" in fields
                   else _take(fields, "elevation", window) > 0.0)
    coarse_land_all = coarse_land
    coarse_land = coarse_land[r0:r1, c0:c1]
    coarse_rivers = _take(fields, "is_river", window, bool)
    coarse_drainage = _take(fields, "drainage_km2", window)
    receiver_global = _channel_receivers(fields)[np.ix_(window["rows"], window["cols"])]

    z = result["elevation"][fine]
    land = result["land"][fine]
    rivers = result["is_river"][fine]
    drainage = result["drainage_km2"][fine]

    out: Dict[str, Any] = {"factor": factor,
                           "parent_cell_km": _round(dy_km * factor, 2),
                           "fine_cell_km": _round(dy_km, 3)}
    fine_area = float((np.broadcast_to(dx_fine[:, None], land.shape) * dy_km)[land].sum())
    coarse_area = float((np.broadcast_to(dx_coarse[:, None], coarse_land.shape)
                         * dy_km * factor)[coarse_land].sum())

    # Detail gained: channel length per area and the spacing between them.
    parent = {}
    if coarse_rivers is not None:
        inner_rivers = coarse_rivers[r0:r1, c0:c1]
        local_receiver = np.full(coarse_rivers.shape, -1, dtype=np.int64)
        rows_w = window["row1"] - window["row0"]
        cols_w = window["col1"] - window["col0"]
        for (row, col) in zip(*np.nonzero(coarse_rivers)):
            target = int(receiver_global[row, col])
            if target < 0:
                continue
            t_row, t_col, inside = _local(target, window, width)
            t_row, t_col = int(round(t_row)), int(round(t_col))
            local_receiver[row, col] = (t_row * cols_w + t_col) if inside else -1
        inner_receiver = np.full(inner_rivers.shape, -1, dtype=np.int64)
        for (row, col) in zip(*np.nonzero(inner_rivers)):
            target = local_receiver[row + r0, col + c0]
            if target < 0:
                inner_receiver[row, col] = -1
                continue
            t_row, t_col = divmod(int(target), cols_w)
            t_row -= r0
            t_col -= c0
            inner_receiver[row, col] = (t_row * (c1 - c0) + t_col
                                        if 0 <= t_row < r1 - r0 and 0 <= t_col < c1 - c0 else -1)
        parent_length = _channel_length_km(inner_rivers, inner_receiver, dy_km * factor,
                                           dx_coarse, c1 - c0)
        parent_spacing, parent_gaps = _spacing_km(inner_rivers, coarse_land, dx_coarse)
        parent = {
            "drainage_density_km_per_km2": _round(parent_length / coarse_area, 5) if coarse_area else None,
            "channel_spacing_km": _round(parent_spacing, 1), "spacing_samples": parent_gaps,
            "river_cells": int(inner_rivers.sum()),
        }
    # The fine receivers index the whole patch; re-index them to the crop.
    crop_receiver = np.full(rivers.shape, -1, dtype=np.int64)
    full_receiver = result["receiver"][fine]
    valid = full_receiver >= 0
    t_rows, t_cols = np.divmod(np.where(valid, full_receiver, 0), fine_w)
    t_rows -= r0 * factor
    t_cols -= c0 * factor
    inside = valid & (t_rows >= 0) & (t_rows < rivers.shape[0]) & (t_cols >= 0) & (t_cols < rivers.shape[1])
    crop_receiver[inside] = (t_rows * rivers.shape[1] + t_cols)[inside]
    fine_length = _channel_length_km(rivers, crop_receiver, dy_km, dx_fine, rivers.shape[1])
    fine_spacing, fine_gaps = _spacing_km(rivers, land, dx_fine)
    refined = {
        "drainage_density_km_per_km2": _round(fine_length / fine_area, 5) if fine_area else None,
        "channel_spacing_km": _round(fine_spacing, 1), "spacing_samples": fine_gaps,
        "river_cells": int(rivers.sum()),
    }
    # Relief: the mean slope, and how much height varies inside a parent cell.
    gy, gx = np.gradient(z)
    fine_slope = np.hypot(gy / dy_km, gx / dx_fine[:, None])
    cy, cx = np.gradient(coarse_z) if min(coarse_z.shape) > 1 else (np.zeros_like(coarse_z),) * 2
    coarse_slope = np.hypot(cy / (dy_km * factor), cx / dx_coarse[:, None])
    sub_cell = z.reshape(r1 - r0, factor, c1 - c0, factor).std(axis=(1, 3))
    refined["mean_slope_m_per_km"] = _round(fine_slope[land].mean(), 2) if land.any() else None
    parent["mean_slope_m_per_km"] = _round(coarse_slope[coarse_land].mean(), 2) if coarse_land.any() else None
    refined["sub_cell_relief_m"] = _round(sub_cell[coarse_land].mean(), 1) if coarse_land.any() else None
    out["parent"] = parent
    out["refined"] = refined
    if parent.get("drainage_density_km_per_km2") and refined.get("drainage_density_km_per_km2"):
        out["drainage_density_gain"] = _round(refined["drainage_density_km_per_km2"]
                                              / parent["drainage_density_km_per_km2"], 2)

    # Rivers: do the parent's rivers run in the refinement, carrying as much?
    if coarse_rivers is not None and coarse_drainage is not None:
        inner_rivers = coarse_rivers[r0:r1, c0:c1]
        inner_drainage = coarse_drainage[r0:r1, c0:c1]
        # A river is kept when a refined channel runs in its parent cell or
        # along its edge; its catchment is the most any fine cell of the
        # parent cell gathers, which is where the river leaves the cell.
        grown = _neighbourhood(result["is_river"], np.max)[fine]
        present_blocks = grown.reshape(r1 - r0, factor, c1 - c0, factor).any(axis=(1, 3))
        block_best = drainage.reshape(r1 - r0, factor, c1 - c0, factor).max(axis=(1, 3))
        present = present_blocks[inner_rivers]
        ratio = block_best[inner_rivers] / np.maximum(inner_drainage[inner_rivers], 1e-6)
        out["rivers"] = {
            "parent_river_cells": int(inner_rivers.sum()),
            "catchment_matched_share": _round(catchment_matched_share(
                result["is_river"], result["drainage_km2"], inner_rivers, inner_drainage,
                factor, (r0, c0)), 3),
            "reproduced_share": _round(present.mean(), 3) if present.size else None,
            "catchment_ratio_median": _round(np.median(ratio[present]), 3) if present.any() else None,
            "catchment_within_factor_1_5_share": _round(np.mean((ratio[present] > 1 / 1.5)
                                                                 & (ratio[present] < 1.5)), 3)
            if present.any() else None,
        }
        out["rivers"].update(_edge_agreement(result, fields, window, receiver_global,
                                             coarse_rivers, coarse_drainage))

    # Coast: does the refined land stand where the parent's does?
    block_land = land.reshape(r1 - r0, factor, c1 - c0, factor).mean(axis=(1, 3))
    agree = (block_land >= 0.5) == coarse_land
    out["coast"] = {"parent_cells_agreeing_share": _round(agree.mean(), 4)}
    distance = _coast_distance_km(result, coarse_land_all, window, fine, dy_km)
    if distance is not None:
        out["coast"].update(distance)

    # Conservation: each parent cell's mean, back from the fine cells.
    blocks = lambda values: values.reshape(r1 - r0, factor, c1 - c0, factor).mean(axis=(1, 3))
    error = np.abs(blocks(z) - coarse_z)
    conservation = {"elevation_max_error_m": _round(error.max(), 3),
                    "elevation_median_error_m": _round(np.median(error), 4)}
    temperature = result.get("temperature_c")
    coarse_temp = _take(fields, "temp_annual", window)
    if temperature is not None and coarse_temp is not None:
        conservation["temperature_max_error_c"] = _round(
            np.abs(blocks(temperature[fine]) - coarse_temp[r0:r1, c0:c1]).max(), 4)
        lapse_spread = temperature[fine].reshape(r1 - r0, factor, c1 - c0, factor)
        out["climate"] = {"sub_cell_temperature_range_c": _round(
            (lapse_spread.max(axis=(1, 3)) - lapse_spread.min(axis=(1, 3)))[coarse_land].mean(), 2)
            if coarse_land.any() else None}
    rain = result.get("precip_mm")
    coarse_rain = _take(fields, "precip_annual", window)
    if rain is not None and coarse_rain is not None:
        target = coarse_rain[r0:r1, c0:c1]
        conservation["rainfall_max_error_share"] = _round(
            np.max(np.abs(blocks(rain[fine]) - target) / np.maximum(target, 1.0)), 5)
        spread = rain[fine].reshape(r1 - r0, factor, c1 - c0, factor)
        out.setdefault("climate", {})["sub_cell_rain_ratio"] = _round(
            np.median((spread.max(axis=(1, 3)) / np.maximum(spread.min(axis=(1, 3)), 1.0))[coarse_land]), 2) \
            if coarse_land.any() else None
    out["conservation"] = conservation

    # Biomes: finer boundaries, the same biomes.
    coarse_biome = _take(fields, "biome_id", window, np.int64)
    if coarse_biome is not None:
        fine_biome = result["biome_id"][fine]
        home = ds._expand(coarse_biome[r0:r1, c0:c1], factor)
        out["biomes"] = {
            "same_as_parent_cell_share": _round(np.mean(fine_biome[land] == home[land]), 4)
            if land.any() else None,
            "parent_boundary_km_per_1000km2": _round(
                _boundary_km(coarse_biome[r0:r1, c0:c1], coarse_land, dy_km * factor, dx_coarse)
                / max(coarse_area, 1e-6) * 1000.0, 3),
            "refined_boundary_km_per_1000km2": _round(
                _boundary_km(fine_biome, land, dy_km, dx_fine) / max(fine_area, 1e-6) * 1000.0, 3),
        }
    placed = result.get("settlements") or {}
    if placed:
        moved = [row["moved_km"] for row in placed.values()]
        out["settlements"] = {
            "count": len(placed),
            "by_river_share": _round(np.mean([row["by_river"] for row in placed.values()]), 3),
            "mean_moved_km": _round(np.mean(moved), 1),
            "max_moved_km": _round(np.max(moved), 1),
        }
    return out


def catchment_matched_share(fine_rivers, fine_drainage, parent_rivers, parent_drainage,
                            factor: int, offset=(0, 0), tolerance: float = 1.5):
    """Share of parent river cells with a refined channel of the same size near.

    A refined channel carrying between 1/1.5 and 1.5 times the parent
    cell's catchment must run within one parent cell of it. Within one
    cell, because the refined river may run anywhere in its corridor and
    join its tributaries a cell earlier or later than the parent did.
    """
    carried = np.where(fine_rivers, fine_drainage, 0.0)
    row0, col0 = offset
    hits = []
    for row, col in zip(*np.nonzero(parent_rivers)):
        top = (row + row0 - 1) * factor
        left = (col + col0 - 1) * factor
        near = carried[max(0, top):top + 3 * factor, max(0, left):left + 3 * factor]
        values = near[near > 0] / max(float(parent_drainage[row, col]), 1e-6)
        hits.append(bool(((values > 1 / tolerance) & (values < tolerance)).any()))
    return float(np.mean(hits)) if hits else None


def _boundary_km(classes, land, dy_km, dx_km):
    """Length of boundary between different land classes, in km."""
    dx = np.asarray(dx_km).reshape(-1, 1) if np.ndim(dx_km) else float(dx_km)
    east = (classes[:, 1:] != classes[:, :-1]) & land[:, 1:] & land[:, :-1]
    south = (classes[1:, :] != classes[:-1, :]) & land[1:, :] & land[:-1, :]
    # An east-west neighbour pair shares a north-south edge, and vice versa.
    return float(east.sum() * dy_km + (south * np.broadcast_to(dx, classes.shape)[1:, :]).sum())


def _coast_distance_km(result, coarse_land_all, window, fine, dy_km):
    """How far the refined coast lies from the parent's, in km."""
    try:
        import cv2
    except ImportError:  # pragma: no cover - cv2 ships with the app
        return None
    factor = result["factor"]
    parent_land = ds._expand(coarse_land_all, factor).astype(bool)
    land = result["land"]
    parent_coast = parent_land & ~_neighbourhood(parent_land, np.min) | (
        ~parent_land & _neighbourhood(parent_land, np.max))
    coast = land & ~_neighbourhood(land, np.min)
    coast = coast[fine]
    if not coast.any() or not parent_coast.any():
        return None
    # Distance in fine cells to the nearest cell on either side of the
    # parent's coastline, so a refined coast exactly on it reads zero.
    source = np.where(parent_coast, 0, 255).astype(np.uint8)
    distance = cv2.distanceTransform(source, cv2.DIST_L2, 5)[fine]
    values = distance[coast] * dy_km
    return {"mean_offset_km": _round(values.mean(), 2),
            "p95_offset_km": _round(np.percentile(values, 95), 2),
            "max_offset_km": _round(values.max(), 2),
            "parent_cell_km": _round(dy_km * factor, 2)}


def _edge_agreement(result, fields, window, receiver_global, coarse_rivers, coarse_drainage):
    """Where a parent river crosses the child map's edge, is a refined one?

    For every parent river link that crosses the edge of the measured area,
    the distance from the point where it crosses to the nearest refined
    channel carrying between half and twice its catchment. Distance to a
    channel rather than to a refined crossing, because a parent river that
    runs along the edge crosses it back and forth cell by cell, and its
    refined course crosses it somewhere else in the same stretch.
    """
    factor = result["factor"]
    width = fields["elevation"].shape[1]
    r0, r1, c0, c1 = window["inner"]
    dy_km = result["dy_km"]
    dx_km = result["dx_km"]
    cell_km = dy_km * factor

    def inside_inner(row, col):
        return r0 <= row < r1 and c0 <= col < c1

    fine_rivers = result["is_river"]
    rows, cols = np.nonzero(fine_rivers)
    fine_drainage = result["drainage_km2"][rows, cols]
    offsets = []
    for row, col in zip(*np.nonzero(coarse_rivers)):
        target = int(receiver_global[row, col])
        if target < 0:
            continue
        t_row, t_col, inside = _local(target, window, width)
        if not inside or inside_inner(row, col) == inside_inner(int(t_row), int(t_col)):
            continue
        at_row = ((row + 0.5) + (t_row + 0.5)) / 2 * factor
        at_col = ((col + 0.5) + (t_col + 0.5)) / 2 * factor
        parent_drainage = float(coarse_drainage[row, col])
        match = (fine_drainage >= 0.5 * parent_drainage) & (fine_drainage <= 2.0 * parent_drainage)
        if not match.any():
            offsets.append(None)
            continue
        step = float(dx_km[int(np.clip(at_row, 0, len(dx_km) - 1))])
        distance = np.hypot((rows[match] + 0.5 - at_row) * dy_km,
                            (cols[match] + 0.5 - at_col) * step)
        offsets.append(float(distance.min()))
    found = [value for value in offsets if value is not None]
    return {
        "edge_crossings": len(offsets),
        "edge_crossings_matched": sum(1 for value in found if value <= 2.0 * cell_km),
        "edge_offset_median_km": _round(np.median(found), 1) if found else None,
        "edge_within_one_parent_cell_share": _round(
            sum(1 for value in found if value <= cell_km) / len(offsets), 3) if offsets else None,
        "edge_offsets_km": [None if value is None else round(value, 1) for value in offsets[:60]],
    }


# ---------------------------------------------------------------------------
# Sheets
# ---------------------------------------------------------------------------

def _sample(result, bounds, width_px: int):
    """Fine-grid coordinates of every pixel of a sheet spanning `bounds`."""
    south, north, west, east = (float(value) for value in bounds)
    window = result["window"]
    factor = result["factor"]
    height_px = max(2, int(round(width_px * (north - south) / max(east - west, 1e-6))))
    lat = north - (np.arange(height_px) + 0.5) / height_px * (north - south)
    lon = west + (np.arange(width_px) + 0.5) / width_px * (east - west)
    fine_row = ((90.0 - lat) / window["dlat"] - window["row0"]) * factor - 0.5
    fine_col = ((lon + 180.0) / window["dlon"] - window["col0"]) * factor - 0.5
    return fine_row, fine_col


def _bilinear_at(field, rows, cols):
    height, width = field.shape
    y = np.clip(rows, 0, height - 1)
    x = np.clip(cols, 0, width - 1)
    y0 = np.floor(y).astype(int)
    x0 = np.floor(x).astype(int)
    y1 = np.minimum(y0 + 1, height - 1)
    x1 = np.minimum(x0 + 1, width - 1)
    fy = (y - y0)[:, None]
    fx = (x - x0)[None, :]
    if field.ndim == 3:
        fy = fy[..., None]
        fx = fx[..., None]
    top = field[y0][:, x0] * (1 - fx) + field[y0][:, x1] * fx
    bottom = field[y1][:, x0] * (1 - fx) + field[y1][:, x1] * fx
    return top * (1 - fy) + bottom * fy


def _nearest_at(field, rows, cols):
    height, width = field.shape
    y = np.clip(np.round(rows).astype(int), 0, height - 1)
    x = np.clip(np.round(cols).astype(int), 0, width - 1)
    return field[y][:, x]


def _hillshade(z, dy_km, dx_km):
    grad_y, grad_x = np.gradient(z)
    dzdx = grad_x / (np.asarray(dx_km)[:, None] * 1000.0) * 5.0
    dzdy = -grad_y / (dy_km * 1000.0) * 5.0
    slope = np.arctan(np.hypot(dzdx, dzdy))
    aspect = np.arctan2(dzdy, -dzdx)
    azimuth = np.deg2rad(360.0 - 315.0 + 90.0)
    altitude = np.deg2rad(42.0)
    return np.clip(np.sin(altitude) * np.cos(slope)
                   + np.cos(altitude) * np.sin(slope) * np.cos(azimuth - aspect), 0.0, 1.0)


def render_sheet(result: Mapping[str, Any], bounds, view: str,
                 width_px: int = SHEET_WIDTH) -> bytes:
    """A child-map sheet drawn from refined data, spanning exactly `bounds`."""
    import io

    from PIL import Image

    from .biomes import BIOME_COLORS
    from .render import LAND_RAMP, SEA_RAMP

    if view not in REFINED_VIEWS:
        raise ValueError(f"Refined sheets are {', '.join(REFINED_VIEWS)}")
    rows, cols = _sample(result, bounds, width_px)
    z = np.asarray(result["elevation"], dtype=float)
    shade = _bilinear_at(_hillshade(z, result["dy_km"], result["dx_km"]), rows, cols)
    elevation = _bilinear_at(z, rows, cols)
    sea_level = float(result.get("sea_level", 0.0))
    # Land is recomputed from the interpolated height, as the simulation
    # defines it, so the coast is drawn smooth rather than cell by cell.
    land = elevation > sea_level
    # The relief draws the lakes the parent's relief draws; the biomes all.
    lakes = result.get("lake_shown") if view == "relief" else result.get("lake")
    lake = land & (_bilinear_at(np.asarray(lakes if lakes is not None else np.zeros(z.shape),
                                           dtype=float), rows, cols) > 0.5)
    sea = np.array([28.0, 62.0, 104.0])
    if view == "relief":
        rgb = np.where(land[..., None], LAND_RAMP(np.maximum(elevation - sea_level, 0.0)),
                       SEA_RAMP(np.minimum(elevation - sea_level, 0.0)))
        rgb = rgb * np.where(land, 0.42 + 0.78 * shade, 0.80 + 0.30 * shade)[..., None]
    elif view == "biomes":
        classes = _nearest_at(np.asarray(result["biome_id"], dtype=np.int64), rows, cols)
        rgb = BIOME_COLORS[np.clip(classes, 0, len(BIOME_COLORS) - 1)].astype(float)
        rgb = rgb * np.where(land, 0.70 + 0.42 * shade, 0.92 + 0.12 * shade)[..., None]
    else:
        rain = result.get("precip_mm")
        field = (np.zeros(elevation.shape) if rain is None else
                 np.log1p(np.clip(_bilinear_at(np.asarray(rain, dtype=float), rows, cols), 0.0, None))
                 / math.log1p(3000.0))
        tint = ds._ramp(field, [(0.0, (206, 172, 108)), (0.45, (168, 194, 96)),
                                (0.7, (66, 152, 96)), (1.0, (30, 78, 160))])
        rgb = tint * (0.55 + 0.6 * shade)[..., None]
        rgb = np.where(land[..., None], rgb, sea * (0.75 + 0.45 * shade[..., None]))
    if view != "precipitation":
        rgb = np.where(lake[..., None], np.array([66.0, 118.0, 160.0])
                       * (0.82 + 0.25 * shade[..., None]), rgb)
    water = ~land | lake
    coast = ~water & (np.roll(water, 1, 0) | np.roll(water, -1, 0)
                      | np.roll(water, 1, 1) | np.roll(water, -1, 1))
    rgb = np.where(coast[..., None], rgb * 0.62, rgb)
    image = Image.fromarray(np.clip(rgb, 0, 255).astype(np.uint8), "RGB")
    if view in ("relief", "biomes"):
        drawn = result.get("river_drawn") if view == "relief" else None
        image = _draw_rivers(image, result, rows, cols,
                             result["is_river"] if drawn is None else drawn)
    output = io.BytesIO()
    # Not `optimize`: on a 1,800 px sheet it took two seconds a sheet, most
    # of an author's wait, to save about a tenth of the bytes.
    image.save(output, format="PNG", compress_level=6)
    return output.getvalue()


def _river_curves(result, rivers):
    """Each river cell's stretch of channel as a short smooth curve.

    A channel running cell to cell turns in 45 degree steps. Drawing each
    stretch from the midpoint of the link above it to the midpoint of the
    link below it, bent through the cell centre (a quadratic curve), cuts
    those corners the way Chaikin smoothing does without moving the river
    off its cells. A tributary runs on to the middle of the stretch it
    joins.
    """
    rivers = np.asarray(rivers, dtype=bool)
    receiver = np.asarray(result["receiver"])
    drainage = np.asarray(result["drainage_km2"], dtype=float)
    width = rivers.shape[1]
    # How big each stretch is: its catchment against the smallest one drawn,
    # on a log scale that reaches full width at a thousand times it.
    smallest = float(drainage[rivers].min()) if rivers.any() else 1.0
    size = np.clip(np.log10(np.maximum(drainage, smallest) / max(smallest, 1e-6)) / 3.0, 0.0, 1.0)
    cells = np.flatnonzero(rivers.ravel())
    targets = receiver.ravel()[cells]
    # The main stem into each cell: the upstream river with most catchment.
    main_upstream = {}
    for cell, target in sorted(zip(cells.tolist(), targets.tolist()),
                               key=lambda pair: drainage.ravel()[pair[0]]):
        if target >= 0:
            main_upstream[target] = cell

    def centre(index):
        row, col = divmod(int(index), width)
        return np.array([row + 0.5, col + 0.5])

    curves = []
    t = np.linspace(0.0, 1.0, 6)[:, None]
    for cell, target in zip(cells.tolist(), targets.tolist()):
        here = centre(cell)
        upstream = main_upstream.get(cell)
        start = (here + centre(upstream)) / 2 if upstream is not None else here
        end = (here + centre(target)) / 2 if target >= 0 else here
        points = (1 - t) ** 2 * start + 2 * (1 - t) * t * here + t ** 2 * end
        grade = float(size.ravel()[cell])
        curves.append((points, grade))
        if target >= 0 and main_upstream.get(target) != cell:
            # A tributary: on from its own end to the middle of the stretch
            # it joins.
            below = main_upstream.get(target)
            there = centre(target)
            joined_start = (there + centre(below)) / 2 if below is not None else there
            receiver_next = int(receiver.ravel()[target])
            joined_end = (there + centre(receiver_next)) / 2 if receiver_next >= 0 else there
            middle = 0.25 * joined_start + 0.5 * there + 0.25 * joined_end
            curves.append((np.stack([end, middle]), grade))
    return curves


def _draw_rivers(image, result, rows, cols, rivers):
    """Rivers as smooth lines along the refined channels, widening downstream."""
    from PIL import Image, ImageDraw

    supersample = 3
    width_px, height_px = image.size
    overlay = Image.new("L", (width_px * supersample, height_px * supersample), 0)
    draw = ImageDraw.Draw(overlay)
    # Pixel position of a fine-grid coordinate, from the sampling grids.
    row_scale = (len(rows) - 1) / max(rows[-1] - rows[0], 1e-9)
    col_scale = (len(cols) - 1) / max(cols[-1] - cols[0], 1e-9)
    per_cell = col_scale
    for points, grade in _river_curves(result, rivers):
        # Fine coordinates are cell-edge based; the sampling grid is centred.
        xs = ((points[:, 1] - 0.5 - cols[0]) * col_scale + 0.5) * supersample
        ys = ((points[:, 0] - 0.5 - rows[0]) * row_scale + 0.5) * supersample
        # Width in sheet pixels: a pixel for a headwater, three for a trunk
        # river, and wider still when a fine cell is drawn large.
        width = max(1, int(round(supersample * (1.0 + 2.2 * grade)
                                 * min(max(per_cell / 5.0, 0.8), 2.2))))
        draw.line(list(zip(xs.tolist(), ys.tolist())), fill=255, width=width, joint="curve")
    mask = overlay.resize((width_px, height_px), Image.LANCZOS)
    blue = Image.new("RGB", (width_px, height_px), (58, 112, 172))
    return Image.composite(blue, image, mask)


# ---------------------------------------------------------------------------
# A child map's refinement, saved and served
# ---------------------------------------------------------------------------

_SAFE = re.compile(r"[^A-Za-z0-9_.-]+")

#: Arrays kept for a refinement. Enough to draw every refined sheet and to
#: measure it again; the rest is simulated on request.
SAVED_ARRAYS = ("elevation", "land", "lake", "lake_shown", "receiver", "drainage_km2",
                "discharge_m3s", "is_river", "river_drawn", "temperature_c",
                "precip_mm", "biome_id", "dx_km")


def refinement_dir(world_dir: str, project_id: str) -> str:
    safe = _SAFE.sub("_", str(project_id))[:80] or "project"
    return os.path.join(world_dir, CACHE_DIR, safe)


def parent_stamp(world_dir: str) -> list:
    from .manifest import saved_world_stamp

    return [list(row) for row in saved_world_stamp(world_dir)]


def _parent_fields(world_dir: str):
    from .config import load_saved_config
    from .manifest import read_json

    data_path = os.path.join(world_dir, "world_data.npz")
    if not os.path.isfile(data_path):
        raise FileNotFoundError("This world has no saved data grid")
    saved = read_json(os.path.join(world_dir, "world_config.json"), {}) or {}
    cfg, _report = load_saved_config(saved)
    with np.load(data_path, allow_pickle=False) as archive:
        fields = {name: np.asarray(archive[name]) for name in PARENT_FIELDS
                  if name in archive.files}
        if "lake" in fields and fields["lake"].any():
            fields["lake_displayed"] = _displayed_lakes(world_dir, archive, cfg)
    if "elevation" not in fields:
        raise ValueError("This world's data grid has no elevation")
    return fields, cfg


def _displayed_lakes(world_dir: str, archive, cfg) -> np.ndarray:
    """The parent's lakes its relief sheets draw (world/lake_display.py).

    A general map leaves out small unnamed lakes; the refined relief draws
    the same ones the parent's relief does, so a child map does not show
    lakes its world does not. The refined biomes keep every lake, as the
    parent's biome map does.
    """
    from types import SimpleNamespace

    from .lake_display import select_lakes_for_display
    from .manifest import read_json
    from .sphere import Grid

    summary = read_json(os.path.join(world_dir, "world_summary.json"), {}) or {}

    def optional(name, dtype):
        return np.asarray(archive[name], dtype=dtype) if name in archive.files else None

    lake = np.asarray(archive["lake"], dtype=bool)
    hydro = SimpleNamespace(
        lake=lake,
        salt_pan=optional("salt_pan", bool) if "salt_pan" in archive.files else np.zeros_like(lake),
        lake_id=optional("lake_id", np.int32), lake_regime_id=optional("lake_regime_id", np.int8),
        lake_depth_m=optional("lake_depth_m", float), lake_outlet=optional("lake_outlet", bool),
        lake_nodes=list((summary.get("standing_water") or {}).get("nodes") or []),
        names=summary.get("names") or {})
    grid = Grid(lake.shape[1], lake.shape[0], float(getattr(cfg, "radius_km", 6100.0)))
    return np.asarray(select_lakes_for_display(
        grid, hydro, names=hydro.names,
        profile=getattr(cfg, "lake_display_profile", "balanced")).lake, dtype=bool)


def _settlements_in(world_dir: str, bounds):
    from .lore_map import build_lore_overlay

    try:
        overlay = build_lore_overlay(world_dir)
    except (OSError, ValueError, FileNotFoundError):
        return []
    south, north, west, east = bounds
    rows = []
    for feature in overlay.get("features") or []:
        if feature.get("category") not in ("capitals", "settlements", "ports"):
            continue
        lat = float(feature.get("lat", 0.0))
        lon = float(feature.get("lon", 0.0))
        middle = (west + east) / 2.0
        while lon < middle - 180.0:
            lon += 360.0
        while lon > middle + 180.0:
            lon -= 360.0
        if south <= lat <= north and west <= lon <= east:
            rows.append({"id": feature["id"], "lat": lat, "lon": lon,
                         "port": feature.get("category") == "ports"})
    return rows


def run(world_dir: str, bounds, factor: int = DEFAULT_FACTOR) -> Dict[str, Any]:
    """Simulate a refinement of a saved world (reads only) and measure it."""
    timings: Dict[str, float] = {}
    started = time.perf_counter()
    fields, cfg = _parent_fields(world_dir)
    settlements = _settlements_in(world_dir, bounds)
    timings["read"] = round(time.perf_counter() - started, 3)
    seed = int(getattr(cfg, "seed", 0))
    result = simulate(fields, cfg, bounds, factor, seed,
                      settlements=settlements, timings=timings)
    measure_start = time.perf_counter()
    result["measurements"] = measure(result, fields)
    timings["measure"] = round(time.perf_counter() - measure_start, 3)
    timings["total"] = round(time.perf_counter() - started, 3)
    result["timings"] = timings
    result["seed"] = seed
    return result


def _save_arrays(folder: str, result: Mapping[str, Any]) -> None:
    os.makedirs(folder, exist_ok=True)
    arrays = {}
    for name in SAVED_ARRAYS:
        value = result.get(name)
        if value is None:
            continue
        value = np.asarray(value)
        if value.dtype == np.float64:
            value = value.astype(np.float32)
        arrays[name] = value
    window = result["window"]
    arrays["window"] = np.array([window["row0"], window["row1"], window["col0"],
                                 window["col1"], window["factor"]], dtype=np.int64)
    arrays["geometry"] = np.array([window["dlat"], window["dlon"], result["dy_km"],
                                   result["sea_level"]], dtype=np.float64)
    temporary = os.path.join(folder, ".refinement.tmp.npz")
    np.savez_compressed(temporary, **arrays)
    os.replace(temporary, os.path.join(folder, "refinement.npz"))


def _load_arrays(folder: str) -> Optional[Dict[str, Any]]:
    path = os.path.join(folder, "refinement.npz")
    if not os.path.isfile(path):
        return None
    with np.load(path, allow_pickle=False) as archive:
        data = {name: np.asarray(archive[name]) for name in archive.files}
    row0, row1, col0, col1, factor = (int(value) for value in data.pop("window"))
    dlat, dlon, dy_km, sea_level = (float(value) for value in data.pop("geometry"))
    data["window"] = {"row0": row0, "row1": row1, "col0": col0, "col1": col1,
                      "factor": factor, "dlat": dlat, "dlon": dlon}
    data["factor"] = factor
    data["dy_km"] = dy_km
    data["sea_level"] = sea_level
    for name in ("elevation", "drainage_km2", "temperature_c", "precip_mm", "dx_km"):
        if name in data:
            data[name] = data[name].astype(np.float64)
    return data


def refine_project(world_dir: str, project: Mapping[str, Any],
                   factor: int = DEFAULT_FACTOR) -> Dict[str, Any]:
    """Refine a child map, keep its arrays, and return its record."""
    bounds = [float(value) for value in project["bounds"]]
    stamp = parent_stamp(world_dir)
    result = run(world_dir, bounds, factor)
    folder = refinement_dir(world_dir, project["id"])
    if os.path.isdir(folder):
        shutil.rmtree(folder, ignore_errors=True)
    # Sheets are drawn the first time each is asked for (refined_sheet):
    # most child maps are only ever looked at in one or two views.
    _save_arrays(folder, result)
    return {
        "schema_version": SCHEMA_VERSION,
        "algorithm": ALGORITHM,
        "factor": int(result["factor"]),
        "requested_factor": int(factor),
        "seed": int(result["seed"]),
        "bounds": [round(value, 6) for value in bounds],
        "fine_cell_km": round(float(result["dy_km"]), 3),
        "shape": [int(value) for value in result["elevation"].shape],
        "parent_stamp": stamp,
        "created_at": int(time.time()),
        "seconds": result["timings"].get("total"),
        "measurements": result["measurements"],
        "settlements": result["settlements"],
        "thresholds": {key: round(float(value), 3) for key, value in result["thresholds"].items()},
    }


def normalise_record(value: Any) -> Optional[Dict[str, Any]]:
    """A saved refinement record, JSON-clean and bounded, or None."""
    if not isinstance(value, Mapping):
        return None
    try:
        factor = int(value.get("factor"))
        bounds = [float(number) for number in value.get("bounds") or []]
    except (TypeError, ValueError):
        return None
    if factor not in FACTORS or len(bounds) != 4 or not all(map(math.isfinite, bounds)):
        return None
    try:
        record = json.loads(json.dumps(dict(value), allow_nan=False, default=str))
    except (TypeError, ValueError):
        return None
    if len(json.dumps(record)) > 400_000:
        record["settlements"] = {}
    record.pop("stale", None)
    return record


def is_fresh(world_dir: str, project: Mapping[str, Any]) -> bool:
    """Whether a child map's refinement still describes its parent and bounds."""
    record = project.get("refinement")
    if not isinstance(record, Mapping):
        return False
    if record.get("algorithm") != ALGORITHM:
        return False
    try:
        same_bounds = np.allclose([float(v) for v in record.get("bounds") or []],
                                  [float(v) for v in project.get("bounds") or []], atol=1e-5)
    except (TypeError, ValueError):
        return False
    return bool(same_bounds) and record.get("parent_stamp") == parent_stamp(world_dir)


def refined_sheet(world_dir: str, project: Mapping[str, Any], view: str) -> Optional[bytes]:
    """The refined sheet of a child map, or None when it has no fresh one.

    The arrays are a cache of a seeded simulation: when they are missing
    (cleared to save space) the refinement is simulated again, identically.
    """
    if view not in REFINED_VIEWS or not is_fresh(world_dir, project):
        return None
    folder = refinement_dir(world_dir, project["id"])
    path = os.path.join(folder, f"{view}.png")
    if not os.path.isfile(path):
        record = project["refinement"]
        data = _load_arrays(folder)
        if data is None:
            result = run(world_dir, record["bounds"], int(record.get("requested_factor")
                                                           or record["factor"]))
            _save_arrays(folder, result)
            # Drawn from the archive, never from the run in memory, so a
            # sheet is the same bytes however its arrays came to be there.
            data = _load_arrays(folder)
        with open(path, "wb") as handle:
            handle.write(render_sheet(data, record["bounds"], view))
    with open(path, "rb") as handle:
        return handle.read()


def discard(world_dir: str, project_id: str) -> None:
    """Remove a child map's refinement cache."""
    shutil.rmtree(refinement_dir(world_dir, project_id), ignore_errors=True)
