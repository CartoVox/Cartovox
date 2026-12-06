"""Local system facts and recommendations. Probes run off the launch path."""

from __future__ import annotations

import ctypes
import os
import plistlib
import re
import sys
import threading
from pathlib import Path

GPU_VENDORS = {"0x1002": "AMD", "0x10de": "NVIDIA", "0x8086": "Intel",
               "0x106b": "Apple", "0x1010": "Imagination"}
SOFTWARE = ("swiftshader", "llvmpipe", "softpipe", "software")


def _read(path: Path, limit: int = 512) -> str:
    try:
        with path.open(encoding="utf-8", errors="replace") as file:
            return file.read(limit).strip()
    except OSError:
        return ""


def _linux_gpus(root: Path = Path("/sys/class/drm")) -> list[dict]:
    rows = []
    for card in sorted(root.glob("card[0-9]*")):
        if not re.fullmatch(r"card\d+", card.name):
            continue
        vendor = _read(card / "device" / "vendor", 16).lower()
        device = _read(card / "device" / "device", 16).lower()
        if re.fullmatch(r"0x[0-9a-f]{4}", vendor) and re.fullmatch(r"0x[0-9a-f]{4}", device):
            rows.append({"vendor": GPU_VENDORS.get(vendor, vendor), "device": device})
    return rows


def _nvidia_version() -> str:
    version = _read(Path("/sys/module/nvidia/version"), 64)
    if re.fullmatch(r"\d+(?:\.\d+)+", version):
        return version
    match = re.search(r"Kernel Module\s+(\d+(?:\.\d+)+)", _read(Path("/proc/driver/nvidia/version")))
    return match.group(1) if match else ""


def _windows_gpus() -> tuple[list[dict], str]:
    import winreg

    key_path = r"SYSTEM\CurrentControlSet\Control\Class\{4d36e968-e325-11ce-bfc1-08002be10318}"
    rows, driver = [], ""
    with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, key_path) as group:
        for index in range(32):
            try:
                name = winreg.EnumKey(group, index)
            except OSError:
                break
            if not name.isdecimal():
                continue
            try:
                with winreg.OpenKey(group, name) as device:
                    name = str(winreg.QueryValueEx(device, "DriverDesc")[0])[:120]
                    vendor = next((key for key in GPU_VENDORS.values() if key.casefold() in name.casefold()), "")
                    rows.append({"vendor": vendor, "device": name})
                    if vendor == "NVIDIA" and not driver:
                        driver = str(winreg.QueryValueEx(device, "DriverVersion")[0])[:32]
            except OSError:
                continue
    return rows, driver


def _windows_setup() -> bool:
    import winreg

    folder = Path(sys.executable).resolve().parent
    for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        try:
            with winreg.OpenKey(hive, r"Software\CartoVox", 0,
                                winreg.KEY_READ | winreg.KEY_WOW64_32KEY) as key:
                installed = winreg.QueryValueEx(key, "InstallDirectory")[0]
                if installed and Path(str(installed)).resolve() == folder:
                    return True
        except (OSError, ValueError, RuntimeError):
            continue
    return False


def _mac_number(key: bytes) -> int:
    value = ctypes.c_uint64()
    size = ctypes.c_size_t(ctypes.sizeof(value))
    kernel = ctypes.CDLL(None)
    ok = kernel.sysctlbyname(key, ctypes.byref(value), ctypes.byref(size), None, 0)
    return int(value.value) if ok == 0 else 0


def _memory_bytes(system: str) -> int:
    if system == "macos":
        return _mac_number(b"hw.memsize")
    if system == "windows":
        total = ctypes.c_uint64()
        ok = ctypes.windll.kernel32.GetPhysicallyInstalledSystemMemory(ctypes.byref(total))
        return int(total.value) * 1024 if ok else 0
    return os.sysconf("SC_PHYS_PAGES") * os.sysconf("SC_PAGE_SIZE")


