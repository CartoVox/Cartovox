"""Painted stamp artwork: the Illustrated sheet's second hand.

The Illustrated realm draws its mountains, forests and marks as inked
glyphs (``map_illustration.Stamps``): a flat lit face, a flat shaded face and
a dark outline, which is what a pen-and-wash map looks like. This module
draws the same subjects the way a painter would: each stamp is a small
picture laid down in layers, lit from one side (the west, as the relief
shading is), with soft edges, colour that wanders a little from stroke to
stroke, brush marks that follow the form and the grain of the paper.

Every stamp is code. A mountain is a silhouette and a set of spurs; the spurs
become a small height field whose slopes are lit like any other terrain, the
light is laid in soft tonal bands, and brush strokes are then dragged down
the fall line in colours taken from the paint beneath them. A tree is a heap
of rounded leaf masses lit the same way and dabbed over with leaves. Nothing
is a bundled picture, and every colour is derived from the Illustrated
artwork's own (``map_illustration.look_colours``), so a painted stamp follows
the sheet's map look exactly as the drawn one does.

A stamp is reproducible from its seed, kind, variant and size. Sizes above a
few dozen pixels are snapped to small steps so a 16K sheet paints each
drawing once and reuses it, which is what keeps painted sheets within a
bounded render time.

``PaintedStamps`` answers the same questions as ``map_illustration.Stamps``
(``tree``, ``mountain``, ``hill``, ``volcano``) and a few more (``dune``,
``place``), so the Illustrated layers, the painting brushes and the stamp
sheet can use either.
"""
from __future__ import annotations

import math
from typing import Any, Dict, Optional, Sequence, Tuple

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

from . import map_illustration as ill
from .biomes import BIOME_INDEX

# ---------------------------------------------------------------------------
# Tunables
# ---------------------------------------------------------------------------

#: The stamp styles a sheet may choose. "drawn" is the Illustrated realm's
#: inked artwork (the default); "painted" is this module's.
STYLES = ("drawn", "painted", "line_art")
DEFAULT_STYLE = "drawn"

#: Painted drawings per subject. More than the drawn style's four: painted
#: marks are less regular, and a repeated one is easier to spot.
VARIANTS = 6

#: Painted stamps are supersampled like the drawn ones, less so when large:
#: a big stamp has pixels to spare and its edges are soft by design.
SUPERSAMPLE = 3
LARGE_SUPERSAMPLE = 2
LARGE_PX = 110
#: Above this a painting is made at its own size: it has pixels enough.
HUGE_PX = 400

#: Above this size a stamp snaps to 3% steps, so a 16K sheet paints each
#: drawing once per step instead of once per pixel of size.
SNAP_PX = 24
SNAP_STEP = 1.03

#: Sprites a cache holds before it starts over (the paintings themselves,
#: one per subject and octave of size, are kept for the whole render).
CACHE_LIMIT = 1600
#: The smallest painting a subject is reduced from.
MASTER_MIN = 16
#: The largest painting a subject is drawn at. A painting holds some fifty
#: bytes a pixel while it is worked: a 2048-pixel mountain peaks near 2 GB,
#: and a 4096-pixel castle took 6.9 GB and ran out of memory. A stamp shown
#: larger than this is enlarged from it instead.
MASTER_MAX = 2048

#: Noise streams, distinct from the drawn stamps' (map_illustration).
PAINT_STREAM = 404

#: Where the light comes from: the west and a little north, as on the relief
#: shading beneath, and towards the viewer.
LIGHT = np.array([-0.78, -0.42, 0.62])
LIGHT = LIGHT / np.linalg.norm(LIGHT)

#: Painted-only tree kinds, after the drawn style's five
#: (``map_illustration.TREE_KINDS``): a drooping swamp tree and a grass tuft.
TREE_KINDS = (*ill.TREE_KINDS, "swamp", "grass")
SWAMP_TREE = TREE_KINDS.index("swamp")
GRASS_TUFT = TREE_KINDS.index("grass")
#: Places. Each kind's noise stream is its position here, so new kinds go
#: on the end.
PLACE_KINDS = ("town", "city", "castle", "ruins", "hamlet", "village", "port", "open_city", "capital")

#: Colours the painted artwork adds, in the Illustrated look. Everything else
#: comes from ``map_illustration.look_colours``; these move with the land
#: ramp in the same way (see ``painted_colours``).
_NATIVE = {
    "wall": (226, 212, 180), "wall_shade": (170, 150, 122), "roof": (170, 84, 58),
    "roof_shade": (116, 58, 46), "stone": (176, 170, 156), "stone_shade": (112, 108, 104),
    "timber": (96, 70, 50), "banner": (160, 48, 40), "moss": (110, 136, 70),
    "grass_lit": (190, 196, 104), "grass": (132, 156, 70), "grass_dark": (78, 104, 52),
    "sand_lit": (240, 222, 168), "sand": (214, 188, 128), "sand_shade": (164, 132, 96),
    "willow": (104, 134, 76), "willow_lit": (146, 170, 94), "willow_dark": (54, 78, 50),
    "plaster": (238, 230, 208), "slate": (98, 108, 122), "slate_shade": (62, 68, 82), "earth": (204, 178, 128),
    "field_gold": (226, 200, 112), "field_green": (160, 182, 88), "field_brown": (160, 120, 80),
    "gold": (222, 178, 70), "copper": (104, 164, 140), "sail": (242, 234, 212), "lantern": (255, 222, 132),
}
#: Harbour water, which moves with the sea ramp rather than the land's.
_NATIVE_SEA = {"harbour": (70, 140, 172), "harbour_lit": (178, 226, 230)}


#: How wide each painted settlement stands, in the plain settlement symbol's
#: radii (``cartography.settlements``), so the layer's size control scales
#: them all alike and a capital outranks a hamlet at a glance.
SETTLEMENT_WIDTHS = {
    "hamlet": 4.4, "village": 5.4, "town": 6.4, "port": 6.6, "castle": 6.8,
    "open_city": 8.2, "city": 8.4, "capital": 10.0,
}
#: A regional centre that is a port or a castle is drawn this much larger
#: than a town that is one.
CENTRE_SCALE = 1.25
#: Shares of a world's towns, least suitable first, drawn as hamlets and as
#: villages; the rest are towns.
HAMLET_SHARE = 0.4
VILLAGE_SHARE = 0.35
#: Saved settlement characters (``civilization.CRADLE_TYPES``) that are
#: drawn fortified: a highland seat as a castle, a frontier one walled.
HIGHLAND = "highland basin"
FRONTIER = "steppe margin / pastoral"


def town_tier(share_below: float) -> int:
    """A town's size class from the share of its world's towns less suitable
    than it: 0 a hamlet, 1 a village, 2 a town."""
    if share_below < HAMLET_SHARE:
        return 0
    return 1 if share_below < HAMLET_SHARE + VILLAGE_SHARE else 2


def settlement_stamp(rank: int, port: bool = False, character: str = "", seat: bool = False,
                     tier: int = 2) -> Tuple[str, float]:
    """The painted stamp a saved settlement is drawn with, and its width in
    plain-symbol radii.

    ``rank`` is the settlement's tier as the sheets rank it (0 a realm's
    capital, 1 a regional centre, 2 a town), ``character`` its saved kind,
    ``seat`` whether it is its landmass's seat and ``tier`` a town's size
    class (``town_tier``). Everything is read from the saved summary; no
    place is given a wall or a harbour it was not built with.
    """
    if rank <= 0:
        kind = "capital"
    elif rank == 1:
        kind = ("port" if port else "castle" if character == HIGHLAND
                else "city" if seat or character == FRONTIER else "open_city")
    else:
        kind = ("port" if port else "castle" if character == HIGHLAND and tier >= 2
                else ("hamlet", "village", "town")[max(0, min(int(tier), 2))])
    scale = CENTRE_SCALE if rank == 1 and kind in ("port", "castle") else 1.0
    return kind, SETTLEMENT_WIDTHS[kind] * scale


def clean_style(value) -> str:
    """A sheet's stamp style: one of ``STYLES``."""
    if value is None:
        return DEFAULT_STYLE
    if value not in STYLES:
        raise ValueError("unknown stamp style")
    return value


def style_of(plan) -> str:
    """The stamp style a render plan asks for; drawn when it does not say."""
    appearance = (plan or {}).get("appearance") or {}
    return appearance.get("stamp_style") or DEFAULT_STYLE


def painted_colours(plan=None) -> Dict[str, Any]:
    """The Illustrated artwork's colours under the sheet's look, with the
    painted artwork's own added and carried to the look the same way."""
    colours = dict(ill.look_colours(plan) if plan is not None else ill.DEFAULT_COLOURS)
    move = ill.look_mover(plan) if plan is not None else None
    for name, value in _NATIVE.items():
        colours[name] = value if move is None else move(value, "land")
    for name, value in _NATIVE_SEA.items():
        colours[name] = value if move is None else move(value, "sea")
    return colours


# ---------------------------------------------------------------------------
# Colour and noise helpers
# ---------------------------------------------------------------------------

def _c(value) -> np.ndarray:
    return np.asarray(value, dtype=np.float64)


def _mix(a, b, t) -> np.ndarray:
    return _c(a) * (1.0 - t) + _c(b) * t


def _rgb(value) -> Tuple[int, int, int]:
    return tuple(int(v) for v in np.clip(np.rint(_c(value)), 0, 255))


def _smooth(edge0, edge1, x):
    t = np.clip((x - edge0) / (edge1 - edge0), 0.0, 1.0)
    return t * t * (3.0 - 2.0 * t)


def _ramp(value: np.ndarray, stops: Sequence[Tuple[float, Any]]) -> np.ndarray:
    """Colours along a ramp of (position, colour) stops, per pixel."""
    positions = np.array([p for p, _ in stops], dtype=np.float64)
    colours = np.array([_c(c) for _, c in stops], dtype=np.float64)
    out = np.empty(value.shape + (3,), dtype=np.float64)
    for channel in range(3):
        out[..., channel] = np.interp(value, positions, colours[:, channel])
    return out


def _bands(value: np.ndarray, levels: int, softness: float, keep: float) -> np.ndarray:
    """Soft tonal bands: a painter lays light in a few values, not a gradient."""
    scaled = np.clip(value, 0.0, 1.0) * levels
    floor = np.floor(scaled)
    stepped = (floor + _smooth(0.5 - softness, 0.5 + softness, scaled - floor)) / levels
    return np.clip(stepped * (1.0 - keep) + value * keep, 0.0, 1.0)


