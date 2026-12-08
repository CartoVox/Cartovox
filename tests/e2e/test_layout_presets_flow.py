"""Real-browser journeys for curated, recoverable Layout presets."""

from __future__ import annotations

import pytest
from playwright.sync_api import expect


pytestmark = pytest.mark.e2e

LAYOUT_STORE = "cartovox.layoutPreferences.v1"


def _open_layout(atlas_page):
    # Layout lives in App settings' Workspace & layout section (1.0).
    page = atlas_page.page
    page.evaluate("atlasLayout.open()")
    drawer = page.locator("#layout-drawer")
    drawer.wait_for(state="visible")
    return drawer


def _layout_state(page):
    return page.evaluate(
        "key => JSON.parse(localStorage.getItem(key) || '{}')", LAYOUT_STORE)


def test_layout_presets_preview_apply_customize_and_recover(atlas_page):
    page = atlas_page.page

    # Start from the exact legacy shape authors already have. Migration must
    # retain both an unavailable future zone and unrelated extension metadata.
    page.evaluate(
        """
        ({key, state}) => localStorage.setItem(key, JSON.stringify(state))
        """,
        {
            "key": LAYOUT_STORE,
            "state": {
                "version": 1,
                "hidden": ["future.plugin-panel"],
                "extensionMetadata": {"owner": "browser-test"},
            },
        },
    )
    atlas_page.reload()
    atlas_page.open_fixture_world()

    migrated = _layout_state(page)
    assert migrated["version"] == 2
    assert migrated["preset"] == "custom"
    assert migrated["hidden"] == ["future.plugin-panel"]
    assert migrated["extensionMetadata"] == {"owner": "browser-test"}

    drawer = _open_layout(atlas_page)
    choices = drawer.locator("[data-layout-preset]")
    assert choices.count() == 5
    assert choices.all_inner_texts() == [
        "Beginner", "Writer", "Cartographer", "Simulation", "Custom"]
    assert "Custom" in drawer.locator("#layout-preset-current").inner_text()
    # The retained future key is unavailable, so it must not create a ghost
    # hidden count in the visible recovery surface.
    assert "every panel is visible" in drawer.locator("#layout-summary").inner_text()

    map_toolbar = page.locator('[data-layout-key="world.map-toolbar"]')
    assert map_toolbar.count() == 1
    assert not map_toolbar.evaluate(
        "element => element.classList.contains('layout-zone-hidden')")
    before_preview = _layout_state(page)

    drawer.locator('[data-layout-preset="writer"]').click()
    preview = drawer.locator("#layout-preset-preview")
    preview.wait_for(state="visible")
    assert "Writer will show" in preview.locator(
        "[data-layout-preview-summary]").inner_text()
    assert "hide" in preview.locator(
        "[data-layout-preview-summary]").inner_text().lower()
    # Choosing a card is only a draft: neither the DOM nor storage changes.
    assert _layout_state(page) == before_preview
    assert not map_toolbar.evaluate(
        "element => element.classList.contains('layout-zone-hidden')")

    preview.locator('[data-layout-preset-apply="writer"]').click()
    assert map_toolbar.evaluate(
        "element => element.classList.contains('layout-zone-hidden')")
    writer = _layout_state(page)
    assert writer["preset"] == "writer"
    assert writer["baseline"] == "writer"
    assert "world.map-toolbar" in writer["hidden"]
    assert "future.plugin-panel" in writer["hidden"]
    assert "Current: Writer" in drawer.locator(
        "#layout-preset-current").inner_text()

    expert_row = drawer.locator(
        '[data-layout-row-key="navigation:workspace:create"]')
    assert expert_row.count() == 0
    drawer.locator("#layout-show-controls").check()
    assert expert_row.count() == 1
    # Override stable app chrome in the always-open first group. Dynamic world
    # panels may legitimately rediscover and rebuild lower drawer groups while
    # their data finishes loading; the interaction contract is the same here.
    submenu_row = drawer.locator('[data-layout-row-key="chrome:submenu"]')
    assert submenu_row.get_attribute("aria-checked") == "true"
    submenu_row.scroll_into_view_if_needed()
    submenu_row.click()
    custom = _layout_state(page)
    assert custom["preset"] == "custom"
    assert custom["baseline"] == "writer"
    assert "chrome:submenu" in custom["hidden"]
    assert "Custom" in drawer.locator("#layout-preset-current").inner_text()
    assert "based on Writer" in drawer.locator(
        "#layout-preset-current").inner_text()

    baseline = drawer.locator('[data-layout-baseline-preview="writer"]')
    baseline.click()
    assert "chrome:submenu" in _layout_state(page)["hidden"]
    drawer.locator('[data-layout-preset-apply="writer"]').click()
    restored = _layout_state(page)
    assert restored["preset"] == "writer"
    assert "chrome:submenu" not in restored["hidden"]

    drawer.locator("[data-layout-reset]").click()
    everything = _layout_state(page)
    assert everything["preset"] == "custom"
    assert everything["baseline"] == "writer"
    assert everything["hidden"] == []
    assert "every panel is visible" in drawer.locator("#layout-summary").inner_text()

    atlas_page.reload()
    persisted = _layout_state(page)
    assert persisted == everything
    atlas_page.open_fixture_world()
    drawer = _open_layout(atlas_page)
    assert "Custom" in drawer.locator("#layout-preset-current").inner_text()
    assert "based on Writer" in drawer.locator(
        "#layout-preset-current").inner_text()


