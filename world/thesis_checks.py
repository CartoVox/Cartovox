"""Shape requests in the description that a candidate can be measured for.

"Land has a modest northern majority; the south pole is land and the north
pole is ocean." No control lays land down by hemisphere or at a pole, but
every candidate's land can be measured for it, so these phrases propose a
Prefer check (world/metrics.py RULE_PHRASES) rather than passing over in
silence. The same is true of how the continents rank by size and of how
many islands lie between them. Each proposal is the rule's own words, so
applying it writes exactly what the Land step's shape checks write.
"""
from __future__ import annotations

import re
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

#: (pattern, rule words, label). A pattern may name the pole it is about in
#: a group called ``pole``; its rule words then carry ``{pole}``.
_PHRASES: Tuple[Tuple[str, str, str], ...] = (
    (r"\b(?:(?:a|an)\s+)?(?:(?:modest|slight|small|clear|strong|large)\s+)?"
     r"northern\s+(?:land\s+)?majority|most(?:\s+of\s+the)?\s+land\s+"
     r"(?:is\s+|lies\s+)?(?:in\s+the\s+)?north(?:ern\s+hemisphere)?\b|"
     r"land\s+(?:is\s+|lies\s+)?mostly\s+(?:in\s+the\s+)?north|"
     r"northern\s+hemisphere\s+(?:holds|has)\s+most(?:\s+of\s+the)?\s+land",
     "northern land majority", "most land in the north"),
    (r"\b(?:(?:a|an)\s+)?(?:(?:modest|slight|small|clear|strong|large)\s+)?"
     r"southern\s+(?:land\s+)?majority|most(?:\s+of\s+the)?\s+land\s+"
     r"(?:is\s+|lies\s+)?(?:in\s+the\s+)?south(?:ern\s+hemisphere)?\b|"
     r"land\s+(?:is\s+|lies\s+)?mostly\s+(?:in\s+the\s+)?south|"
     r"southern\s+hemisphere\s+(?:holds|has)\s+most(?:\s+of\s+the)?\s+land",
     "southern land majority", "most land in the south"),
    (r"\b(?:land\s+(?:shared\s+)?(?:evenly|equally)\s+(?:between|across)\s+"
     r"(?:the\s+|both\s+)?hemispheres|(?:balanced|even)\s+hemispheres)\b",
     "land in both hemispheres", "land shared evenly between the hemispheres"),
    (r"\b(?:the\s+)?(?P<pole>north|south)(?:ern)?\s+pole\s+(?:is|lies)\s+"
     r"(?:covered\s+by\s+|under\s+|on\s+)?(?:a\s+|an\s+)?"
     r"(?:land|continent|landmass|ice[\s-]?cap(?:ped)?\s+land)\b|"
     r"\b(?:land|a\s+continent|a\s+landmass)\s+(?:at|on|over|covers?)\s+the\s+"
     r"(?P<pole2>north|south)\s+pole\b|"
     r"\b(?P<pole3>north|south)\s+polar\s+(?:land|continent|landmass)\b",
     "land at the {pole} pole", "land at the {pole} pole"),
    (r"\b(?:the\s+)?(?P<pole>north|south)(?:ern)?\s+pole\s+(?:is|lies)\s+"
     r"(?:in\s+|under\s+)?(?:an\s+|a\s+|the\s+)?(?:open\s+)?"
     r"(?:ocean|sea|water)\b|"
     r"\b(?:open\s+)?(?:ocean|sea|water)\s+(?:at|over|covers?)\s+the\s+"
     r"(?P<pole2>north|south)\s+pole\b|"
     r"\b(?P<pole3>north|south)\s+polar\s+(?:ocean|sea)\b|"
     r"\bno\s+land\s+(?:at|on|over)\s+the\s+(?P<pole4>north|south)\s+pole\b",
     "sea at the {pole} pole", "open sea at the {pole} pole"),
    (r"\b(?:continents?\s+(?:all\s+)?of\s+(?:a\s+|roughly\s+|about\s+)?"
     r"(?:similar|equal|the\s+same)\s+sizes?|(?:similar|evenly|equally)[\s-]"
     r"sized\s+continents|all\s+(?:of\s+)?(?:a\s+|roughly\s+|about\s+)?"
     r"(?:similar|equal|the\s+same)\s+sizes?)\b",
     "even continent sizes", "continents of a similar size"),
    (r"\b(?:continents?\s+of\s+(?:very\s+|quite\s+)?(?:different|unequal|"
     r"varied|varying)\s+sizes?|large\s+and\s+small\s+continents|"
     r"unequal(?:ly[\s-]sized)?\s+continents)\b",
     "graded continent sizes", "large and small continents"),
    (r"\b(?:many|numerous|countless|(?:plenty|lots|hundreds|thousands)\s+of)\s+"
     r"(?:(?:small|little|tiny)\s+)?islands\b",
     "many islands", "many islands"),
    (r"\b(?:some|a\s+scattering\s+of|a\s+handful\s+of|a\s+few)\s+"
     r"(?:small\s+)?islands\b",
     "some islands", "some islands"),
    (r"\b(?:few|hardly\s+any|no|not\s+many)\s+islands\b",
     "few islands", "few islands"),
)
_COMPILED = tuple((re.compile(pattern, re.I), rule, label)
                  for pattern, rule, label in _PHRASES)

