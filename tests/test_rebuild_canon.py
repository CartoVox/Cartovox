"""Explicit authored-canon choices apply only inside the rebuilt-copy transaction."""
import json
import pytest
from tests.test_rebuild_identity import source,prepared,decide
from tests.test_rebuild_references import impact
from tests.test_sculpt_preview import _fingerprints
from world import rebuild_drafts as drafts,rebuild_canon as canon
from world.manifest import read_json,atomic_write_json,load_manifest,restore_revision_files
from world.lore_override import save_generated_names,save_generated_lore,reapply_to_world

LOCATION='lore_overrides.json#/realms/realm_1'


def fixture(source,monkeypatch,occupied=False,realm_extra=None):
    overrides={'realms':{'realm_1':{'motto':'We endure','ruler':{'name':'Queen Author'},'custom_lore':'Keep this separate.',**(realm_extra or {})}},'notes':{'history':'Keep realm_1 and Alpha as written.'}}
    if occupied:overrides['realms']['realm_3']={'motto':'Already authored'}
    atomic_write_json(str(source/'lore_overrides.json'),overrides)
    folder,state=prepared(source,monkeypatch);target=folder/'world'
    names={'world':'Test','cities':{'C1':'Alpha','C2':'Beta','C3':'Gamma'}}
    lore={'world_name':'Test','realms':[dict(id=f'realm_{i}',name=f'Realm {i}',capital=capital,government_type='Monarchy',strategic_strength='Walls',strategic_vulnerability='Imports',motto=f'Generated {i}',ruler={'name':f'Ruler {i}'}) for i,capital in enumerate(['Alpha','Beta','Gamma'],1)]}
    save_generated_names(str(target),names);save_generated_lore(str(target),lore,generated_names=names,names_used=names)
    summary=read_json(str(target/'world_summary.json'));summary.update(names=names,lore=lore);atomic_write_json(str(target/'world_summary.json'),summary)
    atomic_write_json(str(target/'world_lore.json'),lore)
    state=drafts._read(folder);state['report']=drafts.compare(folder/'before',target);drafts._write(folder,state)
    return folder,state


def broader_overrides():
    return {
        'cultures': {'culture_1': {
            'architecture': 'Courtyards woven from living willow.',
            'burial': 'River-stone cairns face the spring thaw.',
            'primary_hearth': 'The authored old hearth',
        }},
        'religions': {'religion_1': {
            'domain': 'tides and safe returns',
            'commandment': 'Return a light for every voyage.',
            'sacred_site': 'The authored old shrine',
        }},
        'places_of_power': {'poi_1': {
            'origin_legend': 'A fallen star opened the first door.',
            'rumored_relic': 'The upstream key',
            'system': {'cost': 'A cherished memory.', 'failure_mode': 'The river reverses.',
                       'source': 'The authored old source'},
            'lat': 88.0,
        }},
    }


def install_broader_lore(target):
    names = {'world': 'Test', 'cities': {'C1': 'Alpha', 'C2': 'Beta', 'C3': 'Gamma'}}
    lore = {
        'world_name': 'Test',
        'realms': [dict(id=f'realm_{i}', name=f'Realm {i}', capital=capital,
                        government_type='Council', government_desc='A council.',
                        strategic_strength='Walls', strategic_vulnerability='Imports',
                        allies=[], rivals=[], disputes=[], motto=f'Generated {i}',
                        ruler={'name': f'Ruler {i}', 'title': 'Warden'})
                   for i, capital in enumerate(['Alpha', 'Beta', 'Gamma'], 1)],
        'cultures': [dict(id=f'culture_{i}', name=f'Culture {i}', demonym=f'Culture {i}',
                          primary_hearth=f'Hearth {i}', environment=f'Environment {i}',
                          archetype=f'Archetype {i}', philosophy=f'Philosophy {i}',
                          architecture=f'Generated architecture {i}', attire=None,
                          diet=None, taboos=None, military=None, burial=None)
                     for i in range(1, 4)],
        'religions': [dict(id=f'religion_{i}', name=f'Faith {i}',
                           sacred_site=f'Site {i}', domain=f'Generated domain {i}',
                           holy_symbol=None, clergy_title=None, primary_doctrine=None,
                           commandment=None)
                      for i in range(1, 4)],
        'places_of_power': [dict(id=f'poi_{i}', name=f'Power {i}', kind=f'kind {i}',
                                 location=f'{i}.0°N', lat=float(i), lon=float(i),
                                 extent_km2=100 * i,
                                 origin_legend=f'Generated legend {i}',
                                 supernatural_phenomenon=f'Generated phenomenon {i}',
                                 rumored_relic=None,
                                 system={'source': f'generated source {i}',
                                         'cost': f'generated cost {i}',
                                         'constraint': f'generated constraint {i}',
                                         'failure_mode': None,
                                         'physical_consequence': f'measured consequence {i}'})
                            for i in range(1, 4)],
    }
    save_generated_names(str(target), names)
    save_generated_lore(str(target), lore, generated_names=names, names_used=names)
    summary = read_json(str(target/'world_summary.json')); summary.update(names=names, lore=lore)
    atomic_write_json(str(target/'world_summary.json'), summary)
    atomic_write_json(str(target/'world_lore.json'), lore)


