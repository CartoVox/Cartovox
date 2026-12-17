"""The Shaded atlas look: a Swiss-school relief sheet.

What it draws, and where each part is worked out:

* **One warm sun, cool shadow.** A sun in the north-west, low enough to
  model a slope, with a weaker fill from round the north-east so a ridge
  running toward the sun still reads. Lit slopes take a warm golden light;
  slopes turned away are mixed toward a cool indigo rather than darkened to
  grey, as Imhof and the Swiss school drew them.
* **Valley shade.** Ground lower than its neighbourhood (a valley, a
  concave foot of slope) is mixed toward the same indigo, so the drainage
  reads before any river is drawn.
* **Rock.** Steep inland ground and the land standing over the sea along a
  high coast (a sea cliff) are drawn as bare rock, lit by the same sun.
* **Benches.** The height colours are stepped softly: each colour holds
  round its own height and changes in between, so the land reads as a stair
  of benches without hard tint edges (:func:`soft_benches`).
* **Coast.** A one-pixel ink along the shore and a short pale-aqua halo in
  the sea beside it, weaker under a sea cliff, where the water is deep.
* **Deep ocean.** The ocean floor below 1,500 m is lit from a smoothed floor,
  so it reads as broad folds, not as speckle.

On continent and region maps the shading also reads a carved surface: the
saved heights with a short stream-power erosion run over the uplands
(:func:`carve`) and angular ridge facets laid over them at close zoom
(:func:`facets`). Summits are pinned (never carved), and ground whose
neighbourhood rises less than :data:`FLAT_RELIEF_M` is left exactly as
saved. Every part of the carving reads only cells within
:data:`CARVE_REACH` of a point, so a window read with that much margin
gives the same carving as the whole map: tiles meet without seams.

Close up, the surface between cell centres is the exact cubic B-spline
through the cells (:func:`bspline_coefficients`): its slope and its
curvature are continuous, so the lattice of the cells never shows in the
light. Drawing only: no saved field changes.
"""
from __future__ import annotations

import math
from typing import Dict, Mapping, Optional, Sequence, Tuple

import numpy as np

LOOK = "shaded_atlas"

# --- light -----------------------------------------------------------------
SUN_AZIMUTH_DEG = 315.0
SUN_ALTITUDE_DEG = 35.0
FILL_AZIMUTH_DEG = 40.0
FILL_ALTITUDE_DEG = 55.0
SUN_SHARE = 0.8
#: The heights' exaggeration on a continent's cells and at a tile's pixels.
EXAGGERATION = 6.0
WARM_LIGHT = np.array([24.0, 17.0, 3.0], dtype=np.float32)
INDIGO = np.array([30.0, 40.0, 78.0], dtype=np.float32)
#: How far a slope turned from the sun is mixed toward the indigo at most,
#: and a valley floor.
SHADOW_MIX = 0.46
VALLEY_MIX = 0.32
ROCK = np.array([104.0, 96.0, 90.0], dtype=np.float32)
SEA_CLIFF_ROCK = np.array([78.0, 72.0, 72.0], dtype=np.float32)
RIM_INK = np.array([22.0, 56.0, 74.0], dtype=np.float32)
RIM_MIX = 0.55
HALO_PEAK = 0.75
TRENCH_INK = np.array([18.0, 44.0, 78.0], dtype=np.float32)
#: How strongly the height colours hold round each ramp height (0 smooth,
#: 1 a flat bench at each height).
BENCHES = 0.7

# --- carving -----------------------------------------------------------------
#: Ground whose 7 x 7 neighbourhood rises less than this is left as saved.
FLAT_RELIEF_M = 90.0
#: ... and is carved fully from this neighbourhood relief.
FULL_RELIEF_M = 520.0
#: Stream-power passes; each lets water travel one cell further.
CARVE_PASSES = 12
CARVE_RATE = 0.03
CARVE_STEP_M = 28.0
#: Cells round a point the carving reads (see module note); a window read
#: with this margin is carved as the whole map is.
CARVE_REACH = 3 * CARVE_PASSES + 12
#: A summit: highest in its 9 x 9 cells, above this, rising this far over
#: the neighbourhood.
SUMMIT_M = 650.0
SUMMIT_RELIEF_M = 160.0
#: Ridge facets: their spacing in cells (coarse on high ground, fine on low)
#: and the least size on screen a facet is drawn at.
FACET_COARSE = 3.2
FACET_FINE = 1.15
FACET_LEAST_PX = 10.0
SEED = 0x5A7A5

