"""Isolation, completed measurements, provenance and publication recovery."""
import json
import shutil
import numpy as np
import pytest
from PIL import Image
from world import rebuild_drafts as drafts
from world.jobs import GenerationCancelled
from world.manifest import load_manifest, read_json
from tests.test_sculpt_preview import _world, _fingerprints
from studio_routes.jobs import post_rebuild_drafts


@pytest.fixture
def source(tmp_path, monkeypatch):
    monkeypatch.setenv('CARTOVOX_DATA_DIR', str(tmp_path))
    (tmp_path / 'worlds').mkdir()
    source = _world(tmp_path / 'worlds')
    (source / 'manuscript').mkdir(); (source / 'manuscript' / 'story.md').write_text('Keep my story')
    (source / 'world_summary.json').write_text(json.dumps({'cradles':[], 'names':{}, 'lore':{}}))
    for name in ['01_relief.png','02_biomes.png','12_civilisation.png']:
        Image.new('RGB',(100,50),'blue').save(source / name)
    return source


def submission():
    return dict(active_revision='r0003', override_strategy='append', overrides={'elevation_nudges':[
        dict(id='edit_rebuild_peak', mode='delta',lat=0,lon=0,radius_km=500,delta_m=1000)]})


class Handle:
    def __init__(self): self.error=None; self.done=False
    def log(self,*args): pass
    def progress(self,*args): pass
    def cancel(self): pass
    def complete(self,*args,**kwargs): self.done=True
    def fail(self,error): self.error=error
    def cancelled(self,*args,**kwargs): self.error='cancelled'


def ready(source, monkeypatch, identifier='a'*32):
    folder,state,_=drafts.reserve(source,submission(),identifier)
    def simulate(world_id,seed,preset,overrides,**kwargs):
        assert kwargs['register'] is False
        target=__import__('pathlib').Path(kwargs['output_dir'])
        assert target != source and target.parent==folder
        with np.load(target/'world_data.npz') as data: fields={key:data[key] for key in data.files}
        fields['elevation']=fields['elevation']+12
        np.savez_compressed(target/'world_data.npz',**fields)
    monkeypatch.setattr('world.override.resimulate_with_overrides',simulate)
    handle=Handle();drafts.run(handle,source,identifier)
    assert handle.done and not handle.error
    return folder,state


def test_draft_list_get_reads_while_project_documents_are_locked(source, monkeypatch):
    from threading import Event, Thread
    from types import SimpleNamespace

    import studio
    from world.document_lock import DocumentBusy, document_lock

    _folder, state, _created = drafts.reserve(source, submission(), "a" * 32)
    held, release = Event(), Event()

    def write():
        with document_lock(source):
            held.set()
            release.wait(5)

    writer = Thread(target=write)
    writer.start()
    try:
        assert held.wait(3)
        with pytest.raises(DocumentBusy):
            with document_lock(source, timeout=0):
                pytest.fail("the competing write acquired the lock")
        monkeypatch.setattr(studio, "worlds_dir", lambda: str(source.parent))
        handler = studio.StudioHandler.__new__(studio.StudioHandler)
        handler.server = SimpleNamespace(server_address=("127.0.0.1", 43125))
        handler.headers = {"Host": "127.0.0.1:43125"}
        handler.command = "GET"
        handler.path = f"/api/worlds/{source.name}/rebuild-drafts"
        handler._window_allowed = lambda: True
        responses = []
        handler._send_json = lambda body, status=200: responses.append((status, body))
        handler.do_GET()
        assert held.is_set() and writer.is_alive()
        [(status, body)] = responses
        assert status == 200
        assert [row["id"] for row in body["drafts"]] == [state["id"]]
    finally:
        release.set()
        writer.join(5)
    assert not writer.is_alive()


def test_draft_list_get_retries_a_file_removed_during_the_signature(source, monkeypatch):
    from studio_routes.world_read import get_rebuild_drafts

    real_list = drafts.list_drafts
    calls = []

    def changing_list(directory):
        calls.append(directory)
        if len(calls) == 1:
            raise FileNotFoundError("source file changed during the walk")
        return real_list(directory)

    monkeypatch.setattr(drafts, "list_drafts", changing_list)
    assert get_rebuild_drafts(source.name, str(source), {}, {}).body == {"drafts": []}
    assert calls == [str(source), str(source)]


