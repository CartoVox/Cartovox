"""Relief the terrain does not carry, swinging channels on even ground.

Where the terrain is an even slope, the dispersed flow runs down it in
parallel sheets, and where the slope points along a grid row, column or
diagonal it runs straight down that line from wherever it first gathered.
The channel forest (world/settled_water._dry_channels) follows the larger
of those sheets, so rivers locked onto the grid and ran ruled and parallel
for hundreds of kilometres. Real ground under an even regional slope still
has relief a smooth terrain does not hold (older valleys, moraine, the
grain of the rock), and that relief is what swings a river this way and
that across its plain.

This is that relief as two smooth, deterministic fields in (-1, 1) on the
sphere, about evenly spread and seeded by the world. The first turns the
heading a channel leaves a cell on by up to ``SWING_SECTORS`` eighths of a
circle about the slope's own direction; the second chooses between the two
neighbours that bracket that heading in proportion to how near it lies to
each, so no grid direction is preferred. Neighbouring cells turn the same
way, and a channel swings at valley scale.

A channel is swung only onto a neighbour lower on the actual ground that
stands no more than ``SWING_RISE`` of the cell's fall to its own receiver
above the even slope through the cell: on an even slope every neighbour
ahead lies on it, while in a valley the ground beside the channel stands
above it, and the river keeps to the valley floor. Every edge still
descends, so no channel climbs and no cycle can form; the water is the
same water, routed down other cells.
See docs/scientific-evidence/river-courses-2026-10-25/.
"""
from __future__ import annotations

import math
import weakref

import numpy as np

#: Wavelengths of the fields' waves on the ground, km. A swing spans about
#: half a wavelength: valley bends of 55 to 200 km. From 120-480 km the
#: longest waves held a channel's heading over 200 km stretches, and those
#: ran ruled (docs/scientific-evidence/valley-courses-2026-10-29/).
WAVELENGTH_KM = (110.0, 400.0)
#: Plane waves summed; enough that the sum is close to normal everywhere.
WAVES = 24
#: The largest turn of a channel's heading from the slope's direction, in
#: eighths of a circle (1.5: about 68 degrees).
SWING_SECTORS = 1.5
#: How far a swung receiver may stand above the even slope through the
#: cell, as a share of the cell's fall to the receiver the water chose.
SWING_RISE = 0.5
#: A wave is drawn only on a grid that carries it over at least this many
#: cells. A coarser grid (a preview of a large planet, a test planet) would
#: sample it as noise from cell to cell; with none left the field is absent
#: and channels route as they did without it.
MIN_CELLS_PER_WAVE = 4.0
#: A grid too coarse to carry any of the waves draws them all longer so the
#: shortest is ``MIN_CELLS_PER_WAVE`` cells, if that stretches them by no
#: more than this: a Sketch's 111 km cells (a stretch of 4.04) carry them
#: all from 445 km, where none was drawn before and its rivers never swung.
#: A grid that carries some of them (Quick, Full, a window of real detail,
#: a continent's tiles) draws them as they are; a coarser one than a
#: Sketch's (a preview, a test planet) has none.
MAX_COARSE_STRETCH = 4.5

#: The fields already drawn on each grid (``wander_field``), dropped with it.
_KEPT: "weakref.WeakKeyDictionary" = weakref.WeakKeyDictionary()
#: Fewer points than this (a river line's few hundred) are drawn in NumPy:
#: the compiled call (world/hydro_kernel.py) pays for itself on planes.
_KERNEL_POINTS = 2048


def wander_field(grid, seed: int, stream: int = 0):
    """A field on ``grid`` for a world of this ``seed``, in (-1, 1), or None.

    Built from waves in three dimensions sampled on the sphere's surface, so
    it has no seam, no pole and the same ground at every grid size; the
    waves the grid cannot carry (``MIN_CELLS_PER_WAVE``) are left out, and
    None comes back when none is left. ``stream`` draws an independent field
    from the same seed.
    """
    # A cell's north-south size: a window's grid (world/downscale.py) is a
    # few rows of a much finer sphere.
    cell_km = float(getattr(grid, "dlat_km", math.pi * float(grid.radius_km) / float(grid.h)))
    # One build asks for the same fields of the same grid a score of times
    # (every erosion pass, outlet cut and channel swing), about 0.13 s each
    # on a Full grid. They are kept with the grid, read-only, keyed by
    # everything they are drawn from.
    key = (int(seed), int(stream), cell_km, float(grid.radius_km), int(grid.h), int(grid.w),
           tuple(WAVELENGTH_KM), int(WAVES), float(MIN_CELLS_PER_WAVE),
           float(MAX_COARSE_STRETCH))
    try:
        kept = _KEPT.setdefault(grid, {})
    except TypeError:  # a grid that cannot be weakly referenced or hashed
        kept = {}
    if key in kept:
        return kept[key]
    points = np.asarray(grid.xyz, dtype=float).reshape(-1, 3) * float(grid.radius_km)
    field = wander_at(points, cell_km, seed, stream)
    if field is not None:
        field = field.reshape(grid.h, grid.w)
        field.flags.writeable = False
    kept[key] = field
    return field


def wander_at(points: np.ndarray, cell_km: float, seed: int, stream: int = 0):
    """:func:`wander_field` at any points on the sphere: ``points`` are
    (n, 3) positions in km from the centre, ``cell_km`` the spacing of the
    grid they sample (the waves it cannot carry are left out). A finer map
    of the same world (a continent's tiles) reads the world's own field."""
    rng = np.random.default_rng([int(seed) & 0xFFFFFFFF, 7121, int(stream)])
    directions = rng.normal(size=(WAVES, 3))
    directions /= np.linalg.norm(directions, axis=1, keepdims=True)
    lo, hi = WAVELENGTH_KM
    wavelengths = np.exp(rng.uniform(math.log(lo), math.log(hi), WAVES))
    phases = rng.uniform(0.0, 2.0 * math.pi, WAVES)
    carried = wavelengths >= MIN_CELLS_PER_WAVE * float(cell_km)
    stretch = MIN_CELLS_PER_WAVE * float(cell_km) / lo
    if not carried.any() and stretch <= MAX_COARSE_STRETCH:
        wavelengths = stretch * wavelengths
        carried = wavelengths >= MIN_CELLS_PER_WAVE * float(cell_km) * (1.0 - 1e-12)
    if not carried.any():
        return None
    points = np.asarray(points, dtype=float).reshape(-1, 3)
    if points.shape[0] >= _KERNEL_POINTS:
        from . import hydro_kernel
        field = hydro_kernel.waves(points, directions[carried],
                                   2.0 * math.pi / wavelengths[carried], phases[carried])
        if field is not None:
            return field
    total = np.zeros(points.shape[0])
    for direction, wavelength, phase in zip(directions[carried], wavelengths[carried],
                                            phases[carried]):
        total += np.cos(points @ direction * (2.0 * math.pi / wavelength) + phase)
    # Each wave has variance one half: the sum is about standard normal once
    # scaled, and its normal distribution function spreads it evenly.
    normal = total / math.sqrt(int(carried.sum()) / 2.0)
    return _erf(normal / math.sqrt(2.0))


