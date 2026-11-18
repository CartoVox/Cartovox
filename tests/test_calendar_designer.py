"""The cultures' calendars: months, weekdays, eras and festivals on the world's year."""
import json
import math
import os

import pytest

from world import calendar as cal
from world import calendar_designer as cd
from world import calendar_export as ce
from world import campaign as campaigns

EARTH = dict(year_length_days=365.2422, day_length_hours=24.0,
             moon_orbital_period_days=27.3217, axial_tilt_deg=23.44)


@pytest.fixture
def earth():
    return cal.build_calendar(**EARTH)


@pytest.fixture
def world(tmp_path):
    """A world with two cultures of one tongue and no saved fields."""
    with open(tmp_path / "world_config.json", "w") as handle:
        json.dump({"year_length_days": 402.0, "day_length_hours": 26.0}, handle)
    summary = {"planet": {"seed": 7},
               "names": {"cultures": {"C1": "The Celen", "C2": "The Orenen"},
                         "languages": {"C1": "aeloria", "C2": "aeloria"},
                         "cities": {"C1": "Celebion", "C2": "Orenedor"}},
               "cradles": [{"lat": 23.5, "lon": -46.5}, {"lat": -12.0, "lon": 8.0}]}
    with open(tmp_path / "world_summary.json", "w") as handle:
        json.dump(summary, handle)
    return str(tmp_path)


def design(months=12, weekdays=7, rule="outside_days", **extra):
    return {"months": [{"name": f"M{index + 1}"} for index in range(months)],
            "weekdays": [{"name": f"W{index + 1}"} for index in range(weekdays)],
            "era": {"name": "Crown", "short": "AC", "start_year": 412},
            "intercalation": {"rule": rule, "name": "Hollow Days"}, "festivals": [], **extra}


def test_a_moon_world_keeps_months_by_the_moon(earth):
    shape = cd.layout(earth)
    assert shape["lunar"] and shape["months"] == 12
    assert shape["month_days"] == pytest.approx(29.5306, abs=1e-3)
    # Twelve moons fall ten whole days short of the year: those are days outside.
    assert shape["outside_days"] == 10
    assert cd.layout(earth, "last_month")["outside_days"] == 0


def test_a_moonless_world_divides_its_year_by_agreement():
    moonless = cal.build_calendar(year_length_days=300.0, moon_mass_lunar=0.0,
                                  moon_orbital_period_days=27.0)
    shape = cd.layout(moonless)
    assert not shape["lunar"] and shape["months"] == 12 and shape["month_days"] == 25.0
    assert shape["outside_days"] == 0


def test_the_named_month_is_the_month_the_world_calendar_counts(earth):
    keeper = design()
    for day in (0, 29, 30, 200, 354):
        named = cd.civil_date(keeper, earth, day)
        assert named["month_index"] == cal.date_for_day(earth, day)["month_index"]
        assert named["text"].endswith(", 412 AC")
    # Day 360 is past the twelfth moon: one of the days outside the months.
    outside = cd.civil_date(keeper, earth, 360)
    assert outside["month_index"] is None and outside["month_name"] == "Hollow Days"
    folded = cd.civil_date(design(rule="last_month"), earth, 360)
    assert folded["month_index"] == 11 and folded["day_of_month"] > 29


def test_weekdays_run_on_across_years_and_years_count_from_the_era(earth):
    keeper = design(weekdays=5)
    assert cd.civil_date(keeper, earth, 0)["weekday"] == "W1"
    assert cd.civil_date(keeper, earth, 366)["weekday"] == "W2"
    assert cd.civil_date(keeper, earth, 366)["year"] == 413
    hook = cal.date_for_day(earth, 30, keeper)
    assert hook["named"]["long"].startswith("W1, 1 M2")


def test_the_leap_day_falls_in_the_years_that_carry_it(earth):
    lengths = [len(cd.year_days(design(), earth, year)) for year in range(8)]
    assert set(lengths) == {365, 366} and lengths.count(366) == 2


def test_festivals_fall_on_their_day_and_monthly_ones_on_every_moon(earth):
    keeper = design(festivals=[
        {"id": "a", "name": "Year's Turning", "day_of_year": 0},
        {"id": "b", "name": "Full Moon", "day_of_year": 14.77, "recurrence": "monthly"}])
    assert cd.civil_date(keeper, earth, 0)["festivals"] == ["Year's Turning"]
    full = [day for day in range(365) if "Full Moon" in (cd.civil_date(keeper, earth, day).get("festivals") or [])]
    assert len(full) == 12 and full[0] == 14


def test_an_author_festival_is_given_by_month_and_day(earth):
    saved = cd.normalise({**design(), "id": "C9",
                          "festivals": [{"name": "Founding", "kind": "founding", "month": 2, "day": 5}]}, earth)
    feast = saved["festivals"][0]
    assert feast["kind"] == "founding"
    date = cd.civil_date(saved, earth, feast["day_of_year"])
    assert (date["month_index"], date["day_of_month"]) == (2, 5)


