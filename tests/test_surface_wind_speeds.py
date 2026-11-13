"""Surface winds have Earth's speed by latitude, not just its directions.

The trades blew at about 12 m/s and the westerlies at 4-6, where Earth's
surface winds run about 7 m/s in the trades and 8-10 in the storm tracks,
and the westerlies blew harder in summer than in winter (packet
docs/scientific-evidence/surface-wind-speeds-2026-10-16).
"""

import contextlib
import dataclasses
import io
import unittest

import numpy as np

from world import climate as climate_module
from world.climate import Climate, stress_equivalent_wind
from world.presets import get_preset_config
from world.sphere import Grid
from world.tectonics import Tectonics


def _balanced_world(seed=1, width=180):
    cfg = dataclasses.replace(get_preset_config("balanced"), seed=seed,
                              width=width, height=width // 2,
                              current_iterations=300, moisture_iterations=8)
    grid = Grid(cfg.width, cfg.height, cfg.radius_km)
    with contextlib.redirect_stdout(io.StringIO()):
        tectonics = Tectonics(grid, cfg, np.random.default_rng(seed))
        elevation = tectonics.run()
        climate = Climate(grid, cfg, elevation, tectonics.land).run()
    return grid, cfg, climate


class ZonalWindTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.grid, cls.cfg, cls.climate = _balanced_world()
        seasons = list(cls.climate.seasons.values())
        cls.weights = np.asarray(cls.climate.season_weights, dtype=float)
        cls.u = np.stack([s["wind_u"] for s in seasons])
        cls.v = np.stack([s["wind_v"] for s in seasons])
        cls.speed = np.tensordot(cls.weights, np.hypot(cls.u, cls.v), axes=(0, 0))
        cls.sea = ~cls.climate.land

    def _band(self, field, low, high, *, mask=None, sign=None):
        """Area mean over both hemispheres (or one, by ``sign``)."""
        lat = self.grid.lat2d_deg
        band = (np.abs(lat) >= low) & (np.abs(lat) < high)
        if sign is not None:
            band &= np.sign(lat) == sign
        band &= self.sea if mask is None else mask
        area = np.broadcast_to(self.grid.cell_area_km2, field.shape)
        return float(np.average(field[band], weights=area[band]))

    def test_the_trades_blow_at_earths_strength(self):
        trades = self._band(self.speed, 10.0, 20.0)
        self.assertGreater(trades, 5.5)
        self.assertLess(trades, 8.5)

    def test_the_trades_mean_speed_is_a_scatterometers(self):
        # A scatterometer's 7-8 m/s in the trades (Risien & Chelton 2008) is
        # the mean of the wind's speed, weather and all; the seasons' steady
        # wind is nearer its vector mean. With the gusts the sea's evaporation
        # and its stress already feel (``SEA_GUST_MS``, ``STORM_GUST_MS``;
        # Monahan 2006) the trades' mean speed is Earth's (packet
        # docs/scientific-evidence/v1-climate-2026-11-13).
        scalar = 0.0
        for weight, season in zip(self.weights, self.climate.seasons.values()):
            eddies = self.climate._eddy_activity(
                np.asarray(season["temperature"], dtype=float),
                climate_module.STORM_TRACK_SMOOTHING_KM)
            scalar = scalar + weight * np.sqrt(
                season["wind_u"] ** 2 + season["wind_v"] ** 2
                + climate_module.SEA_GUST_MS ** 2
                + (climate_module.STORM_GUST_MS * eddies) ** 2)
        trades = self._band(scalar, 10.0, 20.0)
        self.assertGreater(trades, 6.8)
        self.assertLess(trades, 8.5)
        self.assertGreater(trades, self._band(self.speed, 10.0, 20.0))

    def test_the_westerlies_blow_as_hard_as_the_trades_and_the_highs_are_calm(self):
        trades = self._band(self.speed, 10.0, 20.0)
        westerlies = max(self._band(self.speed, low, low + 5.0) for low in (40.0, 45.0, 50.0))
        highs = self._band(self.speed, 25.0, 35.0)
        # 7.29 before the summer ridge weakened (earth-rain-5); Earth's 7-10,
        # its summer westerlies the weaker.
        self.assertGreater(westerlies, 6.9)
        self.assertLess(westerlies, 10.5)
        self.assertGreater(westerlies, 0.95 * trades)
        self.assertLess(highs, 0.7 * min(trades, westerlies))

    def test_directions_are_trades_westerlies_and_polar_easterlies(self):
        u = np.tensordot(self.weights, self.u, axes=(0, 0))
        self.assertLess(self._band(u, 5.0, 20.0), -3.0)
        self.assertGreater(self._band(u, 40.0, 55.0), 4.0)
        self.assertLess(self._band(u, 65.0, 80.0), -1.0)

    def test_the_westerlies_are_strongest_in_winter(self):
        names = list(self.climate.seasons)
        speeds = np.hypot(self.u, self.v)
        winter = {1.0: names.index("midwinter"), -1.0: names.index("midsummer")}
        summer = {1.0: names.index("midsummer"), -1.0: names.index("midwinter")}
        for sign in (1.0, -1.0):
            with self.subTest(hemisphere="north" if sign > 0 else "south"):
                cold = self._band(speeds[winter[sign]], 40.0, 55.0, sign=sign)
                warm = self._band(speeds[summer[sign]], 40.0, 55.0, sign=sign)
                self.assertGreater(cold, 1.15 * warm)

    def test_land_winds_are_slower_than_the_seas(self):
        land = self.climate.land
        lat = np.abs(self.grid.lat2d_deg)
        # The same belts on both: the trades and the westerlies.
        belts = ((lat >= 10.0) & (lat < 20.0)) | ((lat >= 40.0) & (lat < 55.0))
        ratio = (self._band(self.speed, 0.0, 90.0, mask=land & belts)
                 / self._band(self.speed, 0.0, 90.0, mask=self.sea & belts))
        self.assertLess(ratio, 0.8)
        self.assertGreater(ratio, 0.4)