class _Canvas:
    """One stamp being painted: a supersampled picture in the stamp's own unit.

    ``unit`` is the stamp's size in output pixels (a tree's height, a glyph's
    width); points are given in that unit relative to the stamp's origin.
    """

    def __init__(self, target: Tuple[int, int], origin: Tuple[float, float], unit: float,
                 rng: np.random.Generator):
        self.ss = SUPERSAMPLE if max(target) < LARGE_PX else LARGE_SUPERSAMPLE if max(target) < HUGE_PX else 1
        self.target = target
        self.w, self.h = target[0] * self.ss, target[1] * self.ss
        self.U = unit * self.ss
        self.ox, self.oy = origin
        self.rng = rng
        xs = (np.arange(self.w) + 0.5) / self.U - self.ox
        ys = (np.arange(self.h) + 0.5) / self.U - self.oy
        self.X, self.Y = np.meshgrid(xs, ys)
        self.rgb = np.zeros((self.h, self.w, 3), dtype=np.float64)
        self.alpha = np.zeros((self.h, self.w), dtype=np.float64)

    # -- geometry ---------------------------------------------------------

    def at(self, x, y) -> Tuple[float, float]:
        return ((x + self.ox) * self.U, (y + self.oy) * self.U)

    def px(self, points) -> list:
        return [self.at(x, y) for x, y in points]

    def polygon(self, points, blur: float = 0.0) -> np.ndarray:
        """A filled polygon as a 0..1 mask, softened by ``blur`` units."""
        mask = Image.new("L", (self.w, self.h), 0)
        ImageDraw.Draw(mask).polygon(self.px(points), fill=255)
        return self._soft(mask, blur)

    def ellipse(self, cx, cy, rx, ry, blur: float = 0.0) -> np.ndarray:
        mask = Image.new("L", (self.w, self.h), 0)
        ImageDraw.Draw(mask).ellipse([self.at(cx - rx, cy - ry), self.at(cx + rx, cy + ry)], fill=255)
        return self._soft(mask, blur)

    def _soft(self, mask: Image.Image, blur: float) -> np.ndarray:
        radius = blur * self.U
        if radius > 0.35:
            mask = mask.filter(ImageFilter.GaussianBlur(float(radius)))
        return np.asarray(mask, dtype=np.float64) / 255.0

    def blur(self, field: np.ndarray, radius: float) -> np.ndarray:
        """A Gaussian blur of a 0..1 field, ``radius`` in units."""
        image = Image.fromarray(np.rint(np.clip(field, 0.0, 1.0) * 255).astype(np.uint8), "L")
        radius *= self.U
        if radius > 0.35:
            image = image.filter(ImageFilter.GaussianBlur(float(radius)))
        return np.asarray(image, dtype=np.float64) / 255.0

    def soften(self, field: np.ndarray, radius: float) -> np.ndarray:
        """A smooth copy of a float field (reduced and enlarged again), for
        rounding a height field's creases; ``radius`` in units."""
        step = radius * self.U
        if step < 1.5:
            return field
        small = (max(2, int(self.w / step)), max(2, int(self.h / step)))
        image = Image.fromarray(np.asarray(field, dtype=np.float32), mode="F")
        image = image.resize(small, Image.Resampling.BOX).resize((self.w, self.h), Image.Resampling.BICUBIC)
        return np.asarray(image, dtype=np.float64)

    def noise(self, cells: float, octaves: int = 1) -> np.ndarray:
        """Smooth value noise in about [-1, 1]; ``cells`` features per unit."""
        total = np.zeros((self.h, self.w), dtype=np.float64)
        amplitude, norm = 1.0, 0.0
        for _ in range(octaves):
            step = max(1.5, self.U / max(cells, 1e-6))
            rows, columns = int(self.h / step) + 3, int(self.w / step) + 3
            grid = self.rng.uniform(-1.0, 1.0, (rows, columns)).astype(np.float32)
            big = Image.fromarray(grid, mode="F").resize(
                (int(columns * step), int(rows * step)), Image.Resampling.BICUBIC)
            total += np.asarray(big, dtype=np.float64)[:self.h, :self.w] * amplitude
            norm += amplitude
            amplitude *= 0.5
            cells *= 2.0
        return np.clip(total / norm * 1.4, -1.0, 1.0)

    def grain(self) -> np.ndarray:
        """Paper tooth at about a pixel and a half of the finished stamp."""
        step = self.ss * 1.5
        rows, columns = int(self.h / step) + 2, int(self.w / step) + 2
        grid = self.rng.uniform(-1.0, 1.0, (rows, columns)).astype(np.float32)
        big = Image.fromarray(grid, mode="F").resize(
            (int(columns * step), int(rows * step)), Image.Resampling.BILINEAR)
        return np.asarray(big, dtype=np.float64)[:self.h, :self.w]

    # -- paint ------------------------------------------------------------

    def lay(self, mask: np.ndarray, colour, opacity: float = 1.0) -> None:
        """Lay paint over what is there: ``colour`` is one colour or a field."""
        a = np.clip(mask * opacity, 0.0, 1.0)
        colour = _c(colour)
        if colour.ndim == 1:
            colour = colour[None, None, :]
        out = a + self.alpha * (1.0 - a)
        safe = np.maximum(out, 1e-6)[..., None]
        self.rgb = (colour * a[..., None] + self.rgb * (self.alpha * (1.0 - a))[..., None]) / safe
        self.alpha = out

    def strokes(self, marks, clip: Optional[np.ndarray] = None, coverage: bool = False) -> None:
        """Brush strokes, each ``(points, width, colour, opacity)`` in units.

        Strokes are tapered polygons along a smoothed path, laid one over
        another. With ``clip`` they stay inside that mask (paint dragged past
        a silhouette is wiped off). Without ``coverage`` they only colour
        paint already laid; with it they add to the stamp's own shape, as
        leaves at a crown's edge or a reed against the sky do.
        """
        for points, width, colour, opacity in marks:
            outline = self._tapered(points, width)
            if len(outline) < 3:
                continue
            xs = [p[0] for p in outline]
            ys = [p[1] for p in outline]
            x0, y0 = max(int(math.floor(min(xs))), 0), max(int(math.floor(min(ys))), 0)
            x1, y1 = min(int(math.ceil(max(xs))) + 1, self.w), min(int(math.ceil(max(ys))) + 1, self.h)
            if x1 <= x0 or y1 <= y0:
                continue
            mask = Image.new("L", (x1 - x0, y1 - y0), 0)
            ImageDraw.Draw(mask).polygon([(x - x0, y - y0) for x, y in outline], fill=255)
            a = np.asarray(mask, dtype=np.float64) * (min(max(opacity, 0.0), 1.0) / 255.0)
            if clip is not None:
                a = a * clip[y0:y1, x0:x1]
            colour = _c(colour)[None, None, :]
            rgb = self.rgb[y0:y1, x0:x1]
            if coverage:
                alpha = self.alpha[y0:y1, x0:x1]
                out = a + alpha * (1.0 - a)
                self.rgb[y0:y1, x0:x1] = (colour * a[..., None] + rgb * (alpha * (1.0 - a))[..., None]) \
                    / np.maximum(out, 1e-6)[..., None]
                self.alpha[y0:y1, x0:x1] = out
            else:
                self.rgb[y0:y1, x0:x1] = rgb * (1.0 - a[..., None]) + colour * a[..., None]

    def _tapered(self, points, width) -> list:
        """A brush mark's outline: fat just after it lands, thin as it lifts."""
        pts = np.array([self.at(x, y) for x, y in points], dtype=np.float64)
        if len(pts) == 2:
            pts = np.array([pts[0], (pts[0] * 2 + pts[1]) / 3, (pts[0] + pts[1] * 2) / 3, pts[1]])
        elif len(pts) == 3:
            t = np.linspace(0.0, 1.0, 7)[:, None]
            pts = (1 - t) ** 2 * pts[0] + 2 * (1 - t) * t * pts[1] + t ** 2 * pts[2]
        direction = np.gradient(pts, axis=0)
        length = np.maximum(np.hypot(direction[:, 0], direction[:, 1]), 1e-9)
        normal = np.stack([-direction[:, 1], direction[:, 0]], axis=1) / length[:, None]
        t = np.linspace(0.0, 1.0, len(pts))
        profile = np.minimum(1.0, 0.35 + 3.0 * t) * (1.0 - t) ** 0.6 + 0.08
        half = (width * self.U / 2.0) * profile
        left = pts + normal * half[:, None]
        right = pts - normal * half[:, None]
        return [tuple(p) for p in left] + [tuple(p) for p in right[::-1]]

    def sample(self, x: float, y: float) -> np.ndarray:
        px, py = self.at(x, y)
        i = int(np.clip(py, 0, self.h - 1))
        j = int(np.clip(px, 0, self.w - 1))
        return self.rgb[i, j]

    def inside(self, mask: np.ndarray, count: int, threshold: float = 0.5):
        """``count`` random points (in units) where ``mask`` is set."""
        rows, columns = np.nonzero(mask > threshold)
        if not len(rows):
            return []
        pick = self.rng.integers(0, len(rows), count)
        jitter = self.rng.uniform(-0.5, 0.5, (count, 2))
        xs = (columns[pick] + 0.5 + jitter[:, 0]) / self.U - self.ox
        ys = (rows[pick] + 0.5 + jitter[:, 1]) / self.U - self.oy
        return list(zip(xs, ys))

    # -- finishing --------------------------------------------------------

    def settle(self, floor: float, start: float) -> None:
        """Fade a stamp into the ground it stands on: from ``start`` down to
        the foot (y = 0) the paint thins to ``floor``, and below it to nothing."""
        self.alpha = self.alpha * (1.0 - (1.0 - floor) * _smooth(start, 0.0, self.Y)) \
            * (1.0 - _smooth(-0.015, 0.03, self.Y))

    def finish(self, edge: float = 0.22, grain: float = 0.06, wet: float = 0.012) -> Image.Image:
        """Wet edges, paper tooth and the reduction to the finished size."""
        # Nothing reaches the edge of the sprite: a soft shadow or plume cut
        # off there would show as a straight line on the sheet.
        margin = max(2.0, 0.015 * min(self.w, self.h))
        ramp_x = np.clip(np.minimum(np.arange(self.w) + 0.5, self.w - np.arange(self.w) - 0.5) / margin, 0.0, 1.0)
        ramp_y = np.clip(np.minimum(np.arange(self.h) + 0.5, self.h - np.arange(self.h) - 0.5) / margin, 0.0, 1.0)
        self.alpha = self.alpha * ramp_y[:, None] * ramp_x[None, :]
        alpha = self.alpha
        if edge > 0:
            # Pigment pools where a wash dries: the rim of a shape is darker.
            rim = np.clip(alpha - self.blur(alpha, wet), 0.0, 1.0)
            self.rgb = self.rgb * (1.0 - edge * np.clip(rim * 2.2, 0.0, 1.0))[..., None]
        if grain > 0:
            # The tooth shows in the washes, less in the palest paint.
            pale = np.clip(self.rgb.mean(axis=-1) / 255.0, 0.0, 1.0)
            self.rgb = self.rgb * (1.0 + grain * self.grain() * (1.0 - 0.6 * pale))[..., None]
        rgba = np.dstack([np.clip(self.rgb, 0, 255), np.clip(alpha, 0.0, 1.0) * 255.0])
        # Premultiplied through the reduction, so dark fringes do not appear
        # where colour meets transparency.
        pre = rgba.copy()
        pre[..., :3] *= alpha[..., None]
        big = Image.fromarray(np.rint(pre).astype(np.uint8), "RGBa")
        small = big.resize(self.target, Image.Resampling.LANCZOS)
        return small.convert("RGBA")


def _normals(height: np.ndarray, canvas: _Canvas, strength: float = 1.0) -> np.ndarray:
    """Lambert light on a height field given in units."""
    gy, gx = np.gradient(height * canvas.U * strength)
    nz = np.ones_like(height)
    norm = np.sqrt(gx * gx + gy * gy + 1.0)
    return (-gx * LIGHT[0] - gy * LIGHT[1] + nz * LIGHT[2]) / norm


def _polyline_distance(X, Y, points) -> Tuple[np.ndarray, np.ndarray]:
    """Distance from every pixel to a polyline, and how far along it (0..1)
    the nearest point lies."""
    pts = np.asarray(points, dtype=np.float64)
    lengths = np.hypot(*(pts[1:] - pts[:-1]).T)
    total = max(float(lengths.sum()), 1e-9)
    start = np.concatenate([[0.0], np.cumsum(lengths)])[:-1]
    best = np.full(X.shape, np.inf)
    along = np.zeros(X.shape)
    for (x0, y0), (x1, y1), s0, length in zip(pts[:-1], pts[1:], start, lengths):
        dx, dy = x1 - x0, y1 - y0
        t = np.clip(((X - x0) * dx + (Y - y0) * dy) / max(dx * dx + dy * dy, 1e-12), 0.0, 1.0)
        d = np.hypot(X - (x0 + t * dx), Y - (y0 + t * dy))
        closer = d < best
        best = np.where(closer, d, best)
        along = np.where(closer, (s0 + t * length) / total, along)
    return best, along


def _faces(canvas, spurs, reach: float = 0.2):
    """The light on a range's faces, from the spurs that divide them.

    Each pixel belongs to the face of its nearest spur: west of a spur the
    slope faces the light, east of it the slope turns away. Lit faces darken
    a little towards the valley they fall into; shaded faces pick up a little
    light reflected from across it. The spur itself is a soft edge, broken
    by the brush, not a ruled line. Returns the tone (0 shade .. 1 light) and
    which side of its spur each pixel lies on (+1 west, -1 east).
    """
    X, Y = canvas.X, canvas.Y
    best = np.full(X.shape, np.inf)
    signed = np.zeros(X.shape)
    along_best = np.zeros(X.shape)
    for line in spurs:
        pts = np.asarray(line, dtype=np.float64)
        for (x0, y0), (x1, y1) in zip(pts[:-1], pts[1:]):
            dx, dy = x1 - x0, y1 - y0
            t = np.clip(((X - x0) * dx + (Y - y0) * dy) / max(dx * dx + dy * dy, 1e-12), 0.0, 1.0)
            d = np.hypot(X - (x0 + t * dx), Y - (y0 + t * dy))
            cross = dx * (Y - y0) - dy * (X - x0)
            closer = d < best
            best = np.where(closer, d, best)
            signed = np.where(closer, np.where(cross >= 0, d, -d), signed)
            along_best = np.where(closer, t, along_best)
    ragged = 0.012 * canvas.noise(22.0, 2)
    west = _smooth(-0.01, 0.01, signed + ragged)
    lit = 0.82 - 0.26 * _smooth(0.0, reach, best)
    shade = 0.22 + 0.14 * _smooth(0.02, reach * 1.2, best)
    return shade + (lit - shade) * west, west * 2.0 - 1.0


