"""Rings, a second star and the orrery (world/planetary_system.py)."""
from __future__ import annotations

import math
from dataclasses import replace

import numpy as np
import pytest

from world import planetary_system as ps
from world.config import PlanetConfig
from world.orbit import fixed_orbital_state, milankovitch_state


def ringed(**values):
    return replace(PlanetConfig(), rings_enabled=True, **values)


# --- ring shadow geometry -------------------------------------------------

@pytest.mark.parametrize("lat_deg, dec_deg", [(30.0, -24.5), (45.0, -10.0), (-20.0, 15.0)])
def test_noon_crossing_matches_the_closed_form(lat_deg, dec_deg):
    lat, dec = math.radians(lat_deg), math.radians(dec_deg)
    sun = ps.sun_vector(dec)
    # Local noon: the place in the sun's meridian.
    point = np.array([[math.cos(lat), 0.0, math.sin(lat)]])
    radius, mu = ps.ring_crossing(point, sun, ps.ring_normal(0.0))
    assert radius[0] == pytest.approx(ps.noon_crossing_radius(lat, dec), rel=1e-12)
    assert mu == pytest.approx(abs(math.sin(dec)), rel=1e-12)


def test_the_summer_hemisphere_and_the_equinox_have_no_shadow():
    spec = ps.rings(ringed())
    lats = np.deg2rad(np.arange(-89.0, 90.0, 1.0))
    winter_north = ps.daily_factor(lats, math.radians(-24.5), spec)
    assert np.all(winter_north[lats < 0] == 1.0)
    assert winter_north[lats > 0].min() < 0.5
    equinox = ps.daily_factor(lats, 0.0, spec)
    assert np.all(equinox == 1.0)


def test_a_place_under_the_ring_all_day_keeps_beers_law_share():
    # At 40 degrees north under a midwinter sun 24.5 degrees below the
    # equator, every lit hour's light crosses the ring between its edges.
    spec = ps.rings(ringed(ring_inner_radii=1.2, ring_outer_radii=3.0, ring_optical_depth=1.0))
    factor = ps.daily_factor(np.array([math.radians(40.0)]), math.radians(-24.5), spec)
    assert factor[0] == pytest.approx(math.exp(-1.0 / math.sin(math.radians(24.5))), rel=1e-9)


def test_shadow_band_edges_follow_the_rings_reach_at_noon():
    spec = ps.rings(ringed(ring_optical_depth=3.0))
    dec = math.radians(-24.5)
    hours = ps.shadow_hours(30.0, -24.5, spec, 24.0)
    # sin(dec - lat) / sin(dec) at 30 N is 2.02 planet radii: inside 1.5-2.4.
    assert 1.5 < ps.noon_crossing_radius(math.radians(30.0), dec) < 2.4
    assert any(a < 12.0 < b for a, b in hours["spans_hours"])
    clear = ps.shadow_hours(5.0, -24.5, spec, 24.0)
    assert clear["spans_hours"] == [] and clear["sunlight_lost"] == 0.0


def test_ring_shadow_cools_only_the_climates_sunlight_it_should():
    cfg = ringed()
    lat = np.deg2rad(np.linspace(-89.5, 89.5, 180))[:, None] * np.ones((1, 4))
    shadow = ps.RingShadow(cfg, lat, cfg.axial_tilt_deg)
    q = np.full(lat.shape, 300.0)
    winter = shadow.apply(q, math.radians(-24.5), 0.0)
    north = lat > math.radians(20.0)
    assert winter[north].min() < 150.0
    assert np.all(winter[lat < 0] == 300.0)
    # The table is read once per season and gives the same numbers again.
    assert np.array_equal(winter, shadow.apply(q, math.radians(-24.5), 0.0))


def test_worlds_without_rings_or_a_second_star_read_as_before():
    cfg = PlanetConfig()
    assert ps.rings(cfg) is None and ps.star_system(cfg) == "single"
    assert ps.system_luminosity(cfg) == cfg.star_luminosity_solar
    assert ps.system_mass(cfg) == cfg.star_mass_solar
    state = fixed_orbital_state(cfg)
    assert state.star_luminosity_solar == float(cfg.star_luminosity_solar)
    assert state.star_mass_solar == float(cfg.star_mass_solar)
    era = milankovitch_state(cfg, 0.0)
    assert era.star_luminosity_solar == float(cfg.star_luminosity_solar)
    # A disc has no equator for rings to circle.
    assert ps.rings(replace(cfg, rings_enabled=True, world_shape="disc")) is None
    assert ps.colour("not a colour") == ps.DEFAULT_RING_COLOUR


# --- a second star ------------------------------------------------------------

