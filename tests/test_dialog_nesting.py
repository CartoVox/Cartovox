"""No dialog in the app's pages sits inside another dialog.

A dialog left unclosed swallows every dialog written after it: while the
outer one is closed it is display:none, so the inner ones open as invisible
0x0 boxes. The Token & medallion composer, Project review, Find places and
Saved views all sat inside the linked-world dossier this way.
"""

from html.parser import HTMLParser
from pathlib import Path

import pytest

WEB = Path(__file__).resolve().parents[1] / "web"


class _Dialogs(HTMLParser):
    def __init__(self):
        super().__init__()
        self.open = []
        self.nested = []

    def handle_starttag(self, tag, attrs):
        if tag == "dialog":
            name = dict(attrs).get("id") or "?"
            if self.open:
                self.nested.append(f"{name} inside {self.open[-1]}")
            self.open.append(name)

    def handle_endtag(self, tag):
        if tag == "dialog" and self.open:
            self.open.pop()


@pytest.mark.parametrize("page", sorted(path.name for path in WEB.glob("*.html")))
def test_every_dialog_is_closed_before_the_next_opens(page):
    parser = _Dialogs()
    parser.feed((WEB / page).read_text(encoding="utf-8"))
    assert parser.nested == []
    assert parser.open == []
