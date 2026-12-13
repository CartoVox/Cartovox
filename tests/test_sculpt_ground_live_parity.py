"""A continent or region stroke painted in the browser is the stroke measured.

On a continent or region map the browser now paints a stroke on the map's
own fine cells as the pointer moves (`web/sculpt-ground-live.js`), before
`world/continent_sculpt.fold` measures it. The picture under the brush is
only worth having if it is the ground the measurement then stages, so every
tool the browser paints is applied in both languages to the same cells and
the heights compared. As for the World map's engine, agreement is to
floating-point noise: libm's and V8's trigonometry differ in the last place,
and a distance read through an arccosine near the brush's line (a cliff's
face, a region's kilometre brush) carries that difference to a few
hundredths of a millimetre.
"""
from __future__ import annotations

import json
import shutil
import subprocess
import textwrap
from pathlib import Path

import numpy as np
import pytest

from world.continent_sculpt import stroke_ground, stroke_params

ROOT = Path(__file__).resolve().parents[1]
MODULE = ROOT / "web" / "sculpt-ground-live.js"
NODE = shutil.which("node")

pytestmark = pytest.mark.skipif(
    not NODE, reason="node is required to exercise browser modules")

TOLERANCE_M = 1e-4
PLANET_KM = 6371.0
CELL_KM = 9.0


def _ground(rows=64, cols=72, seed=5):
    """A coast, a shelf and a ridge on a patch of fine cells, with a corner
    the map does not hold (as a continent's frame edge or a region's
    unstored step)."""
    r = np.arange(rows)[:, None]
    c = np.arange(cols)[None, :]
    lat = 42.0 - r * (CELL_KM / 111.2) + 0.0 * c
    lon = 8.0 + c * (CELL_KM / (111.2 * np.cos(np.radians(lat))))
    rng = np.random.default_rng(seed)
    z = (-900.0 + 38.0 * c + 700.0 * np.sin(r / 7.0) * np.cos(c / 9.0)
         + rng.normal(0.0, 25.0, size=(rows, cols)))
    reached = np.ones((rows, cols), dtype=bool)
    reached[:6, :8] = False
    return z, lat, lon, reached


def _browser(z, lat, lon, reached, operations, min_radius_km, sheet=None):
    payload = json.dumps({
        "w": z.shape[1], "h": z.shape[0], "cellKm": CELL_KM, "planet": PLANET_KM, "sheet": sheet,
        "minRadius": min_radius_km, "z": z.ravel().tolist(), "lat": lat.ravel().tolist(),
        "lon": lon.ravel().tolist(), "reached": reached.ravel().astype(int).tolist(),
        "operations": operations,
    })
    source = textwrap.dedent(f"""
        const live = require({json.dumps(MODULE.as_posix())});
        let raw = '';
        process.stdin.on('data', chunk => raw += chunk);
        process.stdin.on('end', () => {{
          const d = JSON.parse(raw);
          const z = Float64Array.from(d.z);
          const lat = Float64Array.from(d.lat);
          const lon = Float64Array.from(d.lon);
          const reached = Uint8Array.from(d.reached);
          const out = d.operations.map(op => {{
            const params = live.strokeParams(op, d.planet, d.minRadius, d.sheet);
            const field = live.strokeGround(params, z, lat, lon, d.w, d.h, d.cellKm, reached);
            return field ? Array.from(field) : null;
          }});
          process.stdout.write(JSON.stringify(out));
        }});
    """)
    process = subprocess.run([NODE, "-e", source], input=payload,
                             capture_output=True, text=True, timeout=120)
    if process.returncode:
        raise AssertionError(process.stderr.strip() or "node failed")
    return [None if field is None else np.array(field).reshape(z.shape)
            for field in json.loads(process.stdout)]


def _path(points):
    return [{"lat": lat, "lon": lon} for lat, lon in points]


STROKE = _path([(41.2, 9.1), (40.9, 9.8), (40.6, 10.6), (40.5, 11.4)])

