"""The compiled river-course walks give exactly the Python walks' answers."""
import numpy as np
import pytest

from world import river_course as course
from world import river_kernel

pytestmark = pytest.mark.skipif(not river_kernel.available(),
                                reason="the compiled river-course walks are not built here")


def _terrain(seed, h=36, w=72):
    rng = np.random.default_rng(seed)
    # Heights in steps, so many neighbours tie and many differ by under 1 mm.
    z = (np.round(rng.random((h, w)) * 30.0, 1) + rng.choice([0.0, 0.0005], (h, w)))
    ground = rng.random((h, w)) > 0.1
    wet = rng.random((h, w)) > 0.92
    return course._terrain_fields(z, ground, wet)


def _courses(seed, h=36, w=72):
    rng = np.random.default_rng(seed)
    out = []
    for _ in range(40):
        # A reach's leg: seven samples inside a few cells.
        start = rng.random(2) * [w - 4, h - 4] + 2
        out.append(start + np.cumsum(rng.normal(0, 0.4, (7, 2)), axis=0))
    for _ in range(12):
        # A long course in short steps (the vectorised form's case).
        start = rng.random(2) * [w, h - 10] + 5
        steps = rng.normal(0, 0.25, (int(rng.integers(64, 400)), 2))
        out.append(np.clip(start + np.cumsum(steps, axis=0), [-30, 0.2], [w + 30, h - 0.2]))
    for _ in range(12):
        # Long strides, cell corners and exact boundaries.
        out.append(np.round(rng.random((int(rng.integers(2, 12)), 2)) * [w, h] * 2) / 2)
    # Across the seam, wrapped as saved geometry is, and along a pole.
    out.append(np.array([[w - 1.6, 5.5], [w - 0.4, 5.9], [0.4, 6.2], [1.9, 6.8], [2.2, 7.9]]))
    out.append(np.array([[1.2, 9.5], [0.3, 9.9], [w - 0.6, 10.2], [w - 2.0, 10.9]]))
    out.append(np.array([[3.5, 0.5], [3.5, 0.0], [20.5, 0.0], [20.5, 0.5], [21.0, 2.0]]))
    out.append(np.array([[8.5, h - 0.5], [8.5, float(h)], [40.5, float(h)], [40.5, h - 0.5]]))
    out.append(np.array([[5.0, 5.0]]))
    out.append(np.array([[5.25, 5.75], [5.25, 5.75]]))
    return [np.ascontiguousarray(points, dtype=float) for points in out]


def _answers(points, terrain):
    return (list(course._climbing_segments(points, *terrain)),
            course._course_climbs_prepared(points, *terrain),
            ([a.tolist() for a in course._climbing_cells(points, *terrain)]
             if len(points) >= 2 else None),
            list(course._climbing_walk(points, *terrain)))


@pytest.mark.parametrize("seed", [1, 2, 3])
def test_every_climb_is_the_python_walks(seed):
    terrain = _terrain(seed)
    climbing = 0
    for points in _courses(seed + 100):
        compiled = _answers(points, terrain)
        with river_kernel.python_only():
            python = _answers(points, terrain)
        assert compiled == python
        # The walk and the vectorised form agree with each other too.
        assert compiled[0] == compiled[3]
        climbing += bool(compiled[0])
    assert climbing > 10


def test_room_within_is_the_python_room():
    rng = np.random.default_rng(7)
    h, w = 36, 72
    for _ in range(30):
        n = int(rng.integers(2, 200))
        points = rng.random((n, 2)) * [w, h]
        normal = rng.normal(0, 1, (n, 2))
        normal /= np.linalg.norm(normal, axis=1)[:, None]
        side = np.sign(rng.random(n) - 0.5) * (rng.random(n) > 0.05)
        cells = rng.choice(h * w, int(rng.integers(1, 900)), replace=False)
        cells = np.union1d(cells, (np.floor(points[:, 1]) * w + np.floor(points[:, 0])).astype(np.int64))
        compiled = course._room_within(points, normal, side, cells, w, h)
        with river_kernel.python_only():
            python = course._room_within(points, normal, side, cells, w, h)
        assert compiled.tobytes() == python.tobytes()


def test_bad_input_falls_back_to_the_python_and_its_errors():
    terrain = _terrain(4)
    with pytest.raises(ValueError, match="finite"):
        course._course_climbs_prepared(np.array([[1.0, 2.0], [np.nan, 3.0]]), *terrain)
    # Heights the kernel does not read as they are are left to the Python.
    z, ground, wet = terrain
    assert river_kernel.climbs(np.zeros((3, 2)), z.astype(np.float64), ground, wet) is None


def test_a_reach_course_is_the_python_course():
    terrain = _terrain(5, 24, 48)
    z, ground, wet = terrain
    path = [5 * 48 + 3, 5 * 48 + 4, 6 * 48 + 5, 6 * 48 + 6, 7 * 48 + 7, 8 * 48 + 7, 9 * 48 + 8]
    attributes = {"sinuosity_target": 1.4, "confinement": 0.2, "morphology": "meandering",
                  "bankfull_width_m": 80.0}
    def drawn():
        diagnostics = {}
        points = course.reach_course(path, 48, 24, attributes=attributes, land=ground, water=wet,
                                     elevation=z, diagnostics=diagnostics)
        return points.tobytes(), diagnostics
    compiled = drawn()
    with river_kernel.python_only():
        assert drawn() == compiled


def test_the_library_check_covers_the_walks():
    assert river_kernel.self_check() is None
