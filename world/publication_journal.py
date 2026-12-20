"""Publish several world files as one action, recoverably, with a joint undo.

An accepted ES-1 trade run changes the author's feature edits, published
outputs, a run record, the Chronicle, its undo stack and the revision history
at once (docs/design/es1-publication-journal.md). Each of those writers
replaces its own file atomically, but a quit between two of them used to
leave a world that was neither the old one nor the new one, and the rebuild
rollback (world/publication_rollback.py) never puts back author documents or
the manifest.

A transaction here:

1. stages every change on a private copy of the world (a mirror of links
   in which the ordinary atomic writers replace a link by a file of their
   own and never touch the live one), and validates it;
2. writes a journal with the SHA-256 of every file before and after, and a
   before-image of each (a hard link where the disk allows, else a copy);
3. with the world's readers held back (world/folder_access.py), replaces
   the files and records one revision;
4. writes a durable commit marker; and
5. keeps the before-images for undo and lets readers back.

An exit before the marker is rolled back by :func:`recover`; one after it is
finished. ``studio.py`` runs :func:`recover` before it serves any request of
a world that has a journal, so no reader ever sees half a publication.

The Chronicle's undo stack (world/historical_maps.py) carries a ``linked``
entry for each publication; its Undo and Redo come here, restore both
halves together and refuse, naming the file, when later work changed what
they would put back.

Nothing here runs for a world that never publishes through it.
"""
from __future__ import annotations

from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import threading
import time
from typing import Any, Callable, Dict, Iterable, Mapping, Optional
import uuid

from .document_lock import DocumentBusy, document_lock
from .ui_text import Text
from .manifest import (MANIFEST_NAME, REVISION_DIR, atomic_write_json, load_manifest,
                       read_json, record_revision, revision_housekeeping)
from .windows_safe import remove_tree, replace_file

SCHEMA_VERSION = 1
JOURNAL_DIR = ".publication-journal"
IMAGES = "images"
JOURNAL = "journal.json"
MARKER = "COMMITTED"
COPY = "copy"
BEFORE = "before"
LOCK_TIMEOUT = 30.0
MAX_CHANGE_BYTES = 2 * 1024 ** 3
MAX_RUN_BYTES = 64 * 1024 ** 2
RUN_ID = re.compile(r"[A-Za-z0-9_-]{1,80}\Z")
RUN_DIR = "history/trade"
UNDO_FILE = "historical_map.undo.json"
HISTORY_FILE = "historical_map.json"

#: The author documents a publication may write. world/publication_rollback.py
#: leaves these (but for the edit lists) and the manifest out of a rebuild's
#: copy; a publication covers them explicitly.
AUTHOR_FILES = frozenset({
    "overrides.json", "lore_overrides.json", HISTORY_FILE, UNDO_FILE,
    "history_pins.json", "history_chronicle_ids.json",
})
AUTHOR_PATTERNS = (
    re.compile(r"history_states/[a-f0-9]{64}\.json\Z"),
    re.compile(r"history/trade/[A-Za-z0-9_-]{1,80}\.json\Z"),
    re.compile(r"history_chronicle_ids_[a-z0-9_]{1,40}\.json\Z"),
)
#: Written by the journal itself, never by a staging callback.
INTERNAL_FILES = frozenset({MANIFEST_NAME})

#: A test-only hook: ``_FAULT(point)`` may raise at each named boundary. It is
#: None in the product.
_FAULT: Optional[Callable[[str], None]] = None
_HOOKS: list = []


class PublicationRefused(ValueError):
    """The staged publication is not one the world can take; nothing changed."""


class PublicationConflict(ValueError):
    """The world moved on since the run was previewed; nothing changed."""


class UndoBlocked(ValueError):
    """A later change would be lost by stepping back; nothing changed."""


def _fault(point: str) -> None:
    if _FAULT is not None:
        _FAULT(point)


def on_published(callback: Callable[[str], None]) -> Callable[[str], None]:
    """Run ``callback(world_dir)`` after every publication, undo and redo."""
    if callback not in _HOOKS:
        _HOOKS.append(callback)
    return callback


# ---------------------------------------------------------------------------
# What a publication may write
# ---------------------------------------------------------------------------

