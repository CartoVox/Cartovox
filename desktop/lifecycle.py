"""Own the native app's lock, local server, logs, and clean shutdown.

This module deliberately has no GUI dependency.  Keeping lifecycle management
separate makes it testable in headless CI and keeps pywebview out of the core
world simulator.
"""

from __future__ import annotations

import io
import json
import logging
import os
import secrets
import signal
import subprocess
import sys
import threading
import time
import urllib.request
from logging.handlers import RotatingFileHandler
from pathlib import Path
from types import TracebackType
from typing import Callable, Optional, Protocol, Type

from desktop.shell import OPENED_DIRNAME, OPENED_FILES_DIR_ENV, RunRecord
from world.paths import DATA_DIR_ENV, data_root, logs_root, user_data_root


LOGGER_NAME = "cartovox.desktop"
LOG_FILENAME = "cartovox.log"
SERVER_LOG_FILENAME = "cartovox-server.log"
SERVER_FAULT_LOG_FILENAME = "cartovox-server-crash.log"
LOCK_FILENAME = "cartovox.lock"
DESKTOP_PORT = 47138
# The window process never runs a simulation.  It spawns one worker process
# (the same executable, marked with this variable) that owns the local server
# and every generation, re-simulation, and render, so a long pure-Python
# stretch can never hold the window's interpreter lock and freeze the window.
WORKER_ENV = "CARTOVOX_SERVER_WORKER"
WORKER_PORT_ENV = "CARTOVOX_SERVER_WORKER_PORT"
WORKER_LOG_DIR_ENV = "CARTOVOX_SERVER_WORKER_LOG_DIR"
#: The per-launch key for the interface and API, except native health/close
#: probes. Only the native window receives it (see ``_window_allowed``).
WINDOW_KEY_ENV = "CARTOVOX_WINDOW_KEY"
WORKER_STOP_GRACE_SECONDS = 4.0
STARTUP_TIMEOUT_SECONDS = 45.0
# Both native probes address the app's own local child process.
LOOPBACK_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


class AlreadyRunningError(RuntimeError):
    """Raised when another CartoVox process owns the data directory."""


class StudioServer(Protocol):
    server_address: tuple[str, int]

    def serve_forever(self, poll_interval: float = 0.5) -> None: ...
    def shutdown(self) -> None: ...
    def server_close(self) -> None: ...


ServerFactory = Callable[[int, str], tuple[StudioServer, int]]
ReadinessProbe = Callable[[str], bool]
ActiveWorkProbe = Callable[[str], Optional[list[dict]]]


class SingleInstanceLock:
    """A process-wide advisory lock scoped to one CartoVox data directory.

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
                "CartoVox is already open for this user."
            ) from exc

        owner = str(os.getpid()).encode("ascii")[:31].ljust(31, b" ")
        handle.seek(1)
        handle.write(owner)
        handle.flush()
        self._handle = handle

    def owner_pid(self) -> Optional[int]:
        """The process id the holder wrote beside its lock byte, if readable."""
        try:
            with self.path.open("rb") as handle:
                handle.seek(1)
                text = handle.read(31).decode("ascii", errors="ignore").strip()
            return int(text) if text.isdigit() else None
        except OSError:
            return None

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


def configure_logging(log_dir: Optional[Path] = None,
                      filename: str = LOG_FILENAME) -> Path:
    """Configure bounded desktop logs and return the active log file path."""
    directory = Path(log_dir) if log_dir is not None else logs_root()
    directory.mkdir(parents=True, exist_ok=True)
    log_path = directory / filename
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


#: How long the worker leaves the first screen's requests to themselves
#: before importing the map stack (studio.warm_map_stack).
MAP_STACK_WARMUP_DELAY_SECONDS = 2.5


def _allow_speculative_startup_imports() -> bool:
    """Keep the frozen Windows worker's startup imports on one thread."""
    return sys.platform != "win32"


def _default_server_factory(port: int, host: str) -> tuple[StudioServer, int]:
    # Import lazily so headless lifecycle tests do not load the full simulator.
    from studio import (apply_build_priority, create_server, start_idle_release,
                        start_map_tile_pool, warm_map_stack)

    server, actual_port = create_server(port, host)
    # A first launch has no Matplotlib font cache: build it while the title
    # screen shows, not inside the first world's /maps and /edits -- but
    # after the Library has painted, which it slowed by a fifth.
    server.startup_read_ahead = _allow_speculative_startup_imports()
    if server.startup_read_ahead:
        warm_map_stack(delay=MAP_STACK_WARMUP_DELAY_SECONDS)
    start_idle_release()
    start_map_tile_pool()
    apply_build_priority()
    # Opt-in usage reports carry on if the author left them on (off by
    # default; world/usage_report.py). A thread: never on the start path.
    from world import usage_report
    usage_report.resume()
    return server, actual_port


