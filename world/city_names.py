"""Names for a city's streets, quarters, gates, landmarks, bridges and water (Delta V15).

A city opened from a world place is named in that place's tongue: the
language its own name was drawn in, else its realm's, else the world's first
family. A blank city takes the tongue its author chose, or the default family.

Every name is a pure function of the place, the tongue and the feature's id
(``district:street:12`` and the like, web/cartovox-city-doc.js), so the same
city asks again after a reopen or a rebuild and is told the same names. Two
features of one request never share a name, and no name repeats one the
world's name registry already gives a place: on a clash the feature draws
again, the next draw of its own sequence.

The words that say what a feature is ("Street", "Gate", "Bridge") are the
map's, as "The Sea of X" is; the name itself is the tongue's, with its stress
and accent marks (world/tongues.py ``stress`` and ``accent``).
"""
from __future__ import annotations

import hashlib
import os
import re
from typing import Any, Dict, Iterable, List, Mapping, Optional

import numpy as np

from .manifest import read_json

FORMAT = 'cartovox-city-names'
VERSION = 1
#: The most features one request names.
MAX_FEATURES = 20_000
MAX_FEATURE_ID = 120
KINDS = ('street', 'district', 'gate', 'landmark', 'bridge', 'square', 'quay', 'water', 'inn', 'keeper',
         # The town's own name, for the city builder's New name button on a blank city.
         'town')

# What the map prints round a name, by what the feature is. A street's
# class picks its words; a stepped street is Steps whatever its class.
STREET_WORDS = {
    'high': ('Road', 'Way', 'High Street'),
    'avenue': ('Avenue', 'Way', 'Parade'),
    # A town's or a quarter's own main street: the street its market and inns stand on,
    # not a city's avenue.
    'main': ('Street', 'High Street', 'Market Street', 'Gate'),
    'street': ('Street', 'Row', 'Street', 'Walk'),
    'lane': ('Lane', 'Close', 'Wynd'),
    'alley': ('Alley', 'Passage', 'Wynd', 'Close'),
    'stepped': ('Steps', 'Stair'),
    # A village's or a hamlet's one street: it holds no market.
    'village': ('Street', 'Row', 'Lane'),
    # A castle's ways from its gate through its baileys, its drawbridge, and its road in:
    # a castle's gate passage was named an Alley.
    'castle': ('Way', 'Ride'),
    'drawbridge': ('Bridge', 'Drawbridge'),
    'road': ('Road', 'Way'),
}
DISTRICT_WORDS = {
    'docks': ('Docks', 'Wharf', 'Quays'), 'market': ('Market Quarter', 'Cheaping'),
    'markets': ('Market Quarter', 'Cheaping'), 'temple': ('Close', 'Precinct'),
    'civic': ('Precinct', 'Court'), 'wealthy': ('Heights', 'Gardens', 'Hill'),
    'slum': ('Rookery', 'Warren', 'End'), 'slums': ('Rookery', 'Warren', 'End'),
    'craft': ('Row', 'Yards'), 'industry': ('Works', 'Yards'), 'university': ('Schools', 'College Quarter'),
    'park': ('Park', 'Gardens', 'Green'), 'parks': ('Park', 'Gardens', 'Green'),
    'square': ('Square', 'Place', 'Cross'), 'green': ('Green',), 'churchyard': ('Churchyard', 'Kirkyard'),
    'cemetery': ('Burial Ground', 'Barrows'), 'cemeteries': ('Burial Ground', 'Barrows'),
    'farm': ('Fields', 'Tofts'), 'suburb': ('Fields', 'Without', 'Tofts'),
    'barracks': ('Garrison', 'Lines'), 'warehouse': ('Stores', 'Warehouses'),
    'old-town': ('Old Town',), 'old town': ('Old Town',), 'oldtown': ('Old Town',),
}
DISTRICT_DEFAULT = ('Quarter', 'Ward', 'Side', 'End')
#: District types named as the city's old town ("Old X"): one district a city at most.
OLD_TOWN_TYPES = ('old-town', 'old town', 'oldtown')
LANDMARK_WORDS = {
    'stadium': ('Stadium',), 'church': ('Church',), 'barracks': ('Barracks',), 'mansion': ('Mansion', 'Manor'),
    'temple': ('Temple', 'Shrine'), 'cathedral': ('Cathedral', 'Minster'),
    # A medina's: its Friday mosque at the souk, and the mosques of its quarters. Its
    # central mosque was labelled a Shrine.
    'great mosque': ('Great Mosque', 'Friday Mosque'), 'mosque': ('Mosque',),
    'palace': ('Palace', 'Hall'), 'castle': ('Castle', 'Keep'), 'citadel': ('Citadel', 'Keep'),
    'keep': ('Keep',), 'market': ('Market', 'Market Cross'), 'university': ('College', 'Academy'),
    'arena': ('Arena', 'Circus'), 'harbour fort': ('Fort', 'Battery'), 'fort': ('Fort',),
    'aqueduct': ('Aqueduct', 'Conduit'), 'cemetery': ('Cemetery', 'Burial Ground'),
    'park': ('Gardens', 'Park'), 'fountain': ('Fountain',), 'well': ('Well',),
    'tower': ('Tower',), 'guildhall': ('Guildhall',), 'lighthouse': ('Light', 'Lighthouse'),
}
LANDMARK_DEFAULT = ('Hall', 'House', 'Cross')
SQUARE_WORDS = ('Square', 'Place', 'Market', 'Court')
QUAY_WORDS = ('Quay', 'Wharf', 'Staithe')
# Water on the city's sheet the world gives no name: a bay of the sea, a lake, a
# river, by its class.
WATER_WORDS = {
    'sea': ('Bay', 'Sound', 'Roads', 'Haven'), 'lake': ('Lake', 'Mere', 'Water'),
    'river': ('River', 'Water', 'Brook'), 'canal': ('Canal', 'Cut'), 'pond': ('Pond', 'Pool'),
    # A salt flat (web/cartovox-city-terrain.js SALT_KIND): dry crust, named as a pan.
    'salt': ('Flats', 'Pan', 'Salt Pan'),
}
# An inn's sign (The Crown, The Swan and Anchor), or its keeper's family's arms.
INN_SIGNS = ('Crown', 'Anchor', 'Swan', 'Bell', 'Plough', 'Lamb', 'Bull', 'Stag', 'Boar', 'Lion',
             'Wheatsheaf', 'Ship', 'Rose', 'Star', 'Harp', 'Mitre', 'Cock', 'Hart', 'Lantern', 'Barley Mow',
             'Pelican', 'Green Man', 'Black Horse', 'Three Cups', 'Fleece')