def test_build_and_accept_never_change_source_and_retain_authored_files(source,monkeypatch):
    before=_fingerprints(source)
    folder,state=ready(source,monkeypatch)
    assert _fingerprints(source)==before
    result=drafts.act(source,state['id'],'status')
    assert result['status']=='ready' and not result['stale']
    assert result['report']['fields'][0]['minimum']==pytest.approx(12,abs=.001)
    assert result['report']['fields'][2]['available'] is False
    assert len(result['report']['images'])==3
    accepted=drafts.act(source,state['id'],'accept')
    target=source.parent/accepted['target_id']
    assert (target/'manuscript'/'story.md').read_text()=='Keep my story'
    assert load_manifest(str(target))['id']==target.name
    assert not (folder/'world').exists()
    assert drafts.act(source,state['id'],'accept')['target_id']==target.name
    assert _fingerprints(source)==before
    assert not (folder/'world').exists()


def test_discard_is_local_and_repeatable(source,monkeypatch):
    before=_fingerprints(source);folder,state=ready(source,monkeypatch)
    assert drafts.act(source,state['id'],'discard')['status']=='discarded'
    assert drafts.act(source,state['id'],'discard')['status']=='discarded'
    assert not (folder/'world').exists() and not (folder/'before').exists()
    assert _fingerprints(source)==before


def test_changed_source_prevents_acceptance(source,monkeypatch):
    folder,state=ready(source,monkeypatch)
    (source/'manuscript'/'story.md').write_text('New words')
    assert drafts.act(source,state['id'],'status')['stale']
    with pytest.raises(RuntimeError,match='source world changed'): drafts.act(source,state['id'],'accept')
    assert (folder/'world').is_dir()


def test_interrupted_publish_recovers_same_identity(source,monkeypatch):
    folder,state=ready(source,monkeypatch)
    real=drafts._write
    def crash(path,value):
        if value['status']=='accepted': raise OSError('disk interruption')
        return real(path,value)
    monkeypatch.setattr(drafts,'_write',crash)
    with pytest.raises(OSError): drafts.act(source,state['id'],'accept')
    monkeypatch.setattr(drafts,'_write',real)
    assert drafts.act(source,state['id'],'accept')['status']=='accepted'
    # Saved under the copy's name and the draft's identity (world/world_ids.py).
    assert state['target_id'].endswith('-'+'a'*8)
    assert len(list(source.parent.glob(state['target_id'])))==1


def test_copy_race_and_worker_failure_preserve_original(source,monkeypatch):
    folder,state,_=drafts.reserve(source,submission(),'b'*32)
    (source/'manuscript'/'story.md').write_text('Changed before worker')
    handle=Handle();drafts.run(handle,source,state['id'])
    assert 'changed before copying' in str(handle.error)
    assert drafts.act(source,state['id'],'status')['status']=='failed'
    assert not (folder/'world').exists()


def test_cancel_during_copy_is_discardable(source,monkeypatch):
    folder,state,_=drafts.reserve(source,submission(),'c'*32)
    handle=Handle()
    def cancel(): raise GenerationCancelled('user stopped draft')
    handle.cancel=cancel
    drafts.run(handle,source,state['id'])
    assert drafts.act(source,state['id'],'status')['status']=='cancelled'
    assert drafts.act(source,state['id'],'discard')['status']=='discarded'


def test_duplicate_request_and_identity_validation(source):
    _,state,created=drafts.reserve(source,submission(),'a'*32);assert created
    assert drafts.reserve(source,submission(),'a'*32)[2] is False
    changed=submission();changed['override_strategy']='replace'
    with pytest.raises(ValueError,match='different edits'): drafts.reserve(source,changed,'a'*32)
    with pytest.raises(ValueError): drafts.act(source,'../outside','discard')
    with pytest.raises(RuntimeError): drafts.reserve(source,{**submission(),'active_revision':'r0001'},'b'*32)


def test_other_world_cannot_read_or_discard_draft(source):
    drafts.reserve(source,submission(),'a'*32)
    other=source.parent/'world_other';shutil.copytree(source,other)
    with pytest.raises(ValueError,match='another world'): drafts.act(other,'a'*32,'discard')


