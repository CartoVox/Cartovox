"""No control may lose its way in.

The World workspace is moving from seven stacked strips above a letterboxed
map to a full-bleed map with summoned modes. The visual win is easy; the risk
is that a control quietly loses its only entry point. "Everything is a mode"
orphans features unless something counts them.

So every interactive element in `#tab-studio` must declare where an author
reaches it:

    PERSISTENT  always on screen, no click needed
    MODE:<name> inside a summoned surface, reachable from a named trigger
    NESTED      revealed by another control already classified above

A control in none of those fails this test by name. Adding one to the markup
without classifying it fails too, so the redesign cannot quietly drop a
feature and cannot quietly grow one either.

Where the table lives now
-------------------------
The table of every control's home used to be a 600-line dict in this file,
hand-edited by roughly one commit in ten. It is generated now:

    tests/contracts/world_controls.json   generated -- never edit it
    tests/contracts/decisions.py          hand-written -- WORLD's panels,
                                          per-control homes, mode triggers,
                                          and RETIRED / RENAMED with reasons

A control's home is inferred from the nearest enclosing panel declared in
decisions.py (everything inside `#render-studio` is MODE:render, everything
inside `#weather-year-panel` is NESTED:btn-weather-year), unless decisions.py
gives that control a home of its own. When you add, move or remove a
control:

    python3 scripts/update_contracts.py
    git diff tests/contracts/        # review what moved, then commit it

If the generator cannot place a control (no declared panel around it) or a
control has gone with no recorded reason, it says so under `needs_decision`
and these tests fail by name until decisions.py answers. It never guesses.

This is the same shape as STATE_OWNERSHIP in tests/test_app_settings.py and
EXPRESSION_MATRIX in tests/test_expression_coverage.py, both of which have
caught real omissions.
"""

from __future__ import annotations

import re
from pathlib import Path

from scripts.runtime_markup import workspace_markup
from scripts.update_contracts import (COMMAND, check_manifest,
                                      committed_manifest, load_decisions,
                                      selectors_in_use,
                                      world_control_sites, world_markup)

ROOT = Path(__file__).resolve().parents[1]
INDEX = (ROOT / "web" / "index.html").read_text(encoding="utf-8")

WORLD = world_markup(INDEX)

PERSISTENT = "PERSISTENT"

DECISIONS = load_decisions().WORLD

#: Where each control lives, as committed. The mode name is the surface that
#: reveals it, and every mode named here must have a trigger that is itself
#: PERSISTENT. Read raw so the layout tests below still run while the
#: manifest is stale; test_the_manifest_is_what_the_markup_generates holds
#: it to the source.
HOME = committed_manifest("world")["controls"]

#: Controls whose trigger is a mode, so the mode itself must be summonable
#: from something always on screen. Hand-written, in decisions.py.
MODE_TRIGGERS = DECISIONS["mode_triggers"]


def _identified_controls() -> set[str]:
    return set(world_control_sites(WORLD))


def test_the_manifest_is_what_the_markup_generates():
    """Homes, counts and pending decisions all match a fresh generation."""
    check_manifest("world")


def test_every_world_control_declares_where_it_is_reached():
    """The whole point: a redesign cannot silently drop a feature."""
    orphans = sorted(_identified_controls() - set(HOME))
    assert orphans == [], (
        f"{len(orphans)} World controls have no home in "
        "tests/contracts/world_controls.json, so the redesign may have "
        "orphaned them or they were added without being placed: "
        + ", ".join(orphans) + f". Run `{COMMAND}`, review "
        "`git diff tests/contracts/`, and commit.")


def test_the_table_does_not_outlive_the_markup():
    """A stale entry hides a control that has actually gone."""
    stale = sorted(set(HOME) - _identified_controls())
    assert stale == [], (
        f"{len(stale)} controls are classified but no longer in the World "
        "markup: " + ", ".join(stale) + ". Record each in RETIRED (why) or "
        f"RENAMED (what it became, and why) in tests/contracts/decisions.py, "
        f"then run `{COMMAND}` and commit the diff.")