def _erf(x: np.ndarray) -> np.ndarray:
    """The error function to 1.5e-7 (Abramowitz and Stegun 7.1.26)."""
    sign = np.sign(x)
    x = np.abs(x)
    t = 1.0 / (1.0 + 0.3275911 * x)
    poly = t * (0.254829592 + t * (-0.284496736 + t * (1.421413741
                + t * (-1.453152027 + t * 1.061405429))))
    return sign * (1.0 - poly * np.exp(-x * x))


def swing_channels(grid, heads, land, adjacent, seed: int, down, fixed=None,
                   flat_distance=None, *, lowland_wander: bool = False) -> np.ndarray:
    """``down`` (one receiver per cell, -1 for none) with channels swung.

    ``heads`` are the ground and sea-surface heights the split drainage
    routes on (world/surface_water_boundary.surface_heads), ``adjacent`` its
    neighbour table. The slope's direction is the one the split drainage
    brackets, measured the same way. ``fixed`` cells (a line the author
    says carries a river) keep their receivers, as do cells without one.
    A grid too coarse for the fields (``wander_field``) keeps every receiver.

    ``flat_distance`` is the native drainage's count of steps from each
    flat cell to its flat's way out (world/depression_hierarchy). A flat has
    no slope to swing about, and its cells were sent to whichever neighbour
    a step nearer the way out was reached first, so courses across a filled
    flat ran straight to it. Given the distances, each flat cell takes one
    of its neighbours a step nearer as the first field picks, the same way
    as the cells around it: the course still shortens by one step a cell,
    so it reaches the same way out, and it swings on the way.
    """
    swing_field = wander_field(grid, seed, 0)
    choice_field = wander_field(grid, seed, 1)
    if swing_field is None or choice_field is None:
        return np.asarray(down, dtype=np.int64).ravel().copy()
    swing_field, choice_field = swing_field.ravel(), choice_field.ravel()
    heads = np.asarray(heads, dtype=float)
    height = heads.ravel()
    land = np.asarray(land, dtype=bool).ravel()
    down = np.asarray(down, dtype=np.int64).ravel()
    de, dn = grid.gradient(heads)
    # The heading as the split drainage brackets it: the pair of neighbours
    # either side of it on the ground, found in the grid's own cells, and
    # how far toward the second by true bearing
    # (world/surface_topology.heading_sectors). Until GR4 (10 Dec 2026) the
    # slope here was multiplied by the cell widths, which turned polar
    # headings toward north and south: channels there stopped swinging.
    from .surface_topology import heading_sectors
    sector = heading_sectors(grid, de, dn).ravel()
    extra_sectors = 0.0
    extra_rise = 0.0
    if lowland_wander:
        # On wide, very-low-gradient floodplains (slope < 0.0015, valley >= 3.5
        # cells), allow channels to swing wider across the plain while keeping
        # steep slopes and narrow valleys 100% identical to baseline.
        cell_km = float(getattr(grid, "dlat_km", math.pi * float(grid.radius_km) / float(grid.h)))
        h, w = int(grid.h), int(grid.w)
        vw = valley_width_field(heads, land.reshape(h, w), cell_km,
                                wraps_x=True, wraps_y=False).ravel()
        grad_m_m = np.hypot(de.ravel(), dn.ravel()) / 1000.0
        low_boost = np.where(
            land & (grad_m_m < 0.0015) & (vw >= 3.5),
            meander_intensity(grad_m_m, vw),
            0.0,
        )
        extra_sectors = 0.85 * low_boost
        extra_rise = 0.55 * low_boost
    heading = sector + (SWING_SECTORS + extra_sectors) * swing_field
    base = np.floor(heading)
    share = heading - base
    cells = np.arange(height.size)
    first = adjacent[base.astype(np.int64) % 8, cells]
    second = adjacent[(base.astype(np.int64) + 1) % 8, cells]
    # Taken with probability ``share`` over the second field's even spread:
    # no grid direction is nearer than another.
    take_second = (2.0 * share - 1.0) + choice_field > 0.0
    turned = np.where(take_second, second, first)
    # The other of the two where the chosen one does not descend.
    other = np.where(take_second, first, second)
    turned = np.where(height[turned] < height, turned, other)
    # Where the even slope through the cell puts each neighbour: its height
    # less the gradient times the step, east and north, on the ground. Read
    # only where a channel could turn: land with a lower neighbour that way.
    swing = land & (down >= 0) & (turned != down) & (height[turned] < height)
    asked = np.flatnonzero(swing)
    if asked.size:
        to = turned[asked]
        xyz = np.asarray(grid.xyz, dtype=float).reshape(-1, 3)
        lat = np.broadcast_to(grid.lat2d, heads.shape).ravel()[asked].astype(float)
        lon = np.broadcast_to(grid.lon2d, heads.shape).ravel()[asked].astype(float)
        east = np.column_stack((-np.sin(lon), np.cos(lon), np.zeros_like(lon)))
        north = np.column_stack((-np.sin(lat) * np.cos(lon), -np.sin(lat) * np.sin(lon),
                                 np.cos(lat)))
        step = (xyz[to] - xyz[asked]) * float(grid.radius_km)
        even = (height[asked] + de.ravel()[asked] * np.sum(step * east, axis=1)
                + dn.ravel()[asked] * np.sum(step * north, axis=1))
        fall = height[asked] - height[down[asked]]
        rise = SWING_RISE + (extra_rise[asked] if lowland_wander else extra_rise)
        swing[asked] = height[to] - even <= rise * fall
    if flat_distance is not None:
        steps = np.asarray(flat_distance, dtype=np.int64).ravel()
        cells = np.flatnonzero(land & (down >= 0) & (steps > 0))
        if cells.size:
            near = adjacent[:8, cells]
            nearer = ((height[near] == height[cells][None, :]) & land[near]
                      & (steps[near] == steps[cells][None, :] - 1))
            count = nearer.sum(axis=0)
            # The k-th nearer neighbour clockwise from north, k read off the
            # first field's even spread.
            pick = np.minimum(((swing_field[cells] + 1.0) * 0.5 * count).astype(np.int64),
                              np.maximum(count - 1, 0))
            rank = np.cumsum(nearer, axis=0) - 1
            chosen = nearer & (rank == pick[None, :])
            has = count > 0
            column = np.argmax(chosen, axis=0)
            target = near[column, np.arange(cells.size)]
            flat_swing = np.zeros(height.size, dtype=bool)
            flat_swing[cells[has]] = True
            swing |= flat_swing
            turned = turned.copy()
            turned[cells[has]] = target[has]
    if fixed is not None:
        swing &= ~np.asarray(fixed, dtype=bool).ravel()
    return np.where(swing, turned, down)


