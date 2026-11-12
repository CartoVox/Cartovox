"""A calendar's leap month, the Chronicle's foundings as festivals, and a stale calendar save refused."""
import pytest

from world import calendar as cal
from world import calendar_designer as cd
from world import calendar_export as ce
from test_calendar_designer import EARTH, design, world  # noqa: F401 (fixtures)


@pytest.fixture
def earth():
    return cal.build_calendar(**EARTH)


def lunisolar(**leap):
    keeper = design(intercalation={"rule": "outside_days", "name": "Hollow Days",
                                   "leap_month": {"every": 3, "days": 33, "after": 5, "name": "Greymoon", **leap}})
    keeper["era"]["start_year"] = 1
    return keeper


def test_years_whose_number_divides_by_the_rule_carry_the_leap_month(earth):
    keeper = cd.normalise(lunisolar(), earth)
    assert keeper["intercalation"]["leap_month"] == {"every": 3, "days": 33, "after": 5, "name": "Greymoon", "meaning": ""}
    common = 12 * earth["month"]["synodic_days"]
    lengths = [cd.civil_year_start(keeper, earth, index + 1) - cd.civil_year_start(keeper, earth, index)
               for index in range(6)]
    # Years 1, 2, 4, 5 are twelve moons; years 3 and 6 add the 33-day Greymoon.
    assert [round(length - common, 6) for length in lengths] == [0, 0, 33, 0, 0, 33]
    assert abs(len(cd.year_days(keeper, earth, 2)) - (common + 33)) <= 1
    third = cd.civil_year_start(keeper, earth, 2)
    into = third + 6 * earth["month"]["synodic_days"] + 2
    date = cd.civil_date(keeper, earth, into)
    assert date["year"] == 3 and date["leap_year"] is True and date["leap_month"] is True
    assert date["month_name"] == "Greymoon" and date["day_of_month"] == 3
    after = cd.civil_date(keeper, earth, third + 6 * earth["month"]["synodic_days"] + 33 + 1)
    assert after["month_index"] == 6 and after["day_of_month"] == 2
    # No days outside the months in a leap-month calendar.
    assert all(row["month_index"] is not None or row.get("leap_month") for row in cd.year_days(keeper, earth, 0))


def test_the_designer_says_how_far_it_runs_from_the_sun(earth):
    keeper = cd._decorate(cd.normalise(lunisolar(), earth), earth)
    facts = keeper["layout"]["leap_month"]
    # 3 × 354.37 + 33 = 1096.1 against 3 × 365.24 = 1095.7 days.
    assert facts["drift_days"] == pytest.approx(0.38, abs=0.05)
    assert keeper["layout"]["suggested_leap_days"]["3"] == 33


def test_the_leap_month_reaches_the_year_sheet_and_both_calendar_files(earth):
    keeper = cd.normalise(lunisolar(), earth)
    keeper["id"] = "C1"
    sheet = ce.sheet_days(keeper, earth, 2)
    assert [row["name"] for row in sheet["months"]][6] == "Greymoon" and len(sheet["months"]) == 13
    simple = ce.simple_calendar(keeper, earth, "Test")["calendars"][0]
    assert simple["leapYear"] == {"rule": "custom", "customMod": 3}
    grey = simple["months"][6]
    assert (grey["name"], grey["numberOfDays"], grey["numberOfLeapYearDays"]) == ("Greymoon", 0, 33)
    assert sum(row["numberOfLeapYearDays"] for row in simple["months"]) - sum(row["numberOfDays"] for row in simple["months"]) == 33
    fantasy = ce.fantasy_calendar(keeper, earth, "Test")["static_data"]["year_data"]
    assert fantasy["timespans"][6] == {"name": "Greymoon", "type": "month", "interval": 3, "offset": 0, "length": 33}
    assert fantasy["leap_days"] == []


def test_a_bad_rule_is_dropped_and_a_plain_calendar_reads_as_before(earth):
    assert "leap_month" not in cd.normalise(lunisolar(every=1), earth)["intercalation"]
    assert "leap_month" not in cd.normalise(lunisolar(days=0), earth)["intercalation"]
    plain = cd.normalise(design(), earth)
    assert cd.civil_date(plain, earth, 400)["year"] == 413 and "leap_year" not in cd.civil_date(plain, earth, 400)


