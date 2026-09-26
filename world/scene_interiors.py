"""Step inside a building: an interior scene made from a settlement's footprint.

A scene imported from a settlement (``settlement-source.json``) knows every
building as a polygon in metres. Clicking one makes a child scene of the
settlement scene, drawn at tabletop scale: the building's floor, its walls
standing ten feet tall with a gap where the door is, and a Door in the gap on
the side facing the nearest road. The settlement scene gets a hotspot on the
building that opens it, so the two are one click apart both ways (the child
remembers its parent through the scene hierarchy).

Inside, a dwelling long or deep enough is parted into rooms by inner walls,
with a door wherever a walk from the entrance first needs one; temples,
halls, markets, mills and towers stay one open space. Furniture is the
author's. Everything is ordinary scene objects, so it can all be edited,
and the walls and doors reach a tabletop export like any others.
"""
from __future__ import annotations

import collections
import math
from typing import Any, Dict, List, Sequence, Tuple
from uuid import uuid4

#: Footprints you can step into. Town walls, gates, rock and yard clutter are not.
BUILDINGS = frozenset({"house", "temple", "hall", "market", "citadel", "chapel", "forge",
                       "granary", "windmill", "watermill", "gatehouse", "shanty", "shrine",
                       "tavern", "inn", "barn", "mill", "keep", "castle", "tower", "building"})

#: A door in metres, and the least wall it needs either side of it.
DOOR_M = 1.2
#: The wall height in the interior, in feet: the scene's unit.
WALL_FT = 10
#: Paper around the building, as a share of its size, and never less than this.
MARGIN_SHARE, MARGIN_MIN_M = 0.15, 2.0
FEET = 0.3048
#: A room's length along the building, roughly, and the most rooms in a row.
ROOM_M, MAX_ROOMS = 6.0, 4
#: The depth a building needs for each of its (at most two) rows of rooms.
ROW_M = 7.0
#: No inner wall stands closer than this to an outer one.
MIN_ROOM_M = 2.5
#: Buildings that stand as one open space inside.
OPEN_PLAN = frozenset({"temple", "chapel", "hall", "market", "barn", "granary", "windmill",
                       "watermill", "mill", "forge", "tower", "shrine"})


def _inside(point: Sequence[float], ring: Sequence[Sequence[float]]) -> bool:
    x, y = point
    hit = False
    for (x1, y1), (x2, y2) in zip(ring, ring[1:] + ring[:1]):
        if (y1 > y) != (y2 > y) and x < (x2 - x1) * (y - y1) / (y2 - y1) + x1:
            hit = not hit
    return hit


def _area(ring: List[List[float]]) -> float:
    return abs(sum(p[0] * q[1] - q[0] * p[1] for p, q in zip(ring, ring[1:] + ring[:1]))) / 2


def _segment_distance(p, a, b) -> float:
    ax, ay = a
    bx, by = b
    dx, dy = bx - ax, by - ay
    length = dx * dx + dy * dy
    t = 0.0 if length == 0 else max(0.0, min(1.0, ((p[0] - ax) * dx + (p[1] - ay) * dy) / length))
    return math.hypot(p[0] - (ax + t * dx), p[1] - (ay + t * dy))


def _ring(feature: Dict[str, Any]) -> List[List[float]]:
    coordinates = (feature.get("geometry") or {}).get("coordinates") or []
    ring = [list(map(float, point[:2])) for point in (coordinates[0] if coordinates else [])]
    if len(ring) > 1 and ring[0] == ring[-1]:
        ring = ring[:-1]
    return ring


