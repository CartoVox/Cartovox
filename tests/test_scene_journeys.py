"""Scene cards, findings and Travel measure one journey on the saved world."""
import json

import pytest

from test_gazetteer import build_world
from world import gazetteer as gz
from world.manuscript import create_book, create_chapter, update_manuscript
from world.manuscript.links import continuity_report
from world.manuscript.scene_context import scene_context
from world.manuscript.journeys import elapsed_days
from world.travel import solve_travel_route


@pytest.fixture
def book(tmp_path):
    root = build_world(tmp_path)
    create_book(str(root), 'Journey')
    for title, location in [('Departure', 'cities:C1'), ('Arrival', 'cities:s1')]:
        create_chapter(str(root), 'Journey', title, markdown='The gates were shut.\n')
        update_manuscript(str(root), {'action':'set_scene', 'book':'Journey', 'chapter':title, 'scene':'open',
            'details':{'location_id':location, 'pov':'Mara', 'day':150, 'hour':2, 'year':400,
                       'travel_mode':'horse', 'chronology':'continuous'}})
    return root


def findings(report, kind):
    return [issue for chapter in report['chapters'] for issue in chapter['scene_issues'] if issue['kind'] == kind]


def detail(root, **fields):
    return update_manuscript(str(root), {'action':'set_scene', 'book':'Journey', 'chapter':'Arrival',
                                       'scene':'open', 'details':fields})


def context(root):
    return scene_context(str(root), 'cities:s1', book='Journey', chapter='Arrival', scene='open')


@pytest.mark.parametrize('mode', ['foot', 'horse', 'courier', 'wagon', 'march'])
def test_cross_chapter_scene_card_and_finding_match_travel_exactly(book, mode):
    detail(book, travel_mode=mode)
    report = continuity_report(str(book), 'Journey')
    issue, = findings(report, 'travel')
    action = next(row for row in issue['actions'] if row['kind'] == 'route')
    route = solve_travel_route(str(book), action['from'], action['to'], mode=action['mode'],
        season=action['season'], profile=action['profile'], party_size=action['party_size'],
        year=action.get('year'), history_branch=action.get('history_branch', 'canon'))
    card = context(book)['travel']
    measured = report['chapters'][1]['journeys'][0]
    assert action['mode'] == mode and action['season'] == 'midsummer'
    assert measured['travel_days'] == card['estimates'][0]['days'] == route['travel_days']
    assert measured['distance_km'] == card['distance_km'] == route['distance_km']
    assert measured['previous_chapter'] == 'Departure'
    assert card['too_far'] is True and measured['elapsed_days'] == card['elapsed_days'] == 0


def test_railway_uses_train_duration_in_all_three_places(book):
    entries = gz.build_gazetteer_index(str(book))['entries']
    a, b = (next(row for row in entries if row['id'] == id) for id in ('cities:C1', 'cities:s1'))
    path = book / 'world_features.geojson'
    data = json.loads(path.read_text())
    data['features'].append({'type':'Feature', 'properties':{'type':'Railway','id':'rail','route_class':'mainline'},
                            'geometry':{'type':'LineString','coordinates':[[a['lon'],a['lat']],[b['lon'],b['lat']]]}})
    path.write_text(json.dumps(data))
    from world.historical_maps import update_historical_map
    era = update_historical_map(str(book), {'action':'add_era','era':{'title':'Railway era','start_year':0}})['active_era_id']
    update_historical_map(str(book), {'action':'save_event','era_id':era,'event':{
        'title':'The railway opened','year':0,'state_changes':[{'action':'open','target_id':'rail'}]}})
    detail(book, travel_mode='rail')
    report = continuity_report(str(book), 'Journey')
    card = context(book)['travel']
    assert card['status'] == 'available' and card['estimates'][0]['mode'] == 'rail'
    measured = report['chapters'][1]['journeys'][0]
    assert measured['travel_days'] == card['estimates'][0]['days']
    assert measured['travel_days'] < solve_travel_route(str(book), 'C1', 's1', mode='foot', season='midsummer')['travel_days']
    assert next(row for row in findings(report,'travel')[0]['actions'] if row['kind'] == 'route')['mode'] == 'rail'


