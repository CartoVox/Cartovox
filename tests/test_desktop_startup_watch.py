"""A launch that froze or crashed leaves a trail, and safe graphics is asked for.

A Windows tester's CartoVox opened, froze and closed with nothing on disk to
say where (desktop/startup_watch.py).
"""

import json
import logging
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

from desktop import startup_watch
from desktop.startup_watch import (
    GRAPHICS_FILENAME,
    LINUX_SAFE_GRAPHICS_ARGUMENTS,
    QTWEBENGINE_FLAGS_ENV,
    RENDER_REPEAT_SECONDS,
    RenderCrashWatch,
    add_qtwebengine_flags,
    NORMAL_GRAPHICS_FLAG,
    SAFE_GRAPHICS_ARGUMENTS,
    SAFE_GRAPHICS_ENV,
    SAFE_GRAPHICS_FLAG,
    WEBVIEW2_ARGUMENTS_ENV,
    StartupTrail,
    StartupWatchdog,
    add_webview2_arguments,
    choose_graphics,
    describe_process_failure,
    safe_graphics_choice,
)


def _launch(log_dir, *steps, outcome=None):
    trail = StartupTrail(log_dir)
    trail.begin()
    for step in steps:
        trail.reach(step)
    if outcome == "opened":
        trail.opened()
    elif outcome == "closed":
        trail.closed()
    return trail


def test_a_launch_that_never_opened_is_named_by_the_next_one(tmp_path):
    _launch(tmp_path, "window", "gui")
    following = StartupTrail(tmp_path)
    assert following.previous_failed() is True
    assert following.previous_reached("window") and not following.previous_reached("service")
    assert "last step was 'gui'" in following.describe_previous()


def test_an_opened_or_closed_launch_is_not_a_failure(tmp_path):
    _launch(tmp_path, "window", "gui", "service", outcome="opened")
    assert StartupTrail(tmp_path).previous_failed() is False
    # Closed on the splash or the unlock page by the author: not a failure either.
    _launch(tmp_path, "window", outcome="closed")
    assert StartupTrail(tmp_path).previous_failed() is False


def test_failures_in_a_row_are_counted_and_an_open_launch_resets_them(tmp_path):
    _launch(tmp_path, "window")
    _launch(tmp_path, "window")
    third = StartupTrail(tmp_path)
    assert third.previous["failed_before"] == 1
    assert "after 1 more like it" in third.describe_previous()
    _launch(tmp_path, "window", "gui", "service", outcome="opened")
    assert StartupTrail(tmp_path).previous["failed_before"] == 0


def test_steps_after_the_outcome_change_nothing(tmp_path):
    trail = _launch(tmp_path, "window", outcome="opened")
    trail.reach("service")
    trail.closed()
    record = json.loads(trail.path.read_text(encoding="utf-8"))
    assert record["outcome"] == "opened"
    assert [step for step, _seconds in record["steps"]] == ["launched", "window"]


def test_problems_on_the_way_are_kept_for_the_next_launch(tmp_path):
    trail = _launch(tmp_path, "window")
    trail.note("WebView2 process failed: ProcessFailedKind=GpuProcessExited")
    assert "GpuProcessExited" in StartupTrail(tmp_path).describe_previous()


def test_the_watchdog_writes_every_threads_stack_when_a_launch_has_not_opened(tmp_path, caplog):
    trail = _launch(tmp_path, "window", "gui")
    logger = logging.getLogger("test.startup.watchdog")
    watchdog = StartupWatchdog(trail, logger, seconds=0.05)
    with caplog.at_level(logging.WARNING, logger="test.startup.watchdog"):
        watchdog.start().join(timeout=5)
    assert watchdog.reported.is_set()
    text = caplog.text
    assert "not finished opening" in text and "'gui'" in text
    assert "Thread MainThread" in text
    assert "not open after" in json.dumps(json.loads(trail.path.read_text(encoding="utf-8")))


def test_the_watchdog_is_silent_once_the_app_has_opened(tmp_path, caplog):
    trail = _launch(tmp_path, "window", "gui", "service", outcome="opened")
    logger = logging.getLogger("test.startup.quiet")
    with caplog.at_level(logging.WARNING, logger="test.startup.quiet"):
        StartupWatchdog(trail, logger, seconds=0.05).start().join(timeout=5)
    assert caplog.text == ""


