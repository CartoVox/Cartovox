"""Durable maps preserve authored output across failures and project transfers."""
import copy
import hashlib
import json
from pathlib import Path
import shutil

import numpy as np
from PIL import Image
import pytest

from world import map_documents as docs, render_studio as rs, project_backup
from test_map_objects import item, png_asset
from test_render_studio import world


@pytest.fixture
def project(world, tmp_path):
    root = tmp_path / 'original'
    shutil.copytree(world, root)
    (root / 'world.json').write_text(json.dumps({
        'id': root.name, 'name': 'Authored atlas', 'active_revision': 'r0001'}))
    return root


def composition():
    return dict(base='full', resolution='1k', layers=['land', 'objects'],
                detail=.2, textures={}, appearance={'assets': [png_asset()],
                'objects': [item(kind='art', asset='art-1', size=30, angle=23,
                    group='woodland', masks=[{'points': [[-.5, 0], [.5, 0]],
                    'width': .3, 'feather': .2, 'opacity': .7, 'mode': 'erase'}])]})


def save(root, settings=None, revision=0, identifier='composition'):
    return docs.save_document(root, dict(id=identifier, revision=revision,
        name='Northern campaign', settings=settings or composition()))


def draw(root, settings):
    settings = {**settings, 'resolution': 512}
    plan = rs.plan(str(root), **settings)
    return rs.render_tile(rs.Source(str(root)), plan, 'objects', rs.tile_grid(512)[0])


def test_document_backup_roundtrip_preserves_pixels_artwork_and_source(project, tmp_path):
    source = project / 'world_data.npz'
    before = hashlib.sha256(source.read_bytes()).hexdigest()
    settings = composition()
    original = draw(project, settings)
    saved = save(project, settings)
    save(project, settings, identifier='alternate')
    assert len(list((project / 'map_documents').glob('art-*.png'))) == 1
    assert len(list((project / 'map_documents').glob('snapshot-*.json'))) == 1
    assert np.array_equal(original, draw(project, docs.read_document(project, 'composition')['settings']))
    archive = project_backup.export_project_backup(str(project))
    imports = tmp_path / 'imports'; imports.mkdir()
    imported = project_backup.import_project_backup(archive, str(imports))
    restored = imports / imported['world_id']
    assert docs.read_document(restored, 'composition')['settings'] == saved['settings']
    assert len(docs.list_documents(restored)['documents']) == 2
    assert np.array_equal(original, draw(restored, docs.read_document(restored, 'alternate')['settings']))
    assert hashlib.sha256(source.read_bytes()).hexdigest() == before
    assert hashlib.sha256((restored / 'world_data.npz').read_bytes()).hexdigest() == before


def test_document_owns_textures_after_original_library_is_removed(project, tmp_path, monkeypatch):
    library = tmp_path / 'textures'; library.mkdir()
    Image.new('RGBA', (20, 20), '#663344').save(library / 'paper.png')
    monkeypatch.setattr(rs, 'data_root', lambda: str(tmp_path))
    settings = composition()
    settings['textures'] = {'land': {'name': 'paper.png', 'strength': 0, 'scale': .5}}
    saved = save(project, settings)
    texture = saved['settings']['textures']['land']
    assert texture['name'].startswith('document-') and texture['strength'] == 0
    shutil.rmtree(library)
    reloaded = docs.read_document(project, 'composition')
    plan = rs.plan(str(project), **reloaded['settings'])
    assert plan['textures']['land']['name'] == texture['name']
    assert Path(docs.resolve_texture(project, texture['name'])).is_file()
    pixels = rs.render_tile(rs.Source(str(project)), plan, 'land', rs.tile_grid(1024)[0])
    assert pixels[..., 3].any()


def test_stale_save_cannot_replace_newer_document(project):
    save(project)
    newer = composition(); newer['detail'] = .8
    save(project, newer, 1)
    with pytest.raises(docs.DocumentConflict):
        save(project, composition(), 1)
    current = docs.read_document(project, 'composition')
    assert current['revision'] == 2 and current['settings']['detail'] == .8


