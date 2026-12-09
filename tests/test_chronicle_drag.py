"""A Chronicle event dragged along the Gantt's years moves its date, and the
save is the same one an edit of the event's date makes (so Undo takes it back)."""
import json
from pathlib import Path
import shutil
import subprocess

import pytest

from world.historical_maps import load_historical_map, update_historical_map

ROOT = Path(__file__).resolve().parents[1]


def js(module, body):
    node = shutil.which('node')
    if not node:
        pytest.skip('node required')
    result = subprocess.run([node, '-e', f"const m=require({json.dumps(str(ROOT/'web'/module))});\n{body}"],
                            capture_output=True, text=True, check=True)
    return json.loads(result.stdout)


def test_the_gantt_snaps_a_drag_to_whole_years_and_keeps_an_events_length():
    result = js('chronicle-views.js', r"""
const markup=m.gantt(m.rows([{title:'Early',start_year:0,events:[
  {id:'a',title:'Point event',year:5},
  {id:'b',title:'Long event',year:6,end_year:9}]}]));
console.log(JSON.stringify({
  at:[m.ganttYearAt(0,5,15),m.ganttYearAt(0.5,5,15),m.ganttYearAt(0.44,5,15),
      m.ganttYearAt(-1,5,15),m.ganttYearAt(2,5,15),m.ganttYearAt(NaN,5,15)],
  point:m.movedYears({year:21},21,26),
  bar:m.movedYears({year:20,end_year:35},20,26),
  inherited:m.movedYears({},12,14),
  markup}));
""")
    assert result['at'] == [5, 10, 9, 5, 15, None]
    assert result['point'] == {'year': 26, 'end_year': None}
    assert result['bar'] == {'year': 26, 'end_year': 41}
    assert result['inherited'] == {'year': 14, 'end_year': None}
    markup = result['markup']
    assert 'data-chronicle-gantt-event="a"' in markup and 'data-chronicle-gantt-event="b"' in markup
    assert 'data-gantt-min="5"' in markup and 'data-gantt-max="9"' in markup
    assert 'aria-keyshortcuts="ArrowLeft ArrowRight"' in markup
    assert 'Drag an event along the years' in markup


def test_a_moved_year_saves_like_a_date_edit_and_undo_restores_it(tmp_path):
    update_historical_map(str(tmp_path), {'action': 'add_era', 'era': {'title': 'Early', 'start_year': 10}})
    era = load_historical_map(str(tmp_path))['eras'][0]
    command = {'action': 'save_event', 'era_id': era['id'], 'event': {
        'id': 'war', 'type': 'war', 'title': 'Salt War', 'year': 20, 'end_year': 35,
        'participants': ['A'], 'geometry': {'type': 'point', 'coordinates': [1, 2]}}}
    update_historical_map(str(tmp_path), command)
    event = load_historical_map(str(tmp_path))['eras'][0]['events'][0]
    assert (event['year'], event['end_year']) == (20, 35)

    update_historical_map(str(tmp_path), {'action': 'save_event', 'era_id': era['id'],
        'event': {**event, 'year': 26, 'end_year': event['end_year'] + 6,
                  'canon_status': 'author_canon'}})
    saved = load_historical_map(str(tmp_path))['eras'][0]['events'][0]
    assert (saved['id'], saved['year'], saved['end_year']) == ('war', 26, 41)
    assert saved['title'] == 'Salt War' and saved['participants'] == ['A']

    update_historical_map(str(tmp_path), {'action': 'undo'})
    restored = load_historical_map(str(tmp_path))['eras'][0]['events'][0]
    assert (restored['year'], restored['end_year']) == (20, 35)
