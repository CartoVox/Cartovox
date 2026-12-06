"""Installation facts and recommendations from the desktop bridge."""

import threading
from pathlib import Path
from types import SimpleNamespace

import pytest

from desktop import system_profile
from desktop.api import DesktopApi
from tests.test_desktop_api import make_session


@pytest.mark.parametrize(("profile", "rule", "settings"), [
    ({"platform": "linux", "session": "wayland", "gpus": [{"vendor": "NVIDIA"}]},
     "x1-x3-nvidia-wayland", {"safe_graphics": True}),
    ({"memory_gb": 8}, "x4-low-memory", {"memory_allowance_gb": 4, "undoDepth": "light"}),
    ({"memory_gb": 3}, "x4-low-memory", {"undoDepth": "light"}),
    ({"processors": 4}, "m2-quiet-builds", {"build_cores": 2, "build_priority": "background",
                                         "writingSave": "pause"}),
    ({"processors": 1}, "m2-quiet-builds", {"build_cores": 1, "build_priority": "background",
                                         "writingSave": "pause"}),
    ({"webgl": {"renderer": "ANGLE (Google, SwiftShader Device)"}},
     "x3-software-webgl", {"mapDetail": "original"}),
])
def test_rules_make_specific_recommendations(profile, rule, settings):
    assert system_profile.recommendations(profile) == [
        {"setting": setting, "value": value, "rule": rule}
        for setting, value in settings.items()
    ]


def test_a_large_hardware_rendered_machine_needs_no_change():
    assert system_profile.recommendations({
        "platform": "linux", "session": "x11", "gpus": [{"vendor": "NVIDIA"}],
        "memory_gb": 16, "processors": 12, "webgl": {"renderer": "ANGLE (NVIDIA RTX 4060 Ti)"},
    }) == []
    assert system_profile.recommendations({}) == []


def test_linux_reports_pci_cards_without_connector_entries(tmp_path):
    for name, vendor, pci_id in (
        ("card1", "0x10de", "0x2803"), ("card0", "0x1002", "0x164e"),
        ("card1-DP-1", "0x10de", "0x2803"), ("card2", "broken", ""),
    ):
        device = tmp_path / name / "device"
        device.mkdir(parents=True)
        (device / "vendor").write_text(vendor + "\n")
        (device / "device").write_text(pci_id + "\n")
    assert system_profile._linux_gpus(tmp_path) == [
        {"vendor": "AMD", "device": "0x164e"}, {"vendor": "NVIDIA", "device": "0x2803"},
    ]


@pytest.mark.parametrize(("appimage", "executable", "install"), [
    ("/mounted/cartovox.AppImage", "/tmp/.mount/usr/lib/cartovox/CartoVox", "appimage"),
    ("", "/opt/cartovox/CartoVox", "deb"),
    ("", "/home/user/cartovox/CartoVox", "portable"),
])
def test_linux_install_kind_and_compositor(monkeypatch, appimage, executable, install):
    monkeypatch.setattr(system_profile, "sys", SimpleNamespace(platform="linux", frozen=True, executable=executable))
    monkeypatch.setenv("APPIMAGE", appimage)
    monkeypatch.setenv("XDG_SESSION_TYPE", "wayland")
    monkeypatch.setenv("XDG_CURRENT_DESKTOP", "KDE")
    monkeypatch.setattr(system_profile, "_linux_gpus", lambda: [{"vendor": "NVIDIA", "device": "0x2803"}])
    monkeypatch.setattr(system_profile, "_nvidia_version", lambda: "580.2")
    report = system_profile.detect()
    assert (report["desktop"], report["compositor"], report["session"]) == ("KDE Plasma", "KWin", "wayland")
    assert report["install"] == install
    assert report["nvidia_driver"] == "580.2"
    assert executable not in str(report) and (not appimage or appimage not in str(report))


def test_profile_probes_once_without_waiting_for_the_worker(monkeypatch):
    real_thread = threading.Thread
    release, started = threading.Event(), threading.Event()
    workers, calls = [], []

    def make_worker(**kwargs):
        worker = real_thread(**kwargs)
        workers.append(worker)
        return worker

    def probe():
        calls.append(True)
        started.set()
        assert release.wait(3)
        return {"platform": "linux"}

    monkeypatch.setattr(system_profile.threading, "Thread", make_worker)
    cache = system_profile.Cache(probe)
    try:
        assert started.wait(3)
        assert workers[0].daemon and cache.snapshot() is None
    finally:
        release.set()
        workers[0].join(3)
    assert cache.snapshot() == cache.snapshot() == {"platform": "linux"}
    assert calls == [True]


def test_bridge_returns_pending_then_includes_first_renderer(tmp_path):
    api = DesktopApi(make_session(tmp_path))
    api._system_profile = SimpleNamespace(snapshot=lambda: None)
    assert api.system_profile() == {"ok": True, "pending": True}
    api._system_profile.snapshot = lambda: {
        "platform": "linux", "session": "wayland", "desktop": "KDE Plasma", "compositor": "KWin",
        "gpus": [{"vendor": "NVIDIA", "device": str(Path.home() / "driver")}],
        "memory_gb": 16, "processors": 8,
    }
    assert api.system_profile()["recommendations"] == [
        {"setting": "safe_graphics", "value": True, "rule": "x1-x3-nvidia-wayland"},
    ]
    api.record_webgl("opened", "ring", {"renderer": "llvmpipe"})
    api.record_webgl("opened", "region", {"renderer": "Other GPU"})
    answer = api.system_profile()
    assert answer["ok"] and answer["profile"]["webgl"]["renderer"] == "llvmpipe"
    assert answer["profile"]["gpus"] == [{"vendor": "NVIDIA", "device": "<HOME>/driver"}]
    assert answer["recommendations"][-1] == {
        "setting": "mapDetail", "value": "original", "rule": "x3-software-webgl",
    }
