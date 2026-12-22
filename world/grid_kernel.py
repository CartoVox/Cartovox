"""The sphere grid's noise and smoothing, compiled, with the NumPy as the fallback.

A build samples ``Noise3D`` (world/sphere.py) about a hundred times over the
whole grid, most of them six-octave fractal sums, and the NumPy form makes
some forty whole-planet passes per octave; the climate smooths its fields
(``Grid.smooth``) a few thousand passes a build, sixteen whole-plane NumPy
operations a pass. The compiled library that carries the moisture transport
(native/atlas_transport, built and bundled by desktop/build/build.py) also
carries both, point by point: the same floor and int32 hashing, the same
products and sums in the same order, so every value is the one NumPy
computes (tests/test_grid_kernel.py).

Absence is never an error: without the library, with one built from older
source, or for any call it refuses, NumPy computes them. For measurement:

    ATLAS_GRID_KERNEL=0     always use NumPy
"""

from __future__ import annotations

import contextlib
import ctypes
import os
import threading
from typing import Any, Optional, Sequence

import numpy as np

ENV = "ATLAS_GRID_KERNEL"

#: ``CVX_GRID_VERSION`` in native/atlas_transport/atlas_transport.c.
VERSION = 2

#: Coordinates the kernel takes: floor() of anything this size fits int32
#: the way NumPy's cast does.
LIMIT = float(2 ** 30)

_lock = threading.Lock()
_library: Any = None
_looked = False
_scope = threading.local()
#: Whether this machine's NumPy sums a run in the order the kernel does
#: (``sums_agree``), asked once.
_sums: Optional[bool] = None


def enabled() -> bool:
    value = os.environ.get(ENV, "").strip().lower()
    return value not in {"0", "false", "no", "off"}


@contextlib.contextmanager
def numpy_only():
    """This thread's noise and smoothing in NumPy for the duration (the reference)."""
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
                library.cvx_grid_version.restype = ctypes.c_int
                library.cvx_grid_version.argtypes = []
                pointer, size = ctypes.c_void_p, ctypes.c_int64
                library.cvx_smooth_threads.restype = ctypes.c_int
                library.cvx_smooth_threads.argtypes = [
                    pointer, pointer, size, size, size, size, ctypes.c_double,
                    ctypes.c_double, ctypes.c_int]
                library.cvx_along_wind_threads.restype = ctypes.c_int
                library.cvx_along_wind_threads.argtypes = [
                    pointer, pointer, pointer, pointer, pointer, pointer, ctypes.c_double,
                    ctypes.c_double, ctypes.c_double, ctypes.c_double, size, size, pointer,
                    ctypes.c_int]
                library.cvx_bilinear_threads.restype = ctypes.c_int
                library.cvx_bilinear_threads.argtypes = [pointer] * 10 + [size, ctypes.c_int]
                library.cvx_numpy_sum_check.restype = ctypes.c_double
                library.cvx_numpy_sum_check.argtypes = [pointer, size]
                library.cvx_area_total.restype = ctypes.c_double
                library.cvx_area_total.argtypes = [pointer, pointer, size]
                library.cvx_distance_envelope.restype = ctypes.c_int
                library.cvx_distance_envelope.argtypes = [
                    pointer, pointer, pointer, size, size, size, pointer, ctypes.c_int]
                library.cvx_noise_threads.restype = ctypes.c_int
                library.cvx_noise_threads.argtypes = [
                    pointer, pointer, pointer, size, size, pointer, size, pointer,
                    pointer, pointer, ctypes.c_int, pointer, ctypes.c_int]
                if library.cvx_grid_version() != VERSION:
                    library = None
        except (OSError, AttributeError, ValueError, TypeError):
            library = None
        _library = library if enabled() else None
        _looked = True
        return _library


def available() -> bool:
    return _load() is not None


def summary() -> str:
    """One plain line for a log: whether this process samples noise and smooths compiled."""
    if not enabled():
        return f"off ({ENV}=0); NumPy samples the noise and smooths"
    return "compiled" if available() else "not in the library; NumPy samples the noise and smooths"


def _threads(size: int) -> int:
    """As many threads as NumPy's pieces would use (sphere.NOISE_WORKERS)."""
    from .sphere import NOISE_CHUNK, NOISE_WORKERS
    if size < 2 * NOISE_CHUNK:
        return 1
    from .generation_performance import current_limit
    from .transport_kernel import threads
    return min(NOISE_WORKERS, threads()) if current_limit() > 1 else 1


