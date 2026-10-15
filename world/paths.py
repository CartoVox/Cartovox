"""Runtime paths shared by source checkouts and packaged desktop builds.

Source runs deliberately keep their generated projects in the repository's
ignored ``worlds/`` folder.  A frozen desktop app cannot write beside its
executable (and must never write inside a macOS ``.app`` bundle), so it uses
the operating system's per-user application-data directory instead.
"""

from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
import threading
from pathlib import Path
from typing import Mapping, Optional


APP_NAME = "CartoVox"
DATA_DIR_ENV = "CARTOVOX_DATA_DIR"
STORAGE_PREFERENCE_FILENAME = "storage-location.json"


def project_root() -> Path:
    """Return the source checkout root."""
    return Path(__file__).resolve().parent.parent


def resource_root() -> Path:
    """Return the read-only root containing bundled web and source assets."""
    bundle_root = getattr(sys, "_MEIPASS", None)
    return Path(bundle_root).resolve() if bundle_root else project_root()


def user_data_root(
    *,
    platform: Optional[str] = None,
    environ: Optional[Mapping[str, str]] = None,
    home: Optional[Path] = None,
) -> Path:
    """Return the conventional writable data directory for one platform.

    Optional arguments make the platform rules testable without pretending a
    macOS build can create or validate a Windows executable.
    """
    platform = platform or sys.platform
    environ = environ or os.environ
    home = Path(home) if home is not None else Path.home()

    if platform == "darwin":
        return home / "Library" / "Application Support" / APP_NAME
    if platform.startswith("win"):
        base = environ.get("LOCALAPPDATA") or environ.get("APPDATA")
        return Path(base) / APP_NAME if base else home / "AppData" / "Local" / APP_NAME

    xdg = environ.get("XDG_DATA_HOME")
    return (Path(xdg) if xdg else home / ".local" / "share") / "cartovox"


def data_root() -> Path:
    """Return the active writable root.

    ``CARTOVOX_DATA_DIR`` is also useful for portable builds, automated
    tests, and support sessions.  Development retains the historic repository
    layout; only frozen applications switch to the user-data convention.
    """
    override = os.environ.get(DATA_DIR_ENV)
    if override:
        return Path(override).expanduser().resolve()
    if getattr(sys, "frozen", False):
        preferred = preferred_data_root()
        return preferred if preferred is not None else user_data_root()
    return project_root()


def storage_preference_path() -> Path:
    """Stable pointer kept outside a user-selected world-data folder."""
    return user_data_root() / STORAGE_PREFERENCE_FILENAME


def preferred_data_root() -> Path | None:
    """Read the installed app's optional storage location defensively."""
    path = storage_preference_path()
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
        raw = payload.get("data_root") if isinstance(payload, dict) else None
        target = Path(str(raw)).expanduser().resolve() if raw else None
        return target if target and target.is_dir() else None
    except (OSError, TypeError, ValueError):
        return None


#: Everything under the data root that moves with it when the author picks a
#: new save folder. A shared library missing here would stay behind silently.
LIBRARY_FOLDERS = ('worlds', 'scenes', 'structure-library', 'artwork-library',
                   'style-library', 'drawing-drafts', 'tracing-drafts', 'inbox', '.notes-inbox-location.json')


def _stamp(path: Path):
    """What a copy of ``path`` must still match: each entry's kind, size,
    modification time and inode. Unreadable reads as changed."""
    def entry(item):
        info = item.lstat()
        return info.st_mode, info.st_size, info.st_mtime_ns, info.st_ino
    try:
        rows = [('', entry(path))]
        if path.is_dir() and not path.is_symlink():
            for folder, folders, files in os.walk(path):
                folders.sort()
                for name in sorted(folders + files):
                    item = Path(folder) / name
                    rows.append((item.relative_to(path).as_posix(), entry(item)))
        return rows
    except OSError:
        return object()  # never equal: copy it again


