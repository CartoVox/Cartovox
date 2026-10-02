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
    assert "question.rows.map" in renderer, (
        "every catalog row must render, so a new path cannot go missing")


def test_brief_is_still_the_biggest_surface_in_create():
    """The baseline the overhaul is measured against.

    Not a rule -- a tripwire. If Brief grows while the plan is being
    executed, something is being added faster than it is being moved, and
    the numbers in docs/redesign/create-redesign-plan.md are stale. Every
    control is a line in tests/contracts/create_controls.json, so growth
    shows up in `git diff tests/contracts/` as the lines that grew it; the
    reason belongs in the commit.

    The plan was written against 96. How it reached 147 by 2026-10-01: two
    contract disclosures; the vocabulary disclosure beside the thesis (it
    prints the phrase tables the thesis reading is built from, because
    testers were mapping them by feeding the reading isolated sentences); the
    Deep Time look-ahead and the saved-histories select (a tester could
    neither see past the present nor reopen an earlier history), with the
    four look-ahead buttons standing over the hidden select because the
    drop-down froze the app on Windows; the two deliberate celestial
    controls; the Create-wide reset; the Deep Time feedback model; the thesis
    example button; the draw-your-own and resume-tracing doors beside the
    import door; the two doors into Tongues; the four constraint panels that
    replaced one grid of twenty always-open selects; the two extra tier
    radios where a Quick checkbox used to be (a third tier does not fit in a
    boolean); the example-world door on the first-world card; the two buttons
    on the foundation-map row (an imported map was already an input of every
    run, held on a sheet that never named it); Place plates, the Deep Time
    editor's fifth mode; Generated lore beside Civilisation and Forests
    beside Great rivers (Delta V1 asks); Paint plates and its five
    companions (Delta V3's "I'd like to be able to draw my own plates");
    Plates follow my regions beside Regional plates; and Atlas edition
    beside Atlas lettering. The four panels and the vocabulary disclosure
    are the only entries that are not options. 149 from Delta V5: "I have a
    seed", the known-seed path beside the search, and its way back to the
    search (the design audit's "Retain a clearly labelled I have a seed
    shortcut"). 148 after the 2026-10-02 explanation cut retired Deep Time's
    "How the drawing tools work" disclosure (its tools carry their own tips).
    164 after the Delta V5 step shell: the step bar's seven steps (four on
    the search path, three on Import/Draw), a Back on each stage and the way
    forward from three of them, Edit brief on Build, and Start from Deep Time
    beside "I have a seed" -- navigation, not options. 167 from Delta V5's
    track 2: the Compare tab's two and the shortlist tray's button folded
    into step 2's rail (Compare N, Back to the grid), the filters' fold
    button went, and step 2 and 3 gained Search again, the rail's depth,
    Copy the seed and Preview on the map. 168 from the whole-screen round:
    Choose's globe, a canvas the author can turn.
    """
    counts = {name: len(_identified(_tab_markup(a, b))) for name, a, b in TABS}
    committed = sum(len(table) for table in HOME.values())
    assert sum(counts.values()) == committed, (
        f"Create now identifies {sum(counts.values())} controls against the "
        f"{committed} committed; run `{COMMAND}`, review "
        "`git diff tests/contracts/`, re-measure the plan, and commit.")
    assert counts["brief"] == max(counts.values()), (
        f"Brief is no longer Create's biggest surface: {counts}")


def test_a_signpost_is_not_shaped_like_the_action_it_points_at():
    """The route bar's steps only scroll somewhere and highlight it.

    They were rendered as `btn btn-ghost btn-sm` carrying their destination's
    exact label, so "Create Quick world" and "Find 6 strong matches" each
    appeared twice on one screen and only the lower one did anything. Three
    actions were reachable through six identical-looking buttons.
    """
    renderer = CREATE_ROUTING[CREATE_ROUTING.index("elements.steps.innerHTML"):]
    renderer = renderer[:renderer.index(").join('');")]
    assert 'class="route-step"' in renderer
    assert "btn-ghost" not in renderer, (
        "a control that only navigates must not wear the action's clothes")
    # The label still names the destination -- that is what a signpost is
    # for -- so the accessible name has to carry the difference.
    assert 'aria-label="Go to ${escapeHtml(step.label)}"' in renderer
    assert "data-route-element=" in renderer, "the step must still know its target"


def test_the_signpost_style_is_quieter_than_a_button():
    block = STYLES[STYLES.index(".route-step {"):]
    block = block[:block.index("}")]
    assert "background: none" in block
    assert "border: 0" in block
    # Still operable by keyboard, which a bare span would not be.
    focus = STYLES[STYLES.index(".route-step:focus-visible"):]
    assert "outline:" in focus[:focus.index("}")]


