"""Rivers drawn on a built world with the Sculptor's River line tool.

A tester (14 October): "let me edit the rivers directly: move a course, add a
tributary, keep a line." The water solve honours a line laid on the world
(world/river_inclusion.py); this is the tool that lays one.

On a Sketch world: a line drawn across a catchment divide is checked against
the saved basins before it is staged and the tool says plainly that water
cannot climb over the divide; the author keeps drawing instead. A tributary
drawn down to a river inside one basin, with Keep its valley, is staged with
its valley keep, applied by a rebuild, and comes back with what the rebuild
made of it in plain words. Then a point of it is dragged somewhere else and
the line is deleted, its valley keep with it.

Moving a course: a line that leaves a river and rejoins it is offered
Replace the old course, shows the stretch that goes dry dashed, and after a
rebuild says what became of it; edited without the choice, the old course
comes back.
"""
from e2e.browser_helpers import wait_for_saved as _wait_for
import json
import time
from pathlib import Path

import numpy as np
import pytest

from test_sculpt_protection_flow import raise_sculptor

pytestmark = pytest.mark.e2e

WORLD_ID = "world_river_lines_journey"
OUTCOME_WORDS = ("Kept as a river all along it", "A river runs all along it",
                 "Partly dry:", "Dry: no river runs along it")


def _build_world():
    import dataclasses
    from e2e.prebuilt import build_world
    from world.generation_quality import enforce_studio_quality
    from world.manager import rebuild_index
    from world.manifest import ensure_manifest, read_json, record_revision
    from world.paths import worlds_root
    from world.presets import get_preset_config

    world_dir = Path(worlds_root()) / WORLD_ID
    if not (world_dir / "world_data.npz").exists():
        cfg, _ = enforce_studio_quality(get_preset_config("balanced"), tier="sketch")
        cfg = dataclasses.replace(cfg, seed=31, out_dir=str(world_dir))
        build_world(cfg, atlas_enabled=False, prepare_deferred_atlas=False)
        ensure_manifest(str(world_dir), world_id=WORLD_ID, seed=31,
                        name="River Lines Journey", project_status="completed")
        record_revision(str(world_dir), kind="generate", label="Sketch",
                        resolved_config=read_json(str(world_dir / "world_config.json"), {}))
    rebuild_index()
    return world_dir


def _descends(elevation, land, under):
    """Every step of the line falls or holds on the saved ground, so the
    water can follow all of it (world/river_inclusion.BLOCKED: a step onto
    higher ground leaves the water on its own course). Channels swing on
    even ground (world/channel_wander.py), so the line picked off a river
    can start up a valley side; such a line is a different journey."""
    z = np.asarray(elevation, dtype=float).ravel()[under[land.ravel()[under]]]
    return bool(np.all(np.diff(z) <= 0.0))


def _centre(cell, width, height):
    row, col = divmod(int(cell), width)
    return {"lat": 90.0 - (row + 0.5) * 180.0 / height,
            "lon": -180.0 + (col + 0.5) * 360.0 / width}


def _screen(page, lat, lon):
    point = page.evaluate("""([lat, lon]) => {
      const img = document.getElementById('active-map-img');
      const rect = AtlasMapGeometry.geoRectForImage(img, AtlasEditorBridge.currentGeoFrame());
      return AtlasMapGeometry.latLonToPoint(rect, lat, lon);
    }""", [lat, lon])
    return point["x"], point["y"]


def _visible_land(page, land):
    height, width = land.shape
    # Every land cell's centre on screen, where the sheet is there to click
    # (not a panel), in one reading of the page.
    cells = np.flatnonzero(land.ravel())
    shown = page.evaluate("""places => {
      const img = document.getElementById('active-map-img');
      const rect = AtlasMapGeometry.geoRectForImage(img, AtlasEditorBridge.currentGeoFrame());
      const map = document.getElementById('map-container');
      return places.map(([lat, lon]) => {
        const at = AtlasMapGeometry.latLonToPoint(rect, lat, lon);
        if (!at) return null;
        const el = document.elementFromPoint(at.x, at.y);
        const sheet = Boolean(el) && (el === img || (Boolean(el.closest?.('svg')) && map.contains(el)));
        return sheet ? [at.x, at.y] : null;
      });
    }""", [[place["lat"], place["lon"]]
           for place in (_centre(cell, width, height) for cell in cells)])
    return {int(cell): at for cell, at in zip(cells, shown) if at}


