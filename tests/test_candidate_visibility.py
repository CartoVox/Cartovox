"""Candidate counts shown in Create must match the cards an author receives."""

from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
APP = (ROOT / "web" / "app.js").read_text(encoding="utf-8")
CANDIDATES = (ROOT / "web" / "candidate-workspace.js").read_text(
    encoding="utf-8")
CREATE_CONTROLS = (
    ROOT / "web" / "create-generation-controls.js").read_text(encoding="utf-8")
MARKUP = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
SERVER = (ROOT / "studio_routes" / "actions.py").read_text(encoding="utf-8")


def test_controlled_variations_request_and_describe_all_24_cards():
    assert "[6,12,24,48].includes(count) ? count : 24" in CREATE_CONTROLS
    assert 'id="candidate-variation-count"' in MARKUP
    assert ">Find 24 variations</span>" in MARKUP
    tooltip=MARKUP.split('id="btn-roll-similar"')[1].split("</button>")[0]
    assert "Keep this world's seed" in tooltip
    assert "selected terrain dimensions" in tooltip
    assert "requested variations" in tooltip
    assert "count=body.get(\"count\", 24)" in SERVER


def test_candidate_summary_distinguishes_checked_from_shown():
    assert "function searchSummary(result)" in CANDIDATES
    # How many of the seeds tried met the brief; when fewer met it than the
    # grid holds, the rest are said to be near misses.
    assert "`${passed} of ${checked} passed required checks`" in CANDIDATES
    assert "near miss${misses === 1 ? '' : 'es'}" in CANDIDATES
    assert "passed measurable hard checks" not in CANDIDATES