def wandering_path(start, cost_to_go, adjacent, steps, field, step_cost=None,
                   slack_per_m=0.0):
    """A course from ``start`` that keeps getting nearer its goal and swings.

    ``cost_to_go`` maps each cell the course may cross to what is left to
    pay from it to the goal (zero on the goal; a least-cost search from the
    goal gives it), ``steps`` the neighbour step lengths, ``field`` a wander
    field (``wander_field``, flat). A least-cost path across even ground is
    a ruled line: every cell takes its cheapest way on, in the same
    direction as the cell before. Here each cell takes a neighbour with less
    left to pay, so the course can only shorten and must arrive; of those it
    takes the one nearest the cheapest way on turned by up to
    ``SWING_SECTORS`` eighths of a circle by the field, as a channel on even
    ground swings (``swing_channels``). With ``step_cost(cell, k, other)``
    a way is taken only where it costs no more than ``slack_per_m`` a metre
    above the cheapest, so the swing stays within the ground's unresolved
    relief. Returns the cells from
    ``start`` to the first goal cell, or None when a cell has no way on.
    """
    path = [int(start)]
    cell = int(start)
    while cost_to_go[cell] > 0.0:
        ways = []
        for k in range(min(8, adjacent.shape[0])):
            other = int(adjacent[k, cell])
            left = cost_to_go.get(other)
            if other == cell or left is None or left >= cost_to_go[cell]:
                continue
            if (step_cost is not None and step_cost(cell, k, other) + left
                    > cost_to_go[cell] + slack_per_m * float(steps[k, cell])):
                continue
            ways.append((k, other, (cost_to_go[cell] - left) / max(float(steps[k, cell]), 1e-9)))
        if not ways:
            return None
        cheapest = max(ways, key=lambda way: way[2])[0]
        heading = cheapest + SWING_SECTORS * float(field[cell])
        _k, cell, _gain = min(ways, key=lambda way: (abs((way[0] - heading + 4.0) % 8.0 - 4.0),
                                                     -way[2]))
        path.append(cell)
    return path


#: A filled flat's grain (``flat_grain``): the shortest wave of each of its
#: octaves, in cells of the grid it is drawn on (each spans 3.6 times that),
#: and the weight of each.
FLAT_GRAIN_OCTAVES = ((4.0, 0.5), (16.0, 1.0))
#: How far the grain turns the cost of crossing a cell of a filled flat
#: (``flat_courses``): a factor of exp(+/-FLAT_GRAIN_COST).
FLAT_GRAIN_COST = 1.2
#: How much cheaper the deepest ground under a flat's fill is to cross than
#: its shallowest: a factor of exp(FLAT_DEPTH_COST).
FLAT_DEPTH_COST = 2.0
#: How strongly a flat cell prefers its steepest way on over the others
#: nearer the way out: the chance of each goes as its fall a metre to this
#: power (``flat_courses``).
FLAT_CHOICE_POWER = 2.0
#: How strongly a flat cell is drawn to the heading its fall points along,
#: turned by the wander field as a channel on even ground is
#: (``SWING_SECTORS``): a neighbour on that heading is exp(2
#: FLAT_SWING_PULL) times likelier than one behind it (``flat_courses``).
FLAT_SWING_PULL = 1.5
#: A flat draining to the sea or a lake along a long shore has a way out at
#: every shore cell, and each cell's water ran straight for its own: dozens
#: of courses side by side, square to the shore. Its shore cells are its
#: ways out together instead, each costing up to this many cells of crossing to
#: leave by, by the grain there (``flat_courses``): the water gathers to
#: the cheapest, the flat's natural outlets, a grain's wave or so apart.
FLAT_OUTLET_CELLS = 8.0


def flat_grain(points: np.ndarray, cell_km: float, seed: int) -> np.ndarray:
    """A grain in (-1, 1) at ``points`` ((n, 3), km from the centre) on a
    grid of ``cell_km`` cells: :func:`wander_at`'s waves drawn shorter, in
    the octaves ``FLAT_GRAIN_OCTAVES`` sets. Read off the sphere, so two
    fine maps of one world (an HD window, a continent's tiles) agree where
    they meet."""
    points = np.asarray(points, dtype=float).reshape(-1, 3)
    total = np.zeros(points.shape[0])
    weights = 0.0
    for octave, (cells, weight) in enumerate(FLAT_GRAIN_OCTAVES):
        shrink = WAVELENGTH_KM[0] / (cells * float(cell_km))
        field = wander_at(points * shrink, float(cell_km) * shrink, seed, 2 + octave)
        if field is not None:
            total += weight * field
            weights += weight
    return total / weights if weights else total


def _grid_flat_grain(grid, cell_km: float, seed: int) -> np.ndarray:
    """:func:`flat_grain` at every cell of ``grid``, kept with the grid like
    :func:`wander_field`'s fields: every lake settle of a build reads the
    same grain."""
    key = ("flat_grain", int(seed), float(cell_km), float(grid.radius_km), int(grid.h),
           int(grid.w), tuple(FLAT_GRAIN_OCTAVES), tuple(WAVELENGTH_KM), int(WAVES),
           float(MIN_CELLS_PER_WAVE), float(MAX_COARSE_STRETCH))
    try:
        kept = _KEPT.setdefault(grid, {})
    except TypeError:
        kept = {}
    if key not in kept:
        points = np.asarray(grid.xyz, dtype=float).reshape(-1, 3) * float(grid.radius_km)
        grain = flat_grain(points, cell_km, seed)
        grain.flags.writeable = False
        kept[key] = grain
    return kept[key]


