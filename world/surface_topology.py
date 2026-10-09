"""Reciprocal cell adjacency for surface-water graph algorithms.

The eight-direction field stencil is exact across an even-width half-turn.
At odd widths a polar row has two cells straddling its antipode. Complete the
reciprocal polar adjacency instead of treating floor(width/2) as an involution.
This graph may have nine neighbours; it is not a directional field interpolator.
"""
from __future__ import annotations

import numpy as np


def neighbours(grid) -> np.ndarray:
    """Flat indices, shape(degree, cells); unused slots repeat the source cell."""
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
    """Local D8 metric, with actual cell-centre arc lengths at odd poles."""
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
