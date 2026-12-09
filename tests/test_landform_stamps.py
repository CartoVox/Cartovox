"""Measured landforms and real island outlines, in both sculpt engines.

world/landform_stamps.py and web/sculpt-engine.js share the stamp kernel.
A jitter of 0 is the measurement. Globe and disc worlds place them as
painted strokes; flat, torus and ring sheets press them on rebuild, and a
ring's distances are the sheet's surface kilometres.
"""
from __future__ import annotations

import json
import shutil
import subprocess
import textwrap
from pathlib import Path

import numpy as np
import pytest

from world.override import apply_elevation_nudges
from world.planar_grid import PlanarGrid
from world.sphere import Grid
import world.landform_stamps as landforms

ROOT = Path(__file__).resolve().parents[1]
ENGINE = ROOT / "web" / "sculpt-engine.js"
NODE = shutil.which("node")

pytestmark = pytest.mark.skipif(not NODE, reason="node is required for the stamp kernel")


def _dome():
    rows, cols = 8, 8
    yy, xx = np.mgrid[0:rows, 0:cols]
    u = xx / (cols - 1) * 2 - 1
    v = 1 - yy / (rows - 1) * 2
    return (400.0 * (1.0 - np.hypot(u, v)) - 80.0).astype(np.float64)


def _library(relief):
    return {
        "landforms": [{
            "id": "dome", "name": "Dome", "place": "Test", "kind": "crater",
            "width_km": 80.0, "height_km": 60.0, "rows": 8, "cols": 8,
            "_grid": relief,
        }],
        "islands": [{
            "id": "square", "name": "Square", "place": "Test",
            "width_km": 200.0, "height_km": 200.0,
            "ring": [[-100.0, -100.0], [100.0, -100.0], [100.0, 100.0], [-100.0, 100.0]],
        }],
    }


def _op(tool, **extra):
    return {"mode": "stroke", "tool": tool, "path": [{"lat": 12.0, "lon": -40.0}],
            "bearing_deg": 0, "strength": 1, "jitter": 0, "jitter_seed": 7,
            "stamp_blend": "replace", **extra}


@pytest.fixture
def bound():
    relief = _dome()
    landforms.bind_library(_library(relief))
    yield relief
    landforms.bind_library(None)


def _world(width=96, height=48):
    # Cells of about 26 km, so an 80 km stamp covers more than its centre
    # and a lower or min blend meets the dome's negative rim.
    grid = Grid(width, height, 400.0)
    rng = np.random.default_rng(11)
    elevation = -2000.0 + rng.normal(0.0, 40.0, size=(grid.h, grid.w))
    return grid, elevation


def _browser(grid, elevation, operations, relief):
    library = {
        "landforms": [{"id": "dome", "width_km": 80.0, "height_km": 60.0,
                       "rows": 8, "cols": 8}],
        "islands": [{"id": "square", "width_km": 200.0, "height_km": 200.0,
                     "ring": [[-100.0, -100.0], [100.0, -100.0],
                              [100.0, 100.0], [-100.0, 100.0]]}],
        "grids": {"dome": relief.tolist()},
    }
    payload = json.dumps({
        "w": grid.w, "h": grid.h, "radius": grid.radius_km,
        "elevation": elevation.ravel().tolist(), "operations": operations,
        "library": library,
    })
    source = textwrap.dedent(f"""
        const engine = require({json.dumps(ENGINE.as_posix())});
        let raw = '';
        process.stdin.on('data', chunk => raw += chunk);
        process.stdin.on('end', () => {{
          const data = JSON.parse(raw);
          const grids = {{}};
          for (const [id, values] of Object.entries(data.library.grids)) {{
            grids[id] = {{ rows: values.length, cols: values[0].length,
              values: Float64Array.from(values.flat()) }};
          }}
          globalThis.AtlasLandformLibrary = {{ ...data.library, grids }};
          const grid = engine.createGrid(data.w, data.h, data.radius);
          const result = engine.applyOperations(
            grid, Float64Array.from(data.elevation), data.operations);
          process.stdout.write(JSON.stringify(Array.from(result.field)));
        }});
    """)
    process = subprocess.run([NODE, "-e", source], input=payload,
                             capture_output=True, text=True, timeout=60)
    if process.returncode:
        raise AssertionError(process.stderr.strip() or "node failed")
    return np.array(json.loads(process.stdout)).reshape(grid.h, grid.w)


def _on_a_cell(operations, grid):
    """A sketch cell is wider than a small stamp, so the centre is a cell's own."""
    row, col = grid.h // 2, grid.w // 2
    centre = {"lat": float(grid.lat_deg[row]), "lon": float(grid.lon_deg[col])}
    placed = []
    for operation in operations:
        copy = dict(operation)
        copy["path"] = [centre]
        placed.append(copy)
    return placed


