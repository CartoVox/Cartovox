"""The near-caption classifier behind the UFL3 quality pass.

A tip that only restates a control's caption ("Close" on Close) is not an
explanation. These cases pin the three rules the owner set: equality after
normalisation, caption plus at most two words, and short tips that are at
least 80% caption words -- and they pin the tips that must stay unflagged.
"""
from __future__ import annotations

import pytest

from e2e.control_tip_quality import near_caption_reason


def reason(caption: str, tip: str, aria: str = "") -> str:
    return near_caption_reason(caption, aria, tip)


def test_tip_equal_to_caption_after_case_and_punctuation():
    assert reason("Close", "Close") == "tip repeats the caption"
    assert reason("Reset all", "reset all.") == "tip repeats the caption"
    assert reason("Close", "Close  ·  key W") == "tip repeats the caption"
    assert reason("Close", "Close (Esc)") == "tip repeats the caption"
    assert reason("Close", "Close (Ctrl+W)") == "tip repeats the caption"


def test_articles_do_not_make_a_caption_new():
    assert reason("Show rivers", "Show the rivers") == "tip repeats the caption"
    assert reason("Reset", "Reset the") == "tip repeats the caption"


def test_caption_plus_at_most_two_words_is_flagged():
    assert reason("Reset", "Reset the view") == "caption plus 1 word"
    assert reason("Show rivers", "Show rivers on map") == "caption plus 2 words"
    assert reason("Show rivers", "Show the rivers layer on the map") == ""


def test_short_tips_sharing_eighty_percent_are_flagged():
    # "Panel" is the only shared word; 33% is below the threshold.
    assert reason("Close panel", "Shut panel now") == ""
    assert reason("Close panel", "Close panel now") == "caption plus 1 word"
    # Four tip words sharing one caption word (25%, below 80%).
    assert reason("Close panel", "Shut panel and hold now") == ""
    # Five tip words is the cutoff, even when every word is the caption's.
    assert reason("Close panel", "Close the panel with great care") == ""


def test_ratio_rule_catches_reordered_short_tips():
    # Word order differs, so equality misses it; all tip words are the caption's.
    assert reason("Reset view", "View reset") == "100% of the tip's words are the caption"
    # A short tip inside a longer name is still all caption words.
    assert reason("Reset the map view", "Map view") == "100% of the tip's words are the caption"


def test_explanations_with_a_consequence_are_not_flagged():
    assert reason("Close", "Close this panel; your changes stay.") == ""
    assert reason("Undo", "Undo every change since the panel opened.") == ""
    assert reason("Show rivers", "Show the rivers layer on the map; it does not change the world.") == ""
    assert reason("Reset", "Reset the view to the last saved world.") == ""


def test_accessible_name_is_used_for_icon_only_controls():
    assert reason("", "Settings", aria="Settings") == "tip repeats the accessible name"
    assert reason("", "Settings and language", aria="Settings") == "accessible name plus 2 words"
    assert reason("", "Open settings and choose language, theme and motion", aria="Settings") == ""


def test_icon_only_tip_named_by_its_own_first_clause_is_not_flagged():
    # ui-hints takes an icon-only control's name from the title before a
    # colon; the rest of the sentence is the explanation.
    assert reason("", "Close panel: your changes stay.", aria="Close panel") == ""


def test_empty_graphic_tip_is_untouched():
    assert reason("Close", "") == ""
    assert reason("", "") == ""


@pytest.mark.parametrize("caption,tip", [
    ("Save world", "Save this world to the Library."),
    ("Publish", "Publish the atlas plate as a print-ready image."),
    ("Preview", "Preview the map before you save it."),
])
def test_ordinary_explanations_pass(caption, tip):
    assert reason(caption, tip) == ""


def test_allowlist_names_reviewed_false_positives_only():
    from e2e.control_tip_quality import ALLOWLIST, allowlist_reason

    assert all(reason and " " not in reason for reason in ALLOWLIST.values())
    assert allowlist_reason({}, "id:create-route-change") == "explains"
    assert allowlist_reason({}, "id:not-reviewed") == ""
    download = {"class": "world-facts-download", "aria": "Download Realms as CSV",
                "tip": "Download Realms as CSV", "text": "CSV"}
    assert allowlist_reason(download, "sig:whatever") == "explains"
    close = {"class": "icon-btn", "aria": "Close Torus workshop",
             "tip": "Close Torus workshop", "text": "×"}
    assert allowlist_reason(close, "sig:other") == "closes"
    # A tip that says more than the name is never allowlisted by the pattern.
    assert allowlist_reason({"class": "icon-btn", "aria": "Close panel",
                             "tip": "Close this panel; your changes stay."}, "") == ""
    assert allowlist_reason({"class": "icon-btn", "aria": "Delete world",
                             "tip": "Delete world"}, "") == ""
