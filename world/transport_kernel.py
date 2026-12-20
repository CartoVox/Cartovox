"""Optional compiled transport kernel, with the NumPy reference as the fallback.

The Full-resolution climate stage spends most of its wall clock in one operator
(`world/moisture_transport.py`, `projected_sampler` -> `apply`): explicit
substeps of a conservative gather/scatter whose NumPy form holds the
interpreter lock, so the season workers take turns. The compiled kernel below
performs the same arithmetic with the carrier's incoming edges grouped by
receiver, which turns each cell's bin into one sequential run. It reproduces
the NumPy reference **bit for bit** (tests/test_moisture_transport_kernel.py) and
releases the interpreter lock. The separate whole-step WeatherStep below
uses mixed precision and a bounded approximation for broad polar spreads. Each call also splits its cells into bands over several
threads (``threads()``); every cell is computed by the same instructions in the
same order whatever the count, so one thread and many give the same bytes.

Absence is never an error. A source checkout without the compiled library, a
platform the library was not built for, a grid below the covered size, or any
failure inside it falls back to the unchanged NumPy path. The environment
override exists for measurement and support:

    ATLAS_TRANSPORT=0        force the NumPy reference path
    ATLAS_TRANSPORT=1        use the kernel wherever it applies (default)
    ATLAS_TRANSPORT_LIBRARY  load this library instead of the bundled one
    ATLAS_TRANSPORT_THREADS  split each call into exactly this many threads
"""

from __future__ import annotations

import contextlib
import ctypes
import os
import sys
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Optional

import numpy as np

ENV = "ATLAS_TRANSPORT"
LIBRARY_ENV = "ATLAS_TRANSPORT_LIBRARY"
THREADS_ENV = "ATLAS_TRANSPORT_THREADS"

#: Every committed tier is covered. Measured on an Apple M5 Pro at each tier's
#: own solver budget, one whole climate solve, bit-identical both ways: Full
#: (779,502 carrier cells) about 1.9x, Quick (194,850) 19.9 s -> 9.9 s, Sketch
#: (48,698) 2.2 s -> 1.7 s. Previews and test fixtures on smaller grids stay on
#: the reference path, where the kernel has not been measured.
MIN_CELLS = 40_000

#: The most threads one call splits into (``CVX_MAX_THREADS`` in the source).
MAX_THREADS = 64
#: The most tracers one call carries (``CVX_MAX_TRACERS``).
MAX_TRACERS = 8
#: A flow's ``starts`` and ``donor`` are int32 (``CVX_FLOW_INDEX_BYTES``):
#: four seasons hold six flows each, about 0.2 GiB of indices at Full that
#: int64 would double. A carrier this size or larger stays on the NumPy path.
FLOW_INDEX = np.int32
MAX_CELLS = 2 ** 29
#: Substeps the kernel carries per pass over the edges. More passes in cache
#: per read from memory, at the cost of a little arithmetic done twice where
#: the threads' bands meet, and of Cancel waiting for the pass to land.
PASS_STEPS = 8

_NAMES = {"darwin": "libcartovox_transport.dylib",
          "win32": "cartovox_transport.dll"}
_DEFAULT_NAME = "libcartovox_transport.so"

_lock = threading.RLock()
_library: Any = None
_looked = False
_reason = "not looked for yet"
_path: Optional[str] = None
_applied = 0  # whole transports the kernel completed in this process
_scope = threading.local()  # this thread's kernel thread count, when a run set one


def _cancelled_class() -> type:
    """The run's cancellation, so it is never mistaken for a kernel failure."""
    try:
        from .jobs import GenerationCancelled
    except Exception:  # noqa: BLE001 - jobs is not importable in every context
        return type("_NeverCancelled", (BaseException,), {})
    return GenerationCancelled


_CANCELLED = _cancelled_class()


def library_name() -> str:
    """The kernel's file name on this platform (desktop/build/build.py builds it)."""
    return _NAMES.get(sys.platform, _DEFAULT_NAME)


def library_path() -> Path:
    """Where the bundled kernel is expected, unless the override names one."""
    override = os.environ.get(LIBRARY_ENV)
    if override:
        return Path(override)
    from .paths import resource_path
    return resource_path("native", "atlas_transport", library_name())


