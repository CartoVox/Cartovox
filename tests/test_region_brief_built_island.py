"""Describing a region as a built island, or a wall (tester, 2026-10-29).

"describe a region didnt know what i was talking about when i said built
island, so theres no easy way to just have it switch over". Describe a
region now reads the built-island words and adds the Built island tool's own
record over the drawn shape (world/region_briefs.additions), and the wall
words add the Wall tool's. These tests hold the reading, and that the record
is the one the tool itself writes.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import numpy as np
import pytest

from studio_routes.create import post_described_region_reading as route
from world import built_islands as bi
from world import region_briefs as rb
from world.sphere import Grid

ROOT = Path(__file__).resolve().parents[1]
HEXAGON = [{"lat": 10.0, "lon": 20.0}, {"lat": 12.0, "lon": 22.5},
           {"lat": 14.0, "lon": 22.5}, {"lat": 16.0, "lon": 20.0},
           {"lat": 14.0, "lon": 17.5}, {"lat": 12.0, "lon": 17.5}]
POLYGON = {"shape": "polygon", "lat": 13.0, "lon": 20.0, "points": HEXAGON}
CIRCLE = {"shape": "circle", "lat": -20.0, "lon": 140.0, "radius_km": 300.0}


def _read(text, region):
    response = route({"text": text, "region": region})
    assert response.status == 200
    return response.body


@pytest.mark.parametrize("words", [
    "built island", "artificial island", "man-made island", "manmade island",
    "stone island", "reclaimed land", "land reclamation", "harbour platform",
    "stone platform", "fortress island", "sea fort", "a built island of stone",
    "an artificial island behind a sea wall"])
def test_the_built_island_words_are_understood_not_unread(words):
    reading = rb.read_description(words)
    assert reading["built_island"] is True
    assert reading["understood"] and not reading["unread"], reading["unread"]
    # Read in a saved region, they are built ground, as "manmade" always was.
    assert reading["hydrology"] == "sealed" and reading["kind"] == "Built ground"
    assert reading["wall"] == ""


@pytest.mark.parametrize("words, height", [
    ("built island", None), ("built island 6 m", 6.0), ("a built island 6m", 6.0),
    ("an artificial island raised 10 metres", 10.0),
    ("a sea fort standing 20 ft above the sea", 6.1),
    ("a stone island 300 m high", 120.0), ("a stone island 0.2 m", 1.0)])
def test_a_built_island_reads_its_height(words, height):
    reading = rb.read_description(words)
    assert reading["built_island_height_m"] == height
    assert not reading["unread"], reading["unread"]


def test_heights_and_walls_are_left_alone_without_a_built_island():
    reading = rb.read_description("raised 10 metres")
    assert reading["built_island_height_m"] is None
    assert "raised" in reading["unread"] and "metres" in reading["unread"]
    # "polder" is farmland below the sea behind dykes, not a paved platform.
    assert rb.read_description("a polder")["unread"] == ["polder"]
    # The examples built ground was always read from are read as they were.
    for words in ("a manmade city", "all stone, paved"):
        reading = rb.read_description(words)
        assert reading["kind"] == "Built ground" and reading["hydrology"] == "sealed"
        assert not reading["built_island"] and not reading["wall"]
    # A walled city stays built ground and also draws its wall round the edge
    # (owner, 29 October 2026).
    reading = rb.read_description("a walled stone city")
    assert reading["kind"] == "Built ground" and not reading["built_island"]
    assert reading["wall"] == "great_wall" and reading["walled_place"]
    region = {"shape": "rect", "lat": 10.0, "lon": 20.0, "lat_span_deg": 0.5,
              "lon_span_deg": 3.0}
    found = rb.additions(region, reading)
    assert found["keeps_region"] and found["wall_edit"]["points"][0] == found["wall_edit"]["points"][-1]
    assert rb.read_description("an unwalled village")["wall"] == ""


def test_the_reading_answers_with_the_island_over_the_shape():
    body = _read("a built island of stone", POLYGON)
    edit = body["built_island_edit"]
    assert edit["corners"] == HEXAGON and edit["height_m"] is None
    assert body["wall_edit"] is None and body["keeps_region"] is False
    assert "built island" in body["reading"] and "4 m above the sea" in body["reading"]
    assert "none is kept" in body["reading"] and "Kept as written" not in body["reading"]
    # More than an island: the region is kept as well, for the rest.
    body = _read("a sea fort 8 m with a temple where the old kings were crowned", POLYGON)
    assert body["built_island_edit"]["height_m"] == 8.0
    assert body["keeps_region"] is True and "kings" in body["unread"]
    assert "8 m above the sea" in body["reading"] and "kept as well" in body["reading"]


def test_a_circle_island_covers_the_circle():
    body = _read("built island", CIRCLE)
    corners = body["built_island_edit"]["corners"]
    assert len(corners) == rb.CIRCLE_CORNERS
    grid = Grid(720, 360, 6371.0)
    island = bi.island_mask(grid, {"mode": "built_island", "polygon": corners})
    region = rb.region_mask(grid, rb.normalise_region(dict(CIRCLE, text="built island")))
    overlap = (island & region).sum() / (island | region).sum()
    assert overlap > 0.97


def _preview(script):
    node = shutil.which("node")
    if not node:
        pytest.skip("node is required to exercise browser modules")
    module = ROOT / "web" / "sculpt-preview.js"
    source = f"const p = require({json.dumps(module.as_posix())});\n{script}"
    done = subprocess.run([node, "-e", source], capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


def test_the_record_is_the_one_the_built_island_tool_writes():
    """The Sculptor builds both from the same function: the tool from the
    corners drawn with it, the described region from the reading's."""
    edit = _read("built island 6 m", POLYGON)["built_island_edit"]
    out = _preview(f"""
      const drawn = {json.dumps(HEXAGON)};
      const edit = {json.dumps(edit)};
      process.stdout.write(JSON.stringify({{
        tool: p.builtIslandRecord(drawn, {{heightM: 6, name: 'Harbour Mole'}}),
        described: p.builtIslandRecord(edit.corners,
          {{heightM: edit.height_m ?? '', name: 'Harbour Mole'}}),
      }}));""")
    assert out["described"] == out["tool"]
    assert out["described"]["mode"] == "built_island" and out["described"]["height_m"] == 6
    assert bi.validate(out["described"])["height_m"] == 6.0