INN_WORDS = ('Arms', 'Inn', 'Tavern')
# Streets a town names for what stood or was sold on them, not for a word of
# its own tongue: about one street in six.
TRADE_PLACES = ('Mill', 'Well', 'Market', 'Church', 'Castle', 'Tanners', 'Smiths', 'Weavers',
                'Bakers', 'Fishers', 'Coopers', 'Chandlers', 'Old', 'New', 'High', 'Low',
                'North', 'South', 'East', 'West')


def _hash(*parts: Any) -> int:
    text = '\x1f'.join(str(part) for part in parts)
    return int.from_bytes(hashlib.sha256(text.encode('utf-8')).digest()[:8], 'big')


def _json(world_dir: str, name: str, default: Any) -> Any:
    value = read_json(os.path.join(world_dir, name), default)
    return value if isinstance(value, type(default)) else default


# ---------------------------------------------------------------------------
# Who lives at a place
# ---------------------------------------------------------------------------

def _realm_of(world_dir: str, place_id: str, site: Optional[Mapping[str, Any]]) -> Optional[str]:
    """The realm (``C3``) a world settlement belongs to, from its record or the realm field."""
    record = site or {}
    realm_id = record.get('realm_id')
    if isinstance(realm_id, (int, float)) and not isinstance(realm_id, bool) and realm_id >= 0:
        return f'C{int(realm_id) + 1}'
    if re.fullmatch(r'C[0-9]+', str(place_id)):
        return str(place_id)
    lat, lon = record.get('lat'), record.get('lon')
    cell = (record.get('row'), record.get('col'))
    if not all(isinstance(v, (int, float)) for v in (lat, lon)) and not all(isinstance(v, (int, float)) for v in cell):
        return None
    try:
        from .cell_data import open_cell_data
        with open_cell_data(os.path.join(world_dir, 'world_data.npz')) as data:
            if 'realm' not in data.files:
                return None
            realm = data['realm']
            if realm.ndim != 2:
                return None
            height, width = realm.shape
            if all(isinstance(v, (int, float)) for v in (lat, lon)):
                row = min(height - 1, max(0, int((90.0 - float(lat)) / 180.0 * height)))
                col = min(width - 1, max(0, int(((float(lon) + 180.0) % 360.0) / 360.0 * width)))
            else:
                # A held pass is saved by its cell on the world's grid.
                row, col = min(height - 1, max(0, int(cell[0]))), int(cell[1]) % width
            value = int(realm[row, col])
    except (OSError, ValueError, KeyError):
        return None
    return f'C{value + 1}' if value >= 0 else None


