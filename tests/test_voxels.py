"""Saved samples, bounded windows and transport contracts for voxel terrain."""
import json
from pathlib import Path
from unittest.mock import patch

import numpy as np
import pytest

from world.biomes import BIOME_INDEX
from world.voxels import CONTENT_TYPE, DTYPES, FIELDS, MAGIC, MAX_DETAIL, MAX_SAMPLES, decode, encode, voxel_data
from studio_routes.world_read import dispatch_world_read_route


def sampled(values, name='elevation'):
    """What a saved field looks like after the transport cast."""
    return np.asarray(values).ravel().astype(DTYPES[name]).tolist()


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
    assert data['fields']['elevation'].tolist() == sampled(fields['elevation'])
    assert data['fields']['biome_id'].tolist() == fields['biome_id'].ravel().tolist()
    assert {name: array.dtype for name, array in data['fields'].items()} == {name: np.dtype(DTYPES[name]) for name in FIELDS}
    assert data['bounds'] == {'north': 90, 'south': -90, 'west': -180, 'east': 180}
    assert data['source_rows'] == list(range(36))
    assert data['active_revision'] == 'r0001'
    assert before == {p.name: p.read_bytes() for p in path.iterdir()}
    json.dumps({key: value for key, value in data.items() if key != 'fields'}, allow_nan=False)


