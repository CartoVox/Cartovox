import base64
import json
import zipfile

import pytest

from world import scene_projects as scenes, scene_links as links, project_backup as backup
from world.manifest import atomic_write_json
from world.map_documents import DocumentConflict
from studio_routes.scenes import dispatch_scene_route


@pytest.fixture
def linked_world(tmp_path, monkeypatch):
    monkeypatch.setattr(scenes, 'data_root', lambda: tmp_path)
    folder = tmp_path / 'worlds' / 'world_test'
    folder.mkdir(parents=True)
    atomic_write_json(str(folder/'world.json'), {'id': 'world_test', 'name': 'Original',
        'created_at': 123, 'active_revision': 'r0001', 'project_status': 'completed'})
    atomic_write_json(str(folder/'world_summary.json'), {'planet': {'name': 'Original'}})
    (folder/'world_data.npz').write_bytes(b'unchanged scientific archive')
    atomic_write_json(str(folder/'regional_projects.json'), {'projects': [
        {'id': 'region_keep', 'title': 'Keep district', 'center': {'lat': 5, 'lon': 10}}]})
    atomic_write_json(str(folder/'world_features.geojson'), {'features': [
        {'type': 'Feature', 'geometry': {'type': 'Point', 'coordinates': [10, 5]},
         'properties': {'id': 'town_keep', 'name': 'Old Keep', 'kind': 'settlement'}}]})
    return folder


def connect(scene, folder, **extra):
    data = links.targets(folder.name)
    # A child scene may already have followed its parent's link (scene_inherit).
    command = {'revision': links.read(scene['id'])['revision'], 'world_id': folder.name, 'region_id': 'region_keep',
               'feature_id': data['features'][0]['id'], **extra}
    return links.save(scene['id'], command)


def test_links_survive_renames_and_report_missing_or_changed_targets(linked_world):
    scene = scenes.create('Interior')
    result = connect(scene, linked_world)
    assert result['status'] == 'linked' and 'Keep district' in result['message']
    with pytest.raises(DocumentConflict):
        connect(scene, linked_world, revision=0)
    manifest = json.loads((linked_world/'world.json').read_text())
    manifest['name'] = 'Renamed'
    atomic_write_json(str(linked_world/'world.json'), manifest)
    assert links.read(scene['id'])['message'].startswith('Renamed')
    manifest['active_revision'] = 'r0002'
    atomic_write_json(str(linked_world/'world.json'), manifest)
    assert links.read(scene['id'])['status'] == 'changed'
    manifest['active_revision'] = 'r0001'
    atomic_write_json(str(linked_world/'world.json'), manifest)
    (linked_world/'regional_projects.json').unlink()
    assert links.read(scene['id'])['status'] == 'missing'
    assert links.read(scene['id'])['link']['region_id'] == 'region_keep'
    assert links.save(scene['id'], {'revision': 1, 'world_id': ''})['status'] == 'unlinked'


def test_standalone_import_keeps_context_for_explicit_reconnection(linked_world):
    scene = scenes.create('Interior')
    original = connect(scene, linked_world)['link']
    copy = scenes.import_backup(base64.b64encode(scenes.export_backup(scene['id'])).decode())
    state = links.read(copy['id'])
    assert state['link'] is None and state['source_link'] == original
    assert len(scenes.listing('world_test')['scenes']) == 1


def test_world_backup_rebinds_scene_and_region_identity_without_changing_original(linked_world):
    scene = scenes.create('Interior')
    before = connect(scene, linked_world)['link']
    archive = backup.export_project_backup(str(linked_world))
    result = backup.import_project_backup(archive, str(linked_world.parent))
    assert len(result['scene_ids']) == 1
    imported = links.read(result['scene_ids'][0])
    assert imported['status'] == 'linked'
    assert imported['link']['world_id'] == result['world_id']
    assert imported['link']['region_id'] == before['region_id']
    assert links.read(scene['id'])['link'] == before
    assert (linked_world/'world_data.npz').read_bytes() == b'unchanged scientific archive'


