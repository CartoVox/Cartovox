"""Lossless CartoVox project backup and safe round-trip import."""

from __future__ import annotations

import json
import os
import posixpath
import re
import shutil
import stat
import tempfile
import time
import zipfile
from pathlib import Path
from typing import Any, Dict

from .manifest import atomic_write_json, load_manifest, new_world_id
from .map_documents import synchronized as document_snapshot
from .windows_safe import replace_file


BACKUP_SCHEMA_VERSION = 1
BACKUP_FILENAME = "project_backup.cartovox"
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

    Scaled display sheets, derived style images, generated Compendium pages, job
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


def export_project_backup(world_dir: str, *,
                          include_cache: bool = False) -> str:
    """Package committed world and linked scenes under ordered snapshot locks."""
    from .scene_library_lock import library_lock
    folder = Path(world_dir).resolve()
    if folder.parent.name == 'worlds':
        # Scene enumeration, nested graph and archive bytes need one namespace
        # snapshot; a linked scene cannot be trashed halfway through its copy.
        with library_lock(folder.parent.parent / 'scenes'):
            return _export_project_backup(world_dir, include_cache=include_cache)
    return _export_project_backup(world_dir, include_cache=include_cache)


@document_snapshot
def _export_project_backup(world_dir: str, *, include_cache: bool = False) -> str:
    """Package the complete committed project, including author state."""
    manifest = load_manifest(world_dir)
    if not manifest or not manifest.get("active_revision"):
        raise ValueError("Only a committed world can be backed up")
    output = os.path.join(world_dir, BACKUP_FILENAME)
    fd, temporary = tempfile.mkstemp(prefix=".tmp-cartovox-", suffix=".cartovox",
                                     dir=world_dir)
    os.close(fd)
    metadata = {
        "schema_version": BACKUP_SCHEMA_VERSION,
        "format": "cartovox-project-backup",
        "created_at": int(time.time()),
        "source_world_id": manifest.get("id") or os.path.basename(world_dir),
        "source_revision": manifest.get("active_revision"),
        "project_name": manifest.get("name"),
        "includes_display_cache": bool(include_cache),
        "cache_note": ("Display cache is rebuilt automatically after "
                       "import; it is omitted unless requested."),
    }
    # Scenes remain independent projects on disk, but a world backup includes
    # every active scene explicitly linked to this exact world identity, and
    # every scene nested beneath one of those: a tavern inside a linked village
    # travels with the village. A nested scene linked to another world travels
    # too (``other_world_scenes``), so the tree comes back whole; on import it
    # is linked to that world again when the library holds it.
    from . import scene_projects as scenes
    linked = []
    descendants = []
    elsewhere = []
    world_path = Path(world_dir).resolve()
    scene_root = world_path.parent.parent / 'scenes'
    if world_path.parent.name == 'worlds' and scene_root.is_dir():
        if scene_root.is_symlink():
            raise ValueError('Scene library must not be a symbolic link')
        from .world_scene_import import recover
        recover(scene_root)
        rows = {}
        for folder in sorted(scene_root.glob('scene_*')):
            rows[folder.name] = (folder, scenes.metadata(folder))
        included = set()
        for name, (_folder, item) in rows.items():
            link = item.get('link') or {}
            if link.get('world_id') == metadata['source_world_id'] and link.get('world_created_at') == manifest.get('created_at'):
                included.add(name)
        from .scene_hierarchy import parent_of
        items = {name: item for name, (_folder, item) in rows.items()}
        grew = True
        while grew:
            grew = False
            for name, item in items.items():
                if name in included:
                    continue
                # parent_of checks the reference's creation time as well as
                # its id; metadata carries no id of its own (the folder is it).
                if parent_of(item, items) is not None and item['parent']['id'] in included:
                    included.add(name)
                    (elsewhere if item.get('link') else descendants).append(name + '.atlas-scene')
                    grew = True
        linked = [(rows[name][0], name + '.atlas-scene') for name in sorted(included)]
    metadata['linked_scenes'] = [name for _, name in linked]
    metadata['descendant_scenes'] = sorted(descendants)
    metadata['other_world_scenes'] = sorted(elsewhere)
    try:
        with zipfile.ZipFile(temporary, "w", zipfile.ZIP_DEFLATED,
                             compresslevel=6, allowZip64=True) as archive:
            archive.writestr("atlas-project.json",
                             json.dumps(metadata, indent=2, ensure_ascii=False) + "\n")
            from .free_reader import build as build_reader, FILENAME
            archive.writestr(FILENAME, build_reader())
            for source, relative in _world_files(
                    world_dir, include_cache=include_cache):
                if relative.startswith('linked_scenes/'):
                    raise ValueError('The linked_scenes backup namespace is reserved')
                archive.write(source, f"project/{relative}")
            for folder, name in linked:
                archive.writestr('project/linked_scenes/' + name, scenes.export_folder(folder))
        replace_file(temporary, output)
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


@document_snapshot
def import_project_backup(archive_path: str, worlds_dir: str, *,
                          manifest_updates: Dict[str, Any] | None = None) -> Dict[str, Any]:
    from .scene_library_lock import library_lock
    # Recovery must never mistake a live prepare/publish transaction for an
    # abandoned one. Keep its lock until the world rename commits its scenes.
    with library_lock(Path(worlds_dir).resolve().parent / 'scenes'):
        return _import_project_backup(archive_path, worlds_dir, manifest_updates=manifest_updates)


