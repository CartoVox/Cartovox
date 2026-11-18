"""Built-ground liquid is a conserved drain source, not infiltration or a void."""
from dataclasses import replace
from types import SimpleNamespace

import numpy as np
import pytest

from world.built_ground import URBAN_LOSS_FRACTION
from world.config import CONFIG
from world.hydrology import Hydrology
from world.hydrology_export import build_hydrology_graph
from world.lake_forcing import prepare_hydrology_storage_cycle
from world.lake_validation import check_lake_routing
from world.depression_storage import StorageGeometry
from world.sphere import Grid


def model(*, sealed=True, cold=False, seasons=False, hollow=False, glaciation=None, **settings):
    cfg = replace(CONFIG, **(dict(width=12, height=6, radius_km=20., erosion_passes=0,
                                 lake_evaporation_scale=0., lake_seepage_mm_yr=0.) | settings))
    grid = Grid(cfg.width, cfg.height, cfg.radius_km)
    z = np.tile(np.arange(12, dtype=float) * 20., (6, 1))
    z[:, 0] = -10.
    land = z > 0.
    if hollow:
        z[3, 5] = 5.
    mask = land.copy() if sealed is True else sealed
    climate = None
    if seasons:
        climate = SimpleNamespace(season_weights=np.array([.1, .2, .3, .4]), seasons={
            name: dict(precip_mm=np.full(z.shape, rain), temperature=np.full(z.shape, temp))
            for name, rain, temp in zip(cfg.seasons, (1000., 20., 40., 100.), (-20., 20., 20., 20.))})
    hyd = Hydrology(grid, cfg, z, land, np.full(z.shape, 1000.),
                    np.full(z.shape, -20. if cold else 15.), climate=climate, sealed=mask, glaciation=glaciation)
    return hyd.run()


def audit(hyd):
    fields = hyd.export_fields() | dict(land=hyd.land, elevation=hyd.elev)
    return check_lake_routing(fields, build_hydrology_graph(hyd), radius_km=hyd.cfg.radius_km)


def test_sealed_warm_land_routes_all_rain_to_ocean_without_infiltration():
    hyd = model()
    # A tenth is the urban loss (puddles that dry, leaking pipes).
    np.testing.assert_allclose(hyd.runoff_annual_mm[hyd.land], 1000. * (1. - URBAN_LOSS_FRACTION))
    np.testing.assert_allclose(hyd.sealed_urban_loss_mm_yr[hyd.land], 1000. * URBAN_LOSS_FRACTION)
    assert not hyd.substrate_permeability.any()
    assert not hyd.vegetation_interception[hyd.land].any()
    assert not hyd.groundwater_recharge_mm_yr.any()
    assert not hyd.groundwater_baseflow_mm_yr.any()
    budget = hyd.lake_routing['budget_m3yr']
    incoming = float((hyd.g.cell_area_km2 * hyd.land * 1e6).sum()) * (1. - URBAN_LOSS_FRACTION)
    assert budget['runoff'] == pytest.approx(incoming)
    account = hyd.lake_routing['sealed_runoff']
    assert account['runoff_m3yr'] + account['urban_loss_m3yr'] == pytest.approx(
        account['liquid_rain_and_snowmelt_m3yr'] + account['glacier_melt_m3yr'])
    assert budget['ocean_runoff'] == pytest.approx(incoming)
    assert budget['consumed'] == budget['unresolved'] == 0.
    assert not hyd.is_river.any() and not hyd.water.any()
    assert audit(hyd).status == 'pass'


