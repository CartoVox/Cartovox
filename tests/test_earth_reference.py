"""The Earth comparison in the health report: when it runs and what it reads."""

import dataclasses
import unittest
from unittest import mock

import numpy as np

from world import earth_reference
from world.config import CONFIG
from world.health import build_simulation_health
from world.presets import get_preset_config
from world.sphere import Grid
from world import tectonics as tectonics_module
from world.tectonics import Tectonics


def earthlike_rain(lat_deg):
    """A zonal rain profile shaped like GPCP's: ITCZ, dry belts, storm tracks."""
    a = np.abs(lat_deg)
    return (450.0 + 1700.0 * np.exp(-(((lat_deg - 5.0) / 9.0) ** 2))
            - 250.0 * np.exp(-(((a - 25.0) / 7.0) ** 2))
            + 550.0 * np.exp(-(((a - 48.0) / 9.0) ** 2))
            - 300.0 * smooth_step(60.0, 85.0, a))


def smooth_step(low, high, x):
    t = np.clip((x - low) / (high - low), 0.0, 1.0)
    return t * t * (3.0 - 2.0 * t)


class EarthlikeGateTests(unittest.TestCase):
    def test_the_default_planet_is_compared_with_any_land_or_solver_settings(self):
        self.assertTrue(earth_reference.is_earthlike(CONFIG))
        self.assertTrue(earth_reference.is_earthlike(get_preset_config("pangaea")))
        quick = dataclasses.replace(CONFIG, width=720, height=360,
                                    moisture_iterations=140, current_iterations=500)
        self.assertTrue(earth_reference.is_earthlike(quick))

    def test_another_planet_is_not(self):
        for preset in ("ice_age", "dim_star", "thin_cold", "slow_rotator",
                       "young_violent", "greenhouse_ocean", "high_obliquity",
                       "eccentric_orbit", "great_moon", "tropical"):
            with self.subTest(preset=preset):
                self.assertFalse(earth_reference.is_earthlike(get_preset_config(preset)))
        self.assertFalse(earth_reference.is_earthlike(None))


class ComparisonTests(unittest.TestCase):
    def setUp(self):
        self.grid = Grid(144, 72, CONFIG.radius_km)
        lat = self.grid.lat2d_deg
        lon = np.rad2deg(self.grid.lon2d)
        # A band of land a third of the way round, at every latitude.
        self.land = (lon > -60.0) & (lon < 60.0)
        self.elevation = np.where(
            self.land, 250.0 + 2600.0 * np.exp(-((lon / 18.0) ** 2)), -3800.0)
        self.rain = earthlike_rain(lat)

    def test_an_earthlike_rain_profile_reads_as_earths(self):
        zonal = earth_reference.zonal_rain_features(
            self.grid.lat2d_deg, self.rain,
            np.broadcast_to(self.grid.cell_area_km2, self.rain.shape))
        self.assertLessEqual(abs(zonal["itcz_lat"]), 10.0)
        for side in ("north", "south"):
            self.assertTrue(20.0 <= abs(zonal[f"subtropical_min_{side}_lat"]) <= 30.0)
            self.assertTrue(40.0 <= abs(zonal[f"midlatitude_max_{side}_lat"]) <= 60.0)
            self.assertTrue(zonal[f"storm_track_wetter_{side}"])

    def test_rain_falling_away_from_the_equator_has_no_storm_track(self):
        lat = self.grid.lat2d_deg
        rain = 3000.0 * np.exp(-((lat / 25.0) ** 2)) + 100.0
        zonal = earth_reference.zonal_rain_features(
            lat, rain, np.broadcast_to(self.grid.cell_area_km2, rain.shape))
        self.assertIsNone(zonal["midlatitude_max_north_lat"])
        self.assertIsNone(zonal["storm_track_wetter_south"])

    def test_numbers_are_shares_and_the_curve_falls(self):
        numbers = earth_reference.compare(self.grid, {
            "land": self.land, "elevation": self.elevation,
            "precip_annual": self.rain})
        self.assertAlmostEqual(numbers["land_fraction"], 1.0 / 3.0, delta=0.02)
        above = numbers["land_above"]
        self.assertGreaterEqual(above[1000], above[2000])
        self.assertGreaterEqual(above[2000], above[5000])
        self.assertEqual(above[5000], 0.0)
        self.assertTrue(0.0 <= numbers["dry_land_share"] <= 1.0)

    def test_health_rows_are_information_and_cost_nothing(self):
        def report(cfg):
            return build_simulation_health(
                self.grid, cfg, elevation=self.elevation, land=self.land,
                arrays={"precip_annual": self.rain})

        earth = report(CONFIG)
        other = report(get_preset_config("dim_star"))
        rows = [c for c in earth["checks"] if c["system"] == earth_reference.SYSTEM]
        self.assertEqual({c["id"] for c in rows},
                         {"earth.land_fraction", "earth.hypsometry",
                          "earth.zonal_rain", "earth.dry_land"})
        self.assertTrue(all(c["status"] == "info" for c in rows))
        self.assertTrue(all(c["score_effect"] == 0 for c in rows))
        self.assertTrue(all(c["evidence"].get("source") for c in rows))
        self.assertFalse([c for c in other["checks"]
                          if c["system"] == earth_reference.SYSTEM])
        with mock.patch.object(earth_reference, "is_earthlike", return_value=False):
            plain = report(CONFIG)
        self.assertEqual(earth["score"], plain["score"])
        self.assertEqual(earth["status"], plain["status"])


