"""Days on a world whose turn is too slow to be one (world/calendar.py)."""

import math

import pytest

from world import calendar as cal
from world import calendar_designer as cd

LOCKED = {"year_length_days": 1.0, "day_length_hours": 665.3, "moon_orbital_period_days": 27.3,
          "moon_mass_lunar": 1.0, "illumination_mode": "fixed", "spin_orbit_resonance": "1:1"}
SLOW = {"year_length_days": 88.0, "day_length_hours": 100.0, "moon_orbital_period_days": 6.0,
        "moon_mass_lunar": 1.0, "axial_tilt_deg": 20.0}


@pytest.mark.parametrize("hours", [1.0, 6.0, 24.0, 26.0, 40.0, 48.0])
def test_a_day_people_live_by_stays_the_planets_own(hours):
    calendar = cal.build_calendar({"year_length_days": 402.0, "day_length_hours": hours,
                                   "moon_orbital_period_days": 27.0})
    assert cal.counted_calendar(calendar) is calendar
    assert cal.counted_day_note(calendar) is None
    assert cal.hours_in_day(calendar, hours) == hours
    assert cal.turns_of(calendar, 12.5) == 12.5


def test_a_slow_world_counts_days_of_24_hours():
    turns = cal.build_calendar(SLOW)
    counted = cal.counted_calendar(turns)
    k = 100.0 / 24.0
    assert counted["day"]["hours"] == 24.0 and counted["day"]["turn_hours"] == 100.0
    assert counted["year"]["days"] == pytest.approx(88.0 * k, abs=1e-3)
    assert counted["year"]["hours"] == turns["year"]["hours"]
    assert counted["month"]["synodic_days"] == pytest.approx(turns["month"]["synodic_days"] * k, abs=1e-3)
    assert sum(row["length_days"] for row in counted["seasons"]) == pytest.approx(88.0 * k, abs=0.01)
    # The same moment is the same season and the same phase of the moon.
    for day in (0.5, 20.0, 61.3):
        a, b = cal.date_for_day(turns, day), cal.date_for_day(counted, day * k)
        assert a["season"] == b["season"]
        assert a["moon_phase"] == pytest.approx(b["moon_phase"], abs=1e-3)
    assert cal.turns_of(counted, 88.0 * k) == pytest.approx(88.0)
    assert cal.counted_calendar(counted) is counted
    assert "100" in str(cal.counted_day_note(counted))
    said = " ".join(cal.describe(counted))
    assert "days of 24 hours" in said and "100.0 hours" in said and "local days" not in said


@pytest.mark.parametrize("cfg", [LOCKED, {**LOCKED, "day_length_hours": 117.0}, {**LOCKED, "moon_mass_lunar": 0.0},
                                 {**LOCKED, "day_length_hours": 2000.0}])
@pytest.mark.parametrize("rule", cd.RULES)
def test_a_culture_on_a_locked_world_keeps_no_one_day_months(cfg, rule):
    counted = cal.counted_calendar(cal.build_calendar(cfg))
    shape = cd.layout(counted, rule)
    whole = math.floor(counted["year"]["days"])
    assert shape["month_days"] >= min(whole, cd.SHORTEST_TWELFTH_DAYS)
    design = {"months": [], "intercalation": {"rule": rule}}
    dates = cd.year_days(design, counted, 0)
    assert len(dates) == math.ceil(counted["year"]["days"])
    assert max(row["day_of_month"] for row in dates) > 1


def test_an_ordinary_years_months_are_as_they_were():
    counted = cal.counted_calendar(cal.build_calendar({"year_length_days": 402.0, "day_length_hours": 26.0,
                                                       "moon_mass_lunar": 0.0}))
    assert (cd.layout(counted)["months"], cd.layout(counted)["month_days"]) == (12, 33.0)
    assert "counted_days" not in cd.normalise({"name": "A"}, counted)


def test_a_feast_saved_in_turns_keeps_its_moment():
    counted = cal.counted_calendar(cal.build_calendar(SLOW))
    k = 100.0 / 24.0
    old = {"name": "A", "festivals": [{"id": "f", "name": "Feast", "day_of_year": 44.0}],
           "hearth": {"sowing_day": 10.0, "harvest_day": 50.0, "growing_days": 40.0}}
    saved = cd.normalise(old, counted)
    assert saved["festivals"][0]["day_of_year"] == pytest.approx(44.0 * k, abs=1e-2)
    assert saved["hearth"]["harvest_day"] == pytest.approx(50.0 * k)
    assert saved["counted_days"] is True
    again = cd.normalise(saved, counted)
    assert again["festivals"][0]["day_of_year"] == saved["festivals"][0]["day_of_year"]
    assert again["hearth"] == saved["hearth"]
