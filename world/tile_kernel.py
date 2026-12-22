"""The continent and region tiles' heaviest loops, compiled, with NumPy as the fallback.

A tile of a continent or a region (world/continent_terrain.py ``tile_ground``,
world/region_steps.py ``run_nested_tile``) is built in a worker process of its
own, and a profile of a Sketch world's 300 km region (two simulated tiles and
sixteen procedural ones, one worker) found most of its time in four places:

* ``regional_refinement_geometry.conserve_by_room``, which puts every parent
  cell's mean back by room: sixty bisection steps over the tile's cells, each
  a dozen whole-tile NumPy passes (28% of the build);
* ``regional_refinement_hydrology._segment_closeness``, the river corridors,
  a small NumPy box laid once for every link of every course (16%);
* ``continent_tiles.WorldCrop.bilinear``, the crop's smooth reads (9%);
* ``continent_tiles.coordinate_fbm``, the plane's noise (8%);

and the water's two upstream sweeps (``accumulate``, ``accumulate_many``,
5%) in Python lists. The World map's own tiles (world/map_tiles.py) spend
half their time in three more: the two noises of their fine relief and sea
floor (world/relief_detail.py) and the reads of the saved fields at a
projected tile's pixels. The library that carries the moisture transport
(native/atlas_transport, built and bundled by desktop/build/build.py) also
carries these, each the NumPy or Python expression term by term in the
written order, so every tile is the bytes NumPy builds
(tests/test_tile_kernel.py). The exponentials of the room's ease stay
NumPy's own (np.exp between the compiled passes); the corridors' distance is
libm's ``hypot``, which ``np.hypot`` calls, and :func:`hypot_agrees` asks
NumPy once a process whether the two agree before the corridors are laid
compiled.

The tiles are built one to a worker process on every core, so these run on
the calling thread.

Absence is never an error: without the library, with one built from older
source, or for any call it refuses (non-finite or -0.0 coordinates, another
dtype), NumPy and Python compute them. For measurement:

    ATLAS_TILE_KERNEL=0     always use NumPy and Python
"""

from __future__ import annotations

import contextlib
import ctypes
import os
import threading
from typing import Any, Optional, Sequence

import numpy as np

ENV = "ATLAS_TILE_KERNEL"

#: ``CVX_TILE_VERSION`` in native/atlas_transport/atlas_transport.c.
VERSION = 2

#: The coordinate types a corridor segment may hold for the kernel: Python
#: and NumPy float64 and int64, whose Python arithmetic is the double
#: arithmetic of the kernel. A float32 coordinate is computed in float32 by
#: the Python and stays there.
_SEGMENT_TYPES = (float, int, np.float64, np.int64)

_lock = threading.Lock()
_library: Any = None
_looked = False
_scope = threading.local()
_hypot_ok: Optional[bool] = None


def enabled() -> bool:
    value = os.environ.get(ENV, "").strip().lower()
    return value not in {"0", "false", "no", "off"}


