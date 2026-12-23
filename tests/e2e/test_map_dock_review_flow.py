"""World dock and floating controls share the same small map."""
import re

import pytest
from playwright.sync_api import expect

pytestmark = [pytest.mark.e2e, pytest.mark.viewports(
    "minimum", "desktop", reason="Check map controls at both ends of the desktop layout")]


def _open(app, theme):
    page = app.page
    page.set_viewport_size(dict(width=960, height=640) if app.viewport["name"] == "minimum"
                           else dict(width=1440, height=900))
    app.set_theme(theme)
    app.open_fixture_world()
    return page


def _aid(page, button):
    menu = page.locator("#map-view-menu")
    menu.locator("summary").first.click()
    expect(menu.locator(".dock-purpose")).to_be_visible()
    page.locator(button).click()
    if menu.get_attribute("open") is not None:
        menu.locator("summary").first.click()


@pytest.mark.parametrize("theme", ["dark", "light"])
def test_export_preserves_floating_grid_and_drawer(atlas_page, theme):
    page = _open(atlas_page, theme)
    page.locator("#btn-zoom-in").click()
    expect(page.locator("#map-zoom-level")).not_to_have_text("100%")
    _aid(page, "#btn-map-grid")
    grid = page.locator("#map-viewport > .map-grid-card:not(.continent-grid)")
    grid.locator(".map-grid-lines-toggle").click()
    lines = grid.locator("#map-grid-lines-panel")
    lines.locator(".map-grid-degrees").fill("23")
    grid.locator(".map-panel-grip").press("ArrowLeft")
    export = page.locator("#btn-export-dropdown")
    badge = page.locator(".map-export-grid")
    for mode in ["Square grid", "Hex grid"]:
        if mode == "Hex grid":
            grid.locator("button.map-grid-mode").first.click()
            grid.locator("select.map-grid-pick").first.select_option("1000")
        snapshot = """() => [state.mapZoom,state.mapPan,state.mapPresentation.graticule,
            document.querySelector('#map-viewport > .map-grid-card:not(.continent-grid)').getBoundingClientRect().toJSON()]"""
        before = page.evaluate(snapshot)
        export.click()
        expect(grid).to_be_hidden()
        expect(badge).to_contain_text(mode)
        if mode == "Hex grid":
            expect(badge).to_contain_text("1,000 km")
        page.keyboard.press("Escape")
        expect(export).to_be_focused()
        expect(lines).to_be_visible()
        expect(lines.locator(".map-grid-degrees")).to_have_value("23")
        assert before == page.evaluate(snapshot)
        export.click()
        badge.click()
        expect(page.locator("#export-dropdown-menu")).to_be_hidden()
        expect(grid.locator("select.map-grid-pick").first).to_be_focused()
    page.locator("button[data-world-task=maps]").click()
    drawer = page.locator("#generated-map-library")
    expect(drawer).to_be_visible()
    focus = page.locator("#btn-focus-map")
    focus.click()
    expect(focus).to_have_attribute("aria-pressed", "true")
    export.click()
    expect(badge).to_be_visible()
    page.keyboard.press("Escape")
    expect(badge).to_have_count(0)
    expect(focus).to_have_attribute("aria-pressed", "true")
    focus.click()
    expect(drawer).to_be_visible()
    page.evaluate("atlasAppSettings.set({appearance:{language:'de',textScale:1.25}})")
    export.click()
    menu = page.locator("#export-dropdown-menu")
    expect(menu).to_be_visible()
    assert menu.locator("[data-export-fold]").evaluate_all("""items => items.length === 6 && items.every(el => {
      const r = el.getBoundingClientRect();
      return el.contains(document.elementFromPoint(r.x + r.width / 2,r.y + r.height / 2));
    })""")
    page.keyboard.press("Escape")
    page.locator("#map-tools-menu > summary").click()
    last = page.locator("#btn-ruin-home")
    last.focus()
    expect(last).to_be_in_viewport()
    expect(last).to_be_focused()


