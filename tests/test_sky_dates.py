"""One day across every calendar with its sky, and a character's natal
sky drawn as a wheel (world/sky_dates.py, GET sky-dates, natal-sky)."""
from __future__ import annotations

import json
import math
import os
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from test_weather_year import build_world
from world import calendar_designer as cd
from world import sky_dates as sd

PLANETS = [{"name": "Vesk", "distance_au": 0.7, "phase_deg": 40, "radius_earth": 0.9, "albedo": 0.6},
           {"name": "Orm", "distance_au": 5.0, "phase_deg": 200, "radius_earth": 9, "albedo": 0.4}]


@pytest.fixture(scope="module")
def world(tmp_path_factory):
    root = tmp_path_factory.mktemp("sky-dates")
    build_world(str(root))
    summary = {"planet": {"seed": 7},
               "names": {"cultures": {"C1": "The Celen", "C2": "The Orenen"},
                         "languages": {"C1": "aeloria", "C2": "vahlen"},
                         "cities": {"C1": "Celebion", "C2": "Orenedor"}},
               "cradles": [{"lat": 23.5, "lon": -46.5}, {"lat": -12.0, "lon": 8.0}]}
    (root / "world_summary.json").write_text(json.dumps(summary))
    (root / "sky_scenario.json").write_text(json.dumps({"schema_version": 1, "planets": PLANETS}))
    pages = root / "codex" / "characters"
    pages.mkdir(parents=True)
    (pages / "Aren.md").write_text("---\nname: Aren\nborn: day 40 of year 12, the 5th hour\nhome: Celebion\n---\n# Aren\n")
    (pages / "Mira.md").write_text("---\nname: Mira\nborn: Year 30\nhome: Orenedor\n---\n# Mira\n")
    (pages / "Nobody.md").write_text("---\nname: Nobody\n---\n# Nobody\n")
    return str(root)


def test_the_calendars_list_the_world_s_reckoning_first_with_every_culture_s_months(world):
    listed = sd.calendars(world)
    ids = [row["id"] for row in listed["calendars"]]
    assert ids == ["world", "C1", "C2"]
    culture = listed["calendars"][1]
    assert culture["culture"] == "The Celen" and len(culture["months"]) >= 12
    assert all(row["days"] >= 1 for row in culture["months"])
    assert listed["year_days"] == 402.0


def test_a_date_converts_and_comes_back_in_its_own_calendar(world):
    world_cal, designs = sd._world(world)
    for design in designs:
        for year, month, day in ((1, "0", 1), (12, "5", 17), (-3, "11", 2)):
            absolute = sd.to_absolute(world_cal, design, year, month, day)
            date = cd.civil_date(design, world_cal, absolute)
            assert (date["year"], date["month_index"], date["day_of_month"]) == (year, int(month), day)
    # The world's own reckoning is year and day from the northern spring equinox of year one.
    assert sd.to_absolute(world_cal, None, 1, None, 1) == 0.5
    assert sd.world_date(world_cal, sd.to_absolute(world_cal, None, 12, None, 40))["text"] == "Year 12, day 40"
    converted = sd.convert(world, "C1", 12, "5", 17)
    by_calendar = {row["calendar"]: row for row in converted["dates"]}
    assert by_calendar["C1"]["day_of_month"] == 17 and by_calendar["C1"]["month_index"] == 5
    assert set(by_calendar) == {"world", "C1", "C2"}
    assert converted == sd.convert(world, "C1", 12, "5", 17)


def test_days_a_calendar_does_not_have_are_refused(world):
    world_cal, designs = sd._world(world)
    with pytest.raises(ValueError):
        sd.to_absolute(world_cal, designs[0], 1, "0", 40)
    with pytest.raises(ValueError):
        sd.to_absolute(world_cal, designs[0], 1, "leap", 1)
    with pytest.raises(ValueError):
        sd.to_absolute(world_cal, None, 1, None, 403)
    with pytest.raises(ValueError):
        sd.to_absolute(world_cal, designs[0], "soon", "0", 1)
    with pytest.raises(KeyError):
        sd.convert(world, "C9", 1, "0", 1)