def test_every_mode_is_summonable_from_something_always_visible():
    """A mode reachable only from inside another mode is a trapped feature."""
    used = {home for home in HOME.values() if home.startswith("MODE:")}
    for mode in sorted(used):
        trigger = MODE_TRIGGERS.get(mode)
        assert trigger, (f"{mode} names no trigger; add one to "
                         "WORLD['mode_triggers'] in tests/contracts/decisions.py")
        assert HOME.get(trigger) == PERSISTENT, (
            f"{mode} is opened by {trigger}, which is not itself always "
            "visible, so the mode can only be reached by luck")


def test_nested_controls_hang_off_something_reachable():
    """NESTED means "revealed by", not "hidden behind nothing"."""
    for control, home in sorted(HOME.items()):
        if not home.startswith("NESTED:"):
            continue
        parent = home.split(":", 1)[1]
        assert parent in HOME or parent in DECISIONS["nested_roots"], (
            f"{control} is nested under {parent}, which is not itself placed")


def test_every_declared_panel_still_encloses_something():
    """A panel rule nothing matches is a decision about markup that has gone,
    and would silently re-home the next control that reuses the name."""
    used = selectors_in_use(world_control_sites(WORLD))
    unused = sorted(set(DECISIONS["panels"]) - used)
    assert unused == [], (
        "these WORLD panels in tests/contracts/decisions.py enclose no "
        f"control any more: {unused}")
    gone = sorted(set(DECISIONS["controls"]) - _identified_controls())
    assert gone == [], (
        "these WORLD per-control decisions name controls that are gone: "
        f"{gone}")


def test_no_feature_is_locked_behind_an_unavailable_view():
    """Availability may disable a view; it may not remove a whole tool.

    An unavailable map view reports itself honestly and stays in the library.
    A control that vanishes when its view is missing is a feature the author
    cannot discover exists.
    """
    for element in re.finditer(r"<button\b[^>]*\bdata-layer=[^>]*>", WORLD):
        markup = element.group(0)
        if "disabled" in markup:
            assert "title=" in markup, (
                "a disabled view must say why it is unavailable")


STYLES = (ROOT / "web" / "styles.css").read_text(encoding="utf-8")


def test_the_layout_guard_sits_below_the_desktop_windows_own_floor():
    """Not a phone breakpoint: CartoVox is a desktop application.

    `desktop/launcher.py` refuses a window narrower than 960px, so the
    floating layout always applies in the app itself. The guard exists for the
    other way CartoVox is used -- served to a browser, where a window can be any
    width at all -- and it has to stay below the shell's floor, or the app
    could open into the stacked fallback.
    """
    launcher = (ROOT / "desktop" / "launcher.py").read_text(encoding="utf-8")
    floor = re.search(r'"min_size":\s*\((\d+),', launcher)
    assert floor, "the desktop shell no longer declares a minimum window size"
    guard = re.search(r"@media \(min-width: (\d+)px\) \{", STYLES)
    assert guard, "the World layout guard is missing"
    assert int(guard.group(1)) <= int(floor.group(1)), (
        f"the layout guard ({guard.group(1)}px) is above the desktop window's "
        f"minimum ({floor.group(1)}px), so the app can open into the fallback")


def test_the_floating_layout_is_a_wide_viewport_affordance():
    """Floating chrome needs room to float, and a phone has none.

    Measured at 390x844 before this was scoped: the world card, the head, the
    sculptor, Render Studio, the reading key and the resolution claim all
    landed on each other and on a 195px map. The stacked layout stands
    underneath, which is the right arrangement on a narrow screen anyway --
    one thing at a time, in order.
    """
    start = STYLES.index("World workspace — the map is the workspace")
    block = STYLES[start:STYLES.index("\n/* Project findings:", start)]
    assert "@media (min-width: 900px) {" in block
    # The layout rules live inside it, not beside it.
    assert block.index("@media") < block.index("#tab-studio .map-viewport")
    assert block.index("@media") < block.index("#map-resolution-badge")


