"""Update a world made by an older build to this one (tester request, Delta V6).

"Make an option to regenerate with the new version so I don't have to make
the map again every time." A world remembers the build that made it
(world/build_stamp.py). When this build's generator is newer, the World
overview and the Library offer **Update to this version**: one full rebuild
of the world in its own folder, from its own seed, settings, brief, imported
or drawn map and every saved edit -- the ordinary rebuild path
(world/override.py), so names, notes, canon, links and marks follow each
place that is still there, and what lost its place waits in the review
(world/name_continuity.py, world/rebuild_follow.py).

**The previous version is kept as a copy, not as a revision.** A revision
holds the small authoritative files, and restoring one re-simulates them --
with the generator that is running, so it would bring back the old edits on
the *new* ground, never the old ground. The only way back to the world as
the older build drew it is its files, so before anything is rebuilt the
whole folder is copied into the Library as a world of its own, "Name (Delta
V4)". On APFS the copy is a clone and costs almost no space until one of the
two is changed. The updated world keeps its id, so books, scenes, links and
settings that point at it keep pointing at it.

Nothing here runs unless the author presses the button; a cancelled update
leaves the world as it was and removes the copy it made.
"""
from __future__ import annotations

import ctypes
import ctypes.util
import os
import re
import shutil
import sys
import time
import zipfile
import zlib
from typing import Any, Callable, Dict, Optional

import numpy as np

from .build_stamp import (GENERATOR_EPOCH, changes_since, current_stamp,
                          made_with_label, needs_update, read_stamp)
from .manifest import atomic_write_json, load_manifest, read_json
from .storage import CACHE_DIRS
from .world_ids import is_world_id
from .windows_safe import remove_tree, rename_path
from .ui_text import Figure

#: Manifest key on a kept previous version: which world it was kept from.
KEPT_FIELD = "kept_version"
#: In the updated world: what the last update did, for the overview.
RECORD_NAME = "version_update.json"
#: Never copied into the kept version: rebuildable caches keyed to the folder.
SKIPPED = tuple(sorted(CACHE_DIRS))


def _cache_directory(name: str) -> bool:
    return (name in SKIPPED or name == '.cache' or name.startswith('.cache-')
            or name.endswith(('-cache', '.cache')))


def _ignore_caches(folder: str, names: list[str]) -> list[str]:
    return [name for name in names if _cache_directory(name)
            and os.path.isdir(os.path.join(folder, name))]


#: Headroom a plain (non-clone) copy must leave on the disk.
SPARE_BYTES = 512 * 1024 * 1024
# Written only after the complete copy has its final absolute recipe paths.
# Incomplete copies have no marker and are never published after a restart.
STAGED_COPY_MARKER = ".version-update-ready.json"
# Any world id (world/world_ids.py), old ``world_<hex>`` or readable.
_STAGED_COPY_NAME = re.compile(r"\.([A-Za-z0-9_-]{1,80})\.version-update\Z")


def staged_copy_dir(target_dir: str) -> str:
    return os.path.join(os.path.dirname(target_dir),
                        f".{os.path.basename(target_dir)}.version-update")


def prepare_staged_copy(directory: str, target_dir: str, world_id: str) -> None:
    """Make a completed private copy discoverable after a force-close."""
    _relocate(directory, directory, target_dir)
    atomic_write_json(os.path.join(directory, STAGED_COPY_MARKER), {
        "schema_version": 1, "source_world_id": world_id,
        "kept_world_id": os.path.basename(target_dir),
    })


def _remove_staged_marker(directory: str) -> None:
    try:
        os.unlink(os.path.join(directory, STAGED_COPY_MARKER))
    except OSError:
        # Publication already succeeded. A leftover private marker cannot
        # cause another recovery because this is now a public world folder.
        pass


