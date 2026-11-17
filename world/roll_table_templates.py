"""System-neutral story prompts; terrain facts never establish fictional events.

Encounters, foraging and hazards are written from the scope's biome shares.
Weather, rumours, loot and travel events read the saved world itself
(:func:`world_prompts`): the weather year over the scope, its lore, markets
and deposits, and its roads and rivers. Every table stays the author's to
edit.
"""
import math
from pathlib import Path
import re

KINDS = {'encounters': 'Encounters', 'foraging': 'Foraging', 'hazards': 'Hazards',
         'weather': 'Weather', 'rumours': 'Rumours', 'loot': 'Loot', 'travel': 'Travel events'}

TERRAIN = {
    'water': {
        'encounters': ['A boat signals for help beyond the usual crossing.', 'A floating cache bears a mark nobody aboard recognises.', 'Travellers dispute who has the right to this landing.', 'A guide offers a sheltered route in exchange for a favour.'],
        'foraging': ['A local fisher points out a promising sheltered reach.', 'Useful driftwood collects at a quiet landing.', 'An abandoned waterside store may hold supplies.', 'A guide knows where to replenish water ashore.'],
        'hazards': ['A changing current threatens to separate the group.', 'Poor visibility conceals an obstruction.', 'A damaged boat needs repair before the next crossing.', 'A landing becomes difficult as the water changes.'],
    },
    'dry': {
        'encounters': ['A caravan searches for a missing scout.', 'A sheltered camp has fresh tracks but no occupants.', 'Two guides disagree about the next dependable water stop.', 'A traveller trades a route sketch for spare supplies.'],
        'foraging': ['A local guide identifies a protected water cache.', 'Wind has exposed a buried supply container.', 'A sheltered hollow offers useful dry fuel.', 'An old stopping place may contain repair materials.'],
        'hazards': ['Wind-driven dust obscures the route.', 'An expected water stop is unusable.', 'Loose ground slows the loaded travellers.', 'Exposure forces a choice between shelter and progress.'],
    },
    'cold': {
        'encounters': ['A stranded traveller asks for shelter.', 'A trail leads to an abandoned weather shelter.', 'A local guide warns of a difficult passage ahead.', 'Two groups share a small sheltered stopping place.'],
        'foraging': ['A marked emergency cache may hold supplies.', 'A sheltered hollow contains usable fuel.', 'An abandoned camp offers salvage for repairs.', 'A guide knows a protected place to replenish supplies.'],
        'hazards': ['A sudden loss of visibility hides the trail.', 'An icy surface makes a crossing precarious.', 'Wet clothing or equipment needs urgent attention.', 'A damaged shelter forces a longer journey.'],
    },
    'wetland': {
        'encounters': ['A ferryman offers passage with an unusual condition.', 'A raised camp has been recently abandoned.', 'A local guide searches for a lost cargo boat.', 'A disputed crossing brings travellers face to face.'],
        'foraging': ['A local guide points to useful weaving material.', 'A raised store may contain dry supplies.', 'A sheltered bank offers salvage from old boats.', 'A knowledgeable guide suggests a supply route.'],
        'hazards': ['Soft ground swallows a piece of equipment.', 'A water channel interrupts the marked trail.', 'Persistent damp damages carried supplies.', 'A familiar crossing has changed since the last visit.'],
    },
    'woodland': {
        'encounters': ['A woodcutter reports an unfamiliar camp.', 'A traveller follows signs that seem deliberately misleading.', 'A guide offers a shorter route through the trees.', 'A group disputes access to a sheltered clearing.'],
        'foraging': ['A local expert offers to help search for useful plants.', 'A fallen tree offers usable wood for repairs.', 'An abandoned work camp may hold spare tools.', 'A sheltered clearing offers a place to sort provisions.'],
        'hazards': ['A fallen tree blocks the easiest route.', 'Dense growth obscures the trail markers.', 'A damaged crossing needs repair or a detour.', 'Falling branches threaten a camp in poor weather.'],
    },
    'open': {
        'encounters': ['A travelling messenger needs an escort.', 'A distant camp flies an unfamiliar banner.', 'Two groups dispute the use of a crossing.', 'A local guide offers news from the next settlement.'],
        'foraging': ['A local expert offers help finding useful materials.', 'A sheltered camp may contain abandoned supplies.', 'A nearby worksite offers salvage for repairs.', 'A guide knows a reliable place to replenish provisions.'],
        'hazards': ['A damaged trail marker sends travellers off course.', 'An exposed crossing offers little shelter.', 'Loose ground damages a piece of equipment.', 'A blocked route requires a choice of detours.'],
    },
}


