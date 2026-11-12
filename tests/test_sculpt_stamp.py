"""The heightmap stamp (world/sculpt_stamp.py) is the same landform in the
browser and in the rebuild, on the World map and on a continent's or a
region's fine cells.

The Sculptor paints a stamp the moment it is placed: on the World map with
`web/sculpt-engine.js` (the live layer), on a continent or region map with
`web/sculpt-ground-live.js`. Each is held to the rebuild's arithmetic
(`world.override.apply_elevation_nudges`, `world.continent_sculpt
.stroke_ground`) on the same ground, every built-in shape and every blend,
an image of the author's, turned, over a pole and the seam.
"""
from __future__ import annotations

import base64

import numpy as np
import pytest

from tests.test_sculpt_engine_parity import _assert_same, _browser as _world_browser, _world
from tests.test_sculpt_ground_live_parity import (CELL_KM, NODE, PLANET_KM, TOLERANCE_M,
                                                  _browser as _ground_browser, _ground)
from world import sculpt_stamp
from world.continent_sculpt import pin_stamp_level, stroke_ground, stroke_params
from world.override import apply_elevation_nudges
from world.sculpt_stroke import describe_stroke, stroke_mask, validate_stroke

needs_node = pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")


def _image(width=24, height=16):
    """A grayscale ramp with a bright spot: every pixel a different height."""
    r = np.arange(height)[:, None]
    c = np.arange(width)[None, :]
    pixels = 40 + 6 * c + 3 * r + 120 * np.exp(-((c - 16) ** 2 + (r - 5) ** 2) / 8.0)
    return sculpt_stamp.image_record(np.clip(pixels, 0, 255).astype(np.uint8), "spot.png")


def _stamp(shape="volcano", blend="add", lat=20.0, lon=-30.0, **extra):
    return {"mode": "stroke", "tool": "stamp", "path": [{"lat": lat, "lon": lon}],
            "radius_km": 900.0, "delta_m": 2200.0, "bearing_deg": 35.0, "hardness": 0.75,
            "strength": 0.9, "stamp_shape": shape, "stamp_blend": blend, **extra}


@needs_node
@pytest.mark.parametrize("shape", sculpt_stamp.SHAPES)
def test_every_built_in_stamp_is_the_same_landform_in_both_engines(shape):
    _assert_same([_stamp(shape)])


@needs_node
@pytest.mark.parametrize("blend", sculpt_stamp.BLENDS)
def test_every_blend_is_the_same_ground_in_both_engines(blend):
    # A crater: both a rim to raise and a bowl to cut, on a coast.
    _assert_same([_stamp("crater", blend, lat=8.0, lon=40.0, delta_m=-1800.0),
                  _stamp("crater", blend, lat=-15.0, lon=100.0)])


@needs_node
@pytest.mark.parametrize("where", [(84.0, 10.0), (12.0, 179.5), (-30.0, -179.0)])
def test_an_image_stamp_over_a_pole_and_the_seam_agrees(where):
    lat, lon = where
    _assert_same([_stamp("image", "replace", lat=lat, lon=lon, stamp_image=_image(),
                         bearing_deg=200.0),
                  _stamp("image", "add", lat=lat - 4.0, lon=lon, stamp_image=_image(8, 30))])


@needs_node
def test_land_only_kept_coast_and_a_pinned_level_agree_in_both_engines():
    _assert_same([_stamp("rift", "lower", affect="land", keep_coast=True),
                  _stamp("mesa", "raise", lat=-40.0, lon=60.0, base_m=-500.0),
                  _stamp("dune_field", "max", lat=40.0, lon=140.0, strength=0.4)])


@needs_node
def test_a_stamp_among_strokes_on_a_finer_grid_agrees():
    stroke = {"mode": "stroke", "tool": "raise", "radius_km": 300, "delta_m": 600,
              "path": [{"lat": 15, "lon": -40}, {"lat": 25, "lon": -20}]}
    _assert_same([stroke, _stamp("caldera", "replace"), _stamp("cirque", "min", lat=24.0)],
                 width=360, height=180)


def test_a_stamp_moves_the_ground_only_inside_its_square():
    grid, elevation = _world()
    op = _stamp("mesa", "add", bearing_deg=0.0, hardness=1.0, strength=1.0)
    out = apply_elevation_nudges(grid, elevation.copy(), [op])
    moved = np.abs(out - elevation) > 1e-9
    assert moved.any()
    # The square is within the mask every reader of a stroke uses (the local
    # rebuild's footprint among them), and the mask within the square's cap.
    mask = stroke_mask(grid, op)
    assert not (moved & ~mask).any()
    params = validate_stroke(op)
    distance = np.arccos(np.clip(grid.xyz @ np.array([
        np.cos(np.radians(20.0)) * np.cos(np.radians(-30.0)),
        np.cos(np.radians(20.0)) * np.sin(np.radians(-30.0)), np.sin(np.radians(20.0))]),
        -1.0, 1.0))
    assert distance[mask].max() <= sculpt_stamp.reach(params, grid.radius_km)
    # A full-strength mesa stands its full height on its middle.
    assert (out - elevation).max() == pytest.approx(2200.0, rel=1e-6)