@pytest.mark.parametrize('profile,party_size,season', [
    ('fastest', 1, 'midwinter'), ('safer', 17, 'spring'), ('trade', 50, 'annual'),
])
def test_saved_nondefault_journey_inputs_survive_reload_and_match_every_solver(book, profile, party_size, season):
    from world.manuscript import read_chapter
    detail(book, travel_profile=profile, travel_party_size=str(party_size), travel_season=season)
    saved, = read_chapter(str(book), 'Journey', 'Arrival')['scenes']
    assert (saved['travel_profile'], saved['travel_party_size'], saved['travel_season']) == (profile, party_size, season)
    report = continuity_report(str(book), 'Journey')
    issue, = findings(report, 'travel')
    action = next(row for row in issue['actions'] if row['kind'] == 'route')
    assert {key: action[key] for key in ('profile', 'party_size', 'season')} == {
        'profile':profile, 'party_size':party_size, 'season':season}
    route = solve_travel_route(str(book), action['from'], action['to'], mode=action['mode'],
                              profile=profile, party_size=party_size, season=season, year=400)
    card = context(book)['travel']
    assert {key: card['route'][key] for key in ('from', 'to', 'mode', 'profile', 'party_size', 'season')} == {
        key: action[key] for key in ('from', 'to', 'mode', 'profile', 'party_size', 'season')}
    measured, = report['chapters'][1]['journeys']
    assert measured['travel_days'] == card['estimates'][0]['days'] == route['travel_days']
    assert measured['distance_km'] == card['distance_km'] == route['distance_km']
    # An explicit season is deliberately independent of later date corrections.
    detail(book, day=20)
    assert context(book)['travel']['route']['season'] == season


def test_old_scene_defaults_and_departure_date_remain_explicit(book):
    from world.manuscript.scenes import normalise_scene
    old = normalise_scene({'id':'s1', 'travel_mode':'horse'})
    assert (old['travel_profile'], old['travel_party_size'], old['travel_season']) == ('balanced', 4, '')
    detail(book, travel_season='', travel_party_size='', travel_profile='')
    assert context(book)['travel']['route']['season'] == 'midsummer'


@pytest.mark.parametrize('fields', [
    {'travel_profile':'shortest'}, {'travel_profile':False}, {'travel_profile':[]},
    {'travel_season':'monsoon'}, {'travel_season':[]},
    *({'travel_party_size':value} for value in (0, 51, -2, 4.001, True, False, 'many', [], float('nan'), float('inf'))),
])
def test_invalid_new_journey_values_keep_the_manifest_unchanged(book, fields):
    from world.manuscript.base import ManuscriptError
    manifest = book / 'codex' / 'novels' / 'Journey' / 'manuscript.json'
    before = manifest.read_bytes()
    with pytest.raises(ManuscriptError):
        detail(book, **fields)
    assert manifest.read_bytes() == before


def test_prose_journey_uses_the_saved_party_preference_and_explicit_season(book):
    path = book / 'codex' / 'novels' / 'Journey' / 'Arrival.md'
    path.write_text("From Highport to Eastwatch was three days' ride.\n")
    detail(book, day=None, travel_profile='trade', travel_party_size=23, travel_season='midwinter')
    issue, = findings(continuity_report(str(book), 'Journey'), 'distance')
    action = next(row for row in issue['actions'] if row['kind'] == 'route')
    assert (action['profile'], action['party_size'], action['season']) == ('trade', 23, 'midwinter')


def test_saved_journey_metadata_survives_a_project_backup(book, tmp_path):
    from world.project_backup import export_project_backup, import_project_backup
    from world.manuscript import read_chapter
    from world.manifest import record_revision
    record_revision(str(book), kind='fixture', label='Saved journey world')
    detail(book, travel_profile='safer', travel_party_size=19, travel_season='annual', journey_from_id='cities:C1')
    exported = export_project_backup(str(book))
    (tmp_path / 'restored-worlds').mkdir()
    imported = import_project_backup(exported, str(tmp_path / 'restored-worlds'))
    restored = tmp_path / 'restored-worlds' / imported['world_id']
    scene, = read_chapter(str(restored), 'Journey', 'Arrival')['scenes']
    assert (scene['travel_profile'], scene['travel_party_size'], scene['travel_season'], scene['journey_from_id']) == (
        'safer', 19, 'annual', 'cities:C1')
    assert context(restored)['travel']['route'] == context(book)['travel']['route']


