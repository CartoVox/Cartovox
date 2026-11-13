"""Overwrite: an island drawn over a coast replaces it in one step.

A tester: "right now im having to do shit in 2 steps to replace land. i have
to like, sculpt it away then draw more land on top." The Overwrite box shows
for the land-making tools only; an island drawn with it over a coast is its
own shape inside the outline, and the old land beside the outline goes under
the sea (world/crisp_coasts.py), on the live map at once. A drawn polygon is
built to its exact shape unless the author says otherwise.
"""
import pytest

from test_built_island_flow import _hide_controls, _on_map, _show_controls
from test_sculpt_protection_flow import raise_sculptor

pytestmark = pytest.mark.e2e


@pytest.mark.viewports('desktop', reason='one drawn island; the Sculptor layout is covered elsewhere')
def test_an_island_drawn_with_overwrite_replaces_the_coast(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    raise_sculptor(page)
    tool = page.get_by_label("Sculpt tool", exact=True)
    overwrite = page.locator('[data-sculpt-control="overwrite"]')

    # Shown for the tools that make land, not for the others.
    tool.select_option("paint-land")
    overwrite.wait_for(state="visible")
    tool.select_option("raise")
    overwrite.wait_for(state="hidden")
    tool.select_option("land")
    overwrite.wait_for(state="visible")
    page.wait_for_function("window.mapEditor.live?.ready === true", timeout=120_000)

    # A drawn polygon starts with Exact shape ticked.
    page.locator("#editor-island-shape").select_option("sided")
    assert page.locator("#editor-island-crisp").is_checked()
    page.locator("#editor-overwrite").check()

    _hide_controls(page)
    # A coast on screen: saved land with sea a cell to its west.
    spot = page.evaluate("""() => {
      const live = window.mapEditor.live;
      const { w, h } = live.grid;
      const saved = live.saved;
      const img = document.getElementById('active-map-img');
      const rect = AtlasMapGeometry.geoRectForImage(img, AtlasEditorBridge.currentGeoFrame());
      const stage = document.getElementById('map-container').getBoundingClientRect();
      let best = null;
      for (let r = Math.floor(h * 0.25); r < h * 0.75; r += 1) {
        for (let c = 0; c < w; c += 1) {
          const i = r * w + c;
          if (!(saved[i] > 0) || saved[r * w + (c + w - 1) % w] > 0 || !(saved[i + 1] > 0)) continue;
          const lat = 90 - (r + 0.5) * 180 / h;
          const lon = -180 + (c + 0.5) * 360 / w;
          const p = AtlasMapGeometry.latLonToPoint(rect, lat, lon);
          const margin = 90;
          if (p.x < stage.left + margin || p.x > stage.right - margin
              || p.y < stage.top + margin || p.y > stage.bottom - margin) continue;
          const hit = document.elementFromPoint(p.x, p.y);
          if (!hit?.closest('#map-container')) continue;
          const score = Math.hypot(p.x - (stage.left + stage.right) / 2, p.y - (stage.top + stage.bottom) / 2);
          if (!best || score < best.score) best = { x: p.x, y: p.y, score };
        }
      }
      return best;
    }""")
    assert spot, "no coast on screen"
    centre = (spot["x"] - 8, spot["y"])
    _on_map(page, centre)
    page.mouse.move(*centre)
    page.mouse.down()
    page.mouse.move(centre[0] + 12, centre[1], steps=3)
    page.mouse.move(centre[0] + 30, centre[1], steps=3)
    page.mouse.up()
    page.wait_for_function("window.mapEditor.pendingEdits.elevation_nudges.length === 1")
    record = page.evaluate("window.mapEditor.pendingEdits.elevation_nudges[0]")
    assert record["mode"] == "island" and record["shape"] == "polygon"
    assert record["overwrite"] is True and record["crisp"] is True

    # The live map is the overwrite: inside, all the island; old land beside
    # the outline, land when blended, is sea now.
    counts = page.evaluate("""(op) => {
      const engine = window.AtlasSculptEngine;
      const live = window.mapEditor.live;
      const grid = live.grid;
      const blended = engine.applyOperations(grid, live.saved, [{ ...op, overwrite: false }]).field;
      const inside = new Set(engine.polygonCells(grid, op.polygon));
      const field = live.current();
      let oldLand = 0, kept = 0, cleared = 0, island = 0;
      const near = engine.polygonCells(grid, op.polygon.map(p => ({
        lat: op.lat + (p.lat - op.lat) * 1.35, lon: op.lon + (p.lon - op.lon) * 1.35 })));
      for (const i of near) {
        if (inside.has(i)) { if (field[i] > 0) island += 1; continue; }
        if (!(live.saved[i] > 0)) continue;
        oldLand += 1;
        if (blended[i] > 0) kept += 1;
        if (!(field[i] > 0)) cleared += 1;
      }
      return { oldLand, kept, cleared, island, inside: inside.size };
    }""", record)
    assert counts["island"] == counts["inside"] > 0, counts
    assert counts["oldLand"] > 0 and counts["kept"] == counts["oldLand"], counts
    assert counts["cleared"] > 0, counts

    # Each tool keeps its own Overwrite: left on for the island, Paint land
    # still starts off (ticked, every stroke of it rebuilt the whole world).
    _show_controls(page)
    tool.select_option("paint-land")
    overwrite.wait_for(state="visible")
    assert not page.locator("#editor-overwrite").is_checked()
    tool.select_option("land")
    assert page.locator("#editor-overwrite").is_checked()