#: Days of supplies a good foraging result restocks on each kind of ground
#: (the next result on the list gives one fewer): a story weight for the
#: game master to edit, not a yield the world measures.
FORAGE_DAYS = {'water': 2, 'dry': 1, 'cold': 1, 'wetland': 2, 'woodland': 3, 'open': 2}


def family(biome):
    # An author's own biome reads as the biome it behaves like
    # (world/custom_biomes.py).
    if str(biome).startswith('custom_'):
        from .custom_biomes import host_key
        biome = host_key(biome)
    if biome in ('ocean', 'shelf', 'reef', 'lake'):
        return 'water'
    if biome in ('salt_pan', 'hot_desert', 'cold_desert', 'semi_arid', 'sand_dunes'):
        return 'dry'
    if biome in ('ice_cap', 'polar_desert', 'tundra', 'alpine'):
        return 'cold'
    if biome in ('marsh', 'mangrove', 'swamp', 'bog', 'salt_marsh'):
        return 'wetland'
    if biome in ('taiga', 'temperate_forest', 'temperate_rain', 'mediterranean', 'monsoon_forest', 'tropical_rain'):
        return 'woodland'
    return 'open'


def prompts(kind, scope):
    """Weights follow measured biome area, not purported event probabilities."""
    rows = []
    groups = {}
    for biome in scope['biomes']:
        terrain = family(biome['id'])
        group = groups.setdefault(terrain, {'share': 0, 'names': []})
        group['share'] += biome['share']
        group['names'].append(biome['name'])
    for terrain, group in sorted(groups.items(), key=lambda item: -item[1]['share'])[:4]:
        weight = max(1, round(group['share'] * 10))
        rows.extend({'text': text + ' (' + ', '.join(group['names'][:2]) + '.)', 'weight': weight,
                     **({'days': max(0, FORAGE_DAYS[terrain] - index % 2)} if kind == 'foraging' else {})}
                    for index, text in enumerate(TERRAIN[terrain][kind]))
    if not rows:
        raise ValueError('No saved biome cells are available in that scope')
    for place in scope.get('places', [])[:2]:
        if kind == 'encounters':
            text = f"A visitor from {place} brings a rumour that needs checking."
        elif kind == 'foraging':
            text = f"A contact in {place} may be able to replenish the group's provisions."
        else:
            text = f"The intended approach to {place} is temporarily blocked; choose a detour."
        rows.append({'text': text, 'weight': 1, **({'days': 5} if kind == 'foraging' else {})})
    rows.extend([{'text': 'A quiet stretch gives the group time to rest and reconsider its plans.', 'weight': 2},
                 {'text': 'Choose a complication from the campaign, or replace this suggestion with your own.', 'weight': 1}])
    if kind == 'foraging':
        rows[-2]['days'] = rows[-1]['days'] = 0
    return rows


#: Kinds read from the saved world itself rather than from biome shares alone.
WORLD_KINDS = ('weather', 'rumours', 'loot', 'travel')
SEASONS = ('spring', 'summer', 'autumn', 'winter')
#: Weather draws read this many days across the chosen season.
WEATHER_SAMPLES = 40
MAX_WEATHER_ROWS = 20

TRAVEL = {
    'water': ['A squall forces the boats to put in early.', 'A ferry keeper asks double after the last flood.',
              'A sandbar has moved; the channel must be sounded.'],
    'dry': ['Heat shimmer hides the next waymark until noon.', 'A dry well means a long walk to the next.',
            'A dust devil scatters the camp before dawn.'],
    'cold': ['Fresh snow buries the trail markers.', 'A frozen ford holds, but only for the light.',
             'A shelter hut is already full of other travellers.'],
    'wetland': ['The causeway is under water for a mile.', 'Biting flies drive the animals half mad.',
                'A guide offers a dry path at a price.'],
    'woodland': ['A fallen trunk blocks the way; cutting through costs half a day.',
                 'Woodsmoke ahead: a charcoal burners\' camp, or something else.',
                 'The track forks where no map shows a fork.'],
    'open': ['A herd crossing the road holds everyone up for an hour.', 'Rain turns the track to mud for a day.',
             'A lame horse slows the whole party.'],
}
ROAD_EVENTS = ['A toll post on the {road} asks for papers and coin.',
               'A broken cart blocks the {road}; its owner begs for help.',
               'Travellers coming the other way on the {road} warn of trouble ahead.',
               'A wayside inn on the {road} has rooms, and rumours.']
RIVER_EVENTS = ['The ford is running high; wait a day or swim the animals across.',
                'A bridge is down; the nearest crossing is half a day upstream.',
                'A boatman offers passage downstream, faster than walking.']


def _season_days(season, year_days, southern):
    """The days of the year a season spans, from the northern spring equinox
    (day 0); a southern place's summer is the north's winter."""
    if not season:
        return 0.0, year_days
    index = SEASONS.index(season)
    if southern:
        index = (index + 2) % 4
    return index * year_days / 4, (index + 1) * year_days / 4


