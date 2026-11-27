"""Refinement windows, deterministic seeds and coarse-cell conservation."""

from __future__ import annotations

import math
from typing import Any, Dict, Mapping

import numpy as np

from . import downscale as ds
from world.regional_refinement_settings import (
    FACTORS,
    MARGIN_CELLS,
    MAX_FINE_CELLS,
    POLAR_DETAIL_FROM,
    POLAR_DETAIL_ROUND,
)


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


def _extent(bounds, height: int, width: int, margin: int = MARGIN_CELLS):
    """Parent rows and columns a child map's window spans, margin included."""
    south, north, west, east = bounds
    rows = (north - south) / (180.0 / height) + 2 * margin + 1
    cols = (east - west) / (360.0 / width) + 2 * margin + 1
    return rows, cols


def factor_options(bounds, height: int, width: int, planet_radius_km: float,
                   margin: int = MARGIN_CELLS) -> list:
    """The factors this child map can be refined at, finest last.

    A factor is offered when its fine cells fit the budget as asked, so the
    choice an author makes is the refinement they get. Each comes with the
    size of its fine cells on the ground.
    """
    rows, cols = _extent(bounds, height, width, margin)
    cell_km = math.pi * float(planet_radius_km) / height
    return [{"factor": factor, "fine_cell_km": round(cell_km / factor, 2)}
            for factor in FACTORS if rows * cols * factor * factor <= MAX_FINE_CELLS]


def auto_factor(bounds, height: int, width: int, margin: int = MARGIN_CELLS) -> int:
    """The finest factor a child map fits: the smaller the map, the finer.

    On the Full grid a 900 km child map is refined 8x, one of 500 km or
    less 16x. One too large even for 2x is refused, as `fit_factor` does.
    """
    return fit_factor(bounds, FACTORS[-1], height, width, margin)


def fit_factor(bounds, factor: int, height: int, width: int,
               margin: int = MARGIN_CELLS) -> int:
    """The factor asked for, or the coarser one the cell budget allows.

    The budget holds at every factor: a child map too large even for the
    coarsest one is refused, rather than simulated at several times the
    memory the budget stands for.
    """
    factor = int(factor)
    if factor not in FACTORS:
        raise ValueError(f"Refinement must be one of {FACTORS}, not {factor!r}")
    rows, cols = _extent(bounds, height, width, margin)
    while factor > FACTORS[0] and rows * cols * factor * factor > MAX_FINE_CELLS:
        factor //= 2
    if rows * cols * factor * factor > MAX_FINE_CELLS:
        over = rows * cols * factor * factor / MAX_FINE_CELLS
        raise ValueError(
            f"This working map is too large to refine: even at {factor}x it would "
            f"hold {over:.1f} times the {MAX_FINE_CELLS:,} fine cells a refinement "
            f"may. Make it smaller (a smaller radius) and refine it again.")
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
        raise ValueError("This working map is too small to refine")
    if col1 - col0 > width:
        raise ValueError("This working map is wider than the world")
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


# ---------------------------------------------------------------------------
# Conservative resampling
# ---------------------------------------------------------------------------

def conserve(fine: np.ndarray, coarse: np.ndarray, factor: int, *,
             multiplicative: bool = False, iterations: int = 6,
             fixed: np.ndarray = None) -> np.ndarray:
    """Make every block of `fine` average to its `coarse` cell, smoothly.

    A per-block correction is exact but steps at every block edge, which a
    hillshade shows as a grid. Spreading the correction bilinearly is smooth
    but only nearly exact, so it is iterated (each pass removes most of what
    is left) and the last hair of residual is taken out per block.

    Cells marked `fixed` keep their values; the rest of each block carries
    the whole correction (additive only). A block with no free cell takes
    its last residual evenly over all its cells, so every block is exact.
    """
    if fixed is not None and np.any(fixed):
        return _conserve_free(fine, coarse, factor, ~np.asarray(fixed, dtype=bool), iterations)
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


