"""A flat world's rivers and lakes (docs/design/flat-worlds.md, P4).

P1-P3 filled every hollow of the plates' relief from the sea inward and
called each filled hollow 3 m deep or deeper a lake when what flowed through
it outweighed what its surface lost to the air. The relief of a flat world
(world/flat_tectonics.py) is plates and noise with no rivers' work in it, so
it is full of closed hollows; under P3's wetter climate almost every one
overflowed, and lakes took 10 % of the land of the default sheet (Earth's
lakes cover about 2 % of its land, Messager et al. 2016). This module is the
flat world's water, in three steps.

1. **Which hollows survive the rivers** (:func:`settle_hollows`, before the
   climate). A closed hollow is a sedimentary basin: the ground's sinking
   makes room in it and the rivers draining into it bring sediment to fill
   it (Carroll and Bohacs 1999: a lake basin is *underfilled* when room is
   made faster than sediment and water arrive, *overfilled* when not). The
   room a hollow gains is its floor's sinking, :data:`SUBSIDENCE_MM_YR`,
   over its area, times its shape (mean over greatest depth, the share of
   the sinking that makes volume); the sediment is its catchment's
   denudation, :data:`DENUDATION_MM_YR` (about the world's mean, Milliman
   and Syvitski 1992). Equivalently: a hollow keeps its lake when the
   rivers would take longer to fill it than the ground took to sink it. An
   overfilled hollow is filled to its brim: an alluvial plain the river
   runs across, and the saved ground stands at its filled level.
2. **The months' water** (:func:`water`, after the climate). Snow falls
   below 2 °C and melts by degree-days (``snowmelt_factor_mm_c_day`` above
   ``snowmelt_base_temperature_c``, the globe's settings) through the
   globe's periodic snow cycle (world/snow_cycle.py); what the warmth does
   not take back runs off, :data:`BASEFLOW_SHARE` of it through the ground
   (a linear store emptying over :data:`BASEFLOW_MONTHS`), the rest at once.
   Each month is gathered down the drainage tree.
3. **Lakes and rivers.** A surviving hollow fills from its lowest ground up
   until its surface loses to the air what flows into it: brim-full and
   open (spilling on downstream) where the inflow outweighs the whole
   hollow's loss, closed and saline where it does not, none where the
   balance is under half a cell. Lake surfaces lose their evaporation to the
   months' flow, so a closed lake's river ends in it. A river is a channel
   of at least the globe's ``river_threshold_km2`` of catchment (and five
   cells) where the flow has converged (the globe's
   ``river_convergence_min``); its regime is the globe's (world/hydrology.py): perennial when
   its driest month still carries ``river_perennial_min_discharge_m3s`` and
   that share of its mean, seasonal when its mean reaches
   ``river_min_mean_discharge_m3s``, ephemeral when only its wettest month
   reaches ``river_min_peak_discharge_m3s``. The fields are saved under the
   globe archive's names (``discharge_min_m3s``, ``discharge_peak_m3s``,
   ``discharge_<season>_m3s``, ``permanence_index``, ``channel_regime_id``,
   ``snowmelt_fraction``, ``lake_regime_id`` ...), so the river readers
   read a flat world as they read a globe.

Nothing here reads a latitude, and nothing here is read by a globe or a disc.
"""

from __future__ import annotations

import heapq
from dataclasses import dataclass, field
from typing import Any, Dict, Optional

import numpy as np

