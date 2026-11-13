"""Painting in Render Studio: brushes, erasers and stamp scatter on drawing layers.

A painting is stored as the strokes that made it, not as pixels. Each stroke
keeps its path (sheet percentages, with the pen's pressure at every point) and
the brush it was painted with; the browser and this module turn the same
record into the same dabs and the same scattered stamps, and rasterise them at
whatever size the sheet is drawn. A raster document would have to be stored at
the largest size anyone renders: one 16K RGBA layer is 512 MB in memory and
tens of megabytes as PNG, and a 4K one blurs when it is exported at 16K. A
thousand strokes are a megabyte or so of JSON and stay sharp at every size.

The parts both sides must agree on exactly are written so they can:
positions are interpolated in the same order of operations, randomness comes
from a 32-bit integer hash rather than a platform generator, there is no
trigonometry, and every number is rounded half up. ``web/render-painting.js``
carries the same functions and ``tests/test_map_painting.py`` holds the two to
the same dabs, the same stamps and the same pixels. A stamp's turn and colour
variation are numbers on its instance like the rest; only drawing the turned
stamp takes a cosine, the one place the two sides may differ, by a level.

Paint belongs to a drawing layer (``stroke["layer"]``) and is laid down under
that layer's stamps and shapes, so the layer's opacity, blend and mask apply
to it exactly as they do to the artwork on it. An eraser removes earlier paint
and stamps on its own layer and nothing else.
"""
from __future__ import annotations

import math
from typing import Any, Dict, Iterable, List, Optional, Tuple

import numpy as np
from PIL import Image

TOOLS = ("brush", "erase", "stamp")
PRESSURE_MODES = ("both", "size", "opacity", "none")

#: Stamp kinds. The first eight are the Illustrated realm's own artwork
#: (``map_illustration.Stamps``); ``forest`` and ``range`` lay several of them
#: along a stroke the way the recipe arranges them on a map.
TREE_STAMPS = {"pine": 0, "broadleaf": 1, "tropical": 2, "dead": 3, "reeds": 4}
RELIEF_STAMPS = {"mountain": 0, "hill": 1, "volcano": 2}
BRUSH_STAMPS = ("forest", "range")
#: Subjects only the painted set draws (``map_painted_stamps``): a swamp tree,
#: a grass tuft, a dune and the places (``map_painted_stamps.PLACE_KINDS``,
#: from a hamlet to a capital, and ruins). They are painted on every
#: sheet, in the sheet's look, whichever stamp style it has chosen.
PAINTED_TREE_STAMPS = {"swamp": 5, "grass": 6}
PLACE_STAMPS = ("town", "city", "castle", "ruins", "hamlet", "village", "port", "open_city", "capital")
PAINTED_STAMPS = (*PAINTED_TREE_STAMPS, "dune", *PLACE_STAMPS)
#: The author's own artwork, scattered like a stamp: one of the sheet's
#: artwork assets (``stroke["asset"]``), which may have come from the shared
#: artwork library. Its size is its width; it sits centred on its place.
ART_STAMP = "art"
#: Sea ornaments (``sea_ornaments``): a serpent, a whale, a kraken, a galleon,
#: a wind head and a small rose, drawn in the sheet's stamp style and set
#: centred on their place, one to a click.
SEA_STAMPS = ("serpent", "whale", "kraken", "galleon", "wind_head", "rose")
STAMPS = (*BRUSH_STAMPS, *RELIEF_STAMPS, *TREE_STAMPS, *PAINTED_STAMPS, *SEA_STAMPS, ART_STAMP)

#: Starting brush for each stamp: size (% of sheet width; a tree's height or a
#: glyph's width), spacing (× size), scatter across the stroke (× size) and
#: size variation. The sizes are the Illustrated recipe's own at size 1
#: (``TREE_HEIGHT_DIVISOR``, ``MOUNTAIN_WIDTH_DIVISOR``), so hand-painted
#: stamps sit among the generated ones at the same scale.
STAMP_DEFAULTS = {
    "forest": {"size": .3, "spacing": .22, "jitter": 2.5, "scale_jitter": .3},
    "range": {"size": 1.5, "spacing": .38, "jitter": .2, "scale_jitter": .3},
    "mountain": {"size": 1.5, "spacing": .5, "jitter": .15, "scale_jitter": .25},
    "hill": {"size": .7, "spacing": .6, "jitter": .3, "scale_jitter": .25},
    "volcano": {"size": 1.8, "spacing": 1.2, "jitter": 0, "scale_jitter": .15},
    **{kind: {"size": .3, "spacing": .6, "jitter": .8, "scale_jitter": .25} for kind in TREE_STAMPS},
    "swamp": {"size": .3, "spacing": .6, "jitter": .8, "scale_jitter": .25},
    "grass": {"size": .18, "spacing": .7, "jitter": 1.5, "scale_jitter": .3},
    "dune": {"size": .8, "spacing": .7, "jitter": .6, "scale_jitter": .3},
    **{kind: {"size": 1.2, "spacing": 1.3, "jitter": .3, "scale_jitter": .15}
       for kind in ("town", "city", "castle", "ruins")},
    # The places a sheet's settlements are drawn with, at the recipe's size
    # (``map_painted_stamps.SETTLEMENT_WIDTHS``) relative to a town.
    **{kind: {"size": size, "spacing": 1.3, "jitter": .3, "scale_jitter": .15}
       for kind, size in (("hamlet", .85), ("village", 1.0), ("port", 1.25), ("open_city", 1.2), ("capital", 1.9))},
    **{kind: {"size": 5.0, "spacing": 2.0, "jitter": 0, "scale_jitter": .1} for kind in SEA_STAMPS},
    ART_STAMP: {"size": 1.2, "spacing": .9, "jitter": .6, "scale_jitter": .25},
}

