"""Lake identity follows actual shared heads without painting dry nodes."""
from dataclasses import replace
import math

import numpy as np
import pytest

from tests.test_finite_water_state import session
from tests.test_lake_losses import bowls, flat
from world.finite_lake_catalogue import _snapshot, catalogue_water_cycle
from world.finite_water_state import FiniteWaterSession


def verify(geometry, snapshot):
    assert not snapshot.pool_id.flags.writeable
    np.testing.assert_array_equal(snapshot.pool_id > 0, snapshot.depth_m > 0)
    ids = {pool.id for pool in snapshot.pools}
    assert ids == set(np.unique(snapshot.pool_id)) - {0}
    for pool in snapshot.pools:
        cells = np.flatnonzero(snapshot.pool_id.ravel() == pool.id)
        np.testing.assert_array_equal(cells, pool.cells)
        assert not pool.cells.flags.writeable
        assert pool.volume_m3 == math.fsum(geometry.areas[cells] * snapshot.depth_m.ravel()[cells])
        assert pool.area_m2 == math.fsum(geometry.areas[cells])
        assert pool.maximum_depth_m == snapshot.depth_m.ravel()[cells].max()
        heads = geometry.elevation.ravel()[cells] + snapshot.depth_m.ravel()[cells]
        assert pool.level_m == heads.min()
        assert pool.head_spread_m == heads.max() - heads.min()
        assert np.isin(cells, geometry.hierarchy.cells(pool.id)).all()
    assert snapshot.volume_m3 == pytest.approx(math.fsum(snapshot.depth_m.ravel() * geometry.areas), rel=1e-14)


def painted(geometry, level):
    return np.where(geometry.land, np.maximum(level - geometry.elevation, 0.), 0.).astype('<f8')


def test_two_child_lakes_join_at_exact_saddle_then_restore_original_ids():
    g = bowls()
    below = _snapshot(g, painted(g, 4.), 0)
    saddle = _snapshot(g, painted(g, 5.), 1)
    above = _snapshot(g, painted(g, 6.), 2)
    receded = _snapshot(g, painted(g, 3.), 3)
    assert len(below.pools) == len(receded.pools) == 2
    assert len(saddle.pools) == len(above.pools) == 1
    parent = saddle.pools[0].id
    assert above.pools[0].id == parent
    assert set(g.hierarchy.nodes[parent - 1].children) == {pool.id for pool in below.pools}
    assert {pool.id for pool in receded.pools} == {pool.id for pool in below.pools}
    # Saddle cells at zero depth do not acquire a water-painted bridge.
    assert not saddle.pool_id[3:5, 7:9].any()
    for snap in (below, saddle, above, receded): verify(g, snap)


def test_full_child_cannot_make_its_dry_sibling_a_shared_lake():
    g = bowls(); depth = np.zeros(g.land.shape, dtype='<f8')
    depth[3:5, 5:7] = 4.
    result = _snapshot(g, depth, 0)
    assert len(result.pools) == 1
    assert not g.hierarchy.nodes[result.pools[0].id - 1].children
    assert not result.pool_id[3:5, 9:11].any()
    verify(g, result)


def test_equal_child_heads_below_saddle_keep_distinct_pool_identities():
    g = bowls(); result = _snapshot(g, painted(g, 4.), 0)
    assert len(result.pools) == 2 and {p.level_m for p in result.pools} == {4.}
    verify(g, result)


def test_positive_subpixel_depth_has_no_arbitrary_minimum_lake_threshold():
    g = flat(); depth = np.full(g.land.shape, 1e-15)
    result = _snapshot(g, depth, 0)
    assert len(result.pools) == 1 and (result.pool_id > 0).all()
    assert result.volume_m3 == pytest.approx(18e-15, rel=1e-15, abs=0.)
    verify(g, result)


