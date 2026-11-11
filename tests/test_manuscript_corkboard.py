"""The Outline's corkboard keeps where the author put each scene's card."""

from __future__ import annotations

from pathlib import Path

import pytest

from world.manuscript import create_book, create_chapter, update_manuscript
from world.manuscript.base import ManuscriptError
from world.manuscript.planning import normalise_planning


def test_card_places_are_saved_bounded_and_replaced_whole(tmp_path: Path):
    world = tmp_path / "world"
    (world / "codex").mkdir(parents=True)
    (world / "world_summary.json").write_text('{"name": "T"}', encoding="utf-8")
    create_book(str(world), "Book")
    create_chapter(str(world), "Book", "One", markdown="Words.\n")
    book = update_manuscript(str(world), {"action": "set_planning", "book": "Book", "planning": {
        "corkboard": {"One/open": [120.6, -5], "One/s2": [10, 9_999_999]}}})["book"]
    assert book["corkboard"] == {"One/open": [120, 0], "One/s2": [10, 200_000]}
    # Other planning is untouched by a corkboard move, and Tidy empties it.
    assert book["colour_labels"] == []
    book = update_manuscript(str(world), {"action": "set_planning", "book": "Book", "planning": {"corkboard": {}}})["book"]
    assert book["corkboard"] == {}
    with pytest.raises(ManuscriptError):
        update_manuscript(str(world), {"action": "set_planning", "book": "Book",
                                       "planning": {"corkboard": {"One/open": ["left", 3]}}})
    assert normalise_planning({"corkboard": {"no-slash": [1, 2], "A/b": [1, 2]}})["corkboard"] == {"A/b": [1, 2]}


def test_a_chapter_keeps_its_own_id_through_a_rename(tmp_path: Path):
    import json

    from world.manuscript import list_manuscript, rename_chapter

    world = tmp_path / "world"
    (world / "codex").mkdir(parents=True)
    (world / "world_summary.json").write_text('{"name": "T"}', encoding="utf-8")
    create_book(str(world), "Book")
    create_chapter(str(world), "Book", "One", markdown="Words.\n")
    uid = list_manuscript(str(world))["books"][0]["chapters"][0]["uid"]
    rename_chapter(str(world), "Book", "One", "First Light")
    # A new chapter under the old name is another chapter, with its own id.
    create_chapter(str(world), "Book", "One", markdown="More.\n")
    rows = list_manuscript(str(world))["books"][0]["chapters"]
    assert [row["file"] for row in rows] == ["First Light", "One"]
    assert rows[0]["uid"] == uid and rows[1]["uid"] != uid
    # A row saved before chapters had ids reads the same id every time, and
    # two rows that share one are told apart.
    manifest = world / "codex" / "novels" / "Book" / "manuscript.json"
    data = json.loads(manifest.read_text(encoding="utf-8"))
    data["chapters"][1]["uid"] = uid
    del data["chapters"][0]["uid"]
    manifest.write_text(json.dumps(data), encoding="utf-8")
    first = [row["uid"] for row in list_manuscript(str(world))["books"][0]["chapters"]]
    assert first == [row["uid"] for row in list_manuscript(str(world))["books"][0]["chapters"]]
    assert len(set(first)) == 2
