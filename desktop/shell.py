"""What the desktop shell remembers and passes on between launches.

Three small file-backed records in the app's state folder, none of which
needs a window, so each is testable headless:

* ``RunRecord`` -- ``last-run.json``: which world was open and what was
  running, so a launch after a crash, a forced quit or a power cut can
  offer to reopen that world and say what was interrupted;
* ``Handoff`` -- ``handoff/``: a second launch (a double-clicked project
  file on Windows or Linux, or the app opened twice) leaves its request
  here and quits, and the open window comes to the front and acts on it;
* ``OpenedFiles`` -- ``opened/``: a project file the system asked the app
  to open, kept by a random token. The page imports it by that token
  (``POST /api/project-backup/import-opened``), so no path crosses the
  page and the server only ever reads files the shell was handed.
"""

from __future__ import annotations

import json
import logging
import os
import secrets
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterable, Optional

from world import windows_safe


LOGGER_NAME = "cartovox.desktop"
RUN_RECORD_FILENAME = "last-run.json"
HANDOFF_DIRNAME = "handoff"
OPENED_DIRNAME = "opened"
#: The worker reads opened-file tokens from this folder (studio_routes/actions.py).
OPENED_FILES_DIR_ENV = "CARTOVOX_OPENED_FILES_DIR"
#: Files the app opens as a project, by double-click or from the Dock.
PROJECT_SUFFIXES = (".cartovox",)
#: A request older than this was left by a launch nobody answered.
HANDOFF_STALE_SECONDS = 120.0
TOKEN_CHARS = 32


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _read_json(path: Path) -> dict:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


def _short(value: Any, limit: int) -> str:
    return " ".join(str(value or "").split())[:limit]


class RunRecord:
    """The open world and the work in hand, for the next launch to read.

    ``begin`` returns the previous run's record when that run never reached
    ``finish``: CartoVox did not close by its own hand.
    """

    def __init__(self, app_data_dir: Path):
        self.path = Path(app_data_dir) / RUN_RECORD_FILENAME
        self._state: dict = {}
        self._lock = threading.Lock()

    def begin(self, version: str = "") -> Optional[dict]:
        previous = _read_json(self.path)
        unclean = previous if previous and previous.get("clean") is False else None
        with self._lock:
            self._state = {"clean": False, "started": _now(), "version": _short(version, 40),
                           "world": None, "work": ""}
            self._write()
        return unclean

    def note(self, world: Optional[dict] = None, work: str = "") -> None:
        """Remember the open world ({id, name}) and any work running in it."""
        clean_world = None
        if isinstance(world, dict) and world.get("id"):
            clean_world = {"id": _short(world.get("id"), 120), "name": _short(world.get("name"), 120)}
        with self._lock:
            if not self._state:
                return
            if self._state.get("world") == clean_world and self._state.get("work") == _short(work, 160):
                return
            self._state.update(world=clean_world, work=_short(work, 160), noted=_now())
            self._write()

    def finish(self) -> None:
        with self._lock:
            if not self._state:
                return
            self._state.update(clean=True, ended=_now())
            self._write()
            self._state = {}

    def _write(self) -> None:
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            windows_safe.atomic_write_text(self.path, json.dumps(self._state))
        except OSError:
            logging.getLogger(LOGGER_NAME).warning("Could not write %s", self.path.name)


def project_paths(arguments: Iterable[str]) -> list[Path]:
    """The project files among a launch's arguments, as existing paths."""
    found = []
    for argument in arguments:
        text = str(argument or "")
        if not text or text.startswith("-"):
            continue
        path = Path(text).expanduser()
        if path.suffix.lower() in PROJECT_SUFFIXES and path.is_file():
            found.append(path.resolve())
    return found


class OpenedFiles:
    """Project files waiting for the page to import them, by token."""

    def __init__(self, app_data_dir: Path):
        self.folder = Path(app_data_dir) / OPENED_DIRNAME
        self._waiting: list[dict] = []
        self._lock = threading.Lock()

    def add(self, path: Path) -> Optional[dict]:
        path = Path(path)
        if path.suffix.lower() not in PROJECT_SUFFIXES or not path.is_file():
            return None
        token = secrets.token_hex(TOKEN_CHARS // 2)
        entry = {"token": token, "name": _short(path.name, 160), "kind": "project",
                 "bytes": path.stat().st_size}
        try:
            self.folder.mkdir(parents=True, exist_ok=True)
            windows_safe.atomic_write_text(self.folder / f"{token}.json",
                                           json.dumps({"path": str(path)}))
        except OSError:
            logging.getLogger(LOGGER_NAME).exception("Could not keep an opened file")
            return None
        with self._lock:
            self._waiting.append(entry)
        return entry

    def take(self) -> list[dict]:
        with self._lock:
            waiting, self._waiting = self._waiting, []
        return waiting

    def clear(self) -> None:
        """Forget tokens left by an earlier run: they are never imported now."""
        for path in self.folder.glob("*.json"):
            windows_safe.discard(path)


class Handoff:
    """Requests from a second launch to the window that is already open."""

    def __init__(self, app_data_dir: Path):
        self.folder = Path(app_data_dir) / HANDOFF_DIRNAME
        self._halt = threading.Event()

    def send(self, paths: Iterable[Path] = ()) -> Path:
        self.folder.mkdir(parents=True, exist_ok=True)
        name = f"{time.time_ns()}-{secrets.token_hex(4)}.json"
        target = self.folder / name
        windows_safe.atomic_write_text(target, json.dumps({
            "pid": os.getpid(), "paths": [str(path) for path in paths]}))
        return target

    def receive(self) -> list[dict]:
        """Every waiting request, oldest first; each is read once."""
        requests = []
        try:
            entries = sorted(self.folder.glob("*.json"))
        except OSError:
            return requests
        for path in entries:
            try:
                age = time.time() - path.stat().st_mtime
            except OSError:
                continue
            request = _read_json(path)
            windows_safe.discard(path)
            if age <= HANDOFF_STALE_SECONDS:
                paths = request.get("paths")
                request["paths"] = [str(item) for item in paths] if isinstance(paths, list) else []
                requests.append(request)
        return requests

    def watch(self, on_request: Callable[[dict], object], interval: float = 0.5) -> threading.Thread:
        """Answer requests on a background thread until ``stop``."""
        # A request older than HANDOFF_STALE_SECONDS is dropped unread: an
        # earlier run's. One sent while this window was still opening is answered.
        def run() -> None:
            while not self._halt.wait(interval):
                for request in self.receive():
                    try:
                        on_request(request)
                    except Exception:
                        logging.getLogger(LOGGER_NAME).exception("A second launch's request failed")

        self._halt.clear()
        thread = threading.Thread(target=run, name="cartovox-handoff", daemon=True)
        thread.start()
        return thread

    def stop(self) -> None:
        self._halt.set()
