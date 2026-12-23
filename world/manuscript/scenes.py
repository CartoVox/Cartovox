"""Scenes inside a chapter.

A scene starts at ``<!-- atlas:scene id=s3 -->`` on its own line; the text
before the first marker is the implicit opening scene, id ``open``. The
marker carries only the id: its title, point of view, place, time and
summary live in ``manuscript.json`` under the chapter, keyed by id, so the
Markdown stays readable in any editor and reordering a scene is a text move.
Metadata for an id whose marker is gone is kept (the marker may come back
from history or a paste) but never listed.
"""

from __future__ import annotations

import math
import re
from typing import Any, Mapping

from .base import ManuscriptError
from .metrics import count_words
from .planning import clean_colour, clean_scene_fields
from .storage import _clean_detail

SCENE_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,40}$")
SCENE_MARKER_RE = re.compile(r"^[ \t]*<!-- atlas:scene id=([A-Za-z0-9_-]{1,40}) -->[ \t]*$", re.M)
OPENING_ID = "open"
MAX_SCENE_TITLE = 120
MAX_SCENE_DETAIL = 160
MAX_SCENE_SUMMARY = 4_000
MAX_SCENES = 400
MAX_SCENE_TAGS = 16
MAX_SCENE_TAG_CHARS = 80
JOURNEY_EXCEPTIONS = ("time_jump", "unusual_travel")
SCENE_FIELDS = ("title", "pov", "location", "when", "summary", "location_id", "day", "hour", "year",
                "travel_mode", "travel_profile", "travel_party_size", "travel_season",
                "journey_from_id", "journey_drawn", "journey_exception", "chronology", "history_branch", "plotlines", "characters",
                "chronicle_event_id", "chronicle_event_branch", "colour", "fields")


def normalise_scene_tags(value: Any, *, strict: bool = False) -> list[str]:
    """Bounded author labels, shared by plotlines and participating characters."""
    if value is None:
        return []
    if isinstance(value, str):
        value = value.split(',')
    if not isinstance(value, (list, tuple)) or any(not isinstance(row, str) for row in value):
        if strict:
            raise ManuscriptError('Scene tags must be names separated by commas or a list of names')
        return []
    rows, seen = [], set()
    for row in value:
        text = _clean_detail(row, limit=MAX_SCENE_DETAIL)
        if strict and ',' in text:
            raise ManuscriptError('Put each scene tag name in its own list entry; names cannot contain commas')
        if strict and len(text) > MAX_SCENE_TAG_CHARS:
            raise ManuscriptError(f'Scene tag names can have at most {MAX_SCENE_TAG_CHARS} characters')
        text = text[:MAX_SCENE_TAG_CHARS]
        if not text or text.casefold() in seen:
            continue
        if len(rows) == MAX_SCENE_TAGS:
            if strict:
                raise ManuscriptError(f'A scene can have at most {MAX_SCENE_TAGS} names in each tag field')
            break
        rows.append(text)
        seen.add(text.casefold())
    return rows


def journey_settings(row: Mapping[str, Any], *, strict: bool = False) -> dict[str, Any]:
    """Travel inputs retained by a scene; legacy scenes keep their defaults.

    An empty season means use the scene's departure date. ``annual`` is an
    explicit choice and must not be replaced by that date's season.
    """
    from world.travel_settings import PROFILES, SEASONS
    profile = row.get("travel_profile")
    season = row.get("travel_season")
    profile = "balanced" if profile is None or profile == "" else profile
    season = "" if season is None else season
    if not isinstance(profile, str) or profile not in PROFILES:
        if strict:
            raise ManuscriptError("Choose a supported journey preference")
        profile = "balanced"
    if not isinstance(season, str) or (season and season not in SEASONS):
        if strict:
            raise ManuscriptError("Choose a supported journey season or use the departure date")
        season = ""
    supplied = row.get("travel_party_size")
    try:
        party = 4.0 if supplied is None or supplied == "" else float(supplied)
    except (TypeError, ValueError):
        party = 0.0
    if isinstance(supplied, bool) or not 1 <= party <= 50 or int(party) != party:
        if strict:
            raise ManuscriptError("Journey party size must be a whole number between 1 and 50")
        party = 4
    return {"profile": profile, "party_size": int(party), "season": season}


