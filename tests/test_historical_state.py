"""Dated facts remain shared, branch specific, and independent of new previews."""
import copy
import json
from pathlib import Path

import numpy as np
import pytest

from test_gazetteer import build_world
from world.historical_maps import load_historical_map, update_historical_map
from world.historical_state import HistoricalState, PREVIEW, STATE_DIR
from world.history_ground import fingerprint, read_world
from world.living_history import apply_to_chronicle
from world.manuscript import create_book, create_chapter, read_chapter, update_manuscript
from world.manuscript.handoff import review_scene_start, start_scene
from world.manuscript.links import continuity_report
from world.manuscript.scene_context import scene_context
from world.manuscript.scenes import normalise_scene
from world.travel import solve_travel_route
from world.travel_inputs import travel_places


@pytest.fixture
def world(tmp_path):
    return build_world(tmp_path)


def save(path, data):
    Path(path).write_text(json.dumps(data), encoding='utf-8')


def event(world, action, year, *, target='', name='', realm='', until=None, geometry=None, status='author_canon'):
    data = load_historical_map(str(world))
    if not data['eras']:
        data = update_historical_map(str(world), {'action':'add_era','era':{'id':'years','title':'Years','start_year':0,'end_year':101}})
    effect = {'action':action,'target_id':target,'name':name,'realm_id':realm,'route_kind':'steam' if action == 'open' else ''}
    return update_historical_map(str(world), {'action':'save_event','era_id':data['active_era_id'],
        'event':{'id':f'{action}-{year}-{target or name or realm}','title':name or action,'type':'other','year':year,
                 'end_year':until,'canon_status':status,'geometry':geometry or {'type':'point','coordinates':[-77.5,37.5]},
                 'state_changes':[effect]}})


def saved_run(world, *, variant=0):
    from world.history_engine import ENGINE_VERSION
    fp = fingerprint(read_world(str(world)))
    key = f'{fp}:fixture:{variant}'
    run = {'key':key,'engine_version':ENGINE_VERSION,'fingerprint':fp,'params':{'start_year':0,'span':100,'tempo':'steady'},'events':[]}
    eras = {'key':key,'engine_version':ENGINE_VERSION,'fingerprint':fp,'start_year':0,'end_year':99,
        'owners':{'initial':[0,1],'keyframes':[],'changes':[[50,0,1]] if variant == 0 else [[50,1,0]]},
        'realms':[{'id':'C1','name':'Kingdom of the Vale'},{'id':'C2','name':'Saltmere League'}],
        'towns':[{'id':'t1','name':'Old Town','names':[[0,'Old Town'],[40,'New Town']], 'lon':-67.5,'lat':-12.5,
                  'tier':'Town','founded':5,'ended':70}], 'roads':[]}
    with np.load(world / 'world_data.npz') as data:
        labels = data['realm']
    save(world / 'history_run.json', run)
    save(world / 'history_eras.json', eras)
    np.savez_compressed(world / 'history_parcels.npz', labels=labels)
    return eras


def test_chronicle_reuses_the_saved_active_line_for_target_choices(world, monkeypatch):
    from world import historical_maps
    from world.historical_state import map_targets

    event(world, 'rename', 15, target='cities:C1', name='Old Harbour')
    expected = map_targets(str(world))
    calls = []
    normalise = historical_maps._lines

    def counted(raw):
        calls.append(1)
        return normalise(raw)

    monkeypatch.setattr(historical_maps, '_lines', counted)
    assert load_historical_map(str(world))['state_targets'] == expected
    assert len(calls) == 1


def test_damaged_current_targets_keep_saved_chronicle_readable(world):
    event(world, 'rename', 15, target='cities:C1', name='Old Harbour')
    before = (world / 'historical_map.json').read_bytes()
    (world / 'world_lore.json').write_text('{broken', encoding='utf-8')
    data = load_historical_map(str(world))
    assert data['eras'][0]['events'][0]['state_changes'][0]['name'] == 'Old Harbour'
    assert data['state_targets'] == {}
    assert 'unavailable' in data['state_target_error']
    assert (world / 'historical_map.json').read_bytes() == before
    assert HistoricalState(str(world), 15).metadata['status'] == 'unavailable'


