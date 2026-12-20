"""The Codex Lands gazetteer expresses saved physiography without lore guesses."""

from __future__ import annotations

from app_composition_probe import run_world_open_probe


import json
from pathlib import Path
import shutil
import subprocess
import textwrap

import pytest


ROOT = Path(__file__).resolve().parents[1]
INDEX = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
APP = (ROOT / "web" / "app.js").read_text(encoding="utf-8")
LANDS = (ROOT / "web" / "lands-browser.js").read_text(encoding="utf-8")
CODEX = (ROOT / "web" / "codex-browser.js").read_text(encoding="utf-8")
STYLES = (ROOT / "web" / "styles.css").read_text(encoding="utf-8")
NODE = shutil.which("node")


def _between(source: str, start: str, end: str) -> str:
    return source.split(start, 1)[1].split(end, 1)[0]


def _run_grouping(script: str):
    module = (ROOT / "web" / "lands-browser.js").as_posix()
    result = subprocess.run(
        [NODE, "-e", textwrap.dedent(f"""
            const lands = require({json.dumps(module)});
            const groupLandRegions = lands.create().groupRegions;
            {script}
        """)],
        capture_output=True, text=True, timeout=60,
    )
    if result.returncode:
        raise AssertionError(result.stderr.strip() or "node failed")
    return json.loads(result.stdout)


@pytest.mark.skipif(NODE is None, reason="node is required for Lands policy")
def test_regions_group_by_landform_and_sort_by_area_before_name():
    result = _run_grouping("""
        const regions = [
          {id: 'small', name: 'Zulu', label: 'plain', landform: 'plain',
           character: 'temperate', area_km2: 10},
          {id: 'large', name: 'Alpha', label: 'plain', landform: 'plain',
           character: 'temperate', area_km2: 30},
          {id: 'range', name: 'Needles', label: 'range', landform: 'mountains',
           character: 'frozen', area_km2: 20},
        ];
        process.stdout.write(JSON.stringify({
          groups: groupLandRegions(regions, '').map(group => ({
            key: group.key, ids: group.regions.map(region => region.id),
          })),
          search: groupLandRegions(regions, 'temperate')
            .flatMap(group => group.regions.map(region => region.id)),
        }));
    """)
    assert result == {
        "groups": [
            {"key": "mountains", "ids": ["range"]},
            {"key": "plain", "ids": ["large", "small"]},
        ],
        "search": ["large", "small"],
    }


@pytest.mark.skipif(NODE is None, reason="node is required for Lands formatting")
def test_missing_land_measurements_are_not_rendered_as_zero():
    result = _run_grouping("""
        const format = lands.create().formatNumber;
        process.stdout.write(JSON.stringify({
          missing: [null, undefined, '', ' ', NaN, Infinity, 'unknown', true, false]
            .map(value => format(value)),
          zero: [format(0), format('0')],
        }));
    """)
    assert result == {'missing': [None] * 9, 'zero': ['0', '0']}


def test_lands_is_available_without_lore_and_resets_on_world_switch():
    renderer = _between(CODEX, 'function renderActiveCodexView', 'function openCodexArticle')
    # The no-writing guard comes after Lands. (The opening wait above both
    # also reads `!lore && !dossier`, 239b2c3a4, but only while a world opens.)
    assert renderer.index("view === 'lands'") < renderer.index('if (!lore && !dossier')
    result = run_world_open_probe("""
      state.landGazetteer={report:{regions:[{id:'old'}]}};state.activeLandRegionId='old';
      state.landGazetteerLoadingWorldId='previous';
      state.landRegionDetails=new Map([['old',{id:'old'}]]);state.landRegionLoading=new Set(['old']);
      await openWorld();
      return {id:state.activeWorldId,gazetteer:state.landGazetteer,region:state.activeLandRegionId,
        loadingWorld:state.landGazetteerLoadingWorldId,details:[...state.landRegionDetails],loading:[...state.landRegionLoading]};
    """)
    assert result == {'id': 'saved', 'gazetteer': None, 'region': None, 'loadingWorld': None,
                      'details': [], 'loading': []}


