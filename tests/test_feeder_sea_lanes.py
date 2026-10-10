"""A harbour town no road or lane reaches gets one lane, by the hub lanes' rules."""
from dataclasses import replace

import numpy as np

from tests.test_native_transport import example, saved
from world.transport_integrity import native_route_issues


def _world(*, island_towns=1, **settings):
    # A mainland coast with two cities and a town, and an island to the south.
    land = np.zeros((32, 64), bool)
    land[4:12, 4:40] = True
    land[20:24, 20:26] = True
    settle, names = example(land, [(11, 6), (11, 36)], port_max_coast_km=1., **settings)
    towns = [{"row": 11, "col": 20, "coast_distance_km": 0.}]
    towns += [{"row": 20, "col": 21 + 2 * i, "coast_distance_km": 0.} for i in range(island_towns)]
    settle.civ.towns = towns
    names["cities"].update({f"t{i + 1}": f"Town {i + 1}" for i in range(len(towns))})
    settle.route_edit_counts = {}
    return settle, names


def _lanes(settle):
    return {tuple(sorted(pair)) for pair in settle.sea_lane_roles}


def test_an_island_town_gets_one_lane_to_the_reached_network(tmp_path):
    settle, names = _world()
    settle.build_routes()
    settle.build_sea_lanes()
    lanes = _lanes(settle)
    assert ("C1", "C2") in lanes                       # the hub lane is unchanged
    feeders = [pair for pair in lanes if "t2" in pair]
    assert len(feeders) == 1 and feeders[0][0] in ("C1", "C2", "t1")
    # The mainland town has a road, so it gets no lane of its own.
    assert not any("t1" in pair and "t2" not in pair for pair in lanes)
    source = saved(tmp_path, settle, names)
    assert native_route_issues(source, settle.land, settle.hyd.lake)[0] == []


def test_an_island_road_network_gets_one_lane_not_one_per_town():
    settle, _ = _world(island_towns=2)
    settle.build_routes()
    settle.build_sea_lanes()
    island = [pair for pair in _lanes(settle) if {"t2", "t3"} & set(pair)]
    assert ("t2", "t3") in {tuple(sorted(end)) for end in settle.road_ends}
    assert len(island) == 1


def test_removed_lanes_out_of_reach_lanes_and_cut_off_zones_stay_unbuilt():
    settle, _ = _world()
    settle.route_feature_changes = {("sea_lane", tuple(sorted(("t2", role)))): {
        "id": f"remove-{role}", "action": "remove", "feature_type": "sea_lane",
        "feature_roles": ["t2", role]} for role in ("C1", "C2", "t1")}
    settle.build_routes()
    settle.build_sea_lanes()
    assert not any("t2" in pair for pair in _lanes(settle))
    assert settle.route_edit_counts == {"remove-C1": 1, "remove-C2": 1, "remove-t1": 1}

    near, _ = _world()
    near.cfg = replace(near.cfg, sea_lane_max_km=100.)
    near.build_routes()
    near.build_sea_lanes()
    assert not any("t2" in pair for pair in _lanes(near))

    zoned, _ = _world()
    zoned.zones = ([zoned.g.xyz[8, 20], zoned.g.xyz[22, 22]], [False, True])
    zoned.build_routes()
    zoned.build_sea_lanes()
    assert not any("t2" in pair for pair in _lanes(zoned))
