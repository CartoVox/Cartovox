"""Recover elapsed seasonal water evidence from an exact finite checkpoint.

Only the current cycle prefix (or last completed cycle at a boundary) is
recoverable. This is replay of prescribed liquid forcing, not a prediction of
unobserved seasons, arbitrary historical proof or production river adoption.
"""
from __future__ import annotations

from dataclasses import dataclass
import math

import numpy as np

from .coupled_lake_storage import CoupledWaterStep, advance_coupled_storage
from .finite_water_state import BUDGET_NAMES, FiniteWaterSession, _readonly, _volume
from .lake_channel_flow import validate_channel_flow


@dataclass(frozen=True)
class RecoveredWaterFrame:
    start_step: int
    end_step: int
    season: str
    substep: int
    duration_seconds: float
    water: CoupledWaterStep  # native interval totals, never annualized rates


@dataclass(frozen=True)
class RecoveredWaterCycle:
    context_sha256: str
    start_step: int
    end_step: int
    complete: bool
    initial_depth_m: np.ndarray
    frames: tuple[RecoveredWaterFrame, ...]
    totals_m3: np.ndarray  # five compensated interval budget pairs
    relative_closure: float
    recorded_array_bytes: int
    recovery_version: int = 1


def recover_water_cycle(session: FiniteWaterSession, state, *,
                        max_events=100000, max_record_bytes=512 * 1024**2):
    """Return verified past frames without advancing/replacing saved progress.

    An exact cycle boundary selects the preceding complete cycle; otherwise
    only elapsed substeps in the current cycle are returned. Replay must reach
    the exact saved depth and valid interval budgets before any frames escape.
    The byte cap bounds retained array payloads, not Python event objects or
    solver workspace. Consumers must distinguish partial from complete cycles.
    """
    if type(max_record_bytes) is not int or max_record_bytes <= 0:
        raise ValueError('Water recovery array budget must be a positive integer')
    if type(max_events) is not int or max_events <= 0:
        raise ValueError('Water recovery event bound must be a positive integer')
    budget = session.validate(state)
    count = len(session.cycle.steps)
    end = state.completed_steps
    length = 0 if end == 0 else (end % count or count)
    start = end - length
    # Each frame retains seven native float rasters plus its pool and sparse
    # spill arrays. Refuse the minimum known allocation before replay begins.
    minimum = state.depth_m.nbytes * (1 + 7 * length) + 80
    if minimum > max_record_bytes:
        raise ValueError('Recovered water arrays exceed the configured byte budget')
    initial = _readonly(state.cycle_start_depth_m)
    expected = _readonly(state.depth_m)
    depth = initial
    totals = np.zeros((5, 2), dtype='<f8')
    frames = []
    recorded_bytes = initial.nbytes + totals.nbytes
    for index in range(length):
        forcing = session.cycle.steps[index]
        water = advance_coupled_storage(session.geometry, depth, **forcing,
            record_channel_flow=True, record_spills=True, max_events=max_events)
        validate_channel_flow(session.geometry, water, forcing['runoff_m3'])
        flow = water.channel_flow
        recorded_bytes += sum(array.nbytes for array in (
            water.depth_m, water.wet_time_fraction, water.runoff_source_m3,
            flow.runoff_edge_a_m3, flow.runoff_edge_b_m3,
            flow.captured_runoff_m3, flow.ocean_runoff_m3, flow.pool_runoff_m3,
            flow.spill_edges, flow.spill_edge_m3))
        if recorded_bytes > max_record_bytes:
            raise ValueError('Recovered water arrays exceed the configured byte budget')
        season, substep = divmod(index, session.cycle.steps_per_season)
        duration = session.cycle.season_weights[season] / session.cycle.steps_per_season * session.year_seconds
        if not math.isfinite(duration) or duration <= 0:
            raise ValueError('Recovered water duration exceeds finite positive numeric range')
        frames.append(RecoveredWaterFrame(start + index, start + index + 1,
            session.cycle.season_names[season], substep, duration, water))
        depth = water.depth_m
        # Same compensated accumulation as saved progress; exact first-cycle
        # comparison verifies flux history as well as its final storage.
        for number, name in enumerate(BUDGET_NAMES):
            value = getattr(water, name); previous, correction = totals[number]
            total = previous + value
            error = (previous - total) + value if abs(previous) >= abs(value) else (value - total) + previous
            totals[number] = total, math.fsum((correction, error))
    session.validate(state)  # reject context mutations during numerical work
    if (not np.array_equal(depth, expected)
            or not np.array_equal(state.depth_m, expected)
            or not np.array_equal(state.cycle_start_depth_m, initial)):
        raise ValueError('Recovered cycle does not reach the exact saved water state')
    if start == 0 and not np.array_equal(totals, state.totals_m3):
        raise ValueError('Recovered first-cycle fluxes disagree with saved cumulative budgets')
    interval = [math.fsum(pair) for pair in totals]
    for name, value in zip(BUDGET_NAMES, interval):
        if value > budget[name] + 1e-10 * max(1., value, budget[name]):
            raise ValueError('Recovered cycle flux exceeds saved cumulative budgets')
    initial_volume = _volume(session.geometry, initial)
    final_volume = _volume(session.geometry, depth)
    residual = math.fsum((initial_volume, *totals[:2].ravel(),
                          *(-totals[2:]).ravel(), -final_volume))
    supplied = math.fsum((initial_volume, *totals[:2].ravel()))
    closure = abs(residual) / max(supplied, 1.)
    if not math.isfinite(closure) or closure > 1e-10:
        raise ValueError('Recovered cycle water budget does not close')
    return RecoveredWaterCycle(session.context_sha256, start, end,
        bool(length == count), initial, tuple(frames), _readonly(totals),
        closure, recorded_bytes)
