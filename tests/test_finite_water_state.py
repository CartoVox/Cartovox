"""Native state/time/source binding and interrupted finite-water resume."""
from dataclasses import replace
from concurrent.futures import ThreadPoolExecutor
import io
import json
from pathlib import Path
import zipfile

import numpy as np
import pytest

from world.coupled_lake_storage import advance_coupled_storage
from world.finite_water_state import FiniteWaterSession, WaterStateConflict, BUDGET_NAMES
from world.lake_forcing import prepare_storage_cycle
from tests.test_lake_losses import bowls


def session(*, pieces=3, year_seconds=123456.):
    geometry = bowls()
    shape = geometry.land.shape
    runoff = np.zeros((4, *shape)); runoff[:, 2, 5] = (40000., 20000., 15000., 5000.)
    rain = np.full(runoff.shape, 100.)
    cycle = prepare_storage_cycle(geometry, season_names=('winter', 'spring', 'summer', 'autumn'),
        season_weights=(.1, .2, .3, .4), runoff_seasonal_mm=runoff,
        precipitation_rate_mm_year=rain, temperature_c=np.full(runoff.shape, 15.),
        lake_evaporation_scale=.1, lake_seepage_mm_year=10., steps_per_season=pieces)
    return FiniteWaterSession(geometry, cycle, year_seconds=year_seconds)


def exact(left, right):
    assert left.completed_steps == right.completed_steps and left.context_sha256 == right.context_sha256
    for name in ('depth_m', 'origin_depth_m', 'cycle_start_depth_m', 'totals_m3'):
        np.testing.assert_array_equal(getattr(left, name), getattr(right, name))


def test_discrete_clock_uses_actual_durations_and_never_restarts_winter():
    s = session()
    state = s.start()
    first, _ = s.advance(state, steps=5)
    assert s.clock(first.completed_steps)['next_season'] == 'spring'
    assert s.clock(first.completed_steps)['next_substep'] == 2
    assert s.clock(first.completed_steps)['elapsed_years'] == pytest.approx(.1 + .2 * 2 / 3)
    assert s.summary(first)['annual_assessment'] is None
    whole, _ = s.advance(first, steps=7)
    clock = s.clock(whole.completed_steps)
    assert clock['completed_cycles'] == 1 and clock['next_season'] == 'winter' and clock['next_substep'] == 0
    assert clock['elapsed_seconds'] == 123456.
    report = s.summary(whole)['annual_assessment']
    assert report['maximum_cycle_change_m'] == pytest.approx(np.abs(whole.depth_m - state.depth_m).max())
    assert report['periodic_tolerance_m'] <= 64 * np.finfo(float).eps * 10.
    partial, _ = s.advance(whole)
    assert s.summary(partial)['annual_assessment'] is None


@pytest.mark.parametrize('cut', range(13))
def test_lossless_checkpoint_resume_matches_uninterrupted_state_and_graph(tmp_path, cut):
    s = session(); initial = s.start()
    direct, direct_steps = s.advance(initial, steps=12)
    interrupted = initial if cut == 0 else s.advance(initial, steps=cut)[0]
    path = tmp_path / 'water.npz'
    revision = s.save(path, interrupted)
    loaded, loaded_revision = s.load(path)
    exact(loaded, interrupted); assert loaded_revision == revision
    assert all(not getattr(loaded, name).flags.writeable for name in ('depth_m', 'origin_depth_m', 'cycle_start_depth_m', 'totals_m3'))
    continued, records = (loaded, ()) if cut == 12 else s.advance(loaded, steps=12 - cut)
    exact(continued, direct)
    for expected, actual in zip(direct_steps[cut:], records):
        assert actual.spills == expected.spills
        for name in ('runoff_edge_a_m3', 'runoff_edge_b_m3', 'captured_runoff_m3',
                     'ocean_runoff_m3', 'pool_runoff_m3', 'spill_edges', 'spill_edge_m3'):
            np.testing.assert_array_equal(getattr(actual.channel_flow, name), getattr(expected.channel_flow, name))
    assert s.summary(continued) == s.summary(direct)