def journey_drawn(value: Any, *, strict: bool = False) -> dict[str, Any] | None:
    """The way an author drew for a scene's journey (world/travel_drawn.py):
    its points, and the two places it was drawn between."""
    if not value:
        return None
    from ..travel_drawn import drawn_points
    try:
        points = drawn_points(value["points"])
        ends = [_clean_detail(value[end], limit=MAX_SCENE_DETAIL) for end in ("from", "to")]
    except (KeyError, TypeError, ValueError) as error:
        if strict:
            raise ManuscriptError("The drawn route could not be read. Draw it again in Travel") from error
        return None
    return {"points": [[round(lon, 6), round(lat, 6)] for lon, lat in points], "from": ends[0], "to": ends[1]}


def drawn_way(scene: Mapping[str, Any], origin: Any, target: Any) -> list | None:
    """The points a scene's journey from ``origin`` to ``target`` was drawn
    along; None once the scene is given another place to leave or to reach."""
    line = scene.get("journey_drawn")
    return line["points"] if line and (line["from"], line["to"]) == (origin, target) else None


def scene_marker(scene_id: str) -> str:
    return f"<!-- atlas:scene id={scene_id} -->"


def clean_scene_id(value: Any) -> str:
    scene_id = str(value or "").strip()
    if not SCENE_ID_RE.match(scene_id):
        raise ManuscriptError("Scene id must be letters, digits, - or _")
    return scene_id


def _number_field(value: Any, low: float, high: float) -> float | None:
    if value is None or str(value).strip() == "":
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if number != number or number < low or number > high:
        return None
    return int(number) if number == int(number) else round(number, 2)


def world_calendar(world_dir: str) -> dict[str, Any]:
    """The world's own year and day, on which a scene's Day and Hour are read.

    A scene's Day of year runs from 1 to the year's last whole local day and
    its Hour from 0 to the last hour a local day begins: on a world of 402
    local days of 26 hours that is 1-402 and 0-25, not Earth's 1-365 and
    0-23, which is what the fields used to suggest on every world.
    """
    from .. import gazetteer as gz
    world = gz._World(world_dir)
    year = (gz._num(((world.calendar or {}).get("year") or {}).get("days"))
            or gz._num(world.config.get("year_length_days")) or 365.0)
    hours = (gz._num((world.summary.get("planet") or {}).get("day_length_hours"))
             or gz._num(((world.calendar or {}).get("day") or {}).get("hours"))
             or gz._num(world.config.get("day_length_hours")) or 24.0)
    from ..calendar import hours_in_day
    hours = hours_in_day(world.calendar, hours)
    return {"year_days": round(year, 2), "day_hours": round(hours, 2),
            "last_day": max(1, math.floor(year)),
            "last_hour": max(0, math.ceil(hours) - 1)}


def check_scene_time(details: Mapping[str, Any], calendar: Mapping[str, Any]) -> None:
    """Refuse a Day or Hour that falls outside the world's own calendar."""
    if details.get("day") not in (None, ""):
        day = _number_field(details["day"], 1, 100_000)
        if day is None or day > calendar["year_days"]:
            raise ManuscriptError(
                f"Day of year runs from 1 to {calendar['last_day']} in this world’s calendar")
    if details.get("hour") not in (None, ""):
        hour = _number_field(details["hour"], 0, 100)
        if hour is None or hour >= calendar["day_hours"]:
            raise ManuscriptError(
                f"Hour runs from 0 to {calendar['last_hour']} in this world’s "
                f"{calendar['day_hours']:g}-hour day")


