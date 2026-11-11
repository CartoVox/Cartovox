"""Sea ornaments: serpents, whales, krakens, galleons, wind heads and roses.

The open sea of a hand-made fantasy map is never empty: a serpent's coils
break the surface, a galleon runs before the wind, a puffing wind head blows
from the margin. These are drawn here, in code, as shapes in a unit box
(x east, y down, the ornament one unit across, centred on its place), and
rasterised in the sheet's stamp style:

* ``drawn`` - flat colour inside a firm ink outline, as the Illustrated
  map's own stamps are drawn;
* ``painted`` - lit from the west, soft-edged and grained, as the painted
  stamps (world/map_painted_stamps.py);
* ``line_art`` - pen and ink on paper, hatched on the shaded side, as the
  line-art symbols (world/line_art_stamps.py).

They are the painting brush's sea stamps (world/map_painting.SEA_STAMPS) and
what "Decorate the seas" lays on open water (:func:`decorate`). Nothing here
is downloaded art, and nothing is read from the world but where the sea is.
"""
from __future__ import annotations

import functools
import math
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np
from PIL import Image, ImageChops, ImageDraw, ImageFilter

#: Every ornament, in the order the stamp menu lists them.
KINDS = ("serpent", "whale", "kraken", "galleon", "wind_head", "rose")
STYLES = ("drawn", "painted", "line_art")
VARIANTS = 4
SUPERSAMPLE = 4

Point = Tuple[float, float]

#: Paint by role and style. Line art fills every closed shape with paper.
PALETTES = {
    "drawn": {
        "body": (84, 128, 124), "belly": (214, 196, 146), "accent": (150, 70, 52), "spine": (172, 92, 60),
        "sail": (241, 232, 208), "wood": (122, 84, 52), "skin": (232, 206, 170), "hair": (176, 140, 92),
        "water": (54, 98, 120), "wind": (90, 112, 128), "light": (238, 226, 196), "dark": (64, 54, 44),
        "ink": (46, 40, 34),
    },
    "painted": {
        "body": (74, 124, 122), "belly": (220, 202, 152), "accent": (158, 74, 54), "spine": (178, 98, 62),
        "sail": (244, 236, 214), "wood": (128, 88, 54), "skin": (236, 208, 172), "hair": (184, 146, 96),
        "water": (70, 120, 140), "wind": (110, 136, 150), "light": (242, 230, 200), "dark": (76, 62, 50),
        "ink": (60, 50, 40),
    },
}
LINE_INK = (43, 38, 32)
LINE_PAPER = (246, 240, 225)


# ---------------------------------------------------------------------------
# Shape helpers (unit box)
# ---------------------------------------------------------------------------

def _rng(kind: str, variant: int) -> np.random.Generator:
    return np.random.default_rng(20261111 + KINDS.index(kind) * 97 + int(variant) * 13)


def _thick(spine: Sequence[Point], widths: Sequence[float]) -> List[Point]:
    """A polygon round a polyline, ``widths`` across at each point."""
    points = np.asarray(spine, dtype=float)
    half = np.interp(np.linspace(0, 1, len(points)), np.linspace(0, 1, len(widths)), widths) / 2
    tangent = np.gradient(points, axis=0)
    norm = np.maximum(np.hypot(tangent[:, 0], tangent[:, 1]), 1e-9)
    normal = np.column_stack([-tangent[:, 1], tangent[:, 0]]) / norm[:, None]
    left = points + normal * half[:, None]
    right = points - normal * half[:, None]
    return [tuple(p) for p in left] + [tuple(p) for p in right[::-1]]


def _arc(cx: float, cy: float, rx: float, ry: float, start: float, stop: float, steps: int = 24) -> List[Point]:
    """Points round an ellipse from ``start`` to ``stop`` radians (0 east,
    clockwise on screen, so -pi/2 is the top)."""
    return [(cx + rx * math.cos(a), cy + ry * math.sin(a)) for a in np.linspace(start, stop, steps)]


