"""The solved tide (world/tide_solver.py) against what can be known exactly.

* A long narrow gulf with no rotation is a standing wave: the tide at the
  head is the mouth's divided by cos(kL), and the analytic profile
  cos(kx)/cos(kL) is matched along the gulf.
* A rotating rectangular gulf is Taylor's problem (1921): amphidromes on its
  centreline, the first about a quarter wavelength from the head, the next
  half a wavelength on, turning anticlockwise in the north and clockwise in
  the south.
* A sheet that wraps north to south (a doughnut) is solved exactly too.
* Earth's own numbers give the tables' equilibrium amplitudes and periods
  without reading a table.
* The answer is a cache beside the world; the saved world is never written.
"""

import hashlib
import json
import math
import os
import tempfile
import unittest

import numpy as np

from world import tide_solver as ts
from world.config import PlanetConfig

M2_OMEGA = 2.0 * math.pi / (12.4206 * 3600.0)


def channel(width=60, height=9, depth=50.0, length=600e3, f=0.0, wrap_y=False,
            open_mouth=True):
    dx = length / width
    open_ = np.zeros((height, width), dtype=bool)
    if open_mouth:
        open_[:, -1] = True
    return ts.Basin(
        kind="plane", depth=np.full((height, width), depth),
        sea=np.ones((height, width), dtype=bool), open=open_,
        dx=np.full((height, width), dx), dy=dx, dx_v=np.full((height, width), dx),
        f=np.full((height, width), f), wrap_x=False, wrap_y=wrap_y,
        x=(np.arange(width) + 0.5) * dx,
        y=dx * height / 2.0 - (np.arange(height) + 0.5) * dx,
        rows_of=np.arange(height), cols_of=np.arange(width),
        world_shape=(height, width), gravity=9.81)


class Frictionless(unittest.TestCase):
    def setUp(self):
        self.drag = (ts.BOTTOM_DRAG, ts.DEEP_DRAG)
        ts.BOTTOM_DRAG, ts.DEEP_DRAG = 0.0, 1e-9

    def tearDown(self):
        ts.BOTTOM_DRAG, ts.DEEP_DRAG = self.drag

    def test_a_gulf_without_rotation_is_the_analytic_standing_wave(self):
        basin = channel()
        forcing = np.ones(basin.shape, dtype=complex)
        zeta = ts.solve_frequency(basin, forcing, M2_OMEGA)
        self.assertLess(ts.residual(basin, forcing, M2_OMEGA, zeta), 1e-10)
        speed = math.sqrt(9.81 * (1.0 - ts.SAL_SHARE) * 50.0)
        k = M2_OMEGA / speed
        x = basin.x
        exact = np.cos(k * x) / np.cos(k * x[-1]) / (1.0 - ts.SAL_SHARE)
        error = np.max(np.abs(zeta[4] - exact)) / np.max(np.abs(exact))
        self.assertLess(error, 0.005)
        # Every row is the same wave: no rotation, no cross-gulf slope.
        self.assertLess(float(np.ptp(np.abs(zeta), axis=0).max()), 1e-9)

    def test_taylors_gulf_turns_round_amphidromes_on_its_centreline(self):
        width, height, length = 120, 40, 1200e3
        speed = math.sqrt(9.81 * (1.0 - ts.SAL_SHARE) * 50.0)
        wavelength = speed * 2.0 * math.pi / M2_OMEGA
        for f, sense in ((1e-4, 1), (-1e-4, -1)):
            basin = channel(width, height, 50.0, length, f=f)
            forcing = np.ones(basin.shape, dtype=complex)
            zeta = ts.solve_frequency(basin, forcing, M2_OMEGA)
            tide = ts.Constituent("M2", 2, M2_OMEGA, 1.0, 0.0, "moon", True, "M2")
            points = sorted(ts.amphidromes(ts.TideSolution(basin, [tide], {"M2": zeta})),
                            key=lambda p: p["x"])
            self.assertGreaterEqual(len(points), 2)
            for point in points:
                self.assertEqual(point["sense"], sense)
                self.assertLess(abs(point["y"]), length / width)       # on the centreline
            # Taylor's first amphidrome sits a little inside a quarter wave
            # of the head; the next half a wave on.
            self.assertAlmostEqual(points[0]["x"] / (wavelength / 4.0), 1.0, delta=0.15)
            self.assertAlmostEqual((points[1]["x"] - points[0]["x"]) / (wavelength / 2.0),
                                   1.0, delta=0.1)

    def test_friction_pushes_the_amphidromes_toward_the_reflected_waves_coast(self):
        ts.BOTTOM_DRAG = 2.5e-3
        basin = channel(120, 40, 50.0, 1200e3, f=1e-4)
        zeta = ts.solve_frequency(basin, np.ones(basin.shape, dtype=complex), M2_OMEGA)
        tide = ts.Constituent("M2", 2, M2_OMEGA, 1.0, 0.0, "moon", True, "M2")
        points = ts.amphidromes(ts.TideSolution(basin, [tide], {"M2": zeta}))
        # In the north the incoming Kelvin wave runs up the northern shore
        # and the weaker reflected one down the southern: the calm moves south.
        self.assertTrue(points and all(p["y"] < 0 for p in points))


