"""Books and chapters written inside Atlas Studio stay portable and safe."""

from __future__ import annotations

import base64
import hashlib
import json
import os
import zipfile
from pathlib import Path

import pytest

from studio_routes.world_mutations import dispatch_world_mutation_route
from studio_routes.world_read import dispatch_world_read_route
from studio_routes.world_actions import dispatch_world_action_route
from world.endpoint_contract import endpoint_contracts
from world.manuscript import (
    HISTORY_KEEP, ManuscriptConflict, ManuscriptError, ManuscriptNotFound,
    clean_title, count_words, create_book, create_chapter, create_chapters, delete_book,
    continuity_report, delete_chapter, duplicate_chapter, export_book, list_figures,
    list_link_targets, list_manuscript, normalise_style, read_chapter, read_history,
    restore_trash, search_book, set_book_style, set_chapter_details,
    rename_book, rename_chapter, reorder_chapters, save_chapter,
    set_chapter_status, set_chapter_target, update_manuscript,
)
from world.storage import classify_path
from world.writing_interchange import export_writing_bundle


WORLD_ID = "world_manuscript"


def _world(tmp_path: Path) -> Path:
    world = tmp_path / WORLD_ID
    (world / "codex" / "_generated").mkdir(parents=True)
    (world / "codex" / "_generated" / "Overview.md").write_text(
        "# Overview\n", encoding="utf-8")
    (world / "world_summary.json").write_text('{"name": "Test"}', encoding="utf-8")
    (world / "world_lore.json").write_text('{"realms": []}', encoding="utf-8")
    return world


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
        save_chapter(world, "Book", "One", "x" * (4 * 1024 * 1024 + 1))
    with pytest.raises(ManuscriptError):
        save_chapter(world, "Book", "One", None)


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
    assert any(name.endswith("codex-novels-Book-One.md") for name in pages)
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
    assert manifest["schema_version"] == 2
    assert manifest["title"] == "Book"
    assert manifest["chapters"][0] == {
        "file": "One", "title": "One", "status": "draft", "target_words": 0,
        "synopsis": "", "pov": "", "setting": "", "notes": "", "labels": [],
        "updated_at": manifest["chapters"][0]["updated_at"],
    }
    assert os.path.isfile(os.path.join(world, "codex", "novels", "Book", "One.md"))


def test_link_targets_cover_generated_author_and_manuscript_pages_only(tmp_path):
    world = _world(tmp_path)
    generated = world / "codex" / "_generated"
    (generated / "cities").mkdir()
    (generated / "cities" / "Baraziath.md").write_text("# Baraziath\n", encoding="utf-8")
    (generated / "lands").mkdir()
    (generated / "lands" / "Mithiath (phys_0035).md").write_text("# Mithiath\n", encoding="utf-8")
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
    assert set(rows) == {"Overview", "Baraziath", "Mithiath (phys_0035)", "Ideas", "One"}
    assert rows["Baraziath"] == {
        "title": "Baraziath", "path": "codex/_generated/cities/Baraziath.md",
        "kind": "cities", "label": "City"}
    assert rows["Mithiath (phys_0035)"]["label"] == "Natural region"
    assert rows["One"] == {"title": "One", "path": "codex/novels/Book/One.md",
                           "kind": "novels", "label": "Chapter"}
    assert rows["Ideas"]["label"] == "My Notes"
    assert rows["Overview"]["kind"] == ""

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
    assert outside.status == 400 and outside.body == {"error": "Invalid path"}


# --------------------------------------------------------------------------
# Phase 3: typesetting, figures, continuity, ordered exports
# --------------------------------------------------------------------------

def test_book_style_is_bounded_saved_and_reported(tmp_path):
    world = str(_world(tmp_path))
    book = create_book(world, "Book")
    assert book["style"]["font"] == "georgia" and book["style"]["chapter_numbers"] is True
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
    rows = list_figures(str(world))["figures"]
    assert [(row["path"], row["label"], row["kind"]) for row in rows] == [
        ("01_relief.png", "Relief", "map"),
        ("plates/00-world.png", "00 world", "plate"),
        ("city_plans/C1-zhargundbar.png", "C1 zhargundbar", "city plan"),
    ]
    served = _get(tmp_path, "manuscript/figures")
    assert served.status == 200 and len(served.body["figures"]) == 3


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
    assert report["totals"] == {"unresolved_links": 2, "below_target": 1}
    one = report["chapters"][0]
    assert one["unresolved_links"] == [
        {"target": "Nowhere", "kind": "link"}, {"target": "secret/x.png", "kind": "figure"}]
    assert "unknown_names" not in one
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
    assert report["totals"] == {"unresolved_links": 1, "below_target": 0}
    assert report["chapters"][0]["unresolved_links"] == [{"target": "02_biomes.png", "kind": "figure"}]


def test_unreadable_chapter_fails_export_without_writing_an_incomplete_book(tmp_path, monkeypatch):
    from world import manuscript
    world = _world(tmp_path)
    create_book(str(world), "Book")
    create_chapter(str(world), "Book", "One", markdown="Do not omit me.\n")
    original_read = manuscript._read_text

    def failed_read(path):
        if str(path).endswith('/One.md'):
            raise OSError('Unreadable chapter')
        return original_read(path)

    monkeypatch.setattr(manuscript, '_read_text', failed_read)
    with pytest.raises(OSError, match='Unreadable chapter'):
        export_book(str(world), 'Book', 'markdown')
    assert not (world / 'renders/manuscript/Book.md').exists()
