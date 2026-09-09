"""Lossless Atlas project backup and safe round-trip import."""

from __future__ import annotations

import json
import os
import posixpath
import shutil
import stat
import tempfile
import time
import zipfile
from typing import Any, Dict

from .manifest import atomic_write_json, load_manifest, new_world_id
from .map_documents import synchronized as document_snapshot


BACKUP_SCHEMA_VERSION = 1
BACKUP_FILENAME = "project_backup.atlas"
MAX_FILES = 20_000
MAX_UNCOMPRESSED_BYTES = 8 * 1024 * 1024 * 1024
REQUIRED = {"world.json", "world_summary.json", "world_data.npz"}


#: Render Studio bundles are derived output, not project state. A single 16K
#: bundle is hundreds of megabytes across three hundred files, and its manifest
#: records exactly what produced it, so the render can be rebuilt from the
#: world rather than carried around with it.
DERIVED_DIRS = {"renders"}


def _world_files(world_dir: str, *, include_cache: bool = False):
    """Yield backup members; regenerable display cache stays out by default.

    Scaled display sheets, derived style images, generated Codex pages, job
    checkpoints, and render previews are rebuilt automatically when a view
    asks for them, so a portable backup carries only the project itself
    unless the author explicitly asks for the cache too.
    """
    from .storage import backup_excludes
    from .upsample import is_rebuildable_scaled_cache_path

    for root, directories, files in os.walk(world_dir):
        directories[:] = sorted(
            name for name in directories
            if not name.startswith(".tmp")
            and not (root == world_dir and name in DERIVED_DIRS))
        for filename in sorted(files):
            if filename == BACKUP_FILENAME or filename.startswith(".tmp-"):
                continue
            source = os.path.join(root, filename)
            relative = os.path.relpath(source, world_dir).replace(os.sep, "/")
            if not include_cache and is_rebuildable_scaled_cache_path(relative):
                continue
            if backup_excludes(relative, include_cache=include_cache):
                continue
            if os.path.isfile(source) and not os.path.islink(source):
                yield source, relative


@document_snapshot
def export_project_backup(world_dir: str, *,
                          include_cache: bool = False) -> str:
    """Package the complete committed project, including author state."""
    manifest = load_manifest(world_dir)
    if not manifest or not manifest.get("active_revision"):
        raise ValueError("Only a committed world can be backed up")
    output = os.path.join(world_dir, BACKUP_FILENAME)
    fd, temporary = tempfile.mkstemp(prefix=".tmp-atlas-", suffix=".atlas",
                                     dir=world_dir)
    os.close(fd)
    metadata = {
        "schema_version": BACKUP_SCHEMA_VERSION,
        "format": "atlas-project-backup",
        "created_at": int(time.time()),
        "source_world_id": manifest.get("id") or os.path.basename(world_dir),
        "source_revision": manifest.get("active_revision"),
        "project_name": manifest.get("name"),
        "includes_display_cache": bool(include_cache),
        "cache_note": ("Display cache is rebuilt automatically after "
                       "import; it is omitted unless requested."),
    }
    try:
        with zipfile.ZipFile(temporary, "w", zipfile.ZIP_DEFLATED,
                             compresslevel=6, allowZip64=True) as archive:
            archive.writestr("atlas-project.json",
                             json.dumps(metadata, indent=2, ensure_ascii=False) + "\n")
            for source, relative in _world_files(
                    world_dir, include_cache=include_cache):
                archive.write(source, f"project/{relative}")
        os.replace(temporary, output)
    except Exception:
        try:
            os.unlink(temporary)
        except OSError:
            pass
        raise
    return output


def _safe_member(info: zipfile.ZipInfo) -> str | None:
    name = info.filename.replace("\\", "/")
    if name == "atlas-project.json":
        return None
    if not name.startswith("project/") or name.endswith("/"):
        return None
    relative = posixpath.normpath(name[len("project/"):])
    if relative in {"", "."} or relative.startswith("../") or posixpath.isabs(relative):
        raise ValueError("Project backup contains an unsafe path")
    mode = (info.external_attr >> 16) & 0xFFFF
    if stat.S_ISLNK(mode):
        raise ValueError("Project backup contains a symbolic link")
    return relative


def import_project_backup(archive_path: str, worlds_dir: str) -> Dict[str, Any]:
    """Validate and import a backup under a fresh non-colliding world ID."""
    if not zipfile.is_zipfile(archive_path):
        raise ValueError("That file is not an Atlas project backup")
    with zipfile.ZipFile(archive_path) as archive:
        try:
            metadata = json.loads(archive.read("atlas-project.json").decode("utf-8"))
        except (KeyError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ValueError("Project backup metadata is missing or invalid") from exc
        if metadata.get("format") != "atlas-project-backup":
            raise ValueError("That archive is not an Atlas project backup")
        members = []
        seen = set()
        total = 0
        for info in archive.infolist():
            relative = _safe_member(info)
            if relative is None:
                continue
            if relative in seen:
                raise ValueError("Project backup contains duplicate file paths")
            seen.add(relative)
            total += int(info.file_size)
            if total > MAX_UNCOMPRESSED_BYTES:
                raise ValueError("Project backup expands beyond the 8 GB safety limit")
            members.append((info, relative))
            if len(members) > MAX_FILES:
                raise ValueError("Project backup contains too many files")
        available = {relative for _info, relative in members}
        missing = sorted(REQUIRED - available)
        if missing:
            raise ValueError("Project backup is incomplete: missing " + ", ".join(missing))

        world_id = new_world_id()
        while os.path.exists(os.path.join(worlds_dir, world_id)):
            world_id = new_world_id()
        temporary = tempfile.mkdtemp(prefix=".import-", dir=worlds_dir)
        destination = os.path.join(worlds_dir, world_id)
        try:
            for info, relative in members:
                target = os.path.realpath(os.path.join(temporary, *relative.split("/")))
                if not target.startswith(os.path.realpath(temporary) + os.sep):
                    raise ValueError("Project backup contains an unsafe path")
                os.makedirs(os.path.dirname(target), exist_ok=True)
                with archive.open(info) as source, open(target, "wb") as output:
                    shutil.copyfileobj(source, output, length=1024 * 1024)

            manifest_path = os.path.join(temporary, "world.json")
            with open(manifest_path, "r", encoding="utf-8") as handle:
                manifest = json.load(handle)
            manifest["id"] = world_id
            manifest["name"] = f"{manifest.get('name') or 'Imported world'} (Imported)"
            manifest["updated_at"] = int(time.time())
            manifest["project_status"] = "completed"
            atomic_write_json(manifest_path, manifest)

            regional_path = os.path.join(temporary, "regional_projects.json")
            if os.path.isfile(regional_path):
                with open(regional_path, "r", encoding="utf-8") as handle:
                    regional = json.load(handle)
                for project in regional.get("projects") or []:
                    project["parent_world_id"] = world_id
                atomic_write_json(regional_path, regional)
            os.replace(temporary, destination)
        except Exception:
            shutil.rmtree(temporary, ignore_errors=True)
            raise
    return {"world_id": world_id, "metadata": metadata}
