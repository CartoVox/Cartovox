"""The rain belts sit at Earth's latitudes, and the sea evaporates into its
near-surface air.

Before, the subtropical ridge rode the ITCZ (and its land boost), standing at
19-21° in winter, so the winter westerlies' storms rained on the subtropics,
the driest belt sat at 17.5° and only a tenth of subtropical land was desert;
and the sea evaporated into the column the rain had drained, so it evaporated
hardest under the ITCZ and the ITCZ rained near 2,700 mm (packet
docs/scientific-evidence/earth-rain-2-2026-10-16).

Then the frontal lift ended with the westerlies at the subpolar trough, the
polar sea evaporated under its ice as open water at -2 °C, cold land returned
little of its rain, the storm tracks wrung their air out in a day and a half
and the ITCZ sat on the equator at both equinoxes: poleward of 60° got half of
Earth's rain, the storm track peaked at 40-45° and 10-15° was dry (packet
docs/scientific-evidence/earth-rain-3-2026-10-16).

Then the tropics rained only as far as the ITCZ's own convergence reached and
the winter fronts stopped at the westerlies' edge, so the subtropical margins
were too dry and the sea too dry against the land; and a few cells of
seasonal-mean wind near 30 m/s set the moisture transport's step count
(packet docs/scientific-evidence/earth-rain-4-2026-10-16).

Then the summer ridge was as strong as the winter one, so the summer
subtropics stayed under winter's sinking air, and the easterly waves rained
inside the ITCZ's own convergence, which then fell a tenth under Earth's
(packet docs/scientific-evidence/earth-rain-5-2026-10-17).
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

    def test_the_storms_rain_past_the_subpolar_trough(self):
        # Main: 267 mm poleward of 60°, 217 at 65-75°, 183 on the land.
        self.assertGreater(_folded(self.grid, self.rain, 60.0, 90.0), 330.0)
        self.assertGreater(_folded(self.grid, self.rain, 65.0, 75.0), 330.0)
        self.assertGreater(_folded(self.grid, self.rain, 60.0, 90.0, self.land), 250.0)

    def test_the_storm_track_belt_is_broad(self):
        # Main: 40-45° got 1.75 times the rain of 50-60°; Earth about 1.05.
        ratio = (_folded(self.grid, self.rain, 40.0, 45.0)
                 / _folded(self.grid, self.rain, 50.0, 60.0))
        self.assertLess(ratio, 1.6)

    def test_cold_land_evaporates_a_share_of_its_rain(self):
        # Main: 0.20 poleward of 55°; Earth's boreal and tundra land 0.4-0.6.
        land = self.land
        share = (_folded(self.grid, self.climate.land_evapotranspiration_mm,
                         55.0, 90.0, land)
                 / _folded(self.grid, self.rain, 55.0, 90.0, land))
        self.assertGreater(share, 0.28)

    def test_the_summer_rains_reach_the_tropical_margin(self):
        # Main: 962 mm at 10-15°; Earth about 1,500 at this calibration.
        self.assertGreater(_folded(self.grid, self.rain, 10.0, 15.0), 1030.0)

    def test_tropical_disturbances_rain_beyond_the_itcz(self):
        # Before easterly waves and tropical cyclones: 1,082 mm at 10-15° and
        # 548 at 15-20° on this world; Earth about 1,550 and 1,060. The
        # fronts' 400 km trail (v1-climate) took 1,304 to 1,297: the subtropics'
        # gain comes out of the planet's fixed total.
        self.assertGreater(_folded(self.grid, self.rain, 10.0, 15.0), 1290.0)
        self.assertGreater(_folded(self.grid, self.rain, 15.0, 20.0), 680.0)

    def test_the_summer_subtropics_get_their_rain(self):
        # Before: 25-35° rained 0.96 as hard in summer as in winter on this
        # world (Earth about 0.9-1.0 zonally, much more on the east coasts).
        lat = self.grid.lat2d_deg
        seasons = self.climate.seasons
        north = lat > 0
        summer = np.where(north, seasons["midsummer"]["precip_mm"],
                          seasons["midwinter"]["precip_mm"])
        winter = np.where(north, seasons["midwinter"]["precip_mm"],
                          seasons["midsummer"]["precip_mm"])
        self.assertGreater(_folded(self.grid, summer, 25.0, 35.0),
                           1.05 * _folded(self.grid, winter, 25.0, 35.0))

    def test_the_waves_leave_the_itcz_its_moisture(self):
        # Before: the ITCZ band peaked at 2,121 mm and equatorial land got
        # 1,252 on this world.
        peak = max(_folded(self.grid, self.rain, low, low + 5.0)
                   for low in (0.0, 5.0, 10.0))
        self.assertGreater(peak, 2160.0)
        self.assertGreater(_folded(self.grid, self.rain, 0.0, 5.0, self.land), 1290.0)

    def test_the_land_is_drier_than_the_sea(self):
        # Before: land rain 0.69 of sea rain on this world (0.86 on the
        # 720 x 360 Balanced worlds); Earth about 0.7-0.75. Since the
        # moisture's carrier turns less across the isobars than the 10 m wind
        # and the trades carry the sea's water into the deep interiors
        # (docs/scientific-evidence/interior-rain-2026-11-06), 0.653 here
        # (0.631 before) and 0.85 on those worlds (0.835). Since the slopes
        # condense against the large-scale descent only and the air climbs
        # onto the land it rises to (packet
        # docs/scientific-evidence/windward-slopes-2026-11-12), 0.671 here
        # (0.658 before): the ceiling is Earth's lower bound.
        area = np.broadcast_to(self.grid.cell_area_km2, self.rain.shape)
        land = np.average(self.rain[self.land], weights=area[self.land])
        sea = np.average(self.rain[~self.land], weights=area[~self.land])
        self.assertLess(land / sea, 0.70)


class SeaIceTests(unittest.TestCase):
    def setUp(self):
        from world.config import CONFIG
        self.grid = Grid(72, 36, CONFIG.radius_km)
        self.cfg = dataclasses.replace(CONFIG, width=72, height=36,
                                       moisture_iterations=12, storm_wander_ms=0)
        self.climate = Climate(self.grid, self.cfg, np.full((36, 72), -3000.0),
                               np.zeros((36, 72), bool))
        self.climate._precompute_annual()

    def _evaporation(self, sea_c):
        lat = self.grid.lat2d_deg
        u = np.full(lat.shape, 5.0)
        v = np.zeros(lat.shape)
        temp = np.full(lat.shape, float(sea_c))
        self.climate.precipitation(u, v, temp, temp.copy())
        return float(self.climate._last_moisture_diagnostic["evaporation_raw"].sum())

    def test_sea_under_ice_hardly_evaporates(self):
        # Clipped to -2 °C, a sea at -25 °C evaporated as open water does
        # (0.93 of it here); the ice sublimates at its own temperature.
        open_water = self._evaporation(-1.0)
        frozen = self._evaporation(-25.0)
        self.assertLess(frozen, 0.25 * open_water)

    def test_the_storms_carry_their_lift_poleward_only(self):
        lat = self.grid.lat2d_deg
        storm = np.where(np.abs(np.abs(lat) - 45.0) < 3.0, 0.5, 0.0)
        carried = self.climate._storm_drift(storm)
        self.assertTrue(np.all(carried >= storm))
        self.assertTrue(np.all(carried[np.abs(lat) < 42.0] == 0.0))
        at_65 = carried[np.abs(np.abs(lat) - 65.0) < 2.5]
        self.assertTrue(np.all((at_65 > 0.05) & (at_65 < 0.5)))
        np.testing.assert_array_equal(carried, carried[::-1])

    def test_the_fronts_trail_equatorward_of_the_storms(self):
        from world.climate import FRONT_TRAIL_KM
        lat = self.grid.lat2d_deg
        storm = np.where(np.abs(np.abs(lat) - 45.0) < 3.0, 0.5, 0.0)
        trailed = self.climate._storm_drift(storm, FRONT_TRAIL_KM,
                                            equatorward=True)
        self.assertTrue(np.all(trailed >= storm))
        self.assertTrue(np.all(trailed[np.abs(lat) > 48.0] == 0.0))
        at_37 = trailed[np.abs(np.abs(lat) - 37.5) < 2.5]
        self.assertTrue(np.all((at_37 > 0.0) & (at_37 < 0.25)))
        np.testing.assert_array_equal(trailed, trailed[::-1])

    def test_the_moisture_carrier_has_a_top_speed(self):
        from world.climate import MOISTURE_CARRIER_MAX_MS
        from world.moisture_transport import projected_sampler
        lat = self.grid.lat2d_deg
        calm = np.full(lat.shape, 0.8 * MOISTURE_CARRIER_MAX_MS)
        none = np.zeros(lat.shape)
        # Under the cap the carrier is the plain projected flow, bit for bit.
        field = np.cos(np.deg2rad(lat)) + 0.1 * np.sin(np.deg2rad(4 * lat))
        np.testing.assert_array_equal(
            self.climate._moisture_advection_sampler(calm, none, 3.0e4)(field),
            projected_sampler(self.grid, calm, none, 3.0e4)(field))
        # Over it, a gale is carried at the cap and takes the cap's substeps.
        capped = self.climate._moisture_advection_sampler(
            np.full(lat.shape, MOISTURE_CARRIER_MAX_MS), none, 3.0e4)
        gale = self.climate._moisture_advection_sampler(
            np.full(lat.shape, 2.0 * MOISTURE_CARRIER_MAX_MS), none, 3.0e4)
        np.testing.assert_array_equal(capped(field), gale(field))
        self.assertEqual(capped.diagnostics["cfl_substeps"],
                         gale.diagnostics["cfl_substeps"])

    def test_the_summer_ridge_is_weaker_than_the_winter_one(self):
        lat = self.grid.lat2d_deg
        temp = 28.0 - 0.4 * np.abs(lat)
        north = (lat[:, 0] > 20.0) & (lat[:, 0] < 45.0)
        ridge = {}
        for name, phase in (("summer", 0.5), ("winter", 0.0)):
            decl = self.climate.declination(phase)
            column = self.climate.pressure_field(temp, decl, _sea_decl=decl).mean(axis=1)
            ridge[name] = float(column[north].max())
        self.assertGreater(np.rad2deg(self.climate.declination(0.5)), 0.0)
        self.assertLess(ridge["summer"], ridge["winter"] - 1.5)

    def test_the_sea_trough_runs_behind_the_sun(self):
        from world.climate import ITCZ_SEA_LAG_YEARS
        lat = self.grid.lat2d_deg
        temp = 28.0 - 0.4 * np.abs(lat)
        spring = 0.25  # the northern spring equinox: the sun on the equator
        pressure = self.climate.pressure_field(
            temp, self.climate.declination(spring),
            _sea_decl=self.climate.declination(spring - ITCZ_SEA_LAG_YEARS))
        column = pressure.mean(axis=1)
        tropics = np.abs(lat[:, 0]) < 20.0
        trough = float(lat[:, 0][tropics][np.argmin(column[tropics])])
        self.assertLess(trough, -1.0, "the sea's ITCZ is still south in March")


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
