"""The decision maps' cell searches, compiled, with the Python as the fallback.

The roads, sea lanes and pass bypasses of a build (world/settlement.py)
are A* searches between two cells (``NativeRouter._search`` in
world/transport_routing.py), several hundred a world; the library carries
that search too (``astar``), for the calls without an edge multiplier.

The maritime-accessibility map (world/decision_maps.py) searches every
marine cell of the planet from a port, a Dijkstra search in Python
(world/decision_routing.py ``sailing_cost_surface``), and spreads the
ports' and coasts' reach the same way (``spread_proxy``): seconds before the
map could be shown, most of it the interpreter stepping through some three
million neighbour visits. The compiled library that carries the moisture
transport (native/atlas_transport, built and bundled by
desktop/build/build.py) also carries the two searches, line for line: the
same steps, corner and seam rules, the same double arithmetic in the same
order, Python's min and max, and the bearings of ``TravelGrid.bearing``
taken from a table the Python fills by calling it (tests/test_route_kernel.py).
A compiled search finishes in a fraction of a second and is not stopped
part-way, as the Python can be at its checkpoints.

Absence is never an error: without the library, with one built from older
source, or for any call it refuses (fields that are not float64, for one,
which the Python reads in float32), the Python runs. For measurement:

    ATLAS_ROUTE_KERNEL=0     always search in Python
"""

from __future__ import annotations

import contextlib
import ctypes
import os
import threading
from typing import Any, Optional

import numpy as np

ENV = "ATLAS_ROUTE_KERNEL"

#: ``CVX_ROUTE_VERSION`` in native/atlas_transport/atlas_transport.c.
VERSION = 2

_lock = threading.Lock()
_library: Any = None
_looked = False
_scope = threading.local()


def enabled() -> bool:
    value = os.environ.get(ENV, "").strip().lower()
    return value not in {"0", "false", "no", "off"}


@contextlib.contextmanager
def python_only():
    """This thread's searches in Python for the duration (the reference)."""
    previous = getattr(_scope, "python", False)
    _scope.python = True
    try:
        yield
    finally:
        _scope.python = previous


def _load() -> Any:
    global _library, _looked
    if getattr(_scope, "python", False):
        return None
    if _looked:
        return _library
    with _lock:
        if _looked:
            return _library
        library = None
        try:
            from .transport_kernel import library_path
            path = library_path()
            if path.is_file():
                library = ctypes.CDLL(str(path))
                library.cvx_route_version.restype = ctypes.c_int
                library.cvx_route_version.argtypes = []
                pointer, size, real = ctypes.c_void_p, ctypes.c_int64, ctypes.c_double
                library.cvx_route_spread.restype = ctypes.c_int
                library.cvx_route_spread.argtypes = [
                    size, size, pointer, pointer, real, pointer, pointer, pointer, size,
                    real, real, pointer]
                library.cvx_route_sailing.restype = ctypes.c_int
                library.cvx_route_sailing.argtypes = (
                    [size, size, pointer, pointer, real] + [pointer] * 10 + [size, real,
                     ctypes.c_int, pointer, size] + [pointer] * 4)
                library.cvx_route_astar.restype = ctypes.c_int
                library.cvx_route_astar.argtypes = (
                    [size, size, pointer, pointer, real] + [pointer] * 6
                    + [real, real, size, size, ctypes.c_int, real, pointer, pointer])
                if library.cvx_route_version() != VERSION:
                    library = None
        except (OSError, AttributeError, ValueError, TypeError):
            library = None
        _library = library if enabled() else None
        _looked = True
        return _library


def available() -> bool:
    return _load() is not None


def summary() -> str:
    """One plain line for a log: whether this process searches routes compiled."""
    if not enabled():
        return f"off ({ENV}=0); the Python search runs"
    return "compiled" if available() else "not in the library; the Python search runs"


