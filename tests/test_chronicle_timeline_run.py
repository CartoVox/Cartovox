"""The multi-track timeline after a Living History run reads, not slivers.

A 400-year run files ~600 events and ~100 realms. The board drew one 76 px
box per item in two alternating slots, its name cut at 26 characters, and no
realm had a lifespan. Now the realms of the run are bars from founding to
end, the run's cause links reach the board, and the layout draws a name
whole or not at all, gathering crowded events into counted clusters.
"""
import json
import os
import random
from pathlib import Path

from tests.node_helpers import run_commonjs
from world import multitrack_timeline as mt

MODULE = Path(__file__).resolve().parents[1] / 'web' / 'multitrack-timeline.js'


def _seed_run(tmp_path):
    world = tmp_path / 'ran'
    world.mkdir()
    (world / 'world_config.json').write_text(json.dumps({'name': 'Ran', 'year_length_days': 365}))
    (world / 'world_lore.json').write_text('{}')
    events = [
        {'id': 'lh_y10-famine-r1', 'year': 10, 'end_year': 11, 'type': 'disaster', 'title': 'Famine in Hirath'},
        {'id': 'lh_y12-war-r1-r2', 'year': 12, 'end_year': 15, 'type': 'war', 'title': 'Hirath takes Loras',
         'led_from': ['lh_y10-famine-r1']},
    ]
    (world / 'historical_map.json').write_text(json.dumps({'eras': [
        {'id': 'era1', 'title': 'Years 0-99', 'start_year': 0, 'end_year': 100, 'events': events}]}))
    (world / 'history_eras.json').write_text(json.dumps({
        'start_year': 0, 'end_year': 99,
        'realms': [
            {'index': 0, 'id': 'realm_0', 'name': 'Hirath', 'founded': None, 'ended': None},
            {'index': 1, 'id': 'realm_1', 'name': 'Loras', 'founded': None, 'ended': 15},
            {'index': 2, 'id': 'realm_2', 'name': 'New Loras', 'founded': 40, 'ended': None},
            {'index': 3, 'id': 'realm_3', 'name': 'Speck', 'founded': 50, 'ended': None, 'too_small': True},
        ]}))
    return str(world)


def test_a_runs_realms_are_lifespans_and_its_causes_are_links(tmp_path):
    data = mt.build(_seed_run(tmp_path))
    realms = {row['title']: row for row in data['items'] if row.get('kind') == 'realm'}
    assert set(realms) == {'Hirath', 'Loras', 'New Loras'}            # too small: left out
    assert realms['Hirath']['lane'] == 'realms'
    assert (realms['Hirath']['start_year'], realms['Hirath']['end_year']) == (0, 100)
    assert (realms['Loras']['start_year'], realms['Loras']['end_year']) == (0, 15)
    assert (realms['New Loras']['start_year'], realms['New Loras']['end_year']) == (40, 100)
    assert realms['New Loras']['founded_year'] == 40 and realms['Hirath']['founded_year'] is None
    era = next(row for row in data['items'] if row['id'] == 'era:era1')
    assert era['kind'] == 'era'
    link = next(row for row in data['links'] if row['target'] == 'ev:lh_y12-war-r1-r2')
    assert link['source'] == 'ev:lh_y10-famine-r1' and link['origin'] == 'chronicle'
    assert all('led_from' not in row for row in data['items'])


def test_without_a_run_there_are_no_realm_bars(tmp_path):
    world = _seed_run(tmp_path)
    os.remove(os.path.join(world, 'history_eras.json'))
    assert not [row for row in mt.build(world)['items'] if row.get('kind') == 'realm']


def _run_items(seed=7):
    """A run's worth: 100 realms and 600 one-year events over 400 years."""
    rng = random.Random(seed)
    items = []
    for index in range(100):
        start = rng.choice([0, 0, 0, rng.randint(0, 380)])
        end = min(400, start + rng.randint(5, 400))
        items.append({'id': f'realm:{index}', 'lane': 'realms', 'kind': 'realm',
                      'title': f'Principality of {"Ngaro" * rng.randint(1, 3)} {index}',
                      'start_year': start, 'end_year': end,
                      'founded_year': start or None, 'ended_year': end if end < 400 else None})
    for index in range(600):
        year = rng.randint(0, 399)
        items.append({'id': f'ev:{index}', 'lane': 'realms', 'kind': 'event',
                      'title': f'Realm of Hirath takes Rhunaceleb and Loramroth from Talanirim {index}',
                      'start_year': year, 'end_year': year + 1})
    return items


def _layout(items, view=(-20, 440), width=1080, expanded=False):
    return run_commonjs(MODULE, f'''
      const items = {json.dumps(items)};
      const [lo, hi] = {json.dumps(list(view))};
      const left = 136, width = {width};
      const xOf = year => left + (year - lo) / (hi - lo) * width;
      const box = api.layoutLane(items, {{xOf, plotLeft: left + 2, plotRight: left + width,
                                           expanded: {json.dumps(expanded)}}});
      return {{box, layout: api.LAYOUT}};
    ''')


