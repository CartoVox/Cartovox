"""Setup and payoff threads: comments mark a promise and its keeping, the
Outline draws each thread, the Checks report broken ones, exports leave them out."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from world.manuscript import continuity_report, create_book, create_chapter, export_book, read_chapter
from world.manuscript.books import update_manuscript
from world.manuscript.storage import _book_dir, _load_manifest
from world.manuscript.threads import FAR_CHAPTERS, book_threads, thread_issues

ROOT = Path(__file__).resolve().parents[1]


def _mark(note, words):
    return f"<!-- atlas:note id={note} -->{words}<!-- /atlas:note -->"


def _book(tmp_path, chapters):
    world = tmp_path / "world"
    world.mkdir()
    create_book(str(world), "Novel")
    for title, text in chapters:
        create_chapter(str(world), "Novel", title, markdown=text)
    return world


def _thread(world, chapter, note, thread, role, text=""):
    return update_manuscript(str(world), {"action": "set_note", "book": "Novel", "chapter": chapter,
                                          "note": note, "text": text, "thread": thread, "role": role})


def test_a_comment_marks_a_thread_without_words_and_loses_it_with_the_comment(tmp_path):
    world = _book(tmp_path, [("One", f"The {_mark('n1', 'locked door')} stayed shut.\n")])
    _thread(world, "One", "n1", "  The locked door ", "setup")
    assert read_chapter(str(world), "Novel", "One")["annotations"][0] | {"created_at": 0} == {
        "id": "n1", "text": "", "created_at": 0, "thread": "The locked door", "role": "setup"}
    # Words added later keep the mark; an unknown role is no mark.
    update_manuscript(str(world), {"action": "set_note", "book": "Novel", "chapter": "One", "note": "n1",
                                   "text": "Pay this off"})
    assert read_chapter(str(world), "Novel", "One")["annotations"][0]["thread"] == "The locked door"
    _thread(world, "One", "n1", "Door", "middle", text="Pay this off")
    assert "thread" not in read_chapter(str(world), "Novel", "One")["annotations"][0]
    # Removing the comment and its mark together.
    _thread(world, "One", "n1", "Door", "setup")
    _thread(world, "One", "n1", "", "", text="")
    assert read_chapter(str(world), "Novel", "One")["annotations"] == []


def test_threads_are_read_in_story_order_and_broken_ones_are_reported(tmp_path):
    world = _book(tmp_path, [
        ("One", f"A {_mark('n1', 'locked door')}. The {_mark('n2', 'sword was found')}.\n"),
        ("Two", f"<!-- atlas:scene id=s1 -->\nShe kept the {_mark('n1', 'old map')}.\n"),
        ("Three", f"The {_mark('n1', 'door opened')}.\n"),
    ])
    _thread(world, "One", "n1", "Locked door", "setup")
    _thread(world, "One", "n2", "The sword", "payoff")
    _thread(world, "Two", "n1", "The map", "setup")
    _thread(world, "Three", "n1", "locked door", "payoff")
    book_dir = _book_dir(str(world), "Novel")
    threads = book_threads(book_dir, _load_manifest(book_dir))
    assert [(row["name"], [(mark["number"], mark["role"], mark["words"]) for mark in row["marks"]])
            for row in threads] == [
        ("Locked door", [(1, "setup", "locked door"), (3, "payoff", "door opened")]),
        ("The map", [(2, "setup", "old map")]),
        ("The sword", [(1, "payoff", "sword was found")])]
    found = thread_issues(threads, 3)
    assert sorted((file, row["kind"], row["subjects"][0]) for file, rows in found.items() for row in rows) == [
        ("One", "thread", "The sword"), ("Two", "thread", "The map")]
    assert "never paid off" in found["Two"][0]["message"] and found["Two"][0]["scene"] == "s1"
    assert "before it is set up" in found["One"][0]["message"]
    # The Checks carry them, with their own coverage row.
    report = continuity_report(str(world), "Novel")
    kinds = {chapter["file"]: [issue["kind"] for issue in chapter["scene_issues"]] for chapter in report["chapters"]}
    assert kinds["Two"].count("thread") == 1 and "thread" not in kinds["Three"]
    assert any(row["id"] == "threads" for row in report["coverage"]["checks"])
    # Exports never carry a thread or its mark.
    for fmt in ("markdown", "html"):
        exported = Path(export_book(str(world), "Novel", fmt)["path"]).read_text(encoding="utf-8")
        assert "atlas:" not in exported and "Locked door" not in exported and "door opened" in exported


def test_a_payoff_long_after_its_setup_is_a_low_confidence_finding(tmp_path):
    far = FAR_CHAPTERS + 2
    threads = [{"name": "Oath", "marks": [
        {"chapter": "c1", "chapter_title": "c1", "number": 1, "at": 0, "note": "n1", "role": "setup",
         "words": "swore", "scene": "", "label": "Scene 1"},
        {"chapter": f"c{far}", "chapter_title": "x", "number": far, "at": 0, "note": "n1", "role": "payoff",
         "words": "kept", "scene": "", "label": "Scene 1"}]}]
    found = thread_issues(threads, far)
    assert [row["confidence"] for row in found["c1"]] == ["low"]
    assert thread_issues(threads, far * 3) == {}


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_the_outline_lane_reads_each_thread_and_its_state():
    script = r"""
const p = require('./web/manuscript-planning.js');
const book = {chapters: [{file: 'a', annotations: [{id: 'n1', thread: 'Door', role: 'setup'}, {id: 'n2', text: 'plain'}]},
                         {file: 'b', annotations: [{id: 'n1', thread: 'door', role: 'payoff'}, {id: 'n2', thread: 'Map', role: 'setup'}]},
                         {file: 'c', annotations: [{id: 'n1', thread: 'Sword', role: 'payoff'}]}]};
const live = {chapter: 'c', annotations: [{id: 'n1', thread: 'Sword', role: 'payoff'}, {id: 'n4', thread: 'Sword', role: 'setup'}]};
process.stdout.write(JSON.stringify(p.threadLanes(book, live).map(l => [l.name, l.state, l.marks.length])));
"""
    out = json.loads(subprocess.run(["node", "-e", script], cwd=ROOT, capture_output=True, text=True,
                                    check=True).stdout)
    assert out == [["Door", "kept", 2], ["Map", "open", 1], ["Sword", "kept", 2]]
