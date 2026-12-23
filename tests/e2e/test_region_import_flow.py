"""A drawn island as a region world at its true size (Delta V13).

Testers want small worlds for games and novels, and many already have a map
of their region. Draw › an island with two towns; "This map shows" › a region
50 miles across (50 × 25 on the 2 : 1 canvas). The Candidates step builds
the region's planet quietly and offers versions of the island on it, each
keeping the drawing. The one
chosen is built at Standard detail and the world opens on its region: the
drawn coastline is the region's own, and the drawn towns are its major
places, with villages and roads filled in round them.
"""
import io
import shutil

import numpy as np
import pytest
from PIL import Image, ImageDraw

from test_author_regions_flow import api, click_canvas

pytestmark = pytest.mark.e2e

#: Canvas pixels on the 1024 x 512 sheet: one island, two towns on it.
ISLAND = (250, 100, 560, 420)
TOWNS = [("Harrowmere", 330, 250, "capital"), ("Saltby", 470, 300, "town")]


def _nothing_clipped(page, selector):
    clipped = page.evaluate("""selector => [...document.querySelectorAll(
        `${selector} button, ${selector} label, ${selector} dd, ${selector} strong`)]
      .filter(node => node.offsetParent && getComputedStyle(node).display !== 'inline'
        && (node.scrollWidth > node.clientWidth + 1
        || node.scrollHeight > node.clientHeight + 1))
      .map(node => node.textContent.trim())""", selector)
    assert clipped == []


@pytest.mark.viewports('desktop', reason='two real builds are the point; one viewport is enough')
def test_a_drawn_island_becomes_a_region_world_of_its_own_size(atlas_page):
    worlds = atlas_page.server.data_root / "worlds"
    before = {path.name for path in worlds.iterdir()}
    try:
        _journey(atlas_page)
    finally:
        # The host planet and its region are this journey's own: delete them.
        from world.manager import rebuild_index
        for path in worlds.iterdir():
            if path.is_dir() and path.name not in before:
                shutil.rmtree(path, ignore_errors=True)
        rebuild_index()


def _draw(page):
    page.locator('.create-route-segment[data-create-segment="own"]').click()
    page.locator("#btn-draw-world").click()
    page.locator("#world-canvas-rail-reference").click()
    image = Image.new("RGB", (1024, 512), (70, 130, 180))
    ImageDraw.Draw(image).ellipse(ISLAND, fill=(190, 175, 90))
    stream = io.BytesIO()
    image.save(stream, format="PNG")
    page.locator("#world-canvas-trace-file").set_input_files({
        "name": "island.png", "mimeType": "image/png", "buffer": stream.getvalue()})
    page.wait_for_function("!document.getElementById('coast-detect-apply').disabled")
    page.locator("#coast-detect-apply").click()
    page.evaluate("worldCanvasDomain.setTool('city')")
    for name, x, y, kind in TOWNS:
        click_canvas(page, x, y)
        page.locator("#world-canvas-label-editor").wait_for(state="visible")
        page.locator("#world-canvas-label-text").fill(name)
        page.locator("#world-canvas-city-kind").select_option(kind)
        page.locator("#world-canvas-label-save").click()
    page.locator("#world-canvas-apply").click()
    page.locator("[data-confirm-import]").wait_for()
    page.wait_for_function(
        "document.querySelector('#import-workshop')?.getAttribute('aria-busy') !== 'true'")
    page.locator("[data-confirm-import]").click()