def keep_fields(grid, seed: int) -> None:
    """Draw now the fields a lake settle on ``grid`` will ask for."""
    for stream in (0, 1):
        wander_field(grid, seed, stream)
    _grid_flat_grain(grid, float(getattr(grid, "dlat_km",
                                         math.pi * float(grid.radius_km) / float(grid.h))), seed)


def cell_dither(rows, cols, seed: int) -> np.ndarray:
    """An even spread in [0, 1) per cell, from its row and column on the
    finest grid a map has and the world's seed: two maps of the same cells
    draw the same numbers."""
    rows = np.asarray(rows, dtype=np.int64).astype(np.uint64)
    cols = np.asarray(cols, dtype=np.int64).astype(np.uint64)
    with np.errstate(over="ignore"):
        x = (rows * np.uint64(0x9E3779B97F4A7C15) ^ cols * np.uint64(0xC2B2AE3D27D4EB4F)
             ^ np.uint64(int(seed) & 0xFFFFFFFFFFFFFFFF) * np.uint64(0x165667B19E3779F9))
        x ^= x >> np.uint64(31)
        x *= np.uint64(0xBF58476D1CE4E5B9)
        x ^= x >> np.uint64(29)
        x *= np.uint64(0x94D049BB133111EB)
        x ^= x >> np.uint64(32)
    return (x >> np.uint64(11)).astype(np.float64) / float(1 << 53)


def flat_courses(down, hollow, depth, grain, dither, adjacent, distance,
                 swing=None, waters=None, *, elevation=None, meander_strength=None,
                 fixed=None) -> np.ndarray:
    """``down`` (one receiver per cell, -1 for none) with the courses across
    filled flats drawn down their own ground.

    A filled hollow (``hollow``: cells the fill raised, ``depth`` metres
    above the ground) is level, or rises by a fixed step a cell toward its
    way out, and steepest descent or the flood's own order crosses it in
    ruled lines: dozens side by side, diagonal or square to the grid, from
    every cell straight for the outlet. Water standing on such ground finds
    its way through the hollow's lowest ground instead, where the courses
    gather. Here each hollow cell is given what is left to cross from it to
    where its water leaves the hollow now, by the least-cost path, a cell
    costing its step length times exp(``FLAT_GRAIN_COST`` grain -
    ``FLAT_DEPTH_COST`` depth share), the depth as a share of the deepest
    the hollow holds: the courses follow the floor and gather, and the
    grain (:func:`flat_grain`) swings them where the floor is even.

    A least-cost path on the grid is itself a ruled line: of the two
    directions bracketing its heading it takes all of one and then all of
    the other. So each cell drains to one of its neighbours with less left
    to cross, chosen by ``dither`` (:func:`cell_dither`) with a chance that
    goes as its fall a metre to ``FLAT_CHOICE_POWER``: the two directions
    interleave as the heading asks, the random eight-direction routing of
    Fairfield and Leymarie (1991, Water Resources Research 27, 709-717).
    Given the ``swing`` field (:func:`wander_field`), the heading the falls
    point along is turned by it, as a channel on even ground is
    (:func:`swing_channels`), and the neighbours nearer that heading are
    likelier (``FLAT_SWING_PULL``): the courses bend at valley scale.

    Every cell's water leaves its hollow where it did (the first cell off
    the hollow down ``down``), so catchments and outlets are kept; edges
    within a hollow need not descend on the routing surface, and a caller
    accumulating flow must take the order from the receivers. Water that
    left a hollow into open water (``waters``, where given: a number for
    each body of water, the sea or a lake, -1 off them) may leave by any of
    the hollow's shore cells on that water, each costing up to
    ``FLAT_OUTLET_CELLS`` cells of crossing by the grain there, so a flat
    along a shore gathers its water to a few outlets rather than draining
    straight for every shore cell; it still reaches the same water.
    ``adjacent``
    is the (8, n) neighbour table (a cell itself where there is none) in
    compass order, clockwise from north, ``distance`` the step lengths.
    """
    import heapq

    down = np.asarray(down, dtype=np.int64).ravel().copy()
    hollow = np.asarray(hollow, dtype=bool).ravel()
    if fixed is not None:
        hollow = hollow & ~np.asarray(fixed, dtype=bool).ravel()
    if not hollow.any():
        return down
    n = down.size
    cells = np.arange(n)
    # Where each hollow cell's water leaves it: the first cell off the
    # hollow down its receivers, or a hollow cell with none.
    jump = np.where(hollow & (down >= 0), down, cells)
    for _ in range(64):
        following = jump[jump]
        if np.array_equal(following, jump):
            break
        jump = following
    exit_of = jump
    if waters is not None:
        # Every way out into one body of water is one way out: into it, or
        # onto a shore cell draining straight into it.
        waters = np.asarray(waters, dtype=np.int64).ravel()
        onto = np.where(waters[exit_of] >= 0, exit_of, down[exit_of])
        body = np.where(onto >= 0, waters[np.maximum(onto, 0)], -1)
        exit_of = np.where(hollow & (body >= 0), n + body, exit_of)
    members = np.flatnonzero(hollow)
    depth = np.asarray(depth, dtype=float).ravel()
    deepest = np.zeros(int(exit_of.max()) + 1)
    np.maximum.at(deepest, exit_of[members], depth[members])
    share = np.clip(depth / np.maximum(deepest[exit_of], 1e-9), 0.0, 1.0)
    grain = np.asarray(grain, dtype=float).ravel()
    if meander_strength is not None:
        strength_all = np.clip(np.asarray(meander_strength, dtype=float).ravel(), 0.0, 1.0)
        grain_scale = FLAT_GRAIN_COST * (0.35 + 1.05 * strength_all)
    else:
        strength_all = None
        grain_scale = FLAT_GRAIN_COST
    weight = np.exp(grain_scale * grain - FLAT_DEPTH_COST * share)
    # A step is open between two cells of one hollow that leave it at the
    # same place, and costs the mean of their weights over its length.
    near = adjacent[:8, members]
    open_step = (hollow[near] & (exit_of[near] == exit_of[members][None, :])
                 & (near != members[None, :]))
    z_all = None
    if elevation is not None:
        z_all = np.asarray(elevation, dtype=float).ravel()
        # Backward Dijkstra from exits upstream: stepping from `index` to
        # `other` means water flows `other -> index`, which must never climb.
        open_step &= z_all[near] >= z_all[members][None, :] - 1e-6
    cost = 0.5 * (weight[members][None, :] + weight[near]) * distance[:8, members]
    local = np.full(n, -1, dtype=np.int64)
    local[members] = np.arange(members.size)
    near_local = np.where(open_step, local[near], -1)
    neighbours = near_local.T.tolist()
    cost_rows = cost.T.tolist()
    # The cells whose water leaves the hollow from them start the search,
    # and keep their way out.
    start = (down[members] < 0) | ~hollow[np.maximum(down[members], 0)]
    # A shore cell onto open water costs a share of FLAT_OUTLET_CELLS of its
    # shortest step to leave by, by its grain; any other way out nothing.
    outlet = np.where(exit_of[members] >= n,
                      FLAT_OUTLET_CELLS * 0.5 * (1.0 + grain[members])
                      * distance[:8, members].min(axis=0), 0.0)
    left = [math.inf] * members.size
    heap = []
    for index in np.flatnonzero(start).tolist():
        left[index] = float(outlet[index])
        heap.append((left[index], index))
    heapq.heapify(heap)
    pop, push = heapq.heappop, heapq.heappush
    while heap:
        reached, index = pop(heap)
        if reached > left[index]:
            continue
        for other, step in zip(neighbours[index], cost_rows[index]):
            if other < 0:
                continue
            value = reached + step
            if value < left[other]:
                left[other] = value
                push(heap, (value, other))
    left = np.asarray(left)
    # A cell the search did not reach (none should be: each reaches its way
    # out down its old course) keeps its receiver.
    reached_all = np.isfinite(left)
    # One of the neighbours with less left to cross, by the dither.
    ahead = np.where(near_local >= 0, left[np.maximum(near_local, 0)], math.inf)
    lower = reached_all[None, :] & (ahead < left[None, :])
    if z_all is not None:
        # Forward water edge `members -> near`: never climb saved elevation.
        lower &= z_all[near] <= z_all[members][None, :] + 1e-6
    fall = np.where(lower, (np.where(reached_all, left, 0.0)[None, :]
                            - np.where(lower, ahead, 0.0)) / distance[:8, members], 0.0)
    choice_power = 4.0 if strength_all is not None else FLAT_CHOICE_POWER
    chance = fall ** choice_power
    if swing is not None:
        # The heading the falls point along, turned by the field.
        bearing = np.arange(8)[:, None] * (np.pi / 4.0)
        if strength_all is not None:
            s_mem = strength_all[members]
            turn = SWING_SECTORS * (0.35 + 0.80 * s_mem) * (np.pi / 4.0) * np.asarray(swing, dtype=float).ravel()[members]
            pull = FLAT_SWING_PULL * (0.50 + 0.90 * s_mem)
        else:
            turn = SWING_SECTORS * (np.pi / 4.0) * np.asarray(swing, dtype=float).ravel()[members]
            pull = FLAT_SWING_PULL
        heading = (np.arctan2((fall * np.sin(bearing)).sum(axis=0),
                              (fall * np.cos(bearing)).sum(axis=0)) + turn)
        chance = chance * np.exp(pull * np.cos(bearing - heading[None, :]))
    total = chance.sum(axis=0)
    # A way out keeps its own; a shore cell cheaper to leave along the
    # shore than by itself drains along it to the outlet.
    kept = start & (left >= outlet - 1e-9)
    movable = ~kept & reached_all & (total > 0.0)
    pick = np.asarray(dither, dtype=float).ravel()[members] * total
    column = np.minimum((np.cumsum(chance, axis=0) <= pick[None, :]).sum(axis=0), 7)
    target = near_local[column, np.arange(members.size)]
    movable &= target >= 0
    down[members[movable]] = members[target[movable]]
    return down


