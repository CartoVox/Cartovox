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