def test_the_first_world_card_stops_asking_once_there_is_one():
    """123px of onboarding, above the brief's own first field, forever.

    "First world?" is a question whose answer never changed anything: the
    card was unconditional markup. It now hides once a world exists, which
    is the condition it already names, and the brief drops 1178px to 1040px.
    """
    body = LIBRARY[LIBRARY.index("function renderQuickstartCard"):]
    body = body[:body.index("\n      }")]
    assert "state.savedWorlds" in body
    assert "card.hidden" in body
    # Called where the count is actually known, or it would never update.
    archive = LIBRARY[LIBRARY.index("async function loadArchive"):]
    archive = archive[:archive.index("async function trashCommand")]
    assert "render(data.worlds || [])" in archive
    renderer = LIBRARY[LIBRARY.index("function render(worlds)"):]
    renderer = renderer[:renderer.index("function renderTrash")]
    assert "renderQuickstartCard()" in renderer


def test_the_card_actually_collapses_when_hidden():
    """A bare `display` beats the `hidden` attribute.

    Set without the guard the card reported hidden, kept all 123px, and the
    brief was exactly as long as before. Measured -- not assumed -- because
    this is the second time this has happened in this codebase.
    """
    assert ".quickstart-card:not([hidden]) {" in STYLES
    block = STYLES[STYLES.index(".quickstart-card:not([hidden]) {"):]
    assert "display: grid" in block[:block.index("}")]


def test_the_manual_keeps_a_door_that_is_not_the_card():
    """Hiding the card must not be how the manual becomes unreachable."""
    doors = re.findall(r"data-open-manual", INDEX)
    assert len(doors) >= 3, "the manual needs doors outside the quickstart card"
    header = INDEX[:INDEX.index('<section id="tab-explorer"')]
    assert "data-open-manual" in header, (
        "one door must be outside Create entirely, so it survives any "
        "state Create can be in")


def test_the_route_explanation_is_offered_rather_than_standing():
    """57px of the route bar's 224 was prose, read once and kept forever.

    It is explanation, not an option, so it moves behind a toggle: the bar
    drops to 180px and the words are one click away. `aria-expanded` follows
    `hidden` so the eye and a screen reader cannot disagree.
    """
    assert 'id="create-route-why"' in INDEX
    assert 'id="create-route-detail" class="side-note" hidden' in INDEX
    body = CREATE_ROUTING[CREATE_ROUTING.index(
        "const why = node('create-route-why')"):]
    body = body[:body.index("\n      }")]
    assert "detail.hidden = !showing" in body
    assert "why.setAttribute('aria-expanded', String(showing))" in body
    # The label has to say which way it goes, or the button is a riddle.
    assert "'Hide explanation'" in body and "'Why this route'" in body


def test_the_route_explanation_obeys_its_own_hidden_attribute():
    """Third time in this codebase: a `display` beats the attribute.

    `.side-note` carries one, so without the guard the prose stayed on
    screen while `aria-expanded` reported it gone.
    """
    assert "#create-route-detail:not([hidden])" in STYLES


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


def test_the_create_head_is_scoped_to_the_layout_it_belongs_to():
    """Everything in it re-homes an existing control; nothing rewires one.

    Scoped to the width where the redesign layout applies, and to
    `#tab-explorer`, so the narrow fallback keeps the rules that make its
    columns reachable at all.
    """
    block = _create_head_block()
    assert "min-width: 900px" in block[:60]
    rules = re.findall(r"^\s{2}([#.][^{]+)\{", block, re.M)
    strays = [r.strip() for r in rules if "#tab-explorer" not in r]
    assert strays == [], f"these escape #tab-explorer: {strays}"


def test_the_tab_can_escape_scroll_when_setup_controls_make_it_taller():
    """The columns keep their local scroll, but open setup chrome can exceed
    the viewport and must not make its lower controls unreachable."""
    block = _create_head_block()
    tab = block[block.index("#tab-explorer.active {"):]
    tab = tab[:tab.index("}")]
    assert "overflow-y: auto" in tab
    assert "overflow: hidden" not in tab
    assert ":has(#creation-checklist:not([hidden]))" in block
    # Generation options open in place on the Build step, which scrolls on
    # its own; growing the tab for them would carry Generate off screen.
    assert ":has(#composer-options[open])" not in block
    assert "min-height: 100%" in block