def _jagged(rng, points, depth: int, roughness: float):
    """Midpoint displacement along a polyline: a ridge's small teeth."""
    pts = [tuple(p) for p in points]
    for level in range(depth):
        out = [pts[0]]
        for (x0, y0), (x1, y1) in zip(pts[:-1], pts[1:]):
            length = math.hypot(x1 - x0, y1 - y0)
            mx, my = (x0 + x1) / 2, (y0 + y1) / 2
            out += [(mx + rng.uniform(-0.2, 0.2) * length * roughness,
                     my + rng.uniform(-1.0, 1.0) * length * roughness), (x1, y1)]
        pts = out
        roughness *= 0.62
    return pts


def _curve(rng, x0, y0, dx, dy, length, bend=0.25):
    """A brush path: from a point, in a direction, curving a little."""
    norm = max(math.hypot(dx, dy), 1e-9)
    dx, dy = dx / norm, dy / norm
    b = rng.uniform(-bend, bend) * length
    return [(x0, y0), (x0 + dx * length / 2 - dy * b, y0 + dy * length / 2 + dx * b),
            (x0 + dx * length, y0 + dy * length)]


# ---------------------------------------------------------------------------
# The stamps
# ---------------------------------------------------------------------------

def _snap(px: int) -> int:
    if px <= SNAP_PX:
        return int(px)
    return int(round(SNAP_PX * SNAP_STEP ** round(math.log(px / SNAP_PX) / math.log(SNAP_STEP))))


