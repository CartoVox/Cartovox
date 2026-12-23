"""Books and chapters written inside CartoVox stay portable and safe."""

from __future__ import annotations

import base64
import re
import hashlib
import json
import os
import time
import zipfile
from pathlib import Path

import pytest

from studio_routes.world_mutations import dispatch_world_mutation_route
from studio_routes.world_read import dispatch_world_read_route
from studio_routes.world_actions import dispatch_world_action_route
from world.endpoint_contract import endpoint_contracts
from world.manuscript import (
    HISTORY_KEEP, MAX_CHAPTER_BYTES, ManuscriptConflict, ManuscriptError,
    ManuscriptNotFound,
    clean_title, count_words, create_book, create_chapter, create_chapters, delete_book,
    continuity_report, delete_chapter, duplicate_chapter, export_book, list_figures,
    list_link_targets, list_manuscript, normalise_style, read_chapter, read_history,
    purge_trash, restore_trash, search_book, set_book_style, set_chapter_details,
    rename_book, rename_chapter, reorder_chapters, save_chapter,
    set_chapter_status, set_chapter_target, update_manuscript,
)
from world.manuscript import storage as manuscript_storage
from world.storage import classify_path
from world.writing_interchange import export_writing_bundle
from world.ui_text import Text, error_body


WORLD_ID = "world_manuscript"


def _world(tmp_path: Path) -> Path:
    world = tmp_path / WORLD_ID
    (world / "codex" / "_generated").mkdir(parents=True)
    (world / "codex" / "_generated" / "Overview.md").write_text(
        "# Overview\n", encoding="utf-8")
    (world / "world_summary.json").write_text('{"name": "Test"}', encoding="utf-8")
    (world / "world_lore.json").write_text('{"realms": []}', encoding="utf-8")
    return world


class _FrozenClock:
    """Stands in for storage's time module so saves land on a chosen millisecond."""

    def __init__(self, now: float) -> None:
        self.now = now

    def time(self) -> float:
        return self.now

    def __getattr__(self, name):
        return getattr(time, name)


def _hashes(world: Path) -> dict[str, str]:
    rows = {}
    for path in world.rglob("*"):
        if path.is_file() and "codex/novels" not in path.as_posix():
            rows[path.relative_to(world).as_posix()] = hashlib.sha256(
                path.read_bytes()).hexdigest()
    return rows


# --------------------------------------------------------------------------
# Titles and counting
# --------------------------------------------------------------------------

def test_titles_are_made_safe_and_reserved_names_are_refused():
    assert clean_title("  The   Long/Road: Part\tOne  ") == "The Long-Road- Part One"
    assert clean_title("Chapter.md") == "Chapter"
    assert clean_title("../evil") == "evil"
    assert clean_title(".hidden") == "hidden"
    for bad in ("", "   ", "_template", "x" * 121):
        with pytest.raises(ManuscriptError):
            clean_title(bad)


def test_word_count_treats_hyphens_apostrophes_and_unicode_as_one_word():
    assert count_words("") == 0
    assert count_words("It's a well-known road — naïve café.") == 6
    assert count_words("# Heading\n\nTwo *words*.") == 3


# --------------------------------------------------------------------------
# Books and chapters
# --------------------------------------------------------------------------

def test_book_names_remain_distinct_across_filesystems(tmp_path):
    world = str(_world(tmp_path))
    create_book(world, "Café")
    create_book(world, "Draft")
    with pytest.raises(ManuscriptError, match="already exists"):
        rename_book(world, "Draft", "CAFE\u0301")
    rename_book(world, "Draft", "DRAFT")
    trash = delete_book(world, "Café")
    create_book(world, "CAFÉ")
    with pytest.raises(ManuscriptError, match="Cannot restore"):
        restore_trash(world, Path(trash["trash"]).name)
    assert (Path(world) / trash["trash"]).is_dir()


def test_book_and_chapter_lifecycle_keeps_order_across_rename(tmp_path):
    world = str(_world(tmp_path))
    book = create_book(world, "The Long Road")
    assert book["id"] == "The Long Road" and book["chapters"] == []
    with pytest.raises(ManuscriptError):
        create_book(world, "the long road")

    create_chapter(world, "The Long Road", "One")
    create_chapter(world, "The Long Road", "Three")
    book = create_chapter(world, "The Long Road", "Two", after="One")
    assert [row["file"] for row in book["chapters"]] == ["One", "Two", "Three"]

    book = rename_chapter(world, "The Long Road", "Two", "Second")
    assert [row["file"] for row in book["chapters"]] == ["One", "Second", "Three"]
    assert (Path(world) / "codex/novels/The Long Road/Second.md").is_file()
    assert not (Path(world) / "codex/novels/The Long Road/Two.md").exists()
    with pytest.raises(ManuscriptError):
        rename_chapter(world, "The Long Road", "One", "three")

    book = reorder_chapters(world, "The Long Road", ["Three", "One"])
    assert [row["file"] for row in book["chapters"]] == ["Three", "One", "Second"]
    with pytest.raises(ManuscriptError):
        reorder_chapters(world, "The Long Road", ["One", "One"])
    with pytest.raises(ManuscriptError):
        reorder_chapters(world, "The Long Road", ["Missing"])

    book = set_chapter_status(world, "The Long Road", "One", "revising")
    assert book["chapters"][1]["status"] == "revising"
    with pytest.raises(ManuscriptError):
        set_chapter_status(world, "The Long Road", "One", "finished")
    book = set_chapter_target(world, "The Long Road", "One", 2500)
    assert book["chapters"][1]["target_words"] == 2500
    assert book["target_words"] == 2500

    book = rename_book(world, "The Long Road", "The Longer Road")
    assert book["id"] == "The Longer Road"
    assert [row["file"] for row in book["chapters"]] == ["Three", "One", "Second"]
    listing = list_manuscript(world)
    assert [row["id"] for row in listing["books"]] == ["The Longer Road"]
    with pytest.raises(ManuscriptNotFound):
        read_chapter(world, "The Long Road", "One")


def test_chapter_batch_is_ordered_and_rejects_the_whole_duplicate_batch(tmp_path):
    world = str(_world(tmp_path))
    create_book(world, "Book")
    create_chapter(world, "Book", "Anchor", markdown="Before.")
    book = create_chapters(world, "Book", [
        {"title": "Chapter One", "markdown": "First."},
        {"title": "Chapter Two", "markdown": "Second."},
    ], after="Anchor")
    assert [row["file"] for row in book["chapters"]] == [
        "Anchor", "Chapter One", "Chapter Two",
    ]
    assert read_chapter(world, "Book", "Chapter Two")["markdown"] == "Second."

    with pytest.raises(ManuscriptError, match="already exists"):
        create_chapters(world, "Book", [
            {"title": "New", "markdown": "Would be new."},
            {"title": "chapter one", "markdown": "Duplicate."},
        ])
    assert not (Path(world) / "codex/novels/Book/New.md").exists()


def test_save_records_history_reports_versions_and_refuses_stale_saves(tmp_path):
    world = str(_world(tmp_path))
    create_book(world, "Book")
    create_chapter(world, "Book", "One")

    first = save_chapter(world, "Book", "One", "First words here.")
    assert first["changed"] is True and first["words"] == 3
    same = save_chapter(world, "Book", "One", "First words here.")
    assert same["changed"] is False and same["version"] == first["version"]

    second = save_chapter(world, "Book", "One", "Second draft.",
                          base_version=first["version"])
    assert second["changed"] is True
    with pytest.raises(ManuscriptConflict) as conflict:
        save_chapter(world, "Book", "One", "Lost words", base_version=first["version"])
    assert conflict.value.current["markdown"] == "Second draft."
    assert conflict.value.current["version"] == second["version"]
    assert (Path(world) / "codex/novels/Book/One.md").read_text(
        encoding="utf-8") == "Second draft."

    chapter = read_chapter(world, "Book", "One")
    assert chapter["markdown"] == "Second draft."
    assert chapter["version"] == second["version"]
    assert [row["bytes"] for row in chapter["history"]] == [17, 0]
    earlier = read_history(world, "Book", "One", chapter["history"][0]["stamp"])
    assert earlier["markdown"] == "First words here."
    with pytest.raises(ManuscriptError):
        read_history(world, "Book", "One", "../One")
    with pytest.raises(ManuscriptError):
        # Against the constant, not a copy of it: this asserts that the
        # ceiling is enforced, and the ceiling has moved before.
        save_chapter(world, "Book", "One", "x" * (MAX_CHAPTER_BYTES + 1))
    with pytest.raises(ManuscriptError):
        save_chapter(world, "Book", "One", None)


def test_two_saves_in_one_millisecond_keep_separate_history_copies(tmp_path, monkeypatch):
    world = str(_world(tmp_path))
    create_book(world, "Book")
    create_chapter(world, "Book", "One")
    monkeypatch.setattr(manuscript_storage, "time", _FrozenClock(1757692800.400))

    first = save_chapter(world, "Book", "One", "First words here.")
    save_chapter(world, "Book", "One", "Second draft.", base_version=first["version"])

    history = read_chapter(world, "Book", "One")["history"]
    assert len({row["stamp"] for row in history}) == 2
    assert [row["bytes"] for row in history] == [17, 0]
    assert read_history(world, "Book", "One", history[0]["stamp"])[
        "markdown"] == "First words here."
    assert read_history(world, "Book", "One", history[1]["stamp"])["markdown"] == ""


