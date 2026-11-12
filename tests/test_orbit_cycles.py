"""A world's orbit read the same way by every surface, and its slow cycles.

A tester asked for "a precessing gyroscopic orbit", more orbit options and
fixes. These pin the audit's fixes (the calendar on the orbit the climate
simulated, warnings that follow the closest approach), and the cycles
themselves against known cases.
"""

from __future__ import annotations

import json

from world import calendar as cal
from world.celestial import describe
from world.config import CONFIG


# ---------------------------------------------------------------- the audit

def _orbit_warning(summary):
    return next(text for text in summary["warnings"]
                if text.startswith("The closest approach brings"))


def test_the_eccentric_warning_names_the_seasons_the_near_pass_sharpens():
    # Phase 180 after northern midwinter is northern midsummer.
    summer = describe({"orbital_eccentricity": 0.3, "periapsis_phase_deg": 180.0})
    assert "northern summers are far harsher than southern" in _orbit_warning(summer)
    winter = describe({"orbital_eccentricity": 0.3, "periapsis_phase_deg": 0.0})
    assert "southern summers are far harsher than northern" in _orbit_warning(winter)
    # Phase 90 is the spring equinox: neither hemisphere's summer.
    equinox = describe({"orbital_eccentricity": 0.3, "periapsis_phase_deg": 90.0})
    assert "springs and autumns" in _orbit_warning(equinox)


def test_precession_on_a_circular_orbit_says_it_moves_no_season():
    circular = describe({"orbital_eccentricity": 0.0,
                         "precession_period_years": 21000.0})
    assert any("circular orbit precession moves no season" in text
               for text in circular["warnings"])
    eccentric = describe({"orbital_eccentricity": 0.1,
                          "precession_period_years": 21000.0})
    assert not any("moves no season" in text for text in eccentric["warnings"])


def test_a_saved_worlds_calendar_follows_the_orbit_its_climate_ran(tmp_path):
    # A Deep Time era simulated its own eccentricity and closest approach,
    # which the config does not carry.
    (tmp_path / "orbital_forcing.json").write_text(json.dumps({
        "orbital_state": {"obliquity_deg": 21.5, "eccentricity": 0.2,
                          "precession_deg": 180.0}}))
    calendar = cal.world_calendar(str(tmp_path), CONFIG)
    assert calendar["orbital_eccentricity"] == 0.2
    assert calendar["axial_tilt_deg"] == 21.5
    assert calendar["periapsis"]["northern_season"] == "summer"
    shortest = min(calendar["seasons"], key=lambda row: row["length_days"])
    assert shortest["id"] in ("spring", "summer")
    # Without the record the config is all there is.
    assert cal.world_calendar(str(tmp_path / "missing"), CONFIG) == cal.build_calendar(CONFIG)


def test_an_ordinary_worlds_calendar_is_unchanged_by_its_record(tmp_path):
    from world.orbit import fixed_orbital_state
    state = fixed_orbital_state(CONFIG).to_dict()
    (tmp_path / "orbital_forcing.json").write_text(json.dumps({"orbital_state": state}))
    assert cal.world_calendar(str(tmp_path), CONFIG) == cal.build_calendar(CONFIG)