def recover_staged_copies(worlds_root: str, *, live_world_ids=(),
                          world_id: Optional[str] = None) -> list[Dict[str, Any]]:
    """Publish completed previous versions whose update worker is gone.

    Call while holding the job registry lock. Never overwrite a destination,
    follow a staging symlink, or touch an incomplete/unrecognised copy.
    The updated world is left as it is; its previous version can be opened
    or put back through the ordinary Library action.
    """
    recovered = []
    try:
        entries = list(os.scandir(worlds_root))
    except OSError:
        return recovered
    for entry in entries:
        match = _STAGED_COPY_NAME.fullmatch(entry.name)
        if not match or not entry.is_dir(follow_symlinks=False):
            continue
        keep_id = match.group(1)
        marker_path = os.path.join(entry.path, STAGED_COPY_MARKER)
        manifest_path = os.path.join(entry.path, "world.json")
        if (os.path.islink(marker_path) or os.path.islink(manifest_path)):
            continue
        marker = read_json(marker_path, None)
        manifest = load_manifest(entry.path) or {}
        previous = kept_from(manifest)
        if not isinstance(marker, dict) or not previous:
            continue
        source_id = marker.get("source_world_id")
        if (marker.get("schema_version") != 1
                or marker.get("kept_world_id") != keep_id
                or manifest.get("id") != keep_id
                or manifest.get("project_status") != "completed"
                or not isinstance(source_id, str)
                or not is_world_id(source_id)
                or previous.get("world_id") != source_id
                or source_id in live_world_ids
                or (world_id is not None and source_id != world_id)):
            continue
        target_dir = os.path.join(worlds_root, keep_id)
        if os.path.lexists(target_dir):
            continue
        try:
            rename_path(entry.path, target_dir)
        except OSError:
            # Keep the complete private copy for a later retry.
            continue
        _remove_staged_marker(target_dir)
        recovered.append({"world_id": source_id, "kept_world_id": keep_id,
                          "name": str(manifest.get("name") or keep_id)})
    return recovered


def running_label() -> str:
    return str(current_stamp().get("release") or "this version")


# ---------------------------------------------------------------------------
# What is offered
# ---------------------------------------------------------------------------

def offer(world_dir: str, *, saved: Any = None,
          manifest: Optional[Dict[str, Any]] = None) -> Optional[Dict[str, Any]]:
    """The update a world can have, or None when it has nothing to update.

    Cheap: it reads the config and the manifest, so the Library can ask it
    for every card. ``available`` is False (with a ``reason``) when the
    world needs updating but cannot be rebuilt as it stands.
    """
    manifest = manifest if manifest is not None else load_manifest(world_dir)
    if not manifest or manifest.get(KEPT_FIELD):
        return None
    if saved is None:
        saved = read_json(os.path.join(world_dir, "world_config.json"), {}) or {}
    if not isinstance(saved, dict) or not saved or not needs_update(saved):
        return None
    from .ring_system import is_ring_system
    from .ui_text import Text, messages
    reason = ""
    if is_ring_system(world_dir):
        reason = Text("{action} is not available on this kind of world yet.",
                      action=Text("Version update"))
    elif saved.get("seed") is None and manifest.get("seed") is None:
        reason = Text("This world does not record its seed.")
    elif manifest.get("project_status") not in (None, "completed"):
        reason = Text("Finish or recover this world first.")
    elif saved.get('sea_level_m'):
        from .config import load_saved_config
        from .manifest import UnreadableProjectFile
        from .override import get_world_overrides
        from .terrain_datum_migration import prepare
        try:
            cfg, _ = load_saved_config(saved)
            prepare(cfg, get_world_overrides(world_dir), world_dir, capture_inputs=False)
        except (ValueError, TypeError, KeyError, UnreadableProjectFile) as error:
            reason = str(error)
    found = {
        "status": "missing" if read_stamp(saved) is None else "older",
        "made_with": made_with_label(saved),
        "running": running_label(),
        "changes": changes_since(saved),
        # An imported or drawn map is read again by this build's importer,
        # whose settings the world's older config may not have held.
        "imported": bool(saved.get("terrain_heightmap_path")),
        "available": not reason,
        "reason": reason,
    }
    # The Library says the reason in the reader's language; the English stays.
    said = messages(found, ("reason",))
    if said:
        found["i18n"] = said
    return found