def test_each_culture_is_given_a_calendar_in_its_tongue(world):
    listed = cd.list_calendars(world)
    first, second = listed["calendars"]
    assert first["id"] == "C1" and first["status"] == "generated" and first["language"] == "aeloria"
    assert len(first["months"]) == first["layout"]["months"]
    assert len({row["name"] for row in first["months"]}) == len(first["months"])
    # Two cultures of one tongue speak dialects: their months are not the same.
    assert [row["name"] for row in first["months"]] != [row["name"] for row in second["months"]]
    kinds = {row["kind"] for row in first["festivals"]}
    assert {"new_year", "solstice", "equinox", "full_moon"} <= kinds
    # The same world gives the same calendar on every read.
    assert cd.list_calendars(world)["calendars"][0]["months"] == first["months"]


def test_a_saved_calendar_is_kept_and_a_reset_forgets_it(world):
    first = cd.list_calendars(world)["calendars"][0]
    first["months"][0]["name"] = "Hearthmoon"
    first["era"] = {"name": "Reign", "short": "AR", "start_year": 412}
    saved = cd.update_calendars(world, {"calendar": first})["calendars"][0]
    assert saved["status"] == "authored" and saved["months"][0]["name"] == "Hearthmoon"
    assert json.load(open(os.path.join(world, cd.CALENDAR_FILE)))["calendars"][0]["id"] == "C1"
    assert cd.civil_date(saved, cd.world_calendar(world), 3)["text"] == "4 Hearthmoon, 412 AR"
    after = cd.update_calendars(world, {"action": "reset", "calendar_id": "C1"})["calendars"][0]
    assert after["status"] == "generated" and after["months"][0]["name"] != "Hearthmoon"


def test_the_campaign_clock_reads_in_a_cultures_calendar(world):
    campaigns.update_campaigns(world, {"action": "create", "name": "Road"})
    data = campaigns.update_campaigns(world, {"action": "set_calendar", "calendar": "C1"})
    campaign = data["campaigns"][0]
    assert campaign["calendar"] == "C1"
    assert campaign["clock_label"].startswith("Day 1 · ") and campaign["calendar_date"]["year"] == 1
    from world.campaign_today import today
    read = today(world)
    assert read["calendar"] == "C1" and read["date"]["text"] == campaign["calendar_date"]["text"]
    assert read["weather"] is None and "party token" in read["note"]


def test_a_journey_and_its_saved_track_read_the_campaigns_own_dates(world):
    first = cd.list_calendars(world)["calendars"][0]
    first["months"][0]["name"] = "Holtenatt"
    cd.update_calendars(world, {"calendar": first})
    campaigns.update_campaigns(world, {"action": "create", "name": "Road"})
    campaign_id = campaigns.update_campaigns(world, {"action": "set_calendar", "calendar": "C1"})["active_id"]
    result = {"travel_days": 2.4, "journal": [{"day": 1, "until": 1, "title": "Day 1"},
                                              {"day": 2, "until": 3, "title": "Days 2–3"}]}
    dated = campaigns.date_journey(world, campaign_id, result)
    first_day, rest = dated["journal"]
    assert first_day["campaign_date"] == "1 Holtenatt" and "campaign_until" not in first_day
    assert (rest["campaign_date"], rest["campaign_until"]) == ("2 Holtenatt", "3 Holtenatt")
    assert dated["campaign_dates"] == {"campaign_id": campaign_id, "start_day": 0, "days": 3,
                                       "departure": "1 Holtenatt", "arrival": "4 Holtenatt"}
    # Saved to the campaign, the journey keeps its day and reads its dates back.
    data = campaigns.update_campaigns(world, {"action": "save_track", "track": {
        "title": "To the fen", "coordinates": [[0, 0], [1, 1]], "start_day": 0, "days": 3}})
    track = data["campaigns"][0]["tracks"][0]
    assert (track["departure_label"], track["arrival_label"]) == ("1 Holtenatt", "4 Holtenatt")
    # Without a culture's calendar the campaign's own day count is used.
    campaigns.update_campaigns(world, {"action": "set_calendar", "calendar": ""})
    plain = campaigns.date_journey(world, campaign_id, {"travel_days": 1, "journal": [{"day": 1}]})
    assert plain["journal"][0]["campaign_date"].startswith("month ") or plain["journal"][0]["campaign_date"] == "Day 1"
    assert campaigns.date_journey(world, "nope", {"journal": []}) == {"journal": []}


