"""The Compendium's maps, read by era: grouping, persistence and marks."""

import json
from pathlib import Path
import shutil
import subprocess
import textwrap

import pytest


ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"
NODE = shutil.which("node")

pytestmark = pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")


def _run(script):
    module = (WEB / "compendium-maps.js").as_posix()
    source = textwrap.dedent(f"""
        const maps = require({json.dumps(module)});
        const result = (() => {{ {script} }})();
        Promise.resolve(result).then(value =>
          process.stdout.write(JSON.stringify(value)));
    """)
    done = subprocess.run([NODE, "-e", source], capture_output=True, text=True,
                          timeout=60, cwd=ROOT)
    if done.returncode:
        raise AssertionError(done.stderr.strip() or "node failed")
    return json.loads(done.stdout)


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_eras_are_grouped_oldest_first_by_their_own_order_without_mutating_them():
    result = _run("""
        const eras = [
          {id:'later', order:2, title:'Later war', start_year:90},
          {id:'first', order:0, title:'First hearths', start_year:1},
          {id:'middle', order:1, title:'Middle road', start_year:40},
          {id:'same-order', order:1, title:'A second middle', start_year:20},
        ];
        const before = eras.map(row => row.id);
        const ordered = maps.orderedEras({eras}).map(row => row.id);
        return {ordered, before, after: eras.map(row => row.id)};
    """)
    assert result["ordered"] == ["first", "same-order", "middle", "later"]
    assert result["before"] == result["after"]


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_the_era_choice_is_remembered_per_world_and_never_written_to_the_world():
    result = _run("""
        const saved = new Map();
        const storage = {
          getItem: key => saved.get(key) ?? null,
          setItem: (key, value) => saved.set(key, value),
        };
        const first = maps.modeFor('world_a', storage);
        maps.rememberMode('world_a', 'past', storage);
        const second = maps.modeFor('world_a', storage);
        const other = maps.modeFor('world_b', storage);
        maps.rememberMode('world_b', 'not-a-mode', storage);
        const fixed = maps.modeFor('world_b', storage);
        return {first, second, other, fixed,
                key: maps.MODE_KEY, saved: JSON.parse(saved.get(maps.MODE_KEY))};
    """)
    assert result["first"] == "current"
    assert result["second"] == "past"
    assert result["other"] == "current"
    assert result["fixed"] == "current"
    assert result["key"] == "cartovox.compendiumMapsEra"
    assert result["saved"] == {"world_a": "past", "world_b": "current"}


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_a_past_era_carries_its_own_events_and_accepted_lasting_events_before_it():
    result = _run("""
        const eras = [
          {id:'old', events:[
            {id:'lasting', persistent:true, canon_status:'author_canon'},
            {id:'short', persistent:false, canon_status:'author_canon'},
            {id:'proposal', persistent:true, canon_status:'generated_proposal'},
          ]},
          {id:'middle', events:[{id:'middle-event', persistent:true, canon_status:'author_canon'}]},
          {id:'now', events:[{id:'now-event', persistent:true}]},
        ];
        const rows = maps.eraEvents(eras, 2);
        return rows.map(row => [row.event.id, row.inherited]);
    """)
    assert result == [
        ["lasting", True],
        ["middle-event", True],
        ["now-event", False],
    ]


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_an_era_map_draws_its_points_lines_and_areas_with_the_shared_projection():
    result = _run("""
        const annotations = require('./web/map-annotations.js');
        const eras = [
          {id:'old', events:[
            {id:'road', type:'route', title:'The old road', colour:'#445566',
             persistent:true, canon_status:'author_canon',
             geometry:{type:'line', coordinates:[[0, 0], [10, 10]]}},
          ]},
          {id:'now', events:[
            {id:'town', type:'settlement', title:'A town', colour:'#778899',
             geometry:{type:'point', coordinates:[0, 0]}},
            {id:'realm', type:'border', title:'A border', colour:'#112233',
             geometry:{type:'area', coordinates:[[0, 0], [10, 0], [10, 10]]}},
            {id:'unplaced', type:'war', title:'Unplaced war', geometry:{type:'point', coordinates:[]}},
          ]},
        ];
        return maps.mapMarkup(eras, 1, {annotations, projection: annotations.projectWorld});
    """)
    assert 'class="compendium-era-marks"' in result
    assert "The old road" in result and "is-persistent" in result
    assert "A town" in result and "translate(500.00 250.00)" in result
    assert "<polygon" in result and "A border" in result
    assert "Unplaced war" not in result


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_current_day_maps_keep_the_catalogues_group_order_and_skip_unreadable_views():
    result = _run("""
        const groups = [
          {id:'terrain', title:'Terrain & geology', description:'Ground.'},
          {id:'climate', title:'Climate & seasons', description:'Weather.'},
          {id:'atlas', title:'Atlas plates', description:'Sheets.'},
        ];
        const views = [
          {id:'relief', group:'terrain', title:'Physical relief', url:'/relief.png'},
          {id:'gone', group:'terrain', title:'Missing', url:'/gone.png', available:false},
          {id:'temperature', group:'climate', title:'Annual temperature', url:'/temp.png'},
          {id:'extra', group:'projections', title:'Equal Earth', url:'/equal.png'},
        ];
        const list = maps.mapGroups(views, groups);
        return list.map(group => [group.id, group.views.map(view => view.id)]);
    """)
    assert result == [
        ["terrain", ["relief"]],
        ["climate", ["temperature"]],
        ["projections", ["extra"]],
    ]


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_the_chronicle_base_map_falls_back_to_realm_then_relief_then_the_first_sheet():
    result = _run("""
        const views = [
          {id:'relief', layout:'world-map', url:'/relief.png'},
          {id:'style_realms', layout:'world-map', url:'/realms.png'},
          {id:'globes', layout:'globe', url:'/globes.png'},
        ];
        const chosen = maps.chosenBaseView(views, 'style_realms');
        const noRealms = maps.chosenBaseView(views.filter(view => view.id !== 'style_realms'), 'style_realms');
        const onlyGlobes = maps.chosenBaseView([{id:'globes', layout:'globe', url:'/globes.png'}], 'style_realms');
        return {chosen: chosen?.id, noRealms: noRealms?.id, onlyGlobes: onlyGlobes?.id ?? null};
    """)
    assert result == {"chosen": "style_realms", "noRealms": "relief", "onlyGlobes": None}