@contextlib.contextmanager
def numpy_only():
    """This thread's tile loops in NumPy and Python for the duration (the reference)."""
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
                library.cvx_tile_version.restype = ctypes.c_int
                library.cvx_tile_version.argtypes = []
                pointer, size, flag, real = (ctypes.c_void_p, ctypes.c_int64, ctypes.c_int,
                                             ctypes.c_double)
                library.cvx_tile_closeness.restype = ctypes.c_int
                library.cvx_tile_closeness.argtypes = [pointer, size, size, pointer, size, real,
                                                       flag, real]
                library.cvx_tile_hypots.restype = ctypes.c_int
                library.cvx_tile_hypots.argtypes = [pointer, pointer, size, pointer]
                library.cvx_tile_bilinear.restype = ctypes.c_int
                library.cvx_tile_bilinear.argtypes = [pointer, size, size, pointer, pointer, size,
                                                      flag, pointer]
                library.cvx_tile_bilinear_apart.restype = ctypes.c_int
                library.cvx_tile_bilinear_apart.argtypes = [pointer, size, size, pointer, size,
                                                            pointer, size, flag, pointer]
                library.cvx_tile_fbm_octave.restype = ctypes.c_int
                library.cvx_tile_fbm_octave.argtypes = [pointer, size, size, pointer, pointer,
                                                        size, pointer, pointer, size, real,
                                                        pointer]
                library.cvx_tile_room_exponent.restype = ctypes.c_int
                library.cvx_tile_room_exponent.argtypes = [size, pointer, pointer, pointer, size,
                                                           pointer, pointer, pointer, pointer,
                                                           pointer, pointer]
                library.cvx_tile_room_out.restype = ctypes.c_int
                library.cvx_tile_room_out.argtypes = [size, pointer, pointer, pointer, pointer,
                                                      size, pointer, pointer, pointer, pointer,
                                                      pointer, real, pointer, pointer, pointer]
                library.cvx_tile_room_mean.restype = ctypes.c_int
                library.cvx_tile_room_mean.argtypes = [size, pointer, pointer, pointer, pointer,
                                                       size, real, pointer, pointer, pointer,
                                                       size, pointer, pointer]
                library.cvx_tile_accumulate_kept.restype = None
                library.cvx_tile_accumulate_kept.argtypes = [pointer, size, pointer, pointer]
                library.cvx_tile_lattice_span.restype = ctypes.c_int
                library.cvx_tile_lattice_span.argtypes = [pointer, pointer, size, real, real,
                                                          real, real, real, pointer]
                library.cvx_tile_gradient.restype = ctypes.c_int
                library.cvx_tile_gradient.argtypes = [pointer, pointer, size, real, real, pointer,
                                                      pointer, size, size, size, pointer]
                library.cvx_tile_triangle.restype = ctypes.c_int
                library.cvx_tile_triangle.argtypes = [pointer, pointer, size, real, real, real,
                                                      real, pointer, pointer, size, size, size,
                                                      pointer]
                library.cvx_tile_points.restype = ctypes.c_int
                library.cvx_tile_points.argtypes = [pointer, flag, size, size, pointer, pointer,
                                                    size, flag, pointer]
                if library.cvx_tile_version() != VERSION:
                    library = None
        except (OSError, AttributeError, ValueError, TypeError):
            library = None
        _library = library if enabled() else None
        _looked = True
        return _library


def available() -> bool:
    return _load() is not None


def summary() -> str:
    """One plain line for a log: whether this process builds tiles compiled."""
    if not enabled():
        return f"off ({ENV}=0); NumPy builds the tiles' corridors, means and reads"
    return ("compiled" if available()
            else "not in the library; NumPy builds the tiles' corridors, means and reads")


def _address(array: np.ndarray) -> int:
    return array.ctypes.data


def _plain(array: Any, dtype) -> Optional[np.ndarray]:
    """``array`` as a C-contiguous array of ``dtype`` without changing a
    value, or None when that would convert it."""
    if not isinstance(array, np.ndarray) or array.dtype != np.dtype(dtype):
        return None
    return np.ascontiguousarray(array)


# ---------------------------------------------------------------------------
# The corridors
# ---------------------------------------------------------------------------

def hypot_agrees() -> bool:
    """Whether the library's libm ``hypot`` is ``np.hypot`` on this machine,
    asked once a process on the distances a corridor measures (fractions of
    a cell to a few hundred cells, either sign) and a few edges."""
    global _hypot_ok
    if _hypot_ok is not None:
        return _hypot_ok
    library = _load()
    if library is None:
        return False
    rng = np.random.default_rng(20261126)
    y = np.concatenate([rng.normal(size=40000) * 40.0, rng.uniform(-600.0, 600.0, 20000),
                        rng.uniform(-1.0, 1.0, 4000) * 1e-3,
                        np.array([0.0, -0.0, 3.0, 1e-300, 5e-324, 0.5, -0.5])])
    x = np.concatenate([rng.normal(size=40000) * 40.0, rng.uniform(-600.0, 600.0, 20000),
                        rng.uniform(-1.0, 1.0, 4000),
                        np.array([0.0, 0.0, 4.0, 1e-300, 0.0, 0.5, 0.25])])
    out = np.empty_like(y)
    agrees = (not library.cvx_tile_hypots(_address(y), _address(x), y.size, _address(out))
              and np.array_equal(out, np.hypot(y, x)))
    _hypot_ok = bool(agrees)
    return _hypot_ok