#: What :func:`aux` packs, channel by channel.
AUX = ("amp", "pin", "elev", "curv", "rock", "cliff", "deep", "halo", "gpx", "light", "shore")
_LAND_HEIGHTS = (0.0, 150.0, 400.0, 900.0, 1600.0, 2400.0, 3200.0, 4200.0, 5200.0, 9000.0)


def _smooth(x, low, high):
    t = np.clip((np.asarray(x, dtype=np.float32) - np.float32(low))
                / np.float32(high - low), 0.0, 1.0)
    return t * t * (np.float32(3.0) - np.float32(2.0) * t)


def soft_benches(z, heights: Sequence[float] = _LAND_HEIGHTS, strength: float = BENCHES):
    """Land heights eased toward each ramp height, for colouring: within a
    step of the ramp, ``t - strength * sin(2 pi t) / (2 pi)``, so the colour
    holds round each height and changes between them. Smooth and in order;
    the sea and ground below the datum are returned as they are."""
    z = np.asarray(z, dtype=np.float32)
    h = np.asarray(heights, dtype=np.float32)
    i = np.clip(np.searchsorted(h, z, side="right") - 1, 0, len(h) - 2)
    low, span = h[i], h[i + 1] - h[i]
    t = np.clip((z - low) / span, 0.0, 1.0)
    eased = low + span * (t - np.float32(strength) * np.sin(np.float32(2 * math.pi) * t)
                          / np.float32(2 * math.pi))
    return np.where((z > 0) & (z < h[-1]), eased, z).astype(np.float32)


def _lambert(east, south, azimuth_deg, altitude_deg):
    """Light on ground sloping ``east`` and ``south`` (metres a metre)."""
    az, alt = math.radians(azimuth_deg), math.radians(altitude_deg)
    lx, ly, lz = math.cos(alt) * math.sin(az), math.cos(alt) * math.cos(az), math.sin(alt)
    # The normal of z(east, north) is (-dz/de, -dz/dn, 1); dz/dn = -south.
    return (-east * lx + south * ly + lz) / np.sqrt(east * east + south * south + 1.0)


def light(east, south, exaggeration: float = EXAGGERATION) -> np.ndarray:
    """The sun and the fill on the slopes, less what flat ground takes:
    positive toward the sun, negative turned away, 0 on the flat."""
    e = np.asarray(east, dtype=np.float32) * np.float32(exaggeration)
    s = np.asarray(south, dtype=np.float32) * np.float32(exaggeration)
    lit = (SUN_SHARE * _lambert(e, s, SUN_AZIMUTH_DEG, SUN_ALTITUDE_DEG)
           + (1 - SUN_SHARE) * _lambert(e, s, FILL_AZIMUTH_DEG, FILL_ALTITUDE_DEG))
    flat = (SUN_SHARE * math.sin(math.radians(SUN_ALTITUDE_DEG))
            + (1 - SUN_SHARE) * math.sin(math.radians(FILL_ALTITUDE_DEG)))
    return (lit - np.float32(flat)).astype(np.float32)


# --- the exact cubic B-spline ----------------------------------------------------

_POLE = math.sqrt(3.0) - 2.0
#: Samples the prefilter's start reads; the pole to this power is under 1e-23.
_HORIZON = 40


def _prefilter_line(s: np.ndarray) -> np.ndarray:
    """Cubic B-spline coefficients along axis 0, mirrored at both ends
    (Unser's recursive filter): ``(c[i-1] + 4 c[i] + c[i+1]) / 6 == s[i]``."""
    n = s.shape[0]
    if n < 2:
        return s.copy()
    z = _POLE
    c = s * 6.0
    k = min(n, _HORIZON)
    causal = np.empty_like(c)
    causal[0] = np.tensordot(z ** np.arange(k), c[:k], axes=(0, 0))
    for i in range(1, n):
        causal[i] = c[i] + z * causal[i - 1]
    out = np.empty_like(c)
    out[n - 1] = (z / (z * z - 1.0)) * (causal[n - 1] + z * causal[n - 2])
    for i in range(n - 2, -1, -1):
        out[i] = z * (out[i + 1] - causal[i])
    return out


_BLOCK = 1024


def bspline_coefficients(values, *, wrap_columns: bool = False, dtype=np.float64) -> np.ndarray:
    """Coefficients whose cubic B-spline passes through ``values`` at every
    cell centre (the columns periodic when ``wrap_columns``), as ``dtype``.
    Worked a block of lines at a time, so a whole world's heights need no
    more than a block's working copies. Read them with :func:`bspline_taps`."""
    a = np.asarray(values)
    h, w = a.shape
    out = np.empty((h, w), dtype=dtype)
    for left in range(0, w, _BLOCK):
        block = np.asarray(a[:, left:left + _BLOCK], dtype=np.float64)
        out[:, left:left + _BLOCK] = _prefilter_line(block)
    pad = min(_HORIZON, w) if wrap_columns and w > 1 else 0
    index = np.arange(-pad, w + pad) % w
    for top in range(0, h, _BLOCK):
        lines = np.asarray(out[top:top + _BLOCK], dtype=np.float64).T
        if pad:
            lines = _prefilter_line(lines[index])[pad:pad + w]
        else:
            lines = _prefilter_line(lines)
        out[top:top + _BLOCK] = lines.T
    return out