def _journey(atlas_page):
    page = atlas_page.page
    atlas_page.open_workspace("create", "explorer")
    if page.locator("#create-start").is_visible():
        page.get_by_role("button", name="Generate a world").click()
        page.get_by_role("button", name="Writing and world building").click()
    _draw(page)

    # This map shows: a region 50 miles across, its latitude left to the
    # description. The canvas is 2 : 1, so the preset follows its shape:
    # 50 × 25 miles, the drawing never stretched.
    atlas_page.open_create_step("placement")
    with page.expect_response("**/api/import-workshop/inspect"):
        page.locator('[data-import-extent][value="region-world"]').check()
    page.wait_for_function(
        "document.querySelector('#import-workshop')?.getAttribute('aria-busy') !== 'true'")
    field = page.locator("[data-import-region-field]")
    field.wait_for(state="visible")
    preset = field.locator('[data-import-region="size"][value="50mi"]')
    label = field.locator("label.import-region-size").filter(
        has=page.locator('[data-import-region="size"][value="50mi"]'))
    assert label.inner_text().strip() == "50 × 25 mi"
    preset.check()
    region = page.evaluate("state.terrainImportUpload.interpretation.region_world")
    assert (region["width"], region["height"], region["unit"]) == (50, 25, "mi")
    assert page.evaluate("state.terrainImportUpload.interpretation.confirmed") is True
    _nothing_clipped(page, "[data-import-extent-field]")

    # Candidates: the region's versions, not whole planets.
    atlas_page.open_create_step("choices")
    panel = page.locator("#import-region-choices")
    panel.wait_for(state="visible")
    assert page.locator("#import-choices-grid").is_hidden()
    page.locator("#import-region-levels .region-level-estimate").first.filter(
        has_text="on disk").wait_for()
    assert "40 m cells" in page.locator('#import-region-levels [data-level="standard"]').inner_text()
    page.locator("#import-region-brief").fill("a temperate island kingdom")
    page.locator("#import-region-count").select_option("6")
    page.locator("#btn-import-region-find").click()
    cards = page.locator("#import-region-cards .region-candidate")
    cards.first.wait_for(state="visible", timeout=400_000)
    assert cards.count() == 6
    page.wait_for_function("""() => [...document.querySelectorAll('#import-region-cards img')]
      .every(img => img.complete && img.naturalWidth > 0)""")
    grounds = {card.locator(".region-candidate-score").inner_text() for card in cards.all()}
    assert len(grounds) >= 2, grounds
    assert "50 × 25 mi" in page.locator("#import-region-note").inner_text()
    assert "stretched" not in page.locator("#import-region-note").inner_text()
    _nothing_clipped(page, "#import-region-choices")

    # The second version, built: the world opens on its region.
    cards.nth(1).click()
    build = page.locator("#import-region-build")
    build.wait_for(state="visible")
    facts = page.locator("#import-region-facts").inner_text()
    assert "50 × 25 mi" in facts and "2 towns" in facts
    page.locator("#btn-import-region-build").click()
    page.wait_for_function(
        "() => globalThis.AtlasContinentMaps?.instance?.current()?.home === true", timeout=400_000)
    page.wait_for_function("""() => {
      const stage = document.getElementById('continent-stage');
      return stage && !stage.hidden && stage.dataset.subject === 'region'
        && stage.getAttribute('aria-busy') === 'false';
    }""", timeout=60_000)

    # The drawn coastline is the region's own, at every step, and the drawn
    # towns are its major places with villages round them.
    world_id = page.evaluate("() => state.activeWorldId")
    record = api(page, f"/api/worlds/{world_id}/region-world")
    assert record["drawn"]["towns"] == 2
    rid, level = record["region"], record["level"]
    from world import region_drawing as rd
    from world import region_generation as rg
    from world import region_maps as rm
    world_dir = atlas_page.server.data_root / "worlds" / world_id
    spec = rm.read_spec(str(world_dir), rid)
    sheet = rd.load(rd.region_path(str(world_dir), rid), spec["drawing"]["digest"])
    plan = rm.plan_level(str(world_dir), spec, level)
    finest = plan["steps"][-1]
    land = np.asarray(rg.level_fields(str(world_dir), rid, level, ["land"], step=finest.step,
                                      plan=plan)["land"], dtype=bool)
    f = finest.frame
    x = f.x_min_km + (np.arange(f.w) + 0.5) * f.cell_km
    y = f.y_max_km - (np.arange(f.h) + 0.5) * f.cell_km
    drawn, on = rd.drawn_land(sheet, y, x, f.cell_km)
    assert (drawn == land)[on].mean() > 0.999
    places = api(page, f"/api/worlds/{world_id}/region-maps/{rid}/places?level={level}")
    rows = places.get("places") or []
    named = {row["name"]: row for row in rows if row.get("drawn")}
    assert set(named) == {"Harrowmere", "Saltby"}
    assert named["Harrowmere"]["class"] == "capital"
    assert sum(1 for row in rows if row["class"] in ("village", "hamlet")) >= 5


