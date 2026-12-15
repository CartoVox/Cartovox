"""Lighting stays direct, recoverable and readable across scene layouts."""
import shutil

import pytest

pytestmark = pytest.mark.e2e


def test_scene_lighting_presets_direct_placement_history_and_reopen(atlas_page, tmp_path):
    shutil.rmtree(atlas_page.server.data_root / "scenes", ignore_errors=True)
    page = atlas_page.page
    atlas_page.failures.ignore_navigation_aborts = True
    page.goto(atlas_page.server.url.rstrip("/") + "/scene-studio.html")
    page.locator("#scene-name").fill("Lantern ruin")
    page.get_by_role("button", name="Create scene", exact=True).click()
    page.wait_for_function("document.querySelector('#map-document-status').textContent.startsWith('Saved with')")
    page.get_by_role("button", name="Draw & arrange", exact=True).click()
    page.get_by_role("tab", name="Layers", exact=True).click()
    panel = page.locator("#render-lighting-controls")
    panel.get_by_text("Lighting and atmosphere", exact=True).click()
    page.locator("#render-lighting-preset").select_option("warm")
    page.locator("#btn-lighting-preset").click()
    assert page.locator("#render-lighting-enabled").is_checked()
    assert page.locator("#render-light-list option").count() == 1
    assert page.locator('[data-render-layer="lighting"]').is_checked()
    assert page.locator("#render-object-canvas [data-scene-lighting]").get_attribute("data-light-count") == "1"

    page.locator("#render-object-mode").select_option("light")
    assert page.locator("#scene-inspector-title").inner_text() == "Layers"
    assert "Click empty map space" in page.locator("#scene-tool-help").inner_text()
    canvas = page.locator("#render-object-canvas")
    assert page.locator('#scene-quick-start').is_hidden()
    # Aim at the sheet's 30% line. Centring the entire sheet puts this
    # point above the viewport when a short desk has a wide canvas.
    canvas.evaluate("""el => {
      const port = document.querySelector('#render-object-viewport');
      port.scrollIntoView({block:'center',behavior:'instant'});
      port.scrollTop = el.clientHeight * .30 - port.clientHeight / 2;
    }""")
    box = canvas.bounding_box(); assert box
    page.mouse.click(box["x"] + box["width"] * .72, box["y"] + box["height"] * .30)
    assert page.locator("#render-light-list option").count() == 2
    assert canvas.locator("[data-light-id]").count() == 2
    # A placed light says where it went and is listed in Objects, and the
    # object count line counts it (CS-3: placing one changed nothing visible).
    assert "placed. It is listed under Lights in Objects" in page.locator("#render-recipe-status").text_content()
    assert page.locator("#render-object-lights option").count() == 2
    assert "2 lights" in page.locator("#render-object-count").text_content()
    created_x = float(page.locator("#render-light-x").input_value())
    handle = canvas.locator("[data-light-id]").last
    grip = handle.locator("circle").last.bounding_box(); assert grip
    page.mouse.move(grip["x"] + grip["width"] / 2, grip["y"] + grip["height"] / 2)
    page.mouse.down(); page.mouse.move(grip["x"] + grip["width"] / 2 + 30, grip["y"] + grip["height"] / 2 + 15, steps=5); page.mouse.up()
    assert float(page.locator("#render-light-x").input_value()) > created_x
    assert "move light source" in page.locator("#btn-object-undo").get_attribute('aria-label').lower()

    page.locator("#render-light-details").get_by_text("Selected light position and look", exact=True).click()
    page.locator("#render-light-name").fill("Window lantern")
    page.locator("#render-light-radius").fill("20")
    page.locator("#render-light-color").fill("#ffb35c")
    page.locator("#btn-light-apply").click()
    assert "Window lantern" in page.locator("#render-lighting-status").inner_text()
    assert page.locator("#render-lighting-darkness").get_attribute("aria-describedby") == "render-lighting-darkness-help"
    # Light radius explains itself by its label; only darkness carries a hint.
    assert page.locator("#render-light-radius-help").count() == 0

    page.locator("#render-lighting-enabled").uncheck()
    assert canvas.locator("[data-scene-lighting]").count() == 0
    page.locator("#btn-object-undo").click()
    assert page.locator("#render-lighting-enabled").is_checked()
    assert canvas.locator("[data-scene-lighting]").get_attribute("data-light-count") == "2"
    page.evaluate("(() => { const b = document.getElementById('btn-map-document-save'); if (!b.disabled) { b.click(); return; } const s = document.getElementById('map-document-status')?.dataset.saveState; if (s !== 'saved') throw new Error('Save now is off but the document is ' + s); })()")
    page.wait_for_function("document.querySelector('#map-document-status').textContent.startsWith('Saved with')")
    page.locator("#btn-render-preview").click()
    page.locator("#render-preview-img").wait_for(state="visible")
    page.wait_for_function("document.querySelector('#render-preview-img').naturalWidth > 0")
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth + 1")
    page.screenshot(path=str(tmp_path / "scene-lighting.png"), full_page=True)

    page.reload(wait_until="domcontentloaded")
    page.get_by_role("button", name="Open Lantern ruin", exact=True).click()
    page.wait_for_function("document.querySelector('#map-document-status').textContent.startsWith('Saved with')")
    page.get_by_role("button", name="Draw & arrange", exact=True).click()
    page.get_by_role("tab", name="Layers", exact=True).click()
    assert page.locator("#render-light-list option").count() == 2
    assert page.locator("#render-light-list option").filter(has_text="Window lantern").count() == 1
    assert page.locator("#render-object-canvas [data-scene-lighting]").get_attribute("data-light-count") == "2"