#: How fast a closed hollow's floor sinks, mm a year: a slowly subsiding
#: basin (0.1-1 mm a year in rifts and forelands).
SUBSIDENCE_MM_YR = 0.5
#: How fast a catchment wears down and sends its sediment on, mm a year:
#: about the world's mean (20 Gt a year off 100 million km2, Milliman and
#: Syvitski 1992).
DENUDATION_MM_YR = 0.1
#: A filled hollow this deep or deeper may hold a lake, m.
LAKE_DEPTH_M = 3.0
#: :func:`flood` lifts level ground a millimetre a cell so that it drains. A
#: hollow no deeper than this is such a plain (the equal greys of a
#: heightmap make many), never a lake, whoever shaped the ground.
LEVEL_GROUND_M = 0.1
#: The share of the runoff that goes through the ground and returns as
#: baseflow, and how long the ground holds it, months.
BASEFLOW_SHARE = 0.4
BASEFLOW_MONTHS = 2.5
#: A channel gathers at least this many cells (the globe's CHANNEL_MIN_CELLS).
CHANNEL_MIN_CELLS = 5
#: Snow: all of it below the first, none above the second, °C.
SNOW_C = (-2.0, 2.0)
#: The least of a cell a closed lake covers before it is drawn.
LAKE_MIN_CELLS = 0.5
#: The globe's channel and lake classes (world/hydrology.py).
PERENNIAL, SEASONAL, EPHEMERAL = 1, 2, 3
OPEN_LAKE, CLOSED_FRESH, CLOSED_SALINE = 1, 2, 3
#: The globe archive's four seasons and the months each is the mean of
#: (world/flat_world.py SEASON_MONTHS).
SEASON_MONTHS = {"midwinter": (11, 0), "spring": (2, 3), "midsummer": (5, 6),
                 "autumn": (8, 9)}
MONTHS = 12


@dataclass
class Hollows:
    """The closed hollows of the ground and which of them survive."""

    filled_ground: np.ndarray       # the ground with the overfilled hollows filled, m
    kept: np.ndarray                # cells of the hollows that survive (underfilled)
    measures: Dict[str, Any] = field(default_factory=dict)
    fill_depth: Optional[np.ndarray] = None  # depth of alluvial fill on filled hollows, m


@dataclass
class FlatWater:
    downstream: np.ndarray          # flat index each cell drains to, -1 at an outlet
    drainage_km2: np.ndarray        # catchment, km2
    discharge_monthly_m3s: np.ndarray   # (12, h, w)
    discharge_mean_m3s: np.ndarray
    discharge_min_m3s: np.ndarray
    discharge_peak_m3s: np.ndarray
    permanence_index: np.ndarray    # driest month over the mean
    channel_regime_id: np.ndarray   # 0 none, 1 perennial, 2 seasonal, 3 ephemeral
    river: np.ndarray
    lake: np.ndarray
    lake_regime_id: np.ndarray      # 0 none, 1 open, 2 closed (fresh), 3 closed (saline)
    lake_depth_m: np.ndarray
    runoff_annual_mm: np.ndarray
    runoff_monthly_mm: np.ndarray   # (12, h, w)
    snowmelt_fraction: np.ndarray   # of the year's runoff
    snowpack_mm: np.ndarray         # the year's deepest snow, water equivalent
    measures: Dict[str, Any] = field(default_factory=dict)
    channel_morphology_id: Optional[np.ndarray] = None  # 1 confined..5 anastomosing
    channel_width_m: Optional[np.ndarray] = None
    floodplain_width_km: Optional[np.ndarray] = None
    valley_width_km: Optional[np.ndarray] = None

    def seasonal(self) -> Dict[str, np.ndarray]:
        """``discharge_<season>_m3s`` and ``runoff_<season>_mm`` under the
        globe archive's names."""
        out = {}
        for season, months in SEASON_MONTHS.items():
            out[f"discharge_{season}_m3s"] = self.discharge_monthly_m3s[list(months)].mean(axis=0)
            out[f"runoff_{season}_mm"] = self.runoff_monthly_mm[list(months)].sum(axis=0)
        return out


# ---------------------------------------------------------------------------
# The drainage tree
# ---------------------------------------------------------------------------

def neighbour_table(grid):
    """Each cell's eight neighbours' flat indices, -1 off a sheet that does
    not wrap."""
    h, w = grid.h, grid.w
    n = h * w
    rows, cols = np.divmod(np.arange(n), w)
    table = []
    for dr, dc in ((-1, 0), (1, 0), (0, -1), (0, 1), (-1, -1), (-1, 1), (1, -1), (1, 1)):
        r, c = rows + dr, cols + dc
        if grid.wraps:
            c %= w
        if grid.wraps_y:
            r %= h
        ok = (r >= 0) & (r < h) & (c >= 0) & (c < w)
        table.append(np.where(ok, r * w + c, -1))
    return np.stack(table, axis=1)