class Cyclic(unittest.TestCase):
    def test_a_sheet_that_wraps_north_to_south_is_solved_exactly(self):
        basin = channel(30, 24, 400.0, 900e3, f=1e-4, wrap_y=True)
        basin.sea[8:14, 10:16] = False          # an island
        basin.depth[~basin.sea] = 0.0
        y = basin.y[:, None] * np.ones((1, 30))
        forcing = np.sin(2.0 * math.pi * y / (900e3 / 30 * 24)) + 0.3j
        zeta = ts.solve_frequency(basin, forcing.astype(complex), M2_OMEGA)
        self.assertLess(ts.residual(basin, forcing.astype(complex), M2_OMEGA, zeta), 1e-9)
        # The wrap carries the tide across the seam: top and bottom rows
        # are neighbours and differ by no more than any other two rows.
        steps = np.abs(np.diff(np.vstack([zeta, zeta[:1]]), axis=0)).max(axis=1)
        self.assertLess(steps[-1], 2.0 * np.median(steps) + 1e-9)


class Forcing(unittest.TestCase):
    def earth(self):
        cfg = PlanetConfig()
        cfg.radius_km, cfg.gravity, cfg.day_length_hours = 6371.0, 9.81, 24.0
        cfg.axial_tilt_deg, cfg.moon_mass_lunar = 23.44, 1.0
        cfg.moon_distance_km, cfg.moon_orbital_period_days = 384400.0, 27.3217
        cfg.year_length_days = 365.25
        return cfg

    def test_earths_numbers_give_the_tables_constituents(self):
        found = {c.name: c for c in ts.constituents(self.earth())}
        # Equilibrium amplitudes (m) and periods (h) as the tables list them.
        expected = {"M2": (0.2442, 12.4206), "S2": (0.1136, 12.0), "K1": (0.1416, 23.9345),
                    "O1": (0.1006, 25.8193), "P1": (0.0469, 24.0659)}
        for name, (amplitude, period) in expected.items():
            c = found[name]
            self.assertAlmostEqual(c.amplitude / ts.LOVE_FACTOR, amplitude, delta=0.006, msg=name)
            self.assertAlmostEqual(2 * math.pi / c.omega / 3600.0, period, delta=0.002, msg=name)

    def test_the_sky_sets_the_tide(self):
        cfg = self.earth()
        base = {c.name: c.amplitude for c in ts.constituents(cfg)}
        cfg.moon_distance_km = 384400.0 / 2.0
        near = {c.name: c.amplitude for c in ts.constituents(cfg)}
        self.assertAlmostEqual(near["M2"] / base["M2"], 8.0, places=6)    # (d0/d)^3
        self.assertAlmostEqual(near["S2"], base["S2"])
        cfg.moon_mass_lunar = 0.0
        self.assertNotIn("M2", {c.name for c in ts.constituents(cfg)})
        cfg = self.earth()
        cfg.axial_tilt_deg = 0.0
        names = {c.name for c in ts.constituents(cfg)}
        self.assertFalse(names & {"K1", "O1", "P1"})                       # no declination
        cfg = self.earth()
        cfg.illumination_mode = "fixed"
        self.assertNotIn("S2", {c.name for c in ts.constituents(cfg)})     # a still star

    def test_a_flat_sheet_has_no_diurnal_tide(self):
        names = {c.species for c in ts.constituents(self.earth(), planar=True)}
        self.assertEqual(names, {2})