def test_sealed_snow_stays_snow_and_thaw_drains_in_its_real_season():
    frozen = model(cold=True)
    assert not frozen.runoff_annual_mm.any()
    np.testing.assert_array_equal(frozen.snow_accumulation_mm_yr[frozen.land], 1000.)
    hyd = model(seasons=True)
    for index, expected in enumerate((0., 104., 12., 40.)):
        np.testing.assert_allclose(hyd.runoff_seasonal_mm[index, hyd.land],
                                   expected * (1. - URBAN_LOSS_FRACTION))
    cycle = prepare_hydrology_storage_cycle(StorageGeometry(hyd.g, hyd.elev, hyd.land), hyd)
    for index, step in enumerate(cycle.steps):
        np.testing.assert_allclose(step['runoff_m3'], hyd.runoff_seasonal_mm[index]
                                   * hyd.g.cell_area_km2 * 1000.)
    np.testing.assert_allclose(hyd.runoff_annual_mm + hyd.sealed_urban_loss_mm_yr
                               + hyd.snow_accumulation_mm_yr, np.where(hyd.land, 156., 0.))
    assert audit(hyd).status == 'pass'


def test_sealed_pit_stays_dry_and_passes_its_full_drain_budget_over_native_spill():
    hyd = model(hollow=True)
    assert not hyd.water.any() and not hyd.is_river.any()
    assert hyd.lake_routing['authored_dry_hollows'][0]['reason'] == 'sealed ground'
    assert any(row['kind'] == 'authored_dry' and row['outflow_m3yr'] > 0.
               for row in hyd.lake_routing['terminal_hollow_records'])
    b = hyd.lake_routing['budget_m3yr']
    assert b['ocean_runoff'] + b['ocean_spill'] == pytest.approx(b['runoff'])
    assert b['consumed'] == b['unresolved'] == 0.
    assert audit(hyd).status == 'pass'


def test_glacier_flux_is_recorded_once_and_finite_steps_close_without_duplicate_rain():
    from world.coupled_lake_storage import advance_coupled_storage
    glacier = SimpleNamespace(intensity=np.full((6, 12), .5))
    hyd = model(seasons=True, glaciation=glacier)
    expected = hyd.cfg.glacier_melt_mm_yr * .5 * .9
    np.testing.assert_allclose(hyd.sealed_glacier_melt_mm_yr[hyd.land], expected)
    np.testing.assert_allclose(hyd.runoff_annual_mm[hyd.land], (156. + expected) * (1. - URBAN_LOSS_FRACTION))
    geometry = StorageGeometry(hyd.g, hyd.elev, hyd.land)
    cycle = prepare_hydrology_storage_cycle(geometry, hyd, steps_per_season=3)
    depth = np.zeros(hyd.land.shape)
    accepted, direct, ocean, losses = 0., 0., 0., 0.
    for step in cycle.steps:
        result = advance_coupled_storage(geometry, depth, **step, record_channel_flow=True)
        assert result.relative_closure < 1e-10
        assert result.channel_flow.relative_closure < 1e-10
        accepted += result.runoff_m3
        direct += result.direct_rain_m3
        ocean += result.ocean_m3
        losses += result.evaporation_m3 + result.seepage_m3
        depth = result.depth_m
    incoming = float((hyd.runoff_annual_mm * hyd.g.cell_area_km2 * 1000.).sum())
    assert accepted == pytest.approx(incoming)
    assert direct == 0., 'dry draining land receives rain only through runoff'
    assert incoming == pytest.approx(ocean + losses + float((depth * geometry.areas.reshape(depth.shape)).sum()))
    assert audit(hyd).status == 'pass'


@pytest.mark.parametrize('fault', ['mask', 'schema', 'missing', 'empty', 'ocean', 'runoff', 'glacier', 'recharge',
                                   'river', 'lake', 'loss', 'missing_loss'])