def upstream_first(down) -> np.ndarray:
    """The cells of a receiver forest (``down``, -1 for a root) with every
    cell before its receiver: farthest from its root first.

    Doubling reaches every root within log2(n) rounds; a receiver loop
    never reaches one, so the rounds are bounded and a loop's cells come
    wherever their count left them (open loops first with
    :func:`open_loops`). Unbounded, one loop spun a server thread for ever
    on a World map window."""
    down = np.asarray(down, dtype=np.int64).ravel()
    steps = (down >= 0).astype(np.int64)
    ahead = down.copy()
    for _ in range(int(down.size).bit_length() + 1):
        going = ahead >= 0
        if not going.any():
            break
        steps = steps + np.where(going, steps[np.maximum(ahead, 0)], 0)
        ahead = np.where(going, ahead[np.maximum(ahead, 0)], -1)
    return np.argsort(-steps, kind="stable")


def open_loops(down) -> np.ndarray:
    """``down`` with each receiver loop opened at one of its cells, which
    keeps its water (-1). Routing that turns receivers (:func:`flat_courses`
    and the wandering) can close a loop of two or more cells; followed
    downstream, water went round it for ever. A forest is returned as it
    came."""
    down = np.asarray(down, dtype=np.int64).ravel().copy()
    ahead = down.copy()
    for _ in range(int(down.size).bit_length() + 1):
        going = ahead >= 0
        if not going.any():
            return down
        ahead = np.where(going, ahead[np.maximum(ahead, 0)], -1)
    # After at least n steps a cell still going stands on a loop.
    seen = set()
    for cell in np.unique(ahead[ahead >= 0]).tolist():
        if cell in seen:
            continue
        loop = [cell]
        follow = int(down[cell])
        while follow != cell:
            loop.append(follow)
            follow = int(down[follow])
        seen.update(loop)
        down[min(loop)] = -1
    return down


# ---------------------------------------------------------------------------
# Valley width, meander intensity, planar fields and unified flat wandering
# ---------------------------------------------------------------------------

