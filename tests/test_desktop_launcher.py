import pytest

from desktop.launcher import (
    _confirm_close_if_busy,
    _debug_enabled,
    _smoke_test_seconds,
)


class FakeSession:
    def __init__(self, jobs):
        self._jobs = jobs

    def active_jobs(self):
        return self._jobs


class FakeWindow:
    def __init__(self, answer=False):
        self.answer = answer
        self.dialog_calls = []

    def create_confirmation_dialog(self, title, message):
        self.dialog_calls.append((title, message))
        return self.answer


def test_close_is_immediate_when_no_background_work():
    window = FakeWindow()
    assert _confirm_close_if_busy(window, FakeSession([])) is True
    assert window.dialog_calls == []


def test_close_can_be_cancelled_while_world_work_is_running():
    window = FakeWindow(answer=False)
    session = FakeSession([{"world_id": "world_test"}])
    assert _confirm_close_if_busy(window, session) is False
    title, message = window.dialog_calls[0]
    assert title == "A world is being built"
    assert "don't close CartoVox" in message and "Do you really want to close?" in message


def test_desktop_debug_flag_is_explicit(monkeypatch):
    monkeypatch.delenv("CARTOVOX_DESKTOP_DEBUG", raising=False)
    assert _debug_enabled() is False
    monkeypatch.setenv("CARTOVOX_DESKTOP_DEBUG", "yes")
    assert _debug_enabled() is True


def test_desktop_runtime_smoke_duration_is_explicit_and_bounded(monkeypatch):
    monkeypatch.delenv("CARTOVOX_DESKTOP_SMOKE_SECONDS", raising=False)
    assert _smoke_test_seconds() is None

    monkeypatch.setenv("CARTOVOX_DESKTOP_SMOKE_SECONDS", "8")
    assert _smoke_test_seconds() == 8.0

    for invalid in ("invalid", "0.5", "121"):
        monkeypatch.setenv("CARTOVOX_DESKTOP_SMOKE_SECONDS", invalid)
        with pytest.raises(ValueError):
            _smoke_test_seconds()


def test_the_window_process_never_runs_a_simulation():
    from pathlib import Path

    source = (Path(__file__).resolve().parents[1] / "desktop" / "launcher.py"
              ).read_text(encoding="utf-8")
    assert "if is_worker_process():" in source
    assert "return run_server_worker()" in source
    assert "setswitchinterval" not in source
    lifecycle = (Path(__file__).resolve().parents[1] / "desktop" / "lifecycle.py"
                 ).read_text(encoding="utf-8")
    assert 'server_mode = "thread" if server_factory is not None else "process"' in lifecycle


class CocoaLikeWindow:
    """Threads the way pywebview's Cocoa backend does.

    The closing handler and evaluate_js callbacks run on one UI thread, and a
    dialog is drawn by that thread while the caller waits for it. Asking from
    the UI thread itself therefore never returns: the force quit a tester hit
    when closing the window during a world build.
    """

    def __init__(self, answers=(), saved=True, loaded=True):
        import queue
        import threading
        from types import SimpleNamespace
        self.answers = list(answers)
        self.saved = saved
        self.dialogs = []
        self.deadlocked = False
        self.destroyed = threading.Event()
        self.flushes = 0
        flag = threading.Event()
        if loaded:
            flag.set()
        self.events = SimpleNamespace(loaded=flag)
        self._tasks = queue.Queue()
        self.ui = threading.Thread(target=self._run, daemon=True)
        self.ui.start()

    def _run(self):
        while True:
            task = self._tasks.get()
            if task is None:
                return
            task()

    def on_ui(self, task, timeout=3.0):
        import threading
        done, box = threading.Event(), {}
        self._tasks.put(lambda: (box.setdefault('value', task()), done.set()))
        assert done.wait(timeout), 'the UI thread is stuck'
        return box['value']

    def close(self, handler, session):
        return self.on_ui(lambda: handler(self, session))

    def create_confirmation_dialog(self, title, message):
        import threading
        if threading.current_thread() is self.ui:
            self.deadlocked = True
            raise AssertionError('dialog requested on the UI thread')
        shown = threading.Event()
        self._tasks.put(shown.set)
        assert shown.wait(3.0), 'the UI thread never drew the dialog'
        self.dialogs.append((title, message))
        return self.answers.pop(0) if self.answers else False

    def evaluate_js(self, script, callback):
        import threading
        assert threading.current_thread() is not self.ui
        if 'CartoVoxClose.ask(' in script:
            self.dialogs.append(('Save before closing?', script))
            choice = self.answers.pop(0) if self.answers else False
            answer = choice if isinstance(choice, str) else ('discard' if choice else 'cancel')
        else:
            assert 'CartoVoxClose.check(' in script
            self.flushes += 1
            if self.saved is None:
                return
            answer = [] if self.saved else ['tabletop edits']
        self._tasks.put(lambda: callback(answer))

    def destroy(self):
        self.destroyed.set()


