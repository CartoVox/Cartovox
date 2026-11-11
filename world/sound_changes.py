"""Sound changes: how a tongue's words drift from the words of its parent.

Real languages are related because they were once one: Latin ``castellum``
became French ``château`` and Spanish ``castillo`` by a handful of regular
changes, each applied to every word. Conlangers model this with a sound-change
list (Zompist's applier made the notation familiar), and it is the one way to
get daughter tongues that sound related rather than merely alike: the same
root in both, changed the same way everywhere.

A rule is written the way those lists write it::

    k > ch / _i        k becomes ch before i
    a > o / _#         a becomes o at the end of a root
    h >  / #_          h is lost at the start of a root
    s > z / V_V        s becomes z between vowels

``V`` is any vowel and ``C`` any consonant (the tongue's own, when it has its
own sounds), ``#`` is the edge of a root, and an empty right-hand side (or
``0``) drops the sound. Rules run in the order written, each over every root,
so a later rule sees what an earlier one made. Rules are separated by new
lines or semicolons; a line that cannot be read is reported, not guessed at.
"""
from __future__ import annotations

import re
import unicodedata
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

MAX_RULES = 24
MAX_RULE_CHARS = 60
#: The vowels when a tongue has no sound inventory of its own.
DEFAULT_VOWELS = ("a", "e", "i", "o", "u", "y")
_LETTERS = re.compile(r"^[^\W\d_](?:[^\W\d_]|')*$", re.UNICODE)


class Rule(dict):
    """One parsed rule: ``source``, ``target``, ``before`` and ``after``."""


def _side(text: str) -> Optional[List[str]]:
    """An environment side as tokens: ``#``, ``V``, ``C`` or a run of letters."""
    out: List[str] = []
    for token in re.findall(r"#|[VC]|[^\sVC#]+", text):
        if token in ("#", "V", "C") or _LETTERS.match(token):
            out.append(token)
        else:
            return None
    return out


def parse(raw: Any) -> Tuple[List[Rule], List[str]]:
    """The rules an author wrote, and a note on each that could not be read."""
    if isinstance(raw, (list, tuple)):
        lines = [str(item) for item in raw]
    else:
        lines = re.split(r"[\n;]+", str(raw or ""))
    rules: List[Rule] = []
    notes: List[str] = []
    for line in lines:
        text = " ".join(line.split())
        if not text:
            continue
        if len(rules) >= MAX_RULES:
            notes.append(f"Only the first {MAX_RULES} sound changes are used.")
            break
        rule = _parse_rule(text[:MAX_RULE_CHARS])
        if rule is None:
            notes.append(f"“{text[:24]}” is not a sound change: write it like k > ch / _i.")
            continue
        rules.append(rule)
    return rules, notes


def _parse_rule(text: str) -> Optional[Rule]:
    change, _slash, where = text.partition("/")
    source, arrow, target = change.partition(">")
    if not arrow:
        return None
    source, target = source.strip().lower(), target.strip().lower()
    if target in ("0", "∅", "-"):
        target = ""
    if not source or not _LETTERS.match(source) or (target and not _LETTERS.match(target)):
        return None
    before: List[str] = []
    after: List[str] = []
    where = where.strip()
    if _slash:
        if where.count("_") != 1:
            return None
        left, right = where.split("_")
        parsed_left, parsed_right = _side(left.strip()), _side(right.strip())
        if parsed_left is None or parsed_right is None:
            return None
        if "#" in parsed_left[1:] or "#" in parsed_right[:-1]:
            return None
        before, after = parsed_left, parsed_right
    return Rule(source=source, target=target, before=before, after=after)


def clean(raw: Any) -> str:
    """The rules as the brief stores them: one per line, as readable."""
    rules, _notes = parse(raw)
    return "\n".join(write(rule) for rule in rules)


def write(rule: Mapping[str, Any]) -> str:
    text = f"{rule['source']} > {rule['target']}".rstrip()
    if rule["before"] or rule["after"]:
        text += f" / {''.join(rule['before'])}_{''.join(rule['after'])}"
    return text


