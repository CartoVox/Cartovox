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
    out = scene_context(world, "cities:C1", day=40, hour=7, from_location="cities:t1", from_day=38, mode="horse")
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
        update_manuscript(world, {"action": "set_scene", "book": "Book", "chapter": "One", "scene": scene, "details": {"pov": "Traveller", "travel_mode": "horse", "chronology": "continuous", **details}})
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


def _scene_meta(scene_id, **details):
    row = {"id": scene_id, "location_id": "cities:C1", "day": None, "hour": None, "year": None,
           "title": "", "pov": "", "location": "", "when": "", "summary": ""}
    row.update(details)
    return row


def _scenes(*texts):
    parts = [texts[0]]
    for number, text in enumerate(texts[1:], start=1):
        parts.append(f"<!-- atlas:scene id=s{number} -->\n\n{text}")
    return "\n\n".join(parts) + "\n"


def _flags(world, markdown, metadata, kind):
    return {issue["scene"]: issue["message"] for issue in scene_checks(world, markdown, scene_rows(markdown, metadata))
            if issue["kind"] == kind}


def test_scene_checks_hold_light_and_moon_words_to_the_sky_over_the_place(tmp_path):
    world = str(build_world(tmp_path))
    # Highport sits at 37.5°N; day 1 is a new moon, day 15 is full, and on
    # day 100 the sun rises at 4:43 and sets at 19:17.
    markdown = _scenes(
        "They crossed the square under the full moon.",
        "A moonless night fell over the harbour.",
        "Sunlight lay on the harbour wall.",
        "Sunlight lay on the harbour wall. They would sail at the next full moon.",
        "Starlight on the water.",
        "The midnight sun hung over the roofs.",
    )
    metadata = [_scene_meta("open", day=1), _scene_meta("s1", day=15),
                _scene_meta("s2", day=100, hour=23), _scene_meta("s3", day=100, hour=12),
                _scene_meta("s4", day=100, hour=12), _scene_meta("s5", day=100)]
    moon = _flags(world, markdown, metadata, "moon")
    assert set(moon) == {"open", "s1"}, moon
    assert "“full moon”" in moon["open"] and "the moon is new" in moon["open"]
    assert "“moonless”" in moon["s1"] and "the moon is full" in moon["s1"]
    daylight = _flags(world, markdown, metadata, "daylight")
    assert set(daylight) == {"s2", "s4", "s5"}, daylight
    assert "opens at 23:00" in daylight["s2"] and "sets at 19:17" in daylight["s2"]
    assert "“Starlight”" in daylight["s4"]
    assert "the sun sets" in daylight["s5"]

    # An hour close to sunset is twilight: the scene may run on into dark.
    near = [_scene_meta("open", day=100, hour=20)]
    assert not _flags(world, "Sunlight lay on the harbour wall.\n", near, "daylight")
    # No hour, no day, or no place: nothing to hold the words to.
    loose = [_scene_meta("open", location_id="", day=100, hour=23)]
    assert not _flags(world, "Sunlight lay on the harbour wall.\n", loose, "daylight")


def test_scene_checks_read_the_polar_sky_and_a_world_without_a_moon(tmp_path):
    root = build_world(tmp_path)
    world = str(root)
    from world.manuscript.scene_context import daylight_hours
    from world import gazetteer as gz
    config = json.loads((root / "world_config.json").read_text(encoding="utf-8"))
    config.update({"axial_tilt_deg": 60.0, "moon_mass_lunar": 0.0})
    (root / "world_config.json").write_text(json.dumps(config), encoding="utf-8")
    summary = json.loads((root / "world_summary.json").read_text(encoding="utf-8"))
    summary.setdefault("planet", {})["axial_tilt_deg"] = 60.0
    (root / "world_summary.json").write_text(json.dumps(summary), encoding="utf-8")
    calendar = gz._World(world).calendar
    assert calendar
    light = {day: daylight_hours(calendar, 365.0, 60.0, 24.0, 37.5, day) for day in range(1, 366)}
    summer = next(day for day, hours in light.items() if hours >= 24.0 - 0.05)
    winter = next(day for day, hours in light.items() if hours <= 0.05)
    markdown = _scenes("The midnight sun hung over the roofs.", "Sunlight lay on the harbour wall.",
                       "The midnight sun hung over the roofs.", "Moonlight silvered the bay.")
    metadata = [_scene_meta("open", day=summer), _scene_meta("s1", day=winter),
                _scene_meta("s2", day=winter), _scene_meta("s3", day=winter)]
    daylight = _flags(world, markdown, metadata, "daylight")
    assert set(daylight) == {"s1", "s2"}, daylight
    assert "the sun does not rise" in daylight["s1"] and "the sun sets" in daylight["s2"]
    moon = _flags(world, markdown, metadata, "moon")
    assert set(moon) == {"s3"} and "this world has no moon" in moon["s3"]
    # The scene card agrees: no moon to describe, and no month to date by.
    card = scene_context(world, "cities:C1", day=winter)
    assert card["date"]["moon"] is None and not any("moon" in line for line in card["prose"])
    assert card["date"]["moon_phase"] is None and card["date"]["month_index"] is None
    assert card["date"]["label"] == f"Day {winter}"


