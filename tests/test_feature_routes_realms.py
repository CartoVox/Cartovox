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
    # Where the line ended, cell centres of its first and last points.
    assert result["operation"]["feature_ends"] == [[-135.0, 45.0], [75.0, -45.0]]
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


def test_a_route_removal_follows_its_places_when_a_rebuild_renumbers_them():
    # Saved when the road ran C1 to s1 at column 11. The rebuild numbered a
    # new place s1 and the old one s2: the removal takes the road between
    # the places at its line's ends, not the one that now carries its roles.
    shape = (8, 24)
    grid = Grid(shape[1], shape[0], 1000.0)
    config = replace(CONFIG, build_roads=True, road_coarsen=1,
                     road_max_link_km=10000.0)
    civilization = SimpleNamespace(
        cradles=[{"row": 3, "col": 2, "coast_distance_km": 9999.0}],
        secondary=[{"row": 6, "col": 20, "coast_distance_km": 9999.0},
                   {"row": 3, "col": 11, "coast_distance_km": 9999.0}])
    hydrology = SimpleNamespace(
        max_slope=np.zeros(shape), is_river=np.zeros(shape, dtype=bool))
    settlement = Settlements(
        grid, config, np.zeros(shape), np.ones(shape, dtype=bool),
        hydrology, np.zeros(shape, dtype=np.int16), civilization)
    operation = {
        "id": "edit_route_remove_renumbered",
        "domain": "settlement", "action": "remove", "feature_type": "road",
        "feature_id": "settlement:road:C1~s1", "feature_roles": ["C1", "s1"],
        "feature_ends": [[float(grid.lon_deg[2]), float(grid.lat_deg[3])],
                         [float(grid.lon_deg[11]), float(grid.lat_deg[3])]],
        "lat": float(grid.lat_deg[3]), "lon": float(grid.lon_deg[6]),
    }
    configure_route_feature_changes(grid, settlement, [operation])
    settlement.build_routes()
    joined = sorted(sorted(ends) for ends in settlement.road_ends)
    assert ["C1", "s2"] not in joined
    assert ["C1", "s1"] in joined
    assert report_route_feature_changes(
        settlement, [operation])[0]["status"] == "applied"


def test_a_sea_lane_removal_follows_its_harbours_when_a_rebuild_renumbers_them():
    shape = (8, 24)
    grid = Grid(shape[1], shape[0], 1000.0)
    land = np.zeros(shape, dtype=bool)
    land[:, 0:3] = land[:, 10:13] = land[:, 20:23] = True
    config = replace(CONFIG, build_roads=False, build_sea_lanes=True,
                     road_coarsen=1, sea_lane_max_km=100000.0,
                     port_max_coast_km=1e9)
    civilization = SimpleNamespace(
        cradles=[{"row": 3, "col": 2, "coast_distance_km": 1.0}],
        secondary=[{"row": 3, "col": 20, "coast_distance_km": 1.0},
                   {"row": 3, "col": 10, "coast_distance_km": 1.0}])
    hydrology = SimpleNamespace(
        max_slope=np.zeros(shape), is_river=np.zeros(shape, dtype=bool))
    settlement = Settlements(
        grid, config, np.where(land, 100.0, -3000.0), land, hydrology,
        np.zeros(shape, dtype=np.int16), civilization)
    # Saved when the lane ran from C1's quay at column 3 to s1's at column 9.
    operation = {
        "id": "edit_lane_remove_renumbered",
        "domain": "settlement", "action": "remove", "feature_type": "sea_lane",
        "feature_id": "settlement:sea_lane:C1~s1", "feature_roles": ["C1", "s1"],
        "feature_ends": [[float(grid.lon_deg[3]), float(grid.lat_deg[3])],
                         [float(grid.lon_deg[9]), float(grid.lat_deg[3])]],
        "lat": float(grid.lat_deg[3]), "lon": float(grid.lon_deg[6]),
    }
    configure_route_feature_changes(grid, settlement, [operation])
    settlement.build_sea_lanes()
    joined = sorted(sorted(roles) for roles in settlement.sea_lane_roles)
    assert ["C1", "s2"] not in joined
    assert ["C1", "s1"] in joined
    assert report_route_feature_changes(
        settlement, [operation])[0]["status"] == "applied"


