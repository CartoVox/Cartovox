"""The print traditions of four map looks, drawn on a Render Studio sheet.

The Woodcut, Watercolour, Portolan and Admiralty looks (world/map_appearance.py
MAP_STYLES, and the art directions of the same names in world/cartography.py)
each change more than a palette: a woodcut cuts its relief and its sea in
lines, a watercolour dries its washes with dark edges and granulates, a
portolan casts a web of rhumb lines and colours its shores red, and a chart
hachures its land and prints soundings over its sea. Render Studio's layers
(world/render_studio.py) call in here for those looks only; every other look
draws exactly as it did.

Everything is placed in whole-sheet pixel coordinates from the world's own
fields, never from what a tile happens to hold, so a sheet drawn in tiles
joins without a seam. Decoration is decoration: no figure here is invented --
a sounding is the saved sea floor under it, a hachure lies down the saved
ground's fall line.
"""
from __future__ import annotations

import math
from typing import Any, Dict, Tuple

import numpy as np
from PIL import Image, ImageDraw

#: Each look's rivers: how wide against the usual, and whether they are
#: cased. A woodcut's are fine cut lines that swell only towards the mouth.
RIVERS: Dict[str, Tuple[float, bool]] = {
    "woodcut": (0.4, False), "watercolour": (0.75, False),
    "portolan": (0.6, False), "admiralty": (0.7, False),
}

#: Each look's lettering faces, by the face the labels layer asks for: a
#: woodcut's names are woodtype capitals cut heavy (``display@800`` is the
#: display face at that weight, world/atlas.py ``_font``).
LETTER_FACES: Dict[str, Dict[str, str]] = {
    "woodcut": {"display": "display@800", "serif": "display@700", "italic": "display@600"},
}

#: The chart-makers' three rhumb inks: the eight principal winds black, the
#: half-winds green, the quarter-winds red (world/map_furniture.py's rose).
RHUMB_INKS = ((43, 33, 26), (52, 112, 70), (168, 50, 30))
#: A portolan's red, for its coloured shores.
PORTOLAN_RED = (178, 62, 40)


def look_of(plan: Any) -> str:
    """The sheet's map look."""
    return str((plan or {}).get("map_style") or "")


def river_profile(plan: Any) -> Tuple[float, bool]:
    """How wide the sheet's rivers are against the usual, and whether cased."""
    return RIVERS.get(look_of(plan), (1.0, True))


def letter_face(plan: Any, face: str) -> str:
    """The face a name is set in under this look."""
    return LETTER_FACES.get(look_of(plan), {}).get(face, face)


def _sheet_xy(window: Any) -> Tuple[np.ndarray, np.ndarray]:
    """Whole-sheet pixel coordinates of the tile's pixels, as broadcastable
    column and row vectors."""
    ox, oy = window.origin
    xs = np.arange(ox, ox + window.size[0], dtype=np.float64)[None, :]
    ys = np.arange(oy, oy + window.size[1], dtype=np.float64)[:, None]
    return xs, ys


def _factor(window: Any) -> float:
    """Sheet pixels per source cell across."""
    from .render_studio import sheet_factors
    return float(sheet_factors(window.plan)[0])


def shore_cells(source: Any) -> np.ndarray:
    """Each cell's signed distance from the coast in cells, positive on
    land; worked out once per world."""
    cached = getattr(source, "_print_shore", None)
    if cached is None:
        from .labels import depth_inside
        from .sea_basins import land_heights
        land = np.asarray(land_heights(source)) > 0.0
        cached = (depth_inside(land, border_is_outside=False)
                  - depth_inside(~land, border_is_outside=False)).astype(np.float32)
        source._print_shore = cached
    return cached


def shore_px(window: Any) -> np.ndarray:
    """Each pixel's signed distance from the coast in sheet pixels."""
    from .render_studio import sample_continuous
    return sample_continuous(shore_cells(window.source), window.box, window.size) * _factor(window)


def _grade_per_cell(source: Any, share: float) -> float:
    """A typical steep slope of the world's land, in metres a cell."""
    cache = getattr(source, "_print_grades", None)
    if cache is None:
        cache = source._print_grades = {}
    if share not in cache:
        elevation = np.asarray(source.elevation, dtype=np.float32)
        gy, gx = np.gradient(elevation)
        grade = np.hypot(gx, gy)[elevation > 0.0]
        cache[share] = float(np.percentile(grade, share)) if grade.size else 1.0
    return max(cache[share], 1e-3)


