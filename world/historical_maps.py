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

from . import annotations as anno, history_years
from .lore_map import build_lore_overlay
from .manifest import atomic_write_json, read_json
from .ui_text import Text


HISTORY_FILE = "historical_map.json"
# The author's recent Chronicle edits, each with the document it replaced, so
# Undo can put an era or an event back. A convenience beside the Chronicle,
# not part of the world: it is not copied into revisions.
UNDO_FILE = "historical_map.undo.json"
UNDO_LIMIT = 20
# Choices of what to read, not edits: they are never undone.
_UNRECORDED = frozenset({"activate_era", "set_base_map", "activate_branch"})
SCHEMA_VERSION = 1
#: What the author did with the history drafted from the lore.
LORE_DRAFT_STATES = ("kept", "set_aside")
#: Edits that come from somewhere other than the Chronicle panel, so they
#: never take up a drafted history the author has not seen.
_ELSEWHERE = frozenset({"write_play", "write_events"})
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


def _dated(record: Dict[str, Any], value: Mapping[str, Any], fields: tuple) -> Dict[str, Any]:
    """``record`` with the marks of the history years in its sentences
    (world/history_years.py), when what was sent has any."""
    marks = history_years.clean(value.get(history_years.KEY), fields)
    if marks:
        record[history_years.KEY] = marks
    return record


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
        output.append(_dated({
            "label": label or "Evidence",
            "value": measured,
            "source": _text(row.get("source"), 180),
        }, row, history_years.CAUSE_FIELDS))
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
    event = {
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
        # Earlier events of this line that led to this one (a run's causes,
        # world/living_history.py): ids, read by the event's connections.
        "led_from": anno.unique_strings(value.get("led_from"), limit=12, width=100, clean=_text),
        "updated_at": anno.timestamp(value.get("updated_at")),
    }
    # Keep an author's or a campaign's visibility mark on the saved event.
    # They are optional so older events and payloads keep their shape.
    for key in ("hidden", "gm_only"):
        if value.get(key) is True:
            event[key] = True
    if value.get("player_visible") is False:
        event["player_visible"] = False
    if str(value.get("visibility") or "").strip().lower() in ("hidden", "gm", "gm_only", "private"):
        event["hidden"] = True
    return _dated(event, value, history_years.EVENT_FIELDS)