def test_the_dock_ramp_is_not_scoped_to_a_width():
    """A theme rule is not a layout rule.

    Splitting it was tried: the World chrome is only a scrim inside the
    redesign's query, so handing it back to the theme below that looked
    principled. Measured, it was worse -- Parchment Light went from 37
    failing pairs to 59 -- because below the breakpoint the workspace has no
    designed layout at all, an unstyled column that already fails 22 pairs in
    CartoVox Dark. The packaged window cannot go below 960px wide, so that
    layout wants designing, not a second token list.
    """
    source = re.sub(r"/\*.*?\*/", "", STYLES, flags=re.S)
    marker = "--ink:    var(--dock-ink)"
    start = source.index(marker)
    assert marker not in source[start + 1:], "one exemption, in one place"

    selector = source[:start].rsplit("}", 1)[-1]
    assert "#tab-studio #world-context-panel" in selector
    assert ".cell-inspector" in selector
    # Every brace before the rule, balanced: an odd one open means a @media
    # wraps it. Counting beats a fixed window, which the last comment
    # outgrew.
    scopes=[]
    for token in re.finditer(r'([^{}]+)\{|}',source[:start]):
        if token.group(1) is not None:scopes.append(token.group(1).rsplit(';',1)[-1].strip())
        elif scopes:scopes.pop()
    assert not any(scope.startswith('@media') for scope in scopes), (
        "the dock ramp must not sit inside a @media block; @layer is allowed")

def test_a_tool_the_author_opened_comes_above_the_ambient_chrome():
    """Order, low to high: map, ambient chrome, docked tools, modes, head.

    The world card and the planet are always there; a cell inspector or a lab
    is something the author just asked for, in the same corner. Measured with
    the wrong order: the lore overlay opened at z-index 7 and the planet
    covered it at 9, so pressing the button appeared to do nothing.
    """
    chrome = re.findall(
        r"#tab-studio #(?:world-context-panel|world-planet|map-layer-legend|"
        r"map-resolution-badge) \{[^}]*?z-index: (\d+)", STYLES, re.S)
    assert len(chrome) == 4, "expected four ambient chrome surfaces"
    # Docked tools live at 6 and 7 in dashboard-shell.css and styles.css.
    assert all(int(z) < 6 for z in chrome), (
        f"ambient chrome at z-index {chrome} would cover a docked tool")


def test_a_closed_workbench_is_gone_rather_than_a_stub():
    """They stopped being boxes in the column and became panels.

    Two mid-height disclosures were stacked in the right column -- wider than
    the planet above them, taller than everything once opened, and the only
    things on the surface that were neither ambient chrome nor a summoned
    mode. That shape was left over from the stacked layout, where a
    disclosure growing downward cost nothing. Closed, they now take no space
    at all, exactly as the map library does.
    """
    block = STYLES[STYLES.index(
        "#tab-studio > .studio-layout .sculptor:not([open])"):]
    block = block[:block.index("}") + 1]
    assert "display: none" in block


def test_docked_tools_start_below_the_floating_head():
    """A tool opening behind the head loses its own title bar."""
    start = STYLES.index("#tab-studio #map-viewport > :is(.cell-inspector")
    block = STYLES[start:STYLES.index("}", start) + 1]
    assert "top: 62px" in block
    assert "max-height: calc(100% - 128px)" in block


def test_the_world_card_stops_above_the_reading_key():
    """The card scrolls; the key never gives way.

    A world with more findings makes the card taller. On the older Anoren
    project it grew straight through the key at the foot of the same column,
    and the key is how the map is read.
    """
    start = STYLES.index("#tab-studio #world-context-panel {")
    block = STYLES[start:STYLES.index("}", start) + 1]
    # Derived from the key's own reserve rather than a flat guess -- see
    # test_the_card_and_the_key_share_one_reserve for why the guess failed.
    assert "var(--world-key-reserve)" in block
    assert "overflow: auto" in block