def covered(relative: str) -> Optional[str]:
    """The category of a world-relative path a publication may write, or None."""
    from .publication import FILENAME as SEAL, GENERATED_FOLDERS, RECORD_FILES, _MAP
    path = relative.replace("\\", "/")
    parts = path.split("/")
    if not path or path.startswith("/") or any(part in ("", ".", "..") for part in parts):
        return None
    if path in AUTHOR_FILES or any(pattern.fullmatch(path) for pattern in AUTHOR_PATTERNS):
        return "author"
    if path == SEAL:
        return "seal"
    if path in RECORD_FILES or (len(parts) == 1 and _MAP.fullmatch(path)):
        return "output"
    if len(parts) > 1 and parts[0] in GENERATED_FOLDERS and not any(part.startswith(".") for part in parts):
        return "output"
    return None


# ---------------------------------------------------------------------------
# Small durable-file helpers
# ---------------------------------------------------------------------------

def _sha(path: Path) -> Optional[str]:
    if not path.is_file() or path.is_symlink():
        return None
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()


def _fsync_dir(path: Path) -> None:
    if os.name == "nt":
        return
    try:
        descriptor = os.open(path, os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(descriptor)
    except OSError:
        pass
    finally:
        os.close(descriptor)


def _write_durable(path: Path, data: Any) -> None:
    atomic_write_json(str(path), data)
    _fsync_dir(path.parent)


def _link_or_copy(source: Path, target: Path) -> None:
    """``target`` holds ``source``'s bytes; ``source`` is never changed."""
    target.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.link(source, target)
    except OSError:
        shutil.copy2(source, target)


def _put(source: Path, target: Path) -> None:
    """Make ``target`` hold ``source``'s bytes, keeping ``source``."""
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.parent / f".tmp-journal-{uuid.uuid4().hex}"
    _link_or_copy(source, temporary)
    replace_file(str(temporary), str(target))


def _journal_root(world_dir) -> Path:
    return Path(world_dir) / JOURNAL_DIR


def pending(world_dir) -> bool:
    """Whether a publication may need recovering: one stat, nothing else."""
    try:
        with os.scandir(_journal_root(world_dir)) as entries:
            return any(entry.name != IMAGES for entry in entries)
    except OSError:
        return False


# ---------------------------------------------------------------------------
# The private copy
# ---------------------------------------------------------------------------

_SKIP_TOP = frozenset({JOURNAL_DIR, REVISION_DIR, ".publication-rollback"})


def _identity(path: Path) -> tuple:
    status = path.stat()
    return (status.st_dev, status.st_ino, status.st_size, status.st_mtime_ns)


class _Copy:
    """A world mirror of links: atomic writers replace a link, never the live file."""

    def __init__(self, world: Path, root: Path, copy_files: Iterable[str] = ()):
        self.world, self.root = Path(os.path.abspath(world)), root
        self.linked: Dict[str, tuple] = {}
        self.copied: Dict[str, Optional[str]] = {}
        self.symlinks = True
        wanted = {name.replace("\\", "/") for name in copy_files}
        root.mkdir(parents=True)
        for parent, dirs, files in os.walk(self.world, followlinks=False):
            here = Path(parent)
            relative_dir = here.relative_to(self.world).as_posix()
            if relative_dir == ".":
                dirs[:] = [name for name in dirs if name not in _SKIP_TOP]
                relative_dir = ""
            dirs[:] = [name for name in dirs if not (here / name).is_symlink()]
            (root / relative_dir).mkdir(parents=True, exist_ok=True)
            for name in files:
                live = here / name
                if live.is_symlink() or not live.is_file():
                    continue
                relative = f"{relative_dir}/{name}" if relative_dir else name
                target = root / relative
                if relative in wanted:
                    shutil.copy2(live, target)
                    self.copied[relative] = _sha(live)
                    continue
                self._link(live, target)
                self.linked[relative] = _identity(live)

    def _link(self, live: Path, target: Path) -> None:
        if self.symlinks:
            try:
                os.symlink(live, target)
                return
            except (OSError, NotImplementedError):
                self.symlinks = False
        try:
            os.link(live, target)
        except OSError:
            shutil.copy2(live, target)

    def check_live(self) -> None:
        """Refuse when a callback wrote a live file through a link."""
        for relative, before in self.linked.items():
            live = self.world / relative
            try:
                now = _identity(live)
            except OSError:
                now = None
            if now != before:
                raise PublicationRefused(
                    f"{relative} was written through the private copy instead of being replaced; "
                    "list it in copy_files")

    def changes(self) -> Dict[str, Optional[Path]]:
        """Each changed path: the file in the copy that holds it, or None to delete."""
        found: Dict[str, Optional[Path]] = {}
        seen = set()
        for parent, _dirs, files in os.walk(self.root, followlinks=False):
            here = Path(parent)
            for name in files:
                path = here / name
                relative = path.relative_to(self.root).as_posix()
                if name.startswith(".tmp"):
                    continue
                seen.add(relative)
                if relative in self.linked:
                    if path.is_symlink():
                        if os.readlink(path) != str(self.world / relative):
                            raise PublicationRefused(f"{relative} was pointed elsewhere in the private copy")
                        continue
                    if not self.symlinks and _identity(path)[:2] == self.linked[relative][:2]:
                        continue  # still the hard link to the live file
                    if _sha(path) == _sha(self.world / relative):
                        continue
                    found[relative] = path
                elif relative in self.copied:
                    if _sha(path) != self.copied[relative]:
                        found[relative] = path
                elif path.is_symlink():
                    raise PublicationRefused(f"{relative} is a link the private copy did not make")
                else:
                    found[relative] = path
        for relative in (*self.linked, *self.copied):
            if relative not in seen:
                found[relative] = None
        return found


_WRITE_FLAGS = os.O_WRONLY | os.O_RDWR | os.O_APPEND | os.O_CREAT | os.O_TRUNC


_GUARD_LOCK = threading.Lock()
_GUARD_STATE = {"count": 0, "saved": None}
_GUARDED = threading.local()


def _landing(path) -> Optional[str]:
    """The guarded live world ``path`` would write into on this thread, if any."""
    roots = getattr(_GUARDED, "roots", None)
    if not roots or isinstance(path, int):
        return None
    try:
        real = os.path.realpath(os.fspath(path))
    except (TypeError, ValueError):
        return None
    inside = lambda root: real == root or real.startswith(root + os.sep)
    for live, journal in roots:
        if inside(live) and not inside(journal):
            return real
    return None


def _refuse(path):
    raise PublicationRefused(f"A staging step tried to write {os.fspath(path)} in place in the live world; "
                             "write the private copy by replacing the file, or list it in copy_files")


def _install_guard() -> None:
    import builtins
    import io
    with _GUARD_LOCK:
        _GUARD_STATE["count"] += 1
        if _GUARD_STATE["count"] > 1:
            return
        real_open, real_os_open = builtins.open, os.open
        _GUARD_STATE["saved"] = (builtins.open, io.open, os.open)

        def guarded_open(file, mode="r", *args, **kwargs):
            if any(flag in str(mode) for flag in "wax+") and _landing(file):
                _refuse(file)
            return real_open(file, mode, *args, **kwargs)

        def guarded_os_open(path, flags, *args, **kwargs):
            if flags & _WRITE_FLAGS and _landing(path):
                _refuse(path)
            return real_os_open(path, flags, *args, **kwargs)

        builtins.open = io.open = guarded_open
        os.open = guarded_os_open


def _remove_guard() -> None:
    import builtins
    import io
    with _GUARD_LOCK:
        _GUARD_STATE["count"] -= 1
        if _GUARD_STATE["count"] == 0:
            builtins.open, io.open, os.open = _GUARD_STATE["saved"]
            _GUARD_STATE["saved"] = None


@contextmanager
def _guard_live(world: Path):
    """Refuse, on this thread, any write that would land in the live world.

    The private copy is a mirror of links, so a callback that opens a file
    for writing in place (``np.savez_compressed(path)`` does) would write
    through the link into the live world. While the staging callbacks run,
    every ``open``/``os.open`` for writing on this thread whose real path is
    in the world, but not in the journal, is refused before it happens.
    Other threads pass straight through; the wrappers are installed once
    while any publication stages and removed when the last one finishes.
    """
    entry = (os.path.realpath(world), os.path.realpath(world / JOURNAL_DIR))
    roots = getattr(_GUARDED, "roots", None)
    if roots is None:
        roots = _GUARDED.roots = []
    roots.append(entry)
    _install_guard()
    try:
        yield
    finally:
        _remove_guard()
        roots.remove(entry)


# ---------------------------------------------------------------------------
# The transaction
# ---------------------------------------------------------------------------

def _new_txn() -> str:
    return uuid.uuid4().hex


def _validate_file(relative: str, path: Optional[Path]) -> None:
    category = covered(relative)
    if category is None or relative in INTERNAL_FILES:
        raise PublicationRefused(Text("A publication cannot write {file}.", file=relative))
    if path is None:
        return
    size = path.stat().st_size
    if size > MAX_CHANGE_BYTES:
        raise PublicationRefused(Text("{file} is larger than a publication may write.", file=relative))
    if relative.endswith(".json"):
        try:
            value = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError, UnicodeError) as error:
            raise PublicationRefused(Text("{file} is not valid JSON ({reason}).", file=relative,
                                          reason=str(error))) from error
        if not isinstance(value, (dict, list)):
            raise PublicationRefused(Text("{file} must hold a JSON object or list.", file=relative))
    elif relative.endswith(".npz"):
        import numpy as np
        try:
            with np.load(path, allow_pickle=False) as archive:
                for name in archive.files:
                    archive[name]
        except Exception as error:  # noqa: BLE001 - any unreadable archive is refused
            raise PublicationRefused(Text("{file} is not a readable array archive ({reason}).", file=relative,
                                          reason=str(error))) from error


