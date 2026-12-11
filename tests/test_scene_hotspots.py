"""Navigation pin persistence, identity, archive boundaries and conflict protection."""
import base64
import copy
import io
import json
import zipfile
import pytest
from world import scene_projects as scenes, scene_hotspots as pins, scene_hierarchy as tree, scene_tree
from world import map_documents as docs
from world.manifest import atomic_write_json
from studio_routes.scenes import dispatch_scene_route
from test_scene_projects import library
from test_scene_links import linked_world


def pin(target, **values):
    return dict(id='door', document='composition', label='Enter tavern', x=25, y=70,
                target=tree.reference(target), source_target=None, **values)


def save(scene, rows, revision=0):
    return pins.save(scene['id'], {'revision':revision, 'pins':rows})


def test_persistence_document_scope_conflict_and_undo(library):
    a=scenes.create('A'); b=scenes.create('B')
    folder=scenes.resolve(a['id']); before=docs.read_document(folder,'composition')
    doc=copy.deepcopy(before); doc.update(id='alternate', revision=0, name='Alternate'); docs.save_document(folder,doc)
    first=pin(b); other={**first,'id':'other','document':'alternate'}
    assert save(a,[first,other])['revision']==1
    assert pins.read(a['id'])['pins'][0]['available']
    assert docs.read_document(folder,'composition')==before
    with pytest.raises(docs.DocumentConflict):save(a,[])
    assert len(pins.read(a['id'])['pins'])==2
    save(a,[],1); save(a,[first,other],2)
    assert pins.read(a['id'])['revision']==3


def test_trash_restore_and_reused_identity(library):
    a=scenes.create('A'); b=scenes.create('B'); save(a,[pin(b)])
    scenes.move(b['id']); assert not pins.read(a['id'])['pins'][0]['available']
    save(a,[{**pin(b),'x':50}],1)  # Missing destinations can still be moved or removed.
    scenes.move(b['id'],restore=True); assert pins.read(a['id'])['pins'][0]['available']
    folder=scenes.resolve(b['id']); meta=scenes.metadata(folder); meta['created_at']+=1
    atomic_write_json(str(folder/'scene.json'),meta)
    assert not pins.read(a['id'])['pins'][0]['available']
    with pytest.raises(ValueError,match='unavailable'): save(a,[{**pin(b),'id':'new'}],2)


@pytest.mark.parametrize('patch', [dict(x=-1),dict(y=101),dict(x=True),dict(y=float('nan')),
    dict(label=''),dict(label='bad\nlabel'),dict(id='../bad'),dict(document='../bad'),
    dict(target={}),dict(target=None),dict(source_target=[]),dict(extra=1)])
def test_invalid_pin_rejected_without_writes(library,patch):
    a=scenes.create('A'); b=scenes.create('B')
    with pytest.raises(ValueError):save(a,[{**pin(b),**patch}])
    assert not (scenes.resolve(a['id'])/'hotspots.json').exists()


def test_capacity_duplicates_missing_documents_and_self(library):
    a=scenes.create('A'); b=scenes.create('B')
    for rows in [[pin(b),pin(b)],[{**pin(b),'id':str(i)} for i in range(101)],
                 [{**pin(b),'document':'absent'}],[pin(a)]]:
        with pytest.raises((ValueError,FileNotFoundError)):save(a,rows)
    assert pins.read(a['id'])['pins']==[]


def test_individual_archive_detaches_targets_and_validates_file(library):
    a=scenes.create('A'); b=scenes.create('B'); save(a,[pin(b)])
    packed=scenes.export_backup(a['id'])
    imported=scenes.import_backup(base64.b64encode(packed).decode())
    result=pins.read(imported['id'])['pins'][0]
    assert not result['target'] and result['source_target']==tree.reference(b) and not result['available']
    assert pins.read(a['id'])['pins'][0]['available']
    output=io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(packed)) as source,zipfile.ZipFile(output,'w') as target:
        for name in source.namelist():
            target.writestr(name, b'{"bad": true}' if name=='hotspots.json' else source.read(name))
    with pytest.raises(ValueError):scenes.import_backup(base64.b64encode(output.getvalue()).decode())
    assert len(scenes.listing()['scenes'])==3


