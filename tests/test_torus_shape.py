"""The level section of a doughnut planet's tube (world/torus_shape.py),
checked against the figures of uniformly rotating homogeneous rings in the
literature: Ansorg, Kleinwächter & Meinel (2003, MNRAS 339, 515) Table 2,
the thin-ring expansion of Kowalevsky, Poincaré and Dyson as Petroff &
Horatschek (2008) quote it, and the limits it must keep
(docs/design/torus-worlds.md)."""

import math

import numpy as np
import pytest

from world import torus_shape as shape

#: Ansorg et al. 2003 Table 2, the Dyson-ring end of the sequence:
#: (inner over outer equatorial radius, Omega^2 / (4 pi G rho)).
ANSORG = [(0.2, 0.078338), (0.4, 0.057176), (0.6, 0.030207), (0.8, 0.0089862)]


def _ratio_and_omega(aspect):
    coefficients, spin2, _push, _residual = shape.level_section(aspect)
    measures = shape.TubeShape(coefficients).measures
    ratio = (aspect - measures["inner"]) / (aspect + measures["outer"])
    return ratio, spin2 / (4.0 * math.pi)


def _table(ratio):
    """Ansorg's spin at an inner-to-outer ratio, by the parabola through
    the three nearest rows."""
    x = np.array([row[0] for row in ANSORG])
    y = np.array([row[1] for row in ANSORG])
    nearest = np.argsort(np.abs(x - ratio))[:3]
    return float(np.polyval(np.polyfit(x[nearest], y[nearest], 2), ratio))


@pytest.mark.parametrize("aspect", [12.0, 6.0, 3.0, shape.A_LEVEL])
def test_the_section_is_level_to_a_small_part_of_its_potential(aspect):
    coefficients, spin2, push, residual = shape.level_section(aspect)
    assert push == 0.0
    # Checked afresh at points between the solver's, with twice the nodes.
    theta = np.linspace(0.0, math.pi, 97)[1::2]
    s, _ds = shape._polar(coefficients, theta)
    rho, z = aspect + s * np.cos(theta), s * np.sin(theta)
    level = shape.potential(shape.sources(coefficients, aspect, 2 * shape.NODES), rho, z) - 0.5 * spin2 * rho * rho
    scale = float(np.abs(level).mean())
    assert residual < 5e-5 * scale
    assert np.ptp(level) < 1e-4 * scale


@pytest.mark.parametrize("aspect", [4.0, 3.0, 2.5])
def test_the_spin_matches_ansorg_kleinwachter_and_meinel(aspect):
    ratio, omega2 = _ratio_and_omega(aspect)
    assert omega2 == pytest.approx(_table(ratio), rel=0.02)


def test_a_thin_ring_spins_as_dyson_found():
    # Omega^2 = pi G rho sigma^2 (ln(8 / sigma) - 5/4) to leading order.
    sigma = 1.0 / 12.0
    _coefficients, spin2, _push, _residual = shape.level_section(12.0)
    assert spin2 == pytest.approx(math.pi * sigma ** 2 * (math.log(8.0 / sigma) - 1.25), rel=0.003)


def test_the_circle_is_the_exact_limit():
    level = shape.level_section(3.0)[0]
    assert shape.scaled(level, 0.0)[0] == 1.0 and not any(shape.scaled(level, 0.0)[1:])
    circle = shape.TubeShape(shape.scaled(level, 0.0))
    assert circle.circle and circle == shape.CIRCLE
    v = np.linspace(-math.pi, math.pi, 37)
    assert np.array_equal(circle.x(v), np.cos(v)) and np.array_equal(circle.z(v), np.sin(v))
    assert circle.perimeter == 2.0 * math.pi and circle.measures["wide_by"] == 1.0
    # The general path, handed a section a hair from round, is the circle's.
    near = shape.TubeShape((1.0, 0.0, 1e-12))
    assert not near.circle
    assert np.allclose(near.x(v), np.cos(v), atol=1e-9) and np.allclose(near.z(v), np.sin(v), atol=1e-9)
    nx, nz = near.normal(v)
    assert np.allclose(nx, np.cos(v), atol=1e-6) and np.allclose(nz, np.sin(v), atol=1e-6)
    source = shape.sources(near.coefficients, 3.0)
    angles = (np.arange(shape.NODES) + 0.5) * (2.0 * math.pi / shape.NODES)
    assert np.allclose(source[0], 3.0 + np.cos(angles), atol=1e-11)
    assert near.surface_area(3.0) == pytest.approx(4.0 * math.pi ** 2 * 3.0, rel=1e-9)


