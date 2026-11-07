"""The river-course search's climbing walks, compiled, with the Python as the fallback.

Drawing a world's rivers (world/river_course.py) asks tens of thousands of
times whether a polyline climbs into a cell it has not crossed before: every
leg of every reach, every trial of a meander or a swing. Each answer is a
short Python walk or a handful of small NumPy calls, and together they were
about half of a Quick world's river courses. The compiled library that
carries the moisture transport (native/atlas_transport, built and bundled by
desktop/build/build.py) also carries those two walks, line for line: the same
double arithmetic in the same order, so every cell and every climb is the one
the Python finds (tests/test_river_kernel.py).

Absence is never an error: without the library, with one built from older
source, or for any call it refuses, the Python walk runs. For measurement:

    ATLAS_RIVER_KERNEL=0     always walk in Python
"""

from __future__ import annotations

import contextlib
import ctypes
import os
import threading
from typing import Any, Optional

import numpy as np

ENV = "ATLAS_RIVER_KERNEL"

#: ``CVX_RIVER_VERSION`` in native/atlas_transport/atlas_transport.c.
VERSION = 1

_lock = threading.Lock()
_library: Any = None
_looked = False
#: The terrain last handed in and its contiguous planes, by identity.
_prepared: Optional[tuple] = None
_scope = threading.local()


def enabled() -> bool:
    value = os.environ.get(ENV, "").strip().lower()
    return value not in {"0", "false", "no", "off"}


@contextlib.contextmanager
def python_only():
    """This thread's walks in Python for the duration (the reference)."""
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
                library.cvx_river_version.restype = ctypes.c_int
                library.cvx_river_version.argtypes = []
                pointer, size = ctypes.c_void_p, ctypes.c_int64
                library.cvx_river_climbs.restype = size
                library.cvx_river_climbs.argtypes = [
                    pointer, size, pointer, pointer, pointer, size, size,
                    ctypes.c_int, pointer, pointer, size]
                library.cvx_river_room.restype = ctypes.c_int
                library.cvx_river_room.argtypes = [
                    pointer, pointer, pointer, size, pointer, size, pointer, size,
                    size, size, pointer]
                library.cvx_river_climbing_cells.restype = size
                library.cvx_river_climbing_cells.argtypes = [
                    pointer, size, pointer, pointer, pointer, size, size,
                    ctypes.c_double, pointer, pointer, size]
                if library.cvx_river_version() != VERSION:
                    library = None
        except (OSError, AttributeError, ValueError, TypeError):
            library = None
        _library = library if enabled() else None
        _looked = True
        return _library


def available() -> bool:
    return _load() is not None


def summary() -> str:
    """One plain line for a log: whether this process walks rivers compiled."""
    if not enabled():
        return f"off ({ENV}=0); the Python walk runs"
    return "compiled" if available() else "not in the library; the Python walk runs"


def _planes(z, ground, wet):
    """The terrain as the kernel reads it: float32 heights and one byte per
    flag, contiguous, kept alive with their addresses for the next call."""
    global _prepared
    held = _prepared
    if held is not None and held[0] is z and held[1] is ground and held[2] is wet:
        return held[3]
    # The walk reads the heights the Python reads: float32 (river_course's
    # terrain), never a rounded copy of anything else.
    if (getattr(z, "dtype", None) != np.float32 or getattr(z, "ndim", 0) != 2
            or getattr(ground, "dtype", None) != np.bool_
            or getattr(wet, "dtype", None) != np.bool_
            or ground.shape != z.shape or wet.shape != z.shape):
        return None
    planes = (np.ascontiguousarray(z), np.ascontiguousarray(ground),
              np.ascontiguousarray(wet))
    addresses = (planes[0].shape, planes[0].ctypes.data, planes[1].ctypes.data,
                 planes[2].ctypes.data, planes)
    _prepared = (z, ground, wet, addresses)
    return addresses


def _points(points):
    points = np.asarray(points, dtype=np.float64)
    if points.ndim != 2 or points.shape[1] != 2:
        return None
    return points if points.flags.c_contiguous else np.ascontiguousarray(points)


def climbs(points, z, ground, wet, *, first: bool = False):
    """``_climbing_walk`` of ``points``: [(segment, flat cell), ...], at most
    one with ``first``; None when the kernel does not take the call."""
    library = _load()
    if library is None:
        return None
    points = _points(points)
    if points is None:
        return None
    planes = _planes(z, ground, wet)
    if planes is None:
        return None
    (h, w), zp, gp, wp, _kept = planes
    n = len(points)
    cap = 1 if first else n + 16
    while True:
        index = np.empty(cap, dtype=np.int64)
        cell = np.empty(cap, dtype=np.int64)
        found = library.cvx_river_climbs(points.ctypes.data, n, zp, gp, wp, h, w,
                                         1 if first else 0, index.ctypes.data,
                                         cell.ctypes.data, cap)
        if found < 0:
            return None
        if found <= cap:
            return list(zip(index[:found].tolist(), cell[:found].tolist()))
        cap = int(found)


