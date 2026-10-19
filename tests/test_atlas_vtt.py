"""Native collection interchange, exact geometry and recoverable scene imports."""
import base64
import hashlib
import io
import json
import zipfile

from PIL import Image
import pytest

from world import atlas_vtt, atlas_vtt_import, scene_projects, map_documents
from world.vtt_export import scene_features
from studio_routes.actions import post_vtt_export
from studio_routes.scenes import dispatch_scene_route


def picture(size=(800, 400)):
    output = io.BytesIO()
    Image.new('RGB', size, '#cab89d').save(output, format='PNG')
    return output.getvalue()


def features():
    rows = []
    for kind, start, end, state in [('wall', [0, 0], [20, 0], None),
        ('door', [4, 6], [8, 6], 'locked'), ('door', [12, 2], [12, 6], 'open'),
        ('door', [14, 2], [18, 2], 'secret'), ('fence', [1, 8], [6, 8], None)]:
        rows.append(dict(type='Feature', properties=dict(kind=kind, door_state=state),
                         geometry=dict(type='LineString', coordinates=[start, end])))
    return dict(type='FeatureCollection', features=rows)


def native_bundle(*, mutate=None):
    native = atlas_vtt.geometry(features(), picture(), name='Vault cave', square=1,
        extent=(0, 0, 20, 10), lights=[dict(x=5, y=5, radius_m=2, color='#ffd58a', intensity=.8)])
    if mutate:
        mutate(native)
    return atlas_vtt.collection(picture(), native, name='Vault cave', identity='test-cave',
        notes=[dict(key='gate', name='Secret entrance', text='GM only\n\nDo not wake the wyrm.')],
        pins=[dict(journal='gate', text='Secret entrance', x=250, y=180)])


def opened(raw):
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        manifest = json.loads(archive.read('manifest.json'))
        path = next(row['vaultPath'] for row in manifest['files'] if row['role'] == 'scene-map')
        state = json.loads(archive.read('files/' + path))['state']
        return manifest, state, path


def rewrite(raw, transform):
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        files = {name: archive.read(name) for name in archive.namelist()}
    transform(files)
    output = io.BytesIO()
    with zipfile.ZipFile(output, 'w', zipfile.ZIP_DEFLATED) as archive:
        for name, data in files.items():
            archive.writestr(name, data)
    return output.getvalue()


def encoded(raw):
    return base64.b64encode(raw).decode()


def test_native_scene_uses_real_pixels_and_preserves_door_states():
    raw = native_bundle()
    manifest, native, path = opened(raw)
    assert manifest['format'] == 6 and native['schema'] == 'atlas-vtt' and native['version'] == 4
    assert native['grid']['size'] == 40 and native['grid']['unitDistanceOverride'] == 1
    walls = list(native['objects']['walls'].values())
    assert len(walls) == 4  # No movement-only fence masquerading as an Atlas sight wall.
    assert walls[0]['p1'] == dict(x=0., y=0.) and walls[0]['p2'] == dict(x=800., y=0.)
    assert walls[1]['p1'] == dict(x=160., y=240.) and walls[1]['p2'] == dict(x=320., y=240.)
    assert (walls[1]['closed'], walls[1]['locked']) == (True, True)
    assert not walls[2]['closed'] and walls[3]['type'] == 'secret-door'
    lamp = next(iter(native['objects']['lights'].values()))
    assert lamp['x'] == 200 and lamp['emission']['dim'] == 2 and lamp['hidden']
    pin = next(iter(native['objects']['pins'].values()))
    assert pin['gmOnly'] and (pin['x'], pin['y']) == (250., 180.)
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        assert archive.testzip() is None
        assert 'Do not wake the wyrm' in archive.read('files/' + pin['notePath']).decode()
        for row in manifest['files']:
            assert atlas_vtt_import.safe_path(row['vaultPath'])
            assert hashlib.sha256(archive.read('files/' + row['vaultPath'])).hexdigest() == row['sha256']
        assert archive.read('files/' + native['background']) == picture()
    assert atlas_vtt_import.inspect(encoded(raw))['scenes'] == [dict(name='Vault cave', path=path)]


