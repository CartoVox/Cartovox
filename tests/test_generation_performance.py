"""Seasons solved side by side preserve every seasonal field and moisture diagnostic.

How many run at once is each run's own decision, from the machine's spare
memory now. The observed worker count is not a physical setting; saved Low
memory profiles and finer copies may retain an explicit serial preference."""
from dataclasses import replace
from threading import current_thread

import numpy as np
import pytest

from world.config import CONFIG
from world.climate import Climate
from world.generation_performance import extra_memory, season_bytes, worker_limit, workers_for
from test_climate_advection import fixture


def same(left, right):
    if isinstance(left, np.ndarray):
        np.testing.assert_array_equal(left, right)
    elif isinstance(left, dict):
        assert list(left) == list(right)
        for key in left:
            same(left[key], right[key])
    elif isinstance(left, (tuple, list)):
        assert len(left) == len(right)
        for a, b in zip(left, right):
            same(a, b)
    else:
        assert left == right


@pytest.mark.parametrize('terrain,samples,rotation', [('mixed', 4, 'prograde'), ('ocean', 12, 'retrograde'), ('land', 12, 'prograde')])
def test_parallel_seasons_match_serial_fields_and_diagnostics(monkeypatch, terrain, samples, rotation):
    monkeypatch.setattr('world.plate_memory.machine_memory', lambda: (48 * 1024**3, 64 * 1024**3))
    monkeypatch.setattr('os.cpu_count', lambda: 8)
    monkeypatch.setattr('world.generation_performance.physical_cores', lambda: 8)
    serial, _ = fixture(terrain, 3.0, iterations=9)
    serial.cfg = replace(serial.cfg, climate_samples_per_year=samples, rotation_direction=rotation)
    # Rotation is established by construction, rather than changing the config afterwards.
    serial = Climate(serial.g, serial.cfg, serial.elev, serial.land)
    progress = []
    with worker_limit(1):
        serial.run(progress=progress.append)
    assert serial.execution_workers == 1
    parallel = Climate(serial.g, serial.cfg, serial.elev, serial.land)
    threads = set()
    original = Climate.precipitation
    def observed(self, *args, **kwargs):
        threads.add(current_thread().name)
        return original(self, *args, **kwargs)
    monkeypatch.setattr(Climate, 'precipitation', observed)
    parallel_progress = []
    parallel.run(progress=parallel_progress.append)
    assert parallel.execution_workers == 4
    assert any(name.startswith('climate-season') for name in threads)
    # The beats around the seasons are fixed. What the seasons report in
    # between is live, clock-throttled and scheduled by the machine, so both
    # runs are held to what an author sees: the bar only rises, it passes the
    # same landmarks, and the seasons end on the beat that follows them.
    for reported in (progress, parallel_progress):
        assert reported == sorted(reported)
        assert reported[:5] == [0.1, 0.2, 0.3, 0.4, 0.5]
        assert reported[-2:] == [0.9, 1.0]
    assert {0.6, 0.7, 0.8} <= set(progress)
    for key, value in serial.__dict__.items():
        # _last_moisture_state is where the latest single solve left the air
        # (5ac375b1): a one-worker run solves on the climate itself, so only
        # it keeps one. Every season's state is compared in `seasons`.
        if key in ('cfg', 'g', '_noise', '_trace_grid', 'execution_workers', 'orbit',
                   '_last_moisture_state'):
            continue
        same(value, parallel.__dict__[key])


def test_workers_are_limited_by_cpu_and_spare_memory(monkeypatch):
    from world import transport_kernel
    monkeypatch.setattr(transport_kernel, 'available', lambda: False)
    cfg = CONFIG
    memory = {'estimate_bytes': 4 * 1024**3, 'available_bytes': 48 * 1024**3}
    assert workers_for(cfg, memory=memory, cpus=8) == 4
    assert workers_for(cfg, memory=memory, cpus=8, limit=2) == 2
    with worker_limit(1):
        assert workers_for(cfg, memory=memory, cpus=8) == 1
    assert workers_for(cfg, memory=memory, cpus=2) == 2
    assert workers_for(cfg, memory={**memory, 'available_bytes': 5 * 1024**3}, cpus=8) == 1
    assert workers_for(cfg, memory={}, cpus=8) == 1
    assert extra_memory(cfg, 4) == 3 * season_bytes(cfg)
    # Not a setting: a saved world cannot carry another machine's count here.
    assert not hasattr(CONFIG, 'climate_workers')


