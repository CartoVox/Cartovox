"""Mass conservation, seasonal initialization, accumulation and production snow."""
from dataclasses import replace
from types import SimpleNamespace
import numpy as np
import pytest

from world.snow_cycle import advance_snow, minimum_snow_cycle
from world.hydrology import Hydrology
from world.config import CONFIG
from world.sphere import Grid


def closure(result, snowfall):
    supply = result.initial_storage_mm + np.sum(snowfall, axis=0)
    np.testing.assert_allclose(supply, result.final_storage_mm + result.melt_mm.sum(axis=0),
                               atol=1e-8, rtol=1e-12)


def test_large_winter_snow_survives_until_its_real_thaw():
    snow, capacity = np.array([30000., 0.]), np.array([0., 40000.])
    result = minimum_snow_cycle(snow, capacity)
    assert result.initial_storage_mm == result.final_storage_mm == 0.
    np.testing.assert_array_equal(result.melt_mm, [0., 30000.])
    assert result.accumulation_mm_year == 0.
    closure(result, snow)


@pytest.mark.parametrize('offset', range(4))
def test_repeating_storage_depends_on_actual_order_and_wraps_the_year(offset):
    snow = np.roll([0., 0., 800., 0.], offset)
    capacity = np.roll([500., 500., 0., 0.], offset)
    result = minimum_snow_cycle(snow, capacity)
    assert result.final_storage_mm == result.initial_storage_mm
    assert result.melt_mm.sum() == 800.
    assert result.accumulation_mm_year == 0.
    closure(result, snow)
    replay = advance_snow(snow, capacity, result.final_storage_mm)
    np.testing.assert_array_equal(replay.final_storage_mm, result.final_storage_mm)
    np.testing.assert_array_equal(replay.melt_mm, result.melt_mm)


def test_positive_surplus_is_retained_instead_of_claiming_annual_equilibrium():
    snow, capacity = np.array([0., 6000.]), np.array([5000., 0.])
    result = minimum_snow_cycle(snow, capacity)
    assert result.initial_storage_mm == 5000.
    assert result.final_storage_mm == 6000.
    assert result.accumulation_mm_year == 1000.
    np.testing.assert_array_equal(result.melt_mm, capacity)
    closure(result, snow)
    state = result.final_storage_mm
    for _ in range(10):
        replay = advance_snow(snow, capacity, state)
        assert replay.final_storage_mm == state + 1000.
        np.testing.assert_array_equal(replay.melt_mm, capacity)
        state = replay.final_storage_mm


def test_balanced_cycle_uses_the_least_repeating_store():
    result = minimum_snow_cycle([0., 800.], [800., 0.])
    assert result.initial_storage_mm == result.final_storage_mm == 800.
    assert result.accumulation_mm_year == 0.
    assert advance_snow([0., 800.], [800., 0.], 0.).final_storage_mm == 800.


def test_named_snow_reference_keeps_all_three_distinct_climates():
    from world.reference_worlds import seasonal_snow
    f = seasonal_snow(9, 3).fields
    snow = np.stack([f['winter_snowfall_mm'], f['spring_snowfall_mm']])
    capacity = np.stack([f['winter_melt_capacity_mm'], f['spring_melt_capacity_mm']])
    result = minimum_snow_cycle(snow, capacity)
    np.testing.assert_array_equal(result.initial_storage_mm[0], [0., 5000., 0.] * 3)
    np.testing.assert_array_equal(result.final_storage_mm[0], [0., 6000., 50000.] * 3)
    np.testing.assert_array_equal(result.accumulation_mm_year[0], [0., 1000., 50000.] * 3)
    closure(result, snow)


@pytest.mark.parametrize('seed', range(20))
def test_limiting_melt_matches_independent_uncapped_twenty_year_spinup(seed):
    rng = np.random.default_rng(seed + 37000)
    snow = rng.uniform(0, 80000, (4, 3, 5))
    capacity = rng.uniform(0, 80000, snow.shape)
    result = minimum_snow_cycle(snow, capacity)
    state = np.zeros(snow.shape[1:]); observed = np.empty_like(snow)
    for _ in range(20):
        for index in range(4):
            state = state + snow[index]
            observed[index] = np.minimum(state, capacity[index])
            state = state - observed[index]
    np.testing.assert_allclose(result.melt_mm, observed, rtol=1e-12, atol=1e-8)
    repeating = (snow - capacity).sum(axis=0) <= 0.
    np.testing.assert_allclose(result.final_storage_mm[repeating], state[repeating],
                               rtol=1e-12, atol=1e-8)


