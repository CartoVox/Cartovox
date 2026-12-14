"""The boundary between plan squares and Scene Studio's normalised drawings."""
import math

from ..map_objects import BATTLE_SYMBOLS
from . import shapes
from .openings import runs


def lighting(level):
    pct = 100 / level['columns']
    lights = []
    for i, light in enumerate(level['lights']):
        lights.append({'id': f'site-light-{i + 1}', 'name': light['prop'].split('.')[-1].capitalize(),
                       'x': round(light['x'] * pct, 5), 'y': round(light['y'] * pct, 5),
                       'radius': min(100, light['dim_ft'] / 5 * pct),
                       'color': light['color'], 'intensity': .82, 'softness': .72})
    return {'enabled': bool(lights), 'darkness': .55, 'shade': '#172033', 'lights': lights}


def to_scene(plan, level, *, look):
    """Convert one index, level id or level record. Never mutate the proposal."""
    levels = {row['id']: row for row in plan['levels']}
    if isinstance(level, int):
        level = plan['levels'][level]
    elif isinstance(level, str):
        level = levels[level]
    if isinstance(look, str):
        from ..site_builder import look_of
        look = look_of(look if look in ('keep', 'prison', 'tower') else 'keep')
    pct = 100 / level['columns']
    objects = []

    def drawing(identifier, name, points, **style):
        xs, ys = zip(*points)
        x, y = (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2
        half = max(max(xs) - min(xs), max(ys) - min(ys), .25 / pct) / 2
        objects.append(dict(id=identifier, name=name, x=round(x * pct, 6), y=round(y * pct, 6),
                            size=round(half * 2 * pct, 6),
                            points=[[round((u-x)/half, 7), round((v-y)/half, 7)] for u, v in points], **style))

    for room in level['rooms']:
        drawing(f"roomfloor-{room['id']}_0", 'Room floor', shapes.points(room['shape']),
                kind='polygon', fill=look['floor'], stroke=look['floor'], width=.25, height=0)
    for i, piece in enumerate(level['furniture'] + level['clutter']):
        kind = piece['prop']
        stamp = BATTLE_SYMBOLS[kind]
        style = stamp['look']
        objects.append(dict(id=f'site-prop-{i}', name=piece.get('name', stamp['label']), kind=kind,
                            x=round(piece['x'] * pct, 6), y=round(piece['y'] * pct, 6),
                            size=round(piece.get('size_sq', 1) * pct, 6), aspect=piece.get('aspect', 1),
                            angle=piece['angle'], fill=style['fill'], stroke='#2e2822', width=1,
                            height=style.get('height_ft', 0)))
    for stair in level['stairs']:
        other = levels[stair['to']['level']]
        way = 'up' if other['elevation_ft'] > level['elevation_ft'] else 'down'
        kind = stair.get('kind', 'stairs')
        objects.append(dict(id='site-stair-' + stair['id'], kind=kind,
                            stair_to='site-stair-' + stair['to']['stair'],
                            name=f"{stair.get('name', 'Stair')} ({way} to {other['name']})"[:80],
                            x=round(stair['x'] * pct, 4), y=round(stair['y'] * pct, 4),
                            size=pct, fill=BATTLE_SYMBOLS[kind]['look']['fill'], stroke='#2e2822', width=1))
    for i, edge in enumerate(level['edges']):
        if edge['kind'] not in ('door', 'secret', 'portcullis', 'hatch'):
            continue
        angle = edge.get('angle', 0)
        size = edge['width_sq'] * pct
        # The leaf's hinge line is at local y=.89, not at the stamp centre.
        offset = .445 * size
        x, y = edge['at']
        objects.append(dict(id=f'site-door-{i}', kind='door',
                            name='Secret door' if edge['kind'] == 'secret' else 'Door',
                            door_state='secret' if edge['kind'] == 'secret' else edge['state'],
                            x=round(x*pct + offset * math.sin(math.radians(angle)), 6),
                            y=round(y*pct - offset * math.cos(math.radians(angle)), 6),
                            size=size, angle=angle, fill='#8a6440', stroke=look['wall'], width=2, height=10))
    index = 0
    for wall in level['walls']:
        for run in runs(wall):
            drawing(f'roomwall-{index}', 'Room wall', run, kind='path', stroke=look['wall'], fill='none',
                    width=min(14, max(3, wall['thickness_ft'] * pct * 2)), height=10, cap='butt', join='round')
            index += 1
    return {'objects': objects, 'lighting': lighting(level)}
