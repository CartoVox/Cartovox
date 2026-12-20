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
(:func:`carve`) and organic alpine ridge spines and sub-cell spurs laid over
them at close zoom (:func:`facets`), without cellular Voronoi facets.
Summits are pinned (never carved), and ground whose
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

import hashlib
import math
import threading
from collections import OrderedDict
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
#: Sub-cell alpine ridge/spur fractal octaves (world/relief_detail.py style):
#: equilateral-triangle gradient noise summed before a single unified crest fold.
DETAIL_FREQS = (0.45, 0.9, 1.8, 3.6, 7.2, 14.4)
DETAIL_PERSISTENCE = 0.56
DETAIL_MIN_PX = 1.25
DETAIL_FADE_PX = 1.75
DETAIL_GAIN = 3.6
_RIDGE_MEAN = 0.75
SEED = 0x5A7A5
#: Reference continent cell size used to scale carving/facet thresholds on finer levels.
_CONTINENT_CELL_KM = 6.65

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


def bspline_coefficients(values, *, wrap_columns: bool = False, wrap_rows: bool = False,
                         dtype=np.float64) -> np.ndarray:
    """Coefficients whose cubic B-spline passes through ``values`` at every
    cell centre (the columns periodic when ``wrap_columns``, the rows when
    ``wrap_rows``), as ``dtype``. Worked a block of lines at a time, so a
    whole world's heights need no more than a block's working copies. Read
    them with :func:`bspline_taps` or :func:`bspline_read`."""
    a = np.asarray(values)
    h, w = a.shape
    out = np.empty((h, w), dtype=dtype)
    across = min(_HORIZON, h) if wrap_rows and h > 1 else 0
    down = np.arange(-across, h + across) % h
    for left in range(0, w, _BLOCK):
        block = np.asarray(a[:, left:left + _BLOCK], dtype=np.float64)
        if across:
            out[:, left:left + _BLOCK] = _prefilter_line(block[down])[across:across + h]
        else:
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


def bspline_taps_d2(positions, n: int) -> list:
    """Second-derivative taps of the cubic B-spline at ``positions`` (the
    Slope Detail Curve reads ground curvature with them; the Shaded atlas's
    own light does not, see 780a570d8)."""
    p = np.clip(np.asarray(positions, dtype=np.float64), 0, n - 1)
    i = np.floor(p).astype(np.int64)
    t = p - i
    weights = (1.0 - t, 3.0 * t - 2.0, -3.0 * t + 1.0, t)
    return [(_mirror(i + k - 1, n), weights[k]) for k in range(4)]


def bspline_taps_d1(positions, n: int) -> list:
    """First-derivative taps of the cubic B-spline at ``positions``."""
    p = np.clip(np.asarray(positions, dtype=np.float64), 0, n - 1)
    i = np.floor(p).astype(np.int64)
    t = p - i
    weights = (-0.5 * (1.0 - t) ** 2,
               0.5 * (3.0 * t ** 2 - 4.0 * t),
               0.5 * (-3.0 * t ** 2 + 2.0 * t + 1.0),
               0.5 * t ** 2)
    return [(_mirror(i + k - 1, n), weights[k]) for k in range(4)]


def bspline_grid(coefficients: np.ndarray, rows, cols) -> np.ndarray:
    """The surface at the grid ``rows`` x ``cols`` (1-D each)."""
    from .continent_views import _cubic_read
    h, w = coefficients.shape
    return _cubic_read(coefficients, bspline_taps(rows, h), bspline_taps(cols, w))


