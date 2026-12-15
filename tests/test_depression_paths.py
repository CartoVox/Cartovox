"""Physical overflow paths, persistent water and independent transfer checks."""
from dataclasses import replace

import numpy as np
import pytest

from world.depression_paths import validate_spill_transfer
from world.depression_storage import StorageGeometry
from world.lake_storage import advance_storage, spin_up_storage
from world.sphere import Grid


def nested():
    grid = Grid(16, 8, 100.); grid.cell_area_km2[:] = 1e-6
    z = np.full((8, 16), -10.); land = np.zeros(z.shape, bool)
    land[1:7, 3:13] = True; z[land] = 9.
    z[3:5, 5:7] = 1.; z[3:5, 9:11] = 2.; z[3:5, 7:9] = 5.
    return StorageGeometry(grid, z, land)


def downstream():
    grid = Grid(24, 10, 100.); grid.cell_area_km2[:] = 1e-6
    z = np.full((10, 24), -10.); land = np.zeros(z.shape, bool)
    land[1:9, 2:22] = True; z[land] = 20.
    z[4, 6:22] = [4, 4, 8, 7, 6, 5, 1, 1, 5, 4, 3, 2, 1, 0, 0, 0]
    return StorageGeometry(grid, z, land)


def pulse(geometry, volume, cell=(3, 5), **kwargs):
    source = np.zeros(geometry.land.shape); source[cell] = volume
    return geometry.fill(source, **kwargs)


def test_spill_water_crosses_real_crest_and_descends_into_next_lake():
    geometry = downstream()
    result = pulse(geometry, 12., (4, 6), record_spills=True)
    assert len(result.spills) == 1
    event = result.spills[0]; path = event.path
    assert event.volume_m3 == 4. and event.source_storage_m3 == 8.
    assert path.head_m == 8.
    assert path.terminal == 4*24+12
    assert path.cells == tuple(range(4*24+7, 4*24+13))
    assert path.crest_end == 1
    validate_spill_transfer(geometry, event)
    # The apparent uphill first edge is through the full lake surface, not a
    # dry-ground river. Everything after the crest is actual descending land.
    heights = geometry.elevation.ravel()[list(path.cells)]
    np.testing.assert_array_equal(heights, [4., 8., 7., 6., 5., 1.])
    assert result.ocean_m3 == 0. and result.retained_m3 == 12.


def test_existing_merged_lake_does_not_generate_fictional_internal_transfers():
    geometry = nested(); initial = pulse(geometry, 60.)
    unchanged = pulse(geometry, 0., initial_depth_m=initial.depth_m, record_spills=True)
    np.testing.assert_allclose(unchanged.depth_m, initial.depth_m, atol=1e-12)
    assert unchanged.spills == () and unchanged.ocean_m3 == 0.
    overflow = pulse(geometry, 20., initial_depth_m=initial.depth_m, record_spills=True)
    assert overflow.initial_storage_m3 == pytest.approx(60.)
    assert overflow.retained_m3 == pytest.approx(76.)
    assert overflow.ocean_m3 == pytest.approx(4.)
    assert len(overflow.spills) == 1
    event = overflow.spills[0]
    assert event.volume_m3 == pytest.approx(4.)
    assert geometry.hierarchy.nodes[event.path.source_pool-1].children
    validate_spill_transfer(geometry, event)


def test_loss_only_time_step_does_not_claim_stored_water_as_river_flow():
    geometry = nested(); initial = pulse(geometry, 60.)
    step = advance_storage(geometry, initial.depth_m, runoff_m3=0., rain_m=0.,
                           evaporation_m=1., seepage_m=.5, record_spills=True)
    assert step.spills == () and step.ocean_m3 == pytest.approx(0., abs=1e-12)
    assert step.final_storage_m3 == pytest.approx(42.)
    assert step.relative_closure < 1e-12


def test_unrecorded_spills_are_distinct_from_recorded_absence():
    geometry = nested()
    assert pulse(geometry, 0.).spills is None
    assert pulse(geometry, 0., record_spills=True).spills == ()
    assert pulse(geometry, 100.).spills is None
    traced = pulse(geometry, 100., record_spills=True)
    assert traced.spills and traced.ocean_m3 == 24.


