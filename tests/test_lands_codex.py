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


def test_lands_precedes_politics_in_the_codex_navigation():
    lands = INDEX.index('data-view="lands"')
    realms = INDEX.index('data-view="realms"')
    assert lands < realms
    assert 'placeholder="Search the Compendium and lands"' in INDEX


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


def test_lands_fetches_collection_and_detail_without_unescaped_path_parts():
    block = _between(
        LANDS, "async function loadLandGazetteer", "function retryLandGazetteer")
    assert "/physiography`" in block
    assert "/physiography/${encodeURIComponent(regionId)}`" in block
    assert "response.ok" in block
    assert "state.activeWorldId !== worldId" in block


def test_lands_renderer_uses_text_nodes_for_every_saved_region_string():
    block = _between(
        LANDS, "function createLandElement", "async function loadLandGazetteer")
    assert "textContent" in block
    assert "replaceChildren" in block
    assert "innerHTML" not in block
    assert "setAttribute('data-land-region'" in block


def test_region_page_labels_every_planned_measurement_and_its_unit():
    block = _between(
        LANDS, "function renderLandRegionDetail", "async function loadLandGazetteer")
    assert "What it is made of" in block
    assert "What happens there" in block
    for label in (
        "Landform", "Character", "Area", "Share of land",
        "Elevation range", "Median elevation", "Regional relief",
        "Mean temperature", "Moisture index", "Distance to coast",
        "Dominant biome", "Dominant bedrock", "Centroid",
        "Stable region ID", "Naming vocabulary",
    ):
        assert label in block
    # Physical units are selected at display time; the renderer must identify
    # their canonical measurement kinds instead of hard-coding Metric labels.
    for kind in ("area-km2", "length-m", "temperature-c", "distance-km"):
        assert f"displayUnit('{kind}'" in block or f"displayUnitRange('{kind}'" in block
    for unit in ("%", "unitless", "per cell"):
        assert unit in block
    assert "Neighbours" in block
    assert "saved simulation cells" in block
    assert "did not create features below one saved cell" in block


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
    assert renderer.index("view === 'lands'") < renderer.index('!lore && !dossier')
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


def test_lands_layout_has_desktop_and_phone_reading_shapes():
    for selector in (
        ".lands-browser", ".land-region-list", ".land-region-button",
        ".land-fact-grid", ".land-neighbour-list",
    ):
        assert selector in STYLES
    mobile_rule = STYLES.index(".land-region-list, .land-fact-grid")
    mobile_start = STYLES.rfind(
        "@media (max-width: 760px)", 0, mobile_rule)
    assert mobile_start >= 0
    mobile = STYLES[mobile_start:mobile_rule + 200]
    assert ".land-region-list" in mobile
    assert ".land-fact-grid" in mobile
