"""Shapes drawn in km keep their shape on a ring's continent map (tester bug,
1.2): True size's contiguous United States was a sliver five times wider
than tall there, a brush's footprint an ellipse. A ring's continent map is
the same flat sheet in km as its World map (map-geometry.js groundSheet,
world/continent_sculpt.py ``_sheet_weights``). On a globe nothing changes.
"""
import os
from pathlib import Path

import pytest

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
