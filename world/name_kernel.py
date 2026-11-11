"""The look-alike screen of the name forge, compiled, with NumPy as the fallback.

Every name a build draws is screened against every name drawn before it
(world/naming.py ``_SimilarityScreen``): a bound on the edit distance from
the two words' letter counts, worked out over the whole list in NumPy for
each of some 17,000 drafts of a Quick world, about half a second in all.
The compiled library that carries the moisture transport
(native/atlas_transport, built and bundled by desktop/build/build.py) also
carries the screen: the same integer bound and the same double budget, so
the same names pass (tests/test_name_kernel.py).

Absence is never an error: without the library, with one built from older
source, or for any call it refuses, NumPy screens. For measurement:

    ATLAS_NAME_KERNEL=0     always screen in NumPy
"""

from __future__ import annotations

import contextlib
import ctypes
import os
import threading
from typing import Any, List, Optional

import numpy as np

ENV = "ATLAS_NAME_KERNEL"

#: ``CVX_NAMES_VERSION`` in native/atlas_transport/atlas_transport.c.
VERSION = 1

_lock = threading.Lock()
_library: Any = None
_looked = False
_scope = threading.local()


def enabled() -> bool:
    value = os.environ.get(ENV, "").strip().lower()
    return value not in {"0", "false", "no", "off"}


@contextlib.contextmanager
def python_only():
    """This thread's screens in NumPy for the duration (the reference)."""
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
                library.cvx_names_version.restype = ctypes.c_int
                library.cvx_names_version.argtypes = []
                pointer, size = ctypes.c_void_p, ctypes.c_int64
                library.cvx_names_screen.restype = ctypes.c_int64
                library.cvx_names_screen.argtypes = [
                    pointer, pointer, size, size, ctypes.c_int32, pointer, ctypes.c_double,
                    pointer]
                if library.cvx_names_version() != VERSION:
                    library = None
        except (OSError, AttributeError, ValueError, TypeError):
            library = None
        _library = library if enabled() else None
        _looked = True
        return _library


def available() -> bool:
    return _load() is not None


def screen(lengths: np.ndarray, counts: np.ndarray, start: int, stop: int, length: int,
           letters: np.ndarray, threshold: float) -> Optional[List[int]]:
    """``_SimilarityScreen.candidates``' indices, or None when the kernel
    does not take the call. ``lengths`` (int32) and ``counts`` (int32, 26
    a row) are the screen's own buffers, rows ``start`` to ``stop``."""
    library = _load()
    if library is None or lengths.dtype != np.int32 or counts.dtype != np.int32 \
            or letters.dtype != np.int32 or letters.shape != (26,) \
            or not (lengths.flags.c_contiguous and counts.flags.c_contiguous) \
            or counts.ndim != 2 or counts.shape[1] != 26 or stop > len(lengths) \
            or stop > len(counts):
        return None
    letters = np.ascontiguousarray(letters)
    out = np.empty(max(0, stop - start), dtype=np.int64)
    found = library.cvx_names_screen(lengths.ctypes.data, counts.ctypes.data, int(start),
                                     int(stop), int(length), letters.ctypes.data,
                                     float(threshold), out.ctypes.data)
    return out[:found].tolist()


def self_check() -> Optional[str]:
    """Why the loaded library's screen differs from NumPy's, or None."""
    if not enabled():
        return f"its name screen is off ({ENV}=0)"
    if _load() is None:
        return "it lacks the name screen (built from older source?)"
    from .naming import _SimilarityScreen
    words = ["kalath", "kalith", "morrow", "tarnwick", "tanbokihi", "taipakihi",
             "a", "zzz", "elendor", "elendil", "ruvashka", "ruvashke"]
    names = _SimilarityScreen(words)
    for word in words + ["kalath", "tarnwik", "q"]:
        for threshold in (0.82, 0.72, 0.5):
            compiled = names.candidates(word, threshold, 2)
            with python_only():
                reference = names.candidates(word, threshold, 2)
            if compiled != reference:
                return "its name screen does not reproduce NumPy's"
    return None
