"""Names follow confirmed swaps/chains atomically, including later lore saves."""
import pytest
from tests.test_rebuild_identity import source, prepared, decide
from tests.test_rebuild_reassignment import reassign
from tests.test_rebuild_manual_pairs import pair, target_key
from tests.test_rebuild_reference_apply import select
from tests.test_rebuild_references import impact
from tests.test_rebuild_name_apply import refresh
from tests.test_sculpt_preview import _fingerprints
from world import rebuild_drafts as drafts
from world.lore_override import save_generated_names, save_generated_lore, reapply_to_world
from world.manifest import atomic_write_json, read_json, load_manifest, restore_revision_files
from world.project_backup import export_project_backup, import_project_backup

NAMES = {'C1':'Alpha', 'C2':'Beta', 'C3':'Gamma'}
RAW = {'C1':'Copper', 'C2':'Bronze', 'C3':'Gold'}
LOCATION = 'name_choices.json#/entities/cities:C1'


def fixture(source, monkeypatch, moves):
    choices = {'entities': {'cities:'+key: {'selected': NAMES[key], 'locked': key != 'C2', 'note':'retain '+key} for key in moves}}
    overrides = {'renames': {'cities': {key: NAMES[key] for key in moves}}, 'notes': {'history':'Alpha is my authored note.'}}
    atomic_write_json(str(source/'name_choices.json'), choices)
    atomic_write_json(str(source/'lore_overrides.json'), overrides)
    folder, state = prepared(source, monkeypatch)
    for key in sorted(set(moves) | set(moves.values())):
        decide(source, state, key, 'reject'); reassign(source, state, key)
    for original, target in moves.items():
        pair(source, state, original, target_key(source, state, NAMES[target])); decide(source, state, original)
    target = folder/'world'; raw = {'world':'Test', 'cities':{key:RAW[key] if key in moves else value for key,value in NAMES.items()}}; chosen = {'world':'Test', 'cities':NAMES}
    lore = {'world_name':'Test', 'realms':[{'id':key, 'name':'Realm '+key, 'capital':value, 'government_type':'Council', 'strategic_strength':'Roads', 'strategic_vulnerability':'Floods'} for key,value in NAMES.items()], 'story_hooks':[{'title':'Road', 'synopsis':'Alpha visits Beta and Gamma.'}]}
    save_generated_names(str(target), raw)
    save_generated_lore(str(target), lore, generated_names=raw, names_used=chosen)
    summary = read_json(str(target/'world_summary.json')); summary.update(names=chosen, lore=lore)
    atomic_write_json(str(target/'world_summary.json'), summary); atomic_write_json(str(target/'world_lore.json'), lore)
    (target/'WORLDBOOK.md').write_text('Alpha visits Beta and Gamma.')
    (target/'vectors').mkdir(exist_ok=True)
    (target/'vectors/world_map.svg').write_text('<svg><text>Alpha visits Beta and Gamma.</text></svg>')
    atomic_write_json(str(target/'world_features.geojson'), {'type':'FeatureCollection', 'features':[{'properties':{'name':'Alpha visits Beta and Gamma.'}}]})
    atomic_write_json(str(target/'name_registry.json'), {'records':[]})
    refresh(folder)
    return folder, state


