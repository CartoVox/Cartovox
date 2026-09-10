"""Reviewed correspondence survives acceptance without assigning recycled IDs silently."""
import copy
import json
import zipfile
import pytest
from tests.test_rebuild_drafts import source, ready
from tests.test_sculpt_preview import _fingerprints
from tests.test_rebuild_continuity import summary, route
from world import rebuild_drafts as drafts, rebuild_identity as identities
from world.manifest import read_json, load_manifest, record_revision, restore_revision_files
from world.project_backup import export_project_backup


def prepared(source, monkeypatch):
    data=summary([('Alpha',0,0),('Beta',0,1),('Gamma',0,2)])
    (source/'world_summary.json').write_text(json.dumps(data))
    (source/'world_features.geojson').write_text(json.dumps({'features':[route()]}))
    folder,_=ready(source,monkeypatch)
    target=folder/'world';data['cradles'][1]['lat']=.1
    (target/'world_summary.json').write_text(json.dumps(data))
    state=drafts._read(folder);state['report']=drafts.compare(folder/'before',target);drafts._write(folder,state)
    return folder,state


def rows(source,state): return drafts.act(source,state['id'],'status')['report']['continuity']['rows']
def find(source,state,identifier): return next(row for row in rows(source,state) if row.get('before',{}).get('id')==identifier)

def decide(source,state,identifier,choice='confirm',version=None):
    report=drafts.act(source,state['id'],'status')['report']['continuity']
    row=next(row for row in report['rows'] if row.get('before',{}).get('id')==identifier)
    return drafts.act(source,state['id'],'review-identity',{'review_key':row['review_key'],'decision':choice,
                       'review_version':report['review_version'] if version is None else version})


def test_confirmed_identity_publishes_only_in_copy_and_is_used_in_later_report(source,monkeypatch):
    folder,state=prepared(source,monkeypatch);before=_fingerprints(source)
    origin={key:find(source,state,key)['source_identity']['entity_id'] for key in ['C1','C2','C3','road_1']}
    for key in ['C1','C2','road_1']: decide(source,state,key)
    accepted=drafts.act(source,state['id'],'accept');target=source.parent/state['target_id']
    ledger=read_json(str(target/identities.FILE))['records']
    for key in ['C1','C2']:
        assert ledger['settlement:Capital:'+key]['entity_id']==origin[key]
    assert ledger['route:Road:road_1']['entity_id']==origin['road_1']
    assert ledger['settlement:Capital:C3']['entity_id']!=origin['C3']
    again=drafts.compare(target,target)['continuity']
    row=next(row for row in again['rows'] if row.get('before',{}).get('id')=='C2')
    assert row['source_identity']=={'entity_id':origin['C2'],'registered':True,'binding':identities.binding(row['before'])}
    assert _fingerprints(source)==before and not (source/identities.FILE).exists()
    assert read_json(str(target/'identity_review.json'))['report']['review_counts']['confirm']==3
    assert drafts.act(source,state['id'],'accept')['target_id']==accepted['target_id']


def test_endpoint_confirmation_required_and_rejection_clears_dependent_route(source,monkeypatch):
    _,state=prepared(source,monkeypatch)
    assert find(source,state,'road_1')['can_confirm'] is False
    with pytest.raises(RuntimeError,match='endpoint'): decide(source,state,'road_1')
    decide(source,state,'C1');decide(source,state,'C2');decide(source,state,'road_1')
    decide(source,state,'C2','reject')
    assert find(source,state,'road_1')['decision']=='unreviewed'
    assert find(source,state,'C2')['decision']=='reject'
    decide(source,state,'C2','clear')
    assert find(source,state,'C2')['decision']=='unreviewed'


def test_review_version_conflicts_and_safe_retry(source,monkeypatch):
    _,state=prepared(source,monkeypatch)
    decide(source,state,'C1',version=0)
    assert decide(source,state,'C1',version=0)['report']['continuity']['review_version']==1
    with pytest.raises(RuntimeError,match='changed elsewhere'): decide(source,state,'C2',version=0)
    decide(source,state,'C1','reject')
    with pytest.raises(RuntimeError,match='changed elsewhere'): decide(source,state,'C1',version=0)


def test_source_changes_and_accepted_drafts_cannot_be_reviewed(source,monkeypatch):
    folder,state=prepared(source,monkeypatch)
    (source/'new-note.md').write_text('changed')
    with pytest.raises(RuntimeError,match='source changed'): decide(source,state,'C1')
    (source/'new-note.md').unlink()
    drafts.act(source,state['id'],'accept')
    with pytest.raises(RuntimeError,match='unaccepted'): decide(source,state,'C1')


def test_batch_is_atomic_and_bounded(source,monkeypatch):
    folder,state=prepared(source,monkeypatch)
    a=find(source,state,'C1')['review_key'];b=find(source,state,'C2')['review_key']
    payload={'review_version':0,'changes':[{'review_key':a,'decision':'confirm'},{'review_key':b,'decision':'invalid'}]}
    with pytest.raises(ValueError): drafts.act(source,state['id'],'review-identity',payload)
    assert identities.review_state(drafts._read(folder))['version']==0
    payload['changes'][1]['decision']='confirm'
    result=drafts.act(source,state['id'],'review-identity',payload)
    assert result['report']['continuity']['review_counts']['confirm']==2
    assert drafts.act(source,state['id'],'review-identity',payload)['report']['continuity']['review_version']==2
    with pytest.raises(ValueError,match='20'): drafts.act(source,state['id'],'review-identity',{'review_version':2,'changes':payload['changes']*11})


