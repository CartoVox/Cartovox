"""Shared structures preserve data, reject unsafe input, and recover independently."""
import io
import json
from pathlib import Path
import shutil
import subprocess

from PIL import Image
import pytest
from world import structure_library as lib, render_studio
from studio_routes.registry import dispatch_exact_route
from test_map_structures import structure
from test_map_objects import item


@pytest.fixture
def library(tmp_path, monkeypatch):
    monkeypatch.setattr(lib, 'data_root', lambda: tmp_path)
    return tmp_path


def test_structure_validation_matches_portable_browser_contract(library):
    spec = structure(); spec['objects'][0]['layer'] = 'source-layer'
    script="const api=require(process.argv[1]);process.stdout.write(JSON.stringify(api.validate(JSON.parse(process.argv[2]),JSON.parse(process.argv[3]))))"
    result=subprocess.run([shutil.which('node'),'-e',script,str(Path(__file__).parents[1]/'web/render-structures.js'),json.dumps(spec),json.dumps(render_studio.catalog())],text=True,capture_output=True,check=True)
    assert lib.clean_structure(spec)==json.loads(result.stdout)


@pytest.mark.parametrize('patch', [{'version':2}, {'objects':[]}, {'canvas_height':True}, {'canvas_height':float('nan')},
    {'canvas_height':2001}, {'name':'\n'}, {'extra':1}, {'assets':[]}, {'objects':[item(blend='erase')]},
    {'objects':[item(id='same'),item(id='same')]}, {'objects':[item(asset='missing',kind='art')]}])
def test_rejected_input_leaves_no_library_entry(library, patch):
    with pytest.raises(ValueError):lib.create({**structure(),**patch})
    assert not list(library.rglob('entry.json'))


def test_save_read_preview_metadata_trash_restore_export(library):
    saved=lib.create(structure(),'keep, rooms',{'kind':'selection','name':'Northern keep'})
    assert lib.listing()['entries']==[saved]
    before=lib.read(saved['id'])['structure']
    assert before['objects'][1]['locked'] and not before['objects'][1]['visible']
    preview=Image.open(io.BytesIO(lib.preview(saved['id'])))
    assert preview.width<=320 and preview.height<=240 and preview.getbbox()
    renamed=lib.update(dict(action='metadata',id=saved['id'],revision=1,name='Tower rooms',tags='fortress'))['entry']
    assert renamed['source']==saved['source'] and renamed['digest']==saved['digest']
    assert lib.read(saved['id'])['structure']['name']=='Tower rooms'
    trashed=lib.update(dict(action='trash',id=saved['id'],revision=2))['entry']
    assert trashed['trashed'] and lib.listing()['count']==1
    restored=lib.update(dict(action='restore',id=saved['id'],revision=3))['entry']
    assert not restored['trashed']
    portable=lib.read(saved['id'])['structure']
    duplicate=lib.create(portable)
    assert duplicate['id']!=saved['id']
    assert lib.read(duplicate['id'])['structure']==portable


def test_stale_mutations_and_active_deletion_are_rejected(library):
    saved=lib.create(structure());lib.update(dict(action='trash',id=saved['id'],revision=1))
    with pytest.raises(lib.Conflict):lib.update(dict(action='restore',id=saved['id'],revision=1))
    assert lib.metadata(saved['id'])['trashed']
    lib.update(dict(action='restore',id=saved['id'],revision=2))
    with pytest.raises(ValueError,match='trash'):lib.update(dict(action='delete',id=saved['id'],revision=3))


def test_failed_publication_and_metadata_write_preserve_previous_entries(library,monkeypatch):
    saved=lib.create(structure())
    def fail(*args,**kwargs):raise OSError('disk interrupted')
    monkeypatch.setattr(lib,'atomic_write_json',fail)
    with pytest.raises(OSError):lib.create(structure())
    with pytest.raises(OSError):lib.update(dict(action='trash',id=saved['id'],revision=1))
    assert lib.listing()['entries']==[saved] and not list(lib.root().glob('.new-*'))


def test_capacity_includes_trash_and_failed_save_is_atomic(library,monkeypatch):
    saved=lib.create(structure());lib.update(dict(action='trash',id=saved['id'],revision=1))
    monkeypatch.setattr(lib,'MAX_ENTRIES',1)
    with pytest.raises(ValueError,match='full'):lib.create(structure())
    assert lib.listing()['count']==1
    lib.update(dict(action='delete',id=saved['id'],revision=2))
    assert lib.listing()['count']==0
    monkeypatch.setattr(lib,'MAX_BYTES',1)
    with pytest.raises(ValueError,match='full'):lib.create(structure())
    assert lib.listing()['count']==0


def test_checksums_bad_metadata_and_unsafe_paths(library):
    saved=lib.create(structure());folder=lib.folder(saved['id'])
    (folder/'structure.json').write_text('{}')
    with pytest.raises(ValueError,match='damaged'):lib.read(saved['id'])
    (folder/'entry.json').write_text('{}')
    result=lib.listing();assert result['damaged']==[saved['id']] and result['entries']==[]
    for identifier in ('../escape','structure_../foo',''):
        with pytest.raises(ValueError):lib.read(identifier)