def test_map_controls_and_layer_evidence(atlas_page):
    page = _open(atlas_page, "dark")
    _aid(page, "#btn-map-minimap")
    planet = page.locator("#btn-toggle-planet")
    mini = page.locator("#btn-map-minimap")
    expect(planet).to_have_attribute("aria-pressed", "false")
    expect(mini).to_have_attribute("aria-pressed", "true")
    _aid(page, "#btn-toggle-planet")
    expect(mini).to_have_attribute("aria-pressed", "false")
    expect(planet).to_have_attribute("aria-pressed", "true")
    page.locator("#map-view-menu > summary").click()
    page.locator(".world-view-main .view-explain summary").click()
    page.select_option("#preview-projection", "mercator")
    expect(page.locator("#map-projection-select")).not_to_have_value("mercator")
    page.locator(".world-view-detail .view-explain summary").click()
    expect(page.locator(".world-view-detail output")).to_contain_text("%")
    page.locator("#map-view-menu > summary").click()
    page.locator(".map-property-scale").click()
    facts = page.locator(".scale-facts")
    for word in ("Source", "Confidence", "Distribution", "52%"):
        expect(facts).to_contain_text(word)
    page.keyboard.press("Escape")
    atlas_page.open_world_tool("btn-map-measure")
    panel = page.locator("#map-measure-panel")
    panel.locator(".map-panel-more").click()
    expect(page.locator(".map-panel-menu")).to_be_visible()
    page.keyboard.press("Escape")
    panel.locator(".map-panel-fold").click()
    expect(panel.locator(".measure-live")).to_be_visible()
    page.keyboard.press("Escape")
    expect(panel).to_be_hidden()
    atlas_page.open_world_tool("btn-turn-world")
    page.locator("#map-turn-reset").click()
    page.locator(".map-mode-exit").click()
    expect(page.locator("#map-turn-reset")).to_be_hidden()
    atlas_page.open_world_tool("btn-add-hotspot")
    page.locator("#active-map-img").hover()
    expect(page.locator("#map-mode-position")).to_contain_text(re.compile("[°]"))
    page.locator("#active-map-img").click()
    expect(page.locator("#hotspot-link-preview")).not_to_be_empty()


def test_cell_handoffs_and_sky_preview(atlas_page):
    page = _open(atlas_page, "light")
    atlas_page.open_world_tool("btn-climate-explain")
    image = page.locator("#active-map-img")
    box = image.bounding_box()
    image.click(position={"x": 0.64 * box["width"], "y": 0.33 * box["height"]})
    expect(page.locator("[data-cell-chronicle]")).to_contain_text("Year 1")
    expect(page.locator("#cell-inspector").get_by_role("button", name="Open Climate Lab")).to_be_visible()
    selected = page.evaluate("state.mapSelection.realm")
    assert selected
    atlas_page.open_world_tool("btn-political-hierarchy")
    expect(page.locator("#le-provinces-realm option:checked")).to_have_text(selected)
    page.locator("#divisions-back").click()
    expect(page.locator("#tab-studio")).to_be_visible()
    atlas_page.open_world_tool("btn-planet-advisor")
    advisor = page.locator("#planet-advisor-panel")
    expect(advisor).to_contain_text("Patterns to review")
    advisor.locator("summary").filter(has_text="Check score").click()
    expect(advisor).to_contain_text("18 per integrity issue")
    atlas_page.open_world_tool("btn-day-night")
    preview = page.locator("#sky-observatory")
    expect(preview).to_contain_text("Preview time leaves the calendar unchanged.")
    hour = page.locator("#sky-hour")
    hour.press("End")
    page.locator("#sky-time-reset").click()
    expect(hour).to_have_value("0")


def test_print_handoffs_and_backup_retry(atlas_page):
    page = _open(atlas_page, "light")
    for target in ("vector-map", "large-map"):
        page.locator("#btn-export-dropdown").click()
        page.locator("#export-intent-poster").click()
        page.select_option("#export-paper", "a3")
        page.select_option("#export-orientation", "portrait")
        page.select_option("#export-dpi", "150")
        page.locator(f'[data-export-format="btn-dl-{target}"]').click()
        if target == "vector-map":
            expect(page.locator("#vector-map-page-unit")).to_have_value("mm")
            expect(page.locator("#vector-map-page-width")).to_have_value("297")
            expect(page.locator("#vector-map-page-height")).to_have_value("420")
            page.locator("#btn-vector-map-close").click()
        else:
            pixels = page.locator("#large-map-custom")
            expect(pixels).to_have_value("2480")
            assert pixels.evaluate("input => input.validity.valid")
            page.locator("[data-large-map-close]").click()

    # A server-side message in place of the archive must not be downloaded.
    pattern = "**/export/project_backup?*"
    page.route(pattern, lambda route: route.fulfill(json={"error": "Test backup unavailable"}), times=1)
    page.locator("#btn-export-dropdown").click()
    page.locator("#export-intent-backup").click()
    page.locator('[data-export-format="btn-dl-project-backup"]').click()
    notice = page.locator(".interaction-notice").filter(has_text="Test backup unavailable")
    with page.expect_download(timeout=60000) as download:
        notice.get_by_role("button", name="Retry").click()
    expect(notice).to_have_count(0)
    assert download.value.path().stat().st_size > 0


