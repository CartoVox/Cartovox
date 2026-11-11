"""Portable named views, conflict protection and non-destructive validation."""
import copy
import json

import pytest

from studio_routes.map_views import get_map_views, post_map_views
from world import map_views
from world.manifest import ensure_manifest, update_manifest
from world.project_backup import export_project_backup, import_project_backup


@pytest.fixture
def view():
    return {'name': 'Northern kingdoms', 'layer': 'relief', 'layer_title': 'Physical relief',
            'camera': {'zoom': 3, 'x': .72, 'y': .31}, 'turn': 20,
            'presentation': {'projection': 'equirectangular', 'map_style': 'natural', 'shallows': 'glow'},
            'filters': {'selected': ['mountain'], 'overlays': {'rivers': True},
                        'variant': 'terrain', 'parameters': {'season': 'winter'}},
            'landmarks': {'enabled': True, 'categories': ['realm_borders', 'capitals'], 'realm': ''},
            'grid': {'mode': 'hex', 'size': {'square': '10', 'hex': '500'}}}


@pytest.mark.parametrize('with_lettering', [False, True])
def test_views_round_trip_project_backup_and_do_not_touch_simulation(tmp_path, view, with_lettering):
    if with_lettering:
        view['landmarks']['lettering'] = dict(text=False, icons=True, fixedSize=True, textSize=1.4, iconSize=.8)
    root = tmp_path / 'source'; root.mkdir()
    ensure_manifest(str(root), world_id='world_old', seed=7, name='Old Home', project_status='completed')
    update_manifest(str(root), {'active_revision': 'r0001'})
    (root / 'world_summary.json').write_text(json.dumps({'names': {'world': 'Old Home'}}))
    (root / 'world_data.npz').write_bytes(b'untouched simulation')
    before = {p.name: p.read_bytes() for p in root.iterdir() if p.is_file()}
    assert get_map_views('', str(root), {}, {}).body['revision'] == 0
    result = post_map_views('', str(root), {'action': 'create', 'revision': 0, 'view': view}, {})
    assert result.status == 200
    saved = result.body
    assert all((root / name).read_bytes() == content for name, content in before.items())
    assert map_views.read(str(root)) == saved
    destination = tmp_path / 'library'; destination.mkdir()
    restored = import_project_backup(export_project_backup(str(root)), str(destination))
    assert map_views.read(str(destination / restored['world_id'])) == saved


@pytest.mark.parametrize('key,value', [('text', 'no'), ('iconSize', 5), ('textSize', float('nan'))])
def test_invalid_lettering_does_not_write_a_bookmark(tmp_path, view, key, value):
    view['landmarks']['lettering'] = dict(text=False, icons=True, fixedSize=True, textSize=1.4, iconSize=.8)
    view['landmarks']['lettering'][key] = value
    with pytest.raises(ValueError):
        map_views.clean_view(dict(view, id='v1'))
    assert not (tmp_path / 'map_views.json').exists()


def test_rename_replace_delete_require_current_revision_and_keep_identity(tmp_path, view):
    root = str(tmp_path)
    one = map_views.change(root, {'action': 'create', 'revision': 0, 'view': view})
    identifier = one['views'][0]['id']
    stale = post_map_views('', root, {'action': 'delete', 'revision': 0, 'id': identifier}, {})
    assert stale.status == 409 and map_views.read(root) == one
    renamed = map_views.change(root, {'action': 'rename', 'revision': 1, 'id': identifier, 'name': 'North'})
    assert renamed['views'][0]['camera'] == view['camera']
    replacement = copy.deepcopy(view); replacement['camera']['zoom'] = 2
    two = map_views.change(root, {'action': 'replace', 'revision': 2, 'id': identifier, 'view': replacement})
    assert two['views'][0]['name'] == 'North' and two['views'][0]['id'] == identifier
    assert two['views'][0]['camera']['zoom'] == 2
    deleted = map_views.change(root, {'action': 'delete', 'revision': 3, 'id': identifier})
    assert deleted['views'] == [] and deleted['revision'] == 4


@pytest.mark.parametrize('bad', [float('nan'), float('inf'), True, 10**500, -1, 8])
def test_invalid_camera_never_writes(tmp_path, view, bad):
    view['camera']['zoom'] = bad
    response = post_map_views('', str(tmp_path), {'action': 'create', 'revision': 0, 'view': view}, {})
    assert response.status == 400
    assert not (tmp_path / map_views.FILENAME).exists()


def test_unreadable_or_linked_views_are_never_replaced(tmp_path, view):
    path = tmp_path / map_views.FILENAME
    path.write_text('{broken')
    response = post_map_views('', str(tmp_path), {'action': 'create', 'revision': 0, 'view': view}, {})
    assert response.status == 400 and path.read_text() == '{broken'
    path.unlink()
    target = tmp_path / 'unrelated'; target.write_text('untouched')
    path.symlink_to(target)
    assert get_map_views('', str(tmp_path), {}, {}).status == 400
    assert post_map_views('', str(tmp_path), {'revision': 0, 'action': 'create', 'view': view}, {}).status == 400
    assert target.read_text() == 'untouched'


def test_a_view_keeps_its_rivers_choice_and_an_older_view_still_opens(tmp_path, view):
    """Rivers shown or hidden arrived after the first saved views."""
    root = str(tmp_path)
    hidden = copy.deepcopy(view)
    hidden['presentation']['rivers'] = False
    first = map_views.change(root, {'action': 'create', 'revision': 0, 'view': hidden})
    assert first['views'][0]['presentation']['rivers'] is False
    older = map_views.change(root, {'action': 'create', 'revision': 1, 'view': view})
    assert 'rivers' not in older['views'][1]['presentation']
    wrong = copy.deepcopy(view)
    wrong['presentation']['rivers'] = 'off'
    refused = post_map_views('', root, {'action': 'create', 'revision': 2, 'view': wrong}, {})
    assert refused.status == 400 and map_views.read(root) == older


def test_a_view_saved_on_a_continent_or_region_map_keeps_that_map(view):
    """A view saved with a continent or region map open keeps which map, its
    view and where it looks; a malformed map is refused, not guessed at."""
    continent = {'kind': 'continent', 'number': 3, 'region': None, 'level': None,
                 'name': 'Skjoldoy', 'view': 'biomes', 'season': None, 'projection': 'laea',
                 'fx': .4, 'fy': .55, 'zoom': 6.5}
    region = {**continent, 'kind': 'region', 'number': None, 'region': 'r8022eae766',
              'level': 'standard', 'name': 'Viewer region', 'view': 'temperature', 'season': 'midwinter'}
    for wanted in (continent, region):
        saved = map_views.clean_view({**view, 'id': 'a1', 'map': wanted})
        assert saved['map'] == wanted
    assert 'map' not in map_views.clean_view({**view, 'id': 'a1'})
    for broken in ({**continent, 'kind': 'planet'}, {**continent, 'number': 'three'},
                   {**region, 'level': 'finest'}, {**region, 'region': 'a/b'},
                   {**continent, 'zoom': float('nan')}, {k: v for k, v in continent.items() if k != 'fx'}):
        with pytest.raises(ValueError):
            map_views.clean_view({**view, 'id': 'a1', 'map': broken})