def _run_bytes(run_record: Mapping[str, Any]) -> tuple[str, bytes]:
    if not isinstance(run_record, Mapping):
        raise PublicationRefused(Text("The run record must be an object."))
    run_id = run_record.get("run_id")
    if not isinstance(run_id, str) or not RUN_ID.fullmatch(run_id):
        raise PublicationRefused(Text("The run record needs a run id of letters, digits, hyphens or underscores."))
    try:
        encoded = json.dumps(run_record, sort_keys=True, separators=(",", ":"),
                             ensure_ascii=False, allow_nan=False).encode("utf-8")
    except (TypeError, ValueError) as error:
        raise PublicationRefused(Text("The run record cannot be saved ({reason}).", reason=str(error))) from error
    if len(encoded) > MAX_RUN_BYTES:
        raise PublicationRefused(Text("The run record is larger than a publication may write."))
    return run_id, encoded + b"\n"


def _published_revision(world: Path, txn: str) -> Optional[dict]:
    manifest = load_manifest(str(world)) or {}
    return next((row for row in manifest.get("revisions") or []
                 if (row.get("metadata") or {}).get("publication") == txn), None)


def _reseal(world: Path, copy: Path, changes: Mapping[str, Optional[Path]],
            numerical_validation: Optional[Mapping[str, Any]], txn: str) -> Optional[Path]:
    """The completion record for the new outputs, written into the copy."""
    from . import publication
    if not any(covered(name) == "output" for name in changes):
        return None
    if "publication_state.json" in changes:
        raise PublicationRefused("publication_state.json is resealed by the journal, not staged")
    checked = publication.verify(world)
    if not checked["verified"]:
        raise PublicationRefused(Text("The world's saved outputs do not verify as one build, so a publication "
                                      "cannot seal new ones over them ({reason}).", reason=str(checked["reason"])))
    record = dict(read_json(str(world / publication.FILENAME), {}) or {})
    files = dict(record["files"])
    for name, path in changes.items():
        if covered(name) != "output":
            continue
        deferred = record.get("deferred_maps") is True
        if path is None or (deferred and publication.on_demand_output(name)):
            files.pop(name, None)
        else:
            files[name] = publication.product_digest(path, name, deferred)
    if numerical_validation is not None:
        if not numerical_validation.get("integrity_passed", numerical_validation.get("passed")):
            raise PublicationRefused(Text("The published world data failed its saved-world checks."))
        record["validation"] = {key: numerical_validation.get(key) for key in
                                ("schema_version", "counts", "passed", "integrity_passed")}
        record.pop("validation_basis", None)
    else:
        record["validation_basis"] = record.get("validation_basis") or record.get("build_id")
    record.update(files=files, build_id=uuid.uuid4().hex, completed_at=time.time(),
                  published_by={"transaction": txn})
    record.pop("rolled_back", None)
    target = copy / publication.FILENAME
    if target.is_symlink() or target.exists():
        target.unlink()
    atomic_write_json(str(target), record)
    return target


