"""Renamed places changed across every book at once (world/manuscript/rename_batch.py)."""
import json
from pathlib import Path

import pytest

from world.manuscript import list_manuscript, read_chapter, save_chapter, update_manuscript
from world.manuscript.base import ManuscriptConflict, ManuscriptError
from world.manuscript.rename_batch import chapter_hits


def rename(world, record_id, new, *, everywhere=True):
    """Rename in the registry and, as a rename does, on the map and in the lore."""
    path = Path(world) / "name_registry.json"
    registry = json.loads(path.read_text())
    for row in registry["records"]:
        if row["id"] == record_id:
            old = row.setdefault("generated", row["canonical"])
            row["canonical"] = new
    path.write_text(json.dumps(registry))
    for name in ("world_summary.json", "world_lore.json") if everywhere else ():
        target = Path(world) / name
        target.write_text(target.read_text().replace(old, new))


def book_with(world, title, *texts):
    book = update_manuscript(world, {"action": "create_book", "title": title})["book"]["id"]
    files = []
    for index, text in enumerate(texts):
        update_manuscript(world, {"action": "create_chapter", "book": book, "title": f"Part {index + 1}"})
        row = next(b for b in list_manuscript(world)["books"] if b["id"] == book)["chapters"][-1]
        save_chapter(world, book, row["file"], text)
        files.append(row["file"])
    return book, files


@pytest.fixture
def world(tmp_path):
    from tests.professionalization_world import build_professionalization_world
    world = str(build_professionalization_world(tmp_path))
    rename(world, "C1", "Saltmere")
    return world


def test_capitals_possessives_line_breaks_and_figure_paths():
    pairs = [{"old": "Grey Hills", "new": "Ashen Downs"}, {"old": "Grey", "new": "Ash"},
             {"old": "Westhaven", "new": "Saltmere"}]
    text = ("Westhaven's walls. WESTHAVEN! the westhaven road. The Grey\nHills rose over Grey.\n"
            "![[renders/manuscript/figures/westhaven-400km.png|Westhaven and around]]\n"
            "<!-- atlas:note id=Westhaven -->")
    hits = chapter_hits(text, pairs)
    rows = [(hit["text"], hit["replacement"], hit["written"]) for hit in hits]
    assert rows == [("Westhaven", "Saltmere", "exact"), ("WESTHAVEN", "SALTMERE", "upper"),
                    ("westhaven", "saltmere", "lower"), ("Grey\nHills", "Ashen Downs", "exact"),
                    ("Grey", "Ash", "exact"), ("Westhaven", "Saltmere", "exact")]
    # The last is the caption; the file name and the editor's mark are left alone.
    assert text[hits[-1]["start"] - 1] == "|"


def test_review_lists_every_book_and_holds_back_what_needs_the_author(world):
    first, files = book_with(world, "The Salt Road", "They reached Westhaven at dusk. “Westhaven,” she said.\n",
                             "the westhaven road ran on.\n")
    second, _ = book_with(world, "Second Tide", "Westhaven again.\n")
    review = update_manuscript(world, {"action": "rename_review"})["review"]
    rows = review["occurrences"]
    assert {row["book"] for row in rows} == {first, second} and review["total"] == 4
    assert [row["dialogue"] for row in rows if row["book"] == first][:2] == [False, True]
    lower = next(row for row in rows if row["text"] == "westhaven")
    assert lower["checked"] is False and lower["hold"] == "lower"
    assert sum(row["checked"] for row in rows) == 3
    assert review["versions"][first][files[0]]


def test_a_name_another_place_still_has_starts_unticked(tmp_path):
    from tests.professionalization_world import build_professionalization_world
    world = str(build_professionalization_world(tmp_path))
    rename(world, "C1", "Saltmere", everywhere=False)
    book_with(world, "The Salt Road", "Westhaven at dusk.\n")
    rows = update_manuscript(world, {"action": "rename_review"})["review"]["occurrences"]
    assert [(row["checked"], row["hold"]) for row in rows] == [(False, "shared")]


