"""Compass roses and borders an author designs, kept with the world.

"a parametric Compass Rose & Cartouche/Border Builder for Render Studio and
Atlas plates" (owner idea #12, 26 November 2026). A design is a handful of
numbers and colours, not a drawing: how many points the rose has, its rings
and ticks, a fleur-de-lis for north, which letters, the inks and the line
weight; for a border its pattern (plain, rope, Greek key, chequer, vine),
one rule or two, its inks, its band and its weight. The shapes are made
from them here, as map_furniture.py makes the built-in designs, so a Render
Studio sheet's PNG, its furniture.svg and an atlas plate draw the same rose.

Render Studio keeps a design in the composition (the compass or border
layer's ``design: "custom"`` and its ``custom`` numbers), so a render never
depends on this file; ``furniture_designs.json`` is the world's shelf of
named designs the Compass and border designer (web/compass-designer.js)
saves to and Render Studio and the atlas plate editor choose from.
"""
from __future__ import annotations

import json
import math
import os
import re
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

SAVED_FILE = "furniture_designs.json"
SCHEMA_VERSION = 1
MAX_DESIGNS = 48
KINDS = ("compass", "border", "cartouche")
POINTS = (4, 8, 16, 32)
LETTERS = ("none", "N", "NESW")
PATTERNS = ("plain", "rope", "greek_key", "chequer", "vine")
CARTOUCHE_FRAMES = ("scroll", "shield", "banner", "strapwork")
CARTOUCHE_FONTS = ("display", "serif", "italic")

COMPASS_DEFAULT: Dict[str, Any] = {
    "points": 8, "rings": 1, "ticks": False, "fleur": False, "letters": "N",
    "ink": "#28261f", "accent": "#8a3b2a", "fill": "#f6f1e2", "weight": 1.0,
}
BORDER_DEFAULT: Dict[str, Any] = {
    "pattern": "plain", "rules": 2, "ink": "#28261f", "accent": "#8a3b2a", "fill": "#f6f1e2",
    "band": 1.0, "weight": 1.0,
}
CARTOUCHE_DEFAULT: Dict[str, Any] = {
    "frame": "scroll", "font": "display", "arms": False,
    "ink": "#28261f", "accent": "#8a3b2a", "fill": "#f6f1e2", "weight": 1.0,
}
_COLOUR = re.compile(r"#[0-9a-fA-F]{6}")
_ID = re.compile(r"[a-z0-9][a-z0-9-]{0,39}")

Colour = Tuple[int, int, int, int]


