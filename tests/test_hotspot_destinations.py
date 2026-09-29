"""Hotspots that open a saved viewpoint, a Codex page or a file kept with the Codex."""
import json

import pytest

from studio_routes.scenes import dispatch_scene_route
from world import scene_hotspots as hotspots, scene_projects as scenes, scene_views as views
from world import world_hotspots as wh

BATCH = 'lore-' + 'a' * 32
FILE = f'codex/Imported lore/{BATCH}/attachments/Old campaign notes.pdf'


@pytest.fixture
def library(tmp_path, monkeypatch):
    monkeypatch.setattr(scenes, 'data_root', lambda: str(tmp_path))
    monkeypatch.setenv('CARTOVOX_DATA_DIR', str(tmp_path))
    return tmp_path


def make_world(root):
    folder = root / 'worlds' / 'w1'
    (folder / 'codex').mkdir(parents=True)
    (folder / 'codex' / 'The Drowned Library.md').write_text('# The Drowned Library\n')
    (folder / 'world.json').write_text(json.dumps({'id': 'w1', 'name': 'Aster', 'created_at': 1.0,
                                                   'active_revision': 'r1'}))
    (folder / 'world_summary.json').write_text(json.dumps({'names': {'world': 'Aster'}}))
    batch = folder / 'codex' / 'Imported lore' / BATCH
    (batch / '.import').mkdir(parents=True)
    (batch / 'attachments').mkdir()
    (batch / 'attachments' / 'Old campaign notes.pdf').write_bytes(b'%PDF-1.4 notes')
    (batch / '.import' / 'report.json').write_text(json.dumps({
        'format': 'atlas-lore-import', 'version': 1, 'id': BATCH, 'created': 1.0, 'pages': [], 'selected': [],
        'files': [{'name': 'notes.zip'}], 'attachments': [{'name': 'Old campaign notes.pdf', 'bytes': 14,
                                                           'kind': 'file'}]}))
    return folder


def linked_scene(name='Ashford'):
    made = scenes.create(name)
    folder = scenes.resolve(made['id'])
    meta = scenes.metadata(folder)
    meta.update(link={'world_id': 'w1', 'world_created_at': 1.0, 'world_revision': 'r1', 'world_name': 'Aster',
                      'region_id': '', 'region_name': '', 'feature_id': '', 'feature_name': ''}, link_revision=1)
    (folder / 'scene.json').write_text(json.dumps(meta))
    return made


def view(identifier, name='The upper floor', **extra):
    saved = views.save(identifier, {'revision': views.read(identifier)['revision'], 'action': 'save_view', 'view': {
        'id': 'upper', 'name': name, 'document': 'composition', 'level': 0, 'mode': 'iso', 'zoom': 1,
        'x': 50, 'y': 50, 'view': 2, **extra}})
    return saved['viewpoints'][-1]


def pin(identifier, destination=None, target=None, **extra):
    return {'id': identifier, 'document': 'composition', 'label': 'Open', 'x': 10, 'y': 10,
            'target': target, 'source_target': None, **({'destination': destination} if destination else {}), **extra}


def test_a_pin_opens_a_page_a_file_or_a_viewpoint_of_its_own_scene_or_another(library):
    make_world(library)
    town, inn = linked_scene(), scenes.create('The inn')
    view(town['id']); view(inn['id'], 'Behind the bar')
    offered = hotspots.read(town['id'])['destinations']
    assert [row['name'] for row in offered['article']] == ['The Drowned Library']
    assert offered['attachment'] == [{'kind': 'attachment', 'world_id': 'w1', 'path': FILE,
                                      'name': 'Old campaign notes.pdf'}]
    assert [(row['name'], row['scene'] and row['scene']['id']) for row in offered['view']] == [
        ('The upper floor', None), ('Behind the bar', inn['id'])]
    reference = offered['view'][1]['scene']
    saved = hotspots.save(town['id'], {'revision': 0, 'pins': [
        pin('page', {k: v for k, v in offered['article'][0].items()}),
        pin('file', offered['attachment'][0]),
        pin('here', {'kind': 'view', 'view': 'upper', 'name': 'The upper floor'}),
        pin('there', {'kind': 'view', 'view': 'upper', 'name': 'Behind the bar'}, target=reference)]})
    assert [row['available'] for row in saved['pins']] == [True, True, True, True]
    # A viewpoint deleted, a page gone: the pins stay and say so.
    views.save(inn['id'], {'revision': views.read(inn['id'])['revision'], 'action': 'delete_view', 'id': 'upper'})
    (library / 'worlds' / 'w1' / 'codex' / 'The Drowned Library.md').unlink()
    assert [row['available'] for row in hotspots.read(town['id'])['pins']] == [False, True, True, False]


