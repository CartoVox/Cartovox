"""Tropical land draws the ocean's moisture in: convection reads the ground's
warmth against the air above it and its afternoon, and converging air inside
the Hadley cells rains harder.

Packet: docs/scientific-evidence/tropical-convergence-2026-10-22.
"""

import unittest
from dataclasses import replace
from unittest import mock

import numpy as np

from world import climate as climate_module
from world.climate import (LAND_AFTERNOON_C, TROPICAL_CONVERGENCE_EDGE_DEG,
                           TROPICAL_CONVERGENCE_GAIN, Climate)
from world.config import CONFIG
from world.sphere import Grid


def _world(hadley_edge_deg=CONFIG.hadley_edge_deg):
    grid = Grid(48, 24, CONFIG.radius_km)
    xx = np.indices((grid.h, grid.w))[1]
    land = (xx >= 16) & (xx < 40)
    # A coastal plain, then a plateau 1.5 km up.
    elevation = np.where(land, np.where(xx >= 28, 1500.0, 100.0), -3200.0)
    cfg = replace(CONFIG, width=grid.w, height=grid.h, moisture_iterations=40,
                  current_iterations=3, storm_wander_ms=0.0, heat_transport_passes=2,
                  hadley_edge_deg=hadley_edge_deg)
    return grid, cfg, elevation, land


class ConvectiveWarmthTests(unittest.TestCase):
    def test_high_ground_is_as_warm_against_the_air_above_it_as_the_coast(self):
        grid, cfg, elevation, land = _world()
        climate = Climate(grid, cfg, elevation, land)
        # The air cools up the plateau at the lapse rate, as the climate's own
        # temperatures do.
        temp = 28.0 - np.maximum(elevation, 0.0) / 1000.0 * cfg.lapse_rate_c_per_km
        warmth = climate._convective_warmth(temp)
        plain = land & (elevation < 1000.0)
        plateau = land & (elevation > 1000.0)
        self.assertAlmostEqual(float(warmth[plain].mean()), float(warmth[plateau].mean()))
        self.assertGreater(float(warmth[plateau].mean()), float(temp[plateau].mean()) + 9.0)

    def test_land_convects_on_its_afternoon_and_the_sea_on_its_mean(self):
        grid, cfg, _elevation, land = _world()
        flat = np.where(land, 0.0, -3200.0)
        warmth = Climate(grid, cfg, flat, land)._convective_warmth(np.full(land.shape, 26.0))
        np.testing.assert_allclose(warmth[land], 26.0 + LAND_AFTERNOON_C)
        np.testing.assert_allclose(warmth[~land], 26.0)

    def test_afternoon_convection_rains_more_of_the_passing_air_on_land(self):
        grid, cfg, elevation, land = _world()
        shape = land.shape
        temp = 27.0 - np.maximum(elevation, 0.0) / 1000.0 * cfg.lapse_rate_c_per_km

        def rain():
            climate = Climate(grid, cfg, elevation, land)
            out = climate.precipitation(np.full(shape, -6.0), np.zeros(shape), temp,
                                        np.where(land, 0.0, 27.0), _wander=[])
            return out, climate._last_moisture_diagnostic["budget"]

        now, budget = rain()
        with mock.patch.object(climate_module, "LAND_AFTERNOON_C", 0.0):
            before, _ = rain()
        area = np.broadcast_to(grid.cell_area_km2, shape)
        on_land = lambda p: float((p * area)[land].sum())  # noqa: E731
        self.assertGreater(on_land(now), on_land(before))
        self.assertLess(abs(budget["closure_residual"]),
                        1e-9 * max(budget["ocean_evaporation"], 1e-30))


class DeepConvergenceTests(unittest.TestCase):
    def test_converging_air_rains_harder_inside_the_hadley_cells_only(self):
        grid, cfg, elevation, land = _world()
        deep = Climate(grid, cfg, elevation, land)._deep_convergence()
        alat = np.abs(grid.lat2d_deg)
        edge = cfg.hadley_edge_deg
        np.testing.assert_allclose(deep[alat < edge - TROPICAL_CONVERGENCE_EDGE_DEG[1]],
                                   TROPICAL_CONVERGENCE_GAIN)
        np.testing.assert_allclose(deep[alat > edge - TROPICAL_CONVERGENCE_EDGE_DEG[0]], 1.0)

    def test_a_wider_hadley_cell_carries_its_deep_convection_further(self):
        gains = []
        for edge in (31.0, 45.0):
            grid, cfg, elevation, land = _world(hadley_edge_deg=edge)
            deep = Climate(grid, cfg, elevation, land)._deep_convergence()
            lat = np.abs(grid.lat2d_deg)
            gains.append(float(deep[(lat > 25.0) & (lat < 30.0)].mean()))
        self.assertAlmostEqual(gains[0], 1.0)
        self.assertAlmostEqual(gains[1], TROPICAL_CONVERGENCE_GAIN)

    def test_the_equatorial_convergence_rains_more_with_the_gain(self):
        grid, cfg, elevation, _land = _world()
        sea = np.zeros(elevation.shape, dtype=bool)
        shape = sea.shape
        lat = grid.lat2d_deg
        # Trades converging on the equator over a warm sea.
        v = -4.0 * np.clip(lat / 15.0, -1.0, 1.0)

        def rain():
            climate = Climate(grid, cfg, np.full(shape, -3200.0), sea)
            return climate.precipitation(np.full(shape, -5.0), v, np.full(shape, 28.0),
                                         np.full(shape, 28.0), _wander=[])

        now = rain()
        with mock.patch.object(climate_module, "TROPICAL_CONVERGENCE_GAIN", 1.0):
            before = rain()
        core = np.abs(lat) < 5.0
        self.assertGreater(float(now[core].mean()), float(before[core].mean()))


if __name__ == "__main__":
    unittest.main()
