"""The atlas plates' raster loops, compiled, with the NumPy as the fallback.

An illustrated plate (world/atlas.py, world/atlas_stages.py) is painted on a
float32 canvas three times the delivered sheet on each side, and most of
its raster time is two kinds of whole-canvas pass: the tints and layers
blended into it (``Canvas.tint_rows``, ``Canvas.over_rows``, a few dozen a
plate, each three colour planes of temporaries in NumPy) and the box blurs
the washes, shores and frontiers are softened with (``atlas._box``, a
padded running sum per axis). The compiled library that carries the
moisture transport (native/atlas_transport, built and bundled by
desktop/build/build.py) also carries these, pixel by pixel in float32: the
same operations in the same order, each rounded to float, the running sums
added one after another as ``np.cumsum`` adds them, so every pixel is the
one NumPy paints (tests/test_plate_kernel.py).

Absence is never an error: without the library, with one built from older
source, or for any call it refuses (another dtype, a layout it does not
read), NumPy computes them. For measurement:

    ATLAS_PLATE_KERNEL=0     always use NumPy
"""

from __future__ import annotations

import contextlib
import ctypes
import os
import threading
from typing import Any, Optional

import numpy as np

ENV = "ATLAS_PLATE_KERNEL"

#: ``CVX_PLATE_VERSION`` in native/atlas_transport/atlas_transport.c.
VERSION = 1

#: The widest box radius the kernel takes.
MAX_RADIUS = 2 ** 22 - 1

#: The mask dtypes the tint reads, by the kernel's kind number.
_KINDS = {np.dtype(np.float32): 0, np.dtype(np.float64): 1, np.dtype(np.bool_): 2}

_lock = threading.Lock()
_library: Any = None
_looked = False
_scope = threading.local()


def enabled() -> bool:
    value = os.environ.get(ENV, "").strip().lower()
    return value not in {"0", "false", "no", "off"}


@contextlib.contextmanager
def numpy_only():
    """This thread's plate passes in NumPy for the duration (the reference)."""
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
                library.cvx_plate_version.restype = ctypes.c_int
                library.cvx_plate_version.argtypes = []
                pointer, size, flag = ctypes.c_void_p, ctypes.c_int64, ctypes.c_int
                library.cvx_plate_tint.restype = ctypes.c_int
                library.cvx_plate_tint.argtypes = [
                    pointer, size, size, pointer, flag, size, size, ctypes.c_float,
                    pointer, flag]
                library.cvx_plate_over.restype = ctypes.c_int
                library.cvx_plate_over.argtypes = [pointer, size, size, pointer, size, flag]
                library.cvx_plate_box_pass.restype = ctypes.c_int
                library.cvx_plate_box_pass.argtypes = [
                    pointer, pointer, size, size, size, flag, flag]
                library.cvx_plate_distance.restype = ctypes.c_int
                library.cvx_plate_distance.argtypes = [pointer, size, size, pointer, flag]
                library.cvx_plate_rays.restype = ctypes.c_int
                library.cvx_plate_rays.argtypes = [
                    pointer, size, size, pointer, size, size, ctypes.c_double, pointer, size,
                    flag, pointer, flag]
                if library.cvx_plate_version() != VERSION:
                    library = None
        except (OSError, AttributeError, ValueError, TypeError):
            library = None
        _library = library if enabled() else None
        _looked = True
        return _library


def available() -> bool:
    return _load() is not None


def summary() -> str:
    """One plain line for a log: whether this process paints plates compiled."""
    if not enabled():
        return f"off ({ENV}=0); NumPy paints the plates' tints and blurs"
    return ("compiled" if available()
            else "not in the library; NumPy paints the plates' tints and blurs")


def _threads() -> int:
    from .transport_kernel import threads
    return threads()


def _canvas_rows(part: np.ndarray) -> bool:
    """A band of the plate's float32 RGB canvas, packed as the kernel reads it."""
    return (isinstance(part, np.ndarray) and part.dtype == np.float32 and part.ndim == 3
            and part.shape[2] == 3 and part.flags.c_contiguous and part.flags.writeable)