def place_culture(world_dir: str, place_id: str, *, region: Optional[str] = None,
                  site: Optional[Mapping[str, Any]] = None,
                  summary: Optional[Mapping[str, Any]] = None) -> Dict[str, Any]:
    """The realm, people and tongue of a world place, as far as the world records them.

    ``{tongue_id, tongue, tongue_source, realm_id, realm, people, demonym,
    culture_id, culture}``; a field the world does not record is None.
    ``summary`` is world_summary.json when the caller has already read it.
    """
    if not isinstance(summary, Mapping):
        summary = _json(world_dir, 'world_summary.json', {})
    names = summary.get('names') or {}
    etymology = (names.get('etymology') or {}).get('cities') or {}
    languages = names.get('languages') or {}
    realm_id = _realm_of(world_dir, place_id, site)
    tongue, source = None, None
    own = etymology.get(place_id) if isinstance(etymology, Mapping) else None
    if isinstance(own, Mapping) and own.get('lang'):
        tongue, source = str(own['lang']), 'the language of its own name'
    if tongue is None and region:
        tongue = _region_language(world_dir, region, place_id)
        source = 'the language of its region' if tongue else None
    if tongue is None and realm_id and languages.get(realm_id):
        tongue, source = str(languages[realm_id]), 'the language of its realm'
    if tongue is None and languages:
        tongue, source = str(next(iter(languages.values()))), "the world's first tongue"
    realm = (names.get('realms') or {}).get(realm_id) if realm_id else None
    culture_id = culture = None
    if realm_id:
        lore = _json(world_dir, 'world_lore.json', {})
        owner = int(realm_id[1:]) - 1
        record = next((row for row in lore.get('realms') or [] if isinstance(row, Mapping)
                       and ((row.get('provenance') or {}).get('realm_owner_id') == owner
                            or (realm and row.get('name') == realm))), None) or {}
        culture_id = record.get('culture_id')
        found = next((row for row in lore.get('cultures') or [] if isinstance(row, Mapping)
                      and culture_id is not None and str(row.get('id')) == str(culture_id)), None)
        culture = (found or {}).get('name')
    return {
        'tongue_id': tongue, 'tongue': _tongue_label(world_dir, tongue) if tongue else None,
        'tongue_source': source,
        'realm_id': realm_id, 'realm': realm,
        'people': (names.get('peoples') or {}).get(realm_id) if realm_id else None,
        'demonym': (names.get('demonyms') or {}).get(realm_id) if realm_id else None,
        'culture_id': None if culture_id is None else str(culture_id), 'culture': culture,
    }


def _region_language(world_dir: str, region: str, place_id: str) -> Optional[str]:
    """A region world's own place speaks the tongue its region card records."""
    try:
        from .region_gazetteer import parse_region
        from .region_peoples import read, place_of
        rid, level = parse_region(region)
        record = read(world_dir, rid, level, build_missing=False)
        place = place_of(record, place_id) if record else None
    except (OSError, ValueError, KeyError, TypeError, ImportError):
        return None
    naming = (place or {}).get('naming') or {}
    language = naming.get('language') or (place or {}).get('language')
    return str(language) if language else None


def _tongue_label(world_dir: Optional[str], key: str) -> str:
    from .names import family_label, installed_tongues
    if world_dir is None:
        return family_label(key)
    from .tongues import specs_from_world_dir
    with installed_tongues(specs_from_world_dir(world_dir)):
        return family_label(key)


# ---------------------------------------------------------------------------
# Naming
# ---------------------------------------------------------------------------

