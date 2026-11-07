"""Islands from an SVG drawing: the geometry the browser module does (web/svg-islands.js).

A tester asked for "a svg import to add islands". Reading the file needs a
browser (tests/e2e/test_svg_islands_flow.py); these pin the plane geometry:
straight sides fold to their corners, a curve fits the corner limit a drawn
island takes, a shape inside another and an open line are left out, and the
drawing lands on the ground at its size, north up, turned as asked.
"""
from __future__ import annotations

import json
import math
from pathlib import Path
import shutil
import subprocess

import pytest

ROOT = Path(__file__).resolve().parents[1]
NODE = shutil.which("node")

pytestmark = pytest.mark.skipif(NODE is None, reason="node is required for the SVG island geometry")


def _run(script: str):
    module = (ROOT / "web" / "svg-islands.js").as_posix()
    completed = subprocess.run(
        [NODE, "-e", f"const svg = require({json.dumps(module)});\n{script}"],
        capture_output=True, text=True, timeout=30)
    if completed.returncode:
        raise AssertionError(completed.stderr)
    return json.loads(completed.stdout)


SQUARE = """
  const square = [];
  for (let i = 0; i <= 400; i += 1) {
    const t = i / 400 * 240;
    square.push(t < 60 ? [t, 0] : t < 120 ? [60, t - 60] : t < 180 ? [180 - t, 60] : [0, 240 - t]);
  }
"""


def test_straight_sides_fold_to_their_corners_and_curves_fit_the_corner_limit():
    result = _run(SQUARE + """
      const circle = Array.from({ length: 5000 }, (_, i) =>
        [Math.cos(i / 5000 * 2 * Math.PI) * 50, Math.sin(i / 5000 * 2 * Math.PI) * 50]);
      const wiggle = Array.from({ length: 5000 }, (_, i) => {
        const a = i / 5000 * 2 * Math.PI;
        const r = 50 + 8 * Math.sin(a * 97);
        return [Math.cos(a) * r, Math.sin(a) * r];
      });
      process.stdout.write(JSON.stringify({
        square: svg.simplify(square), circle: svg.simplify(circle).length,
        wiggle: svg.simplify(wiggle).length, limit: svg.MAX_CORNERS }));
    """)
    assert result["square"] == [[0, 0], [60, 0], [60, 60], [0, 60]]
    assert 16 <= result["circle"] <= result["limit"]
    assert result["wiggle"] == result["limit"] or result["wiggle"] <= 180
    assert result["limit"] <= 200  # world/terrain_protection.MAX_POLYGON_VERTICES


def test_a_lake_an_open_line_and_a_speck_are_left_out():
    result = _run(SQUARE + """
      const lake = [[20, 20], [40, 20], [40, 40], [20, 40]];
      const speck = [[100, 100], [100.1, 100], [100.1, 100.1], [100, 100.1]];
      const other = [[100, 0], [150, 0], [150, 30], [100, 30]];
      process.stdout.write(JSON.stringify(svg.islandsFrom([
        { points: lake, closed: true }, { points: square, closed: true },
        { points: [[0, 90], [200, 90]], closed: false },
        { points: speck, closed: true }, { points: other, closed: true }])));
    """)
    assert result["skipped"] == {"holes": 1, "open": 1, "specks": 1, "over": 0}
    assert len(result["rings"]) == 2
    assert result["rings"][0] == [[0, 0], [60, 0], [60, 60], [0, 60]]  # the largest first
    assert result["bounds"] == {"x0": 0, "y0": 0, "x1": 150, "y1": 60, "width": 150, "height": 60}


def test_a_path_splits_into_its_parts_and_each_part_knows_whether_it_closes():
    result = _run("""
      const points = [[0, 0], [1, 0], [1, 1], [0, 1], [0, 0.01], [10, 10], [11, 10], [11, 11]];
      const parts = svg.splitAtJumps(points, 1);
      process.stdout.write(JSON.stringify(parts.map(part => [part.length, svg.closes(part)])));
    """)
    assert result == [[5, True], [3, False]]


def test_the_drawing_lands_at_its_size_north_up_and_turned():
    radius = 6371.0
    result = _run("""
      const reading = svg.islandsFrom([{ closed: true, points: [[0, 0], [100, 0], [100, 50], [0, 50]] }]);
      const flat = svg.place(reading, { lat: 0, lon: 0, acrossKm: 1000, turnDeg: 0, radiusKm: 6371 });
      const turned = svg.place(reading, { lat: 0, lon: 0, acrossKm: 1000, turnDeg: 90, radiusKm: 6371 });
      process.stdout.write(JSON.stringify({ flat: flat[0], turned: turned[0] }));
    """)
    km = math.pi * radius / 180.0
    flat = result["flat"]
    lons = [p["lon"] for p in flat]
    lats = [p["lat"] for p in flat]
    assert abs((max(lons) - min(lons)) * km - 1000) < 2
    assert abs((max(lats) - min(lats)) * km - 500) < 2
    # The drawing's top-left corner is the island's north-west.
    assert flat[0]["lat"] > 0 and flat[0]["lon"] < 0
    # Turned a quarter clockwise, the long side runs north-south and the
    # drawing's top faces east.
    turned = result["turned"]
    assert abs((max(p["lat"] for p in turned) - min(p["lat"] for p in turned)) * km - 1000) < 2
    assert turned[0]["lon"] > 0 and turned[0]["lat"] > 0
