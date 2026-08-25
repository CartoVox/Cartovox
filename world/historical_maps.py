"""Authored human-history eras layered over a committed world map."""

from __future__ import annotations

import copy
import math
import os
import re
import time
import uuid
from typing import Any, Dict, Iterable, Mapping

from .lore_map import build_lore_overlay
from .manifest import atomic_write_json, read_json


HISTORY_FILE = "historical_map.json"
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
HEX_COLOUR = re.compile(r"^#[0-9a-fA-F]{6}$")


def _id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:12]}"


def _text(value: Any, limit: int) -> str:
    return str(value or "").strip()[:limit]


def _presentation_text(value: Any, limit: int) -> str:
    """Convert Obsidian links to readable labels for Chronicle surfaces."""
    text = str(value or "")
    text = re.sub(r"\[\[([^\]|]+)\|([^\]]+)\]\]", r"\2", text)
    text = re.sub(r"\[\[([^\]]+)\]\]", r"\1", text)
    return text.strip()[:limit]


def _point(value: Any) -> list[float] | None:
    if not isinstance(value, (list, tuple)) or len(value) < 2:
        return None
    try:
        lon, lat = float(value[0]), float(value[1])
    except (TypeError, ValueError):
        return None
    if not math.isfinite(lon) or not math.isfinite(lat):
        return None
    return [round(((lon + 180.0) % 360.0) - 180.0, 6),
            round(max(-90.0, min(90.0, lat)), 6)]


def _geometry(value: Mapping[str, Any] | None,
              event_type: str) -> Dict[str, Any]:
    value = value or {}
    expected = EVENT_TYPES[event_type]["geometry"]
    kind = str(value.get("type") or expected)
    if kind not in {"point", "line", "area"}:
        kind = expected
    raw = value.get("coordinates") or []
    points = []
    if kind == "point":
        point = _point(raw)
        points = point or []
    else:
        for item in raw if isinstance(raw, (list, tuple)) else []:
            point = _point(item)
            if point:
                points.append(point)
            if len(points) >= 500:
                break
        minimum = 2 if kind == "line" else 3
        if len(points) < minimum:
            points = []
    return {"type": kind, "coordinates": points}


def _normalise_event(value: Mapping[str, Any]) -> Dict[str, Any]:
    event_type = str(value.get("type") or "other")
    if event_type not in EVENT_TYPES:
        event_type = "other"
    colour = str(value.get("colour") or EVENT_TYPES[event_type]["colour"])
    if not HEX_COLOUR.fullmatch(colour):
        colour = EVENT_TYPES[event_type]["colour"]
    participants = []
    for participant in value.get("participants") or []:
        clean = _presentation_text(participant, 100)
        if clean and clean not in participants:
            participants.append(clean)
    return {
        "id": _text(value.get("id"), 100) or _id("event"),
        "type": event_type,
        "title": _presentation_text(value.get("title") or value.get("event"), 180) or "Untitled event",
        "description": _presentation_text(value.get("description"), 3000),
        "participants": participants[:40],
        "geometry": _geometry(value.get("geometry"), event_type),
        "colour": colour.lower(),
        "persistent": bool(value.get("persistent", False)),
        "source_event_id": _text(value.get("source_event_id"), 120) or None,
        "canon_status": _text(value.get("canon_status"), 60) or "author_canon",
        "updated_at": int(value.get("updated_at") or time.time()),
    }


def _normalise_era(value: Mapping[str, Any], order: int) -> Dict[str, Any]:
    events = []
    for row in value.get("events") or []:
        if isinstance(row, Mapping):
            events.append(_normalise_event(row))
    return {
        "id": _text(value.get("id"), 100) or _id("era"),
        "title": _presentation_text(value.get("title") or value.get("era"), 160) or f"Era {order + 1}",
        "year_label": _presentation_text(value.get("year_label") or value.get("year"), 100) or "Undated",
        "summary": _presentation_text(value.get("summary"), 3000),
        "order": max(0, int(value.get("order", order))),
        "events": events[:400],
        "created_at": int(value.get("created_at") or time.time()),
        "updated_at": int(value.get("updated_at") or time.time()),
    }


