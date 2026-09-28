"""Strahler order runs through lakes (AS-007 follow-up, 28 September 2026).

A visible channel stops at a lake shore, so the reach graph broke every river
at every lake and the river leaving a lake started again as a first-order
stream. A lake is a node of the drainage graph, so it now orders like a
confluence of everything entering it and hands that order to the reach its
water enters next.
"""

from __future__ import annotations

from types import SimpleNamespace

import numpy as np
import pytest

from world import hydrology_metrics as hm
from world.hydrology import Hydrology, strahler_orders


# --- the ordering itself, on hand-made reach graphs -------------------------

def _reach(reach_id, upstream=()):
    return {"id": reach_id, "upstream_reaches": list(upstream), "downstream_reach": -1}


def _tree(reaches, order):
    """Add a binary tree of the given Strahler order; return its last reach."""
    if order == 1:
        reaches.append(_reach(len(reaches)))
        return len(reaches) - 1
    left, right = _tree(reaches, order - 1), _tree(reaches, order - 1)
    reaches.append(_reach(len(reaches), (left, right)))
    return len(reaches) - 1


def test_a_lake_fed_by_two_third_order_rivers_releases_a_fourth_order_river():
    reaches = []
    a, b = _tree(reaches, 3), _tree(reaches, 3)
    outlet = len(reaches)
    reaches.append(_reach(outlet))
    links = {"inflow": {7: [a, b]}, "outlet_reach": {7: outlet}}
    orders, lakes = strahler_orders(reaches, links)
    assert (orders[a], orders[b]) == (3, 3)
    assert lakes == {7: 4}
    assert orders[outlet] == 4
    # Without the lake the outlet restarts as a source: the old behaviour.
    assert strahler_orders(reaches)[0][outlet] == 1


def test_one_river_through_a_lake_keeps_its_order_and_side_streams_do_not_raise_it():
    reaches = []
    trunk = _tree(reaches, 3)
    side = _tree(reaches, 1)
    outlet = len(reaches)
    reaches.append(_reach(outlet))
    orders, lakes = strahler_orders(
        reaches, {"inflow": {0: [trunk, side]}, "outlet_reach": {0: outlet}})
    assert lakes == {0: 3} and orders[outlet] == 3


def test_a_lake_joins_a_river_as_one_more_tributary():
    # The outlet reach also has an ordinary upstream reach (the lake drains
    # into a junction): order 2 from the lake and order 2 upstream make 3.
    reaches = []
    upstream = _tree(reaches, 2)
    fed = _tree(reaches, 2)
    below = len(reaches)
    reaches.append(_reach(below, (upstream,)))
    orders, _ = strahler_orders(
        reaches, {"inflow": {3: [fed]}, "outlet_reach": {3: below}})
    assert orders[below] == 3


def test_a_chain_of_lakes_is_ordered_lake_by_lake():
    # Lake A takes two order-2 rivers and becomes order 3; it drains straight
    # into lake B, which also takes an order-3 river, so B leaves order 4.
    # Pooling every inflow of the chain would have said 3.
    reaches = []
    a1, a2 = _tree(reaches, 2), _tree(reaches, 2)
    b1 = _tree(reaches, 3)
    outlet = len(reaches)
    reaches.append(_reach(outlet))
    links = {"inflow": {10: [a1, a2], 11: [b1]},
             "upstream_lakes": {11: [10]},
             "downstream_lake": {10: 11},
             "outlet_reach": {11: outlet}}
    orders, lakes = strahler_orders(reaches, links)
    assert lakes == {10: 3, 11: 4}
    assert orders[outlet] == 4


def test_an_endorheic_lake_ends_its_network():
    reaches = []
    fed = _tree(reaches, 3)
    elsewhere = len(reaches)
    reaches.append(_reach(elsewhere))
    orders, lakes = strahler_orders(reaches, {"inflow": {2: [fed]}})
    assert lakes == {2: 3}
    assert orders[elsewhere] == 1


# --- the links, on a small grid ---------------------------------------------

W, H = 16, 6


def _cell(row, col):
    return row * W + col


