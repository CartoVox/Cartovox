"""Directed links survive independent batch lifecycle and world backup recovery."""
import json
import pytest
from world import lore_import as li, lore_relationships as lr
from test_lore_import import source
from test_typed_lore_import import save, choice
from test_lore_relationships import batch, link


def target(root):
    return save(root,[source('destinations.csv','title,aliases\nWatch,Guard\nPort,Harbor\nTide,Flood')],{str(i):choice(kind) for i,kind in enumerate(['faction','place','event'],1)})


def review(root,a,b,kind='member_of',destination='1'):
    return lr.preview(root,a['report']['id'],a['revision'],'1',destination,kind,b['report']['id'])


def apply(root,a,proposal):
    return lr.change(root,a['report']['id'],proposal['revision'],source=proposal['source']['id'],target=proposal['target']['id'],kind=proposal['type'],token=proposal['token'],target_batch=proposal['target']['batch_id'],target_revision=proposal['target_revision'])


def test_cross_batch_exact_identity_review_incoming_export_and_legacy_history(tmp_path):
    a=batch(tmp_path);b=target(tmp_path);local=link(tmp_path,a);proposal=review(tmp_path,local,b)
    assert proposal['target']['id']==proposal['source']['id']=='1'
    assert li.read(tmp_path,local['report']['id'])['revision']==local['revision']
    saved=apply(tmp_path,local,proposal)
    assert saved['relationships']['version']==2
    assert saved['relationship_records'][0]==local['relationship_records'][0]
    assert saved['relationship_records'][1]['target']==b['entities'][0]['id']
    assert saved['entities']==a['entities'] and li.read(tmp_path,b['report']['id'])['revision']==b['revision']
    incoming=li.read(tmp_path,b['report']['id'])['relationship_context']['links']
    assert len(incoming)==1 and incoming[0]['owner']==a['report']['id'] and incoming[0]['source']['name']=='Mira'
    undo=lr.change(tmp_path,a['report']['id'],saved['revision'],operation='undo')
    assert undo['relationship_records']==local['relationship_records']
    redo=lr.change(tmp_path,a['report']['id'],undo['revision'],operation='redo')
    assert redo['relationship_records']==saved['relationship_records']


def test_target_change_or_trash_after_review_rejects_save(tmp_path):
    a=batch(tmp_path);b=target(tmp_path);proposal=review(tmp_path,a,b)
    b=li.change_location(tmp_path,b['report']['id'],b['revision'],page_id='2',point=dict(lat=1,lon=2))
    with pytest.raises(li.Conflict,match='Target batch changed'):apply(tmp_path,a,proposal)
    proposal=review(tmp_path,a,b);li.move(tmp_path,b['report']['id'],b['revision'])
    with pytest.raises(li.Conflict,match='missing or trashed'):apply(tmp_path,a,proposal)
    assert li.read(tmp_path,a['report']['id'])['revision']==a['revision']


def test_lost_response_retry_does_not_add_history_after_target_change(tmp_path):
    a=batch(tmp_path);b=target(tmp_path);proposal=review(tmp_path,a,b);saved=apply(tmp_path,a,proposal)
    li.change_location(tmp_path,b['report']['id'],b['revision'],page_id='2',point=dict(lat=3,lon=4))
    retry=apply(tmp_path,a,proposal)
    assert retry['already_saved'] and retry['relationships']==saved['relationships']


def test_trash_restore_missing_target_and_remove_undo_keep_identity(tmp_path):
    a=batch(tmp_path);b=target(tmp_path);saved=apply(tmp_path,a,review(tmp_path,a,b));identifier=a['report']['id'];target_id=b['report']['id']
    li.move(tmp_path,target_id,b['revision'])
    trashed=li.read(tmp_path,identifier)
    assert trashed['revision']==saved['revision'] and trashed['relationship_context']['links'][0]['target']['status']=='trashed'
    assert li.read(tmp_path,target_id,True)['relationship_context']['links'][0]['source']['status']=='active'
    li.move(tmp_path,target_id,b['revision'],True)
    folder=li.batch_folder(tmp_path,target_id);missing=tmp_path/'offline';folder.rename(missing)
    unresolved=li.read(tmp_path,identifier)
    assert unresolved['relationship_context']['links'][0]['target']['status']=='missing'
    assert unresolved['relationship_context']['links'][0]['target']['name']=='Watch'
    removed=lr.change(tmp_path,identifier,saved['revision'],operation='remove',relationship_id=saved['relationships']['links'][0]['id'])
    undo=lr.change(tmp_path,identifier,removed['revision'],operation='undo')
    assert undo['relationship_records']==saved['relationship_records']
    missing.rename(folder)
    assert li.read(tmp_path,identifier)['relationship_context']['links'][0]['target']['status']=='active'