def compass_neighbours(grid):
    """(8, h*w) compass neighbour indices (clockwise from north, self where off
    sheet) and step lengths in metres for ``channel_wander`` routines."""
    import math
    h, w = int(grid.h), int(grid.w)
    rows, cols = np.indices((h, w))
    index = (rows * w + cols).astype(np.int64)
    cell_m = max(float(grid.cell_km) * 1000.0, 1.0)
    compass = ((-1, 0), (-1, 1), (0, 1), (1, 1), (1, 0), (1, -1), (0, -1), (-1, -1))
    adjacent = np.empty((8, h * w), dtype=np.int64)
    distance = np.empty((8, h * w), dtype=float)
    for k, (dr, dc) in enumerate(compass):
        r, c = rows + dr, cols + dc
        if getattr(grid, "wraps", False):
            c = c % w
        if getattr(grid, "wraps_y", False):
            r = r % h
        ok = (r >= 0) & (r < h) & (c >= 0) & (c < w)
        adjacent[k] = np.where(ok, r * w + c, index).ravel()
        distance[k] = math.hypot(dr, dc) * cell_m
    return adjacent, distance


def flood(grid, elevation, land):
    """Priority-flood from the sea inward: each land cell drains to the cell
    it was reached from. Returns the downstream index (flat, -1 at an
    outlet) and the filled surface (m), each ``(h, w)``."""
    h, w = grid.h, grid.w
    table = neighbour_table(grid)
    land_flat = np.asarray(land, dtype=bool).reshape(-1)
    z = np.asarray(elevation, dtype=float).reshape(-1)
    filled = z.copy()
    downstream = np.full(h * w, -1, dtype=np.int64)
    # Every land cell beside open water starts the flood, draining into it.
    water = np.append(~land_flat, False)          # index -1 reads as no water
    beside = water[table]
    starts = np.flatnonzero(land_flat & beside.any(axis=1))
    first_water = table[starts, np.argmax(beside[starts], axis=1)]
    heap = [(float(z[c]), int(c), int(o)) for c, o in zip(starts, first_water)]
    heapq.heapify(heap)
    neighbours = table.tolist()
    heights = z.tolist()
    seen = (~land_flat).tolist()

    def run(heap):
        while heap:
            level, cell, came_from = heapq.heappop(heap)
            if seen[cell]:
                continue
            seen[cell] = True
            filled[cell] = level
            downstream[cell] = came_from
            for other in neighbours[cell]:
                if other >= 0 and not seen[other]:
                    lift = heights[other] if heights[other] > level else level + 1e-3
                    heapq.heappush(heap, (lift, other, cell))

    run(heap)
    # Land a wall shuts off from the sea drains to its own lowest cell.
    stranded = np.flatnonzero(land_flat & ~np.asarray(seen))
    for cell in stranded[np.argsort(z[stranded])].tolist():
        if not seen[cell]:
            run([(heights[cell], cell, -1)])
    # Water receives nothing: a cell draining into the sea ends there.
    downstream = np.where(land_flat, downstream, -1)
    downstream = np.where((downstream >= 0) & land_flat[np.maximum(downstream, 0)], downstream, -1)
    return downstream.reshape(h, w), filled.reshape(h, w)


def levels(downstream):
    """Each cell's steps to its outlet, by pointer jumping (Wyllie 1979):
    each round a cell adds its pointer's count and points twice as far."""
    down = np.asarray(downstream, dtype=np.int64).reshape(-1)
    ahead = np.where(down >= 0, down, np.arange(down.size))
    steps = (down >= 0).astype(np.int64)
    while True:
        further = ahead[ahead]
        if np.array_equal(further, ahead):
            return steps
        steps = steps + steps[ahead]
        ahead = further


def accumulate(downstream, local, clip=None):
    """What flows through each cell: its own ``local`` and everything
    upstream, for a batch ``local`` of shape ``(k, n)`` (or ``(n,)``).
    Where ``clip`` is set a cell passes on no less than nothing (a lake
    whose surface loses more than flows in sends nothing down)."""
    down = np.asarray(downstream, dtype=np.int64).reshape(-1)
    values = np.asarray(local, dtype=float)
    single = values.ndim == 1
    flow = np.array(values.reshape(1, -1) if single else values.reshape(values.shape[0], -1)).T
    flow = np.ascontiguousarray(flow)              # (n, k)
    clip = None if clip is None else np.asarray(clip, dtype=bool).reshape(-1)
    depth = levels(down)
    order = np.argsort(-depth, kind="stable")
    bounds = np.flatnonzero(np.diff(depth[order])) + 1
    for cells in np.split(order, bounds):
        targets = down[cells]
        if clip is not None:
            held = cells[clip[cells]]
            flow[held] = np.maximum(flow[held], 0.0)
        moving = targets >= 0
        if moving.any():
            np.add.at(flow, targets[moving], flow[cells[moving]])
    out = flow.T
    return out[0] if single else out


