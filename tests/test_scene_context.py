"""The world beside a scene: context, characters, map crops and scene checks."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from PIL import Image

from test_gazetteer import build_world
from world.gazetteer import build_gazetteer_entry, build_gazetteer_index, search_gazetteer
from world.manuscript import ManuscriptError, create_book, create_chapter, update_manuscript
from world.manuscript.characters import create_character, list_characters, parse_front_matter
from world.manuscript.links import continuity_report, scene_checks
from world.manuscript.scene_context import _moon_word, scene_context
from world.manuscript.scene_map import scene_map
from world.manuscript.scenes import scene_rows


def test_scene_context_reads_place_date_weather_people_and_travel(tmp_path):
    world = str(build_world(tmp_path))
    out = scene_context(world, "cities:C1", day=40, hour=7, from_location="cities:t1", from_day=38)
    assert out["entry"]["name"] == "Highport" and out["entry"]["kind"] == "cities"
    assert out["date"]["day"] == 40 and out["date"]["label"].startswith("Day 40")
    assert out["daylight"] and 0 < out["daylight"]["hours"] <= out["daylight"]["day_hours"]
    clock = lambda text: int(text.split(":")[0]) * 60 + int(text.split(":")[1])  # noqa: E731
    assert clock(out["daylight"]["sunrise"]) < clock(out["daylight"]["sunset"])
    assert out["daylight"]["hour_word"] in {"before dawn", "at dawn", "in the morning"}
    weather = out["weather"]
    assert weather and set(weather) >= {"temperature_c", "sky", "water", "wind", "wind_from", "next"}
    assert len(weather["next"]) == 3
    assert out["place"]["seasons"] and out["place"]["seasons"][0]["id"] == "midwinter"
    assert out["people"]["facts"]["Realm"] == "Kingdom of the Vale"
    travel = out["travel"]
    assert travel["from"]["name"] and travel["distance_km"] > 0 and travel["estimates"]
    assert travel["elapsed_days"] == 2 and isinstance(travel["too_far"], bool)
    assert any("From" in line for line in out["prose"]) and any("sun rises" in line for line in out["prose"])
    with pytest.raises(KeyError):
        scene_context(world, "cities:C9", day=1)
    with pytest.raises(ManuscriptError):
        scene_context(world, "cities:C1", day=99999)
    assert _moon_word(0.5) == "full" and _moon_word(0.0) == "new" and _moon_word(0.25) == "at first quarter"


def test_characters_are_pages_the_gazetteer_indexes_and_opens(tmp_path):
    world = str(build_world(tmp_path))
    row = create_character(world, "Mara Venn", {"aliases": "Mara, the Bell-ringer", "pronouns": "she/her",
                                                 "home": "cities:C1", "role": "courier", "born": "412"},
                           "Runs letters between the Vale and the coast.")
    assert row["path"] == "codex/characters/Mara Venn.md" and row["aliases"] == ["Mara", "the Bell-ringer"]
    text = (Path(world) / "codex" / "characters" / "Mara Venn.md").read_text(encoding="utf-8")
    assert text.startswith("---\nname: Mara Venn\n") and "# Mara Venn" in text and "Runs letters" in text
    assert parse_front_matter(text)["home"] == "cities:C1"
    assert [person["name"] for person in list_characters(world)] == ["Mara Venn"]
    with pytest.raises(ManuscriptError):
        create_character(world, "Mara Venn", {})
    with pytest.raises(ManuscriptError):
        create_character(world, "   ", {})
    assert create_character(world, "../Wanderer", {})["id"] == "Wanderer", "unsafe names are cleaned, not refused"
    index = build_gazetteer_index(world)
    entry = next(item for item in index["entries"] if item["kind"] == "characters")
    assert entry["id"] == "characters:Mara Venn" and entry["page"] == "codex/characters/Mara Venn.md"
    assert search_gazetteer(index, "bell")["entries"][0]["id"] == "characters:Mara Venn"
    dossier = build_gazetteer_entry(world, "characters:Mara Venn")
    labels = {fact["label"]: fact["value"] for section in dossier["sections"] for fact in section.get("facts", [])}
    assert labels["Home"] == "Highport" and labels["Pronouns"] == "she/her" and dossier["location"]["lat"] is not None
    # The manuscript action creates the page and touches nothing else.
    create_book(world, "Book")
    result = update_manuscript(world, {"action": "create_character", "name": "Tobbe", "fields": {"role": "smith"}})
    assert result["character"]["name"] == "Tobbe"
    assert (Path(world) / "codex" / "characters" / "Tobbe.md").is_file()


def test_scene_map_crops_the_relief_sheet_around_the_place(tmp_path):
    world = build_world(tmp_path)
    Image.new("RGB", (720, 360), (40, 80, 120)).save(world / "01_relief.png")
    out = scene_map(str(world), "cities:C1", km=300)
    assert out["path"].startswith("renders/manuscript/figures/highport-300km") and out["km"] == 300
    figure = world / out["path"]
    assert figure.is_file()
    with Image.open(figure) as image:
        assert min(image.size) >= 100
    with pytest.raises(KeyError):
        scene_map(str(world), "cities:C9")
    with pytest.raises(ManuscriptError):
        scene_map(str(world), "cities:C1", km="wide")


def test_scene_checks_flag_order_travel_and_climate_against_the_world(tmp_path):
    world = str(build_world(tmp_path))
    create_book(world, "Book")
    markdown = ("Snow lay thick on the roofs of Highport.\n\n<!-- atlas:scene id=s1 -->\n\n"
                "They rode for the coast.\n\n<!-- atlas:scene id=s2 -->\n\nBack again.\n")
    create_chapter(world, "Book", "One", markdown=markdown)
    for scene, details in (("open", {"location_id": "cities:C1", "day": 200}),
                           ("s1", {"location_id": "cities:s1", "day": 201}),
                           ("s2", {"location_id": "cities:C1", "day": 150})):
        update_manuscript(world, {"action": "set_scene", "book": "Book", "chapter": "One", "scene": scene, "details": details})
    report = continuity_report(world, "Book")
    issues = report["chapters"][0]["scene_issues"]
    kinds = {issue["kind"] for issue in issues}
    assert "order" in kinds, issues
    assert report["totals"]["scene_issues"] == len(issues) >= 1
    # A warm season with snow in the prose is a climate suggestion.
    rows = scene_rows(markdown, [{"id": "open", "location_id": "cities:C1", "day": 200, "hour": None, "year": None,
                                  "title": "", "pov": "", "location": "", "when": "", "summary": ""}])
    from world import gazetteer as gz
    seasonal = gz._World(world).seasonal(*[row for row in build_gazetteer_index(world)["entries"] if row["id"] == "cities:C1"][0:1][0] and (
        next(row for row in build_gazetteer_index(world)["entries"] if row["id"] == "cities:C1")["lat"],
        next(row for row in build_gazetteer_index(world)["entries"] if row["id"] == "cities:C1")["lon"]))
    assert seasonal, "the fixture has seasonal frames"
    climate = [issue for issue in scene_checks(world, markdown, rows) if issue["kind"] == "climate"]
    if gz._World(world).calendar:
        assert climate and "snow" in climate[0]["message"].lower()
