"""Finite water and dry channel volumes must use the same source/time state."""
import numpy as np
import pytest
from dataclasses import replace

from world.coupled_lake_storage import advance_coupled_storage
from world.depression_storage import StorageGeometry
from world.sphere import Grid
from world.lake_channel_flow import validate_channel_flow
from tests.test_lake_losses import bowls, flat


def run(geometry, depth=0., **forcing):
    values = dict(runoff_m3=0., rain_m=0., evaporation_m=0., seepage_m=0.)
    values.update(forcing)
    return advance_coupled_storage(geometry, depth, **values, record_channel_flow=True)


def oracle(flow, sources, stop):
    result = sources.ravel().copy()
    edges = [np.zeros(result.size), np.zeros(result.size)]
    for cell in flow.order:
        if stop.ravel()[cell]:
            continue
        for index, (receiver, fraction) in enumerate(((flow.receiver_a, flow.fraction_a),
                                                     (flow.receiver_b, flow.fraction_b))):
            share = fraction.ravel()[cell]
            if share > 0:
                volume = result[cell] * share
                edges[index][cell] = volume
                result[receiver.ravel()[cell]] += volume
    return result.reshape(sources.shape), [edge.reshape(sources.shape) for edge in edges]


def check(geometry, result, runoff=0.):
    flow = result.channel_flow
    assert flow.relative_closure < 1e-10
    assert flow.captured_runoff_m3.sum() + flow.ocean_runoff_m3.sum() == pytest.approx(result.runoff_m3)
    assert flow.pool_runoff_m3.sum() == pytest.approx(flow.captured_runoff_m3.sum())
    for volume, receiver in ((flow.runoff_edge_a_m3, geometry.split_flow.receiver_a),
                             (flow.runoff_edge_b_m3, geometry.split_flow.receiver_b)):
        sources = np.flatnonzero(volume.ravel() > 0)
        destinations = receiver.ravel()[sources]
        assert (destinations >= 0).all()
        assert (geometry.surface_heads.ravel()[sources] >= geometry.surface_heads.ravel()[destinations]).all()
    if flow.spill_edges.size:
        sources, destinations = flow.spill_edges.T
        assert (geometry.surface_heads.ravel()[sources] >= geometry.surface_heads.ravel()[destinations]).all()
        assert np.all(np.any(geometry.adjacent[:, sources] == destinations, axis=0))
    for name in ('runoff_edge_a_m3', 'runoff_edge_b_m3', 'captured_runoff_m3',
                 'ocean_runoff_m3', 'pool_runoff_m3', 'spill_edges', 'spill_edge_m3'):
        assert not getattr(flow, name).flags.writeable
    validate_channel_flow(geometry, result, runoff)


def test_absorbing_flow_retains_first_water_entry_in_batched_native_graph():
    geometry = bowls()
    source = np.zeros(geometry.land.shape); source[2, 5] = 40.
    stop = np.zeros(source.shape, dtype=bool); stop[3:5, 5:7] = True
    expected, _ = oracle(geometry.split_flow, source, stop)
    actual = geometry.split_flow.accumulate(np.stack((source, source * 2)), stop_mask=stop)
    np.testing.assert_allclose(actual, np.stack((expected, expected * 2)), rtol=1e-14)
    np.testing.assert_array_equal(source[2, 5], 40.)
    for bad in (stop.astype(int), np.zeros((2, 2), dtype=bool)):
        with pytest.raises(ValueError, match='stop mask'):
            geometry.split_flow.accumulate(source, stop_mask=bad)


def test_water_covered_sources_cannot_create_dry_channel_flux():
    geometry = flat()
    result = run(geometry, np.full(geometry.land.shape, 2.), runoff_m3=100., rain_m=1.)
    assert result.runoff_m3 == 0.
    assert not result.channel_flow.runoff_edge_a_m3.any()
    assert not result.channel_flow.runoff_edge_b_m3.any()
    assert not result.channel_flow.captured_runoff_m3.any()
    assert geometry.split_flow.accumulate(np.full(geometry.land.shape, 100.)).max() > 100.
    check(geometry, result, 100.)


def test_rounded_wet_time_does_not_invent_native_dry_runoff():
    geometry = flat()
    result = run(geometry, np.full(geometry.land.shape, 2.), runoff_m3=5e8)
    wet = result.wet_time_fraction.copy()
    wet[0, 0] = np.nextafter(1., 0.)
    rounded = replace(result, wet_time_fraction=wet)
    assert not result.runoff_source_m3.any()
    assert not result.runoff_source_m3.flags.writeable
    validate_channel_flow(geometry, rounded, 5e8)
    # Preserves the native failure: 1 ULP of occupation creates 5.55e-8 m3
    # if the source is inferred by subtraction. The cell tolerance stays 1e-10.
    with pytest.raises(ValueError, match='cell budgets'):
        validate_channel_flow(geometry, replace(rounded, runoff_source_m3=None), 5e8)


