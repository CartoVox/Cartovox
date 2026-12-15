"""RV2b: selecting any generated river as an editable spline and resuming at hydrology."""

from __future__ import annotations

import json
import os
import shutil
from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest

from world import edit_plan, river_lines, stage_checkpoint as checkpoint


def _synthetic_globe(world_dir: Path, *, width: int = 60, height: int = 30):
    world_dir.mkdir(parents=True, exist_ok=True)
    land = np.ones((height, width), dtype=bool)
    land[:, 0] = False
    land[:, -1] = False
    elevation = np.linspace(1200.0, 20.0, width, dtype=np.float32)[None, :] * np.ones((height, 1), dtype=np.float32)
    elevation[:, 0] = -200.0
    elevation[:, -1] = -200.0
    is_river = np.zeros((height, width), dtype=bool)
    receiver = np.full(height * width, -1, dtype=np.int32)
    discharge = np.zeros((height, width), dtype=np.float32)
    basin = np.ones((height, width), dtype=np.int32)
    # Build a gently meandering 20-cell river from col 10 -> col 30 around row 15.
    cells = []
    for step in range(21):
        col = 10 + step
        row = 15 + int(round(2.0 * np.sin(step * 0.45)))
        cells.append(row * width + col)
    for i, cell in enumerate(cells):
        r, c = divmod(cell, width)
        is_river[r, c] = True
        discharge[r, c] = float(80.0 + i * 25.0)
        if i + 1 < len(cells):
            receiver[cell] = cells[i + 1]
    np.savez(
        world_dir / "world_data.npz",
        elevation=elevation,
        land=land,
        is_river=is_river,
        channel_receiver=receiver,
        discharge_mean_m3s=discharge,
        drainage_basin_id=basin,
    )
    graph = {
        "river_reaches": [
            {
                "id": 1,
                "river_course": 1,
                "downstream_reach": -1,
                "cells": [int(c) for c in cells],
            }
        ],
        "drainage_basins": [{"id": 1, "name": "Silvermere Basin"}],
    }
    (world_dir / "hydrology_graph.json").write_text(json.dumps(graph), encoding="utf-8")
    from world.naming import REGISTRY_FILE
    (world_dir / REGISTRY_FILE).write_text(
        json.dumps({"records": [{"id": "rivers:R1", "type": "rivers", "canonical": "Silvermere River"}]}),
        encoding="utf-8",
    )
    return cells, width, height


def test_simplify_nodes_reduces_dense_channel_and_preserves_endpoints():
    pts = [[float(i), float(np.sin(i * 0.25) * 3.0)] for i in range(60)]
    nodes = river_lines._simplify_nodes(pts, max_nodes=12, min_nodes=4)
    assert 4 <= len(nodes) <= 12
    assert nodes[0] == [round(pts[0][0], 4), round(pts[0][1], 4)]
    assert nodes[-1] == [round(pts[-1][0], 4), round(pts[-1][1], 4)]


def test_list_and_pick_river_by_click_and_by_rank(tmp_path):
    world_dir = tmp_path / "globe"
    cells, width, height = _synthetic_globe(world_dir)
    listed = river_lines.list_rivers(str(world_dir))
    assert len(listed) == 1
    assert listed[0]["name"] == "Silvermere River"
    assert listed[0]["rank"] == 1

    by_rank = river_lines.pick_river(str(world_dir), river_rank=1)
    assert by_rank["found"] is True
    assert by_rank["river"] == "Silvermere River"
    assert 4 <= len(by_rank["nodes"]) <= 24
    assert len(by_rank["course"]["points"]) == len(cells)

    mid_r, mid_c = divmod(cells[10], width)
    mid_lon = -180.0 + (mid_c + 0.5) * 360.0 / width
    mid_lat = 90.0 - (mid_r + 0.5) * 180.0 / height
    by_click = river_lines.pick_river(str(world_dir), mid_lon, mid_lat)
    assert by_click["found"] is True
    assert by_click["river"] == "Silvermere River"
    assert by_click["nodes"] == by_rank["nodes"]

    missed = river_lines.pick_river(str(world_dir), -170.0, 80.0)
    assert missed["found"] is False

    out = river_lines.outcomes(str(world_dir))
    assert out["rivers"] == listed


def test_list_rivers_falls_back_to_atlas_source_on_flat_sheets(tmp_path):
    world_dir = tmp_path / "ring"
    world_dir.mkdir(parents=True)
    atlas = {
        "rivers": [
            {"rank": 1, "name": "Rimway Stream", "discharge_m3s": 420.0,
             "points": [[10.0, 2.0], [12.0, 3.0], [14.0, 2.5], [16.0, 4.0]]}
        ]
    }
    (world_dir / "atlas_source.json").write_text(json.dumps(atlas), encoding="utf-8")
    listed = river_lines.list_rivers(str(world_dir))
    assert len(listed) == 1
    assert listed[0]["name"] == "Rimway Stream"


def test_reshaped_river_spline_plans_hydrology_and_resumed_matches_full(tmp_path, monkeypatch):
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
            "rv2b-probe", 7, "balanced", edits_arg,
            output_dir=str(live), register=False, name_continuity=True,
            log_callback=log.append, merge_existing=True,
        )
        target = tmp_path / name
        shutil.rmtree(target, ignore_errors=True)
        os.rename(live, target)
        return target, "\n".join(log)

    # First rebuild caches the stage points under the studio rebuild config.
    base, _ = run_rebuild(built, {}, "base", keep=True)
    rivers = river_lines.list_rivers(str(base))
    assert rivers, "built world should have at least one river"
    picked = river_lines.pick_river(str(base), river_rank=rivers[0]["rank"])
    assert picked["found"] is True
    nodes = [list(pt) for pt in picked["nodes"]]
    mid = len(nodes) // 2
    nodes[mid] = [round(nodes[mid][0] + 1.2, 4), round(nodes[mid][1] + 0.8, 4)]

    op = {
        "id": "spline_rv2b_1",
        "domain": "hydrology",
        "action": "draw",
        "feature_type": "river",
        "feature_name": picked["river"] or "River 1",
        "feature_action_label": f"Draw {picked['river'] or 'River 1'}",
        "name": picked["river"] or "River 1",
        "points": nodes,
        "spline_nodes": nodes,
        "replaces": picked["course"],
        "lon": nodes[mid][0],
        "lat": nodes[mid][1],
        "geometry": {"type": "Point", "coordinates": [nodes[mid][0], nodes[mid][1]]},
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
    assert river_lines.outcomes(str(fast)) == river_lines.outcomes(str(full))
