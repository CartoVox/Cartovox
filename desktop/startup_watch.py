"""Where a launch got to, kept where a tester can send it, and safe graphics.

A Windows tester's CartoVox opened, froze and closed, and nothing on disk
said where. The window process began its log only once the local service had
started; pywebview's own messages (a WebView2 that failed to initialise among
them) went to a console a windowed build does not have; a WebView2 browser or
GPU process that died was never reported; and a native fault in the window
process left no trace at all. This module keeps what support needs:

* a fault log (``logs/cartovox-crash.log``) that Python's faulthandler writes
  every thread's stack to when the process takes a fatal native fault;
* a trail of the launch's steps (``logs/startup-trail.json``) that the next
  launch reads back, so a launch that never opened is named as one;
* a watchdog that writes every thread's stack to the log when a launch has
  not finished opening after a minute and a half;
* a line in the log for every WebView2 child process that fails, with its
  kind, reason and exit code.

On Windows the fault log can also hold an access violation that .NET turned
into an exception and handled (faulthandler sees it first): the block that
ended a run is the last one before the next "started" line.

Safe graphics is the other half. WebView2 reads extra browser arguments from
``WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS`` and appends them to the ones
pywebview passes, so setting it before the window starts takes the GPU out of
the window: for computers whose graphics driver, or a GPU process that cannot
start in its sandbox, takes the whole window down. It is on only when asked
for (``--safe-graphics``, ``CARTOVOX_SAFE_GRAPHICS=1``) or after the author
said yes to it when the previous launch never opened, or turned it on in
Settings (DesktopApi.set_safe_graphics, the same graphics.json);
``--normal-graphics`` or Settings turns it off again. On Linux the window is Qt WebEngine, which reads its
Chromium switches from ``QTWEBENGINE_CHROMIUM_FLAGS`` when it starts; the
same choice adds its switches there (Linux has no question box before Qt
starts, so it is never asked, only told).

Linux also gets a watch on the page's render process: Qt WebEngine leaves
the window an empty dark page when that process dies (a crash, or the
system stopping it for memory). ``RenderCrashWatch`` logs why, reopens the
page and keeps a notice for the page to show once it is back.
"""

from __future__ import annotations

import faulthandler
import json
import logging
import os
import sys
import threading
import time
import traceback
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Iterable, Mapping, MutableMapping, Optional

from world import windows_safe


TRAIL_FILENAME = "startup-trail.json"
FAULT_LOG_FILENAME = "cartovox-crash.log"
#: The fault log is rotated once it is this large, keeping one older file.
FAULT_LOG_MAX_BYTES = 1024 * 1024
#: The watchdog writes every thread's stack once a launch has taken this long.
#: Generous: a first start after installing is checked file by file by the
#: system, and the service alone may take its whole eight seconds.
STARTUP_WATCH_SECONDS = 90.0

SAFE_GRAPHICS_ENV = "CARTOVOX_SAFE_GRAPHICS"
SAFE_GRAPHICS_FLAG = "--safe-graphics"
NORMAL_GRAPHICS_FLAG = "--normal-graphics"
GRAPHICS_FILENAME = "graphics.json"
WEBVIEW2_ARGUMENTS_ENV = "WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS"
#: No GPU in the window, and no sandbox round a GPU process that cannot start
#: inside one (WebView2 on Windows 11 25H2 with two graphics adapters: its GPU
#: process crashes in a loop until WebView2 gives up). The window only ever
#: shows CartoVox's own pages from this computer.
SAFE_GRAPHICS_ARGUMENTS = ("--disable-gpu", "--disable-gpu-sandbox")
QTWEBENGINE_FLAGS_ENV = "QTWEBENGINE_CHROMIUM_FLAGS"
#: Qt WebEngine (Linux): no GPU, and no GPU compositing, which otherwise
#: still hands the window GPU textures. Chromium no longer falls back to its
#: software WebGL on its own, so the 3D views would have nothing to draw with:
#: SwiftShader is allowed back in. It is called unsafe for web pages from
#: anywhere; this window only shows CartoVox's own pages from this computer.
LINUX_SAFE_GRAPHICS_ARGUMENTS = ("--disable-gpu", "--disable-gpu-compositing",
                                 "--enable-unsafe-swiftshader")
