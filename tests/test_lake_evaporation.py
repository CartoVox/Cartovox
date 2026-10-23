"""Open-water evaporation of lakes (world/lake_forcing.open_water_evaporation).

Penman's open-water form on the climate's own sunlight, temperature, rain
(cloud and humidity) and wind, its two terms' shares fitted on Earth's lakes.
Each anchor is a lake's seasonal climate (December-February first), its rain
as mm a year in each season and a typical wind; the bands are the measured
evaporation (Lake Eyre's at 0.7 of its pan).
"""
import numpy as np
import pytest

from world.lake_forcing import open_water_evaporation
from world.orbit import daily_mean_insolation

DECLINATION = np.deg2rad([-23.44, 0.0, 23.44, 0.0])
SEASON = 365.25 * 86400 / 4

ANCHORS = {
    # name: latitude, seasonal temperature, seasonal rain (mm/yr), wind, band (mm/yr)
    "Lake Mead": (36.1, (10, 19, 31, 21), (130, 110, 60, 90), 4.0, (1500, 2400)),
    "Caspian": (42.0, (3, 11, 24, 15), (250, 220, 150, 280), 5.0, (900, 1450)),
    "Lake Chad": (13.0, (22, 31, 29, 28), (0, 60, 1300, 100), 3.0, (1900, 2400)),
    "Lake Eyre": (-28.0, (29, 22, 13, 22), (300, 150, 80, 120), 4.0, (1700, 2200)),
    "Lake Victoria": (-1.0, (24, 24, 23, 24), (1700, 2300, 900, 1500), 3.0, (1350, 1700)),
    "Lake Superior": (47.5, (-8, 3, 17, 8), (600, 700, 900, 850), 5.0, (450, 700)),
}


def annual(latitude, temperature, rain, wind):
    sun = np.stack([daily_mean_insolation(np.deg2rad(np.array([latitude])), d, 1361.0)
                    for d in DECLINATION])
    t = np.asarray(temperature, float)[:, None]
    return float(open_water_evaporation(sun, t, np.asarray(rain, float)[:, None],
                                        np.full_like(t, wind), SEASON).sum())


@pytest.mark.parametrize("name", sorted(ANCHORS))
def test_earths_lakes_evaporate_what_they_are_measured_to(name):
    latitude, temperature, rain, wind, (low, high) = ANCHORS[name]
    assert low <= annual(latitude, temperature, rain, wind) <= high


def test_dry_windy_air_evaporates_more_than_humid_air_at_one_temperature():
    desert = annual(30.0, (25,) * 4, (50,) * 4, 4.0)
    humid = annual(30.0, (25,) * 4, (2500,) * 4, 4.0)
    calm = annual(30.0, (25,) * 4, (50,) * 4, 1.0)
    assert desert > 1.5 * humid and desert > calm


def test_a_frozen_lake_does_not_evaporate():
    assert annual(70.0, (-25,) * 4, (300,) * 4, 5.0) == 0.0
