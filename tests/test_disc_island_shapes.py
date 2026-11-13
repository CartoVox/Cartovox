"""Islands drawn on a disc are the shapes drawn on the disc.

A disc world (world/disc_worlds.py) is its hidden globe's polar cap laid
flat on the equal-area plane round the pole. A Rectangle island dragged on
the disc was a box in the globe's latitude and longitude, so it came out as
a slice of a ring, and near the hub a corner landed far outside the box.
An island drawn on the disc now carries ``plane: "disc"`` (web/continent-
sculpt.js drawnRecord) and world/crisp_coasts.py builds it on the disc's
plane: these pin that the browser's record is the dragged box and that the
server raises the cells inside it, no more and no fewer.
"""
from __future__ import annotations

import json
import math
import shutil
import subprocess
from pathlib import Path

import numpy as np
import pytest

from world import crisp_coasts as cc
from world.frames import LAEAFrame
from world.override import apply_elevation_nudges
from world.sphere import Grid

ROOT = Path(__file__).resolve().parents[1]
NODE = shutil.which("node")
#: The owner's 3,000 km disc: its hidden globe's radius and grid.
RADIUS_KM = 1307.585
#: Boxes the verification dragged (km on the disc, x right, y up): one by
#: the rim and one round the hub.
RIM_BOX = (-147.0, 754.0, 180.0, 999.0)
HUB_BOX = (-229.0, -106.0, 139.0, 221.0)


def _grid():
    return Grid(360, 180, RADIUS_KM)


def _plane_of_cells(grid):
    return cc.disc_xy(grid.lat_deg[:, None], grid.lon_deg[None, :], RADIUS_KM)


def _box_record(box, **extra):
    x0, y0, x1, y1 = box
    corners = cc.disc_latlon(np.array([x0, x1, x1, x0]), np.array([y0, y0, y1, y1]), RADIUS_KM)
    middle = cc.disc_latlon(np.array([(x0 + x1) / 2]), np.array([(y0 + y1) / 2]), RADIUS_KM)[0]
    return {"mode": "island", "shape": "polygon", "plane": "disc", "crisp": True,
            "polygon": [{"lat": float(a), "lon": float(b)} for a, b in corners],
            "lat": float(middle[0]), "lon": float(middle[1]), "radius_km": 250,
            "delta_m": 1200, **extra}


def _in_box(x, y, box):
    x0, y0, x1, y1 = box
    return (x > x0) & (x < x1) & (y > y0) & (y < y1)


def test_the_disc_plane_is_the_disc_maps_own():
    frame = LAEAFrame(90.0, 0.0, 1.0, 1, 1, RADIUS_KM)
    lat, lon = np.array([60.0, 89.9, 21.0]), np.array([37.0, -170.0, 120.0])
    fx, fy = frame.forward_km(lat, lon)
    x, y = cc.disc_xy(lat, lon, RADIUS_KM)
    assert np.allclose(x, fx, atol=1e-9) and np.allclose(y, fy, atol=1e-9)
    back = cc.disc_latlon(x, y, RADIUS_KM)
    assert np.allclose(back[:, 0], lat) and np.allclose(back[:, 1], lon)


@pytest.mark.parametrize("box", [RIM_BOX, HUB_BOX])
@pytest.mark.parametrize("overwrite", [False, True])
def test_a_rectangle_on_the_disc_is_land_on_exactly_the_cells_in_the_box(box, overwrite):
    grid = _grid()
    x, y = _plane_of_cells(grid)
    sea = np.full((grid.h, grid.w), -3000.0)
    record = _box_record(box, **({"overwrite": True} if overwrite else {}))
    out = apply_elevation_nudges(grid, sea, [record])
    want = _in_box(x, y, box)
    assert want.sum() > 100
    assert np.array_equal(out > 0.0, want)
    assert np.array_equal(cc.island_mask(grid, record), want)
    # The box round the hub holds the hub: the outline is not refused for
    # going round the pole, as a latitude-and-longitude one would be.
    if box is HUB_BOX:
        assert want[0].all()