def _undo_stacks(world: Path) -> dict:
    from .historical_maps import _read_undo
    return _read_undo(str(world))


def _transact(world: Path, *, stage: Callable[[Path], None], kind: str, label: Any,
              copy_files: Iterable[str] = (), validate: Optional[Callable[[Path], None]] = None,
              numerical_validation: Optional[Mapping[str, Any]] = None,
              link_undo: Optional[Callable[[Path, Dict[str, Dict[str, Optional[str]]], str], None]] = None,
              extra: Optional[Mapping[str, Any]] = None, reseal: bool = True) -> dict:
    """Stage, validate, journal, apply, mark and finish one publication.

    The caller holds the world's document lock.
    """
    _fault("before_stage")
    root = _journal_root(world)
    txn = _new_txn()
    folder = root / txn
    try:
        copy = _Copy(world, folder / COPY, copy_files)
        with _guard_live(world):
            stage(copy.root)
        copy.check_live()
        changes = copy.changes()
        for name, path in changes.items():
            _validate_file(name, path)
        before_sha = {name: _sha(world / name) for name in changes}
        after_sha = {name: (_sha(path) if path is not None else None) for name, path in changes.items()}
        seal = _reseal(world, copy.root, changes, numerical_validation, txn) if reseal else None
        if seal is not None:
            changes["publication_state.json"] = seal
            before_sha[seal.name] = _sha(world / seal.name)
            after_sha[seal.name] = _sha(seal)
        if link_undo is not None:
            with _guard_live(world):
                link_undo(copy.root, {name: {"before": before_sha[name], "after": after_sha[name]}
                                      for name in changes}, txn)
            copy.check_live()
            changes = copy.changes()
            for name, path in changes.items():
                _validate_file(name, path)
        if validate is not None:
            with _guard_live(world):
                validate(copy.root)
            copy.check_live()
        if not changes:
            raise PublicationRefused(Text("The publication changes nothing."))
        _fault("after_stage")
        # Prepare: before-images and the journal, durably, before any live change.
        before = folder / BEFORE
        rows = []
        for name in sorted(changes):
            live = world / name
            exists = live.is_file() and not live.is_symlink()
            if exists:
                _link_or_copy(live, before / name)
            rows.append({"path": name, "before": _sha(live) if exists else None,
                         "after": _sha(changes[name]) if changes[name] is not None else None})
        manifest = world / MANIFEST_NAME
        if manifest.is_file():
            _link_or_copy(manifest, before / MANIFEST_NAME)
        revisions = world / REVISION_DIR
        journal = {"schema_version": SCHEMA_VERSION, "transaction": txn, "phase": "prepared",
                   "kind": kind, "created_at": time.time(), "changes": rows,
                   "manifest": _sha(manifest) if manifest.is_file() else None,
                   "revisions_before": sorted(os.listdir(revisions)) if revisions.is_dir() else []}
        _write_durable(folder / JOURNAL, journal)
        _fault("after_prepare")
    except BaseException:
        if not (folder / JOURNAL).is_file():
            remove_tree(folder) if folder.exists() else None
        raise
    from .folder_access import moving
    try:
        revision = _apply(world, folder, journal, changes, kind=kind, label=label, txn=txn, extra=extra)
    except Exception:
        # Not a crash (that leaves the journal for recover): put the world
        # back now, while this request still holds the lock.
        if not (folder / MARKER).is_file():
            with moving(str(world)):
                _roll_back(world, folder, journal)
            remove_tree(folder)
        raise
    _finish(world, txn)
    return {"revision": revision, "transaction": txn, "changed": [row["path"] for row in journal["changes"]]}


