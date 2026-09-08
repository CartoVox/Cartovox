"""Durable campaign profiles and spoiler-safe player presentation state.

Campaigns are author data, not simulation output. They point at stable world
features, saved routes and regional coordinates so regenerating cartography
does not erase what a table has discovered.
"""

from __future__ import annotations

import copy
import os
import time
from typing import Any, Dict, Mapping

from . import annotations as anno
from . import discovery
from .manifest import atomic_write_json, read_json


CAMPAIGN_FILE = "campaigns.json"
SCHEMA_VERSION = 1
DEFAULT_MAP_VIEWS = ["relief"]
DEFAULT_LORE_CATEGORIES = []
#: Geometry each campaign annotation contributes to the shared vocabulary.
TRACK_KIND = anno.LINE
REGION_KIND = anno.CIRCLE

#: Safety rails, not policy. Both lists were previously unbounded, which is
#: the one place a client loop could grow campaigns.json without limit. The
#: ceilings sit far above any hand-authored campaign.
MAX_TRACKS = 400
MAX_REGIONS = 400

_text = anno.text
_identifier = anno.identifier


def _new_campaign(name: str = "First campaign") -> Dict[str, Any]:
    now = int(time.time())
    return {
        "id": _identifier("campaign"),
        "name": _text(name, 80) or "First campaign",
        "player_title": "The known world",
        "player_summary": "What the party has learned so far.",
        "base_map_view": "relief",
        "visible_map_views": list(DEFAULT_MAP_VIEWS),
        "visible_lore_categories": list(DEFAULT_LORE_CATEGORIES),
        "revealed_feature_ids": [],
        "tracks": [],
        "regions": [],
        "snapshots": [],
        "created_at": now,
        "updated_at": now,
    }


def _normalise_campaign(value: Mapping[str, Any]) -> Dict[str, Any]:
    campaign = _new_campaign(value.get("name") or "Campaign")
    campaign["id"] = _text(value.get("id"), 80) or campaign["id"]
    for key, limit in (("name", 80), ("player_title", 120),
                       ("player_summary", 1200)):
        campaign[key] = _text(value.get(key), limit) or campaign[key]
    campaign["visible_map_views"] = anno.unique_strings(
        value["visible_map_views"]
        if "visible_map_views" in value else DEFAULT_MAP_VIEWS)
    campaign["visible_lore_categories"] = anno.unique_strings(
        value["visible_lore_categories"]
        if "visible_lore_categories" in value else DEFAULT_LORE_CATEGORIES)
    campaign["revealed_feature_ids"] = anno.unique_strings(
        value.get("revealed_feature_ids") or [])
    base = _text(value.get("base_map_view"), 120)
    campaign["base_map_view"] = (
        base if base in campaign["visible_map_views"]
        else campaign["visible_map_views"][0] if campaign["visible_map_views"]
        else "relief")
    campaign["tracks"] = anno.normalise_children(
        value.get("tracks"), _normalise_track, MAX_TRACKS)
    campaign["regions"] = anno.normalise_children(
        value.get("regions"), _normalise_region, MAX_REGIONS)
    # Campaigns saved before discovery snapshots existed simply have none.
    campaign["snapshots"], _dropped = discovery.prune(
        anno.normalise_children(value.get("snapshots"), discovery.normalise,
                                discovery.MAX_SNAPSHOTS + 1))
    campaign["created_at"] = int(value.get("created_at") or campaign["created_at"])
    campaign["updated_at"] = int(value.get("updated_at") or campaign["updated_at"])
    return campaign


WEATHER_VERDICTS = ("fair", "unsettled", "dangerous")
WEATHER_TIMELINE_LIMIT = 500  # 400 baseline days / 0.82 worst headwind, plus arrival
WEATHER_ENCOUNTER_LIMIT = 60
WEATHER_TIDE_LIMIT = 4
WEATHER_FLAG_LIMIT = 8


