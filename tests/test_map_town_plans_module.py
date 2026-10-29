"""Town plans on the World map: their true size, and when they show.

web/map-town-plans.js lays a plan's metres on the map through the map's own
projection, so a plan N metres wide covers the pixels the scale bar
(web/map-scale.js) says N metres cover at that zoom and latitude. A plan
shows once its town is about eighty pixels across and goes again below
sixty-four; nothing there is fetched while the map moves.
"""
import json
import math
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"
NODE = shutil.which("node")
SOURCE = (WEB / "map-town-plans.js").read_text(encoding="utf-8")

pytestmark = pytest.mark.skipif(not NODE, reason="node is required")


def _run(script):
    source = (
        f"const geometry=require({json.dumps((WEB / 'map-geometry.js').as_posix())});\n"
        f"const scale=require({json.dumps((WEB / 'map-scale.js').as_posix())});\n"
        f"const plans=require({json.dumps((WEB / 'map-town-plans.js').as_posix())});\n"
        + script)
    result = subprocess.run([NODE, "-e", source], capture_output=True, text=True, timeout=60)
    if result.returncode != 0:
        raise AssertionError(result.stderr.strip() or "node failed")
    return json.loads(result.stdout)


@pytest.mark.parametrize("latitude", [0.0, 18.75, 45.0, 62.0])
@pytest.mark.parametrize("zoom", [300.0, 1500.0, 9000.0])
def test_a_plan_n_metres_wide_covers_what_the_scale_bar_says_n_metres_cover(latitude, zoom):
    result = _run(f"""
      const plate = {{ left: 0, top: 86, width: 1440, height: 720 }};
      const radius = 6371, zoom = {zoom}, lat = {latitude}, lon = -40;
      const frame = plans.localFrame(geometry, plate, lat, lon, radius);
      // The plate on screen at that zoom, the town in the middle of it.
      const centre = {{ x: plate.left + (lon + 180) / 360 * plate.width,
                        y: plate.top + (90 - lat) / 180 * plate.height }};
      const rect = {{ left: 720 - (centre.x - plate.left) * zoom, top: 450 - (centre.y - plate.top) * zoom,
                      width: plate.width * zoom, height: plate.height * zoom }};
      const bar = scale.measure(geometry, rect, 720, 450, radius);
      process.stdout.write(JSON.stringify({{
        plan: plans.footprintPixels(frame, 5000, zoom),
        bar: 5 / bar.kmPerPixel,
        north: Math.hypot(frame.south.x, frame.south.y) * 5000 * zoom,
        expectedEast: 5000 * plate.width * zoom / (2 * Math.PI * radius * 1000 * Math.cos(lat * Math.PI / 180)),
        expectedNorth: 5000 * plate.height * zoom / (Math.PI * radius * 1000),
        at: [frame.x, frame.y], centre: [centre.x, centre.y] }}));
    """)
    # The scale bar's own measurement, along the parallel through the town.
    assert result["plan"] == pytest.approx(result["bar"], rel=2e-3)
    # And on the equirectangular sheet that is the familiar stretch: east
    # by 1/cos(latitude), north not at all.
    assert result["plan"] == pytest.approx(result["expectedEast"], rel=1e-6)
    assert result["north"] == pytest.approx(result["expectedNorth"], rel=1e-6)
    assert result["at"] == pytest.approx(result["centre"])


def test_the_plan_follows_a_curved_projections_local_shape():
    """On a projection whose meridians lean, the plan leans with them: a
    point a kilometre east or south lands where the projection puts it."""
    result = _run("""
      const lean = { latLonToFraction: (lat, lon) => ({
        x: (lon + 180) / 360 + 0.0004 * lat, y: (90 - lat) / 180 + 0.0001 * lon }) };
      const plate = { left: 10, top: 20, width: 1000, height: 500 };
      const radius = 6000, lat = 30, lon = 50;
      const frame = plans.localFrame(lean, plate, lat, lon, radius);
      const perDegree = Math.PI * radius * 1000 / 180;
      const at = (la, lo) => { const f = lean.latLonToFraction(la, lo);
        return [plate.left + f.x * plate.width, plate.top + f.y * plate.height]; };
      const east = at(lat, lon + 1000 / (perDegree * Math.cos(lat * Math.PI / 180)));
      const south = at(lat - 1000 / perDegree, lon);
      // The CSS matrix for a box whose corner is (-500 m, -200 m).
      const extent = { x: -500, y: -200, width: 1000, height: 400 };
      const m = plans.placement(frame, extent).match(/matrix\\((.*)\\)/)[1].split(',').map(Number);
      const corner = [m[4], m[5]];
      process.stdout.write(JSON.stringify({
        east: [frame.x + 1000 * frame.east.x, frame.y + 1000 * frame.east.y], expectedEast: east,
        south: [frame.x + 1000 * frame.south.x, frame.y + 1000 * frame.south.y], expectedSouth: south,
        corner, expectedCorner: [frame.x - 500 * frame.east.x - 200 * frame.south.x,
                                 frame.y - 500 * frame.east.y - 200 * frame.south.y] }));
    """)
    assert result["east"] == pytest.approx(result["expectedEast"], abs=1e-3)
    assert result["south"] == pytest.approx(result["expectedSouth"], abs=1e-3)
    assert result["corner"] == pytest.approx(result["expectedCorner"])