def _segment_rows(segments: Sequence) -> Optional[np.ndarray]:
    """Each ``((ay, ax), (by, bx), weight)`` as a float64 row, or None when a
    coordinate is of a type the Python would compute in other than double
    arithmetic."""
    rows = []
    for (ay, ax), (by, bx), weight in segments:
        if not all(type(v) in _SEGMENT_TYPES for v in (ay, ax, by, bx)):
            return None
        rows.append((ay, ax, by, bx, float(weight)))
    if not rows:
        return np.zeros((0, 5))
    values = np.array(rows, dtype=np.float64)
    # Far inside the range where NumPy's int64 products of whole-cell
    # coordinates (the Python's, for integer links) are exact doubles.
    if np.abs(values[:, :4]).max() > 2.0 ** 24:
        return None
    return values


def closeness(shape, segments: Sequence, reach: float, padding: int = 0) -> Optional[np.ndarray]:
    """``regional_refinement_hydrology._segment_closeness`` laid for every
    segment in turn (each coordinate moved by ``padding``) on a fresh plane
    of zeros of ``shape``, or None when the kernel does not take the call."""
    library = _load()
    if library is None or not hypot_agrees():
        return None
    height, width = (int(v) for v in shape)
    rows = _segment_rows(segments)
    if rows is None:
        return None
    out = np.zeros((height, width))
    if library.cvx_tile_closeness(_address(out), height, width, _address(rows), rows.shape[0],
                                  float(padding), 1 if padding else 0, float(reach)):
        return None
    return out


# ---------------------------------------------------------------------------
# The crop's reads and the plane's noise
# ---------------------------------------------------------------------------

def bilinear(field: np.ndarray, fy: np.ndarray, fx: np.ndarray, full: bool,
             apart: bool) -> Optional[np.ndarray]:
    """``WorldCrop.bilinear``'s value, or None when the kernel does not take
    it. ``apart``: ``fy`` holds one coordinate a row and ``fx`` one a
    column (both 1-D, the read ``rows x cols``); else ``fy`` and ``fx`` are
    one coordinate a point, broadcast together."""
    library = _load()
    if library is None:
        return None
    field = _plain(np.asarray(field), np.float64)
    if field is None or field.ndim != 2 or field.size == 0:
        return None
    height, width = field.shape
    if apart:
        fy = _plain(np.asarray(fy), np.float64)
        fx = _plain(np.asarray(fx), np.float64)
        if fy is None or fx is None or fy.ndim != 1 or fx.ndim != 1:
            return None
        out = np.empty((fy.size, fx.size))
        if library.cvx_tile_bilinear_apart(_address(field), height, width, _address(fy),
                                           fy.size, _address(fx), fx.size, 1 if full else 0,
                                           _address(out)):
            return None
        return out
    fy, fx = np.asarray(fy), np.asarray(fx)
    if fy.dtype != np.float64 or fx.dtype != np.float64:
        return None
    try:
        fy, fx = np.broadcast_arrays(fy, fx)
    except ValueError:
        return None  # the NumPy raises as it always has
    shape = fy.shape
    fy = np.ascontiguousarray(fy)
    fx = np.ascontiguousarray(fx)
    out = np.empty(shape)
    if library.cvx_tile_bilinear(_address(field), height, width, _address(fy), _address(fx),
                                 out.size, 1 if full else 0, _address(out)):
        return None
    return out


