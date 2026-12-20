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
import re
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

from desktop import app_menu
from desktop.licence_gate import acceptance_summary
from desktop.lifecycle import DesktopSession, LOGGER_NAME
from desktop.shell import OpenedFiles
from desktop.linux_update import after_launch as linux_after_launch
from desktop.update_install import mark_launched
from desktop.updates import DesktopUpdates, platform_asset
from desktop.version import APP_DISPLAY_NAME, APP_VERSION, RELEASE_NAME
from world.import_limits import import_limit
from world.paths import (
    data_root, set_data_root_preference, user_data_root, worlds_root,
)


PathOpener = Callable[[Path], None]
UrlOpener = Callable[[str], bool]
FolderPicker = Callable[[], Optional[Path]]
WindowOpener = Callable[[str, str], None]
# Discord is the support channel. The signed release feed is separate.
FEEDBACK_URL = "https://discord.gg/Y5aRPkk8g2"


def _open_folder(path: Path) -> None:
    """Open one validated directory with the operating system's file browser."""
    if sys.platform == "darwin":
        subprocess.Popen(["open", str(path)])
    elif os.name == "nt":
        os.startfile(str(path))  # type: ignore[attr-defined]
    else:
        subprocess.Popen(["xdg-open", str(path)])


def _reveal_download(path: Path) -> None:
    """Select the file where supported. Never launch the file itself."""
    if sys.platform == "darwin":
        subprocess.Popen(["open", "-R", str(path)])
    elif os.name == "nt":
        subprocess.Popen(["explorer.exe", "/select,", str(path)])
    else:
        try:
            subprocess.run(["gdbus", "call", "--session", "--dest", "org.freedesktop.FileManager1",
                            "--object-path", "/org/freedesktop/FileManager1", "--method",
                            "org.freedesktop.FileManager1.ShowItems", repr([path.as_uri()]), ""],
                           check=True, timeout=5, capture_output=True)
        except (OSError, subprocess.SubprocessError):
            _open_folder(path.parent)