SHELL_JS = (ROOT / "web" / "dashboard-shell.js").read_text(encoding="utf-8")
SHELL_CSS = (ROOT / "web" / "dashboard-shell.css").read_text(encoding="utf-8")


def test_fullscreen_joins_the_row_of_map_actions():
    """It was pinned to the surface's top-left, which the head now covers.

    The button still rendered; hit-testing said `btn-toggle-world-panel`
    owned those pixels, so to an author it had simply gone. Fullscreen is a
    map action and the surface already has a row of them.
    """
    block = SHELL_JS[SHELL_JS.index("function enhanceMapSurface"):]
    block = block[:block.index("\n  }")]
    assert "':scope > .map-hud .map-hud-tools'" in block
    assert "actions.appendChild(button)" in block
    # A surface with no such row keeps the corner it always had.
    assert "surface.appendChild(button)" in block
    assert "map-fullscreen-toggle-docked" in SHELL_CSS


def test_docked_fullscreen_updates_its_accessible_state():
    """The World control must announce the state it actually entered."""
    block = SHELL_JS[SHELL_JS.index("function updateFullscreenButtons"):]
    block = block[:block.index("function toggleSurfaceFullscreen")]
    assert ":scope > .map-hud .map-fullscreen-toggle" in block
    assert "setAttribute('aria-pressed'" in block
    assert "Exit fullscreen" in block


def test_fullscreen_falls_back_when_an_embedded_api_silently_noops():
    """Native success upgrades an immediate fallback only if state agrees."""
    block = SHELL_JS[SHELL_JS.index("async function toggleSurfaceFullscreen"):]
    block = block[:block.index("function enhanceMapSurface")]
    native = block.index("surface.requestFullscreen")
    fallback = block.index("fallbackSurface = surface")
    upgrade = block.index("Promise.resolve(nativeRequest).then")
    verify = block.index("document.fullscreenElement === surface")
    assert fallback < native < upgrade < verify
    assert "requestToken !== fullscreenRequestToken" in block


def test_the_card_and_the_key_share_one_reserve():
    """Neither may guess how much room the other needs.

    A flat 200px cap assumed the key was always the elevation ramp. A class
    view puts 27 Köppen swatches in it, the key grew to 113px, and the card
    ran 37px into it -- the reported "scale on top of the active world box".
    """
    assert "--world-key-reserve:" in STYLES
    card = STYLES[STYLES.index("#tab-studio #world-context-panel {"):]
    card = card[:card.index("}")]
    assert "var(--world-key-reserve)" in card
    key = STYLES[STYLES.index("#tab-studio #map-layer-legend {"):]
    key = key[:key.index("}")]
    assert "max-height: var(--world-key-reserve)" in key
    # And the card is what scrolls, never the key.
    assert "overflow: auto" in card


def test_the_library_reads_down_its_own_column():
    """Its controls were built for a full-width strip.

    Moved into a 392px column they kept that shape: the layer bar overflowed
    its own box by 894px and the category bar by 458px, both as horizontal
    scrollers inside a tall panel with room to spare.
    """
    block = STYLES[STYLES.index("#tab-studio #generated-map-library .map-category-bar"):]
    block = block[:block.index("/* The sculptor's tool groups")]
    assert "flex-wrap: wrap" in block
    assert "grid-template-columns: minmax(0, 1fr)" in block
    assert block.count("overflow-x: visible") >= 2
    assert "white-space: normal" in block


def test_the_sculptor_groups_tools_and_settings_inside_its_narrow_panel():
    """A named shelf reads vertically; contextual settings no longer overflow."""
    assert 'class="sculpt-tool-shelf"' in WORLD
    assert 'class="sculpt-tool-settings"' in WORLD
    # Grouped by what a tool does with the pointer (2026-09-23): look,
    # paint with a brush, place a shape, draw along a line, guard ground,
    # and the story tools.
    for group in ("Look", "Paint", "Shape", "Draw", "Guard", "Story"):
        assert re.search(rf'<span\b[^>]*>{group}</span>',WORLD)
    assert "grid-template-columns: 56px minmax(0, 1fr)" in STYLES
    assert ".sculpt-tool-group .tool-group { flex-wrap: wrap" in STYLES


