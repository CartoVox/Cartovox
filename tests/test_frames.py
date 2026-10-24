"""Frames: GlobalFrame is the Grid bit for bit; LAEAFrame is equal-area and seamless."""

import math
import unittest

import numpy as np

from world.frames import GlobalFrame, LAEAFrame, WindowFrame
from world.sphere import Grid


def _close(actual, desired, atol):
    actual = np.asarray(actual)
    np.testing.assert_allclose(actual, np.broadcast_to(desired, actual.shape), atol=atol)


def _spherical_area_km2(frame, rows, cols, steps=24):
    """Area on the sphere of plane cells, by summing spherical triangles of
    a fine subdivision of each cell (l'Huilier's theorem)."""
    def unit(lat, lon):
        p, l = np.radians(lat), np.radians(lon)
        return np.stack([np.cos(p) * np.cos(l), np.cos(p) * np.sin(l), np.sin(p)], axis=-1)

    def triangle(a, b, c):
        # Oosterom and Strackee: tan(E/2) = |a.(b x c)| / (1 + a.b + b.c + c.a)
        num = np.abs(np.einsum("...i,...i", a, np.cross(b, c)))
        den = 1 + np.einsum("...i,...i", a, b) + np.einsum("...i,...i", b, c) \
            + np.einsum("...i,...i", c, a)
        return 2 * np.arctan2(num, den)

    out = []
    for r, c in zip(rows, cols):
        x0 = frame.x_min_km + c * frame.cell_km
        y1 = frame.y_max_km - r * frame.cell_km
        xs = x0 + np.linspace(0, frame.cell_km, steps + 1)
        ys = y1 - np.linspace(0, frame.cell_km, steps + 1)
        x, y = np.meshgrid(xs, ys)
        lat, lon = frame.inverse_km(x, y)
        v = unit(lat, lon)
        a, b, cc, d = v[:-1, :-1], v[:-1, 1:], v[1:, 1:], v[1:, :-1]
        excess = triangle(a, b, cc) + triangle(a, cc, d)
        out.append(float(excess.sum()) * frame.radius_km ** 2)
    return np.array(out)


