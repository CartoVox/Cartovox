"""Zooming deep into a continent map and a region map stays covered and
sharp at the screen's pixels.

The owner asked for seamless zoom with no loss of quality. On a
Retina-sized page this journey zooms a Sketch world's smallest continent,
then a region on it, from the whole map to the deepest zoom in steps: one
frame after each step the view is already covered (a coarser tile stands in
for one still coming, never a blank), and once the map rests its tiles are
the level drawn at the screen's own pixels, past the deepest zoom's level
on a two-pixel screen.
"""
import shutil

import pytest

from tests.e2e.test_continent_map_flow import WORLD_NAME, _build_world
from tests.e2e.test_region_finer_detail_flow import _region

pytestmark = pytest.mark.e2e

SETTLED = """() => {
  const stage = document.getElementById('continent-stage');
  return stage && !stage.hidden && stage.getAttribute('aria-busy') === 'false' && !stage.hasAttribute('data-flying');
}"""

# The share of the canvas's middle (its central half each way) left clear.
CLEAR = """() => {
  const canvas = document.querySelector('#continent-stage canvas');
  const ctx = canvas.getContext('2d');
  const w = Math.floor(canvas.width / 2), h = Math.floor(canvas.height / 2);
  const data = ctx.getImageData(Math.floor(w / 2), Math.floor(h / 2), w, h).data;
  let clear = 0;
  for (let k = 3; k < data.length; k += 4) if (data[k] === 0) clear += 1;
  return clear / (w * h);
}"""

NEXT_FRAME = "() => new Promise(done => requestAnimationFrame(() => requestAnimationFrame(done)))"


def _zoom_deep(page, info, route):
    fit = page.evaluate("() => AtlasContinentMaps.instance.camera().fit")
    deepest = info["base_pixels_per_cell"] * 2 ** info["max_level"]
    for scale in (fit * 3, fit * 9, deepest):
        page.evaluate("s => AtlasContinentMaps.instance.flyTo(0.5, 0.5, s, 1)", scale)
        page.evaluate(NEXT_FRAME)
        # Mid-zoom: the coarser ground stands in, nothing is blank.
        assert page.evaluate(CLEAR) < 0.01
        page.wait_for_function(SETTLED, timeout=180_000)
        assert page.evaluate(CLEAR) < 0.01
    # At the deepest zoom on a two-pixel screen, the level past the deepest.
    level = int(page.locator("#continent-stage").get_attribute("data-level"))
    assert level == info["max_level"] + info["screen_levels"]
    asked = page.evaluate("""([route, level]) => performance.getEntriesByType('resource')
      .some(entry => entry.name.includes(route) && new RegExp(`[?&](level|z)=${level}&`).test(entry.name))""",
                          [route, level])
    assert asked


@pytest.mark.viewports('desktop', reason='one large screen is enough for the zoom')
@pytest.mark.parametrize("pixel_ratio", [2])
def test_continent_and_region_maps_zoom_deep_covered_and_at_screen_pixels(atlas_page, pixel_ratio):
    from world import continent_generation as gen
    from world import continents as cn
    page = atlas_page.page
    world_dir = _build_world()
    rows = cn.analyse(str(world_dir))["continents"]
    number = min(rows, key=lambda c: c["frames"]["standard"].frame.w
                 * c["frames"]["standard"].frame.h)["number"]
    if cn.continent_record(str(world_dir), number).get("status") != "generated":
        gen.generate(str(world_dir), number, workers=1)
    rid = _region(world_dir)
    try:
        atlas_page.reload()
        page.get_by_role("button", name=f"Open {WORLD_NAME}", exact=True).click()
        page.locator("#tab-studio.active").wait_for(state="visible", timeout=240_000)
        atlas_page.wait_for_map_ready()
        world_id = page.evaluate("() => state.activeWorldId")

        assert page.evaluate("n => AtlasContinentMaps.instance.openContinent(n)", number)
        page.wait_for_function(SETTLED, timeout=180_000)
        info = page.evaluate("([id, n]) => fetch(`/api/worlds/${id}/continent-map?number=${n}`).then(r => r.json())",
                             [world_id, number])
        _zoom_deep(page, info, "continent-tile")

        assert page.evaluate("r => AtlasContinentMaps.instance.openRegion(r, 'standard')", rid)
        page.wait_for_function(SETTLED, timeout=180_000)
        info = page.evaluate("([id, r]) => fetch(`/api/worlds/${id}/region-view?region=${r}&level=standard`).then(x => x.json())",
                             [world_id, rid])
        _zoom_deep(page, info, "region-tile")
    finally:
        shutil.rmtree(world_dir / "regions" / rid, ignore_errors=True)
