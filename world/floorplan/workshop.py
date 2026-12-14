"""Stateless proposals for Scene Studio. The browser installs one undoable edit."""
import math
import random

from . import brief, openings, plan, to_scene
from .corridors import Graph
from .furnish import furnish
from .layout import cells, thresholds

LOOK = {'floor': '#cbbfa8', 'wall': '#3b3128'}


def _room(key, purpose, left, top, right, bottom, ruin=0, tags=None):
    points = [[left, top], [right, top], [right, bottom], [left, bottom]]
    return dict(id=key, purpose=purpose, shape=dict(type='poly', points=points), focal='',
                area_sq=(right-left)*(bottom-top), ruin=ruin, tags=tags or [])


def _cross_passage(level, graph, architecture, pairs, rng):
    """Connect neighbouring rooms a second way, away from the main gallery."""
    possible = [(a, b) for a, b in pairs if min(a['depth'], b['depth']) >= 3]
    if not possible:
        return
    a, b = rng.choice(possible)
    x, end = a['right'], b['left']
    distance = rng.randint(2, min(a['depth'], b['depth'])-1)
    y = a['near'] - distance if a['above'] else a['near'] + distance - 1
    graph.purposes['return'] = 'passage'
    level['rooms'].append(_room('return', 'passage', x, y, end, y+1))
    for height in (y, y+1):
        level['walls'].append(openings.wall(dict(line=[[x, height], [end, height]])))
    for room, side, angle in ((a, a['east'], -90), (b, b['west'], 90)):
        level['walls'].remove(side)
        graph.links.add((room['id'], 'return'))
        openings.connect(level, graph, architecture, room['id'], 'return', side['line'], angle)
        wall = level['walls'][-1]
        (u, v), (_, w) = wall['line']
        wall['openings'][0].update(t=(y+.5-v)/(w-v), width_ft=5)
        level['edges'][-1].update(at=[u, y+.5], width_sq=1)


