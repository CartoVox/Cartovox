"""Regions drawn on Create become the world's realms, and the atlas follows them.

The tester's words: "I have created region borders on the create page but
when simulated, the region borders, names, and capitals are completely
ignored". This draws two realms and their capitals with the canvas's own
tools, with the same realms also named on the Realm roster (the path
that dropped them), asks for plates that follow the author's regions, builds
at Sketch, and reads back what the world made of them.
"""
import io
import json

import pytest
from PIL import Image, ImageDraw

pytestmark = pytest.mark.e2e

# Canvas pixels on the 1024 x 512 sheet: two side-by-side realms on one
# continent, each with its capital near the middle.
REALMS = [
    {"name": "Aldmark", "corners": [(290, 180), (400, 180), (400, 320), (290, 320)],
     "capital": ("Westhold", 345, 250)},
    {"name": "Brennvar", "corners": [(415, 180), (520, 180), (520, 320), (415, 320)],
     "capital": ("Eastgate", 468, 250)},
]


def click_canvas(page, x, y):
    # A tool change lays out the bars above the stage on the next frame. On a
    # desk they keep one height and the drawing stays put
    # (test_canvas_steady_stage_flow); where they wrap the stage moves, so the
    # point is read after that layout, or a corner lands off where it was
    # aimed and a realm never closes.
    page.evaluate("() => new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)))")
    point = page.evaluate("""([x, y]) => {
      const s = worldCanvasDomain.state;
      const r = document.getElementById('world-canvas-stage').getBoundingClientRect();
      const p = AtlasWorldCanvas.canvasToScreen(s.view, x, y);
      return {x: r.x + p[0], y: r.y + p[1]};
    }""", [x, y])
    page.mouse.click(point["x"], point["y"])


def api(page, path):
    return page.evaluate("async (path) => (await fetch(path)).json()", path)


