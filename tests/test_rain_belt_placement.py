"""The rain belts sit at Earth's latitudes, and the sea evaporates into its
near-surface air.

Before, the subtropical ridge rode the ITCZ (and its land boost), standing at
19-21° in winter, so the winter westerlies' storms rained on the subtropics,
the driest belt sat at 17.5° and only a tenth of subtropical land was desert;
and the sea evaporated into the column the rain had drained, so it evaporated
hardest under the ITCZ and the ITCZ rained near 2,700 mm (packet
docs/scientific-evidence/earth-rain-2-2026-10-16).
"""

import contextlib
import dataclasses
import io
import unittest

import numpy as np

from world import earth_reference
from world.climate import Climate
from world.moisture_transport import exchange_mix
from world.presets import get_preset_config
from world.sphere import Grid
from world.tectonics import Tectonics


def _balanced_world(seed=1, width=180):
    cfg = dataclasses.replace(get_preset_config("balanced"), seed=seed,
                              width=width, height=width // 2,
                              current_iterations=300)
    grid = Grid(cfg.width, cfg.height, cfg.radius_km)
    with contextlib.redirect_stdout(io.StringIO()):
        tectonics = Tectonics(grid, cfg, np.random.default_rng(seed))
        elevation = tectonics.run()
        climate = Climate(grid, cfg, elevation, tectonics.land).run()
    return grid, cfg, tectonics.land, climate


def _folded(grid, field, low, high, mask=None):
    lat = np.abs(grid.lat2d_deg)
    inside = (lat >= low) & (lat < high)
    if mask is not None:
        inside &= mask
    area = np.broadcast_to(grid.cell_area_km2, field.shape)
    return float(np.average(field[inside], weights=area[inside]))


class RainBeltPlacementTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.grid, cls.cfg, cls.land, cls.climate = _balanced_world()
        cls.rain = cls.climate.precip_annual

    def test_the_subtropical_ridge_moves_a_few_degrees_with_the_sun(self):
        lat = self.grid.lat2d_deg[:, 0]
        for name in ("midwinter", "midsummer"):
            pressure = self.climate.seasons[name]["pressure"].mean(axis=1)
            for north in (True, False):
                with self.subTest(season=name, north=north):
                    side = lat > 0 if north else lat < 0
                    ridge = abs(float(lat[side][np.argmax(pressure[side])]))
                    self.assertGreaterEqual(ridge, 25.0)
                    self.assertLessEqual(ridge, 40.0)

    def test_the_driest_belt_lies_poleward_of_the_tropical_margin(self):
        self.assertLess(_folded(self.grid, self.rain, 25.0, 30.0),
                        _folded(self.grid, self.rain, 15.0, 20.0))
        zonal = earth_reference.zonal_rain_features(
            self.grid.lat2d_deg, self.rain,
            np.broadcast_to(self.grid.cell_area_km2, self.rain.shape))
        driest = np.mean([abs(zonal[f"subtropical_min_{side}_lat"])
                          for side in ("north", "south")])
        self.assertGreaterEqual(driest, 20.0)

    def test_subtropical_land_has_its_deserts(self):
        lat = np.abs(self.grid.lat2d_deg)
        land = self.land & (lat >= 15.0) & (lat <= 35.0)
        area = np.broadcast_to(self.grid.cell_area_km2, self.rain.shape)
        share = float(area[land & (self.rain < 250.0)].sum() / area[land].sum())
        self.assertGreater(share, 0.2)

    def test_the_itcz_peak_is_earths(self):
        peak = max(_folded(self.grid, self.rain, low, low + 5.0)
                   for low in (0.0, 5.0, 10.0))
        self.assertLess(peak, 2500.0)

    def test_the_sea_evaporates_hardest_in_the_trades(self):
        sea = ~self.land
        evaporation = self.climate.ocean_evaporation_mm
        equator = _folded(self.grid, evaporation, 0.0, 5.0, sea)
        trades = _folded(self.grid, evaporation, 10.0, 20.0, sea)
        self.assertLess(equator, trades)


class WeightedExchangeTests(unittest.TestCase):
    def setUp(self):
        self.grid = Grid(48, 24, 6371.0)
        rng = np.random.default_rng(3)
        self.field = rng.random((24, 48))

    def test_unit_weight_is_the_plain_exchange(self):
        from world.moisture_transport import weighted_exchange
        mix = weighted_exchange(self.grid, 0.45, (4, 2, 1, 1), 1.0)
        np.testing.assert_array_equal(
            mix(self.field), exchange_mix(self.grid, self.field, 0.45, (4, 2, 1, 1)))

    def test_a_varying_weight_conserves_and_stays_convex(self):
        from world.moisture_transport import weighted_exchange
        weight = 1.0 + 50.0 * np.random.default_rng(4).random((24, 48))
        mixed = weighted_exchange(self.grid, 0.45, (4, 2, 1, 1), weight)(self.field)
        area = self.grid.cell_area_km2
        self.assertAlmostEqual(float(np.sum(mixed * area)),
                               float(np.sum(self.field * area)), delta=1e-6)
        self.assertGreaterEqual(float(mixed.min()), float(self.field.min()) - 1e-12)
        self.assertLessEqual(float(mixed.max()), float(self.field.max()) + 1e-12)


if __name__ == "__main__":
    unittest.main()
