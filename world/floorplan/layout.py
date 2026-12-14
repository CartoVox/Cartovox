"""Fit adjoining wings to an envelope, with a common end room and a clear spine."""
import math
import random

from . import corridors, openings, shapes


def _partition(x, inner, y, style, direction):
    """One profile serves both neighbours, so even stepped joins tile exactly."""
    outside = [x, y]
    inside = [inner, y]
    step = 1 if x < inner else -1
    notch = inner - step * 2
    if style == 'L':
        return [outside, [notch, y], [notch, y+direction], [inner, y+direction]]
    if style == 'T':
        far = x + 2*step
        return [outside, [far, y], [far, y+direction], [notch, y+direction], [notch, y], inside]
    return [outside, inside]


def _divide(level, graph, ring, kind, rng):
    xs, ys = zip(*ring)
    left, right, top, bottom = min(xs), max(xs), min(ys), max(ys)
    width = graph.width
    start = math.floor((left+right-width)/2)
    # Move the spine as well as changing its width. Keep enough space
    # for the smaller wing and its doorway, even under a curved perimeter.
    margin = 5 if kind == 'tower' else 4
    slack = min(2, int((right-left-width)/2) - margin)
    if slack > 0:
        start += rng.randint(-slack, slack)
    end = start + width
    cut = top
    rooms = {}
    if graph.head:
        tallest = max(map(len, graph.wings))
        fraction = {'nave': .52, 'great_hall': .44, 'roof': .72, 'observatory': .62}.get(graph.purposes[graph.head], .34)
        cut = min(bottom-3*tallest, round(top + fraction*(bottom-top)) + rng.randrange(-1, 2))
        if cut-top < 3:
            raise ValueError('Leave three squares for the end room.')
        rooms[graph.head] = shapes.clipped([[left, top], [right, top], [right, cut], [left, cut]], ring)
        openings.connect(level, graph, kind, graph.head, 'hall', [[start, cut], [end, cut]], 0)

    rooms['hall'] = shapes.clipped([[start, cut], [end, cut], [end, bottom], [start, bottom]], ring)
    for wing, x, inner, angle in zip(graph.wings, (left, right), (start, end), (-90, 90)):
        depth = (bottom-cut)/len(wing)
        if depth < 3 or abs(x-inner) < 3:
            raise ValueError('Leave three squares per room beside the passage.')
        lo, hi = shapes.span(ring, inner, 0)
        previous = [[x, cut], [inner, cut]]
        for i, key in enumerate(wing):
            y = round(cut + depth*(i+1))
            style = 'rect'
            if i == len(wing)-1:
                y = bottom
            elif depth >= 4 and abs(x-inner) >= 6:
                style = rng.choice(['L', 'T'])
            following = _partition(x, inner, y, style, rng.choice([-1, 1]))
            rooms[key] = shapes.clipped(previous + following[::-1], ring)
            if i or graph.head:
                boundary = previous.copy()
                boundary[0] = [shapes.span(ring, previous[0][1], 1)[int(x == right)], previous[0][1]]
                openings.connect(level, graph, kind, wing[i-1] if i else graph.head, key, boundary, 0)
            openings.connect(level, graph, kind, key, 'hall',
                             [[inner, max(lo, previous[-1][1])], [inner, min(hi, following[-1][1])]], angle)
            previous = following
    return rooms, start + .5


def _floor(program, spec, index, outline, brief, ruin, rng):
    kind, columns = program['kind'], program['columns']
    graph = corridors.graph(spec, brief, rng)
    segments, ring, circle = shapes.plate(kind, columns, outline)
    level = dict(id=f'L{index}', index=index, name=spec['name'], columns=columns,
                 elevation_ft=(program['entry'] - index)*10, footprint='shared', outline=segments,
                 rooms=[], edges=[], walls=[openings.wall(s) for s in segments],
                 stairs=[], furniture=[], clutter=[], lights=[])
    if graph.wings:
        rooms, x = _divide(level, graph, ring, kind, rng)
    else:
        rooms = {graph.head: circle or dict(type='poly', points=ring)}
        x = math.floor(sum(p[0] for p in ring)/len(ring)) + .5
    if index == program['entry'] and kind != 'mine':
        openings.entrance(level, 'hall' if graph.wings else graph.head, x)
    for key, purpose in graph.purposes.items():
        shape = rooms[key]
        tags = ['pillared'] if purpose in ('great_hall', 'taproom') else []
        if purpose in ('nave', 'baptistry', 'drowned_crypt', 'sunken_sanctum', 'flooded_drift'):
            tags.append('deep' if index >= 2 else 'shallow')
        level['rooms'].append(dict(id=key, purpose=purpose, shape=shape, area_sq=shapes.area(shape),
                                   focal='', ruin=ruin, tags=tags))
    # In a round tower a cross-wall can meet the spiral stair from any
    # quarter. Turn the partitions around the unchanged circular curtain.
    if circle and graph.wings and index != program['entry'] and not outline:
        turns = rng.randrange(4)

        def turn(point):
            x, y = point
            for _ in range(turns):
                x, y = columns-y, x
            return [x, y]

        for room in level['rooms']:
            shape = room['shape']
            shape['points'] = [turn(p) for p in shape['points']]
        for wall in level['walls']:
            if wall.get('line'):
                wall['line'] = [turn(p) for p in wall['line']]
        for edge in level['edges']:
            edge['at'] = turn(edge['at'])
            edge['angle'] = (edge['angle'] + 90*turns + 180) % 360 - 180
    return level


