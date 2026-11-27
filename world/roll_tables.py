"""Revisioned author roll tables grounded in saved regional and biome context."""
from __future__ import annotations

import html
import json
import math
from pathlib import Path
import re
import secrets
import threading

from .biomes import BIOMES
from .manifest import atomic_write_json, read_json
from .roll_table_templates import KINDS, SEASONS, WORLD_KINDS, prompts, world_prompts

FILE = 'roll_tables.json'
#: A table of names sent from the name forge (web/name-forge.js): its scope
#: is the tongue the names were made in, with no ground under it.
NAMES_KIND = 'names'
MAX_BYTES = 8 * 1024 * 1024
MAX_TABLES = 100
MAX_ROWS = 100
#: A foraging result restocks this many days of supplies at most.
MAX_FORAGE_DAYS = 30
LOCK = threading.RLock()
IDENTITY = re.compile(r'[a-zA-Z0-9_-]{1,80}')
NOTICE = 'Story suggestions, not simulated events or real-world foraging advice. Review and edit for your campaign.'


class Conflict(ValueError):
    pass


def source_stamp(world_dir):
    root = Path(world_dir)
    files = ('world_data.npz', 'world.json', 'world_summary.json', 'world_lore.json', 'regional_projects.json')
    result = []
    for name in files:
        path = root / name
        if path.is_symlink():
            raise ValueError('Roll table context cannot read symbolic links')
        stat = path.stat() if path.exists() else None
        result.append((name, stat.st_size, stat.st_mtime_ns, stat.st_ino) if stat else (name,))
    return tuple(result)


def text(value, maximum, label, required=True):
    if not isinstance(value, str) or len(value) > maximum or any(ord(c) < 32 and c not in '\n\t' for c in value):
        raise ValueError(f'{label} must be text of at most {maximum} characters')
    value = value.strip()
    if required and not value:
        raise ValueError(f'{label} must not be empty')
    return value


def entries(value):
    if not isinstance(value, list) or not 1 <= len(value) <= MAX_ROWS:
        raise ValueError('A table needs 1 to 100 results')
    result = []
    for row in value:
        if not isinstance(row, dict) or type(row.get('weight')) is not int or not 1 <= row['weight'] <= 100:
            raise ValueError('Each result weight must be an integer from 1 to 100')
        item = {'text': text(row.get('text'), 1000, 'Result'), 'weight': row['weight']}
        # Days of supplies the result restocks (a foraging table's, world/campaign.py forage).
        if row.get('days') is not None:
            if type(row['days']) is not int or not 0 <= row['days'] <= MAX_FORAGE_DAYS:
                raise ValueError(f'Days of supplies must be a whole number from 0 to {MAX_FORAGE_DAYS}')
            item['days'] = row['days']
        result.append(item)
    return result


def read(world_dir):
    path = Path(world_dir) / FILE
    if path.is_symlink():
        raise ValueError('Roll tables must not be a symbolic link')
    if not path.exists():
        return {'schema': 1, 'revision': 0, 'tables': []}
    if path.stat().st_size > MAX_BYTES:
        raise ValueError('Roll tables exceed 8 MiB')
    value = json.loads(path.read_text(encoding='utf-8'))
    if not isinstance(value, dict) or value.get('schema') != 1 or type(value.get('revision')) is not int or value['revision'] < 0:
        raise ValueError('Roll table storage needs schema 1 and a valid revision')
    tables = value.get('tables')
    if not isinstance(tables, list) or len(tables) > MAX_TABLES:
        raise ValueError('A world supports up to 100 roll tables')
    keys = set()
    for row in tables:
        if not isinstance(row, dict) or not isinstance(row.get('id'), str) or not IDENTITY.fullmatch(row['id']) or row['id'] in keys:
            raise ValueError('Roll tables need unique valid identities')
        keys.add(row['id'])
        row['title'] = text(row.get('title'), 160, 'Table title')
        row['notes'] = text(row.get('notes', ''), 4000, 'Table notes', False)
        row['entries'] = entries(row.get('entries'))
        if (row.get('kind') not in KINDS and row.get('kind') != NAMES_KIND) or not isinstance(row.get('scope'), dict) \
                or not isinstance(row['scope'].get('name'), str):
            raise ValueError('Roll tables need a valid kind and saved scope')
        scope = row['scope']
        text(scope.get('id'), 120, 'Scope identity')
        text(scope['name'], 200, 'Scope name')
        if row['kind'] == NAMES_KIND:
            continue
        biomes = scope.get('biomes')
        places = scope.get('places')
        if not isinstance(biomes, list) or not 1 <= len(biomes) <= len(BIOMES) or type(scope.get('cells')) is not int or scope['cells'] < 1:
            raise ValueError('Saved table context needs biome shares and a positive cell count')
        for biome in biomes:
            if not isinstance(biome, dict):
                raise ValueError('Saved biome context must be an object')
            text(biome.get('id'), 80, 'Biome identity')
            text(biome.get('name'), 120, 'Biome name')
            share = biome.get('share')
            if type(share) not in (float, int) or not math.isfinite(share) or not 0 <= share <= 1:
                raise ValueError('Saved biome shares must be finite fractions')
        if not isinstance(places, list) or len(places) > 8:
            raise ValueError('Saved table context supports up to eight nearby places')
        for place in places:
            text(place, 200, 'Place name')
        if row.get('source_revision') is not None:
            text(row['source_revision'], 80, 'Source revision')
    return value


