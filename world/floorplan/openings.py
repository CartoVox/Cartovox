"""Cut gaps in wall runs. Graph edges specify what, if anything, spans each gap."""
import math

from .shapes import sample


def runs(wall):
    """Yield only solid segments, in order, retaining arcs until conversion."""
    arc = wall.get('arc')
    if arc:
        x, y, r, start, end = arc
        length = r * abs(end - start)

        def segment(a, b):
            return sample([x, y, r, start + a * (end - start), start + b * (end - start)])
    else:
        p, q = wall['line']
        length = math.dist(p, q)

        def segment(a, b):
            return [[u + t * (v - u) for u, v in zip(p, q)] for t in (a, b)]

    cursor = 0
    for hole in sorted(wall['openings'], key=lambda o: o['t']):
        half = hole['width_ft'] / (10 * length)
        if hole['t'] - half > cursor + 1e-7:
            yield segment(cursor, hole['t'] - half)
        cursor = hole['t'] + half
    if cursor < 1 - 1e-7:
        yield segment(cursor, 1)
