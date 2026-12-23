"""Named places with auditable, optional geographic readings at their map pins.

This is a small projection of the gazetteer, not another place registry. Field
samples describe the pin, never a whole river, realm or region. Missing saved
values stay unknown; settlement-planner population estimates are not evidence.
"""
import math
from pathlib import Path

from .biomes import BIOME_NAMES
from .cell_data import pinned_cell_data
from .gazetteer import build_gazetteer_index
from .manifest import read_json, read_shared_json

KINDS = frozenset(('cities', 'realms', 'divisions', 'continents', 'lands', 'ranges',
                   'deserts', 'rivers', 'lakes', 'oceans', 'waters', 'powers',
                   'extremes', 'volcanoes', 'caves', 'coasts', 'springs', 'vents', 'landmarks', 'glacial',
                   'underworld',
                   'regionplaces', 'regiondivisions'))
#: A region world's own towns and divisions: listed first, and read from the
#: region's fine ground, not from the planet cell (a hundred km wide) under them.
REGION_KINDS = ('regionplaces', 'regiondivisions')
REGION_SOURCE = "The region map's own ground"
FIELDS = {'elevation': 'elevation', 'temperature': 'temp_annual', 'rainfall': 'precip_annual'}
NUMERIC = ('elevation', 'temperature', 'rainfall', 'population', 'coast')
LIMITS = {'elevation': (-100000, 100000), 'temperature': (-300, 1000),
          'rainfall': (0, 1000000), 'population': (0, 100000000000), 'coast': (0, 1000000)}


