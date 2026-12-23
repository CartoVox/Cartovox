"""A world place's history, as the city builder dates the city's eras by it.

The city builder grows a city in eras (an old town, a medieval town, suburbs) and
shows it as it stood in each. A city opened from the World map is a place the
world's history already speaks of: the Chronicle (``historical_map.json``, the
author's eras and events, and those a Living History run filed there) and the
Living History run's own record of its towns (``history_eras.json``). This reads
what they say about one place:

* ``founded``: the year the place was founded, when the history says so: a
  Living History town the run founded, or a Chronicle settlement event at the
  place whose title says it was founded or settled;
* ``present``: the latest year the history reaches, so the city as planned is
  the city of that year;
* ``events``: the dated events at the place, earliest first: Chronicle events
  that name it (as a participant, in their title or text, or as the place a
  change of state acts on) or stand on it, and the Living History run's own
  entries for it (sacked, renamed, grown).

Nothing here is invented: a place the history says nothing about has no
founding year, and the city's eras stay undated.
"""
from __future__ import annotations

import math
import os
import re
from typing import Any, Dict, List, Mapping, Optional

from .manifest import read_json

#: How many events a city carries; the earliest are kept.
MAX_EVENTS = 40
#: How near a Chronicle event's point must stand to the place to be at it, in km.
NEAR_KM = 15.0
#: Words in a settlement event's title that say the place began then.
_FOUNDING = re.compile(r"\b(found|founded|founding|settled|settlement of|built|raised|established)\b", re.IGNORECASE)

#: Entries of a run's town that the run also files in the Chronicle as a settlement event.
_FILED = frozenset({"founded", "grown", "livelihood"})


def _year(value: Any) -> Optional[int]:
    if isinstance(value, bool) or value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return int(number) if math.isfinite(number) else None


def _km(lon_a: float, lat_a: float, lon_b: float, lat_b: float, radius_km: float) -> float:
    """Great-circle distance between two points, in km."""
    p1, p2 = math.radians(lat_a), math.radians(lat_b)
    dp, dl = p2 - p1, math.radians(lon_b - lon_a)
    h = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * radius_km * math.asin(min(1.0, math.sqrt(h)))


def _names(text: str, name: str) -> bool:
    """Whether ``text`` names the place as a word (or a ``[[link]]``), not inside another word."""
    return bool(name) and re.search(r"(?<![\w])" + re.escape(name) + r"(?![\w])", text or "", re.IGNORECASE) is not None


def _chronicle_events(world_dir: str, place_id: str, names, at, radius_km: float):
    """The canon line's dated events at the place, and the latest year it reaches."""
    from .historical_maps import HISTORY_FILE, _lines
    raw = read_json(os.path.join(world_dir, HISTORY_FILE), {}) or {}
    if not isinstance(raw, Mapping) or not raw.get("eras"):
        return [], None
    lines, _skipped = _lines(raw)
    events, latest = [], None
    for era in lines[0]["eras"]:
        for key in ("start_year", "end_year"):
            if era.get(key) is not None:
                latest = era[key] if latest is None else max(latest, era[key])
        for event in era.get("events") or []:
            year = _year(event.get("year"))
            if year is None:
                year = _year(era.get("start_year"))
            if year is None:
                continue
            latest = year if latest is None else max(latest, year)
            here = (any(str(p).casefold() == name.casefold() for p in event.get("participants") or [] for name in names)
                    or any(_names(event.get(key) or "", name) for key in ("title", "description") for name in names)
                    or any(str(change.get("target_id") or "") == place_id for change in event.get("state_changes") or []
                           if isinstance(change, Mapping)))
            geometry = event.get("geometry") or {}
            coords = geometry.get("coordinates") if geometry.get("type") == "point" else None
            if not here and at and isinstance(coords, list) and len(coords) >= 2:
                try:
                    here = _km(float(coords[0]), float(coords[1]), at[0], at[1], radius_km) <= NEAR_KM
                except (TypeError, ValueError):
                    here = False
            if not here:
                continue
            title = str(event.get("title") or "").strip()
            events.append({"year": year, "title": title[:180], "kind": str(event.get("type") or "other"),
                           "era": str(era.get("title") or "")[:160], "source": "chronicle",
                           "founding": event.get("type") == "settlement" and bool(_FOUNDING.search(title)),
                           # Which of the title's numbers are years (world/history_years.py).
                           **({"dated": event["dated"]} if (event.get("dated") or {}).get("title") else {})})
    return events, latest


def _living_events(world_dir: str, place_id: str):
    """The Living History run's record of the place: (founded, start, end, events),
    ``start`` None when the run does not know the place."""
    eras = read_json(os.path.join(world_dir, "history_eras.json"), {}) or {}
    if not isinstance(eras, Mapping):
        return None, None, None, []
    start, end = _year(eras.get("start_year")), _year(eras.get("end_year"))
    town = next((row for row in eras.get("towns") or [] if isinstance(row, Mapping)
                 and str(row.get("id")) == place_id), None)
    if town is None:
        return None, None, end, []
    events = []
    for entry in town.get("history") or []:
        if not isinstance(entry, (list, tuple)) or len(entry) < 2 or _year(entry[0]) is None:
            continue
        kind = str(entry[1])
        what = str(entry[2]) if len(entry) > 2 and entry[2] is not None else ""
        events.append({"year": _year(entry[0]), "title": (f"{kind.capitalize()}: {what}" if what else kind.capitalize())[:180],
                       "kind": kind, "era": "", "source": "living_history", "founding": kind == "founded"})
    return _year(town.get("founded")), start, end, events


def place_chronicle(world_dir: str, place_id: str, name: str, lonlat=None,
                    radius_km: float = 6371.0) -> Dict[str, Any]:
    """What the world's history says of one place: ``{founded, present, basis,
    standing_by, events}``. ``founded`` and ``present`` are years or None;
    ``basis`` says where the founding year came from; ``standing_by`` is the
    first year of a Living History run that found the place already standing."""
    from .naming import load_name_choices
    # An event written before the place was renamed still names it as it was.
    before = (load_name_choices(world_dir)["entities"].get(f"cities:{place_id}") or {}).get("replaced")
    names = [str(row) for row in (name, before) if row]
    chronicle, latest = _chronicle_events(world_dir, place_id, names, lonlat, radius_km)
    founded, start, end, living = _living_events(world_dir, place_id)
    # The run files its foundings and growth in the Chronicle too: told once.
    told = {row["year"] for row in chronicle if row["kind"] == "settlement"}
    living = [row for row in living if row["kind"] not in _FILED or row["year"] not in told]
    events = sorted(chronicle + living, key=lambda row: (row["year"], row["source"], row["title"]))
    basis = None
    if founded is not None:
        basis = "living_history"
    else:
        first = next((row for row in events if row["founding"]), None)
        if first is not None:
            founded, basis = first["year"], first["source"]
    years = [y for y in (latest, end) + tuple(row["year"] for row in events) if y is not None]
    present = max(years) if years else None
    if founded is not None and (present is None or present <= founded):
        present = None
    # A place the run found already standing when its history began: its old town is
    # older than the run's first year.
    standing = start if founded is None and start is not None else None
    return {"version": 1, "founded": founded, "present": present, "basis": basis,
            "standing_by": standing, "events": events[:MAX_EVENTS]}