def _run(library, x, y, z, stride, count, perm, octaves, frequency, shift, amplitude,
         ridged) -> np.ndarray:
    out = np.empty(count)
    library.cvx_noise_threads(x, y, z, stride, count, perm.ctypes.data, octaves,
                              frequency.ctypes.data, shift.ctypes.data,
                              amplitude.ctypes.data, int(ridged), out.ctypes.data,
                              _threads(count))
    return out


def _perm(perm) -> Optional[np.ndarray]:
    # Every lookup is masked to 511, so the first 512 entries are the table.
    perm = np.asarray(perm)
    if perm.dtype != np.int32 or perm.ndim != 1 or perm.size < 512:
        return None
    perm = np.ascontiguousarray(perm[:512])
    return perm if perm.min() >= 0 else None


def sample(perm, x, y, z) -> Optional[np.ndarray]:
    """``Noise3D._sample(x, y, z)``; None when the kernel does not take the call."""
    library = _load()
    if library is None:
        return None
    perm = _perm(perm)
    if perm is None or not all(isinstance(part, np.ndarray) and part.dtype == np.float64
                               for part in (x, y, z)):
        return None
    if x.shape != y.shape or x.shape != z.shape:
        return None
    planes = [np.ascontiguousarray(part).reshape(-1) for part in (x, y, z)]
    for part in planes:
        if part.size and not (np.isfinite(part).all() and np.abs(part).max() < LIMIT):
            return None
    empty = np.zeros(1)
    out = _run(library, planes[0].ctypes.data, planes[1].ctypes.data, planes[2].ctypes.data,
               1, planes[0].size, perm, 0, empty, empty, empty, False)
    return out.reshape(x.shape)


def octave_sum(perm, xyz, frequency: Sequence[float], shift: Sequence[float],
               amplitude: Sequence[float], *, ridged: bool) -> Optional[np.ndarray]:
    """``Noise3D.fbm``'s (or ``ridged``'s) total before it is normalised:
    the sum over octaves of amplitude times the octave's noise (or its
    squared ridge) at ``xyz * frequency + shift``. None when the kernel does
    not take the call."""
    library = _load()
    if library is None:
        return None
    perm = _perm(perm)
    if perm is None or not isinstance(xyz, np.ndarray) or xyz.dtype != np.float64:
        return None
    if xyz.ndim < 1 or xyz.shape[-1] != 3 or not len(frequency):
        return None
    frequency = np.array(frequency, dtype=np.float64)
    shift = np.array(shift, dtype=np.float64)
    amplitude = np.array(amplitude, dtype=np.float64)
    points = np.ascontiguousarray(xyz).reshape(-1, 3)
    if points.size:
        if not (np.isfinite(points).all() and np.isfinite(frequency).all()
                and np.isfinite(shift).all()):
            return None
        reach = float(np.abs(points).max()) * float(np.abs(frequency).max()) + float(np.abs(shift).max())
        if not reach < LIMIT:
            return None
    base = points.ctypes.data
    step = ctypes.sizeof(ctypes.c_double)
    out = _run(library, base, base + step, base + 2 * step, 3, points.shape[0], perm,
               len(frequency), frequency, shift, amplitude, ridged)
    return out.reshape(xyz.shape[:-1])


def smooth(out: np.ndarray, grid_width: int, passes: int, weight: float) -> bool:
    """``Grid._stencil_cpu``'s passes over ``out`` (a C-contiguous float64
    plane the caller owns), in place. False when the kernel does not take
    the call, and ``out`` is then untouched."""
    library = _load()
    if library is None:
        return False
    if (not isinstance(out, np.ndarray) or out.dtype != np.float64 or out.ndim != 2
            or not out.flags.c_contiguous or not out.flags.writeable or not out.size):
        return False
    weight = float(weight)
    keep = 1.0 - weight
    h, w = out.shape
    scratch = np.empty_like(out)
    from .transport_kernel import threads
    return library.cvx_smooth_threads(out.ctypes.data, scratch.ctypes.data, h, w,
                                      int(grid_width) // 2, int(passes), keep, weight,
                                      threads()) == 0