def _apply(world: Path, folder: Path, journal: dict, changes: Mapping[str, Optional[Path]], *,
           kind: str, label: Any, txn: str, extra: Optional[Mapping[str, Any]]) -> dict:
    """Replace the files, record the revision and write the marker, readers held back."""
    from .folder_access import moving
    with moving(str(world)):
        journal["phase"] = "applying"
        _write_durable(folder / JOURNAL, journal)
        for index, row in enumerate(journal["changes"]):
            name, source = row["path"], changes[row["path"]]
            live = world / name
            if source is None:
                if live.is_file():
                    live.unlink()
            else:
                live.parent.mkdir(parents=True, exist_ok=True)
                replace_file(str(source), str(live))
            if index == 0:
                _fault("mid_apply")
        _fsync_dir(world)
        _fault("after_apply")
        metadata = {"publication": txn, **dict(extra or {})}
        revision = record_revision(str(world), kind=kind, label=label, extra=metadata, housekeeping=False)
        journal["revision"] = revision.get("id")
        _write_durable(folder / JOURNAL, journal)
        _fault("after_revision")
        marker = folder / MARKER
        with open(marker, "w", encoding="utf-8") as handle:
            handle.write(txn)
            handle.flush()
            os.fsync(handle.fileno())
        _fsync_dir(folder)
        _fault("after_marker")
    return revision


