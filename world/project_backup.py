"""Lossless CartoVox project backup and safe round-trip import."""

from __future__ import annotations

import json
import io
import hashlib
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
from .windows_safe import remove_tree, replace_file


BACKUP_SCHEMA_VERSION = 1
BACKUP_FILENAME = "project_backup.cartovox"
MAX_FILES = 100_000
MAX_COMPRESSED_BYTES = 20 * 1024 * 1024 * 1024
MAX_UNCOMPRESSED_BYTES = 40 * 1024 * 1024 * 1024
REQUIRED = {"world.json", "world_summary.json", "world_data.npz"}


#: Render Studio bundles are derived output, not project state. A single 16K
#: bundle is hundreds of megabytes across three hundred files, and its manifest
#: records exactly what produced it, so the render can be rebuilt from the
#: world rather than carried around with it.
DERIVED_DIRS = {"renders"}


def _world_files(world_dir: str, *, include_cache: bool = False, include_vtt_exports: bool = True, compact: bool = False):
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
            and not (not include_cache and root == world_dir and name in DERIVED_DIRS))
        for filename in sorted(files):
            if filename == BACKUP_FILENAME or filename.startswith(".tmp-"):
                continue
            source = os.path.join(root, filename)
            relative = os.path.relpath(source, world_dir).replace(os.sep, "/")
            if not include_vtt_exports and re.fullmatch(r"exports/\.vtt-map-[^/]+\.zip", relative):
                continue
            if compact:
                from .storage import classify_path
                if classify_path(relative) == "derived_cache":
                    continue
            if not include_cache and is_rebuildable_scaled_cache_path(relative):
                continue
            if backup_excludes(relative, include_cache=include_cache):
                continue
            if os.path.isfile(source) and not os.path.islink(source):
                yield source, relative


def export_project_backup(world_dir: str, *,
                          include_cache: bool = False, output_path: str | None = None,
                          include_vtt_exports: bool = True, compact: bool = False) -> str:
    """Package committed world and linked scenes under ordered snapshot locks."""
    from .scene_library_lock import library_lock
    folder = Path(world_dir).resolve()
    if folder.parent.name == 'worlds':
        # Scene enumeration, nested graph and archive bytes need one namespace
        # snapshot; a linked scene cannot be trashed halfway through its copy.
        with library_lock(folder.parent.parent / 'scenes'):
            return _export_project_backup(world_dir, include_cache=include_cache, output_path=output_path, include_vtt_exports=include_vtt_exports, compact=compact)
    return _export_project_backup(world_dir, include_cache=include_cache, output_path=output_path, include_vtt_exports=include_vtt_exports, compact=compact)