def anchor(mask, lats, lons, area):
    """The scope's cell nearest its area-weighted middle: where a table that
    reads one place (its weather) reads it."""
    import numpy as np
    weights = np.where(mask, area, 0.0)
    total = float(weights.sum())
    lat0 = float((weights * lats[:, None]).sum() / total)
    lon0 = math.degrees(math.atan2(float((weights * np.sin(np.radians(lons))[None, :]).sum()),
                                   float((weights * np.cos(np.radians(lons))[None, :]).sum())))
    rows, cols = np.nonzero(mask)
    a, b = np.radians(lats[rows]), math.radians(lat0)
    cosine = np.sin(a) * math.sin(b) + np.cos(a) * math.cos(b) * np.cos(np.radians(lons[cols] - lon0))
    best = int(np.argmax(cosine))
    return float(lats[rows[best]]), float(lons[cols[best]])


def _plain(text):
    """Story text without its [[links]]."""
    return re.sub(r'\[\[([^\]|]*)(?:\|([^\]]*))?\]\]', lambda m: m.group(2) or m.group(1), str(text or '')).strip()


def _cell(lat, lon, shape):
    h, w = shape
    return min(h - 1, max(0, int((90 - float(lat)) / 180 * h))), int((float(lon) + 180) % 360 / 360 * w) % w


def _weather(world_dir, scope, place, season):
    from .gazetteer import _World, _num
    from .manuscript.scene_context import _weather as day_weather
    world = _World(world_dir)
    year_days = _num(((world.calendar or {}).get('year') or {}).get('days')) or 365.0
    lat, lon = place
    start, end = _season_days(season, year_days, lat < 0)
    seen, storms = {}, {}
    for index in range(WEATHER_SAMPLES):
        day = start + (end - start) * (index + .5) / WEATHER_SAMPLES
        reading = day_weather(world_dir, lat, lon, day, world.radius_km, world, year_days, ahead=0)
        if not reading:
            continue
        key = (reading['sky'], reading['water'], reading['wind'])
        row = seen.setdefault(key, {'count': 0, 'temperature': [], 'from': {}})
        row['count'] += 1
        row['temperature'].append(reading['temperature_c'])
        row['from'][reading['wind_from']] = row['from'].get(reading['wind_from'], 0) + 1
        for storm in reading.get('storms') or []:
            name = storm.get('name') or storm['kind']
            storms[name] = max(storms.get(name, 0), storm['wind'])
    if not seen:
        raise ValueError('This world keeps no weather year to read a weather table from')
    rows = []
    for (sky, water, wind), row in sorted(seen.items(), key=lambda item: -item[1]['count'])[:MAX_WEATHER_ROWS]:
        low, high = round(min(row['temperature'])), round(max(row['temperature']))
        heat = f'about {low} °C' if low == high else f'{low} to {high} °C'
        wind_from = max(row['from'], key=row['from'].get)
        weather = water if water != 'dry' else 'no rain'
        rows.append({'text': f'{sky.capitalize()}, {weather}, {wind} from the {wind_from}; {heat}.',
                     'weight': max(1, min(100, round(row['count'] * 20 / WEATHER_SAMPLES)))})
    for name, speed in list(storms.items())[:3]:
        rows.append({'text': f'{name[:1].upper() + name[1:]} passes near: winds of {round(speed)} m/s. Take shelter.',
                     'weight': 1})
    return rows


def _rumours(lore, scope, mask, realm_names):
    places = set(scope.get('places') or []) | set(realm_names)
    rows = []
    for row in lore.get('places_of_power') or []:
        if row.get('lat') is None or not mask[_cell(row['lat'], row['lon'], mask.shape)]:
            continue
        rows.append({'text': f"Folk speak of {row['name']}: {_plain(row.get('supernatural_phenomenon') or row.get('origin_legend'))}.",
                     'weight': 3})
    for hook in lore.get('story_hooks') or []:
        if hook.get('key_location') in places:
            rows.append({'text': f"{_plain(hook['title'])}. {_plain(hook.get('synopsis'))}"[:1000], 'weight': 3})
    for era in lore.get('timeline') or []:
        for event in era.get('events') or []:
            if event.get('location') in places and not str(event.get('event', '')).startswith('Proposal'):
                rows.append({'text': f"Word is that {_plain(event['event'])[:1].lower()}{_plain(event['event'])[1:]}"[:1000],
                             'weight': 2})
    realm_ids = {f'realm_{index + 1}': name for index, name in realm_names.items()}
    by_id = {row.get('id'): row.get('name') for row in lore.get('realms') or []}
    stances = {row['id']: row['label'] for row in (lore.get('diplomacy') or {}).get('stances') or []}
    for pair in (lore.get('diplomacy') or {}).get('pairs') or []:
        if pair.get('stance') in ('neutral', 'no contact'):
            continue
        for here, there in ((pair['a'], pair['b']), (pair['b'], pair['a'])):
            if here in realm_ids and by_id.get(there):
                rows.append({'text': f"Talk in {realm_ids[here]} is of {by_id[there]}: the two are "
                                     f"{stances.get(pair['stance'], pair['stance']).lower()}.", 'weight': 2})
                break
    rows = rows[:24]
    rows.extend([{'text': 'A traveller swears the old road is being watched; nobody can say by whom.', 'weight': 1},
                 {'text': 'An idle tale that turns out true. Choose one from the campaign, or write your own.', 'weight': 1}])
    return rows


