"""Reading room for the editor headers and route map at the largest text size."""

import pytest
from playwright.sync_api import expect

from clipped_text import format_rows, scan


pytestmark = [pytest.mark.e2e, pytest.mark.viewports("desktop", "minimum")]


def large_text(page):
    page.evaluate("""atlasAppSettings.set({appearance: {language: 'de', textScale: 1.25}})""")
    expect(page.locator("html")).to_have_attribute("lang", "de")


def test_route_stays_readable_while_editing_the_endpoints(atlas_page):
    page = atlas_page.page
    large_text(page)
    atlas_page.open_fixture_world()
    atlas_page.open_workspace("world", "travel")
    page.locator("#travel-map-foot [role=slider]").wait_for()
    page.locator("#travel-edit-route").click()
    expect(page.locator("#travel-start")).to_be_focused()
    page.evaluate("document.fonts.ready")
    area = page.locator("#travel-map-canvas").bounding_box()
    assert area["height"] >= 100, area
    assert not scan(page), format_rows(scan(page))


def test_the_gm_can_read_the_scene_and_token_source(atlas_page):
    from test_tabletop_flow import open_table, scenes

    large_text(atlas_page.page)
    page = open_table(atlas_page, scenes.create("Moonlit arena")["id"])
    page.locator('.tabletop-tabs [data-tab="context"]').click()
    page.locator("#tabletop-source").scroll_into_view_if_needed()
    page.evaluate("document.fonts.ready")
    assert not scan(page), format_rows(scan(page))
