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
    page.locator("#coast-detect-panel summary").filter(has_text="Correct and protect").click()
    page.locator("#coast-detect-paint-land").click()
    brush = page.evaluate("""() => {
      const s=worldCanvasDomain.state, r=document.getElementById('world-canvas-stage').getBoundingClientRect();
      const p=AtlasWorldCanvas.canvasToScreen(s.view,130,100);
      return {x:r.x+p[0],y:r.y+p[1]};
    }""")
    page.mouse.click(brush["x"], brush["y"])
    assert "Corrections stay" in page.locator("#coast-detect-status").inner_text()
    page.locator("#coast-detect-undo-edit").click()
    page.mouse.click(brush["x"], brush["y"])
    page.locator("#coast-detect-protect").click()
    page.mouse.click(brush["x"], brush["y"])
    page.locator("#coast-detect-protect").click()
    page.locator("#coast-detect-run").click()
    page.wait_for_function("!document.getElementById('coast-detect-apply').disabled")
    assert page.evaluate("Array.from(worldCanvasDomain.state.field)") == before
    page.locator("#coast-detect-apply").click()
    page.wait_for_function("document.getElementById('coast-detect-status').textContent.includes('applied')")
    assert page.evaluate("worldCanvasDomain.state.field[250 * 1024 + 400]") > 0.5
    assert page.evaluate("worldCanvasDomain.state.field[155 * 1024 + 665]") > 0.5
    assert page.evaluate("worldCanvasDomain.state.field[100 * 1024 + 130]") > 0.5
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
    page.get_by_role("button", name="Remove picture", exact=True).click()
    page.wait_for_function("document.getElementById('coast-detect-panel').hidden")
    assert not page.locator("#coast-detect-panel").is_visible()
    assert page.locator("#coast-detect-run").is_disabled()


def test_import_detection_corrections_survive_redetection_and_apply(atlas_page, tmp_path):
    page = atlas_page.page
    atlas_page.open_workspace("create", "explorer")
    image = Image.new("RGB", (1024, 512), (170, 210, 230))
    ImageDraw.Draw(image).ellipse((300, 140, 620, 400), fill=(210, 180, 100))
    stream = io.BytesIO()
    image.save(stream, format="PNG")
    # Upload through the actual file handler, then open its trace workspace.
    page.locator("#terrain-heightfield-file").set_input_files({
        "name": "pale-ocean.png", "mimeType": "image/png", "buffer": stream.getvalue()})
    page.wait_for_function("Boolean(state.terrainImportUpload?.land_mask_data_url)")
    page.evaluate("importWorkshopDomain.openViewer('trace')")
    page.locator("#import-viewer").wait_for(state="visible")
    page.wait_for_function("!document.getElementById('import-coast-apply').disabled")
    assert "13% land" in page.locator("#import-coast-status").inner_text()
    page.screenshot(path=str(tmp_path / "import-coastline-preview.png"))
    page.locator("#import-coast-panel summary").filter(has_text="Correct and protect").click()
    page.locator("#import-coast-paint-land").click()
    # Pick open ocean left of the panel and above its compact placement.
    point = page.evaluate("""() => {
      const s=importViewerDomain.state, r=document.getElementById('import-viewer-stage').getBoundingClientRect();
      return {x:r.x+s.view.x+130*s.view.zoom,y:r.y+s.view.y+100*s.view.zoom};
    }""")
    page.mouse.move(point["x"], point["y"])
    page.mouse.down()
    page.mouse.move(point["x"] + 5, point["y"], steps=3)
    page.mouse.up()
    assert "Corrections stay" in page.locator("#import-coast-status").inner_text()
    page.locator("#import-coast-protect").click()
    page.mouse.click(point["x"], point["y"])
    # Toggling off the protection tool restores the full panel.
    page.locator("#import-coast-protect").click()
    page.locator("#import-coast-mode").select_option("dark-land")
    page.locator("#import-coast-run").click()
    page.wait_for_function("!document.getElementById('import-coast-apply').disabled")
    assert "Corrections stay" in page.locator("#import-coast-status").inner_text()
    page.locator("#import-coast-apply").click()
    page.wait_for_function("importViewerDomain.state.polygons.length > 0")
    kept = page.evaluate("""() => {
      const s=importViewerDomain.state;
      const mask=AtlasImportViewer.rasterizeLandMask(s.polygons,1024,512);
      return mask[100*1024+130];
    }""")
    assert kept == 255
    page.locator("#import-viewer-undo").click()
    assert page.evaluate("importViewerDomain.state.polygons.length") == 0
    page.locator("#import-viewer-redo").click()
    page.locator("#import-viewer-apply").click()
    page.wait_for_function("Boolean(state.terrainImportUpload?.traced && state.terrainImportUpload?.land_mask_data_url)")
    assert page.evaluate("state.terrainImportUpload.traced.source") == "pale-ocean.png"


def test_magnetic_anchors_follow_the_reference_coast_in_both_editors(atlas_page):
    if atlas_page.viewport["name"] != "desktop":
        pytest.skip("edge geometry is independent of viewport size")
    page = atlas_page.page
    image = Image.new("RGB", (1024, 512), (50, 110, 180))
    ImageDraw.Draw(image).rectangle((200, 100, 600, 400), fill=(200, 180, 100))
    stream = io.BytesIO()
    image.save(stream, format="PNG")
    import base64
    data_url = "data:image/png;base64," + base64.b64encode(stream.getvalue()).decode()
    page.evaluate("data => importViewerDomain.open({mode:'trace', sourceDataUrl:data, name:'magnet.png'})", data_url)
    page.wait_for_function("!document.getElementById('import-coast-apply').disabled")
    page.locator("#import-coast-close").click()
    page.locator("#import-viewer-magnetic").check()
    for x, y in [(200, 100), (600, 400)]:
        point = page.evaluate("""([x,y]) => {
          const s=importViewerDomain.state,r=document.getElementById('import-viewer-stage').getBoundingClientRect();
          return {x:r.x+s.view.x+x*s.view.zoom,y:r.y+s.view.y+y*s.view.zoom};
        }""", [x, y])
        page.mouse.click(point["x"], point["y"])
    points = page.evaluate("importViewerDomain.state.active.points")
    assert len(points) > 3
    assert any(abs(x - 600) < 8 and abs(y - 100) < 8 or abs(x - 200) < 8 and abs(y - 400) < 8 for x, y in points)
    page.locator("#import-viewer-close").click()
    page.evaluate("worldCanvasDomain.open()")
    page.locator("#world-canvas-rail-reference").click()
    page.locator("#world-canvas-trace-file").set_input_files({
        "name": "magnet.png", "mimeType": "image/png", "buffer": stream.getvalue()})
    page.wait_for_function("!document.getElementById('coast-detect-apply').disabled")
    page.locator("#coast-detect-close").click()
    page.locator("#world-canvas-magnetic").check()
    page.evaluate("worldCanvasDomain.setTool('outline')")
    for x, y in [(200, 100), (600, 400)]:
        point = page.evaluate("""([x,y]) => {
          const s=worldCanvasDomain.state,r=document.getElementById('world-canvas-stage').getBoundingClientRect();
          const p=AtlasWorldCanvas.canvasToScreen(s.view,x,y); return {x:r.x+p[0],y:r.y+p[1]};
        }""", [x, y])
        page.mouse.click(point["x"], point["y"])
    points = page.evaluate("worldCanvasDomain.state.activeOutline.points")
    assert len(points) > 3
    assert any(abs(x - 600) < 8 and abs(y - 100) < 8 or abs(x - 200) < 8 and abs(y - 400) < 8 for x, y in points)
