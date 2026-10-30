"""Recoverable deletion with an honest expiry policy.

Deleting a world moves it to ``worlds/.trash``. That was already true, but
nothing ever looked at the folder again: there was no restore path, no way to
reclaim the space, and no expiry — so "recoverable deletion" meant a hidden
pile of 190 MB projects growing until the disk noticed.

The policy here is deliberately asymmetric. A finished world represents real
authoring time and is kept for a month. A cancelled or never-committed
generation represents a few minutes and is kept for a week. Size is *not* an
expiry trigger: passing the soft cap raises a warning the author can act on
rather than quietly destroying the most recent thing they deleted.
"""

from __future__ import annotations

import os
import re
import time
from typing import Any, Dict, List, Optional

from .manifest import atomic_write_json, load_manifest, read_json
from . import paths
from .windows_safe import move_path, remove_tree


TRASH_DIRNAME = ".trash"
RECEIPT_NAME = "atlas-trash.json"
RECEIPT_VERSION = 1

# Retention, in days, by what was lost.
COMPLETED_RETENTION_DAYS = 30
INCOMPLETE_RETENTION_DAYS = 7
INCOMPLETE_STATUSES = frozenset({
    "generating", "interrupted", "failed", "incomplete", "cancelled",
})

# A warning threshold, never a deletion trigger.
SOFT_LIMIT_BYTES = 5 * 1024 * 1024 * 1024

DAY_SECONDS = 86400
# Entries are `<world id>-<unix seconds>`; the id itself may contain hyphens.
ENTRY_RE = re.compile(r"^(?P<world_id>.+)-(?P<stamp>\d{9,11})$")


def trash_root() -> str:
    return os.path.join(str(paths.worlds_root()), TRASH_DIRNAME)


def _entry_dir(entry_id: str) -> str:
    """Resolve a trash entry strictly inside the trash folder."""
    root = os.path.realpath(trash_root())
    candidate = os.path.realpath(os.path.join(root, str(entry_id)))
    if os.path.dirname(candidate) != root:
        raise ValueError("Invalid trash entry")
    return candidate


def _directory_size(path: str) -> int:
    total = 0
    for root, _dirs, files in os.walk(path):
        for name in files:
            try:
                total += os.path.getsize(os.path.join(root, name))
            except OSError:
                continue
    return total


def _retention_days(status: str) -> int:
    return (INCOMPLETE_RETENTION_DAYS if str(status) in INCOMPLETE_STATUSES
            else COMPLETED_RETENTION_DAYS)


def move_to_trash(world_dir: str, world_id: str) -> Optional[Dict[str, Any]]:
    """Move one world into the trash and leave a receipt describing it.

    The receipt is written *before* the move so the entry can be listed and
    restored without reading the world's own manifest, which may be exactly
    the file that was corrupt when the author gave up on the project.
    """
    # High-density dashboard drawings are rebuildable and can otherwise make
    # the recoverable Trash needlessly large. Their absence is also the normal
    # restore path: opening a restored world recreates whichever density the
    # author asks for from world_data.npz.
    try:
        from .upsample import invalidate_scaled_cache
        invalidate_scaled_cache(world_dir)
    except (OSError, ValueError):
        pass

    manifest = load_manifest(world_dir) or {}
    status = str(manifest.get("project_status") or "")
    if not status:
        status = "completed" if manifest.get("active_revision") else "incomplete"
    receipt = {
        "schema_version": RECEIPT_VERSION,
        "world_id": world_id,
        "name": manifest.get("name") or f"World {manifest.get('seed', '')}".strip(),
        "seed": manifest.get("seed"),
        "preset": manifest.get("preset"),
        "project_status": status,
        "deleted_at": int(time.time()),
        "retention_days": _retention_days(status),
        "size_bytes": _directory_size(world_dir),
    }
    try:
        atomic_write_json(os.path.join(world_dir, RECEIPT_NAME), receipt)
    except OSError:
        pass

    os.makedirs(trash_root(), exist_ok=True)
    entry_id = f"{world_id}-{receipt['deleted_at']}"
    destination = os.path.join(trash_root(), entry_id)
    suffix = 1
    while os.path.exists(destination):
        suffix += 1
        entry_id = f"{world_id}-{receipt['deleted_at']}-{suffix}"
        destination = os.path.join(trash_root(), entry_id)
    try:
        move_path(world_dir, destination)
    except OSError:
        return None
    return {**receipt, "entry_id": entry_id}


