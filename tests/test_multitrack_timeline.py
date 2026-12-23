"""Unit and API tests for B11 Multi-track timeline."""

from __future__ import annotations

import json
import os
import pytest

from studio_routes.world_mutations import patch_multitrack_timeline
from studio_routes.world_read import get_multitrack_timeline
from world import manifest as world_manifest
from world import multitrack_timeline as mt
from world.manuscript import books as ms_books
from world.manuscript import characters as ms_chars


def _seed_world(tmp_path) -> str:
    world_dir = str(tmp_path / "chronicle_world")
    os.makedirs(world_dir, exist_ok=True)
    with open(os.path.join(world_dir, "world_config.json"), "w", encoding="utf-8") as fh:
        json.dump({"name": "Aethel", "year_length_days": 365, "radius_km": 6371.0}, fh)
    with open(os.path.join(world_dir, "world_lore.json"), "w", encoding="utf-8") as fh:
        json.dump({
            "settlements": [
                {"id": "city_a", "name": "Sunhaven", "lat": 0.0, "lon": 0.0, "founded": 450},
                {"id": "city_b", "name": "Farwatch", "lat": 0.0, "lon": 25.0, "founded": 200},
            ],
            "religions": [
                {"id": "rel_sun", "name": "Order of the Dawn", "founded": 180, "summary": "Solar church."},
            ],
            "timeline": [
                {"era": "Bronze Dawn", "events": [{"year": 250, "event": "The Iron War"}]},
            ],
        }, fh)
    with open(os.path.join(world_dir, "historical_map.json"), "w", encoding="utf-8") as fh:
        json.dump({
            "eras": [
                {
                    "id": "era1",
                    "title": "Age of Crowns",
                    "start_year": 200,
                    "end_year": 500,
                    "events": [
                        {"id": "ev_spark", "year": 460, "type": "war", "title": "Siege of Farwatch"},
                        {
                            "id": "ev_treaty",
                            "year": 465,
                            "type": "treaty",
                            "title": "Peace of Sunhaven",
                            "caused_by": "ev_spark",
                        },
                    ],
                },
            ],
        }, fh)

    # Seed character with birth year so age is computed on scenes.
    ms_chars.create_character(world_dir, "Kael", fields={"born": "440", "role": "Courier"})

    # Seed manuscript book with dated scenes.
    book = ms_books.create_book(world_dir, "Chronicles of Kael")
    bid = book["id"]
    book = ms_books.create_chapter(world_dir, bid, "Chapter One")
    ch_file = book["chapters"][-1]["file"]
    ms_books.save_chapter(
        world_dir, bid, ch_file,
        "Opening in Sunhaven.\n\n<!-- atlas:scene id=s2 -->\nNext day in Farwatch.\n\n<!-- atlas:scene id=s3 -->\nBefore founding.\n",
    )
    ms_books.set_scene_details(world_dir, bid, ch_file, "open", {
        "title": "Departure",
        "pov": "Kael",
        "location": "Sunhaven",
        "year": 470,
        "day": 10,
    })
    ms_books.set_scene_details(world_dir, bid, ch_file, "s2", {
        "title": "Impossible Arrival",
        "pov": "Kael",
        "location": "Farwatch",
        "year": 470,
        "day": 11,
    })
    ms_books.set_scene_details(world_dir, bid, ch_file, "s3", {
        "title": "Too Early for Sunhaven",
        "pov": "Kael",
        "location": "Sunhaven",
        "year": 300,
        "day": 5,
    })
    return world_dir


def test_multitrack_timeline_swimlanes_ages_links_and_impossibilities(tmp_path):
    world_dir = _seed_world(tmp_path)
    data = mt.build(world_dir)

    # All 5 swimlanes and all 6 zoom scales (millennia down to days) are present.
    assert [s["id"] for s in data["swimlanes"]] == ["realms", "wars", "characters", "faiths", "chapters", "cities"]
    assert [s["id"] for s in data["scales"]] == ["millennia", "centuries", "decades", "years", "months", "days"]

    lanes_populated = {item["lane"] for item in data["items"]}
    assert lanes_populated == {"realms", "wars", "characters", "faiths", "chapters"}

    # Character age is calculated on dated scenes (470 - 440 = 30).
    dep = next(it for it in data["items"] if "Departure" in it["title"])
    assert dep["character_age"] == 30
    assert "age 30" in dep["subtitle"]

    # Built-in Chronicle caused_by produces a causal link arrow.
    assert any(lnk["source"] == "ev:ev_spark" and lnk["target"] == "ev:ev_treaty" for lnk in data["links"])

    # Both required impossibility checks fire:
    # 1. Travel impossibility: Sunhaven (0,0) -> Farwatch (0,25) is ~2780 km, impossible in 1 day.
    travel_issues = [im for im in data["impossibilities"] if im["kind"] == "travel_impossibility"]
    assert len(travel_issues) == 1
    assert travel_issues[0]["character"] == "Kael"
    assert travel_issues[0]["elapsed_days"] == 1.0
    assert travel_issues[0]["required_days"] > 10.0

    # 2. Anachronistic settlement: scene set in Sunhaven in year 300 before founding in year 450.
    anach = [im for im in data["impossibilities"] if im["kind"] == "anachronistic_settlement"]
    assert len(anach) == 1
    assert anach[0]["settlement"] == "Sunhaven"
    assert anach[0]["scene_year"] == 300
    assert anach[0]["founded_year"] == 450


