"""Build previewable, durable edits for connected classification patches."""

from __future__ import annotations

import base64
import io
import os
import re
from typing import Any

import numpy as np
from PIL import Image

from .biomes import BIOME_NAMES
from .feature_edits import plan_biome_feature_change
from .manifest import load_manifest
from .ui_text import Text


_CELL_KEY = re.compile(r"^(\d+)-(\d+)$")


def _overlay(selected: np.ndarray, changed: np.ndarray,
             action: str) -> str:
    pixels = np.zeros((*selected.shape, 4), dtype=np.uint8)
    pixels[selected] = (232, 188, 92, 56)
    if action == "expand":
        pixels[changed] = (102, 214, 142, 225)
    else:
        pixels[changed] = (242, 132, 105, 225)
    stream = io.BytesIO()
    Image.fromarray(pixels, mode="RGBA").save(
        stream, format="PNG", optimize=True)
    encoded = base64.b64encode(stream.getvalue()).decode("ascii")
    return f"data:image/png;base64,{encoded}"


def build_biome_feature_operation(
        world_dir: str, feature_id: str, action: str, *,
        expected_revision: str | None = None) -> dict[str, Any]:
    """Return one biome expand/shrink record and its exact changed-cell preview."""
    manifest = load_manifest(world_dir) or {}
    revision = str(manifest.get("active_revision") or "legacy")
    if expected_revision and str(expected_revision) != revision:
        raise RuntimeError(
            f"The active revision changed from {expected_revision} to {revision}")
    action = str(action or "").strip().lower()
    if action not in {"expand", "shrink"}:
        raise ValueError("Biome action must be expand or shrink")
    parts = str(feature_id or "").split(":")
    if len(parts) != 4 or parts[:2] != ["ecology", "biome"]:
        raise ValueError("Only a selected biome patch can use this action")
    try:
        biome_id = int(parts[2])
    except (TypeError, ValueError) as exc:
        raise ValueError("Selected biome identity is invalid") from exc
    anchor = _CELL_KEY.fullmatch(parts[3])
    if not anchor:
        raise ValueError("Selected biome anchor is invalid")

    data_path = os.path.join(world_dir, "world_data.npz")
    with np.load(data_path, allow_pickle=False) as saved:
        if "biome_id" not in saved.files or "land" not in saved.files:
            raise ValueError(Text("This world has no saved biome classification"))
        values = np.asarray(saved["biome_id"])
        land = np.asarray(saved["land"], dtype=bool)
    row, col = int(anchor.group(1)), int(anchor.group(2))
    if not (0 <= row < values.shape[0] and 0 <= col < values.shape[1]):
        raise ValueError(Text("Selected biome anchor is outside this world"))
    if not land[row, col]:
        raise ValueError(Text("Only land biome patches can be reshaped"))
    planned = plan_biome_feature_change(
        land, values, row, col, action, biome_id)
    if planned["status"] == "unmatched":
        raise ValueError(Text("The selected biome is no longer present at its anchor"))
    if planned["status"] == "no_boundary":
        raise ValueError(Text("This biome already fills its available land boundary"))
    if planned["status"] == "no_replacement":
        raise ValueError(Text("This biome has no neighbouring land biome to shrink into"))

    height, width = values.shape
    latitude = 90.0 - (row + 0.5) * 180.0 / height
    longitude = -180.0 + (col + 0.5) * 360.0 / width
    biome_name = (BIOME_NAMES[biome_id]
                  if 0 <= biome_id < len(BIOME_NAMES)
                  else f"Biome {biome_id}")
    label = f"{action.title()} {biome_name} patch"
    changed = np.asarray(planned["changed"], dtype=bool)
    selected = np.asarray(planned["selected"], dtype=bool)
    operation = {
        "domain": "ecology",
        "action": action,
        "feature_type": "biome",
        "feature_id": feature_id,
        "feature_name": biome_name,
        "feature_action_label": label,
        "lat": round(latitude, 6),
        "lon": round(longitude, 6),
        "source_biome_id": biome_id,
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
            "feature_name": biome_name,
            "action": action,
            "selected_cells": int(selected.sum()),
            "changed_cells": int(changed.sum()),
            "statement": (
                "Classification-only preview; terrain and climate stay unchanged "
                "while dependent systems rebuild on Review & re-simulate."),
        },
    }