OPERATIONS = [
    {"tool": "raise", "path": STROKE, "radius_km": 60, "delta_m": 700, "hardness": 0.35},
    {"tool": "lower", "path": STROKE, "radius_km": 45, "delta_m": 400, "hardness": 0.1,
     "strength": 0.6},
    {"tool": "smooth", "path": STROKE, "radius_km": 70, "strength": 0.8},
    {"tool": "weather", "path": STROKE, "radius_km": 70, "strength": 0.9},
    {"tool": "shore", "path": STROKE, "radius_km": 80, "strength": 1.0},
    {"tool": "flatten", "path": STROKE, "radius_km": 55, "target_m": 300, "strength": 0.7},
    {"tool": "mountains", "path": STROKE, "radius_km": 65, "delta_m": 1500, "strength": 0.9},
    {"tool": "noise", "path": STROKE, "radius_km": 65, "delta_m": 600, "scale_km": 40},
    {"tool": "coast", "path": STROKE, "radius_km": 50, "strength": 0.5},
    {"tool": "land", "path": STROKE, "radius_km": 50, "target_m": 120, "strength": 0.8},
    {"tool": "sea", "path": STROKE, "radius_km": 50, "target_m": -80, "strength": 0.8},
    {"tool": "terrace", "path": STROKE, "radius_km": 60, "step_m": 150, "strength": 1.0},
    {"tool": "reterrace", "path": STROKE, "radius_km": 60, "step_m": 150, "softness": 0.4},
    {"tool": "cliff", "path": STROKE, "radius_km": 40, "delta_m": 500, "side": "right"},
    {"tool": "canyon", "path": STROKE, "radius_km": 35, "delta_m": 300, "strength": 0.9},
    {"tool": "mesa", "path": STROKE, "radius_km": 35, "target_m": 900, "strength": 0.9},
    # Pressure, a land-only brush, keep-the-coast, and a single dab.
    {"tool": "raise", "radius_km": 60, "delta_m": 500, "pressure": "both",
     "path": [{"lat": 41.2, "lon": 9.1, "p": 0.2}, {"lat": 40.6, "lon": 10.6, "p": 1.0}]},
    {"tool": "lower", "path": STROKE, "radius_km": 60, "delta_m": 900, "affect": "land",
     "keep_coast": True},
    {"tool": "raise", "path": STROKE[:1], "radius_km": 30, "delta_m": 250},
]


@pytest.mark.parametrize("operation", OPERATIONS, ids=lambda op: op["tool"])
def test_every_painted_continent_tool_matches_the_measurement(operation):
    z, lat, lon, reached = _ground()
    [browser] = _browser(z, lat, lon, reached, [operation], 5.0)
    params = stroke_params({**operation, "mode": "stroke"}, PLANET_KM)
    python = stroke_ground(params, z, lat, lon, CELL_KM, reached=reached)
    assert browser is not None
    moved = np.abs(python - z) > 0.01
    assert moved.any(), "the stroke moves ground on the test patch"
    assert np.max(np.abs(browser - python)) <= TOLERANCE_M
    # Ground the map does not hold is never painted.
    assert np.array_equal(browser[~reached], z[~reached])


def test_a_region_brush_finer_than_the_world_minimum_is_kept_fine():
    z, lat, lon, reached = _ground()
    operation = {"tool": "raise", "path": STROKE, "radius_km": 1.5, "delta_m": 300,
                 "made_on": {"map": "region"}}
    [browser] = _browser(z, lat, lon, reached, [operation], 0.1)
    params = stroke_params({**operation, "mode": "stroke"}, PLANET_KM)
    assert params["radius_km"] == 1.5
    python = stroke_ground(params, z, lat, lon, CELL_KM, reached=reached)
    assert np.max(np.abs(browser - python)) <= TOLERANCE_M


def test_tools_measured_on_the_server_are_left_to_it():
    z, lat, lon, reached = _ground()
    crater = {"tool": "crater", "path": STROKE[:1], "radius_km": 40}
    polygon = {"tool": "raise", "path": STROKE, "fill": "polygon", "radius_km": 40}
    deterrace = {"tool": "deterrace", "path": STROKE, "radius_km": 40}
    assert _browser(z, lat, lon, reached, [crater, polygon, deterrace], 5.0) == [None, None, None]


