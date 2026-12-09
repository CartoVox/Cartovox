#!/usr/bin/env python3
"""Regenerate the UI/API contract manifests in tests/contracts/.

    python3 scripts/update_contracts.py            # rewrite the manifests
    python3 scripts/update_contracts.py --check    # exit 1 if any would change
    python3 scripts/update_contracts.py --from-legacy REF
                                                   # compare with the old
                                                   # hand tables at a git ref

Then review ``git diff tests/contracts/`` and commit it with the change that
caused it.

Why this exists
---------------
About a quarter of all commits had to hand-edit a contract table: a new
button meant a new line in a 600-entry dict, a new fetch meant bumping
``len(actions) == 216`` and a comment saying why, a catalog change meant
bumping ``MAP_CATALOG_SCHEMA_VERSION == 32``. Most of those lines say nothing
a reader of the source could not work out -- and two branches adding one line
each collided every time. The invariants the tables protect are worth
keeping; typing the derivable half of them by hand is not.

So the derivable half is generated here, into reviewable JSON (one entry per
line, sorted), and the judgement stays hand-written in
``tests/contracts/decisions.py``, which this script reads and never writes.

Inventory: what is derived and what is decided
----------------------------------------------
tests/test_world_surface_reachability.py (``HOME``, 600-odd entries)
    Derived: the set of World controls (``#tab-studio`` markup plus the two
    menus map-dock.js composes at boot) and each control's home, inferred
    from the nearest enclosing *declared panel* -- e.g. everything inside
    ``#render-studio`` is ``MODE:render``, everything inside
    ``#weather-year-panel`` is ``NESTED:btn-weather-year``.
    Decided (decisions.py ``WORLD``): which containers are panels and what
    home each confers; per-control homes the markup cannot show (a control
    the JS moves at boot, a library row that stays on screen); the mode ->
    trigger table; the roots NESTED may hang from. The CSS/JS layout
    assertions in that file are prose-backed judgement and stay there.

tests/test_create_surface_reachability.py (``BRIEF``/``DEEP_TIME``/
``COMPARE`` and the ``<= 147`` ceiling)
    Derived: Create's controls per tab with the same identity rules (id, the
    dispatch attributes, the valueless flags, canvases, focusable svgs), and
    each one's home by the same panel inference. The count the ceiling
    pinned is the number of lines; growth is the lines the diff adds.
    Decided (decisions.py ``CREATE``): panels, per-control homes, the mode
    triggers. The ceiling's prose -- why Create grew each time -- stays in
    the test as history, and "Brief is the biggest tab" stays an assertion.

tests/test_endpoint_contract.py (``len(actions) == N`` and the family sets)
    Derived: every server route with its owning service and side-effect class
    (world/endpoint_contract.py, which reads studio.py and
    studio_routes/registry.py), and the id of every literal call the app
    makes. Not which file makes it: that moves with every refactor of web/.
    Decided: the owner marker rules themselves (SERVICE_OWNER_RULES in
    world/endpoint_contract.py) and the spot checks on high-risk families,
    which state intent rather than restate the table.

tests/test_map_contract.py (``MAP_CATALOG_SCHEMA_VERSION == 32`` ...)
    Derived: the catalog and contract schema versions, every static view with
    its group and primary evidence class, and the evidence-class labels.
    Decided: everything else in that test -- it builds a catalog and checks
    the shape of what comes out, which is behaviour, not inventory.

tests/test_feature_preservation.py (``RENAMED``)
    Derived: nothing new about the v0.7.6 baseline, which was already a
    generated fixture (scripts/build_feature_surface.py --write-baseline).
    This script adds a ratchet beside it, public_surface.json: every control
    identity, storage key and bridge method the app exposes *today*, so a
    removal since v0.7.6 needs a reason too, not only a removal of something
    v0.7.6 had. A control with no id is identified by its visible label,
    which is how renaming a label comes to need a recorded reason.
    Decided: RENAMED (old -> new, reason) and RETIRED (identity -> reason)
    now live in decisions.py for every manifest at once;
    RETIRED_SINCE_BASELINE stays in scripts/build_feature_surface.py
    because the release gate discounts it from the baseline counts.

tests/e2e/control_manifest.py (``CRITICAL_CONTROLS``)
    Decided, all of it: each row states a journey's accessible name, action
    class, prerequisite and effect -- semantics nobody can read off markup.
    Not generated.

What the generator refuses to guess
-----------------------------------
* A new control with no declared panel around it and no per-control decision
  is written under ``needs_decision`` with the containers it sits in.
* An entry that was in the committed manifest and is gone from the source is
  written under ``needs_decision`` until RETIRED records why, or RENAMED
  records what it became and why.
Both fail the tests by name. Nothing is ever dropped silently.

Concurrent branches
-------------------
The manifests are a pure function of the source plus decisions.py, so after
a merge -- in either order -- re-running this absorbs both sides. They hold
no count lines on purpose: a count is the one line two branches adding
different controls would both change. Entries sorted next to each other can
still conflict; a conflicted manifest is read as the union of both sides
(so neither side's entries read as departures), and the rewrite resolves it.
A branch that still added lines to the old hand tables can be translated
with ``--from-legacy <its ref>``: it prints the decisions in those tables
that inference does not already reproduce, ready to paste into
decisions.py.

Equivalence when this replaced the hand tables (2026-10-01, ``--from-legacy``
against ae60725f): World 616 of 616 controls, 583 homes identical and 33 more
specific -- NESTED under the ``<details>`` in Render Studio that holds them
rather than a flat MODE:render, the same top-level surface either way;
Create 147 of 147 identical; 216 frontend calls, catalog schema 32 and
contract schema 2, and the seven evidence labels as the tests pinned them.
"""