def _two_hearth_world():
    """Two hearths facing each other across flat, uniform ground."""
    shape = (16, 32)
    grid = Grid(shape[1], shape[0], 1000.0)
    config = replace(CONFIG, build_realms=True, road_coarsen=1,
                     n_minor_realms=0, wilderness_share=0.0,
                     realm_reach_km=4000.0)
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
    bordered = Settlements(grid, replace(config, drawn_realm_hold=0.75),
                           np.zeros(shape), np.ones(shape, dtype=bool),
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


def test_full_strength_drawn_realms_keep_the_land_inside_their_borders():
    """A traced realm is author canon at the default full border strength.

    Five-realm imports can span much farther than the ordinary 4,000 km reach
    ceiling. They used to return as small coloured islands surrounded by
    wilderness even when every border had a pinned capital. Water inside a
    polygon is irrelevant; every land cell inside belongs to the realm.
    """
    from world.drawn_rivers import evaluate_realms, polygon_mask

    shape = (36, 72)
    grid = Grid(shape[1], shape[0], 6371.0)
    config = replace(CONFIG, build_realms=True, road_coarsen=2,
                     n_minor_realms=0, wilderness_share=0.28,
                     realm_reach_km=4000.0, drawn_realm_hold=1.0)
    land = np.zeros(shape, dtype=bool)
    land[12:24, 2:34] = True
    land[12:24, 38:70] = True
    land[15:18, 8:15] = False       # inland water inside the west border
    land[18:22, 52:62] = False      # and inside the east border
    realms = [
        {"name": "West", "colour": "#e4b85f",
         "points": [[-170, 80], [-5, 80], [-5, -80], [-170, -80]]},
        {"name": "East", "colour": "#729ad1",
         "points": [[5, 80], [170, 80], [170, -80], [5, -80]]},
    ]
    civilization = SimpleNamespace(
        cradles=[
            {"row": 18, "col": 12, "coast_distance_km": 9999.0,
             "suitability": 1.0, "nation_realm_name": "West"},
            {"row": 18, "col": 50, "coast_distance_km": 9999.0,
             "suitability": 1.0, "nation_realm_name": "East"},
        ],
        secondary=[
            {"row": row, "col": column, "coast_distance_km": 9999.0,
             "suitability": 0.8 - index * 0.02}
            for index, (row, column) in enumerate([
                (8, 8), (8, 24), (8, 40), (8, 56),
                (26, 8), (26, 24), (26, 40), (26, 56),
            ])
        ],
        towns=[])
    hydrology = SimpleNamespace(
        max_slope=np.zeros(shape), is_river=np.zeros(shape, dtype=bool))
    settlement = Settlements(
        grid, config, np.zeros(shape), land, hydrology,
        np.zeros(shape, dtype=np.int16), civilization, drawn_realms=realms)

    settlement.build_realms()

    assert len(settlement.realm_seats) == 2, (
        "zero minor realms must not silently grow extra seats on a traced map")
    for owner, realm in enumerate(realms):
        mask = polygon_mask(realm["points"], grid.w, grid.h)
        claimed_land = mask & land
        assert claimed_land.any()
        assert np.all(settlement.realm[claimed_land] == owner)
    assert np.all(settlement.realm[~land] == -1)
    assert settlement.realm_reach["drawn_border_mode"] == "fixed"
    report = evaluate_realms(
        realms, settlement.realm, {"C1": "West", "C2": "East"}, land=land)
    assert report["honoured_count"] == 2
    assert all(row["coverage_share"] == 1.0 for row in report["realms"])
    assert all(row["wilderness_share"] == 0.0 for row in report["realms"])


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


def _crowded_world(**overrides):
    """A featureless planet with far more candidate capitals than hearths."""
    shape = (72, 144)
    grid = Grid(shape[1], shape[0], 6100.0)
    config = replace(CONFIG, build_realms=True, road_coarsen=2,
                     wilderness_share=0.25, **overrides)
    rng = np.random.default_rng(5)

    def places(count, offset):
        rows = rng.integers(8, shape[0] - 8, count)
        columns = rng.integers(0, shape[1], count)
        return [{"row": int(r), "col": int(c), "suitability": float(s),
                 "coast_distance_km": 9999.0}
                for r, c, s in zip(rows, columns,
                                   np.linspace(0.9, 0.2, count) + offset)]

    civilization = SimpleNamespace(
        cradles=places(6, 0.05), secondary=places(12, 0.0),
        towns=places(120, -0.05))
    hydrology = SimpleNamespace(
        max_slope=np.zeros(shape), is_river=np.zeros(shape, dtype=bool))
    return Settlements(grid, config, np.zeros(shape),
                       np.ones(shape, dtype=bool), hydrology,
                       np.zeros(shape, dtype=np.int16), civilization)


def _realm_shares(settlement):
    realm = settlement.realm
    rows = np.cos(np.deg2rad(
        90.0 - (np.arange(realm.shape[0]) + 0.5) * 180.0 / realm.shape[0]))
    area = np.repeat(rows[:, None], realm.shape[1], axis=1)
    total = float(area.sum())
    return {int(owner): float(area[realm == owner].sum()) / total
            for owner in np.unique(realm) if int(owner) >= 0}


def test_a_planet_is_not_divided_between_a_handful_of_empires():
    """The reported fault: "massive continent spanning empires".

    A world used to seat a fixed dozen capitals and give each an unbounded
    reach, so the largest of them took a quarter to two fifths of all the
    land. The seat count now follows the ground there is to rule and the reach
    is a real distance, so the same world comes out as countries.
    """
    world = _crowded_world()
    world.build_realms()
    shares = _realm_shares(world)

    assert len(shares) > 3 * len(world.civ.cradles)
    assert max(shares.values()) < 0.12, sorted(shares.values())[-4:]
    assert sum(sorted(shares.values())[-3:]) < 0.30
    # Every capital rules the ground it stands on, so nothing downstream
    # describes a realm that is nowhere on the map.
    assert set(range(len(world.realm_seats))) <= set(shares)


def test_the_reach_setting_trades_country_size_for_country_count():
    """Lower the reach and a world gets more, smaller countries — until the
    capitals run out, and then it says so instead of pretending."""
    small = _crowded_world(realm_reach_km=900.0)
    large = _crowded_world(realm_reach_km=3400.0)
    small.build_realms()
    large.build_realms()
    smaller, larger = _realm_shares(small), _realm_shares(large)
    assert max(smaller.values()) < max(larger.values())
    assert len(smaller) > len(larger)
    # At a reach this short the seat ceiling binds before the ruled share is
    # met. The alternative — stretching one realm across the gap — is the
    # empire this whole solve exists to prevent, so the shortfall is reported
    # rather than filled.
    assert small.realm_reach["ruled_share"] < small.realm_reach[
        "requested_ruled_share"]
    assert large.realm_reach["ruled_share"] >= large.realm_reach[
        "requested_ruled_share"]


# ---------------------------------------------------------------------------
# Roads the author drew (the Sculptor's Road tool)
# ---------------------------------------------------------------------------

def _drawn_road_world(**settings):
    shape = (8, 24)
    grid = Grid(shape[1], shape[0], 1000.0)
    config = replace(CONFIG, road_coarsen=1, road_max_link_km=10000.0, **settings)
    civilization = SimpleNamespace(
        cradles=[{"row": 3, "col": 2, "coast_distance_km": 9999.0}],
        secondary=[{"row": 3, "col": 11, "coast_distance_km": 9999.0}],
        towns=[{"row": 6, "col": 20}])
    hydrology = SimpleNamespace(
        max_slope=np.zeros(shape), is_river=np.zeros(shape, dtype=bool))
    settlement = Settlements(
        grid, config, np.zeros(shape), np.ones(shape, dtype=bool),
        hydrology, np.zeros(shape, dtype=np.int16), civilization)
    return grid, settlement


def _road_operation(grid, cells, **extra):
    return {"id": "edit_road_drawn_123456", "domain": "settlement", "action": "draw",
            "feature_type": "road",
            "points": [[float(grid.lon_deg[col]), float(grid.lat_deg[row])] for row, col in cells],
            **extra}


def test_a_drawn_road_is_built_as_drawn_with_generated_roads_off():
    from world.feature_edits import configure_author_roads, report_author_roads
    grid, settlement = _drawn_road_world(build_roads=False)
    # Drawn from beside C1 to the town at (6, 20), through a bend. The Road
    # tool joined both ends to their towns (ends), so the end a cell off C1
    # still follows it.
    operation = _road_operation(grid, [(4, 2), (1, 14), (6, 20)],
                                name="Salt Road", road_class="track",
                                ends=["Namar", "Ashford"])
    configure_author_roads(settlement, [operation])
    settlement.build_routes()
    assert len(settlement.roads) == 1
    path = settlement.roads[0]
    assert tuple(path[0]) == (3, 2) and tuple(path[-1]) == (6, 20)  # taken to the towns
    assert (1, 14) in {tuple(cell) for cell in path}  # through the bend it was drawn through
    assert settlement.road_ends == [["C1", "t1"]]
    assert settlement.road_class == ["track"]
    assert settlement.road_drawn == ["edit_road_drawn_123456"]
    assert settlement.road_names == ["Salt Road"]
    report = report_author_roads(settlement, [operation])
    assert report[0]["status"] == "applied" and report[0]["ends"] == ["C1", "t1"]


def test_drawn_roads_join_the_generated_network_and_no_roads_leaves_them_out():
    from world.feature_edits import configure_author_roads, report_author_roads
    grid, settlement = _drawn_road_world(build_roads=True)
    # Ends in open country, far from any town: it stays where it was drawn.
    operation = _road_operation(grid, [(0, 5), (0, 8)])
    configure_author_roads(settlement, [operation])
    settlement.build_routes()
    assert settlement.road_drawn[-1] == "edit_road_drawn_123456"
    assert settlement.road_drawn[:-1] == [None] * (len(settlement.roads) - 1)
    assert len(settlement.roads) > 1 and settlement.road_ends[-1] == ["", ""]
    assert len(settlement.road_names) == len(settlement.roads) == len(settlement.road_class)

    grid, settlement = _drawn_road_world(build_roads=False, drawn_roads=False)
    configure_author_roads(settlement, [operation])
    settlement.build_routes()
    assert settlement.roads == []
    assert report_author_roads(settlement, [operation])[0]["status"] == "roads_off"
    # Switched off as an edit, it is not built at all.
    grid, settlement = _drawn_road_world(build_roads=False)
    configure_author_roads(settlement, [dict(operation, enabled=False)])
    settlement.build_routes()
    assert settlement.roads == []


def test_a_drawn_road_is_its_own_saved_route_and_is_not_rerouted(tmp_path):
    import pytest
    shape, _realm = _saved_world(tmp_path)
    source = json.loads((tmp_path / "atlas_source.json").read_text())
    source["settlement"].update(
        roads=source["settlement"]["roads"] + [[[1, 1], [1, 5], [0, 9]]],
        road_class=["spur", "trunk"], road_ends=[["C1", "s1"], ["C1", ""]],
        road_drawn=[None, "edit_road_drawn_123456"], road_names=[None, None])
    (tmp_path / "atlas_source.json").write_text(json.dumps(source))
    routes = saved_routes(str(tmp_path), shape)
    assert [route["id"] for route in routes] == [
        "settlement:road:drawn:edit_road_drawn_123456", "settlement:road:C1~s1"]
    from world.feature_routes import route_name
    assert route_name(str(tmp_path), routes[0]) == "Road from Namar"
    assert route_selection_mask(str(tmp_path), routes[0]["id"], shape).any()
    with pytest.raises(ValueError, match="redraw it"):
        build_route_feature_operation(str(tmp_path), routes[0]["id"], "reroute",
                                      latitude=15.0, longitude=-105.0)
    # The cell inspector offers it as the author's, removed as an applied edit.
    from world.cell_inspector import FEATURE_EDIT_ACTIONS
    assert FEATURE_EDIT_ACTIONS["drawn_road"] == ("select", "remove", "reshape")