def _number(value: Any, low: float, high: float, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ValueError(f"the {name} is a number")
    if not low <= float(value) <= high:
        raise ValueError(f"the {name} lies between {low:g} and {high:g}")
    return float(value)


def _hex(value: Any, name: str) -> str:
    if not isinstance(value, str) or not _COLOUR.fullmatch(value):
        raise ValueError(f"the {name} is a six-digit colour, like #28261f")
    return value.lower()


def clean_params(kind: str, value: Any) -> Dict[str, Any]:
    """A design's numbers, every one checked, the defaults filling the rest."""
    if kind not in KINDS:
        raise ValueError("a design is a compass, a border or a cartouche")
    if value is None:
        value = {}
    if not isinstance(value, Mapping):
        raise ValueError("a design is a set of choices")
    default = (COMPASS_DEFAULT if kind == "compass"
               else BORDER_DEFAULT if kind == "border" else CARTOUCHE_DEFAULT)
    unknown = set(value) - set(default)
    if unknown:
        raise ValueError("unknown design choices: " + ", ".join(sorted(unknown)))
    out = dict(default)
    for key in ("ink", "accent", "fill"):
        if key in value:
            out[key] = _hex(value[key], key)
    if "weight" in value:
        out["weight"] = _number(value["weight"], 0.5, 3.0, "line weight")
    if kind == "compass":
        if "points" in value:
            if value["points"] not in POINTS or isinstance(value["points"], bool):
                raise ValueError("a rose has 4, 8, 16 or 32 points")
            out["points"] = int(value["points"])
        if "rings" in value:
            out["rings"] = int(_number(value["rings"], 0, 3, "number of rings"))
        for key in ("ticks", "fleur"):
            if key in value:
                if not isinstance(value[key], bool):
                    raise ValueError(f"{key} is on or off")
                out[key] = value[key]
        if "letters" in value:
            if value["letters"] not in LETTERS:
                raise ValueError("the letters are none, N, or NESW")
            out["letters"] = value["letters"]
    elif kind == "border":
        if "pattern" in value:
            if value["pattern"] not in PATTERNS:
                raise ValueError("a border's pattern is one of " + ", ".join(PATTERNS))
            out["pattern"] = value["pattern"]
        if "rules" in value:
            if value["rules"] not in (1, 2) or isinstance(value["rules"], bool):
                raise ValueError("a border has one rule or two")
            out["rules"] = int(value["rules"])
        if "band" in value:
            out["band"] = _number(value["band"], 0.5, 3.0, "band width")
    else:
        if "frame" in value:
            if value["frame"] not in CARTOUCHE_FRAMES:
                raise ValueError("a cartouche's frame is one of " + ", ".join(CARTOUCHE_FRAMES))
            out["frame"] = value["frame"]
        if "font" in value:
            from . import author_fonts
            font = value["font"]
            if not isinstance(font, str) or (font not in CARTOUCHE_FONTS and not author_fonts.is_author_font(font)):
                raise ValueError("a cartouche's font is display, serif, italic or an imported font")
            out["font"] = font
        if "arms" in value:
            if not isinstance(value["arms"], bool):
                raise ValueError("arms is on or off")
            out["arms"] = value["arms"]
    return out


def _rgba(value: str) -> Colour:
    from PIL import ImageColor
    return ImageColor.getrgb(value) + (255,)


# ---------------------------------------------------------------------------
# The rose
# ---------------------------------------------------------------------------

def rose_ops(x: float, y: float, r: float, params: Mapping[str, Any], *, letter: float,
             face: str = "display", words=lambda word: word) -> List[Dict[str, Any]]:
    """A rose of radius ``r`` centred on ``(x, y)`` in sheet pixels, as
    map_furniture drawing operations. ``words`` says N, E, S and W in the
    sheet's language."""
    from .map_furniture import _fleur, _point_halves, circle, line, text
    p = clean_params("compass", params)
    ink, accent, paper = _rgba(p["ink"]), _rgba(p["accent"]), _rgba(p["fill"])
    w = max(.6, r * .025) * p["weight"]
    ops: List[Dict[str, Any]] = []
    outer = r * 1.0
    for index in range(p["rings"]):
        radius = outer * (1.0 - .09 * index)
        ops.append(circle(x, y, radius, paper if index == 0 else None, ink, w * (1.5 if index == 0 else .7)))
    if p["ticks"]:
        # Every 5°, each 10th longer, inside the outer ring.
        for angle in range(0, 360, 5):
            a = math.radians(angle)
            inner = outer * (.9 if angle % 10 == 0 else .94)
            ops.append(line([(x + math.sin(a) * inner, y - math.cos(a) * inner),
                             (x + math.sin(a) * outer, y - math.cos(a) * outer)], ink, w * .6))
    # The points, smallest first so the cardinals lie over them: the
    # quarter winds, the half winds, the intercardinals and the cardinals.
    tiers = [(32, 11.25, .34, .05, accent), (16, 22.5, .48, .07, accent),
             (8, 45.0, .68, .10, accent), (4, 90.0, .96, .14, ink)]
    for count, step, length, half, colour in tiers:
        if p["points"] < count:
            continue
        for k in range(int(round(360 / step))):
            angle = k * step
            # Each angle is drawn by its own tier alone.
            if count > 4 and abs(angle / (step * 2) - round(angle / (step * 2))) < 1e-9:
                continue
            ops += _point_halves(x, y, angle, r * length, r * half, colour, paper, w)
    ops.append(circle(x, y, r * .07, paper, ink, w))
    ops.append(circle(x, y, r * .025, ink))
    if p["fleur"]:
        ops += _fleur(x, y - r * .96, r * .6, ink, paper, w)
    which = {"none": "", "N": "N", "NESW": "NESW"}[p["letters"]]
    if p["fleur"]:
        which = which.replace("N", "")
    reach = r * 1.12 + letter * .55
    for word, angle in zip("NESW", (0, 90, 180, 270)):
        if word in which:
            a = math.radians(angle)
            ops.append(text(x + math.sin(a) * reach, y - math.cos(a) * reach, words(word), letter, face,
                            ink, "mm", paper, max(1.0, letter * .12)))
    return ops


# ---------------------------------------------------------------------------
# The border's band
# ---------------------------------------------------------------------------

def border_ops(a0: float, b0: float, a1: float, b1: float, band: float, weight: float,
               params: Mapping[str, Any]) -> List[Dict[str, Any]]:
    """A border's neatline and band inside the rectangle ``a0, b0 .. a1, b1``
    (sheet pixels): ``band`` the sheet's band depth and ``weight`` its rule,
    both before the design's own multipliers."""
    from .map_furniture import _meander, line, poly, rect
    p = clean_params("border", params)
    ink, accent, paper = _rgba(p["ink"]), _rgba(p["accent"]), _rgba(p["fill"])
    band = band * p["band"]
    weight = weight * p["weight"]
    ops: List[Dict[str, Any]] = []
    pattern = p["pattern"]
    depth = 0.0 if pattern == "plain" else band * (1.3 if pattern == "greek_key" else 1.0)

    def frame(offset: float, stroke: float):
        return rect(a0 + offset, b0 + offset, a1 - offset, b1 - offset, None, ink, stroke)

    if depth:
        ops += [rect(a0, b0, a1, b0 + depth, paper), rect(a0, b1 - depth, a1, b1, paper),
                rect(a0, b0, a0 + depth, b1, paper), rect(a1 - depth, b0, a1, b1, paper)]
    # The four edges of the band: a start, the way along, the way inwards
    # and the length.
    edges = (((a0 + depth, b0), (1, 0), (0, 1), a1 - a0 - 2 * depth),
             ((a0 + depth, b1), (1, 0), (0, -1), a1 - a0 - 2 * depth),
             ((a0, b0 + depth), (0, 1), (1, 0), b1 - b0 - 2 * depth),
             ((a1, b0 + depth), (0, 1), (-1, 0), b1 - b0 - 2 * depth))
    if pattern == "rope":
        strand = band * .55
        for (sx, sy), (dx, dy), (nx, ny), length in edges:
            for index in range(int(length / strand)):
                d = index * strand + strand * .2
                p0 = (sx + dx * d + nx * band * .12, sy + dy * d + ny * band * .12)
                p1 = (sx + dx * (d + strand * .9) + nx * band * .88, sy + dy * (d + strand * .9) + ny * band * .88)
                ops.append(line([p0, p1], ink if index % 2 == 0 else accent, band * .26))
    elif pattern == "greek_key":
        key = band * .9
        pad = band * .2
        for (sx, sy), along, (nx, ny), length in edges:
            points = _meander((sx + nx * pad, sy + ny * pad), along, (nx, ny), length, key)
            for index in range(0, len(points) - 1, 6):
                ops.append(line(points[index:index + 7], ink, weight * 1.2))
        for cx, cy in ((a0, b0), (a1 - depth, b0), (a0, b1 - depth), (a1 - depth, b1 - depth)):
            ops.append(rect(cx + pad, cy + pad, cx + depth - pad, cy + depth - pad, None, ink, weight))
            ops.append(rect(cx + depth * .38, cy + depth * .38, cx + depth * .62, cy + depth * .62, accent))
    elif pattern == "chequer":
        for (sx, sy), (dx, dy), (nx, ny), length in edges:
            count = max(1, int(round(length / band)))
            size = length / count
            for index in range(count):
                if index % 2:
                    continue
                x0 = sx + dx * index * size
                y0 = sy + dy * index * size
                x1 = x0 + dx * size + nx * band
                y1 = y0 + dy * size + ny * band
                ops.append(rect(x0, y0, x1, y1, ink))
        for cx, cy in ((a0, b0), (a1 - depth, b0), (a0, b1 - depth), (a1 - depth, b1 - depth)):
            ops.append(rect(cx, cy, cx + depth, cy + depth, accent))
    elif pattern == "vine":
        # A stem waving along the middle of the band, a leaf at each crest,
        # alternately on either side.
        wave = band * 2.4
        for (sx, sy), (dx, dy), (nx, ny), length in edges:
            mid = band * .5
            count = max(1, int(length / wave))
            step = length / count
            stem = []
            for k in range(count * 8 + 1):
                d = k * step / 8
                swing = math.sin(d / step * 2 * math.pi) * band * .22
                stem.append((sx + dx * d + nx * (mid + swing), sy + dy * d + ny * (mid + swing)))
            # Short pieces, so no stroke spans a whole edge.
            for index in range(0, len(stem) - 1, 8):
                ops.append(line(stem[index:index + 9], ink, weight * 1.1))
            for k in range(count * 2):
                d = (k + .5) * step / 2
                side = 1 if k % 2 == 0 else -1
                base = (sx + dx * d + nx * mid, sy + dy * d + ny * mid)
                tip = (base[0] + nx * side * band * .4 + dx * band * .25,
                       base[1] + ny * side * band * .4 + dy * band * .25)
                left = (base[0] + dx * band * .3 + nx * side * band * .08,
                        base[1] + dy * band * .3 + ny * side * band * .08)
                right = (base[0] - dx * band * .05 + nx * side * band * .3,
                         base[1] - dy * band * .05 + ny * side * band * .3)
                ops.append(poly([base, left, tip, right], accent, ink, weight * .5))
    ops.append(frame(0, weight * (1.6 if p["rules"] == 1 else 1.4)))
    if p["rules"] == 2:
        ops.append(frame(depth or band * .55, weight * .8))
    return ops


# ---------------------------------------------------------------------------
# The cartouche
# ---------------------------------------------------------------------------

def _arms_crest(cx: float, top: float, sw: float, sh: float, ink: Colour, accent: Colour,
                paper: Colour, weight: float) -> List[Dict[str, Any]]:
    """A compact heraldic shield emblem with quartering chevron and star."""
    from .map_furniture import _shield, poly
    ops: List[Dict[str, Any]] = []
    ops.append(poly(_shield(cx, top, sw, sh), paper, ink, weight * 1.5))
    # Lower chevron field in accent colour.
    half = sw * .44
    chev = [(cx - half, top + sh * .42), (cx, top + sh * .24), (cx + half, top + sh * .42),
            (cx + half * .82, top + sh * .56), (cx, top + sh * .39), (cx - half * .82, top + sh * .56)]
    ops.append(poly(chev, accent, ink, weight * .5))
    # Inner shield rule and central charge.
    ops.append(poly(_shield(cx, top + sh * .10, sw * .78, sh * .78), None, ink, weight * .6))
    star = []
    for index in range(10):
        radius = sw * (.16 if index % 2 == 0 else .065)
        angle = math.tau * index / 10
        star.append((cx + math.sin(angle) * radius, top + sh * .64 - math.cos(angle) * radius))
    ops.append(poly(star, ink))
    return ops


def cartouche_ops(cx: float, cy: float, w: float, h: float, params: Mapping[str, Any], *,
                  title: str = "", subtitle: str = "", extra_lines: Sequence[str] = (),
                  cache: Optional[Dict[str, Any]] = None) -> List[Dict[str, Any]]:
    """A parametric cartouche centred on ``(cx, cy)`` inside ``w × h`` (sheet
    pixels), as map_furniture drawing operations. Supports scroll, shield,
    banner and strapwork frames, chosen title font and optional heraldic arms."""
    from . import author_fonts
    from .map_furniture import _alpha, _shield, circle, line, poly, rect, text, text_width
    p = clean_params("cartouche", params)
    ink, accent, paper = _rgba(p["ink"]), _rgba(p["accent"]), _rgba(p["fill"])
    frame = p["frame"]
    font = p["font"]
    sub_font = font if author_fonts.is_author_font(font) else ("italic" if font != "italic" else "serif")
    u = max(2.0, min(w / 18.0, h / 6.5))
    weight = max(0.7, u * 0.14) * p["weight"]
    x0, y0 = cx - w / 2.0, cy - h / 2.0
    x1, y1 = cx + w / 2.0, cy + h / 2.0
    ops: List[Dict[str, Any]] = []

    if frame == "scroll":
        roll = max(4.0, min(w * 0.08, u * 1.4))
        ix0, ix1 = x0 + roll, x1 - roll
        ops.append(rect(ix0, y0, ix1, y1, paper, ink, weight * 1.2))
        ops.append(rect(ix0 + u * 0.4, y0 + u * 0.4, ix1 - u * 0.4, y1 - u * 0.4, None, accent, weight * 0.7))
        for side, edge in ((-1, ix0), (1, ix1)):
            rx0, rx1 = sorted((edge, edge + side * roll))
            ops.append(rect(rx0, y0 - u * 0.45, rx1, y1 + u * 0.45, paper, ink, weight * 1.1))
            ops.append(line([((rx0 + rx1) / 2 + side * roll * 0.2, y0 - u * 0.2),
                             ((rx0 + rx1) / 2 + side * roll * 0.2, y1 + u * 0.2)],
                            _alpha(ink, 0.35), weight * 0.8))
            for cy_cap in (y0 - u * 0.45, y1 + u * 0.45):
                ops.append(circle((rx0 + rx1) / 2, cy_cap, roll * 0.48, accent, ink, weight * 0.9))
                ops.append(circle((rx0 + rx1) / 2, cy_cap, roll * 0.22, paper, ink, weight * 0.7))
    elif frame == "shield":
        ops.append(poly(_shield(cx, y0, w, h), paper, ink, weight * 1.8))
        inset_x, inset_y = w * 0.06, h * 0.07
        ops.append(poly(_shield(cx, y0 + inset_y, w - 2 * inset_x, h - 2 * inset_y),
                        None, accent, weight * 0.9))
        # Top rivets in accent ink.
        for rx in (cx - w * 0.36, cx + w * 0.36):
            ops.append(circle(rx, y0 + inset_y * 1.25, max(1.5, u * 0.22), accent, ink, weight * 0.6))
    elif frame == "banner":
        tail = max(8.0, min(w * 0.16, u * 2.6))
        drop = h * 0.14
        bx0, bx1 = x0 + tail * 0.85, x1 - tail * 0.85
        by0, by1 = y0, y1 - drop
        shade = _alpha(ink, 0.45)
        for side in (-1, 1):
            inner = bx0 + tail * 0.35 if side < 0 else bx1 - tail * 0.35
            outer = x0 if side < 0 else x1
            notch = outer - side * tail * 0.32
            ty0, ty1 = by0 + drop, by1 + drop
            ops.append(poly([(inner, ty0), (outer, ty0), (notch, (ty0 + ty1) / 2.0),
                             (outer, ty1), (inner, ty1)], accent, ink, weight * 1.1))
            fold = bx0 if side < 0 else bx1
            ops.append(poly([(fold, by1), (inner, ty1), (fold, ty1)], shade, ink, weight * 0.7))
        ops.append(rect(bx0, by0, bx1, by1, paper, ink, weight * 1.4))
        ops.append(rect(bx0 + u * 0.35, by0 + u * 0.35, bx1 - u * 0.35, by1 - u * 0.35,
                        None, accent, weight * 0.7))
    else:  # strapwork
        notch = max(4.0, min(w, h) * 0.12)
        outer_ring = [
            (x0 + notch, y0), (x1 - notch, y0), (x1 - notch, y0 + notch), (x1, y0 + notch),
            (x1, y1 - notch), (x1 - notch, y1 - notch), (x1 - notch, y1), (x0 + notch, y1),
            (x0 + notch, y1 - notch), (x0, y1 - notch), (x0, y0 + notch), (x0 + notch, y0 + notch),
        ]
        ops.append(poly(outer_ring, paper, ink, weight * 1.7))
        ins = max(2.5, notch * 0.38)
        ops.append(rect(x0 + ins, y0 + ins, x1 - ins, y1 - ins, None, accent, weight * 0.9))
        # Interlaced corner squares and midpoint lozenges.
        for px, py in ((x0 + notch * 0.5, y0 + notch * 0.5), (x1 - notch * 0.5, y0 + notch * 0.5),
                       (x0 + notch * 0.5, y1 - notch * 0.5), (x1 - notch * 0.5, y1 - notch * 0.5)):
            ops.append(rect(px - notch * 0.35, py - notch * 0.35, px + notch * 0.35, py + notch * 0.35,
                            accent, ink, weight * 0.8))
        loz = max(2.5, notch * 0.45)
        for px, py in ((cx, y0), (cx, y1), (x0, cy), (x1, cy)):
            ops.append(poly([(px, py - loz), (px + loz, py), (px, py + loz), (px - loz, py)],
                            accent, ink, weight * 0.8))

    arms_offset = 0.0
    if p["arms"]:
        sh = max(14.0, min(h * 0.42, w * 0.16))
        sw = sh * 0.84
        crest_top = y0 - sh * 0.55 if frame != "shield" else y0 + h * 0.09
        ops += _arms_crest(cx, crest_top, sw, sh, ink, accent, paper, weight)
        if frame == "shield":
            arms_offset = sh * 0.52

    # Text layout inside the safe inner width.
    lines_spec: List[Tuple[str, str, float, Colour]] = []
    if title:
        lines_spec.append((title, font, max(8.0, min(h * 0.28, u * 1.95)), ink))
    if subtitle:
        lines_spec.append((subtitle, sub_font, max(7.0, min(h * 0.16, u * 1.15)), accent))
    for extra in extra_lines:
        if extra:
            lines_spec.append((str(extra), sub_font, max(6.5, min(h * 0.13, u * 0.95)), ink))
    if lines_spec:
        avail_w = w * (0.64 if frame in ("scroll", "banner", "shield") else 0.74)
        work_cache = cache if cache is not None else {}
        fitted: List[Tuple[str, str, float, Colour]] = []
        for words, face, size, colour in lines_spec:
            s = size
            while s > 6.5 and text_width(work_cache, words, s, face) > avail_w:
                s *= 0.9
            fitted.append((words, face, s, colour))
        total_h = sum(item[2] * 1.32 for item in fitted)
        base_cy = cy - (h * 0.07 if frame == "banner" else 0.0) + arms_offset * 0.45
        cursor = base_cy - total_h / 2.0
        for words, face, size, colour in fitted:
            lh = size * 1.32
            ops.append(text(cx, cursor + lh / 2.0, words, size, face, colour, "mm"))
            cursor += lh
    return ops


# ---------------------------------------------------------------------------
# The world's shelf of designs
# ---------------------------------------------------------------------------

def clean_design(value: Any, taken=()) -> Dict[str, Any]:
    if not isinstance(value, Mapping):
        raise ValueError("a design has a name, a kind and its choices")
    kind = value.get("kind")
    name = " ".join(str(value.get("name") or "").split())[:60]
    if not name:
        raise ValueError("a design needs a name")
    design_id = str(value.get("id") or "")
    if not _ID.fullmatch(design_id) or design_id in taken:
        from .colour_ramps import slug
        design_id = slug(name, taken)
    return {"id": design_id, "name": name, "kind": kind, "params": clean_params(kind, value.get("params"))}


def clean_designs(rows: Any) -> List[Dict[str, Any]]:
    if not isinstance(rows, list):
        raise ValueError("designs are a list")
    if len(rows) > MAX_DESIGNS:
        raise ValueError(f"a world keeps at most {MAX_DESIGNS} designs")
    out: List[Dict[str, Any]] = []
    for row in rows:
        out.append(clean_design(row, {kept["id"] for kept in out}))
    return out


def load(world_dir: str | None) -> List[Dict[str, Any]]:
    if not world_dir:
        return []
    try:
        with open(os.path.join(world_dir, SAVED_FILE), encoding="utf-8") as handle:
            body = json.load(handle)
        return clean_designs(body.get("designs") if isinstance(body, dict) else None)
    except (OSError, ValueError, TypeError):
        return []


def read(world_dir: str) -> Dict[str, Any]:
    return {"schema_version": SCHEMA_VERSION, "designs": load(world_dir),
            "defaults": {"compass": COMPASS_DEFAULT, "border": BORDER_DEFAULT, "cartouche": CARTOUCHE_DEFAULT},
            "choices": {"points": list(POINTS), "letters": list(LETTERS), "patterns": list(PATTERNS),
                        "frames": list(CARTOUCHE_FRAMES), "fonts": list(CARTOUCHE_FONTS)}}


def save(world_dir: str, rows: Any) -> Dict[str, Any]:
    from .manifest import atomic_write_json
    designs = clean_designs(rows)
    target = os.path.join(world_dir, SAVED_FILE)
    if designs:
        atomic_write_json(target, {"schema_version": SCHEMA_VERSION, "designs": designs})
    elif os.path.exists(target):
        os.remove(target)
    return read(world_dir)


def preview_svg(kind: str, params: Any, size: int = 320) -> str:
    """A square SVG of one design, drawn from the very shapes a sheet uses."""
    from .map_furniture import svg_elements
    cache: Dict[str, Any] = {}
    if kind == "compass":
        ops = rose_ops(size / 2, size / 2 + size * .02, size * .3, params, letter=size * .07)
    elif kind == "cartouche":
        p = clean_params("cartouche", params)
        h = size * (0.62 if p["frame"] == "shield" else 0.44)
        w = size * (0.62 if p["frame"] == "shield" else 0.84)
        cy = size * (0.54 if p["arms"] and p["frame"] != "shield" else 0.50)
        ops = cartouche_ops(size / 2, cy, w, h, p, title="THE REALM", subtitle="Anno 1042", cache=cache)
    else:
        clean_params("border", params)
        unit = size / 100
        ops = border_ops(size * .06, size * .06, size * .94, size * .94, 4.2 * unit, max(.8, unit * .35), params)
    body = "".join(svg_elements(ops, cache))
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {size} {size}" width="{size}" height="{size}">'
            f"{body}</svg>")


