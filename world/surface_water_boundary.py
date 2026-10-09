"""Prescribed ocean head for the fixed-land reference surface-water solver."""
from __future__ import annotations

import numpy as np

from .surface_topology import neighbours


class OceanBoundaryError(ValueError):
    """Terrain/mask cannot support the prescribed ocean without inundation."""

    def __init__(self, reason, cells):
        self.reason = reason
        self.cells = tuple(int(cell) for cell in cells)
        super().__init__(f'{reason}: {len(self.cells)} cells; first {self.cells[:8]}')


def surface_heads(grid, elevation, land, ocean_level_m=0.):
    """Return land ground/ocean water heads without changing supplied terrain.

    An enclosed below-sea basin is allowed. A below-sea cell adjoining ocean
    would flood under this prescribed head; the fixed-land reference cannot
    preserve it without an explicit barrier/pumping or inundation model.
    """
    z = np.asarray(elevation, dtype=float)
    mask = np.asarray(land)
    if (z.shape != (grid.h, grid.w) or mask.shape != z.shape
            or mask.dtype != bool or not z.size or not np.isfinite(z).all()):
        raise ValueError('Ocean boundary requires finite terrain and boolean land on one grid')
    if (isinstance(ocean_level_m, (bool, np.bool_))
            or np.ndim(ocean_level_m) != 0):
        raise ValueError('Ocean level must be a finite scalar in the terrain datum')
    try:
        level = float(ocean_level_m)
    except (TypeError, ValueError) as error:
        raise ValueError('Ocean level must be a finite scalar in the terrain datum') from error
    if not np.isfinite(level):
        raise ValueError('Ocean level must be a finite scalar in the terrain datum')
    above = np.flatnonzero(~mask.ravel() & (z.ravel() > level))
    if above.size:
        raise OceanBoundaryError('Ocean ground exceeds the prescribed water surface', above)
    below = mask.ravel() & (z.ravel() < level)
    if below.any() and (~mask).any():
        adjacent = neighbours(grid)
        exposed = np.flatnonzero(below & (~mask.ravel()[adjacent]).any(axis=0))
        if exposed.size:
            raise OceanBoundaryError('Below-sea coastal land requires inundation or an explicit barrier', exposed)
    heads = np.where(mask, z, level)
    heads.setflags(write=False)
    return heads