def kept_name(world_dir: str, worlds_root: str,
              manifest: Optional[Dict[str, Any]] = None) -> str:
    """The Library name of the kept previous version: "Name (Delta V4)"."""
    manifest = manifest if manifest is not None else (load_manifest(world_dir) or {})
    saved = read_json(os.path.join(world_dir, "world_config.json"), {}) or {}
    stamp = read_stamp(saved)
    made = (stamp["release"] or stamp["app_version"]) if stamp else ""
    base = str(manifest.get("name") or os.path.basename(world_dir))
    name = f"{base} ({made or 'earlier build'})"
    taken = set()
    try:
        for entry in os.listdir(worlds_root):
            other = load_manifest(os.path.join(worlds_root, entry)) or {}
            if other.get("name"):
                taken.add(str(other["name"]))
    except OSError:
        pass
    candidate, number = name, 2
    while candidate in taken:
        candidate, number = f"{name} {number}", number + 1
    return candidate


def _has_plates(world_dir: str) -> bool:
    return (os.path.isdir(os.path.join(world_dir, "plates"))
            or os.path.exists(os.path.join(world_dir, "16_atlas_world.png")))


def _duration(seconds: float) -> str:
    """"About 3 minutes", starting a sentence: interface text
    (world/ui_text.py), said in the reader's language."""
    from .ui_text import Text
    # Half up, not round()'s even neighbour: 2.5 minutes is "about 3 minutes".
    minutes = max(1, int(max(0.0, float(seconds)) / 60.0 + 0.5))
    if minutes == 1:
        return Text("About 1 minute")
    if minutes < 60:
        return Text("About {minutes} minutes", minutes=minutes)
    return Text("About {hours} hours", hours=Figure(minutes / 60.0, ".1f"))


def estimate(world_dir: str, saved: Optional[Dict[str, Any]] = None
             ) -> Dict[str, Any]:
    """Roughly how long the update takes: this computer's builds of the
    same shape, else the world's own last build."""
    from .build_history import load
    from .creation_checklist import estimate as build_estimate
    saved = saved if saved is not None else (
        read_json(os.path.join(world_dir, "world_config.json"), {}) or {})
    width, height = int(saved.get("width") or 0), int(saved.get("height") or 0)
    record = build_estimate(load(), atlas=_has_plates(world_dir), width=width,
                            height=height,
                            samples_per_year=int(saved.get("samples_per_year") or 4))
    from .ui_text import Text, messages
    if record.get("known") and record.get("seconds"):
        found = {"seconds": int(record["seconds"]), "source": "builds",
                 "text": _duration(record["seconds"])}
    else:
        summary = read_json(os.path.join(world_dir, "world_summary.json"), {}) or {}
        total = ((summary.get("build_timings") or {}).get("total_seconds")
                 if isinstance(summary, dict) else None)
        if isinstance(total, (int, float)) and total > 0:
            found = {"seconds": int(total), "source": "last_build",
                     "text": Text("{duration}, as its last build took", duration=_duration(total))}
        else:
            found = {"seconds": None, "source": None,
                     "text": Text("As long as building it took")}
    # The Library says it in the reader's language; the English stays.
    found["i18n"] = messages(found, ("text",))
    return found


def folder_bytes(path: str) -> int:
    total = 0
    for root, dirs, files in os.walk(path):
        dirs[:] = [name for name in dirs if not _cache_directory(name)]
        for name in files:
            try:
                total += os.lstat(os.path.join(root, name)).st_size
            except OSError:
                pass
    return total


