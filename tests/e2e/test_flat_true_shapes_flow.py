"""Shapes drawn in km keep their shape on a ring's continent map (tester bug,
1.2): True size's contiguous United States was a sliver five times wider
than tall there, a brush's footprint an ellipse. A ring's continent map is
the same flat sheet in km as its World map (map-geometry.js groundSheet,
world/continent_sculpt.py ``_sheet_weights``). On a globe nothing changes.
"""
import os
import re
from pathlib import Path

import pytest
from playwright.sync_api import expect

from e2e.map_shell import SCULPT

pytestmark = pytest.mark.e2e

RING_ID = "world_true_shapes_ring"
GLOBE_ID = "world_true_shapes_globe"
#: A belt tall enough to hold the United States (about 4,600 by 2,900 km).
RING_KM = (24000.0, 6000.0)


def _build(world_id):
    import dataclasses
    from world import continent_generation, continents
    from world.manager import rebuild_index
    from world.manifest import ensure_manifest, read_json, record_revision
    from world.paths import worlds_root

    world_dir = Path(worlds_root()) / world_id
    if not (world_dir / "world_data.npz").exists():
        if world_id == RING_ID:
            from world.config import PlanetConfig
            from world.flat_world import build
            build(PlanetConfig(width=360, height=90, world_shape="flat", flat_edge="ring", seed=11,
                               ring_landform="many", out_dir=str(world_dir),
                               flat_width_km=RING_KM[0], flat_height_km=RING_KM[1]))
        else:
            from e2e.prebuilt import build_world
            from world.generation_quality import enforce_studio_quality
            from world.presets import get_preset_config
            cfg, _ = enforce_studio_quality(get_preset_config("balanced"), tier="sketch")
            build_world(dataclasses.replace(cfg, seed=11, out_dir=str(world_dir)),
                        atlas_enabled=False, prepare_deferred_atlas=False)
        ensure_manifest(str(world_dir), world_id=world_id, seed=11, name=world_id,
                        project_status="completed")
        record_revision(str(world_dir), kind="generate", label="Sketch",
                        resolved_config=read_json(str(world_dir / "world_config.json"), {}))
    rows = continents.list_continents(str(world_dir))["continents"]
    # The largest frame: room for the United States twice over.
    row = max(rows, key=lambda item: item["frame"]["width_km"] * item["frame"]["height_km"])
    if row.get("status") != "generated":
        continent_generation.generate(str(world_dir), row["number"], workers=2)
    rebuild_index()
    return world_dir, row["number"]


def _cell_km(world_dir, number):
    from world import continent_generation as gen
    from world import continents as cn
    from world.flat_closer import sheet_for
    from world.planar_grid import measuring
    with measuring(sheet_for(str(world_dir))):
        frame = cn._find(cn.analyse(str(world_dir)), number)["frames"][gen.LEVEL].frame
    return float(frame.cell_km)


def _open(atlas_page, world_id, number):
    page = atlas_page.page
    atlas_page.reload()
    page.get_by_role("button", name=f"Open {world_id}", exact=True).click()
    page.locator("#tab-studio.active").wait_for(state="visible")
    atlas_page.wait_for_map_ready()
    page.evaluate("n => AtlasContinentMaps.instance.openContinent(n)", number)
    page.wait_for_function("() => { const c = AtlasContinentMaps.instance.camera(); return c && !c.pending; }")
    page.wait_for_function(
        "() => { const s = document.getElementById('continent-stage');"
        " return s && !s.hidden && s.getAttribute('aria-busy') === 'false'; }", timeout=120_000)


