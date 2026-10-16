"""Optional compiled transport kernel, with the NumPy reference as the fallback.

The Full-resolution climate stage spends most of its wall clock in one operator
(`world/moisture_transport.py`, `projected_sampler` -> `apply`): explicit
substeps of a conservative gather/scatter whose NumPy form holds the
interpreter lock, so the season workers take turns. The compiled kernel below
performs the same arithmetic with the carrier's incoming edges grouped by
receiver, which turns each cell's bin into one sequential run. It reproduces
the NumPy reference **bit for bit** (tests/test_moisture_transport_kernel.py) and
releases the interpreter lock, so an ordinary run keeps its numbers and gains
the machine's cores.

Absence is never an error. A source checkout without the compiled library, a
platform the library was not built for, a grid below the covered size, or any
failure inside it falls back to the unchanged NumPy path. The environment
override exists for measurement and support:

    ATLAS_TRANSPORT=0        force the NumPy reference path
    ATLAS_TRANSPORT=1        use the kernel wherever it applies (default)
    ATLAS_TRANSPORT_LIBRARY  load this library instead of the bundled one
"""

from __future__ import annotations

import ctypes
import os
import sys
import threading
from pathlib import Path
from typing import Any, Optional

import numpy as np

ENV = "ATLAS_TRANSPORT"
LIBRARY_ENV = "ATLAS_TRANSPORT_LIBRARY"

#: Every committed tier is covered. Measured on an Apple M5 Pro at each tier's
#: own solver budget, one whole climate solve, bit-identical both ways: Full
#: (779,502 carrier cells) about 1.9x, Quick (194,850) 19.9 s -> 9.9 s, Sketch
#: (48,698) 2.2 s -> 1.7 s. Previews and test fixtures on smaller grids stay on
#: the reference path, where the kernel has not been measured.
MIN_CELLS = 40_000

_NAMES = {"darwin": "libcartovox_transport.dylib",
          "win32": "cartovox_transport.dll"}
_DEFAULT_NAME = "libcartovox_transport.so"

_lock = threading.RLock()
_library: Any = None
_looked = False
_reason = "not looked for yet"
_path: Optional[str] = None
_applied = 0  # whole transports the kernel completed in this process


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
            double_p = np.ctypeslib.ndpointer(dtype=np.float64,
                                              flags="C_CONTIGUOUS")
            library.cvx_substep_by_receiver.restype = None
            library.cvx_substep_by_receiver.argtypes = [
                long_p, double_p, double_p, double_p, long_p,
                double_p, double_p, ctypes.c_int64,
            ]
            library.cvx_transport_parallel.restype = ctypes.c_int
            library.cvx_transport_parallel.argtypes = []
            library.cvx_substep2_by_receiver.restype = None
            library.cvx_substep2_by_receiver.argtypes = [
                long_p, double_p, double_p, double_p, long_p,
                double_p, double_p, double_p, double_p, ctypes.c_int64,
            ]
            library.cvx_exchange_offset.restype = None
            library.cvx_exchange_offset.argtypes = [
                double_p, double_p, double_p, ctypes.c_void_p, double_p,
                double_p, ctypes.c_int64, ctypes.c_int64, ctypes.c_int64,
            ]
        except (OSError, AttributeError, ValueError, TypeError) as exc:
            _reason = f"could not be loaded: {exc}"
            return None
        _library = library
        _reason = "loaded"
        return _library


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
    return int(cells) >= MIN_CELLS and available()


def status() -> dict[str, Any]:
    """What the kernel is doing here, for provenance and support."""
    if enabled():
        _load()
    return {"requested": enabled(), "available": _library is not None,
            "usable": usable(MIN_CELLS) if _library is not None else False,
            "precision": "float64, identical to the NumPy reference",
            "minimum_cells": MIN_CELLS,
            "environment_override": ENV in os.environ,
            "path": _path, "reason": _reason}


def summary() -> str:
    """One plain line for a log: whether this process can use the kernel."""
    state = status()
    if not state["requested"]:
        return f"off ({ENV}=0); the NumPy path runs"
    if state["available"]:
        return f"loaded from {state['path']}"
    return f"not loaded ({state['reason']}); the NumPy path runs"


def applied() -> int:
    """Whole transports the kernel has completed in this process so far."""
    return _applied


def build_line(used: bool) -> str:
    """The generation log's line on how this build's moisture moved."""
    if used:
        return "climate transport: compiled kernel, same numbers as the NumPy path"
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
    got = np.empty(3)
    try:
        library.cvx_substep_by_receiver(grouped_donor, grouped_volume, keep, area,
                                        starts, q, got, 3)
    except (OSError, RuntimeError, ValueError, TypeError, ctypes.ArgumentError) as exc:
        return {"ok": False, "path": _path, "reason": f"a call failed ({exc})"}
    if not np.array_equal(got, expected):
        return {"ok": False, "path": _path,
                "reason": "it does not reproduce the NumPy reference"}
    pair = (np.empty(3), np.empty(3))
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
    mixed = np.empty_like(exchange_field)
    try:
        library.cvx_substep2_by_receiver(grouped_donor, grouped_volume, keep,
                                         area, starts, q, q[::-1].copy(),
                                         pair[0], pair[1], 3)
        library.cvx_exchange_offset(exchange_field, mixed, cx,
                                    cy.ctypes.data_as(ctypes.c_void_p),
                                    retain, exchange_area, 2, 3, 1)
    except (OSError, RuntimeError, ValueError, TypeError, ctypes.ArgumentError) as exc:
        return {"ok": False, "path": _path, "reason": f"a call failed ({exc})"}
    reversed_q = q[::-1].copy()
    if not (np.array_equal(pair[0], expected) and np.array_equal(
            pair[1], keep * reversed_q + np.bincount(
                receiver, weights=volume * reversed_q[donor], minlength=3) / area)
            and np.array_equal(mixed, exchange_field * retain
                               + incoming / exchange_area)):
        return {"ok": False, "path": _path,
                "reason": "it does not reproduce the NumPy reference"}
    return {"ok": True, "path": _path, "reason": "loaded"}


