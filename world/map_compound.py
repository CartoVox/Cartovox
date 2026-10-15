"""Bounded compound artwork: straight or cubic rings, even-odd fill, no flattened holes."""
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


#: Boxes this far apart on x or y hold edges that cannot `_touch` (it allows
#: EPS) and convex hulls at least this far apart, where `_separated` finds a
#: gap of at least this over sqrt(2) on an edge direction or normal it tests,
#: again over EPS: such pairs need no test. Mirrors NEAR in render-curves.js.
NEAR = 1e-9


def _near_pairs(boxes, margin):
    """Index pairs (i < j) of (min x, min y, max x, max y) boxes no farther
    apart than `margin` on either axis, found by a sweep along the axis the
    boxes span least rather than by comparing every box with every other."""
    axis = 0 if sum(b[2] - b[0] for b in boxes) <= sum(b[3] - b[1] for b in boxes) else 1
    order = sorted(range(len(boxes)), key=lambda i: boxes[i][axis])
    for n, i in enumerate(order):
        a = boxes[i]
        for m in range(n + 1, len(order)):
            j = order[m]
            b = boxes[j]
            if b[axis] - a[axis + 2] > margin:
                break
            if b[1 - axis] - a[3 - axis] <= margin and a[1 - axis] - b[3 - axis] <= margin:
                yield (i, j) if i < j else (j, i)


def _ring(raw):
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
    return ring


def clean_rings(value, kind, points, handles):
    if not isinstance(value, list) or not 1 <= len(value) <= MAX_RINGS:
        raise ValueError('compound polygons need 1–32 rings')
    if kind != 'polygon' or points or handles:
        raise ValueError('compound polygons use rings, without single-ring points or cubic handles')
    if any(not isinstance(ring, list) or not 3 <= len(ring) <= 256 for ring in value):
        raise ValueError('compound rings need 3–256 anchors each')
    if sum(map(len, value)) > MAX_VERTICES:
        raise ValueError('compound polygons are limited to 1024 anchors')
    result, faults = [], []
    for raw in value:
        try:
            result.append(_ring(raw))
        except ValueError as exc:
            faults.append((len(result), -1, 0, exc))
            break
    # The message is the first fault the pair-by-pair check met: ring by
    # ring, each edge's coincident anchors or contact further along its own
    # ring, and only then the ring's contact with an earlier ring. Rings
    # before a malformed one are read, and edges are compared only where
    # their boxes come near (`_touch` is False beyond EPS).
    edges = [(k, i, a, b) for k, ring in enumerate(result) for i, (a, b) in enumerate(zip(ring, ring[1:] + ring[:1]))]
    faults += [(k, i, 0, 'compound ring has coincident anchors')
               for k, i, a, b in edges if math.hypot(a[0] - b[0], a[1] - b[1]) <= EPS]
    boxes = [(min(a[0], b[0]), min(a[1], b[1]), max(a[0], b[0]), max(a[1], b[1])) for _, _, a, b in edges]
    for x, y in _near_pairs(boxes, NEAR):
        k, i, a, b = edges[x]
        l, j, c, d = edges[y]
        if k == l and (j == i + 1 or i == 0 and j == len(result[k]) - 1) or not _touch(a, b, c, d):
            continue
        faults.append((k, i, 1, 'compound rings must be simple, non-touching boundaries') if k == l
                      else (l, math.inf, 2, 'compound rings cannot cross or touch each other'))
    if faults:
        fault = min(faults, key=lambda f: f[:3])[3]
        raise fault if isinstance(fault, ValueError) else ValueError(fault)
    return result


def _hull(points):
    points = sorted(set(tuple(p) for p in points))
    def cross(a, b, c):
        return (b[0]-a[0])*(c[1]-a[1])-(b[1]-a[1])*(c[0]-a[0])
    def half(values):
        result = []
        for point in values:
            while len(result) > 1 and cross(result[-2], result[-1], point) <= 0:
                result.pop()
            result.append(point)
        return result
    return half(points)[:-1] + half(points[::-1])[:-1]