def _source_point(appearance: Dict[str, Any], source: Dict[str, Any], x: float, y: float
                  ) -> List[float]:
    """A click on the settlement scene's canvas, in the settlement's metres.

    The settlement picture is the scene's reference image, drawn from the SVG
    fitted inside a square (``preserveAspectRatio`` meet), so the canvas point
    goes to a fraction of the picture and then to the square around the SVG's
    viewBox, which is in metres like its GeoJSON.
    """
    import re
    from .map_scene import ratio
    reference = appearance.get("reference") or {}
    if not reference.get("data"):
        raise ValueError("This scene has lost its settlement picture, so its buildings cannot be found")
    if float(reference.get("rotation") or 0) != 0:
        raise ValueError("Set the settlement picture's rotation back to 0 to step inside its buildings")
    across, down = ratio(appearance["scene"]["canvas"])
    height = 1000.0 * down / across
    width_units = float(reference["width_percent"]) * 10.0
    height_units = width_units * float(reference["height"]) / float(reference["width"])
    left = float(reference["x"]) * 10.0 - width_units / 2
    top = float(reference["y"]) * height / 100.0 - height_units / 2
    fx = (x * 10.0 - left) / width_units
    fy = (y * height / 100.0 - top) / height_units
    box = [float(v) for v in re.search(r'viewBox="([^"]+)"', source["svg"]).group(1).replace(",", " ").split()]
    size = max(box[2], box[3])
    sx, sy = box[0] - (size - box[2]) / 2, box[1] - (size - box[3]) / 2
    return [sx + fx * size, sy + fy * size]


def _door_edge(ring: List[List[float]], roads: List[List[List[float]]]) -> int:
    """The footprint edge a door goes in: long enough, nearest a road."""
    best, choice = math.inf, None
    for index, (a, b) in enumerate(zip(ring, ring[1:] + ring[:1])):
        if math.hypot(b[0] - a[0], b[1] - a[1]) < DOOR_M * 1.5:
            continue
        middle = [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2]
        distance = min((_segment_distance(middle, p, q) for line in roads
                        for p, q in zip(line, line[1:])), default=0.0)
        if distance < best:
            best, choice = distance, index
    if choice is None:
        # Every side is short: the longest takes the door.
        choice = max(range(len(ring)), key=lambda i: math.dist(ring[i], ring[(i + 1) % len(ring)]))
    return choice


def _canvas(width_m: float, height_m: float) -> Tuple[str, int, int]:
    """Proportions for the sheet, as a whole-number W:H between 1:2 and 2:1."""
    ratio = max(0.5, min(2.0, width_m / max(height_m, 1e-6)))
    across, down = round(ratio * 20), 20
    divisor = math.gcd(across, down)
    return f"{across // divisor}:{down // divisor}", across // divisor, down // divisor


def _door(name: str, gap_a: List[float], gap_b: List[float], towards, height_units: float
          ) -> Dict[str, Any]:
    """A door lying across the gap from ``gap_a`` to ``gap_b`` (canvas units).

    Its leaf is ``DOOR_SPAN`` and its swing is the leaf's local -y side, which
    is turned to face wherever ``towards(point)`` holds.
    """
    ux, uy = gap_b[0] - gap_a[0], gap_b[1] - gap_a[1]
    scale = math.hypot(ux, uy) / 2                   # the door's half-width in canvas units
    middle = ((gap_a[0] + gap_b[0]) / 2, (gap_a[1] + gap_b[1]) / 2)
    angle = math.degrees(math.atan2(uy, ux))
    theta = math.radians(angle)
    if not towards((middle[0] + scale * math.sin(theta), middle[1] - scale * math.cos(theta))):
        angle += 180.0
        theta = math.radians(angle)
    # DOOR_SPAN sits at local y .89: shift the centre so the leaf lies in the gap.
    cx = middle[0] + .89 * scale * math.sin(theta)
    cy = middle[1] - .89 * scale * math.cos(theta)
    angle = ((angle + 180.0) % 360.0) - 180.0
    return {"id": uuid4().hex, "kind": "door", "name": name, "x": round(cx / 10.0, 4),
            "y": round(cy / height_units * 100.0, 4), "size": round(scale / 5.0, 4),
            "angle": round(angle, 4), "fill": "#966744", "stroke": "#493d30", "width": 3,
            "door_state": "closed"}