def _conserve_free(fine, coarse, factor, free, iterations):
    out = np.asarray(fine, dtype=float).copy()
    coarse = np.asarray(coarse, dtype=float)
    share = ds._block_mean(free.astype(float), factor)
    scale = np.where(share > 0.0, 1.0 / np.maximum(share, 1e-9), 0.0)
    # Spread smoothly, a block's correction at most four times its own
    # (a block with few free cells would otherwise push the bilinear spread
    # far into its neighbours); the last, exact step makes up the rest.
    smooth = np.minimum(scale, 4.0)
    for _ in range(int(iterations)):
        residual = (coarse - ds._block_mean(out, factor)) * smooth
        out += np.where(free, ds._bilinear(residual, factor), 0.0)
    residual = (coarse - ds._block_mean(out, factor)) * scale
    out = out + np.where(free, ds._expand(residual, factor), 0.0)
    held = share <= 0.0
    if held.any():
        out = out + ds._expand(np.where(held, coarse - ds._block_mean(out, factor), 0.0), factor)
    return out


def conserve_within(fine: np.ndarray, coarse: np.ndarray, factor: int, low: np.ndarray,
                    high: np.ndarray, *, fixed: np.ndarray = None, loose=None,
                    passes: int = 2) -> np.ndarray:
    """`conserve`, with every cell kept between `low` and `high` (the coast
    guard's bounds), and every block still exact.

    The smooth passes are `conserve`'s, each clipped to the bounds; clipping
    moves the means again, so the last of each block's residual is taken out
    by the one shift of its free cells that, clipped, makes the block exact.
    A block with no free cell shifts all its cells, within their bounds. A
    block whose bounds cannot hold its mean is shifted within `loose`
    (looser bounds, as a pair) when given, and what is left still goes on its
    free cells regardless, so every block is exact. Where no bound binds,
    this is `conserve`."""
    def clip(values):
        return np.minimum(np.maximum(values, low), high)

    coarse = np.asarray(coarse, dtype=float)
    out = conserve(fine, coarse, factor, fixed=fixed)
    for done in range(int(passes) + 1):
        clipped = clip(out)
        if np.array_equal(clipped, out):
            return out
        out = clipped if done == passes else conserve(clipped, coarse, factor, fixed=fixed)
    rows, cols = coarse.shape

    def blocks(values):
        return np.broadcast_to(values, out.shape).reshape(rows, factor, cols, factor)

    free = np.ones(out.shape, dtype=bool) if fixed is None else ~np.asarray(fixed, dtype=bool)
    free = blocks(free) | ~blocks(free).any(axis=(1, 3), keepdims=True)
    z, target = blocks(out), coarse[:, None, :, None]
    lo, hi = blocks(low), blocks(high)
    shift = _bounded_shift(z, target, free, lo, hi)
    if loose is not None:
        mean = _clipped(z, shift, free, lo, hi).mean(axis=(1, 3), keepdims=True)
        off = np.abs(target - mean) > 1e-6
        if off.any():
            lo, hi = np.where(off, blocks(loose[0]), lo), np.where(off, blocks(loose[1]), hi)
            shift = np.where(off, _bounded_shift(z, target, free, lo, hi), shift)
    result = _clipped(z, shift, free, lo, hi)
    # The hair the bisection leaves, or what the bounds could not take, on
    # the free cells the bounds leave room in (all free cells if none have).
    residual = target - result.mean(axis=(1, 3), keepdims=True)
    room = free & (z + shift > lo) & (z + shift < hi)
    room = np.where(room.any(axis=(1, 3), keepdims=True), room, free)
    share = room.mean(axis=(1, 3), keepdims=True)
    result = result + np.where(room, residual / share, 0.0)
    return result.reshape(out.shape)


def _clipped(z, shift, free, lo, hi):
    return np.where(free, np.minimum(np.maximum(z + shift, lo), hi), z)


