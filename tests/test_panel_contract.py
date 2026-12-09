"""The panel anatomy contract (design audit 2026-10-01).

"App settings and Layout share concerns but different presentation
contracts. One opens a centered modal, the other a right drawer; tool panels
float on the left ... Similar settings/actions require different habits for
opening, closing and restoring context." The geometry stays different on
purpose -- a drawer for contextual tools, a dialog for a bounded decision --
but every panel now has the same anatomy:

1. A title row first: the title on the left, the close control last on the
   right.
2. One close control in that row, a `<button type="button">` drawn as the
   same x, marked `data-panel-close`, whose accessible name is
   "Close <what this panel is>". Never a bare "Close" (a screen reader user
   hears "Close, button" with no idea of what), never "Hide ...", never
   "Close the ...".
3. Escape closes and gives focus back to whatever opened the panel. Modals
   get this from modal-focus.js (or declare `data-modal-escape="own"` and do
   it themselves); floating panels (`data-panel="floating"`) get it from the
   same module; App settings, Layout and the welcome do it themselves. The
   browser half is tests/e2e/test_panel_contract_flow.py.
4. A panel that reports what its actions did says it in one place: a
   `role="status"` line marked `data-panel-status`, at the bottom -- the
   last thing in its body, or in its foot -- never between the title and
   the work.

Every panel and dialog in the shipped page is checked, plus the ones the
shell builds in script (Layout, the place drawer, the map mosaic).
"""
from __future__ import annotations

import re
from html.parser import HTMLParser
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"
from scripts.runtime_markup import workspace_markup
INDEX = workspace_markup(WEB.parent)
SHELL = (WEB / "dashboard-shell.js").read_text(encoding="utf-8")
MODAL_FOCUS = (WEB / "modal-focus.js").read_text(encoding="utf-8")

VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link",
        "meta", "param", "source", "track", "wbr"}

#: Panels whose Escape is their own module's, and why.
OWN_ESCAPE = {
    "world-context-panel": "world-workspace.js closes and refocuses its rail button",
    "generated-map-library": "world-workspace.js lets search clear first, then closes",
    "world-planet": "world-panel-manager.js closes and refocuses Appearance",
    "app-settings": "app-settings.js closes and refocuses its launcher",
    "title-welcome": "title-screen.js: Esc closes the welcome first, then goes to the Library",
    "world-canvas": "Escape cancels a stroke before it closes the canvas",
    "import-viewer": "Escape cancels a trace before it closes the reading",
    "nation-pin-modal": "Escape drops a pin in progress first",
    "build-workbench": "build-workbench.js closes and returns to the build",
    "text-input-modal": "dialogs.js manages the shared confirmation itself",
    "gallery-lightbox": "a native <dialog>: the browser closes it and returns focus",
    "custom-theme-picker": "app-settings.js closes the picker and keeps the dialog",
    "import-mosaic": "Escape is refused while a mosaic is being read",
    "title-screen": "title-screen.js: Esc goes to the Library, as its close does",
    "whats-new-modal": "whats-new.js closes the tour and restores focus to its opener",
}

#: A close control whose name is not "Close ...", and why.
NAMED_OTHERWISE = {
    "text-input-modal": "Cancel",  # the x of a question is its Cancel
}

#: Panels that report what their own actions did, and where.
STATUS = {
    "app-settings": "app-settings-status",
    "atlas-pdf-modal": "atlas-pdf-status",
    "vector-map-modal": "vector-map-status",
    "print-stl-modal": "print-stl-plan",
    "hexcrawl-modal": "hexcrawl-plan",
    "nation-pin-modal": "nation-pin-status",
    "erosion-lab-panel": "erosion-status",
    # What a rename, a colour or a staged nation edit did (nations.js).
    "nations-panel": "nations-status",
    # What a drawn, painted, merged or hidden region did (regions-panel.js).
    "regions-panel": "regions-status",
    # Measuring, or why the facts could not be read (world-facts.js).
    "world-facts-panel": "world-facts-status",
    # Reading the coasts, a try, or a rebuild started (coast-lab.js).
    "coast-lab-panel": "coast-lab-status",
    # A played event, what keeping it wrote (cataclysm-lab.js).
    "cataclysm-lab-panel": "cataclysm-status",
    "home-fate-panel": "home-fate-status",
    # A generation started, a map deleted (continent-maps.js).
    "continents-panel": "continents-status",
    # A Photoshop file's layers: which part is missing or moved (import-workshop.js).
    "import-psd-modal": "import-psd-status",
}