def _router_planes(router):
    """The router's ground as the kernel reads it, or None."""
    # The cylindrical native ABI closes the row edges. Torus searches use
    # the router's two-axis neighbours until a native ABI describes that join.
    if getattr(router, "wrap_rows", False):
        return None
    mask = np.ascontiguousarray(router.mask, dtype=np.uint8)
    links = router.diagonal_links
    if links is not None:
        links = np.asarray(links)
        if links.shape != router.mask.shape:
            return None
        links = np.ascontiguousarray(links.astype(bool), dtype=np.uint8)
    horizontal = np.ascontiguousarray(router.horizontal, dtype=np.float64)
    diagonal = np.ascontiguousarray(router.diagonal, dtype=np.float64)
    if horizontal.shape != (router.h,) or diagonal.shape != (max(router.h - 1, 0),):
        return None
    return mask, links, float(router.vertical), horizontal, diagonal


def spread(router, distance, seeds, decay_km, limit) -> bool:
    """``spread_proxy``'s search into ``distance`` (float64, flat, the seeds'
    scores already in it) from ``seeds`` in order; False when the kernel
    does not take the call, leaving ``distance`` as it was."""
    library = _load()
    if library is None or not isinstance(distance, np.ndarray) or distance.dtype != np.float64 \
            or not distance.flags.c_contiguous or distance.size != router.mask.size:
        return False
    planes = _router_planes(router)
    if planes is None:
        return False
    mask, links, vertical, horizontal, diagonal = planes
    seeds = np.ascontiguousarray(seeds, dtype=np.int64)
    work = distance.copy()
    status = library.cvx_route_spread(
        router.h, router.w, mask.ctypes.data, None if links is None else links.ctypes.data,
        vertical, horizontal.ctypes.data, diagonal.ctypes.data, seeds.ctypes.data, seeds.size,
        float(decay_km), float(limit), work.ctypes.data)
    if status:
        return False
    distance[:] = work
    return True


def astar(router, cost, source, target, minimum, lat_term, cos_term, max_cost):
    """``NativeRouter._search`` without an edge multiplier: the flat cells
    from ``target`` back to ``source`` (int64), None when there is no route,
    or False when the kernel does not take the call. ``cost`` is the
    router's prepared float64 field; ``lat_term`` and ``cos_term`` are the
    search's own heuristic planes."""
    library = _load()
    if library is None or not isinstance(cost, np.ndarray) or cost.dtype != np.float64 \
            or cost.shape != router.mask.shape:
        return False
    # A build asks one router for hundreds of routes: its planes are read
    # once (a router ``without`` some cells has a mask of its own).
    kept = getattr(router, "_kernel_planes", None)
    if kept is None or kept[0] is not router.mask:
        kept = (router.mask, _router_planes(router))
        router._kernel_planes = kept
    planes = kept[1]
    if planes is None:
        return False
    mask, links, vertical, horizontal, diagonal = planes
    cost = np.ascontiguousarray(cost)
    terms = [np.ascontiguousarray(value, dtype=np.float64)
             for value in (lat_term, cos_term, router.sin_lon)]
    if terms[0].shape != (router.h,) or terms[1].shape != (router.h,) \
            or terms[2].shape != (router.w,):
        return False
    # Untouched pages of an empty array cost nothing; a path is short.
    path = np.empty(router.mask.size, dtype=np.int64)
    length = ctypes.c_int64(0)
    status = library.cvx_route_astar(
        router.h, router.w, mask.ctypes.data, None if links is None else links.ctypes.data,
        vertical, horizontal.ctypes.data, diagonal.ctypes.data, cost.ctypes.data,
        *[value.ctypes.data for value in terms], float(minimum), float(router.radius),
        int(source), int(target), int(max_cost is not None),
        0.0 if max_cost is None else float(max_cost),
        path.ctypes.data, ctypes.byref(length))
    if status == 1:
        return None
    if status:
        return False
    return path[:length.value]


def _bearings(grid, height, width):
    """(east, north, kind) tables of ``grid.bearing`` for every step.

    A step's bearing depends on its two rows and on the difference of its
    two columns' longitudes, which takes a few dozen values; each is worked
    out by ``grid.bearing`` itself, from a pair of columns that has it.
    """
    columns = np.arange(width)
    steps = np.stack([grid.lon[(columns + dc) % width] - grid.lon[columns]
                      for dc in (-1, 0, 1)], axis=1)
    values, kind = np.unique(steps, return_inverse=True)
    kind = kind.reshape(width, 3).astype(np.int32)
    pairs = {}
    for c in range(width):
        for s in range(3):
            pairs.setdefault(int(kind[c, s]), (c, (c + s - 1) % width))
    kinds = len(values)
    east = np.zeros((height, 3, kinds))
    north = np.zeros((height, 3, kinds))
    for k, (c, cc) in pairs.items():
        for r in range(height):
            for d in range(3):
                rr = r + d - 1
                if 0 <= rr < height:
                    east[r, d, k], north[r, d, k] = grid.bearing((r, c), (rr, cc))
    return east, north, np.ascontiguousarray(kind), kinds