def test_multitrack_timeline_feasible_travel_has_no_false_positive(tmp_path):
    world_dir = _seed_world(tmp_path)
    book_list = ms_books.list_manuscript(world_dir)["books"]
    bid = book_list[0]["id"]
    ch_file = book_list[0]["chapters"][0]["file"]
    # Move arrival 90 days later (feasible for ~2780 km at 60 km/day) and fix founding year scene.
    ms_books.set_scene_details(world_dir, bid, ch_file, "s2", {
        "title": "Feasible Arrival", "pov": "Kael", "location": "Farwatch", "year": 470, "day": 100,
    })
    ms_books.set_scene_details(world_dir, bid, ch_file, "s3", {
        "title": "After Founding", "pov": "Kael", "location": "Sunhaven", "year": 460, "day": 5,
    })

    data = mt.build(world_dir)
    assert [im for im in data["impossibilities"] if im["kind"] == "travel_impossibility"] == []
    assert [im for im in data["impossibilities"] if im["kind"] == "anachronistic_settlement"] == []


def test_multitrack_timeline_causal_links_roundtrip_and_routes(tmp_path):
    world_dir = _seed_world(tmp_path)
    read_resp = get_multitrack_timeline("chronicle_world", world_dir, {}, {})
    assert read_resp.status == 200
    items = read_resp.body["items"]
    src_id = items[0]["id"]
    dst_id = items[-1]["id"]

    add_resp = patch_multitrack_timeline("chronicle_world", world_dir, {
        "action": "add", "source": src_id, "target": dst_id, "label": "triggered",
    }, {})
    assert add_resp.status == 200
    assert any(l["source"] == src_id and l["target"] == dst_id and l["label"] == "triggered"
               for l in add_resp.body["links"])

    # Saved links file is registered as preserved author data across rebuilds.
    assert mt.LINKS_FILE in world_manifest.AUTHORITATIVE_FILES

    # Removing the causal link works cleanly.
    rem_resp = patch_multitrack_timeline("chronicle_world", world_dir, {
        "action": "remove", "id": f"link:{src_id}->{dst_id}",
    }, {})
    assert rem_resp.status == 200
    assert not any(l["source"] == src_id and l["target"] == dst_id for l in rem_resp.body["links"])

    # Invalid self-link returns 400.
    bad_resp = patch_multitrack_timeline("chronicle_world", world_dir, {
        "action": "add", "source": src_id, "target": src_id,
    }, {})
    assert bad_resp.status == 400


def test_history_only_timeline_does_not_build_scene_place_catalogues(tmp_path, monkeypatch):
    from world import multitrack_timeline as timeline

    def unnecessary(*args, **kwargs):
        pytest.fail("An empty manuscript has no dated locations to resolve")

    monkeypatch.setattr(timeline.gz, "build_gazetteer_index", unnecessary)
    monkeypatch.setattr(timeline, "_settlement_foundings", unnecessary)
    assert timeline.build(str(tmp_path))["items"] == []


def test_city_titles_translate_stages_but_keep_place_and_event_names(tmp_path, monkeypatch):
    from world import city_world

    city = {"name": "Village", "growth": [
        {"kind": "began", "year": 10},
        {"kind": "stage", "year": 20, "name": "Market town"},
        {"kind": "walls", "year": 20},
        {"kind": "burnt", "year": 30, "title": "Fire"},
        {"kind": "burnt", "year": 40},
    ]}
    monkeypatch.setattr(city_world, "cities_index", lambda path: [{"place_id": "a"}])
    monkeypatch.setattr(city_world, "place_city", lambda path, place: city)
    rows = mt._city_growth_items(str(tmp_path))
    assert rows[0]["title"] == "Village: Hamlet"
    titles = [row["i18n"]["title"] for row in rows]
    assert all(t["key"] == "{city}: {stage}" and t["values"]["city"] == "Village" for t in titles)
    stages = [t["values"]["stage"] for t in titles]
    assert stages[3] == "Fire"
    assert [s["key"] for s in stages if isinstance(s, dict)] == ["Hamlet", "Market town", "Walls", "Fire"]


def test_a_famine_is_not_filed_among_the_wars(tmp_path):
    """Disasters and migrations sat in the Wars lane, and so did a lore event
    whose title only contains the letters: "The Warden is crowned"."""
    world_dir = str(tmp_path)
    for name, body in {
        "world_config.json": {"name": "Aethel", "year_length_days": 365},
        "world_lore.json": {"timeline": [{"era": "Dawn", "events": [
            {"year": 210, "event": "The Warden is crowned"}, {"year": 220, "event": "The Iron War"}]}]},
        "historical_map.json": {"eras": [{"id": "e", "title": "Crowns", "start_year": 200, "events": [
            {"id": "a", "year": 230, "type": "disaster", "title": "Famine in Ember"},
            {"id": "b", "year": 231, "type": "migration", "title": "Hunger drives many from Ember"},
            {"id": "c", "year": 232, "type": "war", "title": "Ember takes Vale"}]}]},
    }.items():
        (tmp_path / name).write_text(json.dumps(body), encoding="utf-8")
    lanes = {row["title"]: row["lane"] for row in mt.build(world_dir)["items"]}
    assert lanes["Famine in Ember"] == lanes["Hunger drives many from Ember"] == lanes["The Warden is crowned"] == "realms"
    assert lanes["Ember takes Vale"] == lanes["The Iron War"] == "wars"
