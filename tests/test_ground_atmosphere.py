"""Pressure-aware surface readings with bounded radiation and recorded inputs."""
import json
from unittest.mock import patch

import numpy as np
import pytest

from world import desert_ground as dg
from world.config import PlanetConfig
from world.ground_forcing import saved_ground_forcing
from world.reference_worlds import ground_atmosphere_columns


def test_one_bar_at_sea_level_keeps_the_reference_coefficients():
    dry = np.linspace(0, 1, 9)
    result = dg.ground_atmosphere(25., 0., dry)
    cloud = .05 + .45 * (1 - dry)
    np.testing.assert_allclose(result['shortwave_transmissivity'], .75 * (1 - .65 * cloud), atol=1e-15)
    np.testing.assert_allclose(result['sky_emissivity'], .70 + .12 * (1 - dry) + .2 * cloud, atol=1e-15)
    np.testing.assert_array_equal(result['transfer_day_wm2k'], np.full(9, 15.))
    np.testing.assert_array_equal(result['transfer_night_wm2k'], np.full(9, 4.))


def test_reference_columns_have_physical_limits_and_hydrostatic_pressure():
    reference = ground_atmosphere_columns(9, 7)
    fields = reference.fields
    result = dg.ground_atmosphere(fields['air_mean_c'], fields['elevation'], fields['dryness'],
                                  fields['surface_pressure_bar'])
    expected = fields['surface_pressure_bar'] * np.exp(
        -dg.REFERENCE_GRAVITY_MS2 * fields['elevation'] / (287. * 298.15))
    np.testing.assert_allclose(result['local_pressure_bar'], expected, rtol=1e-14)
    assert np.all(np.diff(result['local_pressure_bar'], axis=0) < 0)
    for key in ('shortwave_transmissivity', 'sky_emissivity'):
        assert np.isfinite(result[key]).all()
        assert np.all((result[key] >= 0) & (result[key] <= 1))
    np.testing.assert_allclose(result['transfer_day_wm2k'], 15 * expected)
    assert np.all(np.diff(result['sky_emissivity'], axis=1) > 0)
    assert np.all(np.diff(result['shortwave_transmissivity'], axis=1) < 0)


def test_vanishing_air_limit_and_high_altitude_continuation():
    vacuum = dg.ground_atmosphere(25., 0., 1., 0.)
    assert vacuum['shortwave_transmissivity'] == 1
    assert vacuum['sky_emissivity'] == vacuum['transfer_day_wm2k'] == vacuum['transfer_night_wm2k'] == 0
    lower = dg.ground_atmosphere(25., 6000., 1.)
    upper = dg.ground_atmosphere(25., 6000.000001, 1.)
    assert upper['shortwave_transmissivity'] == pytest.approx(lower['shortwave_transmissivity'], abs=1e-10)
    high = dg.ground_atmosphere(25., 1e7, 1.)
    assert high['shortwave_transmissivity'] == 1 and high['local_pressure_bar'] == 0
    for gravity in (.5, 9.80665, 40.):
        plateau = dg.ground_atmosphere(25., 25000., 1., 20., gravity)
        assert 0 <= plateau['shortwave_transmissivity'] <= 1
        assert 0 <= plateau['sky_emissivity'] <= 1


@pytest.mark.parametrize('pressure,gravity,height,air', [
    (-1, 9.8, 0, 25), (1, 0, 0, 25), (float('nan'), 9.8, 0, 25),
    (1, 9.8, float('inf'), 25), (1, 9.8, 0, -274),
])
def test_invalid_inputs_are_rejected(pressure, gravity, height, air):
    with pytest.raises(ValueError, match='Ground atmosphere'):
        dg.ground_atmosphere(air, height, 1., pressure, gravity)


@pytest.mark.parametrize('day_hours', [24., 720., 2000.])
def test_pressure_scenarios_stay_stable_and_thin_air_has_a_larger_range(day_hours):
    results = []
    for pressure in (.05, 1., 20.):
        result = dg.ground_day_night([dg.REFERENCE], 25., 30., declination_deg=23.44,
            surface_pressure_bar=pressure, day_hours=day_hours)
        for key in ('max_c', 'min_c', 'mean_c'):
            assert np.isfinite(result[key]).all() and (result[key] > -273.15).all()
        assert result['min_c'][0] <= result['mean_c'][0] <= result['max_c'][0]
        results.append(result)
    assert results[0]['max_c'][0] > results[-1]['max_c'][0]
    assert results[0]['min_c'][0] < results[-1]['min_c'][0]
    assert (results[0]['max_c'] - results[0]['min_c'])[0] > (results[-1]['max_c'] - results[-1]['min_c'])[0]


