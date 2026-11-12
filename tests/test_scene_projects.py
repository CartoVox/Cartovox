"""Standalone projects have real persistence without synthetic world data."""
import base64
import io
import zipfile

import numpy as np
import pytest

from world import scene_projects as scenes, map_documents as docs, render_studio as rs
from studio_routes.scenes import dispatch_scene_route
from test_map_objects import item, png_asset


@pytest.fixture
def library(tmp_path, monkeypatch):
    monkeypatch.setattr(scenes, 'data_root', lambda: str(tmp_path))
    return tmp_path


def test_create_render_reopen_backup_and_import_without_worlds(library, monkeypatch):
    scene=scenes.create('Tower interior','tall')
    folder=scenes.resolve(scene['id'])
    assert not (library/'worlds').exists()
    assert not list(folder.rglob('*.npz')) and not (folder/'world.json').exists()
    doc=docs.read_document(folder,'composition')
    assert doc['settings']['appearance']['scene']['space']=='local'
    doc['settings']['appearance']['assets']=[png_asset()]
    doc['settings']['appearance']['objects']=[item(kind='art',asset='art-1',y=75)]
    docs.save_document(folder,doc)
    def no_world(*args,**kwargs):raise AssertionError('Scene renderer loaded terrain')
    monkeypatch.setattr(rs,'Source',no_world)
    manifest=rs.render(str(folder),str(library/'render'),**doc['settings'])
    pixels=np.asarray(rs.flatten(manifest,str(library/'render')))
    assert manifest['honesty']['simulation'] is None
    archive=scenes.export_backup(scene['id'])
    imported=scenes.import_backup(base64.b64encode(archive).decode())
    restored=docs.read_document(scenes.resolve(imported['id']),'composition')
    assert restored['settings']==doc['settings']
    assert len(restored['history'])==2
    copied=rs.render(str(scenes.resolve(imported['id'])),str(library/'copy'),**restored['settings'])
    assert np.array_equal(pixels,np.asarray(rs.flatten(copied,str(library/'copy'))))


def test_trash_restore_keeps_all_documents(library):
    scene=scenes.create('Keep')
    before=docs.read_document(scenes.resolve(scene['id']),'composition')
    scenes.move(scene['id'])
    assert not scenes.listing()['scenes'] and len(scenes.listing()['trash'])==1
    with pytest.raises(FileNotFoundError):scenes.resolve(scene['id'])
    scenes.move(scene['id'],restore=True)
    assert docs.read_document(scenes.resolve(scene['id']),'composition')==before


def test_scene_routes_use_scene_directory_and_reject_geographic_recipe(library):
    create=dispatch_scene_route('POST','/api/scenes',body={'name':'Local'})
    assert create.status==201
    identifier=create.body['scene']['id'];url=f'/api/scenes/{identifier}'
    read=dispatch_scene_route('GET',url+'/map-documents',query={'id':['composition']})
    document=read.body['document']
    assert dispatch_scene_route('POST',url+'/render-studio/plan',body=document['settings']).status==200
    document['settings']['layers']=['land']
    rejected=dispatch_scene_route('POST',url+'/map-documents',body=document)
    assert rejected.status==400
    assert docs.read_document(scenes.resolve(identifier),'composition')['revision']==1
    assert dispatch_scene_route('GET',url+'/backup').body.startswith(b'PK')
    assert dispatch_scene_route('GET','/api/scenes/../file').status==404
    assert dispatch_scene_route('POST',url+'/trash',context={'render_job':lambda _: {'status':'running'}}).status==409


@pytest.mark.parametrize('filename',['../escape','map_documents/../../escape','/absolute','world_data.npz'])
def test_unsafe_backups_leave_no_partial_project(library, filename):
    buffer=io.BytesIO()
    with zipfile.ZipFile(buffer,'w') as archive:archive.writestr(filename,b'bad')
    with pytest.raises(ValueError):scenes.import_backup(base64.b64encode(buffer.getvalue()).decode())
    assert not list(scenes.root().glob('scene_*'))
    assert not list(scenes.root().glob('.import-*'))