def along_wind(field, lat, lon, across, east, north, step: float) -> Optional[np.ndarray]:
    """``Climate._along_wind``'s look-ahead of ``field``: ``lat`` and ``lon``
    the grid's planes, ``across`` its clamped cosine of latitude, ``east``
    and ``north`` the headings, ``step`` the arc in radians. None when the
    kernel does not take the call."""
    library = _load()
    if library is None:
        return None
    planes = [np.ascontiguousarray(part) for part in (field, lat, lon, across, east, north)]
    shape = planes[0].shape
    if len(shape) != 2 or not planes[0].size:
        return None
    for part in planes:
        if part.dtype != np.float64 or part.shape != shape or not np.isfinite(part).all():
            return None
    step = float(step)
    if not np.isfinite(step):
        return None
    h, w = shape
    out = np.empty(shape)
    from .transport_kernel import threads
    library.cvx_along_wind_threads(*(part.ctypes.data for part in planes), step,
                                   0.5 * np.pi, np.pi, 2.0 * np.pi, h, w, out.ctypes.data,
                                   threads())
    return out


class BilinearPlan:
    """A flow's four corners and weights, checked once, for :func:`bilinear`."""

    def __init__(self, size, corners, weights):
        self.size = size
        self.corners = corners
        self.weights = weights
        self.count = corners[0].size


def bilinear_plan(size: int, corners, weights) -> Optional[BilinearPlan]:
    """``Climate._advection_sampler``'s corners (four flat index planes) and
    weights (fx, gx, fy, gy), checked to lie inside a field of ``size``
    cells; None when the kernel will not take them."""
    if _load() is None:
        return None
    if len(corners) != 4 or len(weights) != 4:
        return None
    corners = [np.ascontiguousarray(part, dtype=np.int64).reshape(-1) for part in corners]
    weights = [np.ascontiguousarray(part).reshape(-1) for part in weights]
    count = corners[0].size
    if any(part.size != count for part in (*corners, *weights)):
        return None
    if any(part.dtype != np.float64 for part in weights):
        return None
    if count and any(part.min() < 0 or part.max() >= size for part in corners):
        return None
    return BilinearPlan(int(size), corners, weights)


def bilinear(plan: BilinearPlan, flat: np.ndarray) -> Optional[np.ndarray]:
    """The plan's weighted corners of ``flat`` (float64, ``plan.size``
    cells, contiguous); None when the kernel does not take the call."""
    library = _load()
    if library is None or not isinstance(flat, np.ndarray) or flat.dtype != np.float64:
        return None
    if flat.size != plan.size or flat.ndim != 1 or not flat.flags.c_contiguous:
        return None
    out = np.empty(plan.count)
    from .transport_kernel import threads
    library.cvx_bilinear_threads(flat.ctypes.data, *(part.ctypes.data for part in plan.corners),
                                 *(part.ctypes.data for part in plan.weights), out.ctypes.data,
                                 plan.count, threads())
    return out


def distance_envelope(a: np.ndarray, b: np.ndarray, tan_up: np.ndarray, rows: int,
                      width: int) -> Optional[np.ndarray]:
    """``sphere.jump_flood_distance``'s second pass: for every column the
    upper envelope of ``a cos p + b sin p`` over its ``rows`` seed rows, read
    at each of ``tan_up``'s latitudes. ``a`` is column-major (``rows``
    entries per column). Returns the winning row per (column, latitude) as
    a (width, len(tan_up)) int64 array, or None when the kernel does not
    take the call."""
    library = _load()
    if (library is None or rows < 1
            or any(not isinstance(x, np.ndarray) or x.dtype != np.float64
                   or not x.flags.c_contiguous for x in (a, b, tan_up))
            or a.size != rows * width or b.size != rows):
        return None
    best = np.empty((width, tan_up.size), dtype=np.int64)
    from .transport_kernel import threads
    if library.cvx_distance_envelope(a.ctypes.data, b.ctypes.data, tan_up.ctypes.data, rows,
                                     width, tan_up.size, best.ctypes.data, threads()):
        return None
    return best


def sums_agree(library: Any = None) -> bool:
    """Whether the kernel's pairwise sum is this NumPy's ``np.sum``, bit for bit.

    NumPy sums a contiguous run pairwise in blocks of 128 with eight
    accumulators; the kernel's area totals and depression sweeps reproduce
    that order. Asked once per process on runs of many lengths and scales:
    a NumPy that summed otherwise would make them differ, so they are then
    left to NumPy.
    """
    global _sums
    if _sums is not None:
        return _sums
    library = library if library is not None else _load()
    if library is None:
        return False
    rng = np.random.default_rng(20261110)
    agreed = True
    for n in (*range(1, 140), 255, 256, 257, 1000, 4099, 8192, 8193, 70001):
        values = rng.normal(size=n) * 10.0 ** rng.integers(-6, 9, size=n)
        if library.cvx_numpy_sum_check(values.ctypes.data, n) != float(np.sum(values)):
            agreed = False
            break
    _sums = agreed
    return agreed