@pytest.mark.parametrize('moves', [{'C1':'C3','C3':'C1'}, {'C1':'C2','C2':'C3'}, {'C1':'C2','C2':'C3','C3':'C1'}])
def test_group_acceptance_and_repeat_saves_backup_revision(source, monkeypatch, moves):
    folder, state = fixture(source, monkeypatch, moves); before = _fingerprints(source)
    frozen = _fingerprints(folder/'world'); report = impact(source, state)
    name_rows = [row for row in report['rows'] if row['kind']=='author_name']
    assert all(row['selectable'] and not row['name_review']['issues'] for row in name_rows)
    expected = dict(NAMES)
    for key in moves: expected[key] = RAW[key]
    for original, target in moves.items(): expected[target] = NAMES[original]
    effects = {effect['feature_id']: effect['after'] for effect in name_rows[0]['name_review']['effects']}
    assert effects == {key: value for key, value in expected.items() if value != NAMES[key]}
    select(source, state, LOCATION)
    assert impact(source, state)['selection_count']==len(moves)*2
    assert impact(source, state)['name_transfer_count']==len(moves)
    assert _fingerprints(folder/'world')==frozen
    drafts.act(source, state['id'], 'accept'); target=source.parent/state['target_id']
    expected_text = f"{expected['C1']} visits {expected['C2']} and {expected['C3']}."
    for _ in range(3):
        lore = reapply_to_world(str(target), strict=True)
        assert lore['story_hooks'][0]['synopsis']==expected_text
        assert lore['author_notes']['history']=='Alpha is my authored note.'
        assert (target/'WORLDBOOK.md').read_text()==expected_text
        assert expected_text in (target/'vectors/world_map.svg').read_text()
        assert read_json(str(target/'world_features.geojson'))['features'][0]['properties']['name']==expected_text
        assert read_json(str(target/'world_summary.json'))['names']['cities']==expected
    choices=read_json(str(target/'name_choices.json'))['entities']
    assert choices == {'cities:'+dest:{'selected':NAMES[key], 'locked':key!='C2', 'note':'retain '+key} for key,dest in moves.items()}
    imported_root=source.parent/'imports';imported_root.mkdir()
    imported=imported_root/import_project_backup(export_project_backup(str(target)),str(imported_root))['world_id']
    assert reapply_to_world(str(imported),strict=True)['story_hooks'][0]['synopsis']==expected_text
    revision=load_manifest(str(target))['active_revision']
    (target/'world_name_reconciliation.json').unlink();restore_revision_files(str(target),revision)
    assert reapply_to_world(str(target),strict=True)['story_hooks'][0]['synopsis']==expected_text
    assert _fingerprints(source)==before


def test_remove_retry_clear_and_partial_selection_refused(source,monkeypatch):
    folder,state=fixture(source,monkeypatch,{'C1':'C3','C3':'C1'})
    version=drafts.act(source,state['id'],'status')['report']['continuity']['review_version']
    select(source,state,LOCATION,version=version)
    other='lore_overrides.json#/renames/cities/C3'
    select(source,state,other,version=version)
    assert impact(source,state)['selection_count']==4
    select(source,state,other,False);assert impact(source,state)['selection_count']==0
    select(source,state,LOCATION)
    saved=drafts._read(folder);saved['reference_selections'].pop(other);drafts._write(folder,saved)
    with pytest.raises(RuntimeError,match='conflicts'): drafts.act(source,state['id'],'accept')
    select(source,state,LOCATION,False);select(source,state,LOCATION);assert impact(source,state)['selection_count']==4
    decide(source,state,'C3','clear');assert impact(source,state)['selection_count']==0
    assert all(not row['selectable'] for row in impact(source,state)['rows'])


@pytest.mark.parametrize('problem',['unconfirmed','missing_record','disagreement','duplicate_raw','reserved','reserved_raw','occupied_end'])
def test_group_conflicts_cannot_discard_another_owner(source,monkeypatch,problem):
    folder,state=fixture(source,monkeypatch,{'C1':'C2','C2':'C3'})
    saved=drafts._read(folder); evidence=saved['report']['references']['name_evidence']
    if problem=='unconfirmed': decide(source,state,'C2','clear')
    else:
        if problem=='missing_record': evidence['choices'].pop('C2')
        elif problem=='disagreement': evidence['renames']['C2']='Other'
        elif problem=='duplicate_raw': evidence['generated']['C2']=evidence['generated']['C1']
        elif problem=='reserved': evidence['application']['reserved_names']=['Beta']
        elif problem=='reserved_raw': evidence['application']['reserved_names']=['Bronze']
        elif problem=='occupied_end': evidence['choices']['C3']={'selected':'Gamma','locked':True}
        drafts._write(folder,saved)
    assert all(not row['selectable'] for row in impact(source,state)['rows'])
    with pytest.raises(ValueError,match='eligible'): select(source,state,LOCATION)