def turn_ops(ops: List[Dict[str, Any]], cx: float, cy: float, radians: float) -> List[Dict[str, Any]]:
    """Operations turned about ``(cx, cy)`` by ``radians`` clockwise: a
    rose on a plate turned off north. Letters move with it and stay upright."""
    if not radians:
        return ops
    cos, sin = math.cos(radians), math.sin(radians)

    def at(point):
        dx, dy = point[0] - cx, point[1] - cy
        return (cx + dx * cos - dy * sin, cy + dx * sin + dy * cos)

    out = []
    for op in ops:
        op = dict(op)
        if op["kind"] == "poly":
            op["rings"] = [[at(p) for p in ring] for ring in op["rings"]]
        elif op["kind"] == "line":
            op["points"] = [at(p) for p in op["points"]]
        elif op["kind"] == "circle":
            op["c"] = at(op["c"])
        elif op["kind"] == "text":
            op["xy"] = at(op["xy"])
        out.append(op)
    return out


def _composite_ops(image, ops: List[Dict[str, Any]], cache: Dict[str, Any]) -> None:
    """Rasterise ``ops`` and composite their bounding box onto ``image``."""
    from PIL import Image
    from .map_furniture import _bounds, raster
    if not ops:
        return
    boxes = [_bounds(op, cache) for op in ops]
    left = max(0, int(math.floor(min(box[0] for box in boxes))) - 2)
    top = max(0, int(math.floor(min(box[1] for box in boxes))) - 2)
    right = min(image.width, int(math.ceil(max(box[2] for box in boxes))) + 2)
    bottom = min(image.height, int(math.ceil(max(box[3] for box in boxes))) + 2)
    if right <= left or bottom <= top:
        return
    pixels = raster(ops, (left, top), (right - left, bottom - top), cache)
    tile = Image.fromarray(pixels, "RGBA")
    if image.mode == "RGBA":
        image.alpha_composite(tile, (left, top))
    else:
        image.paste(tile, (left, top), tile)


