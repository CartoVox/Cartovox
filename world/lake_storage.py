"""Finite-step surface-water storage with explicit sources and connected losses.

This is the budget integrator for the new depression reference solver, not yet
the production Hydrology adapter. Forcing quantities are totals for one step.
Rain replaces terrestrial runoff over the water footprint at step start. Add
inflow and route overflow, then recede connected level pools under competing
evaporation/seepage until the step ends or their water is exhausted. Finer
steps reduce the inflow-before-loss timing approximation. No equilibrium is
inferred from closure.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING
import numpy as np

from .depression_paths import SpillTransfer
from .lake_losses import lose_pool_water

if TYPE_CHECKING:
    from .coupled_lake_storage import CoupledWaterStep


@dataclass(frozen=True)
class WaterStep:
    depth_m: np.ndarray
    depth_before_losses_m: np.ndarray
    initial_storage_m3: float
    runoff_m3: float
    direct_rain_m3: float
    evaporation_m3: float
    seepage_m3: float
    ocean_m3: float
    final_storage_m3: float
    relative_closure: float
    spills: tuple[SpillTransfer, ...] | None = None


@dataclass(frozen=True)
class StorageSpinup:
    depth_m: np.ndarray
    steps: tuple[WaterStep | CoupledWaterStep, ...]
    cycles: int
    converged: bool
    maximum_cycle_change_m: float
    periodic_tolerance_m: float


def _field(value, geometry, name):
    try:
        values = np.broadcast_to(np.asarray(value, dtype=float), geometry.land.shape)
    except (TypeError, ValueError) as error:
        raise ValueError(f'{name} must match the storage grid') from error
    if not np.isfinite(values).all() or (values < 0).any():
        raise ValueError(f'{name} must be finite and nonnegative')
    return values


def advance_storage(geometry, initial_depth_m, *, runoff_m3, rain_m,
                    evaporation_m, seepage_m, record_spills=False) -> WaterStep:
    """Explicit inflow then connected losses; neither can remove absent water."""
    depth = _field(initial_depth_m, geometry, 'Initial depth')
    runoff = _field(runoff_m3, geometry, 'Runoff volume')
    rain = _field(rain_m, geometry, 'Rain depth')
    evaporation = _field(evaporation_m, geometry, 'Evaporation depth')
    seepage = _field(seepage_m, geometry, 'Seepage depth')
    land = geometry.land
    if np.any(depth[~land]) or np.any(runoff[~land]):
        raise ValueError('Surface storage and terrestrial runoff require land cells')
    area = geometry.areas.reshape(land.shape)
    wet = land & (depth > 0)
    local_runoff = np.where(land & ~wet, runoff, 0.)
    direct_rain = np.where(wet, rain*area, 0.)
    initial = depth*area
    added = geometry.fill(local_runoff + direct_rain, initial_depth_m=depth,
                          record_spills=record_spills)
    final = lose_pool_water(geometry, added.depth_m,
                            evaporation_m=evaporation, seepage_m=seepage)
    before = float(initial.sum())
    inflow, rainfall = float(local_runoff.sum()), float(direct_rain.sum())
    evap, seep = final.evaporation_m3, final.seepage_m3
    outflow = float(added.ocean_m3)
    after = final.final_storage_m3
    residual = before + inflow + rainfall - evap - seep - outflow - after
    relative = abs(residual)/max(before+inflow+rainfall, 1.)
    return WaterStep(final.depth_m, added.depth_m, before, inflow, rainfall,
                     evap, seep, outflow, after, relative, added.spills)


def spin_up_storage(geometry, forcings, *, initial_depth_m=0., max_cycles=40,
                    tolerance_m=.01, record_spills=False, advance_step=None) -> StorageSpinup:
    """Repeat an explicit forcing cycle, reporting bounded non-convergence.

    Convergence means the entire end-of-cycle depth field repeats to numerical
    precision. A small annual change alone can conceal persistent accumulation.
    ``tolerance_m`` caps the float64 roundoff allowance; it cannot loosen it.
    This is repetition of the supplied deterministic forcing, not calibration
    or a claim that each seasonal lake is permanent. ``advance_step`` may supply
    another qualified finite-step reference integrator with the same forcing
    and depth contract; the original sequential method remains the default.
    """
    if (not forcings or isinstance(max_cycles, bool)
            or not isinstance(max_cycles, int) or max_cycles <= 0):
        raise ValueError('Storage spin-up needs forcing steps and a positive cycle bound')
    if not np.isfinite(tolerance_m) or tolerance_m < 0:
        raise ValueError('Storage convergence tolerance must be finite and nonnegative')
    advance = advance_storage if advance_step is None else advance_step
    if not callable(advance):
        raise ValueError('Storage step integrator must be callable')
    depth = _field(initial_depth_m, geometry, 'Initial depth').copy()
    # Snapshot forcing before repeated evaluation; input edits cannot change
    # the meaning of a cycle already being solved.
    keys = ('runoff_m3', 'rain_m', 'evaporation_m', 'seepage_m')
    cycle = [{key: _field(row[key], geometry, key).copy() for key in keys} for row in forcings]
    terrain_scale = max(1., float(np.max(np.abs(geometry.elevation))))
    for number in range(1, max_cycles+1):
        before = depth.copy(); steps = []
        for forcing in cycle:
            step = advance(geometry, depth, **forcing, record_spills=record_spills)
            steps.append(step); depth = step.depth_m
        difference = float(np.max(np.abs(depth-before)))
        scale = max(terrain_scale, float(np.max(before)), float(np.max(depth)))
        periodic_tolerance = min(float(tolerance_m), 64*np.finfo(float).eps*scale)
        if difference <= periodic_tolerance:
            return StorageSpinup(depth, tuple(steps), number, True, difference, periodic_tolerance)
    return StorageSpinup(depth, tuple(steps), max_cycles, False, difference, periodic_tolerance)