COMMON_KEYS = {"id", "layer", "tool", "points", "size", "opacity", "pressure"}
#: A stamp stroke's turn and colour variation: how far each stamp may turn
#: either way (degrees) and how much its colour may vary (0 to 1). Both are
#: 0 when a stroke leaves them out, so a stroke painted before them draws as
#: it always did.
STAMP_VARIATION = {"rotate_jitter": (0.0, 180.0, "rotation"), "color_jitter": (0.0, 1.0, "colour variation")}
#: The most a stamp's colour varies at full colour variation: lighter or
#: darker by this share, and warmer or cooler (red up and blue down, or the
#: reverse) by this share.
SHADE_RANGE = .3
WARMTH_RANGE = .15
KEYS = {
    "brush": COMMON_KEYS | {"hardness", "grain", "color"},
    "erase": COMMON_KEYS | {"hardness", "grain"},
    "stamp": COMMON_KEYS | {"stamp", "seed", "spacing", "jitter", "scale_jitter", "snow"},
}

#: What a sheet may carry. A point is about 24 bytes of JSON, so the whole
#: painting stays well inside a map document snapshot (4 MiB).
MAX_STROKES = 2000
MAX_STROKE_POINTS = 256
MAX_POINTS = 60000
#: Per stroke. The browser starts a new stroke when a drag would pass either,
#: so nothing an author paints is dropped; a stroke written by hand that goes
#: further simply stops here, on both sides.
MAX_DABS = 6000
MAX_STAMPS = 600

#: Brush dabs are laid a tenth of the brush's width apart (never closer than
#: a hundredth of a percent of the sheet), measured along the stroke in
#: sheet-width units so the spacing is the same at every output size.
DAB_SPACING = .1
MIN_STEP = 1e-4
#: A pen pressing lightly still leaves a mark this big and this strong.
MIN_PRESSURE_SIZE = .2
MIN_PRESSURE_STAMP = .4
#: Paper grain: value noise with this many cells across the sheet width.
GRAIN_CELLS = 360
#: Painted stamps are drawn with one fixed seed, in the colours the sheet's
#: look gives the Illustrated artwork (``map_illustration.look_colours``), so
#: a hand-painted range sits among the map's own mountains in the same paint.
#: The browser's stamp sheet is drawn for the same look.
STAMP_SEED = 20260927
#: Stamp sprites above this many pixels snap to 2% size steps so a scattered
#: range reuses a few dozen drawings instead of drawing every peak afresh.
STAMP_SNAP_PX = 48

M32 = 0xFFFFFFFF


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------

def _number(value, low, high, label):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) \
            or not low <= value <= high:
        raise ValueError(f"painting {label} must be a number from {low} to {high}")
    return float(value)


def _keys(raw):
    """The fields a stroke has: an artwork stamp also names its artwork, and
    a stamp stroke may carry its turn and colour variation."""
    keys = KEYS[raw["tool"]]
    if raw["tool"] == "stamp":
        keys = keys | (set(STAMP_VARIATION) & set(raw))
    return keys | {"asset"} if raw["tool"] == "stamp" and raw.get("stamp") == ART_STAMP else keys