def test_scene_checks_flag_a_scene_set_before_a_character_is_born(tmp_path):
    from world.manuscript.links import born_year
    assert [born_year(value) for value in ("412", "Year 412", "412 AE", "year -30", "late in year 412, day 40",
                                           "412 or 413", "day 40 of 412", "", "spring", "in the 3rd age", "4.5")] == \
        [412, 412, 412, -30, 412, None, None, None, None, None, None]
    world = str(build_world(tmp_path))
    create_character(world, "Mara Venn", {"aliases": "Mara", "born": "Year 412"})
    create_character(world, "Tobbe", {"born": "390"})
    create_character(world, "Undated", {"born": "sometime before the flood"})
    markdown = _scenes("Mara watched the ships.", "The smith [[Tobbe]] was at the forge.",
                       "Mara again.", "[[Undated]] waited.")
    metadata = [_scene_meta("open", location_id="", pov="Mara", year=400),
                _scene_meta("s1", location_id="", pov="", year=380),
                _scene_meta("s2", location_id="", pov="Mara Venn", year=412),
                _scene_meta("s3", location_id="", pov="Undated", year=1)]
    births = _flags(world, markdown, metadata, "birth")
    assert set(births) == {"open", "s1"}, births
    assert births["open"] == "is set in year 400 but its viewpoint character, Mara Venn, is not born until year 412."
    assert births["s1"] == "is set in year 380 but it links Tobbe, who is not born until year 390."


def test_a_name_its_tongue_could_never_form_is_flagged_once_for_the_book(tmp_path):
    from world import names as families
    from world.manuscript.links import name_misfit
    shen, khorash = families.FAMILIES["shen"], families.FAMILIES["khorash"]
    assert name_misfit("Mara Venn", shen) is None, "a short, open name fits"
    assert name_misfit("Brandt Stjarnkvist", shen) == "“ndt” runs 3 consonants together"
    assert name_misfit("Brandt Stjarnkvist", khorash) is None, "khorash allows up to four in a row"
    assert name_misfit("Ka'lor", shen) == "it is written with an apostrophe"
    assert name_misfit("Ka'lor", khorash) is None
    assert name_misfit("Aeiou", shen).startswith("“aeiou” runs 5 vowels")

    world = str(build_world(tmp_path))
    create_character(world, "Brandt Stjarnkvist", {"tongue": "Shen"})
    create_character(world, "Mara Venn", {"tongue": "shen"})
    create_character(world, "Nobody Tongueless", {})
    create_book(world, "Book")
    markdown = _scenes("Brandt watched the ships.", "[[Mara Venn]] and [[Brandt Stjarnkvist]] talked.")
    create_chapter(world, "Book", "One", markdown=markdown)
    create_chapter(world, "Book", "Two", markdown="Brandt again.\n")
    for chapter, scene, details in (("One", "open", {"pov": "Brandt Stjarnkvist"}), ("One", "s1", {"pov": "Nobody Tongueless"}),
                                    ("Two", "open", {"pov": "Brandt Stjarnkvist"})):
        update_manuscript(world, {"action": "set_scene", "book": "Book", "chapter": chapter, "scene": scene,
                                  "details": details})
    report = continuity_report(world, "Book")
    flagged = [(chapter["file"], issue["scene"], issue["message"]) for chapter in report["chapters"]
               for issue in chapter["scene_issues"] if issue["kind"] == "name"]
    assert flagged == [("One", "open", "names Brandt Stjarnkvist, but “ndt” runs 3 consonants together, "
                                       "which the Shen tongue never does.")]


