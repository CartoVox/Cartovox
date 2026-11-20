"""The finished world a newcomer can look at before building one.

Why this exists
---------------

Until now there was no way to see what CartoVox produces without committing to
a build: a Quick world is a minute and a half, a full publication batch is
twenty-five, and the Library of someone who has just installed the app is
empty. The first thing a stranger saw was a form.

The example is a real project, not a screenshot and not a read-only fixture.
It is generated from a fixed recipe into the author's own library, so every
part of the app works on it -- open it, sculpt it, rename its realms, export
its plates, throw it away. Nothing downstream needs to know it was the example.

Shipped in the installer, built when it is not
-----------------------------------------------

An installer carries the example already built (:func:`bundled_archive`),
packed at build time by tools/build_example_world.py from exactly the world
the recipe below makes: "Build the example world" (80 seconds) became "Open
the example world" (a few seconds). Only what the first open needs ships --
the saved fields, records, lore and maps (:func:`pack_example`) -- and not the
caches, the revision history or the illustrated plates, which are drawn in
the background once it is in the Library. Measured on the epoch-198 example
(18 November 2026): 292 MB on disk built; 152 files of 101 MB packed into a
67 MB archive, against 134 MB with the plates.

A copy of CartoVox without the archive (a source checkout) still builds the
example from the recipe, at the cost below, started by the author, never
silently.
"""

from __future__ import annotations

import json
import os
import time
import zipfile
from typing import Any, Dict, Optional

from .manifest import atomic_write_json, load_manifest
from .windows_safe import replace_file


#: Marks the project as the generated example. It is an ordinary manifest key,
#: so a world keeps working normally if the author edits or renames it -- the
#: marker only stops the app offering to build a second one.
MANIFEST_KEY = "example_world"

#: The recipe, fixed so that every installation sees the same world and can be
#: talked about in support and documentation. Quick rather than Sketch because
#: the point of the example is the finished artefact: the illustrated plates,
#: the dossier and the Compendium are what a newcomer is being shown, and a Sketch
#: grid gives visibly blocky coastlines at plate scale. Draft plate finish
#: rather than publication because it is a third of the time for a sheet that
#: still reads as a published map at screen size.
RECIPE: Dict[str, Any] = {
    "seed": 20260914,
    "preset": "balanced",
    "tier": "quick",
    "atlas": True,
    "atlas_options": {"quality": "draft"},
}

#: Measured by building it from the Library of a sandbox Studio on macOS arm64,
#: Python 3.14.8, on the reference Mac below (generator epoch 180, the compiled
#: transport kernel): the job finished in **80.0 seconds** and the saved world
#: holds **274,822,166 bytes** for this exact recipe. Stated as a range because
#: a slower machine is the common case, and a number without a machine
#: attached is a promise rather than an estimate.
#: The upper bound is deliberately generous: being early is forgivable here,
#: being late is what makes someone think the app has hung.
COST: Dict[str, Any] = {
    "seconds": [80, 300],
    "bytes": [262 * 1024 * 1024, 305 * 1024 * 1024],
    "estimated_mb": 275,
    "text": ("about 80 seconds on an M5 Pro Mac, up to 5 minutes on slower machines, "
             "and about 275 MB of disk"),
    "measured_on": ("Apple M5 Pro MacBook Pro (18-core CPU, 48 GB memory, "
                    "macOS 27.0.1), 13 November 2026"),
}

#: What the fixed recipe actually names the world. Generation is deterministic,
#: so this seed always produces the same planet with the same name -- the world
#: is named by the simulation, exactly like every other project, and this is
#: only how the Create screen refers to it before one exists. It said
#: "Eldrebrenn" until Delta V5, "Ljosmearh" until the Delta V9 generator
#: (epoch 61), "Beinnorn" until Delta V16 and "Mearhoheim" until the 1.0
#: generator (epoch 198), each time long after the generator had changed
#: what the seed is called; tools/build_tour_why.py checks it against the
#: world it bakes the welcome's map from (web/tour/why.json), and the
#: first-run test holds the two to each other.
NAME = "Eofordal"


def _is_example(world_dir: str) -> bool:
    manifest = load_manifest(world_dir) or {}
    return bool(manifest.get(MANIFEST_KEY))