#: Systems that start in safe graphics unless the author turned it off.
#: XWayland on the NVIDIA driver cannot hand Qt the GPU's frames ("Failed to
#: get native pixmap due to dma_buf acquisition failure", "Compositor returned
#: null texture"): a hybrid RTX + Radeon tester on KDE Wayland got a dark,
#: empty window. Native Wayland there froze on dropdowns instead (1.1.3).
AUTOMATIC_SAFE_GRAPHICS = {
    "xwayland-nvidia": "on automatically: XWayland with the NVIDIA driver",
}
SETTINGS_OFF_REASON = "turned off in Settings"

_TRUE = {"1", "true", "yes", "on"}
_FALSE = {"0", "false", "no", "off"}
_FAULT_FILE = None


def _now_text() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def enable_fault_log(log_dir: Path, filename: str = FAULT_LOG_FILENAME) -> Optional[Path]:
    """Send a fatal native fault's stacks, every thread's, to a file in ``log_dir``.

    Returns the file, or None when it could not be opened (the launch goes
    on without it). Safe to call more than once.
    """
    global _FAULT_FILE
    path = Path(log_dir) / filename
    if _FAULT_FILE is not None and faulthandler.is_enabled():
        return path
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.is_file() and path.stat().st_size > FAULT_LOG_MAX_BYTES:
            windows_safe.replace_file(path, path.with_name(path.name + ".1"))
        handle = open(path, "a", encoding="utf-8")
        handle.write(f"\n--- CartoVox process {os.getpid()} started {_now_text()} ---\n")
        handle.flush()
        faulthandler.enable(file=handle, all_threads=True)
    except (OSError, RuntimeError, ValueError):
        logging.getLogger(__name__).debug("No fault log", exc_info=True)
        return None
    _FAULT_FILE = handle
    return path


def route_logger(name: str, into: str, level: int = logging.INFO) -> None:
    """Write logger ``name`` to the files logger ``into`` writes to.

    pywebview logs to a console handler; a windowed build has no console, so
    what it said (a WebView2 that failed to start, an exception in one of its
    event handlers) was lost.
    """
    source = logging.getLogger(name)
    for handler in logging.getLogger(into).handlers:
        if isinstance(handler, logging.FileHandler) and handler not in source.handlers:
            source.addHandler(handler)
    if source.level == logging.NOTSET or source.level > level:
        source.setLevel(level)


def thread_stacks() -> str:
    """Every Python thread's current stack, named, as text."""
    names = {thread.ident: thread.name for thread in threading.enumerate()}
    blocks = []
    for ident, frame in sys._current_frames().items():
        stack = "".join(traceback.format_stack(frame))
        blocks.append(f"Thread {names.get(ident, '?')} ({ident}):\n{stack}")
    return "\n".join(blocks)


class StartupTrail:
    """The steps one launch reached, in ``logs/startup-trail.json``.

    Steps, in order: ``launched`` (this process holds the data folder),
    ``window`` (the native window exists), ``gui`` (its event loop runs),
    ``service`` (the local service answered and the app page was asked for).
    ``opened`` is the app page having loaded; ``closed`` a window closed
    before that. A record still ``opening`` at the next launch is a launch
    that froze, crashed or was ended.
    """

    def __init__(self, log_dir: Path):
        self.path = Path(log_dir) / TRAIL_FILENAME
        self.previous = self._read()
        self.finished = threading.Event()
        self._record: dict = {}
        self._began = time.monotonic()
        self._lock = threading.Lock()

    def _read(self) -> dict:
        try:
            record = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return record if isinstance(record, dict) else {}

    def _write(self) -> None:
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            windows_safe.atomic_write_text(self.path, json.dumps(self._record, indent=1))
        except OSError:
            logging.getLogger(__name__).debug("Startup trail not written", exc_info=True)

    def previous_failed(self) -> bool:
        """The last launch never opened and was not closed."""
        return self.previous.get("outcome") == "opening"

    def previous_reached(self, step: str) -> bool:
        return any(entry[0] == step for entry in self.previous.get("steps") or ()
                   if isinstance(entry, (list, tuple)) and entry)

    def describe_previous(self) -> str:
        steps = [entry for entry in self.previous.get("steps") or ()
                 if isinstance(entry, (list, tuple)) and len(entry) >= 2]
        last = steps[-1] if steps else ["launched", 0]
        problems = "; ".join(str(item) for item in self.previous.get("problems") or ())
        text = (f"The previous launch (process {self.previous.get('pid', '?')}, "
                f"{self.previous.get('started_utc', 'at an unknown time')}) never opened: "
                f"its last step was '{last[0]}', {last[1]} s in")
        if self.previous.get("failed_before"):
            text += f", after {self.previous['failed_before']} more like it"
        return text + (f". It reported: {problems}" if problems else ".")

    def begin(self, **facts) -> None:
        with self._lock:
            self._began = time.monotonic()
            self._record = {
                "pid": os.getpid(), "started_utc": _now_text(), "outcome": "opening",
                "steps": [["launched", 0.0]], "problems": [],
                "failed_before": (int(self.previous.get("failed_before") or 0) + 1
                                  if self.previous_failed() else 0),
                **facts,
            }
            self._write()

    @property
    def last_step(self) -> str:
        steps = self._record.get("steps") or [["", 0]]
        return steps[-1][0]

    @property
    def outcome(self) -> str:
        return str(self._record.get("outcome") or "")

    def reach(self, step: str) -> None:
        with self._lock:
            if not self._record or self.outcome != "opening":
                return
            self._record["steps"].append([step, round(time.monotonic() - self._began, 2)])
            self._write()

    def note(self, problem: str) -> None:
        """Something that went wrong on the way, kept for the next launch to read."""
        with self._lock:
            if not self._record:
                return
            problems = self._record.setdefault("problems", [])
            if len(problems) < 20:
                problems.append(str(problem)[:300])
                self._write()

    def _finish(self, outcome: str) -> None:
        with self._lock:
            if not self._record or self.outcome != "opening":
                return
            self._record["outcome"] = outcome
            self._record["seconds"] = round(time.monotonic() - self._began, 2)
            self._record["failed_before"] = 0
            self._write()
        self.finished.set()

    def opened(self) -> None:
        self._finish("opened")

    def closed(self) -> None:
        self._finish("closed")


