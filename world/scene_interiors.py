"""Step inside a building: an interior scene made from its footprint.

A scene imported from a settlement (``settlement-source.json``) knows every
building as a polygon in metres; any scene knows the buildings its author
drew -- a closed shape standing at least head high, one named like a house,
tavern or tower, or a building placed from a kit. Clicking one makes a child
scene of the scene, drawn at tabletop scale: the building's floor, its walls
standing ten feet tall with a gap where the door is, and a Door in the gap on
the side facing the nearest road (or, with no road drawn, the reader). The
scene gets a hotspot on the building that opens it and the interior one just
outside its door that leads back out, so the two are one click apart both
ways.

Inside, a dwelling long or deep enough is parted into rooms by inner walls,
with a door wherever a walk from the entrance first needs one; temples,
halls, markets, mills and towers stay one open space. A building of more
than one storey (as the author asks, or as its height or kind says) gets a
floor for each on its own drawing layer, a stair up from each to the next and
a stairwell where it arrives. Then every room is furnished from the Rooms and
furnishings kit (``interior_kit``) by what the building is: a tavern's hall
its hearth and round tables, a bedroom its bed and chest, a temple its altar
and benches -- each piece with its back to a wall or in the room's middle,
clear of the doors, and left out where it does not fit. Everything is
ordinary scene objects, so it can all be edited, and the walls and doors
reach a tabletop export like any others.
"""
from __future__ import annotations

import collections
import math
from typing import Any, Dict, List, Sequence, Tuple
from uuid import uuid4
from .floorplan.interiors import CELL_FT, LIGHTS, furnish_interior, sheet_width_m
from .floorplan.to_scene import kit_objects
from .floorplan.stairs import pair_adjacent_stairs
from .map_scene import DRAWN_MIN_COLUMNS, MAX_COLUMNS, MAX_LOCAL_COLUMNS
from .ui_text import Text
from .scene_library_lock import synchronized as library_transaction

#: Footprints you can step into. Town walls, gates, rock and yard clutter are not.
BUILDINGS = frozenset({"house", "temple", "hall", "market", "citadel", "chapel", "forge",
                       "granary", "windmill", "watermill", "gatehouse", "shanty", "shrine",
                       "tavern", "inn", "barn", "mill", "keep", "castle", "tower", "building",
                       "barracks", "stable", "kitchen"})

#: A door in metres, and the least wall it needs either side of it.
DOOR_M = 1.2
#: The wall height in the interior, in feet: the scene's unit.
WALL_FT = 10
#: Paper around the building, as a share of its size, and never less than this.
MARGIN_SHARE, MARGIN_MIN_M = 0.15, 2.0
FEET = 0.3048
#: An interior's squares, in feet, and the fewest and most of them across
#: the sheet: the scene's own limits.
MIN_SHEET_SQUARES, MAX_SHEET_SQUARES = DRAWN_MIN_COLUMNS, MAX_LOCAL_COLUMNS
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
    # Either quote style: an SVG from elsewhere may write viewBox='0 0 w h'.
    found = re.search(r"""viewBox\s*=\s*(["'])([^"']+)\1""", str(source.get("svg") or ""))
    try:
        box = [float(v) for v in found.group(2).replace(",", " ").split()] if found else []
    except ValueError:
        box = []
    if len(box) != 4 or not all(math.isfinite(v) for v in box) or box[2] <= 0 or box[3] <= 0:
        raise ValueError("This scene's settlement picture has no usable viewBox, so its buildings cannot be found")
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


