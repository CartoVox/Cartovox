"""The boundary between plan squares and Scene Studio's normalised drawings."""
import math
from itertools import count

from ..map_objects import BATTLE_SYMBOLS
from . import shapes
from .openings import runs


def kit_objects(prop, columns, rows, layer, index):
    """Expand a detailed kit placement in squares to an editable scene group."""
    from ..interior_kit import INK, centre, objects
    from .interiors import SIMPLE, STAMPS, sheet_width_m

    piece = prop["prop"].removeprefix("kit.")
    turn = prop["angle"]
    step = 1000 / columns
    height_units = rows * step
    per_m = 1000 / sheet_width_m(columns)
    middle = (prop["x"] * step, prop["y"] * step)
    group = f"furniture-{layer}-{index}"
    parts = count()

    def identity():
        return f"site-prop-{layer}-{index}-{next(parts)}"

    if piece in STAMPS:
        name, side, fill, feet = STAMPS[piece]
        return [{"id": identity(), "kind": piece, "name": name, "x": round(middle[0] / 10.0, 4),
                 "y": round(middle[1] / height_units * 100.0, 4), "size": max(.25, round(side * per_m / 10.0, 4)),
                 "angle": round(((turn + 180.0) % 360.0) - 180.0, 4), "fill": fill, "stroke": INK, "width": 2,
                 "height": feet, "layer": layer}]
    if piece in SIMPLE:
        name, w, d, fill, feet = SIMPLE[piece]
        size, aspect = d * per_m / 10.0, w / d
        item = {"id": identity(), "kind": "rectangle", "name": name, "x": round(middle[0] / 10.0, 4),
                "y": round(middle[1] / height_units * 100.0, 4), "size": max(.25, round(size, 4)), "aspect": round(aspect, 6),
                "angle": round(((turn + 180.0) % 360.0) - 180.0, 4), "fill": fill, "stroke": INK, "width": 2,
                "height": feet, "layer": layer}
        if piece == "stairs":
            # The stairs stamp spans ±0.6 across and ±1 along its climb.
            item.update(kind="stairs", id=f"site-stair-{layer}-{index}", aspect=round(aspect / .6, 6))
        elif not .25 <= aspect <= 4:
            # A bench is longer than a shape's stretch allows: draw its outline.
            extent = max(w, d)
            item.update(kind="polygon", size=max(.25, round(extent * per_m / 10.0, 4)), aspect=1,
                        points=[[-w / extent, -d / extent], [w / extent, -d / extent],
                                [w / extent, d / extent], [-w / extent, d / extent]])
        return [item]
    scale = per_m / 100.0
    cx, cy = centre(piece)
    cos, sin = math.cos(math.radians(turn)), math.sin(math.radians(turn))
    origin = (middle[0] - (cx * cos - cy * sin) * scale, middle[1] - (cx * sin + cy * cos) * scale)
    return objects(piece, lambda x, y: (origin[0] + x * scale, origin[1] + y * scale), scale, turn,
                   group, layer, height_units, identity)


def lighting(level):
    pct = 100 / level['columns']
    down = 100 / level.get('rows', level['columns'])
    lights = []
    for i, light in enumerate(level['lights']):
        lights.append({'id': f'site-light-{i + 1}', 'name': light['prop'].split('.')[-1].capitalize(),
                       'x': round(light['x'] * pct, 5), 'y': round(light['y'] * down, 5),
                       'radius': min(100, light['dim_ft'] / 5 * pct),
                       'color': light['color'], 'intensity': .82, 'softness': .72})
    return {'enabled': bool(lights), 'darkness': .35 if level.get('hull') else .55, 'shade': '#172033', 'lights': lights}


def to_scene(plan, level, *, look):
    """Convert one index, level id or level record. Never mutate the proposal."""
    levels = {row['id']: row for row in plan['levels']}
    if isinstance(level, int):
        level = plan['levels'][level]
    elif isinstance(level, str):
        level = levels[level]
    if isinstance(look, str):
        from ..site_builder import look_of
        from ..site_builder import KINDS
        look = look_of(look if look in KINDS else plan['kind'] if plan['kind'] in KINDS else 'keep')
    pct = 100 / level['columns']
    down = 100 / level.get('rows', level['columns'])
    objects = []

    def drawing(identifier, name, points, **style):
        xs, ys = zip(*points)
        x, y = (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2
        half = max(max(xs) - min(xs), max(ys) - min(ys), .25 / pct) / 2
        objects.append(dict(id=identifier, name=name, x=round(x * pct, 6), y=round(y * down, 6),
                            size=round(half * 2 * pct, 6),
                            points=[[round((u-x)/half, 7), round((v-y)/half, 7)] for u, v in points], **style))

    passage = 0
    for room in level['rooms']:
        identifier = f"roomfloor-{room['id']}_0"
        if room['purpose'] == 'passage':
            identifier = f'roomfloor-hall_{passage}'
            passage += 1
        drawing(identifier, 'Room floor', shapes.points(room['shape']),
                kind='polygon', fill=look['floor'], stroke=look['floor'], width=.25, height=0)
    for room in level['rooms']:
        if 'deep' in room['tags'] or 'shallow' in room['tags']:
            deep = 'deep' in room['tags']
            water = '#4f7f95' if deep else '#8cb7c2'
            drawing('water-' + room['id'], 'Deep water' if deep else 'Shallow water',
                    shapes.points(room['shape']), kind='polygon', fill=water, stroke=water, width=.25,
                    height=0, opacity=.68)
    for i, piece in enumerate(level['furniture'] + level['clutter']):
        kind = piece['prop']
        if kind.startswith('kit.'):
            objects.extend(kit_objects(piece, level['columns'], level.get('rows', level['columns']), 'base', i))
            continue
        stamp = (dict(label='Cannon', look=dict(fill='#2b2b2b', height_ft=3))
                 if kind == 'rectangle' else BATTLE_SYMBOLS[kind])
        style = stamp['look']
        objects.append(dict(id=f'site-prop-{i}', name=piece.get('name', stamp['label']), kind=kind,
                            x=round(piece['x'] * pct, 6), y=round(piece['y'] * down, 6),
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
                            x=round(stair['x'] * pct, 4), y=round(stair['y'] * down, 4),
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
                            y=round((y - offset / pct * math.cos(math.radians(angle))) * down, 6),
                            size=size, angle=angle, fill='#8a6440', stroke=look['wall'], width=2, height=10))
    if level.get('hull'):
        drawing('ship-hull', 'Hull', level['hull'] + level['hull'][:1], kind='path', fill='none',
                stroke=look['wall'], width=min(14, pct*3), height=10, cap='round', join='round')
    index = 0
    for wall in level['walls']:
        for run in runs(wall):
            drawing(f'roomwall-{index}', 'Room wall', run, kind='path', stroke='#684d37' if wall['material'] == 'wall.timber' else look['wall'], fill='none',
                    width=min(14, max(3, wall['thickness_ft'] * pct * 2)), height=10, cap='butt', join='round')
            index += 1
    return {'objects': objects, 'lighting': lighting(level)}