def broader_fixture(source, monkeypatch):
    atomic_write_json(str(source/'lore_overrides.json'), broader_overrides())
    folder, state = prepared(source, monkeypatch); target = folder/'world'
    install_broader_lore(target)
    state = drafts._read(folder); state['report'] = drafts.compare(folder/'before', target)
    drafts._write(folder, state)
    return folder, state


def choose(source,state,target='realm_3',version=None,location=LOCATION):
    report=drafts.act(source,state['id'],'status')['report']['continuity']
    return drafts.act(source,state['id'],'review-reference',dict(location=location,canon_target=target,review_version=report['review_version'] if version is None else version))


def test_preview_apply_repeat_restore_and_archive(source,monkeypatch):
    folder,state=fixture(source,monkeypatch);before=_fingerprints(source);draftbefore=_fingerprints(folder/'world')
    row=next(r for r in impact(source,state)['rows'] if r['location']==LOCATION)
    assert row['canon_review']['fields']['motto']=='We endure'
    assert row['canon_review']['remaining_fields']==['custom_lore']
    choose(source,state);assert _fingerprints(folder/'world')==draftbefore
    assert impact(source,state)['canon_transfer_count']==1
    drafts.act(source,state['id'],'accept');target=source.parent/state['target_id']
    assert _fingerprints(source)==before
    ov=read_json(str(target/'lore_overrides.json'))
    assert ov['realms']['realm_1']=={'custom_lore':'Keep this separate.'}
    assert ov['realms']['realm_3']=={'motto':'We endure','ruler':{'name':'Queen Author'}}
    for _ in range(2):
        lore=reapply_to_world(str(target),strict=True)
        assert lore['realms'][0]['motto']=='Generated 1' and lore['realms'][2]['motto']=='We endure'
        assert lore['realms'][0]['ruler']['name']=='Ruler 1' and lore['realms'][2]['ruler']['name']=='Queen Author'
        assert lore['author_notes']['history']=='Keep realm_1 and Alpha as written.'
    archive=read_json(str(target/canon.FILE));assert archive['reviews'][0]['moves'][0]['target_realm']=='realm_3'
    rev=load_manifest(str(target))['active_revision'];(target/canon.FILE).unlink();restore_revision_files(str(target),rev)
    assert read_json(str(target/canon.FILE))==archive
    from world.project_backup import export_project_backup,import_project_backup
    backup=export_project_backup(str(target));destination=source.parent/'canon-imported';destination.mkdir()
    imported=destination/import_project_backup(backup,str(destination))['world_id']
    assert read_json(str(imported/canon.FILE))==archive
    assert read_json(str(imported/'lore_overrides.json'))['realms']['realm_3']['motto']=='We endure'
    saved=read_json(str(target/'identity_review.json'))['report']['reference_impact']
    assert saved['applied_count']==1 and next(r for r in saved['rows'] if r['location']==LOCATION)['status']=='applied'


def test_remove_and_identity_change_clear_canon_choices(source,monkeypatch):
    _,state=fixture(source,monkeypatch);choose(source,state);choose(source,state,'')
    assert impact(source,state)['canon_transfer_count']==0
    choose(source,state);decide(source,state,'C1')
    assert impact(source,state)['canon_transfer_count']==0


