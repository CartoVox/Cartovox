"""A drawing can be followed as a guide: the middle ground (Delta V9).

Tester: "After you draw a map, you can choose if the app will use your heights
or generate its own. ... I think it'd be nice to have a third option where the
app sees what you drew and builds something kind of using the drawing as a
reference, as a sort of middle ground."

This draws a coastline and a raised range on the blank canvas, picks *Use my
drawing as a guide* (between generating and keeping), moves *How closely to
follow it*, builds at Sketch, and reads back that the world was built from the
guide at that strength -- in its settings, its import report and the reseed
plan that would rebuild it.
"""
import io
import os
from pathlib import Path

import pytest
from PIL import Image, ImageDraw

from test_author_regions_flow import api

pytestmark = pytest.mark.e2e


def _shots(tmp_path):
    folder = Path(os.environ.get("CARTOVOX_GUIDE_SHOTS") or tmp_path)
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def _screen(page, x, y):
    return page.evaluate("""([x, y]) => {
      const s = worldCanvasDomain.state;
      const r = document.getElementById('world-canvas-stage').getBoundingClientRect();
      const p = AtlasWorldCanvas.canvasToScreen(s.view, x, y);
      return {x: r.x + p[0], y: r.y + p[1]};
    }""", [x, y])


def _raise_range(page, points, passes=4):
    """Drag the Raise brush along a line of canvas points, a few times over."""
    page.evaluate("worldCanvasDomain.setTool('raise')")
    page.evaluate("() => new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)))")
    screen = [_screen(page, x, y) for x, y in points]
    for _ in range(passes):
        page.mouse.move(screen[0]["x"], screen[0]["y"])
        page.mouse.down()
        for point in screen[1:]:
            page.mouse.move(point["x"], point["y"], steps=12)
        page.mouse.up()


def _settled(page):
    page.wait_for_function(
        "document.querySelector('#import-workshop')?.getAttribute('aria-busy') !== 'true'")


