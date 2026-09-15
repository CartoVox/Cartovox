"""Durable identity, revision, and atomic-write helpers for saved worlds.

The rendered files at the root of a world directory remain the active working
copy for compatibility with the existing Studio.  ``world.json`` is the source
of truth, while ``revisions/`` records immutable metadata and the small
authoritative data files needed to understand or restore an earlier state.

Large raster exports are deliberately not copied into every revision.  They are
derived artifacts and can be rebuilt from a revision's config, seeds, overrides,
and canon.  This keeps revision creation fast enough to happen on every edit.
"""

from __future__ import annotations

import dataclasses
import json
import math
import os
import re
import shutil
import tempfile
import time
import uuid
from typing import Any, Dict, Iterable, Optional


SCHEMA_VERSION = 1
MANIFEST_NAME = "world.json"
REVISION_DIR = "revisions"

# Files that define a world rather than merely render it.  These are copied into
# each revision so an edit can always be diagnosed and replayed.
AUTHORITATIVE_FILES = (
    "world_config.json",
    "world_summary.json",
    "world_lore.generated.json",
    "world_names.generated.json",
    "world_naming_baseline.json",
    "world_name_reconciliation.json",
    "world_canon_reconciliation.json",
    "world_lore.json",
    "lore_overrides.json",
    "overrides.json",
    "world_brief.json",
    "name_choices.json",
    "name_registry.json",
    "entity_identities.json",
    "identity_review.json",
    "terrain_import.json",
    "terrain_preservation.npz",
    "simulation_health.json",
    "campaigns.json",
    "regional_projects.json",
    "historical_map.json",
)


def saved_world_stamp(world_dir: str) -> tuple:
    """Invalidate derived climate views when saved arrays or config change."""
    rows = []
    for filename in ("world_data.npz", "world_config.json"):
        path = os.path.join(world_dir, filename)
        try:
            stat = os.stat(path)
        except FileNotFoundError:
            rows.append((filename, "missing"))
        else:
            rows.append((filename, int(stat.st_size), int(stat.st_mtime_ns)))
    return tuple(rows)


def utc_timestamp() -> int:
    return int(time.time())