def _squared(ring: List[List[float]], roads: List[List[List[float]]]
             ) -> Tuple[List[List[float]], List[List[List[float]]]]:
    """The footprint (and the roads round it) turned about its middle by the
    least that sets its longest wall along the grid: a quarter turn at most
    either way, so the building keeps roughly the bearing it has in town."""
    count = len(ring)
    longest = max(range(count), key=lambda i: math.dist(ring[i], ring[(i + 1) % count]))
    a, b = ring[longest], ring[(longest + 1) % count]
    angle = math.degrees(math.atan2(b[1] - a[1], b[0] - a[0]))
    turn = -(((angle + 45.0) % 90.0) - 45.0)
    if abs(turn) < 1e-9:
        return ring, roads
    xs, ys = [p[0] for p in ring], [p[1] for p in ring]
    cx, cy = (max(xs) + min(xs)) / 2, (max(ys) + min(ys)) / 2
    cos, sin = math.cos(math.radians(turn)), math.sin(math.radians(turn))

    def turned(p):
        dx, dy = p[0] - cx, p[1] - cy
        return [cx + dx * cos - dy * sin, cy + dx * sin + dy * cos]

    return [turned(p) for p in ring], [[turned(p) for p in road] for road in roads]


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
            "y": round(cy / height_units * 100.0, 4), "size": max(.25, round(scale / 5.0, 4)),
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


def _crosses(a: Sequence[float], b: Sequence[float], ring: List[List[float]]) -> bool:
    """Whether the segment from ``a`` to ``b`` passes through the ring."""
    steps = max(2, int(math.dist(a, b) / 2) + 2)
    return any(_inside([a[0] + (b[0] - a[0]) * i / steps, a[1] + (b[1] - a[1]) * i / steps], ring)
               for i in range(steps + 1))


def _rooms(outline: List[List[float]], per_m: float, entrance: Tuple[float, float],
           avoid: List[List[float]] = ()) -> List[Dict[str, Any]]:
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
                    if avoid and _crosses(point(first), point(last), avoid):
                        continue                  # it would wall up the stairwell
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




# ---------------------------------------------------------------- storeys
#: How many floors a building has when the author does not say: strongholds
#: and towers three, inns, halls and gatehouses two, a big house two.
TALL = {"tower": 3, "keep": 3, "castle": 3, "citadel": 3, "gatehouse": 2, "inn": 2, "tavern": 2, "hall": 2}
BIG_HOUSE_M2 = 120.0
MAX_STOREYS = 4
FLOOR_NAMES = ("Ground floor", "First floor", "Second floor", "Third floor")
#: One storey, floor to floor, in metres: the interior's wall height.
STOREY_M = WALL_FT * FEET


def storeys_of(kind: str, ring: List[List[float]], asked: Any = "auto", height_m: float = 0.0) -> int:
    """The floors an interior gets: what the author asked for, else a guess
    from the building's height, else from what kind of building it is."""
    if asked != "auto":
        if isinstance(asked, bool) or not isinstance(asked, int) or not 1 <= asked <= MAX_STOREYS:
            raise ValueError(f"Choose 1 to {MAX_STOREYS} floors, or as built")
        return asked
    if height_m > 0:
        return max(1, min(MAX_STOREYS, int(height_m / (STOREY_M * .95))))
    if kind in TALL:
        return TALL[kind]
    return 2 if kind in ("house", "building") and _area(ring) >= BIG_HOUSE_M2 else 1