def test_history_stays_newest_first_across_a_second_boundary(tmp_path, monkeypatch):
    """A save in the last half-millisecond of a second is still the newest copy."""
    world = str(_world(tmp_path))
    create_book(world, "Book")
    create_chapter(world, "Book", "One")
    clock = _FrozenClock(1757692800.400)
    monkeypatch.setattr(manuscript_storage, "time", clock)

    first = save_chapter(world, "Book", "One", "First words here.")
    clock.now = 1757692800.9996
    save_chapter(world, "Book", "One", "Second draft.", base_version=first["version"])

    history = read_chapter(world, "Book", "One")["history"]
    assert [row["bytes"] for row in history] == [17, 0]
    assert read_history(world, "Book", "One", history[0]["stamp"])[
        "markdown"] == "First words here."


def test_stamps_never_move_backwards_within_a_second(monkeypatch):
    stamps = []
    for fraction in (0.0, 0.1, 0.4, 0.999, 0.9994, 0.9996, 0.99999, 1.0002, 1.5):
        monkeypatch.setattr(manuscript_storage, "time",
                            _FrozenClock(1757692800.0 + fraction))
        stamps.append(manuscript_storage._stamp())
    assert stamps == sorted(stamps)
    # The second and the millisecond agree: .9996 rolls both, never just one.
    assert stamps[4].endswith("00.999") and stamps[5].endswith("01.000")


def test_history_is_bounded_per_chapter(tmp_path):
    world = str(_world(tmp_path))
    create_book(world, "Book")
    create_chapter(world, "Book", "One")
    for index in range(HISTORY_KEEP + 5):
        save_chapter(world, "Book", "One", f"draft {index}")
    history = Path(world) / "codex/novels/Book/.history/One"
    assert len(list(history.glob("*.md"))) == HISTORY_KEEP


def test_deletes_move_into_trash_and_never_remove_text(tmp_path):
    world = str(_world(tmp_path))
    create_book(world, "Book")
    create_chapter(world, "Book", "One")
    save_chapter(world, "Book", "One", "Keep me.")
    save_chapter(world, "Book", "One", "Keep me too.")
    book = delete_chapter(world, "Book", "One")
    assert book["chapters"] == []
    trash = Path(world) / book["trash"]
    assert (trash / "One.md").read_text(encoding="utf-8") == "Keep me too."
    assert len(list((trash / ".history").glob("*.md"))) == 2

    create_chapter(world, "Book", "Two", markdown="Two.")
    result = delete_book(world, "Book")
    assert list_manuscript(world)["books"] == []
    assert (Path(world) / result["trash"] / "Two.md").read_text(
        encoding="utf-8") == "Two."
    with pytest.raises(ManuscriptNotFound):
        delete_book(world, "Book")


def test_chapter_cards_duplicate_search_and_restore_without_touching_prose(tmp_path):
    world = str(_world(tmp_path))
    create_book(world, "Book")
    create_chapter(world, "Book", "Arrival", markdown="Mara crossed the salt gate. Mara waited.")
    book = set_chapter_details(world, "Book", "Arrival", {
        "synopsis": "  Mara enters the drowned city.\r\nThe bargain fails.  ",
        "pov": "  Mara   Venn ", "setting": " Salt Gate ",
        "notes": "Check the old treaty.",
        "labels": ["Act I", "Reveal", "act i", ""],
    })
    card = book["chapters"][0]
    assert card["synopsis"] == "Mara enters the drowned city.\nThe bargain fails."
    assert card["pov"] == "Mara Venn" and card["setting"] == "Salt Gate"
    assert card["labels"] == ["Act I", "Reveal"]
    assert read_chapter(world, "Book", "Arrival")["notes"] == "Check the old treaty."

    copied = duplicate_chapter(world, "Book", "Arrival", "Arrival alternate")
    duplicate = copied["chapters"][1]
    assert duplicate["synopsis"] == card["synopsis"] and duplicate["labels"] == card["labels"]
    assert read_chapter(world, "Book", "Arrival alternate")["markdown"].startswith("Mara crossed")

    found = search_book(world, "Book", "Mara")
    assert found["matches"] == 8
    assert [row["file"] for row in found["chapters"]] == ["Arrival", "Arrival alternate"]
    assert found["chapters"][0]["in_prose"] is True

    deleted = delete_chapter(world, "Book", "Arrival")
    listing = list_manuscript(world)
    assert listing["trash"][0]["kind"] == "chapter"
    assert listing["trash"][0]["can_restore"] is True
    restored = restore_trash(world, listing["trash"][0]["id"])
    assert restored["restored"] == {"kind": "chapter", "book": "Book", "chapter": "Arrival"}
    assert read_chapter(world, "Book", "Arrival")["markdown"] == "Mara crossed the salt gate. Mara waited."
    assert [row["file"] for row in list_manuscript(world)["books"][0]["chapters"]] == [
        "Arrival", "Arrival alternate"]

    trashed_book = delete_book(world, "Book")
    item = Path(trashed_book["trash"]).name
    assert list_manuscript(world)["trash"][0]["kind"] == "book"
    restore_trash(world, item)
    assert list_manuscript(world)["books"][0]["id"] == "Book"


def test_the_trash_can_be_emptied_one_item_at_a_time_or_all_at_once(tmp_path):
    """Nothing empties this bin on its own, so the author needs a way to.

    Deleting a chapter only moves it, which is what makes deletion safe; it
    also means a world keeps every draft ever binned until somebody says
    otherwise, and there was no way to say it.
    """
    world = str(_world(tmp_path))
    create_book(world, "Book")
    for title in ("One", "Two", "Three"):
        create_chapter(world, "Book", title)
        delete_chapter(world, "Book", title)
    trash = list_manuscript(world)["trash"]
    assert len(trash) == 3

    assert purge_trash(world, trash[0]["id"]) == {"emptied": 1}
    remaining = list_manuscript(world)["trash"]
    assert len(remaining) == 2 and trash[0]["id"] not in {row["id"] for row in remaining}

    assert purge_trash(world) == {"emptied": 2}
    assert list_manuscript(world)["trash"] == []
    # An empty bin is not an error, and the books are untouched.
    assert purge_trash(world) == {"emptied": 0}
    assert [row["id"] for row in list_manuscript(world)["books"]] == ["Book"]


def test_emptying_the_trash_refuses_a_path_that_leaves_it(tmp_path):
    world = str(_world(tmp_path))
    create_book(world, "Book")
    create_chapter(world, "Book", "One")
    for item in ("../Book", "..", "a/b", "Book\\..", ""):
        with pytest.raises((ManuscriptError, ManuscriptNotFound)):
            purge_trash(world, item or "  ")
    assert read_chapter(world, "Book", "One")["markdown"] == ""


def test_hand_placed_chapter_files_are_adopted_and_missing_rows_dropped(tmp_path):
    world = str(_world(tmp_path))
    create_book(world, "Book")
    create_chapter(world, "Book", "One")
    folder = Path(world) / "codex/novels/Book"
    (folder / "Obsidian note.md").write_text("Written elsewhere.", encoding="utf-8")
    (folder / "One.md").unlink()
    listing = list_manuscript(world)
    assert [row["file"] for row in listing["books"][0]["chapters"]] == ["Obsidian note"]
    assert listing["books"][0]["words"] == 2


def test_chapters_export_with_the_vault_but_history_and_trash_do_not(tmp_path):
    world = str(_world(tmp_path))
    create_book(world, "Book")
    create_chapter(world, "Book", "One", markdown="First.")
    save_chapter(world, "Book", "One", "Second.")
    create_chapter(world, "Book", "Gone")
    delete_chapter(world, "Book", "Gone")
    bundle = export_writing_bundle(world, "scrivener")
    with zipfile.ZipFile(bundle) as archive:
        names = archive.namelist()
    pages = [name for name in names if name.startswith("pages/")]
    assert any(name.endswith("Compendium-novels-Book-One.md") for name in pages)
    assert not any(".history" in name or ".trash" in name for name in pages)
    assert classify_path("codex/novels/Book/One.md") == "authored"
    assert classify_path("codex/novels/Book/.history/One/x.md") == "authored"


def test_manuscript_commands_leave_every_world_file_untouched(tmp_path):
    world = _world(tmp_path)
    before = _hashes(world)
    commands = [
        {"action": "create_book", "title": "Book"},
        {"action": "create_chapter", "book": "Book", "title": "One"},
        {"action": "save_chapter", "book": "Book", "chapter": "One",
         "markdown": "Words."},
        {"action": "rename_chapter", "book": "Book", "chapter": "One",
         "title": "First"},
        {"action": "create_chapter", "book": "Book", "title": "Two"},
        {"action": "reorder", "book": "Book", "order": ["Two", "First"]},
        {"action": "set_status", "book": "Book", "chapter": "Two",
         "status": "outline"},
        {"action": "set_target", "book": "Book", "chapter": "Two",
         "target_words": 900},
        {"action": "delete_chapter", "book": "Book", "chapter": "Two"},
        {"action": "rename_book", "book": "Book", "title": "Novel"},
        {"action": "delete_book", "book": "Novel"},
    ]
    for command in commands:
        result = update_manuscript(str(world), command)
        assert "manuscript" in result
    with pytest.raises(ManuscriptError):
        update_manuscript(str(world), {"action": "explode"})
    assert _hashes(world) == before
    assert (world / "codex/_generated/Overview.md").read_text(
        encoding="utf-8") == "# Overview\n"