def dungeon(text, seed, columns, rows):
    """Fit rooms in opposing banks. Keep a continuous passage between them."""
    request = brief.read(text)
    rng = random.Random(seed)
    depth = math.floor(rows)
    width = rng.randint(1, min(3, max(1, depth-6)))
    banks = 2 if depth >= 6+width else 1
    count = min(request['rooms'], banks*((columns-1)//3)) if depth >= 4 else 0
    if not count:
        return None, request
    # On the smallest sheet use its last square for the gallery.
    if banks == 1:
        width = 1
        cut = depth-1
    else:
        cut = (depth-width)//2
    slots = math.ceil(count/banks)
    span = min(columns-2, slots*11-1)
    first = (columns-span)//2
    last = first+span
    gallery = _room('hall', 'passage', first, cut, last, cut+width)
    level = dict(id='L0', index=0, name='Dungeon', columns=columns, rows=rows, footprint='own',
                 elevation_ft=0, rooms=[gallery], edges=[], walls=[], stairs=[], lights=[], furniture=[], clutter=[])
    graph = Graph('', [], {'hall': 'passage'}, set(), width)
    architecture = dict(mine='mine', shrine='temple').get(request['theme'], 'dungeon')
    pairs = []
    for bank in range(2):
        previous = None
        y = cut if not bank else cut+width
        cursor = first
        for slot in range(slots):
            i = slot*banks+bank
            if bank >= banks or i >= count:
                break
            a = first + (span+1)*slot//slots
            b = first + (span+1)*(slot+1)//slots - 1
            available = min(11, cut-1 if not bank else depth-y-1)
            length = rng.randint(max(2, available-3), available)
            a += rng.randint(0, min(2, b-a-2))
            far = y + (length if bank else -length)
            key = f'd{i}'
            use = request['uses'][i]
            wet = request['flooded'] and i%2 == 0
            room = _room(key, use, a, min(y, far), b, max(y, far),
                         int(request['ruined']), ['shallow'] if wet else [])
            level['rooms'].append(room)
            graph.purposes[key] = use
            graph.links.add((key, 'hall'))
            if cursor < a:
                level['walls'].append(openings.wall(dict(line=[[cursor, y], [a, y]])))
            path = [[a, y], [a, far], [b, far], [b, y]]
            level['walls'].extend(openings.wall(dict(line=[p, q])) for p, q in zip(path, path[1:]))
            current = dict(id=key, left=a, right=b, near=y, depth=length, above=not bank,
                           west=level['walls'][-3], east=level['walls'][-1])
            if previous:
                pairs.append((previous, current))
            previous = current
            openings.connect(level, graph, architecture, key, 'hall', [[a, y], [b, y]], 180 if bank else 0)
            cursor = b
        if cursor < last:
            level['walls'].append(openings.wall(dict(line=[[cursor, y], [last, y]])))
    for x in (first, last):
        level['walls'].append(openings.wall(dict(line=[[x, cut], [x, cut+width]])))
    level['rooms'][1:] = sorted(level['rooms'][1:], key=lambda r: int(r['id'][1:]))
    _cross_passage(level, graph, architecture, pairs, rng)
    level['outline'] = [dict(line=w['line']) for w in level['walls'] if not w['openings']]
    furnish(level, cells(level), thresholds(level), rng)
    return plan(dict(kind=architecture, levels=[level]), seed=seed), request


def room_objects(use, grid, columns, rows, seed):
    """Furnish the cells the author actually drew, including rounded rooms."""
    if not grid:
        return []
    xs, ys = zip(*grid)
    room = _room('r1', use, min(xs), min(ys), max(xs)+1, max(ys)+1)
    room['area_sq'] = min(len(grid), 160)
    level = dict(id='L0', rooms=[room], columns=columns, rows=rows, edges=[], walls=[], stairs=[],
                 lights=[], furniture=[], clutter=[])
    furnish(level, dict.fromkeys(grid, 'r1'), set(), random.Random(seed))
    return to_scene(dict(levels=[level]), level, look=LOOK)['objects'][1:]


def propose(body):
    from ..map_scene import MAX_LOCAL_COLUMNS, ratio
    seed, columns = body.get('seed'), body.get('columns')
    if type(seed) is not int or not 0 <= seed < 2**32 \
            or type(columns) is not int or not 2 <= columns <= MAX_LOCAL_COLUMNS:
        raise ValueError('Invalid grid or seed.')
    across, down = ratio(body.get('canvas', 'square'))
    rows = columns * down / across
    action = body.get('action')
    if action == 'cave':
        from .rock import cave, FLOORS
        kind = body['kind']
        if kind not in FLOORS:
            raise ValueError('Invalid cave kind.')
        return dict(objects=cave(kind, seed, 12, 2, columns=columns, rows=rows, starter=True)['objects'])
    if action == 'furnish':
        keys = body['cells']
        if not isinstance(keys, list) or len(keys) > 20000 or body['use'] not in brief.MIX:
            raise ValueError('Invalid room.')
        grid = set()
        for pair in keys:
            x, y = pair
            if type(x) is not int or type(y) is not int or not (0 <= x < columns and 0 <= y < rows):
                raise ValueError('Invalid room coordinate.')
            grid.add((x, y))
        return dict(objects=room_objects(body['use'], grid, columns, rows, seed))
    text = body.get('text', '')
    if action != 'dungeon' or not isinstance(text, str) or len(text) > 1000:
        raise ValueError('Invalid dungeon brief.')
    proposal, request = dungeon(text, seed, columns, rows)
    if proposal is None:
        return dict(rooms=[], objects=[])
    layer = proposal['levels'][0]
    rooms = [dict(id=r['id'], use=r['purpose']) for r in layer['rooms'] if r['purpose'] != 'passage']
    return dict(brief=request, rooms=rooms, unlaid=request['uses'][len(rooms):]+request['left'],
                objects=to_scene(proposal, 0, look=LOOK)['objects'])