def _weight(window: Any) -> float:
    from .render_studio import stroke_weight
    return stroke_weight(window.plan["resolution"]["width"])


# ---------------------------------------------------------------------------
# Woodcut
# ---------------------------------------------------------------------------

#: The black a woodcut's relief is cut in.
ENGRAVING_INK = (30, 26, 22)

def engraved_relief(window: Any, shade: np.ndarray) -> np.ndarray:
    """A woodcut's relief as an RGBA layer: strokes along the contours that
    swell in the shadow and thin to nothing in the light, the crowded ones
    thinned out rather than closing up, and the deepest shadow crossed by
    level cuts. Multiplied over the ground like the hillshade it replaces."""
    unit = _weight(window)
    fx = _factor(window)
    # Contours a typical steep slope spaces about five strokes apart.
    interval = _grade_per_cell(window.source, 75) / fx * unit * 5.0
    f = window.surface.astype(np.float64) / max(interval, 1e-6)
    gy, gx = np.gradient(f)
    grad = np.hypot(gx, gy)
    dark = np.clip((0.66 - shade) / 0.3, 0.0, 1.0)
    spacing = 1.0 / np.maximum(grad, 1e-6)
    every = 2.0 ** np.clip(np.ceil(np.log2(unit * 2.6 / np.maximum(spacing, 1e-6))), 0, 3)
    level = np.rint(f)
    dist = np.where(np.mod(level, every) == 0, np.abs(f - level) / np.maximum(grad, 1e-6), np.inf)
    width = np.minimum(unit * (0.3 + 1.5 * dark), spacing * every * 0.4)
    feather = 0.6
    alpha = np.clip((width * 0.5 + feather - dist) / feather, 0.0, 1.0) * np.clip(dark * 2.5, 0.0, 1.0)
    _xs, ys = _sheet_xy(window)
    period = unit * 3.4
    cut = np.abs((ys / period) % 1.0 - 0.5) * period
    deep = np.clip((dark - 0.55) / 0.45, 0.0, 1.0)
    alpha = np.maximum(alpha, np.clip((unit * 1.1 * deep + feather - cut) / feather, 0.0, 1.0)
                       * (deep > 0))
    alpha = alpha * window.land
    out = np.empty(window.size[::-1] + (4,), dtype=np.uint8)
    out[..., :3] = ENGRAVING_INK
    out[..., 3] = np.clip(np.rint(alpha * 235.0), 0, 255).astype(np.uint8)
    return out


def engraved_sea(window: Any, rgb: np.ndarray, ink: Tuple[int, int, int]) -> np.ndarray:
    """A woodcut's sea: level lines cut across it, close and heavy inshore
    and opening to hairlines in the offing."""
    unit = _weight(window)
    _xs, ys = _sheet_xy(window)
    reach = np.maximum(-shore_px(window), 0.0)
    near = np.exp(-reach / (unit * 45.0))
    period = unit * 3.6
    width = unit * (0.3 + 0.95 * near)
    cut = np.abs((ys / period) % 1.0 - 0.5) * period
    alpha = np.clip((width * 0.5 + 0.6 - cut) / 0.6, 0.0, 1.0) * 0.6
    alpha = alpha * (~window.land)
    return rgb * (1.0 - alpha[..., None]) + np.asarray(ink, np.float64) * alpha[..., None]


# ---------------------------------------------------------------------------
# Admiralty chart
# ---------------------------------------------------------------------------

#: Depth contours a chart draws, in metres: the shoal lines close inshore
#: and the deep ones further out.
ISOBATHS = (-20.0, -50.0, -100.0, -200.0, -500.0, -1000.0, -2000.0, -4000.0)
CHART_BLUE = (60, 111, 147)
HACHURE_INK = (104, 82, 58)


def chart_isobaths(window: Any, rgb: np.ndarray) -> np.ndarray:
    """Depth contours over a chart's sea, the shoal ones firmer."""
    elevation = window.elevation.astype(np.float64)
    sea = ~window.land
    for index, depth in enumerate(ISOBATHS):
        f = elevation - depth
        gy, gx = np.gradient(f)
        dist = np.abs(f) / np.maximum(np.hypot(gx, gy), 1e-6)
        strength = 0.55 if index < 4 else 0.35
        alpha = np.clip((0.9 - dist) / 0.9, 0.0, 1.0) * strength * sea
        rgb = rgb * (1.0 - alpha[..., None]) + np.asarray(CHART_BLUE, np.float64) * alpha[..., None]
    return rgb