def test_a_seasons_flows_are_counted_the_same_with_or_without_the_kernel(monkeypatch):
    """A flow's grouped edges are its only copy, so an installation without
    the kernel holds as much as one with it: both are quoted the measured
    peaks, and each season beyond the first is admitted with the same
    allowance a cell, its flows included."""
    from world import transport_kernel
    from world.generation_preflight import MEASURED_PEAK_BYTES, PEAK_MEMORY_MARGIN, memory_estimate
    cfg = replace(CONFIG, width=1440, height=720)
    cells, serial, together = next(row for row in MEASURED_PEAK_BYTES if row[0] == 1440 * 720)
    for kernel in (True, False):
        monkeypatch.setattr(transport_kernel, 'available', lambda kernel=kernel: kernel)
        assert memory_estimate(cfg, workers=1)['estimate_bytes'] == int(serial * PEAK_MEMORY_MARGIN)
        assert memory_estimate(cfg, workers=4)['estimate_bytes'] == int(together * PEAK_MEMORY_MARGIN)
        assert extra_memory(cfg, 4) == 3 * season_bytes(cfg)


def test_the_season_allowance_covers_what_a_season_was_measured_to_add():
    """Each season beyond the first is admitted with what one was measured
    to add to the climate's peak (160 MiB at Quick, 307 at Full, 2026-11-12)
    and 15% more, and with no more than a quarter over that: the old 960
    bytes a cell asked 1.0 GB a season of a Full build, three times what it
    takes, and kept seasons from machines with room for them."""
    from world.generation_preflight import PEAK_MEMORY_MARGIN
    for (width, height), rise_mib in (((720, 360), 160), ((1440, 720), 307)):
        cfg = replace(CONFIG, width=width, height=height)
        rise = rise_mib * 1024**2
        assert rise * PEAK_MEMORY_MARGIN <= season_bytes(cfg) <= rise * 1.25
    # Whole-build peaks: four seasons never add more than the allowance does.
    from world.generation_preflight import MEASURED_PEAK_BYTES
    for cells, serial, together in MEASURED_PEAK_BYTES:
        side = int(round((cells / 2) ** 0.5))
        cfg = replace(CONFIG, width=2 * side, height=side)
        assert together - serial < extra_memory(cfg, 4)


def test_a_machine_short_of_memory_now_solves_seasons_it_can_afford(monkeypatch):
    """Quick on a computer with 8 GiB: only the climate's own peak decides,
    since the later and larger stages run after its seasons are gone."""
    from world.generation_preflight import memory_estimate
    quick = replace(CONFIG, width=720, height=360)
    for free_gib, expected_workers, fits in ((2, 1, False), (3, 4, True), (5, 4, True)):
        available = free_gib * 1024**3
        monkeypatch.setattr('world.read_caches.room_for_work',
                            lambda free=available: (free, 8 * 1024**3))
        serial = memory_estimate(quick, workers=1)
        workers = workers_for(quick, memory=serial, cpus=8)
        assert workers == expected_workers
        assert memory_estimate(quick, workers=workers)['fits'] is fits


def test_a_running_build_does_not_count_the_memory_it_already_holds(monkeypatch):
    """Full on 8 GiB: the climate starts with about 1.1 GiB held. The whole
    build's peak was kept clear a second time, so one season ran at a time."""
    full = replace(CONFIG, width=1440, height=720)
    monkeypatch.setattr('world.read_caches.room_for_work',
                        lambda: (int(4.7 * 1024**3), 8 * 1024**3))
    assert workers_for(full, cpus=3) == 3
    monkeypatch.setattr('world.read_caches.room_for_work',
                        lambda: (int(2.5 * 1024**3), 8 * 1024**3))
    assert workers_for(full, cpus=3) == 1
    # A computer with plenty never gets fewer than it did.
    memory = {'estimate_bytes': 6 * 1024**3, 'available_bytes': 11 * 1024**3,
              'total_bytes': 32 * 1024**3}
    assert workers_for(full, memory=memory, cpus=8) == 4


def test_preflight_quotes_the_seasons_this_machine_would_solve_at_once(monkeypatch, tmp_path):
    from world.generation_preflight import memory_estimate, preflight, make_choices
    monkeypatch.setattr('world.plate_memory.machine_memory', lambda: (48 * 1024**3, 64 * 1024**3))
    monkeypatch.setattr('os.cpu_count', lambda: 8)
    monkeypatch.setattr('world.generation_performance.physical_cores', lambda: 8)
    report = preflight(cfg=CONFIG, tier='full', atlas=False, storage_path=tmp_path)
    assert report['performance']['workers'] == report['shape']['climate_workers'] == 4
    assert '4 at once' in report['performance']['text']
    grid = report['shape']['grid']
    full = replace(CONFIG, width=grid['width'], height=grid['height'])
    serial = memory_estimate(full, workers=1)['estimate_bytes']
    together = memory_estimate(full, workers=4)['estimate_bytes']
    assert report['memory']['estimate_bytes'] == together
    # Full uses the higher one-worker peak for both columns. Quick has two
    # distinct measured ends and interpolates between them.
    assert serial == together
    quick = replace(CONFIG, width=720, height=360)
    quick_serial, quick_two, quick_four = (
        memory_estimate(quick, workers=count)['estimate_bytes'] for count in (1, 2, 4)
    )
    assert quick_serial < quick_two < quick_four < quick_serial + extra_memory(quick, 4)
    choices = make_choices(cfg=CONFIG, storage_path=tmp_path)
    assert choices['full']['memory'] == report['memory']['estimate_text']
    low = preflight(cfg=CONFIG, tier='quick', atlas=False, memory_profile='low_memory',
                    storage_path=tmp_path)
    assert low['performance']['workers'] == low['shape']['climate_workers'] == 1
    assert 'one at a time' in low['performance']['text']
    # No spare memory: the run, and so the quote, solve one season at a time.
    monkeypatch.setattr('world.plate_memory.machine_memory', lambda: (3 * 1024**3, 8 * 1024**3))
    tight = preflight(cfg=CONFIG, tier='full', atlas=False, storage_path=tmp_path)
    assert tight['performance']['workers'] == tight['shape']['climate_workers'] == 1


