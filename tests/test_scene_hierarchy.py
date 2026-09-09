"""Durable scene relationships: cycles, recovery, imports and stale writes."""
import base64
import json
import pytest
from world import scene_projects as scenes, scene_hierarchy as tree, map_documents as docs
from world.manifest import atomic_write_json
from studio_routes.scenes import dispatch_scene_route
from test_scene_projects import library


def set_parent(child,parent,revision=0):
    return tree.save(child['id'],dict(parent_id=parent['id'] if parent else '',revision=revision))


def test_create_nested_navigation_and_reparent_without_changing_documents(library):
    village=scenes.create('Village');inn=scenes.create('Inn',parent_id=village['id'])
    room=scenes.create('Room','tall',inn['id']);other=scenes.create('Other village')
    before=docs.read_document(scenes.resolve(room['id']),'composition')
    view=tree.read(room['id'])
    assert [row['id'] for row in view['ancestors']]==[village['id'],inn['id']]
    assert tree.read(inn['id'])['children'][0]['id']==room['id']
    choices={row['id'] for row in tree.read(village['id'])['choices']}
    assert not choices & {village['id'],inn['id'],room['id']}
    assert other['id'] in choices
    set_parent(inn,other)
    assert [row['id'] for row in tree.read(room['id'])['ancestors']]==[other['id'],inn['id']]
    assert docs.read_document(scenes.resolve(room['id']),'composition')==before
    assert tree.read(village['id'])['children']==[]
    assert not (library/'worlds').exists()


def test_cycle_self_parent_and_stale_revision_rejected_atomically(library):
    a=scenes.create('A');b=scenes.create('B',parent_id=a['id']);c=scenes.create('C',parent_id=b['id'])
    before=(scenes.resolve(a['id'])/'scene.json').read_bytes()
    for target in [a,b,c]:
        with pytest.raises(ValueError,match='ancestors'):set_parent(a,target)
        assert (scenes.resolve(a['id'])/'scene.json').read_bytes()==before
    set_parent(c,a)
    with pytest.raises(docs.DocumentConflict):set_parent(c,None)
    assert tree.read(c['id'])['parent']['id']==a['id']
    set_parent(c,None,1)
    assert tree.read(c['id'])['parent'] is None


def test_depth_limit_counts_entire_moved_subtree_and_creation_is_atomic(library):
    chain=[scenes.create('Root')]
    for i in range(1,8):chain.append(scenes.create(str(i),parent_id=chain[-1]['id']))
    with pytest.raises(ValueError,match='eight|8 levels'):
        scenes.create('Too deep',parent_id=chain[-1]['id'])
    assert len(scenes.listing()['scenes'])==8
    assert not list(scenes.root().glob('.create-*'))
    extra=scenes.create('New root')
    with pytest.raises(ValueError,match='8 levels'):set_parent(chain[0],extra)
    assert tree.read(chain[0]['id'])['parent'] is None


def test_trash_missing_identity_and_restore_reconnect(library):
    a=scenes.create('Village');b=scenes.create('Inn',parent_id=a['id'])
    scenes.move(a['id'])
    missing=tree.read(b['id'])
    assert missing['parent']['id']==a['id'] and not missing['ancestors']
    assert 'unavailable' in missing['message']
    scenes.move(a['id'],restore=True)
    assert tree.read(b['id'])['ancestors'][0]['id']==a['id']
    folder=scenes.resolve(a['id']);meta=scenes.metadata(folder);meta['created_at']+=1
    atomic_write_json(str(folder/'scene.json'),meta)
    assert not tree.read(b['id'])['ancestors']
    assert tree.read(a['id'])['children']==[]


def test_restore_cannot_reintroduce_cycle(library):
    a=scenes.create('A');b=scenes.create('B',parent_id=a['id'])
    set_parent(a,None);set_parent(b,None)
    set_parent(a,b,1)
    scenes.move(a['id'])
    # A is unavailable, so retain a durable missing-parent reference on B.
    folder=scenes.resolve(b['id']);meta=scenes.metadata(folder)
    meta['parent']=tree.reference(a);atomic_write_json(str(folder/'scene.json'),meta)
    with pytest.raises(ValueError,match='ancestors'):scenes.move(a['id'],restore=True)
    assert scenes.resolve(a['id'],trashed=True).is_dir()


def test_individual_backup_detaches_parent_but_retains_source_context(library):
    a=scenes.create('Village');b=scenes.create('Inn',parent_id=a['id']);c=scenes.create('Room',parent_id=b['id'])
    original=docs.read_document(scenes.resolve(b['id']),'composition')
    imported=scenes.import_backup(base64.b64encode(scenes.export_backup(b['id'])).decode())
    view=tree.read(imported['id'])
    assert not view['parent'] and view['source_parent']==tree.reference(a)
    assert not view['children'] and len(scenes.listing()['scenes'])==4
    assert docs.read_document(scenes.resolve(imported['id']),'composition')==original
    set_parent(imported,a)
    assert tree.read(imported['id'])['source_parent'] is None
    assert tree.read(b['id'])['children'][0]['id']==c['id']


@pytest.mark.parametrize('value',[{},[],{'id':'../escape','name':'bad','created_at':1},
    {'id':'scene_'+'a'*32,'name':'A','created_at':True},
    {'id':'scene_'+'a'*32,'name':'A','created_at':float('nan')}])
def test_invalid_parent_metadata_is_reported_as_damaged(library,value):
    a=scenes.create('A');folder=scenes.resolve(a['id']);meta=scenes.metadata(folder);meta['parent']=value
    (folder/'scene.json').write_text(json.dumps(meta))
    assert scenes.listing()['damaged']==[a['id']]


def test_hierarchy_routes_and_invalid_create(library):
    a=scenes.create('A');b=scenes.create('B')
    route=f"/api/scenes/{b['id']}/hierarchy"
    assert dispatch_scene_route('GET',route).body['revision']==0
    body={'revision':0,'parent_id':a['id']}
    assert dispatch_scene_route('POST',route,body=body).body['parent']['id']==a['id']
    assert dispatch_scene_route('POST',route,body=body).status==409
    assert dispatch_scene_route('POST','/api/scenes',body={'name':'Bad','parent_id':'../bad'}).status==400
    assert len(scenes.listing()['scenes'])==2


@pytest.mark.parametrize('value',[None,True,float('nan'),'yesterday'])
def test_damaged_creation_identity_cannot_break_other_scene_navigation(library,value):
    bad=scenes.create('Bad');good=scenes.create('Good')
    folder=scenes.resolve(bad['id']);meta=scenes.metadata(folder);meta['created_at']=value
    (folder/'scene.json').write_text(json.dumps(meta))
    assert scenes.listing()['damaged']==[bad['id']]
    assert tree.read(good['id'])['choices']==[]