def test_a_plan_shows_at_eighty_pixels_and_goes_below_sixty_four():
    result = _run("""
      const seen = [];
      let shown = false;
      for (const pixels of [40, 79, 80, 120, 70, 64, 63, 79, 80]) {
        shown = plans.nextShown(shown, pixels); seen.push(shown);
      }
      process.stdout.write(JSON.stringify({ seen, show: plans.SHOW_PX, hide: plans.HIDE_PX,
        prefetch: plans.PREFETCH_PX }));
    """)
    assert (result["show"], result["hide"]) == (80, 64)
    # A gap between the two, so a zoom resting near the line does not flicker.
    assert result["seen"] == [False, False, True, True, True, True, False, False, True]
    # Its drawing is read before it is needed, once the view settles near it.
    assert result["prefetch"] < result["hide"]


def test_the_zoom_reaches_street_scale_only_on_maps_with_towns():
    result = _run(f"""
      const workspace = require({json.dumps((WEB / 'map-workspace.js').as_posix())});
      const street = plans.streetZoom(1340, 6100);
      const tiled = {{ resolution: {{ tiles: {{ revision: 'r' }} }} }};
      const picture = {{ resolution: {{ mode: 'sheet_redraw' }} }};
      process.stdout.write(JSON.stringify({{ street,
        metresPerPixel: 2 * Math.PI * 6100 * 1000 / (1340 * street),
        tiled: workspace.maxZoomFor(tiled, street), plain: workspace.maxZoomFor(tiled, null),
        picture: workspace.maxZoomFor(picture, street), tiny: plans.streetZoom(1340, 3) }}));
    """)
    # One screen pixel two metres on the ground at the street limit.
    assert result["metresPerPixel"] == pytest.approx(2.0)
    assert result["tiled"] == pytest.approx(result["street"])
    assert result["plain"] == 64 and result["picture"] == 6
    # A world too small to need it still zooms as deep as the map always did.
    assert result["tiny"] == 16


def test_a_plan_is_drawn_once_per_power_of_two_and_never_wider_than_the_cap():
    result = _run("""
      const extent = { width: 7000, height: 6000 };
      process.stdout.write(JSON.stringify({
        a: plans.rasterScale(extent, 0.011), b: plans.rasterScale(extent, 0.0155),
        c: plans.rasterScale(extent, 0.017), deep: plans.rasterScale(extent, 3),
        cap: plans.MAX_RASTER_SIDE }));
    """)
    assert result["a"] == result["b"] == 2 ** -6
    assert result["c"] == 2 ** -5
    assert result["deep"] * 7000 == pytest.approx(result["cap"])


def test_screen_positions_are_the_stages_own_transform():
    """The stage is translate(pan) scale(zoom) about its centre; a point the
    camera centres on is in the middle of the viewport (as Show town plan
    and the map journeys place it)."""
    result = _run("""
      const stage = { width: 1340, height: 824 };
      const point = { x: 400.25, y: 300.5 }, zoom = 1234.5;
      const pan = { x: -(point.x - stage.width / 2) * zoom, y: -(point.y - stage.height / 2) * zoom };
      process.stdout.write(JSON.stringify(plans.toScreen(point, stage, pan, zoom)));
    """)
    assert result == pytest.approx({"x": 670, "y": 412})


def test_nothing_is_fetched_or_drawn_while_the_map_moves():
    # Each frame of a gesture only reclassifies the towns in view (sync);
    # reading the list, a drawing, or drawing a canvas waits for the map to
    # settle, and a hand still on the map is not settled.
    sync = SOURCE[SOURCE.index("function sync()"):SOURCE.index("function letter(")]
    assert "fetch" not in sync and "render(" not in sync and "getBoundingClientRect" not in sync
    settle = SOURCE[SOURCE.index("function settle()"):SOURCE.index("function syncOffer()")]
    assert "st.isPanning || st.zoomDrag" in settle
    # Placement is by transform alone (a layout offset is rounded, which a
    # deep zoom magnifies into hundreds of pixels).
    assert "matrix(" in SOURCE and "style.left" not in SOURCE
