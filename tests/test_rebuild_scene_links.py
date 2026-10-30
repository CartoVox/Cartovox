"""Saved rebuilds reconnect scenes only after current-context review."""
import json
import pytest
from tests.test_rebuild_identity import source, prepared, decide
from world import scene_projects as scenes, scene_links as links, rebuild_scene_links as reconnect
from world import rebuild_drafts as drafts, rebuild_references as refs
from world.manifest import read_json, load_manifest, atomic_write_json
from world.map_documents import DocumentConflict
from studio_routes.scenes import dispatch_scene_route


def setup(source, monkeypatch, *, feature='C1', region=False, confirmed=True, remap=False, article=''):
    folder,state=prepared(source,monkeypatch)
    scene=scenes.create('Keep interior')
    manifest=load_manifest(str(source)); path=scenes.resolve(scene['id'])/'scene.json'
    item=read_json(str(path)); item.update(link_revision=1,link=dict(world_id=source.name,
        world_created_at=manifest['created_at'],world_revision=manifest['active_revision'],
        world_name='Original',region_id='regional_keep' if region else '',region_name='Keep district' if region else '',
        feature_id=feature,feature_name='Alpha' if feature else '',
        **(dict(article_id=article,article_name='Oldbridge · Town') if article else {})))
    atomic_write_json(str(path),item)
    state=drafts._read(folder);state['report']['references']=refs.capture(source);drafts._write(folder,state)
    if remap:
        from tests.test_rebuild_reassignment import reassign
        from tests.test_rebuild_manual_pairs import pair,target_key
        for key in ['C1','C3']: decide(source,state,key,'reject');reassign(source,state,key)
        pair(source,state,'C1',target_key(source,state,'Gamma'))
    if confirmed: decide(source,state,'C1')
    drafts.act(source,state['id'],'accept');target=source.parent/state['target_id']
    if region:
        atomic_write_json(str(target/'regional_projects.json'),{'projects':[{'id':'regional_keep','title':'Keep district','center':{'lat':0,'lon':0}}]})
    return scene,path,target


def command(proposal,region='clear'):
    return dict(rebuild_world_id=proposal['destination']['world_id'],proof=proposal['proof'],
                revision=proposal['revision'],region_choice=region)


@pytest.mark.parametrize('region_choice',['clear','retain'])
def test_review_then_reconnect_retains_source_and_artwork(source,monkeypatch,region_choice):
    scene,path,target=setup(source,monkeypatch,region=True)
    before=path.read_bytes();original=read_json(str(path))['link']
    drawing=path.parent/'artwork.txt';drawing.write_text('Untouched scene artwork')
    world_bytes=(source/'world.json').read_bytes()
    proposal=reconnect.preview(scene['id'],target.name)
    assert path.read_bytes()==before and proposal['region_review_required']
    assert proposal['destination']['feature_id']=='C1'
    assert proposal['region']['id']=='regional_keep'
    result=reconnect.save(scene['id'],command(proposal,region_choice))
    assert result['status']=='linked' and result['revision']==2
    assert result['link']['region_id']==('regional_keep' if region_choice=='retain' else '')
    assert result['source_link']==original and result['link']['world_id']==target.name
    assert drawing.read_text()=='Untouched scene artwork' and (source/'world.json').read_bytes()==world_bytes
    assert links.read(scene['id'])==result
    saved_bytes=path.read_bytes()
    assert reconnect.save(scene['id'],command(proposal,region_choice))==result
    assert path.read_bytes()==saved_bytes
    assert reconnect.preview(scene['id'],target.name)['already_reconnected']
    archive=scenes.export_backup(scene['id']);assert archive


@pytest.mark.parametrize('change',['scene','target_revision','target_name','target_geometry','proof','unconfirmed','legacy','origin'])
def test_stale_or_incomplete_evidence_never_changes_scene(source,monkeypatch,change):
    scene,path,target=setup(source,monkeypatch,confirmed=change!='unconfirmed')
    if change=='unconfirmed':
        with pytest.raises(ValueError,match='Confirm'): reconnect.preview(scene['id'],target.name)
        return
    proposal=reconnect.preview(scene['id'],target.name)
    if change=='scene':
        item=read_json(str(path));item['link_revision']+=1;atomic_write_json(str(path),item)
    elif change in ('target_revision','target_name'):
        item=load_manifest(str(target));item['active_revision' if change=='target_revision' else 'name']='changed';atomic_write_json(str(target/'world.json'),item)
    elif change=='target_geometry':
        item=read_json(str(target/'world_summary.json'));item['cradles'][0]['lat']=40;atomic_write_json(str(target/'world_summary.json'),item)
    elif change in ('legacy','origin'):
        p=target/('identity_review.json' if change=='legacy' else 'rebuild_origin.json');item=read_json(str(p))
        if change=='legacy': item['report']['reference_impact']['rows'][0].pop('source_link')
        else: item['draft_id']='other'
        atomic_write_json(str(p),item)
    else: proposal['proof']='incorrect'
    before=path.read_bytes()
    with pytest.raises((ValueError,DocumentConflict)): reconnect.save(scene['id'],command(proposal))
    assert path.read_bytes()==before


