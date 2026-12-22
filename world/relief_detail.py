"""Relief finer than a cell, for maps drawn closer than the world's grid.

Zoomed in, the World map's tiles and the styles' windows read the saved
heights through a bicubic sampler: past a few pixels a cell, a range became a
smooth swell and its shading a soft blur, the grid magnified. This module
adds the texture a cell cannot hold -- ridges, spurs and gullies a fraction of
a cell across -- as a seeded fractal laid on the world's own cells, so tiles,
windows and the antimeridian meet, and each octave fades in only once it
spans a few pixels on screen, so the whole world's fit is drawn as before.

The detail never contradicts the simulation. Its size is a share of the
local relief (the spread of the saved heights round each point), so a plain
stays a plain and a range gains crests; and it is bounded by the envelope of
those heights (``envelope``): a drawn point is never higher than the highest
saved cell beside it or lower than the lowest, and a peak cell's crest is
carved, never raised. It is shading and colour only: no saved field changes,
and every reading still uses the saved cells.
"""

from __future__ import annotations

import numpy as np

from . import tile_kernel
from .coastline import _lattice_hash

#: Lattice points a cell for each octave: the coarsest is a cell.
OCTAVES = (1.0, 2.0, 4.0, 8.0, 16.0, 32.0)
#: Each octave's share against the one before: a half keeps every octave's
#: slopes alike, as real relief's are.
PERSISTENCE = 0.5
#: Pixels an octave's lattice step must span on screen before it shows, and
#: over how many more it fades in.
MIN_PX = 2.0
FADE_PX = 3.0
#: How much of the local relief the detail may move a point on land. The
#: sea floor's finer features are world/seafloor_detail.py's.
LAND_SHARE = 0.4
#: Fractal noise rarely nears its bounds; this gain lets it use them.
GAIN = 3.0
#: The detail's salt: one for every map, so tiles and windows agree.
SALT = 0x7E11
#: Ridged noise's mean, taken off so the detail neither raises nor lowers
#: the ground on average.
_RIDGE_MEAN = 0.75


def shows(cell_px: float) -> bool:
    """Whether any octave shows at ``cell_px`` pixels a cell."""
    return float(cell_px) / min(OCTAVES) > MIN_PX


def envelope(field: np.ndarray, *, wrap: bool = True):
    """The least and the most of each cell's 3 x 3 neighbourhood. Read
    bilinearly at a pixel, they bound the four cells round it, so a point
    held between them stays within the saved heights about it."""
    z = np.asarray(field, dtype=np.float32)
    rows, columns = z.shape
    low, high = z.copy(), z.copy()
    for dy in (-1, 0, 1):
        index = np.clip(np.arange(rows) + dy, 0, rows - 1)
        for dx in (-1, 0, 1):
            if dx == dy == 0:
                continue
            if wrap:
                shifted = np.roll(z[index], dx, axis=1)
            else:
                shifted = z[index][:, np.clip(np.arange(columns) - dx, 0, columns - 1)]
            np.minimum(low, shifted, out=low)
            np.maximum(high, shifted, out=high)
    return low, high


def _octave(gx, gy, columns: int, frequency: float, key: int, wrap_rows=None) -> np.ndarray:
    """One octave of gradient noise, about -0.7 to 0.7, with whole lattice
    steps round the world so it wraps."""
    wrap = max(1, int(round(columns * frequency)))

    def gradients(left, top, width, height):
        uu, vv = np.meshgrid(np.arange(left, left + width), np.arange(top, top + height))
        if wrap_rows:
            vv %= round(wrap_rows * frequency)
        angle = np.pi * _lattice_hash(uu % wrap, vv, key)
        return np.cos(angle), np.sin(angle)
    # The compiled octave (world/tile_kernel.py) is the NumPy below.
    compiled = tile_kernel.lattice_noise(gx, gy, wrap / float(columns), frequency, gradients)
    if compiled is not None:
        return compiled
    u = gx * (wrap / float(columns))
    v = gy * frequency
    iu, iv = np.floor(u), np.floor(v)
    fu, fv = (u - iu).astype(np.float32), (v - iv).astype(np.float32)
    iu, iv = iu.astype(np.int64), iv.astype(np.int64)
    u0, v0 = int(iu.min()), int(iv.min())
    width, height = int(iu.max()) - u0 + 2, int(iv.max()) - v0 + 2
    if width * height <= iu.size:
        # The lattice the points span, hashed once and gathered.
        cos, sin = (part.ravel() for part in gradients(u0, v0, width, height))
        # Flat indices into the lattice, gathered with take: much quicker
        # than a two-dimensional fancy index over a tile.
        at = (iv - v0) * width + (iu - u0)

        def corner(dx, dy):
            index = at + (dy * width + dx)
            return np.take(cos, index), np.take(sin, index)
    else:
        def corner(dx, dy):
            row = (iv + dy) % round(wrap_rows * frequency) if wrap_rows else iv + dy
            angle = np.pi * _lattice_hash((iu + dx) % wrap, row, key)
            return np.cos(angle), np.sin(angle)
    su = fu * fu * fu * (fu * (fu * 6 - 15) + 10)
    sv = fv * fv * fv * (fv * (fv * 6 - 15) + 10)
    rows = []
    for dy in (0, 1):
        values = []
        for dx in (0, 1):
            cx, cy = corner(dx, dy)
            values.append(cx * (fu - dx) + cy * (fv - dy))
        rows.append(values[0] + (values[1] - values[0]) * su)
    return rows[0] + (rows[1] - rows[0]) * sv