def test_the_generation_options_have_their_own_safe_height():
    """The options open in place on the Build sheet, which scrolls on its
    own: a fold that capped its own height would put a scroller inside a
    scroller."""
    workspace = (ROOT / "web" / "create-workspace.css").read_text(encoding="utf-8")
    start = workspace.index(".create-build-options > .popover {")
    rule = workspace[start:workspace.index("}", start)]
    assert "position: static" in rule
    assert "max-height: none" in rule
    stage = workspace[workspace.index("#tab-explorer .create-stage {"):]
    stage = stage[:stage.index("}")]
    assert "overflow-y: auto" in stage


def test_the_route_always_names_its_dynamic_state():
    """Browser and desktop storage can remember different paths; the stable
    label makes clear that the changing text is a selection, not a build."""
    assert 'class="create-route-context">Build output &amp; path</span>' in INDEX


def test_the_foundry_floor_is_lifted_only_where_the_window_can_pay_for_it():
    """`min-height: min(620px, 78vh)` is what forced the outer scroll: 473px
    of chrome plus a 620px floor overflows a 776px viewport.

    Below this width the floor is what keeps both columns reachable, so it
    stays there.
    """
    block = _create_head_block()
    assert "#tab-explorer .foundry-layout { min-height: 0; height: 100%; }" in block
    base = STYLES[STYLES.index(".foundry-layout {"):]
    assert "min-height: min(620px, 78vh)" in base[:base.index("}")], (
        "the narrow fallback must keep its floor")


def test_the_options_the_route_carries_stay_on_screen():
    """The checkbox and the import link are options, not prose.

    They lost a row each, not their visibility -- a collapse here would have
    been the one thing this overhaul is not allowed to do.
    """
    block = _create_head_block()
    assert "#tab-explorer .domestication-intent" in block
    assert "#tab-explorer .capability-crosslink" in block
    for selector in ("domestication-intent", "capability-crosslink"):
        rule = block[block.index(f"#tab-explorer .{selector} {{"):]
        rule = rule[:rule.index("}")]
        assert "display: none" not in rule
        assert "visibility: hidden" not in rule


def test_the_query_stays_whole_wherever_it_lives():
    """The chips are the query: collapsing or clipping them would hide what
    the author is searching for, which is worse than showing it.

    This assertion used to also pin the label *beside* its chips, which was
    right while the query was a full-width band and wrong the moment it moved
    into the 321px rail -- inline, the label took 90px and left one wide chip
    per line. The layout is placement-dependent; the invariant is not.
    """
    block = _create_head_block()
    pills = block[block.index("#tab-explorer .archetypes > .pill-group {"):]
    pills = pills[:pills.index("}")]
    assert "display: none" not in pills
    assert "max-height" not in pills, "the query must not be clipped"
    assert "flex-wrap: wrap" in pills, "every chip has to reach a row"


def test_the_planet_card_explains_on_one_line_and_keeps_its_limits():
    """"What this model does not do" is the honest half of that card.

    It is a disclosure and it stays one; only the standing prose beside it
    stops taking three rows.
    """
    block = _create_head_block()
    card = block[block.index("#tab-explorer .planet-class-card {"):]
    card = card[:card.index("}")]
    assert "display: flex" in card
    assert "flex-wrap: wrap" in card, (
        "at a narrow desktop the description must wrap rather than clip")
    assert "#tab-explorer .planet-class-card .planet-limits" in block


def test_the_answer_is_restored_rather_than_regenerated():
    """Every visit after the first opens on real candidates, for free.

    Measured against the sandbox on a fast Apple Silicon Mac: a Quick search
    is 19.1s and a Thorough one 44-46s. Running one on load would spend that
    before the author has asked for anything, which is what the comment at
    this call site already refused. The workspace is persisted with its
    thumbnails, so restoring it costs nothing and gives back the author's own
    last answer rather than a sample.
    """
    boot = APP[APP.index("if (elements.seedGrid && state.candidateWorlds.length)"):]
    boot = boot[:boot.index("const priorWorldId")]
    assert "renderSeedGrid(state.candidateWorlds)" in boot
    assert "rollBatch(" not in boot, (
        "a search on page load would cost 19-46s unasked")
    # And the persistence it depends on has to survive a tight storage quota.
    candidate_source = (ROOT / "web" / "candidate-workspace.js").read_text(
        encoding="utf-8")
    save = candidate_source[candidate_source.index("function save()"):]
    save = save[:save.index("function restore")]
    assert "thumbnail: null" in save, (
        "when storage is full the decisions must outlive the pictures")