def find_example(worlds_root: str) -> Optional[str]:
    """Return the id of the generated example, or None.

    The marker is read from each manifest rather than from a remembered id, so
    moving a library between machines, or restoring one from a backup, still
    finds the example instead of offering to build a second copy.
    """
    root = os.path.realpath(str(worlds_root))
    try:
        names = sorted(os.listdir(root))
    except OSError:
        return None
    for name in names:
        candidate = os.path.join(root, name)
        if os.path.isdir(candidate) and _is_example(candidate):
            return name
    return None


def example_state(worlds_root: str, *, busy_world_ids=()) -> Dict[str, Any]:
    """Describe the example for the Create screen.

    ``busy_world_ids`` are the worlds a generation job currently owns. A world
    that is still being built exists on disk with an incomplete manifest, so
    presence alone cannot distinguish "ready" from "building".
    """
    world_id = find_example(worlds_root)
    if world_id is None:
        # ``bundled``: this copy ships the example built, so opening it
        # takes seconds rather than the build's ``cost``.
        return {"status": "absent", "world_id": None, "recipe": dict(RECIPE),
                "cost": dict(COST), "name": NAME, "bundled": bundled_archive() is not None}

    manifest = load_manifest(os.path.join(str(worlds_root), world_id)) or {}
    status = str(manifest.get("project_status") or "")
    building = world_id in set(busy_world_ids) or status in (
        "generating", "editing")
    ready = status == "completed" and bool(manifest.get("active_revision"))
    return {
        "status": "building" if building else "ready" if ready else "unusable",
        "world_id": world_id,
        "name": manifest.get("name") or NAME,
        "recipe": dict(RECIPE),
        "cost": dict(COST),
        # An abandoned or failed example is the author's to delete, exactly
        # like any other project. Saying so is better than silently offering
        # to build a second one beside it.
        "project_status": status or None,
    }


# ---------------------------------------------------------------------------
# The example that ships in the installer
# ---------------------------------------------------------------------------

#: Where an installer keeps the packed example (world/paths.resource_path).
BUNDLED_ARCHIVE = ("assets", "example-world", "example-world.zip")
#: The archive's own record: the folder name and world name it was packed
#: from, the generator epoch that built it and whether its plates came too.
ARCHIVE_RECORD = "example-world.json"
OPENING_MAP = "example-opening-map.png"
OPENING_FRAME = "example-opening-relief.png"
OPENING_READS = "example-opening-reads.json"
CATALOG_WORLD_ID = "__cartovox_packed_world_id__"
#: Storage categories (world/storage.py ``classify_path``) the archive
#: carries. Caches are drawn again on demand, revisions are history the
#: Library's copy starts afresh, and plates come only when asked for.
PACKED_CATEGORIES = frozenset({"canonical", "authored", "exports"})
#: Files the archive leaves out besides the caches: the plates' provenance
#: when the plates stay behind (it would vouch for sheets that are not
#: there), the build machine's edit-session claim, and the original's
#: collection card and kept-version record.
UNPACKED_FILES = frozenset({"atlas-provenance.json"})
#: Suffixes already compressed, stored as they are.
_STORED_SUFFIXES = (".npz", ".png", ".webp", ".jpg", ".jpeg", ".zip", ".gz")


def bundled_archive() -> Optional[str]:
    """The packed example this copy of CartoVox ships with, or None."""
    from .paths import resource_path
    path = str(resource_path(*BUNDLED_ARCHIVE))
    return path if os.path.isfile(path) else None


def _packed_files(world_dir: str, *, plates: bool):
    from .edit_session import FILENAME as SESSION_MARKER
    from .storage import scan_world
    from .version_update import RECORD_NAME
    from .world_collection import MARKER
    skip = UNPACKED_FILES | {MARKER, RECORD_NAME, SESSION_MARKER}
    if plates:
        skip = skip - {"atlas-provenance.json"}
    for entry in sorted(scan_world(world_dir), key=lambda row: row.relative):
        relative = entry.relative.replace(os.sep, "/")
        wanted = entry.category in PACKED_CATEGORIES or (plates and entry.category == "atlas_plates")
        if wanted and relative not in skip:
            yield relative


