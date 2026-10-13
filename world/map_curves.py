"""Bounded cubic drawing geometry, sampled before clipping for seamless tiles."""
import numpy as np


def clean_linked_handles(value, handles, points):
    """Optional author editing policy; it never retunes saved geometry."""
    if (not isinstance(value, list) or any(type(flag) is not bool for flag in value)
            or (value and (not handles or len(value) != len(points)))):
        raise ValueError('linked tangents need one true/false flag per curved anchor')
    return list(value) if any(value) else []


def clean_handles(value, kind, points):
    from .cartography import _number
    if not isinstance(value, list):
        raise ValueError('curve handles must be a list')
    if not value:
        return []
    minimum = 3 if kind == 'polygon' else 2
    if kind not in ('path', 'polygon') or not minimum <= len(points) <= 64 or len(value) != len(points):
        raise ValueError('curves need matching handles for 2–64 anchors (3 for polygons)')
    result = []
    for pair in value:
        if not isinstance(pair, list) or len(pair) != 2:
            raise ValueError('each anchor needs incoming and outgoing handles')
        clean = []
        for point in pair:
            if not isinstance(point, list) or len(point) != 2 or any(isinstance(v, bool) for v in point):
                raise ValueError('invalid curve handle')
            clean.append([_number(v, -1, 1, 'curve handle') for v in point])
        result.append(clean)
    return result


def segments(points, handles, closed=False):
    """Cubic control quads (anchor, out handle, in handle, next anchor)."""
    for i in range(len(points) if closed else len(points) - 1):
        j = (i + 1) % len(points)
        yield np.asarray([points[i], handles[i][1], handles[j][0], points[j]], dtype=float)


def flatten(points, handles, closed=False, tolerance=.25):
    """Polyline within ``tolerance`` of the curve, by recursive subdivision."""
    result = [np.asarray(points[0], dtype=float)]

    def visit(p, depth=0):
        # Control polygon length bounds both loops and curves with coincident ends.
        delta = p[3] - p[0]
        expected = np.array([p[0] + delta / 3, p[0] + delta * 2 / 3])
        if depth >= 12 or np.max(np.linalg.norm(p[1:3] - expected, axis=1)) <= tolerance:
            result.append(p[3])
            return
        a = (p[:-1] + p[1:]) / 2
        b = (a[:-1] + a[1:]) / 2
        c = (b[0] + b[1]) / 2
        visit(np.array([p[0], a[0], b[0], c]), depth + 1)
        visit(np.array([c, b[1], a[2], p[3]]), depth + 1)

    for segment in segments(points, handles, closed):
        visit(segment)
    return np.asarray(result)


def svg_path(points, handles, closed=False):
    def xy(p):
        return f'{p[0]:.6f},{p[1]:.6f}'

    commands = ['M ' + xy(points[0])]
    commands.extend('C ' + ' '.join(xy(p) for p in s[1:]) for s in segments(points, handles, closed))
    if closed:
        commands.append('Z')
    return ' '.join(commands)
