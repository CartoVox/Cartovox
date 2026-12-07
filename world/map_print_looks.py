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
    "woodcut": (0.4, False), "watercolour": (0.5, False),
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
    if plan.get("map_names", {}).get("font", "look") != "look":
        return face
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
#: A chart printed on a dark sea (the Admiralty look's Cyan on navy,
#: world/cartography.py DIRECTION_VARIANTS) inks its depth lines and
#: soundings pale: (isobaths, soundings).
CHART_INKS = {"paper": (CHART_BLUE, (36, 52, 64, 210)),
              "navy": ((110, 214, 230), (176, 228, 238, 215))}


def chart_inks(plan: Any) -> Tuple[Tuple[int, int, int], Tuple[int, int, int, int]]:
    """A chart's depth-line and sounding inks: pale on a dark sea."""
    ramp = ((plan or {}).get("appearance") or {}).get("custom_ramp")
    if ramp and ramp.get("sea"):
        from PIL import ImageColor
        r, g, b = ImageColor.getrgb(ramp["sea"][-1][1])
        if 0.2126 * r + 0.7152 * g + 0.0722 * b < 110:
            return CHART_INKS["navy"]
    return CHART_INKS["paper"]


def chart_isobaths(window: Any, rgb: np.ndarray) -> np.ndarray:
    """Depth contours over a chart's sea, the shoal ones firmer."""
    elevation = window.elevation.astype(np.float64)
    sea = ~window.land
    ink = np.asarray(chart_inks(window.plan)[0], np.float64)
    for index, depth in enumerate(ISOBATHS):
        f = elevation - depth
        gy, gx = np.gradient(f)
        dist = np.abs(f) / np.maximum(np.hypot(gx, gy), 1e-6)
        strength = 0.55 if index < 4 else 0.35
        alpha = np.clip((0.9 - dist) / 0.9, 0.0, 1.0) * strength * sea
        rgb = rgb * (1.0 - alpha[..., None]) + ink * alpha[..., None]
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
    fill = chart_inks(window.plan)[1]
    for x, y, d in zip(xs[keep], ys[keep], depth[keep]):
        draw.text((x - ox, y - oy), str(int(round(d / 1.8288))), font=font,
                  fill=fill, anchor="mm")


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
    # Gentle country is left plain, judged by the true slope rather than
    # against the sheet's own steepest ground (world/atlas_stages.py
    # HACHURE_GENTLE).
    from .atlas_stages import HACHURE_GENTLE
    gentle = HACHURE_GENTLE * max(float(window.km_per_pixel_y) * 1000.0, 1e-6)
    keep = (land & (off < step * 0.25) & (interval / np.maximum(grade, 1e-6) < step * 3.0)
            & (grade >= gentle))
    ox, oy = window.origin
    layer = Image.new("RGBA", window.size, (255, 255, 255, 0))
    draw = ImageDraw.Draw(layer, "RGBA")
    for x, y, dx, dy, g in zip(xs[keep], ys[keep], gx[keep], gy[keep], grade[keep]):
        t = float(np.clip((g - gentle) / max(steep_grade - gentle, 1e-9), 0.0, 1.0))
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


#: Below this many pixels across, a rhumb web fades and drops its
#: quarter-winds; at RHUMB_FULL_WIDTH and above it is drawn in full.
RHUMB_QUARTER_WIDTH = 1200
RHUMB_FULL_WIDTH = 2000


