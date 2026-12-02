"""Linear solves on a flat world's grid (docs/design/flat-worlds.md, P3).

The flat climate (world/flat_climate.py, world/flat_currents.py) reduces
three of its parts to sparse linear systems on the sheet's cells, each a
five-point stencil:

* the energy balance, one complex system per harmonic of the year;
* the wind-driven gyre of each basin (Stommel's equation);
* the steady moisture of each month (upwind transport with rain-out).

:class:`Stencil` holds a sheet's east, west, north and south neighbours
(wrapped on a torus, missing past an edge that does not wrap), and
:func:`bicgstab` solves a batch of such systems at once: ``x`` and ``b`` are
``(batch, cells)``, each row its own system with its own scalars, so twelve
months or seven harmonics cost one pass of NumPy per iteration rather than
twelve. Nothing here knows any physics.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

#: The neighbour directions, in the order the tables keep them.
EAST, WEST, NORTH, SOUTH = range(4)
#: Each direction's unit step on the sheet (east, north).
NORMALS = ((1.0, 0.0), (-1.0, 0.0), (0.0, 1.0), (0.0, -1.0))
#: The direction across the same face from the other side.
OPPOSITE = (WEST, EAST, SOUTH, NORTH)


@dataclass
class Stencil:
    """The five-point neighbourhood of a ``h x w`` sheet, cells flattened
    row by row. ``neighbour[d]`` is each cell's neighbour in direction ``d``
    (:data:`EAST` ...), or ``n`` (one past the last cell, read as zero) where
    the sheet ends."""

    h: int
    w: int
    neighbour: np.ndarray        # (4, n) int64

    @property
    def n(self) -> int:
        return self.h * self.w

    @property
    def missing(self) -> np.ndarray:
        """(4, n): where a cell has no neighbour in a direction."""
        return self.neighbour == self.n

    def matvec(self, diag, off, x):
        """``diag * x + sum_d off[d] * x[neighbour[d]]`` for a batch ``x``
        of shape ``(batch, n)``; ``off`` is ``(4, batch or 1, n)``."""
        padded = np.concatenate([x, np.zeros((x.shape[0], 1), dtype=x.dtype)], axis=1)
        out = diag * x
        for d in range(4):
            out = out + off[d] * padded[:, self.neighbour[d]]
        return out


def stencil(h: int, w: int, wraps: bool, wraps_y: bool | None = None) -> Stencil:
    """The neighbour table of a ``h x w`` sheet; row 0 is the north edge."""
    n = h * w
    rows, cols = np.divmod(np.arange(n), w)
    table = np.empty((4, n), dtype=np.int64)
    if wraps_y is None:
        wraps_y = wraps
    for d, (dr, dc) in enumerate(((0, 1), (0, -1), (-1, 0), (1, 0))):
        r, c = rows + dr, cols + dc
        if wraps:
            c %= w
        if wraps_y:
            r %= h
        ok = (r >= 0) & (r < h) & (c >= 0) & (c < w)
        table[d] = np.where(ok, r * w + c, n)
    return Stencil(h=h, w=w, neighbour=table)


def _dot(a, b):
    """Row-by-row inner products, conjugating the first."""
    return np.sum(np.conj(a) * b, axis=1, keepdims=True)


def bicgstab(stencil_, diag, off, b, *, x0=None, tol=1e-6, maxiter=600):
    """Solve ``A x = b`` for each row of ``b`` by BiCGSTAB (van der Vorst
    1992) with a diagonal preconditioner.

    ``A`` is ``stencil_.matvec(diag, off, .)``. ``diag`` is ``(batch or 1,
    n)``. A row stops improving once its residual is under ``tol`` of its
    right-hand side; the batch stops when every row has, or at ``maxiter``.
    Returns ``(x, relative residual per row, iterations)``.
    """
    b = np.asarray(b)
    dtype = np.result_type(b, diag, off, np.float64)
    b = b.astype(dtype, copy=False)
    diag = np.broadcast_to(np.asarray(diag, dtype=dtype), b.shape)
    inverse = 1.0 / np.where(np.abs(diag) > 0.0, diag, 1.0)

    def apply(v):
        return stencil_.matvec(diag, off, v)

    x = np.zeros_like(b) if x0 is None else np.asarray(x0, dtype=dtype).copy()
    r = b - apply(x)
    r_hat = r.copy()
    scale = np.maximum(np.sqrt(np.real(_dot(b, b))), 1e-300)
    rho = alpha = omega = np.ones((b.shape[0], 1), dtype=dtype)
    v = np.zeros_like(b)
    p = np.zeros_like(b)
    tiny = 1e-300
    residual = np.sqrt(np.real(_dot(r, r))) / scale
    broken = np.zeros(residual.shape, dtype=bool)
    iterations = 0
    for iterations in range(1, maxiter + 1):
        active = (residual > tol) & ~broken
        if not active.any():
            iterations -= 1
            break
        rho_new = _dot(r_hat, r)
        beta = (rho_new / np.where(np.abs(rho) > tiny, rho, tiny)) * (
            alpha / np.where(np.abs(omega) > tiny, omega, tiny))
        p = r + beta * (p - omega * v)
        p_hat = inverse * p
        v = apply(p_hat)
        denominator = _dot(r_hat, v)
        alpha = rho_new / np.where(np.abs(denominator) > tiny, denominator, tiny)
        s = r - alpha * v
        s_hat = inverse * s
        t = apply(s_hat)
        tt = _dot(t, t)
        omega = _dot(t, s) / np.where(np.abs(tt) > tiny, tt, tiny)
        step = alpha * p_hat + omega * s_hat
        # A row already solved keeps its answer, and so does one whose
        # iteration broke down.
        broken |= active & ~np.isfinite(step).all(axis=1, keepdims=True)
        active = active & ~broken
        x = np.where(active, x + step, x)
        r = np.where(active, s - omega * t, r)
        rho = rho_new
        residual = np.where(active, np.sqrt(np.real(_dot(r, r))) / scale, residual)
    return x, residual[:, 0], iterations
