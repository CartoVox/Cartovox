"""Hydrology model version 3 finds channels on the channel tree, where flow converges."""

from __future__ import annotations

import numpy as np

from world.config import CONFIG, load_saved_config
from world.hydrology import channel_continuity, channel_tree


def _chain(down_pairs, size):
    down = np.full(size, -1, dtype=np.int64)
    for source, destination in down_pairs:
        down[source] = destination
    return down


def test_sheet_flow_on_a_smooth_slope_gathers_one_cell_per_cell_of_path():
    # Three parallel strips of five cells, each draining straight to the sea
    # at cell 15.  Tree area grows by one cell per cell of path: ratio 1.
    size = 16
    pairs = []
    for strip in range(3):
        cells = [strip * 5 + k for k in range(5)]
        for k, cell in enumerate(cells):
            pairs.append((cell, cells[k + 1] if k < 4 else 15))
    down = _chain(pairs, size)
    land = np.ones(size, dtype=bool)
    sink = np.zeros(size, dtype=bool)
    land[15] = False
    sink[15] = True
    order = np.arange(size)          # contributors already precede receivers
    tree, path = channel_tree(down, order, land, sink, np.ones(size))
    assert path[4] == 5 and path[9] == 5
    assert list(tree[:5]) == [1, 2, 3, 4, 5]
    assert np.allclose(tree[:15] / path[:15], 1.0)
    assert tree[15] == 15.0             # the sea receives every strip whole


def test_a_valley_that_captures_its_neighbours_converges_downstream():
    # A trunk 0->1->2->3->sea(9) fed by side cells 4,5 into 1 and 6,7,8 into 2.
    size = 10
    pairs = [(0, 1), (1, 2), (2, 3), (3, 9), (4, 1), (5, 1), (6, 2), (7, 2), (8, 2)]
    down = _chain(pairs, size)
    land = np.ones(size, dtype=bool)
    sink = np.zeros(size, dtype=bool)
    land[9] = False
    sink[9] = True
    order = np.array([0, 4, 5, 6, 7, 8, 1, 2, 3, 9])
    tree, path = channel_tree(down, order, land, sink, np.full(size, 2.0))
    assert list(path[[0, 1, 2, 3]]) == [1, 2, 3, 4]
    assert list(tree[[0, 1, 2, 3]]) == [2.0, 8.0, 16.0, 18.0]
    convergence = tree / 2.0 / path
    assert convergence[0] == 1.0 and convergence[1] == 2.0
    assert convergence[2] > 2.5 and convergence[3] > 2.0
    assert np.allclose(convergence[4:9], 1.0)   # side cells are sheet flow


def test_the_tree_never_counts_a_cell_twice_however_flow_was_spread():
    # Whatever D-infinity did with fractions, each cell has one receiver in
    # the tree, so the outlet's area is exactly the land area upstream.
    size = 12
    pairs = [(k, k + 1) for k in range(10)] + [(10, 11)]
    down = _chain(pairs, size)
    land = np.ones(size, dtype=bool)
    sink = np.zeros(size, dtype=bool)
    land[11] = False
    sink[11] = True
    area = np.linspace(1.0, 2.0, size)
    tree, _path = channel_tree(down, np.arange(size), land, sink, area)
    assert np.isclose(tree[10], area[:11].sum())


def test_a_channel_once_begun_runs_to_the_sea_and_carries_its_regime():
    # 0->1->2->3->4->sea(5); only cell 1 passed the convergence test, and a
    # lake sits at 4 so the channel must stop before it.
    size = 6
    down = _chain([(0, 1), (1, 2), (2, 3), (3, 4), (4, 5)], size)
    river = np.zeros(size, dtype=bool)
    river[1] = True
    regime = np.zeros(size, dtype=np.int8)
    regime[1] = 2
    allowed = np.ones(size, dtype=bool)
    allowed[4] = False                       # lake
    allowed[5] = False                       # sea
    joined, regimes = channel_continuity(
        river, down, np.arange(size), allowed, regime)
    assert list(joined) == [False, True, True, True, False, False]
    assert list(regimes) == [0, 2, 2, 2, 0, 0]
    assert not river[2] and regime[2] == 0     # inputs are untouched


def test_one_hydrology_model_and_an_old_worlds_version_is_reported_not_kept():
    """Before 1.0 there is one model; a world saved with a model version
    rebuilds under it, and the load report names the field it dropped."""
    assert not hasattr(CONFIG, "hydrology_model_version")
    assert CONFIG.river_convergence_min == 1.5
    saved, report = load_saved_config({"hydrology_model_version": 2, "seed": 1})
    assert not hasattr(saved, "hydrology_model_version")
    assert "hydrology_model_version" in report["unknown_fields"]
    source = open("world/hydrology.py", encoding="utf-8").read()
    assert "hydrology_model_version" not in source
    assert "channel_tree(" in source and "river_convergence_min" in source
    assert "channel_continuity(" in source
    assert "self.channel_drainage_km2 = drain" in source