def _load() -> Any:
    global _library, _looked, _reason, _path
    with _lock:
        if _looked:
            return _library
        _looked = True
        path = library_path()
        _path = str(path)
        if not path.is_file():
            _reason = "the compiled transport library is not present"
            return None
        try:
            library = ctypes.CDLL(str(path))
            long_p = np.ctypeslib.ndpointer(dtype=np.int64, flags="C_CONTIGUOUS")
            flow_index_p = np.ctypeslib.ndpointer(dtype=FLOW_INDEX, flags="C_CONTIGUOUS")
            double_p = np.ctypeslib.ndpointer(dtype=np.float64,
                                              flags="C_CONTIGUOUS")
            # Only the threaded entry points are used; a library built from
            # older source lacks them and is not used at all.
            library.cvx_transport_max_threads.restype = ctypes.c_int
            library.cvx_transport_max_threads.argtypes = []
            library.cvx_transport_max_tracers.restype = ctypes.c_int
            library.cvx_transport_max_tracers.argtypes = []
            library.cvx_substeps_packed_threads.restype = ctypes.c_int
            library.cvx_transport_flow_index_bytes.restype = ctypes.c_int
            library.cvx_transport_flow_index_bytes.argtypes = []
            library.cvx_substeps_packed_threads.argtypes = [
                flow_index_p, double_p, double_p, double_p, flow_index_p,
                double_p, double_p, ctypes.c_int64, ctypes.c_int64,
                ctypes.c_int64, ctypes.c_int64, ctypes.c_int,
            ]
            planes_p = ctypes.POINTER(ctypes.c_void_p)
            library.cvx_gather_packed_threads.restype = ctypes.c_int
            library.cvx_gather_packed_threads.argtypes = [
                planes_p, double_p, long_p, long_p, double_p, double_p,
                ctypes.c_int64, ctypes.c_int64, ctypes.c_int,
            ]
            library.cvx_scatter_packed_threads.restype = ctypes.c_int
            library.cvx_scatter_packed_threads.argtypes = [
                double_p, long_p, planes_p, ctypes.c_int64, ctypes.c_int64,
                ctypes.c_int,
            ]
            library.cvx_exchange_offset_threads.restype = ctypes.c_int
            library.cvx_exchange_offset_threads.argtypes = [
                planes_p, planes_p, ctypes.c_int64, double_p, ctypes.c_void_p,
                double_p, double_p, ctypes.c_int64, ctypes.c_int64,
                ctypes.c_int64, ctypes.c_int,
            ]
            limits = (library.cvx_transport_max_threads(),
                      library.cvx_transport_max_tracers(),
                      library.cvx_transport_flow_index_bytes())
        except (OSError, AttributeError, ValueError, TypeError) as exc:
            _reason = f"could not be loaded: {exc}"
            return None
        if limits != (MAX_THREADS, MAX_TRACERS, np.dtype(FLOW_INDEX).itemsize):
            _reason = (f"could not be loaded: it was built from other source "
                       f"(limits {limits})")
            return None
        _apply_band_split(library)
        _library = library
        _reason = "loaded"
        return _library


#: Bands per thread each compiled call is cut into (cvx_set_band_split in
#: native/atlas_transport). Never changes a number. The kernel's default is
#: one band per thread, which measured fastest on Windows hybrid processors and
#: on the Mac (1.1.3 G8); ``ATLAS_TRANSPORT_SPLIT=4`` (up to 16) cuts finer, for
#: measurement.
SPLIT_ENV = "ATLAS_TRANSPORT_SPLIT"


def _apply_band_split(library: Any) -> None:
    value = os.environ.get(SPLIT_ENV, "").strip()
    if not value:
        return
    try:
        library.cvx_set_band_split.argtypes = [ctypes.c_int]
        library.cvx_set_band_split.restype = None
        library.cvx_set_band_split(int(value))
    except (AttributeError, ValueError):
        pass


def _discard(reason: str) -> None:
    """Stop using the kernel after a failure, without failing the run."""
    global _library, _reason
    with _lock:
        _library = None
        _reason = reason


def enabled() -> bool:
    """Whether this process may use the kernel at all."""
    value = os.environ.get(ENV, "").strip().lower()
    return value not in {"0", "false", "no", "off"}


def available() -> bool:
    return enabled() and _load() is not None


def usable(cells: int) -> bool:
    """Whether the kernel would be used for a carrier of ``cells`` cells now."""
    return MIN_CELLS <= int(cells) < MAX_CELLS and available()


#: The smallest plane the pair exchange is compiled for. Unlike a carrier's
#: substeps, one exchange is a single pass with nothing to set up, so even a
#: climate window's small crop (a local rebuild's) is quicker compiled.
EXCHANGE_MIN_CELLS = 64


def exchange_usable(cells: int) -> bool:
    """Whether the pair exchange would be compiled for a plane of ``cells``."""
    return int(cells) >= EXCHANGE_MIN_CELLS and available()


@contextlib.contextmanager
def thread_scope(count: int):
    """Split this thread's kernel calls into ``count`` threads.

    A climate season solved on a worker thread sees none of the run's
    thread-local settings, so the run works out the count where it can see
    them (``generation_performance.kernel_threads``) and hands it on here.
    """
    previous = getattr(_scope, "threads", None)
    _scope.threads = max(1, int(count))
    try:
        yield
    finally:
        _scope.threads = previous