def clean(value, layer_ids: Iterable[str] = ("base",), asset_ids: Optional[Iterable[str]] = None):
    """The painting strokes of a sheet, checked, with numbers as floats.

    ``asset_ids`` are the sheet's artwork; an artwork stamp must name one
    of them (left unchecked when not given).
    """
    import re
    if value is None:
        return []
    if not isinstance(value, list) or len(value) > MAX_STROKES:
        raise ValueError(f"a sheet holds at most {MAX_STROKES} painted strokes")
    layers, seen, result, total = set(layer_ids), set(), [], 0
    assets = None if asset_ids is None else set(asset_ids)
    for raw in value:
        if not isinstance(raw, dict) or raw.get("tool") not in TOOLS or set(raw) != _keys(raw):
            raise ValueError("invalid painted stroke")
        item = dict(raw)
        if not isinstance(item["id"], str) or not re.fullmatch(r"[a-zA-Z0-9_-]{1,80}", item["id"]) \
                or item["id"] in seen:
            raise ValueError("invalid or duplicate painted stroke ID")
        seen.add(item["id"])
        if item["layer"] not in layers:
            raise ValueError("painting references a missing drawing layer")
        if item["pressure"] not in PRESSURE_MODES:
            raise ValueError("unknown pen pressure setting")
        points = item["points"]
        if not isinstance(points, list) or not 1 <= len(points) <= MAX_STROKE_POINTS:
            raise ValueError(f"painted strokes need 1–{MAX_STROKE_POINTS} points")
        item["points"] = []
        for point in points:
            if not isinstance(point, list) or len(point) != 3:
                raise ValueError("invalid painted point")
            item["points"].append([_number(point[0], 0, 100, "x"), _number(point[1], 0, 100, "y"),
                                   _number(point[2], 0, 1, "pressure")])
        total += len(points)
        item["size"] = _number(item["size"], .05, 25, "size")
        item["opacity"] = _number(item["opacity"], 0, 1, "opacity")
        if item["tool"] == "stamp":
            if item["stamp"] not in STAMPS:
                raise ValueError("unknown painting stamp")
            if item["stamp"] == ART_STAMP and (
                    not isinstance(item["asset"], str) or not re.fullmatch(r"[a-zA-Z0-9_-]{1,80}", item["asset"])
                    or (assets is not None and item["asset"] not in assets)):
                raise ValueError("an artwork stamp names artwork that is not on this sheet")
            seed = item["seed"]
            if isinstance(seed, bool) or not isinstance(seed, int) or not 0 <= seed <= 2 ** 31 - 1:
                raise ValueError("a painting seed is a whole number from 0 to 2147483647")
            snow = item["snow"]
            if isinstance(snow, bool) or not isinstance(snow, int) or not 0 <= snow <= 3:
                raise ValueError("stamp snow is a whole number from 0 to 3")
            item["spacing"] = _number(item["spacing"], .1, 4, "spacing")
            item["jitter"] = _number(item["jitter"], 0, 4, "scatter")
            item["scale_jitter"] = _number(item["scale_jitter"], 0, 1, "size variation")
            for key, (low, high, label) in STAMP_VARIATION.items():
                item[key] = _number(item.get(key, 0.0), low, high, label)
        else:
            item["hardness"] = _number(item["hardness"], 0, 1, "hardness")
            item["grain"] = _number(item["grain"], 0, 1, "texture")
            if item["tool"] == "brush":
                if not isinstance(item["color"], str) or not re.fullmatch(r"#[0-9a-fA-F]{6}", item["color"]):
                    raise ValueError("paint colour must be a six-digit hex colour")
                item["color"] = item["color"].lower()
        result.append(item)
    if total > MAX_POINTS:
        raise ValueError(f"a sheet's painting is limited to {MAX_POINTS} points")
    return result


def layer_strokes(appearance, layer_id):
    return [stroke for stroke in appearance.get("painting") or [] if stroke["layer"] == layer_id]


def has_paint(appearance) -> bool:
    """Whether any shown drawing layer carries paint."""
    shown = {layer["id"] for layer in appearance.get("object_layers") or []
             if layer.get("visible", True)
             and int(layer.get("level", 0)) == int((appearance.get("scene") or {}).get("level", 0))}
    return any(stroke["layer"] in shown for stroke in appearance.get("painting") or [])


def sheet_ratio(appearance, layer_ids) -> float:
    """Height over width of the sheet the strokes were painted on.

    Taken from what the sheet is, not from its pixels: a 3:2 scene rendered
    4096 wide is 2731 pixels tall, and spacing measured against that would
    move with every output size.
    """
    scene = appearance.get("scene") or {}
    if scene.get("space") == "local" or "scene" in layer_ids or "scene_grid" in layer_ids:
        from .map_scene import ratio
        x, y = ratio(scene.get("canvas", "wide"))
        return y / x
    return .5


# ---------------------------------------------------------------------------
# The shared geometry (mirrored line for line in web/render-painting.js)
# ---------------------------------------------------------------------------

def _mix(h: int) -> int:
    h &= M32
    h ^= h >> 16
    h = (h * 0x7FEB352D) & M32
    h ^= h >> 15
    h = (h * 0x846CA68B) & M32
    h ^= h >> 16
    return h


def rand(seed: int, index: int, stream: int) -> float:
    """A float in [0, 1) that depends only on its three whole numbers."""
    return _mix(_mix(_mix(seed) ^ ((index * 0x9E3779B1) & M32)) ^ ((stream * 0x85EBCA6B) & M32)) / 4294967296.0


def _walk(points, ratio, step, limit):
    """Evenly spaced positions along a stroke.

    Yields ``(x, y, pressure, ux, uy, s)``: a position as sheet fractions, the
    pressure there, the direction of travel in sheet-width units and the
    distance travelled. The first position is the first point.
    """
    xs = [p[0] / 100 for p in points]
    ys = [p[1] / 100 for p in points]
    ps = [p[2] for p in points]
    ux, uy = 1.0, 0.0
    for i in range(1, len(points)):
        dx = xs[i] - xs[i - 1]
        dy = (ys[i] - ys[i - 1]) * ratio
        length = math.sqrt(dx * dx + dy * dy)
        if length > 0:
            ux, uy = dx / length, dy / length
            break
    out = [(xs[0], ys[0], ps[0], ux, uy, 0.0)]
    travelled, carry = 0.0, 0.0
    for i in range(1, len(points)):
        if len(out) >= limit:
            break
        ax, ay, pa = xs[i - 1], ys[i - 1], ps[i - 1]
        bx, by, pb = xs[i], ys[i], ps[i]
        dx = bx - ax
        dy = (by - ay) * ratio
        length = math.sqrt(dx * dx + dy * dy)
        if length <= 0:
            continue
        ux, uy = dx / length, dy / length
        at = step - carry
        while at <= length and len(out) < limit:
            f = at / length
            out.append((ax + (bx - ax) * f, ay + (by - ay) * f, pa + (pb - pa) * f, ux, uy, travelled + at))
            at += step
        carry = length - (at - step)
        travelled += length
    return out


