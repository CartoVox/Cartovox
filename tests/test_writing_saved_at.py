"""A damaged chapter time must not stop the Library reading last saved."""

from __future__ import annotations

import json
from pathlib import Path

from world.manager import _writing_saved_at


def _book(world: Path, payload: dict) -> None:
    folder = world / "codex" / "novels" / "Book"
    folder.mkdir(parents=True)
    (folder / "manuscript.json").write_text(json.dumps(payload), encoding="utf-8")


def test_a_damaged_writing_time_is_skipped(tmp_path):
    world = tmp_path / "w"
    world.mkdir()
    _book(world, {"updated_at": float("nan"), "chapters": [
        {"updated_at": float("inf")},
        {"updated_at": float("-inf")},
        {"updated_at": 1_700_000_000},
    ]})
    assert _writing_saved_at(str(world)) == 1_700_000_000


def test_only_damaged_writing_times_count_as_none(tmp_path):
    world = tmp_path / "w"
    world.mkdir()
    _book(world, {"updated_at": float("nan"), "chapters": [{"updated_at": float("inf")}]})
    assert _writing_saved_at(str(world)) == 0