def _read_entry(entry_id: str, path: str) -> Dict[str, Any]:
    receipt = read_json(os.path.join(path, RECEIPT_NAME), {}) or {}
    match = ENTRY_RE.match(entry_id)
    world_id = receipt.get("world_id") or (
        match.group("world_id") if match else entry_id)
    # A world deleted before receipts existed still has a usable timestamp in
    # its folder name, and failing that, its own modification time.
    deleted_at = receipt.get("deleted_at")
    if not isinstance(deleted_at, int):
        if match:
            deleted_at = int(match.group("stamp"))
        else:
            try:
                deleted_at = int(os.path.getmtime(path))
            except OSError:
                deleted_at = int(time.time())
    status = str(receipt.get("project_status") or "completed")
    retention = int(receipt.get("retention_days") or _retention_days(status))
    size = receipt.get("size_bytes")
    if not isinstance(size, int):
        size = _directory_size(path)
    return {
        "entry_id": entry_id,
        "world_id": world_id,
        "name": receipt.get("name") or world_id,
        "seed": receipt.get("seed"),
        "preset": receipt.get("preset"),
        "project_status": status,
        "deleted_at": deleted_at,
        "retention_days": retention,
        "expires_at": deleted_at + retention * DAY_SECONDS,
        "size_bytes": size,
    }


def list_trash() -> List[Dict[str, Any]]:
    root = trash_root()
    if not os.path.isdir(root):
        return []
    from .region_worlds import unchosen_host
    entries = []
    for name in sorted(os.listdir(root)):
        path = os.path.join(root, name)
        if not os.path.isdir(path) or name.startswith("."):
            continue
        # A region world's host planet before its region is chosen is never
        # a world of its own: one that got here is not listed, and the next
        # sweep deletes it (region_worlds.discard_hosts).
        if unchosen_host(load_manifest(path)):
            continue
        entries.append(_read_entry(name, path))
    entries.sort(key=lambda row: row["deleted_at"], reverse=True)
    return entries


def prune_trash(now: Optional[int] = None) -> List[Dict[str, Any]]:
    """Delete entries past their retention window. Size never expires one."""
    now = int(now if now is not None else time.time())
    removed = []
    for entry in list_trash():
        if entry["expires_at"] > now:
            continue
        try:
            remove_tree(_entry_dir(entry["entry_id"]))
        except (OSError, ValueError):
            continue
        removed.append(entry)
    return removed


def trash_state(now: Optional[int] = None) -> Dict[str, Any]:
    """The whole trash, its total size, and whether it needs attention."""
    now = int(now if now is not None else time.time())
    entries = list_trash()
    total = sum(int(row["size_bytes"]) for row in entries)
    for row in entries:
        row["expires_in_days"] = max(
            0, (row["expires_at"] - now) // DAY_SECONDS)
    warning = ""
    if total > SOFT_LIMIT_BYTES:
        warning = (
            f"Trash is holding {total / 1e9:.1f} GB, above the "
            f"{SOFT_LIMIT_BYTES / 1e9:.0f} GB review threshold. Nothing has been "
            "removed early — restore or permanently delete what you no longer need."
        )
    return {
        "schema_version": RECEIPT_VERSION,
        "entries": entries,
        "total_bytes": total,
        "soft_limit_bytes": SOFT_LIMIT_BYTES,
        "over_soft_limit": total > SOFT_LIMIT_BYTES,
        "warning": warning,
        "retention": {
            "completed_days": COMPLETED_RETENTION_DAYS,
            "incomplete_days": INCOMPLETE_RETENTION_DAYS,
        },
    }


def restore_from_trash(entry_id: str) -> Dict[str, Any]:
    """Move an entry back into the library under a non-colliding id."""
    from .manifest import new_world_id

    source = _entry_dir(entry_id)
    if not os.path.isdir(source):
        raise KeyError("That deleted project is no longer in the trash")
    entry = _read_entry(os.path.basename(source), source)

    root = str(paths.worlds_root())
    world_id = entry["world_id"]
    # The original id is preferred, but a world generated since deletion may
    # already hold it. Never overwrite a live project to satisfy a restore.
    if os.path.exists(os.path.join(root, world_id)):
        name = str((load_manifest(source) or {}).get("name") or entry.get("name") or "")
        world_id = new_world_id(name)
        while os.path.exists(os.path.join(root, world_id)):
            world_id = new_world_id(name)
    destination = os.path.join(root, world_id)
    move_path(source, destination)

    try:
        os.unlink(os.path.join(destination, RECEIPT_NAME))
    except OSError:
        pass
    manifest = load_manifest(destination)
    if manifest and manifest.get("id") != world_id:
        manifest["id"] = world_id
        manifest["updated_at"] = int(time.time())
        atomic_write_json(os.path.join(destination, "world.json"), manifest)
    return {"world_id": world_id, "renamed": world_id != entry["world_id"],
            "entry": entry}


def delete_trash_entry(entry_id: str) -> bool:
    path = _entry_dir(entry_id)
    if not os.path.isdir(path):
        raise KeyError("That deleted project is no longer in the trash")
    remove_tree(path)
    return True


def empty_trash() -> Dict[str, Any]:
    entries = list_trash()
    freed = 0
    removed = 0
    for entry in entries:
        try:
            remove_tree(_entry_dir(entry["entry_id"]))
        except (OSError, ValueError):
            continue
        freed += int(entry["size_bytes"])
        removed += 1
    return {"removed": removed, "freed_bytes": freed}
