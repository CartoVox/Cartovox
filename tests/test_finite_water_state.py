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
    restored, standalone, standalone_revision = FiniteWaterSession.restore(path)
    exact(standalone, interrupted); assert standalone_revision == revision
    future, future_records = (standalone, ()) if cut == 12 else restored.advance(standalone, steps=12 - cut)
    exact(future, direct)
    for expected, actual in zip(direct_steps[cut:], future_records):
        assert actual.spills == expected.spills
        np.testing.assert_array_equal(actual.runoff_source_m3, expected.runoff_source_m3)
        for name in ('runoff_edge_a_m3', 'runoff_edge_b_m3', 'captured_runoff_m3',
                     'ocean_runoff_m3', 'pool_runoff_m3', 'spill_edges', 'spill_edge_m3'):
            np.testing.assert_array_equal(getattr(actual.channel_flow, name), getattr(expected.channel_flow, name))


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
    restored, portable, _ = FiniteWaterSession.restore(path)
    exact(portable, state); assert restored.context_sha256 == s.context_sha256
    executable.write_bytes(b'different application, same displayed version')
    with pytest.raises(ValueError, match='context changed'): s.load(path)
    with pytest.raises(ValueError, match='context does not match'): FiniteWaterSession.restore(path)


def test_real_hydrology_entry_point_does_not_import_the_frozen_minimum_pool(tmp_path):
    from tests.test_production_storage_forcing import production
    _, hyd, _ = production(cold=True)
    # The old annual proxy painted a 1 cm pool here; settled lakes do not.
    assert hyd.lake_depth[3, 5] == 0 and not hyd.water[3, 5]
    s = FiniteWaterSession.from_hydrology(hyd, steps_per_season=3)
    state, _ = s.advance(s.start(), steps=3)
    assert not state.depth_m.any() and state.completed_steps == 3
    assert s.summary(state)['annual_assessment']['numerically_periodic'] is True
    assert s.summary(state)['budget']['runoff_m3'] == 0.
    path = tmp_path / 'cold-water.npz'; s.save(path, state)
    loaded, _ = s.load(path); exact(loaded, state)


def test_source_groups_retain_original_order_and_custom_native_metrics(tmp_path):
    from world.lake_forcing import StorageCycle
    from types import MappingProxyType
    from world.depression_storage import StorageGeometry
    from world.sphere import Grid
    grid = Grid(13, 7, 123.456789)
    # Actual custom metric must survive; reverse-converting m2 to km2 need
    # not round back to the identical input used by hierarchy construction.
    grid.cell_area_km2 *= np.linspace(.9, 1.1, grid.w)[None]
    grid.dlon_km *= 1.003
    z = np.zeros((grid.h, grid.w)); land = np.ones(z.shape, dtype=bool)
    geometry = StorageGeometry(grid, z, land)
    def forcing(amount):
        values = {name: np.full(z.shape, amount if name == 'rain_m' else 0.) for name in ('rain_m', 'runoff_m3', 'evaporation_m', 'seepage_m')}
        for value in values.values(): value.setflags(write=False)
        return MappingProxyType(values)
    first, second = forcing(.12345678912345678), forcing(.9876543219876543)
    cycle = StorageCycle(('winter', 'summer'), (.3, .7), 3,
                         (first, second, first, second, first, second), 'explicit-variable-substeps')
    s = FiniteWaterSession(geometry, cycle, year_seconds=12345.6789)
    state, _ = s.advance(s.start(), steps=4); path = tmp_path / 'self-contained.npz'; s.save(path, state)
    with np.load(path) as archive:
        np.testing.assert_array_equal(archive['forcing_step_index'], [0, 1, 0, 1, 0, 1])
        assert archive['forcing_rain_m'].shape == (2, *z.shape)
        np.testing.assert_array_equal(archive['input_cell_area_km2'], grid.cell_area_km2)
    restored, saved, _ = FiniteWaterSession.restore(path)
    exact(saved, state)
    for index in range(6):
        for name in cycle.steps[index]:
            np.testing.assert_array_equal(restored.cycle.steps[index][name], cycle.steps[index][name])
            assert not restored.cycle.steps[index][name].flags.writeable
    for name in geometry.grid_inputs:
        np.testing.assert_array_equal(restored.geometry.grid_inputs[name], geometry.grid_inputs[name])
    np.testing.assert_array_equal(restored.geometry.areas, geometry.areas)
    grid.cell_area_km2[:] = 99.; grid.dlon_km[:] = 99.
    assert restored.context_sha256 == s.context_sha256
    expected, _ = s.advance(state, steps=2); actual, _ = restored.advance(saved, steps=2)
    exact(expected, actual)