def bspline_read(coefficients: np.ndarray, rows: np.ndarray, cols: np.ndarray, *,
                 wrap_columns: bool = False, wrap_rows: bool = False) -> np.ndarray:
    """The B-spline surface of ``coefficients`` at points ``rows``, ``cols``
    (any matching shape, centres at whole numbers): columns wrapped when
    ``wrap_columns`` and rows when ``wrap_rows``, else clamped."""
    c = np.asarray(coefficients, dtype=np.float64)
    h, w = c.shape
    rows = np.asarray(rows, dtype=np.float64)
    if not wrap_rows:
        rows = np.clip(rows, 0, h - 1)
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
        r = (i + a - 1) % h if wrap_rows else _mirror(i + a - 1, h)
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


_PIN_PASSES = 1
#: A lone summit's value after the pin's smoothing: dividing by it puts the
#: summit itself back at 1.
_PIN_PEAK = float((math.comb(2 * _PIN_PASSES, _PIN_PASSES) / 4 ** _PIN_PASSES) ** 2)
_NEIGHBOURS = tuple((dy, dx, math.hypot(dy, dx)) for dy in (-1, 0, 1) for dx in (-1, 0, 1)
                    if dy or dx)


def carve(height: np.ndarray, cell_km: float, *, strength: float = 1.0,
          relief_scale: float = 1.0) -> Dict[str, np.ndarray]:
    """The carved surface the light reads, and what the facets need, for a
    window of signed heights (land above 0): ``height`` (carved), ``amp``
    (the facets' height, metres), ``pin`` (1 on a summit) and ``elev`` (0 on
    the lowlands to 1 on high ground). Sea, and land under 15 m, are left as
    they are; carved land never falls below 15 m, so the coast stays put.

    ``strength`` scales how deep a pass cuts and how far the surface may
    move, and ``relief_scale`` the neighbourhood relief the carving starts
    and is full at: both 1 on a continent; the World map's coarse cells
    take theirs from :func:`world_carving`."""
    z = np.asarray(height, dtype=np.float32)
    fine_ratio = min(1.0, max(0.18, float(cell_km) / _CONTINENT_CELL_KM))
    eff_relief_scale = float(relief_scale) * fine_ratio
    upland = _smooth(z, 75.0, 260.0)
    relief = _square(z, 3, np.maximum) - _square(z, 3, np.minimum)
    equiv_relief = relief / np.float32(fine_ratio)
    steep = _smooth(relief, FLAT_RELIEF_M * eff_relief_scale, FULL_RELIEF_M * eff_relief_scale)
    elev = _smooth(z, 240.0, 2300.0)
    gate = (steep * (np.float32(0.25) + np.float32(0.75) * elev) * upland).astype(np.float32)
    summit = ((z >= _square(z, 4, np.maximum)) & (z > SUMMIT_M)
              & (equiv_relief > SUMMIT_RELIEF_M)).astype(np.float32)
    pin = np.clip(_soften(summit, _PIN_PASSES) / np.float32(_PIN_PEAK), 0.0, 1.0)
    free = gate * (np.float32(1.0) - pin)
    work = z.copy()
    step_m = float(cell_km) * 1000.0
    scale_pow = np.float32(fine_ratio ** 0.5)
    step_cap = np.float32(CARVE_STEP_M * strength) * scale_pow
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
            work -= np.minimum(np.float32(CARVE_RATE * strength) * np.sqrt(water) * steepest,
                               step_cap) * free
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
    lift = (np.float32(22.0 * strength) * scale_pow * divide * gate
            * np.clip(first_slope / np.float32(140.0), 0.25, 1.0))
    delta = np.clip(work - z + lift, -400.0 * strength, 140.0 * strength)
    carved = np.where(z > 15.0, np.maximum(z + delta, 15.0), z).astype(np.float32)
    del step_m
    # Facets on the steep, high ground only: scaled for finer levels so
    # 2.2 km alpine spines stay sharp instead of dropping to smooth B-spline blur.
    cell_m = np.float32(float(cell_km) * 1000.0)
    slope_amp = np.minimum(equiv_relief * np.float32(0.28), np.float32(280.0)) * np.float32(float(cell_km) / _CONTINENT_CELL_KM)
    elev_amp = np.clip((z - np.float32(320.0)) / np.float32(1300.0), 0.0, 1.0) * (np.float32(0.068) * cell_m)
    amp = (np.maximum(slope_amp, elev_amp) * gate * np.sqrt(steep)).astype(np.float32)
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


