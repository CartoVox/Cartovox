"""The contagion map: a thing let loose in one town spreads over the saved
ground town to town, by land and by sea, slowed by closed borders, and can
be logged into the Chronicle and played as an animation."""
import json
from pathlib import Path

import pytest

from tests.test_travel_flying_river import _world
from world import contagion


def _realms(root, realms):
    path = Path(root) / 'world_summary.json'
    summary = json.loads(path.read_text())
    for row, realm in zip(summary['cradles'], realms):
        row['realm'] = realm
    path.write_text(json.dumps(summary))
    return root


@pytest.fixture
def coast(tmp_path):
    # Two ports facing each other across the sea (columns 20-27), each with
    # an inland town behind it; the land also meets round the back of the
    # globe, the long way.
    root = _world(tmp_path / 'coast', [(10, 19), (10, 12), (10, 28), (10, 36)])
    return _realms(root, ['West', 'West', 'East', 'East'])


def _arrivals(result):
    return {row['id']: row for row in result['towns']}


def test_towns_whose_ground_meets_are_linked_and_ports_by_sea(coast):
    net = contagion.network(coast, 'caravan')
    pairs = {(a, b): (days, by) for a, b, days, by in net['links']}
    assert pairs[(0, 1)][1] == 'land' and pairs[(0, 2)][1] == 'sea'
    # The inland towns are not neighbours: each lies behind its own port.
    assert (1, 3) not in pairs or pairs[(1, 3)][0] > pairs[(0, 1)][0]
    assert pairs[(0, 2)][0] < pairs[(0, 1)][0]


def test_the_same_settings_give_the_same_spread_and_ships_carry_it_over_the_sea(coast):
    first = contagion.simulate(coast, {'kind': 'plague', 'origin': 'C1'})
    again = contagion.simulate(coast, {'kind': 'plague', 'origin': 'C1'})
    assert first == again
    rows = _arrivals(first)
    assert rows['C1']['day'] == 0 and rows['C3']['by'] == 'sea' and rows['C3']['from'] == 'C1'
    assert rows['C3']['day'] < rows['C2']['day']
    assert first['totals']['dead'] > 0 and first['totals']['towns'] == 4
    frames = first['frames']
    assert len(frames['days']) == len(frames['infectious']) == len(frames['totals'])
    assert frames['totals'][-1]['dead'] == first['totals']['dead']
    landlocked = _arrivals(contagion.simulate(coast, {'kind': 'plague', 'origin': 'C1', 'maritime': 0}))
    assert landlocked['C3']['by'] == 'land' and landlocked['C3']['day'] > rows['C3']['day']


def test_a_quarantined_realm_holds_it_back(coast):
    open_border = _arrivals(contagion.simulate(coast, {'kind': 'plague', 'origin': 'C1'}))
    closed = _arrivals(contagion.simulate(coast, {'kind': 'plague', 'origin': 'C1', 'quarantine': 'East',
                                                  'strictness': 99}))
    assert closed['C3']['day'] > open_border['C3']['day']
    assert closed['C2']['day'] == open_border['C2']['day']
    late = _arrivals(contagion.simulate(coast, {'kind': 'plague', 'origin': 'C1', 'quarantine': 'East',
                                                'strictness': 99, 'closing': 'arrival'}))
    assert late['C3']['day'] == open_border['C3']['day']


def test_ideas_kill_no_one_and_a_rumour_outruns_a_plague(coast):
    rumour = contagion.simulate(coast, {'kind': 'rumour', 'origin': 'C1'})
    plague = contagion.simulate(coast, {'kind': 'plague', 'origin': 'C1'})
    assert rumour['totals']['dead'] == 0
    assert _arrivals(rumour)['C2']['day'] < _arrivals(plague)['C2']['day']
    heresy = contagion.simulate(coast, {'kind': 'heresy', 'origin': 'C1', 'horizon': 40000})
    # A century is the longest it follows, a few days a step.
    assert heresy['settings']['horizon'] == 36500 and heresy['step_days'] == 25
    assert heresy['frames']['days'][-1] == 36500


def test_bad_settings_are_refused(coast):
    with pytest.raises(ValueError):
        contagion.settings({'kind': 'dragon', 'origin': 'C1'})
    with pytest.raises(ValueError):
        contagion.settings({'kind': 'plague'})
    with pytest.raises(LookupError):
        contagion.simulate(coast, {'origin': 'nowhere'})
    assert contagion.settings({'origin': 'C1', 'mortality': 400})['mortality'] == 100