def test_external_inputs_and_symlinks_rejected_without_source_writes(source,tmp_path):
    config=read_json(str(source/'world_config.json'));config['terrain_heightmap_path']=str(tmp_path/'outside.png')
    (source/'world_config.json').write_text(json.dumps(config))
    with pytest.raises(ValueError,match='inputs'): drafts.reserve(source,submission(),'a'*32)
    config.pop('terrain_heightmap_path');(source/'world_config.json').write_text(json.dumps(config))
    (source/'linked.md').symlink_to(source/'manuscript'/'story.md')
    with pytest.raises(ValueError,match='linked files'): drafts.reserve(source,submission(),'b'*32)


def test_queued_job_protects_acceptance_and_is_reported(source,monkeypatch):
    folder,state=ready(source,monkeypatch)
    monkeypatch.setattr(drafts.REGISTRY,'status_snapshot',lambda *args:{'status':'queued','current_step':'Waiting'})
    with pytest.raises(RuntimeError,match='current world job'): drafts.act(source,state['id'],'accept')
    state['status']='queued';drafts._write(folder,state)
    assert drafts.act(source,state['id'],'status')['status']=='queued'


def test_route_retries_do_not_launch_twice(source):
    launches=[]
    def launch(spec): launches.append(spec);return {'status':'queued','draft_id':'e'*32},202
    payload={**submission(),'action':'start','id':'e'*32}
    first=post_rebuild_drafts(source.name,str(source),payload,{'launch':launch})
    second=post_rebuild_drafts(source.name,str(source),payload,{'launch':launch})
    assert first.status==202 and second.status==200 and len(launches)==1
    assert launches[0].world_id!='world_preview'
    assert launches[0].cancellable


def test_draft_status_keeps_the_boundary_review_and_provenance(source):
    _folder,state,_=drafts.reserve(source,submission(),'d'*32)
    row=drafts.act(source,state['id'],'status')
    boundary=row['local_regeneration']
    assert boundary['review_id'].startswith('local_')
    assert boundary['requested_footprint']['cells']>0
    assert boundary['execution']['selective_available'] is False
    assert boundary['provenance']['active_revision']=='r0003'


def test_missing_numeric_output_fails_closed(source,monkeypatch):
    folder,state,_=drafts.reserve(source,submission(),'f'*32)
    monkeypatch.setattr('world.override.resimulate_with_overrides',lambda *args,**kwargs:None)
    handle=Handle();drafts.run(handle,source,state['id'])
    assert 'new numerical archive' in str(handle.error)
    with pytest.raises(RuntimeError): drafts.act(source,state['id'],'accept')


def test_preview_render_cache_does_not_stale_draft(source,monkeypatch):
    _,state=ready(source,monkeypatch)
    (source/'renders').mkdir();(source/'renders'/'preview.png').write_bytes(b'new display cache')
    assert not drafts.act(source,state['id'],'status')['stale']


def test_source_copy_change_during_copy_fails_before_simulating(source,monkeypatch):
    _,state,_=drafts.reserve(source,submission(),'a'*32)
    real=shutil.copytree
    def copy(*args,**kwargs):
        result=real(*args,**kwargs)
        (source/'manuscript'/'story.md').write_text('Changed while copying')
        return result
    monkeypatch.setattr(drafts.shutil,'copytree',copy)
    handle=Handle();drafts.run(handle,source,state['id'])
    assert 'changed while copying' in str(handle.error)


def test_cancel_queued_draft_has_durable_cancelled_state(source,monkeypatch):
    _,state,_=drafts.reserve(source,submission(),'a'*32)
    monkeypatch.setattr(drafts.REGISTRY,'request_cancel',lambda world_id:({'status':'cancelled'},200))
    assert drafts.act(source,state['id'],'cancel')['status']=='cancelled'
    assert drafts.act(source,state['id'],'status')['status']=='cancelled'


def test_three_unfinished_draft_limit(source):
    for code in ['a','b','c']: drafts.reserve(source,submission(),code*32)
    with pytest.raises(ValueError,match='three drafts'): drafts.reserve(source,submission(),'d'*32)
    drafts.act(source,'a'*32,'discard')
    assert drafts.reserve(source,submission(),'d'*32)[2]