# --------------------------------------------------------------------------
# Routes
# --------------------------------------------------------------------------

def _patch(root: Path, body: dict):
    return dispatch_world_mutation_route(
        "PATCH", f"/api/worlds/{WORLD_ID}/manuscript", body=body,
        worlds_root=str(root))


def _get(root: Path, suffix: str, **query):
    return dispatch_world_read_route(
        f"/api/worlds/{WORLD_ID}/{suffix}",
        query={key: [value] for key, value in query.items()},
        worlds_root=str(root))


def _post(root: Path, suffix: str, body: dict):
    return dispatch_world_action_route(
        f"/api/worlds/{WORLD_ID}/{suffix}", body=body,
        worlds_root=str(root))


def test_writing_import_previews_the_plan_without_writing_anything(tmp_path):
    # An import used to be blind: the author picked a file and found out what
    # CartoVox had made of it afterwards. Asking first is what makes a wrong
    # split a cancelled dialog instead of a book to unpick.
    root = _world(tmp_path).parent
    prose = "She waited by the water for a long time and said nothing.\n"
    text = "\n".join(f"Chapter {number}\n\n{prose}" for number in range(1, 5))
    body = {
        "source": "scrivener", "filename": "Salt Roads.txt",
        "data_url": "data:text/plain;base64,"
                    + base64.b64encode(text.encode()).decode(),
        "preview": True, "create_book": True, "book_title": "Salt Roads",
    }
    response = _post(root, "writing/import", body)
    plan = response.body["preview"]
    assert plan["chapter_count"] == 4
    assert [row["title"] for row in plan["chapters"]] == [
        "Chapter 1", "Chapter 2", "Chapter 3", "Chapter 4"]
    assert plan["word_count"] == sum(row["words"] for row in plan["chapters"])
    # Nothing was created, and nothing was kept.
    assert list_manuscript(str(tmp_path / WORLD_ID))["books"] == []
    assert not (tmp_path / WORLD_ID / "writing_imports").exists()

    # The same body without the preview flag does the work.
    del body["preview"]
    created = _post(root, "writing/import", body)
    assert created.status == 201
    assert len(created.body["chapters"]) == 4


def test_routes_read_mutate_and_answer_conflicts_with_the_current_text(tmp_path):
    _world(tmp_path)
    empty = _get(tmp_path, "manuscript")
    assert empty.status == 200 and empty.body["books"] == []

    created = _patch(tmp_path, {"action": "create_book", "title": "Book"})
    assert created.status == 200
    assert created.body["book"]["id"] == "Book"
    assert created.body["manuscript"]["books"][0]["id"] == "Book"
    _patch(tmp_path, {"action": "create_chapter", "book": "Book", "title": "One"})
    saved = _patch(tmp_path, {"action": "save_chapter", "book": "Book",
                              "chapter": "One", "markdown": "Hello road."})
    assert saved.status == 200 and saved.body["saved"]["words"] == 2
    version = saved.body["saved"]["version"]

    chapter = _get(tmp_path, "manuscript/chapter", book="Book", chapter="One")
    assert chapter.status == 200
    assert chapter.body["markdown"] == "Hello road."
    assert chapter.body["version"] == version

    planned = _patch(tmp_path, {"action": "set_details", "book": "Book", "chapter": "One",
                                "details": {"pov": "Mara", "synopsis": "A hard road"}})
    assert planned.status == 200 and planned.body["book"]["chapters"][0]["pov"] == "Mara"
    searched = _get(tmp_path, "manuscript/search", book="Book", q="road")
    assert searched.status == 200 and searched.body["matches"] == 2

    stale = _patch(tmp_path, {"action": "save_chapter", "book": "Book",
                              "chapter": "One", "markdown": "Mine",
                              "base_version": "0000000000000000"})
    assert stale.status == 409
    assert stale.body["conflict"]["markdown"] == "Hello road."
    assert stale.body["conflict"]["version"] == version

    history = _get(tmp_path, "manuscript/history", book="Book", chapter="One",
                   stamp=chapter.body["history"][0]["stamp"])
    assert history.status == 200 and history.body["markdown"] == ""

    missing = _get(tmp_path, "manuscript/chapter", book="Book", chapter="Nine")
    assert missing.status == 404 and missing.body == {"error": "Chapter not found"}


def test_writing_import_can_add_an_editable_chapter_to_a_book(tmp_path):
    _world(tmp_path)
    _patch(tmp_path, {"action": "create_book", "title": "Book"})
    raw = b"# Imported opening\n\nMara crossed the salt gate.\n"
    data_url = "data:text/markdown;base64," + base64.b64encode(raw).decode("ascii")
    imported = _post(tmp_path, "writing/import", {
        "source": "scrivener", "filename": "Opening.md",
        "data_url": data_url, "book": "Book", "chapter_title": "Opening",
    })
    assert imported.status == 201
    assert imported.body["chapters"][0]["file"] == "Opening"
    assert read_chapter(str(tmp_path / WORLD_ID), "Book", "Opening")["markdown"].startswith(
        "# Imported opening")
    assert (tmp_path / WORLD_ID / imported.body["imported"]["original_file"]).read_bytes() == raw

    duplicate = _post(tmp_path, "writing/import", {
        "source": "scrivener", "filename": "Opening.md",
        "data_url": data_url, "book": "Book", "chapter_title": "Opening",
    })
    assert duplicate.status == 201
    assert duplicate.body["chapters"][0]["file"] == "Opening 2"

    multi_raw = b"# The Crossing\n\nFirst chapter.\n\n# The Return\n\nSecond chapter.\n"
    multi_url = "data:text/markdown;base64," + base64.b64encode(multi_raw).decode("ascii")
    multi = _post(tmp_path, "writing/import", {
        "source": "scrivener", "filename": "Novel.md",
        "data_url": multi_url, "book": "Book",
    })
    assert multi.status == 201
    assert [row["file"] for row in multi.body["chapters"]] == [
        "The Crossing", "The Return",
    ]
    assert read_chapter(str(tmp_path / WORLD_ID), "Book", "The Return")["markdown"] == "Second chapter.\n"
    bad = _patch(tmp_path, {"action": "create_book", "title": "_template"})
    assert bad.status == 400 and "underscore" in bad.body["error"]
    unknown = _patch(tmp_path, {"action": "nope"})
    assert unknown.status == 400
    absent = _patch(tmp_path, {"action": "delete_book", "book": "Missing"})
    assert absent.status == 404


def test_writing_import_creates_a_book_when_the_manuscript_is_empty(tmp_path):
    _world(tmp_path)
    raw = b"# Crossing\n\nFirst.\n\n# Return\n\nSecond.\n"
    data_url = "data:text/markdown;base64," + base64.b64encode(raw).decode("ascii")
    imported = _post(tmp_path, "writing/import", {
        "source": "scrivener", "filename": "Salt Roads.md",
        "data_url": data_url, "create_book": True, "book_title": "Salt Roads",
    })
    assert imported.status == 201
    assert imported.body["book"] == "Salt Roads"
    assert [row["file"] for row in imported.body["chapters"]] == [
        "Crossing", "Return",
    ]
    assert read_chapter(str(tmp_path / WORLD_ID), "Salt Roads", "Return")["markdown"] == "Second.\n"


def test_manuscript_routes_are_governed_as_world_manuscript_writes():
    rows = {row["id"]: row for row in endpoint_contracts()}
    listing = rows["GET /api/worlds/{world_id}/manuscript"]
    chapter = rows["GET /api/worlds/{world_id}/manuscript/chapter"]
    history = rows["GET /api/worlds/{world_id}/manuscript/history"]
    search = rows["GET /api/worlds/{world_id}/manuscript/search"]
    mutation = rows["PATCH /api/worlds/{world_id}/manuscript"]
    for row in (listing, chapter, history, search, mutation):
        assert row["owner"]["service"] == "world.manuscript"
    assert listing["side_effect"] == "read-only"
    assert chapter["side_effect"] == "read-only"
    assert mutation["side_effect"] == "local-project-mutation"


def test_manuscript_json_is_readable_and_versioned(tmp_path):
    world = str(_world(tmp_path))
    create_book(world, "Book")
    create_chapter(world, "Book", "One")
    manifest = json.loads((Path(world) / "codex/novels/Book/manuscript.json")
                          .read_text(encoding="utf-8"))
    assert manifest["schema_version"] == 3
    assert manifest["title"] == "Book"
    assert manifest["chapters"][0] == {
        "file": "One", "uid": manifest["chapters"][0]["uid"], "title": "One", "status": "draft", "target_words": 0,
        "synopsis": "", "pov": "", "setting": "", "notes": "", "labels": [], "part": "", "colour": "",
        "heading_image": "", "part_image": "",
        "updated_at": manifest["chapters"][0]["updated_at"],
        "scenes": [],
        "snapshots": {},
        "annotations": [],
    }
    assert os.path.isfile(os.path.join(world, "codex", "novels", "Book", "One.md"))


