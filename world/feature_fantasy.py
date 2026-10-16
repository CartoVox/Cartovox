"""Previewable, durable edits to generated magical-region footprints."""

from __future__ import annotations

import base64
import io
import os
import re
from typing import Any, Mapping

import numpy as np
from PIL import Image

from .fantasy import FANTASY_NAME
from .feature_edits import plan_fantasy_feature_change
from .manifest import load_manifest, read_json


_FANTASY_ID = re.compile(
    r"^fantasy:magical_region:(\d+):(\d+)-(\d+)$")


def _overlay(selected: np.ndarray, changed: np.ndarray, action: str) -> str:
    pixels = np.zeros((*selected.shape, 4), dtype=np.uint8)
    pixels[selected] = (232, 188, 92, 56)
    if action == "remove":
        pixels[changed] = (242, 132, 105, 225)
    else:
        pixels[changed] = ((102, 214, 142, 225) if action == "expand"
                           else (242, 132, 105, 225))
    stream = io.BytesIO()
    Image.fromarray(pixels, mode="RGBA").save(
        stream, format="PNG", optimize=True)
    return "data:image/png;base64," + base64.b64encode(
        stream.getvalue()).decode("ascii")


def fantasy_reference(world_dir: str, fantasy_id: int) -> dict[str, Any]:
    """Return the saved source record and its generated display name."""
    source = read_json(os.path.join(world_dir, "atlas_source.json"), {}) or {}
    regions = (source.get("fantasy") or {}).get("regions") or []
    summary = read_json(os.path.join(world_dir, "world_summary.json"), {}) or {}
    power_names = (summary.get("names") or {}).get("powers") or {}
    for index, region in enumerate(regions):
        if not isinstance(region, Mapping):
            continue
        try:
            matches = int(region.get("fantasy_id", 0) or 0) == int(fantasy_id)
        except (TypeError, ValueError):
            matches = False
        if not matches or region.get("author_named") or region.get("custom_lore"):
            continue
        fallback = FANTASY_NAME.get(int(fantasy_id), "Magical region")
        return {
            **dict(region),
            "source_index": index,
            "name": str(power_names.get(f"P{index + 1}")
                        or region.get("name") or fallback),
            "class_name": fallback,
        }
    return {
        "fantasy_id": int(fantasy_id),
        "name": FANTASY_NAME.get(int(fantasy_id), "Magical region"),
        "class_name": FANTASY_NAME.get(int(fantasy_id), "Magical region"),
    }


def build_fantasy_feature_operation(
        world_dir: str, feature_id: str, action: str, *,
        expected_revision: str | None = None) -> dict[str, Any]:
    manifest = load_manifest(world_dir) or {}
    revision = str(manifest.get("active_revision") or "legacy")
    if expected_revision and str(expected_revision) != revision:
        raise RuntimeError(
            f"The active revision changed from {expected_revision} to {revision}")
    action = str(action or "").lower()
    if action not in {"remove", "expand", "shrink"}:
        raise ValueError("Magical-region action must be remove, expand or shrink")
    match = _FANTASY_ID.fullmatch(str(feature_id or ""))
    if not match:
        raise ValueError("Only a selected generated magical region can use this action")
    fantasy_id, row, col = map(int, match.groups())
    data_path = os.path.join(world_dir, "world_data.npz")
    with np.load(data_path, allow_pickle=False) as saved:
        required = {"fantasy_id", "fantasy_intensity", "land"}
        if not required.issubset(saved.files):
            raise ValueError("This world has no saved magical-region fields")
        values = np.asarray(saved["fantasy_id"])
        land = np.asarray(saved["land"], dtype=bool)
    if not (0 <= row < values.shape[0] and 0 <= col < values.shape[1]):
        raise ValueError("Selected magical-region anchor is outside this world")
    planned = plan_fantasy_feature_change(
        land, values, row, col, action, fantasy_id)
    if planned["status"] == "unmatched":
        raise ValueError(
            "The selected magical region is no longer present at its anchor")
    if planned["status"] == "no_boundary":
        raise ValueError("This magical region has no editable boundary band")
    reference = fantasy_reference(world_dir, fantasy_id)
    name = str(reference.get("name") or "Magical region")
    height, width = values.shape
    latitude = 90 - (row + 0.5) * 180 / height
    longitude = -180 + (col + 0.5) * 360 / width
    selected = np.asarray(planned["selected"], dtype=bool)
    changed = np.asarray(planned["changed"], dtype=bool)
    operation = {
        "domain": "fantasy",
        "action": action,
        "feature_type": "magical_region",
        "feature_id": feature_id,
        "feature_name": name,
        "feature_action_label": (
            f"Remove {name}" if action == "remove"
            else f"{action.title()} {name} boundary"),
        "lat": round(latitude, 6),
        "lon": round(longitude, 6),
        "fantasy_id": fantasy_id,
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
                "The generated magical footprint changes before routes are "
                "solved. Its metadata, leylines, names, lore and maps rebuild "
                "after Review & re-simulate."),
        },
    }
