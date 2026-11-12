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
                   flat_distance=None) -> np.ndarray:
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
    # The heading in the grid's own measure, as its eight neighbours lie
    # (north, north-east, east, ... an eighth of a circle apart in rows and
    # columns): the drop to each neighbour, not the drop per kilometre.
    # Toward the poles a cell's east-west side shrinks with the cosine of
    # the latitude while its north-south side does not, and a heading
    # measured on the ground (at 70 degrees east-north-east, say) was
    # bracketed as if the cells were square: the east neighbour, a few
    # kilometres off, won cell after cell and the channels ran along rows.
    dlon = np.broadcast_to(np.asarray(grid.dlon_km, dtype=float), heads.shape)
    sector = (np.mod(np.arctan2(-de * dlon, -dn * float(np.mean(grid.dlat_km))), 2 * np.pi)
              / (np.pi / 4)).ravel()
    heading = sector + SWING_SECTORS * swing_field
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
    # less the gradient times the step, east and north, on the ground.
    xyz = np.asarray(grid.xyz, dtype=float).reshape(-1, 3)
    lat = np.asarray(grid.lat2d, dtype=float).ravel()
    lon = np.asarray(grid.lon2d, dtype=float).ravel()
    east = np.column_stack((-np.sin(lon), np.cos(lon), np.zeros_like(lon)))
    north = np.column_stack((-np.sin(lat) * np.cos(lon), -np.sin(lat) * np.sin(lon),
                             np.cos(lat)))
    step = (xyz[turned] - xyz) * float(grid.radius_km)
    even = (height + de.ravel() * np.sum(step * east, axis=1)
            + dn.ravel() * np.sum(step * north, axis=1))
    fall = height - height[np.maximum(down, 0)]
    swing = (land & (down >= 0) & (turned != down) & (height[turned] < height)
             & (height[turned] - even <= SWING_RISE * fall))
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
                 swing=None, waters=None) -> np.ndarray:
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
    weight = np.exp(FLAT_GRAIN_COST * grain - FLAT_DEPTH_COST * share)
    # A step is open between two cells of one hollow that leave it at the
    # same place, and costs the mean of their weights over its length.
    near = adjacent[:8, members]
    open_step = (hollow[near] & (exit_of[near] == exit_of[members][None, :])
                 & (near != members[None, :]))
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
    fall = np.where(lower, (np.where(reached_all, left, 0.0)[None, :]
                            - np.where(lower, ahead, 0.0)) / distance[:8, members], 0.0)
    chance = fall ** FLAT_CHOICE_POWER
    if swing is not None:
        # The heading the falls point along, turned by the field.
        bearing = np.arange(8)[:, None] * (np.pi / 4.0)
        turn = SWING_SECTORS * (np.pi / 4.0) * np.asarray(swing, dtype=float).ravel()[members]
        heading = (np.arctan2((fall * np.sin(bearing)).sum(axis=0),
                              (fall * np.cos(bearing)).sum(axis=0)) + turn)
        chance = chance * np.exp(FLAT_SWING_PULL * np.cos(bearing - heading[None, :]))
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
