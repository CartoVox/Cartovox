"""Roll the road: an encounter check on each day of a journey's journal
(world/travel_reading.py roll_road), seeded so the same journey rolls the same."""
import json

import pytest

from professionalization_world import build_professionalization_world
from world import campaign as campaigns, roll_tables, session_sheet
from world.travel import solve_travel_route
from world.travel_reading import encounter_chance, road_markdown, roll_road


@pytest.fixture(scope="module")
def journey(tmp_path_factory):
    world = build_professionalization_world(tmp_path_factory.mktemp("road"))
    return str(world), solve_travel_route(str(world), "C1", "s1")


def _days(result):
    return [{key: row[key] for key in ("day", "until", "lat", "lon", "encounter_chance")}
            | {"encounter_why": str(row["encounter_why"])} for row in result["journal"]]


def test_wild_country_is_likelier_than_a_road_near_a_town():
    wild, why = encounter_chance("woodland")
    road, _ = encounter_chance("woodland", road=0.9, town=True)
    assert wild == 25 and str(why) == "woodland, off the road"
    assert road < wild and road % 5 == 0
    uncanny, said = encounter_chance("open", uncanny=0.5)
    assert uncanny == 25 and "uncanny ground" in said
    assert encounter_chance("water")[0] == 10


def test_every_journal_day_carries_its_chance_and_why(journey):
    _world, result = journey
    assert result["journal"]
    for row in result["journal"]:
        assert 5 <= row["encounter_chance"] <= 60
        assert row["encounter_why"] and row["i18n"]["encounter_why"]


def test_the_same_journey_rolls_the_same_road_and_a_reroll_moves_one_day(journey):
    world, result = journey
    days = _days(result)
    first = roll_road(world, days, journey="C1|s1|foot")
    assert first == roll_road(world, days, journey="C1|s1|foot")
    assert first["seed"] == roll_road(world, days, journey="C1|s1|foot", seed="")["seed"]
    other = roll_road(world, days, seed=first["seed"] + 1)
    assert [row["checks"] for row in other["rolls"]] != [row["checks"] for row in first["rolls"]]
    # Each day of a several-day entry is checked on its own.
    assert sum(len(row["checks"]) for row in first["rolls"]) == sum(
        row["until"] - row["day"] + 1 for row in days)
    target = days[0]["day"]
    again = roll_road(world, days, seed=first["seed"], rerolls={str(target): 1})
    assert again["rolls"][0]["checks"] != first["rolls"][0]["checks"] or len(first["rolls"][0]["checks"]) == 0
    assert again["rolls"][1:] == first["rolls"][1:]


def test_a_hit_draws_from_the_worlds_encounters_table_where_the_party_stands(journey, tmp_path):
    world, result = journey
    days = [dict(row, encounter_chance=100) for row in _days(result)]
    suggested = roll_road(world, days, seed=7)
    met = [check["encounter"] for row in suggested["rolls"] for check in row["checks"]]
    assert met and all(row["source"] == "suggested" and row["text"] for row in met)
    tables = {"schema": 1, "revision": 1, "tables": [{
        "id": "road1", "kind": "encounters", "title": "Road encounters", "notes": "",
        "scope": {"id": "biome:grassland", "name": "Grassland", "biomes": [{"id": "grassland", "name": "Grassland", "share": 1}],
                  "places": [], "cells": 10},
        "entries": [{"text": "Bandits at the milestone", "weight": 1}]}]}
    path = f"{world}/{roll_tables.FILE}"
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(tables, handle)
    try:
        rolled = roll_road(world, days, seed=7)
    finally:
        import os
        os.remove(path)
    met = [check["encounter"] for row in rolled["rolls"] for check in row["checks"]]
    assert {row["text"] for row in met} == {"Bandits at the milestone"}
    assert all(row["table"] == "Road encounters" for row in met)
    page = road_markdown(rolled, "Aldhaven", "Brack")
    assert page.startswith("# The road from Aldhaven to Brack")
    assert "Bandits at the milestone *(from Road encounters)*" in page


def test_the_days_weather_is_the_journeys_own_reading(journey):
    world, result = journey
    days = _days(result)[:1]
    rolled = roll_road(world, days, seed=1, weather=[
        {"day": 0.2, "date": "3 Thaw", "temperature_c": 4.4, "wind_ms": 9.6, "rain": 0.8},
        {"day": 40, "date": "late", "temperature_c": 30, "wind_ms": 1}])
    weather = rolled["rolls"][0]["weather"]
    assert weather["date"] == "3 Thaw" and str(weather["line"]) == "rain, 4 °C, wind 10 m/s"


def test_a_bad_journal_or_seed_is_refused(journey):
    world, result = journey
    with pytest.raises(ValueError):
        roll_road(world, [])
    with pytest.raises(ValueError):
        roll_road(world, _days(result), seed="soon")


def test_a_saved_journeys_rolled_road_reaches_the_session_sheet(tmp_path):
    folder = str(tmp_path)
    campaigns.update_campaigns(folder, {"action": "create", "name": "The Ashen Road"})
    campaign_id = campaigns.load_campaigns(folder)["active_id"]
    campaigns.update_campaigns(folder, {"action": "save_track", "campaign_id": campaign_id, "track": {
        "id": "track_1", "title": "Aldhaven to Brack", "coordinates": [[0, 0], [1, 1]],
        "road": {"seed": 12, "encounters": [{"day": 3, "roll": 4, "chance": 20, "text": "A lame horse",
                                             "table": "Road encounters"}, {"day": 4, "text": ""}]}}})
    track = campaigns.load_campaigns(folder)["campaigns"][0]["tracks"][0]
    assert track["road"] == {"seed": 12, "encounters": [
        {"day": 3, "roll": 4, "chance": 20, "text": "A lame horse", "table": "Road encounters"}]}
    road = session_sheet._road(campaigns.load_campaigns(folder)["campaigns"][0])
    page = session_sheet.markdown({
        "campaign_name": "The Ashen Road", "session": None, "world": "", "printed_on": "2026-11-11",
        "date": "", "clock_label": "", "festivals": [], "festivals_ahead": [], "weather": None, "place": None,
        "weather_note": "", "supplies": [], "clocks": [], "rolled": {}, "road": road, "living": None})
    assert "## On the road: Aldhaven to Brack" in page
    assert "Day 3 (rolled 4 against 20): A lame horse *(from Road encounters)*" in page


def test_each_rolled_day_says_where_the_party_restocks_or_finds_little_water(journey):
    world, result = journey
    for row in result["journal"]:
        assert isinstance(row["settlement"], bool) and isinstance(row["water_scarce"], bool)
    days = [{"day": 1, "until": 1, "lat": 0, "lon": 0, "encounter_chance": 0, "settlement": True},
            {"day": 2, "until": 2, "lat": 0, "lon": 0, "encounter_chance": 0, "water_scarce": True},
            {"day": 3, "until": 3, "lat": 0, "lon": 0, "encounter_chance": 0}]
    rolled = roll_road(world, days, seed=1)
    town, dry, plain = rolled["rolls"]
    assert town["restock"] and "restock rations and water" in str(town["supplies"])
    assert not dry["restock"] and "drinks from its reserve" in str(dry["supplies"])
    assert plain["supplies"] is None and not plain["restock"]
    assert "- Supplies: A town on the way" in road_markdown(rolled)