def test_failed_or_cancelled_drafts_do_not_fill_the_limit(source,monkeypatch):
    """A draft refused because another job was running stayed "failed" and
    counted, so three refused clicks blocked every new draft."""
    for code in ['a','b','c']:
        folder,state,_=drafts.reserve(source,submission(),code*32)
        state.update(status='failed' if code!='c' else 'cancelled'); drafts._write(folder,state)
    assert drafts.reserve(source,submission(),'d'*32)[2]


def test_invalid_rebuilt_elevations_are_not_accepted_as_a_comparison(source,tmp_path):
    target=tmp_path/'invalid';shutil.copytree(source,target)
    with np.load(target/'world_data.npz') as data: values={key:data[key] for key in data.files}
    values['elevation'][0,0]=float('nan');np.savez_compressed(target/'world_data.npz',**values)
    with pytest.raises(ValueError,match='invalid values'): drafts.compare(source,target)


def test_worker_captures_route_and_radius_baseline_for_continuity(source,monkeypatch):
    (source/'world_features.geojson').write_text(json.dumps({'features':[]}))
    folder,state=ready(source,monkeypatch)
    assert read_json(str(folder/'before'/'world_config.json'))==read_json(str(source/'world_config.json'))
    assert (folder/'before'/'world_features.geojson').read_bytes()==(source/'world_features.geojson').read_bytes()
    report=drafts.act(source,state['id'],'status')['report']['continuity']
    assert report['routes_available'] is True and report['radius_km']==6100
    assert drafts.act(source,state['id'],'accept')['report']['continuity']==report


@pytest.mark.parametrize('path', ['projection_sources/01_relief.png','projection_sources/02_biomes.png',
    'projections/equal-earth/presentation-v6/projection_sources/01_relief.uncaptioned.png',
    'styles/style_realms.png', 'styles/.style_realms.source.json',
    'projection_sources/01_relief.png.cache.json', '.geosites-cache/geosites.json','.geosites-cache/volcanic_ground.npz',
    '.deposits-cache/deposits.json'])
def test_display_cache_regeneration_does_not_invalidate_new_draft(source,monkeypatch,path):
    _,state=ready(source,monkeypatch)
    file=source/path;file.parent.mkdir(parents=True,exist_ok=True);file.write_bytes(b'regenerated display')
    assert not drafts.act(source,state['id'],'status')['stale']
    assert not drafts.list_drafts(source)[0]['stale']
    assert drafts.act(source,state['id'],'accept')['status']=='accepted'


@pytest.mark.parametrize('path',['projection_sources/authored.png','projections/mercator/01_relief.png',
    '01_relief.png','presentation.json','geosites/notes.json','.geosites-cache.json'])
def test_authored_or_exported_map_changes_still_invalidate_draft(source,monkeypatch,path):
    _,state=ready(source,monkeypatch)
    file=source/path;file.parent.mkdir(parents=True,exist_ok=True);file.write_bytes(b'changed author data')
    assert drafts.act(source,state['id'],'status')['stale']
    with pytest.raises(RuntimeError,match='changed'): drafts.act(source,state['id'],'accept')


def test_legacy_draft_freshness_is_not_silently_reinterpreted(source,monkeypatch):
    file=source/'projection_sources/01_relief.png';file.parent.mkdir();file.write_bytes(b'old display')
    folder,state=ready(source,monkeypatch)
    state.pop('signature_version');state['source_signature']=drafts.signature(source,1);drafts._write(folder,state)
    assert not drafts.act(source,state['id'],'status')['stale']
    assert not drafts.list_drafts(source)[0]['stale']
    file.write_bytes(b'new display')
    assert drafts.act(source,state['id'],'status')['stale']
    assert drafts.list_drafts(source)[0]['stale']


def test_display_file_used_as_simulation_input_is_always_checked(source,monkeypatch):
    file=source/'projection_sources/01_relief.png';file.parent.mkdir();file.write_bytes(b'input heightmap')
    config=read_json(str(source/'world_config.json'));config['terrain_heightmap_path']='projection_sources/01_relief.png'
    (source/'world_config.json').write_text(json.dumps(config))
    _,state=ready(source,monkeypatch)
    file.write_bytes(b'changed simulation input')
    assert drafts.act(source,state['id'],'status')['stale']
    with pytest.raises(RuntimeError,match='changed'): drafts.act(source,state['id'],'accept')


