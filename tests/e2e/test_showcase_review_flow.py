"""Matched showcase briefs compare equally and retain their correction record."""
import json
import shutil

import pytest

from test_art_direction_flow import open_world_render
from test_cartography_flow import reach


pytestmark = pytest.mark.e2e


def open_showcase(page):
    panel = page.locator("#render-showcase-review-panel")
    if not panel.evaluate("element => element.open"):
        panel.locator(":scope > summary").click()
    return panel


def test_world_showcase_compares_looks_and_retains_manifest(atlas_page, tmp_path):
    page = open_world_render(atlas_page)
    panel = open_showcase(page)
    assert page.locator("#render-showcase-brief option").all_text_contents() == [
        "Continental adventure atlas", "Coastal region and journey"]
    page.locator("#render-showcase-brief").select_option("coastal-region")
    assert "shore, relief, rivers and travel" in page.locator("#render-showcase-goal").inner_text()
    assert page.locator("#render-showcase-checklist li").count() == 3

    page.locator("#btn-render-showcase-compare").click()
    page.wait_for_function("""
      () => document.querySelectorAll('#render-showcase-gallery img').length === 3
        && [...document.querySelectorAll('#render-showcase-gallery img')]
          .every(image => image.complete && image.naturalWidth > 0)
    """, timeout=60_000)
    assert page.locator("#render-showcase-gallery").evaluate(
        "gallery => [...gallery.children].every(card => card.getBoundingClientRect().width >= 180)")
    assert page.locator("#render-showcase-gallery input[type=radio]:checked").input_value() == "engraved"
    page.locator("#render-showcase-gallery input[value=tabletop]").check()
    assert page.locator("#render-showcase-direction").input_value() == "tabletop"
    page.locator("#render-showcase-direction").select_option("engraved")
    assert page.locator("#render-showcase-gallery input[type=radio]:checked").input_value() == "engraved"
    page.locator("#render-showcase-gallery").screenshot(
        path=str(tmp_path / "showcase-three-direction-comparison.png"))

    page.locator("#render-showcase-readability").select_option("4")
    page.locator("#render-showcase-coherence").select_option("5")
    page.locator("#render-showcase-usefulness").select_option("4")
    page.locator("#render-showcase-verdict").select_option("needs-work")
    page.locator("#render-showcase-focus").select_option("lettering")
    assert "Text hierarchy" in page.locator("#render-showcase-focus-help").inner_text()
    note = "Increase the smallest harbour labels and quiet the contour line behind them."
    page.locator("#render-showcase-notes").fill(note)
    page.locator("#render-resolution").select_option("1k")
    page.locator("#btn-render-showcase-retain").click()
    # The download is ready before the render list selects the finished sheet
    # and closes the workbench. The Tools menu is visible only after that switch.
    page.wait_for_function(
        "document.querySelector('#render-progress a[download]')",
        timeout=60_000)
    page.wait_for_function(
        "document.querySelector('#render-showcase-saved').textContent.includes('1 retained')")
    page.wait_for_function("""() => state.activeLayer?.startsWith('render_studio:')
      && !document.getElementById('render-studio').open""", timeout=60_000)
    atlas_page.open_world_tool('#btn-open-render')
    reach(page, "#btn-object-undo")
    assert "retain coastal region and journey review" in page.locator("#btn-object-undo").get_attribute('aria-label').lower()
    page.locator("#btn-object-undo").click()
    assert "redo retain coastal region and journey review" in page.locator("#btn-object-redo").get_attribute('aria-label').lower()
    page.locator("#btn-object-redo").click()

    manifest_path = max(
        (atlas_page.server.world_dir / "renders").glob("*/render_manifest.json"),
        key=lambda path: path.stat().st_mtime)
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    review = manifest["appearance"]["showcase_review"]
    assert review == {"version": 2, "brief": "coastal-region",
                      "direction": "engraved", "verdict": "needs-work",
                      "ratings": {"readability": 4, "coherence": 5,
                                  "usefulness": 4}, "correction_area": "lettering",
                      "notes": note}
    assert manifest["appearance"]["art_direction"] == "engraved"
    assert {"roads", "sea_lanes", "borders", "contours"} <= set(
        manifest["composite_order"])

    reach(page, "#render-recipe-name")
    page.locator("#render-recipe-name").fill("Reviewed coastal brief")
    with page.expect_download() as download:
        page.locator("#btn-render-export-recipe").click()
    recipe_path = tmp_path / "reviewed-coast.json"
    download.value.save_as(recipe_path)
    assert json.loads(recipe_path.read_text(encoding="utf-8"))[
        "settings"]["appearance"]["showcase_review"] == review
    page.evaluate("(() => { const b = document.getElementById('btn-map-document-save'); if (!b.disabled) { b.click(); return; } const s = document.getElementById('map-document-status')?.dataset.saveState; if (s !== 'saved') throw new Error('Save now is off but the document is ' + s); })()")
    page.wait_for_function(
        "document.querySelector('#map-document-status').textContent.startsWith('Saved with')")
    atlas_page.reload()
    page = open_world_render(atlas_page)
    panel = open_showcase(page)
    page.locator("#render-showcase-brief").select_option("coastal-region")
    assert page.locator("#render-showcase-notes").input_value() == note
    page.wait_for_function(
        "document.querySelector('#render-showcase-saved').textContent.includes('1 retained')")
    page.locator("#render-showcase-cohort-summary").wait_for()
    page.wait_for_function(
        "document.querySelector('#render-showcase-cohort-summary').textContent.includes('1 need correction')")
    assert "Labels and typography" in page.locator("#render-showcase-gap").inner_text()
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth + 1")
    panel.screenshot(path=str(tmp_path / "showcase-world-review.png"))