class _Layout:
    """Rivers, lakes and receivers drawn cell by cell on a W x H grid."""

    def __init__(self):
        self.down = np.full(W * H, -1, dtype=np.int64)
        self.river = np.zeros(W * H, dtype=bool)
        self.water = np.zeros(W * H, dtype=bool)
        self.land = np.ones(W * H, dtype=bool)
        self.lake_id = np.full(W * H, -1, dtype=np.int64)
        self.nodes = []

    def run(self, cells, *, channel=True):
        for here, there in zip(cells, cells[1:]):
            self.down[_cell(*here)] = _cell(*there)
        if channel:
            for cell in cells:
                self.river[_cell(*cell)] = True
        return self

    def lake(self, lake, cells, outlet, level=100.0):
        for cell in cells:
            self.water[_cell(*cell)] = True
            self.lake_id[_cell(*cell)] = lake
        self.nodes.append(SimpleNamespace(
            id=lake, outlet_cell=_cell(*outlet) if outlet else -1,
            level_m=float(level)))
        return self

    def sea(self, cells):
        for cell in cells:
            self.land[_cell(*cell)] = False
        return self

    def segment(self):
        river = self.river & self.land & ~self.water
        hydro = Hydrology.__new__(Hydrology)
        hydro.g = SimpleNamespace(h=H, w=W)
        hydro.land = self.land.reshape(H, W)
        hydro.water = self.water.reshape(H, W)
        hydro.lake_id = self.lake_id.reshape(H, W)
        hydro.lake_nodes = self.nodes
        inflow = np.zeros(W * H, dtype=np.int32)
        for idx in np.flatnonzero(river):
            if self.down[idx] >= 0 and river[self.down[idx]]:
                inflow[self.down[idx]] += 1
        reaches, links = hydro._segment_channels(river, self.down, inflow)
        orders, lakes = strahler_orders(reaches, links)
        for reach in reaches:
            reach["stream_order"] = int(orders[reach["id"]])
        return reaches, links, lakes


def _by_start(reaches, row, col):
    return next(r for r in reaches if r["start"] == _cell(row, col))


def _two_rivers_into_a_lake(layout, lake=0, outlet=(2, 7)):
    layout.run([(1, 0), (1, 1), (1, 2), (1, 3), (2, 4)])
    layout.run([(3, 0), (3, 1), (3, 2), (3, 3), (2, 4)])
    if outlet:
        layout.run([(2, 4), (2, 5), (2, 6), outlet], channel=False)
    return layout.lake(lake, [(2, 4), (2, 5), (2, 6)], outlet)


def test_the_river_leaving_a_lake_carries_the_order_of_the_rivers_entering_it():
    layout = _two_rivers_into_a_lake(_Layout())
    layout.run([(2, 7), (2, 8), (2, 9), (2, 10), (2, 11)]).sea([(2, 11)])
    reaches, links, lakes = layout.segment()
    below = _by_start(reaches, 2, 7)
    assert lakes == {0: 2}
    assert below["stream_order"] == 2
    assert below["upstream_reaches"] == []          # the shore still ends the channel
    assert below["lake_inflow_reaches"] == sorted(
        [_by_start(reaches, 1, 0)["id"], _by_start(reaches, 3, 0)["id"]])
    assert below["source_lakes"] == [0]
    for row in (1, 3):
        fed = _by_start(reaches, row, 0)
        assert fed["downstream_reach"] == -1
        assert fed["lake_outlet_reach"] == below["id"]
        assert fed["through_lakes"] == [0]
    assert links["split_cells"] == set()


def test_a_trunk_passing_the_outlet_is_split_where_the_lake_joins_it():
    layout = _two_rivers_into_a_lake(_Layout(), outlet=(3, 7))
    # A second-order trunk runs along row 4 and passes under the outlet.
    layout.run([(5, 4), (4, 5)]).run([(4, 4), (4, 5)])
    layout.run([(4, 5), (4, 6), (4, 7), (4, 8), (4, 9), (4, 10)]).sea([(4, 10)])
    layout.run([(3, 7), (4, 8)], channel=False)
    reaches, links, lakes = layout.segment()
    assert links["split_cells"] == {_cell(4, 8)}
    above = _by_start(reaches, 4, 5)
    below = _by_start(reaches, 4, 8)
    assert above["stream_order"] == 2 and above["downstream_reach"] == below["id"]
    # Lake order 2 meets trunk order 2: third order from the junction on.
    assert below["stream_order"] == 3
    assert below["source_lakes"] == [0]
    # The new reach is numbered last: ids seed each river's drawn meander,
    # so the rivers not split keep the ids, and the bends, they had.
    assert below["id"] == len(reaches) - 1


def test_a_chain_of_lakes_links_the_first_lake_to_the_last_outlet():
    layout = _two_rivers_into_a_lake(_Layout(), outlet=(2, 7))
    layout.lake(1, [(2, 7), (2, 8)], (2, 9))
    layout.run([(2, 7), (2, 8), (2, 9)], channel=False)
    layout.run([(0, 5), (0, 6), (0, 7), (1, 8), (2, 8)])       # feeds lake 1
    layout.run([(2, 9), (2, 10), (2, 11), (2, 12), (2, 13)]).sea([(2, 13)])
    reaches, links, lakes = layout.segment()
    assert links["downstream_lake"] == {0: 1}
    assert lakes == {0: 2, 1: 2}                    # order 2 meets order 1
    below = _by_start(reaches, 2, 9)
    assert below["stream_order"] == 2 and below["source_lakes"] == [1]
    assert _by_start(reaches, 1, 0)["through_lakes"] == [0, 1]


def test_an_endorheic_lake_links_nothing():
    layout = _two_rivers_into_a_lake(_Layout(), outlet=None)
    reaches, links, lakes = layout.segment()
    assert links["outlet_reach"] == {} and lakes == {0: 2}
    assert not any("lake_outlet_reach" in r or "lake_inflow_reaches" in r
                   for r in reaches)