def book(world, *, year=60, branch='canon', text='Highport belongs to Kingdom of the Vale.\n', target='cities:C1'):
    create_book(str(world),'History')
    create_chapter(str(world),'History','Scene',markdown=text)
    update_manuscript(str(world), {'action':'set_scene','book':'History','chapter':'Scene','scene':'open',
                                 'details':{'year':year,'history_branch':branch,'day':150,'location_id':target}})


def test_dated_continuity_keeps_present_day_gazetteer_unchanged(world):
    from world.gazetteer import build_gazetteer_index

    eras = saved_run(world)
    eras['towns'][0]['id'] = 'historical-only'
    save(world / 'history_eras.json', eras)
    apply_to_chronicle(str(world))
    book(world)
    original = copy.deepcopy(build_gazetteer_index(str(world)))
    assert 'cities:historical-only' not in {row['id'] for row in original['entries']}
    report = continuity_report(str(world), 'History')
    assert report['chapters'][0]['historical_context']
    assert build_gazetteer_index(str(world)) == original


def test_unknown_past_does_not_inherit_current_owners_routes_or_language(world):
    current = solve_travel_route(str(world),'C1','s1')
    dated = solve_travel_route(str(world),'C1','s1',year=60)
    assert current['history']['status'] == 'current'
    assert dated['history']['status'] == 'unknown' and dated['border_crossings'] == 0 and dated['road_share'] == 0
    assert dated['tolls'] is None and dated['market_stops'] == []
    out = scene_context(str(world),'cities:C1',day=150,year=60)
    assert out['people']['facts'] == {'Realm':'Unknown in this year'}
    assert out['weather'] and out['date']['day'] == 150
    book(world)
    report = continuity_report(str(world),'History')
    assert not report['chapters'][0]['complete']
    assert next(row for row in report['chapters'][0]['coverage'] if row['id'] == 'historical_state')['status'] == 'unavailable'
    assert not [row for row in report['chapters'][0]['scene_issues'] if row['kind'] == 'realm']


def test_acceptance_captures_owner_names_settlements_and_range(world):
    saved_run(world)
    before = HistoricalState(str(world),60)
    assert before.metadata['status'] == 'unknown'
    preview = HistoricalState(str(world),60,PREVIEW)
    assert preview.metadata['basis'] == 'generated_preview' and preview.place_facts('C1')['realm'] == 'Saltmere League'
    accepted = apply_to_chronicle(str(world))
    assert accepted['state_key'] and (world / STATE_DIR / (accepted['state_key'] + '.json')).is_file()
    assert HistoricalState(str(world),49).place_facts('C1')['realm'] == 'Kingdom of the Vale'
    assert HistoricalState(str(world),50).place_facts('C1')['realm'] == 'Saltmere League'
    assert HistoricalState(str(world),4).place('t1')['presence'] == 'absent'
    assert HistoricalState(str(world),40).place('t1')['name'] == 'New Town'
    assert HistoricalState(str(world),70).place('t1')['presence'] == 'absent'
    assert HistoricalState(str(world),100).metadata['status'] == 'unknown'


def test_rerun_cannot_rewrite_an_accepted_branch(world):
    saved_run(world)
    accepted = apply_to_chronicle(str(world))['state_key']
    branched = update_historical_map(str(world), {'action':'create_branch','title':'Another line'})['branch_id']
    snapshot = (world / STATE_DIR / (accepted + '.json')).read_bytes()
    saved_run(world,variant=1)
    assert HistoricalState(str(world),60).place_facts('C1')['realm'] == 'Saltmere League'
    assert HistoricalState(str(world),60,PREVIEW).place_facts('C1')['realm'] == 'Kingdom of the Vale'
    apply_to_chronicle(str(world))
    assert HistoricalState(str(world),60).place_facts('C1')['realm'] == 'Kingdom of the Vale'
    assert HistoricalState(str(world),60,branched).place_facts('C1')['realm'] == 'Saltmere League'
    assert (world / STATE_DIR / (accepted + '.json')).read_bytes() == snapshot
    update_historical_map(str(world), {'action':'adopt_branch','branch_id':branched})
    assert HistoricalState(str(world),60).place_facts('C1')['realm'] == 'Saltmere League'


