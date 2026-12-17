"""Settings, Performance: the map pace is chosen on this computer."""
import json

import pytest
from playwright.sync_api import expect

pytestmark = pytest.mark.e2e


def test_the_map_pace_is_chosen_and_kept(atlas_page):
    page = atlas_page.page
    page.locator("[data-app-settings-launcher]:visible").click()
    page.locator('[data-settings-section="performance"]').click()
    select = page.locator("#settings-map-pace-select")
    expect(select).to_be_visible()
    select.scroll_into_view_if_needed()
    box = select.bounding_box()
    size = page.viewport_size
    assert box is not None and size is not None
    assert box["width"] >= 80
    assert 0 <= box["x"] and box["x"] + box["width"] <= size["width"] + 1
    assert 0 <= box["y"] and box["y"] + box["height"] <= size["height"] + 1
    expect(select).to_have_value("adaptive")
    note = page.locator("#settings-map-pace-note")
    expect(note).to_contain_text("A world is the same at any pace.")
    stored = atlas_page.server.data_root / "performance.json"

    def saved_performance(response):
        return (response.url.endswith("/api/performance") and response.request.method == "POST"
                and response.ok)

    with page.expect_response(saved_performance):
        select.select_option("quiet")
    assert json.loads(stored.read_text(encoding="utf-8"))["map_pace"] == "quiet"
    with page.expect_response(saved_performance):
        select.select_option("adaptive")
    assert "map_pace" not in json.loads(stored.read_text(encoding="utf-8"))