FLOATING = {
    "cell-inspector", "erosion-lab-panel", "director-audit-panel",
    "climate-lab-panel", "weather-year-panel", "lore-overlay-panel",
    "lore-feature-card", "deposits-panel", "region-explorer",
    "planet-advisor-panel", "nations-panel", "world-facts-panel",
    "coast-lab-panel", "continents-panel", "regions-panel", "cataclysm-lab-panel",
    "home-fate-panel",
}

#: Dialogs outside the contract, and why.
EXEMPT = {
    "atlas-startup-error": "a startup failure has one way on, Reload; there "
                           "is nothing behind it to close back to",
}

#: Panels whose insides are drawn by a script; their markup is read there.
SCRIPTED = {"import-mosaic": "import-mosaic.js", "place-canon-drawer": "place-canon.js",
            "sky-observatory": "sky-observatory.js"}


class Node:
    def __init__(self, tag, attrs, parent):
        self.tag, self.attrs, self.parent = tag, attrs, parent
        self.children = []
        self.text = ""

    def classes(self):
        return set((self.attrs.get("class") or "").split())

    def walk(self):
        yield self
        for child in self.children:
            yield from child.walk()

    def full_text(self):
        return re.sub(r"\s+", " ", self.text + " ".join(
            child.full_text() for child in self.children)).strip()


class Tree(HTMLParser):
    def __init__(self, markup):
        super().__init__(convert_charrefs=True)
        self.root = Node("#root", {}, None)
        self.stack = [self.root]
        self.feed(markup)

    def handle_starttag(self, tag, attrs):
        node = Node(tag, dict(attrs), self.stack[-1])
        self.stack[-1].children.append(node)
        if tag not in VOID:
            self.stack.append(node)

    def handle_startendtag(self, tag, attrs):
        node = Node(tag, dict(attrs), self.stack[-1])
        self.stack[-1].children.append(node)

    def handle_endtag(self, tag):
        for index in range(len(self.stack) - 1, 0, -1):
            if self.stack[index].tag == tag:
                del self.stack[index:]
                return

    def handle_data(self, data):
        self.stack[-1].text += data


def _panels():
    tree = Tree(INDEX)
    found = {}
    for node in tree.root.walk():
        identifier = node.attrs.get("id")
        if not identifier:
            continue
        if node.attrs.get("role") == "dialog" or node.tag == "dialog" \
                or node.attrs.get("data-panel") in {"floating", "ambient"}:
            found[identifier] = node
    for identifier in EXEMPT:
        found.pop(identifier, None)
    return found


PANELS = _panels()
CLOSE_NAME = re.compile(r"^Close (?!the\b)[A-Za-z0-9]")


def _close_controls(panel):
    return [node for node in panel.walk() if "data-panel-close" in node.attrs]


def _title_row(panel, close):
    """The row the close sits in: its nearest ancestor that also holds the
    panel's title."""
    row = close.parent
    while row is not panel and row is not None:
        if any(node.tag in {"h1", "h2", "h3", "h4", "strong", "b"}
               or "eyebrow" in node.classes()
               or "custom-theme-picker-title" in node.classes()
               for node in row.walk() if node is not close):
            return row
        row = row.parent
    return None


def _first_element(panel):
    """The panel's first child, looking through a single content wrapper."""
    first = panel.children[0] if panel.children else None
    if first is not None and first.classes() & {"modal-content"}:
        first = first.children[0] if first.children else None
    return first


def test_no_dialog_is_written_inside_another():
    """A dialog missing its end tag swallows every dialog after it.

    The series cross-link dialog once lost its `</dialog>`; the token
    composer, project review, the place finder and saved map views then sat
    inside a closed dialog, so `showModal()` opened them with no box at all.
    """
    nested = [
        f"{node.attrs.get('id')} inside {parent.attrs.get('id')}"
        for parent in Tree(INDEX).root.walk() if parent.tag == "dialog"
        for node in parent.walk() if node is not parent and node.tag == "dialog"
    ]
    assert not nested, nested


def test_no_dialog_is_written_inside_another():
    """A dialog left open in the markup swallows every dialog after it.

    The token composer went in before the linked-world dossier's closing
    tag, so Find places, Saved views, Project review and the composer sat
    inside a dialog that is never shown: their buttons opened nothing.
    """
    nested = []
    for node in Tree(INDEX).root.walk():
        if node.tag != "dialog":
            continue
        up = node.parent
        while up is not None and up.tag != "dialog":
            up = up.parent
        if up is not None:
            nested.append(f"{node.attrs.get('id')} inside {up.attrs.get('id')}")
    assert nested == []