@pytest.mark.parametrize('destination,message', [
    ({'kind': 'view', 'view': 'nowhere', 'name': 'Gone'}, 'unavailable'),
    ({'kind': 'article', 'world_id': 'w1', 'path': 'codex/Nowhere.md', 'name': 'Nowhere'}, 'unavailable'),
    ({'kind': 'attachment', 'world_id': 'w1', 'path': 'codex/notes.pdf', 'name': 'x'}, 'kept with the Compendium'),
    ({'kind': 'article', 'world_id': '../w1', 'path': 'codex/A.md', 'name': 'x'}, 'world, page and name'),
    ({'kind': 'map'}, 'opens a scene'),
])
def test_destinations_are_checked(library, destination, message):
    make_world(library)
    town = linked_scene()
    with pytest.raises(ValueError, match=message):
        hotspots.save(town['id'], {'revision': 0, 'pins': [pin('a', destination)]})


def test_a_page_pin_cannot_also_open_a_scene(library):
    make_world(library)
    town, inn = linked_scene(), scenes.create('The inn')
    from world.scene_hierarchy import reference
    with pytest.raises(ValueError, match='not both'):
        hotspots.clean({'version': 1, 'revision': 0, 'pins': [pin('a', {
            'kind': 'article', 'world_id': 'w1', 'path': 'codex/The Drowned Library.md', 'name': 'x'},
            target=reference({**scenes.metadata(scenes.resolve(inn['id'])), 'id': inn['id']}))]})
    assert town


def test_a_world_hotspot_opens_a_scene_viewpoint_or_a_kept_file(library):
    world = make_world(library)
    inn = scenes.create('The inn')
    view(inn['id'], 'Behind the bar')
    fresh = wh.read(str(world))
    assert fresh['choices']['attachment'] == [{'kind': 'attachment', 'name': 'Old campaign notes.pdf', 'path': FILE}]
    chosen = fresh['choices']['view'][0]
    assert chosen['name'] == 'Behind the bar' and chosen['scene']['id'] == inn['id']
    saved = wh.save(str(world), {'revision': 0, 'pins': [
        {'id': 'h1', 'label': 'The notes', 'lat': 1, 'lon': 2, 'target': fresh['choices']['attachment'][0]},
        {'id': 'h2', 'label': 'The bar', 'lat': 3, 'lon': 4, 'target': chosen}]})
    assert [row['available'] for row in saved['pins']] == [True, True]
    with pytest.raises(ValueError):
        wh.save(str(world), {'revision': 1, 'pins': [
            {'id': 'h3', 'label': 'x', 'lat': 1, 'lon': 2, 'target': {**chosen, 'view': 'gone'}}]})
    from world.interactive_map import hotspots as offline
    opens = {row['name']: row['opens'] for row in offline(str(world))}
    assert opens['The notes']['label'] == 'File' and opens['The bar']['label'] == 'Scene viewpoint'


def test_views_keep_the_isometric_settings_and_viewpoints_of_each_map(library):
    town = scenes.create('Ashford')
    identifier = town['id']
    assert views.read(identifier) == views.empty()
    saved = dispatch_scene_route('POST', f'/api/scenes/{identifier}/views', body={
        'revision': 0, 'action': 'settings', 'document': 'composition',
        'settings': {'mode': 'both', 'view': 3, 'cutaway': 'full', 'roofs': False, 'lamps': True}})
    assert saved.status == 200 and saved.body['settings']['composition']['view'] == 3
    assert dispatch_scene_route('POST', f'/api/scenes/{identifier}/views', body={
        'revision': 0, 'action': 'settings', 'document': 'composition', 'settings': {}}).status == 409
    for bad in ({'view': 5}, {'walls': 'glass'}, {'roofs': 'yes'}, {'colour': 'red'}):
        assert dispatch_scene_route('POST', f'/api/scenes/{identifier}/views', body={
            'revision': 1, 'action': 'settings', 'document': 'composition', 'settings': bad}).status == 400
    assert dispatch_scene_route('POST', f'/api/scenes/{identifier}/views', body={
        'revision': 1, 'action': 'settings', 'document': 'missing', 'settings': {}}).status in (400, 404)
    view(identifier)
    assert dispatch_scene_route('GET', f'/api/scenes/{identifier}/views').body['viewpoints'][0]['name'] == 'The upper floor'
    # Scene backups carry them.
    import base64
    copy = scenes.import_backup(base64.b64encode(scenes.export_backup(identifier)).decode())
    assert views.read(copy['id'])['viewpoints'][0]['id'] == 'upper'
    # Choosing nothing leaves no settings behind for that map.
    cleared = views.save(identifier, {'revision': views.read(identifier)['revision'], 'action': 'settings',
                                      'document': 'composition', 'settings': {}})
    assert cleared['settings'] == {}
