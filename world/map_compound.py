"""Bounded straight-ring compound artwork; even-odd fill, no flattened holes."""
import math
import re

MAX_RINGS = 32
MAX_VERTICES = 1024
EPS = 1e-10
DECIMAL = re.compile(r'[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?')


def area(ring):
    return sum(p[0] * q[1] - p[1] * q[0]
               for p, q in zip(ring, ring[1:] + ring[:1])) / 2


def inside(point, ring):
    x, y = point
    yes = False
    for a, b in zip(ring, ring[1:] + ring[:1]):
        if (a[1] > y) != (b[1] > y) and x < (b[0] - a[0]) * (y - a[1]) / (b[1] - a[1]) + a[0]:
            yes = not yes
    return yes


def _touch(a, b, c, d):
    if (max(a[0], b[0]) < min(c[0], d[0]) - EPS or
            max(c[0], d[0]) < min(a[0], b[0]) - EPS or
            max(a[1], b[1]) < min(c[1], d[1]) - EPS or
            max(c[1], d[1]) < min(a[1], b[1]) - EPS):
        return False
    def orient(p, q, r):
        return (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0])
    def on(p, q, r):
        return (abs(orient(p, q, r)) <= EPS and
                min(p[0], q[0]) - EPS <= r[0] <= max(p[0], q[0]) + EPS and
                min(p[1], q[1]) - EPS <= r[1] <= max(p[1], q[1]) + EPS)
    x, y, z, w = orient(a, b, c), orient(a, b, d), orient(c, d, a), orient(c, d, b)
    return ((x > EPS and y < -EPS or x < -EPS and y > EPS) and
            (z > EPS and w < -EPS or z < -EPS and w > EPS)) or any(
                (on(a, b, c), on(a, b, d), on(c, d, a), on(c, d, b)))


def clean_rings(value, kind, points, handles):
    if not isinstance(value, list) or not 1 <= len(value) <= MAX_RINGS:
        raise ValueError('compound polygons need 1–32 rings')
    if kind != 'polygon' or points or handles:
        raise ValueError('compound polygons use rings, without single-ring points or cubic handles')
    if any(not isinstance(ring, list) or not 3 <= len(ring) <= 256 for ring in value):
        raise ValueError('compound rings need 3–256 anchors each')
    if sum(map(len, value)) > MAX_VERTICES:
        raise ValueError('compound polygons are limited to 1024 anchors')
    result = []
    for raw in value:
        ring = []
        for p in raw:
            if (not isinstance(p, list) or len(p) != 2 or any(
                    isinstance(v, bool) or not isinstance(v, (str, int, float)) or
                    isinstance(v, str) and not DECIMAL.fullmatch(v.strip(' \t\n\r\f\v')) for v in p)):
                raise ValueError('invalid compound ring point')
            try:
                point = [float(v) for v in p]
            except (ValueError, OverflowError) as exc:
                raise ValueError('invalid compound ring point') from exc
            if any(not math.isfinite(v) or abs(v) > 1 for v in point):
                raise ValueError('compound coordinates must be finite and within the local frame')
            ring.append(point)
        if abs(area(ring)) <= EPS:
            raise ValueError('compound ring has no safely resolved filled area')
        for i, (a, b) in enumerate(zip(ring, ring[1:] + ring[:1])):
            if math.hypot(a[0] - b[0], a[1] - b[1]) <= EPS:
                raise ValueError('compound ring has coincident anchors')
            for j in range(i + 1, len(ring)):
                if j == i + 1 or i == 0 and j == len(ring) - 1:
                    continue
                if _touch(a, b, ring[j], ring[(j + 1) % len(ring)]):
                    raise ValueError('compound rings must be simple, non-touching boundaries')
        for other in result:
            if any(_touch(a, b, c, d) for a, b in zip(ring, ring[1:] + ring[:1])
                   for c, d in zip(other, other[1:] + other[:1])):
                raise ValueError('compound rings cannot cross or touch each other')
        result.append(ring)
    return result
