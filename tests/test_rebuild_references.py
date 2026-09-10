"""Reference impact never silently rewrites authored data or scene context."""
import copy
import json
import pytest
from tests.test_rebuild_identity import source, prepared, decide
from tests.test_rebuild_reassignment import reassign
from tests.test_rebuild_manual_pairs import pair, target_key
from tests.test_sculpt_preview import _fingerprints
from world import rebuild_drafts as drafts, rebuild_references as refs, scene_projects as scenes
from world.manifest import read_json, load_manifest, restore_revision_files


def inputs(source):
    values={
        'lore_overrides.json':{'renames':{'cities':{'C1':'My capital','Old town':'Other name'}},'realms':{'C1':{'ruler':'Author ruler'}}},
        'name_choices.json':{'entities':{'cities:C1':{'selected':'My capital','locked':True},'cultures:C1':{'selected':'Culture'}}},
        'campaigns.json':{'campaigns':[{'id':'quest','name':'Campaign','revealed_feature_ids':['C1','missing']}]},
        'regional_projects.json':{'projects':[{'id':'region','title':'Region','inherited_feature_ids':['C1']}]},
        'world_lore.json':{'places':[{'name':'Lore place','feature_id':'C1'}]}}
    for name,value in values.items(): (source/name).write_text(json.dumps(value))
    return values


def impact(source,state): return drafts.act(source,state['id'],'status')['report']['continuity']['reference_impact']


def test_capture_is_read_only_and_discloses_unsupported_keys(source,monkeypatch):
    inputs(source);folder,state=prepared(source,monkeypatch);before=_fingerprints(source)
    snapshot=drafts._read(folder)['report']['references']
    assert len(snapshot['rows'])==9 and snapshot['warnings']==[]
    assert impact(source,state)['counts']=={'unresolved':5,'unsupported':4}
    assert _fingerprints(source)==before
    assert (folder/'before/name_choices.json').read_bytes()==(source/'name_choices.json').read_bytes()


def test_reassigned_ids_update_impact_without_rewriting_references(source,monkeypatch):
    values=inputs(source);folder,state=prepared(source,monkeypatch);decide(source,state,'C1')
    assert impact(source,state)['counts']['same_id']==4
    for key in ['C1','C3']: decide(source,state,key,'reject');reassign(source,state,key)
    pair(source,state,'C1',target_key(source,state,'Gamma'));decide(source,state,'C1')
    result=impact(source,state)
    assert result['counts']['retarget']==4
    assert all(r['target_feature_id']=='C3' for r in result['rows'] if r.get('target_feature_id'))
    frozen=copy.deepcopy(result);drafts.act(source,state['id'],'accept');target=source.parent/state['target_id']
    for name,value in values.items(): assert read_json(str(target/name))==value
    assert read_json(str(target/'identity_review.json'))['report']['reference_impact']==frozen
    revision=load_manifest(str(target))['active_revision'];(target/'identity_review.json').unlink()
    restore_revision_files(str(target),revision)
    assert read_json(str(target/'identity_review.json'))['report']['reference_impact']==frozen


def test_clearing_identity_removes_reference_destination(source,monkeypatch):
    inputs(source);_,state=prepared(source,monkeypatch);decide(source,state,'C1')
    assert any(r.get('target_feature_id') for r in impact(source,state)['rows'])
    decide(source,state,'C1','clear')
    assert not any(r.get('target_feature_id') for r in impact(source,state)['rows'])


@pytest.mark.parametrize('mismatch',['none','revision','creation'])
def test_scene_snapshot_refuses_stale_bindings(source,monkeypatch,mismatch):
    folder,state=prepared(source,monkeypatch);manifest=load_manifest(str(source))
    scene=scenes.create('Citadel interior');path=scenes.resolve(scene['id'])/'scene.json';value=read_json(str(path))
    value['link']={'world_id':source.name,'world_name':'Original','world_created_at':manifest['created_at'],
        'world_revision':manifest['active_revision'],'feature_id':'C1','feature_name':'Alpha','region_id':'','region_name':''}
    if mismatch=='revision': value['link']['world_revision']='old'
    if mismatch=='creation': value['link']['world_created_at']+=1
    path.write_text(json.dumps(value));before=path.read_bytes()
    state=drafts._read(folder);state['report']['references']=refs.capture(source);drafts._write(folder,state)
    decide(source,state,'C1');row=impact(source,state)['rows'][0]
    assert row['kind']=='scene' and row['status']==('context' if mismatch=='none' else 'unresolved')
    assert bool(row.get('target_feature_id'))==(mismatch=='none')
    drafts.act(source,state['id'],'accept');assert path.read_bytes()==before


def test_malformed_sources_and_row_limit_are_explicit(source,monkeypatch):
    inputs(source);monkeypatch.setattr(refs,'MAX_ROWS',2);(source/'world_lore.json').write_text('{broken')
    snapshot=refs.capture(source)
    assert len(snapshot['rows'])==2 and snapshot['omitted']==6
    assert any('world_lore.json' in message for message in snapshot['warnings'])


def test_duplicate_ids_never_choose_a_destination(source,monkeypatch):
    inputs(source);_,state=prepared(source,monkeypatch);decide(source,state,'C1')
    continuity=drafts.act(source,state['id'],'status')['report']['continuity']
    continuity['rows'].append(copy.deepcopy(next(r for r in continuity['rows'] if r.get('before',{}).get('id')=='C1')))
    result=refs.project(refs.capture(source),continuity,state['target_id'])
    assert all('target_feature_id' not in row for row in result['rows'])


def test_older_report_acceptance_without_inventory(source,monkeypatch):
    folder,state=prepared(source,monkeypatch);state['report'].pop('references');drafts._write(folder,state)
    assert impact(source,state) is None
    assert drafts.act(source,state['id'],'accept')['status']=='accepted'
