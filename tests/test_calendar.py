"""A world's calendar, derived from its own orbit rather than invented.

Most fantasy calendars are twelve months of thirty days with a festival to
soak up the remainder — Earth's calendar with the names changed. A world whose
year, day, moon, tilt and eccentricity have all been simulated can do better,
because its calendar is a fact about it.

Earth is the control throughout: the same arithmetic applied to Earth's own
numbers has to reproduce Earth's own calendar, or it is not derivation.
"""

import math
import unittest

from world import calendar as cal
from world.config import CONFIG
from world.presets import get_preset_config

# Earth's perihelion, on 3 January, falls 13 degrees of the year after the
# northern midwinter solstice: solar longitude 283.
EARTH = dict(year_length_days=365.2422, day_length_hours=24.0,
             moon_orbital_period_days=27.3217, axial_tilt_deg=23.44,
             orbital_eccentricity=0.0167, longitude_of_periapsis_deg=103.0)


class SynodicTests(unittest.TestCase):
    def test_earths_month_comes_out_right(self):
        # The real synodic month is 29.5306 days.
        self.assertAlmostEqual(
            cal.synodic_period_days(27.3217, 365.2422), 29.5306, places=3)

    def test_a_synodic_month_is_longer_than_the_orbit(self):
        # The planet has moved meanwhile, so the moon has to catch up.
        self.assertGreater(cal.synodic_period_days(27.0, 400.0), 27.0)

    def test_a_moon_locked_to_the_year_never_changes_phase(self):
        self.assertEqual(cal.synodic_period_days(365.0, 365.0), float("inf"))

    def test_no_moon_yields_no_period(self):
        self.assertEqual(cal.synodic_period_days(0.0, 365.0), 0.0)


class SeasonTests(unittest.TestCase):
    def test_a_circular_orbit_has_four_equal_seasons(self):
        seasons = cal.season_lengths(
            cal.season_boundaries(400.0, 0.0, 0.0), 400.0)
        for row in seasons:
            self.assertAlmostEqual(row["length_days"], 100.0, places=3)

    def test_earths_seasons_are_unequal_by_about_five_days(self):
        # Northern winter really is shorter than northern summer, because
        # the planet is closest to the sun in January and moves fastest.
        calendar = cal.build_calendar(None, **EARTH)
        self.assertAlmostEqual(calendar["season_inequality_days"], 4.7,
                               delta=0.6)
        lengths = {row["id"]: row["length_days"]
                   for row in calendar["seasons"]}
        self.assertGreater(lengths["summer"], lengths["winter"])

    def test_an_eccentric_orbit_makes_the_inequality_dramatic(self):
        calendar = cal.build_calendar(get_preset_config("eccentric_orbit"))
        self.assertGreater(calendar["season_inequality_days"], 40.0)

    def test_the_seasons_add_up_to_the_year(self):
        for eccentricity in (0.0, 0.2, 0.6):
            calendar = cal.build_calendar(
                None, year_length_days=400.0, day_length_hours=24.0,
                moon_orbital_period_days=28.0,
                orbital_eccentricity=eccentricity)
            total = sum(row["length_days"] for row in calendar["seasons"])
            self.assertAlmostEqual(total, 400.0, places=2)

    def test_the_year_starts_at_the_spring_equinox(self):
        marks = cal.season_boundaries(400.0, 0.3, 40.0)
        self.assertEqual(marks[0]["id"], "spring_equinox")
        self.assertAlmostEqual(marks[0]["day_of_year"], 0.0, places=6)

    def test_every_mark_falls_inside_the_year(self):
        for periapsis in (0.0, 90.0, 200.0, 350.0):
            for mark in cal.season_boundaries(400.0, 0.4, periapsis):
                self.assertGreaterEqual(mark["day_of_year"], 0.0)
                self.assertLess(mark["day_of_year"], 400.0)


