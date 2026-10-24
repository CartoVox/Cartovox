"""Exomoon mode: each physical term against its reference, and its reach.

The references are the Galilean moons and the Earth-Moon pair, whose
eclipses, months, Hill spheres and Roche limits are measured, and Io, whose
tidal heat is (Lainey et al. 2009). See world/exomoon.py and
docs/scientific-evidence/exomoon-2026-10-24/.
"""

from __future__ import annotations

import json
import math
from dataclasses import asdict, replace

import numpy as np
import pytest

from world import exomoon as em
from world.config import CONFIG, apply_dict_overrides
from world.orbit import LUNAR_MASS_EARTH, fixed_orbital_state
from world.sphere import Grid

JUPITER_YEAR_DAYS = 4332.59
#: Ganymede: 1,070,400 km, 0.0248 Earth masses, a 7.1546-day orbit.
GANYMEDE = (1_070_400.0, 0.0248, 7.1546)
MOON = {"exomoon_enabled": True, "radius_km": 6371.0, "gravity": 9.80665}


# ---------------------------------------------------------------------------
# The terms
# ---------------------------------------------------------------------------

def test_kepler_gives_ganymedes_orbit():
    distance, mass, period = GANYMEDE
    assert em.orbital_period_days(em.JUPITER_MASS_EARTH, mass, distance) == pytest.approx(
        period, rel=0.003)


def test_the_synodic_day_is_the_month_lengthened_by_the_year():
    # The Moon's sidereal month and Earth's year give the synodic month.
    assert em.synodic_day_hours(27.321661, 365.256363) / 24.0 == pytest.approx(
        29.530589, abs=0.001)
    # Ganymede's synodic period, 7.1666 days.
    assert em.synodic_day_hours(GANYMEDE[2], JUPITER_YEAR_DAYS) / 24.0 == pytest.approx(
        7.1664, abs=0.001)
    # Against the host's orbit the sun comes back sooner.
    assert em.synodic_day_hours(10.0, 100.0, retrograde=True) == pytest.approx(
        24.0 / 0.11)


@pytest.mark.parametrize("name,distance,period_days,hours", [
    # Measured central-eclipse durations: Io 2.3 h, Europa 2.9 h,
    # Ganymede 3.6 h, Callisto 4.7 h.
    ("Io", 421_700.0, 1.769861, 2.3),
    ("Europa", 671_034.0, 3.554095, 2.9),
    ("Ganymede", 1_070_412.0, 7.166389, 3.6),
    ("Callisto", 1_882_709.0, 16.75355, 4.7),
])
def test_a_coplanar_eclipse_lasts_arcsin_rho_over_pi(name, distance, period_days, hours):
    rho = em.JUPITER_RADIUS_KM / distance
    share = float(em.eclipse_fraction(rho, 0.0))
    assert share == pytest.approx(math.asin(rho) / math.pi, rel=1e-12)
    assert share * period_days * 24.0 == pytest.approx(hours, rel=0.06), name


def test_an_eclipse_ends_where_the_star_clears_the_shadow():
    rho = 0.07
    assert float(em.eclipse_fraction(rho, math.asin(rho) * 1.0001)) == 0.0
    inside = float(em.eclipse_fraction(rho, math.asin(rho) * 0.5))
    assert 0.0 < inside < float(em.eclipse_fraction(rho, 0.0))
    # Geometry: at that star height the shadow's chord is sqrt(rho^2 - sin^2 b).
    beta = math.asin(rho) * 0.5
    chord = math.sqrt(rho ** 2 - math.sin(beta) ** 2) / math.cos(beta)
    assert inside == pytest.approx(math.asin(chord) / math.pi, rel=1e-6)


def test_eclipse_seasons_sit_on_the_equinoxes():
    # Callisto: rho 0.038 against a 3.3-degree tilt -- eclipses in seasons.
    rho = em.JUPITER_RADIUS_KM / 1_882_709.0
    seasons = em.eclipse_seasons(rho, 3.3, 400.0)
    assert seasons["every_orbit"] is False
    spring, autumn = seasons["seasons"]
    assert spring["around"] == "spring_equinox" and autumn["around"] == "autumn_equinox"
    assert spring["start_day"] > 300.0 and spring["end_day"] < 100.0
    assert autumn["start_day"] < 200.0 < autumn["end_day"]
    # Callisto is eclipsed for roughly half of Jupiter's year.
    share = 2.0 * seasons["season_length_local_days"] / 400.0
    assert 0.35 < share < 0.6
    # Io's shadow is wider than Jupiter's tilt: an eclipse every orbit.
    assert em.eclipse_seasons(em.JUPITER_RADIUS_KM / 421_700.0, 3.3, 400.0)[
        "every_orbit"] is True
    # The year's mean share sits below the equinox share.
    assert em.annual_eclipse_fraction(rho, 3.3) < float(em.eclipse_fraction(rho, 0.0))
    assert em.annual_eclipse_fraction(rho, 0.0) == pytest.approx(
        float(em.eclipse_fraction(rho, 0.0)), rel=1e-9)


