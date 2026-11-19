"""Every browser journey is either layout (every layout, every run) or logic
(one layout a run, in rotation), and the split cannot drift unnoticed.

A journey nobody classified keeps every layout (`is_layout` defaults to
layout), so forgetting costs time rather than coverage; this test turns the
forgetting into a failure anyway, so the lists stay the reviewed record.
"""
from __future__ import annotations

from e2e import viewport_classes as vc


def test_every_journey_file_is_classified_exactly_once():
    files = {path.name for path in vc.journey_files()}
    both = vc.LAYOUT & vc.LOGIC
    assert not both, f"in both lists: {sorted(both)}"
    missing = files - (vc.LAYOUT | vc.LOGIC)
    assert not missing, (
        "classify these journeys in tests/e2e/viewport_classes.py "
        f"(python3 tests/e2e/viewport_classes.py says which list): {sorted(missing)}")
    stale = (vc.LAYOUT | vc.LOGIC) - files
    assert not stale, f"no such journey files: {sorted(stale)}"


def test_no_journey_that_reads_the_layout_runs_at_one_layout():
    """A journey that branches on the window, scans for clipping, audits
    accessibility or photographs a baseline keeps every layout."""
    wrong = {path.name: vc.layout_signals(path) for path in vc.journey_files()
             if path.name in vc.LOGIC and vc.layout_signals(path)}
    assert not wrong, f"move these to LAYOUT: {wrong}"


def test_the_whole_app_layout_guards_are_layout():
    for name in ("test_no_clipped_text.py", "test_axe_accessibility.py",
                 "test_visual_baselines.py", "test_region_surfaces_sweep_flow.py"):
        assert vc.is_layout(f"tests/e2e/{name}::test_x[desktop]"), name


def test_an_unclassified_journey_keeps_every_layout():
    assert vc.is_layout("tests/e2e/test_not_written_yet.py::test_x[laptop]")
    logic = sorted(vc.LOGIC)[0]
    assert not vc.is_layout(f"tests/e2e/{logic}::test_x[laptop]")