#: What the size ranks of "two large, one medium and two small" are
#: measured as: the larger half at least twice the smaller half.
GRADED_RULE = "graded continent sizes"
#: How the continents rank by size, which may be said of a counted total.
SIZE_RULES = frozenset((GRADED_RULE, "even continent sizes"))
#: The rule an archipelago becomes beside a stated continent count.
ISLANDS_RULE = "many islands"


def _pole(match: re.Match) -> str:
    groups = match.groupdict()
    for key in ("pole", "pole2", "pole3", "pole4"):
        if groups.get(key):
            return groups[key].lower()
    return ""


def _spec(rule: Any, mode: str = "prefer") -> Optional[Dict[str, Any]]:
    from .metrics import author_rule_spec
    spec = author_rule_spec(rule, mode)
    return spec if spec.get("scored") and spec.get("metric") else None


def _held(brief: Mapping[str, Any], rule: str) -> Tuple[bool, List[str]]:
    """Whether the brief already asks this, and the Prefer rules it would
    replace: those measuring the same thing to other bounds."""
    from .story_contract import rule_text
    wanted = _spec(rule)
    if wanted is None:
        return False, []
    agrees, replace = False, []
    for key, mode in (("must_have", "must"), ("prefer", "prefer")):
        for row in brief.get(key) or []:
            spec = _spec(row, mode)
            if spec is None or spec["metric"] != wanted["metric"]:
                continue
            if (spec["low"], spec["high"]) == (wanted["low"], wanted["high"]):
                agrees = True
            elif key == "prefer":
                replace.append(rule_text(row))
    return agrees, ([] if agrees else replace)


def check_cue(rule: str, label: str, *, at: int, evidence: str,
              brief: Mapping[str, Any], approximate: bool = False,
              note: str = "") -> Optional[Dict[str, Any]]:
    """The Prefer suggestion a measured shape request becomes."""
    spec = _spec(rule)
    if spec is None:
        return None
    agrees, replace = _held(brief, rule)
    cue = {
        "kind": "brief", "at": at,
        "field": "prefer." + str(spec["metric"]),
        "control": "brief-prefer", "value": rule, "rule": rule,
        "label": f"{label} ({spec['target']}) — added to Prefer so the "
                 "search measures it",
        "evidence": evidence, "current": replace, "agrees": agrees,
        "replace_rules": replace, "check_id": spec["id"],
    }
    if approximate:
        cue["approximate"] = True
    if note:
        cue["approximate_note"] = note
    return cue


def read_checks(text: str, brief: Mapping[str, Any],
                skip: Sequence[Tuple[int, int]] = (),
                counted: Sequence[Tuple[int, int]] = ()
                ) -> Tuple[List[Dict[str, Any]], List[Tuple[int, int]]]:
    """Measured shape requests in the description, and the spans they read.

    One request per metric: the first phrase wins, as it does for every
    control, and a later phrase for the same measure is left to the echoes
    the caller already reports for other controls. ``counted`` is where a
    continent count was read: no phrase reads those words again, except how
    the counted continents rank by size -- "three continents of different
    sizes" is a count and a ranking, and the ranking used to be dropped.
    """
    cues: List[Dict[str, Any]] = []
    spans: List[Tuple[int, int]] = []
    seen: set = set()
    hits = []
    for pattern, rule, label in _COMPILED:
        blocked = [*skip] if rule in SIZE_RULES else [*skip, *counted]
        for match in pattern.finditer(text):
            if any(match.start() < end and start < match.end()
                   for start, end in [*blocked, *spans]):
                continue
            pole = _pole(match)
            words = rule.format(pole=pole)
            hits.append((match.start(), match.end(), words,
                         label.format(pole=pole), match.group(0)))
    for start, end, words, label, evidence in sorted(hits):
        if any(start < stop and begin < end for begin, stop in spans):
            continue
        cue = check_cue(words, label, at=start, evidence=evidence, brief=brief)
        if cue is None or cue["field"] in seen:
            continue
        seen.add(cue["field"])
        spans.append((start, end))
        cues.append(cue)
    return cues, spans
