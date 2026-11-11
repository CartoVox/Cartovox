"""Deep Time on a moon of a giant planet (world/exomoon.py deep_time_terms,
world/geologic_history.py): the host's tide heats the moon and keeps its own
plumes alight, its light and eclipses enter the heat budget, and its
host-locked day turns the circulation slowly. A planet's history is as it
was."""

from __future__ import annotations

import dataclasses

import numpy as np
import pytest

from world import exomoon as em
from world.geologic_history import CycleConfig, GeologicCycle, host_forcing

MOON = {"exomoon_enabled": True, "radius_km": 6371.0, "gravity": 9.80665}
#: Close and eccentric: Io's heat, capped, and the most plumes the tide adds.
HOT_MOON = {**MOON, "exomoon_distance_km": 700000.0, "exomoon_eccentricity": 0.01}
SMALL = dict(seed=11, width=48, height=24, duration_myr=40.0, step_myr=10.0,
             snapshot_interval_myr=20.0, breakup_end_myr=14.0, convergence_start_myr=18.0,
             n_plates=5)


def _cycle(**values):
    return GeologicCycle(dataclasses.replace(CycleConfig(), **SMALL, **values))


def test_a_planet_has_no_host_terms_and_a_moon_has_its_orbit_s():
    assert em.deep_time_terms({"exomoon_enabled": False}) == {}
    assert host_forcing(CycleConfig()) is None
    terms = em.deep_time_terms(HOT_MOON)
    derived = em.derived_fields(HOT_MOON)
    assert terms["day_length_hours"] == derived["day_length_hours"] > 48.0
    assert terms["host_tidal_heating_wm2"] == em.IO_HEAT_FLOW_WM2
    assert terms["host_tidal_plumes"] == em.tidal_plume_count(HOT_MOON) > 0
    assert terms["host_light_wm2"] > 0.0 and 0.0 < terms["host_eclipse_share"] < 0.1
    # The tilt swings between the difference and the sum of its two tilts.
    low, high = em._Orbit(HOT_MOON).node_precession()["tilt_range_deg"]
    assert terms["obliquity_mean_deg"] - terms["obliquity_amplitude_deg"] == pytest.approx(low)
    assert terms["obliquity_mean_deg"] + terms["obliquity_amplitude_deg"] == pytest.approx(high)
    # A circular orbit flexes nothing.
    assert em.deep_time_terms(MOON)["host_tidal_plumes"] == 0
    cfg = dataclasses.replace(CycleConfig(), **terms).validate()
    assert host_forcing(cfg)["tidal_plumes"] == terms["host_tidal_plumes"]


def test_the_tide_s_plumes_stand_round_the_host_s_meridians_and_never_die():
    terms = em.deep_time_terms({**HOT_MOON, "exomoon_sub_host_lon_deg": 90.0})
    cycle = _cycle(**terms)
    tidal = [plume for plume in cycle.plumes if plume.get("tidal")]
    assert len(tidal) == terms["host_tidal_plumes"]
    assert len({plume["id"] for plume in cycle.plumes}) == len(cycle.plumes)
    xyz = np.array([plume["xyz"] for plume in tidal])
    lat = np.degrees(np.arcsin(xyz[:, 2]))
    lon = np.degrees(np.arctan2(xyz[:, 1], xyz[:, 0]))
    # Low latitudes, gathered round 90 E and 90 W rather than the 0 and 180
    # meridians a host over 0 E would have.
    assert np.median(np.abs(lat)) < 35.0
    off_axis = np.abs(((lon - 90.0 + 90.0) % 180.0) - 90.0)
    assert np.median(off_axis) < 45.0
    # The mantle's own plumes are still born and die as before, beside them.
    mantle = [plume for plume in cycle.plumes if not plume.get("tidal")]
    assert len(mantle) == CycleConfig().n_hotspots
    for time_myr in (0.0, 500.0):
        live = cycle._live_plumes(time_myr)
        assert sum(1 for plume in live if plume.get("tidal")) == len(tidal)


def test_a_planet_s_plumes_are_as_they_were():
    planet = _cycle()
    assert not any(plume.get("tidal") for plume in planet.plumes)
    assert len(planet.plumes) == CycleConfig().n_hotspots