def rhumb_scale(width: float) -> Tuple[float, bool]:
    """How strongly a rhumb web of a sheet this wide is inked, and whether
    it draws the quarter-winds."""
    fade = float(np.clip(width / RHUMB_FULL_WIDTH, 0.4, 1.0)) ** 0.5
    return fade, width >= RHUMB_QUARTER_WIDTH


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
    # A small sheet -- a picker card, a preview -- would be all web: its
    # lines are fainter and its sixteen quarter-winds left out.
    fade, quarters = rhumb_scale(window.plan["resolution"]["width"])
    for x0, y0 in rhumb_centres(window.plan):
        dx, dy = xs - x0, ys - y0
        reach = np.hypot(dx, dy)
        bearing = np.arctan2(dy, dx)
        index = np.rint(bearing / step)
        off = reach * np.abs(np.sin(bearing - index * step))
        wind = np.mod(index, 32).astype(int)
        kind = np.where(wind % 4 == 0, 0, np.where(wind % 2 == 0, 1, 2))
        strength = np.where(kind == 0, 0.34, 0.24) * fade
        if not quarters:
            strength = np.where(kind == 2, 0.0, strength)
        alpha = np.clip((half + 0.6 - off) / 0.6, 0.0, 1.0) * strength
        ring = np.clip((half + 0.6 - np.abs(reach - unit * 5.0)) / 0.6, 0.0, 1.0) * 0.7
        colour = inks[kind]
        rgb = rgb * (1.0 - alpha[..., None]) + colour * alpha[..., None]
        rgb = rgb * (1.0 - ring[..., None]) + inks[2] * ring[..., None]
    return rgb


#: How far inland, in cells, a Portolan place still counts as on the coast
#: and has its name written across the shore.
COAST_TURN_CELLS = 2.3


def coast_turns(source: Any, plan: Any, records: Any) -> Dict[str, Tuple[float, float]]:
    """Under the Portolan look, the way inland from each coastal place, as
    a unit vector on the sheet (world/render_studio.py ``place_labels``
    writes its name along it, at right angles to the shore, as the chart
    makers did). Places further inland than COAST_TURN_CELLS, and waters,
    are left as they are; any other look turns nothing."""
    if look_of(plan) != "portolan":
        return {}
    smooth = getattr(source, "_print_shore_smooth", None)
    if smooth is None:
        import cv2
        shore = shore_cells(source)
        pad = 4
        wrapped = np.concatenate([shore[:, -pad:], shore, shore[:, :pad]], axis=1)
        smooth = cv2.GaussianBlur(wrapped, (0, 0), 1.2, borderType=cv2.BORDER_REPLICATE)[:, pad:-pad]
        source._print_shore_smooth = smooth
    shore = shore_cells(source)
    rows, columns = smooth.shape
    cells = (plan.get("window") or {}).get("cells")
    # Sheet pixels a cell, across and down; a whole-world sheet's are equal.
    fx = plan["resolution"]["width"] / max(cells[2] - cells[0], 1e-9) if cells else 1.0
    fy = plan["resolution"]["height"] / max(cells[3] - cells[1], 1e-9) if cells else 1.0
    out: Dict[str, Tuple[float, float]] = {}
    for record in records:
        if record.get("water") or record.get("id") is None:
            continue
        r = int(np.clip(round(float(record["row"])), 1, rows - 2))
        c = int(round(float(record["column"]))) % columns
        if not 0.0 < float(shore[r, c]) <= COAST_TURN_CELLS:
            continue
        gx = (smooth[r, (c + 1) % columns] - smooth[r, (c - 1) % columns]) / 2.0 / max(fx, 1e-9)
        gy = (smooth[r + 1, c] - smooth[r - 1, c]) / 2.0 / max(fy, 1e-9)
        norm = math.hypot(gx, gy)
        if norm > 1e-9:
            out[str(record["id"])] = (float(gx / norm), float(gy / norm))
    return out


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

def noise_xy(xs: np.ndarray, ys: np.ndarray, scale: float, seed: int) -> np.ndarray:
    """Smooth value noise at whole-sheet pixel coordinates, roughly -1 to 1:
    the same value at a point whichever tile asks for it."""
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


def fractal_xy(xs: np.ndarray, ys: np.ndarray, scale: float, seed: int,
               octaves: int = 3) -> np.ndarray:
    """Value noise summed over halving scales, roughly -1 to 1: the ragged
    edge of a wash or a bloom."""
    total, amp, norm = 0.0, 1.0, 0.0
    for k in range(octaves):
        total = total + noise_xy(xs, ys, scale / (2 ** k), seed + 13 * k) * amp
        norm += amp
        amp *= 0.5
    return total / norm


