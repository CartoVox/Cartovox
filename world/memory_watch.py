"""Stop a build before it freezes the computer it runs on.

A build that outgrows memory does not fail at once. The system first pushes
every other program out, and the desktop stops answering for minutes. The
supervisor asks :class:`MemoryWatch` about once a second and stops the build
when the system itself reports that it is spending its time moving memory
about. The signal is each platform's own, never a guess from free memory: a
computer with little free memory can be working perfectly well.
"""
from __future__ import annotations

import sys
import time
from pathlib import Path
from typing import Callable, Optional

from .ui_text import Text

#: Share of the last ten seconds in which nothing could run for want of
#: memory. A build that swaps a little stays in single figures; a desktop
#: stops answering well before half.
STALLED_PERCENT = 40.0
#: macOS and Windows give the state at this moment, so it has to last.
LASTING_SECONDS = 10.0
_MACOS_CRITICAL = 4

STOPPED = Text("This computer ran out of memory, so the build was stopped before it could "
               "freeze everything else. Close other apps or choose a smaller size.")
KILLED = Text("The system stopped the build, most likely because the computer ran out of memory. "
              "Close other apps or choose a smaller size.")


def _stalled(path: Path) -> float:
    for line in path.read_text(encoding="ascii").splitlines():
        if line.startswith("full "):
            return float(line.split()[1].partition("=")[2])
    return 0.0


def _linux_starved() -> bool:
    from .machine import memory_groups
    paths = [group / "memory.pressure" for group in memory_groups()]
    for path in (Path("/proc/pressure/memory"), *paths):
        try:
            if _stalled(path) >= STALLED_PERCENT:
                return True
        except (OSError, ValueError, IndexError):
            continue
    return False


def _macos_starved() -> bool:
    import ctypes
    level, size = ctypes.c_int(0), ctypes.c_size_t(ctypes.sizeof(ctypes.c_int))
    libc = ctypes.CDLL(None)
    return (libc.sysctlbyname(b"kern.memorystatus_vm_pressure_level", ctypes.byref(level),
                              ctypes.byref(size), None, ctypes.c_size_t(0)) == 0
            and level.value >= _MACOS_CRITICAL)


def _windows_starved() -> bool:
    from .plate_memory import windows_memory_status
    status = windows_memory_status()
    return bool(status is not None
                and status.ullAvailPhys < status.ullTotalPhys * 0.03
                and status.ullAvailPageFile < status.ullTotalPageFile * 0.05)


class MemoryWatch:
    """Says once whether the computer has been starved for long enough."""

    def __init__(self, *, starved: Optional[Callable[[], bool]] = None,
                 lasting: Optional[float] = None, clock: Callable[[], float] = time.monotonic):
        if starved is None:
            starved = (_linux_starved if sys.platform.startswith("linux") else
                       _macos_starved if sys.platform == "darwin" else
                       _windows_starved if sys.platform.startswith("win") else lambda: False)
        # Linux already averages over ten seconds.
        self._lasting = (lasting if lasting is not None else
                         0.0 if sys.platform.startswith("linux") else LASTING_SECONDS)
        self._starved, self._clock = starved, clock
        self._next = 0.0
        self._since: Optional[float] = None

    def exhausted(self) -> bool:
        now = self._clock()
        if now < self._next:
            return False
        self._next = now + 1.0
        try:
            starved = self._starved()
        except Exception:  # noqa: BLE001 - a reading, never a failure
            starved = False
        if not starved:
            self._since = None
            return False
        if self._since is None:
            self._since = now
        return now - self._since >= self._lasting


def go_first() -> None:
    """Have Linux end this process before Studio or another program.

    When memory runs out the kernel ends one program, by size and by this
    score. A build can be started again; the author's other work cannot."""
    if sys.platform.startswith("linux"):
        try:
            Path("/proc/self/oom_score_adj").write_text("800", encoding="ascii")
        except OSError:
            pass