def _size_factor(mode, pressure, floor):
    return floor + (1 - floor) * pressure if mode in ("both", "size") else 1.0


def _alpha_factor(mode, pressure):
    return pressure if mode in ("both", "opacity") else 1.0


def dabs(stroke, ratio) -> List[Tuple[float, float, float, float]]:
    """A brush or eraser stroke as ``(x, y, diameter, alpha)`` dabs.

    ``x`` and ``y`` are sheet fractions; ``diameter`` is a fraction of the
    sheet's width.
    """
    base = stroke["size"] / 100
    step = max(base * DAB_SPACING, MIN_STEP)
    mode = stroke["pressure"]
    return [(x, y, base * _size_factor(mode, p, MIN_PRESSURE_SIZE), stroke["opacity"] * _alpha_factor(mode, p))
            for x, y, p, _, _, _ in _walk(stroke["points"], ratio, step, MAX_DABS)]


def _length(points, ratio):
    total = 0.0
    for i in range(1, len(points)):
        dx = points[i][0] / 100 - points[i - 1][0] / 100
        dy = (points[i][1] / 100 - points[i - 1][1] / 100) * ratio
        total += math.sqrt(dx * dx + dy * dy)
    return total


def scatter(stroke, ratio) -> List[Dict[str, Any]]:
    """A stamp stroke's instances, reproducible from its seed, in drawing order.

    Each is ``{x, y, kind, variant, mirror, size, snow, alpha}``: position as
    sheet fractions, a base stamp kind, which of the four drawings, whether it
    is mirrored, its size as a fraction of sheet width and its snow cap.
    Instances are drawn top to bottom, so nearer stamps overlap farther ones
    as they do on the Illustrated map. A stroke with rotation gives each an
    ``angle`` (degrees, clockwise) and one with colour variation a ``shade``
    and a ``warmth`` (:func:`vary_sprite`).
    """
    kind = stroke["stamp"]
    size = stroke["size"] / 100
    step = max(size * stroke["spacing"], MIN_STEP)
    mode, seed, jitter = stroke["pressure"], stroke["seed"], stroke["jitter"]
    total = _length(stroke["points"], ratio) if kind == "range" else 0.0
    placed = []
    for index, (x, y, p, ux, uy, s) in enumerate(_walk(stroke["points"], ratio, step, MAX_STAMPS)):
        r_perp, r_along, r_scale = rand(seed, index, 0), rand(seed, index, 1), rand(seed, index, 2)
        r_variant, r_mirror, r_kind = rand(seed, index, 3), rand(seed, index, 4), rand(seed, index, 5)
        scale = (1 + (r_scale * 2 - 1) * stroke["scale_jitter"]) * _size_factor(mode, p, MIN_PRESSURE_STAMP)
        perp = (r_perp * 2 - 1) * jitter * size
        along = (r_along - .5) * step * min(1.0, jitter)
        base, snow = kind, stroke["snow"]
        if kind == "forest":
            base = "pine" if r_kind < .45 else "broadleaf"
        elif kind == "range":
            t = s / total if total > 0 else .5
            scale *= .55 + .45 * (4 * t * (1 - t))
            if r_kind < .28:
                # Foothills along either flank of the spine.
                side = -1.0 if r_mirror < .5 else 1.0
                base, scale = "hill", scale * .5
                perp = side * (.45 + .35 * r_perp) * size
            else:
                base = "mountain"
                snow = snow if scale >= .9 else max(0, snow - 1)
        if base != "mountain":
            snow = 0
        nx, ny = -uy, ux
        placed.append({
            "x": x + nx * perp + ux * along, "y": y + (ny * perp + uy * along) / ratio,
            "kind": base, "variant": int(r_variant * 4) % 4, "mirror": r_mirror < .5,
            "size": size * scale, "snow": snow,
            "alpha": stroke["opacity"] * _alpha_factor(mode, p), "i": index,
        })
        if kind == ART_STAMP:
            placed[-1]["asset"] = stroke["asset"]
        turn, colour = stroke.get("rotate_jitter", 0.0), stroke.get("color_jitter", 0.0)
        if turn > 0:
            placed[-1]["angle"] = (rand(seed, index, 6) * 2 - 1) * turn
        if colour > 0:
            placed[-1]["shade"] = 1 + (rand(seed, index, 7) * 2 - 1) * colour * SHADE_RANGE
            placed[-1]["warmth"] = (rand(seed, index, 8) * 2 - 1) * colour * WARMTH_RANGE
    placed.sort(key=lambda item: (item["y"], item["x"], item["i"]))
    return placed


def _grain(xs, ys, ratio):
    """Paper grain in [0, 1) at sheet fractions, the same at every size."""
    gx = xs * GRAIN_CELLS
    gy = ys * ratio * GRAIN_CELLS
    ix, iy = np.floor(gx), np.floor(gy)
    fx, fy = gx - ix, gy - iy
    wx, wy = fx * fx * (3 - 2 * fx), fy * fy * (3 - 2 * fy)
    ix, iy = ix.astype(np.int64), iy.astype(np.int64)

    def lattice(a, b):
        h = (a & M32) ^ 0x68E31DA4
        h = _mix_array(h)
        h = _mix_array(h ^ ((b * 0x1B56C4E9) & M32))
        return h / 4294967296.0

    n00, n10 = lattice(ix, iy), lattice(ix + 1, iy)
    n01, n11 = lattice(ix, iy + 1), lattice(ix + 1, iy + 1)
    top = n00 + (n10 - n00) * wx
    bottom = n01 + (n11 - n01) * wx
    return top + (bottom - top) * wy


