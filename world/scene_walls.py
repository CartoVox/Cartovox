"""Physical wall strips. Keep in step with web/cartovox-walls.js.

The editable path is always the spine (including for sampled circular
arcs). Openings are fractions of its length, so the sight line does not
need a pixel scale. Only the painted face needs feet per sheet.
"""
import math

from . import materials


def _number(value, lo, hi):
    if type(value) not in (float, int) or not lo <= value <= hi:
        raise ValueError("invalid wall measurement")
    return value


def clean_wall(wall):
    if not isinstance(wall, dict) or wall.keys() - {"material", "openings", "rim", "thickness_ft"}:
        raise ValueError("unknown wall option")
    material = wall.get("material", "wall.ashlar")
    if not isinstance(material, str) or not material.startswith("wall.") or material not in materials.catalogue():
        raise ValueError("unknown wall material")
    thickness = _number(wall.get("thickness_ft"), .05, 100)
    openings = wall.get("openings", [])
    if not isinstance(openings, list) or len(openings) > 64:
        raise ValueError("invalid wall openings")
    last = 0
    for gap in openings:
        if (not isinstance(gap, dict) or gap.keys() != {"kind", "start", "end"} or
                gap["kind"] not in ("door", "window") or
                not last <= _number(gap["start"], 0, 1) < _number(gap["end"], 0, 1)):
            raise ValueError("expected ordered door or window spans along the wall")
        last = gap["end"]
    if sum(g["end"] - g["start"] for g in openings) >= 1 - 1e-9:
        raise ValueError("openings must leave part of the wall")
    rim = wall.get("rim")
    if rim is not None and (type(rim) is not int or not 0 <= rim <= 0xffffffff):
        raise ValueError("expected a rock rim seed")
    return dict(material=material, thickness_ft=thickness, openings=openings, rim=rim)


def arc_points(arc):
    """Sample to at most two degrees per segment, within a saved path's 256 points."""
    x, y = arc["centre"]
    radius = _number(arc["radius"], 1e-6, 1e9)
    start = math.radians(arc.get("start_deg", 0))
    sweep = _number(arc["sweep_deg"], -360, 360)
    if not sweep:
        raise ValueError("empty wall arc")
    steps = math.ceil(abs(sweep) / 2)
    result = []
    for i in range(steps + 1):
        angle = start + math.radians(sweep) * (i / steps)
        result.append([x + radius * math.cos(angle), y + radius * math.sin(angle)])
    if abs(sweep) == 360:
        result[-1] = result[0]
    return result


def centreline(points, openings):
    """Cut at stations along the transformed path. O(vertices + openings)."""
    line, distances = [], []
    total = 0
    for x, y in points:
        point = [float(x), float(y)]
        if line:
            length = math.dist(line[-1], point)
            if not length:
                continue
            total += length
        line.append(point)
        distances.append(total)
    if not total:
        raise ValueError("a wall needs two distinct points")
    if not openings:
        return [line]
    # A fraction on a circular arc can land a few ulps either side of
    # a vertex. Never make a microscopic segment with a spurious normal.
    eps = total * 1e-12
    pieces = []
    i = 1

    def at(distance):
        a, b = line[i-1], line[i]
        if abs(distance - distances[i-1]) < eps:
            return a
        if abs(distance - distances[i]) < eps:
            return b
        t = (distance - distances[i-1]) / (distances[i] - distances[i-1])
        return [a[k] + (b[k]-a[k])*t for k in (0, 1)]

    left = 0
    for gap in [*openings, {"start": 1, "end": 1}]:
        right = total * gap["start"]
        if right > left + eps:
            while i < len(line)-1 and distances[i] <= left + eps:
                i += 1
            part = [at(left)]
            while distances[i] < right - eps:
                part.append(line[i])
                i += 1
            part.append(at(right))
            pieces.append(part)
        left = total * gap["end"]
    if line[0] == line[-1] and len(pieces) > 1 and pieces[0][0] == pieces[-1][-1]:
        pieces[0] = pieces.pop()[:-1] + pieces[0]
    return pieces


def _noise(seed, i):
    h = (seed + 374761393*i) & 0xffffffff
    h = ((h ^ (h >> 13)) * 1274126177) & 0xffffffff
    return (h ^ (h >> 16)) / 4294967295 - .5


def strip(line, radius, rim, step):
    """Offset both sides, capping the mitre at four half-widths."""
    if rim is not None:
        jagged = []
        for a, b in zip(line, line[1:]):
            count = max(1, math.ceil(math.dist(a, b)/step - 1e-9))
            for j in range(count):
                jagged.append([a[k]+(b[k]-a[k])*(j/count) for k in (0, 1)])
        line = jagged + line[-1:]
    closed = line[0] == line[-1]
    normals = []
    for a, b in zip(line, line[1:]):
        length = math.dist(a, b)
        normals.append(((a[1]-b[1])/length, (b[0]-a[0])/length))
    left, right = [], []
    for i, (x, y) in enumerate(line):
        a = normals[i-1] if i or closed else normals[0]
        b = normals[i] if i < len(normals) else normals[0 if closed else -1]
        u, v = a[0]+b[0], a[1]+b[1]
        length = math.hypot(u, v)
        if length < 1e-9:
            u, v, length = 2*b[0], 2*b[1], 2
        scale = radius * min(4, 2/length) / length
        station = 0 if closed and i == len(normals) else i
        for edge, side in ((left, 1), (right, -1)):
            d = side * scale
            if rim is not None:
                d *= 1 + .8 * _noise(rim, station*2+(side == 1))
            edge.append([x+u*d, y+v*d])
    return left + right[::-1]


def wall_geometry(spec, *, units_per_ft=1):
    """Return the sight lines and the painted polygons in the caller's frame."""
    if ("line" in spec) == ("arc" in spec):
        raise ValueError("a wall needs one line or arc")
    points = spec["line"] if "line" in spec else arc_points(spec["arc"])
    runs = centreline(points, spec.get("openings", []))
    radius = spec["thickness_ft"] * units_per_ft / 2
    # Bound the extra rim vertices across all openings together. A
    # supersampled render gets the same stations as the editor.
    step = radius
    rim = spec.get("rim")
    if rim is not None:
        step = max(radius, sum(math.dist(a, b) for a, b in zip(points, points[1:]))/512)
    return {"centreline": runs, "polygons": [strip(run, radius, rim, step) for run in runs]}