def test_layout_drawer_presets_remain_within_the_viewport(atlas_page):
    page = atlas_page.page
    drawer = _open_layout(atlas_page)
    drawer.locator('[data-layout-preset="simulation"]').click()
    drawer.locator("#layout-preset-preview").wait_for(state="visible")
    # Layout now flows inside the scrollable Workspace & layout settings pane.
    bounds = page.get_by_role("dialog").filter(has=drawer).bounding_box()
    assert bounds is not None
    assert bounds["x"] >= 0
    assert bounds["y"] >= 0
    assert bounds["x"] + bounds["width"] <= atlas_page.viewport["width"] + 1
    assert bounds["y"] + bounds["height"] <= atlas_page.viewport["height"] + 1
    apply_button = drawer.locator(
        '#layout-preset-preview [data-layout-preset-apply="simulation"]')
    apply_button.scroll_into_view_if_needed()
    expect(apply_button).to_be_in_viewport(ratio=1)
    apply_button.click()
    assert _layout_state(page)["preset"] == "simulation"


def test_layout_zones_are_named_by_purpose_not_by_what_they_say(atlas_page):
    """Design audit 2026-10-01: the drawer offered "More", "Lenses" and "No
    historical eras yet" (on a Chronicle with eras). A zone's name is fixed
    per key now; nothing the panel currently says can reach it."""
    atlas_page.open_fixture_world()
    atlas_page.open_workspace("write", "chronicle")
    # The Write strip loads with its workspace (9695106b1): its More menu is
    # a zone once the Manuscript has been opened.
    atlas_page.open_workspace("write", "manuscript")
    atlas_page.page.locator("#write-more").wait_for(state="attached")
    drawer = _open_layout(atlas_page)
    drawer.locator("#layout-search").fill("Manuscript")
    rows = atlas_page.page.evaluate("""() => Object.fromEntries(
        Array.from(document.querySelectorAll('#layout-groups .layout-option'))
          .map(row => [row.dataset.layoutRowKey,
                       row.querySelector('strong').textContent]))""")
    assert rows.get("region:write-more") == "Manuscript: More menu"
    assert rows.get("region:manuscript-lens-menu") == "Manuscript: lenses menu"
    drawer.locator("#layout-search").fill("heading")
    rows = atlas_page.page.evaluate("""() => Array.from(
        document.querySelectorAll('#layout-groups .layout-option'))
          .map(row => [row.dataset.layoutRowKey,
                       row.querySelector('strong').textContent])""")
    assert ["region:chronicle-heading", "Chronicle heading"] in rows
    assert not [row for row in rows if "yet" in row[1] or "selected" in row[1]]


def test_layout_zone_names_and_search_follow_the_interface_language(atlas_page):
    page = atlas_page.page
    drawer = _open_layout(atlas_page)
    rail = drawer.locator('[data-layout-row-key="chrome:topbar"]')
    expect(rail).to_have_text("Workspace rail")

    page.evaluate("atlasAppSettings.set({appearance: {language: 'de'}})")
    expect(rail).to_have_text("Arbeitsbereichsleiste")
    expect(rail).to_have_attribute("data-tip", "Erstellen, Welt, Schreiben und Bibliothek")
    drawer.locator("#layout-search").fill("Arbeitsbereichsleiste")
    expect(rail).to_have_count(1)
    expect(drawer.locator('[data-layout-row-key="chrome:submenu"]')).to_have_count(0)