def _mirror(index, n: int):
    """Indices past either end reflected about the end cell, as the
    coefficients were mirrored there."""
    if n == 1:
        return np.zeros_like(index)
    period = 2 * (n - 1)
    index = np.abs(index) % period
    return np.where(index >= n, period - index, index)


def bspline_taps(positions, n: int) -> list:
    """For points ``positions`` (1-D, clamped to the cells), each of the four
    coefficients round a point and its weight; past the ends mirrored."""
    p = np.clip(np.asarray(positions, dtype=np.float64), 0, n - 1)
    i = np.floor(p).astype(np.int64)
    t = p - i
    weights = ((1 - t) ** 3 / 6.0, (3 * t ** 3 - 6 * t ** 2 + 4) / 6.0,
               (-3 * t ** 3 + 3 * t ** 2 + 3 * t + 1) / 6.0, t ** 3 / 6.0)
    return [(_mirror(i + k - 1, n), weights[k]) for k in range(4)]


def bspline_grid(coefficients: np.ndarray, rows, cols) -> np.ndarray:
    """The surface at the grid ``rows`` x ``cols`` (1-D each)."""
    from .continent_views import _cubic_read
    h, w = coefficients.shape
    return _cubic_read(coefficients, bspline_taps(rows, h), bspline_taps(cols, w))


def bspline_read(coefficients: np.ndarray, rows: np.ndarray, cols: np.ndarray, *,
                 wrap_columns: bool = False) -> np.ndarray:
    """The B-spline surface of ``coefficients`` at points ``rows``, ``cols``
    (any matching shape, centres at whole numbers): rows clamped, columns
    wrapped when ``wrap_columns``, else clamped."""
    c = np.asarray(coefficients, dtype=np.float64)
    h, w = c.shape
    rows = np.clip(np.asarray(rows, dtype=np.float64), 0, h - 1)
    cols = np.asarray(cols, dtype=np.float64)
    if not wrap_columns:
        cols = np.clip(cols, 0, w - 1)
    i, j = np.floor(rows).astype(np.int64), np.floor(cols).astype(np.int64)
    ty, tx = rows - i, cols - j

    def weights(t):
        return ((1 - t) ** 3 / 6.0, (3 * t ** 3 - 6 * t ** 2 + 4) / 6.0,
                (-3 * t ** 3 + 3 * t ** 2 + 3 * t + 1) / 6.0, t ** 3 / 6.0)

    wy, wx = weights(ty), weights(tx)
    out = np.zeros(np.broadcast(rows, cols).shape)
    for a in range(4):
        r = _mirror(i + a - 1, h)
        line = 0.0
        for b in range(4):
            cc = (j + b - 1) % w if wrap_columns else _mirror(j + b - 1, w)
            line = line + c[r, cc] * wx[b]
        out += line * wy[a]
    return out


# --- neighbourhoods on a window, edges repeated -------------------------------------

def _shift(a: np.ndarray, dy: int, dx: int, fill=None) -> np.ndarray:
    """``a`` read ``dy``, ``dx`` cells on: the edge repeated, or ``fill``."""
    r = max(abs(dy), abs(dx))
    if r == 0:
        return a
    padded = (np.pad(a, r, mode="edge") if fill is None
              else np.pad(a, r, mode="constant", constant_values=fill))
    h, w = a.shape
    return padded[r + dy:r + dy + h, r + dx:r + dx + w]


def _square(a: np.ndarray, radius: int, reduce) -> np.ndarray:
    across = a
    for dx in range(1, radius + 1):
        across = reduce(reduce(across, _shift(a, 0, dx)), _shift(a, 0, -dx))
    out = across
    for dy in range(1, radius + 1):
        out = reduce(reduce(out, _shift(across, dy, 0)), _shift(across, -dy, 0))
    return out


def _soften(a: np.ndarray, passes: int) -> np.ndarray:
    """Binomial (1, 2, 1) smoothing, ``passes`` times each way."""
    out = np.asarray(a, dtype=np.float32)
    for _ in range(passes):
        out = (_shift(out, 0, -1) + 2 * out + _shift(out, 0, 1)) * np.float32(0.25)
        out = (_shift(out, -1, 0) + 2 * out + _shift(out, 1, 0)) * np.float32(0.25)
    return out