def test_symlinks_never_followed_or_deleted(library,tmp_path):
    saved=lib.create(structure());folder=lib.folder(saved['id'])
    external=tmp_path/'outside';external.write_text('retain')
    (folder/'structure.json').unlink();(folder/'structure.json').symlink_to(external)
    with pytest.raises(ValueError):lib.read(saved['id'])
    with pytest.raises(ValueError):lib.create(structure())
    trashed=lib.update(dict(action='trash',id=saved['id'],revision=1))['entry']
    with pytest.raises(ValueError):lib.update(dict(action='delete',id=saved['id'],revision=trashed['revision']))
    assert external.read_text()=='retain'


def test_removing_catalog_entry_never_removes_placed_scene_art(library,monkeypatch):
    from world import scene_projects as scenes, map_documents as docs
    monkeypatch.setattr(scenes,'data_root',lambda:library)
    saved=lib.create(structure());spec=lib.read(saved['id'])['structure']
    scene=scenes.create('Independent');folder=scenes.resolve(scene['id'])
    doc=docs.read_document(folder,'composition');doc['settings']['appearance'].update(objects=spec['objects'],assets=spec['assets'])
    acknowledged=docs.save_document(folder,doc)
    lib.update(dict(action='trash',id=saved['id'],revision=1));lib.update(dict(action='delete',id=saved['id'],revision=2))
    assert docs.read_document(folder,'composition')==acknowledged


def test_changing_save_folder_copies_library_and_trash(library,monkeypatch,tmp_path):
    from world import paths
    saved=lib.create(structure());lib.update(dict(action='trash',id=saved['id'],revision=1))
    monkeypatch.setattr(paths,'data_root',lambda:library)
    monkeypatch.setattr(paths,'storage_preference_path',lambda:library/'storage-pref.json')
    target=tmp_path/'new-location';paths.set_data_root_preference(target)
    assert (target/'structure-library'/saved['id']/'structure.json').read_bytes()==(lib.folder(saved['id'])/'structure.json').read_bytes()
    monkeypatch.setattr(lib,'data_root',lambda:target)
    assert lib.read(saved['id'])['entry']['trashed']
    with pytest.raises(ValueError,match='outside'):paths.set_data_root_preference(library/'structure-library'/'nested')
    assert not (library/'structure-library'/'nested').exists()


def test_http_routes_and_conflict_status(library):
    url='/api/structure-library'
    saved=dispatch_exact_route('POST',url,body={'action':'save','structure':structure()})
    assert saved.status==201;identifier=saved.body['entry']['id']
    assert dispatch_exact_route('GET',url).body['count']==1
    assert dispatch_exact_route('GET',url,query={'id':[identifier]}).body['structure']['name']=='Tower courtyard'
    image=dispatch_exact_route('GET',url+'/preview',query={'id':[identifier]})
    assert image.content_type=='image/png' and image.body.startswith(b'\x89PNG')
    assert dispatch_exact_route('POST',url,body={'action':'trash','id':identifier,'revision':0}).status==409
    assert dispatch_exact_route('POST',url,body={'action':'save','structure':{}}).status==400
    assert dispatch_exact_route('GET',url,query={'id':['structure_'+'0'*32]}).status==404


def test_a_whole_library_archive_imports_once_and_all_or_nothing(library, monkeypatch):
    kept = lib.create(structure(), 'keep, stone', {'kind': 'selection', 'name': 'Harbor map'})
    lib.update(dict(action='metadata', id=kept['id'], revision=1, name='Gatehouse', tags='keep'))
    other = {**structure(), 'name': 'Well'}
    # What the panel's Export library writes for each entry.
    archived = [dict(structure=lib.read(kept['id'])['structure'], tags='keep', source=kept['source']),
                dict(structure=other, tags='water')]
    result = lib.import_entries(archived)
    assert [row['name'] for row in result['added']] == ['Well'] and result['skipped'] == ['Gatehouse']
    added = result['added'][0]
    assert added['tags'] == 'water' and added['source'] == {'kind': 'loaded', 'name': 'Well'}
    assert lib.import_entries(archived) == {'added': [], 'skipped': ['Gatehouse', 'Well']}
    # The same structure under other tags is another entry, as saving it twice would be.
    assert [row['tags'] for row in lib.import_entries([dict(structure=other, tags='')])['added']] == ['']
    with pytest.raises(ValueError, match='entry 2'):
        lib.import_entries([dict(structure={**structure(), 'name': 'Tower'}), dict(structure={**other, 'version': 2})])
    monkeypatch.setattr(lib, 'MAX_ENTRIES', 3)
    with pytest.raises(ValueError, match='Nothing was imported'):
        lib.import_entries([dict(structure={**structure(), 'name': 'Tower'})])
    assert lib.listing()['count'] == 3
    assert dispatch_exact_route('POST', '/api/structure-library', body={'action': 'import', 'entries': 'x'}).status == 400