def test_hill_and_roche_against_earth_and_the_moon():
    # Earth's Hill radius is 1.5 million km.
    assert em.hill_radius_km(1.0, 0.0, 1.0, 1.0) == pytest.approx(1.4966e6, rel=0.002)
    # The Earth-Moon fluid Roche limit is about 18,400 km.
    assert em.roche_limit_km(1737.4, 1.0, LUNAR_MASS_EARTH) == pytest.approx(18_370, rel=0.01)


@pytest.mark.parametrize("distance,status", [
    (60_000.0, "inside_host"),
    (90_000.0, "torn_apart"),
    (1_000_000.0, "plausible"),
    (8_000_000.0, "unbound"),
])
def test_the_orbit_is_screened(distance, status):
    facts = em.describe({**MOON, "exomoon_distance_km": distance})
    assert facts["plausibility"]["status"] == status
    assert facts["plausibility"]["plausible"] is (status == "plausible")


def test_the_static_tide_is_the_earth_moon_formula_and_stands_still():
    # The tide model's own Earth-Moon equilibrium amplitude, 0.357 m.
    assert em.host_tide_height_m(LUNAR_MASS_EARTH, 1.0, 6371.0, 384_400.0) == pytest.approx(
        0.357, abs=0.002)
    circular = em.tide_terms(apply_dict_overrides(CONFIG, {**MOON}))
    assert circular["static_range_m"] > 500.0
    assert circular["periodic_range_m"] == 0.0


def test_the_eccentricity_tide_is_six_e_h():
    """Bulge breathing (3e) and libration (2e radians) on a P2 surface: the
    largest peak-to-trough over one orbit is about 6 e H."""
    e = 0.004
    anomaly = np.linspace(0.0, 2.0 * math.pi, 721)
    gamma = np.radians(np.arange(0.0, 90.5, 0.5))[:, None]
    distance = 1.0 - e * np.cos(anomaly)
    libration = 2.0 * e * np.sin(anomaly)
    height = (3.0 * np.cos(gamma - libration) ** 2 - 1.0) / 2.0 / distance ** 3
    numeric = float((height.max(axis=1) - height.min(axis=1)).max())
    assert numeric == pytest.approx(6.0 * e, rel=0.15)
    cfg = apply_dict_overrides(CONFIG, {**MOON, "exomoon_eccentricity": e})
    terms = em.tide_terms(cfg)
    assert terms["periodic_range_m"] == pytest.approx(
        3.0 * e * terms["static_range_m"], rel=1e-12)


def test_tidal_heating_returns_ios_heat_and_bounds_the_climate():
    # Io: k2/Q = 0.015, e = 0.0041 -> about 9.3e13 W (Lainey et al. 2009).
    flux = em.tidal_heating_wm2(em.JUPITER_MASS_EARTH, 1821.6, 421_700.0, 0.0041,
                                1.769138, k2_over_q=0.015)
    power = flux * 4.0 * math.pi * 1.8216e6 ** 2
    assert power == pytest.approx(9.3e13, rel=0.15)
    assert flux == pytest.approx(em.IO_HEAT_FLOW_WM2, rel=0.15)
    hot = em.describe({**MOON, "exomoon_distance_km": 300_000.0,
                       "exomoon_eccentricity": 0.05})
    assert hot["tidal_heating"]["class"] == "tidal_venus"
    assert hot["tidal_heating"]["climate_flux_wm2"] == em.IO_HEAT_FLOW_WM2


def test_the_host_light_is_small_and_geometric():
    light = em.host_light_wm2(1395.0, em.JUPITER_RADIUS_KM / 1e6, 100.0)
    # Jupiter's equilibrium temperature at 1 AU with its own heat: ~254 K.
    assert light["host_temperature_k"] == pytest.approx(254.0, abs=2.0)
    # A few W/m^2 against 1395: under 0.2% of the starlight.
    assert 1.0 < light["total_wm2"] < 3.0
    assert light["reflected_wm2"] == pytest.approx(
        1395.0 * (2 / 3) * 0.343 * (0.071492 ** 2) * 4 / math.pi ** 2, rel=1e-3)