def _settle(window, timeout=3.0):
    import time
    deadline = time.monotonic() + timeout
    while getattr(window, '_atlas_close_pending', False) and time.monotonic() < deadline:
        time.sleep(0.01)
    assert not getattr(window, '_atlas_close_pending', False)


def test_closing_during_a_build_asks_first_and_never_freezes_the_window():
    from desktop.launcher import _close_with_saved_tracing
    window = CocoaLikeWindow(answers=[False])
    session = FakeSession([{"world_id": "w", "kind": "generation", "progress": 62.4,
                            "current_step": "Drawing the atlas"}])
    assert window.close(_close_with_saved_tracing, session) is False
    _settle(window)
    assert not window.deadlocked
    title, message = window.dialogs[0]
    assert title == 'A world is being built'
    assert message.startswith('A world is being built (62% · Drawing the atlas).')
    assert "don't close CartoVox" in message
    # Cancel keeps the window and the build; nothing was flushed or destroyed.
    assert not window.destroyed.is_set() and window.flushes == 0

    window.answers = [True]
    assert window.close(_close_with_saved_tracing, session) is False
    assert window.destroyed.wait(3.0)
    assert not window.deadlocked and window.flushes == 1
    # The close that destroy() triggers goes straight through.
    assert window.close(_close_with_saved_tracing, session) is True


def test_a_busy_worker_that_cannot_answer_is_treated_as_possibly_building():
    from desktop.launcher import _close_with_saved_tracing
    window = CocoaLikeWindow(answers=[False])
    assert window.close(_close_with_saved_tracing, FakeSession(None)) is False
    _settle(window)
    assert window.dialogs[0][0] == 'A world may still be building'
    assert not window.destroyed.is_set()


def test_native_close_waits_for_tracing_save_and_keeps_window_on_failure():
    from desktop.launcher import _close_with_saved_tracing
    session = FakeSession([])
    # Nothing running and everything saved: it simply closes, no questions.
    window = CocoaLikeWindow()
    assert window.close(_close_with_saved_tracing, session) is False
    assert window.destroyed.wait(3.0) and window.dialogs == []
    # The save failed: warn and keep the window.
    window = CocoaLikeWindow(saved=False, answers=[False])
    assert window.close(_close_with_saved_tracing, session) is False
    _settle(window)
    assert window.dialogs[0][0] == 'Save before closing?'
    assert not window.destroyed.is_set() and not window.deadlocked


def test_a_page_that_never_answers_the_save_can_stay_open_or_close_without_its_edits(monkeypatch):
    import desktop.launcher as launcher
    monkeypatch.setattr(launcher, 'CLOSE_SAVE_WAIT_SECONDS', 0.2)
    # The page stays hung throughout: no answer ever arrives.
    window = CocoaLikeWindow(saved=None, answers=[False, True])
    # Cancel keeps the window so the author can recover the work.
    assert window.close(launcher._close_with_saved_tracing, FakeSession([])) is False
    _settle(window)
    assert not window.destroyed.is_set() and not window.deadlocked
    title, message = window.dialogs[0]
    assert title == 'CartoVox could not check before closing'
    assert 'Cancel to stay open' in message and 'OK closes CartoVox anyway' in message
    assert not getattr(window, '_atlas_close_ready', False)
    # OK closes without the unconfirmed edits: a hung page never needs a force quit.
    assert window.close(launcher._close_with_saved_tracing, FakeSession([])) is False
    assert window.destroyed.wait(3.0)
    assert window.flushes == 2 and len(window.dialogs) == 2 and not window.deadlocked
    # The close that destroy() triggers goes straight through.
    assert window.close(launcher._close_with_saved_tracing, FakeSession([])) is True


class QtLikeWindow(CocoaLikeWindow):
    """evaluate_js the way pywebview's Qt backend has it: the caller is held
    until the page replies, and a page whose render process died never does."""

    def __init__(self, **kwargs):
        import threading
        super().__init__(saved=None, **kwargs)
        self.never = threading.Event()

    def evaluate_js(self, script, callback):
        self.flushes += 1
        self.never.wait()


def test_a_page_that_holds_the_save_question_forever_never_holds_the_close(monkeypatch):
    """A Linux tester's window went dark and its close button then did nothing:
    the close thread waited inside evaluate_js for a page that had died, and
    each later press was ignored as a close already under way."""
    import desktop.launcher as launcher
    monkeypatch.setattr(launcher, 'CLOSE_SAVE_WAIT_SECONDS', 0.2)
    window = QtLikeWindow(answers=[False, True])
    assert window.close(launcher._close_with_saved_tracing, FakeSession([])) is False
    _settle(window)
    assert window.dialogs[0][0] == 'CartoVox could not check before closing'
    assert not window.destroyed.is_set()
    # The next press is a fresh close, not one still waiting on the page.
    assert window.close(launcher._close_with_saved_tracing, FakeSession([])) is False
    assert window.destroyed.wait(3.0) and window.flushes == 2 and not window.deadlocked


