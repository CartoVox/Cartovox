"""No generated sea lane sails far round to its partner: hub, feeder and port
lanes alike take the next partner instead (settlement.SEA_LANE_DETOUR)."""
import numpy as np

from tests.test_native_transport import example, saved
from world.settlement import SEA_LANE_DETOUR
from world.transport_integrity import native_route_issues
from world.transport_routing import NativeRouter, path_km


def _band(places, **settings):
    # A band of land between a northern and a southern sea that meet only
    # round its ends: across the band is near in a straight line and far by sea.
    land = np.zeros((48, 96), bool)
    land[18:30, 1:70] = True
    return example(land, places, port_max_coast_km=1., **settings)


def _lanes(settle):
    return {tuple(sorted(pair)) for pair in settle.sea_lane_roles}


def _ratios(settle):
    g = settle.g
    router = NativeRouter(~settle.land, g.radius_km)
    out = []
    for path, (first, last) in zip(settle.sea_lanes, settle.sea_lane_access):
        sea = [tuple(int(v) for v in c) for c in path[first:len(path) - last]]
        line = float(np.arccos(np.clip(g.xyz[sea[0]] @ g.xyz[sea[-1]], -1, 1)) * g.radius_km)
        out.append(path_km(sea, router) / line)
    return out


def test_a_hub_takes_its_next_nearest_rather_than_sail_round_the_land(tmp_path):
    # C1's two nearest hubs are across the band; its third is along its own shore.
    settle, names = _band([(29, 30), (18, 30), (18, 34), (29, 50)])
    g = settle.g
    gc = lambda a, b: float(np.arccos(np.clip(g.xyz[a] @ g.xyz[b], -1, 1)) * g.radius_km)
    assert gc((29, 30), (18, 30)) < gc((29, 30), (18, 34)) < gc((29, 30), (29, 50))
    settle.build_sea_lanes()
    assert _lanes(settle) == {("C1", "C4"), ("C2", "C3")}
    assert max(_ratios(settle)) <= SEA_LANE_DETOUR
    assert native_route_issues(saved(tmp_path, settle, names), settle.land, settle.hyd.lake)[0] == []


def test_an_island_feeder_takes_the_next_harbour_rather_than_sail_round_the_land():
    # North-shore hubs C1-C2, south-shore hubs C3-C4, and an island off the
    # south shore whose nearest lane end, C1, is across the band.
    settle, _ = _band([(18, 30), (18, 44), (29, 52), (29, 62)])
    settle.land[34:36, 30:33] = True
    settle.civ.towns = [{"row": 34, "col": 31, "coast_distance_km": 0.}]
    g = settle.g
    gc = lambda a, b: float(np.arccos(np.clip(g.xyz[a] @ g.xyz[b], -1, 1)) * g.radius_km)
    assert gc((34, 31), (18, 30)) < gc((34, 31), (29, 52))
    settle.route_edit_counts = {}
    settle.build_routes()
    settle.build_sea_lanes()
    feeders = [pair for pair in _lanes(settle) if "t1" in pair]
    assert feeders == [("C3", "t1")]
    assert max(_ratios(settle)) <= SEA_LANE_DETOUR


def test_a_lane_the_author_rerouted_is_laid_however_far_round():
    # Across the band only: no lane, unless the author rerouted it.
    places = [(29, 30), (18, 30)]
    plain, _ = _band(places)
    plain.build_sea_lanes()
    assert plain.sea_lanes == []
    edited, _ = _band(places)
    edited.route_feature_changes = {("sea_lane", ("C1", "C2")): {
        "id": "reroute-1", "action": "reroute", "feature_type": "sea_lane",
        "feature_roles": ["C1", "C2"], "anchor": (40, 80), "avoid_radius_km": 100.}}
    edited.route_edit_counts = {"reroute-1": 0}
    edited.build_sea_lanes()
    assert _lanes(edited) == {("C1", "C2")} and edited.route_edit_counts == {"reroute-1": 1}
    assert _ratios(edited)[0] > SEA_LANE_DETOUR


def test_hubs_within_reach_keep_their_two_nearest():
    # Along one shore every hub lane is short of the cap: the two nearest each.
    settle, _ = _band([(29, 10), (29, 20), (29, 34), (29, 50)])
    settle.build_sea_lanes()
    assert _lanes(settle) == {("C1", "C2"), ("C1", "C3"), ("C2", "C3"), ("C3", "C4"), ("C2", "C4")}
