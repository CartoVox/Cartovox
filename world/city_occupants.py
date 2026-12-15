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
    card = {GROUPS.get(group, group): people}
    if group == 'inn' and not city.get('names_only'):
        card.update(_hospitality(header, row, world, rng))
    if group == 'temple':
        card['rites'] = [{'what': rite} for rite in rng.sample(
            ['A vigil at dusk', 'A blessing for travellers', 'An offering of the first harvest'], 2)]
    return card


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


def read(folder, key, *, district=None, world_dir=None, names_only=False, language="en"):
    saved = city_document.read(folder)
    header = saved['document']
    feature, row = _premises(folder, header, key, district)
    names = saved['names']['names']
    row['keeper'] = names.get(feature + ':keeper')
    row['sign'] = names.get(feature + ':sign')
    context = {'tongue': (header.get('culture') or {}).get('tongue_id')}
    if world_dir:
        summary = town_services._read(world_dir, 'world_summary.json')
        lore = town_services._read(world_dir, 'world_lore.json')
        realm = town_services._realm_of(lore, header['id'])
        context.update(seed=summary.get('seed', header['seed']), summary=summary, lore=lore, folder=world_dir,
                       faith=town_services.faith_of(lore, realm)['name'],
                       tongue=context['tongue'] or town_services._tongue(world_dir, summary, lore, realm))
    from .ui_text import say
    card = occupants({'header': header, 'premises': row, 'names_only': names_only}, key, world=context)
    if names_only:
        return card
    card.update(city=header['name'], title=row['sign'] or names.get(feature) or header['name'])
    for section in SECTIONS:
        for person in card.get(section, []):
            person['label'] = ROLE_NAMES[person['role']]
    if 'kitchen' in card:
        card['kitchen'] = [say(line, language) for line in card['kitchen']]
    return card


ROLE_NAMES = dict(householder='Householder', partner='Partner', child='Child', keeper='Innkeeper',
                  cook='Cook', server='Server at the inn', regular='Regular guest', master='Master artisan',
                  journeyman='Journeyman', apprentice='Apprentice', priest='Priest', acolyte='Acolyte',
                  guildmaster='Guildmaster', member='Member', captain='Captain', guard='Guard')
SECTIONS = dict(household='Household', staff='Staff', members='Members', garrison='Garrison')


def _hospitality(header, row, world, rng):
    """Use the established inn's exact card. An extra tavern draws on the same market."""
    recipe = header.get('recipe') or {}
    settlement = recipe.get('settlement') or {}
    goods = set(settlement.get('goods') or [])
    country = ''
    tariff = None
    kitchen = []
    if world.get('folder'):
        from . import foodways
        from .gazetteer import _World
        root, place = world['folder'], header['id']
        atlas = _World(root)
        if place in atlas.settlements_by_id:
            ground = foodways.town_ground(atlas, place)
            goods.update(ground.supply)
            goods.update(ground.market_goods)
            goods.update(ground.species)
            kitchen = foodways.table_lines(foodways._sheet_groups(atlas, ground, town=True))[:2]
            town = atlas.settlements_by_id[place]
            country = town_services._country(root, town.get('lat'), town.get('lon'))
        signs = ((recipe.get('worldContext') or {}).get('town_roster') or {}).get('inns', [])
        for i, sign in enumerate(signs):
            if isinstance(sign, dict) and row.get('sign') and sign.get('name') == row['sign']:
                try:
                    card = town_services.inn_card(root, place, i)
                except LookupError:
                    break
                return dict(menu=card['fare'] + card['drinks'], rooms=card['rooms'], kitchen=kitchen)
        market, local = town_services.market_of(world['lore'], place)
        goods.update(local)
        realm = town_services._realm_of(world['lore'], place)
        tariff = town_services._tariff(root, dict(market=market, realm=realm), world['summary'], world['lore'])
    if settlement.get('port'):
        goods.add('fish')

    def priced(label, key, factor=1):
        cost = tariff['costs'].get(key) if tariff else None
        return {'what': label, 'price': tariff['say'](cost*factor) if cost is not None else ''}

    meals = [priced(label, 'meal', factor) for keys, label, factor in town_services.DISHES if goods.intersection(keys)]
    drinks = [priced(label, 'ale', factor) for keys, label, factor in town_services.DRINKS if goods.intersection(keys)]
    rng.shuffle(meals)
    if country:
        meals.insert(0, priced(town_services.COUNTRY_DISHES[country], 'meal'))
    menu = (meals[:3] or [priced('the pot of the day', 'meal')]) + (drinks[:2] or [priced('small beer', 'ale', .6)])
    return dict(menu=menu, kitchen=kitchen, rooms=[priced('a bed in the common room', 'bed'),
                                                 priced('a private room for the night', 'room')])


def handout(card, language):
    from .ui_text import Text, say
    from .print_text import markdown_pdf

    def word(name):
        return say(Text(name), language)

    lines = ['# ' + card['title'], '', card['city']]
    for section, title in SECTIONS.items():
        if section not in card:
            continue
        lines.extend(['', '## ' + word(title), ''])
        names = {p['key']: p['name'] for p in card[section]}
        for p in card[section]:
            parts = [p['name'], word(ROLE_NAMES[p['role']]), str(p.get('age', ''))]
            if p.get('trade'):
                parts.append(word(p['trade'].replace('_', ' ').capitalize()))
            if p.get('faith'):
                parts.append(p['faith'])
            kin = [names[k] for k in p.get('kin', []) if k in names]
            if kin:
                parts.append(word('Kin') + ' · ' + ', '.join(kin))
            lines.append('- ' + ' · '.join(filter(None, parts)))
    for section, title in [('menu', 'Food and drink'), ('rooms', 'Rooms'), ('rites', 'Rites')]:
        if card.get(section):
            lines.extend(['', '## ' + word(title), ''])
            for row in card[section]:
                lines.append('- ' + ' · '.join(filter(None, [word(row['what']), row.get('price')])))
    return markdown_pdf('\n'.join(lines), title=card['title'])
