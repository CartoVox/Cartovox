"""Generated transport must establish the physical connections it records."""
from dataclasses import replace
import heapq
import json
from types import SimpleNamespace

import numpy as np
import pytest

from world.config import CONFIG
from world.settlement import Settlements
from world.sphere import Grid
from world.transport_facts import read_transport_source, write_transport_source
from world.transport_integrity import native_route_issues, saved_route_ground_check
from world.transport_routing import NativeRouter, path_cost


def example(land, places, *, lake=None, radius=1000., **settings):
    grid = Grid(land.shape[1], land.shape[0], radius)
    rows = [{"row": r, "col": c, "coast_distance_km": 0.} for r, c in places]
    hyd = SimpleNamespace(max_slope=np.zeros_like(land, dtype=float),
        is_river=np.zeros_like(land), lake=np.zeros_like(land) if lake is None else lake)
    cfg = replace(CONFIG, **{"road_max_link_km": 1e9, "sea_lane_max_km": 1e9, **settings})
    settle = Settlements(grid, cfg, np.where(land, 100., -1000.), land, hyd,
        np.zeros_like(land, dtype=np.int16), SimpleNamespace(cradles=rows, secondary=[], towns=[]))
    names = {"cities": {f"C{i + 1}": f"City {i + 1}" for i in range(len(rows))}}
    return settle, names


def saved(tmp_path, settle, names):
    write_transport_source(tmp_path, settle, settle.g, names)
    return read_transport_source(tmp_path)


def test_islands_do_not_gain_roads_through_an_expensive_ocean():
    land = np.zeros((12, 24), bool)
    land[3:9, 2:6] = land[3:9, 9:13] = True
    settle, _ = example(land, [(5, 3), (5, 10)])
    settle.build_routes()
    assert settle.roads == []


@pytest.mark.parametrize("coarsen", [1, 4, 32])
def test_thin_bent_isthmus_and_remainder_cells_keep_exact_connections(tmp_path, coarsen):
    land = np.zeros((11, 23), bool)
    land[10, 2:12] = True
    land[3:11, 11] = True
    land[3, 11:21] = True
    settle, names = example(land, [(10, 2), (3, 20)], road_coarsen=coarsen)
    settle.build_routes()
    assert len(settle.roads) == 1
    path = settle.roads[0]
    assert tuple(path[0]) == (10, 2) and tuple(path[-1]) == (3, 20)
    assert len(path) == 26  # 9 east, 7 north, 9 east, plus the starting cell
    assert land[tuple(path.T)].all()
    issues, counts = native_route_issues(saved(tmp_path, settle, names), land, settle.hyd.lake)
    assert issues == [] and counts["generated"] == 1


def test_lake_is_a_road_barrier_even_when_the_elevation_is_land():
    land = np.ones((8, 24), bool)
    lake = np.zeros_like(land)
    lake[:, 0] = lake[:, 10] = True
    settle, _ = example(land, [(3, 3), (3, 15)], lake=lake)
    settle.build_routes()
    assert settle.roads == []


def test_no_corner_teleport_or_opposite_pole_connection_and_longitude_wraps():
    mask = np.zeros((8, 16), bool)
    mask[3, 3] = mask[4, 4] = mask[0, 7] = mask[-1, 7] = True
    mask[3, 0] = mask[3, -1] = True
    router = NativeRouter(mask, 1000.)
    cost = np.ones_like(mask, float)
    assert router.solve(cost, (3, 3), (4, 4)) is None
    assert router.solve(cost, (0, 7), (7, 7)) is None
    assert router.solve(cost, (3, 0), (3, 15)) == [(3, 0), (3, 15)]


def test_spherical_astar_matches_independent_exhaustive_small_graphs():
    rng = np.random.default_rng(17067)
    for _ in range(24):
        mask = rng.random((7, 15)) > .2
        start, goal = (1, 1), (5, 12)
        mask[start] = mask[goal] = True
        cost = .5 + 20 * rng.random(mask.shape)
        router = NativeRouter(mask, 1733.)
        result = router.solve(cost, start, goal)
        # Independent Dijkstra: compute each metric from 3D cell centres.
        grid = Grid(15, 7, 1733.)
        distance, queue = {start: 0.}, [(0., start)]
        while queue:
            current, (r, c) = heapq.heappop(queue)
            if current != distance[(r, c)]:
                continue
            for dr in (-1, 0, 1):
                for dc in (-1, 0, 1):
                    rr, cc = r + dr, (c + dc) % grid.w
                    if not (dr or dc) or not 0 <= rr < grid.h or not mask[rr, cc]:
                        continue
                    if dr and dc and (not mask[r, cc] or not mask[rr, c]):
                        continue
                    km = grid.radius_km * np.arccos(np.clip(np.dot(grid.xyz[r, c], grid.xyz[rr, cc]), -1., 1.))
                    candidate = current + km * (cost[r, c] + cost[rr, cc]) / 2
                    if candidate < distance.get((rr, cc), np.inf):
                        distance[(rr, cc)] = candidate
                        heapq.heappush(queue, (candidate, (rr, cc)))
        if goal not in distance:
            assert result is None
        else:
            assert path_cost(result, cost, router) == pytest.approx(distance[goal], rel=1e-12)