# ---------------------------------------------------------------- the plan
def _interior(ring: List[List[float]], roads: List[List[List[float]]], kind: str, label: str,
              hotspot: Tuple[float, float], storeys: int, named: bool = False, *, cellar=False, standing=None) -> Dict[str, Any]:
    """The interior of a footprint in metres (y down), before anything is written.

    ``named``: the label is a name the author gave (The Crooked Oar), kept
    as written, rather than what the building is (cottage)."""
    # Square to the grid: the town turns its buildings every which way, but
    # a battle map's walls run along its squares.
    ring, roads = _squared(ring, roads)
    # The sheet: the building's box and some paper round it, at tabletop scale.
    xs, ys = [p[0] for p in ring], [p[1] for p in ring]
    width_m, height_m = max(xs) - min(xs), max(ys) - min(ys)
    margin = max(MARGIN_MIN_M, MARGIN_SHARE * max(width_m, height_m))
    if max(width_m, height_m) + 2 * margin > MAX_COLUMNS * CELL_FT * FEET:
        margin = MARGIN_MIN_M                         # a vast hall keeps its squares, not its paper
    canvas, across, down = _canvas(width_m + 2 * margin, height_m + 2 * margin)
    sheet_w_m = max(width_m + 2 * margin, (height_m + 2 * margin) * across / down)
    # Grow the paper, never the square. Even a cottage gets ten columns.
    columns = max(MIN_SHEET_SQUARES, math.ceil(sheet_w_m / (CELL_FT * FEET) - 1e-9))
    if columns > MAX_SHEET_SQUARES:
        raise ValueError(Text("This building needs more than {limit} five-foot squares across. Choose a smaller building.",
                              limit=MAX_SHEET_SQUARES))
    sheet_w_m = sheet_width_m(columns)
    sheet_h_m = sheet_w_m * down / across
    centre = ((max(xs) + min(xs)) / 2, (max(ys) + min(ys)) / 2)
    rows = columns * down / across
    height_units = 1000.0 * down / across
    per_m = 1000.0 / sheet_w_m

    def canvas_point(p):
        return [500.0 + (p[0] - centre[0]) * per_m, height_units / 2 + (p[1] - centre[1]) * per_m]

    outline = [canvas_point(p) for p in ring]
    span_x = max(abs(c[0] - 500.0) for c in outline)
    span_y = max(abs(c[1] - height_units / 2) for c in outline)
    span = max(span_x, span_y, 1e-6)
    # A shape reaches at most 500 units either side of its centre (size 100)
    # and stretches only across, by up to four (aspect). A building deeper
    # than that on a tall sheet is drawn turned a quarter, so its depth is
    # the stretched side: size and aspect then fit any sheet up to 1:2.
    turned = span > 500.0
    if turned:
        size = round(max(span_x, span_y / 4.0, 1e-6) / 5.0, 6)
        aspect = round(span_y / (5.0 * size), 6)

    def shape(points: List[List[float]], **values) -> Dict[str, Any]:
        if turned:
            # At a quarter turn local (u, v) lands at (-v * reach, u * reach * aspect).
            reach = 5.0 * size
            local = [[max(-1.0, min(1.0, round((c[1] - height_units / 2) / (reach * aspect), 6))),
                      max(-1.0, min(1.0, round(-(c[0] - 500.0) / reach, 6)))] for c in points]
            return {"id": uuid4().hex, "x": 50.0, "y": 50.0, "size": size, "aspect": aspect, "angle": 90.0,
                    "points": local, **values}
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
    # Just outside the door: where the way back out stands on the interior.
    outward = (uy, -ux) if not _inside([middle[0] + uy * half, middle[1] - ux * half], outline) else (-uy, ux)
    outside = [middle[0] + outward[0] * 1.5 * DOOR_M * per_m, middle[1] + outward[1] * 1.5 * DOOR_M * per_m]
    objects: List[Dict[str, Any]] = []
    layers = []
    inner_doors = 0
    furnished = 0
    fires: List[Tuple[str, Tuple[float, float]]] = []          # what burns on the ground floor, and where
    # Begin at the entrance. Each new landing is fixed by the stair
    # reserved on its parent level, including the cellar under the entrance.
    pending = [(0, None)]
    while pending:
        storey, incoming = pending.pop()
        layer = "base" if storey == 0 else "cellar" if storey < 0 else f"floor-{storey}"
        name = "Cellar" if storey < 0 else FLOOR_NAMES[storey]
        layers.append({"id": layer, "name": name, "visible": True, "locked": False, "level": storey})
        on = {"layer": layer} if storey else {}
        # The floor is locked, as a sheet's ground is: a drag across the room
        # moves what stands on it, not the floor (unlock it in the inspector).
        objects.append(shape(outline, kind="polygon", name="Floor", fill="#c9b99a", stroke="#c9b99a", width=1,
                             locked=True, **on))
        if storey == 0:
            # The walls run from the door's far jamb all the way round to its near one.
            walls = [gap_b] + outline[edge + 1:] + outline[:edge + 1] + [gap_a]
            objects.append(shape(walls, kind="path", name="Walls", fill="none", stroke="#4a3f33", width=8,
                                 height=WALL_FT, join="miter", cap="square"))
            objects.append(_door("Door", gap_a, gap_b, lambda p: _inside(p, outline), height_units))
            start, avoid = middle, ()
        else:
            objects.append(shape(outline + outline[:1], kind="path", name="Walls", fill="none", stroke="#4a3f33",
                                 width=8, height=WALL_FT, join="miter", cap="square", **on))
            flight, start, avoid = incoming
            # Matching footprint, with the arrow pointing back.
            objects.append({**flight, "id": "site-stair-down-" + layer, "name": "Stairwell",
                            "angle": (flight["angle"] % 360) - 180, "fill": "#887b68", **on})
        cuts = [] if kind in OPEN_PLAN else _rooms(outline, per_m, start, avoid)
        barriers = [outline + outline[:1]]
        doorways = [middle] if storey == 0 else [start]
        for cut in cuts:
            pieces = [cut["points"]] if "gap" not in cut else [[cut["points"][0], cut["gap"][0]],
                                                               [cut["gap"][1], cut["points"][1]]]
            for piece in pieces:
                objects.append(shape(piece, kind="path", name="Inner wall", fill="none", stroke="#4a3f33",
                                     width=6, height=WALL_FT, cap="square", **on))
            barriers.append(cut["points"])
            if "gap" in cut:
                objects.append({**_door("Inner door", *cut["gap"], cut["beyond"], height_units), **on})
                doorways.append([(cut["gap"][0][0] + cut["gap"][1][0]) / 2, (cut["gap"][0][1] + cut["gap"][1][1]) / 2])
                inner_doors += 1
        furniture, lights, up, down_flight = furnish_interior(
            outline, barriers, doorways, columns=columns, start=start, avoid=avoid,
            entrance=middle, outward=outward, kind=kind, storey=storey, storeys=storeys, cellar=cellar, standing=standing)
        for index, prop in enumerate(furniture):
            objects.extend(kit_objects(prop, columns, rows, layer, index))
        fires.extend(lights)
        furnished += len(furniture)
        for offset, outgoing in ((-1, down_flight), (1, up)):
            if outgoing is None:
                continue
            prop, landing, well = outgoing
            index = len(furniture) + int(offset < 0)
            stair, = kit_objects(prop, columns, rows, layer, index)
            objects.append(stair)
            pending.append((storey + offset, (stair, landing, well)))
    storeys = sum(layer["level"] >= 0 for layer in layers)
    sheet_ft = columns * CELL_FT
    lights = []
    from .map_lighting import MAX_LIGHTS
    for piece, (x, y) in fires[:MAX_LIGHTS]:
        name, color, feet, intensity, softness = LIGHTS[piece]
        lights.append({"id": "interior-" + uuid4().hex[:16], "name": name, "color": color,
                       "x": round(max(0.0, min(100.0, x / columns * 100.0)), 3),
                       "y": round(max(0.0, min(100.0, y / rows * 100.0)), 3),
                       "radius": round(max(.5, min(100.0, feet / sheet_ft * 100.0)), 3),
                       "intensity": intensity, "softness": softness})
    result = {
        "name": (f"Inside {label}" if named else f"Inside the {label.lower()}")[:80] if label else "Interior",
        "label": f"Step inside: {label}"[:80],
        "canvas": canvas,
        "scene": {"canvas": canvas, "space": "local", "grid": "square", "columns": columns,
                  "cell_size": CELL_FT, "unit": "ft"},
        "objects": objects,
        "hotspot": {"x": round(max(0.0, min(100.0, hotspot[0])), 3), "y": round(max(0.0, min(100.0, hotspot[1])), 3)},
        "way_out": {"x": round(max(0.0, min(100.0, outside[0] / 10.0)), 3),
                    "y": round(max(0.0, min(100.0, outside[1] / height_units * 100.0)), 3)},
        "building": {"kind": kind, "width_m": round(width_m, 2), "depth_m": round(height_m, 2),
                     "door_edge": edge, "inner_doors": inner_doors, "storeys": storeys, "furniture": furnished,
                     "lights": len(lights), "sheet_m": [round(sheet_w_m, 2), round(sheet_h_m, 2)]},
        "lights": lights,
    }
    if len(layers) > 1:
        pair_adjacent_stairs(objects, layers, columns=columns, rows=rows)
        result["object_layers"] = layers
    return result