ASPECTS = """async places => {
  const data = await (await fetch('assets/reference/true-size-shapes.json')).json();
  const prepared = AtlasTrueSize.prepare(data.shapes.find(row => row.id === 'usa'));
  const xs = prepared.rings.flat().map(p => p[0]), ys = prepared.rings.flat().map(p => p[1]);
  const real = (Math.max(...xs) - Math.min(...xs)) / (Math.max(...ys) - Math.min(...ys));
  const maps = AtlasContinentMaps.instance, size = AtlasTrueSize.instance;
  const canvas = document.getElementById('continent-canvas').getBoundingClientRect();
  const out = [];
  const middle = maps.placeAt(canvas.left + canvas.width / 2, canvas.top + canvas.height / 2);
  for (const [east, north] of places) {
    // So many km east and north of the view's middle, on the ground.
    const at = AtlasMapGeometry.groundSheet()
      ? AtlasMapGeometry.groundPoint(middle, east, north) : middle;
    size.moveTo(at.lon, at.lat);
    const outline = size.outline().flat();
    // Whole: not one corner clipped at a rim or off the map.
    if (outline.some(([lon, lat]) => Math.abs(lat) >= 90)) return { clipped: at };
    const screen = outline.map(([lon, lat]) => maps.screenAt(lat, lon)).filter(Boolean);
    if (screen.length !== outline.length) return { offMap: at };
    const sx = screen.map(p => p.x), sy = screen.map(p => p.y);
    out.push((Math.max(...sx) - Math.min(...sx)) / (Math.max(...sy) - Math.min(...sy)));
  }
  return { real, sheet: AtlasMapGeometry.groundSheet(), out };
}"""


def _true_size(page, places):
    """The United States' outline's box, across over down on the screen, laid
    at each of ``places`` (km east and north of the view's middle)."""
    page.evaluate("() => { AtlasTrueSize.instance.setOn(true); AtlasTrueSize.instance.choose('usa'); }")
    page.wait_for_function("() => Boolean(AtlasTrueSize.instance.outline())")
    return page.evaluate(ASPECTS, places)


def _proof(page, name):
    proof = os.environ.get("ATLAS_TRUE_SHAPES_PROOF")
    if proof:
        page.screenshot(path=f"{proof}-{name}.png")


@pytest.mark.viewports("desktop", reason="the shapes are measured in km; one layout proves them")
def test_a_rings_continent_map_keeps_true_size_and_a_brush_round(atlas_page):
    page = atlas_page.page
    world_dir, number = _build(RING_ID)
    _open(atlas_page, RING_ID, number)
    read = _true_size(page, [[0, 0], [-1500, 400]])
    _proof(page, "ring-true-size")
    assert read["sheet"] and read["sheet"]["wraps"] and not read["sheet"]["wraps_y"], read
    for aspect in read["out"]:
        assert aspect == pytest.approx(read["real"], rel=0.03), read
    page.evaluate("() => AtlasTrueSize.instance.setOn(false)")

    # A raise dab: its applied footprint is round on the map's square cells,
    # and as wide as the brush the cursor drew.
    page.locator(SCULPT).click()
    page.locator("#continent-sculpt").wait_for(state="visible")
    page.locator("#continent-sculpt-height").fill("800")
    page.locator("#continent-sculpt-size").fill("150")
    page.locator("#continent-sculpt-size").dispatch_event("change")
    page.wait_for_function("() => AtlasContinentMaps.instance.sculpt().live()?.ready === true",
                           timeout=60_000)
    box = page.locator("#continent-canvas").bounding_box()
    cx, cy = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
    page.mouse.click(cx, cy)
    page.wait_for_function(
        "() => document.getElementById('continent-sculpt')?.dataset.pending === '1'"
        " && document.getElementById('continent-sculpt').getAttribute('aria-busy') === 'false'",
        timeout=60_000)
    reach = page.evaluate("""() => {
      const sculpt = AtlasContinentMaps.instance.sculpt();
      const cell = AtlasContinentMaps.instance.camera();
      const x0 = cell.cx, y0 = cell.cy;
      let left = Infinity, right = -Infinity, top = Infinity, bottom = -Infinity;
      for (let dy = -60; dy <= 60; dy += 1) for (let dx = -60; dx <= 60; dx += 1) {
        const at = sculpt.liveHeight(x0 + dx, y0 + dy);
        if (at && Math.abs(at.now - at.saved) > 1) {
          left = Math.min(left, dx); right = Math.max(right, dx);
          top = Math.min(top, dy); bottom = Math.max(bottom, dy);
        }
      }
      return { across: right - left + 1, down: bottom - top + 1 };
    }""")
    _proof(page, "ring-brush")
    assert reach["across"] > 4 and abs(reach["across"] - reach["down"]) <= 2, reach
    # As wide as the cursor's circle: the brush's 150 km either way.
    assert reach["across"] * _cell_km(world_dir, number) == pytest.approx(300, rel=0.15), reach