def test_circumbinary_light_is_the_pairs_mean_over_their_turn():
    cfg = replace(PlanetConfig(), star_system="circumbinary", star_mass_solar=1.0,
                  companion_mass_solar=0.6, companion_luminosity_solar=0.3,
                  binary_separation_au=0.2, orbital_distance_au=1.1)
    a, sep = 1.1, 0.2
    r1, r2 = sep * 0.6 / 1.6, sep * 1.0 / 1.6
    theta = np.linspace(0.0, 2.0 * np.pi, 200_000, endpoint=False)
    d1 = (a + r1 * np.cos(theta)) ** 2 + (r1 * np.sin(theta)) ** 2
    d2 = (a - r2 * np.cos(theta)) ** 2 + (r2 * np.sin(theta)) ** 2
    numeric = float(np.mean(1.0 / d1 + 0.3 / d2)) * a * a
    assert ps.system_luminosity(cfg) == pytest.approx(numeric, rel=1e-6)
    assert ps.system_mass(cfg) == pytest.approx(1.6)
    state = fixed_orbital_state(cfg)
    assert state.star_luminosity_solar == pytest.approx(numeric, rel=1e-6)
    # A saved state's light is already the pair's: it is not added twice.
    again = fixed_orbital_state(cfg, state.to_dict())
    assert again.star_luminosity_solar == state.star_luminosity_solar


def test_a_far_companion_adds_its_light_at_its_distance():
    cfg = replace(PlanetConfig(), star_system="companion", companion_luminosity_solar=0.5,
                  companion_distance_au=50.0, orbital_distance_au=1.0)
    assert ps.system_luminosity(cfg) == pytest.approx(1.0 + 0.5 / (50.0 ** 2 - 1.0))
    reading = ps.binary_reading(cfg)
    assert reading["stability"]["verdict"] == "stable"
    assert reading["brighter_than_full_moon"]
    assert not any(row["code"] == "companion_warms" for row in reading["warnings"])


def test_stability_warnings_say_when_an_orbit_cannot_last():
    base = replace(PlanetConfig(), star_system="circumbinary", binary_separation_au=0.5,
                   companion_mass_solar=1.0)
    unstable = ps.binary_reading(replace(base, orbital_distance_au=0.9))
    assert unstable["stability"]["verdict"] == "unstable"
    assert unstable["warnings"][0]["code"] == "circumbinary_unstable"
    edge = ps.binary_reading(replace(base, orbital_distance_au=1.6))
    assert edge["stability"]["verdict"] == "edge"
    stable = ps.binary_reading(replace(base, orbital_distance_au=3.0))
    assert stable["stability"]["verdict"] == "stable" and stable["warnings"] == []
    near = ps.binary_reading(replace(PlanetConfig(), star_system="companion",
                                     companion_distance_au=2.5, orbital_distance_au=1.0))
    assert near["stability"]["verdict"] == "unstable"
    assert {row["code"] for row in near["warnings"]} >= {"companion_unstable", "companion_warms"}


def test_a_close_pair_eclipses_and_flickers():
    reading = ps.binary_reading(replace(PlanetConfig(), star_system="circumbinary"))
    low, high = reading["light_range_pct"]
    assert low < 0.0 < high
    assert reading["eclipses"]["every_local_days"] == pytest.approx(
        reading["synodic_local_days"] / 2.0, rel=1e-3)
    assert reading["eclipses"]["hours"] > 0.0


# --- the orrery ---------------------------------------------------------------

SETUP = {"planets": [
    {"name": "Ares", "radius_earth": 0.5, "distance_au": 1.6, "phase_deg": 200.0, "albedo": 0.25},
    {"name": "Hermes", "radius_earth": 0.4, "distance_au": 0.4, "phase_deg": 30.0, "albedo": 0.1}],
    "belt_inner_au": 2.2, "belt_outer_au": 3.3}


def test_an_outer_planet_loops_backward_round_its_opposition():
    out = ps.orrery(PlanetConfig(), SETUP)
    ares = next(row for row in out["apparent"]["bodies"] if row["name"] == "Ares")
    oppositions = [row["day"] - 1 for row in out["events"]
                   if row["kind"] == "opposition" and row["bodies"] == ["Ares"]]
    assert oppositions
    assert any(a <= day <= b for day in oppositions for a, b in ares["retrograde"])
    kinds = {row["kind"] for row in out["events"]}
    assert {"retrograde_start", "retrograde_end", "conjunction", "greatest_elongation"} <= kinds
    assert out["belt"]["inner_au"] == 2.2


def test_the_orrery_is_deterministic():
    first = ps.orrery(PlanetConfig(), SETUP)
    second = ps.orrery(PlanetConfig(), SETUP)
    assert first["events"] == second["events"]
    assert first["apparent"] == second["apparent"]


def test_sky_setup_keeps_a_planets_colour_and_a_belt():
    from world.sky_observatory import clean
    setup = clean({"planets": [{"name": "Ares", "colour": "#AA3322"}],
                   "belt_inner_au": 2.0, "belt_outer_au": 3.0})
    assert setup["planets"][0]["colour"] == "#aa3322"
    with pytest.raises(ValueError):
        clean({"planets": [{"name": "Ares", "colour": "red"}]})
    with pytest.raises(ValueError):
        clean({"belt_inner_au": 3.0, "belt_outer_au": 2.0})
