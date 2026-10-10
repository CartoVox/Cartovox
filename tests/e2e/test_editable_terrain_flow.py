"""Generated world evidence becomes individually editable terrain artwork."""

import pytest

from test_art_direction_flow import open_world_render

from conftest import open_section


pytestmark = pytest.mark.e2e


def _open_drawing(page):
    """Open Draw and arrange in Render Studio's Artwork task, with Undo in reach.

    0.9.8 sorted Render Studio into Look, Layers, Artwork and Export tasks and moved
    Undo and Redo, with saving, into the closed "Map document & saved versions".
    """
    open_section(page, page.locator(".render-object-editor > summary"))
    open_section(page, "Map document & saved versions")


def test_world_terrain_conversion_is_bounded_editable_and_one_step(atlas_page, tmp_path):
    page = open_world_render(atlas_page)
    _open_drawing(page)
    panel = page.locator("#render-editable-terrain-panel")
    assert panel.is_visible()
    panel.locator(":scope > summary").click()
    page.locator("#render-editable-terrain-amount").select_option("light")
    # The export layer switches are in the Layers task.
    page.get_by_role("tab", name="Layers", exact=True).click()
    page.locator('[data-render-layer="mountains"]').check()
    page.locator('[data-render-layer="forests"]').check()
    page.get_by_role("tab", name="Artwork", exact=True).click()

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
    # The panel no longer explains where the vectors come from (Delta V5 cut
    # its paragraph); its status still reports exactly what was made.
    assert page.locator("#render-editable-terrain-status").inner_text().startswith(
        f"Created {count} editable vectors")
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


def test_vectors_follow_a_rebuilt_world_where_the_author_left_them(atlas_page):
    import json
    from pathlib import Path

    page = open_world_render(atlas_page)
    _open_drawing(page)
    panel = page.locator("#render-editable-terrain-panel")
    panel.locator(":scope > summary").click()
    page.locator("#render-editable-terrain-amount").select_option("light")
    page.locator("#btn-render-editable-terrain").click()
    page.wait_for_function("""
      document.querySelector('#render-editable-terrain-status').textContent
        .startsWith('Created ')
    """, timeout=20_000)
    refresh = page.locator("#btn-render-editable-terrain-refresh")
    assert refresh.is_hidden()
    count = page.locator("#render-object-list option").count()

    # The author moves one vector.
    moved = page.locator("#render-object-list").input_value()
    moved_x = min(99.0, float(page.locator("#render-object-x").input_value()) + 1)
    page.locator("#render-object-x").fill(str(moved_x))
    page.locator("#btn-object-apply").click()

    # Then the world is rebuilt: a new revision on disk and in the app.
    manifest_path = Path(atlas_page.server.world_dir) / "world.json"
    original = manifest_path.read_text(encoding="utf-8")
    try:
        manifest = json.loads(original)
        manifest["active_revision"] = "r9001"
        manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
        page.evaluate("() => { window.AtlasEditorBridge.state.activeWorldData.active_revision = 'r9001'; }")
        other = page.locator("#render-object-list option").nth(1).get_attribute("value")
        page.locator("#render-object-list").select_option(other)
        refresh.wait_for(state="visible")
        assert "made before this world was rebuilt" in page.locator(
            "#render-editable-terrain-status").inner_text()

        refresh.click()
        page.wait_for_function("""
          document.querySelector('#render-editable-terrain-status').textContent
            .includes('now follow the rebuilt ground')
        """, timeout=20_000)
        status = page.locator("#render-editable-terrain-status").inner_text()
        assert status.startswith(f"{count - 1} vectors you had not changed")
        assert "1 you changed stay as they are" in status
        assert refresh.is_hidden()
        assert page.locator("#render-object-list option").count() == count
        page.locator("#render-object-list").select_option(moved)
        assert float(page.locator("#render-object-x").input_value()) == pytest.approx(moved_x)
        assert "follow the rebuilt world" in page.locator("#btn-object-undo").inner_text().lower()
    finally:
        manifest_path.write_text(original, encoding="utf-8")
