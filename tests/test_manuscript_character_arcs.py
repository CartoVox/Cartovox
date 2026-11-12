"""Character arcs: each character's beats tied to chapters and scenes, the
Outline's Arcs view, and the Checks that read them."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from world.manuscript import ManuscriptError, create_book, create_chapter, rename_chapter, update_manuscript

ROOT = Path(__file__).resolve().parents[1]
NODE = shutil.which("node")
SCENED = "Ilse woke.\n\n<!-- atlas:scene id=s1 -->\n\nIlse left the ferry.\n"


def _world(tmp_path: Path, chapters: int = 2) -> str:
    world = tmp_path / "world"
    (world / "codex").mkdir(parents=True)
    (world / "world_summary.json").write_text('{"name": "Test"}', encoding="utf-8")
    (world / "world_lore.json").write_text('{"realms": []}', encoding="utf-8")
    create_book(str(world), "Book")
    create_chapter(str(world), "Book", "One", markdown=SCENED)
    for number in range(2, chapters + 1):
        create_chapter(str(world), "Book", f"Ch{number}", markdown=f"Ilse in chapter {number}.\n")
    return str(world)


def _arcs(world: str, beats: list[dict]) -> dict:
    return update_manuscript(world, {"action": "set_planning", "book": "Book",
                                     "planning": {"character_arcs": beats}})["book"]


def test_beats_are_cleaned_numbered_and_follow_a_renamed_chapter(tmp_path):
    world = _world(tmp_path)
    book = _arcs(world, [
        {"character": "Ilse", "kind": "want", "text": "To cross the river", "chapter": "One", "scene": "s1"},
        {"character": "Ilse", "kind": "Turn", "text": "  She burns the  letter ", "chapter": "Ch2"},
        {"character": "Ilse", "kind": "sulk", "text": "Not a kind", "chapter": "One"},
        {"character": "", "kind": "need", "text": "Nobody", "chapter": "One"},
    ])
    assert book["character_arcs"] == [
        {"id": "b1", "character": "Ilse", "kind": "want", "text": "To cross the river", "chapter": "One", "scene": "s1"},
        {"id": "b2", "character": "Ilse", "kind": "turn", "text": "She burns the letter", "chapter": "Ch2", "scene": ""},
    ]
    with pytest.raises(ManuscriptError):
        _arcs(world, [{"character": "Ilse", "kind": "need", "text": "Rest", "chapter": "Nowhere"}])
    rename_chapter(world, "Book", "Ch2", "The Letter")
    manifest = json.loads((Path(world) / "codex" / "novels" / "Book" / "manuscript.json").read_text(encoding="utf-8"))
    assert [beat["chapter"] for beat in manifest["character_arcs"]] == ["One", "The Letter"]


def test_checks_flag_a_beat_with_no_scene_and_an_arc_that_stops_mid_book(tmp_path):
    from world.manuscript import continuity_report
    world = _world(tmp_path, chapters=6)
    update_manuscript(world, {"action": "set_scene", "book": "Book", "chapter": "Ch5", "scene": "open",
                              "details": {"characters": ["Ilse"]}})
    _arcs(world, [
        {"character": "Ilse", "kind": "want", "text": "To cross", "chapter": "One", "scene": "s1"},
        {"character": "Ilse", "kind": "turn", "text": "She burns the letter", "chapter": "Ch2", "scene": "gone"},
        {"character": "Joran", "kind": "need", "text": "Rest", "chapter": "Ch5", "scene": "open"},
    ])
    report = continuity_report(world, "Book")
    found = {chapter["file"]: [issue for issue in chapter["scene_issues"] if issue["kind"] == "arc"]
             for chapter in report["chapters"]}
    assert not found["One"] and not found["Ch5"]
    unplaced, stops = found["Ch2"]
    assert "no scene there carries it" in unplaced["message"] and unplaced["confidence"] == "low"
    # Ilse's last beat is in chapter 2 of 6, and she is still in chapter 5.
    assert stops["message"] == "Ilse’s arc stops here, in chapter 2 of 6. Ilse is in 1 later scene."
    assert stops["kind_label"] == "Character arc" and stops["subjects"] == ["Ilse"]
    assert any(row["id"] == "arcs" for row in report["coverage"]["checks"])


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_the_arcs_view_lays_each_characters_beats_in_reading_order():
    book = {
        "chapters": [
            {"file": "One", "title": "One", "scenes": [{"id": "open"}, {"id": "s1"}]},
            {"file": "Two", "title": "Two", "scenes": [{"id": "open"}]},
        ],
        "character_arcs": [
            {"id": "b1", "character": "Ilse", "kind": "state", "text": "Afraid", "chapter": "Two", "scene": "open"},
            {"id": "b2", "character": "Ilse", "kind": "want", "text": "To cross", "chapter": "One", "scene": "s1"},
            {"id": "b3", "character": "Ilse", "kind": "state", "text": "Hopeful", "chapter": "One", "scene": ""},
            {"id": "b4", "character": "Aron", "kind": "need", "text": "Rest", "chapter": "Gone", "scene": ""},
            {"id": "b5", "character": "Joran", "kind": "turn", "text": "Leaves", "chapter": "Two", "scene": "x"},
        ],
    }
    script = f"""
        const Planning = require({json.dumps((ROOT / 'web' / 'manuscript-planning.js').as_posix())});
        const book = {json.dumps(book)};
        process.stdout.write(JSON.stringify([
          Planning.arcRows(book),
          Planning.arcStateAt(book, 'ilse', 'One'),
          Planning.arcStateAt(book, 'Ilse', 'Two'),
        ]));
    """
    rows, first, second = json.loads(subprocess.run([NODE, "-e", script], capture_output=True, text=True,
                                                    check=True).stdout)
    # A beat in a vanished chapter is left out; names sort; beats in reading order.
    assert [row["name"] for row in rows] == ["Ilse", "Joran"]
    ilse = rows[0]["beats"]
    assert [beat["id"] for beat in ilse] == ["b2", "b3", "b1"]
    assert [(beat["at"], beat["sceneIndex"], beat["placed"]) for beat in ilse] == [(0, 1, True), (0, -1, False), (1, 0, True)]
    assert rows[1]["beats"][0]["placed"] is False
    assert first["text"] == "Hopeful" and second["text"] == "Afraid"
