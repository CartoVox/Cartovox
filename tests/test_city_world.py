"""A world's cities seen from the world (Delta V15, Workstream E).

world/city_names.py, world/city_world.py and the places they reach: the
gazetteer, the World map's town plans, rebuild follow, backups and scenes.
"""
import copy
import json
import zipfile

import pytest

from city_node import run
from studio_routes.cities import dispatch_city_route
from studio_routes.registry import dispatch_exact_route
from studio_routes.world_actions import dispatch_world_action_route
from studio_routes.world_read import dispatch_world_read_route
from tests.professionalization_world import build_professionalization_world
from world import city_document, city_world, gazetteer
from world.city_names import blank_city_names, city_names


@pytest.fixture(scope='module')
def body():
    """An existing single-chunk city, including its original district and name keys."""
    return run("""
const generated=await wholeTown({version:1,recipe:recipeFor(2500),name:'Westhaven',
 site:{world_id:'w',place_id:'C1',region_id:null,level:'world',lonlat:[0,0],north_rad:0,source_cell_m:null}});
out(await doc.packForSave(generated));
""")


@pytest.fixture
def world(tmp_path, monkeypatch, body):
    monkeypatch.setenv('CARTOVOX_DATA_DIR', str(tmp_path / 'data'))
    folder = build_professionalization_world(tmp_path)
    saved = dispatch_city_route('POST', '/api/cities', worlds_root=str(folder.parent),
                                body={**copy.deepcopy(body), 'world_id': folder.name, 'place_id': 'C1'})
    assert saved.status == 201, saved.body
    return folder


FEATURES = [{'id': 'd1', 'kind': 'district', 'type': 'docks'},
            {'id': 'd1:bridge:0', 'kind': 'bridge'},
            {'id': 'g1', 'kind': 'gate', 'toward': 'Eastmere'},
            {'id': 'd1:building:3', 'kind': 'landmark', 'type': 'temple'},
            {'id': 'sea-1', 'kind': 'water', 'class': 'sea'},
            *({'id': f'd1:street:{i}', 'kind': 'street', 'class': 'lane'} for i in range(40))]


def test_names_are_the_places_own_stable_and_never_repeat(world):
    first = city_names(str(world), 'C1', FEATURES)
    again = city_names(str(world), 'C1', list(reversed(FEATURES)))
    assert first['names'] == again['names']
    assert len(set(first['names'].values())) == len(FEATURES)
    # Water the world left unnamed on the city's sheet is named as a bay of its sea.
    assert first['names']['sea-1'].split()[-1] in ('Bay', 'Sound', 'Roads', 'Haven')
    assert first['culture']['realm'] == 'Westreach'
    taken = {'westhaven', 'eastmere', 'westreach', 'eastmark'}
    assert not taken & {name.casefold() for name in first['names'].values()}
    other = city_names(str(world), 's1', FEATURES)
    assert other['names'] != first['names']
    chosen = city_names(str(world), 'C1', FEATURES, tongue_id='qadir')
    assert chosen['tongue'] == {'id': 'qadir', 'label': 'Qadir', 'source': 'chosen'}
    assert chosen['names'] != first['names']
    blank = blank_city_names(FEATURES[:5], seed=7)
    assert blank['tongue']['source'] == 'the default family'
    assert blank == blank_city_names(FEATURES[:5], seed=7)
    with pytest.raises(ValueError):
        city_names(str(world), 'C1', [{'id': 'x', 'kind': 'moat'}])


def test_the_names_routes(world):
    answer = dispatch_world_action_route(f'/api/worlds/{world.name}/city-names', worlds_root=str(world.parent),
                                         body={'place_id': 'C1', 'features': FEATURES[:3]})
    assert answer.status == 200, answer.body
    assert set(answer.body['names']) == {'d1', 'd1:bridge:0', 'g1'}
    missing = dispatch_world_action_route(f'/api/worlds/{world.name}/city-names', worlds_root=str(world.parent),
                                          body={'place_id': 'nowhere', 'features': FEATURES[:3]})
    assert missing.status == 404
    blank = dispatch_exact_route('POST', '/api/city-names', body={'features': FEATURES[:2], 'seed': 3,
                                                                    'tongue_id': 'shen'})
    assert blank.status == 200 and blank.body['tongue']['id'] == 'shen'


