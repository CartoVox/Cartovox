"""Cyclic initialization, budgets and production groundwater agreement."""
from dataclasses import replace

import numpy as np
import pytest

from world.config import CONFIG
from world.groundwater_cycle import periodic_groundwater
from world.hydrology import Hydrology
from world.sphere import Grid
from world.reference_worlds import seasonal_groundwater
from world.field_schema import storage_contract
from world.scientific_validation import array_contract


@pytest.mark.parametrize('k', [.01, .1, .88, 1.55, 20.])
def test_annual_reservoir_repeats_and_returns_all_recharge(k):
    recharge = np.array([[[0., 120., 360.]]])
    result = periodic_groundwater(recharge, [1.], k)
    expected = recharge[0] / np.expm1(k)
    np.testing.assert_allclose(result.initial_storage_mm, expected, rtol=1e-7, atol=1e-12)
    np.testing.assert_allclose(result.final_storage_mm, result.initial_storage_mm, rtol=2e-14, atol=1e-12)
    np.testing.assert_allclose(result.baseflow_mm, recharge, rtol=2e-14, atol=1e-12)


@pytest.mark.parametrize('seed', range(60))
def test_unequal_seasons_close_and_replay_from_repeating_state(seed):
    rng = np.random.default_rng(seed + 43000)
    weights = rng.uniform(.1, 1, 4)
    weights /= weights.sum()
    recharge = rng.uniform(0, 1000, (4, 3, 5))
    k = rng.uniform(.01, 20.)
    result = periodic_groundwater(recharge, weights, k)
    storage = result.initial_storage_mm.copy()
    for index, weight in enumerate(weights):
        charged = storage + recharge[index]
        release = charged * -np.expm1(-k * weight)
        storage = charged - release
        np.testing.assert_array_equal(release, result.baseflow_mm[index])
    np.testing.assert_allclose(storage, result.initial_storage_mm, rtol=2e-13, atol=1e-10)
    np.testing.assert_allclose(result.baseflow_mm.sum(axis=0), recharge.sum(axis=0), rtol=2e-13, atol=1e-10)
    np.testing.assert_allclose(
        result.initial_storage_mm + recharge.sum(axis=0),
        result.final_storage_mm + result.baseflow_mm.sum(axis=0), rtol=2e-13,
    )
    assert not result.initial_storage_mm.flags.writeable
    assert not result.final_storage_mm.flags.writeable
    assert not result.baseflow_mm.flags.writeable


def test_slowest_supported_recession_does_not_depend_on_ten_year_spin_up():
    recharge = np.array([100.])
    result = periodic_groundwater(recharge, [1.], .01)
    old = 0.
    for _ in range(10):
        charged = old + recharge[0]
        old = charged - charged * (1 - np.exp(-.01))
    assert old / result.final_storage_mm == pytest.approx(1 - np.exp(-.1))
    assert result.baseflow_mm[0] == pytest.approx(100.)


def test_named_groundwater_reference_matches_analytical_recession_transect():
    reference = seasonal_groundwater(9, 3)
    recharge = reference.fields['recharge_mm']
    for column, k in enumerate(reference.fields['recession_per_year'][0]):
        result = periodic_groundwater(recharge[:, column][None], [1.], k)
        np.testing.assert_allclose(result.baseflow_mm[0], recharge[:, column], rtol=2e-13)
        np.testing.assert_allclose(result.final_storage_mm, recharge[:, column] / np.expm1(k),
                                   rtol=1e-7, atol=1e-10)


def test_inputs_are_not_mutated_or_aliased():
    recharge = np.array([[10., 20.], [30., 40.]])
    original = recharge.copy()
    result = periodic_groundwater(recharge, [.25, .75], 1.55)
    np.testing.assert_array_equal(recharge, original)
    expected = result.baseflow_mm.copy()
    recharge[:] = 0
    np.testing.assert_array_equal(result.baseflow_mm, expected)


def test_saved_model_version_has_scalar_integer_contract():
    contract = storage_contract('groundwater_model_version', (3, 5))
    assert contract == {'shape': (), 'units': 'version', 'kind': 'integer'}
    assert array_contract('groundwater_model_version', np.array(2, np.int16),
                          **contract).status == 'pass'
    assert array_contract('groundwater_model_version', np.array(2., np.float32),
                          **contract).status == 'error'
    assert array_contract('groundwater_model_version', np.full((3, 5), 2, np.int16),
                          **contract).status == 'error'


def test_checkpoint_keeps_actual_model_version_without_upgrading_legacy_objects():
    from world.stage_checkpoint import _cut, _restore_stage
    # Use the actual checkpoint's small-attribute rule; model version is a
    # scalar and must travel with the stored numerical fields.
    hyd = Hydrology.__new__(Hydrology)
    hyd.groundwater_model_version = 2
    state, dropped = _cut(hyd, set())
    assert state['groundwater_model_version'] == 2
    restored = _restore_stage(Hydrology, dropped)
    restored.__dict__.update(state)
    assert restored.groundwater_model_version == 2
    del hyd.groundwater_model_version
    legacy_state, legacy_dropped = _cut(hyd, set())
    legacy = _restore_stage(Hydrology, legacy_dropped)
    legacy.__dict__.update(legacy_state)
    assert getattr(legacy, 'groundwater_model_version', 1) == 1


@pytest.mark.parametrize('recharge,weights,k', [
    ([], [], 1.), ([-1.], [1.], 1.), ([np.nan], [1.], 1.),
    ([1.], [.5], 1.), ([1., 2.], [1., 0.], 1.),
    ([1.], [1.], 0.), ([1.], [1.], -1.), ([1.], [1.], np.inf),
    ([1.], [1.], [1.]), ([1e308, 1e308], [.5, .5], .01),
])
def test_invalid_or_nonfinite_periodic_state_is_rejected(recharge, weights, k):
    with pytest.raises(ValueError):
        periodic_groundwater(recharge, weights, k)


def test_production_annual_runoff_and_storage_use_the_same_periodic_groundwater():
    shape = (3, 5)
    land = np.ones(shape, bool)
    land[:, 0] = False
    cfg = replace(CONFIG, groundwater_recession_per_year=.01,
                  vegetation_interception_max=0., runoff_infiltration_scale=1.,
                  groundwater_baseflow_fraction=.5)
    hyd = Hydrology(Grid(5, 3, 100), cfg, np.ones(shape), land,
                    np.full(shape, 3000.), np.full(shape, 5.))
    hyd._substrate_permeability = lambda: np.where(land, .4, 0.)
    runoff, _, _ = hyd._seasonal_runoff()
    # Half the soil's surplus recharges the store; the rest runs off now,
    # with the store's release.
    surplus = hyd.soil_water.annual_surplus_mm
    recharge = .5 * surplus
    np.testing.assert_allclose(hyd.groundwater_recharge_mm_yr[land], recharge[land], rtol=1e-6)
    np.testing.assert_allclose(runoff[0][land],
                               (surplus - recharge + hyd.groundwater_baseflow_mm_yr)[land], rtol=1e-6)
    np.testing.assert_allclose(hyd.groundwater_storage_mm[land], recharge[land] / np.expm1(.01),
                               rtol=1e-6)
    assert not runoff[:, ~land].any()
    assert not hyd.groundwater_storage_mm[~land].any()
    assert hyd.groundwater_model_version == 2
