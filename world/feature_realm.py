"""Previewable, durable one-band edits to generated realm frontiers."""

from __future__ import annotations

import base64
import io
import os
import re
from typing import Any, Mapping

import numpy as np
from PIL import Image

from .feature_edits import plan_realm_feature_change
from .manifest import load_manifest, read_json


_REALM_ID = re.compile(r"^settlement:realm:(\d+):(\d+)-(\d+)$")


def _overlay(selected: np.ndarray, changed: np.ndarray, action: str) -> str:
    pixels = np.zeros((*selected.shape, 4), dtype=np.uint8)
    pixels[selected] = (232, 188, 92, 56)
    pixels[changed] = ((102, 214, 142, 225) if action == "expand"
                       else (242, 132, 105, 225))
    stream = io.BytesIO()
    Image.fromarray(pixels, mode="RGBA").save(
        stream, format="PNG", optimize=True)
    return "data:image/png;base64," + base64.b64encode(
        stream.getvalue()).decode("ascii")


def _protected_places(summary: Mapping[str, Any], shape) -> np.ndarray:
    result = np.zeros(shape, dtype=bool)
    for group in ("cradles", "secondary_centres"):
        for place in summary.get(group) or []:
            try:
                result[int(place["row"]), int(place["col"])] = True
            except (KeyError, TypeError, ValueError, IndexError):
                continue
    return result


def realm_seat(world_dir: str, summary: Mapping[str, Any], realm_id: int):
    """Where realm ``realm_id``'s capital stands, as ``(lat, lon)``, or None.

    A founding hearth's realm is numbered with it, so its seat is that cradle;
    a provincial realm's seat is in the sites the names were kept by.
    """
    cradles = summary.get("cradles") or []
    if 0 <= realm_id < len(cradles):
        place = cradles[realm_id] or {}
        try:
            return float(place["lat"]), float(place["lon"])
        except (KeyError, TypeError, ValueError):
            return None
    from .name_continuity import SITES_FILE
    sites = (read_json(os.path.join(world_dir, SITES_FILE), {}) or {}).get("sites") or {}
    point = (sites.get("realm_seats") or {}).get(f"C{realm_id + 1}")
    try:
        return float(point[0]), float(point[1])
    except (TypeError, ValueError, IndexError):
        return _seat_from_lore(world_dir, summary, realm_id)


def _seat_from_lore(world_dir: str, summary: Mapping[str, Any], realm_id: int):
    """A provincial realm's seat in a world saved before realm seats were
    kept: its lore names the capital, and the name registry says which
    regional centre (``s<n>``) or town (``t<n>``) carries that name."""
    lore = read_json(os.path.join(world_dir, "world_lore.json"), {}) or {}
    capital = None
    for row in lore.get("realms") or []:
        if not isinstance(row, Mapping):
            continue
        owner = (row.get("provenance") or {}).get("realm_owner_id")
        if not (isinstance(owner, int) and not isinstance(owner, bool)):
            number = str(row.get("id") or "").rsplit("_", 1)[-1]
            owner = int(number) - 1 if number.isdigit() else None
        if owner == realm_id and isinstance(row.get("capital"), str):
            capital = row["capital"].strip().casefold()
            break
    if not capital:
        return None
    cities = ((summary.get("names") or {}).get("cities") or {})
    groups = {"s": summary.get("secondary_centres") or [], "t": summary.get("towns") or []}
    for key, name in cities.items():
        if str(name).strip().casefold() != capital:
            continue
        match = re.fullmatch(r"([st])(\d+)", str(key))
        if not match:
            continue
        rows = groups[match.group(1)]
        index = int(match.group(2)) - 1
        if 0 <= index < len(rows) and isinstance(rows[index], Mapping):
            try:
                return float(rows[index]["lat"]), float(rows[index]["lon"])
            except (KeyError, TypeError, ValueError):
                return None
    return None