def _name_the_city(world):
    folder = world / 'cities' / 'C1'
    header = city_document.read_header(folder)
    names = city_names(str(world), 'C1', FEATURES)['names']
    city_document.save('C1', {'document': header, 'base_revision': header['revision'],
                              'names': {'version': 1, 'names': names}}, world_dir=str(world))
    return names


def test_the_dossier_says_what_the_document_holds(world):
    names = _name_the_city(world)
    header = city_document.read_header(world / 'cities' / 'C1')
    answer = dispatch_world_read_route(f'/api/worlds/{world.name}/places/C1/city', query={},
                                       worlds_root=str(world.parent))
    assert answer.status == 200, answer.body
    city = answer.body['city']
    figures = city['stats']
    assert figures['population']['placed'] == header['population']['placed']
    assert sum(row['people'] for row in figures['districts']) == header['population']['placed']
    assert figures['buildings'] == header['stats']['buildings']
    assert figures['bridges'] == len(header['plan']['bridges'])
    assert figures['districts'][0]['name'] == names['d1']
    assert dispatch_world_read_route(f'/api/worlds/{world.name}/places/s1/city', query={},
                                     worlds_root=str(world.parent)).body == {'city': None}

    dossier = gazetteer.build_gazetteer_entry(str(world), 'cities:C1')
    section = next(row for row in dossier['sections'] if row and row['id'] == 'city')
    facts = {row['label']: row['value'] for row in section['facts']}
    assert facts['Buildings'] == f"{header['stats']['buildings']:,}"
    assert dossier['city']['stats'] == figures
    linked = [row for row in dossier['related'] if row['kind'] == 'cityplaces']
    assert {row['name'] for row in linked} == {names[key] for key in ('d1', 'd1:bridge:0', 'g1', 'd1:building:3')}

    index = gazetteer.build_gazetteer_index(str(world))
    entries = [row for row in index['entries'] if row['kind'] == 'cityplaces']
    assert len(entries) == 4, 'streets stay in their city; quarters, gates, bridges and landmarks are entries'
    quarter = gazetteer.build_gazetteer_entry(str(world), 'cityplaces:C1~d1')
    assert quarter['name'] == names['d1']
    assert any(row['id'] == 'cities:C1' for row in quarter['related'])


def test_the_world_map_draws_the_city_document_in_place_of_other_plans(world):
    from world.town_plans import plan_drawing, plans_index
    index = plans_index(str(world))
    row = next(plan for plan in index['plans'] if plan['id'] == 'C1')
    assert row['source'] == 'city_document' and row['plan'] == 'city:C1'
    assert 'C1' not in {item[0] for item in index['unplanned']}
    drawing = plan_drawing(str(world), row['plan'])
    header = city_document.read_header(world / 'cities' / 'C1')
    assert drawing['extent']['width'] == header['frame']['extent'][2]
    assert drawing['footprint_m'] > 0


def test_a_rebuild_marks_the_ground_old_and_the_author_reads_it_again(world):
    folder = world / 'cities' / 'C1'
    header = city_document.read_header(folder)
    # The city read its ground from the world at revision r1 (its recipe's world context says so).
    header['recipe']['worldContext'] = {'source': {'revision': 'r1'}}
    header = city_document.save('C1', {'document': header, 'base_revision': header['revision']},
                                world_dir=str(world))
    manifest = json.loads((world / 'world.json').read_text())
    manifest['active_revision'] = 'r1'
    (world / 'world.json').write_text(json.dumps(manifest))
    assert not city_world.ground_state(str(world), header)['stale']
    manifest['active_revision'] = 'r2'
    (world / 'world.json').write_text(json.dumps(manifest))
    assert city_world.ground_state(str(world), header)['reasons'] == ['rebuilt']
    fresh = dispatch_world_action_route(f'/api/worlds/{world.name}/city-ground', worlds_root=str(world.parent),
                                        body={'place_id': 'C1'})
    assert fresh.status == 200, fresh.body
    after = fresh.body['document']
    assert not fresh.body['ground']['stale']
    assert after['revision'] == header['revision'] + 1
    assert [d['sha256'] for d in after['plan']['districts']] == [d['sha256'] for d in header['plan']['districts']]