def test_authored_foundation_rename_end_and_temporary_owner_are_explicit(world):
    event(world,'found',10,target='t1')
    event(world,'rename',20,target='t1',name='North Gate')
    event(world,'end',30,target='t1')
    polygon = {'type':'area','coordinates':[[-95,50],[-55,50],[-55,10],[-95,10]]}
    event(world,'owner',10,realm='C2',until=20,geometry=polygon)
    assert HistoricalState(str(world),9).place('t1')['presence'] == 'absent'
    assert HistoricalState(str(world),10).place('t1')['presence'] == 'present'
    assert HistoricalState(str(world),20).place('t1')['name'] == 'North Gate'
    assert HistoricalState(str(world),30).place('t1')['presence'] == 'absent'
    assert HistoricalState(str(world),10).place_facts('C1')['realm'] == 'The Sea Compact'
    assert HistoricalState(str(world),20).place_facts('C1')['realm_known'] is False
    assert 't1' not in {row['id'] for row in travel_places(str(world),year=30)['places']}
    with pytest.raises(ValueError,match='did not stand'):
        solve_travel_route(str(world),'C1','t1',year=30)


def test_pending_proposal_changes_neither_routing_nor_context_until_accepted(world):
    result = event(world,'found',10,target='t1',status='generated_proposal')
    assert HistoricalState(str(world),9).place('t1')['presence'] == 'unknown'
    assert HistoricalState(str(world),9).metadata['ignored_proposals'] == 1
    update_historical_map(str(world), {'action':'accept_proposal','era_id':result['active_era_id'],
                                      'event_id':result['eras'][0]['events'][0]['id']})
    assert HistoricalState(str(world),9).place('t1')['presence'] == 'absent'


def test_historical_rail_opening_and_closure_control_the_actual_solver(world):
    catalog = travel_places(str(world))['places']
    a,b = (next(row for row in catalog if row['id'] == pid) for pid in ('C1','s1'))
    line = {'type':'line','coordinates':[[a['lon'],a['lat']],[b['lon'],b['lat']]]}
    event(world,'open',10,target='old-rail',name='Old Railway',geometry=line)
    event(world,'close',20,target='old-rail')
    route = solve_travel_route(str(world),'C1','s1',mode='rail',year=10)
    assert route['rail_share'] > .5 and route['year'] == 10 and route['history']['transport'] == 'partial'
    for year in (9,20):
        with pytest.raises(ValueError,match='railway'):
            solve_travel_route(str(world),'C1','s1',mode='rail',year=year)


def test_alternate_branch_and_deleted_branch_do_not_fall_back_to_canon(world):
    event(world,'found',10,target='t1')
    branch = update_historical_map(str(world), {'action':'create_branch','title':'Earlier town'})['branch_id']
    # Replace the copied foundation on this branch.
    data = load_historical_map(str(world))
    eid = data['eras'][0]['events'][0]['id']
    update_historical_map(str(world), {'action':'delete_event','era_id':data['active_era_id'],'event_id':eid})
    event(world,'found',1,target='t1')
    assert HistoricalState(str(world),5,branch).place('t1')['presence'] == 'present'
    assert HistoricalState(str(world),5).place('t1')['presence'] == 'absent'
    update_historical_map(str(world), {'action':'delete_branch','branch_id':branch})
    assert HistoricalState(str(world),5,branch).metadata['status'] == 'unavailable'
    with pytest.raises(ValueError,match='no longer exists'):
        solve_travel_route(str(world),'C1','s1',year=5,history_branch=branch)