def _pattern(tokens: Sequence[str], vowels: str) -> str:
    out = ""
    for token in tokens:
        if token == "V":
            out += f"[{vowels}]"
        elif token == "C":
            out += f"[^{vowels}\\W\\d_]"
        elif token != "#":
            out += re.escape(token)
    return out


def _compiled(rule: Mapping[str, Any], vowels: Sequence[str]) -> re.Pattern:
    letters = "".join(sorted({ch for unit in vowels for ch in unit}))
    left = ("^" if rule["before"][:1] == ["#"] else "") + _pattern(rule["before"], re.escape(letters))
    right = _pattern(rule["after"], re.escape(letters)) + ("$" if rule["after"][-1:] == ["#"] else "")
    return re.compile(f"({left})" + re.escape(rule["source"]) + (f"(?={right})" if right else ""))


def apply(word: str, rules: Sequence[Mapping[str, Any]],
          vowels: Sequence[str] = DEFAULT_VOWELS) -> str:
    """The word after every rule, in order."""
    for rule in rules:
        pattern = _compiled(rule, vowels)
        word = pattern.sub(lambda match, target=rule["target"]: match.group(1) + target, word)
    return word


def new_letters(rules: Sequence[Mapping[str, Any]], vowels: Sequence[str] = DEFAULT_VOWELS
                ) -> Tuple[List[str], List[str]]:
    """The letters the rules write that a sound inventory must learn:
    (consonants, vowels)."""
    letters = {ch for unit in vowels for ch in _bare(unit)} | set(DEFAULT_VOWELS)
    consonants: List[str] = []
    vowel_units: List[str] = []
    for rule in rules:
        target = rule["target"]
        if not target:
            continue
        # A marked vowel (ā, ö) is a vowel: its bare letter is one.
        bucket = vowel_units if all(ch in letters for ch in _bare(target)) else consonants
        if target not in bucket:
            bucket.append(target)
    return consonants, vowel_units


def _bare(text: str) -> str:
    """The letters without their marks: ā is a, š is s."""
    return "".join(ch for ch in unicodedata.normalize("NFD", text)
                   if not unicodedata.combining(ch))


def describe(rules: Sequence[Mapping[str, Any]]) -> List[Dict[str, Any]]:
    """Each rule in plain words, for the card and the tongue's page; each is a
    sentence template with its letters apart so it can be translated.

    ``values`` holds the English sides ("a vowel + k"); ``sides`` holds each
    side's pieces, so a reader in another language says "a vowel" in theirs
    and keeps the letters as written."""
    out: List[Dict[str, Any]] = []
    for rule in rules:
        values = {"from": rule["source"], "to": rule["target"]}
        sides: Dict[str, List[str]] = {}
        where = []
        before, after = list(rule["before"]), list(rule["after"])
        if before == ["#"]:
            where.append("start")
        elif before:
            where.append("after")
            sides["after"] = side_pieces(before)
            values["after"] = " + ".join(sides["after"])
        if after == ["#"]:
            where.append("end")
        elif after:
            where.append("before")
            sides["before"] = side_pieces(after)
            values["before"] = " + ".join(sides["before"])
        head = "{from} becomes {to}" if rule["target"] else "{from} is lost"
        tails = {
            (): "",
            ("start",): " at the start of a root",
            ("end",): " at the end of a root",
            ("after",): " after {after}",
            ("before",): " before {before}",
            ("start", "before"): " at the start of a root before {before}",
            ("after", "end"): " after {after} at the end of a root",
            ("after", "before"): " between {after} and {before}",
            ("start", "end"): " when it is the whole root",
        }
        row: Dict[str, Any] = {"text": head + tails.get(tuple(where), "") + ".", "values": values}
        if sides:
            row["sides"] = sides
        out.append(row)
    return out


#: The words for a side's classes; each is a message of its own
#: (tools/localisation/messages.tsv).
SIDE_WORDS = {"V": "a vowel", "C": "a consonant"}


def side_pieces(tokens: Sequence[str]) -> List[str]:
    """A side's pieces in turn: "a vowel", "a consonant" or its letters."""
    return [SIDE_WORDS.get(token, token) for token in tokens if token != "#"]
