"""Inspecting a place posts the weather station for that place."""

import pytest
from playwright.sync_api import expect

pytestmark = pytest.mark.e2e


def test_a_place_posts_its_station(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    page.evaluate("() => inspectMapCell(10, -20)")
    expect(page.locator("#cell-inspector")).to_be_visible()
    station = page.locator("#cell-section-station")
    expect(station.get_by_text("Weather station", exact=True)).to_be_visible()
    expect(station.get_by_text("Wind", exact=True)).to_be_visible()
    expect(station.get_by_text(
        "The hour of high water at this shore is not modelled.")).to_be_visible()
    expect(station.get_by_text("Reading the station…")).to_have_count(0)
