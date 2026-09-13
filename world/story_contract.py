"""Bounded, explicit story checks; prose suggestions never change a brief."""
from __future__ import annotations

import re
from typing import Any

MAJOR_CONTINENT_KM2 = 2_000_000
CONTINENT_METHOD = (
    "Count connected landmasses of at least 2 million km² on the structural "
    "preview. Smaller islands do not count; the final simulation can change coastlines."
)
_NUMBERS = dict(zip(
    "zero one two three four five six seven eight nine ten eleven twelve".split(),
    range(13),
))
_COUNT = r"(?P<count>" + "|".join(_NUMBERS) + r"|[0-9]{1,2})"
_CONTINENTS = _COUNT + r"\s+(?:(?:major|great)\s+)?continents?\b"
_EXACT = re.compile(r"(?:exactly\s+|only\s+)?" + _CONTINENTS, re.I)
#: A count CartoVox can check is one the author states about the world, not one
#: buried in a clause about somebody's navy. It may open a sentence, or
#: follow a naming of the world — and that naming is allowed a few adjectives
#: in it, because "a ringed world of three continents" is exactly the
#: sentence authors write and the old pattern read nothing at all in it.
_THESIS = re.compile(
    r"(?:^|[.!?]\s+)(?:(?:a|the|this|one)\s+(?:[\w-]+\s+){0,3}"
    r"world\s+(?:of|with|has|contains|holds)\s+)?"
    r"(?:exactly\s+|only\s+)?" + _CONTINENTS, re.I,
)


def rule_text(rule: Any) -> str:
    return str(rule.get("rule", "") if isinstance(rule, dict) else rule).strip()


def _count(match: re.Match) -> int:
    token = match["count"].lower()
    return _NUMBERS[token] if token in _NUMBERS else int(token)


def exact_continent_count(rule: Any) -> int | None:
    """Accept standalone exact counts, never the number inside a longer ask."""
    match = _EXACT.fullmatch(rule_text(rule).rstrip(". "))
    return _count(match) if match else None


def continent_suggestion(thesis: str, must_have: list) -> dict | None:
    thesis = thesis.strip()
    matches = list(_THESIS.finditer(thesis))
    # A choice or conflicting declarations needs the author, not first-match wins.
    if not matches or len({_count(match) for match in matches}) != 1:
        return None
    match = matches[0]
    remainder = thesis[match.end():].split(".", 1)[0]
    if re.search(r"\b(or|perhaps|maybe|formerly|once|used to)\b", remainder, re.I):
        return None
    count = _count(match)
    existing = [rule_text(rule) for rule in must_have
                if exact_continent_count(rule) is not None]
    return {
        "field": "must_have.continent_count", "control": "brief-must-have",
        "value": str(count), "label": f"exactly {count} major continent{'s' if count != 1 else ''}",
        "evidence": match.group().lstrip(".!? "),
        "agrees": {exact_continent_count(rule) for rule in must_have
                   if exact_continent_count(rule) is not None} == {count},
        "current": existing, "replace_rules": existing,
        "method": CONTINENT_METHOD,
    }
