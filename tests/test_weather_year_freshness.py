"""Weather playback must read one current NPZ/config epoch, even on warm caches."""
import json
import os

import numpy as np
import pytest

from world import weather_year as wy, weather_events as we
from test_weather_year import build_world
from test_studio_extended_world_reads import _dispatch, WORLD_ID


@pytest.fixture
def world(tmp_path):
    directory = tmp_path / WORLD_ID
    directory.mkdir()
    build_world(str(directory), height=90, width=180)
    return directory


def replace_fields(world, **changes):
    path = world / 'world_data.npz'
    stat = path.stat()
    with np.load(path) as archive:
        fields = {name: archive[name] for name in archive.files}
    for name, value in changes.items():
        fields[name] = np.full_like(fields[name], value)
    np.savez_compressed(path, **fields)
    os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns))


def replace_config(world, **changes):
    path = world / 'world_config.json'
    stat = path.stat()
    config = json.loads(path.read_text())
    config.update(changes)
    path.write_text(json.dumps(config))
    os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns))


def test_warm_data_png_and_vectors_refresh_when_mtime_does_not(world):
    year = wy.load_year(str(world))
    revision = wy.year_index(str(world))['source_revision']
    assert wy.load_year(str(world)) is year
    png = wy.frame_png(str(world), 'temperature')
    assert wy.frame_png(str(world), 'temperature') is png
    before = wy.vectors(str(world))
    replace_fields(world, season_midwinter_wind_u=14, season_midwinter_temperature=35)
    after = wy.load_year(str(world))
    assert after is not year
    assert np.all(after.frames['midwinter']['wind_u'] == 14)
    assert wy.frame_png(str(world), 'temperature') != png
    vectors = wy.vectors(str(world))
    assert before['u'] != vectors['u']
    assert vectors['source_revision'] == after.source_revision != revision
    assert wy.year_index(str(world))['source_revision'] == after.source_revision


def test_config_epoch_controls_calendar_seed_spin_and_png(world):
    before = wy.load_year(str(world))
    png = wy.frame_png(str(world), 'temperature')
    replace_config(world, seed=5555, year_length_days=500, rotation_direction='retrograde')
    after = wy.load_year(str(world))
    assert after.source_revision != before.source_revision
    assert after.world_seed == 5555 and after.rotation_sign == -1
    assert wy.year_index(str(world))['calendar']['year_days'] == 500
    events = we.weather_events(str(world), frequency=0)
    assert events['world_seed'] == events['seed'] == 5555
    assert events['climate_revision'] == after.source_revision
    # Cache invalidation does not itself alter the painted temperature.
    assert wy.frame_png(str(world), 'temperature') == png


@pytest.mark.parametrize('suffix', ['frame', 'vectors', 'events'])
def test_routes_reject_old_revision_and_accept_new_one(world, suffix):
    old = _dispatch(world.parent, 'weather-year').body['source_revision']
    replace_fields(world, season_midwinter_wind_u=14)
    failed = _dispatch(world.parent, f'weather-year/{suffix}', {'revision': [old]})
    assert failed.status == 400
    assert 'reopen Weather Year' in failed.body['error']
    fresh = _dispatch(world.parent, 'weather-year').body['source_revision']
    response = _dispatch(world.parent, f'weather-year/{suffix}', {'revision': [fresh]})
    assert response.status == 200
    if suffix != 'frame':
        assert response.body['climate_revision' if suffix == 'events' else 'source_revision'] == fresh


def test_corruption_cannot_hide_behind_good_cache_and_repair_is_read(world):
    before = wy.load_year(str(world))
    replace_fields(world, season_midwinter_wind_u=float('nan'))
    with pytest.raises(ValueError):
        wy.load_year(str(world))
    replace_fields(world, season_midwinter_wind_u=14)
    repaired = wy.load_year(str(world))
    assert repaired.source_revision != before.source_revision
    assert np.all(repaired.frames['midwinter']['wind_u'] == 14)


def test_change_during_cold_read_rejects_and_retry_succeeds(world, monkeypatch):
    original = wy._load_config
    def changing_config(directory):
        cfg = original(directory)
        replace_config(world, year_length_days=500)
        return cfg
    with monkeypatch.context() as patch:
        patch.setattr(wy, '_load_config', changing_config)
        with pytest.raises(ValueError, match='changed while reading'):
            wy.load_year(str(world))
    assert wy.year_index(str(world))['calendar']['year_days'] == 500


@pytest.mark.parametrize('reader,hook', [
    ('png', 'paint_frame'), ('vectors', '_thin_to'), ('index', 'step_date'),
])
def test_change_during_derived_read_rejects_stale_result(world, monkeypatch, reader, hook):
    original = getattr(wy, hook)
    changed = False
    def mutate(*args, **kwargs):
        nonlocal changed
        result = original(*args, **kwargs)
        if not changed:
            changed = True
            replace_fields(world, season_midwinter_wind_u=14)
        return result
    call = {'png': lambda: wy.frame_png(str(world), 'temperature'),
            'vectors': lambda: wy.vectors(str(world)),
            'index': lambda: wy.year_index(str(world))}[reader]
    with monkeypatch.context() as patch:
        patch.setattr(wy, hook, mutate)
        with pytest.raises(ValueError, match='changed while reading'):
            call()
    assert changed
    assert call() is not None


def test_event_read_rejects_climate_change_during_names(world, monkeypatch):
    original = we.StormNamer
    def mutate(*args, **kwargs):
        result = original(*args, **kwargs)
        replace_config(world, seed=5555)
        return result
    with monkeypatch.context() as patch:
        patch.setattr(we, 'StormNamer', mutate)
        with pytest.raises(ValueError, match='changed while reading'):
            we.weather_events(str(world), frequency=0)
    assert we.weather_events(str(world), frequency=0)['world_seed'] == 5555
