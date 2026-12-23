"""What a very large map draws over its raster tiles, and how each format
draws it (docs/region-worlds.md, phase R6; world/large_maps.py builds it).

A :class:`Scene` holds the map's vectors in the export's own pixels (x
across, y down), in the order they are drawn: graticule, rivers, coast,
borders, symbols, names, then the map furniture. Every item is one of:

* :class:`Line` -- a polyline stroked with round ends (rivers, coasts,
  borders, graticule);
* :class:`Shape` -- a filled and/or stroked path (place marks, the north
  arrow, the cartouche);
* :class:`Lettering` -- glyphs set one by one, each centred on its point at
  its own angle: a name as the label engine placed it
  (world/continent_labels.py), or a line of the cartouche;
* :class:`Use` -- one map symbol of world/map_symbols.py, at a level of
  detail, placed, sized, turned and mirrored.

Three drawers read the same scene, so the three formats show one map:

* :func:`draw_band` paints a band of the PNG, anti-aliased, with
  matplotlib's Agg rasteriser (glyphs as their font outlines);
* :func:`pdf_content` writes PDF operators (glyphs as outlines, symbols as
  form XObjects defined once);
* :func:`svg_content` writes SVG (names as text, symbols as ``<use>`` of
  one definition each).

Names are lettered in the faces the continent viewer uses
(web/continent-labels.js): Cinzel for spaced capitals, Newsreader italic for
water and life, Archivo for the rest; a character a face lacks falls back to
DejaVu Sans. Each glyph is centred on the slot the label engine estimated
for it and narrowed if its face draws it wider, so a name never leaves the
boxes the engine kept clear.
"""

from __future__ import annotations

import functools
import math
import os
import re
import unicodedata
from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple
from xml.sax.saxutils import escape, quoteattr

import numpy as np

from .large_map_writers import _num, pdf_path_ops, svg_path_data

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FONT_DIR = os.path.join(ROOT, "web", "vendor", "fonts")
#: The viewer's faces (web/continent-labels.js SERIF_CAPS, SERIF_ITALIC and
#: the theme's sans), and the families the SVG names for them.
FACES = {
    "caps": ("Cinzel-Variable.ttf", "Cinzel, Georgia, serif"),
    "serif": ("Newsreader-Variable.ttf", "Newsreader, Georgia, serif"),
    "italic": ("Newsreader-Italic-Variable.ttf", "Newsreader, Georgia, serif"),
    "sans": ("Archivo-Variable.ttf", "Archivo, Helvetica, Arial, sans-serif"),
}
#: A glyph's centre stands this far above its baseline, in ems (the middle
#: of a capital, as the viewer's ``textBaseline = 'middle'`` reads).
MIDDLE_EM = 0.34
#: A bold name is the face filled and outlined in its ink this wide (ems).
BOLD_EM = 0.045
#: Rows of a band mixed with its drawing at a time.
MIX_ROWS = 32

Colour = Tuple[float, float, float, float]


def rgba(text: str, alpha: Optional[float] = None) -> Colour:
    """``#rrggbb``, ``rgb(r, g, b)`` or ``rgba(r, g, b, a)`` as 0..1 floats."""
    text = text.strip()
    if text.startswith("#"):
        value = text.lstrip("#")
        parts = [int(value[i:i + 2], 16) / 255.0 for i in (0, 2, 4)]
        a = 1.0
    else:
        numbers = [float(v) for v in re.findall(r"[-\d.]+", text)]
        parts = [v / 255.0 for v in numbers[:3]]
        a = numbers[3] if len(numbers) > 3 else 1.0
    return (parts[0], parts[1], parts[2], float(a if alpha is None else alpha))


# ---------------------------------------------------------------------------
# Faces and glyph outlines
# ---------------------------------------------------------------------------