_PIN_PASSES = 4
#: A lone summit's value after the pin's smoothing: dividing by it puts the
#: summit itself back at 1.
_PIN_PEAK = float((math.comb(2 * _PIN_PASSES, _PIN_PASSES) / 4 ** _PIN_PASSES) ** 2)
_NEIGHBOURS = tuple((dy, dx, math.hypot(dy, dx)) for dy in (-1, 0, 1) for dx in (-1, 0, 1)
                    if dy or dx)


def carve(height: np.ndarray, cell_km: float) -> Dict[str, np.ndarray]:
    """The carved surface the light reads, and what the facets need, for a
    window of signed heights (land above 0): ``height`` (carved), ``amp``
    (the facets' height, metres), ``pin`` (1 on a summit) and ``elev`` (0 on
    the lowlands to 1 on high ground). Sea, and land under 15 m, are left as
    they are; carved land never falls below 15 m, so the coast stays put."""
    z = np.asarray(height, dtype=np.float32)
    upland = _smooth(z, 75.0, 260.0)
    relief = _square(z, 3, np.maximum) - _square(z, 3, np.minimum)
    steep = _smooth(relief, FLAT_RELIEF_M, FULL_RELIEF_M)
    elev = _smooth(z, 240.0, 2300.0)
    gate = (steep * (np.float32(0.25) + np.float32(0.75) * elev) * upland).astype(np.float32)
    summit = ((z >= _square(z, 4, np.maximum)) & (z > SUMMIT_M)
              & (relief > SUMMIT_RELIEF_M)).astype(np.float32)
    pin = np.clip(_soften(summit, _PIN_PASSES) / np.float32(_PIN_PEAK), 0.0, 1.0)
    free = gate * (np.float32(1.0) - pin)
    work = z.copy()
    step_m = float(cell_km) * 1000.0
    talus = np.float32(min(max(float(cell_km) * 48.0, 90.0), 320.0))
    first_slope = None
    water = np.ones_like(z)
    if np.any(free > 0):
        for n in range(CARVE_PASSES):
            drops = []
            total = np.full(z.shape, np.float32(1e-6))
            steepest = np.zeros_like(z)
            for dy, dx, dist in _NEIGHBOURS:
                drop = np.maximum(work - _shift(work, dy, dx), 0) / np.float32(dist)
                np.maximum(steepest, drop, out=steepest)
                weight = drop * drop
                drops.append((dy, dx, weight))
                total += weight
            if first_slope is None:
                first_slope = steepest.copy()
            share = water / total
            received = np.zeros_like(z)
            for dy, dx, weight in drops:
                # Water leaving each cell toward (dy, dx) arrives there.
                received += _shift(share * weight, -dy, -dx, fill=0.0)
            water = np.minimum(np.float32(1.0) + received, np.float32(64.0))
            work -= np.minimum(np.float32(CARVE_RATE) * np.sqrt(water) * steepest,
                               np.float32(CARVE_STEP_M)) * free
            if n % 2:
                # Walls steeper than the talus slope ease toward it; crests keep.
                ease = np.zeros_like(z)
                for dy, dx in ((-1, 0), (1, 0), (0, -1), (0, 1)):
                    diff = _shift(work, dy, dx) - work
                    ease += np.where(np.abs(diff) > talus, diff - np.sign(diff) * talus, 0.0)
                work += np.float32(0.12) * ease * free
    if first_slope is None:
        first_slope = np.zeros_like(z)
    # Divides the water left alone stand a little proud of the valleys.
    divide = np.clip((np.float32(1.85) - water) / np.float32(0.85), 0.0, 1.0)
    lift = (np.float32(22.0) * divide * gate
            * np.clip(first_slope / np.float32(140.0), 0.25, 1.0))
    delta = np.clip(work - z + lift, -400.0, 140.0)
    carved = np.where(z > 15.0, np.maximum(z + delta, 15.0), z).astype(np.float32)
    del step_m
    # Facets on the steep, high ground only: on rolling ground their cells
    # read as a pattern laid over the land, not as its ridges.
    amp = (np.minimum(relief * np.float32(0.09), np.float32(70.0)) * gate * steep
           * np.sqrt(elev)).astype(np.float32)
    return {"height": carved, "amp": amp, "pin": pin.astype(np.float32),
            "elev": elev.astype(np.float32), "relief": relief}