def _normalise_era(value: Mapping[str, Any], order: int) -> Dict[str, Any]:
    # A joined legacy era can already contain more than the limit for new
    # events. Saving an edit must keep every existing event in that era.
    rows = value.get("events") or []
    events = anno.normalise_children(rows, _normalise_event, len(rows))
    era = {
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
    for key in ("hidden", "gm_only"):
        if value.get(key) is True:
            era[key] = True
    if value.get("player_visible") is False:
        era["player_visible"] = False
    return _dated(era, value, history_years.ERA_FIELDS)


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


#: How much of the lore the drafted history tells beyond its timeline: the
#: leading realms' foundings, the borders between them, the faith questions
#: and the places of power. Enough to read as a history; few enough to read.
SEED_REALMS = 12
SEED_BORDERS = 10
SEED_PLACES = 6
_PROPOSAL_NOTE = "Proposal awaiting author acceptance; this is not canon."


def _proposal(source_id: str, title: str, description: str, participants: list,
              event_type: str, coordinates: list, question: str,
              evidence: list | None = None) -> Dict[str, Any]:
    """A drafted event the lore's records support but do not date: a
    proposal, worded and marked as the lore's own proposals are, so
    Accept turns it into canon the same way."""
    return _normalise_event({
        "id": f"history_{source_id}",
        "title": f"Proposal: {title}",
        "description": f"{_PROPOSAL_NOTE} {description}",
        "participants": [name for name in participants if name],
        "type": event_type,
        "geometry": {"type": "point", "coordinates": coordinates},
        "source_event_id": source_id,
        "canon_status": "generated_proposal",
        "author_question": question,
        "measured_evidence": evidence or [],
    })


def _founding_events(realms: list[dict], told: set[str], features: list[dict],
                     lore: Mapping[str, Any]) -> list[dict]:
    """Each leading realm's seat, proposed as its founding."""
    events = []
    for realm in realms[:SEED_REALMS]:
        name, capital = str(realm.get("name") or ""), str(realm.get("capital") or "")
        if not capital or capital.lower() in told:
            continue
        government = str(realm.get("government_type") or "").strip().lower()
        culture = str(realm.get("culture_name") or "").strip()
        kind = (f", a {government}" if government else "") + (f" of the {culture}" if culture else "")
        pressures = realm.get("pressures") or {}
        evidence = []
        if pressures.get("settlement_pattern"):
            evidence.append({"label": "Settlement pattern", "value": str(pressures["settlement_pattern"]),
                             "source": "realm.pressures.settlement_pattern"})
        if isinstance(realm.get("territory_share_pct"), (int, float)):
            evidence.append({"label": "Share of the land", "value": f"{realm['territory_share_pct']:g}%",
                             "source": "realm.territory_share_pct"})
        events.append(_proposal(
            f"seed_founding_{realm.get('id') or name}",
            f"{capital} is founded as the seat of {name}",
            f"The map records {capital} as the seat of {name}{kind}. "
            "When it was founded, and by whom, is the author's to decide.",
            [name, capital], "settlement",
            _find_location({"location": capital}, features, lore),
            f"When was {capital} founded, and who founded it?", evidence))
    return events


def _border_events(realms: list[dict]) -> list[dict]:
    """The land borders between the leading realms, each asked about once."""
    by_id = {realm.get("id"): realm for realm in realms}
    seen, events = set(), []
    for realm in realms:
        for row in realm.get("border_evidence") or []:
            other = by_id.get(row.get("realm_id"))
            pair = tuple(sorted((str(realm.get("id")), str(row.get("realm_id")))))
            if other is None or pair in seen or len(events) >= SEED_BORDERS:
                continue
            seen.add(pair)
            sample = row.get("sample") or {}
            coordinates = ([sample["lon"], sample["lat"]]
                           if isinstance(sample.get("lat"), (int, float))
                           and isinstance(sample.get("lon"), (int, float)) else [])
            left, right = str(realm.get("name") or ""), str(other.get("name") or "")
            events.append(_proposal(
                f"seed_border_{pair[0]}_{pair[1]}",
                f"{left} and {right} contest the land along their border",
                "Their territories meet on the map. Whether the line was agreed, "
                "fought over or never drawn at all is open.",
                [left, right], "border", coordinates,
                f"Is the border between {left} and {right} settled by treaty, by war, or not at all?",
                [{"label": "Mapped land border", "value": "The two realms' territories share an edge",
                  "source": "realm.border_evidence"}]))
    return events


def _faith_events(lore: Mapping[str, Any], told: set[str], features: list[dict]) -> list[dict]:
    """The lore's faith questions, each as the proposal of a faith."""
    events = []
    for index, faith in enumerate(lore.get("religions") or []):
        if not isinstance(faith, Mapping) or not faith.get("author_question"):
            continue
        site = str(faith.get("sacred_site") or "")
        realm = str(faith.get("name") or "").removeprefix("Faith question for ").strip()
        title = (f"A faith gathers around {site}" if site
                 else f"{realm} keeps a public faith" if realm else "A public faith takes shape")
        if title.lower() in told:
            continue
        events.append(_proposal(
            f"seed_faith_{faith.get('id') or index + 1}", title,
            str(faith.get("focus_suggestion") or "What it believes is open."),
            [realm, site], "other",
            _find_location({"location": site or realm}, features, lore),
            str(faith["author_question"]),
            [row for row in faith.get("measured_basis") or [] if isinstance(row, Mapping)][:3]))
    return events


def _place_events(lore: Mapping[str, Any], told: set[str], features: list[dict]) -> list[dict]:
    """Places of power the timeline does not already tell, each proposed as
    the moment it first marked the land."""
    events = []
    for index, place in enumerate(lore.get("places_of_power") or []):
        if not isinstance(place, Mapping) or len(events) >= SEED_PLACES:
            continue
        name = str(place.get("name") or "")
        if not name or name.lower() in told or place.get("magical") is False:
            continue
        condition = str((place.get("system") or {}).get("physical_consequence")
                        or place.get("supernatural_phenomenon") or "")
        events.append(_proposal(
            f"seed_place_{place.get('id') or index + 1}",
            f"{name} first marks the land",
            (f"Its mapped condition: {condition}. " if condition else "")
            + "When it began, and what people made of it, is open.",
            # A blight or an eruption is a disaster; an old forest is not a
            # settlement because its condition mentions a hearth.
            [name], "disaster" if _event_type(condition) == "disaster" else "other",
            _find_location({"location": name}, features, lore),
            f"When did {name} first appear, and how did the people nearest it answer?"))
    return events


def _seed_eras(world_dir: str) -> list[dict]:
    """The history a built world's lore already tells, as Chronicle eras.

    The lore's own timeline first, word for word; then, filed into its
    eras, what its records support but no era says yet: the leading
    realms' foundings and the places of power under the hearths, the
    borders between the realms and their faith questions in the present.
    Every addition is a proposal for the author to accept, revise or
    delete; nothing is dated that the world does not date.
    """
    lore = read_json(os.path.join(world_dir, "world_lore.json"), {}) or {}
    if not lore.get("timeline"):
        return []
    try:
        features = build_lore_overlay(world_dir).get("features") or []
    except (OSError, ValueError, KeyError, TypeError):
        # A world without its saved summary still has its lore; its events
        # are kept unplaced rather than lost.
        features = []
    eras = _lore_eras(lore, features)
    # The places the lore's own proposals already tell, so a founding is
    # not proposed twice.
    told = {str(source.get("location") or "").strip().lower()
            for era in lore.get("timeline") or [] for source in era.get("events") or []
            if str(source.get("id") or "").startswith("proposal_")}
    told.discard("")
    # Every place the timeline already speaks of, so a place of power the
    # present era describes is not proposed again.
    spoken = told | {str(source.get("location") or "").strip().lower()
                     for era in lore.get("timeline") or [] for source in era.get("events") or []}
    realms = [realm for realm in lore.get("realms") or []
              if isinstance(realm, Mapping) and realm.get("name")]
    leading = [realm for realm in realms if realm.get("presentation_tier") != "secondary"] or realms
    early = [*_founding_events(leading, told, features, lore), *_place_events(lore, spoken, features)]
    present = [*_border_events(leading[:SEED_REALMS]), *_faith_events(lore, told, features)]
    hearths = eras[1] if len(eras) > 1 else eras[0]
    hearths["events"].extend(early[:max(0, MAX_EVENTS - len(hearths["events"]))])
    eras[-1]["events"].extend(present[:max(0, MAX_EVENTS - len(eras[-1]["events"]))])
    return eras


def _lore_eras(lore: Mapping[str, Any], features: list[dict]) -> list[dict]:
    """The lore's timeline as Chronicle eras, its events placed where the
    lore names them."""
    eras = []
    seen_ids = set()
    for order, source_era in enumerate(lore.get("timeline") or []):
        events = []
        for index, source in enumerate(source_era.get("events") or []):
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
            # Some old overrides gave each era its own "author_event_1", or
            # supplied no id. Draft reads and the first edit must agree on ids.
            source_id = str(source.get("id") or f"legacy_{order}_{index}")
            event_id = f"history_{source_id}"
            if event_id in seen_ids:
                event_id = f"history_legacy_{order}_{index}_{_fingerprint(source_id)}"
            seen_ids.add(event_id)
            label = source.get("year")
            if label is not None and str(label) != str(_year(label)):
                description_parts.append(str(label))
            if source.get("location"):
                description_parts.append(str(source["location"]))
            if len(text) > 180:
                description_parts.insert(0, text)
            events.append(_normalise_event({
                "id": event_id,
                "year": _year(label),
                "title": text,
                "description": " ".join(description_parts),
                "participants": source.get("participants") or [],
                "type": event_type,
                # Generated prose usually supplies one named location, not a
                # defensible historical front or migration path. Preserve it
                # as a point and let the author expand the geometry later.
                "geometry": {"type": "point", "coordinates": coordinates},
                "persistent": bool(source.get("persistent_consequence")),
                "source_event_id": source_id,
                "canon_status": canon_status,
                "author_question": source.get("author_question"),
                "measured_evidence": source.get("measured_evidence") or [],
            }))
        first_year = (source_era.get("events") or [{}])[0].get("year")
        label = str(first_year) if first_year is not None else "Undated"
        # "Proposal · early settlement" dates the era as "Early settlement":
        # the events say they are proposals; the era's age need not.
        if label.lower().startswith("proposal ·"):
            label = label.split("·", 1)[1].strip().capitalize() or "Undated"
        eras.append(_normalise_era({
            "id": f"era_lore_{order + 1}",
            "title": source_era.get("era"),
            "year_label": label,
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
        "eras": _ordered(eras),
    }, skipped


def _lines(raw: Mapping[str, Any]) -> tuple[list[Dict[str, Any]], int]:
    """Every line of history in a saved chronicle, the canon one first."""
    canon, skipped = _normalise_all(raw.get("eras"))
    lines = [{"id": CANON, "title": "Canon", "note": "", "forked_from": None, "fork_year": None,
              "created_at": 0, "active_era_id": _text(raw.get("active_era_id"), 100),
              "eras": _ordered(canon), "state_key": _text(raw.get("state_key"), 64) or None}]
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
    _, _, _, line, result = _chosen_line(world_dir, branch)
    return line["id"], result["eras"]


def _join_legacy_timeline(world_dir: str, raw: Mapping[str, Any], canon: dict) -> None:
    """Read both halves of a pre-shared History. Persist only on a normal edit.

    The canon line owns existing ids, including renamed eras and mapped events.
    Branches remain the snapshots their author forked. The marker saved with
    the first edit prevents deleted lore records from returning on the next read.
    """
    if raw.get("lore_timeline_joined") or _never_started(raw):
        return
    lore = read_json(os.path.join(world_dir, "world_lore.json"), {}) or {}
    if not isinstance(lore, Mapping):
        return
    timeline = []
    for era in lore.get("timeline") or []:
        if not isinstance(era, Mapping):
            continue
        events = [e for e in era.get("events") or [] if isinstance(e, Mapping)]
        if raw.get("lore_draft") in LORE_DRAFT_STATES:
            # Keep the author's earlier choice about the generated draft.
            # Overrides can also replace an era's entire list of events.
            fields = era.get("field_status") or {}
            if fields.get("events") != "author":
                events = [e for e in events if e.get("canon_status") == "author_canon"]
        timeline.append({**era, "events": events})
    # Legacy text entries had a place name, never drawn geometry. This read
    # also serves calendar and vault export, so it must not build maps.
    incoming = _lore_eras({**lore, "timeline": timeline}, [])
    if raw.get("lore_draft") in LORE_DRAFT_STATES:
        incoming = [row for row, era in zip(incoming, timeline)
                    if row["events"] or "author" in (era.get("field_status") or {}).values()]
    _merge_lore_eras(canon["eras"], incoming)


def _merge_lore_eras(eras: list[dict], incoming: list[dict]) -> None:
    # Ids survive a Chronicle rename. Before eras had shared ids, the saved
    # title was the common key. Match each era only once (titles can repeat).
    unmatched = list(eras)
    source_ids = {source["id"] for source in incoming}
    for source in incoming:
        target = next((era for era in unmatched if era["id"] == source["id"]), None)
        if target is None:
            target = next((era for era in unmatched if era["id"] not in source_ids
                           and era["title"].casefold() == source["title"].casefold()), None)
        if target is None:
            source["order"] = len(eras)
            eras.append(source)
            continue
        unmatched.remove(target)
        if not target["summary"]:
            target["summary"] = source["summary"]
        existing = {key for event in target["events"] for key in (event["id"], event["source_event_id"]) if key}
        target["events"].extend(event for event in source["events"]
                                if event["id"] not in existing and event["source_event_id"] not in existing)


def _chosen_line(world_dir: str, branch: str | None):
    raw = read_json(os.path.join(world_dir, HISTORY_FILE), {}) or {}
    lines, skipped = _lines(raw)
    _join_legacy_timeline(world_dir, raw, lines[0])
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


def _never_started(raw: Mapping[str, Any]) -> bool:
    """A Chronicle nobody has kept, set aside or written in yet."""
    return not (raw.get("lore_draft") or raw.get("eras") or raw.get("branches"))


def _draft_history(world_dir: str, raw: Mapping[str, Any], lines: list[dict],
                   result: Dict[str, Any]) -> None:
    """Show a never-started Chronicle the history its world's lore tells.

    Nothing is written: the drafted eras stand in the canon line of what
    is read, marked ``draft``, until the author keeps them, sets them
    aside, or edits them (which keeps them, see update_historical_map).
    """
    eras = _seed_eras(world_dir)
    if not eras:
        return
    lines[0]["eras"] = _ordered(copy.deepcopy(eras))
    # It opens on the era that tells the most.
    busiest = max(eras, key=lambda era: len(era["events"]))
    result.update(_payload(world_dir, eras, busiest["id"],
                           raw.get("base_map_view") or "style_realms", raw.get("realm_growth")))
    events = [event for era in eras for event in era["events"]]
    result["draft"] = {
        "source": "lore",
        "eras": len(eras),
        "events": len(events),
        "proposals": sum(event["canon_status"] == "generated_proposal" for event in events),
    }


def load_historical_map(world_dir: str, branch: str | None = None, *,
                        draft: bool = False) -> Dict[str, Any]:
    """The chronicle as the author works on it: the chosen line's eras as
    ``eras`` (the active branch unless ``branch`` names one, "canon" for
    the canon line), and every line under ``branches``.

    With ``draft``, a Chronicle nobody has started reads as the history
    its lore tells, marked ``draft`` (the Chronicle panel and its edits
    ask for it; every other reader keeps reading only what is saved)."""
    raw, lines, skipped, line, result = _chosen_line(world_dir, branch)
    if draft and line["id"] == CANON and _never_started(raw):
        _draft_history(world_dir, raw, lines, result)
    if draft and not result["eras"] and not result.get("draft"):
        # Whether an empty Chronicle can still begin from the lore's history.
        lore = read_json(os.path.join(world_dir, "world_lore.json"), {})
        result["lore_history"] = bool(isinstance(lore, Mapping) and lore.get("timeline"))
    result["lore_draft"] = _text(raw.get("lore_draft"), 20) or None
    result["branch_id"] = line["id"]
    result["state_key"] = line.get("state_key")
    result["branches"] = [_summary(row) for row in lines]
    result["skipped_records"] = skipped
    from .historical_state import map_targets, STATE_ACTIONS
    try:
        # Consequences use the active saved line, even when reading an alternate.
        # Legacy lore and an unfiled draft can add events to the displayed line.
        saved_line = None
        if raw.get("lore_timeline_joined") and not result.get("draft"):
            saved_line = next((row for row in lines if row["id"] == raw.get("active_branch_id")), lines[0])
        result["state_targets"] = map_targets(world_dir, saved_line=saved_line)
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
    active_eras = _ordered(active_eras)
    if branch_id == CANON or not any(row["id"] == branch_id for row in lines):
        branch_id = CANON
        canon_eras, canon_active = active_eras, _text(data.get("active_era_id"), 100)
    else:
        canon_eras, dropped = _normalise_all((canon_row or {}).get("eras"))
        skipped += dropped
        canon_eras = _ordered(canon_eras)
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
    # Whether the author kept the drafted history or set it aside: once
    # either, the draft is not offered again unasked.
    if os.path.isfile(os.path.join(world_dir, "world_lore.json")):
        stored["lore_timeline_joined"] = True
    if data.get("lore_draft") in LORE_DRAFT_STATES:
        stored["lore_draft"] = data["lore_draft"]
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
    # A published run's kept files go once no step names them.
    if os.path.isdir(os.path.join(world_dir, ".publication-journal", "images")):
        from .publication_journal import _prune_images
        from pathlib import Path
        _prune_images(Path(world_dir))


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
    if (stacks["undo"] or stacks["redo"]) and not _current(stacks, _stored(world_dir)):
        return {"undo": None, "redo": None}
    summary: Dict[str, Any] = {
        name: (stacks[name][-1].get("label") or "the last Chronicle edit") if stacks[name] else None
        for name in ("undo", "redo")}
    dated = {name: stacks[name][-1][history_years.KEY]["label"] for name in ("undo", "redo")
             if stacks[name] and (stacks[name][-1].get(history_years.KEY) or {}).get("label")}
    return {**summary, history_years.KEY: dated} if dated else summary


def _quoted(text: Any, marks: Any = None) -> str:
    return f"“{history_years.join(_text(text, 120), marks) or 'untitled'}”"


def _named(row: Mapping[str, Any]) -> str:
    """A record's quoted title, the history years in it marked."""
    return _quoted(row.get("title"), (row.get(history_years.KEY) or {}).get("title"))


_YEARS_TITLE = re.compile(r"Years (-?\d+)–(-?\d+)(?=: |”)")


def _named_era(row: Mapping[str, Any]) -> str:
    """Living History's eras name their years ("Years 0–99: ...")."""
    return _YEARS_TITLE.sub(lambda m: f"Years {history_years.year(m[1])}–{history_years.year(m[2])}",
                            _quoted(row.get("title")), count=1)


class ChronicleConflict(ValueError):
    """An edit made from a Chronicle that has changed since it was read."""


def _edit_label(data: Mapping[str, Any], action: str, command: Mapping[str, Any]) -> str:
    """The edit as Undo names it, from the Chronicle as it stood before it,
    with the history years in it marked (world/history_years.py)."""
    eras = {row["id"]: row for row in data.get("eras") or []}
    era = eras.get(_text(command.get("era_id"), 100)) or {}
    event_id = _text(command.get("event_id"), 100)
    event = next((row for row in era.get("events") or [] if row.get("id") == event_id), {})
    branches = {row["id"]: row for row in data.get("branches") or []}
    branch = branches.get(_text(command.get("branch_id"), 100)) or {}
    if action == "save_event":
        sent = command.get("event") or {}
        old = next((row for row in era.get("events") or [] if row.get("id") == sent.get("id")), {})
        return f"the event {_named(history_years.carry({'title': _text(sent.get('title'), 180)}, old, ('title',)))}"
    if action == "delete_event":
        return f"deleting the event {_named(event)}"
    if action == "accept_proposal":
        return f"accepting {_named(event)}"
    if action == "add_era":
        return f"adding the era {_named_era(command.get('era') or {})}"
    if action == "write_play":
        return f"writing the campaign {_quoted(command.get('name'))} into the Chronicle"
    if action == "write_events":
        return f"writing {_quoted((command.get('era') or {}).get('title'))} into the Chronicle"
    if action == "update_era":
        return f"the era {_named_era(era)}"
    if action == "order_events":
        return f"the order of the events in {_named_era(era)}"
    if action == "delete_era":
        return f"deleting the era {_named_era(era)}"
    if action == "initialize":
        return "keeping the history drafted from the lore"
    if action == "set_aside_draft":
        return "setting the drafted history aside"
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
    document = entry.get("doc") or {}
    named = {key: entry[key] for key in ("label", history_years.KEY) if key in entry}
    target.append({**named, "doc": stored, "after": _fingerprint(document)})
    atomic_write_json(os.path.join(world_dir, HISTORY_FILE), document)
    _write_undo(world_dir, stacks)
    result = load_historical_map(world_dir, draft=True)   # undone to a draft, it reads as one
    result["stepped"] = {"action": action, "label": None, **named}
    return result


def update_historical_map(world_dir: str,
                          command: Mapping[str, Any]) -> Dict[str, Any]:
    action = str(command.get("action") or "update_era")
    if action in {"undo", "redo"}:
        # A published run (world/publication_journal.py) is undone with its
        # feature files, as one step.
        from .publication_journal import linked, step
        if linked(world_dir, action):
            return step(world_dir, action)
        return _step(world_dir, action)
    before = _stored(world_dir)
    # Keeping or setting aside the drafted history acts on it; so does an
    # edit the Chronicle panel sends while it shows the draft (``draft`` in
    # the command), which keeps it, as the panel says. Choices of what to
    # read and edits from elsewhere leave a draft a draft.
    drafted = (action in {"initialize", "set_aside_draft"}
               or (bool(command.get("draft")) and action not in _UNRECORDED and action not in _ELSEWHERE))
    data = load_historical_map(world_dir, draft=drafted)
    label = _edit_label(data, action, command)
    if action == "set_aside_draft":
        if not data.get("draft"):
            raise ValueError("There is no drafted history to set aside")
        data["eras"], data["active_era_id"] = [], None
        data["lore_draft"] = "set_aside"
    elif data.get("draft") or action == "initialize":
        data["lore_draft"] = "kept"
    result = _apply_command(world_dir, data, action, command)
    if command.get("draft") and not result["eras"]:
        # A choice of what to read, made on a drafted history, leaves the
        # panel showing the draft.
        result.update(load_historical_map(world_dir, draft=True))
    if action not in _UNRECORDED:
        after = _stored(world_dir)
        if after != before:
            stacks = _read_undo(world_dir)
            if not _current(stacks, before):
                stacks = {"undo": [], "redo": []}
            stacks["undo"].append(history_years.settle(
                {"label": label, "doc": before, "after": _fingerprint(after)}, ("label",)))
            stacks["redo"] = []
            _write_undo(world_dir, stacks)
            result["undo"] = undo_summary(world_dir)
    return result


def _apply_command(world_dir: str, data: Dict[str, Any], action: str,
                   command: Mapping[str, Any]) -> Dict[str, Any]:
    if action in {"create_branch", "activate_branch", "update_branch", "delete_branch", "adopt_branch"}:
        _branch_action(data, action, command)
    elif action == "set_aside_draft":
        pass  # update_historical_map emptied it; it is saved below.
    elif action in {"initialize", "sync_lore"}:
        incoming = _seed_eras(world_dir)
        if action == "initialize" and not data["eras"]:
            data["eras"] = incoming
        else:
            _merge_lore_eras(data["eras"], incoming)
        data["active_era_id"] = data["eras"][-1]["id"] if data["eras"] else None
    elif action == "add_era":
        if len(data["eras"]) >= MAX_ERAS:
            raise ValueError(Text("This history is full. Remove an era before adding another."))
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
    elif action == "write_events":
        # Dated events reckoned elsewhere (the contagion map,
        # world/contagion.py) as one era: made, or the events it lacks
        # added, so writing the same run again adds nothing.
        incoming = _normalise_era({**(command.get("era") or {}), "events": command.get("events") or []},
                                  len(data["eras"]))
        era = next((row for row in data["eras"] if row["id"] == incoming["id"]), None)
        if era is None:
            data["eras"].append(incoming)
        else:
            have = {row.get("source_event_id") or row["id"] for row in era["events"]}
            era["events"] = (era["events"] + [row for row in incoming["events"]
                                              if (row.get("source_event_id") or row["id"]) not in have])[-MAX_EVENTS:]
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
            saved = _normalise_era(merged, era["order"])
            # The years its story tells stay marked through the author's edit.
            history_years.carry(saved, era, history_years.ERA_FIELDS)
            era.pop(history_years.KEY, None)
            era.update(saved)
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
                if len(era["events"]) >= MAX_EVENTS:
                    raise ValueError(Text("This era is full. Add the event to another era."))
                era["events"].append(event)
            else:
                history_years.carry(event, era["events"][at], history_years.EVENT_FIELDS)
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