def paint_rose(image, cx: float, cy: float, r: float, params: Mapping[str, Any], north: float = 0.0,
               *, letter: float = 12.0) -> None:
    """The author's rose painted onto a PIL ``image`` (an atlas plate's
    margin) at ``(cx, cy)``, north turned by ``north`` radians."""
    cache: Dict[str, Any] = {}
    ops = turn_ops(rose_ops(cx, cy, r, params, letter=letter, face="serif"), cx, cy, north)
    _composite_ops(image, ops, cache)


def paint_border(image, a0: float, b0: float, a1: float, b1: float, band: float, weight: float,
                 params: Mapping[str, Any]) -> None:
    """The author's border design painted onto a PIL ``image`` (an atlas plate's frame)."""
    cache: Dict[str, Any] = {}
    ops = border_ops(a0, b0, a1, b1, band, weight, params)
    _composite_ops(image, ops, cache)


def paint_cartouche(image, cx: float, cy: float, w: float, h: float, params: Mapping[str, Any], *,
                    title: str = "", subtitle: str = "") -> None:
    """The author's parametric cartouche painted onto a PIL ``image`` (an atlas plate)."""
    cache: Dict[str, Any] = {}
    ops = cartouche_ops(cx, cy, w, h, params, title=title, subtitle=subtitle, cache=cache)
    _composite_ops(image, ops, cache)