def longest_path(downstream):
    """The cells along each cell's longest upstream path, itself included."""
    down = np.asarray(downstream, dtype=np.int64).reshape(-1)
    path = np.ones(down.size, dtype=np.int64)
    depth = levels(down)
    order = np.argsort(-depth, kind="stable")
    bounds = np.flatnonzero(np.diff(depth[order])) + 1
    for cells in np.split(order, bounds):
        targets = down[cells]
        moving = targets >= 0
        if moving.any():
            np.maximum.at(path, targets[moving], path[cells[moving]] + 1)
    return path


# ---------------------------------------------------------------------------
# Which hollows survive
# ---------------------------------------------------------------------------

def hollow_parts(grid, mask):
    """The eight-connected parts of ``mask`` as lists of flat indices."""
    table = neighbour_table(grid).tolist()
    flat = np.asarray(mask, dtype=bool).reshape(-1)
    seen = np.zeros(flat.size, dtype=bool)
    parts = []
    for start in np.flatnonzero(flat).tolist():
        if seen[start]:
            continue
        seen[start] = True
        cells, todo = [start], [start]
        while todo:
            here = todo.pop()
            for other in table[here]:
                if other >= 0 and flat[other] and not seen[other]:
                    seen[other] = True
                    cells.append(other)
                    todo.append(other)
        parts.append(np.asarray(cells, dtype=np.int64))
    return parts


def area_weight(grid):
    """Each cell's area over a chart cell's, flattened (world/planar_grid.py
    ``TorusGrid``), or None on a sheet of equal cells: water gathered down
    the drainage tree is a volume, so a doughnut's wider outer cells give
    more of it."""
    if getattr(grid, "torus", None) is None:
        return None
    return (np.asarray(grid.cell_area_km2, dtype=float) / grid.cell_km ** 2).reshape(-1)


def settle_hollows(grid, elevation, land, *, preserve_ground=False, held=None) -> Hollows:
    """Fill the overfilled hollows to their brims and keep the underfilled
    ones, which may hold lakes (step 1 of the module's docstring).
    Sculpted ground has already settled. Route water through its new
    hollows without burying the edit under a second round of sediment.
    ``held`` are the levels of lakes the imported map carries
    (world/held_lakes.py): a hollow with one of them stays a hollow."""
    land = np.asarray(land, dtype=bool)
    z = np.asarray(elevation, dtype=float)
    downstream, filled = flood(grid, z, land)
    depth = np.where(land, filled - z, 0.0)
    cell_km2 = grid.cell_km ** 2
    weight = area_weight(grid)
    gathered = land.reshape(-1).astype(float) * cell_km2
    if weight is not None:
        gathered = gathered * weight
    catchment = accumulate(downstream, gathered).reshape(z.shape)
    ground = z.copy().reshape(-1)
    kept = np.zeros(z.size, dtype=bool)
    flat_depth = depth.reshape(-1)
    flat_filled = filled.reshape(-1)
    flat_catchment = catchment.reshape(-1)
    hollow_cells = filled_cells = 0
    kept_count = filled_count = 0
    shallowest = 1e-6
    wet = (np.zeros(z.shape, dtype=bool) if held is None
           else np.isfinite(held) & land & (depth > 1e-6))
    flat_wet = wet.reshape(-1)
    if preserve_ground:
        shallowest = LEVEL_GROUND_M
        level = (flat_depth > 1e-6) & (flat_depth <= LEVEL_GROUND_M) & ~flat_wet
        ground[level] = flat_filled[level]
    for cells in hollow_parts(grid, (depth > shallowest) | wet):
        deepest = float(flat_depth[cells].max())
        hollow_cells += cells.size
        shape = float(flat_depth[cells].mean()) / max(deepest, 1e-9)
        count = cells.size if weight is None else float(weight[cells].sum())
        room = SUBSIDENCE_MM_YR * count * cell_km2 * shape
        sediment = DENUDATION_MM_YR * float(flat_catchment[cells].max())
        if (preserve_ground or flat_wet[cells].any()
                or (deepest >= LAKE_DEPTH_M and room > sediment)):
            kept[cells] = True
            kept_count += 1
        else:
            ground[cells] = flat_filled[cells]
            filled_cells += cells.size
            filled_count += 1
    count = max(int(land.sum()), 1)
    filled_ground = ground.reshape(z.shape)
    kept_2d = kept.reshape(z.shape)
    fill_depth = np.where(land & ~kept_2d, np.maximum(filled_ground - z, 0.0), 0.0).astype(np.float32)
    return Hollows(
        filled_ground=filled_ground, kept=kept_2d,
        measures={"hollow_share": round(hollow_cells / count, 4),
                  "filled_share": round(filled_cells / count, 4),
                  "kept_share": round(float(kept.sum()) / count, 4),
                  "hollows_kept": kept_count, "hollows_filled": filled_count},
        fill_depth=fill_depth)