def test_live_controller_keeps_the_parent_solver_state_and_step_budgets_exact():
    s = session(); state = s.start(); depth = state.depth_m
    expected = []
    for forcing in s.cycle.steps:
        row = advance_coupled_storage(s.geometry, depth, **forcing, record_channel_flow=True)
        expected.append(row); depth = row.depth_m
    current, rows = s.advance(state, steps=len(s.cycle.steps))
    np.testing.assert_array_equal(current.depth_m, depth)
    for left, right in zip(expected, rows):
        assert left.spills == right.spills
        for key in BUDGET_NAMES:
            assert getattr(left, key) == getattr(right, key)
    for key in BUDGET_NAMES:
        assert s.summary(current)['budget'][key] == pytest.approx(sum(getattr(row, key) for row in rows))


@pytest.mark.parametrize('mode', ['float32', 'nonlevel', 'negative', 'ocean', 'shape', 'boolean'])
def test_legacy_masks_and_malformed_initial_pools_are_not_guessed_into_water(mode):
    s = session()
    value = np.zeros(s.geometry.land.shape, dtype=float)
    if mode == 'float32': value = value.astype(np.float32)
    elif mode == 'nonlevel': value[3, 5] = 1.
    elif mode == 'negative': value[3, 5] = -1.
    elif mode == 'ocean': value[0, 0] = 1.
    elif mode == 'shape': value = value[:2]
    elif mode == 'boolean': value = False
    with pytest.raises(ValueError): s.start(initial_depth_m=value)


@pytest.mark.parametrize('mode', ['terrain', 'area', 'forcing', 'time', 'seasons', 'source', 'solver', 'runtime', 'hierarchy'])
def test_saved_native_context_rejects_different_inputs_or_laws(tmp_path, monkeypatch, mode):
    s = session(); path = tmp_path / 'water.npz'; s.save(path, s.start())
    other = session()
    if mode == 'terrain':
        other.geometry.elevation.setflags(write=True); other.geometry.elevation[2, 5] += 1.
    elif mode == 'area':
        other.geometry.areas.setflags(write=True); other.geometry.areas[0] *= 2.
    elif mode == 'forcing':
        other.cycle.steps[0]['rain_m'].setflags(write=True); other.cycle.steps[0]['rain_m'][3, 5] += .01
    elif mode == 'time': other.year_seconds *= 2
    elif mode == 'seasons': other.cycle = replace(other.cycle, season_names=tuple(reversed(other.cycle.season_names)))
    elif mode == 'source': other.cycle = replace(other.cycle, liquid_source='different-source')
    elif mode == 'solver':
        original = Path.read_bytes
        monkeypatch.setattr(Path, 'read_bytes', lambda p: b'changed law' if p.name == 'reservoir_exchange.py' else original(p))
    elif mode == 'runtime': monkeypatch.setattr(np, '__version__', 'changed arithmetic runtime')
    elif mode == 'hierarchy':
        nodes = other.geometry.hierarchy.nodes
        other.geometry.hierarchy = replace(other.geometry.hierarchy,
                                           nodes=(replace(nodes[0], birth_m=nodes[0].birth_m + .1), *nodes[1:]))
    with pytest.raises(ValueError, match='context changed'): other.load(path)
    assert path.exists()


@pytest.mark.parametrize('field', ['clock', 'budget', 'periodicity', 'scope', 'checksum', 'depth'])
def test_saved_metadata_and_array_corruption_are_rejected(tmp_path, field):
    s = session(); state, _ = s.advance(s.start(), steps=12)
    path = tmp_path / 'water.npz'; s.save(path, state)
    with np.load(path) as archive: values = {key: archive[key].copy() for key in archive.files}
    meta = json.loads(str(values['metadata'].item()))
    if field == 'clock': meta['clock']['elapsed_seconds'] += 1.
    elif field == 'budget': meta['budget']['ocean_m3'] += 1.
    elif field == 'periodicity': meta['annual_assessment']['numerically_periodic'] = not meta['annual_assessment']['numerically_periodic']
    elif field == 'scope': meta['scope'] = 'permanent physical lakes'
    elif field == 'checksum': meta['payload_sha256'] = '0' * 64
    elif field == 'depth': values['depth_m'][0, 0] = 1.
    values['metadata'] = np.asarray(json.dumps(meta))
    np.savez_compressed(path, **values)
    with pytest.raises(ValueError): s.load(path)