def _bezier(p0: Point, p1: Point, p2: Point, p3: Point, steps: int = 24) -> List[Point]:
    t = np.linspace(0, 1, steps)[:, None]
    points = ((1 - t) ** 3 * np.array(p0) + 3 * (1 - t) ** 2 * t * np.array(p1)
              + 3 * (1 - t) * t ** 2 * np.array(p2) + t ** 3 * np.array(p3))
    return [tuple(p) for p in points]


def _waves(rng: np.random.Generator, x0: float, x1: float, y: float, count: int) -> List[Dict[str, Any]]:
    """Little curled wave strokes along a waterline."""
    out = []
    for x in np.linspace(x0, x1, count):
        x += rng.uniform(-0.02, 0.02)
        w = rng.uniform(0.05, 0.08)
        crest = _bezier((x - w, y), (x - w / 3, y - 0.035), (x + w / 3, y - 0.035), (x + w, y), 12)
        out.append({"line": crest, "role": "water", "width": 0.012})
    return out


# ---------------------------------------------------------------------------
# The ornaments
# ---------------------------------------------------------------------------

def _serpent(variant: int) -> List[Dict[str, Any]]:
    rng = _rng("serpent", variant)
    humps = 3 + variant % 2
    water = 0.14
    shapes: List[Dict[str, Any]] = []
    xs = np.linspace(-0.36, 0.16, humps)
    for index, x in enumerate(xs):
        radius = 0.075 + 0.01 * rng.uniform(-1, 1) + 0.008 * index
        thick = 0.062 - 0.006 * (humps - 1 - index)
        arch = _arc(x, water, radius, radius * 1.15, math.pi, 2 * math.pi, 28)
        shapes.append({"fill": _thick(arch, [thick * 0.8, thick, thick * 0.8]), "role": "body"})
        inner = _arc(x, water, radius - thick * 0.3, (radius - thick * 0.3) * 1.15, math.pi * 1.1, math.pi * 1.9, 16)
        shapes.append({"line": inner, "role": "belly", "width": thick * 0.25, "shade": False})
        for step in np.linspace(0.25, 0.75, 3):
            a = math.pi + math.pi * step
            px, py = x + (radius + thick / 2) * math.cos(a), water + (radius + thick / 2) * 1.15 * math.sin(a)
            nx, ny = math.cos(a), math.sin(a)
            shapes.append({"fill": [(px - ny * 0.012, py + nx * 0.012), (px + nx * 0.035, py + ny * 0.035),
                                    (px + ny * 0.012, py - nx * 0.012)], "role": "spine"})
    # The neck rising from the water to a head with an open jaw.
    neck = _bezier((0.26, water), (0.27, -0.02), (0.3, -0.16), (0.37, -0.2), 24)
    shapes.append({"fill": _thick(neck, [0.07, 0.06, 0.045]), "role": "body"})
    hx, hy = 0.37, -0.2
    shapes.append({"fill": [(hx - 0.03, hy - 0.035), (hx + 0.05, hy - 0.04), (hx + 0.12, hy - 0.01),
                            (hx + 0.05, hy + 0.0), (hx - 0.01, hy + 0.03)], "role": "body"})
    shapes.append({"fill": [(hx, hy + 0.012), (hx + 0.1, hy + 0.03), (hx + 0.03, hy + 0.04)], "role": "accent"})
    shapes.append({"fill": [(hx - 0.02, hy - 0.03), (hx - 0.06, hy - 0.08), (hx + 0.0, hy - 0.04)], "role": "spine"})
    shapes.append({"dot": (hx + 0.035, hy - 0.022, 0.009), "role": "ink"})
    # The tail's tip curling out of the water behind.
    tail = _bezier((-0.46, water), (-0.47, 0.06), (-0.43, 0.02), (-0.4, 0.04), 16)
    shapes.append({"fill": _thick(tail, [0.035, 0.02, 0.004]), "role": "body"})
    shapes += _waves(rng, -0.46, 0.4, water + 0.01, humps + 3)
    return shapes