def sailing(router, grid, fields, starts, direction, current_scale):
    """``sailing_cost_surface``'s search: (distance, physical, wind_total,
    current_total) as flat float64 planes, or None when the kernel does not
    take the call. ``fields`` are the cell cost, wind and current planes."""
    library = _load()
    if library is None:
        return None
    planes = _router_planes(router)
    if planes is None:
        return None
    shape = router.mask.shape
    if any(not isinstance(value, np.ndarray) or value.dtype != np.float64
           or value.shape != shape for value in fields):
        return None
    fields = [np.ascontiguousarray(value) for value in fields]
    mask, links, vertical, horizontal, diagonal = planes
    height, width = shape
    east, north, kind, kinds = _bearings(grid, height, width)
    starts = np.ascontiguousarray(starts, dtype=np.int64)
    size = router.mask.size
    distance, physical = np.full(size, np.inf), np.full(size, np.inf)
    wind_total, current_total = np.zeros(size), np.zeros(size)
    status = library.cvx_route_sailing(
        height, width, mask.ctypes.data, None if links is None else links.ctypes.data,
        vertical, horizontal.ctypes.data, diagonal.ctypes.data,
        *[value.ctypes.data for value in fields], east.ctypes.data, north.ctypes.data,
        kind.ctypes.data, kinds, float(current_scale), int(direction != "outbound"),
        starts.ctypes.data, starts.size, distance.ctypes.data, physical.ctypes.data,
        wind_total.ctypes.data, current_total.ctypes.data)
    if status:
        return None
    return distance, physical, wind_total, current_total


def self_check() -> Optional[str]:
    """Why the loaded library's searches differ from the Python's, or None.

    For the build's check of the library (world/transport_kernel.self_check):
    a spread and a sailing search each way over a small sea with islands
    and a seam, compiled and in Python, must agree on every bit.
    """
    if not enabled():
        return f"its route searches are off ({ENV}=0)"
    if _load() is None:
        return "it lacks the route searches (built from older source?)"
    from . import decision_routing
    rng = np.random.default_rng(20261110)
    passable = rng.random((17, 31)) > 0.25
    planes = [rng.uniform(0.5, 2.0, passable.shape)] + [
        rng.normal(0.0, 8.0, passable.shape) for _ in range(4)]
    values = np.where(rng.random(passable.shape) > 0.9, rng.random(passable.shape), 0.0)
    starts = [tuple(int(v) for v in cell) for cell in np.argwhere(passable)[:3]]
    for direction in ("outbound", "inbound"):
        compiled = (decision_routing.spread_proxy(values, passable, 6371.0, decay_km=900.0),
                    *decision_routing.sailing_cost_surface(passable, *planes, starts,
                                                           direction, 6371.0))
        with python_only():
            reference = (decision_routing.spread_proxy(values, passable, 6371.0, decay_km=900.0),
                         *decision_routing.sailing_cost_surface(passable, *planes, starts,
                                                                direction, 6371.0))
        if any(a.tobytes() != b.tobytes() for a, b in zip(compiled, reference)):
            return "its route searches do not reproduce the Python's"
    from .transport_routing import NativeRouter
    router = NativeRouter(passable, 6371.0)
    cells = np.argwhere(passable)
    for (start, goal), max_cost in zip(((cells[0], cells[-1]), (cells[5], cells[-9])),
                                       (None, 900.0)):
        start, goal = tuple(int(v) for v in start), tuple(int(v) for v in goal)
        compiled = router.solve(planes[0], start, goal, max_cost=max_cost)
        with python_only():
            reference = router.solve(planes[0], start, goal, max_cost=max_cost)
        if compiled != reference:
            return "its route searches do not reproduce the Python's"
    return None