#: Slope bounds (m/m) for the dimensionless meander-intensity rule: steep
#: channels above ``MEANDER_SLOPE_MAX`` do not gain extra flat-ground wander,
#: while near-level channels below ``MEANDER_SLOPE_FLAT`` reach full strength.
MEANDER_SLOPE_MAX = 0.004
MEANDER_SLOPE_FLAT = 0.0001
#: Relief threshold (m) that defines a local flat/floodplain valley floor when
#: measuring cross-valley width in cells, scaling with cell spacing at
#: ``VALLEY_BANK_SLOPE`` (2 m/km) so coarse globe grids (55-111 km cells)
#: recognise gentle lowland floodplains rather than treating them as canyons.
VALLEY_BANK_M = 20.0
VALLEY_BANK_SLOPE = 0.002
VALLEY_MAX_RADIUS = 8


def valley_width_field(elevation, land, cell_km: float = 1.0, *,
                       bank_m: float | None = None,
                       max_radius: int = VALLEY_MAX_RADIUS,
                       wraps_x: bool = True, wraps_y: bool = False) -> np.ndarray:
    """Estimate unconfined valley-floor width (in cells, 1 .. 2*max_radius+1) at
    each land cell.

    Walks outward along four axes (N-S, E-W, NE-SW, NW-SE) up to ``max_radius``
    cells while neighbouring land stays within ``bank_m`` above the cell's own
    elevation. When ``bank_m`` is omitted it scales with ``cell_km``
    (``max(VALLEY_BANK_M, VALLEY_BANK_SLOPE * cell_km * 1000)``), so a 10 km
    ring cell uses 20 m while a 55 km Quick globe cell uses ~111 m (both a
    0.002 lowland valley-wall slope). The second-smallest span across the four
    axes measures the valley's true cross-sectional width (narrow in a gorge
    even when the thalweg is gentle, wide on a broad alluvial plain).
    """
    z = np.asarray(elevation, dtype=float)
    mask = np.asarray(land, dtype=bool)
    h, w = z.shape
    radius = max(1, int(max_radius))
    if bank_m is None:
        bank_m = max(VALLEY_BANK_M, VALLEY_BANK_SLOPE * max(float(cell_km), 0.0) * 1000.0)
    else:
        bank_m = float(bank_m)
    from . import hydro_kernel
    compiled = hydro_kernel.valley_width(z, mask, bank_m, radius, wraps_x, wraps_y)
    if compiled is not None:
        return compiled
    # Pad once so shifted lookups are simple slices with zero wrap artefacts.
    pad_y = radius
    pad_x = radius
    mode_y = "wrap" if wraps_y else "edge"
    mode_x = "wrap" if wraps_x else "edge"
    if mode_y == mode_x:
        zp = np.pad(z, ((pad_y, pad_y), (pad_x, pad_x)), mode=mode_x)
        mp = np.pad(mask, ((pad_y, pad_y), (pad_x, pad_x)),
                    mode="wrap" if wraps_x else "constant",
                    **({} if wraps_x else {"constant_values": False}))
    else:
        zp = np.pad(np.pad(z, ((pad_y, pad_y), (0, 0)), mode=mode_y),
                    ((0, 0), (pad_x, pad_x)), mode=mode_x)
        mp_y = (np.pad(mask, ((pad_y, pad_y), (0, 0)), mode="wrap") if wraps_y
                else np.pad(mask, ((pad_y, pad_y), (0, 0)), mode="constant", constant_values=False))
        mp = (np.pad(mp_y, ((0, 0), (pad_x, pad_x)), mode="wrap") if wraps_x
              else np.pad(mp_y, ((0, 0), (pad_x, pad_x)), mode="constant", constant_values=False))

    def _reach(dy: int, dx: int) -> np.ndarray:
        dist = np.zeros((h, w), dtype=np.float32)
        alive = mask.copy()
        for step in range(1, radius + 1):
            r0 = pad_y + dy * step
            c0 = pad_x + dx * step
            near_m = mp[r0:r0 + h, c0:c0 + w]
            near_z = zp[r0:r0 + h, c0:c0 + w]
            ok = alive & near_m & (near_z <= z + bank_m) & (near_z >= z - 2.0 * bank_m)
            dist += ok.astype(np.float32)
            alive = ok
            if not alive.any():
                break
        return dist

    axes = ((1, 0), (0, 1), (1, 1), (1, -1))
    spans = [1.0 + _reach(dy, dx) + _reach(-dy, -dx) for dy, dx in axes]
    # Second smallest of the four axes: rejects a single diagonal spur while
    # still capturing narrow canyons regardless of orientation.
    stacked = np.sort(np.stack(spans, axis=0), axis=0)
    width_cells = np.where(mask, stacked[1], 0.0)
    return width_cells.astype(np.float32)


def meander_intensity(slope, valley_width_cells, discharge_m3s=None, *,
                      flat_mask=None) -> np.ndarray:
    """Dimensionless [0, 1] meandering propensity from gradient, valley width
    and (optionally) discharge.

    Zero on steep slopes (>= ``MEANDER_SLOPE_MAX``) or narrow confined valleys
    (<= 1.5 cells wide) unless explicitly marked in ``flat_mask``; rises
    smoothly toward 1.0 on wide, low-gradient floodplains and large rivers.
    Reusable across routing, continuous courses, and future spline/source tools.
    """
    s = np.asarray(slope, dtype=float)
    w = np.asarray(valley_width_cells, dtype=float)
    log_span = math.log(MEANDER_SLOPE_MAX / MEANDER_SLOPE_FLAT)
    grad_term = np.clip(np.log(MEANDER_SLOPE_MAX / np.maximum(s, 1e-9)) / log_span, 0.0, 1.0)
    width_term = np.clip((w - 1.5) / 5.5, 0.0, 1.0)
    if discharge_m3s is not None:
        q = np.maximum(np.asarray(discharge_m3s, dtype=float), 0.0)
        q_term = 0.45 + 0.55 * np.clip(np.log10(np.maximum(q, 1.0)) / 3.5, 0.0, 1.0)
    else:
        q_term = 1.0
    out = grad_term * width_term * q_term
    if flat_mask is not None:
        fm = np.asarray(flat_mask, dtype=bool)
        # Even a modest flat plain should wander rather than run as ruled rays.
        flat_floor = np.clip(0.35 + 0.65 * width_term, 0.35, 1.0) * q_term
        out = np.where(fm, np.maximum(out, flat_floor), out)
    return np.clip(out, 0.0, 1.0)