def test_new_storage_contract_rejects_missing_or_contradictory_model2_fields():
    from world.scientific_validation import validate_archive_fields
    shape = (3, 5)
    fields = dict(elevation=np.zeros(shape), land=np.ones(shape, bool),
                  snow_model_version=np.array(2, np.int16), snowpack_mm=np.full(shape, 51000.),
                  snowpack_initial_mm=np.full(shape, 1000.), snow_accumulation_mm_yr=np.full(shape, 50000.))
    checks = lambda: {c['id']: c for c in validate_archive_fields(fields)['checks']}
    assert checks()['snow.storage_change']['status'] == 'pass'
    fields['snowpack_mm'][0, 0] += 10
    assert checks()['snow.storage_change']['status'] == 'error'
    del fields['snow_accumulation_mm_yr']
    assert checks()['snow.required_fields']['status'] == 'error'
    fields['snow_model_version'] = np.array(1, np.int16)
    assert 'snow.required_fields' not in checks()


def test_new_version_is_a_scalar_and_arrays_are_checkpoint_owned():
    from world.field_schema import storage_contract
    from world.stage_checkpoint import _cut, _restore_stage, TERRAIN_READ
    assert storage_contract('snow_model_version', (3, 5)) == {
        'shape': (), 'units': 'version', 'kind': 'integer'}
    hyd = Hydrology.__new__(Hydrology)
    hyd.snow_model_version = 2
    hyd.snowpack_initial_mm = np.full((3, 5), 1000.)
    hyd.snow_accumulation_mm_yr = np.full((3, 5), 50000.)
    assert {'snowpack_initial_mm', 'snow_accumulation_mm_yr'} <= TERRAIN_READ['Hydrology']
    state, dropped = _cut(hyd, set(), reads=TERRAIN_READ)
    restored = _restore_stage(Hydrology, dropped)
    restored.__dict__.update(state)
    assert restored.snow_model_version == 2
    np.testing.assert_array_equal(restored.snowpack_initial_mm, hyd.snowpack_initial_mm)
    np.testing.assert_array_equal(restored.snow_accumulation_mm_yr, hyd.snow_accumulation_mm_yr)
    assert getattr(Hydrology.__new__(Hydrology), 'snow_model_version', 1) == 1


def test_cold_and_zero_melt_stores_do_not_discard_accumulation_at_twenty_metres():
    initial = np.array([20000., 100000.])
    result = advance_snow([[50000., 0.]], [[0., 0.]], initial)
    np.testing.assert_array_equal(result.final_storage_mm, [70000., 100000.])
    closure(result, [[50000., 0.]])
    cycle = minimum_snow_cycle([[50000., 0.]], [[0., 0.]])
    np.testing.assert_array_equal(cycle.initial_storage_mm, [0., 0.])
    np.testing.assert_array_equal(cycle.accumulation_mm_year, [50000., 0.])


@pytest.mark.parametrize('seed', range(80))
def test_random_mixed_annual_climates_close_and_replay_their_limiting_melt(seed):
    rng = np.random.default_rng(seed + 91000)
    snow = rng.uniform(0, 80000, (4, 3, 5))
    capacity = rng.uniform(0, 80000, snow.shape)
    result = minimum_snow_cycle(snow, capacity)
    closure(result, snow)
    expected = np.maximum((snow - capacity).sum(axis=0), 0.)
    np.testing.assert_allclose(result.accumulation_mm_year, expected, rtol=1e-12, atol=1e-8)
    np.testing.assert_allclose(result.final_storage_mm - result.initial_storage_mm,
                               expected, rtol=1e-12, atol=1e-8)
    replay = advance_snow(snow, capacity, result.final_storage_mm)
    closure(replay, snow)
    np.testing.assert_allclose(replay.melt_mm, result.melt_mm, rtol=1e-12, atol=1e-8)
    np.testing.assert_allclose(replay.final_storage_mm, result.final_storage_mm + expected,
                               rtol=1e-12, atol=1e-8)


def test_inputs_and_outputs_are_owned_and_immutable():
    snow, capacity = np.array([[10., 20.], [50., 1.]]), np.array([[30., 0.], [0., 30.]])
    originals = (snow.copy(), capacity.copy())
    result = minimum_snow_cycle(snow, capacity)
    for got, old in zip((snow, capacity), originals):
        np.testing.assert_array_equal(got, old)
    final = result.final_storage_mm.copy()
    snow[:] = 0; capacity[:] = 100
    np.testing.assert_array_equal(result.final_storage_mm, final)
    for array in (result.initial_storage_mm, result.final_storage_mm,
                  result.melt_mm, result.accumulation_mm_year):
        assert not array.flags.writeable