def test_a_slow_host_locked_day_widens_the_tropics_and_the_tide_s_heat_warms():
    planet = _cycle()
    elevation = np.full((SMALL["height"], SMALL["width"]), -3000.0, dtype=np.float32)
    elevation[:, :10] = 300.0
    t_planet, p_planet = planet._climate(0.0, elevation)
    slow = _cycle(day_length_hours=480.0)
    t_slow, p_slow = slow._climate(0.0, elevation)
    area = planet.grid.cell_area_km2

    def contrast(field):
        lat = np.abs(planet.grid.lat2d_deg)
        return float(field[lat < 15].mean() - field[lat > 70].mean())
    # The equator-to-pole contrast falls; the planet's mean heat is kept.
    assert contrast(t_slow) < 0.7 * contrast(t_planet)
    assert float(np.average(t_slow, weights=area)) == pytest.approx(
        float(np.average(t_planet, weights=area)), abs=0.5)
    # The dry belt moves poleward with the cells' edge.
    band = lambda field, lo, hi: float(field[(np.abs(planet.grid.lat2d_deg) >= lo)
                                             & (np.abs(planet.grid.lat2d_deg) < hi)].mean())
    assert band(p_slow, 20, 32) > band(p_planet, 20, 32)
    # A day under 48 hours changes nothing.
    t_day, _ = _cycle(day_length_hours=40.0)._climate(0.0, elevation)
    assert np.array_equal(t_day, t_planet)
    # The tide's heat warms the moon; the host's shadow alone cools it.
    t_hot, _ = _cycle(host_tidal_heating_wm2=2.5)._climate(0.0, elevation)
    t_dark, _ = _cycle(host_eclipse_share=0.05)._climate(0.0, elevation)
    assert t_hot.mean() > t_planet.mean() > t_dark.mean()


def test_the_run_route_reads_the_giant_host_and_the_history_says_what_it_gave(tmp_path):
    from studio_routes.geologic_history import dispatch_history_route
    from tests.test_geologic_history_jobs import wait_for_history
    host = {key: value for key, value in HOT_MOON.items() if key != "exomoon_enabled"}
    response = dispatch_history_route(
        "POST", "/api/geologic-history/run", worlds_root=str(tmp_path),
        body={"seed": 3, "height": 48, "duration_myr": 100, "step_myr": 10,
              "snapshot_interval_myr": 50, "n_plates": 5, "giant_host": host})
    manifest = wait_for_history(tmp_path, response)
    terms = em.deep_time_terms(HOT_MOON)
    assert manifest["config"]["host_tidal_plumes"] == terms["host_tidal_plumes"]
    assert manifest["config"]["day_length_hours"] == pytest.approx(terms["day_length_hours"])
    assert manifest["giant_host"]["tidal_heating_wm2"] == pytest.approx(2.5)
    assert manifest["giant_host"]["slow_rotation"] > 0.0
    # The tide moved the orbit through the run, and every era says where.
    assert manifest["giant_host"]["orbit"]["moving"] == "outward"
    assert all("host_orbit" in row["metrics"] for row in manifest["snapshots"])


def test_the_giant_host_card_no_longer_says_deep_time_knows_nothing_of_it():
    text = " ".join(em.APPROXIMATIONS)
    assert "knows nothing" not in text
    assert "Deep Time moves the moon's orbit" in text


def _drifting(distance_km, **extra):
    terms = em.deep_time_terms({**MOON, "exomoon_distance_km": distance_km,
                                "exomoon_eccentricity": 0.01, **extra})
    return terms, dataclasses.replace(CycleConfig(), duration_myr=300.0, **terms).validate()


def test_the_tide_moves_the_orbit_and_the_present_is_today_s():
    from world.geologic_history import host_orbit_terms
    terms, cfg = _drifting(1_000_000.0)
    # Outside the host's synchronous orbit and prograde: pushed outward, so
    # nearer, hotter and quicker-turning in the past.
    assert terms["host_orbit_recession_per_myr"] > 0.0
    today = host_orbit_terms(cfg, 300.0)
    assert today == {"share": 1.0, "eclipse": cfg.host_eclipse_share, "light": cfg.host_light_wm2,
                     "heat": cfg.host_tidal_heating_wm2, "day_hours": cfg.day_length_hours,
                     "plumes": cfg.host_tidal_plumes, "swing_years": cfg.obliquity_period_myr * 1e6}
    start = host_orbit_terms(cfg, 0.0)
    assert 0.9 < start["share"] < 1.0
    assert start["heat"] == pytest.approx(cfg.host_tidal_heating_uncapped_wm2 * start["share"] ** -7.5)
    assert start["light"] > today["light"] and start["day_hours"] < today["day_hours"]
    # (a/a_now)^(13/2) changes at the rate the tide sets: Murray & Dermott's
    # da/dt = 3 (k2/Q) (m/M) (R/a)^5 n a, integrated.
    assert start["share"] ** 6.5 == pytest.approx(1.0 - 300.0 * terms["host_orbit_recession_per_myr"])
    orbit = em._Orbit({**MOON, "exomoon_distance_km": 1_000_000.0})
    host_kg, moon_kg = orbit.host_mass * em.EARTH_MASS_KG, orbit.moon_mass * em.EARTH_MASS_KG
    a = 1.0e9
    n = 2.0 * np.pi / (orbit.orbit_days * 86400.0)
    dadt = 3.0 * em.HOST_K2_OVER_Q * moon_kg / host_kg * (orbit.host_radius_km * 1e3 / a) ** 5 * n * a
    assert terms["host_orbit_recession_per_myr"] == pytest.approx(
        6.5 * dadt / a * em.SECONDS_PER_MYR, rel=1e-3)


