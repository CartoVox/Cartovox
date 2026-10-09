"""Nested basins checked against explicit geometry and independent floods."""
from collections import deque

import numpy as np
import pytest

from world.depression_hierarchy import build_hierarchy, native_drainage
from world.sphere import Grid


def nested_bowls():
    grid = Grid(16, 8, 100.)
    z = np.full((8, 16), -10.)
    land = np.zeros(z.shape, bool); land[1:7, 3:13] = True
    z[land] = 9.
    z[3:5, 5:7] = 1.
    z[3:5, 9:11] = 2.
    z[3:5, 7:9] = 5.
    return grid, z, land


def test_nested_bowls_keep_the_inner_saddle_and_combined_ocean_spill():
    grid, z, land = nested_bowls()
    before = z.copy(); hierarchy = build_hierarchy(grid, z, land)
    assert len(hierarchy.nodes) == 3
    left, right, parent = hierarchy.nodes
    assert (left.birth_m, right.birth_m, parent.birth_m) == (1., 2., 5.)
    assert (left.spill_m, right.spill_m, parent.spill_m) == (5., 5., 9.)
    assert parent.children == (left.id, right.id)
    assert left.parent == right.parent == parent.id and parent.parent == 0
    for node in hierarchy.nodes:
        cells = hierarchy.cells(node.id)
        expected = ((node.spill_m - z.ravel()[cells]) * grid.cell_area_km2.ravel()[cells] * 1e6).sum()
        assert node.capacity_m3 == pytest.approx(expected, rel=1e-13)
        assert node.area_m2 == pytest.approx(grid.cell_area_km2.ravel()[cells].sum() * 1e6)
        neighbors = grid.neighbors8(np.arange(z.size).reshape(z.shape)).reshape(8, -1)
        assert node.spill_to in neighbors[:, node.spill_from]
        assert max(z.ravel()[node.spill_from], z.ravel()[node.spill_to]) == node.spill_m
    np.testing.assert_array_equal(z, before)
    assert not hierarchy.owner.flags.writeable


def test_flat_floor_is_one_leaf_and_a_terminal_planet_has_no_fictional_ocean():
    grid = Grid(12, 6, 100.)
    z = np.ones((6, 12)); land = np.ones(z.shape, bool)
    h = build_hierarchy(grid, z, land)
    assert len(h.nodes) == 1
    node = h.nodes[0]
    assert node.children == () and node.parent == -1
    assert node.spill_m is None and node.capacity_m3 is None
    assert node.spill_from == node.spill_to == -1
    assert np.isinf(h.ultimate_spill()).all()
    assert node.area_m2 == pytest.approx(grid.total_area_km2 * 1e6)


def test_all_ocean_has_no_depressions():
    grid = Grid(12, 6, 100.)
    h = build_hierarchy(grid, np.full((6, 12), -10.), np.zeros((6, 12), bool))
    assert h.nodes == () and not h.owner.any()
    assert np.isnan(h.ultimate_spill()).all()


def connected_below(grid, z, land, start, level):
    """Independent breadth-first oracle, intentionally not union-find."""
    neighbors = grid.neighbors8(np.arange(z.size).reshape(z.shape)).reshape(8, -1)
    admissible = ~land.ravel() | (z.ravel() < level)
    visited = {start}; pending = deque([start]); ocean = False
    while pending:
        cell = pending.popleft()
        ocean |= not land.ravel()[cell]
        for other in neighbors[:, cell]:
            other = int(other)
            if admissible[other] and other not in visited:
                visited.add(other); pending.append(other)
    return visited, ocean


@pytest.mark.parametrize('seed', range(20))
def test_every_node_matches_an_independent_sublevel_component(seed):
    grid = Grid(12, 6, 100.)
    rng = np.random.default_rng(seed)
    z = rng.integers(0, 8, (6, 12)).astype(float)
    land = rng.random(z.shape) > .12; z[~land] = -1.
    h = build_hierarchy(grid, z, land)
    for node in h.nodes:
        cells = h.cells(node.id)
        if node.spill_m is None:
            assert land.all()
            continue
        before, ocean = connected_below(grid, z, land, node.pit, node.spill_m)
        # Multiple separate plateaus at the same merge level may create
        # zero-height intermediate nodes; their storage is the union below it.
        if node.birth_m < node.spill_m:
            assert not ocean
            assert set(cells) == before
        assert node.capacity_m3 == pytest.approx(float(np.sum(
            (node.spill_m-z.ravel()[cells]) * grid.cell_area_km2.ravel()[cells]*1e6)), rel=1e-12)


