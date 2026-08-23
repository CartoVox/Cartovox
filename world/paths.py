"""Runtime paths shared by source checkouts and packaged desktop builds.

Source runs deliberately keep their generated projects in the repository's
ignored ``worlds/`` folder.  A frozen desktop app cannot write beside its
executable (and must never write inside a macOS ``.app`` bundle), so it uses
the operating system's per-user application-data directory instead.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Mapping, Optional


APP_NAME = "Atlas Studio"
DATA_DIR_ENV = "ATLAS_STUDIO_DATA_DIR"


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
        return user_data_root()
    return project_root()


def worlds_root() -> Path:
    return data_root() / "worlds"


def logs_root() -> Path:
    return data_root() / "logs"


def resource_path(*parts: str) -> Path:
    return resource_root().joinpath(*parts)
