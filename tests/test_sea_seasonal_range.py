"""The sea's seasons are Earth's: a few degrees in the tropics, six or seven
in the storm belts, less again where the winter storms stir the sea deep.

The sea kept a quarter of the sun's seasonal swing at every latitude, two to
three times Earth's annual range everywhere: a winter sea at 45° near 4 °C
against Earth's 8-10, and a summer sea at 55° near 17 °C (packet
docs/scientific-evidence/v1-sea-seasons-2026-11-13).
"""

import contextlib
import dataclasses
import io
import unittest

import numpy as np

from world.climate import Climate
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
    return grid, climate


class SeaSeasonalRangeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.grid, cls.climate = _balanced_world()
        lat = cls.grid.lat2d_deg
        seasons = cls.climate.seasons
        north = lat > 0
        winter = np.where(north, seasons["midwinter"]["temperature"],
                          seasons["midsummer"]["temperature"])
        summer = np.where(north, seasons["midsummer"]["temperature"],
                          seasons["midwinter"]["temperature"])
        cls.swing = summer - winter

    def _sea_band(self, field, low, high):
        alat = np.abs(self.grid.lat2d_deg)
        band = ~self.climate.land & (alat >= low) & (alat < high)
        area = np.broadcast_to(self.grid.cell_area_km2, field.shape)
        return float(np.average(field[band], weights=area[band]))

    def test_the_seas_annual_range_is_earths_by_latitude(self):
        # Earth's zonal-mean annual range of sea temperature, both
        # hemispheres folded (World Ocean Atlas; Levitus & Boyer 1994): about
        # 2.5 °C at 10-20°, 4 at 20-30°, 6-7 at 30-50° and 5 at 50-60°.
        # Before, 5, 9, 13, 18 and 22.
        for (low, high), (floor, ceiling) in {
                (10, 20): (1.5, 3.5), (20, 30): (3.0, 5.5), (30, 40): (4.5, 8.0),
                (40, 50): (5.0, 8.5), (50, 60): (4.0, 7.5)}.items():
            with self.subTest(band=(low, high)):
                swing = self._sea_band(self.swing, low, high)
                self.assertGreater(swing, floor)
                self.assertLess(swing, ceiling)

    def test_the_deep_stirred_storm_belt_seas_swing_less(self):
        self.assertLess(self._sea_band(self.swing, 50, 60),
                        self._sea_band(self.swing, 40, 50))

    def test_the_air_over_the_sea_swings_more_than_the_water(self):
        gain = self.climate._air_over_sea_gain()
        self.assertTrue(np.all(gain[self.climate.land] == 1.0))
        self.assertTrue(np.all(gain[~self.climate.land] > 1.0))


if __name__ == "__main__":
    unittest.main()
