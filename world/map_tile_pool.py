"""Draw the World map's tiles in worker processes that keep the world warm.

A tile is NumPy and Python work for 0.15 s (an M5) to 0.45 s (a 24-core
Windows laptop). Drawn on the server's threads, the interpreter lock let six
at once run only 2.6 times as fast as one, on 24 cores (GPU1, 6 Dec 2026).
Here each tile is drawn by ``map_tiles._draw_into`` in one of a pool of
worker processes, each holding the open world's tile source, so a zoom's
tiles are drawn side by side on as many cores as the machine can spare. The
drawing is the same function on the same inputs: the same bytes.

The pool:

* is enabled by the server only (:func:`enable`); scripts and tests that
  call ``render_tile`` draw in their own process as before;
* is started for a world when it is opened or its build finishes
  (:func:`target`): one worker prepares the source. Every worker maps the
  same read-only planes, keeping only drawing state and small arrays private;
* draws, on workers the author's tiles leave idle, the tiles they are most
  likely to ask for next (:meth:`TilePool.observe`): the opening view's
  levels, then around and under what was last asked for. An author's tile
  always goes first, and a slot is always left for one;
* winds down when the server has asked for no tile a while, before a build
  (world/jobs.py), and on exit; and draws in the server's own process if a
  worker cannot start or dies (``BrokenProcessPool``), so a tile is never
  refused for the pool's sake.

``CARTOVOX_MAP_WORKERS`` caps the worker count (0: no pool), for measuring.
"""
from __future__ import annotations

import atexit
from collections import OrderedDict, deque
import json
import math
import os
import pickle
import tempfile
import threading
import time
import traceback
import zipfile
from typing import Any, Callable, Optional

ENV = "CARTOVOX_MAP_WORKERS"
#: The most workers: past a dozen a view's tiles are drawn faster than the
#: browser asks for them.
MAX_WORKERS = 12
#: Cores left to the server's own threads and the page.
SPARE_CORES = 2
#: One worker's memory: the interpreter and the map stack, then the source
#: and a tile's working planes, which grow with the world's cells. Measured
#: on a 1440 x 720 world: 470 MB with its source loaded, 670 to 775 MB at
#: the peak of a relief tile (macOS, 7 Dec 2026).
WORKER_BYTES = 160 * 1024**2
WORKER_BYTES_PER_CELL = 560
#: The most of the memory installed the workers hold: they stay while a
#: world is open, not for one build (whose workers may take half). 11
#: workers of a 1440 x 720 world on a 34 GB laptop, 5 on 16 GB.
TOTAL_SHARE = 0.25
#: The pool winds down after this long without a tile asked for.
IDLE_STOP_S = 20 * 60.0
#: The longest a tile waits for the world's source to be prepared before
#: it is drawn anyway (the worker then loads the source itself).
PREPARE_WAIT_S = 180.0
#: How long the workers of a preparation wait for each other.
GATHER_S = 60.0
#: The most tiles drawn ahead of one view (a level and its choices): about
#: half the world's tile cache (map_tiles.CACHE_BYTES) at a relief tile's
#: size, so tiles drawn ahead never push out what is on screen.
WARM_TILES = 160
#: The most on a pool of up to SMALL_POOL workers (a four-core laptop's):
#: a hundred and sixty tiles kept a processor of the four drawing long
#: after every open, zoom and pan, against the page and the battery. The
#: rest of the view, the ring a pan brings in and the middle of the next
#: level are the first forty-eight.
SMALL_POOL = 3
SMALL_WARM_TILES = 48
#: The levels drawn ahead of a world's opening view, whose level depends
#: on the window and the screen (web/map-tiles.js ``visibleTiles``).
OPENING_LEVELS = (1, 2, 3)
#: The levels whose rivers each worker chooses as it loads the world: the
#: opening view's and the first zooms in.
PRIMED_LEVELS = (0, 1, 2, 3, 4, 5)
#: How many of the latest tiles asked for say where the author is looking.
RECENT_TILES = 48
#: What a drawing may raise to the request that asked for it (the tile
#: route answers each); anything else is drawn again in the server.
TILE_ERRORS = (OSError, ValueError, KeyError, TypeError, EOFError, zipfile.BadZipFile)
#: After this many broken pools in a session, tiles are drawn in the server.
MAX_BREAKS = 3
#: A tile of another world than the workers hold takes them over only once
#: the author has asked for none of their world's this long; until then it
#: is drawn in the server (an export of another world beside the open one).
TAKE_OVER_AFTER_S = 10.0


