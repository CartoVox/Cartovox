"""True size, the map aid that lays a real place on a world at its real size
(owner idea, 26 November 2026).

The outlines are our own coarse tracings; each must hold close to its
published area, or the figure printed beside it is not what is drawn. A
moved shape keeps its area exactly (equal-area plane both ways), is a pure
great-circle move on an Earth-sized world, covers more of a smaller planet's
sphere, and follows the drag and turn it is given. The browser half is held
in node.
"""

import json
import math
import shutil
import subprocess
import textwrap
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"
DATA = WEB / "assets" / "reference" / "true-size-shapes.json"
NODE = shutil.which("node")
EARTH_KM = 6371.0088

pytestmark = pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")


def _node(body):
    source = textwrap.dedent(f"""
      const size = require({json.dumps((WEB / 'map-true-size.js').as_posix())});
      const data = require({json.dumps(DATA.as_posix())});
      const shape = id => data.shapes.find(row => row.id === id);
      const area = (rings, radius) => rings.reduce((sum, ring) => sum + size.ringAreaKm2(ring, radius), 0);
      const out = (() => {{ {body} }})();
      process.stdout.write(JSON.stringify(out));
    """)
    result = subprocess.run([NODE, "-e", source], capture_output=True, text=True, timeout=60)
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


def test_the_outlines_are_the_ten_places_asked_for_and_say_their_source():
    data = json.loads(DATA.read_text(encoding="utf-8"))
    assert [row["id"] for row in data["shapes"]] == [
        "europe", "britain", "japan", "mediterranean", "usa", "australia", "india", "france", "italy", "texas"]
    assert "Natural Earth" in data["source"] and "no data was copied or downloaded" in data["source"]
    for row in data["shapes"]:
        points = sum(len(ring) for ring in row["rings"])
        assert 40 <= points <= 320, row["id"]
        for ring in row["rings"]:
            assert all(-180 <= lon <= 180 and -90 <= lat <= 90 for lon, lat in ring)


def test_every_outline_holds_within_eight_percent_of_its_published_area():
    drawn = _node("""
      return data.shapes.map(row => [row.id, size.prepare(row).drawnKm2, row.area_km2]);
    """)
    for key, km2, published in drawn:
        assert abs(km2 / published - 1) < 0.08, (key, km2, published)


def test_a_moved_shape_keeps_its_area_on_earth_and_on_a_small_planet():
    result = _node("""
      const prepared = size.prepare(shape('france'));
      const rows = [];
      for (const [radius, centre, bearing] of [[6371.0088, {lon: -100, lat: 40}, 0],
          [6371.0088, {lon: 140, lat: -60}, 73], [2000, {lon: 30, lat: 10}, 200], [12000, {lon: 0, lat: 85}, 10]]) {
        const placed = size.place(prepared, {centre, bearing, radiusKm: radius});
        rows.push([radius, area(placed, radius)]);
      }
      return {drawn: prepared.drawnKm2, rows};
    """)
    for radius, km2 in result["rows"]:
        assert km2 == pytest.approx(result["drawn"], rel=0.01), radius


def test_on_an_earth_sized_world_the_home_place_is_itself():
    result = _node("""
      const prepared = size.prepare(shape('texas'));
      const placed = size.place(prepared, {centre: prepared.home, bearing: 0, radiusKm: 6371.0088});
      const original = size.densify(shape('texas').rings[0]);
      return placed[0].map((point, i) => Math.hypot(point[0] - original[i][0], point[1] - original[i][1]));
    """)
    assert max(result) < 1e-6


def test_a_smaller_planet_makes_britain_cover_more_of_its_sphere():
    result = _node("""
      const prepared = size.prepare(shape('britain'));
      const span = radius => {
        const ring = size.place(prepared, {centre: {lon: 0, lat: 0}, radiusKm: radius})[0];
        return Math.max(...ring.map(p => p[1])) - Math.min(...ring.map(p => p[1]));
      };
      return [span(6371.0088), span(6371.0088 / 2), size.shareOfWorld(prepared.areaKm2, 6371.0088 / 2),
        size.shareOfWorld(prepared.areaKm2, 6371.0088)];
    """)
    earth, half, share_small, share_earth = result
    assert half == pytest.approx(2 * earth, rel=0.02)
    assert share_small == pytest.approx(4 * share_earth, rel=1e-6)


