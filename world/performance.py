"""How much of this computer CartoVox may use: the memory allowance.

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
"""
from __future__ import annotations

import json
import os

FILENAME = "performance.json"
ENV = "CARTOVOX_MEMORY_ALLOWANCE_GB"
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


def read() -> dict:
    """The saved setting: ``{"memory_allowance_gb": None | int}``."""
    path = _path()
    try:
        raw = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
        result={"memory_allowance_gb": _clean(raw.get("memory_allowance_gb"))}
        if "gpu_backend" in raw:result["gpu_backend"]=raw["gpu_backend"] if raw["gpu_backend"] in ("cpu","metal") else "cpu"
        return result
    except (OSError, ValueError, TypeError, AttributeError):
        return {"memory_allowance_gb": None}


def describe() -> dict:
    """The setting, and what this machine has, for the Settings panel."""
    from .plate_memory import machine_memory
    available, total = machine_memory()
    from .gpu_acceleration import status
    return {**read(), "gpu": status(), "installed_gb": round(total / GB, 1) if total else None,
            "available_gb": round(available / GB, 1) if available else None,
            "processors": os.cpu_count() or 1,
            "plate_workers": plate_workers(), "min_gb": MIN_GB}


def save(body) -> dict:
    if not isinstance(body, dict) or set(body) - {"memory_allowance_gb", "gpu_backend"}:
        raise ValueError("Send memory_allowance_gb")
    saved=read()
    value = _clean(body.get("memory_allowance_gb", saved["memory_allowance_gb"]))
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
    return max(1, min(MAX_PLATE_WORKERS, (os.cpu_count() or 2) - 1))


def admits(running, peak, allowance, workers) -> bool:
    """Whether a plate of ``peak`` bytes may start beside the ``running`` ones.

    All of them must fit in ``allowance`` together, and fewer than
    ``workers`` may be running. A plate that needs more than the whole
    allowance on its own still runs -- alone.
    """
    if not running:
        return True
    return len(running) < workers and sum(running) + peak <= allowance
