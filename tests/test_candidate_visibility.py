"""Candidate counts shown in Create must match the cards an author receives."""

from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
APP = (ROOT / "web" / "app.js").read_text(encoding="utf-8")
CANDIDATES = (ROOT / "web" / "candidate-workspace.js").read_text(
    encoding="utf-8")
CREATE_CONTROLS = (
    ROOT / "web" / "create-generation-controls.js").read_text(encoding="utf-8")
MARKUP = (ROOT / "web" / "index.html").read_text(encoding="utf-8")


def test_controlled_variations_request_and_describe_all_24_cards():
    assert "[6,12,24,48].includes(count) ? count : 24" in CREATE_CONTROLS
    assert 'id="candidate-variation-count"' in MARKUP
    assert ">Find 24 variations</span>" in MARKUP
    tooltip=MARKUP.split('id="btn-roll-similar"')[1].split("</button>")[0]
    assert "Keep this world's seed" in tooltip
    assert "selected terrain dimensions" in tooltip
    assert "requested variations" in tooltip


def test_the_variations_route_asks_for_all_24_cards_by_default():
    from unittest.mock import patch
    from studio_routes.actions import post_variations
    with patch("world.search.controlled_variations",
               return_value={"results": [], "budget": 48}) as run:
        assert post_variations({"parent_seed": 7}, {}, {}).status == 200
    assert (run.call_args.kwargs["count"], run.call_args.kwargs["budget"]) == (24, 48)


def test_candidate_summary_distinguishes_checked_from_shown():
    assert "function searchSummary(result)" in CANDIDATES
    # How many of the seeds tried met the brief; when fewer met it than the
    # grid holds, the rest are said to be near misses.
    assert "`${passed} of ${checked} passed required checks`" in CANDIDATES
    assert "near miss${misses === 1 ? '' : 'es'}" in CANDIDATES
    assert "passed measurable hard checks" not in CANDIDATES
