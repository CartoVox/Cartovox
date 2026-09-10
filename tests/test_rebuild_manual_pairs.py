"""Manual proposals remain one-to-one, reversible and evidence-bound at publication."""
import copy
import json
import pytest
from tests.test_rebuild_identity import prepared, source, decide, find
from tests.test_rebuild_continuity import route
from tests.test_sculpt_preview import _fingerprints
from world import rebuild_drafts as drafts, rebuild_identity as identities
from world.manifest import read_json


def unmatched(source, monkeypatch):
    folder, state = prepared(source, monkeypatch)
    data = read_json(str(folder/'world/world_summary.json'))
    data['cradles'] = [data['cradles'][1]]
    data['names']['cities'] = {'C1':'Beta','t1':'New harbour','t2':'Far village'}
    data['towns'] = [{'lat':10,'lon':20}, {'lat':30,'lon':40}]
    (folder/'world/world_summary.json').write_text(json.dumps(data))
    road=route();road['properties'].update(id='new_road',endpoints=['t1','C1'])
    (folder/'world/world_features.geojson').write_text(json.dumps({'features':[road]}))
    state['report']=drafts.compare(folder/'before',folder/'world');drafts._write(folder,state)
    return folder,state


def report(source,state): return drafts.act(source,state['id'],'status')['report']['continuity']
def target_key(source,state,name): return next(r['review_key'] for r in report(source,state)['rows'] if r.get('after',{}).get('name')==name)

def pair(source,state,original,target=None,version=None,choice='pair'):
    current=report(source,state)
    return drafts.act(source,state['id'],'review-identity',{'review_key':find(source,state,original)['review_key'],
        'decision':choice,'target_key':target,'review_version':current['review_version'] if version is None else version})


def test_cross_tier_manual_pair_keeps_raw_evidence_and_requires_confirmation(source,monkeypatch):
    folder,state=unmatched(source,monkeypatch);original=copy.deepcopy(state['report']);before=_fingerprints(source)
    target=target_key(source,state,'New harbour')
    pair(source,state,'C1',target)
    row=find(source,state,'C1')
    assert row['status']=='manual' and row['decision']=='unreviewed' and row['after']['tier']=='Town'
    assert row['distance_km']>500 and 'Settlement tier changed' in row['changes']
    assert report(source,state)['counts']['manual']==1
    assert not any(r['review_key']==target for r in report(source,state)['rows'])
    assert drafts._read(folder)['report']==original
    origin=row['source_identity']['entity_id'];decide(source,state,'C1')
    drafts.act(source,state['id'],'accept');accepted=source.parent/state['target_id']
    ledger=read_json(str(accepted/identities.FILE))['records']
    assert ledger['settlement:Town:t1']['entity_id']==origin
    saved=read_json(str(accepted/'identity_review.json'))['report']
    assert next(r for r in saved['rows'] if r['review_key']==row['review_key'])['manual_pair_target']==target
    assert _fingerprints(source)==before


def test_manual_proposal_without_confirmation_receives_new_identity(source,monkeypatch):
    _,state=unmatched(source,monkeypatch)
    pair(source,state,'C1',target_key(source,state,'New harbour'))
    original=find(source,state,'C1')['source_identity']['entity_id']
    drafts.act(source,state['id'],'accept')
    saved=read_json(str(source.parent/state['target_id']/identities.FILE))['records']['settlement:Town:t1']
    assert saved['entity_id']!=original and saved['origin']=='new_in_copy'


def test_pair_retry_conflict_and_one_to_one_guards(source,monkeypatch):
    _,state=unmatched(source,monkeypatch);a=target_key(source,state,'New harbour');b=target_key(source,state,'Far village')
    pair(source,state,'C1',a,version=0)
    assert pair(source,state,'C1',a,version=0)['report']['continuity']['review_version']==1
    with pytest.raises(RuntimeError,match='changed elsewhere'): pair(source,state,'C3',b,version=0)
    with pytest.raises(ValueError,match='already paired'): pair(source,state,'C3',a)
    with pytest.raises(ValueError,match='already paired'): pair(source,state,'C1',b)
    assert report(source,state)['review_version']==1


