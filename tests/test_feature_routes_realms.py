"""Durable least-cost route and generated-realm frontier edits."""

from __future__ import annotations

import json
from dataclasses import replace
from types import SimpleNamespace

import numpy as np

from world.feature_edits import (
    apply_realm_feature_changes,
    configure_route_feature_changes,
    report_route_feature_changes,
)
from world.feature_realm import build_realm_feature_operation
from world.feature_routes import (
    build_route_feature_operation,
    route_selection_mask,
    saved_routes,
)
from world.config import CONFIG
from world.settlement import Settlements
from world.sphere import Grid


def _saved_world(tmp_path):
    shape = (6, 12)
    land = np.ones(shape, dtype=bool)
    realm = np.full(shape, -1, dtype=np.int16)
    realm[1:5, 1:7] = 0
    np.savez_compressed(
        tmp_path / "world_data.npz", elevation=np.zeros(shape), land=land,
        realm=realm)
    (tmp_path / "world.json").write_text(json.dumps({
        "active_revision": "r0007",
    }))
    (tmp_path / "world_config.json").write_text(json.dumps({
        "radius_km": 1000.0, "road_coarsen": 2,
    }))
    (tmp_path / "world_summary.json").write_text(json.dumps({
        "cradles": [{"row": 1, "col": 1}],
        "secondary_centres": [{"row": 4, "col": 8}],
        "names": {
            "cities": {"C1": "Namar", "s1": "Orda"},
            "realms": {"C1": "Namar Reach"},
        },
    }))
    # Deliberately omit road_ends: old saved worlds must infer endpoint roles.
    (tmp_path / "atlas_source.json").write_text(json.dumps({
        "schema_version": 2,
        "civilization": {
            "cradles": [{"row": 1, "col": 1}],
            "secondary": [{"row": 4, "col": 8}],
        },
        "settlement": {
            "roads": [[[1, 1], [2, 2], [3, 4], [4, 8]]],
            "road_class": ["spur"],
            "sea_lanes": [],
        },
    }))
    return shape, realm


def test_old_saved_route_gets_stable_endpoint_identity_and_preview(tmp_path):
    shape, _realm = _saved_world(tmp_path)
    routes = saved_routes(str(tmp_path), shape)
    assert [route["id"] for route in routes] == [
        "settlement:road:C1~s1"]
    assert route_selection_mask(
        str(tmp_path), routes[0]["id"], shape).sum() >= 8
    result = build_route_feature_operation(
        str(tmp_path), routes[0]["id"], "reroute",
        latitude=15.0, longitude=-105.0,
        expected_revision="r0007")
    assert result["operation"]["feature_roles"] == ["C1", "s1"]
    assert result["operation"]["avoid_radius_km"] == 180.0
    assert "least travel cost" in result["summary"]["statement"]


def test_route_pair_changes_are_installed_before_pathfinding_and_reported():
    grid = Grid(12, 6, 1000.0)

    class RouteTarget:
        _route_key = staticmethod(Settlements._route_key)

    target = RouteTarget()
    operation = {
        "id": "edit_route_123456",
        "domain": "settlement",
        "action": "reroute",
        "feature_type": "road",
        "feature_id": "settlement:road:C1~s1",
        "feature_roles": ["C1", "s1"],
        "lat": float(grid.lat_deg[2]),
        "lon": float(grid.lon_deg[4]),
    }
    configure_route_feature_changes(grid, target, [operation])
    change = target.route_feature_changes[("road", ("C1", "s1"))]
    assert change["anchor"] == (2, 4)
    target.route_edit_counts[operation["id"]] = 1
    assert report_route_feature_changes(target, [operation])[0]["status"] == "applied"


def test_route_removal_excludes_the_pair_inside_the_least_cost_builder():
    shape = (8, 16)
    grid = Grid(shape[1], shape[0], 1000.0)
    config = replace(
        CONFIG, build_roads=True, road_coarsen=1,
        road_max_link_km=10000.0)
    civilization = SimpleNamespace(
        cradles=[{"row": 3, "col": 2, "coast_distance_km": 9999.0}],
        secondary=[{"row": 3, "col": 11, "coast_distance_km": 9999.0}],
    )
    hydrology = SimpleNamespace(
        max_slope=np.zeros(shape), is_river=np.zeros(shape, dtype=bool))
    settlement = Settlements(
        grid, config, np.zeros(shape), np.ones(shape, dtype=bool),
        hydrology, np.zeros(shape, dtype=np.int16), civilization)
    operation = {
        "id": "edit_route_remove_123456",
        "domain": "settlement", "action": "remove",
        "feature_type": "road",
        "feature_id": "settlement:road:C1~s1",
        "feature_roles": ["C1", "s1"],
        "lat": float(grid.lat_deg[3]), "lon": float(grid.lon_deg[6]),
    }
    configure_route_feature_changes(grid, settlement, [operation])
    settlement.build_routes()
    assert settlement.roads == []
    assert report_route_feature_changes(
        settlement, [operation])[0]["status"] == "applied"