def test_the_ground_read_again_can_be_put_back(world):
    """A river that had moved ran under the streets after the ground was read
    again, with no way back; and a city sited off its place's record still
    read as moved, so the page went on asking."""
    folder = world / 'cities' / 'C1'
    header = city_document.read_header(folder)
    site = {**(header['frame'].get('site') or {}), 'recorded_lonlat': [170.0, 80.0]}
    header = city_document.save('C1', {'document': {**header, 'frame': {**header['frame'], 'site': site}},
                                       'base_revision': header['revision']}, world_dir=str(world))
    before = city_document.read(folder), city_document.read_terrain(folder)
    route = f'/api/worlds/{world.name}/city-ground'
    assert city_world.place_city(str(world), 'C1')['ground']['reasons'] == ['moved']
    fresh = dispatch_world_action_route(route, worlds_root=str(world.parent), body={'place_id': 'C1'})
    assert fresh.status == 200, fresh.body
    assert not fresh.body['ground']['stale']
    assert city_world.place_city(str(world), 'C1')['ground']['previous']
    back = dispatch_world_action_route(route, worlds_root=str(world.parent),
                                       body={'place_id': 'C1', 'restore': True})
    assert back.status == 200, back.body
    after = city_document.read(folder)
    assert city_document.read_terrain(folder) == before[1]
    assert after['water'] == before[0]['water']
    assert after['document']['frame'] == before[0]['document']['frame']
    assert after['document']['terrain'] == before[0]['document']['terrain']
    assert not city_world.place_city(str(world), 'C1')['ground']['previous']
    assert dispatch_world_action_route(route, worlds_root=str(world.parent),
                                       body={'place_id': 'C1', 'restore': True}).status == 400


def test_a_city_follows_its_town_to_a_new_number(world):
    names = {'C1': 'Westhaven', 'C2': 'Eastmere'}
    moves = city_world.plan_moves(str(world), lambda ident: ('move', 'C2') if ident == 'C1' else ('keep', ident),
                                  names.get)
    assert moves == [{'was': 'C1', 'now': 'C2', 'fate': 'move', 'name_was': 'Westhaven'}]
    report = city_world.apply_moves(str(world), moves, {'C2': 'Newhaven'})
    assert report['moved'] == ['C1 → C2'] and report['renamed'] == ['Westhaven → Newhaven']
    header = city_document.read_header(world / 'cities' / 'C2')
    assert header['id'] == 'C2' and header['frame']['site']['place_id'] == 'C2' and header['name'] == 'Newhaven'
    assert not (world / 'cities' / 'C1').exists()
    gone = city_world.plan_moves(str(world), lambda ident: ('release', None))
    city_world.apply_moves(str(world), gone)
    assert not (world / 'cities' / 'C2').exists()
    assert len(list((world / 'cities' / '.released').iterdir())) == 1


def test_cities_travel_in_the_world_backup_and_the_trash_does_not(world, tmp_path):
    from world.project_backup import export_project_backup
    from world.storage import backup_excludes, classify_path
    assert classify_path('cities/C1/city.json') == 'authored'
    assert backup_excludes('cities/.trash/C1-1/city.json')
    manifest = json.loads((world / 'world.json').read_text())
    manifest['active_revision'] = 'r1'
    (world / 'world.json').write_text(json.dumps(manifest))
    out = export_project_backup(str(world), output_path=str(tmp_path / 'backup.cartovox'))
    with zipfile.ZipFile(out) as archive:
        members = set(archive.namelist())
    assert {'project/cities/C1/city.json', 'project/cities/C1/districts/d1.cvd.gz',
            'project/cities/C1/terrain/height.i16.gz'} <= members


def test_a_scene_references_a_city_and_a_view_and_embeds_nothing():
    from world.scene_projects import clean_city
    assert clean_city({'viewport': {'centre': [10.123, -4], 'mpp': 0.5}}) == {
        'viewport': {'centre': [10.12, -4.0], 'mpp': 0.5}}
    assert clean_city({'city_id': 'city_' + 'a' * 32}) == {'city_id': 'city_' + 'a' * 32}
    for bad in ({'svg': '<svg/>'}, {'city_id': '../x'}, {'viewport': {'centre': [0, 0], 'mpp': 0}}):
        with pytest.raises(ValueError):
            clean_city(bad)


def test_the_settlement_context_sends_the_culture_and_the_city_cap(tmp_path):
    from world.settlement_context import MAX_POPULATION, settlement_context
    world = build_professionalization_world(tmp_path)
    summary = json.loads((world / 'world_summary.json').read_text())
    summary['cradles'][0]['population'] = 3_500_000
    (world / 'world_summary.json').write_text(json.dumps(summary))
    answer = settlement_context(str(world), world.name, 'C1')
    assert answer['recipe']['settlement']['population'] == MAX_POPULATION == 2_000_000
    assert '2,000,000' in answer['context']['population_basis']
    culture = answer['recipe']['worldContext']['culture']
    assert culture['realm_id'] == 'C1' and culture['realm'] == 'Westreach'
    assert isinstance(answer['recipe']['worldContext']['rivers'], list)