# ---------------------------------------------------------------------------
# In the worker processes
# ---------------------------------------------------------------------------

_GATHERED = None


def _worker_start(gathered, app_revision: Optional[str] = None) -> None:
    global _GATHERED
    _GATHERED = gathered
    if app_revision:
        # Tiles are checked against the server's revision; drawn here under
        # one of this process's own, they never matched it once the
        # renderer code changed after the server started
        # (render_cache.adopt_app_revision).
        from .render_cache import adopt_app_revision
        adopt_app_revision(app_revision)
    from .power_throttling import keep_full_speed
    keep_full_speed()
    _leave_with_the_server()


def _leave_with_the_server() -> None:
    """End this worker when the server that started it ends, however it
    ends. An idle worker waits on its task queue, which it holds both ends
    of, so a server that was killed (the window insisting, a crash) left
    its workers running for good, holding a world each and, on Windows,
    the installation's files."""
    import multiprocessing
    parent = multiprocessing.parent_process()
    if parent is None:
        return

    def watch() -> None:
        from multiprocessing.connection import wait
        try:
            wait([parent.sentinel])
        except Exception:  # noqa: BLE001 - nothing left to watch: leave too
            pass
        os._exit(0)

    threading.Thread(target=watch, name="cartovox-map-worker-lifeline", daemon=True).start()


class WorkerFailed(RuntimeError):
    """A drawing failed in a worker in a way the tile route does not answer:
    the server draws the tile again itself."""


def _carried(exc: BaseException) -> BaseException:
    """``exc`` as it can cross back to the server: an error the tile route
    answers, if it pickles, else :class:`WorkerFailed`."""
    if isinstance(exc, TILE_ERRORS):
        try:
            pickle.loads(pickle.dumps(exc))
            return exc
        except Exception:  # noqa: BLE001 - a class that will not cross
            return OSError(str(exc))
    return WorkerFailed("".join(traceback.format_exception(exc))[-4000:])


def _worker_draw(*plans) -> int:
    """Draw each plan's tile into its files (``map_tiles.draw_planned``).
    Several are one place in several views: the second view reuses the
    ground the first sampled, which this worker still holds."""
    try:
        from . import map_tiles
        for plan in plans:
            if not plan.drawn():
                map_tiles.draw_planned(plan)
    except BaseException as exc:  # noqa: BLE001 - handed back, see _carried
        raise _carried(exc) from None
    return os.getpid()


def _worker_prepare(world_dir: str, gather: Optional[int], shared=None) -> int:
    """Load ``world_dir``'s tile source in this worker; with ``gather``, then
    wait until that many preparations have begun, so each worker of the
    pool takes exactly one."""
    try:
        from . import map_tiles
        if shared is not None:
            from .shared_tile_source import install
            install(*shared)
        else:
            map_tiles.warm_source(world_dir, PRIMED_LEVELS)
    except BaseException as exc:  # noqa: BLE001
        raise _carried(exc) from None
    finally:
        if gather is not None and _GATHERED is not None:
            with _GATHERED.get_lock():
                _GATHERED.value += 1
            deadline = time.monotonic() + GATHER_S
            while _GATHERED.value < gather and time.monotonic() < deadline:
                time.sleep(0.01)
    return os.getpid()


# ---------------------------------------------------------------------------
# Sizing
# ---------------------------------------------------------------------------

def worker_bytes(cells: int) -> int:
    return WORKER_BYTES + WORKER_BYTES_PER_CELL * max(0, int(cells))