def test_a_webview2_process_failure_is_one_readable_line():
    args = SimpleNamespace(ProcessFailedKind="GpuProcessExited", Reason="Crashed",
                           ExitCode=-2147483645, ProcessDescription="")
    line = describe_process_failure(args)
    assert line == ("WebView2 process failed: ProcessFailedKind=GpuProcessExited, "
                    "Reason=Crashed, ExitCode=-2147483645")
    assert describe_process_failure(object()).endswith("no details")


def test_the_webview2_watch_is_windows_only_and_never_raises():
    logger = logging.getLogger("test.startup.webview2")
    assert startup_watch.watch_webview2_processes(object(), logger, platform="darwin") is False
    # No pythonnet here: logged and refused, never raised.
    assert startup_watch.watch_webview2_processes(object(), logger, platform="win32") is False


def test_an_explicit_word_wins_over_the_saved_choice():
    saved = {"safe": True}
    assert safe_graphics_choice([NORMAL_GRAPHICS_FLAG], {}, saved) == (False, NORMAL_GRAPHICS_FLAG)
    assert safe_graphics_choice([SAFE_GRAPHICS_FLAG], {}, {}) == (True, SAFE_GRAPHICS_FLAG)
    assert safe_graphics_choice([], {SAFE_GRAPHICS_ENV: "0"}, saved)[0] is False
    assert safe_graphics_choice([], {SAFE_GRAPHICS_ENV: "yes"}, {})[0] is True
    assert safe_graphics_choice([], {}, saved)[0] is True
    assert safe_graphics_choice([], {}, {}) == (False, "")


def test_webview2_arguments_are_appended_to_what_is_already_set():
    environ = {WEBVIEW2_ARGUMENTS_ENV: "--disable-gpu --lang=de"}
    value = add_webview2_arguments(environ)
    assert value == "--disable-gpu --lang=de --disable-gpu-sandbox"
    assert add_webview2_arguments({}) == " ".join(SAFE_GRAPHICS_ARGUMENTS)


def test_a_working_computer_is_never_asked_and_keeps_its_graphics(tmp_path):
    _launch(tmp_path / "logs", "window", "gui", "service", outcome="opened")
    asked, environ = [], {}
    safe = choose_graphics(StartupTrail(tmp_path / "logs"), tmp_path,
                           logging.getLogger("test.graphics"), argv=[], environ=environ,
                           platform="win32", ask=lambda *a: asked.append(a) or True)
    assert safe is False and asked == [] and environ == {}


def test_after_a_launch_that_never_opened_the_author_is_asked_once(tmp_path):
    logs = tmp_path / "logs"
    _launch(logs, "window", "gui")
    asked, environ = [], {}
    safe = choose_graphics(StartupTrail(logs), tmp_path, logging.getLogger("test.graphics"),
                           argv=[], environ=environ, platform="win32",
                           ask=lambda title, text: asked.append(title) or True)
    assert safe is True and len(asked) == 1
    assert environ[WEBVIEW2_ARGUMENTS_ENV] == " ".join(SAFE_GRAPHICS_ARGUMENTS)
    assert json.loads((tmp_path / GRAPHICS_FILENAME).read_text(encoding="utf-8"))["safe"] is True

    # The choice holds on the next launches without asking again ...
    _launch(logs, "window", "gui")
    environ = {}
    assert choose_graphics(StartupTrail(logs), tmp_path, logging.getLogger("test.graphics"),
                           argv=[], environ=environ, platform="win32",
                           ask=lambda *a: asked.append(a) or True) is True
    assert len(asked) == 1 and WEBVIEW2_ARGUMENTS_ENV in environ
    # ... until the author starts with --normal-graphics, which forgets it.
    environ = {}
    assert choose_graphics(StartupTrail(logs), tmp_path, logging.getLogger("test.graphics"),
                           argv=[NORMAL_GRAPHICS_FLAG], environ=environ, platform="win32",
                           ask=lambda *a: asked.append(a) or False) is False
    assert not (tmp_path / GRAPHICS_FILENAME).exists() and environ == {}