# ---------------------------------------------------------------------------
# The months' water
# ---------------------------------------------------------------------------

def _snow(cfg, monthly_c, rain_mm, month_days):
    """Each month's snowfall and melt (mm) through the periodic snow cycle,
    and the year's deepest snow."""
    from .snow_cycle import minimum_snow_cycle
    cold, warm = SNOW_C
    snowy = np.clip((warm - monthly_c) / (warm - cold), 0.0, 1.0)
    snowfall = np.maximum(rain_mm, 0.0) * snowy
    factor = float(getattr(cfg, "snowmelt_factor_mm_c_day", 3.2))
    base = float(getattr(cfg, "snowmelt_base_temperature_c", -0.5))
    capacity = np.maximum(monthly_c - base, 0.0) * factor * month_days
    cycle = minimum_snow_cycle(snowfall, capacity)
    melt = np.asarray(cycle.melt_mm, dtype=float)
    store = np.array(cycle.initial_storage_mm, dtype=float)
    deepest = store.copy()
    for month in range(monthly_c.shape[0]):
        store = store + snowfall[month] - melt[month]
        deepest = np.maximum(deepest, store)
    return snowfall, melt, deepest


def _baseflow(recharge):
    """A linear store's periodic outflow (mm a month) for each month's
    recharge: it empties ``1 - exp(-1 / BASEFLOW_MONTHS)`` of itself a
    month, and over the year returns all it took in."""
    keep = float(np.exp(-1.0 / BASEFLOW_MONTHS))
    months = recharge.shape[0]
    store = recharge.mean(axis=0) * BASEFLOW_MONTHS
    out = np.zeros_like(recharge)
    # Three years bring the store to its repeating year (keep^12 < 1 %).
    for _year in range(3):
        for month in range(months):
            store = store + recharge[month]
            out[month] = (1.0 - keep) * store
            store = store - out[month]
    return out


#: A held lake's level may lie this far under its cell's ground and still wet
#: it: a shallow lake's own cell, rounded by the heightmap's grey steps.
HELD_LEVEL_M = 1.0