def plan(world_dir: str, worlds_root: str) -> Optional[Dict[str, Any]]:
    """Everything the confirmation says before an update starts."""
    manifest = load_manifest(world_dir) or {}
    saved = read_json(os.path.join(world_dir, "world_config.json"), {}) or {}
    offered = offer(world_dir, saved=saved, manifest=manifest)
    if offered is None:
        return None
    size = folder_bytes(world_dir)
    clone = can_clone(worlds_root)
    try:
        free = int(shutil.disk_usage(worlds_root).free)
    except OSError:
        free = 0
    room = clone or free >= size + SPARE_BYTES
    result = {
        **offered,
        "estimate": estimate(world_dir, saved),
        "keep": {"name": kept_name(world_dir, worlds_root, manifest),
                 "bytes": size, "clone": clone, "free_bytes": free,
                 "room": room},
    }
    if offered["available"] and not room:
        result.update(available=False,
                      reason=("Not enough free disk space to keep a copy "
                              "of this world first."))
    return result


def kept_from(manifest: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    value = (manifest or {}).get(KEPT_FIELD)
    return dict(value) if isinstance(value, dict) else None


def last_update(world_dir: str) -> Optional[Dict[str, Any]]:
    """What the last update did, with whether its kept copy is still there."""
    record = read_json(os.path.join(world_dir, RECORD_NAME), None)
    if not isinstance(record, dict):
        return None
    kept = record.get("kept") or {}
    folder = os.path.join(os.path.dirname(os.path.abspath(world_dir)),
                          str(kept.get("world_id") or ""))
    record["kept_present"] = bool(kept.get("world_id")) and os.path.isdir(folder)
    return record


def describe(world_dir: str, manifest: Optional[Dict[str, Any]] = None
             ) -> Dict[str, Any]:
    """The overview's whole answer: an offer, a past update, or a kept copy."""
    manifest = manifest if manifest is not None else load_manifest(world_dir)
    return {"offer": offer(world_dir, manifest=manifest),
            "last": last_update(world_dir),
            "kept_from": kept_from(manifest)}


# ---------------------------------------------------------------------------
# Keeping the previous version
# ---------------------------------------------------------------------------

def _clonefile() -> Optional[Callable[[bytes, bytes, int], int]]:
    if sys.platform != "darwin":
        return None
    try:
        libc = ctypes.CDLL(ctypes.util.find_library("c"), use_errno=True)
        function = libc.clonefile
    except (OSError, AttributeError):
        return None
    function.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_int]
    function.restype = ctypes.c_int
    return function


def can_clone(directory: str) -> bool:
    """Whether a copy in ``directory`` can be an APFS clone (near-free)."""
    function = _clonefile()
    if function is None:
        return False
    probe = os.path.join(directory, f".clone-probe-{os.getpid()}")
    target = probe + "-copy"
    try:
        with open(probe, "wb") as handle:
            handle.write(b"x")
        return function(os.fsencode(probe), os.fsencode(target), 0) == 0
    except OSError:
        return False
    finally:
        for path in (probe, target):
            try:
                os.unlink(path)
            except OSError:
                pass


def _relocate(directory: str, old_root: str, new_root: str) -> None:
    from .rebuild_drafts import _relocate_config
    _relocate_config(directory, old_root, new_root)


