"""Saved samples, bounded windows and transport contracts for voxel terrain."""
import json
from pathlib import Path
from unittest.mock import patch

import numpy as np
import pytest

from world.voxels import FIELDS, MAX_DETAIL, MAX_SAMPLES, voxel_data
from studio_routes.world_read import dispatch_world_read_route


def make_world(tmp_path, shape=(36, 72)):
    path = tmp_path / 'world_voxels'
    path.mkdir(exist_ok=True)
    yy, xx = np.indices(shape)
    fields = {
        'elevation': (yy * shape[1] + xx).astype(float) - 1200,
        'biome_id': np.where(xx < shape[1] // 2, 9, 12),
        'is_river': xx == 4, 'lake': xx == 7,
        'realm': np.where(xx < shape[1] // 2, -1, 2),
        'temp_annual': np.full(shape, 17.25),
        'precip_annual': np.full(shape, 1100.5),
    }
    np.savez_compressed(path / 'world_data.npz', **fields)
    (path / 'world.json').write_text(json.dumps({'active_revision': 'r0001'}))
    return path, fields


def test_native_grid_preserves_values_orientation_and_does_not_write(tmp_path):
    path, fields = make_world(tmp_path)
    before = {p.name: p.read_bytes() for p in path.iterdir()}
    data = voxel_data(str(path))
    assert (data['height'], data['width']) == (36, 72)
    assert data['fields']['elevation'] == fields['elevation'].ravel().tolist()
    assert data['fields']['biome_id'] == fields['biome_id'].ravel().tolist()
    assert data['bounds'] == {'north': 90, 'south': -90, 'west': -180, 'east': 180}
    assert data['source_rows'] == list(range(36))
    assert data['active_revision'] == 'r0001'
    assert before == {p.name: p.read_bytes() for p in path.iterdir()}
    json.dumps(data, allow_nan=False)


@pytest.mark.parametrize("detail", [256, 384, 512, 768, 1024, 1536, 2048])
def test_large_grid_is_bounded_without_interpolating_classes(tmp_path, detail):
    path, fields = make_world(tmp_path, (400, 800))
    data = voxel_data(str(path), detail=detail)
    assert (data['height'], data['width']) == (min(400, detail // 2), min(800, detail))
    sample = fields['biome_id'][np.ix_(data['source_rows'], data['source_columns'])]
    assert data['fields']['biome_id'] == sample.ravel().tolist()
    assert set(data['fields']['biome_id']) == {9, 12}


def test_regional_window_wraps_dateline_and_never_invents_cells(tmp_path):
    path, fields = make_world(tmp_path)
    data = voxel_data(str(path), lat=0, lon=179, span=45, detail=256)
    assert data['bounds']['west'] < 180 < data['bounds']['east']
    columns = data['source_columns']
    assert any(a > b for a, b in zip(columns, columns[1:]))
    expected = fields['elevation'][np.ix_(data['source_rows'], columns)]
    assert data['fields']['elevation'] == expected.ravel().tolist()
    assert data['width'] < 20 and data['height'] < 20
    polar = voxel_data(str(path), lat=90, lon=-180, span=5)
    assert polar['bounds']['north'] == 90
    assert polar['source_rows'] == [0]


@pytest.mark.parametrize('kwargs', [
    {'detail': 0}, {'detail': 2049}, {'detail': 42.5}, {'detail': True},
    {'lat': float('nan')}, {'lat': 91}, {'lon': float('inf')}, {'lon': 181},
    {'span': 0}, {'span': 181}, {'span': float('nan')},
])
def test_request_limits_are_enforced_before_loading(tmp_path, kwargs):
    with pytest.raises(ValueError):
        voxel_data(str(tmp_path), **kwargs)


@pytest.mark.parametrize('field', FIELDS)
def test_invalid_saved_fields_return_useful_errors(tmp_path, field):
    path, fields = make_world(tmp_path)
    fields[field] = np.full((36, 72), np.nan)
    np.savez_compressed(path / 'world_data.npz', **fields)
    with pytest.raises(ValueError, match='Non-finite'):
        voxel_data(str(path))


def test_missing_mismatched_and_invalid_categorical_fields(tmp_path):
    path, fields = make_world(tmp_path)
    del fields['realm']
    np.savez_compressed(path / 'world_data.npz', **fields)
    with pytest.raises(ValueError, match='source fields'):
        voxel_data(str(path))
    fields['realm'] = np.zeros((1, 1))
    np.savez_compressed(path / 'world_data.npz', **fields)
    with pytest.raises(ValueError, match='Invalid saved'):
        voxel_data(str(path))
    fields['realm'] = np.zeros((36, 72))
    fields['biome_id'] = np.full((36, 72), 300)
    np.savez_compressed(path / 'world_data.npz', **fields)
    with pytest.raises(ValueError, match='biome_id identifiers'):
        voxel_data(str(path))


def test_endpoint_cache_errors_and_revision_race(tmp_path):
    path, _ = make_world(tmp_path)
    def get(query=None, world_id='world_voxels'):
        return dispatch_world_read_route(f'/api/worlds/{world_id}/voxels',
                                         query=query or {}, worlds_root=str(tmp_path))
    response = get()
    assert response.status == 200 and response.body_etag
    assert response.cache_control == 'private, no-cache, must-revalidate'
    assert get({'detail': ['256.5']}).status == 400
    assert get({'detail': ['512']}).status == 200
    assert get({'detail': ['2048']}).status == 200
    assert get({'detail': ['2049']}).status == 400
    assert get({'span': ['nan']}).status == 400
    assert get(world_id='..').status == 400
    assert get(world_id='missing').status == 404
    with patch('world.voxels._stamp', side_effect=[(1, 2, 3), (2, 2, 3)]):
        assert get().status == 409
    (path / 'world_data.npz').unlink()
    assert get().status == 404


def test_sampling_keeps_sub_centimeter_coast_crossings(tmp_path):
    path, fields = make_world(tmp_path)
    fields['elevation'][0, :2] = [.001, -.001]
    np.savez_compressed(path / 'world_data.npz', **fields)
    result = voxel_data(str(path))
    assert result['fields']['elevation'][:2] == [.001, -.001]


@pytest.mark.parametrize('field,value', [('biome_id', 2**32), ('realm', 2**32),
                                         ('realm', -2), ('lake', 256), ('is_river', -.5)])
def test_invalid_categories_cannot_wrap_into_valid_values(tmp_path, field, value):
    path, fields = make_world(tmp_path)
    fields[field] = np.full((36, 72), value)
    np.savez_compressed(path / 'world_data.npz', **fields)
    with pytest.raises(ValueError, match='Invalid saved'):
        voxel_data(str(path))


@pytest.mark.parametrize("shape", [(1024, 2048), (1500, 1500)])
def test_high_end_sampling_preserves_native_cells_and_caps_square_windows(tmp_path, shape):
    path, fields = make_world(tmp_path, shape)
    result = voxel_data(str(path), detail=MAX_DETAIL)
    assert max(result['width'], result['height']) <= MAX_DETAIL
    assert result['width'] * result['height'] <= MAX_SAMPLES
    assert result['requested_detail'] == MAX_DETAIL
    assert (result['window_height'], result['window_width']) == shape
    if shape[1] == 2048:
        assert (result['height'], result['width']) == shape
    else:
        assert result['height'] == result['width'] == 1448
    expected = fields['elevation'][np.ix_(result['source_rows'], result['source_columns'])]
    assert result['fields']['elevation'] == expected.ravel().tolist()


def test_frontend_and_backend_share_high_end_allocation_limits():
    import re
    source = (Path(__file__).resolve().parents[1] / 'web/voxel-geometry.js').read_text()
    assert int(re.search(r'detail: (\d+)', source)[1]) == MAX_DETAIL
    assert int(re.search(r'samples: (\d+)', source)[1]) == MAX_SAMPLES