def test_tiny_real_dry_share_survives_a_wet_fraction_rounded_to_one():
    geometry = flat()
    result = run(geometry, np.full(geometry.land.shape, 2.),
                 runoff_m3=1e18, evaporation_m=4.)
    # First half drains 2 m. The empty shelf then balances 4 m/step loss
    # against 1e18 m3/cell/step source on 1 m2 cells: dry time ~2e-18.
    # A rounded wet-time field is 1, but the real accepted source is 2 m3/cell.
    np.testing.assert_array_equal(result.wet_time_fraction, 1.)
    np.testing.assert_allclose(result.runoff_source_m3, 2., rtol=1e-14)
    assert result.runoff_m3 == pytest.approx(36., rel=1e-14)
    assert result.evaporation_m3 == pytest.approx(72., rel=1e-14)
    assert not result.depth_m.any()
    check(geometry, result, 1e18)


@pytest.mark.parametrize('value', [-1., np.nan, 101.])
def test_malformed_accepted_source_cannot_pass_graph_replay(value):
    geometry = flat(); result = run(geometry, runoff_m3=100.)
    bad = result.runoff_source_m3.copy(); bad.flat[0] = value
    with pytest.raises(ValueError, match='accepted runoff source'):
        validate_channel_flow(geometry, replace(result, runoff_source_m3=bad), 100.)


def test_empty_flat_has_no_zero_time_runoff_burst_when_wet_balance_is_zero():
    geometry = flat(); result = run(geometry, runoff_m3=100.)
    assert result.runoff_m3 == 0.
    assert not result.depth_m.any()
    assert not result.runoff_source_m3.any()
    assert not result.channel_flow.captured_runoff_m3.any()
    check(geometry, result, 100.)


def test_rising_shoreline_stops_runoff_at_the_actual_wet_cells():
    grid = Grid(6, 3, 100.); grid.cell_area_km2[:] = 1e-6
    z = np.zeros((3, 6)); z[:, 3:] = 1.
    geometry = StorageGeometry(grid, z, np.ones(z.shape, dtype=bool))
    result = run(geometry, runoff_m3=1.)
    np.testing.assert_allclose(result.depth_m, np.where(z == 0., 1., 0.))
    assert result.runoff_m3 == pytest.approx(9.)
    source = np.where(z > 0., 1., 0.)
    accumulated, edges = oracle(geometry.split_flow, source, z == 0.)
    np.testing.assert_allclose(result.channel_flow.runoff_edge_a_m3, edges[0], atol=1e-14)
    np.testing.assert_allclose(result.channel_flow.runoff_edge_b_m3, edges[1], atol=1e-14)
    np.testing.assert_allclose(result.channel_flow.captured_runoff_m3, np.where(z == 0., accumulated, 0.))
    check(geometry, result, 1.)


def test_pinned_dry_shelf_keeps_fractional_occupation_in_channel_volumes():
    geometry = flat(); evap = np.zeros(geometry.land.shape); evap[:, :3] = 100.
    result = run(geometry, runoff_m3=.4, rain_m=.4, evaporation_m=evap)
    assert not result.depth_m.any()
    share = result.wet_time_fraction[0, 0]
    source = np.full(geometry.land.shape, .4)
    _, edges = oracle(geometry.split_flow, source, np.zeros(source.shape, dtype=bool))
    for name, expected in zip(('runoff_edge_a_m3', 'runoff_edge_b_m3'), edges):
        np.testing.assert_allclose(getattr(result.channel_flow, name), expected * (1. - share), atol=1e-14)
    assert result.runoff_m3 == pytest.approx(.4 * geometry.land.size * (1. - share))
    check(geometry, result, .4)


def test_spill_dry_tail_stops_at_receiving_water_during_sibling_fill():
    geometry = bowls(); source = np.zeros(geometry.land.shape); source[2, 5] = 40.
    result = run(geometry, runoff_m3=source)
    assert len(result.spills) == 1
    event = result.spills[0]
    assert event.receiving_start_head_m == 2.
    assert event.receiving_end_head_m == 5.
    assert event.transfer.volume_m3 == pytest.approx(12.)
    # Initially dry receiver is wet immediately after positive time starts.
    # The geometric snapshot at t=.4 must not extend the whole timed river.
    assert event.transfer.channel_at_start.receiver_kind == 'dry_pit'
    wet_receiver = geometry.elevation.ravel() == 2.
    edges = result.channel_flow.spill_edges
    assert not wet_receiver[edges[:, 0]].any()
    assert result.channel_flow.spill_edge_m3 == pytest.approx(np.full(len(edges), 12.))
    check(geometry, result, source)