def copy_world_folder(world_dir: str, target_dir: str, *,
                      cancel: Callable[[], None] = lambda: None) -> bool:
    """Copy a world's folder to ``target_dir``, leaving out its caches.

    A clone where the disk can make one, else a plain copy that checks for
    a cancel between files. The copy's absolute recipe paths are moved to
    its own folder, and the original's edit-session claim is not carried.
    Returns whether the copy was a clone; a copy that does not finish is
    removed. The copy's manifest is the caller's to rewrite.
    """
    if os.path.exists(target_dir):
        raise FileExistsError(f"{os.path.basename(target_dir)} already exists")
    cloned = False
    try:
        function = _clonefile()
        if function is not None:
            cloned = function(os.fsencode(world_dir), os.fsencode(target_dir), 0) == 0
        if cloned:
            for folder, dirs, _files in os.walk(target_dir):
                for name_ in _ignore_caches(folder, dirs):
                    path = os.path.join(folder, name_)
                    if os.path.islink(path):
                        os.unlink(path)
                    else:
                        remove_tree(path)
                    dirs.remove(name_)
        else:
            def copy(src, dst):
                cancel()
                return shutil.copy2(src, dst)
            shutil.copytree(world_dir, target_dir, copy_function=copy,
                            ignore=_ignore_caches)
        cancel()
        # The original's edit-session marker is this session's claim on the
        # original, not on the copy: carried over, it named a process that
        # was gone at the next launch, and on Windows checking it made every
        # write to the kept copy fail.
        from .edit_session import FILENAME as SESSION_MARKER
        try:
            os.unlink(os.path.join(target_dir, SESSION_MARKER))
        except FileNotFoundError:
            pass
        _relocate(target_dir, world_dir, target_dir)
    except BaseException:
        shutil.rmtree(target_dir, ignore_errors=True)
        raise
    return cloned


def keep_previous_version(world_dir: str, target_dir: str, target_id: str,
                          name: str, *, cancel: Callable[[], None] = lambda: None
                          ) -> Dict[str, Any]:
    """Copy the whole world into the Library as a separate world.

    The copy (:func:`copy_world_folder`) has its manifest name it and say
    whose version it is. A copy that does not finish is removed.
    """
    manifest = load_manifest(world_dir) or {}
    saved = read_json(os.path.join(world_dir, "world_config.json"), {}) or {}
    cloned = copy_world_folder(world_dir, target_dir, cancel=cancel)
    try:
        kept = {
            "world_id": os.path.basename(os.path.abspath(world_dir)),
            "name": str(manifest.get("name") or ""),
            "made_with": made_with_label(saved),
            "updated_to": running_label(),
            "kept_at": int(time.time()),
        }
        copied = load_manifest(target_dir) or dict(manifest)
        copied.update(id=target_id, name=name, project_status="completed",
                      is_favorite=False)
        copied[KEPT_FIELD] = kept
        copied.pop("interrupted_job", None)
        atomic_write_json(os.path.join(target_dir, "world.json"), copied)
        # The updated world's last-update record is not this copy's.
        try:
            os.unlink(os.path.join(target_dir, RECORD_NAME))
        except FileNotFoundError:
            pass
    except BaseException:
        shutil.rmtree(target_dir, ignore_errors=True)
        raise
    return {"world_id": target_id, "name": name, "cloned": cloned}


def discard_kept(target_dir: str) -> None:
    """Remove a copy an update made and then did not need."""
    shutil.rmtree(target_dir, ignore_errors=True)


def put_back(worlds_root: str, kept_id: str) -> Dict[str, Any]:
    """Use the kept previous version again, in its world's place.

    The kept copy takes the updated world's id and name, so books, scenes
    and links point at it again; the updated world goes to Trash, where it
    can be restored like any deleted world. Folder renames only: the copy is
    not rebuilt, so it is the old world exactly as it was.
    """
    from .folder_access import moving

    kept_dir = os.path.join(worlds_root, kept_id)
    kept = kept_from(load_manifest(kept_dir))
    if not kept:
        raise ValueError("This world is not a previous version kept by an update.")
    world_id = str(kept.get("world_id") or "")
    if not world_id or os.path.basename(world_id) != world_id:
        raise ValueError("This copy does not say which world it was kept from.")
    # Map renders can write caches for several seconds. Wait for their HTTP
    # reads (including file transmission) before moving either directory.
    with moving(kept_dir, os.path.join(worlds_root, world_id)):
        from .document_lock import document_lock
        from .jobs import REGISTRY
        # The document lock only now, with the readers gone: a reader holds
        # its folder while it waits for the lock, so taking the lock before
        # the move's wait (as every other save does) left both waiting.
        with document_lock(kept_dir):
            # A new job may have started while a preview was finishing.
            # Recheck after the wait and reserve the registry until
            # replacement is done.
            with REGISTRY.lock:
                if any(REGISTRY.jobs.get(item, {}).get("status") in {"running", "queued"}
                       for item in (kept_id, world_id)):
                    raise RuntimeError("Wait for the running job to finish first.")
                return _put_back(worlds_root, kept_id)


