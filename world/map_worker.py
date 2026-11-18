"""The data maps drawn in a worker process, beside the rest of a publication.

Every analytical sheet (world/render.py) is a matplotlib figure, and drawing
one holds the interpreter for nearly all of its ~0.15 s at Quick: drawn on a
thread beside the names, goods and Compendium they only took turns with
them. A process of its own draws them at the same time. It runs the same
render code on the same arrays, so each sheet is the same file to the byte
as one drawn in place.

:class:`MapWorker` takes the sheets the publication would draw in place
(``draw``) and hands back their errors when waited on. A run held to one
worker (Low memory), a machine without the room for a second process, and a
worker that could not start draw in place, in turn, exactly as before.
"""

from __future__ import annotations

from typing import Any, Callable, List, Optional

#: What the worker holds besides the sheets' fields: the interpreter, numpy
#: and matplotlib (89 MB when started, measured) and one figure's planes.
WORKER_BYTES = 128 * 1024 ** 2
#: And for each cell of the grid: the fields of the sheets waiting to be
#: drawn (about 150 bytes a cell at Quick), held here and in the worker.
WORKER_BYTES_PER_CELL = 600

# The worker's grid, handed over once, as its first task.
_GRID = None


def _start(payload: bytes) -> None:
    global _GRID
    import pickle
    from . import render  # noqa: F401 - imported before the first sheet asks
    _GRID = pickle.loads(payload)


def _draw(payload: bytes) -> None:
    import pickle
    from . import render
    name, density, args, kwargs = pickle.loads(payload)
    with render.figure_density(density):
        getattr(render, name)(_GRID, *args, **kwargs)


class MapWorker:
    """Sheets drawn in one worker process, in the order they are asked for.

    ``draw(name, *args, **kwargs)`` draws ``render.<name>(grid, *args,
    **kwargs)``, on the worker when there is one, else at once. ``wait``
    returns once every sheet is on disk and raises the first sheet's error.
    """

    def __init__(self, grid, *, log: Callable[[str], None] = lambda _line: None):
        self.grid = grid
        self.log = log
        self.pool = None
        self.jobs: List[Any] = []
        from .generation_performance import artwork_workers, current_limit
        room = WORKER_BYTES + WORKER_BYTES_PER_CELL * int(grid.w) * int(grid.h)
        if current_limit() <= 1 or artwork_workers(2, room) < 2:
            return
        import multiprocessing
        from concurrent.futures import ProcessPoolExecutor
        import pickle
        try:
            self.pool = ProcessPoolExecutor(
                max_workers=1, mp_context=multiprocessing.get_context("spawn"))
            # Started now, so it has imported matplotlib before the first
            # sheet. The grid goes as a task, not with the process: a
            # process's arguments are written before it starts, and this
            # thread waited for the new interpreter to read them.
            self.jobs.append((None, self.pool.submit(
                _start, pickle.dumps(grid, protocol=pickle.HIGHEST_PROTOCOL))))
        except (OSError, RuntimeError, ValueError) as exc:
            self.log(f"  the data maps are drawn in turn: no worker could start ({exc})")
            self.pool = None

    def draw(self, name: str, *args, **kwargs) -> None:
        from . import render
        density = render._FIGURE_DENSITY.get()
        if self.pool is not None:
            import pickle
            # Taken now: the arrays as they are when the sheet is asked for,
            # whatever the build does with them while it waits its turn.
            payload = pickle.dumps((name, density, args, kwargs), protocol=pickle.HIGHEST_PROTOCOL)
            try:
                self.jobs.append((payload, self.pool.submit(_draw, payload)))
                return
            except RuntimeError as exc:  # a broken pool takes no more work
                self.log(f"  the data maps are drawn in turn: the worker stopped ({exc})")
                self._close()
        _draw_here(self.grid, name, density, args, kwargs)

    def wait(self) -> None:
        from concurrent.futures.process import BrokenProcessPool
        jobs, self.jobs = self.jobs, []
        error: Optional[BaseException] = None
        try:
            for payload, future in jobs:
                try:
                    future.result()
                except BrokenProcessPool:
                    if payload is None:
                        continue
                    # The worker died under the sheet (killed, or out of
                    # memory): it and those after it are drawn here.
                    import pickle
                    _draw_here(self.grid, *pickle.loads(payload))
                except BaseException as exc:  # noqa: BLE001 - the first error is the build's
                    if error is None:
                        error = exc
        finally:
            self._close()
        if error is not None:
            raise error

    def _close(self) -> None:
        if self.pool is not None:
            self.pool.shutdown(wait=True, cancel_futures=True)
            self.pool = None


def _draw_here(grid, name: str, density: int, args, kwargs) -> None:
    from . import render
    with render.figure_density(density):
        getattr(render, name)(grid, *args, **kwargs)
    from .allocator import release_freed_blocks
    release_freed_blocks()