def _number(value: Any, low: float, high: float, default: float = 0.0) -> float:
    """A bounded number for a weather record; anything odd becomes the default."""
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    if number != number or number in (float("inf"), float("-inf")):
        return default
    return round(min(high, max(low, number)), 2)


def _texts(values: Any, limit: int, each: int) -> list[str]:
    if not isinstance(values, (list, tuple)):
        return []
    out = [_text(item, each) for item in values[:limit]]
    return [item for item in out if item]


def _normalise_weather(value: Any) -> Dict[str, Any] | None:
    """The weather a journey was planned by, kept compact enough to store.

    The Travel tab's day-by-day reading is copied here so the table can see
    what the party sailed into; it is a record of one plan, never re-read
    by the simulation.
    """
    if not isinstance(value, Mapping):
        return None
    timeline = []
    for row in (value.get("timeline") or [])[:WEATHER_TIMELINE_LIMIT]:
        if not isinstance(row, Mapping):
            continue
        timeline.append({
            "day": round(_number(row.get("day"), 0, 100000), 3),
            "date": _text(row.get("date"), 80),
            "at_sea": bool(row.get("at_sea", False)),
            "wind_ms": _number(row.get("wind_ms"), 0, 200),
            "wind_toward": _text(row.get("wind_toward"), 3),
            "temperature_c": _number(row.get("temperature_c"), -150, 150),
            "flags": _texts(row.get("flags"), WEATHER_FLAG_LIMIT, 60),
        })
    encounters = []
    for row in (value.get("encounters") or [])[:WEATHER_ENCOUNTER_LIMIT]:
        if not isinstance(row, Mapping):
            continue
        encounters.append({
            "name": _text(row.get("name"), 80),
            "kind": _text(row.get("kind"), 20) or "cyclone",
            "category": _text(row.get("category"), 40),
            "day": round(_number(row.get("day"), 0, 100000), 3),
            "distance_km": int(_number(row.get("distance_km"), 0, 100000)),
        })
    tides = []
    for row in (value.get("tides") or [])[:WEATHER_TIDE_LIMIT]:
        if not isinstance(row, Mapping):
            continue
        tides.append({
            "name": _text(row.get("name"), 80),
            "state": _text(row.get("state"), 40),
            "typical_range_m": _number(row.get("typical_range_m"), 0, 100),
            "expected_range_m": _number(row.get("expected_range_m"), 0, 100),
            "days_to_next_spring_tide": _number(
                row.get("days_to_next_spring_tide"), 0, 1000),
        })
    verdict = _text(value.get("verdict"), 20).lower()
    return {
        "seed": int(_number(value.get("seed"), 0, 2**31 - 1)),
        "mode": _text(value.get("mode"), 20) or "ship",
        "departure_day": _number(value.get("departure_day"), 0, 100000),
        "departure_date": _text(value.get("departure_date"), 80),
        "arrival_date": _text(value.get("arrival_date"), 80),
        "adjusted_days": _number(value.get("adjusted_days"), 0, 100000),
        "wind_effect_pct": _number(value.get("wind_effect_pct"), -100, 100),
        "risk": _number(value.get("risk"), 0, 1),
        "verdict": verdict if verdict in WEATHER_VERDICTS else "unsettled",
        "cyclones": int(_number(value.get("cyclones"), 0, 10000)),
        "fronts": int(_number(value.get("fronts"), 0, 10000)),
        "ice_days": int(_number(value.get("ice_days"), 0, 100000)),
        "sheet_saved": bool(value.get("sheet_saved", False)),
        "timeline": timeline,
        "encounters": encounters,
        "tides": tides,
        "note": _text(value.get("note"), 400),
    }


def _normalise_track(value: Mapping[str, Any]) -> Dict[str, Any]:
    return {
        "id": _text(value.get("id"), 80) or _identifier("track"),
        "title": _text(value.get("title"), 120) or "Untitled journey",
        "notes": _text(value.get("notes"), 1200),
        "coordinates": anno.vertices(value.get("coordinates"),
                                     label="campaign track"),
        "colour": anno.colour(value.get("colour")),
        "player_visible": bool(value.get("player_visible", True)),
        "source": _text(value.get("source"), 40) or "authored",
        "weather": _normalise_weather(value.get("weather")),
        "updated_at": anno.timestamp(value.get("updated_at")),
    }