class PaintedStamps:
    """Painted sprites, rendered once per size and shape and reused.

    The same calls as ``map_illustration.Stamps``; each returns ``(image,
    anchor_x, anchor_y)`` with the anchor where the stamp stands. Extents
    match the drawn stamps', so the layers' tile reach holds for both.
    """

    painted = True

    def __init__(self, seed: int, colours: Optional[Dict[str, Any]] = None):
        self.seed = int(seed)
        self.colours = painted_colours(None) if colours is None else colours
        self.cache: Dict[Any, Tuple[Image.Image, int, int]] = {}
        self.masters: Dict[Any, Tuple[Image.Image, int, int]] = {}

    def _rng(self, *streams) -> np.random.Generator:
        return np.random.default_rng([self.seed & 0xFFFFFFFF, PAINT_STREAM, *[int(s) for s in streams]])

    def _get(self, key, size: int, mirror: bool, builder):
        """A cached sprite ``size`` across (or tall), mirrored or not.

        Each subject is painted once per octave of size, at the octave's top,
        and reduced from there: a painting reduced by at most half keeps its
        brush marks crisp, and a 16K sheet paints each tree a couple of times
        instead of once for every pixel of height it comes in.
        """
        sized = (key, size, bool(mirror))
        if sized in self.cache:
            return self.cache[sized]
        master = min(MASTER_MAX, max(MASTER_MIN, 1 << (int(size) - 1).bit_length()))
        if (key, master) not in self.masters:
            self.masters[(key, master)] = builder(master)
        image, ax, ay = self.masters[(key, master)]
        if size != master:
            k = size / master
            image = image.resize((max(1, int(round(image.width * k))), max(1, int(round(image.height * k)))),
                                 Image.Resampling.LANCZOS)
            ax, ay = int(round(ax * k)), int(round(ay * k))
        if mirror:
            image, ax = image.transpose(Image.Transpose.FLIP_LEFT_RIGHT), image.width - 1 - ax
        if len(self.cache) >= CACHE_LIMIT:
            self.cache.clear()
        self.cache[sized] = (image, ax, ay)
        return self.cache[sized]

    # -- public calls -----------------------------------------------------

    def tree(self, kind: int, variant: int, height: int, mirror: bool):
        kind, variant = int(kind), int(variant) % VARIANTS
        return self._get(("tree", kind, variant), _snap(max(int(height), 2)), mirror,
                         lambda size: self._tree(kind, variant, size))

    def mountain(self, variant: int, width: int, snow: int, mirror: bool):
        variant, snow = int(variant) % VARIANTS, int(snow)
        return self._get(("mountain", variant, snow), _snap(max(int(width), 4)), mirror,
                         lambda size: self._mountain(variant, size, snow))

    def hill(self, variant: int, width: int, mirror: bool):
        variant = int(variant) % VARIANTS
        return self._get(("hill", variant), _snap(max(int(width), 4)), mirror, lambda size: self._hill(variant, size))

    def volcano(self, variant: int, width: int, mirror: bool):
        variant = int(variant) % VARIANTS
        return self._get(("volcano", variant), _snap(max(int(width), 4)), mirror, lambda size: self._volcano(variant, size))

    def dune(self, variant: int, width: int, mirror: bool):
        variant = int(variant) % VARIANTS
        return self._get(("dune", variant), _snap(max(int(width), 4)), mirror, lambda size: self._dune(variant, size))

    def place(self, kind: str, variant: int, width: int, mirror: bool):
        """A town, city, castle or ruin, ``width`` across."""
        variant = int(variant) % VARIANTS
        if kind not in PLACE_KINDS:
            raise ValueError("unknown place")
        return self._get(("place", kind, variant), _snap(max(int(width), 4)), mirror,
                         lambda size: self._place(kind, variant, size))

    # -- shared pieces ----------------------------------------------------

    def _shadow(self, canvas: _Canvas, cx, cy, rx, ry, strength=0.34):
        """A soft cast shadow, thrown east by the western light."""
        shade = canvas.ellipse(cx, cy, rx, ry, blur=ry * 1.2)
        canvas.lay(shade, _mix(self.colours["rock_ink"], (20, 30, 24), 0.5), strength)

    def _anchor(self, canvas: _Canvas) -> Tuple[int, int]:
        return (int(round(canvas.ox * canvas.U / canvas.ss)), int(round(canvas.oy * canvas.U / canvas.ss)))

    # -- mountains ----------------------------------------------------------

    def _mountain(self, variant: int, width: int, snow: int):
        colours = self.colours
        rng = self._rng(10, variant)
        target = (max(2, int(round(width * 1.24))), max(2, int(round(width * 0.94))))
        canvas = _Canvas(target, (0.62, 0.76), width, rng)
        base_y = 0.0
        X, Y = canvas.X, canvas.Y

        # The skyline: a summit, lesser peaks on either side, teeth between.
        summit = (rng.uniform(-0.14, 0.14), rng.uniform(-0.68, -0.54))
        peaks = [summit]
        for side in (-1, 1):
            for index in range(1 + int(rng.random() < 0.6)):
                px = summit[0] + side * rng.uniform(0.16, 0.26) * (index + 1)
                if abs(px) > 0.4:
                    continue
                py = summit[1] + rng.uniform(0.12, 0.26) * (index + 1)
                peaks.append((px, min(py, -0.22)))
        peaks.sort()
        # Shoulders carry the flanks out to the foot, so the mass sits broad.
        peaks = [(-0.42, -0.1 - rng.uniform(0.0, 0.06))] + peaks + [(0.42, -0.1 - rng.uniform(0.0, 0.06))]
        skyline = [(-0.5, base_y)]
        for (x0, y0), (x1, y1) in zip([(-0.5, base_y)] + peaks, peaks + [(0.5, base_y)]):
            saddle = ((x0 + x1) / 2 + rng.uniform(-0.03, 0.03), max(y0, y1) + rng.uniform(0.03, 0.07))
            skyline += [saddle, (x1, y1)]
        skyline = _jagged(rng, skyline[:-1] + [(0.5, base_y)], 3, 0.13)
        skyline = [(x, min(y, base_y)) for x, y in skyline]
        silhouette = canvas.polygon(skyline + [(0.5, 0.6), (-0.5, 0.6)], blur=0.004)
        # Dry-brush edge: the rim breaks up a little.
        silhouette = np.clip(silhouette * (1.0 + 0.25 * canvas.noise(40.0)), 0.0, 1.0)

        # Spurs run from each peak down to the foot and divide the lit faces
        # from the shaded ones.
        spur_lines = []
        for rank, (px, py) in enumerate(peaks):
            main = rank == peaks.index(summit)
            outward = -1.0 if px < summit[0] else 1.0 if px > summit[0] else rng.choice([-1.0, 1.0])
            spreads = [rng.uniform(0.05, 0.3)] + [outward * rng.uniform(0.45, 0.95)] * int(main or rng.random() < 0.5)
            if main:
                spreads.append(-outward * rng.uniform(0.45, 0.95))
            for spread in spreads:
                end = (px + spread * 0.45 + rng.uniform(-0.04, 0.04), base_y + 0.04)
                mid = ((px + end[0]) / 2 + rng.uniform(-0.04, 0.04), (py + end[1]) / 2 + rng.uniform(-0.03, 0.03))
                spur_lines.append(_jagged(rng, [(px, py), mid, end], 2, 0.06))
                if main and len(spreads) and spread == spreads[0]:
                    crease = spur_lines[-1]
        tone, side = _faces(canvas, spur_lines)
        # The whole eastern flank, beyond the summit's own spur, turns away.
        _, main_side = _faces(canvas, [crease], reach=1.0)
        tone = tone * (0.6 + 0.2 * (main_side + 1.0))
        # Upper slopes catch more sky; the foot sits in its own shadow.
        tone = np.clip(tone + 0.12 * _smooth(-0.2, -0.7, Y) - 0.1 * _smooth(-0.25, 0.0, Y), 0.0, 1.0)
        tone = _bands(tone, 4, 0.22, 0.4)

        ink = _c(colours["rock_ink"])
        # Light falls warm and shadow runs cool, from the look's own colours.
        cool = _mix(colours["rock_shade"], colours["crack"], 0.3)
        earth = _mix(colours["rock_lit"], self.colours["trees"]["dead"][0], 0.35)
        warm = _mix(colours["rock_lit"], colours["sand_lit"], 0.3)
        rock = _ramp(tone, [(0.0, _mix(cool, ink, 0.6)), (0.25, _mix(cool, ink, 0.2)), (0.45, earth),
                            (0.7, warm), (1.0, _mix(warm, colours["snow_lit"], 0.55))])
        wander = canvas.noise(2.5, 1)
        rock = rock * (1.0 + 0.035 * wander)[..., None]
        foot = _smooth(-0.18, 0.02, Y) * 0.35
        rock = _mix(rock, _c(colours["rock_foot"]) * (0.8 + 0.3 * tone)[..., None], foot[..., None])

        if snow > 0:
            fraction = {1: 0.22, 2: 0.4, 3: 0.62}[min(snow, 3)]
            line_y = summit[1] + fraction * (base_y - summit[1])
            reach = 0.0
            for line in spur_lines:
                distance, along = _polyline_distance(X, Y, line)
                reach = np.maximum(reach, 0.14 * np.exp(-distance / 0.025) * (1.0 - along))
            limit = line_y + reach + 0.03 * canvas.noise(14.0, 2)
            snowy = _smooth(0.0, 0.02, limit - Y)
            shadow = _mix(colours["snow_shade"], colours["crack"], 0.45)
            white = _ramp(tone, [(0.0, _mix(shadow, colours["rock_shade"], 0.35)), (0.3, shadow),
                                 (0.55, colours["snow_shade"]), (0.75, colours["snow_lit"]),
                                 (1.0, _mix(colours["snow_lit"], (255, 255, 255), 0.6))])
            rock = _mix(rock, white, snowy[..., None])

        self._shadow(canvas, 0.08, 0.02, 0.44, 0.06)
        canvas.lay(silhouette, rock)

        # Brush strokes down the fall line, in the colours beneath them.
        marks = []
        count = int(np.clip(width * 1.0, 24, 220))
        for x, y in canvas.inside(silhouette, count, 0.8):
            i, j = [int(v) for v in np.clip(canvas.at(x, y)[::-1], 0, [canvas.h - 1, canvas.w - 1])]
            base = canvas.rgb[i, j]
            west = side[i, j]
            shade = rng.uniform(0.94, 1.1) if west > 0 else rng.uniform(0.86, 1.02)
            marks.append((_curve(rng, x, y, -0.55 * west, 1.0, rng.uniform(0.06, 0.13), 0.15),
                          rng.uniform(0.01, 0.02), base * shade, rng.uniform(0.25, 0.45)))
        canvas.strokes(marks, clip=silhouette)

        # A broken ink line along the skyline, heavier on the shaded side.
        line = []
        for (x0, y0), (x1, y1) in zip(skyline[:-1], skyline[1:]):
            if rng.random() < 0.18 or min(y0, y1) > -0.05:
                continue
            weight = 0.008 + 0.007 * (x0 > summit[0])
            line.append(([(x0, y0), (x1, y1)], weight, _mix(ink, colours["rock_shade"], 0.25), rng.uniform(0.35, 0.7)))
        canvas.strokes(line, coverage=True)
        canvas.settle(0.35, -0.06)
        image = canvas.finish(edge=0.2, grain=0.045)
        return image, *self._anchor(canvas)

    # -- hills --------------------------------------------------------------

    def _hill(self, variant: int, width: int):
        colours = self.colours
        rng = self._rng(20, variant)
        target = (max(2, int(round(width * 1.1))), max(2, int(round(width * 0.5))))
        canvas = _Canvas(target, (0.55, 0.38), width, rng)
        X, Y = canvas.X, canvas.Y
        rise = rng.uniform(0.24, 0.32)
        crest = rng.uniform(-0.12, 0.08)
        profile = []
        for x in np.linspace(-0.5, 0.5, 17):
            half = (crest + 0.5) if x < crest else (0.5 - crest)
            t = min(abs(x - crest) / max(half, 1e-6), 1.0)
            profile.append((x, -rise * math.cos(t * math.pi / 2) ** 0.75 + rng.uniform(-0.008, 0.008)))
        profile = _jagged(rng, profile, 2, 0.06)
        silhouette = canvas.polygon(profile + [(0.5, 0.6), (-0.5, 0.6)], blur=0.006)
        # A rounded form: the light turns softly away across the crest, with
        # the terminator a little ragged where the brush broke it.
        across = X - crest - 0.35 * (Y + rise) + 0.02 * canvas.noise(12.0, 2)
        tone = 0.78 - 0.5 * _smooth(-0.12, 0.2, across) + 0.08 * _smooth(0.1, 0.35, across)
        tone = np.clip(tone + 0.1 * _smooth(-rise * 0.4, -rise, Y) - 0.08 * _smooth(-0.08, 0.0, Y), 0.0, 1.0)
        tone = _bands(tone, 3, 0.4, 0.65)
        ink = _c(colours["hill_ink"])
        paint = _ramp(tone, [(0.0, _mix(colours["hill_shade"], ink, 0.55)), (0.3, _mix(colours["hill_shade"], ink, 0.2)),
                             (0.6, colours["hill_lit"]), (1.0, _mix(colours["hill_lit"], colours["sand_lit"], 0.45))])
        paint = paint * (1.0 + 0.05 * canvas.noise(4.0, 2))[..., None]
        self._shadow(canvas, 0.1, 0.02, 0.5, 0.06, 0.26)
        canvas.lay(silhouette, paint)
        marks = []
        for x, y in canvas.inside(silhouette, int(np.clip(width * 0.8, 14, 120)), 0.8):
            base = canvas.sample(x, y)
            marks.append((_curve(rng, x, y, 1.0, rng.uniform(-0.15, 0.25), rng.uniform(0.06, 0.13), 0.12),
                          rng.uniform(0.01, 0.02), base * rng.uniform(0.84, 1.12), rng.uniform(0.3, 0.5)))
        canvas.strokes(marks, clip=silhouette)
        rim = [(p, 0.007, _mix(ink, colours["hill_shade"], 0.3), rng.uniform(0.3, 0.55))
               for p in zip(profile[:-1], profile[1:]) if rng.random() > 0.25]
        canvas.strokes([([a, b], w, c, o) for (a, b), w, c, o in rim], coverage=True)
        canvas.settle(0.2, -0.1)
        return canvas.finish(edge=0.16, grain=0.06), *self._anchor(canvas)

    # -- volcanoes ----------------------------------------------------------

    def _volcano(self, variant: int, width: int):
        colours = self.colours
        rng = self._rng(30, variant)
        target = (max(2, int(round(width * 1.24))), max(2, int(round(width * 1.44))))
        canvas = _Canvas(target, (0.62, 1.26), width, rng)
        X, Y = canvas.X, canvas.Y
        top = -rng.uniform(0.46, 0.54)
        crater = rng.uniform(0.08, 0.12)
        left = [(-0.5, 0.0), (-0.3, -0.1 + rng.uniform(-0.02, 0.02)), (-0.17, top * 0.62), (-crater, top)]
        right = [(crater, top), (0.17, top * 0.62), (0.31, -0.1 + rng.uniform(-0.02, 0.02)), (0.5, 0.0)]
        rim = [(-crater, top), (-crater * 0.4, top + 0.025), (crater * 0.4, top + 0.02), (crater, top)]
        outline = _jagged(rng, left, 2, 0.1) + _jagged(rng, right, 2, 0.1)[1:]
        silhouette = canvas.polygon(outline + [(0.5, 0.6), (-0.5, 0.6)], blur=0.004)

        # Smoke first, so the cone stands in front of its own plume.
        drift = rng.uniform(0.12, 0.3) * (1 if variant % 2 else -1)
        smoke = _c(colours["smoke"])
        for t in np.linspace(0.0, 1.0, 6):
            cx, cy = drift * t ** 1.2 + rng.uniform(-0.03, 0.03), top - 0.08 - 0.42 * t
            r = 0.06 + 0.11 * t
            puff = canvas.ellipse(cx, cy, r, r * 0.82, blur=r * 0.12)
            # Each puff is a lit ball: pale to the west, shaded to the east.
            shade = np.clip(((X - cx) * 0.8 + (Y - cy) * 0.4) / r, -1.0, 1.0)
            colour = _mix(_mix(smoke, (255, 255, 255), 0.3), _mix(smoke, colours["volcano_shade"], 0.45),
                          _smooth(-0.4, 0.8, shade)[..., None])
            canvas.lay(puff, colour, 0.9 - 0.4 * t)

        # Gullies run from the rim to the foot; the western flank takes the light.
        spurs = []
        for index, spread in enumerate(np.linspace(-0.85, 0.85, 5) + rng.uniform(-0.1, 0.1, 5)):
            start = (np.clip(spread, -1, 1) * crater * 0.9, top + 0.02)
            end = (spread * 0.5 + rng.uniform(-0.04, 0.04), 0.04)
            spurs.append(_jagged(rng, [start, ((start[0] + end[0]) / 2, (start[1] + end[1]) / 2), end], 2, 0.05))
        tone, _ = _faces(canvas, spurs, reach=0.12)
        _, main_side = _faces(canvas, [[(0.0, top), (rng.uniform(0.0, 0.08), 0.04)]], reach=1.0)
        tone = tone * (0.6 + 0.2 * (main_side + 1.0))
        tone = _bands(np.clip(tone + 0.08 * _smooth(-0.1, top, Y), 0.0, 1.0), 4, 0.22, 0.4)
        ink = _c(colours["volcano_ink"])
        paint = _ramp(tone, [(0.0, _mix(colours["volcano_shade"], ink, 0.5)), (0.35, colours["volcano_shade"]),
                             (0.72, colours["volcano_lit"]), (1.0, _mix(colours["volcano_lit"], colours["smoke"], 0.35))])
        foot = _smooth(-0.22, 0.02, Y) * 0.6
        paint = _mix(paint, _c(colours["rock_foot"]) * (0.75 + 0.3 * tone)[..., None], foot[..., None])
        self._shadow(canvas, 0.08, 0.02, 0.44, 0.06)
        canvas.lay(silhouette, paint)
        marks = []
        for x, y in canvas.inside(silhouette, int(np.clip(width, 24, 200)), 0.8):
            base = canvas.sample(x, y)
            marks.append((_curve(rng, x, y, np.sign(x) * 0.5 + rng.uniform(-0.1, 0.1), 1.0, rng.uniform(0.05, 0.1)),
                          rng.uniform(0.012, 0.024), base * rng.uniform(0.8, 1.12), rng.uniform(0.3, 0.55)))
        canvas.strokes(marks, clip=silhouette)
        # Lava down the flanks, glowing at the crater.
        lava = []
        for side in (-1, 1):
            for _ in range(1 + int(rng.integers(0, 2))):
                x0 = side * crater * rng.uniform(0.2, 0.8)
                length = rng.uniform(0.18, 0.36)
                path = [(x0, top + 0.01), (x0 + side * length * 0.25, top + length * 0.5),
                        (x0 + side * length * rng.uniform(0.35, 0.6), top + length)]
                lava.append((path, rng.uniform(0.018, 0.028), ill.LAVA, 0.9))
        glow = canvas.ellipse(0.0, top, crater * 2.2, 0.1, blur=0.05)
        canvas.lay(glow * silhouette, ill.LAVA, 0.5)
        canvas.strokes(lava, clip=silhouette)
        canvas.lay(canvas.ellipse(0.0, top + 0.004, crater * 1.05, 0.03, blur=0.006), ill.LAVA)
        canvas.lay(canvas.ellipse(0.0, top + 0.004, crater * 0.5, 0.014, blur=0.005), ill.LAVA_CORE)
        canvas.strokes([([a, b], 0.007, _mix(ink, colours["volcano_shade"], 0.2), rng.uniform(0.35, 0.7))
                        for a, b in zip(outline[:-1], outline[1:]) if rng.random() > 0.2], coverage=True)
        del rim
        canvas.settle(0.2, -0.12)
        return canvas.finish(edge=0.18, grain=0.07), *self._anchor(canvas)

    # -- dunes --------------------------------------------------------------

    def _dune(self, variant: int, width: int):
        colours = self.colours
        rng = self._rng(40, variant)
        target = (max(2, int(round(width * 1.1))), max(2, int(round(width * 0.5))))
        canvas = _Canvas(target, (0.55, 0.38), width, rng)
        X, Y = canvas.X, canvas.Y
        rise = rng.uniform(0.18, 0.24)
        crest = rng.uniform(0.02, 0.14)
        back = [(-0.5, 0.0), (-0.3, -rise * 0.35), (-0.1, -rise * 0.85), (crest, -rise)]
        face = [(crest, -rise), (crest + 0.12, -rise * 0.55), (0.34, -rise * 0.12), (0.5, 0.0)]
        outline = _jagged(rng, back, 2, 0.05) + face[1:]
        silhouette = canvas.polygon(outline + [(0.5, 0.6), (-0.5, 0.6)], blur=0.006)
        slip = canvas.polygon([(crest, -rise), (crest + 0.12, -rise * 0.55), (0.34, -rise * 0.12), (0.5, 0.0),
                               (0.2, 0.02), (crest - 0.02, -rise * 0.3)], blur=0.01)
        tone = np.clip(0.8 - 0.62 * slip + 0.06 * canvas.noise(5.0, 2) + 0.1 * _smooth(0.0, -rise, Y), 0.0, 1.0)
        tone = _bands(tone, 3, 0.2, 0.4)
        paint = _ramp(tone, [(0.0, _mix(colours["sand_shade"], colours["rock_ink"], 0.3)), (0.35, colours["sand_shade"]),
                             (0.7, colours["sand"]), (1.0, colours["sand_lit"])])
        self._shadow(canvas, 0.12, 0.02, 0.48, 0.05, 0.2)
        canvas.lay(silhouette, paint)
        ripples = []
        for index in range(int(np.clip(width * 0.12, 3, 12))):
            y = -rise * rng.uniform(0.1, 0.8)
            x = -0.45 + rng.uniform(0.0, 0.4) + (-y / rise) * 0.3
            ripples.append((_curve(rng, x, y, 1.0, -0.25, rng.uniform(0.12, 0.25), 0.2), rng.uniform(0.008, 0.014),
                            _mix(colours["sand_shade"], colours["sand"], 0.3), 0.45))
        canvas.strokes(ripples, clip=silhouette)
        canvas.strokes([([(crest - 0.2, -rise * 0.8), (crest, -rise), (crest + 0.1, -rise * 0.7)], 0.01,
                         _mix(colours["sand_shade"], colours["rock_ink"], 0.3), 0.55)])
        canvas.settle(0.25, -0.06)
        return canvas.finish(edge=0.1, grain=0.06), *self._anchor(canvas)

    # -- trees --------------------------------------------------------------

    def _tree(self, kind: int, variant: int, height: int):
        name = TREE_KINDS[kind]
        rng = self._rng(50, kind, variant)
        target = (max(2, int(round(height * 1.55))), max(2, int(round(height * 1.25))))
        canvas = _Canvas(target, (0.7, 0.02), height, rng)
        if name == "pine":
            self._pine(canvas, rng, variant)
        elif name == "dead":
            self._dead(canvas, rng, variant)
        elif name == "marsh":
            self._reeds(canvas, rng, variant)
        elif name == "grass":
            self._grass(canvas, rng, variant)
        elif name == "swamp":
            self._swamp(canvas, rng, variant)
        else:
            self._crown_tree(canvas, rng, variant, name)
        return canvas.finish(edge=0.18, grain=0.05, wet=0.03), int(round(height * 0.7)), int(round(height * 1.0))

    def _palette(self, name):
        fill, lit, ink, trunk = self.colours["trees"][name]
        return _c(fill), _c(lit), _c(ink), _c(trunk)

    def _trunk(self, canvas, rng, top, bottom, width, colour, lean=0.0):
        body = canvas.polygon([(-width / 2 + lean, top), (width / 2 + lean, top), (width * 0.7, bottom), (-width * 0.7, bottom)])
        shade = np.clip((canvas.X + width * 0.1) / (width * 0.6), 0.0, 1.0)
        canvas.lay(body, _mix(colour * 1.15, colour * 0.6, shade[..., None]))

    def _crown(self, canvas, rng, blobs, fill, lit, ink, highlight=0.3):
        """Leaf masses: rounded lumps lit from the west, dabbed with leaves."""
        X, Y = canvas.X, canvas.Y
        height = np.full(X.shape, -1.0)
        for cx, cy, r in blobs:
            d2 = ((X - cx) ** 2 + ((Y - cy) * 1.08) ** 2) / (r * r)
            height = np.maximum(height, np.sqrt(np.clip(1.0 - d2, 0.0, None)) * r - np.where(d2 > 1, 1.0, 0.0))
        edge_noise = 0.05 * canvas.noise(18.0, 2)
        shape = np.clip((height + 0.02 + edge_noise * 0.4) / 0.03, 0.0, 1.0)
        light = np.clip(_normals(np.maximum(height, 0.0), canvas, 1.0), 0.0, 1.0)
        # Lumps deep in the crown sit in the shade of those around them.
        depth = _smooth(-0.1, 0.35, canvas.Y - min(cy - r for cx, cy, r in blobs))
        light = light * (1.0 - 0.25 * depth)
        tone = _bands(light, 4, 0.2, 0.3)
        paint = _ramp(tone, [(0.0, _mix(fill, ink, 0.55)), (0.35, _mix(fill, ink, 0.2)), (0.62, fill),
                             (0.85, lit), (1.0, _mix(lit, (250, 246, 200), highlight))])
        paint = paint * (1.0 + 0.06 * canvas.noise(6.0, 2))[..., None]
        canvas.lay(shape, paint)
        # Leaves: short fat dabs, lighter to the west, darker to the east.
        marks = []
        count = int(np.clip(canvas.U / canvas.ss * 2.2, 18, 220))
        for x, y in canvas.inside(shape, count, 0.3):
            base = canvas.sample(x, y)
            angle = rng.uniform(-0.8, 0.8) + math.pi * 0.5
            length = rng.uniform(0.06, 0.12)
            colour = base * rng.uniform(0.82, 1.18)
            marks.append((_curve(rng, x, y, math.cos(angle) * 0.4, math.sin(angle) * 0.3 - 0.2, length, 0.3),
                          rng.uniform(0.05, 0.08), colour, rng.uniform(0.45, 0.75)))
        canvas.strokes(marks, coverage=True)
        return shape

    def _crown_tree(self, canvas, rng, variant, name):
        fill, lit, ink, trunk = self._palette(name)
        tropical = name == "tropical"
        self._shadow(canvas, 0.2, 1.0, 0.4, 0.07, 0.3)
        trunk_top = 0.55 if tropical else 0.66
        self._trunk(canvas, rng, trunk_top, 1.0, 0.07 if tropical else 0.08, trunk, rng.uniform(-0.03, 0.03))
        if tropical and variant % 2:
            # A palm: fronds arching from one crown, over a smaller canopy.
            blobs = [(rng.uniform(-0.05, 0.05), 0.42, 0.16)]
            self._crown(canvas, rng, blobs, fill, lit, ink, 0.35)
            fronds = []
            for angle in np.linspace(-2.9, -0.25, 7) + rng.uniform(-0.12, 0.12, 7):
                length = rng.uniform(0.34, 0.46)
                tip = (math.cos(angle) * length, 0.3 + math.sin(angle) * length * 0.55 + 0.12)
                mid = (tip[0] * 0.55, 0.3 + math.sin(angle) * length * 0.55 - 0.05)
                shade = 1.15 if math.cos(angle) < 0 else 0.8
                fronds.append(([(0.0, 0.3), mid, tip], 0.07, fill * shade, 0.9))
                fronds.append(([(0.0, 0.3), mid, tip], 0.025, lit * shade, 0.8))
            canvas.strokes(fronds, coverage=True)
            return
        wide = 1.2 if tropical else 1.0
        count = 7 + variant % 3
        blobs = [(0.0, 0.44, 0.34 * wide)]
        for index in range(count):
            angle = math.pi * (-0.08 + 1.16 * index / max(count - 1, 1)) + rng.uniform(-0.12, 0.12)
            reach = rng.uniform(0.22, 0.32)
            blobs.append((math.cos(angle) * reach * 1.2 * wide, 0.5 - math.sin(angle) * reach + (0.04 if tropical else 0.0),
                          rng.uniform(0.15, 0.22) * (1.1 if tropical else 1.0)))
        self._crown(canvas, rng, blobs, fill, lit, ink, 0.4 if tropical else 0.3)

    def _pine(self, canvas, rng, variant):
        fill, lit, ink, trunk = self._palette("pine")
        X, Y = canvas.X, canvas.Y
        self._shadow(canvas, 0.14, 1.0, 0.3, 0.06, 0.3)
        self._trunk(canvas, rng, 0.78, 1.0, 0.07, trunk)
        tiers = 4 + variant % 3
        slim = rng.uniform(0.36, 0.44)
        tops = np.linspace(0.04, 0.62, tiers)
        shape = np.zeros(X.shape)
        tone = np.zeros(X.shape)
        for index, top in enumerate(tops):
            bottom = top + 0.26 + 0.04 * index / tiers
            half = slim * (0.35 + 0.65 * (index + 1) / tiers) * rng.uniform(0.92, 1.08)
            teeth = _jagged(rng, [(-half, bottom), (half, bottom + rng.uniform(-0.02, 0.02))], 2, 0.12)
            points = [(0.0, top), (half * 0.55, top + (bottom - top) * 0.55), (half + 0.03, bottom + 0.02)] + teeth[::-1] + \
                     [(-half - 0.03, bottom + 0.02), (-half * 0.55, top + (bottom - top) * 0.55)]
            tier = canvas.polygon(points, blur=0.006)
            # Each skirt is lit on its western side and darkens towards its hem,
            # where the next skirt down lies in its shadow.
            side = np.clip(0.5 - X / (2.2 * half + 1e-6), 0.0, 1.0)
            hem = _smooth(top, bottom + 0.02, Y)
            light = np.clip(0.12 + 0.9 * side - 0.32 * hem, 0.0, 1.0)
            tone = tone * (1.0 - tier) + light * tier
            shape = np.maximum(shape, tier)
        tone = _bands(tone + 0.06 * canvas.noise(10.0), 4, 0.2, 0.3)
        paint = _ramp(tone, [(0.0, _mix(fill, ink, 0.55)), (0.35, _mix(fill, ink, 0.2)), (0.6, fill),
                             (0.85, lit), (1.0, _mix(lit, (240, 246, 210), 0.25))])
        canvas.lay(shape, paint)
        needles = []
        for x, y in canvas.inside(shape, int(np.clip(canvas.U / canvas.ss * 2.0, 16, 180)), 0.5):
            base = canvas.sample(x, y)
            side = 1.0 if x >= 0 else -1.0
            needles.append((_curve(rng, x - side * 0.04, y - 0.03, side, 0.8, rng.uniform(0.07, 0.13), 0.15),
                            rng.uniform(0.025, 0.045), base * rng.uniform(0.8, 1.2), rng.uniform(0.45, 0.75)))
        canvas.strokes(needles, clip=np.clip(shape * 1.5, 0, 1))
        canvas.strokes([([(0.0, 0.06), (0.0, 0.01)], 0.03, fill, 0.9)], coverage=True)

    def _dead(self, canvas, rng, variant):
        fill, lit, ink, trunk = self._palette("dead")
        self._shadow(canvas, 0.14, 1.0, 0.26, 0.05, 0.22)
        marks = []
        lean = rng.uniform(-0.06, 0.06)

        def branch(x, y, angle, length, width, depth):
            if depth == 0 or length < 0.05:
                return
            ex, ey = x + math.cos(angle) * length, y + math.sin(angle) * length
            bend = rng.uniform(-0.2, 0.2) * length
            path = [(x, y), ((x + ex) / 2 - math.sin(angle) * bend, (y + ey) / 2 + math.cos(angle) * bend), (ex, ey)]
            marks.append((path, width, fill if math.cos(angle) > 0 else _mix(fill, lit, 0.5), 0.95))
            marks.append((path, width * 0.35, lit if math.cos(angle) <= 0 else _mix(fill, ink, 0.4), 0.7))
            for turn in (-1, 1):
                if rng.random() < 0.85:
                    branch(ex, ey, angle + turn * rng.uniform(0.35, 0.7), length * rng.uniform(0.55, 0.72),
                           width * 0.62, depth - 1)

        branch(0.0, 1.0, -math.pi / 2 + lean, 0.42, 0.11, 4 + variant % 2)
        canvas.strokes(marks, coverage=True)

    def _reeds(self, canvas, rng, variant):
        fill, lit, ink, water = self._palette("marsh")
        canvas.lay(canvas.ellipse(0.0, 1.0, 0.45, 0.05, blur=0.03), water, 0.55)
        canvas.strokes([([(-0.3, 1.0), (0.32, 1.0)], 0.02, _mix(water, (255, 255, 255), 0.45), 0.6)], coverage=True)
        blades = []
        count = 9 + variant % 4
        for index in range(count):
            x0 = rng.uniform(-0.14, 0.14)
            lean = -0.45 + 0.9 * index / (count - 1) + rng.uniform(-0.08, 0.08)
            length = rng.uniform(0.5, 0.85)
            tip = (x0 + lean * length * 0.7, 1.0 - length)
            mid = (x0 + lean * length * 0.25, 1.0 - length * 0.55)
            colour = [fill, lit, _mix(fill, ink, 0.3), _mix(lit, (220, 200, 120), 0.4)][int(rng.integers(0, 4))]
            blades.append(([(x0, 1.0), mid, tip], rng.uniform(0.04, 0.06), colour, 0.9))
            if rng.random() < 0.3:
                head = (tip[0] - lean * 0.06, tip[1] + 0.05)
                blades.append(([head, (head[0] - lean * 0.1, head[1] + 0.13)], 0.06, _mix(ink, (120, 70, 40), 0.5), 0.95))
        canvas.strokes(blades, coverage=True)

    def _grass(self, canvas, rng, variant):
        colours = self.colours
        palette = [_c(colours["grass_lit"]), _c(colours["grass"]), _c(colours["grass_dark"])]
        canvas.lay(canvas.ellipse(0.06, 1.0, 0.3, 0.04, blur=0.03), colours["grass_dark"], 0.3)
        blades = []
        count = 10 + variant % 5
        for index in range(count):
            x0 = rng.uniform(-0.18, 0.18)
            lean = -0.6 + 1.2 * index / (count - 1) + rng.uniform(-0.1, 0.1)
            length = rng.uniform(0.3, 0.6)
            tip = (x0 + lean * length, 1.0 - length * (1.0 - abs(lean) * 0.3))
            mid = (x0 + lean * length * 0.3, 1.0 - length * 0.6)
            shade = palette[0] if lean < -0.1 else palette[2] if lean > 0.3 else palette[1]
            blades.append(([(x0, 1.0), mid, tip], rng.uniform(0.045, 0.07), shade * rng.uniform(0.9, 1.1), 0.9))
        canvas.strokes(blades, coverage=True)

    def _swamp(self, canvas, rng, variant):
        colours = self.colours
        fill, lit, ink = _c(colours["willow"]), _c(colours["willow_lit"]), _c(colours["willow_dark"])
        trunk = _c(self.colours["trees"]["dead"][3])
        water = _c(self.colours["trees"]["marsh"][3])
        canvas.lay(canvas.ellipse(0.04, 1.0, 0.46, 0.06, blur=0.03), water, 0.5)
        # Roots arch out of the water before the trunk rises.
        roots = []
        for side in (-1, 1):
            for spread in (0.14, 0.26):
                roots.append(([(side * 0.02, 0.8), (side * spread * 0.7, 0.86), (side * spread, 1.0)], 0.04, trunk * 0.85, 0.95))
        canvas.strokes(roots, coverage=True)
        self._trunk(canvas, rng, 0.4, 0.86, 0.1, trunk, rng.uniform(-0.03, 0.03))
        blobs = [(0.0, 0.34, 0.22), (-0.2, 0.4, 0.16), (0.2, 0.4, 0.16), (rng.uniform(-0.1, 0.1), 0.22, 0.16)]
        self._crown(canvas, rng, blobs, fill, lit, ink, 0.15)
        # Moss and leaves hang in strands below the crown.
        strands = []
        for index in range(12 + variant % 4):
            x = rng.uniform(-0.36, 0.36)
            y = 0.42 + rng.uniform(0.0, 0.1)
            length = rng.uniform(0.2, 0.38)
            colour = lit if x < -0.05 else _mix(fill, ink, 0.3)
            strands.append(([(x, y), (x + rng.uniform(-0.02, 0.02), y + length * 0.5), (x + rng.uniform(-0.04, 0.04), y + length)],
                            rng.uniform(0.025, 0.04), colour * rng.uniform(0.9, 1.1), 0.85))
        canvas.strokes(strands, coverage=True)

    # -- places -------------------------------------------------------------

    def _place(self, kind: str, variant: int, width: int):
        rng = self._rng(60, PLACE_KINDS.index(kind), variant)
        if kind in ("ruins", "castle"):
            target = (max(2, int(round(width * 1.2))), max(2, int(round(width * 1.0))))
            canvas = _Canvas(target, (0.6, 0.8), width, rng)
        else:
            # Settlements spread their ground wider and raise spires higher.
            target = (max(2, int(round(width * 1.3))), max(2, int(round(width * 1.25))))
            canvas = _Canvas(target, (0.65, 1.07), width, rng)
        if kind == "ruins":
            self._shadow(canvas, 0.1, 0.02, 0.5, 0.06, 0.26)
            self._ruins(canvas, rng, variant)
        else:
            getattr(self, "_" + kind)(canvas, rng, variant)
        self._brushwork(canvas, rng, int(np.clip(width * 1.2, 20, 260)))
        canvas.settle(0.85, -0.04)
        return canvas.finish(edge=0.3, grain=0.05, wet=0.015), *self._anchor(canvas)

    def _brushwork(self, canvas, rng, count):
        """Upright strokes over the finished masonry and roofs, in the colours
        beneath them, so no face is one flat fill."""
        body = np.clip((canvas.alpha - 0.6) / 0.3, 0.0, 1.0)
        marks = []
        for x, y in canvas.inside(body, count, 0.5):
            base = canvas.sample(x, y)
            marks.append((_curve(rng, x, y, rng.uniform(-0.2, 0.2), 1.0, rng.uniform(0.03, 0.06), 0.1),
                          rng.uniform(0.01, 0.018), base * rng.uniform(0.88, 1.12), rng.uniform(0.3, 0.5)))
        canvas.strokes(marks, clip=body)

    def _block(self, canvas, points, colour, opacity=1.0):
        canvas.lay(canvas.polygon(points, blur=0.0025), colour, opacity)

    def _opening(self, canvas, x, y, w, h, colour, arched=True):
        """A door or window: a dark slot, round-headed when ``arched``."""
        self._block(canvas, [(x - w / 2, y), (x + w / 2, y), (x + w / 2, y - h), (x - w / 2, y - h)], colour)
        if arched:
            canvas.lay(canvas.ellipse(x, y - h, w / 2, w / 2, blur=0.002), colour)

    def _ground(self, canvas, rng, rx, ry, cy, colour=None, opacity=0.75):
        """The trodden ground a place stands on: a soft wash of earth, lit
        from the west, that clears the grass and trees around the buildings
        so they read at a glance on a busy sheet."""
        colour = _c(self.colours["earth"] if colour is None else colour)
        patch = canvas.ellipse(0.0, cy, rx, ry, blur=ry * 0.45)
        patch = np.clip(patch * (1.0 + 0.4 * canvas.noise(7.0, 2)), 0.0, 1.0)
        across = np.clip((canvas.X + rx) / (2.0 * rx), 0.0, 1.0)
        paint = _mix(_mix(colour, (255, 248, 226), 0.18), _mix(colour, self.colours["grass_dark"], 0.3), across[..., None])
        canvas.lay(patch, paint * (1.0 + 0.05 * canvas.noise(12.0))[..., None], opacity)

    def _fields(self, canvas, rng, plots):
        """Ploughed and sown strips round a farming place: skewed plots in
        the colours of ripe grain, young crops and turned earth, furrowed."""
        colours = self.colours
        palette = [colours["field_gold"], colours["field_green"], colours["field_brown"], colours["grass_lit"]]
        start = int(rng.integers(0, len(palette)))
        for index, (x, y, a, b) in enumerate(plots):
            colour = _c(palette[(start + index) % len(palette)])
            skew = rng.uniform(-0.25, 0.25) * a
            points = [(x - a, y + skew * 0.3), (x + skew, y - b), (x + a, y - skew * 0.3), (x - skew, y + b)]
            canvas.lay(canvas.polygon(points, blur=0.008), colour, 0.85)
            furrows = []
            for t in np.linspace(0.2, 0.8, 4):
                p0 = (points[0][0] + (points[1][0] - points[0][0]) * t, points[0][1] + (points[1][1] - points[0][1]) * t)
                p1 = (points[3][0] + (points[2][0] - points[3][0]) * t, points[3][1] + (points[2][1] - points[3][1]) * t)
                furrows.append(([p0, p1], 0.014, colour * 0.8, 0.55))
            canvas.strokes(furrows)

    def _house(self, canvas, rng, x, y, w, h, roof_h, wall=None, roof=None):
        """A cottage seen from the south-west: lit gable end, shaded side, roof."""
        colours = self.colours
        wall = _c(colours["wall"]) if wall is None else _c(wall)
        roof = _c(colours["roof"]) if roof is None else _c(roof)
        depth = w * 0.5
        front_w = w * 0.45
        side = [(x + front_w, y), (x + front_w + depth, y - depth * 0.25), (x + front_w + depth, y - h - depth * 0.25),
                (x + front_w, y - h)]
        front = [(x, y), (x + front_w, y), (x + front_w, y - h), (x + front_w / 2, y - h - roof_h), (x, y - h)]
        roof_side = [(x + front_w / 2, y - h - roof_h), (x + front_w / 2 + depth, y - h - roof_h - depth * 0.25),
                     (x + front_w + depth + 0.012, y - h - depth * 0.25 + 0.006), (x + front_w + 0.012, y - h + 0.006)]
        self._block(canvas, side, _mix(wall, colours["wall_shade"], 0.85))
        self._block(canvas, front, wall)
        self._block(canvas, roof_side, _mix(roof, colours["roof_shade"], 0.2))
        # Courses of tiles, darker lines across the roof's slope.
        tiles = []
        for t in np.linspace(0.25, 0.85, 3):
            a = (x + front_w / 2 + (front_w / 2 + 0.012) * t, y - h - roof_h + (roof_h + 0.006) * t)
            tiles.append(([a, (a[0] + depth, a[1] - depth * 0.25)], 0.008, _mix(roof, colours["roof_shade"], 0.7), 0.5))
        canvas.strokes(tiles)
        # The eave: a sunlit edge along the gable.
        canvas.strokes([([(x - 0.008, y - h + 0.004), (x + front_w / 2, y - h - roof_h - 0.004)], 0.014,
                         _mix(roof, (255, 236, 214), 0.25), 0.9)], coverage=True)
        dark = _mix(colours["timber"], colours["rock_ink"], 0.45)
        self._opening(canvas, x + front_w * 0.5, y, front_w * 0.28, h * 0.42, dark)
        self._block(canvas, [(x + front_w + depth * 0.35, y - h * 0.5 - depth * 0.09), (x + front_w + depth * 0.55, y - h * 0.5 - depth * 0.14),
                             (x + front_w + depth * 0.55, y - h * 0.75 - depth * 0.14), (x + front_w + depth * 0.35, y - h * 0.75 - depth * 0.09)],
                    dark, 0.8)

    def _roof_colour(self, rng, slate: float = 0.0):
        """A roof's colour: red tile weathered towards brown, or now and then
        (``slate`` of the time) blue-grey slate."""
        colours = self.colours
        if rng.random() < slate:
            return _mix(colours["slate"], colours["timber"], rng.uniform(0.0, 0.25))
        return _mix(colours["roof"], colours["timber"], rng.uniform(0.0, 0.45))

    def _houses(self, canvas, rng, spots, size, slate=0.0, wall=None):
        """A row of houses, back to front, each ``size`` across give or take."""
        for x, y in sorted(spots, key=lambda p: p[1]):
            w = size * rng.uniform(0.88, 1.12)
            self._house(canvas, rng, x - w * 0.45, y, w, w * rng.uniform(0.5, 0.62), w * rng.uniform(0.42, 0.54),
                        wall=wall, roof=self._roof_colour(rng, slate))

    def _tower(self, canvas, rng, x, y, w, h, stone, roof=None, crenel=False, peak=1.2):
        colours = self.colours
        stone = _c(stone)
        body = canvas.polygon([(x - w / 2, y), (x + w / 2, y), (x + w / 2, y - h), (x - w / 2, y - h)], blur=0.0025)
        # A round tower: lit on its western curve, shaded round to the east.
        across = np.clip((canvas.X - (x - w / 2)) / w, 0.0, 1.0)
        tone = np.clip(1.0 - 1.4 * np.abs(across - 0.28), 0.0, 1.0) * 0.8 + 0.1
        paint = _ramp(tone, [(0.0, _mix(stone, colours["stone_shade"], 1.0)), (0.5, stone),
                             (1.0, _mix(stone, (255, 250, 236), 0.35))])
        canvas.lay(body, paint)
        if roof is not None:
            roof = _c(roof)
            tip = (x + rng.uniform(-0.005, 0.005), y - h - w * peak)
            self._block(canvas, [(x - w / 2 - 0.014, y - h + 0.006), (x - w * 0.05, y - h + 0.006), tip],
                        _mix(roof, (255, 236, 220), 0.12))
            self._block(canvas, [(x - w * 0.05, y - h + 0.006), (x + w / 2 + 0.014, y - h + 0.006), tip],
                        _mix(roof, colours["roof_shade"], 0.6))
        elif crenel:
            self._crenels(canvas, x - w / 2, x + w / 2, y - h, max(2, int(round(w / 0.05))), w * 0.3, stone)
        self._opening(canvas, x - w * 0.05, y - h * 0.55, w * 0.2, h * 0.14,
                      _mix(colours["timber"], colours["rock_ink"], 0.6))

    def _crenels(self, canvas, x0, x1, top, count, tall, stone):
        colours = self.colours
        span = (x1 - x0) / (2 * count - 1)
        for index in range(count):
            left = x0 + index * 2 * span
            shade = 0.15 + 0.6 * (left - x0) / max(x1 - x0, 1e-6)
            self._block(canvas, [(left, top + 0.004), (left + span, top + 0.004), (left + span, top - tall), (left, top - tall)],
                        _mix(stone, colours["stone_shade"], shade))

    def _wall(self, canvas, x0, x1, base, top, stone):
        colours = self.colours
        body = canvas.polygon([(x0, base), (x1, base), (x1, top), (x0, top)], blur=0.0025)
        tone = 0.8 - 0.35 * np.clip((canvas.X - x0) / max(x1 - x0, 1e-6), 0.0, 1.0) - 0.15 * _smooth(top, base, canvas.Y)
        canvas.lay(body, _ramp(tone, [(0.0, colours["stone_shade"]), (0.6, stone), (1.0, _mix(stone, (255, 250, 236), 0.3))]))

    def _church(self, canvas, rng, x, y, w, tall):
        """A church: a long plastered nave under slate, its west tower and
        spire standing above every roof round it, which is what marks a
        village from a farm at any size."""
        colours = self.colours
        tower_w = w * 0.3
        self._house(canvas, rng, x + tower_w * 0.6, y - 0.004, w, w * 0.34, w * 0.3, wall=colours["plaster"],
                    roof=colours["slate"])
        self._tower(canvas, rng, x + tower_w * 0.5, y + 0.006, tower_w, tall, colours["plaster"],
                    roof=colours["slate"], peak=2.4)

    def _dome(self, canvas, rng, x, y, r, colour):
        """A domed hall on its drum, lit from the west, with a lantern."""
        colours = self.colours
        colour = _c(colour)
        drum = r * 0.55
        self._tower(canvas, rng, x, y, r * 1.6, drum, colours["plaster"])
        cap = [(x + math.cos(a) * r, y - drum - math.sin(a) * r * 1.05) for a in np.linspace(0.0, math.pi, 25)]
        body = canvas.polygon(cap, blur=0.0025)
        across = np.clip((canvas.X - (x - r)) / (2 * r), 0.0, 1.0)
        tone = np.clip(1.0 - 1.5 * np.abs(across - 0.3), 0.0, 1.0)
        canvas.lay(body, _ramp(tone, [(0.0, _mix(colour, colours["slate_shade"], 0.7)), (0.55, colour),
                                      (1.0, _mix(colour, (255, 250, 230), 0.45))]))
        top = y - drum - r * 1.05
        canvas.strokes([([(x, top + 0.01), (x, top - r * 0.45)], r * 0.16, _mix(colour, colours["gold"], 0.6), 0.95)],
                       coverage=True)

    def _banner(self, canvas, x, top, length, colour):
        """A pole and a pennant streaming east."""
        colours = self.colours
        canvas.strokes([([(x, top + length * 0.9), (x, top)], 0.012, colours["timber"], 0.95),
                        ([(x, top + 0.01), (x + length * 0.5, top + 0.02), (x + length * 0.9, top + 0.035)], 0.045,
                         colour, 0.95)], coverage=True)

    def _ship(self, canvas, x, y, s):
        """A small sailing ship at anchor, its sails lit from the west."""
        colours = self.colours
        timber = _c(colours["timber"])
        sail = _c(colours["sail"])
        self._block(canvas, [(x - s * 0.55, y - s * 0.2), (x + s * 0.55, y - s * 0.24), (x + s * 0.38, y), (x - s * 0.4, y)],
                    _mix(timber, colours["rock_ink"], 0.2))
        canvas.strokes([([(x - s * 0.5, y - s * 0.19), (x + s * 0.5, y - s * 0.22)], s * 0.05,
                         _mix(timber, (255, 236, 200), 0.3), 0.8)], coverage=True)
        canvas.strokes([([(x, y - s * 0.2), (x, y - s * 1.05)], s * 0.05, timber, 0.95)], coverage=True)
        self._block(canvas, [(x - s * 0.03, y - s * 0.98), (x - s * 0.03, y - s * 0.32), (x - s * 0.46, y - s * 0.36),
                             (x - s * 0.36, y - s * 0.7)], _mix(sail, (255, 255, 250), 0.25))
        self._block(canvas, [(x + s * 0.03, y - s * 0.9), (x + s * 0.03, y - s * 0.34), (x + s * 0.34, y - s * 0.38)],
                    _mix(sail, colours["wall_shade"], 0.45))
        self._banner(canvas, x, y - s * 1.12, s * 0.3, colours["banner"])

    def _harbour(self, canvas, rng, x, y, rx, ry):
        """Harbour water before the quay, with light lying across it."""
        colours = self.colours
        water = _c(colours["harbour"])
        basin = canvas.ellipse(x, y, rx, ry, blur=ry * 0.35)
        down = np.clip((canvas.Y - (y - ry)) / (2 * ry), 0.0, 1.0)
        canvas.lay(basin, _mix(_mix(water, colours["harbour_lit"], 0.35), water, down[..., None]), 0.95)
        ripples = []
        for _ in range(6):
            rx0, ry0 = x + rng.uniform(-0.7, 0.5) * rx, y + rng.uniform(-0.4, 0.5) * ry
            ripples.append(([(rx0, ry0), (rx0 + rng.uniform(0.06, 0.12), ry0)], 0.012, colours["harbour_lit"], 0.7))
        canvas.strokes(ripples, clip=basin)

    # A place stands with its foot on y = 0 and its buildings above; the
    # sheet hangs it so the point it marks falls among the buildings.

    def _hamlet(self, canvas, rng, variant):
        """A farm or two among their fields, and a tree."""
        colours = self.colours
        self._fields(canvas, rng, [(-0.3, -0.16, 0.2, 0.07), (0.28, -0.2, 0.22, 0.07), (0.2, -0.04, 0.16, 0.05)][:2 + variant % 2])
        self._shadow(canvas, 0.08, -0.01, 0.3, 0.05, 0.24)
        tree = (0.3 if variant % 2 else -0.36, -0.12)
        fill, lit, ink, trunk = self._palette("broadleaf")
        self._trunk(canvas, rng, tree[1] - 0.04, tree[1] + 0.06, 0.035, trunk)
        self._crown(canvas, rng, [(tree[0], tree[1] - 0.12, 0.1), (tree[0] - 0.06, tree[1] - 0.08, 0.07),
                                  (tree[0] + 0.06, tree[1] - 0.08, 0.07)], fill, lit, ink, 0.3)
        spots = [(-0.06, -0.01)] + ([(0.16, -0.11)] if variant % 3 else [])
        self._houses(canvas, rng, spots, 0.36)

    def _village(self, canvas, rng, variant):
        """Cottages about a chapel, fields beyond them."""
        self._fields(canvas, rng, [(-0.34, -0.22, 0.22, 0.08), (0.34, -0.2, 0.22, 0.08)])
        self._ground(canvas, rng, 0.34, 0.12, -0.1)
        self._shadow(canvas, 0.1, 0.0, 0.36, 0.05, 0.24)
        self._church(canvas, rng, rng.uniform(-0.12, -0.02), -0.15, 0.3, 0.28)
        spots = [(-0.26, -0.06), (0.2, -0.1), (0.0, 0.0)]
        if variant % 2:
            spots.append((0.3, -0.02))
        self._houses(canvas, rng, spots, 0.27)

    def _town(self, canvas, rng, variant):
        """Two rows of houses about a church with a tall spire."""
        self._ground(canvas, rng, 0.46, 0.15, -0.12)
        self._shadow(canvas, 0.1, 0.0, 0.46, 0.06, 0.26)
        back = [(-0.34, -0.2), (0.28, -0.22)] + ([(0.42, -0.14)] if variant % 2 else [])
        self._houses(canvas, rng, back, 0.24, slate=0.15)
        self._church(canvas, rng, rng.uniform(-0.12, 0.0), -0.17, 0.32, 0.4)
        front = [(-0.4, -0.06), (-0.14, -0.02), (0.12, -0.05), (0.36, 0.0)][variant % 2:]
        self._houses(canvas, rng, front, 0.24, slate=0.15)

    def _open_city(self, canvas, rng, variant):
        """An open city: ranks of roofs climbing to a cathedral, towers and
        a dome among them, and no wall."""
        colours = self.colours
        self._ground(canvas, rng, 0.48, 0.19, -0.16)
        self._shadow(canvas, 0.1, 0.0, 0.54, 0.07, 0.28)
        self._houses(canvas, rng, [(-0.42 + i * 0.2 + rng.uniform(-0.03, 0.03), -0.34) for i in range(5)], 0.2, slate=0.3)
        if variant % 2:
            self._dome(canvas, rng, rng.uniform(-0.1, 0.06), -0.3, 0.15, colours["copper"])
        else:
            x = rng.uniform(-0.12, 0.04)
            self._house(canvas, rng, x - 0.06, -0.28, 0.4, 0.16, 0.12, wall=colours["plaster"], roof=colours["slate"])
            for dx in (0.0, 0.16):
                self._tower(canvas, rng, x + dx, -0.26, 0.09, 0.38, colours["plaster"], roof=colours["slate"], peak=2.6)
        self._tower(canvas, rng, 0.38 + rng.uniform(-0.03, 0.03), -0.24, 0.07, 0.34, colours["stone"],
                    roof=colours["roof_shade"], peak=2.0)
        for row, y in enumerate((-0.2, -0.1, 0.0)):
            count = 4 + row % 2
            spots = [(-0.48 + (i + 0.5) * 0.96 / count + rng.uniform(-0.03, 0.03), y + rng.uniform(-0.015, 0.015))
                     for i in range(count)]
            self._houses(canvas, rng, spots, 0.21, slate=0.2)

    def _city(self, canvas, rng, variant):
        """A city within its walls (the "city" every painted stroke has
        always drawn): roofs crowd behind a crenellated curtain
        and its towers, a spire above them."""
        colours = self.colours
        stone = _c(colours["stone"])
        self._ground(canvas, rng, 0.52, 0.16, -0.12)
        self._shadow(canvas, 0.1, 0.02, 0.5, 0.06, 0.26)
        self._tower(canvas, rng, rng.uniform(-0.12, 0.08), -0.3, 0.09, 0.36, stone, roof=colours["roof"], peak=1.8)
        for row in range(3):
            for index in range(3 + row):
                x = -0.44 + index * 0.66 / (2 + row) + rng.uniform(-0.03, 0.03)
                y = -0.3 + row * 0.08 + rng.uniform(-0.02, 0.02)
                self._house(canvas, rng, x, y, 0.2, 0.1, 0.09, roof=self._roof_colour(rng, 0.15))
        self._wall(canvas, -0.48, 0.48, 0.0, -0.12, stone)
        self._crenels(canvas, -0.48, 0.48, -0.12, 11, 0.035, stone)
        for x in (-0.44, -0.06, 0.34):
            self._tower(canvas, rng, x + rng.uniform(-0.02, 0.02), 0.02, 0.12, 0.24, stone,
                        roof=colours["roof_shade"] if variant % 2 else None, crenel=not variant % 2)
        self._opening(canvas, -0.24, 0.0, 0.08, 0.06, _mix(colours["timber"], colours["rock_ink"], 0.5))

    def _capital(self, canvas, rng, variant):
        """A realm's seat: a walled city about a palace whose towers and
        dome stand over everything, banners on the heights."""
        colours = self.colours
        stone = _c(colours["stone"])
        self._ground(canvas, rng, 0.48, 0.19, -0.14)
        self._shadow(canvas, 0.1, 0.02, 0.54, 0.07, 0.3)
        self._houses(canvas, rng, [(-0.44 + i * 0.22 + rng.uniform(-0.02, 0.02), -0.36) for i in range(5)], 0.19, slate=0.25)
        # The palace: a great keep between two roofed towers, or a dome.
        cx = rng.uniform(-0.06, 0.06)
        for dx, h in ((-0.2, 0.46), (0.2, 0.44)):
            self._tower(canvas, rng, cx + dx, -0.26, 0.1, h, stone, roof=colours["slate"], peak=2.2)
        if variant % 2:
            self._wall(canvas, cx - 0.17, cx + 0.17, -0.26, -0.5, stone)
            self._dome(canvas, rng, cx, -0.48, 0.13, colours["gold"])
        else:
            self._tower(canvas, rng, cx, -0.24, 0.2, 0.52, stone, crenel=True)
            self._banner(canvas, cx, -0.24 - 0.52 - 0.18, 0.2, colours["gold"])
        for dx in (-0.2, 0.2):
            self._banner(canvas, cx + dx, -0.26 - 0.46 - 0.22 - 0.1, 0.12, colours["banner"])
        for row, y in enumerate((-0.22, -0.13)):
            count = 5 + row
            spots = [(-0.5 + (i + 0.5) * 1.0 / count + rng.uniform(-0.02, 0.02), y) for i in range(count)]
            self._houses(canvas, rng, spots, 0.18, slate=0.25)
        self._wall(canvas, -0.52, 0.52, 0.0, -0.11, stone)
        self._crenels(canvas, -0.52, 0.52, -0.11, 13, 0.035, stone)
        for x in (-0.5, -0.17, 0.17, 0.5):
            self._tower(canvas, rng, x, 0.02, 0.12, 0.25, stone, roof=colours["roof"], peak=1.6)
        self._opening(canvas, 0.0, 0.0, 0.1, 0.07, _mix(colours["timber"], colours["rock_ink"], 0.5))

    def _port(self, canvas, rng, variant):
        """A harbour town: houses along a stone quay, a lighthouse on the
        mole, a ship riding in the water before them."""
        colours = self.colours
        stone = _c(colours["stone"])
        east = variant % 2 == 0
        self._ground(canvas, rng, 0.46, 0.14, -0.16)
        self._houses(canvas, rng, [(-0.36, -0.2), (-0.1, -0.24), (0.18, -0.2), (0.4, -0.16)][:3 + variant % 2], 0.24, slate=0.2)
        self._harbour(canvas, rng, 0.0, -0.03, 0.56, 0.07)
        self._block(canvas, [(-0.5, -0.07), (0.5, -0.07), (0.5, -0.11), (-0.5, -0.11)], _mix(stone, colours["stone_shade"], 0.25))
        # Warehouses crowd the quay on the lighthouse's side; the ship rides
        # in open water on the other, where nothing stands before it.
        side = 1.0 if east else -1.0
        self._houses(canvas, rng, [(side * 0.06, -0.1), (side * 0.27, -0.11)], 0.22, slate=0.2)
        light_x = 0.44 if east else -0.46
        self._tower(canvas, rng, light_x, -0.08, 0.08, 0.4, colours["plaster"], roof=colours["roof"], peak=1.0)
        canvas.strokes([([(light_x - 0.04, -0.08 - h), (light_x + 0.04, -0.08 - h)], 0.03, colours["banner"], 0.9)
                        for h in (0.14, 0.26)], coverage=True)
        canvas.lay(canvas.ellipse(light_x, -0.08 - 0.43, 0.05, 0.04, blur=0.03), colours["lantern"], 0.9)
        self._ship(canvas, -side * 0.28, 0.0, 0.3)

    def _castle(self, canvas, rng, variant):
        """A castle on its knoll; one drawing in three is a bare fortress,
        crenellated everywhere, without a roof on any tower."""
        colours = self.colours
        stone = _c(colours["stone"])
        self._shadow(canvas, 0.1, 0.02, 0.5, 0.06, 0.26)
        # A grassy knoll, then keep, curtain wall and corner towers.
        mound = canvas.polygon(_jagged(rng, [(-0.5, 0.04), (-0.34, -0.06), (0.0, -0.1), (0.34, -0.06), (0.5, 0.04)], 2, 0.04),
                               blur=0.01)
        across = canvas.X + 0.3 * (canvas.Y + 0.1)
        tone = 0.75 - 0.45 * _smooth(-0.2, 0.3, across)
        canvas.lay(mound, _ramp(tone, [(0.0, _mix(colours["hill_shade"], colours["hill_ink"], 0.4)),
                                       (1.0, colours["hill_lit"])]))
        keep_x = rng.uniform(-0.06, 0.08)
        self._tower(canvas, rng, keep_x, -0.12, 0.22, 0.5, stone, crenel=True)
        self._wall(canvas, -0.36, 0.38, -0.07, -0.26, stone)
        self._crenels(canvas, -0.36, 0.38, -0.26, 9, 0.035, stone)
        for x, h in ((-0.36, 0.34), (0.38, 0.36)):
            self._tower(canvas, rng, x, -0.05, 0.13, h, stone, roof=colours["roof"] if variant % 3 else None,
                        crenel=not variant % 3)
        self._opening(canvas, 0.0, -0.07, 0.07, 0.07, _mix(colours["timber"], colours["rock_ink"], 0.5))
        self._banner(canvas, keep_x, -0.12 - 0.5 - 0.15, 0.16, colours["banner"])

    def _ruins(self, canvas, rng, variant):
        colours = self.colours
        stone = _c(colours["stone"])
        # Broken walls with jagged tops, a standing arch, rubble and moss.
        pieces = sorted(rng.uniform(-0.46, 0.34, 3 + variant % 2))
        for x in pieces:
            h = rng.uniform(0.1, 0.3)
            w = rng.uniform(0.1, 0.16)
            top = _jagged(rng, [(x, -h), (x + w * 0.5, -h * rng.uniform(0.6, 1.1)), (x + w, -h * rng.uniform(0.3, 0.8))], 2, 0.25)
            wall = canvas.polygon([(x, 0.0), (x + w, 0.0)] + top[::-1], blur=0.0025)
            across = np.clip((canvas.X - x) / w, 0.0, 1.0)
            canvas.lay(wall, _mix(_mix(stone, (255, 250, 236), 0.2), colours["stone_shade"], (across * 0.8)[..., None]))
        arch_x, span, tall = rng.uniform(-0.12, 0.12), rng.uniform(0.18, 0.24), rng.uniform(0.3, 0.38)
        outer, inner = span / 2 + 0.035, span / 2
        angles = np.linspace(math.pi, 0.0, 13)
        broken = int(rng.integers(8, 13))
        top = [(arch_x + math.cos(a) * outer, -tall + span / 2 - math.sin(a) * outer) for a in angles[:broken]]
        under = [(arch_x + math.cos(a) * inner, -tall + span / 2 - math.sin(a) * inner) for a in angles[:broken]]
        left_pier = [(arch_x - outer, 0.0), (arch_x - inner, 0.0)]
        self._block(canvas, left_pier + under + top[::-1], _mix(stone, (255, 250, 236), 0.15))
        if broken == 13:
            self._block(canvas, [(arch_x + inner, 0.0), (arch_x + outer, 0.0), (arch_x + outer, -tall + span / 2),
                                 (arch_x + inner, -tall + span / 2)], _mix(stone, colours["stone_shade"], 0.7))
        else:
            stub = rng.uniform(0.3, 0.7) * (tall - span / 2)
            self._block(canvas, [(arch_x + inner, 0.0), (arch_x + outer, 0.0), (arch_x + outer, -stub), (arch_x + inner, -stub * 0.8)],
                        _mix(stone, colours["stone_shade"], 0.7))
        for _ in range(12):
            x, y = rng.uniform(-0.5, 0.5), rng.uniform(-0.02, 0.02)
            r = rng.uniform(0.015, 0.03)
            canvas.lay(canvas.ellipse(x, y, r * 1.3, r, blur=0.003), _mix(stone, colours["stone_shade"], rng.uniform(0.2, 0.9)))
        moss = []
        for x, y in canvas.inside(canvas.alpha, 16, 0.7):
            moss.append(([(x, y), (x + 0.03, y + 0.008)], 0.03, _mix(colours["moss"], colours["grass_dark"], rng.uniform(0, 0.6)), 0.75))
        canvas.strokes(moss, clip=np.clip(canvas.alpha * 2, 0, 1))