def _loot(world_dir, lore, scope, mask, area):
    import numpy as np
    from .resources import RESOURCE_NAMES
    rows = []
    places = set(scope.get('places') or [])
    goods = {row.get('market_id'): row.get('goods') or [] for row in (lore.get('trade') or {}).get('resources') or []}
    for market in lore.get('markets') or []:
        inside = market.get('lat') is not None and mask[_cell(market['lat'], market['lon'], mask.shape)]
        if not (inside or market.get('name') in places):
            continue
        for good in goods.get(market['id'], [])[:8]:
            rows.append({'text': f"A bundle of {good['label']}, worth good coin in {market['name']}'s market.",
                         'weight': max(1, min(5, int(good.get('supply_index') or 1)))})
        if len(rows) >= 16:
            break
    with np.load(Path(world_dir) / 'world_data.npz', allow_pickle=False) as data:
        kinds = np.array(data['resource_primary_id']) if 'resource_primary_id' in data.files else None
    if kinds is not None and kinds.shape == mask.shape:
        valid = mask & (kinds > 0) & (kinds < len(RESOURCE_NAMES))
        if valid.any():
            counts = np.bincount(kinds[valid].astype(int), weights=area[valid], minlength=len(RESOURCE_NAMES))
            for index in np.argsort(-counts)[:4]:
                if counts[index] > 0:
                    rows.append({'text': f"Ore or stone from a {RESOURCE_NAMES[int(index)].lower()} worked nearby: "
                                         'a sample, a tool or a miner\'s pay.', 'weight': 2})
    rows.extend([{'text': 'A purse of coin in the local currency.', 'weight': 3},
                 {'text': 'Nothing of value: someone found the cache first.', 'weight': 2},
                 {'text': 'Something strange and old. Choose it from the campaign, or write your own.', 'weight': 1}])
    return rows


def _travel(world_dir, lore, scope, mask, area):
    import numpy as np
    rows = []
    groups = {}
    for biome in scope['biomes']:
        groups[family(biome['id'])] = groups.get(family(biome['id']), 0) + biome['share']
    for terrain, share in sorted(groups.items(), key=lambda item: -item[1])[:3]:
        rows.extend({'text': text, 'weight': max(1, round(share * 10))} for text in TRAVEL[terrain])
    places = set(scope.get('places') or [])
    roads = [row for row in (lore.get('trade') or {}).get('routes') or []
             if row.get('kind') == 'road' and (row.get('origin') in places or row.get('destination') in places)]
    for road, text in zip(roads[:4], ROAD_EVENTS):
        rows.append({'text': text.format(road=road['name']), 'weight': 2})
    with np.load(Path(world_dir) / 'world_data.npz', allow_pickle=False) as data:
        rivers = np.array(data['is_river']) if 'is_river' in data.files else None
    if rivers is not None and rivers.shape == mask.shape and float(area[mask & (rivers > 0)].sum()) > 0:
        share = float(area[mask & (rivers > 0)].sum() / area[mask].sum())
        rows.extend({'text': text, 'weight': max(1, round(share * 40))} for text in RIVER_EVENTS)
    rows.append({'text': 'An uneventful day: good time made, spirits up.', 'weight': 3})
    return rows


def world_prompts(world_dir, kind, scope, mask, lats, lons, area, season=None, realms=None):
    """Rows for the kinds read from the saved world: its weather year, its
    lore (places of power, story hooks, the Chronicle, diplomacy), its markets
    and deposits, and its roads and rivers, within the scope."""
    import json
    lore = json.loads((Path(world_dir) / 'world_lore.json').read_text(encoding='utf-8')) \
        if (Path(world_dir) / 'world_lore.json').exists() else {}
    if kind == 'weather':
        return _weather(world_dir, scope, anchor(mask, lats, lons, area), season)
    if kind == 'rumours':
        return _rumours(lore, scope, mask, realms or {})
    if kind == 'loot':
        return _loot(world_dir, lore, scope, mask, area)
    return _travel(world_dir, lore, scope, mask, area)
