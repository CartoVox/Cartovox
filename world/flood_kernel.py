"""The water routing's land-cell sweeps, compiled, with the Python as the fallback.

Several steps of a build visit every land cell once in a Python loop, in an
order a heap or a height sort decides: the Priority-Flood that conditions the
terrain (world/hydrography.py) is the first. The compiled library that
carries the moisture transport (native/atlas_transport, built and bundled by
desktop/build/build.py) also carries those loops, line for line: the same
double arithmetic, the same comparisons and the same order, so every saved
field is the one the Python writes (tests/test_flood_kernel.py).

Absence is never an error: without the library, with one built from older
source, or for any call it refuses, the Python loop runs. For measurement:

    ATLAS_FLOOD_KERNEL=0     always sweep in Python
"""

from __future__ import annotations

import contextlib
import ctypes
import math
import os
import threading
from typing import Any, Optional

import numpy as np

ENV = "ATLAS_FLOOD_KERNEL"

#: ``CVX_FLOOD_VERSION`` in native/atlas_transport/atlas_transport.c.
VERSION = 2

_I64 = ctypes.POINTER(ctypes.c_int64)
_F64 = ctypes.POINTER(ctypes.c_double)


class _HierarchyResult(ctypes.Structure):
    """``cvx_hierarchy_result`` in native/atlas_transport/atlas_transport.c."""
    _fields_ = [("records", ctypes.c_int64),
                ("parent", _I64), ("pit", _I64), ("spill_from", _I64), ("spill_to", _I64),
                ("junction", _I64), ("closed", _I64), ("child_start", _I64),
                ("birth", _F64), ("spill", _F64), ("area", _F64), ("capacity", _F64),
                ("children", ctypes.c_int64), ("child", _I64),
                ("junctions", ctypes.c_int64), ("level", _F64), ("contact_start", _I64),
                ("contacts", ctypes.c_int64), ("contact", _I64)]


_lock = threading.Lock()
_library: Any = None
_looked = False
_scope = threading.local()


def enabled() -> bool:
    value = os.environ.get(ENV, "").strip().lower()
    return value not in {"0", "false", "no", "off"}


@contextlib.contextmanager
def python_only():
    """This thread's sweeps in Python for the duration (the reference)."""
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
                library.cvx_flood_version.restype = ctypes.c_int
                library.cvx_flood_version.argtypes = []
                pointer, size = ctypes.c_void_p, ctypes.c_int64
                library.cvx_priority_flood.restype = ctypes.c_int
                library.cvx_priority_flood.argtypes = [
                    pointer, size, pointer, size, pointer, pointer, pointer, pointer,
                    pointer, size]
                library.cvx_numpy_sum_check.restype = ctypes.c_double
                library.cvx_numpy_sum_check.argtypes = [pointer, size]
                library.cvx_native_flats.restype = ctypes.c_int
                library.cvx_native_flats.argtypes = [
                    pointer, size, pointer, pointer, pointer, pointer, pointer, pointer, size]
                library.cvx_hierarchy.restype = ctypes.c_int
                library.cvx_hierarchy.argtypes = [
                    pointer, size, pointer, pointer, pointer, size, pointer, size, pointer,
                    pointer, pointer, pointer, pointer, pointer,
                    ctypes.POINTER(ctypes.POINTER(_HierarchyResult))]
                library.cvx_hierarchy_free.restype = None
                library.cvx_hierarchy_free.argtypes = [ctypes.POINTER(_HierarchyResult)]
                library.cvx_label4.restype = ctypes.c_int64
                library.cvx_label4.argtypes = [size, size] + [pointer] * 7
                if library.cvx_flood_version() != VERSION:
                    library = None
        except (OSError, AttributeError, ValueError, TypeError):
            library = None
        _library = library if enabled() else None
        _looked = True
        return _library


def available() -> bool:
    return _load() is not None


def summary() -> str:
    """One plain line for a log: whether this process sweeps floods compiled."""
    if not enabled():
        return f"off ({ENV}=0); the Python sweeps run"
    return "compiled" if available() else "not in the library; the Python sweeps run"


def _cell_major(neighbours: np.ndarray) -> np.ndarray:
    return np.ascontiguousarray(np.asarray(neighbours, dtype=np.int64).T)