def test_a_page_whose_render_process_died_is_not_asked_and_the_window_closes():
    from types import SimpleNamespace
    from desktop.launcher import _close_with_saved_tracing
    window = QtLikeWindow()
    window._cartovox_render_watch = SimpleNamespace(dead=True)
    assert window.close(_close_with_saved_tracing, FakeSession([])) is False
    assert window.destroyed.wait(3.0)
    assert window.flushes == 0 and window.dialogs == [] and not window.deadlocked


def test_a_dead_page_still_asks_the_server_about_a_running_build():
    from types import SimpleNamespace
    from desktop.launcher import _close_with_saved_tracing
    window = QtLikeWindow(answers=[False])
    window._cartovox_render_watch = SimpleNamespace(dead=True)
    session = FakeSession([{"world_id": "w", "kind": "generation"}])
    assert window.close(_close_with_saved_tracing, session) is False
    _settle(window)
    assert window.dialogs[0][0] == 'A world is being built'
    assert not window.destroyed.is_set() and window.flushes == 0


def test_the_close_asks_the_local_server_with_a_bounded_wait(monkeypatch):
    import io
    import json
    from desktop import lifecycle
    asked = []

    class Opener:
        def open(self, url, timeout=None):
            asked.append((url, timeout))
            return io.BytesIO(json.dumps({"active_jobs": [{"world_id": "w"}]}).encode())

    monkeypatch.setattr(lifecycle, "LOOPBACK_OPENER", Opener())
    jobs = lifecycle._default_active_work_probe("http://127.0.0.1:47138")
    assert jobs == [{"world_id": "w"}]
    assert asked == [("http://127.0.0.1:47138/api/app-state",
                      lifecycle.ACTIVE_WORK_PROBE_TIMEOUT_SECONDS)]
    assert 0 < lifecycle.ACTIVE_WORK_PROBE_TIMEOUT_SECONDS <= 5


def test_a_failed_save_closes_only_when_the_author_chooses_to_discard_it():
    from desktop.launcher import _close_with_saved_tracing
    session = FakeSession([])
    window = CocoaLikeWindow(saved=False, answers=[False, True])
    assert window.close(_close_with_saved_tracing, session) is False
    _settle(window)
    assert not window.destroyed.is_set() and not window.deadlocked
    assert window.close(_close_with_saved_tracing, session) is False
    assert window.destroyed.wait(3.0) and not window.deadlocked
    assert [title for title, _ in window.dialogs] == ['Save before closing?'] * 2


def test_an_exception_checking_close_still_asks_before_closing(monkeypatch):
    import desktop.launcher as launcher
    window = CocoaLikeWindow(answers=[False, True])
    def unavailable(*args):
        raise RuntimeError('save check unavailable')
    monkeypatch.setattr(launcher, '_editors', unavailable)
    assert window.close(launcher._close_with_saved_tracing, FakeSession([])) is False
    _settle(window)
    assert not window.destroyed.is_set() and not window.deadlocked
    assert window.dialogs[0][0] == 'CartoVox could not check before closing'
    assert not getattr(window, '_atlas_close_ready', False)
    assert window.close(launcher._close_with_saved_tracing, FakeSession([])) is False
    assert window.destroyed.wait(3.0) and not window.deadlocked
    assert 'OK closes CartoVox anyway' in window.dialogs[1][1]


def test_closing_only_the_tabletop_does_not_interrupt_a_world_build():
    from desktop.launcher import _close_with_saved_tracing
    window = CocoaLikeWindow()
    window._cartovox_tabletop = True
    assert window.close(_close_with_saved_tracing, FakeSession([{'kind': 'generation'}])) is False
    assert window.destroyed.wait(3.0)
    assert window.flushes == 1 and not window.dialogs and not window.deadlocked


def test_quitting_checks_separate_gm_forms_before_stopping_the_application(monkeypatch):
    import sys
    from types import SimpleNamespace
    from desktop.launcher import _close_with_saved_tracing
    main = CocoaLikeWindow(answers=[False])
    gm = CocoaLikeWindow(saved=False); gm._cartovox_tabletop = True
    player = CocoaLikeWindow(saved=False); player._cartovox_tabletop = True; player._cartovox_player = True
    monkeypatch.setitem(sys.modules, 'webview', SimpleNamespace(windows=[main, gm, player]))
    assert main.close(_close_with_saved_tracing, FakeSession([])) is False
    _settle(main)
    assert not main.destroyed.is_set() and not main.deadlocked
    assert gm.flushes == 1 and player.flushes == 0
    assert 'tabletop edits' in main.dialogs[0][1]
    gm.saved = True
    assert main.close(_close_with_saved_tracing, FakeSession([])) is False
    assert main.destroyed.wait(3.0)


