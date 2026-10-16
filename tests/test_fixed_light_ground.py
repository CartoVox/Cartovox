"""Ground under a star that never moves: one steady balance, no daily cycle.

What has to hold:

* the light falls in three bands, with the scene reader's boundaries, and
  the terminator distance is the star's height as arc on this planet;
* the ground is the steady balance of its fixed sunlight, the sky and the
  air: above the air where the star is high, below it on the night side;
  cloud only narrows that gap, and there is no daily swing to report;
* frost and dew follow that balance, not nights: none on the sunlit desert,
  a permanent cold trap on the frozen night side, dew or rime where the
  ground stands below the air;
* the weather year says it has no day and night under a fixed star.
"""
import json
import os

import numpy as np
import pytest

from world.desert_ground import BY_KEY, REFERENCE
from world.fixed_light_ground import (MOIST_GROUND, cell_reading, light_band,
                                      stellar_elevation_deg, steady_ground)
from world.ground_forcing import saved_ground_forcing
from world.config import PlanetConfig


@pytest.mark.parametrize('lon,band', [(0, 'day'), (89, 'day'), (93, 'twilight'),
                                      (95.9, 'twilight'), (97, 'night'), (180, 'night')])
def test_bands_follow_the_star_height(lon, band):
    elevation = float(stellar_elevation_deg(0.0, lon, 0.0, 0.0))
    assert elevation == pytest.approx(90.0 - lon, abs=1e-9)
    assert light_band(elevation) == band


def test_steady_ground_sits_above_the_air_in_light_and_below_it_in_the_dark():
    grounds = [REFERENCE, BY_KEY['basalt'], MOIST_GROUND]
    lit = steady_ground(grounds, 70.0, 25.0, stellar_flux_wm2=1361.0)['ground_c']
    cloud = steady_ground(grounds, 70.0, 25.0, stellar_flux_wm2=1361.0, overcast=True)['ground_c']
    dark = steady_ground(grounds, -40.0, -15.0, stellar_flux_wm2=1361.0)['ground_c']
    dark_cloud = steady_ground(grounds, -40.0, -15.0, stellar_flux_wm2=1361.0,
                               overcast=True)['ground_c']
    assert np.all(lit > cloud) and np.all(cloud > 25.0)
    # Black sand soaks up most, damp vegetated ground least.
    assert lit[1] > lit[0] > lit[2]
    # No sun at all: the ground radiates below the air; cloud closes the gap.
    assert np.all(dark < dark_cloud) and np.all(dark_cloud < -15.0)
    # Sunlight below the horizon does nothing, however strong the star.
    brighter = steady_ground(grounds, -40.0, -15.0, stellar_flux_wm2=4000.0)['ground_c']
    np.testing.assert_allclose(brighter, dark)


def test_a_low_star_shines_through_more_air():
    high = steady_ground([REFERENCE], 60.0, 10.0, stellar_flux_wm2=1361.0)['absorbed_wm2'][0]
    low = steady_ground([REFERENCE], 5.0, 10.0, stellar_flux_wm2=1361.0)['absorbed_wm2'][0]
    # Beyond the projection alone (sin 5 / sin 60 = 0.10), the slant path dims it.
    assert low / high < np.sin(np.radians(5.0)) / np.sin(np.radians(60.0))


def _forcing():
    return saved_ground_forcing(PlanetConfig(), {
        'orbital_obliquity_deg': np.array([0.]), 'orbital_eccentricity': np.array([0.]),
        'orbital_precession_deg': np.array([0.]), 'orbital_distance_au': np.array([1.]),
        'annual_mean_stellar_flux_wm2': np.array([1361.])})


def _read(lon, warm, cold, **extra):
    return cell_reading(latitude_deg=0.0, longitude_deg=lon, substellar_lat_deg=0.0,
                        substellar_lon_deg=0.0, radius_km=6100.0, land=True,
                        warmest_c=warm, coldest_c=cold, forcing=_forcing(), **extra)


def test_sunlit_desert_has_no_frost_nights_and_no_dew():
    reading = _read(10.0, 34.0, 34.0, biome_key='hot_desert', aridity=.1)
    assert reading['band'] == 'day' and reading['daily_range_c'] == 0.0
    assert reading['frost'] == 'never' and reading['deposit'] is None
    assert not reading['cold_trap']
    assert 'no night' in reading['frost_words']
    low, high = reading['weather_range_c']
    assert low < high and reading['ground_c'] == high


def test_the_frozen_night_side_is_a_cold_trap():
    reading = _read(150.0, -14.0, -16.0, biome_key='tundra', ice_fraction=.8)
    assert reading['band'] == 'night'
    assert reading['frost'] == 'always' and reading['cold_trap']
    assert reading['deposit'] == 'rime'
    assert reading['trapped_ice_fraction'] == .8
    assert 'cold trap' in reading['frost_words']
    assert reading['terminator_distance_km'] == round(np.radians(60.0) * 6100.0)


def test_twilight_ground_below_the_air_gathers_dew():
    reading = _read(93.0, 12.0, 12.0, biome_key='temperate_forest')
    assert reading['band'] == 'twilight'
    assert reading['deposit'] == 'dew' and 0.0 < reading['ground_c'] < 12.0
    assert 'dew' in reading['frost_words']


def test_the_sea_reads_only_its_band():
    reading = cell_reading(latitude_deg=0.0, longitude_deg=120.0, substellar_lat_deg=0.0,
                           substellar_lon_deg=0.0, radius_km=6100.0, land=False,
                           warmest_c=1.0, coldest_c=1.0, forcing=_forcing())
    assert reading['band'] == 'night' and 'ground_c' not in reading


def test_the_weather_year_has_no_day_and_night_under_a_fixed_star(tmp_path):
    from test_weather_year import build_world
    from world import weather_year as wy
    world = build_world(str(tmp_path))
    rotating = wy.year_index(world, steps=12)
    assert 'diurnal_cycle' not in rotating
    path = os.path.join(world, 'world_data.npz')
    with np.load(path, allow_pickle=False) as data:
        fields = {name: data[name] for name in data.files}
    fields.update(illumination_fixed=np.array([1], np.uint8),
                  substellar_lat_deg=np.array([0.], np.float32),
                  substellar_lon_deg=np.array([0.], np.float32))
    np.savez_compressed(path, **fields)
    fixed = wy.year_index(world, steps=12)
    assert fixed['diurnal_cycle'] is False
    assert 'no step has a day or a night' in fixed['note']
    assert fixed['note'].startswith(rotating['note'])
