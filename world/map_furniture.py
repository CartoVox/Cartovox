"""Map furniture for Render Studio sheets, drawn once as vector shapes.

A compass rose, a scale bar, a cartouche, a legend, a neatline border and an
inset locator are each built as a short list of drawing operations in the
sheet's own pixels -- polygons, polylines, circles and text -- and the same
list is then painted twice: into the PNG layer, tile by tile, and into
``furniture.svg`` beside it, so the editable vector sits exactly on the
raster. All of the artwork is drawn here from geometry; none is copied.

The raster pass draws every operation into a small mask at three times the
sheet's resolution, cut to the part of the operation the tile can see, and
averages it down. The supersampled grid is anchored to whole sheet pixels, so
a tile and its neighbour paint the same pixel from the same samples and a 16K
sheet tiled at 2,048 matches one drawn whole.

The scale bar is measured at the sheet's own centre latitude, not the
equator: on the plate carree a degree of longitude shrinks with the cosine of
latitude, so a regional sheet of the far north has a much shorter kilometre
than one of the tropics, and its bar says where it is true.
"""

from __future__ import annotations

import math
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple
from xml.sax.saxutils import escape

import numpy as np
from PIL import Image, ImageChops, ImageColor, ImageDraw

from .glyph_fallback import draw_text as draw_fallback_text
from .glyph_fallback import text_bbox as fallback_text_bbox
from .glyph_fallback import text_length as fallback_text_length

from .ui_text import Figure, Text, say

#: The designs each piece of furniture offers, the first being the default.
DESIGNS: Dict[str, Tuple[str, ...]] = {
    "compass": ("simple", "sixteen", "fleur", "nautical", "arrow", "star", "engraved", "wind_rose",
                "chart", "custom"),
    "scale_bar": ("line", "blocks", "ticks", "dual"),
    "cartouche": ("atlas", "engraved", "scroll", "ribbon", "shield", "custom"),
    "legend": ("box", "plain", "engraved"),
    "border": ("single", "double", "atlas", "rope", "greek_key", "corners", "custom"),
    "inset": ("globe", "world"),
}

#: What the designs are called where an author chooses one.
DESIGN_LABELS: Dict[str, str] = {
    "simple": "Simple eight-point", "sixteen": "Sixteen-point", "fleur": "Fleur-de-lis",
    "nautical": "Nautical with rhumb lines", "arrow": "Minimal arrow", "star": "Four-point star",
    "engraved": "Engraved", "wind_rose": "Portolan wind rose", "chart": "Chart rose with variation",
    "line": "Ruled line", "blocks": "Alternating blocks", "ticks": "Graduated ticks",
    "dual": "Two units", "double": "Double rule",
    "atlas": "Atlas", "scroll": "Scroll", "ribbon": "Ribbon banner", "shield": "Shield",
    "box": "Framed box", "plain": "Plain",
    "single": "Single rule", "rope": "Rope", "greek_key": "Greek key",
    "corners": "Corner ornaments",
    # The author's own (world/furniture_designs.py), drawn from ``custom``.
    "custom": "Your own design",
    "globe": "Globe", "world": "World map",
}

#: A portolan's rhumb lines in the chart-makers' own colours: the eight
#: principal winds in the rose's ink, the eight half-winds green and the
#: sixteen quarter-winds red.
RHUMB_GREEN = (52, 112, 70, 255)
RHUMB_RED = (168, 50, 30, 255)
#: How far the rhumb web reaches past the rose, in rose radii.
RHUMB_REACH = 9.0
#: A chart rose's magnetic variation, in degrees west of true north. The
#: world keeps no magnetic field, so this is the rose's own convention,
#: printed on it as a chart prints its variation, not a measurement.
CHART_VARIATION = 8.0

#: The furniture layers, in the order their default positions were chosen.
LAYERS = tuple(DESIGNS)

#: Where a piece stands until an author moves it, in percent of the sheet:
#: the compass's centre, the scale bar's left end, the centre of the rest.
POSITIONS: Dict[str, Tuple[float, float]] = {
    "compass": (92.0, 14.0), "scale_bar": (5.0, 92.0), "cartouche": (15.0, 11.0),
    "legend": (88.0, 78.0), "inset": (9.0, 62.0),
}

#: Text keys a cartouche carries, and how long each may be.
CARTOUCHE_TEXT = {"title": 120, "subtitle": 160, "author": 120, "date": 60}
#: The border's distance in from the sheet edge, in percent of the sheet.
BORDER_INSET = (0.0, 12.0)
DEFAULT_BORDER_INSET = 2.0

SUPERSAMPLE = 3
#: The rows a legend can show, by key: the layer that draws each and what
#: the row is called where the author chooses rows to leave out.
LEGEND_ROWS = {
    "capital": ("settlements", "Capital"), "regional": ("settlements", "Regional centre"),
    "town": ("settlements", "Town"),
    "settlement": ("settlements", "Settlement"), "wonders": ("landmarks", "Wonder"),
    "passes": ("landmarks", "Mountain pass"), "story_pins": ("landmarks", "Story pin"),
    "trunk_roads": ("roads", "Trunk road"), "roads": ("roads", "Road"),
    "tracks": ("roads", "Track"), "sea_lanes": ("sea_lanes", "Sea lane"),
    "borders": ("borders", "Realm border"), "divisions": ("divisions", "Region boundary"),
    "rivers": ("rivers", "River"), "lakes": ("lakes", "Lake"), "salt_pans": ("lakes", "Salt pan"),
    "contours": ("contours", "Contours"), "graticule": ("graticule", "Parallels and meridians"),
    "biomes": ("biomes", "Biomes"), "land": ("land", "Lowland to high mountain"),
}
#: How each interface language groups thousands and points decimals.
NUMBER_MARKS = {"de": (".", ","), "es": (".", ","), "pt": (".", ","),
                "fr": ("\u00a0", ","), "pl": ("\u00a0", ",")}
DEFAULT_INK = (40, 38, 33, 255)
DEFAULT_PAPER = (246, 241, 226, 255)
#: The inset's mark for the ground the sheet shows.
LOCATOR_INK = (176, 52, 40, 255)

Colour = Tuple[int, int, int, int]
Point = Tuple[float, float]


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------

def clean_style(layer: str, spec: Mapping[str, Any]) -> Dict[str, Any]:
    """The furniture-only keys of one layer style, checked; others pass by."""
    clean: Dict[str, Any] = {}
    if "design" in spec and layer == "paper":
        from .paper_texture import clean_design
        clean["design"] = clean_design(layer, spec["design"])
    elif "design" in spec:
        if layer not in DESIGNS or spec["design"] not in DESIGNS[layer]:
            raise ValueError(f"unknown {layer} design")
        clean["design"] = spec["design"]
    for key, limit in CARTOUCHE_TEXT.items():
        if key not in spec:
            continue
        value = spec[key]
        # A legend may be given its own heading ("Key", "Explanation").
        if layer != "cartouche" and not (layer == "legend" and key == "title"):
            raise ValueError(f"only the cartouche carries a {key}")
        if (not isinstance(value, str) or len(value) > limit
                or any(ord(character) < 32 for character in value)):
            raise ValueError(f"the cartouche {key} must be at most {limit} printable characters")
        clean[key] = " ".join(value.split())
    if "omit" in spec:
        value = spec["omit"]
        if (layer != "legend" or not isinstance(value, list)
                or any(row not in LEGEND_ROWS for row in value)):
            raise ValueError("a legend leaves out only rows it can show")
        clean["omit"] = [row for row in LEGEND_ROWS if row in value]
    if "columns" in spec:
        if layer != "legend" or spec["columns"] not in (1, 2) or isinstance(spec["columns"], bool):
            raise ValueError("a legend has one or two columns")
        clean["columns"] = int(spec["columns"])
    if "custom" in spec:
        if layer not in ("compass", "border", "cartouche"):
            raise ValueError("only the compass, the border and the cartouche take a design of your own")
        from .furniture_designs import clean_params
        clean["custom"] = clean_params(layer, spec["custom"])
    if "inset" in spec:
        value = spec["inset"]
        low, high = BORDER_INSET
        if (layer != "border" or isinstance(value, bool) or not isinstance(value, (int, float))
                or not math.isfinite(value) or not low <= value <= high):
            raise ValueError(f"the border inset must be between {low:g} and {high:g}")
        clean["inset"] = float(value)
    return clean


FURNITURE_KEYS = frozenset({"design", "columns", "inset", "omit", "custom", *CARTOUCHE_TEXT})


# ---------------------------------------------------------------------------
# Operations
# ---------------------------------------------------------------------------

def poly(points: Sequence[Point], fill: Optional[Colour] = None,
         stroke: Optional[Colour] = None, width: float = 0.0) -> Dict[str, Any]:
    return {"kind": "poly", "rings": [list(points)], "fill": fill, "stroke": stroke,
            "width": width}


def rings(shapes: Sequence[Sequence[Point]], fill: Optional[Colour],
          stroke: Optional[Colour] = None, width: float = 0.0) -> Dict[str, Any]:
    """Several rings filled even-odd, so a lake inside land stays water."""
    return {"kind": "poly", "rings": [list(ring) for ring in shapes if len(ring) >= 3],
            "fill": fill, "stroke": stroke, "width": width}


def line(points: Sequence[Point], stroke: Colour, width: float) -> Dict[str, Any]:
    return {"kind": "line", "points": list(points), "stroke": stroke, "width": width}


def circle(x: float, y: float, r: float, fill: Optional[Colour] = None,
           stroke: Optional[Colour] = None, width: float = 0.0) -> Dict[str, Any]:
    return {"kind": "circle", "c": (x, y), "r": r, "fill": fill, "stroke": stroke, "width": width}


def text(x: float, y: float, words: str, size: float, face: str, fill: Colour,
         anchor: str = "mm", halo: Optional[Colour] = None, halo_width: float = 0.0
         ) -> Dict[str, Any]:
    return {"kind": "text", "xy": (x, y), "text": words, "size": size, "face": face,
            "anchor": anchor, "fill": fill, "halo": halo, "halo_width": halo_width}


def rect(x0: float, y0: float, x1: float, y1: float, fill: Optional[Colour] = None,
         stroke: Optional[Colour] = None, width: float = 0.0) -> Dict[str, Any]:
    """An upright box. Its coverage is worked out exactly rather than
    rasterised, so a frame the length of a 16K sheet costs nothing."""
    return {"kind": "box", "box": (min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1)),
            "fill": fill, "stroke": stroke, "width": width}


def _alpha(colour: Colour, share: float) -> Colour:
    return colour[:3] + (int(round(colour[3] * share)),)


def _font(cache: Dict[str, Any], size: float, face: str):
    from .render_studio import _font_for
    return _font_for(cache, max(8, int(round(size))), face)


def text_width(cache: Dict[str, Any], words: str, size: float, face: str) -> float:
    """How wide ``words`` letter at ``size`` sheet pixels, as the raster draws them."""
    font = _font(cache, size * SUPERSAMPLE, face)
    draw = ImageDraw.Draw(Image.new("L", (1, 1)))
    return fallback_text_length(draw, words, font) / SUPERSAMPLE


def _bounds(op: Mapping[str, Any], cache: Dict[str, Any]) -> Tuple[float, float, float, float]:
    kind = op["kind"]
    if kind == "text":
        font = _font(cache, op["size"] * SUPERSAMPLE, op["face"])
        reach = op["halo_width"] * SUPERSAMPLE if op["halo"] else 0
        draw = ImageDraw.Draw(Image.new("L", (1, 1)))
        left, top, right, bottom = fallback_text_bbox(
            draw, (0, 0), op["text"], font, anchor=op["anchor"],
            stroke_width=int(round(reach)))
        x, y = op["xy"]
        return (x + left / SUPERSAMPLE, y + top / SUPERSAMPLE,
                x + right / SUPERSAMPLE, y + bottom / SUPERSAMPLE)
    if kind == "circle":
        (x, y), r = op["c"], op["r"] + op["width"]
        return x - r, y - r, x + r, y + r
    if kind == "box":
        x0, y0, x1, y1 = op["box"]
        reach = op["width"] / 2 if op.get("stroke") else 0.0
        return x0 - reach, y0 - reach, x1 + reach, y1 + reach
    points = op["points"] if kind == "line" else [p for ring in op["rings"] for p in ring]
    if not points:
        return 0.0, 0.0, 0.0, 0.0
    xs = [p[0] for p in points]
    ys = [p[1] for p in points]
    reach = op["width"]
    return min(xs) - reach, min(ys) - reach, max(xs) + reach, max(ys) + reach


