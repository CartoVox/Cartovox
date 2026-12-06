"""The real canvas previews detection, applies it once and supports undo."""

import io

import pytest
from PIL import Image, ImageDraw
from playwright.sync_api import expect

from e2e.test_v082_flow import open_create


pytestmark = pytest.mark.e2e


def test_detected_drawing_can_generate_directly_from_visible_review_actions(atlas_page, tmp_path):
    page = atlas_page.page
    atlas_page.open_workspace("create", "explorer")
    if page.locator("#create-start").is_visible():
        page.get_by_role("button", name="Generate a world").click()
        page.get_by_role("button", name="Writing and world building").click()
    page.locator(".create-route-segment[data-create-segment=\"own\"]").click(); page.locator("#btn-draw-world").click()
    page.locator("#world-canvas-rail-reference").click()
    image = Image.new("RGB", (1024, 512), (70, 130, 180))
    ImageDraw.Draw(image).ellipse((250, 100, 550, 430), fill=(190, 175, 90))
    stream = io.BytesIO()
    image.save(stream, format="PNG")
    page.locator("#world-canvas-trace-file").set_input_files({
        "name": "coast.png", "mimeType": "image/png", "buffer": stream.getvalue()})
    page.wait_for_function("!document.getElementById('coast-detect-apply').disabled")
    page.locator("#coast-detect-apply").click()
    page.locator("#world-canvas-apply").click()
    page.locator("[data-confirm-import]").wait_for()
    # Visibility alone does not prove the next step is inside the viewport.
    # Assert before Playwright's click can scroll a buried button into view.
    assert page.locator("[data-confirm-import]").evaluate("""el => {
      const r=el.getBoundingClientRect();
      return r.top >= 0 && r.bottom <= innerHeight && r.left >= 0 && r.right <= innerWidth;
    }""")
    build = page.locator("#create-step-own-build")
    assert build.get_attribute("aria-disabled") == "true"
    # Confirming is the coastline's answer: the next page, On the planet;
    # Build, where Generate is, is one click on from any page after it.
    page.locator("[data-confirm-import]").click()
    page.locator('#create-steps [data-create-step="placement"][data-step-state="current"]').wait_for()
    page.locator("[data-import-continue]").click()
    page.locator("#create-stage-build").wait_for(state="visible")
    assert page.locator("#btn-generate-full").is_enabled()
    atlas_page.open_create_step("review")
    assert page.locator("[data-import-relief]").input_value() == "land-water"
    # Real elevation preservation remains an explicit choice, and changing
    # the source interpretation requires a fresh coastline confirmation.
    with page.expect_response("**/api/import-workshop/inspect"):
        page.locator("[data-import-relief]").select_option("heightfield")
    page.wait_for_function("state.terrainImportUpload.interpretation?.kind === 'heightfield'")
    assert build.get_attribute("aria-disabled") == "true"
    with page.expect_response("**/api/import-workshop/inspect"):
        page.locator("[data-import-relief]").select_option("land-water")
    page.wait_for_function("state.terrainImportUpload.interpretation?.kind === 'land-water'")
    # Where the map sits on the planet is its own page.
    atlas_page.open_create_step("placement")
    with page.expect_response("**/api/import-workshop/inspect"):
        page.locator("[data-import-fill]").select_option("ocean")
    page.wait_for_function("state.terrainImportUpload.interpretation?.completion_fill === 'ocean'")
    with page.expect_response("**/api/import-workshop/inspect") as scaled:
        page.locator("[data-import-coverage]").evaluate("""el => {
          el.value='0.15'; el.dispatchEvent(new Event('input',{bubbles:true}));
          el.dispatchEvent(new Event('change',{bubbles:true}));
        }""")
    assert scaled.value.json()["placement"]["imported_land_fraction"] < 0.01
    page.wait_for_function("state.terrainImportUpload.interpretation?.coverage_fraction === 0.15")
    share = page.locator("[data-import-world-share]").inner_text()
    assert "% of the picture" in share and "% of the globe" in share
    # Placing it left the coastline alone, but the relief changed it, so it
    # waits for a fresh confirmation -- on its own page.
    assert build.get_attribute("aria-disabled") == "true"
    atlas_page.open_create_step("review")
    page.locator("[data-confirm-import]").click()
    page.locator("[data-import-continue]").click()
    page.locator("#create-stage-build").wait_for(state="visible")
    atlas_page.open_create_step("review")
    original = page.evaluate("state.terrainImportUpload.data_url")
    controls = page.get_by_role("region", name="Coastline options")
    if atlas_page.viewport["name"] != "compact":
        controls.evaluate("el => el.scrollTop=0")
        # The coastline's options are a page of their own now, so on a big
        # window they may fit whole; when they do not, the column scrolls on
        # its own and the previews stay where they are.
        if controls.evaluate("el => el.scrollHeight > el.clientHeight"):
            before = page.locator(".import-preview-pair").bounding_box()
            controls.hover()
            page.mouse.wheel(0, 500)
            page.wait_for_function("document.querySelector('.import-controls').scrollTop > 0")
            after = page.locator(".import-preview-pair").bounding_box()
            assert abs(before["y"] - after["y"]) < 1
            controls.focus()
            page.keyboard.press("End")
            page.wait_for_function("""() => {
              const el=document.querySelector('.import-controls');
              return el.scrollTop + el.clientHeight >= el.scrollHeight - 2;
            }""")
        # Scrolled to its end, the end is on screen. The column used to carry
        # a guessed viewport-relative height while the panel scrolled behind
        # it, so its own box finished below the window: the last question was
        # only reachable by scrolling the panel too, which slid the previews
        # it was meant to be read against out from beside it.
        assert page.evaluate("""() => {
          const el = document.querySelector('.import-controls');
          const last = el.lastElementChild.getBoundingClientRect();
          return el.getBoundingClientRect().bottom <= innerHeight
            && last.bottom <= innerHeight && last.top >= 0;
        }""")
    else:
        assert controls.evaluate("el => el.scrollHeight <= el.clientHeight + 1")
    # The way on stays reachable while the author reads the optional controls.
    page.locator(".import-guidance summary").scroll_into_view_if_needed()
    assert page.locator("[data-import-continue]").evaluate("""el => {
      const r=el.getBoundingClientRect(); return r.top >= 0 && r.bottom <= innerHeight;
    }""")
    page.locator(".import-workshop-head").scroll_into_view_if_needed()
    page.screenshot(path=str(tmp_path / "coastline-generate-actions.png"))
    # Exercise the actual generation bridge and payload without launching an
    # expensive simulation in a browser layout regression.
    page.route("**/api/generate", lambda route: route.fulfill(
        json={"world_id": "coastline-browser-test"}))
    page.route("**/api/generate/status?*", lambda route: route.fulfill(json={
        "world_id": "coastline-browser-test", "status": "queued", "kind": "generation",
        "logs": [], "log_from": 0, "log_total": 0, "progress": 0}))
    page.locator("[data-import-continue]").click()
    page.locator("#create-stage-build").wait_for(state="visible")
    page.get_by_label("Name this world").fill("The Glass Sea")
    with page.expect_request("**/api/generate") as request:
        page.locator("#btn-generate-full").click()
    payload = request.value.post_data_json
    assert payload["name"] == "The Glass Sea"
    assert payload["terrain_import"]["data_url"] == original
    assert payload["terrain_import"]["interpretation"]["confirmed"] is True
    assert payload["terrain_import"]["interpretation"]["kind"] == "land-water"
    assert payload["terrain_import"]["interpretation"]["coverage_fraction"] == 0.15
    assert payload["terrain_import"]["interpretation"]["completion_fill"] == "ocean"
    assert payload["terrain_import"]["drawn"]["strokes"] >= 1
    assert 0.1 < payload["terrain_import"]["drawn"]["land_share"] < 0.2


