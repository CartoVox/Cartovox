"""Paint a biome in Sculpt and in Draw your world, and give it the world's name.

The paint is a staged edit. The ground does not move, and the status says
what the tint is, in a sentence that fits.
"""
import pytest

from test_author_regions_flow import click_canvas
from test_sculpt_protection_flow import raise_sculptor


pytestmark = pytest.mark.e2e


FIND_GROUND = """(kind) => {
  const live = window.mapEditor.live;
  const img = document.getElementById('active-map-img');
  const rect = window.AtlasMapGeometry.geoRectForImage(
    img, window.AtlasEditorBridge.currentGeoFrame());
  const wanted = height => kind === 'land' ? height > 50 : height < -400;
  const uncovered = (lat, lon) => {
    const point = window.AtlasMapGeometry.latLonToPoint(rect, lat, lon);
    const hit = document.elementFromPoint(point.x, point.y);
    return hit && hit.closest('#map-container') ? point : null;
  };
  for (let lat = -40; lat <= 40; lat += 4) {
    for (let lon = -170; lon <= 150; lon += 4) {
      let fits = true;
      for (let dlat = -6; dlat <= 6 && fits; dlat += 2) {
        for (let dlon = -6; dlon <= 22 && fits; dlon += 2) {
          fits = wanted(live.heightAt(lat + dlat, lon + dlon));
        }
      }
      if (!fits) continue;
      const start = uncovered(lat, lon);
      const end = uncovered(lat, lon + 16);
      if (start && end) return { lat, lon, start, end };
    }
  }
  return null;
}"""


