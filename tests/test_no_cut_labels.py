"""No label in the page ends in an ellipsis.

The author reads a trailing "..." on a button or an option as words that have
been cut off (2026-10-02). A label says what its control does without one;
only live progress ("Saving...", "Loading the brief...") may trail off, and
only while it is happening. The browser journey test_no_clipped_text.py
checks what is on screen; this checks the markup every build starts from,
so the unit suite catches a new "Export..." before a browser ever opens.
"""

from __future__ import annotations

from html.parser import HTMLParser
from pathlib import Path

from scripts.runtime_markup import workspace_markup

ROOT = Path(__file__).resolve().parents[1]
INDEX = ROOT / "web" / "index.html"

#: Elements whose words are a label.
LABELS = {"button", "summary", "option", "a", "label", "legend", "h1", "h2",
          "h3", "h4", "h5", "h6"}
ROLES = {"button", "menuitem", "tab", "option", "link"}
VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link",
        "meta", "source", "track", "wbr"}


def _progress(text: str) -> bool:
    """Live progress opens with what is happening: "Loading...", "Reading
    the saved plates...". A label opens with what to do."""
    first = text.split()[0].lower().rstrip("….") if text.split() else ""
    return first.endswith("ing")


class _Labels(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.stack: list[tuple[str, dict, list[str]]] = []
        self.found: list[tuple[int, str, str]] = []

    def handle_starttag(self, tag, attrs):
        if tag in VOID:
            return
        self.stack.append((tag, dict(attrs), []))

    def handle_endtag(self, tag):
        while self.stack:
            name, attrs, parts = self.stack.pop()
            text = " ".join("".join(parts).split())
            live = attrs.get("aria-live") or attrs.get("role") in {"status", "alert"}
            # A live part of a label ("Working out what these change...")
            # is progress, not the label's words.
            if self.stack and not live:
                self.stack[-1][2].append("".join(parts))
            is_label = name in LABELS or attrs.get("role") in ROLES
            if (is_label and not live and text.endswith(("…", "..."))
                    and not _progress(text)):
                self.found.append((self.getpos()[0], name, text))
            if name == tag:
                break

    def handle_data(self, data):
        if self.stack:
            self.stack[-1][2].append(data)


def test_no_label_in_the_page_ends_in_an_ellipsis():
    parser = _Labels()
    parser.feed(workspace_markup(ROOT))
    assert not parser.found, (
        "A trailing ellipsis reads as cut-off text. Say the label without "
        "it:\n" + "\n".join(f"  line {line}: <{tag}> {text!r}"
                             for line, tag, text in parser.found))


def test_no_label_on_the_standalone_pages_ends_in_an_ellipsis():
    """The scene, city and settings pages are their own documents, so the
    workspace markup above never read them ("Blank city..." shipped)."""
    found = []
    for page in sorted((ROOT / "web").glob("*.html")):
        if page == INDEX:
            continue
        parser = _Labels()
        parser.feed(page.read_text(encoding="utf-8"))
        found += [f"  {page.name} line {line}: <{tag}> {text!r}"
                  for line, tag, text in parser.found]
    assert not found, "A trailing ellipsis reads as cut-off text:\n" + "\n".join(found)