def pool_size(cells: int, *, cpus: int, available: int, total: int,
              allowance: int = 0, setting: str = "") -> int:
    """Workers for a world of ``cells``: the cores less :data:`SPARE_CORES`,
    at most :data:`MAX_WORKERS`, and what memory holds at
    :func:`worker_bytes` each (the memory available less a reserve, at most
    :data:`TOTAL_SHARE` of what is installed, and within Settings'
    allowance). 0 for no pool: fewer than two workers would draw no faster
    than the server."""
    wanted = min(MAX_WORKERS, int(cpus) - SPARE_CORES)
    if setting.strip():
        try:
            wanted = min(wanted, int(setting))
        except ValueError:
            pass
    from .generation_performance import reserve_bytes
    if wanted < 2 or available <= 0:
        return 0
    spare = max(0, int(available) - reserve_bytes(available, total))
    if total > 0:
        spare = min(spare, int(TOTAL_SHARE * int(total)))
    if allowance > 0:
        spare = min(spare, int(allowance))
    count = min(wanted, spare // worker_bytes(cells))
    return int(count) if count >= 2 else 0


def _cells(world_dir: str) -> int:
    from .manifest import read_json
    config = read_json(os.path.join(world_dir, "world_config.json"), {}) or {}
    try:
        return int(config.get("width") or 0) * int(config.get("height") or 0)
    except (TypeError, ValueError):
        return 0


def machine_pool_size(world_dir: str, held: int = 0) -> int:
    """:func:`pool_size` on this machine now; ``held`` is memory the pool's
    current workers hold, which a new pool would replace."""
    setting = os.environ.get(ENV, "")
    from .low_memory import PROFILE, saved_profile
    try:
        if saved_profile(world_dir) == PROFILE:
            return 0
    except Exception:  # noqa: BLE001 - read as an ordinary world
        pass
    # Not beside a build that holds the memory gate: it wants the memory. One
    # whose map is ready and only writes the library is past its peak, and
    # that map is the one being read: a Full world's tiles were drawn in the
    # server for two minutes after its build, 30 to 50 s to a zoom on four
    # cores.
    from .jobs import MEMORY_GATE, REGISTRY
    if MEMORY_GATE.occupant() is not None and not REGISTRY.only_publishing():
        return 0
    from .performance import allowance_bytes, usable_cpus
    from .plate_memory import machine_memory
    available, total = machine_memory()
    from .generation_performance import physical_cores
    return pool_size(_cells(world_dir), cpus=min(physical_cores(), usable_cpus()),
                     available=available + held, total=total, allowance=allowance_bytes(),
                     setting=setting)


# ---------------------------------------------------------------------------
# In the server
# ---------------------------------------------------------------------------

def _source_revision(world: str) -> Optional[str]:
    """What the workers' sources of ``world`` are drawn from now."""
    try:
        from .map_tiles import revision
        return revision(world)
    except Exception:  # noqa: BLE001 - unreadable now: the tile says why
        return None


def _neighbours(columns, rows, x, y):
    for dy in (-1, 0, 1):
        for dx in (-1, 0, 1):
            if (dx or dy) and 0 <= y + dy < rows:
                yield ((x + dx) % columns, y + dy)


class TilePool:
    """The worker processes, a queue in front of them that lets the
    author's tiles past the ones drawn ahead, and the drawing ahead."""

    def __init__(self, *, size_for: Callable[[str, int], int] = machine_pool_size,
                 executor_for: Optional[Callable[[int, Any], Any]] = None,
                 idle_stop_s: float = IDLE_STOP_S, log: Callable[[str], None] = print):
        self._size_for = size_for
        self._executor_for = executor_for or self._spawn_executor
        self.idle_stop_s = float(idle_stop_s)
        #: Whether idle workers draw ahead (off only to measure the drawing).
        self.warm_ahead = True
        self._log = log
        self._cond = threading.Condition()
        self._executor = None
        self._size = 0
        self._held = 0
        self._gathered = None
        self._busy = 0
        self._waiting: deque = deque()
        self._breaks = 0
        self._closed = False
        self._world: Optional[str] = None
        self._revision: Optional[str] = None
        self._generation = 0
        self._ready = threading.Event()
        self._ready.set()
        self._preparing = threading.Lock()
        # Drawing ahead: the opening view's tiles, then the view last asked for.
        self._seed: list = []
        self._view: Optional[dict] = None
        self._tried: set = set()
        self._warmed = 0
        self._ahead_done = True
        self._last_use = time.monotonic()
        self._world_used = 0.0
        self._asked = float("-inf")
        self._thread: Optional[threading.Thread] = None
        self.stats = {"drawn": 0, "warmed": 0, "here": 0, "breaks": 0}

    # -- the executor ------------------------------------------------------

    @staticmethod
    def _spawn_executor(size: int, gathered):
        import multiprocessing
        from concurrent.futures import ProcessPoolExecutor
        from .render_cache import app_revision
        context = multiprocessing.get_context("spawn")
        return ProcessPoolExecutor(max_workers=size, mp_context=context,
                                   initializer=_worker_start,
                                   initargs=(gathered, app_revision()))

    def _counter(self):
        try:
            import multiprocessing
            return multiprocessing.get_context("spawn").Value("i", 0)
        except (OSError, ValueError, RuntimeError):
            return None

    def _ensure(self, world: str):
        """The executor, started for ``world`` if there is none (call with
        the condition held); None when tiles are drawn in the server."""
        if self._closed or self._breaks >= MAX_BREAKS:
            return None
        if self._executor is not None:
            return self._executor
        try:
            size = int(self._size_for(world, 0))
        except Exception:  # noqa: BLE001 - sizing failed: draw here
            size = 0
        if size < 1:
            return None
        gathered = self._counter()
        try:
            self._executor = self._executor_for(size, gathered)
        except (OSError, RuntimeError, ValueError) as exc:
            self._log(f"[map] tiles are drawn in the server: no workers could start ({exc})")
            self._breaks = MAX_BREAKS
            return None
        self._size, self._gathered = size, gathered
        self._held = size * worker_bytes(_cells(world)) if os.path.isdir(world) else 0
        self._start_thread()
        return self._executor

    def _start_thread(self):
        if self._thread is None:
            self._thread = threading.Thread(target=self._run, name="cartovox-map-workers",
                                            daemon=True)
            self._thread.start()

    def _stop_executor(self, executor) -> None:
        """Wind ``executor`` down without waiting (condition held)."""
        if executor is None:
            return
        if self._executor is executor:
            self._executor = None
            self._size = self._held = 0
            self._world = None
            self._seed, self._view = [], None
            self._ready.set()
        try:
            executor.shutdown(wait=False, cancel_futures=True)
        except Exception:  # noqa: BLE001 - it is going anyway
            pass
        self._cond.notify_all()

    def _broke(self, executor, exc: BaseException) -> None:
        with self._cond:
            if self._executor is executor:
                self._breaks += 1
                self.stats["breaks"] += 1
                self._log(f"[map] a map worker stopped ({exc}); its tiles are drawn again")
            self._stop_executor(executor)

    @property
    def size(self) -> int:
        return self._size

    def held_bytes(self) -> int:
        """What the workers hold, as estimated when they started."""
        return self._held if self._executor is not None else 0

    def stop(self) -> None:
        """Wind the workers down; the next open or tile starts them again."""
        with self._cond:
            self._stop_executor(self._executor)

    def close(self) -> None:
        with self._cond:
            self._closed = True
            self._stop_executor(self._executor)

    # -- a world -----------------------------------------------------------

    def target(self, world_dir: str) -> bool:
        """Keep ``world_dir`` warm: start the workers if needed, have them
        load its source, then draw its opening view's tiles ahead. Whether
        there are workers for it. Again for the same world once its saved
        fields have changed (an edit, a rebuild)."""
        world = os.path.realpath(world_dir)
        if not os.path.isfile(os.path.join(world, "world_data.npz")):
            return False
        revision = _source_revision(world)
        with self._cond:
            self._last_use = time.monotonic()
            if self._closed:
                return False
            if (self._world == world and self._executor is not None
                    and self._revision == revision):
                return True
            if self._executor is not None and self._world != world:
                # A larger world may want fewer workers than this pool has.
                try:
                    size = int(self._size_for(world, self._held))
                except Exception:  # noqa: BLE001
                    size = 0
                if size < self._size:
                    self._stop_executor(self._executor)
            executor = self._ensure(world)
            if executor is None:
                return False
            self._world, self._revision = world, revision
            self._world_used = time.monotonic()
            self._generation += 1
            self._seed = self._opening_tiles(world)[:self._warm_limit()]
            self._ahead_done = False
            self._view, self._tried, self._warmed = None, set(), 0
            ready = self._ready = threading.Event()
            # Nothing is drawn ahead until every worker has the source.
            size = self._size
            self._busy += size
        threading.Thread(target=self._prepare, args=(executor, world, size, ready),
                         name="cartovox-map-workers-prepare", daemon=True).start()
        return True

    def wait_ready(self, timeout: Optional[float] = None) -> bool:
        return self._ready.wait(timeout)

    def settle(self, limit: float = 120.0) -> bool:
        """Wait until the workers are loaded and nothing is being drawn or
        left to draw ahead (for measuring and tests); whether that came."""
        deadline = time.monotonic() + limit
        with self._cond:
            while True:
                if (self._ready.is_set() and self._busy == 0 and not self._waiting
                        and (self._ahead_done or not self.warm_ahead or self._executor is None)):
                    return True
                left = deadline - time.monotonic()
                if left <= 0:
                    return False
                self._cond.wait(min(left, 0.5))

    def _prepare(self, executor, world: str, size: int, ready: threading.Event) -> None:
        from concurrent.futures.process import BrokenProcessPool
        try:
            with self._preparing:
                self.stats["shared_bytes"] = 0
                if size > 1 and self._executor_for is self._spawn_executor and self._gathered is not None:
                    try:
                        from .shared_tile_source import write
                        with tempfile.NamedTemporaryFile(prefix="cartovox-tiles-") as file:
                            snapshot = executor.submit(write, world, PRIMED_LEVELS, file.name).result()
                            if snapshot is not None:
                                self._load_all(executor, world, size, (file.name, snapshot))
                                self.stats["shared_bytes"] = os.fstat(file.fileno()).st_size
                                return
                    except BrokenProcessPool:
                        raise
                    except Exception as exc:
                        # E.g. the temporary volume is full. Keep tiles available.
                        self._log(f"[map] loading independent tile sources: {exc}")
                from .map_tiles import source_parts_held
                from .flat_library import is_flat_world
                if not is_flat_world(world) and not source_parts_held(world):
                    # One worker makes the drawn parts (8 s of a Full world
                    # after an update); the rest read them back.
                    executor.submit(_worker_prepare, world, None).result()
                self._load_all(executor, world, size)
        except BrokenProcessPool as exc:
            self._broke(executor, exc)
        except Exception as exc:  # noqa: BLE001 - each tile loads the source itself
            self._log(f"[map] the map workers could not load the world ahead: {exc}")
        finally:
            with self._cond:
                self._busy -= size
                ready.set()
                self._cond.notify_all()

    def _load_all(self, executor, world, size, shared=None):
        gathered = self._gathered
        target = gathered.value + size if gathered is not None else None
        futures = [executor.submit(_worker_prepare, world, target, shared)
                   for _ in range(size)]
        for future in futures:
            future.result()

    def _opening_tiles(self, world: str) -> list:
        """The tiles of the relief's opening levels, centre out, in the
        world's projection: drawn ahead before the page asks."""
        try:
            from .presentation import load_presentation
            from .flat_library import is_flat_world
            from .flat_relief_tiles import level_offsets
            from .map_tiles import tile_counts
            flat = is_flat_world(world)
            offsets = level_offsets(world) if flat else (1, 0)
            projection = "equirectangular" if flat else load_presentation(world)["projection"]
        except Exception:  # noqa: BLE001
            return []
        asked = dict(include=None, rivers=None, lakes=None, graticule=None,
                     projection=projection, variant=None, palette=None, season=None)
        tiles = []
        for level in OPENING_LEVELS:
            columns, rows = tile_counts(level, offsets)
            row = sorted(((x, y) for x in range(columns) for y in range(rows)),
                         key=lambda t: (t[0] + 0.5 - columns / 2) ** 2 + (t[1] + 0.5 - rows / 2) ** 2)
            tiles.extend((world, "flat_relief" if flat else "relief", asked, None, level, x, y) for x, y in row)
        return tiles[:WARM_TILES]

    # -- the author's tiles --------------------------------------------------

    def observe(self, plan, asked: dict) -> None:
        """A tile the author asked for: where they are looking now."""
        try:
            world = os.path.realpath(plan.world_dir)
            key = (world, plan.view, json.dumps(asked, sort_keys=True, default=list),
                   plan.stamp, plan.level)
            with self._cond:
                self._last_use = self._asked = time.monotonic()
                if self._world != world:
                    return
                self._world_used = self._last_use
                self._seed = []
                if self._view is None or self._view["key"] != key:
                    self._view = {"key": key, "world": world, "view": plan.view,
                                  "asked": dict(asked), "stamp": plan.stamp,
                                  "level": plan.level, "offsets": plan.offsets, "recent": OrderedDict()}
                    self._tried, self._warmed = set(), 0
                recent = self._view["recent"]
                if (plan.x, plan.y) not in recent:
                    # Each tile asked for lets a few more be drawn ahead.
                    self._warmed = max(0, self._warmed - 4)
                recent[(plan.x, plan.y)] = True
                recent.move_to_end((plan.x, plan.y))
                while len(recent) > RECENT_TILES:
                    recent.popitem(last=False)
                self._tried.add((plan.level, plan.x, plan.y))
                self._ahead_done = False
                self._cond.notify_all()
        except Exception:  # noqa: BLE001 - never in a tile's way
            pass

    def asked_lately(self, seconds: float) -> bool:
        """Whether the page has asked for a tile in the last ``seconds``."""
        with self._cond:
            return time.monotonic() - self._asked < seconds

    def draw(self, *plans) -> bool:
        """Draw the plans' tiles, all of one world, on one worker; False
        when they were not (no workers, or they stopped), and the caller
        draws them itself. Errors the tile route answers come back as
        raised."""
        from concurrent.futures.process import BrokenProcessPool
        world = os.path.realpath(plans[0].world_dir)
        with self._cond:
            self._last_use = time.monotonic()
            if self._closed or self._breaks >= MAX_BREAKS:
                return False
            known = self._world == world and self._executor is not None
            if (not known and self._executor is not None
                    and time.monotonic() - self._world_used < TAKE_OVER_AFTER_S):
                return False
            prepared = self._revision
        # A world whose fields changed is prepared again, as at its open: the
        # drawn parts made once, not by every worker at the same time.
        if not (known and _source_revision(world) == prepared) and not self.target(world):
            return False
        # The source is being loaded: one worker loading it is as long a wait.
        self._ready.wait(PREPARE_WAIT_S)
        ticket = object()
        with self._cond:
            self._waiting.append(ticket)
            try:
                while not (self._waiting[0] is ticket and self._busy < max(1, self._size)):
                    if self._executor is None:
                        return False
                    self._cond.wait(1.0)
                executor = self._executor
                if executor is None:
                    return False
                self._busy += 1
            finally:
                self._waiting.remove(ticket)
                self._cond.notify_all()
        try:
            future = executor.submit(_worker_draw, *plans)
            future.result()
        except BrokenProcessPool as exc:
            self._broke(executor, exc)
            return self._here()
        except TILE_ERRORS:
            raise
        except Exception:  # noqa: BLE001 - shut down, cancelled, failed: draw here
            return self._here()
        finally:
            with self._cond:
                self._busy -= 1
                self._cond.notify_all()
        with self._cond:
            self.stats["drawn"] += len(plans)
        return True

    def _here(self) -> bool:
        with self._cond:
            self.stats["here"] += 1
        return False

    # -- drawing ahead -----------------------------------------------------

    def _warm_slots(self) -> int:
        # Speculative tiles share the desktop with the editor, GPU driver and
        # other world reads. Only requested tiles should occupy a large pool.
        return max(1, min(2, self._size - 1))

    def _warm_limit(self) -> int:
        return SMALL_WARM_TILES if self._size <= SMALL_POOL else WARM_TILES

    def _can_warm(self) -> bool:
        return (self.warm_ahead and self._executor is not None and self._ready.is_set()
                and not self._waiting and self._busy < self._warm_slots())

    def _next_warm(self):
        """The next tile to draw ahead, or None (condition held)."""
        while self._seed:
            job = self._seed.pop(0)
            if job[0] == self._world:
                return job
        view = self._view
        if view is None or self._warmed >= self._warm_limit():
            return None
        level, recent = view["level"], list(view["recent"])
        if not recent:
            return None
        from .map_tiles import MAX_LEVEL, tile_counts
        columns, rows = tile_counts(level, view["offsets"])
        children = tile_counts(level + 1, view["offsets"])
        nx_child, ny_child = children[0] // columns, children[1] // rows
        cx = sum(x + 0.5 for x, _ in recent) / len(recent)
        cy = sum(y + 0.5 for _, y in recent) / len(recent)
        best = None

        def consider(tier, at, x, y, fx, fy):
            nonlocal best
            if (at, x, y) in self._tried:
                return
            dx = min(abs(fx - cx), columns - abs(fx - cx))
            key = (tier, math.hypot(dx, fy - cy))
            if best is None or key < best[0]:
                best = (key, at, x, y)

        for x, y in recent:
            # The rest of the view being asked for, and the ring a pan
            # brings in, first (the page asks six at a time, row by row);
            # then the level a zoom in asks for.
            for nx, ny in _neighbours(columns, rows, x, y):
                consider(0, level, nx, ny, nx + 0.5, ny + 0.5)
            if level + 1 <= MAX_LEVEL:
                for i in range(nx_child):
                    for j in range(ny_child):
                        consider(1, level + 1, nx_child * x + i, ny_child * y + j,
                                 x + (i + 0.5) / nx_child, y + (j + 0.5) / ny_child)
        if best is None:
            return None
        _d, at, x, y = best
        self._tried.add((at, x, y))
        return (view["world"], view["view"], view["asked"], view["stamp"], at, x, y)

    def _run(self) -> None:
        """Draw ahead on the workers the author's tiles leave idle; wind the
        pool down once it has been idle :attr:`idle_stop_s`."""
        while True:
            with self._cond:
                job = None
                while job is None:
                    if self._closed:
                        self._thread = None
                        return
                    if (self._executor is not None and self._busy == 0 and not self._waiting
                            and time.monotonic() - self._last_use > self.idle_stop_s):
                        self._stop_executor(self._executor)
                    if self._executor is None:
                        self._thread = None
                        return
                    if self._can_warm():
                        job = self._next_warm()
                        if job is not None:
                            generation = self._generation
                            break
                        if not self._ahead_done:
                            self._ahead_done = True
                            self._cond.notify_all()
                    self._cond.wait(5.0)
            self._warm(job, generation)

    def _warm(self, job, generation: int) -> None:
        from . import map_tiles
        world, view, asked, stamp, level, x, y = job
        try:
            plan = map_tiles.tile_plan(world, view, level, x, y, expected_revision=stamp, **asked)
        except Exception:  # noqa: BLE001 - the world moved on: nothing to draw ahead
            return
        if plan.drawn():
            return
        drawing = map_tiles.hold_tile(plan)
        if not drawing.acquire(blocking=False):
            # Being drawn for the author already.
            map_tiles.let_go_tile(plan, drawing)
            return
        submitted = False
        try:
            if plan.drawn():
                return
            with self._cond:
                if generation != self._generation or not self._can_warm():
                    with_slot = False
                else:
                    with_slot = True
                    self._busy += 1
                    executor = self._executor
            if not with_slot:
                return
            try:
                future = executor.submit(_worker_draw, plan)
            except Exception:  # noqa: BLE001 - shut down meanwhile
                with self._cond:
                    self._busy -= 1
                    self._cond.notify_all()
                return
            submitted = True
            future.add_done_callback(lambda done: self._warmed_one(done, executor, plan, drawing))
        finally:
            if not submitted:
                drawing.release()
                map_tiles.let_go_tile(plan, drawing)

    def _warmed_one(self, future, executor, plan, drawing) -> None:
        from concurrent.futures.process import BrokenProcessPool
        from . import map_tiles
        drawing.release()
        map_tiles.let_go_tile(plan, drawing)
        failure = None if future.cancelled() else future.exception()
        with self._cond:
            self._busy -= 1
            if failure is None and not future.cancelled():
                self._warmed += 1
                self.stats["warmed"] += 1
            self._cond.notify_all()
        if isinstance(failure, BrokenProcessPool):
            self._broke(executor, failure)


_POOL: Optional[TilePool] = None
_POOL_LOCK = threading.Lock()


def enable(**options) -> TilePool:
    """Draw this process's World-map tiles on worker processes (the server)."""
    global _POOL
    with _POOL_LOCK:
        if _POOL is None:
            _POOL = TilePool(**options)
            atexit.register(_POOL.close)
        return _POOL


def active() -> Optional[TilePool]:
    """The pool, once the server has enabled it."""
    return _POOL


def target(world_dir: str) -> bool:
    """Keep ``world_dir`` warm on the pool (:meth:`TilePool.target`); whether
    there are workers for it. Never raises."""
    try:
        pool = active()
        return pool is not None and pool.target(world_dir)
    except Exception as exc:  # noqa: BLE001 - the first tile loads it itself
        print(f"[map] the world's map was not loaded ahead: {exc}")
        return False


def stop() -> None:
    """Wind the workers down (before a build that wants the memory)."""
    pool = active()
    if pool is not None:
        pool.stop()


def held_bytes() -> int:
    pool = active()
    return pool.held_bytes() if pool is not None else 0
