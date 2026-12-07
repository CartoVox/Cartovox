"""Bounded, explicit story checks; prose suggestions never change a brief."""
from __future__ import annotations

import math
import re
from typing import Any

from .analysis import CONTINENT_MIN_AREA_KM2, ISLAND_MIN_AREA_KM2
from .ui_text import Text

CONTINENT_METHOD = (
    f"Count connected landmasses of at least {CONTINENT_MIN_AREA_KM2 / 1e6:g} "
    "million km² on the structural preview. Smaller islands do not count; the "
    "final simulation can change coastlines."
)
#: The most continents the geography will lay down (``continent_target``).
MAX_CONTINENTS = 60
#: A bare count up to this is read as exact, as it always was. Past it an
#: author writing "thirty continents" means about thirty: holding a search to
#: exactly thirty would fail seeds that are, by any reading, thirty.
EXACT_UP_TO = 12

_UNITS = dict(zip(
    "zero one two three four five six seven eight nine ten eleven twelve "
    "thirteen fourteen fifteen sixteen seventeen eighteen nineteen".split(),
    range(20),
))
_TENS = dict(zip("twenty thirty forty fifty sixty seventy eighty ninety".split(),
                 range(20, 100, 10)))
#: A number as authors write one: a digit, a word, a compound, "a dozen".
#: Longest words first, because "seventeen" also begins with "seven".
NUMBER = (r"(?:(?:" + "|".join(_TENS) + r")(?:[\s-](?:"
          + "|".join(list(_UNITS)[1:10]) + r"))?|"
          + "|".join(sorted(_UNITS, key=len, reverse=True))
          + r"|a\s+dozen|a\s+score|[0-9]{1,3})\b")
_COUNT = r"(?P<count>" + NUMBER + r")"
_NOUN = r"\s+(?:(?:major|great|large|small|separate|distinct)\s+)?continents?\b"
_CONTINENTS = _COUNT + _NOUN
_EXACT = re.compile(r"(?:exactly\s+|only\s+)?" + _CONTINENTS, re.I)
_APPROX = r"(?:about|around|roughly|approximately|some|nearly|close\s+to)\s+"
_ABOUT = re.compile(_APPROX + _CONTINENTS, re.I)
_SPAN = (r"(?:between\s+(?P<low>" + NUMBER + r")\s+and\s+(?P<high>" + NUMBER
         + r")|(?P<low2>" + NUMBER + r")\s*(?:to|-|–|—)\s*(?P<high2>" + NUMBER
         + r"))")
_RANGE = re.compile(_SPAN + _NOUN, re.I)
#: A count CartoVox can check is one the author states about the world, not one
#: buried in a clause about somebody's navy. It may open a sentence, or
#: follow a naming of the world — and that naming is allowed a few adjectives
#: in it, because "a ringed world of three continents" is exactly the
#: sentence authors write and the old pattern read nothing at all in it.
#: "The world consists of 30 continents" read nothing either, and a tester
#: then watched the seed search hand back five.
_THESIS = re.compile(
    r"(?:^|[.!?]\s+)(?:(?:a|the|this|one|our)\s+(?:[\w-]+\s+){0,3}"
    r"world\s+(?:of|with|has|contains|holds|comprises|consists\s+of|"
    r"is\s+made\s+(?:up\s+)?of|is\s+(?:divided|split)\s+into)\s+|"
    r"there\s+are\s+)?"
    r"(?:(?P<exact>exactly\s+|only\s+)|(?P<approx>" + _APPROX + r"))?"
    # The single count first: "fifty-five" is one number, not a range.
    r"(?:" + _COUNT + r"|" + _SPAN + r")" + _NOUN, re.I,
)


def number_value(token: str) -> int:
    """The value of a number written as :data:`NUMBER` matches it."""
    text = re.sub(r"[\s-]+", " ", str(token).strip().lower())
    if text.isdigit():
        return int(text)
    if text == "a dozen":
        return 12
    if text == "a score":
        return 20
    head, _, tail = text.partition(" ")
    if head in _TENS:
        return _TENS[head] + _UNITS.get(tail, 0)
    return _UNITS[text]


def rule_text(rule: Any) -> str:
    return str(rule.get("rule", "") if isinstance(rule, dict) else rule).strip()


def _count(match: re.Match) -> int:
    return number_value(match["count"])


