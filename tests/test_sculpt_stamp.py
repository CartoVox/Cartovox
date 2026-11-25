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


# -- the landforms' list, and the ones that hold water ------------------------

def _browser_catalogue():
    import json
    import subprocess
    from pathlib import Path
    web = Path(__file__).resolve().parents[1] / "web"
    source = f"""
      const preview = require({json.dumps((web / 'sculpt-preview.js').as_posix())});
      const engine = require({json.dumps((web / 'sculpt-engine.js').as_posix())});
      process.stdout.write(JSON.stringify({{
        preview: preview.STAMP_SHAPES, engine: engine.STAMP_SHAPES,
        info: preview.STAMP_SHAPE_INFO, groups: preview.STAMP_GROUPS,
        markup: preview.stampOptionsMarkup(key => key, text => text),
        usual: preview.stampUsualSettings('cenote', 1500, 300),
        world: preview.stampUsualSettings('cenote', 1500, 300, false),
      }}));
    """
    done = subprocess.run([NODE, "-e", source], capture_output=True, text=True, timeout=30)
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


@needs_node
def test_every_landform_is_listed_once_named_and_noted_in_every_language():
    import csv
    from pathlib import Path
    found = _browser_catalogue()
    assert tuple(found["preview"]) == sculpt_stamp.SHAPES == tuple(found["engine"])
    listed = [shape for group in found["groups"] for shape in group["shapes"]]
    assert sorted(listed) == sorted(sculpt_stamp.SHAPES) and len(listed) == len(set(listed))
    assert found["markup"].count("<option") == len(sculpt_stamp.SHAPES)
    assert found["markup"].count("<optgroup") == len(found["groups"])
    tsv = Path(__file__).resolve().parents[1] / "tools/localisation/messages.tsv"
    with tsv.open(encoding="utf-8", newline="") as handle:
        said = {row["English"]: row for row in csv.DictReader(
            handle, delimiter="\t", quoting=csv.QUOTE_NONE)}
    words = [group["label"] for group in found["groups"]]
    for shape in sculpt_stamp.SHAPES:
        info = found["info"][shape]
        assert len(info["note"].split()) <= 15, shape
        low, high = info["sizeKm"]
        assert 0 < low < high and 0 < info["heightM"][0] < info["heightM"][1], shape
        words += [info["label"], info["note"]]
    for word in words + ["Usually {low} to {high} across."]:
        assert word in said and all(said[word][lang] for lang in ("de", "fr", "es", "pt", "pl")), word
    # A cenote chosen is a cenote's depth, and its size on a fine map only.
    assert found["usual"] == {"heightM": 120, "sizeKm": 0.5}
    assert found["world"] == {"heightM": 120, "sizeKm": 300}


def test_the_new_landforms_have_their_shapes():
    def at(shape, u, v):
        params = {"stamp_shape": shape, "stamp_pixels": None}
        return float(sculpt_stamp.value(params, np.array([u]), np.array([v]))[0])

    # Pits and bowls sink below the ground round them, mounds rise.
    for shape in ("cenote", "blue_hole", "maar", "salt_flat", "canyon"):
        assert at(shape, 0.0, 0.0) <= -0.6 and abs(at(shape, 0.95, 0.95)) < 0.05, shape
    for shape in ("tepui", "inselberg", "cinder_cone", "volcano"):
        assert at(shape, 0.0, 0.3) > 0.5 and abs(at(shape, 0.95, 0.95)) < 0.05, shape
    # A cinder cone and a crater lake have a crater in their summit.
    assert at("cinder_cone", 0.0, 0.0) < at("cinder_cone", 0.0, 0.2)
    assert at("crater_lake", 0.0, 0.0) < 0.0 < at("crater_lake", 0.0, 0.38)
    # A tepui's wall is sheerer than a mesa's.
    assert at("tepui", 0.0, 0.5) - at("tepui", 0.0, 0.56) > at("mesa", 0.0, 0.55) - at("mesa", 0.0, 0.61)
    # A tombolo's bar is low between the shore and its island.
    assert 0.1 < at("tombolo", 0.0, -0.6) < 0.3 < 0.9 < at("tombolo", 0.0, 0.5)
    # The fields: many separate features, the same every time.
    u, v = np.meshgrid(np.linspace(-1, 1, 401), np.linspace(-1, 1, 401))
    params = {"stamp_pixels": None}
    for shape, sign in (("sinkhole_field", -1), ("karst_towers", 1), ("drumlins", 1)):
        field = sculpt_stamp.value({**params, "stamp_shape": shape}, u, v)
        assert np.array_equal(field, sculpt_stamp.value({**params, "stamp_shape": shape}, u, v))
        # Count the features by their peaks (or the pits' deepest points).
        f = sign * field
        inner = f[1:-1, 1:-1]
        peak = inner > 0.3
        for dr in (-1, 0, 1):
            for dc in (-1, 0, 1):
                if dr or dc:
                    peak &= inner >= f[1 + dr:f.shape[0] - 1 + dr, 1 + dc:f.shape[1] - 1 + dc]
        assert peak.sum() >= 8, shape
    stacks = sculpt_stamp.value({**params, "stamp_shape": "sea_stacks"}, u, v)
    assert (stacks[v < 0.0] < 1e-9).all() and stacks.max() > 0.5


def test_a_stamped_cenote_maar_or_crater_lake_holds_its_bowl_through_the_rebuild():
    from world.craters import kept_ground
    from world.sphere import Grid
    grid = Grid(360, 180, 6371.0)

    def held(**extra):
        op = _stamp(lat=10.0, lon=20.0, radius_km=600.0, **extra)
        return kept_ground(grid, [op])

    cenote = held(stamp_shape="cenote")
    assert cenote is not None and cenote.any()
    maar = held(stamp_shape="maar")
    assert maar.sum() > cenote.sum()
    assert held(stamp_shape="crater_lake") is not None
    # A dry landform, a lake dug in as a dome, a lake's rim alone: nothing held.
    assert held(stamp_shape="volcano") is None
    assert held(stamp_shape="cenote", delta_m=-300.0) is None
    assert held(stamp_shape="maar", stamp_blend="max") is None
    assert held(stamp_shape="maar", enabled=False) is None
    # Held out to its share of the stamp's half-width round the centre.
    row, col = np.nonzero(cenote)
    distance = np.arccos(np.clip(grid.xyz[row, col] @ np.array([
        np.cos(np.radians(10.0)) * np.cos(np.radians(20.0)),
        np.cos(np.radians(10.0)) * np.sin(np.radians(20.0)), np.sin(np.radians(10.0))]),
        -1.0, 1.0)) * grid.radius_km
    assert distance.max() <= 600.0 * sculpt_stamp.LAKE_SHAPES["cenote"] + 1e-6


def test_the_edit_list_names_a_new_landform():
    assert describe_stroke(_stamp("sinkhole_field"), 6371.0).startswith(
        "stamp · sinkhole field · 1,800 km across")
