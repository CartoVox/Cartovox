"""The sea floor finer than a cell, for maps drawn closer than the world's grid.

Zoomed in, the World map's sea was the saved bathymetry read up through a
smooth sampler: a shelf faded into the deep over a cell or two, a ridge was a
soft swell and an abyssal plain a flat wash, the grid magnified. This module
draws what a cell of sea floor cannot hold, each feature where the saved
floor says it belongs:

* **Shelf breaks.** Where the floor round a point falls from shelf depths to
  the deep, the drawn floor keeps the shelf and bends sharply at its edge
  (``shelf``): the slope steepens below a break that wanders along the
  shelf, rather than one ramp from the coast to the abyss.
* **Canyons.** Grooves cut down the continental slope, running down its fall
  (``streaks``), and a canyon from the mouth of each large river, traced down
  the saved floor from the coast (``canyon_paths``).
* **Ridge fabric and abyssal hills.** Long low hills along the contours
  over the deep floor, as the abyssal hills the ridges raise lie, strongest
  on the spreading ridges themselves.
* **Seamounts.** Sparse cones, more of them over the world's igneous
  provinces.

None of it contradicts the simulation. Every feature is held within the
bounds of the saved floor round each point (``_bounds``: the least and the
most of the 3 x 3 cells about it, softened, never past the 5 x 5): a canyon
cuts at most to the deepest saved cell near it, a seamount rises at most to
the shallowest, and no point of the sea is drawn above the sea floor's own
highest cell, so no land appears. Each feature fades in only once it spans a few pixels, so the
whole world's fit is drawn as before. It is shading and colour only: no
saved field changes, and every reading still uses the saved cells.

The features are laid on the world's own cells (``gx``, ``gy``: a cell's
centre at a whole number, ``columns`` round), so tiles, sharpened windows and
the antimeridian meet.
"""

from __future__ import annotations

import math
from typing import List, Optional, Tuple

import numpy as np

from . import relief_detail
from .coastline import _lattice_hash, _smooth

#: The salt of every feature: one for every map, so tiles and windows agree.
SALT = 0x5EAF1
#: Pixels a feature must span on screen before it shows, and over how many
#: more it fades in.
MIN_PX = 3.0
FADE_PX = 4.0

#: The shelf's edge (``shelf``): the depth of its brink (metres, and by how
#: much of it the brink wanders), and how far down the drop to the deep the
#: shelf holds (a share of it, and its wander along the coast). The break
#: shows where the floor round a point reaches from above SHELF_TOP_M to
#: below SHELF_FOOT_M.
SHELF_BREAK_M = -170.0
SHELF_WANDER = 0.3
SHELF_REACH = 0.35
SHELF_REACH_WANDER = 0.15
SHELF_TOP_M = -400.0
SHELF_FOOT_M = -900.0

#: The streaks' octaves: across-slope lattice points a cell, each half the
#: one before, and how far each is drawn out along its bearing.
STREAK_OCTAVES = (0.75, 1.5, 3.0, 6.0)
STREAK_PERSISTENCE = 0.6
STREAK_STRETCH = 3.5
#: The four bearings the streaks are laid on (radians), none along the
#: grid's rows or columns (drawn along them, a lineation read as a ruled
#: line); a point's own bearing blends the two either side of it.
BEARINGS = tuple(math.pi / 8.0 + k * math.pi / 4.0 for k in range(4))
#: How far (cells) the streaks' ground is warped before the noise is read,
#: and the warp's lattice points a cell, so no streak runs dead straight.
STREAK_WARP = 0.45
STREAK_WARP_FREQUENCY = 0.6

#: How much of the room below a point (to the deepest saved cell beside
#: it) the slope's grooves and a river's canyon may cut.
GULLY_SHARE = 0.45
CANYON_SHARE = 0.8
#: How much of the local relief (the envelope's span) the ridge fabric
#: and abyssal hills may move a point, either way.
FABRIC_SHARE = 0.35
#: How many times as tall the sea floor's finer features are lit as drawn:
#: the map's light weighs the sea's relief at under a third of the land's
#: (relief_light.SEA_CONTRAST), too little for a canyon or a seamount to
#: read. The saved floor beneath them is lit as it was.
LIGHT_GAIN = 2.5
#: How much of the room above a point (to the shallowest saved cell beside
#: it) a seamount may rise.
SEAMOUNT_SHARE = 0.85

#: Seamounts: lattice points a cell, the share of points with one (more
#: over igneous provinces), and their radius in cells.
SEAMOUNT_FREQUENCY = 0.5
SEAMOUNT_CHANCE = 0.10
SEAMOUNT_IGNEOUS = 0.55
SEAMOUNT_RADIUS = (0.12, 0.42)

#: How far the floor is smoothed (cells) before its fall is read for the
#: streaks' bearing.
BEARING_CELLS = 1.5
#: River canyons: the share of the coast's largest drainage a mouth needs,
#: the most traced, how many cells each runs at most, the least fall (m) a
#: step must take, the depth it stops at, and the width (cells) of the
#: smallest and the largest.
CANYON_DRAINAGE_SHARE = 0.04
CANYON_MOST = 240
CANYON_STEPS = 9
CANYON_STEP_FALL_M = 15.0
#: Level cells a canyon may cross on the shelf before its floor falls again.
CANYON_LEVEL_STEPS = 4
CANYON_FLOOR_M = -4200.0
CANYON_WIDTH = (0.07, 0.16)
#: How far (cells) a canyon wanders off its traced line.
CANYON_WANDER = 0.12


def _fade(step_px: float) -> float:
    return float(np.clip((float(step_px) - MIN_PX) / FADE_PX, 0.0, 1.0))


def soft_shallows_depth(depth, floor: float, cell_px: float):
    """Compress the shallow range as the shelf resolves into several pixels.

    Keep the soft look's dark coast and deep colours. A hard clamp makes
    the whole shelf the same colour, regardless of the saved depths.
    """
    clipped = np.minimum(depth, -floor)
    strength = _fade(cell_px)
    if not strength:
        return clipped
    above_floor = np.maximum(depth + floor, 0.0) / floor
    return clipped + (0.32 * floor * strength) * above_floor**2