class GlobalFrameTests(unittest.TestCase):
    SIZES = ((360, 180, 6371.0), (1080, 540, 6100.0), (7, 3, 5000.0), (2160, 1080, 3389.5))

    def test_every_array_is_the_grids_own(self):
        for w, h, radius in self.SIZES:
            grid = Grid(w, h, radius)
            frame = GlobalFrame(w, h, radius)
            for mine, theirs in ((frame.lat_deg, grid.lat2d_deg), (frame.lon_deg, grid.lon2d_deg),
                                 (frame.lat, grid.lat2d), (frame.lon, grid.lon2d),
                                 (frame.cell_width_km, grid.dlon_km),
                                 (frame.cell_area_km2, grid.cell_area_km2),
                                 (frame.row_lat_deg, grid.lat_deg),
                                 (frame.col_lon_deg, grid.lon_deg)):
                self.assertEqual(np.asarray(mine).tobytes(), np.asarray(theirs).tobytes())
            self.assertEqual(frame.cell_height_km, grid.dlat_km)
            self.assertTrue(frame.wraps)
            self.assertEqual(frame.shape, (h, w))

    def test_shifts_are_the_grids_and_numpys(self):
        rng = np.random.default_rng(3)
        for w, h, radius in self.SIZES[:3]:
            frame = GlobalFrame(w, h, radius)
            grid = frame.grid
            a = rng.normal(size=(h, w))
            for n in (-2, -1, 1, 2):
                self.assertEqual(frame.shift_x(a, n).tobytes(), np.roll(a, n, axis=1).tobytes())
                self.assertEqual(frame.shift_y(a, n, edge="reflect").tobytes(),
                                 grid.roll_y(a, n).tobytes())
            self.assertEqual(frame.neighbors8(a).tobytes(), grid.neighbors8(a).tobytes())
            north = np.vstack([a[:1], a[:-1]])
            south = np.vstack([a[1:], a[-1:]])
            self.assertEqual(frame.shift_y(a, 1).tobytes(), north.tobytes())
            self.assertEqual(frame.shift_y(a, -1).tobytes(), south.tobytes())
            for dy, dx in ((-1, 0), (1, 0), (0, -1), (0, 1), (1, 1)):
                expected = np.roll(a, shift=(-dy, -dx), axis=(0, 1))
                if dy > 0:
                    expected[-dy:, :] = 0.0
                elif dy < 0:
                    expected[:-dy, :] = 0.0
                self.assertEqual(frame.shift(a, dy, dx).tobytes(), expected.tobytes())
            padded = np.concatenate([a[:, -1:], a, a[:, :1]], axis=1)
            self.assertEqual(frame.pad_x(a, 1).tobytes(), padded.tobytes())

    def test_positions_use_the_painters_arithmetic(self):
        frame = GlobalFrame(360, 180, 6371.0)
        fx, fy = frame.fractions(12.25, -33.5)
        self.assertEqual(fx, (-33.5 + 180.0) / 360.0)
        self.assertEqual(fy, (90.0 - 12.25) / 180.0)
        # A cell of the frame's own grid is placed by cell arithmetic.
        x, y = frame.cell_xy(17, 41)
        self.assertEqual((x, y), (41.5, 17.5))
        x, y = frame.cell_xy(17, 41, GlobalFrame(360, 180, 6371.0))
        self.assertEqual((x, y), (41.5, 17.5))
        # Cell centres go round the frame and back.
        lat, lon = frame.lonlat_at((np.arange(360) + 0.5) / 360, (np.arange(180) + 0.5)[:, None] / 180)
        np.testing.assert_allclose(lat[:, 0], frame.row_lat_deg, atol=1e-12)
        np.testing.assert_allclose(lon, frame.col_lon_deg, atol=1e-12)
        back = frame.fractions(frame.lat_deg, frame.lon_deg)
        _close(back[0] * 360, np.arange(360)[None] + 0.5, atol=1e-9)
        _close(back[1] * 180, np.arange(180)[:, None] + 0.5, atol=1e-9)

    def test_a_finer_world_grid_places_coarse_cells_on_their_ground(self):
        coarse = GlobalFrame(360, 180, 6371.0)
        fine = coarse.scaled(4)
        self.assertEqual(fine.shape, (720, 1440))
        x, y = fine.cell_xy(np.array([0, 90, 179]), np.array([0, 180, 359]), coarse)
        np.testing.assert_allclose(x, np.array([0.5, 180.5, 359.5]) * 4, atol=1e-9)
        np.testing.assert_allclose(y, np.array([0.5, 90.5, 179.5]) * 4, atol=1e-9)

    def test_the_wrapped_distance_goes_the_short_way(self):
        frame = GlobalFrame(360, 180, 6371.0)
        self.assertEqual(int(frame.wrapped_dx(350)), 10)
        self.assertEqual(int(LAEAFrame(0, 0, 50, 40, 40, 6371.0).wrapped_dx(35)), 35)


