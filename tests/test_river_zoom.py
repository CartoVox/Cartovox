"""Zoomed rivers follow the finer ground within their saved course (RD46)."""

import unittest

import numpy as np

from world import river_zoom


def valley(offset):
    """Ground falling towards the line y = 5 + offset, flat along x."""
    def heights(px, py):
        px, py = np.asarray(px, float), np.asarray(py, float)
        return 100.0 * np.abs(py - 5.0 - offset), np.full(px.shape, 200.0)
    return heights


class RiverZoomTests(unittest.TestCase):
    def test_a_leg_bends_towards_the_low_ground_and_keeps_its_ends(self):
        a, b = np.array((0.0, 5.0)), np.array((4.0, 5.0))
        line = river_zoom.refine_run(np.vstack([a, b]), valley(0.6), 400.0)
        np.testing.assert_allclose(line[0], a)
        np.testing.assert_allclose(line[-1], b)
        middle = line[np.argmin(np.abs(line[:, 0] - 2.0))]
        self.assertGreater(middle[1], 5.3)
        # Never further from the saved leg than a quarter of its length.
        self.assertLessEqual(np.abs(line[:, 1] - 5.0).max(), 0.25 * 4.0 + 1e-9)

    def test_flat_ground_leaves_the_course_straight(self):
        flat = lambda px, py: (np.zeros(np.shape(px)), np.zeros(np.shape(px)))
        line = river_zoom.refine_run(np.array(((0.0, 0.0), (3.0, 3.0))), flat, 500.0)
        np.testing.assert_allclose(line[:, 0], line[:, 1], atol=1e-9)

    def test_a_leg_is_drawn_the_same_whatever_tile_asks(self):
        run = np.array(((0.0, 5.0), (4.0, 5.0), (8.0, 6.0)))
        whole = river_zoom.refine_run(run, valley(0.4), 300.0)
        part = river_zoom.refine_run(run, valley(0.4), 300.0, reach=(0.0, 0.0, 3.0, 10.0))
        first = whole[whole[:, 0] <= 4.0]
        np.testing.assert_allclose(part[:len(first)], first)

    def test_no_refinement_when_a_leg_is_already_short_on_screen(self):
        run = np.array(((0.0, 0.0), (1.0, 0.0)))
        line = river_zoom.refine_run(run, valley(0.5), river_zoom.MAX_LEG_PX / 2)
        np.testing.assert_allclose(line, run)

    def test_a_tributary_ending_partway_along_a_leg_gets_a_vertex(self):
        trunk = (np.array(((0.0, 0.0), (4.0, 0.0))), 1.0)
        tributary = (np.array(((1.0, 3.0), (1.5, 0.0))), 0.5)
        runs = river_zoom.with_junctions([trunk, tributary])
        np.testing.assert_allclose(runs[0][0], ((0.0, 0.0), (1.5, 0.0), (4.0, 0.0)))
        np.testing.assert_allclose(runs[1][0], tributary[0])
        line = river_zoom.refine_run(runs[0][0], valley(0.8), 400.0)
        self.assertTrue(np.any(np.all(np.isclose(line, (1.5, 0.0)), axis=1)))


def test_junction_lookup_does_not_scan_the_sheet_for_each_tip(monkeypatch):
    # Most of the measured courses on Earth are nowhere near each other.
    # Count coordinates fed to the bounding-box minimum, independent of CPU.
    coordinates = 0
    minimum = np.minimum

    def counted(left, right, **kwargs):
        nonlocal coordinates
        coordinates += np.size(left)
        return minimum(left, right, **kwargs)

    runs = [(np.array([[x, 0.], [x, 1.], [x, 2.]]), 1.) for x in range(1000)]
    runs.append((np.array([[1.0005, 0.5], [2., 1.5]]), 0.5))
    with monkeypatch.context() as patch:
        patch.setattr(np, "minimum", counted)
        joined = river_zoom.with_junctions(runs)
    assert coordinates <= 10 * len(runs)
    np.testing.assert_array_equal(joined[1][0][1], runs[-1][0][0])
    np.testing.assert_array_equal(joined[2][0][-2], runs[-1][0][1])

def test_equal_distance_junctions_keep_their_original_tip_order():
    # The two tips project to the same point on the diagonal. Sorting on x
    # would reverse them, changing the refined course.
    points = np.array([[0., 0.], [3., 3.]])
    first = np.array([[2., 0.], [1.0004, .9996]])
    second = np.array([[.9996, 1.0004], [0., 2.]])
    joined = river_zoom.with_junctions([(points, 1.), (first, .5), (second, .5)])
    np.testing.assert_array_equal(joined[0][0], [points[0], first[1], second[0], points[1]])


if __name__ == "__main__":
    unittest.main()