@pytest.mark.parametrize('shift', [1, 3, 8])
def test_rotating_longitude_preserves_storage_and_escape_heights(shift):
    grid, z, land = nested_bowls()
    first = build_hierarchy(grid, z, land)
    moved = build_hierarchy(grid, np.roll(z, shift, 1), np.roll(land, shift, 1))
    np.testing.assert_allclose(moved.ultimate_spill(), np.roll(first.ultimate_spill(), shift, 1))
    np.testing.assert_allclose(sorted(n.capacity_m3 for n in first.nodes),
                               sorted(n.capacity_m3 for n in moved.nodes))


def test_large_vertical_datum_does_not_erase_small_storage():
    grid, z, land = nested_bowls()
    low = build_hierarchy(grid, z, land)
    high = build_hierarchy(grid, z+1e12, land, ocean_level_m=1e12)
    np.testing.assert_allclose([n.capacity_m3 for n in low.nodes],
                               [n.capacity_m3 for n in high.nodes], rtol=1e-13)


@pytest.mark.parametrize('bad', ['nan', 'shape', 'integer_mask'])
def test_corrupt_ground_is_not_silently_repaired(bad):
    grid, z, land = nested_bowls()
    if bad == 'nan': z[2, 3] = np.nan
    if bad == 'shape': z = z[:-1]
    if bad == 'integer_mask': land = land.astype(int)
    with pytest.raises(ValueError, match='finite terrain'):
        build_hierarchy(grid, z, land)


@pytest.mark.parametrize('seed', range(20))
def test_native_flow_never_climbs_and_conserves_every_source_at_real_terminals(seed):
    grid = Grid(12, 6, 100.)
    rng = np.random.default_rng(seed)
    z = rng.integers(0, 8, (6, 12)).astype(float)
    land = rng.random(z.shape) > .12; z[~land] = -1.
    flow = native_drainage(grid, z, land)
    receiver = flow.receiver.ravel()
    rank = np.empty(z.size, int); rank[flow.order] = np.arange(z.size)
    active = receiver >= 0
    source = np.flatnonzero(active)
    assert np.all(z.ravel()[receiver[active]] <= z.ravel()[source])
    assert np.all(rank[receiver[active]] > rank[source])
    water = np.where(land, rng.random(z.shape), 0.).ravel()
    total = water.sum()
    for cell in flow.order:
        if receiver[cell] >= 0:
            water[receiver[cell]] += water[cell]
    assert water[~active].sum() == pytest.approx(total, rel=1e-14)


def test_closed_native_flats_terminate_in_the_corresponding_leaf_bowls():
    grid, z, land = nested_bowls()
    h = build_hierarchy(grid, z, land); flow = native_drainage(grid, z, land)
    sinks = np.flatnonzero(land.ravel() & (flow.receiver.ravel() < 0))
    assert set(sinks) == {n.pit for n in h.nodes if not n.children}
    # The initial water cannot already climb to the outer9m spill.
    assert all(z.ravel()[cell] in (1., 2.) for cell in sinks)


def test_flat_coast_drains_to_equal_height_ocean_instead_of_inventing_a_sink():
    grid = Grid(12, 6, 100.); z = np.zeros((6, 12))
    land = np.ones(z.shape, bool); land[:, 0] = False
    flow = native_drainage(grid, z, land)
    assert (flow.receiver[land] >= 0).all()


@pytest.mark.parametrize('seed', range(10))
def test_ultimate_storage_roots_agree_with_ocean_flood_escape(seed):
    from world.hydrography import priority_flood
    grid = Grid(16, 8, 100.); rng = np.random.default_rng(seed)
    z = rng.uniform(0, 100, (8, 16)); land = np.ones(z.shape, bool)
    land[:, :2] = False; z[~land] = -10.
    h = build_hierarchy(grid, z, land)
    filled, _ = priority_flood(grid, z, land)
    wet = h.owner > 0
    np.testing.assert_array_equal(wet, land & (filled > z))
    np.testing.assert_allclose(h.ultimate_spill()[wet], filled[wet], rtol=0, atol=0)
