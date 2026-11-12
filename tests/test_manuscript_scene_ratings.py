"""Scene ratings: a scene field rated from 1 to 10 in every scene, drawn by
the Outline's Ratings view as a line across the book."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from world.manuscript import create_book, create_chapter, update_manuscript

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
    return str(world)


def _run(world: str, **command) -> dict:
    return update_manuscript(world, {"book": "Book", **command})["book"]


def test_a_scene_field_can_be_a_scale_and_keeps_its_ratings(tmp_path):
    world = _world(tmp_path)
    book = _run(world, action="set_planning", planning={
        "scene_fields": [{"name": "Goal"}, {"name": "Tension", "scale": True}, {"name": "Humour", "scale": "yes"}]})
    # Only a true flag makes a scale; a field without one stays a line of text.
    assert book["scene_fields"] == [{"id": "f1", "name": "Goal"}, {"id": "f2", "name": "Tension", "scale": True},
                                    {"id": "f3", "name": "Humour"}]
    book = _run(world, action="set_scene", chapter="One", scene="s1", details={"fields": {"f2": "8"}})
    scene = next(row for row in book["chapters"][0]["scenes"] if row["id"] == "s1")
    assert scene["fields"] == {"f2": "8"}
    # Turning the scale off keeps every rating the scenes hold.
    book = _run(world, action="set_planning", planning={"scene_fields": [{"id": "f2", "name": "Tension"}]})
    assert book["scene_fields"] == [{"id": "f2", "name": "Tension"}]
    scene = next(row for row in book["chapters"][0]["scenes"] if row["id"] == "s1")
    assert scene["fields"] == {"f2": "8"}


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_ratings_are_drawn_in_reading_order_with_gaps_and_the_outline_filter():
    book = {
        "scene_fields": [{"id": "f1", "name": "Goal"}, {"id": "f2", "name": "Tension", "scale": True},
                         {"id": "f3", "name": "Humour", "scale": True}],
        "chapters": [
            {"file": "One", "title": "One", "scenes": [
                {"id": "s0", "fields": {"f2": "3", "f3": "9"}},
                {"id": "s1", "title": "Ford", "fields": {"f2": "11", "f3": "2"}}]},
            {"file": "Two", "title": "Two", "scenes": [
                {"id": "s0", "fields": {"f2": "7", "f1": "Run"}}]},
        ],
    }
    script = f"""
        const Planning = require({json.dumps((ROOT / 'web' / 'manuscript-planning.js').as_posix())});
        const book = {json.dumps(book)};
        process.stdout.write(JSON.stringify([
          Planning.ratingSeries(book),
          Planning.ratingSeries(book, (scene, chapter) => chapter.file === 'Two'),
        ]));
    """
    every, filtered = json.loads(subprocess.run([NODE, "-e", script], capture_output=True, text=True,
                                                check=True).stdout)
    assert [row["name"] for row in every["series"]] == ["Tension", "Humour"]
    # Eleven is no rating: the Tension line has a gap at the second scene.
    assert every["series"][0]["points"] == [{"at": 0, "value": 3}, {"at": 2, "value": 7}]
    assert every["series"][1]["points"] == [{"at": 0, "value": 9}, {"at": 1, "value": 2}]
    assert every["series"][0]["colour"] != every["series"][1]["colour"]
    assert [(scene["chapter"], scene["index"], scene["chapterNumber"]) for scene in every["scenes"]] == [
        ("One", 0, 1), ("One", 1, 1), ("Two", 0, 2)]
    assert [(start["at"], start["number"]) for start in every["starts"]] == [(0, 1), (2, 2)]
    assert filtered["series"][0]["points"] == [{"at": 0, "value": 7}] and len(filtered["scenes"]) == 1


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_the_ratings_view_downloads_its_ratings_as_csv_and_markdown():
    book = {
        "scene_fields": [{"id": "f2", "name": "Tension", "scale": True}],
        "chapters": [{"file": "One", "title": "One, the Ford", "scenes": [
            {"id": "s0", "title": "A | B", "fields": {"f2": "3"}}, {"id": "s1", "fields": {}}]}],
    }
    script = f"""
        const Planning = require({json.dumps((ROOT / 'web' / 'manuscript-planning.js').as_posix())});
        const rows = Planning.ratingRows(Planning.ratingSeries({json.dumps(book)}),
          {{ chapter: 'Chapter', chapterTitle: 'Chapter title', scene: 'Scene', title: 'Title' }});
        process.stdout.write(JSON.stringify([rows, Planning.ratingCsv(rows), Planning.ratingMarkdown(rows, 'Book')]));
    """
    rows, csv, markdown = json.loads(subprocess.run([NODE, "-e", script], capture_output=True, text=True,
                                                    check=True).stdout)
    # The unrated scene is left out; the CSV quotes the comma.
    assert rows == [["Chapter", "Chapter title", "Scene", "Title", "Tension"], [1, "One, the Ford", 1, "A | B", 3]]
    assert csv.splitlines()[1] == '1,"One, the Ford",1,A | B,3'
    assert "| 1 | One, the Ford | 1 | A \\| B | 3 |" in markdown


def test_the_markdown_export_ends_with_the_books_scene_ratings(tmp_path):
    from world.manuscript.export import export_book
    world = _world(tmp_path)
    _run(world, action="set_planning", planning={"scene_fields": [{"name": "Tension", "scale": True}]})
    _run(world, action="set_scene", chapter="One", scene="s1", details={"fields": {"f1": "8"}})
    result = export_book(world, "Book", "markdown")
    text = Path(result["path"]).read_text(encoding="utf-8")
    table = text[text.index("## Scene ratings"):]
    assert "| Chapter | Scene | Title | Tension |" in table
    assert "| 1 | 2 |  | 8 |" in table