def test_a_rectangle_dragged_on_the_disc_is_the_box_in_the_browser_and_on_the_server():
    if not NODE:
        pytest.skip("node is required to exercise browser modules")
    frame = {"lat0": 90.0, "lon0": 0.0, "radius_km": RADIUS_KM, "cell_km": 3.16589,
             "width": 1010, "height": 1010, "x_min_km": -1598.776, "y_max_km": 1598.776}
    clicks = []
    for x, y in ((RIM_BOX[0], RIM_BOX[3]), (RIM_BOX[2], RIM_BOX[1])):
        lat, lon = cc.disc_latlon(np.array([x]), np.array([y]), RADIUS_KM)[0]
        clicks.append({"lat": float(lat), "lon": float(lon)})
    script = """
      require('./web/map-projection-laea.js');
      require('./web/sculpt-preview.js');
      const sculpt = require('./web/continent-sculpt.js');
      const settings = { islandShape: 'rectangle', size: 100, height: 1200, crisp: true };
      const disc = sculpt.drawnRecord('island', data.clicks, settings, { frame: data.frame }).record;
      const globe = sculpt.drawnRecord('island', data.clicks, settings).record;
      const round = sculpt.drawnRecord('island', data.clicks.slice(0, 1),
        { ...settings, islandShape: 'ring' }, { frame: data.frame }).record;
      process.stdout.write(JSON.stringify({ disc, globe, round }));
    """
    source = "const data = JSON.parse(require('fs').readFileSync(0, 'utf8'));\n" + script
    result = subprocess.run([NODE, "-e", source], input=json.dumps({"clicks": clicks, "frame": frame}),
                            cwd=ROOT, capture_output=True, text=True, check=True, timeout=60)
    out = json.loads(result.stdout)
    disc, globe, ring = out["disc"], out["globe"], out["round"]
    assert disc["plane"] == "disc" and disc["shape"] == "polygon" and len(disc["polygon"]) == 4
    assert ring["plane"] == "disc" and ring["shape"] == "ring"
    assert "plane" not in globe
    # Its corners are the dragged box's corners on the disc.
    lat = np.array([p["lat"] for p in disc["polygon"]])
    lon = np.array([p["lon"] for p in disc["polygon"]])
    x, y = cc.disc_xy(lat, lon, RADIUS_KM)
    assert sorted(np.round(x, 1)) == pytest.approx([-147.0, -147.0, 180.0, 180.0], abs=0.05)
    assert sorted(np.round(y, 1)) == pytest.approx([754.0, 754.0, 999.0, 999.0], abs=0.05)
    # The globe's box (the old record) had a corner 55 km off the box.
    gx, gy = cc.disc_xy([p["lat"] for p in globe["polygon"]],
                        [p["lon"] for p in globe["polygon"]], RADIUS_KM)
    assert np.hypot(gx - 180.0, gy - 999.0).min() > 50.0
    # Its middle and reach are measured on the disc.
    mx, my = cc.disc_xy(disc["lat"], disc["lon"], RADIUS_KM)
    assert float(mx) == pytest.approx(16.5, abs=0.05) and float(my) == pytest.approx(876.5, abs=0.05)
    assert disc["radius_km"] == pytest.approx(math.hypot(163.5, 122.5), abs=0.1)
    # The server builds the browser's record as the box.
    grid = _grid()
    cx, cy = _plane_of_cells(grid)
    land = apply_elevation_nudges(grid, np.full((grid.h, grid.w), -3000.0), [disc]) > 0.0
    assert np.array_equal(land, _in_box(cx, cy, RIM_BOX))


@pytest.mark.parametrize("shape", ["round", "ring"])
def test_a_round_island_and_a_ring_are_round_on_the_disc(shape):
    record = {"mode": "island", "shape": shape, "plane": "disc", "crisp": True, "lat": 40.0,
              "lon": 30.0, "radius_km": 200, "delta_m": 900}
    cx, cy = cc.disc_xy(40.0, 30.0, RADIUS_KM)
    loops = cc.loops(record, RADIUS_KM)
    reaches = [200.0] + ([100.0] if shape == "ring" else [])
    assert len(loops) == len(reaches)
    for (corners, _land), reach in zip(loops, reaches):
        x, y = cc.disc_xy(corners[:, 0], corners[:, 1], RADIUS_KM)
        assert np.allclose(np.hypot(x - cx, y - cy), reach, rtol=1e-9)
    # 50 degrees from the hub the globe's circle is an ellipse on the disc:
    # the old record's outline reached 0.91 to 1.10 of its radius there.
    old = cc.loops({k: v for k, v in record.items() if k != "plane"}, RADIUS_KM)[0][0]
    x, y = cc.disc_xy(old[:, 0], old[:, 1], RADIUS_KM)
    spread = np.hypot(x - cx, y - cy) / 200.0
    assert spread.min() < 0.95 and spread.max() > 1.05


