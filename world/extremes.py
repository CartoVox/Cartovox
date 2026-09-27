"""Where a world's highest point and deepest point are.

A tester asked for "an easy way to locate the highest peak and deepest
depth". The world summary has carried both heights since the first atlas,
but never where they were, so the answer had to be found by eye on the
relief map.

The extreme is not always one cell. An imported heightmap clamps its
brightest pixels to one summit height, and a floor-limited ocean has
thousands of cells at the same depth (one saved world has 464 cells at its
maximum and 15,611 at its minimum). Picking the first of them in row order
would put the marker on a patch's top-left corner. Instead the tied cells
are grouped into patches, and the marker goes at the heart of the largest
patch: the cell furthest from its edge, as a label would be placed.
"""
from __future__ import annotations

import os
from typing import Any, Dict, List, Optional, Tuple

import numpy as np

#: Cells within this many metres of the extreme are the extreme.
TIE_M = 0.5


def _patches(cells: np.ndarray, width: int) -> List[np.ndarray]:
    """Eight-connected groups of (row, col) cells; longitude wraps."""
    remaining = {(int(r), int(c)) for r, c in cells}
    out: List[np.ndarray] = []
    while remaining:
        start = remaining.pop()
        stack, patch = [start], [start]
        while stack:
            r, c = stack.pop()
            for dr in (-1, 0, 1):
                for dc in (-1, 0, 1):
                    near = (r + dr, (c + dc) % width)
                    if near in remaining:
                        remaining.remove(near)
                        stack.append(near)
                        patch.append(near)
        out.append(np.array(sorted(patch), dtype=np.int64))
    # Largest first; equal sizes in row order, so the choice is stable.
    out.sort(key=lambda rows: (-len(rows), int(rows[0][0]), int(rows[0][1])))
    return out


def _heart(patch: np.ndarray, shape: Tuple[int, int]) -> Tuple[int, int]:
    if len(patch) == 1:
        return int(patch[0][0]), int(patch[0][1])
    from .labels import component_interior_points
    points = component_interior_points(patch, shape, n=1)
    if points:
        return int(points[0][0]), int(points[0][1])
    return int(patch[0][0]), int(patch[0][1])


def _latlon(row: int, col: int, shape: Tuple[int, int]) -> Tuple[float, float]:
    h, w = shape
    return 90.0 - (row + 0.5) * 180.0 / h, -180.0 + (col + 0.5) * 360.0 / w


def _extreme(elevation: np.ndarray, mask: np.ndarray, highest: bool) -> Optional[Dict[str, Any]]:
    if not mask.any():
        return None
    values = np.where(mask, elevation, -np.inf if highest else np.inf)
    value = float(values.max() if highest else values.min())
    if not np.isfinite(value):
        return None
    tied = mask & (np.abs(elevation - value) <= TIE_M)
    cells = np.argwhere(tied)
    patches = _patches(cells, elevation.shape[1])
    row, col = _heart(patches[0], elevation.shape)
    lat, lon = _latlon(row, col, elevation.shape)
    return {
        "elevation_m": round(value, 1),
        "row": row, "col": col,
        "lat": round(lat, 3), "lon": round(lon, 3),
        # How many cells share the extreme, and in how many separate patches.
        "tied_cells": int(len(cells)),
        "tied_patches": len(patches),
    }


def find_extremes(elevation: np.ndarray, land: Optional[np.ndarray] = None) -> Dict[str, Any]:
    """The highest land cell and the deepest sea cell of one saved grid."""
    elevation = np.asarray(elevation, dtype=np.float64)
    if land is None or np.shape(land) != elevation.shape:
        land = elevation > 0.0
    land = np.asarray(land, dtype=bool)
    finite = np.isfinite(elevation)
    return {
        "highest": _extreme(elevation, land & finite, True),
        "deepest": _extreme(elevation, ~land & finite, False),
    }


def world_extremes(world_dir: str) -> Dict[str, Any]:
    """Read the saved elevation and land mask and find both extremes."""
    path = os.path.join(world_dir, "world_data.npz")
    if not os.path.isfile(path):
        return {"highest": None, "deepest": None}
    with np.load(path, allow_pickle=False) as data:
        if "elevation" not in data.files or data["elevation"].ndim != 2:
            return {"highest": None, "deepest": None}
        elevation = data["elevation"]
        land = data["land"] if "land" in data.files else None
        return find_extremes(elevation, land)