def test_application_quit_closes_only_its_native_tabletop_displays(monkeypatch):
    import sys
    from types import SimpleNamespace
    from desktop.launcher import _close_tabletop_displays
    main = CocoaLikeWindow(); gm = CocoaLikeWindow(); gm._cartovox_tabletop = True
    monkeypatch.setitem(sys.modules, 'webview', SimpleNamespace(windows=[main, gm]))
    _close_tabletop_displays()
    assert gm.destroyed.is_set() and gm._atlas_close_ready
    assert not main.destroyed.is_set()


def test_the_title_screens_quit_takes_the_close_buttons_road_without_blocking():
    """Quit on the title screen asks about a running build as the close button
    does, from the close path's own thread, and answers the page at once."""
    import threading
    from pathlib import Path
    from desktop.api import DesktopApi
    from desktop.launcher import _close_with_saved_tracing
    window = CocoaLikeWindow(answers=[True])
    session = FakeSession([{"world_id": "w", "kind": "generation", "progress": 10.0,
                            "current_step": "Plates"}])
    api = DesktopApi(session)
    assert api.quit_app()["ok"] is False  # before the window exists
    api._close_window = lambda: _close_with_saved_tracing(window, session)
    answered = {}
    # pywebview runs bridge calls off the UI thread; the call must not wait
    # for the question it causes.
    bridge = threading.Thread(target=lambda: answered.setdefault("result", api.quit_app()))
    bridge.start()
    bridge.join(1.0)
    assert answered.get("result") == {"ok": True}
    assert window.destroyed.wait(3.0)
    assert window.dialogs[0][0] == 'A world is being built'
    assert not window.deadlocked
    launcher = (Path(__file__).resolve().parents[1] / "desktop" / "launcher.py").read_text(encoding="utf-8")
    assert "desktop_api._close_window = lambda: _close_with_saved_tracing(window, session)" in launcher


def test_an_unreachable_worker_is_reported_as_unknown_not_idle():
    from desktop.lifecycle import _default_active_work_probe
    import socket
    with socket.socket() as probe:
        probe.bind(('127.0.0.1', 0))
        port = probe.getsockname()[1]
    assert _default_active_work_probe(f'http://127.0.0.1:{port}') is None


# --- The startup problem page ---------------------------------------------

def test_the_startup_problem_page_offers_a_way_forward_and_escapes_the_message(tmp_path):
    from desktop.launcher import _error_html
    page = _error_html("port <8765> & friends", tmp_path / "logs" / "cartovox.log")
    assert "port &lt;8765&gt; &amp; friends" in page
    for action in ("try_again", "copy_details", "open_log_folder", "open_support"):
        assert f"data-action='{action}'" in page
    # Buttons wait for the bridge rather than failing silently before it exists.
    assert page.count(" disabled>") == 4 and "pywebviewready" in page
    assert "role='status'" in page
    no_log = _error_html("another copy is running", None)
    assert "open_log_folder" not in no_log


def test_each_startup_action_does_one_thing_and_says_so(tmp_path):
    from desktop.api import FEEDBACK_URL
    from desktop.launcher import _StartupProblemApi
    copied, opened, urls, closed = [], [], [], []
    log = tmp_path / "logs" / "cartovox.log"
    api = _StartupProblemApi(
        "The local application service failed to start: port in use", log,
        clipboard=copied.append, folder_opener=opened.append,
        url_opener=lambda url: urls.append(url) or True, close=lambda: closed.append(True))
    assert api.copy_details()["ok"] is True
    assert "port in use" in copied[0] and str(log) in copied[0]
    assert copied[0].startswith("CartoVox ")
    assert api.open_log_folder()["ok"] is True and opened == [log.parent]
    assert api.open_support()["ok"] is True and urls == [FEEDBACK_URL]
    assert api.relaunch is False
    assert api.try_again() == {"ok": True}
    assert api.relaunch is True and closed == [True]


def test_a_failed_copy_says_how_to_copy_by_hand():
    from desktop.launcher import _StartupProblemApi

    def no_clipboard(_text):
        raise OSError("No clipboard is available; the details are selected, "
                      "so copy them with Ctrl+C or Cmd+C.")

    api = _StartupProblemApi("boom", None, clipboard=no_clipboard, close=lambda: None)
    result = api.copy_details()
    assert result["ok"] is False and "Ctrl+C" in result["error"]
    assert api.open_log_folder()["ok"] is False


def test_try_again_relaunches_only_after_main_has_let_go(monkeypatch):
    import desktop.launcher as launcher
    order = []
    monkeypatch.setattr(launcher, "main", lambda: order.append("main") or launcher.RELAUNCH_EXIT_CODE)
    monkeypatch.setattr(launcher, "_relaunch", lambda: order.append("relaunch"))
    assert launcher.run() == 0
    assert order == ["main", "relaunch"]
    order.clear()
    monkeypatch.setattr(launcher, "main", lambda: order.append("main") or 1)
    assert launcher.run() == 1 and order == ["main"]