def _event_type(text: str) -> str:
    text = text.lower()
    for event_type, words in (
        ("war", ("war", "battle", "siege", "conquest", "invasion")),
        ("migration", ("migrat", "diaspora", "refuge", "exodus")),
        ("border", ("border", "frontier", "annex", "realm", "empire")),
        ("settlement", ("founded", "settle", "city", "hearth", "abandon")),
        ("route", ("route", "road", "voyage", "expedition", "trade")),
        ("disaster", ("eruption", "flood", "plague", "quake", "disaster")),
    ):
        if any(word in text for word in words):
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
            events.append(_normalise_event({
                "id": f"history_{source.get('id') or _id('source')}",
                "title": text,
                "description": " ".join(part for part in (
                    source.get("cause"), source.get("result"),
                    source.get("persistent_consequence")) if part),
                "participants": source.get("participants") or [],
                "type": event_type,
                # Generated prose usually supplies one named location, not a
                # defensible historical front or migration path. Preserve it
                # as a point and let the author expand the geometry later.
                "geometry": {"type": "point", "coordinates": coordinates},
                "persistent": bool(source.get("persistent_consequence")),
                "source_event_id": source.get("id"),
                "canon_status": source.get("canon_status") or "generated_suggestion",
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


def _payload(world_dir: str, eras: list[dict], active_id: str | None,
             base_map_view: str) -> Dict[str, Any]:
    eras.sort(key=lambda row: (row["order"], row["created_at"]))
    for order, era in enumerate(eras):
        era["order"] = order
    if not any(row["id"] == active_id for row in eras):
        active_id = eras[-1]["id"] if eras else None
    return {
        "schema_version": SCHEMA_VERSION,
        "active_era_id": active_id,
        "base_map_view": _text(base_map_view, 100) or "style_realms",
        "eras": eras,
        "event_types": [{"id": key, **value} for key, value in EVENT_TYPES.items()],
    }


def _normalise_all(rows: Any) -> tuple[list[Dict[str, Any]], int]:
    """Normalise every era it can, and count the ones it could not.

    A single bad `order` value used to raise out of the comprehension and
    take the entire chronicle with it — every other era included.
    """
    eras: list[Dict[str, Any]] = []
    skipped = 0
    for index, row in enumerate(rows or []):
        if not isinstance(row, Mapping):
            skipped += 1
            continue
        try:
            eras.append(_normalise_era(row, index))
        except (TypeError, ValueError):
            skipped += 1
    return eras, skipped


def load_historical_map(world_dir: str) -> Dict[str, Any]:
    raw = read_json(os.path.join(world_dir, HISTORY_FILE), {}) or {}
    eras, skipped = _normalise_all(raw.get("eras"))
    result = _payload(world_dir, eras, _text(raw.get("active_era_id"), 100),
                      raw.get("base_map_view") or "style_realms")
    result["skipped_records"] = skipped
    return result


def save_historical_map(world_dir: str, data: Mapping[str, Any]) -> Dict[str, Any]:
    eras, skipped = _normalise_all(data.get("eras"))
    eras = eras[:120]
    result = _payload(world_dir, eras, _text(data.get("active_era_id"), 100),
                      data.get("base_map_view") or "style_realms")
    stored = {key: result[key] for key in
              ("schema_version", "active_era_id", "base_map_view", "eras")}
    atomic_write_json(os.path.join(world_dir, HISTORY_FILE), stored)
    result["skipped_records"] = skipped
    return result


def _find_era(data: Dict[str, Any], era_id: str) -> Dict[str, Any]:
    era = next((row for row in data["eras"] if row["id"] == era_id), None)
    if era is None:
        raise KeyError("Historical era not found")
    return era


def update_historical_map(world_dir: str,
                          command: Mapping[str, Any]) -> Dict[str, Any]:
    data = load_historical_map(world_dir)
    action = str(command.get("action") or "update_era")
    if action in {"initialize", "sync_lore"}:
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
    elif action == "activate_era":
        era = _find_era(data, _text(command.get("era_id"), 100))
        data["active_era_id"] = era["id"]
    elif action == "set_base_map":
        data["base_map_view"] = _text(command.get("base_map_view"), 100) or "style_realms"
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
            event = _normalise_event(command.get("event") or {})
            era["events"] = [row for row in era["events"] if row["id"] != event["id"]]
            era["events"].append(event)
        elif action == "delete_event":
            event_id = _text(command.get("event_id"), 100)
            era["events"] = [row for row in era["events"] if row["id"] != event_id]
        else:
            raise ValueError("Unknown historical map action")
        era["updated_at"] = int(time.time())
    return save_historical_map(world_dir, data)
