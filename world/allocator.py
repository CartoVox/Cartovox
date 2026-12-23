"""Route NumPy's large buffers through the caching allocator where it helps.

Large temporary arrays can be expensive on Windows. The optional extension
keeps a bounded free list; the benchmark measures whether that helps on the
actual machine. NumPy's handler is execution-context local, so each worker
must install it for its own simulation or render scope.

Environment:
    ATLAS_ALLOC=1   use the cache on every platform (measurement, testing)
    ATLAS_ALLOC=0   never use it, even on Windows (troubleshooting)
"""

from __future__ import annotations

import os
import sys
import threading
import time
from contextlib import contextmanager
from contextvars import ContextVar
from functools import cache
from typing import Any

ENV = "ATLAS_ALLOC"
MIN_CACHE_BYTES = 512 * 1024 * 1024
MAX_CACHE_BYTES = 6 * 1024 * 1024 * 1024
CACHE_SHARE_OF_MEMORY = 0.25
MAX_BLOCKS = 48
MIN_BLOCK_BYTES = 1 << 20

_state = ContextVar("atlas_allocator_state", default={"active": False, "reason": "not installed"})
_previous = ContextVar("atlas_allocator_previous", default=None)


def _extension():
    try:
        import atlas_alloc  # type: ignore[import-not-found]
    except ImportError:
        return None
    return atlas_alloc


def wanted(platform: str | None = None, env: str | None = None) -> bool:
    """Whether this platform pays the allocation tax the cache removes."""
    value = (os.environ.get(ENV, "") if env is None else env).strip().lower()
    if value in {"0", "false", "no", "off"}:
        return False
    if value in {"1", "true", "yes", "on"}:
        return True
    return (platform or sys.platform).startswith("win")


def cache_limit_bytes(total_memory_bytes: int) -> int:
    """A quarter of the machine, within fixed bounds: enough for every plane
    of a plate, never enough to squeeze the simulation itself."""
    if total_memory_bytes <= 0:
        return MIN_CACHE_BYTES * 4
    share = int(total_memory_bytes * CACHE_SHARE_OF_MEMORY)
    return max(MIN_CACHE_BYTES, min(MAX_CACHE_BYTES, share))


#: From this size a buffer is mapped on its own on Linux, and so given back
#: the moment it is freed. Fresh memory is zeroed and faulted in page by page:
#: with the line at 1 MiB a stroke on a Quick world, whose planes are 2 MiB,
#: took four million faults and a fifth of its processor time so. Its planes
#: are reused from the heap; those of the larger grids are still mapped.
#: (Keeping the heaps' free ends as well halves the faults again, but the
#: heaps of ended threads then hold on to some 50 MB more after every build:
#: tests/test_memory_return.py.)
LINUX_MAPPED_BYTES = 4 << 20


@cache
def _configure_linux_heap() -> None:
    """Return large transient simulation buffers to Linux when they are freed."""
    if not sys.platform.startswith("linux"):
        return
    if ("MALLOC_MMAP_THRESHOLD_" in os.environ or
            "glibc.malloc.mmap_threshold=" in os.environ.get("GLIBC_TUNABLES", "")):
        return
    import ctypes
    try:
        tune = ctypes.CDLL(None).mallopt
    except (AttributeError, OSError):
        return  # Non-glibc allocators manage their own large-block policy.
    # glibc's adaptive cutoff grows up to 32 MiB. Repeated builds then leave
    # large freed planes spread across partially occupied thread arenas.
    # M_MMAP_THRESHOLD (-3 in malloc.h) keeps those planes independently
    # releasable while leaving small allocations in the normal heap.
    tune(-3, LINUX_MAPPED_BYTES)


def install(*, force: bool = False) -> dict[str, Any]:
    """Install the cache if the platform wants it and the extension is built.

    Returns a record with ``active`` and a ``reason`` an author can read in a
    log line.  Safe to call more than once.
    """
    _configure_linux_heap()
    extension = _extension()
    if extension is not None and extension.active():
        return status()
    if not (force or wanted()):
        record = {"active": False, "reason": "not needed on this platform"}
    elif extension is None:
        record = {"active": False, "reason": "the atlas_alloc extension is not built"}
    else:
        from .plate_memory import machine_memory
        try:
            available, total = machine_memory()
        except Exception:
            available = total = 0
        limit = cache_limit_bytes(int(total))
        if available > 0:
            limit = min(limit, int(available * CACHE_SHARE_OF_MEMORY))
        try:
            previous = extension.install(max_bytes=limit, max_blocks=MAX_BLOCKS,
                                         min_block=MIN_BLOCK_BYTES)
            _previous.set(previous)
            record = {"active": bool(extension.active()), "max_bytes": limit,
                      "reason": f"caching freed NumPy buffers up to {limit / 1e9:.1f} GB"}
        except Exception as exc:
            record = {"active": False, "reason": f"could not install: {exc}"}
    _state.set(record)
    return dict(record)


def uninstall() -> None:
    extension = _extension()
    if extension is not None and extension.active():
        previous = _previous.get()
        if previous is not None:
            extension.restore(previous)
        else:
            extension.uninstall()
    _previous.set(None)
    _state.set({"active": False, "reason": "not installed"})
    trim()


def trim() -> None:
    """Release process-wide cached blocks, including those freed by other workers."""
    extension = _extension()
    if extension is not None:
        extension.trim()
    release_freed_blocks()
    trim_heap()


