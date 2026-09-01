"""Own the native app's lock, local server, logs, and clean shutdown.

This module deliberately has no GUI dependency.  Keeping lifecycle management
separate makes it testable in headless CI and keeps pywebview out of the core
world simulator.
"""

from __future__ import annotations

import json
import logging
import os
import sys
import threading
import time
import urllib.request
from logging.handlers import RotatingFileHandler
from pathlib import Path
from types import TracebackType
from typing import Callable, Optional, Protocol, Type

from world.paths import DATA_DIR_ENV, data_root, logs_root, user_data_root


LOGGER_NAME = "atlas_studio.desktop"
LOG_FILENAME = "atlas-studio.log"
LOCK_FILENAME = "atlas-studio.lock"
DESKTOP_PORT = 47138


class AlreadyRunningError(RuntimeError):
    """Raised when another Atlas Studio process owns the data directory."""


class StudioServer(Protocol):
    server_address: tuple[str, int]

    def serve_forever(self, poll_interval: float = 0.5) -> None: ...
    def shutdown(self) -> None: ...
    def server_close(self) -> None: ...


ServerFactory = Callable[[int, str], tuple[StudioServer, int]]
ReadinessProbe = Callable[[str], bool]
ActiveWorkProbe = Callable[[str], list[dict]]


class SingleInstanceLock:
    """A process-wide advisory lock scoped to one Atlas data directory.

    The file itself may survive a crash.  Ownership is determined by the OS
    lock, not by the file's existence, so stale files do not block startup.
    """

    def __init__(self, path: Path):
        self.path = Path(path)
        self._handle = None

    @property
    def acquired(self) -> bool:
        return self._handle is not None

    def acquire(self) -> None:
        if self.acquired:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        # Windows byte-range locks become invalid if the locked byte is
        # truncated and recreated. Keep a small fixed record instead: byte 0
        # is the permanent lock byte and the remaining bytes hold a
        # human-readable owner PID. ``touch`` is safe if two startups race;
        # the OS lock below remains the authority.
        self.path.touch(exist_ok=True)
        handle = self.path.open("r+b")
        try:
            handle.seek(0, os.SEEK_END)
            if handle.tell() < 64:
                handle.write(b" " * (64 - handle.tell()))
                handle.flush()
            handle.seek(0)
            if os.name == "nt":
                import msvcrt

                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except (OSError, BlockingIOError) as exc:
            handle.close()
            raise AlreadyRunningError(
                "Atlas Studio is already open for this user."
            ) from exc

        owner = str(os.getpid()).encode("ascii")[:31].ljust(31, b" ")
        handle.seek(1)
        handle.write(owner)
        handle.flush()
        self._handle = handle

    def release(self) -> None:
        handle, self._handle = self._handle, None
        if handle is None:
            return
        try:
            handle.seek(0)
            if os.name == "nt":
                import msvcrt

                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl

                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
        finally:
            handle.close()

    def __enter__(self) -> "SingleInstanceLock":
        self.acquire()
        return self

    def __exit__(
        self,
        exc_type: Optional[Type[BaseException]],
        exc: Optional[BaseException],
        traceback: Optional[TracebackType],
    ) -> None:
        self.release()


def configure_logging(log_dir: Optional[Path] = None) -> Path:
    """Configure bounded desktop logs and return the active log file path."""
    directory = Path(log_dir) if log_dir is not None else logs_root()
    directory.mkdir(parents=True, exist_ok=True)
    log_path = directory / LOG_FILENAME
    logger = logging.getLogger(LOGGER_NAME)
    logger.setLevel(logging.INFO)
    logger.propagate = False

    target = str(log_path.resolve())
    for handler in logger.handlers:
        if isinstance(handler, RotatingFileHandler) and handler.baseFilename == target:
            return log_path

    # A restarted in-process session (mainly tests and development reloads)
    # should move its file output instead of writing to multiple data roots.
    for handler in list(logger.handlers):
        if isinstance(handler, RotatingFileHandler):
            logger.removeHandler(handler)
            handler.close()

    handler = RotatingFileHandler(
        log_path,
        maxBytes=2 * 1024 * 1024,
        backupCount=3,
        encoding="utf-8",
    )
    handler.setFormatter(logging.Formatter(
        "%(asctime)s %(levelname)s %(threadName)s %(message)s"
    ))
    logger.addHandler(handler)
    return log_path


def _default_server_factory(port: int, host: str) -> tuple[StudioServer, int]:
    # Import lazily so headless lifecycle tests do not load the full simulator.
    from studio import create_server

    return create_server(port, host)


def default_desktop_state_root() -> Path:
    """Keep source-only shell state contained and out of the project root."""
    if getattr(sys, "frozen", False):
        if os.environ.get(DATA_DIR_ENV):
            return data_root()
        # Native lock, WebView profile, activation and logs stay at the stable
        # OS location when an author moves the much larger world library.
        return user_data_root()
    root = data_root()
    if os.environ.get(DATA_DIR_ENV):
        return root
    return root / ".atlas-studio"


def _default_readiness_probe(url: str) -> bool:
    try:
        with urllib.request.urlopen(f"{url}/api/health", timeout=0.5) as response:
            return response.status == 200
    except (OSError, TimeoutError):
        return False