def _bounded_shift(z, target, free, lo, hi, steps: int = 60):
    """Per block, the shift of its free cells that, clipped to their bounds,
    brings its mean to `target`, by bisection (the clipped mean only grows
    with the shift); the nearest it can get where the bounds stop it."""
    residual = target - z.mean(axis=(1, 3), keepdims=True)
    span = (z.max(axis=(1, 3), keepdims=True) - z.min(axis=(1, 3), keepdims=True)
            + np.abs(residual) * z.shape[1] * z.shape[3] + 1.0)
    below, above = -span, span
    for _ in range(int(steps)):
        middle = 0.5 * (below + above)
        short = _clipped(z, middle, free, lo, hi).mean(axis=(1, 3), keepdims=True) < target
        below = np.where(short, middle, below)
        above = np.where(short, above, middle)
    return 0.5 * (below + above)


#: A cell on the wrong side of its bound (land the coast rules made sea, or
#: sea they made land) is put inside it by this share of how far out it
#: was, so such cells keep their differences rather than all sitting on
#: the bound.
WRONG_SIDE_SHARE = 0.25
#: The least room a detail is eased into, and the least typical room of a
#: block, metres.
ROOM_MIN_M = 0.05
#: A block whose movable cells that can take its correction freely (sea
#: cells to lower it, land cells to raise it) are fewer than this share of
#: its cells moves its fixed cells too (:func:`release_pinned`).
OPEN_SHARE_MIN = 0.25
#: How far above a sea floor's bound (:func:`conserve_by_room` ``floor``) a
#: cell starts to be eased toward it, metres: deeper ground nears the bound
#: but never reaches it (:func:`_above_floor`).
FLOOR_BAND_M = 150.0


def _sea_over_floor(block: np.ndarray, goal: np.ndarray, cells: np.ndarray, sea: np.ndarray,
                    floor: np.ndarray, others: np.ndarray):
    """Per block, how far above its floor's mean its ``sea`` cells' mean
    must lie for the block to keep its mean ``goal`` with every other cell
    at ``others`` (negative: below the floor, which it cannot keep), and
    how many sea cells it has."""
    count = goal.size

    def total(values):
        return np.bincount(block, weights=values, minlength=count + 1)[:count]

    n = total(sea.astype(float))
    need = (goal * cells - total(np.where(sea, 0.0, others))) / np.maximum(n, 1.0)
    return need - total(np.where(sea, floor, 0.0)) / np.maximum(n, 1.0), n


def release_pinned(z: np.ndarray, block: np.ndarray, goal: np.ndarray, low: np.ndarray,
                   high: np.ndarray, fixed: np.ndarray, floor: np.ndarray = None,
                   keep: np.ndarray = None) -> np.ndarray:
    """``fixed`` with the cells of every block it pins let go.

    A block's mean is put back on its movable cells, and the cells kept on
    one side of the shore only shrink toward it, so the correction to lower
    a block falls on its movable sea and the correction to raise one on its
    movable land. When the coast forms hold nearly all of a block's sea (a
    fjord in the next cell holds every sea cell round it), the one or two
    cells left to take the correction take the whole block's: a single cell
    tens of kilometres deep or high beside a shallow shore. Here a block
    whose freely moving cells are fewer than :data:`OPEN_SHARE_MIN` of it
    moves its fixed cells too, so the correction is shared over all of them,
    smoothly; held sea still stays sea, as every cell stays its side of the
    shore. A block with enough free cells, or none fixed, is untouched.
    With a sea ``floor`` (:func:`conserve_by_room`), so is a block whose
    free sea would have to sink below it, its fixed cells holding their
    heights, to keep the block's mean. ``keep`` cells (what the sea built:
    a barrier, spit or cay at its crest, a lagoon or inlet at its depth)
    are never let go: their heights are the form itself, and a released
    barrier took a block's rise to 90 m.

    ``z``, ``block``, ``low``, ``high``, ``fixed``, ``floor`` and ``keep``
    have one value per cell, as :func:`conserve_by_room` takes them
    (``block`` ``goal.size`` for a cell of none)."""
    shape = np.shape(fixed)
    fixed = np.asarray(fixed, dtype=bool).ravel()
    goal = np.asarray(goal, dtype=float).ravel()
    count = goal.size
    block = np.asarray(block, dtype=np.int64).ravel()
    z = np.asarray(z, dtype=float)
    lo = np.broadcast_to(np.asarray(low, dtype=float), z.shape).ravel()
    hi = np.broadcast_to(np.asarray(high, dtype=float), z.shape).ravel()
    z = z.ravel()
    cells = np.bincount(block, minlength=count + 1)[:count].astype(float)
    mean = np.bincount(block, weights=z, minlength=count + 1)[:count] / np.maximum(cells, 1.0)
    lower = np.r_[goal < mean, False][block]
    raise_ = np.r_[goal > mean, False][block]
    # The cells a correction moves away from their bound, as far as it goes.
    open_ = (lower & ~np.isfinite(lo)) | (raise_ & ~np.isfinite(hi))

    def share(cells_of):
        return np.bincount(block, weights=cells_of.astype(float),
                           minlength=count + 1)[:count] / np.maximum(cells, 1.0)

    pinned = (share(open_ & ~fixed) < OPEN_SHARE_MIN) & (share(fixed) > 0.0)
    if floor is not None:
        floor = np.broadcast_to(np.asarray(floor, dtype=float), shape).ravel()
        sea = ~fixed & ~np.isfinite(lo) & np.isfinite(floor)
        others = np.where(fixed, z, np.where(np.isfinite(lo), lo, 0.0))
        over, seas = _sea_over_floor(block, goal, cells, sea, floor, others)
        pinned |= (seas > 0) & (over < 0.0) & (goal < mean) & (share(fixed) > 0.0)
    let_go = np.r_[pinned, False][block]
    if keep is not None:
        let_go &= ~np.broadcast_to(np.asarray(keep, dtype=bool), shape).ravel()
    return (fixed & ~let_go).reshape(shape)


