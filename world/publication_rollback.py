"""A rebuild that does not finish puts the last good world back.

A rebuild replaces the world's files one by one from its commit point on, and
the saved-world checks run only once every file is written
(:func:`world.publication.finish`). When those checks failed, or anything
else stopped the build after its commit, the folder kept the failed build's
archive, maps, lore and edit list: every read served them, the Library called
the world incomplete and offered only a rebuild of the same edits, which
failed the same way.

So before a rebuild of a finished world writes anything, it keeps a copy of
every file a build writes -- an APFS clone where the disk can make one, which
costs nothing until the build replaces the file, else a plain copy -- and puts
those back if the build does not finish. What the build added is removed.
Files the author or another request writes while the build runs -- the
manuscripts, campaigns, chronicle and other Compendium notes, the brief, the
revision history, the manifest, exports the author asked for -- are outside
the copy and never put back.
"""
from __future__ import annotations

import os
from pathlib import Path
import shutil

from .manifest import atomic_write_json, load_json
from .windows_safe import remove_tree, replace_file

FOLDER = ".publication-rollback"
RECORD = "rollback.json"
SCHEMA_VERSION = 1
#: Files the author also writes that a rebuild rewrites after its commit:
#: the edit list it folds the new edits into (kept, a retry would apply
#: them twice) and the lore edits whose prose links follow renamed places.
#: The other author files (world/precommit_hold.py's NOT_RESTORED) are never
#: put back, unless the completion record covers them.
BUILD_WRITTEN_AUTHORED = frozenset({"overrides.json", "lore_overrides.json"})
#: The bundles and folders a build delivers among the export category.
BUILD_WRITTEN_EXPORTS = frozenset({"realm_handbooks.zip", "vectors_bundle.zip"})
BUILD_WRITTEN_EXPORT_DIRS = frozenset({"handbooks", "vectors"})
#: Caches a build writes and the next build reads: the kept simulation a
#: story-only rebuild starts from, the generated Compendium pages and the
#: record of the vault kit's pages drawn among them (world/obsidian_kit.py
#: ``STATE``), which must be put back with those pages.
BUILD_WRITTEN_CACHES = (".stage-cache/", "codex/_generated/", ".export-cache/obsidian-kit.json")


def _kept(relative: str) -> bool:
    """Whether a world-relative file is one a build writes and may put back."""
    from .edit_session import FILENAME as SESSION_MARKER
    from .precommit_hold import NOT_RESTORED
    from .publication import FILENAME as JOURNAL, RECORD_FILES
    from .storage import TEMP_PREFIXES, classify_path

    top = relative.split("/", 1)[0]
    name = relative.rsplit("/", 1)[-1]
    if relative in {"world.json", JOURNAL, SESSION_MARKER} or name.startswith(TEMP_PREFIXES):
        return False
    if relative in RECORD_FILES or relative in BUILD_WRITTEN_AUTHORED:
        return True
    if relative in NOT_RESTORED:
        return False
    category = classify_path(relative)
    if category == "derived_cache":
        return relative.startswith(BUILD_WRITTEN_CACHES)
    if category == "exports":
        return relative in BUILD_WRITTEN_EXPORTS or top in BUILD_WRITTEN_EXPORT_DIRS
    if category in {"canonical", "atlas_plates"}:
        # Private folders (a terrain install's staging, this copy) keep
        # their own recovery protocols.
        return not top.startswith(".")
    return False


def _walk(root: Path) -> tuple[list[str], list[str]]:
    """The build's files beneath ``root``, and the folders that hold them."""
    found, folders = [], []
    for parent, dirs, files in os.walk(root, followlinks=False):
        here = Path(parent)
        if here == root:
            dirs[:] = [name for name in dirs if name != FOLDER]
        else:
            relative = here.relative_to(root).as_posix()
            if _kept(relative + "/_"):
                folders.append(relative)
        for name in files:
            path = here / name
            if path.is_symlink():
                continue
            relative = path.relative_to(root).as_posix()
            if _kept(relative):
                found.append(relative)
    return sorted(found), folders


def _signature(path: Path) -> list[int]:
    status = path.stat()
    return [status.st_size, status.st_mtime_ns]


def _copy(source: Path, target: Path) -> None:
    """A clone keeps the bytes and the times; a copy keeps both too."""
    from .version_update import _clonefile
    clone = _clonefile()
    if clone is not None and clone(os.fsencode(source), os.fsencode(target), 0) == 0:
        return
    shutil.copy2(source, target)


def _holding(root: Path) -> Path:
    return root / FOLDER


def discard(world_dir) -> None:
    """Drop any kept copy: its build finished, or never wrote."""
    folder = _holding(Path(world_dir))
    if folder.is_symlink():
        folder.unlink()
    elif folder.exists():
        remove_tree(folder)


def keep(world_dir, build_id: str, journal: dict) -> bool:
    """Copy what a build may replace, before it writes anything.

    ``journal`` is the completion record the world had, which goes back with
    the files. Returns False, keeping nothing, when the copy cannot be made
    (a full disk); the build then runs as it did before there was a copy.
    """
    root = Path(world_dir)
    discard(root)
    folder = _holding(root) / "files"
    kept = {}
    try:
        files, folders = _walk(root)
        for relative in files:
            source = root / relative
            target = folder / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            _copy(source, target)
            kept[relative] = _signature(source)
        atomic_write_json(str(_holding(root) / RECORD), {
            "schema_version": SCHEMA_VERSION, "build_id": build_id, "files": kept,
            "folders": folders, "journal": journal})
    except OSError:
        try:
            discard(root)
        except OSError:
            pass
        return False
    return True


def _kept_record(root: Path, build_id: str) -> dict | None:
    try:
        record = load_json(_holding(root) / RECORD)
    except (OSError, ValueError):
        return None
    if (isinstance(record, dict) and record.get("schema_version") == SCHEMA_VERSION
            and record.get("build_id") == build_id and isinstance(record.get("files"), dict)
            and isinstance(record.get("journal"), dict)):
        return record
    return None


def put_back(world_dir, build_id: str) -> dict | None:
    """Make the world's build files the kept ones again.

    Returns the copy's record, whose ``journal`` is the completion record
    the world had, or None when nothing was put back.

    Each file goes back whole, and a file already put back is recognised by
    its kept size and time, so a process exit part way through is finished by
    running this again. Nothing is changed when the copy is not this build's
    or has lost a file it still needs.
    """
    root = Path(world_dir)
    record = _kept_record(root, build_id)
    if record is None:
        return None
    folder = _holding(root) / "files"
    kept = {name: list(value) for name, value in record["files"].items()}
    for relative, signature in kept.items():
        if not (folder / relative).is_file() and not (
                (root / relative).is_file() and _signature(root / relative) == signature):
            return None
    files, folders = _walk(root)
    for relative in files:
        if relative not in kept:
            (root / relative).unlink()
    for relative, signature in kept.items():
        source, target = folder / relative, root / relative
        if not source.is_file():
            continue
        if target.is_file() and _signature(target) == signature:
            source.unlink()
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        replace_file(source, target)
    # Folders the build made, now empty, go with the files it added.
    before = set(record.get("folders") or [])
    for relative in sorted(folders, key=len, reverse=True):
        folder_path = root / relative
        if relative not in before and folder_path.is_dir() and not any(folder_path.iterdir()):
            folder_path.rmdir()
    discard(root)
    return record