def test_scene_context_checks_and_show_route_share_departure_year_branch_and_duration(world):
    saved_run(world)
    apply_to_chronicle(str(world))
    create_book(str(world),'Journey')
    for title,year,target in [('Before',49,'cities:C1'),('After',50,'cities:s1')]:
        create_chapter(str(world),'Journey',title,markdown='The journey continued.\n')
        update_manuscript(str(world), {'action':'set_scene','book':'Journey','chapter':title,'scene':'open',
            'details':{'year':year,'day':150,'hour':4,'pov':'Mara','location_id':target,'travel_mode':'horse',
                       'travel_profile':'safer','travel_party_size':13,'travel_season':'midwinter','history_branch':'canon'}})
    context = scene_context(str(world),'cities:s1',book='Journey',chapter='After',scene='open')
    report = continuity_report(str(world),'Journey')
    journey = report['chapters'][1]['journeys'][0]
    assert journey['params']['year'] == context['travel']['route']['year'] == 49
    route = solve_travel_route(str(world),'C1','s1',mode='horse',year=49,profile='safer',party_size=13,season='midwinter')
    assert journey['travel_days'] == context['travel']['estimates'][0]['days'] == route['travel_days']
    assert context['history']['year'] == 50 and 'departure year' in journey['history_note']


def test_dated_realm_claim_uses_historical_owner_and_unknowns_stay_quiet(world):
    saved_run(world)
    apply_to_chronicle(str(world))
    book(world)
    report = continuity_report(str(world),'History')
    realm, = [row for row in report['chapters'][0]['scene_issues'] if row['kind'] == 'realm']
    assert realm['confidence'] == 'high' and 'Saltmere League' in realm['world']
    update_manuscript(str(world), {'action':'set_scene','book':'History','chapter':'Scene','scene':'open','details':{'year':49}})
    assert not [row for row in continuity_report(str(world),'History')['chapters'][0]['scene_issues'] if row['kind'] == 'realm']


def test_accepted_state_damage_and_changed_ground_are_unavailable(world):
    saved_run(world)
    key = apply_to_chronicle(str(world))['state_key']
    path = world / STATE_DIR / (key + '.json')
    original = path.read_bytes()
    data = json.loads(original)
    data['eras']['owners']['initial'][0] = 1
    save(path,data)
    assert HistoricalState(str(world),49).metadata['status'] == 'unavailable'
    path.write_bytes(original)
    with np.load(world / 'world_data.npz') as archive:
        arrays = {name:archive[name] for name in archive.files}
    arrays['realm'][10,20] = 1
    np.savez_compressed(world / 'world_data.npz',**arrays)
    assert HistoricalState(str(world),49).metadata['status'] == 'unavailable'


def test_historical_only_settlement_can_be_routed_contextualised_and_handed_off(world):
    event(world,'found',10,name='Earlier Town',geometry={'type':'point','coordinates':[-75,20]})
    row = next(row for row in travel_places(str(world),year=10)['places'] if row['name'] == 'Earlier Town')
    route = solve_travel_route(str(world),'C1',row['id'],year=10)
    assert route['end']['id'] == row['id']
    context = scene_context(str(world),f"cities:{row['id']}",year=10,day=150)
    assert context['entry']['name'] == 'Earlier Town'
    review = review_scene_start(str(world),f"cities:{row['id']}",year=10)
    started = start_scene(str(world), {'place_id':review['place']['id'],'place_fingerprint':review['place_fingerprint'],
        'book':'Earlier','chapter':'Arrival','new_book':True,'new_chapter':True,'details':{'year':10,'history_branch':'canon'}})
    assert read_chapter(str(world),'Earlier','Arrival')['scenes'][0]['history_branch'] == 'canon'
    report = continuity_report(str(world),'Earlier')
    assert not any(row['kind'] == 'gone' for row in report['chapters'][0]['scene_issues'])


def test_scene_history_default_and_invalid_new_map_change_leave_source_untouched(world):
    assert normalise_scene({'id':'open'})['history_branch'] == 'canon'
    update_historical_map(str(world), {'action':'add_era','era':{'id':'years','title':'Years'}})
    path = world / 'historical_map.json'
    before = path.read_bytes()
    with pytest.raises(ValueError):
        update_historical_map(str(world), {'action':'save_event','era_id':'years','event':{'state_changes':[{'action':'infer-winner'}]}})
    assert path.read_bytes() == before