def fbm_octave(layer: np.ndarray, a: np.ndarray, fy: np.ndarray, b: np.ndarray,
               fx: np.ndarray, amplitude: float, total: np.ndarray) -> bool:
    """One octave of ``coordinate_fbm`` added into ``total`` (rows x cols,
    float64, in place); False, having changed nothing, when the kernel does
    not take it."""
    library = _load()
    if library is None:
        return False
    layer = _plain(layer, np.float64)
    a, b = _plain(a, np.int64), _plain(b, np.int64)
    fy, fx = _plain(fy, np.float64), _plain(fx, np.float64)
    if (layer is None or a is None or b is None or fy is None or fx is None or layer.ndim != 2
            or a.ndim != 1 or b.ndim != 1 or fy.shape != a.shape or fx.shape != b.shape
            or not isinstance(total, np.ndarray) or total.dtype != np.float64
            or total.shape != (a.size, b.size) or not total.flags.c_contiguous
            or not total.flags.writeable):
        return False
    return not library.cvx_tile_fbm_octave(_address(layer), layer.shape[0], layer.shape[1],
                                           _address(a), _address(fy), a.size, _address(b),
                                           _address(fx), b.size, float(amplitude),
                                           _address(total))


# ---------------------------------------------------------------------------
# A correction's value by room (conserve_by_room)
# ---------------------------------------------------------------------------