def _land_octave(gx, gy, columns, frequency, key, wrap_rows):
    """Radially weighted gradients on equilateral triangles. Independent
    phases keep different octaves' zero crossings off the saved cell centres.
    Offset-row vertex addresses meet at the meridian and around a torus."""
    # Match the site's area to the square octave it replaces.
    cols = max(1, round(columns * frequency * np.sqrt(np.sqrt(3.) / 2)))
    row_frequency = cols / columns * 2 / np.sqrt(3.)
    rows = 2 * max(1, round(wrap_rows * row_frequency / 2)) if wrap_rows else None
    if rows:
        row_frequency = rows / wrap_rows
    phase_x, phase_y = .5 + .5 * _lattice_hash([0, 1], [1, 0], key)

    def gradients(col, row):
        angle = np.pi * _lattice_hash((col + row // 2) % cols, row % rows if rows else row, key)
        return np.cos(angle), np.sin(angle)

    def lattice(left, top, width, height):
        return gradients(np.arange(left, left + width)[None, :],
                         np.arange(top, top + height)[:, None])
    compiled = tile_kernel.lattice_noise(
        gx, gy, cols / columns, float(row_frequency), lattice, x_shift=float(phase_x),
        y_shift=float(phase_y), triangles=True)
    if compiled is not None:
        return compiled
    v = gy * row_frequency + phase_y
    u = gx * (cols / columns) - .5 * v + phase_x
    i, j = np.floor(u).astype(np.int64), np.floor(v).astype(np.int64)
    du, dv = (u - i).astype(np.float32), (v - j).astype(np.float32)

    # At map zoom many pixels share three vertices. Hash each vertex once
    # unless a projection cut would make the bounding rectangle larger
    # than the pixels being read.
    left, top = int(i.min()), int(j.min())
    width, height = int(i.max()) - left + 2, int(j.max()) - top + 2
    cached = width * height <= i.size
    if cached:
        cosines, sines = lattice(left, top, width, height)
        index = (j - top) * width + i - left

    def contribution(a, b):
        if cached:
            position = index + a + b * width
            cx, cy = np.take(cosines, position), np.take(sines, position)
        else:
            cx, cy = gradients(i + a, j + b)
        dx = du - a + .5 * (dv - b)
        dy = np.float32(np.sqrt(3.) / 2) * (dv - b)
        # The support ends at the triangle's opposite edge.
        weight = np.maximum(.75 - dx * dx - dy * dy, 0)
        weight *= weight
        return weight * weight * (dx * cx + dy * cy)

    upper = du + dv > 1
    return 5.8 * (contribution(1, 0) + contribution(0, 1) + contribution(upper, upper))


def detail(gx, gy, columns: int, cell_px: float, *, salt: int = SALT, wrap_rows=None):
    """Ridged fractal noise, -1 to 1, at cell positions ``gx``, ``gy`` (a
    centre at a whole number, on the world's own cells, ``columns`` round),
    drawn ``cell_px`` pixels a cell; None when no octave shows."""
    if not shows(cell_px):
        return None
    gx = np.asarray(gx, dtype=np.float64)
    gy = np.asarray(gy, dtype=np.float64)
    out = None
    variance = 0.0
    total = 0.0
    for octave, frequency in enumerate(OCTAVES):
        weight = PERSISTENCE ** octave
        total += weight
        step_px = float(cell_px) / frequency
        fade = float(np.clip((step_px - MIN_PX) / FADE_PX, 0.0, 1.0))
        if fade <= 0.0:
            continue
        noise = _land_octave(gx, gy, columns, frequency, int(salt) * 31 + octave, wrap_rows)
        amplitude = weight * fade
        variance += amplitude**2
        term = amplitude * noise
        out = term if out is None else out + term
    if out is None:
        return None
    # Fine wavelengths bend the same crest. Ridging each octave separately
    # superimposed intersecting, unrelated crests on every mountainside.
    crest = (1 - _RIDGE_MEAN) * np.sqrt(variance) - np.abs(out) / .7
    return np.clip((.6 * crest + .4 * out / .7) * (GAIN / total), -1, 1).astype(np.float32)


def add(z, noise, low, high, share: float) -> np.ndarray:
    """``z`` with ``noise`` (from ``detail``) of ``share`` of the local
    relief (``high`` - ``low``, the envelope read at each point), held
    within that envelope: the headroom left above (or below) a point scales
    how far the noise may take it there, so no point leaves the saved
    heights about it and a crest is carved, not raised."""
    z = np.asarray(z, dtype=np.float32)
    if noise is None:
        return z
    low = np.minimum(np.asarray(low, dtype=np.float32), z)
    high = np.maximum(np.asarray(high, dtype=np.float32), z)
    amplitude = np.float32(share) * (high - low)
    room = np.where(noise > 0, high - z, z - low)
    scale = np.clip(room / np.maximum(amplitude, 1e-3), 0.0, 1.0)
    return (z + noise * amplitude * scale).astype(np.float32)
