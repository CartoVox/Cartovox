"""Topographic prominence of every summit on a saved elevation grid.

A summit's prominence is how far it stands above the highest col that links
it to higher ground: climb down from the top by the gentlest way and the
lowest point you must pass before the land rises above the summit again is
its key col. A summit with no higher ground on its landmass is prominent by
its whole height above the sea.

Read by one sweep from the highest land cell down (the "flooding" form of
the key-col algorithm). Every cell joins the islands of land already swept
around it; a cell with no swept neighbour is a new summit; a cell that joins
two islands is the key col of the lower island's summit, whose prominence is
its height above that col. Land is joined through its eight neighbours,
longitude wraps across the map's seam and the poles are edges. The sea is
the floor: a col below sea level counts at sea level, so a summit never
stands taller above its col than above the sea.

On a 1440 x 720 world (about 300,000 land cells) the sweep takes about half
a second in plain Python; nothing is saved, the facts reader caches it.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import List, Optional

import numpy as np


@dataclass(frozen=True)
class Summit:
    """One summit: flat cell indexes into the grid, heights in metres."""
    cell: int
    height_m: float
    prominence_m: float
    col_cell: Optional[int]      # None for a landmass's highest summit
    col_m: Optional[float]
    parent_cell: Optional[int]   # the higher summit across the key col


_NEIGHBOURS = ((-1, -1), (-1, 0), (-1, 1), (0, -1), (0, 1), (1, -1), (1, 0), (1, 1))


def summits(elevation: np.ndarray, land: np.ndarray) -> List[Summit]:
    """Every summit of the land, with its prominence, highest first.

    ``elevation`` is metres above the sea, ``land`` a boolean grid of the
    same shape (lakes are land). Ties are broken by cell order, so the
    result is the same for the same grid.
    """
    elevation = np.asarray(elevation, dtype=np.float64)
    land = np.asarray(land, dtype=bool)
    if elevation.shape != land.shape or elevation.ndim != 2:
        raise ValueError("elevation and land must be grids of the same shape")
    height, width = elevation.shape
    flat = elevation.ravel()
    cells = np.flatnonzero(land.ravel() & np.isfinite(flat))
    if not cells.size:
        return []
    order = cells[np.argsort(-flat[cells], kind="stable")].tolist()
    heights = flat.tolist()
    # parent[c] is -1 for a cell not yet swept; a root points at itself.
    parent = [-1] * (height * width)
    top = {}          # root -> its island's summit cell
    found: List[Summit] = []
    for cell in order:
        row, col = divmod(cell, width)
        roots: List[int] = []
        for d_row, d_col in _NEIGHBOURS:
            near_row = row + d_row
            if near_row < 0 or near_row >= height:
                continue
            node = parent[near_row * width + (col + d_col) % width]
            if node < 0:
                continue
            while parent[node] != node:
                parent[node] = parent[parent[node]]
                node = parent[node]
            if node not in roots:
                roots.append(node)
        if not roots:
            parent[cell] = cell
            top[cell] = cell
            continue
        if len(roots) == 1:
            parent[cell] = roots[0]
            continue
        # A col: every island but the one with the highest summit ends here.
        keep = max(roots, key=lambda root: (heights[top[root]], -top[root]))
        col_m = max(heights[cell], 0.0)
        for root in roots:
            if root == keep:
                continue
            peak = top.pop(root)
            found.append(Summit(peak, heights[peak], max(0.0, heights[peak] - col_m),
                                cell, heights[cell], top[keep]))
            parent[root] = keep
        parent[cell] = keep
    for root, peak in top.items():
        found.append(Summit(peak, heights[peak], max(0.0, heights[peak]), None, None, None))
    found.sort(key=lambda item: (-item.height_m, item.cell))
    return found