def test_link_targets_cover_generated_author_and_manuscript_pages_only(tmp_path):
    world = _world(tmp_path)
    (world / "world.json").write_text('{"name": "Brithiath"}', encoding="utf-8")
    generated = world / "codex" / "_generated"
    (generated / "cities").mkdir()
    (generated / "cities" / "Baraziath.md").write_text("# Baraziath\n", encoding="utf-8")
    (generated / "lands").mkdir()
    (generated / "lands" / "Mithiath (phys_0035).md").write_text("# Mithiath\n", encoding="utf-8")
    (generated / "divisions").mkdir()
    (generated / "divisions" / "Vel March.md").write_text("# Vel March\n", encoding="utf-8")
    (generated / "novels" / "_template").mkdir(parents=True)
    (generated / "novels" / "_template" / "Beat_Sheet.md").write_text("x", encoding="utf-8")
    (world / "codex" / "My notes").mkdir()
    (world / "codex" / "My notes" / "Ideas.md").write_text("x", encoding="utf-8")
    create_book(str(world), "Book")
    create_chapter(str(world), "Book", "One")
    save_chapter(str(world), "Book", "One", "First.")
    save_chapter(str(world), "Book", "One", "Second.")
    create_chapter(str(world), "Book", "Gone")
    delete_chapter(str(world), "Book", "Gone")

    listing = list_link_targets(str(world))
    assert listing["truncated"] is False
    rows = {row["title"]: row for row in listing["targets"]}
    assert set(rows) == {"Overview", "Baraziath", "Mithiath (phys_0035)", "Vel March", "Ideas", "One"}
    assert rows["Baraziath"] == {
        "title": "Baraziath", "path": "codex/_generated/cities/Baraziath.md",
        "kind": "cities", "label": "City"}
    assert rows["Mithiath (phys_0035)"]["label"] == "Natural region"
    # One page is one division, so it is labelled in the singular.
    assert rows["Vel March"]["label"] == "Division"
    assert rows["One"] == {"title": "One", "path": "codex/novels/Book/One.md",
                           "kind": "novels", "label": "Chapter"}
    assert rows["Ideas"]["label"] == "My Notes"
    assert rows["Overview"] == {
        "title": "Overview", "display_title": "Brithiath", "kind": "world", "label": "World",
        "path": "codex/_generated/Overview.md",
    }

    response = _get(tmp_path, "manuscript/links")
    assert response.status == 200
    assert [row["title"] for row in response.body["targets"]] == sorted(
        rows, key=str.casefold)


def test_vault_pages_with_spaces_are_served_from_an_encoded_file_route(tmp_path):
    world = _world(tmp_path)
    lands = world / "codex" / "_generated" / "lands"
    lands.mkdir()
    (lands / "Mithiath (phys_0035).md").write_text("# Mithiath\n", encoding="utf-8")
    served = dispatch_world_read_route(
        f"/api/worlds/{WORLD_ID}/file/codex/_generated/lands/Mithiath%20(phys_0035).md",
        query={}, worlds_root=str(tmp_path))
    assert getattr(served, "path", None) == str(lands / "Mithiath (phys_0035).md")
    outside = dispatch_world_read_route(
        f"/api/worlds/{WORLD_ID}/file/..%2F..%2Fsecret.md",
        query={}, worlds_root=str(tmp_path))
    assert outside.status == 400 and outside.body == error_body(Text("Invalid path"))


# --------------------------------------------------------------------------
# Phase 3: typesetting, figures, continuity, ordered exports
# --------------------------------------------------------------------------

def test_book_style_is_bounded_saved_and_reported(tmp_path):
    world = str(_world(tmp_path))
    book = create_book(world, "Book")
    assert book["style"]["font"] == "georgia" and book["style"]["chapter_numbers"] is True
    # A4 as the atlas prints, unless the page asks for the reader's Letter.
    assert book["style"]["page_size"] == "a4"
    assert create_book(world, "Letter book", "letter")["style"]["page_size"] == "letter"
    assert create_book(world, "Odd book", "tabloid")["style"]["page_size"] == "a4"
    book = set_book_style(world, "Book", {
        "author": "  A.   Writer ", "font": "Palatino", "font_size": "19", "header": "chapter",
        "footer": "page-title", "page_size": "trade", "paragraphs": "spaced", "chapter_numbers": False,
    })
    assert book["style"]["author"] == "A. Writer"
    assert book["style"]["font"] == "palatino" and book["style"]["font_size"] == 19
    assert book["style"]["page_size"] == "trade" and book["style"]["chapter_numbers"] is False
    for bad in ({"font": "comic"}, {"font_size": 40}, {"font_size": "big"}, {"page_size": "tabloid"}):
        with pytest.raises(ManuscriptError):
            set_book_style(world, "Book", bad)
    assert normalise_style({"line_height": "9"} if False else {}, base={"font": "nope"})["font"] == "georgia"
    manifest = json.loads((Path(world) / "codex/novels/Book/manuscript.json").read_text(encoding="utf-8"))
    assert manifest["style"]["author"] == "A. Writer"
    response = _patch(tmp_path, {"action": "set_style", "book": "Book", "style": {"measure": "wide"}})
    assert response.status == 200 and response.body["book"]["style"]["measure"] == "wide"
    assert response.body["book"]["style"]["author"] == "A. Writer"


def test_figures_list_only_sheets_plates_and_city_plans(tmp_path):
    world = _world(tmp_path)
    (world / "01_relief.png").write_bytes(b"png")
    (world / "notes.png").write_bytes(b"png")
    (world / "plates").mkdir()
    (world / "plates" / "00-world.png").write_bytes(b"png")
    (world / "plates" / ".hidden.png").write_bytes(b"png")
    (world / "city_plans").mkdir()
    (world / "city_plans" / "C1-zhargundbar.png").write_bytes(b"png")
    (world / "city_plans" / "S5-iskawic-s-crossing.png").write_bytes(b"png")
    (world / "city_plans" / "city_plans.json").write_text(json.dumps({"plans": [
        {"file": "S5-iskawic-s-crossing.webp", "name": "Iskawic's Crossing"}]}), encoding="utf-8")
    rows = list_figures(str(world))["figures"]
    # A map by the map library's title, a plan by its town; a file's own
    # words only where nothing names it.
    assert [(row["path"], row["label"], row["kind"]) for row in rows] == [
        ("01_relief.png", "Physical relief", "map"),
        ("plates/00-world.png", "00 world", "plate"),
        ("city_plans/C1-zhargundbar.png", "C1 zhargundbar", "city plan"),
        ("city_plans/S5-iskawic-s-crossing.png", "Iskawic's Crossing", "city plan"),
    ]
    served = _get(tmp_path, "manuscript/figures")
    assert served.status == 200 and len(served.body["figures"]) == 4


def test_continuity_checks_explicit_references_and_reports_target_progress(tmp_path):
    world = _world(tmp_path)
    (world / "codex" / "_generated" / "cities").mkdir()
    (world / "codex" / "_generated" / "cities" / "Baraziath.md").write_text("# Baraziath\n", encoding="utf-8")
    (world / "name_registry.json").write_text(json.dumps({"records": [{"canonical": "Orelan"}]}), encoding="utf-8")
    (world / "world_lore.json").write_text(json.dumps({"realms": [{"name": "Beorrik", "capital": "Havdal"}]}), encoding="utf-8")
    (world / "01_relief.png").write_bytes(b"png")
    create_book(str(world), "Book")
    create_chapter(str(world), "Book", "One")
    save_chapter(str(world), "Book", "One",
                 "Kaelen rode from [[Baraziath]] to [[Nowhere]] with Orelan's blessing. **Havdal** waited.\n\n"
                 "Kaelen slept. The Nameless One laughed. ![[01_relief.png|The land]] ![[secret/x.png]]")
    set_chapter_target(str(world), "Book", "One", 5000)
    create_chapter(str(world), "Book", "Two", markdown="Nothing here but Beorrik.")
    report = continuity_report(str(world), "Book")
    assert report["totals"] == {"unresolved_links": 2, "below_target": 1, "scene_issues": 0,
                                "low_confidence": 0, "settled": 0, "accepted": 0}
    one = report["chapters"][0]
    assert one["unresolved_links"] == [
        {"target": "Nowhere", "kind": "link", "suggestions": []},
        {"target": "secret/x.png", "kind": "figure"}]
    assert "unknown_names" not in one
    # A name the world does not know is not a finding; only a near miss of
    # one it does know is (tests/test_prose_continuity.py).
    assert not [issue for issue in one["scene_issues"] if issue["kind"] == "spelling"]
    assert one["below_target"] is True and one["words"] < 5000
    two = report["chapters"][1]
    assert two["unresolved_links"] == [] and two["below_target"] is False
    served = _get(tmp_path, "manuscript/continuity", book="Book")
    assert served.status == 200 and served.body["book"] == "Book"
    assert _get(tmp_path, "manuscript/continuity", book="Missing").status == 404


