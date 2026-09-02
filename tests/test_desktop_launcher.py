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
    monkeypatch.delenv("ATLAS_STUDIO_DESKTOP_DEBUG", raising=False)
    assert _debug_enabled() is False
    monkeypatch.setenv("ATLAS_STUDIO_DESKTOP_DEBUG", "yes")
    assert _debug_enabled() is True


def test_desktop_runtime_smoke_duration_is_explicit_and_bounded(monkeypatch):
    monkeypatch.delenv("ATLAS_STUDIO_DESKTOP_SMOKE_SECONDS", raising=False)
    assert _smoke_test_seconds() is None

    monkeypatch.setenv("ATLAS_STUDIO_DESKTOP_SMOKE_SECONDS", "8")
    assert _smoke_test_seconds() == 8.0

    for invalid in ("invalid", "0.5", "121"):
        monkeypatch.setenv("ATLAS_STUDIO_DESKTOP_SMOKE_SECONDS", invalid)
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