def test_unavailable_target_does_not_block_owner_recovery(tmp_path):
    a=batch(tmp_path);b=target(tmp_path);saved=apply(tmp_path,a,review(tmp_path,a,b))
    folder=li.batch_folder(tmp_path,b['report']['id']);(folder/'.import/relationships.json').write_text('{')
    read=li.read(tmp_path,a['report']['id'])
    assert read['relationship_context']['warnings'] and read['relationship_context']['links'][0]['target']['status']=='unavailable'
    assert not lr.change(tmp_path,a['report']['id'],saved['revision'],operation='undo')['relationship_records']


@pytest.mark.parametrize('foreign,destination,kind',[('../escape','1','member_of'),('lore-'+'0'*32,'1','member_of'),(None,'2','member_of'),(None,'999','related_to')])
def test_invalid_external_targets_preserve_owner(tmp_path,foreign,destination,kind):
    a=batch(tmp_path);b=target(tmp_path)
    with pytest.raises(ValueError):lr.preview(tmp_path,a['report']['id'],a['revision'],'1',destination,kind,foreign or b['report']['id'])
    assert li.read(tmp_path,a['report']['id'])['revision']==a['revision']


def test_cross_batch_world_backup_preserves_trash_and_link_history(tmp_path):
    from world.project_backup import export_project_backup,import_project_backup
    world=tmp_path/'world';world.mkdir();(world/'world.json').write_text(json.dumps(dict(id='world_source',name='QA',active_revision='r0001')));(world/'world_summary.json').write_text('{"name":"QA"}');(world/'world_data.npz').write_bytes(b'unchanged')
    a=batch(world);b=target(world);saved=apply(world,a,review(world,a,b));li.move(world,b['report']['id'],b['revision'])
    archive=export_project_backup(str(world));destination=tmp_path/'restored';destination.mkdir();restored=destination/import_project_backup(archive,str(destination))['world_id']
    read=li.read(restored,a['report']['id']);assert read['relationships']==saved['relationships']
    assert read['relationship_context']['links'][0]['target']['status']=='trashed'
    li.move(restored,b['report']['id'],b['revision'],True)
    assert li.read(restored,a['report']['id'])['relationship_context']['links'][0]['target']['status']=='active'
    assert not lr.change(restored,a['report']['id'],read['revision'],operation='undo')['relationship_records']


def test_cross_batch_route_passes_reviewed_target_contract(tmp_path):
    from studio_routes.world_actions import post_lore_import
    a=batch(tmp_path);b=target(tmp_path)
    payload=dict(id=a['report']['id'],revision=a['revision'],source='1',target='1',type='member_of',target_batch=b['report']['id'])
    proposal=post_lore_import('world_test',str(tmp_path),dict(action='relationship-preview',**payload),{});assert proposal.status==200
    saved=post_lore_import('world_test',str(tmp_path),dict(action='relationship',token=proposal.body['token'],target_revision=proposal.body['target_revision'],**payload),{})
    assert saved.status==200 and saved.body['relationship_records'][0]['target']==b['entities'][0]['id']


@pytest.mark.parametrize('field,value',[('target_batch',None),('target_type','unknown'),('target','../1')])
def test_invalid_saved_external_identity_is_rejected(tmp_path,field,value):
    a=batch(tmp_path);b=target(tmp_path);saved=apply(tmp_path,a,review(tmp_path,a,b))
    state=saved['relationships'];state['links'][0][field]=value
    (li.batch_folder(tmp_path,a['report']['id'])/'.import/relationships.json').write_text(json.dumps(state))
    with pytest.raises(ValueError):li.read(tmp_path,a['report']['id'])


def test_review_cannot_be_reused_for_a_different_batch_and_source_trash_is_visible(tmp_path):
    a=batch(tmp_path);b=target(tmp_path);other=save(tmp_path,[source('other.csv','title\nWatch')],{'1':choice('faction')})
    proposal=review(tmp_path,a,b);wrong=dict(proposal,target=dict(proposal['target'],batch_id=other['report']['id']))
    with pytest.raises(li.Conflict):apply(tmp_path,a,wrong)
    saved=apply(tmp_path,a,proposal);li.move(tmp_path,a['report']['id'],saved['revision'])
    incoming=li.read(tmp_path,b['report']['id'])['relationship_context']['links']
    assert incoming[0]['source']['status']=='trashed' and incoming[0]['target']['status']=='active'
    assert li.read(tmp_path,a['report']['id'],True)['relationship_records']==saved['relationship_records']
