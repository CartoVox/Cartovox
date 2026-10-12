"""Solve climate seasons side by side when the machine has room, without changing physics.

How many seasons run at once is decided by each run, from this machine's
spare memory and cores at the moment the climate starts. It is not a setting
and it is not saved with a world: a world built with four seasons at once and
the same world built with one hold the same numbers, so a rebuild, an update
or a draft on another machine decides afresh.
"""
from __future__ import annotations

import contextlib
import os
import threading

MAX_WORKERS = 4
EXTRA_BYTES_PER_CELL = 768  # scratch planes and source tracers per additional season
RESERVE_BYTES = 2 * 1024**3

_SCOPE = threading.local()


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


def extra_memory(cfg, workers):
    """Memory the seasons beyond the first take, on ``cfg``'s grid."""
    return max(0, int(workers) - 1) * int(cfg.width) * int(cfg.height) * EXTRA_BYTES_PER_CELL


def workers_for(cfg, *, memory=None, cpus=None, backend=None, limit=None):
    """Seasons to solve at once now: as many as spare memory and cores allow.

    ``memory`` is the serial run's estimate against the memory free now
    (``generation_preflight.memory_estimate(cfg, workers=1)``). One worker
    whenever free memory cannot be read.
    """
    requested = current_limit() if limit is None else max(1, min(MAX_WORKERS, int(limit)))
    if requested == 1:
        return 1
    if backend is None:
        from .gpu_acceleration import choice
        backend = choice()
    # GPU kernels already share one device queue and its separate memory budget.
    if backend != 'cpu':
        return 1
    if memory is None:
        from .generation_preflight import memory_estimate
        memory = memory_estimate(cfg, workers=1)
    available = int(memory.get('available_bytes') or 0)
    baseline = int(memory.get('estimate_bytes') or 0)
    if available <= 0 or baseline <= 0:
        return 1
    spare = max(0, available - baseline - max(RESERVE_BYTES, available // 5))
    per_worker = max(1, int(cfg.width) * int(cfg.height) * EXTRA_BYTES_PER_CELL)
    seasons = len(getattr(cfg, 'seasons', ()) or ()) or MAX_WORKERS
    return max(1, min(requested, seasons, cpus or os.cpu_count() or 1,
                      1 + spare // per_worker))


def describe(cfg, workers, *, serial=False):
    """What Create says about how this run's climate seasons will be solved."""
    workers = int(workers)
    if serial:
        text = 'Low memory solves the climate seasons one at a time.'
    elif workers > 1:
        text = (f'Climate seasons: {workers} at once on this machine now, in its spare memory. '
                'The world comes out the same as one at a time.')
    else:
        text = ('Climate seasons: one at a time on this machine now — not enough spare memory, '
                'or the graphics processor runs them. The world comes out the same.')
    return {'workers': workers, 'extra_memory_bytes': extra_memory(cfg, workers), 'text': text}