class RoomCells:
    """``conserve_by_room``'s ``value(t)`` and its blocks' means at a set of
    cells, the arithmetic in the library and the two exponentials in
    np.exp, or :meth:`take` returns None when the kernel does not take
    these cells (then the NumPy runs as before)."""

    def __init__(self, library, cells, count, block_cells, band):
        self._library = library
        self.count = int(count)
        self._block_cells = block_cells
        self._band = float(band)
        self._cells = cells
        n = cells["start"].size
        self.size = n
        self._tt = np.empty(n)
        self._exponent = np.empty(n)
        self._shrink = np.empty(n)
        self._floored = cells["floored"] is not None
        if self._floored:
            self._floor_exponent = np.empty(n)
            self._eased = np.empty(n)
        self._taken = np.zeros(1, dtype=np.int64)
        self._mean = np.empty(self.count + 1)
        self._t = None

    @classmethod
    def take(cls, cells, count: int, block_cells: np.ndarray, band: float):
        """``cells`` is the dict ``conserve_by_room``'s ``cells_of`` returns."""
        library = _load()
        if library is None:
            return None
        plane = {}
        for name in ("room", "side", "scale", "start", "bound"):
            value = cells[name]
            if not isinstance(value, np.ndarray) or value.dtype != np.float64:
                return None
            plane[name] = np.ascontiguousarray(value)
        for name in ("plain", "free"):
            value = cells[name]
            if not isinstance(value, np.ndarray) or value.dtype != np.bool_:
                return None
            plane[name] = np.ascontiguousarray(value)
        block = cells["block"]
        if not isinstance(block, np.ndarray) or block.dtype != np.int64:
            return None
        plane["block"] = np.ascontiguousarray(block)
        floored = cells["floored"]
        if floored is not None:
            if floored.dtype != np.bool_ or cells["floor"].dtype != np.float64:
                return None
            plane["floored"] = np.ascontiguousarray(floored)
            plane["floor"] = np.ascontiguousarray(cells["floor"])
            if not np.isfinite(plane["floor"][plane["floored"]]).all():
                return None
        else:
            plane["floored"] = None
            plane["floor"] = None
        sizes = {plane[name].size for name in ("room", "side", "scale", "start", "bound",
                                               "plain", "free", "block")}
        if len(sizes) != 1:
            return None
        # Every value the arithmetic reads is finite (bounds and rooms are,
        # where a cell is bounded; elsewhere they are zeros).
        for name in ("room", "side", "scale", "start", "bound"):
            if not np.isfinite(plane[name]).all():
                return None
        if plane["block"].size and (plane["block"].min() < 0 or plane["block"].max() > count):
            return None
        block_cells = _plain(np.asarray(block_cells), np.float64)
        if block_cells is None or block_cells.size != count:
            return None
        return cls(library, plane, count, block_cells, band)

    def _held(self, t: np.ndarray) -> Optional[np.ndarray]:
        # The bisection reads one ``t`` sixty times: it is checked once.
        if self._t is not None and t is self._t[0]:
            return self._t[1]
        held = np.ascontiguousarray(t, dtype=np.float64)
        if held.size != self.size or not np.isfinite(held).all():
            return None
        self._t = (t, held)
        return held

    def mean(self, t: np.ndarray, base: Optional[np.ndarray] = None,
             values: Optional[np.ndarray] = None) -> Optional[np.ndarray]:
        """``mean(value(t + base[block]))`` (``base`` per block, or none),
        filling ``values`` with ``value(...)`` when given. None when the
        kernel refuses (a non-finite ``t``)."""
        c = self._cells
        library = self._library
        n = self.size
        t = self._held(t)
        if t is None:
            return None
        if base is not None:
            base = np.ascontiguousarray(base, dtype=np.float64)
            if base.size < self.count or not np.isfinite(base[:self.count]).all():
                return None
        out = values if values is not None else np.empty(n)
        taken = self._taken
        if library.cvx_tile_room_exponent(n, _address(t), None if base is None else _address(base),
                                          _address(c["block"]), self.count, _address(c["side"]),
                                          _address(c["scale"]), _address(c["plain"]),
                                          _address(self._tt), _address(self._exponent),
                                          _address(taken)):
            return None
        shrunk = int(taken[0])
        # NumPy's own exp, of the cells that read it.
        np.exp(self._exponent[:shrunk], out=self._shrink[:shrunk])
        floored = self._floored
        if library.cvx_tile_room_out(n, _address(self._tt), _address(c["side"]),
                                     _address(c["room"]), _address(self._shrink), shrunk,
                                     _address(c["plain"]), _address(c["start"]),
                                     _address(c["bound"]),
                                     _address(c["floored"]) if floored else None,
                                     _address(c["floor"]) if floored else None, self._band,
                                     _address(out),
                                     _address(self._floor_exponent) if floored else None,
                                     _address(taken)):
            return None
        easings = int(taken[0]) if floored else 0
        if easings:
            np.exp(self._floor_exponent[:easings], out=self._eased[:easings])
        if library.cvx_tile_room_mean(n, _address(out),
                                      _address(c["floored"]) if floored else None,
                                      _address(c["floor"]) if floored else None,
                                      _address(self._eased) if floored else None, easings,
                                      self._band, _address(c["free"]), _address(c["start"]),
                                      _address(c["block"]), self.count,
                                      _address(self._block_cells), _address(self._mean)):
            return None
        return self._mean[:self.count].copy()


# ---------------------------------------------------------------------------
# The water's upstream sweeps
# ---------------------------------------------------------------------------

def accumulate(weight: np.ndarray, receiver: np.ndarray, order: np.ndarray,
               kept: bool = False) -> Optional[np.ndarray]:
    """The Python sweep ``for index in order[::-1]: total[receiver[index]]
    += total[index]`` (only a total above nothing when ``kept``) on a copy
    of ``weight`` as float64, flat; None when the kernel does not take it."""
    library = _load()
    if library is None:
        return None
    total = np.array(weight, dtype=np.float64).ravel()
    target = np.asarray(receiver).ravel()
    if target.dtype.kind not in "iu" or target.size != total.size:
        return None
    target = np.ascontiguousarray(target, dtype=np.int64)
    walk = np.asarray(order).ravel()
    if walk.dtype.kind not in "iu":
        return None
    walk = np.ascontiguousarray(walk[::-1], dtype=np.int64)
    count = total.size
    # Python lists would read a negative index from the end; the kernel
    # takes only what lies on the plane.
    if walk.size and (walk.min() < 0 or walk.max() >= count):
        return None
    if target.size and (target.max() >= count or target.min() < -1):
        return None
    if kept:
        library.cvx_tile_accumulate_kept(_address(walk), walk.size, _address(target),
                                         _address(total))
        return total
    from . import flood_kernel
    if not flood_kernel.accumulate(walk, target, total):
        return None
    return total