def threads() -> int:
    """How many threads this thread's next kernel call splits into.

    ``ATLAS_TRANSPORT_THREADS`` wins (for measurement and support), then a
    ``thread_scope`` the run set, then the run's own policy. The count never
    changes a number, only how long a call takes.
    """
    value = os.environ.get(THREADS_ENV, "").strip()
    if value:
        try:
            from .generation_performance import _BUILD, kernel_threads
            limit = MAX_THREADS if _BUILD is None else getattr(_scope, "threads", None) or kernel_threads()
            return max(1, min(limit, int(value)))
        except ValueError:
            pass
    scoped = getattr(_scope, "threads", None)
    if scoped is not None:
        return scoped
    from .generation_performance import kernel_threads
    return kernel_threads(1)


def status() -> dict[str, Any]:
    """What the kernel is doing here, for provenance and support."""
    if enabled():
        _load()
    return {"requested": enabled(), "available": _library is not None,
            "usable": usable(MIN_CELLS) if _library is not None else False,
            "precision": "float64 with float32 weather transport scratch",
            "minimum_cells": MIN_CELLS,
            "threads": threads(),
            "environment_override": ENV in os.environ,
            "path": _path, "reason": _reason}


def about_state() -> str:
    """For Settings > About: ``compiled``, ``off`` (turned off by the
    environment) or ``missing`` (requested, but the library did not load and
    every build's moisture runs on the slower NumPy path)."""
    if not enabled():
        return "off"
    return "compiled" if _load() is not None else "missing"


def summary() -> str:
    """One plain line for a log: whether this process can use the kernel."""
    state = status()
    if not state["requested"]:
        return f"off ({ENV}=0); the NumPy path runs"
    if state["available"]:
        return (f"loaded from {state['path']} (threaded, up to "
                f"{state['threads']} threads a call)")
    return f"not loaded ({state['reason']}); the NumPy path runs"


def applied() -> int:
    """Whole transports the kernel has completed in this process so far."""
    return _applied


def build_line(used: bool) -> str:
    """The generation log's line on how this build's moisture moved."""
    if used:
        return "climate transport: compiled kernel"
    if not enabled():
        why = f"the kernel is off ({ENV}=0)"
    elif _load() is None:
        why = _reason
    else:
        why = "this grid is below the size the kernel covers"
    return f"climate transport: NumPy path ({why})"


