"""Character facts against the prose: a value used where it does not hold.

A character fact (planning.py) holds from the chapter that sets it until a
later chapter changes it: Ilse is seventeen, then from "The Crowning" she is
Queen and eighteen. A scene that calls her "Queen Ilse" in chapter two, or
"Princess Ilse" after the crowning, says something the book's own facts
say is not so yet, or no longer.

The check reads the words close to each mention of a character's name: a
value the fact takes at some other point in the book (or the series), and
not the one standing here, within a few words of the name. Right beside
the name ("Queen Ilse", "Ilse, eighteen,") is a high-confidence finding;
a little further off it is low, since "Ilse walked eighteen miles" uses the
number for something else.
"""

from __future__ import annotations

import re
from typing import Any, Iterable, Mapping

from .continuity_checks import excerpt, finding
from .planning import _standing

#: How many words may stand between a name and the value it is given.
NEAR_WORDS = 3
_NUMBER_WORDS = ("zero one two three four five six seven eight nine ten eleven twelve thirteen "
                 "fourteen fifteen sixteen seventeen eighteen nineteen").split()
_TENS = "twenty thirty forty fifty sixty seventy eighty ninety".split()
_WORD = re.compile(r"[^\W_]+(?:[-'’][^\W_]+)*")
_SENTENCE_END = re.compile(r"[.!?\n]")
_CLEAN = re.compile(r"<!--.*?-->|!?\[\[([^\]|]*)(?:\|([^\]]*))?\]\]|[*_`#>]", re.S)


def _number_words(value: str) -> list[str]:
    """A whole number as the prose may write it: "18" and "eighteen"."""
    if not value.isdigit() or int(value) > 99:
        return [value]
    number = int(value)
    if number < 20:
        word = _NUMBER_WORDS[number]
    else:
        tens, ones = divmod(number, 10)
        word = _TENS[tens - 2] + (f"-{_NUMBER_WORDS[ones]}" if ones else "")
    return [value, word]


def _plain(text: str) -> str:
    """The prose without markup, a wiki link read as the words it shows,
    at the same length so positions stay put."""
    def keep(match: re.Match) -> str:
        if match[0].startswith(("[[", "![[")) and not match[0].startswith("!"):
            shown = (match[2] or match[1] or "").rsplit("/", 1)[-1]
            return shown.ljust(len(match[0]))[:len(match[0])]
        return " " * len(match[0])
    return _CLEAN.sub(keep, text)


def _name_pattern(character: str) -> re.Pattern[str]:
    """The character's full name, or the first part of it on its own."""
    names = {character.strip()}
    first = character.split()[0] if character.split() else ""
    if len(first) >= 3:
        names.add(first)
    alternatives = "|".join(re.escape(name) for name in sorted(names, key=len, reverse=True))
    return re.compile(rf"(?<![\w'’])(?:{alternatives})(?:['’]s)?(?![\w])")


def fact_issues(manifest: Mapping[str, Any], chapter: str, segments: list[dict[str, Any]],
                labels: Mapping[str, str], inherited: Iterable[Mapping[str, Any]] = ()) -> list[dict[str, Any]]:
    """Findings for one chapter: a character's fact given a value near
    their name that the book's facts say does not hold at this chapter."""
    inherited = list(inherited)
    facts = manifest.get("character_facts") or []
    if not facts and not inherited:
        return []
    chapters = manifest.get("chapters") or []
    titles = {row["file"]: row.get("title") or row["file"] for row in chapters}
    place = {row["file"]: index for index, row in enumerate(chapters)}
    standing = {(row["character"].casefold(), row["fact"].casefold()): row
                for row in _standing(manifest, chapter, inherited) or []}
    # Every value each character's fact takes anywhere: where it is set.
    values: dict[tuple[str, str], dict[str, dict[str, Any]]] = {}
    for row in [*inherited, *facts]:
        if row["value"]:
            values.setdefault((row["character"].casefold(), row["fact"].casefold()), {}).setdefault(
                row["value"].casefold(), dict(row))
    issues: list[dict[str, Any]] = []
    by_character: dict[str, list[tuple[str, dict[str, Any], dict[str, Any] | None]]] = {}
    for (who, what), taken in values.items():
        now = standing.get((who, what))
        held = (now or {}).get("value", "").casefold()
        for value, row in taken.items():
            if value != held:
                by_character.setdefault(row["character"], []).append((value, row, now))
    for character, wrong in by_character.items():
        name = _name_pattern(character)
        patterns = [(re.compile(r"(?<![\w-])(?:" + "|".join(re.escape(form) for form in _number_words(value))
                                + r")(?![\w-])", re.I), value, row, now) for value, row, now in wrong]
        for segment in segments:
            text = _plain(segment["text"])
            reported: set[str] = set()
            for mention in name.finditer(text):
                lo, hi = _near(text, mention.start(), mention.end())
                for pattern, value, row, now in patterns:
                    hit = None if value in reported else pattern.search(text, lo, hi)
                    if not hit:
                        continue
                    reported.add(value)
                    first, last = sorted([(mention.start(), mention.end()), (hit.start(), hit.end())])
                    adjacent = not _WORD.search(text[first[1]:last[0]])
                    since = titles.get(row.get("from", ""), row.get("book") or "")
                    holds = f"here it is {now['value']}" if now and now.get("value") else "here it is not set yet"
                    if place.get(row.get("from"), -1) > place.get(chapter, -1):
                        said = f"which holds only from “{since}”"
                    else:
                        said = f"which held from “{since}” but has changed since" if since else "which has changed since"
                    issues.append(finding(
                        segment["id"], labels.get(segment["id"], ""), "fact",
                        f"calls {character}’s {row['fact']} {hit[0]}, {said}; {holds}.",
                        quote=hit[0], excerpt=excerpt(text, mention.start(), mention.end()),
                        world=f"{row['fact']}: {now['value']}" if now and now.get("value") else "",
                        confidence="high" if adjacent else "low", subjects=[character],
                        claims=(row["fact"], hit[0])))
    return issues


def _near(text: str, start: int, end: int) -> tuple[int, int]:
    """The span a few words either side of ``text[start:end]``, never
    reaching past the sentence it is in."""
    left = max(text.rfind(mark, 0, start) for mark in (".", "!", "?", "\n")) + 1
    words = [match.start() for match in _WORD.finditer(text, left, start)]
    lo = words[-(NEAR_WORDS + 1)] if len(words) > NEAR_WORDS else left
    stop = _SENTENCE_END.search(text, end)
    right = stop.start() if stop else len(text)
    words = [match.end() for match in _WORD.finditer(text, end, right)]
    hi = words[NEAR_WORDS] if len(words) > NEAR_WORDS else right
    return lo, hi
