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
    assert "still running" in window.dialog_calls[0][1]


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


def test_native_close_waits_for_tracing_save_and_keeps_window_on_failure():
    import threading
    from types import SimpleNamespace
    from desktop.launcher import _close_with_saved_tracing

    class TraceWindow(FakeWindow):
        def __init__(self):
            super().__init__()
            loaded = threading.Event(); loaded.set()
            self.events = SimpleNamespace(loaded=loaded)
            self.called = threading.Event()
            self.destroyed = False

        def evaluate_js(self, script, callback):
            assert 'tracingDraftsDomain.flush()' in script
            assert 'renderStudioDomain.flush()' in script
            self.callback = callback
            self.called.set()

        def destroy(self):
            self.destroyed = True

    window = TraceWindow()
    session = FakeSession([])
    assert _close_with_saved_tracing(window, session) is False
    assert window.called.wait(2)
    assert not window.destroyed
    assert _close_with_saved_tracing(window, session) is False
    window.callback(False)
    assert not window.destroyed and not window._atlas_close_pending
    window.called.clear()
    assert _close_with_saved_tracing(window, session) is False
    assert window.called.wait(2)
    window.callback(True)
    assert window.destroyed
    assert _close_with_saved_tracing(window, session) is True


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