def aux(carved: Mapping[str, np.ndarray], signed: np.ndarray, cell_km: float) -> np.ndarray:
    """The look's other fields on a window's cells, packed (:data:`AUX`):
    facet height, summit pin, height share, curvature (metres below the
    neighbourhood, positive in a valley), inland rock, sea cliff, the deep
    floor's light, the coast's halo, the coast sign's change a cell, and
    the light at the cells (for maps drawn a cell to a pixel or less)."""
    z = carved["height"]
    cell_m = float(cell_km) * 1000.0
    land = z > 0
    gy, gx = np.gradient(z.astype(np.float64), cell_m) if min(z.shape) > 1 else (np.zeros(z.shape),) * 2
    slope = np.hypot(gx, gy).astype(np.float32)
    broad = _soften(z, 2)
    curv = np.where(land, broad - z, 0.0).astype(np.float32)
    curv = _soften(curv, 1)
    rock = np.where(land, np.clip((slope - 0.032) / 0.048, 0.0, 1.0) * 0.52, 0.0)
    sea_near = _square((~land).astype(np.float32), 1, np.maximum) > 0
    cliff = np.where(land & sea_near,
                     np.clip(np.maximum((z - 140.0) / 300.0, (slope - 0.028) / 0.038), 0.0, 1.0),
                     0.0).astype(np.float32)
    floor = _soften(np.minimum(z, 0.0), 4)
    fy, fx = np.gradient(floor.astype(np.float64), cell_m) if min(z.shape) > 1 else (np.zeros(z.shape),) * 2
    deep = np.where(land, 0.0,
                    light(fx * 1.1, fy * 1.1) * _smooth(-floor, 1500.0, 3800.0)).astype(np.float32)
    near_land = _soften(land.astype(np.float32), 4)
    under_cliff = np.clip(_soften((cliff > 0.25).astype(np.float32), 3) * 3.0, 0.0, 1.0)
    halo = np.where(land, 0.0, np.clip(near_land * 2.2, 0.0, 1.0) ** 1.2 * HALO_PEAK
                    * (1.0 - 0.72 * under_cliff)).astype(np.float32)
    sy, sx = np.gradient(np.asarray(signed, dtype=np.float64)) if min(z.shape) > 1 else (np.zeros(z.shape),) * 2
    gpx = np.hypot(sx, sy).astype(np.float32)
    grid_light = light(gx, gy)
    # Land within two cells of the sea: the shore's ink is drawn there only,
    # not round a basin below the datum inland.
    shore = np.where(land, _square((~land).astype(np.float32), 2, np.maximum), 0.0)
    return np.stack([carved["amp"], carved["pin"], carved["elev"], curv, rock, cliff, deep,
                     halo, gpx, grid_light, shore], axis=-1).astype(np.float32)


def window_pack(height: np.ndarray, signed: np.ndarray, cell_km: float,
                crop: Optional[Tuple[int, int, int, int]] = None) -> Tuple[np.ndarray, np.ndarray]:
    """``(coefficients, aux)`` for a window (or whole map) of signed heights:
    the carved surface's B-spline coefficients and :func:`aux`, less
    ``crop`` (top, bottom, left, right) cells of margin. A margin of
    :data:`CARVE_REACH` cells (or the map's own edge) gives the whole map's
    values exactly."""
    carved = carve(height, cell_km)
    packed = aux(carved, signed, cell_km)
    surface = carved["height"]
    if crop is not None:
        top, bottom, left, right = crop
        rows = slice(top, surface.shape[0] - bottom)
        cols = slice(left, surface.shape[1] - right)
        surface, packed = surface[rows, cols], packed[rows, cols]
    return bspline_coefficients(surface), np.ascontiguousarray(packed)


# --- at the pixels ----------------------------------------------------------------

def _hash_points(iy: np.ndarray, ix: np.ndarray, seed: int) -> np.ndarray:
    """A hashed value in [0, 1) for each lattice point (elementwise)."""
    h = (iy.astype(np.int64).astype(np.uint64) * np.uint64(0x9E3779B97F4A7C15)) \
        ^ (ix.astype(np.int64).astype(np.uint64) * np.uint64(0xC2B2AE3D27D4EB4F)) \
        ^ np.uint64(seed & 0xFFFFFFFF)
    h ^= h >> np.uint64(31)
    h *= np.uint64(0x94D049BB133111EB)
    h ^= h >> np.uint64(29)
    return (h >> np.uint64(11)).astype(np.float64) / float(1 << 53)


