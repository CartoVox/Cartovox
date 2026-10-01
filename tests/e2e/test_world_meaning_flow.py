"""What this world means: the World panel's findings open their maps.

A finding is a door. Pressing "Show on the map" must leave the author on the
decision map it was read from, at the layer it was read from, with the place
it names marked; "Why?" must open the cell inspector there. A world whose
saved data cannot support a finding shows no card at all rather than an
empty one.
"""

from __future__ import annotations

import shutil

import numpy as np
import pytest
from playwright.sync_api import expect

from conftest import _build_saved_fixture


pytestmark = pytest.mark.e2e

WORLD_ID = "world_meaning_fixture"
WORLD_NAME = "Meaning Test World"


def _add_decision_fields(world_dir) -> None:
    """Give the browser fixture the saved fields the findings read.

    The shared fixture is a small world without soils, aridity or
    floodplains; this copy gains a dry west so that water security has
    something to say, and every decision map it needs becomes available.
    """
    path = world_dir / "world_data.npz"
    with np.load(path) as saved:
        fields = {name: saved[name] for name in saved.files}
    land = fields["land"].astype(bool)
    columns = np.indices(land.shape)[1]
    west = land & (columns < 12)
    fields["aridity"] = np.where(west, 0.12, 1.4).astype(np.float32)
    fields["groundwater_storage_mm"] = np.where(west, 15.0, 900.0).astype(np.float32)
    fields["runoff_annual_mm"] = np.where(
        west, 4.0, fields["runoff_annual_mm"]).astype(np.float32)
    shape = land.shape
    fields["soil_fertility"] = np.full(shape, 0.7, dtype=np.float32)
    fields["soil_depth_m"] = np.full(shape, 1.4, dtype=np.float32)
    fields["soil_drainage"] = np.full(shape, 0.6, dtype=np.float32)
    fields["floodplain_width_km"] = np.where(
        fields["is_river"], 8.0, 0.0).astype(np.float32)
    np.savez_compressed(path, **fields)


@pytest.fixture
def meaning_page(atlas_page):
    from world.manager import rebuild_index

    world_path = atlas_page.server.data_root / "worlds" / WORLD_ID
    if world_path.exists():
        shutil.rmtree(world_path)
    try:
        world_dir = _build_saved_fixture(
            WORLD_ID, WORLD_NAME, "Meaning fixture baseline")
        _add_decision_fields(world_dir)
        atlas_page.reload()
        yield atlas_page
    finally:
        if world_path.exists():
            shutil.rmtree(world_path)
        rebuild_index()


def _open_world(atlas_page, name: str) -> None:
    page = atlas_page.page
    page.get_by_role("button", name=f"Open {name}", exact=True).click()
    page.locator("#tab-studio.active").wait_for(state="visible")
    page.wait_for_function(
        "name => document.getElementById('active-world-title')"
        "?.textContent?.includes(name)", arg=name)


def test_a_finding_opens_its_decision_map_at_the_place_it_names(meaning_page):
    page = meaning_page.page
    _open_world(meaning_page, WORLD_NAME)
    meaning_page.open_world_panel()
    findings = page.locator("#world-meaning .world-meaning-finding")
    expect(findings.first).to_be_visible()
    expect(page.locator("#world-meaning-title")).to_have_text(
        "What this world means")

    data = page.evaluate(
        f"fetch('/api/worlds/{WORLD_ID}/meaning').then(r => r.json())")
    shown = data["findings"]
    assert 2 <= len(shown) <= 4
    assert findings.count() == len(shown)
    # The card says what the server measured, in its order.
    for index, finding in enumerate(shown):
        expect(findings.nth(index).locator(".world-meaning-sentence")) \
            .to_have_text(finding["sentence"])
    water = next(row for row in shown if row["id"] == "water_security")
    row = page.locator(
        '#world-meaning .world-meaning-finding[data-meaning-id="water_security"]')

    row.locator(".world-meaning-open").click()
    page.wait_for_function(
        "view => state.activeLayer === view", arg=water["map"]["view"])
    variant = page.evaluate(
        "key => state.dynamicMapFilters[key]?.variant",
        f"{WORLD_ID}:{water['map']['view']}")
    assert variant == water["map"]["variant"] == "drought_exposure"
    expect(page.locator(".map-focus-marker")).to_have_count(1)
    expect(page.locator("#map-view-name")).to_contain_text("Water security")

    # Why? asks the cell inspector about the same cell.
    meaning_page.open_world_panel()
    row.locator(".world-meaning-why").click()
    expect(page.locator("#cell-inspector")).to_be_visible()
    expect(page.locator("#cell-why")).to_contain_text(
        "Why is the climate here?", timeout=20_000)


def test_a_world_without_the_fields_shows_no_card(atlas_page):
    page = atlas_page.page
    with page.expect_response(lambda response: response.url.endswith(
            "/meaning")) as answer:
        atlas_page.open_fixture_world()
        atlas_page.open_world_panel()
    assert answer.value.ok
    assert answer.value.json()["findings"] == []
    expect(page.locator("#world-meaning")).to_be_hidden()
    expect(page.locator("#world-meaning .world-meaning-finding")).to_have_count(0)
