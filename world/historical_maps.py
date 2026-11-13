"""Authored human-history eras layered over a committed world map."""

from __future__ import annotations

import copy
import hashlib
import json
import math
import os
import re
import time
from typing import Any, Dict, List, Mapping, Optional

from . import annotations as anno
from .lore_map import build_lore_overlay
from .manifest import atomic_write_json, read_json


HISTORY_FILE = "historical_map.json"
# The author's recent Chronicle edits, each with the document it replaced, so
# Undo can put an era or an event back. A convenience beside the Chronicle,
# not part of the world: it is not copied into revisions.
UNDO_FILE = "historical_map.undo.json"
UNDO_LIMIT = 20
# Choices of what to read, not edits: they are never undone.
_UNRECORDED = frozenset({"activate_era", "set_base_map", "activate_branch"})
SCHEMA_VERSION = 1
EVENT_TYPES = {
    "war": {"label": "War or battle", "geometry": "area", "colour": "#dc6c63"},
    "migration": {"label": "Migration", "geometry": "line", "colour": "#78b7cc"},
    "border": {"label": "Border change", "geometry": "area", "colour": "#d9b765"},
    "settlement": {"label": "Settlement change", "geometry": "point", "colour": "#8fc485"},
    "route": {"label": "Route or expedition", "geometry": "line", "colour": "#d99a66"},
    "disaster": {"label": "Disaster", "geometry": "area", "colour": "#b57bc5"},
    "politics": {"label": "Political event", "geometry": "point", "colour": "#c5bca9"},
    "other": {"label": "Other event", "geometry": "point", "colour": "#e4b85f"},
}
#: Chronicle events are the one system that already stored geometry in a
#: tagged form, so its vocabulary is the one the shared module adopted.
EVENT_KINDS = (anno.POINT, anno.LINE, anno.AREA)

MAX_EVENTS = 400
MAX_ERAS = 120
#: The years a chronicle can be dated across, either side of year 0.
YEAR_LIMIT = 10_000_000
_YEAR = re.compile(r"^\s*(?:year\s+|y\.?\s*)?([-−]?\d{1,8})(?!\d)", re.IGNORECASE)


def _year(value: Any) -> int | None:
    """A year the chronicle can place in time, or None when it is undated.

    A number, or text that starts with one ("340", "Year 12", "-80 BR");
    words alone ("Deep time", "The present") stay undated, since reading a
    year into them would invent one.
    """
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        number = int(value)
    else:
        match = _YEAR.match(str(value or ""))
        if not match:
            return None
        number = int(match.group(1).replace("−", "-"))
    return number if -YEAR_LIMIT <= number <= YEAR_LIMIT else None

_id = anno.identifier
_text = anno.text
_presentation_text = anno.presentation_text
_point = anno.vertex


def _geometry(value: Mapping[str, Any] | None,
              event_type: str) -> Dict[str, Any]:
    """Normalise an event's stored `{type, coordinates}` pair.

    An event whose geometry is unusable keeps its type and loses its
    coordinates rather than being rejected: an undated war with no drawn
    front is still a real entry in the chronicle, it just does not appear
    on the map.
    """
    value = value or {}
    expected = EVENT_TYPES[event_type]["geometry"]
    kind = str(value.get("type") or expected)
    if kind not in EVENT_KINDS:
        kind = expected
    raw = value.get("coordinates") or []
    if kind == anno.POINT:
        points = _point(raw) or []
    else:
        try:
            points = anno.vertices(raw, minimum=anno.MINIMUM_POINTS[kind],
                                   label=f"{event_type} {kind}")
            if kind == anno.AREA:
                # +180 and -180 are one meridian but distinct endpoints of
                # an explicitly full-width area. Do not collapse its width.
                valid = (item for item in raw if _point(item) is not None)
                for point, original in zip(points, valid):
                    if float(original[0]) == 180:
                        point[0] = 180.0
        except ValueError:
            points = []
    return {"type": kind, "coordinates": points}


def _measured_evidence(value: Any) -> list[Dict[str, str]]:
    """Keep a small, presentation-safe evidence bundle with a proposal."""
    output = []
    for row in value if isinstance(value, list) else []:
        if not isinstance(row, Mapping):
            continue
        label = _presentation_text(row.get("label"), 120)
        measured = _presentation_text(row.get("value"), 500)
        if not measured:
            continue
        output.append({
            "label": label or "Evidence",
            "value": measured,
            "source": _text(row.get("source"), 180),
        })
        if len(output) >= 12:
            break
    return output