def test_dateline_owner_and_unclaimed_are_known_only_in_the_drawn_area(world):
    area = {'type':'area','coordinates':[[170,20],[-170,20],[-170,-20],[170,-20]]}
    event(world,'owner',10,realm='C2',geometry=area)
    state = HistoricalState(str(world),10)
    owners, known = state.realm_grid(36,72)
    assert known[18,0] and known[18,-1] and owners[18,0] == owners[18,-1]
    assert not known[18,36]
    event(world,'owner',20,realm='unclaimed',geometry=area)
    owners, known = HistoricalState(str(world),20).realm_grid(36,72)
    assert known[18,0] and owners[18,0] == -1


@pytest.mark.parametrize(('points', 'count'), [
    ([[-180, 70], [180, 70], [180, 90], [-180, 90]], 288),
    ([[-170, 70], [170, 70], [170, 90], [-170, 90]], 272),
    ([[-135, 70], [-45, 70], [45, 70], [135, 70]], 288),
    ([[-135, -70], [-45, -70], [45, -70], [135, -70]], 288),
    ([[170, 20], [-170, 20], [-170, -20], [170, -20]], 32),
    ([[-170, 20], [-60, 20], [60, 20], [170, 20],
      [170, -20], [60, -20], [-60, -20], [-170, -20]], 544),
])
def test_owner_polygons_cover_wide_bands_poles_and_dateline(world, points, count):
    event(world, 'owner', 10, realm='C2', geometry={'type': 'area', 'coordinates': points})
    owners, known = HistoricalState(str(world), 10).realm_grid(36, 72)
    assert known.sum() == count
    assert np.all(owners[known] == 1)
    from world.historical_state import _polygon
    for offset in range(len(points)):
        rotated = points[offset:] + points[:offset]
        np.testing.assert_array_equal(_polygon(rotated, 36, 72), known)
        np.testing.assert_array_equal(_polygon(rotated[::-1], 36, 72), known)
        np.testing.assert_array_equal(_polygon(rotated + rotated[:1], 36, 72), known)


def test_legacy_rename_chain_and_ending_use_the_same_date_boundaries_as_context(world):
    era = update_historical_map(str(world), {'action':'add_era','era':{'title':'Changes','start_year':0}})['active_era_id']
    for year,old,new in [(20,'Before','Highport'),(40,'Highport','Latest')]:
        update_historical_map(str(world), {'action':'save_event','era_id':era,'event':{
            'title':new,'year':year,'renames':[{'from':old,'to':new}]}})
    update_historical_map(str(world), {'action':'save_event','era_id':era,'event':{
        'title':'The city fell','year':50,'ends':['Latest']}})
    assert [HistoricalState(str(world),year).place('C1')['name'] for year in (19,20,39,40)] == ['Before','Highport','Highport','Latest']
    book(world,year=50,text='The road ended here.\n')
    gone = [row for row in continuity_report(str(world),'History')['chapters'][0]['scene_issues'] if row['kind'] == 'gone']
    assert len(gone) == 1 and 'Latest' in gone[0]['message']
    assert scene_context(str(world),'cities:C1',year=50)['history']['place']['presence'] == 'absent'


def test_accepted_state_and_alternate_scene_survive_cleanup_backup_and_transfer(world,tmp_path):
    import base64
    import zipfile
    from studio_routes.world_actions import post_writing_import
    from world.manifest import record_revision
    from world.manuscript import export_book
    from world.project_backup import export_project_backup, import_project_backup
    from world.storage import classify_path, plan_cleanup, apply_cleanup
    saved_run(world)
    key = apply_to_chronicle(str(world))['state_key']
    branch = update_historical_map(str(world), {'action':'create_branch','title':'Kept history'})['branch_id']
    book(world,branch=branch)
    record_revision(str(world),kind='fixture',label='Historical fixture')
    path = world / STATE_DIR / (key + '.json')
    original = path.read_bytes()
    assert classify_path(f'{STATE_DIR}/{key}.json') == 'authored'
    apply_cleanup(plan_cleanup(str(world.parent),world_ids=[world.name],categories=['derived_cache']),
                  worlds_root=str(world.parent))
    assert path.read_bytes() == original
    archive = export_project_backup(str(world))
    with zipfile.ZipFile(archive) as zipped:
        assert f'project/{STATE_DIR}/{key}.json' in zipped.namelist()
    destination = tmp_path / 'restored'
    destination.mkdir()
    restored = destination / import_project_backup(archive,str(destination))['world_id']
    assert HistoricalState(str(restored),60,branch).place_facts('C1')['realm'] == 'Saltmere League'
    assert read_chapter(str(restored),'History','Scene')['scenes'][0]['history_branch'] == branch
    transfer = export_book(str(world),'History','scrivener')
    request = {'filename':'History.zip','source':'scrivener','create_book':True,'book_title':'Returned',
               'data_url':'data:application/zip;base64,' + base64.b64encode(Path(transfer['path']).read_bytes()).decode()}
    imported = post_writing_import('fixture',str(restored),request,None)
    assert imported.status == 201, imported.body
    assert read_chapter(str(restored),'Returned','Scene')['scenes'][0]['history_branch'] == branch
    assert scene_context(str(restored),'cities:C1',book='Returned',chapter='Scene',scene='open')['history']['basis'] == 'alternate'