def test_a_round_dome_is_round_on_the_disc():
    grid = _grid()
    x, y = _plane_of_cells(grid)
    dome = {"mode": "island", "plane": "disc", "lat": 30.0, "lon": 30.0, "radius_km": 150,
            "delta_m": 900}
    out = apply_elevation_nudges(grid, np.full((grid.h, grid.w), -3000.0), [dome])
    cx, cy = cc.disc_xy(30.0, 30.0, RADIUS_KM)
    distance = np.hypot(x - cx, y - cy)
    land = out > 0.0
    # Land out to one distance from the middle on the disc, within a cell.
    cell_km = math.pi * RADIUS_KM / grid.h
    assert distance[~land].min() - distance[land].max() > -cell_km
    assert distance[land].max() - distance[~land].min() < cell_km


def test_the_edge_on_the_disc_is_the_distance_to_the_drawn_line():
    record = _box_record(RIM_BOX)
    shapes = cc.edge_shapes([record], RADIUS_KM)
    assert [shape["plane"] for shape in shapes] == ["disc"]
    # Points 2 km inside and outside the box's top edge, and its middle.
    places = cc.disc_latlon(np.array([0.0, 0.0, 16.5]), np.array([997.0, 1001.0, 876.5]), RADIUS_KM)
    signed = cc.signed_distance_km(places[:, 0], places[:, 1], shapes[0], RADIUS_KM, 10.0)
    assert signed[0] == pytest.approx(2.0, abs=1e-6)
    assert signed[1] == pytest.approx(-2.0, abs=1e-6)
    assert np.isnan(signed[2])
    # A continent or region tile reads the plane from the task's edges.
    grid = _grid()
    land = apply_elevation_nudges(grid, np.full((grid.h, grid.w), -3000.0), [record]) > 0.0
    edges = {"shapes": [{"corners": np.asarray(shapes[0]["corners"]).tolist(), "land": True,
                         "off": [], "plane": "disc"}], "grid": [grid.h, grid.w],
             "radius_km": RADIUS_KM}
    z, tile_land, use = cc.tile_edges(np.zeros(3), np.zeros(3, dtype=bool), places[:, 0],
                                      places[:, 1], edges, 0.8)
    assert use.tolist() == [True, True, False]
    assert tile_land[:2].tolist() == [True, False]
    assert cc.agreement(grid.lat_deg, grid.lon_deg, land, shapes).all()


def test_a_disc_record_is_checked():
    assert cc.validate(_box_record(HUB_BOX))["plane"] == "disc"
    with pytest.raises(ValueError):
        cc.validate(_box_record(HUB_BOX, plane="globe"))
    bad = _box_record(HUB_BOX)
    bad["polygon"] = bad["polygon"][:2]
    with pytest.raises(ValueError):
        cc.validate(bad)


def _built_record(box, **extra):
    """A built island dragged as ``box`` on the disc, Straight edges on."""
    record = _box_record(box)
    return {"mode": "built_island", "polygon": record["polygon"], "plane": "disc",
            "crisp": True, "height_m": 6.0, "lat": record["lat"], "lon": record["lon"], **extra}


@pytest.mark.parametrize("box", [RIM_BOX, HUB_BOX])
def test_a_built_island_on_the_disc_is_paving_on_exactly_the_cells_in_the_box(box):
    from world import built_islands as bi
    grid = _grid()
    x, y = _plane_of_cells(grid)
    record = _built_record(box)
    out = apply_elevation_nudges(grid, np.full((grid.h, grid.w), -3000.0), [record])
    want = _in_box(x, y, box)
    assert want.sum() > 100
    assert np.array_equal(out > 0.0, want)
    assert np.allclose(out[want], 6.0)
    assert np.array_equal(bi.island_mask(grid, record), want)
    # Its middle is the box's on the disc, even round the hub.
    mx, my = cc.disc_xy(*bi.centre(record), RADIUS_KM)
    x0, y0, x1, y1 = box
    assert float(mx) == pytest.approx((x0 + x1) / 2, abs=1e-6)
    assert float(my) == pytest.approx((y0 + y1) / 2, abs=1e-6)