def test_a_chapter_journey_and_its_days_become_figures(tmp_path):
    from PIL import Image
    from world.manuscript.chapter_figures import chapter_figure
    world_path = build_world(tmp_path)
    world = str(world_path)
    Image.new("RGB", (720, 360), (40, 80, 120)).save(world_path / "01_relief.png")
    create_book(world, "Book")
    markdown = _scenes("Leaving Highport.", "On the road.", "Arriving at Eastwatch.")
    create_chapter(world, "Book", "One", markdown=markdown)
    for scene, details in (("open", {"location_id": "cities:C1", "day": 40}),
                           ("s1", {"location_id": "cities:C1", "day": 41}),
                           ("s2", {"location_id": "cities:s1", "day": 60})):
        update_manuscript(world, {"action": "set_scene", "book": "Book", "chapter": "One", "scene": scene,
                                  "details": details})
    journey = chapter_figure(world, "journey", "Book", "One")
    assert journey["path"] == "renders/manuscript/figures/journey-one.png" and journey["stops"] == 2
    assert journey["caption"] == "The journey of One: Highport → Eastwatch, days 40–60"
    with Image.open(world_path / journey["path"]) as image:
        assert max(image.size) >= 1000
    calendar = chapter_figure(world, "calendar", "Book", "One")
    assert calendar["path"] == "renders/manuscript/figures/calendar-one.png" and calendar["scenes"] == 3
    assert calendar["caption"] == "One on the year: days 40, 41, 60"
    with Image.open(world_path / calendar["path"]) as image:
        assert image.size == (1200, 200)
    create_chapter(world, "Book", "Two", markdown="Nowhere yet.\n")
    with pytest.raises(ManuscriptError, match="at least two places"):
        chapter_figure(world, "journey", "Book", "Two")
    with pytest.raises(ManuscriptError, match="Day of year"):
        chapter_figure(world, "calendar", "Book", "Two")
    weather = chapter_figure(world, "weather", "Book", "One")
    assert weather["path"] == "renders/manuscript/figures/weather-one.png" and weather["scenes"] == 3
    assert [row["place"] for row in weather["rows"]] == ["Highport", "Highport", "Eastwatch"]
    assert [row["day"] for row in weather["rows"]] == [40, 41, 60]
    assert weather["caption"].startswith("Weather in One: 3 scenes, ")
    # The same weather the scene card reads for that place and day.
    card = scene_context(world, "cities:s1", 60)["weather"]
    assert weather["rows"][2]["temperature_c"] == card["temperature_c"]
    assert weather["rows"][2]["sky"] == card["sky"] and weather["rows"][2]["wind_from"] == card["wind_from"]
    with Image.open(world_path / weather["path"]) as image:
        assert image.size[0] == 1200 and image.size[1] == 56 + 32 * 4 + 44
    with pytest.raises(ManuscriptError, match="Place and a Day"):
        chapter_figure(world, "weather", "Book", "Two")
    with pytest.raises(ManuscriptError, match="journey, calendar or weather"):
        chapter_figure(world, "tides", "Book", "One")


def test_a_book_tied_to_a_campaign_meets_the_storms_of_its_years(tmp_path, monkeypatch):
    from world import campaign as campaigns, living_world
    from world.manuscript import list_manuscript, set_book_style
    from world.manuscript.scene_context import book_storms
    world = str(build_world(tmp_path))
    data = campaigns.update_campaigns(world, {"action": "create", "name": "The Long Year"})
    campaign_id = data["active_id"]
    create_book(world, "Book")
    asked = []
    monkeypatch.setattr(living_world, "storm_field", lambda _dir, year: asked.append(year) or f"year {year}")
    # A book tied to no campaign keeps the Weather Year panel's year.
    assert book_storms(world, "Book", 3) is None and asked == []
    assert [row["id"] for row in list_manuscript(world)["campaigns"]] == [campaign_id]
    set_book_style(world, "Book", {"campaign": campaign_id})
    # A scene in year 3 meets the campaign's third year; one without a year, the clock's.
    assert book_storms(world, "Book", 3) == "year 2" and book_storms(world, "Book") == "year 0"
    with pytest.raises(ManuscriptError):
        set_book_style(world, "Book", {"campaign": "../elsewhere"})


def test_two_places_in_another_script_never_share_one_picture():
    from world.manuscript.scene_map import figure_slug
    assert figure_slug("West Haven", "place") == "west-haven"
    north, south = figure_slug("Северск", "place"), figure_slug("Южск", "place")
    assert north != south and north.startswith("place-") and north.isascii()
    assert figure_slug("Æsir Hold", "place") != figure_slug("Ösir Hold", "place")