def _paints(op: Mapping[str, Any]) -> Iterable[Tuple[Colour, str]]:
    """The one-colour passes an operation is painted in, bottom first."""
    if op["kind"] == "text":
        if op["halo"] and op["halo_width"] > 0:
            yield op["halo"], "halo"
        yield op["fill"], "ink"
        return
    if op.get("fill"):
        yield op["fill"], "fill"
    if op.get("stroke") and op["width"] > 0:
        yield op["stroke"], "stroke"


def _draw_mask(mask: Image.Image, op: Mapping[str, Any], part: str, left: int, top: int,
               cache: Dict[str, Any]) -> None:
    s = SUPERSAMPLE

    def at(point: Point) -> Point:
        # Quantised in sheet space before the tile's whole-pixel corner is
        # taken off, so every tile hands the rasteriser the same fractions.
        return (round(point[0] * s * 256) / 256 - left * s,
                round(point[1] * s * 256) / 256 - top * s)

    draw = ImageDraw.Draw(mask)
    kind = op["kind"]
    if kind == "text":
        font = _font(cache, op["size"] * s, op["face"])
        reach = int(round(op["halo_width"] * s)) if part == "halo" else 0
        draw_fallback_text(draw, at(op["xy"]), op["text"], font, 255,
                           anchor=op["anchor"], stroke_width=reach, stroke_fill=255)
        return
    weight = max(1, int(round(op["width"] * s)))
    if kind == "circle":
        x, y = at(op["c"])
        r = op["r"] * s
        if part == "fill":
            draw.ellipse((x - r, y - r, x + r, y + r), fill=255)
        else:
            draw.ellipse((x - r - weight / 2, y - r - weight / 2, x + r + weight / 2,
                          y + r + weight / 2), outline=255, width=weight)
        return
    if kind == "line":
        draw.line([at(p) for p in op["points"]], fill=255, width=weight, joint="curve")
        return
    if part == "stroke":
        for ring in op["rings"]:
            draw.line([at(p) for p in ring] + [at(ring[0]), at(ring[1 % len(ring)])],
                      fill=255, width=weight, joint="curve")
        return
    if len(op["rings"]) == 1:
        draw.polygon([at(p) for p in op["rings"][0]], fill=255)
        return
    # Even-odd: every ring flips what it covers.
    for ring in op["rings"]:
        piece = Image.new("L", mask.size)
        ImageDraw.Draw(piece).polygon([at(p) for p in ring], fill=255)
        mask.paste(ImageChops.logical_xor(mask.convert("1"), piece.convert("1")).convert("L"))


def _span(start: int, stop: int, low: float, high: float) -> np.ndarray:
    """How much of each pixel ``[i, i + 1)`` from ``start`` to ``stop`` lies in ``[low, high]``."""
    edges = np.arange(start, stop, dtype=np.float64)
    return np.clip(np.minimum(edges + 1, high) - np.maximum(edges, low), 0.0, 1.0)


def _box_coverage(op: Mapping[str, Any], part: str, left: int, top: int, right: int,
                  bottom: int) -> np.ndarray:
    x0, y0, x1, y1 = op["box"]

    def cover(a0, b0, a1, b1):
        if a1 <= a0 or b1 <= b0:
            return 0.0
        return np.outer(_span(top, bottom, b0, b1), _span(left, right, a0, a1))

    if part == "fill":
        return cover(x0, y0, x1, y1)
    half = op["width"] / 2
    return np.clip(cover(x0 - half, y0 - half, x1 + half, y1 + half)
                   - cover(x0 + half, y0 + half, x1 - half, y1 - half), 0.0, 1.0)