def test_native_import_roundtrips_walls_doors_lights_and_backup(tmp_path, monkeypatch):
    monkeypatch.setattr(scene_projects, 'data_root', lambda: str(tmp_path))
    raw = native_bundle()
    _, _, path = opened(raw)
    response = dispatch_scene_route('POST', '/api/scenes/import-atlas', body=dict(archive=encoded(raw), scene_path=path))
    assert response.status == 201
    scene = response.body['scene']
    folder = scene_projects.resolve(scene['id'])
    appearance = map_documents.read_document(folder, 'composition')['settings']['appearance']
    assert appearance['scene']['columns'] == 20 and appearance['scene']['cell_size'] == 1
    assert len(appearance['objects']) == 4
    assert appearance['lighting']['lights'][0]['radius'] == 10
    assert not appearance['lighting']['enabled']  # Baked input lights stay off.
    geometry, extent, _, _ = scene_features(appearance)
    assert extent == (0., 0., 20., 10.)
    for wanted, actual in zip(features()['features'][:4], geometry['features']):
        for a, b in zip(actual['geometry']['coordinates'], wanted['geometry']['coordinates']):
            assert a == pytest.approx(b)
        if wanted['properties']['kind'] == 'door':
            assert actual['properties']['door_state'] == wanted['properties']['door_state']
    source = atlas_vtt_import.read(folder)
    assert base64.b64decode(source['archive']) == raw
    assert source['notes'][0]['x'] == 31.25 and source['notes'][0]['y'] == 45
    restored = scene_projects.import_backup(encoded(scene_projects.export_backup(scene['id'])))
    assert restored['id'] != scene['id'] and restored['atlas_vtt_source']
    assert atlas_vtt_import.read(scene_projects.resolve(restored['id'])) == source
    result = post_vtt_export(dict(format='atlas', scene_id=scene['id'], image_data_url='data:image/png;base64,' + encoded(picture())), {}, {})
    assert result.status == 200 and result.body['name'].endswith('.atlas-collection.zip')
    _, back, _ = opened(base64.b64decode(result.body['data_url'].split(',')[1]))
    assert len(back['objects']['walls']) == 4 and len(back['objects']['lights']) == 1 and len(back['objects']['pins']) == 1


def test_unconverted_atlas_data_is_retained_and_explained(tmp_path, monkeypatch):
    monkeypatch.setattr(scene_projects, 'data_root', lambda: str(tmp_path))
    def change(native):
        native['objects']['tokens']['hero'] = dict(id='hero', kind='token', x=7, y=8)
        native['objects']['walls']['one-way'] = dict(id='one-way', kind='wall', type='solid', direction='left', p1=dict(x=1, y=1), p2=dict(x=5, y=5))
        native['grid'].update(offsetX=12, size=39.5)
    raw = native_bundle(mutate=change)
    _, _, path = opened(raw)
    scene = atlas_vtt_import.import_scene(encoded(raw), path)
    folder = scene_projects.resolve(scene['id'])
    doc = map_documents.read_document(folder, 'composition')
    assert doc['settings']['appearance']['scene']['grid'] == 'none'
    source = atlas_vtt_import.read(folder)
    assert any('2 Atlas elements' in warning for warning in source['warnings'])
    assert any('offset' in warning for warning in source['warnings'])
    assert base64.b64decode(source['archive']) == raw


@pytest.mark.parametrize('change,match', [
    (lambda files: files.__setitem__('../escape', b'bad'), 'unsafe'),
    (lambda files: files.__setitem__('files/CartoVox/.obsidian/plugins.js', b'bad'), 'unsafe'),
    (lambda files: files.__setitem__(next(key for key in files if key.endswith('.png')), b'changed'), 'checksum'),
    (lambda files: files.__setitem__('manifest.json', b'{"format":99}'), 'manifest'),
])
def test_bad_collection_never_creates_a_scene(tmp_path, monkeypatch, change, match):
    monkeypatch.setattr(scene_projects, 'data_root', lambda: str(tmp_path))
    raw = rewrite(native_bundle(), change)
    result = dispatch_scene_route('POST', '/api/scenes/import-atlas', body=dict(archive=encoded(raw)))
    assert result.status == 400 and match in result.body['error']
    assert not scene_projects.root().exists()


def test_inspection_does_not_create_and_failed_link_leaves_no_project(tmp_path, monkeypatch):
    monkeypatch.setattr(scene_projects, 'data_root', lambda: str(tmp_path))
    raw = native_bundle()
    report = dispatch_scene_route('POST', '/api/scenes/import-atlas', body=dict(archive=encoded(raw)))
    assert report.status == 200 and not scene_projects.root().exists()
    monkeypatch.setattr('world.scene_links.choose', lambda _: (_ for _ in ()).throw(ValueError('Missing world')))
    result = dispatch_scene_route('POST', '/api/scenes/import-atlas', body=dict(archive=encoded(raw),
        scene_path=report.body['scenes'][0]['path'], link={'world_id': 'missing'}))
    # Creating takes the library lock, which initialises the empty namespace
    # first; a refused link leaves nothing in it: no scene, staging or trash.
    library = scene_projects.root()
    assert result.status == 400
    assert not library.exists() or not any(library.iterdir())