def _normalise_region(value: Mapping[str, Any]) -> Dict[str, Any]:
    return {
        "id": _text(value.get("id"), 80) or _identifier("region"),
        "title": _text(value.get("title"), 120) or "Campaign region",
        # A disc centred exactly on a pole degenerates when projected.
        "lat": anno.latitude(value.get("lat"), limit=89.5),
        "lon": anno.longitude(value.get("lon")),
        "radius_km": round(anno.number(value.get("radius_km") or 900.0,
                                       250.0, 5000.0, "radius")),
        "view": _text(value.get("view"), 80) or "relief",
        "player_visible": bool(value.get("player_visible", True)),
        "notes": _text(value.get("notes"), 800),
        "updated_at": anno.timestamp(value.get("updated_at")),
    }


def track_shape(track: Mapping[str, Any]) -> Dict[str, Any]:
    """A campaign track in the shared geometry vocabulary."""
    return anno.line_shape(track)


def region_shape(region: Mapping[str, Any]) -> Dict[str, Any]:
    """A campaign region in the shared geometry vocabulary."""
    return anno.circle_shape(region)


def _normalise_all(rows: Any) -> tuple[list[Dict[str, Any]], int]:
    return anno.normalise_all(rows, _normalise_campaign)


def load_campaigns(world_dir: str, create_default: bool = False) -> Dict[str, Any]:
    path = os.path.join(world_dir, CAMPAIGN_FILE)
    raw = read_json(path, {}) or {}
    campaigns, skipped = _normalise_all(raw.get("campaigns"))
    if create_default and not campaigns:
        campaigns = [_new_campaign()]
    active = anno.resolve_active(campaigns, raw.get("active_id"))
    result = {
        "schema_version": SCHEMA_VERSION,
        "active_id": active,
        "campaigns": campaigns,
        "skipped_records": skipped,
    }
    if create_default and not os.path.isfile(path):
        atomic_write_json(path, result)
    return result


def save_campaigns(world_dir: str, data: Mapping[str, Any]) -> Dict[str, Any]:
    campaigns, skipped = _normalise_all(data.get("campaigns"))
    campaigns = campaigns[:24]
    active = anno.resolve_active(campaigns, data.get("active_id"))
    result = {"schema_version": SCHEMA_VERSION,
              "active_id": active, "campaigns": campaigns}
    atomic_write_json(os.path.join(world_dir, CAMPAIGN_FILE), result)
    return {**result, "skipped_records": skipped}


def _find(data: Dict[str, Any], campaign_id: str) -> Dict[str, Any]:
    campaign = next((row for row in data["campaigns"]
                     if row["id"] == campaign_id), None)
    if campaign is None:
        raise KeyError("Campaign not found")
    return campaign