def test_the_blends_do_what_they_say():
    grid = __import__("world.sphere", fromlist=["Grid"]).Grid(180, 90, 6371.0)
    ground = np.full((grid.h, grid.w), 300.0)
    ground[:, : grid.w // 2] = -400.0  # sea to the west of the meridian 0

    def change(blend, **extra):
        op = _stamp("crater", blend, lat=0.0, lon=0.0, strength=1.0, hardness=1.0, **extra)
        return apply_elevation_nudges(grid, ground.copy(), [op]) - ground

    add = change("add")
    assert add.min() < -1000.0 and add.max() > 300.0
    assert change("max").min() >= 0.0 and change("max").max() == pytest.approx(add.max())
    assert change("min").max() <= 0.0 and change("min").min() == pytest.approx(add.min())
    assert change("raise").min() >= 0.0
    assert change("lower").max() <= 0.0
    # Pinned to a level, replace makes the stamp's own surface there.
    pinned = change("replace", base_m=1000.0) + ground
    params = validate_stroke(_stamp("crater", "replace", lat=0.0, lon=0.0))
    middle = np.unravel_index(np.argmin(np.abs(grid.lat2d_deg) + np.abs(grid.lon2d_deg)),
                              ground.shape)
    u, v = sculpt_stamp.frame(params, grid.xyz[middle], grid.radius_km)
    assert pinned[middle] == pytest.approx(
        1000.0 + 2200.0 * float(sculpt_stamp.value(params, u, v)), abs=1e-6)


@pytest.mark.parametrize("bad, words", [
    ({"stamp_shape": "teapot"}, "shape"),
    ({"stamp_blend": "multiply"}, "blends"),
    ({"stamp_shape": "image"}, "needs its image"),
    ({"stamp_shape": "image", "stamp_image": {"width": 300, "height": 4, "data": ""}},
     "pixels a side"),
    ({"stamp_shape": "image", "stamp_image": {"width": 4, "height": 4,
                                              "data": base64.b64encode(b"abc").decode()}},
     "its own size"),
    ({"stamp_shape": "image", "stamp_image": {"width": 4, "height": 4, "data": "%%%"}},
     "not readable"),
    ({"path": [{"lat": 1, "lon": 1}, {"lat": 2, "lon": 2}]}, "one centre"),
    ({"bearing_deg": "north"}, "turn"),
    ({"base_m": float("nan")}, "level"),
])
def test_a_bad_stamp_is_refused(bad, words):
    with pytest.raises(ValueError, match=words):
        validate_stroke({**_stamp(), **bad})


def test_the_edit_list_names_the_stamp():
    assert describe_stroke(_stamp("ridge_spur"), 6371.0) == \
        "stamp · ridge spur · 1,800 km across · add · 2,200 m"
    assert "spot.png" in describe_stroke(_stamp("image", stamp_image=_image()), 6371.0)


# -- continent and region maps ------------------------------------------------

def _fine(shape="volcano", blend="add", **extra):
    return {"tool": "stamp", "path": [{"lat": 40.0, "lon": 10.6}], "radius_km": 70.0,
            "delta_m": 900.0, "bearing_deg": 120.0, "hardness": 0.7, "strength": 1.0,
            "stamp_shape": shape, "stamp_blend": blend, **extra}


FINE = ([_fine(shape) for shape in sculpt_stamp.SHAPES]
        + [_fine("crater", blend) for blend in sculpt_stamp.BLENDS]
        + [_fine("image", "replace", stamp_image=_image()),
           _fine("atoll", "raise", base_m=-200.0, affect="sea"),
           _fine("butte", "add", radius_km=14.0, made_on={"map": "region"})])


@needs_node
@pytest.mark.parametrize("operation", FINE, ids=lambda op: f"{op['stamp_shape']}-{op['stamp_blend']}")
def test_a_stamp_on_a_continent_or_region_is_painted_as_it_is_measured(operation):
    z, lat, lon, reached = _ground()
    minimum = 0.1 if operation.get("made_on") else 5.0
    [browser] = _ground_browser(z, lat, lon, reached, [operation], minimum)
    params = stroke_params({**operation, "mode": "stroke"}, PLANET_KM)
    python = stroke_ground(params, z, lat, lon, CELL_KM, reached=reached)
    assert browser is not None
    assert np.abs(python - z).max() > 0.01, "the stamp moves ground on the test patch"
    assert np.max(np.abs(browser - python)) <= TOLERANCE_M
    assert np.array_equal(browser[~reached], z[~reached])


def test_a_continent_stamp_keeps_the_level_it_was_placed_on():
    """Measured on a tile's share of the stamp, its level would differ from
    tile to tile; the fold pins the whole stamp's level in its record."""
    z, lat, lon, reached = _ground()
    raw = _fine("mesa", "replace")
    params = stroke_params({**raw, "mode": "stroke"}, PLANET_KM)
    pinned_raw, pinned = pin_stamp_level(raw, params, z, lat, lon, reached)
    assert pinned_raw["base_m"] == pinned["base_m"]
    whole = stroke_ground(pinned, z, lat, lon, CELL_KM, reached=reached)
    # Kept to the millimetre, the level is the one measured each time.
    assert np.abs(whole - stroke_ground(params, z, lat, lon, CELL_KM, reached=reached)).max() < 1e-3
    # Laid in two halves, the pinned stamp is the whole stamp.
    half = z.shape[1] // 2
    parts = np.concatenate([
        stroke_ground(pinned, z[:, :half], lat[:, :half], lon[:, :half], CELL_KM,
                      reached=reached[:, :half]),
        stroke_ground(pinned, z[:, half:], lat[:, half:], lon[:, half:], CELL_KM,
                      reached=reached[:, half:])], axis=1)
    assert np.abs(parts - whole).max() < 1e-9
    # An adding stamp needs no level.
    adding = _fine("mesa", "add")
    assert "base_m" not in pin_stamp_level(adding, stroke_params({**adding, "mode": "stroke"},
                                                                 PLANET_KM), z, lat, lon,
                                           reached)[0]