def test_missing_source_cannot_be_laundered_through_backup(tmp_path, monkeypatch):
    monkeypatch.setattr(scene_projects, 'data_root', lambda: str(tmp_path))
    raw = native_bundle()
    scene = atlas_vtt_import.import_scene(encoded(raw), opened(raw)[2])
    backup = scene_projects.export_backup(scene['id'])
    damaged = rewrite(backup, lambda files: files.pop('atlas-vtt-source.json'))
    with pytest.raises(ValueError, match='missing its Atlas'):
        scene_projects.import_backup(encoded(damaged))
    assert len(list(scene_projects.root().glob('scene_*'))) == 1


def test_atlas_export_requires_a_real_background():
    result = post_vtt_export(dict(format='atlas', geojson=features()), {}, {})
    assert result.status == 400 and 'picture' in result.body['error']


def test_settlement_native_export_aligns_to_the_padded_svg_viewport():
    result = post_vtt_export(dict(format='atlas', geojson=features(), grid='1m',
        extent=[-10, -15, 30, 25], image_data_url='data:image/png;base64,' + encoded(picture((800, 800)))), {}, {})
    assert result.status == 200
    _, native, _ = opened(base64.b64decode(result.body['data_url'].split(',')[1]))
    wall = next(iter(native['objects']['walls'].values()))
    assert wall['p1'] == dict(x=200., y=300.) and wall['p2'] == dict(x=600., y=300.)
    assert native['grid']['size'] == 20


@pytest.mark.parametrize('square,unit,distance', [('5ft','feet',5), ('10ft','feet',10), ('1m','meters',1), ('2m','meters',2)])
def test_settlement_grid_preset_keeps_its_distance_and_light_units(square, unit, distance):
    native = atlas_vtt.geometry(features(), picture(), square=square, extent=(0,0,20,10),
        lights=[dict(x=1,y=1,radius_m=6,color='#ffd58a')])
    assert native['grid']['unitType'] == unit
    assert native['grid']['unitDistanceOverride'] == pytest.approx(distance)
    assert next(iter(native['objects']['lights'].values()))['emission']['dim'] == pytest.approx(6 / .3048 if unit == 'feet' else 6)


def test_narrow_background_fit_preserves_physical_distances():
    image = picture((200, 800))
    native = atlas_vtt.state('Narrow cave', atlas_vtt.grid(10, unit='meters', distance=1))
    native['objects']['walls']['line'] = dict(id='line', kind='wall', type='solid',
                                            p1=dict(x=50, y=400), p2=dict(x=150, y=400))
    raw = atlas_vtt.collection(image, native, name='Narrow cave')
    _, appearance, _ = atlas_vtt_import.prepare(encoded(raw), opened(raw)[2])
    geometry, _, _, _ = scene_features(appearance)
    a, b = geometry['features'][0]['geometry']['coordinates']
    assert b[0] - a[0] == pytest.approx(10.)


def test_import_is_not_published_when_portable_backup_would_fail(tmp_path, monkeypatch):
    monkeypatch.setattr(scene_projects, 'data_root', lambda: str(tmp_path))
    raw = native_bundle()
    monkeypatch.setattr(scene_projects, 'export_folder', lambda _: (_ for _ in ()).throw(ValueError('Backup size limit')))
    with pytest.raises(ValueError, match='Backup size'):
        atlas_vtt_import.import_scene(encoded(raw), opened(raw)[2])
    assert not list(scene_projects.root().iterdir())


def test_original_collection_and_notes_travel_with_a_scene_tree(tmp_path, monkeypatch):
    from world import scene_tree
    monkeypatch.setattr(scene_projects, 'data_root', lambda: str(tmp_path))
    raw = native_bundle()
    scene = atlas_vtt_import.import_scene(encoded(raw), opened(raw)[2])
    scene_projects.create('Cave depth', parent_id=scene['id'])
    copied = scene_tree.import_backup(encoded(scene_tree.export_backup(scene['id'])))
    assert copied['count'] == 2
    assert atlas_vtt_import.read(scene_projects.resolve(copied['scene']['id']))['archive'] == encoded(raw)


def test_scene_owned_unpinned_notes_are_read_without_other_scenes_notes():
    native = atlas_vtt.state('Reference', atlas_vtt.grid(20, enabled=False))
    raw = atlas_vtt.collection(picture(), native, name='Reference', notes=[
        dict(key='scale', name='Scale guide', text='No metric distance is assigned.'),
        dict(key='other', name='Other map secret', text='A different scene.'),
    ])
    def unrelated(files):
        manifest = json.loads(files['manifest.json'])
        note_files = [file for file in manifest['files'] if file['role'] == 'linked-note']
        note_files[1]['owners'] = ['another-scene']
        files['manifest.json'] = json.dumps(manifest).encode()
    raw = rewrite(raw, unrelated)
    _, _, source = atlas_vtt_import.prepare(encoded(raw), opened(raw)[2])
    assert len(source['notes']) == 1 and source['notes'][0]['name'] == 'Scale guide'
    assert source['notes'][0]['x'] is None and source['notes'][0]['y'] is None


