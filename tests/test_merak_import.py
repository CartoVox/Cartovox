"""Bounded format decoding, projection geography and real import preparation."""
import base64
import json
import struct

import numpy as np
import pytest

from world import merak_import as merak
from world.import_workshop import inspect, prepare_generation, read_source
from tests.merak_fixtures import encoded, map_bytes, map_document


@pytest.mark.parametrize('mode', ['D', 'H', 'h', 'R', 'W'])
def test_all_documented_encodings_and_negative_delta_wrap(mode):
    samples = np.array([0, 255, 3, 3, 130, 56, 55] * 80, dtype=np.float32)
    assert np.array_equal(merak.decode_height(encoded(samples, mode), samples.size), samples)
    value, _ = map_document(mode=mode)
    grid, meta = merak.field(json.dumps(value).encode())
    assert grid.shape == (64,128) and grid.min() < 0 < grid.max()
    assert meta['document_version'] == 2


@pytest.mark.parametrize('projection', ['equirect', 'natural1', 'mercator'])
def test_reprojection_places_equator_features_and_reports_missing_caps(projection):
    grid, meta = merak.field(map_bytes(projection=projection))
    assert grid[32,64] > 0  # geographic origin stays in the authored land rectangle
    assert grid[0,64] < 0
    if projection != 'mercator':
        assert grid[32,0] < 0
    else:
        # This fixture's wide rectangle covers the Mercator sphere's entire
        # square inside the canvas; its edge must not become invented water.
        assert grid[32,0] > 0
    assert meta['polar_caps_missing'] == (projection == 'mercator')


def test_projection_canvas_margins_are_not_stretched_into_land():
    value, heights = map_document(blobs=False)
    heights[:] = 30
    heights[:, :2] = heights[:, -2:] = 150  # outside equirectangular sphere
    value['doc']['terrain']['height'] = encoded(heights)
    grid, _ = merak.field(json.dumps(value).encode())
    assert np.all(grid < 0)


def test_hypsometry_preserves_datum_and_documented_extremes():
    values = merak.metres(np.array([0,55.5,56,56.5,57,255]))
    assert values[0] == -11000 and values[-1] == pytest.approx(8849)
    assert values[1] < 0 and np.all(values[2:5] > 0)


def test_hypsometry_matches_public_editor_reference_values():
    # Outputs from the published editor's conversion, not our fixture encoder.
    # Signed millimetres deliberately distinguish its zero-height coast cases.
    samples = [0, 28, 55, 55.5, 56, 56.5, 57, 129.25, 228, 229, 255]
    expected = [-11000, -2269.230769230769, -16.836734693877645, -.001,
                .20406081012141622, .051015202530354055, .001,
                1065.2101826344249, 5966.94214876033, 6056.596651314578, 8849]
    np.testing.assert_allclose(merak.metres(samples), expected, atol=.005, rtol=0)


@pytest.mark.parametrize('encoded_data,cells', [
    ('D'+base64.b64encode(b'\x01\x00').decode(),1),
    ('R'+base64.b64encode(b'\x00\x08').decode(),1),
    ('H'+base64.b64encode(struct.pack('<BH',2,3000)).decode(),1),
    ('h'+base64.b64encode(struct.pack('<H',9000)).decode(),1),
    ('W!bad',1), ('QAAAA',1), ('WAA==',2),
])
def test_corrupt_runs_dimensions_base64_and_ranges_refuse(encoded_data,cells):
    with pytest.raises(ValueError):
        merak.decode_height(encoded_data,cells)


@pytest.mark.parametrize('change,message', [
    (lambda v:v.update(version=99), 'version'),
    (lambda v:v['doc'].update(terrain=None), 'no terrain'),
    (lambda v:v['doc']['terrain'].update(w=900000), 'cells'),
    (lambda v:v['doc'].update(terrainProj='mystery'), 'projection'),
    (lambda v:v['doc']['meta'].update(region=True), 'region'),
    (lambda v:v['blobs'].clear(), 'blob'),
])
def test_unsupported_or_broken_documents_refuse(change,message):
    value,_=map_document();change(value)
    with pytest.raises(ValueError,match=message):
        merak.field(json.dumps(value).encode())