def _put_back(worlds_root: str, kept_id: str) -> Dict[str, Any]:
    """Re-read the copy and restore it while both folder paths are reserved."""
    from .manager import invalidate_search_index, rebuild_index
    from .trash import move_to_trash, restore_from_trash

    kept_dir = os.path.join(worlds_root, kept_id)
    manifest = load_manifest(kept_dir) or {}
    kept = kept_from(manifest)
    if not kept:
        raise ValueError("This world is not a previous version kept by an update.")
    world_id = str(kept.get("world_id") or "")
    if not world_id or os.path.basename(world_id) != world_id:
        raise ValueError("This copy does not say which world it was kept from.")
    world_dir = os.path.join(worlds_root, world_id)
    name = str(kept.get("name") or manifest.get("name") or world_id)
    trashed = None
    if os.path.isdir(world_dir):
        current = load_manifest(world_dir) or {}
        # A failed write leaves an incomplete original. Replacing it with
        # the intact kept version is precisely the recovery offered here.
        # The route separately rejects live/queued jobs on either world.
        if current.get("project_status") not in (
                None, "completed", "incomplete", "failed", "interrupted"):
            raise RuntimeError("Wait for the updated world's job to finish first.")
        # Named in Trash for what it is, beside the version taking its place.
        current["name"] = f"{name} ({kept.get('updated_to') or 'updated'})"
        atomic_write_json(os.path.join(world_dir, "world.json"), current)
        trashed = move_to_trash(world_dir, world_id)
        if trashed is None:
            raise OSError("The updated world could not be moved to Trash.")
    try:
        rename_path(kept_dir, world_dir)
    except BaseException:
        if trashed is not None:
            restore_from_trash(trashed["entry_id"])
        raise
    _relocate(world_dir, kept_dir, world_dir)
    manifest.update(id=world_id, name=name)
    manifest.pop(KEPT_FIELD, None)
    atomic_write_json(os.path.join(world_dir, "world.json"), manifest)
    # The page that chose it is still showing the copy by its kept id; its
    # reads reach the world where it now is, as after any folder move.
    from .world_move import _record_alias
    _record_alias(worlds_root, kept_id, world_id)
    rebuild_index()
    invalidate_search_index(worlds_root)
    return {"world_id": world_id, "name": name,
            "trash_entry": (trashed or {}).get("entry_id")}


# ---------------------------------------------------------------------------
# What moved
# ---------------------------------------------------------------------------

def _land(world_dir: str) -> Optional[np.ndarray]:
    try:
        with np.load(os.path.join(world_dir, "world_data.npz"), allow_pickle=False) as data:
            if "land" in data.files:
                return np.asarray(data["land"], dtype=bool)
            return np.asarray(data["elevation"]) > 0
    except (OSError, KeyError, ValueError, EOFError, zipfile.BadZipFile, zlib.error):
        # A damaged archive is why the world is being built again.
        return None