@pytest.mark.viewports("desktop", reason="the globe is unchanged; one layout proves it")
def test_a_globes_continent_map_lays_true_size_on_the_sphere_as_before(atlas_page):
    page = atlas_page.page
    _world_dir, number = _build(GLOBE_ID)
    _open(atlas_page, GLOBE_ID, number)
    read = _true_size(page, [[0, 0]])
    _proof(page, "globe-true-size")
    assert read["sheet"] is None
    outline = page.evaluate("() => AtlasTrueSize.instance.outline()")
    centre = page.evaluate("() => AtlasTrueSize.instance.current().centre")
    # Laid on the sphere: the same rings AtlasTrueSize.place gives with no sheet.
    expected = page.evaluate("""async centre => {
      const data = await (await fetch('assets/reference/true-size-shapes.json')).json();
      const prepared = AtlasTrueSize.prepare(data.shapes.find(row => row.id === 'usa'));
      const world = AtlasEditorBridge?.state?.activeWorldData || {};
      return AtlasTrueSize.place(prepared, { centre, bearing: 0,
        radiusKm: Number(world.planet_radius_km || world.summary?.planet?.radius_km) || AtlasTrueSize.EARTH_KM });
    }""", centre)
    assert outline == expected


def _ring_islet(world_dir, number):
    """An island only the ring's continent holds (frame cells: its mask and
    the cell deepest inside it), with the open sea round it, measured on
    the belt's sheet as the app measures it."""
    import cv2
    import numpy as np
    from world import continent_generation as gen
    from world import continent_island_moves as cim
    from world import continents as cn
    from world.continent_views import arrays
    from world.flat_closer import sheet_for
    from world.planar_grid import measuring
    with measuring(sheet_for(str(world_dir))):
        frame = cn.frame_continent(str(world_dir), number).frame
        z = np.asarray(arrays(str(world_dir), number, ["elevation"])["elevation"], dtype=np.float64)
        stored = gen.tile_owner(str(world_dir), number) >= 0
        land = (stored & (z > 0)).astype(np.uint8)
        _count, labels = cv2.connectedComponents(land, connectivity=4)
        sizes = np.bincount(labels.ravel())
        sea = cv2.erode((stored & (z <= 0)).astype(np.uint8), np.ones((41, 41), np.uint8)) > 0
        for k in np.argsort(sizes):
            if k == 0 or not 20 <= sizes[k] <= 4000:
                continue
            island = labels == k
            inside = cv2.distanceTransform(island.astype(np.uint8), cv2.DIST_L2, 3)
            row, col = np.unravel_index(int(np.argmax(inside)), inside.shape)
            # Open sea 40 cells east of it, where it is set down.
            if not sea[row, min(col + 40, frame.w - 1)]:
                continue
            try:
                kind = cim.pick(str(world_dir), number, float(frame.lat_deg[row, col]),
                                float(frame.lon_deg[row, col]))["kind"]
            except ValueError:
                continue
            if kind == "continent":
                return frame, island, (int(row), int(col))
    pytest.skip("the ring's continent has no island of its own with open sea beside it")