def test_failed_manifest_commit_keeps_previous_version_and_shared_assets(project, monkeypatch):
    saved = save(project)
    changed = composition(); changed['appearance']['assets'] = [png_asset(size=(32, 32))]
    original_write = docs.atomic_write_json
    def fail(*args):
        raise OSError('simulated interrupted commit')
    monkeypatch.setattr(docs, 'atomic_write_json', fail)
    with pytest.raises(OSError):
        save(project, changed, 1)
    assert docs.read_document(project, 'composition') == saved
    monkeypatch.setattr(docs, 'atomic_write_json', original_write)
    save(project, changed, 1)
    assert docs.read_document(project, 'composition', 1)['settings'] == saved['settings']


def test_history_is_bounded_and_restore_creates_new_version(project):
    for revision in range(24):
        settings = composition(); settings['detail'] = revision / 100
        saved = save(project, settings, revision)
    assert len(saved['history']) == 20
    assert len(list((project / 'map_documents').glob('snapshot-*.json'))) == 20
    with pytest.raises(ValueError, match='no longer available'):
        docs.read_document(project, 'composition', 1)
    previous = docs.read_document(project, 'composition', 10)
    restored = save(project, previous['settings'], 24)
    assert restored['revision'] == 25 and restored['settings']['detail'] == .09
    assert docs.read_document(project, 'composition', 24)['settings']['detail'] == .23


def test_corrupt_art_is_reported_and_never_replaced_with_empty_art(project):
    save(project)
    art = next((project / 'map_documents').glob('art-*.png'))
    art.write_bytes(b'broken')
    with pytest.raises(ValueError, match='damaged'):
        docs.read_document(project, 'composition')
    with pytest.raises(ValueError, match='damaged'):
        save(project, revision=1)
    assert json.loads((project / 'map_documents/map-composition.json').read_text())['revision'] == 1


@pytest.mark.parametrize('identifier', ['../escape', '/absolute', 'a/b', '', None])
def test_invalid_document_paths_are_rejected(project, identifier):
    with pytest.raises(ValueError):
        save(project, identifier=identifier)


def test_symlinked_document_store_is_rejected(project, tmp_path):
    outside = tmp_path / 'outside'; outside.mkdir()
    (project / 'map_documents').symlink_to(outside, target_is_directory=True)
    with pytest.raises(ValueError):
        save(project)
    assert list(outside.iterdir()) == []


def test_malformed_settings_leave_saved_document_untouched(project):
    saved = save(project)
    invalid = copy.deepcopy(saved['settings']); invalid['detail'] = float('nan')
    with pytest.raises(ValueError):
        save(project, invalid, 1)
    assert docs.read_document(project, 'composition') == saved


def test_document_routes_report_conflicts_missing_and_invalid_versions(project):
    from studio_routes.world_actions import dispatch_world_action_route
    from studio_routes.world_tools import dispatch_world_tool_route
    path = f'/api/worlds/{project.name}/map-documents'
    body = dict(id='composition', revision=0, name='My atlas', settings=composition())
    write = lambda data: dispatch_world_action_route(path, body=data, worlds_root=str(project.parent))
    read = lambda query: dispatch_world_tool_route(path, query=query, worlds_root=str(project.parent))
    assert read({}).body == {'documents': [], 'damaged': []}
    assert write(body).body['document']['revision'] == 1
    assert write(body).status == 409
    assert read({'id': ['composition']}).body['document']['name'] == 'My atlas'
    assert read({'id': ['missing']}).status == 404
    assert read({'id': ['composition'], 'revision': ['0']}).status == 400
    assert write({**body, 'id': '../outside'}).status == 400


def test_map_document_storage_is_authored_and_included_in_backup():
    from world.storage import classify_path, backup_excludes
    path = 'map_documents/art-' + 'a' * 64 + '.png'
    assert classify_path(path) == 'authored'
    assert not backup_excludes(path)


def test_backup_import_rebinds_authored_label_identity(project, tmp_path):
    settings = composition()
    settings['appearance']['label_edits'] = {'world': project.name, 'items': [
        {'id': 'town:t1', 'token': 'a' * 16, 'text': 'Authored name'}]}
    save(project, settings)
    archive = project_backup.export_project_backup(str(project))
    imports = tmp_path / 'imports'; imports.mkdir()
    imported = project_backup.import_project_backup(archive, str(imports))
    loaded = docs.read_document(imports / imported['world_id'], 'composition')
    assert loaded['settings']['appearance']['label_edits'] == {
        'world': imported['world_id'], 'items': settings['appearance']['label_edits']['items']}
