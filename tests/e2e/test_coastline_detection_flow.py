"""The real canvas previews detection, applies it once and supports undo."""

import io

import pytest
from PIL import Image, ImageDraw


pytestmark = pytest.mark.e2e


def test_reference_detects_previews_applies_and_undoes(atlas_page):
    page = atlas_page.page
    atlas_page.open_workspace("create", "explorer")
    if not page.locator("#btn-create-draw-world").is_visible():
        page.get_by_role("button", name="Generate a new world").click()
        page.get_by_role("button", name="Writing and world building").click()
    page.locator("#btn-create-draw-world").click()
    page.locator("#world-canvas").wait_for(state="visible")
    page.locator("#world-canvas-rail-reference").click()
    image = Image.new("RGB", (1024, 512), (70, 130, 180))
    pen = ImageDraw.Draw(image)
    pen.ellipse((250, 100, 550, 430), fill=(190, 175, 90))
    pen.ellipse((660, 150, 670, 160), fill=(190, 175, 90))
    stream = io.BytesIO()
    image.save(stream, format="PNG")
    before = page.evaluate("Array.from(worldCanvasDomain.state.field)")
    with page.expect_response("**/api/world-canvas/detect-outline") as response:
        page.locator("#world-canvas-trace-file").set_input_files({
            "name": "islands.png", "mimeType": "image/png", "buffer": stream.getvalue()})
    assert response.value.status == 200
    page.wait_for_function("!document.getElementById('coast-detect-apply').disabled")
    assert page.locator("#coast-detect-panel").is_visible()
    assert "2 land regions" in page.locator("#coast-detect-status").inner_text()
    assert page.evaluate("Array.from(worldCanvasDomain.state.field)") == before
    page.locator("#coast-detect-apply").click()
    page.wait_for_function("document.getElementById('coast-detect-status').textContent.includes('applied')")
    assert page.evaluate("worldCanvasDomain.state.field[250 * 1024 + 400]") > 0.5
    assert page.evaluate("worldCanvasDomain.state.field[155 * 1024 + 665]") > 0.5
    page.locator("#world-canvas-undo").click()
    assert page.evaluate("Array.from(worldCanvasDomain.state.field)") == before
    page.locator("#world-canvas-redo").click()
    assert page.evaluate("worldCanvasDomain.state.field[250 * 1024 + 400]") > 0.5
    page.locator("#coast-detect-run").click()
    page.wait_for_function("!document.getElementById('coast-detect-apply').disabled")
    page.locator("#coast-detect-mark-water").click()
    assert page.locator("#coast-detect-panel").get_attribute("class").endswith("is-marking")
    # Mark a place above the compact preview panel; this must not paint terrain.
    bounds = page.locator("#world-canvas-stage").bounding_box()
    before_mark = page.evaluate("Array.from(worldCanvasDomain.state.field)")
    page.mouse.click(bounds["x"] + bounds["width"] * 0.3,
                     bounds["y"] + bounds["height"] * 0.35)
    assert page.evaluate("Array.from(worldCanvasDomain.state.field)") == before_mark
    page.locator("#world-canvas-trace-clear").click()
    assert not page.locator("#coast-detect-panel").is_visible()
    assert page.locator("#coast-detect-run").is_disabled()