def self_check() -> dict[str, Any]:
    """Load the library and run one substep against the NumPy reference.

    For the build and the installed-app checks: a library that loads without
    its entry points, or computes anything else, must not ship as the kernel.
    A passing library has also given the same bytes split over
    ``CHECK_THREADS`` threads as on one, which the result's ``threads`` says.
    """
    library = _load() if enabled() else None
    if library is None:
        return {"ok": False, "path": _path,
                "reason": _reason if enabled() else f"the kernel is off ({ENV}=0)"}
    receiver = np.array([1, 2, 0, 2, 1], dtype=np.int64)
    donor = np.array([0, 1, 2, 0, 2], dtype=np.int64)
    volume = np.array([0.25, 0.5, 0.125, 0.0625, 0.375])
    keep = np.array([0.6, 0.7, 0.8])
    area = np.array([1.0, 2.0, 3.0])
    q = np.array([0.3, 1.7, 0.9])
    expected = keep * q + np.bincount(receiver, weights=volume * q[donor], minlength=3) / area
    starts, grouped_donor, grouped_volume = receiver_groups(receiver, donor, volume, 3)
    reversed_q = q[::-1].copy()
    expected_reversed = keep * reversed_q + np.bincount(
        receiver, weights=volume * reversed_q[donor], minlength=3) / area
    exchange_area = np.array([[1.0, 2.0, 3.0], [2.5, 1.5, 0.5]])
    exchange_field = np.array([[0.3, 1.7, 0.9], [0.0, 2.2, 0.4]])
    cx = 0.1 * np.minimum(exchange_area, np.roll(exchange_area, -1, axis=1))
    cy = 0.1 * np.minimum(exchange_area[:-1], exchange_area[1:])
    outgoing = cx + np.roll(cx, 1, axis=1)
    outgoing[:-1] += cy
    outgoing[1:] += cy
    incoming = (cx * np.roll(exchange_field, -1, axis=1)
                + np.roll(cx * exchange_field, 1, axis=1))
    incoming[:-1] += cy * exchange_field[1:]
    incoming[1:] += cy * exchange_field[:-1]
    retain = 1 - outgoing / exchange_area
    one = np.empty((3, 1))
    pair = np.empty((3, 2))
    mixed = np.empty_like(exchange_field)
    try:
        refused = library.cvx_substeps_packed_threads(
            grouped_donor, grouped_volume, keep, area, starts,
            q.reshape(3, 1).copy(), one, 3, 1, 1, 2, 1)
        refused |= library.cvx_substeps_packed_threads(
            grouped_donor, grouped_volume, keep, area, starts,
            np.stack([q, reversed_q], axis=1), pair, 3, 2, 1, 2, 1)
        refused |= library.cvx_exchange_offset_threads(
            _addresses([exchange_field]), _addresses([mixed]), 1, cx,
            cy.ctypes.data_as(ctypes.c_void_p), retain, exchange_area,
            2, 3, 1, 1)
    except (OSError, RuntimeError, ValueError, TypeError, ctypes.ArgumentError) as exc:
        return {"ok": False, "path": _path, "reason": f"a call failed ({exc})"}
    if refused or not (np.array_equal(one[:, 0], expected)
                       and np.array_equal(pair[:, 0], expected)
                       and np.array_equal(pair[:, 1], expected_reversed)
                       and np.array_equal(mixed, exchange_field * retain
                                          + incoming / exchange_area)):
        return {"ok": False, "path": _path,
                "reason": "it does not reproduce the NumPy reference"}
    try:
        banded = _banded_check(library)
    except (OSError, RuntimeError, ValueError, TypeError, ctypes.ArgumentError) as exc:
        return {"ok": False, "path": _path, "reason": f"a threaded call failed ({exc})"}
    if banded is not None:
        return {"ok": False, "path": _path, "reason": banded}
    # The same library carries the river-course walks (world/river_kernel.py).
    from . import river_kernel
    rivers = river_kernel.self_check()
    if rivers is not None:
        return {"ok": False, "path": _path, "reason": rivers}
    # And the water routing's floods, the sphere's noise, the moisture step,
    # the decision maps' searches, the name forge's look-alike screen and
    # the ground readings (world/flood_kernel.py, world/grid_kernel.py,
    # world/rain_kernel.py, world/route_kernel.py, world/name_kernel.py,
    # world/ground_kernel.py).
    # And the atlas plates' tints, layers and blurs (world/plate_kernel.py),
    # and the continent and region tiles' corridors, means by room, crop
    # reads, plane noise and upstream sweeps (world/tile_kernel.py).
    from . import (flood_kernel, grid_kernel, ground_kernel, name_kernel, plate_kernel,
                   rain_kernel, route_kernel, tile_kernel)
    for check in (flood_kernel.self_check, grid_kernel.self_check, rain_kernel.self_check,
                  route_kernel.self_check, name_kernel.self_check, ground_kernel.self_check,
                  plate_kernel.self_check, tile_kernel.self_check):
        reason = check()
        if reason is not None:
            return {"ok": False, "path": _path, "reason": reason}
    return {"ok": True, "path": _path, "reason": "loaded", "threads": CHECK_THREADS}


#: Threads the self-check splits its calls into; its carrier and grid are
#: big enough that every call really runs in that many bands.
CHECK_THREADS = 4


def _banded_check(library: Any) -> Optional[str]:
    """Split calls must give one thread's bytes, and those the NumPy ones.

    The tiny cases above never split (a band has thousands of cells), so
    this runs each entry point on a carrier and a grid that do. Returns why
    the library fails, or None.
    """
    rng = np.random.default_rng(20260914)
    cells = 40_000
    edges = 3 * cells
    # A local graph like a carrier's: every donor within `reach` cells.
    reach = 300
    receiver = rng.integers(0, cells, edges).astype(np.int64)
    donor = np.clip(receiver + rng.integers(-reach, reach + 1, edges),
                    0, cells - 1).astype(np.int64)
    volume = rng.random(edges) * 0.2
    area = 1.0 + rng.random(cells)
    keep = 1.0 - np.bincount(donor, weights=volume, minlength=cells) / area
    tracers = rng.random((3, cells))
    starts, grouped_donor, grouped_volume = receiver_groups(receiver, donor,
                                                            volume, cells)
    steps = 5
    expected = []
    for q in tracers:
        for _ in range(steps):
            q = keep * q + np.bincount(receiver, weights=volume * q[donor],
                                       minlength=cells) / area
        expected.append(q)
    h, w = 48, 1024
    field = rng.random((h, w))
    grid_area = 1.0 + rng.random((h, w))
    cx = 0.1 * np.minimum(grid_area, np.roll(grid_area, -1, axis=1))
    cy = np.ascontiguousarray(0.1 * np.minimum(grid_area[:-1], grid_area[1:]))
    outgoing = cx + np.roll(cx, 1, axis=1)
    outgoing[:-1] += cy
    outgoing[1:] += cy
    retain = 1 - outgoing / grid_area
    incoming = 0 + (cx * np.roll(field, -1, axis=1) + np.roll(cx * field, 1, axis=1))
    incoming[:-1] += cy * field[1:]
    incoming[1:] += cy * field[:-1]
    mixed_expected = field * retain + incoming / grid_area
    packed = np.ascontiguousarray(tracers.T)
    results = []
    for count in (1, CHECK_THREADS):
        moved = np.empty_like(packed)
        mixed = np.empty_like(field)
        if library.cvx_substeps_packed_threads(
                grouped_donor, grouped_volume, keep, area, starts, packed,
                moved, cells, packed.shape[1], steps,
                edge_reach(receiver, donor), count):
            return "it refused a three-tracer pass"
        mixed_too = np.empty_like(field)
        if library.cvx_exchange_offset_threads(
                _addresses([field, field[::-1].copy()]),
                _addresses([mixed, mixed_too]), 2, cx,
                cy.ctypes.data_as(ctypes.c_void_p), retain, grid_area,
                h, w, 1, count):
            return "it refused a two-field exchange"
        results.append((moved, mixed, mixed_too))
    if not all(a.tobytes() == b.tobytes() for a, b in zip(*results)):
        return f"{CHECK_THREADS} threads do not give one thread's numbers"
    moved, mixed, _mixed_too = results[0]
    if not (all(moved[:, t].tobytes() == expected[t].tobytes() for t in range(3))
            and mixed.tobytes() == mixed_expected.tobytes()):
        return "it does not reproduce the NumPy reference"
    return None


