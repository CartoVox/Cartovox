"""How many threads numpy's own OpenBLAS may start.

It takes every core it can see, and its threads wait for each other by
spinning: a small product (four seasons' weighted mean, a 240-wide block)
then costs a fraction of its time in work and the rest in cores taken from
whatever else runs. A climate window of 46x63 cells took 10 s of processor
time so, and 3.8 s with one thread, for the same numbers. Where numpy is
built on something else (Accelerate on a Mac) nothing changes.
"""
from __future__ import annotations

import ctypes
import glob
import os

import numpy as np

#: Enough for the dense solves (world/tide_solver.py) and for a build.
BLAS_THREADS = 4


class BlasThreads:
    """Hold OpenBLAS to ``limit`` threads for a block, or for good with
    :meth:`hold`, where it can be reached."""

    _lib = None
    _looked = False

    def __init__(self, limit: int = BLAS_THREADS):
        self.limit = max(1, int(limit))
        self.before = None

    @classmethod
    def _library(cls):
        if not cls._looked:
            cls._looked = True
            base = os.path.dirname(np.__file__)
            for path in (glob.glob(os.path.join(base, os.pardir, "numpy.libs", "*openblas*"))
                         + glob.glob(os.path.join(base, ".dylibs", "*openblas*"))):
                try:
                    lib = ctypes.CDLL(path)
                except OSError:
                    continue
                for prefix in ("scipy_openblas", "openblas"):
                    for suffix in ("64_", ""):
                        setter = getattr(lib, f"{prefix}_set_num_threads{suffix}", None)
                        getter = getattr(lib, f"{prefix}_get_num_threads{suffix}", None)
                        if setter is not None and getter is not None:
                            getter.restype = ctypes.c_int
                            cls._lib = (setter, getter)
                            return cls._lib
        return cls._lib

    def hold(self) -> "BlasThreads":
        lib = self._library()
        if lib is not None:
            self.before = int(lib[1]())
            if self.before > self.limit:
                lib[0](ctypes.c_int(self.limit))
        return self

    __enter__ = hold

    def __exit__(self, *exc):
        lib = self._library()
        if lib is not None and self.before and self.before > self.limit:
            lib[0](ctypes.c_int(self.before))
        return False