def test_occupied_destination_waits_for_atomic_swap(source,monkeypatch):
    folder,state=fixture(source,monkeypatch,True);before=_fingerprints(folder/'world')
    choose(source,state)
    report=impact(source,state)
    first=next(row for row in report['rows'] if row['location']==LOCATION)
    assert report['blocked_count']==1 and not first['canon_review']['plan']['ready']
    assert 'move' in first['application_hint'].lower()
    choose(source,state,'realm_1',location='lore_overrides.json#/realms/realm_3')
    report=impact(source,state)
    assert report['blocked_count']==0 and report['canon_transfer_count']==2
    assert report['canon_coordinated_count']==2
    assert all(row['canon_review']['plan']['ready'] for row in report['rows'] if row.get('selected'))
    assert _fingerprints(folder/'world')==before
    drafts.act(source,state['id'],'accept');target=source.parent/state['target_id']
    overrides=read_json(str(target/'lore_overrides.json'))['realms']
    assert overrides['realm_1']['motto']=='Already authored'
    assert overrides['realm_1']['custom_lore']=='Keep this separate.'
    assert overrides['realm_3']['motto']=='We endure'
    assert overrides['realm_3']['ruler']['name']=='Queen Author'
    assert len(read_json(str(target/canon.FILE))['reviews'][0]['moves'])==2


def test_occupied_destination_can_form_chain_to_empty_realm(source,monkeypatch):
    folder,state=fixture(source,monkeypatch,True)
    choose(source,state)
    choose(source,state,'realm_2',location='lore_overrides.json#/realms/realm_3')
    assert impact(source,state)['blocked_count']==0
    drafts.act(source,state['id'],'accept');target=source.parent/state['target_id']
    overrides=read_json(str(target/'lore_overrides.json'))['realms']
    assert overrides['realm_2']['motto']=='Already authored'
    assert overrides['realm_3']['motto']=='We endure'


def test_culture_faith_and_place_canon_move_without_generated_anchors(source, monkeypatch):
    folder, state = broader_fixture(source, monkeypatch); before = _fingerprints(folder/'world')
    report = impact(source, state)
    culture = next(row for row in report['rows'] if row['location'].endswith('/cultures/culture_1'))
    faith = next(row for row in report['rows'] if row['location'].endswith('/religions/religion_1'))
    power = next(row for row in report['rows'] if row['location'].endswith('/places_of_power/poi_1'))
    assert culture['canon_review']['remaining_fields'] == ['primary_hearth']
    assert faith['canon_review']['remaining_fields'] == ['sacred_site']
    assert power['canon_review']['remaining_fields'] == ['lat', 'system.source']
    assert culture['canon_review']['options'][1]['context'][0] == {'label': 'Hearth', 'value': 'Hearth 3'}
    choose(source, state, 'culture_3', location=culture['location'])
    choose(source, state, 'religion_2', location=faith['location'])
    choose(source, state, 'poi_3', location=power['location'])
    report = impact(source, state)
    assert report['blocked_count'] == 0 and report['canon_transfer_count'] == 3
    assert report['canon_transfer_counts'] == {
        'cultures': 1, 'religions': 1, 'places_of_power': 1}
    assert _fingerprints(folder/'world') == before
    drafts.act(source, state['id'], 'accept'); target = source.parent/state['target_id']
    overrides = read_json(str(target/'lore_overrides.json'))
    assert overrides['cultures']['culture_1'] == {'primary_hearth': 'The authored old hearth'}
    assert overrides['cultures']['culture_3']['architecture'].startswith('Courtyards')
    assert overrides['religions']['religion_1'] == {'sacred_site': 'The authored old shrine'}
    assert overrides['religions']['religion_2']['commandment'].startswith('Return a light')
    assert overrides['places_of_power']['poi_1'] == {
        'system': {'source': 'The authored old source'}, 'lat': 88.0}
    assert overrides['places_of_power']['poi_3']['system'] == {
        'cost': 'A cherished memory.', 'failure_mode': 'The river reverses.'}
    lore = read_json(str(target/'world_lore.json'))
    assert lore['cultures'][2]['architecture'].startswith('Courtyards')
    assert lore['cultures'][2]['primary_hearth'] == 'Hearth 3'
    assert lore['religions'][1]['domain'] == 'tides and safe returns'
    assert lore['religions'][1]['sacred_site'] == 'Site 2'
    assert lore['places_of_power'][2]['origin_legend'].startswith('A fallen star')
    assert lore['places_of_power'][2]['system']['source'] == 'generated source 3'
    assert lore['places_of_power'][2]['lat'] == 3.0
    moves = read_json(str(target/canon.FILE))['reviews'][0]['moves']
    assert {move['bucket'] for move in moves} == {'cultures', 'religions', 'places_of_power'}