def _finish(world: Path, txn: str) -> None:
    """After the marker: keep the before-images for undo, clean up; idempotent."""
    root = _journal_root(world)
    folder = root / txn
    images = root / IMAGES / txn
    if (folder / BEFORE).is_dir() and not images.exists():
        (folder / BEFORE / MANIFEST_NAME).unlink(missing_ok=True)
        images.parent.mkdir(parents=True, exist_ok=True)
        replace_file(folder / BEFORE, images)
    _fault("mid_finish")
    if folder.exists():
        remove_tree(folder)
    try:
        revision_housekeeping(str(world))
    except OSError:
        pass
    _prune_images(world)
    invalidate(str(world))


def _roll_back(world: Path, folder: Path, journal: Mapping[str, Any]) -> None:
    """Put every file back as it was before the transaction; idempotent."""
    before = folder / BEFORE
    for row in journal.get("changes") or []:
        name = row["path"]
        if covered(name) is None:
            raise ValueError(f"The publication journal names an uncovered path: {name}")
        live = world / name
        if row["before"] is None:
            if live.is_file() or live.is_symlink():
                live.unlink()
            continue
        if _sha(live) == row["before"]:
            continue
        image = before / name
        if _sha(image) != row["before"]:
            raise ValueError(f"The kept copy of {name} is missing; the world cannot be put back")
        _put(image, live)
    image = before / MANIFEST_NAME
    if journal.get("manifest") and _sha(world / MANIFEST_NAME) != journal["manifest"]:
        if _sha(image) != journal["manifest"]:
            raise ValueError("The kept copy of the manifest is missing; the world cannot be put back")
        _put(image, world / MANIFEST_NAME)
    known = set(journal.get("revisions_before") or [])
    revisions = world / REVISION_DIR
    if revisions.is_dir():
        for name in os.listdir(revisions):
            if name not in known and (revisions / name).is_dir():
                remove_tree(revisions / name)
    _fsync_dir(world)


def recover(world_dir) -> Optional[dict]:
    """Finish or roll back an interrupted publication; None when there was none.

    Returns ``{"busy": True}`` when another writer holds the world: its
    publication is still live, and readers see the previous revision.
    """
    world = Path(world_dir)
    if not pending(world):
        return None
    try:
        with document_lock(str(world), timeout=0):
            return _recover_locked(world)
    except DocumentBusy:
        return {"busy": True}


def _recover_locked(world: Path) -> dict:
    from .folder_access import moving
    root = _journal_root(world)
    done = {"committed": [], "rolled_back": [], "abandoned": []}
    for entry in sorted(os.scandir(root), key=lambda item: item.name):
        if entry.name == IMAGES or not entry.is_dir(follow_symlinks=False):
            continue
        folder = Path(entry.path)
        journal = read_json(str(folder / JOURNAL), None)
        if (folder / MARKER).is_file() and isinstance(journal, dict):
            _fault("during_recovery")
            _finish(world, entry.name)
            done["committed"].append(entry.name)
        elif not isinstance(journal, dict) or journal.get("phase") == "prepared":
            remove_tree(folder)
            done["abandoned"].append(entry.name)
        else:
            with moving(str(world)):
                _fault("during_recovery")
                _roll_back(world, folder, journal)
            remove_tree(folder)
            _prune_images(world)
            invalidate(str(world))
            done["rolled_back"].append(entry.name)
    return done


# ---------------------------------------------------------------------------
# Caches
# ---------------------------------------------------------------------------

def invalidate(world_dir: str) -> None:
    """Drop the in-process caches that do not see file stamps, then the hooks."""
    calls = []
    try:
        from .manager import invalidate_search_index
        calls.append(lambda: invalidate_search_index(os.path.dirname(os.path.abspath(world_dir))))
    except ImportError:
        pass
    for module, name in (("omni_search", "forget"), ("name_baseline", "invalidate"),
                         ("stage_points", "invalidate")):
        try:
            function = getattr(__import__(f"world.{module}", fromlist=[name]), name)
        except (ImportError, AttributeError):
            continue
        calls.append(lambda function=function: function(world_dir))
    try:
        from .cell_data import clear_cache
        calls.append(clear_cache)
    except ImportError:
        pass
    calls.extend(lambda hook=hook: hook(world_dir) for hook in list(_HOOKS))
    for call in calls:
        try:
            call()
        except Exception:  # noqa: BLE001 - a cache that cannot be dropped is rebuilt on its own stamp
            pass


