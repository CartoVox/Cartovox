"""Unresolved copied owners require explicit, archived name release decisions."""
import pytest
from tests.test_rebuild_identity import source, decide
from tests.test_rebuild_name_groups import fixture, LOCATION
from tests.test_rebuild_reference_apply import select
from tests.test_rebuild_references import impact
from tests.test_sculpt_preview import _fingerprints
from world import rebuild_drafts as drafts
from world.manifest import read_json, load_manifest, restore_revision_files
from world.lore_override import reapply_to_world
from world.project_backup import export_project_backup, import_project_backup
from world.name_reconciliation import FILE

OWNER='name_choices.json#/entities/cities:C2'


def setup(source, monkeypatch):
    folder,state=fixture(source,monkeypatch,{'C1':'C2','C2':'C3'})
    decide(source,state,'C2','clear')
    return folder,state


def resolve(source,state,resolution='release',location=OWNER,version=None):
    current=drafts.act(source,state['id'],'status')['report']['continuity']['review_version']
    return drafts.act(source,state['id'],'review-reference',dict(location=location,name_resolution=resolution,review_version=current if version is None else version))


def test_review_release_group_archive_repeat_save_backup_and_revision(source,monkeypatch,tmp_path):
    folder,state=setup(source,monkeypatch);before=_fingerprints(source);draft=_fingerprints(folder/'world')
    assert all(not row['selectable'] for row in impact(source,state)['rows'])
    resolve(source,state)
    assert impact(source,state)['selection_count']==0
    assert _fingerprints(folder/'world')==draft
    assert all(row['selectable'] for row in impact(source,state)['rows'])
    select(source,state,LOCATION)
    report=impact(source,state);assert report['selection_count']==4 and report['blocked_count']==0
    assert next(row for row in drafts.act(source,state['id'],'status')['report']['continuity']['rows'] if row.get('before',{}).get('id')=='C2')['decision']=='unreviewed'
    drafts.act(source,state['id'],'accept');target=source.parent/state['target_id']
    assert read_json(str(target/'world_summary.json'))['names']['cities']=={'C1':'Copper','C2':'Alpha','C3':'Gamma'}
    archive=read_json(str(target/FILE))['released_names']
    assert archive==[{'feature_id':'C2','name':'Beta','choice':{'selected':'Beta','locked':False,'note':'retain C2'},'rename':'Beta','generated_fallback':'Bronze'}]
    assert read_json(str(target/'name_choices.json'))['entities']=={'cities:C2':{'selected':'Alpha','locked':True,'note':'retain C1'}}
    for _ in range(2):
        assert reapply_to_world(str(target),strict=True)['story_hooks'][0]['synopsis']=='Copper visits Alpha and Gamma.'
    assert (target/'WORLDBOOK.md').read_text()=='Copper visits Alpha and Gamma.'
    assert _fingerprints(source)==before
    revision=load_manifest(str(target))['active_revision'];(target/FILE).unlink();restore_revision_files(str(target),revision)
    assert read_json(str(target/FILE))['released_names']==archive
    imported_root=tmp_path/'imported';imported_root.mkdir()
    imported=imported_root/import_project_backup(export_project_backup(str(target)),str(imported_root))['world_id']
    assert read_json(str(imported/FILE))['released_names']==archive
    assert reapply_to_world(str(imported),strict=True)['story_hooks'][0]['synopsis']=='Copper visits Alpha and Gamma.'


def test_keep_and_identity_changes_clear_release_and_selections(source,monkeypatch):
    folder,state=setup(source,monkeypatch);resolve(source,state);select(source,state,LOCATION)
    resolve(source,state,'keep');assert impact(source,state)['selection_count']==0
    assert all(not row['selectable'] for row in impact(source,state)['rows'])
    resolve(source,state);select(source,state,LOCATION);decide(source,state,'C2')
    assert drafts._read(folder)['name_owner_decisions']=={}
    assert impact(source,state)['selection_count']==0


def test_stale_and_ineligible_release_cannot_change_saved_decisions(source,monkeypatch):
    folder,state=setup(source,monkeypatch)
    version=drafts.act(source,state['id'],'status')['report']['continuity']['review_version']
    resolve(source,state,version=version);saved=drafts._read(folder)
    resolve(source,state,version=version)  # Idempotent network retry.
    assert drafts._read(folder)==saved
    with pytest.raises(RuntimeError,match='changed elsewhere'):resolve(source,state,'keep',version=version)
    with pytest.raises(ValueError,match='without a confirmed'):resolve(source,state,location=LOCATION)
    assert drafts._read(folder)==saved


