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


APP_NAME = "Atlas Studio"
DATA_DIR_ENV = "ATLAS_STUDIO_DATA_DIR"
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
    return (Path(xdg) if xdg else home / ".local" / "share") / "atlas-studio"


def data_root() -> Path:
    """Return the active writable root.

    ``ATLAS_STUDIO_DATA_DIR`` is also useful for portable builds, automated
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


def _copy_world_library(source: Path, destination: Path) -> int:
    """Copy, never move or overwrite, worlds when changing save location."""
    source_worlds = source / "worlds"
    destination_worlds = destination / "worlds"
    if not source_worlds.is_dir():
        destination_worlds.mkdir(parents=True, exist_ok=True)
        return 0
    destination_worlds.mkdir(parents=True, exist_ok=True)
    children = list(source_worlds.iterdir())
    conflicts = [child.name for child in children
                 if (destination_worlds / child.name).exists()]
    if conflicts:
        raise ValueError(
            "The selected folder already contains matching Atlas library "
            f"entries: {', '.join(sorted(conflicts)[:5])}")
    copied = 0
    created: list[Path] = []
    try:
        for child in children:
            target = destination_worlds / child.name
            if child.is_dir():
                shutil.copytree(child, target)
                created.append(target)
                if not child.name.startswith("."):
                    copied += 1
            elif child.is_file():
                shutil.copy2(child, target)
                created.append(target)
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
    """Select a writable installed-app data root without deleting old data."""
    destination = Path(target).expanduser().resolve()
    if destination.exists() and not destination.is_dir():
        raise ValueError("The selected save location is not a folder")
    destination.mkdir(parents=True, exist_ok=True)
    try:
        with tempfile.NamedTemporaryFile(
                prefix=".atlas-write-test-", dir=destination, delete=True):
            pass
    except OSError as exc:
        raise ValueError(f"Atlas cannot write to that folder: {exc}") from exc

    current = data_root()
    if destination == current:
        return {"data_root": str(destination), "copied_worlds": 0,
                "changed": False}
    current_worlds = current / "worlds"
    if destination == current_worlds or current_worlds in destination.parents:
        raise ValueError(
            "Choose a folder outside the current Worlds folder")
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