def test_occupied_culture_canon_uses_same_reviewed_chain(source, monkeypatch):
    folder, state = broader_fixture(source, monkeypatch)
    for directory in (source, folder/'before', folder/'world'):
        value = read_json(str(directory/'lore_overrides.json'))
        value['cultures']['culture_3'] = {'architecture': 'The hill archive.'}
        atomic_write_json(str(directory/'lore_overrides.json'), value)
    stored = drafts._read(folder); stored['report'] = drafts.compare(folder/'before', folder/'world')
    stored['source_signature'] = drafts.signature(source); drafts._write(folder, stored)
    first = 'lore_overrides.json#/cultures/culture_1'
    second = 'lore_overrides.json#/cultures/culture_3'
    choose(source, state, 'culture_3', location=first)
    row = next(row for row in impact(source, state)['rows'] if row['location'] == first)
    assert row['canon_review']['required_owners'] == [{
        'key': 'culture_3', 'label': 'Culture culture_3', 'location': second}]
    choose(source, state, 'culture_2', location=second)
    report = impact(source, state)
    assert report['blocked_count'] == 0 and report['canon_coordinated_count'] == 1
    drafts.act(source, state['id'], 'accept'); target = source.parent/state['target_id']
    overrides = read_json(str(target/'lore_overrides.json'))['cultures']
    assert overrides['culture_2']['architecture'] == 'The hill archive.'
    assert overrides['culture_3']['architecture'].startswith('Courtyards')


def test_malformed_nested_destination_cannot_be_overwritten(source, monkeypatch):
    folder, state = broader_fixture(source, monkeypatch)
    for directory in (source, folder/'before', folder/'world'):
        value = read_json(str(directory/'lore_overrides.json'))
        value['places_of_power']['poi_3'] = {'system': 'unsupported legacy value'}
        atomic_write_json(str(directory/'lore_overrides.json'), value)
    stored = drafts._read(folder); stored['report'] = drafts.compare(folder/'before', folder/'world')
    stored['source_signature'] = drafts.signature(source); drafts._write(folder, stored)
    location = 'lore_overrides.json#/places_of_power/poi_1'
    row = next(row for row in impact(source, state)['rows'] if row['location'] == location)
    option = next(option for option in row['canon_review']['options'] if option['id'] == 'poi_3')
    assert option['blocked'] and set(option['occupied_fields']) == {
        'system.cost', 'system.failure_mode'}
    with pytest.raises(ValueError, match='empty or can join'):
        choose(source, state, 'poi_3', location=location)
    assert read_json(str(folder/'world'/'lore_overrides.json'))[
        'places_of_power']['poi_3']['system'] == 'unsupported legacy value'


def test_older_realm_only_evidence_remains_reviewable(source, monkeypatch):
    folder, state = fixture(source, monkeypatch); stored = drafts._read(folder)
    current = stored['report']['references']['canon_evidence']
    bucket = current['buckets']['realms']
    legacy_records = []
    for row in bucket['records']:
        capital = next((item['value'] for item in row['context']
                        if item['label'] == 'Capital'), '')
        legacy_records.append(dict(id=row['id'], name=row['name'],
                                   capital=capital, fields=row['fields']))
    stored['report']['references']['canon_evidence'] = {
        'version': 1, 'signature': current['signature'],
        'realms': legacy_records, 'overrides': bucket['overrides'],
        'items': bucket['items']}
    drafts._write(folder, stored)
    row = next(row for row in impact(source, state)['rows'] if row['location'] == LOCATION)
    assert row['canon_review']['options'][1]['context'] == [
        {'label': 'Capital', 'value': 'Gamma'}]
    choose(source, state); drafts.act(source, state['id'], 'accept')
    target = source.parent/state['target_id']
    assert read_json(str(target/'lore_overrides.json'))['realms']['realm_3']['motto'] == 'We endure'
    assert read_json(str(target/canon.FILE))['version'] == canon.ARCHIVE_VERSION