@pytest.mark.parametrize("detail", [256, 384, 512, 768, 1024, 1536, 2048])
def test_large_grid_is_bounded_without_interpolating_classes(tmp_path, detail):
    path, fields = make_world(tmp_path, (400, 800))
    data = voxel_data(str(path), detail=detail)
    assert (data['height'], data['width']) == (min(400, detail // 2), min(800, detail))
    sample = fields['biome_id'][np.ix_(data['source_rows'], data['source_columns'])]
    assert data['fields']['biome_id'].tolist() == sample.ravel().tolist()
    assert set(data['fields']['biome_id'].tolist()) == {9, 12}


def test_regional_window_wraps_dateline_and_never_invents_cells(tmp_path):
    path, fields = make_world(tmp_path)
    data = voxel_data(str(path), lat=0, lon=179, span=45, detail=256)
    assert data['bounds']['west'] < 180 < data['bounds']['east']
    columns = data['source_columns']
    assert any(a > b for a, b in zip(columns, columns[1:]))
    expected = fields['elevation'][np.ix_(data['source_rows'], columns)]
    assert data['fields']['elevation'].tolist() == sampled(expected)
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
    assert response.content_type == CONTENT_TYPE and response.body[:8] == MAGIC
    assert decode(response.body)['fields']['elevation'].dtype == np.float32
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
    assert result['fields']['elevation'][:2].tolist() == sampled([.001, -.001])
    assert (result['fields']['elevation'][0] > 0) and (result['fields']['elevation'][1] < 0)
    # The wire format keeps the crossing too.
    assert decode(encode(result))['fields']['elevation'][:2].tolist() == sampled([.001, -.001])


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
    assert result['fields']['elevation'].tolist() == sampled(expected)


def test_frontend_and_backend_share_high_end_allocation_limits():
    import re
    source = (Path(__file__).resolve().parents[1] / 'web/voxel-geometry.js').read_text()
    assert int(re.search(r'detail: (\d+)', source)[1]) == MAX_DETAIL
    assert int(re.search(r'samples: (\d+)', source)[1]) == MAX_SAMPLES


def test_binary_transport_roundtrips_and_stays_small(tmp_path):
    path, fields = make_world(tmp_path)
    data = voxel_data(str(path))
    body = encode(data)
    assert body[:8] == MAGIC
    back = decode(body)
    for name in FIELDS:
        assert back['fields'][name].dtype == np.dtype(DTYPES[name])
        assert np.array_equal(back['fields'][name], data['fields'][name])
    assert {k: v for k, v in back.items() if k != 'fields'} == {k: v for k, v in data.items() if k != 'fields'}
    # 19 bytes per cell plus a small header: two million cells stay near 40 MB.
    assert len(body) < 36 * 72 * 20 + 2048
    # Fixture payloads may still carry plain lists; they are cast the same way.
    listed = {**data, 'fields': {k: v.tolist() for k, v in data['fields'].items()}}
    assert encode(listed) == body
    with pytest.raises(ValueError, match='match the sample grid'):
        encode({**data, 'fields': {**data['fields'], 'lake': [0]}})
    with pytest.raises(ValueError):
        decode(body[:-40])
    with pytest.raises(ValueError):
        decode(b'{"schema_version": 1}')


def test_elevation_precision_survives_the_float32_transport():
    values = np.array([8848.86, -10994.2, .001, -.001, 12.345])
    cast = np.asarray(values, dtype=np.float32)
    assert np.all(np.abs(cast - values) < 0.002)
    assert np.all(np.sign(cast) == np.sign(values))


def test_natural_terrain_carries_the_satellite_looks_ground(tmp_path):
    """Natural terrain in 3D is the Satellite look's ground colour at each
    sampled cell, and it travels in the packed body beside the fields."""
    from world.satellite import native_inputs
    from world.voxels import COLOUR_FIELDS
    path, fields = make_world(tmp_path)
    land = fields['elevation'] > 0
    np.savez_compressed(path / 'world_data.npz', **fields, land=land)
    data = voxel_data(str(path), detail=48)
    albedo = native_inputs(str(path))['albedo']
    expected = np.clip(np.rint(albedo[np.ix_(data['source_rows'], data['source_columns'])]), 0, 255)
    for channel, name in enumerate(COLOUR_FIELDS):
        assert data['fields'][name].dtype == np.uint8
        assert data['fields'][name].tolist() == expected[..., channel].ravel().astype(int).tolist()
    back = decode(encode(data))
    for name in COLOUR_FIELDS:
        assert np.array_equal(back['fields'][name], data['fields'][name])


def make_flat_world(tmp_path, *, edge='ring', shape=(24, 60), level=1200.0):
    """A saved flat-world folder (a ring, doughnut or flat sheet)."""
    path = tmp_path / f'world_flat_{edge}'
    path.mkdir(exist_ok=True)
    yy, xx = np.indices(shape)
    fields = {
        'elevation': np.full(shape, float(level)) + yy * 10.0,
        # A flat world saves open water as -1, not the palette's ocean id.
        'biome_id': np.where(xx < shape[1] // 2, -1, 9).astype(np.int16),
        'is_river': np.zeros(shape, bool),
        'lake': np.zeros(shape, bool),
        'realm': np.full(shape, -1, np.int16),
        'temp_annual': np.full(shape, 17.25),
        'precip_annual': np.full(shape, 1100.5),
        'land': xx >= shape[1] // 2,
        'flat_inside': np.ones(shape, bool),
    }
    np.savez_compressed(path / 'world_data.npz', **fields)
    (path / 'flat_world.json').write_text(json.dumps({
        'edge': edge, 'grid': {'width': shape[1], 'height': shape[0], 'cell_km': 200.0}}))
    (path / 'world.json').write_text(json.dumps({'active_revision': 'flat-r0001'}))
    return path, fields


def test_flat_sheet_samples_its_whole_archive_and_names_open_water(tmp_path):
    path, fields = make_flat_world(tmp_path)
    data = voxel_data(str(path))
    assert data['shape'] == 'flat' and data['edge'] == 'ring'
    assert data['horizontal_span_km'] == 200.0 * max(fields['elevation'].shape)
    # A sheet is not a globe: the whole archive is the sample.
    assert (data['height'], data['width']) == fields['elevation'].shape
    assert data['bounds'] == {'north': 90, 'south': -90, 'west': -180, 'east': 180}
    biome = np.asarray(data['fields']['biome_id'])
    assert biome.min() == BIOME_INDEX['ocean']
    assert set(biome.tolist()) == {BIOME_INDEX['ocean'], 9}
    assert {row['id'] for row in data['biomes']} >= set(biome.tolist())
    # A globe sample still carries neither shape nor edge.
    globe, _ = make_world(tmp_path)
    assert 'shape' not in voxel_data(str(globe))


def test_ring_system_serves_the_active_ring_as_the_world_it_was_opened_as(tmp_path):
    from studio_routes.registry import FAMILIES
    from world.ring_system import ring_dir, set_active_ring

    root = tmp_path / 'world_rings'
    root.mkdir()
    rings = {}
    for ring_id, level in (('primary', 800.0), ('outer', 2600.0)):
        sheet = root / 'rings' / ring_id
        sheet.mkdir(parents=True)
        yy, xx = np.indices((24, 60))
        fields = {
            'elevation': np.full((24, 60), level) + yy,
            'biome_id': np.full((24, 60), 9, np.int16),
            'is_river': np.zeros((24, 60), bool), 'lake': np.zeros((24, 60), bool),
            'realm': np.full((24, 60), -1, np.int16),
            'temp_annual': np.full((24, 60), 12.0),
            'precip_annual': np.full((24, 60), 900.0),
            'land': np.ones((24, 60), bool), 'flat_inside': np.ones((24, 60), bool),
        }
        np.savez_compressed(sheet / 'world_data.npz', **fields)
        (sheet / 'flat_world.json').write_text(json.dumps({'edge': 'ring'}))
        (sheet / 'world.json').write_text(json.dumps({'active_revision': f'ring-{ring_id}'}))
        rings[ring_id] = sheet
    (root / 'world.json').write_text(json.dumps({'active_revision': 'root-r0001'}))
    # The root carries the primary ring's light card, as a built system does
    # (world/ring_system.py sync_primary_root); its large archives stay in
    # the ring folders.
    (root / 'flat_world.json').write_text(json.dumps({'edge': 'ring'}))
    (root / 'ring_system.json').write_text(json.dumps({
        'schema_version': 1, 'name': 'Two rings', 'primary_ring_id': 'primary',
        'active_ring_id': 'primary',
        'rings': [{'id': 'primary', 'name': 'Inner', 'role': 'primary'},
                  {'id': 'outer', 'name': 'Outer', 'role': 'outer'}]}))
    family = FAMILIES['world_read']

    def served(query=None):
        response = family.dispatch('/api/worlds/world_rings/voxels',
                                   worlds_root=str(tmp_path), query=query or {'detail': ['96']})
        assert response.content_type == CONTENT_TYPE, getattr(response, 'body', None)
        return decode(response.body)

    primary = served()
    assert primary['world_id'] == 'world_rings'
    assert primary['active_revision'] == 'root-r0001'
    assert primary['shape'] == 'flat' and primary['edge'] == 'ring'
    assert float(primary['fields']['elevation'].min()) == 800.0

    # The ring picked on the World map is the ring the viewer reads.
    set_active_ring(str(root), 'outer')
    outer = served()
    assert float(outer['fields']['elevation'].min()) == 2600.0
    assert ring_dir(str(root), 'outer') == str(rings['outer'])
    # An explicit ring query answers that sheet without changing the pick.
    set_active_ring(str(root), 'primary')
    explicit = served({'detail': ['96'], 'ring': ['outer']})
    assert float(explicit['fields']['elevation'].min()) == 2600.0
    # And a single flat world (no system) keeps its own identity too.
    flat, _ = make_flat_world(tmp_path, edge='torus')
    single = family.dispatch('/api/worlds/world_flat_torus/voxels',
                             worlds_root=str(tmp_path), query={'detail': ['96']})
    assert single.content_type == CONTENT_TYPE
    assert decode(single.body)['edge'] == 'torus'
    assert decode(single.body)['world_id'] == 'world_flat_torus'
