"""A region world's region as one picture (docs/region-worlds.md, R5).

Travel draws its journeys on it and the tabletop lays it out as a campaign
table. The picture is the region viewer's own tiles (world/region_views.py)
put together at the zoom that gives the size asked for, cut to the region's
frame, and, with ``marks``, the region's peoples drawn over it
(world/region_peoples.py): its divisions' borders, its roads and tracks
ranked by width, and its places by kind, the towns and villages named.

Everything on it is geography the players may see: no secret, no note.
Nothing is written; pictures are kept a while in memory.
"""

from __future__ import annotations

import io
import math
import os
import threading
from collections import OrderedDict
from typing import Any, Dict, List, Mapping, Optional, Tuple

from .glyph_fallback import draw_text, text_bbox

#: The views a campaign table offers: the ground as the players would see
#: it on a map, never a hazard or a prospect.
PLAYER_VIEWS = ("natural_colour", "relief", "biomes", "vegetation_types")
SIZES = (1024, 2048, 4096)

_LOCK = threading.Lock()
_KEPT: "OrderedDict[tuple, bytes]" = OrderedDict()
_KEPT_BYTES = 64 * 1024 ** 2

#: How each kind of road and place is drawn, at a 2,048-pixel sheet.
ROAD_STYLE = {"main_road": ((122, 72, 40), 3.2), "road": ((140, 96, 60), 2.2),
              "track": ((150, 120, 90), 1.3)}
PLACE_STYLE = {"capital": ("square", 7.0), "city": ("square", 6.0), "town": ("square", 5.0),
               "village": ("circle", 3.6), "hamlet": ("circle", 2.0), "castle": ("triangle", 4.6)}
#: The most places, names and roads one sheet carries, the greatest first: a
#: disc world's thousands of villages would hide the ground under them.
MAX_PLACES, MAX_NAMES, MAX_ROADS = 400, 90, 2000
NAMED = {"capital": 17, "city": 16, "town": 15, "castle": 12, "village": 12}


def _zoom_for(info: Mapping[str, Any], size: int) -> int:
    """The tile zoom whose pyramid is at least ``size`` pixels across the
    frame's longer side, no deeper than the region's deepest."""
    tile = int(info["tile_size"])
    zoom = 0
    while tile * 2 ** zoom < size and zoom < int(info["max_level"]):
        zoom += 1
    return zoom


def compose(world_dir: str, rid: str, level: str, view: str, size: int):
    """The view's tiles at the zoom for ``size``, cut to the frame, as a PIL
    image the frame's shape with its longer side ``size`` pixels."""
    from PIL import Image
    from .region_views import describe, render_tile, tile_window
    info = describe(world_dir, rid, level)
    frame = info["frame"]
    width, height = int(frame["width"]), int(frame["height"])
    zoom = _zoom_for(info, size)
    window = tile_window(width, height, zoom, 0, 0)
    tile = int(info["tile_size"])
    across = int(math.ceil(width * window["scale"]))
    down = int(math.ceil(height * window["scale"]))
    canvas = Image.new("RGBA", (window["columns"] * tile, window["rows"] * tile), (0, 0, 0, 0))
    for y in range(window["rows"]):
        for x in range(window["columns"]):
            body = render_tile(world_dir, rid, level, view, zoom, x, y)
            with Image.open(io.BytesIO(body)) as part:
                canvas.paste(part.convert("RGBA"), (x * tile, y * tile))
    canvas = canvas.crop((0, 0, across, down))
    longer = max(across, down)
    if longer != size:
        canvas = canvas.resize((max(1, round(across * size / longer)),
                                max(1, round(down * size / longer))), Image.LANCZOS)
    return canvas


