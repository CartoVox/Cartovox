"""RV3 JS/Python parity tests for river-source tracing (world/river_sources.py vs web/river-source-trace.js)."""
from __future__ import annotations

import json
import shutil
from functools import partial
from pathlib import Path

import numpy as np
import pytest

from node_helpers import run_commonjs
from world import river_sources

ROOT = Path(__file__).resolve().parents[1]
MODULE = (ROOT / "web" / "river-source-trace.js").as_posix()
NODE = shutil.which("node")

pytestmark = pytest.mark.skipif(not NODE, reason="node is required for JS/Python parity tests")
run_js = partial(run_commonjs, MODULE, binding="api")


def _compare_trace(field: dict, spec: dict):
    py = river_sources.trace_river_source(
        field["elevation"],
        field["land"],
        field["width"],
        field["height"],
        cell_km=field.get("cell_km", 55.6),
        wraps_x=field.get("wraps_x", True),
        is_river=field.get("is_river"),
        river_id=field.get("river_id"),
        river_names=field.get("river_names"),
        towns=field.get("towns"),
        farmland=field.get("farmland"),
        lon=spec.get("lon"),
        lat=spec.get("lat"),
        col=spec.get("col"),
        row=spec.get("row"),
        points=spec.get("points"),
        source_cells=spec.get("source_cells"),
        kind=spec.get("kind", "spring"),
        regime=spec.get("regime", "perennial"),
        strength_m3s=spec.get("strength_m3s", 250.0),
        radius_km=spec.get("radius_km", 0.0),
        seed=spec.get("seed", field.get("seed", 0)),
    )
    js = run_js(f"return api.traceRiverSource({json.dumps(field)}, {json.dumps(spec)});")

    assert js["on_land"] == py["on_land"]
    assert js["ends"] == py["ends"]
    assert js["joined_river"] == py["joined_river"]
    assert js["source_cells"] == py["source_cells"]
    assert js["path_cells"] == py["path_cells"]
    assert js["lakes_filled"] == py["lakes_filled"]
    assert js["lakes_area_km2"] == pytest.approx(py["lakes_area_km2"], abs=0.2)
    assert [l["cells"] for l in js["lakes"]] == [l["cells"] for l in py["lakes"]]
    assert js["towns_passed"] == py["towns_passed"]
    assert js["fields_cells"] == py["fields_cells"]
    assert js["length_km"] == pytest.approx(py["length_km"], abs=0.2)
    assert js["mouth_discharge_m3s"] == pytest.approx(py["mouth_discharge_m3s"], abs=0.5)
    assert js["low_discharge_m3s"] == pytest.approx(py["low_discharge_m3s"], abs=0.5)
    assert js["peak_discharge_m3s"] == pytest.approx(py["peak_discharge_m3s"], abs=0.5)
    assert len(js["spline_points"]) == len(py["spline_points"])
    for a, b in zip(js["spline_points"], py["spline_points"]):
        assert a[0] == pytest.approx(b[0], abs=1e-3)
        assert a[1] == pytest.approx(b[1], abs=1e-3)
    assert len(js["widths"]) == len(py["widths"])
    for wa, wb in zip(js["widths"], py["widths"]):
        assert wa == pytest.approx(wb, abs=0.02)
    return py, js


def test_parity_steep_slope_to_sea():
    w, h = 24, 16
    elev = np.zeros((h, w), dtype=float)
    land = np.ones((h, w), dtype=int)
    for c in range(w):
        elev[:, c] = 2300.0 - c * 100.0
    elev[:, -2:] = -50.0
    land[:, -2:] = 0
    field = {
        "width": w, "height": h, "cell_km": 40.0, "wraps_x": False, "seed": 17,
        "elevation": elev.reshape(-1).tolist(),
        "land": land.reshape(-1).tolist(),
    }
    py, _ = _compare_trace(field, {"col": 2, "row": 8, "kind": "spring", "strength_m3s": 200.0})
    assert py["on_land"] is True
    assert py["ends"] == "sea"
    assert py["lakes_filled"] == 0
    assert py["discharges_m3s"][-1] > py["discharges_m3s"][0]
    assert py["widths"][-1] > py["widths"][0]