#: "Westhaven → Saltmere": the arrow an author types between a name and the
#: one that replaced it.
_RENAME_ARROW = re.compile(r"\s*(?:→|->|=>)\s*")


def _renames(value: Any) -> List[Dict[str, str]]:
    """The names an event changes, each {from, to}, from rows or "Old → New"."""
    output: List[Dict[str, str]] = []
    for row in value if isinstance(value, (list, tuple)) else []:
        if isinstance(row, Mapping):
            old, new = row.get("from"), row.get("to")
        else:
            parts = _RENAME_ARROW.split(str(row or ""), maxsplit=1)
            old, new = (parts + [""])[:2]
        old, new = _presentation_text(old, 120), _presentation_text(new, 120)
        if not old or not new or old.casefold() == new.casefold():
            continue
        if any(item["from"] == old and item["to"] == new for item in output):
            continue
        output.append({"from": old, "to": new})
        if len(output) >= 20:
            break
    return output


def _event_day(value: Any) -> Optional[int]:
    """Optional one-based calendar day; blank and invalid dates stay unset."""
    if value is None or isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return int(number) if math.isfinite(number) and number.is_integer() and 1 <= number <= 100000 else None


def _normalise_event(value: Mapping[str, Any]) -> Dict[str, Any]:
    from .historical_state import state_changes
    event_type = str(value.get("type") or "other")
    if event_type not in EVENT_TYPES:
        event_type = "other"
    fallback = EVENT_TYPES[event_type]["colour"]
    participants = anno.unique_strings(value.get("participants"), limit=40,
                                       width=100, clean=_presentation_text)
    return {
        "id": _text(value.get("id"), 100) or _id("event"),
        "type": event_type,
        "title": _presentation_text(value.get("title") or value.get("event"), 180) or "Untitled event",
        "description": _presentation_text(value.get("description"), 3000),
        "participants": participants,
        "geometry": _geometry(value.get("geometry"), event_type),
        "colour": anno.colour(value.get("colour"), fallback),
        "persistent": bool(value.get("persistent", False)),
        # When it happened, and until when it held (exclusive); an event
        # without a year happens when its era begins.
        "year": _year(value.get("year")),
        "end_year": _year(value.get("end_year")),
        "day_of_year": _event_day(value.get("day_of_year")),
        # Places this event ends (a sack, a flood), by name: a chapter set
        # later that is there or names them is flagged by the continuity checks.
        "ends": anno.unique_strings(value.get("ends"), limit=20, width=120, clean=_presentation_text),
        # Names this event changes ("Westhaven → Saltmere"): a chapter set
        # before it that already uses the new name is flagged.
        "renames": _renames(value.get("renames")),
        "state_changes": state_changes(value.get("state_changes")),
        "source_event_id": _text(value.get("source_event_id"), 120) or None,
        "canon_status": _text(value.get("canon_status"), 60) or "author_canon",
        "author_question": _presentation_text(
            value.get("author_question"), 1000),
        "measured_evidence": _measured_evidence(
            value.get("measured_evidence")),
        "updated_at": anno.timestamp(value.get("updated_at")),
    }


def _normalise_era(value: Mapping[str, Any], order: int) -> Dict[str, Any]:
    events = anno.normalise_children(value.get("events"), _normalise_event,
                                     MAX_EVENTS)
    return {
        "id": _text(value.get("id"), 100) or _id("era"),
        "title": _presentation_text(value.get("title") or value.get("era"), 160) or f"Era {order + 1}",
        "year_label": _presentation_text(value.get("year_label") or value.get("year"), 100) or "Undated",
        # The era's years, for scrubbing the chronicle by year: given, or
        # read from a label that starts with a number.
        "start_year": _year(value.get("start_year")) if value.get("start_year") not in (None, "")
        else _year(value.get("year_label") or value.get("year")),
        "end_year": _year(value.get("end_year")),
        "summary": _presentation_text(value.get("summary"), 3000),
        "order": max(0, int(value.get("order", order))),
        "events": events,
        "created_at": anno.timestamp(value.get("created_at")),
        "updated_at": anno.timestamp(value.get("updated_at")),
    }


#: Words that type a Chronicle event, matched from the start of a word so a
#: name cannot type it: "Warwick" is not a war and "Felicity" not a city.
_EVENT_WORDS = tuple((event_type, re.compile(r"\b(?:" + "|".join(words) + r")", re.IGNORECASE))
                     for event_type, words in (
    ("war", ("wars?\\b", "battle", "siege", "conquest", "invasion", "invade")),
    ("migration", ("migrat", "diaspora", "refuge", "exodus")),
    ("border", ("border", "frontier", "annex")),
    ("settlement", ("founded\\b", "settle", "city\\b", "cities\\b", "hearth", "abandon")),
    ("route", ("routes?\\b", "roads?\\b", "voyage", "expedition", "trade\\b", "trading")),
    ("disaster", ("eruption", "erupt", "flood", "plague", "quake", "disaster")),
))