def about_band(count: int) -> tuple[int, int]:
    """What "about N continents" accepts: a tenth either side, at least one."""
    slack = max(1, round(count * 0.1))
    return max(0, count - slack), count + slack


def exact_continent_count(rule: Any) -> int | None:
    """Accept standalone exact counts, never the number inside a longer ask."""
    match = _EXACT.fullmatch(rule_text(rule).rstrip(". "))
    return _count(match) if match else None


def continent_band(rule: Any) -> tuple[int, int] | None:
    """The continent counts a standalone rule accepts, or None.

    Three shapes: "exactly 3 major continents", "about 30 major continents"
    and "20 to 30 major continents". A compound ask ("two or three", "at
    least two") is still left for the author to review.
    """
    text = rule_text(rule).rstrip(". ")
    exact = _EXACT.fullmatch(text)
    if exact:
        count = _count(exact)
        return count, count
    about = _ABOUT.fullmatch(text)
    if about:
        return about_band(_count(about))
    span = _RANGE.fullmatch(text)
    if span:
        low = number_value(span["low"] or span["low2"])
        high = number_value(span["high"] or span["high2"])
        return min(low, high), max(low, high)
    return None


def band_target(band: tuple[int, int]) -> int:
    """The single count the geography aims at for a band."""
    return int(round((band[0] + band[1]) / 2.0))


def continent_rule(band: tuple[int, int]) -> str:
    """The Must-have line that measures a band, in the words it parses back."""
    low, high = band
    if low == high:
        return f"exactly {low} major continent{'s' if low != 1 else ''}"
    centre = band_target(band)
    if about_band(centre) == band:
        return f"about {centre} major continents"
    return f"{low} to {high} major continents"


def continent_size_note(count: int, land_km2: float | None) -> str:
    """What a count means on this planet, said before the author commits.

    Thirty continents at a third land are small ones. Saying so up front is
    the difference between a promise and a surprise; asking for more than the
    land can hold is said plainly rather than answered with five.
    """
    if count > MAX_CONTINENTS:
        return (f"CartoVox lays down at most {MAX_CONTINENTS} continents; the "
                f"search will still count every candidate against {count}")
    if not land_km2 or count <= 0:
        return ""
    each = land_km2 / count
    across = math.sqrt(each)
    size = (f"about {each / 1e6:.1f} million km² of land each, roughly "
            f"{round(across, -2):,.0f} km across")
    if each < 1.3 * CONTINENT_MIN_AREA_KM2:
        return (size + f" — close to the {CONTINENT_MIN_AREA_KM2 / 1e6:g} "
                "million km² a landmass needs to count as a continent, so "
                "expect fewer; raise Land coverage for more room")
    return size


def _thesis_band(match: re.Match) -> tuple[int, int]:
    low = match["low"] or match["low2"]
    if low:
        first = number_value(low)
        second = number_value(match["high"] or match["high2"])
        return min(first, second), max(first, second)
    count = _count(match)
    if match["approx"] or (count > EXACT_UP_TO and not match["exact"]):
        return about_band(count)
    return count, count


# --- counts in context --------------------------------------------------------
#
# "Five main continents. Two continents are large, one medium and two
# smaller" is a total and then a sorting of it by size. Read first-match, the
# second sentence opens with "Two continents" and became the whole count. A
# count is a total only where the author states one about the world; a count
# with a size on it is a share of that total, and sizes listed together say
# how the continents rank against each other.

_LARGE = r"large|larger|largest|big|bigger|biggest|huge|vast|giant"
_MEDIUM = r"medium(?:[\s-]sized)?|mid[\s-]?sized|middling|moderate(?:ly[\s-]sized)?|average[\s-]sized"
_SMALL = r"small|smaller|smallest|little|tiny|minor"
_SIZE = (r"(?P<size>" + _LARGE + "|" + _MEDIUM + "|" + _SMALL + r")")
_DEGREE = r"(?:(?:very|quite|fairly|rather|much|relatively)\s+)?"
_SIZE_WORDS = {**{word: "large" for word in _LARGE.split("|")},
               **{word: "small" for word in _SMALL.split("|")}}
#: "Two continents are large", "two of them are small".
_SIZE_PREDICATE = re.compile(
    r"\b" + _COUNT + r"\s+(?:of\s+(?:them|these|those|the\s+continents)|"
    r"(?:(?:main|major)\s+)?continents?)\s+(?:are|is)\s+" + _DEGREE + _SIZE + r"\b",
    re.I)
