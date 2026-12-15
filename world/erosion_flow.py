"""Actual-ground contributing area for the production and preview erosion law.

This surface forest stops at true pits and the prescribed ocean boundary.
It supplies geometric catchment area, not lake spills, hydraulic discharge,
sediment transport or a duration for an erosion pass.

Given the world's seed, the split flow's headings are turned by the relief
a smooth terrain does not carry (world/channel_wander.py), the same turn
the channel forest swings the rivers by once the passes are done. Down an
even slope the flow then gathers along wandering lines instead of the
steepest descent, and the passes cut each cell toward the neighbour its
larger stream runs to, so the valleys are carved where the rivers will
wander and meander with them. A grid too coarse for the fields routes as
before. See docs/scientific-evidence/valley-courses-2026-10-29/.
"""
import numpy as np

from .surface_flow import split_drainage

MODEL_VERSION = 2


def erosion_routing(grid, elevation, land, *, source_mask=None, seed=None):
    """Catchment area in km2 and the channel each cell is cut toward.

    The receiver is the branch whose cell carries more of the area, one per
    cell (-1 for none), or None without a ``seed`` or where the grid is too
    coarse for the wander fields; the stream-power law then cuts toward the
    steepest neighbour.
    """
    mask = np.asarray(land)
    sources = mask if source_mask is None else np.asarray(source_mask)
    if sources.shape != mask.shape or sources.dtype.kind != 'b' or np.any(sources & ~mask):
        raise ValueError('Erosion area sources must be boolean native land cells')
    turn = None
    if seed is not None:
        import math
        from .channel_wander import (SWING_SECTORS, meander_intensity,
                                     valley_width_field, wander_field)
        field = wander_field(grid, int(seed), 0)
        if field is not None:
            # On wide, low-gradient plains (slope < 0.0015, valley >= 3.5 cells),
            # carve slightly wider meandering lowland valleys so final channels
            # are not locked into straight incised trenches; steep terrain and
            # narrow valleys keep the exact baseline turn.
            cell_km = float(getattr(grid, "dlat_km", math.pi * float(grid.radius_km) / float(grid.h)))
            heads = np.where(mask, np.asarray(elevation, dtype=float), 0.0)
            de, dn = grid.gradient(heads)
            grad_m_m = np.hypot(de, dn) / 1000.0
            vw = valley_width_field(heads, mask, cell_km, wraps_x=True, wraps_y=False)
            low_boost = np.where(
                mask & (grad_m_m < 0.0015) & (vw >= 3.5),
                meander_intensity(grad_m_m, vw),
                0.0,
            )
            turn = (SWING_SECTORS + 0.75 * low_boost) * field
    flow = split_drainage(grid, elevation, mask, turn=turn)
    area = flow.accumulate(np.where(sources, grid.cell_area_km2, 0.))
    if turn is None:
        return area, None
    # The larger stream, as the channel forest takes it
    # (world/settled_water._dry_channels).
    carried = area.ravel()
    branch_a = flow.receiver_a.ravel()
    branch_b = flow.receiver_b.ravel()
    to_a = np.where(branch_a >= 0, carried[np.maximum(branch_a, 0)], -1.)
    to_b = np.where(branch_b >= 0, carried[np.maximum(branch_b, 0)], -1.)
    receiver = np.where(to_b > to_a, branch_b, branch_a)
    return area, receiver.reshape(mask.shape)


def contributing_area(grid, elevation, land, *, source_mask=None, seed=None):
    """Accumulate unsealed land area in km2 on real descending/flat edges.

    Ocean head is zero in the delivered terrain datum. Unsupported below-sea
    coastal land requires an explicit boundary model; never invent an uphill
    escape or silently fall back to the filled routing surface.
    """
    return erosion_routing(grid, elevation, land, source_mask=source_mask, seed=seed)[0]