def test_saying_no_changes_nothing_and_a_failure_before_the_window_never_asks(tmp_path):
    logs = tmp_path / "logs"
    _launch(logs, "window")
    environ = {}
    assert choose_graphics(StartupTrail(logs), tmp_path, logging.getLogger("test.graphics"),
                           argv=[], environ=environ, platform="win32",
                           ask=lambda *a: False) is False
    assert environ == {} and not (tmp_path / GRAPHICS_FILENAME).exists()
    _launch(logs)  # stopped before its window existed: not a graphics question
    asked = []
    choose_graphics(StartupTrail(logs), tmp_path, logging.getLogger("test.graphics"),
                    argv=[], environ={}, platform="win32", ask=lambda *a: asked.append(a))
    assert asked == []


def test_safe_graphics_is_a_windows_switch(tmp_path):
    environ = {}
    assert choose_graphics(StartupTrail(tmp_path), tmp_path, logging.getLogger("test.graphics"),
                           argv=[SAFE_GRAPHICS_FLAG], environ=environ, platform="darwin") is False
    assert environ == {}


def test_qtwebengine_flags_are_appended_to_what_is_already_set():
    environ = {QTWEBENGINE_FLAGS_ENV: "--no-sandbox --disable-gpu"}
    assert add_qtwebengine_flags(environ) == ("--no-sandbox --disable-gpu --disable-gpu-compositing"
                                              " --enable-unsafe-swiftshader")
    assert add_qtwebengine_flags({}) == " ".join(LINUX_SAFE_GRAPHICS_ARGUMENTS)
    # Software WebGL stays allowed, so the 3D views still draw in safe graphics.
    assert LINUX_SAFE_GRAPHICS_ARGUMENTS == ("--disable-gpu", "--disable-gpu-compositing",
                                             "--enable-unsafe-swiftshader")


def test_safe_graphics_on_linux_sets_qt_webengine_and_never_asks(tmp_path):
    logs = tmp_path / "logs"
    log = logging.getLogger("test.graphics")
    environ = {QTWEBENGINE_FLAGS_ENV: "--lang=de"}
    assert choose_graphics(StartupTrail(logs), tmp_path, log, argv=[SAFE_GRAPHICS_FLAG],
                           environ=environ, platform="linux") is True
    assert environ == {QTWEBENGINE_FLAGS_ENV: "--lang=de --disable-gpu --disable-gpu-compositing"
                                              " --enable-unsafe-swiftshader"}
    # The variable and the saved choice count on Linux too.
    environ = {SAFE_GRAPHICS_ENV: "1"}
    assert choose_graphics(StartupTrail(logs), tmp_path, log, argv=[], environ=environ,
                           platform="linux") is True
    assert QTWEBENGINE_FLAGS_ENV in environ and WEBVIEW2_ARGUMENTS_ENV not in environ
    (tmp_path / GRAPHICS_FILENAME).write_text(json.dumps({"safe": True}), encoding="utf-8")
    environ = {}
    assert choose_graphics(StartupTrail(logs), tmp_path, log, argv=[], environ=environ,
                           platform="linux") is True
    assert environ[QTWEBENGINE_FLAGS_ENV] == " ".join(LINUX_SAFE_GRAPHICS_ARGUMENTS)
    # A launch that never opened is never a question on Linux.
    (tmp_path / GRAPHICS_FILENAME).unlink()
    _launch(logs, "window", "gui")
    asked, environ = [], {}
    assert choose_graphics(StartupTrail(logs), tmp_path, log, argv=[], environ=environ,
                           platform="linux", ask=lambda *a: asked.append(a) or True) is False
    assert asked == [] and environ == {}


class FakeSignal:
    def __init__(self):
        self.slots = []

    def connect(self, slot):
        self.slots.append(slot)

    def emit(self, *args):
        for slot in self.slots:
            slot(*args)


class FakeView:
    def __init__(self, page):
        self._page = page
        self.reloads = 0

    def page(self):
        return self._page

    def reload(self):
        self.reloads += 1


def _qt_window(page=None):
    page = page if page is not None else SimpleNamespace(renderProcessTerminated=FakeSignal())
    view = FakeView(page)
    return SimpleNamespace(native=SimpleNamespace(webview=view), uid="master"), view, page


