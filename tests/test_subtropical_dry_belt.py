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


class SubtropicalAndContinentalRainPhysicsTests(unittest.TestCase):
    def test_subtropical_plateau_does_not_build_a_winter_altitude_anticyclone(self):
        from world.config import CONFIG
        grid = Grid(96, 48, CONFIG.radius_km)
        lat = grid.lat2d_deg
        xx = np.indices((grid.h, grid.w))[1]
        land = (xx >= 30) & (xx < 54) & (np.abs(lat - 30.0) < 5.0)
        cfg = dataclasses.replace(CONFIG, width=grid.w, height=grid.h,
                                  current_iterations=3, heat_transport_passes=2)
        low = Climate(grid, cfg, np.where(land, 50.0, -3200.0), land)
        high = Climate(grid, cfg, np.where(land, 4000.0, -3200.0), land)
        low._precompute_annual()
        high._precompute_annual()
        lapse = cfg.lapse_rate_c_per_km
        base_t = 24.0 - 0.5 * np.abs(lat)
        winter = low.declination(0.0)
        p_low = low.pressure_field(base_t - low.surface_km * lapse, winter, _sea_decl=winter)
        p_high = high.pressure_field(base_t - high.surface_km * lapse, winter, _sea_decl=winter)
        self.assertLess(abs(float(p_high[land].mean()) - float(p_low[land].mean())), 1.0)

    def test_continental_occlusion_decays_deep_inland_and_spares_coasts(self):
        from world.config import CONFIG
        grid = Grid(180, 90, CONFIG.radius_km)
        lat, lon = grid.lat2d_deg, grid.lon2d_deg
        # Eurasia-scale mid-latitude continent (>2,500 km to every open coast)
        land = (lat >= 25.0) & (lat <= 75.0) & (lon >= -45.0) & (lon <= 45.0)
        # Small enclosed sea inside the continent
        inland_sea = (lat >= 46.0) & (lat <= 52.0) & (lon >= -4.0) & (lon <= 4.0)
        land = land & ~inland_sea
        cfg = dataclasses.replace(CONFIG, width=grid.w, height=grid.h)
        climate = Climate(grid, cfg, np.where(land, 200.0, -1000.0), land)
        occl = climate._continental_occlusion()
        coast = land & (np.abs(lon) >= 40.0) & (lat >= 45.0) & (lat <= 55.0)
        interior = land & (np.abs(lon) <= 10.0) & (lat >= 45.0) & (lat <= 55.0)
        self.assertGreater(float(occl[coast].mean()), 0.95)
        self.assertLess(float(occl[interior].mean()), 0.25)
        fetch = climate._open_ocean_fetch_share()
        open_sea = (~land) & (np.abs(lon) > 100.0)
        self.assertGreater(float(fetch[open_sea].mean()), 0.98)
        self.assertLess(float(fetch[inland_sea].mean()), 0.75)

    def test_high_latitude_summer_continentality_is_moderated_while_winter_holds(self):
        from world.config import CONFIG
        grid = Grid(120, 60, CONFIG.radius_km)
        lat, lon = grid.lat2d_deg, grid.lon2d_deg
        land = (lat >= 10.0) & (lat <= 70.0) & (lon >= -40.0) & (lon <= 40.0)
        cfg = dataclasses.replace(CONFIG, width=grid.w, height=grid.h)
        climate = Climate(grid, cfg, np.where(land, 150.0, -3200.0), land)
        climate._precompute_annual()
        summer_d = climate._thermal_damping()
        winter_d = climate._winter_damping()
        high_inland = land & (lat >= 55.0) & (lat <= 65.0) & (np.abs(lon) <= 10.0)
        subtrop_inland = land & (lat >= 18.0) & (lat <= 26.0) & (np.abs(lon) <= 10.0)
        self.assertLess(float(summer_d[high_inland].mean()),
                        0.92 * float(winter_d[high_inland].mean()))
        self.assertAlmostEqual(float(summer_d[subtrop_inland].mean()),
                               float(winter_d[subtrop_inland].mean()), delta=0.02)

    def test_free_divergence_keeps_subtropical_east_coast_under_subsidence(self):
        from world.config import CONFIG
        grid = Grid(144, 72, CONFIG.radius_km)
        lat, lon = grid.lat2d_deg, grid.lon2d_deg
        land = (lat >= 10.0) & (lat <= 35.0) & (lon >= -30.0) & (lon <= 10.0)
        cfg = dataclasses.replace(CONFIG, width=grid.w, height=grid.h)
        climate = Climate(grid, cfg, np.where(land, 50.0, -3200.0), land)
        climate._precompute_annual()
        # Smooth subtropical high ridge centered near 28N
        p = 6.0 * np.exp(-(((np.abs(lat) - 28.0) / 10.0) ** 2))
        barrier = climate._blocking_barrier()
        div_free = climate._free_divergence(p, barrier)
        east_coast = land & (lat >= 18.0) & (lat <= 26.0) & (lon >= 2.0) & (lon <= 10.0)
        self.assertGreater(float(div_free[east_coast].mean()), 0.0)


if __name__ == "__main__":
    unittest.main()