def _lattice(window: Any, step: float, seed: int, margin: float = 0.0):
    """Points of a jittered lattice over the whole sheet that fall in or
    near this tile, in sheet pixels: the same points whichever tile asks."""
    ox, oy = window.origin
    w, h = window.size
    i0 = int(math.floor((ox - margin) / step)) - 1
    i1 = int(math.ceil((ox + w + margin) / step)) + 1
    j0 = int(math.floor((oy - margin) / step)) - 1
    j1 = int(math.ceil((oy + h + margin) / step)) + 1
    ii, jj = np.meshgrid(np.arange(i0, i1), np.arange(j0, j1))
    ii, jj = ii.ravel(), jj.ravel()
    # A hash of each lattice point's own indices, so its jitter is fixed.
    hashed = np.sin(ii * 12.9898 + jj * 78.233 + seed * 37.719) * 43758.5453
    jx = hashed - np.floor(hashed)
    hashed = np.sin(ii * 39.3468 + jj * 11.135 + seed * 5.123) * 24634.6345
    jy = hashed - np.floor(hashed)
    hashed = np.sin(ii * 73.156 + jj * 52.235 + seed * 9.871) * 13758.5453
    roll = hashed - np.floor(hashed)
    return (ii + 0.2 + 0.6 * jx) * step, (jj + 0.2 + 0.6 * jy) * step, roll