def soft_shallows_light(strength: float, cell_px: float) -> float:
    """Keep more of the floor's own directional contrast when it resolves."""
    return strength * (1.0 + _fade(cell_px))


def shows(cell_px: float) -> bool:
    """Whether any feature shows at ``cell_px`` pixels a cell."""
    return float(cell_px) / min(STREAK_OCTAVES) > MIN_PX or _fade(cell_px) > 0.0


def lit(z, drawn, cell_px: float) -> np.ndarray:
    """The heights the map's light reads for the sea floor ``drawn`` over
    ``z``: its finer features LIGHT_GAIN times as tall, fading in with
    them, so the whole world's fit is lit as before."""
    gain = np.float32((LIGHT_GAIN - 1.0) * _fade(cell_px))
    drawn = np.asarray(drawn, dtype=np.float32)
    return drawn + gain * (drawn - np.asarray(z, dtype=np.float32))


def _ramp(edge0: float, edge1: float, x) -> np.ndarray:
    """0 at ``edge0``, 1 at ``edge1``, smooth between (either order)."""
    t = np.clip((np.asarray(x, dtype=np.float32) - edge0) / (edge1 - edge0), 0.0, 1.0)
    return t * t * (3.0 - 2.0 * t)


def _bilinear(fields, x, y, wrap: bool):
    """Each of ``fields`` (one grid's) read bilinearly at cell positions
    ``x``, ``y`` (a centre at a whole number), the weights found once;
    columns wrap with ``wrap``, edges hold otherwise."""
    rows, columns = fields[0].shape
    x = np.asarray(x, dtype=np.float64)
    y = np.clip(np.asarray(y, dtype=np.float64), 0.0, rows - 1.0)
    if not wrap:
        x = np.clip(x, 0.0, columns - 1.0)
    x0, y0 = np.floor(x), np.floor(y)
    fx, fy = (x - x0).astype(np.float32), (y - y0).astype(np.float32)
    x0, y0 = x0.astype(np.int64), y0.astype(np.int64)
    if wrap:
        x0, x1 = x0 % columns, (x0 + 1) % columns
    else:
        x1 = np.minimum(x0 + 1, columns - 1)
    y1 = np.minimum(y0 + 1, rows - 1)
    corners = (y0 * columns + x0, y0 * columns + x1, y1 * columns + x0, y1 * columns + x1)
    out = []
    for field in fields:
        flat = np.asarray(field, dtype=np.float32).ravel()
        a, b, c, d = (np.take(flat, index) for index in corners)
        top = a + (b - a) * fx
        out.append(top + (c + (d - c) * fx - top) * fy)
    return out


#: How far (cells) the floor's bounds are softened, so a canyon's depth or a
#: seamount's height does not step at every cell's edge.
BOUNDS_SOFTENING_CELLS = 0.6


def _bounds(floor: np.ndarray, wrap: bool):
    """The least and the most the drawn floor may reach at each cell: the
    3 x 3 envelope of the saved floor (relief_detail ``envelope``)
    softened, and never past the 5 x 5 envelope, so the drawn floor stays
    within the saved cells two round each point. Read unsoftened, the
    3 x 3 bounds stepped at every cell edge, and a canyon's depth with them:
    a trench wall drew as a staircase of cells."""
    low, high = relief_detail.envelope(floor, wrap=wrap)
    wide_low = relief_detail.envelope(low, wrap=wrap)[0]
    wide_high = relief_detail.envelope(high, wrap=wrap)[1]
    low = np.maximum(_smooth(low, BOUNDS_SOFTENING_CELLS, wrap), wide_low)
    high = np.minimum(_smooth(high, BOUNDS_SOFTENING_CELLS, wrap), wide_high)
    return low.astype(np.float32), high.astype(np.float32)


class Floor:
    """The saved sea floor's bounds, fall and features on a grid of cells:
    the world's (``wrap``), or a window's parent cells, whose first cell is
    world cell ``origin`` (column, row)."""

    def __init__(self, sea_floor, sea, *, columns: Optional[int] = None, wrap: bool = True,
                 origin: Tuple[float, float] = (0.0, 0.0), drainage=None, ridge=None,
                 igneous=None):
        floor = np.asarray(sea_floor, dtype=np.float32)
        sea = np.asarray(sea, dtype=bool)
        self.wrap = bool(wrap)
        self.origin = (float(origin[0]), float(origin[1]))
        self.columns = int(columns or floor.shape[1])
        self.low, self.high = _bounds(floor, self.wrap)
        # Never above the sea floor's own highest cell: no land is drawn.
        top = float(floor[sea].max()) if sea.any() else 0.0
        np.minimum(self.high, top, out=self.high)
        np.minimum(self.low, top, out=self.low)
        broad = _smooth(floor, BEARING_CELLS, self.wrap)
        if self.wrap:
            east = (np.roll(broad, -1, 1) - np.roll(broad, 1, 1)) * 0.5
        else:
            padded = np.pad(broad, ((0, 0), (1, 1)), mode="edge")
            east = (padded[:, 2:] - padded[:, :-2]) * 0.5
        rows = np.pad(broad, ((1, 1), (0, 0)), mode="edge")
        south = (rows[2:] - rows[:-2]) * 0.5
        # Downhill, as a unit vector; a level floor faces east.
        size = np.hypot(east, south)
        level = size < 1e-3
        self.fall_x = np.where(level, 1.0, -east / np.maximum(size, 1e-3)).astype(np.float32)
        self.fall_y = np.where(level, 0.0, -south / np.maximum(size, 1e-3)).astype(np.float32)
        self.ridge = None
        if ridge is not None and np.any(ridge):
            line = np.asarray(ridge, dtype=np.float32) * sea
            # A one-cell line smoothed peaks near a third: read back to one.
            self.ridge = np.clip(_smooth(line, 1.2, self.wrap) * 3.0, 0.0, 1.0)
        self.igneous = (None if igneous is None else
                        np.clip(_smooth(np.where(sea, igneous, 0.0).astype(np.float32),
                                        1.0, self.wrap), 0.0, 1.0))
        self.canyons = ([] if drainage is None else
                        canyon_paths(floor, sea, drainage, wrap=self.wrap, origin=self.origin))

    def at(self, field, gx, gy):
        """``field`` (on this grid), or each of a tuple of them, at world
        cell positions ``gx``, ``gy``."""
        fields = field if isinstance(field, tuple) else (field,)
        x = np.asarray(gx, dtype=np.float64) - self.origin[0]
        y = np.asarray(gy, dtype=np.float64) - self.origin[1]
        if self.wrap:
            x = np.mod(x, fields[0].shape[1])
        out = _bilinear(fields, x, y, self.wrap)
        return tuple(out) if isinstance(field, tuple) else out[0]


