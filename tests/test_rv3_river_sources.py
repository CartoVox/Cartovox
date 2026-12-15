"""RV3 backend tests: river-source runoff conservation, recipe normalisation, and RB1 hydrology resume."""
from __future__ import annotations

import json
import os
import shutil
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from world import drawn_rivers, edit_plan, river_lines, river_sources, stage_checkpoint as checkpoint


def test_add_source_runoff_conserves_volume_and_respects_regimes():
    h, w = 20, 40
    land = np.ones((h, w), dtype=bool)
    area_km2 = np.full((h, w), 2500.0, dtype=float)  # 50x50 km cells
    grid = SimpleNamespace(h=h, w=w, cell_area_km2=area_km2, wraps_x=True)
    weights = np.array([0.25, 0.25, 0.25, 0.25], dtype=float)

    # Spring: 500 m³/s perennial -> exact annual water volume across 1 cell.
    runoff = np.zeros((4, h, w), dtype=float)
    melt = np.zeros((4, h, w), dtype=float)
    mask = river_sources.add_source_runoff(
        grid, land, runoff, weights, melt,
        [{"kind": "spring", "regime": "perennial", "strength_m3s": 500.0, "lon": 0.0, "lat": 0.0}],
    )
    assert mask.sum() == 1
    total_vol_m3 = float((runoff.sum(axis=0) / 1000.0 * area_km2 * 1e6).sum())
    expected_m3 = 500.0 * river_sources.SECONDS_PER_YEAR
    assert total_vol_m3 == pytest.approx(expected_m3, rel=1e-6)
    # Perennial -> equal across all 4 equal-weight seasons.
    r, c = np.argwhere(mask)[0]
    assert np.allclose(runoff[:, r, c], runoff[0, r, c])
    assert float(melt.sum()) == 0.0

    # Glacier melt: same volume, concentrated in warm season and recorded in melt_record.
    runoff2 = np.zeros((4, h, w), dtype=float)
    melt2 = np.zeros((4, h, w), dtype=float)
    mask2 = river_sources.add_source_runoff(
        grid, land, runoff2, weights, melt2,
        [{"kind": "glacier_melt", "regime": "seasonal", "strength_m3s": 500.0,
          "radius_km": 80.0, "lon": 0.0, "lat": 0.0}],
    )
    assert mask2.sum() >= 3
    vol2 = float((runoff2.sum(axis=0) / 1000.0 * area_km2 * 1e6).sum())
    assert vol2 == pytest.approx(expected_m3, rel=1e-6)
    assert float(melt2.sum()) == pytest.approx(float(runoff2.sum()), rel=1e-6)
    assert runoff2[2].sum() > runoff2[0].sum() * 4.0


def test_normalise_canvas_sources_round_trips_cleanly():
    raw = [
        {"id": "s1", "kind": "rain_area", "regime": "seasonal", "strength_m3s": 720,
         "radius_km": 180, "lon": 14.5, "lat": -22.25, "name": "Monsoon Ridge",
         "traced_points": [[14.5, -22.25], [15.5, -22.0], [16.5, -21.5]]},
        {"id": "bad", "lon": "not-a-number", "lat": 0},
    ]
    cleaned = drawn_rivers.normalise_sources(raw)
    assert len(cleaned) == 1
    row = cleaned[0]
    assert row["domain"] == "hydrology"
    assert row["feature_type"] == "river_source"
    assert row["action"] == "source"
    assert row["kind"] == "rain_area"
    assert row["regime"] == "seasonal"
    assert row["name"] == "Monsoon Ridge"
    assert len(row["traced_points"]) == 3


def test_river_source_plans_hydrology_resumes_identically_and_reports_kept_course(tmp_path, monkeypatch):
    monkeypatch.setenv("CARTOVOX_DATA_DIR", str(tmp_path / "data"))
    from generate import build_world
    from world.config import CONFIG
    from world.override import resimulate_with_overrides

    built = tmp_path / "built"
    build_world(
        replace(CONFIG, seed=7, width=96, height=48, out_dir=str(built),
                moisture_iterations=20, current_iterations=40, erosion_passes=1,
                n_cradles=4, n_secondary=6, n_towns=40),
        atlas_enabled=False,
    )
    live = tmp_path / "live"

    def run_rebuild(source: Path, edits_arg, name: str, *, keep: bool):
        shutil.rmtree(live, ignore_errors=True)
        shutil.copytree(source, live)
        if not keep:
            shutil.rmtree(live / checkpoint.CACHE_DIR, ignore_errors=True)
        log = []
        resimulate_with_overrides(
            "rv3-probe", 7, "balanced", edits_arg,
            output_dir=str(live), register=False, name_continuity=True,
            log_callback=log.append, merge_existing=True,
        )
        target = tmp_path / name
        shutil.rmtree(target, ignore_errors=True)
        os.rename(live, target)
        return target, "\n".join(log)

    base, _ = run_rebuild(built, {}, "base", keep=True)
    snap = river_sources.source_field_snapshot(str(base))
    assert snap["width"] > 0 and snap["height"] > 0

    # Pick a high-elevation land cell on the saved world and trace live.
    elev = np.asarray(snap["elevation"], dtype=float)
    land = np.asarray(snap["land"], dtype=bool)
    best_cell = int(np.argmax(np.where(land, elev, -1e9)))
    lon, lat = river_sources._cell_lon_lat(best_cell, snap["width"], snap["height"])
    trace = river_sources.trace_on_world(str(base), {
        "lon": lon, "lat": lat, "kind": "spring", "regime": "perennial", "strength_m3s": 1200.0,
    })
    assert trace["on_land"] is True
    assert len(trace["course_points"]) >= 2

    op = {
        "id": "edit_rv3_source_1",
        "domain": "hydrology",
        "feature_type": "river_source",
        "action": "source",
        "feature_name": "Highland Spring",
        "feature_action_label": "Add river source Highland Spring",
        "kind": "spring",
        "regime": "perennial",
        "strength_m3s": 1200.0,
        "radius_km": 0.0,
        "lon": lon,
        "lat": lat,
        "points": [[lon, lat]],
        "traced_points": trace["course_points"],
        "geometry": {"type": "Point", "coordinates": [lon, lat]},
    }
    edits = {"feature_removals": [op]}
    planned = edit_plan.plan(edits)
    assert planned["needs"]["stage"] == "hydrology"

    fast, fast_log = run_rebuild(base, edits, "fast", keep=True)
    assert "rebuild resumes after glaciation" in fast_log and "did not hold" not in fast_log, fast_log
    full, _ = run_rebuild(base, edits, "full", keep=False)

    with np.load(fast / "world_data.npz") as a, np.load(full / "world_data.npz") as b:
        assert sorted(a.files) == sorted(b.files)
        for key in ("elevation", "is_river", "discharge_mean_m3s", "channel_receiver", "lake_mask"):
            if key in a.files:
                np.testing.assert_array_equal(a[key], b[key])

    fast_out = river_lines.outcomes(str(fast))
    full_out = river_lines.outcomes(str(full))
    assert fast_out == full_out
    assert len(fast_out["sources"]) == 1
    src_row = fast_out["sources"][0]
    assert src_row["id"] == "edit_rv3_source_1"
    assert src_row["name"] == "Highland Spring"
    assert src_row["traced_cells"] >= 1
    assert 0.0 <= src_row["kept_share"] <= 1.0
    assert src_row["mouth_discharge_m3s"] > 0.0