def _whale(variant: int) -> List[Dict[str, Any]]:
    rng = _rng("whale", variant)
    rise = 0.03 * (variant % 3)
    spine = _bezier((-0.36, 0.02 - rise), (-0.1, -0.1 - rise), (0.15, -0.06), (0.32, -0.08), 30)
    # The blunt head first, so the body's flat end sits inside it.
    shapes: List[Dict[str, Any]] = [
        {"fill": _arc(-0.34, 0.02 - rise, 0.08, 0.088, 0, 2 * math.pi, 32), "role": "body"},
        {"fill": _thick(spine, [0.18, 0.22, 0.2, 0.15, 0.08, 0.035]), "role": "body"}]
    belly = _bezier((-0.36, 0.07 - rise), (-0.2, 0.08 - rise), (0.0, 0.05 - rise / 2), (0.24, -0.04), 20)
    shapes.append({"fill": _thick(belly, [0.035, 0.05, 0.04, 0.01]), "role": "belly"})
    for k in range(4):
        groove = _bezier((-0.34 + k * 0.03, 0.06 - rise), (-0.25 + k * 0.03, 0.075 - rise),
                         (-0.14 + k * 0.03, 0.07 - rise), (-0.04 + k * 0.03, 0.055 - rise), 10)
        shapes.append({"line": groove, "role": "ink", "width": 0.006, "shade": False})
    # Flukes at the tail, raised.
    tx, ty = 0.33, -0.09
    shapes.append({"fill": [(tx, ty), (tx + 0.1, ty - 0.12), (tx + 0.16, ty - 0.1), (tx + 0.06, ty - 0.02),
                            (tx + 0.17, ty + 0.0), (tx + 0.12, ty + 0.05), (tx + 0.01, ty + 0.02)], "role": "body"})
    shapes.append({"fill": [(-0.06, 0.03), (0.05, 0.12), (0.08, 0.1), (0.02, 0.02)], "role": "body"})
    shapes.append({"line": [(-0.44, -0.01 - rise), (-0.3, 0.01 - rise), (-0.22, 0.0)], "role": "ink", "width": 0.01})
    shapes.append({"dot": (-0.27, -0.03 - rise, 0.012), "role": "ink"})
    # The spout, from the blowhole.
    bx, by = -0.18, -0.14 - rise
    for side in (-1, 0, 1):
        jet = _bezier((bx, by), (bx + side * 0.02, by - 0.1), (bx + side * 0.08, by - 0.16),
                      (bx + side * 0.12, by - 0.12), 14)
        shapes.append({"line": jet, "role": "water", "width": 0.012})
    shapes += _waves(rng, -0.42, 0.38, 0.13, 6)
    return shapes


def _kraken(variant: int) -> List[Dict[str, Any]]:
    rng = _rng("kraken", variant)
    water = 0.2
    count = 5 + variant % 2
    shapes: List[Dict[str, Any]] = []
    # The mantle, half drowned in the middle.
    shapes.append({"fill": _arc(0.0, water, 0.16, 0.2, math.pi, 2 * math.pi, 30) + [(0.16, water)], "role": "body"})
    for side in (-1, 1):
        shapes.append({"dot": (side * 0.06, water - 0.06, 0.022), "role": "light"})
        shapes.append({"dot": (side * 0.06, water - 0.055, 0.011), "role": "ink"})
    for index, x in enumerate(np.linspace(-0.4, 0.4, count)):
        if abs(x) < 0.12:
            x = 0.2 * (1 if x >= 0 else -1)
        height = rng.uniform(0.32, 0.46)
        lean = rng.uniform(-0.08, 0.08)
        curl = 1 if x < 0 else -1
        # Up out of the water in an S, the tip hooked back over itself.
        top = (x + lean + curl * 0.07, water - height)
        spine = (_bezier((x, water), (x - curl * 0.05, water - height * 0.35),
                         (x + lean + curl * 0.06, water - height * 0.7), top, 20)
                 + _bezier(top, (top[0] + curl * 0.01, top[1] - height * 0.12),
                           (top[0] + curl * 0.08, top[1] - height * 0.1),
                           (top[0] + curl * 0.08, top[1] + height * 0.02), 12)[1:])
        shapes.append({"fill": _thick(spine, [0.07, 0.05, 0.03, 0.012, 0.002]), "role": "body"})
        for t in (0.2, 0.4, 0.6):
            k = int(t * (len(spine) - 1))
            px, py = spine[k]
            shapes.append({"dot": (px - curl * 0.012, py, 0.008 * (1.2 - t)), "role": "belly"})
    shapes += _waves(rng, -0.46, 0.46, water + 0.01, 7)
    return shapes


