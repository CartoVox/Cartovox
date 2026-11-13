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