def _room_after(room, t, scale, with_rate=True):
    """A cell's room after a correction ``t`` away from its bound (negative:
    toward it), and its rate of change (None without ``with_rate``):
    ``room * exp(t / scale)`` toward the bound, where ``scale`` is its
    block's typical room, so the block's cells shrink toward the bound
    together, keeping their pattern, and none reaches it; ``room + t`` away
    from it, as ``conserve`` moves every cell."""
    toward = t < 0.0
    shrink = np.exp(np.minimum(t, 0.0) / scale)
    return (np.where(toward, room * shrink, room + t),
            np.where(toward, room / scale * shrink, 1.0) if with_rate else None)


def _above_floor(height):
    """A height above a floor (negative: below it) eased so it never
    reaches it, and its rate of change: as it is from :data:`FLOOR_BAND_M`
    up, and below that ``band * exp((height - band) / band)``, which runs on
    from it smoothly and only nears zero."""
    band = FLOOR_BAND_M
    eased = np.exp((np.minimum(height, band) - band) / band)
    near = height < band
    return np.where(near, band * eased, height), np.where(near, eased, 1.0)


def conserve_by_room(z: np.ndarray, block: np.ndarray, goal: np.ndarray, low: np.ndarray,
                     high: np.ndarray, spread, *, free: np.ndarray = None,
                     iterations: int = 6, taper: np.ndarray = None,
                     floor: np.ndarray = None) -> np.ndarray:
    """Every block's mean put back to ``goal`` with no cell pressed onto its
    bound: ``conserve_within`` without its clipping.

    Clipping a smooth correction to the coast's bounds sets every cell it
    stops to the same height. A block of land or sea at its bound is then
    flat, and the finer step under it can only be flat too, so the step's
    cell outlines show as flat squares on low coasts and shallow seas. Here
    each cell is moved by one smooth correction, as ``conserve`` moves it,
    except that a cell kept above ``low`` (land) or below ``high`` (sea)
    and pressed toward that bound has its room scaled down with the rest of
    its block's (:func:`_room_after`): none reaches its bound, and the
    block keeps its pattern. A cell found on the wrong side of its bound is first put
    inside it by :data:`WRONG_SIDE_SHARE` of its distance out.

    ``z``, ``block``, ``low``, ``high`` and ``free`` have one value per fine
    cell; ``block`` numbers each cell's block, ``goal.size`` for a cell of
    none (left as it is). ``spread(values)`` gives each fine cell a smooth
    reading of one value per block (bilinear between block centres), so the
    correction has no block outlines; the last of it is taken out per block
    exactly, by bisection, as ``conserve_within`` does. What no correction
    can reach goes on the block's free cells regardless, so every block is
    exact. ``free`` cells move; the rest keep their heights. ``taper`` (one
    value per fine cell, 0 to 1) scales each smooth pass, so a correction can
    fade out where it meets cells that do not move. ``floor`` (one value
    per fine cell) is the deepest the sea may go: a free cell not kept above
    ``low`` that a correction, or the ground it was given, takes within
    :data:`FLOOR_BAND_M` of it is eased toward it and never reaches it
    (:func:`_above_floor`); every cell further above it moves as it would
    without one.
    """
    shape = np.shape(z)
    goal = np.asarray(goal, dtype=float).ravel()
    count = goal.size
    block = np.asarray(block, dtype=np.int64).ravel()
    start = np.asarray(z, dtype=float).ravel().copy()
    lo = np.broadcast_to(np.asarray(low, dtype=float), shape).ravel()
    hi = np.broadcast_to(np.asarray(high, dtype=float), shape).ravel()
    free = (np.ones(start.size, dtype=bool) if free is None
            else np.asarray(free, dtype=bool).ravel().copy())
    free &= block < count
    below = free & np.isfinite(lo)
    above = free & np.isfinite(hi) & ~below
    plain = free & ~below & ~above
    start = np.where(below & (start < lo), lo + (lo - start) * WRONG_SIDE_SHARE, start)
    start = np.where(above & (start > hi), hi - (start - hi) * WRONG_SIDE_SHARE, start)
    room = np.where(below, start - lo, np.where(above, hi - start, 0.0))
    # Land is pressed toward its bound by a negative correction, sea by a
    # positive one.
    side = np.where(below, 1.0, np.where(above, -1.0, 0.0))
    bound = np.where(below, lo, np.where(above, hi, 0.0))
    cells = np.bincount(block, minlength=count + 1)[:count].astype(float)
    present = cells > 0
    # Each block's typical room, read smoothly between blocks.
    bounded = (below | above).astype(float)
    counted = np.bincount(block, weights=bounded, minlength=count + 1)[:count]
    typical = np.bincount(block, weights=room * bounded, minlength=count + 1)[:count] \
        / np.maximum(counted, 1.0)
    typical = np.maximum(np.where(counted > 0, typical, 1.0), ROOM_MIN_M)
    scale = np.maximum(np.asarray(spread(typical), dtype=float).ravel(), ROOM_MIN_M)

    floored = None
    if floor is not None:
        floor = np.broadcast_to(np.asarray(floor, dtype=float), shape).ravel()
        floored = free & ~below & np.isfinite(floor)
        if not floored.any():
            floored = None
    if floored is not None:
        # A block whose sea cannot keep its mean above the floor (a coastal
        # cell nearly half land, its sea twice its depth) has its floor
        # lowered under the depth it needs, by more the further short it
        # was (up to twice :data:`FLOOR_BAND_M`), so its sea keeps some of
        # its pattern. A block with a free cell bound by nothing below, or
        # able to keep its mean above the floor, keeps its floor.
        unbounded = np.bincount(block, weights=(free & ~below & ~floored).astype(float),
                                minlength=count + 1)[:count]
        over, seas = _sea_over_floor(block, goal, cells, floored, floor,
                                     np.where(~free, start, np.where(below, lo, 0.0)))
        spare = 2.0 * FLOOR_BAND_M
        short = present & (seas > 0) & (unbounded == 0) & (over < 0.0)
        drop = np.where(short, spare * (1.0 - np.exp(np.minimum(over, 0.0) / spare)) - over,
                        0.0)
        floor = floor - np.r_[drop, 0.0][block]

    def cells_of(at):
        # What a correction reads of the cells ``at``, taken out once: the
        # exact step reads the same cells sixty times.
        return {"room": room[at], "side": side[at], "scale": scale[at], "plain": plain[at],
                "start": start[at], "bound": bound[at], "free": free[at], "block": block[at],
                "floored": None if floored is None else floored[at],
                "floor": None if floored is None else floor[at]}

    every = cells_of(slice(None))

    def moved_by(t, c, with_gain=True):
        # A value alone does not need the rate.
        moved, gain = _room_after(c["room"], c["side"] * t, c["scale"], with_gain)
        out = np.where(c["plain"], c["start"] + t, c["bound"] + c["side"] * moved)
        if with_gain:
            gain = np.where(c["plain"], 1.0, np.where(c["side"] != 0.0, gain, 0.0))
        if c["floored"] is not None:
            # The sea eased toward its floor, never past it.
            over, ease = _above_floor(out - c["floor"])
            out = np.where(c["floored"], c["floor"] + over, out)
            if with_gain:
                gain = np.where(c["floored"], gain * ease, gain)
        return out, gain

    def value(t, c=every):
        return np.where(c["free"], moved_by(t, c, with_gain=False)[0], c["start"])

    def rate(t, c=every):
        return np.where(c["free"], moved_by(t, c)[1], 0.0)

    def mean(values, c=every):
        return np.bincount(c["block"], weights=values, minlength=count + 1)[:count] \
            / np.maximum(cells, 1.0)

    # The compiled passes (world/tile_kernel.py) are ``mean(value(t))``
    # cell for cell, NumPy's own exponentials between them; without the
    # library, or for cells they refuse, NumPy computes it.
    from . import tile_kernel
    compiled = tile_kernel.RoomCells.take(every, count, cells, FLOOR_BAND_M)

    def mean_value(t, c=every, rooms=compiled, base=None):
        held = None if rooms is None else rooms.mean(t, base)
        if held is not None:
            return held
        return mean(value(t if base is None else t + base[c["block"]], c), c)

    # The smooth passes spread each block's residual as ``conserve`` does;
    # a block whose cells are pressed toward their bounds moves less than
    # its residual and is finished by the exact step.
    t = np.zeros(start.size)
    for _ in range(int(iterations)):
        residual = np.where(present, goal - mean_value(t), 0.0)
        step = np.asarray(spread(residual), dtype=float).ravel()
        if taper is not None:
            step = step * np.asarray(taper, dtype=float).ravel()
        t = t + np.where(free, step, 0.0)
    result = value(t)
    # The exact step: each block still off its goal gets the one further
    # correction that brings its mean there, by bisection (the mean only
    # grows with it).
    residual = np.where(present, goal - mean(result), 0.0)
    off = present & (np.abs(residual) > 1e-9 * (1.0 + np.abs(goal)))
    at = np.flatnonzero(np.r_[off, False][block])
    if at.size:
        t_at = t[at]
        some = cells_of(at)
        slope = mean(rate(t_at, some), some)
        widest = np.zeros(count + 1)
        np.maximum.at(widest, some["block"],
                      np.where(some["free"], some["room"] + np.abs(t_at), 0.0))
        np.maximum.at(widest, some["block"], np.where(some["free"], some["scale"], 0.0))
        span = np.minimum(4.0 * np.abs(residual) / np.maximum(slope, 1e-6)
                          + 60.0 * widest[:count] + 1.0, 1e12)
        lower, upper = -span, span
        owner = some["block"]
        rooms = tile_kernel.RoomCells.take(some, count, cells, FLOOR_BAND_M)
        for _ in range(60):
            middle = 0.5 * (lower + upper)
            short = mean_value(t_at, some, rooms, middle) < goal
            lower = np.where(short, middle, lower)
            upper = np.where(short, upper, middle)
        result[at] = value(t_at + (0.5 * (lower + upper))[owner], some)
        # What no correction could reach goes on the free cells regardless.
        left = np.where(off, goal - mean(result[at], some), 0.0)
        share = mean(some["free"].astype(float), some)
        extra = np.where(share > 0.0, left / np.maximum(share, 1e-9), 0.0)
        result[at] = result[at] + np.where(some["free"], extra[owner], 0.0)
    both = below & np.isfinite(hi)
    result = np.where(both, np.minimum(result, hi), result)
    return result.reshape(shape)


