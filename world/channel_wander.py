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
           tuple(WAVELENGTH_KM), int(WAVES), float(MIN_CELLS_PER_WAVE))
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
    sector = (np.mod(np.arctan2(-de, -dn), 2 * np.pi) / (np.pi / 4)).ravel()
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