class GeneratedWorldTests(unittest.TestCase):
    def test_an_earthlike_relief_sits_near_earths_curve(self):
        # A-29: an orogen's mean is held near Tibet's, so only summits stand
        # above 5 km. Before, 3.5% of the land did at this grid (Earth 0.5%).
        above_5, land = [], []
        for seed in (1, 2, 3):
            cfg = dataclasses.replace(CONFIG, seed=seed, width=180, height=90)
            grid = Grid(180, 90, cfg.radius_km)
            tectonics = Tectonics(grid, cfg, np.random.default_rng(seed))
            elevation = tectonics.run()
            numbers = earth_reference.compare(
                grid, {"land": elevation > 0.0, "elevation": elevation})
            above = numbers["land_above"]
            self.assertGreater(above[1000], above[2000])
            self.assertGreater(above[2000], above[5000])
            above_5.append(above[5000])
            land.append(numbers["land_fraction"])
        self.assertLess(float(np.mean(above_5)), 0.02)
        self.assertAlmostEqual(float(np.mean(land)), cfg.target_land_fraction, delta=0.01)

    def test_uplands_fill_the_band_between_one_and_two_km(self):
        # Earth's land: about 20% between 1 and 2 km, 10% above 2 km. Before
        # the interior swells, at this grid, 12.7% against 18.1%: continents
        # went from coastal plain to mountain belt (upland-band-2026-10-15).
        band, high = [], []
        for seed in (1, 2, 3):
            cfg = dataclasses.replace(CONFIG, seed=seed, width=180, height=90)
            grid = Grid(180, 90, cfg.radius_km)
            elevation = Tectonics(grid, cfg, np.random.default_rng(seed)).run()
            above = earth_reference.compare(
                grid, {"land": elevation > 0.0, "elevation": elevation})["land_above"]
            band.append(above[1000] - above[2000])
            high.append(above[2000])
        self.assertGreater(float(np.mean(band)), float(np.mean(high)))

    def test_swells_lift_land_and_leave_the_sea_alone(self):
        cfg = dataclasses.replace(CONFIG, seed=2, width=180, height=90)
        grid = Grid(180, 90, cfg.radius_km)
        lifted = Tectonics(grid, cfg, np.random.default_rng(2))
        with_swells = lifted.run()
        with mock.patch.object(tectonics_module, "CONTINENTAL_SWELL_M", 0.0):
            flat = Tectonics(grid, cfg, np.random.default_rng(2))
            without = flat.run()
        from world.sea_basins import water_components
        labels, areas = water_components(grid, without <= 0.0)
        ocean = labels == 0
        np.testing.assert_array_equal(with_swells[ocean], without[ocean])
        self.assertFalse(np.any(lifted.land & ~flat.land & ocean))
        # Land gained is only enclosed water the swell rode up: shallow, or
        # too small to hold the swell back whole (``_swell_fade``; a polar
        # sea of a few narrow cells is small).
        gained = lifted.land & ~flat.land
        deepest = np.zeros(labels.max() + 1)
        np.minimum.at(deepest, labels[labels >= 0], without[labels >= 0])
        rode = ((deepest > -tectonics_module.SWELL_WATER_DEPTH_M[1])
                | (areas < tectonics_module.SWELL_WATER_AREA_KM2[1]))
        self.assertTrue(np.all(rode[labels[gained]]))
        self.assertTrue(np.all(with_swells >= without))
        self.assertGreater(float((with_swells > 1000.0).sum()),
                           float((without > 1000.0).sum()))

    def test_a_few_metres_of_sea_level_move_a_shallow_seas_shore_a_few_metres(self):
        # swell-taper-2026-10-30: a three-cell inland sea 0-9 m deep drained
        # when the sea fell a few metres, and its shore took +623 m of swell.
        grid = Grid(180, 90, 6371.0)
        elev = np.full((90, 180), -3000.0)
        elev[25:65, 40:140] = 400.0
        elev[44:46, 89:91] = -9.0
        elev[44, 91] = -4.0
        me = mock.Mock(grid=grid)
        swell = np.full_like(elev, 1000.0)
        lifts = [swell * Tectonics._swell_fade(me, elev, level)
                 for level in np.arange(-10.0, 12.0, 2.0)]
        shore = np.zeros_like(elev, dtype=bool)
        shore[41:49, 86:95] = True
        jump = max(float(np.abs(b - a)[shore].max()) for a, b in zip(lifts, lifts[1:]))
        self.assertLess(jump, 1.0)
        # The ocean's own coast still ends the swell in a coastal plain.
        self.assertTrue(np.all(lifts[5][:, :40] == 0.0))
        self.assertLess(float(lifts[5][45, 40]), 500.0)
        self.assertEqual(float(lifts[5][45, 90]), 1000.0)


if __name__ == "__main__":
    unittest.main()