def _same(operations, relief, elevation=None):
    grid, ground = _world()
    if elevation is not None:
        ground = np.full_like(ground, elevation)
    placed = _on_a_cell(operations, grid)
    python = apply_elevation_nudges(grid, ground.copy(), placed)
    browser = _browser(grid, ground, placed, relief)
    difference = np.abs(python - browser)
    assert float(difference.max()) < 1e-6, float(difference.max())
    assert float(np.abs(python - ground).max()) > 1.0
    return python, ground, grid, placed


def test_jitter_zero_is_the_measurement_and_both_engines_agree(bound):
    relief = bound
    python, ground, grid, placed = _same([_op("landform", landform="dome")], relief)
    repeat = apply_elevation_nudges(grid, ground.copy(), placed)
    assert np.array_equal(repeat, python)
    jittered = dict(placed[0], jitter=0.5, jitter_seed=99)
    moved = apply_elevation_nudges(grid, ground.copy(), [jittered])
    assert not np.array_equal(moved, python)
    _same([jittered], relief, elevation=0.0)


@pytest.mark.parametrize("blend", ["raise", "lower", "replace", "max", "min"])
def test_each_blend_matches_across_the_engines(bound, blend):
    _same([_op("landform", landform="dome", stamp_blend=blend)], bound, elevation=100.0)


def test_an_island_outline_only_raises_and_both_engines_agree(bound):
    python, ground, _grid, _placed = _same(
        [_op("island_outline", island="square")], bound, elevation=-3000.0)
    assert float(python.max()) <= 280.0 + 1e-6
    assert float((python - ground).min()) >= -1e-6


def test_a_flat_torus_and_ring_sheet_take_the_stamp_in_surface_kilometres(bound):
    relief = bound
    for edge in ("sea", "torus", "ring"):
        grid = PlanarGrid(40, 24, 10.0, edge=edge)
        ground = np.full((24, 40), -100.0)
        mark = {"mode": "landform", "x_km": 0.0, "y_km": 0.0, "landform": "dome",
                "bearing_deg": 15.0, "strength": 1.0, "jitter": 0.0, "jitter_seed": 3,
                "stamp_blend": "replace"}
        out = ground.copy()
        landforms.apply_flat(grid, out, mark)
        assert float(np.abs(out - ground).max()) > 1.0
        centre = grid.cell_at(0.0, 0.0)
        assert out[centre] != ground[centre]
    # The ring's offsets are surface kilometres: a stamp one cell off centre
    # still meets that cell, and a stamp far around the ring does not pile
    # onto the opposite side of the chart.
    ring = PlanarGrid(40, 24, 10.0, edge="ring")
    far = np.zeros((24, 40))
    landforms.apply_flat(ring, far, {"mode": "landform", "x_km": ring.x_km.max(),
                                     "y_km": 0.0, "landform": "dome", "bearing_deg": 0,
                                     "strength": 1, "jitter": 0, "jitter_seed": 1,
                                     "stamp_blend": "replace"})
    assert far[ring.cell_at(0.0, 0.0)] == 0.0


def test_the_shipped_library_is_small_measured_and_named():
    library = json.loads((ROOT / "web/assets/landforms/library.json").read_text(encoding="utf-8"))
    assert (ROOT / "web/assets/landforms/library.json").stat().st_size < 2_000_000
    spans = [max(item["width_km"], item["height_km"]) for item in library["landforms"]]
    assert min(spans) < 20.0
    assert max(spans) > 6000.0
    kinds = {item["kind"] for item in library["landforms"]}
    assert {"crater", "caldera", "fjord", "delta", "atoll", "mesa"} <= kinds
    assert len(library["islands"]) >= 10
    assert library["landforms_source"]["licence"] == "CC0-1.0"
    assert library["islands_source"]["licence"] == "public domain"
    for item in (*library["landforms"], *library["islands"]):
        assert item["name"] and item["place"] and item["source"] and item["version"] and item["licence"]
    sample = next(item for item in library["landforms"] if item["id"] == "ries")
    relief = landforms.relief_grid(sample)
    assert relief.shape == (sample["rows"], sample["cols"])
    assert np.isfinite(relief).all()
    landforms.bind_library(None)
    grid = Grid(36, 18, 6371.0)
    row, col = 6, 12
    op = {"mode": "stroke", "tool": "landform", "landform": "ries", "jitter": 0,
          "stamp_blend": "replace", "strength": 1,
          "path": [{"lat": float(grid.lat_deg[row]), "lon": float(grid.lon_deg[col])}]}
    ground = np.zeros((grid.h, grid.w))
    out = apply_elevation_nudges(grid, ground.copy(), [op])
    assert abs(float(out[row, col] - ground[row, col])) > 1.0


def test_an_unknown_landform_is_refused(bound):
    with pytest.raises(ValueError):
        landforms.validate({"tool": "landform", "landform": "missing",
                            "path": [{"lat": 0.0, "lon": 0.0}]})
