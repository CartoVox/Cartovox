"""The Outline's drag: a scene placed before another, in its chapter or the next."""

from __future__ import annotations

from pathlib import Path

import pytest

from world.manuscript import create_book, create_chapter, update_manuscript
from world.manuscript.base import ManuscriptConflict, ManuscriptError
from world.manuscript.scenes import placed_scene_texts, split_scenes

ONE = ("Opening words.\n\n<!-- atlas:scene id=s1 -->\n\nFirst scene.\n\n"
       "<!-- atlas:scene id=s2 -->\n\nSecond scene.\n")
TWO = "Other opening.\n\n<!-- atlas:scene id=s1 -->\n\nOther first.\n"


def _world(tmp_path: Path) -> str:
    world = tmp_path / "world"
    (world / "codex").mkdir(parents=True)
    (world / "world_summary.json").write_text('{"name": "Test"}', encoding="utf-8")
    (world / "world_lore.json").write_text('{"realms": []}', encoding="utf-8")
    return str(world)


def _bodies(markdown: str) -> list[str]:
    return [segment["text"].strip().split("\n")[-1] for segment in split_scenes(markdown)]


def test_a_scene_moves_before_another_in_its_own_chapter():
    placed = placed_scene_texts(ONE, [{"id": "open", "title": "Dawn"}], "s2", before="open")
    assert _bodies(placed["source"]) == ["Second scene.", "Opening words.", "First scene."]
    # The opening took a marker of its own, and its details followed it.
    opened = split_scenes(placed["source"])[1]["id"]
    assert opened == "s3" and placed["source_meta"] == [{"id": "s3", "title": "Dawn"}]
    to_end = placed_scene_texts(ONE, [], "s1", before="")
    assert _bodies(to_end["source"]) == ["Opening words.", "Second scene.", "First scene."]


def test_a_scene_moves_into_another_chapter_with_its_details():
    placed = placed_scene_texts(ONE, [{"id": "s1", "pov": "Ada"}], "s1",
                                TWO, [{"id": "s1", "pov": "Bram"}], before="s1")
    assert _bodies(placed["source"]) == ["Opening words.", "Second scene."]
    assert placed["source_meta"] == []
    # s1 is taken in the other chapter (and its opening became s2), so the
    # arriving scene is s3 there and keeps its point of view.
    assert placed["scene"] == "s3"
    assert [segment["id"] for segment in split_scenes(placed["target"])] == ["s2", "s3", "s1"]
    assert _bodies(placed["target"]) == ["Other opening.", "First scene.", "Other first."]
    assert {"id": "s3", "pov": "Ada"} in placed["target_meta"]
    with pytest.raises(ManuscriptError):
        placed_scene_texts(ONE, [], "s9", TWO, [], before="")
    with pytest.raises(ManuscriptError):
        placed_scene_texts(ONE, [], "s1", TWO, [], before="s7")


def test_place_scene_rewrites_both_chapters_and_keeps_their_history(tmp_path):
    world = _world(tmp_path)
    create_book(world, "Book")
    create_chapter(world, "Book", "One", markdown=ONE)
    create_chapter(world, "Book", "Two", markdown=TWO)
    result = update_manuscript(world, {"action": "place_scene", "book": "Book", "chapter": "One",
                                       "scene": "s2", "to_chapter": "Two", "before": ""})
    placed = result["placed"]
    assert placed["to_chapter"] == "Two" and [row["chapter"] for row in placed["chapters"]] == ["One", "Two"]
    book_dir = Path(world) / "codex" / "novels" / "Book"
    assert "Second scene." not in (book_dir / "One.md").read_text(encoding="utf-8")
    assert (book_dir / "Two.md").read_text(encoding="utf-8").rstrip().endswith("Second scene.")
    assert all(row["history"] for row in placed["chapters"])
    with pytest.raises(ManuscriptConflict):
        update_manuscript(world, {"action": "place_scene", "book": "Book", "chapter": "Two",
                                  "scene": "s1", "before": "", "versions": {"Two": "stale"}})