def test_the_editor_adds_the_tools_own_records():
    editor = (ROOT / "web" / "editor.js").read_text(encoding="utf-8")
    start = editor.index("async promptDescribedRegion(")
    prompt = editor[start:editor.index("async readRegionDescription(", start)]
    assert "this.addBuiltIsland(island.corners" in prompt
    assert "this.stageWall(wall.points" in prompt
    assert "reading.keeps_region === false" in prompt
    # The Wall tool stages through the same method.
    finish = editor[editor.index("  finishWall() {"):editor.index("  stageWall(points")]
    assert "this.stageWall(" in finish


@pytest.mark.parametrize("words, kind", [
    ("a wall", "great_wall"), ("the great wall", "great_wall"), ("a sea wall", "sea_wall"),
    ("a breakwater", "sea_wall"), ("an earthwork rampart", "earthwork"),
    ("ramparts", "earthwork")])
def test_the_wall_words_choose_the_wall_tools_kind(words, kind):
    reading = rb.read_description(words)
    assert reading["wall"] == kind and not reading["unread"]
    assert not reading["built_island"]


def test_a_long_shape_is_a_wall_along_it_and_a_round_one_a_wall_round_it():
    long = {"shape": "rect", "lat": 40.0, "lon": 100.0, "lat_span_deg": 0.5,
            "lon_span_deg": 12.0}
    body = _read("a great wall", long)
    assert body["wall_edit"] == {"points": [[94.0, 40.0], [106.0, 40.0]],
                                 "road_class": "great_wall"}
    assert body["keeps_region"] is False and "along the length" in body["reading"]
    body = _read("a city with walls", CIRCLE)
    points = body["wall_edit"]["points"]
    assert len(points) == rb.CIRCLE_CORNERS + 1 and points[0] == points[-1]
    assert "round the edge" in body["reading"]
    # The city is built ground, so the region is kept beside the wall.
    assert body["keeps_region"] is True
    # A built island's sea wall is its own, not a second wall.
    body = _read("a built island behind a sea wall", POLYGON)
    assert body["wall_edit"] is None and body["built_island_edit"]


def test_a_wall_line_is_one_the_wall_tool_lays():
    from world.walls import author_wall
    for region in (CIRCLE, POLYGON):
        wall = _read("ramparts", region)["wall_edit"]
        laid = author_wall({"id": "edit_w", "points": wall["points"],
                            "road_class": wall["road_class"]})
        assert laid is not None and laid["road_class"] == "earthwork"
        assert np.allclose(laid["points"], wall["points"])