def _packed_catalog(world_dir: str, files: list[str]) -> dict:
    """Catalogue the shipped files. Build-only caches and omitted plates affect availability."""
    import shutil
    import tempfile
    from .map_catalog import build_map_catalog

    with tempfile.TemporaryDirectory(prefix="cartovox-example-catalog-") as staging:
        for relative in files:
            target = os.path.join(staging, relative)
            os.makedirs(os.path.dirname(target), exist_ok=True)
            shutil.copyfile(os.path.join(world_dir, relative), target)
        return build_map_catalog(CATALOG_WORLD_ID, staging, with_revisions=False)


def pack_example(world_dir: str, archive_path: str, *, plates: bool = False,
                 opening_map: bytes | None = None,
                 opening_frame: bytes | None = None,
                 opening_reads: Optional[dict] = None) -> Dict[str, Any]:
    """Pack a built example world into ``archive_path`` for an installer.

    Returns what went in: ``files``, ``bytes`` before packing and the
    archive's ``archive_bytes``. ``plates`` carries the drawn atlas plates
    and their provenance as well; without them the plates are drawn after
    the example is opened (:func:`install_example` leaves them missing, which
    the Atlas reads as not drawn yet, never as stale).
    """
    from .build_stamp import GENERATOR_EPOCH
    manifest = load_manifest(world_dir) or {}
    if not manifest.get(MANIFEST_KEY) or manifest.get("project_status") != "completed":
        raise ValueError("Only a finished example world can be packed")
    files = list(_packed_files(world_dir, plates=plates))
    os.makedirs(os.path.dirname(os.path.abspath(archive_path)), exist_ok=True)
    partial = archive_path + ".partial"
    total = 0
    with zipfile.ZipFile(partial, "w") as archive:
        record = {"world_id": os.path.basename(os.path.normpath(world_dir)),
                  "name": manifest.get("name") or NAME, "epoch": GENERATOR_EPOCH,
                  "recipe": dict(RECIPE), "plates": bool(plates)}
        if opening_map:
            from . import render_cache
            record["opening_renderer"] = render_cache.app_revision()
            archive.writestr(OPENING_MAP, opening_map, compress_type=zipfile.ZIP_STORED)
            if opening_frame:
                from .map_tiles import VERSION
                record["opening_tiles_version"] = VERSION
                archive.writestr(OPENING_FRAME, opening_frame, compress_type=zipfile.ZIP_STORED)
            reads = dict(opening_reads or {}, maps=_packed_catalog(world_dir, files))
            archive.writestr(OPENING_READS, json.dumps(reads), compress_type=zipfile.ZIP_DEFLATED)
        archive.writestr(ARCHIVE_RECORD, json.dumps(record, indent=1, sort_keys=True))
        for relative in files:
            path = os.path.join(world_dir, relative)
            total += os.path.getsize(path)
            stored = relative.lower().endswith(_STORED_SUFFIXES)
            archive.write(path, relative, compress_type=(
                zipfile.ZIP_STORED if stored else zipfile.ZIP_DEFLATED))
    replace_file(partial, archive_path)
    return {"files": len(files), "bytes": total,
            "archive_bytes": os.path.getsize(archive_path), "plates": bool(plates)}


def _safe_members(archive: zipfile.ZipFile):
    for member in archive.infolist():
        name = member.filename
        if name in (ARCHIVE_RECORD, OPENING_MAP, OPENING_FRAME, OPENING_READS) or member.is_dir():
            continue
        parts = name.split("/")
        if name.startswith("/") or "\\" in name or ".." in parts or ":" in parts[0]:
            raise ValueError(f"The example archive holds an unsafe path: {name}")
        yield member


