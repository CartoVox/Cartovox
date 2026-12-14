"""Deck programs with the original sampled vessel outlines and shared fittings."""
import math
import random

from ..city_fabric import shrink_polygon
from . import shapes, openings
from .corridors import Graph
from .layout import cells, thresholds
from .furnish import furnish


#: Each vessel: its grid, its length and beam in cells, the half-beam along
#: its length (stern at 0, bow at 1), its decks (stern to bow, a band's
#: two uses split port and starboard), its masts and its ladders.
VESSEL_PLANS = {
    'galleon': {'cols': 34, 'length': 28, 'beam': 8, 'shape': 'galleon',
                'decks': [('Main deck', [(.2, ('captain', 'chartroom')), (.8, 'deck'), (1, 'forecastle')]),
                          ('Gun deck', [(.18, 'wardroom'), (.82, 'gundeck'), (1, 'galley')]),
                          ('Lower hold', [(.16, 'magazine'), (.5, 'hold'), (.8, 'berth'), (1, ('brig', 'sail_locker'))])],
                'masts': [(.3, 'Mizzenmast'), (.55, 'Mainmast'), (.79, 'Foremast')],
                'links': [(0, 1, .5, -1, 'trapdoor', 'Main hatch'), (0, 1, .24, 1, 'stairs', 'Aft companionway'),
                          (1, 2, .42, 1, 'trapdoor', 'Cargo hatch'), (1, 2, .7, -1, 'stairs', 'Fore ladder'),
                          (0, 2, .64, 1, 'trapdoor', 'Hoist well')]},
    'caravel': {'cols': 24, 'length': 18, 'beam': 6, 'shape': 'galleon',
                'decks': [('Main deck', [(.26, 'captain'), (.82, 'deck'), (1, 'forecastle')]),
                          ('Hold', [(.3, 'berth'), (.8, 'hold'), (1, 'stores')])],
                'masts': [(.4, 'Mainmast'), (.72, 'Foremast')],
                'links': [(0, 1, .55, -1, 'trapdoor', 'Main hatch'), (0, 1, .3, 1, 'stairs', 'Aft ladder')]},
    'longship': {'cols': 24, 'length': 20, 'beam': 4, 'shape': 'longship',
                 'decks': [('Deck', [(.14, 'steering'), (.86, 'rowing'), (1, 'prow')])],
                 'masts': [(.5, 'Mast')], 'links': []},
    'barge': {'cols': 24, 'length': 20, 'beam': 5, 'shape': 'barge',
              'decks': [('Deck', [(.26, 'bargee'), (1, 'cargo_deck')]),
                        ('Hold', [(.3, 'berth'), (1, 'hold')])],
              'masts': [(.6, 'Mast')],
              'links': [(0, 1, .62, -1, 'trapdoor', 'Cargo hatch'), (0, 1, .16, 1, 'stairs', 'Cabin ladder')]},
    'airship': {'cols': 34, 'length': 28, 'beam': 7, 'shape': 'airship',
                'decks': [('Promenade deck', [(.22, 'captain'), (.82, 'promenade'), (1, 'bridge')]),
                          ('Cargo deck', [(.26, 'crew'), (.72, 'cargo_bay'), (1, 'galley')]),
                          ('Engine gondola', [(.36, 'engine'), (.66, 'workshop'), (1, 'stores')])],
                'masts': [],
                'links': [(0, 1, .3, 1, 'stairs', 'Aft stair'), (0, 1, .6, -1, 'trapdoor', 'Cargo hatch'),
                          (1, 2, .44, 1, 'trapdoor', 'Gondola ladder'), (1, 2, .8, -1, 'stairs', 'Fore stair'),
                          (0, 2, .52, 1, 'trapdoor', 'Lift shaft')]},
}


def _half_beam(shape: str, t: float) -> float:
    """How wide the hull is at ``t`` along it, 0 to 1 of its half-beam."""
    if t < 0 or t > 1:
        return 0.0
    if shape == 'galleon':
        # A square stern, fullest a little aft of the middle, a fine bow.
        if t <= .45:
            return .8 + .2 * t / .45
        return max(0.0, 1 - ((t - .45) / .55) ** 2) ** .5
    if shape == 'longship':
        return math.sin(math.pi * t) ** .55
    if shape == 'barge':
        return min(1.0, .6 + .4 * t / .06, .6 + .4 * (1 - t) / .08)
    return math.sin(math.pi * t) ** .45


