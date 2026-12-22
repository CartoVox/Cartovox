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

Map pace (``map_pace``): how many cores a build's pools may use, and how
much memory and disk drawn map tiles may keep. Adaptive, the default, uses
every core the cores setting allows and sizes the tile caches from the
memory free at the moment. Quiet uses one core and the smallest caches,
Balanced half the cores, Unleashed every allowed core and the largest
caches. The pace is a ceiling: it never raises the cores setting, and
``CARTOVOX_BUILD_CORES`` replaces both. It is left out of the file while it
is Adaptive, so an untouched computer's file stays as it was. A world is
the same at any pace.
"""
from __future__ import annotations

import json
import os
import threading

from .machine import cpu_count
from .ui_text import Text

FILENAME = "performance.json"
ENV = "CARTOVOX_MEMORY_ALLOWANCE_GB"
CORES_ENV = "CARTOVOX_BUILD_CORES"
PRIORITIES = ("normal", "background")
PACES = ("adaptive", "quiet", "balanced", "unleashed")
#: Drawn-tile caches. Adaptive sits between Quiet and Unleashed by the
#: memory free when a tile is kept.
QUIET_TILE_RAM = 128 * 1024 ** 2
QUIET_TILE_DISK = 192 * 1024 ** 2
BALANCED_TILE_RAM = 512 * 1024 ** 2
BALANCED_TILE_DISK = 512 * 1024 ** 2
UNLEASHED_TILE_RAM = 5 * 1024 ** 3 // 2
UNLEASHED_TILE_DISK = 3 * 1024 ** 3 // 2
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
    return min(value, cpu_count())


def _clean_priority(value):
    if value is None:
        return "normal"
    if value not in PRIORITIES:
        raise ValueError("Choose Normal or Background priority")
    return value


def _clean_pace(value):
    if value is None or value == "":
        return "adaptive"
    if not isinstance(value, str) or value not in PACES:
        raise ValueError("Choose Adaptive, Quiet, Balanced or Unleashed.")
    return value


def read() -> dict:
    """The saved setting: memory, cores, priority and map pace.

    ``map_pace`` is ``adaptive`` when the file omits it.
    """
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
                                 ("build_priority", _clean_priority, "normal"),
                                 ("map_pace", _clean_pace, "adaptive")):
        try:
            result[key] = clean(raw.get(key))
        except (ValueError, TypeError):
            result[key] = fallback
    if "gpu_backend" in raw:
        result["gpu_backend"] = raw["gpu_backend"] if raw["gpu_backend"] in ("cpu", "metal") else "cpu"
    return result


def _pace_workers(base: int, pace: str, cpus: int) -> int:
    """``base`` cores, lowered when the pace asks for fewer."""
    if pace == "quiet":
        return min(base, 1)
    if pace == "balanced":
        return min(base, max(1, cpus // 2))
    return base


def tile_ram_budget() -> int:
    """Bytes of drawn tiles, and of shared finer-detail arrays, kept in memory."""
    return _tile_budgets()[0]


def tile_disk_budget() -> int:
    """Bytes of drawn tiles kept beside one continent or region."""
    return _tile_budgets()[1]


def _tile_budgets() -> tuple:
    pace = read().get("map_pace", "adaptive")
    if pace == "quiet":
        return QUIET_TILE_RAM, QUIET_TILE_DISK
    if pace == "balanced":
        return BALANCED_TILE_RAM, BALANCED_TILE_DISK
    if pace == "unleashed":
        return UNLEASHED_TILE_RAM, UNLEASHED_TILE_DISK
    from .plate_memory import machine_memory
    available, _total = machine_memory()
    ram = QUIET_TILE_RAM
    if available:
        ram = max(QUIET_TILE_RAM, min(UNLEASHED_TILE_RAM, int(available) // 8))
    span = UNLEASHED_TILE_RAM - QUIET_TILE_RAM
    frac = (ram - QUIET_TILE_RAM) / span if span else 0.0
    disk = int(round(QUIET_TILE_DISK + frac * (UNLEASHED_TILE_DISK - QUIET_TILE_DISK)))
    return ram, disk


_CORES_SEEN = {"stamp": None, "value": None}


def usable_cpus() -> int:
    """The cores a build's pools are sized against: the setting, else all.

    Read on every call but cached against the file's change time, because
    the season and kernel pools ask for it many times a build. The map pace
    can only lower that number. ``CARTOVOX_BUILD_CORES`` replaces the file
    and the pace.
    """
    cpus = cpu_count()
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
        saved = read()
        _CORES_SEEN.update(stamp=stamp, value=saved["build_cores"], pace=saved["map_pace"])
    value = _CORES_SEEN["value"]
    base = max(1, min(cpus, int(value))) if value else cpus
    return _pace_workers(base, _CORES_SEEN.get("pace") or "adaptive", cpus)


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


def give_way() -> bool:
    """Lower this whole process below the map, the page and other programs.

    For a child process that has only background work left: it cannot be
    raised again. On an idle computer nothing is slower; whether it took."""
    try:
        if os.name == "nt":
            import ctypes
            below_normal = 0x00004000
            kernel = ctypes.windll.kernel32
            kernel.GetCurrentProcess.restype = ctypes.c_void_p
            return bool(kernel.SetPriorityClass(ctypes.c_void_p(kernel.GetCurrentProcess()),
                                                below_normal))
        try:
            # Linux keeps a niceness per thread, so pools already running
            # must be lowered too; those started from here on inherit it.
            threads = [int(name) for name in os.listdir("/proc/self/task")]
        except (OSError, ValueError):
            threads = [0]
        for thread in threads:
            try:
                level = os.getpriority(os.PRIO_PROCESS, thread)
                os.setpriority(os.PRIO_PROCESS, thread, max(level, BACKGROUND_NICE))
            except ProcessLookupError:
                pass
        return True
    except (OSError, AttributeError):
        return False


def describe() -> dict:
    """The setting, and what this machine has, for the Settings panel."""
    from .plate_memory import machine_memory
    available, total = machine_memory()
    from .gpu_acceleration import status
    return {**read(), "gpu": status(), "installed_gb": round(total / GB, 1) if total else None,
            "available_gb": round(available / GB, 1) if available else None,
            "processors": cpu_count(), "usable_cores": usable_cpus(),
            "cores_override": bool(os.environ.get(CORES_ENV, "").strip()),
            "priority_in_effect": _APPLIED["priority"],
            "plate_workers": plate_workers(), "min_gb": MIN_GB}


_SAVE_LOCK = threading.Lock()


def save(body) -> dict:
    with _SAVE_LOCK:
        return _save(body)


def _save(body) -> dict:
    fields = {"memory_allowance_gb", "build_cores", "build_priority", "map_pace"}
    if not isinstance(body, dict) or set(body) - fields - {"gpu_backend", "expected"}:
        raise ValueError("Send memory_allowance_gb, build_cores, build_priority or map_pace")
    saved = read()
    expected = body.get("expected", {})
    if not isinstance(expected, dict) or set(expected) - fields or any(
            saved[key] != prior for key, prior in expected.items()):
        raise ValueError(Text("A setting changed after review. Review the recommendations again."))
    value = _clean(body.get("memory_allowance_gb", saved["memory_allowance_gb"]))
    saved["build_cores"] = _clean_cores(body.get("build_cores", saved["build_cores"]))
    saved["build_priority"] = _clean_priority(body.get("build_priority", saved["build_priority"]))
    if "map_pace" in body:
        saved["map_pace"] = _clean_pace(body.get("map_pace"))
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
    # Adaptive is the file's old shape: the key is written only once a pace
    # is chosen, so existing computers keep the record they already have.
    stored = {key: item for key, item in saved.items() if key != "map_pace" or item != "adaptive"}
    atomic_write_json(str(path), stored)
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