def receiver_groups(receiver: np.ndarray, donor: np.ndarray,
                    volume: np.ndarray, cells: int
                    ) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Order edges so every cell's incoming edges are one contiguous run.

    ``starts[c]..starts[c+1]`` is then cell ``c``'s incoming range, which is
    what makes the kernel's accumulation one sequential run per cell. A stable
    sort keeps equal-receiver edges in their original relative order, so each
    cell's sum is accumulated in exactly the order the reference's
    ``np.bincount`` accumulates it.
    """
    order = np.argsort(receiver, kind="stable")
    counts = np.bincount(receiver, minlength=int(cells))
    starts = np.zeros(len(counts) + 1, dtype=np.int64)
    np.cumsum(counts, out=starts[1:])
    return (starts,
            np.ascontiguousarray(donor[order]),
            np.ascontiguousarray(volume[order]))


def run_substeps(donor: np.ndarray, volume: np.ndarray, keep: np.ndarray,
                 area: np.ndarray, starts: np.ndarray, q: np.ndarray,
                 substeps: int, pace=None) -> Optional[np.ndarray]:
    """Advance humidity by ``substeps`` of the conservative recurrence.

    Returns the advanced humidity on the carrier grid, or ``None`` when the
    caller must use its own NumPy path. ``q`` is never modified.

    ``pace``, if given, is called with a 0..1 fraction as the substeps land.
    Its failures are swallowed: reporting must never be able to stop a solve.
    """
    advanced = run_substeps_many(donor, volume, keep, area, starts, (q,),
                                 substeps, pace=pace)
    return None if advanced is None else advanced[0]


def run_substeps_many(donor: np.ndarray, volume: np.ndarray, keep: np.ndarray,
                      area: np.ndarray, starts: np.ndarray, fields,
                      substeps: int, pace=None, minimum: Optional[int] = None
                      ) -> Optional[list]:
    """``run_substeps`` for several tracers carried by the same flow.

    Pairs go through the two-tracer kernel, which reads each edge once for
    both; every tracer's arithmetic is the single-tracer recurrence exactly.
    Returns the advanced tracers in order, or ``None`` for the NumPy path.
    ``minimum`` replaces ``MIN_CELLS`` for a carrier that is part of a
    larger one (a window of the planet), whose own size says nothing.
    """
    global _applied
    fields = list(fields)
    if substeps < 1 or not fields or not available() or fields[0].shape[0] < (
            MIN_CELLS if minimum is None else int(minimum)):
        return None
    library = _load()
    if library is None:
        return None
    try:
        sources = [np.ascontiguousarray(q, dtype=np.float64).copy()
                   for q in fields]
        targets = [np.empty_like(source) for source in sources]
    except (ValueError, MemoryError, TypeError):
        return None
    cells = sources[0].shape[0]
    try:
        for step in range(int(substeps)):
            first = 0
            while first < len(sources):
                if first + 1 < len(sources):
                    library.cvx_substep2_by_receiver(
                        donor, volume, keep, area, starts,
                        sources[first], sources[first + 1],
                        targets[first], targets[first + 1], cells)
                    first += 2
                else:
                    library.cvx_substep_by_receiver(
                        donor, volume, keep, area, starts,
                        sources[first], targets[first], cells)
                    first += 1
            sources, targets = targets, sources
            if pace is not None:
                # An author's cancellation travels out through `pace` and must
                # keep travelling; only the caller's own reporting failures are
                # its business to swallow.
                pace((step + 1) / substeps)
        with _lock:
            _applied += len(sources)
        return sources
    except _CANCELLED as exc:
        raise exc
    except (OSError, RuntimeError, ValueError, MemoryError, TypeError,
            ctypes.ArgumentError, OverflowError) as exc:
        # A kernel failure must never fail a world: the caller's NumPy path
        # produces exactly the numbers it always did.
        _discard(f"a call failed, using the reference path ({exc})")
        return None


def exchange_offset(source: np.ndarray, cx: np.ndarray, cy: Optional[np.ndarray],
                    retain: np.ndarray, area: np.ndarray, offset: int
                    ) -> Optional[np.ndarray]:
    """One offset of ``moisture_transport.exchange_mix``, or ``None``.

    ``cx``, ``cy`` and ``retain`` are the grid-only terms the NumPy form
    rebuilds on every call (``moisture_transport._exchange_terms``); the
    result is bit for bit that form's. ``None`` means the caller's NumPy path.
    """
    if source.ndim != 2 or not usable(source.size):
        return None
    library = _load()
    if library is None:
        return None
    h, w = source.shape
    try:
        source = np.ascontiguousarray(source, dtype=np.float64)
        target = np.empty_like(source)
        library.cvx_exchange_offset(
            source, target, cx,
            None if cy is None else cy.ctypes.data_as(ctypes.c_void_p),
            retain, area, h, w, int(offset))
        return target
    except _CANCELLED as exc:
        raise exc
    except (OSError, RuntimeError, ValueError, MemoryError, TypeError,
            ctypes.ArgumentError, OverflowError) as exc:
        _discard(f"a call failed, using the reference path ({exc})")
        return None
