"""A settlement the author keeps stands on its cell through every rebuild."""

from __future__ import annotations

import pytest

from world.feature_edits import apply_civilization_feature_changes
from world.feature_keeps import build_keep_operation
from world.sphere import Grid
from tests.test_feature_civilization import _Civilization, _pixels, _world

GRID = Grid(8, 5, 1000.0)


def _keep(role: str, row: int, col: int) -> dict:
    return {"domain": "civilization", "action": "keep", "feature_type": "settlement",
            "feature_id": f"civilization:settlement:{role}", "feature_role": role,
            "lat": 90.0 - (row + 0.5) * 36.0, "lon": -180.0 + (col + 0.5) * 45.0}


def test_the_keep_edit_names_the_place_and_where_it_stands(tmp_path):
    _world(tmp_path)
    built = build_keep_operation(str(tmp_path), "civilization:settlement:C1",
                                 expected_revision="r0004")
    operation = built["operation"]
    assert operation["action"] == "keep" and operation["feature_role"] == "C1"
    assert operation["feature_action_label"] == "Keep Namar in place"
    assert (operation["lat"], operation["lon"]) == (36.0, -67.5)
    assert operation["settlement_tier"] == "capital"
    assert _pixels(built["preview_overlay"])[1, 2, 3] > 0
    with pytest.raises(RuntimeError):
        build_keep_operation(str(tmp_path), "civilization:settlement:C1",
                             expected_revision="r0001")
    with pytest.raises(ValueError):
        build_keep_operation(str(tmp_path), "hydrology:river:3")


def test_a_rebuild_holds_each_kept_settlement_or_says_why_not(tmp_path):
    land = _world(tmp_path)
    civilization = _Civilization(land)
    reports = apply_civilization_feature_changes(GRID, civilization, [
        _keep("t1", 1, 6),   # still standing where it was kept
        _keep("C1", 1, 3),   # drifted one cell by the rebuild
        _keep("t2", 3, 1),   # nothing of its kind nearby: founded again
        _keep("t3", 4, 7),   # the sea has taken the cell
        _keep("t4", 2, 3),   # a regional centre stands there now
    ])
    assert [(row["status"], row.get("kept")) for row in reports] == [
        ("applied", "in place"), ("applied", "moved back"),
        ("applied", "founded again"), ("released", None), ("released", None)]
    assert "sea" in reports[3]["reason"] and "another kind" in reports[4]["reason"]
    capital = civilization.cradles[0]
    assert (capital["row"], capital["col"]) == (1, 3)
    # What the capital carried (its brief realm) moved back with it.
    assert capital["nation_realm_id"] == "brief-1"
    assert (civilization.towns[-1]["row"], civilization.towns[-1]["col"]) == (3, 1)
    assert civilization.towns[-1]["author_kept"] is True
    assert civilization.port_refreshes == 1


def test_a_keep_is_offered_on_settlements_and_reaches_settlement_suitability():
    from world.cell_inspector import FEATURE_EDIT_ACTIONS
    from world.edit_plan import plan
    assert "keep" in FEATURE_EDIT_ACTIONS["settlement"]
    assert not any("keep" in actions for kind, actions in FEATURE_EDIT_ACTIONS.items()
                   if kind != "settlement")
    priced = plan({"feature_removals": [dict(_keep("t1", 1, 6), id="edit_keep_t1")]})
    assert priced["edits"][0]["needs"] == "civilization"