def _lines(world_dir, page):
    """A line across a divide, and a tributary inside one basin that ends on
    a river, both on the open sheet; the route's own check confirms both."""
    from world.catchments import path_basins
    from world.river_inclusion import line_cells
    from world.river_lines import check_line
    with np.load(world_dir / "world_data.npz") as saved:
        basin = np.asarray(saved["drainage_basin_id"], dtype=np.int64)
        land = np.asarray(saved["land"], dtype=bool)
        river = np.asarray(saved["is_river"], dtype=bool)
        elevation = np.asarray(saved["elevation"], dtype=float)
    height, width = land.shape
    graph = json.loads((world_dir / "hydrology_graph.json").read_text())
    large = {row["id"] for row in graph["drainage_basins"][:16]}
    screen = _visible_land(page, land)

    def visible(*line):
        # On the open sheet, and far enough apart on screen that a click is
        # never taken for the point before it.
        points = [screen.get(int(cell)) for cell in line]
        return all(points) and all(
            ((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2) ** 0.5 >= 20
            for a, b in zip(points, points[1:]))

    def route(*line):
        places = [_centre(cell, width, height) for cell in line]
        points = [[place["lon"], place["lat"]] for place in places]
        under = line_cells({"points": points}, width, height)
        return places, points, under, path_basins(basin, under[land.ravel()[under]])

    crossing = None
    for row in range(height // 5, height * 4 // 5, 2):
        for col in range(0, width - 8, 3):
            a, b = row * width + col, row * width + col + 8
            if not (basin.flat[a] in large and basin.flat[b] in large
                    and basin.flat[a] != basin.flat[b] and visible(a, b)):
                continue
            places, points, under, basins = route(a, b)
            # Between two named basins, so the warning names where it starts.
            if (land.ravel()[under].all() and basins["crossings"] and all(
                    row["name"] for row in check_line(str(world_dir), points)["basins"])):
                crossing = (places, points)
                break
        if crossing:
            break
    tributary = None
    for mouth in np.flatnonzero(river.ravel() & land.ravel()):
        if basin.flat[mouth] not in large:
            continue
        row, col = divmod(int(mouth), width)
        for dr, dc in ((-10, 0), (10, 0), (0, -10), (0, 10), (-8, -8), (8, 8), (-8, 8), (8, -8)):
            if not (0 <= row + dr < height):
                continue
            source = (row + dr) * width + (col + dc) % width
            middle = (row + dr // 2) * width + (col + dc // 2) % width
            if (not land.flat[source] or river.flat[source]
                    or elevation.flat[source] <= elevation.flat[mouth]
                    or not visible(source, middle, mouth)):
                continue
            places, points, under, basins = route(source, middle, mouth)
            if (land.ravel()[under].all() and basins["basins"] == [int(basin.flat[mouth])]
                    and _descends(elevation, land, under)):
                tributary = (places, points)
                break
        if tributary:
            break
    assert crossing and tributary, (crossing, tributary)
    # What the tool will be told about each, from the route itself.
    assert check_line(str(world_dir), crossing[1])["crosses_divide"] is True
    assert check_line(str(world_dir), tributary[1])["crosses_divide"] is False
    return crossing[0], tributary[0]


def _click(page, places):
    for place in places:
        x, y = _screen(page, place["lat"], place["lon"])
        page.mouse.click(x, y)




@pytest.mark.viewports('desktop', reason='a real rebuild is the point; the controls are covered elsewhere')
def test_a_river_line_is_checked_staged_built_edited_and_deleted(atlas_page):
    page = atlas_page.page
    world_dir = _build_world()
    atlas_page.reload()
    page.get_by_role("button", name="Open River Lines Journey", exact=True).click()
    # A new world's first opening fills its panels from scratch.
    page.locator("#tab-studio.active").wait_for(state="visible", timeout=240_000)
    page.wait_for_function(
        "document.getElementById('active-world-title')?.textContent?.includes('River Lines Journey')")
    atlas_page.wait_for_map_ready()

    # The tool sits beside the Road tool, named for what it does.
    raise_sculptor(page)
    tool = page.get_by_role("button", name="River line", exact=True)
    assert tool.get_attribute("data-tool") == "river-line"
    page.get_by_label("Sculpt tool", exact=True).select_option("river-line")
    control = page.locator("#editor-river-line-control")
    control.wait_for(state="visible")
    assert page.locator("#sculpt-tool-name").inner_text() == "Draw a river line"
    assert control.get_by_label("Keep its valley").count() == 1
    page.locator("#btn-minimize-sculptor").click()
    crossing, tributary = _lines(world_dir, page)

    # 1. Across a divide: the saved basins are read before anything is
    #    staged, and the author is told plainly and may adjust instead.
    _click(page, crossing)
    page.wait_for_function("""() => window.mapEditor.gesture?.check?.crosses_divide""")
    page.keyboard.press("Enter")
    dialog = page.locator("#text-input-modal:not(.hidden)")
    dialog.wait_for(state="visible")
    assert page.locator("#text-input-title").inner_text() == "This line crosses a divide"
    warning = page.locator("#text-input-description").inner_text()
    assert "This line crosses from the " in warning
    assert "water can't flow uphill over the divide, so part of it may stay dry" in warning
    page.locator("#text-input-modal .text-input-foot [data-cancel-text-input]").click()
    dialog.wait_for(state="hidden")
    # Adjusting keeps the line being drawn; Escape lets it go.
    assert page.evaluate("() => window.mapEditor.gesture?.points?.length") == 2
    assert page.evaluate("() => window.mapEditor.pendingEdits.feature_removals.length") == 0
    page.locator("#sculpt-map-overlay .sculpt-river-divide").first.wait_for(state="attached")
    page.keyboard.press("Escape")
    assert page.evaluate("() => window.mapEditor.gesture") is None

    # 2. A tributary inside one basin, named and with its valley kept: no
    #    warning, staged with its valley keep, drawn on the map.
    page.locator("#btn-minimize-sculptor").click()
    page.locator("#editor-river-line-name").fill("Sallow Brook")
    page.locator("#editor-river-line-keep").check()
    page.locator("#btn-minimize-sculptor").click()
    _click(page, tributary)
    page.keyboard.press("Enter")
    page.wait_for_function("""() => window.mapEditor.pendingEdits.feature_removals
      .some(row => row.feature_type === 'river' && row.action === 'draw')""")
    assert page.locator("#text-input-modal:not(.hidden)").count() == 0
    staged = page.evaluate("""() => ({
      line: window.mapEditor.pendingEdits.feature_removals[0],
      keeps: window.mapEditor.pendingEdits.elevation_nudges})""")
    line = staged["line"]
    assert (line["domain"], line["action"], line["feature_type"]) == ("hydrology", "draw", "river")
    assert line["name"] == "Sallow Brook" and len(line["points"]) == 3
    assert [keep["source_line_id"] for keep in staged["keeps"]] == [line["id"]]
    assert staged["keeps"][0]["mode"] == "protect" and staged["keeps"][0]["footprint"]
    page.locator("#sculpt-map-overlay .sculpt-river-line").first.wait_for(state="attached")
    page.locator("#btn-minimize-sculptor").click()
    item = page.locator(f'#editor-river-line-list [data-river-line="{line["id"]}"]')
    item.filter(has_text="Waiting to be applied.").wait_for()
    assert "Draw Sallow Brook" in page.locator("#sculpt-pending-list").inner_text()

    # 3. Applied: the rebuild honours it and says what became of it.
    page.locator("#btn-apply-resimulate").click()
    page.locator("#text-input-modal:not(.hidden)").wait_for(state="visible", timeout=180_000)
    assert page.locator("#text-input-eyebrow").inner_text() == "Rebuild review"
    page.locator("#text-input-submit").click()

    def reported():
        summary = json.loads((world_dir / "world_summary.json").read_text())
        return [row for row in summary["feature_edits"]["hydrology"] if row.get("id") == line["id"]]

    _wait_for(reported, "the river line's report")
    page.wait_for_function(
        "() => typeof state !== 'undefined' && !state.isGenerating", timeout=600_000)
    view = page.locator("#btn-view-generated-world")
    if view.is_visible():
        view.click()
    saved = json.loads((world_dir / "overrides.json").read_text())
    assert [row["id"] for row in saved["feature_removals"]
            if row.get("feature_type") == "river"] == [line["id"]]
    assert [row["source_line_id"] for row in saved["elevation_nudges"]] == [line["id"]]
    raise_sculptor(page)
    page.get_by_label("Sculpt tool", exact=True).select_option("river-line")
    page.wait_for_function(f"""() => window.mapEditor.riverLineOutcomes?.has({json.dumps(line['id'])})""",
                           timeout=60_000)
    state_text = item.locator(".river-line-state").inner_text()
    assert state_text.startswith(OUTCOME_WORDS), state_text
    assert "Its valley keeps its saved heights." in state_text
    row = reported()[0]
    assert item.get_attribute("data-outcome") in {"river", "partial", "dry"}
    if row.get("mouth") and row.get("river_cells"):
        assert "at its mouth" in state_text

    # 4. Edit a point: the first one is dragged to the middle of the line;
    #    the applied line changes in place and keeps its identity.
    item.get_by_role("button", name="Edit the points of Sallow Brook").click()
    page.wait_for_function("() => window.mapEditor.gesture?.replaces")
    page.locator("#btn-minimize-sculptor").click()
    start = _screen(page, tributary[0]["lat"], tributary[0]["lon"])
    end = _screen(page, (tributary[0]["lat"] + tributary[1]["lat"]) / 2,
                  (tributary[0]["lon"] + tributary[1]["lon"]) / 2)
    page.mouse.move(*start)
    page.mouse.down()
    page.mouse.move(start[0] + (end[0] - start[0]) / 2, start[1] + (end[1] - start[1]) / 2, steps=4)
    page.mouse.move(*end, steps=4)
    page.mouse.up()
    page.keyboard.press("Enter")
    page.wait_for_function("() => !window.mapEditor.gesture")
    edited = page.evaluate(f"""() => window.mapEditor.appliedEdits
      .find(row => row.id === {json.dumps(line['id'])})""")
    assert len(edited["points"]) == 3
    assert edited["points"][1:] == line["points"][1:]
    assert edited["points"][0] != line["points"][0]
    page.locator("#btn-minimize-sculptor").click()
    item.filter(has_text="Changed: the next rebuild applies it.").wait_for()

    # 5. Delete: the line and its valley keep leave the edits Apply sends.
    item.get_by_role("button", name="Delete Sallow Brook").click()
    item.wait_for(state="detached")
    sent = page.evaluate("""() => AtlasSculptPreview.replacementOverrides(
      window.mapEditor.appliedOverrideTemplate, window.mapEditor.appliedEdits,
      window.mapEditor.pendingEdits)""")
    assert not [row for row in sent["feature_removals"] if row.get("feature_type") == "river"]
    assert not [row for row in sent["elevation_nudges"] if row.get("source_line_id")]
    page.locator("#editor-river-line-empty").wait_for(state="visible")


def _course_move(world_dir, page):
    """A line that leaves a large river and rejoins it further down, bowed
    four cells off the old course, with its three points on the open sheet;
    the route's own check offers the old course and finds no divide."""
    from world.river_inclusion import line_cells
    from world.river_lines import _course_steps, check_line
    with np.load(world_dir / "world_data.npz") as saved:
        land = np.asarray(saved["land"], dtype=bool)
        elevation = np.asarray(saved["elevation"], dtype=float)
    height, width = land.shape
    graph = json.loads((world_dir / "hydrology_graph.json").read_text())
    steps = _course_steps(graph)[0]
    courses = []
    for row in graph["main_rivers"][:30]:
        path, cell = [], int(row["head"])
        while cell is not None and cell not in path:
            path.append(cell)
            cell = steps.get(cell)
        courses.append(path)
    near = {cell + dr * width + dc for path in courses for cell in path
            for dr in range(-4, 5) for dc in range(-4, 5)}
    cells = sorted(cell for cell in near if 0 <= cell < land.size)
    shown = page.evaluate("""places => {
      const img = document.getElementById('active-map-img');
      const rect = AtlasMapGeometry.geoRectForImage(img, AtlasEditorBridge.currentGeoFrame());
      const map = document.getElementById('map-container');
      return places.map(([lat, lon]) => {
        const at = AtlasMapGeometry.latLonToPoint(rect, lat, lon);
        if (!at) return null;
        const el = document.elementFromPoint(at.x, at.y);
        const sheet = Boolean(el) && (el === img || (Boolean(el.closest?.('svg')) && map.contains(el)));
        return sheet ? [at.x, at.y] : null;
      });
    }""", [[place["lat"], place["lon"]] for place in (_centre(cell, width, height) for cell in cells)])
    screen = {cell: at for cell, at in zip(cells, shown) if at}
    for path in courses:
        for start in range(0, len(path) - 16):
            leave, middle, meet = path[start], path[start + 8], path[start + 16]
            (r0, c0), (r1, c1) = divmod(leave, width), divmod(meet, width)
            for side in (1, -1):
                row = divmod(middle, width)[0] + side * 4 * int(np.sign(c1 - c0))
                col = divmod(middle, width)[1] - side * 4 * int(np.sign(r1 - r0))
                if not 0 <= row < height:
                    continue
                bow = row * width + col % width
                line = (leave, bow, meet)
                points = [screen.get(cell) for cell in line]
                # Three clicks 14 px apart stay three distinct points (the
                # 12 px snap closes polygons, not river lines).
                if not (land.flat[bow] and all(points) and all(
                        ((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2) ** 0.5 >= 14
                        for a, b in zip(points, points[1:]))):
                    continue
                places = [_centre(cell, width, height) for cell in line]
                points = [[p["lon"], p["lat"]] for p in places]
                if not _descends(elevation, land, line_cells({"points": points}, width, height)):
                    continue
                check = check_line(str(world_dir), points)
                course = check.get("course")
                if course and course["ends"] == "rejoins" and not check["crosses_divide"]:
                    return places, course
    raise AssertionError("no course to move on the open sheet")


@pytest.mark.viewports('desktop', reason='a real rebuild is the point; the controls are covered elsewhere')
def test_a_river_line_replaces_the_old_course_and_gives_it_back(atlas_page):
    page = atlas_page.page
    world_dir = _build_world()
    atlas_page.reload()
    page.get_by_role("button", name="Open River Lines Journey", exact=True).click()
    page.locator("#tab-studio.active").wait_for(state="visible", timeout=240_000)
    page.wait_for_function(
        "document.getElementById('active-world-title')?.textContent?.includes('River Lines Journey')")
    raise_sculptor(page)
    page.get_by_label("Sculpt tool", exact=True).select_option("river-line")
    page.locator("#editor-river-line-control").wait_for(state="visible")
    offer = page.locator("#editor-river-line-replace-label")
    # Offered only for a line that leaves a river and rejoins it.
    assert offer.is_hidden()
    page.locator("#btn-minimize-sculptor").click()
    # Delta V15's rain and erosion (epochs 113-119) cut seed 11's valleys so
    # deep that no line bowed off a river runs downhill all the way; seed 24
    # had two such courses until 1.2's relief (epochs 228-241) left none, and
    # of seeds 25-31 at Sketch seed 31 has the most (8 on 4 rivers; 29 has 2,
    # the rest none). The Planet card is closed so that nothing floats
    # over the sheet the journey draws on.
    page.get_by_role("button", name="Close planet", exact=True).click()
    page.locator("#world-planet").wait_for(state="hidden")
    atlas_page.wait_for_map_ready()
    places, course = _course_move(world_dir, page)

    # 1. Drawn: the saved world says which stretch it would replace; ticked,
    #    that stretch is drawn dashed and the line is staged with it.
    _click(page, places)
    page.wait_for_function("() => window.mapEditor.gesture?.check?.course")
    page.locator("#btn-minimize-sculptor").click()
    offer.wait_for(state="visible")
    hint = page.locator("#editor-river-line-hint")
    assert "rejoins it" in hint.inner_text()
    assert "Tick Replace the old course" in hint.inner_text()
    assert page.locator("#sculpt-map-overlay .sculpt-river-old-course").count() == 0
    page.get_by_label("Replace the old course", exact=True).check()
    assert "The dashed stretch goes dry on the next rebuild." in hint.inner_text()
    page.locator("#sculpt-map-overlay .sculpt-river-old-course").first.wait_for(state="attached")
    page.locator("#btn-minimize-sculptor").click()
    page.keyboard.press("Enter")
    page.wait_for_function("""() => window.mapEditor.pendingEdits.feature_removals
      .some(row => row.feature_type === 'river' && row.replaces)""")
    line = page.evaluate("""() => window.mapEditor.pendingEdits.feature_removals
      .find(row => row.feature_type === 'river' && row.replaces)""")
    assert line["replaces"]["points"] == course["points"]
    assert line["replaces"]["ends"] == "rejoins"
    # The choice belongs to that line, not to the next one drawn.
    page.locator("#btn-minimize-sculptor").click()
    assert not page.get_by_label("Replace the old course", exact=True).is_checked()
    item = page.locator(f'#editor-river-line-list [data-river-line="{line["id"]}"]')
    item.filter(has_text="It replaces the old course of").wait_for()

    # 2. Applied: the rebuild says what became of the old course.
    page.locator("#btn-apply-resimulate").click()
    page.locator("#text-input-modal:not(.hidden)").wait_for(state="visible", timeout=180_000)
    page.locator("#text-input-submit").click()

    def reported():
        summary = json.loads((world_dir / "world_summary.json").read_text())
        return [row for row in summary["feature_edits"]["hydrology"]
                if row.get("id") == line["id"] and "replaced" in row]

    _wait_for(reported, "the replaced course's report")
    page.wait_for_function(
        "() => typeof state !== 'undefined' && !state.isGenerating", timeout=600_000)
    view = page.locator("#btn-view-generated-world")
    if view.is_visible():
        view.click()
    replaced = reported()[0]["replaced"]
    assert replaced["status"] in {"dry", "partial", "kept"} and replaced["cells"] > 0
    raise_sculptor(page)
    page.get_by_label("Sculpt tool", exact=True).select_option("river-line")
    page.wait_for_function(f"""() => window.mapEditor.riverLineOutcomes?.has({json.dumps(line['id'])})""",
                           timeout=60_000)
    assert "Its old course " in item.locator(".river-line-state").inner_text()

    # 3. Edited without the choice: the line keeps its identity and the old
    #    course comes back on the next rebuild.
    item.get_by_role("button", name=f"Edit the points of {line['feature_name']}").click()
    page.wait_for_function("() => window.mapEditor.gesture?.replaces")
    replace = page.get_by_label("Replace the old course", exact=True)
    assert replace.is_checked()
    # On the rebuilt world the river runs along the line, so the check reads
    # no course to replace; ticked, the line keeps the one it was saved with.
    page.wait_for_function("() => window.mapEditor.gesture?.check")
    assert page.evaluate("""() => window.mapEditor.riverLineReplacement(
      window.mapEditor.gesture.check)?.points""") == line["replaces"]["points"]
    replace.uncheck()
    page.locator("#btn-minimize-sculptor").click()
    page.keyboard.press("Enter")
    page.wait_for_function("() => !window.mapEditor.gesture")
    edited = page.evaluate(f"""() => window.mapEditor.appliedEdits
      .find(row => row.id === {json.dumps(line['id'])})""")
    assert edited["points"] == line["points"] and "replaces" not in edited
    assert edited["feature_name"] == line["feature_name"]
    page.locator("#btn-minimize-sculptor").click()
    item.filter(has_text="Changed: the next rebuild applies it.").wait_for()
    assert "old course" not in item.locator(".river-line-state").inner_text()

    # 4. Deleted: nothing of it goes to the next rebuild.
    item.get_by_role("button", name=f"Delete {line['feature_name']}").click()
    item.wait_for(state="detached")
    sent = page.evaluate("""() => AtlasSculptPreview.replacementOverrides(
      window.mapEditor.appliedOverrideTemplate, window.mapEditor.appliedEdits,
      window.mapEditor.pendingEdits)""")
    assert not [row for row in sent["feature_removals"] if row.get("id") == line["id"]]


def _branch(world_dir, page):
    """A tributary of a large river, at least four cells long, whose middle
    cell is on the open sheet; the route's own check finds it a branch."""
    from world.river_branches import check_removal, read
    with np.load(world_dir / "world_data.npz") as saved:
        river = np.asarray(saved["is_river"], dtype=bool).reshape(-1)
        down = np.asarray(saved["channel_receiver"]).reshape(-1)
        flow = np.asarray(saved["discharge_mean_m3s"], dtype=float).reshape(-1)
        height, width = np.asarray(saved["land"]).shape
    cells = np.flatnonzero(river)
    shown = page.evaluate("""places => {
      const img = document.getElementById('active-map-img');
      const rect = AtlasMapGeometry.geoRectForImage(img, AtlasEditorBridge.currentGeoFrame());
      const map = document.getElementById('map-container');
      return places.map(([lat, lon]) => {
        const at = AtlasMapGeometry.latLonToPoint(rect, lat, lon);
        if (!at) return null;
        const el = document.elementFromPoint(at.x, at.y);
        return Boolean(el) && (el === img || (Boolean(el.closest?.('svg')) && map.contains(el)));
      });
    }""", [[place["lat"], place["lon"]] for place in (_centre(cell, width, height) for cell in cells)])
    for cell, visible in zip(cells, shown):
        if not visible:
            continue
        branch = read(river, down, flow, int(cell))
        if "reason" in branch or branch["cells"].size < 4 or int(cell) != branch["root"]:
            continue
        place = _centre(cell, width, height)
        check = check_removal(str(world_dir), place["lon"], place["lat"])
        if check["found"] and check["cells"] == branch["cells"].size:
            return place, check
    raise AssertionError("no branch to take away on the open sheet")


@pytest.mark.viewports('desktop', reason='a real rebuild is the point; the controls are covered elsewhere')
def test_a_branch_is_added_and_another_taken_away(atlas_page):
    page = atlas_page.page
    world_dir = _build_world()
    atlas_page.reload()
    page.get_by_role("button", name="Open River Lines Journey", exact=True).click()
    page.locator("#tab-studio.active").wait_for(state="visible", timeout=240_000)
    page.wait_for_function(
        "document.getElementById('active-world-title')?.textContent?.includes('River Lines Journey')")
    atlas_page.wait_for_map_ready()
    raise_sculptor(page)
    page.get_by_label("Sculpt tool", exact=True).select_option("river-line")
    page.locator("#editor-river-line-control").wait_for(state="visible")
    action = page.get_by_label("Action", exact=True)
    assert action.input_value() == "line"
    page.locator("#btn-minimize-sculptor").click()
    _crossing, tributary = _lines(world_dir, page)
    place, check = _branch(world_dir, page)

    # 1. Take a branch away: one click on it, staged with its channels dashed.
    page.locator("#btn-minimize-sculptor").click()
    action.select_option("remove-branch")
    hint = page.locator("#editor-river-line-hint")
    assert hint.inner_text().startswith("Click a tributary to take it away.")
    assert page.locator("#editor-river-line-name").is_hidden()
    page.locator("#btn-minimize-sculptor").click()
    _click(page, [place])
    page.wait_for_function("""() => window.mapEditor.pendingEdits.feature_removals
      .some(row => row.action === 'remove_branch')""")
    removal = page.evaluate("""() => window.mapEditor.pendingEdits.feature_removals
      .find(row => row.action === 'remove_branch')""")
    assert (removal["domain"], removal["feature_type"]) == ("hydrology", "river")
    assert removal["paths"] == check["paths"] and removal["feature_name"].startswith("Branch of ")
    page.locator("#sculpt-map-overlay .sculpt-river-old-course").first.wait_for(state="attached")
    page.locator("#btn-minimize-sculptor").click()
    gone = page.locator(f'#editor-river-line-list [data-river-line="{removal["id"]}"]')
    gone.filter(has_text="Waiting to be applied: takes this branch").wait_for()
    assert gone.get_by_role("button", name=f"Delete {removal['feature_name']}").count() == 1
    assert gone.get_by_role("button", name=f"Edit the points of {removal['feature_name']}").count() == 0

    # 2. Add a branch: drawn down to a river, it is staged as a line that
    #    says which river it joins, its end on the river's own cell.
    action.select_option("add-branch")
    page.locator("#btn-minimize-sculptor").click()
    _click(page, tributary)
    page.keyboard.press("Enter")
    page.wait_for_function("""() => window.mapEditor.pendingEdits.feature_removals
      .some(row => row.action === 'draw' && row.branch)""")
    branch = page.evaluate("""() => window.mapEditor.pendingEdits.feature_removals
      .find(row => row.action === 'draw' && row.branch)""")
    end = tributary[-1]
    assert branch["points"][-1] == [round(end["lon"], 4), round(end["lat"], 4)]
    assert branch["branch"]["joins"] == {"lon": round(end["lon"], 4), "lat": round(end["lat"], 4)}
    assert branch["feature_name"].startswith("Branch of ")

    # 3. Applied: the rebuild takes the branch away and holds the new one.
    page.locator("#btn-minimize-sculptor").click()
    page.locator("#btn-apply-resimulate").click()
    page.locator("#text-input-modal:not(.hidden)").wait_for(state="visible", timeout=180_000)
    page.locator("#text-input-submit").click()

    def reported():
        summary = json.loads((world_dir / "world_summary.json").read_text())
        rows = {row.get("id"): row for row in summary["feature_edits"]["hydrology"]}
        return rows if removal["id"] in rows and branch["id"] in rows else None

    _wait_for(reported, "the branches' report")
    page.wait_for_function(
        "() => typeof state !== 'undefined' && !state.isGenerating", timeout=600_000)
    view = page.locator("#btn-view-generated-world")
    if view.is_visible():
        view.click()
    rows = reported()
    assert rows[removal["id"]]["status"] == "applied" and rows[removal["id"]]["affected_cells"] >= 4
    assert rows[branch["id"]]["affected_cells"] > 0
    with np.load(world_dir / "world_data.npz") as saved:
        river = np.asarray(saved["is_river"], dtype=bool)
        height, width = river.shape
    row = int((90.0 - place["lat"]) / 180.0 * height)
    col = int((place["lon"] + 180.0) / 360.0 * width)
    assert not river[row, col]
    raise_sculptor(page)
    page.get_by_label("Sculpt tool", exact=True).select_option("river-line")
    page.wait_for_function(f"""() => window.mapEditor.riverLineOutcomes?.has({json.dumps(removal['id'])})""",
                           timeout=60_000)
    assert gone.locator(".river-line-state").inner_text().startswith("Taken away: ")
    assert gone.get_attribute("data-outcome") == "removed"

    # 4. Deleted: the branch comes back on the next rebuild.
    gone.get_by_role("button", name=f"Delete {removal['feature_name']}").click()
    gone.wait_for(state="detached")
    sent = page.evaluate("""() => AtlasSculptPreview.replacementOverrides(
      window.mapEditor.appliedOverrideTemplate, window.mapEditor.appliedEdits,
      window.mapEditor.pendingEdits)""")
    assert not [row for row in sent["feature_removals"] if row.get("id") == removal["id"]]


def _click_sources(folder, page):
    """Two visible sources: a choice of mouths, and an inflow to the second course."""
    from world.river_inclusion import line_cells
    from world.river_suggestions import suggest
    with np.load(folder / "world_data.npz") as saved:
        land = saved["land"].astype(bool)
        a, b, down = (saved[key].ravel() for key in ("flow_receiver_a", "flow_receiver_b", "channel_receiver"))
        head = saved["hydrology_routing_elevation_m"].ravel()
    h, w = land.shape
    visible = _visible_land(page, land)
    for cell in np.flatnonzero((a >= 0) & (b >= 0) & (a != b)):
        if cell not in visible:
            continue
        source = _centre(cell, w, h)
        options = suggest(folder, [source["lon"], source["lat"]], 75)["routes"]
        if len(options) < 2 or len(options[1]["points"]) < 4:
            continue
        parent = line_cells(options[1], w, h)
        into = np.isin(down, parent[:-1]) & ~np.isin(np.arange(head.size), parent)
        for side in np.flatnonzero(into & (head > head[down])):
            if side in visible:
                branch = _centre(side, w, h)
                if suggest(folder, [branch["lon"], branch["lat"]], 75, options[1]["points"])["routes"]:
                    return source, options[1]["points"], branch
    raise AssertionError("no visible downhill fork and tributary")


@pytest.mark.viewports('desktop', reason='click routes are checked against a real saved water solve')
def test_click_routes_join_before_apply_and_survive_a_rebuild(atlas_page):
    page = atlas_page.page
    folder = _build_world()
    atlas_page.reload()
    page.get_by_role("button", name="Open River Lines Journey", exact=True).click()
    page.wait_for_function("document.getElementById('active-world-title')?.textContent?.includes('River Lines Journey')")
    atlas_page.wait_for_map_ready()
    raise_sculptor(page)
    page.get_by_label("Sculpt tool", exact=True).select_option("river-line")
    action = page.get_by_label("Action", exact=True)
    action.select_option("suggest")
    page.locator("#editor-river-line-name").fill("Alder")
    page.locator("#river-meander").fill("75")
    page.locator("#river-valley-width").fill("180")
    page.locator("#river-cut-depth").fill("35")
    page.evaluate("() => atlasAppSettings.set({appearance: {units: 'imperial'}})")
    assert "mi" in page.locator("#river-valley-width-value").inner_text()
    assert "ft" in page.locator("#river-cut-depth-value").inner_text()
    page.locator("#btn-minimize-sculptor").click()
    source, expected, side = _click_sources(folder, page)
    _click(page, [source])
    page.wait_for_function("window.mapEditor.gesture?.routes?.length >= 2")
    page.locator("#btn-minimize-sculptor").click()
    page.locator("#river-route-options").select_option("1")
    page.locator("#sculpt-map-overlay .sculpt-river-line.is-prospective").first.wait_for(state="attached")
    page.locator("#river-route-stage").click()
    rows = "window.mapEditor.pendingEdits.feature_removals"
    page.wait_for_function(f"{rows}.length === 1")
    parent = page.evaluate(rows)[0]
    assert parent["points"] == expected
    assert (parent["action"], parent["feature_type"], parent["domain"]) == ("draw", "river", "hydrology")
    assert (parent["valley_width_km"], parent["cut_depth_m"]) == (180, 35)

    action.select_option("suggest-branch")
    page.locator("#river-route-parent").select_option(parent["id"])
    page.locator("#btn-minimize-sculptor").click()
    _click(page, [side])
    page.wait_for_function("window.mapEditor.gesture?.routes?.length > 0")
    page.keyboard.press("Enter")
    page.wait_for_function(f"{rows}.length === 2")
    branch = page.evaluate(rows)[1]
    assert branch["branch"]["river"] == "Alder" and branch["branch"]["parent_id"] == parent["id"]
    assert branch["points"][-1] == [branch["branch"]["joins"][k] for k in ("lon", "lat")]
    page.keyboard.press("Control+z")
    page.wait_for_function(f"{rows}.length === 1")
    page.keyboard.press("Control+Shift+z")
    page.wait_for_function(f"{rows}.length === 2")

    page.locator("#btn-minimize-sculptor").click()
    page.locator("#btn-apply-resimulate").click()
    page.locator("#text-input-modal:not(.hidden)").wait_for(state="visible", timeout=180_000)
    page.locator("#text-input-submit").click()

    def results():
        summary = json.loads((folder / "world_summary.json").read_text())
        return {r["id"]: r for r in summary.get("feature_edits", {}).get("hydrology", [])}
    _wait_for(lambda: {parent["id"], branch["id"]} <= results().keys(), "both clicked river lines")
    page.wait_for_function("!state.isGenerating", timeout=600_000)
    assert all(results()[r["id"]]["affected_cells"] > 0 for r in (parent, branch))
    stored = json.loads((folder / "overrides.json").read_text())["feature_removals"]
    for row in (parent, branch):
        saved = next(r for r in stored if r["id"] == row["id"])
        assert saved["points"] == row["points"] and saved["cut_depth_m"] == 35
