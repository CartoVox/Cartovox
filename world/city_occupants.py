"""People at one address. The city keeps only names and explicit author edits."""
import hashlib
import random

import numpy as np

from . import city_document, name_forge, town_services
from .city_uses import BUILDING_USES, TRADES, validate_buildings

GROUPS = {'inn': 'staff', 'workshop': 'staff', 'temple': 'members', 'guild': 'members'}
ROLES = {'household': ('householder', 'partner', 'child'),
         'inn': ('keeper', 'cook', 'server', 'regular', 'regular'),
         'workshop': ('master', 'journeyman', 'apprentice'),
         'temple': ('priest', 'acolyte'), 'guild': ('guildmaster', 'member'),
         'garrison': ('captain', 'guard')}


def _names(world, seed, count):
    """Forge in bounded batches. A standalone city has no world name files."""
    taken = set()
    for batch in range((count + name_forge.MAX_COUNT - 1) // name_forge.MAX_COUNT):
        n = min(name_forge.MAX_COUNT, count - batch * name_forge.MAX_COUNT)
        options = dict(seed=seed, count=n, batch=batch, taken=taken, summary=world.get('summary', {}),
                       lore=world.get('lore', {}))
        try:
            result = name_forge.forge(world.get('folder', ''), tongue=world.get('tongue') or 'vahlen', **options)
        except (LookupError, ValueError):
            # The author may have removed a custom tongue since saving the city.
            result = name_forge.forge('', tongue='vahlen', **options)
        names = [p['name'] for p in result['names']]
        taken.update(name.casefold() for name in names)
        yield from names


def occupants(city, anchor, *, world=None):
    header = city.get('header', city)
    key = f'{anchor:08x}' if isinstance(anchor, int) else anchor
    author = header.get('author', {}).get('buildings', {}).get(key, {})
    if author:
        validate_buildings({key: author})
    row = {**city.get('premises', {}), **author}
    group = BUILDING_USES[row.get('use', 'house')]['occupants']
    if group == 'none':
        return {}
    world = world or {}
    seed = world.get('seed', header['seed'])
    digest = hashlib.sha256(f"{seed}:{header['id']}:{key}".encode()).digest()
    rng = random.Random(digest)
    roles = ROLES[group]
    count = row.get('people', 0)
    if group != 'household':
        count = max(len(roles), min(24, count))
    kept = {k: p for k, p in row.get('occupants', {}).items() if p['keep']}
    people = []
    trade = row.get('trade') or rng.choice(TRADES)
    age = rng.randint(33, 63)
    for i, name in enumerate(_names(world, int.from_bytes(digest[:8], 'big'), count)):
        role = roles[min(i, len(roles)-1)]
        person = 'innkeeper' if role == 'keeper' else f'{group}-{i}'
        if role == 'keeper':
            name = row.get('keeper') or name
        years = rng.randint(19, 69)
        kin = []
        if group == 'household':
            kin = [f'household-{j}' for j in range(min(count, 2)) if i != j]
            years = age if i == 0 else age + rng.randint(-4, 4) if i == 1 else rng.randint(1, age-22)
        elif role == 'apprentice':
            years = rng.randint(15, 24)
        occupation = trade if group in ('workshop', 'guild') or role == 'householder' else None
        if group == 'household' and i and years >= 16:
            occupation = rng.choice(TRADES)
        info = kept.pop(person, {})
        edits = info.get('edits', {})
        people.append(dict(key=person, name=info.get('name') or name, role=role, kin=kin,
                           age=edits.get('age', years), trade=edits.get('trade', occupation),
                           faith=world.get('faith', ''), keep=bool(info), edits=edits.copy()))
    # An author-kept person outlives a change in the building's use or size.
    for person, info in sorted(kept.items()):
        people.append(dict(key=person, name=info.get('name', ''), role='member', keep=True,
                           edits=info.get('edits', {}).copy()))
    return {GROUPS.get(group, group): people}


def _premises(folder, header, key, district):
    """The Inspector supplies the ward so even a metropolis reads one chunk."""
    wanted = int(key, 16)
    for ward in header['plan']['districts']:
        if district and district != ward['id']:
            continue
        raw = city_document.read_chunk(folder, ward['id'])
        arrays = {}
        head = city_document.check_chunk(
            city_document._gunzip(raw, city_document.MAX_RAW_CHUNK_BYTES, 'City chunk'),
            ward, read_columns=arrays)
        if 'buildings.anchor' not in arrays or 'buildings.use' not in arrays:
            continue
        indices = np.flatnonzero(arrays['buildings.anchor'] == wanted)
        if not len(indices):
            continue
        i = int(indices[0])
        feature = f"{ward['id']}:building:{arrays['buildings.serial'][i]}"
        row = {}
        for column in ('use', 'trade'):
            field = 'buildings.' + column
            if field in arrays:
                row[column] = head['enums'][field][arrays[field][i]]
        if 'buildings.people' in arrays:
            row['people'] = int(arrays['buildings.people'][i])
        return feature, row
    raise FileNotFoundError(key)


def read(folder, key, *, district=None, world_dir=None):
    saved = city_document.read(folder)
    header = saved['document']
    feature, row = _premises(folder, header, key, district)
    names = saved['names']['names']
    row['keeper'] = names.get(feature + ':keeper')
    context = {'tongue': (header.get('culture') or {}).get('tongue_id')}
    if world_dir:
        summary = town_services._read(world_dir, 'world_summary.json')
        lore = town_services._read(world_dir, 'world_lore.json')
        realm = town_services._realm_of(lore, header['id'])
        context.update(seed=summary.get('seed', header['seed']), summary=summary, lore=lore, folder=world_dir,
                       faith=town_services.faith_of(lore, realm)['name'],
                       tongue=context['tongue'] or town_services._tongue(world_dir, summary, lore, realm))
    return occupants({'header': header, 'premises': row}, key, world=context)