@pytest.mark.viewports('desktop', reason='one real build is the point; the canvas layout is covered elsewhere')
def test_drawn_regions_keep_their_borders_names_capitals_and_plates(atlas_page):
    page = atlas_page.page
    atlas_page.open_workspace("create", "explorer")
    if page.locator("#create-start").is_visible():
        page.get_by_role("button", name="Generate a world").click()
        page.get_by_role("button", name="Writing and world building").click()
    # The realms are also named on the Realm roster, which travels with every
    # Create generation: the drawn border used to be dropped as a duplicate.
    page.evaluate("""() => localStorage.setItem('cartovox.nationBrief', JSON.stringify({
      realms: [{name: 'Aldmark', capital: 'Westhold'}, {name: 'Brennvar', capital: 'Eastgate'}]}))""")
    page.evaluate("nationBriefDomain.replace(JSON.parse(localStorage.getItem('cartovox.nationBrief')))")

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

    page.evaluate("worldCanvasDomain.setTool('realm')")
    for realm in REALMS:
        for x, y in realm["corners"]:
            click_canvas(page, x, y)
        click_canvas(page, *realm["corners"][0])  # closing on the first point
        page.locator("#world-canvas-label-editor").wait_for(state="visible")
        page.locator("#world-canvas-label-text").fill(realm["name"])
        page.locator("#world-canvas-label-save").click()
    page.evaluate("worldCanvasDomain.setTool('city')")
    for realm in REALMS:
        name, x, y = realm["capital"]
        click_canvas(page, x, y)
        page.locator("#world-canvas-label-editor").wait_for(state="visible")
        page.locator("#world-canvas-label-text").fill(name)
        page.locator("#world-canvas-city-kind").select_option("capital")
        # The realm the dot sits inside is chosen for it.
        assert page.locator("#world-canvas-city-realm").input_value() == realm["name"]
        page.locator("#world-canvas-label-save").click()
    assert page.evaluate("worldCanvasDomain.state.realms.map(r => r.name)") == ["Aldmark", "Brennvar"]
    page.locator("#world-canvas-apply").click()
    page.locator("[data-confirm-import]").wait_for()
    page.locator("[data-confirm-import]").click()
    # Confirming opens On the planet; Build is one click on from there.
    page.locator("[data-import-continue]").click()

    # Sketch, the atlas left for later, and plates that follow my regions.
    # Confirming opens Build: what to make, then Generate.
    page.locator("#create-stage-build").wait_for(state="visible")
    page.locator(".create-make-option:has(#create-make-sketch)").click()
    assert page.locator("#create-make-sketch").is_checked()
    assert not page.locator("#header-atlas").is_checked()
    follow = page.locator("#header-atlas-follow-regions")
    if follow.is_visible():
        follow.check()
    else:
        follow.evaluate("el => { el.checked = true; el.dispatchEvent(new Event('change', {bubbles: true})); }")
    with page.expect_response("**/api/generate") as started:
        page.locator("#btn-generate-full").click()
    payload = started.value.request.post_data_json
    world_id = started.value.json()["world_id"]
    assert payload["atlas_options"]["region_plates"] == "mine"
    assert [r["name"] for r in payload["terrain_import"]["drawn"]["realms"]] == ["Aldmark", "Brennvar"]
    assert [r["name"] for r in payload["nation_brief"]["realms"]] == ["Aldmark", "Brennvar"]
    page.locator("#btn-view-generated-world").wait_for(state="visible", timeout=300_000)

    # The generated name replaces the provisional job ID on completion.
    world_id = api(page, f"/api/generate/status?world_id={world_id}")["world_id"]

    # Both realms stand where they were drawn, by the names they were given.
    base = f"/api/worlds/{world_id}"
    for realm in REALMS:
        capital = realm["capital"][0]
        found = api(page, f"{base}/gazetteer?q={realm['name']}")["entries"]
        entry = next(row for row in found if row["name"] == realm["name"])
        assert entry["kind"] == "realms" and f"capital {capital}" in entry["subtitle"]
        cities = api(page, f"{base}/gazetteer?q={capital}")["entries"]
        assert any(row["name"] == capital and row["kind"] == "cities" for row in cities)
    placement = api(page, f"{base}/file/drawn_placement.json")
    assert [(row["name"], row["placed"], row["on_the_spot"])
            for row in placement["cities"]] == [
        ("Westhold", True, True), ("Eastgate", True, True)]
    report = api(page, f"{base}/file/terrain_import.json")["drawn_realms"]
    assert report["honoured_count"] == 2, json.dumps(report)[:600]

    # Hold the busy state before entering the Atlas. An idle first visit
    # starts the draft automatically, replacing the manual controls.
    page.locator("#btn-view-generated-world").click()
    page.locator("#tab-studio.active").wait_for(state="visible")
    page.wait_for_function("id => state.activeWorldId === id && !state.isGenerating", arg=world_id)
    atlas_page.wait_for_map_ready()
    page.evaluate("state.isGenerating = true")
    atlas_page.open_workspace("world", "atlas")
    card_box = page.locator("#deferred-atlas-follow-regions")
    card_box.wait_for(state="attached")
    assert card_box.is_checked()
    # Whole regions, outlined, unless the author turns either off.
    assert page.locator("#deferred-atlas-region-frame").input_value() == "whole"
    assert page.locator("#deferred-atlas-region-outline").input_value() == "drawn"
    # A click made while the finished build is still opening its world (the
    # app is busy until then) waits for it instead of doing nothing at all.
    with page.expect_request("**/atlas/render-deferred", timeout=60_000):
        draft = page.locator("#btn-render-deferred-atlas-draft")
        draft.click()
        # Release the simulated busy world only after the actual queued action
        # has entered its visible waiting state.
        from playwright.sync_api import expect
        expect(draft).to_contain_text("Waiting")
        # Busy, and unavailable to a second press: natively disabled, or held
        # by aria-disabled when it kept the keyboard's focus.
        expect(draft).to_have_attribute("aria-busy", "true")
        expect(draft).to_be_disabled()
        assert page.evaluate("state.isGenerating")
        page.evaluate("state.isGenerating = false")
    page.locator('.atlas-thumb[data-kind="region"]').first.wait_for(
        state="attached", timeout=300_000)
    # Each thumb also carries its review badge in a span of its own.
    titles = page.locator('.atlas-sheet-card .atlas-thumb[data-kind="region"]'
                          ' > span:not(.atlas-sheet-review-badge)').all_inner_texts()
    assert [title.split(" — ")[0] for title in titles] == ["Aldmark", "Brennvar"]
    # Each plate is outlined along the border that was drawn for it.
    drawn = [row for row in api(page, f"{base}/file/world_summary.json")["atlas_plates"]
             if row["kind"] == "region" and row.get("variant") == "named"]
    assert [(row["title"], row.get("subject")) for row in drawn] == [
        ("Aldmark", {"border": "Aldmark"}), ("Brennvar", {"border": "Brennvar"})]