def plan(appearance: Dict[str, Any], source: Dict[str, Any], x: float, y: float,
         storeys: Any = "auto", *, building_id=None, standing=None) -> Dict[str, Any]:
    """The interior for the settlement building at (x, y) %, before anything is written."""
    point = _source_point(appearance, source, x, y)
    features = source["geojson"]["features"]
    # A city selection identifies the exact footprint, even when several
    # overlap. A plain scene click still means the smallest one it is in.
    under = [feature for feature in features
             if str((feature.get("properties") or {}).get("kind")) in BUILDINGS
             and (feature.get("geometry") or {}).get("type") == "Polygon"
             and (feature.get("id") == building_id if building_id is not None
                  else _inside(point, _ring(feature)))]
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
    # Native city plans carry the premises record. Older sheets have only
    # the silhouette (kind) and must retain their previous guesses.
    cellar = False
    if isinstance(properties.get("use"), str):
        from .city_uses import BUILDING_USES
        purpose = BUILDING_USES.get(properties["use"])
        if purpose:
            kind = "forge" if properties.get("trade") == "smith" else purpose["floorplan"]
            count = properties.get("storeys")
            if storeys == "auto" and type(count) is int and count > 0:
                storeys = min(count, MAX_STOREYS)
            cellar = properties.get("cellar") is True
    label = str(properties.get("name") or properties.get("asset") or kind).replace("_", " ").strip()
    label = label[:1].upper() + label[1:]
    return _interior(ring, roads, kind, label, (x, y), storeys_of(kind, ring, storeys),
                     bool(properties.get("name")), cellar=cellar, standing=standing)


