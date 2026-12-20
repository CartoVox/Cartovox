"""Hydrology's whole-plane loops, compiled, with the NumPy as the fallback.

The lake settles and river routing ask, again and again, for two fields the
NumPy draws one whole plane at a time: the channel wander's plane waves
(world/channel_wander.wander_at) and the valley floor widths
(world/channel_wander.valley_width_field), and every lake settle runs the
soil bucket's year (world/soil_water.bucket). The transport library
(native/atlas_transport, built and bundled by desktop/build/build.py)
carries all three in a source file of its own, atlas_hydrology.c, split over the
build's kernel threads (world/generation_performance.kernel_threads, the
S3 core budget).

Absence is never an error: without the library, with one built from older
source, or for any call it refuses, the NumPy runs. The valley widths are
exact; the waves and the soil agree with the NumPy to the C library's last
bit or so (its cos, tanh, expm1). Since PERF-S7c the library also carries
the seasonal snow reflection (world/snow_reflection.seasonal_reflection) and
the native drainage's steepest descent
(world/depression_hierarchy.native_drainage), both exact.
For measurement:

    ATLAS_HYDRO_KERNEL=0     always draw in NumPy
"""

from __future__ import annotations

import contextlib
import ctypes
import os
import threading
from typing import Any, Optional

import numpy as np

ENV = "ATLAS_HYDRO_KERNEL"

#: ``CVX_HYDRO_VERSION`` in native/atlas_transport/atlas_hydrology.c.
VERSION = 3
#: ``CVH_MAX_WAVES`` there.
MAX_WAVES = 64

_lock = threading.Lock()
_library: Any = None
_looked = False
_scope = threading.local()


def enabled() -> bool:
    value = os.environ.get(ENV, "").strip().lower()
    return value not in {"0", "false", "no", "off"}


@contextlib.contextmanager
def python_only():
    """This thread's fields drawn in NumPy for the duration (the reference)."""
    previous = getattr(_scope, "python", False)
    _scope.python = True
    try:
        yield
    finally:
        _scope.python = previous


def _load() -> Any:
    global _library, _looked
    if getattr(_scope, "python", False) or not enabled():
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
                library.cvx_hydro_version.restype = ctypes.c_int
                library.cvx_hydro_version.argtypes = []
                pointer, size = ctypes.c_void_p, ctypes.c_int64
                library.cvx_hydro_waves.restype = ctypes.c_int
                library.cvx_hydro_waves.argtypes = [
                    pointer, size, pointer, size, ctypes.c_double, pointer, ctypes.c_int]
                library.cvx_hydro_valley_width.restype = ctypes.c_int
                library.cvx_hydro_valley_width.argtypes = [
                    pointer, pointer, size, size, ctypes.c_double, ctypes.c_int,
                    ctypes.c_int, ctypes.c_int, pointer, ctypes.c_int]
                library.cvx_hydro_headings.restype = ctypes.c_int
                library.cvx_hydro_headings.argtypes = [
                    pointer, pointer, pointer, pointer, size, pointer, ctypes.c_int]
                library.cvx_hydro_soil_bucket.restype = ctypes.c_int
                library.cvx_hydro_soil_bucket.argtypes = [
                    pointer, pointer, pointer, pointer, size, size, ctypes.c_int,
                    ctypes.c_double, ctypes.c_int, pointer, pointer, pointer, pointer,
                    ctypes.c_int]
                library.cvx_hydro_snow_reflection.restype = ctypes.c_int
                library.cvx_hydro_snow_reflection.argtypes = [
                    pointer, pointer, pointer, size, size, pointer, ctypes.c_int]
                library.cvx_hydro_descent.restype = ctypes.c_int
                library.cvx_hydro_descent.argtypes = [
                    pointer, size, size, pointer, pointer, pointer, pointer, ctypes.c_int]
                if library.cvx_hydro_version() != VERSION:
                    library = None
        except (OSError, AttributeError, ValueError, TypeError):
            library = None
        _library = library
        _looked = True
        return _library