class StartupWatchdog:
    """Write every thread's stack to the log once a launch has not opened in time."""

    def __init__(self, trail: StartupTrail, logger: logging.Logger, *,
                 seconds: float = STARTUP_WATCH_SECONDS):
        self.trail = trail
        self.logger = logger
        self.seconds = float(seconds)
        self.reported = threading.Event()

    def start(self) -> threading.Thread:
        thread = threading.Thread(target=self._watch, name="cartovox-startup-watchdog",
                                  daemon=True)
        thread.start()
        return thread

    def _watch(self) -> None:
        if self.trail.finished.wait(self.seconds):
            return
        try:
            self.logger.warning(
                "CartoVox has not finished opening after %.0f s; its last step was "
                "'%s'. Every thread's stack follows.\n%s",
                self.seconds, self.trail.last_step, thread_stacks())
            self.trail.note(f"not open after {self.seconds:.0f} s, at '{self.trail.last_step}'")
        finally:
            self.reported.set()


def describe_process_failure(args) -> str:
    """A WebView2 ProcessFailed event's facts, as one line."""
    parts = []
    for name in ("ProcessFailedKind", "Reason", "ExitCode", "ProcessDescription",
                 "FailureSourceModulePath"):
        try:
            value = getattr(args, name)
        except Exception:  # noqa: BLE001 - older runtimes lack the later fields
            continue
        if value is not None and str(value) != "":
            parts.append(f"{name}={value}")
    return "WebView2 process failed: " + (", ".join(parts) or "no details")


def watch_webview2_processes(window, logger: logging.Logger, *,
                             trail: Optional[StartupTrail] = None,
                             platform: Optional[str] = None) -> bool:
    """Log every WebView2 browser, GPU or renderer process that fails (Windows).

    Called once the window's first page has loaded, when the control's
    CoreWebView2 exists; the handler is attached on the window's own thread,
    the only one WebView2 lets touch it. Never raises.
    """
    if (platform or sys.platform) != "win32":
        return False
    try:
        from System import Func, Type  # type: ignore[import-not-found]
        from webview.platforms.winforms import BrowserView
        form = BrowserView.instances.get(window.uid)
        control = getattr(getattr(form, "browser", None), "webview", None)
        if form is None or control is None:
            return False

        def failed(_sender, args):
            line = describe_process_failure(args)
            logger.error("%s", line)
            if trail is not None:
                trail.note(line)

        def attach():
            core = control.CoreWebView2
            if core is not None:
                core.ProcessFailed += failed

        form.Invoke(Func[Type](attach))
        return True
    except Exception:  # noqa: BLE001 - diagnostics never stop a launch
        logger.exception("Could not watch the WebView2 processes")
        return False


# -- the page's render process (Linux, Qt WebEngine) ----------------------