class LAEAFrameTests(unittest.TestCase):
    CENTRES = ((48.0, 11.0), (90.0, 0.0), (-90.0, 45.0), (0.0, 180.0), (-35.0, -179.5),
               (89.9, -120.0), (12.0, 179.99))

    def test_cell_centres_round_trip(self):
        for lat0, lon0 in self.CENTRES:
            frame = LAEAFrame(lat0, lon0, 25.0, 160, 120, 6371.0)
            fx, fy = frame.fractions(frame.lat_deg, frame.lon_deg)
            _close(fx * frame.w, np.arange(frame.w)[None] + 0.5, atol=1e-6)
            _close(fy * frame.h, np.arange(frame.h)[:, None] + 0.5, atol=1e-6)
            lat, lon = frame.lonlat_at(fx, fy)
            np.testing.assert_allclose(lat, frame.lat_deg, atol=1e-9)
            dlon = (lon - frame.lon_deg + 180.0) % 360.0 - 180.0
            near_pole = np.abs(frame.lat_deg) > 89.9999
            np.testing.assert_allclose(np.where(near_pole, 0.0, dlon), 0.0, atol=1e-8)

    def test_the_centre_is_the_centre(self):
        frame = LAEAFrame(-35.0, -179.5, 10.0, 2, 2, 6371.0)
        x, y = frame.forward_km(-35.0, -179.5)
        self.assertAlmostEqual(float(x), 0.0, places=9)
        self.assertAlmostEqual(float(y), 0.0, places=9)
        fx, fy = frame.fractions(-35.0, -179.5)
        self.assertAlmostEqual(float(fx), 0.5, places=12)
        self.assertAlmostEqual(float(fy), 0.5, places=12)

    def test_every_cell_has_its_area_on_the_sphere(self):
        for lat0, lon0 in ((48.0, 11.0), (90.0, 0.0), (0.0, 180.0), (-70.0, 100.0)):
            frame = LAEAFrame(lat0, lon0, 80.0, 120, 120, 6371.0)
            rows = np.array([0, 0, 60, 119, 30, 119])
            cols = np.array([0, 119, 60, 0, 90, 119])
            areas = _spherical_area_km2(frame, rows, cols)
            np.testing.assert_allclose(areas, 80.0 ** 2, rtol=2e-5)
            self.assertTrue(np.all(frame.cell_area_km2 == 6400.0))

    def test_the_frame_covers_its_own_area_of_the_sphere(self):
        # A frame reaching nearly to the antipode holds the sphere's area
        # within one rim of cells.
        radius = 1000.0
        frame = LAEAFrame(20.0, 30.0, 40.0, 100, 100, radius)
        total = float(np.nansum(frame.cell_area_km2))
        x, y = np.meshgrid(frame.x_km, frame.y_km)
        inside = np.hypot(x, y) < 2 * radius
        self.assertEqual(int(np.isfinite(frame.lat_deg).sum()), int(inside.sum()))
        self.assertAlmostEqual(total / (4 * math.pi * radius ** 2), 1.0, delta=0.03)

    def test_no_seam_across_the_date_line_or_the_pole(self):
        for lat0, lon0 in ((0.0, 180.0), (90.0, 0.0), (-90.0, 45.0), (60.0, -179.9)):
            frame = LAEAFrame(lat0, lon0, 30.0, 80, 80, 6371.0)
            lat, lon = frame.lat_deg, frame.lon_deg
            from world.frames import _great_circle_km
            east = _great_circle_km(lat[:, :-1], lon[:, :-1], lat[:, 1:], lon[:, 1:], 6371.0)
            south = _great_circle_km(lat[:-1], lon[:-1], lat[1:], lon[1:], 6371.0)
            # Neighbours are a cell apart everywhere: no jump at the date
            # line, no collapsed row at the pole.
            self.assertTrue(np.all(np.abs(east - 30.0) < 0.5), (lat0, lon0, east.min(), east.max()))
            self.assertTrue(np.all(np.abs(south - 30.0) < 0.5), (lat0, lon0))
            self.assertTrue(np.all(np.abs(lon) <= 180.0))
            self.assertFalse(frame.wraps)
        # The date-line frame really does hold both sides of it.
        frame = LAEAFrame(0.0, 180.0, 30.0, 80, 80, 6371.0)
        self.assertTrue((frame.lon_deg > 170).any() and (frame.lon_deg < -170).any())
        polar = LAEAFrame(90.0, 0.0, 30.0, 81, 81, 6371.0)
        self.assertAlmostEqual(float(polar.lat_deg[40, 40]), 90.0, places=9)

    def test_ground_cell_sizes(self):
        frame = LAEAFrame(48.0, 11.0, 50.0, 200, 200, 6371.0)
        width, height = frame.cell_width_km, frame.cell_height_km
        centre = (100, 100)
        self.assertAlmostEqual(float(width[centre]), 50.0, delta=0.01)
        self.assertAlmostEqual(float(height[centre]), 50.0, delta=0.01)
        # Equal area, not equal shape: along an axis the cell is stretched
        # round the centre and squeezed towards it by the same factor.
        k = width[100, -1] / 50.0
        self.assertGreater(float(k), 1.01)
        self.assertAlmostEqual(float(height[100, -1] / 50.0), 1.0 / float(k), delta=2e-3)

    def test_shifts_clamp(self):
        frame = LAEAFrame(0.0, 0.0, 10.0, 4, 3, 6371.0)
        a = np.arange(12.0).reshape(3, 4)
        np.testing.assert_array_equal(frame.shift_x(a, 1)[:, 0], a[:, 0])
        np.testing.assert_array_equal(frame.shift_x(a, 1)[:, 1:], a[:, :-1])
        np.testing.assert_array_equal(frame.shift_x(a, -1)[:, -1], a[:, -1])
        np.testing.assert_array_equal(frame.shift_y(a, 1, edge="reflect")[0], a[0])
        np.testing.assert_array_equal(frame.shift_y(a, -1, edge="fill", fill=-9)[-1], [-9] * 4)
        np.testing.assert_array_equal(frame.pad_x(a, 2)[:, :2], np.repeat(a[:, :1], 2, axis=1))
        np.testing.assert_array_equal(frame.shift(a, 0, 1)[:, -1], a[:, -1])
        np.testing.assert_array_equal(frame.shift(a, 1, 0)[-1], [0, 0, 0, 0])
        neighbours = frame.neighbors8(a)
        self.assertEqual(neighbours.shape, (8, 3, 4))
        np.testing.assert_array_equal(neighbours[2][:, :-1], a[:, 1:])

    def test_placing_world_cells_on_a_continent(self):
        world = GlobalFrame(360, 180, 6371.0)
        continent = LAEAFrame(45.0, 10.0, 20.0, 200, 200, 6371.0)
        rows, cols = np.array([44, 45]), np.array([190, 189])
        x, y = continent.cell_xy(rows, cols, world)
        lat, lon = continent.lonlat_at(x / continent.w, y / continent.h)
        np.testing.assert_allclose(lat, world.row_lat_deg[rows], atol=1e-9)
        np.testing.assert_allclose(lon, world.col_lon_deg[cols], atol=1e-9)

    def test_a_world_line_drawn_on_a_continent(self):
        world = GlobalFrame(360, 180, 6371.0)
        continent = LAEAFrame(0.0, 180.0, 30.0, 120, 120, 6371.0)
        # A course across the date line on the world is a straight run on
        # the continent, with no jump.
        xs, ys = np.array([358.5, 359.5, 0.5, 1.5]), np.array([90.5, 90.5, 90.5, 90.5])
        x, y = continent.from_frame_xy(xs, ys, world)
        self.assertTrue(np.all(np.diff(x) > 0))
        np.testing.assert_allclose(np.diff(x), np.diff(x)[0], rtol=1e-3)
        self.assertEqual(world.from_frame_xy(xs, ys, world), (xs, ys))
        self.assertEqual(world.copies(360), (-360, 0, 360))
        self.assertEqual(continent.copies(120), (0,))

    def test_scaled_frames_cover_the_same_ground(self):
        frame = LAEAFrame(-60.0, 120.0, 40.0, 30, 20, 6371.0)
        fine = frame.scaled(4)
        self.assertEqual(fine.shape, (80, 120))
        self.assertEqual(fine.cell_km, 10.0)
        np.testing.assert_allclose(fine.fractions(-60.0, 120.0), (0.5, 0.5), atol=1e-12)

    def test_rejects_impossible_frames(self):
        with self.assertRaises(ValueError):
            LAEAFrame(91.0, 0.0, 10.0, 4, 4, 6371.0)
        with self.assertRaises(ValueError):
            LAEAFrame(0.0, 0.0, 0.0, 4, 4, 6371.0)