#: "Three are small", read only once continents have been mentioned.
_SIZE_BARE = re.compile(r"\b" + _COUNT + r"\s+(?:are|is)\s+" + _DEGREE + _SIZE + r"\b", re.I)
#: "Two large continents", "three smaller ones".
_SIZE_ADJECTIVE = re.compile(
    r"\b" + _COUNT + r"\s+" + _DEGREE + _SIZE
    + r"(?:[\s-]sized)?\s+(?:continents?|ones|landmasses)\b", re.I)
#: "Two large", the head of a list whose noun comes at its end.
_SIZE_HEAD = re.compile(r"\b" + _COUNT + r"\s+" + _DEGREE + _SIZE + r"\b", re.I)
_LIST_NOUN = re.compile(r"\bcontinents?\s*$", re.I)
#: The rest of a list of sizes: ", one medium and two smaller".
_SIZE_MORE = re.compile(
    r"\s*(?:[,:]\s*(?:and\s+|while\s+|with\s+)?|;\s*|\s+and\s+)" + _COUNT
    + r"\s+(?:(?:are|is)\s+)?" + _DEGREE + _SIZE
    + r"(?:[\s-]sized)?(?:\s+(?:continents?|ones))?\b", re.I)
#: Any count of continents, with one word of description in front of it.
_MENTION = re.compile(
    r"\b(?:(?P<exact>exactly\s+|only\s+)|(?P<approx>" + _APPROX + r"))?"
    r"(?:" + _COUNT + r"|" + _SPAN + r")\s+(?:(?P<adj>[a-z-]+)\s+)?continents?\b",
    re.I)
#: The words that make a count the world's total wherever it stands.
_TOTAL_WORDS = frozenset(("main", "major", "principal", "great"))


def _size_class(word: str) -> str:
    word = re.sub(r"[\s-]+", "-", word.lower())
    return _SIZE_WORDS.get(word, "medium")


def _clause_before(text: str, at: int) -> str:
    start = max(text.rfind(mark, 0, at) for mark in ".;:!?") + 1
    return text[start:at]


