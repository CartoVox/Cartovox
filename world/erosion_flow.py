"""Actual-ground contributing area for the production and preview erosion law.

This surface forest stops at true pits and the prescribed ocean boundary.
It supplies geometric catchment area, not lake spills, hydraulic discharge,
sediment transport or a duration for an erosion pass.
"""
import numpy as np

from .surface_flow import split_drainage

MODEL_VERSION = 1


def contributing_area(grid, elevation, land, *, source_mask=None):
    """Accumulate unsealed land area in km2 on real descending/flat edges.

    Ocean head is zero in the delivered terrain datum. Unsupported below-sea
    coastal land requires an explicit boundary model; never invent an uphill
    escape or silently fall back to the filled routing surface.
    """
    mask = np.asarray(land)
    sources = mask if source_mask is None else np.asarray(source_mask)
    if sources.shape != mask.shape or sources.dtype.kind != 'b' or np.any(sources & ~mask):
        raise ValueError('Erosion area sources must be boolean native land cells')
    flow = split_drainage(grid, elevation, mask)
    area = np.where(sources, grid.cell_area_km2, 0.)
    return flow.accumulate(area)