def _detect(report: dict) -> None:
    env = os.environ
    platform = sys.platform
    system = ("windows" if platform == "win32" else "macos" if platform == "darwin"
              else "linux" if platform.startswith("linux") else "")
    report.update(platform=system, processors=os.cpu_count(),
                  install="source" if not getattr(sys, "frozen", False) else "portable")
    if system == "linux":
        session = env.get("XDG_SESSION_TYPE", "").casefold()
        if session not in ("x11", "wayland") and env.get("WAYLAND_DISPLAY"):
            session = "wayland"
        if session not in ("x11", "wayland") and env.get("DISPLAY"):
            session = "x11"
        report["session"] = session if session in ("wayland", "x11") else ""
        desktop = env.get("XDG_CURRENT_DESKTOP", "").casefold().split(":")
        report["desktop"] = next((label for key, label in (
            ("kde", "KDE Plasma"), ("gnome", "GNOME"), ("sway", "Sway"),
            ("hyprland", "Hyprland"), ("xfce", "Xfce"), ("cinnamon", "Cinnamon"),
        ) if key in desktop), "")
        if report["session"] == "wayland":
            report["compositor"] = {"KDE Plasma": "KWin", "GNOME": "Mutter",
                                    "Sway": "Sway", "Hyprland": "Hyprland"}.get(report["desktop"], "")
        if report["install"] != "source":
            if env.get("APPIMAGE"):
                report["install"] = "appimage"
            elif Path(sys.executable).is_relative_to("/opt/cartovox"):
                report["install"] = "deb"
        report.update(version=os.uname().release, gpus=_linux_gpus(), nvidia_driver=_nvidia_version())
    elif system == "macos":
        if report["install"] != "source":
            report["install"] = "dmg"
        with Path("/System/Library/CoreServices/SystemVersion.plist").open("rb") as source:
            report["version"] = str(plistlib.load(source).get("ProductVersion") or "")
        if os.uname().machine == "arm64" or _mac_number(b"hw.optional.arm64"):
            report["gpus"] = [{"vendor": "Apple", "device": ""}]
    elif system == "windows":
        version = sys.getwindowsversion()
        report["version"] = f"{version.major}.{version.minor}.{version.build}"
        if report["install"] != "source" and _windows_setup():
            report["install"] = "setup"
        report["gpus"], report["nvidia_driver"] = _windows_gpus()


def detect() -> dict:
    report = {"platform": "", "version": "", "session": "", "desktop": "", "compositor": "", "gpus": [],
              "nvidia_driver": "", "processors": None, "memory_gb": None, "install": ""}
    try:
        _detect(report)
    except Exception:
        pass
    try:
        memory = _memory_bytes(report["platform"])
        if memory > 0:
            report["memory_gb"] = round(memory / (1024 ** 3), 1)
    except Exception:
        pass
    return report


class Cache:
    """Publish one snapshot when the worker completes. Reads never join it."""

    def __init__(self, probe=detect):
        self._result = None

        def collect():
            try:
                self._result = probe()
            except Exception:
                self._result = {}

        threading.Thread(target=collect, name="cartovox-system-profile", daemon=True).start()

    def snapshot(self):
        return None if self._result is None else dict(self._result)


def _linux_nvidia(profile):
    return profile.get("platform") == "linux" and profile.get("session") == "wayland" and (
        bool(profile.get("nvidia_driver")) or any(row.get("vendor") == "NVIDIA" for row in profile.get("gpus", ())))


def _software_webgl(profile):
    renderer = (profile.get("webgl") or {}).get("renderer", "").casefold()
    return any(word in renderer for word in SOFTWARE)


# Source identifies the board report or resource setting motivating a rule.
RULES = (
    ("x1-x3-nvidia-wayland", _linux_nvidia, lambda _p: {"safe_graphics": True}),
    ("x4-low-memory", lambda p: 0 < (p.get("memory_gb") or 0) <= 8,
     lambda p: {**({"memory_allowance_gb": 4} if p["memory_gb"] >= 4 else {}),
                "undoDepth": "light"}),
    ("m2-quiet-builds", lambda p: 0 < (p.get("processors") or 0) <= 4,
     lambda p: {"build_cores": max(1, p["processors"] // 2), "build_priority": "background",
                "writingSave": "pause"}),
    ("x3-software-webgl", _software_webgl, lambda _p: {"mapDetail": "original"}),
)


def recommendations(profile: dict) -> list[dict]:
    return [{"setting": setting, "value": value, "rule": source}
            for source, applies, values in RULES if applies(profile)
            for setting, value in values(profile).items()]
