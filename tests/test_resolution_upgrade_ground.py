"""A finer derivative can preserve saved ground without applying edits twice."""
import dataclasses
import hashlib
import json
import numpy as np
import pytest

from world.config import CONFIG
from world.manifest import ensure_manifest
from world.resolution_upgrade import prepare_resolution_upgrade, resolution_upgrade_plan
from world.terrain_footprint import encode_mask, decode_mask


def _source(path):
    path.mkdir()
    elevation = np.tile(np.linspace(-3100, 4900, 180, dtype=np.float32), (90, 1))
    land = elevation > 0
    elevation[20:24, 140:144] = -25  # dry basin remains categorical land
    plates = np.zeros((90, 180), np.int16); plates[:, 90:] = 1
    np.savez_compressed(path / 'world_data.npz', elevation=elevation, land=land, plate_id=plates)
    cfg = dataclasses.replace(CONFIG, seed=7319, out_dir=str(path), width=180, height=90,
        moisture_iterations=20, current_iterations=40, erosion_passes=1,
        n_cradles=4, n_secondary=6, n_towns=12, land_relief="flat")
    (path / 'world_config.json').write_text(json.dumps(dataclasses.asdict(cfg)))
    ensure_manifest(str(path), world_id=path.name, seed=cfg.seed, name='Kept ground', resolved_config=cfg)
    mask = np.zeros(land.shape, bool); mask[20:24, 140:144] = True
    edits = {'elevation_nudges': [
        {'id': 'raise_saved', 'lat': 10, 'lon': 60, 'radius_km': 600, 'delta_m': 750},
        {'id': 'keep_lake', 'lat': 10, 'lon': 60, 'radius_km': 500, 'mode': 'protect',
         'protection_scope': 'terrain', 'action': 'keep', 'feature_type': 'lake',
         'source_radius_km': cfg.radius_km, 'footprint': encode_mask(mask)}],
        'region_briefs': [{'id': 'keep_region', 'lat': -20, 'lon': 80, 'radius_km': 300,
                           'text': 'Keep this coastline exactly as it is.'}]}
    (path / 'overrides.json').write_text(json.dumps(edits))
    return cfg, elevation, land, mask


def _twofold(cfg, *, tier):
    return dataclasses.replace(cfg, width=2*cfg.width, height=2*cfg.height), {}


def _stamp(path):
    return {str(item.relative_to(path)): hashlib.sha256(item.read_bytes()).hexdigest()
            for item in path.rglob('*') if item.is_file()}


def test_keep_ground_preparation_resamples_protection_and_bakes_once(tmp_path, monkeypatch):
    from world import resolution_upgrade
    from world.terrain_import import import_heightfield, _resize_float
    from world.sphere import Grid
    from world.terrain_snapshot import baked
    from world.terrain_protection import TerrainProtection
    monkeypatch.setattr(resolution_upgrade, 'enforce_studio_quality', _twofold)
    source = tmp_path / 'source'; cfg, heights, coast, mask = _source(source)
    before = _stamp(source)
    target = tmp_path / 'target'
    finer, plan = prepare_resolution_upgrade(str(source), str(target), 'target', terrain_mode='keep_ground')
    assert plan['terrain_mode'] == 'keep_ground'
    assert 'not new measured terrain' in plan['notice']
    assert finer.width == 360 and finer.height == 180
    assert finer.land_relief == 'generated'
    terrain = import_heightfield(finer, Grid(360, 180, finer.radius_km))
    from world.terrain_import import _confirmed_coast
    _land, expected, _moved = _confirmed_coast(coast, heights, heights,
        _resize_float(heights, 360, 180), Grid(360, 180, finer.radius_km))
    np.testing.assert_array_equal(terrain.elevation, expected)
    np.testing.assert_array_equal(terrain.land, coast.repeat(2, axis=0).repeat(2, axis=1))
    edits = json.loads((target / 'overrides.json').read_text())
    assert baked(edits['elevation_nudges'][0])
    keep = edits['elevation_nudges'][1]
    assert keep['footprint']['height'] == 180 and keep['footprint']['width'] == 360
    np.testing.assert_array_equal(decode_mask(keep['footprint'], (180, 360)), mask.repeat(2, axis=0).repeat(2, axis=1))
    protection = TerrainProtection.from_world(Grid(360, 180, finer.radius_km), str(target), edits['elevation_nudges'])
    np.testing.assert_array_equal(protection.values, terrain.elevation[protection.mask])
    assert _stamp(source) == before