def test_changed_target_evidence_prevents_identity_acceptance(source,monkeypatch):
    folder,state=prepared(source,monkeypatch);decide(source,state,'C2')
    data=read_json(str(folder/'world'/'world_summary.json'));data['cradles'][1]['lat']=50
    (folder/'world'/'world_summary.json').write_text(json.dumps(data))
    with pytest.raises(RuntimeError,match='evidence changed'): drafts.act(source,state['id'],'accept')
    assert not (source.parent/state['target_id']).exists()


def test_changed_record_never_inherits_stale_ledger_binding(source,monkeypatch):
    _,state=prepared(source,monkeypatch);decide(source,state,'C1');old=find(source,state,'C1')['source_identity']['entity_id']
    drafts.act(source,state['id'],'accept');target=source.parent/state['target_id']
    data=read_json(str(target/'world_summary.json'));data['names']['cities']['C1']='Replacement'
    (target/'world_summary.json').write_text(json.dumps(data))
    row=next(row for row in drafts.compare(target,target)['continuity']['rows'] if row.get('before',{}).get('id')=='C1')
    assert row['source_identity']['registered'] is False and row['source_identity']['entity_id']!=old


def test_registry_and_review_survive_revision_restore_and_backup(source,monkeypatch):
    _,state=prepared(source,monkeypatch);decide(source,state,'C1');drafts.act(source,state['id'],'accept')
    target=source.parent/state['target_id'];revision=load_manifest(str(target))['active_revision']
    expected={name:(target/name).read_bytes() for name in [identities.FILE,'identity_review.json']}
    for name in expected: (target/name).unlink()
    absent=record_revision(str(target),kind='test',label='No identity ledger')
    restore_revision_files(str(target),revision)
    assert all((target/name).read_bytes()==data for name,data in expected.items())
    with zipfile.ZipFile(export_project_backup(str(target))) as archive:
        for name,data in expected.items(): assert archive.read('project/'+name)==data
    restore_revision_files(str(target),absent['id'])
    assert all(not (target/name).exists() for name in expected)


def test_old_report_rejects_decisions_but_accepts_independent_copy(source,monkeypatch):
    folder,state=prepared(source,monkeypatch)
    state['report']['continuity'].pop('identity_review_version');drafts._write(folder,state)
    with pytest.raises(ValueError,match='new comparison'): decide(source,state,'C1',version=0)
    assert drafts.act(source,state['id'],'accept')['status']=='accepted'


def test_unmatched_and_unknown_rows_rejected(source,monkeypatch):
    folder,state=prepared(source,monkeypatch)
    for key in ['unknown',None]:
        with pytest.raises(ValueError,match='unique proposed'): drafts.act(source,state['id'],'review-identity',{'review_key':key,'decision':'confirm','review_version':0})
    state['report']['continuity']['rows'][0]['reviewable']=False;drafts._write(folder,state)
    key=state['report']['continuity']['rows'][0]['review_key']
    with pytest.raises(ValueError,match='unique proposed'): drafts.act(source,state['id'],'review-identity',{'review_key':key,'decision':'confirm','review_version':0})


def test_review_write_failure_does_not_publish_unsaved_decisions(source,monkeypatch):
    folder,state=prepared(source,monkeypatch)
    def fail(*args): raise OSError('disk full')
    monkeypatch.setattr(drafts,'_write',fail)
    with pytest.raises(OSError): decide(source,state,'C1')
    assert identities.review_state(drafts._read(folder))['version']==0


def test_acceptance_retry_keeps_identity_after_rename_interruption(source,monkeypatch):
    folder,state=prepared(source,monkeypatch);decide(source,state,'C1')
    original=drafts._write
    def crash(folder,value):
        if value['status']=='accepted': raise OSError('interrupted')
        return original(folder,value)
    monkeypatch.setattr(drafts,'_write',crash)
    with pytest.raises(OSError): drafts.act(source,state['id'],'accept')
    target=source.parent/state['target_id'];saved=(target/identities.FILE).read_bytes()
    monkeypatch.setattr(drafts,'_write',original)
    with pytest.raises(RuntimeError,match='read-only'): decide(source,state,'C1','reject')
    assert drafts.act(source,state['id'],'accept')['status']=='accepted'
    assert (target/identities.FILE).read_bytes()==saved


def test_malformed_identity_record_cannot_break_comparison(source,monkeypatch):
    (source/identities.FILE).write_text(json.dumps({'schema_version':1,'records':{'broken':{'entity_id':[]}}}))
    _,state=prepared(source,monkeypatch)
    assert all(not row['source_identity']['registered'] for row in rows(source,state) if 'source_identity' in row)


def test_duplicate_registered_identity_is_not_silently_shared(source,monkeypatch):
    _,state=prepared(source,monkeypatch)
    decide(source,state,'C1');decide(source,state,'C2');drafts.act(source,state['id'],'accept')
    target=source.parent/state['target_id'];data=read_json(str(target/identities.FILE))
    records=data['records'];records['settlement:Capital:C2']['entity_id']=records['settlement:Capital:C1']['entity_id']
    (target/identities.FILE).write_text(json.dumps(data))
    again=drafts.compare(target,target)['continuity']['rows']
    relevant=[row for row in again if row.get('before',{}).get('id') in ['C1','C2']]
    assert len(relevant)==2 and all(not row['source_identity']['registered'] for row in relevant)
    assert len({row['source_identity']['entity_id'] for row in relevant})==2