def test_the_first_run_answer_carries_facts_not_instructions():
    """The only genuinely empty state, and it cannot honestly be filled.

    Sample pictures are not candidates: they carry no seed to build and no
    score against this author's brief. The cost stands beside the search
    button for the chosen depth (2026-10-02 explanation cut), so the empty
    state says only that the result is kept.
    """
    start = APP.index("if (elements.seedGrid && state.candidateWorlds.length)")
    boot = APP[start:APP.index("const priorWorldId", start)]
    assert "No worlds yet" in boot
    assert "Results stay here between visits" in boot, "and that it is paid once"
    assert 'id="candidate-search-cost"' in INDEX, "the cost is stated at the button"


def test_the_empty_state_points_at_the_search_instead_of_repeating_it():
    """One action, one button -- now with no signpost either.

    The empty state used to carry a "Find strong matches" signpost under the
    real search. With "Show 24 variations" and "Shortlist filters" beside
    them, an empty results area offered four next steps (design audit,
    2026-10-02: "Create presents several competing next steps"). Before there
    are results the search above is the one action there; the empty state
    says why the space is empty and what filling it costs, and variations and
    filters wait for the results they act on.
    """
    start = APP.index("if (elements.seedGrid && state.candidateWorlds.length)")
    boot = APP[start:APP.index("const priorWorldId", start)]
    assert "action:" not in boot
    assert "btn-primary" not in boot
    assert "routeElement: 'btn-roll-batch'" not in boot
    css = (ROOT / "web" / "create-workspace.css").read_text(encoding="utf-8")
    # The rail -- variations, the filters, taste -- arrives with results.
    rail = css[css.index(':not([data-create-results="true"]) .candidate-rail {'):]
    rail = rail[:rail.index("}")]
    assert "display: none" in rail, "the rail must wait for results"
    controls = (ROOT / "web" / "create-generation-controls.js").read_text(
        encoding="utf-8")
    assert "tab.dataset.createResults" in controls


def test_a_finished_search_shows_what_it_found():
    """The worst moment in Create, measured.

    At 1440x880 with six real candidates the stage shows 437px and the
    settings above the grid are 561px, so `#seed-grid` began 124px below the
    fold and not one card was on screen. A search costs 19s at Quick and 45s
    at Thorough; ending it with an unchanged screen is the whole cost with
    none of the payoff. After: scrollTop 489, three cards visible.
    """
    body = CANDIDATE_RESULTS[CANDIDATE_RESULTS.index("function reveal()"):]
    body = body[:body.index("\n      }")]
    assert "scrollIntoView" in body
    assert "currentWorlds().length" in body, (
        "an empty result set must not scroll anywhere")
    # The step's heading names the set, so it is what stays in view.
    assert "create-candidates-title" in body
    roll = CANDIDATE_RESULTS[CANDIDATE_RESULTS.index("async function search"):]
    roll = roll[:roll.index("function contractBadge")]
    assert "reveal();" in roll


def test_the_reveal_does_not_depend_on_a_smooth_scroll_landing():
    """It did, and it silently did not land.

    Measured in the running app: `behavior: 'smooth'` left scrollTop at 0
    while the instant call reached 489. A smooth scroll can be dropped or
    interrupted; this one was, and the feature was a no-op. It is also the
    right behaviour on its own terms -- the grid was replaced, not moved, so
    there is no continuity for an animation to carry.
    """
    body = CANDIDATE_RESULTS[CANDIDATE_RESULTS.index("function reveal()"):]
    body = body[:body.index("\n      }")]
    assert "behavior: 'auto'" in body
    assert "'smooth'" not in body


def test_focus_follows_the_results_for_anyone_not_using_a_mouse():
    """After a 45-second wait the next Tab should land in the results."""
    body = CANDIDATE_RESULTS[CANDIDATE_RESULTS.index("function reveal()"):]
    body = body[:body.index("\n      }")]
    # The card holding the group's one tab stop: the chosen one, or the
    # first.
    assert '.candidate-pick[tabindex="0"]' in body
    assert "preventScroll: true" in body, (
        "focusing must not undo the scroll that just happened")