@pytest.mark.parametrize('bad', ['uneven', 'overfull', 'outside', 'negative', 'nan', 'shape'])
def test_initial_water_must_be_a_supported_physical_state(bad):
    geometry = nested(); depth = pulse(geometry, 12.).depth_m.copy()
    if bad == 'uneven': depth[3, 5] += .5
    elif bad == 'overfull': depth[depth > 0] += 100.
    elif bad == 'outside': depth[0, 0] = 1.
    elif bad == 'negative': depth[3, 5] = -1.
    elif bad == 'nan': depth[3, 5] = np.nan
    else: depth = depth[:-1]
    with pytest.raises(ValueError, match='Initial standing water'):
        pulse(geometry, 0., initial_depth_m=depth)


@pytest.mark.parametrize('bad', ['head', 'volume', 'storage', 'jump', 'crest', 'terminal'])
def test_independent_transfer_check_rejects_corrupt_evidence(bad):
    geometry = downstream(); event = pulse(geometry, 12., (4, 6), record_spills=True).spills[0]
    path = event.path
    if bad == 'head': path = replace(path, head_m=path.head_m+1.)
    elif bad == 'volume': event = replace(event, volume_m3=float('nan'))
    elif bad == 'storage': event = replace(event, source_storage_m3=0.)
    elif bad == 'jump': path = replace(path, cells=path.cells[:2]+path.cells[3:])
    elif bad == 'crest': path = replace(path, crest_end=0)
    else: path = replace(path, terminal=path.cells[-2], cells=path.cells[:-1])
    with pytest.raises(ValueError):
        validate_spill_transfer(geometry, replace(event, path=path))


@pytest.mark.parametrize('width', [12, 13])
@pytest.mark.parametrize('seed', range(100))
def test_initial_water_plus_new_input_has_geographic_spills_and_closes_budget(width, seed):
    grid = Grid(width, 7, 100.); rng = np.random.default_rng(seed)
    z = rng.integers(0, 12, (7, width)).astype(float)
    land = rng.random(z.shape) > .1; z[~land] = -1.
    geometry = StorageGeometry(grid, z, land); area = grid.cell_area_km2*1e6
    initial = geometry.fill(np.where(land, rng.random(z.shape)*area*2., 0.))
    source = np.where(land, rng.random(z.shape)*area*3., 0.)
    result = geometry.fill(source, initial_depth_m=initial.depth_m, record_spills=True)
    quiet = geometry.fill(source, initial_depth_m=initial.depth_m)
    np.testing.assert_array_equal(result.depth_m, quiet.depth_m)
    assert result.ocean_m3 == quiet.ocean_m3
    for event in result.spills:
        validate_spill_transfer(geometry, event)
    # Independent sequential replay of both branches. A D8 winner no longer
    # describes the entire catchment when hillslope water divides.
    delivered = source.ravel().copy()
    flow = geometry.split_flow
    for cell in flow.order:
        for receivers, fractions in ((flow.receiver_a, flow.fraction_a),
                                     (flow.receiver_b, flow.fraction_b)):
            if fractions.ravel()[cell] > 0:
                delivered[receivers.ravel()[cell]] += delivered[cell]*fractions.ravel()[cell]
    direct_ocean = float(delivered[~land.ravel()].sum())
    spill_ocean = sum(event.volume_m3 for event in result.spills
                      if not land.ravel()[event.path.terminal])
    assert direct_ocean+spill_ocean == pytest.approx(result.ocean_m3, rel=1e-12)
    measured = float((result.depth_m*area).sum())
    initial_measured = float((initial.depth_m*area).sum())
    assert measured+result.ocean_m3 == pytest.approx(initial_measured+source.sum(), rel=1e-12)
    assert measured == pytest.approx(result.retained_m3, rel=1e-12, abs=1e-6)
    unchanged = geometry.fill(np.zeros(z.shape), initial_depth_m=result.depth_m, record_spills=True)
    np.testing.assert_allclose(unchanged.depth_m, result.depth_m, rtol=1e-12, atol=1e-10)
    assert unchanged.spills == () and unchanged.ocean_m3 == 0.


def test_recording_final_cycle_spills_does_not_change_seasonal_water_state():
    geometry = nested()
    source = np.zeros(geometry.land.shape); source[3, 5] = 100.
    forcing = dict(runoff_m3=source, rain_m=1., evaporation_m=.5, seepage_m=.1)
    traced = spin_up_storage(geometry, [forcing], max_cycles=3, record_spills=True)
    quiet = spin_up_storage(geometry, [forcing], max_cycles=3)
    np.testing.assert_array_equal(traced.depth_m, quiet.depth_m)
    assert (traced.cycles, traced.converged) == (quiet.cycles, quiet.converged)
    for step in traced.steps:
        assert step.spills is not None
        for event in step.spills:
            validate_spill_transfer(geometry, event)
    assert quiet.steps[0].spills is None


