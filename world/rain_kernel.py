"""The moisture solve's step arithmetic, compiled, with the NumPy as the fallback.

Each of a climate solve's hundreds of steps (``Climate.precipitation`` in
world/climate.py) runs a chain of some forty whole-plane NumPy operations
between its transports: the sea's evaporation, the lifts, the rain taken
from every tracer, the land's return, and the sums and totals of the
tracers. Each operator is a pass over the planet and a temporary. The
compiled library that carries the moisture transport (native/atlas_transport,
built and bundled by desktop/build/build.py) also carries that chain, cell
by cell: the same products, sums and NaN-propagating maxima in the same
order, so every value is the one NumPy computes (tests/test_rain_kernel.py).
The slope condensation's ``exp`` stays NumPy's, between two calls, so no
other maths library stands in for it.

Absence is never an error: without the library, with one built from older
source, or for any call it refuses, NumPy computes the step. For measurement:

    ATLAS_RAIN_KERNEL=0     always use NumPy
"""

from __future__ import annotations

import contextlib
import ctypes
import os
import threading
from typing import Any, Dict, Optional, Sequence

import numpy as np

ENV = "ATLAS_RAIN_KERNEL"

#: ``CVX_RAIN_VERSION`` in native/atlas_transport/atlas_transport.c.
VERSION = 1

_lock = threading.Lock()
_library: Any = None
_looked = False
_scope = threading.local()


def enabled() -> bool:
    value = os.environ.get(ENV, "").strip().lower()
    return value not in {"0", "false", "no", "off"}


@contextlib.contextmanager
def numpy_only():
    """This thread's moisture steps in NumPy for the duration (the reference)."""
    previous = getattr(_scope, "numpy", False)
    _scope.numpy = True
    try:
        yield
    finally:
        _scope.numpy = previous


def _load() -> Any:
    global _library, _looked
    if getattr(_scope, "numpy", False):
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
                library.cvx_rain_version.restype = ctypes.c_int
                library.cvx_rain_version.argtypes = []
                pointer, size, real = ctypes.c_void_p, ctypes.c_int64, ctypes.c_double
                library.cvx_rain_lift.restype = real
                library.cvx_rain_lift.argtypes = (
                    [size, pointer, pointer, pointer, real, pointer, size]
                    + [pointer] * 8 + [real] + [pointer] * 7 + [ctypes.c_int])
                library.cvx_rain_fall.restype = real
                library.cvx_rain_fall.argtypes = (
                    [size, pointer, pointer, pointer, size, pointer, pointer, pointer,
                     pointer, ctypes.c_int] + [pointer] * 7 + [ctypes.c_int])
                library.cvx_rain_return.restype = None
                library.cvx_rain_return.argtypes = [size] + [pointer] * 6
                library.cvx_rain_sum.restype = real
                library.cvx_rain_sum.argtypes = [size, size, pointer, pointer, pointer]
                library.cvx_rain_any.restype = ctypes.c_int
                library.cvx_rain_any.argtypes = [pointer, size]
                if library.cvx_rain_version() != VERSION:
                    library = None
        except (OSError, AttributeError, ValueError, TypeError):
            library = None
        _library = library if enabled() else None
        _looked = True
        return _library


def available() -> bool:
    return _load() is not None


def summary() -> str:
    """One plain line for a log: whether this process steps the moisture compiled."""
    if not enabled():
        return f"off ({ENV}=0); NumPy steps the moisture"
    return "compiled" if available() else "not in the library; NumPy steps the moisture"


def _plane(value, shape) -> bool:
    return (isinstance(value, np.ndarray) and value.dtype == np.float64
            and value.shape == shape and value.flags.c_contiguous)


def _pointers(planes: Sequence[np.ndarray]):
    return (ctypes.c_void_p * len(planes))(*[plane.ctypes.data for plane in planes])


def any_nonzero(value) -> bool:
    """``bool(np.any(value))``, stopping at the first nonzero cell."""
    library = _load()
    if (library is None or not isinstance(value, np.ndarray) or value.dtype != np.float64
            or not value.flags.c_contiguous):
        return bool(np.any(value))
    return bool(library.cvx_rain_any(value.ctypes.data, value.size))


