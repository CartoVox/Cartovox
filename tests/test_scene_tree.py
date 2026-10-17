"""Tree packages preserve complete maps and never publish partial imports."""
import base64
import hashlib
import io
import json
import os
from pathlib import Path
import zipfile
import pytest
from world import scene_tree as tree, scene_projects as scenes, scene_hierarchy as hierarchy, map_documents as docs
from world.manifest import atomic_write_json
from test_scene_projects import library
from test_map_objects import item,png_asset
from studio_routes.scenes import dispatch_scene_route


def bundle():
    root=scenes.create('Village');child=scenes.create('Tavern',parent_id=root['id']);leaf=scenes.create('Room',parent_id=child['id'])
    doc=docs.read_document(scenes.resolve(leaf['id']),'composition')
    doc['settings']['appearance'].update(objects=[item(kind='art',asset='art-1')],assets=[png_asset()])
    docs.save_document(scenes.resolve(leaf['id']),doc)
    return root,child,leaf


def encode(data):return base64.b64encode(data).decode()


def contents(data):
    with zipfile.ZipFile(io.BytesIO(data)) as archive:return {name:archive.read(name) for name in archive.namelist()}


def pack(files):
    out=io.BytesIO()
    with zipfile.ZipFile(out,'w') as archive:
        for name,data in files.items():archive.writestr(name,data)
    return out.getvalue()


def test_nested_roundtrip_preserves_art_history_and_independent_ids(library):
    root,child,leaf=bundle();before=docs.read_document(scenes.resolve(leaf['id']),'composition')
    result=tree.import_backup(encode(tree.export_backup(root['id'])))
    copied=result['scene'];assert result['count']==3 and copied['id']!=root['id']
    descendants=tree.connected(hierarchy.active_rows(),copied['id'])
    assert len(descendants)==3 and not {root['id'],child['id'],leaf['id']} & set(descendants)
    room=next(row for row in descendants.values() if row['name']=='Room')
    assert docs.read_document(scenes.resolve(room['id']),'composition')==before
    assert [r['name'] for r in hierarchy.read(room['id'])['ancestors']]==['Village (Imported)','Tavern']
    assert len(scenes.listing()['scenes'])==6
    assert not list(scenes.root().glob('.tree-import-*'))
    assert not list(scenes.root().glob('scene_*/.tree-import-owner'))


def test_subtree_keeps_external_parent_context_and_excludes_trash(library):
    root,child,leaf=bundle()
    result=tree.import_backup(encode(tree.export_backup(child['id'])))
    copied=result['scene'];assert result['count']==2 and not copied.get('parent')
    assert copied['source_parent']==hierarchy.reference(root)
    scenes.move(child['id'])
    exported=contents(tree.export_backup(root['id']))
    assert len(json.loads(exported['tree.json'])['scenes'])==1
    assert scenes.resolve(leaf['id']).exists()


@pytest.mark.parametrize('fault',['checksum','missing','extra','disconnect','cycle','identity','unsafe','corrupt-document'])
def test_invalid_packages_leave_library_unchanged(library,fault):
    root,child,leaf=bundle();files=contents(tree.export_backup(root['id']));manifest=json.loads(files['tree.json'])
    entry=next(e for e in manifest['scenes'] if e['id']==leaf['id'])
    if fault=='checksum':entry['sha256']='0'*64
    elif fault=='missing':del files[entry['file']]
    elif fault=='extra':files['surprise.txt']=b'bad'
    else:
        nested=contents(files[entry['file']]);meta=json.loads(nested['scene.json'])
        if fault=='disconnect':meta['parent']=None
        elif fault=='cycle':meta['parent']=hierarchy.reference(leaf)
        elif fault=='identity':meta['id']=root['id']
        elif fault=='unsafe':nested['../escape']=b'bad'
        elif fault=='corrupt-document':
            name=next(name for name in nested if name.startswith('map_documents/snapshot-'));nested[name]=b'{}'
        nested['scene.json']=json.dumps(meta).encode();files[entry['file']]=pack(nested)
        entry['sha256']=hashlib.sha256(files[entry['file']]).hexdigest()
    files['tree.json']=json.dumps(manifest).encode()
    with pytest.raises((ValueError,KeyError)):tree.import_backup(encode(pack(files)))
    assert len(scenes.listing()['scenes'])==3
    assert not list(scenes.root().glob('.tree-import-*'))


