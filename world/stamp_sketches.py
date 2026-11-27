"""Stamps an author sketches in CartoVox: map symbols drawn on a small grid.

"a lightweight in-app vector/ink stamp pad where cartographers can draw or
tweak a custom mountain peak, pagoda, standing stone, monolith, or airship
icon, set its baseline anchor + tint/ink rules, preview it live on their
map, and save it directly into a Symbol Pack" (UI-UX follow-up 5.2).

A sketch is a handful of paths on a square grid (16 to 48 cells a side),
each a list of points, open or closed, filled and stroked in the sketch's
ink or its fill colour; a left-right mirror; an anchor, the point that
stands on the map (a peak's foot, a tower's base); and a tint rule:

* ``look`` -- the stamp takes the colour of the map it is drawn on, as a
  pack picture named ``_tint`` does (``symbol_packs.tinted``): the ink is
  drawn near black and the fill pale, so the look's hue lands on both and
  the ink stays darker than the fill;
* ``fixed`` -- the stamp keeps its own ink and fill colours on every look.

A saved sketch is an ordinary picture in one of the author's symbol packs
(world/symbol_packs.py), drawn here from its paths, with the sketch itself
kept on the picture's record so it opens again for editing and travels in
a style pack (world/style_packs.py). So it is used wherever pack pictures
are: the World map's symbols and Render Studio's mountains and forests.
"""
from __future__ import annotations

import io
import math
import re
from typing import Any, Dict, List, Mapping, Optional, Tuple

from PIL import Image, ImageDraw

from .ui_text import Text

GRIDS = (16, 24, 32, 48)
MAX_PATHS = 64
MAX_POINTS = 256
WIDTH_RANGE = (0.25, 6.0)
PAINTS = ("ink", "fill", "none")
TINTS = ("look", "fixed")
MIRRORS = ("none", "vertical")
#: The picture a sketch is kept as, and drawn at before it is reduced.
PICTURE_SIDE = 256
SUPERSAMPLE = 4
#: The inks a ``look`` stamp is drawn in: dark and pale greys the map's hue
#: is laid over at their own lightness.
LOOK_INK = "#262626"
LOOK_FILL = "#d9d9d9"
_COLOUR = re.compile(r"#[0-9a-fA-F]{6}")


def _number(value: Any, low: float, high: float, message: Text) -> float:
    if (isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value)
            or not low <= float(value) <= high):
        raise ValueError(message)
    return float(value)


def _colour(value: Any) -> str:
    if not isinstance(value, str) or not _COLOUR.fullmatch(value):
        raise ValueError(Text("Each colour is six hexadecimal digits, like #3a7bd5"))
    return value.lower()