def test_a_run_lays_out_as_bars_rows_and_clusters_without_cut_names():
    items = _run_items()
    titles = {row['id']: row['title'] for row in items}
    out = _layout(items)
    box, L = out['box'], out['layout']
    left, right = 138, 136 + 1080
    # Realms are bars, at most the row cap, the rest counted.
    assert box['bars'] and all(bar['item']['kind'] == 'realm' for bar in box['bars'])
    assert box['spanRows'] <= L['maxSpanRows']
    assert len(box['bars']) + box['hiddenSpans'] == 100
    # Every name drawn is drawn whole, inside the plot, and clear of the next
    # bar in its row (approximate widths: six units a character).
    for bar in box['bars']:
        if bar['label']:
            assert bar['width'] == len(titles[bar['item']['id']]) * 6
            end = bar['x1'] + 6 + bar['width'] if bar['label'] == 'inside' else bar['x2'] + 4 + bar['width']
            assert end <= (bar['x2'] if bar['label'] == 'inside' else right)
    by_row = {}
    for bar in sorted(box['bars'], key=lambda row: row['x1']):
        by_row.setdefault(bar['row'], []).append(bar)
    for row in by_row.values():
        for before, after in zip(row, row[1:]):
            reach = before['x2'] + 4 + before['width'] if before['label'] == 'after' else before['x2']
            assert after['x1'] >= reach
    # 600 events become far fewer marks: crowded ones counted in clusters.
    marks = box['marks']
    assert sum(len(mark['items']) for mark in marks) == 600
    assert len(marks) < 60 and any(mark['cluster'] for mark in marks)
    # Marks never overlap: each starts past the last one's slot.
    for before, after in zip(marks, marks[1:]):
        assert after['x0'] - before['x0'] > L['clusterPx']
    for mark in marks:
        if mark['label']:
            assert not mark['cluster'] and mark['label']['x'] + mark['label']['width'] <= right
            assert mark['label']['x'] >= left - 6


def test_showing_all_lifts_the_row_cap_and_zooming_in_parts_the_clusters():
    items = _run_items()
    assert _layout(items, expanded=True)['box']['hiddenSpans'] == 0
    near = _layout(items, view=(100, 110))['box']
    events = [row for row in items if row['kind'] == 'event' and 100 <= row['start_year'] < 110]
    # Ten years across the board: a one-year event is a bar, not a dot.
    assert not near['marks']
    assert sum(1 for bar in near['bars'] if bar['item']['kind'] == 'event') + near['hiddenSpans'] >= len(events)


def test_an_era_too_long_for_its_strip_still_says_which_era_it_is():
    # A run's later eras are named after their plagues ("Years 200-299: The
    # Red Cough of Seladolen") and at the Decades scale their strip left them
    # blank. The name after the years, then the years alone, stand in.
    out = run_commonjs(MODULE, '''
      const m = text => String(text).length * 6;
      const t = 'Years 200–299: The Red Cough of Seladolen';
      return [api.eraLabel(t, 'Years 200–300', 400, m), api.eraLabel(t, 'Years 200–300', 160, m),
              api.eraLabel(t, 'Years 200–300', 90, m), api.eraLabel(t, 'Years 200–300', 20, m),
              api.eraLabel('Long ago without years in its name', 'Years 1–2', 60, m)];
    ''')
    assert out == ['Years 200–299: The Red Cough of Seladolen', 'The Red Cough of Seladolen',
                   'Years 200–300', '', 'Years 1–2']


def test_the_axis_writes_its_years_in_the_world_calendar_and_is_unchanged_unset():
    # FK-12: with eras set the ticks read "1299 TA m7" and "1 FoA", not "Y95".
    calendar = Path(MODULE).with_name('world-calendar.js')
    out = run_commonjs(MODULE, f'''
      globalThis.addEventListener = () => {{}};
      const cal = require({json.dumps(str(calendar))});
      cal._set({{eras: [{{name: 'the Third Age', short: 'TA', start: 0, first: 1204}},
                        {{name: 'the Fourth Age', short: 'FoA', start: 96, first: 1}}]}});
      const set = [api.formatAxisTick(95.5, 5, 365), api.formatAxisTick(96, 500, 365),
                   api.formatAxisTick(10.01, 0.1, 365)];
      cal._set({{eras: []}});
      return [set, [api.formatAxisTick(95.5, 5, 365), api.formatAxisTick(96, 500, 365)]];
    ''')
    assert out == [['1299 TA m7', '1 FoA', '1214 TA d5'], ['Y95 m7', 'Y96']]