def _import_project_backup(archive_path: str, worlds_dir: str, *,
                           manifest_updates: Dict[str, Any] | None = None) -> Dict[str, Any]:
    """Validate and import a backup under a fresh non-colliding world ID."""
    from .world_scene_import import recover
    recover(Path(worlds_dir).resolve().parent/'scenes')
    if not zipfile.is_zipfile(archive_path):
        raise ValueError("That file is not a CartoVox project backup")
    with zipfile.ZipFile(archive_path) as archive:
        try:
            metadata = json.loads(archive.read("atlas-project.json").decode("utf-8"))
        except (KeyError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ValueError("Project backup metadata is missing or invalid") from exc
        if metadata.get("format") != "cartovox-project-backup":
            raise ValueError("That archive is not a CartoVox project backup")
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

        temporary = tempfile.mkdtemp(prefix=".import-", dir=worlds_dir)
        world_id = destination = None
        imported_scene_ids = []
        scene_root = Path(worlds_dir).resolve().parent / 'scenes'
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
            manifest["name"] = f"{manifest.get('name') or 'Imported world'} (Imported)"
            # The folder is named for the world as the Library will list it.
            world_id = new_world_id(manifest["name"])
            while os.path.exists(os.path.join(worlds_dir, world_id)):
                world_id = new_world_id(manifest["name"])
            destination = os.path.join(worlds_dir, world_id)
            manifest["id"] = world_id
            manifest["updated_at"] = int(time.time())
            manifest["project_status"] = "completed"
            atomic_write_json(manifest_path, manifest)
            if manifest_updates:
                from .manifest import update_manifest
                update_manifest(temporary, manifest_updates)

            regional_path = os.path.join(temporary, "regional_projects.json")
            if os.path.isfile(regional_path):
                with open(regional_path, "r", encoding="utf-8") as handle:
                    regional = json.load(handle)
                for project in regional.get("projects") or []:
                    project["parent_world_id"] = world_id
                atomic_write_json(regional_path, regional)
            linked = metadata.get('linked_scenes', [])
            if (not isinstance(linked, list) or len(linked) > 100
                    or any(not isinstance(name, str) or not re.fullmatch(r'scene_[0-9a-f]{32}\.atlas-scene', name) for name in linked)
                    or len(set(linked)) != len(linked)):
                raise ValueError('Invalid linked scene inventory')
            actual = {relative for _, relative in members if relative.startswith('linked_scenes/')}
            if actual != {'linked_scenes/' + name for name in linked}:
                raise ValueError('Linked scene backup inventory is incomplete')
            descendants = metadata.get('descendant_scenes', [])
            if (not isinstance(descendants, list)
                    or any(not isinstance(name, str) or name not in linked for name in descendants)
                    or len(set(descendants)) != len(descendants)):
                raise ValueError('Invalid nested scene inventory')
            others = metadata.get('other_world_scenes', [])
            if (not isinstance(others, list)
                    or any(not isinstance(name, str) or name not in linked or name in descendants for name in others)
                    or len(set(others)) != len(others)):
                raise ValueError('Invalid other-world scene inventory')
            nested = {name.removesuffix('.atlas-scene') for name in descendants}
            elsewhere = {name.removesuffix('.atlas-scene') for name in others}
            from . import scene_projects as scenes
            expanded = total
            for name in linked:
                packed = Path(temporary) / 'linked_scenes' / name
                if packed.stat().st_size > scenes.MAX_ARCHIVE:
                    raise ValueError('Embedded scene exceeds the scene backup size limit')
                with zipfile.ZipFile(packed) as scene_archive:
                    expanded += sum(info.file_size for info in scene_archive.infolist())
                if expanded > MAX_UNCOMPRESSED_BYTES:
                    raise ValueError('World and scenes expand beyond the 8 GB safety limit')
            if linked:
                from . import scene_tree, scene_hierarchy, world_scene_import
                payloads, originals = {}, {}
                for name in linked:
                    packed=Path(temporary)/'linked_scenes'/name
                    original, _, _=scene_tree.inspect_scene(packed.read_bytes())
                    identifier=name.removesuffix('.atlas-scene')
                    if not isinstance(original,dict) or original.get('id')!=identifier:
                        raise ValueError('Embedded scene identity does not match its inventory')
                    scene_hierarchy.reference(original)
                    original['parent']=scene_hierarchy.clean(original.get('parent'))
                    originals[identifier]=original;payloads[identifier]=packed
                for identifier in nested:
                    # Only an unlinked scene under a scene in this same backup
                    # may come in without a link of its own.
                    if (originals[identifier].get('link')
                            or scene_hierarchy.parent_of(originals[identifier], originals) is None):
                        raise ValueError('A nested scene must sit under a scene in the same backup')
                for identifier in elsewhere:
                    # Likewise a scene linked to another world: it must really
                    # be linked elsewhere, and sit under a scene in the backup.
                    link = originals[identifier].get('link') or {}
                    if (not link or (link.get('world_id') == metadata.get('source_world_id')
                                     and link.get('world_created_at') == manifest.get('created_at'))
                            or scene_hierarchy.parent_of(originals[identifier], originals) is None):
                        raise ValueError('A scene linked to another world must sit under a scene in the same backup')
                ready, imported_scene_ids=world_scene_import.prepare(scene_root,Path(temporary),manifest,
                    metadata.get('source_world_id'),payloads,originals,nested=nested,elsewhere=elsewhere)
                shutil.rmtree(Path(temporary)/'linked_scenes')
                world_scene_import.publish(ready,scene_root,imported_scene_ids)
            replace_file(temporary, destination)
            if linked:
                world_scene_import.recover(scene_root)
        except Exception:
            from .world_scene_import import recover
            recover(scene_root)
            shutil.rmtree(temporary, ignore_errors=True)
            raise
    return {"world_id": world_id, "metadata": metadata,
            "scene_ids": imported_scene_ids}