class CalendarTests(unittest.TestCase):
    def test_earths_calendar_reproduces_earths_own_numbers(self):
        calendar = cal.build_calendar(None, **EARTH)
        self.assertEqual(calendar["month"]["whole_months_in_a_year"], 12)
        self.assertAlmostEqual(calendar["week"]["days"], 7.38, places=2)
        self.assertEqual(calendar["day"]["ratio_to_earth_day"], 1.0)
        self.assertAlmostEqual(calendar["year"]["ratio_to_earth_year"], 1.0,
                               places=3)

    def test_this_worlds_default_planet_gets_its_own_calendar(self):
        calendar = cal.build_calendar(CONFIG)
        self.assertEqual(calendar["day"]["hours"], CONFIG.day_length_hours)
        self.assertEqual(calendar["year"]["days"], CONFIG.year_length_days)
        self.assertGreater(calendar["month"]["whole_months_in_a_year"], 0)

    def test_the_leftover_days_are_stated_rather_than_hidden(self):
        calendar = cal.build_calendar(CONFIG)
        intercalation = calendar["intercalation"]
        self.assertIn("days_left_over", intercalation)
        self.assertNotEqual(intercalation["days_left_over"], 0.0)
        self.assertIn("years_until_a_whole_month_drifts", intercalation)

    def test_a_year_of_whole_months_says_so(self):
        calendar = cal.build_calendar(
            None, year_length_days=280.0, day_length_hours=24.0,
            moon_orbital_period_days=cal.synodic_period_days(0.0, 0.0) or 0.0)
        # No moon at all: the note has to explain the absence.
        self.assertIsNone(calendar["month"])
        self.assertIn("no moon", calendar["intercalation"]["note"])

    def test_a_moonless_world_has_no_months_or_weeks(self):
        calendar = cal.build_calendar(
            None, year_length_days=400.0, day_length_hours=20.0,
            moon_orbital_period_days=0.0)
        self.assertIsNone(calendar["month"])
        self.assertIsNone(calendar["week"])
        self.assertTrue(calendar["seasons"])

    def test_the_description_reads_as_prose(self):
        lines = cal.describe(cal.build_calendar(CONFIG))
        self.assertTrue(lines)
        for line in lines:
            self.assertTrue(line.endswith("."), line)


class DateTests(unittest.TestCase):
    def setUp(self):
        self.calendar = cal.build_calendar(CONFIG)

    def test_a_day_maps_to_a_season_month_and_moon_phase(self):
        date = cal.date_for_day(self.calendar, 180.0)
        self.assertIn(date["season"],
                      {row["id"] for row in self.calendar["seasons"]})
        self.assertGreaterEqual(date["month_index"], 0)
        self.assertGreaterEqual(date["moon_phase"], 0.0)
        self.assertLess(date["moon_phase"], 1.0)

    def test_the_year_wraps(self):
        year = self.calendar["year"]["days"]
        self.assertEqual(cal.date_for_day(self.calendar, 0.0)["day_of_year"],
                         cal.date_for_day(self.calendar, year)["day_of_year"])
        self.assertEqual(
            cal.date_for_day(self.calendar, -1.0)["day_of_year"],
            cal.date_for_day(self.calendar, year - 1.0)["day_of_year"])

    def test_every_day_of_the_year_lands_in_exactly_one_season(self):
        year = int(self.calendar["year"]["days"])
        for day in range(0, year, 7):
            self.assertIsNotNone(cal.date_for_day(self.calendar, day)["season"])

    def test_a_moonless_calendar_still_dates_a_day(self):
        calendar = cal.build_calendar(
            None, year_length_days=400.0, day_length_hours=20.0,
            moon_orbital_period_days=0.0)
        date = cal.date_for_day(calendar, 123.0)
        self.assertIsNotNone(date["season"])
        self.assertNotIn("month_index", date)


class MoonlessTests(unittest.TestCase):
    """A moon of no mass is a world without a moon.

    That is what "moonless" in the world brief sets, and the settings clamp
    the moon's orbital period to at least a tenth of a day, so the period
    alone can never say there is no moon.
    """

    def test_no_mass_means_no_moon_and_a_missing_mass_means_the_default_moon(self):
        for value in (0, 0.0, -1.0, "0"):
            self.assertTrue(cal.is_moonless(value), value)
        for value in (None, "", "heavy", 1.0, 0.01, 4.6):
            self.assertFalse(cal.is_moonless(value), value)

    def test_a_massless_moon_keeps_no_months_whatever_its_orbit(self):
        calendar = cal.build_calendar(None, **EARTH, moon_mass_lunar=0.0)
        self.assertIsNone(calendar["month"])
        self.assertIsNone(calendar["week"])
        self.assertIn("no moon", calendar["intercalation"]["note"])
        self.assertNotIn("days_left_over", calendar["intercalation"])
        # Everything the sun decides is untouched.
        with_moon = cal.build_calendar(None, **EARTH)
        for key in ("day", "year", "marks", "seasons", "season_inequality_days"):
            self.assertEqual(calendar[key], with_moon[key], key)

    def test_a_saved_moonless_world_has_no_months(self):
        # Through the saved-settings path a real world takes, where the
        # orbital period is clamped rather than zero.
        from world.config import load_saved_config
        cfg, _report = load_saved_config({"moon_mass_lunar": 0.0,
                                          "moon_orbital_period_days": 0.0})
        self.assertGreater(cfg.moon_orbital_period_days, 0.0)
        calendar = cal.build_calendar(cfg)
        self.assertIsNone(calendar["month"])
        self.assertIsNone(calendar["week"])

    def test_the_brief_word_moonless_is_what_the_calendar_reads(self):
        import re
        from world import brief
        cue = next(row for row in brief.THESIS_SETTING_CUES
                   if re.search(row[0], "a moonless world", re.I))
        self.assertTrue(cal.is_moonless(cue[1]["moon_mass_lunar"]))

    def test_a_moonless_date_has_a_season_but_no_month_week_or_phase(self):
        calendar = cal.build_calendar(None, **EARTH, moon_mass_lunar=0.0)
        for day in (0.0, 14.8, 123.0, 300.5):
            date = cal.date_for_day(calendar, day)
            self.assertIsNotNone(date["season"])
            for key in ("month_index", "day_of_month", "moon_phase", "day_of_week"):
                self.assertNotIn(key, date)

    def test_a_moonless_description_speaks_of_no_moon(self):
        lines = cal.describe(cal.build_calendar(None, **EARTH, moon_mass_lunar=0.0))
        self.assertTrue(any("no moon" in line for line in lines), lines)
        self.assertFalse(any(line.startswith("A month") for line in lines), lines)

    def test_a_moon_locked_to_the_year_is_a_moon_with_one_phase(self):
        calendar = cal.build_calendar(
            None, year_length_days=365.0, day_length_hours=24.0,
            moon_orbital_period_days=365.0)
        self.assertIsNone(calendar["month"])
        note = calendar["intercalation"]["note"]
        self.assertNotIn("no moon", note)
        self.assertIn("same phase all year", note)

    def test_a_world_with_a_moon_is_unchanged(self):
        # Neutrality: stating the default moon, or any real mass, gives the
        # calendar a world that never mentions its moon's mass already had.
        default = cal.build_calendar(None, **EARTH)
        self.assertEqual(cal.build_calendar(None, **EARTH, moon_mass_lunar=1.0), default)
        self.assertEqual(cal.build_calendar(None, **EARTH, moon_mass_lunar=0.01), default)
        self.assertEqual(cal.build_calendar(CONFIG)["month"]["synodic_days"],
                         round(cal.synodic_period_days(CONFIG.moon_orbital_period_days,
                                                       CONFIG.year_length_days), 4))


