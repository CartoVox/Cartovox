"""Cutaway block (world/cutaway.py): the block's geometry, the layers read
along its faces from a small made-up world, and the drawing's files."""

import json
import math

import numpy as np
import pytest

from world import cutaway
from world.terrain_profile import arc_km


def _world(tmp_path):
    """A half-degree world: ocean to the west of 0 E, a continent east of it
    with a range at 10 E, an ice cap north of 20 N, an aquifer under the
    plain east of 20 E and a subduction boundary along the coast."""
    height, width = 360, 720
    lat = 90.0 - (np.arange(height) + 0.5) * 0.5
    lon = -180.0 + (np.arange(width) + 0.5) * 0.5
    LAT, LON = np.meshgrid(lat, lon, indexing="ij")
    land = (LON > 0.0) & (LON < 40.0) & (np.abs(LAT) < 30.0)
    elevation = np.where(land, 300.0, -4500.0).astype(np.float32)
    elevation[land & (np.abs(LON - 10.0) < 2.0)] = 3500.0
    ice = np.where(land & (LAT > 20.0), 800.0, 0.0).astype(np.float32)
    boundary = np.where((np.abs(LON - 0.25) < 0.3) & (np.abs(LAT) < 30.0), 2, 0).astype(np.int8)
    aquifer = np.where(land & (LON > 20.0), 3, -1).astype(np.int16)
    age = np.where(land, 1500.0, 80.0).astype(np.float32)
    np.savez(tmp_path / "world_data.npz", elevation=elevation, land=land,
             lake=np.zeros_like(land), lake_depth_m=np.zeros_like(elevation),
             ice_thickness_m=ice, soil_depth_m=np.where(land, 1.0, 0.0).astype(np.float32),
             biome_id=np.where(land, 8, 0).astype(np.int16),
             bedrock_id=np.where(land, 3, 0).astype(np.int16),
             continental_crust=land, surface_crust_age_myr=age,
             plate_id=np.where(LON > 0.0, 1, 2).astype(np.int16), boundary_type=boundary,
             plate_velocity_east=np.where(LON > 0.0, -0.001, 0.002).astype(np.float32),
             plate_velocity_north=np.zeros_like(elevation),
             aquifer_id=aquifer, aquifer_thickness_m=np.where(aquifer >= 0, 300.0, 0.0).astype(np.float32),
             depth_to_water_m=np.where(land, 40.0, 0.0).astype(np.float32),
             wind_u=np.full_like(elevation, -6.0), wind_v=np.zeros_like(elevation),
             precip_annual=np.where(LON > 10.0, 1400.0, 300.0).astype(np.float32),
             is_river=np.zeros_like(land))
    (tmp_path / "world_config.json").write_text(json.dumps({"radius_km": 6371.0}))
    return str(tmp_path)


def test_a_line_block_runs_back_from_its_front_edge():
    frame = cutaway.block_frame([(0.0, -10.0), (0.0, 30.0)], False, 6371.0)
    assert frame["kind"] == "line"
    assert frame["length_km"] == pytest.approx(40 * 111.19, rel=0.01)
    assert frame["width_km"] == pytest.approx(0.4 * frame["length_km"])
    # The front edge is the line itself, end to end.
    lat, lon = frame["place"](np.array([0.0, 0.5, 1.0]), 0.0)
    assert np.allclose(lat, 0.0, atol=1e-6) and np.allclose(lon, [-10.0, 10.0, 30.0], atol=1e-6)
    # The back runs to the line's left (north of an eastward line), the
    # block's own width away.
    back_lat, back_lon = frame["place"](0.0, 1.0)
    assert float(back_lat) > 0.0
    assert arc_km((0.0, -10.0), (float(back_lat), float(back_lon)), 6371.0) == pytest.approx(frame["width_km"], rel=1e-3)


def test_a_box_is_cut_on_its_bounds_and_lines_too_long_or_short_are_refused():
    frame = cutaway.block_frame([(10.0, 5.0), (20.0, 5.0), (20.0, 15.0), (10.0, 15.0)], True, 6371.0)
    assert frame["kind"] == "box"
    assert frame["width_km"] == pytest.approx(10 * 111.19, rel=0.01)
    assert frame["length_km"] == pytest.approx(10 * 111.19 * math.cos(math.radians(15.0)), rel=0.01)
    lat, lon = frame["place"](np.array([0.0, 1.0]), np.array([0.0, 1.0]))
    assert np.allclose(lat, [10.0, 20.0]) and np.allclose(lon, [5.0, 15.0])
    with pytest.raises(ValueError):
        cutaway.block_frame([(0.0, 0.0), (0.0, 0.001)], False, 6371.0)
    with pytest.raises(ValueError):
        cutaway.block_frame([(0.0, 0.0), (0.0, 120.0)], False, 6371.0)


def test_the_faces_meet_the_top_face_and_the_exaggeration_holds():
    scale = cutaway.Scale(50, 5.0, 2.0)
    # Fifty times above the measured depth, two times below it, and continuous.
    assert float(scale(3.0)) == pytest.approx(150.0)
    assert float(scale(-5.0)) == pytest.approx(-250.0)
    assert float(scale(-15.0)) == pytest.approx(-250.0 - 20.0)
    view = cutaway.Projection(1000.0, 400.0, scale)
    # The front face's right edge is the side face's front edge.
    front = view.face("front", np.array([1000.0]), np.array([-80.0]))
    side = view.face("side", np.array([0.0]), np.array([-80.0]))
    assert np.allclose(np.ravel(front), np.ravel(side))
    # The top face's corners sit on the faces' top edges.
    flat = lambda pair: np.ravel(np.asarray(pair, float))
    assert np.allclose(flat(view.point(1000.0, 400.0, 10.0)), flat(view.face("side", np.array([400.0]), np.array([10.0]))))
    assert np.allclose(flat(view.point(250.0, 0.0, 10.0)), flat(view.face("front", np.array([250.0]), np.array([10.0]))))
    # The depth axis recedes up and to the right.
    x, y = view.point(0.0, 400.0, 0.0)
    assert float(x) > 0.0 and float(y) > 0.0