def test_an_open_workbench_takes_the_edge_like_the_library():
    """The same shape as the other summoned panel, for the same reasons."""
    block = STYLES[STYLES.index("#tab-studio > .studio-layout .sculptor,"):]
    block = block[:block.index(
        "#tab-studio > .studio-layout .sculptor:not([open])")]
    assert "width: min(392px, 82vw)" in block
    assert "overflow: auto" in block
    # Its summary stays put while the body scrolls, so the way out is always
    # on screen.
    assert "position: sticky" in STYLES[
        STYLES.index("#tab-studio > .studio-layout .sculptor > summary"):
        STYLES.index("While one is open the head steps aside")]


def test_only_one_workbench_is_open_at_a_time():
    """Both claim the same edge, so two open would hide one behind the other
    with nothing to say which is in front."""
    block = PANEL_JS[PANEL_JS.index("function setWorkbenchOpen"):]
    block = block[:block.index("function setupRightEdgeExclusion")]
    assert "id === panelId" in block
    assert "panel.open = wanted" in block


def test_the_workbenches_are_opened_from_the_head():
    head = WORLD[WORLD.index('<div class="panel-head map-head">'):
                 WORLD.index('<section id="world-empty-state"')]
    assert 'id="btn-open-sculptor"' in head
    assert 'id="btn-open-render"' in head
    assert 'aria-controls="editor-toolbar"' in head
    assert 'aria-controls="render-studio"' in head

def test_the_reading_key_stacks_instead_of_spanning():
    """`.map-layer-legend` is a three-column grid built for a page-wide strip.

    Floated into a card it kept head | classes | overlays as columns, and the
    classes column collapsed to 5px against 156px chips: every swatch and
    every class name clipped out of sight. A key nobody can read is the exact
    thing the persistent reading band exists to prevent.
    """
    start = STYLES.index("#tab-studio #map-layer-legend {")
    block = STYLES[start:STYLES.index("}", start)]
    assert "grid-template-columns: minmax(0, 1fr)" in block
    options = STYLES[STYLES.index(
        "#tab-studio #map-layer-legend .map-filter-options"):]
    options = options[:options.index("}")]
    assert "max-height: none" in options
    assert "overflow: visible" in options


def test_the_bar_takes_the_occasional_control_not_the_constant_one():
    """The spare room goes to what is reached rarely.

    Choosing which of 45 drawings to look at is the most-used control in the
    workspace and belongs where an author looks first. Export is the
    opposite: reached once a world is finished, not while reading it. The
    first attempt had these the wrong way round.
    """
    hud = WORLD[WORLD.index('<div class="map-hud">'):
                WORLD.index('<div class="zoom-controls"')]
    assert 'class="map-hud-view"' in hud
    assert 'id="btn-export-dropdown"' in hud
    assert 'id="map-detail-select"' in hud
    assert 'id="btn-toggle-map-library"' not in hud, (
        "the map library is a primary control and does not belong in the bar")

    head = WORLD[WORLD.index('<div class="panel-head map-head">'):
                 WORLD.index('<section id="world-empty-state"')]
    assert 'id="btn-toggle-map-library"' in head
    assert 'id="map-view-name"' in head
    # Moved, not duplicated.
    assert 'id="btn-export-dropdown"' not in head
    assert 'id="map-detail-select"' not in head


def test_every_hud_group_takes_back_its_own_pointer_events():
    """`.map-hud` is pointer-events: none so a drag across it pans the map.

    Each group inside puts them back at every width. A group that forgets
    renders perfectly and cannot be clicked -- which is how the relocated
    controls arrived in the compact layout.
    """
    hud_start = STYLES.index(".map-hud {")
    hud_block = STYLES[hud_start:STYLES.index("}", hud_start)]
    assert "z-index: 4" in hud_block
    assert "pointer-events: none" in hud_block

    view_start = STYLES.index(".map-hud-view {")
    view_block = STYLES[view_start:STYLES.index("}", view_start)]
    assert "pointer-events: auto" in view_block


