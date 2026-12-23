"""Find interface text that is cut off, so no button or option ever is.

The author's rule (2026-10-02): no text in CartoVox is ever cut off -- not in
a button, a menu, an option, a tab or a heading. Make the control larger or
shorten the words; never hide the overflow. A trailing "..." on a label reads
as cut off too, so a label never ends in one; only live progress ("Saving...")
may, while it is happening.

`SCAN` runs in the page and returns one row per clipped control. It measures
the laid-out text itself (range rectangles of every visible text node), not
the box, so it sees:

* text spilling out of its own control (`overflow: visible` but too long),
* text cut by an ancestor that hides overflow (an ellipsis, a line clamp, a
  fixed-height pill, a drawer narrower than its label),
* text pushed past the edge of the window,
* a select whose chosen option is wider than the select can show,
  unless the select wraps that option onto more lines and nothing spills,
* and, separately, a label that ends in an ellipsis.

Text that is wholly outside a clipping box is not *cut*, it is scrolled away
or folded (a closed drawer, a list scrolled past), and is not reported. Text
the author typed (a world's name on a card) may be shortened only where the
whole of it is one hover away; those are listed in `USER_TEXT` and reported
apart rather than as failures.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

#: Everything the rule covers: buttons and link-buttons, disclosure summaries,
#: selects, tabs, chips and pills, labels, menu items and headings.
CANDIDATES = ", ".join((
    "button", "a", "[role=button]", "[role=link]", "summary", "select",
    "input[type=button]", "input[type=submit]", "[role=tab]",
    "[role=menuitem]", "[role=menuitemradio]", "[role=menuitemcheckbox]",
    "[role=option]", "[role=radio]", "[role=switch]", "label", "legend",
    "h1", "h2", "h3", "h4", "h5", "h6", "[class*=chip]", "[class*=pill]",
    "[class*=badge]", "[class*=tab-btn]", "[class*=stamp]", "dt", "th",
    ".eyebrow",
))

#: User-authored text that may be shortened because the whole of it is one
#: hover away (the element carries it in a tooltip or an accessible name).
#: selector -> why. Matching rows are reported apart, never as failures.
USER_TEXT: dict[str, str] = {}

#: The in-page measurement, kept as JavaScript beside this file.
SCAN = (Path(__file__).with_name("clipped_text.js")).read_text(encoding="utf-8")


def scan(page: Any, also: str = "") -> list[dict[str, Any]]:
    """Every clipped control on screen now (and every element `also` names)."""
    candidates = f"{CANDIDATES}, {also}" if also else CANDIDATES
    return page.evaluate(SCAN, {"candidates": candidates,
                                "userText": list(USER_TEXT)})


def format_rows(rows: list[dict[str, Any]]) -> str:
    return "\n".join(
        f"  [{row.get('viewport', '?')}/{row.get('theme', '?')}/"
        f"{row.get('surface', '?')}] {row['selector']} :: {row['text']!r} "
        f"-- {', '.join(row['problems'])} ({row['width']}x{row['height']})"
        for row in rows)
