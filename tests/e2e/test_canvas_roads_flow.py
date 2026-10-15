"""A road drawn on the blank canvas is one of the world's roads (Delta V5).

Roads drawn on *Draw your world* used to come back as a picture laid over the
finished map: no town reached them, no journey used them, and the Sculptor
could not touch them. This draws a coastline, two towns and a road between
them with the canvas's own tools, builds at Sketch, and reads back that the
road is the world's own: one of its applied edits (the Road tool's record),
laid between the two towns, on the map's road layer as the author's, and
selectable in the Sculptor with Remove and Redraw.
"""
import io
import json

import pytest
from PIL import Image, ImageDraw

from test_author_regions_flow import api, click_canvas

pytestmark = pytest.mark.e2e

# Canvas pixels on the 1024 x 512 sheet: two towns on one continent.
TOWNS = [("Westhold", 330, 250), ("Eastgate", 480, 250)]
BEND = (405, 232)


def test_a_road_drawn_on_the_canvas_is_a_road_of_the_world(atlas_page):
    if atlas_page.viewport["name"] != "desktop":
        pytest.skip("one real build is the point; the canvas layout is covered elsewhere")
    page = atlas_page.page
    atlas_page.open_workspace("create", "explorer")
    if page.locator("#create-start").is_visible():
        page.get_by_role("button", name="Generate a new world").click()
        page.get_by_role("button", name="Writing and world building").click()
    page.locator('.create-route-segment[data-create-segment="own"]').click()
    page.locator("#btn-draw-world").click()
    page.locator("#world-canvas-rail-reference").click()
    image = Image.new("RGB", (1024, 512), (70, 130, 180))
    ImageDraw.Draw(image).ellipse((250, 100, 560, 420), fill=(190, 175, 90))
    stream = io.BytesIO()
    image.save(stream, format="PNG")
    page.locator("#world-canvas-trace-file").set_input_files({
        "name": "coast.png", "mimeType": "image/png", "buffer": stream.getvalue()})
    page.wait_for_function("!document.getElementById('coast-detect-apply').disabled")
    page.locator("#coast-detect-apply").click()

    page.evaluate("worldCanvasDomain.setTool('city')")
    for name, x, y in TOWNS:
        click_canvas(page, x, y)
        page.locator("#world-canvas-label-editor").wait_for(state="visible")
        page.locator("#world-canvas-label-text").fill(name)
        page.locator("#world-canvas-city-kind").select_option("town")
        page.locator("#world-canvas-label-save").click()
    # The road runs from town to town as they stand on the sheet (a dot may
    # land a few pixels from the click that placed it).
    placed = page.evaluate("worldCanvasDomain.state.cities.map(c => [c.name, c.x, c.y])")
    assert [row[0] for row in placed] == [name for name, _x, _y in TOWNS]
    page.evaluate("worldCanvasDomain.setTool('road')")
    for x, y in (placed[0][1:], BEND, placed[1][1:]):
        click_canvas(page, x, y)
    page.keyboard.press("Enter")
    page.wait_for_function("worldCanvasDomain.state.roads.length === 1")
    # The canvas Road tool asks for a name and a rank, as the Sculptor's does.
    page.locator("#world-canvas-label-editor").wait_for(state="visible")
    assert page.locator("#world-canvas-label-eyebrow").text_content() == "Road"
    page.locator("#world-canvas-label-text").fill("The Salt Road")
    page.locator("#world-canvas-road-class").select_option("trunk")
    page.locator("#world-canvas-label-save").click()
    road = page.evaluate("worldCanvasDomain.state.roads[0]")
    assert (road["name"], road["road_class"]) == ("The Salt Road", "trunk")
    page.locator("#world-canvas-apply").click()
    page.locator("[data-confirm-import]").wait_for()
    page.locator("[data-confirm-import]").click()
    # Confirming opens On the planet; Build is one click on from there.
    page.locator("[data-import-continue]").click()
    # Confirming opens Build: what to make, then Generate.
    page.locator("#create-stage-build").wait_for(state="visible")
    page.locator(".create-make-option:has(#create-make-sketch)").click()
    assert page.locator("#create-make-sketch").is_checked()
    assert not page.locator("#header-atlas").is_checked()
    with page.expect_response("**/api/generate") as started:
        page.locator("#btn-generate-full").click()
        page.locator("#text-input-value").fill("The Salt Coast")
        page.get_by_role("button", name="Build world", exact=True).click()
    payload = started.value.request.post_data_json
    assert payload["name"] == "The Salt Coast"
    world_id = started.value.json()["world_id"]
    (drawn,) = payload["terrain_import"]["drawn"]["roads"]
    assert len(drawn["points"]) == 3
    assert (drawn["name"], drawn["road_class"]) == ("The Salt Road", "trunk")
    page.locator("#btn-view-generated-world").wait_for(state="visible", timeout=300_000)

    # The road is one of the world's applied edits, as the Road tool's is.
    base = f"/api/worlds/{world_id}"
    assert api(page, f"{base}/file/world.json")["name"] == "The Salt Coast"
    overrides = api(page, f"{base}/file/overrides.json")
    (edit,) = [row for row in overrides["feature_removals"] if row.get("action") == "draw"]
    assert (edit["id"], edit["origin"], edit["feature_type"]) == (
        "edit_canvas_road_001", "blank_canvas", "road")
    assert (edit["name"], edit["road_class"]) == ("The Salt Road", "trunk")
    # Its ends were drawn on the two towns, so they are joined to them.
    assert edit["ends"] == ["Westhold", "Eastgate"]

    # Built between the two towns it was drawn between, and on the map's road
    # layer as the author's -- no separate "drawn roads" picture any more.
    lore = api(page, f"{base}/lore-map")
    assert "drawn_roads" not in [row["id"] for row in lore["categories"]]
    ours = [row for row in lore["routes"] if row["category"] == "roads"
            and row.get("source") == "author"]
    assert len(ours) == 1, [row["name"] for row in lore["routes"]]
    assert ours[0]["name"] == "The Salt Road"
    assert sorted(ours[0]["endpoints"]) and len(ours[0]["endpoints"]) == 2

    # The Sculptor selects it, with Remove and Redraw, as a road the author drew.
    # Where the build laid it: the drawing is placed on the planet first.
    lon, lat = edit["points"][1]
    cell = api(page, f"{base}/cell?lat={lat}&lon={lon}&pick_km=150")
    drawn_here = [row for row in cell.get("editable_features") or [] if row.get("drawn")]
    assert len(drawn_here) == 1, json.dumps(cell)[:1500]
    (road,) = drawn_here
    assert road["applied_edit_id"] == "edit_canvas_road_001"
    assert road["detail"] == "A road from your drawing · author canon"
    assert road["name"] == "The Salt Road"
    assert {"remove", "reshape"} <= set(road["actions"])

    # On the open world, the Sculptor's Road tool takes a town placed in this
    # session (not yet applied) for a town, as it takes one already built.
    page.locator("#btn-view-generated-world").click()
    atlas_page.open_workspace("world", "studio")
    page.wait_for_function("Boolean(window.mapEditor?.sheetRect?.())")
    snapped = page.evaluate("""([lat, lon]) => {
      const editor = window.mapEditor;
      const staged = {domain: 'civilization', action: 'add', feature_name: 'Newmarket',
                      target_lat: lat, target_lon: lon};
      editor.pendingEdits.feature_removals.push(staged);
      try {
        const point = AtlasMapGeometry.latLonToPoint(editor.sheetRect(), lat, lon);
        return editor.roadTown({clientX: point.x, clientY: point.y}, {lat, lon})?.name || null;
      } finally {
        editor.pendingEdits.feature_removals.pop();
      }
    }""", [lat, lon])
    assert snapped == "Newmarket"