def _log_native_kernels(logger: logging.Logger) -> None:
    """Say which compiled kernels this worker can use.

    Windows reports them before serving. The other desktop platforms can
    finish this diagnostic while the window starts.
    """
    try:
        from world import transport_kernel
        logger.info("Moisture transport kernel: %s", transport_kernel.summary())
        from world import river_kernel
        logger.info("River-course walks: %s", river_kernel.summary())
        from world import flood_kernel, grid_kernel, ground_kernel
        logger.info("Flood sweeps: %s", flood_kernel.summary())
        logger.info("Noise and smoothing: %s", grid_kernel.summary())
        logger.info("Ground readings: %s", ground_kernel.summary())
        from world import plate_kernel
        logger.info("Atlas plate tints and blurs: %s", plate_kernel.summary())
        from world import tile_kernel
        logger.info("Continent and region tiles: %s", tile_kernel.summary())
    except Exception:
        logger.exception("Could not describe the compiled kernels")


def _preload_windows_native_runtime(logger: logging.Logger) -> None:
    """Load the native renderer, image codecs and kernels before starting threads."""
    logger.info("Loading the Windows native runtime on the server main thread")
    from numpy import fft, linalg, random  # noqa: F401

    import _cffi_backend  # noqa: F401
    import bidi  # noqa: F401
    import contourpy  # noqa: F401
    import cv2  # noqa: F401
    import kiwisolver  # noqa: F401
    import uharfbuzz  # noqa: F401
    from cryptography.hazmat.bindings import _rust  # noqa: F401
    from fontTools.misc import bezierTools  # noqa: F401
    from matplotlib import _image, _path, ft2font  # noqa: F401
    from matplotlib.backends import backend_agg  # noqa: F401
    from PIL import Image, ImageCms, ImageFont, ImageMath  # noqa: F401

    from world import allocator

    Image.init()
    allocator.status()
    if sys.platform == "win32":
        # Font shaping and map editing are used on demand. OCR also needs
        # its projections loaded before a later request starts a thread.
        try:
            from winrt.windows import foundation, globalization  # noqa: F401
            from world.map_text import WindowsEngine

            WindowsEngine()._modules()
        except ImportError:
            logger.debug("Windows OCR is unavailable", exc_info=True)
    _log_native_kernels(logger)
    logger.info("Windows native runtime is ready")


class LoggerStream(io.TextIOBase):
    """A ``sys.stdout`` that hands whole lines to a logger.

    The worker inherits its stdout from the window process as a pipe whose
    only reader takes the port announcement and stops.  Every generation step
    is printed, so the pipe filled -- after roughly 4 KB on Windows -- and the
    next ``print`` blocked for good.  A tester saw that as a world stuck on the
    first atlas plate for an hour with the clock still running.  Lines go to
    the bounded server log instead, which is also where a report of a slow run
    should be able to find them.
    """

    def __init__(self, logger: logging.Logger, level: int = logging.INFO):
        super().__init__()
        self._logger = logger
        self._level = level
        self._pending = ""

    def writable(self) -> bool:
        return True

    def write(self, text: str) -> int:
        if not isinstance(text, str):
            text = str(text)
        self._pending += text
        while "\n" in self._pending:
            line, self._pending = self._pending.split("\n", 1)
            self._emit(line)
        return len(text)

    def flush(self) -> None:
        pass

    def close(self) -> None:
        if self._pending:
            self._emit(self._pending)
            self._pending = ""
        super().close()

    def _emit(self, line: str) -> None:
        line = line.rstrip("\r")
        if not line.strip():
            return
        try:
            self._logger.log(self._level, "%s", line)
        except Exception:
            # Logging must never take down the run it is describing.
            pass