def _noise(window: Any, scale: float, seed: int) -> np.ndarray:
    """Smooth value noise in whole-sheet coordinates, roughly -1 to 1."""
    xs, ys = _sheet_xy(window)
    return noise_xy(xs, ys, scale, seed)


# The watercolour engine, shared by Render Studio's sheets (below) and the
# atlas plates (world/atlas_stages.py). Each step is a thing wet paint does:
#
# - a glaze is a transparent layer, so where two washes overlap the paper
#   sees both colours multiplied, darker than either;
# - a wash pools its pigment at its edge as it dries, leaving a darker rim;
# - heavy pigments settle into the paper's tooth and granulate;
# - water run back into a drying wash pushes the pigment out into a
#   cauliflower bloom: a paler patch with a dark, ragged edge;
# - and the painter leaves bare paper for the light.
#
# The callers bring their own noise (sheet-coordinate hashes on a sheet, so
# tiles join; the plate's fields on a plate), each roughly -1 to 1.

#: A watercolour sea's paper-white shore tint, and the glazes laid over it
#: offshore: each the distance from the coast its wet edge stands at (in
#: units of the sheet's ink weight) and the share of each channel it lets
#: through. Four glazes, so the sea darkens offshore in soft steps.
WASH_SEA_SHORE = (232, 241, 244)
WASH_SEA_GLAZES = ((0.0, (0.89, 0.93, 0.96)), (26.0, (0.86, 0.91, 0.95)),
                   (95.0, (0.86, 0.91, 0.95)))
#: The paper a watercolour is laid on.
WASH_PAPER = (251, 247, 238)
#: How far a land wash lifts its colour towards the paper: a transparent
#: wash, not body colour.
WASH_LIFT = 0.74


def bloom_marks(field: np.ndarray, share: float = 1.0) -> Tuple[np.ndarray, np.ndarray]:
    """Where a ragged noise ``field`` makes cauliflower blooms: the paler
    inside, and the dark rim where the pushed pigment dried."""
    level = 0.42
    inside = np.clip((field - level) / 0.06, 0.0, 1.0) * share
    rim = np.clip(1.0 - np.abs(field - level) / 0.035, 0.0, 1.0) * share
    return inside, rim


def granules(fine: np.ndarray, clump: np.ndarray) -> np.ndarray:
    """Pigment settled in the paper's tooth, clumped: 0 to 1."""
    return np.clip(fine * (0.55 + 0.75 * clump) + 0.15, 0.0, 1.0)


def wash_sea(out: np.ndarray, unit: float, wobble: np.ndarray, grain: np.ndarray,
             bloom: np.ndarray, drift: np.ndarray) -> np.ndarray:
    """A watercolour sea from each point's distance offshore (``out``, in
    pixels): glazes laid one over another, each wet edge wandering with
    ``wobble`` and drying darker, the shore's the darkest, the pigment
    lying unevenly (``drift``, wet in wet), granulating more where it is
    heavier, with a bloom here and there."""
    rgb = np.empty(out.shape + (3,), np.float64)
    rgb[...] = WASH_SEA_SHORE
    weight = np.zeros(out.shape, np.float64)
    for index, (reach, glaze) in enumerate(WASH_SEA_GLAZES):
        edge = reach * unit + wobble * unit * (2.0 + 0.35 * reach)
        past = out - edge
        inside = np.clip(past / (unit * 1.4) + 0.5, 0.0, 1.0)
        pool = np.exp(-np.maximum(past, 0.0) / (unit * (2.6 if index == 0 else 2.0))) * inside
        rgb *= (1.0 - inside[..., None] * (1.0 - np.asarray(glaze)))
        rgb *= (1.0 - (0.16 if index == 0 else 0.11) * pool)[..., None]
        weight += inside
    heavy = weight / len(WASH_SEA_GLAZES)
    rgb *= (1.0 + 0.07 * drift * heavy)[..., None]
    rgb *= (1.0 - (0.04 + 0.08 * heavy) * grain)[..., None]
    inside, rim = bloom_marks(bloom)
    rgb += (np.asarray(WASH_PAPER, np.float64) - rgb) * (0.2 * inside)[..., None]
    rgb *= (1.0 - 0.1 * rim)[..., None]
    return rgb