def test_foreign_history_is_unresolved_even_when_the_physical_places_match(world,tmp_path):
    from world.manuscript import export_book
    from world.writing_interchange import prepare_writing_file
    from world.manuscript.transfer import bind_transfer_places
    event(world,'found',10,target='t1')
    book(world,year=10)
    transfer = export_book(str(world),'History','scrivener')
    prepared = prepare_writing_file(Path(transfer['path']).read_bytes(),'History.zip','scrivener')
    other = build_world(tmp_path / 'another')
    bind_transfer_places(str(other),prepared)
    scene = prepared['sections'][0]['scenes'][0]
    assert scene['history_branch'] == 'unresolved:canon'
    assert HistoricalState(str(other),10,scene['history_branch']).metadata['status'] == 'unavailable'
    assert 'history' in prepared['warnings'][0]


def test_alternate_and_flashback_scenes_do_not_advance_the_canon_viewpoint_chain():
    from world.manuscript.journeys import predecessors, elapsed_days
    a = {'id':'a','pov':'Mara','location_id':'cities:C1','day':399,'year':2,'hour':20,'history_branch':'canon'}
    other = {**a,'id':'other','day':1,'year':9,'history_branch':'alternate'}
    flashback = {**a,'id':'flashback','day':1,'year':1,'chronology':'flashback'}
    b = {**a,'id':'b','day':2,'year':3,'hour':4,'location_id':'cities:s1'}
    previous = predecessors([('First',[a,other,flashback]),('Next',[b])])
    assert previous['First']['other'] is None and previous['First']['flashback'] is None
    assert previous['Next']['b']['id'] == 'a'
    assert elapsed_days(a,b,400,24) == pytest.approx(3 - 16/24)


def test_malformed_preview_parcels_are_unavailable_without_zero_day_fallback(world):
    saved_run(world)
    np.savez_compressed(world / 'history_parcels.npz',labels=np.full((36,72),10,np.int32))
    assert HistoricalState(str(world),60,PREVIEW).metadata['status'] == 'unavailable'
    with pytest.raises(ValueError,match='ownership'):
        solve_travel_route(str(world),'C1','s1',year=60,history_branch=PREVIEW)


