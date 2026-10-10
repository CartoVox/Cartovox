"""Draft recovery keeps prose safe through conflicts, rewrites and failures."""
import re
import json
from pathlib import Path

import pytest

from world.manuscript import (
    ManuscriptConflict, ManuscriptError, create_book, create_chapter, delete_chapter,
    export_book, list_manuscript, manuscript_relative_paths, read_chapter,
    rename_book, rename_chapter, restore_trash, save_chapter, update_manuscript,
)
from world.manuscript import drafting


@pytest.fixture
def novel(tmp_path):
    world = tmp_path / "world"
    world.mkdir()
    (world / "world_summary.json").write_text('{"name":"Unchanged"}')
    create_book(str(world), "Novel")
    create_chapter(str(world), "Novel", "One", markdown="Before.\n\nA **darling** café.\n\nAfter.\n")
    return str(world)


def command(world, action, **extra):
    return update_manuscript(world, {"action": action, "book": "Novel", "chapter": "One", **extra})


def keep(world, after="Before.\n\nAfter.\n"):
    current = read_chapter(world, "Novel", "One")
    return command(world, "keep_darling", markdown=after, excerpt="A **darling** café.", base_version=current["version"])


def test_cut_restore_and_export_keep_exact_formatting_and_world_files(novel):
    before = read_chapter(novel, "Novel", "One")["markdown"]
    result = keep(novel)
    row = result["darling"]
    assert result["saved"]["markdown"] == "Before.\n\nAfter.\n"
    assert result["saved"]["history"]
    assert result["manuscript"]["books"][0]["darlings"][0]["id"] == row["id"]
    exported = export_book(novel, "Novel", "markdown")
    assert "darling" not in Path(exported["path"]).read_text()
    restored = command(novel, "restore_darling", darling=row["id"], base_version=result["saved"]["version"])
    assert restored["saved"]["markdown"] == before
    assert restored["manuscript"]["books"][0]["darlings"] == []
    recovery = Path(novel) / "codex/novels/Novel/_darlings" / (row["id"] + ".json")
    assert json.loads(recovery.read_text())["markdown"] == "A **darling** café."
    assert recovery.relative_to(novel).as_posix() in manuscript_relative_paths(novel)
    assert (Path(novel) / "world_summary.json").read_text() == '{"name":"Unchanged"}'


def test_context_restores_after_an_unrelated_edit(novel):
    result = keep(novel)
    after = "An opening.\n\n" + result["saved"]["markdown"]
    saved = save_chapter(novel, "Novel", "One", after)
    restored = command(novel, "restore_darling", darling=result["darling"]["id"], base_version=saved["version"])
    assert restored["saved"]["markdown"] == "An opening.\n\nBefore.\n\nA **darling** café.\n\nAfter.\n"


@pytest.mark.parametrize("after", ["Completely rewritten.\n", "Before.\n\nAfter.\nBefore.\n\nAfter.\n"])
def test_changed_or_ambiguous_position_keeps_passage_for_cursor_insertion(novel, after):
    result = keep(novel)
    saved = save_chapter(novel, "Novel", "One", after)
    with pytest.raises(ManuscriptError, match="Insert at cursor"):
        command(novel, "restore_darling", darling=result["darling"]["id"], base_version=saved["version"])
    assert read_chapter(novel, "Novel", "One")["markdown"] == after
    assert len(list_manuscript(novel)["books"][0]["darlings"]) == 1


def test_cursor_insertion_can_restore_to_another_chapter_and_cannot_repeat(novel):
    result = keep(novel)
    create_chapter(novel, "Novel", "Two", markdown="New home.\n")
    current = read_chapter(novel, "Novel", "Two")
    body = {"action": "restore_darling", "book": "Novel", "chapter": "Two", "darling": result["darling"]["id"],
            "markdown": "New home. A **darling** café.\n", "base_version": current["version"]}
    restored = update_manuscript(novel, body)
    assert restored["saved"]["chapter"] == "Two"
    assert "**darling**" in read_chapter(novel, "Novel", "Two")["markdown"]
    with pytest.raises(ManuscriptError, match="already been restored"):
        update_manuscript(novel, body)