def test_a_stopped_render_process_is_logged_reopened_and_told_once(caplog):
    now = [1000.0]
    queued = []
    watch = RenderCrashWatch(logging.getLogger("test.render"), clock=lambda: now[0],
                             soon=queued.append)
    window, view, page = _qt_window()
    assert watch.attach(window, platform="linux") is True
    assert len(page.renderProcessTerminated.slots) == 1
    with caplog.at_level(logging.ERROR, logger="test.render"):
        page.renderProcessTerminated.emit(2, 11)
    assert "status=crashed, exit code=11" in caplog.text
    # Marked dead at once; the reload waits for the event loop, after the signal.
    assert watch.dead is True and view.reloads == 0
    queued.pop()()
    assert view.reloads == 1
    watch.page_loaded()
    assert watch.dead is False
    assert watch.take_notice() == {"reason": "crashed", "repeated": False, "safe_graphics": False}
    assert watch.take_notice() is None
    # A second stop within a few minutes is a repeat (an enum member, as Qt sends it) ...
    now[0] += 60
    page.renderProcessTerminated.emit(SimpleNamespace(value=3, name="KilledTerminationStatus"), 9)
    assert watch.take_notice()["repeated"] is True and watch.dead is True
    # ... one long after is not.
    now[0] += RENDER_REPEAT_SECONDS + 1
    page.renderProcessTerminated.emit(1, 1)
    assert watch.take_notice() == {"reason": "abnormal", "repeated": False, "safe_graphics": False}


def test_a_page_that_keeps_dying_is_not_reopened_for_ever():
    from desktop.startup_watch import RENDER_MAX_REOPENS
    queued = []
    watch = RenderCrashWatch(logging.getLogger("test.render"), clock=lambda: 50.0,
                             soon=queued.append)
    window, view, page = _qt_window()
    assert watch.attach(window, platform="linux")
    for _ in range(RENDER_MAX_REOPENS + 2):
        page.renderProcessTerminated.emit(2, 11)
    assert len(queued) == RENDER_MAX_REOPENS and watch.dead is True


def test_a_normal_end_or_a_closing_window_is_not_reopened():
    queued = []
    watch = RenderCrashWatch(logging.getLogger("test.render"), soon=queued.append)
    window, view, page = _qt_window()
    assert watch.attach(window, platform="linux")
    page.renderProcessTerminated.emit(0, 0)
    window._atlas_close_ready = True
    page.renderProcessTerminated.emit(2, 11)
    assert queued == [] and watch.dead is False and watch.take_notice() is None


def test_the_render_watch_is_linux_only_and_a_missing_signal_only_logs(caplog):
    watch = RenderCrashWatch(logging.getLogger("test.render"))
    window, _view, page = _qt_window()
    assert watch.attach(window, platform="darwin") is False
    assert watch.attach(window, platform="win32") is False
    assert page.renderProcessTerminated.slots == []
    window, _view, _page = _qt_window(page=SimpleNamespace())
    with caplog.at_level(logging.INFO, logger="test.render"):
        assert watch.attach(window, platform="linux") is False
    assert "no render-process signal" in caplog.text
    # A window with no Qt view at all (pywebview without Qt) is a logged miss.
    assert watch.attach(SimpleNamespace(native=None, uid="x"), platform="linux") is False


def test_pywebview_messages_reach_the_desktop_log(tmp_path):
    from desktop.lifecycle import LOGGER_NAME, configure_logging

    log_path = configure_logging(tmp_path)
    startup_watch.route_logger("test.pywebview.like", LOGGER_NAME)
    startup_watch.route_logger("test.pywebview.like", LOGGER_NAME)
    source = logging.getLogger("test.pywebview.like")
    assert sum(isinstance(h, logging.FileHandler) for h in source.handlers) == 1
    source.error("WebView2 initialization failed with exception")
    for handler in source.handlers:
        handler.flush()
    assert "WebView2 initialization failed" in log_path.read_text(encoding="utf-8")


def test_the_fault_log_is_armed_with_a_line_per_process(tmp_path):
    # In a child: enabling faulthandler here would take it from pytest.
    root = Path(__file__).resolve().parents[1]
    script = ("import sys, faulthandler; sys.path.insert(0, %r)\n"
              "from desktop.startup_watch import enable_fault_log\n"
              "path = enable_fault_log(%r)\n"
              "assert enable_fault_log(%r) == path\n"
              "print(path, faulthandler.is_enabled())\n") % (str(root), str(tmp_path), str(tmp_path))
    result = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True,
                            timeout=60, check=True)
    path_text, enabled = result.stdout.split()
    assert enabled == "True" and Path(path_text).name == "cartovox-crash.log"
    assert Path(path_text).read_text(encoding="utf-8").count("started") == 1