def test_a_citys_named_features_are_filed_as_what_they_are():
    """A town's quarters are named on its blocks; squares and harbours carry their own ids."""
    from world.city_world import _feature_kind

    kinds = {fid: _feature_kind(fid, {'d1'}, set()) for fid in (
        'd1', 'd1:block:17', 'square-2', 'harbour-1', 'd1:street:4', 'd1:building:3', 'sea-1')}
    assert kinds == {'d1': 'district', 'd1:block:17': 'district', 'square-2': 'square',
                     'harbour-1': 'quay', 'd1:street:4': 'street', 'd1:building:3': 'landmark',
                     'sea-1': 'water'}


def test_authored_town_is_a_city_site_before_rebuild(tmp_path):
    from world.override import add_story_pin
    from world.settlement_context import catalog, settlement_context

    folder = build_professionalization_world(tmp_path)
    town = {'id': 'edit_town_test_site', 'kind': 'Town', 'name': 'High Cove',
            'lat': 12.375, 'lon': -19.125, 'town_site': True}
    saved = add_story_pin(str(folder), town)
    assert add_story_pin(str(folder), town) == saved
    add_story_pin(str(folder), {**town, 'id': 'edit_plain_marker', 'town_site': False, 'name': 'Gate'})
    rows = catalog(str(folder))['settlements']
    assert any(row['id'] == town['id'] and row['tier'] == 'Town' for row in rows)
    assert not any(row['id'] == 'edit_plain_marker' for row in rows)
    context = settlement_context(str(folder), folder.name, town['id'])['recipe']['worldContext']
    assert (context['source']['lat'], context['source']['lon']) == (town['lat'], town['lon'])


def test_town_plan_selects_the_saved_growth_stage_and_its_lore_date(world):
    from world.town_plans import plan_drawing

    folder = world / 'cities' / 'C1'
    header = city_document.read_header(folder)
    header['plan']['growth'] = {
        'grid': {'cols': 2, 'rows': 1, 'cell_m': 10, 'origin': [0, 0]}, 'cells': 'AAE=',
        'stages': [{'id': 'old-hamlet', 'name': 'Hamlet', 'era': 'old'},
                   {'id': 'old', 'name': 'Market town', 'era': 'old'},
                   {'id': 'new', 'name': 'Suburbs', 'era': 'new'}],
        'entries': [{'kind': 'began', 'year': 812, 'stage': 0},
                    {'kind': 'stage', 'year': 880, 'stage': 1, 'name': 'Market town'},
                    {'kind': 'walls', 'year': 888, 'stage': 1},
                    {'kind': 'stage', 'year': 920, 'stage': 2, 'name': 'Suburbs'}],
    }
    city_document.save('C1', {'document': header, 'base_revision': header['revision']}, world_dir=str(world))
    before = city_document.read_header(folder)
    present = plan_drawing(str(world), 'city:C1')
    assert 'growth' not in present
    for era, k, year in [('old-hamlet', 0, 812), ('old', 1, 880), ('new', 2, 920)]:
        drawing = plan_drawing(str(world), 'city:C1', era=era)
        assert drawing['growth']['stage'] == k
        assert drawing['growth']['stages'][k]['year'] == year
        assert drawing['extent'] == present['extent']
    with pytest.raises(ValueError):
        plan_drawing(str(world), 'city:C1', era='missing')
    assert city_document.read_header(folder) == before


def test_a_kept_person_is_searchable_at_home_in_find_places_and_the_gazetteer(world):
    from world.place_finder import places
    from world.gazetteer import build_gazetteer_index
    header = city_document.read_header(world / 'cities' / 'C1')
    header.setdefault('author', {})['buildings'] = {'abcdef01': {'at': [30, 35], 'occupants': {
        'innkeeper': {'keep': True, 'name': 'Ivy Turnstone'}}}}
    city_document.save('C1', {'document': header, 'base_revision': header['revision']}, world_dir=str(world))
    for rows in [build_gazetteer_index(str(world))['entries'], places(str(world))]:
        assert 'ivy turnstone' in next(p['search'] for p in rows if p['id'] == 'cities:C1')
