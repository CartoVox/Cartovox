"""Reviewed names publish only with coherent lore, exports and retained identity."""
import json
import zipfile
from pathlib import Path
import pytest

from tests.test_rebuild_name_review import setup, source
from tests.test_rebuild_references import impact
from tests.test_rebuild_reference_apply import select
from tests.test_rebuild_identity import decide
from tests.test_sculpt_preview import _fingerprints
from world import rebuild_drafts as drafts, rebuild_name_apply as transfer, name_baseline
from world.rebuild_name_review import capture
from world.lore_override import save_generated_names, save_generated_lore, reapply_to_world, save_lore_overrides
from world.manifest import read_json, atomic_write_json, load_manifest, restore_revision_files
from world.project_backup import export_project_backup, import_project_backup
from world.rebuild_identity import inventory
from world.name_reconciliation import FILE

LOCATION = 'name_choices.json#/entities/cities:C1'
RENAME = 'lore_overrides.json#/renames/cities/C1'


def fixture(source, monkeypatch):
    folder, state = setup(source, monkeypatch)
    target = folder/'world'
    raw = {'world':'Test','cities':{'C1':'Copper','C2':'Beta','C3':'Gamma'}}
    chosen = {'world':'Test','cities':{'C1':'Alpha','C2':'Beta','C3':'Gamma'}}
    lore = {'world_name':'Test','story_hooks':[{'title':'Road', 'synopsis':'Alpha trades with Gamma.'}]}
    save_generated_names(str(target), raw)
    save_generated_lore(str(target), lore, generated_names=raw, names_used=chosen)
    summary=read_json(str(target/'world_summary.json')); summary.update(names=chosen, lore=lore)
    atomic_write_json(str(target/'world_summary.json'),summary)
    atomic_write_json(str(target/'world_lore.json'),lore)
    overrides=read_json(str(target/'lore_overrides.json'));overrides['notes']={'history':'Alpha remains my authored note.'}
    atomic_write_json(str(target/'lore_overrides.json'),overrides)
    (target/'WORLDBOOK.md').write_text('Alpha trades with Gamma.')
    (target/'vectors').mkdir(exist_ok=True)
    (target/'vectors/world_map.svg').write_text('<svg><text>Alpha</text><text>Gamma</text></svg>')
    refresh(folder)
    return folder,state


def refresh(folder):
    state=drafts._read(folder);state['report']['references']['name_evidence']=capture(folder/'world');drafts._write(folder,state)


def test_transfer_coupled_names_lore_exports_identity_and_recovery(source,monkeypatch):
    folder,state=fixture(source,monkeypatch); original=_fingerprints(source); draft=_fingerprints(folder/'world')
    generated={file:(folder/'world'/file).read_bytes() for file in (name_baseline.FILE,name_baseline.NAMES,name_baseline.LORE)}
    selected=select(source,state,LOCATION)
    report=impact(source,state)
    assert report['selection_count']==2 and report['name_transfer_count']==1
    assert all(row['selected'] for row in report['rows'] if row['kind']=='author_name')
    assert _fingerprints(folder/'world')==draft
    identity=next(row['entity_id'] for row in report['rows'] if row['location']==LOCATION)
    drafts.act(source,state['id'],'accept');target=source.parent/state['target_id']
    assert _fingerprints(source)==original
    assert not (folder/'world').exists() and not (folder/transfer.STAGE).exists()
    choices=read_json(str(target/'name_choices.json'))['entities']
    assert 'cities:C1' not in choices and choices['cities:C3']=={'selected':'Alpha','locked':True}
    renames=read_json(str(target/'lore_overrides.json'))['renames']['cities']
    assert renames=={'C3':'Alpha'}
    assert read_json(str(target/FILE))['restored_cities']=={'C1':'Copper'}
    for repeat in range(2):
        lore=reapply_to_world(str(target),strict=True)
        assert lore['story_hooks'][0]['synopsis']=='Copper trades with Alpha.'
        assert lore['author_notes']['history']=='Alpha remains my authored note.'
    summary=read_json(str(target/'world_summary.json'))
    assert summary['names']['cities']=={'C1':'Copper','C2':'Beta','C3':'Alpha'}
    assert (target/'WORLDBOOK.md').read_text()=='Copper trades with Alpha.'
    assert '<text>Copper</text><text>Alpha</text>' in (target/'vectors/world_map.svg').read_text()
    assert 'Copper trades with Alpha.' in (target/'codex/_generated/Story_Hooks.md').read_text()
    assert (target/'realm_handbooks.zip').is_file()
    with zipfile.ZipFile(target/'vectors_bundle.zip') as archive:
        assert b'<text>Copper</text><text>Alpha</text>' in archive.read('world_map.svg')
    ledger=read_json(str(target/'entity_identities.json'))['records']
    key=next(key for key,item in inventory(target).items() if item['category']=='settlement' and item['subject']['id']=='C3')
    assert ledger[key]['entity_id']==identity and ledger[key]['binding']==inventory(target)[key]['binding']
    assert load_manifest(str(target))['health']['maps_stale']
    assert all((target/file).read_bytes()==raw for file,raw in generated.items())
    saved=read_json(str(target/'identity_review.json'))['report']['reference_impact']
    assert saved['applied_count']==2 and all(row['status']=='applied' for row in saved['rows'])
    archive_path=export_project_backup(str(target));dest=source.parent/'imported';dest.mkdir()
    imported=dest/import_project_backup(archive_path,str(dest))['world_id']
    assert reapply_to_world(str(imported),strict=True)['story_hooks'][0]['synopsis']=='Copper trades with Alpha.'
    revision=load_manifest(str(target))['active_revision'];(target/FILE).unlink();restore_revision_files(str(target),revision)
    assert read_json(str(target/FILE))['restored_cities']=={'C1':'Copper'}
    assert drafts.act(source,state['id'],'accept')['status']=='accepted'


