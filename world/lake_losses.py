"""Piecewise-exact evaporation/seepage from connected standing-water pools.

Potential depths are totals for a normalized unit step. Lake level falls at
sum(wet area * loss depth) / wet area until a shelf dries or a merge saddle is
reached. Children then recede independently for the remaining step. There is
no new inflow in this loss phase; it never creates discharge or moves water
across a dry saddle. This is part of the unintegrated storage reference.
"""
from __future__ import annotations

from dataclasses import dataclass
import math
import numpy as np

from .depression_storage import _initial_storage, _water_level
from .progress import checkpoint


@dataclass(frozen=True)
class PoolLosses:
    depth_m: np.ndarray
    initial_storage_m3: float
    final_storage_m3: float
    evaporation_m3: float
    seepage_m3: float


def lose_pool_water(geometry, depth_m, *, evaporation_m, seepage_m) -> PoolLosses:
    """Recede validated level pools under constant, competing wet-area losses."""
    shape = geometry.land.shape
    depth = np.asarray(depth_m, dtype=float)
    stored, extra, initial = _initial_storage(geometry, depth)
    rates = []
    for name, value in [('Evaporation', evaporation_m), ('Seepage', seepage_m)]:
        try:
            field = np.broadcast_to(np.asarray(value, dtype=float), shape)
        except (TypeError, ValueError) as error:
            raise ValueError(f'{name} must match the storage grid') from error
        if not np.isfinite(field).all() or (field < 0).any():
            raise ValueError(f'{name} must be finite and nonnegative')
        with np.errstate(over='raise', invalid='raise'):
            try:
                rates.append(field.ravel()*geometry.areas)
            except FloatingPointError as error:
                raise ValueError('Pool loss rates exceed finite numeric range') from error
    evaporation, seepage = rates
    z = geometry.elevation.ravel(); hierarchy = geometry.hierarchy
    result = depth.ravel().copy()
    pending = [(node.id, 1.) for node in hierarchy.nodes if node.parent <= 0]
    evaporated = []; seeped = []
    while pending:
        checkpoint()
        node_id, remaining = pending.pop(); node = hierarchy.nodes[node_id-1]
        if stored[node_id] <= 0 or remaining <= 0:
            continue
        if extra[node_id] <= 0 and node.children:
            pending.extend((child, remaining) for child in node.children)
            continue
        cells = hierarchy.cells(node_id)
        cells = cells[np.argsort(z[cells], kind='stable')]
        ground = z[cells]; area = geometry.areas[cells]
        level = _water_level(ground, area, stored[node_id], node.spill_m)
        area_sum = np.cumsum(area)
        with np.errstate(over='raise', invalid='raise'):
            try:
                evap_sum = np.cumsum(evaporation[cells])
                seep_sum = np.cumsum(seepage[cells])
                loss_sum = evap_sum + seep_sum
            except FloatingPointError as error:
                raise ValueError('Pool loss rates exceed finite numeric range') from error
        while remaining > 0 and level > node.birth_m:
            wet_count = int(np.searchsorted(ground, level, side='left'))
            if not wet_count or loss_sum[wet_count-1] <= 0:
                break
            index = wet_count-1
            floor = max(node.birth_m, float(ground[index]))
            speed = loss_sum[index]/area_sum[index]
            time_to_floor = (level-floor)/speed
            elapsed = min(remaining, time_to_floor)
            evaporated.append(float(evap_sum[index]*elapsed))
            seeped.append(float(seep_sum[index]*elapsed))
            level = floor if time_to_floor <= remaining else max(floor, level-speed*elapsed)
            remaining = max(0., remaining-elapsed)
        result[cells] = np.maximum(level-ground, 0.)
        if level <= node.birth_m and remaining > 0:
            # The parent's shared stratum is gone. Children began full at this
            # saddle, so their original capped strata supply the next levels.
            pending.extend((child, remaining) for child in node.children)
    result = result.reshape(shape)
    final = float(np.sum(result.ravel()*geometry.areas))
    result.setflags(write=False)
    return PoolLosses(result, initial, final, math.fsum(evaporated), math.fsum(seeped))