def _open_window(url: str, title: str) -> None:
    """A second native window on this app's own server (it shares the cookies)."""
    import webview

    webview.create_window(title, url, width=1280, height=800, background_color="#0b0c0f")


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
        folder_picker: Optional[FolderPicker] = None,
        window_opener: Optional[WindowOpener] = None,
    ):
        # Keep the lifecycle object out of pywebview's recursively exposed JS
        # surface; only the allowlisted methods on this bridge are public.
        self._session = session
        self._menu_words = {}
        self._path_opener = path_opener or _open_folder
        self._url_opener = url_opener or (
            lambda url: bool(webbrowser.open(url, new=2))
        )
        self._folder_picker = folder_picker or _pick_folder
        self._window_opener = window_opener or _open_window
        # The window's own close path (desktop/launcher.py), handed over once
        # the window exists. Private, so pywebview does not expose it.
        self._close_window: Optional[Callable[[], object]] = None
        self._request_update_close: Optional[Callable[[], object]] = None
        # The same close, then this program again (Settings' Restart now).
        self._restart_window: Optional[Callable[[], object]] = None
        # Whether this launch started its window without the GPU
        # (startup_watch.choose_graphics), handed over by the launcher.
        self._safe_graphics = False
        self._graphics_lock = threading.Lock()
        #: AUTOMATIC_SAFE_GRAPHICS key when this system starts in safe graphics
        #: unless the author turned it off (desktop/startup_watch.py).
        self._safe_automatic = ""
        self._webgl_lock = threading.Lock()
        self._webgl: dict = {"first_view": None, "context_losses": 0, "context_restorations": 0}
        from desktop.system_profile import Cache
        self._system_profile = Cache()
        self._updates = (DesktopUpdates(session.app_data_dir, idle=self._update_idle)
                         if getattr(sys, "frozen", False) and platform_asset() else None)
        self._updates_started = False
        # Project files the system asked the app to open, waiting for the page.
        self._opened: Optional[OpenedFiles] = None
        # The menu bar's own update (desktop/launcher.py DesktopShell), if any.
        self._shell_update: Optional[Callable[[dict], object]] = None
        # The window's page zoom (DesktopShell.zoom_page), if any.
        self._zoom: Optional[Callable[[str], Optional[float]]] = None
        self._recovery_taken = False
        # The window page's render-process watch (Linux), handed over with the window.
        self._render_watch = None

    @property
    def _opened_files(self) -> OpenedFiles:
        if self._opened is None:
            self._opened = OpenedFiles(self._session.app_data_dir)
        return self._opened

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
        from world import transport_kernel
        storage = disk_space(folders["data"])
        source_limit = import_limit(folders["worlds"])
        return {
            "ok": True,
            "name": APP_DISPLAY_NAME,
            "version": APP_VERSION,
            "release": RELEASE_NAME,
            "packaged": bool(getattr(sys, "frozen", False)),
            "platform": platform.system() or sys.platform,
            "architecture": platform.machine() or "unknown",
            "data_path": str(folders["data"]),
            "worlds_path": str(folders["worlds"]),
            "logs_path": str(folders["logs"]),
            "world_count": self._world_count(folders["worlds"]),
            # Whether the compiled climate transport loaded: a silent fallback
            # to the NumPy path makes every build several times slower.
            "climate_kernel": transport_kernel.about_state(),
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
        }

    def licence_acceptance(self) -> dict:
        """Local licence acceptance for Settings."""
        return {"ok": True, **acceptance_summary(self._session.app_data_dir)}

    def change_data_folder(self) -> dict:
        """Choose a new installed-app library root and copy worlds and scenes."""
        if not getattr(sys, "frozen", False):
            return {
                "ok": False,
                "error": "Save-folder changes are available after installation.",
            }
        jobs = self._session.active_jobs()
        if jobs is None:
            return {
                "ok": False,
                "error": (
                    "CartoVox could not check whether a world operation is "
                    "running. Try again in a moment."),
            }
        if jobs:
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

    def _update_idle(self) -> bool:
        return self._session.running and self._session.active_jobs() == []

    def _record_update_launch(self) -> None:
        try:
            mark_launched(self._session.app_data_dir)
            if sys.platform.startswith("linux") and self._updates is not None:
                # Linux keeps no installer: what an update left goes now.
                linux_after_launch(self._session.app_data_dir, self._updates.install)
        except OSError:
            logging.getLogger(LOGGER_NAME).exception("Could not acknowledge the updated app launch")

    def _start_updates(self) -> None:
        if self._updates is None or not self._session.running or self._updates_started:
            return
        self._updates_started = True
        self._record_update_launch()
        try:
            self._updates.check()
        except OSError:
            logging.getLogger(LOGGER_NAME).exception("Could not initialise desktop updates")

    def update_status(self) -> dict:
        """The dashboard has opened. Return local preferences and update progress."""
        self._start_updates()
        return ({"available": False} if self._updates is None or not self._updates_started
                else self._updates.snapshot())

    def update_action(self, action: str, automatic: bool = False) -> dict:
        """Only named update actions are exposed. URLs and paths come from verified releases."""
        updater = self._updates
        if updater is None or not self._updates_started:
            return {"available": False}
        try:
            if action == "check":
                return updater.check(manual=True)
            if action == "automatic":
                return updater.set_automatic(automatic)
            if action in {"later", "skip"}:
                return updater.dismiss(skip=action == "skip")
            if action == "unskip":
                return updater.unskip()
            if action == "download":
                return updater.begin_download()
            if action == "cancel":
                return updater.cancel_waiting()
            release, archive = updater.release, updater.archive
            if action == "notes" and release and not self._url_opener(release.notes_url):
                return updater.action_failed()
            if action == "reveal" and archive:
                self._path_opener(archive.parent)
            if action == "restart" and self._request_update_close:
                self._request_update_close()
        except (OSError, RuntimeError):
            logging.getLogger(LOGGER_NAME).exception("Could not complete desktop update action %s", action)
            return updater.action_failed()
        return updater.snapshot()

    def quit_app(self) -> dict:
        """Close CartoVox as its close button does: running builds and unsaved
        work are asked about first, on the close path's own thread.

        The title screen's Quit calls this. It never waits for the answer,
        so the bridge thread is free at once and nothing blocks the window.
        """
        if self._close_window is None:
            return {"ok": False, "error": "This window cannot be closed from here."}
        self._close_window()
        return {"ok": True}

    def restart_app(self) -> dict:
        """Close CartoVox as its close button does, asking about running
        builds and unsaved work first, then start it again. Returns at once."""
        if self._restart_window is None:
            return {"ok": False, "error": "CartoVox cannot restart itself from here."}
        self._restart_window()
        return {"ok": True}

    def record_webgl(self, event: str, view: str, details=None) -> dict:
        """Record the window's WebGL device and context events, without world details."""
        if event not in ("opened", "lost", "restored") or view not in (
                "continent", "region", "flat", "ring", "torus", "city"):
            return {"ok": False}
        logger = logging.getLogger(LOGGER_NAME)
        with self._webgl_lock:
            if event == "opened":
                if self._webgl["first_view"] is not None:
                    return {"ok": True}
                fields = details if isinstance(details, dict) else {}
                report = {"view": view}
                for key in ("renderer", "vendor", "version"):
                    text = fields.get(key)
                    # Renderer data may come from a driver. Keep one bounded
                    # line and apply the same path redaction as archived logs.
                    report[key] = (self._redact_log(" ".join(text[:256].split()))[:160]
                                   if isinstance(text, str) and text.strip() else "unavailable")
                self._webgl["first_view"] = report
                logger.info("WebGL opened: view=%s renderer=%s vendor=%s version=%s",
                            view, report["renderer"], report["vendor"], report["version"])
            else:
                counter = "context_losses" if event == "lost" else "context_restorations"
                self._webgl[counter] += 1
                logger.info("WebGL context %s: view=%s", event, view)
        return {"ok": True}

    def system_profile(self) -> dict:
        """A cached hardware report and the settings it suggests."""
        from desktop.system_profile import recommendations
        profile = self._system_profile.snapshot()
        if profile is None:
            return {"ok": True, "pending": True}
        with self._webgl_lock:
            profile["webgl"] = self._webgl["first_view"]
        # Hardware names and driver strings are provided by the system.
        profile["gpus"] = [{key: self._redact_log(value) for key, value in gpu.items()}
                           for gpu in profile.get("gpus", [])]
        for key in ("version", "nvidia_driver"):
            if profile.get(key):
                profile[key] = self._redact_log(profile[key])
        return {"ok": True, "profile": profile, "recommendations": recommendations(profile)}

    def graphics_settings(self) -> dict:
        """Safe graphics (desktop/startup_watch.py), for Settings: whether
        this system has the switch, whether this launch has it on, the
        choice saved for the next launch, and whether a launch flag or the
        environment variable decides it instead (``forced_by``)."""
        from desktop import startup_watch
        if not startup_watch.graphics_switch_supported():
            return {"ok": True, "supported": False}
        record = startup_watch.read_graphics(self._session.app_data_dir)
        choice = record.get("safe")
        saved = choice is True
        automatic = self._safe_automatic if record.get("safe") is None else ""
        forced = startup_watch.forced_graphics(sys.argv[1:], os.environ)
        return {"ok": True, "supported": True, "safe": bool(self._safe_graphics),
                "saved": saved, "choice": choice if isinstance(choice, bool) else None,
                "next": forced[0] if forced else (saved or bool(automatic)),
                "automatic": automatic or None,
                "forced_by": forced[1] if forced else None,
                "can_restart": self._restart_window is not None}

    def set_safe_graphics(self, on: bool, expected: dict | None = None) -> dict:
        """Save Safe graphics for the next launch."""
        with self._graphics_lock:
            return self._set_safe_graphics(on, expected)

    def _set_safe_graphics(self, on: bool, expected: dict | None) -> dict:
        from desktop import startup_watch
        settings = self.graphics_settings()
        if expected is not None and (not isinstance(expected, dict) or any(
                expected.get(key) != settings.get(key) for key in ("choice", "next", "automatic", "forced_by"))):
            return {**settings, "ok": False, "error": "A setting changed after review. Review the recommendations again."}
        if not settings["supported"]:
            return {**settings, "ok": False,
                    "error": "Safe graphics is not available on this system."}
        if settings["forced_by"]:
            return {**settings, "ok": False,
                    "error": "How CartoVox was started decides Safe graphics."}
        if not startup_watch.save_safe_graphics(self._session.app_data_dir, on is True):
            return {**settings, "ok": False,
                    "error": "CartoVox could not save this choice on this computer."}
        logging.getLogger(LOGGER_NAME).info(
            "Safe graphics turned %s in Settings for the next launch", "on" if on is True else "off")
        return self.graphics_settings()

    def menu_labels(self) -> dict:
        """The menu bar's English labels, for the page to translate."""
        return {"ok": True, "menu": app_menu.supported(), "labels": app_menu.labels()}

    def sync_shell(self, state: dict) -> dict:
        """What the page shows, for the shell: the open world, any work
        running in it, the recent worlds and the menu's words.

        The world and work go to the run record a launch after a crash
        reads; the rest rebuilds the menu bar. Only short text crosses.
        """
        state = state if isinstance(state, dict) else {}
        # A renderer which stops answering cannot translate its own native
        # recovery question. Remember its language, never caller-supplied prose.
        self._session.interface_language = state.get("language")
        world = state.get("world") if isinstance(state.get("world"), dict) else None
        record = getattr(self._session, "run_record", None)
        if record is not None:
            record.note(world, str(state.get("work") or ""))
        self._menu_words = app_menu.clean_labels(state.get("labels"))
        if self._shell_update is not None:
            change = {"labels": self._menu_words,
                      "recent": app_menu.clean_recent(state.get("recent"))}
            context = state.get("menu_context")
            if isinstance(context, dict):
                edit = str(context.get("edit") or "")
                change["context"] = {"world": bool(world), "tutorial": context.get("tutorial") is True,
                                     "edit": edit if edit in app_menu.EDIT_LABELS else ""}
            self._shell_update(change)
        return {"ok": True}

    def zoom_page(self, action: str) -> dict:
        """Zoom In, Zoom Out or Actual Size from the palette or the keys
        (``in``, ``out``, ``reset``), or ``restore`` the zoom the window was
        left at. The page zooms as a whole, as a browser's does."""
        name = {"in": "shell:zoom-in", "out": "shell:zoom-out",
                "reset": "shell:zoom-reset", "restore": "restore"}.get(str(action or ""))
        if name is None:
            return {"ok": False, "error": "Unknown zoom."}
        zoom = self._zoom(name) if self._zoom is not None else None
        if zoom is None:
            return {"ok": False, "error": "This window cannot zoom."}
        return {"ok": True, "zoom": zoom}

    def take_opened_files(self) -> dict:
        """Project files the system asked CartoVox to open, each given once.

        Each is named by a token the import route takes; its path stays here.
        """
        return {"ok": True, "files": self._opened_files.take()}

    def take_recovery(self) -> dict:
        """The last run, once, when it ended without CartoVox closing it:
        which world was open and what was running in it."""
        previous = None if self._recovery_taken else getattr(self._session, "previous_run", None)
        self._recovery_taken = True
        if not previous:
            return {"ok": True, "recovery": None}
        world = previous.get("world") if isinstance(previous.get("world"), dict) else None
        return {"ok": True, "recovery": {
            "world": world, "work": str(previous.get("work") or "")[:160],
            "started": str(previous.get("started") or "")[:40],
            "noted": str(previous.get("noted") or previous.get("started") or "")[:40],
        }}

    def take_display_notice(self) -> dict:
        """Once, after the window's page was reopened because its render
        process stopped: why it stopped, and whether it was the second time
        in a few minutes (then the page also suggests safe graphics)."""
        watch = self._render_watch
        notice = watch.take_notice() if watch is not None else None
        return {"ok": True, "notice": notice}

    def _window_title(self, role):
        # AppKit populates the Window menu from each native window's title.
        return f"{APP_DISPLAY_NAME} · {self._menu_words.get(role, role)}"

    def open_players_view(self, scene_id: str, document: str = "composition") -> dict:
        """Open a scene's players' view (its fog of war) in a second window.

        Only a scene id and a saved map id cross the bridge; the address is
        built here, on this app's own server, so nothing else can be opened.
        """
        if not re.fullmatch(r"scene_[0-9a-f]{32}", str(scene_id)) \
                or not re.fullmatch(r"[a-zA-Z0-9_-]{1,80}", str(document)):
            return {"ok": False, "error": "Unknown scene."}
        try:
            self._window_opener(
                f"{self._session.url}/scene-player.html?scene={scene_id}&document={document}",
                self._window_title("Scene · Players"))
            return {"ok": True}
        except BaseException as exc:
            logging.getLogger(LOGGER_NAME).exception("Could not open the players' view")
            return {"ok": False, "error": f"The players' view did not open: {exc}"}

    def reveal_discover_download(self, identifier: str) -> dict:
        """Accept only a catalogue id. No caller-supplied path crosses this bridge."""
        from world import discover_catalogue, discover_downloads
        try:
            entry = discover_catalogue.entry(discover_catalogue.load(), identifier)
            if entry.get("style_file"):
                target = discover_downloads.saved_path(identifier)
                if target:
                    _reveal_download(target)
                    return {"ok": True}
        except (OSError, KeyError, ValueError):
            pass
        return {"ok": False}

    def download_settings(self) -> dict:
        """Where downloads go (desktop/downloads.py): ``ask`` each time, or
        ``folder``, saved there without a dialog."""
        from desktop.downloads import read_choice
        choice = read_choice(self._session.app_data_dir)
        return {"ok": True, "mode": choice.mode, "folder": choice.folder,
                "folder_exists": bool(choice.folder) and os.path.isdir(choice.folder)}

    def set_download_mode(self, mode: str) -> dict:
        """Ask each time, or save into the folder already chosen."""
        from desktop.downloads import ASK, FOLDER, DownloadChoice, read_choice, write_choice
        if mode not in (ASK, FOLDER):
            return {"ok": False, "error": "Unknown download choice."}
        choice = read_choice(self._session.app_data_dir)
        if mode == FOLDER and not choice.folder:
            return {**self.download_settings(), "ok": False, "needs_folder": True}
        try:
            write_choice(self._session.app_data_dir,
                         DownloadChoice(mode, choice.folder, choice.last_folder))
        except OSError as exc:
            return {"ok": False, "error": str(exc)}
        return self.download_settings()

    def choose_download_folder(self) -> dict:
        """Pick the folder downloads are saved into, in a native dialog;
        choosing one turns saving into it on."""
        from desktop.downloads import FOLDER, DownloadChoice, read_choice, write_choice
        try:
            selected = self._folder_picker()
            if selected is None:
                return {**self.download_settings(), "ok": False, "cancelled": True}
            folder = Path(selected)
            if not folder.is_dir():
                return {"ok": False, "error": "Choose a folder that exists."}
            choice = read_choice(self._session.app_data_dir)
            write_choice(self._session.app_data_dir,
                         DownloadChoice(FOLDER, str(folder), choice.last_folder))
        except (OSError, RuntimeError) as exc:
            return {"ok": False, "error": str(exc)}
        return self.download_settings()

    def choose_notes_inbox(self) -> dict:
        """Grant read access only to a folder the author picked in a native dialog."""
        try:
            selected = self._folder_picker()
            if selected is None: return {'ok': False, 'cancelled': True}
            from world.notes_inbox import choose
            return {'ok': True, **choose(selected)}
        except (OSError, ValueError) as error:
            return {'ok': False, 'error': str(error)}

    def choose_live_vault(self) -> dict:
        """A folder for the Compendium's live vault, picked in a native dialog.

        Only the chosen path comes back; the page links it through the
        world's own edit route, which checks the folder (world/live_vault.py)
        and holds the world's document lock while the first sync runs."""
        try:
            selected = self._folder_picker()
            if selected is None: return {'ok': False, 'cancelled': True}
            return {'ok': True, 'folder': str(selected)}
        except (OSError, ValueError, RuntimeError) as error:
            return {'ok': False, 'error': str(error)}

    def open_vault_page(self, world_id: str, page: str) -> dict:
        """Open one of the author's pages in the world's linked live vault with
        the system's app for Markdown (Obsidian, where it is the default).

        A world id and a Compendium path cross the bridge; the file opened is
        the linked folder's copy, checked to stay inside that folder."""
        from studio_routes.request import resolve_world_directory
        from world import live_vault
        from world.world_ids import is_world_id
        if not is_world_id(world_id):
            return {'ok': False, 'error': 'Choose a saved world.'}
        try:
            folder, problem = resolve_world_directory(str(worlds_root()), str(world_id))
            state = live_vault.load_state(str(folder)) if folder and not problem else None
            if state is None:
                return {'ok': False, 'error': 'Link a folder in the Live vault panel first.'}
            target = Path(live_vault.inside(state['folder'], page))
            if not target.is_file():
                return {'ok': False, 'error': 'The linked folder has no copy of that page yet.'}
            self._path_opener(target)
            return {'ok': True}
        except (OSError, ValueError) as error:
            return {'ok': False, 'error': str(error)}

    def open_tabletop(self, scene_id: str = '', document: str = 'composition',
                      players: bool = False, world_id: str = '', channel: str = '',
                      floor: int | None = None) -> dict:
        """Open only the native tabletop on this session's own local server."""
        if (scene_id and not re.fullmatch(r'scene_[0-9a-f]{32}', str(scene_id))) \
                or not re.fullmatch(r'[a-zA-Z0-9_-]{1,80}', str(document)) \
                or type(players) is not bool or (players and not scene_id) \
                or (world_id and not re.fullmatch(r'[A-Za-z0-9_-]{1,120}', str(world_id))) \
                or (channel and not re.fullmatch(r'[a-f0-9]{32}', str(channel))) \
                or (floor is not None and (type(floor) is not int or not -5 <= floor <= 10)):
            return {'ok': False, 'error': 'Choose a saved scene for the tabletop'}
        from urllib.parse import urlencode
        params = dict(scene=scene_id, document=document, players='1' if players else '0')
        # No world or channel: left out, never an empty world_id=.
        if world_id: params['world_id'] = world_id
        if channel: params['channel'] = channel
        if floor is not None: params['floor'] = floor
        query = urlencode(params)
        url = f'{self._session.url}/tabletop.html?{query}'
        title = self._window_title("Tabletop · Players" if players else "Tabletop · GM")
        try:
            if self._window_opener is _open_window:
                import webview
                # The GM window opens its display through the same allowlist.
                window = webview.create_window(title, url, js_api=self, width=1400, height=900,
                                               min_size=(390, 600), background_color='#0b0c0f')
                window._cartovox_tabletop = True
                window._cartovox_player = players
                if not players:
                    from desktop.launcher import _close_with_saved_tracing
                    window.events.closing += lambda: _close_with_saved_tracing(window, self._session)
            else:
                self._window_opener(url, title)
            return {'ok': True}
        except Exception as error:
            return {'ok': False, 'error': f'The tabletop window did not open: {error}'}

    def open_folder(self, kind: str) -> dict:
        """Open a known CartoVox directory; arbitrary paths never cross the bridge."""
        try:
            from world.notes_inbox import folder as inbox_folder
            target = inbox_folder() if str(kind) == "inbox" else self._folders.get(str(kind))
        except (OSError, ValueError) as error:
            return {"ok": False, "error": str(error)}
        if target is None:
            return {"ok": False, "error": "Unknown CartoVox folder."}
        try:
            target.mkdir(parents=True, exist_ok=True)
            self._path_opener(target)
            return {"ok": True, "path": str(target)}
        except BaseException as exc:
            logging.getLogger(LOGGER_NAME).exception("Could not open %s folder", kind)
            return {"ok": False, "error": f"Could not open that folder: {exc}"}

    def open_world_folder(self, world_id: str) -> dict:
        """Show one saved world's folder in Finder or Explorer.

        Only a world id crosses the bridge, never a path: it is resolved
        inside this library exactly as every route resolves it.
        """
        from studio_routes.request import resolve_world_directory
        from world.world_ids import is_world_id
        if not is_world_id(world_id):
            return {"ok": False, "error": "Choose a saved world."}
        try:
            folder, problem = resolve_world_directory(str(worlds_root()), str(world_id))
            if problem or folder is None:
                return {"ok": False, "error": "That world's folder is not in the Library."}
            self._path_opener(Path(folder))
            return {"ok": True, "path": str(folder)}
        except BaseException as exc:
            logging.getLogger(LOGGER_NAME).exception("Could not open world folder %s", world_id)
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

    def create_diagnostics_bundle(self, workspace_profile: dict | None = None) -> dict:
        """Create and reveal a compact bundle that never includes world files."""
        profile = None
        if isinstance(workspace_profile, dict):
            surface = workspace_profile.get("surface")
            focus = workspace_profile.get("focus")
            roles = {"novelist", "gm", "cartographer", "worldbuilder"}
            focus_parts = focus.split("+") if isinstance(focus, str) else []
            profile = {
                "surface": surface if surface in ("everything", "essentials") else "everything",
                "focus": focus if 1 <= len(focus_parts) <= 2 and set(focus_parts) <= roles else "everything",
            }
            for key in ("visibility_overrides", "pins", "first_views"):
                value = workspace_profile.get(key)
                if type(value) is int and 0 <= value <= 10000:
                    profile[key] = value
        try:
            target = self._next_bundle_path()
            folders = self._folders
            from world.upsample import scaled_cache_library_diagnostics
            cache_diagnostics = scaled_cache_library_diagnostics(
                str(folders["worlds"]))
            with self._webgl_lock:
                webgl = dict(self._webgl)
            system = self.system_profile()
            report = {
                "schema_version": 2,
                "webgl": webgl,
                "system_profile": system.get("profile"),
                "recommended_settings": system.get("recommendations", []),
                "created_utc": datetime.now(timezone.utc).isoformat(),
                "application": {
                    "name": APP_DISPLAY_NAME,
                    "version": APP_VERSION,
                    "release": RELEASE_NAME,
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
                "workspace_profile": profile,
                "privacy": {
                    "world_files_included": False,
                    "world_names_included": False,
                    "environment_variables_included": False,
                    "absolute_paths_redacted_from_logs": True,
                    "display_cache_report_contains_world_content": False,
                    # The profile contains only known modes and counts.
                    "workspace_profile_included": profile is not None,
                    "app_preferences_included": profile is not None,
                    "custom_themes_included": False,
                },
            }
            readme = (
                "CartoVox diagnostics\n"
                "========================\n\n"
                "This bundle contains application/build information and the "
                "redacted desktop, server and crash logs, and may include workspace profile "
                "modes and counts. It does not include generated worlds, "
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
                logs = self._session.log_path.parent
                for log_path in (
                    self._session.log_path,
                    self._session.log_path.with_name(self._session.log_path.name + ".1"),
                    # The server worker's log and its stderr, the native fault
                    # logs, and the trail of the last launch's steps
                    # (desktop/startup_watch.py): what a crash report needs.
                    logs / "cartovox-server.log",
                    logs / "cartovox-server.stderr.log",
                    logs / "cartovox-crash.log",
                    logs / "cartovox-server-crash.log",
                    logs / "startup-trail.json",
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
