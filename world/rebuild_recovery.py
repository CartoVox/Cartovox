"""Offer an interrupted world a rebuild only from a recorded, usable recipe."""
from __future__ import annotations

import json
import math
from pathlib import Path

from .manifest import load_manifest

RECOVERABLE = frozenset({"incomplete", "interrupted", "failed", "cancelled"})


def offer(world_dir, *, manifest=None):
    root = Path(world_dir)
    manifest = manifest if manifest is not None else load_manifest(str(root)) or {}
    status = manifest.get("project_status")
    if status == "completed" and not manifest.get("active_revision"):
        status = "incomplete"
    if status not in RECOVERABLE:
        return None
    result = {"available": False, "reason": "", "configuration_note": ""}

    def unavailable(reason):
        return {**result, "reason": reason}

    try:
        saved = json.loads((root / "world_config.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return unavailable("The saved generation settings are missing or unreadable. Restore a project backup to recover this world.")
    if not isinstance(saved, dict) or any(type(saved.get(key)) is not int for key in ("seed", "width", "height")):
        return unavailable("The saved settings do not record a valid seed and map size. Restore a project backup to recover this world.")
    if saved["width"] <= 0 or saved["height"] <= 0:
        return unavailable("The saved map size is invalid.")
    if manifest.get("seed") is not None and manifest["seed"] != saved["seed"]:
        return unavailable("The project's seed disagrees with its saved settings. Restore a project backup before rebuilding.")
    from .config import CONFIG_SCHEMA_VERSION, SCHEMA_VERSION_FIELD, load_saved_config, describe_config_migration
    version = saved.get(SCHEMA_VERSION_FIELD)
    if version is not None and (type(version) is not int or version > CONFIG_SCHEMA_VERSION):
        return unavailable("These settings need a newer version of CartoVox.")
    try:
        cfg, migration = load_saved_config(saved)
        if migration["rejected"] or not math.isfinite(cfg.radius_km) or cfg.radius_km <= 0:
            return unavailable("Some saved settings are invalid. Restore a project backup before rebuilding.")
    except (ValueError, TypeError, OverflowError):
        return unavailable("The saved generation settings cannot be read safely.")
    for field, label in (("terrain_heightmap_path", "imported or drawn map"),
                         ("geologic_foundation_path", "Deep Time foundation"),
                         ("tectonic_intent_path", "tectonic drawing")):
        value = getattr(cfg, field)
        if value:
            path = Path(value).expanduser()
            if not path.is_absolute():
                path = root / path
            if not path.is_file():
                return unavailable(f"The saved {label} is missing. Restore it before rebuilding.")
    return {**result, "available": True,
            "configuration_note": describe_config_migration(migration)}