def test_a_close_moon_meets_the_roche_limit_and_a_retrograde_one_falls_inward():
    from world.geologic_history import host_orbit_terms
    _, cfg = _drifting(700_000.0)
    report = host_forcing(cfg)["orbit"]
    assert report["moving"] == "outward"
    assert 0.0 < report["at_roche_limit_myr"] < 300.0
    assert host_orbit_terms(cfg, 0.0)["share"] == pytest.approx(cfg.host_orbit_floor)
    assert host_orbit_terms(cfg, 0.0)["heat"] <= 2.5
    terms, cfg = _drifting(1_000_000.0, host_obliquity_deg=170.0)
    assert terms["host_orbit_recession_per_myr"] < 0.0
    assert host_orbit_terms(cfg, 0.0)["share"] > 1.0
    assert host_forcing(cfg)["orbit"]["moving"] == "inward"


def test_a_planet_s_history_has_no_drifting_orbit():
    from world.geologic_history import host_orbit_terms
    cfg = CycleConfig()
    assert host_orbit_terms(cfg, 0.0)["share"] == 1.0
    assert "host_orbit" not in _cycle()._metrics(_cycle().state)


def test_the_tide_s_plumes_follow_its_heat_as_the_orbit_drifts():
    from world.geologic_history import host_orbit_terms
    terms, cfg = _drifting(1_000_000.0)
    # Pushed outward, the moon was nearer and hotter: more plumes then.
    assert terms["host_tidal_plumes"] == em.tidal_plume_count_for(
        terms["host_tidal_heating_uncapped_wm2"], MOON["radius_km"])
    start = host_orbit_terms(cfg, 0.0)
    assert start["plumes"] == em.tidal_plume_count_for(
        cfg.host_tidal_heating_uncapped_wm2 * start["share"] ** -7.5, MOON["radius_km"])
    assert start["plumes"] > terms["host_tidal_plumes"] > 0
    cycle = GeologicCycle(dataclasses.replace(cfg, **{**SMALL, "duration_myr": 300.0}))
    tidal = [plume for plume in cycle.plumes if plume.get("tidal")]
    assert len(tidal) == start["plumes"]
    live = lambda age: sorted(p["tidal_rank"] for p in cycle._live_plumes(age) if p.get("tidal"))
    assert live(0.0) == list(range(start["plumes"]))
    # The last placed die out first; today's are today's count.
    assert live(300.0) == list(range(terms["host_tidal_plumes"]))
    # A held orbit keeps every plume alight, as before.
    held = _cycle(**{**em.deep_time_terms(HOT_MOON), "host_orbit_recession_per_myr": 0.0})
    assert len([p for p in held._live_plumes(0.0) if p.get("tidal")]) == em.tidal_plume_count(HOT_MOON)


def test_the_tilt_s_swing_turns_at_the_pace_of_the_drifting_orbit():
    from world.geologic_history import _swing_rate, host_orbit_terms, host_swing_phase
    terms, cfg = _drifting(1_000_000.0)
    # Today's two torques make today's period.
    assert terms["host_swing_bulge_per_myr"] + terms["host_swing_star_per_myr"] == pytest.approx(
        2.0 * np.pi / cfg.obliquity_period_myr, rel=1e-4)
    # At the present the phase is the configured period's own.
    assert host_swing_phase(cfg, 300.0) == 2.0 * np.pi * 300.0 / cfg.obliquity_period_myr
    # Elsewhere it turns at the rate of the orbit there (the closed form
    # against a small difference), quicker in the past for a moon pushed out.
    for age in (20.0, 150.0, 290.0):
        slope = (host_swing_phase(cfg, age + 1e-3) - host_swing_phase(cfg, age - 1e-3)) / 2e-3
        share = host_orbit_terms(cfg, age)["share"]
        assert slope == pytest.approx(_swing_rate(cfg, share), rel=1e-5)
    assert host_orbit_terms(cfg, 0.0)["swing_years"] < host_orbit_terms(cfg, 300.0)["swing_years"]
    # Through the floor the orbit rests on: a constant rate there.
    _, close = _drifting(700_000.0)
    meets = host_forcing(close)["orbit"]["at_roche_limit_myr"]
    floor_rate = _swing_rate(close, close.host_orbit_floor)
    assert (host_swing_phase(close, meets / 2.0) - host_swing_phase(close, meets / 4.0)
            == pytest.approx(floor_rate * meets / 4.0, rel=1e-6))
    # The climate takes the tilt from it; a planet's swing is as it was.
    cycle = GeologicCycle(dataclasses.replace(cfg, **{**SMALL, "duration_myr": 300.0}))
    cycle._climate(100.0, cycle.state.elevation_m)
    from world.orbit import _seed_phase
    assert cycle._last_orbital_state["obliquity_deg"] == pytest.approx(
        cfg.obliquity_mean_deg + cfg.obliquity_amplitude_deg
        * np.sin(host_swing_phase(cfg, 100.0) + _seed_phase(cycle.cfg.seed, 11)))
    assert host_swing_phase(CycleConfig(), 100.0) is None