# ---------------------------------------------------------------------------
# Publishing an ES-1 run
# ---------------------------------------------------------------------------

def _stage_mapping(changes: Mapping[str, Optional[bytes]]) -> Callable[[Path], None]:
    def stage(copy: Path) -> None:
        for name, data in changes.items():
            target = copy / name
            if target.is_symlink() or target.exists():
                target.unlink()
            if data is None:
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(bytes(data))
    return stage


def publish(world_dir, staged_changes, run_record: Mapping[str, Any], chronicle_changes=None, *,
            label: Any, base_revision: Optional[str] = None,
            validate: Optional[Callable[[Path], None]] = None,
            numerical_validation: Optional[Mapping[str, Any]] = None,
            kind: str = "trade_accept", copy_files: Iterable[str] = ()) -> dict:
    """Publish an accepted run: features, outputs, run, Chronicle, undo and one revision.

    ``staged_changes`` is ``callable(copy)`` writing into the private copy, or
    ``{relative: bytes | None}``; ``chronicle_changes`` likewise a callable
    (for example ``lambda copy: living_history.file_verified_run(copy, run, state)``)
    or None. See docs/design/es1-publication-journal.md.
    """
    world = Path(world_dir)
    run_id, encoded = _run_bytes(run_record)
    if staged_changes is None:
        staged_changes = {}
    stage_features = (_stage_mapping(staged_changes) if isinstance(staged_changes, Mapping)
                      else staged_changes)
    recover(world)
    with document_lock(str(world), timeout=LOCK_TIMEOUT):
        if pending(world):
            _recover_locked(world)
        record_path = world / RUN_DIR / f"{run_id}.json"
        if record_path.is_file():
            if record_path.read_bytes() == encoded:
                manifest = load_manifest(str(world)) or {}
                existing = next((row for row in reversed(manifest.get("revisions") or [])
                                 if (row.get("metadata") or {}).get("trade_run") == run_id), None)
                return {"revision": existing, "transaction": None, "run_id": run_id,
                        "already": True, "changed": []}
            raise PublicationConflict(Text("This run was already accepted with different content. "
                                           "Preview the run again."))
        if base_revision is not None:
            active = (load_manifest(str(world)) or {}).get("active_revision")
            if active != base_revision:
                raise PublicationConflict(Text("The world changed after this run was previewed. "
                                               "Preview it again from the current world."))

        def stage(copy: Path) -> None:
            stage_features(copy)
            if chronicle_changes is not None:
                chronicle_changes(copy)
            target = copy / RUN_DIR / f"{run_id}.json"
            target.parent.mkdir(parents=True, exist_ok=True)
            if target.is_symlink() or target.exists():
                target.unlink()
            target.write_bytes(encoded)

        done = _transact(world, stage=stage, kind=kind, label=label, copy_files=copy_files,
                         validate=validate, numerical_validation=numerical_validation,
                         link_undo=lambda copy, files, txn: _push_linked(world, copy, files, txn, label),
                         extra={"trade_run": run_id})
    return {**done, "run_id": run_id, "already": False}


def _undo_label(label: Any) -> str:
    return str(label or "the published run")[:200]


def _push_linked(world: Path, copy: Path, files: Mapping[str, Mapping[str, Optional[str]]],
                 txn: str, label: Any) -> None:
    """Add the publication's linked entry to the Chronicle undo stack, in the copy."""
    from .historical_maps import _current, _fingerprint, _write_undo
    stacks = _undo_stacks(world)
    before = read_json(str(world / HISTORY_FILE), None)
    after = read_json(str(copy / HISTORY_FILE), None)
    if not _current(stacks, before):
        stacks = {"undo": [], "redo": []}
    linked_files = {name: dict(sides) for name, sides in files.items()
                    if name not in (UNDO_FILE, HISTORY_FILE)}
    stacks["undo"].append({"label": _undo_label(label), "doc": before, "after": _fingerprint(after),
                           "linked": {"transaction": txn, "images": txn, "files": linked_files}})
    stacks["redo"] = []
    target = copy / UNDO_FILE
    if target.is_symlink() or target.exists():
        target.unlink()
    _write_undo(str(copy), stacks)


# ---------------------------------------------------------------------------
# Joint undo and redo
# ---------------------------------------------------------------------------

def _referenced_images(world: Path) -> set:
    stacks = _undo_stacks(world)
    return {str((row.get("linked") or {}).get("images")) for name in ("undo", "redo")
            for row in stacks[name] if isinstance(row.get("linked"), Mapping)}