def test_tree_rebinds_internal_links_only_and_keeps_map_history(library):
    a=scenes.create('A'); b=scenes.create('B',parent_id=a['id']); external=scenes.create('Outside')
    save(a,[pin(b),{**pin(external),'id':'outside'}]);save(b,[pin(a)])
    original=pins.read(a['id'])
    result=scene_tree.import_backup(base64.b64encode(scene_tree.export_backup(a['id'])).decode())
    root=result['scene']; child=tree.read(root['id'])['children'][0]
    restored=pins.read(root['id'])['pins']
    assert restored[0]['target']['id']==child['id'] and restored[0]['available']
    assert restored[1]['target'] is None and restored[1]['source_target']==tree.reference(external)
    assert pins.read(child['id'])['pins'][0]['target']['id']==root['id']
    assert pins.read(a['id'])['pins']==original['pins']
    assert pins.read(a['id'])['revision']==original['revision']


def test_corrupt_and_symlink_hotspots_block_export(library):
    a=scenes.create('A'); path=scenes.resolve(a['id'])/'hotspots.json'
    path.write_text('{broken')
    with pytest.raises(ValueError):scenes.export_backup(a['id'])
    path.unlink(); path.symlink_to(library/'missing')
    with pytest.raises(ValueError):scenes.export_backup(a['id'])


def test_routes_reject_stale_and_invalid_payloads(library):
    a=scenes.create('A'); b=scenes.create('B'); route=f"/api/scenes/{a['id']}/hotspots"
    assert dispatch_scene_route('GET',route).body['pins']==[]
    body=dict(revision=0,pins=[pin(b)])
    assert dispatch_scene_route('POST',route,body=body).status==200
    assert dispatch_scene_route('POST',route,body=body).status==409
    assert dispatch_scene_route('POST',route,body={'revision':1,'pins':False}).status==400


def test_tree_does_not_reconnect_previously_detached_source_pins(library):
    a=scenes.create('A'); b=scenes.create('B',parent_id=a['id'])
    save(a,[{**pin(b),'target':None,'source_target':tree.reference(b)}])
    result=scene_tree.import_backup(base64.b64encode(scene_tree.export_backup(a['id'])).decode())
    restored=pins.read(result['scene']['id'])['pins'][0]
    assert restored['target'] is None and restored['source_target']==tree.reference(b)


def test_exact_serialized_size_is_checked_before_atomic_write(library,monkeypatch):
    a=scenes.create('A'); b=scenes.create('B')
    monkeypatch.setattr(pins,'MAX_BYTES',100)
    with pytest.raises(ValueError,match='64 KiB'):save(a,[pin(b)])
    assert not (scenes.resolve(a['id'])/'hotspots.json').exists()


def test_undo_can_preserve_unavailable_references_without_enabling_them(library):
    a=scenes.create('A'); b=scenes.create('B'); saved=pin(b)
    save(a,[saved]); scenes.move(b['id']); save(a,[],1)
    result=pins.save(a['id'],dict(revision=2,pins=[saved],undo=True))
    assert result['pins'][0]['target']==tree.reference(b) and not result['pins'][0]['available']
    scenes.move(b['id'],restore=True)
    assert pins.read(a['id'])['pins'][0]['available']
    with pytest.raises(ValueError):pins.save(a['id'],dict(revision=3,pins=[pin(a)],undo=True))


def test_duplicate_destination_names_show_parent_context(library):
    a=scenes.create('A'); b=scenes.create('B'); c=scenes.create('Inn',parent_id=a['id']); d=scenes.create('Inn',parent_id=b['id'])
    labels=pins.read(a['id'])['choice_labels']
    assert labels[c['id']]=='A → Inn' and labels[d['id']]=='B → Inn'


def test_embedded_world_backup_preserves_pins_as_explicit_source_references(linked_world):
    from test_scene_links import connect
    from world import project_backup as backup
    a=scenes.create('Interior'); b=scenes.create('Other scene')
    connect(a,linked_world); save(a,[pin(b)])
    packed=backup.export_project_backup(str(linked_world))
    result=backup.import_project_backup(packed,str(linked_world.parent))
    restored=pins.read(result['scene_ids'][0])['pins'][0]
    assert restored['target'] is None and restored['source_target']==tree.reference(b)
    assert pins.read(a['id'])['pins'][0]['available']


def test_a_pin_carries_a_game_masters_note_and_rejects_an_overlong_one(library):
    a=scenes.create('A'); b=scenes.create('B')
    row={**pin(b), 'note': 'The guard knows the password.\nAsk for Mara.'}
    saved=save(a,[row])
    assert saved['pins'][0]['note'] == row['note']
    assert pins.read(a['id'])['pins'][0]['note'] == row['note']
    with pytest.raises(ValueError, match='400'):
        save(a,[{**row, 'note': 'x'*401}],1)
    assert pins.read(a['id'])['pins'][0]['note'] == row['note']