def test_the_relaunch_is_a_window_process_not_a_server_worker(monkeypatch):
    import desktop.launcher as launcher
    from desktop.lifecycle import WORKER_ENV
    started = []
    monkeypatch.setenv(WORKER_ENV, "1")
    monkeypatch.setattr(launcher.subprocess, "Popen",
                        lambda command, **kwargs: started.append((command, kwargs)))
    launcher._relaunch()
    command, kwargs = started[0]
    assert command == launcher._relaunch_command()
    assert WORKER_ENV not in kwargs["env"]


def test_linux_runs_the_window_scene_on_opengl_whatever_the_desktop_exports():
    """An Arch tester on an AMD GPU had QSG_RHI_BACKEND=vulkan reach the
    window: Qt WebEngine hands it OpenGL textures, so the window stayed
    black ("Backend texture is not a Vulkan texture")."""
    import desktop.launcher as launcher

    environ = {"QSG_RHI_BACKEND": "vulkan"}
    launcher._linux_qt_environment(environ, platform="linux")
    assert environ["QSG_RHI_BACKEND"] == "opengl"
    environ = {launcher.LINUX_RHI_ENV: "vulkan"}
    launcher._linux_qt_environment(environ, platform="linux")
    assert environ["QSG_RHI_BACKEND"] == "vulkan"
    environ = {}
    launcher._linux_qt_environment(environ, platform="darwin")
    assert environ == {}



def test_linux_never_lets_chromium_take_vulkan_and_keeps_other_switches(monkeypatch, tmp_path):
    """KDE Wayland on an NVIDIA GPU froze the whole app when a dropdown
    opened: Chromium had fallen back to Vulkan (no GBM) and deadlocked with
    Qt's Wayland thread. Vulkan stays off whatever else is set."""
    import desktop.launcher as launcher
    from desktop import startup_watch

    monkeypatch.setattr(launcher, "NVIDIA_DRIVER_FILE", tmp_path / "absent")
    key = startup_watch.QTWEBENGINE_FLAGS_ENV
    environ = {}
    notes = launcher._linux_qt_environment(environ, platform="linux")
    assert environ[key] == "--disable-features=Vulkan"
    assert any(key in note for note in notes)
    assert "QT_QPA_PLATFORM" not in environ

    environ = {key: "--ignore-gpu-blocklist --disable-features=Foo,Bar"}
    launcher._linux_qt_environment(environ, platform="linux")
    assert environ[key] == "--ignore-gpu-blocklist --disable-features=Foo,Bar,Vulkan"
    launcher._linux_qt_environment(environ, platform="linux")
    assert environ[key] == "--ignore-gpu-blocklist --disable-features=Foo,Bar,Vulkan"

    # Safe graphics adds its switches afterwards, beside ours.
    startup_watch.add_qtwebengine_flags(environ)
    assert environ[key].split()[:2] == ["--ignore-gpu-blocklist", "--disable-features=Foo,Bar,Vulkan"]
    assert "--disable-gpu" in environ[key].split()


def test_wayland_on_nvidia_runs_the_window_through_xwayland(monkeypatch, tmp_path):
    import desktop.launcher as launcher

    driver = tmp_path / "version"
    driver.write_text("NVRM version: 565\n")
    monkeypatch.setattr(launcher, "NVIDIA_DRIVER_FILE", driver)
    session = {"WAYLAND_DISPLAY": "wayland-0", "DISPLAY": ":0"}

    environ = dict(session)
    notes = launcher._linux_qt_environment(environ, platform="linux")
    assert environ["QT_QPA_PLATFORM"] == "xcb;wayland"
    assert any("XWayland" in note for note in notes)

    # The author's own choice wins.
    environ = dict(session, QT_QPA_PLATFORM="wayland")
    notes = launcher._linux_qt_environment(environ, platform="linux")
    assert environ["QT_QPA_PLATFORM"] == "wayland"
    assert any("kept" in note for note in notes)

    # No XWayland to fall back on, an X11 session, or another GPU driver.
    for environ in ({"WAYLAND_DISPLAY": "wayland-0"},
                    {"DISPLAY": ":0", "XDG_SESSION_TYPE": "x11"}):
        launcher._linux_qt_environment(environ, platform="linux")
        assert "QT_QPA_PLATFORM" not in environ
    monkeypatch.setattr(launcher, "NVIDIA_DRIVER_FILE", tmp_path / "absent")
    environ = dict(session)
    launcher._linux_qt_environment(environ, platform="linux")
    assert "QT_QPA_PLATFORM" not in environ

    environ = dict(session)
    assert launcher._linux_qt_environment(environ, platform="darwin") == []
    assert environ == session