def test_native_snapshot_keeps_a_one_cell_owner_at_a_settlement(world):
    from world.history_parcels import parcel_labels
    # Enlarge the fixture's saved source, then put one historical owner at C1.
    # Sampling at the old 480-cell width would miss this cell altogether.
    with np.load(world / 'world_data.npz') as data:
        arrays = {key: np.repeat(np.repeat(data[key], 20, axis=0), 20, axis=1) for key in data.files}
    np.savez_compressed(world / 'world_data.npz', **arrays)
    eras = saved_run(world, variant=1)
    eras['owners']['changes'] = []
    save(world / 'history_eras.json', eras)
    labels = np.where(arrays['land'], 0, -1).astype(np.int32)
    city = next(row for row in travel_places(str(world))['places'] if row['id'] == 'C1')
    h, w = labels.shape
    r, c = int((90-city['lat']) / 180*h), int((city['lon']+180) / 360*w) % w
    labels[r, c] = 1
    np.savez_compressed(world / 'history_parcels.npz', labels=labels)
    assert HistoricalState(str(world), 60, PREVIEW).place_facts('C1')['realm'] == 'Saltmere League'
    result = apply_to_chronicle(str(world))
    path = world / STATE_DIR / (result['state_key'] + '.json')
    snapshot = json.loads(path.read_text())
    assert snapshot['schema_version'] == 2 and isinstance(snapshot['labels'], dict)
    np.testing.assert_array_equal(parcel_labels(snapshot['labels']), labels)
    state = HistoricalState(str(world), 60)
    assert state.place_facts('C1')['realm'] == 'Saltmere League'
    owners, known = state.realm_grid(h, w)
    np.testing.assert_array_equal(owners, labels)
    np.testing.assert_array_equal(known, labels >= 0)
    assert path.stat().st_size < 100_000
    # The immutable-state digest must cover the compressed labels too.
    snapshot['labels']['data'] = snapshot['labels']['data'][:-4] + 'AAAA'
    save(path, snapshot)
    assert HistoricalState(str(world), 60).metadata['status'] == 'unavailable'


def test_legacy_nested_list_snapshot_is_still_readable(world):
    import hashlib
    from world.historical_state import _snapshot_owners
    saved_run(world)
    result = apply_to_chronicle(str(world))
    path = world / STATE_DIR / (result['state_key'] + '.json')
    data = json.loads(path.read_text())
    labels, owners = _snapshot_owners(data, 60)
    data.update(schema_version=1, labels=labels.tolist())
    np.testing.assert_array_equal(_snapshot_owners(data, 60)[1], owners)
    raw = json.dumps(data, sort_keys=True, separators=(',', ':'), ensure_ascii=False).encode()
    old_key = hashlib.sha256(raw).hexdigest()
    (world / STATE_DIR / (old_key + '.json')).write_bytes(raw)
    # Replace only the reference to model an accepted pre-upgrade state.
    map_path = world / 'historical_map.json'
    map_path.write_text(map_path.read_text().replace(result['state_key'], old_key))
    assert HistoricalState(str(world), 60).place_facts('C1')['realm'] == 'Saltmere League'


def test_saved_route_alignment_and_historical_target_choices_survive_current_edits(world):
    from world.historical_state import map_targets
    catalog = travel_places(str(world))['places']
    a,b = (next(row for row in catalog if row['id'] == pid) for pid in ('C1','s1'))
    line = {'type':'line','coordinates':[[a['lon'],a['lat']],[b['lon'],b['lat']]]}
    event(world,'open',10,name='First railway',geometry=line)
    before = solve_travel_route(str(world),'C1','s1',mode='rail',year=10)
    event(world,'found',10,name='Earlier Town',geometry={'type':'point','coordinates':[-75,20]})
    targets = map_targets(str(world))
    assert any(row['title'] == 'Earlier Town' for row in targets['settlements'])
    assert any(row['title'] == 'First railway' for row in targets['routes'])
    features = json.loads((world / 'world_features.geojson').read_text())
    features['features'] = [row for row in features['features'] if (row.get('properties') or {}).get('type') != 'road']
    save(world / 'world_features.geojson',features)
    after = solve_travel_route(str(world),'C1','s1',mode='rail',year=10)
    assert after['route'] == before['route'] and after['travel_days'] == before['travel_days']


def test_a_journey_into_a_new_year_travels_each_leg_on_its_years_borders(world):
    """Kingdom of the Vale loses its ground to Saltmere League in year 50. A
    ride from C1 to s1 setting out in 49 crosses their border; one whose
    year turns on its first day rides 50's borders from there and crosses
    none, and one that arrives before the year turns is 49's throughout."""
    saved_run(world)
    apply_to_chronicle(str(world))
    whole = solve_travel_route(str(world), 'C1', 's1', mode='horse', year=49)
    assert whole['border_crossings'] == 1 and whole['year_legs'] is None
    turned = solve_travel_route(str(world), 'C1', 's1', mode='horse', year=49, year_turns=[(1.0, 50)])
    assert [leg['year'] for leg in turned['year_legs']] == [49, 50]
    assert turned['arrival_year'] == 50 and turned['border_crossings'] == 0
    assert turned['year_legs'][1]['from_day'] >= 1.0
    assert sum(leg['travel_days'] for leg in turned['year_legs']) == pytest.approx(turned['travel_days'], abs=0.2)
    assert turned['route']['coordinates'][0] == whole['route']['coordinates'][0]
    assert turned['route']['coordinates'][-1] == whole['route']['coordinates'][-1]
    late = solve_travel_route(str(world), 'C1', 's1', mode='horse', year=49,
                              year_turns=[(whole['travel_days'] + 5, 50)])
    assert late['year_legs'] is None and late['border_crossings'] == 1 and late['arrival_year'] == 49