def test_a_picked_cell_reads_every_field_before_and_after(source,monkeypatch):
    folder,state=ready(source,monkeypatch)
    with np.load(folder/'before'/'world_data.npz') as data: shape=data['elevation'].shape; old=data['elevation'][3,5]
    result=post_rebuild_drafts(source.name,str(source),{'action':'cell','id':state['id'],'row':3,'col':5},{})
    assert result.status==200, result.body
    body=result.body
    assert (body['row'],body['col'])==(3,5)
    assert body['lat']==pytest.approx(90-(3.5)*180/shape[0],abs=1e-3)
    assert body['lon']==pytest.approx(-180+(5.5)*360/shape[1],abs=1e-3)
    elevation=next(row for row in body['fields'] if row['key']=='elevation')
    assert elevation['before']==pytest.approx(float(old),abs=.01)
    assert elevation['delta']==pytest.approx(12,abs=.01) and elevation['changed'] is True
    assert body['changed']==['Elevation']
    assert all(row['available'] is False for row in body['fields'] if row['key']=='temp_annual')
    outside=post_rebuild_drafts(source.name,str(source),{'action':'cell','id':state['id'],'row':shape[0],'col':0},{})
    assert outside.status==400 and 'outside the' in outside.body['error']
    garbled=post_rebuild_drafts(source.name,str(source),{'action':'cell','id':state['id'],'row':'north'},{})
    assert garbled.status==400


# --- replacing the world in place (A-7) ------------------------------------

def test_adopting_replaces_the_world_in_place_and_keeps_the_original(source,monkeypatch):
    before=_fingerprints(source)
    name=load_manifest(str(source))['name']
    folder,state=ready(source,monkeypatch)
    adopted=drafts.act(source,state['id'],'adopt')
    assert adopted['status']=='accepted' and adopted['adopted'] and adopted['original_kept']
    # The world keeps its folder, its id and its name; no second world appears.
    manifest=load_manifest(str(source))
    assert manifest['id']==source.name and manifest['name']==name
    assert not (source.parent/state['target_id']).exists()
    with np.load(source/'world_data.npz') as now, np.load(folder/drafts.REPLACED/'world_data.npz') as was:
        assert np.allclose(now['elevation']-was['elevation'],12,atol=.001)
    assert (source/'manuscript'/'story.md').read_text()=='Keep my story'
    origin=read_json(str(source/'rebuild_origin.json'))
    assert origin=={'draft_id':state['id'],'source_world_id':source.name,'adopted_in_place':True}
    # The replaced world waits beside the draft, exactly as it was.
    assert _fingerprints(folder/drafts.REPLACED)==before
    assert not (folder/'world').exists()
    # A retry after success changes nothing.
    assert drafts.act(source,state['id'],'adopt')['adopted']


def test_the_original_can_be_put_back_until_the_new_world_is_edited(source,monkeypatch):
    before=_fingerprints(source)
    folder,state=ready(source,monkeypatch)
    drafts.act(source,state['id'],'adopt')
    (source/'sky_names.json').write_text('{"figures":[]}')
    restored=drafts.act(source,state['id'],'restore-original')
    assert restored['status']=='restored' and not restored['adopted'] and not restored['original_kept']
    assert _fingerprints(source)==before
    assert not (folder/'adopted').exists() and not (folder/drafts.REPLACED).exists()
    # A put-back draft no longer counts against the three-draft limit.
    assert drafts.list_drafts(source)[0]['status']=='restored'


def test_editing_the_adopted_world_protects_it_from_being_put_back(source,monkeypatch):
    folder,state=ready(source,monkeypatch)
    drafts.act(source,state['id'],'adopt')
    (source/'manuscript'/'story.md').write_text('Written after replacing')
    with pytest.raises(RuntimeError,match='edited since'):
        drafts.act(source,state['id'],'restore-original')
    assert (source/'manuscript'/'story.md').read_text()=='Written after replacing'
    # Letting the original go frees its copy and keeps the new world.
    released=drafts.act(source,state['id'],'discard')
    assert released['adopted'] and not released['original_kept']
    assert not (folder/drafts.REPLACED).exists()