@pytest.mark.parametrize('case',['stale','baseline','version','unknown','same','legacy'])
def test_invalid_choices_leave_draft_unchanged(source,monkeypatch,case):
    folder,state=fixture(source,monkeypatch)
    if case=='stale':(folder/'world'/'extra.txt').write_text('Changed copied world')
    if case=='baseline':(folder/'world'/'world_lore.generated.json').write_text('{}')
    if case=='legacy':
        stored=drafts._read(folder);stored['report']['references'].pop('canon_evidence');drafts._write(folder,stored)
    before=_fingerprints(folder/'world')
    with pytest.raises((ValueError,RuntimeError)):
        choose(source,state,'missing' if case=='unknown' else 'realm_1' if case=='same' else 'realm_3',99 if case=='version' else None)
    assert _fingerprints(folder/'world')==before


def test_export_failure_preserves_draft_for_retry(source,monkeypatch):
    folder,state=fixture(source,monkeypatch);choose(source,state);before=_fingerprints(folder/'world')
    import world.handbook as handbook
    original=handbook.build_handbooks
    def fail(*args):raise OSError('controlled export failure')
    monkeypatch.setattr(handbook,'build_handbooks',fail)
    with pytest.raises(RuntimeError,match='handbook'):drafts.act(source,state['id'],'accept')
    assert _fingerprints(folder/'world')==before and not (source.parent/state['target_id']).exists()
    monkeypatch.setattr(handbook,'build_handbooks',original)
    assert drafts.act(source,state['id'],'accept')['status']=='accepted'


def test_canon_and_settlement_names_share_one_acceptance(source,monkeypatch):
    from tests.test_rebuild_name_apply import fixture as name_fixture,refresh
    from tests.test_rebuild_reference_apply import select
    folder,state=name_fixture(source,monkeypatch);target=folder/'world'
    fields={'motto':'We endure','ruler':{'name':'Queen Author'}}
    for directory in (source,folder/'before',target):
        overrides=read_json(str(directory/'lore_overrides.json'));overrides['realms']={'realm_1':fields};atomic_write_json(str(directory/'lore_overrides.json'),overrides)
    lore=read_json(str(target/'world_lore.generated.json'))
    lore['realms']=[dict(id=f'realm_{i}',name=f'Realm {i}',capital=capital,government_type='Monarchy',strategic_strength='Walls',strategic_vulnerability='Imports',motto=f'Generated {i}',ruler={'name':f'Ruler {i}'}) for i,capital in enumerate(['Alpha','Beta','Gamma'],1)]
    raw=read_json(str(target/'world_names.generated.json'));chosen=read_json(str(target/'world_summary.json'))['names']
    save_generated_lore(str(target),lore,generated_names=raw,names_used=chosen)
    summary=read_json(str(target/'world_summary.json'));summary['lore']=lore;atomic_write_json(str(target/'world_summary.json'),summary)
    atomic_write_json(str(target/'world_lore.json'),lore)
    from world.rebuild_references import capture
    from world.rebuild_name_review import capture as capture_names
    stored=drafts._read(folder);old=stored['report']['references'];fresh=capture(folder/'before');fresh['targets']=old['targets'];fresh['name_evidence']=capture_names(target);fresh['canon_evidence']=canon.capture(folder/'before',target)
    stored['report']['references']=fresh;stored['source_signature']=drafts.signature(source);drafts._write(folder,stored)
    choose(source,state);select(source,state,'name_choices.json#/entities/cities:C1')
    assert impact(source,state)['selection_count']==3
    drafts.act(source,state['id'],'accept');result=source.parent/state['target_id']
    lore=read_json(str(result/'world_lore.json'))
    assert lore['realms'][2]['motto']=='We endure' and lore['realms'][2]['ruler']['name']=='Queen Author'
    assert read_json(str(result/'world_summary.json'))['names']['cities']['C3']=='Alpha'
    assert (result/canon.FILE).exists() and (result/'world_name_reconciliation.json').exists()