def _clean_features(features: Any) -> List[Dict[str, str]]:
    if not isinstance(features, list):
        raise ValueError('Send the features to name as a list')
    if len(features) > MAX_FEATURES:
        raise ValueError(f'Name at most {MAX_FEATURES:,} features at a time')
    out, seen = [], set()
    for row in features:
        if not isinstance(row, Mapping):
            raise ValueError('Each feature to name is an object')
        ident = row.get('id')
        if not (isinstance(ident, str) and 0 < len(ident) <= MAX_FEATURE_ID):
            raise ValueError('Each feature to name has an id of 1-120 characters')
        kind = row.get('kind')
        if kind not in KINDS:
            raise ValueError(f'Name streets, districts, gates, landmarks, bridges, squares, quays, water, inns '
                             f'or keepers, not {kind!r}')
        if ident in seen:
            continue
        seen.add(ident)
        clean = {'id': ident, 'kind': kind}
        for key in ('class', 'type', 'toward', 'river'):
            value = row.get(key)
            if isinstance(value, str) and value.strip():
                clean[key] = value.strip()[:80]
        if row.get('stepped') is True:
            clean['stepped'] = 'yes'
        out.append(clean)
    # Stable order: the same set of features is named the same whatever order it came in.
    return sorted(out, key=lambda row: row['id'])


def _words(row: Mapping[str, str]) -> tuple:
    kind = row['kind']
    if kind == 'street':
        if row.get('stepped'):
            return STREET_WORDS['stepped']
        return STREET_WORDS.get(str(row.get('class') or 'street').lower(), STREET_WORDS['street'])
    if kind == 'district':
        return DISTRICT_WORDS.get(str(row.get('type') or '').lower(), DISTRICT_DEFAULT)
    if kind == 'landmark':
        return LANDMARK_WORDS.get(str(row.get('type') or '').lower(), LANDMARK_DEFAULT)
    if kind == 'square':
        return SQUARE_WORDS
    if kind == 'quay':
        return QUAY_WORDS
    if kind == 'gate':
        return ('Gate',)
    if kind == 'inn':
        return INN_WORDS
    if kind == 'keeper':
        return ('',)
    if kind == 'water':
        return WATER_WORDS.get(str(row.get('class') or '').lower(), WATER_WORDS['lake'])
    return ('Bridge',)