def detach_worker_stdout(logger: logging.Logger) -> None:
    """Stop the worker writing to the window process's pipe.

    The port announcement uses a separate copy of the descriptor. Python
    output goes to the server log and native output goes to the null device.
    """
    try:
        sys.stdout.flush()
    except Exception:
        pass
    sys.stdout = LoggerStream(logger)
    try:
        null_fd = os.open(os.devnull, os.O_WRONLY)
        try:
            os.dup2(null_fd, 1)
        finally:
            os.close(null_fd)
    except OSError:
        logger.exception("Could not detach the worker's stdout from the pipe")


def drain_stream(stream, name: str = "atlas-worker-stdout-drain") -> threading.Thread:
    """Read a child's stream to end-of-file on a background thread.

    The worker detaches its own stdout right after announcing the port, so
    this normally reads nothing.  It is the backstop that keeps a pipe from
    ever filling: whatever does arrive is consumed and dropped.
    """

    def run() -> None:
        try:
            while True:
                chunk = stream.read(65536)
                if not chunk:
                    break
        except (OSError, ValueError):
            pass

    thread = threading.Thread(target=run, name=name, daemon=True)
    thread.start()
    return thread


def worker_command() -> list[str]:
    """The command that re-enters this program as the server worker."""
    if getattr(sys, "frozen", False):
        return [sys.executable]
    return [sys.executable, "-m", "desktop.launcher"]


def is_worker_process() -> bool:
    return os.environ.get(WORKER_ENV, "").strip() == "1"


def run_server_worker(port: Optional[int] = None, host: str = "127.0.0.1",
                      *, log_dir: Optional[Path] = None,
                      server_factory: Optional[ServerFactory] = None) -> int:
    """Body of the worker process: serve until the parent closes our stdin.

    The chosen port is announced as one JSON line on stdout.  Stdin is the
    parent's lifeline: when the window process exits for any reason the pipe
    closes and the worker shuts its server down, so no orphaned server keeps
    the data directory busy.  SIGTERM is honoured the same way.
    """
    if port is None:
        try:
            port = int(os.environ.get(WORKER_PORT_ENV, "") or DESKTOP_PORT)
        except ValueError:
            port = DESKTOP_PORT
    directory = log_dir
    if directory is None and os.environ.get(WORKER_LOG_DIR_ENV):
        directory = Path(os.environ[WORKER_LOG_DIR_ENV])
    server_log = configure_logging(directory, filename=SERVER_LOG_FILENAME)
    logger = logging.getLogger(LOGGER_NAME)
    # A native fault in the worker (a compiled library, NumPy's BLAS) used to
    # end it with nothing but an exit code.
    from desktop.startup_watch import enable_fault_log
    enable_fault_log(server_log.parent, SERVER_FAULT_LOG_FILENAME)
    logger.info("NumPy buffer cache is configured in each simulation/render worker")
    # Windowless, so Windows 11 may otherwise hold it on efficiency cores.
    from world.power_throttling import keep_full_speed
    if keep_full_speed():
        logger.info("Windows power throttling is off for this worker")
    start_import_threads = _allow_speculative_startup_imports()
    factory = server_factory or _default_server_factory
    # Keep output from startup imports separate from the one-line protocol.
    announcement_fd = os.dup(1)
    try:
        detach_worker_stdout(logger)
        if not start_import_threads:
            # The Windows DLL loader can stall if a background extension
            # import overlaps creation of an HTTP request thread.
            _preload_windows_native_runtime(logger)
        server, actual_port = factory(int(port), host)
        announced = json.dumps({"port": int(actual_port), "pid": os.getpid()}) + "\n"
        try:
            os.write(announcement_fd, announced.encode("utf-8"))
        except OSError:
            logger.exception("Could not announce the worker port")
            server.server_close()
            return 2
    finally:
        os.close(announcement_fd)
    logger.info("Server worker %s serving on port %s", os.getpid(), actual_port)
    if start_import_threads:
        threading.Thread(target=_log_native_kernels, args=(logger,),
                         name="cartovox-kernel-summary", daemon=True).start()

    stopped = threading.Event()

    def shut_down(reason: str) -> None:
        if stopped.is_set():
            return
        stopped.set()
        logger.info("Server worker stopping: %s", reason)
        # shutdown() blocks until serve_forever returns, which runs on the
        # main thread, so it must be asked from another thread.
        threading.Thread(target=server.shutdown, daemon=True).start()

    def watch_parent() -> None:
        try:
            while True:
                chunk = os.read(0, 4096)
                if not chunk:
                    break
        except OSError:
            pass
        shut_down("the window process closed the lifeline")

    threading.Thread(target=watch_parent, name="atlas-parent-watch",
                     daemon=True).start()
    for name in ("SIGTERM", "SIGINT"):
        signum = getattr(signal, name, None)
        if signum is not None:
            try:
                signal.signal(signum, lambda *_args: shut_down(name))
            except (ValueError, OSError):
                pass
    try:
        server.serve_forever(poll_interval=0.2)
    finally:
        server.server_close()
        logger.info("Server worker %s stopped cleanly", os.getpid())
    return 0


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
    return root / ".cartovox"