def test_manuscript_transfer_round_trip_keeps_scene_markers_and_journey_inputs(book):
    import base64
    from pathlib import Path
    from studio_routes.world_actions import post_writing_import
    from world.manuscript import export_book, read_chapter
    detail(book, travel_profile='trade', travel_party_size=21, travel_season='annual', journey_from_id='cities:C1')
    exported = export_book(str(book), 'Journey', 'scrivener')
    payload = {'filename':'Journey_scrivener.zip', 'source':'scrivener', 'create_book':True,
               'book_title':'Returned journey', 'data_url':'data:application/zip;base64,' + base64.b64encode(Path(exported['path']).read_bytes()).decode()}
    before = (book / 'codex' / 'novels' / 'Journey' / 'manuscript.json').read_bytes()
    preview = post_writing_import('fixture', str(book), {**payload, 'preview':True}, None)
    assert preview.status == 200 and preview.body['preview']['chapter_count'] == 2
    assert 'warnings' not in preview.body['preview']
    imported = post_writing_import('fixture', str(book), payload, None)
    assert imported.status == 201, imported.body
    card, = read_chapter(str(book), 'Returned journey', 'Arrival')['scenes']
    assert (card['travel_profile'], card['travel_party_size'], card['travel_season'], card['journey_from_id']) == ('trade', 21, 'annual', 'cities:C1')
    assert card['id'] == 'open'
    assert (book / 'codex' / 'novels' / 'Journey' / 'manuscript.json').read_bytes() == before
    result = scene_context(str(book), 'cities:s1', book='Returned journey', chapter='Arrival', scene='open')
    assert result['travel']['route'] == context(book)['travel']['route']


def test_transfer_from_another_world_keeps_metadata_without_substituting_equal_place_ids(book, tmp_path):
    from pathlib import Path
    from world.manuscript import export_book
    from world.writing_interchange import prepare_writing_file
    from world.manuscript.transfer import bind_transfer_places
    detail(book, travel_profile='safer', travel_party_size=7, travel_season='spring', journey_from_id='cities:C1')
    exported = export_book(str(book), 'Journey', 'scrivener')
    prepared = prepare_writing_file(Path(exported['path']).read_bytes(), 'Journey.zip', 'scrivener')
    other_root = tmp_path / 'other'; other_root.mkdir()
    other = build_world(other_root)
    summary_path = other / 'world_summary.json'
    summary = json.loads(summary_path.read_text()); summary['names']['cities']['C1'] = 'Another capital'
    summary_path.write_text(json.dumps(summary))
    (other / 'historical_map.json').write_text('{"eras":[]}')
    bind_transfer_places(str(other), prepared)
    card, = prepared['sections'][1]['scenes']
    assert card['location_id'] == 'unresolved:cities:s1' and card['journey_from_id'] == 'unresolved:cities:C1'
    bind_transfer_places(str(other), prepared)
    assert card['history_branch'] == 'unresolved:canon'
    assert (card['travel_profile'], card['travel_party_size'], card['travel_season']) == ('safer', 7, 'spring')
    assert prepared['warnings'] and 'different world' in prepared['warnings'][0]


def test_invalid_transfer_journey_metadata_is_rejected_before_a_book_is_created(book):
    import base64
    import io
    import zipfile
    from pathlib import Path
    from world.manuscript import export_book
    from studio_routes.world_actions import post_writing_import
    exported = export_book(str(book), 'Journey', 'scrivener')
    stream = io.BytesIO()
    with zipfile.ZipFile(exported['path']) as source, zipfile.ZipFile(stream, 'w') as target:
        for name in source.namelist():
            raw = source.read(name)
            if name == 'atlas-manuscript-manifest.json':
                meta = json.loads(raw)
                meta['scene_metadata'][1]['scenes'][0]['travel_party_size'] = 4.001
                raw = json.dumps(meta).encode()
            target.writestr(name, raw)
    request = {'filename':'Invalid.zip', 'source':'scrivener', 'create_book':True, 'book_title':'Invalid transfer',
               'data_url':'data:application/zip;base64,' + base64.b64encode(stream.getvalue()).decode()}
    response = post_writing_import('fixture', str(book), request, None)
    assert response.status == 400 and 'whole number' in response.body['error']
    assert not (book / 'codex' / 'novels' / 'Invalid transfer').exists()


@pytest.mark.parametrize('fields', [{'pov':'Tam'}, {'chronology':'flashback'}, {'chronology':'parallel'},
                                   {'pov':''}, {'day':None}, {'travel_mode':''}, {'year':None}])
def test_unknown_or_separate_timeline_never_invents_impossible_travel(book, fields):
    detail(book, **fields)
    report = continuity_report(str(book), 'Journey')
    assert findings(report, 'travel') == []
    assert (context(book).get('travel') or {}).get('too_far') is not True