def raster(ops: Sequence[Mapping[str, Any]], origin: Tuple[int, int], size: Tuple[int, int],
           cache: Dict[str, Any]) -> np.ndarray:
    """The operations painted onto one tile's canvas, as RGBA pixels."""
    image = Image.new("RGBA", size)
    ox, oy = origin
    for op in ops:
        x0, y0, x1, y1 = _bounds(op, cache)
        # Each operation is drawn from its own top-left corner, never from the
        # tile's: Pillow fills a shape cut by an image's left or top edge a
        # pixel differently from the same shape whole, and the seam showed.
        left = int(math.floor(x0)) - 1
        top = int(math.floor(y0)) - 1
        right = min(int(math.ceil(x1)) + 1, ox + size[0])
        bottom = min(int(math.ceil(y1)) + 1, oy + size[1])
        seen_left, seen_top = max(left, ox), max(top, oy)
        if right <= seen_left or bottom <= seen_top:
            continue
        for colour, part in _paints(op):
            if op["kind"] == "box":
                share = _box_coverage(op, part, seen_left, seen_top, right, bottom)
                if np.isscalar(share):
                    continue
                coverage = Image.fromarray(np.rint(share * 255).astype(np.uint8), "L")
            else:
                mask = Image.new("L", ((right - left) * SUPERSAMPLE, (bottom - top) * SUPERSAMPLE))
                _draw_mask(mask, op, part, left, top, cache)
                coverage = mask.reduce(SUPERSAMPLE).crop(
                    (seen_left - left, seen_top - top, right - left, bottom - top))
            if colour[3] < 255:
                coverage = coverage.point(lambda value, a=colour[3]: value * a // 255)
            paint = Image.new("RGBA", coverage.size, colour[:3] + (0,))
            paint.putalpha(coverage)
            image.alpha_composite(paint, (seen_left - ox, seen_top - oy))
    return np.asarray(image)


def _svg_colour(colour: Colour) -> str:
    return "#{:02x}{:02x}{:02x}".format(*colour[:3])


def _svg_paint(attrs: Dict[str, str], key: str, colour: Optional[Colour]) -> None:
    if colour is None:
        attrs[key] = "none"
        return
    attrs[key] = _svg_colour(colour)
    if colour[3] < 255:
        attrs[f"{key}-opacity"] = f"{colour[3] / 255:.3f}"


def _svg_attrs(attrs: Mapping[str, str]) -> str:
    return " ".join(f'{key}="{escape(str(value), {chr(34): "&quot;"})}"' for key, value in attrs.items())


_SVG_ANCHOR = {"l": "start", "m": "middle", "r": "end"}
_SVG_BASELINE = {"a": "text-before-edge", "t": "text-before-edge", "m": "central",
                 "s": "alphabetic", "b": "text-after-edge", "d": "text-after-edge"}


def svg_elements(ops: Sequence[Mapping[str, Any]], cache: Dict[str, Any]) -> List[str]:
    """The operations as SVG elements, in the sheet's pixel space."""
    from . import author_fonts
    out = []
    for op in ops:
        kind = op["kind"]
        if kind == "text":
            font = _font(cache, op["size"], op["face"])
            author_css = author_fonts.css_family_name(op["face"]) if author_fonts.is_author_font(op["face"]) else None
            family = f'"{author_css}"' if author_css else font.getname()[0]
            x, y = op["xy"]
            base = {"x": f"{x:.2f}", "y": f"{y:.2f}", "font-family": f"{family}, serif",
                    "font-size": f"{op['size']:.2f}",
                    "font-style": "italic" if op["face"] == "italic" else "normal",
                    "text-anchor": _SVG_ANCHOR.get(op["anchor"][0], "middle"),
                    "dominant-baseline": _SVG_BASELINE.get(op["anchor"][1], "central")}
            if op["halo"] and op["halo_width"] > 0:
                halo = dict(base, **{"stroke-width": f"{op['halo_width'] * 2:.2f}",
                                     "stroke-linejoin": "round"})
                _svg_paint(halo, "fill", op["halo"])
                _svg_paint(halo, "stroke", op["halo"])
                out.append(f"<text {_svg_attrs(halo)}>{escape(op['text'])}</text>")
            ink = dict(base)
            _svg_paint(ink, "fill", op["fill"])
            out.append(f"<text {_svg_attrs(ink)}>{escape(op['text'])}</text>")
            continue
        attrs: Dict[str, str] = {}
        if kind == "line":
            attrs["points"] = " ".join(f"{x:.2f},{y:.2f}" for x, y in op["points"])
            _svg_paint(attrs, "fill", None)
            _svg_paint(attrs, "stroke", op["stroke"])
            attrs.update({"stroke-width": f"{op['width']:.2f}", "stroke-linejoin": "round",
                          "stroke-linecap": "round"})
            out.append(f"<polyline {_svg_attrs(attrs)}/>")
            continue
        if kind == "circle":
            (x, y), r = op["c"], op["r"]
            attrs.update({"cx": f"{x:.2f}", "cy": f"{y:.2f}", "r": f"{r:.2f}"})
            tag = "circle"
        elif kind == "box":
            x0, y0, x1, y1 = op["box"]
            attrs.update({"x": f"{x0:.2f}", "y": f"{y0:.2f}", "width": f"{x1 - x0:.2f}",
                          "height": f"{y1 - y0:.2f}"})
            tag = "rect"
        else:
            attrs["d"] = " ".join(
                "M" + " L".join(f"{x:.2f} {y:.2f}" for x, y in ring) + " Z"
                for ring in op["rings"])
            if len(op["rings"]) > 1:
                attrs["fill-rule"] = "evenodd"
            tag = "path"
        _svg_paint(attrs, "fill", op.get("fill"))
        _svg_paint(attrs, "stroke", op.get("stroke") if op["width"] > 0 else None)
        if op.get("stroke") and op["width"] > 0:
            attrs.update({"stroke-width": f"{op['width']:.2f}", "stroke-linejoin": "round"})
        out.append(f"<{tag} {_svg_attrs(attrs)}/>")
    return out


# ---------------------------------------------------------------------------
# Shared geometry
# ---------------------------------------------------------------------------

def _bezier(p0: Point, p1: Point, p2: Point, p3: Point, steps: int = 12) -> List[Point]:
    out = []
    for index in range(steps + 1):
        t = index / steps
        u = 1 - t
        out.append((u ** 3 * p0[0] + 3 * u * u * t * p1[0] + 3 * u * t * t * p2[0] + t ** 3 * p3[0],
                    u ** 3 * p0[1] + 3 * u * u * t * p1[1] + 3 * u * t * t * p2[1] + t ** 3 * p3[1]))
    return out


def _arc(x: float, y: float, r: float, start: float, end: float, steps: int = 24) -> List[Point]:
    """Points on a circle, angles in degrees clockwise from north."""
    return [(x + math.sin(math.radians(a)) * r, y - math.cos(math.radians(a)) * r)
            for a in np.linspace(start, end, steps + 1)]


def _place(shape: Sequence[Point], x: float, y: float, scale: float, flip: bool = False
           ) -> List[Point]:
    return [(x + (-px if flip else px) * scale, y + py * scale) for px, py in shape]


def _point_halves(x: float, y: float, angle: float, length: float, half: float,
                  ink: Colour, paper: Colour, weight: float) -> List[Dict[str, Any]]:
    """One point of a rose: a dark half and a light half, lit from the west."""
    a = math.radians(angle)
    tip = (x + math.sin(a) * length, y - math.cos(a) * length)
    side = (math.cos(a) * half, math.sin(a) * half)
    left = (x - side[0], y - side[1])
    right = (x + side[0], y + side[1])
    return [poly([tip, left, (x, y)], ink, ink, weight * .5),
            poly([tip, right, (x, y)], paper, ink, weight)]


def _hatched_point(x: float, y: float, angle: float, length: float, half: float,
                   ink: Colour, paper: Colour, weight: float, lines: int = 5
                   ) -> List[Dict[str, Any]]:
    """An engraver's point: both halves open, the shaded one ruled."""
    a = math.radians(angle)
    tip = (x + math.sin(a) * length, y - math.cos(a) * length)
    side = (x - math.cos(a) * half, y - math.sin(a) * half)
    other = (x + math.cos(a) * half, y + math.sin(a) * half)
    ops = [poly([tip, side, (x, y), other], paper, ink, weight)]
    for index in range(1, lines + 1):
        f = index / (lines + 1)
        start = (x + f * (side[0] - x), y + f * (side[1] - y))
        end = (side[0] + (1 - f) * (tip[0] - side[0]), side[1] + (1 - f) * (tip[1] - side[1]))
        ops.append(line([start, end], ink, weight * .6))
    ops.append(line([(x, y), tip], ink, weight * .8))
    return ops


# ---------------------------------------------------------------------------
# What every piece reads
# ---------------------------------------------------------------------------

def _hex(value: Optional[str], fallback: Colour) -> Colour:
    return ImageColor.getrgb(value) + (255,) if value else fallback


class Look:
    """One furniture layer's ink, paper, type and place on the sheet."""

    def __init__(self, plan: Mapping[str, Any], layer: str):
        from .cartography import style
        own = style(plan, layer)
        # A new piece of furniture letters itself like the sheet's captions
        # or names until the author styles it, so a recipe's halo and faces
        # reach it without a second choice.
        lettering = {**style(plan, "labels"), **style(plan, "captions")}
        self.spec = own
        self.width = int(plan["resolution"]["width"])
        self.height = int(plan["resolution"]["height"])
        self.base = min(self.width, 2 * self.height)
        self.unit = self.base / 100.0
        self.scale = float(own.get("size", 1))
        self.u = self.unit * self.scale
        self.ink = _hex(own.get("color"), DEFAULT_INK)
        self.paper = _hex(own.get("halo_color") or lettering.get("halo_color"), DEFAULT_PAPER)
        self.halo_width = float(own.get("halo_width", lettering.get("halo_width", 1)))
        self.face = own.get("font") or lettering.get("font") or "serif"
        self.design = own.get("design", DESIGNS[layer][0])
        # The sheet's own words (Legend, Scale true at...) are lettered in
        # the interface language the author asked for the sheet in.
        self.language = plan.get("language") or "en"
        px, py = POSITIONS[layer] if layer in POSITIONS else (50.0, 50.0)
        self.x = self.width * float(own.get("x", px)) / 100.0
        self.y = self.height * float(own.get("y", py)) / 100.0
        # The frame a piece is kept inside: the neatline's inner edge when the
        # sheet has a border, or a sliver of paper when it does not.
        self.margin = self.unit * .8
        if layer != "border" and "border" in (plan.get("layer_ids") or ()):
            frame = style(plan, "border")
            self.margin += (float(frame.get("inset", DEFAULT_BORDER_INSET)) * self.base / 100.0
                            + 1.6 * self.unit * float(frame.get("size", 1)))

    def settle(self, left: float, top: float, right: float, bottom: float) -> None:
        """Move the anchor so a piece reaching ``left`` .. ``bottom`` from it
        stays inside the frame, wherever the author dropped it."""
        for attribute, low, high, extent in (("x", left, right, self.width),
                                             ("y", top, bottom, self.height)):
            at = getattr(self, attribute)
            room_low, room_high = self.margin - low, extent - self.margin - high
            if room_low <= room_high:
                setattr(self, attribute, min(max(at, room_low), room_high))
            else:
                setattr(self, attribute, (room_low + room_high) / 2)

    def words(self, value: Any) -> str:
        """``value`` said in the sheet's language; author words pass through."""
        return say(value, self.language)

    def number(self, value: float) -> str:
        """A scale's figure grouped and pointed as the sheet's language writes it."""
        group, point = NUMBER_MARKS.get(self.language, (",", "."))
        return f"{value:,g}".replace(",", "\0").replace(".", point).replace("\0", group)

    def halo(self, size: float) -> float:
        """A halo as wide as the labels' own at this text size."""
        return max(.6, size * .08 * self.halo_width) if self.halo_width > 0 else 0.0


def window_degrees(plan: Mapping[str, Any]) -> Dict[str, float]:
    degrees = (plan.get("window") or {}).get("degrees")
    return dict(degrees) if degrees else {"west": -180.0, "east": 180.0,
                                          "north": 90.0, "south": -90.0}


def centre_latitude(plan: Mapping[str, Any]) -> float:
    degrees = window_degrees(plan)
    return (degrees["north"] + degrees["south"]) / 2.0


def km_per_pixel(plan: Mapping[str, Any], radius_km: float, latitude: Optional[float] = None
                 ) -> float:
    """Ground per sheet pixel east to west at ``latitude`` (the sheet's centre)."""
    degrees = window_degrees(plan)
    if latitude is None:
        latitude = centre_latitude(plan)
    span = (degrees["east"] - degrees["west"]) / 360.0
    ground = 2.0 * math.pi * radius_km * span * math.cos(math.radians(latitude))
    sheet = plan.get("sheet")
    if sheet:
        # A flat world's sheet: its width in km, the same at every row.
        ground = float(sheet[0]) * span
    return max(ground, 1e-9) / max(int(plan["resolution"]["width"]), 1)


def latitude_words(latitude: float) -> Any:
    if abs(latitude) < .5:
        return Text("the equator")
    return Text("{degrees}°{hemisphere}", degrees=Figure(abs(latitude), ".0f"),
                hemisphere=Text("N" if latitude > 0 else "S"))


def _nice(target: float) -> float:
    power = 10 ** math.floor(math.log10(max(target, 1e-9)))
    return max(v * power for v in (1, 2, 2.5, 5, 10) if v * power <= target)


def world_title(source: Any) -> str:
    summary = getattr(source, "summary", None) or {}
    names = summary.get("names") if isinstance(summary, Mapping) else None
    name = (names or {}).get("world") if isinstance(names, Mapping) else None
    name = name or (summary.get("world_name") if isinstance(summary, Mapping) else None)
    if not name and getattr(source, "world_dir", None):
        from .manifest import read_json
        import os
        try:
            name = (read_json(os.path.join(source.world_dir, "world.json")) or {}).get("name")
        except (OSError, ValueError):
            name = None
    return " ".join(str(name or "").split())[:120] or "An Atlas of the World"


# ---------------------------------------------------------------------------
# Compass roses
# ---------------------------------------------------------------------------

def _fleur(x: float, y: float, h: float, ink: Colour, paper: Colour, weight: float
           ) -> List[Dict[str, Any]]:
    """A fleur-de-lis whose foot stands on ``(x, y)``, ``h`` tall."""
    petal = (_bezier((0, -.22), (-.22, -.42), (-.16, -.80), (0, -1.0))
             + _bezier((0, -1.0), (.16, -.80), (.22, -.42), (0, -.22))[1:])
    wing = (_bezier((-.06, -.24), (-.12, -.62), (-.52, -.80), (-.54, -.48))
            + _bezier((-.54, -.48), (-.55, -.30), (-.40, -.25), (-.36, -.35))[1:]
            + _bezier((-.36, -.35), (-.31, -.47), (-.18, -.42), (-.06, -.30))[1:])
    foot = (_bezier((0, -.14), (-.09, -.06), (-.06, .06), (0, .14))
            + _bezier((0, .14), (.06, .06), (.09, -.06), (0, -.14))[1:])
    lobe = (_bezier((-.08, -.14), (-.24, -.12), (-.32, -.04), (-.28, .06))
            + _bezier((-.28, .06), (-.20, .00), (-.12, -.04), (-.06, -.14))[1:])
    base = y - .14 * h
    ops = [poly(_place(foot, x, base, h), ink, ink, weight * .5)]
    for flip in (False, True):
        ops.append(poly(_place(lobe, x, base, h, flip), ink, ink, weight * .5))
        ops.append(poly(_place(wing, x, base, h, flip), paper, ink, weight))
    ops.append(poly(_place(petal, x, base, h), paper, ink, weight))
    ops.append(line(_place([(0, -.92), (0, -.26)], x, base, h), ink, weight * .6))
    ops.append(rect(x - .30 * h, base - .25 * h, x + .30 * h, base - .13 * h, ink, ink, weight * .5))
    return ops


def compass(look: Look, cache: Dict[str, Any]) -> List[Dict[str, Any]]:
    r = look.unit * 2.3 * look.scale
    letter = max(9.0, look.base / 100 * look.scale)
    reach = r + letter * 1.4
    look.settle(-reach, -max(reach, r * 1.5), reach, reach)
    x, y = look.x, look.y
    ink, paper = look.ink, look.paper
    w = max(.6, r * .025)
    face = look.spec.get("font") or "display"
    halo = look.halo(letter)
    ops: List[Dict[str, Any]] = []

    def letters(distance: float, which: str = "N", size: float = letter, face_: str = face):
        for word, angle in zip("NESW", (0, 90, 180, 270)):
            if word in which:
                a = math.radians(angle)
                ops.append(text(x + math.sin(a) * distance, y - math.cos(a) * distance,
                                look.words(Text(word)), size, face_, ink, "mm", paper, halo))

    design = look.design
    if design == "custom":
        from .furniture_designs import rose_ops
        params = dict(look.spec.get("custom") or {})
        # The sheet's own ink and paper colour it until the design says.
        params.setdefault("ink", "#%02x%02x%02x" % ink[:3])
        params.setdefault("fill", "#%02x%02x%02x" % paper[:3])
        ops += rose_ops(x, y, r, params, letter=letter, face=face,
                        words=lambda word: look.words(Text(word)))
    elif design == "simple":
        for angle in range(0, 360, 45):
            ops += _point_halves(x, y, angle, r * (1 if angle % 90 == 0 else .65), r * .14,
                                 ink, paper, w)
        letters(r * 1.15 + letter * .5)
    elif design == "sixteen":
        ops.append(circle(x, y, r * .64, None, ink, w * 1.4))
        ops.append(circle(x, y, r * .58, None, ink, w * .6))
        for angle, length, half in ([(a, .5, .07) for a in np.arange(11.25, 360, 22.5)]
                                    + [(a, .75, .10) for a in range(45, 360, 90)]
                                    + [(a, 1.0, .13) for a in range(0, 360, 90)]):
            ops += _point_halves(x, y, float(angle), r * length, r * half, ink, paper, w)
        ops.append(circle(x, y, r * .06, paper, ink, w))
        letters(r * 1.0 + letter * .75, "NESW")
    elif design == "fleur":
        ops.append(circle(x, y, r * .86, paper, ink, w * 1.6))
        ops.append(circle(x, y, r * .76, None, ink, w * .8))
        for angle in np.arange(0, 360, 11.25):
            inner = r * (.76 if angle % 45 == 0 else .80)
            a = math.radians(float(angle))
            ops.append(line([(x + math.sin(a) * inner, y - math.cos(a) * inner),
                             (x + math.sin(a) * r * .86, y - math.cos(a) * r * .86)], ink, w * .7))
        for angle in range(22, 360, 45):
            ops += _point_halves(x, y, angle + .5, r * .42, r * .06, ink, paper, w)
        for angle in range(45, 360, 90):
            ops += _point_halves(x, y, angle, r * .62, r * .10, ink, paper, w)
        for angle in range(90, 360, 90):
            ops += _point_halves(x, y, angle, r * .98, r * .14, ink, paper, w)
        ops += _point_halves(x, y, 0, r * .80, r * .14, ink, paper, w)
        ops += _fleur(x, y - r * .86, r * .62, ink, paper, w)
        for angle in (90, 180, 270):
            a = math.radians(angle)
            ops.append(circle(x + math.sin(a) * r * 1.06, y - math.cos(a) * r * 1.06,
                              r * .05, ink))
        ops.append(circle(x, y, r * .07, paper, ink, w))
        ops.append(circle(x, y, r * .025, ink))
    elif design == "nautical":
        ops.append(circle(x, y, r, paper, ink, w * 1.4))
        ops.append(circle(x, y, r * .88, None, ink, w * .7))
        for angle in range(0, 360, 5):
            inner = r * (.88 if angle % 10 == 0 else .94)
            a = math.radians(angle)
            ops.append(line([(x + math.sin(a) * inner, y - math.cos(a) * inner),
                             (x + math.sin(a) * r, y - math.cos(a) * r)], ink, w * .6))
        for angle in np.arange(0, 360, 11.25):
            a = math.radians(float(angle))
            ops.append(line([(x, y), (x + math.sin(a) * r * .88, y - math.cos(a) * r * .88)],
                            _alpha(ink, .45), w * .45))
        small = letter * .55
        for angle in range(30, 360, 30):
            if angle % 90:
                a = math.radians(angle)
                ops.append(text(x + math.sin(a) * r * 1.16, y - math.cos(a) * r * 1.16,
                                str(angle), small, "serif", ink, "mm", paper, look.halo(small)))
        for angle in range(45, 360, 90):
            ops += _point_halves(x, y, angle, r * .46, r * .08, ink, paper, w)
        for angle in range(0, 360, 90):
            ops += _point_halves(x, y, angle, r * .74, r * .12, ink, paper, w)
        ops.append(circle(x, y, r * .05, paper, ink, w))
        letters(r * 1.0 + letter * .7, "NESW")
    elif design == "arrow":
        tip = (x, y - r)
        ops.append(poly([tip, (x - r * .22, y + r * .55), (x, y + r * .30)], ink, ink, w * .5))
        ops.append(poly([tip, (x + r * .22, y + r * .55), (x, y + r * .30)], paper, ink, w))
        ops.append(circle(x, y + r * .30, r * .09, paper, ink, w))
        letters(r * 1.0 + letter * .62)
    elif design == "star":
        for angle in range(45, 360, 90):
            ops += _point_halves(x, y, angle, r * .55, r * .10, ink, paper, w)
        ops.append(circle(x, y, r * .40, None, ink, w * 1.2))
        ops.append(circle(x, y, r * .34, None, _alpha(ink, .6), w * .6))
        for angle in range(0, 360, 90):
            ops += _point_halves(x, y, angle, r, r * .20, ink, paper, w)
        ops.append(circle(x, y, r * .05, ink))
        letters(r * 1.0 + letter * .62)
    elif design == "chart":
        # A sea chart's rose: the true ring outside, graduated and figured
        # every thirty degrees, and the magnetic ring inside it turned by the
        # variation, with its own north arrow and the variation lettered
        # across the middle.
        ops.append(circle(x, y, r, paper, ink, w * 1.4))
        ops.append(circle(x, y, r * .86, None, ink, w * .7))
        for angle in range(0, 360, 5):
            inner = r * (.86 if angle % 30 == 0 else .9 if angle % 10 == 0 else .94)
            a = math.radians(angle)
            ops.append(line([(x + math.sin(a) * inner, y - math.cos(a) * inner),
                             (x + math.sin(a) * r, y - math.cos(a) * r)], ink, w * .6))
        small = letter * .5
        for angle in range(30, 360, 30):
            if angle % 90:
                a = math.radians(angle)
                ops.append(text(x + math.sin(a) * r * 1.16, y - math.cos(a) * r * 1.16,
                                str(angle), small, "serif", ink, "mm", paper, look.halo(small)))
        turn = -CHART_VARIATION
        ops.append(circle(x, y, r * .62, None, ink, w * 1.0))
        ops.append(circle(x, y, r * .56, None, _alpha(ink, .7), w * .5))
        for angle in range(0, 360, 10):
            a = math.radians(angle + turn)
            inner = r * (.52 if angle % 90 == 0 else .56)
            ops.append(line([(x + math.sin(a) * inner, y - math.cos(a) * inner),
                             (x + math.sin(a) * r * .62, y - math.cos(a) * r * .62)], ink, w * .5))
        for angle in range(0, 360, 90):
            ops += _point_halves(x, y, angle + turn, r * (.5 if angle else .6), r * .07, ink, paper, w)
        ops.append(circle(x, y, r * .04, paper, ink, w))
        ops.append(text(x, y + r * .3, look.words(Text("Var. {degrees}° W", degrees=Figure(CHART_VARIATION, ".0f"))),
                        small, "serif", ink, "mm", paper, look.halo(small)))
        letters(r * 1.0 + letter * .7, "N")
    elif design == "wind_rose":
        # The rhumb web first, so the rose sits on it. Its lines are
        # decoration over the map, not the piece: a drag picks the rose up
        # by the rose alone (``extents``).
        for index in range(32):
            angle = index * 11.25
            colour = ink if index % 4 == 0 else RHUMB_GREEN if index % 2 == 0 else RHUMB_RED
            a = math.radians(angle)
            ray = line([(x + math.sin(a) * r * .92, y - math.cos(a) * r * .92),
                        (x + math.sin(a) * r * RHUMB_REACH, y - math.cos(a) * r * RHUMB_REACH)],
                       _alpha(colour, .55 if index % 4 == 0 else .4), w * (.8 if index % 4 == 0 else .55))
            ray["web"] = True
            ops.append(ray)
        ops.append(circle(x, y, r * .92, paper, ink, w * 1.2))
        ops.append(circle(x, y, r * .84, None, _alpha(ink, .7), w * .6))
        for angle in np.arange(11.25, 360, 22.5):
            ops += _point_halves(x, y, float(angle), r * .5, r * .06, RHUMB_RED, paper, w * .8)
        for angle in range(22, 360, 45):
            ops += _point_halves(x, y, angle + .5, r * .66, r * .08, RHUMB_GREEN, paper, w * .8)
        for angle in range(0, 360, 45):
            ops += _point_halves(x, y, angle, r * (.98 if angle % 90 == 0 else .82),
                                 r * .13, ink, paper, w)
        ops.append(circle(x, y, r * .1, paper, ink, w))
        ops.append(circle(x, y, r * .04, RHUMB_RED))
        # North a fleur-de-lis and east the cross of the Levant, as the
        # Catalan charts mark them.
        ops += _fleur(x, y - r * .98, r * .5, ink, paper, w)
        cx, cy, arm = x + r * 1.12, y, r * .13
        ops.append(line([(cx - arm, cy), (cx + arm, cy)], RHUMB_RED, w * 2.2))
        ops.append(line([(cx, cy - arm), (cx, cy + arm)], RHUMB_RED, w * 2.2))
    else:  # engraved
        ops.append(circle(x, y, r * .98, None, ink, w * 1.8))
        ops.append(circle(x, y, r * .92, None, ink, w * .6))
        for angle in np.arange(0, 360, 7.5):
            a = math.radians(float(angle))
            ops.append(circle(x + math.sin(a) * r * .84, y - math.cos(a) * r * .84,
                              r * .012 + w * .3, ink))
        for angle in range(45, 360, 90):
            ops += _hatched_point(x, y, angle, r * .62, r * .12, ink, paper, w, 3)
        for angle in range(0, 360, 90):
            ops += _hatched_point(x, y, angle, r * .96, r * .17, ink, paper, w, 5)
        ops.append(circle(x, y, r * .06, paper, ink, w))
        letters(r * 1.0 + letter * .7, "NESW", letter * .9, "italic")
    return ops


# ---------------------------------------------------------------------------
# Scale bars
# ---------------------------------------------------------------------------

UNIT_KM = {"km": 1.0, "mi": 1.609344, "nmi": 1.852}


def scale_length(plan: Mapping[str, Any], radius_km: float, unit: str, target_px: float
                 ) -> Tuple[float, float]:
    """``(distance, pixels)``: a round distance in ``unit`` and its bar length."""
    per_px = km_per_pixel(plan, radius_km) / UNIT_KM[unit]
    distance = _nice(target_px * per_px)
    return distance, distance / per_px


#: A local scene's second unit on a dual scale bar.
SCENE_OTHER_UNIT = {"ft": "m", "m": "ft", "mi": "km", "km": "mi"}


def scene_scale(plan: Mapping[str, Any]) -> Optional[Tuple[str, float]]:
    """A local scene's unit and how much of it one sheet pixel spans, or
    None for a sheet of the world (world/map_scene.py coordinates)."""
    coordinates = plan.get("coordinates") or {}
    if coordinates.get("space") != "local":
        return None
    width = max(int(plan["resolution"]["width"]), 1)
    return str(coordinates.get("unit") or "ft"), float(coordinates.get("width") or width) / width


def scale_bar(look: Look, plan: Mapping[str, Any], source: Any, cache: Dict[str, Any]
              ) -> List[Dict[str, Any]]:
    scene = scene_scale(plan)
    if scene:
        unit = scene[0]
    else:
        unit = plan["appearance"]["scale_unit"]
        radius = float(source.radius_km)
    weight = max(1.5, look.base / 700 * look.scale)
    size = max(9.0, look.base / 100 * look.scale)
    small = size * .78
    face = look.spec.get("font") or "serif"
    ink, paper = look.ink, look.paper
    target = look.base * .16 * look.scale

    def measure(name: str) -> Tuple[float, float]:
        if not scene:
            return scale_length(plan, radius, name, target)
        # A scene's ground is its own grid's (feet, metres, miles or squares).
        from .scene_height import UNIT_METRES
        per_px = scene[1] * UNIT_METRES[scene[0]] / UNIT_METRES[name]
        value = _nice(target * per_px)
        return value, value / per_px

    distance, length = measure(unit)
    lead = length / 4 + size * 1.5 if look.design == "blocks" else size * 1.5
    look.settle(-lead, -size * 2.2, length * 1.25 + size * 3.5, size * 3.2)
    x, y = look.x, look.y
    ops: List[Dict[str, Any]] = []
    halo = look.halo(size)

    def label(at: float, value: float, up: bool = True, lift: float = 3.0):
        ops.append(text(at, y - weight * lift if up else y + weight * lift, look.number(value), size,
                        face, ink, "ms" if up else "ma", paper, halo))

    def unit_word(at: float, words: str, dy: float = 0.0, value: Optional[float] = None):
        # Clear of the last number, which is centred on the bar's end.
        clear = text_width(cache, look.number(distance if value is None else value), size, face) / 2
        ops.append(text(at + clear + size * .35, y + dy, words, size, face, ink, "lm", paper, halo))

    design = look.design
    if scene and design == "dual" and unit not in SCENE_OTHER_UNIT:
        design = "line"  # game squares have no second unit
    note_y = y + weight * 3 + size * .2
    end = x + length
    if design == "line":
        ops.append(line([(x, y), (end, y)], ink, weight))
        for part in range(5):
            xx = x + length * part / 4
            ops.append(line([(xx, y - weight * 2), (xx, y + weight * 2)], ink, weight))
        for part in (0, 2, 4):
            label(x + length * part / 4, distance * part / 4)
        unit_word(end, unit)
    elif design == "blocks":
        tall = weight * 3
        for part in range(4):
            x0 = x + length * part / 4
            ops.append(rect(x0, y - tall / 2, x0 + length / 4, y + tall / 2,
                            ink if part % 2 == 0 else paper, ink, weight * .5))
        # A first quarter split again, the way a surveyor's bar reads short runs.
        for part in range(4):
            x0 = x - length / 4 + length / 16 * part
            ops.append(rect(x0, y - tall / 2, x0 + length / 16, y + tall / 2,
                            paper if part % 2 == 0 else ink, ink, weight * .5))
        label(x - length / 4, distance / 4)
        for part in (0, 2, 4):
            label(x + length * part / 4, distance * part / 4)
        unit_word(end, unit)
        note_y = y + tall / 2 + size * .4
    elif design == "ticks":
        ops.append(line([(x, y), (end, y)], ink, weight))
        for part in range(21):
            xx = x + length * part / 20
            reach = weight * (5 if part % 10 == 0 else 3.5 if part % 5 == 0 else 2)
            ops.append(line([(xx, y), (xx, y - reach)], ink, weight * (1 if part % 5 == 0 else .6)))
        for part in (0, 2, 4):
            label(x + length * part / 4, distance * part / 4, lift=6.0)
        unit_word(end, unit)
    else:  # dual: the chosen unit above, another below
        other = SCENE_OTHER_UNIT[unit] if scene else "mi" if unit == "km" else "km"
        second, second_length = measure(other)
        reach = max(end, x + second_length)
        ops.append(line([(x, y), (reach, y)], ink, weight))
        for part in range(5):
            xx = x + length * part / 4
            ops.append(line([(xx, y), (xx, y - weight * 2.5)], ink, weight))
            xx = x + second_length * part / 4
            ops.append(line([(xx, y), (xx, y + weight * 2.5)], ink, weight))
        label(x, 0)
        label(end, distance)
        label(x, 0, up=False)
        label(x + second_length, second, up=False)
        unit_word(reach, unit, -size * .7)
        unit_word(reach, other, size * .7, second)
        note_y = y + weight * 3 + size * 1.5
    if scene or plan.get("sheet"):
        # A scene, or a flat world's sheet, is flat: the bar holds everywhere on it.
        return ops
    latitude = centre_latitude(plan)
    ops.append(text((x + end) / 2, note_y,
                    look.words(Text("Scale true at {latitude}", latitude=latitude_words(latitude))), small,
                    "italic", ink, "ma", paper, look.halo(small)))
    return ops


# ---------------------------------------------------------------------------
# Cartouche
# ---------------------------------------------------------------------------

def cartouche_lines(look: Look, source: Any) -> List[Tuple[str, str, float]]:
    from . import author_fonts
    spec = look.spec
    u = look.u
    chosen = look.face if author_fonts.is_author_font(look.face) else ""
    lines = [(spec.get("title") or world_title(source), chosen or spec.get("font") or "display", 2.4 * u)]
    for key, face, size in (("subtitle", "italic", 1.35 * u), ("author", "serif", 1.05 * u),
                            ("date", "serif", 1.0 * u)):
        if spec.get(key):
            lines.append((spec[key], chosen or face, size))
    return lines


def _shield(x: float, top: float, w: float, h: float) -> List[Point]:
    """A heater shield, ``w`` wide and ``h`` tall, its top edge centred on ``x``."""
    half = w / 2
    side = (_bezier((half, 0), (half, h * .45), (half * .8, h * .78), (0, h), 14))
    left = [(-px, py) for px, py in reversed(side)]
    return [(x + px, top + py) for px, py in [(-half, 0)] + side + left[1:]]


def cartouche(look: Look, source: Any, cache: Dict[str, Any]) -> List[Dict[str, Any]]:
    u = look.u
    ink, paper = look.ink, look.paper
    lines = cartouche_lines(look, source)
    widths = [text_width(cache, words, size, face) for words, face, size in lines]
    heights = [size * 1.3 for _, _, size in lines]
    pad = 1.6 * u
    w = max(max(widths) + 2 * pad, 14 * u)
    h = sum(heights) + 1.4 * pad
    design = look.design
    if design == "custom":
        from .furniture_designs import CARTOUCHE_DEFAULT, cartouche_ops, clean_params
        params = clean_params("cartouche", look.spec.get("custom") or CARTOUCHE_DEFAULT)
        frame = params["frame"]
        cw = max(w * (1.28 if frame in ("scroll", "banner") else 1.15), 18 * u)
        ch = max(h * (1.35 if frame == "shield" else 1.15), 8 * u)
        if frame == "shield":
            ch = max(ch, cw * 0.85)
        above = ch * 0.22 if params["arms"] and frame != "shield" else 0.0
        look.settle(-cw / 2.0, -ch / 2.0 - above, cw / 2.0, ch / 2.0)
        title_text = look.spec.get("title") or world_title(source)
        sub_text = look.spec.get("subtitle") or ""
        extras = [look.spec[k] for k in ("author", "date") if look.spec.get(k)]
        return cartouche_ops(look.x, look.y, cw, ch, params,
                             title=title_text, subtitle=sub_text, extra_lines=extras, cache=cache)
    top_room = 0.0
    if design == "shield":
        top_room = 1.6 * u
    if design == "engraved" and len(lines) > 1:
        top_room = 1.0 * u
    if design == "ribbon":
        w = max(widths[0] + 6 * u, max(widths[1:] or [0]) + 2 * pad, 14 * u)
    h += top_room
    half = w / 2 + (1.5 * u if design == "scroll" else 0.0)
    if design == "ribbon":
        half = max(half, widths[0] / 2 + 5.8 * u)
    above = {"shield": 2.1 * u, "scroll": 1.4 * u}.get(design, 0.0)
    below = 1.4 * u if design == "scroll" else 0.0
    look.settle(-half, -h / 2 - above, half, h / 2 + below)
    x0, y0 = look.x - w / 2, look.y - h / 2
    x1, y1 = x0 + w, y0 + h
    weight = max(.8, u * .12)
    ops: List[Dict[str, Any]] = []
    if design == "atlas":
        ops.append(rect(x0, y0, x1, y1, paper, ink, weight * 2.4))
        ops.append(rect(x0 + .45 * u, y0 + .45 * u, x1 - .45 * u, y1 - .45 * u, None, ink, weight * .7))
    elif design == "engraved":
        ops.append(rect(x0, y0, x1, y1, paper, ink, weight * .8))
        ops.append(rect(x0 + .5 * u, y0 + .5 * u, x1 - .5 * u, y1 - .5 * u, None, ink, weight * 1.6))
        corner = .9 * u
        for cx, cy in ((x0, y0), (x1, y0), (x0, y1), (x1, y1)):
            ops.append(rect(cx - corner / 2, cy - corner / 2, cx + corner / 2, cy + corner / 2,
                            paper, ink, weight))
            ops.append(poly([(cx, cy - corner * .3), (cx + corner * .3, cy), (cx, cy + corner * .3),
                             (cx - corner * .3, cy)], ink))
    elif design == "scroll":
        roll = 1.3 * u
        ops.append(rect(x0, y0, x1, y1, paper, ink, weight))
        for side, edge in ((-1, x0), (1, x1)):
            rx0, rx1 = sorted((edge, edge + side * roll))
            ops.append(rect(rx0, y0 - .7 * u, rx1, y1 + .7 * u, paper, ink, weight))
            ops.append(line([((rx0 + rx1) / 2 + side * roll * .2, y0 - .4 * u),
                             ((rx0 + rx1) / 2 + side * roll * .2, y1 + .4 * u)],
                            _alpha(ink, .35), weight * .8))
            for cy in (y0 - .7 * u, y1 + .7 * u):
                ops.append(circle((rx0 + rx1) / 2, cy, roll * .55, paper, ink, weight))
                ops.append(circle((rx0 + rx1) / 2, cy, roll * .25, None, ink, weight * .8))
    elif design == "ribbon":
        band_h = heights[0] + .8 * u
        bx0, bx1 = look.x - (widths[0] / 2 + 2.6 * u), look.x + (widths[0] / 2 + 2.6 * u)
        by0 = y0
        tail = 3.2 * u
        drop = .9 * u
        shade = _alpha(ink, .55)
        for side in (-1, 1):
            inner = bx0 + 1.2 * u if side < 0 else bx1 - 1.2 * u
            outer = (bx0 - tail) if side < 0 else (bx1 + tail)
            notch = outer - side * 1.0 * u
            ty0, ty1 = by0 + drop, by0 + drop + band_h
            ops.append(poly([(inner, ty0), (outer, ty0), (notch, (ty0 + ty1) / 2), (outer, ty1),
                             (inner, ty1)], paper, ink, weight))
            fold = bx0 if side < 0 else bx1
            ops.append(poly([(fold, by0 + band_h), (inner, ty1), (fold, ty1)], shade, ink, weight * .6))
        ops.append(rect(bx0, by0, bx1, by0 + band_h, paper, ink, weight * 1.2))
    else:  # shield
        ops.append(rect(x0, y0, x1, y1, paper, ink, weight * 2.0))
        ops.append(rect(x0 + .45 * u, y0 + .45 * u, x1 - .45 * u, y1 - .45 * u, None, ink, weight * .7))
        sw, sh = 3.0 * u, 3.6 * u
        top = y0 - sh * .55
        ops.append(poly(_shield(look.x, top, sw, sh), paper, ink, weight * 1.8))
        ops.append(poly(_shield(look.x, top + .35 * u, sw - .7 * u, sh - .9 * u), None, ink, weight * .6))
        star = []
        for index in range(10):
            radius = sw * (.22 if index % 2 == 0 else .09)
            angle = math.tau * index / 10
            star.append((look.x + math.sin(angle) * radius, top + sh * .42 - math.cos(angle) * radius))
        ops.append(poly(star, ink))
    cursor = y0 + .7 * pad + (top_room if design == "shield" else 0.0)
    if design == "ribbon":
        cursor = y0 + .4 * u
    for index, ((words, face, size), height) in enumerate(zip(lines, heights)):
        plain = design == "ribbon" and index > 0
        ops.append(text(look.x, cursor + height / 2, words, size, face, ink, "mm",
                        paper if plain else None, look.halo(size) if plain else 0.0))
        cursor += height
        if index == 0 and design == "ribbon":
            cursor += 1.4 * u
        if index == 0 and design == "engraved" and len(lines) > 1:
            # A rule with a lozenge between the title and the rest.
            span = min(w * .3, widths[0] / 2)
            yy = cursor + .3 * u
            ops.append(line([(look.x - span, yy), (look.x + span, yy)], ink, weight * .7))
            d = .35 * u
            ops.append(poly([(look.x, yy - d), (look.x + d, yy), (look.x, yy + d), (look.x - d, yy)], ink))
            cursor += 1.0 * u
    return ops


# ---------------------------------------------------------------------------
# Legend
# ---------------------------------------------------------------------------

def _window_cells(plan: Mapping[str, Any], source: Any) -> Tuple[slice, slice]:
    """The rows and columns of the saved grid the sheet's window covers."""
    cells = (plan.get("window") or {}).get("cells")
    rows, columns = source.rows, source.columns
    if cells:
        c0, r0, c1, r1 = (int(math.floor(cells[0])), int(math.floor(cells[1])),
                          int(math.ceil(cells[2])), int(math.ceil(cells[3])))
    else:
        c0, r0, c1, r1 = 0, 0, columns, rows
    c0, c1 = max(0, c0), min(columns, max(c1, c0 + 1))
    r0, r1 = max(0, r0), min(rows, max(r1, r0 + 1))
    return slice(r0, r1), slice(c0, c1)


def _in_window(plan: Mapping[str, Any], source: Any, field: Any) -> np.ndarray:
    rows, columns = _window_cells(plan, source)
    return np.asarray(field)[rows, columns]


def _shows_point(plan: Mapping[str, Any], source: Any, row: float, column: float) -> bool:
    rows, columns = _window_cells(plan, source)
    return rows.start <= row < rows.stop and columns.start <= column < columns.stop


def _present_biomes(plan: Mapping[str, Any], source: Any, limit: int = 10
                    ) -> List[Tuple[int, float]]:
    from .sea_basins import land_heights
    biome = _in_window(plan, source, source.biome_id)
    land = _in_window(plan, source, np.asarray(land_heights(source)) > 0.0)
    if not land.any():
        return []
    from .biomes import BIOME_INDEX
    # Water classes have their own rows (lakes, salt pans) or none at all.
    water = {BIOME_INDEX[name] for name in ("ocean", "shelf", "reef", "lake", "salt_pan")}
    counts = np.bincount(np.clip(biome[land].astype(np.int64), 0, None))
    total = float(land.sum())
    found = [(int(index), count / total) for index, count in enumerate(counts)
             if count / total >= .015 and index not in water]
    found.sort(key=lambda item: -item[1])
    return found[:limit]


def legend_entries(plan: Mapping[str, Any], source: Any) -> List[Dict[str, Any]]:
    """One row for each thing the sheet's own layers draw, most read first."""
    from . import cartography
    from .render_studio import INK, water_inks
    chosen = list(plan.get("layer_ids") or [])
    appearance = plan.get("appearance") or {}
    inks = water_inks(plan.get("map_style"), plan)
    entries: List[Dict[str, Any]] = []

    def ink(layer: str, fallback: Sequence[int]) -> Colour:
        colour = cartography.color(plan, layer, tuple(fallback[:3]) + (255,))
        return colour[:3] + (255,)

    if "settlements" in chosen:
        symbol = cartography.style(plan, "settlements").get("symbol", "default")
        colour = ink("settlements", (35, 31, 29))
        width = int(plan["resolution"]["width"])
        kept, _ = cartography.settlement_records(
            source, width, appearance.get("settlement_density", 1),
            cartography.style(plan, "settlements").get("size", 1), plan)
        ranks = {min(int(record["rank"]), 2) for record in kept
                 if _shows_point(plan, source, record["row"], record["column"])}
        if ranks and symbol == "default" and appearance.get("stamp_style") != "painted":
            # A row for each tier the sheet draws, its mark at the tier's own
            # size against a capital's (cartography.TIER_SYMBOL_SCALE).
            scales = cartography.TIER_SYMBOL_SCALE
            for rank, key, shape, words in ((0, "capital", "square", Text("Capital")),
                                            (1, "regional", "circle", Text("Regional centre")),
                                            (2, "town", "circle", Text("Town"))):
                if rank in ranks:
                    entries.append({"key": key, "kind": "symbol", "symbol": shape, "colour": colour,
                                    "size": scales[rank] / scales[0], "label": words})
        elif ranks and symbol != "default":
            entries.append({"key": "settlement", "kind": "symbol", "symbol": symbol, "colour": colour, "label": Text("Settlement")})
    if "landmarks" in chosen:
        colour = ink("landmarks", (125, 61, 52))
        categories = {record.get("category") for record in cartography.lore_records(source, "landmarks")
                      if _shows_point(plan, source, (90 - float(record.get("lat", 0))) / 180 * source.rows,
                                      (float(record.get("lon", 0)) + 180) / 360 * source.columns)}
        for category, symbol, words in (("wonders", "star", Text("Wonder")), ("passes", "triangle", Text("Mountain pass"))):
            if category in categories:
                entries.append({"key": category, "kind": "symbol", "symbol": symbol, "colour": colour, "label": words})
        if categories - {"wonders", "passes"}:
            entries.append({"key": "story_pins", "kind": "symbol", "symbol": "diamond", "colour": colour, "label": Text("Story pin")})
    if "roads" in chosen:
        # A row for each rank the sheet's roads hold, at its own weight
        # (cartography.ROAD_RANK_WIDTH), the busiest first.
        from .route_kinds import rank_of
        held = {rank_of(record.get("kind")) for record in cartography.lore_records(source, "roads")}
        widths = dict(cartography.ROAD_RANK_WIDTH)
        for rank, key, words in (("trunk", "trunk_roads", Text("Trunk road")), ("spur", "roads", Text("Road")),
                                 ("track", "tracks", Text("Track"))):
            if rank in held:
                entries.append({"key": key, "kind": "line", "colour": ink("roads", (142, 92, 52)),
                                "width": .22 * widths[rank], "label": words})
    if "sea_lanes" in chosen and cartography.lore_records(source, "sea_lanes"):
        entries.append({"key": "sea_lanes", "kind": "line", "colour": ink("sea_lanes", cartography.DIVISION_INK),
                        "width": .22, "label": Text("Sea lane")})
    if "borders" in chosen:
        entries.append({"key": "borders", "kind": "line", "colour": ink("borders", (168, 74, 62)), "width": .26,
                        "label": Text("Realm border")})
    if "divisions" in chosen and cartography.lore_records(source, "divisions"):
        entries.append({"key": "divisions", "kind": "line", "colour": ink("divisions", cartography.DIVISION_INK),
                        "width": .18, "label": Text("Region boundary")})
    if "rivers" in chosen and (bool(np.any(_in_window(plan, source, source.is_river)))
                               or float(np.max(_in_window(plan, source, source.drainage))) > 0.0):
        entries.append({"key": "rivers", "kind": "line", "colour": ink("rivers", inks["river"]), "width": .26, "label": Text("River")})
    if "lakes" in chosen and bool(np.any(_in_window(plan, source, source.lake))):
        entries.append({"key": "lakes", "kind": "swatch", "colour": ink("lakes", inks["lake"]), "label": Text("Lake")})
    if "lakes" in chosen and bool(np.any(_in_window(plan, source, source.salt_pan))):
        entries.append({"key": "salt_pans", "kind": "swatch", "colour": (226, 222, 208, 255), "label": Text("Salt pan")})
    surface = _in_window(plan, source, getattr(source, "surface", source.elevation))
    if "contours" in chosen and float(np.max(surface)) >= float(appearance.get("contour_interval", 500)):
        entries.append({"key": "contours", "kind": "line", "colour": ink("contours", cartography.CONTOUR_INK[:3]), "width": .12,
                        "label": Text("Contour every {interval} m",
                                      interval=f"{appearance.get('contour_interval', 500):g}")})
    if "graticule" in chosen:
        entries.append({"key": "graticule", "kind": "line", "colour": ink("graticule", INK), "width": .1,
                        "label": Text("Parallels and meridians every {step}°",
                                      step=f"{appearance.get('graticule_step', 30):g}")})
    if "biomes" in chosen:
        from .biomes import BIOME_COLORS, BIOME_NAMES
        from .map_appearance import grade_colors
        palette = grade_colors(BIOME_COLORS, plan.get("map_style"))
        for index, _share in _present_biomes(plan, source):
            if 0 <= index < len(BIOME_NAMES):
                colour = tuple(int(v) for v in np.clip(palette[index], 0, 255)) + (255,)
                entries.append({"key": "biomes", "kind": "swatch", "colour": colour, "label": Text(BIOME_NAMES[index])})
    elif "land" in chosen and plan.get("base") != "mono":
        from .map_appearance import land_ramp, ramp_stops
        stops = ramp_stops(plan.get("map_style"), appearance.get("custom_ramp"))[0]
        heights = np.array([50.0, 400.0, 900.0, 1600.0, 2600.0, 4000.0])
        colours = [tuple(int(v) for v in np.clip(c, 0, 255)) + (255,) for c in land_ramp(heights, stops)]
        entries.append({"key": "land", "kind": "ramp", "colours": colours, "label": Text("Lowland to high mountain")})
    # The rows the author left out (the legend's ``omit``, LEGEND_ROWS).
    omit = set(cartography.style(plan, "legend").get("omit") or ())
    return [entry for entry in entries if entry["key"] not in omit]


def _chip(entry: Mapping[str, Any], x: float, y: float, w: float, h: float, u: float,
          ink: Colour, paper: Colour) -> List[Dict[str, Any]]:
    """The mark a legend row explains, in a ``w`` by ``h`` box from ``(x, y)``."""
    kind = entry["kind"]
    edge = _alpha(ink, .55)
    weight = max(.6, u * .06)
    if kind == "swatch":
        return [rect(x, y, x + w, y + h, entry["colour"], edge, weight)]
    if kind == "ramp":
        colours = entry["colours"]
        step = w / len(colours)
        ops = [rect(x + step * index, y, x + step * (index + 1), y + h, colour)
               for index, colour in enumerate(colours)]
        return ops + [rect(x, y, x + w, y + h, None, edge, weight)]
    if kind == "line":
        return [line([(x, y + h / 2), (x + w, y + h / 2)], entry["colour"], max(.8, entry["width"] * u * 1.6))]
    cx, cy, r = x + w / 2, y + h / 2, h * .42 * float(entry.get("size", 1))
    colour = entry["colour"]
    symbol = entry["symbol"]
    if symbol == "circle":
        return [circle(cx, cy, r, colour, paper, weight)]
    if symbol == "square":
        return [rect(cx - r, cy - r, cx + r, cy + r, colour, paper, weight)]
    count = {"triangle": 3, "star": 10}.get(symbol, 4)
    points = []
    for index in range(count):
        reach = r * (.45 if symbol == "star" and index % 2 else 1) * (1.25 if symbol != "diamond" else 1)
        angle = math.tau * index / count
        points.append((cx + math.sin(angle) * reach, cy - math.cos(angle) * reach))
    return [poly(points, colour, paper, weight)]


def legend(look: Look, plan: Mapping[str, Any], source: Any, cache: Dict[str, Any]
           ) -> List[Dict[str, Any]]:
    entries = legend_entries(plan, source)
    if not entries:
        return []
    u = look.u
    ink, paper = look.ink, look.paper
    face = look.spec.get("font") or "serif"
    size = 1.0 * u
    title_size = 1.35 * u
    columns = min(int(look.spec.get("columns", 1)), len(entries))
    per = math.ceil(len(entries) / columns)
    chip_w, chip_h = 2.2 * u, 1.1 * u
    row_h = max(chip_h, size) * 1.45
    gap = .7 * u
    labels = [look.words(entry["label"]) for entry in entries]
    column_w = [chip_w + gap + max(text_width(cache, words, size, face)
                                   for words in labels[c * per:(c + 1) * per])
                for c in range(columns)]
    pad = 1.1 * u
    w = sum(column_w) + 1.6 * u * (columns - 1) + 2 * pad
    title = look.spec.get("title") or look.words(Text("Legend"))
    w = max(w, text_width(cache, title, title_size, "display") + 2 * pad)
    h = pad * 2 + title_size * 1.5 + row_h * per
    look.settle(-w / 2, -h / 2, w / 2, h / 2)
    x0, y0 = look.x - w / 2, look.y - h / 2
    x1, y1 = x0 + w, y0 + h
    weight = max(.8, u * .1)
    design = look.design
    ops: List[Dict[str, Any]] = []
    plain = design == "plain"
    if design == "box":
        ops.append(rect(x0, y0, x1, y1, paper, ink, weight * 1.4))
    elif design == "engraved":
        ops.append(rect(x0, y0, x1, y1, paper, ink, weight * 2.2))
        ops.append(rect(x0 + .4 * u, y0 + .4 * u, x1 - .4 * u, y1 - .4 * u, None, ink, weight * .6))
    halo = look.halo(size) if plain else 0.0
    ops.append(text(look.x, y0 + pad + title_size * .55, title, title_size, "display", ink, "mm",
                    paper if plain else None, look.halo(title_size) if plain else 0.0))
    if design == "engraved":
        rule_y = y0 + pad + title_size * 1.25
        ops.append(line([(x0 + pad, rule_y), (x1 - pad, rule_y)], ink, weight * .6))
    top = y0 + pad + title_size * 1.5
    left = x0 + pad
    for c in range(columns):
        for row, entry in enumerate(entries[c * per:(c + 1) * per]):
            cy = top + row_h * row + row_h / 2
            ops += _chip(entry, left, cy - chip_h / 2, chip_w, chip_h, u, ink, paper)
            ops.append(text(left + chip_w + gap, cy, labels[c * per + row], size, face, ink, "lm",
                            paper if plain else None, halo))
        left += column_w[c] + 1.6 * u
    return ops


# ---------------------------------------------------------------------------
# Neatline and border
# ---------------------------------------------------------------------------

def _degree_step(span: float, pixels: float, unit: float) -> float:
    """A whole graduation in degrees giving divisions at least ~4 units apart."""
    for step in (.25, .5, 1, 2, 5, 10, 15, 30, 45, 90):
        if pixels * step / max(span, 1e-9) >= unit * 4:
            return float(step)
    return 90.0


def _degree_words(value: float, positive: str, negative: str, language: str = "en") -> str:
    rounded = round(value, 2)
    if abs(rounded) < 1e-9:
        return "0°"
    words = f"{abs(rounded):g}°"
    return words + say(Text(positive if rounded > 0 else negative), language)


def _meander(start: Point, along: Point, across: Point, length: float, band: float) -> List[Point]:
    """A running Greek key along one edge, ``band`` deep, fitted to ``length``."""
    periods = max(1, int(round(length / band)))
    step = length / periods
    unit = ((0, 0), (0, 1), (.75, 1), (.75, .45), (.3, .45), (.3, 0), (1, 0))
    points: List[Point] = []
    for period in range(periods):
        for u, v in (unit if period == 0 else unit[1:]):
            d = (period + u) * step
            depth = v * band
            points.append((start[0] + along[0] * d + across[0] * depth,
                           start[1] + along[1] * d + across[1] * depth))
    return points


def border(look: Look, plan: Mapping[str, Any], cache: Dict[str, Any]) -> List[Dict[str, Any]]:
    width, height = look.width, look.height
    inset = float(look.spec.get("inset", DEFAULT_BORDER_INSET)) * look.base / 100.0
    band = 1.2 * look.u
    ink, paper = look.ink, look.paper
    weight = max(.8, look.u * .1)
    design = look.design
    ops: List[Dict[str, Any]] = []
    # The margin outside the neatline is paper, as a printed sheet's is.
    if inset > 0:
        # Strips that overlap at the corners: two that only met there would
        # each half-cover the meeting row and let the map show through.
        ops += [rect(0, 0, width, inset, paper), rect(0, height - inset, width, height, paper),
                rect(0, 0, inset, height, paper), rect(width - inset, 0, width, height, paper)]
    a0, b0, a1, b1 = inset, inset, width - inset, height - inset

    def band_paper(depth: float):
        return [rect(a0, b0, a1, b0 + depth, paper), rect(a0, b1 - depth, a1, b1, paper),
                rect(a0, b0, a0 + depth, b1, paper), rect(a1 - depth, b0, a1, b1, paper)]

    def frame(offset: float, stroke: float, colour: Colour = ink):
        return rect(a0 + offset, b0 + offset, a1 - offset, b1 - offset, None, colour, stroke)

    if design == "custom":
        from .furniture_designs import border_ops
        params = dict(look.spec.get("custom") or {})
        params.setdefault("ink", "#%02x%02x%02x" % ink[:3])
        params.setdefault("fill", "#%02x%02x%02x" % paper[:3])
        ops += border_ops(a0, b0, a1, b1, band, weight, params)
    elif design == "single":
        ops.append(frame(0, weight * 1.6))
    elif design == "double":
        ops.append(frame(0, weight * 2.6))
        ops.append(frame(band * .55, weight * .8))
    elif design == "atlas":
        ops += band_paper(band)
        scene = scene_scale(plan)
        if scene:
            # A scene has no degrees: the band counts its grid's cells, a
            # block for every few, and carries no figures.
            cells = float(((plan.get("appearance") or {}).get("scene") or {}).get("columns") or 40)
            degrees = {"west": 0.0, "east": cells, "south": 0.0, "north": cells * height / max(width, 1)}
            step = max(1.0, round(cells / 16))
            label = 0.0
        else:
            degrees = window_degrees(plan)
            step = _degree_step(degrees["east"] - degrees["west"], width, look.unit)
            label = max(8.0, min(look.u * .9, inset * .55)) if inset > 0 else 0.0
        span_x = degrees["east"] - degrees["west"]
        span_y = degrees["north"] - degrees["south"]

        def x_of(lon: float) -> float:
            return (lon - degrees["west"]) / span_x * width

        def y_of(lat: float) -> float:
            return (degrees["north"] - lat) / span_y * height

        lon = math.floor(degrees["west"] / step) * step
        index = int(round(lon / step))
        while lon < degrees["east"]:
            left, right = max(x_of(lon), a0 + band), min(x_of(lon + step), a1 - band)
            if right > left and index % 2 == 0:
                ops.append(rect(left, b0, right, b0 + band, ink))
                ops.append(rect(left, b1 - band, right, b1, ink))
            if label and degrees["west"] < lon and a0 + band < x_of(lon) < a1 - band:
                words = _degree_words(lon, "E", "W", look.language)
                ops.append(text(x_of(lon), b0 - inset * .45, words, label, "serif", ink, "mm"))
                ops.append(text(x_of(lon), b1 + inset * .45, words, label, "serif", ink, "mm"))
            lon += step
            index += 1
        lat = math.floor(degrees["south"] / step) * step
        index = int(round(lat / step))
        while lat < degrees["north"]:
            top, bottom = max(y_of(lat + step), b0 + band), min(y_of(lat), b1 - band)
            if bottom > top and index % 2 == 0:
                ops.append(rect(a0, top, a0 + band, bottom, ink))
                ops.append(rect(a1 - band, top, a1, bottom, ink))
            if label and degrees["south"] < lat and b0 + band < y_of(lat) < b1 - band:
                words = _degree_words(lat, "N", "S", look.language)
                ops.append(text(a0 - inset * .5, y_of(lat), words, label * .85, "serif", ink, "mm"))
                ops.append(text(a1 + inset * .5, y_of(lat), words, label * .85, "serif", ink, "mm"))
            lat += step
            index += 1
        ops.append(frame(0, weight * 1.4))
        ops.append(frame(band, weight * .9))
    elif design == "rope":
        ops += band_paper(band)
        ops.append(frame(0, weight))
        ops.append(frame(band, weight))
        strand = band * .55
        for (sx, sy), (ex, ey), (nx, ny) in (((a0, b0), (a1, b0), (0, 1)), ((a0, b1 - band), (a1, b1 - band), (0, 1)),
                                             ((a0, b0), (a0, b1), (1, 0)), ((a1 - band, b0), (a1 - band, b1), (1, 0))):
            length = math.hypot(ex - sx, ey - sy)
            dx, dy = (ex - sx) / length, (ey - sy) / length
            count = int(length / strand)
            for index in range(count):
                d = index * strand + strand * .2
                p0 = (sx + dx * d + nx * band * .12, sy + dy * d + ny * band * .12)
                p1 = (sx + dx * (d + strand * .9) + nx * band * .88,
                      sy + dy * (d + strand * .9) + ny * band * .88)
                ops.append(line([p0, p1], ink, band * .26))
    elif design == "greek_key":
        ops += band_paper(band * 1.3)
        ops.append(frame(0, weight * 1.4))
        ops.append(frame(band * 1.3, weight * 1.4))
        key = band * .9
        pad = band * .2
        edges = (((a0 + band * 1.3, b0 + pad), (1, 0), (0, 1), a1 - a0 - band * 2.6),
                 ((a0 + band * 1.3, b1 - pad), (1, 0), (0, -1), a1 - a0 - band * 2.6),
                 ((a0 + pad, b0 + band * 1.3), (0, 1), (1, 0), b1 - b0 - band * 2.6),
                 ((a1 - pad, b0 + band * 1.3), (0, 1), (-1, 0), b1 - b0 - band * 2.6))
        for start, along, across, length in edges:
            # One short line per period, so no stroke spans the whole edge.
            points = _meander(start, along, across, length, key)
            for index in range(0, len(points) - 1, 6):
                ops.append(line(points[index:index + 7], ink, weight * 1.2))
        for cx, cy in ((a0, b0), (a1 - band * 1.3, b0), (a0, b1 - band * 1.3), (a1 - band * 1.3, b1 - band * 1.3)):
            ops.append(rect(cx + pad, cy + pad, cx + band * 1.3 - pad, cy + band * 1.3 - pad, None, ink, weight))
            ops.append(rect(cx + band * .5, cy + band * .5, cx + band * .8, cy + band * .8, ink))
    else:  # corners
        ops.append(frame(0, weight * 2.2))
        ops.append(frame(band * .5, weight * .7))
        reach = band * 4.0
        g = band * .45
        for cx, cy, sx, sy in ((a0, b0, 1, 1), (a1, b0, -1, 1), (a0, b1, 1, -1), (a1, b1, -1, -1)):
            ix, iy = cx + sx * band * .5, cy + sy * band * .5

            def at(dx: float, dy: float) -> Point:
                return (ix + sx * dx, iy + sy * dy)

            # A bracket inside the corner, ending in small curls.
            ops.append(line([at(reach, g), at(g, g), at(g, reach)], ink, weight * 1.2))
            for end, toward in ((at(reach, g), (1, 0)), (at(g, reach), (0, 1))):
                ops.append(circle(end[0] + sx * toward[0] * band * .22, end[1] + sy * toward[1] * band * .22,
                                  band * .22, None, ink, weight * .8))
            # A fan of quarter arcs about the corner and a lozenge on its diagonal.
            across = 90.0 if sx > 0 else 270.0
            down = 180.0 if sy > 0 else (0.0 if sx > 0 else 360.0)
            for radius in (band * 2.1, band * 2.5):
                ops.append(line([(ix + math.sin(math.radians(a)) * radius, iy - math.cos(math.radians(a)) * radius)
                                 for a in np.linspace(across, down, 16)], ink, weight * .8))
            d = band * .32
            mx, my = at(band * 1.05, band * 1.05)
            ops.append(poly([(mx, my - d), (mx + d, my), (mx, my + d), (mx - d, my)], ink))
            ops.append(circle(*at(band * 2.25, band * 2.25), band * .14, ink))
    return ops


# ---------------------------------------------------------------------------
# Inset locator
# ---------------------------------------------------------------------------

LOCATOR_COLUMNS = 240


def land_rings(source: Any, cache: Dict[str, Any]) -> List[np.ndarray]:
    """The world's land as closed rings in degrees ``(lon, lat)``, coarse."""
    key = ("furniture", "land_rings")
    if key in cache:
        return cache[key]
    from .render_studio import contour_polylines
    from .sea_basins import land_heights
    land = np.asarray(land_heights(source)) > 0.0
    step = max(1, int(math.ceil(land.shape[1] / LOCATOR_COLUMNS)))
    rows, columns = (land.shape[0] // step) * step, (land.shape[1] // step) * step
    coarse = land[:rows, :columns].reshape(rows // step, step, columns // step, step).mean(axis=(1, 3))
    padded = np.pad(coarse, 1)
    out = []
    for ring in contour_polylines(padded, .5):
        ring = np.asarray(ring, dtype=np.float64)
        if len(ring) < 4:
            continue
        lon = (ring[:, 0] - 1 + .5) / coarse.shape[1] * 360.0 - 180.0
        lat = 90.0 - (ring[:, 1] - 1 + .5) / coarse.shape[0] * 180.0
        out.append(np.column_stack([np.clip(lon, -180, 180), np.clip(lat, -90, 90)]))
    cache[key] = out
    return out


def _orthographic(lon: np.ndarray, lat: np.ndarray, lon0: float, lat0: float
                  ) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    lam, phi = np.radians(lon - lon0), np.radians(lat)
    phi0 = math.radians(lat0)
    x = np.cos(phi) * np.sin(lam)
    y = math.cos(phi0) * np.sin(phi) - math.sin(phi0) * np.cos(phi) * np.cos(lam)
    seen = math.sin(phi0) * np.sin(phi) + math.cos(phi0) * np.cos(phi) * np.cos(lam)
    return x, y, seen >= 0


def _on_globe(points: np.ndarray, x: float, y: float, r: float, lon0: float, lat0: float
              ) -> List[Point]:
    """A ring on the globe's face; its far side pressed onto the rim."""
    gx, gy, seen = _orthographic(points[:, 0], points[:, 1], lon0, lat0)
    far = ~seen
    if far.any():
        reach = np.maximum(np.hypot(gx[far], gy[far]), 1e-9)
        gx[far] /= reach
        gy[far] /= reach
    return [(x + px * r, y - py * r) for px, py in zip(gx, gy)]


def _densify_box(degrees: Mapping[str, float], count: int = 24) -> np.ndarray:
    w, e, s, n = degrees["west"], degrees["east"], degrees["south"], degrees["north"]
    edge = np.linspace(0, 1, count)
    lons = np.concatenate([w + (e - w) * edge, np.full(count, e), e - (e - w) * edge, np.full(count, w)])
    lats = np.concatenate([np.full(count, n), n - (n - s) * edge, np.full(count, s), s + (n - s) * edge])
    return np.column_stack([lons, lats])


def inset(look: Look, plan: Mapping[str, Any], source: Any, cache: Dict[str, Any]
          ) -> List[Dict[str, Any]]:
    from .render_studio import water_inks
    u = look.u
    ink, paper = look.ink, look.paper
    weight = max(.8, u * .1)
    degrees = window_degrees(plan)
    lon0 = (degrees["west"] + degrees["east"]) / 2.0
    lat0 = (degrees["north"] + degrees["south"]) / 2.0
    sea = tuple(int(v * .35 + p * .65) for v, p in zip(water_inks(plan.get("map_style"), plan)["lake"], paper[:3])) + (255,)
    land_ink = tuple(int(i * .55 + p * .45) for i, p in zip(ink[:3], paper[:3])) + (255,)
    shapes = land_rings(source, cache)
    # A whole-world sheet has no smaller ground to point at.
    whole = (degrees["east"] - degrees["west"] >= 359.0 and degrees["north"] - degrees["south"] >= 179.0)
    ops: List[Dict[str, Any]] = []
    if look.design == "globe":
        r = 6.5 * u
        reach = r + 2 * weight
        look.settle(-reach, -reach, reach, reach)
        x, y = look.x, look.y
        ops.append(circle(x, y, r + 1.2 * weight, paper, ink, weight * 1.8))
        ops.append(circle(x, y, r, sea))
        faces = []
        for ring in shapes:
            _gx, _gy, seen = _orthographic(ring[:, 0], ring[:, 1], lon0, lat0)
            if seen.any():
                faces.append(_on_globe(ring, x, y, r, lon0, lat0))
        if faces:
            ops.append(rings(faces, land_ink))
        for lon in range(-180, 180, 30):
            points = np.column_stack([np.full(37, float(lon)), np.linspace(-90, 90, 37)])
            gx, gy, seen = _orthographic(points[:, 0], points[:, 1], lon0, lat0)
            visible = [(x + px * r, y - py * r) for px, py, ok in zip(gx, gy, seen) if ok]
            if len(visible) > 1:
                ops.append(line(visible, _alpha(ink, .35), weight * .5))
        for lat in range(-60, 90, 30):
            points = np.column_stack([np.linspace(-180, 180, 73), np.full(73, float(lat))])
            gx, gy, seen = _orthographic(points[:, 0], points[:, 1], lon0, lat0)
            run: List[Point] = []
            for px, py, ok in zip(gx, gy, seen):
                if ok:
                    run.append((x + px * r, y - py * r))
                elif run:
                    if len(run) > 1:
                        ops.append(line(run, _alpha(ink, .35), weight * .5))
                    run = []
            if len(run) > 1:
                ops.append(line(run, _alpha(ink, .35), weight * .5))
        if not whole:
            box = _on_globe(_densify_box(degrees), x, y, r, lon0, lat0)
            xs, ys = [p[0] for p in box], [p[1] for p in box]
            if max(xs) - min(xs) < u * .6 and max(ys) - min(ys) < u * .6:
                # A window too small to see on the globe is still marked.
                ops.append(circle(x, y, u * .45, None, LOCATOR_INK, weight * 1.6))
            else:
                ops.append(poly(box, _alpha(LOCATOR_INK, .18), LOCATOR_INK, weight * 1.6))
        ops.append(circle(x, y, r, None, ink, weight * 1.2))
    else:
        w, h = 16 * u, 8 * u
        look.settle(-w / 2 - .6 * u, -h / 2 - .6 * u, w / 2 + .6 * u, h / 2 + .6 * u)
        x0, y0 = look.x - w / 2, look.y - h / 2
        ops.append(rect(x0 - .5 * u, y0 - .5 * u, x0 + w + .5 * u, y0 + h + .5 * u, paper, ink, weight * 1.6))
        ops.append(rect(x0, y0, x0 + w, y0 + h, sea))

        def at(lon: float, lat: float) -> Point:
            return (x0 + (lon + 180.0) / 360.0 * w, y0 + (90.0 - lat) / 180.0 * h)

        if shapes:
            ops.append(rings([[at(lon, lat) for lon, lat in ring] for ring in shapes], land_ink))
        bx0, by0 = at(degrees["west"], degrees["north"])
        bx1, by1 = at(degrees["east"], degrees["south"])
        # A window too small to see on the thumbnail is still marked.
        if bx1 - bx0 < u * .6:
            bx0, bx1 = (bx0 + bx1) / 2 - u * .3, (bx0 + bx1) / 2 + u * .3
        if by1 - by0 < u * .6:
            by0, by1 = (by0 + by1) / 2 - u * .3, (by0 + by1) / 2 + u * .3
        if not whole:
            ops.append(rect(bx0, by0, bx1, by1, _alpha(LOCATOR_INK, .18), LOCATOR_INK, weight * 1.6))
        ops.append(rect(x0, y0, x0 + w, y0 + h, None, ink, weight * .8))
    return ops


# ---------------------------------------------------------------------------
# Entry points
# ---------------------------------------------------------------------------

def operations(plan: Mapping[str, Any], source: Any, layer: str,
               cache: Dict[str, Any]) -> List[Dict[str, Any]]:
    """One furniture layer's drawing, built once per sheet."""
    key = ("furniture", layer)
    if key in cache:
        return cache[key]
    look = Look(plan, layer)
    if source is None:
        # A local scene draws without the world's geography; its cartouche
        # still takes the world's name from the folder.
        from types import SimpleNamespace
        source = SimpleNamespace(summary=None, world_dir=plan.get("world_dir"))
    if layer == "compass":
        ops = compass(look, cache)
    elif layer == "scale_bar":
        ops = scale_bar(look, plan, source, cache)
    elif layer == "cartouche":
        ops = cartouche(look, source, cache)
    elif layer == "legend":
        ops = legend(look, plan, source, cache)
    elif layer == "border":
        ops = border(look, plan, cache)
    elif layer == "inset":
        ops = inset(look, plan, source, cache)
    else:
        raise ValueError(f"not a furniture layer: {layer}")
    cache[key] = ops
    # Where the piece settled, which is where a drag on the preview starts.
    cache[("furniture_anchor", layer)] = (look.x, look.y)
    return ops


def extents(plan: Mapping[str, Any], source: Any, layer_ids: Sequence[str]
            ) -> Dict[str, Dict[str, Any]]:
    """Each placed piece's box and settled anchor, in percent of the sheet.

    The box is what the piece covers; the anchor is the point its position
    names (the compass's centre, the scale bar's left end, the middle of the
    rest) after it was kept inside the frame. A drag on the preview moves
    the anchor by as much as the pointer moved, so a piece the frame held
    back starts from where it is seen, not from where it was asked to be.
    """
    width = float(plan["resolution"]["width"])
    height = float(plan["resolution"]["height"])
    cache: Dict[str, Any] = {}
    out: Dict[str, Dict[str, Any]] = {}
    for layer in layer_ids:
        if layer not in POSITIONS:
            continue
        ops = operations(plan, source, layer, cache)
        if not ops:
            continue
        boxes = [_bounds(op, cache) for op in ops if not op.get("web")]
        left = min(box[0] for box in boxes)
        top = min(box[1] for box in boxes)
        right = max(box[2] for box in boxes)
        bottom = max(box[3] for box in boxes)
        x, y = cache[("furniture_anchor", layer)]
        out[layer] = {
            "box": [round(left / width * 100, 2), round(top / height * 100, 2),
                    round(right / width * 100, 2), round(bottom / height * 100, 2)],
            "anchor": [round(x / width * 100, 2), round(y / height * 100, 2)],
        }
    return out


def render(window: Any, cache: Dict[str, Any], layer: str) -> np.ndarray:
    """One tile of one furniture layer."""
    ops = operations(window.plan, window.source, layer, cache)
    return raster(ops, window.origin, window.size, cache)


def svg_document(plan: Mapping[str, Any], source: Any, layer_ids: Sequence[str],
                 cache: Dict[str, Any]) -> Optional[str]:
    """The sheet's furniture as editable vectors, one group per layer, or None."""
    from . import author_fonts
    from .cartography import style
    chosen = [layer for layer in layer_ids if layer in DESIGNS]
    if not chosen:
        return None
    width, height = plan["resolution"]["width"], plan["resolution"]["height"]
    used_author_fonts: Dict[str, List[str]] = {}
    groups: List[str] = []
    for layer in chosen:
        opacity = float(style(plan, layer).get("opacity", 1))
        attrs = {"id": layer.replace("_", "-"), "data-layer": layer,
                 "data-design": Look(plan, layer).design}
        if opacity < 1:
            attrs["opacity"] = f"{opacity:.3f}"
        ops = operations(plan, source, layer, cache)
        for op in ops:
            if op.get("kind") == "text" and author_fonts.is_author_font(op.get("face")):
                used_author_fonts.setdefault(op["face"], []).append(str(op.get("text") or ""))
        groups.append(f"<g {_svg_attrs(attrs)}>")
        groups.extend(svg_elements(ops, cache))
        groups.append("</g>")
    out = ['<svg xmlns="http://www.w3.org/2000/svg" '
           f'width="{width}" height="{height}" viewBox="0 0 {width} {height}">',
           "<title>Map furniture</title>",
           "<desc>The compass, scale bar, cartouche, legend, border and inset of this sheet, "
           "in its pixel space. Imported fonts are embedded as subsets; built-in fonts are named, "
           "and the PNG layers keep the exact lettering.</desc>"]
    if used_author_fonts:
        css = author_fonts.svg_font_face_css({k: "".join(v) for k, v in used_author_fonts.items()})
        if css:
            out.append(f'<defs><style type="text/css">{escape(css)}</style></defs>')
    out.extend(groups)
    out.append("</svg>")
    return "\n".join(out)


def catalog() -> Dict[str, Any]:
    """What the UI offers for each piece of furniture."""
    return {"designs": {layer: [{"id": design, "label": DESIGN_LABELS[design]} for design in designs]
                        for layer, designs in DESIGNS.items()},
            "positions": {layer: {"x": x, "y": y} for layer, (x, y) in POSITIONS.items()},
            "cartouche_text": dict(CARTOUCHE_TEXT),
            "legend_rows": [{"id": key, "layer": layer, "label": label}
                            for key, (layer, label) in LEGEND_ROWS.items()],
            "border_inset": {"min": BORDER_INSET[0], "max": BORDER_INSET[1],
                             "default": DEFAULT_BORDER_INSET}}


# ---------------------------------------------------------------------------
# The sheet as a PDF
# ---------------------------------------------------------------------------

#: The print resolution a sheet's pixels are laid out at in its PDF.
PDF_DPI = 300.0
SHEET_PDF_FILENAME = "sheet.pdf"
#: Embeddable faces that ship with Matplotlib, as the vector map export uses.
PDF_FACES = {"serif": ("DejaVu Serif", "normal", "normal"),
             "italic": ("DejaVu Serif", "italic", "normal"),
             "display": ("DejaVu Serif", "normal", "bold")}


def _filtered(colour: Colour, name: str) -> Tuple[float, float, float, float]:
    """An ink through the sheet's global filter, as matplotlib wants it."""
    rgb = np.asarray(colour[:3], dtype=np.float64)
    if name != "none":
        grey = float(np.dot(rgb, [.2126, .7152, .0722]))
        rgb = np.full(3, grey) if name == "grayscale" else np.clip(grey * np.array([1.08, .94, .74]), 0, 255)
    return (*(rgb / 255.0), colour[3] / 255.0)


def draw_operations(axes, ops: Sequence[Mapping[str, Any]], scale: float, *, opacity: float = 1.0,
                    filter_name: str = "none", z: int = 1) -> int:
    """Furniture operations drawn as matplotlib vectors on ``axes``, whose data
    space is the sheet's pixels; ``scale`` turns a pixel into points (72 over
    the figure's dpi). Text stays text. Returns the next free z-order, so a
    caller can stack layers. The sheet PDF and the book map
    (world/book_map.py) both draw their furniture through here."""
    from matplotlib import font_manager, patheffects
    from matplotlib.collections import LineCollection
    from matplotlib.patches import Circle, PathPatch, Rectangle
    from matplotlib.path import Path as MplPath
    from . import author_fonts

    for op in ops:
        z += 1
        kind = op["kind"]
        if kind == "text":
            if author_fonts.is_author_font(op["face"]):
                info = author_fonts.require_pdf_embeddable(op["face"])
                if info and info.get("path"):
                    setting = dict(fontsize=op["size"] * scale * .92,
                                   fontproperties=font_manager.FontProperties(fname=info["path"]),
                                   ha={"l": "left", "r": "right"}.get(op["anchor"][0], "center"),
                                   va={"a": "top", "t": "top", "s": "baseline", "b": "bottom",
                                       "d": "bottom"}.get(op["anchor"][1], "center"))
                else:
                    family, style, weight = PDF_FACES["serif"]
                    setting = dict(fontsize=op["size"] * scale * .92, family=family, style=style,
                                   weight=weight,
                                   ha={"l": "left", "r": "right"}.get(op["anchor"][0], "center"),
                                   va={"a": "top", "t": "top", "s": "baseline", "b": "bottom",
                                       "d": "bottom"}.get(op["anchor"][1], "center"))
            else:
                family, style, weight = PDF_FACES.get(op["face"], PDF_FACES["serif"])
                setting = dict(fontsize=op["size"] * scale * .92, family=family, style=style,
                               weight=weight,
                               ha={"l": "left", "r": "right"}.get(op["anchor"][0], "center"),
                               va={"a": "top", "t": "top", "s": "baseline", "b": "bottom",
                                   "d": "bottom"}.get(op["anchor"][1], "center"))
            words = str(op["text"]).replace("$", r"\$")
            if op["halo"] and op["halo_width"] > 0:
                # The halo is a stroked outline underneath; the ink
                # above it stays text, so it can be selected and found.
                halo = _filtered(op["halo"], filter_name)
                axes.text(*op["xy"], words, color=halo[:3], alpha=halo[3] * opacity,
                          path_effects=[patheffects.Stroke(linewidth=op["halo_width"] * 2 * scale,
                                                           foreground=halo[:3])],
                          zorder=z, **setting)
                z += 1
            ink = _filtered(op["fill"], filter_name)
            axes.text(*op["xy"], words, color=ink[:3], alpha=ink[3] * opacity, zorder=z,
                      **setting)
            continue
        fill = _filtered(op["fill"], filter_name) if op.get("fill") else None
        stroke = _filtered(op["stroke"], filter_name) if op.get("stroke") and op["width"] > 0 else None
        if kind == "line":
            axes.add_collection(LineCollection(
                [np.asarray(op["points"])], colors=[stroke[:3]], alpha=stroke[3] * opacity,
                linewidths=op["width"] * scale, capstyle="round", joinstyle="round", zorder=z))
            continue
        for colour, part in ((fill, "fill"), (stroke, "stroke")):
            if colour is None:
                continue
            style = dict(facecolor=colour[:3] if part == "fill" else "none",
                         edgecolor=colour[:3] if part == "stroke" else "none",
                         linewidth=op["width"] * scale if part == "stroke" else 0,
                         alpha=colour[3] * opacity, joinstyle="round", zorder=z)
            if kind == "circle":
                axes.add_patch(Circle(op["c"], op["r"], **style))
            elif kind == "box":
                x0, y0, x1, y1 = op["box"]
                axes.add_patch(Rectangle((x0, y0), x1 - x0, y1 - y0, **style))
            else:
                vertices, codes = [], []
                for ring in op["rings"]:
                    vertices += [list(point) for point in ring] + [list(ring[0])]
                    codes += [MplPath.MOVETO] + [MplPath.LINETO] * (len(ring) - 1) + [MplPath.CLOSEPOLY]
                axes.add_patch(PathPatch(MplPath(vertices, codes), **style))
    return z


def sheet_pdf(plan: Mapping[str, Any], source: Any, manifest: Mapping[str, Any], bundle_dir: str,
              cache: Dict[str, Any], path: str) -> Optional[str]:
    """The finished sheet as a print PDF: the map as one image and the
    furniture over it as vectors with selectable text.

    Written only for single-image sheets that carry furniture. The map
    layers are flattened in their own order without the furniture, which is
    then drawn above everything, so a vignette never dims the cartouche.
    """
    import logging

    import matplotlib
    from matplotlib.backends.backend_pdf import FigureCanvasPdf
    from matplotlib.figure import Figure

    from . import author_fonts
    from .render_studio import flatten

    chosen = [layer for layer in manifest["composite_order"] if layer in DESIGNS]
    if manifest.get("tiled") or not chosen:
        return None
    appearance = manifest.get("appearance") or {}
    for layer_spec in (appearance.get("layer_styles") or {}).values():
        if isinstance(layer_spec, Mapping) and layer_spec.get("font"):
            author_fonts.require_pdf_embeddable(layer_spec["font"])
    for caption in appearance.get("page_labels") or ():
        if isinstance(caption, Mapping) and caption.get("font"):
            author_fonts.require_pdf_embeddable(caption["font"])
    for edit in (appearance.get("label_edits") or {}).get("items") or ():
        if isinstance(edit, Mapping) and edit.get("font"):
            author_fonts.require_pdf_embeddable(edit["font"])
    ground = dict(manifest, layers=[layer for layer in manifest["layers"] if layer["id"] not in DESIGNS])
    if not ground["layers"]:
        return None
    image = flatten(ground, bundle_dir)
    width, height = image.size
    scale = 72.0 / PDF_DPI
    name = (manifest.get("appearance") or {}).get("filter", "none")
    logging.getLogger("matplotlib.font_manager").setLevel(logging.ERROR)
    with matplotlib.rc_context({"pdf.fonttype": 42, "pdf.compression": 6}):
        figure = Figure(figsize=(width / PDF_DPI, height / PDF_DPI), dpi=PDF_DPI)
        FigureCanvasPdf(figure)
        axes = figure.add_axes((0, 0, 1, 1))
        axes.axis("off")
        axes.imshow(np.asarray(image), extent=(0, width, height, 0), interpolation="none", zorder=0)
        z = 1
        for layer in chosen:
            opacity = float((manifest["appearance"].get("layer_styles", {}).get(layer) or {}).get("opacity", 1))
            z = draw_operations(axes, operations(plan, source, layer, cache), scale,
                                opacity=opacity, filter_name=name, z=z)
        axes.set_xlim(0, width)
        axes.set_ylim(height, 0)
        figure.savefig(path, format="pdf", dpi=PDF_DPI, metadata={
            "Title": "CartoVox map sheet", "Creator": "CartoVox"})
    return path