@pytest.mark.parametrize('cut', [0, 1, 5, 12, 13, 24, 25])
def test_saved_catalogue_observes_only_elapsed_endpoints_and_retains_flow(cut, tmp_path):
    s = session(); state = s.start()
    if cut: state, _ = s.advance(state, steps=cut)
    path = tmp_path / 'water.npz'; token = s.save(path, state); before = path.read_bytes()
    restored, saved, revision = FiniteWaterSession.restore(path); assert revision == token
    catalogue = catalogue_water_cycle(restored, saved)
    assert len(catalogue.snapshots) == len(catalogue.recovery.frames) + 1
    assert [snap.completed_steps for snap in catalogue.snapshots] == list(range(catalogue.recovery.start_step, cut + 1))
    np.testing.assert_array_equal(catalogue.snapshots[-1].depth_m, saved.depth_m)
    for snap in catalogue.snapshots: verify(restored.geometry, snap)
    for frame in catalogue.recovery.frames:
        assert frame.water.channel_flow is not None
        assert frame.water.spills is not None
    assert path.read_bytes() == before


def test_geometry_namespace_is_stable_across_time_and_forcing_changes():
    s = session(); first = catalogue_water_cycle(s, s.start())
    altered = FiniteWaterSession(s.geometry, replace(s.cycle, liquid_source='another verified scenario'),
                                year_seconds=s.year_seconds * 2)
    second = catalogue_water_cycle(altered, altered.start())
    assert first.geometry_sha256 == second.geometry_sha256
    assert first.recovery.context_sha256 != second.recovery.context_sha256


def test_snapshot_arrays_are_included_in_catalogue_retention_limit():
    s = session(); state, _ = s.advance(s.start(), steps=5)
    result = catalogue_water_cycle(s, state)
    expected = result.recovery.recorded_array_bytes + sum(snap.pool_id.nbytes
        + sum(pool.cells.nbytes for pool in snap.pools) for snap in result.snapshots)
    assert result.recorded_array_bytes == expected
    with pytest.raises(ValueError, match='catalogue arrays.*byte budget'):
        catalogue_water_cycle(s, state, max_record_bytes=expected - 1)
    assert catalogue_water_cycle(s, state, max_record_bytes=expected).recorded_array_bytes == expected


def test_dry_starting_pits_and_cold_production_proxy_do_not_create_catalogue_lakes():
    from tests.test_production_storage_forcing import production
    _, hydrology, _ = production(cold=True)
    # Settled lakes paint no frozen, input-free minimum pool either.
    assert not hydrology.lake_depth.any()
    s = FiniteWaterSession.from_hydrology(hydrology)
    state, _ = s.advance(s.start(), steps=4)
    result = catalogue_water_cycle(s, state)
    assert all(not snap.pools and not snap.pool_id.any() for snap in result.snapshots)


def test_isolated_lake_uses_real_global_cell_indices_and_native_m2_metrics():
    g = bowls(); depth = np.zeros(g.land.shape, dtype='<f8'); depth[3:5, 9:11] = 1.
    result = _snapshot(g, depth, 7)
    assert len(result.pools) == 1
    np.testing.assert_array_equal(result.pools[0].cells, [57, 58, 73, 74])
    assert result.pools[0].area_m2 == 4. and result.pools[0].volume_m3 == 4.
    verify(g, result)


def test_coupled_recession_and_replenishment_return_the_same_parent_identity():
    from types import MappingProxyType
    from world.lake_forcing import StorageCycle
    g = bowls(); shape = g.land.shape
    source = np.zeros(shape); source[3, 5] = 40.
    initial = g.fill(source).depth_m
    evaporation = np.zeros(shape); evaporation[3:5, 5:7] = 6.
    def forcing(runoff, loss, rain=0.):
        values = {'runoff_m3': runoff.copy(), 'rain_m': np.full(shape, rain),
                  'evaporation_m': loss.copy(), 'seepage_m': np.zeros(shape)}
        for value in values.values(): value.setflags(write=False)
        return MappingProxyType(values)
    cycle = StorageCycle(('recession', 'replenishment'), (.5, .5), 1,
        # Rain replenishes existing water. Land runoff placed directly on an
        # already-wet pit is correctly displaced by the liquid rain source.
        (forcing(np.zeros(shape), evaporation), forcing(np.zeros(shape), np.zeros(shape), rain=6.)),
        'explicit-analytical-split-and-join')
    s = FiniteWaterSession(g, cycle, year_seconds=100.)
    state, _ = s.advance(s.start(initial_depth_m=initial), steps=2)
    result = catalogue_water_cycle(s, state)
    assert [len(snap.pools) for snap in result.snapshots] == [1, 2, 1]
    assert result.snapshots[0].pools[0].id == result.snapshots[2].pools[0].id
    for snap in result.snapshots: verify(g, snap)