from __future__ import annotations

import argparse
import ast
import importlib.util
import json
import re
import subprocess
import sys
from html.parser import HTMLParser
from pathlib import Path

from typing import Any, Iterable

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.runtime_markup import workspace_markup

CONTRACTS = ROOT / "tests" / "contracts"
DECISIONS_PATH = CONTRACTS / "decisions.py"
COMMAND = "python3 scripts/update_contracts.py"
NEEDS = "needs_decision"

PERSISTENT = "PERSISTENT"

MANIFESTS = {
    "world": CONTRACTS / "world_controls.json",
    "create": CONTRACTS / "create_controls.json",
    "endpoints": CONTRACTS / "endpoints.json",
    "maps": CONTRACTS / "map_catalog.json",
    "surface": CONTRACTS / "public_surface.json",
}


# ---------------------------------------------------------------------------
# Decisions
# ---------------------------------------------------------------------------

def load_decisions():
    """tests/contracts/decisions.py, the hand-written half. Never written."""
    spec = importlib.util.spec_from_file_location(
        "cartovox_contract_decisions", DECISIONS_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _retired_since_baseline() -> set[str]:
    from scripts.build_feature_surface import RETIRED_SINCE_BASELINE
    return {identity for group in RETIRED_SINCE_BASELINE.values()
            for identity in group}


def _aliases(identity: str) -> tuple[str, ...]:
    """A control's bare id in the World/Create tables is `id:<id>` in the
    public surface; one record covers both."""
    if identity.startswith("id:"):
        return identity, identity[3:]
    return identity, f"id:{identity}"


def recorded_departure(identity: str, present: set[str], decisions) -> str | None:
    """Why `identity` may leave a manifest, or None if nobody said."""
    for name in _aliases(identity):
        if name in decisions.RETIRED:
            return f"retired: {decisions.RETIRED[name]}"
        if name in _retired_since_baseline():
            return "retired since the v0.7.6 baseline"
        if name in decisions.RENAMED:
            new, _reason = decisions.RENAMED[name]
            if any(alias in present for alias in _aliases(new)):
                return f"renamed to {new}"
    return None


def _departures(previous_ids: Iterable[str], present: set[str], decisions,
                where: str) -> dict[str, str]:
    """Entries that were committed and are gone with no recorded reason."""
    needs = {}
    for identity in sorted(set(previous_ids) - present):
        if recorded_departure(identity, present, decisions):
            continue
        needs[identity] = (
            f"gone from {where} with no recorded reason: add it to RETIRED "
            "(identity -> why) or RENAMED (old -> (new, why)) in "
            "tests/contracts/decisions.py, then re-run "
            f"`{COMMAND}`")
    return needs


# ---------------------------------------------------------------------------
# Markup outline: the elements that enclose each control
# ---------------------------------------------------------------------------

VOID_TAGS = frozenset({
    "area", "base", "br", "col", "embed", "hr", "img", "input", "link",
    "meta", "param", "source", "track", "wbr"})


class _Outline(HTMLParser):
    """Records, for every start tag, the stack of elements open around it."""

    def __init__(self, text: str):
        super().__init__(convert_charrefs=True)
        self.stack: list[tuple[str, dict]] = []
        self.ancestors: dict[int, tuple[tuple[str, dict], ...]] = {}
        self._line_starts = [0] + [m.end() for m in re.finditer("\n", text)]
        self.feed(text)
        self.close()

    def _offset(self) -> int:
        line, column = self.getpos()
        return self._line_starts[line - 1] + column

    def handle_starttag(self, tag, attrs):
        self.ancestors[self._offset()] = tuple(self.stack)
        if tag not in VOID_TAGS:
            self.stack.append((tag, {k: v or "" for k, v in attrs}))

    def handle_startendtag(self, tag, attrs):
        self.ancestors[self._offset()] = tuple(self.stack)

    def handle_endtag(self, tag):
        for index in range(len(self.stack) - 1, -1, -1):
            if self.stack[index][0] == tag:
                del self.stack[index:]
                return


def _selectors(attrs: dict) -> list[str]:
    found = []
    if attrs.get("id"):
        found.append(f"#{attrs['id']}")
    found.extend(f".{name}" for name in attrs.get("class", "").split())
    return found


def _describe(ancestors) -> str:
    named = [sel for _tag, attrs in ancestors for sel in _selectors(attrs)[:1]]
    return " > ".join(named[-4:]) or "(top level)"


def _panel_selectors(ancestors, depth: int) -> list[str]:
    """The names a panel rule may use for the ancestor at `depth`: `#id`,
    `.class`, and `#parent > tag` -- the last for the one common container
    with no id or class of its own, a disclosure's <summary>."""
    tag, attrs = ancestors[depth]
    selectors = _selectors(attrs)
    parent_id = ancestors[depth - 1][1].get("id") if depth else None
    if parent_id:
        selectors.append(f"#{parent_id} > {tag}")
    return selectors


def selectors_in_use(sites: dict[str, Any]) -> set[str]:
    """Every panel name that encloses at least one control."""
    used: set[str] = set()
    for ancestors in sites.values():
        ancestors = tuple(ancestors or ())
        for depth in range(len(ancestors)):
            used.update(_panel_selectors(ancestors, depth))
    return used


def infer_home(identity: str, ancestors, rules: dict) -> tuple[str | None, str]:
    """(home, why) from a per-control decision or the nearest declared panel.

    Returns (None, where) when neither applies -- the caller records that as
    a decision still to make rather than guessing.
    """
    if identity in rules["controls"]:
        return rules["controls"][identity], "decided in decisions.py"
    ancestors = tuple(ancestors or ())
    for depth in range(len(ancestors) - 1, -1, -1):
        for selector in _panel_selectors(ancestors, depth):
            home = rules["panels"].get(selector)
            if home is None:
                continue
            if home == "NESTED":
                if not selector.startswith("#") or " " in selector:
                    raise ValueError(
                        f"panel {selector!r}: a bare NESTED needs an #id")
                home = f"NESTED:{selector[1:]}"
            return home, f"inside {selector}"
    return None, _describe(ancestors)


def _undecided(identity: str, where: str, table: str) -> str:
    return (f"no declared panel encloses it ({where}): add it to "
            f"{table}['controls'] or declare a panel in {table}['panels'] in "
            f"tests/contracts/decisions.py, then re-run `{COMMAND}`")


# ---------------------------------------------------------------------------
# World (#tab-studio)
# ---------------------------------------------------------------------------

def _index() -> str:
    return workspace_markup(ROOT)


def world_markup(index: str | None = None) -> str:
    index = index if index is not None else _index()
    start = index.index('<section id="tab-studio"')
    depth = 0
    for match in re.finditer(r"<(/?)section\b", index[start:]):
        depth += -1 if match.group(1) else 1
        if depth == 0:
            return index[start:start + match.end()]
    raise AssertionError("could not find the end of #tab-studio")


WORLD_TAGS = ("button", "select", "input", "details", "a")


def world_control_sites(markup: str | None = None) -> dict[str, Any]:
    """Every identified World control -> the elements enclosing it.

    The identity rules are the ones the hand table was written against: an
    id, else the first `data-ui-action|capability-task|layer`. The two menus
    map-dock.js composes around existing controls at boot have no markup, so
    they have no enclosing elements either (None).
    """
    markup = markup if markup is not None else world_markup()
    outline = _Outline(markup)
    dock = (ROOT / "web" / "map-dock.js").read_text(encoding="utf-8")
    sites: dict[str, Any] = {
        ident: None for ident in
        re.findall(r"menu\('[^']+', '(map-(?:view|tools)-menu)'\)", dock)}
    for tag in WORLD_TAGS:
        for match in re.finditer(rf"<{tag}\b[^>]*>", markup):
            element = match.group(0)
            ident = re.search(r'\bid="([\w-]+)"', element)
            if ident:
                name = ident.group(1)
            else:
                action = re.search(
                    r'data-(ui-action|capability-task|layer)="([\w-]+)"',
                    element)
                if not action:
                    continue
                name = f"{action.group(1)}:{action.group(2)}"
            sites.setdefault(name, outline.ancestors.get(match.start(), ()))
    return sites


# ---------------------------------------------------------------------------
# Create (#tab-explorer, #tab-history)
# ---------------------------------------------------------------------------

#: Create's two tabs, each bounded by the next section (these nest, so
#: matching `</section>` fails). Compare was a third until Delta V5; it is a
#: view of the brief tab's step 2 now, so its controls are the brief's.
CREATE_TABS = (("brief", "tab-explorer", "tab-history"),
               ("deep-time", "tab-history", "tab-studio"))

#: What counts as a stable identity. An id is the usual one; the rest are
#: attributes the app already dispatches on. Widening this list is how a
#: control stops being anonymous -- not by leaving it out of the manifest.
CREATE_IDENTITY = (
    r'\bid="([\w-]+)"',
    r'data-(ui-action)="([\w-]+)"',
    r'data-(capability-task)="([\w-]+)"',
    r'data-(checklist-shortcut)="([\w-]+)"',
    r'data-(director-map-tool)="([\w-]+)"',
    r'data-(open-tab)="([\w-]+)"',
    r'data-(desktop-open)="([\w-]+)"',
    # The living-world option uses the empty home-fate value.
    r'data-(home-fate)="([\w-]*)"',
    # Deep Time's era views (deep-time-viewer.js reads the value it names).
    r'data-(history-view)="([\w-]+)"',
    # Deep Time's event filters (deep-time-viewer.js reads the kind it names).
    r'data-(history-event-filter)="([\w-]+)"',
    # Create's "After a fall" segment (generation-runner.js reads the fate it
    # names; the empty value is the living world, the default).
    r'data-(home-fate)="([\w-]*)"',
)

#: Valueless dispatch attributes: flags, not values.
CREATE_IDENTITY_FLAGS = ("data-open-manual", "data-open-tracing-drafts",
                         "data-open-drawing-drafts", "data-settings-reset-all")

#: Canvases are here because two of Create's surfaces are drawn on rather
#: than clicked through -- the Deep Time mask and the director map.
CREATE_TAGS = ("button", "select", "input", "textarea", "details", "a",
               "canvas")


def create_tab_markup(start_id: str, end_id: str, index: str | None = None) -> str:
    index = index if index is not None else _index()
    return index[index.index(f'<section id="{start_id}"'):
                 index.index(f'<section id="{end_id}"')]


def create_identity_of(element: str) -> str | None:
    ident = re.search(CREATE_IDENTITY[0], element)
    if ident:
        return ident.group(1)
    for pattern in CREATE_IDENTITY[1:]:
        attr = re.search(pattern, element)
        if attr:
            if not attr.group(2):
                return attr.group(1)
            return f"{attr.group(1)}:{attr.group(2)}"
    for flag in CREATE_IDENTITY_FLAGS:
        if re.search(rf"\b{flag}\b", element):
            return flag.replace("data-", "", 1)
    return None


def create_control_elements(markup: str):
    """Every element an author can act on, as (tag, match).

    `svg` only when it takes focus: the director map is one, the couple of
    hundred decorative icons are not.
    """
    for tag in CREATE_TAGS:
        for match in re.finditer(rf"<{tag}\b[^>]*>", markup):
            yield tag, match
    for match in re.finditer(r"<svg\b[^>]*>", markup):
        if "tabindex" in match.group(0):
            yield "svg", match


def create_control_sites(markup: str) -> dict[str, Any]:
    outline = _Outline(markup)
    sites: dict[str, Any] = {}
    for _tag, match in create_control_elements(markup):
        name = create_identity_of(match.group(0))
        if name:
            sites.setdefault(name, outline.ancestors.get(match.start(), ()))
    return sites


# ---------------------------------------------------------------------------
# Manifest builders
# ---------------------------------------------------------------------------

# No counts are written: every entry is its own line, so a count that moved
# is already visible in the diff, and a count line would be the one line two
# branches adding different controls always both change -- a conflict on
# every concurrent merge for no information. The terminal report prints them.

def _homes(sites: dict[str, Any], rules: dict, table: str,
           previous: dict | None, decisions, where: str):
    homes, needs = {}, {}
    for identity in sorted(sites):
        home, why = infer_home(identity, sites[identity], rules)
        if home is None:
            needs[identity] = _undecided(identity, why, table)
        else:
            homes[identity] = home
    if previous is not None:
        needs.update(_departures(previous, set(sites), decisions, where))
    return homes, needs


def _committed(previous: dict | None, section: str, entries) -> set[str] | None:
    """What the committed manifest held in `section`: its entries, plus any
    departure still waiting for its reason (it stays a departure)."""
    if previous is None:
        return None
    ids = set(entries or ())
    ids |= {key.split("/", 1)[1]
            for key, message in previous.get(NEEDS, {}).items()
            if key.startswith(f"{section}/") and "gone from" in message}
    return ids


def _prefixed(section: str, needs: dict[str, str]) -> dict[str, str]:
    return {f"{section}/{key}": value for key, value in needs.items()}


def build_world(previous: dict | None = None, decisions=None) -> dict:
    decisions = decisions or load_decisions()
    sites = world_control_sites()
    prev = _committed(previous, "controls", (previous or {}).get("controls"))
    homes, needs = _homes(sites, decisions.WORLD, "WORLD", prev, decisions,
                          "the World markup")
    return {NEEDS: _prefixed("controls", needs), "controls": homes}


def build_create(previous: dict | None = None, decisions=None) -> dict:
    decisions = decisions or load_decisions()
    index = _index()
    tabs, needs = {}, {}
    for name, start_id, end_id in CREATE_TABS:
        sites = create_control_sites(create_tab_markup(start_id, end_id, index))
        prev = _committed(previous, name,
                          (previous or {}).get("tabs", {}).get(name))
        homes, tab_needs = _homes(sites, decisions.CREATE, "CREATE", prev,
                                  decisions, f"Create's {name} tab")
        tabs[name] = homes
        needs.update(_prefixed(name, tab_needs))
    return {NEEDS: needs, "tabs": tabs}


def build_endpoints(previous: dict | None = None, decisions=None) -> dict:
    decisions = decisions or load_decisions()
    from world.endpoint_contract import (endpoint_contracts,
                                         extract_frontend_actions)
    routes = {
        row["id"]: {"service": row["owner"]["service"],
                    "side_effect": row["side_effect"]}
        for row in endpoint_contracts()}
    # Ids only: which file calls an endpoint moves with every refactor of
    # web/, and a manifest that churned with it would collide for nothing.
    actions = sorted(row["id"] for row in extract_frontend_actions())
    needs = {}
    if previous is not None:
        for section, current, where in (
                ("routes", routes, "the server's routes"),
                ("frontend_actions", actions, "the app's calls")):
            prev = _committed(previous, section, previous.get(section))
            needs.update(_prefixed(section, _departures(
                prev, set(current), decisions, where)))
    return {NEEDS: needs, "routes": routes, "frontend_actions": actions}


def build_maps(previous: dict | None = None, decisions=None) -> dict:
    decisions = decisions or load_decisions()
    from world.map_catalog import (MAP_CATALOG_SCHEMA_VERSION,
                                   MAP_CONTRACT_SCHEMA_VERSION,
                                   MAP_EVIDENCE_CLASSES,
                                   MAP_EVIDENCE_CLASS_BY_ID,
                                   STATIC_MAP_VIEWS, STYLE_TITLES)
    views = {
        row["id"]: {"group": row.get("group"),
                    "evidence": MAP_EVIDENCE_CLASS_BY_ID.get(row["id"])}
        for row in STATIC_MAP_VIEWS}
    classes = {row["id"]: row["label"] for row in MAP_EVIDENCE_CLASSES}
    styles = sorted(f"style_{key}" for key in STYLE_TITLES)
    needs = {}
    if previous is not None:
        for section, current in (("static_views", set(views)),
                                 ("evidence_classes", set(classes)),
                                 ("styles", set(styles))):
            prev = _committed(previous, section, previous.get(section))
            needs.update(_prefixed(section, _departures(
                prev, current, decisions, f"the map catalog's {section}")))
    return {
        "schema_versions": {"catalog": MAP_CATALOG_SCHEMA_VERSION,
                            "contract": MAP_CONTRACT_SCHEMA_VERSION},
        NEEDS: needs, "static_views": views, "evidence_classes": classes,
        "styles": styles,
    }


#: The public-surface collections ratcheted here: the three the baseline's
#: own retirement list covers. Routes and maps have manifests of their own.
SURFACE_COLLECTIONS = ("controls", "storage_keys", "desktop_bridge_methods")


def build_surface(previous: dict | None = None, decisions=None) -> dict:
    decisions = decisions or load_decisions()
    from scripts.build_feature_surface import build_feature_surface
    surface = build_feature_surface()
    sections = {
        "controls": {row["identity"]: row["tag"]
                     for row in surface["html"]["controls"]},
        "storage_keys": sorted(surface["storage_keys"]),
        "desktop_bridge_methods": sorted(surface["desktop_bridge_methods"]),
    }
    needs = {}
    if previous is not None:
        for section in SURFACE_COLLECTIONS:
            prev = _committed(previous, section, previous.get(section))
            needs.update(_prefixed(section, _departures(
                prev, set(sections[section]), decisions,
                f"the public {section}")))
    return {NEEDS: needs, **sections}


BUILDERS = {
    "world": build_world,
    "create": build_create,
    "endpoints": build_endpoints,
    "maps": build_maps,
    "surface": build_surface,
}


# ---------------------------------------------------------------------------
# Reading and writing
# ---------------------------------------------------------------------------

HEADER = ("Generated by `python3 scripts/update_contracts.py` -- do not edit. "
          "Decisions it cannot make live in tests/contracts/decisions.py.")


def dumps(manifest: dict) -> str:
    """JSON with one entry per line, sorted, so a diff names each change."""
    lines = ["{", f'  "about": {json.dumps(HEADER)},']
    keys = [NEEDS] + sorted(
        key for key in manifest if key not in {NEEDS, "about"})
    for position, key in enumerate(keys):
        value = manifest[key]
        comma = "," if position < len(keys) - 1 else ""
        lines.append(f"  {json.dumps(key)}: "
                     + _block(value, 2, nested=key in GROUPED_SECTIONS) + comma)
    lines.append("}")
    return "\n".join(lines) + "\n"


#: Sections that hold one table per group (Create's tabs), each table again
#: written one entry per line.
GROUPED_SECTIONS = frozenset({"tabs"})


def _block(value: Any, indent: int, nested: bool = False) -> str:
    pad = " " * (indent + 2)
    if isinstance(value, dict):
        if not value:
            return "{}"
        if nested:
            rows = [f"{pad}{json.dumps(key)}: {_block(value[key], indent + 2)}"
                    for key in sorted(value)]
        else:
            rows = [f"{pad}{json.dumps(key, ensure_ascii=False)}: "
                    + json.dumps(value[key], ensure_ascii=False, sort_keys=True)
                    for key in sorted(value)]
        return "{\n" + ",\n".join(rows) + "\n" + " " * indent + "}"
    if isinstance(value, list):
        if not value:
            return "[]"
        rows = [pad + json.dumps(item, ensure_ascii=False, sort_keys=True)
                for item in value]
        return "[\n" + ",\n".join(rows) + "\n" + " " * indent + "]"
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


_MARKER = re.compile(r"^(<<<<<<<|=======|>>>>>>>|\|\|\|\|\|\|\|)")


def _conflict_sides(text: str) -> list[str]:
    """Both sides of a conflicted file, each as the whole file it would be."""
    ours, theirs, side = [], [], None
    for line in text.splitlines(keepends=True):
        if line.startswith("<<<<<<<"):
            side = "ours"
        elif line.startswith("|||||||"):
            side = "base"
        elif line.startswith("=======") and side:
            side = "theirs"
        elif line.startswith(">>>>>>>"):
            side = None
        elif side == "ours":
            ours.append(line)
        elif side == "theirs":
            theirs.append(line)
        elif side is None:
            ours.append(line)
            theirs.append(line)
    return ["".join(ours), "".join(theirs)]


def _union(left: Any, right: Any) -> Any:
    if isinstance(left, dict) and isinstance(right, dict):
        merged = dict(right)
        for key, value in left.items():
            merged[key] = _union(value, right[key]) if key in right else value
        return merged
    if isinstance(left, list) and isinstance(right, list):
        return sorted(set(left) | set(right), key=str)
    return left


def read_manifest(path: Path) -> dict | None:
    """The committed manifest; a conflicted one reads as both sides' union,
    so a merge in either order loses neither side's entries."""
    if not path.exists():
        return None
    text = path.read_text(encoding="utf-8")
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        if not any(_MARKER.match(line) for line in text.splitlines()):
            raise
        sides = [json.loads(side) for side in _conflict_sides(text)]
        return _union(*sides)


def build_all(previous: dict[str, dict | None] | None = None,
              decisions=None) -> dict[str, dict]:
    decisions = decisions or load_decisions()
    previous = previous if previous is not None else {
        name: read_manifest(path) for name, path in MANIFESTS.items()}
    return {name: BUILDERS[name](previous.get(name), decisions)
            for name in BUILDERS}


def entries(name: str, manifest: dict) -> dict[tuple[str, str], Any]:
    """Every entry as ((section label, key), value); lists hold keys only."""
    found: dict[tuple[str, str], Any] = {}

    def walk(label: str, value: Any, depth: int) -> None:
        if isinstance(value, list):
            found.update({(label, str(item)): None for item in value})
        elif (isinstance(value, dict) and depth
              and label.rsplit("/", 1)[-1] in GROUPED_SECTIONS):
            for key, item in value.items():
                walk(f"{label}/{key}", item, depth - 1)
        elif isinstance(value, dict):
            found.update({(label, str(key)): item for key, item in value.items()})
        else:
            found[(label, "")] = value

    for section, value in manifest.items():
        if section != "about":
            walk(f"{name}/{section}", value, 1)
    return found


def changes(name: str, before: dict | None, after: dict) -> list[str]:
    """One human line per entry that moved, for the terminal and the tests."""
    if before is None:
        return [f"{name}: new manifest"]
    old, new = entries(name, before), entries(name, after)
    lines = []
    for entry in sorted(set(old) | set(new)):
        label, key = entry
        if entry not in old:
            value = new[entry]
            lines.append(f"{label}: + {key}" + (
                f": {_short(value)}" if value is not None else ""))
        elif entry not in new:
            lines.append(f"{label}: - {key}")
        elif old[entry] != new[entry]:
            lines.append(f"{label}: ~ {key}: {_short(old[entry])} -> "
                         f"{_short(new[entry])}")
    return lines


def size(manifest: dict | None) -> int:
    """How many entries a manifest holds, pending decisions included."""
    return len(entries("", manifest)) if manifest else 0


def _short(value: Any) -> str:
    text = value if isinstance(value, str) else json.dumps(value, sort_keys=True)
    return text if len(text) <= 90 else text[:87] + "..."


def stale_message(name: str, lines: list[str]) -> str:
    noun = {"world": "World controls", "create": "Create controls",
            "endpoints": "routes and calls", "maps": "map catalog entries",
            "surface": "public surface entries"}.get(name, f"{name} entries")
    shown = "\n  ".join(lines[:40])
    more = f"\n  ... and {len(lines) - 40} more" if len(lines) > 40 else ""
    return (f"{len(lines)} {noun} changed; run `{COMMAND}`, review "
            f"`git diff tests/contracts/`, and commit.\n  {shown}{more}")


def needs_message(name: str, needs: dict[str, str]) -> str:
    rows = "\n  ".join(f"{key}: {why}" for key, why in sorted(needs.items()))
    return (f"{len(needs)} {name} contract entries need a decision a "
            f"generator cannot make:\n  {rows}")


def committed_manifest(name: str) -> dict:
    """The committed manifest as data, for tests that read it. Use
    `check_manifest` to also hold it to the source."""
    manifest = read_manifest(MANIFESTS[name])
    if manifest is None:
        raise AssertionError(
            f"{MANIFESTS[name].relative_to(ROOT)} is missing; run `{COMMAND}`, "
            "review `git diff tests/contracts/`, and commit.")
    return manifest


_CHECKED: dict[str, tuple[dict, dict]] = {}


def check_manifest(name: str) -> dict:
    """Assert the committed manifest is what the source generates and that
    nothing in it awaits a decision; return it.

    Every failure says what to do: decide in decisions.py, or regenerate,
    review the diff and commit. Built once per process -- the builders read
    the whole web/ tree and the server's route table.
    """
    if name not in _CHECKED:
        committed = committed_manifest(name)
        _CHECKED[name] = (committed, BUILDERS[name](committed, load_decisions()))
    committed, fresh = _CHECKED[name]
    assert not fresh[NEEDS], needs_message(name, fresh[NEEDS])
    lines = changes(name, committed, fresh)
    text = MANIFESTS[name].read_text(encoding="utf-8")
    assert not lines and dumps(fresh) == text, stale_message(
        name, lines or ["(layout only: the file was edited by hand)"])
    return committed


# ---------------------------------------------------------------------------
# --from-legacy: the old hand tables, read from a git ref
# ---------------------------------------------------------------------------

LEGACY = {
    "world": ("tests/test_world_surface_reachability.py", {"HOME": None}),
    "create": ("tests/test_create_surface_reachability.py",
               {"BRIEF": "brief", "DEEP_TIME": "deep-time",
                "COMPARE": "compare"}),
}


def _literal_dict(node: ast.Dict) -> dict[str, str]:
    table = {}
    for key, value in zip(node.keys, node.values):
        if isinstance(value, ast.Name):
            table[key.value] = {"PERSISTENT": PERSISTENT}.get(value.id, value.id)
        else:
            table[key.value] = ast.literal_eval(value)
    return table


def resolve(homes: dict[str, str], control: str) -> str:
    """Follow NESTED parents up to the surface an author starts from: a MODE,
    PERSISTENT, or a root NESTED hangs from (`NESTED:map-viewport`)."""
    home, seen = homes.get(control, ""), {control}
    while home.startswith("NESTED:"):
        parent = home.split(":", 1)[1]
        if parent in seen or parent not in homes:
            return home
        seen.add(parent)
        home = homes[parent]
    return home


def legacy_tables(ref: str) -> dict[str, dict[str, dict[str, str]]]:
    """{"world": {"": HOME}, "create": {"brief": BRIEF, ...}} at `ref`."""
    found: dict[str, dict[str, dict[str, str]]] = {}
    for name, (path, tables) in LEGACY.items():
        source = subprocess.run(
            ["git", "show", f"{ref}:{path}"], cwd=ROOT, check=True,
            capture_output=True, text=True).stdout
        tree = ast.parse(source)
        found[name] = {}
        for node in tree.body:
            if (isinstance(node, ast.Assign) and len(node.targets) == 1
                    and isinstance(node.targets[0], ast.Name)
                    and node.targets[0].id in tables
                    and isinstance(node.value, ast.Dict)):
                found[name][tables[node.targets[0].id] or ""] = \
                    _literal_dict(node.value)
    return found


def compare_with_legacy(ref: str, manifests: dict[str, dict]) -> tuple[int, list[str]]:
    """(differences, report lines) between old hand tables and the manifests."""
    legacy = legacy_tables(ref)
    report, differences = [], 0
    for name, tables in legacy.items():
        for tab, table in sorted(tables.items()):
            generated = (manifests["world"]["controls"] if name == "world"
                         else manifests["create"]["tabs"][tab])
            label = name if not tab else f"{name}/{tab}"
            only_legacy = sorted(set(table) - set(generated))
            only_generated = sorted(set(generated) - set(table))
            moved = sorted(key for key in set(table) & set(generated)
                           if table[key] != generated[key])
            same = len(set(table) & set(generated)) - len(moved)
            surface_moved = [key for key in moved
                             if resolve(table, key) != resolve(generated, key)]
            report.append(f"{label}: {len(table)} hand entries, "
                          f"{len(generated)} generated, {same} identical, "
                          f"{len(moved)} differ ({len(surface_moved)} reach a "
                          f"different top-level surface), {len(only_legacy)} "
                          f"only in the hand table, {len(only_generated)} only "
                          "generated")
            for key in moved:
                report.append(f"    {key!r}: {table[key]!r},  "
                              f"# generated {generated[key]!r}, both reached "
                              f"through {resolve(generated, key)}"
                              if key not in surface_moved else
                              f"    {key!r}: {table[key]!r},  "
                              f"# generated {generated[key]!r}")
            for key in only_legacy:
                report.append(f"    {key!r}: {table[key]!r},  # not generated")
            for key in only_generated:
                report.append(f"    {key!r}: not in the hand table, "
                              f"generated {generated[key]!r}")
            differences += len(moved) + len(only_legacy) + len(only_generated)
    return differences, report


# ---------------------------------------------------------------------------

def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__.split("\n\n", 1)[0],
        formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--check", action="store_true",
                        help="write nothing; exit 1 if any manifest would "
                             "change or needs a decision")
    parser.add_argument("--from-legacy", metavar="REF",
                        help="compare the generated tables with the hand "
                             "tables in the test files at a git ref")
    args = parser.parse_args(argv)

    decisions = load_decisions()
    previous = {name: read_manifest(path) for name, path in MANIFESTS.items()}
    manifests = build_all(previous, decisions)

    if args.from_legacy:
        differences, report = compare_with_legacy(args.from_legacy, manifests)
        print("\n".join(report))
        print(f"{differences} difference(s) from the hand tables at "
              f"{args.from_legacy}")
        return 0

    stale, undecided = False, False
    for name, manifest in manifests.items():
        path = MANIFESTS[name]
        text = dumps(manifest)
        current = path.read_text(encoding="utf-8") if path.exists() else None
        if text != current:
            stale = True
            print(f"{path.relative_to(ROOT)}: {size(previous[name])} -> "
                  f"{size(manifest)} entries")
            for line in changes(name, previous[name], manifest) or [
                    "(layout only: rewritten as generated)"]:
                print(f"  {line}")
            if not args.check:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(text, encoding="utf-8")
        if manifest[NEEDS]:
            undecided = True
            print(needs_message(name, manifest[NEEDS]), file=sys.stderr)
    if args.check and stale:
        print(f"\nThe manifests are stale; run `{COMMAND}`.", file=sys.stderr)
    if not stale and not undecided:
        print("tests/contracts/ is up to date.")
    elif not args.check and stale:
        print("\nReview `git diff tests/contracts/` and commit it.")
    return 1 if (undecided or (args.check and stale)) else 0


if __name__ == "__main__":
    raise SystemExit(main())