def _mix_array(h):
    h = np.asarray(h, dtype=np.uint64) & M32
    h ^= h >> 16
    h = (h * 0x7FEB352D) & M32
    h ^= h >> 15
    h = (h * 0x846CA68B) & M32
    h ^= h >> 16
    return h.astype(np.int64)


# ---------------------------------------------------------------------------
# Rasterising
# ---------------------------------------------------------------------------

def _hex(color):
    return tuple(int(color[i:i + 2], 16) for i in (1, 3, 5))


def paint_stroke(pixels: np.ndarray, stroke, width: int, height: int, ratio: float,
                 origin=(0, 0), dab_list=None) -> None:
    """Lay one brush or eraser stroke into an RGBA uint8 array, in place.

    ``pixels`` covers the sheet from ``origin`` (absolute sheet pixels), so a
    tile draws exactly the pixels the whole sheet would have there. Pixels the
    stroke does not reach are left byte for byte as they were.
    """
    ox, oy = origin
    rows, cols = pixels.shape[:2]
    dab_list = dabs(stroke, ratio) if dab_list is None else dab_list
    boxes = []
    for x, y, diameter, alpha in dab_list:
        cx, cy = x * width, y * height
        r = max(diameter * width / 2, .5)
        feather = max((1 - stroke["hardness"]) * r, 1.0)
        x0 = max(math.floor(cx - r - 1) - ox, 0)
        x1 = min(math.ceil(cx + r + 1) - ox, cols)
        y0 = max(math.floor(cy - r - 1) - oy, 0)
        y1 = min(math.ceil(cy + r + 1) - oy, rows)
        if x1 > x0 and y1 > y0 and alpha > 0:
            boxes.append((x0, x1, y0, y1, cx, cy, r, feather, alpha))
    if not boxes:
        return
    bx0, bx1 = min(b[0] for b in boxes), max(b[1] for b in boxes)
    by0, by1 = min(b[2] for b in boxes), max(b[3] for b in boxes)
    cover = np.zeros((by1 - by0, bx1 - bx0), dtype=np.float64)
    for x0, x1, y0, y1, cx, cy, r, feather, alpha in boxes:
        px = np.arange(x0, x1, dtype=np.float64) + ox + .5 - cx
        py = np.arange(y0, y1, dtype=np.float64) + oy + .5 - cy
        d = np.sqrt(px[None, :] * px[None, :] + py[:, None] * py[:, None])
        s = np.clip((r - d) / feather, 0.0, 1.0)
        value = s * s * (3 - 2 * s) * alpha
        view = cover[y0 - by0:y1 - by0, x0 - bx0:x1 - bx0]
        np.maximum(view, value, out=view)
    if stroke["grain"] > 0:
        xs = (np.arange(bx0, bx1, dtype=np.float64) + ox + .5) / width
        ys = (np.arange(by0, by1, dtype=np.float64) + oy + .5) / height
        cover = cover * (1 - stroke["grain"] * _grain(xs[None, :], ys[:, None], ratio))
    touched = cover > 0
    if not touched.any():
        return
    region = pixels[by0:by1, bx0:bx1]
    a = cover[touched]
    dst = region[touched].astype(np.float64)
    ad = dst[:, 3] / 255
    if stroke["tool"] == "erase":
        dst[:, 3] = np.floor(ad * (1 - a) * 255 + .5)
    else:
        color = np.array(_hex(stroke["color"]), dtype=np.float64)
        out_a = a + ad * (1 - a)
        rgb = (color[None, :] * a[:, None] + dst[:, :3] * ad[:, None] * (1 - a)[:, None]) / out_a[:, None]
        dst[:, :3] = np.floor(rgb + .5)
        dst[:, 3] = np.floor(out_a * 255 + .5)
    region[touched] = dst.astype(np.uint8)


def stamp_art(plan=None, style=None):
    """The Illustrated artwork painted stamps are drawn from, in the colours
    the sheet's look gives it (the Illustrated look's own when no plan), in
    the sheet's stamp style unless ``style`` names one."""
    from . import map_illustration, map_painted_stamps
    if (style or map_painted_stamps.style_of(plan)) == "painted":
        return map_painted_stamps.PaintedStamps(STAMP_SEED, map_painted_stamps.painted_colours(plan))
    colours = map_illustration.look_colours(plan) if plan is not None else None
    return map_illustration.Stamps(STAMP_SEED, colours)


def _painted_art(art, plan, cache):
    """The painted set, for the subjects only it draws: the sheet's own art
    when that is painted, else one kept beside it in ``cache``."""
    if getattr(art, "painted", False):
        return art
    if "painting_painted_art" not in cache:
        cache["painting_painted_art"] = stamp_art(plan, "painted")
    return cache["painting_painted_art"]


def _half_up(value: float) -> int:
    """Rounded half up, as the browser's ``Math.round``: Python's ``round``
    takes 4.5 to 4 and the browser takes it to 5."""
    return int(math.floor(value + .5))


