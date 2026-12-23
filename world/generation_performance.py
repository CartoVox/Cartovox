"""One process-wide CPU budget for a build and its nested worker pools.

The foreground runs the solver or publication. A separate, shared set of
slots covers overlapping work such as checkpoints, previews and compression.
The slot count is independent of how many queues have work at the moment.

How many seasons run at once is decided by each run, from this machine's
spare memory and cores at the moment the climate starts. The worker count is
not saved: parallel and serial seasons hold the same numbers. A saved Low
memory profile keeps rebuilds, updates and drafts serial; ordinary worlds
decide afresh on each machine.
"""
from __future__ import annotations

import contextlib
import os
import subprocess
import sys
import threading
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from .machine import cpu_count

MAX_WORKERS = 4
MAX_PUBLICATION_WORKERS = 8
#: The fused step packs two tracers into one double's worth of traffic.
#: Still split the build's foreground cores between concurrent seasons.
MAX_KERNEL_THREADS = 16
# What each season beyond the first holds: scratch planes, source tracers,
# its six cached flows (the kernel's receiver-grouped edges are a flow's only
# copy, with or without the kernel, world/moisture_transport.py) and a share
# of the transport kernel's threads. Measured on 2026-11-12 (Delta V16 memory
# round three, docs/PERFORMANCE.md) as the rise of the climate's own peak
# from one season at a time to four at once: 160 MiB a season at Quick and
# 307 MiB at Full, which a fixed part and a part a cell meet with 15% over
# both. Until then each season was admitted with 960 bytes a cell, set
# against the peaks before memory round two: 1.0 GB a season at Full
# against the 0.32 GB it now takes.
SEASON_BASE_BYTES = 128 * 1024**2
SEASON_BYTES_PER_CELL = 230
RESERVE_BYTES = 2 * 1024**3
# What the climate itself adds to a build, one season at a time: the rise of
# the app's memory across the climate and final-terrain stages was 700 MiB
# at Quick (three seasons at once) and 1.2-1.4 GiB at Full (one), measured on
# 22 December 2026 (docs/design/perf-low-end-2026-12.md). A build used to
# keep its whole-build peak clear here, counting twice what it already held
# and the later stages that run after the seasons are gone, so an 8 GB
# computer solved Full's seasons one at a time with cores and memory idle.
CLIMATE_BASE_BYTES = 128 * 1024**2
CLIMATE_BYTES_PER_CELL = 1800
# What a build holds when its climate starts: 433 MiB at Quick, 1.1 GiB at Full.
BEFORE_CLIMATE_BASE_BYTES = 300 * 1024**2
BEFORE_CLIMATE_BYTES_PER_CELL = 900

_SCOPE = threading.local()


def _cpu_set(text):
    ids = set()
    for group in text.strip().split(","):
        start, _, end = group.partition("-")
        ids.update(range(int(start), int(end or start) + 1))
    return ids


def _linux_cores():
    root = Path("/sys/devices")
    allowed = os.sched_getaffinity(0)
    # On hybrid Intel CPUs the two PMUs enumerate performance and efficiency
    # siblings separately. Respect containers restricted to efficiency cores.
    try:
        allowed = (allowed & _cpu_set((root / "cpu_core/cpus").read_text(encoding="ascii"))) or allowed
    except (OSError, ValueError):
        pass
    return len({(root / f"system/cpu/cpu{i}/topology/thread_siblings_list").read_text(encoding="ascii").strip()
                for i in allowed})


def _windows_cores():
    import ctypes
    # RelationProcessorCore. Each variable-size record starts with relationship,
    # size, flags, EfficiencyClass. A higher class is faster (zero on older PCs).
    query = ctypes.windll.kernel32.GetLogicalProcessorInformationEx
    size = ctypes.c_ulong()
    query(0, None, ctypes.byref(size))
    if not size.value:
        return 0
    buf = ctypes.create_string_buffer(size.value)
    if not query(0, buf, ctypes.byref(size)):
        return 0
    return _performance_processors(buf.raw[:size.value])


def _performance_processors(buf):
    classes = []
    pos = 0
    while pos + 10 <= len(buf):
        length = int.from_bytes(buf[pos+4:pos+8], "little")
        if length < 10 or pos + length > len(buf):
            return 0
        classes.append(buf[pos+9])
        pos += length
    return classes.count(max(classes)) if classes else 0


