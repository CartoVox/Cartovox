"""The Session log: words per day for every book, a streak across them and
the hours of the day the words are written in."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from world.manuscript import create_book, create_chapter, update_manuscript
from world.manuscript.base import ManuscriptError
from world.manuscript.storage import normalise_goals

ROOT = Path(__file__).resolve().parents[1]
NODE = shutil.which("node")


def test_each_record_adds_its_words_to_the_hour_they_were_written_in(tmp_path):
    world = tmp_path / "world"
    (world / "codex").mkdir(parents=True)
    (world / "world_summary.json").write_text('{"name": "Test"}', encoding="utf-8")
    create_book(str(world), "Book")
    create_chapter(str(world), "Book", "One", markdown="Words.\n")

    def log(**command):
        return update_manuscript(str(world), {"book": "Book", "action": "log_words", **command})["goals"]

    goals = log(date="2026-11-10", words=300, hours={"21": 300})
    goals = log(date="2026-11-11", words=120, hours={"7": 100, "21": 20})
    assert goals["log"] == {"2026-11-10": 300, "2026-11-11": 120}
    assert goals["hours"][21] == 320 and goals["hours"][7] == 100 and sum(goals["hours"]) == 420
    assert log(date="2026-11-11", words=150)["hours"][21] == 320
    with pytest.raises(ManuscriptError):
        log(date="2026-11-11", words=10, hours={"24": 5})
    assert normalise_goals({"hours": [1] * 23})["hours"] == [0] * 24


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_the_log_counts_every_book_and_unsaved_words_this_sitting():
    books = [
        {"id": "a", "title": "A", "goals": {"log": {"2026-11-09": 50, "2026-11-10": 100}, "hours": [0] * 21 + [150, 0, 0]}},
        {"id": "b", "title": "B", "goals": {"log": {"2026-11-08": 10, "2026-11-10": 5}}},
    ]
    script = f"""
        const T = require({json.dumps((ROOT / 'web' / 'manuscript-tools.js').as_posix())});
        const books = {json.dumps(books)};
        const saved = T.sessionLog(books, '2026-11-11', {{ days: 4 }});
        const live = T.sessionLog(books, '2026-11-11', {{ days: 4, pending: {{ book: 'b', words: 40, hours: {{ 9: 40 }} }} }});
        console.log(JSON.stringify({{ saved, live }}));
    """
    out = json.loads(subprocess.run([NODE, "-e", script], capture_output=True, text=True, check=True).stdout)
    saved, live = out["saved"], out["live"]
    assert [day["date"] for day in saved["days"]] == ["2026-11-11", "2026-11-10", "2026-11-09", "2026-11-08"]
    assert [day["books"] for day in saved["days"]] == [[0, 0], [100, 5], [50, 0], [0, 10]]
    # Not written today yet: the run up to yesterday still counts.
    assert saved["streak"] == 3 and live["streak"] == 4
    assert live["days"][0]["total"] == 40 and live["hours"][9] == 40 and live["hours"][21] == 150
