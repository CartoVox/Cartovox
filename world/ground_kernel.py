"""The ground readings' arithmetic loops, compiled, with the NumPy as the fallback.

A build measures distances to the nearest cell of some mask about a hundred
times (``sphere.jump_flood_distance``), carries the dunes' sand downwind for
dozens of whole-grid steps (``dune_fields.carry``), reads winds at fractional
cells for every wandering sample (``dune_fields._bilinear``), numbers the
connected bodies of water (``sea_basins.water_components``, the coasts'
``_roots``) and peels the drainage forest into layers
(``surface_flow.split_drainage``, ``forest_layers``). The compiled library that
carries the moisture transport (native/atlas_transport, built and bundled by
desktop/build/build.py) also carries those loops: the same comparisons,
floors and modulo, the same products and sums one rounding each in the same
order, and integer bookkeeping whose answer does not depend on the order it
is done in, so every saved field is the one NumPy writes
(tests/test_ground_kernel.py). Tectonic distances, exponentials and hyperbolic tangents use
the same binary64 evaluation as the reference in tectonic_math.

Absence is never an error: without the library, with one built from older
source, or for any call it refuses, NumPy computes them. For measurement:

    ATLAS_GROUND_KERNEL=0     always use NumPy
"""

from __future__ import annotations

import contextlib
import ctypes
import os
import threading
from typing import Any, Optional

import numpy as np

ENV = "ATLAS_GROUND_KERNEL"

#: ``CVX_GROUND_VERSION`` in native/atlas_transport/atlas_transport.c.
VERSION = 2

#: Fractional cells the dunes' bilinear read takes: floor() of anything
#: this size casts to int64 exactly, as NumPy's does.
LIMIT = float(2 ** 52)

_lock = threading.Lock()
_library: Any = None
_looked = False
_scope = threading.local()
#: Which rounding this NumPy's einsum gives a three-term dot product
#: (``einsum_mode``), asked once; -1 when none of the kernel's.
_mode: Optional[int] = None


def enabled() -> bool:
    value = os.environ.get(ENV, "").strip().lower()
    return value not in {"0", "false", "no", "off"}


@contextlib.contextmanager
def numpy_only():
    """This thread's ground readings in NumPy for the duration (the reference)."""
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
                library.cvx_ground_version.restype = ctypes.c_int
                library.cvx_ground_version.argtypes = []
                pointer, size, flag = ctypes.c_void_p, ctypes.c_int64, ctypes.c_int
                library.cvx_ground_nearest_columns.restype = ctypes.c_int
                library.cvx_ground_nearest_columns.argtypes = [
                    pointer, size, size, pointer, pointer, flag]
                library.cvx_ground_seed_dot.restype = ctypes.c_int
                library.cvx_ground_seed_dot.argtypes = [
                    pointer, pointer, pointer, pointer, size, size, flag, pointer, pointer,
                    flag]
                library.cvx_ground_dot3.restype = ctypes.c_double
                library.cvx_ground_dot3.argtypes = [pointer, pointer, flag]
                library.cvx_ground_bilinear.restype = ctypes.c_int
                library.cvx_ground_bilinear.argtypes = [
                    pointer, flag, size, size, pointer, pointer, size, pointer, flag]
                library.cvx_ground_carry.restype = ctypes.c_int
                library.cvx_ground_carry.argtypes = [
                    pointer, pointer, pointer, pointer, pointer, ctypes.c_double, size, size,
                    size, pointer, pointer, flag]
                library.cvx_ground_min_roots.restype = ctypes.c_int
                library.cvx_ground_min_roots.argtypes = [size, pointer, pointer, size, pointer]
                library.cvx_ground_water_bodies.restype = ctypes.c_int64
                library.cvx_ground_water_bodies.argtypes = [
                    pointer, size, size, pointer, pointer, pointer]
                library.cvx_ground_layers.restype = ctypes.c_int64
                library.cvx_ground_layers.argtypes = [size, pointer, size, pointer, size, pointer]
                library.cvx_ground_biome_smooth.restype = ctypes.c_int
                library.cvx_ground_biome_smooth.argtypes = [
                    pointer, size, pointer, pointer, pointer, pointer, size, size, pointer,
                    size, flag]
                library.cvx_ground_storm_sweeps.restype = ctypes.c_int
                library.cvx_ground_storm_sweeps.argtypes = [
                    pointer, pointer, pointer, pointer, pointer, size, size, size, flag]
                library.cvx_ground_by_level.restype = ctypes.c_int
                library.cvx_ground_by_level.argtypes = [pointer, size, pointer, size, pointer,
                                                        pointer]
                library.cvx_ground_math.restype = ctypes.c_int
                library.cvx_ground_math.argtypes = [pointer, pointer, size, flag, flag]
                library.cvx_ground_craton_distance.restype = ctypes.c_int
                library.cvx_ground_craton_distance.argtypes = [
                    pointer, pointer, pointer, ctypes.c_double, size, size, size, size, flag]
                if library.cvx_ground_version() != VERSION:
                    library = None
        except (OSError, AttributeError, ValueError, TypeError):
            library = None
        _library = library if enabled() else None
        _looked = True
        return _library