def _prune_images(world: Path) -> None:
    folder = _journal_root(world) / IMAGES
    if not folder.is_dir():
        return
    keep = _referenced_images(world)
    for entry in os.scandir(folder):
        if entry.name not in keep:
            remove_tree(Path(entry.path))
    try:
        if not any(folder.iterdir()):
            folder.rmdir()
            _journal_root(world).rmdir()
    except OSError:
        pass


def linked(world_dir, action: str) -> bool:
    """Whether the Chronicle's next Undo or Redo is a linked publication."""
    stacks = _undo_stacks(Path(world_dir))
    source = stacks["undo" if action == "undo" else "redo"]
    return bool(source) and isinstance(source[-1].get("linked"), Mapping)


def undo(world_dir) -> dict:
    """Take back the last publication: its files and its Chronicle together."""
    return step(world_dir, "undo")


def redo(world_dir) -> dict:
    """Publish again what :func:`undo` took back."""
    return step(world_dir, "redo")


def step(world_dir, action: str) -> dict:
    from .historical_maps import _current, _fingerprint, _stored, _write_undo
    world = Path(world_dir)
    recover(world)
    with document_lock(str(world), timeout=LOCK_TIMEOUT):
        if pending(world):
            _recover_locked(world)
        stacks = _undo_stacks(world)
        stored = _stored(str(world))
        if not _current(stacks, stored):
            _write_undo(str(world), {"undo": [], "redo": []})
            _prune_images(world)
            raise ValueError("The Chronicle has changed since (a history run or a rebuild), "
                             "so there is nothing left to undo.")
        source, target = ((stacks["undo"], stacks["redo"]) if action == "undo"
                          else (stacks["redo"], stacks["undo"]))
        if not source:
            raise ValueError("Nothing to undo" if action == "undo" else "Nothing to redo")
        entry = source[-1]
        link = entry.get("linked")
        if not isinstance(link, Mapping):
            raise ValueError("The next step is not a linked publication")
        files = link.get("files") or {}
        images = _journal_root(world) / IMAGES / str(link.get("images"))
        label = entry.get("label") or "the published run"
        for name, sides in sorted(files.items()):
            if covered(name) is None:
                raise UndoBlocked(f"The undo step names {name}, which a publication cannot write")
            current = _sha(world / name)
            if current != sides.get("after"):
                raise UndoBlocked(
                    Text("{file} changed after {label} (a later edit or rebuild). Undo would put older "
                         "work back over it, so nothing was changed.", file=name, label=label)
                    if action == "undo" else
                    Text("{file} changed after {label} (a later edit or rebuild). Redo would put older "
                         "work back over it, so nothing was changed.", file=name, label=label))
            if sides.get("before") is not None and _sha(images / name) != sides["before"]:
                raise UndoBlocked(Text("The kept copy of {file} for {label} is missing, so it cannot be put back.",
                                       file=name, label=label))
        document = entry.get("doc") or {}

        def stage(copy: Path) -> None:
            for name, sides in files.items():
                path = copy / name
                if path.is_symlink() or path.exists():
                    path.unlink()
                if sides.get("before") is not None:
                    _link_or_copy(images / name, path)
            history = copy / HISTORY_FILE
            if history.is_symlink() or history.exists():
                history.unlink()
            atomic_write_json(str(history), document)

        def relink(copy: Path, changed: Mapping[str, Mapping[str, Optional[str]]], txn: str) -> None:
            source.pop()
            swapped = {name: {"before": sides.get("after"), "after": sides.get("before")}
                       for name, sides in files.items()}
            target.append({"label": entry.get("label"), "doc": stored, "after": _fingerprint(document),
                           "linked": {"transaction": txn, "images": txn, "files": swapped}})
            path = copy / UNDO_FILE
            if path.is_symlink() or path.exists():
                path.unlink()
            _write_undo(str(copy), stacks)

        title = (Text("Undid {label}", label=label) if action == "undo"
                 else Text("Redid {label}", label=label))
        done = _transact(world, stage=stage, kind=f"publication_{action}", label=title,
                         link_undo=relink, extra={"restored_publication": link.get("transaction")},
                         reseal=False)
    from .historical_maps import load_historical_map
    result = load_historical_map(str(world), draft=True)
    result["stepped"] = {"action": action, "label": entry.get("label"), "linked": True,
                         "revision": (done["revision"] or {}).get("id")}
    return result