def _art_sprite(reader, instance, px, cache):
    """An artwork stamp: the author's picture at its drawn width, centred.
    The width is rounded first and the height follows it, as in the browser."""
    key = (instance["asset"], _half_up(px), instance["mirror"])
    if key not in cache:
        from PIL import ImageOps
        source = reader(instance["asset"], px)
        w = max(1, _half_up(px))
        h = max(1, _half_up(source.height * (w / source.width)))
        sprite = source.resize((w, h), Image.Resampling.LANCZOS)
        if instance["mirror"]:
            sprite = ImageOps.mirror(sprite)
        cache[key] = (sprite, w // 2, h // 2)
    return cache[key]


def stamp_sprite(art, instance, width: int, reader=None, sprites=None, painted=None, sea="drawn"):
    """The Illustrated drawing for one instance at its size on this sheet,
    or the author's artwork for an artwork stamp (drawn through ``reader``).
    ``painted`` draws the subjects only the painted set has (``art`` itself
    when it is the painted set); ``sea`` is the stamp style sea ornaments
    are drawn in."""
    from . import map_illustration
    px = instance["size"] * width
    if px > STAMP_SNAP_PX:
        px = STAMP_SNAP_PX * 1.02 ** round(math.log(px / STAMP_SNAP_PX) / math.log(1.02))
    if instance["kind"] == ART_STAMP:
        return _art_sprite(reader, instance, max(px, map_illustration.MIN_RELIEF_PX), {} if sprites is None else sprites)
    kind, variant, mirror = instance["kind"], instance["variant"], instance["mirror"]
    if kind in SEA_STAMPS:
        from . import sea_ornaments
        return sea_ornaments.sprite(kind, variant, max(_half_up(px), map_illustration.MIN_RELIEF_PX), mirror, sea)
    if kind in PAINTED_STAMPS:
        painted = painted or art
        if kind in PAINTED_TREE_STAMPS:
            return painted.tree(PAINTED_TREE_STAMPS[kind], variant, max(_half_up(px), map_illustration.MIN_TREE_PX), mirror)
        size = max(_half_up(px), map_illustration.MIN_RELIEF_PX)
        return painted.dune(variant, size, mirror) if kind == "dune" else painted.place(kind, variant, size, mirror)
    if kind in TREE_STAMPS:
        return art.tree(TREE_STAMPS[kind], variant, max(_half_up(px), map_illustration.MIN_TREE_PX), mirror)
    size = max(_half_up(px), map_illustration.MIN_RELIEF_PX)
    if kind == "mountain":
        return art.mountain(variant, size, instance["snow"], mirror)
    if kind == "hill":
        return art.hill(variant, size, mirror)
    return art.volcano(variant, size, mirror)


def variation_key(instance) -> Tuple[int, float, float]:
    """The turn and colour an instance is drawn with: whole degrees and
    fiftieths, so stamps that differ by less share one drawing."""
    return (_half_up(instance.get("angle", 0.0)), _half_up(instance.get("shade", 1.0) * 50) / 50,
            _half_up(instance.get("warmth", 0.0) * 50) / 50)


def vary_sprite(pixels: np.ndarray, ax: int, ay: int, key: Tuple[int, float, float]
                ) -> Tuple[np.ndarray, int, int]:
    """A stamp's straight-alpha RGBA pixels shaded, warmed and turned about
    its anchor, as ``web/render-painting.js`` ``varySprite`` does it: the
    colour first (red and blue scaled by the shade and the warmth, green by
    the shade), then the turn, sampled bilinearly in premultiplied colour
    from the whole-degree angle. Returns the pixels and their new anchor."""
    degrees, shade, warmth = key
    out = pixels.astype(np.float64)
    if shade != 1 or warmth != 0:
        gains = np.array([shade * (1 + warmth), shade, shade * (1 - warmth)])
        out[..., :3] = np.clip(np.floor(out[..., :3] * gains + .5), 0, 255)
    if not degrees:
        return out.astype(np.uint8), ax, ay
    h, w = out.shape[:2]
    turn = math.radians(degrees)
    cos, sin = math.cos(turn), math.sin(turn)
    corners = [(x - ax, y - ay) for x in (0, w) for y in (0, h)]
    xs = [x * cos - y * sin for x, y in corners]
    ys = [x * sin + y * cos for x, y in corners]
    left, top = math.floor(min(xs)), math.floor(min(ys))
    nw, nh = math.ceil(max(xs)) - left, math.ceil(max(ys)) - top
    premultiplied = out.copy()
    premultiplied[..., :3] *= premultiplied[..., 3:4] / 255
    gx, gy = np.meshgrid(np.arange(nw) + left + .5, np.arange(nh) + top + .5)
    # Back from each new pixel's centre into the stamp, in its pixel grid.
    sx = gx * cos + gy * sin + ax - .5
    sy = -gx * sin + gy * cos + ay - .5
    x0, y0 = np.floor(sx), np.floor(sy)
    fx, fy = (sx - x0)[..., None], (sy - y0)[..., None]
    x0, y0 = x0.astype(int), y0.astype(int)

    def at(xi, yi):
        inside = ((xi >= 0) & (xi < w) & (yi >= 0) & (yi < h))[..., None]
        return np.where(inside, premultiplied[np.clip(yi, 0, h - 1), np.clip(xi, 0, w - 1)], 0.0)
    value = (at(x0, y0) * (1 - fx) * (1 - fy) + at(x0 + 1, y0) * fx * (1 - fy)
             + at(x0, y0 + 1) * (1 - fx) * fy + at(x0 + 1, y0 + 1) * fx * fy)
    alpha = value[..., 3:4]
    rgb = np.where(alpha > 0, value[..., :3] * 255 / np.maximum(alpha, 1e-9), 0.0)
    turned = np.concatenate([np.floor(rgb + .5), np.floor(alpha + .5)], axis=-1)
    return np.clip(turned, 0, 255).astype(np.uint8), -left, -top


def _stamp_reach(instance, width):
    return instance["size"] * width * 1.9 + 4


def paint_stamps(image: Image.Image, instances, width: int, height: int, art, origin=(0, 0),
                 reader=None, sprites=None, painted=None, sea="drawn") -> None:
    """Draw scattered stamps onto a PIL RGBA image covering the sheet from ``origin``.

    ``reader`` draws the sheet's artwork (``map_art.ArtReader``) for artwork
    stamps; ``sprites`` keeps their resized pictures between tiles.
    """
    ox, oy = origin
    varied: Dict[Any, Tuple[Any, ...]] = {}
    for instance in instances:
        cx, cy = instance["x"] * width, instance["y"] * height
        reach = _stamp_reach(instance, width)
        if cx + reach < ox or cx - reach > ox + image.width or cy + reach < oy or cy - reach > oy + image.height:
            continue
        sprite, ax, ay = stamp_sprite(art, instance, width, reader, sprites, painted, sea)
        key = variation_key(instance)
        if key != (0, 1.0, 0.0):
            # A turned or tinted stamp, drawn once for every stamp that shares it.
            held = (id(sprite), key)
            if held not in varied:
                pixels, nax, nay = vary_sprite(np.asarray(sprite.convert("RGBA")), ax, ay, key)
                varied[held] = (Image.fromarray(pixels, "RGBA"), nax, nay, sprite)
            sprite, ax, ay = varied[held][:3]
        if instance["alpha"] < 1:
            sprite = sprite.copy()
            sprite.putalpha(sprite.getchannel("A").point(lambda a, k=instance["alpha"]: int(a * k + .5)))
        left = int(math.floor(cx + .5)) - ax - ox
        top = int(math.floor(cy + .5)) - ay - oy
        x0, y0 = max(left, 0), max(top, 0)
        x1, y1 = min(left + sprite.width, image.width), min(top + sprite.height, image.height)
        if x1 <= x0 or y1 <= y0:
            continue
        image.alpha_composite(sprite.crop((x0 - left, y0 - top, x1 - left, y1 - top)), dest=(x0, y0))


def draw_layer(image: Image.Image, window, layer_id: str, cache: Dict[str, Any]) -> Image.Image:
    """Lay a drawing layer's painting onto its (still empty) picture.

    Called by ``map_objects.render_objects`` before the layer's stamps and
    shapes. Returns the image to keep drawing on.
    """
    appearance = window.plan["appearance"]
    strokes = layer_strokes(appearance, layer_id)
    if not strokes:
        return image
    width, height = (window.plan["resolution"][k] for k in ("width", "height"))
    # A closer map's sheet (world/closer_sheet.py) is as tall as its frame.
    ratio = window.plan.get("sheet_ratio") or sheet_ratio(appearance, window.plan.get("layer_ids") or [])
    shapes = cache.setdefault("painting_shapes", {})
    if "painting_art" not in cache:
        cache["painting_art"] = stamp_art(window.plan)
    art = cache["painting_art"]
    reader = cache.get("map_art_reader")
    if reader is None and any(stroke.get("stamp") == ART_STAMP for stroke in strokes):
        import os
        from .map_art import ArtReader
        folder = window.plan.get("world_dir")
        reader = cache["map_art_reader"] = ArtReader(appearance.get("assets", []),
                                                     os.path.join(folder, "map_documents") if folder else None)
    sprites = cache.setdefault("painting_art_sprites", {})
    pixels = None
    for stroke in strokes:
        key = stroke["id"]
        if key not in shapes:
            shapes[key] = scatter(stroke, ratio) if stroke["tool"] == "stamp" else dabs(stroke, ratio)
        if stroke["tool"] == "stamp":
            if pixels is not None:
                image = Image.fromarray(pixels, "RGBA")
                pixels = None
            painted = _painted_art(art, window.plan, cache) if stroke["stamp"] in PAINTED_STAMPS else None
            from .map_painted_stamps import style_of
            paint_stamps(image, shapes[key], width, height, art, window.origin, reader, sprites, painted,
                         style_of(window.plan))
        else:
            if pixels is None:
                pixels = np.array(image)
            paint_stroke(pixels, stroke, width, height, ratio, window.origin, shapes[key])
    return Image.fromarray(pixels, "RGBA") if pixels is not None else image


def layer_picture(appearance, layer_id, width: int, height: int, layer_ids=(), folder=None) -> Optional[str]:
    """A drawing layer's painting as a PNG data URL at ``width`` × ``height``,
    for the objects SVG; None when the layer has no paint.

    ``appearance`` is a render manifest's, which names the sheet's resolved
    look (``map_style``), so painted stamps take the same colours here.
    """
    if not layer_strokes(appearance, layer_id):
        return None
    import base64
    import io
    from types import SimpleNamespace
    plan = {"appearance": appearance, "resolution": {"width": width, "height": height},
            "layer_ids": list(layer_ids), "map_style": appearance.get("map_style")}
    cache: Dict[str, Any] = {}
    if folder:
        from .map_art import ArtReader
        cache["map_art_reader"] = ArtReader(appearance.get("assets", []), folder)
    image = draw_layer(Image.new("RGBA", (width, height)), SimpleNamespace(plan=plan, size=(width, height), origin=(0, 0)),
                       layer_id, cache)
    buffer = io.BytesIO()
    image.save(buffer, format="PNG", compress_level=6)
    return "data:image/png;base64," + base64.b64encode(buffer.getvalue()).decode("ascii")


# ---------------------------------------------------------------------------
# The browser's stamp sheet
# ---------------------------------------------------------------------------

#: Reference sizes of the browser's copies: trees by height, glyphs by width.
SHEET_TREE_PX = 40
SHEET_RELIEF_PX = 64
SHEET_SEA_PX = 80

_SHEETS: Dict[str, Dict[str, Any]] = {}


def stamp_catalog() -> Dict[str, Any]:
    """The painting tools' stamps, defaults and limits, without the sheet.

    Render Studio's catalogue carries this. The editor asks for the sheet of
    the look it paints in (``GET /api/render-studio?painting_look=``) the
    first time a stamp is shown, so opening Render Studio no longer waits
    some five seconds while every stamp is painted in a look it may not use.
    """
    return {"stamps": list(STAMPS), "defaults": STAMP_DEFAULTS, "look": None, "stamp_style": "drawn",
            "limits": {"strokes": MAX_STROKES, "stroke_points": MAX_STROKE_POINTS,
                       "points": MAX_POINTS, "dabs": MAX_DABS, "stamps": MAX_STAMPS}}


def stamp_sheet(map_style: Optional[str] = None, custom_ramp=None, stamp_style: Optional[str] = None) -> Dict[str, Any]:
    """Every painting stamp as a small PNG, for the editor's live preview.

    The export draws each stamp afresh at its real size; these copies only
    let the canvas show the stroke while it is being painted. With no look
    given they are the Illustrated look's; given one (and the author's own
    colours by height, if any), they are drawn in that look's colours, as
    the export will draw them.
    """
    import json
    key = json.dumps([map_style, custom_ramp, stamp_style], sort_keys=True)
    if key in _SHEETS:
        return _SHEETS[key]
    import base64
    import io
    look = None if map_style is None else {"map_style": map_style, "appearance": {"custom_ramp": custom_ramp}}
    art = stamp_art(look, stamp_style or "drawn")
    painted = _painted_art(art, look, {})

    def encode(sprite, ax, ay, reference):
        buffer = io.BytesIO()
        sprite.save(buffer, format="PNG", optimize=True)
        return {"src": "data:image/png;base64," + base64.b64encode(buffer.getvalue()).decode("ascii"),
                "width": sprite.width, "height": sprite.height, "ax": ax, "ay": ay, "reference": reference}

    sheet = {}
    for name, index in TREE_STAMPS.items():
        sheet[name] = [encode(*art.tree(index, v, SHEET_TREE_PX, False), SHEET_TREE_PX) for v in range(4)]
    sheet["hill"] = [encode(*art.hill(v, SHEET_RELIEF_PX, False), SHEET_RELIEF_PX) for v in range(4)]
    sheet["volcano"] = [encode(*art.volcano(v, SHEET_RELIEF_PX, False), SHEET_RELIEF_PX) for v in range(4)]
    for snow in range(4):
        sheet[f"mountain-{snow}"] = [encode(*art.mountain(v, SHEET_RELIEF_PX, snow, False), SHEET_RELIEF_PX)
                                     for v in range(4)]
    for name, index in PAINTED_TREE_STAMPS.items():
        sheet[name] = [encode(*painted.tree(index, v, SHEET_TREE_PX, False), SHEET_TREE_PX) for v in range(4)]
    sheet["dune"] = [encode(*painted.dune(v, SHEET_RELIEF_PX, False), SHEET_RELIEF_PX) for v in range(4)]
    for name in PLACE_STAMPS:
        sheet[name] = [encode(*painted.place(name, v, SHEET_RELIEF_PX, False), SHEET_RELIEF_PX) for v in range(4)]
    from . import sea_ornaments
    for name in SEA_STAMPS:
        sheet[name] = [encode(*sea_ornaments.sprite(name, v, SHEET_SEA_PX, False, stamp_style or "drawn"),
                              SHEET_SEA_PX) for v in range(4)]
    if len(_SHEETS) >= 32:
        _SHEETS.clear()
    _SHEETS[key] = {"stamps": list(STAMPS), "defaults": STAMP_DEFAULTS, "sprites": sheet,
                    "look": map_style, "stamp_style": stamp_style or "drawn", "limits": {"strokes": MAX_STROKES, "stroke_points": MAX_STROKE_POINTS,
                                                  "points": MAX_POINTS, "dabs": MAX_DABS, "stamps": MAX_STAMPS}}
    return _SHEETS[key]