def tint_rows(part: np.ndarray, mask_a: Any, colour: tuple) -> bool:
    """``Canvas.tint_rows`` on the band ``part`` in place; False, having
    changed nothing, when the kernel does not take it."""
    library = _load()
    if library is None or not _canvas_rows(part):
        return False
    mask = mask_a if isinstance(mask_a, np.ndarray) else None
    if mask is None or mask.dtype not in _KINDS:
        return False
    try:
        mask = np.broadcast_to(mask, part.shape[:2])
    except ValueError:
        return False
    item = mask.itemsize
    if any(stride % item for stride in mask.strides):
        return False
    # The share and the colour as the NumPy expression rounds them: a
    # Python float meets a float32 array as a float32.
    scale = np.float32(colour[3] / 255.0)
    ink = np.asarray(colour[:3], np.float32)
    if not (np.isfinite(scale) and np.all(np.isfinite(ink))):
        return False
    return not library.cvx_plate_tint(
        part.ctypes.data, part.shape[0], part.shape[1], mask.ctypes.data, _KINDS[mask.dtype],
        mask.strides[0] // item, mask.strides[1] // item, float(scale), ink.ctypes.data,
        _threads())


def over_rows(part: np.ndarray, layer: Any) -> bool:
    """``Canvas.over_rows`` on the band ``part`` in place; False, having
    changed nothing, when the kernel does not take it."""
    library = _load()
    if library is None or not _canvas_rows(part):
        return False
    if (not isinstance(layer, np.ndarray) or layer.dtype != np.uint8 or layer.ndim != 3
            or layer.shape != part.shape[:2] + (4,) or layer.strides[2] != 1
            or layer.strides[1] != 4 or layer.strides[0] < 0):
        return False
    return not library.cvx_plate_over(part.ctypes.data, part.shape[0], part.shape[1],
                                      layer.ctypes.data, layer.strides[0], _threads())


def box(plane: np.ndarray, k: int) -> Optional[np.ndarray]:
    """``atlas._box(plane, k)`` (two passes of each axis, rows first), or
    None when the kernel does not take it. ``plane`` is not written."""
    library = _load()
    if library is None:
        return None
    source = np.asarray(plane, np.float32)
    k = int(k)
    if source.ndim != 2 or not source.size or not 1 <= k <= MAX_RADIUS:
        return None
    source = np.ascontiguousarray(source)
    h, w = source.shape
    results = [np.empty((h, w), np.float32), np.empty((h, w), np.float32)]
    threads = _threads()
    step = 0
    for _ in range(2):
        for axis in (0, 1):
            target = results[step % 2]
            if library.cvx_plate_box_pass(source.ctypes.data, target.ctypes.data, h, w, k,
                                          axis, threads):
                return None
            source = target
            step += 1
    return source


def squared_distance(seeds: np.ndarray) -> Optional[np.ndarray]:
    """``labels.squared_distance_to(seeds)`` for a 2-D bool plane, or None
    when the kernel does not take it."""
    library = _load()
    if library is None or seeds.dtype != np.bool_ or seeds.ndim != 2 or not seeds.size:
        return None
    if seeds.shape[0] >= 2 ** 26:
        return None
    packed = np.ascontiguousarray(seeds).view(np.uint8)
    out = np.empty(seeds.shape)
    if library.cvx_plate_distance(packed.ctypes.data, seeds.shape[0], seeds.shape[1],
                                  out.ctypes.data, _threads()):
        return None
    return out


