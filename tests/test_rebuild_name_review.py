"""Name review never treats a label suggestion as a completed text migration."""
import json
import zipfile
import pytest
from tests.test_rebuild_identity import source, prepared, decide
from tests.test_rebuild_reassignment import reassign
from tests.test_rebuild_manual_pairs import pair, target_key
from tests.test_rebuild_references import impact
from tests.test_sculpt_preview import _fingerprints
from world import rebuild_drafts as drafts, rebuild_name_review as names
from world.manifest import read_json, load_manifest, restore_revision_files
from world.project_backup import export_project_backup


def setup(source,monkeypatch,confirmed=True,disagree=False):
    (source/'name_choices.json').write_text(json.dumps({'entities':{'cities:C1':{'selected':'Alpha','locked':True}}}))
    (source/'lore_overrides.json').write_text(json.dumps({'renames':{'cities':{'C1':'Different' if disagree else 'Alpha'}}}))
    folder,state=prepared(source,monkeypatch)
    (folder/'world'/'name_registry.json').write_text(json.dumps({'records':[{'type':'cities','feature_id':'C1','generated':'Copper'}]}))
    state['report']=drafts.compare(folder/'before',folder/'world');drafts._write(folder,state)
    if confirmed:
        for key in ['C1','C3']: decide(source,state,key,'reject');reassign(source,state,key)
        pair(source,state,'C1',target_key(source,state,'Gamma'));decide(source,state,'C1')
    return folder,state


def rows(source,state): return [r for r in impact(source,state)['rows'] if r['kind']=='author_name']
def codes(row): return {item['code'] for item in row['name_review']['issues']}


def test_name_destination_release_and_coupled_sources_are_read_only(source,monkeypatch):
    folder,state=setup(source,monkeypatch);before=_fingerprints(source);target_before=_fingerprints(folder/'world')
    for row in rows(source,state):
        preview=row['name_review']
        assert preview['author_name']=='Alpha' and preview['destination_feature_id']=='C3'
        assert preview['generated_fallback']=='Copper' and len(preview['coupled_sources'])==1
        assert preview['effects']==[{'feature_id':'C3','before':'Gamma','after':'Alpha','role':'destination'},
                                    {'feature_id':'C1','before':'Alpha','after':'Copper','role':'release_old_id'}]
        assert not preview['issues'] and not row['selectable']
    assert _fingerprints(source)==before and _fingerprints(folder/'world')==target_before


def test_confirmation_and_clear_remove_name_destinations(source,monkeypatch):
    _,state=setup(source,monkeypatch,confirmed=False)
    assert all('identity_required' in codes(row) for row in rows(source,state))
    decide(source,state,'C1')
    assert all(row['name_review']['effects']==[] for row in rows(source,state))
    decide(source,state,'C1','clear')
    assert all('destination_feature_id' not in row['name_review'] for row in rows(source,state))


def test_source_channels_disagree(source,monkeypatch):
    _,state=setup(source,monkeypatch,disagree=True)
    assert all('source_disagreement' in codes(row) for row in rows(source,state))


def test_occupied_locked_destination_and_duplicate_names(source,monkeypatch):
    folder,state=setup(source,monkeypatch)
    evidence=drafts._read(folder);n=evidence['report']['references']['name_evidence']
    n['choices']['C3']={'selected':'Other owner','locked':True};n['cities']['C2']='ALPHA'
    drafts._write(folder,evidence)
    row=rows(source,state)[0]
    assert {'occupied_destination','duplicate_name','ambiguous_old_text'} <= codes(row)
    assert any('locked authored name' in item['message'] for item in row['name_review']['issues'])


def test_missing_fallback_and_ambiguous_registry(source,monkeypatch):
    folder,state=setup(source,monkeypatch)
    file=folder/'world'/'name_registry.json';registry=read_json(str(file));registry['records']*=2;file.write_text(json.dumps(registry))
    updated=drafts._read(folder);updated['report']['references']['name_evidence']=names.capture(folder/'world');drafts._write(folder,updated)
    assert all('missing_fallback' in codes(row) for row in rows(source,state))


def test_name_based_override_and_unknown_author_value(source,monkeypatch):
    folder,state=setup(source,monkeypatch);updated=drafts._read(folder)
    updated['report']['references']['name_evidence']['renames']['Gamma']='Old alias'
    updated['report']['references']['rows'][0]['author_name']=None;drafts._write(folder,updated)
    result=rows(source,state)
    assert 'missing_name' in codes(result[0]) and 'name_based_override' in codes(result[1])


def test_old_name_evidence_disclosed_without_blocking_acceptance(source,monkeypatch):
    folder,state=setup(source,monkeypatch);updated=drafts._read(folder);updated['report']['references'].pop('name_evidence');drafts._write(folder,updated)
    assert all('older_report' in codes(row) for row in rows(source,state))
    assert drafts.act(source,state['id'],'accept')['status']=='accepted'


def test_malformed_and_oversized_evidence_is_explicit(tmp_path,monkeypatch):
    (tmp_path/'name_registry.json').write_text('{broken')
    (tmp_path/'world_summary.json').write_text(json.dumps({'names':{'cities':{'C1':'Alpha'}}}))
    evidence=names.capture(tmp_path)
    assert any('name_registry.json: unavailable' in warning for warning in evidence['warnings'])
    (tmp_path/'name_registry.json').write_text('{"records":'+'['*2000+'0'+']'*2000+'}')
    assert any('name_registry.json:' in warning for warning in names.capture(tmp_path)['warnings'])
    monkeypatch.setattr(names,'LIMIT',1)
    assert names.capture(tmp_path)['cities']=={}


def test_saved_preview_frozen_portable_without_applying_names(source,monkeypatch):
    folder,state=setup(source,monkeypatch);expected=impact(source,state)
    before={file:(folder/'world'/file).read_bytes() for file in ['name_choices.json','lore_overrides.json','world_summary.json']}
    (folder/'world'/'name_registry.json').write_text('{"records":[]}')
    assert impact(source,state)==expected
    drafts.act(source,state['id'],'accept');target=source.parent/state['target_id']
    assert all((target/file).read_bytes()==raw for file,raw in before.items())
    saved=read_json(str(target/'identity_review.json'))
    assert saved['report']['reference_impact']==expected
    revision=load_manifest(str(target))['active_revision'];(target/'identity_review.json').unlink();restore_revision_files(str(target),revision)
    assert read_json(str(target/'identity_review.json'))==saved
    with zipfile.ZipFile(export_project_backup(str(target))) as archive:
        assert json.loads(archive.read('project/identity_review.json'))==saved


def test_absent_optional_files_and_malformed_occupied_choices(tmp_path):
    (tmp_path/'world_summary.json').write_text(json.dumps({'names':{'cities':{'C1':'Alpha'}}}))
    (tmp_path/'name_registry.json').write_text('{"records":[]}')
    assert not names.capture(tmp_path)['warnings']
    (tmp_path/'name_choices.json').write_text('{"entities":{"cities:C3":{"selected":123}}}')
    (tmp_path/'lore_overrides.json').write_text('{"renames":{"cities":{"C3":{}}}}')
    evidence=names.capture(tmp_path)
    assert 'C3' in evidence['choices'] and 'C3' in evidence['renames']
    assert len(evidence['warnings'])==2