def test_release_export_failure_leaves_original_and_draft_retryable(source,monkeypatch):
    folder,state=setup(source,monkeypatch);resolve(source,state);select(source,state,LOCATION)
    before=_fingerprints(folder/'world');original=_fingerprints(source)
    with monkeypatch.context() as patch:
        patch.setattr('world.codex.build_codex_vault',lambda *a,**k: (_ for _ in ()).throw(OSError('release export failure')))
        with pytest.raises(OSError,match='release export'):drafts.act(source,state['id'],'accept')
    assert _fingerprints(folder/'world')==before and _fingerprints(source)==original
    assert not (source.parent/state['target_id']).exists()
    assert drafts.act(source,state['id'],'accept')['status']=='accepted'


def test_locked_owner_records_are_archived(source,monkeypatch):
    folder,state=fixture(source,monkeypatch,{'C1':'C3','C3':'C2'});decide(source,state,'C3','clear')
    resolve(source,state,location='name_choices.json#/entities/cities:C3')
    assert impact(source,state)['selection_count']==0
    select(source,state,LOCATION);drafts.act(source,state['id'],'accept');target=source.parent/state['target_id']
    archived=read_json(str(target/FILE))['released_names'][0]
    assert archived['choice']=={'selected':'Gamma','locked':True,'note':'retain C3'}


def test_standalone_release_needs_selection_and_restores_generated_fallback(source,monkeypatch):
    folder,state=setup(source,monkeypatch);decide(source,state,'C1','clear');resolve(source,state)
    select(source,state,OWNER);report=impact(source,state)
    assert report['selection_count']==2 and report['name_release_count']==1
    drafts.act(source,state['id'],'accept');target=source.parent/state['target_id']
    assert read_json(str(target/'world_summary.json'))['names']['cities']=={'C1':'Alpha','C2':'Bronze','C3':'Gamma'}
    assert read_json(str(target/FILE))['transfers']==[]
    assert reapply_to_world(str(target),strict=True)['story_hooks'][0]['synopsis']=='Alpha visits Bronze and Gamma.'


def test_proposal_without_inclusion_leaves_copied_names_unchanged(source,monkeypatch):
    folder,state=setup(source,monkeypatch);before=(folder/'world'/'name_choices.json').read_bytes();resolve(source,state)
    drafts.act(source,state['id'],'accept');target=source.parent/state['target_id']
    assert (target/'name_choices.json').read_bytes()==before and not (target/FILE).exists()


@pytest.mark.parametrize('problem',['missing_fallback','ambiguous_fallback','disagreement','missing_lore','unverified'])
def test_release_conflicts_still_block_application(source,monkeypatch,problem):
    folder,state=setup(source,monkeypatch);saved=drafts._read(folder);evidence=saved['report']['references']['name_evidence']
    if problem=='missing_fallback':evidence['generated'].pop('C2')
    elif problem=='ambiguous_fallback':evidence['generated']['C2']='Gamma'
    elif problem=='disagreement':evidence['renames']['C2']='Different'
    elif problem=='missing_lore':evidence['lore_names'].pop('C2')
    else:evidence['generation_baseline']['status']='missing'
    drafts._write(folder,saved)
    if problem=='unverified':
        with pytest.raises(RuntimeError,match='verified naming'):resolve(source,state)
    else:
        resolve(source,state)
        with pytest.raises(ValueError,match='eligible'):select(source,state,LOCATION)
    assert impact(source,state)['selection_count']==0


def test_archive_size_limit_fails_before_publication(source,monkeypatch):
    folder,state=setup(source,monkeypatch);resolve(source,state);select(source,state,LOCATION)
    before=_fingerprints(folder/'world')
    monkeypatch.setattr('world.name_reconciliation.LIMIT',100)
    with pytest.raises(RuntimeError,match='archive is too large'):drafts.act(source,state['id'],'accept')
    assert _fingerprints(folder/'world')==before and not (source.parent/state['target_id']).exists()


def test_older_report_without_reference_inventory_refuses_release(source,monkeypatch):
    folder,state=setup(source,monkeypatch);saved=drafts._read(folder);saved['report'].pop('references');drafts._write(folder,saved)
    before=(folder/'draft.json').read_bytes()
    with pytest.raises(ValueError,match='without a confirmed destination'):resolve(source,state)
    assert (folder/'draft.json').read_bytes()==before
