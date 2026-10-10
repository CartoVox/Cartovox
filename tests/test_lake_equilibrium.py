"""Annual fill-spill-merge equilibrium against analytical and finite references."""
import numpy as np
import pytest

from world.coupled_lake_storage import advance_coupled_storage
from world.depression_storage import StorageGeometry
from world.lake_equilibrium import AnnualForcing, solve_equilibrium
from world.lake_storage import spin_up_storage
from world.sphere import Grid


def bowls():
    """Two one-m2-cell bowls (floors 1 m and 2 m) joined by a 5 m saddle."""
    grid = Grid(16, 8, 100.)
    grid.cell_area_km2[:] = 1e-6
    z = np.full((8, 16), -10.)
    land = np.zeros(z.shape, bool)
    land[1:7, 3:13] = True
    z[land] = 9.
    z[3:5, 5:7] = 1.
    z[3:5, 9:11] = 2.
    z[3:5, 7:9] = 5.
    return StorageGeometry(grid, z, land)


def forcing(geometry, *, runoff=None, liquid=0., evaporation=1., seepage=0.):
    shape = geometry.land.shape
    source = np.zeros(shape) if runoff is None else runoff
    return AnnualForcing(np.where(geometry.land, source, 0.).ravel(),
                         np.broadcast_to(np.asarray(liquid, float), shape).ravel().copy(),
                         np.broadcast_to(np.asarray(evaporation, float), shape).ravel().copy(),
                         np.broadcast_to(np.asarray(seepage, float), shape).ravel().copy())


def rim_runoff(geometry, rate):
    source = np.zeros(geometry.land.shape)
    source[2, 5] = rate  # a rim cell draining into the left bowl only
    return source


def closes(result, total):
    assert result.runoff_m3 == pytest.approx(total)
    assert (result.ocean_runoff_m3 + result.ocean_spill_m3 + result.consumed_m3
            + result.unresolved_m3) == pytest.approx(total, rel=1e-12, abs=1e-12)


def test_water_that_cannot_cover_the_floor_is_pinned_not_painted():
    g = bowls()
    result = solve_equilibrium(g, forcing(g, runoff=rim_runoff(g, 3.)))
    assert not result.depth_m.any()
    left = next(p for p in result.pools if 3 * 16 + 5 in p.shoreline_cells)
    assert not left.painted and not left.full
    assert left.level_m == 1. and left.shoreline_fraction == pytest.approx(.75)
    assert left.wet_area_m2 == pytest.approx(3.)
    assert left.evaporation_m3 == pytest.approx(3.) and left.outflow_m3 == 0.
    np.testing.assert_allclose(result.wet_fraction[3:5, 5:7], .75)
    closes(result, 3.)


def test_a_basin_with_no_water_stays_dry_however_cold_or_still():
    g = bowls()
    result = solve_equilibrium(g, forcing(g, evaporation=0.))
    assert not result.depth_m.any() and not result.wet_fraction.any()
    assert all(not pool.painted and pool.inflow_m3 == 0. for pool in result.pools)
    assert result.consumed_m3 == 0.


def test_full_bowl_spills_its_surplus_into_the_neighbouring_bowl():
    g = bowls()
    result = solve_equilibrium(g, forcing(g, runoff=rim_runoff(g, 6.)))
    np.testing.assert_allclose(result.depth_m[3:5, 5:7], 4.)
    assert not result.depth_m[3:5, 9:11].any()
    np.testing.assert_allclose(result.wet_fraction[3:5, 9:11], .5)
    (transfer,) = result.transfers
    assert transfer.rate_m3 == pytest.approx(2.)
    left = result.pool(transfer.source)
    right = result.pool(transfer.receiving)
    assert left.full and left.outflow_m3 == pytest.approx(2.)
    assert right.transfer_in_m3 == pytest.approx(2.) and not right.full
    assert result.ocean_spill_m3 == 0.
    closes(result, 6.)