def test_book_exports_in_chapter_order_with_headers_and_page_numbers(tmp_path):
    world = _world(tmp_path)
    create_book(str(world), "Book")
    create_chapter(str(world), "Book", "Second", markdown="Later *words* here.")
    create_chapter(str(world), "Book", "First", markdown="# Dawn\n\nIt **began** at [[Havdal]].\n\nMore.")
    reorder_chapters(str(world), "Book", ["First", "Second"])
    set_book_style(str(world), "Book", {"author": "A. Writer", "subtitle": "A tale", "page_size": "a4",
                                        "page_margin": "wide", "paragraphs": "both",
                                        "header": "author-title", "footer": "page-title"})
    with pytest.raises(ManuscriptError):
        export_book(str(world), "Book", "pdf")

    docx = export_book(str(world), "Book", "docx")
    assert docx["download_name"] == "Book.docx" and docx["chapters"] == 2
    with zipfile.ZipFile(docx["path"]) as archive:
        document = archive.read("word/document.xml").decode("utf-8")
        header = archive.read("word/header1.xml").decode("utf-8")
        footer = archive.read("word/footer1.xml").decode("utf-8")
        assert "word/styles.xml" in archive.namelist()
    assert document.index("Chapter 1: First") < document.index("Chapter 2: Second")
    assert "<w:b/>" in document and "<w:i/>" in document
    assert "at Havdal." in document and "[[" not in document
    assert 'w:w="11906"' in document and "headerReference" in document and "footerReference" in document
    assert 'w:left="1440"' in document and 'w:firstLine="480"' in document and 'w:after="240"' in document
    assert "A. Writer · Book" in header
    assert "PAGE" in footer and "Book · " in footer

    markdown = export_book(str(world), "Book", "markdown")
    text = Path(markdown["path"]).read_text(encoding="utf-8")
    assert text.startswith("# Book\n*A tale*\nby A. Writer\n")
    assert text.index("## Chapter 1: First") < text.index("## Chapter 2: Second")
    assert "### Dawn" in text and "at Havdal." in text

    scrivener = export_book(str(world), "Book", "scrivener")
    with zipfile.ZipFile(scrivener["path"]) as archive:
        names = archive.namelist()
    assert names[:2] == ["chapters/001-First.md", "chapters/002-Second.md"]
    assert "Book.rtf" in names and "Book Binder.opml" in names
    assert classify_path("renders/manuscript/Book.docx") == "exports"

    served = _get(tmp_path, "manuscript/export", book="Book", format="docx")
    assert getattr(served, "download_name", None) == "Book.docx"
    empty = create_book(str(world), "Empty")
    assert _get(tmp_path, "manuscript/export", book=empty["id"], format="docx").status == 400


def test_manuscript_import_has_one_editable_copy_and_keeps_existing_author_pages(tmp_path):
    world = _world(tmp_path)
    author_dir = world / "codex" / "Author imports"
    author_dir.mkdir()
    existing = author_dir / "Existing.md"
    existing.write_text("Keep this earlier author page.\n", encoding="utf-8")
    raw = b"CHAPTER ONE\n\nNever Again\n\nKeep this exact prose.\n"
    imported = _post(tmp_path, "writing/import", {
        "source": "scrivener", "filename": "Imported.md", "create_book": True,
        "data_url": "data:text/markdown;base64," + base64.b64encode(raw).decode(),
    })
    assert imported.status == 201
    assert imported.body["imported"]["codex_page"] is None
    assert (world / imported.body["imported"]["original_file"]).read_bytes() == raw
    assert list(author_dir.iterdir()) == [existing]
    assert existing.read_text() == "Keep this earlier author page.\n"
    chapter = read_chapter(str(world), "Imported", "Chapter One")
    assert chapter["markdown"] == "Never Again\n\nKeep this exact prose.\n"
    from world.writing_interchange import _collect_pages
    pages = _collect_pages(str(world))
    assert sum("Keep this exact prose." in page["markdown"] for page in pages) == 1


def test_word_export_respects_fonts_spacing_and_current_chapter_headers(tmp_path):
    from xml.etree import ElementTree as ET
    world = _world(tmp_path)
    create_book(str(world), "Book")
    create_chapter(str(world), "Book", "Arrival", markdown="First.\n")
    create_chapter(str(world), "Book", "Return", markdown="Second.\n")
    set_book_style(str(world), "Book", {
        "font": "palatino", "heading_font": "serif", "font_size": 20,
        "line_height": "2", "header": "chapter", "page_margin": "narrow",
    })
    exported = export_book(str(world), "Book", "docx")
    ns = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
    w = "{" + ns["w"] + "}"
    with zipfile.ZipFile(exported["path"]) as archive:
        styles = ET.fromstring(archive.read("word/styles.xml"))
        header = ET.fromstring(archive.read("word/header1.xml"))
    defaults = styles.find("w:docDefaults", ns)
    assert defaults.find(".//w:rFonts", ns).get(w + "ascii") == "Palatino Linotype"
    assert defaults.find(".//w:sz", ns).get(w + "val") == "30"
    assert defaults.find(".//w:spacing", ns).get(w + "line") == "480"
    heading = styles.find("w:style[@w:styleId='Heading1']", ns)
    assert heading.find(".//w:rFonts", ns).get(w + "ascii") == "Palatino Linotype"
    field = header.find(".//w:fldSimple", ns)
    assert 'STYLEREF "Heading 1"' in field.get(w + "instr")
    assert "Chapter 1: Arrival" in "".join(header.itertext())


def test_continuity_detects_missing_map_files_without_guessing_character_names(tmp_path):
    world = _world(tmp_path)
    create_book(str(world), "Book")
    create_chapter(str(world), "Book", "One", markdown=(
        "Winter came early. Winter settled. Mara waited. Mara sang.\n\n![[02_biomes.png]]"))
    report = continuity_report(str(world), "Book")
    assert report["totals"] == {"unresolved_links": 1, "below_target": 0, "scene_issues": 0,
                                "low_confidence": 0, "settled": 0, "accepted": 0}
    assert report["chapters"][0]["unresolved_links"] == [{"target": "02_biomes.png", "kind": "figure"}]


def test_unreadable_chapter_fails_export_without_writing_an_incomplete_book(tmp_path, monkeypatch):
    from world import manuscript
    world = _world(tmp_path)
    create_book(str(world), "Book")
    create_chapter(str(world), "Book", "One", markdown="Do not omit me.\n")
    original_read = manuscript.storage._read_text

    def failed_read(path):
        if str(path).endswith('/One.md'):
            raise OSError('Unreadable chapter')
        return original_read(path)

    monkeypatch.setattr(manuscript.storage, '_read_text', failed_read)
    with pytest.raises(OSError, match='Unreadable chapter'):
        export_book(str(world), 'Book', 'markdown')
    assert not (world / 'renders/manuscript/Book.md').exists()


# --------------------------------------------------------------------------
# Insights: whole-book text and the report bundle
# --------------------------------------------------------------------------

def test_book_text_lists_every_chapter_with_its_version(tmp_path):
    from world.manuscript import list_book_text
    world = str(_world(tmp_path))
    create_book(world, "Book")
    create_chapter(world, "Book", "One", markdown="First words.\n")
    create_chapter(world, "Book", "Two", markdown="")
    listing = list_book_text(world, "Book")
    assert [row["file"] for row in listing["chapters"]] == ["One", "Two"]
    assert listing["chapters"][0]["markdown"] == "First words.\n"
    assert listing["chapters"][0]["version"] == read_chapter(world, "Book", "One")["version"]
    assert listing["chapters"][1]["markdown"] == ""
    with pytest.raises(ManuscriptNotFound):
        list_book_text(world, "Nope")
    response = _get(tmp_path, "manuscript/text", book="Book")
    assert response.status == 200 and response.body["title"] == "Book"
    assert [row["file"] for row in response.body["chapters"]] == ["One", "Two"]


def test_a_missing_chapter_file_is_skipped_and_named_not_fatal(tmp_path):
    """One lost chapter file leaves Insights, dossier appearances and rename
    reviews reading the rest of the book; Insights names what it skipped."""
    from world.manuscript import impact, list_book_text
    from world.manuscript.appearances import appearances, books_text
    world = str(_world(tmp_path))
    create_book(world, "Book")
    create_chapter(world, "Book", "One", markdown="Mara reached Aldmoor.\n")
    create_chapter(world, "Book", "Two", markdown="Mara slept in Aldmoor.\n")
    os.remove(os.path.join(world, "codex", "novels", "Book", "Two.md"))
    listing = list_book_text(world, "Book")
    assert [row["file"] for row in listing["chapters"]] == ["One"]
    assert listing["skipped"] == [{"file": "Two", "title": "Two"}]
    assert [row["file"] for row in books_text(world)[0]["chapters"]] == ["One"]
    assert appearances(world, "city:aldmoor", "Aldmoor")["mentions"] == 1
    assert impact.review(world)["found"] == []