class WindowFrameTests(unittest.TestCase):
    def test_a_window_of_the_world(self):
        world = GlobalFrame(360, 180, 6371.0)
        window = world.window(slice(10, 30), slice(350, 360))
        self.assertIsInstance(window, WindowFrame)
        self.assertEqual(window.shape, (20, 10))
        self.assertFalse(window.wraps)
        self.assertEqual(window.lat_deg.tobytes(), world.lat_deg[10:30, 350:360].tobytes())
        self.assertEqual(window.cell_area_km2.tobytes(),
                         world.cell_area_km2[10:30, 350:360].tobytes())
        self.assertEqual(window.cell_xy(12, 355, world), (355.5 - 350, 12.5 - 10))
        fx, fy = window.fractions(window.lat_deg, window.lon_deg)
        _close(fx * 10, np.arange(10)[None] + 0.5, atol=1e-9)
        _close(fy * 20, np.arange(20)[:, None] + 0.5, atol=1e-9)
        np.testing.assert_allclose(window.cell_height_km, world.cell_height_km)

    def test_a_window_of_a_continent(self):
        frame = LAEAFrame(0.0, 180.0, 25.0, 64, 64, 6371.0)
        tile = frame.window(slice(32, 64), slice(0, 32))
        np.testing.assert_array_equal(tile.lat_deg, frame.lat_deg[32:, :32])
        lat, lon = tile.lonlat_at(0.5 / 32, 0.5 / 32)
        self.assertAlmostEqual(float(lat), float(frame.lat_deg[32, 0]), places=9)
        with self.assertRaises(ValueError):
            frame.window(slice(5, 5), slice(0, 4))


if __name__ == "__main__":
    unittest.main()