def test_xwayland_on_nvidia_names_the_automatic_safe_graphics(monkeypatch, tmp_path):
    import desktop.launcher as launcher

    driver = tmp_path / "version"
    driver.write_text("NVRM version: 565\n")
    monkeypatch.setattr(launcher, "NVIDIA_DRIVER_FILE", driver)
    session = {"WAYLAND_DISPLAY": "wayland-0", "DISPLAY": ":0"}
    environ = dict(session)
    launcher._linux_qt_environment(environ, platform="linux")
    assert launcher._linux_automatic_graphics(environ, platform="linux") == "xwayland-nvidia"
    # XWayland chosen by the author counts the same; native Wayland keeps the GPU.
    assert launcher._linux_automatic_graphics(dict(session, QT_QPA_PLATFORM="xcb"),
                                              platform="linux") == "xwayland-nvidia"
    assert launcher._linux_automatic_graphics(dict(session, QT_QPA_PLATFORM="wayland"),
                                              platform="linux") == ""
    assert launcher._linux_automatic_graphics(environ, platform="darwin") == ""
    monkeypatch.setattr(launcher, "NVIDIA_DRIVER_FILE", tmp_path / "absent")
    assert launcher._linux_automatic_graphics(environ, platform="linux") == ""


@pytest.mark.parametrize("output, status, expected", [
    ("   boolean true\n", 0, "xdgdesktopportal"),
    ("   boolean false\n", 0, None),
    ("   boolean true\n", 1, None),
])
def test_linux_uses_the_portal_only_with_a_running_desktop_service(
        monkeypatch, output, status, expected):
    import subprocess
    import desktop.launcher as launcher

    address = "unix:path=/run/user/1000/bus"

    def probe(args, **kwargs):
        assert f"--bus={address}" in args
        assert args[-2:] == [
            "org.freedesktop.DBus.NameHasOwner", "string:org.freedesktop.portal.Desktop"]
        assert kwargs["timeout"] == 1
        return subprocess.CompletedProcess(args, status, stdout=output)

    monkeypatch.setattr(launcher.subprocess, "run", probe)
    environ = {"DBUS_SESSION_BUS_ADDRESS": address}
    notes = launcher._linux_qt_environment(environ, platform="linux")
    assert environ.get("QT_QPA_PLATFORMTHEME") == expected
    assert ("desktop file picker" if expected else "default file picker") in notes[-1]


@pytest.mark.parametrize("theme", ["gtk3", ""])
def test_linux_keeps_an_explicit_qt_platform_theme(monkeypatch, theme):
    import desktop.launcher as launcher

    def unexpected_probe(*args, **kwargs):
        pytest.fail("A configured theme does not need a portal probe")

    monkeypatch.setattr(launcher.subprocess, "run", unexpected_probe)
    environ = {"QT_QPA_PLATFORMTHEME": theme, "DBUS_SESSION_BUS_ADDRESS": "unix:path=/unused"}
    notes = launcher._linux_qt_environment(environ, platform="linux")
    assert environ["QT_QPA_PLATFORMTHEME"] == theme
    assert "kept" in notes[-1]


def test_linux_uses_the_default_picker_if_the_bus_probe_times_out(monkeypatch):
    import subprocess
    import desktop.launcher as launcher

    def time_out(args, **kwargs):
        raise subprocess.TimeoutExpired(args, kwargs["timeout"])

    monkeypatch.setattr(launcher.subprocess, "run", time_out)
    environ = {"DBUS_SESSION_BUS_ADDRESS": "unix:path=/unresponsive"}
    notes = launcher._linux_qt_environment(environ, platform="linux")
    assert "QT_QPA_PLATFORMTHEME" not in environ
    assert "default file picker" in notes[-1]


def test_linux_replaces_a_desktop_theme_the_build_does_not_ship(monkeypatch):
    """KDE often exports QT_QPA_PLATFORMTHEME=kde; the bundled Qt has no kde
    theme, so keeping it left the bare picker with no path field."""
    import subprocess
    import desktop.launcher as launcher

    monkeypatch.setattr(launcher.subprocess, "run", lambda args, **kwargs:
                        subprocess.CompletedProcess(args, 0, stdout="   boolean true\n"))
    environ = {"QT_QPA_PLATFORMTHEME": "kde", "DBUS_SESSION_BUS_ADDRESS": "unix:path=/run/user/1000/bus"}
    notes = launcher._linux_qt_environment(environ, platform="linux")
    assert environ["QT_QPA_PLATFORMTHEME"] == "xdgdesktopportal"
    assert "not bundled" in notes[-1]


class SplashWindow:
    def __init__(self):
        self.loaded = []

    def load_url(self, url):
        self.loaded.append(("url", url))

    def load_html(self, page):
        self.loaded.append(("html", page))


class SplashSession:
    def __init__(self, tmp_path, failures=0):
        self.failures = failures
        self.window_url = "http://127.0.0.1:47138/?cvx-launch=key"
        self.log_path = tmp_path / "logs" / "cartovox.log"

    def start(self):
        if self.failures:
            self.failures -= 1
            raise RuntimeError("port in use")
        return self