def test_remove_settlement_pair_clears_route_confirmation_and_restores_candidates(source,monkeypatch):
    _,state=unmatched(source,monkeypatch);target=target_key(source,state,'New harbour')
    pair(source,state,'C1',target);pair(source,state,'road_1',target_key(source,state,'Road'))
    with pytest.raises(RuntimeError,match='endpoint'): decide(source,state,'road_1')
    decide(source,state,'C1');decide(source,state,'C2');decide(source,state,'road_1')
    version=report(source,state)['review_version'];pair(source,state,'C1',choice='unpair')
    assert find(source,state,'road_1')['decision']=='unreviewed'
    assert find(source,state,'road_1')['can_confirm'] is False
    assert find(source,state,'C1')['status']=='original_only'
    assert any(r['review_key']==target for r in report(source,state)['rows'])
    assert pair(source,state,'C1',choice='unpair',version=version)['report']['continuity']['review_version']==version+1
    pair(source,state,'C1',target);decide(source,state,'C1');decide(source,state,'road_1')
    pair(source,state,'road_1',choice='unpair')
    assert report(source,state)['review_counts']['confirm']==2


def test_route_confirmation_uses_exact_manual_endpoint_mapping(source,monkeypatch):
    _,state=unmatched(source,monkeypatch)
    pair(source,state,'C1',target_key(source,state,'Far village'))
    pair(source,state,'road_1',target_key(source,state,'Road'))
    decide(source,state,'C1');decide(source,state,'C2')
    with pytest.raises(RuntimeError,match='endpoint'): decide(source,state,'road_1')


@pytest.mark.parametrize('bad', ['category','travel_type','duplicate','paired','unknown','old'])
def test_incompatible_or_ambiguous_manual_pair_is_rejected(source,monkeypatch,bad):
    folder,state=unmatched(source,monkeypatch)
    target=target_key(source,state,'New harbour');original='C1'
    if bad=='category': original='road_1'
    elif bad=='travel_type':
        original='road_1';target=target_key(source,state,'Road')
        next(r for r in state['report']['continuity']['rows'] if r['review_key']==target)['after']['tier']='Sea Lane'
    elif bad=='duplicate':
        duplicate=copy.deepcopy(next(r for r in state['report']['continuity']['rows'] if r['review_key']==target))
        duplicate['review_key']='duplicate';state['report']['continuity']['rows'].append(duplicate)
    elif bad=='paired': original='C2'
    elif bad=='unknown': target='not-a-record'
    elif bad=='old': state['report']['continuity'].pop('identity_review_version')
    drafts._write(folder,state)
    with pytest.raises(ValueError): pair(source,state,original,target,version=0)
    assert 'identity_review' not in drafts._read(folder)


def test_manual_pair_evidence_changes_block_publication(source,monkeypatch):
    folder,state=unmatched(source,monkeypatch)
    pair(source,state,'C1',target_key(source,state,'New harbour'));decide(source,state,'C1')
    data=read_json(str(folder/'world/world_summary.json'));data['towns'][0]['lat']=11
    (folder/'world/world_summary.json').write_text(json.dumps(data))
    with pytest.raises(RuntimeError,match='evidence changed'): drafts.act(source,state['id'],'accept')


def test_pair_save_failure_and_source_staleness_keep_stored_review(source,monkeypatch):
    folder,state=unmatched(source,monkeypatch);key=target_key(source,state,'New harbour')
    with monkeypatch.context() as patch:
        def fail(*args): raise OSError('disk full')
        patch.setattr(drafts,'_write',fail)
        with pytest.raises(OSError): pair(source,state,'C1',key)
    assert 'identity_review' not in drafts._read(folder)
    (source/'author-note.md').write_text('Source edited')
    with pytest.raises(RuntimeError,match='source changed'): pair(source,state,'C1',key)
