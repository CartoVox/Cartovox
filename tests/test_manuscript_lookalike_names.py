"""Checks: two characters whose given names a reader may take for one another."""

from __future__ import annotations

from pathlib import Path

from world.manuscript import create_book


def _world(tmp_path: Path) -> str:
    world = tmp_path / "world"
    (world / "codex").mkdir(parents=True)
    (world / "world_summary.json").write_text('{"name": "Test"}', encoding="utf-8")
    (world / "world_lore.json").write_text('{"realms": []}', encoding="utf-8")
    return str(world)


def test_names_look_alike_by_opening_slip_or_shape_but_not_by_initial_alone():
    from world.manuscript.continuity_checks import given_name, names_look_alike
    assert names_look_alike("Kaela", "Kaelin")      # a long shared opening
    assert names_look_alike("Arin", "Aron")         # one slip apart
    assert names_look_alike("Maren", "Marten")      # opening and ending
    assert not names_look_alike("Mira", "Marten")   # the same initial is not enough
    assert not names_look_alike("Thomas", "Thorin")
    assert not names_look_alike("Ana", "Ava")       # too short to mistake on the page
    assert not names_look_alike("Kaela", "kaela")
    assert given_name("Lady Kaela Vane") == "Kaela" and given_name("Arin's") == "Arin"


def test_one_characters_own_names_never_pair_and_scene_cast_counts():
    from world.manuscript.continuity_checks import cast_lookalikes
    kael = {"name": "Kaelin Vane"}
    people = {"kaelin vane": kael, "kaelith": kael, "arin": {"name": "Arin"}}
    pairs = cast_lookalikes(people, ["Aron", "Mira"])
    # Kaelin's alias Kaelith is the same person; Aron has no page but is in a scene.
    assert pairs == [("Arin", "Aron")]


def test_checks_report_a_look_alike_pair_where_the_second_name_first_appears(tmp_path):
    from world.manuscript import continuity_report, create_chapter
    world = _world(tmp_path)
    folder = Path(world) / "codex" / "characters"
    folder.mkdir(parents=True)
    for name in ("Kaela", "Kaelin", "Mira"):
        (folder / f"{name}.md").write_text(f"---\nname: {name}\n---\n\n# {name}\n", encoding="utf-8")
    create_book(world, "Book")
    create_chapter(world, "Book", "One", markdown="Kaela rode north with Mira.\n")
    create_chapter(world, "Book", "Two", markdown="Mira slept.\n\nAt dawn [[Kaelin]] came to the ford.\n")
    create_chapter(world, "Book", "Three", markdown="Kaelin and Kaela argued.\n")
    report = continuity_report(world, "Book")
    found = {chapter["file"]: [issue for issue in chapter["scene_issues"] if issue["kind"] == "lookalike"]
             for chapter in report["chapters"]}
    assert not found["One"] and not found["Three"]
    [issue] = found["Two"]
    assert issue["quote"] == "Kaelin" and issue["subjects"] == ["Kaelin", "Kaela"]
    assert issue["world"] == "Kaela first appears in One." and issue["confidence"] == "low"
    assert issue["kind_label"] == "Look-alike names"
    assert any(row["id"] == "lookalikes" for row in report["coverage"]["checks"])


def test_places_pair_by_the_word_a_reader_remembers_and_only_when_the_book_names_them():
    from world.manuscript.continuity_checks import place_core, place_lookalikes
    assert place_core("The Kaelmor Pass") == "Kaelmor" and place_core("Isle of Varrow") == "Varrow"
    places = [("cities:1", ["Kaelmor", "Old Kaelmor"]), ("rivers:2", ["River Kaelmorn"]),
              ("cities:3", ["Varrow"]), ("cities:4", ["Varrin"]), ("cities:5", ["Brightwater"])]
    texts = ["They left Kaelmor at dawn and forded the [[Kaelmorn]].", "Varrow slept."]
    # Varrin is never written, so it never pairs; a scene's place counts unwritten.
    assert place_lookalikes(places, texts) == [("Kaelmor", "Kaelmorn")]
    assert place_lookalikes(places, texts, ["Varrin"]) == [("Kaelmor", "Kaelmorn"), ("Varrin", "Varrow")]
    # One place's own names never pair.
    assert place_lookalikes([("cities:1", ["Kaelmor", "Kaelmorn"])], texts) == []


def test_checks_report_look_alike_places_where_the_second_first_appears(tmp_path, monkeypatch):
    from world import gazetteer
    from world.manuscript import continuity_report, create_chapter
    world = _world(tmp_path)
    entries = [{"id": "cities:1", "kind": "cities", "name": "Kaelmor", "aliases": []},
               {"id": "cities:2", "kind": "cities", "name": "Kaelmorn", "aliases": []}]
    monkeypatch.setattr(gazetteer, "build_gazetteer_index", lambda *_args, **_kw: {"entries": entries})
    create_book(world, "Book")
    create_chapter(world, "Book", "One", markdown="They rode out of Kaelmor.\n")
    create_chapter(world, "Book", "Two", markdown="By night they reached Kaelmorn.\n")
    report = continuity_report(world, "Book")
    found = {chapter["file"]: [issue for issue in chapter["scene_issues"] if issue["kind"] == "lookalike-place"]
             for chapter in report["chapters"]}
    assert not found["One"]
    [issue] = found["Two"]
    assert issue["subjects"] == ["Kaelmorn", "Kaelmor"] and issue["confidence"] == "low"
    assert issue["kind_label"] == "Look-alike place names"
    assert any(row["id"] == "place_lookalikes" for row in report["coverage"]["checks"])


def test_names_are_read_by_sound_in_any_script_and_the_worlds_own_letters():
    from world.manuscript.continuity_checks import NameReader, names_look_alike
    assert names_look_alike("Caelin", "Kaela")       # one sound, two spellings
    assert names_look_alike("Élise", "Elise")        # a mark is not another name
    assert names_look_alike("Кайла", "Кайлин")       # Cyrillic, by its own letters
    assert names_look_alike("Кайлин", "Kailyn")      # and against its romanised spelling
    assert names_look_alike("Θέων", "Theon")         # Greek, against its romanised spelling
    # A tongue that writes "th" as one letter: Thara and Tara open on two letters.
    sounds = {"consonants": ["th", "t", "r", "n"], "vowels": ["a", "e"]}
    reader = NameReader({"tongue:hill": {"sounds": sounds}})
    assert reader.letters("Thara") == ("th", "a", "r", "a")
    assert names_look_alike("Tharan", "Tharen", reader)
    assert not names_look_alike("Thara", "Tara", reader)


def test_a_tongues_two_forms_of_one_given_name_never_pair():
    from world.manuscript.continuity_checks import NameReader, cast_lookalikes
    forms = {"marks": True, "feminine": ["a"], "masculine": ["an"], "neutral": ["e"]}
    spec = {"tongue": {"id": "hill", "given_forms": forms}}
    reader = NameReader({"tongue:hill": spec}, spoken=["tongue:hill"])
    people = {"corvan": {"name": "Corvan"}, "corva": {"name": "Corva"}, "arin": {"name": "Arin"},
              "aron": {"name": "Aron"}}
    # Corvan and Corva are one name in two forms; Arin and Aron are a slip.
    assert cast_lookalikes(people, [], reader) == [("Arin", "Aron")]
    # Without the tongue they are a look-alike pair like any other.
    assert ("Corva", "Corvan") in cast_lookalikes(people, [])