def test_the_world_card_and_right_edge_tools_use_independent_clearance():
    """Variable class keys may shorten the World card, but must never resize
    the right-edge library and tools that only need to clear the fixed dock.
    """
    assert "--world-dock-inset:" in STYLES
    assert "--world-bar-clearance:" in STYLES
    start = STYLES.index("#tab-studio #world-context-panel {")
    block = STYLES[start:STYLES.index("}", start)]
    assert "var(--world-dock-inset)" in block
    assert "var(--world-readout-clearance" in block
    dock = (ROOT / "web" / "map-dock.js").read_text(encoding="utf-8")
    assert "--world-bar-clearance" in dock
    assert "--world-readout-clearance" in dock
    # The two ambient map instruments still sit above the stable dock.
    for selector in ("#tab-studio #map-layer-legend {",
                     "#tab-studio #map-resolution-badge {"):
        chunk = STYLES[STYLES.index(selector):]
        chunk = chunk[:chunk.index("}")]
        assert "bottom: var(--world-bar-clearance)" in chunk, selector

GLOBE_JS = (ROOT / "web" / "globe.js").read_text(encoding="utf-8")
APP_JS = (ROOT / "web" / "app.js").read_text(encoding="utf-8")
PANEL_JS = (ROOT / "web" / "world-panel-manager.js").read_text(
    encoding="utf-8")


def test_the_planet_can_be_put_away():
    """A globe turning in the corner is a moving object beside a still map.

    Most of the time an author is reading a flat plate and the planet is
    peripheral motion they did not ask for.
    """
    hud = WORLD[WORLD.index('<div class="map-hud">'):
                WORLD.index('<div class="zoom-controls"')]
    assert 'id="btn-toggle-planet"' in hud
    assert 'aria-controls="world-planet"' in hud
    assert "#tab-studio #world-planet.is-put-away { display: none; }" in STYLES


def test_putting_the_planet_away_stops_it_rendering():
    """Hidden is not the same as cheap.

    The loop spins a sphere and redraws a WebGL scene sixty times a second
    regardless of whether anything is on screen to see it.
    """
    loop = GLOBE_JS[GLOBE_JS.index("  animate() {"):]
    loop = loop[:loop.index("\n  }")]
    assert "this.canvas?.offsetParent" in loop
    assert loop.index("offsetParent") < loop.index("this.renderer.render"), (
        "the guard must come before the draw call, or it saves nothing")


def test_the_choice_survives_a_reload_and_a_reset_clears_it():
    """An author who put the planet away should not do it again per world.

    It is a display preference and nothing else, so a reset to defaults
    brings the planet back -- which is why it is CLEAR rather than RETAIN in
    the storage-ownership table.
    """
    assert "PLANET_VISIBLE_KEY = 'cartovox.worldPlanetVisible'" in PANEL_JS
    assert "storage.setItem(PLANET_VISIBLE_KEY" in PANEL_JS
    assert "catch (_error)" in PANEL_JS[
        PANEL_JS.index("function planetIsVisible"):PANEL_JS.index("function applyPlanetVisibility")]
    settings = (ROOT / "web" / "app-settings.js").read_text(encoding="utf-8")
    assert "'cartovox.worldPlanetVisible'," in settings


def test_showing_the_planet_again_tells_the_renderer_to_resize():
    """A canvas sized while display:none comes back at zero."""
    apply_fn = PANEL_JS[PANEL_JS.index("function applyPlanetVisibility"):]
    apply_fn = apply_fn[:apply_fn.index("function setupPlanetToggle")]
    assert "new context.Event('resize')" in apply_fn

