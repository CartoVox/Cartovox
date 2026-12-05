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


SHELL_JS = (ROOT / "web" / "dashboard-shell.js").read_text(encoding="utf-8")
SHELL_CSS = (ROOT / "web" / "dashboard-shell.css").read_text(encoding="utf-8")


GLOBE_JS = (ROOT / "web" / "globe.js").read_text(encoding="utf-8")
APP_JS = (ROOT / "web" / "app.js").read_text(encoding="utf-8")
PANEL_JS = (ROOT / "web" / "world-panel-manager.js").read_text(
    encoding="utf-8")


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