def number(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        return value if math.isfinite(value) else None
    except OverflowError:
        return None


def clean_criteria(value):
    """Version-one shortlist criteria, shared with the browser's visible fields."""
    keys = {'q', 'kind', 'realm', 'biome', 'port'} | {
        f'{key}_{bound}' for key in NUMERIC for bound in ('min', 'max')}
    if not isinstance(value, dict) or set(value) - keys:
        raise ValueError('Unsupported place criteria')
    result = {}
    for key, item in value.items():
        if key in ('q', 'kind', 'realm', 'biome', 'port'):
            if not isinstance(item, str) or len(item) > 120 or any(ord(c) < 32 for c in item):
                raise ValueError('Invalid place criterion')
            if key == 'kind' and item and item not in KINDS:
                raise ValueError('Unsupported place kind')
            if key == 'port' and item not in ('', 'yes', 'no'):
                raise ValueError('Choose ports, non-ports or either')
            if item.strip():
                result[key] = item.strip()
        else:
            low, high = LIMITS[key.rsplit('_', 1)[0]]
            if number(item) is None or not low <= item <= high:
                raise ValueError('Invalid geographic range')
            result[key] = item
    for key in NUMERIC:
        if result.get(key + '_min', -math.inf) > result.get(key + '_max', math.inf):
            raise ValueError('The minimum must not exceed the maximum')
    return result


def places(world_dir):
    # Never attach readings to the cached gazetteer entries themselves.
    result = []
    for row in build_gazetteer_index(world_dir)['entries']:
        lat, lon = number(row.get('lat')), number(row.get('lon'))
        if row.get('kind') not in KINDS or lat is None or lon is None \
                or not -90 <= lat <= 90 or not -180 <= lon <= 180:
            continue
        result.append({key: row.get(key) for key in
                       ('id', 'name', 'kind', 'kind_label', 'subtitle', 'lat', 'lon', 'search')})
    return result


def _settlement_facts(rows, settlements, summary, path, height):
    """A settlement's saved population, distance to the sea and harbour.

    The distance to the sea is the one reading the dossier, Travel and
    Settlement Studio state (world/coast_reading.py): to the sea's edge,
    0 on a cell that touches it. This view used to read the distance
    between cell centres instead, so a town the dossier put on the coast
    was "106.5 km from the sea" here.
    """
    from .coast_reading import cell_km, coast_reading
    config = read_json(str(path.parent / 'world_config.json'), {}) or {}
    cell = cell_km(height, (summary.get('planet') or {}).get('radius_km')
                   or config.get('radius_km') or 6371.0)
    flat_cell = ((summary.get('flat_world') or {}).get('grid') or {}).get('cell_km')
    if flat_cell:
        # A flat world's cells are its sheet's (world/flat_world.py), not
        # a globe's of its configured radius.
        cell = float(flat_cell)
    for row in rows:
        if row['kind'] != 'cities':
            continue
        site = settlements.get(row['id'].split(':', 1)[1], {})
        value = number(site.get('population'))
        if value is not None and value >= 0:
            row['facts']['population'] = value
            row['sources']['population'] = 'Saved settlement summary'
        reading = coast_reading(site, cell)
        if reading:
            row['facts']['coast'] = reading['distance_km']
            row['readings']['coast'] = reading['text']
            row['sources']['coast'] = f"Saved settlement summary, to the sea's edge; {reading['basis']}"
        if type(site.get('port')) is bool:
            row['facts']['port'] = site['port']
            row['sources']['port'] = 'Saved settlement summary'


def _region_facts(rows, world_dir):
    """A region world's towns and divisions: their people, height, climate
    and harbour as the region map settled them, and where to show them on
    it. Returns the ids filled."""
    from .gazetteer import _region_records
    places, divisions, maps = {}, {}, {}
    for prefix, (rid, level, record) in (_region_records(world_dir)
                                         if any(row['kind'] in REGION_KINDS for row in rows) else ()):
        kept = [(places, record.get('places')), (divisions, record.get('divisions'))]
        for held, listed in kept:
            for item in listed or []:
                held[prefix + item['id']] = item
                maps[prefix + item['id']] = f'{rid}:{level}'
    if not maps:
        return set()
    filled = set()
    for row in rows:
        if row['kind'] not in REGION_KINDS:
            continue
        key = row['id'].split(':', 1)[1]
        if key not in maps:
            continue
        row['region_map'] = maps[key]
        if row['kind'] == 'regiondivisions':
            division = divisions.get(key)
            if division:
                row['region_at'] = division.get('label_at')
            filled.add(row['id'])
            continue
        place = places.get(key)
        if not place:
            continue
        row['region_at'] = place.get('at')
        for fact, field in (('population', 'population'), ('elevation', 'height_m'),
                            ('temperature', 'temp_annual_c'), ('rainfall', 'precip_mm')):
            value = number(place.get(field))
            if value is not None:
                row['facts'][fact] = value
                row['sources'][fact] = REGION_SOURCE
        if type(place.get('port')) is bool:
            row['facts']['port'] = place['port']
            row['sources']['port'] = REGION_SOURCE
        filled.add(row['id'])
    return filled


def catalog(world_dir):
    rows = places(world_dir)
    summary = read_shared_json(str(Path(world_dir) / 'world_summary.json'), {}) or {}
    names = summary.get('names') or {}
    settlements = {f'{prefix}{i}': site for group, prefix in
                   (('cradles', 'C'), ('secondary_centres', 's'), ('towns', 't'))
                   for i, site in enumerate(summary.get(group) or [], 1) if isinstance(site, dict)}
    for row in rows:
        row['facts'] = {key: None for key in (*NUMERIC, 'realm', 'biome', 'port')}
        row['sources'] = {}
        row['readings'] = {}
    warnings = []
    path = Path(world_dir) / 'world_data.npz'
    regional = _region_facts(rows, world_dir)
    if not path.exists():
        _settlement_facts(rows, settlements, summary, path, None)
        warnings.append('No saved field archive: geographic readings are unavailable.')
    else:
        with pinned_cell_data(str(path)) as data:
            if 'elevation' not in data.files or data['elevation'].ndim != 2 or 0 in data['elevation'].shape:
                raise ValueError('The saved world has no usable geographic grid')
            height, width = shape = data['elevation'].shape
            _settlement_facts(rows, settlements, summary, path, height)
            fields = {key: data[key] for key in (*FIELDS.values(), 'realm', 'biome_id')
                      if key in data.files and data[key].shape == shape}
            for row in rows:
                if row['id'] in regional:
                    continue
                r = min(height - 1, max(0, int((90 - row['lat']) / 180 * height)))
                c = min(width - 1, max(0, int((row['lon'] + 180) / 360 * width)))
                def at(key):
                    return number(fields[key][r, c].item()) if key in fields else None
                row['cell'] = {'row': r, 'col': c, 'height': height, 'width': width}
                for key, field in FIELDS.items():
                    value = at(field)
                    if value is not None and (key != 'rainfall' or value >= 0):
                        row['facts'][key] = value
                        row['sources'][key] = 'Saved world cell at the map pin'
                for key, field in (('realm', 'realm'), ('biome', 'biome_id')):
                    value = at(field)
                    if value is None or value < 0 or value != int(value):
                        continue
                    label = (names.get('realms') or {}).get(f'C{int(value) + 1}') if key == 'realm' \
                        else BIOME_NAMES[int(value)] if int(value) < len(BIOME_NAMES) else None
                    if label:
                        row['facts'][key] = {'id': f'C{int(value) + 1}', 'name': str(label)} if key == 'realm' else str(label)
                        row['sources'][key] = 'Saved world cell at the map pin'
    # On a disc world a place is so far from the hub, on a bearing, as the
    # map reads it, never its hidden globe's degrees (world/disc_worlds.py).
    from .disc_worlds import disc_of, hub_of
    disc = disc_of(str(world_dir))
    if disc is not None:
        for row in rows:
            row['hub'] = hub_of(disc, row['lat'], row['lon'])
    # A region world's towns first, the largest first; then the planet's.
    order = {'regionplaces': 0, 'regiondivisions': 1, 'cities': 2}
    rows.sort(key=lambda row: (order.get(row['kind'], 3),
                               -(row['facts']['population'] or 0) if row['kind'] == 'regionplaces' else 0,
                               row['name'].casefold(), row['id']))
    return {'version': 1, 'world_name': names.get('world') or summary.get('world_name') or 'Your world',
            'entries': rows, 'warnings': warnings,
            'coverage': {key: sum(row['facts'][key] is not None for row in rows)
                         for key in (*NUMERIC, 'realm', 'biome', 'port')}}