def _tri_octave(y: np.ndarray, x: np.ndarray, frequency: float, seed: int) -> np.ndarray:
    """Radially weighted gradient noise on an equilateral triangular lattice:
    isotropic, zero square-axis bias, and zero Worley/Voronoi distance edges."""
    s3 = math.sqrt(3.0)
    col_freq = frequency * math.sqrt(s3 * 0.5)
    row_freq = col_freq * (2.0 / s3)
    px = 0.5 + 0.5 * float(_hash_points(np.array([0]), np.array([1]), seed)[0])
    py = 0.5 + 0.5 * float(_hash_points(np.array([1]), np.array([0]), seed + 101)[0])
    v = y * row_freq + py
    u = x * col_freq - 0.5 * v + px
    i = np.floor(u).astype(np.int64)
    j = np.floor(v).astype(np.int64)
    du = (u - i).astype(np.float32)
    dv = (v - j).astype(np.float32)
    left, top = int(i.min()), int(j.min())
    width, height = int(i.max()) - left + 2, int(j.max()) - top + 2
    if width * height <= i.size * 4 + 64:
        cols = np.arange(left, left + width, dtype=np.int64)[None, :]
        rows = np.arange(top, top + height, dtype=np.int64)[:, None]
        ang = (2.0 * math.pi) * _hash_points(rows, cols + (rows >> 1), seed)
        cosines, sines = np.cos(ang).astype(np.float32), np.sin(ang).astype(np.float32)
        idx = (j - top) * width + (i - left)

        def contrib(a, b):
            pos = idx + a + b * width
            cx, cy = np.take(cosines, pos), np.take(sines, pos)
            dx = du - a + np.float32(0.5) * (dv - b)
            dy = np.float32(s3 * 0.5) * (dv - b)
            w = np.maximum(np.float32(0.75) - dx * dx - dy * dy, np.float32(0.0))
            return (w * w) * (w * w) * (dx * cx + dy * cy)
    else:
        def contrib(a, b):
            rr, cc = j + b, i + a
            ang = (2.0 * math.pi) * _hash_points(rr, cc + (rr >> 1), seed)
            cx, cy = np.cos(ang).astype(np.float32), np.sin(ang).astype(np.float32)
            dx = du - a + np.float32(0.5) * (dv - b)
            dy = np.float32(s3 * 0.5) * (dv - b)
            w = np.maximum(np.float32(0.75) - dx * dx - dy * dy, np.float32(0.0))
            return (w * w) * (w * w) * (dx * cx + dy * cy)
    upper = (du + dv > np.float32(1.0)).astype(np.int64)
    return np.float32(5.8) * (contrib(1, 0) + contrib(0, 1) + contrib(upper, upper))