class Step:
    """One solve's fixed planes, held for the compiled step.

    ``Step.prepare`` returns None unless every plane is a contiguous float64
    plane of the solve's shape and the area totals are the kernel's
    (``grid_kernel.sums_agree``); each call returns None when a moving plane
    is not, and the caller then takes the NumPy step.
    """

    def __init__(self, library, shape, area, fixed: Dict[str, np.ndarray], rate, iced,
                 ice_qsat, ice_rate, land_store):
        self._library = library
        self.shape = shape
        self.size = int(np.prod(shape))
        self._area = area
        self._fixed = fixed
        self._rate = float(rate)
        self._iced = iced
        self._ice_qsat = ice_qsat
        self._ice_rate = ice_rate
        self._land_store = land_store

    @classmethod
    def prepare(cls, area, *, qsat_sea, sea_uptake, base_lift, qsat_cap, front_capacity,
                storm_lift, slope_lift, land_recycle, land_store, rate, iced, ice_qsat,
                ice_rate) -> Optional["Step"]:
        library = _load()
        if library is None or not _plane(area, area.shape if isinstance(area, np.ndarray) else None):
            return None
        from . import grid_kernel
        if not grid_kernel.sums_agree():
            return None
        shape = area.shape
        fixed = dict(qsat_sea=qsat_sea, sea_uptake=sea_uptake, base_lift=base_lift,
                     qsat_cap=qsat_cap, front_capacity=front_capacity, storm_lift=storm_lift,
                     slope_lift=slope_lift, land_recycle=land_recycle)
        if not all(_plane(value, shape) for value in fixed.values()):
            return None
        if land_store is not None and not _plane(land_store, shape):
            return None
        iced = np.asarray(iced)
        if (iced.dtype != np.int64 or iced.ndim != 1 or not iced.flags.c_contiguous
                or any(not isinstance(x, np.ndarray) or x.dtype != np.float64 or x.ndim != 1
                       or x.shape != iced.shape or not x.flags.c_contiguous
                       for x in (ice_qsat, ice_rate))
                or (iced.size and (int(iced[0]) < 0 or int(iced[-1]) >= area.size
                                   or not bool(np.all(iced[1:] > iced[:-1]))))):
            return None
        return cls(library, shape, area, fixed, rate, iced, ice_qsat, ice_rate, land_store)

    def _keep(self, ground_keep):
        if isinstance(ground_keep, np.ndarray):
            return (ground_keep, 1.0) if _plane(ground_keep, self.shape) else (None, None)
        if isinstance(ground_keep, float):
            return None, ground_keep
        return None, None

    def rain(self, q, tracers: Sequence[np.ndarray], sources: Sequence[np.ndarray], precip,
             evaporated, transpired, ground_keep, ground_rain):
        """One step's evaporation, lifts and rain, and the land's unmixed
        return; or None, having changed nothing.

        ``tracers`` are the air's tracer planes, the sea's first, and
        ``sources`` the rain each has given; both, ``precip``,
        ``evaporated`` and ``transpired`` are added to in place, as the
        NumPy step adds to them. ``ground_rain`` is the running plane, or
        0.0 to start one. Returns (q after the rain, p, returned, the
        evaporation's total, p's total, the ground rain).
        """
        keep_plane, keep_scalar = self._keep(ground_keep)
        planes = (q, precip, evaporated, transpired, *tracers, *sources)
        if (keep_scalar is None or not tracers or len(tracers) != len(sources)
                or not all(_plane(x, self.shape) for x in planes)):
            return None
        fresh = not isinstance(ground_rain, np.ndarray)
        if fresh:
            ground_rain = np.empty(self.shape)
        elif not _plane(ground_rain, self.shape):
            return None
        f, area = self._fixed, self._area.ctypes.data
        # Split as the season's transports are (world/transport_kernel.py);
        # bands of cells, so the count never changes a number.
        from .transport_kernel import threads as kernel_threads
        threads = kernel_threads()
        evap = np.empty(self.shape)
        moist = np.empty(self.shape)
        dry = np.empty(self.shape)
        kept = np.empty(self.shape)
        evaporation = self._library.cvx_rain_lift(
            self.size, q.ctypes.data, f["qsat_sea"].ctypes.data, f["sea_uptake"].ctypes.data,
            self._rate, self._iced.ctypes.data, self._iced.size, self._ice_qsat.ctypes.data,
            self._ice_rate.ctypes.data, f["base_lift"].ctypes.data, f["qsat_cap"].ctypes.data,
            f["front_capacity"].ctypes.data, f["storm_lift"].ctypes.data,
            f["slope_lift"].ctypes.data,
            None if keep_plane is None else keep_plane.ctypes.data, keep_scalar, area,
            evap.ctypes.data, moist.ctypes.data, tracers[0].ctypes.data,
            evaporated.ctypes.data, dry.ctypes.data, kept.ctypes.data, threads)
        # The slope condensation's exp is NumPy's own, in the step's place.
        np.exp(kept, out=kept)
        p = evap  # the evaporation's plane is free again
        rained = np.empty(self.shape)
        returned = np.empty(self.shape)
        store = self._land_store
        fallen = self._library.cvx_rain_fall(
            self.size, moist.ctypes.data, dry.ctypes.data, kept.ctypes.data, len(tracers),
            _pointers(tracers), _pointers(sources), precip.ctypes.data,
            ground_rain.ctypes.data, int(fresh), self._fixed["land_recycle"].ctypes.data,
            None if store is None else store.ctypes.data, transpired.ctypes.data, area,
            p.ctypes.data, rained.ctypes.data, returned.ctypes.data, threads)
        return rained, p, returned, float(evaporation), float(fallen), ground_rain

    def give_back(self, q, returned, recycled):
        """The mixed return into the air: (q after it, returned's total,
        the new q's total), or None."""
        if not all(_plane(x, self.shape) for x in (q, returned, recycled)):
            return None
        moist = np.empty(self.shape)
        totals = np.empty(2)
        self._library.cvx_rain_return(self.size, q.ctypes.data, returned.ctypes.data,
                                      recycled.ctypes.data, self._area.ctypes.data,
                                      moist.ctypes.data, totals.ctypes.data)
        return moist, float(totals[0]), float(totals[1])

    def summed(self, planes: Sequence[np.ndarray]):
        """``sum(planes)`` as Python adds them, and its area total, or None."""
        if not planes or not all(_plane(x, self.shape) for x in planes):
            return None
        out = np.empty(self.shape)
        total = self._library.cvx_rain_sum(self.size, len(planes), _pointers(planes),
                                           self._area.ctypes.data, out.ctypes.data)
        return out, float(total)