# ---------------------------------------------------------------------------
# The library's check
# ---------------------------------------------------------------------------

def self_check() -> Optional[str]:
    """Why the loaded library's tile loops differ from NumPy's, or None."""
    if not enabled():
        return f"its tile loops are off ({ENV}=0)"
    if _load() is None:
        return "it lacks the tile loops (built from older source?)"
    rng = np.random.default_rng(20261126)
    from . import continent_tiles as ct
    from . import regional_refinement_geometry as geo
    from . import regional_refinement_hydrology as hyd
    # The corridors, against the Python laying each link.
    if not hypot_agrees():
        return "its hypot is not NumPy's"
    shape = (61, 47)
    segments = [((float(rng.uniform(-5, 60)), float(rng.uniform(-5, 50))),
                 (float(rng.uniform(-5, 60)), float(rng.uniform(-5, 50))),
                 float(rng.uniform(0.0, 3.0))) for _ in range(40)]
    segments += [((10, 10), (10, 10), 1.0), ((3.5, 2.5), (3.5, 9.5), 0.0)]
    compiled = closeness(shape, segments, 4.5, padding=2)
    reference = np.zeros(shape)
    for (ay, ax), (by, bx), weight in segments:
        hyd._segment_closeness(shape, (ay + 2, ax + 2), (by + 2, bx + 2), 4.5, weight, reference)
    if compiled is None or not np.array_equal(compiled, reference):
        return "its river corridors do not reproduce NumPy's"
    # The crop's reads, both forms, wrapped and not.
    field = rng.normal(size=(9, 13))
    fy = rng.uniform(-1.5, 10.5, (17, 11))
    fx = rng.uniform(-3.0, 16.0, (17, 11))
    for full in (False, True):
        crop = ct.WorldCrop.__new__(ct.WorldCrop)
        crop.full = full
        with numpy_only():
            expected = crop.bilinear(field, fy, fx)
            rows = np.broadcast_to(fy[:, :1], fy.shape)
            cols = np.broadcast_to(fx[:1, :], fx.shape)
            expected_apart = crop.bilinear(field, rows, cols)
        if not (np.array_equal(crop.bilinear(field, fy, fx), expected)
                and np.array_equal(crop.bilinear(field, rows, cols), expected_apart)):
            return "its crop reads do not reproduce NumPy's"
    # The plane's noise.
    y_km = np.linspace(-130.0, 41.0, 23)
    x_km = np.linspace(-7.0, 93.0, 19)
    with numpy_only():
        expected = ct.coordinate_fbm(77, y_km, x_km, 40.0, 4, 0.8)
    if not np.array_equal(ct.coordinate_fbm(77, y_km, x_km, 40.0, 4, 0.8), expected):
        return "its plane noise does not reproduce NumPy's"
    # A correction by room, with a floor under the sea.
    factor = 4
    coarse = rng.normal(size=(5, 6)) * 40.0
    fine = np.repeat(np.repeat(coarse, factor, 0), factor, 1) + rng.normal(size=(20, 24)) * 30.0
    low = np.where(fine > 0.0, 0.5, -np.inf)
    high = np.where(fine <= 0.0, -0.5, np.inf)
    floor = np.full(fine.shape, -60.0)
    fixed = rng.random(fine.shape) < 0.1
    for floored in (None, floor):
        with numpy_only():
            expected = geo.conserve_within_room(fine, coarse, factor, low, high, fixed=fixed,
                                                floor=floored)
        got = geo.conserve_within_room(fine, coarse, factor, low, high, fixed=fixed,
                                       floor=floored)
        if not np.array_equal(got, expected):
            return "its means by room do not reproduce NumPy's"
    # The upstream sweeps.
    cells = 300
    receiver = np.where(rng.random(cells) < 0.1, -1, rng.integers(0, cells, cells))
    order = rng.permutation(cells)
    weight = rng.normal(size=cells)
    for kept in (False, True):
        total = weight.tolist()
        for index in order[::-1].tolist():
            down = int(receiver[index])
            if down >= 0 and (not kept or total[index] > 0.0):
                total[down] += total[index]
        got = accumulate(weight, receiver, order, kept=kept)
        if got is None or not np.array_equal(got, np.asarray(total)):
            return "its upstream sweeps do not reproduce Python's"
    return None