def _event_type(text: str) -> str:
    for event_type, pattern in _EVENT_WORDS:
        if pattern.search(text or ""):
            return event_type
    return "politics"


def _find_location(event: Mapping[str, Any], features: list[dict],
                   lore: Mapping[str, Any]) -> list[float]:
    location = str(event.get("location") or "").strip().lower()
    if location:
        exact = next((row for row in features
                      if row["name"].strip().lower() == location), None)
        if exact:
            return [exact["lon"], exact["lat"]]
        contained = next((row for row in features
                          if row["name"].strip().lower() in location), None)
        if contained:
            return [contained["lon"], contained["lat"]]
    realm_by_name = {str(row.get("name") or "").lower(): row
                     for row in lore.get("realms") or []}
    feature_by_name = {row["name"].strip().lower(): row for row in features}
    for participant in event.get("participants") or []:
        realm = realm_by_name.get(str(participant).lower())
        capital = feature_by_name.get(str((realm or {}).get("capital") or "").lower())
        if capital:
            return [capital["lon"], capital["lat"]]
    return []


def _lore_eras(world_dir: str) -> list[dict]:
    lore = read_json(os.path.join(world_dir, "world_lore.json"), {}) or {}
    features = build_lore_overlay(world_dir).get("features") or []
    eras = []
    for order, source_era in enumerate(lore.get("timeline") or []):
        events = []
        for source in source_era.get("events") or []:
            text = str(source.get("event") or "Untitled event")
            event_type = _event_type(" ".join((text, str(source.get("result") or ""))))
            coordinates = _find_location(source, features, lore)
            canon_status = source.get("canon_status") or "generated_suggestion"
            description_parts = []
            if canon_status == "generated_proposal":
                description_parts.append(
                    "Proposal awaiting author acceptance; this is not canon.")
            description_parts.extend(part for part in (
                source.get("cause"), source.get("result"),
                source.get("persistent_consequence")) if part)
            if source.get("author_question"):
                description_parts.append(
                    f"Author decision: {source['author_question']}")
            events.append(_normalise_event({
                "id": f"history_{source.get('id') or _id('source')}",
                "title": text,
                "description": " ".join(description_parts),
                "participants": source.get("participants") or [],
                "type": event_type,
                # Generated prose usually supplies one named location, not a
                # defensible historical front or migration path. Preserve it
                # as a point and let the author expand the geometry later.
                "geometry": {"type": "point", "coordinates": coordinates},
                "persistent": bool(source.get("persistent_consequence")),
                "source_event_id": source.get("id"),
                "canon_status": canon_status,
                "author_question": source.get("author_question"),
                "measured_evidence": source.get("measured_evidence") or [],
            }))
        eras.append(_normalise_era({
            "id": f"era_lore_{order + 1}",
            "title": source_era.get("era"),
            "year_label": ((source_era.get("events") or [{}])[0].get("year")
                           if source_era.get("events") else "Undated"),
            "summary": source_era.get("summary"),
            "order": order, "events": events,
        }, order))
    return eras


def _realm_growth(value: Any) -> Dict[str, Any]:
    """When the realms grew from their seats to their borders, read by year.

    The simulation drew each realm by flooding out from its seat, nearest
    ground first; the Chronicle spreads that order over these years."""
    value = value if isinstance(value, Mapping) else {}
    start, end = _year(value.get("start_year")), _year(value.get("end_year"))
    if start is not None and end is not None and end <= start:
        end = start + 1
    return {"enabled": bool(value.get("enabled")), "start_year": start, "end_year": end}


def _payload(world_dir: str, eras: list[dict], active_id: str | None,
             base_map_view: str, realm_growth: Any = None) -> Dict[str, Any]:
    eras.sort(key=lambda row: (row["order"], row["created_at"]))
    for order, era in enumerate(eras):
        era["order"] = order
    if not any(row["id"] == active_id for row in eras):
        active_id = eras[-1]["id"] if eras else None
    return {
        "schema_version": SCHEMA_VERSION,
        "active_era_id": active_id,
        "base_map_view": _text(base_map_view, 100) or "style_realms",
        "realm_growth": _realm_growth(realm_growth),
        "eras": eras,
        "event_types": [{"id": key, **value} for key, value in EVENT_TYPES.items()],
    }