def test_two_canon_records_cannot_compete_for_same_field(source,monkeypatch):
    folder,state=fixture(source,monkeypatch)
    for directory in (source,folder/'before',folder/'world'):
        value=read_json(str(directory/'lore_overrides.json'));value['realms']['realm_2']={'motto':'Other canon'};atomic_write_json(str(directory/'lore_overrides.json'),value)
    stored=drafts._read(folder);stored['report']=drafts.compare(folder/'before',folder/'world');stored['source_signature']=drafts.signature(source);drafts._write(folder,stored)
    choose(source,state)
    choose(source,state,'realm_3',location='lore_overrides.json#/realms/realm_2')
    report=impact(source,state)
    assert report['canon_transfer_count']==2 and report['blocked_count']==2
    assert all('More than one' in row['application_hint'] for row in report['rows'] if row.get('selected'))
    with pytest.raises(RuntimeError,match='conflicts'):
        drafts.act(source,state['id'],'accept')


def test_no_selection_keeps_copied_canon(source,monkeypatch):
    folder,state=fixture(source,monkeypatch);before=(folder/'world'/'lore_overrides.json').read_bytes()
    drafts.act(source,state['id'],'accept');target=source.parent/state['target_id']
    assert (target/'lore_overrides.json').read_bytes()==before and not (target/canon.FILE).exists()


def test_a_realms_authored_government_and_strengths_move_with_it(source,monkeypatch):
    extra={'government_desc':'A council of river wardens rules by the flood calendar.',
           'strategic_strength':'The only fords for a hundred miles.'}
    folder,state=fixture(source,monkeypatch,realm_extra=extra)
    row=next(r for r in impact(source,state)['rows'] if r['location']==LOCATION)
    assert row['canon_review']['fields']['government_desc']==extra['government_desc']
    assert row['canon_review']['remaining_fields']==['custom_lore']
    choose(source,state);drafts.act(source,state['id'],'accept')
    target=source.parent/state['target_id']
    moved=read_json(str(target/'lore_overrides.json'))['realms']['realm_3']
    assert moved=={'motto':'We endure','ruler':{'name':'Queen Author'},**extra}
    lore=reapply_to_world(str(target),strict=True)
    assert lore['realms'][2]['government_desc']==extra['government_desc']
    assert lore['realms'][0].get('government_desc')!=extra['government_desc']


def test_structured_government_moves_and_rederives_on_selected_realm(source,monkeypatch):
    from world.government import normalise, design
    choices={'origin':'exile_clans','values':['trade'],
             'pillars':['clan_houses'],'authority':'council'}
    normalized=normalise(choices)
    folder,state=fixture(source,monkeypatch,realm_extra={'government':normalized})
    row=next(r for r in impact(source,state)['rows'] if r['location']==LOCATION)
    assert row['canon_review']['fields']['government']==normalized
    choose(source,state);drafts.act(source,state['id'],'accept')
    target=source.parent/state['target_id']
    moved=read_json(str(target/'lore_overrides.json'))['realms']['realm_3']
    assert moved['government']==normalized and 'government_design' not in moved
    lore=reapply_to_world(str(target),strict=True)
    assert lore['realms'][2]['government']==normalized
    assert lore['realms'][2]['government_type']==design(choices)['government_type']
    assert 'government' not in lore['realms'][0]


def test_a_realms_authored_allies_rivals_and_disputes_move_with_it(source,monkeypatch):
    extra={'allies':['Realm 2'],'rivals':['Realm 1'],'disputes':['the salt road tolls'],
           'strategic_strength':'The only fords for a hundred miles.'}
    folder,state=fixture(source,monkeypatch,realm_extra=extra)
    row=next(r for r in impact(source,state)['rows'] if r['location']==LOCATION)
    assert row['canon_review']['fields']['rivals']==['Realm 1']
    assert row['canon_review']['remaining_fields']==['custom_lore']
    choose(source,state);drafts.act(source,state['id'],'accept')
    target=source.parent/state['target_id']
    moved=read_json(str(target/'lore_overrides.json'))['realms']['realm_3']
    assert moved=={'motto':'We endure','ruler':{'name':'Queen Author'},**extra}
    lore=reapply_to_world(str(target),strict=True)
    # Diplomacy reads the moved lists: the destination realm now names its ally and rival.
    assert lore['realms'][2]['allies']==['Realm 2'] and lore['realms'][2]['rivals']==['Realm 1']
    assert lore['realms'][0]['rivals']==['Realm 3'] and lore['realms'][2]['disputes']==['the salt road tolls']