def receiver_groups(receiver: np.ndarray, donor: np.ndarray,
                    volume: np.ndarray, cells: int
                    ) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Order edges so every cell's incoming edges are one contiguous run.

    ``starts[c]..starts[c+1]`` is then cell ``c``'s incoming range, which is
    what makes the kernel's accumulation one sequential run per cell. A stable
    sort keeps equal-receiver edges in their original relative order, so each
    cell's sum is accumulated in exactly the order the reference's
    ``np.bincount`` accumulates it. ``starts`` and the donors are
    ``FLOW_INDEX``, the width the kernel reads.
    """
    if len(receiver) >= 2 ** 31 or int(cells) >= 2 ** 31:
        raise ValueError("a carrier this large has no int32 edge layout")
    order = np.argsort(receiver, kind="stable")
    counts = np.bincount(receiver, minlength=int(cells))
    starts = np.zeros(len(counts) + 1, dtype=FLOW_INDEX)
    starts[1:] = np.cumsum(counts)
    del counts
    # Narrowed before the gather, so no int64 copy of the edges is made.
    return (starts,
            np.asarray(donor, dtype=FLOW_INDEX)[order],
            np.ascontiguousarray(volume[order]))


def gather_layout(cells: np.ndarray, carriers: int
                  ) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """How grid cells sum onto carrier cells, for the kernel's gather.

    ``order[members[c]:members[c+1]]`` are carrier cell ``c``'s grid cells in
    ascending order, the order ``np.bincount(cells, ...)`` adds them in.
    Returns ``(flat cells, order, members)``; it depends only on the grid.
    """
    flat = np.ascontiguousarray(np.asarray(cells, dtype=np.int64).ravel())
    order = np.ascontiguousarray(np.argsort(flat, kind="stable"), dtype=np.int64)
    members = np.zeros(int(carriers) + 1, dtype=np.int64)
    np.cumsum(np.bincount(flat, minlength=int(carriers)), out=members[1:])
    return flat, order, members


def receivers(starts: np.ndarray) -> np.ndarray:
    """Each grouped edge's receiving cell, from ``receiver_groups``' ``starts``."""
    return np.repeat(np.arange(len(starts) - 1, dtype=np.int64), np.diff(starts))


def edge_reach(receiver: np.ndarray, donor: np.ndarray) -> int:
    """The largest |donor - receiver| of any edge, in carrier cells.

    How far one substep can move anything along the carrier's cell order;
    the kernel carries several substeps per pass within that bound.
    """
    if len(receiver) == 0:
        return 0
    apart = np.subtract(receiver, donor, dtype=np.int64)
    return int(np.abs(apart, out=apart).max())


def run_substeps(donor: np.ndarray, volume: np.ndarray, keep: np.ndarray,
                 area: np.ndarray, starts: np.ndarray, q: np.ndarray,
                 substeps: int, pace=None, reach: Optional[int] = None
                 ) -> Optional[np.ndarray]:
    """Advance humidity by ``substeps`` of the conservative recurrence.

    Returns the advanced humidity on the carrier grid, or ``None`` when the
    caller must use its own NumPy path. ``q`` is never modified.

    ``pace``, if given, is called with a 0..1 fraction as the substeps land.
    Its failures are swallowed: reporting must never be able to stop a solve.
    """
    advanced = run_substeps_many(donor, volume, keep, area, starts, (q,),
                                 substeps, pace=pace, reach=reach)
    return None if advanced is None else advanced[0]


def run_substeps_many(donor: np.ndarray, volume: np.ndarray, keep: np.ndarray,
                      area: np.ndarray, starts: np.ndarray, fields,
                      substeps: int, pace=None, minimum: Optional[int] = None,
                      reach: Optional[int] = None, grid=None) -> Optional[list]:
    """``run_substeps`` for several tracers carried by the same flow.

    The tracers are packed cell by cell into one plane, so every edge is read
    once for all of them and each donor's tracers arrive in one cache line;
    every tracer's arithmetic is the single-tracer recurrence exactly, and
    the thread count (``threads()``) changes nothing but the time.
    Returns the advanced tracers in order, or ``None`` for the NumPy path.
    ``minimum`` replaces ``MIN_CELLS`` for a carrier that is part of a
    larger one (a window of the planet), whose own size says nothing.
    ``reach`` is ``edge_reach`` of the flow, worked out once per flow by the
    caller; without it it is worked out here, on every call.

    The kernel carries up to ``PASS_STEPS`` substeps per call, so the edges
    are read once per pass rather than once per substep; ``pace`` still hears
    of every substep, as each pass lands.

    ``grid``, ``(gather_layout(...), grid cell areas)``, makes ``fields`` grid
    planes instead: the kernel sums them onto the carrier and puts the results
    back on the grid itself, exactly as ``np.bincount(cells, weights=field *
    grid_area) / area`` and ``q[cells]`` would, and returns grid planes.
    """
    global _applied
    fields = list(fields)
    cells = len(area)
    if substeps < 1 or not fields or not available() or cells < (
            MIN_CELLS if minimum is None else int(minimum)):
        return None
    library = _load()
    if library is None:
        return None
    count = threads()
    try:
        groups = []
        for first in range(0, len(fields), MAX_TRACERS):
            group = fields[first:first + MAX_TRACERS]
            source = np.empty((cells, len(group)))
            if grid is None:
                for index, q in enumerate(group):
                    source[:, index] = q
            else:
                (flat, order, members), grid_area = grid
                planes = [np.ascontiguousarray(q, dtype=np.float64) for q in group]
                if library.cvx_gather_packed_threads(
                        _addresses(planes), grid_area, order, members, area, source,
                        cells, len(planes), count):
                    raise RuntimeError("the kernel refused the gather")
            groups.append([source, np.empty_like(source)])
    except _CANCELLED as exc:
        raise exc
    except (OSError, RuntimeError, ValueError, MemoryError, TypeError,
            ctypes.ArgumentError, OverflowError) as exc:
        _discard(f"a call failed, using the reference path ({exc})")
        return None
    if reach is None:
        reach = edge_reach(receivers(starts), donor)
    try:
        done = 0
        while done < substeps:
            steps = min(PASS_STEPS, substeps - done)
            for group in groups:
                status = library.cvx_substeps_packed_threads(
                    donor, volume, keep, area, starts, group[0], group[1],
                    cells, group[0].shape[1], steps, int(reach), count)
                if status:
                    raise RuntimeError(f"the kernel stopped (status {status})")
                group.reverse()
            for step in range(done, done + steps):
                if pace is not None:
                    # An author's cancellation travels out through `pace` and
                    # must keep travelling; only the caller's own reporting
                    # failures are its business to swallow.
                    pace((step + 1) / substeps)
            done += steps
        if grid is None:
            advanced = [np.ascontiguousarray(group[0][:, index])
                        for group in groups for index in range(group[0].shape[1])]
        else:
            (flat, _order, _members), _area = grid
            shape = np.shape(fields[0])
            advanced = []
            for group in groups:
                outs = [np.empty(shape) for _ in range(group[0].shape[1])]
                if library.cvx_scatter_packed_threads(
                        group[0], flat, _addresses(outs), flat.size, len(outs), count):
                    raise RuntimeError("the kernel refused the scatter")
                advanced += outs
        with _lock:
            _applied += len(advanced)
        return advanced
    except _CANCELLED as exc:
        raise exc
    except (OSError, RuntimeError, ValueError, MemoryError, TypeError,
            ctypes.ArgumentError, OverflowError) as exc:
        # A kernel failure must never fail a world: the caller's NumPy path
        # produces exactly the numbers it always did.
        _discard(f"a call failed, using the reference path ({exc})")
        return None


def _addresses(planes) -> Any:
    """A C array of the planes' data pointers; the planes must outlive it."""
    return (ctypes.c_void_p * len(planes))(*[plane.ctypes.data for plane in planes])