def event_shape(event: Mapping[str, Any]) -> Dict[str, Any]:
    """A chronicle event in the shared geometry vocabulary."""
    return anno.tagged_shape(event)


def _normalise_all(rows: Any) -> tuple[list[Dict[str, Any]], int]:
    return anno.normalise_all(rows, _normalise_era, indexed=True)


# ---------------------------------------------------------------------------
# Branches: alternate histories beside the canon one
# ---------------------------------------------------------------------------
#
# The canon line is the file's own ``eras``, which every other reader (the
# search index, the Compendium) keeps reading; a branch is a copy of a line taken
# when the author asked "what if", and edited apart from it from then on.
# Copied events keep their ids, so two lines can be compared event by event.

CANON = "canon"
MAX_BRANCHES = 12


def _ordered(eras: list[dict]) -> list[dict]:
    eras.sort(key=lambda row: (row["order"], row["created_at"]))
    for order, era in enumerate(eras):
        era["order"] = order
    return eras


def _normalise_branch(value: Mapping[str, Any], order: int) -> tuple[Dict[str, Any], int]:
    eras, skipped = _normalise_all(value.get("eras"))
    return {
        "id": _text(value.get("id"), 100) or _id("branch"),
        "title": _presentation_text(value.get("title"), 120) or f"Branch {order + 1}",
        "note": _presentation_text(value.get("note"), 2000),
        "forked_from": _text(value.get("forked_from"), 100) or CANON,
        "fork_year": _year(value.get("fork_year")),
        "created_at": anno.timestamp(value.get("created_at")),
        "active_era_id": _text(value.get("active_era_id"), 100),
        "state_key": _text(value.get("state_key"), 64) or None,
        "eras": _ordered(eras[:MAX_ERAS]),
    }, skipped


def _lines(raw: Mapping[str, Any]) -> tuple[list[Dict[str, Any]], int]:
    """Every line of history in a saved chronicle, the canon one first."""
    canon, skipped = _normalise_all(raw.get("eras"))
    lines = [{"id": CANON, "title": "Canon", "note": "", "forked_from": None, "fork_year": None,
              "created_at": 0, "active_era_id": _text(raw.get("active_era_id"), 100),
              "eras": _ordered(canon[:MAX_ERAS]), "state_key": _text(raw.get("state_key"), 64) or None}]
    for order, value in enumerate(list(raw.get("branches") or [])[:MAX_BRANCHES]):
        if not isinstance(value, Mapping):
            skipped += 1
            continue
        branch, dropped = _normalise_branch(value, order)
        skipped += dropped
        if branch["id"] != CANON and all(row["id"] != branch["id"] for row in lines):
            lines.append(branch)
    return lines, skipped


def _summary(line: Mapping[str, Any]) -> Dict[str, Any]:
    return {**{key: line[key] for key in ("id", "title", "note", "forked_from", "fork_year", "created_at",
                                          "active_era_id", "state_key")},
            "era_count": len(line["eras"]),
            "event_count": sum(len(era["events"]) for era in line["eras"]),
            "eras": line["eras"]}


def chronicle_eras(world_dir: str, branch: str | None = None) -> tuple[str, list]:
    """The chosen line's id and its eras in order, as :func:`load_historical_map`
    reads them, without the map targets, undo and other furniture the
    Chronicle panel needs: what the manuscript's Checks read, three times a
    report, where the targets alone cost a third of a second on a Quick world."""
    raw = read_json(os.path.join(world_dir, HISTORY_FILE), {}) or {}
    lines, _skipped = _lines(raw)
    wanted = branch or _text(raw.get("active_branch_id"), 100) or CANON
    line = next((row for row in lines if row["id"] == wanted), lines[0])
    eras = _payload(world_dir, copy.deepcopy(line["eras"]), line["active_era_id"],
                    raw.get("base_map_view") or "style_realms")["eras"]
    return line["id"], eras


def _chosen_line(world_dir: str, branch: str | None):
    raw = read_json(os.path.join(world_dir, HISTORY_FILE), {}) or {}
    lines, skipped = _lines(raw)
    wanted = branch or _text(raw.get("active_branch_id"), 100) or CANON
    line = next((row for row in lines if row["id"] == wanted), lines[0])
    result = _payload(world_dir, copy.deepcopy(line["eras"]), line["active_era_id"],
                      raw.get("base_map_view") or "style_realms", raw.get("realm_growth"))
    return raw, lines, skipped, line, result


