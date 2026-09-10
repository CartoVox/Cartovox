"""Rejected automatic proposals can be safely split, re-paired and restored."""
import copy
import json
import zipfile
import pytest
from tests.test_rebuild_identity import source, prepared, find, decide
from tests.test_rebuild_manual_pairs import pair, report, target_key
from tests.test_sculpt_preview import _fingerprints
from world import rebuild_drafts as drafts, rebuild_identity as identities
from world.manifest import read_json, load_manifest, restore_revision_files
from world.project_backup import export_project_backup


def reassign(source,state,identifier,choice='release',version=None):
    current=report(source,state)
    return drafts.act(source,state['id'],'review-identity',{'decision':choice,
        'review_key':find(source,state,identifier)['review_key'],
        'review_version':current['review_version'] if version is None else version})


def test_release_retains_evidence_and_restore_keeps_rejection(source,monkeypatch):
    folder,state=prepared(source,monkeypatch);raw=copy.deepcopy(state['report'])
    decide(source,state,'C1','reject');original=find(source,state,'C1')
    reassign(source,state,'C1');row=find(source,state,'C1')
    assert row['status']=='original_only' and row['decision']=='unreviewed'
    assert row['released_proposal']['after']==original['after'] and row['can_restore_proposal']
    assert drafts._read(folder)['report']==raw
    assert len(report(source,state)['rows'])==len(raw['continuity']['rows'])+1
    reassign(source,state,'C1','restore')
    restored=find(source,state,'C1')
    assert restored['after']==original['after'] and restored['decision']=='reject'
    assert restored['status']==original['status'] and restored['can_release_proposal']


def test_swap_pairings_publishes_selected_identities_and_portable_provenance(source,monkeypatch):
    _,state=prepared(source,monkeypatch);before=_fingerprints(source)
    original={key:find(source,state,key)['source_identity']['entity_id'] for key in ['C1','C3']}
    for key in original: decide(source,state,key,'reject');reassign(source,state,key)
    a=target_key(source,state,'Alpha');c=target_key(source,state,'Gamma')
    pair(source,state,'C1',c);pair(source,state,'C3',a)
    assert report(source,state)['review_counts']['confirm']==0
    for key in original: decide(source,state,key)
    drafts.act(source,state['id'],'accept');target=source.parent/state['target_id']
    records=read_json(str(target/identities.FILE))['records']
    assert records['settlement:Capital:C3']['entity_id']==original['C1']
    assert records['settlement:Capital:C1']['entity_id']==original['C3']
    saved=read_json(str(target/'identity_review.json'))
    assert len([r for r in saved['report']['rows'] if r.get('released_proposal')])==2
    with zipfile.ZipFile(export_project_backup(str(target))) as archive:
        assert json.loads(archive.read('project/identity_review.json'))==saved
    revision=load_manifest(str(target))['active_revision'];(target/'identity_review.json').unlink()
    restore_revision_files(str(target),revision)
    assert read_json(str(target/'identity_review.json'))==saved
    assert _fingerprints(source)==before


@pytest.mark.parametrize('occupied',['original','rebuilt','both'])
def test_restore_refuses_to_take_either_record_from_manual_pair(source,monkeypatch,occupied):
    _,state=prepared(source,monkeypatch)
    for key in ['C1','C3']: decide(source,state,key,'reject');reassign(source,state,key)
    a=target_key(source,state,'Alpha');c=target_key(source,state,'Gamma')
    if occupied in {'original','both'}: pair(source,state,'C1',c)
    if occupied in {'rebuilt','both'}: pair(source,state,'C3',a)
    assert find(source,state,'C1')['can_restore_proposal'] is False
    before=copy.deepcopy(report(source,state))
    with pytest.raises(ValueError,match='manual pair'): reassign(source,state,'C1','restore')
    assert report(source,state)==before
    if occupied in {'original','both'}: pair(source,state,'C1',choice='unpair')
    if occupied in {'rebuilt','both'}: pair(source,state,'C3',choice='unpair')
    reassign(source,state,'C1','restore')
    assert find(source,state,'C1')['decision']=='reject'


def test_route_confirmations_require_review_after_release_and_restore(source,monkeypatch):
    _,state=prepared(source,monkeypatch)
    for key in ['C1','C2','road_1']: decide(source,state,key)
    decide(source,state,'C1','reject');reassign(source,state,'C1')
    assert find(source,state,'road_1')['decision']=='unreviewed' and not find(source,state,'road_1')['can_confirm']
    reassign(source,state,'C1','restore');decide(source,state,'C1')
    assert find(source,state,'road_1')['decision']=='unreviewed'
    decide(source,state,'road_1','reject');reassign(source,state,'road_1')
    pair(source,state,'road_1',target_key(source,state,'Road'));decide(source,state,'road_1')
    assert find(source,state,'road_1')['decision']=='confirm'
    with pytest.raises(ValueError,match='manual pair'): reassign(source,state,'road_1','restore')
    pair(source,state,'road_1',choice='unpair');reassign(source,state,'road_1','restore')
    assert find(source,state,'road_1')['decision']=='reject'


def test_release_restore_retries_and_stale_versions(source,monkeypatch):
    _,state=prepared(source,monkeypatch);decide(source,state,'C1','reject')
    reassign(source,state,'C1',version=1)
    assert reassign(source,state,'C1',version=1)['report']['continuity']['review_version']==2
    with pytest.raises(RuntimeError,match='changed elsewhere'): reassign(source,state,'C1','restore',version=1)
    reassign(source,state,'C1','restore',version=2)
    assert reassign(source,state,'C1','restore',version=2)['report']['continuity']['review_version']==3
    with pytest.raises(RuntimeError,match='changed elsewhere'): reassign(source,state,'C1',version=1)


@pytest.mark.parametrize('choice',['unreviewed','confirm','clear'])
def test_release_requires_explicit_rejection(source,monkeypatch,choice):
    _,state=prepared(source,monkeypatch)
    if choice!='unreviewed': decide(source,state,'C1',choice)
    with pytest.raises(ValueError,match='Reject'): reassign(source,state,'C1')
    assert not find(source,state,'C1')['can_release_proposal']


def test_invalid_releases_and_failed_write_leave_stored_state(source,monkeypatch):
    folder,state=prepared(source,monkeypatch);decide(source,state,'C1','reject')
    with monkeypatch.context() as patch:
        def fail(*args): raise OSError('disk full')
        patch.setattr(drafts,'_write',fail)
        with pytest.raises(OSError): reassign(source,state,'C1')
    assert find(source,state,'C1')['decision']=='reject'
    for payload in [{'review_key':'unknown','review_version':1}, {'review_key':find(source,state,'C1')['review_key'],'review_version':True},
                    {'review_key':find(source,state,'C1')['review_key'],'review_version':1,'changes':[]}]:
        with pytest.raises(ValueError): drafts.act(source,state['id'],'review-identity',{'decision':'release',**payload})
    state=drafts._read(folder);state['report']['continuity'].pop('identity_review_version');drafts._write(folder,state)
    with pytest.raises(ValueError,match='new comparison'): reassign(source,state,'C1',version=1)


def test_stale_source_and_accepted_reviews_refuse_reassignment(source,monkeypatch):
    _,state=prepared(source,monkeypatch);decide(source,state,'C1','reject')
    (source/'author-note.md').write_text('Source edited')
    with pytest.raises(RuntimeError,match='source changed'): reassign(source,state,'C1')
    (source/'author-note.md').unlink();reassign(source,state,'C1')
    drafts.act(source,state['id'],'accept')
    with pytest.raises(RuntimeError,match='unaccepted'): reassign(source,state,'C1','restore')