def test_world_only_context_and_explicit_region_choice(source,monkeypatch):
    scene,path,target=setup(source,monkeypatch,feature='',region=True,confirmed=False)
    proposal=reconnect.preview(scene['id'],target.name)
    before=path.read_bytes()
    with pytest.raises(ValueError,match='Explicitly'): reconnect.save(scene['id'],command(proposal,''))
    assert path.read_bytes()==before
    assert reconnect.save(scene['id'],command(proposal))['link']['feature_id']==''


def test_missing_region_offers_clear_only_and_routes_validate(source,monkeypatch):
    scene,path,target=setup(source,monkeypatch,region=True)
    (target/'regional_projects.json').unlink()
    response=dispatch_scene_route('GET',f"/api/scenes/{scene['id']}/link",query={'rebuild_world_id':[target.name]})
    proposal=response.body
    assert proposal['region'] is None
    response=dispatch_scene_route('POST',f"/api/scenes/{scene['id']}/link",body=command(proposal,'retain'))
    assert response.status==400
    response=dispatch_scene_route('POST',f"/api/scenes/{scene['id']}/link",body=command(proposal))
    assert response.status==200 and response.body['link']['region_id']==''


def test_atomic_write_failure_keeps_scene_and_can_retry(source,monkeypatch):
    scene,path,target=setup(source,monkeypatch);proposal=reconnect.preview(scene['id'],target.name);before=path.read_bytes()
    write=reconnect.atomic_write_json
    def fail(*args): raise OSError('controlled failure')
    monkeypatch.setattr(reconnect,'atomic_write_json',fail)
    with pytest.raises(OSError): reconnect.save(scene['id'],command(proposal))
    assert path.read_bytes()==before
    monkeypatch.setattr(reconnect,'atomic_write_json',write)
    assert reconnect.save(scene['id'],command(proposal))['status']=='linked'


def test_changed_region_and_empty_rebuild_request_do_not_unlink(source,monkeypatch):
    scene,path,target=setup(source,monkeypatch,region=True);proposal=reconnect.preview(scene['id'],target.name)
    before=path.read_bytes();region=read_json(str(target/'regional_projects.json'))
    region['projects'][0]['center']['lat']=20;atomic_write_json(str(target/'regional_projects.json'),region)
    with pytest.raises(DocumentConflict): reconnect.save(scene['id'],command(proposal,'retain'))
    response=dispatch_scene_route('POST',f"/api/scenes/{scene['id']}/link",body=dict(rebuild_world_id='',revision=1))
    assert response.status==400 and path.read_bytes()==before


def test_retry_does_not_override_a_later_manual_link(source,monkeypatch):
    scene,path,target=setup(source,monkeypatch);proposal=reconnect.preview(scene['id'],target.name)
    reconnect.save(scene['id'],command(proposal));links.save(scene['id'],dict(revision=2,world_id=''))
    before=path.read_bytes()
    with pytest.raises(DocumentConflict): reconnect.save(scene['id'],command(proposal))
    assert path.read_bytes()==before


def test_reassigned_entity_reconnects_to_confirmed_different_id(source,monkeypatch):
    scene,path,target=setup(source,monkeypatch,remap=True)
    proposal=reconnect.preview(scene['id'],target.name)
    assert proposal['original']['feature_id']=='C1' and proposal['destination']['feature_id']=='C3'
    assert reconnect.save(scene['id'],command(proposal))['link']['feature_id']=='C3'


@pytest.mark.parametrize('kept', [True, False])
def test_a_scene_keeps_its_article_when_the_rebuilt_copy_holds_it(source, monkeypatch, kept):
    scene, path, target = setup(source, monkeypatch, article='settlement:7')
    targets = links.targets

    def with_article(world_id):
        data = targets(world_id)
        if kept:
            data = dict(data, articles=[*data['articles'], {'id': 'settlement:7', 'name': 'Oldbridge · Town'}])
        return data
    monkeypatch.setattr(links, 'targets', with_article)
    proposal = reconnect.preview(scene['id'], target.name)
    assert proposal['destination'].get('article_id', '') == ('settlement:7' if kept else '')
    assert proposal['article_released'] is (not kept)
    result = reconnect.save(scene['id'], command(proposal))
    assert result['link'].get('article_id', '') == ('settlement:7' if kept else '')
