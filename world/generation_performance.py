"""Solve climate seasons side by side when the machine has room, without changing physics.

How many seasons run at once is decided by each run, from this machine's
spare memory and cores at the moment the climate starts. The worker count is
not saved: parallel and serial seasons hold the same numbers. A saved Low
memory profile keeps rebuilds, updates and drafts serial; ordinary worlds
decide afresh on each machine.
"""
from __future__ import annotations

import contextlib
import threading

MAX_WORKERS = 4
MAX_PUBLICATION_WORKERS = 8
#: The most threads one compiled transport call splits into. Measured on an
#: Apple M5 Pro (18 cores): a lone Full season gains little beyond eight,
#: where it is waiting on memory rather than arithmetic.
MAX_KERNEL_THREADS = 8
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

_SCOPE = threading.local()


def _cpus() -> int:
    """The cores Settings › Performance lets a build use (all by default)."""
    from .performance import usable_cpus
    return usable_cpus()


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
    cpus = cpus or _cpus()
    return max(1, min(MAX_KERNEL_THREADS, int(cpus) // max(1, int(seasons))))


@contextlib.contextmanager
def publication_limit(limit: int):
    """Limit the number of publication workers independently of the climate solver."""
    previous = getattr(_SCOPE, 'publication', None)
    _SCOPE.publication = max(1, min(MAX_PUBLICATION_WORKERS, int(limit)))
    try:
        yield
    finally:
        _SCOPE.publication = previous


def publication_workers(bytes_per_worker: int, city_room: int = 0) -> int:
    """Admit pool processes together, reserving the city sheets and the parent."""
    policy = getattr(_SCOPE, 'limit', None)
    ceiling = getattr(_SCOPE, 'publication', None) or MAX_PUBLICATION_WORKERS
    if policy is not None:
        ceiling = min(ceiling, policy)
    requested = min(max(1, _cpus() - 1), ceiling)
    return _admit_artwork(requested, bytes_per_worker, city_room)


def artwork_workers(count: int, bytes_per_worker: int = 128 * 1024**2) -> int:
    """Small independent drawings, bounded by spare RAM and the run's policy."""
    requested = min(current_limit(), max(1, count), _cpus())
    return _admit_artwork(requested, bytes_per_worker)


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


def extra_memory(cfg, workers):
    """Memory the seasons beyond the first take, on ``cfg``'s grid."""
    return max(0, int(workers) - 1) * season_bytes(cfg)


def workers_for(cfg, *, memory=None, cpus=None, limit=None):
    """Seasons to solve at once now: as many as spare memory and cores allow.

    ``memory`` is the serial run's estimate against the memory free now
    (``generation_preflight.memory_estimate(cfg, workers=1)``). One worker
    whenever free memory cannot be read.
    """
    requested = current_limit() if limit is None else max(1, min(MAX_WORKERS, int(limit)))
    if requested == 1:
        return 1
    # Metal does not change this: its kernels are a few per cent of a build,
    # and solving the seasons one at a time cost Full builds ~20% (1.1.3 Q1).
    if memory is None:
        from .generation_preflight import memory_estimate
        memory = memory_estimate(cfg, workers=1)
    available = int(memory.get('available_bytes') or 0)
    baseline = int(memory.get('estimate_bytes') or 0)
    if available <= 0 or baseline <= 0:
        return 1
    spare = max(0, available - baseline - max(RESERVE_BYTES, available // 5))
    per_worker = season_bytes(cfg)
    seasons = len(getattr(cfg, 'seasons', ()) or ()) or MAX_WORKERS
    return max(1, min(requested, seasons, cpus or _cpus(),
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