def test_an_outflow_that_runs_back_into_its_own_lake_is_not_linked():
    # On a level spill rim the receivers can lead from the solved outlet
    # along the shore and back in; linking it would make the lake its own
    # tributary and leave the Strahler pass without an answer.
    layout = _two_rivers_into_a_lake(_Layout(), outlet=(2, 7))
    layout.run([(2, 7), (1, 7), (1, 6), (1, 5), (2, 5)])
    reaches, links, lakes = layout.segment()
    assert links["outlet_reach"] == {} and lakes == {0: 2}
    assert _by_start(reaches, 2, 7)["stream_order"] == 1
    assert not any("lake_outlet_reach" in r for r in reaches)


def test_a_ring_of_two_lakes_is_cut_at_the_lower_lake():
    layout = _two_rivers_into_a_lake(_Layout(), outlet=(2, 7))
    layout.nodes[0].level_m = 300.0
    layout.lake(1, [(4, 9), (4, 10)], (3, 11), level=120.0)
    layout.run([(2, 7), (2, 8), (3, 9), (4, 9)])               # lake 0 -> lake 1
    layout.run([(3, 11), (3, 12), (2, 12), (1, 11), (1, 10), (1, 9), (1, 8),
                (1, 7), (1, 6), (2, 6)])                        # lake 1 -> lake 0
    reaches, links, lakes = layout.segment()
    below = _by_start(reaches, 2, 7)
    assert links["outlet_reach"] == {0: below["id"]}          # the higher lake drains
    assert 1 not in links["outlet_reach"]                     # the lower one keeps none
    assert below["stream_order"] == 2 and lakes[0] == 2


def test_rivers_that_meet_no_lake_are_segmented_exactly_as_before():
    layout = _Layout()
    layout.run([(1, 0), (1, 1), (1, 2), (2, 3)]).run([(3, 0), (3, 1), (3, 2), (2, 3)])
    layout.run([(2, 3), (2, 4), (2, 5), (2, 6)]).sea([(2, 6)])
    layout.lake(0, [(5, 10), (5, 11)], (5, 12))                 # nothing enters it
    reaches, links, lakes = layout.segment()
    assert links["inflow"] == {} and lakes == {}
    assert sorted(r["stream_order"] for r in reaches) == [1, 1, 2]
    assert not any(set(r) - {"id", "start", "end", "path", "upstream_reaches",
                             "downstream_reach", "stream_order"} for r in reaches)


# --- the measurements follow the links --------------------------------------

def test_metrics_follow_a_river_through_its_lake():
    # Two order-1 reaches enter a lake; the order-2 reach leaving it ends the
    # stream. Without the link each reach looked like its own basin.
    reaches = [
        {"id": 0, "stream_order": 1, "downstream_reach": -1, "lake_outlet_reach": 2,
         "length_km": 10.0, "end": 1},
        {"id": 1, "stream_order": 1, "downstream_reach": -1, "lake_outlet_reach": 2,
         "length_km": 30.0, "end": 1},
        {"id": 2, "stream_order": 2, "downstream_reach": -1, "length_km": 50.0,
         "end": 5},
    ]
    assert hm.network_downstream(reaches[0]) == 2
    assert hm.strahler_stream_ends(reaches) == {0, 1, 2}
    assert hm.terminal_reach_of(reaches) == {0: 2, 1: 2, 2: 2}
    drainage = np.zeros(6)
    drainage[5] = 900.0
    assert hm.main_stem_lengths(reaches, drainage) == [(900.0, 80.0)]


def test_main_stem_lengths_handle_a_chain_deeper_than_the_recursion_limit():
    import sys

    depth = sys.getrecursionlimit() * 3
    reaches = [{"id": index, "stream_order": 1, "length_km": 1.0,
                "downstream_reach": index + 1 if index + 1 < depth else -1,
                "end": 0} for index in range(depth)]
    pairs = hm.main_stem_lengths(reaches, np.array([5.0]))
    assert pairs == [(5.0, float(depth))]


def test_a_cycle_through_a_lake_link_ends_the_walk_instead_of_hanging():
    reaches = [
        {"id": 0, "stream_order": 1, "downstream_reach": 1, "length_km": 1.0, "end": 0},
        {"id": 1, "stream_order": 1, "downstream_reach": -1, "lake_outlet_reach": 0,
         "length_km": 1.0, "end": 0},
    ]
    assert len(hm.main_stem_lengths(reaches, np.array([5.0]))) == 1
    assert set(hm.terminal_reach_of(reaches)) == {0, 1}


@pytest.mark.parametrize("key", ["downstream_reach", "lake_outlet_reach"])
def test_network_downstream_reads_either_link(key):
    assert hm.network_downstream({key: 4}) == 4
    assert hm.network_downstream({}) == -1
    assert hm.network_downstream({key: "x"}) == -1
