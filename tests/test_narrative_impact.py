"""Old names in the books (F-7 narrative impact review)."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from world.manuscript import update_manuscript
from world.manuscript.impact import renamed, review


def rename(world, record_id, new):
    path = Path(world) / "name_registry.json"
    registry = json.loads(path.read_text())
    for row in registry["records"]:
        if row["id"] == record_id:
            row.setdefault("generated", row["canonical"])
            row["canonical"] = new
    path.write_text(json.dumps(registry))


def test_a_chapter_that_still_says_the_old_name_is_found_and_changed_with_history(tmp_path):
    from tests.professionalization_world import build_professionalization_world
    world = str(build_professionalization_world(tmp_path))
    rename(world, "C1", "Saltmere")
    assert [(row["old"], row["new"]) for row in renamed(world)] == [("Westhaven", "Saltmere")]
    book = update_manuscript(world, {"action": "create_book", "title": "The Salt Road"})["book"]["id"]
    update_manuscript(world, {"action": "create_chapter", "book": book, "title": "Arrival"})
    from world.manuscript import list_manuscript, save_chapter, read_chapter
    first = list_manuscript(world)["books"][0]["chapters"][0]["file"]
    save_chapter(world, book, first, "They reached Westhaven at dusk. Westhavens are rare; WESTHAVEN too.\n"
                                     "In Westhaven the gulls were loud.\n")
    found = review(world)
    assert found["chapters"] == 1 and found["found"][0]["count"] == 2        # whole words, as written
    assert "reached Westhaven at dusk" in found["found"][0]["snippets"][0]
    done = update_manuscript(world, {"action": "replace_book", "book": book, "find": "Westhaven", "replace": "Saltmere",
                                     "case": True, "whole": True, "chapters": [first]})
    assert done["replaced"]["replaced"] == 2
    text = read_chapter(world, book, first)["markdown"]
    assert "reached Saltmere at dusk" in text and "Westhavens" in text and "WESTHAVEN" in text
    assert read_chapter(world, book, first)["history"]
    assert update_manuscript(world, {"action": "impact_review"})["impact"]["found"] == []


def test_the_browser_groups_hits_by_name_and_book():
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    module = Path(__file__).resolve().parents[1] / "web" / "narrative-impact.js"
    hits = [{"old": "A", "new": "B", "type": "", "book": "b1", "book_title": "One", "chapter": "c1", "chapter_title": "I",
             "count": 2, "snippets": ["x", "y"]},
            {"old": "A", "new": "B", "type": "", "book": "b1", "book_title": "One", "chapter": "c2", "chapter_title": "II",
             "count": 3, "snippets": ["z"]},
            {"old": "C", "new": "D", "type": "", "book": "b1", "book_title": "One", "chapter": "c1", "chapter_title": "I",
             "count": 1, "snippets": ["w"]}]
    script = f"""const m=require({json.dumps(str(module))});process.stdout.write(JSON.stringify(m.group({json.dumps(hits)})));"""
    rows = json.loads(subprocess.run([node, "-e", script], capture_output=True, text=True, check=True).stdout)
    assert [(row["old"], row["count"], len(row["chapters"])) for row in rows] == [("A", 5, 2), ("C", 1, 1)]
    assert rows[0]["snippets"] == ["x", "y"]
