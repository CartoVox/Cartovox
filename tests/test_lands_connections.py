"""Existing region-aware surfaces route to the Lands page without merging tools."""

from __future__ import annotations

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
    inspector = _between(INSPECTOR, "function renderCell", "function renderClimateWhy")
    assert 'data-ui-action="open-land-region"' in inspector
    assert 'data-land-region="${escapeHtml(nr.id)}"' in inspector
    assert "escapeHtml(nr.name || nr.label)" in inspector

    actions = _between(APP, "function setupDelegatedActions", "let textInputResolver")
    assert "case 'open-land-region':" in actions
    assert "showLandRegionPage(control.dataset.landRegion)" in actions


def test_region_page_links_to_map_and_regional_lens_as_distinct_actions():
    detail = _between(
        LANDS, "function renderLandRegionDetail", "async function loadLandGazetteer")
    assert "land-show-map" in detail
    assert "land-open-lens" in detail
    assert "detail.centroid?.latitude_deg" in detail
    assert "detail.centroid?.longitude_deg" in detail

    actions = _between(APP, "function setupDelegatedActions", "let textInputResolver")
    assert "case 'land-show-map':" in actions
    assert "focusWorldMapCoordinate" in actions
    assert "case 'land-open-lens':" in actions
    assert "loadRegionAt" in actions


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
