"""Browser journey for B19: Waterworks World map selection card, rename, flow chart, and gazetteer."""
from __future__ import annotations

import json
from pathlib import Path

import pytest
from playwright.sync_api import expect

pytestmark = pytest.mark.e2e


def test_waterworks_click_card_rename_flow_chart_and_gazetteer(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()

    # Seed a saved dam (with monthly flow & drowned town) into the open fixture world.
    world_id = page.evaluate("() => state.activeWorldId")
    from world.paths import worlds_root
    wdir = Path(worlds_root()) / world_id
    (wdir / "dams.json").write_text(json.dumps({
        "schema_version": 1,
        "dams": [{
            "id": "settlement:dam:drawn:ed_dam_e2e",
            "edit_id": "ed_dam_e2e",
            "number": 1,
            "name": "Stonegate Dam",
            "reservoir_name": "Stonegate Reservoir",
            "points": [[-10.0, 5.0], [10.0, 5.0]],
            "cells": [[45, 85], [45, 95]],
            "status": "applied",
            "crest_m": 210.0,
            "bed_m": 120.0,
            "area_km2": 940.0,
            "volume_km3": 28.5,
            "max_depth_m": 90.0,
            "submerged": ["Old Ford"],
            "shore": [[[-10.0, 5.0], [10.0, 5.0], [10.0, 12.0], [-10.0, 12.0]]],
            "flow": {
                "before_m3s": [30.0, 45.0, 80.0, 160.0, 220.0, 190.0, 110.0, 60.0, 40.0, 28.0, 24.0, 28.0],
                "after_m3s": [75.0, 78.0, 84.0, 96.0, 112.0, 108.0, 96.0, 86.0, 82.0, 78.0, 76.0, 75.0],
                "evaporation_m3s": 3.1,
                "fill_years": 1.2,
                "low_month": 10,
                "high_month": 4,
                "low_change": 2.1,
                "high_change": -0.49,
                "months_from": "midwinter",
            },
        }],
    }), encoding="utf-8")

    # Reload and open the world so the lore overlay includes the saved dam.
    atlas_page.reload()
    atlas_page.open_fixture_world()

    # Enable Landmarks / lore overlay so the dam route is drawn on the World map.
    atlas_page.open_world_tool("#btn-lore-overlay")
    dam_path = page.locator('#lore-map-overlay path.lore-route.is-dams[tabindex="0"]').first
    expect(dam_path).to_be_attached(timeout=15_000)

    # Click/activate the dam on the World map to open its selection card.
    dam_path.dispatch_event("dblclick")
    card = page.locator("#lore-feature-card")
    expect(card).to_be_visible(timeout=15_000)
    expect(page.locator("#lore-feature-name")).to_have_text("Stonegate Dam")
    expect(card.locator(".ww-flow-svg")).to_be_visible()
    expect(card).to_contain_text("Old Ford")

    # Rename the dam from its selection card.
    page.locator("#waterworks-name-input").fill("Silvergate Dam")
    card.locator('[data-lore-action="waterworks-rename"]').click()
    expect(page.locator("#waterworks-card-status")).to_contain_text("Name saved.", timeout=15_000)
    expect(page.locator("#lore-feature-name")).to_have_text("Silvergate Dam")

    # Open the dam's gazetteer dossier directly from the card and check the monthly flow chart.
    card.locator('[data-lore-action="waterworks-dossier"]').click()
    dossier_chart = page.locator(".gazetteer-article-body .ww-flow-svg").first
    expect(dossier_chart).to_be_visible(timeout=15_000)
    expect(page.locator(".gazetteer-article-body")).to_contain_text("Old Ford")


@pytest.mark.viewports("desktop", reason="one flat sheet with an applied dam and canal")
def test_flat_world_dam_opens_from_the_map_and_can_be_renamed(atlas_page):
    from tests.test_flat_publish import build_sheet_waterworks
    from world.manager import rebuild_index
    from world.manifest import ensure_manifest, read_json, record_revision
    from world.paths import worlds_root

    world_id = 'world_flat_waterworks_journey'
    folder = Path(worlds_root()) / world_id
    build_sheet_waterworks(folder)
    ensure_manifest(str(folder), world_id=world_id, seed=5, name="Waterworks Sheet", project_status="completed")
    record_revision(str(folder), kind="generate", label="Waterworks Sheet",
                    resolved_config=read_json(str(folder / "world_config.json"), {}))
    rebuild_index()
    atlas_page.reload()
    page = atlas_page.page
    page.get_by_role('button', name='Open Waterworks Sheet', exact=True).click()
    atlas_page.open_world_tool("#btn-lore-overlay")
    dam = page.locator('#lore-map-overlay path.lore-route.is-dams[tabindex="0"]').first
    expect(dam).to_be_attached(timeout=30000)
    dam.dispatch_event("dblclick")
    card = page.locator("#lore-feature-card")
    expect(card.locator(".ww-flow-svg")).to_be_visible()
    page.get_by_role("textbox", name="Waterwork name").fill("East Bank Dam")
    card.locator('[data-lore-action="waterworks-rename"]').click()
    expect(page.locator("#waterworks-card-status")).to_contain_text("Name saved.")
    expect(page.locator("#lore-feature-name")).to_have_text("East Bank Dam")