def available() -> bool:
    return _load() is not None


def summary() -> str:
    """One plain line for a log: whether this process reads the ground compiled."""
    if not enabled():
        return f"off ({ENV}=0); NumPy reads the ground"
    return "compiled" if available() else "not in the library; NumPy reads the ground"


def _threads() -> int:
    from .transport_kernel import threads
    return threads()


def _small(values: np.ndarray) -> bool:
    """Finite, and small enough that floor() casts to int64 exactly."""
    return not values.size or bool(np.isfinite(values).all() and np.abs(values).max() < LIMIT)


# ---------------------------------------------------------------------------
# sphere.jump_flood_distance
# ---------------------------------------------------------------------------

def nearest_columns(held: np.ndarray) -> Optional[tuple[np.ndarray, np.ndarray]]:
    """Pass 1 of ``jump_flood_distance``: for each seed row of ``held`` (a
    bool (rows, w) array, every row with a seed), the nearest seed column of
    every column, longitude wrapping, and the columns between them.
    Returns (near_col, gap) as int64 arrays, or None when the kernel does
    not take the call."""
    library = _load()
    if library is None or not isinstance(held, np.ndarray) or held.ndim != 2:
        return None
    rows, w = held.shape
    if not rows or not w:
        return None
    flags = np.ascontiguousarray(held, dtype=np.uint8)
    near_col = np.empty((rows, w), dtype=np.int64)
    gap = np.empty((rows, w), dtype=np.int64)
    if library.cvx_ground_nearest_columns(flags.ctypes.data, rows, w, near_col.ctypes.data,
                                          gap.ctypes.data, _threads()):
        return None
    return near_col, gap


def einsum_mode(library: Any = None) -> int:
    """Which of the kernel's roundings ``np.einsum("ijk,ijk->ij")`` gives a
    dot product of three, on this machine's NumPy, or -1 for none.

    The answer is how NumPy itself was built (lanes and fused multiply-add
    in its contiguous sum of products: on this Mac's arm64 wheel the third
    product is fused onto the first). It is asked once a process on many
    random vectors, in the call's own layout, gathered rows included; a
    NumPy that agrees with none of them leaves the dot products to NumPy.
    """
    global _mode
    if _mode is not None:
        return _mode
    library = library if library is not None else _load()
    if library is None:
        return -1
    rng = np.random.default_rng(20261118)
    x = rng.normal(size=(37, 53, 3))
    x /= np.linalg.norm(x, axis=-1, keepdims=True)
    flat = np.ascontiguousarray(x.reshape(-1, 3))
    gathered = flat[rng.integers(0, flat.shape[0], size=(37, 53))]
    scaled = rng.normal(size=(37, 53, 3)) * 10.0 ** rng.integers(-8, 8, size=(37, 53, 1))
    cases = [(x, gathered), (x, x[::-1].copy()), (scaled, gathered)]
    found = -1
    for mode in range(3):
        if all(_dots_agree(library, left, right, mode) for left, right in cases):
            found = mode
            break
    _mode = found
    return found


def _dots_agree(library: Any, left: np.ndarray, right: np.ndarray, mode: int) -> bool:
    expected = np.einsum("ijk,ijk->ij", left, right).reshape(-1)
    a = np.ascontiguousarray(left.reshape(-1, 3))
    b = np.ascontiguousarray(right.reshape(-1, 3))
    step = 3 * ctypes.sizeof(ctypes.c_double)
    base_a, base_b = a.ctypes.data, b.ctypes.data
    for index in range(expected.size):
        got = library.cvx_ground_dot3(base_a + index * step, base_b + index * step, mode)
        if got != expected[index]:
            return False
    return True