def test_the_year_sheet_and_simple_calendar(earth):
    keeper = design(festivals=[{"id": "a", "name": "Year's Turning", "day_of_year": 0, "recurrence": "yearly"}])
    keeper["id"] = "C1"
    sheet = ce.sheet_days(keeper, earth, 1)
    assert sum(len(row["days"]) for row in sheet["months"]) == 365
    assert sheet["months"][-1]["name"] == "Hollow Days"
    assert sum(1 for row in sheet["months"] for day in row["days"] if day["moon"] == "full") >= 12
    exported = ce.simple_calendar(keeper, earth, "Test")
    calendar = exported["calendars"][0]
    assert sum(row["numberOfDays"] for row in calendar["months"]) == 365
    assert calendar["months"][-1]["intercalary"] is True
    assert calendar["leapYear"] == {"rule": "custom", "customMod": 4}
    assert len(calendar["weekdays"]) == 7 and calendar["moons"][0]["cycleLength"] == pytest.approx(29.5306, abs=1e-3)
    assert exported["notes"][calendar["id"]][0]["name"] == "Year's Turning"


def test_a_scene_day_reads_in_the_nearest_cultures_calendar_and_checks_flag_its_festivals(world):
    from world.manuscript.links import _festival_issues
    near_second = cd.local_date(world, -10.0, 10.0, 0)
    assert near_second["calendar"] == "C2" and near_second["text"].startswith("1 ")
    keeper = cd.list_calendars(world)["calendars"][0]
    keeper["festivals"] = [{"id": "f", "name": "Lantern Night", "day_of_year": 40, "recurrence": "yearly",
                            "kind": "custom"}]
    cd.update_calendars(world, {"calendar": keeper})
    feast = cd.local_date(world, 23.0, -46.0, 40)
    assert feast["calendar"] == "C1" and feast["festivals"] == ["Lantern Night"]
    assert cd.local_date(world, None, None, 40) is None
    place = {"name": "Celebion", "lat": 23.0, "lon": -46.0}
    readings = {}
    found, = _festival_issues(world, {"id": "s1"}, "Chapter 1", place, 41, readings)
    assert found["kind"] == "festival" and found["confidence"] == "low" and "Lantern Night" in found["message"]
    assert _festival_issues(world, {"id": "s1"}, "Chapter 1", place, 42, readings) == []


def test_a_tongue_with_a_small_dictionary_names_its_months_in_its_own_words(world, monkeypatch):
    """A tongue with no root for the moon, frost or the sun is given roots
    coined from its own stems, never the English 'Frostmoon'."""
    from world import names, tongues
    tiny = {**names.FAMILIES["aeloria"], "prefixes": [], "suffixes": [],
            "stems": names._parse_lex("""
korvan|a stone wall|stone
teshu|the river ford|water
mirak|a high pass|stone,land
""")}
    monkeypatch.setattr(tongues, "specs_from_world_dir", lambda _world: {"tongue:tiny": tiny})
    culture = {"id": "C1", "name": "The Tiny", "language": "tongue:tiny", "lat": 23.5, "lon": -46.5}
    made = cd.generate(world, culture, cd.world_calendar(world))
    english = {f"{word.title()}{end}" for words in cd.SEASON_WORDS.values() for word in words
               for end in ("moon", "month")}
    given = [row["name"] for row in made["months"]]
    assert not english & set(given) and len(set(given)) == len(given)
    assert not {f"{word.title()}day" for word in cd.WEEKDAY_WORDS} & {row["name"] for row in made["weekdays"]}
    # The coined roots say what they mean, and the same world coins them again.
    assert any("moon" in row["meaning"] for row in made["months"])
    assert cd.generate(world, culture, cd.world_calendar(world))["months"] == made["months"]


@pytest.mark.parametrize("sun,swing,turns", [
    ("fixed", .5, []), ("circling", 0, []),
    ("circling", .5, [0.0, 201.0]), ("twin", .5, [0.0, 201.0]),
])
def test_sheet_calendars_follow_the_suns_path_and_have_civil_months(world, sun, swing, turns):
    with open(os.path.join(world, "world_config.json"), "w") as handle:
        json.dump({"world_shape": "flat", "flat_sun": sun, "flat_season_swing": swing,
                   "day_length_hours": 26, "year_length_days": 402}, handle)
    calendar = cd.world_calendar(world)
    assert calendar["year"]["hours"] == 402 * 26
    assert [mark["day_of_year"] for mark in calendar["marks"]] == turns
    assert calendar["seasons"] == [] and calendar["month"] is None
    design = cd.list_calendars(world)["calendars"][0]
    assert len(design["months"]) == 12
    assert not {"solstice", "equinox", "full_moon"}.intersection(
        festival["kind"] for festival in design["festivals"])
    assert cd.civil_date(design, calendar, 402)["year"] == design["era"]["start_year"] + 1
    imported = ce.simple_calendar(design, calendar)["calendars"][0]
    assert imported["moons"] == []
    assert sum(not month["intercalary"] for month in imported["months"]) == 12