def _painted_live(z, lat, lon, reached, operation, points):
    """The layer the continent viewer draws, given the ground as the route
    answers it, the stroke painted point by point as the pointer moves."""
    import base64

    def pack(values):
        return base64.b64encode(np.ascontiguousarray(values, dtype="<f4").tobytes()).decode()

    body = {"row0": 0, "col0": 0, "rows": z.shape[0], "cols": z.shape[1], "cells": 1,
            "cell_km": CELL_KM, "planet_radius_km": PLANET_KM,
            "elevation_f32": pack(np.where(reached, z, np.nan)),
            "lat_f32": pack(lat), "lon_f32": pack(lon)}
    payload = json.dumps({"body": body, "edit": operation, "points": points,
                          "w": z.shape[1], "h": z.shape[0]})
    source = textwrap.dedent(f"""
        const live = require({json.dumps(MODULE.as_posix())});
        let raw = '';
        process.stdin.on('data', chunk => raw += chunk);
        process.stdin.on('end', async () => {{
          const d = JSON.parse(raw);
          const layer = live.createLayer({{ doc: null, request: async () => d.body }});
          await layer.want('map', {{ top: 0, left: 0, bottom: d.h, right: d.w }});
          const [first, ...rest] = d.points;
          if (!layer.begin(d.edit, first, 5.0)) throw new Error('the stroke was not painted');
          for (const point of rest) layer.extend(point);
          const out = [];
          for (let r = 0; r < d.h; r += 1) {{
            for (let c = 0; c < d.w; c += 1) {{
              // Unreached cells hold no ground (heightAt answers null); the
              // route sends NaN there and the layer keeps base 0, as z32 does.
              const h = layer.heightAt(c + 0.5, r + 0.5);
              out.push(h ? h.now : 0);
            }}
          }}
          process.stdout.write(JSON.stringify(out));
        }});
    """)
    process = subprocess.run([NODE, "-e", source], input=payload,
                             capture_output=True, text=True, timeout=120)
    if process.returncode:
        raise AssertionError(process.stderr.strip() or "node failed")
    return np.array(json.loads(process.stdout)).reshape(z.shape)


@pytest.mark.parametrize("tool", ["raise", "cliff", "smooth"])
def test_a_stroke_painted_segment_by_segment_is_the_whole_stroke(tool):
    """The pointer lays one segment at a time; the ground under the brush
    when it lifts is the stroke measured whole (on the window as the route
    sends it, in float32)."""
    z, lat, lon, reached = _ground()
    z32 = np.where(reached, z.astype("<f4").astype(float), 0.0)
    lat32, lon32 = lat.astype("<f4").astype(float), lon.astype("<f4").astype(float)
    cells = [(10, 12), (18, 25), (24, 40), (30, 52), (31, 60)]
    points = [{"lat": float(lat32[r, c]), "lon": float(lon32[r, c]), "x": c + 0.5, "y": r + 0.5}
              for r, c in cells]
    operation = {"tool": tool, "radius_km": 50, "delta_m": 600, "strength": 0.8}
    painted = _painted_live(z, lat, lon, reached, operation, points)
    params = stroke_params({**operation, "mode": "stroke",
                            "path": [{"lat": p["lat"], "lon": p["lon"]} for p in points]},
                           PLANET_KM)
    python = stroke_ground(params, z32, lat32, lon32, CELL_KM, reached=reached)
    assert np.abs(python - z32).max() > 1.0
    assert np.max(np.abs(painted - python)) <= TOLERANCE_M