def test_hour_precision_and_world_calendar_units():
    before = {'year':10,'day':400,'hour':25}
    after = {'year':11,'day':1,'hour':10}
    assert elapsed_days(before, after, 400, 30) == .5
    assert elapsed_days(before, {**after,'year':None}, 400, 30) is None


def test_presentation_order_is_advisory_unless_declared_continuous(book):
    detail(book, day=149, chronology='')
    assert findings(continuity_report(str(book),'Journey'),'order')[0]['confidence'] == 'low'
    detail(book, chronology='continuous')
    assert findings(continuity_report(str(book),'Journey'),'order')[0]['confidence'] == 'high'


def test_no_route_is_unavailable_and_never_zero_days(book, monkeypatch):
    from world.manuscript import journeys
    def unavailable(*args, **kwargs):
        raise ValueError('No viable route across this saved ground')
    monkeypatch.setattr(journeys, 'solve_travel_route', unavailable)
    report = continuity_report(str(book),'Journey')
    assert findings(report,'travel') == []
    measured = report['chapters'][1]['journeys'][0]
    assert measured['status'] == 'unavailable' and 'travel_days' not in measured
    assert report['coverage']['complete'] is False
    card = context(book)['travel']
    assert card['status'] == 'unavailable' and card['estimates'] == []


def test_same_dated_and_prose_journey_has_one_measured_finding(book):
    path = book / 'codex' / 'novels' / 'Journey' / 'Arrival.md'
    path.write_text("From Highport to Eastwatch was three days' ride.\n")
    report = continuity_report(str(book),'Journey')
    assert len(findings(report,'travel')) == 1 and findings(report,'distance') == []


def test_date_fix_is_from_measured_result_guarded_and_undoable(book):
    from world.manuscript.base import ManuscriptConflict
    report = continuity_report(str(book),'Journey')
    issue, = findings(report,'travel')
    days = next(row for row in issue['actions'] if row['kind'] == 'add_days')
    moved = update_manuscript(str(book), {'action':'add_travel_days', 'book':'Journey', **{k:days[k] for k in ('chapter','scene','days')},
        'checks_fingerprint':report['input_fingerprint']})['travel_days']
    assert moved['days'] == days['days']
    assert findings(continuity_report(str(book),'Journey'),'travel') == []
    with pytest.raises(ManuscriptConflict, match='out of date'):
        update_manuscript(str(book), {'action':'add_travel_days','book':'Journey','chapter':'Arrival','scene':'open',
            'days':days['days'],'checks_fingerprint':report['input_fingerprint']})
    detail(book, **moved['before'])
    assert len(findings(continuity_report(str(book),'Journey'),'travel')) == 1


def test_journey_calendar_keeps_order_and_saved_exception_is_reversible(book):
    from world.manuscript import read_chapter, save_chapter

    def rows():
        return [row for chapter in continuity_report(str(book), 'Journey')['chapters']
                for row in chapter['journey_calendar']]

    start, arrival = rows()
    assert start['status'] == 'no_departure' and start['place'] == 'Highport'
    assert (arrival['status'], arrival['origin'], arrival['place']) == ('impossible', 'Highport', 'Eastwatch')
    assert arrival['season'] == 'midsummer' and arrival['elapsed_days'] == 0
    assert arrival['travel_days'] > 0
    chapter = read_chapter(str(book), 'Journey', 'Arrival')
    save_chapter(str(book), 'Journey', 'Arrival', 'The arrival remains editable.\n', base_version=chapter['version'])

    detail(book, journey_exception='unusual_travel')
    assert read_chapter(str(book), 'Journey', 'Arrival')['scenes'][0]['journey_exception'] == 'unusual_travel'
    assert rows()[1] == {**arrival, 'status': 'exception', 'exception': 'unusual_travel'}
    assert not findings(continuity_report(str(book), 'Journey'), 'travel')
    assert context(book)['travel']['too_far'] is False

    detail(book, journey_exception='', travel_mode='')
    assert rows()[1]['status'] == 'needs_mode'
    detail(book, travel_mode='horse', day=149)
    assert rows()[1]['status'] == 'out_of_order'
    detail(book, journey_exception='time_jump')
    assert rows()[1]['status'] == 'exception'
    assert not findings(continuity_report(str(book), 'Journey'), 'order')
    detail(book, journey_exception='', day=150, location_id='cities:missing')
    assert rows()[1]['status'] == 'missing_place'
    detail(book, location_id='cities:s1')
    assert rows()[1]['status'] == 'impossible'