def _galleon(variant: int) -> List[Dict[str, Any]]:
    rng = _rng("galleon", variant)
    masts = 3 if variant % 2 == 0 else 2
    shapes: List[Dict[str, Any]] = []
    deck, keel = 0.04, 0.17
    hull = ([(-0.36, deck - 0.01), (0.2, deck), (0.22, deck - 0.08), (0.34, deck - 0.09), (0.33, deck + 0.02)]
            + _bezier((0.33, deck + 0.02), (0.28, keel), (-0.1, keel + 0.01), (-0.36, deck - 0.01), 20))
    shapes.append({"fill": hull, "role": "wood"})
    shapes.append({"line": [(-0.33, deck + 0.04), (0.31, deck + 0.05)], "role": "accent", "width": 0.018,
                   "shade": False})
    for x in np.linspace(-0.22, 0.2, 5):
        shapes.append({"dot": (x, deck + 0.085, 0.009), "role": "dark"})
    shapes.append({"line": [(-0.36, deck - 0.01), (-0.5, -0.09)], "role": "wood", "width": 0.014})
    positions = np.linspace(-0.17, 0.15, masts)
    heights = [0.5, 0.56, 0.44][:masts] if masts == 3 else [0.52, 0.46]
    for x, height in zip(positions, heights):
        top = deck - height
        shapes.append({"line": [(x, deck), (x, top)], "role": "wood", "width": 0.014})
        for lower, upper, span in ((deck - 0.06, deck - height * 0.5, 0.1), (deck - height * 0.52, top + 0.05, 0.075)):
            bulge = 0.035 + 0.01 * rng.uniform(-1, 1)
            sail = (_bezier((x - span, upper), (x - span * 0.3, upper - 0.012), (x + span * 0.3, upper - 0.012),
                            (x + span, upper), 8)
                    + _bezier((x + span, upper), (x + span + bulge, (upper + lower) / 2), (x + span + bulge, lower),
                              (x + span * 0.9, lower), 10)
                    + _bezier((x + span * 0.9, lower), (x + span * 0.2, lower + 0.02), (x - span * 0.2, lower + 0.02),
                              (x - span * 0.9, lower), 8)
                    + _bezier((x - span * 0.9, lower), (x - span + bulge * 0.6, lower), (x - span + bulge * 0.6,
                                                                                         (upper + lower) / 2),
                              (x - span, upper), 10))
            shapes.append({"fill": sail, "role": "sail"})
        shapes.append({"fill": [(x, top), (x - 0.09, top + 0.018), (x, top + 0.035)], "role": "accent"})
    jib = [(-0.5, -0.09), (positions[0], deck - heights[0] * 0.6), (positions[0] - 0.02, deck - 0.03)]
    shapes.append({"fill": jib, "role": "sail"})
    shapes += _waves(rng, -0.44, 0.42, keel + 0.01, 7)
    return shapes


