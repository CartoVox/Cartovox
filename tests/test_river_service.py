"""River-service path API, older archives, and neutrality when none exist."""
import json
from types import SimpleNamespace

from world.kml_export import _route_folders
from world.market_transport import COST_FACTORS, _cost_factors_for
from world.river_service import (
    ReachInfo,
    RiverNetwork,
    evaluate_reach_navigability,
    find_river_service_path,
    reach_speeds,
)
from world.sphere import Grid
from world.transport_facts import validate_transport_source, write_transport_source


def _reach(rid, cells, downstream=-1, *, upstream=(), q=50.0, width=24.0,
           depth=2.0, gradient=0.0003):
    ok, reason, width_m, depth_m, min_q, grad = evaluate_reach_navigability(
        mean_discharge_m3s=q, minimum_discharge_m3s=q * 0.4,
        bankfull_width_m=width, bankfull_depth_m=depth, gradient=gradient)
    current, down, up = reach_speeds(depth_m, grad)
    return ReachInfo(
        id=rid, cells=tuple(cells), upstream_reaches=tuple(upstream),
        downstream_reach=downstream, lake_outlet_reach=None, lake_inflow_reaches=(),
        distributary_of=None, mean_discharge_m3s=q, minimum_discharge_m3s=min_q,
        bankfull_width_m=width_m, bankfull_depth_m=depth_m, gradient=grad,
        length_km=10.0, navigable=ok, non_navigable_reason=reason,
        current_m_s=current, downstream_km_day=down, upstream_km_day=up)


def _network():
    grid = Grid(24, 12, 6371.0)
    # Landings sit more than two cells from the other reach, so each snaps once.
    reaches = [
        _reach(1, [(4, 2), (4, 3), (4, 4), (4, 5), (4, 6)], downstream=2),
        _reach(2, [(4, 6), (4, 7), (4, 8), (4, 9), (4, 10)], upstream=(1,)),
        _reach(9, [(4, 2), (4, 10)], gradient=0.05),
    ]
    return RiverNetwork(reaches, grid, places={"C1": (4, 2), "t2": (4, 10), "t9": (8, 2)})


def test_find_river_service_path_orders_navigable_reaches_and_is_faster_downstream():
    network = _network()
    reach = network.reaches[1]
    assert reach.navigable and reach.downstream_km_day > reach.upstream_km_day
    assert not network.reaches[9].navigable
    path = find_river_service_path(network, "C1", "t2")
    assert path.ok and path.reaches == (1, 2)
    assert 9 not in path.reaches
    assert path.forward_days < path.reverse_days
    assert path.landings == ("C1", "t2")
    against = find_river_service_path(network, "C1", "t2", direction="upstream")
    assert not against.ok and against.reason == "wrong_flow_direction"
    with_flow = find_river_service_path(network, "C1", "t2", direction="downstream")
    assert with_flow.ok and with_flow.reaches == (1, 2)


def test_find_river_service_path_says_why_no_path_exists():
    network = _network()
    missing = find_river_service_path(network, "C1", "t9")
    assert not missing.ok and missing.reason == "destination_not_on_navigable_river"
    same = find_river_service_path(network, "C1", "C1")
    assert not same.ok and same.reason == "same_landing"
    steep = RiverNetwork([
        _reach(3, [(2, 2), (2, 3), (2, 4)], gradient=0.02),
    ], network.grid, places={"a": (2, 2), "b": (2, 4)})
    blocked = find_river_service_path(steep, "a", "b")
    assert not blocked.ok
    assert blocked.reason == "origin_not_on_navigable_river"


def test_older_archive_without_river_services_loads_unchanged(tmp_path):
    grid = Grid(12, 6, 3200.0)
    names = {"cities": {"C1": "Ash", "t1": "Birch"}}
    write_transport_source(tmp_path, SimpleNamespace(
        roads=[[[2, 1], [2, 4]]], road_ends=[["C1", "t1"]],
    ), grid, names)
    raw = json.loads((tmp_path / "transport_source.json").read_text())
    assert not any(key.startswith("river_service") for key in raw["settlement"])
    assert validate_transport_source(raw) == raw
    # A copy with the river keys absent is the older archive.
    older = json.loads(json.dumps(raw))
    for key in list(older["settlement"]):
        if key.startswith("river_service"):
            del older["settlement"][key]
    assert validate_transport_source(older) == older


def test_empty_services_do_not_change_market_factors_or_kml_folders():
    assert _cost_factors_for([{"kind": "road"}, {"kind": "sea_lane"}]) is COST_FACTORS
    assert "river_service" not in COST_FACTORS
    parts, counts = _route_folders([{
        "properties": {"type": "Road", "name": "Ash road", "source": "generated"},
        "geometry": {"type": "LineString", "coordinates": [[1.0, 2.0], [3.0, 4.0]]},
    }])
    text = "".join(parts)
    assert "River Services" not in text
    assert "river_services" not in counts
    assert "Roads" in text
