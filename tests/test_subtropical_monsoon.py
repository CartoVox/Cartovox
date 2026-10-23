"""The summer monsoon trough: off the equator the latent heat of a season's
rain draws in a low of its own, and a first solve, which has no rain yet,
reads the land's summer heating in its place.

Packet: docs/scientific-evidence/subtropical-monsoon-2026-10-23.
"""

import unittest
from dataclasses import replace

import numpy as np

from world.climate import MONSOON_LATENT_HPA_PER_MM_DAY, MONSOON_TROUGH_POLEWARD_DEG, Climate
from world.config import CONFIG
from world.sphere import Grid


def _world(patch_lat=20.0, **overrides):
    """An ocean planet with one square of low land centred on ``patch_lat``."""
    grid = Grid(96, 48, CONFIG.radius_km)
    lat = grid.lat2d_deg
    xx = np.indices((grid.h, grid.w))[1]
    land = (xx >= 30) & (xx < 54) & (np.abs(lat - patch_lat) < 8.0)
    cfg = replace(CONFIG, width=grid.w, height=grid.h, moisture_iterations=40,
                  current_iterations=3, storm_wander_ms=0.0, heat_transport_passes=2,
                  **overrides)
    climate = Climate(grid, cfg, np.where(land, 50.0, -3200.0), land)
    climate._precompute_annual()
    return grid, cfg, land, climate


def _season_rain(grid, spot_lat, spot_mm=4000.0, rest_mm=1000.0):
    lat = grid.lat2d_deg
    xx = np.indices((grid.h, grid.w))[1]
    spot = (xx >= 30) & (xx < 54) & (np.abs(lat - spot_lat) < 5.0)
    return {"midsummer": np.where(spot, spot_mm, rest_mm)}, spot


class MonsoonLatentTests(unittest.TestCase):
    def test_no_earlier_rain_no_monsoon_low(self):
        _grid, _cfg, _land, climate = _world()
        self.assertIsNone(climate._monsoon_latent(None))
        self.assertIsNone(climate._monsoon_latent({}))

    def test_rain_even_along_each_latitude_makes_no_low(self):
        grid, _cfg, _land, climate = _world()
        rain = {"midsummer": np.broadcast_to(
            2000.0 * np.cos(np.deg2rad(grid.lat2d_deg)), grid.lat2d_deg.shape)}
        np.testing.assert_allclose(climate._monsoon_latent(rain)["midsummer"], 0.0,
                                   atol=1e-12)

    def test_a_subtropical_wet_season_is_a_low_and_its_dry_rest_no_high(self):
        grid, _cfg, _land, climate = _world()
        rain, spot = _season_rain(grid, 20.0)
        low = climate._monsoon_latent(rain)["midsummer"]
        self.assertGreaterEqual(float(low.min()), 0.0)
        # About 3 mm a day above the latitude's mean, spread at the scale
        # sea-level pressure is resolved at.
        self.assertGreater(float(low[spot].mean()), 0.5 * MONSOON_LATENT_HPA_PER_MM_DAY)

    def test_within_the_equatorial_rossby_radius_the_year_stands(self):
        # The equatorial latent low reads the year there; the monsoon's
        # season is read only beyond (c / beta)^1/2: 11.3° on Earth, 12.0°
        # on the default planet (6,100 km, a 26-hour day).
        grid, _cfg, _land, climate = _world()
        self.assertAlmostEqual(climate._wave_length_deg(), 12.0, delta=0.05)
        rain, _spot = _season_rain(grid, 0.0)
        low = climate._monsoon_latent(rain)["midsummer"]
        alat = np.abs(grid.lat2d_deg)
        self.assertLess(float(low[alat < 3.0].max()), 0.05 * float(
            climate._monsoon_latent(_season_rain(grid, 20.0)[0])["midsummer"].max()))

    def test_it_fades_out_across_the_hadley_edge(self):
        grid, cfg, _land, climate = _world()
        rain, _spot = _season_rain(grid, 40.0)
        window = climate._monsoon_edge()
        alat = np.abs(grid.lat2d_deg)
        np.testing.assert_allclose(
            window[alat > cfg.hadley_edge_deg + MONSOON_TROUGH_POLEWARD_DEG[1]], 0.0)
        np.testing.assert_allclose(
            window[alat < cfg.hadley_edge_deg + MONSOON_TROUGH_POLEWARD_DEG[0]], 1.0)