def _lakes(grid, kept, ground, brim, inflow_m3s, loss_m3s, held=None, fresh=None):
    """Lakes in the surviving hollows: brim-full and open where the inflow
    outweighs the whole hollow's loss to the air, else filled from the lowest
    ground up until the loss balances the inflow (closed); none under half a
    cell. A hollow with lakes the imported map carries (``held``, their
    levels) holds those, as wide as they were drawn, whatever this world's
    sky would leave of them, and those that were ``fresh`` there stay so. Returns the lake, its class and its depth."""
    shape = ground.shape
    z = ground.reshape(-1)
    inflow = inflow_m3s.reshape(-1)
    loss = loss_m3s.reshape(-1)
    lake = np.zeros(z.size, dtype=bool)
    regime = np.zeros(z.size, dtype=np.int8)
    depth = np.zeros(z.size, dtype=np.float32)
    brim = brim.reshape(-1)
    open_count = closed_count = held_count = 0
    levels = None if held is None else np.asarray(held, dtype=float).reshape(-1)
    for cells in hollow_parts(grid, kept):
        cells = cells[(brim[cells] - z[cells]) > 1e-6]
        if not cells.size:
            continue
        gathered = float(inflow[cells].max())
        losing = loss[cells]
        if gathered >= float(losing.sum()):
            lake[cells] = True
            regime[cells] = OPEN_LAKE
            depth[cells] = brim[cells] - z[cells]
            open_count += 1
            continue
        if levels is not None:
            # NaN, no lake, is above nothing; ground raised over the level is dry.
            known = cells[levels[cells] > z[cells] - HELD_LEVEL_M]
            if known.size:
                lake[known] = True
                regime[known] = (CLOSED_FRESH if fresh is not None
                                 and np.asarray(fresh, dtype=bool).reshape(-1)[known].mean() >= 0.5
                                 else CLOSED_SALINE)
                depth[known] = np.maximum(np.minimum(levels[known], brim[known]) - z[known], 0.0)
                held_count += 1
                closed_count += 1
                continue
        order = cells[np.argsort(z[cells], kind="stable")]
        spent = np.cumsum(loss[order])
        covered = int(np.searchsorted(spent, gathered, side="right"))
        if not covered:
            if gathered < LAKE_MIN_CELLS * float(loss[order[0]]):
                continue
            covered = 1
        held = order[:covered]
        level = float(z[held].max())
        lake[held] = True
        regime[held] = CLOSED_SALINE
        depth[held] = np.maximum(level - z[held], 0.0)
        closed_count += 1
    return (lake.reshape(shape), regime.reshape(shape), depth.reshape(shape),
            {"open": open_count, "closed": closed_count,
             **({"held": held_count} if levels is not None else {})})