def test_a_leap_month_is_only_in_its_years():
    from world import calendar as cal
    world_cal = cal.build_calendar(year_length_days=365.2422, day_length_hours=24.0,
                                   moon_orbital_period_days=27.3217)
    design = {"months": [{"name": f"M{index + 1}"} for index in range(12)], "weekdays": [],
              "era": {"name": "Crown", "short": "AC", "start_year": 1},
              "intercalation": {"rule": "outside_days", "leap_month": {"every": 3, "days": 30, "after": 5}},
              "festivals": []}
    absolute = sd.to_absolute(world_cal, design, 3, "leap", 4)
    date = cd.civil_date(design, world_cal, absolute)
    assert date["leap_month"] and date["day_of_month"] == 4 and date["year"] == 3
    after = cd.civil_date(design, world_cal, sd.to_absolute(world_cal, design, 3, "6", 1))
    assert after["month_index"] == 6 and after["day_of_month"] == 1
    with pytest.raises(ValueError):
        sd.to_absolute(world_cal, design, 4, "leap", 1)
    rows = [row["value"] for row in sd._month_rows(design, world_cal)]
    assert rows.index("leap") == rows.index("5") + 1


def test_the_day_s_sky_has_every_moon_s_phase_its_eclipses_and_the_planets(world):
    report = sd.convert(world, "world", 1, None, 63)
    sky = report["sky"]
    assert [row["name"] for row in sky["moons"]] == ["Dominant moon"]
    moon = sky["moons"][0]
    assert 0.0 <= moon["lit"] <= 1.0 and str(moon["phase"])
    assert [row["name"] for row in sky["planets"]] == ["Vesk", "Orm"]
    assert report["season"]["north"] == "spring" and report["season"]["south"] == "autumn"
    # A month of days walks the moon through its phases.
    lits = [sd.convert(world, "world", 1, None, day)["sky"]["moons"][0]["lit"] for day in range(1, 30, 3)]
    assert max(lits) > 0.9 and min(lits) < 0.1
    # Across a year the Orrery's outer planet turns back at least once.
    retro = [sd.planets_on(*sd._sky(world), day)["planets"][1]["retrograde"] for day in range(0, 402, 6)]
    assert any(retro) and not all(retro)


def test_the_eclipses_of_a_year_are_found_on_their_days(world):
    from world.sky_observatory import eclipse_calendar
    events = eclipse_calendar(world)["events"]
    assert events
    cfg, setup = sd._sky(world)
    for event in events[:3]:
        found = sd.eclipses_on(cfg, setup, event["moment"])
        assert found, event
        assert found[0]["kind"].split("_")[0] == event["kind"].split("_")[0]


def test_a_born_field_reads_in_every_form(world):
    world_cal, designs = sd._world(world)
    month = sd._month_rows(designs[0], world_cal)[3]["name"]
    named = sd.read_born(f"7 {month} 20 YE", world_cal, designs)
    date = cd.civil_date(designs[0], world_cal, named["absolute"])
    assert named["calendar"] == "C1" and (date["year"], date["month_index"], date["day_of_month"]) == (20, 3, 7)
    assert sd.read_born("Year 12, day 40", world_cal, designs)["absolute"] == \
        sd.read_born("day 40 of year 12", world_cal, designs)["absolute"]
    assert sd.read_born("day 40 of 12, the 5th hour", world_cal, designs)["hour"] == 5
    alone = sd.read_born("312", world_cal, designs)
    assert alone["exact"] is False and alone["absolute"] == sd.to_absolute(world_cal, None, 312, None, 1)
    assert sd.read_born("", world_cal, designs) is None
    assert sd.read_born("312 or 313", world_cal, designs) is None


def test_the_natal_sky_places_the_sun_by_the_horizon_it_stands_above(world):
    reading = sd.natal(world, "Aren")
    assert reading["place"]["name"] == "Celebion" and reading["hour"] == 5.0
    assert reading["rising"] and len(reading["figures"]) == 12
    sun = next(row for row in reading["bodies"] if row["kind"] == "sun")
    above = (reading["ascendant_deg"] - sun["longitude_deg"]) % 360.0 < 180.0
    assert above == (sun["altitude_deg"] > 0)
    assert {row["name"] for row in reading["bodies"] if row["kind"] == "planet"} == {"Vesk", "Orm"}
    assert reading == sd.natal(world, "Aren")
    # At noon the sun is up; the meridian stands a quarter turn from the ascendant.
    noon = sd.natal(world, "Aren", hour=12)
    assert next(row for row in noon["bodies"] if row["kind"] == "sun")["altitude_deg"] > 0
    gap = (noon["midheaven_deg"] - noon["ascendant_deg"]) % 360.0
    assert 30.0 < gap < 150.0 or 210.0 < gap < 330.0
    # A year alone is drawn for its first day at noon, and says so.
    mira = sd.natal(world, "Mira")
    assert len(mira["notes"]) == 2
    chosen = sd.natal(world, "Mira", calendar="world", year=30, day=200, place="Celebion")
    assert chosen["dates"][0]["text"] == "Year 30, day 200" and chosen["place"]["name"] == "Celebion"
    with pytest.raises(ValueError):
        sd.natal(world, "Nobody")
    with pytest.raises(KeyError):
        sd.natal(world, "Ghost")


