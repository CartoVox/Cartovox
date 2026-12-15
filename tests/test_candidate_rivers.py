"""Tests for the RV2a reserved revisioned layer seam (world/candidate_rivers.py)."""
from __future__ import annotations

import numpy as np

from world import candidate_rivers, edit_plan


def test_landmass_attached_nodes_carry_through_transform_while_geographic_stay_fixed():
    layer = candidate_rivers.normalise_layer({
        "revision": 2,
        "rivers": [{
            "id": "r1",
            "name": "Northrun",
            "nodes": [
                {"anchor": "landmass", "landmass_id": "L1", "lon": 10.0, "lat": 20.0},
                {"anchor": "landmass", "landmass_id": "L1", "lon": 14.0, "lat": 20.0},
                {"anchor": "geographic", "lon": 18.0, "lat": 20.0},
            ],
        }],
    })
    before_digest = candidate_rivers.layer_digest(layer)
    moved = candidate_rivers.carry_through_transform(
        layer,
        {"kind": "transform", "target_ids": ["L1"], "pivot": [10.0, 20.0],
         "dest": [25.0, 35.0], "turn_deg": 90.0, "scale": 1.0},
    )
    assert moved["revision"] == 3
    assert candidate_rivers.layer_digest(moved) != before_digest
    nodes = moved["rivers"][0]["nodes"]
    # Pivot node moves straight to dest (25, 35); second node rotated 90° clockwise -> (25, 31).
    assert nodes[0]["lon"] == 25.0 and nodes[0]["lat"] == 35.0
    assert nodes[1]["lon"] == 25.0 and nodes[1]["lat"] == 31.0
    # Geographic-anchored node stays pinned at (18, 20).
    assert nodes[2]["lon"] == 18.0 and nodes[2]["lat"] == 20.0


def test_cut_delete_and_missing_outlet_flags_and_compile_to_rv2b_ops():
    layer = candidate_rivers.normalise_layer({
        "revision": 1,
        "rivers": [
            {"id": "kept", "name": "Coastward", "nodes": [
                {"anchor": "landmass", "landmass_id": "L1", "lon": 0.0, "lat": 0.0},
                {"anchor": "landmass", "landmass_id": "L1", "lon": 5.0, "lat": 0.0},
            ]},
            {"id": "gone", "name": "Sunk", "nodes": [
                {"anchor": "landmass", "landmass_id": "L2", "lon": 40.0, "lat": 10.0},
                {"anchor": "landmass", "landmass_id": "L2", "lon": 45.0, "lat": 10.0},
            ]},
        ],
    })
    cut = candidate_rivers.carry_through_transform(
        layer, {"kind": "cut", "bbox": [-2.0, -2.0, 2.0, 2.0]}
    )
    assert "cut_for_review" in cut["rivers"][0]["flags"]
    deleted = candidate_rivers.carry_through_transform(
        cut, {"kind": "delete", "target_ids": ["L2"]}
    )
    assert "landmass_deleted" in deleted["rivers"][1]["flags"]

    # All-land mask -> mouth has no ocean outlet -> flagged "missing_outlet".
    all_land = np.ones((18, 36), dtype=bool)
    checked = candidate_rivers.review_outlets(deleted, all_land)
    assert "missing_outlet" in checked["rivers"][0]["flags"]

    # Compile skips deleted landmass rivers and emits hydrology ops that plan at hydrology.
    ops = candidate_rivers.compile_to_river_lines(checked)
    assert len(ops) == 1
    assert ops[0]["name"] == "Coastward"
    assert ops[0]["spline_nodes"] == [[0.0, 0.0], [5.0, 0.0]]
    planned = edit_plan.plan({"feature_removals": ops})
    assert planned["needs"]["stage"] == "hydrology"