def test_a_bounded_search_finds_the_same_route_within_its_bound_and_none_beyond():
    from world.transport_routing import path_km
    rng = np.random.default_rng(4410)
    for _ in range(12):
        mask = rng.random((7, 15)) > .2
        start, goal = (1, 1), (5, 12)
        mask[start] = mask[goal] = True
        cost = .5 + 20 * rng.random(mask.shape)
        router = NativeRouter(mask, 1733.)
        free = router.solve(cost, start, goal)
        if free is None:
            assert router.solve(cost, start, goal, max_cost=1e12) is None
            continue
        best = path_cost(free, cost, router)
        assert router.solve(cost, start, goal, max_cost=best * 1.0001) == free
        assert router.solve(cost, start, goal, max_cost=best * 0.9999) is None
        assert path_km(free, router) == pytest.approx(path_cost(free, np.ones_like(cost), router))


def test_sea_lane_joins_actual_towns_with_a_recorded_land_approach(tmp_path):
    land = np.zeros((16, 32), bool)
    land[4:12, 1:6] = land[4:12, 12:17] = True
    settle, names = example(land, [(7, 3), (7, 14)], port_max_coast_km=900.)
    settle.build_routes()
    settle.build_sea_lanes()
    assert settle.roads == [] and len(settle.sea_lanes) == 1
    path = settle.sea_lanes[0]
    assert tuple(path[0]) == (7, 3) and tuple(path[-1]) == (7, 14)
    first, last = settle.sea_lane_access[0]
    assert first > 1 and last > 1
    assert land[tuple(path[:first].T)].all() and land[tuple(path[-last:].T)].all()
    assert not land[tuple(path[first:-last].T)].any()
    assert native_route_issues(saved(tmp_path, settle, names), land, settle.hyd.lake)[0] == []


def test_sea_search_never_crosses_land_or_uses_a_lake():
    land = np.zeros((8, 24), bool)
    land[:, :3] = land[:, 10:13] = True
    lake = np.zeros_like(land)
    lake[:, 3:10] = True
    # Each place has only its nearby lake available within a cell's reach.
    settle, _ = example(land, [(4, 2), (4, 10)], lake=lake, port_max_coast_km=1.)
    settle.build_sea_lanes()
    assert settle.sea_lanes == []


def test_authored_water_crossing_keeps_its_bends_and_its_provenance(tmp_path):
    land = np.zeros((12, 24), bool)
    land[4, 2] = land[4, 8] = True
    settle, names = example(land, [(4, 2), (4, 8)], build_roads=False)
    cells = [(4, 2), (5, 2), (5, 5), (3, 5), (3, 8), (4, 8)]
    settle.author_roads = [{"id": "author-bridge", "road_class": "causeway", "points": [
        [float(settle.g.lon_deg[c]), float(settle.g.lat_deg[r])] for r, c in cells]}]
    settle.build_routes()
    assert set(cells).issubset(set(map(tuple, settle.roads[0])))
    issues, counts = native_route_issues(saved(tmp_path, settle, names), land, settle.hyd.lake)
    assert issues == [] and counts["generated"] == 0 and counts["authored"] == 1


def test_native_publication_rejects_water_crossing_wrong_endpoints_and_missing_cells(tmp_path):
    land = np.ones((8, 24), bool)
    settle, names = example(land, [(4, 2), (4, 8)])
    settle.build_routes()
    original = settle.roads[0].copy()
    land[tuple(original[2])] = False
    with pytest.raises(ValueError, match="forbidden ground"):
        saved(tmp_path, settle, names)
    land[tuple(original[2])] = True
    settle.roads[0] = original[1:]
    with pytest.raises(ValueError, match="recorded settlements"):
        saved(tmp_path, settle, names)
    settle.roads[0] = original[::2]
    with pytest.raises(ValueError, match="nonadjacent"):
        saved(tmp_path, settle, names)


def test_saved_ground_is_rechecked_and_legacy_records_are_not_recertified(tmp_path):
    land = np.ones((8, 24), bool)
    settle, names = example(land, [(4, 2), (4, 8)])
    settle.build_routes()
    source = saved(tmp_path, settle, names)
    archive = {"land": land.copy(), "lake": np.zeros_like(land)}
    assert saved_route_ground_check(tmp_path, archive).status == "pass"
    archive["lake"][tuple(settle.roads[0][2])] = True
    assert saved_route_ground_check(tmp_path, archive).status == "error"
    del source["settlement"]["routing_model"]
    (tmp_path / "transport_source.json").write_text(json.dumps(source))
    assert saved_route_ground_check(tmp_path, archive).status == "warning"


def test_a_self_consistent_route_cannot_move_the_named_settlement(tmp_path):
    land = np.ones((8, 24), bool)
    settle, names = example(land, [(4, 2), (4, 8)])
    settle.build_routes()
    source = saved(tmp_path, settle, names)
    (tmp_path / 'world_summary.json').write_text(json.dumps({
        'cradles': settle.civ.cradles, 'secondary_centres': [], 'towns': []}))
    archive = {'land': land, 'lake': np.zeros_like(land)}
    assert saved_route_ground_check(tmp_path, archive).status == 'pass'
    source['settlement']['roads'][0] = source['settlement']['roads'][0][1:]
    source['settlement']['route_places']['C1'] = source['settlement']['roads'][0][0]
    (tmp_path / 'transport_source.json').write_text(json.dumps(source))
    result = saved_route_ground_check(tmp_path, archive)
    assert result.status == 'error'
    assert any('world summary' in issue for issue in result.evidence['issues'])