def historical_eras(world_dir: str, branch: str | None = None) -> list[Dict[str, Any]]:
    """The chosen line's eras, as :func:`load_historical_map` gives them,
    without the map's targets and undo record (a sixth of a second at Quick)
    for a reader that wants only the eras."""
    return _chosen_line(world_dir, branch)[4]["eras"]


def load_historical_map(world_dir: str, branch: str | None = None) -> Dict[str, Any]:
    """The chronicle as the author works on it: the chosen line's eras as
    ``eras`` (the active branch unless ``branch`` names one, "canon" for
    the canon line), and every line under ``branches``."""
    raw, lines, skipped, line, result = _chosen_line(world_dir, branch)
    result["branch_id"] = line["id"]
    result["state_key"] = line.get("state_key")
    result["branches"] = [_summary(row) for row in lines]
    result["skipped_records"] = skipped
    from .historical_state import map_targets, STATE_ACTIONS
    try:
        result["state_targets"] = map_targets(world_dir)
    except (OSError, ValueError, KeyError, TypeError):
        # The optional target picker must not hide a readable Chronicle when
        # its current world catalog is damaged. Dated-state readers continue
        # to report unavailable evidence instead of inferring past facts.
        result["state_targets"] = {}
        result["state_target_error"] = (
            "Saved map targets are unavailable. Check the world's place, "
            "route and lore data, then reload. Existing event details are preserved."
        )
    result["state_actions"] = [{"id": key, "label": label} for key, label in STATE_ACTIONS.items()]
    result["undo"] = undo_summary(world_dir)
    return result


def save_historical_map(world_dir: str, data: Mapping[str, Any]) -> Dict[str, Any]:
    """Write the chronicle back: ``data["eras"]`` is the line ``branch_id``
    names; every other line comes from ``data["branches"]`` as it stands."""
    branch_id = _text(data.get("branch_id"), 100) or CANON
    lines, skipped = _lines({"eras": [], "branches": [row for row in data.get("branches") or []
                                                      if isinstance(row, Mapping) and row.get("id") != CANON]})
    canon_row = next((row for row in data.get("branches") or []
                      if isinstance(row, Mapping) and row.get("id") == CANON), None)
    active_eras, dropped = _normalise_all(data.get("eras"))
    skipped += dropped
    active_eras = _ordered(active_eras[:MAX_ERAS])
    if branch_id == CANON or not any(row["id"] == branch_id for row in lines):
        branch_id = CANON
        canon_eras, canon_active = active_eras, _text(data.get("active_era_id"), 100)
    else:
        canon_eras, dropped = _normalise_all((canon_row or {}).get("eras"))
        skipped += dropped
        canon_eras = _ordered(canon_eras[:MAX_ERAS])
        canon_active = _text((canon_row or {}).get("active_era_id"), 100)
        for row in lines:
            if row["id"] == branch_id:
                row["eras"], row["active_era_id"] = active_eras, _text(data.get("active_era_id"), 100)
                row["state_key"] = _text(data.get("state_key"), 64) or None
    canon = _payload(world_dir, canon_eras, canon_active, data.get("base_map_view") or "style_realms",
                     data.get("realm_growth"))
    stored = {key: canon[key] for key in ("schema_version", "active_era_id", "base_map_view", "eras")}
    state_key = data.get("state_key") if branch_id == CANON else (canon_row or {}).get("state_key")
    if state_key:
        stored["state_key"] = _text(state_key, 64)
    if canon["realm_growth"]["enabled"] or canon["realm_growth"]["start_year"] is not None:
        stored["realm_growth"] = canon["realm_growth"]
    branches = [{key: row[key] for key in ("id", "title", "note", "forked_from", "fork_year", "created_at",
                                            "active_era_id", "eras", "state_key")}
                for row in lines if row["id"] != CANON]
    if branches or branch_id != CANON:
        stored["active_branch_id"] = branch_id
        stored["branches"] = branches
    atomic_write_json(os.path.join(world_dir, HISTORY_FILE), stored)
    result = load_historical_map(world_dir)
    result["skipped_records"] = skipped
    return result