def test_apply_writes_every_book_with_history_and_one_undo_puts_all_back(world):
    first, files = book_with(world, "The Salt Road", "Westhaven at dusk; Westhaven's gulls.\n")
    second, others = book_with(world, "Second Tide", "WESTHAVEN again.\n")
    review = update_manuscript(world, {"action": "rename_review"})["review"]
    accept = {}
    for row in review["occurrences"]:
        if row["checked"] and row["start"] != 0 or row["book"] == second:
            accept.setdefault(row["book"], {}).setdefault(row["chapter"], []).append(row["start"])
    done = update_manuscript(world, {"action": "rename_apply", "accept": accept,
                                     "versions": review["versions"]})["renamed"]
    assert done["replaced"] == 2 and done["books"] == 2 and done["undo"]
    assert read_chapter(world, first, files[0])["markdown"] == "Westhaven at dusk; Saltmere's gulls.\n"
    assert read_chapter(world, second, others[0])["markdown"] == "SALTMERE again.\n"
    assert read_chapter(world, first, files[0])["history"]
    update_manuscript(world, {"action": "rename_undo"})
    assert read_chapter(world, first, files[0])["markdown"] == "Westhaven at dusk; Westhaven's gulls.\n"
    assert read_chapter(world, second, others[0])["markdown"] == "WESTHAVEN again.\n"
    with pytest.raises(ManuscriptError):
        update_manuscript(world, {"action": "rename_undo"})


def test_a_chapter_changed_since_the_review_refuses_the_whole_batch(world):
    first, files = book_with(world, "The Salt Road", "Westhaven.\n", "Westhaven too.\n")
    review = update_manuscript(world, {"action": "rename_review"})["review"]
    accept = {first: {row["chapter"]: [row["start"]] for row in review["occurrences"]}}
    save_chapter(world, first, files[1], "Westhaven, rewritten.\n")
    with pytest.raises(ManuscriptConflict):
        update_manuscript(world, {"action": "rename_apply", "accept": accept, "versions": review["versions"]})
    assert read_chapter(world, first, files[0])["markdown"] == "Westhaven.\n"


def test_a_scene_set_in_a_past_year_starts_unticked(world):
    first, files = book_with(world, "The Salt Road", "<!-- atlas:scene id=s1 -->\nWesthaven of old.\n")
    from world.manuscript.storage import _book_dir, _load_manifest, _save_manifest
    book_dir = _book_dir(world, first)
    manifest = _load_manifest(book_dir)
    manifest["chapters"][0]["scenes"] = [{"id": "s1", "year": -40}]
    _save_manifest(book_dir, manifest)
    rows = update_manuscript(world, {"action": "rename_review"})["review"]["occurrences"]
    assert rows[0]["year"] == -40 and rows[0]["checked"] is False and rows[0]["hold"] == "year"


def test_the_review_groups_by_name_and_sends_only_ticked_starts():
    import shutil
    import subprocess
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    module = Path(__file__).resolve().parents[1] / "web" / "continuity-review.js"
    rows = [{"old": "A", "new": "B", "book": "b1", "book_title": "One", "chapter": "c1", "chapter_title": "I", "start": 4},
            {"old": "A", "new": "B", "book": "b2", "book_title": "Two", "chapter": "c1", "chapter_title": "I", "start": 9},
            {"old": "C", "new": "D", "book": "b1", "book_title": "One", "chapter": "c1", "chapter_title": "I", "start": 1}]
    script = (f"const m=require({json.dumps(str(module))});const rows={json.dumps(rows)};"
              "const ticked=new Map([['b1\\u0000c1\\u00004',true],['b2\\u0000c1\\u00009',false],['b1\\u0000c1\\u00001',true]]);"
              "process.stdout.write(JSON.stringify({groups:m.groupOccurrences(rows).map(g=>[g.old,g.count,g.chapters.length]),"
              "accept:m.acceptedStarts(rows,ticked)}));")
    out = json.loads(subprocess.run([node, "-e", script], capture_output=True, text=True, check=True).stdout)
    assert out["groups"] == [["A", 2, 2], ["C", 1, 1]]
    assert out["accept"] == {"b1": {"c1": [4, 1]}}