def normalise_scene(row: Mapping[str, Any]) -> dict[str, Any] | None:
    """One manifest scene entry, bounded; ``None`` when the id is unusable."""
    try:
        scene_id = clean_scene_id(row.get("id"))
    except ManuscriptError:
        return None
    settings = journey_settings(row)
    from ..historical_state import branch_id
    try:
        history_branch = branch_id(row.get("history_branch"))
    except ValueError:
        history_branch = "canon"
    return {
        "id": scene_id,
        "title": _clean_detail(row.get("title"), limit=MAX_SCENE_TITLE),
        "pov": _clean_detail(row.get("pov"), limit=MAX_SCENE_DETAIL),
        "plotlines": normalise_scene_tags(row.get("plotlines")),
        "characters": normalise_scene_tags(row.get("characters")),
        "location": _clean_detail(row.get("location"), limit=MAX_SCENE_DETAIL),
        "when": _clean_detail(row.get("when"), limit=MAX_SCENE_DETAIL),
        "summary": _clean_detail(row.get("summary"), limit=MAX_SCENE_SUMMARY, multiline=True),
        # Where and when in the world: a gazetteer id, a day of the year,
        # an hour of the day and a year number; blank when unknown.
        "location_id": _clean_detail(row.get("location_id"), limit=MAX_SCENE_DETAIL),
        "day": _number_field(row.get("day"), 1, 100_000),
        "hour": _number_field(row.get("hour"), 0, 100),
        "year": _number_field(row.get("year"), -1_000_000, 1_000_000),
        "history_branch": history_branch,
        **({'chronicle_event_id': _clean_detail(row['chronicle_event_id'], limit=100),
            'chronicle_event_branch': _clean_detail(row.get('chronicle_event_branch') or history_branch, limit=100)}
           if row.get('chronicle_event_id') else {}),
        "travel_mode": str(row.get("travel_mode") or "") if row.get("travel_mode") in
                       ("foot", "horse", "caravan", "wagon", "courier", "march", "ship", "rail") else "",
        "travel_profile": settings["profile"],
        "travel_party_size": settings["party_size"],
        "travel_season": settings["season"],
        "journey_from_id": _clean_detail(row.get("journey_from_id"), limit=MAX_SCENE_DETAIL),
        **({"journey_drawn": line} if (line := journey_drawn(row.get("journey_drawn"))) else {}),
        **({"journey_exception": row["journey_exception"]}
           if row.get("journey_exception") in JOURNEY_EXCEPTIONS else {}),
        "chronology": str(row.get("chronology") or "") if row.get("chronology") in
                      ("continuous", "flashback", "parallel") else "",
        # The author's colour label and custom field values (planning.py).
        "colour": clean_colour(row.get("colour")),
        "fields": clean_scene_fields(row.get("fields")),
    }


def normalise_scenes(value: Any) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    seen: set[str] = set()
    for row in value or []:
        if not isinstance(row, Mapping):
            continue
        scene = normalise_scene(row)
        if scene is None or scene["id"] in seen:
            continue
        seen.add(scene["id"])
        rows.append(scene)
        if len(rows) >= MAX_SCENES:
            break
    return rows


#: A line that breaks scenes in a manuscript brought in from a file: the
#: marks CartoVox's own exports print (base.SCENE_BREAK_MARKS) and the
#: writer's usual ``***``, ``~~~`` and ``#``. Left as it is, ``~~~`` opens a
#: block of code in Markdown, and the rest of the chapter becomes one.
SCENE_BREAK_LINE_RE = re.compile(
    r"^[ \t]*(?:\\?\*[ \t]*\\?\*[ \t]*\\?\*|\u2042|\u2766|\u00b7[ \t]*\u00b7[ \t]*\u00b7|(?:\\?~[ \t]*){3,}|\\?#)[ \t]*$",
    re.M)


def marked_scene_breaks(markdown: str) -> str:
    """An imported chapter with its scene breaks as scenes: each break line
    becomes a scene marker, the text before the first one the opening scene.
    A book exported and brought back in kept every word but lost its scenes:
    the export prints a marker as ``* * *`` and the import read that as a
    paragraph (QA116S turn 4). Text with markers already is left alone."""
    text = str(markdown or "")
    if SCENE_MARKER_RE.search(text) or not SCENE_BREAK_LINE_RE.search(text):
        return text
    count = 0

    def mark(_match: "re.Match[str]") -> str:
        nonlocal count
        count += 1
        return scene_marker(f"s{count}")

    return SCENE_BREAK_LINE_RE.sub(mark, text)


def split_scenes(markdown: str) -> list[dict[str, Any]]:
    """The chapter as ordered segments: ``[{id, start, end, text}]``.

    ``start``/``end`` are character offsets of the whole segment including
    its marker line, so a move can lift the segment out intact. The opening
    segment exists only when there is text before the first marker.
    """
    text = str(markdown or "")
    markers = list(SCENE_MARKER_RE.finditer(text))
    segments: list[dict[str, Any]] = []
    if not markers:
        return [{"id": OPENING_ID, "start": 0, "end": len(text), "text": text}] if text.strip() else []
    first = markers[0].start()
    if text[:first].strip():
        segments.append({"id": OPENING_ID, "start": 0, "end": first, "text": text[:first]})
    for index, match in enumerate(markers):
        end = markers[index + 1].start() if index + 1 < len(markers) else len(text)
        segments.append({"id": match.group(1), "start": match.start(), "end": end, "text": text[match.start():end]})
    return segments


def scene_splits(markdown: str) -> list[dict[str, Any]]:
    """The half of ``scene_rows`` that only the text decides: which scenes
    there are, in what order, and how long each one is. Kept apart from the
    metadata so a listing can remember it per file (see ``_measured``)."""
    return [{"id": segment["id"], "index": index, "words": count_words(segment["text"])}
            for index, segment in enumerate(split_scenes(markdown))]


