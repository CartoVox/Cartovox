"""Crisp island edges (world/crisp_coasts.py): the coast is the shape drawn.

A tester asked for an island with "perfectly straight lines" where every map
gave its coast the natural wobble. These pin the record, the cells it raises,
the hold through a rebuild, and that each finer drawing -- the HD region, a
continent tile, an export's trace -- lays its coast on the drawn line.
"""
from __future__ import annotations

import math

import numpy as np
import pytest

from world import crisp_coasts as cc
from world.override import apply_elevation_nudges
from world.sphere import Grid

SQUARE = [{"lat": 13.0, "lon": 17.0}, {"lat": 13.0, "lon": 23.0},
          {"lat": 7.0, "lon": 23.0}, {"lat": 7.0, "lon": 17.0}]


def _square(**extra):
    return {"mode": "island", "shape": "polygon", "polygon": [dict(p) for p in SQUARE],
            "delta_m": 1200, "lat": 10.0, "lon": 20.0, "radius_km": 500, "crisp": True,
            "id": "edit_crispsquare1", **extra}


def _sea(grid):
    rng = np.random.default_rng(3)
    return np.full((grid.h, grid.w), -3200.0) + rng.normal(0.0, 80.0, (grid.h, grid.w))


def test_the_record_fields_are_checked():
    assert cc.validate(_square())["shape"] == "polygon"
    assert cc.validate({"mode": "island", "shape": "ring", "inner_share": 0.4})["inner_share"] == 0.4
    for bad in ({"shape": "star"}, {"shape": "ring", "inner_share": 0.95},
                {"shape": "polygon", "polygon": SQUARE[:2]}, {"crisp": "yes"}):
        with pytest.raises(ValueError):
            cc.validate({"mode": "island", **bad})


def test_a_round_island_without_a_crisp_edge_is_the_old_dome():
    """Nothing here runs for the default record: the dome is cell for cell
    what it was, so a world without a crisp island saves the same bytes."""
    assert not cc.is_outlined({"mode": "island", "radius_km": 400})
    assert not cc.is_outlined({"mode": "island", "shape": "round", "crisp": False})
    assert cc.is_outlined({"mode": "island", "crisp": True})
    assert cc.is_outlined({"mode": "island", "shape": "ring"})
    assert cc.crisp_islands([{"mode": "island", "radius_km": 400}]) == []
    grid = Grid(180, 90, 6371.0)
    z = _sea(grid)
    assert cc.hold(grid, [{"mode": "island", "radius_km": 400}], z, None) is None


def test_a_square_island_is_land_on_exactly_the_cells_it_holds():
    grid = Grid(360, 180, 6371.0)
    out = apply_elevation_nudges(grid, _sea(grid), [_square()])
    land = out > 0.0
    inside = cc.island_mask(grid, _square())
    assert np.array_equal(land, inside)
    rows, cols = np.nonzero(land)
    assert (grid.lat_deg[rows].min(), grid.lat_deg[rows].max()) == (7.5, 12.5)
    assert (grid.lon_deg[cols].min(), grid.lon_deg[cols].max()) == (17.5, 22.5)
    # A low clean shore at the edge, the summit furthest from it.
    assert out[land].min() >= cc.SHORE_M - 1e-9
    assert out.max() == pytest.approx(1200.0)
    # The ring of cells outside stands on the shelf, still sea; beyond it the
    # sea floor is untouched: no apron of shallows past the drawn line.
    shelf = cc._grown(inside) & ~inside
    assert np.all(out[shelf] >= cc.SHELF_M) and np.all(out[shelf] < 0.0)
    assert np.array_equal(out[~cc._grown(inside)], _sea(grid)[~cc._grown(inside)])


def test_a_ring_has_its_lagoon_and_a_round_crisp_outline_is_a_circle():
    grid = Grid(360, 180, 6371.0)
    ring = {"mode": "island", "shape": "ring", "crisp": True, "lat": -20.0, "lon": -40.0,
            "radius_km": 900, "delta_m": 800}
    out = apply_elevation_nudges(grid, _sea(grid), [ring])
    row = int(np.argmin(np.abs(grid.lat_deg + 20.0)))
    col = int(np.argmin(np.abs(grid.lon_deg + 40.0)))
    assert out[row, col] < 0.0 and (out > 0.0).sum() > 40
    loops = cc.loops(ring, grid.radius_km)
    assert [land for _corners, land in loops] == [True, False]
    corners = loops[0][0]
    assert len(corners) == cc.ROUND_CORNERS
    # Every corner of the outline is the radius from the centre on the ground.
    lat, lon = np.radians(corners[:, 0]), np.radians(corners[:, 1])
    c_lat, c_lon = math.radians(-20.0), math.radians(-40.0)
    cos_d = (np.sin(lat) * math.sin(c_lat)
             + np.cos(lat) * math.cos(c_lat) * np.cos(lon - c_lon))
    assert np.allclose(np.arccos(np.clip(cos_d, -1, 1)) * 6371.0, 900.0, rtol=1e-9)