def trim_heap() -> None:
    """On Linux, hand glibc's freed heap back to the system (elsewhere a no-op).

    glibc raises its mmap threshold each time a large block is freed, up to
    32 MB, so a build's planes below that come from the heap and stay there
    once freed. ``malloc_trim`` returns the free pages of every arena.
    Windows needs nothing here: its heap returns blocks this large when they
    are freed, and the buffer cache above is trimmed.
    """
    if not sys.platform.startswith("linux"):
        return
    try:
        import ctypes
        ctypes.CDLL("libc.so.6").malloc_trim(0)
    except (OSError, AttributeError):  # musl, or no glibc to ask
        pass


# macOS keeps a process's freed large blocks (over 2 MiB) resident and dirty in
# a ring of its most recent frees, and counts them in the process's memory. An
# entry is handed back only to a request between half its size and its size,
# and the kernel reclaims one only when newer frees push it out of the ring --
# which held 64 entries on macOS 27. An atlas plate frees planes of a dozen
# sizes, each hundreds of megabytes, and the next plate's planes rarely fit the
# last one's, so a plate set held several gigabytes it had already freed
# (docs/scientific-evidence/atlas-memory-full-2026-10-15). Pushing this many
# untouched blocks through the ring evicts everything older; they cost address
# space only, and the whole release takes under a millisecond beyond the
# kernel's work of reclaiming what was there.
#
# The calls hold the interpreter lock (PyDLL, not CDLL). Each of the 512
# would otherwise hand the lock over and wait to get it back, and while the
# server answers other requests that wait is a switch interval (5 ms) a
# call: a map catalogue releases after each of its 90-odd views, and beside
# the map lore it spent over a second waiting in this loop.
RING_ENTRIES = 256
RING_BLOCK_BYTES = 4 << 20
_libc = None


def _darwin_libc():
    global _libc
    if _libc is None:
        import ctypes
        libc = ctypes.PyDLL("/usr/lib/libSystem.B.dylib")
        libc.malloc.restype = ctypes.c_void_p
        libc.malloc.argtypes = [ctypes.c_size_t]
        libc.free.restype = None
        libc.free.argtypes = [ctypes.c_void_p]
        _libc = libc
    return _libc


def release_freed_blocks() -> None:
    """Hand macOS back the large blocks this process has freed (elsewhere a no-op).

    Values are never touched: only memory already freed is released. The cost
    is that the next allocation of a released size is fresh memory rather than
    a reused block, so callers release between stages of work, not inside one.
    """
    if sys.platform != "darwin":
        return
    try:
        libc = _darwin_libc()
    except OSError:
        return
    blocks = [libc.malloc(RING_BLOCK_BYTES) for _ in range(RING_ENTRIES)]
    for block in blocks:
        if block:
            libc.free(block)


#: Below this much free memory a running build hands back what it holds
#: freed (the cache's parked blocks, and on macOS the freed blocks the system
#: allocator keeps) at its next progress report. Parked blocks spare a roomy
#: machine the page-fault tax; on a machine that is out of memory they are
#: memory the next stage has to page for.
PRESSURE_SHARE = 0.10
PRESSURE_BYTES = 2 * 1024 ** 3
RELIEF_INTERVAL_S = 10.0
_last_relief = 0.0


def relieve(available: int, total: int, *, now: float | None = None) -> bool:
    """Trim when the machine is short of memory, at most every ten seconds.

    Returns whether it trimmed. Values are never touched: only memory already
    freed is handed back.
    """
    global _last_relief
    if total <= 0 or available <= 0:
        return False
    if available >= max(PRESSURE_BYTES, total * PRESSURE_SHARE):
        return False
    now = time.monotonic() if now is None else now
    if now - _last_relief < RELIEF_INTERVAL_S:
        return False
    _last_relief = now
    trim()
    return True


def parked_bytes() -> int:
    """What the cache holds freed for reuse now (0 without it)."""
    extension = _extension()
    if extension is None or not extension.active():
        return 0
    try:
        return int(extension.stats().get("cached_bytes") or 0)
    except Exception:  # noqa: BLE001 - a reading, never a failure
        return 0


def stats() -> dict[str, Any]:
    extension = _extension()
    record = status()
    if extension is not None:
        record.update(extension.stats())
    return record


def status() -> dict[str, Any]:
    """Report the real handler of the calling execution context."""
    record = dict(_state.get())
    extension = _extension()
    active = bool(extension is not None and extension.active())
    if not active and record.get("active"):
        record = {"reason": "not installed in this execution context"}
    record["active"] = active
    return record


@contextmanager
def allocation_scope():
    """Install in the actual worker, restore its prior handler on every exit."""
    already_active = status()["active"]
    record = install()
    try:
        yield record
    finally:
        if not already_active and record["active"]:
            uninstall()


#: How many callers hold the cycle collector off (``collection_paused``), and
#: whether it was running when the first of them began.
_paused = {"depth": 0, "was_enabled": False}
_pause_lock = threading.Lock()


@contextmanager
def collection_paused():
    """Hold Python's cycle collector off while a burst of short-lived
    documents is parsed, changed and written.

    A lore save parses and writes the world's summary and lore (some
    20 MB of JSON, millions of objects) beside every live object of the
    process, and the collector scanned that heap again and again as they
    were made: a seventh of the save, more on a busy Studio. What such a
    save makes holds no cycles to speak of and goes with the reference
    counts; the collector picks up where it left off once the last caller
    leaves. Nested and threaded callers share one pause."""
    import gc
    with _pause_lock:
        if _paused["depth"] == 0:
            _paused["was_enabled"] = gc.isenabled()
            gc.disable()
        _paused["depth"] += 1
    try:
        yield
    finally:
        with _pause_lock:
            _paused["depth"] -= 1
            if _paused["depth"] == 0 and _paused["was_enabled"]:
                gc.enable()
