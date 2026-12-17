"""The world's own reckoning of the Chronicle's years (FK-12).

Living History counts its years from where the author started it, the
Chronicle keeps them as plain numbers, and a trade run counts from its own
start: year 0, year 96, year 340. A book is written in its world's calendar:
"1204 of the Third Age". The author sets how the history's years are written:

* each **era** has a name (``the Third Age``), an optional short form
  (``TA``), the history year it begins in (``start``) and the number its
  first year is written as (``first``);
* history year ``y`` belongs to the last era that has begun by then (or to
  the first era, for the years before any began) and is written
  ``first + (y - start)`` with the era's short form, or its name.

"Year 0 of the history is 1204 of the Third Age" is one era,
``{"name": "the Third Age", "short": "TA", "start": 0, "first": 1204}``;
a Fourth Age from history year 96 counted from 1 is a second. An era with no
name moves the numbers alone.

Only what is shown changes: every saved year (the Chronicle's, a run's, a
pin's) stays the history's own number, and an author who sets nothing sees
exactly the numbers they see today. The reckoning is author data, kept in
``calendar_eras.json`` beside the world and copied with it; a world without
one has no file at all.
"""
from __future__ import annotations

import os
import re
import time
from typing import Any, Dict, List, Mapping, Optional

from .manifest import atomic_write_json, read_json

FILE = "calendar_eras.json"
SCHEMA_VERSION = 1
MAX_ERAS = 24
MAX_NAME = 60
MAX_SHORT = 12
LIMIT = 1_000_000


class CalendarErasConflict(ValueError):
    """A reckoning saved over one another window has saved since."""


def _text(value: Any, limit: int) -> str:
    text = " ".join(str(value if value is not None else "").split())
    return "".join(ch for ch in text if ch.isprintable())[:limit].strip()


def _year(value: Any, what: str) -> int:
    if isinstance(value, bool):
        raise ValueError(f"{what} must be a whole year")
    try:
        number = float(value)
    except (TypeError, ValueError):
        raise ValueError(f"{what} must be a whole year") from None
    if not number == number or number != int(number) or abs(number) > LIMIT:
        raise ValueError(f"{what} must be a whole year between -{LIMIT:,} and {LIMIT:,}")
    return int(number)


def normalise(value: Any) -> Optional[Dict[str, Any]]:
    """The reckoning as it is kept, or None when it sets nothing (no eras).
    Eras are ordered by the year they begin; two cannot begin in one year."""
    if not isinstance(value, Mapping):
        raise ValueError("Send the world calendar as an object")
    rows = value.get("eras")
    if rows is None:
        rows = []
    if not isinstance(rows, list):
        raise ValueError("Send the eras as a list")
    if len(rows) > MAX_ERAS:
        raise ValueError(f"Keep at most {MAX_ERAS} eras")
    eras: List[Dict[str, Any]] = []
    for row in rows:
        if not isinstance(row, Mapping):
            raise ValueError("Each era is an object")
        eras.append({"name": _text(row.get("name"), MAX_NAME), "short": _text(row.get("short"), MAX_SHORT),
                     "start": _year(row.get("start", 0), "An era's first history year"),
                     "first": _year(row.get("first", 1), "The number of an era's first year")})
    eras.sort(key=lambda era: era["start"])
    if len({era["start"] for era in eras}) != len(eras):
        raise ValueError("Two eras cannot begin in the same history year")
    if not eras:
        return None
    return {"schema_version": SCHEMA_VERSION, "eras": eras}


def load(world_dir: str) -> Optional[Dict[str, Any]]:
    """The saved reckoning, or None (unset, or a file that does not read)."""
    path = os.path.join(world_dir, FILE)
    if not os.path.isfile(path):
        return None
    data = read_json(path, None)
    try:
        held = normalise(data) if isinstance(data, Mapping) else None
    except ValueError:
        return None
    if held is not None and isinstance(data.get("updated_at"), (int, float)):
        held["updated_at"] = int(data["updated_at"])
    return held


def read(world_dir: str) -> Dict[str, Any]:
    """What the routes answer: the eras (empty when unset)."""
    held = load(world_dir)
    return {"schema_version": SCHEMA_VERSION, "eras": (held or {}).get("eras", []),
            "updated_at": (held or {}).get("updated_at"), "set": held is not None}