def test_report_bundle_is_written_beside_exports_and_nothing_else_moves(tmp_path):
    from world.manuscript import update_manuscript
    world = _world(tmp_path)
    create_book(str(world), "Book")
    create_chapter(str(world), "Book", "One", markdown="Some prose.\n")
    before = _hashes(world)
    result = update_manuscript(str(world), {
        "action": "save_report", "book": "Book",
        "report": {"scope": "book", "data": {"overview": {"words": 2}},
                   "files": {"02 sentence length.csv": "Tier,Count\n<5 (1-4),1\n",
                             "report.md": "# Book\n"}},
    })
    report = result["report"]
    assert report["path"].startswith("renders/manuscript/Book/insights-book-")
    folder = world / report["path"]
    assert sorted(path.name for path in folder.iterdir()) == ["02 sentence length.csv", "report.json", "report.md"]
    assert json.loads((folder / "report.json").read_text(encoding="utf-8")) == {"overview": {"words": 2}}
    after = _hashes(world)
    changed = {key for key in set(before) | set(after) if before.get(key) != after.get(key)}
    assert all(key.startswith("renders/manuscript/") for key in changed), changed
    for bad in ({"scope": "book", "files": {"../evil.csv": "x"}},
                {"scope": "book", "files": {"report.exe": "x"}},
                {"scope": "everything", "files": {"a.csv": "x"}},
                {"scope": "book", "files": {}}):
        with pytest.raises(ManuscriptError):
            update_manuscript(str(world), {"action": "save_report", "book": "Book", "report": bad})


# --------------------------------------------------------------------------
# Scenes
# --------------------------------------------------------------------------

SCENED = "Opening lines here.\n\n<!-- atlas:scene id=s1 -->\n\nThe landing, four words.\n\n<!-- atlas:scene id=s2 -->\n\nLast scene of the chapter text.\n"


def test_scenes_split_at_markers_and_list_in_text_order_with_metadata():
    from world.manuscript.scenes import next_scene_id, scene_rows, split_scenes, with_scene_details
    segments = split_scenes(SCENED)
    assert [row["id"] for row in segments] == ["open", "s1", "s2"]
    assert SCENED[segments[1]["start"]:segments[1]["end"]].startswith("<!-- atlas:scene id=s1 -->")
    assert split_scenes("No markers at all.") == [{"id": "open", "start": 0, "end": 18, "text": "No markers at all."}]
    assert split_scenes("<!-- atlas:scene id=a -->\n\nOnly one.\n")[0]["id"] == "a"
    assert split_scenes("   \n") == []
    metadata = with_scene_details([], "s2", {"title": "The vow", "pov": "Mara", "when": "Day 3", "summary": "She swears."})
    rows = scene_rows(SCENED, metadata)
    assert [(row["id"], row["index"], row["words"], row["title"]) for row in rows] == [
        ("open", 0, 3, ""), ("s1", 1, 4, ""), ("s2", 2, 6, "The vow")]
    assert next_scene_id(SCENED, metadata) == "s3"
    assert next_scene_id("plain", [{"id": "s7", "title": "", "pov": "", "location": "", "when": "", "summary": ""}]) == "s8"
    with pytest.raises(ManuscriptError):
        with_scene_details([], "bad id!", {"title": "x"})


def test_scene_details_and_moves_go_through_the_manifest_and_history(tmp_path):
    from world.manuscript import update_manuscript
    world = str(_world(tmp_path))
    create_book(world, "Book")
    create_chapter(world, "Book", "One", markdown=SCENED)
    opened = read_chapter(world, "Book", "One")
    assert [row["id"] for row in opened["scenes"]] == ["open", "s1", "s2"]
    result = update_manuscript(world, {"action": "set_scene", "book": "Book", "chapter": "One", "scene": "s1",
                                       "details": {"title": "The landing", "location": "Harrowgate"}})
    scenes = result["book"]["chapters"][0]["scenes"]
    assert scenes[1]["title"] == "The landing" and scenes[1]["location"] == "Harrowgate" and scenes[1]["words"] == 4
    manifest = json.loads((Path(world) / "codex" / "novels" / "Book" / "manuscript.json").read_text(encoding="utf-8"))
    assert manifest["chapters"][0]["scenes"] == [{"id": "s1", "title": "The landing", "pov": "", "location": "Harrowgate", "when": "", "summary": "",
                                                  "location_id": "", "day": None, "hour": None, "year": None, "history_branch": "canon",
                                                  "travel_mode": "", "travel_profile": "balanced", "travel_party_size": 4,
                                                  "travel_season": "", "journey_from_id": "", "chronology": "", "plotlines": [], "characters": [], "colour": "", "fields": {}}]
    # Moving s2 up swaps it with s1 and rewrites the file; the opening scene keeps its place.
    moved = update_manuscript(world, {"action": "move_scene", "book": "Book", "chapter": "One", "scene": "s2",
                                      "direction": -1, "base_version": opened["version"]})["moved"]
    assert [row["id"] for row in moved["scenes"]] == ["s3", "s2", "s1"]
    assert moved["markdown"].startswith("<!-- atlas:scene id=s3 -->\n\nOpening lines here.")
    assert moved["markdown"].index("Last scene") < moved["markdown"].index("The landing")
    assert moved["words"] == 13 and moved["version"] == read_chapter(world, "Book", "One")["version"]
    assert read_chapter(world, "Book", "One")["history"], "the previous text is kept"
    with pytest.raises(ManuscriptConflict):
        update_manuscript(world, {"action": "move_scene", "book": "Book", "chapter": "One", "scene": "s1",
                                  "direction": 1, "base_version": opened["version"]})
    with pytest.raises(ManuscriptError):
        update_manuscript(world, {"action": "move_scene", "book": "Book", "chapter": "One", "scene": "s3", "direction": -1})


def test_footnotes_export_as_real_footnotes_and_survive_the_round_trip(tmp_path):
    # An import writes a note as markdown -- `[^1]` and `[^1]: …`. Leaving
    # that in the exported book put the marker in the prose and the note in
    # the middle of the page, which is neither a footnote nor the sentence
    # the author wrote.
    world = str(_world(tmp_path))
    create_book(world, "Book")
    create_chapter(world, "Book", "One",
                   markdown="She left the room.[^1]\n\n[^1]: It had been *hers* once.\n")
    create_chapter(world, "Book", "Two",
                   markdown="He stayed.[^1]\n\n[^1]: He never came back.\n")

    docx = export_book(world, "Book", "docx")["path"]
    with zipfile.ZipFile(docx) as bundle:
        document = bundle.read("word/document.xml").decode("utf-8")
        notes = bundle.read("word/footnotes.xml").decode("utf-8")
        types = bundle.read("[Content_Types].xml").decode("utf-8")
        rels = bundle.read("word/_rels/document.xml.rels").decode("utf-8")
        styles = bundle.read("word/styles.xml").decode("utf-8")

    # Two references in the body and nothing left of the markdown.
    assert re.findall(r'<w:footnoteReference w:id="(\d+)"/>', document) == ["1", "2"]
    assert "[^1]" not in document and "It had been" not in document
    # Each chapter numbers its own notes from one, so the ids are made unique
    # for the book; Word renumbers them for the reader.
    assert re.findall(r'<w:footnote[^>]*w:id="(-?\d+)"', notes) == ["-1", "0", "1", "2"]
    assert "It had been " in notes and "He never came back." in notes
    assert "<w:i/>" in notes, "a note keeps its emphasis"
    # Word reports the file as damaged without the two machinery entries.
    assert "<w:separator/>" in notes and "<w:continuationSeparator/>" in notes
    assert "footnotes+xml" in types and "/footnotes" in rels
    assert "FootnoteText" in styles and "FootnoteReference" in styles

    # All the way round: our own reader finds the notes again, in the right
    # chapters, from a file it did not write the markdown of.
    from world.writing_interchange import prepare_writing_file
    sections = prepare_writing_file(
        Path(docx).read_bytes(), "Book.docx", "scrivener")["sections"]
    joined = {row["title"]: row["markdown"] for row in sections}
    assert any("It had been *hers* once." in text for text in joined.values())
    assert any("He never came back." in text for text in joined.values())
    for text in joined.values():
        if "She left the room." in text:
            assert "[^1]:" in text, "the note came back beside its own chapter"

    html_text = Path(export_book(world, "Book", "html")["path"]).read_text(encoding="utf-8")
    assert 'href="#fn-c1-1"' in html_text and 'id="fn-c1-1"' in html_text
    assert 'href="#fn-c2-1"' in html_text, "anchors stay unique across chapters"
    assert "[^1]" not in html_text
    assert '<aside class="footnotes">' in html_text


def test_a_marker_with_no_note_is_left_alone(tmp_path):
    world = str(_world(tmp_path))
    create_book(world, "Book")
    create_chapter(world, "Book", "One", markdown="A dangling marker[^9] stays text.\n")
    docx = export_book(world, "Book", "docx")["path"]
    with zipfile.ZipFile(docx) as bundle:
        assert "word/footnotes.xml" not in bundle.namelist()
        document = bundle.read("word/document.xml").decode("utf-8")
    assert "[^9]" in document and "footnoteReference" not in document


def test_scene_markers_export_as_ornaments(tmp_path):
    world = str(_world(tmp_path))
    create_book(world, "Book")
    create_chapter(world, "Book", "One", markdown=SCENED)
    markdown = Path(export_book(world, "Book", "markdown")["path"]).read_text(encoding="utf-8")
    assert "atlas:scene" not in markdown and markdown.count("* * *") == 2
    docx = export_book(world, "Book", "docx")["path"]
    with zipfile.ZipFile(docx) as bundle:
        document = bundle.read("word/document.xml").decode("utf-8")
    assert document.count("* * *") == 2 and "atlas:scene" not in document
    assert count_words(SCENED) == 13



