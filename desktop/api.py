"""Small, allowlisted bridge between the dashboard and the native shell.

The web dashboard remains usable in an ordinary browser.  Packaged desktop
builds add this object through pywebview so non-technical testers can find
their local files and assemble a privacy-conscious support bundle without
using a terminal.
"""

from __future__ import annotations

import json
import logging
import os
import platform
import shutil
import subprocess
import sys
import threading
import urllib.request
import webbrowser
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Optional

from desktop.lifecycle import DesktopSession, LOGGER_NAME
from desktop.updater import UpdateManager
from desktop.version import APP_DISPLAY_NAME, APP_VERSION
from world.import_limits import import_limit
from world.paths import (
    data_root, set_data_root_preference, user_data_root, worlds_root,
)


PathOpener = Callable[[Path], None]
UrlOpener = Callable[[str], bool]
CloseScheduler = Callable[[float, Callable[[], None]], None]
FolderPicker = Callable[[], Optional[Path]]
# Beta support is the Discord server and nothing else: one place testers are
# actually read, rather than an issue tracker nobody watches.
FEEDBACK_URL = "https://discord.gg/nGNatfuXe"


def _schedule_close(delay: float, action: Callable[[], None]) -> None:
    timer = threading.Timer(delay, action)
    timer.daemon = True
    timer.start()


def _open_folder(path: Path) -> None:
    """Open one validated directory with the operating system's file browser."""
    if sys.platform == "darwin":
        subprocess.Popen(["open", str(path)])
    elif os.name == "nt":
        os.startfile(str(path))  # type: ignore[attr-defined]
    else:
        subprocess.Popen(["xdg-open", str(path)])


def _pick_folder() -> Optional[Path]:
    """Ask the active native window for one directory, if available."""
    import webview

    windows = getattr(webview, "windows", ())
    if not windows:
        raise RuntimeError("The CartoVox window is not ready.")
    selected = windows[0].create_file_dialog(webview.FOLDER_DIALOG)
    if not selected:
        return None
    raw = selected[0] if isinstance(selected, (list, tuple)) else selected
    return Path(str(raw))