# ------------------------------------------------------- a drawn building
#: Words in a shape's name that say what building it is.
BUILDING_WORDS = {"house": "house", "cottage": "house", "home": "house", "hut": "shanty", "shack": "shanty",
                  "shanty": "shanty", "longhouse": "hall", "hall": "hall", "tavern": "tavern", "inn": "inn",
                  "temple": "temple", "chapel": "chapel", "church": "chapel", "shrine": "shrine", "barn": "barn",
                  "granary": "granary", "mill": "mill", "windmill": "windmill", "watermill": "watermill",
                  "forge": "forge", "smithy": "forge", "market": "market", "tower": "tower", "keep": "keep",
                  "castle": "castle", "citadel": "citadel", "gatehouse": "gatehouse", "building": "building",
                  "shop": "building", "workshop": "building", "store": "building"}
#: Stock stamps that are buildings, and the drawn shapes that can outline one.
STAMP_BUILDINGS = {"house": "house", "castle": "castle"}
CLOSED_KINDS = frozenset({"rectangle", "polygon", "ellipse", "house", "castle"})
#: A shape at least this tall stands as a building, whatever it is called.
STANDING_M = 1.5
ROAD_WORDS = frozenset({"road", "street", "lane", "track", "path", "way"})


def _words(text: str) -> List[str]:
    import re
    return re.findall(r"[a-z]+", str(text or "").lower())


def _unit_m(scene: Dict[str, Any]) -> float:
    from .scene_height import UNIT_METRES
    return UNIT_METRES.get(scene.get("unit", "ft"), FEET)


def _metres(appearance: Dict[str, Any]) -> Tuple[float, float]:
    """Metres a canvas unit, and the canvas's height in units (1000 across)."""
    from .map_scene import DEFAULT as SCENE, ratio
    scene = {**SCENE, **(appearance.get("scene") or {})}
    across, down = ratio(scene["canvas"])
    return float(scene["columns"]) * float(scene["cell_size"]) * _unit_m(scene) / 1000.0, 1000.0 * down / across


def _building_kind(item: Dict[str, Any]) -> str:
    for word in _words(" ".join([item.get("name", ""), *(item.get("group_names") or [])])):
        if word in BUILDING_WORDS:
            return BUILDING_WORDS[word]
    return STAMP_BUILDINGS.get(item.get("kind"), "")