def test_the_ask_lives_on_the_edge_and_the_answer_owns_the_canvas():
    """The structural claim, and the measurement behind it.

    At 1440x880 with six real candidates the settings stacked above the first
    card totalled 820px in a 776px viewport, so the answer could not share
    the screen with the things that produce it. Four of those bands were all
    "the ask" -- the route, generation setup, the query chips and the brief
    -- in three different places, against one region holding the answer.

    The rail fixed it by putting the ask on an edge. The Delta V5 step shell
    takes the same claim one step further: the ask is a stage of its own
    (Describe, with the search that sends it), and the answer is the next
    stage (Candidates), so each has the whole sheet when it is on screen.
    """
    describe_start = INDEX.index('<div id="create-stage-describe"')
    stage_start = INDEX.index('<div class="candidate-stage create-stage create-framed"', describe_start)
    ask = INDEX[describe_start:stage_start]
    answer = INDEX[stage_start:INDEX.index('<div id="create-stage-choose"', stage_start)]

    assert 'id="create-tuning"' in ask, "the query belongs with the rest of the ask"
    assert 'id="create-tuning"' not in answer
    for control in ('planet-pills', 'preset-pills', 'planet-class-card'):
        assert control in ask, f"{control} must travel with the query"
    # The search is how the ask is sent, so it ends the Describe stage.
    assert 'id="btn-roll-batch"' in ask

    # And the answer's stage keeps what is genuinely about the results.
    for control in ('seed-grid', 'candidate-filter', 'candidate-sort',
                    'btn-roll-similar', 'candidate-compare', 'btn-open-compare'):
        assert control in answer, f"{control} is about the answer, not the ask"


def test_moving_the_query_did_not_strand_the_shortcut_into_it():
    """The setup guide's "Planet & geography" button reveals `create-tuning`.

    `revealControl` finds by id and opens every disclosure on the way, so the
    move is safe -- but only while that is still how it is reached.
    """
    shortcut = CREATION_CHECKLIST[CREATION_CHECKLIST.index(
        "data-checklist-shortcut"):]
    shortcut = shortcut[:shortcut.index("});")]
    assert "'create-tuning'" in shortcut
    assert "revealControl?.(" in shortcut


def test_the_world_option_sits_with_the_world_not_the_route():
    """"Let crops shape the first civilizations" took a full-width row on the
    route bar, which is not what it decides.

    It moves founding hearths, and realms, roads and names are rebuilt from
    them — so it belongs beside Nations and cultures with the rest of the ask.
    The route bar dropped from 122px to 73px. Its visibility is still driven
    by the resolved route, which sets it by id, so the move is safe.
    """
    # Since the brief became sections (2026-10-02) it stands in Peoples.
    brief_start = INDEX.index('<section id="brief-section-peoples"')
    brief_end = INDEX.index('</section>', brief_start)
    rail = INDEX[brief_start:brief_end]
    route = INDEX[INDEX.index('<div id="create-route"'):
                  INDEX.index('<div id="creation-checklist"')]
    assert 'id="domestication-intent"' in rail
    assert 'id="domestication-intent"' not in route
    # The route still decides whether it is shown at all.
    surface = CREATE_ROUTING[CREATE_ROUTING.index(
        "if (elements.domesticationIntent)"):]
    assert ("elements.domesticationIntent.hidden = "
            "!surface.domestication.visible") in surface[:240]


def test_the_way_to_an_existing_map_is_a_segment_not_a_link():
    """Import is a route alternative, and the strip names it as one.

    The route bar used to carry a sentence with a link that left for the
    settings sheet; the same door is now a segment beside Generate, and the
    existing-map card it opens sits on the Create sheet itself. Import and
    Draw share that segment because they always shared the pair of cards it
    opens -- the card the author acts on is the route.
    """
    shell = (ROOT / "web" / "create-workspace.js").read_text(encoding="utf-8")
    assert "label: 'Import/Draw'" in shell
    assert "paths: Object.freeze(['import', 'draw'])" in shell
    assert "'terrain-heightfield-file': 'import'" in shell
    route = INDEX[INDEX.index('<div id="create-route"'):
                  INDEX.index('<div id="creation-checklist"')]
    assert 'data-capability-task="import_map"' not in route


def test_the_shortlist_stands_in_the_rail_beside_the_grid():
    """Step 2 on the shared frame (Delta V5, the whole-screen round): the
    head row holds the search -- what passed, its depth, taste, Search again
    -- and how the grid is shown (filter, sort); the side panel the spread,
    the chosen world, its variations, Compare and Clear decisions. Nothing
    folded behind a button, nothing framed. The way on is the stage's foot."""
    stage = INDEX[INDEX.index('<div class="candidate-stage create-stage create-framed"'):]
    stage = stage[:stage.index('<div id="create-stage-choose"')]
    head = stage[stage.index('<header class="create-stage-head candidate-stage-head">'):]
    head = head[:head.index("</header>")]
    for control in ("candidate-search-summary", "candidate-filter", "candidate-sort",
                    "candidate-taste-influence", "candidate-search-depth",
                    "btn-search-again"):
        assert f'id="{control}"' in head, control
    rail = stage[stage.index('<aside class="candidate-rail'):]
    rail = rail[:rail.index("</aside>")]
    for control in ("candidate-spread", "candidate-detail", "btn-roll-similar",
                    "btn-clear-curation", "btn-open-compare", "compare-count",
                    "candidate-taste-summary"):
        assert f'id="{control}"' in rail, control
    assert "data-collapsible" not in stage
    assert 'id="btn-toggle-shortlist-filters"' not in INDEX
    foot = stage[stage.rindex('<div class="create-stage-foot">'):]
    assert 'id="btn-create-to-choose"' in foot
    assert 'btn-primary' in foot[foot.index('id="btn-create-to-choose"') - 40:]