def test_the_natal_sky_is_drawn_at_the_birthplace_before_the_home(world):
    pages = os.path.join(world, "codex", "characters")
    with open(os.path.join(pages, "Sel.md"), "w", encoding="utf-8") as handle:
        handle.write("---\nname: Sel\nborn: Year 30\nhome: Orenedor\nbirthplace: Celebion\n---\n# Sel\n")
    assert sd.natal(world, "Sel")["place"]["name"] == "Celebion"
    # A birthplace the world has no place for falls back to the home.
    with open(os.path.join(pages, "Sel.md"), "w", encoding="utf-8") as handle:
        handle.write("---\nname: Sel\nborn: Year 30\nhome: Orenedor\nbirthplace: Nowhere\n---\n# Sel\n")
    assert sd.natal(world, "Sel")["place"]["name"] == "Orenedor"


def test_the_wheel_draws_as_svg_and_pdf(world):
    reading = sd.natal(world, "Aren")
    svg = sd.wheel_svg(reading)
    root = ET.fromstring(svg)
    assert root.tag.endswith("svg")
    assert "The sky at the birth of Aren" in svg and "Vesk" in svg and reading["rising"] in svg
    assert svg.count("<circle") > 100
    assert sd.wheel_svg(reading, "de") != svg
    pdf = sd.wheel_pdf(reading)
    assert pdf.startswith(b"%PDF") and len(pdf) > 5000


def test_the_routes_answer_the_converter_and_the_wheel(world):
    from studio_routes.calendars import get_natal_sky, get_sky_dates, get_sky_dates_day
    listed = get_sky_dates("w", world, {}, {})
    assert listed.status == 200 and listed.body["calendars"][0]["id"] == "world"
    assert listed.body["calendars"][0]["i18n"]["name"]
    day = get_sky_dates_day("w", world, {"calendar": ["C1"], "year": ["3"], "month": ["2"], "day": ["9"]}, {})
    assert day.status == 200 and day.body["from"] == "C1" and len(day.body["dates"]) == 3
    scene = get_sky_dates_day("w", world, {"scene_year": ["12"], "scene_day": ["40"], "scene_hour": ["5"]}, {})
    assert scene.status == 200 and scene.body["dates"][0]["text"] == "Year 12, day 40"
    bad = get_sky_dates_day("w", world, {"calendar": ["C1"], "year": ["3"], "month": ["2"], "day": ["90"]}, {})
    assert bad.status == 400 and bad.body["error"]
    reading = get_natal_sky("w", world, {"character": ["Aren"]}, {})
    assert reading.status == 200 and reading.body["character"]["name"] == "Aren"
    svg = get_natal_sky("w", world, {"character": ["Aren"], "format": ["svg"]}, {})
    assert svg.status == 200 and svg.content_type.startswith("image/svg+xml")
    pdf = get_natal_sky("w", world, {"character": ["Aren"], "format": ["pdf"]}, {})
    assert pdf.status == 200 and pdf.body.startswith(b"%PDF")
    missing = get_natal_sky("w", world, {"character": ["Ghost"]}, {})
    assert missing.status == 404
    nothing = get_natal_sky("w", world, {"character": ["Nobody"]}, {})
    assert nothing.status == 400


def test_a_flat_world_converts_dates_but_has_no_wheel(world, monkeypatch):
    monkeypatch.setattr(sd, "_sky", lambda _world_dir: None)
    report = sd.convert(world, "world", 1, None, 10)
    assert report["sky"] is None and report["note"]
    with pytest.raises(ValueError):
        sd.sky_at(world, 10.0, 12, 0, 0)
    assert math.isfinite(report["absolute_day"])
