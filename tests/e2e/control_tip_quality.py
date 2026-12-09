"""Flag hover explanations that add nothing beyond the control's own name.

The owner's second pass on UFL3: a tooltip that only repeats the caption
("Close" on a Close button, "Reset" on Reset) explains nothing. This helper
is measurement only -- it classifies a tip against the control's visible
caption and accessible name; the crawler reports the result and a later
change decides what to rewrite.

A tip is a near-caption when, after lower-casing and dropping punctuation
and articles:

* it equals the name, or
* it is the name plus at most two words, or
* it is fewer than five words long and at least 80% of those words appear
  in the name.

The rule is deliberately narrow: a tip that adds a consequence ("Close this
panel; your changes stay.") is not flagged even though it starts with the
same verb.
"""

from __future__ import annotations

import re
from collections import Counter

#: Articles dropped before a tip is compared with its name. The interface is
#: audited in English, matching the crawler's default language.
ARTICLES = frozenset({"a", "an", "the"})

#: A keyboard shortcut printed after the caption or the tip is not part of
#: either explanation. This is the same suffix the missing-tip scan removes.
SHORTCUT = re.compile(
    r"\s*(?:·\s*(?:key \S+|[⌘⌥⇧⌃]+\S+)"
    r"|\((?:[A-Z]|Esc|Enter|Delete|[⌘⌥⇧⌃][^)]*|(?:Ctrl|Cmd|Alt|Shift)[+/][^)]*)\))\.?$",
    re.IGNORECASE)


def strip_shortcut(text: str) -> str:
    """The words of a caption or tip without a trailing shortcut key."""
    return SHORTCUT.sub("", text or "").strip()


def words(text: str) -> list[str]:
    """Normalised words: lower-case, no punctuation, no articles."""
    folded = strip_shortcut(text).casefold()
    cleaned = re.sub(r"[^\w]+", " ", folded, flags=re.UNICODE)
    return [word for word in cleaned.split() if word not in ARTICLES]


def _contains(name: list[str], tip: list[str]) -> bool:
    """Every name word occurs in the tip (counting duplicates)."""
    return not (Counter(name) - Counter(tip))


def _shared(name: list[str], tip: list[str]) -> int:
    """How many of the tip's words the name also uses (counting duplicates)."""
    return sum((Counter(name) & Counter(tip)).values())


def near_caption_reason(caption: str, aria: str, tip: str) -> str:
    """Why `tip` adds nothing to the control's name, or "" when it explains.

    `caption` is the visible words (empty for an icon-only control); `aria`
    is the accessible name. Either is compared, caption first, so a tip that
    only restates what the reader can already see or hear is flagged.
    """
    tip_words = words(tip)
    if not tip_words:
        return ""
    names = [caption, aria]
    for index, name in enumerate(names):
        name_words = words(name)
        if not name_words:
            continue
        named = "caption" if index == 0 else "accessible name"
        if tip_words == name_words:
            return f"tip repeats the {named}"
        extra = len(tip_words) - len(name_words)
        if 0 < extra <= 2 and _contains(name_words, tip_words):
            plural = "word" if extra == 1 else "words"
            return f"{named} plus {extra} {plural}"
        if len(tip_words) < 5:
            share = _shared(name_words, tip_words) / len(tip_words)
            if share >= 0.8:
                return f"{share:.0%} of the tip's words are the {named}"
    return ""


#: Reviewed false positives: tips that do explain, but repeat the control's
#: accessible name, so the ratio rule flags them. One word says why each is
#: safe.
ALLOWLIST = {
    # "Change how this world starts and what it is for" is the effect it has.
    "id:create-route-change": "explains",
    # A full sentence: "Stretch the relief vertically to make differences in
    # height easier to see."
    "id:voxel-relief": "explains",
    # The select's own name says how it reads the chronicle.
    "id:chronicle-scale": "explains",
    # "Tint the realms by their relations with one realm."
    "id:lore-overlay-relations": "explains",
    # "Show worked or undiscovered deposits."
    "id:deposits-status": "explains",
    # "Add a realm, people or ruler to the participants."
    "id:chronicle-event-add-participant": "explains",
}

#: A workshop's close button is named by what it closes ("Close Ringworld
#: workshop"); its caption is only the multiplication sign, so the name is
#: the whole explanation a reader needs.
WORKSHOP_CLOSE = re.compile(r"^Close .+ workshop$", re.IGNORECASE)


def allowlist_reason(row: dict, key: str = "") -> str:
    """The one-word review reason for a flagged control, or "" if unreviewed.

    `row` is the crawler's record: `class`, `aria` and the stripped `tip`
    are what a reviewed entry matches on. Exact ids keep the allowlist small;
    the two generated patterns cover the World facts download buttons (every
    table says what it downloads) and the workshop close buttons.
    """
    if key and key in ALLOWLIST:
        return ALLOWLIST[key]
    classes = set((row.get("class") or "").split())
    if "world-facts-download" in classes:
        return "explains"
    tip = strip_shortcut((row.get("tip") or "").strip())
    aria = (row.get("aria") or "").strip()
    if "icon-btn" in classes and tip == aria and WORKSHOP_CLOSE.match(tip):
        return "closes"
    return ""