def test_parity_hollow_fills_lake_and_spills_over_lowest_rim():
    w, h = 24, 16
    elev = np.full((h, w), 500.0, dtype=float)
    land = np.ones((h, w), dtype=int)
    # West-to-east slope interrupted by a closed hollow around col 8..11, row 6..9.
    for c in range(w):
        elev[:, c] = 600.0 - c * 20.0
    elev[6:10, 8:12] = 200.0  # deep bowl
    elev[5:11, 12] = 430.0    # rim wall
    elev[8, 12] = 360.0       # lowest saddle on the east rim!
    elev[:, -2:] = -80.0
    land[:, -2:] = 0
    field = {
        "width": w, "height": h, "cell_km": 35.0, "wraps_x": False, "seed": 99,
        "elevation": elev.reshape(-1).tolist(),
        "land": land.reshape(-1).tolist(),
    }
    py, _ = _compare_trace(field, {"col": 4, "row": 8, "kind": "rain_area", "strength_m3s": 400.0, "radius_km": 60.0})
    assert py["ends"] == "sea"
    assert py["lakes_filled"] >= 1
    assert py["lakes_area_km2"] > 0.0
    # Lowest saddle (row 8, col 12) must be traversed to spill out!
    assert (8 * w + 12) in py["path_cells"] or (8 * w + 12) in py["lakes"][0]["cells"]


def test_parity_joins_existing_river_and_counts_towns_and_fields():
    w, h = 24, 16
    elev = np.zeros((h, w), dtype=float)
    land = np.ones((h, w), dtype=int)
    for c in range(w):
        elev[:, c] = 500.0 - c * 15.0
    elev[:, -1] = -30.0
    land[:, -1] = 0
    is_river = np.zeros((h, w), dtype=int)
    river_id = np.zeros((h, w), dtype=int)
    is_river[:, 15] = 1
    river_id[:, 15] = 7
    farmland = np.zeros((h, w), dtype=int)
    farmland[7:10, 8:13] = 1
    towns = [
        {"cell": 8 * w + 7, "name": "Millford"},
        {"cell": 8 * w + 12, "name": "Reedhaven"},
        {"cell": 1 * w + 1, "name": "Faraway"},
    ]
    field = {
        "width": w, "height": h, "cell_km": 50.0, "wraps_x": True, "seed": 42,
        "elevation": elev.reshape(-1).tolist(),
        "land": land.reshape(-1).tolist(),
        "is_river": is_river.reshape(-1).tolist(),
        "river_id": river_id.reshape(-1).tolist(),
        "river_names": {"7": "Ashburn"},
        "farmland": farmland.reshape(-1).tolist(),
        "towns": towns,
    }
    py, js = _compare_trace(
        field,
        {"col": 4, "row": 8, "kind": "glacier_melt", "regime": "seasonal", "strength_m3s": 600.0},
    )
    assert py["ends"] == "river"
    assert py["joined_river"] == "Ashburn"
    assert py["towns_passed"] == ["Millford", "Reedhaven"]
    assert py["fields_cells"] >= 4
    assert py["peak_discharge_m3s"] > py["mouth_discharge_m3s"] > py["low_discharge_m3s"]
    summary = run_js(f"return api.consequencesText({json.dumps(js)});")
    assert "Ashburn" in summary and "Millford" in summary


def test_parity_flat_lowland_meanders_more_than_steep_slope():
    w, h = 30, 16
    land = np.ones((h, w), dtype=int)
    land[:, -1] = 0
    steep = np.array([[12000.0 - c * 400.0 for c in range(w)] for _ in range(h)])
    steep[:, -1] = -50.0
    flat = np.array([[60.0 - c * 1.2 for c in range(w)] for _ in range(h)])
    flat[:, -1] = -50.0

    def lat_spread(elev):
        field = {
            "width": w, "height": h, "cell_km": 40.0, "wraps_x": False, "seed": 13,
            "elevation": elev.reshape(-1).tolist(),
            "land": land.reshape(-1).tolist(),
        }
        py, _ = _compare_trace(field, {"col": 2, "row": 8, "strength_m3s": 500.0})
        lats = [pt[1] for pt in py["spline_points"]]
        return max(lats) - min(lats)

    assert lat_spread(flat) > lat_spread(steep) * 2.0