def continent_reading(thesis: str) -> dict:
    """The continent total a description states, and the sizes it gives.

    ``total`` is ``(band, start, evidence)`` or None; ``sizes`` lists each
    ``{count, size, start, end, evidence}``; ``spans`` covers every count
    the reading used, so no other phrase family reads them again; ``notes``
    (``{at, evidence, label, note}``) says where the counts disagree or leave
    the total unsaid, instead of the first count silently winning.
    """
    text = str(thesis or "")
    sizes: list[dict] = []
    taken: list[tuple[int, int]] = []

    def overlaps(start: int, end: int) -> bool:
        return any(start < stop and begin < end for begin, stop in taken)

    def add(match: re.Match, form: str) -> None:
        begin = match.start("count")
        if overlaps(begin, match.end()):
            return
        taken.append((begin, match.end()))
        sizes.append({"count": number_value(match["count"]),
                      "size": _size_class(match["size"]), "form": form,
                      "start": begin, "end": match.end(),
                      "evidence": text[begin:match.end()]})
        rest = match.end()
        while True:
            more = _SIZE_MORE.match(text, rest)
            if not more:
                return
            begin = more.start("count")
            taken.append((begin, more.end()))
            sizes.append({"count": number_value(more["count"]),
                          "size": _size_class(more["size"]), "form": form,
                          "start": begin, "end": more.end(),
                          "evidence": text[begin:more.end()]})
            rest = more.end()

    for match in _SIZE_PREDICATE.finditer(text):
        add(match, "predicate")
    for match in _SIZE_HEAD.finditer(text):
        # "Two large and two small continents": one noun at the end of the
        # list names every size in it. Read as nothing before, so a world
        # asked for that way was neither counted nor graded.
        if overlaps(match.start("count"), match.end()):
            continue
        rest, last = match.end(), None
        while (more := _SIZE_MORE.match(text, rest)) is not None:
            last, rest = more, more.end()
        if last is not None and _LIST_NOUN.search(last.group(0)):
            add(match, "adjective")
    for match in _SIZE_ADJECTIVE.finditer(text):
        add(match, "adjective")
    first_mention = next(iter(_MENTION.finditer(text)), None)
    for match in _MENTION.finditer(text):
        # "Four continents, three large and one small": the sizes follow
        # the count they divide, with no noun of their own.
        more = _SIZE_MORE.match(text, match.end())
        if more and not overlaps(more.start("count"), more.end()):
            add(more, "list")
    if first_mention is not None:
        for match in _SIZE_BARE.finditer(text, first_mention.end()):
            add(match, "predicate")
    sizes.sort(key=lambda row: row["start"])

    in_context = {match.end() for match in _THESIS.finditer(text)}
    totals: list[tuple[tuple[int, int], int, str]] = []
    sized_mentions = []
    for match in _MENTION.finditer(text):
        if overlaps(match.start(), match.end()):
            sized_mentions.append(match)
            continue
        adj = (match["adj"] or "").lower()
        if adj and adj not in _TOTAL_WORDS and adj not in (
                "separate", "distinct", "large", "small"):
            # "three icy continents" is a description; it counts as the
            # total only where the sentence states one ("The world has ...").
            if match.end() not in in_context:
                continue
        before = _clause_before(text, match.start())
        if re.search(r"\b(?:not|no|never)\s+$", before, re.I):
            continue
        if not (match.end() in in_context or adj in _TOTAL_WORDS
                or re.search(r"\b(?:with|there\s+are)\b", before, re.I)):
            continue
        totals.append((_thesis_band(match), match.start(),
                       match.group(0).strip()))

    notes: list[dict] = []
    total = None
    bands = {band for band, _start, _evidence in totals}
    if len(bands) > 1:
        said = " and ".join(f"“{evidence}”" for _band, _start, evidence in totals[:3])
        notes.append({"at": totals[0][1], "evidence": totals[0][2],
                      "label": "different continent totals",
                      "note": Text("{said} give different totals, so no continent "
                                   "count was suggested. Keep the one you mean.",
                                   said=said)})
    elif totals:
        total = totals[0]
    elif sizes:
        adjective = [row for row in sizes if row["form"] == "adjective"]
        if len(adjective) >= 2 and len(adjective) == len(sizes):
            # "Two large continents and three small ones" lists them all.
            count = sum(row["count"] for row in sizes)
            first, last = sizes[0], sizes[-1]
            total = ((count, count), first["start"], text[first["start"]:last["end"]])
        elif len(sizes) == 1 and adjective:
            # "Two large continents." on its own is the world's count, as it
            # always read, where the sentence states one; there is no other
            # size for it to rank against. Elsewhere ("one vast continent")
            # it is a description, left to the phrases that read those.
            row = sizes[0]
            if any(match.start() == row["start"] and match.end() in in_context
                   for match in sized_mentions):
                total = ((row["count"], row["count"]), row["start"], row["evidence"])
            sizes = []
            taken = [span for span in taken if span != (row["start"], row["end"])]
        else:
            notes.append({"at": sizes[0]["start"], "evidence": sizes[0]["evidence"],
                          "label": "continents by size, with no total",
                          "note": Text("“{said}” describes some of the "
                                       "continents, not how many there are, so "
                                       "no count was suggested. Say how many in "
                                       "all (“five continents”) to have it "
                                       "checked.", said=sizes[0]["evidence"])})
    if total and sizes:
        listed = sum(row["count"] for row in sizes)
        if listed > total[0][1]:
            notes.append({"at": sizes[0]["start"], "evidence": sizes[0]["evidence"],
                          "label": "sizes that add up to more than the total",
                          "note": Text("The sizes you list add up to {listed} "
                                       "continents, more than the {total} in "
                                       "“{said}”; the total of {total} is the "
                                       "one suggested.", listed=listed,
                                       total=total[0][1], said=total[2])})
    classes = {row["size"] for row in sizes}
    return {"total": total, "sizes": sizes, "notes": notes,
            "graded": len(classes) >= 2,
            "size_spans": [(row["start"], row["end"]) for row in sizes],
            "spans": sorted([*taken, *((start, start + len(evidence))
                                       for _band, start, evidence in totals)])}