def facets(rows: np.ndarray, cols: np.ndarray, scale: float, elev: np.ndarray,
           pin: np.ndarray, *, slope_r: Optional[np.ndarray] = None,
           slope_c: Optional[np.ndarray] = None) -> Optional[np.ndarray]:
    """Voronoi-free sub-cell spurs and ridge detail, -1 to 1, at the pixels
    on the whole map's cells ``rows`` x ``cols`` (1-D each), ``scale`` pixels
    a cell: equilateral-triangle gradient noise summed across visible octaves
    and folded once into a single unified crest, crests pinned onto summits."""
    if float(scale) / DETAIL_FREQS[0] <= DETAIL_MIN_PX:
        return None
    r = np.asarray(rows, dtype=np.float64)[:, None]
    c = np.asarray(cols, dtype=np.float64)[None, :]
    w_r = _tri_octave(r, c, 0.38, SEED + 5)
    w_c = _tri_octave(r, c, 0.38, SEED + 19)
    wr = r + 0.16 * w_r
    wc = c + 0.16 * w_c
    if slope_r is not None and slope_c is not None:
        inv_s = 1.0 / np.maximum(np.hypot(slope_r, slope_c), 75.0)
        wr = wr - (0.14 * slope_r * inv_s) * w_c
        wc = wc - (0.14 * slope_c * inv_s) * w_r
    out = None
    variance = 0.0
    total = 0.0
    for octave, freq in enumerate(DETAIL_FREQS):
        weight = DETAIL_PERSISTENCE ** octave
        step_px = float(scale) / freq
        fade = float(np.clip((step_px - DETAIL_MIN_PX) / DETAIL_FADE_PX, 0.0, 1.0))
        if fade <= 0.0:
            continue
        total += weight * fade
        noise = _tri_octave(wr, wc, freq, SEED * 31 + octave * 97 + 7)
        amplitude = weight * fade
        variance += amplitude * amplitude
        term = np.float32(amplitude) * noise
        out = term if out is None else out + term
    if out is None or total <= 0.0:
        return None
    # Single unified crest after summing all octaves (world/relief_detail.py).
    crest = np.float32((1.0 - _RIDGE_MEAN) * math.sqrt(variance)) - np.abs(out) / np.float32(0.66)
    raw = (np.float32(0.58) * crest + np.float32(0.42) * (out / np.float32(0.66))) * np.float32(DETAIL_GAIN / max(total, 0.5))
    pin_f = np.asarray(pin, dtype=np.float32)
    folded = raw * (np.float32(1.0) - pin_f) + np.abs(raw) * pin_f
    return np.clip(folded, -1.0, 1.0).astype(np.float32)


def _sample_c1(field: np.ndarray, rows: np.ndarray, cols: np.ndarray) -> np.ndarray:
    """``field`` between its cells with smoothstep weights: continuous in
    value and slope. The facet height and the summit pin multiply the
    relief, and a plain bilinear read's kink at every cell centre drew
    straight, grid-aligned lines in the light at close zoom."""
    h, w = field.shape
    r = np.clip(np.asarray(rows, dtype=np.float64), 0, h - 1)
    c = np.clip(np.asarray(cols, dtype=np.float64), 0, w - 1)
    r0 = np.minimum(np.floor(r).astype(np.int64), max(h - 2, 0))
    c0 = np.minimum(np.floor(c).astype(np.int64), max(w - 2, 0))
    r1, c1 = np.minimum(r0 + 1, h - 1), np.minimum(c0 + 1, w - 1)
    fr = np.clip(r - r0, 0.0, 1.0).astype(np.float32)
    fc = np.clip(c - c0, 0.0, 1.0).astype(np.float32)
    fr = (fr * fr * (3.0 - 2.0 * fr))[:, None]
    fc = (fc * fc * (3.0 - 2.0 * fc))[None, :]
    f = np.asarray(field, dtype=np.float32)
    top = f[r0[:, None], c0[None, :]] * (1 - fc) + f[r0[:, None], c1[None, :]] * fc
    bottom = f[r1[:, None], c0[None, :]] * (1 - fc) + f[r1[:, None], c1[None, :]] * fc
    return top * (1 - fr) + bottom * fr