def area_total(field, area) -> Optional[float]:
    """``Climate._area_total``: ``float(np.sum(field * area))`` of two
    float64 planes of one shape; None when the kernel does not take the call."""
    library = _load()
    if (library is None or not isinstance(field, np.ndarray) or not isinstance(area, np.ndarray)
            or field.dtype != np.float64 or area.dtype != np.float64
            or field.shape != area.shape or not field.flags.c_contiguous
            or not area.flags.c_contiguous or not sums_agree(library)):
        return None
    return float(library.cvx_area_total(field.ctypes.data, area.ctypes.data, field.size))


#: Fewer values than this are quicker in NumPy than through the call.
RAMP_VALUES = 4096


def smoothstep(edge0, denom, x) -> Optional[np.ndarray]:
    """``sphere.smoothstep``'s ramp of a float64 plane between two plain
    edges, bit for bit; None when the kernel does not take the call. The
    interpreter is free meanwhile, and nothing but the answer is allocated."""
    if (not isinstance(x, np.ndarray) or x.dtype != np.float64 or x.size < RAMP_VALUES
            or not x.flags.c_contiguous or not isinstance(edge0, (int, float))
            or not isinstance(denom, (int, float))):
        return None
    library = _load()
    ramp = None if library is None else getattr(library, "cvx_smoothstep", None)
    if ramp is None:
        return None
    if ramp.argtypes is None:
        ramp.restype = None
        ramp.argtypes = [ctypes.c_void_p, ctypes.c_double, ctypes.c_double, ctypes.c_void_p,
                         ctypes.c_int64]
    out = np.empty(x.shape)
    ramp(x.ctypes.data, edge0, denom, out.ctypes.data, x.size)
    return out


def self_check() -> Optional[str]:
    """Why the loaded library's noise or smoothing differs from NumPy's, or None.

    For the build's check of the library (world/transport_kernel.self_check):
    a plain sample over negative and positive coordinates, an fbm, a ridged
    sum and smoothing passes on small spheres, both ways, must agree on
    every bit.
    """
    if not enabled():
        return f"its noise is off ({ENV}=0)"
    if _load() is None:
        return "it lacks the noise (built from older source?)"
    from .sphere import Grid, Noise3D
    noise = Noise3D(20261110)
    rng = np.random.default_rng(20261110)
    x, y, z = (rng.normal(0.0, 40.0, (17, 23)) for _ in range(3))
    xyz = Grid(48, 24, 6371.0).xyz
    if (sample(noise.perm, x, y, z) is None
            or octave_sum(noise.perm, xyz, [2.0], [0.0], [1.0], ridged=False) is None):
        return "its noise refuses an ordinary call"
    kernel = (noise.sample(x, y, z), noise.fbm(xyz, 6), noise.ridged(xyz, 5, offset=3.5))
    with numpy_only():
        reference = (noise.sample(x, y, z), noise.fbm(xyz, 6), noise.ridged(xyz, 5, offset=3.5))
    for a, b in zip(kernel, reference):
        if a.shape != b.shape or a.tobytes() != b.tobytes():
            return "its noise does not reproduce NumPy's"
    if not sums_agree():
        return "its sums do not add up as NumPy's do"
    for width, height in ((48, 24), (7, 1), (9, 2)):
        grid = Grid(width, height, 6371.0)
        field = rng.normal(0.0, 1.0, (height, width))
        field[0, 0] = -0.0
        plane = field.copy()
        if not smooth(plane, width, 3, 0.4):
            return "its smoothing refuses an ordinary call"
        with numpy_only():
            if plane.tobytes() != grid._stencil_cpu(field, 3, 0.4).tobytes():
                return "its smoothing does not reproduce NumPy's"
    from .sphere import smoothstep as ramp
    values = rng.normal(0.0, 1.0, RAMP_VALUES)
    values[:4] = np.nan, -0.0, np.inf, -np.inf
    # An older library lacks the ramp and NumPy draws it: no fault.
    if hasattr(_library, "cvx_smoothstep"):
        for edges in ((-0.7, 1.3), (0.9, -0.2)):
            compiled = ramp(*edges, values)
            with numpy_only():
                if compiled.tobytes() != ramp(*edges, values).tobytes():
                    return "its ramp does not reproduce NumPy's"
    from .sphere import jump_flood_distance
    grid = Grid(48, 24, 6371.0)
    mask = rng.random((24, 48)) < 0.2
    compiled = jump_flood_distance(grid, mask)
    with numpy_only():
        reference = jump_flood_distance(grid, mask)
    if any(a.tobytes() != b.tobytes() for a, b in zip(compiled, reference)):
        return "its distance transform does not reproduce NumPy's"
    return None


