"""Named export presets: a submission Word file, a paperback PDF, an e-book,
and the author's own, none of which changes the book's style."""

from __future__ import annotations

import zipfile
from pathlib import Path

import pytest

from world.manuscript import create_book, create_chapter, export_book, set_book_style, update_manuscript
from world.manuscript.base import ManuscriptError


def _world(tmp_path: Path) -> str:
    world = tmp_path / "world"
    (world / "codex").mkdir(parents=True)
    (world / "world_summary.json").write_text('{"name": "Test"}', encoding="utf-8")
    (world / "world_lore.json").write_text('{"realms": []}', encoding="utf-8")
    create_book(str(world), "Book")
    create_chapter(str(world), "Book", "One", markdown="The road ran north.\n")
    set_book_style(str(world), "Book", {"author": "A. Writer", "font": "palatino", "dedication": "For you",
                                        "opening": "drop-cap"})
    return str(world)


def _document(path: str) -> str:
    with zipfile.ZipFile(path) as bundle:
        return bundle.read("word/document.xml").decode("utf-8") + bundle.read("word/header1.xml").decode("utf-8") \
            + bundle.read("word/styles.xml").decode("utf-8")


def test_the_submission_preset_sets_a_standard_manuscript_and_keeps_the_book(tmp_path):
    world = _world(tmp_path)
    result = export_book(world, "Book", None, "submission")
    assert result["download_name"] == "Book-submission-manuscript.docx"
    document = _document(result["path"])
    assert 'w:ascii="Times New Roman"' in document and 'w:line="480"' in document
    assert "A. Writer / Book / " in document and " PAGE " in document
    assert "For you" not in document and "dropCap" not in document
    # The book's own style is untouched, and a plain export still uses it.
    plain = _document(export_book(world, "Book", "docx")["path"])
    assert "Palatino" in plain and "For you" in plain and "dropCap" in plain


def test_presets_are_listed_and_the_authors_own_are_kept_and_deleted(tmp_path):
    world = _world(tmp_path)
    book = update_manuscript(world, {
        "action": "save_export_preset", "book": "Book", "name": "Review copy", "format": "epub"})["book"]
    rows = {row["id"]: row for row in book["export_presets"]}
    assert {"submission", "paperback", "ebook", "p1"} <= set(rows)
    assert rows["paperback"]["format"] == "pdf" and rows["paperback"]["style"]["page_size"] == "5.5x8.5"
    own = rows["p1"]
    assert own["name"] == "Review copy" and not own["built_in"] and own["style"]["font"] == "palatino"
    assert "author" not in own["style"] and "dedication" not in own["style"]
    set_book_style(world, "Book", {"font": "georgia"})
    with zipfile.ZipFile(export_book(world, "Book", None, "p1")["path"]) as bundle:
        assert any(name.endswith(".xhtml") for name in bundle.namelist())
    book = update_manuscript(world, {"action": "delete_export_preset", "book": "Book", "preset": "p1"})["book"]
    assert "p1" not in {row["id"] for row in book["export_presets"]}
    with pytest.raises(ManuscriptError):
        update_manuscript(world, {"action": "delete_export_preset", "book": "Book", "preset": "submission"})
    with pytest.raises(ManuscriptError):
        export_book(world, "Book", None, "paperback")
    with pytest.raises(ManuscriptError):
        update_manuscript(world, {"action": "save_export_preset", "book": "Book", "name": "X", "format": "rtf"})