def seed_dot(best: np.ndarray, rows: np.ndarray, near_col: np.ndarray,
             xyz: np.ndarray) -> Optional[tuple[np.ndarray, np.ndarray]]:
    """The rest of ``jump_flood_distance`` before its arccos: every cell's
    nearest seed (``rows[best] * w + near_col[best, cols]`` with ``best`` the
    envelope's (w, h) answer read as ``best.T[::-1]``) and the dot product
    of the cell's unit vector with the seed's, as the NumPy's einsum rounds
    it. Returns (seed, dot) as (h, w) arrays, or None when the kernel does
    not take the call."""
    library = _load()
    if library is None:
        return None
    if not (isinstance(xyz, np.ndarray) and xyz.dtype == np.float64 and xyz.ndim == 3
            and xyz.shape[-1] == 3 and xyz.flags.c_contiguous):
        return None
    h, w = xyz.shape[:2]
    best = np.ascontiguousarray(best, dtype=np.int64)
    rows = np.ascontiguousarray(rows, dtype=np.int64)
    near_col = np.ascontiguousarray(near_col, dtype=np.int64)
    n = rows.size
    if best.shape != (w, h) or near_col.shape != (n, w) or not n:
        return None
    if (best.min() < 0 or best.max() >= n or rows.min() < 0 or rows.max() >= h
            or near_col.min() < 0 or near_col.max() >= w):
        return None
    mode = einsum_mode(library)
    if mode < 0:
        return None
    seed = np.empty((h, w), dtype=np.int64)
    dot = np.empty((h, w))
    if library.cvx_ground_seed_dot(best.ctypes.data, rows.ctypes.data, near_col.ctypes.data,
                                   xyz.ctypes.data, h, w, mode, seed.ctypes.data,
                                   dot.ctypes.data, _threads()):
        return None
    return seed, dot


# ---------------------------------------------------------------------------
# dune_fields
# ---------------------------------------------------------------------------

def bilinear(field: np.ndarray, rows: np.ndarray, cols: np.ndarray) -> Optional[np.ndarray]:
    """``dune_fields._bilinear(field, rows, cols)``: a float32 or float64
    (h, w) field read at fractional cells, latitude clamped and longitude
    wrapped. None when the kernel does not take the call."""
    library = _load()
    if (library is None or not isinstance(field, np.ndarray) or field.ndim != 2
            or field.dtype not in (np.dtype(np.float32), np.dtype(np.float64))
            or not isinstance(rows, np.ndarray) or not isinstance(cols, np.ndarray)
            or rows.dtype != np.float64 or cols.dtype != np.float64):
        return None
    shape = np.broadcast_shapes(rows.shape, cols.shape)
    h, w = field.shape
    if not h or not w:
        return None
    rows = np.ascontiguousarray(np.broadcast_to(rows, shape)).reshape(-1)
    cols = np.ascontiguousarray(np.broadcast_to(cols, shape)).reshape(-1)
    if not (_small(rows) and _small(cols)):
        return None
    plane = np.ascontiguousarray(field)
    out = np.empty(rows.size)
    if library.cvx_ground_bilinear(plane.ctypes.data, int(plane.dtype == np.float32), h, w,
                                   rows.ctypes.data, cols.ctypes.data, rows.size,
                                   out.ctypes.data, _threads()):
        return None
    return out.reshape(shape)


def carry(source: np.ndarray, passable: np.ndarray, still: np.ndarray, rows: np.ndarray,
          cols: np.ndarray, keep: float, steps: int) -> Optional[np.ndarray]:
    """``dune_fields.carry``'s steps: from ``source``, ``steps`` times
    ``where(passable, maximum(source, keep * bilinear(carried)), source)``
    with nothing arriving where ``still``. None when the kernel does not
    take the call (a source with a sign bit or not finite, among others)."""
    library = _load()
    if library is None or not isinstance(source, np.ndarray) or source.ndim != 2:
        return None
    h, w = source.shape
    if not h or not w:
        return None
    source = np.ascontiguousarray(source, dtype=np.float64)
    if not np.isfinite(source).all() or np.signbit(source).any():
        return None
    planes = []
    for part in (rows, cols):
        part = np.ascontiguousarray(np.broadcast_to(np.asarray(part, dtype=np.float64), (h, w)))
        if not _small(part):
            return None
        planes.append(part)
    passable = np.ascontiguousarray(np.broadcast_to(passable, (h, w)), dtype=np.uint8)
    still = np.ascontiguousarray(np.broadcast_to(still, (h, w)), dtype=np.uint8)
    out = np.empty((h, w))
    scratch = np.empty((h, w))
    if library.cvx_ground_carry(source.ctypes.data, passable.ctypes.data, still.ctypes.data,
                                planes[0].ctypes.data, planes[1].ctypes.data, float(keep),
                                h, w, int(steps), out.ctypes.data, scratch.ctypes.data,
                                _threads()):
        return None
    return out