def exchange_offset(source: np.ndarray, cx: np.ndarray, cy: Optional[np.ndarray],
                    retain: np.ndarray, area: np.ndarray, offset: int
                    ) -> Optional[np.ndarray]:
    """One offset of ``moisture_transport.exchange_mix``, or ``None``.

    ``cx``, ``cy`` and ``retain`` are the grid-only terms the NumPy form
    rebuilds on every call (``moisture_transport._exchange_terms``); the
    result is bit for bit that form's. ``None`` means the caller's NumPy path.
    """
    mixed = exchange_offset_many([source], cx, cy, retain, area, offset)
    return None if mixed is None else mixed[0]


def exchange_offset_many(sources, cx: np.ndarray, cy: Optional[np.ndarray],
                         retain: np.ndarray, area: np.ndarray, offset: int
                         ) -> Optional[list]:
    """``exchange_offset`` for several fields on one grid, in one pass.

    The grid's terms are read once for all of them; each result is bit for
    bit its own ``exchange_offset``. ``None`` means the caller's NumPy path.
    """
    sources = list(sources)
    if (not sources or sources[0].ndim != 2 or not exchange_usable(sources[0].size)
            or any(source.shape != sources[0].shape for source in sources)):
        return None
    library = _load()
    if library is None:
        return None
    h, w = sources[0].shape
    try:
        sources = [np.ascontiguousarray(source, dtype=np.float64) for source in sources]
        targets = [np.empty_like(source) for source in sources]
        count = threads()
        for first in range(0, len(sources), MAX_TRACERS):
            if library.cvx_exchange_offset_threads(
                    _addresses(sources[first:first + MAX_TRACERS]),
                    _addresses(targets[first:first + MAX_TRACERS]),
                    len(sources[first:first + MAX_TRACERS]), cx,
                    None if cy is None else cy.ctypes.data_as(ctypes.c_void_p),
                    retain, area, h, w, int(offset), count):
                raise RuntimeError("the kernel refused the exchange")
        return targets
    except _CANCELLED as exc:
        raise exc
    except (OSError, RuntimeError, ValueError, MemoryError, TypeError,
            ctypes.ArgumentError, OverflowError) as exc:
        _discard(f"a call failed, using the reference path ({exc})")
        return None


