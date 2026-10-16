"""Rain by latitude has Earth's shape: a wet ITCZ, a dry subtropical belt
under the sinking Hadley air, and a second wet belt in the storm tracks.

Before the storm tracks had a lift of their own and sinking air was measured
against the planet's typical descent, the driest belt sat near 47° and the
subtropics at 20-30° were as wet as the edge of the tropics (packet
docs/scientific-evidence/subtropical-dry-belt-2026-10-15).
"""

import contextlib
import dataclasses
import io
import unittest

import numpy as np

from world import earth_reference
from world.climate import _area_quantile, Climate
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
    return grid, cfg, climate


def _band_mean(grid, rain, low, high, sign):
    lat = grid.lat2d_deg * sign
    inside = (lat >= low) & (lat < high)
    area = np.broadcast_to(grid.cell_area_km2, rain.shape)
    return float(np.average(rain[inside], weights=area[inside]))


class ZonalRainShapeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.grid, cls.cfg, cls.climate = _balanced_world()
        cls.rain = cls.climate.precip_annual

    def test_the_planet_still_rains_its_calibrated_total(self):
        area = np.broadcast_to(self.grid.cell_area_km2, self.rain.shape)
        self.assertAlmostEqual(float(np.average(self.rain, weights=area)),
                               self.cfg.global_mean_precip_mm, delta=1.0)

    def test_the_subtropics_are_drier_than_the_tropics_and_the_storm_tracks(self):
        for sign in (1.0, -1.0):
            with self.subTest(hemisphere="north" if sign > 0 else "south"):
                tropics = _band_mean(self.grid, self.rain, 0.0, 10.0, sign)
                subtropics = _band_mean(self.grid, self.rain, 15.0, 35.0, sign)
                storm_tracks = _band_mean(self.grid, self.rain, 40.0, 55.0, sign)
                self.assertLess(subtropics, 0.85 * storm_tracks)
                self.assertLess(subtropics, 0.4 * tropics)

    def test_the_driest_belt_is_subtropical_and_the_storm_track_is_wetter(self):
        zonal = earth_reference.zonal_rain_features(
            self.grid.lat2d_deg, self.rain,
            np.broadcast_to(self.grid.cell_area_km2, self.rain.shape))
        self.assertLessEqual(abs(zonal["itcz_lat"]), 10.0)
        for side in ("north", "south"):
            with self.subTest(side=side):
                self.assertTrue(15.0 <= abs(zonal[f"subtropical_min_{side}_lat"]) <= 35.0)
                self.assertTrue(35.0 <= abs(zonal[f"midlatitude_max_{side}_lat"]) <= 60.0)
                self.assertTrue(zonal[f"storm_track_wetter_{side}"])


class AreaQuantileTests(unittest.TestCase):
    def test_a_share_of_area_not_of_cells(self):
        # Two cells hold nine tenths of the area: the median is theirs.
        field = np.array([[1.0, 2.0, 3.0, 4.0]])
        area = np.array([[0.05, 0.45, 0.45, 0.05]])
        self.assertEqual(_area_quantile(field, area, 0.5), 2.0)
        self.assertEqual(_area_quantile(field, area, 0.75), 3.0)
        self.assertEqual(_area_quantile(field, area, 1.0), 4.0)


if __name__ == "__main__":
    unittest.main()