@pytest.mark.viewports("desktop", reason="the move is measured in km; one layout proves it")
def test_an_island_moved_on_a_rings_continent_map_keeps_its_shape(atlas_page):
    """Move island on a ring's continent map is a rigid move in the belt's
    km (world/region_island_moves.py ``_sheet_carry``): the island lands
    where it was dragged, as many cells as it had, not smeared by a turn of
    a sphere it does not lie on."""
    page = atlas_page.page
    world_dir, number = _build(RING_ID)
    frame, island, (row, col) = _ring_islet(world_dir, number)
    _open(atlas_page, RING_ID, number)
    page.locator(SCULPT).click()
    page.locator("#continent-sculpt").wait_for(state="visible")
    page.locator('[data-sculpt-tool="move_island"]').click()
    page.evaluate("([fx, fy]) => AtlasContinentMaps.instance.flyTo(fx, fy, 3)",
                  [(col + 20.5) / frame.w, (row + 0.5) / frame.h])
    page.wait_for_function(
        "() => !document.getElementById('continent-stage').hasAttribute('data-flying')")
    page.wait_for_function("() => AtlasContinentMaps.instance.sculpt().live()?.ready === true",
                           timeout=60_000)
    camera = page.evaluate("() => AtlasContinentMaps.instance.camera()")
    box = page.locator("#continent-canvas").bounding_box()

    def screen(r, c):
        return (box["x"] + (c + 0.5 - camera["cx"]) * camera["scale"] + box["width"] / 2,
                box["y"] + (r + 0.5 - camera["cy"]) * camera["scale"] + box["height"] / 2)

    x0, y0 = screen(row, col)
    x1, y1 = screen(row - 6, col + 40)
    page.mouse.click(x0, y0)
    page.wait_for_function("() => AtlasContinentMaps.instance.sculpt().held()?.kind === 'continent'",
                           timeout=60_000)
    page.mouse.move(x0, y0)
    page.mouse.down()
    page.mouse.move(x1, y1, steps=10)
    page.mouse.up()
    page.wait_for_function(
        "() => document.getElementById('continent-sculpt')?.dataset.pending === '1'"
        " && document.getElementById('continent-sculpt').getAttribute('aria-busy') === 'false'",
        timeout=60_000)
    record = page.evaluate("() => AtlasContinentMaps.instance.sculpt().pending()[0]")
    assert record["tool"] == "move_island"
    # Carried 40 cells east and 6 north, in the belt's own km.
    cell_km = frame.cell_km
    east = ((record["target"]["lon"] - record["source"]["lon"] + 180.0) % 360.0 - 180.0) * RING_KM[0] / 360.0
    north = (record["target"]["lat"] - record["source"]["lat"]) * RING_KM[1] / 180.0
    assert east == pytest.approx(40 * cell_km, abs=1.5 * cell_km), record
    assert north == pytest.approx(6 * cell_km, abs=1.5 * cell_km), record
    _proof(page, "ring-island-move")
    # Set down whole: the record laid on the continent's cells as its tiles
    # will lay it holds as many cells of land at the new site as the island.
    import numpy as np
    from world import continent_sculpt as cs
    from world.continent_views import arrays
    from world.flat_closer import sheet_for
    from world.planar_grid import measuring
    with measuring(sheet_for(str(world_dir))):
        z = np.asarray(arrays(str(world_dir), number, ["elevation"])["elevation"], dtype=np.float64)
        params = cs.edit_params(record, 1.0)
        _after, set_down = cs.lay_record(params, z, np.nan_to_num(frame.lat_deg),
                                         np.nan_to_num(frame.lon_deg), frame.cell_km)
    assert set_down.sum() == int(island.sum())
    rows, cols = np.nonzero(set_down)
    assert cols.mean() - np.nonzero(island)[1].mean() == pytest.approx(40, abs=1.5)