def buildings(appearance: Dict[str, Any]) -> List[Tuple[Dict[str, Any], List[List[float]]]]:
    """Shapes on the shown floor that stand as buildings, with their outlines
    in canvas units: closed, and tall enough, named like one, or a building
    stamp. A furnished room's rug or floor is not a building."""
    from .map_objects import DEFAULT, effective, geometry
    metres, height = _metres(appearance)
    unit = _unit_m(appearance.get("scene") or {})
    found = []
    for raw in appearance.get("objects") or []:
        item = effective({**DEFAULT, **raw}, appearance)
        if not item["visible"] or item["kind"] not in CLOSED_KINDS:
            continue
        if not (float(item["height"]) * unit >= STANDING_M or _building_kind(item)):
            continue
        closed = [points for points, spec in geometry(item, 1000.0, height) if spec.get("closed")]
        if closed:
            ring = max(closed, key=lambda points: _area([list(p) for p in points]))
            found.append((item, [[float(p[0]), float(p[1])] for p in ring]))
    return found


def plan_shape(appearance: Dict[str, Any], x: float, y: float, storeys: Any = "auto") -> Dict[str, Any]:
    """The interior of a building drawn on a scene: the shape under (x, y) %.

    A building placed from a kit is several shapes in one group; the click
    means the whole group, so its outline is the group's largest shape.
    """
    from .map_objects import group_chain
    metres, height = _metres(appearance)
    point = [x * 10.0, y * height / 100.0]
    standing = buildings(appearance)
    under = [(item, ring) for item, ring in standing if _inside(point, ring)]
    if not under:
        raise ValueError("Click inside a building on the preview: a closed shape with a height, "
                         "or one named like a house, tavern or tower")
    item, ring = min(under, key=lambda row: _area(row[1]))
    chain = group_chain(item)
    if chain:
        family = [row for row in standing if group_chain(row[0])[:1] == chain[:1]]
        item, ring = max(family, key=lambda row: _area(row[1]))
    kind = next((_building_kind(row) for row, _ in [(item, ring)] + under if _building_kind(row)), "") or "building"
    footprint = [[p[0] * metres, p[1] * metres] for p in ring]
    # Simplify a round tower's many sides to what a room plan can use.
    if len(footprint) > 24:
        step = len(footprint) / 24
        footprint = [footprint[int(i * step)] for i in range(24)]
    roads = []
    from .map_objects import DEFAULT, geometry
    for raw in appearance.get("objects") or []:
        road = {**DEFAULT, **raw}
        if road["kind"] in ("path", "line") and not float(road["height"]) and ROAD_WORDS & set(_words(road["name"])):
            roads += [[[p[0] * metres, p[1] * metres] for p in points] for points, _ in geometry(road, 1000.0, height)]
    if not roads:
        # Nothing says where the street is: the door faces the reader, south.
        low = max(p[1] for p in footprint)
        roads = [[[min(p[0] for p in footprint) - 50, low + 50], [max(p[0] for p in footprint) + 50, low + 50]]]
    # A kit building's parts are named for their part ("Cottage stone
    # footing"): it is called what it is. A shape of its own keeps its name.
    named = not chain or bool(item.get("group_names"))
    if named:
        label = ((item.get("group_names") or [item["name"]])[0] or item["name"]).strip()
    else:
        label = next((word for row, _ in [(item, ring)] + under for word in _words(row["name"])
                      if word in BUILDING_WORDS), kind).capitalize()
    tall = float(item["height"]) * _unit_m(appearance.get("scene") or {})
    return _interior(footprint, roads, kind, label or "Building", (x, y),
                     storeys_of(kind, footprint, storeys, tall), named)