def scene_rows_from(splits: list[dict[str, Any]],
                    metadata: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
    """``scene_rows`` once the text has already been split."""
    by_id = {row["id"]: row for row in (metadata or [])}
    rows = []
    for split in splits:
        meta = by_id.get(split["id"]) or normalise_scene({"id": split["id"]})
        rows.append({**meta, **split})
    return rows


def scene_rows(markdown: str, metadata: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
    """Scenes in text order with their metadata and word counts."""
    return scene_rows_from(scene_splits(markdown), metadata)


def next_scene_id(markdown: str, metadata: list[dict[str, Any]] | None) -> str:
    """``s<n>`` one past the highest numbered id in the text or the manifest."""
    highest = 0
    ids = [segment["id"] for segment in split_scenes(markdown)] + [row["id"] for row in (metadata or [])]
    for scene_id in ids:
        match = re.fullmatch(r"s(\d+)", scene_id)
        if match:
            highest = max(highest, int(match.group(1)))
    return f"s{highest + 1}"


def with_scene_details(metadata: list[dict[str, Any]] | None, scene_id: Any,
                       details: Mapping[str, Any]) -> list[dict[str, Any]]:
    """The manifest scene list with one scene's details replaced."""
    scene_id = clean_scene_id(scene_id)
    if not isinstance(details, Mapping):
        raise ManuscriptError("Scene details must be an object")
    for field in ('plotlines', 'characters'):
        if field in details:
            normalise_scene_tags(details[field], strict=True)
    from ..travel_settings import MODES as TRAVEL_MODES
    if 'travel_mode' in details and details['travel_mode'] not in ('', None, *TRAVEL_MODES):
        raise ManuscriptError('Choose a supported travel mode')
    if 'chronology' in details and details['chronology'] not in ('', None, 'continuous', 'flashback', 'parallel'):
        raise ManuscriptError('Choose continuous chronology, a flashback or a parallel scene')
    if 'journey_exception' in details and details['journey_exception'] not in ('', None, *JOURNEY_EXCEPTIONS):
        raise ManuscriptError('Choose an intentional time jump or unusual travel')
    journey_settings(details, strict=True)
    journey_drawn(details.get('journey_drawn'), strict=True)
    if 'fields' in details:
        clean_scene_fields(details['fields'], strict=True)
    if 'history_branch' in details:
        from ..historical_state import branch_id
        try:
            branch_id(details['history_branch'])
        except ValueError as error:
            raise ManuscriptError(str(error)) from error
    rows = [dict(row) for row in (metadata or []) if row["id"] != scene_id]
    current = next((row for row in (metadata or []) if row["id"] == scene_id), None) or {"id": scene_id}
    merged = {**current, **{key: details[key] for key in SCENE_FIELDS if key in details}, "id": scene_id}
    scene = normalise_scene(merged)
    if scene is None:
        raise ManuscriptError("Scene id must be letters, digits, - or _")
    rows.append(scene)
    if len(rows) > MAX_SCENES:
        raise ManuscriptError(f"A chapter can carry at most {MAX_SCENES} scenes")
    return rows


def moved_scene_text(markdown: str, metadata: list[dict[str, Any]] | None,
                     scene_id: Any, direction: Any) -> tuple[str, list[dict[str, Any]]]:
    """The chapter text with one scene swapped with its neighbour.

    The opening scene has no marker; when it takes part in a move it gets
    one so it stays identifiable, and its metadata follows the new id.
    """
    scene_id = clean_scene_id(scene_id)
    try:
        step = int(direction)
    except (TypeError, ValueError) as exc:
        raise ManuscriptError("Direction must be -1 or 1") from exc
    if step not in (-1, 1):
        raise ManuscriptError("Direction must be -1 or 1")
    segments = split_scenes(markdown)
    index = next((i for i, segment in enumerate(segments) if segment["id"] == scene_id), -1)
    if index < 0:
        raise ManuscriptError("Scene not found in the chapter")
    target = index + step
    if target < 0 or target >= len(segments):
        raise ManuscriptError("The scene is already at that end of the chapter")
    metadata = [dict(row) for row in (metadata or [])]
    opening = next((segment for segment in segments if segment["id"] == OPENING_ID), None)
    if opening is not None:
        fresh = next_scene_id(markdown, metadata)
        opening["id"] = fresh
        opening["text"] = scene_marker(fresh) + "\n\n" + opening["text"].lstrip("\n")
        for row in metadata:
            if row["id"] == OPENING_ID:
                row["id"] = fresh
    segments[index], segments[target] = segments[target], segments[index]
    parts = []
    for segment in segments:
        body = segment["text"].strip("\n")
        parts.append(body)
    return "\n\n".join(parts) + "\n", metadata


def _fresh_id(markdown: str, metadata: list[dict[str, Any]], taken: set[str]) -> str:
    """``s<n>`` past every id in the text, the manifest and ``taken``."""
    highest = int(next_scene_id(markdown, metadata)[1:]) - 1
    for scene_id in taken:
        match = re.fullmatch(r"s(\d+)", scene_id)
        if match:
            highest = max(highest, int(match.group(1)))
    return f"s{highest + 1}"


def _mark_opening(segments: list[dict[str, Any]], markdown: str, metadata: list[dict[str, Any]],
                  taken: set[str]) -> str:
    """Give a chapter's unmarked opening scene a marker before a move, so it
    stays a scene of its own wherever another lands beside it; its metadata
    follows the new id, which is returned ("" when there is no opening)."""
    opening = next((segment for segment in segments if segment["id"] == OPENING_ID), None)
    if opening is None:
        return ""
    fresh = _fresh_id(markdown, metadata, taken)
    opening["id"] = fresh
    opening["text"] = scene_marker(fresh) + "\n\n" + opening["text"].lstrip("\n")
    for row in metadata:
        if row["id"] == OPENING_ID:
            row["id"] = fresh
    taken.add(fresh)
    return fresh


def _joined(segments: list[dict[str, Any]]) -> str:
    parts = [segment["text"].strip("\n") for segment in segments]
    parts = [part for part in parts if part]
    return "\n\n".join(parts) + "\n" if parts else ""


def placed_scene_texts(source: str, source_meta: list[dict[str, Any]] | None, scene_id: Any,
                       target: str | None = None, target_meta: list[dict[str, Any]] | None = None,
                       before: Any = "") -> dict[str, Any]:
    """Lift one scene out of a chapter and set it down before ``before`` (a
    scene id; empty for the end), in the same chapter when ``target`` is
    None or in another chapter's text. The Outline's drag uses it.

    Returns the new source text and metadata and, for another chapter, the
    new target text and metadata, plus the id the scene carries now: an
    id the target already uses, or the opening scene's ``open``, becomes
    the target's next free ``s<n>``.
    """
    scene_id = clean_scene_id(scene_id)
    before = clean_scene_id(before) if str(before or "").strip() else ""
    source_meta = [dict(row) for row in (source_meta or [])]
    segments = split_scenes(source)
    index = next((i for i, segment in enumerate(segments) if segment["id"] == scene_id), -1)
    if index < 0:
        raise ManuscriptError("Scene not found in the chapter")
    if target is None:
        if before == scene_id:
            return {"source": source, "source_meta": source_meta, "scene": scene_id}
        opened = _mark_opening(segments, source, source_meta, set())
        if before == OPENING_ID:
            before = opened
        moving = segments.pop(index)
        at = next((i for i, segment in enumerate(segments) if segment["id"] == before), None)
        if before and at is None:
            raise ManuscriptError("The scene to place it before is not in the chapter")
        segments.insert(len(segments) if at is None else at, moving)
        return {"source": _joined(segments), "source_meta": source_meta, "scene": moving["id"]}
    target_meta = [dict(row) for row in (target_meta or [])]
    landing = split_scenes(target)
    taken = {segment["id"] for segment in landing} | {row["id"] for row in target_meta}
    opened = _mark_opening(landing, target, target_meta, taken)
    if before == OPENING_ID:
        before = opened
    at = next((i for i, segment in enumerate(landing) if segment["id"] == before), None)
    if before and at is None:
        raise ManuscriptError("The scene to place it before is not in that chapter")
    moving = segments.pop(index)
    row = next((item for item in source_meta if item["id"] == moving["id"]), None)
    source_meta = [item for item in source_meta if item["id"] != moving["id"]]
    new_id = moving["id"]
    if new_id == OPENING_ID or new_id in taken:
        new_id = _fresh_id(target, target_meta, taken)
    body = moving["text"]
    marker = SCENE_MARKER_RE.match(body)
    body = body[marker.end():] if marker else body
    landing.insert(len(landing) if at is None else at,
                   {"id": new_id, "text": scene_marker(new_id) + "\n\n" + body.lstrip("\n")})
    if row is not None:
        target_meta = [item for item in target_meta if item["id"] != new_id] + [{**row, "id": new_id}]
    if len(target_meta) > MAX_SCENES:
        raise ManuscriptError(f"A chapter can carry at most {MAX_SCENES} scenes")
    return {"source": _joined(segments), "source_meta": source_meta,
            "target": _joined(landing), "target_meta": target_meta, "scene": new_id}