def test_world_tool_actions_keep_artwork_separate(atlas_page):
    page = _open(atlas_page, "dark")
    atlas_page.open_world_tool("world-sketch-toggle")
    sketch = page.locator("#world-sketch-tools")
    sketch.locator("[data-sketch-opacity]").fill("55")
    expect(page.locator("#world-sketch-overlay")).to_have_css("opacity", "0.55")
    expect(sketch.locator("[data-sketch-export]")).not_to_be_checked()
    sketch.locator("[data-sketch-close]").click()

    atlas_page.open_world_tool("btn-trade-flows")
    page.locator("#trade-flows-summary").get_by_role("button", name="Trade routes").click()
    expect(page.locator("#trade-tab-routes")).to_have_attribute("aria-selected", "true")
    page.keyboard.press("Escape")

    atlas_page.open_world_tool("btn-open-render")
    expect(page.locator("#render-studio")).to_contain_text("Artwork only")
    page.locator("#edit-artwork").click()
    expect(page.locator("#render-task-artwork")).to_have_attribute("aria-selected", "true")
    page.locator("#edit-terrain").click()
    expect(page.locator("#editor-toolbar")).to_be_visible()
    expect(page.locator("#btn-open-sculptor")).to_have_attribute("aria-expanded", "true")


def test_pinned_inspectors_do_not_intercept_dock_choices(atlas_page):
    page = _open(atlas_page, "light")
    _aid(page, "#btn-map-grid")
    atlas_page.open_world_tool("btn-world-facts")
    facts = page.locator("#world-facts-panel")
    facts.locator(".world-tool-pin").click()
    atlas_page.open_world_tool("btn-continents")
    continents = page.locator("#continents-panel")
    expect(continents).to_be_visible()
    expect(facts).to_be_visible()
    export = page.locator("#btn-export-dropdown")
    export.click()
    expect(page.locator(".map-export-grid")).to_be_visible()
    choices = page.locator("#export-dropdown-menu [data-export-fold]")
    expect(choices).to_have_count(6)
    for item in choices.all():
        item.click(trial=True)
    page.keyboard.press("Escape")
    expect(export).to_be_focused()
    expect(continents).to_be_visible()
    expect(facts).to_be_visible()
    for menu, action in (("map-view-menu", "btn-map-grid"), ("map-tools-menu", "btn-map-measure")):
        trigger = page.locator(f"#{menu} > summary")
        trigger.click()
        page.locator(f"#{action}").click(trial=True)
        page.keyboard.press("Escape")
        expect(trigger).to_be_focused()


def test_export_tile_edges_and_scaled_table_options(atlas_page):
    from clipped_text import SCAN

    page = _open(atlas_page, "dark")
    page.locator("#btn-export-dropdown").click()
    menu = page.locator("#export-dropdown-menu")
    tiles = menu.locator(".export-intent")
    expect(tiles).to_have_count(5)
    for tile in tiles.all():
        # Include the shaded space below the shorter descriptions.
        box = tile.bounding_box()
        page.mouse.click(box["x"] + 20, box["y"] + box["height"] - 6)
        expect(tile).to_have_attribute("open", "")
        menu.locator("#export-sheet-back").click()
        expect(menu.locator("#export-sheet-head")).to_be_hidden()
    page.keyboard.press("Escape")
    page.evaluate("atlasAppSettings.set({appearance:{language:'de', textScale:1.25}})")
    page.locator("#btn-export-dropdown").click()
    menu.locator("#export-intent-table").click()
    expect(menu.locator("#export-grid")).to_be_visible()
    for value in ("pointy", "flat", "square"):
        menu.locator("#export-grid").select_option(value)
        assert not page.evaluate(SCAN, dict(candidates=".export-fields select", userText=[]))


def test_tools_fit_the_available_desk_and_follow_keyboard_focus(atlas_page):
    page = _open(atlas_page, "light")
    trigger = page.locator("#map-tools-menu > summary")
    trigger.click()
    menu = page.locator(".map-dock-tool-list")
    expect(menu).to_be_visible()
    # Each visible centre must hit its own action, including the final row.
    page.wait_for_function("""() => {
        const panel = document.querySelector('.map-dock-tool-list');
        return panel.style.width && [...panel.querySelectorAll('.world-task-action')].every(btn => {
            const r = btn.getBoundingClientRect();
            return !r.width || btn.contains(document.elementFromPoint(r.x + r.width/2, r.y + r.height/2));
        });
    }""", timeout=5000)
    page.keyboard.press("Escape")
    page.evaluate("atlasAppSettings.set({appearance:{language:'de', textScale:1.25}})")
    trigger.click()
    expect(menu.locator("#btn-map-measure")).to_contain_text("Messen")
    if menu.evaluate("e => e.scrollHeight > e.clientHeight + 2"):
        expect(menu).to_have_class(re.compile("can-scroll-down"))
    last = menu.locator("#btn-tool-time-strip")
    last.focus()
    expect(last).to_be_in_viewport(ratio=0.99)
    last.press("Tab")
    expect(menu.locator("#btn-report-map")).to_be_focused()
    expect(menu.locator("#btn-report-map")).to_be_in_viewport(ratio=0.99)