class DesktopApi:
    """Native actions intentionally limited to CartoVox-owned directories."""

    def __init__(
        self,
        session: DesktopSession,
        *,
        path_opener: Optional[PathOpener] = None,
        url_opener: Optional[UrlOpener] = None,
        update_manager: Optional[UpdateManager] = None,
        window_closer: Optional[Callable[[], None]] = None,
        close_scheduler: Optional[CloseScheduler] = None,
        folder_picker: Optional[FolderPicker] = None,
    ):
        # Keep the lifecycle object out of pywebview's recursively exposed JS
        # surface; only the allowlisted methods on this bridge are public.
        self._session = session
        self._path_opener = path_opener or _open_folder
        self._url_opener = url_opener or (
            lambda url: bool(webbrowser.open(url, new=2))
        )
        self._updates = update_manager or UpdateManager(session.app_data_dir)
        self._window_closer = window_closer
        self._close_scheduler = close_scheduler or _schedule_close
        self._folder_picker = folder_picker or _pick_folder

    @property
    def _folders(self) -> dict[str, Path]:
        return {
            "data": data_root(),
            "worlds": worlds_root(),
            "logs": self._session.log_path.parent,
            "support": self._session.app_data_dir / "support",
        }

    @staticmethod
    def _world_count(path: Path) -> int:
        if not path.is_dir():
            return 0
        return sum(
            1
            for child in path.iterdir()
            if child.is_dir() and not child.name.startswith(".")
        )

    def get_app_info(self) -> dict:
        """Return presentation-safe details for the About/support panel."""
        folders = self._folders
        from world.generation_preflight import disk_space
        storage = disk_space(folders["data"])
        source_limit = import_limit(folders["worlds"])
        return {
            "ok": True,
            "name": APP_DISPLAY_NAME,
            "version": APP_VERSION,
            "packaged": bool(getattr(sys, "frozen", False)),
            "platform": platform.system() or sys.platform,
            "architecture": platform.machine() or "unknown",
            "data_path": str(folders["data"]),
            "worlds_path": str(folders["worlds"]),
            "logs_path": str(folders["logs"]),
            "world_count": self._world_count(folders["worlds"]),
            # Capacity only: no filenames or world content cross the native
            # bridge.  The generation preflight can therefore show free disk
            # in the installed shell without broad filesystem access.
            "disk_free_bytes": storage["free_bytes"],
            "disk_total_bytes": storage["total_bytes"],
            "import_source_limit_bytes": source_limit["source_bytes"],
            "import_source_limit_mb": source_limit["source_mb"],
            "custom_data_path": bool(
                getattr(sys, "frozen", False)
                and folders["data"].resolve() != user_data_root().resolve()),
            "updates_supported": self._updates.supported,
        }

    def change_data_folder(self) -> dict:
        """Choose a new installed-app library root and copy worlds and scenes."""
        if not getattr(sys, "frozen", False):
            return {
                "ok": False,
                "error": "Save-folder changes are available after installation.",
            }
        if self._session.active_jobs():
            return {
                "ok": False,
                "error": (
                    "A world operation is still running. Let it finish or "
                    "cancel it before changing the save folder."),
            }
        try:
            selected = self._folder_picker()
            if selected is None:
                return {"ok": False, "cancelled": True}
            result = set_data_root_preference(selected, copy_worlds=True)
            info = self.get_app_info()
            copied = int(result.get("copied_worlds", 0))
            if result.get("changed"):
                message = (
                    f"Save folder changed. Copied {copied} "
                    f"world{'s' if copied != 1 else ''} and the scene library; the old files were "
                    "kept as a safety copy.")
            else:
                message = "That folder is already CartoVox's save folder."
            return {"ok": True, **result, "app_info": info,
                    "message": message}
        except (OSError, RuntimeError, ValueError, shutil.Error) as exc:
            logging.getLogger(LOGGER_NAME).warning(
                "Could not change CartoVox save folder: %s", exc)
            return {"ok": False, "error": str(exc)}

    def check_for_updates(self, force: bool = False) -> dict:
        """Check the allowlisted GitHub Releases feed, cached for daily startup."""
        return self._updates.check(force=bool(force))

    def download_update(self) -> dict:
        """Download only the current platform installer and verify its SHA-256."""
        return self._updates.download()

    def open_downloaded_update(self) -> dict:
        """Open a verified installer, then retire the old app process safely."""
        jobs = self._session.active_jobs()
        if jobs:
            return {
                "ok": False,
                "error": (
                    "A world operation is still running. Let it finish or cancel it "
                    "before installing the update."
                ),
            }
        result = self._updates.open_installer()
        if result.get("ok") and self._window_closer is not None:
            self._close_scheduler(0.4, self._window_closer)
            result["closing"] = True
            result["message"] = (
                "Installer opened. CartoVox will now close so the old service "
                "cannot remain underneath the updated dashboard."
            )
        return result

    def open_update_release_page(self) -> dict:
        """Open the project's validated GitHub release page in the default browser."""
        return self._updates.open_release_page()

    def open_feedback_page(self) -> dict:
        """Open the one fixed support-server URL; arbitrary URLs are forbidden."""
        try:
            if not self._url_opener(FEEDBACK_URL):
                raise RuntimeError("The browser did not open the feedback page.")
            return {"ok": True, "url": FEEDBACK_URL}
        except (OSError, RuntimeError) as exc:
            logging.getLogger(LOGGER_NAME).warning(
                "Could not open feedback page: %s", exc
            )
            return {"ok": False, "error": str(exc)}

    def open_folder(self, kind: str) -> dict:
        """Open a known CartoVox directory; arbitrary paths never cross the bridge."""
        target = self._folders.get(str(kind))
        if target is None:
            return {"ok": False, "error": "Unknown CartoVox folder."}
        try:
            target.mkdir(parents=True, exist_ok=True)
            self._path_opener(target)
            return {"ok": True, "path": str(target)}
        except BaseException as exc:
            logging.getLogger(LOGGER_NAME).exception("Could not open %s folder", kind)
            return {"ok": False, "error": f"Could not open that folder: {exc}"}

    def _server_snapshot(self) -> dict:
        result = {"reachable": False, "active_job_count": 0, "safe_to_close": None}
        try:
            with urllib.request.urlopen(
                f"{self._session.url}/api/app-state", timeout=1.0
            ) as response:
                payload = json.load(response)
            jobs = payload.get("active_jobs", [])
            result.update({
                "reachable": response.status == 200,
                "active_job_count": len(jobs) if isinstance(jobs, list) else 0,
                "safe_to_close": bool(payload.get("safe_to_close")),
            })
        except (OSError, TimeoutError, ValueError, RuntimeError):
            logging.getLogger(LOGGER_NAME).warning(
                "Support bundle could not query the local server"
            )
        return result

    def _redact_log(self, text: str) -> str:
        replacements: dict[str, str] = {}
        for label, path in (
            ("<ATLAS_WORLDS>", worlds_root()),
            ("<ATLAS_STATE>", self._session.app_data_dir),
            ("<ATLAS_DATA>", data_root()),
            ("<HOME>", Path.home()),
        ):
            raw = str(path)
            if raw:
                replacements[raw] = label
                replacements[raw.replace("\\", "/")] = label
        for raw in sorted(replacements, key=len, reverse=True):
            text = text.replace(raw, replacements[raw])
        return text

    def _next_bundle_path(self) -> Path:
        folder = self._folders["support"]
        folder.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
        candidate = folder / f"cartovox-diagnostics-{stamp}.zip"
        suffix = 2
        while candidate.exists():
            candidate = folder / f"cartovox-diagnostics-{stamp}-{suffix}.zip"
            suffix += 1
        return candidate

    def create_diagnostics_bundle(self) -> dict:
        """Create and reveal a compact bundle that never includes world files."""
        try:
            target = self._next_bundle_path()
            folders = self._folders
            from world.upsample import scaled_cache_library_diagnostics
            cache_diagnostics = scaled_cache_library_diagnostics(
                str(folders["worlds"]))
            report = {
                "schema_version": 2,
                "created_utc": datetime.now(timezone.utc).isoformat(),
                "application": {
                    "name": APP_DISPLAY_NAME,
                    "version": APP_VERSION,
                    "packaged": bool(getattr(sys, "frozen", False)),
                },
                "system": {
                    "platform": platform.system(),
                    "platform_release": platform.release(),
                    "architecture": platform.machine(),
                    "python": platform.python_version(),
                },
                "library": {
                    "world_count": self._world_count(folders["worlds"]),
                    "display_cache": cache_diagnostics,
                },
                "local_service": self._server_snapshot(),
                "privacy": {
                    "world_files_included": False,
                    "world_names_included": False,
                    "environment_variables_included": False,
                    "absolute_paths_redacted_from_logs": True,
                    "display_cache_report_contains_world_content": False,
                    # App settings, custom themes and every other preference
                    # live in browser storage. This bundle is assembled in
                    # Python and never reads it, so there is no path by which a
                    # theme could arrive here. Stated so the absence is a
                    # promise rather than an accident of the current code.
                    "app_preferences_included": False,
                    "custom_themes_included": False,
                },
            }
            readme = (
                "CartoVox diagnostics\n"
                "========================\n\n"
                "This bundle contains application/build information and up to two "
                "redacted desktop log files. It does not include generated worlds, "
                "maps, lore, briefs, shortlist notes, or environment variables. "
                "Logs can still contain error text supplied by the operating system, "
                "so you may inspect the text files before sharing the archive.\n"
            )
            with zipfile.ZipFile(
                target, "w", compression=zipfile.ZIP_DEFLATED
            ) as archive:
                archive.writestr(
                    "diagnostics.json",
                    json.dumps(report, indent=2, sort_keys=True) + "\n",
                )
                archive.writestr("README.txt", readme)
                for log_path in (
                    self._session.log_path,
                    self._session.log_path.with_name(self._session.log_path.name + ".1"),
                ):
                    if not log_path.is_file():
                        continue
                    text = log_path.read_text(encoding="utf-8", errors="replace")
                    archive.writestr(
                        f"logs/{log_path.name}.txt", self._redact_log(text)
                    )

            revealed = True
            try:
                self._path_opener(target.parent)
            except BaseException:
                revealed = False
                logging.getLogger(LOGGER_NAME).exception(
                    "Created diagnostics but could not reveal support folder"
                )
            logging.getLogger(LOGGER_NAME).info(
                "Created privacy-conscious diagnostics bundle"
            )
            return {
                "ok": True,
                "path": str(target),
                "revealed": revealed,
                "message": (
                    "Diagnostics created and the folder was opened."
                    if revealed
                    else "Diagnostics created. Use Open data folder to locate Support."
                ),
            }
        except BaseException as exc:
            logging.getLogger(LOGGER_NAME).exception(
                "Could not create diagnostics bundle"
            )
            return {"ok": False, "error": f"Could not create diagnostics: {exc}"}