def test_the_right_edge_holds_one_panel_at_a_time():
    """Every right-side tool follows one declared dock rule.

    Opening a second while one was open used to put it behind the first, which
    read as the button doing nothing. Pairwise exclusions cannot keep up with
    the full set of inspectors, labs and workbenches, so the zone owns it.
    The one exception is deliberate: a panel the author pinned stays open
    beside the next (design audit, 2026-10-02).
    """
    block = PANEL_JS[PANEL_JS.index("const WORLD_PANEL_ZONES"):]
    block = block[:block.index("function setupWorkbenchToggles")]
    assert "right: Object.freeze([" in block
    assert "function claimWorldPanel(panelId, options = {})" in block
    assert "WORLD_PANEL_ZONES[zone].forEach" in block
    assert "if (otherId !== panelId && otherId !== pinnedPanelId) {" in block
    assert "hideWorldPanel(otherId, options);" in block
    assert "'atlas:claim-world-panel'" in block


def test_the_exclusion_does_not_depend_on_listener_order():
    """The shell registers its collapse handler at DOMContentLoaded and this
    at app setup, so the class has already flipped by the time this runs.

    The first attempt read it inline and therefore never fired.
    """
    block = PANEL_JS[PANEL_JS.index("function setupRightEdgeExclusion"):]
    block = block[:block.index("function captureWorldWorkspacePanels")]
    assert "context.setTimeout?.(" in block
    assert "!library.classList?.contains('is-panel-collapsed')" in block
    # And closing the library from here must not re-enter the exclusion.
    assert "closingRightEdge" in block


def test_map_detail_is_one_control_not_a_word_beside_a_select():
    """Only the select wore the bar's clothes, so its label sat bare on the
    map next to it."""
    start = STYLES.index("#tab-studio .map-hud-view .map-detail-control {")
    block = STYLES[start:STYLES.index("}", start)]
    assert "background: var(--map-scrim-soft)" in block
    assert "border: 1px solid var(--line-strong)" in block
    # The select drops its own frame so the pair reads as one chip.
    inner = STYLES[STYLES.index(
        "#tab-studio .map-hud-view .map-detail-control > #map-detail-select"):]
    inner = inner[:inner.index("}")]
    assert "border: 0" in inner
    # Its colour only: the shorthand took the select's chevron with it, so
    # Map appearance's Detail had no arrow (UI audit 3.3).
    assert "background-color: transparent" in inner


def test_the_library_summary_stacks_instead_of_overlapping_itself():
    """A two-column flex row built for a page-wide strip.

    In a 392px panel the "43 of 45 views" badge landed on top of the
    "Generated views" label, overlapping it by 33px.
    """
    start = STYLES.index("#tab-studio #generated-map-library .map-browser-summary")
    block = STYLES[start:STYLES.index("}", start)]
    assert "display: block" in block
    actions = STYLES[STYLES.index(
        "#tab-studio #generated-map-library .map-browser-actions"):]
    actions = actions[:actions.index("}")]
    assert "flex-wrap: wrap" in actions


def test_the_library_says_which_things_contain_which():
    """It read as one flat list because the sizes said the opposite of the
    structure: group headings at 10.5px over views at 12.5px, so an item
    looked more important than the section holding it.

    Sections are now quiet uppercase labels with a rule under the row, and
    the views are the loud part -- they are what an author is choosing.
    """
    section = STYLES[STYLES.index(
        "#tab-studio #generated-map-library .map-category-btn {"):]
    section = section[:section.index("}")]
    assert "text-transform: uppercase" in section
    assert "letter-spacing" in section
    assert "var(--dock-ink-3)" in section

    bar = STYLES[STYLES.index(
        "#tab-studio #generated-map-library .map-category-bar {"):]
    bar = bar[:bar.index("}")]
    assert "border-bottom" in bar


def test_the_style_select_left_nothing_behind_it():
    """Removing a control is only safe if it was a second door.

    All eight of its options are views in the map library -- seven under
    Cartography, Physical relief under Terrain & geology -- so every one of
    them is still one click away. This checks that against the registry
    rather than against my memory of it.
    """
    from world.map_catalog import STATIC_MAP_VIEWS, STYLE_TITLES

    was_offered = ("relief", "style_tolkien", "style_nautical", "style_modern",
                   "style_political", "style_realms", "style_ink",
                   "style_grimdark")
    # The catalog builds a `style_<key>` view for each of these, and lists the
    # rest of the views outright.
    reachable = {f"style_{key}" for key in STYLE_TITLES}
    reachable.update(view["id"] for view in STATIC_MAP_VIEWS)
    missing = sorted(set(was_offered) - reachable)
    assert missing == [], (
        f"{missing} was reachable only from the style select; removing it "
        "would hide those views")