def test_the_edge_is_held_through_the_rebuild_passes():
    grid = Grid(360, 180, 6371.0)
    out = apply_elevation_nudges(grid, _sea(grid), [_square()])
    held = cc.hold(grid, [_square()], out, None)
    inside = cc.island_mask(grid, _square())
    rim = inside & cc._grown(~inside)
    beside = cc._grown(inside) & ~inside
    assert np.array_equal(held.mask, rim | beside)
    worn = out - 500.0
    held.restore(worn)
    assert np.array_equal(worn > 0.0, inside | (out - 500.0 > 0.0) & ~(rim | beside))
    # A disabled crisp island holds nothing.
    assert cc.hold(grid, [_square(enabled=False)], out, None) is None


def test_signed_distance_is_the_distance_to_the_drawn_line():
    shape = {"corners": np.array([[13.0, 17.0], [13.0, 23.0], [7.0, 23.0], [7.0, 17.0]]),
             "land": True}
    k = math.pi * 6371.0 / 180.0
    lat = np.array([10.0, 13.0 - 0.1, 13.0 + 0.1, 10.0])
    lon = np.array([20.0, 20.0, 20.0, 40.0])
    signed = cc.signed_distance_km(lat, lon, shape, 6371.0, 50.0)
    assert np.isnan(signed[0]) and np.isnan(signed[3])
    assert signed[1] == pytest.approx(0.1 * k)
    assert signed[2] == pytest.approx(-0.1 * k)
    lagoon = dict(shape, land=False)
    assert cc.signed_distance_km(lat, lon, lagoon, 6371.0, 50.0)[1] == pytest.approx(-0.1 * k)


def test_crisp_heights_ramp_straight_through_the_edge():
    signed = np.array([np.nan, -30.0, -5.0, 0.0, 5.0, 30.0])
    z = np.array([7.0, 100.0, 100.0, -50.0, -50.0, 3.0])
    out = cc.crisp_heights(z, signed, 10.0)
    assert out[0] == 7.0
    assert out[2] == pytest.approx(-cc.RAMP_M_PER_CELL / 2)
    assert out[4] == pytest.approx(cc.RAMP_M_PER_CELL / 2)
    assert out[3] == 0.0
    assert out[1] <= -cc.SHORE_M and out[5] >= cc.SHORE_M


def _frame(result):
    """The reported window's place, for a window drawn without edges."""
    north, south, west, east = result["bounds"]
    height, width = result["land"].shape
    from world import downscale as ds
    rows = round(180.0 / ((north - south) / height * result["scale"]))
    lat_step, lon_step = 180.0 / rows, 360.0 / (2 * rows)
    row0 = int(math.floor((90.0 - north) / lat_step)) - ds.MARGIN_CELLS
    col0 = int(math.floor((west + 180.0) / lon_step)) - ds.MARGIN_CELLS
    scale = result["scale"]
    return {"north": 90.0 - (row0 + ds.MARGIN_CELLS) * lat_step,
            "west": -180.0 + (col0 + ds.MARGIN_CELLS) * lon_step,
            "dlat": lat_step / scale, "dlon": lon_step / scale}


def _trace_deviation(result, edges, factor):
    """The HD region's drawn coast against the drawn square: (max, mean) km."""
    import cv2

    from world import downscale as ds
    from world.map_tiles import _contours, _sign_field
    land = result["land"]
    sign = cv2.resize(_sign_field(land, wrap=False), (land.shape[1] * factor, land.shape[0] * factor),
                      interpolation=cv2.INTER_CUBIC)
    if result.get("crisp_edges"):
        sign = ds._crisp_sign(result, sign, factor)
    deviations = []
    frame = result["crisp_frame"] or _frame(result)
    for points in _contours(sign, 0.0):
        lon = frame["west"] + (points[:, 0] + 0.5) / factor * frame["dlon"]
        lat = frame["north"] - (points[:, 1] + 0.5) / factor * frame["dlat"]
        keep = (lat > 5) & (lat < 15) & (lon > 15) & (lon < 25)
        if keep.any():
            deviations.append(np.abs(cc.signed_distance_km(lat[keep], lon[keep], edges[0],
                                                           6371.0, 500.0)))
    found = np.concatenate(deviations)
    return float(found.max()), float(found.mean())