def planar_points_km(grid) -> np.ndarray:
    """(h * w, 3) physical coordinates in km for a ``PlanarGrid``, seamless
    across ring-world east-west wrapping."""
    x = np.asarray(grid.x2d_km, dtype=float).ravel()
    y = np.asarray(grid.y2d_km, dtype=float).ravel()
    if getattr(grid, "wraps", False) and not getattr(grid, "wraps_y", False):
        # Embed onto a cylinder of circumference width_km so every 3D plane
        # wave is automatically periodic along the ring with zero seam.
        circ = max(float(grid.width_km), 1.0)
        radius = circ / (2.0 * math.pi)
        theta = (2.0 * math.pi / circ) * x
        return np.column_stack((radius * np.cos(theta), radius * np.sin(theta), y))
    return np.column_stack((x, y, np.zeros_like(x)))


def planar_wander_at(x_km, y_km, width_km: float, height_km: float, cell_km: float,
                     seed: int, stream: int = 0, *, wraps_x: bool = False,
                     wraps_y: bool = False) -> np.ndarray:
    """Seeded, smooth valley-scale wander field in (-1, 1) at arbitrary planar
    coordinates ``(x_km, y_km)``, periodic on ring/torus axes."""
    x = np.asarray(x_km, dtype=float).ravel()
    y = np.asarray(y_km, dtype=float).ravel()
    if not x.size:
        return np.zeros(0, dtype=float)
    if wraps_x and wraps_y:
        # Doubly periodic plane waves with integer harmonics on both axes.
        rng = np.random.default_rng([int(seed) & 0xFFFFFFFF, 7121, int(stream), 2])
        min_wave = max(MIN_CELLS_PER_WAVE * float(cell_km), 1e-3)
        max_wave = max(min(float(width_km), float(height_km)) * 0.5, min_wave * 2.0)
        lo = min(WAVELENGTH_KM[0], max_wave * 0.4)
        hi = min(WAVELENGTH_KM[1], max_wave)
        if hi < min_wave:
            lo, hi = min_wave, min_wave * 3.0
        total = np.zeros(x.size, dtype=float)
        used = 0
        for _ in range(WAVES):
            wave = math.exp(float(rng.uniform(math.log(max(lo, min_wave)), math.log(max(hi, min_wave * 1.1)))))
            angle = float(rng.uniform(0.0, 2.0 * math.pi))
            phase = float(rng.uniform(0.0, 2.0 * math.pi))
            kx = round(width_km * math.cos(angle) / wave) * (2.0 * math.pi / max(width_km, 1.0))
            ky = round(height_km * math.sin(angle) / wave) * (2.0 * math.pi / max(height_km, 1.0))
            if kx == 0.0 and ky == 0.0:
                kx = 2.0 * math.pi / max(width_km, 1.0)
            total += np.cos(kx * x + ky * y + phase)
            used += 1
        normal = total / math.sqrt(max(used, 1) / 2.0)
        return _erf(normal / math.sqrt(2.0))
    if wraps_x:
        circ = max(float(width_km), 1.0)
        radius = circ / (2.0 * math.pi)
        theta = (2.0 * math.pi / circ) * x
        pts = np.column_stack((radius * np.cos(theta), radius * np.sin(theta), y))
    else:
        pts = np.column_stack((x, y, np.zeros_like(x)))
    # Scale wavelengths to the sheet's own cell size when finer than a globe's
    # 27-55 km cells (e.g. ringworld 5-10 km cells), keeping valley bends ~6-24 cells.
    target_lo = min(WAVELENGTH_KM[0], max(6.0 * float(cell_km), 20.0))
    shrink = WAVELENGTH_KM[0] / max(target_lo, 1e-6)
    field = wander_at(pts * shrink, float(cell_km) * shrink, int(seed), int(stream))
    return np.zeros(x.size, dtype=float) if field is None else np.asarray(field, dtype=float)


def planar_wander_field(grid, seed: int, stream: int = 0) -> np.ndarray:
    """Smooth valley-scale wander field on a ``PlanarGrid``, shape ``(h, w)``."""
    field = planar_wander_at(
        grid.x2d_km, grid.y2d_km, float(grid.width_km), float(grid.height_km),
        float(grid.cell_km), int(seed), int(stream),
        wraps_x=bool(getattr(grid, "wraps", False)),
        wraps_y=bool(getattr(grid, "wraps_y", False)),
    )
    return field.reshape(grid.h, grid.w)


def planar_flat_grain(grid, seed: int) -> np.ndarray:
    """Multi-octave meandering grain in (-1, 1) on a ``PlanarGrid``, flattened."""
    if getattr(grid, "wraps", False) and getattr(grid, "wraps_y", False):
        # Doubly periodic grain from two octave streams.
        a = planar_wander_at(grid.x2d_km, grid.y2d_km, float(grid.width_km), float(grid.height_km),
                             float(grid.cell_km) * 0.5, int(seed), 2, wraps_x=True, wraps_y=True)
        b = planar_wander_at(grid.x2d_km, grid.y2d_km, float(grid.width_km), float(grid.height_km),
                             float(grid.cell_km) * 2.0, int(seed), 3, wraps_x=True, wraps_y=True)
        return (0.45 * a + 0.55 * b)
    points = planar_points_km(grid)
    return flat_grain(points, float(grid.cell_km), int(seed))