def test_the_head_still_names_the_view_on_screen():
    """The select was also the only always-visible label for the current
    view. The library names it too, but the library closes."""
    assert 'id="map-view-name"' in WORLD
    catalog = (ROOT / "web" / "map-catalog.js").read_text(encoding="utf-8")
    body = catalog[catalog.index("function selectMapView"):]
    body = body[:body.index("\n      function prepareGenerationModal")]
    assert "node('map-view-name')" in body
    # The catalog's field is `title`. Reading a field that is not there
    # printed the raw id -- "style_tolkien" in the head, which is worse than
    # the select it replaced.
    assert "viewName.textContent = view.title" in body


def test_the_head_does_not_repeat_the_open_librarys_view_name():
    """The compact name is fallback context, not a duplicate heading."""
    survey = (ROOT / "web" / "survey-sheet.css").read_text(encoding="utf-8")
    selector = (
        "#app #tab-studio .studio-layout:has("
        "#generated-map-library:not(.is-panel-collapsed)) #map-view-name")
    assert selector in survey
    rule = survey[survey.index(selector):]
    rule = rule[:rule.index("}")]
    assert "display: none" in rule


def test_the_inspector_close_button_sits_in_the_corner():
    """`.cell-inspector-head > div` was written for the title block, which
    stacks an eyebrow over a name. It caught the actions block too, so the
    close button stacked under "Report this place" -- 107px in from the
    panel's right edge, 43px down, which is nowhere anyone looks for it.
    """
    start = STYLES.index(".cell-inspector-head > div")
    rule = STYLES[start:STYLES.index("}", start)]
    assert ":not(.cell-inspector-actions)" in rule
    actions = STYLES[STYLES.index(".cell-inspector-actions {"):]
    actions = actions[:actions.index("}")]
    assert "display: flex" in actions


def test_inspecting_a_cell_claims_the_right_edge():
    """The inspector opens at z-index 6 against the library's 12.

    Clicking a cell with the library open drew the whole panel underneath
    it -- measured, the close button hit-tested as `.map-browser-actions`.
    Inspecting is a deliberate act, so it takes the edge.
    """
    app = (ROOT / "web" / "app.js").read_text(encoding="utf-8")
    inspector = (ROOT / "web" / "cell-inspector.js").read_text(encoding="utf-8")
    body = inspector[inspector.index("async function inspect"):]
    body = body[:body.index("elements.cellInspector.classList?.remove('hidden')")]
    assert "context.claimWorldPanel?.('cell-inspector')" in body

    helper = PANEL_JS[PANEL_JS.index("function claimWorldPanel"):]
    helper = helper[:helper.index("function clearRightEdge")]
    assert "WORLD_PANEL_ZONES[zone].forEach" in helper
    assert "hideWorldPanel(otherId, options)" in helper


def test_every_relabel_says_why_and_is_what_the_app_says():
    """A visible relabel with no identity change cannot go through RENAMED,
    so it is recorded in RELABELLED; the record is held to the same
    standard: a reason, and the new words really on screen."""
    relabelled = load_decisions().RELABELLED
    assert relabelled
    # Index plus the App settings markup it mounts on first open (49e3d7bc).
    source = "\n".join(
        path.read_text(encoding="utf-8")
        for path in (ROOT / "web").glob("*.js")) + workspace_markup(ROOT)
    for identity, (old, new, why) in relabelled.items():
        assert why.strip(), f"{identity} was relabelled without a reason"
        assert old != new, identity
        assert new in source, (
            f"{identity} is recorded as relabelled to {new!r}, which the app "
            "does not say")
