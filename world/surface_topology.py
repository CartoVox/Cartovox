"""Reciprocal cell adjacency for surface-water graph algorithms.

The eight-direction field stencil is exact across an even-width half-turn.
At odd widths a polar row has two cells straddling its antipode. Complete the
reciprocal polar adjacency instead of treating floor(width/2) as an involution.
This graph may have nine neighbours; it is not a directional field interpolator.
"""
from __future__ import annotations

import threading
import weakref

import numpy as np

# The adjacency and its step lengths depend on the grid alone, and a build
# asks for them some ninety times. Each grid keeps its own, read-only, for
# as long as it lives; nothing is added to the grid itself, so what a
# checkpoint pickles of it is unchanged.
_HELD: "weakref.WeakKeyDictionary" = weakref.WeakKeyDictionary()
_HELD_LOCK = threading.Lock()


def _held(grid):
    try:
        with _HELD_LOCK:
            return _HELD.setdefault(grid, {})
    except TypeError:  # not weakly referenceable: worked out every time
        return None


def _kept(array: np.ndarray) -> np.ndarray:
    array.setflags(write=False)
    return array


def neighbours(grid) -> np.ndarray:
    """Flat indices, shape(degree, cells); unused slots repeat the source cell.

    Read-only: the grid's own copy, the same for every caller.
    """
    held = _held(grid)
    found = held.get("neighbours") if held is not None else None
    if found is None:
        found = _kept(_neighbours(grid))
        if held is not None:
            held["neighbours"] = found
    return found


def _neighbours(grid) -> np.ndarray:
    indices = np.arange(grid.h * grid.w, dtype=np.int64).reshape(grid.h, grid.w)
    adjacent = grid.neighbors8(indices).reshape(8, -1)
    if grid.w % 2 == 0:
        return adjacent
    extra = indices.copy()
    # The old polar offsets are {-half-1,-half,-half+1}; for odd width
    # {-half+1}'s reverse is the fourth distinct offset +(half-1).
    for row in {0, grid.h - 1}:
        extra[row] = np.roll(indices[row], -(grid.w // 2 - 1))
    return np.vstack((adjacent, extra.ravel()))


def step_lengths_m(grid, adjacent) -> np.ndarray:
    """Local D8 metric, with actual cell-centre arc lengths at odd poles.

    Read-only. The eight directions' lengths are the grid's alone; with a
    ninth row they are kept only for the grid's own :func:`neighbours`.
    """
    held = _held(grid)
    if held is None:
        return _step_lengths_m(grid, adjacent)
    key = "steps8" if len(adjacent) == 8 else "steps"
    if key == "steps" and adjacent is not held.get("neighbours"):
        return _step_lengths_m(grid, adjacent)
    found = held.get(key)
    if found is None:
        found = _kept(_step_lengths_m(grid, adjacent))
        held[key] = found
    return found


def _step_lengths_m(grid, adjacent) -> np.ndarray:
    dx = np.array([0, 1, 1, 1, 0, -1, -1, -1])[:, None]
    dy = np.array([-1, -1, 0, 1, 1, 1, 0, -1])[:, None]
    distance = np.hypot(dx * grid.dlon_km.ravel(), dy * grid.dlat_km) * 1000.
    if len(adjacent) == 8:
        return distance
    distance = np.vstack((distance, np.ones(grid.h * grid.w)))
    cells = np.unique(np.r_[np.arange(grid.w),
                           np.arange((grid.h - 1) * grid.w, grid.h * grid.w)])
    vectors = grid.xyz.reshape(-1, 3)
    # atan2(cross,dot) remains stable when cells nearly coincide. The graph
    # duplicates source cells only as inactive padding; slope excludes them.
    starts = vectors[cells][None, ...]
    ends = vectors[adjacent[:, cells]]
    angle = np.arctan2(np.linalg.norm(np.cross(starts, ends), axis=2),
                       np.sum(starts * ends, axis=2))
    distance[:, cells] = angle * grid.radius_km * 1000.
    return distance


#: The eight neighbours' offsets (columns east, rows south), in the order of
#: ``Grid.neighbors8``: N, NE, E, SE, S, SW, W, NW, clockwise from north.
_DX = np.array([0, 1, 1, 1, 0, -1, -1, -1])
_DY = np.array([-1, -1, 0, 1, 1, 1, 0, -1])


def heading_sectors(grid, de, dn) -> np.ndarray:
    """The downhill heading of every cell as a fractional neighbour index.

    ``de``, ``dn`` are the slope east and north per km (``grid.gradient``).
    The integer part names the neighbour (0 north, 1 north-east, ... 7
    north-west) just counter-clockwise of the heading, the fraction how far
    the heading lies toward the next one, by angle on the ground.

    The pair is found in the grid's own cells, where the neighbours do lie
    an eighth of a circle apart: a direction of (east, north) km on the
    ground is (east / cell width, north / cell height) cells. The fraction
    is measured between the two neighbours' true bearings, which toward the
    poles are far from 45 degrees apart (at 80 degrees the north-east
    neighbour lies 10 degrees east of north). GR4, 10 Dec 2026: before it
    the ground heading was bracketed as if the cells were square.
    """
    de = np.asarray(de, dtype=float)
    dn = np.asarray(dn, dtype=float)
    if de.shape == dn.shape and de.size >= 2048:
        from . import hydro_kernel
        compiled = hydro_kernel.headings(de, dn, grid.dlon_km, grid.dlat_km)
        if compiled is not None:
            return compiled
    dlon = np.broadcast_to(np.asarray(grid.dlon_km, dtype=float), de.shape)
    dlat = np.broadcast_to(np.asarray(grid.dlat_km, dtype=float), de.shape)
    two_pi = 2.0 * np.pi
    cell = np.mod(np.arctan2(-de / dlon, -dn / dlat), two_pi) / (np.pi / 4.0)
    first = np.floor(cell).astype(np.int64) % 8
    second = (first + 1) % 8
    ground = np.arctan2(-de, -dn)
    start = np.arctan2(_DX[first] * dlon, -_DY[first] * dlat)
    end = np.arctan2(_DX[second] * dlon, -_DY[second] * dlat)
    span = np.mod(end - start, two_pi)
    past = np.mod(ground - start, two_pi)
    fraction = np.clip(past / np.maximum(span, 1e-12), 0.0, 1.0)
    return first + fraction