# ---------------------------------------------------------------------------
# Connected bodies
# ---------------------------------------------------------------------------

def min_roots(n: int, u: np.ndarray, v: np.ndarray) -> Optional[np.ndarray]:
    """``coastal_erosion._roots``: each of ``n`` nodes' smallest node joined
    to it by the edges ``u``--``v``. None when the kernel does not take the
    call."""
    library = _load()
    if library is None:
        return None
    u = np.ascontiguousarray(u, dtype=np.int64).reshape(-1)
    v = np.ascontiguousarray(v, dtype=np.int64).reshape(-1)
    if u.size != v.size:
        return None
    parent = np.empty(int(n), dtype=np.int64)
    if library.cvx_ground_min_roots(int(n), u.ctypes.data, v.ctypes.data, u.size,
                                    parent.ctypes.data):
        return None
    return parent


def water_bodies(adjacent: np.ndarray, water: np.ndarray
                 ) -> Optional[tuple[np.ndarray, np.ndarray]]:
    """``sea_basins.water_components``' bodies before their areas:
    ``adjacent`` the (degree, cells) neighbour table, ``water`` a flat bool
    per cell. Returns (inverse, first) as ``np.unique(roots,
    return_index=True, return_inverse=True)`` gives them for the water
    cells in ascending order, each body's root its smallest cell; None when
    the kernel does not take the call."""
    library = _load()
    if library is None or not isinstance(adjacent, np.ndarray) or adjacent.ndim != 2:
        return None
    degree, n = adjacent.shape
    water = np.ascontiguousarray(water, dtype=np.uint8).reshape(-1)
    if water.size != n:
        return None
    table = np.ascontiguousarray(adjacent, dtype=np.int64)
    inverse = np.empty(int(np.count_nonzero(water)), dtype=np.int64)
    first = np.empty(inverse.size, dtype=np.int64)
    bodies = library.cvx_ground_water_bodies(table.ctypes.data, degree, n, water.ctypes.data,
                                             inverse.ctypes.data, first.ctypes.data)
    if bodies < 0:
        return None
    return inverse, first[:bodies].copy()


# ---------------------------------------------------------------------------
# The drainage forest's layers
# ---------------------------------------------------------------------------

def layers(receivers: np.ndarray, frontier: np.ndarray) -> Optional[tuple[np.ndarray, int]]:
    """Kahn's peeling a round at a time from ``frontier``: ``receivers`` is
    (planes, cells) with -1 for none. Returns (level, seen): the round each
    cell was in the frontier (0 for a cell never in it) and how many cells
    were; None when the kernel does not take the call."""
    library = _load()
    if library is None:
        return None
    receivers = np.ascontiguousarray(np.atleast_2d(receivers), dtype=np.int64)
    planes, n = receivers.shape
    frontier = np.ascontiguousarray(frontier, dtype=np.int64).reshape(-1)
    if frontier.size and (frontier.min() < 0 or frontier.max() >= n):
        return None
    level = np.empty(n, dtype=np.int64)
    seen = library.cvx_ground_layers(n, receivers.ctypes.data, planes, frontier.ctypes.data,
                                     frontier.size, level.ctypes.data)
    if seen < 0:
        return None
    return level, int(seen)


def by_level(cells: np.ndarray, level: np.ndarray) -> Optional[tuple[np.ndarray, np.ndarray]]:
    """``cells[np.argsort(level[cells], kind='stable')]`` and where each
    level starts (then the end), by counting rather than sorting. None when
    the kernel does not take the call."""
    library = _load()
    if library is None:
        return None
    cells = np.ascontiguousarray(cells, dtype=np.int64).reshape(-1)
    level = np.ascontiguousarray(level, dtype=np.int64).reshape(-1)
    if cells.size and (cells.min() < 0 or cells.max() >= level.size):
        return None
    levels = int(level[cells].max()) + 1 if cells.size else 0
    out = np.empty(cells.size, dtype=np.int64)
    starts = np.empty(levels + 1, dtype=np.int64)
    if library.cvx_ground_by_level(cells.ctypes.data, cells.size, level.ctypes.data, levels,
                                   out.ctypes.data, starts.ctypes.data):
        return None
    return out, starts


