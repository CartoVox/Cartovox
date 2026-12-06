"""How much of this computer CartoVox may use: memory, cores and priority.

A machine setting, not a world's: it lives in the data folder beside the
library (``performance.json``) and is chosen in Settings, Creation defaults.
Left on Automatic, the atlas draws one plate at a time and sizes each against
the memory free when it starts (``plate_memory.memory_budget_bytes``), as it
always has. Given an allowance, every plate is planned against that allowance
instead -- so its size no longer depends on what else happened to be open --
and plates are drawn side by side as long as their estimated peaks fit in it
together (``world.override._render_plates``).

``CARTOVOX_MEMORY_ALLOWANCE_GB`` overrides the file, for tests and the
command line.

Cores (``build_cores``): the most processor cores a build's worker pools are
sized against -- climate seasons, the transport kernel's threads, candidate
search, continent tiles, atlas plates, artwork. Automatic is every core.
A thread or worker count never changes a number a build writes (each pool
documents why), so a world is the same at one core or eighteen; only the
time differs. ``CARTOVOX_BUILD_CORES`` overrides the file.

Priority (``build_priority``): ``background`` runs the local server, where
builds run, below your other programs, so a long build gives way to them.
It is applied when the server starts: an operating system lets a program
lower its own priority but not raise it back, so a change is in effect from
the next launch.
"""
from __future__ import annotations

import json
import os
import threading

from .ui_text import Text

FILENAME = "performance.json"
ENV = "CARTOVOX_MEMORY_ALLOWANCE_GB"
CORES_ENV = "CARTOVOX_BUILD_CORES"
PRIORITIES = ("normal", "background")
#: How far ``background`` lowers the server on macOS and Linux (nice).
BACKGROUND_NICE = 10
#: The smallest allowance worth offering: one region plate at its usual size.
MIN_GB = 4
#: At most this many plates at once, whatever the memory: past it the plates
#: fight over the processor rather than the memory.
MAX_PLATE_WORKERS = 6
GB = 1_000_000_000


def _path():
    from .paths import data_root
    return data_root() / FILENAME


def _clean(value):
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or value < MIN_GB or value > 4096:
        raise ValueError(f"Choose Automatic or a whole number of GB from {MIN_GB}")
    return value


def _clean_cores(value):
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise ValueError("Choose Automatic or a whole number of cores from 1")
    return min(value, os.cpu_count() or 1)


def _clean_priority(value):
    if value is None:
        return "normal"
    if value not in PRIORITIES:
        raise ValueError("Choose Normal or Background priority")
    return value


def read() -> dict:
    """The saved setting: ``{"memory_allowance_gb": None | int,
    "build_cores": None | int, "build_priority": "normal" | "background"}``."""
    path = _path()
    try:
        raw = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
    except (OSError, ValueError):
        raw = {}
    if not isinstance(raw, dict):
        raw = {}
    result = {}
    for key, clean, fallback in (("memory_allowance_gb", _clean, None),
                                 ("build_cores", _clean_cores, None),
                                 ("build_priority", _clean_priority, "normal")):
        try:
            result[key] = clean(raw.get(key))
        except (ValueError, TypeError):
            result[key] = fallback
    if "gpu_backend" in raw:
        result["gpu_backend"] = raw["gpu_backend"] if raw["gpu_backend"] in ("cpu", "metal") else "cpu"
    return result


_CORES_SEEN = {"stamp": None, "value": None}


def usable_cpus() -> int:
    """The cores a build's pools are sized against: the setting, else all.

    Read on every call but cached against the file's change time, because
    the season and kernel pools ask for it many times a build.
    """
    cpus = os.cpu_count() or 1
    raw = os.environ.get(CORES_ENV, "").strip()
    if raw:
        try:
            return max(1, min(cpus, int(raw)))
        except ValueError:
            return cpus
    try:
        stamp = _path().stat().st_mtime_ns
    except OSError:
        return cpus
    if _CORES_SEEN["stamp"] != stamp:
        _CORES_SEEN.update(stamp=stamp, value=read()["build_cores"])
    value = _CORES_SEEN["value"]
    return max(1, min(cpus, int(value))) if value else cpus


#: The priority the running server took when it started.
_APPLIED = {"priority": "normal"}


