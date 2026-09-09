import json

import numpy as np
import pytest

from world.terrain_interchange import (
    geojson_field, land_features, mesh_field, mesh_triangles, export_mesh,
)
from world.import_workshop import read_source, inspect, prepare_generation


def test_geojson_holes_features_and_generation():
    ring = [[-90, -45], [90, -45], [90, 45], [-90, 45], [-90, -45]]
    hole = [[-20, -10], [-20, 10], [20, 10], [20, -10], [-20, -10]]
    data = json.dumps({'type': 'FeatureCollection', 'features': [
        {'type': 'Feature', 'properties': {}, 'geometry': {'type': 'Polygon', 'coordinates': [ring, hole]}},
        {'type': 'Feature', 'properties': {}, 'geometry': {'type': 'Point', 'coordinates': [0, 0]}},
    ]}).encode()
    field = geojson_field(data)
    assert field[256, 512] == 0
    assert field[256, 320] == 1
    assert field[0, 0] == 0
    assert read_source(data, 'map.geojson')['kind'] == 'numeric-grid'
    result = inspect(data, 'map.geojson')
    assert result['using_kind'] == 'land-water'
    assert result['preview_data_url'].startswith('data:image/png;base64,')
    assert prepare_generation(data, 'map.geojson')


@pytest.mark.parametrize('kind', ['obj', 'stl'])
def test_saved_mesh_export_reimports_elevations(tmp_path, kind):
    elevation = np.array([[-50., 100., 300.], [-50., 100., 300.]])
    np.savez(tmp_path / 'world_data.npz', elevation=elevation)
    path = export_mesh(str(tmp_path), kind)
    data = open(path, 'rb').read()
    triangles = mesh_triangles(data, '.' + kind)
    assert len(triangles) >= 4
    field = mesh_field(data, '.' + kind, width=3)
    assert np.allclose(field[0], elevation[0])
    assert np.allclose(field[-1], elevation[-1])
    source = read_source(data, 'terrain.' + kind)
    assert source['kind'] == 'elevation-metres'
    assert inspect(data, 'terrain.' + kind)['using_kind'] == 'elevation-metres'


def test_obj_negative_slash_indices_and_ascii_stl():
    obj = b'v 0 0 -10\nv 1 0 10\nv 0 1 20\nf -3/1 -2/2 -1/3\n'
    tri = mesh_triangles(obj, '.obj')
    stl = ('solid terrain\nfacet normal 0 0 1\nouter loop\n' + ''.join(
        'vertex %s %s %s\n' % tuple(v) for v in tri[0]) + 'endloop\nendfacet\nendsolid terrain').encode()
    assert np.array_equal(mesh_triangles(stl, '.stl'), tri)
    field = mesh_field(obj, '.obj', width=16)
    assert field[-1, 0] == -10
    assert field[0, -1] < 0  # Outside the triangle stays water.


@pytest.mark.parametrize('data,extension', [
    (b'v nan 0 1\nv 1 0 1\nv 0 1 1\nf 1 2 3', '.obj'),
    (b'v 0 0 1\nf 0 1 2', '.obj'),
    (b'v 0 0 1\nv 1 0 1\nv 2 0 1\nf 1 2 3', '.obj'),
    (b'solid invalid', '.stl'),
])
def test_invalid_mesh_refused(data, extension):
    with pytest.raises(ValueError):
        mesh_field(data, extension)


def test_geojson_points_alone_refused():
    with pytest.raises(ValueError, match='land outlines'):
        geojson_field(b'{"type":"Point","coordinates":[0,0]}')


def test_exported_land_outline_roundtrip():
    land = np.zeros((16, 32), dtype=bool)
    land[4:12, 8:24] = True
    land[6:9, 11:14] = False
    data = json.dumps(land_features(land)).encode()
    restored = geojson_field(data, width=32, height=16)
    assert np.array_equal(restored.astype(bool), land)


@pytest.mark.parametrize('kind', ['geojson', 'stl', 'obj'])
def test_drawing_save_action_can_be_inspected_and_prepared(tmp_path, kind):
    import base64
    import io
    from PIL import Image
    from studio_routes.actions import dispatch_action_route
    from studio_routes.jobs import _terrain_upload
    field = np.full((32, 64), 30, dtype=np.uint8)
    field[8:24, 16:48] = 200
    stream = io.BytesIO()
    Image.fromarray(field).save(stream, format='PNG')
    result = dispatch_action_route('/api/world-canvas/export', body={
        'format': kind, 'data_url': 'data:image/png;base64,' + base64.b64encode(stream.getvalue()).decode(),
    }, context={})
    assert result.status == 200
    assert result.body['name'].endswith('.' + kind)
    data = base64.b64decode(result.body['data_url'].split(',', 1)[1])
    reading = inspect(data, result.body['name'])
    upload = dict(result.body, interpretation={
        'confirmed': True, 'kind': reading['using_kind'], 'sea_level': .5,
    })
    assert _terrain_upload(upload, str(tmp_path))


def test_save_action_rejects_unsupported_and_invalid_data():
    from studio_routes.actions import dispatch_action_route
    for body in ({'format': 'exe'}, {'format':'obj', 'data_url':'bad'},
                 {'format':'stl', 'data_url':'data:image/png;base64,invalid!'}):
        result = dispatch_action_route('/api/world-canvas/export', body=body, context={})
        assert result.status == 400


@pytest.mark.parametrize('kind', ['geojson', 'obj', 'stl'])
def test_saved_export_route_returns_download_for_existing_world(tmp_path, kind):
    from studio_routes.world_exports import dispatch_world_export_route
    from studio_routes.parsers import FileResponse
    world = tmp_path / 'world_test'
    world.mkdir()
    land = np.zeros((8, 16), dtype=bool)
    land[2:6, 4:12] = True
    np.savez(world / 'world_data.npz', elevation=np.where(land, 100., -100.), land=land)
    if kind == 'geojson':
        (world / 'world_features.geojson').write_text(json.dumps({
            'type':'FeatureCollection','features':[{'type':'Feature','properties':{'name':'Keep me'},
                                                  'geometry':{'type':'Point','coordinates':[0,0]}}]}))
    response = dispatch_world_export_route('/api/worlds/world_test/export/' + kind,
                                          query={}, worlds_root=str(tmp_path))
    assert isinstance(response, FileResponse)
    assert response.download_name.endswith('.' + kind)
    data = open(response.path, 'rb').read()
    if kind == 'geojson':
        assert any(f['properties'].get('name') == 'Keep me' for f in json.loads(data)['features'])
        assert np.array_equal(geojson_field(data, 16, 8).astype(bool), land)
    else:
        assert len(mesh_triangles(data, '.' + kind)) > 0