def _reach(start: Sequence[float], direction: Sequence[float], ring: List[List[float]]) -> float:
    """How far ``start`` can go along ``direction`` before meeting the ring."""
    best = math.inf
    for index, p in enumerate(ring):
        q = ring[(index + 1) % len(ring)]
        ex, ey = q[0] - p[0], q[1] - p[1]
        denominator = direction[0] * ey - direction[1] * ex
        if abs(denominator) < 1e-12:
            continue
        wx, wy = p[0] - start[0], p[1] - start[1]
        t = (wx * ey - wy * ex) / denominator
        u = (wx * direction[1] - wy * direction[0]) / denominator
        if t > 1e-9 and -1e-9 <= u <= 1 + 1e-9:
            best = min(best, t)
    return best


def _rooms(outline: List[List[float]], per_m: float, entrance: Tuple[float, float]
           ) -> List[Dict[str, Any]]:
    """Inner walls that part a building into rooms.

    Walls run square to the building's longest wall, one room every
    ``ROOM_M`` of its length (up to ``MAX_ROOMS``), and along it when the
    building is deep enough for two rows. Doors go where a walk from the
    entrance first needs them, so every room can be reached without a door
    in every wall. A wall that would land on the entrance moves off it.
    Each piece is ``{"points": [a, b]}`` or, with a door, ``{"points":
    [a, b], "gap": [c, d], "beyond": test}`` where the gap splits it in two.
    """
    count = len(outline)
    longest = max(range(count), key=lambda i: math.dist(outline[i], outline[(i + 1) % count]))
    a, b = outline[longest], outline[(longest + 1) % count]
    length = math.dist(a, b)
    along = ((b[0] - a[0]) / length, (b[1] - a[1]) / length)
    across = (-along[1], along[0])

    def dot(p, axis):
        return (p[0] - a[0]) * axis[0] + (p[1] - a[1]) * axis[1]

    door = DOOR_M * per_m
    cuts = {}
    for axis, size, most in ((along, ROOM_M, MAX_ROOMS), (across, ROW_M, 2)):
        low = min(dot(p, axis) for p in outline)
        high = max(dot(p, axis) for p in outline)
        parts = max(1, min(most, int((high - low) / per_m // size)))
        entry = dot(entrance, axis)
        corners = [dot(p, axis) for p in outline]
        positions = []
        for index in range(1, parts):
            at = low + (high - low) * index / parts
            # Near a corner of the outline, carry that wall on instead.
            near = min(corners, key=lambda corner: abs(corner - at))
            if abs(near - at) < MIN_ROOM_M * per_m and low < near < high:
                at = near
            if abs(at - entry) < 1.2 * door:
                at = entry + math.copysign(1.2 * door, at - entry or 1.0)
            if all(abs(at - other) > 1e-6 for other in positions):
                positions.append(at)
        cuts[axis] = sorted(positions)

    # Every stretch of inner wall between two junctions.
    stretches = []
    for axis, other in ((along, across), (across, along)):
        for at in cuts[axis]:
            hits = []
            for i in range(count):
                p, q = outline[i], outline[(i + 1) % count]
                sp, sq = dot(p, axis) - at, dot(q, axis) - at
                # A corner on the line counts as below it, so a wall along
                # an edge of the outline meets it cleanly.
                sp, sq = (0.0 if abs(sp) < 1e-6 else sp), (0.0 if abs(sq) < 1e-6 else sq)
                if (sp > 0) != (sq > 0):
                    t = sp / (sp - sq)
                    hits.append(dot((p[0] + t * (q[0] - p[0]), p[1] + t * (q[1] - p[1])), other))
            hits.sort()

            def point(s, axis=axis, other=other, at=at):
                return [a[0] + axis[0] * at + other[0] * s, a[1] + axis[1] * at + other[1] * s]

            for start, stop in zip(hits[0::2], hits[1::2]):
                breaks = [c for c in cuts[other] if start < c < stop]
                for first, last in zip([start] + breaks, breaks + [stop]):
                    middle = point((first + last) / 2)
                    step = (axis[0] * door / 4, axis[1] * door / 4)
                    if not (_inside([middle[0] - step[0], middle[1] - step[1]], outline)
                            and _inside([middle[0] + step[0], middle[1] + step[1]], outline)):
                        continue                  # it lies along the outline itself
                    if min(_reach(middle, axis, outline), _reach(middle, (-axis[0], -axis[1]), outline)) \
                            < MIN_ROOM_M * per_m:
                        continue                  # it would only wall off a sliver
                    if last - first < door:
                        # Too narrow for a door: a scrap between a junction and
                        # the outline closes the gap, but a wall right across a
                        # passage that narrow would only seal it.
                        if (first, last) != (start, stop):
                            stretches.append({"points": [point(first), point(last)]})
                    elif last - first >= 2 * door:
                        stretches.append({"points": [point(first), point(last)], "middle": middle,
                                          "axis": axis, "length": last - first,
                                          "beyond": (lambda axis, at: lambda p: dot(p, axis) > at)(axis, at)})
                    # Between the two it is an opening: wide enough to walk
                    # through, too short to hang a door in.
    # The rooms are what the walls leave apart: paint the floor with every
    # wall drawn, then flood each space the walls touch.
    from PIL import Image, ImageDraw
    xs, ys = [p[0] for p in outline], [p[1] for p in outline]
    pixel = 480.0 / max(max(xs) - min(xs), max(ys) - min(ys), 1e-6)

    def raster(p):
        return ((p[0] - min(xs)) * pixel + 4, (p[1] - min(ys)) * pixel + 4)

    plan_image = Image.new("L", (math.ceil((max(xs) - min(xs)) * pixel) + 9,
                                 math.ceil((max(ys) - min(ys)) * pixel) + 9), 0)
    pen = ImageDraw.Draw(plan_image)
    pen.polygon([raster(p) for p in outline], fill=1)
    for stretch in stretches:
        # Run each wall a little past its ends, so no space leaks round them.
        (x0, y0), (x1, y1) = (raster(p) for p in stretch["points"])
        run = math.hypot(x1 - x0, y1 - y0) or 1.0
        ux, uy = (x1 - x0) / run * 3, (y1 - y0) / run * 3
        pen.line([(x0 - ux, y0 - uy), (x1 + ux, y1 + uy)], fill=0, width=3)
    labels = iter(range(2, 256))

    def room(p):
        x, y = raster(p)
        x, y = int(round(x)), int(round(y))
        if not (0 <= x < plan_image.width and 0 <= y < plan_image.height):
            return None
        value = plan_image.getpixel((x, y))
        if value == 1:
            value = next(labels, None)
            if value is None:
                return None
            ImageDraw.floodfill(plan_image, (x, y), value)
        return value or None

    reach = 4.0 / pixel                              # a few pixels either side of a wall
    walls = []
    for index, stretch in enumerate(stretches):
        if "middle" not in stretch:
            continue
        m, axis = stretch["middle"], stretch["axis"]
        sides = (room([m[0] - axis[0] * reach, m[1] - axis[1] * reach]),
                 room([m[0] + axis[0] * reach, m[1] + axis[1] * reach]))
        if None not in sides and sides[0] != sides[1]:
            walls.append((index, sides))
    # A walk from the entrance puts a door in the longest wall that first
    # reaches each room.
    inward = min(((entrance[0] + dx * reach, entrance[1] + dy * reach) for dx, dy in
                  ((1, 0), (-1, 0), (0, 1), (0, -1), (.7, .7), (-.7, .7), (.7, -.7), (-.7, -.7))),
                 key=lambda p: 0 if _inside(p, outline) and room(p) else 1)
    start_room = room(inward)
    walls.sort(key=lambda row: -stretches[row[0]]["length"])
    reached, frontier, doors = {start_room}, collections.deque([start_room]), set()
    while frontier:
        here = frontier.popleft()
        for index, (first, second) in walls:
            if here not in (first, second):
                continue
            there = second if first == here else first
            if there not in reached:
                reached.add(there)
                frontier.append(there)
                doors.add(index)
    result: List[Dict[str, Any]] = []
    for index, stretch in enumerate(stretches):
        first, last = stretch["points"]
        if index not in doors:
            result.append({"points": [first, last]})
            continue
        m, half = stretch["middle"], door / 2
        direction = ((last[0] - first[0]) / math.dist(first, last), (last[1] - first[1]) / math.dist(first, last))
        result.append({"points": [first, last],
                       "gap": [[m[0] - direction[0] * half, m[1] - direction[1] * half],
                               [m[0] + direction[0] * half, m[1] + direction[1] * half]],
                       "beyond": stretch["beyond"]})
    return result


def plan(appearance: Dict[str, Any], source: Dict[str, Any], x: float, y: float) -> Dict[str, Any]:
    """The interior for the building at (x, y) %, before anything is written."""
    point = _source_point(appearance, source, x, y)
    features = source["geojson"]["features"]
    # Where footprints overlap, the click means the smallest one it is in.
    under = [feature for feature in features
             if str((feature.get("properties") or {}).get("kind")) in BUILDINGS
             and (feature.get("geometry") or {}).get("type") == "Polygon"
             and _inside(point, _ring(feature))]
    building = min(under, key=lambda feature: _area(_ring(feature)), default=None)
    if building is None:
        raise ValueError("Click inside a building on the settlement picture to step into it")
    ring = _ring(building)
    if len(ring) < 3:
        raise ValueError("That building has no outline to step into")
    roads = [[list(map(float, p[:2])) for p in (f.get("geometry") or {}).get("coordinates") or []]
             for f in features if (f.get("properties") or {}).get("kind") in ("road", "street", "lane")
             and (f.get("geometry") or {}).get("type") == "LineString"]
    properties = building.get("properties") or {}
    kind = str(properties.get("kind"))
    label = str(properties.get("name") or properties.get("asset") or kind).replace("_", " ").strip()
    label = label[:1].upper() + label[1:]

    # The sheet: the building's box and some paper round it, at tabletop scale.
    xs, ys = [p[0] for p in ring], [p[1] for p in ring]
    width_m, height_m = max(xs) - min(xs), max(ys) - min(ys)
    margin = max(MARGIN_MIN_M, MARGIN_SHARE * max(width_m, height_m))
    canvas, across, down = _canvas(width_m + 2 * margin, height_m + 2 * margin)
    sheet_w_m = max(width_m + 2 * margin, (height_m + 2 * margin) * across / down)
    sheet_ft = sheet_w_m / FEET
    # Five-foot squares, unless the sheet would need fewer than 10 or more
    # than 100 of them (the scene's own limits).
    if sheet_ft > 500:
        cell_ft = min(100, math.ceil(sheet_ft / 100))
    elif sheet_ft < 50:
        cell_ft = max(1, math.floor(sheet_ft / 10))
    else:
        cell_ft = 5
    columns = int(max(10, min(100, round(sheet_ft / cell_ft))))
    sheet_w_m = columns * cell_ft * FEET
    sheet_h_m = sheet_w_m * down / across
    centre = ((max(xs) + min(xs)) / 2, (max(ys) + min(ys)) / 2)
    height_units = 1000.0 * down / across
    per_m = 1000.0 / sheet_w_m

    def canvas_point(p):
        return [500.0 + (p[0] - centre[0]) * per_m, height_units / 2 + (p[1] - centre[1]) * per_m]

    outline = [canvas_point(p) for p in ring]
    span = max(max(abs(c[0] - 500.0) for c in outline), max(abs(c[1] - height_units / 2) for c in outline), 1e-6)

    def shape(points: List[List[float]], **values) -> Dict[str, Any]:
        # Local points in [-1, 1] about the sheet's centre, one scale both ways.
        local = [[round((c[0] - 500.0) / span, 6), round((c[1] - height_units / 2) / span, 6)] for c in points]
        return {"id": uuid4().hex, "x": 50.0, "y": 50.0, "size": round(span / 5.0, 6), "aspect": 1,
                "points": local, **values}

    edge = _door_edge(ring, roads)
    a, b = outline[edge], outline[(edge + 1) % len(outline)]
    length = math.hypot(b[0] - a[0], b[1] - a[1])
    half = DOOR_M / 2 * per_m
    ux, uy = (b[0] - a[0]) / length, (b[1] - a[1]) / length
    middle = ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)
    gap_a = [middle[0] - ux * half, middle[1] - uy * half]
    gap_b = [middle[0] + ux * half, middle[1] + uy * half]
    # The walls run from the door's far jamb all the way round to its near one.
    walls = [gap_b] + outline[edge + 1:] + outline[:edge + 1] + [gap_a]
    objects = [
        shape(outline, kind="polygon", name="Floor", fill="#c9b99a", stroke="#c9b99a", width=1),
        shape(walls, kind="path", name="Walls", fill="none", stroke="#4a3f33", width=8,
              height=WALL_FT, join="miter", cap="square"),
        _door("Door", gap_a, gap_b, lambda p: _inside(p, outline), height_units),
    ]
    cuts = [] if kind in OPEN_PLAN else _rooms(outline, per_m, middle)
    for cut in cuts:
        pieces = [cut["points"]] if "gap" not in cut else [[cut["points"][0], cut["gap"][0]],
                                                           [cut["gap"][1], cut["points"][1]]]
        for piece in pieces:
            objects.append(shape(piece, kind="path", name="Inner wall", fill="none", stroke="#4a3f33",
                                 width=6, height=WALL_FT, cap="square"))
        if "gap" in cut:
            objects.append(_door("Inner door", *cut["gap"], cut["beyond"], height_units))
    return {
        "name": f"Inside the {label.lower()}"[:80] if label else "Interior",
        "label": f"Step inside: {label}"[:80],
        "canvas": canvas,
        "scene": {"canvas": canvas, "space": "local", "grid": "square", "columns": columns,
                  "cell_size": cell_ft, "unit": "ft"},
        "objects": objects,
        "hotspot": {"x": round(max(0.0, min(100.0, x)), 3), "y": round(max(0.0, min(100.0, y)), 3)},
        "building": {"kind": kind, "width_m": round(width_m, 2), "depth_m": round(height_m, 2),
                     "door_edge": edge, "inner_doors": sum("gap" in cut for cut in cuts),
                     "sheet_m": [round(sheet_w_m, 2), round(sheet_h_m, 2)]},
    }


def create(parent_id: str, x: Any, y: Any, document: str = "composition") -> Dict[str, Any]:
    """Make the interior scene, and a hotspot to it on the settlement scene."""
    from . import map_documents as documents
    from . import scene_hierarchy as hierarchy
    from . import scene_hotspots as hotspots
    from . import scene_projects as scenes
    from .settlement_source import read
    for value in (x, y):
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0 <= value <= 100:
            raise ValueError("Choose a spot on the settlement picture")
    folder = scenes.resolve(parent_id)
    scenes.metadata(folder)
    source = read(folder)
    if source is None:
        raise ValueError("Only a scene made from a settlement has buildings to step into")
    parent_document = documents.read_document(folder, document)
    built = plan(parent_document["settings"]["appearance"], source, float(x), float(y))
    child = scenes.create(built["name"], built["canvas"], parent_id)
    child_folder = scenes.resolve(child["id"])
    current = documents.read_document(child_folder, "composition")
    settings = dict(current["settings"])
    appearance = dict(settings.get("appearance") or {})
    appearance["scene"] = {**appearance.get("scene", {}), **built["scene"]}
    appearance["objects"] = built["objects"]
    settings["appearance"] = appearance
    documents.save_document(child_folder, {"id": "composition", "revision": current["revision"],
                                           "name": current["name"], "settings": settings})
    pins = hotspots.read_folder(folder)
    pin = {"id": "interior-" + uuid4().hex[:12], "document": document, "label": built["label"],
           "x": built["hotspot"]["x"], "y": built["hotspot"]["y"],
           "target": hierarchy.reference(scenes.metadata(child_folder)), "source_target": None}
    hotspots.save(parent_id, {"revision": pins["revision"], "pins": pins["pins"] + [pin]})
    return {"scene": scenes.metadata(child_folder) | {"id": child["id"]}, "hotspot": pin,
            "building": built["building"]}