def pixel_light(coefficients: np.ndarray, packed: np.ndarray, rows: np.ndarray,
                cols: np.ndarray, scale: float, cell_km: float,
                at: Optional[tuple] = None) -> np.ndarray:
    """The light at a tile's pixels (cell positions ``rows`` x ``cols`` on
    the window ``coefficients`` and ``packed`` cover, ``at`` the same on
    the whole map): the exact B-spline surface of the carved cells with
    Voronoi-free sub-cell spurs on it, lit at the pixels. (The fork's
    curvature "spine lift" is left out: the B-spline's second derivative
    kinks at every cell, and lifting on it drew straight grid lines and
    worm-like grooves across rolling ground at close zoom.)"""
    from .continent_views import _cubic_read, sample
    rows = np.asarray(rows, dtype=np.float64)
    cols = np.asarray(cols, dtype=np.float64)
    step = 1.0 / scale
    hr = np.concatenate(([rows[0] - step], rows, [rows[-1] + step]))
    hc = np.concatenate(([cols[0] - step], cols, [cols[-1] + step]))
    ar, ac = (rows, cols) if at is None else (np.asarray(at[0], dtype=np.float64),
                                              np.asarray(at[1], dtype=np.float64))
    ar = np.concatenate(([ar[0] - step], ar, [ar[-1] + step]))
    ac = np.concatenate(([ac[0] - step], ac, [ac[-1] + step]))
    h, w = coefficients.shape
    tr0, tc0 = bspline_taps(hr, h), bspline_taps(hc, w)
    z = _cubic_read(coefficients, tr0, tc0)
    amp = _sample_c1(packed[..., 0], hr, hc)
    if np.any(amp > 0):
        tr1, tc1 = bspline_taps_d1(hr, h), bspline_taps_d1(hc, w)
        zr = _cubic_read(coefficients, tr1, tc0)
        zc = _cubic_read(coefficients, tr0, tc1)
        ridge = facets(ar, ac, scale, sample(packed[..., 2], hr, hc),
                       _sample_c1(packed[..., 1], hr, hc), slope_r=zr, slope_c=zc)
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

#: What the World map draws in this look; its tiles' and sheets' cache keys
#: carry it, so a tile drawn before a change is never served after it.
#: 1: the World map carved (:func:`world_pack`), lit by the look's own sun
#: on its tiles as on its sheet, the valleys and the deep floor read from
#: the World's cells. 3: summits pinned by a single softening pass and
#: carving thresholds scaled to the cell size (:func:`carve`).
WORLD_VERSION = 3
#: Rows of a World grid carved at once (:func:`world_pack`): a band and its
#: :data:`CARVE_REACH` margins, so a large World needs no whole-grid copies.
WORLD_BAND_ROWS = 512
_WORLD_LIGHT_MOST = 2.2


#: The share of the local relief the World map's finer relief takes in this
#: look (world/relief_detail.py; the other looks take ``LAND_SHARE``).
WORLD_FINE_SHARE = 0.15
#: Tile pixels a World cell from which the light is a continent's (finer
#: relief draws the slopes there), and up to which it is the World's.
_CLOSE_PX = 8.0
_FAR_PX = 2.0


def tile_exaggeration(world: float, cell_px: float) -> float:
    """The exaggeration at a World tile drawn ``cell_px`` pixels a cell:
    :func:`world_exaggeration`'s ``world`` zoomed out, where a pixel holds
    a cell's gentle slope, easing to a continent's :data:`EXAGGERATION`
    close up, where the finer relief draws slopes a pixel wide."""
    t = min(max((math.log2(max(float(cell_px), 1e-6)) - math.log2(_FAR_PX))
                / (math.log2(_CLOSE_PX) - math.log2(_FAR_PX)), 0.0), 1.0)
    return float(world + (min(EXAGGERATION, world) - world) * t)


def world_exaggeration(cell_km: float) -> float:
    """The heights' exaggeration on a World map of ``cell_km`` cells. A
    slope worked across a coarse cell is gentler than the same ground's
    across a continent's, so the light is raised as the square root of the
    cells' size, to at most :data:`_WORLD_LIGHT_MOST` times a continent's:
    a range reads zoomed out as it does on its continent."""
    ratio = max(float(cell_km), 1e-3) / _CONTINENT_CELL_KM
    return float(EXAGGERATION * min(max(math.sqrt(ratio), 1.0), _WORLD_LIGHT_MOST))


