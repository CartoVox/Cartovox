"""The history years inside a history's prose, marked where they are written.

Living History and a trade run count plain history years, and an author's
world calendar (``world/calendar_eras.py``) writes them its own way: year 96
of the history as "1300 TA". A table converts the number it holds. A sentence
("Herds carry Pudora through the failed harvest of 96") used to keep the
run's number, since nothing told a year from a count of people.

So the writer marks each year as it writes it (:func:`year`,
:func:`years`), and the record keeps, beside the plain sentence, which of
its numbers are years::

    {"title": "Herds carry Pudora through the failed harvest of 96",
     "dated": {"title": {"96": {"at": [0], "of": 1}}}}

that is: of the one "96" in the title, the first is a year. The sentence
itself stays exactly as it always was, so a surface that knows nothing of
marks shows the run's own years, and a history saved before marks reads as
it did. Every surface that shows the sentence asks :func:`told` (the browser
``AtlasWorldCalendar.prose``, web/world-calendar.js, the same rules), which
writes the years in the calendar as it is *now*: a calendar set, changed or
taken away later needs no new run.

Counting which "96" rather than keeping character positions means a mark
survives a renamed realm, a shortened text and an author's edit elsewhere in
the sentence. Where an edit changed how often the number occurs, a mark is
kept only if it is still certain: every occurrence was a year and none was
added. Otherwise the number stays as the author sees it.
"""
from __future__ import annotations

import re
from typing import Any, Dict, Iterable, List, Mapping, Optional, Tuple

from .calendar_eras import label, span_label

#: The key a record keeps its marks under, one entry a text field.
KEY = "dated"
#: Around a year while a sentence is being put together (private-use
#: characters, never in a saved sentence).
_OPEN, _CLOSE = "", ""
_MARKED = re.compile(f"{_OPEN}(-?\\d+){_CLOSE}")
_NUMBER = re.compile(r"-?[0-9]+(?:[.,][0-9]+)*")
#: More marks than a text of a Chronicle event can hold.
_LIMIT = 400


def year(value: Any) -> str:
    """A history year inside a sentence being written."""
    return f"{_OPEN}{int(value)}{_CLOSE}"


def years(first: Any, last: Any) -> str:
    """Years ``first`` to ``last`` inside a sentence, or the one year."""
    return year(first) if int(first) == int(last) else f"{year(first)}–{year(last)}"


def _tokens(text: str) -> List[Tuple[int, str]]:
    """Each number of a text: (where, its characters). A hyphen after a word
    or a number joins them and is no minus."""
    out = []
    for match in _NUMBER.finditer(text):
        at, number = match.start(), match.group(0)
        if number[0] == "-" and at and (text[at - 1].isalnum() or text[at - 1] == ")"):
            at, number = at + 1, number[1:]
        out.append((at, number))
    return out


def split(text: Any) -> Tuple[str, Dict[str, Any]]:
    """A written sentence as (plain text, its marks)."""
    source = str(text if text is not None else "")
    if _OPEN not in source:
        return source, {}
    plain, places, last = [], set(), 0
    size = 0
    for match in _MARKED.finditer(source):
        before = source[last:match.start()]
        plain += [before, match.group(1)]
        places.add(size + len(before))
        size += len(before) + len(match.group(1))
        last = match.end()
    words = "".join(plain) + source[last:]
    marks: Dict[str, Any] = {}
    seen: Dict[str, int] = {}
    for at, number in _tokens(words):
        index = seen.get(number, 0)
        seen[number] = index + 1
        if at in places:
            marks.setdefault(number, {"at": [], "of": 0})["at"].append(index)
    for number, row in marks.items():
        row["of"] = seen[number]
    return words, marks


