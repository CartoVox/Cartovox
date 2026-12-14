"""Geometry in five-foot squares. Positive angles run clockwise on the sheet."""
import math


def sample(arc):
    """Chord approximation used only by readers without circular walls."""
    x, y, radius, start, end = arc
    n = max(1, math.ceil(abs(end - start) / (math.pi / 32)))
    return [[round(x + radius * math.cos(start + (end - start) * i / n), 7),
             round(y + radius * math.sin(start + (end - start) * i / n), 7)] for i in range(n + 1)]


def points(shape):
    if shape['type'] == 'circle':
        return sample([*shape['c'], shape['r'], 0, math.tau])[:-1]
    return shape['points']


def sides(vertices):
    return zip(vertices, vertices[1:] + vertices[:1])


def area(shape):
    if shape['type'] == 'circle':
        return math.pi * shape['r'] ** 2
    return abs(sum(x * v - u * y for (x, y), (u, v) in sides(points(shape)))) / 2


def contains(vertices, x, y):
    """Even-odd test, including for concave room floors."""
    return sum((b > y) != (d > y) and x < a + (y - b) * (c - a) / (d - b)
               for (a, b), (c, d) in sides(vertices)) % 2 == 1


def plate(kind, columns, outline):
    """Return the analytic envelope, its clip polygon and optional exact circle."""
    mid = columns / 2
    if not outline:
        if kind == 'tower':
            outline = [{'arc': [mid, mid, mid-1, 0, math.tau]}]
        else:
            a, b = 2, columns - 2
            cut = 2 if kind == 'keep' else 0
            ring = ([[a+cut, a], [b-cut, a], [b, a+cut], [b, b-cut],
                     [b-cut, b], [a+cut, b], [a, b-cut], [a, a+cut]]
                    if cut else [[a, a], [b, a], [b, b], [a, b]])
            outline = [dict(line=[p, q]) for p, q in sides(ring)]
    if len(outline) == 1 and outline[0].get('arc'):
        x, y, r, start, end = outline[0]['arc']
        if not math.isclose(end-start, math.tau):
            raise ValueError('Supply a complete circle.')
        return outline, sample(outline[0]['arc'])[:-1], dict(type='circle', c=[x, y], r=r)
    if not isinstance(outline[0], dict):
        outline = [dict(line=[list(p), list(q)]) for p, q in sides(outline)]
    ring = [s['line'][0] for s in outline]
    turns = set()
    for i, (p, q) in enumerate(sides(ring)):
        if outline[i]['line'][1] != q:
            raise ValueError('Close the outline before planning.')
        a, b = ring[i-1]
        cross = (p[0]-a)*(q[1]-p[1]) - (p[1]-b)*(q[0]-p[0])
        if cross:
            turns.add(cross > 0)
    if len(turns) != 1:
        raise ValueError('Use a convex outline or supply the rooms directly.')
    return outline, ring, None


def clipped(points, ring):
    from ..city_fabric import clip_to_convex
    clipped = clip_to_convex(points, ring)
    result = []
    for x, y in clipped:
        pt = [round(x, 7), round(y, 7)]
        if not result or pt != result[-1]:
            result.append(pt)
    if result and result[0] == result[-1]:
        result.pop()
    if len(result) < 3:
        raise ValueError('The rooms do not fit inside this outline.')
    return dict(type='poly', points=result)


def span(ring, value, axis):
    """Bounds along the other axis at a vertical or horizontal cut."""
    hits = []
    for p, q in sides(ring):
        a, b = p[axis], q[axis]
        if a != b and min(a, b) <= value <= max(a, b):
            hits.append(p[1-axis] + (value-a)/(b-a) * (q[1-axis]-p[1-axis]))
    if not hits:
        raise ValueError('The passage falls outside the outline.')
    return min(hits), max(hits)
