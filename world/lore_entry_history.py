"""Earlier versions of one author entry, read back from the world's revisions.

Every canon save records a revision (studio_routes/world_mutations.py
patch_lore_overrides), and each revision keeps the lore overrides as they
stood; saves folded into one revision (world/manifest.py) leave their lore
in its ``folded_lore`` trail. So the history of what an author wrote for one faith, people, realm,
place or town is already on disk; this reads it out for that one entry,
newest first, with runs of unchanged versions folded into one. Nothing is
written: restoring a version is an ordinary canon save the editor makes.
"""

from __future__ import annotations

import os
from typing import Any, Dict, List, Optional, Tuple

from .manifest import (_revision_folders, folded_lore, object_path, read_json,
                       revision_file)

#: The kinds an author describes (web/codex-bulk-describe.js KINDS).
BUCKETS = frozenset({"realms", "cultures", "religions", "places_of_power",
                     "settlements", "eras", "trade"})
#: How many revisions are read at most, newest first: a long-lived world has
#: hundreds, and the versions an author wants back are the recent ones.
SCAN_LIMIT = 200
#: How many distinct versions are returned.
VERSION_LIMIT = 30


def entry_path(bucket: str, entry_id: str) -> Tuple[str, ...]:
    """Where an entry's words sit in the overrides document."""
    if bucket not in BUCKETS:
        raise ValueError("Unknown kind of entry")
    entry_id = str(entry_id or "").strip()
    if bucket == "trade":
        return ("trade",)
    if not entry_id or len(entry_id) > 200:
        raise ValueError("Name the entry")
    if bucket == "eras":
        return ("timeline", "eras", entry_id)
    return (bucket, entry_id)


def _dig(document: Any, path: Tuple[str, ...]) -> Optional[Dict[str, Any]]:
    at = document
    for step in path:
        if not isinstance(at, dict):
            return None
        at = at.get(step)
    return at if isinstance(at, dict) and at else None


def _kept_lore(world_dir: str):
    """Each kept lore overrides document, newest first, as (revision, path,
    saved at): a revision's own, then those of the saves folded into it."""
    for folder in reversed(_revision_folders(world_dir)[-SCAN_LIMIT:]):
        revision_id = os.path.basename(folder)
        record = read_json(os.path.join(folder, "revision.json"), {}) or {}
        source = revision_file(world_dir, revision_id, "lore_overrides.json")
        if source:
            yield revision_id, source, record.get("created_at") if isinstance(record, dict) else None
        for step in reversed(folded_lore(record)):
            stored = object_path(world_dir, step["digest"])
            if os.path.isfile(stored):
                yield revision_id, stored, step.get("created_at")


def entry_history(world_dir: str, bucket: str, entry_id: str) -> Dict[str, Any]:
    """The entry now, and the distinct versions the revisions kept of it."""
    path = entry_path(bucket, entry_id)
    current = _dig(read_json(os.path.join(world_dir, "lore_overrides.json"), {}), path)
    parsed: Dict[str, Any] = {}
    versions: List[Dict[str, Any]] = []
    for revision_id, source, saved_at in _kept_lore(world_dir):
        if source not in parsed:
            parsed[source] = _dig(read_json(source, {}), path)
        value = parsed[source]
        if versions and versions[-1]["value"] == value:
            # The same words, kept since an earlier save.
            versions[-1]["since"] = saved_at
            continue
        if len(versions) >= VERSION_LIMIT:
            break
        versions.append({"revision": revision_id, "saved_at": saved_at, "since": saved_at,
                         "value": value, "current": value == current})
    return {"bucket": bucket, "id": str(entry_id or ""), "current": current,
            "versions": versions}
