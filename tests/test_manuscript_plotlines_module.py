"""The grid uses real scene membership, dates and point-of-view identity."""
import json
from pathlib import Path
import subprocess

import pytest

ROOT = Path(__file__).resolve().parents[1]


def run(script):
    source = 'const plot=require(' + json.dumps(str(ROOT / 'web/manuscript-plotlines.js')) + ');\n' + script
    result = subprocess.run(['node', '-e', source], capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


SCENES = [
    {'id': 'open', 'title': 'Arrival', 'pov': 'Mara', 'characters': ['Íñigo'],
     'plotlines': ['Voyage', 'The vow'], 'location': 'Harbour', 'location_id': 'cities:C1',
     'year': -2, 'day': 5},
    {'id': 's1', 'title': 'After', 'pov': 'Other', 'plotlines': [], 'year': 3, 'day': 7},
    {'id': 's2', 'title': 'Undated', 'pov': 'Mara', 'plotlines': ['voyage'], 'year': None, 'day': None},
]


def grid(filters):
    return run('const source=' + json.dumps(SCENES) + '; const before=JSON.stringify(source);'
        + 'const result=plot.model([{file:"First", scenes:source}], ' + json.dumps(filters) + ');'
        + 'process.stdout.write(JSON.stringify({total:result.total,visible:result.visible,error:result.error,'
          'rows:result.rows.map(row=>({title:row.title, ids:row.cells.get("First").map(s=>s.id)})),'
          'unchanged:before===JSON.stringify(source)}));')


def test_scenes_belong_to_multiple_plotlines_and_unassigned_members_remain_visible():
    assert grid({}) == {'total': 3, 'visible': 3, 'error': '', 'unchanged': True,
        'rows': [{'title': 'The vow', 'ids': ['open']}, {'title': 'Unassigned', 'ids': ['s1']},
                 {'title': 'Voyage', 'ids': ['open', 's2']}]}


@pytest.mark.parametrize(('filters', 'visible'), [
    ({'character': 'íñ'}, 1), ({'character': 'MARA'}, 2), ({'place': 'harb'}, 1),
    ({'place': 'cities:c1'}, 1), ({'yearFrom': '-2', 'yearTo': '-2'}, 1),
    ({'yearFrom': '0'}, 1), ({'dayFrom': '5', 'dayTo': '5'}, 1),
    ({'character': 'mara', 'place': 'harbour', 'dayFrom': '6'}, 0),
])
def test_character_place_and_inclusive_date_ranges_use_saved_values(filters, visible):
    result = grid(filters)
    assert result['visible'] == visible and result['unchanged'] and not result['error']


@pytest.mark.parametrize('filters', [{'yearFrom': 'bad'}, {'dayFrom': '0'},
                                    {'yearFrom': '3', 'yearTo': '-2'}])
def test_invalid_date_ranges_have_a_readable_empty_state(filters):
    result = grid(filters)
    assert result['visible'] == 0 and result['error'] and result['unchanged']


def test_point_of_view_color_is_stable_and_cannot_supply_a_css_value():
    result = run('process.stdout.write(JSON.stringify([plot.povColor("Mara"),plot.povColor(" mara "),'
                 'plot.povColor("<script>"),plot.povColor("")]));')
    assert result[0] == result[1]
    assert all(isinstance(value, int) and 0 <= value <= 7 for value in result)


def test_large_books_page_grid_rows_and_columns_and_escape_author_values():
    from test_manuscript_module import HARNESS, _run
    result = _run(HARNESS.replace("const controller", "let confirmAnswer = false; const announcements = []; const state = {}; const controller") + """
      const chapters=Array.from({length:13},(_,column)=>({file:'c'+column,title:'Chapter '+column,
        scenes:column ? [] : Array.from({length:21},(_,index)=>({id:'s'+index,
          title:'<img src=x onerror=bad()>',pov:'<Mara>',words:2,
          plotlines:['Plot '+index],location:'<Harbour>',location_id:'cities:"quoted',year:2}))}));
      controller.view.manuscript={books:[{id:'Book',title:'Grid book',chapters}]};
      controller.view.bookId='Book';controller.view.worldId='test';
      controller.view.outlineMode='plotlines';
      await controller.setOutlineOpen(true);
      const first=control('manuscript-outline-body').innerHTML;
      const paged=(kind,step)=>({target:{closest:selector=>selector==='[data-plotline-page]'
        ? {dataset:{plotlinePage:kind,step:String(step)}} : null}});
      controller.init();
      handlers.get('manuscript-outline-body:click')(paged('columns',1));
      const second=control('manuscript-outline-body').innerHTML;
      handlers.get('manuscript-outline-body:click')(paged('rows',1));
      const third=control('manuscript-outline-body').innerHTML;
      return {first,second,third};
    """)
    assert result['first'].count('<th scope="col">') == 13  # Twelve chapters plus row heading.
    assert result['first'].count('<th scope="row">') == 20
    assert '<img' not in result['first'] and '&lt;img' in result['first']
    assert 'data-plotline-place="cities:&quot;quoted"' in result['first']
    assert result['second'].count('<th scope="col">') == 2
    assert result['third'].count('<th scope="row">') == 1


def test_the_timeline_orders_scenes_in_story_time_and_marks_what_is_told_later():
    # Chapter Two goes back before chapter One: its scenes are told later.
    chapters = [
        {'file': 'One', 'scenes': [{'id': 'open', 'year': 412, 'day': 30},
                                   {'id': 's1', 'year': None, 'day': None}]},
        {'file': 'Two', 'scenes': [{'id': 'open', 'year': 400, 'day': 2, 'hour': 6},
                                   {'id': 's1', 'year': 412, 'day': 3},
                                   {'id': 's2', 'year': None, 'day': 9}]},
    ]
    result = run('const line=plot.timeline(' + json.dumps(chapters) + ');'
                 'process.stdout.write(JSON.stringify({dated: line.dated, total: line.total,'
                 'groups: line.groups.map(g => ({year: g.year, kind: g.kind || "",'
                 'scenes: g.scenes.map(s => [s.chapter.file, s.id, s.early])}))}))')
    assert (result['dated'], result['total']) == (4, 5)
    assert result['groups'] == [
        {'year': 400, 'kind': '', 'scenes': [['Two', 'open', True]]},
        {'year': 412, 'kind': '', 'scenes': [['Two', 's1', True], ['One', 'open', False]]},
        {'year': None, 'kind': 'day', 'scenes': [['Two', 's2', False]]},
        {'year': None, 'kind': 'undated', 'scenes': [['One', 's1', None]]},
    ]


def test_a_collection_filters_the_plotlines_grid_and_the_timeline():
    # The Outline's collection keeps Mara's scenes; each keeps its index.
    result = run('const keep=(scene, chapter)=>scene.pov==="Mara" && chapter.file==="First";'
                 'const grid=plot.model([{file:"First", scenes:' + json.dumps(SCENES) + '}], {}, keep);'
                 'const line=plot.timeline([{file:"First", scenes:' + json.dumps(SCENES) + '}], keep);'
                 'process.stdout.write(JSON.stringify({visible: grid.visible, total: grid.total,'
                 'indices: grid.columns[0].scenes.map(s => s.index),'
                 'line: line.groups.flatMap(g => g.scenes.map(s => [s.id, s.index]))}))')
    assert (result['visible'], result['total']) == (2, 3) and result['indices'] == [0, 2]
    assert result['line'] == [['open', 0], ['s2', 2]]
