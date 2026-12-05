"""No option in Create may lose its way in.

The same contract `test_world_surface_reachability.py` holds over the World
workspace, pointed at Create before any of it is moved. That test is the only
reason the World redesign could claim nothing was hidden; this one is written
first for the same reason, not last.

Create is the larger surface. Measured on the merged code at 1440x880, Brief
alone is 452 lines and 74 controls -- 31 of them `<select>` -- against 75 for
the whole of World. It also has four nested scrollers, three competing
primaries, and three actions offered under six buttons. Every one of those is a
thing a redesign could quietly drop.

So every interactive element in `#tab-explorer` and `#tab-history` declares
where an author reaches it (Compare was a third tab until Delta V5; it is a
view of step 2 in `#tab-explorer` now):

    PERSISTENT   on screen whenever Create has resolved a route
    MODE:<name>  inside a summoned surface, reachable from a named trigger
    NESTED:<id>  revealed by another control already classified above

A control in none of those fails by name. A table entry with no control fails
too, so the overhaul can neither drop a feature nor grow one unnoticed.

Where the table lives now
-------------------------
    tests/contracts/create_controls.json  generated -- never edit it
    tests/contracts/decisions.py          hand-written -- CREATE's panels,
                                          per-control homes, mode triggers,
                                          and RETIRED / RENAMED with reasons

Each control's home is inferred from the nearest panel decisions.py declares
around it (`.brief-panel` is MODE:brief, `#brief-group-land` gives
NESTED:brief-group-land). After adding, moving or removing a control:

    python3 scripts/update_contracts.py
    git diff tests/contracts/        # review what moved, then commit it

A control with no declared panel around it, or one that went with no
recorded reason, is listed under `needs_decision` and fails here by name.
"""

from __future__ import annotations

from app_composition_probe import run_workspace_boot_probe


import re
from pathlib import Path

from scripts.update_contracts import (
    COMMAND, CREATE_TABS as TABS, check_manifest, committed_manifest,
    create_control_elements as _control_elements,
    create_control_sites, create_identity_of as _identity_of,
    create_tab_markup, load_decisions, selectors_in_use)

ROOT = Path(__file__).resolve().parents[1]
INDEX = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
APP = (ROOT / "web" / "app.js").read_text(encoding="utf-8")
CREATE_ROUTING = (ROOT / "web" / "create-routing.js").read_text(
    encoding="utf-8")
CREATION_CHECKLIST = (ROOT / "web" / "creation-checklist.js").read_text(
    encoding="utf-8")
CANDIDATE_RESULTS = (ROOT / "web" / "candidate-results.js").read_text(
    encoding="utf-8")
LIBRARY = (ROOT / "web" / "library.js").read_text(encoding="utf-8")
STYLES = (ROOT / "web" / "styles.css").read_text(encoding="utf-8")
SURVEY = (ROOT / "web" / "survey-sheet.css").read_text(encoding="utf-8")
SHELL_CSS = (ROOT / "web" / "dashboard-shell.css").read_text(encoding="utf-8")

PERSISTENT = "PERSISTENT"

DECISIONS = load_decisions().CREATE


def _tab_markup(start_id: str, end_id: str) -> str:
    return create_tab_markup(start_id, end_id, INDEX)


def _identified(markup: str) -> set[str]:
    return set(create_control_sites(markup))


#: Where each control lives, per tab, as committed. Read raw so the layout
#: tests below still run while the manifest is stale;
#: test_the_manifest_is_what_the_markup_generates holds it to the source.
MANIFEST = committed_manifest("create")
HOME = MANIFEST["tabs"]
BRIEF, DEEP_TIME = HOME["brief"], HOME["deep-time"]

#: Every mode must be summonable from something that is itself always on
#: screen, or from a control reached from one. Hand-written, in decisions.py.
MODE_TRIGGERS = DECISIONS["mode_triggers"]


# --------------------------------------------------------------------------
# The contract
# --------------------------------------------------------------------------

def test_the_manifest_is_what_the_markup_generates():
    """Homes, counts and pending decisions all match a fresh generation."""
    check_manifest("create")


def test_every_create_control_declares_where_it_is_reached():
    """The whole point: an overhaul cannot silently drop an option."""
    orphans = []
    for name, start_id, end_id in TABS:
        found = _identified(_tab_markup(start_id, end_id))
        for control in sorted(found - set(HOME[name])):
            orphans.append(f"{name}/{control}")
    assert orphans == [], (
        f"{len(orphans)} Create controls have no home in "
        "tests/contracts/create_controls.json, so the overhaul may have "
        "orphaned them or they were added without being placed: "
        + ", ".join(orphans) + f". Run `{COMMAND}`, review "
        "`git diff tests/contracts/`, and commit.")


def test_the_table_does_not_outlive_the_markup():
    """A stale entry is how a table stops describing anything."""
    stale = []
    for name, start_id, end_id in TABS:
        found = _identified(_tab_markup(start_id, end_id))
        for control in sorted(set(HOME[name]) - found):
            stale.append(f"{name}/{control}")
    assert stale == [], (
        f"{len(stale)} are classified but no longer in the markup: "
        + ", ".join(stale) + ". Record each in RETIRED (why) or RENAMED "
        "(what it became, and why) in tests/contracts/decisions.py, then run "
        f"`{COMMAND}` and commit the diff.")


