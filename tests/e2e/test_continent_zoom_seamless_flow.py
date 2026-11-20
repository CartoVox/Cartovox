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


# The World map centred on a place (degrees) at a zoom.
CENTRE_WORLD = """([lat, lon, zoom]) => {
  const image = document.getElementById('active-map-img');
  const stage = document.getElementById('map-container');
  const plate = AtlasMapGeometry.geoRectInLayout(image, null);
  const at = AtlasMapGeometry.latLonToFraction(lat, lon);
  const x = plate.left + at.x * plate.width, y = plate.top + at.y * plate.height;
  state.mapZoom = zoom;
  state.mapPan = { x: -(x - stage.clientWidth / 2) * zoom, y: -(y - stage.clientHeight / 2) * zoom };
  updateMapTransform();
}"""

# Screen pixels across one of the World map's own cells.
WORLD_CELL_PX = """() => {
  const image = document.getElementById('active-map-img');
  const columns = currentMapView().resolution.simulation_dimensions.width;
  return AtlasMapGeometry.geoRectInLayout(image, null).width * state.mapZoom / columns;
}"""

# While the map moves, the scales its held names and lines are shown at,
# frame by frame (1 their size at rest), until the map rests.
HELD_SCALES = """() => new Promise(done => {
  const rows = [];
  let rest = 0;
  let frames = 0;
  const tick = () => {
    const held = AtlasContinentMaps.instance.heldScales();
    if (held) { rows.push(held); rest = 0; } else if (rows.length) rest += 1;
    frames += 1;
    if (rest > 30 || frames > 3000) done(rows); else requestAnimationFrame(tick);
  };
  requestAnimationFrame(tick);
})"""

# The title and data-tip attributes rewritten on the map's stage over 3 s.
REWRITES = """() => new Promise(done => {
  let count = 0;
  const observer = new MutationObserver(list => { count += list.length; });
  observer.observe(document.getElementById('continent-stage'),
    { subtree: true, attributes: true, attributeFilter: ['title', 'data-tip'] });
  setTimeout(() => { observer.disconnect(); done(count); }, 3000);
})"""

# A steady wheel zoom on the continent's canvas, one event a frame.
WHEEL_ON_MAP = """(direction) => {
  const canvas = document.getElementById('continent-canvas');
  const box = canvas.getBoundingClientRect();
  let left = 40;
  const tick = () => {
    canvas.dispatchEvent(new WheelEvent('wheel', { deltaY: 40 * direction, clientX: box.left + box.width / 2,
      clientY: box.top + box.height / 2, bubbles: true, cancelable: true }));
    left -= 1;
    if (left > 0) requestAnimationFrame(tick);
  };
  requestAnimationFrame(tick);
}"""


@pytest.mark.viewports('desktop', reason='one large screen is enough for the hand-off')
@pytest.mark.solo
def test_the_world_map_hands_over_in_its_projection_and_the_moving_map_holds_its_names(atlas_page):
    """The continent's map takes over from the World map the frame it is
    asked to, laid into the World map's projection to within 3 px, and eases
    into its own once its tiles are in; zooming it, its names keep their
    screen size and its lines nearly theirs; at rest nothing on it rewrites
    its tooltips."""
    from world import continent_generation as gen
    from world import continents as cn
    page = atlas_page.page
    world_dir = _build_world()
    rows = cn.analyse(str(world_dir))["continents"]
    number = min(rows, key=lambda c: c["frames"]["standard"].frame.w
                 * c["frames"]["standard"].frame.h)["number"]
    if cn.continent_record(str(world_dir), number).get("status") != "generated":
        gen.generate(str(world_dir), number, workers=1)
    atlas_page.reload()
    page.get_by_role("button", name=f"Open {WORLD_NAME}", exact=True).click()
    page.locator("#tab-studio.active").wait_for(state="visible", timeout=240_000)
    atlas_page.wait_for_map_ready()
    world_id = page.evaluate("() => state.activeWorldId")
    info = page.evaluate("([id, n]) => fetch(`/api/worlds/${id}/continent-map?number=${n}`).then(r => r.json())",
                         [world_id, number])

    # Zoomed in on the World map over the continent, the continent's map
    # takes over where the World map stops gaining detail there, laid
    # into the World map's projection (nearer its places than unwarped),
    # and a chip says which map shows.
    page.evaluate(CENTRE_WORLD, [info["frame"]["lat0"], info["frame"]["lon0"], 2])
    box = page.locator("#map-viewport").bounding_box()
    page.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
    for _ in range(120):
        page.mouse.wheel(0, -50)
        page.evaluate(NEXT_FRAME)
        if page.evaluate("() => AtlasContinentMaps.instance.isOpen()"):
            break
    page.wait_for_function("() => AtlasContinentMaps.instance.isOpen()", timeout=60_000)
    # Not before the World map's sharpening stops gaining detail there: its
    # cells at least the 16x refinement's 40 pixels.
    assert page.evaluate(WORLD_CELL_PX) >= 40
    page.wait_for_function(SETTLED, timeout=180_000)
    chip = page.locator("#continent-handoff")
    chip.wait_for(state="visible", timeout=30_000)
    assert info["name"] in chip.inner_text()
    stage = page.locator("#continent-stage")
    shift, warp = stage.get_attribute("data-handoff-shift"), stage.get_attribute("data-handoff-warp")
    if shift:
        # The mesh leaves no point of the view more than 3 px off its place.
        assert float(warp) <= 3 < float(shift)
        # It faded in at once, without waiting for the server's tiles.
        assert int(stage.get_attribute("data-handoff-wait")) < 500
    # Its tiles in, it eases into its own projection; the World map no
    # longer shows through.
    page.wait_for_function("() => !document.getElementById('continent-stage').hasAttribute('data-handoff-under')",
                           timeout=60_000)
    page.wait_for_function(SETTLED, timeout=180_000)

    # Zooming, the lines ride on their own layer moved with the map, laid
    # out again before their widths drift far; the names are set down
    # every frame at their own size. At rest both are drawn on the map.
    page.evaluate(WHEEL_ON_MAP, -1)
    scales = page.evaluate(HELD_SCALES)
    assert scales
    assert all(row["names"] is None or abs(row["names"] - 1) < 1e-6 for row in scales)
    assert all(0.8 <= row["lines"] <= 1.25 for row in scales)
    # Between layouts the lines' layer is scaled by the compositor.
    assert any(abs(row["lines"] - 1) > 1e-3 for row in scales)
    page.wait_for_function(SETTLED, timeout=180_000)
    assert page.locator("#continent-over").is_hidden()
    assert page.locator("#continent-names").is_hidden()
    assert stage.get_attribute("data-labels") == "ready"

    # At rest, nothing on the map rewrites its tooltips.
    assert page.evaluate(REWRITES) == 0

    # A still Planet is not drawn again.
    if page.evaluate("() => Boolean(window.planetGlobe?.renderer && document.getElementById('globe-canvas')?.offsetParent)"):
        page.wait_for_function("() => !window.planetGlobe.placeTarget", timeout=30_000)
        page.evaluate("() => { window.__frames0 = window.planetGlobe.renderer.info.render.frame; }")
        page.evaluate("() => new Promise(done => { let n = 30; const tick = () => (--n ? requestAnimationFrame(tick) : done()); requestAnimationFrame(tick); })")
        assert page.evaluate("() => window.planetGlobe.renderer.info.render.frame") == page.evaluate("() => window.__frames0")

    # The chip's way back: the World map again.
    page.locator("#continent-handoff-back").click()
    page.wait_for_function("() => !AtlasContinentMaps.instance.isOpen()", timeout=30_000)