def clean_sketch(value: Any) -> Dict[str, Any]:
    """A sketch as it is kept, every field checked."""
    from .symbol_packs import KINDS
    if not isinstance(value, Mapping):
        raise ValueError(Text("A sketch is a record of paths on a grid"))
    grid = value.get("grid", 32)
    if grid not in GRIDS or isinstance(grid, bool):
        raise ValueError(Text("A sketch's grid is 16, 24, 32 or 48 cells a side"))
    paths = value.get("paths")
    if not isinstance(paths, list) or not 1 <= len(paths) <= MAX_PATHS:
        raise ValueError(Text("A sketch has 1 to {count} paths", count=MAX_PATHS))
    clean_paths: List[Dict[str, Any]] = []
    for path in paths:
        if not isinstance(path, Mapping):
            raise ValueError(Text("A sketch is a record of paths on a grid"))
        points = path.get("points")
        if not isinstance(points, list) or not 2 <= len(points) <= MAX_POINTS:
            raise ValueError(Text("A path has 2 to {count} points", count=MAX_POINTS))
        clean_points = []
        for point in points:
            if not isinstance(point, (list, tuple)) or len(point) != 2:
                raise ValueError(Text("A point is two numbers on the grid"))
            on_grid = Text("Every point lies on the sketch's grid")
            clean_points.append([round(_number(point[0], 0, grid, on_grid), 2),
                                 round(_number(point[1], 0, grid, on_grid), 2)])
        closed = bool(path.get("closed"))
        fill = path.get("fill", "none")
        stroke = path.get("stroke", "ink")
        if fill not in PAINTS or stroke not in PAINTS:
            raise ValueError(Text("A path is painted in the ink, the fill or nothing"))
        if fill != "none" and (not closed or len(clean_points) < 3):
            fill = "none"
        if fill == "none" and stroke == "none":
            raise ValueError(Text("Every path needs a fill or a line"))
        clean_paths.append({"points": clean_points, "closed": closed, "fill": fill, "stroke": stroke,
                            "width": round(_number(path.get("width", 1.0), *WIDTH_RANGE,
                                                  Text("A line width lies between 0.25 and 6")), 2)})
    anchor = value.get("anchor", [grid / 2, grid])
    if not isinstance(anchor, (list, tuple)) or len(anchor) != 2:
        raise ValueError(Text("The anchor is a point on the grid"))
    mirror = value.get("mirror", "none")
    tint = value.get("tint", "look")
    kind = value.get("kind", "symbols")
    if mirror not in MIRRORS:
        raise ValueError(Text("A sketch is mirrored left to right or not at all"))
    if tint not in TINTS:
        raise ValueError(Text("A stamp follows the map look or keeps its own colours"))
    if kind not in KINDS:
        raise ValueError(Text("Unknown symbol kind"))
    return {
        "grid": int(grid), "paths": clean_paths,
        "anchor": [round(_number(anchor[0], 0, grid, Text("The anchor is a point on the grid")), 2),
                   round(_number(anchor[1], 0, grid, Text("The anchor is a point on the grid")), 2)],
        "mirror": mirror, "tint": tint, "kind": kind,
        "ink": _colour(value.get("ink", "#2b241c")), "fill": _colour(value.get("fill", "#efe6d2")),
        "name": " ".join(str(value.get("name") or "").split())[:60] or "Sketch",
        "group": re.sub(r"[^a-z0-9 _-]+", "", str(value.get("group") or "").lower())[:40].strip(),
    }


def _all_paths(sketch: Mapping[str, Any]) -> List[Dict[str, Any]]:
    """The sketch's paths, and their mirror images when it is mirrored."""
    paths = [dict(path) for path in sketch["paths"]]
    if sketch["mirror"] == "vertical":
        grid = sketch["grid"]
        paths += [{**path, "points": [[grid - x, y] for x, y in path["points"]]} for path in sketch["paths"]]
    return paths


def _inks(sketch: Mapping[str, Any]) -> Dict[str, str]:
    if sketch["tint"] == "look":
        return {"ink": LOOK_INK, "fill": LOOK_FILL}
    return {"ink": sketch["ink"], "fill": sketch["fill"]}


def draw(sketch: Mapping[str, Any], side: int = PICTURE_SIDE) -> Image.Image:
    """The sketch as a square RGBA picture ``side`` pixels across, fills
    first and lines over them, drawn large and reduced so its edges are soft."""
    from PIL import ImageColor
    big = side * SUPERSAMPLE
    scale = big / sketch["grid"]
    image = Image.new("RGBA", (big, big), (0, 0, 0, 0))
    pen = ImageDraw.Draw(image)
    inks = {key: ImageColor.getrgb(value) + (255,) for key, value in _inks(sketch).items()}
    paths = _all_paths(sketch)
    for path in paths:
        if path["fill"] != "none":
            pen.polygon([(x * scale, y * scale) for x, y in path["points"]], fill=inks[path["fill"]])
    for path in paths:
        if path["stroke"] == "none":
            continue
        points = [(x * scale, y * scale) for x, y in path["points"]]
        if path["closed"]:
            points.append(points[0])
        width = max(1, round(path["width"] * scale / 4))
        colour = inks[path["stroke"]]
        pen.line(points, fill=colour, width=width, joint="curve")
        # Round ends, as a pen leaves them.
        for x, y in (points[0], points[-1]) if not path["closed"] else ():
            radius = width / 2
            pen.ellipse((x - radius, y - radius, x + radius, y + radius), fill=colour)
    return image.resize((side, side), Image.Resampling.LANCZOS)