def test_dense_long_day_agrees_with_finer_exchange_steps():
    options = dict(latitude_deg=25., air_mean_c=30., declination_deg=23.44,
                   surface_pressure_bar=20., day_hours=720.)
    coarse = dg.ground_day_night([dg.BY_KEY['basalt'], dg.REFERENCE], **options)
    with patch.object(dg, 'STEP_EXCHANGE_LIMIT', dg.STEP_EXCHANGE_LIMIT / 10):
        fine = dg.ground_day_night([dg.BY_KEY['basalt'], dg.REFERENCE], **options)
    np.testing.assert_allclose(coarse['max_c'], fine['max_c'], atol=.5)
    np.testing.assert_allclose(coarse['min_c'], fine['min_c'], atol=.5)


def test_config_pressure_and_gravity_reach_inspector_journey_and_campaign(tmp_path):
    from test_ground_forcing import build_world
    from world.cell_inspector import inspect_world_cell
    from world.campaign import _normalise_weather
    fields = build_world(tmp_path)
    config = PlanetConfig(surface_pressure_bar=.05, gravity=20.)
    path = tmp_path / 'world_config.json'
    path.write_text(json.dumps({'surface_pressure_bar': .05, 'gravity': 20.}))
    thin = inspect_world_cell(str(tmp_path), 11.25, 11.25)['climate']['ground']
    assert thin['forcing']['atmosphere'] == saved_ground_forcing(config, fields).evidence()['atmosphere']
    timeline = [{'lat':11.25, 'lon':11.25, 'at_sea':False, 'day_of_year':180., 'temperature_c':32.}]
    summary = dg.annotate_journey(str(tmp_path), timeline, lambda day:.5)
    assert summary['ground_forcing'] == thin['forcing']
    assert timeline[0]['ground_pressure_bar'] == thin['summer']['atmosphere']['local_pressure_bar']
    record = _normalise_weather({**summary, 'timeline':timeline})
    assert record['ground_forcing'] == summary['ground_forcing']
    assert record['timeline'][0]['ground_pressure_bar'] == timeline[0]['ground_pressure_bar']
    path.write_text(json.dumps({'surface_pressure_bar':20., 'gravity':20.}))
    dense = inspect_world_cell(str(tmp_path),11.25,11.25)['climate']['ground']
    # Thin air need not be hotter at midday under weak sunlight: much less
    # atmospheric back radiation can also lower the whole day's mean.
    assert thin['summer']['range_c'] > dense['summer']['range_c']
    assert thin['summer']['predawn_c'] < dense['summer']['predawn_c']


@pytest.mark.parametrize('pressure,gravity,height,air,flux,day_hours', [
    (.05,.5,0,30,1361,24), (.05,40,25000,-60,600,24),
    (20,.5,0,80,1800,2000), (20,40,25000,-30,600,24),
    (1,9.80665,1200,26,1361,24), (1,9.80665,300,33,1361,1000),
])
def test_reported_cycle_closes_energy_and_repeats_with_additional_warmup(pressure, gravity, height, air, flux, day_hours):
    options = dict(latitude_deg=25.,air_mean_c=air,declination_deg=23.44,
        stellar_flux_wm2=flux,surface_pressure_bar=pressure,gravity_ms2=gravity,
        elevation_m=height,day_hours=day_hours)
    result = dg.ground_day_night([dg.BY_KEY['basalt'],dg.REFERENCE],**options)
    assert np.all(np.abs(result['energy_residual_wm2']) <= .1)
    assert np.all(result['cycle_change_c'] <= .05)
    assert np.all(np.abs(result['energy_accounting_error_wm2']) < 1e-7)
    with patch.object(dg,'SPIN_UP_DAYS',int(result['spinup_days'].max()) + 8):
        longer = dg.ground_day_night([dg.BY_KEY['basalt'],dg.REFERENCE],**options)
    np.testing.assert_allclose(result['max_c'],longer['max_c'],atol=.1)
    np.testing.assert_allclose(result['min_c'],longer['min_c'],atol=.1)


def test_a_nonconverged_cycle_is_not_published_as_a_ground_reading():
    with patch.object(dg,'MAX_SPIN_UP_DAYS',1):
        with pytest.raises(ValueError,match='did not converge'):
            dg.ground_day_night([dg.REFERENCE],25,30,declination_deg=23.44)


@pytest.mark.parametrize('day_hours', [24., 720., 2000.])
def test_peak_time_is_expressed_in_the_planets_actual_hours(day_hours):
    result=dg.ground_day_night([dg.REFERENCE],25,30,declination_deg=23.44,day_hours=day_hours)
    assert 0 <= result['peak_hour'][0] <= day_hours
    # At a subtropical summer site the warmest surface is near the middle of
    # the day; a2000hour day must not report its peak as just twelve hours.
    assert .45 * day_hours < result['peak_hour'][0] < .7 * day_hours