class StressEquivalentWindTests(unittest.TestCase):
    def test_a_steady_wind_is_its_own_stress_wind(self):
        u = np.full((4, 2, 3), -7.0)
        v = np.full((4, 2, 3), 2.0)
        weights = np.full(4, 0.25)
        eu, ev = stress_equivalent_wind(weights, u, v)
        np.testing.assert_allclose(eu, -7.0)
        np.testing.assert_allclose(ev, 2.0)

    def test_a_wind_that_blows_half_the_year_pushes_harder_than_its_mean(self):
        u = np.array([[[8.0]], [[0.0]]])
        weights = np.array([0.5, 0.5])
        eu, _ = stress_equivalent_wind(weights, u, np.zeros_like(u))
        # Mean wind 4 m/s; the stress is half of 8 m/s's, the stress of 5.66.
        self.assertAlmostEqual(float(eu[0, 0]), 8.0 / np.sqrt(2.0))

    def test_opposed_seasons_cancel(self):
        u = np.array([[[6.0]], [[-6.0]]])
        eu, ev = stress_equivalent_wind(np.array([0.5, 0.5]), u, np.zeros_like(u))
        self.assertEqual(float(eu[0, 0]), 0.0)
        self.assertEqual(float(ev[0, 0]), 0.0)


class PressureBandTests(unittest.TestCase):
    def test_the_hadley_contrast_is_earths_and_smaller_than_the_midlatitude_drop(self):
        # Earth's zonal-mean sea-level pressure: about 7 hPa from the
        # equatorial trough to the subtropical ridge, about 20 from the ridge
        # to the subpolar trough (the two hemispheres' mean).
        hadley = climate_module.EQUATORIAL_TROUGH_HPA + climate_module.SUBTROPICAL_RIDGE_HPA
        midlatitude = climate_module.SUBTROPICAL_RIDGE_HPA + climate_module.SUBPOLAR_TROUGH_HPA
        self.assertLess(hadley, 14.0)
        self.assertGreater(midlatitude, 1.5 * hadley)


if __name__ == "__main__":
    unittest.main()
