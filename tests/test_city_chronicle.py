"""A world place's history as the city builder dates its eras (world/city_chronicle.py,
web/city-growth.js stepYears)."""
import json

from city_node import run
from world.city_chronicle import place_chronicle


def _write(folder, name, value):
    (folder / name).write_text(json.dumps(value), encoding='utf-8')


def test_a_chronicle_founding_dates_the_place_and_its_events_are_kept_in_order(tmp_path):
    _write(tmp_path, 'historical_map.json', {'eras': [
        {'id': 'e1', 'title': 'The founding age', 'start_year': 100, 'end_year': 400, 'events': [
            {'id': 'a', 'type': 'settlement', 'title': 'Motuta is founded at the ford', 'year': 212},
            {'id': 'b', 'type': 'war', 'title': 'The siege', 'year': 340, 'participants': ['Motuta']},
            {'id': 'c', 'type': 'war', 'title': 'A battle far away', 'year': 350, 'participants': ['Elsewhere']},
        ]},
        {'id': 'e2', 'title': 'The long peace', 'start_year': 400, 'end_year': 900, 'events': [
            {'id': 'd', 'type': 'disaster', 'title': 'Great fire', 'year': 610,
             'geometry': {'type': 'point', 'coordinates': [10.02, 20.01]}},
            {'id': 'e', 'type': 'politics', 'title': 'Motutans riot', 'year': 700},
        ]}]})
    history = place_chronicle(str(tmp_path), 'C3', 'Motuta', (10.0, 20.0))
    assert history['founded'] == 212 and history['basis'] == 'chronicle'
    assert history['present'] == 900
    # The siege names it, the fire stands on it; a far battle and a word that only
    # contains the name do not.
    assert [e['title'] for e in history['events']] == ['Motuta is founded at the ford', 'The siege', 'Great fire']


def test_a_living_history_town_dates_the_place_and_a_silent_history_dates_nothing(tmp_path):
    _write(tmp_path, 'history_eras.json', {'start_year': 0, 'end_year': 500, 'towns': [
        {'id': 't9', 'founded': 120, 'history': [[120, 'founded', 'Newford'], [300, 'sacked', 'by raiders']]},
        {'id': 'C1', 'founded': None, 'history': [[250, 'renamed', 'Oldham']]}]})
    founded = place_chronicle(str(tmp_path), 't9', 'Newford')
    assert founded['founded'] == 120 and founded['basis'] == 'living_history' and founded['present'] == 500
    assert [e['year'] for e in founded['events']] == [120, 300]
    standing = place_chronicle(str(tmp_path), 'C1', 'Oldham')
    assert standing['founded'] is None and standing['standing_by'] == 0
    silent = place_chronicle(str(tmp_path), 'x1', 'Nowhere')
    assert silent['founded'] is None and silent['standing_by'] is None and silent['events'] == []


def test_a_citys_steps_of_growth_are_dated_from_its_founding():
    result = run("""
const {stepYears}=await import('./web/city-growth.js');
out({founded:stepYears({founded:200,present:1000},3),standing:stepYears({standing_by:0,present:300},3),
 open:stepYears({founded:200},3),none:stepYears({},3)});
""")
    founded = result['founded']
    assert founded[0] == {'from': 200, 'to': founded[1]['from']} and founded[-1]['to'] == 1000
    # The old town's era lasts longest.
    lengths = [s['to'] - s['from'] for s in founded]
    assert lengths[0] > lengths[1] and lengths[0] > lengths[2]
    assert result['standing'][0] == {'from': None, 'to': 0} and result['standing'][-1]['to'] == 300
    assert result['open'][0]['from'] == 200 and result['open'][1]['from'] is None
    assert result['none'] is None


def test_a_renamed_place_keeps_its_events_and_a_filed_founding_is_told_once(tmp_path):
    _write(tmp_path, 'name_registry.json', {'version': 1, 'entries': {}})
    _write(tmp_path, 'name_choices.json', {'entities': {'cities:t9': {
        'action': 'custom', 'name': 'Highford', 'replaced': 'Newford'}}})
    _write(tmp_path, 'historical_map.json', {'eras': [
        {'id': 'e1', 'title': 'First', 'start_year': 0, 'end_year': 500, 'events': [
            {'id': 'a', 'type': 'settlement', 'title': 'Arn founds Newford', 'year': 120},
            {'id': 'b', 'type': 'war', 'title': 'The siege of Newford', 'year': 300}]}]})
    _write(tmp_path, 'history_eras.json', {'start_year': 0, 'end_year': 500, 'towns': [
        {'id': 't9', 'founded': 120, 'history': [[120, 'founded', 'Newford'], [300, 'sacked', 'Newford']]}]})
    history = place_chronicle(str(tmp_path), 't9', 'Highford')
    assert (history['founded'], history['basis']) == (120, 'living_history')
    assert [row['title'] for row in history['events']] == [
        'Arn founds Newford', 'The siege of Newford', 'Sacked: Newford']