@document_snapshot
def _export_project_backup(world_dir: str, *, include_cache: bool = False,
                           output_path: str | None = None,
                           include_vtt_exports: bool = True, compact: bool = False) -> str:
    """Package the complete committed project, including author state."""
    manifest = load_manifest(world_dir)
    if not manifest or not manifest.get("active_revision"):
        raise ValueError("Only a committed world can be backed up")
    output = output_path or os.path.join(world_dir, BACKUP_FILENAME)
    fd, temporary = tempfile.mkstemp(prefix=".tmp-cartovox-", suffix=".cartovox",
                                     dir=os.path.dirname(os.path.abspath(output)))
    os.close(fd)
    metadata = {
        "schema_version": BACKUP_SCHEMA_VERSION,
        "format": "cartovox-project-backup",
        "created_at": int(time.time()),
        "source_world_id": manifest.get("id") or os.path.basename(world_dir),
        "source_revision": manifest.get("active_revision"),
        "project_name": manifest.get("name"),
        "includes_display_cache": bool(include_cache and not compact),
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
            total = count = 0
            for source, relative in _world_files(
                    world_dir, include_cache=include_cache, include_vtt_exports=include_vtt_exports, compact=compact):
                if relative.startswith('linked_scenes/'):
                    raise ValueError('The linked_scenes backup namespace is reserved')
                total += os.path.getsize(source)
                count += 1
                if total > MAX_UNCOMPRESSED_BYTES or count > MAX_FILES:
                    raise ValueError('Project backup exceeds 40 GB expanded or 100,000 files')
                archive.write(source, f"project/{relative}")
            for folder, name in linked:
                packed = scenes.export_folder(folder)
                with zipfile.ZipFile(io.BytesIO(packed)) as scene_archive:
                    expanded = sum(info.file_size for info in scene_archive.infolist())
                total += len(packed) + expanded
                count += 1
                if total > MAX_UNCOMPRESSED_BYTES or count > MAX_FILES:
                    raise ValueError('Project backup exceeds 40 GB expanded or 100,000 files')
                archive.writestr('project/linked_scenes/' + name, packed)
        if os.path.getsize(temporary) > MAX_COMPRESSED_BYTES:
            raise ValueError('Project backup exceeds the 20 GiB import limit; remove unneeded exports or display cache first')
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


def pack_located_folder(stream, length: int, target, world_id: str) -> None:
    """Turn a picked directory into a backup without trusting a local path.

    The browser sends a one-line inventory followed by File blobs in that
    order. Bound both the inventory and each read. The regular backup reader
    handles extraction, scene locks, validation and atomic publication.
    """
    from .world_ids import is_world_id
    if not is_world_id(world_id):
        raise ValueError("Invalid world ID")
    line = stream.readline(min(length, 16 * 1024 * 1024))
    if not line.endswith(b"\n"):
        raise ValueError("Invalid folder inventory")
    files = json.loads(line)
    if not isinstance(files, list) or len(files) > MAX_FILES:
        raise ValueError("Invalid folder inventory")
    remaining = length - len(line)
    seen = set()
    with zipfile.ZipFile(target, "w") as archive:
        archive.writestr("atlas-project.json", json.dumps({
            "format": "cartovox-project-backup", "source_world_id": world_id,
        }))
        for entry in files:
            if not isinstance(entry, list) or len(entry) != 2:
                raise ValueError("Invalid folder entry")
            name, size = entry
            if (not isinstance(name, str) or any(c in name for c in "\0\\:")
                    or any(part in ("", ".", "..") for part in name.split("/"))
                    or name.casefold() in seen or type(size) is not int or not 0 <= size <= remaining):
                raise ValueError("Invalid folder entry")
            # ZIP member names have a 16-bit byte length, including the prefix.
            if len(("project/" + name).encode("utf-8")) > 65535:
                raise ValueError("Invalid folder entry")
            seen.add(name.casefold())
            remaining -= size
            member = zipfile.ZipInfo("project/" + name)
            member.file_size = size
            with archive.open(member, "w") as out:
                while size:
                    chunk = stream.read(min(size, 1024 * 1024))
                    if not chunk:
                        raise ValueError("Incomplete folder upload")
                    out.write(chunk)
                    size -= len(chunk)
        if remaining or not {"project/" + name for name in REQUIRED}.issubset(archive.namelist()):
            raise ValueError("Incomplete world folder")
        with archive.open("project/world.json") as source:
            manifest = json.load(source)
            if not isinstance(manifest, dict) or manifest.get("id") != world_id:
                raise ValueError("This is a different world")


@document_snapshot
def import_project_backup(archive_path: str, worlds_dir: str, *,
                          manifest_updates: Dict[str, Any] | None = None,
                          restore_id: str | None = None) -> Dict[str, Any]:
    from .scene_library_lock import library_lock
    # Recovery must never mistake a live prepare/publish transaction for an
    # abandoned one. Keep its lock until the world rename commits its scenes.
    with library_lock(Path(worlds_dir).resolve().parent / 'scenes'):
        return _import_project_backup(archive_path, worlds_dir, manifest_updates=manifest_updates,
                                      restore_id=restore_id)


def _import_project_backup(archive_path: str, worlds_dir: str, *,
                           manifest_updates: Dict[str, Any] | None = None,
                           restore_id: str | None = None,
                           _from_atlas: bool = False) -> Dict[str, Any]:
    """Validate and import a backup under a fresh non-colliding world ID.

    ``restore_id`` instead puts an archived world back as itself: in its own
    free folder, under its own name, beside the scenes the library still
    holds for it (world/world_collection.py).
    """
    from .world_scene_import import recover
    recover(Path(worlds_dir).resolve().parent/'scenes')
    if not zipfile.is_zipfile(archive_path):
        raise ValueError("That file is not a CartoVox project backup")
    with zipfile.ZipFile(archive_path) as archive:
        if 'atlas-project.json' not in archive.namelist() and not _from_atlas:
            return _import_atlas_project(archive, worlds_dir, manifest_updates)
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
                raise ValueError("Project backup expands beyond the 40 GB safety limit")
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
            if restore_id:
                world_id = restore_id
                if os.path.lexists(os.path.join(worlds_dir, world_id)):
                    raise ValueError("The original world folder is occupied; no existing data was overwritten")
            else:
                manifest["name"] = f"{manifest.get('name') or 'Imported world'} (Imported)"
                # The folder is named for the world as the Library will list it.
                world_id = new_world_id(manifest["name"])
                while os.path.exists(os.path.join(worlds_dir, world_id)):
                    world_id = new_world_id(manifest["name"])
            destination = os.path.join(worlds_dir, world_id)
            if restore_id:
                # A restored world comes back byte for byte: its last edit
                # stays its last edit. The caller passes only what the author
                # changed while it was archived.
                if manifest.get("id") != world_id:
                    manifest["id"] = world_id
                    atomic_write_json(manifest_path, manifest)
            else:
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
                projects = regional.get("projects") or []
                if any(project.get("parent_world_id") != world_id for project in projects):
                    for project in projects:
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
                    raise ValueError('World and scenes expand beyond the 40 GB safety limit')
            if linked and restore_id:
                _keep_scene_copies(Path(temporary), linked)
            elif linked:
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
                remove_tree(Path(temporary)/'linked_scenes')
                world_scene_import.publish(ready,scene_root,imported_scene_ids)
            replace_file(temporary, destination)
            if linked and not restore_id:
                world_scene_import.recover(scene_root)
        except Exception:
            from .world_scene_import import recover
            recover(scene_root)
            shutil.rmtree(temporary, ignore_errors=True)
            raise
    return {"world_id": world_id, "metadata": metadata,
            "scene_ids": imported_scene_ids}


def _keep_scene_copies(folder: Path, linked) -> None:
    """A restored world's scenes are still in the scene library, as they were.

    The copies packed with it stay in the world as content-addressed recovery
    files, so a scene changed or removed while the world was archived is never
    lost, and a second restore of the same bytes adds nothing.
    """
    target = folder / 'snapshots' / 'collection-scenes'
    target.mkdir(parents=True, exist_ok=True)
    for name in linked:
        packed = folder / 'linked_scenes' / name
        with packed.open('rb') as stream:
            digest = hashlib.file_digest(stream, 'sha256').hexdigest()
        kept = target / f"{name.removesuffix('.atlas-scene')}-{digest}.atlas-scene"
        if not kept.exists():
            replace_file(packed, kept)
    remove_tree(folder / 'linked_scenes')


def _import_atlas_project(archive, worlds_dir, manifest_updates):
    """Recover only the checksummed original project, never interpret VTT edits as simulation."""
    from .atlas_vtt_import import safe_path
    try:
        info = archive.getinfo('manifest.json')
        if info.file_size > 64 * 1024 * 1024:
            raise ValueError('Atlas manifest exceeds 64 MiB')
        manifest = json.loads(archive.read(info))
        candidates = [row for row in manifest.get('files', []) if isinstance(row, dict)
            and row.get('role') == 'note-attachment'
            and str(row.get('vaultPath', '')).endswith('/cartovox-project.cartovox')]
        if len(candidates) != 1:
            raise ValueError('This collection has no original CartoVox project. Import its editable maps through Scene Studio instead.')
        record = candidates[0]
        if not safe_path(record['vaultPath']):
            raise ValueError('Unsafe Atlas project path')
        name = 'files/' + record['vaultPath']
        if archive.namelist().count(name) != 1:
            raise ValueError('The Atlas original project is missing or duplicated')
        info = archive.getinfo(name)
        if info.file_size > MAX_UNCOMPRESSED_BYTES or info.flag_bits & 1 or stat.S_ISLNK(info.external_attr >> 16):
            raise ValueError('Invalid Atlas project attachment')
        fd, temporary = tempfile.mkstemp(prefix='.atlas-project-', suffix='.cartovox', dir=worlds_dir)
        try:
            digest = hashlib.sha256()
            with os.fdopen(fd, 'wb') as target, archive.open(info) as source:
                while chunk := source.read(1024 * 1024):
                    digest.update(chunk); target.write(chunk)
            if not record.get('sha256') or digest.hexdigest() != record['sha256']:
                raise ValueError('The original CartoVox project does not match its checksum')
            return _import_project_backup(temporary, worlds_dir,
                manifest_updates=manifest_updates, _from_atlas=True)
        finally:
            os.unlink(temporary)
    except (KeyError, TypeError, AttributeError, json.JSONDecodeError) as exc:
        raise ValueError('That file is not a complete CartoVox backup or an Atlas collection with an original project') from exc
