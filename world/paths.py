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


def _copy_world_library(source: Path, destination: Path) -> int:
    """Copy worlds, scenes and the shared libraries; return the number of copied worlds."""
    entries = []
    for library in LIBRARY_FOLDERS:
        source_library, destination_library = source / library, destination / library
        if source_library.is_symlink() or destination_library.is_symlink():
            raise ValueError('Library folders must not be symbolic links')
        destination_library.mkdir(parents=True, exist_ok=True)
        if source_library.is_dir():
            entries.extend((child, destination_library / child.name, library)
                           for child in source_library.iterdir())
    conflicts = [f'{library}/{child.name}' for child, target, library in entries
                 if target.exists() or target.is_symlink()]
    if conflicts:
        raise ValueError(
            "The selected folder already contains matching CartoVox library "
            f"entries: {', '.join(sorted(conflicts)[:5])}")
    copied = 0
    created: list[Path] = []
    try:
        for child, target, library in entries:
            # Register partial copies too, so a failed copy cannot block retry.
            created.append(target)
            if child.is_dir():
                from contextlib import ExitStack
                from .document_lock import document_lock
                with ExitStack() as snapshot:
                    if library == 'scenes':
                        # The namespace claim blocks member moves; direct map
                        # saves also need a coherent per-scene asset snapshot.
                        folders = sorted(child.glob('scene_*')) if child.name == '.trash' else [child]
                        for folder in folders:
                            snapshot.enter_context(document_lock(folder))
                    shutil.copytree(child, target)
                if library == 'worlds' and not child.name.startswith("."):
                    copied += 1
            elif child.is_file():
                shutil.copy2(child, target)
    except (OSError, shutil.Error):
        for target in reversed(created):
            if target.is_dir():
                shutil.rmtree(target, ignore_errors=True)
            else:
                try:
                    target.unlink()
                except OSError:
                    pass
        raise
    return copied


def set_data_root_preference(target: Path, *, copy_worlds: bool = True) -> dict:
    """Copy/switch roots while both scene namespaces are quiescent."""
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
    # A→B and B→A copies acquire the same order. Keep both claims through the
    # pointer commit; no process can create a half-copied destination scene.
    libraries = sorted({(current / 'scenes').resolve(), (destination / 'scenes').resolve()}, key=str)
    # Check the original paths too: resolve must not turn a symlink into a
    # permitted scene namespace before the library guard sees it.
    if (current / 'scenes').is_symlink() or (destination / 'scenes').is_symlink():
        raise ValueError('Library folders must not be symbolic links')
    with ExitStack() as stack:
        for library in libraries:
            stack.enter_context(library_lock(library))
        if data_root() != current:
            raise ValueError('The save folder changed in another request. Retry using its current location.')
        return _set_data_root_preference(destination, current, copy_worlds=copy_worlds)


def _set_data_root_preference(target: Path, current: Path, *, copy_worlds: bool) -> dict:
    """Select a writable installed-app data root without deleting old data."""
    destination = Path(target).expanduser().resolve()
    if any(destination == current / library or current / library in destination.parents
           for library in LIBRARY_FOLDERS):
        raise ValueError(
            "Choose a folder outside the current Worlds, Scenes, Structure Library, Artwork Library and Style Library folders")
    if destination.exists() and not destination.is_dir():
        raise ValueError("The selected save location is not a folder")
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
    copied = _copy_world_library(current, destination) if copy_worlds else 0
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
    return {"data_root": str(destination), "copied_worlds": copied,
            "changed": True, "previous_data_root": str(current),
            "old_data_retained": True}


def worlds_root() -> Path:
    return data_root() / "worlds"


def logs_root() -> Path:
    return data_root() / "logs"


def resource_path(*parts: str) -> Path:
    return resource_root().joinpath(*parts)
