"""Finite stencils and upstream sums on a signed, previously settled world.

A missing reading always means "run the normal solver". The effective dirty
set comes from comparing the solver inputs, not the radius of a brush.
"""
from __future__ import annotations

import numpy as np

from .local_crop import Crop, MAX_SHARE
from .sphere import Grid


# At most 16 MiB extra in a point before compression, including Full.
MAX_CELLS = 1024 * 1024


def retain(terrain):
    """Keep working precision only in terrain.ckpt, before publication rounds it.

    Float32 drainage at an unchanged tributary is not sufficient to reconstruct
    a float64 confluence. Similarly, slope feeds permeability before rounding.
    Frozen copies bypass the checkpoint's in-place rounding of live fields.
    """
    if np.size(terrain.elev) > MAX_CELLS:
        return None
    hyd = terrain.hyd
    slope = getattr(hyd, "max_slope", None)
    area = getattr(hyd, "drainage_km2", None)
    if any(np.shape(a) != np.shape(terrain.elev) for a in (slope, area)):
        return None
    if not np.array_equal(terrain.elev, np.asarray(terrain.elev, dtype=np.float32)):
        return None
    readings = (slope.copy(), area.copy())
    for a in readings:
        a.flags.writeable = False
    return readings


def descent(grid, elevation, previous, slope):
    """D8 reads one neighbour. Read two extra rings, write back only one."""
    from .terrain_metrics import maximum_descent

    moved = elevation != previous
    if not moved.any():
        return slope.copy()
    # The opposite meridian participates in the polar stencil. A narrow
    # crop touching it would put that meridian in the wrong column.
    if type(grid) is not Grid or moved[:2].any() or moved[-2:].any():
        return maximum_descent(grid, elevation)
    crop = Crop.around(grid, moved, halo=2)
    if crop is None:
        return maximum_descent(grid, elevation)
    updated = maximum_descent(crop.grid, crop.cut(elevation))
    core = slice(1, -1)
    columns = slice(None) if crop.grid.w == grid.w else core
    result = slope.copy()
    result[crop.row0 + 1:crop.row1 - 1, crop.cols[columns]] = updated[core, columns]
    return result


class SavedDrainage:
    """Raw catchment areas for forest_drainage on unchanged native cell areas.

    Only one receiver per cell. No split discharge, lake budgets or rain
    are inferred here. The caller resolves the new forest and reapplies the
    new lakes afterwards.
    """

    def __init__(self, grid, saved, fallback):
        self.down = np.asarray(saved.hyd.channel_downstream).ravel()
        self.lakes = np.asarray(saved.hyd.lake_id).ravel() >= 0
        self.area = saved.water_readings[1].ravel()
        self.sources = np.where(saved.land, grid.cell_area_km2, 0.).ravel()
        self.fallback = fallback

    def accumulate(self, down, sources):
        # A moving coast changes the routing boundary and source areas.
        if not np.array_equal(sources, self.sources) or self.down.shape != down.shape:
            return self.fallback.accumulate(down, sources)
        # Where a channel turns, its former and new receivers must both
        # start over. Follow the new forest from those seeds. Any further
        # old/new divergence is itself a seed.
        turned = self.down != down
        targets = np.concatenate((self.down[turned], down[turned]))
        frontier = np.unique(targets[targets >= 0])
        changed = np.zeros(down.shape, dtype=bool)
        while frontier.size:
            changed[frontier] = True
            targets = down[frontier]
            frontier = targets[(targets >= 0) & ~changed[targets]]
        # The saved lake cells carry pool totals. Reconstruct their raw
        # cell totals even for unchanged lakes to avoid counting them twice.
        changed |= self.lakes
        if changed.sum() > MAX_SHARE * changed.size:
            return self.fallback.accumulate(down, sources)
        result = self.area.copy()
        if changed.any():
            from .surface_flow import forest_layers
            result[changed] = sources[changed]
            passes = (down >= 0) & changed[down]
            for layer in forest_layers(down):
                cells = layer[passes[layer]]
                if cells.size:
                    np.add.at(result, down[cells], result[cells])
        return result