@pytest.mark.parametrize('snow,capacity,initial', [
    ([], [], 0.), ([-1.], [0.], 0.), ([np.inf], [0.], 0.),
    ([1.], [np.nan], 0.), ([1.], [-1.], 0.), ([1.], [[1.]], 0.),
    ([1.], [1.], -1.), ([1.], [1.], np.nan),
    ([[1., 2.]], [[0., 0.]], [0.]), ([1e308, 1e308], [0., 0.], 0.),
])
def test_invalid_snow_and_nonfinite_states_are_rejected(snow, capacity, initial):
    with pytest.raises(ValueError):
        advance_snow(snow, capacity, initial)


def production(precip_rates, temperatures, weights):
    shape = (3, 5)
    land = np.ones(shape, bool); land[:, 0] = False
    cfg = replace(CONFIG, vegetation_interception_max=0., runoff_infiltration_scale=0.,
                  glacier_melt_mm_yr=0.)
    climate = SimpleNamespace(
        seasons={str(i): dict(precip_mm=np.full(shape, p), temperature=np.full(shape, t))
                 for i, (p, t) in enumerate(zip(precip_rates, temperatures))},
        season_weights=weights)
    hyd = Hydrology(Grid(5, 3, 100), cfg, np.where(land, 100., -100.), land,
                    np.full(shape, sum(p*w for p, w in zip(precip_rates, weights))),
                    np.full(shape, sum(t*w for t, w in zip(temperatures, weights))), climate=climate)
    hyd._substrate_permeability = lambda: np.zeros(shape)
    hyd._seasonal_runoff()
    return hyd


def test_production_large_winter_melt_and_archive_storage_are_consistent():
    hyd = production([60000., 0.], [-10., 50.], [.5, .5])
    melt = hyd.snowmelt_fraction * hyd.runoff_annual_mm
    np.testing.assert_allclose(melt[hyd.land], 30000.)
    assert hyd.snow_model_version == 2
    assert not hyd.snowpack_mm.any() and not hyd.snow_accumulation_mm_yr.any()
    assert not hyd.runoff_seasonal_mm[:, ~hyd.land].any()


def test_production_cold_snow_has_a_real_annual_gain_and_no_fake_runoff():
    hyd = production([50000.], [-10.], [1.])
    np.testing.assert_array_equal(hyd.snowpack_mm[hyd.land], 50000.)
    np.testing.assert_array_equal(hyd.snow_accumulation_mm_yr[hyd.land], 50000.)
    assert not hyd.snowpack_initial_mm.any()
    assert not hyd.runoff_annual_mm.any()
    assert not hyd.snowpack_mm[~hyd.land].any()


def test_inspector_and_dossier_keep_storage_and_annual_gain_distinct(tmp_path):
    from professionalization_world import build_professionalization_world
    from world.cell_inspector import inspect_world_cell
    from world.gazetteer import _climate_sections
    world = build_professionalization_world(tmp_path)
    path = world / 'world_data.npz'
    with np.load(path) as archive: fields = dict(archive)
    shape = fields['land'].shape
    fields.update(snow_model_version=np.array(2, np.int16),
                  snowpack_mm=np.full(shape, 51000., np.float32),
                  snowpack_initial_mm=np.full(shape, 1000., np.float32),
                  snow_accumulation_mm_yr=np.full(shape, 50000., np.float32))
    np.savez_compressed(path, **fields)
    cell = inspect_world_cell(str(world), -3.75, -116.25)
    snow = cell['hydrology']
    assert snow['snowpack_mm'] == 51000.
    assert snow['snowpack_initial_mm'] == 1000.
    assert snow['snow_accumulation_mm_yr'] == 50000.
    sections = _climate_sections(SimpleNamespace(still_sun=False, seasonal=lambda *_at: {}), cell, -3.75, -116.25)
    facts = {fact['label']: fact['value'] for section in sections for fact in section['facts']}
    assert 'End-of-year snow storage' in facts and 'Winter snowpack' not in facts
    assert 'retained per year' in facts['Annual snow accumulation']
    assert 'not an annual equilibrium' in facts['Annual snow accumulation']
    del fields['snow_model_version']; del fields['snowpack_initial_mm']; del fields['snow_accumulation_mm_yr']
    np.savez_compressed(path, **fields)
    legacy = inspect_world_cell(str(world), -3.75, -116.25)['hydrology']
    assert legacy['snowpack_initial_mm'] is None and legacy['snow_accumulation_mm_yr'] is None