# ---------------------------------------------------------------------------
# biomes.smooth_biome_boundaries
# ---------------------------------------------------------------------------

def biome_smooth(adjacent: np.ndarray, biome_id: np.ndarray, mutable: np.ndarray,
                 polar: Optional[np.ndarray], first: int, last: int,
                 side: np.ndarray, passes: int) -> Optional[np.ndarray]:
    """``smooth_biome_boundaries``' passes: ``adjacent`` the grid's eight
    neighbours (8, cells) in ``Grid.neighbors8``'s order, ``side`` per land
    biome 0 (either side of the polar line), 1 (polar only) or 2 (not
    polar). Returns the int16 biomes, or None when the kernel does not take
    the call."""
    library = _load()
    if library is None or not isinstance(adjacent, np.ndarray) or adjacent.shape[0] != 8:
        return None
    out = np.array(biome_id, dtype=np.int16, order="C")
    n = out.size
    table = np.ascontiguousarray(adjacent, dtype=np.int64)
    if table.shape != (8, n) or (n and (table.min() < 0 or table.max() >= n)):
        return None
    flags = np.ascontiguousarray(np.broadcast_to(mutable, out.shape), dtype=np.uint8)
    sides = np.ascontiguousarray(side, dtype=np.uint8)
    if sides.size != last - first:
        return None
    polar_flags = (None if polar is None
                   else np.ascontiguousarray(np.broadcast_to(polar, out.shape), dtype=np.uint8))
    scratch = np.empty_like(out)
    if library.cvx_ground_biome_smooth(table.ctypes.data, n, out.ctypes.data,
                                       scratch.ctypes.data, flags.ctypes.data,
                                       None if polar_flags is None else polar_flags.ctypes.data,
                                       int(first), int(last), sides.ctypes.data,
                                       max(0, int(passes)), _threads()):
        return None
    return out


# ---------------------------------------------------------------------------
# climate._east_coast_storms
# ---------------------------------------------------------------------------

def storm_sweeps(warm: np.ndarray, up: np.ndarray, down: np.ndarray, ocean: np.ndarray,
                 step: int) -> Optional[tuple[np.ndarray, np.ndarray]]:
    """``_east_coast_storms``' two sweeps round the ring from ``warm`` (h, w):
    upstream with the fading ``up`` per row, then, from ``warm`` as given,
    downstream over the sea with ``down``. Returns (warm swept, sea swept)
    as new planes, or None when the kernel does not take the call (a plane
    not finite or with a sign bit set, among others)."""
    library = _load()
    if (library is None or not isinstance(warm, np.ndarray) or warm.ndim != 2
            or step not in (1, -1)):
        return None
    h, w = warm.shape
    swept = np.array(warm, dtype=np.float64, order="C")
    up = np.ascontiguousarray(up, dtype=np.float64).reshape(-1)
    down = np.ascontiguousarray(down, dtype=np.float64).reshape(-1)
    if up.size != h or down.size != h or not w:
        return None
    for plane in (swept, up, down):
        if not np.isfinite(plane).all() or np.signbit(plane).any():
            return None
    source = swept.copy()
    sea = np.ascontiguousarray(np.broadcast_to(ocean, (h, w)), dtype=np.uint8)
    if library.cvx_ground_storm_sweeps(swept.ctypes.data, source.ctypes.data, up.ctypes.data,
                                       down.ctypes.data, sea.ctypes.data, h, w, int(step),
                                       _threads()):
        return None
    return swept, source