def _author_names(world_dir: str) -> Dict[str, str]:
    """Every name the author gave, folded name -> its entity key."""
    choices = read_json(os.path.join(world_dir, "name_choices.json"), {}) or {}
    overrides = read_json(os.path.join(world_dir, "lore_overrides.json"), {}) or {}
    names: Dict[str, str] = {}
    for key, choice in ((choices.get("entities") or {}) if isinstance(choices, dict) else {}).items():
        if isinstance(choice, dict) and choice.get("selected") and choice.get("locked", True):
            names[str(choice["selected"]).casefold()] = str(key)
    renames = (overrides.get("renames") or {}) if isinstance(overrides, dict) else {}
    for bucket, rows in renames.items():
        for feature_id, value in (rows or {}).items() if isinstance(rows, dict) else ():
            if value:
                names[str(value).casefold()] = f"{bucket}:{feature_id}"
    return names


def _edit_count(world_dir: str) -> int:
    overrides = read_json(os.path.join(world_dir, "overrides.json"), {}) or {}
    if not isinstance(overrides, dict):
        return 0
    return sum(len(value) for value in overrides.values() if isinstance(value, list))


def _waiting(world_dir: str) -> Dict[str, int]:
    from .name_reconciliation import released_entries, released_names
    try:
        names = [row for row in released_names(world_dir) if not row.get("held_by")]
    except Exception:  # noqa: BLE001 - a count is never worth a failed update
        names = []
    try:
        entries = released_entries(world_dir)
    except Exception:  # noqa: BLE001
        entries = []
    return {"names": len(names), "entries": len(entries)}


def measure_before(world_dir: str) -> Dict[str, Any]:
    """What the outcome is measured against, read before the rebuild."""
    summary = read_json(os.path.join(world_dir, "world_summary.json"), {}) or {}
    from .manager import _summary_facts
    return {"land": _land(world_dir), "names": _author_names(world_dir),
            "edits": _edit_count(world_dir), "waiting": _waiting(world_dir),
            "stats": (_summary_facts(world_dir).get("stats") or {}),
            "had_summary": bool(summary)}


def outcome(world_dir: str, before: Dict[str, Any]) -> Dict[str, Any]:
    """What survived and what moved, in counts an author can read."""
    from .manager import _summary_facts
    after_land = _land(world_dir)
    land_share = land_kept = None
    old_land = before.get("land")
    if old_land is not None and after_land is not None and old_land.shape == after_land.shape:
        # Shares of the planet's area, not of grid cells: a cell near a pole
        # is a sliver of one at the equator.
        rows = old_land.shape[0]
        lat = np.radians(90.0 - (np.arange(rows) + 0.5) * 180.0 / rows)
        weight = np.cos(lat)[:, None] * np.ones_like(old_land, dtype=float)
        total = float(weight.sum()) or 1.0
        old_area = float((weight * old_land).sum())
        land_share = [round(100.0 * old_area / total, 1),
                      round(100.0 * float((weight * after_land).sum()) / total, 1)]
        land_kept = round(100.0 * float((weight * (old_land & after_land)).sum())
                          / (old_area or 1.0), 1)
    names_before = before.get("names") or {}
    names_after = _author_names(world_dir)
    kept_names = sum(1 for name in names_before if name in names_after)
    waiting_before = before.get("waiting") or {"names": 0, "entries": 0}
    waiting_after = _waiting(world_dir)
    stats_before = before.get("stats") or {}
    stats_after = _summary_facts(world_dir).get("stats") or {}
    return {
        "land_share_pct": land_share,
        "land_kept_pct": land_kept,
        "land_mkm2": [stats_before.get("total_land_mkm2"), stats_after.get("total_land_mkm2")],
        "continents": [stats_before.get("continent_count"), stats_after.get("continent_count")],
        "names": {"yours": len(names_before), "kept": kept_names,
                  "waiting": max(0, waiting_after["names"] - waiting_before["names"])},
        "entries_waiting": max(0, waiting_after["entries"] - waiting_before["entries"]),
        "capitals_waiting": _capitals_waiting(world_dir),
        "edits": {"before": int(before.get("edits") or 0), "after": _edit_count(world_dir)},
    }


def _capitals_waiting(world_dir: str) -> int:
    from .name_continuity import review_waiting
    try:
        return int(review_waiting(world_dir).get("capitals") or 0)
    except Exception:  # noqa: BLE001 - a count is never worth a failed update
        return 0