def _face_path(face: str) -> str:
    if face.startswith("file:"):
        return face[5:]
    if face in FACES:
        return os.path.join(FONT_DIR, FACES[face][0])
    import matplotlib
    return os.path.join(matplotlib.get_data_path(), "fonts", "ttf", "DejaVuSans.ttf")


@functools.lru_cache(maxsize=None)
def _charmap(face: str) -> frozenset:
    from matplotlib.ft2font import FT2Font
    return frozenset(FT2Font(_face_path(face)).get_charmap())


def face_for(face: str, ch: str) -> str:
    """The face that draws ``ch``: the one asked for, else the fallback, else
    the first bundled or system face that has it (world/glyph_fallback.py)."""
    if ch.isspace() or ord(ch) in _charmap(face):
        return face
    if ord(ch) in _charmap("fallback"):
        return "fallback"
    from .glyph_fallback import SCRIPT_FACES, host_script_faces, path_covers
    for path in (*(os.path.join(FONT_DIR, name) for name in SCRIPT_FACES), *host_script_faces()):
        if os.path.isfile(path) and path_covers(path, ch):
            return "file:" + path
    return "fallback"


@functools.lru_cache(maxsize=4096)
def glyph(face: str, ch: str) -> Tuple[np.ndarray, Optional[np.ndarray], float]:
    """``ch``'s outline in ems (x right, y down, origin on the baseline at
    the glyph's left), its path codes, and its advance in ems. ``ch`` is one
    character, or a piece whose letters are shaped together (:func:`shaped`)."""
    from matplotlib.font_manager import FontProperties
    from matplotlib.ft2font import FT2Font, LoadFlags
    from matplotlib.textpath import TextPath
    lead = next((c for c in ch if not c.isspace()), ch[:1])
    path = _face_path(face_for(face, lead))
    font = FT2Font(path)
    font.set_size(100, 72)

    def reach(c: str) -> float:
        # Glyph 0 is the face's own box for a letter it lacks.
        index = font.get_char_index(ord(c))
        return font.load_glyph(index, flags=LoadFlags.NO_HINTING).linearHoriAdvance / 65536 / 100.0
    if ch.isspace():
        return np.zeros((0, 2)), None, reach(lead)
    outline = TextPath((0, 0), ch, size=1.0, prop=FontProperties(fname=path))
    vertices = np.array(outline.vertices, dtype=float).reshape(-1, 2)
    vertices[:, 1] = -vertices[:, 1]
    advance = reach(ch) if len(ch) == 1 else float(vertices[:, 0].max()) if len(vertices) else 0.0
    return vertices, np.array(outline.codes, dtype=np.uint8), advance


#: Right-to-left letters, and the scripts whose letters join, stack or
#: reorder: set one by one they are other words, or none.
_RIGHT_TO_LEFT = re.compile("[\u0590-\u08ff\ufb1d-\ufdff\ufe70-\ufeff]")
_JOINED = re.compile("[\u0590-\u08ff\u0900-\u109f\u1780-\u18af\ufb1d-\ufdff\ufe70-\ufeff]")


