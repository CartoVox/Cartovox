"""Existing region-aware surfaces route to the Lands page without merging tools."""

from __future__ import annotations

from app_composition_probe import run_app_section


import json
from pathlib import Path
import tempfile

from world import search_index


ROOT = Path(__file__).resolve().parents[1]
APP = (ROOT / "web" / "app.js").read_text(encoding="utf-8")
INTERACTIONS = (ROOT / "web" / "map-interactions.js").read_text(encoding="utf-8")
INSPECTOR = (ROOT / "web" / "cell-inspector.js").read_text(encoding="utf-8")
LANDS = (ROOT / "web" / "lands-browser.js").read_text(encoding="utf-8")
CODEX = (ROOT / "web" / "codex-browser.js").read_text(encoding="utf-8")


def _between(source: str, start: str, end: str) -> str:
    return source.split(start, 1)[1].split(end, 1)[0]


def test_natural_region_map_click_requests_the_lands_page():
    click = _between(
        INTERACTIONS, "function handleImageClick", "function closeCellInspector")
    assert "state.activeLayer === 'natural_regions'" in click
    assert "openNaturalRegion: true" in click

    inspector = _between(INSPECTOR, "async function inspect", "function renderCell")
    assert "options.openNaturalRegion" in inspector
    assert "data.natural_region?.id" in inspector
    assert "showLandRegionPage" in inspector


def test_cell_inspector_region_name_is_an_in_app_link():
    inspector = _between(INSPECTOR, 'function renderCell', 'function renderClimateWhy')
    assert 'data-ui-action="open-land-region"' in inspector
    assert 'data-land-region="${escapeHtml(nr.id)}"' in inspector
    assert 'escapeHtml(nr.name || nr.label)' in inspector
    calls = run_app_section('shell', """
      let click;const calls=[];document.addEventListener=(name,handler)=>{if(name==='click')click=handler;};
      actions.showLandRegionPage=id=>calls.push(id);section.setupDelegatedActions();
      const control={tagName:'BUTTON',dataset:{uiAction:'open-land-region',landRegion:'r&1'},hasAttribute:()=>false};
      click({target:{closest:()=>control},preventDefault(){}});return calls;
    """)
    assert calls == ['r&1']


def test_region_page_links_to_map_and_regional_lens_as_distinct_actions():
    detail = _between(LANDS, 'function renderLandRegionDetail', 'async function loadLandGazetteer')
    assert 'land-show-map' in detail and 'land-open-lens' in detail
    assert 'detail.centroid?.latitude_deg' in detail and 'detail.centroid?.longitude_deg' in detail
    calls = run_app_section('shell', """
      let click;const calls=[];document.addEventListener=(name,handler)=>{if(name==='click')click=handler;};
      actions.focusWorldMapCoordinate=(...args)=>calls.push(['map',...args]);
      actions.loadRegionAt=(...args)=>calls.push(['lens',...args]);section.setupDelegatedActions();
      for(const uiAction of ['land-show-map','land-open-lens'])for(const latitude of ['-12.5','bad']){
        const control={tagName:'BUTTON',dataset:{uiAction,latitude,longitude:'179'},hasAttribute:()=>false};
        click({target:{closest:()=>control},preventDefault(){}});
      }
      return calls;
    """)
    assert calls == [['map', -12.5, 179, 'natural_regions', False],
                      ['map', -12.5, 179, 'natural_regions', False], ['lens', -12.5, 179]]


def test_external_land_navigation_opens_the_codex_before_the_region():
    navigation = _between(
        LANDS, "function showLandRegionPage", "function renderLandsView")
    assert "switchTab('dossier')" in navigation
    assert "openLandRegion(regionId)" in navigation


def test_generic_codex_links_open_the_write_workspace():
    navigation = _between(
        CODEX, "function openCodexView", "function setupCodexBrowser")
    assert "switchTab('dossier')" in navigation
    assert navigation.index("selectView(view)") < navigation.index(
        "switchTab('dossier')")


def test_search_reference_identifies_the_exact_region_page():
    with tempfile.TemporaryDirectory() as root:
        world = Path(root) / "world_test"
        world.mkdir()
        (world / "world.json").write_text(
            json.dumps({"id": "world_test", "name": "Test World"}),
            encoding="utf-8",
        )
        (world / "physiography.json").write_text(json.dumps({
            "regions": [{
                "id": "phys_0042",
                "name": "The Copper Hills",
                "label": "temperate hills",
                "landform": "hills",
                "character": "temperate",
                "centroid": {"latitude_deg": 12.5, "longitude_deg": -30.0},
            }],
        }), encoding="utf-8")

        records = search_index.build_world_records(
            str(world), "world_test", "Test World")
        region = next(row for row in records if row["title"] == "The Copper Hills")

    assert region["reference"] == "physiography:phys_0042"
    assert region["latitude_deg"] == 12.5
    assert region["longitude_deg"] == -30.0