def test_group_failed_save_preserves_draft_then_retry(source,monkeypatch):
    folder,state=fixture(source,monkeypatch,{'C1':'C3','C3':'C1'});select(source,state,LOCATION)
    before=_fingerprints(folder/'world')
    def fail(*args,**kwargs): raise OSError('injected group export failure')
    with monkeypatch.context() as patch:
        patch.setattr('world.codex.build_codex_vault',fail)
        with pytest.raises(OSError,match='group export'): drafts.act(source,state['id'],'accept')
    assert _fingerprints(folder/'world')==before and not (source.parent/state['target_id']).exists()
    assert drafts.act(source,state['id'],'accept')['status']=='accepted'


def test_later_rename_after_swap_updates_exports_once(source,monkeypatch):
    folder,state=fixture(source,monkeypatch,{'C1':'C3','C3':'C1'});select(source,state,LOCATION)
    drafts.act(source,state['id'],'accept');target=source.parent/state['target_id']
    overrides=read_json(str(target/'lore_overrides.json'));overrides['renames']['cities']['C1']='New Haven'
    atomic_write_json(str(target/'lore_overrides.json'),overrides)
    for _ in range(3):
        lore=reapply_to_world(str(target),strict=True)
        assert lore['story_hooks'][0]['synopsis']=='New Haven visits Beta and Alpha.'
        assert lore['realms'][0]['capital']=='New Haven' and lore['realms'][2]['capital']=='Alpha'
        assert (target/'WORLDBOOK.md').read_text()=='New Haven visits Beta and Alpha.'
        assert 'New Haven visits Beta and Alpha.' in (target/'vectors/world_map.svg').read_text()


@pytest.mark.parametrize('channel',['choices','renames','mixed'])
def test_group_single_channel_records_preserve_registry_and_ownership(source,monkeypatch,channel):
    folder,state=fixture(source,monkeypatch,{'C1':'C3','C3':'C1'})
    for target in [source,folder/'world']:
        choices=read_json(str(target/'name_choices.json'));overrides=read_json(str(target/'lore_overrides.json'))
        if channel=='choices': overrides['renames']['cities']={}
        elif channel=='renames': choices['entities']={}
        else:
            choices['entities'].pop('cities:C3');overrides['renames']['cities'].pop('C1')
        atomic_write_json(str(target/'name_choices.json'),choices);atomic_write_json(str(target/'lore_overrides.json'),overrides)
    # Re-capture only reference records; identity evidence and decisions are unchanged.
    from world.rebuild_references import capture as capture_references
    saved=drafts._read(folder)
    saved['source_signature']=drafts.signature(source)
    saved['report']['references']['rows']=capture_references(source)['rows']
    drafts._write(folder,saved);refresh(folder)
    report=impact(source,state);location=next(row['location'] for row in report['rows'] if row['feature_id']=='C1')
    select(source,state,location);drafts.act(source,state['id'],'accept');target=source.parent/state['target_id']
    for _ in range(2):
        reapply_to_world(str(target),strict=True)
        registry=read_json(str(target/'name_registry.json'))['records']
        assert next(row for row in registry if row['type']=='cities' and row['feature_id']=='C1')['canonical']=='Gamma'
        assert next(row for row in registry if row['type']=='cities' and row['feature_id']=='C1')['generated']=='Copper'
    if channel=='renames': assert read_json(str(target/'name_choices.json'))['entities']=={}


def test_registry_retains_unrelated_canonical_names_without_persisting_choices(tmp_path):
    from world.naming import write_name_registry
    raw={'cities':{'C1':'Copper'},'realms':{'C1':'Old Realm'}}
    final={'cities':{'C1':'Gamma'},'realms':{'C1':'My Realm'}}
    registry=write_name_registry(str(tmp_path),raw,1,canonical_names=final)
    by_id={row['id']:row for row in registry['records']}
    assert by_id['cities:C1']['generated']=='Copper' and by_id['cities:C1']['canonical']=='Gamma'
    assert by_id['realms:C1']['generated']=='Old Realm' and by_id['realms:C1']['canonical']=='My Realm'
    assert not (tmp_path/'name_choices.json').exists()