def continent_suggestion(thesis: str, must_have: list,
                         land_km2: float | None = None,
                         reading: dict | None = None) -> dict | None:
    thesis = thesis.strip()
    reading = reading if reading is not None else continent_reading(thesis)
    if reading["total"] is None:
        return None
    band, start, evidence = reading["total"]
    # A choice ("three continents or four") needs the author.
    remainder = thesis[start + len(evidence):].split(".", 1)[0]
    if re.search(r"\b(or|perhaps|maybe|formerly|once|used to)\b", remainder, re.I):
        return None
    rule = continent_rule(band)
    count = band_target(band)
    note = continent_size_note(count, land_km2) if count > 6 else ""
    existing = [rule_text(rule) for rule in must_have
                if continent_band(rule) is not None]
    return {
        "field": "must_have.continent_count", "control": "brief-must-have",
        "value": str(count), "rule": rule,
        "label": rule + (f": {note}" if note else ""),
        "evidence": evidence, "start": start,
        "agrees": {continent_band(rule) for rule in must_have
                   if continent_band(rule) is not None} == {band},
        "current": existing, "replace_rules": existing,
        "band": list(band), "target": count,
        "method": CONTINENT_METHOD,
    }


# --- islands ----------------------------------------------------------------

_ISLANDS = re.compile(
    r"\b(?P<count>hundreds|thousands|dozens|scores|" + NUMBER + r")\s+(?:of\s+)?"
    r"(?:(?:small|tiny|little|scattered|many|green|rocky)\s+)?islands?\b", re.I)


def island_note(thesis: str) -> str | None:
    """A count of islands is heard and answered, not passed over."""
    match = _ISLANDS.search(str(thesis or ""))
    if not match:
        return None
    return (f"“{match.group(0)}” is a count of islands. CartoVox counts an "
            f"island once it holds {ISLAND_MIN_AREA_KM2:,.0f} km², and a "
            "shattered archipelago has a few dozen of those; smaller islands "
            "are drawn but not "
            "counted, and an exact number is not something the geography "
            "aims at. The archipelago silhouette is the control that moves "
            "it, and a Must-have of “many islands” measures at least 12.")


# --- zones of continents -------------------------------------------------------
#
# "30 continents are divided into 5 zones of 6 continents each ... the other
# two zones, frosty, lie separate and cannot be reached." A zone is a group
# of continents with wider sea around it than between its own members; the
# geography can place one toward a pole, and it can put one beyond every sea
# lane. Those three numbers are what these phrases propose.

_ZONE_NOUN = r"(?:zones?|clusters?|groups?|sectors?)"
_ZONE = re.compile(
    r"\b(?P<other>(?:the\s+)?(?:other|remaining|last|outer)\s+)?"
    r"(?P<count>" + NUMBER + r")\s+(?:(?:[a-z-]+,?\s+){0,2}?"
    + _ZONE_NOUN + r"\b|of\s+them\b)", re.I)
_PER_ZONE = re.compile(
    r"\bof\s+(?P<count>" + NUMBER + r")\s+continents?\s+(?:each|apiece)\b|"
    r"\b(?P<count2>" + NUMBER + r")\s+continents?\s+(?:in\s+each|to\s+each|"
    r"per|a)\s+" + _ZONE_NOUN + r"\b", re.I)
_COLD_WORDS = re.compile(
    r"\b(frost(?:y|bound)?|frozen|ic(?:y|e-?bound)|cold|polar|arctic|"
    r"glacial|snow(?:y|bound)|wintry|frigid|tundra)\b", re.I)
_CUT_OFF_WORDS = re.compile(
    r"\b(can ?not be reached|can'?t be reached|unreachable|beyond reach|"
    r"out of reach|cut off|isolated|separate|apart|inaccessible|"
    r"unconnected|no way (?:to|of) (?:reach|travel|sail)\w*)\b", re.I)


_NOT_CONTINENT_ZONES = re.compile(
    r"\b(climate|climatic|time|temperature|weather|biome|vegetation|natural|"
    r"life|war|trade|ethnic|language|people|peoples)\b", re.I)


def _about_continents(text: str, match: re.Match) -> bool:
    """Whether a zone count is a grouping of the world's continents."""
    if _NOT_CONTINENT_ZONES.search(match.group(0)):
        return False
    after = text[match.end():match.end() + 40]
    if re.match(r"\s+of\s+(?:(?:the\s+)?" + NUMBER + r"\s+)?(?:\w+\s+)?"
                r"continents?\b", after, re.I):
        return True
    start = max(text.rfind(mark, 0, match.start()) for mark in ".!?") + 1
    stop = min([index for index in (text.find(mark, match.end())
                                    for mark in ".!?") if index >= 0]
               or [len(text)])
    return bool(re.search(r"\bcontinents?\b", text[start:stop], re.I))