def test_local_briefs_apply_playable_scale_and_editable_light(atlas_page, tmp_path):
    shutil.rmtree(atlas_page.server.data_root / "scenes", ignore_errors=True)
    page = atlas_page.page
    atlas_page.failures.ignore_navigation_aborts = True
    page.goto(atlas_page.server.url.rstrip("/") + "/scene-studio.html")
    page.locator("#scene-name").fill("Showcase camp")
    page.locator("#scene-canvas").select_option("portrait")
    page.get_by_role("button", name="Create scene", exact=True).click()
    page.wait_for_function(
        "document.querySelector('#map-document-status').textContent.startsWith('Saved with')")
    page.get_by_role("button", name="Layers & style", exact=True).click()
    panel = open_showcase(page)
    assert page.locator("#render-showcase-brief option").all_text_contents() == [
        "Port city district plan", "Wilderness camp encounter",
        "Tavern interior", "Explorable ruin"]
    page.wait_for_function(
        "document.querySelectorAll('#render-showcase-cohort-list .render-showcase-cohort-item').length === 6")
    page.locator("#render-showcase-cohort-list [data-showcase-brief=tavern]").click()
    assert page.locator("#render-showcase-brief").input_value() == "tavern"
    page.locator("#render-showcase-brief").select_option("wilderness-camp")
    page.locator("#btn-render-showcase-apply").click()
    assert page.locator("#render-scene-canvas").input_value() == "landscape"
    assert page.locator("#render-scene-columns").input_value() == "28"
    assert page.locator("#render-scene-unit").input_value() == "ft"
    assert page.locator("#render-lighting-enabled").is_checked()
    assert page.locator("#render-light-list option").all_text_contents()[0].startswith("Campfire ·")
    assert "apply wilderness camp encounter brief" in page.locator("#btn-object-undo").get_attribute('aria-label').lower()
    page.locator("#btn-object-undo").click()
    assert page.locator("#render-scene-canvas").input_value() == "portrait"
    assert not page.locator("#render-lighting-enabled").is_checked()
    assert page.locator("#render-light-list option").count() == 0
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth + 1")
    panel.screenshot(path=str(tmp_path / "showcase-local-briefs.png"))
