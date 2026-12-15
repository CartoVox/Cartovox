"""Kit definitions. Existing scene symbol keys remain the saved identifiers."""
from functools import cache
import json
import math
import re

from .. import materials
from ..paths import resource_path


def validate(row):
    footprint, light = row['footprint'], row['light']
    if (not re.fullmatch(r'kit\.[a-z][\w-]*\.[a-z][\w-]*', row['id'])
            or any(not row[k] for k in ('family', 'label', 'painter', 'iso_role'))
            or any(type(row[k]) is not bool for k in ('blocks_move', 'blocks_sight', 'against_wall'))
            or any(not isinstance(row[k], list) for k in ('tags', 'purposes', 'culture', 'materials', 'legacy'))
            or type(row['variants']) is not int or row['variants'] < 1 or not 0 <= row['height_ft'] < math.inf
            or footprint['shape'] not in ('rect', 'round', 'poly')
            or any(not 0 < footprint[k] < math.inf for k in ('w_ft', 'd_ft'))):
        raise ValueError(row['id'])
    if footprint['shape'] == 'poly':
        points = footprint['points']
        if not points or len(points) < 3 or any(len(p) != 2 or not all(map(math.isfinite, p)) for p in points):
            raise ValueError(row['id'])
    if light is not None and not (0 <= light['bright_ft'] <= light['dim_ft'] < math.inf
                                  and 0 <= light['flicker'] <= 1 and 0 < light['kelvin'] < math.inf
                                  and re.fullmatch('#[0-9a-fA-F]{6}', light['color'])):
        raise ValueError(row['id'])
    for name in row['materials']:
        materials.resolve(name)
    return row


@cache
def load():
    rows = {}
    for path in sorted(resource_path('world', 'scene_kit', 'catalogue').glob('*.json')):
        for row in json.loads(path.read_text(encoding='utf-8')):
            if row['id'] in rows or row['family'] != path.stem:
                raise ValueError(row['id'])
            rows[row['id']] = validate(row)
    return rows


@cache
def aliases():
    out = {}
    for key, row in load().items():
        for old in row['legacy']:
            if old in out or old in load():
                raise ValueError(old)
            out[old] = key
    return out


def prop(identifier):
    return load()[aliases().get(identifier, identifier)]


def for_purpose(purpose, culture=None):
    return [row for row in load().values() if purpose in row['purposes']
            and ('*' in row['culture'] or culture in row['culture'])]