def catalog(world_dir, masks=False):
    """Area-weighted context from the saved grid, including date-line regions.

    With ``masks`` each scope also carries its cells (``_mask``) and the
    realms they hold (``_realms``), with the grid's latitudes, longitudes and
    cell areas (``_grid``), for the kinds that read the world under it.
    """
    import numpy as np
    from .gazetteer import build_gazetteer_index
    from .regional_projects import load_regional_projects
    root = Path(world_dir)
    before = source_stamp(root)
    with np.load(root / 'world_data.npz', allow_pickle=False) as data:
        biome = np.array(data['biome_id'])
        realm = np.array(data['realm']) if 'realm' in data.files else None
    if biome.ndim != 2 or not biome.size or (realm is not None and realm.shape != biome.shape):
        raise ValueError('Saved biome and realm grids must share a two-dimensional shape')
    h, w = biome.shape
    lats = 90 - (np.arange(h) + .5) * 180 / h
    lons = -180 + (np.arange(w) + .5) * 360 / w
    area = np.broadcast_to(np.cos(np.radians(lats))[:, None], (h, w))
    places = build_gazetteer_index(str(root)).get('entries', [])
    names = {row['id']: row['name'] for row in places}
    result = []

    def scope(key, name, mask):
        valid = mask & (biome >= 0) & (biome < len(BIOMES))
        if not valid.any():
            return
        counts = np.bincount(biome[valid].astype(int), weights=area[valid], minlength=len(BIOMES))
        types = [{'id': BIOMES[i][0], 'name': BIOMES[i][1], 'share': round(float(counts[i] / counts.sum()), 4)}
                 for i in np.argsort(-counts) if counts[i] > 0]
        local = []
        for row in places:
            if row.get('kind') != 'cities' or row.get('lat') is None or row.get('lon') is None:
                continue
            rr = min(h - 1, max(0, int((90 - row['lat']) / 180 * h)))
            cc = int((row['lon'] + 180) % 360 / 360 * w) % w
            if mask[rr, cc]:
                local.append(row['name'])
        result.append({'id': key, 'name': str(name), 'biomes': types, 'places': local[:8], 'cells': int(valid.sum())})
        if masks:
            held = np.unique(realm[mask & (realm >= 0)]) if realm is not None else []
            result[-1].update(_mask=mask, _grid=(lats, lons, area),
                              _realms={int(n): names.get('realms:C' + str(int(n) + 1), 'Realm ' + str(int(n) + 1)) for n in held})

    for i, (identifier, name, _) in enumerate(BIOMES):
        if (biome == i).any():
            scope('biome:' + identifier, name, biome == i)
    if realm is not None:
        for identifier in np.unique(realm[realm >= 0]):
            numeric = int(identifier)
            scope('realm:' + str(numeric), names.get('realms:C' + str(numeric + 1), 'Realm ' + str(numeric + 1)), realm == identifier)
    projects = load_regional_projects(str(root), decorate=False)
    if projects.get('skipped_records'):
        raise ValueError('Repair damaged regional projects before generating regional roll tables')
    for project in projects.get('projects', []):
        south, north, west, east = project['bounds']
        columns = ((lons - west) % 360) <= east - west
        mask = ((lats >= south) & (lats <= north))[:, None] & columns[None, :]
        scope('region:' + project['id'], project['title'], mask)
    if before != source_stamp(root):
        raise Conflict('The world changed while reading roll table context. Reload and try again.')
    return result


def describe(world_dir, include_scopes=True):
    value = read(world_dir)
    revision = (read_json(str(Path(world_dir) / 'world.json'), {}) or {}).get('active_revision')
    for table in value['tables']:
        table['stale'] = table.get('source_revision') != revision
        table['total'] = sum(row['weight'] for row in table['entries'])
    value['notice'] = NOTICE
    if include_scopes:
        value['scopes'] = catalog(world_dir)
        value['kinds'] = KINDS
    return value


