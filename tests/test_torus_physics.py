"""A doughnut planet's gravity, spin and sunlight (world/torus_world.py),
checked against Anders Sandberg's "Torus-Earth" (Andart, 2014) and the
limits it must reach (docs/design/torus-worlds.md)."""

import math

import numpy as np
import pytest

from world import torus_world as torus
from world.config import PlanetConfig

EARTH_G = 9.80665


def _cfg(**raw):
    values = torus.settings(raw)
    return PlanetConfig(**{k: v for k, v in values.items() if k in PlanetConfig.__dataclass_fields__})


def test_a_thin_torus_pulls_like_a_long_cylinder():
    # Far from the hole a thin tube's surface pull is 2 pi G rho r.
    major, minor, density = 1000e3 * 1000, 1000e3, 5500.0
    g_rho, g_z = torus.field(major, minor, density, np.array([major + minor]), np.array([0.0]))
    assert abs(g_rho[0]) == pytest.approx(2 * math.pi * torus.G * density * minor, rel=0.01)
    assert abs(g_z[0]) < 1e-6 * abs(g_rho[0])


def test_the_elliptic_integrals_match_their_tables():
    k, e = torus.elliptic(np.array([0.0, 0.5, 0.9]))
    # Abramowitz & Stegun table 17.1.
    assert np.allclose(k, [math.pi / 2, 1.8540746773, 2.5780921134], rtol=1e-9)
    assert np.allclose(e, [math.pi / 2, 1.3506438810, 1.1047747327], rtol=1e-9)


def test_sandbergs_hoop():
    # The Hoop: centre circle 14,294 km, a section 11,304 km wide and 8,140
    # km high (taken here as a circle of the same area), six Earth masses,
    # a 3.53 h day, about 1.1 G at the poles and 0.75 G on the outer equator.
    major, minor = 14294.0, math.sqrt(5652.0 * 4070.0)
    volume = 2 * math.pi ** 2 * major * 1e3 * (minor * 1e3) ** 2
    density = 6 * 5.972e24 / volume / 1000.0
    hours = torus.equilibrium_hours(major, minor, density)
    assert hours == pytest.approx(3.53, rel=0.12)
    profile = torus.gravity_profile(major, minor, density, hours)
    g = lambda deg: float(torus.gravity_at_v(profile, math.radians(deg)))
    assert g(0) / EARTH_G == pytest.approx(0.75, rel=0.06)
    assert g(90) / EARTH_G == pytest.approx(1.1, rel=0.06)
    assert g(90) > g(180) > g(0)


def test_sandbergs_donut_is_the_earthlike_preset():
    # The Donut: inner equator 1,305 km and outer 10,633 km from the axis,
    # one Earth mass, a 2.84 h day, about 0.3 G at the equators and 0.65 G
    # at the poles.
    cfg = _cfg(**torus.PRESETS["earthlike"])
    facts = torus.properties(cfg)
    assert facts["mass_earths"] == pytest.approx(1.0, abs=0.01)
    assert facts["spin_hours"] == pytest.approx(2.84, rel=0.2)
    assert facts["gravity"]["outer"] / EARTH_G == pytest.approx(0.3, rel=0.15)
    assert facts["gravity"]["poles"] / EARTH_G == pytest.approx(0.65, rel=0.15)


def test_gravity_is_strongest_just_hubward_of_the_poles():
    facts = torus.properties(_cfg())
    assert 90 < facts["gravity"]["most_at_deg"] < 135
    assert facts["gravity"]["poles"] > facts["gravity"]["outer"]


def test_spinning_too_fast_flings_the_outer_equator_off():
    hours = torus.equilibrium_hours(6000.0, 2000.0, 5.5)
    assert _cfg(torus_spin_hours=round(hours * 1.2, 3)).torus_spin_hours > 0
    with pytest.raises(ValueError, match="flung off"):
        torus.settings({"torus_spin_hours": 1.0})


def test_settings_stay_in_their_ranges():
    for bad in ({"torus_aspect": 1.0}, {"torus_aspect": 13}, {"torus_major_km": 9000},
                {"torus_density_gcc": 0.5}, {"axial_tilt_deg": 91}, {"torus_landform": "cube"}):
        with pytest.raises(ValueError):
            torus.settings(bad)


def test_without_tilt_the_inner_equator_never_sees_the_sun():
    table = torus.insolation_table(3.0, 0.0)
    flux = table["flux"].mean(axis=0)
    v = np.degrees(table["v"])
    inner = np.abs(np.abs(v) - 180) < 20
    assert flux[inner].max() < 1e-9
    assert flux[np.abs(v) < 5].min() > 0.3


def test_with_earths_tilt_the_outer_equator_gets_most_and_the_ring_shades_the_inner():
    table = torus.insolation_table(3.0, 23.44)
    annual = table["flux"].mean(axis=0)
    at = lambda deg: float(np.interp(math.radians(deg), table["v"], annual))
    outer, poles, inner = at(0), (at(90) + at(-90)) / 2, at(179)
    # Sandberg: the rimward equator gets about 2.5 times the temperate and
    # polar ground's energy, and some 60% more than the hubward equator.
    assert outer / poles == pytest.approx(2.5, rel=0.15)
    assert outer / inner == pytest.approx(1.6, rel=0.15)
    shadow = table["shadow"].mean(axis=0)
    assert shadow[np.argmin(np.abs(table["v"] - math.pi))] > 0.1
    assert shadow[np.argmin(np.abs(table["v"]))] == 0.0


@pytest.mark.parametrize("tilt", [23.44, 45.0])
def test_the_hole_has_two_summers_a_year(tilt):
    # Round the equinoxes the sun sits in the ring's plane and the far side
    # hides it from the inner equator; round each solstice it rises over
    # the ring: two lit seasons a year, two dark.
    table = torus.insolation_table(3.0, tilt, months=24)
    inner = table["flux"][:, np.argmin(np.abs(table["v"] - math.pi))] > 1e-6
    rises = int(np.count_nonzero(inner & ~np.roll(inner, 1)))
    assert rises == 2


def test_an_earthlike_star_gives_the_ground_earths_mean_sunlight():
    cfg = _cfg()
    facts = torus.properties(cfg)
    assert facts["sunlight_wm2"]["mean"] == pytest.approx(torus.EARTH_MEAN_WM2, rel=1e-6)
    custom = _cfg(torus_star="custom", stellar_irradiance_wm2=1361.0)
    assert custom.stellar_irradiance_wm2 == 1361.0


def test_the_almanac_day_comes_from_the_spin():
    cfg = _cfg()
    day = torus.day_at(cfg, 0.0, 0.25)
    assert cfg.day_length_hours == pytest.approx(torus.spin_hours(cfg))
    assert 0 < day["daylight_hours"] < torus.spin_hours(cfg)
    inner = torus.place(cfg, math.pi)
    assert inner["side"] == "inner" and inner["shadow_hours"] > 0