def test_the_setup_bands_read_as_one_region():
    """The header is one region: the route and the step bar, nothing else.

    Purpose, inputs, consequences and cost used to share it as one semantic
    contract on two lines. Since the Delta V5 step shell they live on the
    steps they decide -- the generation contract is the Build stage -- and
    the header holds only where the author is going and how far they are.
    The optional guide is still a separately summoned region below it.
    """
    contract = INDEX[INDEX.index('<div id="create-contract"'):]
    contract = contract[:contract.index('id="creation-checklist"')]
    assert 'id="create-route"' in contract
    assert 'id="create-steps"' in contract
    assert 'class="create-toolbar"' not in contract
    assert 'id="create-build-details"' not in contract
    build = INDEX[INDEX.index('<div id="create-stage-build"'):]
    assert build.index('id="create-build-details"') < build.index('<section id="tab-history"')

    base = STYLES[STYLES.index("\n.create-contract {") + 1:]
    base = base[:base.index("}")]
    assert "position: sticky" in base


def test_one_readable_label_spec_for_the_whole_workspace():
    """Functional labels share one secondary treatment with an 11px floor."""
    block = _create_head_block()
    start = block.index("#tab-explorer .eyebrow,")
    rule = block[start:block.index("}", start)]
    for target in (".composer-field > span", ".archetypes > .field-label",
                   ".preflight-facts em"):
        assert target in rule, f"{target} must take the shared spec"
    assert "font-size: var(--text-xs)" in rule
    assert "font-weight: 700" in rule
    colour_start = block.index(
        "#tab-explorer .composer-field > span,", block.index("}", start) + 1)
    colour = block[colour_start:]
    colour = colour[:colour.index("}")]
    assert "color: var(--ink-2)" in colour


def test_the_setup_guide_is_summoned_and_says_where_you_are():
    """44px of band on every visit to show a progress line and four buttons.

    Retired as a band, kept as a mode. The progress it reported is now the
    label on the control that opens it, so nothing it said is gone, and every
    control it held is one click away instead of zero.
    """
    # The guide checks the brief's decisions, so its control heads the
    # Describe stage, beside Reset all and Advanced settings.
    head = INDEX[INDEX.index('<div id="create-stage-describe"'):]
    head = head[:head.index('</header>')]
    assert 'id="btn-open-checklist"' in head
    assert 'aria-controls="creation-checklist"' in head
    assert 'id="checklist-progress-chip"' in head
    # The band no longer stands.
    assert 'role="region" aria-label="Creation checklist" hidden' in INDEX

    body = CREATION_CHECKLIST[CREATION_CHECKLIST.index(
        "function setChecklistOpen"):]
    body = body[:body.index("function syncChecklistChip")]
    assert "host.hidden = !open" in body
    assert "host.classList.toggle('hidden', !open)" in body
    assert "aria-expanded" in body

    # The route-bar control must reveal the guide itself in one click. A
    # compact header with another "Show guide" button is not a working setup
    # guide from the author's point of view.
    setup = CREATION_CHECKLIST[CREATION_CHECKLIST.index(
        "function setupCreationChecklist"):]
    setup = setup[:setup.index("listen(node('btn-checklist-mode')")]
    assert "checklist.compact = false" in setup
    assert setup.index("renderCreationChecklist()") < setup.index(
        "setChecklistOpen(opening)")

    # A slow or failed native checklist request must not turn the inner mode
    # button into a no-op. Chrome state is rendered before plan availability
    # is checked, and the failure offers a visible recovery action.
    render = CREATION_CHECKLIST[CREATION_CHECKLIST.index(
        "function renderCreationChecklist"):]
    render = render[:render.index("function dismissPreflightNotice")]
    assert render.index("'is-compact'") < render.index(
        "if (!checklist.plan)")
    assert 'id="btn-retry-checklist"' in render
    assert "checklist.error" in render
    loader = CREATION_CHECKLIST[CREATION_CHECKLIST.index(
        "async function loadCreationChecklist"):]
    loader = loader[:loader.index("function renderCreationChecklist")]
    assert "if (!response.ok)" in loader
    assert "renderCreationChecklist();" in loader

    # The count has to reach the chip, or retiring the band costs a glance.
    planned = CREATION_CHECKLIST[CREATION_CHECKLIST.index(
        "const steps = checklist.plan.steps || [];"):]
    render = planned[planned.index(
        "const chip = node('checklist-progress-chip')"):]
    render = render[:render.index("\n  }")]
    # Both branches, ready and not: the count is the point of the label, and
    # an assertion that only reads one of them passes while half the states
    # say nothing.
    assert render.count("Setup ·") == 2
    assert render.count("${done}/${steps.length}") == 2