def ridge_cells(rows: np.ndarray, cols: np.ndarray, spacing: float, seed: int) -> np.ndarray:
    """How far a point is from the edge between its two nearest seeded
    points (Worley's second distance less the first), 0 on the edge to 1:
    planar faces meeting in straight valleys and sharp crests."""
    gy, gx = rows / spacing, cols / spacing
    iy, ix = np.floor(gy), np.floor(gx)
    fy, fx = gy - iy, gx - ix
    first = np.full(gy.shape, 9.0)
    second = np.full(gy.shape, 9.0)
    for dy in (-1, 0, 1):
        for dx in (-1, 0, 1):
            cy, cx = iy + dy, ix + dx
            py = dy + 0.1 + 0.8 * _hash_points(cy, cx, seed) - fy
            px = dx + 0.1 + 0.8 * _hash_points(cy, cx, seed + 7919) - fx
            d = np.hypot(py, px)
            second = np.where(d < first, first, np.minimum(second, d))
            first = np.minimum(first, d)
    return np.clip((second - first) / 0.7, 0.0, 1.0)


def facets(rows: np.ndarray, cols: np.ndarray, scale: float, elev: np.ndarray,
           pin: np.ndarray) -> Optional[np.ndarray]:
    """Ridge facets, -1 to 1, at the pixels on the whole map's cells
    ``rows`` x ``cols`` (1-D each), ``scale`` pixels a cell: coarse on high
    ground, fine below, crests pinned onto summits; None until a facet is
    :data:`FACET_LEAST_PX` pixels on screen."""
    fades = [float(np.clip((spacing * scale - FACET_LEAST_PX) / 4.5, 0.0, 1.0))
             for spacing in (FACET_COARSE, FACET_FINE)]
    if not any(fades):
        return None
    from .continent_views import gradient_noise
    r = np.asarray(rows, dtype=np.float64)
    c = np.asarray(cols, dtype=np.float64)
    wr = r[:, None] + 0.22 * gradient_noise(r, c, 3.6, SEED + 1)
    wc = c[None, :] + 0.22 * gradient_noise(r, c, 3.6, SEED + 2)
    coarse = ridge_cells(wr + 11.3, wc - 7.1, FACET_COARSE, SEED + 3) if fades[0] else 0.45
    fine = ridge_cells(wr - 19.7, wc + 13.9, FACET_FINE, SEED + 4) if fades[1] else 0.45
    coarse = 0.45 + (coarse - 0.45) * fades[0]
    fine = 0.45 + (fine - 0.45) * fades[1]
    mixed = fine * (1.0 - elev) + coarse * elev
    mixed = mixed + (1.0 - mixed) * pin * 0.85
    return np.clip((mixed - 0.45) * 1.65, -1.0, 1.0).astype(np.float32)


def pixel_light(coefficients: np.ndarray, packed: np.ndarray, rows: np.ndarray,
                cols: np.ndarray, scale: float, cell_km: float,
                at: Optional[tuple] = None) -> np.ndarray:
    """The light at a tile's pixels (cell positions ``rows`` x ``cols`` on
    the window ``coefficients`` and ``packed`` cover, ``at`` the same on
    the whole map): the exact B-spline surface of the carved cells with the
    ridge facets on it, lit at the pixels."""
    from .continent_views import sample
    rows = np.asarray(rows, dtype=np.float64)
    cols = np.asarray(cols, dtype=np.float64)
    step = 1.0 / scale
    hr = np.concatenate(([rows[0] - step], rows, [rows[-1] + step]))
    hc = np.concatenate(([cols[0] - step], cols, [cols[-1] + step]))
    ar, ac = (rows, cols) if at is None else (np.asarray(at[0], dtype=np.float64),
                                              np.asarray(at[1], dtype=np.float64))
    ar = np.concatenate(([ar[0] - step], ar, [ar[-1] + step]))
    ac = np.concatenate(([ac[0] - step], ac, [ac[-1] + step]))
    z = bspline_grid(coefficients, hr, hc)
    amp = sample(packed[..., 0], hr, hc)
    if np.any(amp > 0):
        ridge = facets(ar, ac, scale, sample(packed[..., 2], hr, hc), sample(packed[..., 1], hr, hc))
        if ridge is not None:
            z = z + ridge * amp
    px_m = float(cell_km) * 1000.0 / scale
    gy, gx = np.gradient(z, px_m)
    return light(gx, gy)[1:-1, 1:-1]