def climbing_cells(points, z, ground, wet, step: float):
    """``_climbing_cells`` of ``points``: (segments, flat cells) as int64
    arrays; None when the kernel does not take the call."""
    library = _load()
    if library is None:
        return None
    points = _points(points)
    if points is None or len(points) < 2:
        return None
    planes = _planes(z, ground, wet)
    if planes is None:
        return None
    (h, w), zp, gp, wp, _kept = planes
    n = len(points)
    cap = n + 16
    while True:
        segment = np.empty(cap, dtype=np.int64)
        cell = np.empty(cap, dtype=np.int64)
        found = library.cvx_river_climbing_cells(points.ctypes.data, n, zp, gp, wp, h, w,
                                                 float(step), segment.ctypes.data,
                                                 cell.ctypes.data, cap)
        if found < 0:
            return None
        if found <= cap:
            return segment[:found], cell[:found]
        cap = int(found)


def room_within(points, normal, side, cells, steps, width: int, height: int):
    """``_room_within``'s room for each point, given ``cells`` sorted and
    unique and the ascending ``steps``; None when the kernel does not take
    the call."""
    library = _load()
    if library is None:
        return None
    points, normal = _points(points), _points(normal)
    if points is None or normal is None or normal.shape != points.shape:
        return None
    side = np.ascontiguousarray(side, dtype=np.float64)
    cells = np.ascontiguousarray(cells, dtype=np.int64)
    steps = np.ascontiguousarray(steps, dtype=np.float64)
    if side.shape != (len(points),) or cells.ndim != 1 or not cells.size or steps.ndim != 1:
        return None
    room = np.empty(len(points))
    if library.cvx_river_room(points.ctypes.data, normal.ctypes.data, side.ctypes.data,
                              len(points), cells.ctypes.data, cells.size, steps.ctypes.data,
                              steps.size, int(height), int(width), room.ctypes.data):
        return None
    return room


def self_check() -> Optional[str]:
    """Why the loaded library's walks differ from the Python ones, or None.

    For the build's check of the library (world/transport_kernel.self_check):
    a fixed set of courses (short legs, long courses, a seam crossing, a
    pole, long strides) walked both ways must give the same climbs.
    """
    if not enabled():
        return f"its river-course walks are off ({ENV}=0)"
    if _load() is None:
        return "it lacks the river-course walks (built from older source?)"
    from . import river_course as course
    rng = np.random.default_rng(20261107)
    h, w = 24, 48
    z = np.round(rng.random((h, w)) * 40.0, 1).astype(np.float32)
    ground = rng.random((h, w)) > 0.15
    wet = rng.random((h, w)) > 0.9
    courses = [np.column_stack((rng.random(7) * 3 + 10, rng.random(7) * 3 + 8)),
               np.cumsum(rng.random((200, 2)) * 0.3, axis=0) + [2.0, 2.0],
               np.array([[46.2, 5.5], [47.6, 5.9], [0.4, 6.2], [1.9, 6.8]]),
               np.array([[3.5, 0.5], [3.5, 0.0], [20.5, 0.0], [20.5, 0.5], [21.0, 2.0]]),
               rng.random((9, 2)) * [w, h]]
    for points in courses:
        points = np.ascontiguousarray(points, dtype=float)
        kernel = (list(course._climbing_segments(points, z, ground, wet)),
                  course._course_climbs_prepared(points, z, ground, wet),
                  [a.tolist() for a in course._climbing_cells(points, z, ground, wet)])
        with python_only():
            python = (list(course._climbing_segments(points, z, ground, wet)),
                      course._course_climbs_prepared(points, z, ground, wet),
                      [a.tolist() for a in course._climbing_cells(points, z, ground, wet)])
        if kernel != python:
            return "its river-course walks do not reproduce the Python ones"
    normal = np.tile([0.0, 1.0], (40, 1))
    points = np.column_stack((np.linspace(3.0, 30.0, 40), np.full(40, 10.3)))
    side = np.sign(rng.random(40) - 0.5)
    cells = np.unique((np.arange(9, 13)[:, None] * w + np.arange(w)[None, :]).ravel())
    room = course._room_within(points, normal, side, cells, w, h)
    with python_only():
        if not np.array_equal(room, course._room_within(points, normal, side, cells, w, h)):
            return "its river-course room does not reproduce the Python one"
    return None