def test_retiring_the_band_did_not_retire_the_cost_strip():
    """`renderGenerationPreflight` is called from the checklist render, so it
    has to run whether or not the guide is on screen. It was the one thing the
    band did that nothing else could."""
    render = CREATION_CHECKLIST[CREATION_CHECKLIST.index(
        "function renderCreationChecklist"):]
    render = render[:render.index("function dismissPreflightNotice")]
    assert "renderGenerationPreflight(\n          checklist.plan.preflight, checklist.plan.choices)" in render
    before = render.index("renderGenerationPreflight")
    assert "host.hidden" not in render[:before], (
        "the preflight must not be gated on the guide being visible")


def test_advice_leaves_and_conditions_stay():
    """"Large local output" and "Long publication batch" are advice about a
    run, not conditions that stop one.

    Standing in the cost strip they took height on every visit and repeated
    themselves on every option change. `low-disk` is not in the set: it says
    the run may not fit at all, which is a condition.
    """
    body = CREATION_CHECKLIST[CREATION_CHECKLIST.index(
        "const TRANSIENT_PREFLIGHT_WARNINGS"):]
    declaration = body[:body.index("]);")]
    assert "large-output" in declaration and "long-publication" in declaration
    assert "low-disk" not in declaration

    render = CREATION_CHECKLIST[CREATION_CHECKLIST.index(
        "const all = preflight.warnings || []"):]
    render = render[:render.index(".join('');")]
    assert "!TRANSIENT_PREFLIGHT_WARNINGS.has(warning.id)" in render, (
        "anything not listed keeps its place inline")
    assert "showPreflightNotices(" in render


def test_reading_the_notice_is_not_a_race():
    """Auto-dismissing content that cannot be paused fails WCAG 2.2.1.

    The timer stops on hover and on focus, and the notice can be dismissed
    early rather than only waited out.
    """
    body = CREATION_CHECKLIST[CREATION_CHECKLIST.index(
        "function showPreflightNotices"):]
    body = body[:body.index("function renderGenerationPreflight")]
    for event in ("mouseenter", "mouseleave", "focusin", "focusout"):
        assert f"'{event}'" in body, f"the timer must respond to {event}"
    assert "cancelTimer" in body
    assert "preflight-notice-close" in body
    host = INDEX[INDEX.index('id="preflight-notices"') - 80:]
    assert 'role="status"' in host[:400]


def test_the_same_advice_is_not_announced_twice():
    """The preflight re-renders on every option change. Keyed by what it says,
    so the same warning with a new number is new advice and the same warning
    unchanged is not."""
    body = CREATION_CHECKLIST[CREATION_CHECKLIST.index(
        "function showPreflightNotices"):]
    body = body[:body.index("function renderGenerationPreflight")]
    assert "`${warning.id}|${warning.text}`" in body
    assert "shownPreflightNotices.has(key)" in body


def test_nothing_the_notice_carries_expires_with_it():
    """A control that only exists for five seconds is a control that is gone.

    The Draft shortcut is a shortcut: `#header-atlas-quality` offers the same
    choice beside the atlas's plates on the Build step and does not expire.
    And the substance of both warnings -- the time and the size -- stays in
    the cost facts, which are permanent; only the advice about them is
    transient.
    """
    assert 'id="header-atlas-quality"' in INDEX
    atlas = INDEX[INDEX.index('id="header-atlas-options"'):]
    atlas = atlas[:atlas.index('<aside')]
    assert 'id="header-atlas-quality"' in atlas
    assert 'value="draft"' in atlas

    facts = CREATION_CHECKLIST[CREATION_CHECKLIST.index(
        'class="preflight-facts"'):]
    facts = facts[:facts.index("</div>")]
    assert "timing.range_text" in facts, "the time stays on screen"
    assert "storageInfo.range_text" in facts, "the size stays on screen"


