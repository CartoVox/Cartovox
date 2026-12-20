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


def test_ring_setup_fits_the_reopened_preview(atlas_page):
    import shutil
    import test_ringworld_3d_flow as ring

    world = ring._build_ring()
    try:
        page = ring._open(atlas_page, ring.WORLD_NAME)
        large_text(page)
        if page.locator("#flat-world-card").is_hidden():
            page.locator("#ring-preview").click()
        page.locator("#ringworld-new-from-settings").scroll_into_view_if_needed()
        rows = [r for r in scan(page) if r["selector"] == "#ringworld-new-from-settings"]
        assert not rows, format_rows(rows)
    finally:
        atlas_page.leave()
        shutil.rmtree(world, ignore_errors=True)


def test_sheet_setup_shows_the_net_and_handles_missing_routes(atlas_page):
    from tests.e2e.map_shell import open_world_export_formats

    page = atlas_page.page
    large_text(page)
    atlas_page.open_fixture_world()
    for kind in ("polyhedral-map", "print-stl", "schematic-map"):
        open_world_export_formats(page)
        page.locator("#btn-dl-" + kind).click()
        modal = page.locator("#" + kind + "-modal")
        expect(modal).to_be_visible()
        if kind == "polyhedral-map":
            expect(modal.locator(".sheet-comparison svg")).to_have_count(2)
        elif kind == "schematic-map":
            expect(modal.locator("#schematic-map-note")).not_to_be_empty()
            expect(modal.locator("#btn-schematic-map-export")).to_be_disabled()
        assert not scan(page), format_rows(scan(page))
        page.keyboard.press("Escape")


def test_preview_the_edition_before_downloading(atlas_page):
    from tests.e2e.map_shell import open_world_export_formats

    page = atlas_page.page
    atlas_page.open_fixture_world()
    open_world_export_formats(page)
    page.locator("#btn-dl-world-bible").click()
    page.locator("#world-bible-contents summary").click()
    expect(page.locator("#world-bible-contents [role=status]")).to_contain_text("Atlas", timeout=30000)
    assert page.locator("#world-bible-format").bounding_box()["height"] < 60
    page.locator("#world-bible-players").check()
    expect(page.locator("#world-bible-private")).to_be_visible()
    page.locator("#world-bible-close").click()
    open_world_export_formats(page)
    page.locator("#btn-dl-world-website").click()
    expect(page.locator("#world-website-estimate")).to_contain_text("Estimated ZIP size", timeout=30000)
    pages = page.locator("#world-website-pages")
    pages.locator("summary").click()
    expect(pages.locator("li").first).to_be_visible()


def test_returning_to_search_results_restores_the_view(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    page.locator('#btn-place-finder').click()
    page.locator('#finder-query').fill('Eastmere')
    result = page.locator('#finder-results .finder-place').filter(has_text='Eastmere').first
    expect(result).to_be_visible(timeout=30000)
    before = page.evaluate('mapInteractionsDomain.captureCamera()')
    result.locator('[data-place-action=map]').click()
    expect(page.locator('#map-focus-status')).to_be_visible()
    page.locator('#finder-return').click()
    expect(page.locator('#finder-query')).to_have_value('Eastmere')
    expect(page.locator('#map-focus-status')).to_be_hidden()
    page.keyboard.press('Escape')
    assert page.evaluate('mapInteractionsDomain.captureCamera()') == pytest.approx(before, abs=.02)