def test_coupled_removal_version_retry_and_identity_clear(source,monkeypatch):
    folder,state=fixture(source,monkeypatch)
    version=drafts.act(source,state['id'],'status')['report']['continuity']['review_version']
    select(source,state,LOCATION,version=version);select(source,state,RENAME,version=version)
    assert impact(source,state)['selection_count']==2
    with pytest.raises(RuntimeError,match='changed elsewhere'): select(source,state,RENAME,False,version)
    select(source,state,RENAME,False);assert impact(source,state)['selection_count']==0
    select(source,state,LOCATION);decide(source,state,'C2')
    report=drafts.act(source,state['id'],'status')['report']['continuity']
    assert report['cleared_reference_selections']==2 and report['reference_impact']['selection_count']==0


@pytest.mark.parametrize('file',['name_choices.json','world_lore.generated.json','WORLDBOOK.md','world_summary.json'])
def test_changed_copy_blocks_transfer_but_selection_can_be_removed(source,monkeypatch,file):
    folder,state=fixture(source,monkeypatch);select(source,state,LOCATION)
    path=folder/'world'/file
    if file == 'world_summary.json':
        summary = read_json(str(path))
        summary['names']['cities']['C1'] = 'Changed after name review'
        atomic_write_json(str(path), summary)
    else:
        path.write_text(path.read_text()+' ')
    with pytest.raises(RuntimeError,match='copied world changed'): drafts.act(source,state['id'],'accept')
    assert not (source.parent/state['target_id']).exists()
    select(source,state,LOCATION,False)
    assert impact(source,state)['selection_count']==0


@pytest.mark.parametrize('change', ['formatting', 'render_bookkeeping'])
def test_summary_formatting_and_render_receipts_keep_name_transfer_valid(
        source, monkeypatch, change):
    folder, state = fixture(source, monkeypatch)
    select(source, state, LOCATION)
    original = _fingerprints(source)
    path = folder / 'world' / 'world_summary.json'
    summary = read_json(str(path))
    if change == 'render_bookkeeping':
        summary.update(atlas_render={'completed': 1}, atlas_edition={'bound': True})
    path.write_text(json.dumps(summary, sort_keys=True, indent=4) + '\n')
    assert drafts.act(source, state['id'], 'accept')['status'] == 'accepted'
    target = source.parent / state['target_id']
    assert read_json(str(target / 'world_summary.json'))['names']['cities'] == {
        'C1': 'Copper', 'C2': 'Beta', 'C3': 'Alpha'}
    assert _fingerprints(source) == original


@pytest.mark.parametrize('failure',['codex','handbook','city_plans','rename','disk'])
def test_failed_preparation_leaves_original_draft_and_retry(source,monkeypatch,failure):
    folder,state=fixture(source,monkeypatch)
    if failure=='city_plans':
        path=folder/'world/world_summary.json';value=read_json(str(path));value['city_plans']=[{'key':'C1'}];atomic_write_json(str(path),value);refresh(folder)
    select(source,state,LOCATION);before=_fingerprints(folder/'world');original=_fingerprints(source)
    def fail(*args,**kwargs): raise OSError('injected failure')
    with monkeypatch.context() as patch:
        if failure=='codex': patch.setattr('world.codex.build_codex_vault',fail)
        elif failure=='handbook': patch.setattr('world.handbook.build_handbooks',fail)
        elif failure=='city_plans': patch.setattr('world.city_plans.render_saved_city_plans',fail)
        elif failure=='rename': patch.setattr(drafts.os,'rename',fail)
        else:
            from collections import namedtuple
            usage=namedtuple('usage','total used free')(100,99,1)
            patch.setattr('shutil.disk_usage',lambda *args:usage)
        with pytest.raises((OSError,RuntimeError)): drafts.act(source,state['id'],'accept')
    assert _fingerprints(folder/'world')==before and _fingerprints(source)==original
    assert not (source.parent/state['target_id']).exists() and not (folder/transfer.STAGE).exists()
    if failure!='city_plans': assert drafts.act(source,state['id'],'accept')['status']=='accepted'