def test_portable_progress_survives_rounding_and_deleting_original_inputs(tmp_path):
    from tests.test_production_storage_forcing import production
    _, hyd, _ = production()
    s = FiniteWaterSession.from_hydrology(hyd, steps_per_season=3)
    state, _ = s.advance(s.start(), steps=2)
    expected, expected_rows = s.advance(state)
    path = tmp_path / 'progress.npz'; revision = s.save(path, state)
    hyd.elev[:] = np.round(hyd.elev, 0)
    hyd.runoff_seasonal_mm[:] = 0.
    hyd.surface_liquid_seasonal_mm[:] = 0.
    del s, state, hyd
    restored, loaded, token = FiniteWaterSession.restore(path)
    assert token == revision
    actual, rows = restored.advance(loaded)
    exact(actual, expected)
    assert rows[0].spills == expected_rows[0].spills
    np.testing.assert_array_equal(rows[0].runoff_source_m3, expected_rows[0].runoff_source_m3)


@pytest.mark.parametrize('field', ['input_elevation_m', 'input_cell_area_km2', 'input_dlon_km',
                                  'input_xyz', 'forcing_step_index', 'forcing_rain_m'])
def test_portable_input_corruption_rejects_without_altering_progress(tmp_path, field):
    s = session(); path = tmp_path / 'progress.npz'; s.save(path, s.start())
    with np.load(path) as archive: values = {key: archive[key].copy() for key in archive.files}
    values[field].flat[0] += 1
    np.savez_compressed(path, **values); before = path.read_bytes()
    with pytest.raises(ValueError, match='input checksum'): FiniteWaterSession.restore(path)
    assert path.read_bytes() == before


def test_restore_rejects_allocation_budget_before_array_loading(tmp_path, monkeypatch):
    s = session(); path = tmp_path / 'progress.npz'; s.save(path, s.start())
    def forbidden(*args, **kwargs): raise AssertionError('large arrays must not load')
    monkeypatch.setattr(np, 'load', forbidden)
    with pytest.raises(ValueError, match='byte budget'):
        FiniteWaterSession.restore(path, max_bytes=1)


def test_save_budget_failure_preserves_previous_revision(tmp_path):
    s = session(); path = tmp_path / 'progress.npz'; revision = s.save(path, s.start())
    before = path.read_bytes(); advanced, _ = s.advance(s.start())
    with pytest.raises(ValueError, match='byte budget'):
        s.save(path, advanced, expected_sha256=revision, max_bytes=1)
    assert path.read_bytes() == before


def test_standalone_restore_refuses_schema1_without_inventing_inputs(tmp_path):
    s = session(); path = tmp_path / 'old-state.npz'
    state = s.start()
    np.savez_compressed(path, metadata=np.asarray('{}'), **{name:getattr(state,name) for name in ('depth_m','origin_depth_m','cycle_start_depth_m','totals_m3')})
    before = path.read_bytes()
    with pytest.raises(ValueError, match='self-contained schema2'): FiniteWaterSession.restore(path)
    assert path.read_bytes() == before


@pytest.mark.parametrize('field', ['forcing_step_index', 'forcing_rain_m'])
def test_invalid_inputs_reject_even_with_a_recomputed_checksum_before_grid_build(tmp_path, monkeypatch, field):
    from world.finite_water_inputs import input_digest
    import world.sphere as sphere
    s = session(); path = tmp_path / 'water.npz'; s.save(path, s.start())
    with np.load(path) as archive: values = {key: archive[key].copy() for key in archive.files}
    meta = json.loads(str(values['metadata'].item()))
    values[field].flat[0] = -1
    meta['inputs']['sha256'] = input_digest(meta['inputs'], values)
    values['metadata'] = np.asarray(json.dumps(meta)); np.savez_compressed(path, **values)
    def forbidden(*args, **kwargs): raise AssertionError('native geometry must not allocate')
    monkeypatch.setattr(sphere, 'Grid', forbidden)
    with pytest.raises(ValueError, match='forcing'): FiniteWaterSession.restore(path)


