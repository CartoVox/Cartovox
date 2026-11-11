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