def test_a_changed_source_refuses_adoption_and_an_interrupted_swap_recovers(source,monkeypatch):
    folder,state=ready(source,monkeypatch)
    (source/'manuscript'/'story.md').write_text('New words')
    with pytest.raises(RuntimeError,match='source world changed'): drafts.act(source,state['id'],'adopt')
    assert (source/'manuscript'/'story.md').read_text()=='New words'
    (source/'manuscript'/'story.md').write_text('Keep my story')
    folder,state=ready(source,monkeypatch,identifier='b'*32)
    real=drafts._write
    def crash(path,value):
        if value['status']=='accepted': raise OSError('disk interruption')
        return real(path,value)
    monkeypatch.setattr(drafts,'_write',crash)
    with pytest.raises(OSError): drafts.act(source,state['id'],'adopt')
    monkeypatch.setattr(drafts,'_write',real)
    # The swap had happened; the retry recognises it instead of swapping again.
    result=drafts.act(source,state['id'],'adopt')
    assert result['status']=='accepted' and result['adopted'] and result['original_kept']
    assert load_manifest(str(source))['id']==source.name


def test_adoption_keeps_every_identity_that_still_matches():
    from world import rebuild_identity as identity
    report={'identity_review_version':1,'rows':[
        {'review_key':'s1','category':'settlement','reviewable':True,'before':{'id':'t1'},'after':{'id':'t1'}},
        {'review_key':'s2','category':'settlement','reviewable':True,'before':{'id':'t2'},'after':{'id':'t2'}},
        {'review_key':'s3','category':'settlement','reviewable':True,'before':{'id':'t3'},'after':{'id':'t3'}},
        {'review_key':'r1','category':'route','reviewable':True,'before':{'endpoints':['t1','t2']},'after':{'endpoints':['t1','t2']}},
        {'review_key':'r2','category':'route','reviewable':True,'before':{'endpoints':['t1','t3']},'after':{'endpoints':['t1','t3']}},
        {'review_key':'g1','category':'settlement','reviewable':False,'before':{'id':'t4'},'after':{}},
    ]}
    state={'identity_review':{'version':4,'decisions':{'s3':'reject'}}}
    import unittest.mock as mock
    with mock.patch.object(identity,'_paired_report',return_value=report):
        added=identity.confirm_matches(state)
    decisions=state['identity_review']['decisions']
    # Every unique pair is kept except the one the author rejected, and a
    # route only where both its ends are kept.
    assert decisions=={'s1':'confirm','s2':'confirm','s3':'reject','r1':'confirm'}
    assert added==3 and state['identity_review']['version']==5


@pytest.mark.parametrize('path', ['.map-tiles/tile.png', '.map-tiles/tile.json',
                                 '.cartovox-edit-session.json', '.cartovox-documents.lock',
                                 '.kept-answers/map-tile-source-1234.npz'])
def test_new_draft_survives_display_and_coordination_bookkeeping(source, monkeypatch, path):
    _, state = ready(source, monkeypatch)
    file = source / path
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_bytes(b'generated bookkeeping')
    assert not drafts.list_drafts(source)[0]['stale']
    assert drafts.act(source, state['id'], 'accept')['status'] == 'accepted'
    assert state['signature_version'] == drafts.SIGNATURE_VERSION


def test_version_two_draft_keeps_its_original_tile_signature(source, monkeypatch):
    file = source / '.map-tiles/tile.png'
    file.parent.mkdir()
    file.write_bytes(b'old tile')
    folder, state = ready(source, monkeypatch)
    state['signature_version'] = 2
    state['source_signature'] = drafts.signature(source, 2)
    drafts._write(folder, state)
    assert not drafts.list_drafts(source)[0]['stale']
    file.write_bytes(b'new tile')
    assert drafts.list_drafts(source)[0]['stale']