def water(grid, cfg, ground, land, kept, monthly_c, rain_monthly_mm, pet_monthly_mm,
          month_seconds, *, fill_depth=None, held=None, fresh=None) -> FlatWater:
    """The flat world's rivers and lakes from its months (steps 2 and 3).
    ``held``: the levels of lakes the imported map carries, and ``fresh``
    the cells of those that were fresh there."""
    from .channel_wander import swing_channels_planar, valley_width_field, wander_flats
    from .hydrology import CHANNEL_MORPHOLOGY_IDS
    from .river_course import classify_reach_morphology

    land = np.asarray(land, dtype=bool)
    shape = land.shape
    months = monthly_c.shape[0]
    month_days = month_seconds / 86400.0
    rain = np.where(land[None], np.maximum(rain_monthly_mm, 0.0), 0.0)
    snowfall, melt, deepest = _snow(cfg, monthly_c, rain, month_days)
    liquid = rain - snowfall + melt
    runoff = np.maximum(liquid - pet_monthly_mm, 0.05 * liquid)
    runoff = np.where(land[None], runoff, 0.0)
    recharge = BASEFLOW_SHARE * runoff
    runoff = runoff - recharge + _baseflow(recharge)
    downstream, brim = flood(grid, ground, land)
    # Priority-flood crosses flat valley floors and filled hollows in fixed
    # compass order, producing ruled parallel lines. Route flat ground and
    # gentle unconfined plains so channels wander naturally while keeping steep
    # slopes, narrow gorges and kept lake hollows untouched.
    seed = int(getattr(cfg, "seed", 0))
    ground_f = np.asarray(ground, dtype=float)
    z_flat = ground_f.reshape(-1)
    land_flat = land.reshape(-1)
    kept_flat = np.asarray(kept, dtype=bool).reshape(-1)
    down_flat = downstream.reshape(-1).astype(np.int64, copy=True)
    adjacent, distance = compass_neighbours(grid)
    valley_w = valley_width_field(
        ground_f, land, float(grid.cell_km),
        wraps_x=bool(getattr(grid, "wraps", False)),
        wraps_y=bool(getattr(grid, "wraps_y", False)),
    )
    valid = land_flat & (down_flat >= 0)
    # Exclude kept lake hollows so lake catchments and water balance stay exact.
    # flood() lifts flat cells by +1e-3 m per step, so <= 2e-3 m catches both
    # exact flats and priority-flood flat plains.
    level_step = valid & ~kept_flat & (z_flat[np.maximum(down_flat, 0)] >= z_flat - 2e-3)
    filled_mask = (np.asarray(fill_depth, dtype=float).reshape(-1) > 1e-6
                   if fill_depth is not None else np.zeros(z_flat.size, dtype=bool))
    flat_mask = valid & ~kept_flat & (level_step | filled_mask)
    if flat_mask.any():
        down_flat = wander_flats(
            grid, ground_f, land, adjacent, distance, seed, down_flat, flat_mask,
            depth=fill_depth, waters=np.where(~land_flat, 0, -1),
            fixed=kept_flat, valley_width=valley_w,
        )
    down_flat = swing_channels_planar(
        grid, ground_f, land, adjacent, seed, down_flat,
        fixed=kept_flat | flat_mask, valley_width=valley_w,
    )
    downstream = down_flat.reshape(shape)
    cell_m2 = grid.cell_km ** 2 * 1.0e6
    to_m3s = cell_m2 / 1000.0 / month_seconds
    # Each kept hollow's lake: what flows in over a year against what its
    # surface loses, mm a year as m3/s.
    weight = area_weight(grid)

    def volume(values):
        # Depths as volumes in chart cells: a doughnut's cells differ.
        return values if weight is None else values * weight.reshape(values.shape[-1:])

    gross = accumulate(downstream, volume(runoff.reshape(months, -1))).reshape((months,) + shape)
    inflow = gross.mean(axis=0) * to_m3s
    open_loss = np.maximum(pet_monthly_mm - rain_monthly_mm, 0.0).mean(axis=0) * to_m3s
    if weight is not None:
        open_loss = open_loss * weight.reshape(shape)
    lake, lake_regime, lake_depth, lake_counts = _lakes(
        grid, np.asarray(kept, dtype=bool) & land, ground, brim, inflow, open_loss,
        held=held, fresh=fresh)
    # A lake's surface takes the rain on it and loses its evaporation: the
    # months' flow, with what a lake loses taken from what it passes on.
    local = np.where(lake[None], rain_monthly_mm - pet_monthly_mm, runoff)
    flow = accumulate(downstream, volume(local.reshape(months, -1)), clip=lake.reshape(-1))
    discharge = np.maximum(flow, 0.0).reshape((months,) + shape) * to_m3s
    discharge = np.where(land[None], discharge, 0.0)
    mean = discharge.mean(axis=0)
    low = discharge.min(axis=0)
    peak = discharge.max(axis=0)
    permanence = np.divide(low, np.maximum(mean, 1e-9), out=np.zeros(shape), where=mean > 0.0)
    drainage = accumulate(downstream, volume(land.reshape(-1) * grid.cell_km ** 2)).reshape(shape)
    threshold = max(float(getattr(cfg, "river_threshold_km2", 9000.0)),
                    CHANNEL_MIN_CELLS * grid.cell_km ** 2)
    # As the globe draws them: a channel where the flow has converged, more
    # contributing cells than cells of its longest upstream path, so a wet
    # plain is not a sheet of parallel rivers.
    path = longest_path(downstream).reshape(shape)
    convergence = drainage / grid.cell_km ** 2 / np.maximum(path, 1)
    converged = convergence >= float(getattr(cfg, "river_convergence_min", 1.5))
    channel = land & ~lake & (drainage >= threshold) & converged
    perennial = ((low >= float(getattr(cfg, "river_perennial_min_discharge_m3s", 2.0)))
                 & (permanence >= float(getattr(cfg, "river_perennial_min_fraction", 0.12))))
    seasonal = mean >= float(getattr(cfg, "river_min_mean_discharge_m3s", 6.0))
    ephemeral = peak >= float(getattr(cfg, "river_min_peak_discharge_m3s", 18.0))
    river = channel & (perennial | seasonal | ephemeral)
    regime = np.zeros(shape, dtype=np.int8)
    regime[river & ephemeral] = EPHEMERAL
    regime[river & seasonal] = SEASONAL
    regime[river & perennial] = PERENNIAL
    total = runoff.sum(axis=0)
    snowmelt = np.divide(melt.sum(axis=0), np.maximum(total, 1e-9), out=np.zeros(shape),
                         where=land & (total > 0.0))
    # Classify channel morphology, bankfull width and floodplain width on river
    # cells so flat/ring sheets share the globe's hydraulic geometry and
    # meandering/braided rendering rules.
    morph_id = np.zeros(shape, dtype=np.int8)
    width_m = np.zeros(shape, dtype=np.float32)
    fp_km = np.zeros(shape, dtype=np.float32)
    vw_km = (valley_w * float(grid.cell_km)).astype(np.float32)
    if river.any():
        cell_m = max(float(grid.cell_km) * 1000.0, 1.0)
        d_idx = down_flat
        valid_r = (d_idx >= 0) & (d_idx < z_flat.size)
        drop = np.zeros(z_flat.size, dtype=float)
        drop[valid_r] = np.maximum(z_flat[valid_r] - z_flat[d_idx[valid_r]], 0.0)
        slope_flat = drop / cell_m
        sed_scale = float(getattr(cfg, "sediment_supply_scale", 1.0))
        braid_thr = float(getattr(cfg, "channel_braiding_threshold", 0.62))
        fp_scale = float(getattr(cfg, "floodplain_development", 1.0))
        maturity = float(np.clip(
            np.log1p(float(getattr(cfg, "landscape_erosional_age_myr", 15.0))) / np.log(81.0),
            0.0, 1.0))
        mean_f = mean.reshape(-1)
        peak_f = peak.reshape(-1)
        low_f = low.reshape(-1)
        vw_f = vw_km.reshape(-1)
        m_flat = morph_id.reshape(-1)
        w_flat = width_m.reshape(-1)
        fp_flat = fp_km.reshape(-1)
        for idx in np.flatnonzero(river.reshape(-1)):
            info = classify_reach_morphology(
                float(slope_flat[idx]), float(mean_f[idx]), float(peak_f[idx]),
                float(low_f[idx]), float(vw_f[idx]),
                sediment_scale=sed_scale, braid_threshold=braid_thr,
                maturity=maturity, floodplain_scale=fp_scale,
            )
            m_flat[idx] = int(CHANNEL_MORPHOLOGY_IDS.get(info["morphology"], 0))
            w_flat[idx] = float(info["bankfull_width_m"])
            fp_flat[idx] = float(info["floodplain_width_km"])
    out = FlatWater(
        downstream=downstream, drainage_km2=drainage, discharge_monthly_m3s=discharge,
        discharge_mean_m3s=mean, discharge_min_m3s=low, discharge_peak_m3s=peak,
        permanence_index=permanence, channel_regime_id=regime, river=river, lake=lake,
        lake_regime_id=lake_regime, lake_depth_m=lake_depth, runoff_annual_mm=total,
        runoff_monthly_mm=runoff, snowmelt_fraction=np.clip(snowmelt, 0.0, 1.0),
        snowpack_mm=np.where(land, deepest, 0.0),
        channel_morphology_id=morph_id, channel_width_m=width_m,
        floodplain_width_km=fp_km, valley_width_km=vw_km)
    out.measures = _measures(out, land, lake_counts, threshold)
    return out