def test_malformed_declared_array_size_is_rejected_before_allocating(tmp_path):
    s = session(); path = tmp_path / 'water.npz'; s.save(path, s.start())
    with zipfile.ZipFile(path) as archive: entries = {name: archive.read(name) for name in archive.namelist()}
    header = io.BytesIO()
    np.lib.format.write_array_header_1_0(header, {'descr': '<f8', 'fortran_order': False, 'shape': (10**12, 10**12)})
    entries['depth_m.npy'] = header.getvalue()
    with zipfile.ZipFile(path, 'w') as archive:
        for name, data in entries.items(): archive.writestr(name, data)
    with pytest.raises(ValueError, match='shape, type or length'): s.load(path)


def test_stale_and_interrupted_writes_preserve_the_previous_revision(tmp_path, monkeypatch):
    import world.finite_water_state as module
    s = session(); path = tmp_path / 'water.npz'; initial = s.start()
    revision = s.save(path, initial); before = path.read_bytes()
    advanced, _ = s.advance(initial)
    with pytest.raises(WaterStateConflict): s.save(path, advanced)
    with pytest.raises(WaterStateConflict): s.save(path, advanced, expected_sha256='0' * 64)
    assert path.read_bytes() == before
    def interrupt(*args, **kwargs): raise OSError('interrupted compression')
    with monkeypatch.context() as patch:
        patch.setattr(module.np, 'savez_compressed', interrupt)
        with pytest.raises(OSError): s.save(path, advanced, expected_sha256=revision)
    assert path.read_bytes() == before and not list(tmp_path.glob('.water-*'))
    next_revision = s.save(path, advanced, expected_sha256=revision)
    assert s.load(path)[1] == next_revision
    with pytest.raises(WaterStateConflict): s.save(path, initial, expected_sha256=revision)


def test_cooperative_concurrent_writers_cannot_both_consume_the_same_revision(tmp_path):
    s = session(); path = tmp_path / 'water.npz'; initial = s.start()
    revision = s.save(path, initial); advanced, _ = s.advance(initial)
    def save():
        try: return s.save(path, advanced, expected_sha256=revision)
        except WaterStateConflict: return 'conflict'
    with ThreadPoolExecutor(max_workers=2) as executor: result = list(executor.map(lambda _: save(), range(2)))
    assert result.count('conflict') == 1
    assert s.load(path)[1] == next(value for value in result if value != 'conflict')


def test_failed_step_does_not_mutate_or_publish_partial_state(tmp_path):
    s = session(pieces=1); initial = s.start(); path = tmp_path / 'water.npz'
    s.save(path, initial); before = path.read_bytes()
    with pytest.raises(ValueError, match='event bound reached'): s.advance(initial, max_events=1)
    assert initial.completed_steps == 0 and not initial.depth_m.any()
    assert path.read_bytes() == before


@pytest.mark.parametrize('value', [-1, True, 1.5, 2**63])
def test_invalid_discrete_clocks_cannot_be_saved_or_resumed(value):
    s = session()
    with pytest.raises(ValueError, match='step count'): s.clock(value)


def test_frozen_binding_uses_executable_bytes_and_refuses_a_changed_binary(tmp_path, monkeypatch):
    import world.finite_water_state as module
    executable = tmp_path / 'application'; executable.write_bytes(b'qualified application bytes')
    monkeypatch.setattr(module.sys, 'frozen', True, raising=False)
    monkeypatch.setattr(module.sys, 'executable', str(executable))
    s = session(); path = tmp_path / 'water.npz'
    s.save(path, s.start())
    state, _ = s.load(path); assert state.completed_steps == 0
    executable.write_bytes(b'different application, same displayed version')
    with pytest.raises(ValueError, match='context changed'): s.load(path)


def test_real_hydrology_entry_point_does_not_import_the_frozen_minimum_pool(tmp_path):
    from tests.test_production_storage_forcing import production
    _, hyd, _ = production(cold=True)
    assert hyd.lake_depth[3, 5] > 0  # preserved legacy proxy counterexample
    s = FiniteWaterSession.from_hydrology(hyd, steps_per_season=3)
    state, _ = s.advance(s.start(), steps=3)
    assert not state.depth_m.any() and state.completed_steps == 3
    assert s.summary(state)['annual_assessment']['numerically_periodic'] is True
    assert s.summary(state)['budget']['runoff_m3'] == 0.
    path = tmp_path / 'cold-water.npz'; s.save(path, state)
    loaded, _ = s.load(path); exact(loaded, state)