def available() -> bool:
    return _load() is not None


def summary() -> str:
    """One plain line for a log: whether this process draws them compiled."""
    if not enabled():
        return f"off ({ENV}=0); the NumPy runs"
    return "compiled" if available() else "not in the library; the NumPy runs"


def _threads() -> int:
    try:
        from .generation_performance import kernel_threads
        return max(1, int(kernel_threads(1)))
    except Exception:  # noqa: BLE001 - a thread count never stops a build
        return 1


def waves(points: np.ndarray, directions: np.ndarray, scales: np.ndarray,
          phases: np.ndarray) -> Optional[np.ndarray]:
    """erf(sum of cos(points . direction * scale + phase) / norm / sqrt 2)
    per point, as channel_wander.wander_at sums its carried waves, or None
    when the kernel does not take the call."""
    library = _load()
    if library is None:
        return None
    points = np.ascontiguousarray(points, dtype=np.float64).reshape(-1, 3)
    count = int(np.asarray(scales).size)
    if count < 1 or count > MAX_WAVES or not np.isfinite(points).all():
        return None
    table = np.ascontiguousarray(np.column_stack((
        np.asarray(directions, dtype=np.float64).reshape(count, 3),
        np.asarray(scales, dtype=np.float64).reshape(count),
        np.asarray(phases, dtype=np.float64).reshape(count))))
    out = np.empty(points.shape[0], dtype=np.float64)
    norm = (count / 2.0) ** 0.5
    if library.cvx_hydro_waves(points.ctypes.data, points.shape[0], table.ctypes.data,
                               count, norm, out.ctypes.data, _threads()):
        return None
    return out


def valley_width(elevation: np.ndarray, land: np.ndarray, bank_m: float, radius: int,
                 wraps_x: bool, wraps_y: bool) -> Optional[np.ndarray]:
    """channel_wander.valley_width_field's widths (float32, 0 off land), or
    None when the kernel does not take the call."""
    library = _load()
    if library is None:
        return None
    z = np.ascontiguousarray(elevation, dtype=np.float64)
    if z.ndim != 2 or z.size == 0:
        return None
    mask = np.ascontiguousarray(land, dtype=np.uint8)
    if mask.shape != z.shape:
        return None
    out = np.empty(z.shape, dtype=np.float32)
    if library.cvx_hydro_valley_width(z.ctypes.data, mask.ctypes.data, z.shape[0], z.shape[1],
                                      float(bank_m), int(radius), int(bool(wraps_x)),
                                      int(bool(wraps_y)), out.ctypes.data, _threads()):
        return None
    return out


def soil_bucket(liquid: np.ndarray, pet: np.ndarray, capacity: np.ndarray,
                start: np.ndarray, steps: int, settle_mm: float, max_years: int):
    """soil_water.bucket's saturated year, cell by cell: (aet, surplus,
    held, cell years) as (season, cells) planes and a cell plane, or None
    when the kernel does not take the call. ``liquid`` and ``pet`` are
    already per step; ``held`` is the store summed over each season's
    steps."""
    library = _load()
    if library is None:
        return None
    liquid = np.ascontiguousarray(liquid, dtype=np.float64)
    if liquid.ndim < 1 or liquid.shape[0] < 1:
        return None
    seasons = liquid.shape[0]
    plane = liquid.shape[1:]
    cells = int(np.prod(plane, dtype=np.int64))
    liquid = liquid.reshape(seasons, cells)
    pet = np.ascontiguousarray(np.broadcast_to(pet, (seasons,) + plane),
                               dtype=np.float64).reshape(seasons, cells)
    capacity = np.ascontiguousarray(np.broadcast_to(capacity, plane),
                                    dtype=np.float64).reshape(cells)
    start = np.ascontiguousarray(np.broadcast_to(start, plane), dtype=np.float64).reshape(cells)
    aet = np.empty((seasons, cells))
    surplus = np.empty((seasons, cells))
    held = np.empty((seasons, cells))
    years = np.empty(cells, dtype=np.int64)
    if library.cvx_hydro_soil_bucket(
            liquid.ctypes.data, pet.ctypes.data, capacity.ctypes.data, start.ctypes.data,
            seasons, cells, int(steps), float(settle_mm), int(max_years), aet.ctypes.data,
            surplus.ctypes.data, held.ctypes.data, years.ctypes.data, _threads()):
        return None
    shape = (seasons,) + plane
    return (aet.reshape(shape), surplus.reshape(shape), held.reshape(shape),
            years.reshape(plane))


