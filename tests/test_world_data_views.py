"""Calendar dates, duration displays and charts preserve saved numeric meaning."""
import json
from pathlib import Path
import shutil
import subprocess

import pytest

from world.historical_maps import _event_day, load_historical_map, update_historical_map
from app_composition_probe import run_app_section

ROOT = Path(__file__).resolve().parents[1]


def test_compendium_chart_callback_reaches_the_real_chart_controller():
    # UF20: the World reference page mounts the chart controller itself; the
    # composition still reaches the real module, which says a world is needed.
    result = run_app_section('compendium-content', """
      window.AtlasWorldCharts=webModule('world-charts.js');
      window.AtlasWorldFacts={instance:{renderCompendium:()=>null}};
      const host={innerHTML:''};let section_rendered=null;
      window.AtlasWorldReference={create:options=>({render:(chosen)=>{
        section_rendered=chosen;options.renderCharts(host);return null;}})};
      services.codexBrowserDomain={renderMarkdown:()=>{},};
      services.codexRenameDomain={decorate:()=>0};
      elements.dossierContent={};
      section.renderWorldReference({dossierMarkdown:'# World'});
      return {section:section_rendered,html:host.innerHTML};
    """)
    assert result['section'] == 'charts'
    assert result['html'] == '<p data-i18n="Open a world to see its data.">Open a world to see its data.</p>'


def js(module, body):
    node = shutil.which('node')
    if not node:
        pytest.skip('node required')
    result = subprocess.run([node, '-e', f"const m=require({json.dumps(str(ROOT/'web'/module))});\n{body}"], capture_output=True, text=True, check=True)
    return json.loads(result.stdout)


def test_calendar_day_is_optional_and_survives_save_and_reload(tmp_path):
    assert [_event_day(value) for value in (None, '', True, 0, -2, 1.5, 'foo', float('inf'))] == [None]*8
    assert [_event_day(value) for value in (1, '32', 100000)] == [1, 32, 100000]
    (tmp_path/'world_config.json').write_text(json.dumps({'year_length_days':80}))
    update_historical_map(str(tmp_path), {'action':'add_era','era':{'title':'Early','start_year':-10}})
    era = load_historical_map(str(tmp_path))['eras'][0]
    command = {'action':'save_event','era_id':era['id'],'event':{'id':'fair','title':'Fair','year':0,'day_of_year':80,'geometry':{'type':'point','coordinates':[1,2]}}}
    update_historical_map(str(tmp_path), command)
    assert load_historical_map(str(tmp_path))['eras'][0]['events'][0]['day_of_year'] == 80
    for bad in (81, 1.5, True):
        command['event']['day_of_year'] = bad
        with pytest.raises(ValueError, match='Day of year'):
            update_historical_map(str(tmp_path), command)
        assert load_historical_map(str(tmp_path))['eras'][0]['events'][0]['day_of_year'] == 80


def test_dates_are_local_including_year_zero_negative_years_and_undated():
    result = js('chronicle-views.js', r"""
const eras=[{title:'Early',start_year:-5,events:[{id:'a',title:'Inherited'}, {id:'b',title:'Zero',year:0,end_year:3}, {id:'c',title:'Threat <script>',year:2}]},{title:'Undated',events:[{id:'d',title:'Mystery'}]}];
const rows=m.rows(eras);console.log(JSON.stringify({years:rows.map(r=>r.start),filtered:m.rows(eras,'zero').length,timeline:m.timeline(rows),gantt:m.gantt(rows)}));
""")
    assert result['years'] == [-5, 0, 2, None]
    assert result['filtered'] == 1
    assert 'Year 0–2' in result['gantt'] and 'exclusive' not in result['gantt']
    assert 'Undated' in result['gantt']
    assert 'gantt-point' in result['gantt'] and 'gantt-bar' in result['gantt']
    assert '<script>' not in result['timeline']


