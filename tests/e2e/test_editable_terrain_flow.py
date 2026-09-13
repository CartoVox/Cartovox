"""Generated world evidence becomes individually editable terrain artwork."""

import pytest

from test_art_direction_flow import open_world_render


pytestmark = pytest.mark.e2e


def test_world_terrain_conversion_is_bounded_editable_and_one_step(atlas_page, tmp_path):
    page = open_world_render(atlas_page)
    objects_panel = page.locator(".render-object-editor")
    if not objects_panel.evaluate("element => element.open"):
        objects_panel.locator(":scope > summary").click()
    panel = page.locator("#render-editable-terrain-panel")
    assert panel.is_visible()
    panel.locator(":scope > summary").click()
    page.locator("#render-editable-terrain-amount").select_option("light")
    page.locator('[data-render-layer="mountains"]').check()
    page.locator('[data-render-layer="forests"]').check()

    page.locator("#btn-render-editable-terrain").click()
    page.wait_for_function("""
      document.querySelector('#render-editable-terrain-status').textContent
        .startsWith('Created ')
    """, timeout=20_000)
    count = page.locator("#render-object-list option").count()
    assert 20 < count <= 120
    assert page.locator("#render-drawing-layer").input_value().startswith(
        "terrain-generated")
    assert not page.locator('[data-render-layer="mountains"]').is_checked()
    assert not page.locator('[data-render-layer="forests"]').is_checked()
    assert "saved terrain" in page.locator(
        "#render-editable-terrain-panel").text_content().lower()
    assert "make generated terrain editable" in page.locator(
        "#btn-object-undo").inner_text().lower()

    selected = page.locator("#render-object-list").input_value()
    before_x = float(page.locator("#render-object-x").input_value())
    assert not page.locator("#render-object-lock").is_checked()
    assert not page.locator("#render-layer-locked").is_checked()
    page.locator("#render-object-x").fill(str(min(99, before_x + 1)))
    invalid = page.locator("#render-object-fields input:invalid").evaluate_all(
        "items => items.map(item => [item.id, item.value])")
    assert invalid == []
    page.locator("#btn-object-apply").click()
    assert page.locator("#render-object-list").input_value() == selected
    assert "edit artwork properties" in page.locator(
        "#btn-object-undo").inner_text().lower(), page.locator(
            "#render-recipe-status").inner_text()
    page.locator("#btn-object-undo").click()
    assert float(page.locator("#render-object-x").input_value()) == pytest.approx(before_x)
    page.locator("#btn-object-undo").click()
    assert page.locator("#render-object-list option").count() == 0
    assert page.locator('[data-render-layer="mountains"]').is_checked()
    assert page.locator('[data-render-layer="forests"]').is_checked()
    assert page.locator("#render-editable-terrain-status").inner_text().startswith(
        f"Removed {count} editable terrain vectors")
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth + 1")
    panel.screenshot(path=str(tmp_path / "editable-terrain-panel.png"))