#: A second stop within this long suggests the graphics, not one bad moment.
RENDER_REPEAT_SECONDS = 300.0
#: The page is not reopened once it has stopped this often within that time:
#: a page that dies as it loads would otherwise reload for ever. Closing
#: still works.
RENDER_MAX_REOPENS = 3
#: QWebEnginePage.RenderProcessTerminationStatus, by value.
RENDER_STATUS_NAMES = {0: "normal", 1: "abnormal", 2: "crashed", 3: "killed"}


def render_status_name(status) -> str:
    """'normal', 'abnormal', 'crashed' or 'killed' for a termination status
    (a Qt enum member, or its plain number)."""
    value = getattr(status, "value", status)
    try:
        return RENDER_STATUS_NAMES.get(int(value), "abnormal")
    except (TypeError, ValueError):
        name = str(getattr(status, "name", status)).lower()
        for word in ("normal", "crashed", "killed"):
            if word in name:
                return word
        return "abnormal"


def _qt_view(window):
    """The window's QWebEngineView, found through pywebview's Qt window."""
    native = getattr(window, "native", None)
    if native is None:
        from webview.platforms.qt import BrowserView  # type: ignore[import-not-found]
        native = BrowserView.instances.get(getattr(window, "uid", None))
    return getattr(native, "webview", None)


def _qt_soon(callback: Callable[[], None]) -> None:
    """Run ``callback`` from the Qt event loop, after the signal that asked."""
    try:
        from qtpy import QtCore  # type: ignore[import-not-found]
    except ImportError:
        callback()
        return
    QtCore.QTimer.singleShot(0, callback)


class RenderCrashWatch:
    """Reopen the window's page when its render process dies (Linux).

    Qt WebEngine leaves an empty dark page in the window when the page's
    render process stops: a crash, or the system stopping it for memory. A
    tester's window went dark like that in the city builder, and its close
    button then did nothing, because closing asked the dead page to save.

    ``terminated`` runs on the Qt GUI thread: it logs, marks the page dead
    (the close path then does not ask it anything), and reloads the page
    from the event loop. The page asks for the notice once it is back
    (``take_notice``, through the desktop bridge). Never raises.
    """

    def __init__(self, logger: logging.Logger, *, trail: Optional[StartupTrail] = None,
                 clock: Callable[[], float] = time.monotonic,
                 soon: Callable[[Callable[[], None]], None] = _qt_soon,
                 safe_graphics: bool = False):
        self.logger = logger
        self.trail = trail
        self.safe_graphics = safe_graphics
        self._clock = clock
        self._soon = soon
        self._lock = threading.Lock()
        self._stops: list[float] = []
        self._notice: Optional[dict] = None
        self._view = None
        self._window = None
        self.dead = False

    def attach(self, window, *, platform: Optional[str] = None) -> bool:
        """Listen to ``window``'s page. False (and a log line) where there is none."""
        if not (platform or sys.platform).startswith("linux"):
            return False
        try:
            view = _qt_view(window)
            page = view.page() if view is not None else None
            signal = getattr(page, "renderProcessTerminated", None)
            if signal is None:
                self.logger.info("The window's page has no render-process signal; not watched")
                return False
            self._view, self._window = view, window
            signal.connect(self.terminated)
            return True
        except Exception:  # noqa: BLE001 - diagnostics never stop a launch
            self.logger.exception("Could not watch the window's render process")
            return False

    def terminated(self, status, exit_code=None) -> None:
        try:
            name = render_status_name(status)
            if name == "normal" or getattr(self._window, "_atlas_close_ready", False):
                # The page closed with its window: nothing to reopen.
                self.logger.info("The window's page process ended (%s, exit code %s)",
                                 name, exit_code)
                return
            now = self._clock()
            with self._lock:
                self._stops = [when for when in self._stops
                               if now - when <= RENDER_REPEAT_SECONDS] + [now]
                repeated = len(self._stops) >= 2
                reopen = len(self._stops) <= RENDER_MAX_REOPENS
                self.dead = True
                self._notice = {"reason": name, "repeated": repeated,
                                "safe_graphics": bool(self.safe_graphics)}
            line = (f"The window's page process stopped: status={name}, exit code={exit_code}"
                    + (" (again, within five minutes)" if repeated else ""))
            if self.trail is not None:
                self.trail.note(line)
            if not reopen:
                self.logger.error("%s; it stopped %d times in five minutes, so it is not "
                                  "reopened again", line, RENDER_MAX_REOPENS + 1)
                return
            self.logger.error("%s; reopening the page", line)
            self._soon(self._reload)
        except Exception:  # noqa: BLE001 - runs inside a Qt signal
            self.logger.exception("Could not handle the stopped page process")

    def _reload(self) -> None:
        try:
            self._view.reload()
        except Exception:  # noqa: BLE001 - the window stays dark, closing still works
            self.logger.exception("Could not reopen the window's page")

    def page_loaded(self) -> None:
        """A page finished loading in the window: it answers again."""
        with self._lock:
            self.dead = False

    def take_notice(self) -> Optional[dict]:
        """What the page should say about the last stop, once."""
        with self._lock:
            notice, self._notice = self._notice, None
        return notice


