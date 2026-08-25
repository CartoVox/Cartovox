"""Editable child maps anchored to a committed parent world.

Regional projects never resample or fork the physical simulation.  They keep
parent-world longitude/latitude coordinates and stable feature identifiers,
while allowing an author to add local notes, pins and routes independently.
"""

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
from .regions import REGION_VIEWS, regional_brief


PROJECT_FILE = "regional_projects.json"
SCHEMA_VERSION = 1
HEX_COLOUR = re.compile(r"^#[0-9a-fA-F]{6}$")


def _id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:12]}"


def _text(value: Any, limit: int) -> str:
    return str(value or "").strip()[:limit]


def _number(value: Any, low: float, high: float, label: str) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{label} must be a number") from exc
    if not math.isfinite(number):
        raise ValueError(f"{label} must be finite")
    return max(low, min(high, number))


def _longitude(value: Any) -> float:
    number = _number(value, -1.0e12, 1.0e12, "longitude")
    return ((number + 180.0) % 360.0) - 180.0


def _colour(value: Any, fallback: str = "#e4b85f") -> str:
    value = str(value or fallback)
    return value.lower() if HEX_COLOUR.fullmatch(value) else fallback


def _coordinates(values: Iterable[Any], limit: int = 500) -> list[list[float]]:
    output = []
    for point in values or []:
        if not isinstance(point, (list, tuple)) or len(point) < 2:
            continue
        try:
            lon = _longitude(point[0])
            lat = _number(point[1], -90.0, 90.0, "latitude")
        except ValueError:
            continue
        output.append([round(lon, 6), round(lat, 6)])
        if len(output) >= limit:
            break
    if len(output) < 2:
        raise ValueError("A regional route needs at least two valid points")
    return output


def _bounds(lat: float, lon: float, radius_km: float) -> list[float]:
    lat_delta = min(88.0, radius_km / 111.2)
    lon_delta = min(180.0, radius_km /
                    max(12.0, 111.2 * math.cos(math.radians(lat))))
    return [max(-90.0, lat - lat_delta), min(90.0, lat + lat_delta),
            lon - lon_delta, lon + lon_delta]


def _normalise_pin(value: Mapping[str, Any]) -> Dict[str, Any]:
    return {
        "id": _text(value.get("id"), 80) or _id("pin"),
        "title": _text(value.get("title"), 120) or "Untitled place",
        "summary": _text(value.get("summary"), 1200),
        "lat": round(_number(value.get("lat"), -90.0, 90.0, "latitude"), 6),
        "lon": round(_longitude(value.get("lon")), 6),
        "category": _text(value.get("category"), 40) or "author_pin",
        "colour": _colour(value.get("colour"), "#ef886f"),
        "player_visible": bool(value.get("player_visible", True)),
        "updated_at": int(value.get("updated_at") or time.time()),
    }


def _normalise_route(value: Mapping[str, Any]) -> Dict[str, Any]:
    return {
        "id": _text(value.get("id"), 80) or _id("route"),
        "title": _text(value.get("title"), 120) or "Untitled route",
        "notes": _text(value.get("notes"), 1200),
        "coordinates": _coordinates(value.get("coordinates") or []),
        "colour": _colour(value.get("colour")),
        "player_visible": bool(value.get("player_visible", True)),
        "parent_track_id": _text(value.get("parent_track_id"), 80) or None,
        "updated_at": int(value.get("updated_at") or time.time()),
    }


def _normalise_project(value: Mapping[str, Any]) -> Dict[str, Any]:
    now = int(time.time())
    center = value.get("center") or {}
    lat = _number(center.get("lat", value.get("lat")), -89.5, 89.5, "latitude")
    lon = _longitude(center.get("lon", value.get("lon")))
    radius = _number(value.get("radius_km", 1200), 250, 5000, "radius")
    view = _text(value.get("view"), 40)
    if view not in REGION_VIEWS:
        view = "relief"
    inherited = []
    for feature_id in value.get("inherited_feature_ids") or []:
        clean = _text(feature_id, 120)
        if clean and clean not in inherited:
            inherited.append(clean)
    pins = []
    for row in value.get("pins") or []:
        if isinstance(row, Mapping):
            try:
                pins.append(_normalise_pin(row))
            except ValueError:
                continue
    routes = []
    for row in value.get("routes") or []:
        if isinstance(row, Mapping):
            try:
                routes.append(_normalise_route(row))
            except ValueError:
                continue
    return {
        "id": _text(value.get("id"), 80) or _id("regional"),
        "title": _text(value.get("title"), 120) or "Regional project",
        "description": _text(value.get("description"), 2000),
        "notes": _text(value.get("notes"), 12000),
        "center": {"lat": round(lat, 6), "lon": round(lon, 6)},
        "radius_km": round(radius),
        "bounds": [round(number, 6) for number in _bounds(lat, lon, radius)],
        "view": view,
        "inherited_feature_ids": inherited[:500],
        "pins": pins[:500],
        "routes": routes[:120],
        "parent_world_id": _text(value.get("parent_world_id"), 120),
        "parent_revision": _text(value.get("parent_revision"), 80) or None,
        "created_at": int(value.get("created_at") or now),
        "updated_at": int(value.get("updated_at") or now),
    }