# --------------------------------------------------------------------------
# Phase E: find & replace, snapshots, notes, goals, HTML and EPUB
# --------------------------------------------------------------------------

def test_search_options_and_book_wide_replace_keep_history(tmp_path):
    from world.manuscript import replace_in_book, update_manuscript
    world = str(_world(tmp_path))
    create_book(world, "Book")
    create_chapter(world, "Book", "One", markdown="Rain fell on the rain-gate. RAIN again.\n")
    create_chapter(world, "Book", "Two", markdown="No weather here; brainy talk only.\n")
    assert search_book(world, "Book", "rain")["matches"] == 4
    assert search_book(world, "Book", "rain", case=True)["matches"] == 2
    assert search_book(world, "Book", "rain", whole=True)["matches"] == 3
    assert search_book(world, "Book", r"rain-?gate", regex=True)["matches"] == 1
    with pytest.raises(ManuscriptError):
        search_book(world, "Book", "(rain", regex=True)
    result = replace_in_book(world, "Book", "rain", "snow", whole=True)
    assert result["replaced"] == 3 and [row["file"] for row in result["chapters"]] == ["One"]
    assert read_chapter(world, "Book", "One")["markdown"] == "snow fell on the snow-gate. snow again.\n"
    assert read_chapter(world, "Book", "One")["history"], "the previous text is kept"
    assert read_chapter(world, "Book", "Two")["markdown"].startswith("No weather")
    regexed = update_manuscript(world, {"action": "replace_book", "book": "Book", "find": r"(snow)-gate",
                                        "replace": r"\1 gate", "regex": True})["replaced"]
    assert regexed["replaced"] == 1 and "snow gate" in read_chapter(world, "Book", "One")["markdown"]


def test_snapshot_names_notes_and_goals_live_in_the_manifest(tmp_path):
    from world.manuscript import update_manuscript
    world = str(_world(tmp_path))
    create_book(world, "Book")
    create_chapter(world, "Book", "One", markdown="First draft.\n")
    save_chapter(world, "Book", "One", "Second draft with <!-- atlas:note id=n1 -->a noted phrase<!-- /atlas:note -->.\n")
    stamp = read_chapter(world, "Book", "One")["history"][0]["stamp"]
    named = update_manuscript(world, {"action": "name_snapshot", "book": "Book", "chapter": "One", "stamp": stamp, "name": "Before the vow"})
    assert named["snapshot"]["name"] == "Before the vow"
    assert read_chapter(world, "Book", "One")["history"][0]["name"] == "Before the vow"
    with pytest.raises(ManuscriptNotFound):
        update_manuscript(world, {"action": "name_snapshot", "book": "Book", "chapter": "One", "stamp": "20990101T000000", "name": "x"})
    noted = update_manuscript(world, {"action": "set_note", "book": "Book", "chapter": "One", "note": "n1", "text": "Check the tide tables."})
    assert noted["notes"]["annotations"] == [{"id": "n1", "text": "Check the tide tables.", "created_at": noted["notes"]["annotations"][0]["created_at"]}]
    assert read_chapter(world, "Book", "One")["annotations"][0]["text"] == "Check the tide tables."
    update_manuscript(world, {"action": "set_note", "book": "Book", "chapter": "One", "note": "n1", "text": ""})
    assert read_chapter(world, "Book", "One")["annotations"] == []
    book = update_manuscript(world, {"action": "set_goal", "book": "Book", "daily_words": 750})["book"]
    assert book["goals"]["daily_words"] == 750
    logged = update_manuscript(world, {"action": "log_words", "book": "Book", "date": "2026-09-11", "words": 420})["goals"]
    assert logged["log"] == {"2026-09-11": 420}
    with pytest.raises(ManuscriptError):
        update_manuscript(world, {"action": "log_words", "book": "Book", "date": "yesterday", "words": 1})
    assert count_words("Second draft with <!-- atlas:note id=n1 -->a noted phrase<!-- /atlas:note -->.") == 6


def test_html_and_epub_exports_render_prose_styles_and_drop_notes(tmp_path):
    world = _world(tmp_path)
    create_book(str(world), "Book")
    set_book_style(str(world), "Book", {"author": "A. Writer"})
    create_chapter(str(world), "Book", "Arrival", markdown=(
        "<!-- atlas:layout align=inherit indent=0 style=epigraph -->\nAll roads lead to the sea.\n\n"
        "Out of *Harrowgate* ran the **rain**, with <!-- atlas:note id=n1 -->a private note<!-- /atlas:note --> inside.\n\n"
        "<!-- atlas:scene id=s1 -->\n\n- first\n- second\n\n> A quoted line.\n"))
    html_out = export_book(str(world), "Book", "html")
    document = Path(html_out["path"]).read_text(encoding="utf-8")
    assert "ms-style-epigraph" in document and "<em>Harrowgate</em>" in document and "<strong>rain</strong>" in document
    assert "atlas:note" not in document and "a private note" in document
    assert 'class="scene-break"' in document and "<ul>" in document and "<blockquote>" in document
    assert "by A. Writer" in document and "Chapter 1: Arrival" in document
    epub_out = export_book(str(world), "Book", "epub")
    with zipfile.ZipFile(epub_out["path"]) as bundle:
        names = bundle.namelist()
        assert names[0] == "mimetype" and bundle.getinfo("mimetype").compress_type == zipfile.ZIP_STORED
        assert "OEBPS/content.opf" in names and "OEBPS/chapter-001.xhtml" in names and "OEBPS/nav.xhtml" in names
        chapter = bundle.read("OEBPS/chapter-001.xhtml").decode("utf-8")
        assert "<em>Harrowgate</em>" in chapter and "atlas:note" not in chapter
        from xml.etree import ElementTree as ET
        ET.fromstring(chapter.encode("utf-8"))
        ET.fromstring(bundle.read("OEBPS/content.opf"))
    assert epub_out["content_type"] == "application/epub+zip"


def test_a_saved_report_becomes_a_workbook_and_a_word_appendix(tmp_path):
    import zipfile
    import xml.etree.ElementTree as ET
    from world.manuscript import update_manuscript
    from world.manuscript.report_files import sheet_name
    world = _world(tmp_path)
    create_book(str(world), "Book")
    create_chapter(str(world), "Book", "One", markdown="Some prose.\n")
    with pytest.raises(ManuscriptError, match="Save an Insights report"):
        export_book(str(world), "Book", "docx-insights")
    assert list_manuscript(str(world))["books"][0]["insights_report"] is None
    tables = {"01 overview": [["Measure", "Value"], ["Words", 2], ["Average letters", "4.5"]],
              "02 sentence length": [["Tier", "Count"], ["<5 (1-4)", 1]]}
    saved = update_manuscript(str(world), {
        "action": "save_report", "book": "Book",
        "report": {"scope": "book", "data": {"title": "Book", "scope": "book", "generated_at": 1790000000,
                                             "tables": tables},
                   "files": {"report.md": "# Book\n"}}})["report"]
    assert "report.xlsx" in saved["files"]
    with zipfile.ZipFile(world / saved["path"] / "report.xlsx") as book:
        names = [node.get("name") for node in ET.fromstring(book.read("xl/workbook.xml")).iter()
                 if node.tag.endswith("sheet")]
        assert names == ["01 overview", "02 sentence length"]
        sheet = book.read("xl/worksheets/sheet1.xml").decode()
        assert "<v>2</v>" in sheet and "<v>4.5</v>" in sheet and ">Words<" in sheet
    assert sheet_name("a/b:c" * 10, set()) == ("a b c" * 10)[:31]
    used = set(); assert [sheet_name("X", used), sheet_name("x", used)] == ["X", "x (2)"]

    listed = list_manuscript(str(world))["books"][0]["insights_report"]
    assert listed["scope"] == "book" and listed["path"] == saved["path"]
    result = export_book(str(world), "Book", "docx-insights")
    assert result["download_name"] == "Book-insights.docx"
    with zipfile.ZipFile(result["path"]) as docx:
        document = docx.read("word/document.xml").decode()
    ET.fromstring(document)
    assert "Appendix: prose insights" in document and document.count("<w:tbl>") == 2
    assert "Overview" in document and "Sentence length" in document
    assert document.index("Some prose.") < document.index("Appendix: prose insights")
    plain = export_book(str(world), "Book", "docx")
    with zipfile.ZipFile(plain["path"]) as docx:
        assert "Appendix" not in docx.read("word/document.xml").decode()


def test_book_text_lists_each_chapters_viewpoint_scenes(tmp_path):
    from world.manuscript import list_book_text, update_manuscript
    world = _world(tmp_path)
    create_book(str(world), "Book")
    create_chapter(str(world), "Book", "One", markdown="Opening.\n\n<!-- atlas:scene id=s1 -->\n\nSecond.\n")
    update_manuscript(str(world), {"action": "set_scene", "book": "Book", "chapter": "One", "scene": "s1",
                                   "details": {"pov": "Mara", "summary": "private notes"}})
    chapter = list_book_text(str(world), "Book")["chapters"][0]
    assert chapter["scenes"] == [{"id": "s1", "pov": "Mara"}], "only id and point of view travel"