def test_stale_or_missing_version_cannot_cut_or_restore(novel):
    original = read_chapter(novel, "Novel", "One")
    with pytest.raises(ManuscriptError, match="version is required"):
        command(novel, "keep_darling", markdown="After.", excerpt="Before.")
    with pytest.raises(ManuscriptConflict):
        command(novel, "keep_darling", markdown="After.", excerpt="Before.", base_version="stale")
    assert list_manuscript(novel)["books"][0]["darlings"] == []
    result = keep(novel)
    with pytest.raises(ManuscriptConflict):
        command(novel, "restore_darling", darling=result["darling"]["id"], base_version=original["version"])


def test_recovery_write_failure_never_cuts_the_chapter(novel, monkeypatch):
    original = read_chapter(novel, "Novel", "One")["markdown"]
    def fail(*args, **kwargs):
        raise OSError("disk full")
    monkeypatch.setattr(drafting, "atomic_write_json", fail)
    with pytest.raises(OSError, match="disk full"):
        keep(novel)
    assert read_chapter(novel, "Novel", "One")["markdown"] == original


def test_chapter_save_failure_leaves_both_original_and_recovery_copy(novel, monkeypatch):
    from world.manuscript import books
    original = read_chapter(novel, "Novel", "One")["markdown"]
    def fail(*args, **kwargs):
        raise OSError("chapter unavailable")
    monkeypatch.setattr(books, "save_chapter", fail)
    with pytest.raises(OSError, match="chapter unavailable"):
        keep(novel)
    assert read_chapter(novel, "Novel", "One")["markdown"] == original
    assert len(list_manuscript(novel)["books"][0]["darlings"]) == 1


def test_darlings_follow_renames_and_chapter_trash_recovery(novel):
    result = keep(novel)
    rename_chapter(novel, "Novel", "One", "Renamed")
    rename_book(novel, "Novel", "New title")
    row = list_manuscript(novel)["books"][0]["darlings"][0]
    assert row["chapter"] == "Renamed"
    delete_chapter(novel, "New title", "Renamed")
    manifest = list_manuscript(novel)
    assert manifest["books"][0]["darlings"]
    restore_trash(novel, manifest["trash"][0]["id"])
    current = read_chapter(novel, "New title", "Renamed")
    restored = update_manuscript(novel, {"action": "restore_darling", "book": "New title", "chapter": "Renamed",
                                       "darling": result["darling"]["id"], "base_version": current["version"]})
    assert "**darling**" in restored["saved"]["markdown"]


def test_passage_bounds_and_path_traversal_are_refused(novel, monkeypatch):
    monkeypatch.setattr(drafting, "MAX_DARLING_BYTES", 4)
    with pytest.raises(ManuscriptError, match="256 KB"):
        keep(novel)
    with pytest.raises(ManuscriptError, match="ID is not recognised"):
        command(novel, "read_darling", darling="../../world_summary")
    monkeypatch.setattr(drafting, "MAX_DARLING_BYTES", 256 * 1024)
    monkeypatch.setattr(drafting, "MAX_DARLINGS", 0)
    with pytest.raises(ManuscriptError, match="saved passages"):
        keep(novel)


def test_placeholders_are_visible_portable_and_ignore_examples(novel):
    text = "[TODO: Name] and [todo: date].\n\n`[TODO: code]`\n\n```md\n[TODO: example]\n```\n<!-- [TODO: private] -->"
    current = read_chapter(novel, "Novel", "One")
    save_chapter(novel, "Novel", "One", text, base_version=current["version"])
    rows = list_manuscript(novel)["books"][0]["chapters"][0]["placeholders"]
    assert [row["text"] for row in rows] == ["Name", "date"]
    assert text[rows[1]["offset"]:].startswith("[todo: date]")
    exported = export_book(novel, "Novel", "markdown")
    assert "[TODO: Name]" in Path(exported["path"]).read_text()


