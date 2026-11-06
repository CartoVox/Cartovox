"""Coordinated visual directions preview, apply, undo and persist."""
import json
from pathlib import Path
import shutil

import pytest

pytestmark = pytest.mark.e2e


def open_world_render(atlas_page):
    atlas_page.open_fixture_world()
    page = atlas_page.page
    if not page.locator("#render-studio").evaluate("element => element.open"):
        atlas_page.open_world_tool('#btn-open-render')
    page.locator('#render-art-direction option[value="engraved"]').wait_for(
        state="attached")
    page.wait_for_function(
        "document.querySelector('#map-document-status').textContent.startsWith('Saved with')")
    return page


def test_world_direction_preview_apply_undo_export_and_reopen(atlas_page, tmp_path):
    page = open_world_render(atlas_page)
    palette_before = page.locator("#render-palette").input_value()
    detail_before = page.locator("#render-detail").input_value()
    page.locator('#render-art-direction-cards [data-direction="engraved"]').click()
    assert page.locator("#render-art-direction").input_value() == "engraved"
    assert "Political regions" in page.locator("#render-art-direction-best").inner_text()

    page.locator("#btn-render-art-direction-preview").click()
    page.locator("#render-preview-img").wait_for(state="visible")
    page.wait_for_function(
        "document.querySelector('#render-preview-img').naturalWidth > 0")
    assert page.locator("#render-palette").input_value() == palette_before
    assert page.locator("#render-detail").input_value() == detail_before
    assert "Temporary preview" in page.locator("#render-art-direction-status").text_content()
    page.locator('#render-art-direction-cards [data-direction="tabletop"]').click()
    assert not page.locator('#render-art-direction-preview img').is_visible()
    page.locator('#render-art-direction-cards [data-direction="engraved"]').click()

    page.locator("#btn-render-art-direction-apply").click()
    assert page.locator("#render-palette").input_value() == "paper"
    assert float(page.locator("#render-detail").input_value()) == .2
    assert page.locator("#render-place-density").input_value() == "spacious"
    assert "Last applied direction" in page.locator("#render-art-direction-status").text_content()
    assert "apply engraved parchment chronicle" in (page.locator("#btn-object-undo").get_attribute("aria-label") or "").lower()

    from conftest import reveal
    reveal(page, "#btn-object-undo")
    page.locator("#btn-object-undo").click()
    assert page.locator("#render-palette").input_value() == palette_before
    assert "No coordinated direction" in page.locator("#render-art-direction-status").text_content()
    page.locator("#btn-object-redo").click()
    assert page.locator("#render-palette").input_value() == "paper"

    page.locator(".render-document-details > summary").click()
    page.locator("#render-recipe-name").fill("Engraved campaign atlas")
    with page.expect_download() as download:
        page.locator("#btn-render-export-recipe").click()
    recipe_path = tmp_path / "engraved-direction.json"
    download.value.save_as(recipe_path)
    recipe = json.loads(recipe_path.read_text())
    assert recipe["settings"]["appearance"]["art_direction"] == "engraved"
    assert recipe["settings"]["appearance"]["layer_styles"]["labels"]["font"] == "serif"
    assert recipe["settings"]["detail"] == .2

    reveal(page, "#btn-map-document-save")
    page.evaluate("(() => { const b = document.getElementById('btn-map-document-save'); if (!b.disabled) { b.click(); return; } const s = document.getElementById('map-document-status')?.dataset.saveState; if (s !== 'saved') throw new Error('Save now is off but the document is ' + s); })()")
    page.wait_for_function(
        "document.querySelector('#map-document-status').textContent.startsWith('Saved with')")
    atlas_page.reload()
    page = open_world_render(atlas_page)
    assert page.locator("#render-palette").input_value() == "paper"
    assert page.locator("#render-art-direction").input_value() == "engraved"
    assert "Engraved parchment chronicle" in page.locator("#render-art-direction-status").text_content()
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth + 1")
    page.screenshot(path=str(tmp_path / "world-art-direction.png"), full_page=True)


def test_local_direction_keeps_canvas_and_restyles_vectors(atlas_page, tmp_path):
    shutil.rmtree(atlas_page.server.data_root / "scenes", ignore_errors=True)
    page = atlas_page.page
    atlas_page.failures.ignore_navigation_aborts = True
    page.goto(atlas_page.server.url.rstrip("/") + "/scene-studio.html")
    page.locator("#scene-name").fill("Art direction room")
    page.locator("#scene-canvas").select_option("portrait")
    page.get_by_role("button", name="Create scene", exact=True).click()
    page.wait_for_function(
        "document.querySelector('#map-document-status').textContent.startsWith('Saved with')")
    page.get_by_role("button", name="Draw & arrange", exact=True).click()
    page.get_by_role(
        "button", name="Stamp: Place the chosen stamp, shape or imported artwork",
        exact=True).click()
    page.locator("#render-object-kind").select_option("rectangle")
    page.locator("#btn-object-add").click()
    canvas_before = page.locator("#render-scene-canvas").input_value()
    columns_before = page.locator("#render-scene-columns").input_value()

    page.get_by_role("button", name="Layers & style", exact=True).click()
    page.locator('#render-art-direction option[value="engraved"]').wait_for(
        state="attached")
    page.locator("#render-art-direction").select_option("engraved")
    page.locator("#btn-render-art-direction-apply").click()
    assert page.locator("#render-scene-background").input_value() == "#eadfca"
    assert page.locator("#render-scene-color").input_value() == "#7e684a"
    assert page.locator("#render-scene-canvas").input_value() == canvas_before
    assert page.locator("#render-scene-columns").input_value() == columns_before
    assert "apply engraved parchment chronicle" in (page.locator("#btn-object-undo").get_attribute("aria-label") or "").lower()

    page.get_by_role("button", name="Export", exact=True).click()
    recipes = page.locator("#scene-reusable-recipes")
    if not recipes.evaluate("element => element.open"):
        recipes.locator(":scope > summary").click()
    page.locator("#render-recipe-name").fill("Engraved room")
    with page.expect_download() as download:
        page.locator("#btn-render-export-recipe").click()
    recipe_path = tmp_path / "engraved-room.json"
    download.value.save_as(recipe_path)
    recipe = json.loads(recipe_path.read_text())
    appearance = recipe["settings"]["appearance"]
    assert appearance["art_direction"] == "engraved"
    assert appearance["scene"]["canvas"] == "portrait"
    assert appearance["objects"][0]["stroke"] == "#4b3927"
    assert appearance["objects"][0]["width"] == pytest.approx(1.08)

    page.evaluate("(() => { const b = document.getElementById('btn-map-document-save'); if (!b.disabled) { b.click(); return; } const s = document.getElementById('map-document-status')?.dataset.saveState; if (s !== 'saved') throw new Error('Save now is off but the document is ' + s); })()")
    page.wait_for_function(
        "document.querySelector('#map-document-status').textContent.startsWith('Saved with')")
    page.reload(wait_until="domcontentloaded")
    page.get_by_role("button", name="Open Art direction room", exact=True).click()
    page.wait_for_function(
        "document.querySelector('#map-document-status').textContent.startsWith('Saved with')")
    assert page.locator("#render-scene-background").input_value() == "#eadfca"
    page.get_by_role("button", name="Layers & style", exact=True).click()
    assert page.locator("#render-art-direction").input_value() == "engraved"
    assert "Engraved parchment chronicle" in page.locator("#render-art-direction-status").text_content()
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth + 1")
    page.screenshot(path=str(tmp_path / "local-art-direction.png"), full_page=True)
