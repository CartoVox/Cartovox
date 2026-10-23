"""Tropical uplands are heat lows, not standing highs: inside the tropics the
thermal pressure term reads the sea-level-equivalent warmth, and the latent
heat of an earlier solve's rain lowers the pressure where it rains.

Packet: docs/scientific-evidence/tropical-heat-lows-2026-10-23.
"""

import unittest
from dataclasses import replace

import numpy as np

from world.climate import (LATENT_LOW_HPA_PER_MM_DAY, TROPICAL_CONVERGENCE_EDGE_DEG,
                           Climate)
from world.config import CONFIG
from world.sphere import Grid


def _world(patch_lat=0.0, height_m=1500.0, **overrides):
    """An ocean planet with one square of land centred on ``patch_lat``, at
    the coast's height or ``height_m`` up."""
    grid = Grid(96, 48, CONFIG.radius_km)
    lat = grid.lat2d_deg
    xx = np.indices((grid.h, grid.w))[1]
    land = (xx >= 30) & (xx < 54) & (np.abs(lat - patch_lat) < 8.0)
    cfg = replace(CONFIG, width=grid.w, height=grid.h, moisture_iterations=40,
                  current_iterations=3, storm_wander_ms=0.0, heat_transport_passes=2,
                  **overrides)
    low = np.where(land, 50.0, -3200.0)
    high = np.where(land, height_m, -3200.0)
    return grid, cfg, land, low, high


def _climate(grid, cfg, elevation, land):
    climate = Climate(grid, cfg, elevation, land)
    climate._precompute_annual()  # the ground's surface height, ice and all
    return climate


def _pressure(climate, temp, latent=None):
    return climate.pressure_field(temp, 0.0, _sea_decl=0.0, _latent=latent)


class SeaLevelEquivalentPressureTests(unittest.TestCase):
    def _over_patch(self, patch_lat):
        grid, cfg, land, low, high = _world(patch_lat)
        lapse = cfg.lapse_rate_c_per_km
        temp = 27.0 - np.abs(grid.lat2d_deg) * 0.3
        flat = _climate(grid, cfg, low, land)
        raised = _climate(grid, cfg, high, land)
        # The same air over each: the raised ground is colder by its height.
        p_flat = _pressure(flat, temp - flat.surface_km * lapse)
        p_raised = _pressure(raised, temp - raised.surface_km * lapse)
        return float(p_flat[land].mean()), float(p_raised[land].mean())

    def test_an_equatorial_plateau_reads_as_warm_as_the_coast(self):
        flat, raised = self._over_patch(0.0)
        self.assertAlmostEqual(raised, flat, places=6)

    def test_beyond_the_tropics_a_plateau_still_reads_its_own_cold(self):
        flat, raised = self._over_patch(45.0)
        self.assertGreater(raised, flat + 1.0)

    def test_the_lift_is_full_inside_the_hadley_cells_and_gone_beyond(self):
        grid, cfg, land, _low, high = _world(0.0)
        climate = _climate(grid, cfg, high, land)
        lift = climate._sea_level_lift()
        alat = np.abs(grid.lat2d_deg)
        edge = cfg.hadley_edge_deg
        inside = alat < edge - TROPICAL_CONVERGENCE_EDGE_DEG[1]
        np.testing.assert_allclose(lift[inside],
                                   (climate.surface_km * cfg.lapse_rate_c_per_km)[inside])
        np.testing.assert_allclose(lift[alat > edge - TROPICAL_CONVERGENCE_EDGE_DEG[0]], 0.0)


class LatentLowTests(unittest.TestCase):
    def _rain(self, grid, spot_lat, spot_mm=4000.0, rest_mm=1000.0):
        lat = grid.lat2d_deg
        xx = np.indices((grid.h, grid.w))[1]
        rain = np.full(lat.shape, rest_mm)
        spot = (xx >= 30) & (xx < 54) & (np.abs(lat - spot_lat) < 5.0)
        return np.where(spot, spot_mm, rain), spot

    def test_no_earlier_rain_no_latent_low(self):
        grid, cfg, land, low, _high = _world()
        self.assertIsNone(Climate(grid, cfg, low, land)._latent_low(None))

    def test_rain_even_along_each_latitude_makes_no_low(self):
        grid, cfg, land, low, _high = _world()
        rain = np.broadcast_to(2000.0 * np.cos(np.deg2rad(grid.lat2d_deg)), land.shape)
        latent = Climate(grid, cfg, low, land)._latent_low(rain)
        np.testing.assert_allclose(latent, 0.0, atol=1e-12)

    def test_an_equatorial_wet_spot_is_a_low_and_its_dry_rest_no_high(self):
        grid, cfg, land, low, _high = _world()
        climate = _climate(grid, cfg, low, land)
        rain, spot = self._rain(grid, 0.0)
        latent = climate._latent_low(rain)
        self.assertGreaterEqual(float(latent.min()), 0.0)
        # About 3 mm a day above the latitude's mean, spread at the scale
        # sea-level pressure is resolved at.
        self.assertGreater(float(latent[spot].mean()), 0.5 * LATENT_LOW_HPA_PER_MM_DAY)
        temp = 27.0 - np.abs(grid.lat2d_deg) * 0.3
        before = _pressure(climate, temp)
        after = _pressure(climate, temp, latent)
        self.assertLess(float(after[spot].mean()), float(before[spot].mean()) - 0.3)

    def test_the_low_is_trapped_near_the_equator(self):
        grid, cfg, land, low, _high = _world()
        rain, _spot = self._rain(grid, 30.0)
        latent = Climate(grid, cfg, low, land)._latent_low(rain)
        np.testing.assert_allclose(latent[np.abs(grid.lat2d_deg) > 22.0], 0.0, atol=1e-12)

    def test_a_slower_planet_traps_it_further_out(self):
        reach = []
        for day in (24.0, 96.0):
            grid, cfg, land, low, _high = _world(day_length_hours=day)
            rain, spot = self._rain(grid, 16.0)
            latent = Climate(grid, cfg, low, land)._latent_low(rain)
            reach.append(float(latent[spot].mean()))
        self.assertGreater(reach[1], 2.0 * reach[0])


class HandOverTests(unittest.TestCase):
    def test_the_final_solve_reads_the_first_solves_rain_in_its_pressure(self):
        from world.soil_water import climate_evaporation
        grid = Grid(48, 24, CONFIG.radius_km)
        xx = np.indices((grid.h, grid.w))[1]
        land = (xx >= 16) & (xx < 32)
        elevation = np.where(land, 300.0, -3200.0)
        cfg = replace(CONFIG, width=grid.w, height=grid.h, moisture_iterations=30,
                      current_iterations=3, storm_wander_ms=0.0, heat_transport_passes=2)
        first = Climate(grid, cfg, elevation, land).run()
        handover = climate_evaporation(grid, cfg, first, land)
        np.testing.assert_array_equal(handover["rain_mm"], first.precip_annual)
        with_rain = Climate(grid, cfg, elevation, land).run(
            warm_start=first.moisture_states(), land_evaporation=handover)
        without = Climate(grid, cfg, elevation, land).run(
            warm_start=first.moisture_states(),
            land_evaporation={k: v for k, v in handover.items() if k != "rain_mm"})
        name = cfg.seasons[1]
        self.assertFalse(np.array_equal(with_rain.seasons[name]["pressure"],
                                        without.seasons[name]["pressure"]))


if __name__ == "__main__":
    unittest.main()