def _default_active_work_probe(url: str) -> list[dict]:
    try:
        with urllib.request.urlopen(f"{url}/api/app-state", timeout=0.5) as response:
            payload = json.load(response)
            jobs = payload.get("active_jobs", [])
            return jobs if isinstance(jobs, list) else []
    except (OSError, TimeoutError, ValueError):
        logging.getLogger(LOGGER_NAME).warning(
            "Could not check for active work during close"
        )
        return []


class DesktopSession:
    """Own one Atlas Studio server for exactly one native GUI session."""

    def __init__(
        self,
        *,
        app_data_dir: Optional[Path] = None,
        server_factory: Optional[ServerFactory] = None,
        readiness_probe: Optional[ReadinessProbe] = None,
        active_work_probe: Optional[ActiveWorkProbe] = None,
        startup_timeout: float = 8.0,
    ):
        self.app_data_dir = (
            Path(app_data_dir) if app_data_dir else default_desktop_state_root()
        )
        self.log_path = self.app_data_dir / "logs" / LOG_FILENAME
        self.webview_storage_dir = self.app_data_dir / "webview"
        self._server_factory = server_factory or _default_server_factory
        self._readiness_probe = readiness_probe or _default_readiness_probe
        self._active_work_probe = active_work_probe or _default_active_work_probe
        self._startup_timeout = startup_timeout
        self._lock = SingleInstanceLock(self.app_data_dir / LOCK_FILENAME)
        self._server: Optional[StudioServer] = None
        self._thread: Optional[threading.Thread] = None
        self._port: Optional[int] = None
        self._stopping = threading.Lock()

    @property
    def running(self) -> bool:
        return self._server is not None and self._thread is not None

    @property
    def url(self) -> str:
        if self._port is None:
            raise RuntimeError("Desktop session has not started")
        return f"http://127.0.0.1:{self._port}"

    def start(self) -> "DesktopSession":
        if self.running:
            return self

        self._lock.acquire()
        if getattr(sys, "frozen", False):
            # PyInstaller intentionally chooses a fresh Matplotlib cache for
            # one-file bundles. Atlas is a stable one-folder app, so retaining
            # the font cache avoids rebuilding it on every desktop launch.
            matplotlib_cache = self.app_data_dir / "cache" / "matplotlib"
            matplotlib_cache.mkdir(parents=True, exist_ok=True)
            os.environ["MPLCONFIGDIR"] = str(matplotlib_cache)
        self.log_path = configure_logging(self.app_data_dir / "logs")
        logger = logging.getLogger(LOGGER_NAME)
        try:
            # A stable origin lets localStorage survive app restarts. The
            # server falls forward one port if another program owns this one.
            server, port = self._server_factory(DESKTOP_PORT, "127.0.0.1")
            self._server = server
            self._port = int(port)
            self.webview_storage_dir.mkdir(parents=True, exist_ok=True)
            self._thread = threading.Thread(
                target=self._serve,
                name="atlas-local-server",
                daemon=True,
            )
            self._thread.start()
            self._wait_until_ready()
        except BaseException:
            logger.exception("Desktop startup failed")
            self.stop()
            raise

        logger.info("Atlas Studio started at %s", self.url)
        return self

    def _serve(self) -> None:
        assert self._server is not None
        try:
            self._server.serve_forever(poll_interval=0.2)
        except BaseException:
            logging.getLogger(LOGGER_NAME).exception("Local server stopped unexpectedly")

    def _wait_until_ready(self) -> None:
        deadline = time.monotonic() + self._startup_timeout
        while time.monotonic() < deadline:
            if self._thread is not None and not self._thread.is_alive():
                raise RuntimeError("The local Atlas server stopped during startup")
            if self._readiness_probe(self.url):
                return
            time.sleep(0.05)
        raise TimeoutError("The local Atlas server did not become ready in time")

    def active_jobs(self) -> list[dict]:
        """Return background jobs that make an immediate close potentially unsafe."""
        if not self.running:
            return []
        return self._active_work_probe(self.url)

    def stop(self, *_event_args: object) -> None:
        """Stop the server and release the lock. Safe to call repeatedly."""
        with self._stopping:
            server, thread = self._server, self._thread
            self._server = None
            self._thread = None
            self._port = None
            try:
                if server is not None:
                    # BaseServer.shutdown deadlocks if serve_forever never
                    # started. A failed or already-finished thread only needs
                    # its bound socket closed.
                    if (
                        thread is not None
                        and thread.is_alive()
                        and thread is not threading.current_thread()
                    ):
                        server.shutdown()
                    server.server_close()
                if (
                    thread is not None
                    and thread.is_alive()
                    and thread is not threading.current_thread()
                ):
                    thread.join(timeout=3.0)
            finally:
                self._lock.release()
                if server is not None:
                    logging.getLogger(LOGGER_NAME).info("Atlas Studio stopped cleanly")

    def __enter__(self) -> "DesktopSession":
        return self.start()

    def __exit__(
        self,
        exc_type: Optional[Type[BaseException]],
        exc: Optional[BaseException],
        traceback: Optional[TracebackType],
    ) -> None:
        self.stop()
