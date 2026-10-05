"""Routing costs, ties and multi-source frontiers are caller-independent."""
import numpy as np
import pytest

from world.graph_routes import shortest_paths


def test_multi_source_frontier_keeps_nearest_origin_and_unreachable_cells():
    graph = {0:[(1,2)],1:[(2,2)],2:[(3,2)],3:[],4:[(3,1)],5:[]}
    routes = shortest_paths(6,[0,4],lambda node:graph[node],missing_parent=-9999)
    np.testing.assert_array_equal(routes.distance,[0,2,4,1,0,np.inf])
    np.testing.assert_array_equal(routes.previous,[-9999,0,1,4,-9999,-9999])


def test_astar_and_dijkstra_choose_same_low_cost_route_and_stable_ties():
    graph = {0:[(2,1),(1,1),(3,8)],1:[(3,2)],2:[(3,2)],3:[]}
    full = shortest_paths(4,[0],lambda node:graph[node])
    focused = shortest_paths(4,[0],lambda node:graph[node],goal=3,
                             heuristic=lambda node:[2,1,1,0][node])
    assert full.distance[3] == focused.distance[3] == 3
    assert full.previous[3] == focused.previous[3] == 1


def test_stale_queue_entries_cannot_replace_the_cheapest_parent():
    graph = {0:[(1,10),(2,1)],1:[(3,1)],2:[(1,1)],3:[]}
    routes = shortest_paths(4,[0],lambda node:graph[node])
    np.testing.assert_array_equal(routes.distance,[0,2,1,3])
    np.testing.assert_array_equal(routes.previous,[-1,2,0,1])


def test_settled_edges_are_skipped_before_expensive_weight_evaluation():
    def forbidden():
        raise AssertionError('a settled target needs no edge measurement')
    graph = {0:[(1,1)],1:[(0,forbidden),(2,1)],2:[]}
    routes = shortest_paths(3,[0],lambda node:graph[node],goal=2,heuristic=lambda node:0)
    assert routes.distance[2] == 2


@pytest.mark.parametrize('weight', [-1, -np.inf])
def test_negative_movement_costs_are_rejected(weight):
    with pytest.raises(ValueError,match='cannot be negative'):
        shortest_paths(2,[0],lambda node:[(1,weight)] if node == 0 else [])


def test_infinite_and_nan_edges_remain_unreachable():
    routes = shortest_paths(3,[0],lambda node:[(1,np.inf),(2,np.nan)])
    assert np.isinf(routes.distance[1:]).all()


@pytest.mark.parametrize('seed', [3, 17, 29, 41])
def test_directed_frontiers_match_an_independent_floyd_warshall_oracle(seed):
    rng = np.random.default_rng(seed)
    size = 24
    costs = np.where(rng.random((size, size)) < .15,
                     rng.integers(1, 20, (size, size)), np.inf).astype(float)
    np.fill_diagonal(costs, 0)
    expected = costs.copy()
    for pivot in range(size):
        expected = np.minimum(expected, expected[:, pivot, None] + expected[pivot, None, :])
    graph = [[(target, float(costs[node, target])) for target in range(size)
              if target != node and np.isfinite(costs[node, target])] for node in range(size)]
    sources = [0, 7, 13]
    routes = shortest_paths(size, sources, lambda node: graph[node])
    np.testing.assert_array_equal(routes.distance, expected[sources].min(axis=0))
    focused = shortest_paths(size, [0], lambda node: graph[node], goal=size - 1,
                             heuristic=lambda node: 0)
    assert focused.distance[size - 1] == expected[0, size - 1]