def test_reading_faces_are_book_fonts_with_a_word_font_name():
    from world.manuscript.base import DOCX_FONTS, STYLE_CHOICES
    from world.manuscript.storage import normalise_style

    assert set(DOCX_FONTS) == set(STYLE_CHOICES["font"]), "every font exports to Word"
    assert normalise_style({"font": "OpenDyslexic"})["font"] == "opendyslexic"
    assert normalise_style({"font": "atkinson"})["font"] == "atkinson"
    assert DOCX_FONTS["atkinson"] == "Atkinson Hyperlegible"


def test_unreadable_book_is_reported_in_listing_coverage(tmp_path):
    world = _world(tmp_path)
    create_book(world, "Readable")
    create_book(world, "Damaged")
    path = world / "codex" / "novels" / "Damaged" / "manuscript.json"
    path.write_text('{broken', encoding='utf-8')
    listing = list_manuscript(world)
    assert [book['id'] for book in listing['books']] == ['Readable']
    assert listing['unavailable_books'] == [
        {'id': 'Damaged', 'reason': 'Book metadata could not be read.'}]
    assert path.read_text() == '{broken'


def test_empty_text_replaces_a_written_chapter_only_when_the_author_cleared_it(tmp_path):
    """An editor that lost its text must not save the loss: the empty save is
    refused like a stale one, with the written text to choose from, unless
    the author emptied the chapter themselves."""
    world = str(_world(tmp_path))
    create_book(world, "Book")
    create_chapter(world, "Book", "Two", markdown="Words that matter.\n")
    path = Path(world) / "codex/novels/Book/Two.md"
    version = read_chapter(world, "Book", "Two")["version"]
    for empty in ("", "  \n"):
        with pytest.raises(ManuscriptConflict) as refused:
            save_chapter(world, "Book", "Two", empty, base_version=version)
        assert refused.value.current["markdown"] == "Words that matter.\n"
        assert error_body(refused.value)["i18n"]["error"]["key"] == (
            "Saving would empty this chapter. Choose which text to keep.")
    assert path.read_text(encoding="utf-8") == "Words that matter.\n"
    # The route answers 409 with the text, as the editor's conflict view expects.
    answer = update_manuscript_route(world, {"action": "save_chapter", "book": "Book",
                                             "chapter": "Two", "markdown": ""})
    assert answer.status == 409 and answer.body["conflict"]["markdown"] == "Words that matter.\n"
    cleared = update_manuscript(world, {"action": "save_chapter", "book": "Book", "chapter": "Two",
                                        "markdown": "", "base_version": version, "clear": True})
    assert cleared["saved"]["changed"] is True
    assert path.read_text(encoding="utf-8") == ""
    kept = read_history(world, "Book", "Two", read_chapter(world, "Book", "Two")["history"][0]["stamp"])
    assert kept["markdown"] == "Words that matter.\n"
    # An empty chapter takes empty text without asking.
    assert save_chapter(world, "Book", "Two", "")["changed"] is False


def update_manuscript_route(world, body):
    from studio_routes.world_mutations import patch_manuscript
    return patch_manuscript(WORLD_ID, world, body, {})


def _import_body(name: str, raw: bytes, mime: str) -> dict:
    return {"source": "scrivener", "filename": name, "create_book": True,
            "data_url": f"data:{mime};base64," + base64.b64encode(raw).decode(),
            "book_title": name.rsplit(".", 1)[0], "chapter_title": name.rsplit(".", 1)[0]}


def test_one_imported_chapter_keeps_the_heading_it_opens_with(tmp_path):
    # "chapter-three.txt" opening "Chapter Three: The Market" became the
    # chapter "chapter-three", and its heading was nowhere.
    root = _world(tmp_path).parent
    _patch(root, {"action": "create_book", "title": "Book"})

    def import_one(text, **extra):
        body = {**_import_body("chapter-three.txt", text.encode(), "text/plain"),
                "create_book": False, "book": "Book", **extra}
        result = _post(root, "writing/import", body)
        assert result.status == 201, result.body
        return result.body["chapters"][0]["title"]

    prose = "She waited by the water.\n"
    assert import_one("Chapter Three: The Market\n\n" + prose) == "Chapter Three: The Market"
    # Writing with no heading keeps the file's name, and a title asked for is kept.
    assert import_one(prose) == "chapter-three"
    assert import_one("Chapter Four\n\n" + prose, chapter_title="The Ferry") == "The Ferry"


def test_an_imported_book_keeps_its_title_and_its_chapters_their_punctuation(tmp_path):
    """Titles were file names: "Chapter 1: Where?" read "Chapter 1- Where" in
    the binder and every export, the book was named after its file
    ("salt-road 2") and its "# Title" line became a one-line Front matter
    chapter (QA116S turn 5). The file keeps the safe name; the chapter and
    the book keep their titles as written."""
    from world.manuscript import set_chapter_status
    from world.manuscript.export import export_book
    root = _world(tmp_path).parent
    prose = "She waited by the water for a long time and said nothing.\n"
    text = (f"# The Salt Road: A Novel\n\n## Chapter 1: Where?\n\n{prose}\n"
            f"## Chapter 2: \"Home\"\n\n{prose}\n## Chapter 3\n\n{prose}")
    preview = _post(root, "writing/import", {**_import_body("salt-road 2.md", text.encode(), "text/markdown"),
                                             "preview": True}).body["preview"]
    assert preview["book_title"] == "The Salt Road: A Novel"
    assert [row["title"] for row in preview["chapters"]] == ["Chapter 1: Where?", 'Chapter 2: "Home"', "Chapter 3"]
    created = _post(root, "writing/import", _import_body("salt-road 2.md", text.encode(), "text/markdown"))
    assert created.status == 201
    (book,) = list_manuscript(str(tmp_path / WORLD_ID))["books"]
    assert book["title"] == "The Salt Road: A Novel"
    assert [(row["title"], row["file"]) for row in book["chapters"]] == [
        ("Chapter 1: Where?", "Chapter 1- Where"), ('Chapter 2: "Home"', "Chapter 2- -Home"),
        ("Chapter 3", "Chapter 3")]
    # The title still finds its chapter, and the Read view and exports print it.
    set_chapter_status(str(tmp_path / WORLD_ID), book["id"], "Chapter 1: Where?", "done")
    html_out = Path(export_book(str(tmp_path / WORLD_ID), book["id"], "html")["path"]).read_text(encoding="utf-8")
    assert "Chapter 1: Where?" in html_out and "Chapter 1- Where" not in html_out
    assert "Front matter" not in html_out

    # Word: the Title-style paragraph names the book, and so does File > Info's Title.
    from world.writing_interchange import _combined_docx
    import io, zipfile
    raw = _combined_docx([{"title": "Ashes of Kell", "markdown": f"# Chapter 1: Smoke?\n\n{prose}\n# Chapter 2\n\n{prose}"}])
    plan = _post(root, "writing/import", {**_import_body("draft-final.docx", raw,
                                                         "application/vnd.openxmlformats-officedocument.wordprocessingml.document"),
                                          "preview": True}).body["preview"]
    assert plan["book_title"] == "Ashes of Kell"
    assert [row["title"] for row in plan["chapters"]] == ["Chapter 1: Smoke?", "Chapter 2"]
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(raw)) as source, zipfile.ZipFile(out, "w") as target:
        for item in source.infolist():
            target.writestr(item, source.read(item))
        target.writestr("docProps/core.xml", '<?xml version="1.0"?><cp:coreProperties xmlns:cp="http://schemas.'
                        'openxmlformats.org/package/2006/metadata/core-properties" xmlns:dc="http://purl.org/dc/'
                        'elements/1.1/"><dc:title>The Kell Cycle: Book One</dc:title></cp:coreProperties>')
    plan = _post(root, "writing/import", {**_import_body("draft-final.docx", out.getvalue(),
                                                         "application/vnd.openxmlformats-officedocument.wordprocessingml.document"),
                                          "preview": True}).body["preview"]
    assert plan["book_title"] == "The Kell Cycle: Book One"
    # A file with no title heading keeps its file's name, and a lone first
    # chapter heading is not taken for the title.
    plain = f"# Chapter 1\n\n{prose}\n# Chapter 2\n\n{prose}"
    plan = _post(root, "writing/import", {**_import_body("tides.md", plain.encode(), "text/markdown"),
                                          "preview": True}).body["preview"]
    assert "book_title" not in plan and plan["chapter_count"] == 2


def test_a_renamed_chapter_keeps_its_title_and_an_old_book_reads_as_before(tmp_path):
    from world.manuscript import create_book, create_chapters, rename_chapter
    world = str(_world(tmp_path))
    create_book(world, "Salt Roads")
    create_chapters(world, "Salt Roads", [{"title": "Old Name", "markdown": "Text.\n"}])
    book = rename_chapter(world, "Salt Roads", "Old Name", "Who Goes There?")
    (row,) = book["chapters"]
    assert (row["title"], row["file"]) == ("Who Goes There?", "Who Goes There")
    assert (tmp_path / WORLD_ID / "codex" / "novels" / "Salt Roads" / "Who Goes There.md").is_file()
    # A book saved before kept its titles as its file names: they read the same.
    assert list_manuscript(world)["books"][0]["title"] == "Salt Roads"