def priority_flood(neighbours, heights, blocked, parent, flat_distance, seeds):
    """``hydrography._priority_flood_core``'s flood from ``seeds``.

    ``neighbours`` is (degree, cells), ``heights`` the flat terrain,
    ``blocked`` a bool per cell (the coast and the sea), ``parent`` and
    ``flat_distance`` the flat int64 planes the flood starts from. Returns
    (raised, parent, flat_distance) as new arrays, or None when the kernel
    does not take the call.
    """
    library = _load()
    if library is None:
        return None
    heights = np.ascontiguousarray(heights, dtype=np.float64)
    count = heights.size
    neighbours = np.asarray(neighbours)
    if (heights.ndim != 1 or neighbours.ndim != 2 or neighbours.shape[1] != count
            or not np.isfinite(heights).all()):
        return None
    adjacent = _cell_major(neighbours)
    if adjacent.size and (adjacent.min() < 0 or adjacent.max() >= count):
        return None
    seeds = np.ascontiguousarray(seeds, dtype=np.int64)
    if seeds.size and (seeds.min() < 0 or seeds.max() >= count):
        return None
    flags = np.ascontiguousarray(blocked, dtype=np.uint8).copy()
    raised = heights.copy()
    parents = np.ascontiguousarray(parent, dtype=np.int64).copy()
    distance = np.ascontiguousarray(flat_distance, dtype=np.int64).copy()
    if flags.size != count or parents.size != count or distance.size != count:
        return None
    if library.cvx_priority_flood(adjacent.ctypes.data, adjacent.shape[1], heights.ctypes.data,
                                  count, flags.ctypes.data, raised.ctypes.data,
                                  parents.ctypes.data, distance.ctypes.data,
                                  seeds.ctypes.data, seeds.size):
        return None
    return raised, parents, distance


_patch_looked = False
_patch_flood: Any = None


def _patch_function() -> Any:
    """The library's patch flood, or None: a library built before it lacks
    it, and keeps every other sweep."""
    global _patch_looked, _patch_flood
    library = _load()
    if library is None:
        return None
    if _patch_looked:
        return _patch_flood
    with _lock:
        if not _patch_looked:
            try:
                function = library.cvx_patch_flood
                pointer, size = ctypes.c_void_p, ctypes.c_int64
                function.restype = ctypes.c_int
                function.argtypes = [pointer, size, pointer, pointer, pointer, pointer,
                                     pointer, pointer, size, pointer, size]
                _patch_flood = function
            except AttributeError:
                _patch_flood = None
            _patch_looked = True
    return _patch_flood


def patch_flood(level, closed, offsets, seeds):
    """``regional_refinement_hydrology.priority_flood``'s flood of a padded
    patch: ``level`` the padded heights (float64, finite on every open
    cell), ``closed`` a byte per cell (set where nothing floods), the
    neighbours' ``offsets`` and the ``seeds`` in the order they enter.
    Returns (filled, parent, order) as new arrays, or None when the kernel
    does not take the call."""
    function = _patch_function()
    if function is None:
        return None
    level = np.ascontiguousarray(level, dtype=np.float64)
    count = level.size
    flags = np.ascontiguousarray(closed, dtype=np.uint8).copy()
    if level.ndim != 1 or flags.size != count or not np.isfinite(level[flags == 0]).all():
        return None
    seeds = np.ascontiguousarray(seeds, dtype=np.int64)
    if seeds.size and (seeds.min() < 0 or seeds.max() >= count):
        return None
    offsets = np.ascontiguousarray(offsets, dtype=np.int64)
    filled = level.copy()
    parent = np.full(count, -1, dtype=np.int64)
    order = np.empty(count, dtype=np.int64)
    taken = ctypes.c_int64(0)
    if function(level.ctypes.data, count, flags.ctypes.data, filled.ctypes.data,
                parent.ctypes.data, order.ctypes.data, ctypes.addressof(taken),
                offsets.ctypes.data, offsets.size, seeds.ctypes.data, seeds.size):
        return None
    return filled, parent, order[:taken.value].copy()


_rise_looked = False
_rise_fill: Any = None