def _branch_action(data: Dict[str, Any], action: str, command: Mapping[str, Any]) -> None:
    """Make, choose, rename, adopt or drop a line of history, in ``data``."""
    lines = {row["id"]: row for row in data["branches"]}
    # The line being edited, as it now stands.
    lines[data["branch_id"]]["eras"] = data["eras"]
    lines[data["branch_id"]]["active_era_id"] = data.get("active_era_id")
    lines[data["branch_id"]]["state_key"] = data.get("state_key")
    target = _text(command.get("branch_id"), 100)

    def switch(branch_id: str) -> None:
        data["branch_id"] = branch_id
        data["eras"] = lines[branch_id]["eras"]
        data["active_era_id"] = lines[branch_id]["active_era_id"]
        data["state_key"] = lines[branch_id].get("state_key")

    if action == "create_branch":
        if len(lines) > MAX_BRANCHES:
            raise ValueError(f"A chronicle keeps at most {MAX_BRANCHES} branches")
        source = lines[data["branch_id"]]
        branch = {"id": _id("branch"), "title": _presentation_text(command.get("title"), 120) or "What if",
                  "note": _presentation_text(command.get("note"), 2000), "forked_from": source["id"],
                  "fork_year": _year(command.get("fork_year")), "created_at": int(time.time()),
                  "active_era_id": source["active_era_id"], "eras": copy.deepcopy(source["eras"]),
                  "state_key": source.get("state_key")}
        data["branches"].append(branch)
        lines[branch["id"]] = branch
        switch(branch["id"])
        return
    if target not in lines:
        raise KeyError("Branch not found")
    if action == "activate_branch":
        switch(target)
    elif action == "update_branch":
        if target == CANON:
            raise ValueError("The canon line keeps its name")
        lines[target]["title"] = _presentation_text(command.get("title"), 120) or lines[target]["title"]
        lines[target]["note"] = _presentation_text(command.get("note"), 2000)
    elif action == "delete_branch":
        if target == CANON:
            raise ValueError("The canon line cannot be deleted")
        data["branches"] = [row for row in data["branches"] if row["id"] != target]
        if data["branch_id"] == target:
            switch(CANON)
    elif action == "adopt_branch":
        # The branch becomes the canon history, and what was canon is kept
        # as a branch, so nothing is lost by changing one's mind.
        if target == CANON:
            return
        branch, canon = lines[target], lines[CANON]
        branch["eras"], canon["eras"] = canon["eras"], branch["eras"]
        branch["active_era_id"], canon["active_era_id"] = canon["active_era_id"], branch["active_era_id"]
        branch["state_key"], canon["state_key"] = canon.get("state_key"), branch.get("state_key")
        branch["title"], branch["note"] = f"Before “{branch['title']}”", "The canon this branch replaced."
        switch(CANON)


def _find_era(data: Dict[str, Any], era_id: str) -> Dict[str, Any]:
    era = next((row for row in data["eras"] if row["id"] == era_id), None)
    if era is None:
        raise KeyError("Historical era not found")
    return era