def test_the_window_opens_at_once_and_the_app_follows_the_splash(tmp_path):
    """The window used to wait for the server worker, so a launch began
    with a second or more of nothing on screen."""
    from desktop.launcher import WindowApi, _splash_html, _start_behind_splash

    page = _splash_html()
    assert "CartoVox" in page and "role='progressbar'" in page
    assert "prefers-reduced-motion" in page

    window, session = SplashWindow(), SplashSession(tmp_path)
    api = WindowApi(session)
    assert _start_behind_splash(window, session, api) is True
    assert window.loaded == [("url", session.window_url)]
    assert api.startup_problem("try_again")["ok"] is False


def test_a_failed_start_shows_its_problem_in_the_same_window_and_tries_again_there(tmp_path):
    import time as clock
    from desktop.launcher import WindowApi, _start_behind_splash

    window, session = SplashWindow(), SplashSession(tmp_path, failures=1)
    api = WindowApi(session)
    assert _start_behind_splash(window, session, api) is False
    kind, page = window.loaded[-1]
    assert kind == "html" and "port in use" in page and "startup_problem" in page
    # Only the page's four actions are reachable, and only while it shows.
    assert api.startup_problem("change_data_folder")["ok"] is False
    assert api.startup_problem("try_again") == {"ok": True}
    deadline = clock.monotonic() + 5
    while ("url", session.window_url) not in window.loaded and clock.monotonic() < deadline:
        clock.sleep(0.01)
    assert window.loaded[-2][0] == "html" and window.loaded[-1] == ("url", session.window_url)
    assert api._startup_problem is None


def test_the_launch_trail_follows_the_splash_to_the_app(tmp_path, monkeypatch):
    """The trail's steps say how far a launch got (desktop/startup_watch.py)."""
    from desktop.launcher import WindowApi, _note_page_loaded, _start_behind_splash
    from desktop.startup_watch import StartupTrail

    monkeypatch.setattr("sys.platform", "darwin")
    trail = StartupTrail(tmp_path / "logs")
    trail.begin()
    trail.reach("gui")
    window, session = SplashWindow(), SplashSession(tmp_path)
    watching = {}
    _note_page_loaded(window, trail, watching)   # the splash
    assert trail.outcome == "opening" and watching == {"started": True}
    api = WindowApi(session)
    assert _start_behind_splash(window, session, api, trail) is True
    assert trail.last_step == "service"
    _note_page_loaded(window, trail, watching)   # the app
    assert trail.outcome == "opened" and trail.finished.is_set()


def test_each_page_load_reaches_the_render_watch_and_the_first_attaches_it(tmp_path):
    from desktop.launcher import _note_page_loaded

    class Watch:
        dead = True
        attached = 0

        def attach(self, window):
            self.attached += 1

        def page_loaded(self):
            self.dead = False

    window = SplashWindow()
    window._cartovox_render_watch = watch = Watch()
    watching = {}
    _note_page_loaded(window, None, watching)
    assert watch.attached == 1 and watch.dead is False
    watch.dead = True
    _note_page_loaded(window, None, watching)   # the page reopened after a stop
    assert watch.attached == 1 and watch.dead is False


def test_on_windows_only_the_apps_address_counts_as_opened(tmp_path, monkeypatch):
    from desktop.launcher import _note_page_loaded
    from desktop.startup_watch import StartupTrail

    class Window(SplashWindow):
        address = None

        def get_current_url(self):
            return self.address

    monkeypatch.setattr("sys.platform", "win32")
    trail = StartupTrail(tmp_path / "logs")
    trail.begin()
    trail.reach("service")
    window = Window()
    _note_page_loaded(window, trail, {"started": True})   # a late splash load
    assert trail.outcome == "opening"
    window.address = "http://127.0.0.1:47138/?cvx-launch=key"
    _note_page_loaded(window, trail, {"started": True})
    assert trail.outcome == "opened"


def test_a_service_that_did_not_start_is_noted_in_the_trail(tmp_path):
    from desktop.launcher import WindowApi, _start_behind_splash
    from desktop.startup_watch import StartupTrail

    trail = StartupTrail(tmp_path / "logs")
    trail.begin()
    window, session = SplashWindow(), SplashSession(tmp_path, failures=1)
    api = WindowApi(session)
    assert _start_behind_splash(window, session, api, trail) is False
    assert trail.last_step == "launched"
    assert "port in use" in StartupTrail(tmp_path / "logs").describe_previous()