def test_saved_sealed_group_rejects_incomplete_or_false_accounting(fault):
    from tests.test_scientific_validation import _valid_legacy_fields
    from world.scientific_validation import validate_archive_fields
    hyd = model()
    fields = _valid_legacy_fields(hyd.land.shape) | hyd.export_fields() | dict(land=hyd.land, elevation=hyd.elev)
    assert validate_archive_fields(fields)['passed']
    if fault == 'mask':
        fields['sealed_runoff_mask'] = fields['sealed_runoff_mask'].astype(np.uint8)
    elif fault == 'schema':
        fields['sealed_runoff_schema'] = np.asarray(2, dtype=np.int16)
    elif fault == 'missing':
        del fields['sealed_glacier_melt_mm_yr']
    elif fault == 'missing_loss':
        del fields['sealed_urban_loss_mm_yr']
    elif fault == 'empty':
        fields['sealed_runoff_mask'][:] = False
    elif fault == 'ocean':
        fields['sealed_runoff_mask'][0, 0] = True
    else:
        key = {'runoff': 'runoff_annual_mm', 'glacier': 'sealed_glacier_melt_mm_yr',
               'recharge': 'groundwater_recharge_mm_yr', 'river': 'is_river', 'lake': 'lake',
               'loss': 'sealed_urban_loss_mm_yr'}[fault]
        fields[key][2, 3] += 1 if fields[key].dtype.kind != 'b' else True
    assert not validate_archive_fields(fields)['passed']


def test_checkpoint_cut_keeps_new_marker_and_glacier_ledger_without_creating_legacy_marker():
    import pickle
    from world.stage_checkpoint import _cut
    for current in (True, False):
        hyd = model()
        if not current:
            del hyd.sealed_runoff_schema
            del hyd.sealed_glacier_melt_mm_yr
        kept, dropped = _cut(hyd, set())
        assert 'sealed_runoff_schema' not in dropped
        reopened = pickle.loads(pickle.dumps(kept))
        assert ('sealed_runoff_schema' in reopened) == current
        if current:
            np.testing.assert_array_equal(reopened['sealed_glacier_melt_mm_yr'], hyd.sealed_glacier_melt_mm_yr)


@pytest.mark.parametrize('marker', [True, False, 1., 0, 2, '1'])
def test_runtime_bridge_rejects_noninteger_or_unsupported_sealed_schema(marker):
    hyd = model()
    hyd.sealed_runoff_schema = marker
    with pytest.raises(ValueError, match='Unsupported sealed runoff model'):
        prepare_hydrology_storage_cycle(StorageGeometry(hyd.g, hyd.elev, hyd.land), hyd)


@pytest.mark.parametrize('missing', ['surface_liquid_schema', 'groundwater_flux_schema', 'groundwater_model_version', 'snow_model_version'])
def test_saved_sealed_account_requires_source_model_companions(missing):
    from tests.test_scientific_validation import _valid_legacy_fields
    from world.scientific_validation import validate_archive_fields
    hyd = model()
    fields = _valid_legacy_fields(hyd.land.shape) | hyd.export_fields() | dict(land=hyd.land, elevation=hyd.elev)
    del fields[missing]
    report = validate_archive_fields(fields)
    assert not report['passed']
    assert any(check['id'] == 'sealed.runoff_group' and check['status'] == 'error' for check in report['checks'])


def test_finite_storage_accounts_drain_forcing_but_does_not_replay_authored_dry_hollows():
    from tests.test_production_storage_forcing import production
    from world.coupled_lake_storage import advance_coupled_storage
    _, hyd, geometry = production(sealed=True)
    assert not hyd.water.any(), 'annual authored sealed hollows stay dry'
    cycle = prepare_hydrology_storage_cycle(geometry, hyd)
    result = advance_coupled_storage(geometry, np.zeros(hyd.land.shape),
                                     **cycle.steps[0], record_channel_flow=True)
    assert result.depth_m[3, 5] > 0., 'finite reference still simulates physical storage in the sealed hollow'
    assert result.relative_closure < 1e-10 and result.channel_flow.relative_closure < 1e-10


