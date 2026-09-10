"""Protected sculpt areas preserve edit order without claiming frozen simulation."""
import json
import numpy as np
import pytest
from world.override import (apply_elevation_nudges, sculpt_protection_mask,
                            save_world_overrides, get_world_overrides)
from world.sphere import Grid
from world.sculpt_preview import calculate_delta
from world.terrain_footprint import encode_mask
from tests.test_sculpt_preview import _world, _fingerprints


def protect(**changes):
    return dict(mode='protect', lat=0, lon=179, radius_km=800, **changes)


@pytest.mark.parametrize('mode', ['delta', 'smooth', 'flatten', 'coast', 'basin',
                                  'plateau', 'island', 'roughen',
                                  'footprint_delta', 'footprint_target', 'footprint_smooth'])
def test_later_operations_preserve_exact_samples_and_change_outside(mode):
    grid = Grid(144, 72, 6100)
    original = np.random.default_rng(12).normal(0, 100, (72, 144))
    protection = protect()
    mask = sculpt_protection_mask(grid, protection)
    op = dict(mode=mode, lat=0, lon=179, radius_km=800, delta_m=1500,
              strength=.8, target_m=900)
    if mode.startswith('footprint_'):
        op['footprint'] = encode_mask(np.ones(original.shape, dtype=bool))
    result = apply_elevation_nudges(grid, original, [protection, op])
    np.testing.assert_array_equal(result[mask], original[mask])
    assert np.any(result[~mask] != original[~mask])
    assert mask[:, 0].any() and mask[:, -1].any()


def test_order_overlap_disable_and_saved_replay(tmp_path):
    grid = Grid(144, 72, 6100)
    original = np.zeros((72, 144))
    brush = dict(mode='delta', lat=0, lon=179, radius_km=800, delta_m=1500)
    p = protect()
    mask = sculpt_protection_mask(grid, p)
    earlier = apply_elevation_nudges(grid, original, [brush])
    ops = [brush, p, brush, {**p, 'lon': 175}, brush]
    save_world_overrides(str(tmp_path), {'elevation_nudges': ops})
    result = apply_elevation_nudges(grid, original,
                                  get_world_overrides(str(tmp_path))['elevation_nudges'])
    np.testing.assert_array_equal(result[mask], earlier[mask])
    disabled = apply_elevation_nudges(grid, original, [{**p, 'enabled': False}, brush])
    np.testing.assert_array_equal(disabled, earlier)
    assert not original.any()


@pytest.mark.parametrize('changes', [{'lat': 91}, {'lon': 181}, {'radius_km': 801},
                                    {'radius_km': 0}, {'lat': float('nan')},
                                    {'radius_km': float('inf')}, {'lat': None}])
def test_invalid_protection_is_rejected(changes):
    grid = Grid(12, 6, 6100)
    with pytest.raises(ValueError):
        apply_elevation_nudges(grid, np.zeros((6, 12)), [{**protect(), **changes}])


def test_polar_protection():
    grid = Grid(144, 72, 6100)
    mask = sculpt_protection_mask(grid, {**protect(), 'lat': 90})
    assert mask[0].all()
    assert not mask[36].any()


def test_preview_honours_saved_protections_without_replaying_saved_brushes(tmp_path):
    world = _world(tmp_path)
    brush = dict(mode='delta', lat=0, lon=179, radius_km=800, delta_m=1500)
    p = protect()
    save_world_overrides(str(world), {'elevation_nudges': [brush, p]})
    before = _fingerprints(world)
    grid, original, delta = calculate_delta(str(world), [brush])
    expected = apply_elevation_nudges(grid, original, [p, brush]) - original
    np.testing.assert_array_equal(delta, expected)
    assert _fingerprints(world) == before
    mask = sculpt_protection_mask(grid, p)
    assert not delta[mask].any()
    assert delta[~mask].any()
    save_world_overrides(str(world), {'elevation_nudges': [{**p, 'enabled': False}]})
    _, _, unprotected = calculate_delta(str(world), [brush])
    assert unprotected[mask].any()


def test_job_rejects_invalid_protection_before_launch(tmp_path):
    from tests.test_studio_job_routes import _world as job_world, _dispatch, WORLD_ID
    world = job_world(tmp_path)
    before = _fingerprints(world)
    response, launcher = _dispatch(tmp_path, f'/api/worlds/{WORLD_ID}/resimulate',
        {'overrides': {'elevation_nudges': [{**protect(), 'radius_km': 900}]}})
    assert response.status == 400
    assert launcher.launches == []
    assert _fingerprints(world) == before