def test_eclipses_take_their_share_of_the_moons_whole_sunlight():
    """Energy: in shadow for a share f of the day, the whole moon loses f of
    S/4, all of it from the near side; the host's light adds F/4."""
    grid = Grid(360, 180, 6371.0)
    cfg = apply_dict_overrides(CONFIG, {**MOON, "host_internal_temperature_k": 0.0})
    host = em.HostLight(cfg, grid.lat2d, grid.lon2d)
    zero = host.host_wm2
    host.host_wm2 = 0.0
    weights = grid.cell_area_km2
    from world.orbit import daily_mean_insolation
    flux = 1395.0
    q = daily_mean_insolation(grid.lat2d, 0.0, flux)
    lost = np.average(q - host.apply(q, 0.0, flux), weights=weights)
    share = float(em.eclipse_fraction(host.shadow_ratio, 0.0))
    assert lost == pytest.approx(share * flux / 4.0, rel=0.01)
    host.host_wm2 = zero
    gained = np.average(host.apply(q, 0.0, flux) - q, weights=weights) + lost
    assert gained == pytest.approx(zero / 4.0, rel=0.01)
    far = np.abs(grid.lon2d_deg) > 90.0
    assert np.array_equal(host.apply(q, 0.0, flux)[far], q[far])


# ---------------------------------------------------------------------------
# What the host decides, and neutrality
# ---------------------------------------------------------------------------

def test_the_host_sets_day_year_tilt_and_no_moon():
    derived = em.derived_fields(MOON)
    facts = em.describe(MOON)
    assert derived["day_length_hours"] == pytest.approx(
        facts["orbit"]["synodic_day_hours"], abs=1e-3)
    assert 24.0 < derived["day_length_hours"] < 16 * 24.0
    assert derived["year_length_days"] * derived["day_length_hours"] / 24.0 == pytest.approx(
        365.2569, rel=1e-6)
    assert derived["axial_tilt_deg"] == pytest.approx(3.3)
    assert derived["moon_mass_lunar"] == 0.0
    assert derived["illumination_mode"] == "rotating"
    # Applying it twice changes nothing.
    once = em.resolve(apply_dict_overrides(CONFIG, MOON))
    assert asdict(em.resolve(once)) == asdict(once)


def test_a_planet_is_left_exactly_as_it_was():
    assert em.derived_fields(CONFIG) == {}
    assert em.resolve(CONFIG) is CONFIG
    assert em.describe(CONFIG) is None
    from world.terrain_datum import generation_config
    assert asdict(generation_config(CONFIG)) == asdict(CONFIG)
    from world.composition import compose
    plain = compose(None, None, {"axial_tilt_deg": 30.0})
    assert plain["overrides"] == {"axial_tilt_deg": 30.0}


def test_create_explains_what_the_host_replaces_and_a_bad_orbit():
    from world.composition import compose
    from world.create_setup_checks import review
    moon = compose(None, None, {"exomoon_enabled": True, "day_length_hours": 30.0,
                                "exomoon_distance_km": 90_000.0})["config"]
    rows = {row["code"]: row for row in review(
        moon, {"exomoon_enabled", "day_length_hours", "exomoon_distance_km"})}
    assert rows["exomoon_sets"]["fields"] == ["day_length_hours"]
    assert rows["exomoon_orbit"]["level"] == "warning"
    assert "Roche" in rows["exomoon_orbit"]["message"]
    planet = {row["code"] for row in review(CONFIG, {"host_mass_jupiter"})}
    assert planet == {"exomoon_off"}
    assert review(CONFIG, set()) == []


def test_composition_hands_every_card_and_build_the_hosts_day():
    from world.composition import compose
    composed = compose(None, None, {"exomoon_enabled": True, "day_length_hours": 30.0})
    assert composed["config"].day_length_hours == pytest.approx(
        em.derived_fields(composed["config"])["day_length_hours"])
    assert composed["overrides"]["moon_mass_lunar"] == 0.0


# ---------------------------------------------------------------------------
# Where it reaches
# ---------------------------------------------------------------------------

def _ocean_climate(cfg_values):
    from world.climate import Climate
    grid = Grid(64, 32, CONFIG.radius_km)
    land = np.zeros((grid.h, grid.w), dtype=bool)
    land[10:22, 40:56] = True
    elevation = np.where(land, 200.0, -3000.0)
    cfg = em.resolve(replace(apply_dict_overrides(CONFIG, cfg_values), width=grid.w,
                             height=grid.h, moisture_iterations=5, current_iterations=3,
                             climate_samples_per_year=4, storm_wander_ms=0.0,
                             heat_transport_passes=2))
    return grid, Climate(grid, cfg, elevation, land)