def test_two_full_bowls_merge_and_rise_together_then_reach_the_sea():
    g = bowls()
    merged = solve_equilibrium(g, forcing(g, runoff=rim_runoff(g, 11.)))
    # 8 m2 of floor are wet; the saddle plateau holds the remaining 3 m3/yr.
    np.testing.assert_allclose(merged.depth_m[3:5, 5:7], 4.)
    np.testing.assert_allclose(merged.depth_m[3:5, 9:11], 3.)
    np.testing.assert_allclose(merged.wet_fraction[3:5, 7:9], .75)
    (pool,) = [p for p in merged.pools if p.painted]
    assert not pool.full and pool.level_m == 5. and pool.cells.size == 8
    assert not merged.transfers
    spilling = solve_equilibrium(g, forcing(g, runoff=rim_runoff(g, 20.)))
    np.testing.assert_allclose(spilling.depth_m[3:5, 5:11], 9. - g.elevation[3:5, 5:11])
    (pool,) = [p for p in spilling.pools if p.painted]
    assert pool.full and pool.outflow_m3 == pytest.approx(8.)
    assert spilling.ocean_spill_m3 == pytest.approx(8.)
    (transfer,) = spilling.transfers
    assert transfer.receiving == 0 and not g.land.ravel()[transfer.terminal]
    closes(spilling, 20.)


def test_rain_on_open_water_is_not_counted_twice_or_invented_from_dry():
    g = bowls()
    # A dry floor receives no runoff: its own rain cannot start a lake.
    dry = solve_equilibrium(g, forcing(g, liquid=1., evaporation=0.))
    assert not dry.depth_m.any()
    # Once any water arrives, every gaining bowl it reaches fills; the
    # merged lake rises to the rim and passes runoff plus its own rain on.
    wet = solve_equilibrium(g, forcing(g, runoff=rim_runoff(g, .5), liquid=1., evaporation=0.))
    np.testing.assert_allclose(wet.depth_m[3:5, 5:11], 9. - g.elevation[3:5, 5:11])
    (pool,) = [p for p in wet.pools if p.painted]
    assert pool.liquid_m3 == pytest.approx(12.) and pool.outflow_m3 == pytest.approx(12.5)
    assert wet.ocean_spill_m3 == pytest.approx(12.5)


def test_covered_cells_stop_generating_runoff():
    g = bowls()
    runoff = rim_runoff(g, 6.)
    runoff[3:5, 5:7] = 1.  # floor runoff only exists while the floor is dry
    result = solve_equilibrium(g, forcing(g, runoff=runoff))
    left = result.pool(result.transfers[0].source)
    # Floor wet: its 4 m3 of runoff are replaced, not added to 6 m3 of inflow.
    assert left.runoff_in_m3 == pytest.approx(6.)
    assert left.outflow_m3 == pytest.approx(2.)


def random_world(seed, distinct=True):
    rng = np.random.default_rng(seed + 7100)
    grid = Grid(13, 7, 100.)
    grid.cell_area_km2[:] = 1e-6
    z = (rng.uniform(0, 9, (7, 13)) if distinct
         else rng.integers(0, 9, (7, 13)).astype(float))
    land = rng.random(z.shape) > .12
    z[~land] = -1.
    g = StorageGeometry(grid, z, land)
    f = AnnualForcing(np.where(land, rng.random(z.shape) * 3., 0.).ravel(),
                      (rng.random(z.shape) * .5).ravel(),
                      (rng.random(z.shape) * 4.).ravel(),
                      (rng.random(z.shape) * .5).ravel())
    return g, f


@pytest.mark.parametrize('seed', range(60))
def test_random_terrain_conserves_water_and_paints_level_pools_below_spill(seed):
    g, f = random_world(seed, distinct=bool(seed % 2))
    result = solve_equilibrium(g, f)
    closes(result, float(f.runoff_m3.sum()))
    depth = result.depth_m.ravel()
    assert (depth >= 0).all() and not depth[~g.land.ravel()].any()
    nodes = g.hierarchy.nodes
    for pool in result.pools:
        node = nodes[pool.node - 1]
        assert node.spill_m is None or pool.level_m <= node.spill_m
        if pool.painted:
            np.testing.assert_allclose(g.elevation.ravel()[pool.cells] + depth[pool.cells],
                                       pool.level_m, rtol=0, atol=1e-12)
        assert pool.outflow_m3 >= 0 and (pool.outflow_m3 == 0 or pool.full)
        assert 0. <= pool.shoreline_fraction <= 1.
    # The painted water is a valid starting state for the finite reference.
    replay = g.fill(np.zeros(g.land.shape), initial_depth_m=result.depth_m)
    np.testing.assert_allclose(replay.depth_m, result.depth_m, atol=1e-10)