def _open_biome_brush(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    raise_sculptor(page)
    page.get_by_label("Sculpt tool", exact=True).select_option("biome")
    page.locator("#editor-biome-kind").select_option("hot_desert")
    page.wait_for_function("() => window.mapEditor.live?.ready === true")
    page.evaluate("window.mapEditor.setBrushRadiusKm(300)")
    if page.locator("#btn-minimize-sculptor").is_visible():
        page.locator("#btn-minimize-sculptor").click()
    return page


def _drag(page, start, end):
    page.mouse.move(start["x"], start["y"])
    page.mouse.down()
    page.mouse.move((start["x"] + end["x"]) / 2, (start["y"] + end["y"]) / 2, steps=8)
    page.mouse.move(end["x"], end["y"], steps=8)
    page.mouse.up()


def test_painting_a_biome_in_sculpt_tints_the_land_and_leaves_the_ground(atlas_page):
    if atlas_page.viewport["width"] < 900:
        pytest.skip("the World shares the stage with the Sculptor sheet")
    page = _open_biome_brush(atlas_page)
    run = page.evaluate(FIND_GROUND, "land")
    assert run, "the fixture world has a stretch of land to paint"
    page.locator("#sculpt-live-canvas:not(.hidden)").wait_for(state="attached")
    page.evaluate("() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))")
    page.wait_for_function("""() => {
      const canvas = document.querySelector('#sculpt-live-canvas');
      return canvas?.width > 0 && canvas.height > 0
        && window.mapEditor.live.ready && !window.mapEditor.live.frame;
    }""")
    middle = [(run["start"]["x"] + run["end"]["x"]) / 2,
              (run["start"]["y"] + run["end"]["y"]) / 2]
    before = page.evaluate("""(point) => {
      const canvas = document.getElementById('sculpt-live-canvas');
      const box = canvas.getBoundingClientRect();
      const data = canvas.getContext('2d').getImageData(
        Math.floor((point[0] - box.left) / box.width * canvas.width),
        Math.floor((point[1] - box.top) / box.height * canvas.height), 1, 1).data;
      return Array.from(data);
    }""", middle)
    _drag(page, run["start"], run["end"])
    page.wait_for_function(
        "() => window.mapEditor.pendingEdits.elevation_nudges.some(op => op.tool === 'biome')")
    record = page.evaluate(
        "() => window.mapEditor.pendingEdits.elevation_nudges.find(op => op.tool === 'biome')")
    assert record["biome"] == "hot_desert"
    assert record["affect"] == "land"
    summary = page.evaluate("() => window.mapEditor.live.summary()")
    assert summary["affected_cells"] == 0
    status = page.locator("#sculpt-status").inner_text()
    assert "the tint marks the biome you painted" in status
    assert status.strip() == status
    after = page.evaluate("""(point) => {
      const canvas = document.getElementById('sculpt-live-canvas');
      const box = canvas.getBoundingClientRect();
      const data = canvas.getContext('2d').getImageData(
        Math.floor((point[0] - box.left) / box.width * canvas.width),
        Math.floor((point[1] - box.top) / box.height * canvas.height), 1, 1).data;
      return Array.from(data);
    }""", middle)
    assert after != before


def test_painting_a_biome_on_the_draw_canvas_keeps_it(atlas_page):
    page = atlas_page.page
    atlas_page.open_workspace("create", "explorer")
    if page.locator("#create-start").is_visible():
        page.get_by_role("button", name="Generate a world").click()
        page.get_by_role("button", name="Writing and world building").click()
    page.locator('.create-route-segment[data-create-segment="own"]').click()
    page.locator("#btn-draw-world").click()
    page.locator("#world-canvas-stage").wait_for(state="visible")
    page.wait_for_function("() => worldCanvasDomain.state.field")
    # A new drawing is open sea. Paint land, then a biome on that land.
    spot = page.evaluate("""() => {
      const state = worldCanvasDomain.state;
      return {x: Math.floor(state.width / 2), y: Math.floor(state.height / 2)};
    }""")
    page.evaluate("worldCanvasDomain.setTool('land')")
    click_canvas(page, spot["x"], spot["y"])
    page.wait_for_function("""() => {
      const state = worldCanvasDomain.state;
      const x = Math.floor(state.width / 2);
      const y = Math.floor(state.height / 2);
      return state.field[y * state.width + x] >= 0.5;
    }""")
    page.evaluate("worldCanvasDomain.setTool('biome')")
    page.locator("#world-canvas-biome").select_option("16")
    click_canvas(page, spot["x"], spot["y"])
    page.wait_for_function(
        "() => worldCanvasDomain.state.biomes && worldCanvasDomain.state.biomes.some(value => value !== 255)")
    painted = page.evaluate("""() => {
      const raster = worldCanvasDomain.state.biomes;
      return raster.some(value => value === 16);
    }""")
    assert painted
    result = page.evaluate("() => worldCanvasDomain.drawingResult().biome_paint")
    assert result["data_url"].startswith("data:image/png")
    assert page.evaluate("worldCanvasDomain.flushDraft()")
    page.locator('#world-canvas-close-head:visible, #world-canvas-close:visible').first.click()
    atlas_page.open_workspace('home', 'archive')
    page.evaluate("""() => {
      localStorage.removeItem('cartovox.worldCanvasDraft');
      localStorage.removeItem('cartovox.worldCanvasDraft.identity');
    }""")
    atlas_page.reload()
    page.locator('[popovertarget="library-saved"]').click()
    page.locator('#library-actions [data-open-drawing-drafts]').click()
    page.locator('#drawing-drafts-list button').filter(has_text='Draft').first.click()
    page.wait_for_function("worldCanvasDomain.state.biomes?.some(value => value === 16)")



def test_renaming_a_biome_says_the_worlds_name(atlas_page):
    if atlas_page.viewport["width"] < 900:
        pytest.skip("the World shares the stage with the Sculptor sheet")
    page = _open_biome_brush(atlas_page)
    if page.locator("#editor-toolbar.is-minimized").count():
        page.locator("#btn-minimize-sculptor").click()
    page.locator("#editor-biome-name").fill("The Amber Waste")
    page.locator("#editor-biome-rename").click()
    feedback = page.locator("#map-editor-feedback")
    feedback.wait_for(state="visible")
    text = feedback.inner_text()
    assert "This world calls it The Amber Waste." in text