def install_example(worlds_root: str, archive_path: Optional[str] = None) -> str:
    """Put the shipped example into the Library and return its world id.

    The archive is unpacked into a staging folder beside the library and
    moved into place whole, so a half-unpacked example never shows. It
    becomes an ordinary world of the author's, born now, with a first
    revision of its own; the folder path its config recorded on the build
    machine is never read back (``override._resolved_config_for_world``).
    """
    from .manager import create_world_identity, invalidate_search_index, rebuild_index
    from .manifest import read_json, record_revision
    from .ui_text import Text
    from .windows_safe import remove_tree, rename_path
    archive_path = archive_path or bundled_archive()
    if not archive_path:
        raise FileNotFoundError("This copy of CartoVox has no example world to open")
    with zipfile.ZipFile(archive_path) as archive:
        record = json.loads(archive.read(ARCHIVE_RECORD))
        picture = archive.read(OPENING_MAP) if OPENING_MAP in archive.namelist() else None
        frame = archive.read(OPENING_FRAME) if OPENING_FRAME in archive.namelist() else None
        reads = json.loads(archive.read(OPENING_READS)) if OPENING_READS in archive.namelist() else {}
        world_id = create_world_identity(worlds_root, str(record.get("name") or NAME))
        target = os.path.join(worlds_root, world_id)
        staging = os.path.join(worlds_root, f".{world_id}.unpacking")
        os.makedirs(worlds_root, exist_ok=True)
        try:
            for member in _safe_members(archive):
                archive.extract(member, staging)
            manifest = load_manifest(staging) or {}
            now = int(time.time())
            manifest.update(id=world_id, created_at=now, updated_at=now,
                            project_status="completed", is_favorite=False,
                            **{MANIFEST_KEY: True})
            for key in ("former_ids", "archived_at", "interrupted_job", "collection_card_id",
                        "collection_discovery", "active_revision", "duplicated_from"):
                manifest.pop(key, None)
            atomic_write_json(os.path.join(staging, "world.json"), manifest)
            rename_path(staging, target)
        except BaseException:
            if os.path.isdir(staging):
                remove_tree(staging)
            raise
    try:
        record_revision(target, kind="example", label=Text("The example world, as CartoVox ships it"),
                        resolved_config=read_json(os.path.join(target, "world_config.json"), {}))
    except BaseException:
        remove_tree(target)
        raise
    try:
        from .world_collection import ensure
        ensure(target)
    except (OSError, ValueError, RuntimeError):
        pass
    if picture:
        from .build_stamp import GENERATOR_EPOCH
        from . import render_cache
        from .presentation import look, viewing_projection
        current = render_cache.app_revision()
        packed = record.get("opening_renderer", "")
        # The installer packs with Python sources, then freezes the same
        # release. Only source runs have a renderer source digest.
        matching_release = (isinstance(packed, str) and current.endswith("/frozen")
                            and current.rsplit("/", 1)[0] == packed.rsplit("/", 1)[0])
        if record.get("epoch") == GENERATOR_EPOCH and (current == packed or matching_release):
            # The installed files acquired their own inodes and timestamps.
            # The normal map route will miss this key after any change of ground or look.
            key = render_cache.picture_key(
                "relief", ("scaled", 1, None), look(target), render_cache.view_records(target, "relief"),
                viewing_projection(target), True, 0.0, False, False)
            render_cache.store(target, key, picture)
            from .kept_answers import kept
            from .scene_projects import root as scene_root
            if "maps" in reads:
                from .map_catalog import apply_picture_revisions
                from .map_tiles import VERSION, revision as tile_revision
                catalog = json.loads(json.dumps(reads["maps"]).replace(CATALOG_WORLD_ID, world_id))
                for view in catalog["views"]:
                    tiles = view["resolution"].get("tiles")
                    if tiles:
                        tiles["revision"] = tile_revision(target, view["id"])
                        if view["id"] == "relief" and frame and record.get("opening_tiles_version") == VERSION:
                            render_cache.store(target, render_cache.key("opening-relief", key, tiles["revision"]), frame)
                            view["opening_frame"] = True
                apply_picture_revisions(catalog["views"], target)
                kept(target, "maps", lambda: catalog, parts=world_id)
            for name in ("calendars", "lore-map"):
                if name not in reads:
                    continue
                roots = (scene_root(),) if name == "lore-map" else ()
                if any(root.exists() and any(root.iterdir()) for root in roots):
                    continue
                # Opening a newly installed world uses the ordinary read keys.
                # The first edit invalidates these just like a locally built answer.
                kept(target, name, lambda: reads[name], parts=world_id, roots=roots)
    rebuild_index(worlds_root)
    invalidate_search_index(worlds_root)
    return world_id


def plates_missing(world_dir: str) -> bool:
    """Whether the example's recorded atlas plates still need drawing."""
    from .sheet_files import find_sheet
    summary = {}
    try:
        with open(os.path.join(world_dir, "world_summary.json"), encoding="utf-8") as handle:
            summary = json.load(handle)
    except (OSError, ValueError):
        return False
    for row in summary.get("atlas_plates") or []:
        stem = os.path.splitext(os.path.basename(str(row.get("path") or row.get("file") or "")))[0]
        if stem and not find_sheet(os.path.join(world_dir, "plates", stem)):
            return True
    return False
