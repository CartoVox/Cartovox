"""Native candidate coast strokes. Keep the author's path connected even at Sketch."""
import math

import numpy as np

from .candidate_transforms import Conflict
from .island_moves import unit
from .progress import checkpoint
from .sculpt_stroke import PortableNoise, _slerp_points, noise_frequency, stroke_weights
from .sea_basins import sea_basins


def _core(grid, path):
    """Follow the short arcs. Bridge diagonal steps on the poleward row.

    This gives even a sub-cell land bridge four-neighbour connectivity.
    Longitude can jump by many columns near a pole.
    """
    rays = [unit(*point) for point in path]
    step = min(math.pi / grid.h, math.tau / grid.w) / 3
    points = [rays[0]]
    for start, end in zip(rays, rays[1:]):
        points.extend(_slerp_points(start, end, step)[0][1:])
    a, b, c = np.asarray(points).T
    x = np.floor((np.arctan2(b, a) / math.tau + .5) * grid.w).astype(int) % grid.w
    y = np.floor(np.arccos(np.clip(c, -1, 1)) * grid.h / math.pi).astype(int).clip(0, grid.h - 1)
    mask = np.zeros((grid.h, grid.w), bool)
    mask[y, x] = True
    dx = np.diff(x)
    for i in np.flatnonzero((dx != 0) & ((np.diff(y) != 0) | (abs(dx) > 1))):
        delta = (x[i + 1] - x[i] + grid.w // 2) % grid.w - grid.w // 2
        row = min(y[i:i + 2]) if y[i] + y[i + 1] < grid.h else max(y[i:i + 2])
        mask[row, (x[i] + np.arange(abs(delta) + 1) * np.sign(delta)) % grid.w] = True
    return mask


def paint(grid, state, brush, held, dry, report):
    core = _core(grid, brush.points)
    # Limit arc subdivision for very small radii. At a quarter of a cell
    # the centreline already supplies the minimum width.
    radius = max(brush.radius_km, math.pi * grid.radius_km / grid.h / 4)
    weights, first, last = stroke_weights(grid, dict(
        tool="raise", fill="stroke", pressure="none", hardness=brush.hardness,
        radius_km=radius, nodes=[(*point, 1.) for point in brush.points]))
    checkpoint()
    band = slice(first, last + 1)
    if brush.detail_seed is not None:
        edge = (weights > 0) & (weights < 1)
        xyz = grid.xyz[band][edge] * noise_frequency(radius, None, grid.radius_km)
        noise = PortableNoise(brush.detail_seed).sample(*xyz.T)
        w = weights[edge]
        weights[edge] = np.clip(w + noise * w * (1 - w), 0, 1)
    field = state.elevation.copy()
    report["minimum_cells"] = int(np.count_nonzero(core[band] & (weights < 1)))
    field[band] += weights * (brush.height_m - field[band])
    field[core] = brush.height_m
    if dry:
        basins = np.full(core.shape, -1, np.int32)
    else:
        basins, _ = sea_basins(grid, field <= 0)
    land = basins < 0
    changed = land ^ state.land
    if np.any(held & (changed | (field != state.elevation))):
        raise Conflict("held")
    report.update(core_cells=int(core.sum()), ocean_cells=int(np.count_nonzero(basins[core] == 0)),
                  inland_sea_cells=int(np.count_nonzero(basins[core] > 0)),
                  hollow_cells=int(np.count_nonzero(core & land & (field <= 0))),
                  dry=dry, changed_cells=int(changed.sum()))
    origin = state.origin.copy()
    origin[changed] = -1
    return field, land, origin