def _two_hearth_world():
    """Two hearths facing each other across flat, uniform ground."""
    shape = (16, 32)
    grid = Grid(shape[1], shape[0], 1000.0)
    config = replace(CONFIG, build_realms=True, road_coarsen=1,
                     n_minor_realms=0, wilderness_share=0.0,
                     realm_max_cost=1.0e9)
    civilization = SimpleNamespace(
        cradles=[{"row": 8, "col": 4, "coast_distance_km": 9999.0,
                  "suitability": 1.0, "nation_realm_name": "Vael"},
                 {"row": 8, "col": 20, "coast_distance_km": 9999.0,
                  "suitability": 1.0, "nation_realm_name": "Skell"}],
        secondary=[])
    hydrology = SimpleNamespace(
        max_slope=np.zeros(shape), is_river=np.zeros(shape, dtype=bool))
    return shape, grid, config, civilization, hydrology


def _held(settlement, grid, points):
    from world.drawn_rivers import polygon_mask
    mask = polygon_mask(points, grid.w, grid.h)
    inside = settlement.realm[mask]
    return float((inside == 0).mean()) if inside.size else 0.0


def test_a_drawn_border_makes_its_own_ground_cheap_and_a_rivals_dear():
    # Two identical hearths on featureless ground split it down the middle.
    # A border drawn well past the middle should move the frontier towards the
    # rival -- without forcing it, and without touching a world nobody drew.
    shape, grid, config, civilization, hydrology = _two_hearth_world()
    # Vael's drawn country reaches well past the halfway line, and stays
    # under 180 degrees wide so the seam unwrap cannot read it inside out.
    points = [[-120.0, 70.0], [45.0, 70.0], [45.0, -70.0], [-120.0, -70.0]]
    drawn = [{"name": "Vael", "colour": "#e4b85f", "points": points}]

    plain = Settlements(grid, config, np.zeros(shape), np.ones(shape, dtype=bool),
                        hydrology, np.zeros(shape, dtype=np.int16), civilization)
    plain.build_realms()
    bordered = Settlements(grid, config, np.zeros(shape), np.ones(shape, dtype=bool),
                           hydrology, np.zeros(shape, dtype=np.int16), civilization,
                           drawn_realms=drawn)
    bordered.build_realms()

    before, after = _held(plain, grid, points), _held(bordered, grid, points)
    assert before < 0.7, "the frontier falls near the midpoint without a border"
    assert after > 0.85, (before, after)
    # The rival still exists; a border is a price, not a wall.
    assert int((bordered.realm == 1).sum()) > 0

    # A world nobody drew on is untouched by any of this.
    ignored = Settlements(grid, config, np.zeros(shape), np.ones(shape, dtype=bool),
                          hydrology, np.zeros(shape, dtype=np.int16), civilization,
                          drawn_realms=[])
    ignored.build_realms()
    assert np.array_equal(ignored.realm, plain.realm)

    # And the knob turns it off without removing the drawing.
    off = Settlements(grid, replace(config, drawn_realm_hold=0.0),
                      np.zeros(shape), np.ones(shape, dtype=bool), hydrology,
                      np.zeros(shape, dtype=np.int16), civilization,
                      drawn_realms=drawn)
    off.build_realms()
    assert np.array_equal(off.realm, plain.realm)


def test_realm_preview_and_replay_move_one_band_but_protect_places(tmp_path):
    shape, realm = _saved_world(tmp_path)
    feature_id = "settlement:realm:0:2-3"
    preview = build_realm_feature_operation(
        str(tmp_path), feature_id, "shrink", expected_revision="r0007")
    assert preview["summary"]["changed_cells"] > 0
    assert preview["operation"]["feature_name"] == "Namar Reach"

    grid = Grid(shape[1], shape[0], 1000.0)
    civilization = SimpleNamespace(
        cradles=[{"row": 1, "col": 1}], secondary=[])

    class Settlement(SimpleNamespace):
        def find_passes(self):
            self.pass_refreshes += 1

    settlement = Settlement(
        realm=realm.copy(), civ=civilization, pass_refreshes=0)
    operation = dict(preview["operation"], id="edit_realm_123456")
    reports = apply_realm_feature_changes(
        grid, np.ones(shape, dtype=bool), settlement, [operation])
    assert reports[0]["status"] == "applied"
    assert settlement.realm[1, 1] == 0  # generated settlement is protected
    assert reports[0]["affected_cells"] == preview["summary"]["changed_cells"]
    assert settlement.pass_refreshes == 1
