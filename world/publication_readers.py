"""Worker processes that read a local rebuild's ground and files beside it.

A Sculpt stroke spends most of its seconds in Python over arrays and files
it has just finished with: the products of the ground, the peoples' numbers,
the markets' goods, the saved world's checks, the Compendium. On threads
they take turns with the build under the interpreter lock, so a reader on a
thread only moved the wait. Here they run in up to three spawned
interpreters, started with the stroke (so their imports are over long before
the first is wanted).

Each reader is a lane of its own, in order: a call finds in memory what the
call before it on that lane read, as the check of the markets finds the
deposits their pricing placed. Only arrays, plain values, a folder's path
and a function of ``world/`` cross the boundary. A reader that cannot start,
or dies, costs nothing but time: the caller does the same work itself
(:func:`result_or`), so an answer never depends on whether a process could
be had.

A build that fails or is stopped closes its readers, and waits for the call
in hand, before the folder is put back (``world/override.py``): nothing here
may still hold or write a file of the world then.
"""
from __future__ import annotations

import importlib
import pickle
from concurrent.futures import CancelledError, Future, ProcessPoolExecutor
from concurrent.futures import wait as futures_wait
from concurrent.futures.process import BrokenProcessPool
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any, Callable, Optional

#: One reader's memory: the interpreter with the world's modules, then the
#: archive and the documents it reads, as the checks held on a thread
#: (some 1,600 bytes a cell) with the summary and the lore parsed.
READER_BYTES = 256 * 1024**2
READER_BYTES_PER_CELL = 1600
#: The lanes, in the order a machine with fewer cores folds them together.
LANES = ("goods", "ground", "pictures")
#: What each reader imports before it has anything to read.
_AHEAD = ("scientific_validation", "hydrology_metrics", "lore_evidence", "economic_validation",
          "military_validation", "drainage_validation", "lake_validation", "channel_validation",
          "transport_integrity", "conditioning_validation", "groundwater_validation",
          "surface_liquid_validation", "terrain_metrics", "climate_coupling", "publication_work",
          "markets", "goods", "deposits", "codex", "handbook", "obsidian_kit", "sky_lore",
          "tongues", "custom_biomes", "species_ranges", "heraldry", "flags", "city_plans",
          "dune_fields", "physiography", "biogeography", "domestication", "live_preview",
          "history_ground", "history_transport", "population", "aquifers", "override", "deposit_edits")


def _prepare(revision):
    from .generation_performance import start_subworker
    from .map_tile_pool import _leave_with_the_server
    from .render_cache import adopt_app_revision
    _leave_with_the_server()
    start_subworker()
    adopt_app_revision(revision)
    for name in _AHEAD:
        importlib.import_module(f"world.{name}")


def _call(module, function, root, args):
    call = getattr(importlib.import_module(f"world.{module}"), function)
    args = pickle.loads(args)
    if root is None:
        return call(*args)
    from .custom_biomes import world_biomes
    from .low_memory import saved_worker_policy
    from .markets import world_goods
    from .names import installed_tongues
    from .tongues import specs_from_world_dir
    with world_goods(root), world_biomes(root), saved_worker_policy(root), \
            installed_tongues(specs_from_world_dir(root)):
        return call(root, *args)


def _drift_table():
    from .dune_fields import _drift_table as table
    return table()


def _ready():
    return None


class Readers:
    def __init__(self, count, revision):
        import multiprocessing
        self.count = count
        #: Whether the background publication has them (and closes them).
        self.kept = False
        self._lanes = []
        try:
            for index in range(count):
                self._lanes.append(ProcessPoolExecutor(
                    max_workers=1, mp_context=multiprocessing.get_context("spawn"),
                    initializer=_prepare, initargs=(revision,)))
                # Asking starts it. One works out the dunes' drift table
                # meanwhile (world/dune_fields.py), for whichever reads sand.
                job = self._lanes[-1].submit(_ready if index else _drift_table)
                if not index:
                    self._table = job
        except BaseException:
            self.close()
            raise

    def drift_table(self):
        """The dunes' table, or None when it is to be worked out again."""
        return result_or(self._table, lambda: None)

    def submit(self, lane: str, module: str, function: str, root, *args) -> Optional[Future]:
        """``world.<module>.<function>(root, *args)`` on a lane, or
        ``function(*args)`` for a ``root`` of None.

        The arguments are taken as they stand now: the executor pickles a
        call on a thread of its own, later, while the build goes on writing
        in the lore it was handed."""
        lanes = self._lanes
        if not lanes:
            return None
        args = pickle.dumps(args, protocol=pickle.HIGHEST_PROTOCOL)
        try:
            return lanes[LANES.index(lane) % len(lanes)].submit(
                _call, module, function, None if root is None else str(root), args)
        except (OSError, RuntimeError):
            return None

    def close(self) -> None:
        """Wait for the calls in hand; the ones not begun never run."""
        lanes, self._lanes = self._lanes, []
        for lane in lanes:
            lane.shutdown(wait=False, cancel_futures=True)
        for lane in lanes:
            lane.shutdown(wait=True)


def result_or(future: Optional[Future], here: Callable[[], Any], *, check=None) -> Any:
    """The reader's answer, or ``here()`` when the reader itself was lost.

    An error the work raised is raised: doing it again would only repeat it.
    ``check`` is asked while it waits, for a build the author may stop.
    """
    if future is not None:
        while check is not None and not futures_wait((future,), timeout=0.2).done:
            check()
        try:
            return future.result()
        except (BrokenProcessPool, CancelledError):
            pass
    return here()


_scope: ContextVar[Optional[list]] = ContextVar("publication_readers", default=None)


@contextmanager
def scope():
    """Whatever ends the build, its readers are closed when this ends,
    except those handed to the background publication."""
    held: list = []
    token = _scope.set(held)
    try:
        yield
    finally:
        _scope.reset(token)
        for readers in held:
            if not readers.kept:
                readers.close()


def start(cells: int, build_bytes: int = 0) -> Optional[Readers]:
    """Readers for this build, or None where they would not pay or fit.

    They start before the ground is solved, so the memory free then is also
    what the build itself still has to grow into: ``build_bytes`` is its
    whole peak, and only what is left beside that is theirs."""
    from .generation_performance import artwork_workers, build_cores, current_limit
    from .render_cache import app_revision
    held = _scope.get()
    if held is None or current_limit() <= 1:
        return None
    # The build keeps a core for itself and one for its own side work.
    count = min(len(LANES), (build_cores() - 1) // 2)
    if count < 1:
        return None
    room = READER_BYTES + int(cells) * READER_BYTES_PER_CELL
    # The build's own share is counted with them: two admitted is one reader.
    from .process_memory import current_rss_bytes
    growth = max(0, int(build_bytes) - current_rss_bytes() - room)
    count = min(count, artwork_workers(count + 1, room, growth) - 1)
    if count < 1:
        return None
    try:
        readers = Readers(count, app_revision())
    except (OSError, RuntimeError, ValueError):
        return None
    held.append(readers)
    return readers