def test_crash_after_publish_recovers_same_copy(source,monkeypatch):
    folder,state=fixture(source,monkeypatch);select(source,state,LOCATION)
    real=drafts._write
    def fail(path,value):
        if value['status']=='accepted': raise OSError('interrupted after rename')
        return real(path,value)
    with monkeypatch.context() as patch:
        patch.setattr(drafts,'_write',fail)
        with pytest.raises(OSError): drafts.act(source,state['id'],'accept')
    target=source.parent/state['target_id'];assert (target/FILE).exists() and (folder/'world').exists()
    assert drafts.act(source,state['id'],'accept')['status']=='accepted'
    assert not (folder/'world').exists() and len(list(source.parent.glob(state['target_id'])))==1


def test_shared_feature_name_and_occupied_destination_are_not_selectable(source,monkeypatch):
    folder,state=fixture(source,monkeypatch)
    saved=drafts._read(folder);evidence=saved['report']['references']['name_evidence']
    evidence['application']['reserved_names']=['Alpha'];drafts._write(folder,saved)
    assert all(not row['selectable'] for row in impact(source,state)['rows'])
    with pytest.raises(ValueError,match='eligible'): select(source,state,LOCATION)
    evidence['application']['reserved_names']=[];evidence['choices']['C3']={'selected':'Other','locked':True};drafts._write(folder,saved)
    assert all(not row['selectable'] for row in impact(source,state)['rows'])


def test_new_generation_retires_release_and_bad_overlay_blocks_lore_edit(source,monkeypatch):
    folder,state=fixture(source,monkeypatch);select(source,state,LOCATION);drafts.act(source,state['id'],'accept')
    target=source.parent/state['target_id'];original=(target/FILE).read_bytes()
    (target/FILE).write_text('{}')
    with pytest.raises(RuntimeError,match='reconciliation'): reapply_to_world(str(target),strict=True)
    (target/FILE).write_bytes(original)
    save_generated_names(str(target),{'cities':{'C1':'Fresh'}})
    assert not (target/FILE).exists()


@pytest.mark.parametrize('fail_worker',[False,True])
def test_background_acceptance_progress_app_close_and_retry(source,monkeypatch,fail_worker):
    import threading
    import time
    from studio_routes.jobs import post_rebuild_drafts
    from studio_routes.read import get_app_state
    from world.jobs import JobRegistry, MemoryGate
    folder,state=fixture(source,monkeypatch);select(source,state,LOCATION)
    registry=JobRegistry('name-transfer-test',gate=MemoryGate());monkeypatch.setattr(drafts,'REGISTRY',registry)
    entered=threading.Event();release=threading.Event();real=transfer.apply
    def slow(directory,value):
        entered.set()
        if not release.wait(10): raise RuntimeError('test timed out')
        if fail_worker: raise OSError('controlled background failure')
        return real(directory,value)
    monkeypatch.setattr(transfer,'apply',slow)
    payload={'action':'accept','id':state['id']};context={'launch':registry.launch}
    response=post_rebuild_drafts(source.name,str(source),payload,context)
    try:
        assert response.status==200 and response.body['status']=='started'
        assert entered.wait(5)
        assert get_app_state(registry.active_snapshot()).body['safe_to_close'] is False
        listed=drafts.list_drafts(source)[0]
        assert listed['status']=='saving' and 'Transferring names' in listed['step']
        assert post_rebuild_drafts(source.name,str(source),payload,context).body['status']=='started'
        with pytest.raises(RuntimeError,match='being saved'): drafts.act(source,state['id'],'discard')
    finally: release.set()
    deadline=time.monotonic()+10
    while registry.active_snapshot() and time.monotonic()<deadline: time.sleep(.01)
    assert not registry.active_snapshot()
    assert get_app_state(registry.active_snapshot()).body['safe_to_close'] is True
    listed=drafts.list_drafts(source)[0]
    assert listed['status']==('ready' if fail_worker else 'accepted')
    if fail_worker:
        assert 'controlled background failure' in listed['error']
        assert (folder/'world').exists() and not (folder/transfer.STAGE).exists()
        monkeypatch.setattr(transfer,'apply',real)
        assert drafts.act(source,state['id'],'accept')['status']=='accepted'


