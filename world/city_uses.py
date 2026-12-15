"""Building vocabulary and optional v1 columns, independent of the fill engine."""
import json
import math
import re

from .web_assets import WebAssets

COLUMNS = dict(use='u8', trade='u8', anchor='u32', use_flags='u8', people='u16')
_data = json.loads(WebAssets.default().read('city-uses.json')[0])
BUILDING_USES = {r['id']: r for r in _data['uses']}
TRADES = tuple(_data['trades'])


def anchor(at):
    """Hash the frame centroid on the same two-metre lattice as the JS reader."""
    h = 0x811c9dc5
    for coord in at:
        h = ((h ^ math.floor(coord/2+.5)) * 0x01000193) & 0xffffffff
        h = ((h ^ (h >> 15)) * 0x2c1b3c6d) & 0xffffffff
        h ^= h >> 12
    return h


def validate_columns(count, extra, enums):
    seen = set()
    for name, dtype, values in extra:
        key = name.removeprefix('buildings.')
        if key == name or key not in COLUMNS:
            continue
        if dtype != COLUMNS[key] or name in seen or len(values) != count:
            raise ValueError(name)
        seen.add(name)
        limit = {'u8': 256, 'u16': 65536, 'u32': 2**32}[dtype]
        if key in ('use', 'trade'):
            table = enums.get(name, [])
            allowed = BUILDING_USES if key == 'use' else ('', *TRADES)
            if len(table) > 256 or len(set(table)) != len(table) or any(v not in allowed for v in table):
                raise ValueError(name)
            limit = len(table)
        if key == 'use_flags':
            limit = 16
        if any(not 0 <= v < limit for v in values):
            raise ValueError(name)


def validate_buildings(data):
    if not isinstance(data, dict):
        raise ValueError('buildings')
    for key, row in data.items():
        if not re.fullmatch('[0-9a-f]{8}', key) or not isinstance(row, dict):
            raise ValueError(key)
        at, people = row.get('at'), row.get('people', 0)
        if (not isinstance(at, list) or len(at) != 2 or any(type(v) not in (int, float) or not math.isfinite(v) for v in at)
                or ('use' in row and row['use'] not in BUILDING_USES) or row.get('trade') not in (None, *TRADES)
                or type(people) is not int or not 0 <= people <= 65535 or not isinstance(row.get('name', ''), str)
                or not isinstance(row.get('scenes', {}), dict) or not isinstance(row.get('occupants', {}), dict)):
            raise ValueError(key)
        for scene in row.get('scenes', {}).values():
            if not isinstance(scene, str) or not re.fullmatch('scene_[0-9a-f]{32}', scene):
                raise ValueError(key)
        for p in row.get('occupants', {}).values():
            if (not isinstance(p, dict) or type(p.get('keep')) is not bool or not isinstance(p.get('name', ''), str)
                    or not isinstance(p.get('edits', {}), dict)):
                raise ValueError(key)
    return data
