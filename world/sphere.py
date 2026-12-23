"""
Spherical grid, 3D coherent noise, and grid utilities.

The world is a sphere. This module provides the equirectangular sampling of it
(lat/lon arrays plus unit vectors per cell) and the noise / distance primitives
every later stage builds on. All neighbourhood operations wrap in longitude and
reflect at the poles.
"""

import threading
from .generation_performance import SidePool
from .machine import cpu_count
from functools import cached_property

import numpy as np


#: Cells squared that one pass of ``Grid.smooth`` spreads a field along each
#: axis, per unit weight: two cardinal neighbours at 0.175 and four diagonal
#: ones at 0.075, each one cell away along the axis.
SMOOTH_PASS_VARIANCE = 2 * 0.175 + 4 * 0.075


#: Row transforms' gains by (width, variance), built once: a smoothing
#: called thousands of times a build reuses a handful of variances.
_ZONAL_GAINS: dict = {}
_ZONAL_LOCK = threading.Lock()


def _zonal_plan(w, variance):
    key = (w, variance.tobytes())
    with _ZONAL_LOCK:
        plan = _ZONAL_GAINS.get(key)
    if plan is None:
        rows = np.flatnonzero(variance > 1e-12)
        if rows.size and rows[-1] - rows[0] + 1 == rows.size:
            rows = slice(int(rows[0]), int(rows[-1]) + 1)
        wave = 1.0 - np.cos(2.0 * np.pi * np.arange(w // 2 + 1) / w)
        plan = (rows, np.exp(-variance[rows, None] * wave[None, :]))
        with _ZONAL_LOCK:
            if len(_ZONAL_GAINS) >= 256:
                _ZONAL_GAINS.clear()
            _ZONAL_GAINS[key] = plan
    return plan


#: Row transforms of at least this many cells are split into row bands on a
#: small thread pool: pocketfft releases the GIL and the rows are independent,
#: so a Full plane (1440 x 720) runs about 3x faster in four bands. Smaller
#: planes do not repay the hand-off.
ZONAL_THREAD_CELLS = 1 << 19
ZONAL_BANDS = max(1, min(4, cpu_count() // 2))
_ZONAL_POOL = None


def _zonal_pool():
    global _ZONAL_POOL
    if _ZONAL_POOL is None:
        with _ZONAL_LOCK:
            if _ZONAL_POOL is None:
                _ZONAL_POOL = SidePool(ZONAL_BANDS, thread_name_prefix="zonal-fft")
    return _ZONAL_POOL


def _zonal_rows(block, gain, w, nonneg):
    spread = np.fft.irfft(np.fft.rfft(block, axis=-1) * gain, n=w, axis=-1)
    if nonneg:
        np.maximum(spread, 0.0, out=spread)
    return spread


def zonal_spread(field, variance, out=None):
    """Each row of ``field`` (``(..., h, w)``) diffused along itself, east-west
    with longitude wrapping, by a discrete heat kernel of ``variance[j]``
    cells squared for row ``j``.

    The kernel is the limit of many small three-point steps: its Fourier gain
    ``exp(-variance * (1 - cos k))`` is positive, keeps every row's mean
    (``k = 0``) and wraps, and a variance past the row's own length leaves the
    row at its mean (the cap at the poles, where a cell is a sliver). Rows of
    zero variance, and rows holding a non-finite value, are left as they are.
    A field with no negative value gets none back from rounding.
    """
    field = np.asarray(field)
    if out is None:
        out = np.array(field, dtype=np.result_type(field.dtype, np.float64), copy=True)
    elif out is not field:
        np.copyto(out, field)
    w = out.shape[-1]
    if w < 2:
        return out
    # Past 2 w**2 the row's longest wave keeps less than 1e-16 of itself.
    variance = np.minimum(np.asarray(variance, dtype=float), 2.0 * w * w)
    rows, gain = _zonal_plan(w, variance)
    if not isinstance(rows, slice) and not rows.size:
        return out
    block = out[..., rows, :]
    if not np.isfinite(block).all():
        if out.ndim != 2:
            return out
        index = np.arange(out.shape[0])[rows]
        finite = np.isfinite(out[index]).all(axis=-1)
        index, gain = index[finite], gain[finite]
        if not index.size:
            return out
        rows, block = index, out[index]
    nonneg = bool(block.min() >= 0)
    n = block.shape[-2]
    if ZONAL_BANDS < 2 or n * w < ZONAL_THREAD_CELLS or n < 2 * ZONAL_BANDS:
        out[..., rows, :] = _zonal_rows(block, gain, w, nonneg)
        return out
    # Each band writes its own rows of ``out``; the rows do not interact.
    cuts = [i * n // ZONAL_BANDS for i in range(ZONAL_BANDS + 1)]
    start = rows.start if isinstance(rows, slice) else None

    def band(i):
        a, b = cuts[i], cuts[i + 1]
        target = slice(start + a, start + b) if start is not None else rows[a:b]
        out[..., target, :] = _zonal_rows(block[..., a:b, :], gain[a:b], w, nonneg)

    for done in [_zonal_pool().submit(band, i) for i in range(ZONAL_BANDS)]:
        done.result()
    return out


class Grid:
    """Equirectangular sampling of a sphere.

    ``drawing=True`` makes a grid for a map sheet: its whole-grid planes
    (coordinates, unit vectors, cell sizes) are made on first read rather
    than all at once, and a cell size that is one value along each row is
    kept as that column, broadcast across the row (read-only). A sheet
    reads two of the ten planes, and at 2x the ten held a third of a
    gigabyte. The values are the same either way.
    """

    def __init__(self, width: int, height: int, radius_km: float, *,
                 drawing: bool = False):
        self.w = width
        self.h = height
        self.radius_km = radius_km
        # A running model keeps its processor choice when machine settings
        # change; newly constructed generation/render grids read the new choice.
        from .gpu_acceleration import choice
        self.gpu_backend = choice()

        # Cell centres, not edges: avoids singular rows exactly at the poles.
        lat_deg = 90.0 - (np.arange(height) + 0.5) * (180.0 / height)
        lon_deg = -180.0 + (np.arange(width) + 0.5) * (360.0 / width)

        self.lat_deg = lat_deg
        self.lon_deg = lon_deg
        self.lat = np.deg2rad(lat_deg)
        self.lon = np.deg2rad(lon_deg)
        # Metric: physical size of a cell
        self.dlat_km = np.pi * radius_km / height
        self._drawing = drawing
        if not drawing:
            for name in ("lat2d", "lon2d", "lat2d_deg", "lon2d_deg", "xyz",
                         "dlon_km", "cell_area_km2", "total_area_km2"):
                getattr(self, name)

    @cached_property
    def lat2d(self):
        return np.repeat(self.lat[:, None], self.w, axis=1)

    @cached_property
    def lon2d(self):
        return np.repeat(self.lon[None, :], self.h, axis=0)

    @cached_property
    def lat2d_deg(self):
        return np.rad2deg(self.lat2d)

    @cached_property
    def lon2d_deg(self):
        return np.rad2deg(self.lon2d)

    @cached_property
    def xyz(self):
        """Unit vectors, shape (h, w, 3)."""
        cl = np.cos(self.lat2d)
        return np.stack(
            [cl * np.cos(self.lon2d), cl * np.sin(self.lon2d), np.sin(self.lat2d)],
            axis=-1,
        )

    @cached_property
    def dlon_km(self):
        lat2d = self.__dict__.get("lat2d")
        if lat2d is None:
            # A drawing grid that has not read its latitudes keeps none, and
            # the one made here is worked into the cell widths in place.
            dlon_km = np.cos(np.repeat(self.lat[:, None], self.w, axis=1))
            dlon_km *= 2.0 * np.pi * self.radius_km / self.w
        else:
            dlon_km = 2.0 * np.pi * self.radius_km / self.w * np.cos(lat2d)
        np.maximum(dlon_km, 1e-6, out=dlon_km)
        if not self._drawing:
            return dlon_km
        # Kept as a column only when every row is one value exactly, so
        # what is read is what the whole plane held.
        column = dlon_km[:, :1].copy()
        if not (dlon_km == column).all():
            return dlon_km
        return np.broadcast_to(column, dlon_km.shape)

    @cached_property
    def cell_area_km2(self):
        dlon_km = self.dlon_km
        if dlon_km.ndim == 2 and dlon_km.strides[1] == 0:
            return np.broadcast_to(self.dlat_km * dlon_km[:, :1], dlon_km.shape)
        return self.dlat_km * dlon_km

    @cached_property
    def total_area_km2(self):
        # Summed whole, in the order a plane in memory is summed.
        return float(np.ascontiguousarray(self.cell_area_km2).sum())

    # -- neighbourhood helpers -------------------------------------------

    def roll_x(self, a, n):
        """Shift east/west; longitude wraps."""
        return np.roll(a, n, axis=1)

    def roll_y(self, a, n):
        """Shift north/south; poles reflect (and flip hemisphere-wise in x)."""
        out = np.roll(a, n, axis=0)
        half = self.w // 2
        if n > 0:  # rows came from the north edge
            out[:n] = np.roll(np.flip(a[:n], axis=0), half, axis=1)
        elif n < 0:
            out[n:] = np.roll(np.flip(a[n:], axis=0), half, axis=1)
        return out

    def roll_x_into(self, a, n, out):
        """``roll_x`` written into ``out`` instead of a fresh array."""
        w = a.shape[1]
        n = int(n) % w if w else 0
        if n == 0:
            np.copyto(out, a)
        else:
            out[:, n:] = a[:, :w - n]
            out[:, :n] = a[:, w - n:]
        return out

    def roll_y_into(self, a, n, out):
        """``roll_y`` written into ``out``; the same pole reflection."""
        h = a.shape[0]
        n = int(n)
        shift = n % h if h else 0
        if shift == 0:
            np.copyto(out, a)
        else:
            out[shift:] = a[:h - shift]
            out[:shift] = a[h - shift:]
        half = self.w // 2
        if n > 0:
            out[:n] = np.roll(np.flip(a[:n], axis=0), half, axis=1)
        elif n < 0:
            out[n:] = np.roll(np.flip(a[n:], axis=0), half, axis=1)
        return out

    def neighbors8(self, a):
        """Stack of the 8 neighbours in fixed order (N,NE,E,SE,S,SW,W,NW)."""
        n = self.roll_y(a, 1)
        s = self.roll_y(a, -1)
        return np.stack(
            [
                n,
                self.roll_x(n, -1),
                self.roll_x(a, -1),
                self.roll_x(s, -1),
                s,
                self.roll_x(s, 1),
                self.roll_x(a, 1),
                self.roll_x(n, 1),
            ]
        )

    def gradient(self, field):
        """Spatial gradient in units-per-km. Returns (d/deast, d/dnorth)."""
        de = (self.roll_x(field, -1) - self.roll_x(field, 1)) / (2.0 * self.dlon_km)
        dn = (self.roll_y(field, 1) - self.roll_y(field, -1)) / (2.0 * self.dlat_km)
        return de, dn

    def divergence(self, ue, un):
        """Divergence of a vector field on the sphere, per km."""
        cl = np.cos(self.lat2d)
        due = (self.roll_x(ue, -1) - self.roll_x(ue, 1)) / (2.0 * self.dlon_km)
        vn = un * cl
        dvn = (self.roll_y(vn, 1) - self.roll_y(vn, -1)) / (2.0 * self.dlat_km)
        return due + dvn / np.maximum(cl, 1e-3)

    @cached_property
    def zonal_stretch(self):
        """Per row, (cell height / cell width)**2: how many times further, in
        cells squared, a stencil must reach east-west to cover the ground it
        covers north-south. 1 at the equator, 1/cos(latitude)**2 elsewhere."""
        width = np.asarray(self.dlon_km, dtype=float).mean(axis=1)
        return (self.dlat_km / np.maximum(width, 1e-6)) ** 2

    def isotropic(self, out, variance):
        """``out`` (a fresh plane of this grid), spread east-west in place by
        what a stencil of ``variance`` cells squared per axis leaves short in
        km (GR3, docs/design/geodesic-grid.md).

        A stencil that treats neighbours alike by index reaches cos(latitude)
        as far east-west as north-south on the ground, so every smooth left
        polar fields streaked along the rows. Each row is given the rest of
        the reach as a periodic heat kernel along it (:func:`zonal_spread`):
        positive, mean-preserving, capped at the whole row near the poles.
        """
        if variance > 0 and getattr(out, "shape", None) == (self.h, self.w):
            extra = variance * np.maximum(self.zonal_stretch - 1.0, 0.0)
            zonal_spread(out, extra, out=out)
        return out

    def smooth(self, field, passes=1, weight=0.5, isotropic=True):
        """``passes`` of the nine-point stencil, then (``isotropic``) each
        row spread east-west to the reach in km they have north-south.

        ``isotropic=False`` keeps the stencil's own reach, a cell per pass:
        for a masked mean that must not carry a value across a one-cell wall
        (the row spread reaches past it)."""
        from .gpu_acceleration import smooth
        accelerated = smooth(self, field, passes, weight, isotropic)
        return (accelerated if accelerated is not None
                else self._smooth_cpu(field, passes, weight, isotropic))

    def _smooth_cpu(self, field, passes=1, weight=0.5, isotropic=True):
        """``smooth`` on the processor: the stencil's passes
        (:meth:`_stencil_cpu`), then each row spread east-west to the same
        reach in km as the passes reach north-south (:meth:`isotropic`).
        Each pass spreads ``SMOOTH_PASS_VARIANCE * weight`` cells squared
        along each axis."""
        out = self._stencil_cpu(field, passes, weight)
        if passes > 0 and isotropic:
            self.isotropic(out, SMOOTH_PASS_VARIANCE * float(weight) * int(passes))
        return out

    def _stencil_cpu(self, field, passes=1, weight=0.5):
        """Cheap diffusive smoothing that respects sphere topology.

        Written into five scratch planes rather than the two dozen temporaries
        the plain expression made per pass.  The arithmetic is performed in
        exactly the same order, so the result is bit for bit what the
        expression form produced:

            avg = (n + e + s + w) * 0.175 + (ne + se + sw + nw) * 0.075
            out = out * (1 - weight) + avg * weight

        On Windows every temporary of a full grid is a fresh page-faulted
        allocation, and this routine runs thousands of times per climate.
        """
        out = field.astype(np.float64, copy=True)
        if passes <= 0:
            return out
        from . import grid_kernel
        # The compiled passes (world/grid_kernel.py) are these, cell by cell.
        if out.shape == (self.h, self.w) and grid_kernel.smooth(out, self.w, passes, weight):
            return out
        north = np.empty_like(out)
        south = np.empty_like(out)
        card = np.empty_like(out)
        diag = np.empty_like(out)
        tmp = np.empty_like(out)
        keep = 1.0 - weight
        for _ in range(passes):
            self.roll_y_into(out, 1, north)
            self.roll_y_into(out, -1, south)
            # weight cardinal neighbours more than diagonals
            self.roll_x_into(out, -1, tmp)
            np.add(north, tmp, out=card)
            np.add(card, south, out=card)
            self.roll_x_into(out, 1, tmp)
            np.add(card, tmp, out=card)
            np.multiply(card, 0.175, out=card)
            self.roll_x_into(north, -1, diag)
            self.roll_x_into(south, -1, tmp)
            np.add(diag, tmp, out=diag)
            self.roll_x_into(south, 1, tmp)
            np.add(diag, tmp, out=diag)
            self.roll_x_into(north, 1, tmp)
            np.add(diag, tmp, out=diag)
            np.multiply(diag, 0.075, out=diag)
            np.add(card, diag, out=card)
            np.multiply(out, keep, out=tmp)
            np.multiply(card, weight, out=card)
            np.add(tmp, card, out=out)
        return out

    def smooth_km(self, field, length_km, isotropic=True):
        """
        Smooth to a physical length scale rather than a cell count.

        ``isotropic=False`` keeps the cascade's own reach, without the row
        spread (GR3): for a sculpt brush, whose change must stay near its
        footprint and match the browser's engine (web/sculpt-engine.js).

        `smooth(passes=N)` blurs over sqrt(N) *cells*, so doubling the grid
        resolution halves the physical smoothing length and small-scale ripple
        survives that did not before. Anything differentiated downstream -- and
        wind divergence is a second derivative -- then amplifies that ripple
        into visible artefacts at high resolution only. This cascade of halving
        offsets reaches a given distance in O(log n) passes and behaves the same
        at any resolution.
        """
        cell_km = np.pi * self.radius_km / self.h
        o = max(1, int(round(length_km / cell_km)))
        from . import grid_kernel
        batched = (grid_kernel.cascade(field, o)
                   if type(self) is Grid and np.shape(field) == (self.h, self.w) else None)
        out = field if batched is None else batched
        variance = 0.0
        while o >= 1:
            if batched is None:
                out = (
                    out
                    + self.roll_x(out, o) + self.roll_x(out, -o)
                    + self.roll_y(out, o) + self.roll_y(out, -o)
                ) / 5.0
            # Each stage spreads 2 o**2 / 5 cells squared along each axis.
            variance += 2.0 * o * o / 5.0
            o //= 2
        # East-west as far in km as north-south (GR3).
        return self.isotropic(out, variance) if isotropic else out

    def great_circle_km(self, xyz_a, xyz_b):
        dot = np.clip(np.sum(xyz_a * xyz_b, axis=-1), -1.0, 1.0)
        return np.arccos(dot) * self.radius_km


def ground_offsets_km(grid, lat: float, lon: float):
    """Every cell's (east, north) offset in km on the ground from a point.

    ``lat``/``lon`` in radians. The offsets are an azimuthal equidistant map
    centred on the point: each cell sits at its true great-circle distance,
    in its true compass direction. A shape laid out in these offsets keeps
    its size and outline wherever it is put, the pole included.

    Longitude differences scaled by the cosine of latitude are the same thing
    only near the point and away from the poles. Further out they bend a
    shape along its parallel: a long basin at 75 degrees came out as an arc
    overlapping barely half of the ellipse it was meant to be, and one that
    reached the pole lost the cells beyond it.
    """
    sin_lat, cos_lat = np.sin(lat), np.cos(lat)
    sin_lon, cos_lon = np.sin(lon), np.cos(lon)
    xyz = grid.xyz
    x = xyz[..., 0]
    y = xyz[..., 1]
    z = xyz[..., 2]
    east = y * cos_lon - x * sin_lon
    north = z * cos_lat - (x * cos_lon + y * sin_lon) * sin_lat
    toward = (x * cos_lon + y * sin_lon) * cos_lat + z * sin_lat
    across = np.hypot(east, north)
    # Ground distance over the length of the in-plane component; the
    # antipode, which has no direction, is put due east at its distance.
    distance = np.arctan2(across, toward) * float(grid.radius_km)
    flat = across <= 0.0
    if flat.any():
        across = np.where(flat, 1.0, across)
        east = np.where(flat, 1.0, east)
        north = np.where(flat, 0.0, north)
    scale = distance / across
    return east * scale, north * scale


# ---------------------------------------------------------------------------
# Coherent 3D noise (gradient / Perlin style), fully vectorised.
# Sampling it on the sphere's unit vectors gives seamless noise with no polar
# pinching and no wrap seam.
# ---------------------------------------------------------------------------

_GRAD3 = np.array(
    [
        [1, 1, 0], [-1, 1, 0], [1, -1, 0], [-1, -1, 0],
        [1, 0, 1], [-1, 0, 1], [1, 0, -1], [-1, 0, -1],
        [0, 1, 1], [0, -1, 1], [0, 1, -1], [0, -1, -1],
    ],
    dtype=np.float64,
)
#: Each component of the gradients on its own, contiguous: gathered from a
#: plain list of twelve rather than a column of the table.
_GRAD3_X, _GRAD3_Y, _GRAD3_Z = (np.ascontiguousarray(_GRAD3[:, k]) for k in range(3))


#: Points in each piece of a large noise sample (``Noise3D.sample``), and
#: how many pieces are solved at once: a Full grid's sample takes a third of
#: the time on four.
NOISE_CHUNK = 131072
NOISE_WORKERS = 4
_NOISE_POOL: list = []
_NOISE_POOL_LOCK = threading.Lock()


def _noise_in_pieces(x, y, z) -> bool:
    """Whether a sample is large enough to solve in pieces, and the run lets
    it (a Low memory build solves one thing at a time)."""
    if not all(isinstance(part, np.ndarray) for part in (x, y, z)):
        return False
    if x.shape != y.shape or x.shape != z.shape or x.size < 2 * NOISE_CHUNK:
        return False
    from .generation_performance import current_limit
    return current_limit() > 1


def _noise_pool():
    """The threads large noise samples are solved on, one set per process."""
    with _NOISE_POOL_LOCK:
        if not _NOISE_POOL:
            from .generation_performance import SidePool
            _NOISE_POOL.append(SidePool(max_workers=NOISE_WORKERS,
                                                  thread_name_prefix="noise"))
        return _NOISE_POOL[0]


class Noise3D:
    def __init__(self, seed: int):
        rng = np.random.default_rng(seed)
        p = rng.permutation(512).astype(np.int32) % 256
        self.perm = np.concatenate([p, p]).astype(np.int32)

    def _hash(self, xi, yi, zi):
        p = self.perm
        return p[(p[(p[xi & 255] + (yi & 255)) & 511] + (zi & 255)) & 511] % 12

    def sample(self, x, y, z):
        """The noise at each point (x, y, z), a whole planet's grid in pieces.

        Every point's value is worked out alone, by the same operations in
        the same order, so a large grid is cut into ``NOISE_CHUNK`` pieces
        solved side by side: NumPy lets go of the interpreter in each of
        them, and the pieces are written back in place.
        """
        from . import grid_kernel
        # The compiled noise (world/grid_kernel.py) is _sample point by point.
        compiled = grid_kernel.sample(self.perm, x, y, z)
        if compiled is not None:
            return compiled
        if not _noise_in_pieces(x, y, z):
            return self._sample(x, y, z)
        shape = np.shape(x)
        x, y, z = (np.asarray(part).reshape(-1) for part in (x, y, z))
        starts = range(0, x.size, NOISE_CHUNK)
        pieces = _noise_pool().map(
            lambda start: self._sample(x[start:start + NOISE_CHUNK],
                                       y[start:start + NOISE_CHUNK],
                                       z[start:start + NOISE_CHUNK]), starts)
        return np.concatenate(list(pieces)).reshape(shape)

    def _sample(self, x, y, z):
        xi = np.floor(x).astype(np.int32)
        yi = np.floor(y).astype(np.int32)
        zi = np.floor(z).astype(np.int32)
        xf, yf, zf = x - xi, y - yi, z - zi

        def fade(t):
            return t * t * t * (t * (t * 6 - 15) + 10)

        u, v, w = fade(xf), fade(yf), fade(zf)

        # The eight corner hashes share their first two lookups: two x
        # lookups, four (x, y) lookups, then one per corner. Exactly the
        # integers ``_hash`` would produce, without recomputing the shared
        # prefixes eight times over a whole-planet array.
        p = self.perm
        px = (p[xi & 255], p[(xi + 1) & 255])
        ya, yb = yi & 255, (yi + 1) & 255
        pxy = {(0, 0): p[(px[0] + ya) & 511], (1, 0): p[(px[1] + ya) & 511],
               (0, 1): p[(px[0] + yb) & 511], (1, 1): p[(px[1] + yb) & 511]}
        za, zb = zi & 255, (zi + 1) & 255
        xf1, yf1, zf1 = xf - 1, yf - 1, zf - 1

        # The last lookup of each corner's hash with its ``% 12`` taken on
        # the table: the same integers, one whole-array pass a corner fewer.
        gradient_of = p % 12

        def grad(dx, dy, dz):
            index = gradient_of[(pxy[(dx, dy)] + (zb if dz else za)) & 511]
            # Gather each component directly into a contiguous plane. A
            # whole (..., 3) gradient gather made every multiply stride over
            # three channels and retained all three while building its sum.
            # Components and arithmetic order are exactly the same.
            return (_GRAD3_X[index] * (xf1 if dx else xf)
                    + _GRAD3_Y[index] * (yf1 if dy else yf)
                    + _GRAD3_Z[index] * (zf1 if dz else zf))

        n000, n100 = grad(0, 0, 0), grad(1, 0, 0)
        n010, n110 = grad(0, 1, 0), grad(1, 1, 0)
        n001, n101 = grad(0, 0, 1), grad(1, 0, 1)
        n011, n111 = grad(0, 1, 1), grad(1, 1, 1)

        x00 = n000 + u * (n100 - n000)
        x10 = n010 + u * (n110 - n010)
        x01 = n001 + u * (n101 - n001)
        x11 = n011 + u * (n111 - n011)
        y0 = x00 + v * (x10 - x00)
        y1 = x01 + v * (x11 - x01)
        return (y0 + w * (y1 - y0)) * 1.4  # roughly normalise to [-1, 1]

    def _octaves(self, xyz, octaves, freq, lacunarity, gain, offset, spacing, ridged):
        """The compiled octave sum of fbm or ridged and its norm, or None.

        The octave constants are the loops' own: the same Python arithmetic
        in the same order, handed to world/grid_kernel.py.
        """
        from . import grid_kernel
        if not grid_kernel.available() or int(octaves) != octaves or octaves < 1:
            return None
        frequency, shift, amplitude = [], [], []
        amp, f, norm = 1.0, freq, 0.0
        for o in range(int(octaves)):
            frequency.append(f)
            shift.append(offset + o * spacing)
            amplitude.append(amp)
            norm += amp
            amp *= gain
            f *= lacunarity
        if not all(isinstance(value, (int, float)) for value in (*frequency, *shift, *amplitude)):
            return None
        total = grid_kernel.octave_sum(self.perm, xyz, frequency, shift, amplitude,
                                        ridged=ridged)
        return None if total is None else (total, norm)

    def fbm(self, xyz, octaves=6, freq=2.0, lacunarity=2.0, gain=0.5, offset=0.0):
        """Fractal Brownian motion sampled on unit vectors."""
        compiled = self._octaves(xyz, octaves, freq, lacunarity, gain, offset, 17.31, False)
        if compiled is not None:
            total, norm = compiled
            return total / max(norm, 1e-9)
        total = np.zeros(xyz.shape[:-1])
        amp, f, norm = 1.0, freq, 0.0
        for o in range(octaves):
            p = xyz * f + (offset + o * 17.31)
            total += amp * self.sample(p[..., 0], p[..., 1], p[..., 2])
            norm += amp
            amp *= gain
            f *= lacunarity
        return total / max(norm, 1e-9)

    def ridged(self, xyz, octaves=6, freq=2.0, lacunarity=2.0, gain=0.5, offset=0.0):
        """Ridged multifractal: sharp crests, good for mountain fabric."""
        compiled = self._octaves(xyz, octaves, freq, lacunarity, gain, offset, 23.77, True)
        if compiled is not None:
            total, norm = compiled
            return total / max(norm, 1e-9) * 2.0 - 1.0
        total = np.zeros(xyz.shape[:-1])
        amp, f, norm = 1.0, freq, 0.0
        for o in range(octaves):
            p = xyz * f + (offset + o * 23.77)
            n = 1.0 - np.abs(self.sample(p[..., 0], p[..., 1], p[..., 2]))
            total += amp * (n * n)
            norm += amp
            amp *= gain
            f *= lacunarity
        return total / max(norm, 1e-9) * 2.0 - 1.0


# ---------------------------------------------------------------------------
# Exact nearest-seed distance transform on the sphere (no scipy needed).
# ---------------------------------------------------------------------------

def jump_flood_distance(grid: Grid, mask: np.ndarray, labels: np.ndarray | None = None):
    """
    Great-circle distance (km) from every cell to the nearest True cell in
    `mask`, plus that nearest cell's flat index (or its label, if `labels`).

    Exact, in two separable passes. The name is historical: this used to be a
    jump flood, which missed the true nearest seed on a few cells near the
    lines where two seeds are equally far.

    For a cell at latitude p and a seed row at latitude q, the dot product of
    their unit vectors is ``sin p sin q + cos p cos q cos(dlon)``. Both
    cosines are positive, so within one seed row the nearest seed is simply
    the nearest seed column, longitude wrapping (pass 1, along rows). Across
    rows each row then offers ``a cos p + b sin p`` with ``a = cos q cos(dlon)``
    and ``b = sin q``; two of these cross at most once between the poles, so
    the best row for every latitude is an upper envelope found in one sweep
    per column, as in Felzenszwalb and Huttenlocher's Euclidean transform
    (pass 2, along columns). An exact tie goes to the western seed within a
    row and to the northern of two rows.

    On a flat world's plane (world/planar_grid.py) the distance is the
    plane's own, straight and the nearest way round a torus
    (``PlanarGrid.distance_to``): no latitude shrinks a step, and the east
    and west edges meet only where the sheet wraps.
    """
    if getattr(grid, "plane", False):
        return grid.distance_to(mask, labels)
    h, w = grid.h, grid.w
    mask = np.asarray(mask, dtype=bool)
    seed = np.full((h, w), -1, dtype=np.int64)
    if not mask.any():
        return np.full((h, w), grid.radius_km * np.pi), seed

    # Pass 1: the nearest seed column in every row that holds a seed, south
    # row first so the envelope below meets latitudes in increasing order.
    rows = np.flatnonzero(mask.any(axis=1))[::-1]
    held = mask[rows]
    cols = np.arange(w)
    # A crop's columns (world/local_crop.py ``crop_grid``) are the world's,
    # not a whole circle of their own: its two edges do not meet.
    lon_step = getattr(grid, "lon_step", None)
    # The integer sweeps, and below the seeds and their dot products, are
    # compiled too (world/ground_kernel.py); the cosines stay NumPy's.
    from . import ground_kernel
    columns = ground_kernel.nearest_columns(held) if lon_step is None else None
    if columns is not None:
        near_col, gap = columns
    elif lon_step is not None:
        west = np.maximum.accumulate(np.where(held, cols, -2 * w), axis=1)
        east = np.minimum.accumulate(np.where(held, cols, 3 * w)[:, ::-1], axis=1)[:, ::-1]
        near_col = np.where(east - cols < cols - west, east, west)
        gap = np.abs(near_col - cols)
    else:
        west = np.maximum.accumulate(np.where(held, cols, -1), axis=1)
        west = np.where(west < 0, west[:, -1:] - w, west)
        east = np.minimum.accumulate(np.where(held, cols, 2 * w)[:, ::-1], axis=1)[:, ::-1]
        east = np.where(east >= 2 * w, east[:, :1] + w, east)
        take_east = east - cols < cols - west
        near_col = np.where(take_east, east, west) % w
        gap = np.where(take_east, east - cols, cols - west)

    lat = np.asarray(grid.lat, dtype=np.float64)
    a = np.cos(lat[rows])[:, None] * np.cos(gap * (2.0 * np.pi / w if lon_step is None else lon_step))
    b = np.sin(lat[rows])

    # Pass 2: per column, the upper envelope of a cos p + b sin p over rows,
    # kept as a stack per column: row_at[c, i] is its i-th row (an index into
    # `rows`) and start[c, i] the tan(latitude) from which that row wins.
    n = len(rows)
    a = np.ascontiguousarray(a.T).reshape(-1)
    tan_up = np.tan(lat[::-1])
    # The same sweep and reading, compiled (world/grid_kernel.py).
    from . import grid_kernel
    best = grid_kernel.distance_envelope(a, np.ascontiguousarray(b, dtype=np.float64),
                                         np.ascontiguousarray(tan_up), n, w)
    if best is None:
        best = _envelope_rows(a, b, tan_up, n, w, h, cols)
    found = ground_kernel.seed_dot(best, rows, near_col, grid.xyz)
    if found is not None:
        seed, final = found
    else:
        best = best.T[::-1]
        seed = rows[best] * w + near_col[best, cols]
        xyz_flat = np.ascontiguousarray(grid.xyz.reshape(-1, 3))
        final = np.einsum("ijk,ijk->ij", grid.xyz, xyz_flat[seed])
    dist = np.arccos(np.clip(final, -1.0, 1.0)) * grid.radius_km

    if labels is None:
        return dist, seed
    lab_flat = labels.reshape(-1)
    return dist, np.where(seed >= 0, lab_flat[seed], -1)


def _envelope_rows(a, b, tan_up, n, w, h, cols):
    """:func:`jump_flood_distance`'s second pass in NumPy: the winning row
    (an index into its seed rows) of every column at every latitude, south
    to north, as a (w, h) array."""
    row_at = np.zeros((w, n), dtype=np.int64)
    start = np.empty((w, n))
    start[:, 0] = -np.inf
    row_flat, start_flat = row_at.reshape(-1), start.reshape(-1)
    base = cols * n
    top = np.zeros(w, dtype=np.int64)
    for q in range(1, n):
        # Where row q overtakes row k: tan p = (a_k - a_q) / (b_q - b_k).
        aq = a[base + q]
        k = row_flat[base + top]
        cross = (a[base + k] - aq) / (b[q] - b[k])
        beaten = np.flatnonzero(cross <= start_flat[base + top])
        while beaten.size:
            top[beaten] -= 1
            at = base[beaten] + top[beaten]
            k = row_flat[at]
            cross[beaten] = (a[base[beaten] + k] - aq[beaten]) / (b[q] - b[k])
            beaten = beaten[cross[beaten] <= start_flat[at]]
        top += 1
        row_flat[base + top] = q
        start_flat[base + top] = cross

    # Read every latitude off its column's envelope, south to north.
    best = np.empty((w, h), dtype=np.int64)
    for c in range(w):
        best[c] = row_at[c, np.searchsorted(start[c, 1:top[c] + 1], tan_up, side='right')]
    return best


def best_seam_shift(grid, land, window_km=1500.0):
    """
    Find the column shift that puts the map's left/right edge in open ocean.

    An equirectangular sheet has to be cut somewhere, and wherever the cut falls
    that continent appears in two pieces, half on each side. Nothing about the
    planet decides where the cut goes -- the prime meridian is arbitrary -- so
    choose it: slide the seam into the widest stretch of ocean.

    Returns the shift to pass to np.roll(..., axis=1).
    """
    area = grid.cell_area_km2
    col_land = (land * area).sum(axis=0)

    cell_km = 2.0 * np.pi * grid.radius_km / grid.w
    w = int(np.clip(round(window_km / max(cell_km, 1e-6)), 1, grid.w // 3))

    # Circular moving sum: how much land a seam of this width would cut through
    # at each possible position.
    ext = np.concatenate([col_land, col_land[:w]])
    sums = np.convolve(ext, np.ones(w), mode="valid")[: grid.w]
    start = int(np.argmin(sums))
    seam = (start + w // 2) % grid.w
    return int(-seam % grid.w)


def recenter_fields(obj, shift, h, w):
    """
    Roll every (h, w) field on an object along longitude.

    Longitude is a free choice here: insolation, Coriolis and plate rotation all
    depend on latitude, so shifting the world east or west changes nothing
    physical. Doing it before climate runs keeps every derived field and every
    reported coordinate in one consistent frame.
    """
    if shift % w == 0:
        return
    for name, val in list(vars(obj).items()):
        if isinstance(val, np.ndarray) and val.ndim >= 2 and val.shape[:2] == (h, w):
            setattr(obj, name, np.roll(val, shift, axis=1))
    # Raster fields are only half of a model's coordinate state. Tectonic
    # provenance also retains Euler poles, ridge anchors, hotspot tracks, and
    # basin longitudes; let the owning object rotate that metadata into the
    # same newly chosen prime meridian.
    recenter_metadata = getattr(obj, "recenter_longitude_metadata", None)
    if callable(recenter_metadata):
        recenter_metadata(shift, w)


def normalize(a, lo=0.0, hi=1.0):
    amin, amax = float(np.min(a)), float(np.max(a))
    if amax - amin < 1e-12:
        return np.full_like(a, (lo + hi) * 0.5)
    return (a - amin) / (amax - amin) * (hi - lo) + lo


def smoothstep(edge0, edge1, x):
    """
    Smooth 0->1 ramp between the two edges.

    edge1 may be *below* edge0, which gives a descending ramp -- that form is
    used all over this codebase ("1 when cold", "1 when close to the coast").
    Guarding the denominator with max(..., eps) silently destroys that case:
    the divisor collapses to eps and the ramp degenerates into a hard step in
    the wrong direction.
    """
    denom = edge1 - edge0
    if abs(denom) < 1e-12:
        return np.where(np.asarray(x) >= edge1, 1.0, 0.0)
    from . import grid_kernel
    ramp = grid_kernel.smoothstep(edge0, denom, x)
    if ramp is not None:
        return ramp
    t = np.clip((x - edge0) / denom, 0.0, 1.0)
    return t * t * (3.0 - 2.0 * t)
