"""Sea-level ground must agree in Sculpt, the rebuild and settlement tools."""
import base64
import io
import json
from pathlib import Path
import shutil
import subprocess

import numpy as np
from PIL import Image
import pytest

from world.feature_civilization import settlement_fit_overlay
from world.manifest import ensure_manifest
from world.override import apply_elevation_nudges
from world.preview import render_fast_relief
from world.sculpt_preview import _summary, calculate_delta, field_payload, preview_world
from world.sphere import Grid


ROOT = Path(__file__).resolve().parents[1]
NODE = shutil.which("node")


def _browser(payload, script):
    if not NODE:
        pytest.skip("node is required to exercise browser modules")
    source = """
      const fs = require('fs');
      const data = JSON.parse(fs.readFileSync(0, 'utf8'));
      const engine = require('./web/sculpt-engine.js');
      const {LiveSculpt, decodeField} = require('./web/sculpt-live.js');
    """ + script
    result = subprocess.run([NODE, "-e", source], input=json.dumps(payload),
                            cwd=ROOT, capture_output=True, text=True,
                            check=True, timeout=30)
    return json.loads(result.stdout)


def _image(url):
    return np.asarray(Image.open(io.BytesIO(base64.b64decode(url.split(",", 1)[1]))))


@pytest.mark.parametrize("tool", ["flatten", "coast"])
def test_polar_sea_level_brush_reports_and_draws_submerged_land(tmp_path, tool):
    world = tmp_path / "world_polar"
    world.mkdir()
    grid = Grid(96, 48, 6371.0)
    elevation = np.full((grid.h, grid.w), -3000.0, dtype=np.float32)
    elevation[:5] = 200.0
    np.savez_compressed(world / "world_data.npz", elevation=elevation,
                        land=elevation > 0, suitability=np.where(elevation > 0, .8, 0))
    (world / "world_config.json").write_text('{"radius_km":6371}')
    ensure_manifest(str(world), world_id=world.name)
    operation = {"mode": "stroke", "tool": tool, "path": [{"lat": 90, "lon": 0}],
                 "radius_km": 1800, "hardness": 1, "strength": 1, "target_m": 0}
    _, before, delta = calculate_delta(str(world), [operation])
    after = before + delta
    lost = (before > 0) & (after <= 0)
    assert int(lost.sum()) == 288  # a cap, rather than just one boundary cell
    response = preview_world(str(world), world.name, [operation], projection="gott")
    assert response["summary"]["land_to_sea_cells"] == int(lost.sum())
    assert response["summary"]["sea_to_land_cells"] == 0

    # Compare the fallback picture to a map drawn with the rebuild's mask.
    from world.presentation import project_image
    expected = project_image(render_fast_relief(grid, after, after > 0), "gott")
    np.testing.assert_array_equal(_image(response["terrain_preview"]), np.asarray(expected))

    # The actual packed saved field -> live brush -> colours -> crossing count.
    browser = _browser({"field": base64.b64encode(field_payload(str(world))).decode(),
                        "operation": operation}, """
      const bytes = Buffer.from(data.field, 'base64');
      const decoded = decodeField(bytes.buffer.slice(bytes.byteOffset, bytes.byteOffset + bytes.byteLength));
      const live = new LiveSculpt({engine});
      live.adopt(decoded.header, decoded.elevation);
      live.setOperations([data.operation]);
      live.colourRows(0, live.grid.h - 1);
      console.log(JSON.stringify({field: Array.from(live.current()),
        summary: live.summary(), colour: Array.from(live.colour.slice(0, 4))}));
    """)
    np.testing.assert_allclose(np.array(browser["field"]).reshape(after.shape), after, atol=1e-6)
    assert browser["summary"]["land_to_sea_cells"] == int(lost.sum())
    water = np.asarray(render_fast_relief(grid, after, after > 0))[0, 0]
    np.testing.assert_allclose(browser["colour"][:3], water, atol=1)
    assert browser["colour"][3] == 255  # newly flooded land covers the old relief

    # Once saved, settlement placement likewise leaves this cap untinted.
    np.savez_compressed(world / "world_data.npz", elevation=after, land=after > 0,
                        suitability=np.full(after.shape, .8))
    overlay = _image(settlement_fit_overlay(str(world))["overlay"])
    assert not overlay[lost, 3].any()


@pytest.mark.parametrize("affect,keep_coast,expected", [
    ("land", False, 0), ("sea", False, 100), ("all", True, -1),
])
def test_zero_height_scope_and_coast_guard_agree_with_rebuild(affect, keep_coast, expected):
    grid = Grid(24, 12, 6371.0)
    elevation = np.zeros((grid.h, grid.w))
    operation = {"mode": "stroke", "tool": "raise", "path": [{"lat": 0, "lon": 0}],
                 "radius_km": 5000, "hardness": 1, "delta_m": 100,
                 "affect": affect, "keep_coast": keep_coast}
    result = apply_elevation_nudges(grid, elevation, [operation])
    assert result[grid.h // 2, grid.w // 2] == expected
    browser = _browser({"w": grid.w, "h": grid.h, "op": operation}, """
      const grid = engine.createGrid(data.w, data.h, 6371);
      const result = engine.applyOperations(grid, new Float64Array(grid.size), [data.op]);
      console.log(JSON.stringify(Array.from(result.field)));
    """)
    np.testing.assert_allclose(np.array(browser).reshape(result.shape), result, atol=1e-6)


def test_raising_zero_to_positive_counts_as_new_land_and_woodland_skips_zero():
    browser = _browser({}, """
      const grid = engine.createGrid(4, 2, 6371);
      const before = new Float64Array(grid.size);
      const after = new Float64Array(grid.size).fill(100);
      const live = new LiveSculpt({engine});
      live.adopt({width:4, height:2, radius_km:6371}, before);
      const forest = {mode:'stroke', tool:'forest', path:[{lat:0,lon:0}],
        radius_km:20000, hardness:1, strength:1};
      live.setOperations([forest]);
      live.setView('change'); live.colourRows(0, 1);
      console.log(JSON.stringify({crossing:engine.summarise(grid, before, after),
        area:live.woodlandAreaKm2(forest), summary:live.woodlandSummary(),
        alpha:Array.from(live.colour).filter((_,i)=>i%4===3)}));
    """)
    assert browser["crossing"]["sea_to_land_cells"] == 8
    assert browser["area"] == 0
    assert browser["summary"]["forest_area_km2"] == 0
    assert not any(browser["alpha"])


def test_crossing_counts_include_zero_on_the_water_side_in_both_engines():
    grid = Grid(4, 2, 6371.0)
    before = np.array([[-1, 0, 1, -1], [0, 1, 0, 1]], dtype=float)
    after = np.array([[0, 1, 0, 1], [-1, 2, 0, -1]], dtype=float)
    summary = _summary(grid, before, after - before)
    assert summary["sea_to_land_cells"] == 2
    assert summary["land_to_sea_cells"] == 2
    browser = _browser({"before": before.ravel().tolist(), "after": after.ravel().tolist()}, """
      console.log(JSON.stringify(engine.summarise(engine.createGrid(4,2,6371),
        data.before, data.after)));
    """)
    for key in ("sea_to_land_cells", "land_to_sea_cells"):
        assert browser[key] == summary[key]