def rays(surface: np.ndarray, per_step: Any, offsets: list, *, rise: float = 0.0,
         horizon: bool = False) -> Optional[np.ndarray]:
    """The running maximum of ``relief_depth.cast_shadow``'s rays (or, with
    ``horizon``, of one direction of ``sky_view``) over ``offsets``, one
    (x, y) pixel step a ray step, or None when the kernel does not take it.
    ``surface`` is the float64 exaggerated ground, ``per_step`` the ground
    one step covers (a number, a column or a plane)."""
    library = _load()
    if (library is None or not isinstance(surface, np.ndarray) or surface.dtype != np.float64
            or surface.ndim != 2 or not surface.size):
        return None
    try:
        step = np.broadcast_to(np.asarray(per_step, dtype=np.float64), surface.shape)
    except ValueError:
        return None
    if any(stride % 8 for stride in step.strides):
        return None
    surface = np.ascontiguousarray(surface)
    moves = np.ascontiguousarray(np.asarray(offsets, dtype=np.int64).reshape(-1, 2))
    best = np.empty(surface.shape)
    if library.cvx_plate_rays(surface.ctypes.data, surface.shape[0], surface.shape[1],
                              step.ctypes.data, step.strides[0] // 8, step.strides[1] // 8,
                              float(rise), moves.ctypes.data, moves.shape[0], int(horizon),
                              best.ctypes.data, _threads()):
        return None
    return best


#: Threads the self-check splits its calls into.
CHECK_THREADS = 4


def self_check() -> Optional[str]:
    """Why the loaded library's plate passes differ from NumPy's, or None.

    For the build's check of the library (world/transport_kernel.self_check):
    a canvas tinted and layered with every mask dtype, signed zeros and a
    broadcast mask, planes blurred at several radii and distance transforms
    of sparse, empty-columned and seedless masks, and a relief depth with a
    hole in its ground, both ways and split over
    several threads, must agree on every bit.
    """
    if not enabled():
        return f"its plate passes are off ({ENV}=0)"
    if _load() is None:
        return "it lacks the plate passes (built from older source?)"
    from .atlas import _box
    from .atlas_stages import Canvas
    from .transport_kernel import thread_scope
    rng = np.random.default_rng(20261126)
    h, w = 96, 700
    start = (rng.random((h, w, 3)) * 255).astype(np.float32)
    # A mask's zero may carry either sign (NumPy's clip keeps it on some
    # builds and not on others), which reaches a pixel only where the canvas
    # itself holds -0.0; no plate's canvas does, every paint being a colour
    # level, so the check holds the masks to it and not the canvas.
    start[0, :3] = (0.0, 255.0, 0.0)
    masks = [rng.random((h, w)) * 1.4 - 0.2,
             (rng.random((h, w)) * 1.2 - 0.1).astype(np.float32),
             rng.random((h, w)) < 0.4,
             np.broadcast_to(rng.random(w).astype(np.float32), (h, w))]
    masks[1][0, :3] = (-0.0, 0.0, 1.0)
    layer = rng.integers(0, 256, (h, w, 4), dtype=np.uint8)
    plane = rng.normal(size=(h, w)).astype(np.float32)

    from .labels import squared_distance_to
    sparse = rng.random((61, 37)) < 0.03
    sparse[:, 5] = False

    def paint():
        canvas = Canvas(start.copy())
        for index, mask in enumerate(masks):
            canvas.tint(mask, (40 * index, 200, 17, 60 + 50 * index))
        canvas.over(layer)
        return (canvas.rgb, _box(plane, 1), _box(plane, 5), _box(plane[:7], 40),
                squared_distance_to(sparse), squared_distance_to(rng_seeds),
                squared_distance_to(np.zeros((9, 4), bool)))

    rng_seeds = rng.random((h, w)) < 0.002
    from .relief_depth import depth_shade
    ground = rng.random((40, 300)) * 3000.0
    ground[3, 7] = np.nan

    def shade():
        return depth_shade(ground, metres_per_pixel_x=np.linspace(800.0, 2000.0, 40)[:, None],
                           metres_per_pixel_y=1500.0, quality="full")

    def paint_all():
        return (*paint(), shade())
    with numpy_only():
        want = paint_all()
    for count in (1, CHECK_THREADS):
        with thread_scope(count):
            got = paint_all()
        if any(a.tobytes() != b.tobytes() for a, b in zip(got, want)):
            return "its plate passes do not reproduce NumPy's"
    return None