# ---------------------------------------------------------------------------
# The World map's tiles
# ---------------------------------------------------------------------------

def lattice_noise(gx, gy, x_scale: float, y_scale: float, gradients, *, x_shift: float = 0.0,
                  y_shift: float = 0.0, triangles: bool = False) -> Optional[np.ndarray]:
    """``relief_detail._octave`` (or ``_land_octave``, on ``triangles``) at
    the points ``gx``, ``gy``. ``gradients(left, top, width, height)`` draws
    the lattice's cosines and sines, in NumPy. None when the kernel does not
    take the call, or the lattice holds more places than there are points."""
    library = _load()
    if library is None:
        return None
    try:
        gx, gy = np.broadcast_arrays(np.asarray(gx, dtype=np.float64),
                                     np.asarray(gy, dtype=np.float64))
    except ValueError:
        return None
    if not gx.size:
        return None
    gx, gy = np.ascontiguousarray(gx), np.ascontiguousarray(gy)
    span = np.empty(4, dtype=np.int64)
    if library.cvx_tile_lattice_span(_address(gx), _address(gy), gx.size, x_scale, x_shift,
                                     y_scale, y_shift, -0.5 if triangles else 0.0,
                                     _address(span)):
        return None
    left, right, top, bottom = (int(v) for v in span)
    width, height = right - left + 2, bottom - top + 2
    if width * height > gx.size:
        return None
    cosine, sine = (np.ascontiguousarray(part, dtype=np.float32)
                    for part in gradients(left, top, width, height))
    if cosine.shape != (height, width) or sine.shape != (height, width):
        return None
    out = np.empty(gx.shape, dtype=np.float32)
    if triangles:
        refused = library.cvx_tile_triangle(
            _address(gx), _address(gy), gx.size, x_scale, x_shift, y_scale, y_shift,
            _address(cosine), _address(sine), left, top, width, _address(out))
    else:
        refused = library.cvx_tile_gradient(
            _address(gx), _address(gy), gx.size, x_scale, y_scale, _address(cosine),
            _address(sine), left, top, width, _address(out))
    return None if refused else out


_POINT_KINDS = {np.dtype(np.float32): 0, np.dtype(np.float64): 1,
                np.dtype(np.uint8): 2, np.dtype(bool): 2}


def points(field: np.ndarray, sx: np.ndarray, sy: np.ndarray, bounded: bool) -> Optional[np.ndarray]:
    """``field`` read bilinearly at contiguous float64 ``sx``, ``sy`` (one
    shape), as ``map_tiles._PointReader`` reads it, or None when the kernel
    does not take the call."""
    library = _load()
    kind = _POINT_KINDS.get(field.dtype)
    if library is None or kind is None or field.ndim != 2 or not field.size:
        return None
    field = np.ascontiguousarray(field)
    out = np.empty(sx.shape)
    if library.cvx_tile_points(_address(field), kind, *field.shape, _address(sx), _address(sy),
                               sx.size, 1 if bounded else 0, _address(out)):
        return None
    return out
