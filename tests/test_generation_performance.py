"""Fast execution preserves every seasonal field and moisture diagnostic."""
from dataclasses import replace
from threading import current_thread

import numpy as np
import pytest

from world.config import CONFIG
from world.climate import Climate
from world.generation_performance import extra_memory, workers_for
from world.low_memory import resolve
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
    serial, _ = fixture(terrain, 3.0, iterations=9)
    serial.cfg = replace(serial.cfg, climate_samples_per_year=samples, rotation_direction=rotation)
    # Rotation is established by construction, rather than changing the config afterwards.
    serial = Climate(serial.g, serial.cfg, serial.elev, serial.land)
    progress = []
    serial.run(progress=progress.append)
    parallel = Climate(serial.g, replace(serial.cfg, climate_workers=4), serial.elev, serial.land)
    threads = set()
    original = Climate.precipitation
    def observed(self, *args, **kwargs):
        threads.add(current_thread().name)
        return original(self, *args, **kwargs)
    monkeypatch.setattr(Climate, 'precipitation', observed)
    fast_progress = []
    parallel.run(progress=fast_progress.append)
    assert parallel.execution_workers == 4
    assert any(name.startswith('climate-season') for name in threads)
    assert progress == fast_progress
    for key, value in serial.__dict__.items():
        if key in ('cfg', 'g', '_noise', '_trace_grid', 'execution_workers', 'orbit'):
            continue
        same(value, parallel.__dict__[key])


def test_workers_are_limited_by_cpu_spare_memory_and_processor():
    cfg = replace(CONFIG, climate_workers=4)
    memory = {'estimate_bytes': 4 * 1024**3, 'available_bytes': 48 * 1024**3}
    assert workers_for(cfg, memory=memory, cpus=8, backend='cpu') == 4
    assert workers_for(cfg, memory=memory, cpus=2, backend='cpu') == 2
    assert workers_for(cfg, memory={**memory, 'available_bytes': 5 * 1024**3}, cpus=8, backend='cpu') == 1
    assert workers_for(cfg, memory={}, cpus=8, backend='cpu') == 1
    assert workers_for(cfg, memory=memory, cpus=8, backend='metal') == 1
    assert extra_memory(cfg) == 3 * cfg.width * cfg.height * 768


def test_fast_profile_changes_only_execution_and_survives_recipes(monkeypatch, tmp_path):
    from world.generation_preflight import preflight, make_choices
    from world.world_recipe import normalise_recipe
    monkeypatch.setattr('world.plate_memory.machine_memory', lambda: (48 * 1024**3, 64 * 1024**3))
    monkeypatch.setattr('os.cpu_count', lambda: 8)
    fast, changes = resolve(CONFIG, 'fast')
    assert changes['climate_workers']['effective'] == 4
    assert replace(fast, climate_workers=CONFIG.climate_workers) == CONFIG
    ordinary = preflight(cfg=CONFIG, tier='full', atlas=False, storage_path=tmp_path)
    report = preflight(cfg=CONFIG, tier='full', atlas=False, memory_profile='fast', storage_path=tmp_path)
    assert {**report['shape'], 'climate_workers': 1} == ordinary['shape']
    assert report['time'] == ordinary['time']
    assert report['performance']['workers'] == 4
    assert report['memory']['estimate_bytes'] == ordinary['memory']['estimate_bytes'] + extra_memory(fast)
    choices = make_choices(cfg=CONFIG, memory_profile='fast', storage_path=tmp_path)
    assert choices['full']['memory'] == report['memory']['estimate_text']
    recipe = normalise_recipe({'kind': 'cartovox-world-recipe', 'schema_version': 1,
                               'seed': 3, 'preset': 'balanced', 'tier': 'full', 'atlas': False, 'memory_profile': 'fast'})
    assert not recipe['problems'] and recipe['recipe']['memory_profile'] == 'fast'


def test_worker_errors_are_reported_and_pool_is_closed(monkeypatch):
    import threading
    monkeypatch.setattr('world.plate_memory.machine_memory', lambda: (48 * 1024**3, 64 * 1024**3))
    climate, _ = fixture('mixed', 0, iterations=3)
    climate.cfg = replace(climate.cfg, climate_workers=4)
    def failed(self, *args, **kwargs):
        raise ValueError('season solve failed')
    monkeypatch.setattr(Climate, 'precipitation', failed)
    with pytest.raises(ValueError, match='season solve failed'):
        climate.run()
    assert not [thread for thread in threading.enumerate() if thread.name.startswith('climate-season')]


def test_timing_history_does_not_mix_fast_or_deferred_outputs(tmp_path):
    from world.build_history import record, load
    from world.generation_preflight import _same_history_shape, selected_shape
    cfg = replace(CONFIG, climate_workers=4, generate_city_maps=False)
    assert record(45, width=cfg.width, height=cfg.height, atlas_source=True,
                  climate_workers=4, city_maps=False, data_root=str(tmp_path))
    row = load(str(tmp_path))[0]
    shape = selected_shape(cfg, tier='full', atlas=False)
    assert _same_history_shape(row, shape)
    assert not _same_history_shape({**row, 'climate_workers': 1}, shape)
    assert not _same_history_shape({**row, 'city_maps': True}, shape)


def test_small_real_world_fast_matches_serial_archive_and_lore(tmp_path, monkeypatch):
    from generate import build_world
    from world.build_history import load
    monkeypatch.setenv('CARTOVOX_DATA_DIR', str(tmp_path))
    monkeypatch.setattr('world.plate_memory.machine_memory', lambda: (48 * 1024**3, 64 * 1024**3))
    monkeypatch.setattr('os.cpu_count', lambda: 8)
    cfg = replace(CONFIG, seed=24681357, width=180, height=90,
                  moisture_iterations=20, current_iterations=40, erosion_passes=1,
                  n_cradles=4, n_secondary=6, n_towns=40,
                  fantasy_enabled=False, generate_city_maps=False)
    serial = build_world(replace(cfg, out_dir=str(tmp_path / 'serial')), atlas_enabled=False)
    fast = build_world(replace(cfg, out_dir=str(tmp_path / 'fast'), climate_workers=4), atlas_enabled=False)
    with np.load(tmp_path / 'serial' / 'world_data.npz', allow_pickle=False) as a, np.load(tmp_path / 'fast' / 'world_data.npz', allow_pickle=False) as b:
        assert a.files == b.files
        for field in a.files:
            np.testing.assert_array_equal(a[field], b[field], err_msg=field)
    same(serial['names'], fast['names'])
    same(serial['lore'], fast['lore'])
    # Generation's completion path must actually record both runs, using
    # the workers that ran rather than an unavailable local or a request.
    history = load(str(tmp_path))
    assert [row['climate_workers'] for row in history] == [1, 4]
    assert all(row['width'] == 180 and row['height'] == 90 for row in history)