def _measures(out: FlatWater, land, lake_counts, threshold) -> Dict[str, Any]:
    count = max(int(land.sum()), 1)
    river = out.river
    rivers = max(int(river.sum()), 1)

    def share(mask):
        return round(float(np.count_nonzero(mask)) / count, 4)

    measures = {
        "lake_share": share(out.lake),
        "lakes": lake_counts,
        "closed_lake_share": share(out.lake_regime_id == CLOSED_SALINE),
        "river_share": share(river),
        "river_threshold_km2": round(float(threshold), 1),
        "regimes": {name: round(float(np.count_nonzero(out.channel_regime_id == code)) / rivers, 4)
                    for name, code in (("perennial", PERENNIAL), ("seasonal", SEASONAL),
                                       ("ephemeral", EPHEMERAL))},
        "largest_discharge_m3s": round(float(out.discharge_mean_m3s.max()), 1),
    }
    if river.any():
        measures["river_permanence"] = {
            "p10": round(float(np.percentile(out.permanence_index[river], 10)), 3),
            "median": round(float(np.median(out.permanence_index[river])), 3)}
        measures["river_snowmelt_share"] = round(float(out.snowmelt_fraction[river].mean()), 4)
        # The month the most river cells peak in, and how many peak then.
        peaks = out.discharge_monthly_m3s[:, river].argmax(axis=0)
        months, counts = np.unique(peaks, return_counts=True)
        measures["river_peak_month"] = {"month": int(months[np.argmax(counts)]) + 1,
                                        "share": round(float(counts.max()) / rivers, 4)}
    return measures