def _draw_marks(image, record: Mapping[str, Any]) -> None:
    """The region's divisions, roads and places over the picture."""
    from PIL import ImageDraw
    from .render_studio import _font_for
    w, h = image.size
    unit = max(w, h) / 2048.0
    draw = ImageDraw.Draw(image, "RGBA")

    def xy(at) -> Tuple[float, float]:
        return float(at[0]) * w, float(at[1]) * h

    # Division borders, a fine purple line (outlines are frame fractions).
    for division in record.get("divisions") or []:
        for ring in division.get("outline") or []:
            points = [xy(at) for at in ring]
            if len(points) >= 3:
                draw.line(points + points[:1], fill=(92, 52, 96, 150), width=max(1, round(1.6 * unit)))
    roads = sorted(record.get("roads") or [], key=lambda r: ("track", "road", "main_road").index(r["rank"]))
    while len(roads) > MAX_ROADS and roads[0]["rank"] != "main_road":
        roads = [road for road in roads if road["rank"] != roads[0]["rank"]]
    for road in roads:
        colour, width = ROAD_STYLE.get(road["rank"], ROAD_STYLE["track"])
        points = [xy(at) for at in road.get("path") or []]
        if len(points) >= 2:
            draw.line(points, fill=colour + (230,), width=max(1, round(width * unit)), joint="curve")
    for crossing in record.get("crossings") or []:
        if crossing["kind"] in ("bridge", "ferry"):
            x, y = xy(crossing["at"])
            r = 2.4 * unit
            draw.rectangle([x - r, y - r, x + r, y + r], fill=(250, 244, 230, 240),
                           outline=(60, 40, 30, 255), width=max(1, round(unit)))
    placed: List[Tuple[float, float, float, float]] = []
    order = sorted(record.get("places") or [],
                   key=lambda p: (("capital", "city", "town", "castle", "village", "hamlet").index(p["class"])
                                  if p["class"] in PLACE_STYLE else 9, -int(p.get("population") or 0)))[:MAX_PLACES]
    for p in order:
        shape, radius = PLACE_STYLE.get(p["class"], ("circle", 2.0))
        x, y = xy(p["at"])
        r = radius * unit
        ink, paper = (40, 28, 22, 255), (252, 248, 236, 255)
        if shape == "square":
            draw.rectangle([x - r, y - r, x + r, y + r], fill=ink, outline=paper, width=max(1, round(unit)))
        elif shape == "triangle":
            draw.polygon([(x, y - r), (x + r, y + r * 0.8), (x - r, y + r * 0.8)], fill=(110, 30, 30, 255),
                         outline=paper)
        else:
            draw.ellipse([x - r, y - r, x + r, y + r], fill=ink if p["class"] == "village" else (70, 55, 45, 220),
                         outline=paper if p["class"] == "village" else None)
    # The author's Underworld places inside the region, named with the map.
    for feature in record.get("underworld_features") or []:
        x, y = xy(feature["at"])
        r = 4.0 * unit
        draw.polygon([(x, y - r), (x + r, y), (x, y + r), (x - r, y)],
                     fill=(116, 86, 168, 245), outline=(252, 248, 236, 255))
        if feature.get("name"):
            font = _font_for({}, max(9, round(14 * unit)))
            draw_text(draw, (x + r + 2 * unit, y), feature["name"], font, (34, 24, 18, 255), anchor="lm",
                      stroke_width=max(1, round(2 * unit)), stroke_fill=(252, 248, 236, 230))
    # Names, largest places first, none over another.
    for p in order:
        size = NAMED.get(p["class"])
        if not size or len(placed) >= MAX_NAMES:
            continue
        font = _font_for({}, max(9, round(size * unit)))
        x, y = xy(p["at"])
        offset = (PLACE_STYLE[p["class"]][1] + 3) * unit
        box = text_bbox(draw, (x + offset, y), p["name"], font, anchor="lm")
        if box[2] > w or box[0] < 0 or box[1] < 0 or box[3] > h:
            box = text_bbox(draw, (x - offset, y), p["name"], font, anchor="rm")
            anchor, at = "rm", (x - offset, y)
        else:
            anchor, at = "lm", (x + offset, y)
        if any(not (box[2] < a[0] or box[0] > a[2] or box[3] < a[1] or box[1] > a[3]) for a in placed):
            continue
        placed.append(box)
        draw_text(draw, at, p["name"], font, (34, 24, 18, 255), anchor=anchor,
                  stroke_width=max(1, round(2 * unit)), stroke_fill=(252, 248, 236, 230))


def render(world_dir: str, view: str = "natural_colour", size: int = 2048, *, marks: bool = True,
           rid: Optional[str] = None, level: Optional[str] = None, face: str = "front") -> bytes:
    """The region world's region (or the region named) as one PNG; ``face``
    "back" is the other side of a two-sided disc."""
    from .region_peoples import read
    from .region_views import revision
    if rid is None or level is None:
        from .region_travel import face_region
        rid, level = face_region(world_dir, face)
    if view not in PLAYER_VIEWS:
        raise ValueError("Choose natural colour, relief, biomes or vegetation for the region's sheet")
    if size not in SIZES:
        raise ValueError("A region sheet is 1,024, 2,048 or 4,096 pixels across")
    peoples = read(world_dir, rid, level) if marks else None
    from .freshness import stat_stamp
    edits_stamp = stat_stamp(os.path.join(world_dir, "underworld_edits.json"))
    key = (os.path.realpath(world_dir), rid, level, revision(world_dir, rid, level), view, size,
           edits_stamp, (peoples or {}).get("inputs"))
    with _LOCK:
        if key in _KEPT:
            _KEPT.move_to_end(key)
            return _KEPT[key]
    image = compose(world_dir, rid, level, view, size)
    if peoples is not None:
        _draw_marks(image, peoples)
    buffer = io.BytesIO()
    image.save(buffer, format="PNG", compress_level=4)
    body = buffer.getvalue()
    with _LOCK:
        _KEPT[key] = body
        while sum(len(v) for v in _KEPT.values()) > _KEPT_BYTES and len(_KEPT) > 1:
            _KEPT.popitem(last=False)
    return body


def describe(world_dir: str) -> Dict[str, Any]:
    """What a campaign table needs to know of the region: its size on the
    ground in km and miles, and the views a sheet may be drawn in."""
    from .region_maps import read_spec
    from .region_views import describe as view
    from .region_worlds import home
    record = home(world_dir)
    rid, level = str(record["region"]), str(record["level"])
    info = view(world_dir, rid, level)
    frame = info["frame"]
    width_km = frame["width"] * frame["cell_km"]
    height_km = frame["height"] * frame["cell_km"]
    return {"region": rid, "level": level, "name": read_spec(world_dir, rid).get("name"),
            "width_km": round(width_km, 3), "height_km": round(height_km, 3),
            "width_mi": round(width_km / 1.609344, 3), "height_mi": round(height_km / 1.609344, 3),
            "views": [{"id": key, "title": row["title"]} for key, row in
                      ((k, next(v for v in info["views"] if v["id"] == k)) for k in PLAYER_VIEWS)]}