def test_reference_detects_previews_applies_and_undoes(atlas_page):
    page = atlas_page.page
    atlas_page.open_workspace("create", "explorer")
    if page.locator("#create-start").is_visible():
        page.get_by_role("button", name="Generate a world").click()
        page.get_by_role("button", name="Writing and world building").click()
    page.locator(".create-route-segment[data-create-segment=\"own\"]").click(); page.locator("#btn-draw-world").click()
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


@pytest.mark.viewports('desktop', reason='edge geometry is independent of viewport size')
def test_magnetic_anchors_follow_the_reference_coast_in_both_editors(atlas_page):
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


@pytest.mark.viewports("desktop")
def test_a_large_coastline_is_reviewed_before_the_build_grid_resamples_it(atlas_page):
    page = open_create(atlas_page)
    page.locator('.create-route-segment[data-create-segment="own"]').click()
    image = Image.new("RGB", (4608, 2304), (24, 72, 156))
    pen = ImageDraw.Draw(image)
    pen.ellipse((600, 310, 3300, 1800), fill="white")
    pen.rectangle((1700, 310, 1711, 450), fill=(24, 72, 156))
    pen.ellipse((3500, 800, 3520, 820), fill="white")
    stream = io.BytesIO()
    image.save(stream, "PNG")
    with page.expect_response("**/api/import-workshop/inspect", timeout=90_000):
        page.locator("#terrain-heightfield-file").set_input_files(
            {"name": "islands.png", "mimeType": "image/png", "buffer": stream.getvalue()})
    coast = page.locator("img[data-world-placement]")
    page.wait_for_function("document.querySelector('img[data-world-placement]')?.naturalWidth === 2048")
    expect(coast).to_have_attribute("alt", "Interpreted coastline")
    page.locator("[data-confirm-import]").click()
    page.locator("[data-import-continue]").click()
    expect(page.locator("#create-stage-build")).to_be_visible()
    note = page.locator("#create-coastline-grid-note")
    page.locator(".create-make-option:has(#create-make-quick)").click()
    expect(note).to_contain_text("narrow bays and small islands", timeout=20_000)
    expect(note).to_be_visible()
    page.locator(".create-make-option:has(#create-make-full)").click()
    expect(note).to_be_hidden()