def test_corrupt_snapshot_backup_is_rejected_without_changing_source(library):
    scene=scenes.create('Safe')
    buffer=io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(scenes.export_backup(scene['id']))) as source:
        with zipfile.ZipFile(buffer,'w') as target:
            for name in source.namelist():
                target.writestr(name,b'{}' if '/snapshot-' in name else source.read(name))
    with pytest.raises(ValueError,match='damaged'):
        scenes.import_backup(base64.b64encode(buffer.getvalue()).decode())
    assert len(scenes.listing()['scenes'])==1


def test_symlink_scene_library_and_trash_are_rejected(library,tmp_path):
    scene=scenes.create('Safe')
    outside=tmp_path/'outside';outside.mkdir()
    (scenes.root()/'.trash').symlink_to(outside,target_is_directory=True)
    with pytest.raises(ValueError):scenes.move(scene['id'])
    assert not list(outside.iterdir())


@pytest.mark.parametrize('settings', [None, [], {'appearance': []}, {'appearance': {'scene': []}}])
def test_malformed_scene_settings_are_client_errors(library, settings):
    scene = scenes.create('Safe')
    response = dispatch_scene_route('POST', f"/api/scenes/{scene['id']}/map-documents",
                                   body={'settings': settings})
    assert response.status == 400
    assert docs.read_document(scenes.resolve(scene['id']), 'composition')['revision'] == 1


def test_changing_save_folder_copies_scenes_and_trash_without_worlds(library, monkeypatch):
    from world import paths
    active, trash = scenes.create('Active'), scenes.create('Trash')
    scenes.move(trash['id'])
    target = library / 'new-location'
    monkeypatch.setattr(paths, 'data_root', lambda: library)
    monkeypatch.setattr(paths, 'storage_preference_path', lambda: library / 'preference.json')
    result = paths.set_data_root_preference(target)
    assert result['copied_worlds'] == 0
    for suffix in (active['id'], '.trash/' + trash['id']):
        assert docs.read_document(target / 'scenes' / suffix, 'composition') == docs.read_document(library / 'scenes' / suffix, 'composition')
    with pytest.raises(ValueError, match='outside'):
        paths.set_data_root_preference(library / 'scenes' / 'nested')


def test_scene_copy_failure_keeps_preference_and_all_originals(library, monkeypatch):
    from world import paths
    scene = scenes.create('Safe')
    target = library / 'new-location'
    monkeypatch.setattr(paths, 'data_root', lambda: library)
    preference = library / 'preference.json'
    monkeypatch.setattr(paths, 'storage_preference_path', lambda: preference)
    def interrupted(source, destination):
        destination.mkdir()
        raise OSError('interrupted')
    monkeypatch.setattr(paths.shutil, 'copytree', interrupted)
    with pytest.raises(OSError, match='interrupted'):
        paths.set_data_root_preference(target)
    assert not preference.exists()
    assert not list((target / 'scenes').iterdir())
    assert docs.read_document(scenes.resolve(scene['id']), 'composition')['revision'] == 1


def test_a_standalone_scene_may_show_the_furniture_a_flat_scene_carries():
    local = {'scene': {'space': 'local'}}
    scenes.require_local({'layers': ['scene', 'compass', 'scale_bar', 'cartouche', 'border'],
                          'appearance': local})
    assert set(scenes.ALLOWED_LAYERS) - set(scenes.LAYERS) <= rs.LOCAL_SCENE_LAYERS
    # New scenes still start without it, and what needs a world stays out.
    assert 'compass' not in scenes.LAYERS
    with pytest.raises(ValueError, match='Standalone scenes'):
        scenes.require_local({'layers': ['scene', 'legend'], 'appearance': local})


def test_listing_scenes_waits_on_no_save_unless_an_import_needs_recovering(library, monkeypatch):
    # Recovery takes the library's write lock, which queues behind every save
    # of every document; a hotspots read beside a long Compendium save
    # answered 409. Listing only recovers when an import left a staging folder.
    from world import scene_tree, world_scene_import
    scene = scenes.create('Listed')
    called = []
    monkeypatch.setattr(scene_tree, 'recover', lambda folder: called.append('tree'))
    monkeypatch.setattr(world_scene_import, 'recover', lambda folder: called.append('world'))
    assert [row['id'] for row in scenes.listing()['scenes']] == [scene['id']]
    assert called == []
    (scenes.root() / '.tree-import-interrupted').mkdir()
    (scenes.root() / (world_scene_import.PREFIX + 'interrupted')).mkdir()
    scenes.listing()
    assert called == ['tree', 'world']