def plain(value: Any) -> Any:
    """Sentences still being put together without their marks, as a reader
    without a calendar sees them; lists, tuples and records of them too."""
    if isinstance(value, str):
        return _MARKED.sub(r"\1", value)
    if isinstance(value, Mapping):
        return {key: plain(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return type(value)(plain(item) for item in value)
    return value


def _marked_places(text: str, marks: Mapping[str, Any]) -> List[Tuple[int, str]]:
    """The numbers of ``text`` that are years: (where, the number)."""
    tokens = _tokens(text)
    count: Dict[str, int] = {}
    for _at, number in tokens:
        count[number] = count.get(number, 0) + 1
    chosen: Dict[str, set] = {}
    for number, row in marks.items():
        have = count.get(number, 0)
        if have == row["of"]:
            chosen[number] = set(row["at"])
        elif have < row["of"] == len(row["at"]):
            chosen[number] = set(range(have))
    seen: Dict[str, int] = {}
    out = []
    for at, number in tokens:
        index = seen.get(number, 0)
        seen[number] = index + 1
        if index in chosen.get(number, ()):
            out.append((at, number))
    return out


def join(text: Any, marks: Any) -> str:
    """A saved sentence as it was written, its years marked again, to build a
    longer one from (a Chronicle description from an event's causes)."""
    words, out, last = str(text if text is not None else ""), [], 0
    for at, number in _marked_places(words, clean_marks(marks)):
        out += [words[last:at], year(number)]
        last = at + len(number)
    return "".join(out) + words[last:]


def shown(text: Any, marks: Any, reckoning: Optional[Mapping[str, Any]]) -> str:
    """The sentence with its years as the world's calendar writes them now;
    without a calendar, or without marks, exactly as saved."""
    words = str(text if text is not None else "")
    if reckoning is None or not marks:
        return words
    places = _marked_places(words, clean_marks(marks))
    out, last, index = [], 0, 0
    while index < len(places):
        at, number = places[index]
        end = at + len(number)
        said = label(reckoning, int(number))
        if index + 1 < len(places) and words[end:places[index + 1][0]] == "–":
            after, second = places[index + 1]
            said, end = span_label(reckoning, int(number), int(second)), after + len(second)
            index += 1
        out += [words[last:at], said]
        last = end
        index += 1
    return "".join(out) + words[last:]


def settle(row: Dict[str, Any], fields: Iterable[str]) -> Dict[str, Any]:
    """Turn the marked sentences of a record into plain ones with their
    marks beside them, in place. A field with no mark keeps the marks it
    has only while it is the same sentence."""
    dated = dict(row.get(KEY) or {})
    for field in fields:
        value = row.get(field)
        if isinstance(value, str) and _OPEN in value:
            row[field], marks = split(value)
            dated.pop(field, None)
            if marks:
                dated[field] = marks
    if dated:
        row[KEY] = dated
    else:
        row.pop(KEY, None)
    return row


def written(row: Mapping[str, Any], field: str) -> str:
    """A record's sentence with its years marked again (:func:`join`)."""
    return join(row.get(field), (row.get(KEY) or {}).get(field) if isinstance(row.get(KEY), Mapping) else None)


def clean_marks(marks: Any) -> Dict[str, Any]:
    """One text's marks as they are kept; anything else is left out."""
    out: Dict[str, Any] = {}
    for number, row in marks.items() if isinstance(marks, Mapping) else ():
        if not isinstance(row, Mapping) or not re.fullmatch(r"-?[0-9]{1,9}", str(number)):
            continue
        total, at = row.get("of"), row.get("at")
        if not isinstance(total, int) or isinstance(total, bool) or not 0 < total <= _LIMIT or not isinstance(at, list):
            continue
        places = sorted({item for item in at if isinstance(item, int) and not isinstance(item, bool)
                         and 0 <= item < total})
        if places and len(out) < _LIMIT:
            out[str(number)] = {"at": places, "of": total}
    return out


def clean(value: Any, fields: Iterable[str]) -> Dict[str, Any]:
    """A record's marks as they are kept (empty: none)."""
    held = value if isinstance(value, Mapping) else {}
    out = {field: clean_marks(held.get(field)) for field in fields}
    return {field: marks for field, marks in out.items() if marks}


def _before(text: str, at: int) -> str:
    """The word before a number: what says "in 96" is a year and "96 ships"
    is not."""
    found = re.search(r"(\w+)\W*$", text[max(0, at - 40):at])
    return found.group(1).casefold() if found else ""


def carry(row: Dict[str, Any], old: Mapping[str, Any], fields: Iterable[str]) -> Dict[str, Any]:
    """The marks of a record an author has just edited, from the record it
    replaces: an untouched sentence keeps them all, and in a changed one a
    number is still the year it was where the same word leads to it."""
    held = old.get(KEY) if isinstance(old.get(KEY), Mapping) else {}
    dated: Dict[str, Any] = {}
    for field in fields:
        marks = clean_marks(held.get(field))
        before, now = str(old.get(field) or ""), str(row.get(field) or "")
        if not marks:
            continue
        if before == now:
            dated[field] = marks
            continue
        known = {(number, _before(before, at)) for at, number in _marked_places(before, marks)}
        kept: Dict[str, Any] = {}
        seen: Dict[str, int] = {}
        for at, number in _tokens(now):
            index = seen.get(number, 0)
            seen[number] = index + 1
            if (number, _before(now, at)) in known:
                kept.setdefault(number, {"at": [], "of": 0})["at"].append(index)
        for number, mark in kept.items():
            mark["of"] = seen[number]
        if kept:
            dated[field] = kept
    row.pop(KEY, None)
    if dated:
        row[KEY] = dated
    return row


def shortened(marks: Any, text: Any) -> Dict[str, Any]:
    """The marks of a sentence cut short to ``text`` (a board's first 200
    characters of an event): the ones whose number it still holds."""
    count: Dict[str, int] = {}
    for _at, number in _tokens(str(text or "")):
        count[number] = count.get(number, 0) + 1
    out: Dict[str, Any] = {}
    for number, row in clean_marks(marks).items():
        have = min(count.get(number, 0), row["of"])
        at = [item for item in row["at"] if item < have]
        if at:
            out[number] = {"at": at, "of": count[number]}
    return out


def told(row: Mapping[str, Any], field: str, reckoning: Optional[Mapping[str, Any]]) -> str:
    """A record's sentence for a reader, its years in the world's calendar."""
    dated = row.get(KEY)
    return shown(row.get(field), dated.get(field) if isinstance(dated, Mapping) else None, reckoning)


#: The sentences of a Chronicle event, of an era, of one line of evidence or
#: one cause, and of a run's own event and pin.
EVENT_FIELDS = ("title", "description")
ERA_FIELDS = ("title", "summary")
CAUSE_FIELDS = ("value", "source")
RUN_FIELDS = ("title", "consequence")
PIN_FIELDS = ("text", "reason")


def settle_event(event: Dict[str, Any]) -> Dict[str, Any]:
    """A run's event as it is kept: its sentences, its causes' and its pins'."""
    settle(event, RUN_FIELDS)
    for row in event.get("causes") or ():
        settle(row, CAUSE_FIELDS)
    for row in event.get("pins") or ():
        settle(row, PIN_FIELDS)
    return event


def reader_event(event: Mapping[str, Any], reckoning: Optional[Mapping[str, Any]]) -> Mapping[str, Any]:
    """An event for a reader: the same record with every marked year of its
    sentences and its evidence in the world's calendar, and no marks left to
    convert twice. For showing only, never to be saved."""
    if reckoning is None or not isinstance(event, Mapping):
        return event
    out = dict(event)
    for field in (*EVENT_FIELDS, "consequence"):
        if isinstance(event.get(field), str):
            out[field] = told(event, field, reckoning)
    out.pop(KEY, None)
    for key in ("measured_evidence", "causes"):
        if isinstance(event.get(key), list):
            out[key] = [{**{name: item for name, item in row.items() if name != KEY},
                         **{field: told(row, field, reckoning) for field in CAUSE_FIELDS
                            if isinstance(row.get(field), str)}}
                        if isinstance(row, Mapping) else row for row in event[key]]
    return out


def reader_era(era: Mapping[str, Any], reckoning: Optional[Mapping[str, Any]]) -> Mapping[str, Any]:
    """An era for a reader: its story and its events' sentences in the
    world's calendar. Its title and year label are the calendar's own
    (``era_title``, ``era_label``). For showing only."""
    if reckoning is None or not isinstance(era, Mapping):
        return era
    out = dict(era)
    for field in ERA_FIELDS:
        if isinstance(era.get(field), str):
            out[field] = told(era, field, reckoning)
    out.pop(KEY, None)
    if isinstance(era.get("events"), list):
        out["events"] = [reader_event(event, reckoning) for event in era["events"]]
    return out


def reader_eras(world_dir: str, eras: Iterable[Mapping[str, Any]]) -> List[Mapping[str, Any]]:
    """A Chronicle's eras for a page, a card or an export of ``world_dir``
    (:func:`reader_era`); with no world calendar, the same rows untouched."""
    from .calendar_eras import load
    rows = list(eras)
    reckoning = load(world_dir)
    return rows if reckoning is None else [reader_era(era, reckoning) for era in rows]