if __name__ == "__main__":
    unittest.main()


def test_a_sun_that_never_moves_makes_no_seasons():
    """A planet locked to its star listed equinoxes and solstices, and its
    weather, journeys and feasts were dated by seasons that never came."""
    from world.calendar import date_for_day, describe, seasonless
    locked = {"illumination_mode": "fixed", "spin_orbit_resonance": "1:1", "year_length_days": 1.0,
              "day_length_hours": 930.0}
    calendar = cal.build_calendar(locked)
    assert seasonless(locked) and calendar["seasonless"]
    assert calendar["marks"] == calendar["seasons"] == []
    assert date_for_day(calendar, 0.4)["season"] is None
    said = " ".join(describe(calendar))
    assert "no seasons" in said and "through the seasons" not in said
    turning = {"illumination_mode": "rotating"}
    assert not seasonless(turning) and len(cal.build_calendar(turning)["seasons"]) == 4


def test_a_tilted_doughnut_has_its_seasons_and_a_ring_none():
    from world.calendar import seasonless
    doughnut = {"world_shape": "flat", "flat_edge": "torus", "flat_season_swing": 0.0,
                "axial_tilt_deg": 23.44, "year_length_days": 100.0}
    assert [row["day_of_year"] for row in cal.build_calendar(doughnut)["marks"]] == [0.0, 25.0, 50.0, 75.0]
    assert not seasonless(doughnut) and seasonless({**doughnut, "axial_tilt_deg": 0.0})
    ring = {"world_shape": "flat", "flat_edge": "ring", "flat_season_swing": 0.0}
    assert seasonless(ring) and cal.build_calendar(ring)["seasonless"]
    lamp = {"world_shape": "flat", "flat_sun": "fixed"}
    assert seasonless(lamp) and not seasonless({**lamp, "flat_sun": "circling"})


def test_a_journey_is_offered_no_season_where_there_is_none(tmp_path):
    import json
    from world.travel_settings import season_choices
    for name, mode, count in (("locked", "fixed", 1), ("turning", "rotating", 5)):
        folder = tmp_path / name
        folder.mkdir()
        (folder / "world_config.json").write_text(json.dumps({"illumination_mode": mode}))
        assert len(season_choices(str(folder))) == count


def test_a_ring_whose_lamp_bobs_or_whose_plane_tilts_keeps_its_seasons(monkeypatch):
    from world import ring_system
    from world.calendar import seasonless
    ring = {"world_shape": "flat", "flat_edge": "ring", "flat_season_swing": 0.0}
    assert not seasonless({**ring, "ring_lamp_swing_deg": 12.0})
    system = {"star": {"light_source": "central"}, "rings": []}
    monkeypatch.setattr(ring_system, "system_for_ring_dir", lambda _dir: ("", system, {"id": "a"}))
    monkeypatch.setattr(ring_system, "resolve_ring", lambda _system, _id: {"id": "a", "plane": {"tilt_deg": 30.0}})
    assert not seasonless(ring, "somewhere")
    assert "seasonless" not in cal.build_calendar(ring, world_dir="somewhere")