def summary_line(report: Dict[str, Any]) -> str:
    """One line for the build log and the overview."""
    parts = []
    share, kept = report.get("land_share_pct"), report.get("land_kept_pct")
    if share:
        before, after = share
        parts.append(f"land {before:.0f}% of the planet as before"
                     if abs(after - before) < 0.5 else
                     f"land {before:.0f}% → {after:.0f}% of the planet")
    if kept is not None:
        parts.append(f"{kept:g}% of the old land still land")
    names = report.get("names") or {}
    if names.get("yours"):
        parts.append(f"all {names['yours']} of your names kept"
                     if names["kept"] == names["yours"] else
                     f"{names['kept']} of your {names['yours']} names kept")
    waiting = int(names.get("waiting") or 0) + int(report.get("entries_waiting") or 0)
    if waiting:
        parts.append(f"{waiting} waiting for review")
    edits = report.get("edits") or {}
    if edits.get("before"):
        parts.append(f"{edits['after']} edit{'' if edits['after'] == 1 else 's'} replayed")
    line = " · ".join(parts)
    return line[:1].upper() + line[1:]


def finish_text(running: str, seconds: float, report: Dict[str, Any]) -> Any:
    """What a finished update says. A name or note whose place the rebuild
    did not find is said here, with where it waits: it was only in the World
    overview, below the brief, so an author saw their names gone."""
    from .ui_text import Figure, Text
    names = report.get("names") or {}
    waiting = int(names.get("waiting") or 0) + int(report.get("entries_waiting") or 0)
    said = {"running": running, "seconds": Figure(seconds, ".0f")}
    if waiting == 1:
        said_waiting = Text("Updated to {running} in {seconds}s. One of your names or notes needs a new place: "
                            "see Write, Naming studio.", **said)
    elif waiting:
        said_waiting = Text("Updated to {running} in {seconds}s. {count} of your names and notes need a new place: "
                            "see Write, Naming studio.", count=waiting, **said)
    else:
        said_waiting = Text("Updated to {running} in {seconds}s", **said)
    return _with_capital_review(said_waiting, report)


def _with_capital_review(said: Any, report: Dict[str, Any]) -> Any:
    from .ui_text import Joined, Text
    capitals = int(report.get("capitals_waiting") or 0)
    if capitals == 1:
        extra = Text("A renamed capital waits in the name review.")
    elif capitals:
        extra = Text("{count} renamed capitals wait in the name review.", count=capitals)
    else:
        return said
    return Joined([said, extra], " ")


def upgrade_finish_text(seconds: float, review: Dict[str, Any]) -> Any:
    """What a finished finer rebuild says: names and notes that need a place,
    and a renamed capital that waits in the name review."""
    from .ui_text import Figure, Joined, Text
    waiting = int(review.get("waiting") or 0)
    parts = [Text("Finished full-resolution rebuild in {seconds}s",
                  seconds=Figure(seconds, ".1f"))]
    if waiting == 1:
        parts.append(Text("One of your names or notes needs a new place."))
    elif waiting:
        parts.append(Text("{count} of your names and notes need a new place.", count=waiting))
    said = parts[0] if len(parts) == 1 else Joined(parts, " ")
    return _with_capital_review(said, {"capitals_waiting": review.get("capitals")})


def write_record(world_dir: str, record: Dict[str, Any]) -> None:
    atomic_write_json(os.path.join(world_dir, RECORD_NAME), record)


__all__ = [
    "GENERATOR_EPOCH", "KEPT_FIELD", "RECORD_NAME", "offer", "plan", "describe",
    "estimate", "kept_name", "copy_world_folder", "keep_previous_version", "discard_kept",
    "measure_before", "outcome", "summary_line", "finish_text", "upgrade_finish_text",
    "write_record", "last_update",
]