def _decorate(world_dir: str, data: Dict[str, Any]) -> Dict[str, Any]:
    result = copy.deepcopy(data)
    result["views"] = [
        {"id": key, "label": spec[0]} for key, spec in REGION_VIEWS.items()
    ]
    # Most worlds do not have a child map yet.  Avoid rebuilding the complete
    # lore overlay on every world-open merely to return an empty project list.
    if not result["projects"]:
        return result
    overlay = build_lore_overlay(world_dir)
    by_id = {row["id"]: row for row in overlay.get("features") or []}
    for project in result["projects"]:
        project["inherited_features"] = [
            by_id[feature_id] for feature_id in project["inherited_feature_ids"]
            if feature_id in by_id
        ]
        project["missing_feature_ids"] = [
            feature_id for feature_id in project["inherited_feature_ids"]
            if feature_id not in by_id
        ]
    return result


def _normalise_all(rows: Any) -> tuple[list[Dict[str, Any]], int]:
    """Normalise every project it can, and count the ones it could not.

    One unparsable project used to raise out of the comprehension and take
    every other child map with it. The inner pin and route loops already
    skipped a bad record rather than discarding the whole list.
    """
    projects: list[Dict[str, Any]] = []
    skipped = 0
    for row in rows or []:
        if not isinstance(row, Mapping):
            skipped += 1
            continue
        try:
            projects.append(_normalise_project(row))
        except (TypeError, ValueError):
            skipped += 1
    return projects, skipped


def load_regional_projects(world_dir: str, *, decorate: bool = True) -> Dict[str, Any]:
    raw = read_json(os.path.join(world_dir, PROJECT_FILE), {}) or {}
    projects, skipped = _normalise_all(raw.get("projects"))
    active = _text(raw.get("active_id"), 80)
    if not any(row["id"] == active for row in projects):
        active = projects[0]["id"] if projects else None
    data = {"schema_version": SCHEMA_VERSION, "active_id": active,
            "projects": projects, "skipped_records": skipped}
    return _decorate(world_dir, data) if decorate else data


def save_regional_projects(world_dir: str, data: Mapping[str, Any]) -> Dict[str, Any]:
    projects, skipped = _normalise_all(data.get("projects"))
    projects = projects[:80]
    active = _text(data.get("active_id"), 80)
    if not any(row["id"] == active for row in projects):
        active = projects[0]["id"] if projects else None
    payload = {"schema_version": SCHEMA_VERSION, "active_id": active,
               "projects": projects}
    atomic_write_json(os.path.join(world_dir, PROJECT_FILE), payload)
    decorated = _decorate(world_dir, payload)
    decorated["skipped_records"] = skipped
    return decorated


def _find(data: Dict[str, Any], project_id: str) -> Dict[str, Any]:
    project = next((row for row in data["projects"]
                    if row["id"] == project_id), None)
    if project is None:
        raise KeyError("Regional project not found")
    return project


def update_regional_projects(world_dir: str,
                             command: Mapping[str, Any]) -> Dict[str, Any]:
    data = load_regional_projects(world_dir, decorate=False)
    action = str(command.get("action") or "update")
    if action == "create":
        brief = regional_brief(
            world_dir, command.get("lat"), command.get("lon"),
            command.get("radius_km", 1200))
        manifest = read_json(os.path.join(world_dir, "world.json"), {}) or {}
        project = _normalise_project({
            "title": command.get("title") or brief["title"],
            "description": command.get("description") or ". ".join(brief.get("narrative") or []),
            "center": brief["center"], "radius_km": brief["radius_km"],
            "bounds": brief["bounds"], "view": command.get("view") or "relief",
            "inherited_feature_ids": [row["id"] for row in brief.get("nearby_features") or []],
            "parent_world_id": os.path.basename(os.path.realpath(world_dir)),
            "parent_revision": manifest.get("active_revision"),
        })
        data["projects"].append(project)
        data["active_id"] = project["id"]
    elif not data["projects"]:
        raise ValueError("Create a regional project first")
    elif action == "activate":
        project = _find(data, _text(command.get("project_id"), 80))
        data["active_id"] = project["id"]
    elif action == "delete":
        project_id = _text(command.get("project_id"), 80)
        _find(data, project_id)
        data["projects"] = [row for row in data["projects"] if row["id"] != project_id]
        if data["active_id"] == project_id:
            data["active_id"] = data["projects"][0]["id"] if data["projects"] else None
    else:
        project = _find(data, _text(command.get("project_id") or data.get("active_id"), 80))
        if action == "update":
            merged = {**project, **copy.deepcopy(dict(command.get("updates") or {}))}
            project.update(_normalise_project(merged))
        elif action == "save_pin":
            pin = _normalise_pin(command.get("pin") or {})
            project["pins"] = [row for row in project["pins"] if row["id"] != pin["id"]]
            project["pins"].append(pin)
        elif action == "delete_pin":
            pin_id = _text(command.get("pin_id"), 80)
            project["pins"] = [row for row in project["pins"] if row["id"] != pin_id]
        elif action == "save_route":
            route = _normalise_route(command.get("route") or {})
            project["routes"] = [row for row in project["routes"] if row["id"] != route["id"]]
            project["routes"].append(route)
        elif action == "delete_route":
            route_id = _text(command.get("route_id"), 80)
            project["routes"] = [row for row in project["routes"] if row["id"] != route_id]
        elif action == "refresh_inherited_features":
            brief = regional_brief(world_dir, project["center"]["lat"],
                                    project["center"]["lon"], project["radius_km"])
            project["inherited_feature_ids"] = [
                row["id"] for row in brief.get("nearby_features") or []]
            project["bounds"] = brief["bounds"]
        else:
            raise ValueError("Unknown regional project action")
        project["updated_at"] = int(time.time())
    return save_regional_projects(world_dir, data)