def colour_relief(values: Mapping[str, np.ndarray], land: np.ndarray, *, shallows: str,
                  scale_px: float = 1.0) -> np.ndarray:
    """A continent's or a region's relief in this look, RGB 0..255 float:
    ``values`` holds the sampled ``elevation``, ``_sea_floor`` (optional),
    ``_signed``, ``_atlas_aux`` (:data:`AUX`) and ``_atlas_light``."""
    from .map_appearance import (land_ramp, ramp, ramp_stops, sea_colour_depth,
                                 sea_relief_shading)
    land_stops, sea_stops = ramp_stops(LOOK)
    z = np.asarray(values["elevation"], dtype=np.float32)
    floor = values.get("_sea_floor", z)
    packed = values["_atlas_aux"]
    part = {name: packed[..., k] for k, name in enumerate(AUX)}
    lit = np.asarray(values["_atlas_light"], dtype=np.float32)
    sea_rgb = ramp(sea_colour_depth(np.minimum(floor, 0.0), shallows), sea_stops)
    rgb = np.where(land[..., None], land_ramp(soft_benches(z), land_stops), sea_rgb).astype(np.float32)
    relief = sea_relief_shading(shallows)
    shade = np.where(land, np.clip(1.0 + 1.3 * lit, 0.45, 1.4),
                     1.0 + 0.22 * relief * np.clip(lit, -1, 1))
    rgb *= shade[..., None]
    warm = np.where(land, np.clip(lit, 0.0, 0.45), 0.0)
    rgb += warm[..., None] * WARM_LIGHT
    away = np.where(land, np.clip((-lit - 0.03) / 0.5, 0.0, 1.0) ** 1.1 * SHADOW_MIX, 0.0)
    rgb = rgb * (1.0 - away[..., None]) + INDIGO * away[..., None]
    upland = _smooth(z, 300.0, 1200.0)
    valley = np.where(land, np.clip(part["curv"] / 60.0, 0.0, 1.0) * VALLEY_MIX * upland, 0.0)
    rgb = rgb * (1.0 - valley[..., None]) + INDIGO * valley[..., None]
    for name, colour in (("rock", ROCK), ("cliff", SEA_CLIFF_ROCK)):
        weight = np.where(land, part[name], 0.0)
        if name == "cliff":
            weight = weight * 0.68
        if np.any(weight > 0.01):
            brightness = np.clip(1.0 + 1.2 * lit, 0.45, 1.35)[..., None]
            rgb = rgb * (1.0 - weight[..., None]) + colour * brightness * weight[..., None]
    sea = ~land
    if sea.any():
        deep = part["deep"]
        rgb *= np.where(sea, np.clip(1.0 + 0.34 * deep, 0.78, 1.18), 1.0)[..., None]
        trench = np.where(sea, np.clip(-deep * 0.65, 0.0, 0.3), 0.0)[..., None]
        rgb = rgb * (1.0 - trench) + TRENCH_INK * trench
        if shallows != "flat":
            shallow = np.minimum(ramp(np.array(0.0), sea_stops) * 1.1, 248.0)
            glow = np.where(sea, part["halo"], 0.0)[..., None]
            rgb = rgb * (1.0 - glow) + shallow * glow
    # One pixel of ink along the shore, heavier under a cliff.
    signed = np.asarray(values["_signed"], dtype=np.float32)
    per_px = np.maximum(part["gpx"] / max(float(scale_px), 1e-6), 1e-3)
    rim = np.where(land, np.clip(1.0 - signed / per_px, 0.0, 1.0)
                   * np.clip(part["shore"] * 2.0, 0.0, 1.0), 0.0)
    rim *= np.clip(RIM_MIX + 0.24 * part["cliff"], 0.0, 0.8)
    rgb = rgb * (1.0 - rim[..., None]) + RIM_INK * rim[..., None]
    return rgb


# --- the World map ---------------------------------------------------------------

def _world_slopes(grid, elev) -> Tuple[np.ndarray, np.ndarray]:
    """East and south slopes (metres a metre) on a World map grid or tile."""
    slopes = getattr(grid, "terrain_slopes", None)
    if slopes is not None:
        east, north = slopes
        return np.asarray(east, dtype=np.float32), -np.asarray(north, dtype=np.float32)
    elev = np.asarray(elev, dtype=np.float32)
    dlon = np.broadcast_to(grid.dlon_km, np.shape(elev))
    east = (np.roll(elev, -1, 1) - np.roll(elev, 1, 1)) / (2 * dlon * 1000.0)
    # roll_y(a, -1) brings the southern neighbour, on the grid's own pole rule.
    south = (grid.roll_y(elev, -1) - grid.roll_y(elev, 1)) / (2 * grid.dlat_km * 1000.0)
    return east.astype(np.float32), south.astype(np.float32)


