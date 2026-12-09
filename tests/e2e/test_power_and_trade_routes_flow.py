import json

import pytest
from playwright.sync_api import expect

from tests.e2e.clipped_text import SCAN
from tests.e2e.conftest import FIXTURE_ID

pytestmark = [pytest.mark.e2e, pytest.mark.viewports("desktop")]


def _power_fixture(world):
    place = {"id": "poi_1", "name": "The Bell of Glass", "kind": "Resonance",
             "lat": 12, "lon": -55, "location": "12°N, 55°W", "extent_km2": 25,
             "origin_legend": "It rings at dawn.", "supernatural_phenomenon": "Light echoes.",
             "system": {}, "rumored_relic": None}
    for filename in ("world_lore.generated.json", "world_lore.json", "world_summary.json"):
        path = world / filename
        data = json.loads(path.read_text())
        if filename == "world_summary.json":
            data["places_of_power"] = [place]
            data["names"]["powers"] = {"P1": place["name"]}
            if "lore" in data:
                data["lore"]["places_of_power"] = [place]
        else:
            data["places_of_power"] = [place]
        path.write_text(json.dumps(data))


def test_edit_and_drag_a_place_of_power_and_undo(atlas_page):
    page = atlas_page.page
    world = atlas_page.server.data_root / "worlds" / FIXTURE_ID
    _power_fixture(world)
    atlas_page.open_fixture_world()
    atlas_page.open_world_tool("#btn-lore-overlay")
    marker = page.locator('#lore-map-overlay [data-power-id="P1"]')
    expect(marker).to_be_visible()
    marker.click()
    card = page.locator("#lore-feature-card")
    assert not page.evaluate(SCAN, {"candidates": '[data-lore-action="power-edit"]', "userText": []})
    card.get_by_role("button", name="Edit", exact=True).click()
    field = page.locator('[data-describe-field="places_of_power|poi_1|origin_legend"]')
    expect(field).to_be_visible()
    field.fill("The bell sounds on the longest night.")
    page.wait_for_function("""async () => (await (await fetch(
      '/api/worlds/world_professionalization/lore_overrides')).json()).overrides
      .places_of_power?.poi_1?.origin_legend === 'The bell sounds on the longest night.'""", timeout=40_000)
    expect(page.locator('[data-describe-field="places_of_power|poi_1|name"]')).to_have_value("The Bell of Glass")
    page.locator('.workspace-btn[data-workspace="world"]').click()
    atlas_page.wait_for_map_ready()
    expect(marker).to_be_visible()
    original = float(marker.get_attribute("data-lon"))
    box = marker.bounding_box()
    x, y = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
    page.mouse.move(x, y)
    page.mouse.down()
    page.mouse.move(x + 75, y - 24, steps=5)
    page.mouse.up()
    expect(page.locator("#power-move-status")).to_have_text("Place moved.", timeout=45_000)
    moved = float(marker.get_attribute("data-lon"))
    assert abs(moved - original) > 1
    canon = json.loads((world / "lore_overrides.json").read_text())["places_of_power"]["poi_1"]
    assert abs(canon["map_position"][0] - moved) < 0.001
    assert canon["origin_legend"] == "The bell sounds on the longest night."
    card.get_by_role("button", name="Undo move").click()
    expect(page.locator("#power-move-status")).to_have_text("Undone.", timeout=45_000)
    assert float(marker.get_attribute("data-lon")) == original


def _click_map(page, fractions):
    for fx, fy in fractions:
        point = page.evaluate("""([fx, fy]) => {
          const img = document.getElementById('active-map-img');
          const rect = AtlasMapGeometry.geoRectForImage(img, currentGeoFrame());
          return [rect.left + fx * rect.width, rect.top + fy * rect.height];
        }""", [fx, fy])
        page.mouse.click(*point)


def test_draw_and_edit_a_trade_route_from_its_tab(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    atlas_page.open_world_tool("#btn-trade-flows")
    page.get_by_role("tab", name="Trade routes").click()
    panel = page.get_by_role("tabpanel", name="Trade routes")
    expect(panel).to_be_visible()
    panel.get_by_role("button", name="Draw route").click()
    candidates = "#trade-flows [role=tab], #trade-route-content button, #trade-route-content select"
    for language in ("de", "fr", "es", "pt", "pl", "en"):
        page.evaluate("lang => window.__atlasInterfaceLanguage.set(lang)", language)
        assert not page.evaluate(SCAN, {"candidates": candidates, "userText": []}), language
    panel.get_by_role("textbox", name="Name").fill("Amber Passage")
    _click_map(page, [(0.26, 0.33), (0.40, 0.40), (0.54, 0.47)])
    expect(page.locator("#trade-flow-overlay [data-trade-waypoint]")).to_have_count(3)
    panel.get_by_role("button", name="Save route").click()
    expect(panel.get_by_role("status")).to_have_text("Trade route saved.", timeout=45_000)
    world = atlas_page.server.data_root / "worlds" / FIXTURE_ID
    overrides = world / "lore_overrides.json"
    before = json.loads(overrides.read_text())["trade"]["drawn_routes"][0]
    expect(page.locator("#trade-flow-overlay .trade-route-line")).to_be_visible()
    panel.get_by_role("button", name="Edit route").click()
    panel.get_by_role("textbox", name="Name").fill("Amber Passage in Winter")
    panel.locator('select[name="point"]').select_option("1")
    panel.get_by_role("button", name="Move point", exact=True).click()
    _click_map(page, [(0.35, 0.28)])
    panel.get_by_role("button", name="Save route").click()
    expect(panel.get_by_role("status")).to_have_text("Trade route saved.", timeout=45_000)
    after = json.loads(overrides.read_text())["trade"]["drawn_routes"][0]
    assert after["id"] == before["id"]
    assert after["coordinates"][1] != before["coordinates"][1]
    assert after["coordinates"][::2] == before["coordinates"][::2]
    page.get_by_role("tab", name="Trade flows").click()
    page.get_by_role("tab", name="Trade routes").click()
    expect(panel.get_by_text("Amber Passage in Winter", exact=True)).to_be_visible(timeout=30_000)
