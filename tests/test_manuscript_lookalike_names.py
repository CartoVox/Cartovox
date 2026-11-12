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