#: How the carving eases on cells coarser than a continent's (powers of the
#: cells' size over a continent's): a pass cuts less, and the carving
#: starts on more relief. A coarse cell's drop is a long slope's, and cut
#: at a continent's rate every cell of a range was cut to the floor alike,
#: a speckle of pits a cell wide, not a valley.
WORLD_CARVE_EASE = 0.75
WORLD_RELIEF_RAISE = 0.5


def world_carving(cell_km: float) -> Tuple[float, float]:
    """``(strength, relief_scale)`` for :func:`carve` on ``cell_km`` cells."""
    ratio = max(float(cell_km) / _CONTINENT_CELL_KM, 1.0)
    return float(ratio ** -WORLD_CARVE_EASE), float(ratio ** WORLD_RELIEF_RAISE)


_PACKS: "OrderedDict[str, Dict[str, np.ndarray]]" = OrderedDict()
_PACKS_LOCK = threading.Lock()


def world_pack(elevation: np.ndarray, km_x, km_y: float, *, wrap: bool = True,
               wrap_rows: bool = False, keep: Optional[np.ndarray] = None,
               band: int = WORLD_BAND_ROWS) -> Dict[str, np.ndarray]:
    """The look's fields on a World map's cells: ``height`` (the carved
    surface the light reads; the sea and low ground as saved), ``curv``
    (metres below the neighbourhood, positive in a valley) and ``deep``
    (the deep floor's light). ``km_x`` is each row's cell width (one a
    row, or a number), ``km_y`` the cells' height; longitude wraps when
    ``wrap``, and latitude (a torus's rows) when ``wrap_rows``. Cells in ``keep`` (an ice sheet's smooth dome) are not
    carved. Worked a band of rows at a time with :data:`CARVE_REACH`
    cells of margin all round, so it is the whole grid's carving exactly
    (every step reads no further) and no seam falls between bands, tiles
    or the date line. The last two answers are kept: a build's sheet, its
    projection's source and its globes ask for the same World."""
    z = np.asarray(elevation, dtype=np.float32)
    digest = hashlib.sha256()
    for part in (z, np.asarray(km_x, dtype=np.float64),
                 np.zeros(0, bool) if keep is None else np.asarray(keep, dtype=bool)):
        digest.update(np.ascontiguousarray(part).tobytes())
        digest.update(str(np.shape(part)).encode())
    digest.update(repr((float(km_y), bool(wrap), bool(wrap_rows), int(band),
                        WORLD_VERSION)).encode())
    name = digest.hexdigest()
    with _PACKS_LOCK:
        if name in _PACKS:
            _PACKS.move_to_end(name)
            return dict(_PACKS[name])
    if wrap_rows and z.shape[0] > 1:
        # Round a torus the rows run on: worked with a margin of the far
        # side's rows, every row is carved as if the sheet had no edge.
        h = z.shape[0]
        rows = np.arange(-CARVE_REACH, h + CARVE_REACH) % h
        km_rows = (np.asarray(km_x, dtype=np.float64).reshape(-1)[rows]
                   if np.ndim(km_x) else km_x)
        packed = _world_pack(z[rows], km_rows, km_y, wrap=wrap,
                             keep=None if keep is None else np.asarray(keep)[rows], band=band)
        packed = {name: np.ascontiguousarray(field[CARVE_REACH:CARVE_REACH + h])
                  for name, field in packed.items()}
    else:
        packed = _world_pack(z, km_x, km_y, wrap=wrap, keep=keep, band=band)
    for field in packed.values():
        field.setflags(write=False)
    with _PACKS_LOCK:
        _PACKS[name] = packed
        while len(_PACKS) > 2:
            _PACKS.popitem(last=False)
    return dict(packed)


