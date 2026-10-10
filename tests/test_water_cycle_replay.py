"""Past finite-water evidence follows saved time and exact physical inputs."""
from dataclasses import replace

import numpy as np
import pytest

from world.finite_water_state import FiniteWaterSession, BUDGET_NAMES
from world.water_cycle_replay import recover_water_cycle
from tests.test_finite_water_state import session, exact


def same_step(actual, expected):
    for name in ('depth_m', 'wet_time_fraction', 'runoff_source_m3'):
        np.testing.assert_array_equal(getattr(actual, name), getattr(expected, name))
        assert not getattr(actual, name).flags.writeable
    for name in (*BUDGET_NAMES, 'initial_storage_m3', 'final_storage_m3', 'events', 'relative_closure'):
        assert getattr(actual, name) == getattr(expected, name)
    assert actual.spills == expected.spills
    for name in ('runoff_edge_a_m3', 'runoff_edge_b_m3', 'captured_runoff_m3',
                 'ocean_runoff_m3', 'pool_runoff_m3', 'spill_edges', 'spill_edge_m3'):
        np.testing.assert_array_equal(getattr(actual.channel_flow, name), getattr(expected.channel_flow, name))
        assert not getattr(actual.channel_flow, name).flags.writeable


@pytest.mark.parametrize('cut', range(26))
def test_recovered_prefix_matches_original_records_at_every_clock_position(tmp_path, cut):
    s = session(); initial = s.start()
    state, original = (initial, ()) if cut == 0 else s.advance(initial, steps=cut)
    path = tmp_path / 'water.npz'; revision = s.save(path, state)
    restored, saved, token = FiniteWaterSession.restore(path); assert token == revision
    before = path.read_bytes()
    recovered = recover_water_cycle(restored, saved)
    start = 0 if not cut else cut - (cut % 12 or 12)
    assert recovered.start_step == start and recovered.end_step == cut
    assert recovered.complete == (cut != 0 and cut % 12 == 0)
    assert len(recovered.frames) == cut - start
    assert recovered.context_sha256 == restored.context_sha256
    assert recovered.relative_closure <= 1e-10
    for index, frame in enumerate(recovered.frames):
        assert (frame.start_step, frame.end_step) == (start + index, start + index + 1)
        season, piece = divmod(index, 3)
        assert (frame.season, frame.substep) == (s.cycle.season_names[season], piece)
        assert frame.duration_seconds == s.cycle.season_weights[season] / 3 * s.year_seconds
        same_step(frame.water, original[start + index])
    np.testing.assert_array_equal(recovered.initial_depth_m, state.cycle_start_depth_m)
    assert not recovered.initial_depth_m.flags.writeable and not recovered.totals_m3.flags.writeable
    exact(state, saved); assert path.read_bytes() == before


def test_wrong_but_level_cycle_start_cannot_publish_plausible_old_graphs():
    s = session(); state, _ = s.advance(s.start(), steps=16)
    wrong = replace(state, cycle_start_depth_m=np.zeros(state.depth_m.shape, dtype='<f8'))
    # Global closure alone cannot prove the independent cycle-start history.
    s.validate(wrong)
    with pytest.raises(ValueError, match='exact saved water state'):
        recover_water_cycle(s, wrong)


def test_equal_net_water_budget_cannot_hide_wrong_first_cycle_fluxes():
    s = session(); state, _ = s.advance(s.start(), steps=5)
    totals = state.totals_m3.copy()
    totals[0, 0] += 100.; totals[4, 0] += 100.
    wrong = replace(state, totals_m3=totals)
    s.validate(wrong)
    with pytest.raises(ValueError, match='first-cycle fluxes'):
        recover_water_cycle(s, wrong)


def test_origin_has_no_invented_future_or_minimum_pool():
    s = session(); result = recover_water_cycle(s, s.start())
    assert result.frames == () and not result.complete
    assert result.start_step == result.end_step == 0
    assert not result.initial_depth_m.any() and not result.totals_m3.any()


def test_recovery_budget_refuses_before_running_solver(monkeypatch):
    import world.water_cycle_replay as replay
    s = session(); state, _ = s.advance(s.start(), steps=5)
    def forbidden(*args, **kwargs): raise AssertionError('solver must not allocate')
    monkeypatch.setattr(replay, 'advance_coupled_storage', forbidden)
    with pytest.raises(ValueError, match='byte budget'):
        recover_water_cycle(s, state, max_record_bytes=1)


def test_sparse_spill_arrays_are_included_in_actual_retention_bound():
    s = session(); state, _ = s.advance(s.start(), steps=12)
    result = recover_water_cycle(s, state)
    assert any(frame.water.spills for frame in result.frames)
    with pytest.raises(ValueError, match='byte budget'):
        recover_water_cycle(s, state, max_record_bytes=result.recorded_array_bytes - 1)
    assert recover_water_cycle(s, state, max_record_bytes=result.recorded_array_bytes).frames


@pytest.mark.parametrize('name,value', [('max_events', True), ('max_events', 0),
                                     ('max_record_bytes', True), ('max_record_bytes', 0)])
def test_invalid_limits_refuse_even_for_zero_elapsed_time(name, value):
    s = session()
    with pytest.raises(ValueError, match='positive integer'):
        recover_water_cycle(s, s.start(), **{name:value})


def test_context_changed_during_replay_rejects_all_buffered_records(monkeypatch):
    import world.water_cycle_replay as replay
    s = session(); state, _ = s.advance(s.start(), steps=5)
    advance = replay.advance_coupled_storage
    def changed(*args, **kwargs):
        result = advance(*args, **kwargs)
        s.year_seconds += 1.
        return result
    monkeypatch.setattr(replay, 'advance_coupled_storage', changed)
    with pytest.raises(ValueError, match='context changed'):
        recover_water_cycle(s, state)


def test_actual_source_adapter_with_cold_dry_origin_remains_dry():
    from tests.test_production_storage_forcing import production
    _, hydrology, _ = production(cold=True)
    s = FiniteWaterSession.from_hydrology(hydrology)
    state, _ = s.advance(s.start(), steps=4)
    result = recover_water_cycle(s, state)
    assert result.complete
    assert not result.initial_depth_m.any()
    assert all(not frame.water.depth_m.any() for frame in result.frames)
    assert not result.totals_m3.any()