def picture(sketch: Mapping[str, Any]) -> Tuple[Image.Image, float, float]:
    """``(picture trimmed to what is drawn, anchor_x, anchor_y)``: the anchor
    as a share of the trimmed picture, as a pack picture's record keeps it."""
    image = draw(sketch)
    box = image.getchannel("A").point(lambda value: 255 if value > 8 else 0).getbbox()
    if box is None:
        raise ValueError(Text("The sketch draws nothing"))
    left, top, right, bottom = box
    scale = PICTURE_SIDE / sketch["grid"]
    ax, ay = sketch["anchor"][0] * scale, sketch["anchor"][1] * scale
    anchor_x = max(-0.5, min(1.5, (ax - left) / max(1, right - left)))
    anchor_y = max(-0.5, min(1.5, (ay - top) / max(1, bottom - top)))
    return image.crop(box), round(anchor_x, 4), round(anchor_y, 4)


def record(sketch: Mapping[str, Any], image: Image.Image, anchor_x: float, anchor_y: float) -> Dict[str, Any]:
    """The pack record a saved sketch is kept under."""
    look = sketch["tint"] == "look"
    out = {"kind": sketch["kind"], "group": sketch["group"], "name": sketch["name"], "tint": look,
           "w": image.width, "h": image.height, "anchor_x": anchor_x, "anchor_y": anchor_y,
           "sketch": dict(sketch)}
    if look:
        out["draw_mode"] = "sample_color"
    return out


def png(image: Image.Image) -> bytes:
    out = io.BytesIO()
    image.save(out, format="PNG", optimize=False, compress_level=6)
    return out.getvalue()


# ---------------------------------------------------------------------------
# Starting points: shapes to edit rather than a blank grid
# ---------------------------------------------------------------------------

def _shape(name, kind, paths, anchor, mirror="none"):
    return clean_sketch({"grid": 32, "name": name, "kind": kind, "paths": paths, "anchor": anchor,
                         "mirror": mirror, "tint": "look"})


TEMPLATES: Dict[str, Dict[str, Any]] = {
    "peak": _shape("Peak", "mountains", [
        {"points": [[3, 28], [13, 8], [16, 5], [19, 9], [29, 28]], "closed": True, "fill": "fill", "stroke": "ink", "width": 1.2},
        {"points": [[16, 5], [14, 14], [17, 20], [15, 28]], "closed": False, "fill": "none", "stroke": "ink", "width": 0.8},
        {"points": [[19, 9], [22, 15], [21, 18]], "closed": False, "fill": "none", "stroke": "ink", "width": 0.8},
    ], [16, 28]),
    "standing_stone": _shape("Standing stone", "symbols", [
        {"points": [[12, 29], [11, 10], [14, 4], [19, 5], [21, 11], [20, 29]], "closed": True, "fill": "fill", "stroke": "ink", "width": 1.2},
        {"points": [[8, 29], [24, 29]], "closed": False, "fill": "none", "stroke": "ink", "width": 1.0},
        {"points": [[15, 12], [17, 16], [15, 21]], "closed": False, "fill": "none", "stroke": "ink", "width": 0.7},
    ], [16, 29]),
    "tower": _shape("Tower", "towns", [
        {"points": [[12, 29], [12, 11], [20, 11], [20, 29]], "closed": True, "fill": "fill", "stroke": "ink", "width": 1.1},
        {"points": [[11, 11], [11, 7], [13, 7], [13, 9], [15, 9], [15, 7], [17, 7], [17, 9], [19, 9], [19, 7],
                    [21, 7], [21, 11]], "closed": False, "fill": "none", "stroke": "ink", "width": 1.1},
        {"points": [[15, 29], [15, 25], [17, 25], [17, 29]], "closed": False, "fill": "none", "stroke": "ink", "width": 1.0},
    ], [16, 29]),
    "pine": _shape("Pine", "trees", [
        {"points": [[16, 3], [24, 15], [20, 15], [26, 24], [6, 24], [12, 15], [8, 15]], "closed": True, "fill": "fill", "stroke": "ink", "width": 1.1},
        {"points": [[16, 24], [16, 29]], "closed": False, "fill": "none", "stroke": "ink", "width": 1.6},
    ], [16, 29]),
    "airship": _shape("Airship", "symbols", [
        {"points": [[4, 12], [8, 8], [16, 7], [24, 8], [28, 12], [24, 16], [16, 17], [8, 16]], "closed": True, "fill": "fill", "stroke": "ink", "width": 1.1},
        {"points": [[12, 20], [20, 20], [19, 23], [13, 23]], "closed": True, "fill": "ink", "stroke": "ink", "width": 0.8},
        {"points": [[13, 17], [13, 20]], "closed": False, "fill": "none", "stroke": "ink", "width": 0.6},
        {"points": [[19, 17], [19, 20]], "closed": False, "fill": "none", "stroke": "ink", "width": 0.6},
    ], [16, 23]),
}