def test_finite_cells_cannot_overflow_the_global_water_budget():
    geometry = nested()
    with pytest.raises(ValueError, match='Total surface-water input must be finite'):
        geometry.fill(np.full(geometry.land.shape, 1e308))
    grid = Grid(6, 3, 100.)
    terminal = StorageGeometry(grid, np.zeros((3, 6)), np.ones((3, 6), bool))
    with pytest.raises(ValueError, match='Initial standing water exceeds finite storage volume'):
        terminal.fill(np.zeros((3, 6)), initial_depth_m=np.full((3, 6), 1e308))


def test_flat_plateau_overflow_enters_reached_hollow_not_farther_component_contact():
    """LK-B1 regression: Bratsk-like flat plateau bordering an already-merged
    hollow and a farther downstream outlet (both in external component 0)."""
    grid = Grid(16, 12, 100.); grid.cell_area_km2[:] = 1e-6
    z = np.full((12, 16), -10.); land = np.zeros(z.shape, bool)
    land[1:11, 2:14] = True; z[land] = 600.
    # Northern outlet to sea (row 1..2, col 6) -> downstream lake (3, 6) at 230 m
    z[1, 6] = 290.; z[2, 6] = 291.; z[3, 6] = 230.
    # Sill at 431.00 m connecting upper hollow (5, 7) to downstream lake (3, 6)
    z[4, 6] = 431.0; z[4, 7] = 431.0
    # Upper hollow (3 cells at 389 m), spills at 431.00 m into downstream lake
    z[5, 7] = 389.; z[5, 8] = 389.; z[6, 7] = 389.
    # Flat reservoir plateau at 431.05 m touching BOTH (4, 6) [smaller flat idx!]
    # and the upper hollow (5, 8)/(6, 7), leading south to the lower hollow (9, 8)
    for cell in ((5, 6), (6, 8), (7, 8), (8, 8)):
        z[cell] = 431.05
    z[9, 8] = 389.  # lower hollow fed by upstream river
    geometry = StorageGeometry(grid, z, land)
    # Pour water ONLY into the lower hollow (9, 8): enough to fill (9, 8)
    # (capacity 42.05) and fill part of the upper hollow (5, 7)/(5, 8)/(6, 7).
    result = pulse(geometry, 100., (9, 8), record_spills=True)
    # Upper hollow MUST receive the overflow and fill (previously skipped straight
    # to (4, 6) -> downstream lake (3, 6), leaving upper hollow completely dry).
    assert result.depth_m[5, 7] > 15.
    assert result.depth_m[5, 8] > 15.
    assert result.depth_m[6, 7] > 15.
    assert result.depth_m[3, 6] == 0.
    for event in result.spills:
        validate_spill_transfer(geometry, event)


def test_plateau_overflow_into_parent_pool_reaches_nearer_child_hollow():
    """Overflow into an already-merged parent pool must enter the child hollow
    it reaches first, even when another child has a smaller flat cell index."""
    grid = Grid(16, 12, 100.); grid.cell_area_km2[:] = 1e-6
    z = np.full((12, 16), -10.); land = np.zeros(z.shape, bool)
    land[1:11, 2:14] = True; z[land] = 100.
    # Parent pool: two children at z=10 joined at z=20, rim above 40 everywhere.
    z[3, 6] = 10.   # north child (smaller flat cell index)
    z[4, 6] = 20.   # internal saddle joining the two children
    z[5, 6] = 10.   # south child (larger flat cell index)
    # Flat saddle plateau at z=30 touching north child at (3, 7) and south child
    # at (5, 7), extending south to an upper hollow at (8, 7).
    for r in (3, 4, 5, 6, 7):
        z[r, 7] = 30.
    z[8, 7] = 15.   # upper hollow (capacity 15 m3)
    geometry = StorageGeometry(grid, z, land)
    result = pulse(geometry, 20., (8, 7), record_spills=True)
    # 5 m3 overflow from (8, 7) must land in the south child (5, 6), NOT north (3, 6).
    assert result.depth_m[5, 6] == pytest.approx(5.)
    assert result.depth_m[3, 6] == 0.
    for event in result.spills:
        validate_spill_transfer(geometry, event)