def test_the_near_side_is_darker_and_the_planet_is_untouched():
    grid, moon = _ocean_climate(MOON)
    derived = em.derived_fields(MOON)
    _, planet = _ocean_climate({key: value for key, value in derived.items()})
    equator = np.abs(grid.lat2d_deg) < 6
    near = equator & (np.abs(grid.lon2d_deg) < 30)
    far = equator & (np.abs(grid.lon2d_deg) > 150)
    decl = 0.0
    q_moon = moon.insolation(decl, 0.25)
    q_planet = planet.insolation(decl, 0.25)
    assert float(q_moon[near].mean()) < float(q_moon[far].mean())
    assert float(q_planet[near].mean()) == pytest.approx(float(q_planet[far].mean()))
    assert planet.host_light is None


def test_the_tide_model_reads_the_host():
    from world.tides import Tides
    grid = Grid(64, 32, CONFIG.radius_km)
    land = np.zeros((grid.h, grid.w), dtype=bool)
    land[8:24, 20:44] = True
    elevation = np.where(land, 50.0, -120.0)
    base = replace(CONFIG, width=grid.w, height=grid.h)
    circular = em.resolve(replace(apply_dict_overrides(base, MOON)))
    stats = Tides(grid, circular, elevation, land).run().stats
    assert stats["lunar_equilibrium_range_m"] == 0.0
    assert stats["host_equilibrium_range_m"] == 0.0
    assert stats["equilibrium_range_m"] == pytest.approx(stats["stellar_equilibrium_range_m"])
    assert stats["host_static_bulge_m"] > 500.0
    # The star's tide turns twice a synodic day.
    assert stats["semidiurnal_period_hours"] == pytest.approx(
        circular.day_length_hours / 2.0)
    eccentric = em.resolve(apply_dict_overrides(base, {**MOON, "exomoon_eccentricity": 0.001}))
    tides = Tides(grid, eccentric, elevation, land).run().stats
    assert tides["host_equilibrium_range_m"] == pytest.approx(
        em.tide_terms(eccentric)["periodic_range_m"])
    assert tides["equilibrium_range_m"] > stats["equilibrium_range_m"]
    assert tides["spring_to_neap_range_ratio"] > 1.0
    # A planet's tide carries no host keys.
    plain = Tides(grid, base, elevation, land).run().stats
    assert not any(key.startswith("host_") for key in plain)


def test_the_celestial_summary_labels_every_approximation():
    from world.celestial import describe
    summary = describe(MOON)
    assert summary["rotation"]["day_length_hours"] == pytest.approx(
        em.derived_fields(MOON)["day_length_hours"], abs=1e-3)
    assert summary["satellite"]["model"] == "giant host"
    assert summary["exomoon"]["plausibility"]["plausible"] is True
    for limit in em.APPROXIMATIONS:
        assert limit in summary["model_limits"]
    assert "exomoon" not in describe(CONFIG)


def test_the_sky_shows_the_host_fixed_over_the_near_side(tmp_path):
    from test_weather_year import build_world
    from world import sky_observatory as sky
    build_world(str(tmp_path))
    path = tmp_path / "world_config.json"
    saved = json.loads(path.read_text())
    saved.update(MOON, **em.derived_fields({**saved, **MOON}))
    path.write_text(json.dumps(saved))
    day = saved["day_length_hours"]
    noon = sky.view(str(tmp_path), day=0, hour=day / 2, lat=0, lon=0, layer="eclipse")
    host = noon["host"]
    assert host["fixed_in_sky"] is True and host["visible"] is True
    assert host["altitude_deg"] > 89.0
    # At the near side's noon the host stands in front of the sun.
    assert host["local_solar_eclipse"] == "total"
    assert host["illuminated_fraction"] < 0.01
    assert "approximations" in noon["limits"]
    midnight = sky.view(str(tmp_path), day=0, hour=0.0, lat=0, lon=0)
    assert midnight["host"]["altitude_deg"] > 89.0
    assert midnight["host"]["illuminated_fraction"] > 0.99
    far = sky.view(str(tmp_path), day=0, hour=day / 2, lat=0, lon=180)
    assert far["host"]["visible"] is False and far["host"]["altitude_deg"] < -89.0
    assert noon["moons"] == []
    # A planet's sky has no host at all.
    saved["exomoon_enabled"] = False
    path.write_text(json.dumps(saved))
    assert "host" not in sky.view(str(tmp_path))