def save(world_dir: str, body: Mapping[str, Any]) -> Dict[str, Any]:
    """Keep the author's reckoning whole; no eras removes the file, so the
    world is as it was before one was set. A save made from an older copy
    than the one kept (``base_updated_at``) is refused."""
    from .document_lock import document_lock
    if not isinstance(body, Mapping):
        raise ValueError("Send the world calendar as an object")
    value = normalise(body)
    path = os.path.join(world_dir, FILE)
    with document_lock(world_dir):
        held = load(world_dir)
        if "base_updated_at" in body and (held or {}).get("updated_at") != body.get("base_updated_at"):
            raise CalendarErasConflict("The world calendar was saved in another window since you opened it; "
                                       "reopen it to see those changes.")
        if value is None:
            if os.path.exists(path):
                os.remove(path)
        else:
            previous = (held or {}).get("updated_at") or 0
            value["updated_at"] = max(int(time.time()), int(previous) + 1)
            atomic_write_json(path, value)
    return read(world_dir)


def era_for(reckoning: Optional[Mapping[str, Any]], year: int) -> Optional[Mapping[str, Any]]:
    eras = (reckoning or {}).get("eras") or []
    if not eras:
        return None
    chosen = eras[0]
    for era in eras:
        if era["start"] <= year:
            chosen = era
    return chosen


def number(reckoning: Optional[Mapping[str, Any]], year: int) -> int:
    era = era_for(reckoning, year)
    return int(year) if era is None else int(era["first"]) + int(year) - int(era["start"])


def label(reckoning: Optional[Mapping[str, Any]], year: Any) -> str:
    """A history year as the world writes it; unset, the number as it is."""
    if reckoning is None or isinstance(year, bool) or not isinstance(year, (int, float)):
        return str(year)
    if isinstance(year, float):
        if year != int(year):
            return str(year)
        year = int(year)
    era = era_for(reckoning, year)
    if era is None:
        return str(year)
    mark = era["short"] or era["name"]
    shown = number(reckoning, year)
    return f"{shown} {mark}" if mark else str(shown)


def span_label(reckoning: Optional[Mapping[str, Any]], first: Any, last: Any) -> str:
    """Years ``first`` to ``last`` (inclusive): ``1204–1290 TA`` within one
    era, ``1290 TA–4 FoA`` across two; unset, ``first–last``."""
    if reckoning is None:
        return f"{first}–{last}" if first != last else str(first)
    if first == last:
        return label(reckoning, first)
    try:
        one, other = era_for(reckoning, int(first)), era_for(reckoning, int(last))
    except (TypeError, ValueError):
        return f"{first}–{last}"
    if one is other and one is not None:
        mark = one["short"] or one["name"]
        text = f"{number(reckoning, int(first))}–{number(reckoning, int(last))}"
        return f"{text} {mark}" if mark else text
    return f"{label(reckoning, first)}–{label(reckoning, last)}"


_NUMERIC = re.compile(r"^\s*(-?\d+)\s*(?:[–-]\s*(-?\d+))?\s*$")


def era_label(reckoning: Optional[Mapping[str, Any]], text: Any) -> str:
    """A Chronicle era's year label: one made of history years alone
    (``0–99``, ``12``: Living History's) in the world's calendar; the
    author's own words, and every label when nothing is set, as they are."""
    words = str(text if text is not None else "")
    match = _NUMERIC.match(words) if reckoning is not None else None
    if not match:
        return words
    if match.group(2) is None:
        return label(reckoning, int(match.group(1)))
    return span_label(reckoning, int(match.group(1)), int(match.group(2)))


_TITLED = re.compile(r"^Years (-?\d+)–(-?\d+)(: .*)?$", re.S)


def era_title(reckoning: Optional[Mapping[str, Any]], title: Any) -> str:
    """Living History's era titles name their years ("Years 0–99: The
    Wasting of SeatC"); those years are written in the world's calendar."""
    text = str(title if title is not None else "")
    match = _TITLED.match(text) if reckoning is not None else None
    if not match:
        return text
    return f"Years {span_label(reckoning, int(match.group(1)), int(match.group(2)))}{match.group(3) or ''}"


def describe(reckoning: Optional[Mapping[str, Any]]) -> str:
    """One line for an export's front matter: how the years are written."""
    eras = (reckoning or {}).get("eras") or []
    return "; ".join(f"{era['name'] or era['short'] or '—'} from history year {era['start']} (written {era['first']})"
                     for era in eras)
