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


def build_realm_feature_operation(
        world_dir: str, feature_id: str, action: str, *,
        expected_revision: str | None = None) -> dict[str, Any]:
    manifest = load_manifest(world_dir) or {}
    revision = str(manifest.get("active_revision") or "legacy")
    if expected_revision and str(expected_revision) != revision:
        raise RuntimeError(
            f"The active revision changed from {expected_revision} to {revision}")
    action = str(action or "").lower()
    if action not in {"expand", "shrink"}:
        raise ValueError("Realm action must be expand or shrink")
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
                "after Apply & re-simulate."),
        },
    }