def test_worker_errors_are_reported_and_pool_is_closed(monkeypatch):
    import threading
    monkeypatch.setattr('world.plate_memory.machine_memory', lambda: (48 * 1024**3, 64 * 1024**3))
    monkeypatch.setattr('os.cpu_count', lambda: 8)
    monkeypatch.setattr('world.generation_performance.physical_cores', lambda: 8)
    climate, _ = fixture('mixed', 0, iterations=3)
    def failed(self, *args, **kwargs):
        raise ValueError('season solve failed')
    monkeypatch.setattr(Climate, 'precipitation', failed)
    with pytest.raises(ValueError, match='season solve failed'):
        climate.run()
    assert not [thread for thread in threading.enumerate() if thread.name.startswith('climate-season')]


def test_timing_history_does_not_mix_worker_counts_or_deferred_outputs(tmp_path):
    from world.build_history import record, load
    from world.generation_preflight import _same_history_shape, selected_shape
    cfg = replace(CONFIG, generate_city_maps=False)
    assert record(45, width=cfg.width, height=cfg.height, atlas_source=True,
                  climate_workers=4, city_maps=False, data_root=str(tmp_path))
    row = load(str(tmp_path))[0]
    shape = selected_shape(cfg, tier='full', atlas=False, climate_workers=4)
    assert _same_history_shape(row, shape)
    assert not _same_history_shape({**row, 'climate_workers': 1}, shape)
    assert not _same_history_shape({**row, 'city_maps': True}, shape)


def test_small_real_world_side_by_side_matches_serial_archive_lore_and_identity(tmp_path, monkeypatch):
    import json
    from generate import build_world
    from world.build_history import load
    from world.manifest import load_manifest
    monkeypatch.setenv('CARTOVOX_DATA_DIR', str(tmp_path))
    monkeypatch.setattr('world.plate_memory.machine_memory', lambda: (48 * 1024**3, 64 * 1024**3))
    monkeypatch.setattr('os.cpu_count', lambda: 8)
    monkeypatch.setattr('world.generation_performance.physical_cores', lambda: 8)
    cfg = replace(CONFIG, seed=24681357, width=180, height=90,
                  moisture_iterations=20, current_iterations=40, erosion_passes=1,
                  n_cradles=4, n_secondary=6, n_towns=40,
                  fantasy_enabled=False, generate_city_maps=False)
    with worker_limit(1):
        serial = build_world(replace(cfg, out_dir=str(tmp_path / 'serial')), atlas_enabled=False)
    parallel = build_world(replace(cfg, out_dir=str(tmp_path / 'parallel')), atlas_enabled=False)
    with np.load(tmp_path / 'serial' / 'world_data.npz', allow_pickle=False) as a, np.load(tmp_path / 'parallel' / 'world_data.npz', allow_pickle=False) as b:
        assert a.files == b.files
        for field in a.files:
            np.testing.assert_array_equal(a[field], b[field], err_msg=field)
    same(serial['names'], parallel['names'])
    same(serial['lore'], parallel['lore'])
    # The count is not part of the world: the saved settings (and so the
    # stage checkpoint's key) and the creation identity are the same.
    configs = [json.loads((tmp_path / name / 'world_config.json').read_text())
               for name in ('serial', 'parallel')]
    assert all('climate_workers' not in config for config in configs)
    assert {**configs[0], 'out_dir': ''} == {**configs[1], 'out_dir': ''}
    keys = [(load_manifest(str(tmp_path / name)) or {}).get('creation_name_key')
            for name in ('serial', 'parallel')]
    assert keys[0] == keys[1]
    # Generation's completion path must actually record both runs, using
    # the workers that ran rather than an unavailable local or a request.
    history = load(str(tmp_path))
    assert [row['climate_workers'] for row in history] == [1, 4]
    assert all(row['width'] == 180 and row['height'] == 90 for row in history)