def test_turning_a_shape_turns_it_about_its_middle():
    result = _node("""
      const prepared = size.prepare(shape('italy'));
      const at = {lon: 12, lat: 0};
      const north = size.place(prepared, {centre: at, bearing: 0})[0];
      const east = size.place(prepared, {centre: at, bearing: 90})[0];
      const reach = ring => [Math.max(...ring.map(p => p[0])) - Math.min(...ring.map(p => p[0])),
        Math.max(...ring.map(p => p[1])) - Math.min(...ring.map(p => p[1]))];
      const handle = size.handlePoint(prepared, {centre: at, bearing: 90});
      return {north: reach(north), east: reach(east), handle, bearing: size.bearingTo(at, handle)};
    """)
    # Italy runs north-west to south-east; a quarter turn swaps its spans.
    assert result["east"][0] == pytest.approx(result["north"][1], rel=0.05)
    assert result["east"][1] == pytest.approx(result["north"][0], rel=0.05)
    assert result["bearing"] == pytest.approx(90, abs=0.5)
    assert result["handle"]["lon"] > 12 and abs(result["handle"]["lat"]) < 0.5


def test_a_drag_carries_the_middle_as_the_globe_turns_under_the_pointer():
    result = _node("""
      const grabbed = {lon: 10, lat: 50};
      const moved = size.carry({lon: 12, lat: 49}, grabbed, {lon: 100, lat: 50});
      const same = size.carry({lon: 12, lat: 49}, grabbed, grabbed);
      return {moved, same, into: size.carry(grabbed, grabbed, {lon: -170, lat: -20})};
    """)
    assert result["same"] == {"lon": 12, "lat": 49}
    assert result["into"]["lon"] == pytest.approx(-170, abs=1e-6)
    assert result["into"]["lat"] == pytest.approx(-20, abs=1e-6)
    # A turn of the sphere: what lay a given arc from the grab lies the same
    # arc from the pointer.
    assert _arc(result["moved"], {"lon": 100, "lat": 50}) == pytest.approx(
        _arc({"lon": 12, "lat": 49}, {"lon": 10, "lat": 50}), abs=1e-9)


def _arc(a, b):
    p1, p2 = math.radians(a["lat"]), math.radians(b["lat"])
    dl = math.radians(b["lon"] - a["lon"])
    return math.acos(min(1.0, math.sin(p1) * math.sin(p2) + math.cos(p1) * math.cos(p2) * math.cos(dl)))


def test_a_flat_world_lays_the_kilometres_on_its_sheet():
    result = _node("""
      const prepared = size.prepare(shape('texas'));
      const flat = {width_km: 20000, height_km: 10000};
      const ring = size.place(prepared, {centre: {lon: 0, lat: 0}, flat})[0];
      const km = ring.map(([lon, lat]) => [lon / 360 * 20000, lat / 90 * 5000]);
      let sum = 0;
      km.forEach((p, i) => { const q = km[(i + 1) % km.length]; sum += p[0] * q[1] - q[0] * p[1]; });
      return {plane: Math.abs(sum) / 2, drawn: prepared.drawnKm2};
    """)
    assert result["plane"] == pytest.approx(result["drawn"], rel=0.02)


def test_a_shape_over_the_flat_sheets_seam_is_filled_on_both_sides():
    result = _node("""
      const toFraction = (lon, lat) => ({x: (lon + 180) / 360, y: (90 - lat) / 180});
      const split = points => {
        const runs = [[]];
        points.forEach((p, i) => {
          if (i && Math.abs(p.lon - points[i - 1].lon) > 180) runs.push([]);
          runs[runs.length - 1].push([p.lon, p.lat]);
        });
        return runs;
      };
      const ring = [[175, 10], [-175, 10], [-175, -10], [175, -10]];
      const cut = size.sheetPieces(ring, null, toFraction, split);
      const whole = size.sheetPieces([[10, 10], [20, 10], [20, 0]], null, toFraction, split);
      const pole = size.sheetPieces([[0, 80], [120, 80], [-120, 80]], null, toFraction, split);
      return {cut: [cut.fills.length, cut.lines.length], whole: whole.fills.length, pole: pole.fills.length};
    """)
    assert result["cut"] == [2, 2]
    assert result["whole"] == 1
    assert result["pole"] == 0


def test_the_area_reads_as_a_map_maker_writes_it():
    assert _node("return [size.areaText(551695), size.areaText(10180000)];") == ["551,695 km²", "10,180,000 km²"]
    assert _node("return size.inside(1, 1, [[[0, 0], [2, 0], [2, 2], [0, 2]]]) && !size.inside(3, 1, [[[0, 0], [2, 0], [2, 2]]]);")


def test_the_aid_stands_with_the_others_and_loads_with_the_world():
    index = (WEB / "index.html").read_text(encoding="utf-8")
    assert 'id="btn-map-true-size"' in index
    assert index.index('id="btn-map-true-size"') < index.index('id="btn-map-rivers"')
    assert ('<script src="map-true-size.js" defer type="application/x-cartovox-workspace" '
            'data-workspace-asset="world"></script>') in index
    assert "fill" in (WEB / "continent-maps.js").read_text(encoding="utf-8").split("function paintToolLayers")[1][:3000]
