"""A journey's weather, kept with the campaign.

What has to hold: a saved journey may carry the weather it was planned by;
the record is normalised and capped so a table cannot be handed a runaway
file; a journey without weather stores none; and nothing about the world
changes when one is saved.
"""

import os

from professionalization_world import build_professionalization_world
from world.campaign import (
    WEATHER_TIMELINE_LIMIT, _normalise_weather, load_campaigns, update_campaigns,
)


def _weather(days=3):
    return {
        "seed": 4242, "mode": "ship", "departure_day": 100.0,
        "departure_date": "Day 101 · month 7, day 1 · northern spring",
        "arrival_date": "Day 132 · month 8, day 15 · northern summer",
        "adjusted_days": 31.1, "wind_effect_pct": -11.9, "risk": 0.604,
        "verdict": "dangerous", "cyclones": 1, "fronts": 0, "ice_days": 0,
        "sheet_saved": True,
        "timeline": [{"day": i, "date": f"Day {101 + i}", "at_sea": True,
                      "wind_ms": 9.5 + i, "wind_toward": "W", "temperature_c": 28.0,
                      "flags": ["headwind"] if i else []} for i in range(days)],
        "encounters": [{"name": "Aster", "kind": "cyclone", "category": "category 3",
                        "day": 1, "distance_km": 210}],
        "tides": [{"name": "Zhargundbar", "state": "spring tide", "typical_range_m": 13.7,
                   "expected_range_m": 13.7, "days_to_next_spring_tide": 0}],
        "note": "never a forecast",
    }


def test_a_journey_keeps_the_weather_it_was_planned_by(tmp_path):
    world = build_professionalization_world(tmp_path)
    before = sorted(os.listdir(world))
    campaigns = update_campaigns(str(world), {"action": "create", "name": "Table"})
    campaign_id = next(row["id"] for row in campaigns["campaigns"] if row["name"] == "Table")
    update_campaigns(str(world), {
        "action": "save_track", "campaign_id": campaign_id,
        "track": {"id": "track_1", "title": "The Salt Road", "coordinates": [[0, 0], [1, 0], [2, 0]],
                  "weather": _weather()}})
    saved = load_campaigns(str(world))
    campaign = next(row for row in saved["campaigns"] if row["id"] == campaign_id)
    track = next(row for row in campaign["tracks"] if row["id"] == "track_1")
    weather = track["weather"]
    assert weather["verdict"] == "dangerous" and weather["risk"] == 0.6
    assert weather["seed"] == 4242 and weather["sheet_saved"] is True
    assert weather["departure_date"].startswith("Day 101")
    assert [row["day"] for row in weather["timeline"]] == [0, 1, 2]
    assert weather["timeline"][1]["flags"] == ["headwind"]
    assert weather["encounters"][0]["name"] == "Aster"
    assert weather["tides"][0]["state"] == "spring tide"
    assert set(os.listdir(world)) - set(before) <= {"campaigns.json"}


def test_a_journey_without_weather_stores_none_and_a_bad_record_is_tamed(tmp_path):
    world = build_professionalization_world(tmp_path)
    campaigns = update_campaigns(str(world), {"action": "create", "name": "Table"})
    campaign_id = next(row["id"] for row in campaigns["campaigns"] if row["name"] == "Table")
    update_campaigns(str(world), {
        "action": "save_track", "campaign_id": campaign_id,
        "track": {"id": "plain", "title": "Plain", "coordinates": [[0, 0], [1, 0]]}})
    update_campaigns(str(world), {
        "action": "save_track", "campaign_id": campaign_id,
        "track": {"id": "odd", "title": "Odd", "coordinates": [[0, 0], [1, 0]],
                  "weather": {"verdict": "APOCALYPTIC", "risk": 7, "seed": "x",
                              "timeline": [{"day": "3", "flags": "not a list"}, "junk"],
                              "encounters": "none", "tides": [{"name": 5}]}}})
    saved = load_campaigns(str(world))
    campaign = next(row for row in saved["campaigns"] if row["id"] == campaign_id)
    by_id = {row["id"]: row for row in campaign["tracks"]}
    assert by_id["plain"]["weather"] is None
    odd = by_id["odd"]["weather"]
    assert odd["verdict"] == "unsettled" and odd["risk"] == 1.0 and odd["seed"] == 0
    assert odd["timeline"] == [{"day": 3, "date": "", "at_sea": False, "wind_ms": 0.0,
                                "wind_toward": "", "temperature_c": 0.0, "flags": []}]
    assert odd["encounters"] == [] and odd["tides"] == [{
        "name": "5", "state": "", "typical_range_m": 0.0, "expected_range_m": 0.0,
        "days_to_next_spring_tide": 0.0}]


def test_the_record_is_capped_so_a_table_is_never_handed_a_runaway_file():
    weather = _normalise_weather(_weather(days=WEATHER_TIMELINE_LIMIT + 50))
    assert len(weather["timeline"]) == WEATHER_TIMELINE_LIMIT
    long_note = _normalise_weather({**_weather(), "note": "x" * 1000})
    assert len(long_note["note"]) <= 400
    assert _normalise_weather("weather") is None
    assert _normalise_weather([]) is None


def test_saved_journey_keeps_weather_evidence_and_options_after_reload(tmp_path):
    world = build_professionalization_world(tmp_path)
    campaigns = update_campaigns(str(world), {'action': 'create', 'name': 'Evidence'})
    campaign_id = next(row['id'] for row in campaigns['campaigns'] if row['name'] == 'Evidence')
    context = {'climate_revision': 'a' * 64, 'reading_version': 2,
               'radius_km': 3200, 'steps': 24,
               'options': {'frequency': 1.5, 'intensity': 0.5, 'variability': 0.75}}
    update_campaigns(str(world), {'action': 'save_track', 'campaign_id': campaign_id,
        'track': {'id': 'evidence', 'coordinates': [[0, 0], [1, 0]],
                  'weather': {**_weather(), **context}}})
    saved = load_campaigns(str(world))
    campaign = next(row for row in saved['campaigns'] if row['id'] == campaign_id)
    record = next(row['weather'] for row in campaign['tracks'] if row['id'] == 'evidence')
    assert all(record[key] == value for key, value in context.items())