# ---------------------------------------------------------------------------
# The artwork library's painted set
# ---------------------------------------------------------------------------

#: What the artwork library's painted set holds: (id, name, tags, how to draw
#: it, share of the square it fills across). One drawing of each subject;
#: once in a map, an artwork's scatter brush gives it all the variety of size
#: and mirroring the stamps have.
LIBRARY_SET = (
    ("mountain", "Painted mountain", "mountain peak range relief", lambda a, s: a.mountain(0, s, 0, False), 0.8),
    ("mountain-snow", "Painted snowy mountain", "mountain peak snow relief", lambda a, s: a.mountain(1, s, 2, False), 0.8),
    ("hill", "Painted hill", "hill relief", lambda a, s: a.hill(0, s, False), 0.86),
    ("volcano", "Painted volcano", "volcano mountain fire relief", lambda a, s: a.volcano(0, s, False), 0.66),
    ("dune", "Painted dune", "dune desert sand", lambda a, s: a.dune(0, s, False), 0.86),
    ("pine", "Painted conifer", "tree conifer pine forest", lambda a, s: a.tree(0, 0, s, False), 0.62),
    ("broadleaf", "Painted broadleaf tree", "tree broadleaf forest", lambda a, s: a.tree(1, 0, s, False), 0.62),
    ("jungle", "Painted jungle tree", "tree jungle tropical forest", lambda a, s: a.tree(2, 0, s, False), 0.62),
    ("palm", "Painted palm", "tree palm tropical", lambda a, s: a.tree(2, 1, s, False), 0.62),
    ("swamp", "Painted swamp tree", "tree swamp mangrove wetland", lambda a, s: a.tree(SWAMP_TREE, 0, s, False), 0.62),
    ("dead", "Painted dead tree", "tree dead blight", lambda a, s: a.tree(3, 1, s, False), 0.62),
    ("reeds", "Painted reeds", "marsh reeds wetland", lambda a, s: a.tree(4, 0, s, False), 0.62),
    ("grass", "Painted grass tuft", "grass grassland tuft", lambda a, s: a.tree(GRASS_TUFT, 0, s, False), 0.62),
    ("hamlet", "Painted hamlet", "hamlet farm settlement", lambda a, s: a.place("hamlet", 0, s, False), 0.8),
    ("village", "Painted village", "village settlement", lambda a, s: a.place("village", 0, s, False), 0.8),
    ("town", "Painted town", "town village settlement", lambda a, s: a.place("town", 2, s, False), 0.8),
    ("port", "Painted port", "port harbour town settlement", lambda a, s: a.place("port", 0, s, False), 0.8),
    ("city", "Painted city", "city walls settlement", lambda a, s: a.place("city", 1, s, False), 0.8),
    ("open-city", "Painted open city", "city open settlement", lambda a, s: a.place("open_city", 1, s, False), 0.8),
    ("capital", "Painted capital", "capital city palace walls settlement", lambda a, s: a.place("capital", 1, s, False), 0.8),
    ("castle", "Painted castle", "castle fort keep", lambda a, s: a.place("castle", 1, s, False), 0.8),
    ("ruins", "Painted ruins", "ruins ruin landmark", lambda a, s: a.place("ruins", 0, s, False), 0.8),
)
LIBRARY_PACK = "Painted stamps"
#: Library originals are this many pixels a side: a stamp a quarter of a 4K
#: sheet across, or a sixteenth of a 16K one, drawn at its own resolution.
LIBRARY_SIDE = 1024