def _removal(world_dir: str, feature_id: str, realm_id: int, row: int, col: int,
             realm: np.ndarray, land: np.ndarray, revision: str) -> dict[str, Any]:
    """Stage taking a whole realm away: its capital stops raising a flag."""
    if not (land[row, col] and int(realm[row, col]) == realm_id):
        raise ValueError("The selected realm is no longer present at its anchor")
    summary = read_json(os.path.join(world_dir, "world_summary.json"), {}) or {}
    seat = realm_seat(world_dir, summary, realm_id)
    if seat is None:
        raise ValueError("This realm's capital could not be found in the saved world")
    height, width = realm.shape
    key = f"C{realm_id + 1}"
    name = str(((summary.get("names") or {}).get("realms") or {}).get(key)
               or f"Realm {realm_id + 1}")
    selected = (realm == realm_id) & land
    operation = {
        "domain": "settlement",
        "action": "remove",
        "feature_type": "realm",
        "feature_id": feature_id,
        "feature_name": name,
        "feature_action_label": f"Remove {name}",
        "lat": round(90 - (row + 0.5) * 180 / height, 6),
        "lon": round(-180 + (col + 0.5) * 360 / width, 6),
        "seat_lat": round(seat[0], 6),
        "seat_lon": round(seat[1], 6),
        "realm_id": realm_id,
        "feature_selected_cells": int(selected.sum()),
        "feature_changed_cells": int(selected.sum()),
    }
    return {
        "schema_version": 1,
        "active_revision": revision,
        "operation": operation,
        "preview_overlay": _overlay(selected, selected, "remove"),
        "summary": {
            "feature_id": feature_id, "feature_name": name, "action": "remove",
            "selected_cells": int(selected.sum()), "changed_cells": int(selected.sum()),
            "statement": (
                f"{name} is no longer founded. Its capital and towns stay as "
                "places; its ground goes to whichever neighbouring realm reaches "
                "it, and what nobody reaches becomes wilderness. Terrain and "
                "climate stay as they are, so the rebuild starts at the peoples."),
        },
    }


def build_realm_feature_operation(
        world_dir: str, feature_id: str, action: str, *,
        expected_revision: str | None = None) -> dict[str, Any]:
    manifest = load_manifest(world_dir) or {}
    revision = str(manifest.get("active_revision") or "legacy")
    if expected_revision and str(expected_revision) != revision:
        raise RuntimeError(
            f"The active revision changed from {expected_revision} to {revision}")
    action = str(action or "").lower()
    if action not in {"expand", "shrink", "remove"}:
        raise ValueError("Realm action must be expand, shrink or remove")
    match = _REALM_ID.fullmatch(str(feature_id or ""))
    if not match:
        raise ValueError("Only a selected realm can use this action")
    realm_id, row, col = map(int, match.groups())
    data_path = os.path.join(world_dir, "world_data.npz")
    with np.load(data_path, allow_pickle=False) as saved:
        if "realm" not in saved.files or "land" not in saved.files:
            raise ValueError("This world has no saved realm frontiers")
        realm = np.asarray(saved["realm"])
        land = np.asarray(saved["land"], dtype=bool)
    if not (0 <= row < realm.shape[0] and 0 <= col < realm.shape[1]):
        raise ValueError("Selected realm anchor is outside this world")
    if action == "remove":
        return _removal(world_dir, str(feature_id), realm_id, row, col, realm, land, revision)
    summary = read_json(os.path.join(world_dir, "world_summary.json"), {}) or {}
    planned = plan_realm_feature_change(
        land, realm, row, col, action, realm_id,
        _protected_places(summary, realm.shape))
    if planned["status"] == "unmatched":
        raise ValueError("The selected realm is no longer present at its anchor")
    if planned["status"] == "no_boundary":
        raise ValueError(
            "This realm has no editable border band; settlements are protected")
    height, width = realm.shape
    latitude = 90 - (row + 0.5) * 180 / height
    longitude = -180 + (col + 0.5) * 360 / width
    key = f"C{realm_id + 1}"
    name = str(((summary.get("names") or {}).get("realms") or {}).get(key)
               or f"Realm {realm_id + 1}")
    selected = np.asarray(planned["selected"], dtype=bool)
    changed = np.asarray(planned["changed"], dtype=bool)
    operation = {
        "domain": "settlement",
        "action": action,
        "feature_type": "realm",
        "feature_id": feature_id,
        "feature_name": name,
        "feature_action_label": f"{action.title()} {name} frontier",
        "lat": round(latitude, 6),
        "lon": round(longitude, 6),
        "realm_id": realm_id,
        "feature_selected_cells": int(selected.sum()),
        "feature_changed_cells": int(changed.sum()),
    }
    return {
        "schema_version": 1,
        "active_revision": revision,
        "operation": operation,
        "preview_overlay": _overlay(selected, changed, action),
        "summary": {
            "feature_id": feature_id,
            "feature_name": name,
            "action": action,
            "selected_cells": int(selected.sum()),
            "changed_cells": int(changed.sum()),
            "statement": (
                "The frontier moves by one cell band. Generated settlement "
                "cells remain in their current realm; names and lore rebuild "
                "after Review & re-simulate."),
        },
    }