def _numpy_step(fixed, rate, iced, ice_qsat, ice_rate, q, tracers, sources, precip, evaporated,
                transpired, ground_keep, ground_rain, area):
    """The step as world/climate.py writes it in NumPy, for the self-check."""
    evap = rate * np.maximum(fixed["qsat_sea"] - q, 0.0) * fixed["sea_uptake"]
    evap.flat[iced] += np.maximum(ice_qsat - q.flat[iced], 0.0) * ice_rate
    q = q + evap
    tracers[0] += evap
    evaporated += evap
    evaporation = float(np.sum(evap * area))
    lift = fixed["base_lift"] + np.maximum(q - fixed["qsat_cap"], 0.0) * 0.30
    saturation = np.clip(q / fixed["front_capacity"], 0.0, 1.0)
    lift = lift + fixed["storm_lift"] * saturation
    lift = lift * ground_keep
    rain_fraction = 1.0 - (1.0 - np.clip(lift, 0.0, 0.9)) * np.exp(
        -fixed["slope_lift"] * ground_keep * saturation)
    p = q * rain_fraction
    for tracer, source in zip(tracers, sources):
        source += tracer * rain_fraction
        tracer *= 1 - rain_fraction
    q = q - p
    precip += p
    fallen = float(np.sum(p * area))
    ground_rain = ground_rain + p
    returned = p * fixed["land_recycle"]
    transpired += returned
    return q, p, returned, evaporation, fallen, ground_rain