def _default_readiness_probe(url: str) -> bool:
    try:
        with LOOPBACK_OPENER.open(f"{url}/api/health", timeout=0.5) as response:
            return response.status == 200
    except (OSError, TimeoutError):
        return False


# A world build keeps the worker busy, and a busy worker can be slow to
# answer; the old half-second limit read "no answer" as "nothing running"
# and closed the app on a build without asking.
ACTIVE_WORK_PROBE_TIMEOUT_SECONDS = 4.0


def _default_active_work_probe(url: str) -> Optional[list[dict]]:
    """Running world work, or None when the worker could not say."""
    try:
        with LOOPBACK_OPENER.open(
                f"{url}/api/app-state",
                timeout=ACTIVE_WORK_PROBE_TIMEOUT_SECONDS) as response:
            payload = json.load(response)
            jobs = payload.get("active_jobs", [])
            return jobs if isinstance(jobs, list) else []
    except (OSError, TimeoutError, ValueError):
        logging.getLogger(LOGGER_NAME).warning(
            "Could not check for active work during close"
        )
        return None


class DesktopSession:
    """Own one CartoVox server for exactly one native GUI session."""

    def __init__(
        self,
        *,
        app_data_dir: Optional[Path] = None,
        server_factory: Optional[ServerFactory] = None,
        readiness_probe: Optional[ReadinessProbe] = None,
        active_work_probe: Optional[ActiveWorkProbe] = None,
        startup_timeout: float = STARTUP_TIMEOUT_SECONDS,
        server_mode: Optional[str] = None,
        worker_command_override: Optional[list[str]] = None,
    ):
        self.app_data_dir = (
            Path(app_data_dir) if app_data_dir else default_desktop_state_root()
        )
        self.log_path = self.app_data_dir / "logs" / LOG_FILENAME
        self.server_log_path = self.app_data_dir / "logs" / SERVER_LOG_FILENAME
        self.webview_storage_dir = self.app_data_dir / "webview"
        self._server_factory = server_factory or _default_server_factory
        self._readiness_probe = readiness_probe or _default_readiness_probe
        self._active_work_probe = active_work_probe or _default_active_work_probe
        self._startup_timeout = startup_timeout
        # A supplied in-process factory (tests, embedding) keeps the thread
        # mode; the real app serves from a worker process so the window never
        # shares an interpreter with a running simulation.
        if server_mode is None:
            server_mode = "thread" if server_factory is not None else "process"
        if server_mode not in ("thread", "process"):
            raise ValueError("server_mode must be 'thread' or 'process'")
        self.server_mode = server_mode
        self._worker_command = list(worker_command_override or worker_command())
        self._lock = SingleInstanceLock(self.app_data_dir / LOCK_FILENAME)
        # A smoke test supplies its own key so it can fetch what the window
        # fetches; otherwise every launch has a fresh one.
        self.window_key = (os.environ.get(WINDOW_KEY_ENV, "").strip()
                           or secrets.token_urlsafe(24))
        self._server: Optional[StudioServer] = None
        self._thread: Optional[threading.Thread] = None
        self._process: Optional[subprocess.Popen] = None
        self._port: Optional[int] = None
        self._stopping = threading.Lock()
        # What was open, for the next launch after a crash (desktop/shell.py).
        self.run_record = RunRecord(self.app_data_dir)
        self.previous_run: Optional[dict] = None
        self._run_open = False

    @property
    def running(self) -> bool:
        if self.server_mode == "process":
            # A worker spawned early (prestart) runs before it serves.
            return (self._process is not None and self._process.poll() is None
                    and self._port is not None)
        return self._server is not None and self._thread is not None

    @property
    def worker_pid(self) -> Optional[int]:
        return self._process.pid if self._process is not None else None

    @property
    def url(self) -> str:
        if self._port is None:
            raise RuntimeError("Desktop session has not started")
        return f"http://127.0.0.1:{self._port}"

    @property
    def window_url(self) -> str:
        """The address the native window opens: it hands over the window key."""
        if self.server_mode != "process":
            return self.url
        return f"{self.url}/?cvx-launch={self.window_key}"

    def claim(self) -> None:
        """Hold the single-instance lock now, before any window opens.

        Raises AlreadyRunningError when another CartoVox owns this data
        folder; the launcher then hands its request to that one.
        """
        self._lock.acquire()

    def owner_pid(self) -> Optional[int]:
        return self._lock.owner_pid()

    def _prepare(self) -> None:
        """What a start does before the server: the lock, the run record,
        the Matplotlib cache folder the worker inherits, the log."""
        self._lock.acquire()
        if not self._run_open:
            from desktop.version import APP_VERSION
            unclean = self.run_record.begin(APP_VERSION)
            self.previous_run = unclean or self.previous_run
            self._run_open = True
        if getattr(sys, "frozen", False):
            # PyInstaller intentionally chooses a fresh Matplotlib cache for
            # one-file bundles. CartoVox is a stable one-folder app, so retaining
            # the font cache avoids rebuilding it on every desktop launch.
            matplotlib_cache = self.app_data_dir / "cache" / "matplotlib"
            matplotlib_cache.mkdir(parents=True, exist_ok=True)
            os.environ["MPLCONFIGDIR"] = str(matplotlib_cache)
        self.log_path = configure_logging(self.app_data_dir / "logs")

    def prestart(self) -> bool:
        """Spawn the server worker now, before the window exists.

        The worker used to be spawned once the window's GUI loop ran, after
        the window toolkit had been imported and the window made (0.1-0.2 s
        on a Mac, more on a first start after installing); its own start
        (an interpreter, the server's imports) then began. Spawned here, the
        two overlap, and ``start`` only waits for the worker's port.
        Whether a worker is starting; a failure here is left for ``start``
        to meet again and report.
        """
        if self.server_mode != "process" or self._process is not None:
            return self._process is not None
        try:
            self._prepare()
            self.webview_storage_dir.mkdir(parents=True, exist_ok=True)
            self._spawn_worker()
            return True
        except Exception:  # noqa: BLE001 - start() tries again and says why
            logging.getLogger(LOGGER_NAME).exception(
                "The server worker could not be started early")
            self._process = None
            return False

    def start(self) -> "DesktopSession":
        if self.running:
            return self

        self._prepare()
        logger = logging.getLogger(LOGGER_NAME)
        try:
            self.webview_storage_dir.mkdir(parents=True, exist_ok=True)
            deadline = time.monotonic() + self._startup_timeout
            if self.server_mode == "process":
                self._start_worker_process(deadline)
            else:
                # A stable origin lets localStorage survive app restarts. The
                # server falls forward one port if another program owns it.
                server, port = self._server_factory(DESKTOP_PORT, "127.0.0.1")
                self._server = server
                self._port = int(port)
                self._thread = threading.Thread(
                    target=self._serve,
                    name="atlas-local-server",
                    daemon=True,
                )
                self._thread.start()
            self._wait_until_ready(deadline)
        except BaseException:
            logger.exception("Desktop startup failed")
            self.stop()
            raise

        logger.info("CartoVox started at %s (%s mode)", self.url,
                    self.server_mode)
        return self

    def _start_worker_process(self, deadline: float) -> None:
        """The worker prestart spawned, or a new one, once it has said its port."""
        if self._process is None or self._process.poll() is not None:
            self._spawn_worker()
        self._await_announcement(deadline)

    def _spawn_worker(self) -> None:
        env = dict(os.environ)
        env[WORKER_ENV] = "1"
        env.setdefault(WORKER_PORT_ENV, str(DESKTOP_PORT))
        env[WORKER_LOG_DIR_ENV] = str(self.app_data_dir / "logs")
        env[WINDOW_KEY_ENV] = self.window_key
        env[OPENED_FILES_DIR_ENV] = str(self.app_data_dir / OPENED_DIRNAME)
        # The frozen worker is the app binary itself; the source worker is
        # ``python -m desktop.launcher`` run from the project root.
        cwd = None if getattr(sys, "frozen", False) else str(
            Path(__file__).resolve().parents[1])
        popen_kwargs: dict = {}
        if os.name == "nt":
            popen_kwargs["creationflags"] = getattr(
                subprocess, "CREATE_NO_WINDOW", 0)
        self.server_log_path.parent.mkdir(parents=True, exist_ok=True)
        stderr_log = open(self.server_log_path.with_suffix(".stderr.log"),
                          "ab")
        try:
            self._process = subprocess.Popen(
                self._worker_command, env=env, cwd=cwd,
                stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                stderr=stderr_log, **popen_kwargs)
        finally:
            stderr_log.close()

    def _await_announcement(self, deadline: float) -> None:
        assert self._process is not None
        announced: dict = {}
        failure: list[BaseException] = []

        def read_announcement() -> None:
            try:
                assert self._process is not None and self._process.stdout
                line = self._process.stdout.readline()
                if line:
                    announced.update(json.loads(line.decode("utf-8")))
            except BaseException as exc:      # reported by the waiter
                failure.append(exc)

        reader = threading.Thread(target=read_announcement, daemon=True)
        reader.start()
        reader.join(timeout=max(0.0, deadline - time.monotonic()))
        if failure:
            raise RuntimeError(
                f"The server worker's port announcement was unreadable: "
                f"{failure[0]}")
        if "port" not in announced:
            if self._process.poll() is not None:
                raise RuntimeError(
                    "The server worker exited during startup "
                    f"(code {self._process.returncode}); see "
                    f"{self.server_log_path}")
            raise TimeoutError(
                "The server worker did not announce its port in time")
        self._port = int(announced["port"])
        # Nothing else is expected on this pipe, and nothing may be allowed
        # to accumulate in it: a full pipe blocks the worker mid-print.
        if self._process.stdout is not None:
            drain_stream(self._process.stdout)

    def _serve(self) -> None:
        assert self._server is not None
        try:
            self._server.serve_forever(poll_interval=0.2)
        except BaseException:
            logging.getLogger(LOGGER_NAME).exception("Local server stopped unexpectedly")

    def _wait_until_ready(self, deadline: float) -> None:
        while time.monotonic() < deadline:
            if self._thread is not None and not self._thread.is_alive():
                raise RuntimeError("The local CartoVox server stopped during startup")
            if self._process is not None and self._process.poll() is not None:
                raise RuntimeError(
                    "The server worker stopped during startup "
                    f"(code {self._process.returncode}); see "
                    f"{self.server_log_path}")
            if self._readiness_probe(self.url):
                return
            time.sleep(0.05)
        raise TimeoutError("The local CartoVox server did not become ready in time")

    def active_jobs(self) -> Optional[list[dict]]:
        """Background jobs that make an immediate close unsafe.

        None means the worker could not be asked (it may be busy building);
        callers treat that as possibly busy, never as idle.
        """
        if not self.running:
            return []
        return self._active_work_probe(self.url)

    def stop(self, *_event_args: object) -> None:
        """Stop the server and release the lock. Safe to call repeatedly."""
        with self._stopping:
            server, thread = self._server, self._thread
            process, self._process = self._process, None
            self._server = None
            self._thread = None
            self._port = None
            try:
                if process is not None:
                    self._stop_worker_process(process)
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
                if self._run_open:
                    self._run_open = False
                    self.run_record.finish()
                self._lock.release()
                if server is not None or process is not None:
                    logging.getLogger(LOGGER_NAME).info("CartoVox stopped cleanly")

    @staticmethod
    def _stop_worker_process(process: subprocess.Popen) -> None:
        """Close the lifeline, give the worker a moment, then insist."""
        logger = logging.getLogger(LOGGER_NAME)
        try:
            if process.stdin is not None:
                process.stdin.close()
        except OSError:
            pass
        try:
            process.wait(timeout=WORKER_STOP_GRACE_SECONDS)
        except subprocess.TimeoutExpired:
            logger.warning("Server worker ignored the lifeline; terminating")
            process.terminate()
            try:
                process.wait(timeout=WORKER_STOP_GRACE_SECONDS)
            except subprocess.TimeoutExpired:
                logger.error("Server worker ignored SIGTERM; killing")
                process.kill()
                process.wait(timeout=WORKER_STOP_GRACE_SECONDS)
        finally:
            for stream in (process.stdout, process.stderr):
                try:
                    if stream is not None:
                        stream.close()
                except OSError:
                    pass

    def __enter__(self) -> "DesktopSession":
        return self.start()

    def __exit__(
        self,
        exc_type: Optional[Type[BaseException]],
        exc: Optional[BaseException],
        traceback: Optional[TracebackType],
    ) -> None:
        self.stop()
