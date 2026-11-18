"""A world's saved edits (overrides.json), read without the rebuild engine.

world/override.py reads them for a rebuild, and imports the whole
simulation and render stack to do it (0.4 s, Matplotlib with it). The
reads that only look at the file -- the World map's list of edits, each tile
revision, the title picture a launch draws first -- imported all of that in
a new session for one JSON file. They read it here, the same way:
tests/test_startup_imports.py holds the two readers to the same answers.
"""
from __future__ import annotations

import json
import os
from collections.abc import Mapping
from typing import Any, Dict


def get_world_overrides(world_dir: str) -> Dict[str, Any]:
    """overrides.json, normalised, as ``override.get_world_overrides``
    reads it: absent is no edits, unreadable is an error, never empty."""
    from .edit_schema import normalise_overrides
    from .manifest import UnreadableProjectFile
    path = os.path.join(world_dir, "overrides.json")
    if not os.path.exists(path):
        return normalise_overrides({})
    try:
        with open(path, "r", encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError) as exc:
        raise UnreadableProjectFile(path, str(exc)) from exc
    if not isinstance(data, dict):
        raise UnreadableProjectFile(path, "not a JSON object")
    return normalise_overrides(data)


def unbuilt_story_pins(world_dir: str) -> list:
    """Story pins saved since the last rebuild, as
    ``override.unbuilt_story_pins`` says them."""
    from .manifest import UnreadableProjectFile, load_manifest, read_json, revision_file

    revision = str((load_manifest(world_dir) or {}).get("active_revision") or "")
    try:
        path = revision_file(world_dir, revision, "overrides.json")
    except ValueError:
        return []
    built = read_json(path, {}) if path else {}
    built_ids = {str(row.get("id")) for row in (built or {}).get("custom_pois") or []
                 if isinstance(row, Mapping)}
    try:
        current = get_world_overrides(world_dir)
    except UnreadableProjectFile:
        return []
    return [str(row["id"]) for row in current.get("custom_pois") or []
            if str(row.get("id")) not in built_ids]