@pytest.mark.parametrize('failure', ['missing_fields', 'grid', 'datum', 'bad_footprint', 'lake_grid', 'ocean_conflict'])
def test_invalid_ground_or_protection_is_refused_before_creating_target(tmp_path, monkeypatch, failure):
    from world import resolution_upgrade
    monkeypatch.setattr(resolution_upgrade, 'enforce_studio_quality', _twofold)
    source = tmp_path / 'source'; _source(source)
    if failure == 'missing_fields':
        np.savez(source / 'world_data.npz', elevation=np.zeros((90, 180)))
    elif failure == 'grid':
        np.savez(source / 'world_data.npz', elevation=np.zeros((45, 90)), land=np.zeros((45, 90), bool))
    elif failure == 'ocean_conflict':
        with np.load(source / 'world_data.npz') as saved:
            arrays = {key: saved[key].copy() for key in saved.files}
        arrays['elevation'][0, 0] = 10
        np.savez(source / 'world_data.npz', **arrays)
    elif failure == 'datum':
        config = json.loads((source / 'world_config.json').read_text()); config['sea_level_m'] = 50
        (source / 'world_config.json').write_text(json.dumps(config))
    else:
        edits = json.loads((source / 'overrides.json').read_text())
        edits['elevation_nudges'][1]['footprint']['width'] = 360 if failure == 'lake_grid' else -1
        (source / 'overrides.json').write_text(json.dumps(edits))
    target = tmp_path / 'target'; before = _stamp(source)
    with pytest.raises((ValueError, TypeError)):
        prepare_resolution_upgrade(str(source), str(target), 'target', terrain_mode='keep_ground')
    assert not target.exists() and _stamp(source) == before


def test_recipe_default_still_refuses_grid_bound_kept_terrain(tmp_path, monkeypatch):
    from world import resolution_upgrade
    monkeypatch.setattr(resolution_upgrade, 'enforce_studio_quality', _twofold)
    source = tmp_path / 'source'; _source(source)
    with pytest.raises(ValueError, match='keeps the saved heights'):
        resolution_upgrade_plan(str(source))
    with pytest.raises(ValueError, match='Terrain mode'):
        resolution_upgrade_plan(str(source), terrain_mode='invent_detail')


def test_actual_twofold_rebuild_holds_resampled_ground_coast_and_source(tmp_path, monkeypatch):
    from world import resolution_upgrade
    from world.override import resimulate_with_overrides
    from world.terrain_import import _resize_float
    monkeypatch.setenv('CARTOVOX_DATA_DIR', str(tmp_path / 'data'))
    monkeypatch.setattr(resolution_upgrade, 'enforce_studio_quality', _twofold)
    source = tmp_path / 'source'; cfg, heights, coast, _mask = _source(source)
    before = _stamp(source)
    target = tmp_path / 'target'
    finer, _plan = prepare_resolution_upgrade(str(source), str(target), 'target', terrain_mode='keep_ground')
    from world.terrain_import import import_heightfield
    from world.sphere import Grid
    expected = import_heightfield(finer, Grid(finer.width, finer.height, finer.radius_km)).elevation.copy()
    for repeat in range(2):
        resimulate_with_overrides('target', cfg.seed, 'balanced', {}, output_dir=str(target),
            register=False, name_continuity=True, local=False, reuse_checkpoint=False,
            log_callback=lambda *_: None)
        with np.load(target / 'world_data.npz', allow_pickle=False) as rebuilt:
            np.testing.assert_array_equal(rebuilt['elevation'], expected)
            np.testing.assert_array_equal(rebuilt['land'], coast.repeat(2, axis=0).repeat(2, axis=1))
            assert rebuilt['temp_annual'].shape == (180, 360)
    assert _stamp(source) == before



@pytest.mark.parametrize('requested,mode', [({}, 'recipe'), ({'terrain_mode':'keep_ground'}, 'keep_ground')])
def test_upgrade_route_queues_the_requested_mode_with_recipe_default(tmp_path, monkeypatch, requested, mode):
    from unittest.mock import patch
    from tests.test_studio_job_routes import _dispatch, WORLD_ID
    from world import resolution_upgrade
    monkeypatch.setattr(resolution_upgrade, 'enforce_studio_quality', _twofold)
    source = tmp_path / WORLD_ID; _cfg, _z, _land, _mask = _source(source)
    if mode == 'recipe':
        (source / 'overrides.json').write_text('{}')
    with patch('studio_routes.jobs.create_world_identity', return_value='new_world'):
        response, launcher = _dispatch(tmp_path, f'/api/worlds/{WORLD_ID}/upgrade-resolution', requested)
    assert response.status == 200, response.body
    assert response.body['resolution_upgrade']['terrain_mode'] == mode
    assert response.body['world_id'] == 'new_world' and not (tmp_path / 'new_world').exists()
    # A BuildTask (8b114d9c4) holds the runner and its spec; calling it
    # would build the world.
    from world import world_update_job_runners
    task = launcher.launches[0].runner
    assert task.function is world_update_job_runners.run_resolution_upgrade
    assert task.args[0].terrain_mode == mode


@pytest.mark.parametrize('value', ['wrong', None, [], {}])
def test_upgrade_route_rejects_invalid_modes_without_a_job(tmp_path, value):
    from tests.test_studio_job_routes import _dispatch, WORLD_ID
    source = tmp_path / WORLD_ID; _source(source)
    response, launcher = _dispatch(tmp_path, f'/api/worlds/{WORLD_ID}/upgrade-resolution', {'terrain_mode':value})
    assert response.status == 400 and not launcher.launches
