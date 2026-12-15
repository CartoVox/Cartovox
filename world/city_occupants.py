"""CB1 read-only occupants contract. D supplies population and service recipes."""
import hashlib

from .city_uses import BUILDING_USES, validate_buildings


def occupants(city, anchor, *, world=None):
    """Return the right group and kept author entries without generating or storing a roster."""
    header = city.get('header', city)
    key = f'{anchor:08x}' if isinstance(anchor, int) else anchor
    row = header.get('author', {}).get('buildings', {}).get(key, {})
    if row:
        validate_buildings({key: row})
    group = BUILDING_USES[row.get('use', 'house')]['occupants']
    if group == 'none':
        return {}
    seed = (world or {}).get('seed', header['seed'])
    prefix = hashlib.sha256(f"{seed}:{header['id']}:{key}".encode()).hexdigest()
    people = [{'key': person, 'name': info.get('name', ''), 'edits': info.get('edits', {}).copy()}
              for person, info in row.get('occupants', {}).items() if info['keep']]
    people.sort(key=lambda p: hashlib.sha256((prefix + p['key']).encode()).digest())
    return {{'inn': 'staff', 'workshop': 'staff', 'temple': 'members', 'guild': 'members'}.get(group, group): people}
