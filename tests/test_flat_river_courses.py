"""A flat sheet's rivers are drawn as the globe's are: a course splined
through the routed cells, not D8 wiring with 45 and 90 degree corners
(world sweep, 2026-12-11)."""
import numpy as np

from world.flat_relief_tiles import drawn_courses


def _turns_deg(points):
    legs = np.diff(points, axis=0)
    legs = legs[np.hypot(*legs.T) > 1e-9]
    heading = np.degrees(np.arctan2(legs[:, 1], legs[:, 0]))
    return np.abs((np.diff(heading) + 180.0) % 360.0 - 180.0)


def test_an_elbowed_reach_is_drawn_without_a_hard_corner():
    cols, rows = 40, 30
    land = np.ones((rows, cols), bool)
    # East for eight cells, then south for eight: a right-angle elbow.
    path = [10 * cols + c for c in range(10, 18)] + [r * cols + 17 for r in range(11, 19)]
    elevation = np.full((rows, cols), 100.0)
    for step, cell in enumerate(path):
        elevation.flat[cell] = 100.0 - step
    (points, width), = drawn_courses([{"id": 0, "path": path, "stream_order": 2}], cols, rows,
                                     land=land, lake=np.zeros_like(land), elevation=elevation)
    assert len(points) > 3 * len(path)
    assert _turns_deg(points).max() < 30.0
    # The ends stay on their cells.
    np.testing.assert_allclose(points[0], (10.5, 10.5), atol=0.6)
    np.testing.assert_allclose(points[-1], (17.5, 18.5), atol=0.6)
    assert width > 0.7
