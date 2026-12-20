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


def test_german_chronicle_tempo_and_link_controls_fit(atlas_page):
    page = atlas_page.page
    large_text(page)
    atlas_page.open_fixture_world()
    atlas_page.open_workspace("write", "chronicle")
    atlas_page.open_chronicle_context("run")
    page.locator("#chronicle-history-tempo").scroll_into_view_if_needed()
    page.evaluate("document.fonts.ready")
    rows = [r for r in scan(page) if r["selector"] == "#chronicle-history-tempo"]
    assert not rows, format_rows(rows)
    atlas_page.open_chronicle_context("read")
    page.locator("#btn-open-multitrack-timeline").click()
    page.locator("input[data-mt-lane-toggle]").first.wait_for()
    page.locator("#mt-add-link").scroll_into_view_if_needed()
    rows = [r for r in scan(page) if r["selector"].startswith("#mt-")]
    assert not rows, format_rows(rows)


def test_arms_editor_fits_beside_both_enlarged_rails(atlas_page):
    from compendium_helpers import open_compendium_section

    page = atlas_page.page
    large_text(page)
    atlas_page.open_fixture_world()
    atlas_page.open_workspace("write", "dossier")
    open_compendium_section(page, "gazetteer")
    page.locator('[data-gazetteer-id="realms:C2"]').first.click()
    bar = page.locator('[data-record-id="realms:C2"]')
    bar.locator("[data-record-studio=arms]").click()
    page.locator("#le-arms-variation").wait_for()
    page.evaluate("document.fonts.ready")
    assert page.locator("#lore-editor-body").evaluate(
        "el => el.getBoundingClientRect().right <= innerWidth && el.scrollWidth <= el.clientWidth + 1")
    assert not scan(page), format_rows(scan(page))
    page.locator("#le-arms-variation").click()
    page.locator("#le-arms-keep").click()
    expect(page.locator("#le-arms-keep")).to_be_hidden(timeout=20000)
    expect(bar).to_be_visible()
    page.wait_for_function("""() => {
      const area = document.getElementById('dossier-content');
      const title = area.querySelector('.gazetteer-article header h3');
      return title && title.getBoundingClientRect().top >= area.getBoundingClientRect().top - 1;
    }""")


def test_book_style_undo_keeps_its_scope_inside_the_panel(atlas_page):
    from test_manuscript_split_flow import _book, _open_split

    page = atlas_page.page
    large_text(page)
    _, chapter = _book(atlas_page, "Salt Road")
    _open_split(atlas_page, "Salt Road", chapter)
    page.evaluate("document.fonts.ready")
    more = page.locator("#write-more > summary")
    expect(more).to_be_visible()
    assert more.evaluate("el => el.getBoundingClientRect().right <= innerWidth")
    more.click()
    page.keyboard.press("Escape")
    page.locator('[data-side-tab="style"]').click()
    undo = page.locator("#manuscript-style-undo")
    expect(undo).to_be_visible()
    page.evaluate("document.fonts.ready")
    form = page.locator("#manuscript-side-style")
    assert form.evaluate("el => el.scrollWidth <= el.clientWidth + 1")
    rows = [r for r in scan(page) if "manuscript-style" in r["selector"]]
    assert not rows, format_rows(rows)
    page.locator('[data-style-key="measure"]').select_option(index=0)
    undo.click()


def test_review_actions_and_the_returned_atlas_sheet_in_german(atlas_page):
    from test_project_review_flow import open_review, seed_review

    page = atlas_page.page
    seed_review(atlas_page.server.world_dir)
    large_text(page)
    atlas_page.open_fixture_world()
    open_review(page)
    expect(page.locator('[data-source="naming"] [data-review-item]').first).to_contain_text("Behalten oder umbenennen")
    expect(page.locator('[data-source="continuity"] [data-review-item]').first).to_contain_text("Prüfungen öffnen")
    page.locator('[data-review-source="naming"]').click()
    expect(page.locator('#review-results')).to_contain_text('Städte')
    page.locator('[data-review-source="atlas"]').click()
    page.locator("#review-search").fill("unverified")
    item = page.locator("[data-review-item]").first
    expect(item).to_contain_text("Tafel prüfen")
    recheck = page.locator("[data-review-recheck]").first
    recheck.click()
    expect(recheck).to_be_focused()
    item.click()
    expect(page.locator("#review-return")).to_be_visible()
    expect(page.locator("#atlas-sheet-status")).to_be_focused()
    assert not scan(page), format_rows(scan(page))
    page.locator("#review-return-back").click()
    expect(item).to_be_focused(timeout=30000)
    expect(page.locator("#review-search")).to_have_value("unverified")
