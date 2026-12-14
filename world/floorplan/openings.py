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


LOCKED = {'tomb', 'reliquary', 'strongroom', 'captain', 'brig', 'magazine', 'engine','armoury', 'treasury', 'cell', 'cellar_cells', 'interrogation', 'vault', 'sanctum', 'warden'}
PRIVATE = {'bedchamber', 'kitchen', 'laboratory', 'study', 'wine_cellar', 'storeroom', 'store'}


def wall(segment):
    return dict(**segment, thickness_ft=1, material='wall.ashlar', openings=[], rim=None)


def _type(a, b, architecture):
    if architecture == 'mine':
        return 'timbered', 'open'
    if architecture == 'vessel' and not LOCKED.intersection((a, b)):
        return 'door', 'closed'
    if 'cell' in (a, b):
        return 'portcullis', 'locked'
    if LOCKED.intersection((a, b)):
        return 'door', 'locked'
    if PRIVATE.intersection((a, b)) or b == 'outside':
        return 'door', 'closed'
    return ('arch' if architecture == 'temple' or 'passage' in (a, b) else 'open'), 'open'


def connect(level, graph, architecture, a, b, path, angle):
    """Cut one opening on the longest usable run of a shared boundary."""
    walls = [wall(dict(line=[p, q])) for p, q in zip(path, path[1:]) if p != q]
    if architecture == 'mine':
        for part in walls:
            part.update(material='wall.timber', rim={'noise': .3})
    level['walls'].extend(walls)
    if (a, b) not in graph.links:
        return
    kind, state = _type(graph.purposes[a], graph.purposes[b], architecture)
    axis = int(abs(angle) == 90)
    part = max(walls, key=lambda w: abs(w['line'][1][axis] - w['line'][0][axis]))
    p, q = part['line']
    lo, hi = sorted([p[axis], q[axis]])
    start, stop = math.ceil(lo-1e-6), math.floor(hi+1e-6)
    if stop <= start:
        raise ValueError('Leave a full square for the doorway.')
    width = min(graph.width, max(1, stop-start-2)) if state == 'open' else 1
    if a == graph.head and state == 'open' and b == 'hall':
        width = graph.width
    at = list(p)
    at[axis] = (start + stop - width)//2 + width/2
    t = (at[axis] - p[axis]) / (q[axis] - p[axis])
    part['openings'].append(dict(t=t, width_ft=5*width, kind='door'))
    level['edges'].append(dict(a=a, b=b, at=at, width_sq=width, state=state, kind=kind, angle=angle))


def entrance(level, room, x):
    """Put the entrance across the far end of the passage, tangent to the rim."""
    hits = []
    for part in level['walls'][:len(level['outline'])]:
        if part.get('arc'):
            cx, cy, r, start, end = part['arc']
            angle = math.acos((x-cx)/r)
            t = ((angle-start) % math.tau) / (end-start)
            y = cy + r * math.sin(angle)
            turn = math.degrees(angle) - 90
        else:
            (a, b), (u, v) = part['line']
            if a == u or not min(a, u) <= x <= max(a, u):
                continue
            t = (x-a)/(u-a)
            y = b + t*(v-b)
            turn = math.degrees(math.atan((v-b)/(u-a)))
        hits.append((y, t, turn, part))
    y, t, angle, part = max(hits, key=lambda hit: hit[0])
    part['openings'].append(dict(t=t, width_ft=5, kind='door'))
    level['edges'].append(dict(a=room, b='outside', at=[x, y], width_sq=1, state='closed',
                               kind='door', angle=angle))
