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


def test_the_giant_host_card_no_longer_says_deep_time_knows_nothing_of_it():
    text = " ".join(em.APPROXIMATIONS)
    assert "knows nothing" not in text
    assert "Deep Time holds today's orbit" in text
