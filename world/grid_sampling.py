"""Cell-centred sampling of complete equirectangular scientific grids."""

import numpy as np


def compact_shape(shape, divisor=2):
    """Keep tiny frames native; otherwise retain the established output size."""
    shape = _shape(shape)
    if not isinstance(divisor, (int, np.integer)) or divisor < 1:
        raise ValueError("Frame divisor must be a positive integer")
    small = tuple(n // divisor for n in shape)
    return shape if min(small) < 2 else small


def box_grid(field, shape, *, maximum=False):
    """Full-extent pixel-footprint mean or maximum, with no discarded edges.

    Means conserve the equal-angular pixel mean, not spherical area or water
    volume. Integer reductions use the original float32 block arithmetic.
    Fractional overlaps are separable and computed with exact integer edges.
    """
    shape = _shape(shape)
    raw = np.asarray(field)
    if raw.dtype.kind not in "buif":
        raise ValueError("Frame reduction requires a real numeric grid")
    source = np.asarray(raw, dtype=np.float32)
    if source.ndim != 2 or not source.size or not np.isfinite(source).all():
        raise ValueError("Frame reduction requires a finite nonempty real grid")
    if source.shape == shape:
        return source.copy()
    h, w = source.shape
    if h % shape[0] == 0 and w % shape[1] == 0:
        blocks = source.reshape(shape[0], h // shape[0], shape[1], w // shape[1])
        return blocks.max(axis=(1, 3)) if maximum else blocks.mean(axis=(1, 3))
    # Scaling bounds intermediate sums without changing the overlap weights.
    magnitude = max(float(np.abs(source).max()), np.finfo(float).tiny)
    values = source.astype(float) / magnitude
    for axis, target in enumerate(shape):
        values = np.moveaxis(values, axis, 0)
        count = values.shape[0]
        lo = np.arange(target, dtype=np.int64) * count
        hi = lo + count
        first, stop = lo // target, (hi + target - 1) // target
        reduced = np.full((target,) + values.shape[1:], -np.inf if maximum else 0.)
        for offset in range(int((stop - first).max())):
            indices = first + offset
            overlap = np.maximum(0, np.minimum(hi, (indices + 1) * target)
                                 - np.maximum(lo, indices * target))
            samples = values[np.minimum(indices, count - 1)]
            weights = (overlap / count).reshape((target,) + (1,) * (values.ndim - 1))
            if maximum:
                np.maximum(reduced, np.where(weights > 0, samples, -np.inf), out=reduced)
            else:
                reduced += samples * weights
        values = np.moveaxis(reduced, 0, axis)
    return (np.clip(values, float(source.min()) / magnitude,
                    float(source.max()) / magnitude) * magnitude).astype(np.float32)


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


def linear_at(field, shape, rows, cols):
    """``linear_grid(field, shape)[rows, cols]``, without the whole grid.

    The same four neighbours and the same arithmetic in the same order, so a
    place reads exactly the value the grid draws at its cell. Dividing by a
    positive magnitude preserves order, so the clip bounds are the grid's.
    """
    shape = _shape(shape)
    raw = np.asarray(field)
    if raw.ndim != 2 or not raw.size or raw.dtype.kind not in "buif":
        raise ValueError("Grid sampling needs a nonempty two-dimensional real field")
    source = np.asarray(raw, dtype=float)
    if not np.isfinite(source).all():
        raise ValueError("Grid sampling requires finite source values")
    rows = np.asarray(rows, dtype=np.int64)
    cols = np.asarray(cols, dtype=np.int64) % shape[1]
    if source.shape == shape:
        return source[rows, cols].copy()
    h, w = source.shape
    y = np.clip((rows + 0.5) * h / shape[0] - 0.5, 0, h - 1)
    x = (cols + 0.5) * w / shape[1] - 0.5
    r, c = np.floor(y).astype(int), np.floor(x).astype(int)
    fy, fx = y - r, x - c
    magnitude = max(float(np.max(np.abs(source))), np.finfo(float).tiny)
    left, right = c % w, (c + 1) % w
    lower = np.minimum(r + 1, h - 1)
    top = source[r, left] / magnitude * (1 - fx) + source[r, right] / magnitude * fx
    bottom = source[lower, left] / magnitude * (1 - fx) + source[lower, right] / magnitude * fx
    out = top * (1 - fy) + bottom * fy
    return np.clip(out, source.min() / magnitude, source.max() / magnitude) * magnitude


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