@pytest.mark.viewports('desktop', reason='a real build is the point; one viewport is enough')
def test_a_big_picture_keeps_its_own_coast_in_the_region_built_from_it(atlas_page, tmp_path):
    """A 6,000 x 3,000 picture, its shore toothed finer than the import's
    2,048 pixel copy: the built region has the picture's teeth."""
    y, x = np.mgrid[:3000, :6000]
    around = np.arctan2(y - 1500, x - 3000)
    drawn = np.hypot(x - 3000, y - 1500) < 1100 + 14 * np.sign(np.sin(around * 260))
    picture = tmp_path / "big-island.png"
    Image.fromarray(np.where(drawn[..., None], (196, 180, 140), (70, 130, 180)).astype(np.uint8)).save(
        picture, compress_level=1)
    page = atlas_page.page
    worlds = atlas_page.server.data_root / "worlds"
    before = {path.name for path in worlds.iterdir()}
    try:
        atlas_page.open_workspace("create", "explorer")
        if page.locator("#create-start").is_visible():
            page.get_by_role("button", name="Generate a world").click()
            page.get_by_role("button", name="Writing and world building").click()
        page.locator('.create-route-segment[data-create-segment="own"]').click()
        page.locator("#terrain-heightfield-file").set_input_files(str(picture))
        page.locator("[data-confirm-import]").wait_for()
        page.wait_for_function(
            "document.querySelector('#import-workshop')?.getAttribute('aria-busy') !== 'true'")
        page.locator("[data-confirm-import]").click()
        atlas_page.open_create_step("placement")
        with page.expect_response("**/api/import-workshop/inspect"):
            page.locator('[data-import-extent][value="region-world"]').check()
        page.wait_for_function(
            "document.querySelector('#import-workshop')?.getAttribute('aria-busy') !== 'true'")
        page.locator('[data-import-region="size"][value="50mi"]').check()
        atlas_page.open_create_step("choices")
        page.locator("#import-region-choices").wait_for(state="visible")
        page.locator("#import-region-count").select_option("6")
        page.locator("#btn-import-region-find").click()
        card = page.locator("#import-region-cards .region-candidate").first
        card.wait_for(state="visible", timeout=400_000)
        card.click()
        page.locator("#import-region-build").wait_for(state="visible")
        page.locator("#btn-import-region-build").click()
        page.wait_for_function(
            "() => globalThis.AtlasContinentMaps?.instance?.current()?.home === true", timeout=400_000)
        world_id = page.evaluate("() => state.activeWorldId")
        record = api(page, f"/api/worlds/{world_id}/region-world")
        from world import region_drawing as rd
        from world import region_generation as rg
        from world import region_maps as rm
        world_dir = str(worlds / world_id)
        rid, level = record["region"], record["level"]
        spec = rm.read_spec(world_dir, rid)
        assert spec["drawing"]["fine_shape"] == [3000, 6000]
        plan = rm.plan_level(world_dir, spec, level)
        finest = plan["steps"][-1]
        land = np.asarray(rg.level_fields(world_dir, rid, level, ["land"], step=finest.step,
                                          plan=plan)["land"], dtype=bool)
        sheet = rd.load(rd.region_path(world_dir, rid), spec["drawing"]["digest"])
        f = finest.frame
        u, _ = rd.sheet_of(f.x_min_km + (np.arange(f.w) + 0.5) * f.cell_km, 0.0,
                           sheet["width_km"], sheet["height_km"])
        _, v = rd.sheet_of(0.0, f.y_max_km - (np.arange(f.h) + 0.5) * f.cell_km,
                           sheet["width_km"], sheet["height_km"])
        row, col = np.floor(v * 3000).astype(int), np.floor(u * 6000).astype(int)
        inside = np.ix_((row >= 0) & (row < 3000), (col >= 0) & (col < 6000))
        want = drawn[np.ix_(row[(row >= 0) & (row < 3000)], col[(col >= 0) & (col < 6000)])]
        small = sheet["land"]
        coarse = small[np.ix_(row[(row >= 0) & (row < 3000)] * small.shape[0] // 3000,
                              col[(col >= 0) & (col < 6000)] * small.shape[1] // 6000)]
        assert (land[inside] != want).mean() < 0.5 * (coarse != want).mean()
    finally:
        from world.manager import rebuild_index
        for path in worlds.iterdir():
            if path.is_dir() and path.name not in before:
                shutil.rmtree(path, ignore_errors=True)
        rebuild_index()