def _rise_function() -> Any:
    """The library's rising fill, or None: a library built before it lacks
    it, and keeps every other sweep."""
    global _rise_looked, _rise_fill
    library = _load()
    if library is None:
        return None
    if _rise_looked:
        return _rise_fill
    with _lock:
        if not _rise_looked:
            try:
                function = library.cvx_fill_rise
                pointer, size = ctypes.c_void_p, ctypes.c_int64
                function.restype = ctypes.c_int
                function.argtypes = [pointer, pointer, pointer, size, size, pointer]
                _rise_fill = function
            except AttributeError:
                _rise_fill = None
            _rise_looked = True
    return _rise_fill


def fill_rise(elevation, drains, rise):
    """``downscale.fill_depressions``'s settled surface in one flood:
    ``elevation`` a finite 2-D patch, ``drains`` where water leaves it,
    ``rise`` (a number or a plane, never below zero) each cell's least step
    above its outlet. Returns the filled patch, or None when the kernel
    does not take the call."""
    function = _rise_function()
    if function is None:
        return None
    elevation = np.ascontiguousarray(elevation, dtype=np.float64)
    if elevation.ndim != 2 or not np.isfinite(elevation).all():
        return None
    rise = np.ascontiguousarray(np.broadcast_to(np.asarray(rise, dtype=np.float64),
                                                elevation.shape))
    if not np.isfinite(rise).all() or (rise < 0).any():
        return None
    flags = np.ascontiguousarray(np.broadcast_to(np.asarray(drains, dtype=bool),
                                                 elevation.shape), dtype=np.uint8)
    filled = np.empty_like(elevation)
    height, width = elevation.shape
    if function(elevation.ctypes.data, flags.ctypes.data, rise.ctypes.data,
                height, width, filled.ctypes.data):
        return None
    return filled


_sweep_looked = False
_sweep: Any = None


def accumulate(order, receiver, accumulation) -> bool:
    """``downscale.accumulate_flow``'s sweep, in place on the flat float64
    ``accumulation``: each cell of ``order`` hands its water to its
    ``receiver`` (flat int64, -1 for none). Returns False, touching
    nothing, when the kernel does not take the call."""
    global _sweep_looked, _sweep
    library = _load()
    if library is None:
        return False
    if not _sweep_looked:
        with _lock:
            if not _sweep_looked:
                try:
                    function = library.cvx_accumulate
                    function.restype = None
                    function.argtypes = [ctypes.c_void_p, ctypes.c_int64, ctypes.c_void_p,
                                         ctypes.c_void_p]
                    _sweep = function
                except AttributeError:
                    _sweep = None
                _sweep_looked = True
    if _sweep is None:
        return False
    count = accumulation.size
    if (accumulation.dtype != np.float64 or not accumulation.flags.c_contiguous
            or receiver.size != count):
        return False
    order = np.ascontiguousarray(order, dtype=np.int64)
    receiver = np.ascontiguousarray(receiver, dtype=np.int64)
    if order.size and (order.min() < 0 or order.max() >= count):
        return False
    if receiver.size and receiver.max() >= count:
        return False
    _sweep(order.ctypes.data, order.size, receiver.ctypes.data, accumulation.ctypes.data)
    return True


_seed_looked = False
_seed_search: Any = None


def _seed_function() -> Any:
    """The library's nearest-seed search, or None: a library built before it
    lacks it, and keeps every other sweep."""
    global _seed_looked, _seed_search
    library = _load()
    if library is None:
        return None
    if _seed_looked:
        return _seed_search
    with _lock:
        if not _seed_looked:
            try:
                function = library.cvx_nearest_seed
                pointer, size = ctypes.c_void_p, ctypes.c_int64
                flag, real = ctypes.c_int, ctypes.c_double
                function.restype = ctypes.c_int
                function.argtypes = [size, size, pointer, pointer, pointer, flag, pointer, real,
                                     pointer, size, pointer, flag, pointer, pointer, size,
                                     pointer, pointer, pointer]
                _seed_search = function
            except AttributeError:
                _seed_search = None
            _seed_looked = True
    return _seed_search