class _Namer:
    """One city's speech: a dialect of its tongue, seeded by the place."""

    def __init__(self, tongue: str, place_key: str):
        from .names import Language, family_specs
        if tongue not in family_specs():
            raise ValueError(f'No tongue called {tongue!r} in this world')
        self.tongue = tongue
        self.place_key = place_key
        self.lang = Language(tongue, _hash('city-dialect', place_key, tongue) % 2**32)

    def _stem(self, rng: np.random.Generator, domain: str) -> tuple:
        from .names import _compose_gloss
        stem, parts = self.lang.stem(rng, domain)
        marked = self.lang.mark(stem)
        return marked, stem, _compose_gloss(parts)

    def draw(self, row: Mapping[str, str], attempt: int) -> Dict[str, Any]:
        rng = np.random.default_rng(_hash('city-name', self.place_key, self.tongue, row['id'], attempt) % 2**63)
        words = _words(row)
        word = words[int(rng.integers(0, len(words)))]
        kind, roll = row['kind'], float(rng.random())
        if kind == 'town':
            # A town's own name, as the world names its towns (world/name_forge.py kind town).
            record = self.lang.compose(rng, 'city')
            name = str(record.get('name') or record.get('stem') or '')
            return {'name': name, 'stem': record.get('stem') or name, 'gloss': record.get('gloss') or None,
                    'say': record.get('say') or None, 'ipa': record.get('ipa') or None}
        if kind == 'keeper':
            # A shopkeeper or an innkeeper: a given name and a family name of the tongue.
            given = self.lang.mark(self.lang.stem(rng, 'person')[0])
            family = self.lang.mark(self.lang.stem(rng, 'person')[0])
            readable, ipa = self.lang.say(f'{given} {family}')
            return {'name': f'{given} {family}', 'stem': family, 'gloss': None, 'say': readable, 'ipa': ipa}
        if kind == 'inn':
            sign = INN_SIGNS[int(rng.integers(0, len(INN_SIGNS)))]
            if roll < 0.5:
                return {'name': f'The {sign}', 'stem': sign, 'gloss': None, 'say': None, 'ipa': None}
            if roll < 0.75:
                other = INN_SIGNS[int(rng.integers(0, len(INN_SIGNS)))]
                if other != sign:
                    return {'name': f'The {sign} and {other}', 'stem': sign, 'gloss': None, 'say': None, 'ipa': None}
            # The arms of a family of the town.
            person = self.lang.mark(self.lang.stem(rng, 'person')[0])
            readable, ipa = self.lang.say(person)
            return {'name': f'The {person} {word}', 'stem': person, 'gloss': None, 'say': readable, 'ipa': ipa}
        # Roads and gates are named for where they lead, when the plan says.
        toward = row.get('toward')
        if toward and kind in ('gate', 'street') and roll < 0.7:
            name = f'{toward} {"Gate" if kind == "gate" else "Road"}'
            return {'name': name, 'stem': toward, 'gloss': None, 'say': None, 'ipa': None}
        if kind == 'bridge' and row.get('river') and roll < 0.25:
            return {'name': f"{row['river']} Bridge", 'stem': row['river'], 'gloss': None, 'say': None, 'ipa': None}
        # A hamlet has no market or castle to name a street for, nor a castle's own ways.
        if kind == 'street' and roll < 0.16 and row.get('class') not in ('village', 'castle', 'drawbridge', 'road'):
            place = TRADE_PLACES[int(rng.integers(0, len(TRADE_PLACES)))]
            return {'name': f'{place} {word}', 'stem': place, 'gloss': None, 'say': None, 'ipa': None}
        if kind in ('street', 'bridge', 'square', 'landmark') and roll < 0.34:
            # Somebody's: a founder, a saint, a builder.
            person = self.lang.mark(self.lang.stem(rng, 'person')[0])
            owner = person + ("'" if person.endswith('s') else "'s")
            name = f'{owner} {word}'
            readable, ipa = self.lang.say(person)
            return {'name': name, 'stem': person, 'gloss': None, 'say': readable, 'ipa': ipa}
        marked, stem, gloss = self._stem(rng, 'city')
        readable, ipa = self.lang.say(stem)
        if kind == 'landmark' and word in ('Temple', 'Shrine', 'Citadel', 'Cathedral', 'Great Mosque', 'Mosque') and float(rng.random()) < 0.5:
            name = f'{word} of {marked}'
        elif kind == 'district' and word in ('Old Town',):
            name = f'Old {marked}'
        elif kind == 'district' and float(rng.random()) < 0.3:
            name = marked
        else:
            name = f'{marked} {word}'
        return {'name': name, 'stem': marked, 'gloss': gloss or None, 'say': readable, 'ipa': ipa}


def _taken(world_dir: Optional[str], summary: Optional[Mapping[str, Any]] = None) -> set:
    """Every name the world's registry already gives a place, folded."""
    if world_dir is None:
        return set()
    if not isinstance(summary, Mapping):
        summary = _json(world_dir, 'world_summary.json', {})
    out = set()
    registry = _json(world_dir, 'name_registry.json', {})
    for row in registry.get('records') or []:
        if isinstance(row, Mapping) and isinstance(row.get('canonical'), str):
            out.add(row['canonical'].casefold())
    names = summary.get('names') or {}
    for bucket in ('cities', 'realms', 'rivers', 'lakes', 'ranges', 'continents'):
        for value in (names.get(bucket) or {}).values():
            if isinstance(value, str):
                out.add(value.casefold())
    return out


def _name_all(namer: _Namer, rows: Iterable[Mapping[str, str]], taken: set) -> Dict[str, Any]:
    names: Dict[str, str] = {}
    records: Dict[str, Dict[str, Any]] = {}
    used = set(taken)
    old_town = False
    for row in rows:
        # One "Old" district a city: a second old-town quarter is named as a quarter
        # (a star fort's every district was "Old" something).
        if row['kind'] == 'district' and str(row.get('type') or '').lower() in OLD_TOWN_TYPES:
            if old_town:
                row = {**row, 'type': 'quarter'}
            old_town = True
        record = None
        for attempt in range(8):
            record = namer.draw(row, attempt)
            if record['name'].casefold() not in used:
                break
        used.add(record['name'].casefold())
        names[row['id']] = record['name']
        records[row['id']] = {'kind': row['kind'], **record}
    return {'names': names, 'records': records}