def test_every_mode_can_be_summoned():
    """A surface nobody can open is a surface that does not exist."""
    declared = set()
    for table in HOME.values():
        declared |= {home for home in table.values() if home.startswith("MODE:")}
    missing = sorted(declared - set(MODE_TRIGGERS))
    assert missing == [], (
        f"these modes have no named trigger: {missing}; add them to "
        "CREATE['mode_triggers'] in tests/contracts/decisions.py")


def test_every_nested_parent_is_itself_classified():
    """`NESTED:` is only a promise if the parent has a home of its own."""
    dangling = []
    for name, table in HOME.items():
        for control, home in table.items():
            if not home.startswith("NESTED:"):
                continue
            parent = home.split(":", 1)[1]
            if parent not in table:
                dangling.append(f"{name}/{control} -> {parent}")
    assert dangling == [], (
        "these controls hang off a parent that is not classified: "
        + ", ".join(dangling))


def test_every_declared_panel_still_encloses_something():
    """A panel rule nothing matches is a decision about markup that has gone,
    and would silently re-home the next control that reuses the name."""
    used, present = set(), set()
    for _name, start_id, end_id in TABS:
        sites = create_control_sites(_tab_markup(start_id, end_id))
        used |= selectors_in_use(sites)
        present |= set(sites)
    unused = sorted(set(DECISIONS["panels"]) - used)
    assert unused == [], (
        "these CREATE panels in tests/contracts/decisions.py enclose no "
        f"control any more: {unused}")
    gone = sorted(set(DECISIONS["controls"]) - present)
    assert gone == [], (
        f"these CREATE per-control decisions name controls that are gone: {gone}")


def test_no_control_is_anonymous():
    """A control with no id and no dispatch attribute cannot be classified.

    Which means it cannot be moved with any confidence that it survived. The
    fix is to give it an identity, not to leave it out of the table -- so
    this fails loudly rather than letting `_identified` skip it in silence.
    """
    anonymous = []
    for name, start_id, end_id in TABS:
        markup = _tab_markup(start_id, end_id)
        for tag, match in _control_elements(markup):
            if _identity_of(match.group(0)):
                continue
            context = re.sub(r"\s+", " ", markup[match.end():match.end() + 40])
            anonymous.append(f"{name}/<{tag}> near '{context.strip()[:32]}'")
    assert anonymous == [], (
        "these controls carry no identity, so no contract can hold them: "
        + "; ".join(anonymous))


def test_the_route_choices_come_from_the_catalog_not_the_markup():
    """Create's first question is server-driven, so it is held by data.

    The three paths and five purposes are rendered from `/api/workflows`.
    Naming them here would be a copy that rots; what has to be true is that
    each rendered choice carries an id the rest of the app can dispatch on.
    """
    renderer = CREATE_ROUTING[CREATE_ROUTING.index("function renderCreateRoute"):]
    renderer = renderer[:renderer.index("async function applyCreateRoute")]
    assert 'class="create-choice"' in renderer
    assert 'data-route-choice=' in renderer
    assert "escapeHtml(row.id)" in renderer
    # Every catalog row renders (startCards keeps a path its list does not
    # know yet, at the end), so a new path cannot go missing.
    assert "rows.map" in renderer and "startCards(question.rows)" in renderer


# --------------------------------------------------------------------------
# The desktop head. Density, not disclosure -- the constraint on this
# overhaul is that no option gets harder to reach, so the chrome shrinks by
# putting the same controls on fewer rows.
# --------------------------------------------------------------------------

def _create_head_block():
    start = STYLES.index("CREATE WORKSPACE — the head becomes one band")
    start = STYLES.index("@media (min-width: 900px)", start)
    opening = STYLES.index("{", start)
    depth = 0
    for index in range(opening, len(STYLES)):
        if STYLES[index] == "{":
            depth += 1
        elif STYLES[index] == "}":
            depth -= 1
            if depth == 0:
                return STYLES[start:index + 1]
    raise AssertionError("Create workspace media block is not closed")


def test_the_answer_is_restored_rather_than_regenerated():
    result = run_workspace_boot_probe("""
      state.candidateWorlds=[{seed:7,name:'Kept candidate'}];await boot();return calls;
    """)
    assert ['renderSeedGrid', [{'seed': 7, 'name': 'Kept candidate'}]] in result
    names = [call[0] for call in result]
    assert 'renderCompareGrid' in names and 'restoreCandidateWorkspace' in names
    assert 'rollBatch' not in names and 'empty' not in names
    candidate_source = (ROOT / 'web' / 'candidate-workspace.js').read_text(encoding='utf-8')
    save = candidate_source.split('function save()', 1)[1].split('function restore', 1)[0]
    assert 'thumbnail: null' in save


def test_the_first_run_answer_uses_the_candidate_render_owner():
    result = run_workspace_boot_probe('await boot();return calls;')
    assert ['renderSeedGrid', []] in result
    assert not any(call[0] == 'empty' for call in result)
    assert 'data-time="25 s"' in INDEX


def test_the_empty_state_points_at_the_search_instead_of_repeating_it():
    result = run_workspace_boot_probe('await boot();return calls;')
    assert not any(call[0] in {'empty', 'rollBatch'} for call in result)
    assert sum(call == ['renderSeedGrid', []] for call in result) == 1
    css = (ROOT / 'web' / 'create-workspace.css').read_text(encoding='utf-8')
    rail = css.split(':not([data-create-results="true"]) .candidate-rail {', 1)[1].split('}', 1)[0]
    assert 'display: none' in rail
    controls = (ROOT / 'web' / 'create-generation-controls.js').read_text(encoding='utf-8')
    assert 'tab.dataset.createResults' in controls


