"""Rain falling on dry ground partly evaporates on the way down and travels on.

Packet: docs/scientific-evidence/rain-out-over-dry-ground-2026-10-22.
"""

import unittest
from dataclasses import replace
from unittest import mock

import numpy as np

from world import climate as climate_module
from world.climate import (SUBCLOUD_ARIDITY, SUBCLOUD_EVAPORATION_MAX, Climate)
from world.config import CONFIG
from world.sphere import Grid


def _transect(global_mean_precip_mm):
    grid = Grid(32, 16, CONFIG.radius_km)
    xx = np.indices((grid.h, grid.w))[1]
    land = (xx >= 10) & (xx < 27)
    elevation = np.where(land, 300.0, -3200.0)
    cfg = replace(CONFIG, width=grid.w, height=grid.h, moisture_iterations=40,
                  current_iterations=3, climate_samples_per_year=4,
                  storm_wander_ms=0.0, heat_transport_passes=2,
                  global_mean_precip_mm=global_mean_precip_mm)
    return grid, cfg, elevation, land


def _rain(grid, cfg, elevation, land):
    climate = Climate(grid, cfg, elevation, land)
    shape = elevation.shape
    rain = climate.precipitation(
        np.full(shape, 8.0), np.zeros(shape), np.full(shape, 22.0),
        np.where(land, 0.0, 22.0))
    return rain, climate._last_moisture_diagnostic["budget"]


class SubcloudKeepTests(unittest.TestCase):
    def setUp(self):
        self.grid = Grid(32, 16, CONFIG.radius_km)
        self.climate = Climate(self.grid, replace(CONFIG, width=32, height=16),
                               np.full((16, 32), 300.0), np.ones((16, 32), bool))
        self.total = self.climate._area_total

    def _keep(self, rain_mm, demand_mm, ground=True):
        shape = (16, 32)
        keep, scale = self.climate._subcloud_keep(
            self.grid, np.full(shape, ground), np.full(shape, rain_mm / 10.0),
            np.full(shape, float(demand_mm)), 1.0, 10, self.total)
        self.assertEqual(scale, 1.0)
        return keep

    def test_humid_ground_takes_all_its_rain(self):
        np.testing.assert_allclose(self._keep(1200.0, 1500.0), 1.0)

    def test_arid_ground_loses_the_most_on_the_way_down(self):
        np.testing.assert_allclose(self._keep(150.0, 1500.0),
                                   1.0 - SUBCLOUD_EVAPORATION_MAX)

    def test_the_share_rises_across_the_semi_arid_range(self):
        arid, humid = SUBCLOUD_ARIDITY
        middle = self._keep(1000.0 * (arid + humid) / 2.0, 1000.0)
        np.testing.assert_allclose(middle, 1.0 - SUBCLOUD_EVAPORATION_MAX / 2.0)

    def test_frozen_ground_and_the_sea_are_not_dry(self):
        np.testing.assert_allclose(self._keep(50.0, 0.0), 1.0)
        np.testing.assert_allclose(self._keep(50.0, 1500.0, ground=False), 1.0)


class DryGroundRainOutTests(unittest.TestCase):
    def test_air_crossing_dry_ground_carries_its_water_on(self):
        world = _transect(250.0)
        with mock.patch.object(climate_module, "SUBCLOUD_EVAPORATION_MAX", 0.0):
            before, _ = _rain(*world)
        after, budget = _rain(*world)
        land = world[3]
        area = np.broadcast_to(world[0].cell_area_km2, land.shape)
        land_before = float((before * land * area).sum())
        land_after = float((after * land * area).sum())
        sea_before = float((before * ~land * area).sum())
        sea_after = float((after * ~land * area).sum())
        self.assertLess(land_after, 0.95 * land_before)
        self.assertGreater(land_after, (1.0 - SUBCLOUD_EVAPORATION_MAX) * land_before * 0.9)
        # The water that did not fall on the land fell further on.
        self.assertGreater(sea_after, sea_before)
        scale = max(abs(budget["ocean_evaporation"])
                    + abs(budget["recycled_evapotranspiration"])
                    + abs(budget["numerical_transport_adjustment"]), 1e-12)
        self.assertLessEqual(abs(budget["closure_residual"]) / scale, 1e-10)

    def test_without_a_calibration_the_planet_mean_rain_is_the_worlds(self):
        shape = (16, 32)
        climate = Climate(Grid(32, 16, CONFIG.radius_km),
                          replace(CONFIG, width=32, height=16),
                          np.full(shape, 300.0), np.ones(shape, bool))
        rain = np.full(shape, 0.002)
        _, scale = climate._subcloud_keep(climate.g, np.ones(shape, bool), rain,
                                          np.full(shape, 1500.0), None, 36,
                                          climate._area_total)
        self.assertAlmostEqual(scale * 36 * 0.002, CONFIG.global_mean_precip_mm)

    def test_a_warm_start_reads_its_ground_as_the_solve_before_it_did(self):
        grid, cfg, elevation, land = _transect(1100.0)
        cfg = replace(cfg, moisture_iterations=12)
        cold = Climate(grid, cfg, elevation, land).run()
        warm = Climate(grid, cfg, elevation, land).run(warm_start=cold.moisture_states())
        for name, states in cold.moisture_states().items():
            for state, solve, later in zip(states, cold.seasons[name]["moisture_solve"],
                                           warm.seasons[name]["moisture_solve"]):
                self.assertGreater(state["ground_scale"], 0.0)
                self.assertEqual(state["ground_scale"], solve["ground_scale"])
                self.assertEqual(later["ground_scale"], state["ground_scale"])


if __name__ == "__main__":
    unittest.main()