def _world_pack(z, km_x, km_y, *, wrap, keep, band):
    h, w = z.shape
    reach = CARVE_REACH
    km_rows = np.broadcast_to(np.asarray(km_x, dtype=np.float64).reshape(-1)
                              if np.ndim(km_x) else np.full(h, float(km_x)), (h,))
    if wrap and w > 1:
        columns = np.arange(-reach, w + reach) % w
        left = reach
    else:
        columns = np.arange(w)
        left = 0
    exaggeration = world_exaggeration(km_y) * 1.1
    strength, relief_scale = world_carving(km_y)
    out = {name: np.empty((h, w), dtype=np.float32) for name in ("height", "curv", "deep")}
    for top in range(0, h, max(int(band), 1)):
        bottom = min(top + band, h)
        a, b = max(0, top - reach), min(h, bottom + reach)
        window = z[a:b][:, columns]
        carved = carve(window, km_y, strength=strength, relief_scale=relief_scale)["height"]
        land = carved > 0
        valleys = land
        if keep is not None:
            held = np.asarray(keep[a:b])[:, columns]
            carved = np.where(held, window, carved)
            # No valley under the ice: its smooth surface is lit, not the bed.
            valleys = land & ~held
        broad = _soften(carved, 2)
        curv = _soften(np.where(land, broad - carved, 0.0).astype(np.float32), 1)
        curv = np.where(valleys, curv, 0.0).astype(np.float32)
        floor = _soften(np.minimum(window, 0.0), 4)
        cell_x = km_rows[a:b, None] * 1000.0
        cell_y = float(km_y) * 1000.0
        east = (_shift(floor, 0, 1) - _shift(floor, 0, -1)) / (2.0 * cell_x)
        south = (_shift(floor, 1, 0) - _shift(floor, -1, 0)) / (2.0 * cell_y)
        deep = np.where(land, 0.0, light(east, south, exaggeration)
                        * _smooth(-floor, 1500.0, 3800.0)).astype(np.float32)
        rows = slice(top - a, top - a + bottom - top)
        cols = slice(left, left + w)
        out["height"][top:bottom] = carved[rows, cols]
        out["curv"][top:bottom] = curv[rows, cols]
        out["deep"][top:bottom] = deep[rows, cols]
    return out