def _same(a, b) -> bool:
    """Two totals bit for bit (a NaN is its own)."""
    return np.float64(a).tobytes() == np.float64(b).tobytes()


def self_check() -> Optional[str]:
    """Why the loaded library's moisture step differs from NumPy's, or None.

    For the build's check of the library (world/transport_kernel.self_check):
    two steps on a small plane with NaNs, sea ice and a dry cell, both ways,
    must agree on every bit of every plane and total.
    """
    if not enabled():
        return f"its moisture step is off ({ENV}=0)"
    if _load() is None:
        return "it lacks the moisture step (built from older source?)"
    from . import grid_kernel
    if not grid_kernel.sums_agree():
        return None
    rng = np.random.default_rng(20261110)
    # Big enough to split into bands (CVX_MIN_BAND_CELLS) when threads are given.
    shape = (97, 211)
    area = rng.uniform(50.0, 900.0, shape)
    names = ("qsat_sea", "sea_uptake", "base_lift", "qsat_cap", "front_capacity",
             "storm_lift", "slope_lift", "land_recycle")
    fixed = {name: rng.uniform(0.0, 2.0, shape) for name in names}
    fixed["front_capacity"] += 0.05
    fixed["qsat_sea"][3, 4] = np.nan
    iced = np.flatnonzero(rng.uniform(size=area.size) > 0.8)
    ice_qsat, ice_rate = rng.uniform(size=iced.size), rng.uniform(size=iced.size)
    step = Step.prepare(area, land_store=None, rate=0.07, iced=iced, ice_qsat=ice_qsat,
                        ice_rate=ice_rate, **fixed)
    if step is None:
        return "its moisture step refuses an ordinary call"
    # The air, three tracers, their rain, the rain, the sea's and the land's
    # sources, and a running ground rain.
    start = [rng.uniform(0.0, 1.5, shape) for _ in range(11)]
    start[0][0, 0] = 0.0
    compiled = [plane.copy() for plane in start]
    reference = [plane.copy() for plane in start]
    keep = rng.uniform(0.5, 1.0, shape)
    for ground_keep, fresh in ((1.0, True), (keep, False)):
        rained = step.rain(compiled[0], compiled[1:4], compiled[4:7], compiled[7], compiled[8],
                           compiled[9], ground_keep, 0.0 if fresh else compiled[10])
        want = _numpy_step(fixed, 0.07, iced, ice_qsat, ice_rate, reference[0], reference[1:4],
                           reference[4:7], reference[7], reference[8], reference[9],
                           ground_keep, 0.0 if fresh else reference[10], area)
        if rained is None:
            return "its moisture step refuses an ordinary call"
        for got, expected in zip(rained, want):
            if np.asarray(got).tobytes() != np.asarray(expected).tobytes():
                return "its moisture step does not reproduce NumPy's"
        for got, expected in zip(compiled[:10], reference[:10]):
            if got.tobytes() != expected.tobytes():
                return "its moisture step does not reproduce NumPy's"
        compiled[0], reference[0] = rained[0], want[0]
    given = step.give_back(compiled[0], compiled[5], compiled[2])
    q = reference[0] + reference[5]
    reference[2] += reference[5]
    if (given is None or given[0].tobytes() != q.tobytes()
            or compiled[2].tobytes() != reference[2].tobytes()
            or not _same(given[1], np.sum(reference[5] * area))
            or not _same(given[2], np.sum(q * area))):
        return "its moisture return does not reproduce NumPy's"
    summed = step.summed(compiled[1:4])
    if summed is None or summed[0].tobytes() != sum(reference[1:4]).tobytes():
        return "its tracer sums do not add up as Python's do"
    if any_nonzero(np.zeros(5)) or not any_nonzero(np.array([0.0, np.nan])):
        return "its zero test does not answer as np.any does"
    return None