def json_safe(value: Any) -> Any:
    """Replace non-finite floats with null, recursively.

    Python writes NaN and Infinity as bare tokens, which are not valid JSON.
    Python reads them back happily, so a corrupt number can round-trip through
    a saved world unnoticed and only fail in the browser, where ``JSON.parse``
    rejects the whole document rather than the one bad field.
    """
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, dict):
        return {key: json_safe(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [json_safe(item) for item in value]
    return value


class UnreadableProjectFile(RuntimeError):
    """A project file exists but cannot be parsed.

    Raised instead of silently substituting an empty document: an unreadable
    overrides file that loads as "no edits" is one save away from erasing the
    real ones.  ``path`` names the file so a route can say which one.
    """

    def __init__(self, path: str, reason: str) -> None:
        self.path = str(path)
        self.reason = str(reason)
        name = os.path.basename(self.path)
        super().__init__(
            f"{name} could not be read ({self.reason}). CartoVox will not "
            f"replace it with an empty file; repair or remove {name} in the "
            "world folder, then try again.")


def preserve_unreadable_json(path: str) -> Optional[str]:
    """Move an unparseable JSON file aside and return its new name.

    Called before a save overwrites a project file.  A readable file, or a
    missing one, is left alone and ``None`` is returned.  The copy is kept
    beside the original with an ``.unreadable-<utc stamp>`` suffix so nothing
    an author wrote is destroyed by the write that follows.
    """
    if not os.path.isfile(path):
        return None
    try:
        with open(path, "r", encoding="utf-8") as handle:
            json.load(handle)
        return None
    except (OSError, ValueError):
        pass
    stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
    aside = f"{path}.unreadable-{stamp}"
    counter = 1
    while os.path.exists(aside):
        counter += 1
        aside = f"{path}.unreadable-{stamp}-{counter}"
    os.replace(path, aside)
    return aside


def atomic_savez_compressed(path: str, **arrays: Any) -> None:
    """Write a ``.npz`` archive without ever truncating the one on disk.

    ``np.savez_compressed`` on the live path opens it for writing first, so a
    ``MemoryError`` part-way through leaves a short archive whose central
    directory lists only the members that fit -- a file ``np.load`` opens
    happily and the health check then scores as a world.  The archive is
    written to a temporary file beside the target and renamed over it only
    once every member is on disk.
    """
    import numpy as np

    parent = os.path.dirname(os.path.abspath(path))
    os.makedirs(parent, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".tmp-", suffix=".npz", dir=parent)
    try:
        with os.fdopen(fd, "wb") as handle:
            np.savez_compressed(handle, **arrays)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def atomic_write_json(path: str, data: Any, *, compact: bool = False) -> None:
    """Write JSON atomically without leaving a half-written project file.

    ``compact`` drops the indentation. It is for the machine-read sidecars
    that run to tens of megabytes -- the atlas source, the river graph, the
    vector features -- where whitespace was a third to a half of the file.
    The data is identical either way; only what a text editor sees changes.
    """
    parent = os.path.dirname(os.path.abspath(path))
    os.makedirs(parent, exist_ok=True)
    data = json_safe(data)
    fd, tmp = tempfile.mkstemp(prefix=".tmp-", suffix=".json", dir=parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            if compact:
                json.dump(data, handle, separators=(",", ":"), ensure_ascii=False,
                          default=str, allow_nan=False)
            else:
                json.dump(data, handle, indent=2, ensure_ascii=False,
                          default=str, allow_nan=False)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, path)
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def read_json(path: str, default: Any = None) -> Any:
    try:
        with open(path, "r", encoding="utf-8") as handle:
            return json.load(handle)
    except (OSError, ValueError, TypeError):
        return default


def new_world_id() -> str:
    """Return an opaque identity that can never collide by seed or preset."""
    return "world_" + uuid.uuid4().hex[:12]


def manifest_path(world_dir: str) -> str:
    return os.path.join(world_dir, MANIFEST_NAME)


def load_manifest(world_dir: str) -> Optional[Dict[str, Any]]:
    data = read_json(manifest_path(world_dir))
    return data if isinstance(data, dict) else None


def _normalise_config(config: Any) -> Optional[Dict[str, Any]]:
    if config is None:
        return None
    if dataclasses.is_dataclass(config):
        return {field.name: getattr(config, field.name)
                for field in dataclasses.fields(config)}
    if isinstance(config, dict):
        return dict(config)
    raise TypeError("resolved_config must be a dataclass or mapping")


def ensure_manifest(world_dir: str, *, world_id: Optional[str] = None,
                    seed: Optional[int] = None, preset: Optional[str] = None,
                    name: Optional[str] = None, brief: Optional[Dict[str, Any]] = None,
                    resolved_config: Any = None,
                    project_status: Optional[str] = None) -> Dict[str, Any]:
    """Load a manifest or create a compatible one for a legacy/new world."""
    os.makedirs(world_dir, exist_ok=True)
    existing = load_manifest(world_dir)
    now = utc_timestamp()
    if existing:
        changed = False
        for key, value in (("seed", seed), ("preset", preset), ("name", name),
                           ("project_status", project_status)):
            if value is not None and existing.get(key) != value:
                existing[key] = value
                changed = True
        if brief is not None and existing.get("brief") != brief:
            existing["brief"] = brief
            changed = True
        cfg = _normalise_config(resolved_config)
        if cfg is not None and existing.get("resolved_config") != cfg:
            existing["resolved_config"] = cfg
            changed = True
        if changed:
            existing["updated_at"] = now
            atomic_write_json(manifest_path(world_dir), existing)
        return existing

    folder_id = os.path.basename(os.path.abspath(world_dir))
    data: Dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "id": world_id or folder_id or new_world_id(),
        "name": name or (f"World {seed}" if seed is not None else "Untitled World"),
        "seed": seed,
        # ``None`` means "do not update" for an existing manifest.  Only a
        # newly adopted legacy world needs the balanced fallback.
        "preset": preset or "balanced",
        "created_at": now,
        "updated_at": now,
        "active_revision": None,
        "revisions": [],
        "project_status": project_status or "completed",
        "brief": brief,
        "resolved_config": _normalise_config(resolved_config),
        "is_favorite": False,
        "tags": [],
        "notes": "",
    }
    atomic_write_json(manifest_path(world_dir), data)
    return data


def _next_revision_id(manifest: Dict[str, Any]) -> str:
    nums = []
    for rev in manifest.get("revisions", []):
        match = re.fullmatch(r"r(\d+)", str(rev.get("id", "")))
        if match:
            nums.append(int(match.group(1)))
    return f"r{(max(nums, default=0) + 1):04d}"


def record_revision(world_dir: str, *, kind: str, label: str = "",
                    resolved_config: Any = None, brief: Optional[Dict[str, Any]] = None,
                    extra: Optional[Dict[str, Any]] = None,
                    files: Iterable[str] = AUTHORITATIVE_FILES) -> Dict[str, Any]:
    """Capture an immutable, replayable revision of the active world data."""
    manifest = ensure_manifest(world_dir, resolved_config=resolved_config,
                               brief=brief)
    revision_id = _next_revision_id(manifest)
    revision_dir = os.path.join(world_dir, REVISION_DIR, revision_id)
    os.makedirs(revision_dir, exist_ok=False)

    captured = []
    for filename in files:
        source = os.path.join(world_dir, filename)
        if not os.path.isfile(source):
            continue
        target = os.path.join(revision_dir, filename)
        with open(source, "rb") as src, open(target, "wb") as dst:
            while True:
                chunk = src.read(1024 * 1024)
                if not chunk:
                    break
                dst.write(chunk)
        captured.append(filename)

    now = utc_timestamp()
    record: Dict[str, Any] = {
        "id": revision_id,
        "parent": manifest.get("active_revision"),
        "kind": kind,
        "label": label or kind.replace("_", " ").title(),
        "created_at": now,
        "files": captured,
    }
    metadata = dict(extra or {})
    health = read_json(os.path.join(world_dir, "simulation_health.json"), {}) or {}
    if isinstance(health, dict) and isinstance(health.get("score"), (int, float)):
        # A health report can remain current while the author edits lore or
        # creates a checkpoint. Only simulation-producing revisions own its
        # before/after delta and repair outcomes.
        comparison = (health.get("comparison") or {}
                      if kind in {"sculpt", "restore"} else {})
        metadata["simulation_health"] = {
            "score": int(health["score"]),
            "status": health.get("status", "unknown"),
            "counts": dict(health.get("counts") or {}),
            "score_delta": comparison.get("score_delta"),
            "resolved": len(comparison.get("resolved") or []),
            "introduced": len(comparison.get("introduced") or []),
            "attempted_repairs": list(comparison.get("attempted_repairs") or []),
        }
    if metadata:
        record["metadata"] = metadata
    atomic_write_json(os.path.join(revision_dir, "revision.json"), record)

    manifest.setdefault("revisions", []).append(record)
    manifest["active_revision"] = revision_id
    manifest["updated_at"] = now
    cfg = _normalise_config(resolved_config)
    if cfg is not None:
        manifest["resolved_config"] = cfg
    if brief is not None:
        manifest["brief"] = brief
    atomic_write_json(manifest_path(world_dir), manifest)
    return record


def restore_revision_files(world_dir: str, revision_id: str) -> Dict[str, Any]:
    """Restore one revision's authoritative files into the active working copy.

    Rendered artifacts are intentionally excluded; callers should re-run the
    simulator after this copy.  Each replacement is atomic, and the revision
    identifier is strictly validated so it cannot escape the project folder.
    """
    if not re.fullmatch(r"r\d{4,}", str(revision_id)):
        raise ValueError("Invalid revision identifier")
    manifest = load_manifest(world_dir)
    if not manifest:
        raise FileNotFoundError("World has no revision manifest")
    record = next((item for item in manifest.get("revisions", [])
                   if item.get("id") == revision_id), None)
    if not record:
        raise FileNotFoundError(f"Revision {revision_id} does not exist")
    revision_dir = os.path.join(world_dir, REVISION_DIR, revision_id)
    restored = []
    captured = {name for name in record.get("files", [])
                if name in AUTHORITATIVE_FILES}
    # Absence is part of a snapshot.  For example, restoring the initial
    # generation must remove terrain overrides that were authored later.
    for filename in AUTHORITATIVE_FILES:
        active = os.path.join(world_dir, filename)
        if filename not in captured and os.path.isfile(active):
            os.unlink(active)
    for filename in record.get("files", []):
        if filename not in AUTHORITATIVE_FILES:
            continue
        source = os.path.join(revision_dir, filename)
        if not os.path.isfile(source):
            continue
        fd, tmp = tempfile.mkstemp(prefix=".restore-", dir=world_dir)
        os.close(fd)
        try:
            shutil.copyfile(source, tmp)
            os.replace(tmp, os.path.join(world_dir, filename))
        except Exception:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise
        restored.append(filename)
    return {"revision": record, "files": restored}


def update_manifest(world_dir: str, updates: Dict[str, Any]) -> Dict[str, Any]:
    manifest = ensure_manifest(world_dir)
    # Unlisted keys are dropped rather than written, so a typo cannot invent a
    # manifest field that later code half-believes in. Anything genuinely new
    # has to be added here on purpose.
    allowed = {"name", "is_favorite", "tags", "notes", "brief",
               "resolved_config", "active_revision", "health", "project_status",
               "interrupted_job", "example_world"}
    for key, value in updates.items():
        if key in allowed:
            manifest[key] = value
    manifest["updated_at"] = utc_timestamp()
    atomic_write_json(manifest_path(world_dir), manifest)
    return manifest