def levels(kind, seed):
    rng = random.Random(seed)
    recipe = VESSEL_PLANS[kind]
    cols = recipe['cols']
    mid, length = cols/4, recipe['length']
    x0 = (cols-length)//2
    ring = []
    for side in (-1, 1):
        for i in (range(49) if side < 0 else reversed(range(49))):
            t = i/48
            # Offset the rail after sampling the beam. Keep the original
            # order of operations so even unrounded hull vertices match.
            radius = _half_beam(recipe['shape'], t)*recipe['beam']/2
            ring.append([x0 + length*t, mid + side*radius + side*.35])
    # Bulkheads meet the rail. Leave only the normalisation roundoff
    # inside it (under .001 sheet units) so separately rounded wall and
    # floor paths cannot put a wall tip through the rail.
    wall_limit = shrink_polygon(ring, .00001)
    decks = []
    for index, (name, bands) in enumerate(recipe['decks']):
        level = dict(index=index, id=f'L{index}', elevation_ft=-10*index, name=name, footprint='shared',
                     columns=cols, rows=cols//2, hull=ring, outline=[dict(line=[a,b]) for a,b in shapes.sides(ring)],
                     rooms=[], walls=[], edges=[], furniture=[], clutter=[], lights=[], stairs=[])
        graph = Graph('', [], {}, set(), 1)
        previous = []
        start = x0
        for fraction, use in bands:
            end = round(x0+fraction*length)
            split = isinstance(use, tuple)
            cut = int(mid)
            current = []
            for side, purpose in enumerate(use if split else (use,)):
                key = f'r{len(level["rooms"])+1}'
                graph.purposes[key] = purpose
                lo, hi = (cut if side else 0), (cut if split and not side else cols//2)
                shape = shapes.clipped([[start,lo], [end,lo], [end,hi], [start,hi]], ring)
                level['rooms'].append(dict(id=key, purpose=purpose, shape=shape, area_sq=shapes.area(shape),
                                           focal='', ruin=0, tags=[]))
                for last, a, b in previous:
                    top, bottom = shapes.span(wall_limit, start, 0)
                    graph.links.add((last, key))
                    openings.connect(level, graph, 'vessel', last, key,
                                     [[start, max(a, lo, top)], [start, min(b, hi, bottom)]], 90)
                if side:
                    left, right = shapes.span(wall_limit, cut, 1)
                    openings.connect(level, graph, 'vessel', current[0][0], key,
                                     [[max(start,left),cut], [min(end,right),cut]], 0)
                current.append((key, lo, hi))
            previous, start = current, end
        decks.append(level)
    grids = [cells(level) for level in decks]
    # The rail stroke is .3 squares wide. Test whole fittings against
    # the inner edge, including the shoulders where the bow narrows.
    inside = shrink_polygon(ring, .15)
    rim = {(x, y) for x, y in grids[0] if not all(
        shapes.contains(inside, x+a, y+b) for a in (.03, .97) for b in (.03, .97))}
    busy = [thresholds(level) | rim for level in decks]
    for t, name in recipe['masts']:
        # A mast runs through every deck. A clear spot on the upper
        # deck alone can block the door to a cabin on the deck below.
        span = range(math.floor(mid-.45), math.ceil(mid+.45))
        x = min((x for x in range(x0+1, x0+length-1)
                 if all((x, y) in grid and (x, y) not in reserved
                        for grid, reserved in zip(grids, busy) for y in span)),
                key=lambda x: abs(x+.5-(x0+t*length)))
        for level, grid, reserved in zip(decks, grids, busy):
            reserved.update((x, y) for y in span)
            level['furniture'].append(dict(prop='pillar', name=name if not level['index'] else name+' (foot)',
                                           room=grid[x,int(mid)], x=x+.5, y=mid, angle=0, size_sq=.9, variant=0))
    for i, (a, b, t, side, stamp, name) in enumerate(recipe['links']):
        target = (int(x0+t*length), int(mid) - int(side < 0))
        free = (grids[a].keys() & grids[b].keys()) - busy[a] - busy[b]
        x, y = min(free, key=lambda p: (math.dist(p, target), p))
        for here, other in ((a,b), (b,a)):
            decks[here]['stairs'].append(dict(id=f's{i}-{here}', kind=stamp, name=name, x=x+.5, y=y+.5,
                                              to=dict(level=f'L{other}', stair=f's{i}-{other}')))
            busy[here].add((x,y))
    for level, grid, reserved in zip(decks, grids, busy):
        furnish(level, grid, reserved, rng)
    return decks