def nearest_seed(passable, cost, seeds, names, *, dy: float, dx, moves, wraps: bool,
                 mean: bool = False, group=None, river=None, river_step: float = 0.0,
                 weights=None):
    """Which seed each passable cell is nearest by travel, as the searches of
    ``biogeography._flood``, ``history_ground._flood`` and
    ``provinces._flood`` find it: (h, w) int32, -1 where none reaches.

    ``seeds`` are flat cells, each passable and given once, and ``names``
    the label each one spreads; ``dx`` and ``dy`` the cells' km (``dx`` a
    row); ``moves`` the (row, column) steps in the Python's order. A step is
    its length times the cost of the cell it enters (``mean``: the mean of
    the two cells'), times its label's entry in ``weights``, and
    ``river_step`` more where it enters ``river``; none leaves its cell's
    ``group``. None when the kernel does not take the call.
    """
    function = _seed_function()
    if function is None:
        return None
    passable = np.ascontiguousarray(passable, dtype=np.uint8)
    cost = np.ascontiguousarray(cost, dtype=np.float64)
    if passable.ndim != 2 or cost.shape != passable.shape or not passable.size:
        return None
    seeds = np.ascontiguousarray(seeds, dtype=np.int64)
    names = np.ascontiguousarray(names, dtype=np.int64)
    if (seeds.shape != names.shape or seeds.size
            and (seeds.min() < 0 or seeds.max() >= passable.size)):
        return None
    open_cells = passable != 0
    # A cost that is no number, or below zero, is the Python's to answer for.
    if not np.isfinite(cost[open_cells]).all() or (cost[open_cells] < 0).any():
        return None
    if group is not None:
        group = np.ascontiguousarray(group, dtype=np.int64)
    if river is not None:
        river = np.ascontiguousarray(river, dtype=np.uint8)
    if any(plane is not None and plane.shape != passable.shape for plane in (group, river)):
        return None
    if weights is not None:
        weights = np.ascontiguousarray(weights, dtype=np.float64)
        if names.size and (names.min() < 0 or names.max() >= weights.size):
            return None
    h, w = passable.shape
    across = np.asarray(dx, dtype=np.float64).tolist()
    if len(across) != h:
        return None
    half = 0.5 if mean else 1.0
    lengths = np.array([[math.hypot(dj * 0.5 * (across[i] + across[i + di]), di * dy) * half
                         if 0 <= i + di < h else 0.0 for di, dj in moves] for i in range(h)])
    steps = np.array(moves, dtype=np.int64)
    reach = np.empty(passable.size)
    owner = np.empty(passable.size, dtype=np.int64)

    def at(plane):
        return None if plane is None else plane.ctypes.data

    if function(h, w, at(passable), at(group), at(cost), int(mean), at(river), float(river_step),
                at(steps), len(steps), at(lengths), int(wraps), at(seeds), at(names), seeds.size,
                at(weights), at(reach), at(owner)):
        return None
    return owner.astype(np.int32).reshape(h, w)


def native_flats(neighbours, height, land, flat_land, receiver, flat_distance):
    """``depression_hierarchy.native_drainage``'s walk across the flats.

    Returns (receiver, flat_distance) as new arrays (int64 and int32), or
    None when the kernel does not take the call.
    """
    library = _load()
    if library is None:
        return None
    height = np.ascontiguousarray(height, dtype=np.float64)
    count = height.size
    neighbours = np.asarray(neighbours)
    if height.ndim != 1 or neighbours.ndim != 2 or neighbours.shape[1] != count:
        return None
    adjacent = _cell_major(neighbours)
    if adjacent.size and (adjacent.min() < 0 or adjacent.max() >= count):
        return None
    land = np.ascontiguousarray(land, dtype=np.uint8)
    flat_land = np.ascontiguousarray(flat_land, dtype=np.uint8)
    seen = (flat_land == 0).astype(np.uint8)
    receiver = np.ascontiguousarray(receiver, dtype=np.int64).copy()
    distance = np.ascontiguousarray(flat_distance, dtype=np.int64).copy()
    if land.size != count or flat_land.size != count or receiver.size != count or distance.size != count:
        return None
    if library.cvx_native_flats(adjacent.ctypes.data, adjacent.shape[1], height.ctypes.data,
                                land.ctypes.data, flat_land.ctypes.data, seen.ctypes.data,
                                receiver.ctypes.data, distance.ctypes.data, count):
        return None
    return receiver, distance.astype(np.int32)