def wander_flats(grid, heads, land, adjacent, distance, seed: int, down, flat_mask,
                 *, depth=None, waters=None, fixed=None, swing=None,
                 valley_width=None) -> np.ndarray:
    """Route flat-ground cells in ``flat_mask`` so rivers wander naturally across
    alluvial plains and filled basins instead of running as ruled parallel lines.

    Cells outside ``flat_mask`` (including all steep terrain) keep their exact
    receivers. Every re-routed edge strictly decreases cost-to-go (guaranteed
    acyclic) and never climbs ``heads``. Works identically on spherical ``Grid``
    and planar/ring/torus ``PlanarGrid`` instances.
    """
    down_in = np.asarray(down, dtype=np.int64).ravel()
    land_flat = np.asarray(land, dtype=bool).ravel()
    hollow = np.asarray(flat_mask, dtype=bool).ravel() & land_flat & (down_in >= 0)
    if fixed is not None:
        hollow &= ~np.asarray(fixed, dtype=bool).ravel()
    if not hollow.any():
        return down_in.copy()

    h, w = int(grid.h), int(grid.w)
    is_planar = not hasattr(grid, "xyz")
    cell_km = (float(grid.cell_km) if is_planar
               else float(getattr(grid, "dlat_km", math.pi * float(grid.radius_km) / h)))
    rows, cols = np.indices((h, w))
    dither = cell_dither(rows, cols, int(seed)).ravel()
    if is_planar:
        grain = planar_flat_grain(grid, int(seed))
        if swing is None:
            swing = planar_wander_field(grid, int(seed), 0).ravel()
    else:
        grain = _grid_flat_grain(grid, cell_km, int(seed))
        if swing is None:
            wf = wander_field(grid, int(seed), 0)
            swing = None if wf is None else wf.ravel()

    heads_2d = np.asarray(heads, dtype=float).reshape(h, w)
    if valley_width is None:
        wraps_x = bool(getattr(grid, "wraps", True)) if is_planar else True
        wraps_y = bool(getattr(grid, "wraps_y", False)) if is_planar else False
        valley_width = valley_width_field(heads_2d, land_flat.reshape(h, w), cell_km,
                                          wraps_x=wraps_x, wraps_y=wraps_y)
    strength = meander_intensity(np.zeros((h, w), dtype=float), valley_width,
                                 flat_mask=hollow.reshape(h, w)).ravel()
    depth_arr = (np.zeros(down_in.size, dtype=float) if depth is None
                 else np.asarray(depth, dtype=float).ravel())
    out = flat_courses(
        down_in, hollow, depth_arr, grain, dither, adjacent, distance,
        swing=swing, waters=waters, elevation=heads_2d.ravel(),
        meander_strength=strength, fixed=fixed,
    )
    return open_loops(out)


def swing_channels_planar(grid, elevation, land, adjacent, seed: int, down,
                          *, fixed=None, valley_width=None) -> np.ndarray:
    """Planar counterpart of :func:`swing_channels` for gentle, unconfined
    lowland slopes on flat, ring and torus sheets.

    Only acts where local slope is gentle (below ``MEANDER_SLOPE_MAX``) and the
    valley is wide enough to wander; steep slopes and narrow valleys keep their
    exact receivers. Every turned edge strictly descends ``elevation``.
    """
    down = np.asarray(down, dtype=np.int64).ravel()
    z2d = np.asarray(elevation, dtype=float)
    z = z2d.ravel()
    land_flat = np.asarray(land, dtype=bool).ravel()
    h, w = int(grid.h), int(grid.w)
    cell_km = float(grid.cell_km)
    cell_m = max(cell_km * 1000.0, 1.0)

    if valley_width is None:
        valley_width = valley_width_field(
            z2d, land_flat.reshape(h, w), cell_km,
            wraps_x=bool(getattr(grid, "wraps", False)),
            wraps_y=bool(getattr(grid, "wraps_y", False)),
        )
    valid = land_flat & (down >= 0)
    fall = np.where(valid, z - z[np.maximum(down, 0)], 0.0)
    # Approximate step length along current receiver.
    r0, c0 = np.divmod(np.arange(z.size), w)
    r1, c1 = np.divmod(np.maximum(down, 0), w)
    dr = np.abs(r1 - r0)
    dc = np.abs(c1 - c0)
    if getattr(grid, "wraps", False):
        dc = np.minimum(dc, w - dc)
    if getattr(grid, "wraps_y", False):
        dr = np.minimum(dr, h - dr)
    step_m = np.where((dr > 0) & (dc > 0), math.sqrt(2.0) * cell_m, cell_m)
    slope = np.where(valid, np.maximum(fall, 0.0) / step_m, 1.0)
    strength = meander_intensity(slope.reshape(h, w), valley_width).ravel()
    active = valid & (fall > 1e-6) & (strength > 0.05)
    if fixed is not None:
        active &= ~np.asarray(fixed, dtype=bool).ravel()
    if not active.any():
        return down.copy()

    swing_f = planar_wander_field(grid, int(seed), 0).ravel()
    choice_f = planar_wander_field(grid, int(seed), 1).ravel()
    de, dn = grid.gradient(z2d)
    de = de.ravel()
    dn = dn.ravel()
    # Downhill compass sector clockwise from north: north is -dn (y increases south
    # in row order, while grid.gradient gives d/dx east and d/dy north).
    # Compass order in adjacent: 0:N(-1,0), 1:NE(-1,1), 2:E(0,1), 3:SE(1,1),
    # 4:S(1,0), 5:SW(1,-1), 6:W(0,-1), 7:NW(-1,-1).
    bearing = np.arctan2(-de, -dn)
    sector = np.mod(bearing, 2.0 * math.pi) / (math.pi / 4.0)
    heading = sector + (SWING_SECTORS * (0.5 + 0.75 * strength)) * swing_f
    base = np.floor(heading)
    share = heading - base
    cells = np.arange(z.size)
    first = adjacent[base.astype(np.int64) % 8, cells]
    second = adjacent[(base.astype(np.int64) + 1) % 8, cells]
    take_second = (2.0 * share - 1.0) + choice_f > 0.0
    turned = np.where(take_second, second, first)
    other = np.where(take_second, first, second)
    turned = np.where(z[turned] < z, turned, other)

    # Check the neighbour sits near or below the local even slope plane.
    tr, tc = np.divmod(turned, w)
    dy_c = tr - r0
    dx_c = tc - c0
    if getattr(grid, "wraps", False):
        dx_c = np.where(dx_c > w // 2, dx_c - w, np.where(dx_c < -w // 2, dx_c + w, dx_c))
    if getattr(grid, "wraps_y", False):
        dy_c = np.where(dy_c > h // 2, dy_c - h, np.where(dy_c < -h // 2, dy_c + h, dy_c))
    # East step is +dx_c * cell_km, north step is -dy_c * cell_km.
    even = z + de * (dx_c * cell_km) + dn * (-dy_c * cell_km)
    rise_limit = SWING_RISE * (0.7 + 0.5 * strength)
    swing_ok = (active & (turned != down) & (turned != cells)
                & (z[turned] < z) & (z[turned] - even <= rise_limit * fall))
    return np.where(swing_ok, turned, down)