def blocking(grid, envelope, across, east, north, climb, rotation, distances, buoyancy, vapour):
    """Maximum blocked fraction across all look-aheads, in a single pass."""
    from .transport_kernel import _addresses, threads

    fn = getattr(_load(), 'cvx_blocking_v1', None)
    if fn is None:
        return None
    shape = (grid.h, grid.w)
    planes = [np.ascontiguousarray(x) for x in (
        envelope, grid.lat2d, grid.lon2d, across, east, north, climb, rotation)]
    if any(a.shape != shape or a.dtype != np.float64 or not np.isfinite(a).all()
           for a in planes):
        return None
    km = np.ascontiguousarray(distances, dtype=float)
    if not np.isfinite(km).all() or grid.radius_km <= 0:
        return None
    ptr = ctypes.c_void_p
    fn.argtypes = ([ctypes.c_int]*3 + [ptr, ptr, ctypes.c_int] +
                   [ctypes.c_double]*4 + [ptr])
    fn.restype = ctypes.c_int
    out = np.empty(shape)
    fn(*shape, threads(), _addresses(planes), km.ctypes.data, km.size,
       grid.radius_km, buoyancy, vapour, np.pi, out.ctypes.data)
    return out


def surface_equilibrium(sample, source, ocean, steps, *, sea=None, offsets=None,
                        strength=0., decay=0.):
    """Batch the fixed semi-Lagrangian map for surface heat or marine air.

    Check cancellation and convergence after each eight applications. The
    tracer and the temperature both contract: bilinear interpolation and
    wet-only mixing average neighbours, then restoration damps the error.
    A batch ends early only if even the largest cell change is negligible.
    The reference loop remains available for other samplers and grids.
    """
    from .transport_kernel import threads, _addresses
    from .progress import active_check

    fn = getattr(_load(), "cvx_surface_v1", None)
    plan = getattr(sample, "plan", None)
    if (fn is None or not isinstance(plan, BilinearPlan) or steps < 1
            or (sea is None) == (offsets is None) or (sea is not None and len(sea) != 3)
            or ocean.dtype != bool or ocean.shape != source.shape or plan.count != plan.size
            or source.ndim != 2 or source.size != plan.size or min(source.shape) < 2):
        return None
    if sea is not None:
        fixed = [source, ocean, *sea]
        distance = None
    else:
        fixed = [source, ocean]
        distance = np.ascontiguousarray(offsets, dtype=np.int32)
        if distance.shape != (4,):
            return None
    shape = source.shape
    fixed = [np.ascontiguousarray(np.broadcast_to(x, shape), dtype=np.float64) for x in fixed]
    state = fixed[0].copy()
    if sea is not None:
        state[~ocean] = 0.
    delta = np.empty(shape[0])
    planes = [state, np.empty(shape), np.empty(shape), delta, *fixed]
    fn.argtypes = [ctypes.c_int]*4 + [ctypes.c_void_p]*4 + [ctypes.c_double]*2
    fn.restype = ctypes.c_int
    for i in range(0, steps, 8):
        active_check()
        if fn(*shape, threads(), min(8, steps-i), _addresses(plan.corners),
              _addresses(plan.weights), _addresses(planes),
              None if distance is None else distance.ctypes.data,
              1 - (1-strength)**.25, decay):
            return None
        if delta.max() < 1e-10:
            break
    return state


def cascade(field, first):
    """The physical-length diffusion passes, reusing two planes throughout."""
    if (not isinstance(field, np.ndarray) or field.ndim != 2 or field.size < 16384
            or field.dtype != np.float64 or not field.flags.c_contiguous
            or first >= min(field.shape)):
        return None
    fn = getattr(_load(), "cvx_cascade_v1", None)
    if fn is None:
        return None
    from .transport_kernel import threads
    a = np.empty_like(field)
    b = np.empty_like(field) if first > 1 else a
    fn.argtypes = [ctypes.c_int]*4 + [ctypes.c_void_p]*3
    fn.restype = ctypes.c_int
    if fn(*field.shape, threads(), first, field.ctypes.data, a.ctypes.data, b.ctypes.data):
        return None
    return a if first.bit_length() % 2 else b