def update(world_dir, command):
    with LOCK:
        value = read(world_dir)
        action = command.get('action')
        # A table of forged names is only ever added, so it needs no revision:
        # it cannot write over a table another window changed.
        if action != 'from_names' and (type(command.get('revision')) is not int or command['revision'] != value['revision']):
            raise Conflict('Roll tables changed in another window. Your draft is kept; reload before saving again.')
        if action == 'from_names':
            if len(value['tables']) >= MAX_TABLES:
                raise ValueError('A world supports up to 100 roll tables')
            names = command.get('names')
            if not isinstance(names, list) or not names:
                raise ValueError('Send at least one name')
            rows = []
            for row in names[:MAX_ROWS]:
                name = text(row.get('name') if isinstance(row, dict) else row, 200, 'Name')
                meaning = text(row.get('meaning') or '', 200, 'Meaning', False) if isinstance(row, dict) else ''
                rows.append({'text': f'{name} — “{meaning}”' if meaning else name, 'weight': 1})
            label = text(command.get('tongue_label') or 'Names', 120, 'Tongue')
            value['tables'].append({
                'id': secrets.token_hex(8), 'kind': NAMES_KIND,
                'title': text(command.get('title') or f'{label} names', 160, 'Table title'),
                'scope': {'id': text(f"tongue:{command.get('tongue') or 'any'}", 120, 'Scope identity'), 'name': label,
                          'biomes': [], 'places': [], 'cells': 0},
                'notes': '', 'entries': entries(rows),
                'source_revision': (read_json(str(Path(world_dir) / 'world.json'), {}) or {}).get('active_revision')})
        elif action == 'generate':
            if len(value['tables']) >= MAX_TABLES:
                raise ValueError('A world supports up to 100 roll tables')
            kind = command.get('kind')
            if kind not in KINDS:
                raise ValueError('Choose encounters, foraging, hazards, weather, rumours, loot or travel events')
            season = command.get('season') or None
            if season is not None and (kind != 'weather' or season not in SEASONS):
                raise ValueError('A season is chosen for a weather table: spring, summer, autumn or winter')
            selected = next((row for row in catalog(world_dir, masks=kind in WORLD_KINDS or kind == 'encounters')
                             if row['id'] == command.get('scope')), None)
            if not selected:
                raise ValueError('That scope has no saved grid cells; reload and choose an available biome or region')
            mask, grid, realms = selected.pop('_mask', None), selected.pop('_grid', None), selected.pop('_realms', None)
            rows = world_prompts(world_dir, kind, selected, mask, *grid, season=season, realms=realms) \
                if kind in WORLD_KINDS else prompts(kind, selected)
            if kind == 'encounters':
                # The author's creatures whose range reaches the scope
                # (world/bestiary.py), weighted by how much of it they hold.
                from .bestiary import encounter_rows
                rows = encounter_rows(world_dir, mask) + rows
            title = selected['name'] + ' — ' + KINDS[kind] + (f' ({season})' if season else '')
            table = {'id': secrets.token_hex(8), 'kind': kind, 'title': title,
                     'scope': selected, 'notes': '', 'entries': entries(rows),
                     'source_revision': (read_json(str(Path(world_dir) / 'world.json'), {}) or {}).get('active_revision')}
            value['tables'].append(table)
        elif action in ('save', 'delete'):
            table = next((row for row in value['tables'] if row['id'] == command.get('id')), None)
            if table is None:
                raise KeyError('That roll table is no longer in this world')
            if action == 'delete':
                value['tables'].remove(table)
            else:
                table['title'] = text(command.get('title'), 160, 'Table title')
                table['notes'] = text(command.get('notes', ''), 4000, 'Table notes', False)
                table['entries'] = entries(command.get('entries'))
        else:
            raise ValueError('Choose generate, from_names, save or delete')
        value['revision'] += 1
        if len((json.dumps(value, ensure_ascii=False, indent=2) + '\n').encode('utf-8')) > MAX_BYTES:
            raise ValueError('Roll tables exceed 8 MiB')
        atomic_write_json(str(Path(world_dir) / FILE), value)
        return describe(world_dir, include_scopes=False)


def foundry(table):
    """A native RollTable with exact contiguous ranges matching author weights."""
    results, start = [], 1
    for row in entries(table['entries']):
        end = start + row['weight'] - 1
        results.append({'type': 'text', 'text': html.escape(row['text'], quote=True),
                        'weight': row['weight'], 'range': [start, end], 'drawn': False})
        start = end + 1
    return {'name': table['title'], 'description': '<p>' + html.escape(NOTICE) + '</p><p>' +
            html.escape(table['scope']['name']) + '</p><p>' + html.escape(table.get('notes', '')).replace('\n', '<br>') + '</p>',
            'formula': '1d' + str(start - 1), 'replacement': True, 'displayRoll': False,
            'ownership': {'default': 0}, 'results': results}


