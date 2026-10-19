"""Measured era discovery must never choose from timetable labels or keep an era."""

import json
from pathlib import Path
import shutil
import subprocess

import pytest


ROOT = Path(__file__).resolve().parents[1]
NODE = shutil.which("node")
pytestmark = pytest.mark.skipif(not NODE, reason="node is required for the Deep Time controller")


def run_js(source):
    module = json.dumps(str(ROOT / "web" / "geologic-history.js"))
    result = subprocess.run(
        [NODE, "-e", f"const geologic = require({module});\n{source}"],
        capture_output=True, text=True, timeout=30, check=True,
    )
    return json.loads(result.stdout)


def era(age, share, bodies, phase="unrelated timetable phase", **events):
    return {"age_myr": age, "phase": phase, "metrics": {
        "largest_land_component_share": share, "land_components": bodies,
    }, "events_since_previous_snapshot": events}


@pytest.mark.parametrize("stage, snapshots, expected", [
    ("assembled", [era(0, 1, 1), era(20, .75, 3), era(40, .65, 3, "assembled supercontinent")], 1),
    ("dispersed", [era(0, .55, 2), era(20, .55, 3), era(40, .8, 3, "dispersal")], 1),
    ("breakup", [era(0, .9, 1), era(20, .87, 2, continental_rifting=12),
                era(40, .8, 3), era(60, .79, 4, opened_rift=12)], 1),
    ("breakup", [era(0, .9, 1), era(20, .85, 2, opened_rift=1)], 1),
    ("assembled", [era(100, .8, 2), era(40, .9, 2)], 0),
])
def test_matches_measured_geography_and_chooses_latest_age(stage, snapshots, expected):
    result = run_js(f"""
      const history = {{snapshots:{json.dumps(snapshots)}}};
      process.stdout.write(JSON.stringify(geologic.findHistoryStage(history, {json.dumps(stage)})));
    """)
    assert result["index"] == expected
    assert "Preview only" in result["message"]
    assert "Criterion:" in result["message"]


@pytest.mark.parametrize("stage, snapshots", [
    ("dispersed", [era(0, .6, 3, "dispersal"), era(20, .5, 2, "dispersal")]),
    ("breakup", [era(0, .9, 1), era(20, .8, 2, "breakup")]),
    ("breakup", [era(0, .9, 1), era(20, .88, 2, continental_rifting=200)]),
    ("breakup", [era(20, .9, 1), era(20, .8, 2, continental_rifting=200)]),
    ("breakup", [era(0, .9, 1), era(20, .8, 2, continental_rifting="200")]),
    ("assembled", [era(0, .7, 2, "assembled supercontinent")]),
])
def test_no_match_is_explicit_and_does_not_fall_back_to_phase(stage, snapshots):
    result = run_js(f"""
      process.stdout.write(JSON.stringify(geologic.findHistoryStage(
        {{snapshots:{json.dumps(snapshots)}}}, {json.dumps(stage)})));
    """)
    assert result["index"] is None
    assert "No saved era matches" in result["message"]


def test_legacy_or_invalid_metrics_are_not_reinterpreted_as_land_measurements():
    result = run_js("""
      const histories = [null, {snapshots:'bad'}, {snapshots:[{age_myr:0, metrics:{
        continental_components:3, largest_continental_component_share:.2}}]},
        {snapshots:[{age_myr:0, metrics:{land_components:3, largest_land_component_share:null}}]},
        {snapshots:[{age_myr:0, metrics:{land_components:3.5, largest_land_component_share:.2}}]},
        {snapshots:[{age_myr:0, metrics:{land_components:3, largest_land_component_share:0}}]}];
      process.stdout.write(JSON.stringify(histories.map(history =>
        geologic.findHistoryStage(history, 'dispersed'))));
    """)
    assert all(row["index"] is None for row in result)
    assert all("measurements needed" in row["message"] for row in result)


def test_preview_pauses_playback_and_keeps_foundation_and_generation_untouched():
    rows = [era(0, 1, 1), era(20, .5, 3)]
    result = run_js(f"""
      const history = {{id:'history_test', snapshots:{json.dumps(rows)},
        selected_foundation:{{selected_age_myr:0}}}};
      const nodes = {{}};
      const node = id => nodes[id] ??= {{textContent:'', innerHTML:'',
        classList:{{toggle(){{}}}}}};
      const elements = {{historyTimeline:{{}}, historyFrame:{{}},
        historyPlayToggle:{{setAttribute(){{}}}}, btnSelectEra:{{}}, btnPromoteEra:{{}}}};
      const state = {{activeGeologicHistory:history, activeGeologicSnapshot:0, historyPlaybackTimer:17}};
      const calls = [];
      const controller = geologic.create({{document:{{getElementById:node}}, state, elements,
        clearInterval:id => calls.push(['pause',id]), fetch:() => calls.push(['fetch']),
        triggerFullGeneration:() => calls.push(['generate'])}});
      const found = controller.findStage('dispersed');
      const afterFound = state.activeGeologicSnapshot;
      const miss = controller.findStage('breakup');
      process.stdout.write(JSON.stringify({{found, miss, afterFound,
        afterMiss:state.activeGeologicSnapshot, selected:history.selected_foundation.selected_age_myr,
        timeline:elements.historyTimeline.value, promoteDisabled:elements.btnPromoteEra.disabled,
        status:nodes['history-stage-result'].textContent, timer:state.historyPlaybackTimer, calls}}));
    """)
    assert result["found"]["index"] == 1
    assert result["miss"]["index"] is None
    assert result["afterFound"] == result["afterMiss"] == 1
    assert result["selected"] == 0
    assert result["timeline"] == "1"
    assert result["promoteDisabled"] is True
    assert result["timer"] is None
    assert result["calls"] == [["pause", 17]]
    assert "No saved era matches" in result["status"]
