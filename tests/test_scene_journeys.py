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
        season=action['season'], profile=action['profile'], party_size=action['party_size'])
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
    detail(book, travel_mode='rail')
    report = continuity_report(str(book), 'Journey')
    card = context(book)['travel']
    assert card['status'] == 'available' and card['estimates'][0]['mode'] == 'rail'
    measured = report['chapters'][1]['journeys'][0]
    assert measured['travel_days'] == card['estimates'][0]['days']
    assert measured['travel_days'] < solve_travel_route(str(book), 'C1', 's1', mode='foot', season='midsummer')['travel_days']
    assert next(row for row in findings(report,'travel')[0]['actions'] if row['kind'] == 'route')['mode'] == 'rail'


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
