"""The command palette: what it lists, how it groups, what it calls things."""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PALETTE = (ROOT / "web" / "atlas-command.js").read_text(encoding="utf-8")
REDESIGN = (ROOT / "web" / "redesign.css").read_text(encoding="utf-8")


def test_a_controls_name_never_carries_the_hint_mark():
    """The hint layer appends an "i" button to labels; the palette once read
    it as part of the name ("Remains visible in later erasi")."""
    assert "function plainCaption" in PALETTE
    assert ".hint-mark, .ui-tip" in PALETTE
    assert PALETTE.count("plainCaption(") >= 3


def test_results_are_grouped_once_each_in_order_of_best_match():
    body = PALETTE[PALETTE.index("function render()"):PALETTE.index("function paintCursor()")]
    assert "order.indexOf(groupOf(a)) - order.indexOf(groupOf(b))" in body
    assert "rank || b.value - a.value" in body


def test_the_name_keeps_its_share_of_the_row_and_the_hint_is_the_one_shortened():
    row = re.search(r"\.cmdk-row \{([^}]*)\}", REDESIGN).group(1)
    assert "grid-template-columns: minmax(0, 1.15fr) minmax(0, 1fr)" in row
    hint = re.search(r"\.cmdk-hint \{([^}]*)\}", REDESIGN).group(1)
    assert "text-overflow: ellipsis" in hint and "max-width" not in hint
    assert ".cmdk-hint { max-width" not in REDESIGN