def test_the_run_note_is_readable_at_the_size_it_matters_most():
    """With the illustrated atlas on, this note is the batch-operation
    warning: the longest and most consequential sentence on the bar.

    At 0.59375rem it rendered at 9.5px, so the note most worth reading was
    the hardest to. It takes the same size as the rest of the app's small
    prose now.
    """
    rule = STYLES[STYLES.index(".create-primary-note {"):]
    rule = rule[:rule.index("}")]
    assert "font-size: var(--text-sm)" in rule
    side_note = STYLES[STYLES.index(".side-note {"):]
    side_note = side_note[:side_note.index("}")]
    assert "font-size: var(--text-sm)" in side_note, (
        "the point is that it matches the app's small prose, not that it is "
        "some particular number")


def test_a_collapse_handle_does_not_cost_a_row_to_carry_a_verb():
    """Three full-width bars at 41px each, 123px of a 321px rail, to say
    "Hide World brief", "Hide Starting conditions" and "Show Detailed world
    constraints" — in a column that scrolls 1515px in 437px.

    The brief's handle overlays instead: zero height, a small button at the
    right edge where the heading below it does not reach. Sticky, because a
    control that scrolls out of a column that long is one you have to go
    looking for.
    """
    block = _create_head_block()
    rule = block[block.index(
        "#tab-explorer .brief-panel:not(.is-panel-collapsed) > .panel-collapse-bar {"):]
    rule = rule[:rule.index("}")]
    # Anchored: `min-height: 0` contains "height: 0" as a substring, and the
    # looser assertion passed with the real declaration deleted.
    assert re.search(r"(?<!min-)height: 0;", rule), (
        "the handle must not occupy a row")
    assert "position: sticky" in rule
    assert "overflow: visible" in rule


def test_the_handle_keeps_its_name_for_anyone_who_cannot_see_the_icon():
    """Clipped, not removed. `display: none` would have taken the button's
    accessible name with it and left an unlabelled icon.

    Measured: the label lays out at 1x1 and owns no pixel, while the button
    still reports "Hide World brief".
    """
    block = _create_head_block()
    rule = block[block.index(
        "#tab-explorer .brief-panel:not(.is-panel-collapsed)\n"
        "      > .panel-collapse-bar .panel-collapse-label {"):]
    rule = rule[:rule.index("}")]
    assert "clip-path: inset(50%)" in rule
    assert "display: none" not in rule, (
        "that would remove the button's accessible name")


def test_a_brief_step_carries_one_handle_and_not_two():
    """Starting conditions is the whole of step 2, and the step already folds.

    It used to carry a panel collapsible of its own, so the row showed two
    chevrons side by side: the fold's summary marker and the panel's toggle,
    two controls for one act. Dropping the toggle's label first only left the
    two arrows adjacent to each other.

    The surviving handle is the fold's, and it has a real name beside it --
    "Planet & geography" -- which is what the old label was there to supply.

    Detailed world constraints was another of these. It is gone: the twenty
    selects behind it are four named `details` panels that each read their
    own current answers back on the summary line, so there is no longer a
    handle standing between the author and their own brief.
    """
    tuning = INDEX[INDEX.index('<div class="create-tuning"'):]
    tuning = tuning[:tuning.index(">") + 1]
    assert "data-collapsible" not in tuning, (
        "step 2 folds as a step; a second collapsible here is a second arrow")
    for stale in ("#tab-explorer #create-tuning > .panel-collapse-bar",
                  ".create-tuning > .panel-collapse-bar",
                  ".create-tuning.is-panel-collapsed"):
        for sheet in (STYLES, SURVEY, SHELL_CSS):
            assert stale not in sheet, f"dead styling for a removed handle: {stale}"
    assert ".brief-grid > .panel-collapse-bar" not in STYLES, (
        "the constraints collapsible is gone; its styling should not outlive it")


def test_the_composer_pill_never_clips_its_generation_options_popover():
    """The gear opens a popover that hangs below the pill; a hidden overflow
    on the pill once swallowed it, so the click looked dead."""
    import re
    survey = (ROOT / "web" / "survey-sheet.css").read_text(encoding="utf-8")
    rule = re.search(r"#app #create-contract \.composer \{([^}]*)\}", survey)
    assert rule, "the composer pill rule moved"
    assert "overflow: visible" in rule.group(1)
    assert "overflow: hidden" not in rule.group(1)