def test_the_layers_along_the_front_face_come_from_the_saved_cells(tmp_path):
    world = _world(tmp_path)
    reading = cutaway.read_block(world, "0,-20;0,35")
    front = reading["faces"]["front"]
    section, s = front["section"], front["s_km"]
    sea = s < 20 * 111.19 - 30.0
    assert not section["land"][sea].any() and section["land"][s > 22 * 111.19].all()
    # The sea is read at its surface, its floor kept.
    assert np.all(section["top_m"][sea] == 0.0) and np.all(section["ground_m"][sea] < -4000.0)
    # The range stands at 10 E, its continental crust thick beneath it.
    peak = int(np.argmax(section["top_m"]))
    assert 28 * 111.19 < s[peak] < 32 * 111.19
    crust = front["crust"]
    plain = int(np.argmin(np.abs(s - 25 * 111.19)))
    assert crust["moho_km"][peak] < crust["moho_km"][plain] < -30.0
    # Oceanic crust is thin under the sea floor.
    assert crust["moho_km"][5] == pytest.approx(section["ground_m"][5] / 1000.0 - 7.0, abs=1.0)
    assert section["aquifer"][s > 42 * 111.19].all() and not section["aquifer"][sea].any()
    # The subduction boundary at the coast dips toward the continent.
    rows = front["boundaries"]
    assert [row["kind"] for row in rows] == [cutaway.SUBDUCT]
    assert rows[0]["dip"] == 1
    assert rows[0]["km"] == pytest.approx(20.25 * 111.19, abs=60.0)
    # The ice cap is read on the side face, north of 20 N, at the east end.
    side = reading["faces"]["side"]["section"]
    assert (side["ice_m"][side["lat"] > 21.0] > 700.0).all()
    assert not (side["ice_m"][side["lat"] < 19.0] > 0.0).any()
    summary = cutaway.describe(reading)
    assert summary["boundaries"] == ["Subduction zone"] and summary["ice"] and summary["aquifers"]
    assert summary["suggested_depth_km"] in cutaway.DEPTHS_KM


def test_the_block_draws_in_every_format_and_checks_its_options(tmp_path):
    reading = cutaway.read_block(_world(tmp_path), "0,-10;0,30")
    svg = cutaway.draw(reading, fmt="svg", depth_km=100, exaggeration=50, title="Over the range")
    assert svg.lstrip().startswith(b"<?xml") and b"<svg" in svg and b"Over the range" in svg
    assert b"Subducting slab" in svg and b"Water table" in svg and b"Magma chamber" in svg
    assert cutaway.draw(reading, fmt="png").startswith(b"\x89PNG")
    assert cutaway.draw(reading, fmt="pdf").startswith(b"%PDF")
    bare = cutaway.draw(reading, fmt="svg", layers="geology")
    assert b"Water table" not in bare and b"Subducting slab" not in bare
    assert b"Subduction zone" in cutaway.draw(reading, fmt="svg", layers="faults,labels")
    for bad in ({"exaggeration": 7}, {"depth_km": 3}, {"layers": "geology,lava"}):
        with pytest.raises(ValueError):
            cutaway.draw(reading, **bad)
    with pytest.raises(ValueError):
        cutaway.draw(reading, fmt="gif")


def test_the_route_reads_and_draws_a_box(tmp_path):
    from studio_routes.map_measurements import get_cutaway_block
    world = _world(tmp_path)
    path = ["5,25;15,25;15,35;5,35"]
    found = get_cutaway_block("w", world, {"path": path, "closed": ["1"]}, {})
    assert found.status == 200 and found.body["shape"] == "box"
    drawn = get_cutaway_block("w", world, {"path": path, "closed": ["1"], "format": ["svg"],
                                           "depth_km": ["20"], "lang": ["de"]}, {})
    assert drawn.content_type == "image/svg+xml" and b"Grundwasserspiegel" in drawn.body
    refused = get_cutaway_block("w", world, {"path": ["1,1"]}, {})
    assert refused.status == 400


def test_the_dialog_asks_for_the_block_with_its_options():
    from node_helpers import WEB, run_commonjs
    result = run_commonjs(WEB / "cutaway-block.js", """
      const line = {name: 'Old road', points: [{lat: 10, lon: 10}, {lat: 12.5, lon: 14.25}]};
      const box = {...line, closed: true, points: [...line.points, {lat: 9, lon: 15}]};
      return {
        plain: api.blockQuery(line),
        box: api.blockQuery(box),
        drawn: api.blockQuery(line, {format: 'svg', depth: 50, exaggeration: 20, layers: ['geology', 'faults']}),
        bare: api.blockQuery(line, {format: 'png', depth: 5, exaggeration: 1, layers: []}),
        layers: api.LAYERS.map(row => row[0]),
      };
    """)
    assert result["plain"] == "path=10.00000%2C10.00000%3B12.50000%2C14.25000"
    assert result["box"].endswith("&closed=1")
    assert "&format=svg&depth_km=50&exaggeration=20&layers=geology%2Cfaults" in result["drawn"]
    assert "title=Old%20road" in result["drawn"]
    assert "&layers=none" in result["bare"]
    assert result["layers"] == list(cutaway.LAYERS)