def _separated(a, b, adjacent):
    for polygon in (a, b):
        for p, q in zip(polygon, polygon[1:] + polygon[:1]):
            dx, dy = q[0]-p[0], q[1]-p[1]
            length = math.hypot(dx, dy)
            if not length:
                continue
            for nx, ny in ((dx/length, dy/length), (-dy/length, dx/length)):
                x = [p[0]*nx+p[1]*ny for p in a]
                y = [p[0]*nx+p[1]*ny for p in b]
                gap = max(min(y)-max(x), min(x)-max(y))
                if not adjacent and gap > EPS:
                    return True
                if adjacent and gap >= -1e-12:
                    forward = min(y)-max(x) >= min(x)-max(y)
                    edge_a, edge_b = (max(x), min(y)) if forward else (min(x), max(y))
                    aa = [-p[0]*ny+p[1]*nx for p, at in zip(a, x) if abs(at-edge_a)<=EPS]
                    bb = [-p[0]*ny+p[1]*nx for p, at in zip(b, y) if abs(at-edge_b)<=EPS]
                    if min(max(aa), max(bb))-max(min(aa), min(bb)) <= EPS:
                        return True
    return False


def clean_ring_handles(value, rings):
    """Certify disjoint cubic control hulls, with monotonic chord progress.

    The complete Bezier segment stays in its hull. Separating all hulls
    certifies the continuous boundaries, rather than relying on samples to
    miss a short crossing. Conservative refusals are intentional.
    """
    from .map_curves import clean_handles
    if not isinstance(value, list) or value and len(value) != len(rings):
        raise ValueError('compound handles need one list per ring')
    if not value:
        return []
    for h in value:
        if isinstance(h, list):
            for pair in h:
                if isinstance(pair, list):
                    for point in pair:
                        if isinstance(point, list) and any(isinstance(v, str) and not DECIMAL.fullmatch(v.strip(' \t\n\r\f\v')) for v in point):
                            raise ValueError('compound handle coordinates must be finite decimal numbers')
    handles = [clean_handles(h, 'polygon', ring) for h, ring in zip(value, rings)]
    if sum(map(len, handles)) > 256:
        raise ValueError('compound curves are limited to 256 curved anchors (64 per ring)')
    if not any(handles):
        return []
    edges = []
    for k, ring in enumerate(rings):
        for i, p in enumerate(ring):
            q = ring[(i+1) % len(ring)]
            quad = [p, handles[k][i][1], handles[k][(i+1) % len(ring)][0], q] if handles[k] else [p, q]
            if handles[k]:
                dx, dy = q[0]-p[0], q[1]-p[1]
                length2 = dx*dx+dy*dy
                t = [((v[0]-p[0])*dx+(v[1]-p[1])*dy)/length2 for v in quad[1:3]]
                if t[0]<0 or t[1]>1 or t[0]>t[1]:
                    raise ValueError('compound cubic handles must progress along their segment; loops and backtracking are unsupported')
            edges.append((k, i, _hull(quad)))
    # Neighbours share an anchor, so their boxes always meet and are tested.
    boxes = [(min(p[0] for p in h), min(p[1] for p in h), max(p[0] for p in h), max(p[1] for p in h))
             for _, _, h in edges]
    for i, j in _near_pairs(boxes, NEAR):
        k, index, a = edges[i]
        l, other, b = edges[j]
        adjacent = k == l and (other == index+1 or index == 0 and other == len(rings[k])-1)
        if not _separated(a, b, adjacent):
            raise ValueError('compound cubic control hulls cross, touch or cannot be separated safely; shorten the handles')
    return handles


def clean_ring_links(value, handles, rings):
    from .map_curves import clean_linked_handles
    if (not isinstance(value, list) or value and (not handles or len(value) != len(rings))):
        raise ValueError('compound linked tangents need one list per ring')
    if not value:
        return []
    links = [clean_linked_handles(v, h, ring) for v, h, ring in zip(value, handles, rings)]
    return links if any(links) else []