def sheet_fields(grid, cfg, elev: np.ndarray, *, keep: Optional[np.ndarray] = None
                 ) -> Dict[str, np.ndarray]:
    """:func:`world_pack` for a whole World sheet ``grid`` (``cfg`` the
    world's own), as :func:`paint_world` reads it. A sheet drawn finer than
    the World's cells (world/upsample.py) is carved on its cells, each the
    mean of the sheet's pixels over it, and the carving read back up to the
    sheet: the same valleys the World's tiles draw, at the cost of the
    World's cells, not the sheet's."""
    from .render_studio import sample_continuous
    z = np.asarray(elev, dtype=np.float32)
    h, w = z.shape
    native = int(getattr(cfg, "width", 0) or 0)
    factor = w // native if native and w % native == 0 and w > native else 1
    if factor > 1 and h % factor:
        factor = 1
    km_y = float(grid.dlat_km) * factor
    km_x = np.asarray(np.broadcast_to(grid.dlon_km, z.shape)[:, 0], dtype=np.float64)
    if factor == 1:
        fields = world_pack(z, km_x, km_y, keep=keep)
    else:
        def mean(a):
            return np.asarray(a, dtype=np.float32).reshape(h // factor, factor, w // factor,
                                                           factor).mean(axis=(1, 3))
        coarse = mean(z)
        km_rows = km_x.reshape(h // factor, factor).mean(axis=1) * factor
        held = None if keep is None else mean(keep) > 0
        packed = world_pack(coarse, km_rows, km_y, keep=held)
        packed["height"] = packed["height"] - coarse
        box, size = (0.0, 0.0, w / factor, h / factor), (w, h)
        up = {name: sample_continuous(field, box, size) for name, field in packed.items()}
        carved = np.where(z > 15.0, np.maximum(z + up["height"], 15.0), z)
        fields = {"height": carved.astype(np.float32), "curv": up["curv"], "deep": up["deep"]}
    fields["exaggeration"] = world_exaggeration(km_y)
    return fields


def _world_slopes(grid, elev) -> Tuple[np.ndarray, np.ndarray]:
    """East and south slopes (metres a metre) on a World map grid or tile:
    a tile's own (``terrain_slopes``, the rise toward the east and toward
    the south, as world/render.py's hillshade reads them), or the grid's."""
    slopes = getattr(grid, "terrain_slopes", None)
    if slopes is not None:
        east, south = slopes
        return np.asarray(east, dtype=np.float32), np.asarray(south, dtype=np.float32)
    elev = np.asarray(elev, dtype=np.float32)
    dlon = np.broadcast_to(grid.dlon_km, np.shape(elev))
    east = (np.roll(elev, -1, 1) - np.roll(elev, 1, 1)) / (2 * dlon * 1000.0)
    # roll_y(a, -1) brings the southern neighbour, on the grid's own pole rule.
    south = (grid.roll_y(elev, -1) - grid.roll_y(elev, 1)) / (2 * grid.dlat_km * 1000.0)
    return east.astype(np.float32), south.astype(np.float32)


def paint_world(rgb: np.ndarray, grid, cfg, elev: np.ndarray, land: np.ndarray, *,
                sea_relief: float, shallows: str, sea_stops, curvature, neighbour_sum,
                neighbour_any, atlas: Optional[Mapping] = None) -> np.ndarray:
    """Light, rock, halo and deep floor on a World map sheet or tile in this
    look (``rgb`` changed in place). Returns the sea-cliff weight of every
    cell, for the coast's ink. ``curvature``, ``neighbour_sum`` and
    ``neighbour_any`` are world/render.py's, so the poles and the date line
    are read as every other look reads them.

    ``atlas`` holds the World's own fields at these pixels
    (:func:`world_pack`, read by the caller): ``height`` (the carved
    surface the light reads, where the grid has no ``terrain_slopes`` of
    its own), ``curv``, ``deep`` and ``exaggeration``. Without it the
    light reads ``elev`` and the valleys and the deep floor are worked on
    the pixels given."""
    from .map_appearance import ramp
    elev = np.asarray(elev, dtype=np.float32)
    if atlas is not None:
        relief = np.asarray(atlas.get("height", elev), dtype=np.float32)
        exaggeration = float(atlas["exaggeration"])
    else:
        relief = elev
        exaggeration = float(cfg.hillshade_exaggeration) * 1.4
    east, south = _world_slopes(grid, relief)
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
    if atlas is not None:
        below = np.asarray(atlas["curv"], dtype=np.float32)
    else:
        below = -np.asarray(curvature(grid, elev, 2), dtype=np.float32)
    valley = np.where(land, np.clip(below / 60.0, 0.0, 1.0) * VALLEY_MIX * _smooth(elev, 300.0, 1200.0), 0.0)
    rgb *= (1.0 - valley)[..., None]
    rgb += valley[..., None] * INDIGO
    # The rock's grain, from the ground's own curvature (on a sheet worked
    # without the World's fields; with them the carving draws the grain).
    if atlas is None:
        grain = np.tanh(np.asarray(curvature(grid, relief, 1), dtype=np.float32) / 180.0) * 0.07
        rgb *= (1.0 + np.where(land, grain, sea_relief * grain * 0.4))[..., None]
    slope = np.hypot(east, south)
    if atlas is not None:
        # Rock and cliffs where the slope reads as steep in this light: a
        # coarse cell's slope is gentler than the ground's.
        slope = slope * np.float32(exaggeration / EXAGGERATION)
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
        if atlas is not None:
            deep = np.where(sea, np.asarray(atlas["deep"], dtype=np.float32), 0.0)
        else:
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