def templates() -> List[Dict[str, Any]]:
    return [{"id": key, **value} for key, value in TEMPLATES.items()]


# ---------------------------------------------------------------------------
# Seeing a sketch on a map, and keeping it in a pack
# ---------------------------------------------------------------------------

def preview(sketch: Any, map_style: Optional[str] = None) -> bytes:
    """The stamp standing on a window of a real map in ``map_style`` (the
    Map look gallery's picture), at three sizes, tinted as the map would
    tint it; a PNG."""
    import os
    from .map_appearance import normalise_map_style
    from .symbol_packs import tint_colour, tinted
    sketch = clean_sketch(sketch)
    style = normalise_map_style(map_style)
    image, anchor_x, anchor_y = picture(sketch)
    if sketch["tint"] == "look":
        image = tinted(image, tint_colour(sketch["kind"], style))
    root = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "web", "assets", "map-looks")
    try:
        with Image.open(os.path.join(root, f"{style}.webp")) as found:
            ground = found.convert("RGBA").resize((480, 304), Image.Resampling.LANCZOS)
    except OSError:
        ground = Image.new("RGBA", (480, 304), (226, 218, 196, 255))
    # Three sizes standing on one baseline, so the anchor shows.
    baseline = 236
    for x, size in ((110, 54), (240, 92), (380, 140)):
        scale = size / max(1, image.width, image.height)
        stamp = image.resize((max(1, round(image.width * scale)), max(1, round(image.height * scale))),
                             Image.Resampling.LANCZOS)
        ground.alpha_composite(stamp, (round(x - anchor_x * stamp.width), round(baseline - anchor_y * stamp.height)))
    marks = ImageDraw.Draw(ground)
    marks.line([(40, baseline), (440, baseline)], fill=(200, 40, 40, 160), width=1)
    return png(ground.convert("RGB"))


def save(body: Mapping[str, Any], base: Optional[str] = None) -> Dict[str, Any]:
    """Keep a sketch in a pack: a new pack (``pack_name``), another picture
    in ``pack``, or in place of the sketch ``symbol`` in ``pack``."""
    from . import symbol_packs
    sketch = clean_sketch(body.get("sketch"))
    image, anchor_x, anchor_y = picture(sketch)
    entry = record(sketch, image, anchor_x, anchor_y)
    pack_id = body.get("pack") or None
    if pack_id is None:
        summary = symbol_packs.restore(body.get("pack_name") or "My sketches", [(entry, png(image))], base)
        return {"pack": summary, "symbol": "s0001", "sketch": sketch}
    summary, symbol = symbol_packs.put_picture(pack_id, entry, image, body.get("symbol") or None, base)
    return {"pack": summary, "symbol": symbol, "sketch": sketch}


def listing(base: Optional[str] = None) -> Dict[str, Any]:
    """Every sketched stamp in the author's packs, and the starting shapes."""
    from . import symbol_packs
    sketches = []
    for pack in symbol_packs.listing(base)["packs"]:
        try:
            manifest = symbol_packs.load(pack["id"], base)
        except (OSError, ValueError):
            continue
        for item in manifest["symbols"]:
            if isinstance(item.get("sketch"), dict):
                sketches.append({"pack": pack["id"], "pack_name": pack["name"], "id": item["id"],
                                 "name": item["name"], "kind": item["kind"], "sketch": item["sketch"]})
    return {"sketches": sketches, "templates": templates(), "packs": symbol_packs.listing(base)["packs"],
            "grids": list(GRIDS), "kinds": list(symbol_packs.KINDS)}