def test_a_travel_journey_given_a_departure_day_turns_at_new_year(world):
    """The Travel tab's departure day: a ride that sets out on the last day
    of 49 rides 50's borders from the next day, as one given that turn does;
    one that sets out on 49's first day arrives before the year turns."""
    from world.travel import departure_day_of_year
    saved_run(world)
    apply_to_chronicle(str(world))
    _day, year_days = departure_day_of_year(str(world), 1)
    last = solve_travel_route(str(world), 'C1', 's1', mode='horse', year=49, departure_day=int(year_days))
    turned = solve_travel_route(str(world), 'C1', 's1', mode='horse', year=49,
                                year_turns=[(year_days - int(year_days) + 1.0, 50)])
    assert last['departure_day'] == int(year_days)
    assert [(leg['year'], leg['travel_days']) for leg in last['year_legs']] == \
        [(leg['year'], leg['travel_days']) for leg in turned['year_legs']]
    first = solve_travel_route(str(world), 'C1', 's1', mode='horse', year=49, departure_day=1)
    assert first['year_legs'] is None and first['arrival_year'] == 49 and first['departure_day'] == 1
    # Undated, the day is kept but the world has no years to turn.
    assert solve_travel_route(str(world), 'C1', 's1', mode='horse', departure_day=5)['year_legs'] is None
    for bad in (0, year_days + 2, 'soon'):
        with pytest.raises(ValueError):
            solve_travel_route(str(world), 'C1', 's1', mode='horse', year=49, departure_day=bad)


def test_the_years_a_journey_runs_into_are_counted_from_its_departure_day():
    from world.manuscript.journeys import year_turns
    assert year_turns(300, 49, 50, 360) == [(61.0, 50)]
    assert year_turns(300, 49, 51, 360) == [(61.0, 50), (421.0, 51)]
    assert year_turns(300, 49, 49, 360) is None
    assert year_turns(None, 49, 50, 360) is None and year_turns(300, None, 50, 360) is None
    assert len(year_turns(1, 0, 100, 360)) == 3


def test_a_scene_journey_across_the_new_year_reads_each_years_leg(world):
    """Mara leaves Aldhaven late in 49 and reaches Seamark in 50: the
    continuity check and the scene's context split the ride at the new year
    and read each leg in its own year, the same legs in both."""
    saved_run(world)
    apply_to_chronicle(str(world))
    create_book(str(world), 'Journey')
    for title, year, day, target in [('Before', 49, 300, 'cities:C1'), ('After', 50, 200, 'cities:s1')]:
        create_chapter(str(world), 'Journey', title, markdown='The journey continued.\n')
        update_manuscript(str(world), {'action': 'set_scene', 'book': 'Journey', 'chapter': title, 'scene': 'open',
            'details': {'year': year, 'day': day, 'pov': 'Mara', 'location_id': target,
                        'travel_mode': 'horse', 'history_branch': 'canon'}})
    context = scene_context(str(world), 'cities:s1', book='Journey', chapter='After', scene='open')
    journey = continuity_report(str(world), 'Journey')['chapters'][1]['journeys'][0]
    years = [(leg['year'], leg['travel_days']) for leg in journey['year_legs']]
    assert [year for year, _days in years] == [49, 50]
    assert years == [(leg['year'], leg['travel_days']) for leg in context['travel']['year_legs']]
    assert journey['history_note'].startswith('Each year of this journey')
