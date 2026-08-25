"""Durable campaign profiles and spoiler-safe player presentation state.

Campaigns are author data, not simulation output. They point at stable world
features, saved routes and regional coordinates so regenerating cartography
does not erase what a table has discovered.
"""

from __future__ import annotations

import copy
import math
import os
import re
import time
import uuid
from typing import Any, Dict, Iterable, Mapping

from .manifest import atomic_write_json, read_json


CAMPAIGN_FILE = "campaigns.json"
SCHEMA_VERSION = 1
DEFAULT_MAP_VIEWS = ["relief"]
DEFAULT_LORE_CATEGORIES = []
HEX_COLOUR = re.compile(r"^#[0-9a-fA-F]{6}$")


def _text(value: Any, limit: int) -> str:
    return str(value or "").strip()[:limit]


def _identifier(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:12]}"


def _unique_strings(values: Iterable[Any], limit: int = 160) -> list[str]:
    output = []
    for value in values or []:
        item = _text(value, 120)
        if item and item not in output:
            output.append(item)
        if len(output) >= limit:
            break
    return output


def _coordinates(values: Iterable[Any], limit: int = 500) -> list[list[float]]:
    output = []
    for point in values or []:
        if not isinstance(point, (list, tuple)) or len(point) < 2:
            continue
        try:
            lon, lat = float(point[0]), float(point[1])
        except (TypeError, ValueError):
            continue
        if not math.isfinite(lon) or not math.isfinite(lat):
            continue
        output.append([
            round(((lon + 180.0) % 360.0) - 180.0, 6),
            round(max(-90.0, min(90.0, lat)), 6),
        ])
        if len(output) >= limit:
            break
    if len(output) < 2:
        raise ValueError("A campaign track needs at least two valid coordinates")
    return output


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
        "created_at": now,
        "updated_at": now,
    }


def _normalise_campaign(value: Mapping[str, Any]) -> Dict[str, Any]:
    campaign = _new_campaign(value.get("name") or "Campaign")
    campaign["id"] = _text(value.get("id"), 80) or campaign["id"]
    for key, limit in (("name", 80), ("player_title", 120),
                       ("player_summary", 1200)):
        campaign[key] = _text(value.get(key), limit) or campaign[key]
    campaign["visible_map_views"] = _unique_strings(
        value["visible_map_views"]
        if "visible_map_views" in value else DEFAULT_MAP_VIEWS)
    campaign["visible_lore_categories"] = _unique_strings(
        value["visible_lore_categories"]
        if "visible_lore_categories" in value else DEFAULT_LORE_CATEGORIES)
    campaign["revealed_feature_ids"] = _unique_strings(
        value.get("revealed_feature_ids") or [])
    base = _text(value.get("base_map_view"), 120)
    campaign["base_map_view"] = (
        base if base in campaign["visible_map_views"]
        else campaign["visible_map_views"][0] if campaign["visible_map_views"]
        else "relief")
    campaign["tracks"] = []
    for track in value.get("tracks") or []:
        if not isinstance(track, Mapping):
            continue
        try:
            campaign["tracks"].append(_normalise_track(track))
        except ValueError:
            continue
    campaign["regions"] = []
    for region in value.get("regions") or []:
        if isinstance(region, Mapping):
            try:
                campaign["regions"].append(_normalise_region(region))
            except ValueError:
                continue
    campaign["created_at"] = int(value.get("created_at") or campaign["created_at"])
    campaign["updated_at"] = int(value.get("updated_at") or campaign["updated_at"])
    return campaign


def _normalise_track(value: Mapping[str, Any]) -> Dict[str, Any]:
    colour = str(value.get("colour") or "#e4b85f")
    if not HEX_COLOUR.fullmatch(colour):
        colour = "#e4b85f"
    return {
        "id": _text(value.get("id"), 80) or _identifier("track"),
        "title": _text(value.get("title"), 120) or "Untitled journey",
        "notes": _text(value.get("notes"), 1200),
        "coordinates": _coordinates(value.get("coordinates") or []),
        "colour": colour.lower(),
        "player_visible": bool(value.get("player_visible", True)),
        "source": _text(value.get("source"), 40) or "authored",
        "updated_at": int(value.get("updated_at") or time.time()),
    }


def _normalise_region(value: Mapping[str, Any]) -> Dict[str, Any]:
    try:
        lat, lon = float(value.get("lat")), float(value.get("lon"))
        radius = float(value.get("radius_km") or 900.0)
    except (TypeError, ValueError):
        raise ValueError("A campaign region needs valid coordinates")
    if not all(math.isfinite(item) for item in (lat, lon, radius)):
        raise ValueError("A campaign region needs finite coordinates")
    return {
        "id": _text(value.get("id"), 80) or _identifier("region"),
        "title": _text(value.get("title"), 120) or "Campaign region",
        "lat": round(max(-89.5, min(89.5, lat)), 6),
        "lon": round(((lon + 180.0) % 360.0) - 180.0, 6),
        "radius_km": round(max(250.0, min(5000.0, radius))),
        "view": _text(value.get("view"), 80) or "relief",
        "player_visible": bool(value.get("player_visible", True)),
        "notes": _text(value.get("notes"), 800),
        "updated_at": int(value.get("updated_at") or time.time()),
    }


def _normalise_all(rows: Any) -> tuple[list[Dict[str, Any]], int]:
    """Normalise every campaign it can, and count the ones it could not.

    A single bad field used to raise out of the list comprehension and take
    the whole file with it, so one unparsable campaign lost every other
    campaign in the world and left the Campaign tab showing a raw Python
    message. The inner track and region loops were already written this way.
    """
    campaigns: list[Dict[str, Any]] = []
    skipped = 0
    for row in rows or []:
        if not isinstance(row, Mapping):
            skipped += 1
            continue
        try:
            campaigns.append(_normalise_campaign(row))
        except (TypeError, ValueError):
            skipped += 1
    return campaigns, skipped


def load_campaigns(world_dir: str, create_default: bool = False) -> Dict[str, Any]:
    path = os.path.join(world_dir, CAMPAIGN_FILE)
    raw = read_json(path, {}) or {}
    campaigns, skipped = _normalise_all(raw.get("campaigns"))
    if create_default and not campaigns:
        campaigns = [_new_campaign()]
    active = _text(raw.get("active_id"), 80)
    if not any(row["id"] == active for row in campaigns):
        active = campaigns[0]["id"] if campaigns else None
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
    active = _text(data.get("active_id"), 80)
    if not any(row["id"] == active for row in campaigns):
        active = campaigns[0]["id"] if campaigns else None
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
        else:
            raise ValueError("Unknown campaign action")
        campaign["updated_at"] = int(time.time())
    return save_campaigns(world_dir, data)