def _fingerprint(document: Any) -> str:
    text = json.dumps(document, sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def _read_undo(world_dir: str) -> Dict[str, Any]:
    raw = read_json(os.path.join(world_dir, UNDO_FILE), {}) or {}
    stacks = {name: [row for row in raw.get(name) or []
                     if isinstance(row, Mapping) and "doc" in row]
              for name in ("undo", "redo")}
    return stacks


def _write_undo(world_dir: str, stacks: Mapping[str, Any]) -> None:
    atomic_write_json(os.path.join(world_dir, UNDO_FILE),
                      {"undo": list(stacks["undo"])[-UNDO_LIMIT:],
                       "redo": list(stacks["redo"])[-UNDO_LIMIT:]})


def _stored(world_dir: str) -> Any:
    return read_json(os.path.join(world_dir, HISTORY_FILE), None)


def _current(stacks: Mapping[str, Any], stored: Any) -> bool:
    """Whether the steps still describe the Chronicle on disk. A history run
    or a rebuild that rewrote it since leaves them describing another
    document, and putting one of those back would undo that work too."""
    top = (stacks["undo"] or stacks["redo"] or [None])[-1]
    return top is None or top.get("after") == _fingerprint(stored)


def undo_summary(world_dir: str) -> Dict[str, Any]:
    """What Undo and Redo would take back or put again, by label."""
    stacks = _read_undo(world_dir)
    if not _current(stacks, _stored(world_dir)):
        return {"undo": None, "redo": None}
    return {name: (stacks[name][-1].get("label") or "the last Chronicle edit") if stacks[name] else None
            for name in ("undo", "redo")}


def _quoted(text: Any) -> str:
    return f"“{_text(text, 120) or 'untitled'}”"


class ChronicleConflict(ValueError):
    """An edit made from a Chronicle that has changed since it was read."""


def _edit_label(data: Mapping[str, Any], action: str, command: Mapping[str, Any]) -> str:
    """The edit as Undo names it, from the Chronicle as it stood before it."""
    eras = {row["id"]: row for row in data.get("eras") or []}
    era = eras.get(_text(command.get("era_id"), 100)) or {}
    event_id = _text(command.get("event_id"), 100)
    event = next((row for row in era.get("events") or [] if row.get("id") == event_id), {})
    branches = {row["id"]: row for row in data.get("branches") or []}
    branch = branches.get(_text(command.get("branch_id"), 100)) or {}
    if action == "save_event":
        return f"the event {_quoted((command.get('event') or {}).get('title'))}"
    if action == "delete_event":
        return f"deleting the event {_quoted(event.get('title'))}"
    if action == "accept_proposal":
        return f"accepting {_quoted(event.get('title'))}"
    if action == "add_era":
        return f"adding the era {_quoted((command.get('era') or {}).get('title'))}"
    if action == "write_play":
        return f"writing the campaign {_quoted(command.get('name'))} into the Chronicle"
    if action == "update_era":
        return f"the era {_quoted(era.get('title'))}"
    if action == "order_events":
        return f"the order of the events in {_quoted(era.get('title'))}"
    if action == "delete_era":
        return f"deleting the era {_quoted(era.get('title'))}"
    if action == "initialize":
        return "starting the Chronicle from the lore"
    if action == "sync_lore":
        return "syncing the lore's events"
    if action == "set_realm_growth":
        return "the realm growth"
    if action == "create_branch":
        return f"making the branch {_quoted(command.get('title'))}"
    if action == "delete_branch":
        return f"deleting the branch {_quoted(branch.get('title'))}"
    if action == "adopt_branch":
        return f"making {_quoted(branch.get('title'))} canon"
    if action == "update_branch":
        return f"the branch {_quoted(branch.get('title'))}"
    return "the last Chronicle edit"


def _step(world_dir: str, action: str) -> Dict[str, Any]:
    """Put the Chronicle back as it was before the last edit, or forward."""
    stacks = _read_undo(world_dir)
    stored = _stored(world_dir)
    if not _current(stacks, stored):
        _write_undo(world_dir, {"undo": [], "redo": []})
        raise ValueError("The Chronicle has changed since (a history run or a rebuild), "
                         "so there is nothing left to undo.")
    source, target = ((stacks["undo"], stacks["redo"]) if action == "undo"
                      else (stacks["redo"], stacks["undo"]))
    if not source:
        raise ValueError("Nothing to undo" if action == "undo" else "Nothing to redo")
    entry = source.pop()
    document = entry.get("doc")
    target.append({"label": entry.get("label"), "doc": stored, "after": _fingerprint(document)})
    atomic_write_json(os.path.join(world_dir, HISTORY_FILE),
                      document if isinstance(document, Mapping) else {})
    _write_undo(world_dir, stacks)
    result = load_historical_map(world_dir)
    result["stepped"] = {"action": action, "label": entry.get("label")}
    return result


def update_historical_map(world_dir: str,
                          command: Mapping[str, Any]) -> Dict[str, Any]:
    action = str(command.get("action") or "update_era")
    if action in {"undo", "redo"}:
        return _step(world_dir, action)
    before = _stored(world_dir)
    data = load_historical_map(world_dir)
    label = _edit_label(data, action, command)
    result = _apply_command(world_dir, data, action, command)
    if action not in _UNRECORDED:
        after = _stored(world_dir)
        if after != before:
            stacks = _read_undo(world_dir)
            if not _current(stacks, before):
                stacks = {"undo": [], "redo": []}
            stacks["undo"].append({"label": label, "doc": before, "after": _fingerprint(after)})
            stacks["redo"] = []
            _write_undo(world_dir, stacks)
            result["undo"] = undo_summary(world_dir)
    return result


def _apply_command(world_dir: str, data: Dict[str, Any], action: str,
                   command: Mapping[str, Any]) -> Dict[str, Any]:
    if action in {"create_branch", "activate_branch", "update_branch", "delete_branch", "adopt_branch"}:
        _branch_action(data, action, command)
    elif action in {"initialize", "sync_lore"}:
        incoming = _lore_eras(world_dir)
        if action == "initialize" and not data["eras"]:
            data["eras"] = incoming
        else:
            by_title = {row["title"].lower(): row for row in data["eras"]}
            for source_era in incoming:
                target = by_title.get(source_era["title"].lower())
                if target is None:
                    source_era["order"] = len(data["eras"])
                    data["eras"].append(source_era)
                    continue
                source_ids = {row.get("source_event_id") for row in target["events"]}
                target["events"].extend(
                    row for row in source_era["events"]
                    if row.get("source_event_id") not in source_ids)
        data["active_era_id"] = data["eras"][-1]["id"] if data["eras"] else None
    elif action == "add_era":
        era = _normalise_era(command.get("era") or {}, len(data["eras"]))
        data["eras"].append(era)
        data["active_era_id"] = era["id"]
    elif action == "write_play":
        # A campaign's play (world/play_chronicle.py): its era made or
        # renamed, its new events added beside the ones already there.
        incoming = _normalise_era({**(command.get("era") or {}), "events": command.get("events") or []},
                                  len(data["eras"]))
        era = next((row for row in data["eras"] if row["id"] == incoming["id"]), None)
        if era is None:
            data["eras"].append(incoming)
        else:
            era.update({key: incoming[key] for key in ("title", "year_label", "start_year", "end_year", "summary")})
            era["events"] = (era["events"] + incoming["events"])[-MAX_EVENTS:]
            era["updated_at"] = int(time.time())
        data["active_era_id"] = incoming["id"]
    elif action == "activate_era":
        era = _find_era(data, _text(command.get("era_id"), 100))
        data["active_era_id"] = era["id"]
    elif action == "set_base_map":
        data["base_map_view"] = _text(command.get("base_map_view"), 100) or "style_realms"
    elif action == "set_realm_growth":
        data["realm_growth"] = _realm_growth(command.get("realm_growth"))
    elif action == "delete_era":
        era_id = _text(command.get("era_id"), 100)
        _find_era(data, era_id)
        data["eras"] = [row for row in data["eras"] if row["id"] != era_id]
        data["active_era_id"] = data["eras"][-1]["id"] if data["eras"] else None
    else:
        era = _find_era(data, _text(command.get("era_id") or data.get("active_era_id"), 100))
        if action == "update_era":
            merged = {**era, **copy.deepcopy(dict(command.get("updates") or {}))}
            era.update(_normalise_era(merged, era["order"]))
        elif action == "save_event":
            from .historical_state import freeze_routes, state_changes
            raw_event = command.get("event") or {}
            state_changes(raw_event.get('state_changes'), strict=True)
            day = raw_event.get('day_of_year')
            if day is not None and str(day).strip():
                from .calendar import build_calendar
                from .config import load_saved_config
                cfg, _ = load_saved_config(read_json(os.path.join(world_dir, 'world_config.json'), {}))
                if _event_day(day) is None or _event_day(day) > math.ceil(build_calendar(cfg)['year']['days']):
                    raise ValueError('Day of year must be a whole day within this world’s year')
            event = _normalise_event(freeze_routes(world_dir, _normalise_event(raw_event)))
            # An edited event keeps its place in the era (the author may have
            # put it there); a new one joins the end.
            at = next((index for index, row in enumerate(era["events"]) if row["id"] == event["id"]), None)
            if at is None:
                era["events"].append(event)
            else:
                era["events"][at] = event
        elif action == "order_events":
            # The era's events in the author's order: the same events, each
            # once. A list that no longer matches the era (an event added or
            # deleted elsewhere since) is refused rather than guessed at.
            order = [_text(item, 100) for item in command.get("order") or []]
            by_id = {row["id"]: row for row in era["events"]}
            if len(order) != len(by_id) or set(order) != set(by_id):
                raise ChronicleConflict("The era's events changed since this list was read; "
                                        "it has been read again.")
            era["events"] = [by_id[event_id] for event_id in order]
        elif action == "delete_event":
            event_id = _text(command.get("event_id"), 100)
            era["events"] = [row for row in era["events"] if row["id"] != event_id]
        elif action == "accept_proposal":
            event_id = _text(command.get("event_id"), 100)
            event = next((row for row in era["events"]
                          if row["id"] == event_id), None)
            if event is None:
                raise KeyError("Historical event not found")
            if event.get("canon_status") != "generated_proposal":
                raise ValueError("Only a pending proposal can be accepted")
            event["canon_status"] = "author_canon"
            title = str(event.get("title") or "")
            if title.lower().startswith("proposal:"):
                event["title"] = title.split(":", 1)[1].strip()
            disclaimer = (
                "Proposal awaiting author acceptance; this is not canon.")
            description = str(event.get("description") or "")
            if description.startswith(disclaimer):
                event["description"] = (
                    "Accepted by the author from a measured proposal."
                    + description[len(disclaimer):])
            event["updated_at"] = int(time.time())
        else:
            raise ValueError("Unknown historical map action")
        era["updated_at"] = int(time.time())
    return save_historical_map(world_dir, data)