@pytest.mark.parametrize('seed', range(40))
def test_finite_reference_keeps_the_equilibrium_for_another_year(seed):
    g, f = random_world(seed)
    result = solve_equilibrium(g, f)
    shape = g.land.shape
    step = advance_coupled_storage(
        g, result.depth_m, runoff_m3=f.runoff_m3.reshape(shape),
        rain_m=f.liquid_m.reshape(shape), evaporation_m=f.evaporation_m.reshape(shape),
        seepage_m=f.seepage_m.reshape(shape))
    np.testing.assert_allclose(step.depth_m, result.depth_m, atol=1e-8)
    assert step.ocean_m3 == pytest.approx(result.ocean_runoff_m3 + result.ocean_spill_m3,
                                          rel=1e-9, abs=1e-9)


@pytest.mark.parametrize('seed', range(8))
def test_finite_reference_from_dry_converges_to_the_same_pools(seed):
    g, f = random_world(seed)
    result = solve_equilibrium(g, f)
    shape = g.land.shape
    step = dict(runoff_m3=f.runoff_m3.reshape(shape), rain_m=f.liquid_m.reshape(shape),
                evaporation_m=f.evaporation_m.reshape(shape), seepage_m=f.seepage_m.reshape(shape))
    settled = spin_up_storage(g, [step], max_cycles=4000, advance_step=advance_coupled_storage)
    assert settled.converged, settled.cycles
    np.testing.assert_allclose(settled.depth_m, result.depth_m, atol=1e-7)


def test_an_authored_dry_hollow_passes_its_water_on_without_standing_water():
    g = bowls()
    left = int(g.hierarchy.owner[3, 5])
    kept = solve_equilibrium(g, forcing(g, runoff=rim_runoff(g, 3.)), pass_through=[left])
    assert not kept.depth_m[3:5, 5:7].any() and not kept.wet_fraction[3:5, 5:7].any()
    pool = kept.pool(left)
    assert pool.pass_through and pool.full and pool.outflow_m3 == pytest.approx(3.)
    (transfer,) = kept.transfers
    right = kept.pool(transfer.receiving)
    # The right bowl receives everything and pins at 3/4 of its floor.
    assert right.transfer_in_m3 == pytest.approx(3.) and right.shoreline_fraction == pytest.approx(.75)
    closes(kept, 3.)
    assert kept.node_pool[left] == left


def test_every_node_maps_to_its_final_pool():
    g = bowls()
    merged = solve_equilibrium(g, forcing(g, runoff=rim_runoff(g, 20.)))
    (pool,) = [p for p in merged.pools if p.painted]
    for node in g.hierarchy.nodes:
        assert merged.node_pool[node.id] == pool.node


def test_full_lakes_sharing_a_sea_saddle_send_overflow_seaward_not_into_each_other():
    """One saddle cell touches both bowls and a channel down to the sea."""
    grid = Grid(16, 9, 100.)
    grid.cell_area_km2[:] = 1e-6
    z = np.full((9, 16), -10.)
    land = np.zeros(z.shape, bool)
    land[1:8, 2:13] = True
    z[land] = 9.
    z[3, 4:7] = 1.                     # west floor
    z[3, 8:11] = 2.                    # east floor
    z[3, 7] = 5.                       # the shared saddle cell
    z[4, 7], z[5, 7], z[6, 7], z[7, 7] = 4., 3., 2.5, 2.  # channel to the sea
    land[8, 7] = False
    g = StorageGeometry(grid, z, land)
    junction = g.hierarchy.junctions[g.hierarchy.nodes[0].junction]
    assert {contact[0] for contact in junction.contacts} == {0, 1, 2}
    runoff = np.zeros(z.shape)
    runoff[2, 4] = 40.                 # drains only into the west floor
    runoff[2, 10] = 40.                # drains only into the east floor
    result = solve_equilibrium(g, forcing(g, runoff=runoff))
    assert all(pool.full for pool in result.pools)
    graph = {}
    for transfer in result.transfers:
        graph.setdefault(transfer.source, set()).add(transfer.receiving)
    for source, targets in graph.items():
        for target in targets - {0}:
            assert source not in graph.get(target, set())
    assert result.consumed_m3 == pytest.approx(6.)
    assert result.ocean_spill_m3 == pytest.approx(74.)
    closes(result, 80.)