def test_inherited_lore_label_ambiguity_is_blocked(source,monkeypatch):
    folder,state=fixture(source,monkeypatch);saved=drafts._read(folder)
    evidence=saved['report']['references']['name_evidence'];evidence['lore_names']['C2']='Copper'
    drafts._write(folder,saved)
    assert all(not row['selectable'] for row in impact(source,state)['rows'])
    with pytest.raises(ValueError,match='eligible'):select(source,state,LOCATION)


def test_geometry_change_during_staging_cannot_inherit_identity(source,monkeypatch):
    folder,state=fixture(source,monkeypatch);select(source,state,LOCATION);before=_fingerprints(folder/'world')
    real=transfer.apply
    def changed(directory,value):
        file=Path(directory)/'world_summary.json';data=read_json(str(file));data['cradles'][2]['lat']=50;atomic_write_json(str(file),data)
        return real(directory,value)
    monkeypatch.setattr(transfer,'apply',changed)
    with pytest.raises(RuntimeError,match='more than reviewed'):drafts.act(source,state['id'],'accept')
    assert _fingerprints(folder/'world')==before and not (source.parent/state['target_id']).exists()



def test_missing_coupled_record_blocks_both_selections(source,monkeypatch):
    folder,state=fixture(source,monkeypatch);(folder/'world/name_choices.json').unlink();refresh(folder)
    assert all(not row['selectable'] for row in impact(source,state)['rows'])
    with pytest.raises(ValueError,match='eligible'):select(source,state,RENAME)


def test_existing_city_plans_are_rebuilt_before_publication(source,monkeypatch):
    folder,state=fixture(source,monkeypatch)
    file=folder/'world/world_summary.json';data=read_json(str(file));data['city_plans']=[{'key':'C1'}];atomic_write_json(str(file),data);refresh(folder)
    select(source,state,LOCATION);drafts.act(source,state['id'],'accept');target=source.parent/state['target_id']
    plans=read_json(str(target/'world_summary.json'))['city_plans']
    assert len(plans)==3
    assert {'Copper','Alpha'} <= {row['name'] for row in plans}
    assert all((target/row['path']).is_file() for row in plans)


@pytest.mark.parametrize('missing',[name_baseline.FILE,name_baseline.NAMES,name_baseline.LORE])
def test_missing_baseline_cannot_migrate_away_saved_reconciliation(source,monkeypatch,missing):
    folder,state=fixture(source,monkeypatch);select(source,state,LOCATION);drafts.act(source,state['id'],'accept')
    target=source.parent/state['target_id'];(target/missing).unlink();before=_fingerprints(target)
    with pytest.raises(RuntimeError,match='reconciliation'):reapply_to_world(str(target),strict=True)
    assert _fingerprints(target)==before and (target/FILE).is_file()



def test_original_draft_changes_during_export_build_prevent_publication(source,monkeypatch):
    folder,state=fixture(source,monkeypatch);select(source,state,LOCATION);real=transfer.apply
    def concurrent(directory,value):
        real(directory,value)
        (folder/'world/WORLDBOOK.md').write_text('Concurrent saved draft edit')
    monkeypatch.setattr(transfer,'apply',concurrent)
    with pytest.raises(RuntimeError,match='copied world changed'):drafts.act(source,state['id'],'accept')
    assert not (source.parent/state['target_id']).exists()
    assert (folder/'world/WORLDBOOK.md').read_text()=='Concurrent saved draft edit'



def test_name_and_campaign_selection_publish_together(source,monkeypatch):
    atomic_write_json(str(source/'campaigns.json'),{'campaigns':[{'id':'quest','revealed_feature_ids':['C1']}]})
    folder,state=fixture(source,monkeypatch);before=_fingerprints(source)
    select(source,state,LOCATION);select(source,state,'campaigns.json#/campaigns/0/revealed_feature_ids/0')
    assert impact(source,state)['selection_count']==3
    drafts.act(source,state['id'],'accept');target=source.parent/state['target_id']
    assert read_json(str(target/'campaigns.json'))['campaigns'][0]['revealed_feature_ids']==['C3']
    assert read_json(str(target/'world_summary.json'))['names']['cities']['C3']=='Alpha'
    assert impact(source,state)['applied_count']==3 and _fingerprints(source)==before