@pytest.mark.parametrize('kind', ['clock', 'shape', 'dtype', 'runtime'])
def test_portable_preflight_rejects_before_loading_large_arrays(tmp_path, monkeypatch, kind):
    s = session(); path = tmp_path / 'water.npz'; s.save(path, s.start())
    with np.load(path) as archive: values = {key: archive[key].copy() for key in archive.files}
    meta = json.loads(str(values['metadata'].item()))
    if kind == 'clock': meta['context']['season_weights'] = [1e308] * 4
    elif kind == 'shape': meta['context']['shape'] = [10**12, 10**12]
    elif kind == 'dtype': values['forcing_rain_m'] = values['forcing_rain_m'].astype(np.float32)
    elif kind == 'runtime': meta['context']['runtime']['numpy'] = 'another-runtime'
    values['metadata'] = np.asarray(json.dumps(meta)); np.savez_compressed(path, **values)
    def forbidden(*args, **kwargs): raise AssertionError('large arrays must not load')
    monkeypatch.setattr(np, 'load', forbidden)
    with pytest.raises(ValueError): FiniteWaterSession.restore(path)


def test_writer_cannot_publish_metadata_larger_than_its_reader_bound(tmp_path):
    s = session(); path = tmp_path / 'progress.npz'; revision = s.save(path, s.start())
    before = path.read_bytes()
    oversized = FiniteWaterSession(s.geometry, replace(s.cycle, liquid_source='x' * 20000),
                                  year_seconds=s.year_seconds)
    with pytest.raises(ValueError, match='metadata exceeds'):
        oversized.save(path, oversized.start(), expected_sha256=revision)
    assert path.read_bytes() == before


@pytest.mark.parametrize('weight', [True, np.bool_(True)])
def test_writer_cannot_accept_boolean_duration_that_portable_reader_refuses(weight):
    s = session(pieces=1)
    cycle = replace(s.cycle, season_names=('annual',), season_weights=(weight,), steps=s.cycle.steps[:1])
    with pytest.raises(ValueError, match='complete native forcing cycle'):
        FiniteWaterSession(s.geometry, cycle, year_seconds=s.year_seconds)


def test_writer_reserves_npy_headers_at_maximum_metadata_size(tmp_path):
    from world.finite_water_inputs import pack_inputs
    s = session(); fields, _ = pack_inputs(s.geometry, s.cycle); state = s.start()
    encode = lambda value: json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False)
    length = 16384 - len(encode(s._manifest(state))) + len(s.cycle.liquid_source)
    big = FiniteWaterSession(s.geometry, replace(s.cycle, liquid_source='x' * length), year_seconds=s.year_seconds)
    state = big.start(); assert len(encode(big._manifest(state))) == 16384
    old_budget = sum(value.nbytes for value in fields.values()) + sum(getattr(state, name).nbytes
        for name in ('depth_m', 'origin_depth_m', 'cycle_start_depth_m', 'totals_m3')) + 65536
    path = tmp_path / 'water.npz'
    with pytest.raises(ValueError, match='byte budget'): big.save(path, state, max_bytes=old_budget)
    assert not path.exists()
    budget = old_budget + 17 * (4096 + 12)
    revision = big.save(path, state, max_bytes=budget)
    restored, loaded, token = FiniteWaterSession.restore(path, max_bytes=budget)
    exact(state, loaded); assert token == revision and restored.context_sha256 == big.context_sha256


def test_paved_town_keeps_its_one_way_drains_after_standalone_restore(tmp_path):
    from tests.test_built_ground_drains import town, valley
    paved = town(((6, 8), (6, 9), (7, 8)))
    session = FiniteWaterSession.from_hydrology(valley(paved))
    start = session.start()
    direct, _ = session.advance(start, steps=3)
    path = tmp_path / 'town-water.npz'
    first, _ = session.advance(start)
    session.save(path, first)
    with np.load(path) as archive:
        np.testing.assert_array_equal(archive['input_sealed'], paved)
    restored, state, _ = FiniteWaterSession.restore(path)
    exact(first, state)
    for geometry in (session.geometry, restored.geometry):
        for receiver in (geometry.flow.receiver, geometry.split_flow.receiver_a,
                         geometry.split_flow.receiver_b):
            down = receiver.ravel()
            sources = ~paved.ravel() & (down >= 0)
            assert not paved.ravel()[down[sources]].any()
    continued, _ = restored.advance(state, steps=2)
    exact(continued, direct)