def _heat_rows(width, variance):
    """Compact exact heat taps or a three-box plan with equal second moment.

    At the poles cap each box at one full turn (the row mean). For the
    normal narrow kernels retain all neighbours with weight above 1e-8.
    """
    out = np.zeros((len(variance), 16))
    wave = 1 - np.cos(2*np.pi*np.arange(width//2 + 1)/width)
    taps = np.fft.irfft(np.exp(-variance[:, None]*wave), n=width, axis=1)
    out[:, 1:15] = taps[:, 1:15]
    out[:, 0] = (out[:, 1:15] > 1e-8).sum(axis=1)
    for row in np.flatnonzero(taps[:, 15] > 1e-8):
        v = variance[row] / 3
        # A uniform box [-r,r] has variance r(r+1)/3. Add equal
        # fractions of the cells at ±(r+1) to reach v continuously.
        r = int((np.sqrt(1 + 12*v) - 1) / 2)
        if r >= (width - 1)//2:
            r, edge = (width - 1)//2, .5 if width % 2 == 0 else 0.
        else:
            edge = (2*r+1)*(v-r*(r+1)/3) / (2*((r+1)**2-v))
        out[row, :2] = -r, edge
    return out


@dataclass(slots=True)
class _WeatherFlow:
    """All that survives projection of one wander state."""
    steps: int
    reach: int
    starts: np.ndarray
    donor: np.ndarray
    fraction: np.ndarray
    keep: np.ndarray
    diagnostics: dict


class WeatherStep:
    """One native call per step of a closed planet, including row diffusion.

    Only ocean and soil carry water from a dry start. A window, a legacy
    boundary with unresolved moisture, or a non-zonal grid stays on the
    general path. No missing tracer is inferred from a total.
    """

    @classmethod
    def prepare(cls, grid, rain, eddy, tracers):
        if (rain is None or not usable(grid.w * grid.h) or grid.w < 32
                or tuple(tracers) != ("ocean", "recycled", "unresolved")
                or np.any(tracers["unresolved"]) or not hasattr(eddy, "mixing")
                or not hasattr(_load(), "cvx_weather_step_v1")):
            return None
        terms, variance = eddy.mixing
        area = grid.cell_area_km2
        if (len(terms) != 4 or variance is None or any(o >= grid.w for o, *_ in terms)
                or not np.all(area == area[:, :1])):
            return None
        return cls(grid, rain, terms, variance)

    def __init__(self, grid, rain, terms, variance):
        from .moisture_transport import _exchange_terms, zonal_variance

        fn = _load().cvx_weather_step_v1
        fn.restype = ctypes.c_int
        fn.argtypes = [ctypes.c_int]*6 + [ctypes.c_void_p]*12
        self.fn = fn
        self.shape = (grid.h, grid.w)
        area = rain._area
        ice = np.zeros_like(area)
        rate = np.zeros_like(area)
        ice.flat[rain._iced] = rain._ice_qsat
        rate.flat[rain._iced] = rain._ice_rate
        f = rain._fixed
        self.fixed = [area, f["qsat_sea"], f["sea_uptake"]*rain._rate, ice, rate,
                      f["base_lift"], f["qsat_cap"], f["front_capacity"], f["storm_lift"],
                      f["slope_lift"], f["land_recycle"], rain._land_store]
        self.heat = _heat_rows(grid.w, np.concatenate((
            zonal_variance(grid, .55, (1,))*3, variance)))

        def links(term):
            o, cx, cy, _ = term
            out = np.zeros((*self.shape, 4), np.float32)
            out[..., 0] = cx / area
            out[..., 1] = np.roll(out[..., 0], o, axis=1)
            if cy is not None:
                out[:-o, :, 2] = cy / area[:-o]
                out[o:, :, 3] = cy / area[o:]
            return out

        recycle = links((1, *_exchange_terms(grid, .55, 1)))
        smooth = links((1, *_exchange_terms(grid, .10, 1)))
        self.links = [recycle]*3 + list(map(links, terms)) + [smooth]
        self.offsets = np.array([1]*3 + [t[0] for t in terms] + [1], np.int32)
        self.scratch = np.empty((3, *self.shape, 2), np.float32)
        self.ledger = np.empty((grid.h, 7))
        self.cells = None

    def pack(self, op):
        """Discard the projection closure and its double precision edges.

        A weather solve has six carriers per season. Only the compact edges
        need to stay live. Climate can reproject a state for the general
        solver if the kernel declines a step.
        """
        flow = getattr(op, "flow", None)
        if flow is None or flow["starts"] is None:
            return None
        starts, area = flow["starts"], flow["area"]
        if self.cells is None:
            self.cells = np.ascontiguousarray(flow["cells"], dtype=np.int32)
            # The reduced grid numbers consecutive runs of cells.
            self.members = np.searchsorted(self.cells.ravel(), np.arange(len(area)+1)).astype(np.int32)
        fraction = (flow["volume"] / np.repeat(area, np.diff(starts))).astype(np.float32)
        keep = flow["keep"].astype(np.float32)
        size = sum(a.nbytes for a in (starts, flow["donor"], fraction, keep))
        return _WeatherFlow(flow["substeps"], flow["reach"], starts, flow["donor"],
                            fraction, keep, dict(op.diagnostics, cached_flow_bytes=size))

    def advance(self, flow, air, sources, rain, evap, transpired, dry, ground_rain, budget):
        global _applied
        if flow is None:
            return None
        if np.isscalar(ground_rain):
            ground_rain = np.zeros(self.shape)
        q = np.empty(self.shape)
        planes = self.fixed + [air["ocean"], air["recycled"], rain, sources["ocean"],
                               sources["recycled"], evap, transpired,
                               None if np.isscalar(dry) else dry, ground_rain, q]
        if any(a is not None and (a.dtype != np.float64 or a.shape != self.shape
                                  or not a.flags.c_contiguous) for a in planes):
            return None
        ptrs = (ctypes.c_void_p * len(planes))(*(None if a is None else a.ctypes.data for a in planes))
        status = self.fn(*self.shape, threads(), flow.keep.size, flow.steps, flow.reach,
                         flow.starts.ctypes.data, flow.donor.ctypes.data, self.cells.ctypes.data,
                         self.members.ctypes.data, flow.fraction.ctypes.data, flow.keep.ctypes.data,
                         ptrs, self.scratch.ctypes.data, _addresses(self.links),
                         self.offsets.ctypes.data, self.heat.ctypes.data, self.ledger.ctypes.data)
        if status:
            return None
        _applied += 2
        before, moved, evaporated, fallen, given, mixed, end = self.ledger.sum(axis=0)
        budget["ocean_evaporation"] += evaporated
        budget["precipitation"] += fallen
        budget["recycled_evapotranspiration"] += given
        for name, drift in (("advection", moved-before),
                            ("eddy_mix", mixed-(moved+evaporated-fallen+given)),
                            ("grid_smooth", end-mixed)):
            budget["numerical_transport_adjustment"] += drift
            budget[f"transport_{name}_signed"] += drift
            budget[f"transport_{name}_gross_absolute"] += abs(drift)
        return q, ground_rain