def test_tile_used_as_a_simulation_input_remains_checked(source, monkeypatch):
    file = source / '.map-tiles/tile.png'
    file.parent.mkdir()
    file.write_bytes(b'heightmap')
    config = read_json(str(source / 'world_config.json'))
    config['terrain_heightmap_path'] = '.map-tiles/tile.png'
    (source / 'world_config.json').write_text(json.dumps(config), encoding='utf-8')
    _, state = ready(source, monkeypatch)
    file.write_bytes(b'changed heightmap')
    assert drafts.list_drafts(source)[0]['stale']
    with pytest.raises(RuntimeError, match='changed'):
        drafts.act(source, state['id'], 'accept')


def test_previous_draft_keeps_its_style_receipt_signature(source, monkeypatch):
    file = source / 'styles/.style_realms.source.json'
    file.parent.mkdir()
    file.write_text('{"receipt": 1}')
    folder, state = ready(source, monkeypatch)
    state['signature_version'] = 3
    state['source_signature'] = drafts.signature(source, 3)
    drafts._write(folder, state)
    file.write_text('{"receipt": 2}')
    assert drafts.list_drafts(source)[0]['stale']


@pytest.mark.parametrize('path', ['styles/.style_realms.source.json', 'map_frames.json',
                                 'build_timings.json', 'atlas-provenance.json',
                                 '.kept-answers/authored-heightmap.png', 'sky_names.json'])
def test_derived_metadata_used_as_terrain_input_remains_checked(source, monkeypatch, path):
    file = source / path
    file.parent.mkdir(exist_ok=True)
    file.write_text('{"receipt": 1}')
    config = read_json(str(source / 'world_config.json'))
    config['terrain_heightmap_path'] = path
    (source / 'world_config.json').write_text(json.dumps(config))
    _, state = ready(source, monkeypatch)
    file.write_text('{"receipt": 2}')
    assert drafts.act(source, state['id'], 'status')['stale']


def test_regenerating_measured_map_frames_does_not_stale_draft(source, monkeypatch):
    file = source / 'map_frames.json'
    file.write_text('{"01_relief.png": {"lat_min": -90, "lat_max": 90}}')
    _, state = ready(source, monkeypatch)
    file.write_text(file.read_text())
    assert not drafts.act(source, state['id'], 'status')['stale']
    file.write_text('{"schema_version": 3, "frames": {"01_relief.png": {"mtime_ns": 123, "frame": null}}}')
    assert not drafts.act(source, state['id'], 'status')['stale']
    (source / '01_relief.png').write_bytes(b'changed actual saved map')
    assert drafts.act(source, state['id'], 'status')['stale']


def test_atlas_bookkeeping_does_not_stale_draft_but_world_names_do(source, monkeypatch):
    _, state = ready(source, monkeypatch)
    file = source / 'world_summary.json'
    data = json.loads(file.read_text())
    data['atlas_render'] = {'plates': ['new']}
    file.write_text(json.dumps(data))
    assert not drafts.act(source, state['id'], 'status')['stale']
    data['names'] = {'realms': {'realm_1': 'An authored name'}}
    file.write_text(json.dumps(data))
    assert drafts.act(source, state['id'], 'status')['stale']


def test_lazy_sheet_comparison_renders_only_in_the_copy_and_viewing_does_not_stale_it(source, monkeypatch):
    from pathlib import Path
    from world import data_sheets

    names = ['01_relief.png', '02_biomes.png', '12_civilisation.png']
    for name in names:
        (source / name).unlink()
    summary = source / 'world_summary.json'
    summary.write_text(json.dumps({**json.loads(summary.read_text()),
                                   'data_sheets': {'keys': dict.fromkeys(names, 'key')}}))

    def draw(root, name, _meta, folder):
        for filename in data_sheets.outputs(name):
            Image.new('RGB', (100, 50), 'green').save(Path(folder) / filename)

    monkeypatch.setattr(data_sheets, '_draw', draw)
    _, state = ready(source, monkeypatch)
    assert len(drafts.act(source, state['id'], 'status')['report']['images']) == 3
    assert not any((source / name).exists() for name in names)
    previous = drafts.signature(source, 6)
    data_sheets.ensure(source, names[0])
    assert drafts.signature(source, 6) != previous
    assert not drafts.act(source, state['id'], 'status')['stale']
    (source / 'my-picture.png').write_bytes(b'authored')
    assert drafts.act(source, state['id'], 'status')['stale']