def test_a_mountains_drag_is_textured_with_the_seed_its_record_keeps():
    """A Mountains brush's texture is seeded by its first point and its
    point count (sculpt_stroke.detail_seed). Painted point by point, the
    drag was textured as its one-point beginning and came out of the
    measurement another range. The continent Sculptor pins the seed where
    the drag begins (continent-sculpt.js) and the record carries it: the
    drag under the pointer is then the stroke measured."""
    z, lat, lon, reached = _ground()
    z32 = np.where(reached, z.astype("<f4").astype(float), 0.0)
    lat32, lon32 = lat.astype("<f4").astype(float), lon.astype("<f4").astype(float)
    cells = [(10, 12), (18, 25), (24, 40), (30, 52)]
    points = [{"lat": float(lat32[r, c]), "lon": float(lon32[r, c]), "x": c + 0.5, "y": r + 0.5}
              for r, c in cells]
    path = [{"lat": p["lat"], "lon": p["lon"]} for p in points]

    def measured(operation):
        params = stroke_params({**operation, "mode": "stroke", "path": path}, PLANET_KM)
        return stroke_ground(params, z32, lat32, lon32, CELL_KM, reached=reached)

    unpinned = {"tool": "mountains", "radius_km": 50, "delta_m": 900, "strength": 0.8}
    painted = _painted_live(z, lat, lon, reached, unpinned, points)
    assert np.max(np.abs(painted - measured(unpinned))) > 1.0
    pinned = {**unpinned, "detail_seed": 123456789}
    painted = _painted_live(z, lat, lon, reached, pinned, points)
    python = measured(pinned)
    assert np.abs(python - z32).max() > 1.0
    assert np.max(np.abs(painted - python)) <= TOLERANCE_M


def _crater_browser(z, lat, lon, reached, operation, sheet=None):
    payload = json.dumps({
        "w": z.shape[1], "h": z.shape[0], "cellKm": CELL_KM, "planet": PLANET_KM, "sheet": sheet,
        "z": z.ravel().tolist(), "lat": lat.ravel().tolist(), "lon": lon.ravel().tolist(),
        "reached": reached.ravel().astype(int).tolist(), "op": operation})
    source = textwrap.dedent(f"""
        const live = require({json.dumps(MODULE.as_posix())});
        let raw = '';
        process.stdin.on('data', chunk => raw += chunk);
        process.stdin.on('end', () => {{
          const d = JSON.parse(raw);
          const field = live.craterGround(d.op, Float64Array.from(d.z), Float64Array.from(d.lat),
            Float64Array.from(d.lon), d.w, d.h, d.cellKm, d.planet, Uint8Array.from(d.reached),
            undefined, d.sheet);
          process.stdout.write(JSON.stringify(field ? Array.from(field) : null));
        }});
    """)
    process = subprocess.run([NODE, "-e", source], input=payload,
                             capture_output=True, text=True, timeout=120)
    if process.returncode:
        raise AssertionError(process.stderr.strip() or "node failed")
    return np.array(json.loads(process.stdout)).reshape(z.shape)


@pytest.mark.parametrize("kind", ["impact", "maar", "caldera"])
def test_a_crater_is_shown_where_it_lands_as_it_is_then_measured(kind):
    """A crater on a continent or region map is measured on the server
    (world/continent_sculpt.fold); the live ground shows it at once on the
    map's own cells by the same arithmetic (craterGround), a caldera moved
    onto the highest ground within its rim as the server moves it, so the
    picture under the click is the one the measurement keeps."""
    from world.continent_sculpt import snap_caldera
    z, lat, lon, reached = _ground()
    operation = {"tool": "crater", "path": STROKE[1:2], "radius_km": 64, "crater_kind": kind,
                 "depth_share": 0.3}
    browser = _crater_browser(z, lat, lon, reached, operation)
    raw = {**operation, "mode": "stroke"}
    params = stroke_params(raw, PLANET_KM)
    _record, params = snap_caldera(raw, params, z, lat, lon, reached)
    python = stroke_ground(params, z, lat, lon, CELL_KM, reached=reached)
    assert np.abs(python - z).max() > 10.0
    assert np.max(np.abs(browser - python)) <= TOLERANCE_M
    assert np.array_equal(browser[~reached], z[~reached])