def city_names(world_dir: str, place_id: str, features: Any, *, tongue_id: Optional[str] = None,
               region: Optional[str] = None) -> Dict[str, Any]:
    """Names for a world city's features, in the place's tongue unless ``tongue_id`` says otherwise."""
    from .names import installed_tongues
    from .tongues import specs_from_world_dir
    if not (isinstance(place_id, str) and re.fullmatch(r'[A-Za-z0-9_.-]{1,80}', place_id)):
        raise ValueError('Name a place by its id')
    rows = _clean_features(features)
    from .settlement_context import _places
    # world_summary.json is the largest file a world keeps; read it once.
    summary, places = _places(world_dir)
    site = next((row for row in places if row.get('id') == place_id), None)
    if site is None and not region:
        raise FileNotFoundError('This place is not in the world')
    culture = place_culture(world_dir, place_id, region=region, site=site, summary=summary)
    config = _json(world_dir, 'world_config.json', {})
    place_key = f"{config.get('seed', 0)}:{place_id}"
    with installed_tongues(specs_from_world_dir(world_dir)):
        from .names import default_family_order, family_label
        tongue = tongue_id or culture['tongue_id'] or default_family_order()[0]
        namer = _Namer(tongue, place_key)
        named = _name_all(namer, rows, _taken(world_dir, summary))
        label = family_label(tongue)
    return {'format': FORMAT, 'version': VERSION, 'place_id': place_id,
            'tongue': {'id': tongue, 'label': label,
                       'source': 'chosen' if tongue_id else culture['tongue_source'] or 'the default family'},
            'culture': culture, **named}


# The family a blank city speaks when its author chose none, by the tradition of its
# plan (web/cartovox-city-styles.js) and then by its climate (the city builder's
# Farming): before, a walled medina in the desert was "Bjornabrenn" like any northern
# market town.
STYLE_TONGUES = {'walled-medina': 'qadir', 'castle-town': 'shen', 'grid-capital': 'shen',
                 'roman-castrum': 'aeloria'}
BIOME_TONGUES = {'desert': 'qadir', 'tropical': 'motu', 'steppe': 'khorash', 'tundra': 'vahlen',
                 'forest': 'vahlen'}
#: A temperate place this warm (degrees C) farms vines and olives, and speaks the south's tongue.
WARM_TEMPERATE_C = 15


def default_tongue(style: Optional[str] = None, biome: Optional[str] = None,
                   temperature: Any = None) -> tuple:
    """The family a blank city's names are in, and why: ``(id, source)``."""
    from .names import default_family_order, family_specs
    known = family_specs()
    chosen = STYLE_TONGUES.get(str(style or ''))
    if chosen in known:
        return chosen, 'fitting its city style'
    biome = str(biome or '').lower()
    chosen = BIOME_TONGUES.get(biome)
    warm = isinstance(temperature, (int, float)) and not isinstance(temperature, bool) and temperature >= WARM_TEMPERATE_C
    if chosen is None and biome in ('temperate', '') and warm:
        chosen = 'aeloria'
    if chosen in known:
        return chosen, 'fitting its climate'
    return default_family_order()[0], 'the default family'


def blank_city_names(features: Any, *, seed: Any = 0, tongue_id: Optional[str] = None,
                     style: Optional[str] = None, biome: Optional[str] = None,
                     temperature: Any = None) -> Dict[str, Any]:
    """Names for a blank city's features, in a chosen built-in family, else the one its
    style and climate fit (``default_tongue``)."""
    from .names import family_catalog, family_label, family_specs
    if not isinstance(seed, int) or isinstance(seed, bool) or not 0 <= seed < 2**53:
        raise ValueError('The city seed must be a whole number')
    if tongue_id is not None and tongue_id not in family_specs():
        raise ValueError(f'No language family called {tongue_id!r}')
    rows = _clean_features(features)
    tongue, source = (tongue_id, 'chosen') if tongue_id else default_tongue(style, biome, temperature)
    named = _name_all(_Namer(tongue, f'blank:{seed}'), rows, set())
    # The families a blank city's author may choose from, for the city builder's menu.
    families = [{'id': row['id'], 'label': row['label']} for row in family_catalog() if not row.get('custom')]
    return {'format': FORMAT, 'version': VERSION, 'place_id': None,
            'tongue': {'id': tongue, 'label': family_label(tongue), 'source': source},
            'culture': None, 'families': families, **named}