#: "Two continental pairs and an isolated continent": each pair is a zone of
#: two continents, and each continent named on its own beside them is a zone
#: of one, cut off when the words say so.
_PAIRS = re.compile(
    r"\b(?P<count>" + NUMBER + r")\s+(?:continental\s+pairs|pairs\s+of\s+continents)\b", re.I)
_SINGLE = re.compile(
    r"\s*(?:,\s*)?(?:and|plus|with)\s+(?P<count>an?|one|" + NUMBER + r")\s+"
    r"(?P<words>(?:[\w-]+\s+){0,4}?)continents?\b", re.I)
_ALONE_WORDS = re.compile(
    r"\b(isolated|lone|remote|distant|solitary|separate|cut[\s-]off|unreachable)\b", re.I)


def pair_reading(thesis: str) -> dict | None:
    """Pairs of continents and the continents beside them, as zones.

    Shaped like :func:`zone_reading`, so the same three numbers reach the
    geography: a pair is a zone of two, a continent on its own a zone of
    one, and one described as isolated is beyond reach.
    """
    text = str(thesis or "")
    match = _PAIRS.search(text)
    if not match:
        return None
    pairs = number_value(match["count"])
    single = _SINGLE.match(text, match.end())
    singles = isolated = 0
    end = match.end()
    if single:
        word = single["count"].lower()
        singles = 1 if word in ("a", "an", "one") else number_value(word)
        if _ALONE_WORDS.search(single["words"]):
            isolated = singles
        end = single.end()
    zones = pairs + singles
    if pairs < 1 or zones < 2:
        return None
    return {"zones": zones, "cold": 0, "isolated": isolated,
            "per_zone": None, "continents": 2 * pairs + singles,
            "at": match.start(), "evidence": text[match.start():end],
            "spans": [(match.start(), end)], "notes": []}


def zone_reading(thesis: str) -> dict | None:
    """Zones of continents, and which of them are cold or cut off.

    The first zone count in the text is the total; later ones partition it
    ("four zones ... the other two"). Each mention reads the words that
    follow it, up to the next mention or the end of its sentence, for cold
    and for cut off. Where the parts do not add up to the whole, the total
    stands and the reading says so, rather than guessing which number the
    author meant.
    """
    text = str(thesis or "")
    mentions = []
    for match in _ZONE.finditer(text):
        is_zone = not match.group(0).lower().endswith("them")
        if not mentions and not (is_zone and _about_continents(text, match)):
            # Only a count of zones *of continents* opens a reading; "five
            # climate zones" and "two groups of nomads" are other things.
            continue
        mentions.append((match, is_zone))
    if not mentions:
        return None
    ends = [row[0].start() for row in mentions[1:]] + [len(text)]
    rows = []
    for (match, is_zone), stop in zip(mentions, ends):
        sentence_end = re.search(r"[.!?](?:\s|$)", text[match.end():])
        end = min(stop, match.end() + sentence_end.start()
                  if sentence_end else len(text))
        window = text[match.start():end]
        rows.append({
            "count": number_value(match["count"]), "words": match.group(0),
            "other": bool(match["other"]), "zone": is_zone,
            "start": match.start(), "end": end,
            "cold": bool(_COLD_WORDS.search(window)),
            "cut_off": bool(_CUT_OFF_WORDS.search(window)),
        })
    first = next(row for row in rows if row["zone"])
    total = first["count"]
    parts = [row for row in rows if row is not first]
    notes = []
    if not parts:
        cold = total if first["cold"] else 0
        cut_off = total if first["cut_off"] else 0
    else:
        cold = sum(row["count"] for row in parts if row["cold"])
        cut_off = sum(row["count"] for row in parts if row["cut_off"])
        zone_parts = [row for row in parts if row["zone"]]
        if len(zone_parts) >= 2:
            added = sum(row["count"] for row in zone_parts)
            if added != total:
                notes.append(
                    f"The zones in parts add up to {added}, not {total}: "
                    f"reading {total} zones, {cold} of them cold and "
                    f"{cut_off} out of reach. Reword the parts if {added} was "
                    "meant.")
    if total < 2:
        return None
    cold, cut_off = min(cold, total), min(cut_off, total)
    per = _PER_ZONE.search(text)
    per_zone = number_value(per["count"] or per["count2"]) if per else None
    return {"zones": total, "cold": cold, "isolated": cut_off,
            "per_zone": per_zone, "at": first["start"],
            "evidence": first["words"],
            "spans": [(row["start"], row["end"]) for row in rows],
            "notes": notes}