def test_splash_handoff_waits_for_the_licensed_live_session(tmp_path, monkeypatch):
    from desktop.launcher import WindowApi, _start_behind_splash

    window, session = SplashWindow(), SplashSession(tmp_path)
    api = WindowApi(session)
    session.running = True
    monkeypatch.setattr(api, "_licence_is_due", lambda: False)
    assert api.splash_destination() is None
    scripts = []
    window.evaluate_js = lambda script: scripts.append(script) or True
    assert _start_behind_splash(window, session, api)
    assert "cartovoxResumeSplash" in scripts[0]
    assert window.loaded == []
    assert api.splash_destination() == session.window_url
    monkeypatch.setattr(api, "_licence_is_due", lambda: True)
    assert api.splash_destination() is None
    session.running = False
    monkeypatch.setattr(api, "_licence_is_due", lambda: False)
    assert api.splash_destination() is None


def test_restored_splash_reconnects_without_leaving_a_back_entry(playwright_browser):
    from desktop.launcher import _splash_html

    page = playwright_browser.new_page()
    host = "http://cartovox.test"
    target = host + "/world"
    ready = False
    manual_calls = []
    try:
        page.route(host + "/**", lambda route: route.fulfill(
            content_type="text/html", body=_splash_html() if route.request.url.endswith("/splash")
            else "<title>CartoVox world</title>"))
        page.expose_function("splashDestination", lambda: target if ready else None)
        page.expose_function("manualStart", lambda: manual_calls.append(True) or {"ok": False, "error": "Service unavailable"})
        page.add_init_script("window.pywebview = {api: {splash_destination: () => window.splashDestination(),"
                             " start_app: () => window.manualStart()}}")
        page.clock.install()
        page.goto(host + "/previous")
        page.goto(host + "/splash")
        page.clock.fast_forward(16000)
        page.get_by_role("button").click()
        page.get_by_text("Service unavailable").wait_for()
        ready = True
        page.clock.fast_forward(5000)
        page.wait_for_url(target)
        page.go_back()
        assert page.url == host + "/previous"
        # A newly restored copy of the bootstrap document can also rejoin.
        page.goto(host + "/splash", wait_until="commit")
        page.wait_for_url(target)
        assert manual_calls == [True]
    finally:
        page.close()


def test_windows_close_questions_open_on_top_of_cartovox(monkeypatch):
    # pywebview's Windows question has no owner and, raised from the close
    # thread, opened behind CartoVox: the author saw nothing, every later
    # close was ignored as already under way, and only Task Manager closed
    # the app. Windows asks with a topmost box that brings itself forward.
    import ctypes
    import sys
    from desktop import launcher

    asked = []

    class MessageBox:
        argtypes = restype = None

        def __call__(self, owner, message, title, flags):
            asked.append((owner, message, title, flags))
            return 1

    class User32:
        MessageBoxW = MessageBox()

    class Window:
        def create_confirmation_dialog(self, title, message):
            raise AssertionError('Windows must not ask through the window')

    monkeypatch.setattr(sys, 'platform', 'win32')
    monkeypatch.setattr(ctypes, 'WinDLL', lambda name, **_kw: User32(), raising=False)
    assert launcher._confirm_close(Window(), 'Title', 'Message') is True
    owner, message, title, flags = asked[0]
    assert (owner, message, title) == (None, 'Message', 'Title')
    assert flags & 0x00040000 and flags & 0x00010000 and flags & 0x1  # topmost, forward, OK/Cancel


def test_close_questions_elsewhere_still_ask_through_the_window(monkeypatch):
    import sys
    from desktop import launcher

    class Window:
        def create_confirmation_dialog(self, title, message):
            return title == 'Title'

    monkeypatch.setattr(sys, 'platform', 'darwin')
    assert launcher._confirm_close(Window(), 'Title', 'Message') is True


def test_save_and_close_rechecks_dirty_state_on_all_desktops(monkeypatch):
    import sys
    from desktop import launcher
    for platform in ('darwin', 'win32', 'linux'):
        monkeypatch.setattr(sys, 'platform', platform)
        class Editor(CocoaLikeWindow):
            def evaluate_js(self, script, callback):
                if 'check(true)' in script:
                    self.saved = True
                super().evaluate_js(script, callback)

        editor = Editor(saved=False, answers=['waiting', 'save'])
        assert not editor.close(launcher._close_with_saved_tracing, FakeSession([]))
        assert editor.destroyed.wait(3.0)
        assert editor.flushes == 2 and not editor.deadlocked

        editor = CocoaLikeWindow(saved=False, answers=['save', 'cancel'])
        assert not editor.close(launcher._close_with_saved_tracing, FakeSession([]))
        _settle(editor)
        assert editor.flushes == 2 and not editor.destroyed.is_set()


def test_close_recovery_needs_no_live_page_to_speak_the_selected_language():
    from desktop.launcher import _close_recovery_words
    session = FakeSession([])
    english = _close_recovery_words(session)
    for lang in ('de', 'fr', 'es', 'pt', 'pl'):
        session.interface_language = lang
        title, message = _close_recovery_words(session)
        assert title != english[0] and message != english[1]
    session.interface_language = '../other'
    assert _close_recovery_words(session) == english