def test_sealed_world_with_no_ocean_outlet_reports_unresolved_water_instead_of_deleting_it():
    cfg = replace(CONFIG, width=12, height=6, radius_km=20., erosion_passes=0,
                  lake_evaporation_scale=0., lake_seepage_mm_yr=0.)
    grid = Grid(12, 6, 20.)
    z = np.full((6, 12), 100.)
    land = np.ones(z.shape, dtype=bool)
    hyd = Hydrology(grid, cfg, z, land, np.full(z.shape, 1000.), np.full(z.shape, 15.), sealed=land).run()
    budget = hyd.lake_routing['budget_m3yr']
    assert budget['unresolved'] == pytest.approx(budget['runoff'])
    assert budget['runoff'] > 0. and budget['ocean_spill'] == budget['ocean_runoff'] == budget['consumed'] == 0.
    assert not hyd.water.any() and not hyd.is_river.any()
    assert audit(hyd).status == 'pass'


def test_conditional_schema_and_no_legacy_exclusion_for_unmarked_objects():
    plain = model(sealed=None)
    empty = model(sealed=np.zeros((6, 12), dtype=bool))
    for key, values in plain.export_fields().items():
        np.testing.assert_array_equal(values, empty.export_fields()[key], err_msg=key)
    assert 'sealed_runoff_schema' not in plain.export_fields()
    hyd = model()
    fields = hyd.export_fields()
    assert int(fields['sealed_runoff_schema']) == 1
    np.testing.assert_array_equal(fields['sealed_runoff_mask'], hyd.land)
    np.testing.assert_array_equal(fields['hydrology_runoff_source'], hyd.land)
    geometry = StorageGeometry(hyd.g, hyd.elev, hyd.land)
    current = prepare_hydrology_storage_cycle(geometry, hyd)
    assert current.steps[0]['runoff_m3'].any()
    # No backward compatibility before 1.0: an object without the marker is
    # not given the old source exclusion; built ground drains either way.
    del hyd.sealed_runoff_schema
    unmarked = prepare_hydrology_storage_cycle(geometry, hyd)
    np.testing.assert_array_equal(current.steps[0]['runoff_m3'], unmarked.steps[0]['runoff_m3'])
    np.testing.assert_array_equal(hyd.export_fields()['hydrology_runoff_source'], hyd.land)


def lakeshore_town(town):
    """A spilling bowl lake; ``town`` picks built cells from the plain lake."""
    cfg = replace(CONFIG, width=24, height=12, radius_km=200., erosion_passes=0,
                  lake_evaporation_scale=0., lake_seepage_mm_yr=0.)
    grid = Grid(cfg.width, cfg.height, cfg.radius_km)
    yy, xx = np.mgrid[0:12, 0:24]
    z = np.minimum(20. + 30. * np.hypot(yy - 6, xx - 12), 200.) + xx * .5
    z[:, 0] = -10.
    z[6, 1:8] = 150. - (8 - np.arange(1, 8)) * 10.
    land = z > 0

    def run(mask):
        return Hydrology(grid, cfg, z.copy(), land, np.full(z.shape, 1600.),
                         np.full(z.shape, 15.), sealed=mask).run()
    plain = run(None)
    return plain, run(town(plain.lake))


def test_a_town_on_a_lakeshore_keeps_the_lake_and_the_covered_cells_are_lake():
    from tests.test_scientific_validation import _valid_legacy_fields
    from world.scientific_validation import validate_archive_fields

    def edge(lake):
        row, col = np.argwhere(lake)[np.argmax(np.argwhere(lake)[:, 1])]
        mask = np.zeros(lake.shape, dtype=bool)
        mask[row, col:col + 2] = True   # one lake cell and its dry neighbour
        return mask
    plain, town = lakeshore_town(edge)
    assert plain.lake.sum() > 40
    np.testing.assert_array_equal(town.lake, plain.lake)
    assert town.lake_routing['authored_dry_hollows'] == []
    assert town.sealed.sum() == 1 and not (town.sealed & town.water).any()
    fields = town.export_fields()
    assert fields['sealed_runoff_mask'].sum() == 1
    covered = edge(plain.lake) & town.lake
    np.testing.assert_allclose(town.runoff_annual_mm[covered],
                               town.soil_water.annual_surplus_mm[covered], atol=1.)
    archive = _valid_legacy_fields(town.land.shape) | fields | dict(land=town.land, elevation=town.elev)
    assert validate_archive_fields(archive)['passed']
    assert audit(town).status == 'pass'