def test_features_enter_native_geometry_and_omissions_are_visible():
    data=map_bytes()
    geometry=merak.read_bytes(data)
    assert geometry['cities'][0]['name']=='Fixture Harbour'
    assert geometry['cities'][0]['kind']=='capital'
    assert geometry['realms'][0]['name']=='Fixture Kingdom'
    assert geometry['labels'][0]['lon']==20
    assert len(geometry['rivers'])==len(geometry['roads'])==1
    result=inspect(data,'fixture.warmap',complete_world=False)
    assert result['using_kind']=='elevation-metres'
    assert result['geojson_geometry']['source']=='merak'
    assert result['geojson_geometry']['carried']['cities']==1
    omitted=json.dumps(result['report']['not_carried'])
    assert 'Merak' in omitted and 'lore' in omitted and 'units' in omitted
    prepared=prepare_generation(data,'fixture.warmap.json',complete_world=False)
    assert prepared['extension']=='.npz'
    assert prepared['report']['merak']['world_name']=='Merak fixture coast'
    assert 'Left out of the Merak map' in json.dumps(prepared['report']['import_report'])
    import io
    with np.load(io.BytesIO(prepared['data'])) as saved:
        assert 'authored_land' in saved.files


def test_bare_legacy_document_and_plain_json_are_recognised():
    value,_=map_document(blobs=False)
    bare=json.dumps(value['doc']).encode()
    assert read_source(bare,'legacy.json')['merak']['document_version'] is None
    assert merak.read_bytes(b'{"unrelated":42}') is None


def test_invalid_geometry_refuses_before_native_normalisers():
    value,_=map_document()
    value['doc']['riverPaths']={'not':'an array'}
    with pytest.raises(ValueError,match='array'):
        merak.read_bytes(json.dumps(value).encode())


def test_generation_upload_and_replication_keep_merak_geometry_identity(tmp_path):
    from studio_routes.jobs import _terrain_upload
    from world import recipe_roads
    upload={'name':'original.warmap', 'data_url':'data:application/json;base64,'
            +base64.b64encode(map_bytes()).decode(),
            'interpretation':{'confirmed':True,'outcome':'as_supplied'}}
    prepared=_terrain_upload(upload,str(tmp_path))
    drawn=prepared['preparation']['report']['drawn_canvas']
    assert drawn['source']=='merak'
    assert (drawn['city_count'],drawn['realm_count'],drawn['river_count'],
            drawn['road_count'],drawn['label_count'])==(1,1,1,1,1)
    assert drawn['world_name']=='Merak fixture coast'
    upload['drawn']=drawn
    replicated=_terrain_upload(upload,str(tmp_path))['preparation']['report']['drawn_canvas']
    assert replicated==drawn
    assert recipe_roads.ORIGINS['merak']==('merak','your imported Merak map')


def test_current_4096_column_grid_and_blob_references_stay_bounded():
    # Current native whole-world dimensions; a uniform RLE height grid keeps
    # the fixture tiny while exercising actual allocation/resampling bounds.
    width,height=4096,1976
    cells=width*height
    runs,tail=divmod(cells,255)
    packed=struct.pack('<BH',255,130*32)*runs
    if tail:
        packed+=struct.pack('<BH',tail,130*32)
    value={'app':'merak','version':2,'doc':{
        'meta':{'custom':True},'terrainProj':'equirect',
        'terrain':{'w':width,'h':height,'height':{'$blob':'h'}}},
        'blobs':{'h':'H'+base64.b64encode(packed).decode()}}
    grid,meta=merak.field(json.dumps(value).encode())
    assert grid.shape==(512,1024) and np.all(grid>0)
    assert meta['source_grid']==[height,width]