@library_transaction
def create(parent_id: str, x: Any, y: Any, document: str = "composition", storeys: Any = "auto",
           *, floor_asset=None, building_id=None, residents=None) -> Dict[str, Any]:
    """Make the interior scene, a hotspot to it on the building, and one back out."""
    from . import map_documents as documents
    from . import scene_hierarchy as hierarchy
    from . import scene_hotspots as hotspots
    from . import scene_projects as scenes
    from .settlement_source import read
    for value in (x, y):
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0 <= value <= 100:
            raise ValueError("Choose a spot on the preview")
    if storeys != "auto":
        storeys_of("", [], storeys)
    folder = scenes.resolve(parent_id)
    parent = scenes.metadata(folder)
    source = read(folder)
    appearance = documents.read_document(folder, document)["settings"]["appearance"]
    built = None
    from . import tabletop
    if residents is not None and (not isinstance(residents, list) or len(residents) > tabletop.MAX_TOKENS
                                  or not all(isinstance(name, str) for name in residents)):
        raise ValueError("Invalid tabletop token")
    standing = [] if residents else None
    settlement_error = None
    if source is not None:
        try:
            built = plan(appearance, source, float(x), float(y), storeys, building_id=building_id, standing=standing)
        except ValueError as error:
            # Not on a settlement building, or the settlement picture is
            # gone: perhaps on a building the author drew, which needs
            # nothing but its own shape.
            settlement_error = error
    if built is None:
        try:
            built = plan_shape(appearance, float(x), float(y), storeys)
        except ValueError as error:
            if settlement_error is not None and str(error).startswith("Click inside"):
                raise settlement_error from None
            raise
    if floor_asset is not None:
        from .map_art import clean_assets
        floor_asset, = clean_assets([floor_asset])
        # The procedural tile is self-contained. Never trust an original
        # referring to a file in another document's artwork library.
        floor_asset.pop("original", None)
    child = scenes.create(built["name"], built["canvas"], parent_id)
    child_folder = scenes.resolve(child["id"])
    try:
        current = documents.read_document(child_folder, "composition")
        settings = dict(current["settings"])
        made = dict(settings.get("appearance") or {})
        made["scene"] = {**made.get("scene", {}), **built["scene"]}
        made["objects"] = built["objects"]
        if "object_layers" in built:
            made["object_layers"] = built["object_layers"]
        if built["lights"]:
            # Its fires' own lights. How dark it is stays the parent's
            # (scene_inherit): lit at evening, there at daylight to turn on.
            made["lighting"] = {**(made.get("lighting") or {}), "lights": built["lights"]}
        if source:
            from .looks import apply_scene_look
            apply_scene_look(made, source, interior=True)
        if floor_asset is not None:
            # scene-textures.js tile('planks', columns): four courses of
            # two squares. A single embedded image serves every storey.
            made['assets'] = [*made.get('assets', []), floor_asset]
            repeat = round(min(100, max(.5, 800 / made['scene']['columns'])), 4)
            for item in made['objects']:
                if item.get('locked') and item['kind'] == 'polygon' and item['name'] == 'Floor':
                    item.update(texture=floor_asset['id'], texture_tile=repeat)
        settings["appearance"] = made
        documents.save_document(child_folder, {"id": "composition", "revision": current["revision"],
                                               "name": current["name"], "settings": settings})
        if standing:
            from .map_scene import ratio
            across, down = ratio(made['scene']['canvas'])
            columns = made['scene']['columns']
            tabletop.seed_residents(child_folder, residents, standing, columns, columns*down/across)
        # The way back out, just outside the door.
        back = {"id": "outside-" + uuid4().hex[:12], "document": "composition",
                "label": f"Step outside: {parent['name']}"[:80], "x": built["way_out"]["x"],
                "y": built["way_out"]["y"], "target": hierarchy.reference({**parent, "id": parent_id}),
                "source_target": None}
        hotspots.save(child["id"], {"revision": 0, "pins": [back]})
        # The parent's pin last: until it is saved nothing leads to the new
        # scene, so a failure anywhere before leaves no empty "Inside ..."
        # behind.
        pins = hotspots.read_folder(folder)
        pin = {"id": "interior-" + uuid4().hex[:12], "document": document, "label": built["label"],
               "x": built["hotspot"]["x"], "y": built["hotspot"]["y"],
               "target": hierarchy.reference(scenes.metadata(child_folder)), "source_target": None}
        hotspots.save(parent_id, {"revision": pins["revision"], "pins": pins["pins"] + [pin]})
    except BaseException:
        import shutil
        shutil.rmtree(child_folder, ignore_errors=True)
        raise
    return {"scene": scenes.metadata(child_folder) | {"id": child["id"]}, "hotspot": pin, "way_out": back,
            "building": built["building"]}