def update_campaigns(world_dir: str, command: Mapping[str, Any]) -> Dict[str, Any]:
    data = load_campaigns(world_dir, create_default=False)
    action = str(command.get("action") or "update")
    report = None
    if action == "create":
        campaign = _new_campaign(command.get("name") or "New campaign")
        data["campaigns"].append(campaign)
        data["active_id"] = campaign["id"]
    elif not data["campaigns"]:
        raise ValueError("Create a campaign profile first")
    elif action == "activate":
        _find(data, str(command.get("campaign_id") or ""))
        data["active_id"] = str(command["campaign_id"])
    elif action == "delete":
        campaign_id = str(command.get("campaign_id") or "")
        if len(data["campaigns"]) <= 1:
            raise ValueError("Keep at least one campaign profile")
        _find(data, campaign_id)
        data["campaigns"] = [row for row in data["campaigns"]
                             if row["id"] != campaign_id]
        if data["active_id"] == campaign_id:
            data["active_id"] = data["campaigns"][0]["id"]
    else:
        campaign = _find(data, str(command.get("campaign_id")
                                   or data.get("active_id") or ""))
        if action == "update":
            updates = command.get("updates") or {}
            merged = {**campaign, **copy.deepcopy(dict(updates))}
            campaign.update(_normalise_campaign(merged))
        elif action == "reveal_feature":
            feature_id = _text(command.get("feature_id"), 120)
            revealed = set(campaign.get("revealed_feature_ids") or [])
            if bool(command.get("revealed", True)):
                revealed.add(feature_id)
            else:
                revealed.discard(feature_id)
            campaign["revealed_feature_ids"] = sorted(revealed)
        elif action == "save_track":
            track = _normalise_track(command.get("track") or {})
            campaign["tracks"] = [row for row in campaign["tracks"]
                                   if row["id"] != track["id"]]
            campaign["tracks"].append(track)
        elif action == "delete_track":
            track_id = str(command.get("track_id") or "")
            campaign["tracks"] = [row for row in campaign["tracks"]
                                   if row["id"] != track_id]
        elif action == "save_region":
            region = _normalise_region(command.get("region") or {})
            campaign["regions"] = [row for row in campaign["regions"]
                                    if row["id"] != region["id"]]
            campaign["regions"].append(region)
        elif action == "delete_region":
            region_id = str(command.get("region_id") or "")
            campaign["regions"] = [row for row in campaign["regions"]
                                    if row["id"] != region_id]
        elif action == "capture_snapshot":
            snapshot = discovery.capture(campaign,
                                         command.get("label") or "",
                                         command.get("notes") or "")
            campaign["snapshots"].append(snapshot)
            campaign["snapshots"], dropped = discovery.prune(
                campaign["snapshots"])
            report = discovery.summarise(snapshot)
            report["dropped_oldest"] = dropped
        elif action == "restore_snapshot":
            report = discovery.restore(
                campaign, _find_snapshot(campaign,
                                         command.get("snapshot_id")))
        elif action == "rename_snapshot":
            snapshot = _find_snapshot(campaign, command.get("snapshot_id"))
            snapshot["label"] = (_text(command.get("label"),
                                       discovery.MAX_LABEL)
                                 or snapshot["label"])
            snapshot["notes"] = _text(command.get("notes"),
                                      discovery.MAX_NOTES)
        elif action == "delete_snapshot":
            snapshot_id = str(command.get("snapshot_id") or "")
            _find_snapshot(campaign, snapshot_id)
            campaign["snapshots"] = [row for row in campaign["snapshots"]
                                     if row["id"] != snapshot_id]
        else:
            raise ValueError("Unknown campaign action")
        campaign["updated_at"] = int(time.time())
    result = save_campaigns(world_dir, data)
    if report is not None:
        result["snapshot_report"] = report
    return result


def _find_snapshot(campaign: Dict[str, Any],
                   snapshot_id: Any) -> Dict[str, Any]:
    wanted = _text(snapshot_id, 80)
    snapshot = next((row for row in campaign.get("snapshots") or []
                     if row["id"] == wanted), None)
    if snapshot is None:
        raise KeyError("Discovery snapshot not found")
    return snapshot


def compare_snapshots(world_dir: str, campaign_id: Any,
                      before_id: Any, after_id: Any = None) -> Dict[str, Any]:
    """Diff two snapshots, or one snapshot against the live campaign.

    Omitting `after_id` answers the question an author actually asks: what
    has the party learned since this point.
    """
    data = load_campaigns(world_dir)
    campaign = _find(data, _text(campaign_id, 80)
                     or _text(data.get("active_id"), 80))
    before = _find_snapshot(campaign, before_id)
    after = (_find_snapshot(campaign, after_id) if after_id else campaign)
    return {
        "campaign_id": campaign["id"],
        "before": discovery.summarise(before),
        "after": (discovery.summarise(after) if after_id
                  else {"id": None, "label": "Now"}),
        "changes": discovery.compare(before, after),
    }