@pytest.mark.viewports("desktop", "minimum")
def test_a_rings_continent_map_scale_and_readout_name_no_parallel(atlas_page):
    # Menu audit (1.2): the bar on a ring's continent map read "at the
    # equator" and the readout "5.6°N 149.6°W", a globe's words, while the
    # World map's own sheet names none.
    # It is measured in straight km on the sheet, as True size is.
    page = atlas_page.page
    _world_dir, number = _build(RING_ID)
    _open(atlas_page, RING_ID, number)
    scale = page.locator("#map-distance-scale")
    expect(scale).to_be_visible()
    expect(scale.locator(".map-distance-at")).to_have_text("")
    read = page.evaluate("""() => {
      const maps = AtlasContinentMaps.instance;
      const canvas = document.getElementById('continent-canvas').getBoundingClientRect();
      const y = canvas.top + canvas.height / 2, x = canvas.left + canvas.width / 2;
      const step = AtlasMapGeometry.groundOffsetKm(maps.placeAt(x - 50, y), maps.placeAt(x + 50, y));
      return { bar: AtlasMapScale.instance.reading().kmPerPixel, ground: Math.hypot(step.east, step.north) / 100 };
    }""")
    assert read["bar"] == pytest.approx(read["ground"], rel=0.01), read

    # The pointer's place is said as the World map's sheet says it, in km
    # from the sheet's middle, not in a globe's degrees. A road or a name
    # under the pointer says itself instead, so a few places are tried.
    box = page.locator("#continent-canvas").bounding_box()
    said, seen = [], []
    # Trade runs and roads cover more of a ring now, so a grid of places is
    # tried until one is open ground.
    spots = [(fx / 20, fy / 20) for fy in (10, 9, 11, 8, 12, 7, 13) for fx in range(3, 18, 2)]
    for fx, fy in spots:
        if said:
            break
        x, y = box["x"] + box["width"] * fx, box["y"] + box["height"] * fy
        page.mouse.move(x, y)
        page.mouse.move(x + 2, y + 1)
        page.wait_for_timeout(200)
        expected = page.evaluate("""([x, y]) => AtlasMapGeometry.sheetPointText(
          AtlasContinentMaps.instance.placeAt(x, y), AtlasMapGeometry.groundSheet())""", [x + 2, y + 1])
        text = page.locator("#map-mouse-coords").inner_text()
        seen.append((text, expected))
        assert "°" not in text, text
        if re.search(r"km\s[EW]\b", text):
            # The readout may add the ground's height after the place.
            assert text == expected or text.startswith(expected + " · "), (text, expected)
            said.append(text)
    assert said, seen


@pytest.mark.viewports("desktop", "minimum")
def test_find_places_on_a_rings_continent_map_docks_beside_the_ring_card(atlas_page):
    # Menu audit (1.2): beside the ring's own card, already in the right
    # dock, Find places opened over the app's header and logo (top 8 px),
    # its close button under the Map layers panel, until some later redraw
    # happened to clear its first top and left.
    page = atlas_page.page
    _world_dir, number = _build(RING_ID)
    _open(atlas_page, RING_ID, number)
    expect(page.locator("#flat-world-card")).to_have_attribute("data-panel-dock", "right")
    page.locator("#btn-place-finder").click()
    search = page.locator("#continent-find")
    expect(search).to_have_attribute("data-panel-dock", "right")
    page.wait_for_function("""() => {
      const box = document.getElementById('continent-find').getBoundingClientRect();
      const rail = document.getElementById('world-task-rail').getBoundingClientRect();
      return box.top >= rail.bottom && box.right <= innerWidth;
    }""", timeout=3_000)  # promptly: a later redraw used to put it right after seconds
    expect(page.locator("#continent-find-input")).to_be_focused()
    close = page.locator("#continent-find-close")
    on_top = close.evaluate("""button => { const r = button.getBoundingClientRect();
      const hit = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);
      return hit === button || button.contains(hit); }""")
    assert on_top
    close.click()
    expect(search).to_be_hidden()
