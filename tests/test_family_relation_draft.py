"""The family relation dialog keeps its choices, by world, until saved or cleared."""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE = (ROOT / "web" / "family-chart.js").read_text(encoding="utf-8")


def test_escape_keeps_the_family_relation_choices_by_world():
    assert "cartovox:family-unsaved" in SOURCE
    assert "editor.onclose = () => editor.remove();" not in SOURCE
    assert "keep(draftId, snapshot())" in SOURCE
    assert "kept()[world]" in SOURCE
    assert "editor.dataset.cleared" in SOURCE