def _copied(pointer, count, dtype, width=1):
    if count <= 0:
        return np.zeros((0, width) if width > 1 else 0, dtype=dtype)
    view = np.ctypeslib.as_array(pointer, shape=(count * width,))
    out = view.astype(dtype, copy=True)
    return out.reshape(count, width) if width > 1 else out


def hierarchy_sweep(neighbours, heights, cell_area, land, order, union, active):
    """``depression_hierarchy.build_hierarchy``'s sweep over ``order``.

    ``neighbours`` is (degree, cells); ``heights``, ``cell_area`` and
    ``land`` the flat planes; ``union`` and ``active`` the sweep's starting
    union parents and active flags. Returns (records, junctions, union,
    tree, component_area, owned), the records as the sweep's dicts and the
    junctions as the arrays (level, contact start, contact rows) that
    ``depression_hierarchy.SpillJunctions`` reads, or None when the kernel does not
    take the call (the caller then sweeps in Python from its own state).
    """
    library = _load()
    if library is None:
        return None
    # The sweep sums each plateau as NumPy would (world/grid_kernel.py).
    from .grid_kernel import sums_agree
    if not sums_agree(library):
        return None
    heights = np.ascontiguousarray(heights, dtype=np.float64)
    cell_area = np.ascontiguousarray(cell_area, dtype=np.float64)
    count = heights.size
    neighbours = np.asarray(neighbours)
    if (heights.ndim != 1 or cell_area.shape != heights.shape or neighbours.ndim != 2
            or neighbours.shape[1] != count or not np.isfinite(heights).all()
            or not np.isfinite(cell_area).all()):
        return None
    adjacent = _cell_major(neighbours)
    if adjacent.size and (adjacent.min() < 0 or adjacent.max() >= count):
        return None
    is_land = np.ascontiguousarray(land, dtype=np.uint8)
    order = np.ascontiguousarray(order, dtype=np.int64)
    flags = np.ascontiguousarray(active, dtype=np.uint8).copy()
    union = np.ascontiguousarray(union, dtype=np.int64).copy()
    if is_land.size != count or flags.size != count or union.size != count:
        return None
    tree = np.zeros(count, dtype=np.int64)
    area = np.zeros(count)
    moment = np.zeros(count)
    owned = np.zeros(count, dtype=np.int64)
    result = ctypes.POINTER(_HierarchyResult)()
    status = library.cvx_hierarchy(
        adjacent.ctypes.data, adjacent.shape[1], heights.ctypes.data, cell_area.ctypes.data,
        is_land.ctypes.data, count, order.ctypes.data, order.size, flags.ctypes.data,
        union.ctypes.data, tree.ctypes.data, area.ctypes.data, moment.ctypes.data,
        owned.ctypes.data, ctypes.byref(result))
    if status != 0 or not result:
        return None
    try:
        found = result.contents
        n = int(found.records)
        parent = _copied(found.parent, n, np.int64).tolist()
        pit = _copied(found.pit, n, np.int64).tolist()
        spill_from = _copied(found.spill_from, n, np.int64).tolist()
        spill_to = _copied(found.spill_to, n, np.int64).tolist()
        junction = _copied(found.junction, n, np.int64).tolist()
        closed = _copied(found.closed, n, np.int64).tolist()
        child_start = _copied(found.child_start, n + 1, np.int64).tolist()
        birth = _copied(found.birth, n, np.float64).tolist()
        spill = _copied(found.spill, n, np.float64).tolist()
        areas = _copied(found.area, n, np.float64).tolist()
        capacity = _copied(found.capacity, n, np.float64).tolist()
        child = _copied(found.child, int(found.children), np.int64).tolist()
        level = _copied(found.level, int(found.junctions), np.float64)
        contact_start = _copied(found.contact_start, int(found.junctions) + 1, np.int64)
        contact = _copied(found.contact, int(found.contacts), np.int64, 3)
    finally:
        library.cvx_hierarchy_free(result)
    records = [dict(id=i + 1, children=tuple(child[child_start[i]:child_start[i + 1]]),
                    parent=parent[i], pit=pit[i], birth_m=birth[i],
                    spill_m=spill[i] if closed[i] else None,
                    spill_from=spill_from[i], spill_to=spill_to[i], area_m2=areas[i],
                    capacity_m3=capacity[i] if closed[i] else None, junction=junction[i])
               for i in range(n)]
    # The junctions stay as the sweep's arrays (PERF-S7c): a Full world has
    # half a million, of which its lakes name a few thousand, and making each
    # a record took longer than the sweep (depression_hierarchy.SpillJunctions).
    junctions = (level, contact_start, contact.reshape(-1, 3))
    return records, junctions, union, tree, area, owned


