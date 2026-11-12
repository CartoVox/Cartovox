"""Whole-book Find and replace: a preview of every match, per-match accept,
one Undo for the whole replace, and 409 on a chapter that changed."""

from __future__ import annotations

from pathlib import Path

import pytest

from world.manuscript import (
    ManuscriptConflict, ManuscriptError, create_book, create_chapter, read_chapter,
    save_chapter, update_manuscript,
)


def _world(tmp_path: Path) -> str:
    world = tmp_path / "world_replace"
    (world / "codex" / "_generated").mkdir(parents=True)
    (world / "codex" / "_generated" / "Overview.md").write_text("# Overview\n", encoding="utf-8")
    (world / "world_summary.json").write_text('{"name": "Test"}', encoding="utf-8")
    (world / "world_lore.json").write_text('{"realms": []}', encoding="utf-8")
    create_book(str(world), "Book")
    create_chapter(str(world), "Book", "One", markdown="Rain on Westhaven. Westhaven sleeps.\n")
    create_chapter(str(world), "Book", "Two", markdown="To Westhaven, said the rider.\n")
    return str(world)


def _preview(world: str, **extra) -> dict:
    return update_manuscript(world, {"action": "preview_replace_book", "book": "Book",
                                     "find": "Westhaven", "replace": "Saltmere", **extra})["preview"]


def test_the_preview_lists_every_match_with_its_context_and_leaves_the_book_alone(tmp_path):
    world = _world(tmp_path)
    preview = _preview(world)
    assert preview["total"] == 3 and not preview["truncated"]
    assert [(row["file"], row["start"], row["text"], row["replacement"]) for row in preview["matches"]] == [
        ("One", 8, "Westhaven", "Saltmere"), ("One", 19, "Westhaven", "Saltmere"),
        ("Two", 3, "Westhaven", "Saltmere")]
    assert preview["matches"][0]["before"] == "Rain on " and preview["matches"][0]["after"].startswith(". Westhaven")
    assert set(preview["versions"]) == {"One", "Two"}
    assert "Westhaven" in read_chapter(world, "Book", "One")["markdown"]
    grouped = update_manuscript(world, {"action": "preview_replace_book", "book": "Book",
                                        "find": r"West(haven)", "replace": "East$1", "regex": True})["preview"]
    assert grouped["matches"][0]["replacement"] == "Easthaven"


def test_accepted_matches_alone_change_and_one_undo_puts_every_chapter_back(tmp_path):
    world = _world(tmp_path)
    preview = _preview(world)
    done = update_manuscript(world, {"action": "replace_book", "book": "Book", "find": "Westhaven",
                                     "replace": "Saltmere", "versions": preview["versions"],
                                     "accept": {"One": [19], "Two": [3]}})["replaced"]
    assert done["replaced"] == 2 and done["undo"] is True
    assert read_chapter(world, "Book", "One")["markdown"] == "Rain on Westhaven. Saltmere sleeps.\n"
    assert read_chapter(world, "Book", "Two")["markdown"] == "To Saltmere, said the rider.\n"
    undone = update_manuscript(world, {"action": "undo_replace_book", "book": "Book"})["undone"]
    assert undone["restored"] == 2 and {row["file"] for row in undone["chapters"]} == {"One", "Two"}
    assert read_chapter(world, "Book", "One")["markdown"] == "Rain on Westhaven. Westhaven sleeps.\n"
    assert read_chapter(world, "Book", "Two")["markdown"] == "To Westhaven, said the rider.\n"
    with pytest.raises(ManuscriptError):
        update_manuscript(world, {"action": "undo_replace_book", "book": "Book"})


def test_a_chapter_changed_since_the_preview_refuses_the_replace_and_the_undo(tmp_path):
    world = _world(tmp_path)
    preview = _preview(world)
    save_chapter(world, "Book", "Two", "To Westhaven, said the rider at dusk.\n")
    with pytest.raises(ManuscriptConflict):
        update_manuscript(world, {"action": "replace_book", "book": "Book", "find": "Westhaven",
                                  "replace": "Saltmere", "versions": preview["versions"],
                                  "accept": {"One": [8], "Two": [3]}})
    # Refused as a whole: the unchanged chapter was not written either.
    assert read_chapter(world, "Book", "One")["markdown"] == "Rain on Westhaven. Westhaven sleeps.\n"
    update_manuscript(world, {"action": "replace_book", "book": "Book", "find": "Westhaven", "replace": "Saltmere"})
    save_chapter(world, "Book", "One", "Rain on Saltmere. Saltmere sleeps. A new line.\n")
    with pytest.raises(ManuscriptConflict):
        update_manuscript(world, {"action": "undo_replace_book", "book": "Book"})
    assert "A new line" in read_chapter(world, "Book", "One")["markdown"]
