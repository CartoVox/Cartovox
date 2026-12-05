"""Windowless CartoVox workers ask Windows not to throttle them."""
import ctypes
from types import SimpleNamespace

from world import power_throttling


def _fresh(monkeypatch, platform):
    monkeypatch.setattr(power_throttling, "_applied", None)
    monkeypatch.setattr(power_throttling, "sys", SimpleNamespace(platform=platform))


def test_other_platforms_are_left_alone(monkeypatch):
    _fresh(monkeypatch, "darwin")
    monkeypatch.setattr(ctypes, "WinDLL", lambda *a, **k: 1 / 0, raising=False)
    assert power_throttling.keep_full_speed() is False


def test_windows_opts_out_of_execution_speed_throttling_once(monkeypatch):
    _fresh(monkeypatch, "win32")
    monkeypatch.delenv(power_throttling.ENV, raising=False)
    calls = []

    def set_process_information(process, kind, state_pointer, size):
        state = ctypes.cast(state_pointer, ctypes.POINTER(power_throttling._PowerThrottlingState)).contents
        calls.append((process, kind, state.Version, state.ControlMask, state.StateMask, size))
        return 1

    kernel = SimpleNamespace(GetCurrentProcess=lambda: 99,
                             SetProcessInformation=set_process_information)
    monkeypatch.setattr(ctypes, "WinDLL", lambda name, **k: kernel, raising=False)
    assert power_throttling.keep_full_speed() is True
    assert power_throttling.keep_full_speed() is True
    # ProcessPowerThrottling, version 1, EXECUTION_SPEED controlled and off.
    assert calls == [(99, 4, 1, 1, 0, ctypes.sizeof(power_throttling._PowerThrottlingState))]


def test_measurement_switch_and_failures_change_nothing(monkeypatch):
    _fresh(monkeypatch, "win32")
    monkeypatch.setenv(power_throttling.ENV, "allow")
    monkeypatch.setattr(ctypes, "WinDLL", lambda *a, **k: 1 / 0, raising=False)
    assert power_throttling.keep_full_speed() is False

    _fresh(monkeypatch, "win32")
    monkeypatch.delenv(power_throttling.ENV)

    def missing(*a, **k):
        raise OSError("no kernel32")

    monkeypatch.setattr(ctypes, "WinDLL", missing, raising=False)
    assert power_throttling.keep_full_speed() is False