def _wind_head(variant: int) -> List[Dict[str, Any]]:
    rng = _rng("wind_head", variant)
    cx, cy, r = -0.27, 0.0, 0.17
    shapes: List[Dict[str, Any]] = []
    for k in range(9):
        a = math.pi * (0.55 + 0.11 * k)
        hx, hy = cx + (r + 0.02) * math.cos(a), cy + (r + 0.02) * math.sin(a)
        shapes.append({"dot": (hx, hy, 0.045 + 0.01 * rng.uniform(-1, 1)), "role": "hair"})
    shapes.append({"fill": _arc(cx, cy, r, r * 1.05, 0, 2 * math.pi, 40), "role": "skin"})
    shapes.append({"dot": (cx + 0.07, cy + 0.06, 0.07), "role": "skin"})
    shapes.append({"line": _arc(cx + 0.07, cy + 0.06, 0.07, 0.07, -0.4, 1.8, 14), "role": "ink",
                   "width": 0.008, "shade": False})
    shapes.append({"line": _arc(cx + 0.02, cy - 0.05, 0.03, 0.015, 0.2, math.pi - 0.2, 10), "role": "ink",
                   "width": 0.01, "shade": False})
    shapes.append({"line": _arc(cx + 0.1, cy - 0.06, 0.025, 0.012, 0.2, math.pi - 0.2, 10), "role": "ink",
                   "width": 0.01, "shade": False})
    mouth = (cx + r * 0.95, cy + 0.03)
    shapes.append({"dot": (mouth[0], mouth[1], 0.022), "role": "accent"})
    # The wind: streams flaring out from the pursed lips, one curling.
    for k, spread in enumerate((-0.16, -0.07, 0.02, 0.11, 0.19)):
        reach = 0.5 + 0.08 * rng.uniform(-1, 1)
        end = (mouth[0] + reach, mouth[1] + spread)
        stream = _bezier(mouth, (mouth[0] + reach * 0.35, mouth[1] + spread * 0.2),
                         (mouth[0] + reach * 0.7, mouth[1] + spread * 0.9), end, 20)
        shapes.append({"line": stream, "role": "wind", "width": 0.016 - 0.002 * abs(k - 2), "shade": False})
    curl = _arc(mouth[0] + 0.38, mouth[1] - 0.09, 0.05, 0.04, math.pi * 0.6, math.pi * 2.3, 20)
    shapes.append({"line": curl, "role": "wind", "width": 0.012, "shade": False})
    return shapes


def _rose(variant: int) -> List[Dict[str, Any]]:
    shapes: List[Dict[str, Any]] = []
    turn = math.radians(11.25 * (variant % 2))
    shapes.append({"line": _arc(0, 0, 0.24, 0.24, 0, 2 * math.pi, 48), "role": "ink", "width": 0.012,
                   "shade": False})
    shapes.append({"line": _arc(0, 0, 0.2, 0.2, 0, 2 * math.pi, 48), "role": "ink", "width": 0.006,
                   "shade": False})
    # The four cardinal points long, the four between them short; each point
    # split into a lit and a shaded half.
    for k in range(8):
        a = turn - math.pi / 2 + k * math.pi / 4
        length, width = (0.47, 0.085) if k % 2 == 0 else (0.3, 0.06)
        tip = (length * math.cos(a), length * math.sin(a))
        left = (width * math.cos(a - math.pi / 2), width * math.sin(a - math.pi / 2))
        right = (width * math.cos(a + math.pi / 2), width * math.sin(a + math.pi / 2))
        shapes.append({"fill": [(0, 0), left, tip], "role": "light" if k % 2 == 0 else "dark"})
        shapes.append({"fill": [(0, 0), tip, right], "role": "dark" if k % 2 == 0 else "light"})
    north = turn - math.pi / 2
    shapes.append({"fill": [(0.47 * math.cos(north), 0.47 * math.sin(north)),
                            (0.085 * math.cos(north - math.pi / 2), 0.085 * math.sin(north - math.pi / 2)),
                            (0, 0)], "role": "accent"})
    shapes.append({"dot": (0, 0, 0.03), "role": "light"})
    return shapes


DRAWERS = {"serpent": _serpent, "whale": _whale, "kraken": _kraken, "galleon": _galleon,
           "wind_head": _wind_head, "rose": _rose}


@functools.lru_cache(maxsize=None)
def shapes(kind: str, variant: int) -> Tuple[Dict[str, Any], ...]:
    if kind not in DRAWERS:
        raise ValueError("unknown sea ornament")
    return tuple(DRAWERS[kind](int(variant) % VARIANTS))


# ---------------------------------------------------------------------------
# Rasterising
# ---------------------------------------------------------------------------

def _bounds(items) -> Tuple[float, float, float, float]:
    xs, ys = [], []
    for item in items:
        if "fill" in item or "line" in item:
            for x, y in item.get("fill") or item["line"]:
                xs.append(x)
                ys.append(y)
        else:
            x, y, r = item["dot"]
            xs += [x - r, x + r]
            ys += [y - r, y + r]
    pad = 0.04
    return min(xs) - pad, min(ys) - pad, max(xs) + pad, max(ys) + pad