def canyon_paths(floor, sea, drainage, *, wrap: bool = True,
                 origin: Tuple[float, float] = (0.0, 0.0)) -> List[dict]:
    """A canyon from the mouth of each large river: from the coast cell its
    water reaches the sea at, down the saved floor's steepest fall, a few
    cells out or to the abyss. Each is its points (world cells, unwrapped
    along its length), its width (cells) and its bounding box."""
    floor = np.asarray(floor, dtype=np.float32)
    sea = np.asarray(sea, dtype=bool)
    drainage = np.nan_to_num(np.asarray(drainage, dtype=np.float32))
    rows, columns = floor.shape
    land = ~sea

    def shifted(mask, dy, dx):
        out = np.roll(mask, (dy, dx), (0, 1)) if wrap else _shift(mask, dy, dx)
        if dy > 0:
            out[:dy] = False
        elif dy < 0:
            out[dy:] = False
        return out
    beside_sea = np.zeros_like(land)
    for dy, dx in ((1, 0), (-1, 0), (0, 1), (0, -1)):
        beside_sea |= shifted(sea, dy, dx)
    mouths = land & beside_sea & (drainage > 0)
    if not mouths.any():
        return []
    least = float(drainage[mouths].max()) * CANYON_DRAINAGE_SHARE
    found = np.argwhere(mouths & (drainage >= least))
    order = np.argsort(-drainage[found[:, 0], found[:, 1]])[:CANYON_MOST]
    largest = math.log1p(float(drainage[mouths].max()))
    compass = ((-1, 0), (1, 0), (0, -1), (0, 1), (-1, -1), (-1, 1), (1, -1), (1, 1))
    out = []
    for r, c in found[order]:
        r, c = int(r), int(c)
        start = None
        for dy, dx in compass[:4]:
            rr, cc = r + dy, c + dx
            if not 0 <= rr < rows:
                continue
            if not wrap and not 0 <= cc < columns:
                continue
            if sea[rr, cc % columns] and (start is None or floor[rr, cc % columns] < start[2]):
                start = (rr, cc, float(floor[rr, cc % columns]))
        if start is None:
            continue
        points = [(c + 0.5 * (start[1] - c), r + 0.5 * (start[0] - r)), (start[1], start[0])]
        y, x, z = start
        heading = (start[0] - r, start[1] - c)
        level = 0
        for _ in range(CANYON_STEPS):
            best = None
            for dy, dx in compass:
                yy, xx = y + dy, x + dx
                if not 0 <= yy < rows or (not wrap and not 0 <= xx < columns):
                    continue
                if not sea[yy, xx % columns]:
                    continue
                fall = (z - float(floor[yy, xx % columns])) / math.hypot(dy, dx)
                if fall >= CANYON_STEP_FALL_M and (best is None or fall > best[0]):
                    best = (fall, yy, xx)
            if best is None:
                # Across a level shelf it runs on as it was heading, a few
                # cells at most, as a canyon crosses the shelf to its edge.
                yy, xx = y + heading[0], x + heading[1]
                if (level >= CANYON_LEVEL_STEPS or not 0 <= yy < rows
                        or (not wrap and not 0 <= xx < columns) or not sea[yy, xx % columns]
                        or float(floor[yy, xx % columns]) > z + CANYON_STEP_FALL_M):
                    break
                level += 1
                best = (0.0, yy, xx)
            else:
                level = 0
            _, yy, xx = best
            heading = (yy - y, xx - x)
            y, x = yy, xx
            z = float(floor[y, x % columns])
            points.append((x, y))
            if z <= CANYON_FLOOR_M:
                break
        # Its last level steps lead nowhere deeper: they are not canyon.
        if level:
            points = points[:-level]
        if len(points) < 4:
            continue
        line = np.asarray(points, dtype=np.float64)
        # Corners cut twice (Chaikin), so the canyon curves, not steps.
        for _ in range(2):
            a, b = line[:-1], line[1:]
            cut = np.empty((len(a) * 2, 2))
            cut[0::2], cut[1::2] = 0.75 * a + 0.25 * b, 0.25 * a + 0.75 * b
            line = np.vstack([line[:1], cut, line[-1:]])
        line += np.asarray(origin, dtype=np.float64)
        strength = math.log1p(float(drainage[r, c])) / max(largest, 1e-6)
        width = CANYON_WIDTH[0] + (CANYON_WIDTH[1] - CANYON_WIDTH[0]) * strength
        out.append({"points": line, "width": float(width),
                    "length": float(np.hypot(*np.diff(line, axis=0).T).sum()),
                    "box": (*(line.min(axis=0) - width * 3 - CANYON_WANDER),
                            *(line.max(axis=0) + width * 3 + CANYON_WANDER))})
    return out


def _shift(mask, dy, dx):
    """``mask`` moved ``dy`` rows and ``dx`` columns, nothing carried round."""
    out = np.zeros_like(mask)
    rows, columns = mask.shape
    src_r = slice(max(0, -dy), rows - max(0, dy))
    dst_r = slice(max(0, dy), rows - max(0, -dy))
    src_c = slice(max(0, -dx), columns - max(0, dx))
    dst_c = slice(max(0, dx), columns - max(0, -dx))
    out[dst_r, dst_c] = mask[src_r, src_c]
    return out


def _seamless(noise, gx, gy, columns: int, band: float = 4.0) -> np.ndarray:
    """``noise(x, y)`` at world column ``gx`` taken round the world, blended
    over its last ``band`` columns into its values a world earlier, so a
    lattice that does not wrap still meets itself at the antimeridian."""
    # Most tiles lie inside the world's own columns, and a remainder a pixel
    # costs as much as the noise.
    inside = gx.size and float(gx.min()) >= 0 and float(gx.max()) < columns
    x = gx if inside else np.mod(gx, columns)
    value = noise(x, gy)
    near = x > columns - band
    if np.any(near):
        blend = _ramp(columns - band, columns, x[near])
        value[near] = value[near] * (1.0 - blend) + noise(x[near] - columns, gy[near]) * blend
    return value