def test_placeholders_accept_the_rich_editors_escaped_brackets():
    assert drafting.placeholders(r"Name: \[TODO: first name\]. Date: [TODO: day].") == [
        {"text": "first name", "marker": r"\[TODO: first name\]", "offset": 6},
        {"text": "day", "marker": "[TODO: day]", "offset": 34},
    ]


def test_empty_plain_and_escaped_placeholders_do_not_enter_the_binder():
    text = r'[TODO: ] \[TODO:   \] [TODO: first] [TODO: second]'
    assert [row['text'] for row in drafting.placeholders(text)] == ['first', 'second']


def test_cursor_restore_keeps_full_note_anchor_next_to_another_note(novel):
    source = '<!-- atlas:note id=n1 -->Source words<!-- /atlas:note -->'
    existing = '<!-- atlas:note id=n2 -->Existing words<!-- /atlas:note -->'
    save_chapter(novel, 'Novel', 'One', source)
    command(novel, 'set_note', note='n1', text='Source reminder')
    current = read_chapter(novel, 'Novel', 'One')
    kept = command(novel, 'keep_darling', markdown='', excerpt=source, base_version=current['version'])
    create_chapter(novel, 'Novel', 'Two', markdown=existing)
    update_manuscript(novel, {'action': 'set_note', 'book': 'Novel', 'chapter': 'Two',
                              'note': 'n2', 'text': 'Existing reminder'})
    destination = read_chapter(novel, 'Novel', 'Two')
    result = update_manuscript(novel, {'action': 'restore_darling', 'book': 'Novel', 'chapter': 'Two',
        'darling': kept['darling']['id'], 'markdown': source + existing, 'base_version': destination['version']})
    notes = {row['text']: row['id'] for row in result['saved']['annotations']}
    assert notes['Existing reminder'] == 'n2'
    assert 'Source reminder' in notes
    assert f"id={notes['Source reminder']}" in result['saved']['markdown']


def test_cursor_restore_carries_note_bodies_and_scene_details_without_id_collisions(novel):
    text = "Before.\n\n<!-- atlas:scene id=s1 -->\n\n<!-- atlas:note id=n1 -->Dear café<!-- /atlas:note -->.\n"
    save_chapter(novel, "Novel", "One", text)
    command(novel, "set_note", note="n1", text="Keep the café's accent")
    command(novel, "set_scene", scene="s1", details={"title": "The farewell", "pov": "Mira", "day": 3})
    current = read_chapter(novel, "Novel", "One")
    excerpt = text[len("Before.\n\n"):]
    kept = command(novel, "keep_darling", markdown="Before.\n", excerpt=excerpt, base_version=current["version"])
    destination = "<!-- atlas:scene id=s1 -->\n\n<!-- atlas:note id=n1 -->Existing<!-- /atlas:note -->.\n"
    create_chapter(novel, "Novel", "Two", markdown=destination)
    update_manuscript(novel, {"action": "set_note", "book": "Novel", "chapter": "Two", "note": "n1", "text": "Destination note"})
    update_manuscript(novel, {"action": "set_scene", "book": "Novel", "chapter": "Two", "scene": "s1", "details": {"title": "Existing scene"}})
    current = read_chapter(novel, "Novel", "Two")
    restored = update_manuscript(novel, {"action": "restore_darling", "book": "Novel", "chapter": "Two", "darling": kept["darling"]["id"],
                                        "markdown": destination + "\n" + excerpt, "base_version": current["version"]})
    saved = restored["saved"]
    # Whole ids: a fresh random id such as n161ef... contains "id=n1".
    assert len(re.findall(r"id=n1(?= )", saved["markdown"])) == 1
    assert len(re.findall(r"id=s1(?= )", saved["markdown"])) == 1
    notes = {row["id"]: row["text"] for row in saved["annotations"]}
    assert notes["n1"] == "Destination note"
    assert "Keep the café's accent" in notes.values()
    scenes = {row["id"]: row for row in saved["scenes"]}
    assert scenes["s1"]["title"] == "Existing scene"
    assert next(row for row in scenes.values() if row["title"] == "The farewell")["pov"] == "Mira"