def _hatch(mask: Image.Image, spacing: int, width: int) -> Image.Image:
    """Diagonal pen hatching over the shaded (east) half of a mask."""
    w, h = mask.size
    lines = Image.new("L", (w, h), 0)
    draw = ImageDraw.Draw(lines)
    for offset in range(-h, w, spacing):
        draw.line([(offset, h), (offset + h, 0)], fill=255, width=width)
    box = mask.getbbox()
    if not box:
        return lines
    shade = Image.new("L", (w, h), 0)
    ImageDraw.Draw(shade).rectangle(((box[0] + box[2]) // 2, 0, w, h), fill=255)
    return ImageChops.multiply(ImageChops.multiply(lines, mask), shade)


def _render(kind: str, variant: int, width_px: int, style: str) -> Image.Image:
    items = shapes(kind, variant)
    x0, y0, x1, y1 = _bounds(items)
    scale = width_px / (x1 - x0)
    k = scale * SUPERSAMPLE
    size = (max(2, int(math.ceil((x1 - x0) * k))), max(2, int(math.ceil((y1 - y0) * k))))
    image = Image.new("RGBA", size, (0, 0, 0, 0))
    ink_width = max(1, int(round(max(0.9, width_px / 70) * SUPERSAMPLE)))
    palette = PALETTES.get(style, PALETTES["drawn"])

    def at(points):
        return [((x - x0) * k, (y - y0) * k) for x, y in points]

    for item in items:
        role = item["role"]
        mask = Image.new("L", size, 0)
        draw = ImageDraw.Draw(mask)
        if "fill" in item:
            draw.polygon(at(item["fill"]), fill=255)
        elif "dot" in item:
            x, y, r = item["dot"]
            (cx, cy), = at([(x, y)])
            draw.ellipse((cx - r * k, cy - r * k, cx + r * k, cy + r * k), fill=255)
        else:
            draw.line(at(item["line"]), fill=255, width=max(1, int(round(item["width"] * k))), joint="curve")
        line_only = "line" in item
        if style == "line_art":
            if line_only or role in ("ink", "dark", "water", "wind", "accent") and "dot" in item:
                image.paste(LINE_INK + (255,), (0, 0), mask)
                continue
            fill = (60, 54, 46) if role in ("dark", "accent") else LINE_PAPER
            image.paste(fill + (255,), (0, 0), mask)
            if role in ("body", "wood", "hair", "spine"):
                image.paste(LINE_INK + (255,), (0, 0), _hatch(mask, max(3, ink_width * 3), max(1, ink_width // 2)))
            edge = ImageChops.subtract(mask.filter(ImageFilter.MaxFilter(ink_width | 1)), mask)
            image.paste(LINE_INK + (255,), (0, 0), edge)
            continue
        colour = palette[role]
        if style == "painted" and not line_only and item.get("shade", True):
            # Lit from the west across the shape, a soft rim, a paper grain.
            box = mask.getbbox() or (0, 0, size[0], size[1])
            ramp = np.linspace(1.14, 0.78, max(1, box[2] - box[0]))
            light = np.ones(size[::-1], dtype=np.float32)
            light[:, box[0]:box[2]] = ramp[None, :]
            grain = np.random.default_rng(width_px + KINDS.index(kind)).normal(1.0, 0.035, size[::-1])
            rgb = np.clip(np.array(colour, dtype=np.float32)[None, None, :] * (light * grain)[..., None], 0, 255)
            layer = Image.fromarray(np.dstack([rgb.astype(np.uint8),
                                               np.asarray(mask.filter(ImageFilter.GaussianBlur(SUPERSAMPLE * 0.5)))]),
                                    "RGBA")
            image.alpha_composite(layer)
            rim = ImageChops.subtract(mask, mask.filter(ImageFilter.MinFilter(ink_width | 1)))
            rim = rim.filter(ImageFilter.GaussianBlur(SUPERSAMPLE * 0.4)).point(lambda a: int(a * 0.55))
            image.paste(tuple(int(c * 0.6) for c in colour) + (255,), (0, 0), rim)
            continue
        image.paste(colour + (255,), (0, 0), mask)
        if style == "drawn" and not line_only and role not in ("ink",):
            edge = ImageChops.subtract(mask.filter(ImageFilter.MaxFilter(ink_width | 1)), mask)
            image.paste(palette["ink"] + (255,), (0, 0), edge)
    return image.resize((max(2, size[0] // SUPERSAMPLE), max(2, size[1] // SUPERSAMPLE)), Image.Resampling.LANCZOS)


@functools.lru_cache(maxsize=512)
def _sprite(kind: str, variant: int, width_px: int, style: str) -> Image.Image:
    return _render(kind, variant, width_px, style)


def sprite(kind: str, variant: int, width_px: int, mirror: bool, style: str = "drawn"):
    """``(image, anchor_x, anchor_y)``: the ornament ``width_px`` wide in the
    stamp style, centred on its place, as the painting's stamps are called."""
    style = style if style in STYLES else "drawn"
    image = _sprite(kind, int(variant) % VARIANTS, max(8, int(width_px)), style)
    if mirror:
        image = image.transpose(Image.Transpose.FLIP_LEFT_RIGHT)
    return image, image.width // 2, image.height // 2


# ---------------------------------------------------------------------------
# Decorate the seas
# ---------------------------------------------------------------------------

#: How many ornaments "Decorate the seas" lays, at least and at most.
DECORATE_MIN, DECORATE_MAX = 3, 8
#: Their size, in percent of the sheet's width; the rose and wind head smaller.
DECORATE_SIZE = {"serpent": 6.5, "whale": 6.0, "kraken": 6.0, "galleon": 5.5, "wind_head": 6.0, "rose": 3.8}
#: Sheet widths an ornament keeps clear of the coast, of a sea lane or a
#: name, and of another ornament.
COAST_CLEAR = 0.035
LANE_CLEAR = 0.02
ORNAMENT_CLEAR = 0.11


def decorate(sea: np.ndarray, *, seed: int, count: Optional[int] = None,
             avoid: Sequence[Tuple[float, float, float]] = (), keep: Sequence[Tuple[float, float]] = ()
             ) -> List[Dict[str, Any]]:
    """Places for 3–8 ornaments on open water, as sheet percentages.

    ``sea`` is the sheet's open water (True), any shape, rows top down.
    ``avoid`` holds (x, y, radius) in sheet fractions: names and sea lanes.
    ``keep`` holds ornaments already on the sheet (kept ones), which new ones
    stay clear of. Each place is ``{kind, x, y, size, mirror}``,
    the same seed giving the same places. The drawing itself is the stroke
    seed's to pick (map_painting.scatter).
    """
    import cv2
    rng = np.random.default_rng(int(seed))
    rows, columns = sea.shape
    distance = cv2.distanceTransform(sea.astype(np.uint8), cv2.DIST_L2, 3) / float(columns)
    ys, xs = np.nonzero(distance > COAST_CLEAR)
    if not len(xs):
        return []
    fx, fy = (xs + 0.5) / columns, (ys + 0.5) / rows
    ok = np.ones(len(xs), dtype=bool)
    ratio = rows / columns
    for ax, ay, radius in avoid:
        ok &= np.hypot(fx - ax, (fy - ay) * ratio) > radius
    # Away from the sheet's edge, where the frame and furniture sit.
    ok &= (fx > 0.06) & (fx < 0.94) & (fy > 0.08) & (fy < 0.92)
    fx, fy, depth = fx[ok], fy[ok], distance[ys[ok], xs[ok]]
    if not len(fx):
        return []
    wanted = int(count) if count is not None else int(rng.integers(DECORATE_MIN, DECORATE_MAX + 1))
    wanted = max(DECORATE_MIN, min(DECORATE_MAX, wanted))
    # Kinds in a shuffled order, one of each before any repeats; the rose
    # at most once.
    kinds = list(rng.permutation([kind for kind in KINDS if kind != "rose"]))
    kinds = (kinds * 2)[:wanted - 1] + ["rose"] if wanted > 1 else ["rose"]
    rng.shuffle(kinds)
    placed: List[Dict[str, Any]] = []
    taken = [(x / 100, y / 100) for x, y in keep]
    weights = depth / depth.sum()
    for kind in kinds:
        for _ in range(60):
            index = int(rng.choice(len(fx), p=weights))
            x, y = float(fx[index]), float(fy[index])
            if all(math.hypot(x - tx, (y - ty) * ratio) > ORNAMENT_CLEAR for tx, ty in taken):
                break
        else:
            continue
        taken.append((x, y))
        placed.append({"kind": str(kind), "x": round(x * 100, 3), "y": round(y * 100, 3),
                       "size": DECORATE_SIZE[kind],
                       "mirror": bool(x > 0.5) if kind == "wind_head" else bool(rng.integers(0, 2))})
    return placed


#: Columns the sheet's sea is read at when ornaments are placed.
DECORATE_COLUMNS = 480


def _sheet_fraction(plan_data: Dict[str, Any], lon: float, lat: float) -> Tuple[float, float]:
    degrees = (plan_data.get("window") or {}).get("degrees") or {
        "west": -180.0, "east": 180.0, "north": 90.0, "south": -90.0}
    return ((lon - degrees["west"]) / max(degrees["east"] - degrees["west"], 1e-9),
            (degrees["north"] - lat) / max(degrees["north"] - degrees["south"], 1e-9))


def decorate_sheet(world_dir: str, plan_data: Dict[str, Any], *, seed: int, layer: str,
                   count: Optional[int] = None, keep: Sequence[Tuple[float, float]] = ()) -> List[Dict[str, Any]]:
    """Painting strokes that lay 3–8 sea ornaments on a sheet's open water,
    clear of its coasts, sea lanes and names, and of the ornaments in
    ``keep`` (sheet percentages). Each is a one-stamp stroke on ``layer``
    whose id starts ``seas-``, so the next roll replaces it unless the
    author keeps it. The same seed gives the same strokes."""
    from . import cartography, map_painting
    from .render_studio import Source, placed_labels, sample_continuous, sample_mask, sheet_factors
    from .sea_basins import land_heights
    source = Source(world_dir)
    width = plan_data["resolution"]["width"]
    height = plan_data["resolution"]["height"]
    columns = DECORATE_COLUMNS
    rows = max(8, int(round(columns * height / width)))
    fx, fy, x0, y0 = sheet_factors(plan_data)
    box = (x0, y0, x0 + width / fx, y0 + height / fy)
    sea = ((sample_continuous(land_heights(source), box, (columns, rows)) <= 0.0)
           & ~sample_mask(source.lake, box, (columns, rows)))
    avoid: List[Tuple[float, float, float]] = []
    for record in cartography.lore_records(source, "sea_lanes"):
        for segment in record["segments"]:
            for lon, lat in segment[::2]:
                x, y = _sheet_fraction(plan_data, lon, lat)
                avoid.append((x, y, LANE_CLEAR))
    if "labels" in (plan_data.get("layer_ids") or []):
        for record in placed_labels(source, plan_data, {}):
            reach = (record["box"][2] - record["box"][0]) / 2 / width
            avoid.append((record["text_x"] / width, record["text_y"] / height, reach + 0.03))
    out = []
    for index, place in enumerate(decorate(sea, seed=seed, count=count, avoid=avoid, keep=keep)):
        # The stroke's own seed picks the drawing and its facing
        # (map_painting.scatter); one is found that faces as this place wants.
        stamp_seed = int(seed) * 16 + index
        for _ in range(64):
            if (map_painting.rand(stamp_seed, 0, 4) < 0.5) == place["mirror"]:
                break
            stamp_seed += 977
        out.append({"id": f"seas-{int(seed)}-{index}", "layer": layer, "tool": "stamp",
                    "points": [[place["x"], place["y"], 1.0]], "size": place["size"], "opacity": 1.0,
                    "pressure": "none", "stamp": place["kind"], "seed": stamp_seed % (2 ** 31),
                    "spacing": 1.0, "jitter": 0.0, "scale_jitter": 0.0, "snow": 0})
    return out