def apply_build_priority() -> str:
    """Lower this process (the local server, where builds run) when the
    saved priority is Background. Called once, as the server starts."""
    if read()["build_priority"] != "background" or _APPLIED["priority"] == "background":
        return _APPLIED["priority"]
    try:
        if os.name == "nt":
            import ctypes
            below_normal = 0x00004000
            kernel = ctypes.windll.kernel32
            if not kernel.SetPriorityClass(kernel.GetCurrentProcess(), below_normal):
                return _APPLIED["priority"]
        else:
            os.nice(BACKGROUND_NICE)
    except (OSError, AttributeError):
        return _APPLIED["priority"]
    _APPLIED["priority"] = "background"
    return "background"


def describe() -> dict:
    """The setting, and what this machine has, for the Settings panel."""
    from .plate_memory import machine_memory
    available, total = machine_memory()
    from .gpu_acceleration import status
    return {**read(), "gpu": status(), "installed_gb": round(total / GB, 1) if total else None,
            "available_gb": round(available / GB, 1) if available else None,
            "processors": os.cpu_count() or 1, "usable_cores": usable_cpus(),
            "cores_override": bool(os.environ.get(CORES_ENV, "").strip()),
            "priority_in_effect": _APPLIED["priority"],
            "plate_workers": plate_workers(), "min_gb": MIN_GB}


_SAVE_LOCK = threading.Lock()


def save(body) -> dict:
    with _SAVE_LOCK:
        return _save(body)


def _save(body) -> dict:
    fields = {"memory_allowance_gb", "build_cores", "build_priority"}
    if not isinstance(body, dict) or set(body) - fields - {"gpu_backend", "expected"}:
        raise ValueError("Send memory_allowance_gb, build_cores or build_priority")
    saved = read()
    expected = body.get("expected", {})
    if not isinstance(expected, dict) or set(expected) - fields or any(
            saved[key] != prior for key, prior in expected.items()):
        raise ValueError(Text("A setting changed after review. Review the recommendations again."))
    value = _clean(body.get("memory_allowance_gb", saved["memory_allowance_gb"]))
    saved["build_cores"] = _clean_cores(body.get("build_cores", saved["build_cores"]))
    saved["build_priority"] = _clean_priority(body.get("build_priority", saved["build_priority"]))
    if "gpu_backend" in body:
        from .gpu_acceleration import status
        gpu=body["gpu_backend"]
        if gpu not in ("cpu","metal"):raise ValueError("Choose CPU or experimental Metal acceleration.")
        if status()["environment_override"]:raise ValueError("Acceleration was set for this session.")
        if gpu=="metal" and not status()["available"]:raise ValueError("GPU acceleration is unavailable; CPU remains available.")
        saved["gpu_backend"]=gpu
    from .plate_memory import machine_memory
    _available, total = machine_memory()
    if value is not None and total and value * GB > total:
        raise ValueError(f"This computer has {total / GB:.0f} GB; choose at most that")
    from .manifest import atomic_write_json
    path = _path()
    path.parent.mkdir(parents=True, exist_ok=True)
    saved["memory_allowance_gb"]=value
    atomic_write_json(str(path), saved)
    if "gpu_backend" in body:
        from .gpu_acceleration import configure
        configure(saved["gpu_backend"])
    return describe()


def allowance_bytes() -> int:
    """The allowance in bytes, or 0 for Automatic."""
    raw = os.environ.get(ENV, "").strip()
    if raw:
        try:
            return max(0, int(float(raw) * GB))
        except ValueError:
            return 0
    value = read()["memory_allowance_gb"]
    return int(value) * GB if value else 0


def plate_budget(cfg):
    """What each plate is planned against: the allowance, or None for free memory.

    A build with the memory guard off (the reproducibility gate) plans its
    plates without a budget whatever the allowance; it may still draw them
    side by side, which does not change them.
    """
    allowance = allowance_bytes()
    return allowance if (allowance and bool(getattr(cfg, "atlas_memory_guard", True))) else None


def plate_workers() -> int:
    """Most plates drawn at once: leave the machine a processor to itself."""
    cpus = usable_cpus()
    return max(1, min(MAX_PLATE_WORKERS, cpus - 1 if cpus > 1 else 1))


def admits(running, peak, allowance, workers) -> bool:
    """Whether a plate of ``peak`` bytes may start beside the ``running`` ones.

    All of them must fit in ``allowance`` together, and fewer than
    ``workers`` may be running. A plate that needs more than the whole
    allowance on its own still runs -- alone.
    """
    if not running:
        return True
    return len(running) < workers and sum(running) + peak <= allowance