def wash_land(first: np.ndarray, second: np.ndarray, light: np.ndarray, margin: np.ndarray,
              grain: np.ndarray, bloom: np.ndarray, fleck: np.ndarray,
              drift: np.ndarray) -> np.ndarray:
    """Watercolour land from two readings of the ground's colours a little
    apart (``first``, ``second``): where they differ two glazes overlap and
    multiply, with a pooled edge; the darker washes granulate; blooms here
    and there; bare paper left on the sunlit slopes (``light`` above zero),
    in dry-brush flecks and in a ragged margin inside the coast (``margin``
    1 at the shore). ``drift`` is how unevenly the pigment lies."""
    paper = np.asarray(WASH_PAPER, np.float64)
    lift = (WASH_LIFT * (1.0 + 0.16 * drift))[..., None]
    one = paper - (paper - first) * lift
    two = paper - (paper - second) * lift
    differ = np.clip(np.abs(first - second).sum(axis=-1) / 50.0, 0.0, 1.0)
    rgb = one * (1.0 - differ[..., None]) + (one * two / paper) * differ[..., None]
    # The pooled edge of the overlap, darkest midway through it.
    rgb *= (1.0 - 0.14 * 4.0 * differ * (1.0 - differ))[..., None]
    value = rgb @ np.array([0.299, 0.587, 0.114])
    dark = np.clip(1.0 - value / 255.0, 0.0, 1.0)
    rgb *= (1.0 - (0.04 + 0.22 * dark) * grain)[..., None]
    # Shadow glazed in a cool indigo, the light left as paper.
    shadow = np.clip(-light, 0.0, 1.0)
    rgb *= (1.0 - shadow[..., None] * np.array([0.16, 0.13, 0.04]))
    lit = np.clip(light * 1.4 - 0.2, 0.0, 1.0) * 0.75
    inside, rim = bloom_marks(bloom)
    bare = np.maximum(np.maximum(lit, margin), np.clip((fleck - 0.62) / 0.08, 0.0, 1.0) * 0.8)
    rgb += (paper - rgb) * np.maximum(bare, 0.22 * inside)[..., None]
    rgb *= (1.0 - 0.12 * rim)[..., None]
    return rgb


def wash_stamp(pixels: np.ndarray, tint: Tuple[int, int, int]) -> np.ndarray:
    """A painted stamp (RGBA, 0-255) as a pale transparent wash in ``tint``:
    its light and dark kept, its colour taken towards the tint, lifted
    towards the paper so the ground shows through."""
    out = np.array(pixels, dtype=np.float64, copy=True)
    paper = np.asarray(WASH_PAPER, np.float64)
    grey = (out[..., :3] @ np.array([0.299, 0.587, 0.114])) / 255.0
    grey = np.clip(0.1 + 0.9 * grey, 0.0, 1.0)[..., None] ** 1.5
    toned = np.asarray(tint, np.float64) + (paper - np.asarray(tint, np.float64)) * grey
    colour = out[..., :3] * 0.25 + toned * 0.75
    out[..., :3] = paper - (paper - colour) * 0.9
    return out


def _sheet_unit(window: Any) -> float:
    """A watercolour's unit on a sheet: the ink weight."""
    return _weight(window)


