"""Plan invariants, including references and geometry beyond JSON Schema."""
import math
import re

from ..map_scene import MAX_LOCAL_COLUMNS
from . import shapes
from .metrics import measure


def _require(condition, why):
    if not condition:
        raise ValueError(why)


def _number(value):
    _require(type(value) in (int, float) and math.isfinite(value), 'Expected a finite number.')
    return value


def _ids(rows):
    ids = {row['id'] for row in rows}
    _require(len(ids) == len(rows) and all(re.fullmatch('[a-zA-Z0-9-]{1,40}', key) for key in ids),
             'Duplicate or invalid plan identifier.')
    return ids


def _level(level):
    cols = level['columns']
    _require(type(cols) is int and 2 <= cols <= MAX_LOCAL_COLUMNS and level['footprint'] in ('shared', 'own')
             and isinstance(level['name'], str), 'Invalid floor dimensions or identity.')
    _number(level['elevation_ft'])

    rows = _number(level.get('rows', cols))
    _require(0 < rows <= 2*cols, 'Invalid sheet height.')

    def position(pair):
        x, y = pair
        _require(0 <= _number(x) <= cols and 0 <= _number(y) <= rows, 'Point outside the sheet.')

    _require(level['outline'] and level['rooms'], 'A floor needs an outline and rooms.')
    if 'hull' in level:
        hull = level['hull']
        # A ship-hull path also needs its closing vertex.
        _require(isinstance(hull, list) and 3 <= len(hull) <= 255, 'Invalid hull boundary.')
        for point in hull:
            position(point)
    rooms = _ids(level['rooms'])
    for room in level['rooms']:
        shape = room['shape']
        _require(shape['type'] in ('poly', 'circle', 'cave') and isinstance(room['purpose'], str)
                 and isinstance(room['tags'], list) and isinstance(room['focal'], str), 'Invalid room.')
        _number(room['ruin'])
        if shape['type'] == 'circle':
            _require(_number(shape['r']) > 0, 'Invalid radius.')
        vertices = shapes.points(shape)
        _require(3 <= len(vertices) <= 256, 'Invalid room boundary.')
        for point in vertices:
            position(point)
        _require(_number(room['area_sq']) > 0 and math.isclose(room['area_sq'], shapes.area(shape), abs_tol=.001),
                 'Room area does not match its floor.')
    for edge in level['edges']:
        _require(edge['a'] in rooms and edge['b'] in rooms | {'outside'} and edge['a'] != edge['b'],
                 'Opening needs two distinct neighbours.')
        position(edge['at'])
        _require(edge['kind'] in ('door', 'arch', 'open', 'secret', 'portcullis', 'timbered', 'hatch')
                 and edge['state'] in ('closed', 'locked', 'open') and _number(edge['width_sq']) > 0,
                 'Invalid opening.')
    for segment in level['outline'] + level['walls']:
        _require(bool(segment.get('line')) != bool(segment.get('arc')), 'Use one line or arc.')
        if segment.get('arc'):
            x, y, r, start, end = segment['arc']
            position([x, y])
            length = _number(r) * abs(_number(end) - _number(start))
        else:
            p, q = segment['line']
            position(p)
            position(q)
            length = math.dist(p, q)
        _require(length > 0, 'Invalid wall length.')
    for wall in level['walls']:
        _require(_number(wall['thickness_ft']) > 0 and isinstance(wall['material'], str)
                 and (wall['rim'] is None or isinstance(wall['rim'], dict)), 'Invalid wall.')
        for hole in wall['openings']:
            _require(0 <= _number(hole['t']) <= 1 and _number(hole['width_ft']) > 0
                     and hole['kind'] in ('door', 'window'), 'Invalid wall opening.')
    for piece in level['furniture'] + level['clutter']:
        _require(piece['room'] in rooms and isinstance(piece['prop'], str) and type(piece['variant']) is int
                 and _number(piece.get('size_sq', 1)) > 0 and _number(piece.get('aspect', 1)) > 0,
                 'Invalid prop or missing room.')
        _number(piece['angle'])
    _require(len(level['lights']) <= 32, 'Too many lights.')
    for light in level['lights']:
        _require(0 <= _number(light['bright_ft']) <= _number(light['dim_ft']) and light['dim_ft'] > 0
                 and re.fullmatch('#[0-9a-fA-F]{6}', light['color']) and isinstance(light['prop'], str),
                 'Invalid light.')
    for group in ('stairs', 'furniture', 'clutter', 'lights'):
        _require(isinstance(level[group], list), 'Expected a list.')
        for item in level[group]:
            position([item['x'], item['y']])


def validate(plan):
    """Return the checked record, raising ValueError for malformed data."""
    try:
        _require(plan['format'] == 'cartovox-floorplan' and type(plan['version']) is int
                 and plan['version'] == 1 and plan['square_ft'] == 5 and type(plan['seed']) is int
                 and all(isinstance(plan[k], str) for k in ('culture', 'kind', 'look'))
                 and isinstance(plan['source'], dict), 'Invalid plan header.')
        levels = plan['levels']
        _require(isinstance(levels, list) and levels, 'Missing levels.')
        _ids(levels)
        ends = {}
        for i, level in enumerate(levels):
            _require(level['index'] == i, 'Level index out of order.')
            _level(level)
            _ids(level['stairs'])
            for stair in level['stairs']:
                other = stair['to']
                _require(other['level'] != level['id'] and stair.get('kind', 'stairs') in ('stairs', 'trapdoor'),
                         'Invalid stair.')
                ends[level['id'], stair['id']] = (other['level'], other['stair'])
        _require(all(ends.get(target) == here for here, target in ends.items()), 'Stairs must link back.')
        _require(plan['metrics'] == measure(levels), 'Stale floor measurements.')
    except (KeyError, TypeError, IndexError, AttributeError, OverflowError) as exc:
        raise ValueError('Malformed floor plan.') from exc
    return plan