def test_a_town_built_over_most_of_a_hollow_keeps_it_dry():
    plain, town = lakeshore_town(lambda lake: np.roll(lake, 1, axis=1) | lake)
    paved = np.roll(plain.lake, 1, axis=1) | plain.lake
    assert plain.lake.any() and not town.water[paved].any()
    assert town.water[~paved].any()  # runoff impounds on the natural side
    (hollow,) = [row for row in town.lake_routing["terminal_hollow_records"]
                 if row["kind"] == "authored_dry"]
    assert hollow["outflow_m3yr"] == pytest.approx(hollow["inflow_m3yr"])
    assert hollow["outflow_m3yr"] > 0 and town.lake_routing["budget_m3yr"]["unresolved"] == 0
    assert town.lake_routing['authored_dry_hollows'][0]['reason'] == 'sealed ground'
    assert audit(town).status == 'pass'


def test_storm_outfall_at_a_neighbouring_pit_conserves_the_finite_pulse():
    cfg = replace(CONFIG, width=12, height=8, radius_km=20., erosion_passes=0,
                  lake_evaporation_scale=0., lake_seepage_mm_yr=0.)
    grid = Grid(cfg.width, cfg.height, cfg.radius_km)
    z = np.full((8, 12), 30.)
    z[:, 0] = -2.
    z[4, 5], z[4, 4] = 5., 10.
    land = z > 0.
    paved = np.zeros_like(land)
    paved[4, 5] = True
    geometry = StorageGeometry(grid, z, land, sealed=paved)
    source = np.zeros_like(z)
    area = grid.cell_area_km2[4, 5] * 1e6
    source[4, 5] = 20. * area
    pulse = geometry.fill(source, record_spills=True)
    assert pulse.retained_m3 == pytest.approx(source.sum())
    assert pulse.ocean_m3 == 0.
    assert pulse.depth_m[4, 5] == pytest.approx(5.)
    assert pulse.depth_m[4, 4] == pytest.approx(15.)
    (spill,) = pulse.spills
    assert spill.volume_m3 == pytest.approx(15. * area)
    assert spill.path.cells == (4 * grid.w + 5, 4 * grid.w + 4)
    hyd = Hydrology(grid, cfg, z, land, np.full_like(z, 600.), np.full_like(z, 12.),
                    sealed=paved).run()
    assert audit(hyd).status == "pass"


@pytest.mark.parametrize(("width", "pit"), [(12, 4 * 12 + 6), (12, 4 * 12), (13, 0)])
def test_paving_enclosing_a_natural_basin_cannot_be_its_ocean_outlet(width, pit):
    from world.surface_topology import neighbours
    grid = Grid(width, 8, 20.)
    land = np.ones((grid.h, grid.w), dtype=bool)
    land[7, 3] = False
    z = np.where(land, 20., -10.)
    z.flat[pit] = 2.
    paved = np.zeros_like(land)
    paved.flat[np.unique(neighbours(grid)[:, pit])] = True
    paved.flat[pit] = False
    geometry = StorageGeometry(grid, z, land, sealed=paved)
    source = np.zeros_like(z)
    source.flat[pit] = 3. * grid.cell_area_km2.flat[pit] * 1e6
    pulse = geometry.fill(source, record_spills=True)
    assert pulse.ocean_m3 == 0. and pulse.retained_m3 == pytest.approx(source.sum())
    assert pulse.depth_m.flat[pit] == pytest.approx(3.)
    assert np.count_nonzero(pulse.depth_m) == 1 and not pulse.spills
