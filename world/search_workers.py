"""Draw a search's candidate cards side by side in worker processes when there is room.

A Create search draws every seed it tries as a card (:mod:`world.preview`):
the plates at the card's size and, when the brief places a climate, a small
climate of its own. Each card is independent of the others, so they are
drawn in worker processes, as many at once as the machine's spare memory and
cores allow at the moment the search starts, and taken back in the order the
seeds were tried. The ranking reads them in that order whatever finished
first, so a search on one worker and on six gives the same twelve cards, and
the browser sees them arrive in the same order.

Low memory (and any run held to one thing at a time,
:func:`world.generation_performance.worker_limit`) draws every card here, one
after another, as the search always did.
"""
from __future__ import annotations

from collections.abc import Callable, Iterable, Iterator
from typing import Any, Dict, Optional

#: The most cards drawn at once. Measured on an Apple M5 Pro (18 cores), a
#: Thorough search took 1.54 s on four workers, 1.09 s on eight, 0.87 s on
#: twelve and 0.86 s on sixteen; eight keeps most of that without heating
#: every core for a search.
MAX_WORKERS = 8
#: Fewer cards than this are drawn here: starting the workers (about half a
#: second to the first card) costs about as much as drawing them.
MIN_PARALLEL_CARDS = 6
# What one worker holds at its peak: the interpreter with NumPy and the
# world modules a card reads, and a part a card cell. Measured on 2026-11-18
# (docs/PERFORMANCE.md, B13) as each worker's own peak over Quick, Thorough
# and Deep searches at 240 x 120: 104-135 MiB drawing plates alone, 144-171
# MiB with a placed climate, which these meet with 15% over the highest.
WORKER_BASE_BYTES = 112 * 1024**2
CARD_BYTES_PER_CELL = 1_600
CLIMATE_CARD_BYTES_PER_CELL = 3_100
#: The workers together may hold at most this share of the memory installed
#: (as the continent's tile workers, world/continent_generation.py).
WORKERS_TOTAL_SHARE = 0.5


def worker_bytes(width: int, height: int, *, climate: bool = False) -> int:
    """What one worker drawing ``width`` x ``height`` cards holds at its peak."""
    per_cell = CLIMATE_CARD_BYTES_PER_CELL if climate else CARD_BYTES_PER_CELL
    return WORKER_BASE_BYTES + int(width) * int(height) * per_cell


def admitted(cards: int, per_worker: int, available: int, total: int = 0,
             cpus: Optional[int] = None) -> int:
    """Workers for ``cards`` cards at ``per_worker`` bytes each, on a machine
    with ``available`` bytes free now and ``total`` installed (0 when
    unknown): no more than the cores less one (the search's own thread ranks
    the cards), :data:`MAX_WORKERS`, and what the memory free now less a
    reserve (the larger of 2 GB and a fifth) holds, within
    :data:`WORKERS_TOTAL_SHARE` of the memory installed. One when there are
    too few cards to be worth a worker, or the memory cannot be read."""
    from .generation_performance import RESERVE_BYTES
    from .performance import usable_cpus
    cores = int(cpus if cpus is not None else usable_cpus())
    requested = min(int(cards), MAX_WORKERS, max(1, cores - 1))
    if int(cards) < MIN_PARALLEL_CARDS or requested <= 1 or available <= 0:
        return 1
    spare = max(0, int(available) - max(RESERVE_BYTES, int(available) // 5))
    if total > 0:
        spare = min(spare, int(WORKERS_TOTAL_SHARE * int(total)))
    return max(1, min(requested, spare // max(1, int(per_worker))))


def workers_for(cards: int, width: int, height: int, *, climate: bool = False) -> int:
    """Workers to draw ``cards`` cards with on this machine now (:func:`admitted`).

    One under Low memory, and one when memory cannot be read. A memory
    allowance set in Settings bounds the workers as it bounds a build's.
    """
    from .generation_performance import current_limit
    if current_limit() == 1 or int(cards) < MIN_PARALLEL_CARDS:
        return 1
    from .performance import allowance_bytes
    from .read_caches import room_for_work
    available, total = room_for_work()
    allowance = allowance_bytes()
    if allowance and available > 0:
        from .process_memory import current_rss_bytes
        resident = current_rss_bytes()
        if resident <= 0:
            return 1
        available = min(available, max(0, allowance - resident))
    return admitted(cards, worker_bytes(width, height, climate=climate), available, total)


def draw_card(options: Dict[str, Any]) -> Dict[str, Any]:
    """One card, in a worker: ``generate_preview(**options)``, one thing at a
    time inside it (the workers are the side by side)."""
    from .generation_performance import worker_limit
    from .preview import generate_preview
    with worker_limit(1):
        return generate_preview(**options)


def _draw_here(options: Dict[str, Any]) -> Dict[str, Any]:
    from .preview import generate_preview
    return generate_preview(**options)


def draw_cards(requests: Iterable[Dict[str, Any]], workers: int,
               cancelled: Callable[[], bool] | None = None,
               ) -> Iterator[Dict[str, Any]]:
    """Each request's card (``generate_preview`` options), in the requests'
    order, drawn on ``workers`` processes (here, for one).

    ``cancelled`` is asked between cards and while waiting for one; when it
    says so the cards not yet started are dropped and :class:`InterruptedError`
    is raised (a card already being drawn finishes in its worker, unread). A
    pool that cannot run (a worker that could not start) leaves the rest to
    be drawn here, to the same cards.
    """
    requests = list(requests)
    stop = cancelled or (lambda: False)
    if workers <= 1 or len(requests) <= 1:
        for options in requests:
            if stop():
                raise InterruptedError("Candidate search cancelled")
            yield _draw_here(options)
        return
    import multiprocessing
    from concurrent.futures import TimeoutError as FutureTimeout
    from concurrent.futures import ProcessPoolExecutor
    from concurrent.futures.process import BrokenProcessPool
    from .power_throttling import keep_full_speed
    # The World map's tile workers were counted as memory these may use
    # (world/read_caches.py room_for_work): they hand it back now.
    from .map_tile_pool import stop as stop_map_workers
    stop_map_workers()
    pool = ProcessPoolExecutor(max_workers=int(workers),
                               mp_context=multiprocessing.get_context("spawn"),
                               initializer=keep_full_speed)
    delivered = 0
    try:
        futures = [pool.submit(draw_card, options) for options in requests]
        for future in futures:
            while True:
                if stop():
                    raise InterruptedError("Candidate search cancelled")
                try:
                    card = future.result(timeout=0.2)
                    break
                except FutureTimeout:
                    continue
            delivered += 1
            yield card
    except BrokenProcessPool:
        for options in requests[delivered:]:
            if stop():
                raise InterruptedError("Candidate search cancelled")
            yield _draw_here(options)
    finally:
        # Queued cards are dropped; the workers finish the card in hand and
        # go, without the search waiting for them.
        pool.shutdown(wait=False, cancel_futures=True)