def cells(level):
    """Grid projection for stairs, furnishing and the existing site/key reader."""
    result = {}
    for room in level['rooms']:
        ring = shapes.points(room['shape'])
        xs, ys = zip(*ring)
        for y in range(math.floor(min(ys)), math.ceil(max(ys))):
            for x in range(math.floor(min(xs)), math.ceil(max(xs))):
                if shapes.contains(ring, x+.5, y+.5):
                    result[x, y] = room['id']
    return result


def thresholds(level):
    """Clear the full landing on both sides of each opening."""
    reserved = set()
    for edge in level['edges']:
        x, y = edge['at']
        w = edge['width_sq']
        for i in range(w):
            for d in (-.5, .5):
                delta = i + .5 - w/2
                a, b = (d, delta) if abs(edge['angle']) == 90 else (delta, d)
                reserved.add((math.floor(x+a), math.floor(y+b)))
    return reserved


def _stairs(program, levels, grids, reserved):
    flights = program.get('flights', [(i, i+1, 'Stair') for i in range(len(levels)-1)])
    mid = program['columns']//2
    for i, (a, b, name) in enumerate(flights):
        candidates = (grids[a].keys() & grids[b].keys()) - reserved[a] - reserved[b]
        if not candidates:
            raise ValueError('Leave a shared landing for the stair.')
        # Adjacent flights prefer the circulation spine. Service routes
        # approach from a separate wing. A prison hatch starts in a cell.
        source = program.get('hatch_from')
        rooms = {room['id'] for room in levels[a]['rooms'] if room['purpose'] == source}
        hatch = any(grids[a][p] in rooms for p in candidates)
        secondary = i >= len(levels)-1
        target = (mid+4 if secondary else mid, mid+2 if i % 2 else mid-2)

        def score(point):
            x, y = point
            on_spine = grids[a][point] == 'hall' and grids[b][point] == 'hall'
            penalty = grids[a][point] not in rooms if hatch else on_spine == secondary
            return penalty, (x-target[0])**2 + (y-target[1])**2, x, y

        x, y = min(candidates, key=score)
        for here, other in ((a, b), (b, a)):
            reserved[here].add((x, y))
            levels[here]['stairs'].append(dict(id=f's{i}-{here}', x=x+.5, y=y+.5, name=name,
                                               kind='trapdoor' if b-a > 1 or hatch or i in program.get('hatches', ()) else 'stairs',
                                               to=dict(level=f'L{other}', stair=f's{i}-{other}')))


def build(program, seed, outline, brief, ruin):
    if program.get('vessel'):
        from . import decks
        return decks.levels(program['kind'], seed)
    from .furnish import furnish
    rng = random.Random(seed)
    levels = [_floor(program, spec, i, outline, brief, ruin, rng) for i, spec in enumerate(program['floors'])]
    grids = [cells(level) for level in levels]
    reserved = [thresholds(level) for level in levels]
    _stairs(program, levels, grids, reserved)
    if program.get('surface'):
        layer = program['entry']
        grid = grids[layer]
        landing = min((p for p in grid.keys()-reserved[layer] if grid[p] == 'r1'),
                      key=lambda p: (abs(p[0]-program['columns']//2), -p[1], p[0]))
        reserved[layer].add(landing)
        levels[layer]['furniture'].append(dict(prop='stairs', name=program['surface'], x=landing[0]+.5,
                                               y=landing[1]+.5, room='r1', size_sq=1, angle=0, variant=0))
    for level, grid, clear in zip(levels, grids, reserved):
        furnish(level, grid, clear, rng)
    return levels
