"""Every port ends a sea lane: one lane each, to the nearest lane end, hop by hop."""
from dataclasses import replace

import numpy as np

from tests.test_native_transport import example, saved
from world.transport_integrity import native_route_issues
from world.transport_routing import NativeRouter, path_km


def _coast(towns, **settings):
    # A mainland whose south coast holds two hub cities and the given towns.
    land = np.zeros((32, 64), bool)
    land[4:12, 4:40] = True
    settle, names = example(land, [(11, 6), (11, 36)], port_max_coast_km=1., **settings)
    settle.civ.towns = [{"row": r, "col": c, "coast_distance_km": 0., "port": port} for r, c, port in towns]
    names["cities"].update({f"t{i + 1}": f"Town {i + 1}" for i in range(len(towns))})
    settle.route_edit_counts = {}
    return settle, names


def _lanes(settle):
    return {tuple(sorted(pair)) for pair in settle.sea_lane_roles}


def test_a_coast_of_ports_joins_the_sea_network_hop_by_hop(tmp_path):
    settle, names = _coast([(11, 12, True), (11, 16, True), (11, 20, True), (11, 28, False)])
    settle.build_routes()
    settle.build_sea_lanes()
    # The hub lane, then each port to the nearest lane end, nearest first:
    # one lane per port, never one each to a distant hub.
    assert _lanes(settle) == {("C1", "C2"), ("C1", "t1"), ("t1", "t2"), ("t2", "t3")}
    # A town that is not a port, on a road to the lanes, gets none.
    assert not any("t4" in pair for pair in _lanes(settle))
    source = saved(tmp_path, settle, names)
    assert source["settlement"]["sea_network_model"] == 3
    assert native_route_issues(source, settle.land, settle.hyd.lake)[0] == []


def test_generated_lanes_off_lays_no_port_lane():
    settle, _ = _coast([(11, 12, True)], build_sea_lanes=False)
    settle.build_routes()
    settle.build_sea_lanes()
    assert settle.sea_lanes == []


def test_a_port_on_water_no_other_harbour_shares_ends_no_lane():
    # A pocket of sea inside the land, its only harbour the port beside it.
    settle, _ = _coast([(5, 31, True), (11, 12, True)])
    settle.land[6:8, 30:33] = False
    settle.build_routes()
    settle.build_sea_lanes()
    assert not any("t1" in pair for pair in _lanes(settle))
    assert ("C1", "t2") in _lanes(settle)


def test_a_removed_lane_is_not_laid_and_is_counted_once():
    settle, _ = _coast([(11, 12, True)])
    settle.route_feature_changes = {("sea_lane", ("C1", "t1")): {
        "id": "remove-C1", "action": "remove", "feature_type": "sea_lane", "feature_roles": ["C1", "t1"]}}
    settle.build_routes()
    settle.build_sea_lanes()
    assert ("C1", "t1") not in _lanes(settle) and ("C2", "t1") in _lanes(settle)
    assert settle.route_edit_counts == {"remove-C1": 1}


def test_a_port_takes_the_next_harbour_rather_than_sail_round_the_land(tmp_path):
    # A band of land between a northern and a southern sea that meet only
    # round its ends. The port on the north shore is nearer C1 across the
    # land than C2 along its own shore, but the way to C1 by sea goes round
    # the band. Each shore has its own hub lane (C1-C3, C2-C4), so both are
    # lane ends.
    land = np.zeros((48, 96), bool)
    land[18:30, 0:70] = True
    land[18:30, 0] = False
    settle, names = example(land, [(29, 30), (18, 50), (29, 6), (18, 64)], port_max_coast_km=1.)
    settle.civ.towns = [{"row": 18, "col": 28, "coast_distance_km": 0., "port": True}]
    names["cities"]["t1"] = "Town 1"
    g = settle.g
    gc = lambda a, b: float(np.arccos(np.clip(g.xyz[a] @ g.xyz[b], -1, 1)) * g.radius_km)
    assert gc((18, 28), (29, 30)) < gc((18, 28), (18, 50))
    settle.build_routes()
    settle.build_sea_lanes()
    assert {("C1", "C3"), ("C2", "C4")} <= _lanes(settle)
    assert ("C2", "t1") in _lanes(settle) and ("C1", "t1") not in _lanes(settle)
    index = [tuple(sorted(pair)) for pair in settle.sea_lane_roles].index(("C2", "t1"))
    first, last = settle.sea_lane_access[index]
    sea = [tuple(c) for c in settle.sea_lanes[index][first:len(settle.sea_lanes[index]) - last]]
    assert path_km(sea, NativeRouter(~land, g.radius_km)) <= 2.0 * gc(sea[0], sea[-1])
    source = saved(tmp_path, settle, names)
    assert native_route_issues(source, settle.land, settle.hyd.lake)[0] == []


def test_port_lanes_only_add_to_the_hub_and_feeder_lanes():
    # An island town's feeder and the hub lane are laid as before; the ports
    # then join, so no route another lane gave is taken away.
    towns = [(11, 12, False), (11, 20, False)]
    plain, _ = _coast(towns)
    plain.civ.towns.append({"row": 20, "col": 21, "coast_distance_km": 0., "port": False})
    plain.land[20:24, 20:26] = True
    plain.build_routes()
    plain.build_sea_lanes()
    ported, _ = _coast([(r, c, True) for r, c, _ in towns])
    ported.civ.towns.append({"row": 20, "col": 21, "coast_distance_km": 0., "port": True})
    ported.land[20:24, 20:26] = True
    ported.build_routes()
    ported.build_sea_lanes()
    count = len(plain.sea_lanes)
    assert count == 2 and any("t3" in pair for pair in plain.sea_lane_roles)
    assert ported.sea_lane_roles[:count] == plain.sea_lane_roles
    assert all(np.array_equal(a, b) for a, b in zip(ported.sea_lanes, plain.sea_lanes))
    assert {"t1", "t2", "t3"} <= {end for pair in ported.sea_lane_roles for end in pair}
    assert ported.sea_lane_roles[count:] == [["t1", "C1"]]


def test_the_rule_is_repeatable():
    first, _ = _coast([(11, 12, True), (11, 16, True), (11, 20, True)])
    first.build_routes()
    first.build_sea_lanes()
    again, _ = _coast([(11, 12, True), (11, 16, True), (11, 20, True)])
    again.cfg = replace(again.cfg)
    again.build_routes()
    again.build_sea_lanes()
    assert first.sea_lane_roles == again.sea_lane_roles
    assert all(np.array_equal(a, b) for a, b in zip(first.sea_lanes, again.sea_lanes))


def test_a_port_whose_water_only_a_shore_town_shares_joins_that_town():
    # A sea inside the land, cut off from the ocean, with a port on its north
    # shore and a town that is no port on its south shore: no lane end and no
    # other port share its water, so the port joins the town.
    settle, _ = _coast([(5, 21, True), (9, 28, False)])
    settle.land[6:9, 20:30] = False
    settle.build_routes()
    settle.build_sea_lanes()
    assert ("t1", "t2") in _lanes(settle)
    assert ("C1", "C2") in _lanes(settle)