def _step(step_px: float) -> int:
    """Pixels between the samples a noise of lattice step ``step_px`` pixels
    is laid at: SAMPLES_A_STEP samples a step, a power of two up to eight,
    so a tile's samples fall on the same pixels as its neighbours'."""
    ratio = float(step_px) / SAMPLES_A_STEP
    return 1 if ratio < 2.0 else 1 << min(3, int(math.log2(ratio)))


#: Pixels beyond its edges a grid's coordinates are carried for the samples
#: ``_laid`` reads up from: three samples and a phase at the widest step.
REACH_PX = 32


def _phase(origin, step: int):
    """How far before a grid's first pixel (rows, columns) its first sample
    every ``step`` pixels lies, so the samples fall on the pixels every grid
    on the same pixels shares: ``origin`` is the grid's first pixel's place
    among them (``_origin``)."""
    return (int(origin[0]) % step, int(origin[1]) % step)


def _origin(gx, gy, cell_px: float):
    """A grid's first pixel's place (row, column) among the pixels of the
    whole world drawn ``cell_px`` a cell: neighbouring tiles, and the parts
    of a plate, count alike."""
    return (int(math.floor(float(gy[0, 0]) * cell_px + 1e-6)),
            int(math.floor(float(gx[0, 0]) * cell_px + 1e-6)))


def _regrid(values, step: int, shape, *, to_step: int = 1, to_margin: int = 0,
            phase=(0, 0), to_phase=(0, 0), smooth: bool = True) -> np.ndarray:
    """``values`` laid every ``step`` pixels from three samples and
    ``phase`` pixels before the first pixel (``_samples``) read up onto a
    grid every ``to_step`` pixels from ``to_margin`` samples and
    ``to_phase`` pixels before it, ``shape`` samples (rows, columns);
    bicubic (``smooth``) or bilinear."""
    from PIL import Image
    rows, cols = shape
    ratio = to_step / step
    # Output sample q is pixel (q - to_margin) to_step - to_phase, and input
    # sample j pixel (j - 3) step - phase.
    first = [(3.0 * step + phase[i] - to_margin * to_step - to_phase[i]) / step
             + 0.5 - 0.5 * ratio for i in (0, 1)]
    box = (first[1], first[0], first[1] + cols * ratio, first[0] + rows * ratio)
    method = Image.Resampling.BICUBIC if smooth else Image.Resampling.BILINEAR
    return np.asarray(Image.fromarray(np.asarray(values, dtype=np.float32), mode="F")
                      .resize((cols, rows), method, box=box), dtype=np.float32)


def _laid(read, x, y, step: int, *, smooth: bool = True, beyond=None, origin=(0, 0)):
    """``read(x, y)`` (one array, or a tuple of them) at every pixel of the
    grids ``x``, ``y``, taken every ``step`` pixels and read up between,
    bicubic (``smooth``) or bilinear. The samples fall on the pixels every
    grid with the same ``origin`` frame shares (``_origin``) and reach three
    beyond the grid's edges, so a tile's edge reads as its neighbour's does:
    on ``beyond``, the grids' coordinates carried REACH_PX pixels past every
    edge, when given, or the grids' own carried straight on."""
    if step <= 1 or min(x.shape) < 2:
        return read(x, y)
    phase = _phase(origin, step)
    values = read(*_samples(x, y, step, beyond, phase))
    if isinstance(values, tuple):
        return tuple(_regrid(v, step, x.shape, phase=phase, smooth=smooth) for v in values)
    return _regrid(values, step, x.shape, phase=phase, smooth=smooth)


def _samples(x, y, step: int, beyond=None, phase=(0, 0)):
    """The coordinates ``_laid`` reads at: every ``step`` pixels of the grids
    ``x``, ``y`` from three samples and ``phase`` pixels before their first
    pixel, on ``beyond`` (the grids carried REACH_PX pixels past every edge)
    or the grids' own carried straight on."""
    before = (3 * step + phase[0], 3 * step + phase[1])
    if beyond is None:
        widths = ((before[0], 4 * step), (before[1], 4 * step))
        return tuple(np.pad(a, widths, mode="reflect", reflect_type="odd")[::step, ::step]
                     for a in (x, y))
    return tuple(a[REACH_PX - before[0]::step, REACH_PX - before[1]::step] for a in beyond)


#: Samples a cell a canyon's distance from its line is kept at.
CANYON_SAMPLES = 8


def _canyon_reach(canyon: dict, x, y):
    """The distance (cells) from points ``x``, ``y`` to the canyon's line,
    and how far along it (cells) the nearest point lies, read from a raster
    over its box kept on the canyon (made on first use)."""
    if "reach" not in canyon:
        points = canyon["points"]
        x0, y0, x1, y1 = canyon["box"]
        gx, gy = np.meshgrid(np.arange(x0, x1 + 1.0 / CANYON_SAMPLES, 1.0 / CANYON_SAMPLES),
                             np.arange(y0, y1 + 1.0 / CANYON_SAMPLES, 1.0 / CANYON_SAMPLES))
        lengths = np.hypot(*np.diff(points, axis=0).T)
        run = np.concatenate([[0.0], np.cumsum(lengths)])
        best = np.full(gx.shape, np.inf)
        along = np.zeros(gx.shape)
        for i in range(len(points) - 1):
            (ax, ay), (bx, by) = points[i], points[i + 1]
            seg = max(lengths[i], 1e-9)
            t = np.clip(((gx - ax) * (bx - ax) + (gy - ay) * (by - ay)) / (seg * seg), 0.0, 1.0)
            d = np.hypot(gx - (ax + t * (bx - ax)), gy - (ay + t * (by - ay)))
            closer = d < best
            best = np.where(closer, d, best)
            along = np.where(closer, run[i] + t * seg, along)
        canyon["reach"] = (best.astype(np.float32), along.astype(np.float32))
    x0, y0 = canyon["box"][:2]
    distance, along = _bilinear(canyon["reach"], (np.asarray(x) - x0) * CANYON_SAMPLES,
                                (np.asarray(y) - y0) * CANYON_SAMPLES, False)
    return distance, along