def test_fractional_lunar_months_cover_each_day_once_and_moonless_worlds_work():
    result = js('chronicle-views.js', r"""
const calendar={year:{days:80.5},month:{synodic_days:27.4}};
const blocks=m.monthBlocks(calendar),days=blocks.flatMap(b=>Array.from({length:b.end-b.start+1},(_,i)=>i+b.start));
const rows=m.rows([{title:'Early',events:[{id:'a',title:'Dawn',year:0,day_of_year:29},{id:'b',title:'Only year',year:0},{id:'c',title:'Wrong year',year:1,day_of_year:28}]}]);
console.log(JSON.stringify({days,moonless:m.monthBlocks({year:{days:80}}),html:m.calendarMarkup(rows,calendar,0,1)}));
""")
    assert result['days'] == list(range(1, 82))
    assert len(result['moonless']) == 3
    assert 'Dawn' in result['html'] and 'Only year' in result['html']
    assert 'Wrong year' not in result['html']
    assert 'data-chronicle-edit-event="a"' in result['html']


def test_unknown_population_never_becomes_zero_and_chart_totals_are_preserved():
    result = js('world-charts.js', r"""
const series=m.series([{name:'A',population:0},{name:'B',population:20},{name:'C',population:null},{name:'D',population:''},{name:'E',population:true},{name:'F',population:-2}],'population');
const many=Array.from({length:20},(_,i)=>({label:'Place '+i,value:i}));
console.log(JSON.stringify({series,total:m.compact(many).reduce((s,r)=>s+r.value,0),zero:m.chart([{label:'Zero',value:0}],'pie','Zero'),single:m.chart([{label:'Only <img>',value:3}],'pie','Population'),table:m.table(many,'Population')}));
""")
    assert result['series'] == {'rows':[{'label':'A','value':0},{'label':'B','value':20}], 'missing':4}
    assert result['total'] == 190
    assert 'no slices' in result['zero']
    assert '<circle' in result['single'] and '<img>' not in result['single']
    assert '<th scope="row">Place 19</th>' in result['table']


def test_a_cultures_calendar_names_the_months_and_marks_its_festivals():
    result = js('chronicle-views.js', r"""
const design={id:'C1',months:[{name:'Frostmoon'},{name:'Thawmoon'},{name:'Sunmoon'}],
  festivals:[{name:'Year turning',day_of_year:0},{name:'Full moon night',day_of_year:13.7,recurrence:'monthly'}]};
const calendar={year:{days:80.5},month:{synodic_days:27.4},choices:[['C1','The Celen']],design};
console.log(JSON.stringify({html:m.calendarMarkup([],calendar,0,1),
  first:m.festivalsOn(design,calendar,1),moons:[14,42,69].map(day=>m.festivalsOn(design,calendar,day))}));
""")
    assert 'Thawmoon' in result['html'] and 'data-calendar-culture' in result['html']
    assert 'calendar-festival">Full moon night' in result['html']
    assert result['first'] == ['Year turning']
    assert result['moons'] == [['Full moon night']] * 3


def test_event_views_write_era_titles_and_ranges_in_the_worlds_calendar():
    """The dates followed the world calendar while the era beside them, and the
    range above the chart, still counted in the history's own years."""
    result = js('chronicle-views.js', r"""
const cal=require('./web/world-calendar.js');globalThis.AtlasWorldCalendar=cal;
cal._set({eras:[{name:'Third Age',short:'TA',start:0,first:1204}]});
const rows=m.rows([{title:'Years 0–99: the rise of Arn',events:[{id:'b',title:'War',year:0,end_year:3}]}]);
console.log(JSON.stringify({gantt:m.gantt(rows),line:m.timeline(rows)}));
""")
    assert 'Years 1204 TA–1207 TA. Bars show' in result['gantt']
    for text in result.values():
        assert 'Years 1204–1303 TA: the rise of Arn' in text and 'Years 0–' not in text