def paint_world(rgb: np.ndarray, grid, cfg, elev: np.ndarray, land: np.ndarray, *,
                sea_relief: float, shallows: str, sea_stops, curvature, neighbour_sum,
                neighbour_any) -> np.ndarray:
    """Light, rock, halo and deep floor on a World map sheet or tile in this
    look (``rgb`` changed in place). Returns the sea-cliff weight of every
    cell, for the coast's ink. ``curvature``, ``neighbour_sum`` and
    ``neighbour_any`` are world/render.py's, so the poles and the date line
    are read as every other look reads them."""
    from .map_appearance import ramp
    elev = np.asarray(elev, dtype=np.float32)
    east, south = _world_slopes(grid, elev)
    exaggeration = float(cfg.hillshade_exaggeration) * 1.4
    lit = light(east, south, exaggeration)
    sea = ~land
    rgb *= np.where(land, np.clip(1.0 + 1.3 * lit, 0.45, 1.4),
                    1.0 + 0.22 * sea_relief * np.clip(lit, -1, 1))[..., None]
    warm = np.where(land, np.clip(lit, 0.0, 0.45), 0.0)
    rgb += warm[..., None] * WARM_LIGHT
    away = np.where(land, np.clip((-lit - 0.03) / 0.5, 0.0, 1.0) ** 1.1 * SHADOW_MIX, 0.0)
    rgb *= (1.0 - away)[..., None]
    rgb += away[..., None] * INDIGO
    # Valleys: ground below its neighbourhood, two cells round.
    below = -np.asarray(curvature(grid, elev, 2), dtype=np.float32)
    valley = np.where(land, np.clip(below / 60.0, 0.0, 1.0) * VALLEY_MIX * _smooth(elev, 300.0, 1200.0), 0.0)
    rgb *= (1.0 - valley)[..., None]
    rgb += valley[..., None] * INDIGO
    # The rock's grain, from the ground's own curvature.
    grain = np.tanh(np.asarray(curvature(grid, elev, 1), dtype=np.float32) / 180.0) * 0.07
    rgb *= (1.0 + np.where(land, grain, sea_relief * grain * 0.4))[..., None]
    slope = np.hypot(east, south)
    brightness = np.clip(1.0 + 1.2 * lit, 0.45, 1.35)[..., None]
    rock = np.where(land, np.clip((slope - 0.032) / 0.048, 0.0, 1.0) * 0.52, 0.0)[..., None]
    rgb *= 1.0 - rock
    rgb += ROCK * brightness * rock
    coast_band = land & neighbour_any(grid, sea)
    cliff = np.where(coast_band, np.clip(np.maximum((elev - 140.0) / 300.0,
                                                    (slope - 0.028) / 0.038), 0.0, 1.0), 0.0)
    cliff = cliff.astype(np.float32)
    weight = (cliff * 0.68)[..., None]
    rgb *= 1.0 - weight
    rgb += SEA_CLIFF_ROCK * brightness * weight
    if sea.any():
        # The deep floor, smoothed four cells round and lit as broad folds.
        floor = np.minimum(elev, 0.0)
        for _ in range(4):
            floor = (floor + neighbour_sum(grid, floor)) / 9.0
        f_east, f_south = _world_slopes(grid, floor)
        deep = np.where(sea, light(f_east, f_south, exaggeration * 1.1)
                        * _smooth(-floor, 1500.0, 3800.0), 0.0)
        rgb *= np.where(sea, np.clip(1.0 + 0.34 * deep, 0.78, 1.18), 1.0)[..., None]
        trench = np.where(sea, np.clip(-deep * 0.65, 0.0, 0.3), 0.0)[..., None]
        rgb *= 1.0 - trench
        rgb += TRENCH_INK * trench
        if shallows != "flat":
            near = land.astype(np.float32)
            for _ in range(4):
                near = (near + neighbour_sum(grid, near)) / 9.0
                near[land] = 1.0
            under = (cliff > 0.25).astype(np.float32)
            for _ in range(3):
                under = np.maximum(under, neighbour_sum(grid, under) / 6.0)
            glow = np.where(sea, np.clip(near * 2.2, 0.0, 1.0) ** 1.2 * HALO_PEAK
                            * (1.0 - 0.72 * np.clip(under, 0.0, 1.0)), 0.0)[..., None]
            shallow = np.minimum(ramp(np.array(0.0), sea_stops) * 1.1, 248.0)
            rgb *= 1.0 - glow
            rgb += shallow * glow
    return cliff


def ink_world_coast(rgb: np.ndarray, coast: np.ndarray, cliff: np.ndarray) -> None:
    """The one-pixel shore ink on a World map sheet or tile, heavier under a cliff."""
    rim = np.clip(RIM_MIX + 0.24 * cliff[coast], 0.0, 0.8)[:, None]
    rgb[coast] = rgb[coast] * (1.0 - rim) + RIM_INK * rim
