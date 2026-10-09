"""Cell-centred sampling of complete equirectangular scientific grids."""

import numpy as np


def _shape(shape):
    if (len(shape) != 2 or any(not isinstance(n, (int, np.integer)) or n < 1
                               for n in shape)):
        raise ValueError("A target grid needs two positive integer dimensions")
    return tuple(map(int, shape))


def linear_grid(field, shape):
    """Convex interpolation; longitude wraps and latitude clamps at the poles.

    Both grids cover the same globe. This samples a field at target cell
    centres, not a conservative redistribution of cell totals or gap filling.
    Four source neighbours suffice at every ratio, including odd grids.
    """
    shape = _shape(shape)
    raw = np.asarray(field)
    if raw.ndim != 2 or not raw.size or raw.dtype.kind not in "buif":
        raise ValueError("Grid sampling needs a nonempty two-dimensional real field")
    source = np.asarray(raw, dtype=float)
    if not np.isfinite(source).all():
        raise ValueError("Grid sampling requires finite source values")
    if source.shape == shape:
        return source.copy()
    h, w = source.shape
    y = np.clip((np.arange(shape[0]) + 0.5) * h / shape[0] - 0.5, 0, h - 1)
    x = (np.arange(shape[1]) + 0.5) * w / shape[1] - 0.5
    r, c = np.floor(y).astype(int), np.floor(x).astype(int)
    fy, fx = (y - r)[:, None], (x - c)[None, :]
    # Normalize so very large finite magnitudes cannot overflow intermediate
    # sums; the convex result remains within the original source bounds.
    magnitude = max(float(np.max(np.abs(source))), np.finfo(float).tiny)
    values = source / magnitude
    left, right = c % w, (c + 1) % w
    lower = np.minimum(r + 1, h - 1)
    top = values[np.ix_(r, left)] * (1 - fx) + values[np.ix_(r, right)] * fx
    bottom = values[np.ix_(lower, left)] * (1 - fx) + values[np.ix_(lower, right)] * fx
    out = top * (1 - fy) + bottom * fy
    return np.clip(out, values.min(), values.max()) * magnitude


def overlapping_mask(mask, shape):
    """Whether any positive-area source cell overlaps each target cell.

    Unlike centre sampling, this keeps narrow islands when making a coarse
    land-support mask. Exact integer edges exclude cells that only touch.
    """
    shape = _shape(shape)
    source = np.asarray(mask, dtype=bool)
    if source.ndim != 2 or not source.size:
        raise ValueError("Mask sampling needs a nonempty two-dimensional grid")
    h, w = source.shape
    r = np.arange(shape[0], dtype=np.int64)
    c = np.arange(shape[1], dtype=np.int64)
    r0, r1 = r * h // shape[0], ((r + 1) * h + shape[0] - 1) // shape[0]
    c0, c1 = c * w // shape[1], ((c + 1) * w + shape[1] - 1) // shape[1]
    sums = np.pad(source.astype(np.int64).cumsum(0).cumsum(1), ((1, 0), (1, 0)))
    count = (sums[np.ix_(r1, c1)] - sums[np.ix_(r0, c1)]
             - sums[np.ix_(r1, c0)] + sums[np.ix_(r0, c0)])
    return count > 0
