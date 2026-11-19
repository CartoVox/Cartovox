"""Draw independent publication products in memory-admitted worker processes."""
from __future__ import annotations

from collections import deque
from concurrent.futures import ProcessPoolExecutor
from concurrent.futures.process import BrokenProcessPool
import multiprocessing
import pickle

from . import generation_performance

#: Interpreter, numpy, plotting fonts and one active figure. Field arrays and
#: the immutable queued copy grow with the grid. The city drawing, if enabled,
#: is reserved separately; it includes two high-resolution sheet writers.
WORKER_BYTES = 160 * 1024**2
WORKER_BYTES_PER_CELL = 600
_GRID = None


def _start(grid, biome_specs):
    global _GRID
    from .custom_biomes import install
    install(biome_specs)
    _GRID = grid


def _draw(grid, payload):
    from . import render
    from .allocator import release_freed_blocks
    name, density, args, kwargs = pickle.loads(payload)
    with render.figure_density(density):
        getattr(render, name)(grid, *args, **kwargs)
    release_freed_blocks()


def _draw_map(payload):
    _draw(_GRID, payload)


def _draw_cities(world_dir, kwargs):
    from .city_plans import build_city_plans
    lines = []
    result = build_city_plans(world_dir, **kwargs, log=lines.append)
    return result, lines


class MapWorker:
    """Dispatch maps and the city sheets. Join before recording their files.

    The parent keeps at most two pending map snapshots per worker, so a
    slow figure cannot leave copies of every field in the publication queued.
    A process failure replays the affected product using its original inputs.
    """

    def __init__(self, grid, *, log=lambda _line: None, city_room=0, biome_specs=None):
        self.grid = grid
        self.log = log
        self.pool = None
        self.jobs = deque()
        self.error = None
        from .render import _FIGURE_DENSITY
        density = max(1, _FIGURE_DENSITY.get())
        # Extra figure pixels, including the Agg buffer and encoder copies.
        room = (WORKER_BYTES + 32 * 1024**2 * (density*density - 1)
                + WORKER_BYTES_PER_CELL * int(grid.w) * int(grid.h))
        self.workers = generation_performance.publication_workers(room, city_room)
        if self.workers > 1:
            from .custom_biomes import active
            specs = active() if biome_specs is None else biome_specs
            try:
                self.pool = ProcessPoolExecutor(
                    max_workers=self.workers, mp_context=multiprocessing.get_context("spawn"),
                    initializer=_start, initargs=(grid, specs))
            except (OSError, RuntimeError, ValueError) as exc:
                self.log(f"  publication runs in place: no workers could start ({exc})")

    def cities(self, world_dir, **kwargs):
        if self.pool is not None:
            try:
                future = self.pool.submit(_draw_cities, world_dir, kwargs)
            except (OSError, RuntimeError) as exc:
                self.log(f"  drawing city plans in place ({exc})")
            else:
                def wait():
                    try:
                        result, lines = future.result()
                    except BrokenProcessPool:
                        result, lines = _draw_cities(world_dir, kwargs)
                    for line in lines:
                        self.log(line)
                    return result
                return wait
        result, lines = _draw_cities(world_dir, kwargs)
        for line in lines:
            self.log(line)
        return lambda: result

    def draw(self, name, *args, **kwargs):
        from . import render
        density = render._FIGURE_DENSITY.get()
        if self.pool is None:
            with render.figure_density(density):
                getattr(render, name)(self.grid, *args, **kwargs)
            from .allocator import release_freed_blocks
            release_freed_blocks()
            return
        payload = pickle.dumps((name, density, args, kwargs), protocol=pickle.HIGHEST_PROTOCOL)
        if len(self.jobs) >= 2*self.workers:
            self._finish_one()
        try:
            self.jobs.append((payload, self.pool.submit(_draw_map, payload)))
        except (OSError, RuntimeError) as exc:
            self.log(f"  drawing data maps in place ({exc})")
            self.wait()
            _draw(self.grid, payload)

    def _finish_one(self):
        payload, future = self.jobs.popleft()
        try:
            try:
                future.result()
            except BrokenProcessPool:
                _draw(self.grid, payload)
        except Exception as exc:
            if self.error is None:
                self.error = exc

    def wait(self):
        try:
            while self.jobs:
                self._finish_one()
        finally:
            if self.pool is not None:
                self.pool.shutdown(wait=True)
                self.pool = None
        error, self.error = self.error, None
        if error is not None:
            raise error