def test_the_distortion_grows_with_the_spin_and_with_a_fatter_ring():
    wide = [shape.TubeShape(shape.level_section(4.0, spin2)[0]).measures["wide_by"]
            for spin2 in (0.1, 0.3, 0.5, 0.7)]
    assert wide == sorted(wide) and wide[0] > 1.0
    own = [shape.TubeShape(shape.physical_section(aspect)).measures["wide_by"]
           for aspect in (12.0, 8.0, 4.0, 3.0, 2.5, shape.A_LEVEL)]
    assert own == sorted(own)
    assert own[0] < 1.03 and own[-1] > 2.0


def test_the_distortion_is_bounded_by_the_fattest_fluid_ring():
    most = shape.TubeShape(shape.physical_section(shape.A_LEVEL)).measures["wide_by"]
    for aspect in (1.1, 1.3, 1.5, 1.8, 2.0, 2.2, 3.0, 6.0):
        section = shape.TubeShape(shape.physical_section(aspect))
        assert section.measures["wide_by"] <= most + 1e-9
        assert aspect - section.measures["inner"] > 0.05 * aspect
    assert shape.TubeShape(shape.physical_section(1.1)).circle
    # An author's threefold scale is held back until the hole stays open.
    level = shape.physical_section(shape.A_LEVEL)
    tripled = shape.TubeShape(shape.authored_section(level, shape.A_LEVEL, 3.0))
    assert shape.A_LEVEL - tripled.measures["inner"] >= shape.LEAST_HOLE * shape.A_LEVEL * 0.999


def test_the_arc_length_table_and_its_series_agree():
    section = shape.TubeShape(shape.physical_section(2.5))
    v = np.linspace(-math.pi, math.pi, 181)
    # Evenly spaced v is evenly spaced ground.
    points = np.stack([section.x(v), section.z(v)], axis=-1)
    steps = np.linalg.norm(np.diff(points, axis=0), axis=1)
    assert np.ptp(steps) < 1e-3 * steps.mean()
    assert steps.sum() == pytest.approx(section.perimeter, rel=1e-4)
    series = section.series()
    theta = v + sum(d * np.sin((n + 1) * v) for n, d in enumerate(series["theta_of_v"]))
    s, _ds = shape._polar(series["polar"], theta)
    assert np.allclose(s * np.cos(theta), section.x(v), atol=1e-4)
    back = theta + sum(b * np.sin((n + 1) * theta) for n, b in enumerate(series["v_of_theta"]))
    assert np.allclose(back, v, atol=1e-4)
    assert series["pole_v"] == pytest.approx(section.pole_v)
    nx, nz = section.normal(section.pole_v)
    assert abs(nx) < 1e-3 and nz == pytest.approx(1.0, abs=1e-6)


def test_the_distance_bound_never_overstates():
    section = shape.TubeShape(shape.physical_section(shape.A_LEVEL))
    rng = np.random.default_rng(3)
    points = rng.uniform(-5.0, 5.0, size=(4000, 3))
    bound = section.distance_bound(shape.A_LEVEL, points)
    theta = np.linspace(-math.pi, math.pi, 4001)
    s, _ds = shape._polar(section.coefficients, theta)
    curve = np.stack([shape.A_LEVEL + s * np.cos(theta), s * np.sin(theta)], axis=-1)
    meridian = np.stack([np.hypot(points[:, 0], points[:, 1]), points[:, 2]], axis=-1)
    true = np.min(np.linalg.norm(meridian[:, None, :] - curve[None], axis=-1), axis=1)
    outside = bound > 0
    assert (bound[outside] <= true[outside] + 1e-3).all()