def test_the_hd_region_draws_the_square_as_drawn():
    from world import downscale as ds
    grid = Grid(720, 360, 6371.0)
    out = apply_elevation_nudges(grid, _sea(grid), [_square()])
    fields = {"elevation": out, "land": (out > 0.0).astype(float)}
    edges = cc.edge_shapes([_square()], 6371.0)
    result = ds.downscale_window(fields, bounds=(16.0, 4.0, 14.0, 26.0), scale=8, seed=5,
                                 planet_radius_km=6371.0, edges=edges)
    worst, mean = _trace_deviation(result, edges, 4)
    assert worst < 0.05 and mean < 0.01
    # Without the edges the same window wobbles kilometres off the line.
    plain = ds.downscale_window(fields, bounds=(16.0, 4.0, 14.0, 26.0), scale=8, seed=5,
                                planet_radius_km=6371.0)
    assert plain.get("crisp_edges") is None
    worst, mean = _trace_deviation(plain, edges, 4)
    assert worst > 5.0
    summary = ds.summarise(result)
    assert not any(key.startswith("crisp_") for key in summary)


def test_a_window_without_a_crisp_edge_is_the_same_arrays():
    from world import downscale as ds
    grid = Grid(360, 180, 6371.0)
    island = {"mode": "island", "lat": 10.0, "lon": 20.0, "radius_km": 500, "delta_m": 1200}
    out = apply_elevation_nudges(grid, _sea(grid), [island])
    fields = {"elevation": out, "land": (out > 0.0).astype(float)}
    one = ds.downscale_window(fields, bounds=(18.0, 2.0, 12.0, 28.0), scale=4, seed=5,
                              planet_radius_km=6371.0)
    two = ds.downscale_window(fields, bounds=(18.0, 2.0, 12.0, 28.0), scale=4, seed=5,
                              planet_radius_km=6371.0, edges=[])
    for name in ("elevation", "land", "is_river"):
        assert np.array_equal(one[name], two[name])


def test_a_continent_tile_lays_its_coast_on_the_edge():
    grid = Grid(360, 180, 6371.0)
    out = apply_elevation_nudges(grid, _sea(grid), [_square()])
    land = out > 0.0
    shapes = cc.edge_shapes([_square()], 6371.0)
    lat = np.linspace(14.0, 6.0, 161)[:, None] * np.ones((1, 161))
    lon = np.ones((161, 1)) * np.linspace(16.0, 24.0, 161)[None, :]
    edges = {"shapes": [{"corners": s["corners"].tolist(), "land": s["land"], "off": []}
                        for s in shapes], "grid": [180, 360], "radius_km": 6371.0}
    z = np.where(lat > 99, 0.0, np.random.default_rng(1).normal(0.0, 300.0, lat.shape))
    tile_z, tile_land, use = cc.tile_edges(z, z > 0, lat, lon, edges, 5.5)
    assert use is not None and use.any()
    signed = cc.signed_distance_km(lat, lon, shapes[0], 6371.0, 500.0)
    assert np.array_equal(tile_land[use], signed[use] > 0.0)
    assert np.array_equal(tile_z[use] > 0.0, signed[use] > 0.0)
    # Where the world disagrees with the edge, the tile keeps its own coast.
    edges["shapes"][0]["off"] = np.flatnonzero(cc._grown(cc._grown(land))).tolist()
    assert cc.tile_edges(z, z > 0, lat, lon, edges, 5.5)[2] is None


def test_the_drawn_shapes_carry_the_outline_to_the_tiles(tmp_path):
    import json

    from world.map_tiles import _drawn_shapes
    (tmp_path / "overrides.json").write_text(json.dumps({"elevation_nudges": [_square()]}))
    (tmp_path / "world_config.json").write_text(json.dumps({"radius_km": 6371.0}))
    grid = Grid(360, 180, 6371.0)
    out = apply_elevation_nudges(grid, _sea(grid), [_square()])
    shapes = _drawn_shapes(str(tmp_path), out > 0.0)
    assert len(shapes) == 1 and shapes[0]["land"]
    assert np.all(shapes[0]["agree"] == 1.0)