@lru_cache(maxsize=1)
def physical_cores():
    """Performance cores when distinguished, physical cores otherwise."""
    try:
        if sys.platform == "darwin":
            for key in ("hw.perflevel0.physicalcpu", "hw.physicalcpu"):
                answer = subprocess.run(["/usr/sbin/sysctl", "-n", key], capture_output=True,
                                        text=True, timeout=2)
                if answer.stdout.strip().isdigit() and int(answer.stdout) > 0:
                    return int(answer.stdout)
        elif sys.platform == "win32":
            cores = _windows_cores()
            if cores:
                return cores
        elif sys.platform.startswith("linux"):
            return max(1, _linux_cores())
    except (OSError, AttributeError, ValueError, subprocess.TimeoutExpired):
        pass
    # Unknown topology may have two hardware threads per core.
    return max(1, cpu_count() // 2)


@dataclass(frozen=True)
class CoreBudget:
    cores: int
    foreground: int
    side: int

    @classmethod
    def for_machine(cls, cores):
        # Put remainder cores to work on compression and pictures. Always
        # leave at least one for those overlapping tasks on multicore hosts.
        cores = max(1, int(cores))
        side = int(cores > 1)
        if cores > MAX_WORKERS:
            side = (cores - 1) % MAX_WORKERS + 1
        return cls(cores, cores - side, side)


_BUILD = None
_SLOTS = None


def machine_budget():
    from .performance import usable_cpus
    return CoreBudget.for_machine(min(physical_cores(), usable_cpus()))


def install_budget(cores=None):
    """Once per spawned build, before it starts any of its own pools."""
    global _BUILD, _SLOTS
    _BUILD = machine_budget() if cores is None else CoreBudget.for_machine(cores)
    _SLOTS = threading.BoundedSemaphore(_BUILD.side)
    from .blas_threads import BLAS_THREADS, BlasThreads
    BlasThreads(min(BLAS_THREADS, _BUILD.foreground)).hold()
    return _BUILD


@contextlib.contextmanager
def lent_cores(cores: int):
    """A worker's call that may use more than its one core for a while: the
    build that asks for it leaves them idle meanwhile."""
    global _BUILD, _SLOTS
    held = _BUILD, _SLOTS
    cores = max(1, int(cores))
    _BUILD, _SLOTS = CoreBudget(cores, cores, 0), threading.BoundedSemaphore(1)
    try:
        yield
    finally:
        _BUILD, _SLOTS = held


def build_cores() -> int:
    """Every core this build may use, its side slots included."""
    if _BUILD is not None:
        return _BUILD.cores
    from .performance import usable_cpus
    return usable_cpus()


def foreground_cores() -> int:
    """A subprocess of a build or a nested job owns only its own lane."""
    if getattr(_SCOPE, "side", False) or getattr(_SCOPE, "drawing", False):
        return 1
    if _BUILD is not None:
        return _BUILD.foreground
    from .performance import usable_cpus
    return usable_cpus()


def start_subworker():
    """A worker drawn from a build's process allowance takes one core."""
    from .power_throttling import keep_full_speed
    keep_full_speed()
    install_budget(1)


@contextlib.contextmanager
def season_allocation(seasons, width):
    """A compiled season can borrow idle side slots until it finishes.

    E.g. eight cores admit four seasons plus four side tasks. Once packing
    finishes each season can use a second kernel thread instead. Never wait
    for a slot here, and never queue nested work behind the slots we hold.
    """
    from .transport_kernel import available
    slots = _SLOTS
    borrowed = 0
    if _BUILD and seasons > 1 and available():
        extra = min(MAX_KERNEL_THREADS, _BUILD.cores // seasons) - width
        while borrowed < extra and slots.acquire(blocking=False):
            borrowed += 1
    try:
        _SCOPE.borrowed = borrowed
        yield width + borrowed
    finally:
        _SCOPE.borrowed = 0
        for _ in range(borrowed):
            slots.release()


class SidePool(ThreadPoolExecutor):
    """Independent queue/lifetime per task, one admission limit across them.

    Only CPU work takes a slot. A side task that itself needs a pool runs
    its sub-tasks inline, so waiting for nested work cannot exhaust slots.
    Outside a spawned build this is an ordinary executor.
    """
    def submit(self, fn, /, *args, **kwargs):
        if _BUILD is None:
            return super().submit(fn, *args, **kwargs)
        if (not _BUILD.side or getattr(_SCOPE, "side", False)
                or getattr(_SCOPE, "borrowed", 0)):
            result = Future()
            try:
                result.set_result(fn(*args, **kwargs))
            except BaseException as error:
                result.set_exception(error)
            return result

        def run():
            with _SLOTS:
                _SCOPE.side = True
                try:
                    return fn(*args, **kwargs)
                finally:
                    _SCOPE.side = False
        return super().submit(run)


@contextlib.contextmanager
def worker_limit(limit: int):
    """Run no more than ``limit`` seasons at once in this thread's builds.

    Low memory builds run one season at a time; the command line's
    ``--climate-workers`` sets it for a run that must be compared.
    """
    previous = getattr(_SCOPE, 'limit', None)
    _SCOPE.limit = max(1, min(MAX_WORKERS, int(limit)))
    try:
        yield
    finally:
        _SCOPE.limit = previous


def current_limit() -> int:
    """The most seasons this thread's run may solve at once."""
    limit = getattr(_SCOPE, 'limit', None)
    return MAX_WORKERS if limit is None else limit


def kernel_threads(seasons: int = 1, *, cpus=None) -> int:
    """Threads each compiled transport call may use while ``seasons`` solve at once.

    The machine's cores are shared out between the seasons in flight, so a
    run never asks for more threads than it has cores. Low memory (and any
    run held to one season at a time) keeps the kernel on one thread, as it
    keeps everything else serial. The count never changes a number
    (world/transport_kernel.py), only how long a season takes.
    """
    if current_limit() == 1:
        return 1
    cpus = cpus or foreground_cores()
    return max(1, min(MAX_KERNEL_THREADS, int(cpus) // max(1, int(seasons))))


@contextlib.contextmanager
def publication_lane():
    """One foreground product can use side slots but no second foreground pool.

    In particular a checkpoint writer joins the stage packers. Running the
    writer itself in the last side slot could starve the packers it joins.
    """
    previous = getattr(_SCOPE, "drawing", False)
    _SCOPE.drawing = True
    try:
        yield
    finally:
        _SCOPE.drawing = previous


@contextlib.contextmanager
def publication_limit(limit: int):
    """Limit the number of publication workers independently of the climate solver."""
    previous = getattr(_SCOPE, 'publication', None)
    _SCOPE.publication = max(1, min(MAX_PUBLICATION_WORKERS, int(limit)))
    try:
        yield
    finally:
        _SCOPE.publication = previous


def publication_workers(bytes_per_worker: int, city_room: int = 0, *,
                        reservations: contextlib.ExitStack | None = None) -> int:
    """Admit pool processes together, reserving the city sheets and the parent."""
    policy = getattr(_SCOPE, 'limit', None)
    ceiling = getattr(_SCOPE, 'publication', None) or MAX_PUBLICATION_WORKERS
    if policy is not None:
        ceiling = min(ceiling, policy)
    ordinary = max(1, foreground_cores() - 1)
    extra = 0
    if reservations is not None and _BUILD and not getattr(_SCOPE, "side", False):
        # Publication follows the solver. Lend spare capacity to its map
        # processes but leave at least one slot for packing and previews.
        extra = max(0, _BUILD.side - 1)
    count = _admit_artwork(min(ordinary + extra, ceiling), bytes_per_worker, city_room)
    while ordinary < count and _SLOTS.acquire(blocking=False):
        reservations.callback(_SLOTS.release)
        ordinary += 1
    workers = min(count, ordinary)
    if workers > 1 and reservations is not None and _BUILD:
        # The rest of publication runs in this thread alongside the workers.
        # Don't let it launch another foreground pool over the same cores.
        reservations.callback(setattr, _SCOPE, "drawing", False)
        _SCOPE.drawing = True
    return workers


def artwork_workers(count: int, bytes_per_worker: int = 128 * 1024**2,
                    reserved: int = 0) -> int:
    """Small independent drawings, bounded by spare RAM and the run's policy.

    ``reserved`` is memory the build itself is still to take."""
    requested = min(current_limit(), max(1, count), foreground_cores())
    return _admit_artwork(requested, bytes_per_worker, reserved)


def _admit_artwork(requested: int, bytes_per_worker: int, reserved: int = 0) -> int:
    if requested <= 1:
        return 1
    from .plate_memory import machine_memory
    from .performance import allowance_bytes
    from .process_memory import current_rss_bytes
    available, _total = machine_memory()
    if available <= 0:
        return 1
    allowance = allowance_bytes()
    if allowance:
        resident = current_rss_bytes()
        if resident <= 0:
            return 1
        available = min(available, max(0, allowance - resident))
    spare = max(0, available - max(RESERVE_BYTES, available // 5) - reserved)
    return max(1, min(requested, spare // max(1, bytes_per_worker)))


def season_bytes(cfg) -> int:
    """What one more season solved alongside takes on ``cfg``'s grid."""
    return SEASON_BASE_BYTES + int(cfg.width) * int(cfg.height) * SEASON_BYTES_PER_CELL


def climate_bytes(cfg, *, started=False) -> int:
    """The climate's peak with one season at a time: what it adds to a build
    that has ``started`` it, or the whole build's memory at that point."""
    cells = int(cfg.width) * int(cfg.height)
    held = 0 if started else BEFORE_CLIMATE_BASE_BYTES + cells * BEFORE_CLIMATE_BYTES_PER_CELL
    return held + CLIMATE_BASE_BYTES + cells * CLIMATE_BYTES_PER_CELL


def reserve_bytes(available, total=0) -> int:
    """Memory left for everything else: 2 GB, less on a computer that has
    little (an eighth of 8 GB), more where a lot is free."""
    least = min(RESERVE_BYTES, int(total) // 8) if total else RESERVE_BYTES
    return max(least, int(available) // 5)


def extra_memory(cfg, workers):
    """Memory the seasons beyond the first take, on ``cfg``'s grid."""
    return max(0, int(workers) - 1) * season_bytes(cfg)


def workers_for(cfg, *, memory=None, cpus=None, limit=None):
    """Seasons to solve at once now: as many as spare memory and cores allow.

    ``memory`` is the serial run's estimate against the memory free now
    (``generation_preflight.memory_estimate(cfg, workers=1)``), given before
    a build starts; a running build leaves it out, and only what its climate
    still has to take counts. One worker whenever free memory cannot be read.
    """
    requested = current_limit() if limit is None else max(1, min(MAX_WORKERS, int(limit)))
    if requested == 1:
        return 1
    # Metal does not change this: its kernels are a few per cent of a build,
    # and solving the seasons one at a time cost Full builds ~20% (1.1.3 Q1).
    started = memory is None
    if started:
        from .generation_preflight import memory_estimate
        memory = memory_estimate(cfg, workers=1)
    available = int(memory.get('available_bytes') or 0)
    baseline = min(int(memory.get('estimate_bytes') or 0), climate_bytes(cfg, started=started))
    if available <= 0 or baseline <= 0:
        return 1
    spare = max(0, available - baseline
                - reserve_bytes(available, memory.get('total_bytes') or 0))
    per_worker = season_bytes(cfg)
    seasons = len(getattr(cfg, 'seasons', ()) or ()) or MAX_WORKERS
    if cpus is None:
        # Studio preflights before the child exists. Quote the same number
        # that the build will have available once it installs the budget.
        cpus = foreground_cores() if _BUILD is not None else machine_budget().foreground
    return max(1, min(requested, seasons, cpus,
                      1 + spare // per_worker))


def describe(cfg, workers, *, serial=False):
    """What Create says about how this run's climate seasons will be solved."""
    from .ui_text import Text
    workers = int(workers)
    if serial:
        text = Text('Low memory solves the climate seasons one at a time.')
    elif workers > 1:
        text = Text('Climate seasons: {count} at once on this machine now, in its spare memory. '
                    'The world comes out the same as one at a time.', count=workers)
    else:
        text = Text('Climate seasons: one at a time on this machine now — not enough spare memory, '
                    'or the graphics processor runs them. The world comes out the same.')
    # Said in the reader's language from the message beside the English.
    return {'workers': workers, 'extra_memory_bytes': extra_memory(cfg, workers), 'text': text,
            'i18n': {'text': text.message()}}