def draw(table, randbelow=secrets.randbelow):
    rows = entries(table['entries'])
    roll = randbelow(sum(row['weight'] for row in rows)) + 1
    edge = 0
    for index, row in enumerate(rows):
        edge += row['weight']
        if roll <= edge:
            return {'roll': roll, 'index': index, 'text': row['text'], 'days': row.get('days', 0)}
    raise AssertionError('Unreachable weighted result')


def table_at(world_dir, kind, lat, lon, ground_first=False):
    """The table of a kind made for where a point stands, or None.

    A child map's table whose region holds the point comes first (the
    smallest such region), then the table of the realm there, then the one
    made for the biome there, then the one whose ground holds most of that
    biome, then any table of the kind. ``ground_first`` puts the biome's
    own table first (what a forager finds is the ground's, not the realm's).
    """
    import numpy as np
    tables = [row for row in read(world_dir)['tables'] if row['kind'] == kind]
    if not tables:
        return None
    lat, lon = float(lat), float(lon)
    with np.load(Path(world_dir) / 'world_data.npz', allow_pickle=False) as data:
        biome = data['biome_id']
        h, w = biome.shape
        row = min(h - 1, max(0, int((90 - lat) / 180 * h)))
        col = int((lon + 180) % 360 / 360 * w) % w
        index = int(biome[row, col])
        realm = int(data['realm'][row, col]) if 'realm' in data.files else -1
    here = BIOMES[index][0] if 0 <= index < len(BIOMES) else None
    own = next((table for table in tables if table['scope']['id'] == f'biome:{here}'), None)
    if ground_first and own:
        return own
    if any(table['scope']['id'].startswith('region:') for table in tables):
        from .regional_projects import load_regional_projects
        holding = []
        for project in load_regional_projects(str(world_dir), decorate=False).get('projects', []):
            south, north, west, east = project['bounds']
            if south <= lat <= north and (lon - west) % 360 <= east - west:
                holding.append(((north - south) * (east - west), 'region:' + project['id']))
        for _area, scope in sorted(holding):
            chosen = next((table for table in tables if table['scope']['id'] == scope), None)
            if chosen:
                return chosen
    for scope in ([f'realm:{realm}'] if realm >= 0 else []) + [f'biome:{here}']:
        chosen = next((table for table in tables if table['scope']['id'] == scope), None)
        if chosen:
            return chosen

    def share(table):
        return next((item['share'] for item in table['scope']['biomes'] if item['id'] == here), 0)
    return max(tables, key=share)


def forage(world_dir, lat, lon, randbelow=secrets.randbelow):
    """Draw from the foraging table for the ground at a point.

    The table made for the biome there comes first, then the one whose
    ground holds most of that biome, then any foraging table. Answers the
    draw with the table's title and the days of supplies it restocks.
    """
    chosen = table_at(world_dir, 'foraging', lat, lon, ground_first=True)
    made = False
    if chosen is None:
        # The first forage of a world makes the suggested foraging table for
        # the ground underfoot, as Roll tables' Create suggested table would,
        # rather than sending the game master there mid-session.
        chosen = _suggested_table(world_dir, 'foraging', lat, lon)
        made = chosen is not None
    if chosen is None:
        raise ValueError('Create a foraging roll table first: Roll tables, kind Foraging.')
    result = draw(chosen, randbelow)
    return {**result, 'table': chosen['title'], 'table_id': chosen['id'], 'made': made}


def _suggested_table(world_dir, kind, lat, lon):
    """Make and keep the suggested table of a kind for the biome at a point;
    None when the point has no biome."""
    import numpy as np
    with np.load(Path(world_dir) / 'world_data.npz', allow_pickle=False) as data:
        biome = data['biome_id']
        h, w = biome.shape
        row = min(h - 1, max(0, int((90 - float(lat)) / 180 * h)))
        col = int((float(lon) + 180) % 360 / 360 * w) % w
        index = int(biome[row, col])
    if not 0 <= index < len(BIOMES):
        return None
    before = {table['id'] for table in read(world_dir)['tables']}
    value = update(world_dir, {'action': 'generate', 'kind': kind, 'scope': f'biome:{BIOMES[index][0]}',
                               'revision': read(world_dir)['revision']})
    return next((table for table in value['tables'] if table['id'] not in before), None)