def test_invalid_embedded_scene_rolls_back_all_imported_projects(linked_world, tmp_path):
    for name in ('One', 'Two'):
        connect(scenes.create(name), linked_world)
    original = backup.export_project_backup(str(linked_world))
    target = tmp_path/'damaged.atlas'
    with zipfile.ZipFile(original) as source, zipfile.ZipFile(target, 'w') as output:
        names = sorted(name for name in source.namelist() if name.endswith('.atlas-scene'))
        for name in source.namelist():
            output.writestr(name, b'bad zip' if name == names[-1] else source.read(name))
    with pytest.raises(zipfile.BadZipFile):
        backup.import_project_backup(str(target), str(linked_world.parent))
    assert len(scenes.listing()['scenes']) == 2
    assert list(linked_world.parent.iterdir()) == [linked_world]


def test_link_routes_reject_unsafe_and_stale_targets(linked_world):
    scene = scenes.create('Interior')
    url = f"/api/scenes/{scene['id']}/link"
    assert dispatch_scene_route('GET', '/api/scenes/targets').body['worlds'][0]['id'] == linked_world.name
    bad = {'revision': 0, 'world_id': '../escape'}
    assert dispatch_scene_route('POST', url, body=bad).status == 400
    bad.update(world_id=linked_world.name, region_id='unknown')
    assert dispatch_scene_route('POST', url, body=bad).status == 400
    connect(scene, linked_world)
    assert dispatch_scene_route('POST', url, body={'revision': 0}).status == 409


def test_reused_world_folder_does_not_retarget_a_saved_scene(linked_world):
    scene = scenes.create('Interior')
    before = connect(scene, linked_world)['link']
    manifest = json.loads((linked_world/'world.json').read_text())
    manifest['created_at'] += 1
    atomic_write_json(str(linked_world/'world.json'), manifest)
    state = links.read(scene['id'])
    assert state['status'] == 'missing' and 'identity changed' in state['message']
    assert state['link'] == before
    with zipfile.ZipFile(backup.export_project_backup(str(linked_world))) as archive:
        assert not any(name.endswith('.atlas-scene') for name in archive.namelist())


def test_region_and_place_filters_only_include_matching_scenes(linked_world):
    first, second = scenes.create('Regional interior'), scenes.create('World overview')
    link = connect(first, linked_world)['link']
    links.save(second['id'], {'revision': 0, 'world_id': linked_world.name})
    assert len(scenes.listing(world_id=linked_world.name)['scenes']) == 2
    assert [row['id'] for row in scenes.listing(world_id=linked_world.name,
            region_id='region_keep', feature_id=link['feature_id'])['scenes']] == [first['id']]
    assert not scenes.listing(world_id='another-world', region_id='region_keep')['scenes']


def test_publishing_second_scene_failure_rolls_back_first_scene_and_world(linked_world, monkeypatch):
    for name in ('One', 'Two'):
        connect(scenes.create(name), linked_world)
    archive = backup.export_project_backup(str(linked_world))
    real_import = scenes.import_backup
    calls = []
    def interrupted(*args, **kwargs):
        calls.append(1)
        if len(calls) == 2:
            raise OSError('disk full')
        return real_import(*args, **kwargs)
    monkeypatch.setattr(scenes, 'import_backup', interrupted)
    with pytest.raises(OSError, match='disk full'):
        backup.import_project_backup(archive, str(linked_world.parent))
    assert len(calls) == 2
    assert len(scenes.listing()['scenes']) == 2
    assert list(linked_world.parent.iterdir()) == [linked_world]


def test_nested_scene_sizes_count_toward_world_backup_expansion_limit(linked_world, monkeypatch):
    connect(scenes.create('Interior'), linked_world)
    archive = backup.export_project_backup(str(linked_world))
    with zipfile.ZipFile(archive) as opened:
        outer_size = sum(item.file_size for item in opened.infolist() if item.filename.startswith('project/'))
    monkeypatch.setattr(backup, 'MAX_UNCOMPRESSED_BYTES', outer_size + 1)
    with pytest.raises(ValueError, match='World and scenes expand'):
        backup.import_project_backup(archive, str(linked_world.parent))
    assert len(scenes.listing()['scenes']) == 1