def test_capacity_and_expansion_limits_are_checked_before_publication(library,monkeypatch):
    root,_,_=bundle();data=tree.export_backup(root['id'])
    for i in range(96):(scenes.root()/('scene_'+f'{i:032x}')).mkdir()
    with pytest.raises(ValueError,match='100 active'):tree.import_backup(encode(data))
    assert not list(scenes.root().glob('.tree-import-*'))
    monkeypatch.setattr(tree,'MAX_EXPANDED',1)
    with pytest.raises(ValueError,match='expanded'):tree.import_backup(encode(data))


def test_mid_publication_failure_rolls_back_every_new_scene(library,monkeypatch):
    root,_,_=bundle();data=tree.export_backup(root['id']);rename=os.rename;calls=0
    def fail_second(source,destination):
        nonlocal calls
        if Path(source).parent.name=='ready':
            calls+=1
            if calls==2:raise OSError('simulated disk failure')
        return rename(source,destination)
    monkeypatch.setattr(os,'rename',fail_second)
    with pytest.raises(OSError,match='disk failure'):tree.import_backup(encode(data))
    assert len(scenes.listing()['scenes'])==3
    assert not list(scenes.root().glob('.tree-import-*'))


@pytest.mark.parametrize('phase',['pending','committed'])
def test_interrupted_publication_recovers_on_listing(library,phase):
    root,_,_=bundle();staged=scenes.root()/'.tree-import-test';staged.mkdir()
    (scenes.resolve(root['id'])/tree.MARKER).write_text(staged.name)
    atomic_write_json(str(staged/'transaction.json'),dict(phase=phase,ids=[root['id']]))
    inventory=scenes.listing()
    assert len(inventory['scenes'])==(2 if phase=='pending' else 3)
    assert not staged.exists()
    if phase=='committed':assert not (scenes.resolve(root['id'])/tree.MARKER).exists()


def test_recovery_refuses_to_delete_an_unowned_existing_scene(library):
    root,_,_=bundle();staged=scenes.root()/'.tree-import-test';staged.mkdir()
    atomic_write_json(str(staged/'transaction.json'),dict(phase='pending',ids=[root['id']]))
    with pytest.raises(ValueError,match='ownership'):scenes.listing()
    assert scenes.resolve(root['id']).exists()


def test_tree_routes(library):
    root,_,_=bundle();response=dispatch_scene_route('GET',f"/api/scenes/{root['id']}/tree-backup")
    assert response.status==200 and response.body.startswith(b'PK')
    imported=dispatch_scene_route('POST','/api/scenes/import-tree',body={'archive':encode(response.body)})
    assert imported.status==201 and imported.body['count']==3


def test_imported_world_context_never_reconnects_to_original_world(library):
    root,_,_=bundle();folder=scenes.resolve(root['id']);meta=scenes.metadata(folder)
    from world.scene_links import clean
    meta['link']=clean(dict(world_id='world_source',world_created_at=1,world_name='Original world'))
    atomic_write_json(str(folder/'scene.json'),meta)
    imported=tree.import_backup(encode(tree.export_backup(root['id'])))['scene']
    assert not imported.get('link') and imported['source_link']==meta['link']
    assert scenes.metadata(folder)['link']==meta['link']


def test_export_refuses_to_skip_damaged_active_entries(library):
    root,_,_=bundle();broken=scenes.root()/('scene_'+'f'*32)
    broken.symlink_to(library/'missing-scene',target_is_directory=True)
    with pytest.raises(ValueError,match='damaged active'):tree.export_backup(root['id'])
    assert broken.is_symlink()