@pytest.mark.parametrize('seed', range(35))
def test_random_join_split_shoreline_graph_is_conservative_and_subdivision_stable(seed):
    grid = Grid(13, 7, 100.); grid.cell_area_km2[:] = 1e-6
    rng = np.random.default_rng(seed + 6700)
    z = rng.integers(0, 9, (7, 13)).astype(float)
    land = rng.random(z.shape) > .12; z[~land] = -1.
    geometry = StorageGeometry(grid, z, land)
    initial = geometry.fill(np.where(land, rng.random(z.shape) * 10., 0.)).depth_m
    forcing = dict(runoff_m3=np.where(land, rng.random(z.shape) * 30., 0.),
                   rain_m=rng.random(z.shape) * 4., evaporation_m=rng.random(z.shape) * 7.,
                   seepage_m=rng.random(z.shape))
    recorded = run(geometry, initial, **forcing)
    plain = advance_coupled_storage(geometry, initial, **forcing, record_spills=True)
    for name in ('depth_m', 'wet_time_fraction'):
        np.testing.assert_array_equal(getattr(recorded, name), getattr(plain, name))
    for name in ('runoff_m3', 'ocean_m3', 'evaporation_m3', 'seepage_m3', 'events'):
        assert getattr(recorded, name) == getattr(plain, name)
    assert recorded.spills == plain.spills
    check(geometry, recorded, forcing['runoff_m3'])
    half = {key: value / 2 for key, value in forcing.items()}
    first = run(geometry, initial, **half)
    second = run(geometry, first.depth_m, **half)
    for name in ('runoff_edge_a_m3', 'runoff_edge_b_m3', 'captured_runoff_m3',
                 'ocean_runoff_m3', 'pool_runoff_m3'):
        np.testing.assert_allclose(getattr(recorded.channel_flow, name),
                                   getattr(first.channel_flow, name) + getattr(second.channel_flow, name),
                                   rtol=1e-10, atol=1e-8)
    def spill_totals(flow):
        return {tuple(edge): volume for edge, volume in zip(flow.spill_edges, flow.spill_edge_m3)}
    whole, left, right = [spill_totals(row.channel_flow) for row in (recorded, first, second)]
    for edge in set(whole) | set(left) | set(right):
        assert whole.get(edge, 0.) == pytest.approx(left.get(edge, 0.) + right.get(edge, 0.), rel=1e-10, abs=1e-8)


@pytest.mark.parametrize('field', ['runoff_edge_a_m3', 'captured_runoff_m3', 'pool_runoff_m3',
                                  'ocean_runoff_m3', 'spill_edge_m3'])
def test_independent_replay_rejects_corrupted_flow_without_replacing_water(field):
    geometry = bowls(); source = np.zeros(geometry.land.shape); source[2, 5] = 100.
    result = run(geometry, runoff_m3=source)
    bad = getattr(result.channel_flow, field).copy()
    bad.flat[0] += 1.
    corrupt = replace(result, channel_flow=replace(result.channel_flow, **{field: bad}))
    with pytest.raises(ValueError):
        validate_channel_flow(geometry, corrupt, source)
    validate_channel_flow(geometry, result, source)


@pytest.mark.parametrize('case', ['frozen', 'sealed'])
def test_frozen_and_legacy_sealed_source_exclusions_cannot_create_graph_water(case):
    from tests.test_production_storage_forcing import production
    from world.lake_forcing import prepare_hydrology_storage_cycle
    _, hyd, geometry = production(cold=case == 'frozen', sealed=case == 'sealed')
    if case == 'sealed':
        del hyd.sealed_runoff_schema  # Legacy checkpoint/source behavior is preserved.
    cycle = prepare_hydrology_storage_cycle(geometry, hyd)
    result = advance_coupled_storage(geometry, np.zeros(hyd.land.shape),
                                     **cycle.steps[0], record_channel_flow=True)
    assert result.runoff_m3 == result.ocean_m3 == result.final_storage_m3 == 0.
    assert not result.depth_m.any() and not result.channel_flow.captured_runoff_m3.any()
    check(geometry, result, cycle.steps[0]['runoff_m3'])