def shaped(glyphs: Sequence[Tuple[str, float, float, float, Optional[float]]]) -> List[tuple]:
    """A line's glyphs with the letters that must be shaped together as one
    piece in their middle: a whole Arabic or Hebrew line, a Thai or Hindi
    word, an accent with its letter. Any other line comes back as it is."""
    text = "".join(g[0] for g in glyphs)
    if not _JOINED.search(text) and not any(unicodedata.combining(c) for c in text):
        return list(glyphs)
    groups: List[List[tuple]] = []
    whole = bool(_RIGHT_TO_LEFT.search(text))
    for item in glyphs:
        ch, last = item[0], groups[-1][-1][0] if groups else ""
        if groups and (whole or (ch.strip() and unicodedata.combining(ch))
                       or (_JOINED.match(ch) and _JOINED.match(last))):
            groups[-1].append(item)
        else:
            groups.append([item])
    out = []
    for group in groups:
        if len(group) == 1:
            out.append(group[0])
            continue
        first, last, middle = group[0], group[-1], group[len(group) // 2]
        slots = [g[4] for g in group]
        straight = all(abs(g[3]) < 1e-6 for g in group)
        x, y = (((first[1] - (first[4] or 0.0) / 2 + last[1] + (last[4] or 0.0) / 2) / 2, first[2])
                if straight else (middle[1], middle[2]))
        out.append(("".join(g[0] for g in group), x, y, middle[3],
                    None if None in slots else float(sum(slots))))
    return out


def text_pieces(text: str) -> List[str]:
    """``text`` as :func:`shaped` would piece it, each piece set on its own."""
    return [g[0] for g in shaped([(ch, 0.0, 0.0, 0.0, None) for ch in text])]


def text_width(face: str, text: str, size: float, tracking_em: float = 0.0) -> float:
    """A line's width in px when set in its face (not the engine's estimate)."""
    pieces = text_pieces(text)
    total = sum(glyph(face, ch)[2] for ch in pieces) * size
    return total + max(len(pieces) - 1, 0) * tracking_em * size


# ---------------------------------------------------------------------------
# The scene
# ---------------------------------------------------------------------------

@dataclass
class Line:
    points: np.ndarray
    colour: Colour
    width: float
    dash: Optional[Tuple[float, float]] = None

    def bbox(self):
        pad = self.width
        return (float(self.points[:, 0].min()) - pad, float(self.points[:, 1].min()) - pad,
                float(self.points[:, 0].max()) + pad, float(self.points[:, 1].max()) + pad)


@dataclass
class Shape:
    vertices: np.ndarray
    codes: Optional[np.ndarray]
    fill: Optional[Colour] = None
    stroke: Optional[Colour] = None
    width: float = 0.0

    def bbox(self):
        pad = self.width
        return (float(self.vertices[:, 0].min()) - pad, float(self.vertices[:, 1].min()) - pad,
                float(self.vertices[:, 0].max()) + pad, float(self.vertices[:, 1].max()) + pad)


@dataclass
class Lettering:
    """Glyphs ``(ch, x, y, angle, slot)``: centre in px, angle in degrees
    (screen up positive, as the label engine gives it), and the slot's
    width the glyph must fit (None: its own advance)."""

    glyphs: List[Tuple[str, float, float, float, Optional[float]]]
    face: str
    size: float
    ink: Colour
    halo: Optional[Colour] = None
    halo_width: float = 0.0
    bold: bool = False

    def bbox(self):
        xs = [g[1] for g in self.glyphs]
        ys = [g[2] for g in self.glyphs]
        pad = self.size + self.halo_width
        return (min(xs) - pad, min(ys) - pad, max(xs) + pad, max(ys) + pad)


@dataclass
class Use:
    key: str
    x: float
    y: float
    size: float
    turn: float = 0.0
    mirror: bool = False

    def bbox(self):
        # A symbol's drawing stays within its unit box, turned or not.
        half = self.size * 0.75
        return (self.x - half, self.y - half, self.x + half, self.y + half)


@dataclass
class Scene:
    width: int
    height: int
    #: (layer name, items) in drawing order.
    layers: List[Tuple[str, List[Any]]] = field(default_factory=list)
    #: Symbol drawings by key ``<id>@<lod>``: layers of (d, paint, stroke
    #: width or None, opacity).
    symbols: Dict[str, List[Tuple[str, str, Optional[float], float]]] = field(default_factory=dict)
    _boxes: Dict[str, np.ndarray] = field(default_factory=dict)

    def add(self, name: str, items: Iterable[Any]) -> None:
        self.layers.append((name, list(items)))

    def layer(self, name: str) -> List[Any]:
        for key, items in self.layers:
            if key == name:
                return items
        return []

    def boxes(self, name: str, items: Sequence[Any]) -> np.ndarray:
        if name not in self._boxes:
            self._boxes[name] = (np.array([item.bbox() for item in items], dtype=float)
                                 if items else np.zeros((0, 4)))
        return self._boxes[name]

    def count(self) -> Dict[str, int]:
        return {name: len(items) for name, items in self.layers}


# ---------------------------------------------------------------------------
# Symbol drawings
# ---------------------------------------------------------------------------

def _arc_to_cubics(x0, y0, rx, ry, large, sweep, x1, y1) -> List[Tuple[float, ...]]:
    """An unrotated SVG elliptical arc from (x0, y0) to (x1, y1) as cubic
    Bezier pieces (each at most a quarter turn)."""
    if rx == 0 or ry == 0:
        return [(x0, y0, x1, y1, x1, y1)]
    dx, dy = (x0 - x1) / 2.0, (y0 - y1) / 2.0
    scale = (dx * dx) / (rx * rx) + (dy * dy) / (ry * ry)
    if scale > 1:
        rx, ry = rx * math.sqrt(scale), ry * math.sqrt(scale)
    num = rx * rx * ry * ry - rx * rx * dy * dy - ry * ry * dx * dx
    den = rx * rx * dy * dy + ry * ry * dx * dx
    k = math.sqrt(max(num / den, 0.0)) if den else 0.0
    if large == sweep:
        k = -k
    cx = k * rx * dy / ry + (x0 + x1) / 2.0
    cy = -k * ry * dx / rx + (y0 + y1) / 2.0
    t0 = math.atan2((y0 - cy) / ry, (x0 - cx) / rx)
    t1 = math.atan2((y1 - cy) / ry, (x1 - cx) / rx)
    turn = t1 - t0
    if sweep and turn < 0:
        turn += 2 * math.pi
    elif not sweep and turn > 0:
        turn -= 2 * math.pi
    pieces = max(1, int(math.ceil(abs(turn) / (math.pi / 2) - 1e-9)))
    step = turn / pieces
    alpha = 4.0 / 3.0 * math.tan(step / 4.0)
    out = []
    t = t0
    for _ in range(pieces):
        c0, s0 = math.cos(t), math.sin(t)
        c1, s1 = math.cos(t + step), math.sin(t + step)
        out.append((cx + rx * (c0 - alpha * s0), cy + ry * (s0 + alpha * c0),
                    cx + rx * (c1 + alpha * s1), cy + ry * (s1 - alpha * c1),
                    cx + rx * c1, cy + ry * s1))
        t += step
    return out


@functools.lru_cache(maxsize=None)
def parse_symbol_path(d: str) -> Tuple[np.ndarray, np.ndarray]:
    """A map symbol's path data (``M``, ``L``, ``Z`` and relative ``a``, all
    world/map_symbols.py writes) as matplotlib vertices and codes."""
    tokens = re.findall(r"[MLZaz]|-?\d*\.?\d+(?:e-?\d+)?", d)
    vertices: List[Tuple[float, float]] = []
    codes: List[int] = []
    i = 0
    x = y = 0.0
    start = (0.0, 0.0)
    command = ""
    while i < len(tokens):
        token = tokens[i]
        if token in "MLZaz":
            command = token
            i += 1
            if command in "Zz":
                vertices.append(start)
                codes.append(79)
            continue
        if command == "M":
            x, y = float(tokens[i]), float(tokens[i + 1])
            start = (x, y)
            vertices.append((x, y))
            codes.append(1)
            i += 2
            command = "L"
        elif command == "L":
            x, y = float(tokens[i]), float(tokens[i + 1])
            vertices.append((x, y))
            codes.append(2)
            i += 2
        elif command == "a":
            rx, ry = float(tokens[i]), float(tokens[i + 1])
            large, sweep = int(float(tokens[i + 3])), int(float(tokens[i + 4]))
            x1, y1 = x + float(tokens[i + 5]), y + float(tokens[i + 6])
            for piece in _arc_to_cubics(x, y, rx, ry, large, sweep, x1, y1):
                vertices.extend([(piece[0], piece[1]), (piece[2], piece[3]), (piece[4], piece[5])])
                codes.extend([4, 4, 4])
            x, y = x1, y1
            i += 7
        else:
            i += 1
    return np.array(vertices, dtype=float).reshape(-1, 2), np.array(codes, dtype=np.uint8)


def symbol_drawing(drawing: Dict[str, Any], lod: int, paint: Dict[str, str]
                   ) -> List[Tuple[str, str, Optional[float], float]]:
    """One symbol at a level of detail: its layers' path data, paint,
    stroke width (None for a fill) and opacity, as the browser draws them
    (web/map-symbols.js ``define``)."""
    out = []
    for part in drawing["layers"]:
        if part["lod"] > lod:
            continue
        width = float(part["width"]) if part.get("stroke") else None
        out.append((part["d"], paint.get(part["role"], "#555555"), width,
                    float(part.get("opacity", 1.0))))
    return out


# ---------------------------------------------------------------------------
# Drawing a band of the PNG
# ---------------------------------------------------------------------------

def _glyph_transforms(item: Lettering):
    """Each glyph's outline and its transform to export pixels."""
    from matplotlib.transforms import Affine2D
    for ch, x, y, angle, slot in item.glyphs:
        if not ch.strip():
            continue
        vertices, codes, advance = glyph(item.face, ch)
        if not len(vertices):
            continue
        centre, squeeze = advance / 2.0, 1.0
        if slot:
            # In a slot the engine estimated: the ink itself centred in it,
            # narrowed where it is wider (a W, or a j's hook past its advance).
            left, right = float(vertices[:, 0].min()), float(vertices[:, 0].max())
            centre = (left + right) / 2.0
            ink = (right - left) * item.size
            squeeze = min(1.0, slot / ink) if ink > 0 else 1.0
        transform = (Affine2D().translate(-centre, MIDDLE_EM)
                     .scale(item.size * squeeze, item.size)
                     .rotate_deg(-angle).translate(x, y))
        yield vertices, codes, transform


def _band_transform(y0: float, rows: int):
    from matplotlib.transforms import Affine2D
    return Affine2D().translate(0.0, -y0).scale(1.0, -1.0).translate(0.0, rows)


def draw_band(scene: Scene, band: np.ndarray, y0: int) -> None:
    """Draw every item touching rows ``y0 .. y0 + len(band)`` over ``band``
    (uint8 RGB, the image's full width), anti-aliased, in place."""
    from matplotlib.backends.backend_agg import RendererAgg
    from matplotlib.path import Path
    rows, width = band.shape[:2]
    renderer = RendererAgg(width, rows, 72)
    renderer.clear()
    flip = _band_transform(y0, rows)
    paths: Dict[str, Any] = {}
    for name, items in scene.layers:
        if not items:
            continue
        boxes = scene.boxes(name, items)
        near = np.flatnonzero((boxes[:, 3] >= y0) & (boxes[:, 1] <= y0 + rows)
                              & (boxes[:, 2] >= 0) & (boxes[:, 0] <= width))
        for index in near:
            _draw_item(renderer, items[int(index)], flip, scene, paths, Path)
    drawn = np.asarray(renderer.buffer_rgba())
    # Laid over the band a few rows at a time, so the mixing's working
    # arrays stay small beside the band.
    for start in range(0, rows, MIX_ROWS):
        part = slice(start, start + MIX_ROWS)
        alpha = drawn[part, :, 3:4].astype(np.float32)
        if not alpha.any():
            continue
        alpha /= 255.0
        mixed = band[part].astype(np.float32)
        mixed -= drawn[part, :, :3]
        mixed *= 1.0 - alpha
        mixed += drawn[part, :, :3]
        mixed += 0.5
        np.clip(mixed, 0, 255, out=mixed)
        band[part] = mixed


def _gc(renderer, colour: Optional[Colour], width: float, *, dash=None, snap=None):
    gc = renderer.new_gc()
    gc.set_antialiased(True)
    gc.set_snap(snap)
    gc.set_linewidth(width)
    gc.set_joinstyle("round")
    gc.set_capstyle("round")
    if colour is not None:
        gc.set_foreground(colour[:3])
        gc.set_alpha(colour[3])
    if dash:
        gc.set_dashes(0, list(dash))
    return gc


def _draw_item(renderer, item, flip, scene, paths, Path) -> None:
    from matplotlib.transforms import Affine2D
    if isinstance(item, Line):
        gc = _gc(renderer, item.colour, item.width, dash=item.dash)
        renderer.draw_path(gc, Path(item.points), flip, None)
    elif isinstance(item, Shape):
        path = Path(item.vertices, item.codes)
        if item.fill is not None:
            gc = _gc(renderer, item.fill, 0.0)
            renderer.draw_path(gc, path, flip, item.fill[:3])
        if item.stroke is not None and item.width > 0:
            gc = _gc(renderer, item.stroke, item.width)
            renderer.draw_path(gc, path, flip, None)
    elif isinstance(item, Lettering):
        shapes = [(Path(v, c), t + flip) for v, c, t in _glyph_transforms(item)]
        # Glyphs are never snapped to the pixel grid. Agg snaps a path made
        # only of upright and level edges, and the stems of an l, an i or a 1
        # are just that: at a small size both edges of a stem narrower than
        # a pixel snapped to one column and the letter vanished.
        if item.halo is not None and item.halo_width > 0:
            gc = _gc(renderer, item.halo, item.halo_width, snap=False)
            for path, transform in shapes:
                renderer.draw_path(gc, path, transform, None)
        fill = _gc(renderer, item.ink, 0.0, snap=False)
        bold = _gc(renderer, item.ink, item.size * BOLD_EM, snap=False) if item.bold else None
        for path, transform in shapes:
            renderer.draw_path(fill, path, transform, item.ink[:3])
            if bold is not None:
                renderer.draw_path(bold, path, transform, None)
    elif isinstance(item, Use):
        layers = scene.symbols.get(item.key) or []
        transform = (Affine2D().scale(item.size * (-1 if item.mirror else 1), item.size)
                     .rotate_deg(item.turn).translate(item.x, item.y)) + flip
        for d, paint, stroke, opacity in layers:
            key = d
            if key not in paths:
                paths[key] = Path(*parse_symbol_path(d))
            colour = rgba(paint, opacity)
            if stroke is None:
                gc = _gc(renderer, colour, 0.0)
                renderer.draw_path(gc, paths[key], transform, colour[:3])
            else:
                gc = _gc(renderer, colour, stroke * item.size)
                renderer.draw_path(gc, paths[key], transform, None)


# ---------------------------------------------------------------------------
# PDF
# ---------------------------------------------------------------------------

def _pdf_colour(colour: Colour, stroke: bool) -> str:
    r, g, b = colour[:3]
    return f"{_num(r)} {_num(g)} {_num(b)} {'RG' if stroke else 'rg'}"


def _pdf_alpha(pdf, colour: Colour) -> str:
    return f"/{pdf.alpha(colour[3])} gs " if colour[3] < 0.999 else ""


def _matrix(transform) -> str:
    m = transform.get_matrix()
    return " ".join(_num(v, 4) for v in (m[0, 0], m[1, 0], m[0, 1], m[1, 1], m[0, 2], m[1, 2]))


def pdf_symbol_form(pdf, key: str, layers) -> str:
    body = []
    for d, paint, stroke, opacity in layers:
        vertices, codes = parse_symbol_path(d)
        colour = rgba(paint, opacity)
        alpha = _pdf_alpha(pdf, colour)
        if stroke is None:
            body.append(f"q {alpha}{_pdf_colour(colour, False)}\n{pdf_path_ops(vertices, codes, 4)}\nf Q")
        else:
            body.append(f"q {alpha}{_pdf_colour(colour, True)} {_num(stroke, 4)} w 1 J 1 j\n"
                        f"{pdf_path_ops(vertices, codes, 4)}\nS Q")
    return pdf.form(key, "\n".join(body))


def pdf_content(scene: Scene, pdf) -> None:
    """Every item, in order, as PDF operators on ``pdf`` (large_map_writers.TiledPDF)."""
    from matplotlib.transforms import Affine2D
    for _name, items in scene.layers:
        for item in items:
            if isinstance(item, Line):
                dash = f"[{_num(item.dash[0])} {_num(item.dash[1])}] 0 d " if item.dash else ""
                pdf.draw(f"q {_pdf_alpha(pdf, item.colour)}{_pdf_colour(item.colour, True)} "
                         f"{_num(item.width)} w 1 J 1 j {dash}\n"
                         f"{pdf_path_ops(item.points, None)}\nS Q\n")
            elif isinstance(item, Shape):
                ops = pdf_path_ops(item.vertices, item.codes)
                if item.fill is not None:
                    pdf.draw(f"q {_pdf_alpha(pdf, item.fill)}{_pdf_colour(item.fill, False)}\n{ops}\nf Q\n")
                if item.stroke is not None and item.width > 0:
                    pdf.draw(f"q {_pdf_alpha(pdf, item.stroke)}{_pdf_colour(item.stroke, True)} "
                             f"{_num(item.width)} w 1 J 1 j\n{ops}\nS Q\n")
            elif isinstance(item, Lettering):
                outlines = [pdf_path_ops(t.transform(v), c) for v, c, t in _glyph_transforms(item)]
                if not outlines:
                    continue
                joined = "\n".join(outlines)
                if item.halo is not None and item.halo_width > 0:
                    pdf.draw(f"q {_pdf_alpha(pdf, item.halo)}{_pdf_colour(item.halo, True)} "
                             f"{_num(item.halo_width)} w 1 J 1 j\n{joined}\nS Q\n")
                if item.bold:
                    pdf.draw(f"q {_pdf_alpha(pdf, item.ink)}{_pdf_colour(item.ink, False)} "
                             f"{_pdf_colour(item.ink, True)} {_num(item.size * BOLD_EM)} w 1 j\n"
                             f"{joined}\nB Q\n")
                else:
                    pdf.draw(f"q {_pdf_alpha(pdf, item.ink)}{_pdf_colour(item.ink, False)}\n{joined}\nf Q\n")
            elif isinstance(item, Use):
                layers = scene.symbols.get(item.key)
                if not layers:
                    continue
                name = pdf_symbol_form(pdf, item.key, layers)
                transform = (Affine2D().scale(item.size * (-1 if item.mirror else 1), item.size)
                             .rotate_deg(item.turn).translate(item.x, item.y))
                pdf.draw(f"q {_matrix(transform)} cm /{name} Do Q\n")


# ---------------------------------------------------------------------------
# SVG
# ---------------------------------------------------------------------------

def _svg_paint(colour: Colour) -> str:
    r, g, b = (int(round(c * 255)) for c in colour[:3])
    return f"#{r:02x}{g:02x}{b:02x}"


def _svg_opacity(colour: Colour, name: str) -> str:
    return f' {name}="{_num(colour[3])}"' if colour[3] < 0.999 else ""


def _svg_id(key: str) -> str:
    return "sym-" + re.sub(r"[^A-Za-z0-9_-]", "_", key)


def _svg_lettering(item: Lettering) -> str:
    family = FACES.get(item.face, ("", "sans-serif"))[1]
    common = (f'font-family={quoteattr(family)} font-size="{_num(item.size)}" '
              f'font-weight="{600 if item.bold else 500}" text-anchor="middle" '
              f'dominant-baseline="central" fill="{_svg_paint(item.ink)}"'
              f'{_svg_opacity(item.ink, "fill-opacity")}')
    if item.face == "italic":
        common += ' font-style="italic"'
    if item.halo is not None and item.halo_width > 0:
        common += (f' stroke="{_svg_paint(item.halo)}"{_svg_opacity(item.halo, "stroke-opacity")} '
                   f'stroke-width="{_num(item.halo_width)}" stroke-linejoin="round" paint-order="stroke"')
    glyphs = [g for g in item.glyphs if g[0].strip()]
    if not glyphs:
        return ""
    if all(abs(g[3]) < 1e-6 and len(g[0]) == 1 for g in glyphs) and len({round(g[2], 2) for g in glyphs}) == 1:
        xs = " ".join(_num(g[1]) for g in glyphs)
        text = escape("".join(g[0] for g in glyphs))
        return f'<text x="{xs}" y="{_num(glyphs[0][2])}" {common}>{text}</text>\n'
    parts = [f"<g {common}>"]
    for ch, x, y, angle, _slot in glyphs:
        turn = f' transform="rotate({_num(-angle)} {_num(x)} {_num(y)})"' if abs(angle) > 1e-6 else ""
        parts.append(f'<text x="{_num(x)}" y="{_num(y)}"{turn}>{escape(ch)}</text>')
    parts.append("</g>\n")
    return "".join(parts)


def svg_content(scene: Scene) -> Iterable[str]:
    """The scene as SVG, piece by piece: symbol definitions, then every
    layer in its own group."""
    used = sorted({item.key for item in scene.layer("symbols") if isinstance(item, Use)})
    if used:
        yield "<defs>\n"
        for key in used:
            parts = [f'<g id="{_svg_id(key)}">']
            for d, paint, stroke, opacity in scene.symbols.get(key) or []:
                alpha = f' opacity="{_num(opacity)}"' if opacity < 0.999 else ""
                if stroke is None:
                    parts.append(f'<path d="{d}" fill="{paint}"{alpha}/>')
                else:
                    parts.append(f'<path d="{d}" fill="none" stroke="{paint}" stroke-width="{_num(stroke)}" '
                                 f'stroke-linecap="round" stroke-linejoin="round"{alpha}/>')
            parts.append("</g>\n")
            yield "".join(parts)
        yield "</defs>\n"
    for name, items in scene.layers:
        if not items:
            continue
        yield f'<g id="{escape(name)}">\n'
        for item in items:
            if isinstance(item, Line):
                dash = f' stroke-dasharray="{_num(item.dash[0])} {_num(item.dash[1])}"' if item.dash else ""
                yield (f'<path d="{svg_path_data(item.points, None)}" fill="none" '
                       f'stroke="{_svg_paint(item.colour)}"{_svg_opacity(item.colour, "stroke-opacity")} '
                       f'stroke-width="{_num(item.width)}" stroke-linecap="round" '
                       f'stroke-linejoin="round"{dash}/>\n')
            elif isinstance(item, Shape):
                fill = (f'fill="{_svg_paint(item.fill)}"{_svg_opacity(item.fill, "fill-opacity")}'
                        if item.fill is not None else 'fill="none"')
                stroke = (f' stroke="{_svg_paint(item.stroke)}"{_svg_opacity(item.stroke, "stroke-opacity")} '
                          f'stroke-width="{_num(item.width)}" stroke-linejoin="round"'
                          if item.stroke is not None and item.width > 0 else "")
                yield f'<path d="{svg_path_data(item.vertices, item.codes)}" {fill}{stroke}/>\n'
            elif isinstance(item, Lettering):
                yield _svg_lettering(item)
            elif isinstance(item, Use):
                flip = -1 if item.mirror else 1
                turn = f" rotate({_num(item.turn)})" if item.turn else ""
                yield (f'<use xlink:href="#{_svg_id(item.key)}" transform="translate({_num(item.x)} {_num(item.y)})'
                       f'{turn} scale({_num(item.size * flip)} {_num(item.size)})"/>\n')
        yield "</g>\n"