def _cells_at(window: Any, xs: np.ndarray, ys: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
    """Source cell coordinates of sheet pixels."""
    from .render_studio import sheet_factors
    fx, fy, x0, y0 = sheet_factors(window.plan)
    return x0 + xs / fx, y0 + ys / fy


def _field_at(field: np.ndarray, columns: np.ndarray, rows: np.ndarray) -> np.ndarray:
    """A source field read bilinearly at cell coordinates (cell centres at
    half-integers, as the fills sample them); longitude wraps."""
    h, w = field.shape
    c = columns - 0.5
    r = np.clip(rows - 0.5, 0.0, h - 1.0)
    c0 = np.floor(c).astype(int)
    r0 = np.clip(np.floor(r).astype(int), 0, h - 1)
    r1 = np.clip(r0 + 1, 0, h - 1)
    tc, tr = c - c0, r - r0
    a = field[r0, c0 % w] * (1 - tc) + field[r0, (c0 + 1) % w] * tc
    b = field[r1, c0 % w] * (1 - tc) + field[r1, (c0 + 1) % w] * tc
    return a * (1 - tr) + b * tr


def soundings(window: Any, image: Image.Image, cache: Dict[str, Any]) -> None:
    """Depths in fathoms printed over a chart's sea, closer inshore where a
    pilot needs them and sparse in the deeps. Each figure is the saved sea
    floor under it, kept clear of the coast by the world's own shore."""
    from .render_studio import _font_for
    size = max(8, int(round(window.plan["resolution"]["width"] / 190.0)))
    font = _font_for(cache, size, "italic")
    step = size * 4.4
    xs, ys, roll = _lattice(window, step, 11, margin=size * 3)
    columns, rows = _cells_at(window, xs, ys)
    elevation = np.asarray(window.source.elevation, dtype=np.float32)
    depth = -_field_at(elevation, columns, rows)
    shore = _field_at(shore_cells(window.source), columns, rows) * _factor(window)
    keep = (depth > 1.0) & (shore < -size * 1.6)
    keep &= roll < np.where(depth < 200, 1.0, np.where(depth < 2000, 0.55, 0.28))
    ox, oy = window.origin
    draw = ImageDraw.Draw(image, "RGBA")
    for x, y, d in zip(xs[keep], ys[keep], depth[keep]):
        draw.text((x - ox, y - oy), str(int(round(d / 1.8288))), font=font,
                  fill=(36, 52, 64, 210), anchor="mm")


def hachured_relief(window: Any) -> np.ndarray:
    """A chart's relief as an RGBA layer: rows of short strokes down the
    fall line, each row in the band between two contours, heavier where the
    ground is steeper and none on the level. The strokes stand on a fixed
    lattice of the whole sheet, so tiles agree on every one."""
    unit = _weight(window)
    fx = _factor(window)
    steep_grade = _grade_per_cell(window.source, 92) / fx      # metres a sheet pixel
    step = max(3.0, unit * 2.6)
    interval = steep_grade * step * 2.2
    margin = step * 6
    xs, ys, _roll = _lattice(window, step * 0.5, 23, margin=margin)
    columns, rows = _cells_at(window, xs, ys)
    elevation = np.asarray(window.source.elevation, dtype=np.float32)
    height = _field_at(elevation, columns, rows)
    land = height > 0.0
    # The fall line from the source field itself, a cell either way.
    gx = (_field_at(elevation, columns + 0.5, rows) - _field_at(elevation, columns - 0.5, rows)) * fx
    gy = (_field_at(elevation, columns, rows + 0.5) - _field_at(elevation, columns, rows - 0.5)) * fx
    grade = np.hypot(gx, gy) / max(fx * fx, 1e-9)        # metres a sheet pixel
    # Keep the lattice points that sit on a band's middle contour: a row.
    band = height / max(interval, 1e-6)
    off = np.abs(band - np.floor(band) - 0.5) * interval / np.maximum(grade, 1e-6)
    keep = land & (off < step * 0.25) & (interval / np.maximum(grade, 1e-6) < step * 3.0)
    ox, oy = window.origin
    layer = Image.new("RGBA", window.size, (255, 255, 255, 0))
    draw = ImageDraw.Draw(layer, "RGBA")
    for x, y, dx, dy, g in zip(xs[keep], ys[keep], gx[keep], gy[keep], grade[keep]):
        t = float(np.clip(g / steep_grade, 0.0, 1.0))
        norm = math.hypot(dx, dy) or 1.0
        half = min(interval / max(g, 1e-6), step * 3.0) * 0.46
        ux, uy = dx / norm * half, dy / norm * half
        draw.line([(x - ox - ux, y - oy - uy), (x - ox + ux, y - oy + uy)],
                  fill=HACHURE_INK + (int(90 + 120 * t),), width=max(1, int(round(unit * (0.4 + 0.8 * t)))))
    del draw
    pixels = np.asarray(layer).copy()
    pixels[..., 3] = (pixels[..., 3] * window.land).astype(np.uint8)
    return pixels


# ---------------------------------------------------------------------------
# Portolan
# ---------------------------------------------------------------------------

def rhumb_centres(plan: Any) -> list:
    """A portolan's wind roses in sheet pixels: one at the sheet's middle and
    eight round it, as the sixteen-rose charts lay theirs out."""
    width = plan["resolution"]["width"]
    height = plan["resolution"]["height"]
    radius = min(width, height) * 0.38
    out = [(width * 0.5, height * 0.5)]
    for k in range(8):
        angle = 2 * math.pi * k / 8 + math.pi / 8
        out.append((width * 0.5 + radius * math.cos(angle) * 1.25,
                    height * 0.5 + radius * math.sin(angle)))
    return out


def rhumb_web(window: Any, rgb: np.ndarray) -> np.ndarray:
    """The rhumb web over a portolan's sea: thirty-two lines out of each
    wind rose, in the chart-makers' black, green and red. Each pixel is
    inked by its own distance from the nearest rhumb, worked out from its
    bearing to each rose, so the web is the same however the sheet is cut
    into tiles."""
    unit = _weight(window)
    xs, ys = _sheet_xy(window)
    step = 2 * math.pi / 32
    half = max(unit * 0.45, 0.5)
    inks = np.asarray(RHUMB_INKS, np.float64)
    for x0, y0 in rhumb_centres(window.plan):
        dx, dy = xs - x0, ys - y0
        reach = np.hypot(dx, dy)
        bearing = np.arctan2(dy, dx)
        index = np.rint(bearing / step)
        off = reach * np.abs(np.sin(bearing - index * step))
        wind = np.mod(index, 32).astype(int)
        kind = np.where(wind % 4 == 0, 0, np.where(wind % 2 == 0, 1, 2))
        strength = np.where(kind == 0, 0.34, 0.24)
        alpha = np.clip((half + 0.6 - off) / 0.6, 0.0, 1.0) * strength
        ring = np.clip((half + 0.6 - np.abs(reach - unit * 5.0)) / 0.6, 0.0, 1.0) * 0.7
        colour = inks[kind]
        rgb = rgb * (1.0 - alpha[..., None]) + colour * alpha[..., None]
        rgb = rgb * (1.0 - ring[..., None]) + inks[2] * ring[..., None]
    return rgb


def red_shore(window: Any, rgb: np.ndarray) -> np.ndarray:
    """A portolan's coloured shore: a ribbon of red just inside the coast."""
    unit = _weight(window)
    # Pixels inland of the drawn coast, from the ground's own height and
    # slope: exact near the shore, which is all a ribbon needs.
    height = window.elevation.astype(np.float64)
    gy, gx = np.gradient(height)
    inside = height / np.maximum(np.hypot(gx, gy), 1e-6)
    ribbon = np.clip(1.0 - np.abs(inside - unit * 3.0) / (unit * 2.4), 0.0, 1.0) * 0.6
    ribbon = ribbon * window.land
    return rgb * (1.0 - ribbon[..., None]) + np.asarray(PORTOLAN_RED, np.float64) * ribbon[..., None]


# ---------------------------------------------------------------------------
# Watercolour
# ---------------------------------------------------------------------------

def _noise(window: Any, scale: float, seed: int) -> np.ndarray:
    """Smooth value noise in whole-sheet coordinates, roughly -1 to 1."""
    xs, ys = _sheet_xy(window)
    gx, gy = xs / scale, ys / scale
    x0, y0 = np.floor(gx), np.floor(gy)
    tx, ty = gx - x0, gy - y0
    tx, ty = tx * tx * (3 - 2 * tx), ty * ty * (3 - 2 * ty)

    def corner(i, j):
        h = np.sin(i * 127.1 + j * 311.7 + seed * 74.7) * 43758.5453
        return (h - np.floor(h)) * 2.0 - 1.0

    a = corner(x0, y0) * (1 - tx) + corner(x0 + 1, y0) * tx
    b = corner(x0, y0 + 1) * (1 - tx) + corner(x0 + 1, y0 + 1) * tx
    return a * (1 - ty) + b * ty


def watercolour_biomes(window: Any, palette: np.ndarray) -> np.ndarray:
    """The biomes as watercolour washes: each cell's colour bled into its
    neighbours (sampled smoothly, not cell by cell), a darker rim where a
    wash meets another and dried, and pigment granulating in the paper --
    more in the darker washes."""
    from .render_studio import sample_continuous
    biome = np.clip(np.asarray(window.source.biome_id, dtype=np.int64), 0, len(palette) - 1)
    colours = np.asarray(palette, dtype=np.float32)[biome]
    # Bled across the cells' edges, the way a wet wash runs.
    rgb = np.stack([sample_continuous(colours[..., k], window.box, window.size)
                    for k in range(3)], axis=-1).astype(np.float64)
    value = rgb @ np.array([0.299, 0.587, 0.114])
    gy, gx = np.gradient(value)
    edge = np.clip(np.hypot(gx, gy) / 6.0, 0.0, 1.0)
    grain = _noise(window, 2.2, 7) * (0.6 + 0.4 * _noise(window, 14.0, 9))
    dark = 1.0 - value / 255.0
    factor = 1.0 - 0.25 * edge - (0.05 + 0.14 * dark) * grain
    return rgb * factor[..., None]


#: A watercolour sea's wash, from the open water to the shore.
WATERCOLOUR_SEA = ((90, 134, 180), (221, 237, 240))


def watercolour_sea(window: Any, rgb: np.ndarray, rim: Tuple[int, int, int]) -> np.ndarray:
    """A watercolour sea: one broad wash that pales towards the shore,
    granulating in the paper, darker along the shore where it dried, and a
    faint tide line further out. Laid by distance from the coast, not by
    depth, so it is one smooth wash rather than a chart of the sea floor."""
    unit = _weight(window)
    out = -shore_px(window)
    deep, shore = (np.asarray(colour, np.float64) for colour in WATERCOLOUR_SEA)
    pale = np.exp(-np.maximum(out, 0.0) / (unit * 60.0))[..., None]
    wobble = 1.0 + 0.05 * _noise(window, 90.0, 21)[..., None]
    rgb = (deep * (1.0 - pale) + shore * pale) * wobble
    grain = _noise(window, 2.6, 13) * (0.5 + 0.5 * _noise(window, 18.0, 17))
    rgb = rgb * (1.0 - 0.06 * grain)[..., None]
    edge = np.clip(1.0 - np.abs(out - unit * 1.5) / (unit * 2.5), 0.0, 1.0) * 0.3
    tide = np.clip(1.0 - np.abs(out - unit * 14.0) / (unit * 1.6), 0.0, 1.0) * 0.14
    alpha = (edge + tide) * (~window.land)
    return rgb * (1.0 - alpha[..., None]) + np.asarray(rim, np.float64) * alpha[..., None]