class _LibraryCopy:
    """Worlds, scenes and the shared libraries copied while CartoVox keeps
    working, then brought level under the libraries' locks.

    ``copy`` runs without the document transaction lock, so every save and
    read goes on through a long copy. ``settle`` is called holding the
    locks: whatever changed, appeared or went away since its copy is copied
    again or removed, so the destination matches the source at the switch.
    """

    def __init__(self, source: Path, destination: Path) -> None:
        self.source, self.destination = source, destination
        self.copied: dict = {}  # (library, name) -> (target, stamp of what was copied)

    def _entries(self) -> dict:
        entries = {}
        for library in LIBRARY_FOLDERS:
            source_library, destination_library = self.source / library, self.destination / library
            if source_library.is_symlink() or destination_library.is_symlink():
                raise ValueError('Library folders must not be symbolic links')
            if source_library.is_file():
                entries[(library, '')] = (source_library, destination_library)
                continue
            destination_library.mkdir(parents=True, exist_ok=True)
            if source_library.is_dir():
                entries.update(((library, child.name), (child, destination_library / child.name))
                               for child in source_library.iterdir())
        return entries

    def _copy(self, key, child: Path, target: Path) -> None:
        if target.is_dir() and not target.is_symlink():
            shutil.rmtree(target)
        elif target.exists() or target.is_symlink():
            target.unlink()
        stamp = _stamp(child)
        # Registered before copying, so a failed copy cannot block a retry.
        self.copied[key] = (target, stamp)
        if child.is_dir():
            shutil.copytree(child, target)
        elif child.is_file():
            shutil.copy2(child, target)

    def copy(self) -> None:
        entries = self._entries()
        conflicts = [f'{library}/{name}' if name else library for (library, name), (_, target) in entries.items()
                     if target.exists() or target.is_symlink()]
        if conflicts:
            raise ValueError(
                "The selected folder already contains matching CartoVox library "
                f"entries: {', '.join(sorted(conflicts)[:5])}")
        for key, (child, target) in entries.items():
            self._copy(key, child, target)

    def settle(self) -> int:
        from contextlib import ExitStack
        from .document_lock import document_lock
        entries = self._entries()
        for key in [key for key in self.copied if key not in entries]:
            target, _ = self.copied.pop(key)
            shutil.rmtree(target) if target.is_dir() else target.unlink(missing_ok=True)
        for key, (child, target) in entries.items():
            if key in self.copied and self.copied[key][1] == _stamp(child):
                continue
            if key not in self.copied and (target.exists() or target.is_symlink()):
                raise ValueError(f'The selected folder gained a matching CartoVox library entry: {key[0]}/{key[1]}')
            with ExitStack() as snapshot:
                if key[0] == 'scenes' and child.is_dir():
                    # Direct map saves in another process also need a
                    # coherent per-scene asset snapshot.
                    folders = sorted(child.glob('scene_*')) if child.name == '.trash' else [child]
                    for folder in folders:
                        snapshot.enter_context(document_lock(folder))
                self._copy(key, child, target)
        return sum(1 for (library, name), (target, _) in self.copied.items()
                   if library == 'worlds' and not name.startswith('.') and target.is_dir())

    def discard(self) -> None:
        for target, _ in reversed(list(self.copied.values())):
            if target.is_dir() and not target.is_symlink():
                shutil.rmtree(target, ignore_errors=True)
            else:
                try:
                    target.unlink()
                except OSError:
                    pass


def _copy_world_library(source: Path, destination: Path) -> int:
    """Copy worlds, scenes and the shared libraries; return the number of copied worlds."""
    copy = _LibraryCopy(source, destination)
    try:
        copy.copy()
        return copy.settle()
    except (OSError, shutil.Error, ValueError):
        copy.discard()
        raise


# One save-folder change at a time in this process; the copy itself holds no
# document lock, so this keeps two changes from copying into each other.
_SWITCH = threading.Lock()


def set_data_root_preference(target: Path, *, copy_worlds: bool = True) -> dict:
    """Copy the libraries, then switch roots while both scene namespaces are quiescent.

    The copy holds no document lock, so saves in every world and scene go on
    through a copy of many gigabytes; only the final settle and pointer
    commit hold both namespaces (and with them every document transaction).
    """
    from contextlib import ExitStack
    from .scene_library_lock import library_lock
    destination = Path(target).expanduser().resolve()
    current = data_root()
    if destination.exists() and not destination.is_dir():
        raise ValueError("The selected save location is not a folder")
    if any(destination == current / library or current / library in destination.parents
           for library in LIBRARY_FOLDERS):
        raise ValueError(
            "Choose a folder outside the current Worlds, Scenes, Structure Library, Artwork Library and Style Library folders")
    # Check the original paths too: resolve must not turn a symlink into a
    # permitted scene namespace before the library guard sees it.
    if (current / 'scenes').is_symlink() or (destination / 'scenes').is_symlink():
        raise ValueError('Library folders must not be symbolic links')
    with _SWITCH:
        destination.mkdir(parents=True, exist_ok=True)
        try:
            with tempfile.NamedTemporaryFile(
                    prefix=".atlas-write-test-", dir=destination, delete=True):
                pass
        except OSError as exc:
            raise ValueError(f"CartoVox cannot write to that folder: {exc}") from exc
        if destination == current:
            return {"data_root": str(destination), "copied_worlds": 0,
                    "changed": False}
        copy = _LibraryCopy(current, destination) if copy_worlds else None
        try:
            if copy:
                copy.copy()
            # A→B and B→A switches acquire the same order. Both claims last
            # through the pointer commit; no process sees a half-settled scene.
            libraries = sorted({(current / 'scenes').resolve(), (destination / 'scenes').resolve()}, key=str)
            with ExitStack() as stack:
                for library in libraries:
                    stack.enter_context(library_lock(library))
                if data_root() != current:
                    raise ValueError('The save folder changed in another request. Retry using its current location.')
                copied = copy.settle() if copy else 0
                _write_preference(destination, current)
        except BaseException:
            if copy:
                copy.discard()
            raise
    return {"data_root": str(destination), "copied_worlds": copied,
            "changed": True, "previous_data_root": str(current),
            "old_data_retained": True}


def _write_preference(destination: Path, current: Path) -> None:
    pointer = storage_preference_path()
    pointer.parent.mkdir(parents=True, exist_ok=True)
    temporary = pointer.with_suffix(pointer.suffix + ".tmp")
    temporary.write_text(json.dumps({
        "schema_version": 1,
        "data_root": str(destination),
        "previous_data_root": str(current),
        "old_data_retained": True,
    }, indent=2) + "\n", encoding="utf-8")
    os.replace(temporary, pointer)


def worlds_root() -> Path:
    return data_root() / "worlds"


def logs_root() -> Path:
    return data_root() / "logs"


def resource_path(*parts: str) -> Path:
    return resource_root().joinpath(*parts)