def test_a_dated_founding_becomes_its_cultures_festival(world):
    import json
    import os
    from world.historical_maps import update_historical_map
    with open(os.path.join(world, "world_lore.json"), "w") as handle:
        json.dump({"realms": [{"name": "Celen March", "culture_name": "The Celen"}]}, handle)
    update_historical_map(world, {"action": "add_era", "era": {"title": "Founding", "start_year": 40}})
    from world.historical_maps import load_historical_map
    era = load_historical_map(world)["eras"][0]["id"]
    update_historical_map(world, {"action": "save_event", "era_id": era, "event": {
        "id": "event_found", "type": "settlement", "title": "Celebion is founded", "year": 41,
        "day_of_year": 12, "participants": ["Celen March"]}})
    update_historical_map(world, {"action": "save_event", "era_id": era, "event": {
        "id": "event_war", "type": "war", "title": "The salt war", "year": 42, "day_of_year": 30,
        "participants": ["Celen March"]}})
    calendars = {row["id"]: row for row in cd.list_calendars(world)["calendars"]}
    founding = [row for row in calendars["C1"]["festivals"] if row["kind"] == "founding"]
    assert [(row["id"], row["day_of_year"], row["notes"]) for row in founding] == [
        ("festival_founding_event_found", 11.0, "Founded in year 41: Celebion is founded.")]
    assert not any(row["kind"] == "founding" for row in calendars["C2"]["festivals"])
    # A saved calendar is offered the founding, and keeps it once added.
    mine = {**calendars["C1"], "festivals": [row for row in calendars["C1"]["festivals"] if row["kind"] != "founding"]}
    saved = {row["id"]: row for row in cd.update_calendars(world, {"calendar": mine})["calendars"]}["C1"]
    assert [row["id"] for row in saved["founding_offers"]] == ["festival_founding_event_found"]


def test_a_calendar_saved_from_an_older_copy_is_refused(world):
    import json
    import os
    first = cd.list_calendars(world)["calendars"][0]
    saved = cd.update_calendars(world, {"calendar": first})["calendars"][0]
    held = saved["updated_at"]
    # Another window saves it later.
    path = os.path.join(world, cd.CALENDAR_FILE)
    stored = json.load(open(path))
    stored["calendars"][0]["updated_at"] = held + 60
    json.dump(stored, open(path, "w"))
    with pytest.raises(cd.CalendarConflict):
        cd.update_calendars(world, {"calendar": {**saved, "name": "Mine"}, "base_updated_at": held})
    ok = cd.update_calendars(world, {"calendar": {**saved, "name": "Mine"}, "base_updated_at": held + 60})
    assert ok["calendars"][0]["name"] == "Mine"


def test_the_weather_years_days_are_written_in_a_cultures_calendar(earth):
    # The Weather year's steps count from the spring equinox; in a leap
    # year of the culture's calendar its leap month is among them.
    keeper = cd.normalise(lunisolar(), earth)
    keeper["id"] = "C1"
    days = [index * earth["year"]["days"] / 12 for index in range(12)]
    leap = cd.solar_year_dates(keeper, earth, 3, days)
    assert leap["calendar"] == "C1" and leap["year"] == 3 and leap["leap_month"]["name"] == "Greymoon"
    assert len(leap["dates"]) == 12 and leap["dates"][0]["day_of_year"] == 0
    assert any(row.get("leap_month") for row in leap["dates"])
    assert all(row["year"] in (3, 4) and row["text"] for row in leap["dates"])
    common = cd.solar_year_dates(keeper, earth, 2, days)
    assert not any(row.get("leap_month") for row in common["dates"])
    with pytest.raises(ValueError):
        cd.solar_year_dates(keeper, earth, 3, [0.0] * (cd.MAX_DATES + 1))


def test_a_default_month_name_is_said_in_the_readers_language(earth):
    # "Leap month" is the app's word when the author named none: the date's
    # English is as before, and its message says it in another language.
    from world.ui_text import say
    keeper = cd.normalise(lunisolar(name=""), earth)
    assert keeper["intercalation"]["leap_month"]["name"] == "Leap month"
    third = cd.civil_year_start(keeper, earth, 2)
    date = cd.civil_date(keeper, earth, third + 6 * earth["month"]["synodic_days"] + 2)
    assert date["text"] == "3 Leap month, 3 AC" and date["i18n"]["text"]["values"]["month"]["key"] == "Leap month"
    assert say(date["text"], "de") == "3 Schaltmonat, 3 AC"
    days = [index * earth["year"]["days"] / 12 for index in range(12)]
    assert any("i18n" in row for row in cd.solar_year_dates(keeper, earth, 3, days)["dates"])
    # An author's own name is theirs, with no message beside it.
    named = cd.civil_date(cd.normalise(lunisolar(), earth), earth, third + 6 * earth["month"]["synodic_days"] + 2)
    assert named["month_name"] == "Greymoon" and "i18n" not in named