@pytest.mark.viewports('desktop', reason='one real build is the point; the workshop layout is covered elsewhere')
def test_a_drawing_followed_as_a_guide_builds_from_its_shape(atlas_page, tmp_path):
    shots = _shots(tmp_path)
    page = atlas_page.page
    atlas_page.open_workspace("create", "explorer")
    if page.locator("#create-start").is_visible():
        page.get_by_role("button", name="Generate a new world").click()
        page.get_by_role("button", name="Writing and world building").click()
    page.locator('.create-route-segment[data-create-segment="own"]').click()
    page.locator("#btn-draw-world").click()
    page.locator("#world-canvas-rail-reference").click()
    image = Image.new("RGB", (1024, 512), (70, 130, 180))
    ImageDraw.Draw(image).ellipse((220, 110, 620, 400), fill=(190, 175, 90))
    stream = io.BytesIO()
    image.save(stream, format="PNG")
    page.locator("#world-canvas-trace-file").set_input_files({
        "name": "coast.png", "mimeType": "image/png", "buffer": stream.getvalue()})
    page.wait_for_function("!document.getElementById('coast-detect-apply').disabled")
    page.locator("#coast-detect-apply").click()
    # A range drawn across the continent: heights to follow.
    _raise_range(page, [(300, 180), (380, 250), (470, 330)])
    assert page.evaluate("worldCanvasDomain.state.tools.has('raise')")

    with page.expect_response("**/api/import-workshop/inspect", timeout=90_000):
        page.locator("#world-canvas-apply").click()
    _settled(page)
    relief = page.locator("[data-import-relief]")
    options = relief.locator("option")
    assert [options.nth(i).get_attribute("value") for i in range(options.count())] \
        == ["land-water", "guide", "heightfield"], "the guide sits between the two"
    assert [" ".join(options.nth(i).inner_text().split()) for i in range(options.count())] == [
        "Generate mountains, valleys and sea depths", "Use my drawing as a guide",
        "Keep my elevations"]
    assert relief.input_value() == "heightfield"
    assert page.locator("[data-import-guide-field]").is_hidden()

    with page.expect_response("**/api/import-workshop/inspect", timeout=90_000) as read:
        relief.select_option("guide")
    _settled(page)
    assert read.value.request.post_data_json["kind"] == "heightfield"
    assert page.locator("[data-import-relief]").input_value() == "guide"
    field = page.locator("[data-import-guide-field]")
    assert field.is_visible()
    assert page.locator("[data-import-guide-label]").inner_text() == "Balanced"
    ends = field.locator(".import-guide-ends").inner_text().split()
    assert ends == ["Loosely", "Closely"]
    workshop = page.locator("#import-workshop").inner_text()
    assert "Your drawing as a guide: its shape kept, the ground generated" in workshop
    assert "the shape of your heights" in workshop
    # The slider only sets how closely; it never re-reads the drawing.
    page.locator("[data-import-guide-strength]").evaluate(
        "el => { el.value = '0.8'; el.dispatchEvent(new Event('input', {bubbles: true})); }")
    assert page.locator("[data-import-guide-label]").inner_text() == "Closely"
    assert page.evaluate("state.settingsValues.terrain_guide_strength") == 0.8
    assert page.evaluate("state.settingsValues.terrain_land_heights") == "guide"
    assert page.evaluate("state.terrainImportUpload.interpretation.answers") == {
        "land_heights": "guide", "sea_floor": "guide"}
    field.scroll_into_view_if_needed()
    page.screenshot(path=str(shots / "drawing-guide-choice.png"))

    coast = page.locator("[data-drawn-coast-preview]")
    coast.wait_for(state="visible")
    page.wait_for_function("document.querySelector('[data-drawn-coast-preview]').naturalWidth > 0")
    assert coast.evaluate("(image) => image.naturalWidth / image.naturalHeight") == pytest.approx(2)
    assert coast.evaluate("(image) => image.clientWidth / image.clientHeight") == pytest.approx(2, rel=0.02)
    page.locator("[data-confirm-import]").click()
    share = page.locator("[data-import-world-share]")
    share.wait_for(state="visible")
    assert "of the picture and" in share.inner_text() and "of the globe" in share.inner_text()
    assert page.locator('[data-import-extent][value="planet"]').is_checked()
    assert "the whole planet, from pole to pole" in page.locator(".import-extent-reason").inner_text()
    page.locator("[data-import-continue]").click()
    page.locator("#create-stage-build").wait_for(state="visible")
    page.locator(".create-make-option:has(#create-make-sketch)").click()
    assert page.locator("#create-make-sketch").is_checked()
    page.locator("#create-world-name").fill("The Guided Coast")
    with page.expect_response("**/api/generate") as started:
        page.locator("#btn-generate-full").click()
    payload = started.value.request.post_data_json
    assert payload["name"] == "The Guided Coast"
    assert payload["overrides"]["terrain_land_heights"] == "guide"
    assert payload["overrides"]["terrain_sea_floor"] == "guide"
    assert payload["overrides"]["terrain_guide_strength"] == 0.8
    assert payload["terrain_import"]["interpretation"]["answers"]["land_heights"] == "guide"
    world_id = started.value.json()["world_id"]
    page.locator("#btn-view-generated-world").wait_for(state="visible", timeout=300_000)

    base = f"/api/worlds/{world_id}"
    config = api(page, f"{base}/file/world_config.json")
    assert config["terrain_land_heights"] == "guide"
    assert config["terrain_guide_strength"] == 0.8
    mapping = api(page, f"{base}/file/terrain_import.json")["mapping"]
    assert mapping["height_sources"]["land"]["source"] == "guide"
    assert mapping["relief_guide"]["strength"] == 0.8
    assert mapping["relief_guide"]["land"]["crest_cells"] > 0
    assert mapping["relief_basis"].startswith("author image followed as a guide")
    # A reseed rebuilds it the same way: the guide travels in the recipe.
    plan = page.evaluate("""async (path) => (await (await fetch(path, {method: 'POST',
        headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({scope: 'terrain', seed: 991, preview: true})})).json())""",
                         f"{base}/reseed")["plan"]
    assert plan["overrides"]["terrain_land_heights"] == "guide"
    assert plan["overrides"]["terrain_guide_strength"] == 0.8
    assert plan["terrain"]["drawn"]
