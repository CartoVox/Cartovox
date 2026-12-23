"""The faster water kernels keep the answers of the plain cell-by-cell passes.

Evidence: docs/scientific-evidence/water-algorithms-2026-10-16/README.md.
"""
import numpy as np
import pytest

from world.analysis import cells_by_label
from world.depression_hierarchy import native_drainage
from world.depression_storage import StorageGeometry
from world.lake_equilibrium import AnnualForcing, solve_equilibrium
from world.sphere import Grid
from world.surface_flow import split_drainage
from world.surface_topology import neighbours


def terrain(width, height, seed, step=None):
    rng = np.random.default_rng(seed)
    grid = Grid(width, height, 6371.)
    z = rng.normal(0., 1., (height, width)).cumsum(axis=1).cumsum(axis=0)
    z = (z - z.mean()) / z.std() * 900. + 200. + rng.normal(0., 40., z.shape)
    if step:
        z = np.round(z / step) * step  # exact flats and shared saddles
    return grid, z, z > 0


def test_cells_by_label_matches_one_mask_per_label():
    labels = np.random.default_rng(3).integers(-1, 7, (9, 13))
    values, cells, starts = cells_by_label(labels)
    assert values.tolist() == np.unique(labels).tolist()
    for index, value in enumerate(values):
        np.testing.assert_array_equal(cells[starts[index]:starts[index + 1]],
                                      np.flatnonzero(labels == value))


@pytest.mark.parametrize("width,step", [(72, None), (72, 50.), (73, 50.)])
def test_split_layers_are_the_longest_path_from_a_source(width, step):
    grid, z, land = terrain(width, 36, 5, step)
    flow = split_drainage(grid, z, land)
    count = z.size
    receivers = np.vstack((flow.receiver_a.ravel(), flow.receiver_b.ravel()))
    weights = np.vstack((flow.fraction_a.ravel(), flow.fraction_b.ravel()))
    level = np.zeros(count, dtype=np.int64)
    for cell in flow.order:  # the plain pass over the native order
        for receiver, weight in zip(receivers, weights):
            if weight[cell] > 0:
                level[receiver[cell]] = max(level[receiver[cell]], level[cell] + 1)
    routed = np.flatnonzero(weights.sum(axis=0) > 0)
    np.testing.assert_array_equal(flow._layer_cells,
                                  routed[np.argsort(level[routed], kind="stable")])


@pytest.mark.parametrize("width,step", [(72, 50.), (73, 25.)])
def test_flats_walk_as_before_and_lone_pits_take_their_level_sea_exit(width, step):
    grid, z, land = terrain(width, 36, 8, step)
    land = z >= 0.  # sea-level land meets sea cells at an equal head
    flow = native_drainage(grid, z, land)
    adjacent = neighbours(grid)
    heads = np.where(land, z, 0.).ravel()
    receiver = flow.receiver.ravel()
    for cell in np.flatnonzero(land.ravel()):
        target = receiver[cell]
        if target >= 0:
            # Every receiver is a neighbour no higher than the cell.
            assert target in adjacent[:, cell] and heads[target] <= heads[cell]
    order = np.empty(z.size, dtype=np.int64)
    order[flow.order] = np.arange(z.size)
    live = receiver >= 0
    assert (order[receiver[live]] > order[np.flatnonzero(live)]).all()


def test_each_cell_drains_to_the_native_sink_its_receivers_reach():
    grid, z, land = terrain(72, 36, 11, 50.)
    geometry = StorageGeometry(grid, z, land)
    receiver = geometry.flow.receiver.ravel()
    for cell in range(0, z.size, 7):
        while receiver[cell] >= 0:
            cell = receiver[cell]
        assert geometry.terminal[cell] == cell
    sinks = geometry.terminal
    assert (receiver[sinks] < 0).all()


def test_a_solve_memo_changes_nothing():
    grid, z, land = terrain(72, 36, 13, 25.)
    geometry = StorageGeometry(grid, z, land)
    rng = np.random.default_rng(1)
    runoff = np.where(land, rng.uniform(0., 4e10, z.shape), 0.).ravel()
    forcing = AnnualForcing(runoff, np.full(z.size, .3), np.full(z.size, .5), np.zeros(z.size))
    plain = solve_equilibrium(geometry, forcing)
    memo = {}
    first = solve_equilibrium(geometry, forcing, memo=memo)
    again = solve_equilibrium(geometry, forcing, memo=memo)
    assert [key for key in memo if isinstance(key, tuple)] == [()]
    def pools(result):
        return [(p.node, p.level_m, p.full, p.cells.tolist(), p.shoreline_cells.tolist(),
                 p.runoff_in_m3, p.outflow_m3, p.evaporation_m3) for p in result.pools]
    assert plain.transfers and any(p.cells.size for p in plain.pools)
    for result in (first, again):
        assert pools(result) == pools(plain) and result.transfers == plain.transfers
        np.testing.assert_array_equal(result.depth_m, plain.depth_m)


def test_solves_sharing_a_memo_and_a_routing_agree_with_solves_apart():
    """A drawn map keeps a few more hollows dry at every solve; pools and
    runoff an earlier solve worked out are handed on only where they are the
    very same (world/settled_water.py ``solve_with_author_constraints``)."""
    rng = np.random.default_rng(5)
    grid, elevation, land = terrain(72, 36, 11, 50.)
    geometry = StorageGeometry(grid, elevation, land)
    z = geometry.elevation
    runoff = np.where(geometry.land, rng.uniform(1e7, 4e8, z.shape), 0.).ravel()
    forcing = AnnualForcing(runoff, np.full(z.size, .3), np.full(z.size, .5), np.zeros(z.size))
    ids = [node.id for node in geometry.hierarchy.nodes]
    assert len(ids) > 20
    receiver = np.asarray(geometry.flow.receiver, dtype=np.int64).ravel()
    memo = {}
    reused = 0
    for routing in (None, receiver):
        rounds = {}
        dry = set()
        # Growing, as the author's hollows are found, and then none again.
        for more in [(), *np.array_split(rng.permutation(ids)[:len(ids) // 2], 5), None]:
            dry = set() if more is None else dry | {int(node) for node in more}
            before = {id(pool[1]) for pool in memo.get('pools', {}).values()}
            shared = solve_equilibrium(geometry, forcing, pass_through=dry, receiver=routing,
                                       memo=memo, rounds=rounds)
            apart = solve_equilibrium(geometry, forcing, pass_through=dry, receiver=routing)
            reused += sum(id(pool) in before for pool in shared.pools)
            for name in ("depth_m", "pool_node", "wet_fraction", "node_pool"):
                np.testing.assert_array_equal(getattr(shared, name), getattr(apart, name))
            assert shared.transfers == apart.transfers
            assert (shared.ocean_runoff_m3, shared.ocean_spill_m3, shared.consumed_m3,
                    shared.unresolved_m3) == (apart.ocean_runoff_m3, apart.ocean_spill_m3,
                                              apart.consumed_m3, apart.unresolved_m3)
            for ours, theirs in zip(shared.pools, apart.pools, strict=True):
                for name in ours.__dataclass_fields__:
                    np.testing.assert_array_equal(getattr(ours, name), getattr(theirs, name))
    assert reused > len(ids)
