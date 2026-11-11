"""A book's planning vocabulary: colour labels, scene fields, collections
and character facts that change from chapter to chapter."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from world.manuscript import create_book, create_chapter, update_manuscript
from world.manuscript.base import ManuscriptError
from world.manuscript.planning import facts_at, normalise_planning

ROOT = Path(__file__).resolve().parents[1]
NODE = shutil.which("node")
SCENED = "Opening.\n\n<!-- atlas:scene id=s1 -->\n\nLater.\n"


def _world(tmp_path: Path) -> str:
    world = tmp_path / "world"
    (world / "codex").mkdir(parents=True)
    (world / "world_summary.json").write_text('{"name": "Test"}', encoding="utf-8")
    (world / "world_lore.json").write_text('{"realms": []}', encoding="utf-8")
    create_book(str(world), "Book")
    create_chapter(str(world), "Book", "One", markdown=SCENED)
    create_chapter(str(world), "Book", "Two", markdown="Morning.\n")
    create_chapter(str(world), "Book", "Three", markdown="Night.\n")
    return str(world)


def _run(world: str, **command) -> dict:
    return update_manuscript(world, {"book": "Book", **command})["book"]


def test_labels_and_fields_are_numbered_and_worn_by_chapters_and_scenes(tmp_path):
    world = _world(tmp_path)
    book = _run(world, action="set_planning", planning={
        "colour_labels": [{"name": "Act I", "colour": "blue"}, {"name": " Reveal ", "colour": "nope"}],
        "scene_fields": [{"name": "Goal"}, {"name": ""}]})
    assert book["colour_labels"] == [{"id": "l1", "name": "Act I", "colour": "blue"},
                                     {"id": "l2", "name": "Reveal", "colour": "red"}]
    assert book["scene_fields"] == [{"id": "f1", "name": "Goal"}]
    book = _run(world, action="set_details", chapter="One", details={"colour": "l1"})
    assert book["chapters"][0]["colour"] == "l1"
    book = _run(world, action="set_scene", chapter="One", scene="s1",
                details={"colour": "l2", "fields": {"f1": "Find the ferry", "f9": " "}})
    scene = next(row for row in book["chapters"][0]["scenes"] if row["id"] == "s1")
    assert scene["colour"] == "l2" and scene["fields"] == {"f1": "Find the ferry"}
    with pytest.raises(ManuscriptError):
        _run(world, action="set_scene", chapter="One", scene="s1", details={"fields": {"goal": "x"}})
    # Renaming a label keeps the chapters that wear it; other lists are kept.
    book = _run(world, action="set_planning", planning={
        "colour_labels": [{"id": "l1", "name": "Act One", "colour": "green"}]})
    assert book["colour_labels"][0]["name"] == "Act One" and book["scene_fields"][0]["name"] == "Goal"
    assert book["chapters"][0]["colour"] == "l1"
    with pytest.raises(ManuscriptError):
        _run(world, action="set_planning", planning={})


def test_a_collection_keeps_only_known_filter_fields(tmp_path):
    world = _world(tmp_path)
    book = _run(world, action="set_planning", planning={"collections": [
        {"name": "Blue goals", "filter": {"colour": "l1", "field": "f1", "nonsense": "x", "text": ""}}]})
    assert book["collections"] == [{"id": "c1", "name": "Blue goals", "filter": {"colour": "l1", "field": "f1"}}]


def test_character_facts_hold_from_their_chapter_until_changed(tmp_path):
    world = _world(tmp_path)
    book = _run(world, action="set_planning", planning={"character_facts": [
        {"character": "Ada", "fact": "Age", "value": "17", "from": "One"},
        {"character": "Ada", "fact": "Title", "value": "Ferrywoman", "from": "One"},
        {"character": "Ada", "fact": "Age", "value": "18", "from": "Three"},
        {"character": "Ada", "fact": "Title", "value": "", "from": "Two"},
    ]})
    manifest = {"chapters": book["chapters"], "character_facts": book["character_facts"]}
    assert facts_at(manifest, "One") == {"Ada": {"Age": "17", "Title": "Ferrywoman"}}
    assert facts_at(manifest, "Two") == {"Ada": {"Age": "17"}}
    assert facts_at(manifest, "Three") == {"Ada": {"Age": "18"}}
    with pytest.raises(ManuscriptError):
        _run(world, action="set_planning", planning={"character_facts": [
            {"character": "Ada", "fact": "Age", "value": "9", "from": "Nowhere"}]})
    # A fact follows its chapter's new name.
    book = _run(world, action="rename_chapter", chapter="Three", title="Finale")
    assert {row["from"] for row in book["character_facts"]} == {"One", "Two", "Finale"}


def test_planning_from_a_hand_edited_manifest_is_bounded():
    planning = normalise_planning({"colour_labels": [{"name": f"L{i}"} for i in range(40)],
                                   "scene_fields": "not a list", "character_facts": [{"character": "Ada"}]})
    assert len(planning["colour_labels"]) == 16 and planning["scene_fields"] == []
    assert planning["character_facts"] == []


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_the_outline_filter_and_the_world_panel_read_the_same_planning():
    script = f"""
        const P = require({json.dumps((ROOT / 'web' / 'manuscript-planning.js').as_posix())});
        const chapter = {{ file: 'One', status: 'draft', colour: 'l1' }};
        const scene = {{ title: 'Ferry', pov: 'Ada', fields: {{ f1: 'Find the ferry' }}, characters: ['Bram'] }};
        const book = {{ chapters: [{{ file: 'One' }}, {{ file: 'Two' }}, {{ file: 'Three' }}], character_facts: [
          {{ id: 'k1', character: 'Ada', fact: 'Age', value: '17', from: 'One' }},
          {{ id: 'k2', character: 'Ada', fact: 'Age', value: '18', from: 'Three' }},
          {{ id: 'k3', character: 'Ada', fact: 'Title', value: 'Ferrywoman', from: 'One' }},
          {{ id: 'k4', character: 'Ada', fact: 'Title', value: '', from: 'Two' }} ] }};
        const pick = rows => rows.map(row => `${{row.fact}}=${{row.value}}`);
        process.stdout.write(JSON.stringify({{
          colour: P.matches(scene, chapter, {{ colour: 'l1' }}),
          otherColour: P.matches({{ ...scene, colour: 'l2' }}, chapter, {{ colour: 'l1' }}),
          field: P.matches(scene, chapter, {{ field: 'f1', field_value: 'ferry' }}),
          emptyField: P.matches(scene, chapter, {{ field: 'f2' }}),
          text: P.matches(scene, chapter, {{ text: 'bram' }}),
          status: P.matches(scene, chapter, {{ status: 'done' }}),
          filtering: [P.filtering({{}}), P.filtering({{ text: ' ' }}), P.filtering({{ colour: 'l1' }})],
          one: pick(P.factsAt(book, 'One')), two: pick(P.factsAt(book, 'Two')), three: pick(P.factsAt(book, 'Three')),
        }}));
    """
    out = json.loads(subprocess.run([NODE, "-e", script], capture_output=True, text=True,
                                    check=True).stdout)
    assert out["colour"] and not out["otherColour"] and out["field"] and not out["emptyField"]
    assert out["text"] and not out["status"]
    assert out["filtering"] == [False, False, True]
    assert out["one"] == ["Age=17", "Title=Ferrywoman"]
    assert out["two"] == ["Age=17"] and out["three"] == ["Age=18"]