@pytest.mark.parametrize("face", ["front", "back"])
def test_disc_brush_keeps_the_same_radius_from_hub_to_rim(face):
    from world.crisp_coasts import disc_latlon

    offsets = np.arange(-40, 41, 2)
    x, y = np.meshgrid(offsets, offsets)
    for east in (0, PLANET_KM * 1.32):
        ll = disc_latlon((x + east).ravel(), y.ravel(), PLANET_KM)
        lat, lon = (v.reshape(x.shape) for v in ll.T)
        if face == "back":
            lat, lon = -lat, -lon
        z = np.zeros_like(lat)
        reached = np.ones_like(z, dtype=bool)
        op = dict(tool="raise", disc_face=face, radius_km=31, delta_m=450,
                  path=_path([(lat[20, 20], lon[20, 20])]))
        ops = [op, dict(op, tool="stamp", stamp_shape="volcano", bearing_deg=33)]
        for operation in ops:
            [browser] = _browser(z, lat, lon, reached, [operation], 5.0)
            params = stroke_params(dict(operation, mode="stroke"), PLANET_KM)
            python = stroke_ground(params, z, lat, lon, 2., reached=reached)
            if operation["tool"] == "raise":
                np.testing.assert_array_equal(python > 0, np.hypot(x, y) < 31)
            np.testing.assert_allclose(browser, python, atol=TOLERANCE_M, rtol=0)


#: A ringworld's belt: 12,000 km round, 2,000 km from rim to rim.
RING = (12000.0, 2000.0, True, False)


def _ring_ground(rows=60, cols=80):
    """A continent map's cells on a ring's sheet, square in km and across
    the belt's seam (east of 180 its longitudes run on from -180)."""
    r = np.arange(rows)[:, None]
    c = np.arange(cols)[None, :]
    lat = 70.0 - r * CELL_KM * 180.0 / RING[1] + 0.0 * c
    lon = (179.0 + (c - cols / 2) * CELL_KM * 360.0 / RING[0] + 180.0) % 360.0 - 180.0 + 0.0 * r
    z = -600.0 + 30.0 * c + 500.0 * np.sin(r / 6.0) + 0.0 * lat
    reached = np.ones((rows, cols), dtype=bool)
    return z, lat, lon, reached


@pytest.mark.parametrize("tool", ["raise", "cliff", "stamp", "crater"])
def test_on_a_rings_sheet_the_live_brush_is_the_measured_one_and_round(tool):
    """A ring's continent map is a flat sheet in km: the live brush and the
    fold weigh the same straight chart km (world/continent_sculpt.py
    _sheet_weights), round at the belt's seam and near its rim."""
    from world.planar_grid import Sheet, measuring
    z, lat, lon, reached = _ring_ground()
    centre = (float(lat[30, 40]), float(lon[30, 40]))
    path = _path([centre]) if tool in ("stamp", "crater") else _path(
        [centre, (centre[0] - 0.9, (centre[1] + 3.0 + 180.0) % 360.0 - 180.0)])
    # Not a whole number of cells: no cell sits exactly on the rim.
    operation = {"tool": tool, "path": path, "radius_km": 93, "delta_m": 600, "hardness": 0.4}
    if tool == "stamp":
        operation.update(stamp_shape="mesa", bearing_deg=30)
    if tool == "crater":
        operation.update(crater_kind="impact", depth_share=0.3)
    with measuring(Sheet(RING[0], RING[1], True, False)):
        params = stroke_params({**operation, "mode": "stroke"}, PLANET_KM)
    assert params["sheet"] == RING
    python = stroke_ground(params, z, lat, lon, CELL_KM, reached=reached)
    if tool == "crater":
        browser = _crater_browser(z, lat, lon, reached, operation, sheet=list(RING))
    else:
        [browser] = _browser(z, lat, lon, reached, [operation], 5.0, sheet=list(RING))
    moved = np.abs(python - z) > 0.01
    assert moved.any()
    np.testing.assert_allclose(browser, python, atol=TOLERANCE_M, rtol=0)
    if tool == "raise" and len(path) == 1 or tool == "crater":
        rows, cols = np.nonzero(moved)
        assert np.ptp(rows) == pytest.approx(np.ptp(cols), abs=1)
