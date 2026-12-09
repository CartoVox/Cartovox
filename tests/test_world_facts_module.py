"""The World facts panel's browser half (web/world-facts.js): figures in the
author's units, sorting that keeps blanks last, CSV in the units on screen,
and every door to the panel placed."""

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"
NODE = shutil.which("node")


def _run(script):
    source = (
        f"const facts=require({json.dumps((WEB / 'world-facts.js').as_posix())});\n"
        + script)
    result = subprocess.run([NODE, "-e", source], capture_output=True, text=True, timeout=60)
    if result.returncode != 0:
        raise AssertionError(result.stderr.strip() or "node failed")
    return json.loads(result.stdout)


@pytest.mark.skipif(not NODE, reason="node is required")
def test_figures_follow_the_unit_preference():
    result = _run("""
      const f=facts.formatValue;
      process.stdout.write(JSON.stringify({
        metric:[f('length-m',8042,'metric'),f('area-km2',1958800,'metric'),f('flow-m3s',140558.5,'metric'),
                f('temperature-c',-49.3,'metric'),f('precipitation-mm-year',24.5,'metric'),
                f('density-per-km2',10.27,'metric'),f('wind-ms',14.8,'metric')],
        imperial:[f('length-m',8042,'imperial'),f('area-km2',1958800,'imperial'),
                  f('temperature-c',-49.3,'imperial'),f('density-per-km2',10.27,'imperial'),
                  f('distance-km',100,'imperial')],
        plain:[f('residents',4809479,'metric'),f('percent',0.33,'metric'),f('percent',38.82,'metric'),
               f('count',533,'metric'),f('years',17.7,'metric'),f('text','Motutapu','metric'),
               f('length-m',null,'metric'),f('text','','metric')]}));
    """)
    assert result["metric"] == ["8\u00a0042 m", "1\u00a0958\u00a0800 km²", "140\u00a0559 m³/s", "-49.3 °C",
                                "24.5 mm/year", "10.3 / km²", "14.8 m/s"]
    assert result["imperial"] == ["26\u00a0385 ft", "756\u00a0297 sq mi", "-56.7 °F", "26.6 / sq mi", "62 mi"]
    # Residents are an estimate: three figures, not a census count.
    assert result["plain"] == ["4\u00a0810\u00a0000", "0.33%", "38.8%", "533", "17.7 years", "Motutapu", "", ""]


@pytest.mark.skipif(not NODE, reason="node is required")
def test_measures_inside_notes_read_in_the_authors_units():
    result = _run("""
      const note='Summits rising at least {{length-m:300}} above their col, {{distance-km:500}} apart.';
      process.stdout.write(JSON.stringify([facts.prose(note,'metric'),facts.prose(note,'imperial')]));
    """)
    assert result == ["Summits rising at least 300 m above their col, 500 km apart.",
                      "Summits rising at least 984 ft above their col, 311 mi apart."]


@pytest.mark.skipif(not NODE, reason="node is required")
def test_sorting_keeps_blanks_last_both_ways():
    result = _run("""
      const rows=[{n:'b',v:2},{n:'a',v:null},{n:'c',v:9},{n:'d',v:5}];
      const col={key:'v',kind:'length-m'}, text={key:'n',kind:'text'};
      process.stdout.write(JSON.stringify({
        down:facts.sortRows(rows,col,true).map(r=>r.n),
        up:facts.sortRows(rows,col,false).map(r=>r.n),
        names:facts.sortRows(rows,text,false).map(r=>r.n)}));
    """)
    assert result == {"down": ["c", "d", "b", "a"], "up": ["b", "d", "c", "a"],
                      "names": ["a", "b", "c", "d"]}


@pytest.mark.skipif(not NODE, reason="node is required")
def test_csv_is_in_the_units_on_screen_with_each_place():
    result = _run("""
      const table={title:'Rivers',columns:[{key:'name',label:'River',kind:'text'},
        {key:'length_km',label:'Length',kind:'distance-km'},{key:'ends',label:'Ends in',kind:'text'}],
        rows:[{name:'The Sirok, "Great"',length_km:100,ends:'The sea',lat:14.75,lon:137.75},
              {name:'Dry',length_km:null,ends:'',lat:null,lon:null}]};
      const records={title:'Climate records',columns:[{key:'record',label:'Record',kind:'text'},
        {key:'value',label:'Value',kind:'measure'}],
        rows:[{record:'Hottest',value:30,value_kind:'temperature-c',lat:1,lon:2}]};
      process.stdout.write(JSON.stringify({metric:facts.tableCsv(table,'metric'),
        imperial:facts.tableCsv(table,'imperial'),records:facts.tableCsv(records,'imperial')}));
    """)
    assert result["metric"].split("\r\n")[:3] == [
        "River,Length (km),Ends in,Latitude,Longitude",
        '"The Sirok, ""Great""",100,The sea,14.75,137.75',
        "Dry,,,,",
    ]
    assert result["imperial"].split("\r\n")[1] == '"The Sirok, ""Great""",62.14,The sea,14.75,137.75'
    assert result["records"].split("\r\n")[:2] == [
        "Record,Value,Unit,Latitude,Longitude", "Hottest,86,°F,1,2"]


def test_every_door_to_the_panel_is_placed():
    index = (WEB / "index.html").read_text(encoding="utf-8")
    assert 'id="btn-world-facts"' in index and 'aria-controls="world-facts-panel"' in index
    assert 'id="world-facts-panel"' in index and 'id="btn-close-world-facts"' in index
    assert ('<script src="world-facts.js" defer type="application/x-cartovox-workspace" '
            'data-workspace-asset="world"></script>') in index
    assert '<link rel="stylesheet" href="/world-facts.css">' in index
    # The Compendium's one World reference page holds the facts section; the
    # door keeps its id for the palette, the tour and saved Back entries.
    assert re.search(r'data-view="world"[^>]*id="btn-open-world-facts"[^>]*>World<', index)
    assert 'data-view="world_facts"' not in index
    assert 'data-view="charts"' not in index and 'data-view="raw_dossier"' not in index
    focus = re.search(r'id="btn-focus-map"[^>]*aria-controls="([^"]+)"', index, re.S)
    assert focus and "world-facts-panel" in focus.group(1).split()
    manager = (WEB / "world-panel-manager.js").read_text(encoding="utf-8")
    assert "'world-facts-panel': 'btn-world-facts'" in manager
    assert "'btn-world-facts': 'world-facts-panel'" in (WEB / "dashboard-shell.js").read_text(encoding="utf-8")
    assert "['btn-world-facts', 'World facts: records and statistics'" in (
        WEB / "atlas-command.js").read_text(encoding="utf-8")
    assert "data-open-world-facts" in (WEB / "world-dashboard.js").read_text(encoding="utf-8")
    assert "control: 'btn-world-facts'" in (WEB / "map-instruments.js").read_text(encoding="utf-8")