def headings(de: np.ndarray, dn: np.ndarray, dlon, dlat) -> Optional[np.ndarray]:
    """surface_topology.heading_sectors' fractional headings, or None when the
    kernel does not take the call."""
    library = _load()
    if library is None:
        return None
    de = np.asarray(de, dtype=np.float64)
    shape = de.shape
    planes = [np.ascontiguousarray(np.broadcast_to(np.asarray(v, dtype=np.float64), shape)).ravel()
              for v in (de, dn, dlon, dlat)]
    out = np.empty(de.size, dtype=np.float64)
    if library.cvx_hydro_headings(*(v.ctypes.data for v in planes), de.size, out.ctypes.data,
                                  _threads()):
        return None
    return out.reshape(shape)


def snow_reflection(snowfall: np.ndarray, capacity: np.ndarray,
                    initial: np.ndarray) -> Optional[np.ndarray]:
    """snow_reflection.seasonal_reflection's season means, (season, ...)
    float64, exactly; None when the kernel does not take the call, or for
    any value the NumPy refuses (it then raises its own error)."""
    library = _load()
    if library is None:
        return None
    snow = np.ascontiguousarray(snowfall, dtype=np.float64)
    if snow.ndim < 1 or snow.shape[0] < 1 or np.shape(capacity) != snow.shape:
        return None
    seasons, plane = snow.shape[0], snow.shape[1:]
    cells = int(np.prod(plane, dtype=np.int64))
    capacity = np.ascontiguousarray(capacity, dtype=np.float64)
    start = np.asarray(initial, dtype=np.float64)
    if start.shape not in ((), plane):
        return None
    start = np.ascontiguousarray(np.broadcast_to(start, plane)).reshape(cells)
    out = np.empty(snow.shape, dtype=np.float64)
    if library.cvx_hydro_snow_reflection(snow.ctypes.data, capacity.ctypes.data,
                                         start.ctypes.data, seasons, cells,
                                         out.ctypes.data, _threads()):
        return None
    return out


def descent(neighbours: np.ndarray, height: np.ndarray, distance: np.ndarray,
            land: np.ndarray) -> Optional[np.ndarray]:
    """native_drainage's receivers before its flats: each land cell's
    steepest strictly lower neighbour, -1 for none; None when the kernel
    does not take the call."""
    library = _load()
    if library is None:
        return None
    neighbours = np.ascontiguousarray(neighbours, dtype=np.int64)
    if neighbours.ndim != 2:
        return None
    degree, cells = neighbours.shape
    height = np.ascontiguousarray(height, dtype=np.float64).reshape(-1)
    mask = np.ascontiguousarray(land, dtype=np.uint8).reshape(-1)
    if height.size != cells or mask.size != cells:
        return None
    try:
        distance = np.ascontiguousarray(np.broadcast_to(distance, (degree, cells)),
                                        dtype=np.float64)
    except ValueError:
        return None
    receiver = np.empty(cells, dtype=np.int64)
    if library.cvx_hydro_descent(neighbours.ctypes.data, degree, cells, height.ctypes.data,
                                 distance.ctypes.data, mask.ctypes.data,
                                 receiver.ctypes.data, _threads()):
        return None
    return receiver