# -- safe graphics ---------------------------------------------------------

def read_graphics(app_data_dir: Path) -> dict:
    try:
        record = json.loads((Path(app_data_dir) / GRAPHICS_FILENAME).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return record if isinstance(record, dict) else {}


def write_graphics(app_data_dir: Path, record: Optional[Mapping]) -> None:
    path = Path(app_data_dir) / GRAPHICS_FILENAME
    try:
        if record is None:
            path.unlink(missing_ok=True)
        else:
            windows_safe.atomic_write_text(path, json.dumps(dict(record), indent=1))
    except OSError:
        logging.getLogger(__name__).debug("Graphics choice not saved", exc_info=True)


def safe_graphics_choice(argv: Iterable[str], environ: Mapping[str, str],
                         saved: Mapping) -> tuple[bool, str]:
    """Whether this launch keeps the GPU out of the window, and why.

    An explicit word (the launch flags, then the environment variable) wins
    over the saved choice. ``(False, "")`` means nobody has said anything.
    """
    argv = list(argv)
    if NORMAL_GRAPHICS_FLAG in argv:
        return False, NORMAL_GRAPHICS_FLAG
    if SAFE_GRAPHICS_FLAG in argv:
        return True, SAFE_GRAPHICS_FLAG
    value = str(environ.get(SAFE_GRAPHICS_ENV, "")).strip().lower()
    if value in _FALSE:
        return False, f"{SAFE_GRAPHICS_ENV}={value}"
    if value in _TRUE:
        return True, f"{SAFE_GRAPHICS_ENV}={value}"
    if saved.get("safe") is True:
        if saved.get("chosen_in") == "settings":
            return True, "chosen in Settings"
        return True, "chosen after a launch that did not open"
    if saved.get("safe") is False:
        return False, SETTINGS_OFF_REASON
    return False, ""


def graphics_switch_supported(platform: Optional[str] = None) -> bool:
    """Windows (WebView2) and Linux (Qt WebEngine) can start their window
    without the GPU; a Mac's WebKit window has no such switch."""
    platform = platform or sys.platform
    return platform == "win32" or platform.startswith("linux")


def forced_graphics(argv: Iterable[str], environ: Mapping[str, str]) -> Optional[tuple[bool, str]]:
    """``(safe, "flag" | "env")`` when a launch flag or the environment
    variable decides safe graphics, so the saved choice does not; else None."""
    argv = list(argv)
    safe, reason = safe_graphics_choice(argv, environ, {})
    if not reason:
        return None
    return safe, "flag" if reason in (SAFE_GRAPHICS_FLAG, NORMAL_GRAPHICS_FLAG) else "env"


def save_safe_graphics(app_data_dir: Path, on: bool) -> bool:
    """Save the author's choice from Settings for the next launch; True when
    graphics.json now says what was asked. Off is kept as a choice, so a
    system that starts in safe graphics automatically stays off;
    ``--normal-graphics`` forgets the choice instead."""
    write_graphics(app_data_dir, {"safe": bool(on), "chosen_utc": _now_text(),
                                  "chosen_in": "settings"})
    return read_graphics(app_data_dir).get("safe") is bool(on)


def browser_environment_before(environ: Mapping[str, str]) -> dict:
    """The window browser's switch variables as they were before safe
    graphics added to them, kept so a relaunch starts from the same place
    and decides again (a launch that turned it off must not inherit them)."""
    return {key: environ.get(key) for key in (WEBVIEW2_ARGUMENTS_ENV, QTWEBENGINE_FLAGS_ENV)}


def add_browser_arguments(environ: MutableMapping[str, str], key: str,
                          arguments: Iterable[str]) -> str:
    """Append browser switches to the variable ``key``, keeping any already set."""
    present = str(environ.get(key, "")).split()
    merged = present + [argument for argument in arguments if argument not in present]
    environ[key] = " ".join(merged)
    return environ[key]


def add_webview2_arguments(environ: MutableMapping[str, str],
                           arguments: Iterable[str] = SAFE_GRAPHICS_ARGUMENTS) -> str:
    """Append browser arguments for WebView2, keeping any already set."""
    return add_browser_arguments(environ, WEBVIEW2_ARGUMENTS_ENV, arguments)


def add_qtwebengine_flags(environ: MutableMapping[str, str],
                          arguments: Iterable[str] = LINUX_SAFE_GRAPHICS_ARGUMENTS) -> str:
    """Append Chromium switches for Qt WebEngine, keeping any already set."""
    return add_browser_arguments(environ, QTWEBENGINE_FLAGS_ENV, arguments)


SAFE_GRAPHICS_TITLE = "CartoVox did not open last time"
SAFE_GRAPHICS_QUESTION = (
    "The last time CartoVox started, its window did not finish opening.\n\n"
    "On some computers the graphics driver takes the window down. CartoVox can "
    "open without using the graphics processor: everything still works, but "
    "the turning globe is not drawn and large maps may scroll less smoothly.\n\n"
    "Open CartoVox without the graphics processor from now on?\n\n"
    "(To go back later, turn off Safe graphics in Settings, under Updates & support.)"
)


def windows_yes_no(title: str, text: str) -> bool:
    import ctypes

    MB_YESNO, MB_ICONQUESTION, MB_SETFOREGROUND, IDYES = 0x4, 0x20, 0x10000, 6
    answer = ctypes.windll.user32.MessageBoxW(  # type: ignore[attr-defined]
        None, text, title, MB_YESNO | MB_ICONQUESTION | MB_SETFOREGROUND)
    return answer == IDYES


def choose_graphics(trail: StartupTrail, app_data_dir: Path, logger: logging.Logger, *,
                    argv: Optional[Iterable[str]] = None,
                    environ: Optional[MutableMapping[str, str]] = None,
                    platform: Optional[str] = None,
                    ask: Optional[Callable[[str, str], bool]] = None,
                    automatic: str = "") -> bool:
    """Decide safe graphics for this launch and set the window's browser up for it.

    Windows (WebView2) and Linux (Qt WebEngine); a Mac's WebKit window has
    no such switch. On Windows the author is asked only when the previous
    launch made its window and never opened, and nothing has been said
    either way; a working computer is never asked. Linux is never asked:
    there is no question box before Qt starts. Called before the window
    toolkit is imported, so the switches are there when its browser starts.
    ``automatic`` names a Linux system that starts in safe graphics unless
    the author or the launch said otherwise (AUTOMATIC_SAFE_GRAPHICS).
    """
    argv = list(sys.argv[1:] if argv is None else argv)
    environ = os.environ if environ is None else environ
    platform = platform or sys.platform
    linux = platform.startswith("linux")
    if platform != "win32" and not linux:
        return False
    if NORMAL_GRAPHICS_FLAG in argv:
        write_graphics(app_data_dir, None)
    saved = read_graphics(app_data_dir)
    safe, reason = safe_graphics_choice(argv, environ, saved)
    if linux and not safe and not reason and automatic in AUTOMATIC_SAFE_GRAPHICS:
        safe, reason = True, AUTOMATIC_SAFE_GRAPHICS[automatic]
    if not linux and not safe and reason in ("", SETTINGS_OFF_REASON) and trail.previous_failed() \
            and trail.previous_reached("window"):
        try:
            agreed = (ask or windows_yes_no)(SAFE_GRAPHICS_TITLE, SAFE_GRAPHICS_QUESTION)
        except Exception:  # noqa: BLE001 - no question box, no change
            logger.exception("Could not ask about safe graphics")
            agreed = False
        logger.info("Asked about safe graphics after a launch that did not open: %s",
                    "yes" if agreed else "no")
        if agreed:
            write_graphics(app_data_dir, {"safe": True, "chosen_utc": _now_text(),
                                          "after": trail.describe_previous()})
            safe, reason = True, "chosen after a launch that did not open"
    if safe:
        if linux:
            value, browser = add_qtwebengine_flags(environ), "Qt WebEngine"
        else:
            value, browser = add_webview2_arguments(environ), "WebView2"
        logger.warning("Safe graphics is on (%s): %s starts with '%s'. "
                       "Turn it off in Settings or start CartoVox with %s.", reason, browser,
                       value, NORMAL_GRAPHICS_FLAG)
    return safe
