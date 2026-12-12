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


def _coast(atlas_page, kind):
    """Find a deep tile edge crossed by the coast, away from the map margin."""
    import numpy as np
    from e2e.prebuilt import build_world
    from world import continent_views as cv
    from world.config import PlanetConfig
    from world.continent_generation import generate
    from world.continents import list_continents
    from world.flat_closer import sheet_for
    from world.flat_world import build
    from world.manager import rebuild_index
    from world.manifest import ensure_manifest, read_json, record_revision
    from world.planar_grid import measuring
    from world.ringworld import settings

    world = atlas_page.server.world_dir.parent / f"world_coast_{kind}"
    options = settings({"flat_width_km": 6000, "flat_height_km": 3000, "ring_rim_height_m": 0}) \
        if kind == "ring" else {}
    cfg = PlanetConfig(**options, width=180, height=90, seed=11, out_dir=str(world))
    if kind == "ring":
        build(cfg)
    else:
        build_world(cfg, atlas_enabled=False, prepare_deferred_atlas=False)
    ensure_manifest(str(world), world_id=world.name, name=kind, seed=11, project_status="completed")
    record_revision(str(world), kind="generate", label=kind,
                    resolved_config=read_json(str(world / "world_config.json"), {}))
    with measuring(sheet_for(str(world)) if kind == "ring" else None):
        rows = list_continents(str(world))["continents"]
        number = (rows[0] if kind == "ring" else min(rows, key=lambda c: c["area_km2"]))["number"]
        generate(str(world), number, workers=1)
        land = cv.arrays(str(world), number, ["_signed"])["_signed"] > 0
    rebuild_index()
    height, width = land.shape
    info = cv.pyramid(width, height)
    level = info["max_level"]
    scale = info["base_pixels_per_cell"] * 2 ** level
    span = info["tile_size"] / scale
    crossings = []
    for x in range(1, int(width / span)):
        col = round(x * span)
        for row in np.flatnonzero(np.diff(land[:, col])):
            if span < row < height - span:
                near = land[row-8:row+8, col-8:col+8]
                crossings.append((np.count_nonzero(np.diff(near, axis=0)), x, int(row)))
    _, x, row = max(crossings)
    return world.name, number, level, x, [x * span / width, (row + 1) / height, scale, 1]


@pytest.mark.viewports("desktop", reason="one real deep coastal boundary per kind of world")
@pytest.mark.parametrize("kind", ["ring", "globe"])
def test_coastal_tiles_change_together(atlas_page, kind):
    from playwright.sync_api import expect

    page = atlas_page.page
    world, number, level, x, camera = _coast(atlas_page, kind)
    atlas_page.reload()
    page.locator(f'#archive-grid button.card-media-open[data-world-id="{world}"]').click()
    atlas_page.wait_for_map_ready()
    assert page.evaluate("n => AtlasContinentMaps.instance.openContinent(n)", number)
    page.wait_for_function(SETTLED, timeout=120_000)
    # Keep the right half waiting while the left arrives. Start with the
    # whole parent in memory, including its vectors, at exactly half scale.
    page.evaluate("""([level, x]) => {
      const fetch = window.fetch;
      const left = new Promise(ok => window.sendLeft = ok);
      const right = new Promise(ok => window.sendRight = ok);
      window.requested = new Set();
      window.fetch = async (url, ...args) => {
        if (String(url).includes('/continent-tile?')) {
          const q = new URL(url, location.href).searchParams;
          if (Number(q.get('level')) === level && q.get('view') === 'relief') {
            const side = Number(q.get('x')) < x ? left : right;
            requested.add(side);
            await side;
            const response = await fetch.call(window, url, ...args);
            if (side === left) window.arrived = performance.now();
            return response;
          }
        }
        return fetch.call(window, url, ...args);
      };
      window.strip = () => {
        const c = document.querySelector('#continent-canvas');
        return c.getContext('2d').getImageData(c.width / 2 - 96, c.height / 2 - 128, 192, 256).data;
      };
    }""", [level, x])
    fly = "args => AtlasContinentMaps.instance.flyTo(...args)"
    page.evaluate(fly, [*camera[:2], camera[2] / 2, 1])
    page.evaluate(NEXT_FRAME)
    page.wait_for_function(SETTLED, timeout=120_000)
    page.evaluate(fly, camera)
    page.wait_for_function("level => requested.size === 2 && +document.querySelector('#continent-stage').dataset.level === level",
                           arg=level)
    # Use the resting draw on both sides of the comparison. A moving
    # canvas deliberately uses a faster smoothing filter.
    page.wait_for_function("start => performance.now() - start > 320", arg=page.evaluate("performance.now()"))
    covered = page.evaluate("""() => {
      window.base = strip();
      sendLeft();
      return base.every((value, index) => index % 4 !== 3 || value === 255);
    }""")
    try:
        # Wait past the viewer's 180 ms fade once the first half arrives.
        page.wait_for_function("() => performance.now() - window.arrived > 500", timeout=60_000)
        changed = page.evaluate("""() => {
          const now = strip(), count = [0, 0];
          for (let i = 0; i < now.length; i += 4) {
            if (Math.abs(now[i + 1] - base[i + 1]) > 8) count[Number(i / 4 % 192 >= 96)]++;
          }
          return count;
        }""")
        # A saved change must invalidate both cached and still-coming tiles.
        page.locator("#map-view-menu > summary").click()
        water = page.locator("#map-shallows-select")
        water.select_option("ripples")
        expect(water).to_be_enabled(timeout=60_000)
    finally:
        page.evaluate("() => sendRight()")
    page.wait_for_function(SETTLED, timeout=120_000)
    # The water's green channel changes smoothly across the join. Average
    # over sea pixels so a ripple or a label crossing the edge is harmless.
    jumps = page.evaluate("""() => {
      const pixels = strip(), sea = [];
      for (let i = 96 * 4; i < pixels.length; i += 192 * 4) {
        if (pixels[i+2] > pixels[i+1] && pixels[i-2] > pixels[i-3])
          sea.push(Math.abs(pixels[i+1] - pixels[i-3]));
      }
      return sea;
    }""")
    assert len(jumps) > 20 and sum(jumps) / len(jumps) < 3, (len(jumps), sum(jumps), changed)
    assert covered and changed == [0, 0], changed
    expect(water).to_have_value("ripples")