@pytest.mark.parametrize('override,expected', [(None,2), (3,3)])
def test_import_uses_collection_measurement_rules_instead_of_a_stale_scene_copy(override, expected):
    raw = native_bundle()
    def change(files):
        manifest = json.loads(files['manifest.json'])
        manifest['collection']['settings']['gridDefaults'] = dict(unitType='meters', unitDistance=2, measurementMode='metric')
        row = next(file for file in manifest['files'] if file['role'] == 'scene-map')
        path = 'files/' + row['vaultPath']
        scene = json.loads(files[path]); grid = scene['state']['grid']
        grid.update(unitType='feet', unitDistance=5)
        grid.pop('unitDistanceOverride')
        if override is not None:
            grid['unitDistanceOverride'] = override
        files[path] = json.dumps(scene).encode()
        row['sha256'] = hashlib.sha256(files[path]).hexdigest()
        files['manifest.json'] = json.dumps(manifest).encode()
    raw = rewrite(raw, change)
    _, appearance, _ = atlas_vtt_import.prepare(encoded(raw), opened(raw)[2])
    assert appearance['scene']['unit'] == 'm' and appearance['scene']['cell_size'] == expected


def test_large_retained_collection_survives_scene_and_tree_backups(tmp_path, monkeypatch):
    import os
    from world import scene_tree
    monkeypatch.setattr(scene_projects, 'data_root', lambda: str(tmp_path))
    attachment = os.urandom(26 * 1024 * 1024)
    def extend(files):
        manifest = json.loads(files['manifest.json'])
        path = 'cartovox-large/notes/original.bin'
        files['files/' + path] = attachment
        manifest['files'].append(dict(vaultPath=path, role='note-attachment',
            sha256=hashlib.sha256(attachment).hexdigest(), linkedFrom=[]))
        files['manifest.json'] = json.dumps(manifest).encode()
    raw = rewrite(native_bundle(), extend)
    assert len(raw) > 24 * 1024 * 1024
    _, _, path = opened(raw)
    response = dispatch_scene_route('POST', '/api/scenes/import-atlas', body=dict(archive=encoded(raw), scene_path=path))
    assert response.status == 201
    identifier = response.body['scene']['id']
    backup = scene_projects.export_backup(identifier)
    assert len(backup) > 24 * 1024 * 1024
    copy = scene_projects.import_backup(encoded(backup))
    assert atlas_vtt_import.read(scene_projects.resolve(copy['id']))['archive'] == encoded(raw)
    tree = scene_tree.export_backup(identifier)
    assert len(tree) > 24 * 1024 * 1024
    restored = scene_tree.import_backup(encoded(tree))
    assert atlas_vtt_import.read(scene_projects.resolve(restored['scene']['id']))['archive'] == encoded(raw)


def test_native_8k_map_keeps_coordinates_when_local_preview_is_reduced():
    image = picture((8000, 4000))
    # Use an ordinary native scene, whose walls/pins are expressed in original pixels.
    native = atlas_vtt.geometry(features(), image, name='Large map', square=1, extent=(0,0,20,10))
    raw = atlas_vtt.collection(image, native, name='Large map', identity='large',
        notes=[dict(key='center',name='Center',text='Center')],
        pins=[dict(journal='center',text='Center',x=4000,y=2000)])
    _, _, path = opened(raw)
    _, appearance, source = atlas_vtt_import.prepare(encoded(raw),path)
    # Preview fitting must not move original coordinates or alter the retained ZIP.
    reference = appearance['reference']
    assert reference['width'] * reference['height'] <= 16_000_000
    assert source['notes'][0]['x'] == 50
    assert source['notes'][0]['y'] == 50
    assert source['archive'] == encoded(raw)
    assert any('preview is reduced' in row for row in source['warnings'])


def test_collection_picker_supports_512_world_scenes_and_the_main_map():
    def extend(files):
        manifest=json.loads(files['manifest.json'])
        original=next(row for row in manifest['assets'] if row['type']=='scene')
        content=files['files/'+original['data']['mapPath']]
        for index in range(512):
            identifier='extra-scene-'+str(index)
            path='cartovox-scenes/'+identifier+'.atlasmap'
            manifest['assets'].append(dict(original,id=identifier,data=dict(mapPath=path),filePath=path))
            files['files/'+path]=content
            manifest['files'].append(dict(vaultPath=path,role='scene-map',owners=[identifier],sha256=hashlib.sha256(content).hexdigest()))
        files['manifest.json']=json.dumps(manifest).encode()
    report=atlas_vtt_import.inspect(encoded(rewrite(native_bundle(),extend)))
    assert len(report['scenes'])==513