#: Samples a lattice step the streaks' noise is laid at, at the least: a
#: coarse octave is laid every few pixels and read up between (``_laid``).
SAMPLES_A_STEP = 2.5


def streaks(gx, gy, columns: int, cell_px: float, bearing_x, bearing_y, *,
            salt: int = SALT, where=None, origin=None, min_step: int = 1):
    """Grooves running down each point's bearing (0 to 1, deepest on their
    lines) and lineations across it (-1 to 1, crests on theirs), or None
    when no octave shows. The noise is fractal, drawn out along four fixed
    bearings, so it is laid on the world alike in every tile; each point
    takes the two fixed bearings either side of its own, and the grooves and
    crests are where that bearing's noise crosses zero, so they branch and
    wander as gullies do. ``where`` (pixels) limits the work to the pixels
    that use it; the others read 0. An optional power-of-two minimum stride
    on regular pixel grids reduces noise sampling for large sheet exports."""
    gx = np.asarray(gx, dtype=np.float64)
    gy = np.broadcast_to(np.asarray(gy, dtype=np.float64), gx.shape)
    grid = gx.ndim == 2
    wanted = np.ones(gx.shape, dtype=bool) if where is None else np.asarray(where, dtype=bool)
    if grid and origin is None:
        origin = _origin(gx, gy, cell_px)
    octaves = []
    for octave, frequency in enumerate(STREAK_OCTAVES):
        step_px = float(cell_px) / frequency
        fade = _fade(step_px)
        if fade > 0.0:
            step = max(min_step, _step(step_px)) if grid else 1
            octaves.append((octave, frequency, STREAK_PERSISTENCE ** octave * fade, step))
    if not octaves:
        return None
    # The fractal's spread kept whatever octaves show.
    spread = np.float32(1.0 / (0.7 * math.sqrt(sum(w * w for _, _, w, _ in octaves))))
    angle = np.arctan2(np.asarray(bearing_y, dtype=np.float64),
                       np.asarray(bearing_x, dtype=np.float64))
    grooves = np.zeros(gx.shape, dtype=np.float32)
    lines = np.zeros(gx.shape, dtype=np.float32)
    # The ground warped, so the streaks curve as the floor's do: on a grid,
    # warped REACH_PX pixels past its edges too, where its samples reach.
    wide_x, wide_y = gx, gy
    if grid:
        wide_x, wide_y = (np.pad(a, REACH_PX, mode="reflect", reflect_type="odd")
                          for a in (gx, gy))
    warp = []
    for index in (0, 1):
        def bend(px, py, index=index):
            return relief_detail._octave(np.mod(px, columns), py, columns,
                                         STREAK_WARP_FREQUENCY, int(salt) * 37 + index)
        step = _step(float(cell_px) / STREAK_WARP_FREQUENCY) if grid else 1
        warp.append(STREAK_WARP * (_laid(bend, wide_x, wide_y, step,
                                         origin=(origin[0] - REACH_PX, origin[1] - REACH_PX))
                                   if grid else bend(gx, gy)))
    wide_x, wide_y = wide_x + warp[0], wide_y + warp[1]
    if grid:
        gx, gy = (a[REACH_PX:-REACH_PX, REACH_PX:-REACH_PX] for a in (wide_x, wide_y))
    else:
        gx, gy = wide_x, wide_y
    for k, theta in enumerate(BEARINGS):
        along = np.cos(2.0 * (angle - theta)).astype(np.float32)
        # The grooves' share runs with the bearing, the lineations' a
        # quarter turn across it; each set sums to one.
        groove_share = np.where(along > 0.0, along * along, 0.0)
        line_share = np.where(along < 0.0, along * along, 0.0)
        used = wanted & (along != 0.0)
        if grid:
            # Only the rows and columns about the pixels that use it.
            rows, cols = np.flatnonzero(used.any(axis=1)), np.flatnonzero(used.any(axis=0))
            if not rows.size:
                continue
            r0, c0 = rows[0], cols[0]
            block = (slice(r0, rows[-1] + 1), slice(c0, cols[-1] + 1))
            here = (origin[0] + r0, origin[1] + c0)
        elif not used.any():
            continue
        else:
            block = used
        cos, sin = math.cos(theta), math.sin(theta)
        x, y = gx[block], gy[block]
        beyond = None
        if grid:
            reach = (slice(block[0].start, block[0].stop + 2 * REACH_PX),
                     slice(block[1].start, block[1].stop + 2 * REACH_PX))
            beyond = (wide_x[reach], wide_y[reach])
        # The octaves summed on the finest one's samples, then read up to
        # the pixels once.
        finest = min(step for *_, step in octaves)
        # (Pixels themselves when the finest is laid at every pixel.)
        fine_phase, fine_margin = (0, 0), 0
        if grid and finest > 1 and min(x.shape) >= 2:
            fine_phase, fine_margin = _phase(here, finest), 3
            fine_x, fine_y = _samples(x, y, finest, beyond, fine_phase)
            shape = tuple(-(-size // finest) + 6 for size in x.shape)
            fine_x, fine_y = fine_x[:shape[0], :shape[1]], fine_y[:shape[0], :shape[1]]
        else:
            finest, fine_x, fine_y = 1, x, y
        n = np.zeros(fine_x.shape, dtype=np.float32)
        for octave, frequency, weight, step in octaves:
            key = int(salt) * 131 + octave * 7 + k

            def noise(px, py, key=key, frequency=frequency):
                # Across the bearing, and along it drawn out.
                across = -px * sin + py * cos
                along = (px * cos + py * sin) / STREAK_STRETCH
                return relief_detail._octave(across, along, 1 << 20, frequency, key)
            if step == finest or not (grid and min(x.shape) >= 2):
                laid = _seamless(noise, fine_x, fine_y, columns)
            else:
                phase = _phase(here, step)
                laid = _regrid(_seamless(noise, *_samples(x, y, step, beyond, phase), columns),
                               step, n.shape, to_step=finest, to_margin=fine_margin, phase=phase,
                               to_phase=fine_phase)
            n += np.float32(weight) * laid
        if finest > 1:
            n = _regrid(n, finest, x.shape, phase=fine_phase)
        n = np.abs(np.clip(n * spread, -1.0, 1.0))
        groove = 1.0 - n
        groove *= groove
        groove *= groove
        grooves[block] += groove_share[block] * groove
        lines[block] += line_share[block] * (1.0 - 2.0 * n)
    return grooves, np.clip(lines, -1.0, 1.0)


def seamounts(gx, gy, columns: int, cell_px: float, floor: Floor, *, salt: int = SALT):
    """Sparse cones, 0 to 1 at their summits, or None when too small to
    show. One may stand in each lattice cell, inside it, so a point reads
    its own cell's alone; more stand over the igneous provinces."""
    if _fade(SEAMOUNT_RADIUS[1] * 2.0 * float(cell_px)) <= 0.0:
        return None
    wrap = max(1, int(round(columns * SEAMOUNT_FREQUENCY)))
    step = columns / float(wrap)
    key = int(salt) * 29
    axes = _axes(gx, gy)
    if axes is not None:
        return _stamped_seamounts(axes, gx.shape, wrap, step, key, cell_px, floor)
    u = np.mod(np.asarray(gx, dtype=np.float64), columns) / step
    v = np.asarray(gy, dtype=np.float64) * SEAMOUNT_FREQUENCY
    iu, iv = np.floor(u).astype(np.int64), np.floor(v).astype(np.int64)
    u0, v0 = int(iu.min()), int(iv.min())
    width, height = int(iu.max()) - u0 + 1, int(iv.max()) - v0 + 1
    if width * height <= iu.size:
        # Each lattice cell the points span, drawn once and gathered.
        cell_u, cell_v = np.meshgrid(np.arange(u0, u0 + width), np.arange(v0, v0 + height))
        at = (iv - v0) * width + (iu - u0)
    else:
        cell_u, cell_v, at = iu, iv, None

    def lattice(index):
        return _lattice_hash(cell_u % wrap, cell_v, key + index) * 0.5 + 0.5

    def gather(value):
        return value if at is None else np.take(value.ravel(), at)
    # Held to the middle half of the cell, so a cone never leaves it.
    cell_jx, cell_jy = 0.25 + 0.5 * lattice(0), 0.25 + 0.5 * lattice(1)
    jx, jy = gather(cell_jx), gather(cell_jy)
    radius = SEAMOUNT_RADIUS[0] + (SEAMOUNT_RADIUS[1] - SEAMOUNT_RADIUS[0]) * gather(lattice(2))
    chance = np.float32(SEAMOUNT_CHANCE)
    if floor.igneous is not None:
        igneous = floor.at(floor.igneous, (cell_u + cell_jx) * step,
                           (cell_v + cell_jy) / SEAMOUNT_FREQUENCY)
        chance = chance + SEAMOUNT_IGNEOUS * gather(igneous)
    present = gather(lattice(3)) < chance
    dx = (u - iu - jx) * step
    dy = (v - iv - jy) / SEAMOUNT_FREQUENCY
    r = np.hypot(dx, dy) / radius
    fade = np.clip((radius * 2.0 * float(cell_px) - MIN_PX) / FADE_PX, 0.0, 1.0)
    cone = np.clip(1.0 - r, 0.0, 1.0) ** 1.6
    return np.where(present, cone * fade, 0.0).astype(np.float32)


def _axes(gx, gy):
    """The columns' and the rows' own positions when the grids are a plain
    mesh (every row alike, every column alike, both rising), as a tile's
    and a window's are; None otherwise (a projected tile's)."""
    gx, gy = np.asarray(gx), np.asarray(gy)
    if gx.ndim != 2 or min(gx.shape) < 2:
        return None
    xs, ys = gx[0], gy[:, 0]
    if not (np.array_equal(gx[-1], xs) and np.array_equal(gy[:, -1], ys)
            and np.all(np.diff(xs) > 0) and np.all(np.diff(ys) > 0)):
        return None
    return xs, ys


def _stamped_seamounts(axes, shape, wrap: int, step: float, key: int, cell_px: float,
                       floor: Floor) -> np.ndarray:
    """``seamounts`` on a plain mesh of pixels: each lattice cell's cone,
    if it has one, stamped on the pixels about it alone."""
    xs, ys = axes
    out = np.zeros(shape, dtype=np.float32)
    first_u, last_u = int(np.floor(xs[0] / step)), int(np.floor(xs[-1] / step))
    first_v = int(np.floor(ys[0] * SEAMOUNT_FREQUENCY))
    last_v = int(np.floor(ys[-1] * SEAMOUNT_FREQUENCY))
    cell_u, cell_v = np.meshgrid(np.arange(first_u, last_u + 1), np.arange(first_v, last_v + 1))

    def lattice(index):
        return _lattice_hash(cell_u % wrap, cell_v, key + index) * 0.5 + 0.5
    jx, jy = 0.25 + 0.5 * lattice(0), 0.25 + 0.5 * lattice(1)
    radius = SEAMOUNT_RADIUS[0] + (SEAMOUNT_RADIUS[1] - SEAMOUNT_RADIUS[0]) * lattice(2)
    centre_x, centre_y = (cell_u + jx) * step, (cell_v + jy) / SEAMOUNT_FREQUENCY
    chance = np.float32(SEAMOUNT_CHANCE)
    if floor.igneous is not None:
        chance = chance + SEAMOUNT_IGNEOUS * floor.at(floor.igneous, centre_x, centre_y)
    for i, j in zip(*np.nonzero(lattice(3) < chance)):
        cx, cy, r = float(centre_x[i, j]), float(centre_y[i, j]), float(radius[i, j])
        c0, c1 = np.searchsorted(xs, cx - r), np.searchsorted(xs, cx + r, side="right")
        r0, r1 = np.searchsorted(ys, cy - r), np.searchsorted(ys, cy + r, side="right")
        if c0 >= c1 or r0 >= r1:
            continue
        reach = np.hypot(xs[c0:c1][None, :] - cx, ys[r0:r1][:, None] - cy) / r
        fade = float(np.clip((r * 2.0 * float(cell_px) - MIN_PX) / FADE_PX, 0.0, 1.0))
        cone = np.clip(1.0 - reach, 0.0, 1.0) ** 1.6 * fade
        out[r0:r1, c0:c1] = np.maximum(out[r0:r1, c0:c1], cone)
    return out


def canyons(gx, gy, columns: int, cell_px: float, floor: Floor) -> Optional[np.ndarray]:
    """The river canyons' cut at each point, 0 to 1 (deepest on their
    line, fading in from the coast and out at their foot), or None."""
    if not floor.canyons:
        return None
    gx = np.asarray(gx, dtype=np.float64)
    gy = np.broadcast_to(np.asarray(gy, dtype=np.float64), gx.shape)
    axes = _axes(gx, gy)
    out = None
    shifts = (-columns, 0, columns) if floor.wrap else (0,)
    # The points' own box, so a canyon that cannot meet them costs nothing.
    left, right, top, bottom = gx.min(), gx.max(), gy.min(), gy.max()
    for canyon in floor.canyons:
        width = canyon["width"]
        fade = _fade(width * 4.0 * float(cell_px))
        if fade <= 0.0:
            continue
        x0, y0, x1, y1 = canyon["box"]
        if y1 < top or y0 > bottom:
            continue
        for shift in shifts:
            if x1 + shift < left or x0 + shift > right:
                continue
            if axes is not None:
                # On a plain mesh, the rows and columns of its box alone.
                xs, ys = axes
                c0, c1 = np.searchsorted(xs, [x0 + shift, x1 + shift])
                r0, r1 = np.searchsorted(ys, [y0, y1])
                if c0 >= c1 or r0 >= r1:
                    continue
                inside = (slice(r0, r1), slice(c0, c1))
            else:
                inside = (gx >= x0 + shift) & (gx <= x1 + shift) & (gy >= y0) & (gy <= y1)
                if not inside.any():
                    continue
            px, py = gx[inside] - shift, gy[inside]
            # The canyon wanders off its traced line.
            wander_x = relief_detail._octave(np.mod(px, columns), py, columns, 2.0, SALT * 53)
            wander_y = relief_detail._octave(np.mod(px, columns), py, columns, 2.0, SALT * 59)
            best, along = _canyon_reach(canyon, px + CANYON_WANDER * wander_x,
                                        py + CANYON_WANDER * wander_y)
            run = canyon["length"]
            # In from the coast over half a cell, out over its last cell.
            taper = _ramp(0.0, 0.5, along) * _ramp(run, run - 1.0, along)
            cut = np.clip(1.0 - best / width, 0.0, 1.0) ** 1.5 * taper * fade
            if out is None:
                out = np.zeros(gx.shape, dtype=np.float32)
            out[inside] = np.maximum(out[inside], cut)
    return out


#: Samples a cell the floor's own fields are read at, at the least, on a
#: grid of pixels; bilinear between (``_read``).
READ_SAMPLES_A_CELL = 4.0


def _read(floor: Floor, fields, gx, gy, cell_px: float):
    """``floor.at(fields, gx, gy)``, read every few pixels on a grid drawn
    many pixels a cell and laid bilinearly between, which keeps each read
    among the values about it."""
    if gx.ndim != 2:
        return floor.at(fields, gx, gy)
    step = _step(float(cell_px) / READ_SAMPLES_A_CELL * SAMPLES_A_STEP)
    return _laid(lambda x, y: floor.at(fields, x, y), gx, gy, step, smooth=False,
                 origin=_origin(gx, gy, cell_px))


def shelf(z, low, high, gx, gy, columns: int, fade: float) -> np.ndarray:
    """The floor bent at the shelf's edge: where the saved floor round a
    point reaches from the shelf to the deep, the shelf holds near its top
    part of the way down (SHELF_REACH of the drop, wandering along the
    coast) and the slope beyond steepens to reach the deepest cell, so the
    edge is a break, not one ramp from the coast to the abyss. Read through
    two straight pieces, the floor still falls seaward and never leaves
    [``low``, ``high``]."""
    span = high - low
    weight = (fade * _ramp(SHELF_TOP_M, SHELF_TOP_M * 0.5, high)
              * _ramp(SHELF_FOOT_M * 0.55, SHELF_FOOT_M, low))
    near = weight > 0.0
    z = np.array(z, dtype=np.float32)
    if not near.any():
        return z
    # A zoom tile usually covers one small, rectangular part of the shelf.
    # Read its repeated coordinates once per axis. Keep sparse/projected
    # samples on their original point list.
    rectangular = (gx.ndim == 2 and np.count_nonzero(near) > near.size // 2
                   and np.all(gx == gx[:1]) and np.all(gy == gy[:, :1]))
    if rectangular:
        x, y = np.mod(gx[:1], columns), gy[:, :1]
    else:
        x, y = np.mod(gx[near], columns), gy[near]
    wander = np.clip((relief_detail._octave(x, y, columns, 1.5, SALT * 17)
                      + 0.5 * relief_detail._octave(x, y, columns, 3.0, SALT * 19)) / 0.9,
                     -1.0, 1.0)
    if rectangular:
        wander = wander[near]
    top, span, here = high[near], span[near], z[near]
    reach = span * np.clip(SHELF_REACH + SHELF_REACH_WANDER * wander, 0.1, 0.6)
    # The shelf's own depth below the local top at its edge.
    brink = SHELF_BREAK_M * (1.0 + SHELF_WANDER * wander)
    edge = np.clip(top - brink, 0.0, reach)
    below_top = top - here
    bent = np.where(below_top < reach,
                    below_top * edge / np.maximum(reach, 1e-3),
                    edge + (below_top - reach) * (span - edge) / np.maximum(span - reach, 1e-3))
    z[near] = here + weight[near] * ((top - np.clip(bent, 0.0, span)) - here)
    return z


def lay(z, gx, gy, cell_px: float, floor: Floor, *, streak_step: int = 1) -> np.ndarray:
    """``z`` (sea floor heights at pixels, world cell positions ``gx``,
    ``gy``, drawn ``cell_px`` pixels a cell) with the floor's finer
    features, held within the envelope of the saved floor round each point
    (and ``z`` itself)."""
    z = np.asarray(z, dtype=np.float32)
    if not shows(cell_px):
        return z
    gx, gy = np.broadcast_arrays(np.asarray(gx, dtype=np.float64),
                                 np.asarray(gy, dtype=np.float64))
    columns = floor.columns
    fields = (floor.low, floor.high, floor.fall_x, floor.fall_y)
    if floor.ridge is not None:
        fields += (floor.ridge,)
    read = _read(floor, fields, gx, gy, cell_px)
    low, high = np.minimum(read[0], z), np.maximum(read[1], z)
    bearing_x, bearing_y = read[2], read[3]
    fade = _fade(cell_px)
    if fade > 0.0:
        z = shelf(z, low, high, gx, gy, columns, fade)
    span = high - low
    # Where each feature belongs, read from the saved floor: grooves on the
    # slope below the shelf, the hills' fabric on the deep floor,
    # most on a spreading ridge.
    slope = (_ramp(150.0, 1400.0, span) * _ramp(-60.0, -260.0, z)
             * _ramp(-5600.0, -4400.0, z))
    deep = _ramp(-1800.0, -3000.0, z)
    ridge = 0.0 if floor.ridge is None else read[4]
    fabric = np.clip(0.7 * deep * (1.0 - slope) + ridge, 0.0, 1.0)
    drawn = streaks(gx, gy, columns, cell_px, bearing_x, bearing_y,
                    where=(slope > 0.0) | (fabric > 0.0), min_step=streak_step)
    cut = np.zeros(z.shape, dtype=np.float32)
    if drawn is not None:
        grooves, lines = drawn
        z = relief_detail.add(z, lines * fabric, low, high, FABRIC_SHARE)
        cut = np.clip(grooves, 0.0, 1.0) * slope * GULLY_SHARE
    river = canyons(gx, gy, columns, cell_px, floor)
    if river is not None:
        cut = 1.0 - (1.0 - cut) * (1.0 - river * CANYON_SHARE)
    z = z - cut * np.maximum(z - low, 0.0)
    mounts = seamounts(gx, gy, columns, cell_px, floor)
    if mounts is not None:
        z = z + mounts * SEAMOUNT_SHARE * np.maximum(high - z, 0.0)
    return np.clip(z, low, high).astype(np.float32)


def draw(z, gx, gy, cell_px: float, floor: Floor, sea, *, streak_step: int = 1):
    """The sea floor ``z`` as drawn (``lay``) and as lit (``lit``), laid
    only over the rows and columns about the ``sea`` pixels: a tile or a
    plate that is mostly land pays for its sea alone."""
    z = np.asarray(z, dtype=np.float32)
    sea = np.asarray(sea, dtype=bool)
    if not shows(cell_px) or not sea.any():
        return z, z
    gx, gy = np.broadcast_arrays(np.asarray(gx, dtype=np.float64),
                                 np.asarray(gy, dtype=np.float64))
    block = slice(None)
    if z.ndim == 2:
        # Two pixels beyond, for the light's slopes at the coast.
        rows, cols = np.flatnonzero(sea.any(axis=1)), np.flatnonzero(sea.any(axis=0))
        block = (slice(max(rows[0] - 2, 0), rows[-1] + 3),
                 slice(max(cols[0] - 2, 0), cols[-1] + 3))
    drawn = z.copy()
    drawn[block] = lay(z[block], gx[block], gy[block], cell_px, floor,
                       streak_step=streak_step)
    return drawn, lit(z, drawn, cell_px)


def window_floor(result) -> Optional[Tuple[Floor, float, float]]:
    """The saved floor under a sharpened window (world/downscale.py), on
    the world's cells: each cell's mean of the window's fine cells, which
    the window keeps equal to the saved cell (``conservation``), with its
    sea, its rivers' mouths and its place on the world. With it, the
    window's own column and row 0 as world cells (``x0``, ``y0``, edges);
    None when the result does not say where it lies."""
    extent = result.get("extent")
    if extent is None or result.get("elevation") is None:
        return None
    # A part of a plate (downscale ``crop_result``) reads the whole window's
    # floor, so its edges are the whole plate's there.
    whole = result.get("whole") or result
    made = _whole_floor(whole)
    if made is None:
        return None
    scale = max(1, int(result.get("scale") or 1))
    rows, cols = np.shape(result["elevation"])
    north, south, west, east = (float(value) for value in extent)
    lon_step = (east - west) / cols * scale
    lat_step = (north - south) / rows * scale
    return made, (west + 180.0) / lon_step, (90.0 - north) / lat_step


def _whole_floor(result) -> Optional[Floor]:
    """``window_floor``'s Floor for a whole window."""
    extent = result.get("extent")
    elevation = result.get("elevation")
    from .map_tiles import _extend
    elevation = np.asarray(elevation, dtype=np.float64)
    land = np.asarray(result["land"], dtype=bool)
    scale = max(1, int(result.get("scale") or 1))
    rows, cols = elevation.shape
    north, south, west, east = (float(value) for value in extent)
    lon_step = (east - west) / cols * scale
    lat_step = (north - south) / rows * scale
    if lon_step <= 0 or lat_step <= 0:
        return None
    columns = int(round(360.0 / lon_step))
    x0, y0 = (west + 180.0) / lon_step, (90.0 - north) / lat_step
    # Each fine cell's world cell, counted from the window's first.
    cell_x = np.floor(x0 + (np.arange(cols) + 0.5) / scale).astype(np.int64)
    cell_y = np.floor(y0 + (np.arange(rows) + 0.5) / scale).astype(np.int64)
    across, down = int(cell_x[-1] - cell_x[0]) + 1, int(cell_y[-1] - cell_y[0]) + 1
    index = ((cell_y - cell_y[0])[:, None] * across + (cell_x - cell_x[0])[None, :]).ravel()
    count = np.bincount(index, minlength=across * down).astype(np.float64)
    count = np.maximum(count, 1.0)

    def mean(values):
        return (np.bincount(index, weights=np.ravel(values), minlength=across * down)
                / count).reshape(down, across)
    sea = mean(~land) >= 0.5
    floor = _extend(mean(elevation).astype(np.float32), sea, wrap=False)
    drainage = None
    flow = result.get("flow_accumulation_km2")
    if flow is not None:
        drainage = np.zeros(across * down)
        np.maximum.at(drainage, index, np.where(land, np.nan_to_num(np.asarray(flow)), 0.0).ravel())
        drainage = drainage.reshape(down, across)
    return Floor(floor, sea, columns=columns, wrap=False,
                 origin=(float(cell_x[0]), float(cell_y[0])), drainage=drainage)

