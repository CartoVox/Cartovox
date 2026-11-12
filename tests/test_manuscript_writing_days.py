"""The Plan tab's writing days: the weekdays an author writes on share out
the words still to write, and a day off never breaks a streak."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from world.manuscript import create_book, update_manuscript
from world.manuscript.base import ManuscriptError

ROOT = Path(__file__).resolve().parents[1]
NODE = shutil.which("node")


def _world(tmp_path: Path) -> str:
    world = tmp_path / "world"
    (world / "codex").mkdir(parents=True)
    (world / "world_summary.json").write_text('{"name": "Test"}', encoding="utf-8")
    (world / "world_lore.json").write_text('{"realms": []}', encoding="utf-8")
    return str(world)


def _node(script: str):
    return json.loads(subprocess.run([NODE, "-e", script], capture_output=True, text=True, check=True).stdout)


# --------------------------------------------------------------------------
# Writing days
# --------------------------------------------------------------------------

def test_writing_days_save_with_the_goals_and_refuse_an_empty_week(tmp_path):
    world = _world(tmp_path)
    create_book(world, "Book")
    listing = update_manuscript(world, {"action": "set_goal", "book": "Book", "deadline": "2027-03-01"})
    # Every day is a writing day until the author says otherwise.
    assert listing["book"]["goals"]["writing_days"] == [0, 1, 2, 3, 4, 5, 6]
    listing = update_manuscript(world, {"action": "set_goal", "book": "Book", "writing_days": [4, 0, 2, 9, "x"]})
    goals = listing["book"]["goals"]
    assert goals["writing_days"] == [0, 2, 4]
    # The other goals are left as they were.
    assert goals["deadline"] == "2027-03-01"
    with pytest.raises(ManuscriptError):
        update_manuscript(world, {"action": "set_goal", "book": "Book", "writing_days": []})


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_book_pace_shares_the_words_over_the_writing_days_only():
    script = f"""
        const Text = require({json.dumps((ROOT / 'web' / 'manuscript-text.js').as_posix())});
        globalThis.AtlasManuscriptText = Text;
        const Tools = require({json.dumps((ROOT / 'web' / 'manuscript-tools.js').as_posix())});
        // 2027-01-04 is a Monday; the fortnight to the 17th holds ten weekdays.
        const base = {{ words: 0, target: 10000, deadline: '2027-01-17', today: '2027-01-04' }};
        process.stdout.write(JSON.stringify([
          Tools.bookPace(base),
          Tools.bookPace({{ ...base, writingDays: [0, 1, 2, 3, 4] }}),
          Tools.bookPace({{ ...base, today: '2027-01-16', writingDays: [0, 1, 2, 3, 4] }}),
          Tools.bookPace({{ ...base, writingDays: [] }}),
        ]));
    """
    every, weekdays, weekend, none = _node(script)
    assert (every["days"], every["perDay"], every["everyDay"]) == (14, 715, True)
    assert (weekdays["days"], weekdays["perDay"], weekdays["everyDay"]) == (10, 1000, False)
    # Only the weekend is left and the author does not write at weekends.
    assert weekend["noDays"] and weekend["perDay"] is None and not weekend["late"]
    # No days chosen reads as every day, never as a book that cannot be written.
    assert none["days"] == 14