def self_check() -> Optional[str]:
    """Why the loaded library's ground readings differ from NumPy's, or None.

    For the build's check of the library (world/transport_kernel.self_check):
    small spheres, masks, winds and forests computed both ways must agree on
    every bit.
    """
    if not enabled():
        return f"its ground readings are off ({ENV}=0)"
    if _load() is None:
        return "it lacks the ground readings (built from older source?)"
    rng = np.random.default_rng(20261118)
    from .sphere import Grid, jump_flood_distance
    grid = Grid(48, 24, 6371.0)
    mask = rng.random((24, 48)) < 0.1
    compiled = jump_flood_distance(grid, mask)
    with numpy_only():
        reference = jump_flood_distance(grid, mask)
    if any(a.tobytes() != b.tobytes() for a, b in zip(compiled, reference)):
        return "its distance transform does not reproduce NumPy's"
    from . import tectonic_math
    sample = np.linspace(-4., 4., 129)
    centre = grid.xyz[0, 0]
    got = (tectonic_math.exp(sample), tectonic_math.tanh(sample),
           tectonic_math.craton_distance(grid.xyz[::2], centre, grid.radius_km))
    with numpy_only():
        want = (tectonic_math.exp(sample), tectonic_math.tanh(sample),
                tectonic_math.craton_distance(grid.xyz[::2], centre, grid.radius_km))
    if any(a.tobytes() != b.tobytes() for a, b in zip(got, want)):
        return "its tectonic math differs from the portable reference"
    from . import dune_fields
    field = rng.normal(size=(24, 48)).astype(np.float32)
    rows = rng.uniform(-1.0, 25.0, 300)
    cols = rng.uniform(-100.0, 100.0, 300)
    got = bilinear(field, rows, cols)
    with numpy_only():
        want = dune_fields._bilinear(field, rows, cols)
    if got is None or got.tobytes() != want.tobytes():
        return "its bilinear read does not reproduce NumPy's"
    source = rng.random((24, 48)) * (rng.random((24, 48)) < 0.3)
    passable = rng.random((24, 48)) < 0.8
    east, north = rng.normal(size=(2, 24, 48))
    got = dune_fields.carry(grid, source, passable, east, north)
    with numpy_only():
        want = dune_fields.carry(grid, source, passable, east, north)
    if got.tobytes() != want.tobytes():
        return "its sand carry does not reproduce NumPy's"
    from .sea_basins import water_components
    water = rng.random((24, 48)) < 0.55
    got = water_components(grid, water)
    with numpy_only():
        want = water_components(grid, water)
    if any(a.tobytes() != b.tobytes() for a, b in zip(got, want)):
        return "its water bodies do not reproduce NumPy's"
    from .surface_flow import forest_layers
    down = np.where(rng.random(400) < 0.8, np.arange(400) + rng.integers(1, 9, 400), -1)
    down = np.where(down < 400, down, -1)
    got = forest_layers(down)
    with numpy_only():
        want = forest_layers(down)
    if len(got) != len(want) or any(not np.array_equal(a, b) for a, b in zip(got, want)):
        return "its drainage layers do not reproduce NumPy's"
    from types import SimpleNamespace
    from .climate import Climate
    ocean = rng.random((24, 48)) < 0.6
    host = SimpleNamespace(g=grid, cfg=SimpleNamespace(hadley_edge_deg=30.0), ocean=ocean,
                           land=~ocean, spin=-1.0, orbit=SimpleNamespace(obliquity_deg=23.4),
                           belt_lat_deg=grid.lat2d_deg)
    anomaly = rng.normal(0.0, 3.0, (24, 48))
    got = Climate._east_coast_storms(host, anomaly, 0.3)
    with numpy_only():
        want = Climate._east_coast_storms(host, anomaly, 0.3)
    if got.tobytes() != want.tobytes():
        return "its storm sweeps do not reproduce NumPy's"
    from .biomes import smooth_biome_boundaries
    biome = rng.integers(0, 40, (24, 48)).astype(np.int16)
    got = smooth_biome_boundaries(grid, biome, ~ocean, 2, None)
    with numpy_only():
        want = smooth_biome_boundaries(grid, biome, ~ocean, 2, None)
    if got.tobytes() != want.tobytes():
        return "its biome smoothing does not reproduce NumPy's"
    return None


def elementary(x: np.ndarray, operation: int):
    library = _load()
    if (library is None or x.dtype != np.float64 or not x.flags.c_contiguous
            or not x.flags.aligned or not x.size):
        return None
    out = np.empty_like(x)
    if library.cvx_ground_math(x.ctypes.data, out.ctypes.data, x.size, operation, _threads()):
        return None
    return out


def craton_distance(xyz: np.ndarray, centre: np.ndarray, radius: float):
    library = _load()
    if (library is None or xyz.dtype != np.float64 or xyz.ndim != 3 or xyz.shape[-1] != 3
            or xyz.strides[-1] != 8 or not xyz.flags.aligned or not xyz.size
            or any(stride % 8 for stride in xyz.strides) or centre.dtype != np.float64
            or centre.shape != (3,) or not centre.flags.c_contiguous or not centre.flags.aligned):
        return None
    out = np.empty(xyz.shape[:2], dtype=np.float64)
    if library.cvx_ground_craton_distance(
            xyz.ctypes.data, centre.ctypes.data, out.ctypes.data, radius, *out.shape,
            xyz.strides[0]//8, xyz.strides[1]//8, _threads()):
        return None
    return out
