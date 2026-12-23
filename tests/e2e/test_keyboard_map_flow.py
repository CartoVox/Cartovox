"""Keyboard exploration through the saved World's public map."""
import json

import pytest
from playwright.sync_api import expect

from tests.e2e.feature_baselines import compare_feature

pytestmark = pytest.mark.e2e


def focus_keyboard_map(page):
    viewport = page.locator("#map-viewport")
    # Enter keyboard modality before focusing the map as a Tab stop.
    page.keyboard.press("Tab")
    viewport.focus()
    expect(viewport).to_be_focused()
    summary = page.locator("#keyboard-map-control > summary")
    expect(summary).to_be_visible()
    page.keyboard.press("Tab")
    expect(summary).to_be_focused()
    return summary


def test_keyboard_map_reads_cells_and_jumps_without_switching_layer(atlas_page, tmp_path):
    page = atlas_page.page
    world = atlas_page.server.data_root / "worlds" / "world_professionalization"
    summary_path = world / "world_summary.json"
    summary = json.loads(summary_path.read_text())
    summary["rivers"] = [{"rank": 1, "mouth": "3.75°S 116.25°W", "length_km": 310}]
    summary["names"]["rivers"] = {"R1": "Lantern River"}
    summary_path.write_text(json.dumps(summary))
    atlas_page.open_fixture_world()
    atlas_page.open_workspace("world", "studio")
    control = page.locator("#keyboard-map-control")
    expect(control).to_be_hidden()
    page.screenshot(path=tmp_path / "keyboard-map-before.png")
    focus_keyboard_map(page).press("Enter")
    surface = control.get_by_role("application", name="Map cursor")
    control.get_by_role("button", name="Move map cursor").focus()
    page.keyboard.press("Enter")
    expect(surface).to_be_focused()
    reader = control.get_by_role("status")
    expect(reader).to_contain_text("Elevation:", timeout=15000)
    before = reader.inner_text()
    original_layer = page.evaluate("window.currentMapView().id")
    surface.press("ArrowRight")
    expect(reader).not_to_have_text(before)
    expect(reader).to_contain_text("Biome:")
    expect(reader).to_have_attribute("aria-live", "polite")
    assert page.evaluate("window.currentMapView().id") == original_layer
    control.locator("#keyboard-map-kind").select_option("place")
    control.get_by_role("button", name="Next").press("Enter")
    expect(surface).to_be_focused()
    expect(reader).to_contain_text("Climate:")
    previous = reader.inner_text()
    control.get_by_role("button", name="Previous").press("Enter")
    expect(reader).not_to_have_text(previous)
    expect(reader).to_contain_text("Terrain:")
    # The focused map cursor's hover hint comes and goes with the hint delay
    # and the run's load; keep it out of the picture so the reader is compared.
    page.add_style_tag(content="#ui-tip { visibility: hidden !important; }")
    page.screenshot(path=tmp_path / "keyboard-map-after.png")
    compare_feature(atlas_page, "world-keyboard-map")
    control.locator("#keyboard-map-kind").select_option("realms")
    control.get_by_role("button", name="Next").press("Enter")
    expect(reader).to_contain_text("Eastmark")
    control.locator("#keyboard-map-kind").select_option("rivers")
    control.get_by_role("button", name="Next").press("Enter")
    expect(reader).to_contain_text("Lantern River")
    surface.press("Tab")
    expect(control.locator("#keyboard-map-kind")).to_be_focused()


@pytest.mark.viewports("desktop", "compact", reason="the World toolbars have different layouts at phone width")
def test_keyboard_overlay_leaves_sketch_controls_and_dialogs_clickable(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    atlas_page.open_workspace("world", "studio")
    page.locator("#map-tools-menu > summary").click()
    page.locator("#world-sketch-toggle").click()
    toolbar = page.locator("#world-sketch-tools")
    toolbar.locator("[data-sketch-kind]").select_option("text")
    toolbar.locator("[data-sketch-note]").fill("Moss Gate")
    include = toolbar.locator("[data-sketch-export]")
    include.check()
    expect(include).to_be_checked()

    keyboard = page.locator("#keyboard-map-control")
    expect(keyboard).to_be_hidden()
    summary = focus_keyboard_map(page)
    summary.press("Enter")
    expect(keyboard.locator("#keyboard-map-start")).to_be_visible()
    # Its own height in the lower corner, not an empty drawer over the bar.
    assert keyboard.evaluate("el => el.scrollHeight - el.clientHeight < 3 && el.clientHeight < 340")
    include.uncheck()
    expect(include).not_to_be_checked()
    expect(keyboard).to_be_hidden()

    page.keyboard.press("?")
    help_dialog = page.get_by_role("dialog", name="Keyboard shortcuts")
    help_dialog.get_by_role("button", name="Keyboard map", exact=True).click()
    expect(help_dialog).to_be_hidden()
    expect(summary).to_be_focused()
    assert keyboard.locator("#keyboard-map-help").evaluate("""el => {
      const box = el.getBoundingClientRect();
      const hit = document.elementFromPoint(box.x + box.width / 2, box.y + box.height / 2);
      return hit && !hit.closest('#keyboard-map-control');
    }""")
    keyboard.locator("#keyboard-map-start").click()
    expect(keyboard.locator("#keyboard-map-surface")).to_be_focused()

    page.locator("#btn-export-dropdown").click()
    page.locator("#export-all-formats > summary").click()
    page.locator("#btn-dl-world-bible").click()
    dialog = page.locator("#world-bible-dialog")
    expect(dialog).to_be_visible()
    expect(keyboard).to_be_hidden()
    dialog.locator("#world-bible-close").click()
    expect(dialog).to_be_hidden()


@pytest.mark.viewports('compact', reason='The sketch toolbar and tool drawers share a phone screen')
def test_switching_from_sketch_to_regions_releases_the_map(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    atlas_page.open_world_tool('#world-sketch-toggle')
    toolbar = page.locator('#world-sketch-tools .sketch-tools')
    expect(toolbar).to_be_visible()
    toolbar.locator('[data-sketch-kind]').select_option('text')
    toolbar.locator('[data-sketch-note]').fill('Moss Gate')
    atlas_page.open_world_tool('#btn-regions')
    expect(page.locator('#regions-panel')).to_be_visible()
    expect(toolbar).to_be_hidden()
    expect(page.locator('#world-sketch-toggle')).to_have_attribute('aria-expanded', 'false')
    assert not page.locator('#world-sketch-overlay.is-drawing').count()
    atlas_page.open_world_tool('#world-sketch-toggle')
    expect(toolbar.locator('[data-sketch-note]')).to_have_value('Moss Gate')