def test_logging_writes_one_undoable_era_and_writing_again_adds_nothing(coast):
    from world.historical_maps import load_historical_map, update_historical_map
    result = contagion.simulate(coast, {'kind': 'plague', 'origin': 'C1', 'year': 340, 'day': 30})
    record = contagion.chronicle_record(coast, result)
    events = record['events']
    assert events[0]['title'] == 'Plague breaks out in Town 1'
    assert (events[0]['year'], events[0]['day_of_year']) == (340, 30)
    assert all(row['type'] == 'disaster' for row in events)
    assert any(row['title'] == 'The plague reaches Town 3' for row in events)
    written = update_historical_map(coast, {'action': 'write_events', **record})
    era = next(row for row in written['eras'] if row['id'] == record['era']['id'])
    assert len(era['events']) == len(events) and era['start_year'] == 340
    assert 'A plague from Town 1' in written['undo']['undo']
    again = update_historical_map(coast, {'action': 'write_events', **record})
    assert len(next(row for row in again['eras'] if row['id'] == record['era']['id'])['events']) == len(events)
    # Writing the same run again changed nothing, so one Undo takes it all back.
    update_historical_map(coast, {'action': 'undo'})
    assert all(row['id'] != record['era']['id'] for row in load_historical_map(coast)['eras'])


def test_the_routes_answer_json_with_its_chronicle_and_a_csv(coast):
    from studio_routes.travel_sheets import get_travel_contagion, get_travel_contagion_file
    answer = get_travel_contagion('w', coast, {'origin': ['C1'], 'kind': ['rumour'], 'lang': ['de']}, {})
    assert answer.status == 200 and answer.body['chronicle']['events']
    assert answer.body['chronicle']['events'][0]['title'] != 'A rumour starts in Town 1'
    assert 'i18n' in answer.body['towns'][0]
    table = get_travel_contagion_file('w', coast, {'origin': ['C1']}, {})
    lines = table.body.decode().splitlines()
    assert lines[0].startswith('town,realm,population,arrives day') and len(lines) == 5
    assert get_travel_contagion('w', coast, {'origin': ['nowhere']}, {}).status == 409
    assert get_travel_contagion('w', coast, {}, {}).status == 400


def test_the_spread_plays_as_an_animation(coast, tmp_path):
    from PIL import Image
    from world import animation_exports as animations
    current = animations.prepare(coast, str(tmp_path / '.animations'), 'animation_' + '1' * 32,
                                 {'kind': 'contagion', 'format': 'gif', 'width': 640, 'frames': 4, 'fps': 6,
                                  'spread': {'kind': 'plague', 'origin': 'C1'}})
    assert current.options['origin'] == 'C1' and 'world_summary.json' in current.inputs
    result = animations.export_animation(current)
    path = Path(current.output_root) / current.animation_id / 'animation.gif'
    assert 'file=animation.gif' in result['animation']
    with Image.open(path) as image:
        assert image.n_frames == 4
    with pytest.raises(ValueError):
        animations.prepare(coast, str(tmp_path / '.animations'), 'animation_' + '2' * 32,
                           {'kind': 'contagion', 'format': 'gif', 'width': 640, 'frames': 4, 'fps': 6})


@pytest.mark.skipif(not __import__('shutil').which('node'), reason='node is required to read the panel')
def test_the_panel_starts_each_kind_where_the_model_does():
    import subprocess
    script = Path(__file__).resolve().parents[1] / 'web' / 'travel-contagion.js'
    out = subprocess.run(['node', '-e', f'const m = require({json.dumps(str(script))});'
                          'process.stdout.write(JSON.stringify({kinds: m.KINDS, carriers: m.CARRIERS}))'],
                         capture_output=True, text=True, timeout=60, check=True)
    panel = json.loads(out.stdout)
    assert panel['carriers'] == list(contagion.CARRIERS)
    fields = ('carrier', 'spread', 'incubation', 'contagious', 'mortality', 'maritime', 'traffic', 'horizon')
    assert panel['kinds'] == {kind: {field: preset[field] for field in fields}
                              for kind, preset in contagion.KINDS.items()}


def test_rumour_tellers_fall_silent_and_their_listeners_remember(coast):
    choices = {'kind': 'rumour', 'origin': 'C1', 'horizon': 180}
    run = contagion.simulate(coast, choices)
    assert run == contagion.simulate(coast, choices)
    rows = run['frames']['totals']
    assert rows[-1]['cases'] > rows[0]['cases']
    assert rows[-1]['sick'] < max(row['sick'] for row in rows)
    assert rows[-1]['dead'] == 0
    assert all(a['cases'] <= b['cases'] for a, b in zip(rows, rows[1:]))


def test_an_idea_needs_neighbours_and_is_retained_after_adoption(coast):
    choices = {'kind': 'printing', 'origin': 'C1', 'horizon': 250}
    open_run = contagion.simulate(coast, {**choices, 'threshold': 10})
    high = contagion.simulate(coast, {**choices, 'threshold': 95})
    assert open_run == contagion.simulate(coast, {**choices, 'threshold': 10})
    assert open_run['totals']['towns'] > high['totals']['towns']
    assert open_run['totals']['cases'] > high['totals']['cases']
    assert all(row['sick'] == row['cases'] and row['dead'] == 0 for row in open_run['frames']['totals'])
    assert open_run['key'] != high['key']
    closed = contagion.simulate(coast, {**choices, 'threshold': 10, 'quarantine': 'East', 'strictness': 100})
    assert all(row['day'] is None for row in closed['towns'] if row['realm'] == 'East')
