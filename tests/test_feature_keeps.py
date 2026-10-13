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


def test_a_keep_is_offered_on_settlements_roads_and_rivers_and_reaches_settlement_suitability():
    from world.cell_inspector import FEATURE_EDIT_ACTIONS
    from world.edit_plan import plan
    assert {kind for kind, actions in FEATURE_EDIT_ACTIONS.items() if "keep" in actions} == {
        "settlement", "route", "river", "lake"}
    priced = plan({"feature_removals": [dict(_keep("t1", 1, 6), id="edit_keep_t1")]})
    assert priced["edits"][0]["needs"] == "civilization"


# ---------------------------------------------------------------------------
# Roads
# ---------------------------------------------------------------------------

def test_a_kept_road_remembers_its_two_places_and_its_line(tmp_path):
    from tests.test_feature_routes_realms import _saved_world
    _saved_world(tmp_path)
    built = build_keep_operation(str(tmp_path), "settlement:road:C1~s1",
                                 expected_revision="r0007")
    operation = built["operation"]
    assert operation["action"] == "keep" and operation["feature_type"] == "road"
    assert operation["feature_roles"] == ["C1", "s1"]
    assert operation["feature_action_label"] == "Keep the Namar–Orda road on its line"
    assert len(operation["path"]) == 4 and operation["path"][0] == [-135.0, 45.0]


def _flat_roads(max_link_km, operations, secondary=((3, 11),)):
    from dataclasses import replace
    from types import SimpleNamespace
    import numpy as np
    from world.config import CONFIG
    from world.feature_edits import configure_route_feature_changes, report_route_feature_changes
    from world.settlement import Settlements
    shape = (8, 24)  # wide enough that the short way is not round the back
    grid = Grid(shape[1], shape[0], 1000.0)
    config = replace(CONFIG, build_roads=True, road_coarsen=1, road_max_link_km=max_link_km)
    civilization = SimpleNamespace(
        cradles=[{"row": 3, "col": 2, "coast_distance_km": 9999.0}],
        secondary=[{"row": row, "col": col, "coast_distance_km": 9999.0}
                   for row, col in secondary])
    hydrology = SimpleNamespace(max_slope=np.zeros(shape), is_river=np.zeros(shape, dtype=bool))
    settlement = Settlements(grid, config, np.zeros(shape), np.ones(shape, dtype=bool),
                             hydrology, np.zeros(shape, dtype=np.int16), civilization)
    configure_route_feature_changes(grid, settlement, operations)
    settlement.build_routes()
    return grid, settlement, report_route_feature_changes(settlement, operations)


def _road_keep(grid, cells):
    return {"id": "edit_keep_road", "domain": "settlement", "action": "keep",
            "feature_type": "road", "feature_id": "settlement:road:C1~s1",
            "feature_roles": ["C1", "s1"], "lat": 0.0, "lon": 0.0,
            "path": [[float(grid.lon_deg[col]), float(grid.lat_deg[row])] for row, col in cells]}


def test_a_kept_road_joins_its_places_beyond_the_usual_reach():
    grid, settlement, _ = _flat_roads(10.0, [])
    assert settlement.roads == []
    straight = [(3, col) for col in range(2, 12)]
    grid, settlement, reports = _flat_roads(10.0, [_road_keep(grid, straight)])
    assert [sorted(ends) for ends in settlement.road_ends] == [["C1", "s1"]]
    assert reports[0]["status"] == "applied" and reports[0]["followed_share"] == 1.0


def test_a_kept_road_follows_its_old_line_rather_than_the_shortest_one():
    grid, settlement, _ = _flat_roads(10000.0, [])
    assert max(int(row) for row, _col in settlement.roads[0]) <= 4  # straight across
    bend = ([(row, 2) for row in range(3, 7)] + [(6, col) for col in range(3, 11)]
            + [(row, 11) for row in range(6, 2, -1)])
    grid, settlement, reports = _flat_roads(10000.0, [_road_keep(grid, bend)])
    assert max(int(row) for row, _col in settlement.roads[0]) == 6
    assert reports[0]["followed_share"] >= 0.9


def test_a_kept_road_joins_the_places_at_the_ends_of_its_line_when_roles_move():
    # A rebuild renumbered the places: the town the road ran to is s2 now, and
    # s1 is a new place far off. The road stays with the town at its line's end.
    grid, _settlement, _ = _flat_roads(10.0, [])
    straight = [(3, col) for col in range(2, 12)]
    keep = _road_keep(grid, straight)
    grid, settlement, reports = _flat_roads(10.0, [keep], secondary=((6, 20), (3, 11)))
    assert [sorted(ends) for ends in settlement.road_ends] == [["C1", "s2"]]
    assert reports[0]["status"] == "applied" and reports[0]["followed_share"] == 1.0