def library_artworks(plan=None, side: Optional[int] = None, seed: int = 20260928):
    """The painted set as artwork library entries (``artwork_library.import_entries``).

    Each is a square picture with the subject standing centred on its foot,
    kept as an original ``side`` pixels across with the usual 512-pixel
    working copy, in the colours of ``plan``'s look (the Illustrated look's
    own without one).
    """
    import base64
    import hashlib
    import io
    from .map_art import working_copy
    side = int(side or LIBRARY_SIDE)
    art = PaintedStamps(seed, painted_colours(plan))
    look = (plan or {}).get("map_style")
    items = []
    for key, name, tags, draw, share in LIBRARY_SET:
        sprite, ax, ay = draw(art, int(round(side * share)))
        canvas = Image.new("RGBA", (side, side), (0, 0, 0, 0))
        # Centred by what is painted, not by the sprite's margins.
        x0, y0, x1, y1 = sprite.getchannel("A").point(lambda a: 255 if a > 24 else 0).getbbox() or (0, 0, *sprite.size)
        left = (side - (x1 - x0)) // 2 - x0
        top = (side - (y1 - y0)) // 2 - y0
        canvas.alpha_composite(sprite, (max(0, min(left, side - sprite.width)), max(0, min(top, side - sprite.height))))
        buffer = io.BytesIO()
        canvas.save(buffer, format="PNG", compress_level=6)
        stored = buffer.getvalue()
        file = f"original-{hashlib.sha256(stored).hexdigest()}.png"
        spec = {"id": f"painted-{key}", "name": name + (f" ({look})" if look else ""), "tags": f"painted {tags}",
                "pack": LIBRARY_PACK, "data": working_copy(canvas), "original": {"file": file, "side": side}}
        items.append({"artwork": spec, "source": {"kind": "map", "name": "CartoVox painted stamps"},
                      "originals": {file: "data:image/png;base64," + base64.b64encode(stored).decode("ascii")}})
    return items