def test_world_derived_settlement_links_only_matching_world_identity(linked_world):
    from test_settlement_source import payload, picture
    from uuid import uuid4
    value=payload()
    provenance={'world_id':linked_world.name,'world_created_at':123}
    value['geojson']['metadata']['cartovox_generator']={'recipe':{'worldContext':{'source':provenance}}}
    before={p.name:p.read_bytes() for p in linked_world.iterdir() if p.is_file()}
    request=uuid4().hex
    first=scenes.create('Derived town',settlement_source=value,image=picture(),request_id=request)
    assert first['link']['world_id']==linked_world.name
    assert scenes.create('Derived town',settlement_source=value,image=picture(),request_id=request)==first
    provenance['world_created_at']=999
    second=scenes.create('Foreign town',settlement_source=value,image=picture(),request_id=uuid4().hex)
    assert second.get('link') is None
    assert before=={p.name:p.read_bytes() for p in linked_world.iterdir() if p.is_file()}


def test_world_derived_settlement_links_its_place_when_the_map_draws_it(linked_world):
    """Plan this settlement on a map place saves a scene that place's Linked scenes lists."""
    from test_settlement_source import payload, picture
    from uuid import uuid4
    value=payload()
    provenance={'world_id':linked_world.name,'world_created_at':123,'settlement_id':'town_keep','settlement_name':'Old Keep'}
    value['geojson']['metadata']['cartovox_generator']={'recipe':{'worldContext':{'source':provenance}}}
    placed=scenes.create('Old Keep',settlement_source=value,image=picture(),request_id=uuid4().hex)
    assert placed['link']['feature_id']=='town_keep' and placed['link']['feature_name']=='Old Keep'
    assert [row['id'] for row in scenes.listing(world_id=linked_world.name,feature_id='town_keep')['scenes']]==[placed['id']]
    # A town the map does not draw still links the scene to its world.
    provenance['settlement_id']='t400'
    unplaced=scenes.create('Hamlet',settlement_source=value,image=picture(),request_id=uuid4().hex)
    assert unplaced['link']['world_id']==linked_world.name and not unplaced['link'].get('feature_id')


def test_a_scene_can_name_a_codex_article_and_be_found_by_it(linked_world):
    summary = json.loads((linked_world/'world_summary.json').read_text())
    summary.setdefault('names', {})['realms'] = {'C1': 'Westreach'}
    summary['cradles'] = [{'row': 1, 'col': 1, 'lat': 5.0, 'lon': 10.0, 'realm_id': 0}]
    atomic_write_json(str(linked_world/'world_summary.json'), summary)
    articles = links.targets(linked_world.name)['articles']
    assert articles and all(' · ' in row['name'] for row in articles)
    article = articles[0]
    scene, other = scenes.create('Throne room'), scenes.create('Road')
    result = links.save(scene['id'], {'revision': 0, 'world_id': linked_world.name, 'article_id': article['id']})
    assert result['status'] == 'linked' and result['message'].endswith(article['name'])
    assert result['link']['article_id'] == article['id'] and result['link']['article_name'] == article['name']
    links.save(other['id'], {'revision': 0, 'world_id': linked_world.name})
    # A link without an article keeps the shape links always had.
    assert 'article_id' not in links.read(other['id'])['link']
    found = scenes.listing(world_id=linked_world.name, article_id=article['id'])['scenes']
    assert [row['id'] for row in found] == [scene['id']]
    routed = dispatch_scene_route('GET', '/api/scenes', query={'world_id': [linked_world.name],
                                                               'article_id': [article['id']]})
    assert [row['id'] for row in routed.body['scenes']] == [scene['id']]
    with pytest.raises(ValueError, match='no longer in the selected world'):
        links.save(other['id'], {'revision': 1, 'world_id': linked_world.name, 'article_id': 'realms:nowhere'})
    with pytest.raises(ValueError, match='region, place or article'):
        links.save(other['id'], {'revision': 1, 'world_id': '', 'article_id': article['id']})