class FirstSolveTroughTests(unittest.TestCase):
    def _heating(self, grid, kelvin):
        return np.full(grid.lat2d_deg.shape, float(kelvin))

    def test_hot_subtropical_land_is_a_low_and_cool_land_nothing(self):
        grid, _cfg, land, climate = _world(20.0)
        hot = climate._monsoon_trough(self._heating(grid, 5.0))
        cold = climate._monsoon_trough(self._heating(grid, -5.0))
        self.assertGreater(float(hot[land].mean()), 2.0)
        np.testing.assert_allclose(cold, 0.0)

    def test_equatorial_land_draws_none(self):
        # Inside the equatorial trapping the latent low stands instead.
        grid, _cfg, land, climate = _world(0.0)
        _grid, _cfg, sub_land, subtropical = _world(20.0)
        heating = self._heating(grid, 5.0)
        self.assertLess(float(climate._monsoon_trough(heating)[land].mean()),
                        0.1 * float(subtropical._monsoon_trough(heating)[sub_land].mean()))

    def test_heated_sea_draws_as_the_thermal_term_weights_it(self):
        grid, cfg, _land, _climate = _world(20.0)
        shape = grid.lat2d_deg.shape
        sea = Climate(grid, cfg, np.full(shape, -3200.0), np.zeros(shape, dtype=bool))
        ground = Climate(grid, cfg, np.full(shape, 50.0), np.ones(shape, dtype=bool))
        heating = self._heating(grid, 5.0)
        band = np.abs(np.abs(grid.lat2d_deg) - 22.0) < 3.0
        ratio = (float(sea._monsoon_trough(heating)[band].mean())
                 / float(ground._monsoon_trough(heating)[band].mean()))
        self.assertAlmostEqual(ratio, float(sea._thermal_pressure_weight()[band].mean()),
                               places=6)

    def test_the_pressure_reads_an_earlier_solves_rain_in_its_place(self):
        grid, _cfg, land, climate = _world(20.0)
        temp = climate.base_temperature(climate.declination(0.5), 0.5)
        zero = np.zeros(grid.lat2d_deg.shape)
        standing = climate.pressure_field(temp, climate.declination(0.5), _sea_decl=0.0)
        read = climate.pressure_field(temp, climate.declination(0.5), _sea_decl=0.0,
                                      _monsoon=zero)
        north = grid.lat2d_deg > 0.0
        # The land's summer heating made a low; a season's rain that made
        # none leaves the zonal bands and the thermal term alone.
        self.assertLess(float(standing[land & north].mean()),
                        float(read[land & north].mean()) - 0.5)


class HandOverTests(unittest.TestCase):
    def test_the_final_solve_reads_the_first_solves_seasons(self):
        from world.soil_water import climate_evaporation
        grid = Grid(48, 24, CONFIG.radius_km)
        lat = grid.lat2d_deg
        xx = np.indices((grid.h, grid.w))[1]
        land = (xx >= 16) & (xx < 32) & (np.abs(lat) < 35.0)
        elevation = np.where(land, 300.0, -3200.0)
        cfg = replace(CONFIG, width=grid.w, height=grid.h, moisture_iterations=30,
                      current_iterations=3, storm_wander_ms=0.0, heat_transport_passes=2)
        first = Climate(grid, cfg, elevation, land).run()
        handover = climate_evaporation(grid, cfg, first, land)
        for name in cfg.seasons:
            np.testing.assert_allclose(handover["season_rain_mm"][name],
                                       first.seasons[name]["precip_mm"], rtol=1e-6)
        with_rain = Climate(grid, cfg, elevation, land).run(
            warm_start=first.moisture_states(), land_evaporation=handover)
        without = Climate(grid, cfg, elevation, land).run(
            warm_start=first.moisture_states(),
            land_evaporation={k: v for k, v in handover.items() if k != "season_rain_mm"})
        name = cfg.seasons[2]
        self.assertFalse(np.array_equal(with_rain.seasons[name]["pressure"],
                                        without.seasons[name]["pressure"]))


if __name__ == "__main__":
    unittest.main()