def conserve_within_room(fine: np.ndarray, coarse: np.ndarray, factor: int, low: np.ndarray,
                         high: np.ndarray, *, fixed: np.ndarray = None, loose=None,
                         iterations: int = 6, floor: np.ndarray = None) -> np.ndarray:
    """:func:`conserve_within`'s blocks of ``factor`` by ``factor`` cells,
    kept by :func:`conserve_by_room` (above ``floor``, when given). A block
    with no free cell moves all its cells. (``loose`` is not needed: no cell
    is clipped, and what the bounds cannot hold goes on the block's cells
    regardless.)"""
    coarse = np.asarray(coarse, dtype=float)
    rows, cols = coarse.shape
    height, width = np.shape(fine)
    block = ((np.arange(height)[:, None] // factor) * cols
             + (np.arange(width)[None, :] // factor))
    free = np.ones((height, width), dtype=bool) if fixed is None \
        else ~np.asarray(fixed, dtype=bool)
    some = np.bincount(block.ravel(), weights=free.ravel().astype(float),
                       minlength=rows * cols) > 0
    free = free | ~some[block]

    def spread(values):
        return ds._bilinear(np.asarray(values, dtype=float).reshape(rows, cols), factor)

    return conserve_by_room(fine, block, coarse.ravel(), low, high, spread, free=free,
                            iterations=iterations, floor=floor)


def _neighbourhood(field: np.ndarray, reducer) -> np.ndarray:
    """3 x 3 reduction with the window's edges repeated outward."""
    padded = np.pad(field, 1, mode="edge")
    height, width = field.shape
    stack = [padded[1 + dy:1 + dy + height, 1 + dx:1 + dx + width]
             for dy in (-1, 0, 1) for dx in (-1, 0, 1)]
    return reducer(np.stack(stack), axis=0)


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


def fine_cell_area_km2(window, dy_km: float, dx_km: np.ndarray, lat: np.ndarray) -> np.ndarray:
    """Each fine row's cell area. The east-west step is held above a fiftieth
    of a cell's height for the slopes (`_grid_geometry`), but the cells round
    a pole converge: there the area takes the true width, so the polar row
    gathers no more ground than its parent cells hold. Elsewhere it is
    ``dy_km * dx_km``, to the bit."""
    true_dx = dy_km * (window["dlon"] / window["dlat"]) * np.cos(np.deg2rad(lat))
    return dy_km * np.where(dx_km > dy_km * 0.02, dx_km, true_dx)


def ground_spread(dy_km: float, dx_km: np.ndarray) -> np.ndarray:
    """Per fine row, how far apart east-west generated features are drawn.

    1 wherever a fine cell is at least POLAR_DETAIL_FROM as wide as it is
    tall: there the detail is drawn cell by cell, as it always was.
    Poleward, the share of a noise column one fine cell east reads, chosen
    so a feature's shape on the ground runs on from the 2:1 it has there to
    round at POLAR_DETAIL_ROUND, and stays round to the pole.
    """
    aspect = np.asarray(dx_km, dtype=float) / float(dy_km)
    towards = np.clip((POLAR_DETAIL_FROM - aspect) / (POLAR_DETAIL_FROM - POLAR_DETAIL_ROUND),
                      0.0, 1.0)
    shape_on_ground = POLAR_DETAIL_FROM + (1.0 - POLAR_DETAIL_FROM) * towards
    return np.where(aspect >= POLAR_DETAIL_FROM, 1.0, aspect / shape_on_ground)


def on_ground(noise: np.ndarray, spread: np.ndarray) -> np.ndarray:
    """Generated noise laid out on the ground near the poles (see ground_spread).

    Each fine row reads the noise across the window's middle at its own
    spacing, by linear interpolation. Away from the poles every spacing is
    one and the noise is returned as it was drawn.
    """
    spread = np.asarray(spread, dtype=float)
    if np.all(spread >= 1.0):
        return noise
    columns = np.arange(noise.shape[1], dtype=float)
    middle = (noise.shape[1] - 1) / 2.0
    out = np.empty_like(noise)
    for row in range(noise.shape[0]):
        out[row] = np.interp(middle + (columns - middle) * spread[row], columns, noise[row])
    return out