def build_world(directory, tides=True, width=96, height=48):
    elevation = np.full((height, width), -3500.0, dtype=np.float32)
    elevation[10:38, 20:44] = 300.0
    elevation[14:34, 60:80] = 200.0
    elevation[34:38, 44:60] = -60.0           # a shelf between them
    np.savez_compressed(os.path.join(directory, "world_data.npz"),
                        elevation=elevation, land=elevation > 0)
    with open(os.path.join(directory, "world_config.json"), "w", encoding="utf-8") as handle:
        json.dump({"seed": 5, "radius_km": 6371.0, "gravity": 9.81, "width": width,
                   "height": height, "day_length_hours": 24.0, "axial_tilt_deg": 23.44,
                   "tides_enabled": tides}, handle)
    return directory


def digest(directory):
    out = {}
    for name in sorted(os.listdir(directory)):
        path = os.path.join(directory, name)
        if os.path.isfile(path):
            with open(path, "rb") as handle:
                out[name] = hashlib.sha256(handle.read()).hexdigest()
    return out


class SavedWorld(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        ts._MEMORY.clear()

    def tearDown(self):
        self.tmp.cleanup()
        ts._MEMORY.clear()

    def test_the_tide_is_a_cache_and_the_world_is_never_written(self):
        world = build_world(self.tmp.name)
        before = digest(world)
        solution = ts.world_tides(world)
        self.assertIsNotNone(solution)
        self.assertEqual(digest(world), before)
        self.assertTrue(os.path.isfile(os.path.join(world, ts.CACHE_DIR, ts.CACHE_FILE)))
        from world.storage import CACHE_DIRS
        self.assertIn(ts.CACHE_DIR, CACHE_DIRS)
        ts._MEMORY.clear()
        again = ts.world_tides(world)
        for name, value in solution.responses.items():
            np.testing.assert_array_equal(again.responses[name], value)
        # A changed sea floor is solved again.
        with np.load(os.path.join(world, "world_data.npz")) as data:
            elevation = np.array(data["elevation"])
        elevation[20:28, 50:56] = 100.0
        np.savez_compressed(os.path.join(world, "world_data.npz"),
                            elevation=elevation, land=elevation > 0)
        ts._MEMORY.clear()
        changed = ts.world_tides(world)
        self.assertFalse(np.array_equal(changed.basin.sea, solution.basin.sea))

    def test_a_reader_can_solve_without_writing(self):
        world = build_world(self.tmp.name)
        ts.world_tides(world, store=False)
        self.assertFalse(os.path.exists(os.path.join(world, ts.CACHE_DIR)))

    def test_tides_off_means_no_tide(self):
        world = build_world(self.tmp.name, tides=False)
        self.assertIsNone(ts.world_tides(world))
        self.assertFalse(os.path.exists(os.path.join(world, ts.CACHE_DIR)))

    def test_the_tide_reads_back_on_any_grid_and_at_any_hour(self):
        world = build_world(self.tmp.name)
        solution = ts.world_tides(world)
        fields = ts.fields_on(solution, (48, 96))
        rng = ts.spring_range(solution, fields)
        sea = ~build_land(48, 96)
        self.assertTrue(np.isfinite(rng).all())
        self.assertTrue((rng[sea] > 0).all())
        m2 = next(c for c in solution.constituents if c.name == "M2")
        period = 2.0 * math.pi / m2.omega / 3600.0
        # Half an M2 period later the M2 tide alone is reversed.
        only = {name: (value if name == "M2" else 0 * value) for name, value in fields.items()}
        now = ts.height(solution, 5.0, only)
        later = ts.height(solution, 5.0 + period / 2.0, only)
        np.testing.assert_allclose(later, -now, atol=1e-9)


def build_land(height, width):
    land = np.zeros((height, width), dtype=bool)
    land[10:38, 20:44] = True
    land[14:34, 60:80] = True
    return land


class Surge(unittest.TestCase):
    def test_a_wide_shallow_shelf_surges_more_than_a_cliff_into_deep_water(self):
        from world import storm_surge as ss

        class Shelf(ss.Shelf):
            def __init__(self, depth):
                self.elevation = np.full((90, 180), -depth, dtype=np.float32)
                self.land = np.zeros((90, 180), dtype=bool)
                self.land[:, 100:] = True
                self.gravity, self.air_density = 9.81, 1.2
                self.planar, self.wraps = False, True
                self.cell_y_km = math.pi * 6371.0 / 90
                self.cell_x_km = 2 * math.pi * 6371.0 / 180

        shallow = ss.surge(Shelf(20.0), 0.5, 100 / 180, 60.0, "cyclone")
        deep = ss.surge(Shelf(3000.0), 0.5, 100 / 180, 60.0, "cyclone")
        self.assertGreater(shallow["setup_m"], 1.0)
        self.assertLess(deep["setup_m"], 0.05)
        # The inverse barometer: about a centimetre a hectopascal.
        self.assertAlmostEqual(deep["barometric_m"] / deep["pressure_fall_hpa"], 0.0099, delta=0.0003)
        self.assertEqual(shallow["barometric_m"], deep["barometric_m"])


if __name__ == "__main__":
    unittest.main()


class Harbour(unittest.TestCase):
    """The tide where a journey starts and where a storm comes ashore."""

    def setUp(self):
        from tests.test_weather_year import build_world as year_world
        self.tmp = tempfile.TemporaryDirectory()
        self.world = year_world(self.tmp.name)
        ts._MEMORY.clear()

    def tearDown(self):
        self.tmp.cleanup()
        ts._MEMORY.clear()

    def test_a_harbour_day_lists_its_high_and_low_waters(self):
        from world import tide_year
        from world import weather_year as wy
        year = wy.load_year(self.world)
        table = tide_year.harbour_day(year, 18.5 / 60, 60.5 / 120, 40.0)
        self.assertIsNotNone(table)
        # A semidiurnal tide on a 24-hour day: two highs, about 12.4 hours apart.
        highs = [row["hour"] for row in table["high_waters"]]
        self.assertEqual(len(highs), 2)
        self.assertAlmostEqual(highs[1] - highs[0], 12.42, delta=1.0)
        self.assertTrue(table["above_mean_windows"])
        self.assertGreater(table["range_today_m"], 0.0)
        # Read without writing beside the world.
        self.assertFalse(os.path.exists(os.path.join(self.world, ts.CACHE_DIR)))

    def test_landfalls_carry_their_surge_and_storm_tide(self):
        from world.weather_events import weather_events
        before = sorted(os.listdir(self.world))
        events = weather_events(self.world, seed=5, steps=12, frequency=4.0)
        landfalls = [row for event in events["events"] for row in event["landfalls"]]
        self.assertTrue(landfalls)
        for row in landfalls:
            self.assertAlmostEqual(row["surge_m"], row["setup_m"] + row["barometric_m"], delta=0.011)
            self.assertAlmostEqual(row["storm_tide_m"], row["surge_m"] + row["high_water_m"], delta=0.011)
        self.assertEqual(sorted(os.listdir(self.world)), before)