def test_a_built_island_with_straight_edges_is_its_drawn_wall_on_a_finer_map():
    grid = _grid()
    record = _built_record(RIM_BOX)
    shapes = cc.edge_shapes([record], RADIUS_KM)
    assert len(shapes) == 1 and shapes[0]["plane"] == "disc" and shapes[0]["height_m"] == 6.0
    # Without Straight edges its coast is left to the cells.
    assert cc.edge_shapes([{**record, "crisp": False}], RADIUS_KM) == []
    land = apply_elevation_nudges(grid, np.full((grid.h, grid.w), -3000.0), [record]) > 0.0
    edges = {"shapes": [{"corners": np.asarray(shapes[0]["corners"]).tolist(), "land": True,
                         "off": [], "plane": "disc", "height_m": 6.0}],
             "grid": [grid.h, grid.w], "radius_km": RADIUS_KM}
    # A 0.8 km tile across the box's top edge, both sides of it.
    fx, fy = np.meshgrid(np.arange(-140.0, 170.0, 0.8), np.arange(990.0, 1008.0, 0.8))
    places = cc.disc_latlon(fx.ravel(), fy.ravel(), RADIUS_KM)
    z, tile_land, use = cc.tile_edges(np.full(fx.size, -3000.0), np.zeros(fx.size, dtype=bool),
                                      places[:, 0], places[:, 1], edges, 0.8)
    near = use & (np.abs(fy.ravel() - 999.0) > 1e-6)
    assert near.sum() > 1000
    # Land exactly on its side of the drawn line, the paving at its height.
    assert np.array_equal(tile_land[near], fy.ravel()[near] < 999.0)
    assert np.allclose(z[near & tile_land], 6.0)
    assert (z[near & ~tile_land] < 0.0).all()
    assert cc.agreement(grid.lat_deg, grid.lon_deg, land, shapes).all()
    # Far from every edge, a tile inside it is paving all across, at its
    # height: no generated hill or hollow is left on it (a disc's interior
    # had both, and pockets of sea).
    mx, my = np.meshgrid(np.arange(-20.0, 60.0, 0.8), np.arange(860.0, 900.0, 0.8))
    inner = cc.disc_latlon(mx.ravel(), my.ravel(), RADIUS_KM)
    hills = np.where(np.arange(mx.size) % 2, 40.0, -30.0)
    z, tile_land, use = cc.tile_edges(hills, np.arange(mx.size) % 2 == 1, inner[:, 0], inner[:, 1],
                                      edges, 0.8)
    assert use.all() and tile_land.all() and np.allclose(z, 6.0)


def test_a_built_island_record_is_checked():
    from world import built_islands as bi
    params = bi.validate(_built_record(HUB_BOX))
    assert params["plane"] == "disc" and params["crisp"] is True
    for bad in ({"plane": "globe"}, {"crisp": "yes"}):
        with pytest.raises(ValueError):
            bi.validate(_built_record(HUB_BOX, **bad))


def test_a_built_rectangle_dragged_on_the_disc_is_the_box_in_the_browser_and_on_the_server():
    if not NODE:
        pytest.skip("node is required to exercise browser modules")
    from world import built_islands as bi
    frame = {"lat0": 90.0, "lon0": 0.0, "radius_km": RADIUS_KM}
    clicks = []
    for x, y in ((HUB_BOX[0], HUB_BOX[3]), (HUB_BOX[2], HUB_BOX[1])):
        lat, lon = cc.disc_latlon(np.array([x]), np.array([y]), RADIUS_KM)[0]
        clicks.append({"lat": float(lat), "lon": float(lon)})
    script = """
      require('./web/map-projection-laea.js');
      require('./web/sculpt-preview.js');
      const sculpt = require('./web/continent-sculpt.js');
      const settings = { builtShape: 'rectangle', builtHeight: 6, builtStraight: true };
      const disc = sculpt.drawnRecord('built_island', data.clicks, settings, { frame: data.frame }).record;
      const plain = sculpt.drawnRecord('built_island', data.clicks,
        { ...settings, builtStraight: false }).record;
      process.stdout.write(JSON.stringify({ disc, plain }));
    """
    source = "const data = JSON.parse(require('fs').readFileSync(0, 'utf8'));\n" + script
    result = subprocess.run([NODE, "-e", source], input=json.dumps({"clicks": clicks, "frame": frame}),
                            cwd=ROOT, capture_output=True, text=True, check=True, timeout=60)
    out = json.loads(result.stdout)
    disc, plain = out["disc"], out["plain"]
    assert disc["plane"] == "disc" and disc["crisp"] is True and len(disc["polygon"]) == 4
    # Off the disc a rectangle is a latitude-and-longitude box, and unticked
    # Straight edges is left out.
    assert "plane" not in plain and "crisp" not in plain and len(plain["polygon"]) == 4
    grid = _grid()
    x, y = _plane_of_cells(grid)
    out = apply_elevation_nudges(grid, np.full((grid.h, grid.w), -3000.0), [disc])
    assert np.array_equal(out > 0.0, _in_box(x, y, HUB_BOX))
    assert np.array_equal(bi.island_mask(grid, disc), _in_box(x, y, HUB_BOX))