def label4(inside: np.ndarray, cell_area: np.ndarray):
    """``analysis._label_components``' fill: (labels int32 (h, w), flat cells
    in the Python's listing order, each component's start in them and its
    area), or None when the kernel does not take the call."""
    library = _load()
    if library is None or inside.ndim != 2 or inside.shape != cell_area.shape:
        return None
    h, w = inside.shape
    inside = np.ascontiguousarray(inside, dtype=np.uint8)
    cell_area = np.ascontiguousarray(cell_area, dtype=np.float64)
    count = int(np.count_nonzero(inside))
    labels = np.empty((h, w), dtype=np.int32)
    cells = np.empty(count, dtype=np.int64)
    starts = np.empty(count + 1, dtype=np.int64)
    areas = np.empty(count, dtype=np.float64)
    stack = np.empty(count, dtype=np.int64)
    components = library.cvx_label4(h, w, inside.ctypes.data, cell_area.ctypes.data,
                                     labels.ctypes.data, cells.ctypes.data, starts.ctypes.data,
                                     areas.ctypes.data, stack.ctypes.data)
    return labels, cells, starts[:components + 1], areas[:components]


def self_check() -> Optional[str]:
    """Why the loaded library's sweeps differ from the Python ones, or None.

    For the build's check of the library (world/transport_kernel.self_check):
    small fixed terrains, with plateaus, signed zeros and a pole, swept both
    ways must agree on every value.
    """
    if not enabled():
        return f"its flood sweeps are off ({ENV}=0)"
    if _load() is None:
        return "it lacks the flood sweeps (built from older source?)"
    from .hydrography import _priority_flood_core
    from .sphere import Grid
    grid = Grid(24, 12, 6371.0)
    rng = np.random.default_rng(20261110)
    for case in range(3):
        z = np.round(rng.normal(0.0, 300.0, (grid.h, grid.w)), -1 if case else 2)
        if case == 2:
            z[3:7, 4:12] = 0.0
            z[4, 5] = -0.0
        land = z > -50.0
        kernel = _priority_flood_core(grid, z, land)
        with python_only():
            python = _priority_flood_core(grid, z, land)
        if not all(np.array_equal(a, b) and a.dtype == b.dtype for a, b in zip(kernel, python)):
            return "its priority flood does not reproduce the Python one"
        if not np.array_equal(np.signbit(kernel[0]), np.signbit(python[0])):
            return "its priority flood does not reproduce the Python one"
        from .regional_refinement_hydrology import priority_flood as patch
        rim = np.zeros(z.shape, dtype=bool)
        rim[0, :] = rim[:, 0] = True
        kernel = patch(z, land, rim)
        with python_only():
            python = patch(z, land, rim)
        if not all(np.array_equal(a, b) and a.dtype == b.dtype for a, b in zip(kernel, python)):
            return "its patch flood does not reproduce the Python one"
        from .analysis import _label_components
        mask = rng.random((grid.h, grid.w)) > 0.45
        mask[:, 0] = mask[:, -1] = True
        kernel = _label_components(grid, mask)
        with python_only():
            python = _label_components(grid, mask)
        if not _same_components(kernel, python):
            return "its component labels do not reproduce the Python ones"
    return None


def _same_components(a, b) -> bool:
    """Two ``_label_components`` answers are the same, value and type."""
    if not (np.array_equal(a[0], b[0]) and a[0].dtype == b[0].dtype) or len(a[1]) != len(b[1]):
        return False
    for x, y in zip(a[1], b[1]):
        if x.keys() != y.keys():
            return False
        for key in x:
            if isinstance(x[key], np.ndarray):
                if not (np.array_equal(x[key], y[key]) and x[key].dtype == y[key].dtype):
                    return False
            elif type(x[key]) is not type(y[key]) or x[key] != y[key]:
                return False
    return True