def _wash_colours(source: Any, palette: np.ndarray) -> np.ndarray:
    """The biome colours as a cell field, run a little into each other as a
    wet wash runs; worked out once per world and palette."""
    key = hash(np.asarray(palette, np.float32).tobytes())
    cache = getattr(source, "_print_wash", None)
    if cache is None or cache[0] != key:
        import cv2
        biome = np.clip(np.asarray(source.biome_id, dtype=np.int64), 0, len(palette) - 1)
        colours = np.asarray(palette, dtype=np.float32)[biome]
        # Run across the date line too: blurred with the far edge beside it.
        pad = 4
        wrapped = np.concatenate([colours[:, -pad:], colours, colours[:, :pad]], axis=1)
        bled = cv2.GaussianBlur(wrapped, (0, 0), 0.7, borderType=cv2.BORDER_REPLICATE)[:, pad:-pad]
        cache = (key, bled)
        source._print_wash = cache
    return cache[1]


def watercolour_biomes(window: Any, palette: np.ndarray) -> np.ndarray:
    """The biomes as watercolour (``wash_land``): the colours read twice a
    little apart, the readings wandering on a ragged field, so neighbouring
    washes overlap and their edges are the painter's, not the grid's."""
    colours = _wash_colours(window.source, palette)
    unit = _sheet_unit(window)
    fx = _factor(window)
    xs, ys = _sheet_xy(window)
    xs, ys = np.broadcast_arrays(xs, ys)
    reach = max(unit * 5.0, fx * 0.55)
    wx = fractal_xy(xs, ys, unit * 30.0, 31) * reach
    wy = fractal_xy(xs, ys, unit * 30.0, 37) * reach

    def read(dx, dy):
        columns, rows = _cells_at(window, xs + dx, ys + dy)
        return np.stack([_field_at(colours[..., k], columns, rows) for k in range(3)], axis=-1)

    first = read(wx, wy)
    second = read(-wy * 0.9, wx * 0.9)
    shade = window.hillshade(5.0, 315.0)
    light = (shade - math.sin(math.radians(42.0))) / 0.25
    shore = shore_px(window)
    margin = np.clip(1.0 - (shore - unit * (1.2 + 1.4 * fractal_xy(xs, ys, unit * 14.0, 41)))
                     / (unit * 0.8), 0.0, 1.0) * 0.9
    grain = granules(noise_xy(xs, ys, max(1.2, unit * 0.9), 7), noise_xy(xs, ys, unit * 9.0, 9))
    bloom = fractal_xy(xs, ys, unit * 80.0, 53, 4)
    fleck = noise_xy(xs, ys, max(1.5, unit * 2.2), 61) * 0.6 + noise_xy(xs, ys, unit * 20.0, 67) * 0.4
    drift = fractal_xy(xs, ys, unit * 60.0, 83)
    return wash_land(first, second, light, margin, grain, bloom, fleck, drift)


def watercolour_sea(window: Any, rgb: np.ndarray, rim: Tuple[int, int, int]) -> np.ndarray:
    """A watercolour sea (``wash_sea``): glazes laid by distance from the
    coast, not by depth, so it is one painted sea rather than a chart of
    the sea floor, darkening offshore in soft steps."""
    unit = _sheet_unit(window)
    xs, ys = _sheet_xy(window)
    xs, ys = np.broadcast_arrays(xs, ys)
    out = np.maximum(-shore_px(window), 0.0)
    wobble = fractal_xy(xs, ys, unit * 70.0, 21, 4)
    grain = granules(noise_xy(xs, ys, max(1.2, unit * 1.0), 13), noise_xy(xs, ys, unit * 12.0, 17))
    bloom = fractal_xy(xs, ys, unit * 90.0, 71, 4)
    drift = fractal_xy(xs, ys, unit * 110.0, 89)
    return wash_sea(out, unit, wobble, grain, bloom, drift)


#: Each stamp layer's watercolour tint on a sheet.
SHEET_STAMP_TINTS = {"mountains": (100, 94, 124), "forests": (64, 110, 70)}


def watercolour_stamps(pixels: np.ndarray, layer: str) -> np.ndarray:
    """A sheet's mountain or forest stamps as pale washes in their tint,
    a little transparent (``wash_stamp``)."""
    out = wash_stamp(pixels, SHEET_STAMP_TINTS[layer])
    out[..., 3] *= 0.8
    return np.clip(np.rint(out), 0, 255).astype(np.uint8)
