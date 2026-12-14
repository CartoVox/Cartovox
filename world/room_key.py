"""The room key: a dungeon scene's numbered rooms and the game master's notes.

A dungeon is played from its key, as watabou's One Page Dungeon prints it:
each numbered room with what it is for, what stands in it, and what the
game master knows that the players do not. The rooms are the room tool's
own (``roomfloor-<room>_<n>`` floors, web/render-scenes.js), read from the
saved map; a passage (hall or a narrow strip) is not numbered. Rooms
are numbered from the top left, row by row, so a key reads the way the map
does.

What a room holds is read from the map: its size, the furniture standing in
it, water on its floor. What it is for follows from the furniture (an altar
is a shrine, a sarcophagus a crypt). The game master's line is a draw from
the linked world's encounter, loot and hazard roll tables, when it has them
(world/roll_tables.py), or from a short list of dungeon prompts when it does
not. The draws are seeded by the key's own seed and each room's id, so the
same key draws the same lines until the author asks for new ones.

Each entry's title, text and game-master line can be rewritten; the
author's words are kept in ``room_key.json`` in the scene folder, with a
revision so two windows do not overwrite each other. A players' copy leaves
the game master's lines out.
"""
from __future__ import annotations

import hashlib
import random
import re
import threading
from typing import Any, Dict, List, Mapping

from .manifest import atomic_write_json, read_json

FILENAME = 'room_key.json'
MAX_BYTES = 512 * 1024
MAX_ROOMS = 60
LOCK = threading.RLock()
ROOM_FLOOR = 'roomfloor-'
ROOM_ID = re.compile(r'[A-Za-z0-9-]{1,40}')
#: A caption the key put on the map, by its source: removed with the numbers.
CAPTION_SOURCE = 'room-key:'

#: What a room is for, from the first of these that stands in it (all of a
#: pair: a fire with braziers by it is a forge, a fire alone a kitchen).
USES = (('sarcophagus', 'Crypt'), ('altar', 'Shrine'), ('throne', 'Throne room'),
        ('bookshelf', 'Library'), ('bed', 'Sleeping quarters'), ('table_round', 'Hall'),
        (('fireplace', 'brazier'), 'Forge'), ('fireplace', 'Kitchen'), ('wagon', 'Mine gallery'), ('crate', 'Storeroom'), ('barrel', 'Storeroom'),
        ('chest', 'Storeroom'), ('pillar', 'Pillared hall'), ('web', 'Abandoned chamber'),
        ('rubble', 'Collapsed chamber'))
#: The share of rooms given each draw, and the uses that always get one.
DRAWS = {'encounters': (.4, {'Hall', 'Throne room', 'Crypt'}),
         'loot': (.3, {'Storeroom', 'Crypt', 'Throne room'}),
         'hazards': (.25, {'Collapsed chamber', 'Abandoned chamber'})}
LABELS = {'encounters': 'Encounter', 'loot': 'Loot', 'hazards': 'Hazard'}
#: Dungeon prompts for a scene with no roll tables to draw from.
PROMPTS = {
    'encounters': ['Something has nested here; fresh tracks lead to the far door.',
                   'Two guards argue over a game of dice and have not heard the party.',
                   'A lone scavenger is picking through the room and bolts at the first sound.',
                   'The dead here do not rest; they rise when the door opens.',
                   'A wounded creature has crawled in to hide and fights when cornered.'],
    'loot': ['A loose stone hides a purse of old coins.',
             'A locked box under the debris holds a map of the lower level.',
             'Among the clutter lies one well-kept weapon.',
             'A small shrine offering of silver rings has gone untouched.',
             'A sealed jar of lamp oil and three good torches.'],
    'hazards': ['A rotten floor gives way near the middle of the room.',
                'A tripwire across the doorway rings a bell somewhere below.',
                'Bad air pools near the floor; a torch gutters here.',
                'The ceiling is unsound; loud noise brings stones down.',
                'A pressure plate looses darts from the walls.'],
}


def _sheet(appearance):
    from .map_scene import ratio
    scene = appearance['scene']
    across, down = ratio(scene['canvas'])
    return 1000.0, 1000.0 * down / across, 1000.0 / float(scene['columns'])


def _floor(item, height):
    """Keep actual vertices alongside the box used to order the key."""
    if item.get('kind') == 'polygon' and item.get('points'):
        from .map_objects import transform_points
        points = transform_points(item, item['points'], 1000, height)
        return (*points.min(axis=0), *points.max(axis=0)), points.tolist()
    cx, cy = float(item['x']) * 10, float(item['y']) * height / 100
    half_h = float(item['size']) * 5
    half_w = half_h * float(item.get('aspect') or 1)
    return (cx - half_w, cy - half_h, cx + half_w, cy + half_h), None


def _inside(parts, x, y):
    from .city_fabric import point_in_polygon
    return any(left <= x <= right and top <= y <= bottom and
               (not polygon or point_in_polygon(x, y, polygon))
               for (left, top, right, bottom), polygon in parts)


def _label_point(parts):
    """Use the largest actual floor. A concave room may exclude its centroid."""
    from .city_fabric import point_in_polygon, polygon_area, polygon_centroid

    def area(part):
        (x, y, u, v), polygon = part
        return polygon_area(polygon) if polygon else (u-x)*(v-y)

    (left, top, right, bottom), polygon = max(parts, key=area)
    if not polygon:
        return (left+right)/2, (top+bottom)/2
    centre = polygon_centroid(polygon)
    if point_in_polygon(*centre, polygon):
        return centre
    # Label the widest interior span between consecutive vertex heights.
    heights = sorted({p[1] for p in polygon})
    best = (0, centre)
    for lo, hi in zip(heights, heights[1:]):
        y = (lo+hi)/2
        cuts = sorted(x + (u-x)*(y-b)/(v-b) for (x, b), (u, v) in zip(polygon, polygon[1:]+polygon[:1])
                      if (b > y) != (v > y))
        for a, b in zip(cuts[::2], cuts[1::2]):
            best = max(best, (b-a, ((a+b)/2, y)))
    return best[1]


#: Plurals that do not take an s.
PLURALS = {'sarcophagus': 'sarcophagi', 'bookshelf': 'bookshelves', 'bench': 'benches', 'brazier': 'braziers',
           'rubble': 'heaps of rubble', 'stairs': 'stairs', 'chest': 'chests', 'cobweb': 'cobwebs'}


def _counted(names: List[str]) -> str:
    """'2 beds, a chest and a rug'."""
    counts: Dict[str, int] = {}
    for name in names:
        counts[name] = counts.get(name, 0) + 1
    parts = []
    for name, count in counts.items():
        word = name.lower()
        if count == 1:
            parts.append(('an ' if word[0] in 'aeiou' else 'a ') + word)
        else:
            parts.append(f"{count} {PLURALS.get(word, word + 's')}")
    if len(parts) > 1:
        return ', '.join(parts[:-1]) + ' and ' + parts[-1]
    return parts[0] if parts else ''


def rooms(appearance: Mapping[str, Any]) -> List[Dict[str, Any]]:
    """The scene's numbered rooms on the floor it shows, top left first.

    Each is ``{"id", "number", "use", "contents", "water", "size", "box",
    "centre"}``: ``box`` and ``centre`` are in percent of the sheet,
    ``size`` is the room's span in the scene's units across and down.
    """
    from .map_objects import SYMBOLS, effective
    width, height, cell = _sheet(appearance)
    scene = appearance['scene']
    items = [effective(raw, appearance) for raw in appearance.get('objects') or []]
    floors: Dict[str, List[tuple]] = {}
    for item in items:
        identifier = str(item.get('id') or '')
        if identifier.startswith(ROOM_FLOOR) and item['visible']:
            room = identifier[len(ROOM_FLOOR):].split('_')[0] or 'a'
            if room != 'hall':
                floors.setdefault(room, []).append(_floor(item, height))
    found = []
    for room, parts in floors.items():
        rects = [box for box, polygon in parts]
        # Older plans also use arbitrary ids for single-file passages.
        if max(min(right - left, bottom - top) for left, top, right, bottom in rects) < cell * 1.5:
            continue
        left = min(r[0] for r in rects)
        top = min(r[1] for r in rects)
        right = max(r[2] for r in rects)
        bottom = max(r[3] for r in rects)
        cx, cy = _label_point(parts)
        contents, kinds, water = [], [], False
        for item in items:
            if not item['visible'] or str(item.get('id') or '').startswith(('roomfloor-', 'roomwall-')):
                continue
            x, y = float(item['x']) * 10, float(item['y']) * height / 100
            if not _inside(parts, x, y):
                continue
            if item['kind'] == 'polygon' and (item.get('texture') or '').startswith('scene-texture-') \
                    and 'water' in item['texture']:
                water = True
            elif item['kind'] in SYMBOLS and SYMBOLS[item['kind']].get('group') and item['kind'] != 'door':
                kinds.append(item['kind'])
                contents.append(SYMBOLS[item['kind']]['label'])
        use = next((name for kind, name in USES
                    if (set(kind) <= set(kinds) if isinstance(kind, tuple) else kind in kinds)), 'Empty chamber')
        span = [round((right - left) / cell * float(scene['cell_size'])),
                round((bottom - top) / cell * float(scene['cell_size']))]
        found.append({'id': room[:40], 'use': use, 'contents': contents, 'water': water, 'size': span,
                      'box': [round(left / 10, 3), round(top / height * 100, 3),
                              round(right / 10, 3), round(bottom / height * 100, 3)],
                      'centre': [round(cx / 10, 3), round(cy / height * 100, 3)],
                      '_order': (round(top / cell), round(left / cell))})
    found.sort(key=lambda row: row.pop('_order'))
    for number, row in enumerate(found[:MAX_ROOMS], 1):
        row['number'] = number
    return found[:MAX_ROOMS]


def _text(value, limit, what):
    if not isinstance(value, str) or len(value) > limit or any(ord(c) < 32 and c not in '\n\t' for c in value):
        raise ValueError(f'{what} must be text of at most {limit} characters')
    return value.strip()


def _clean(value):
    if not isinstance(value, dict) or value.get('schema') != 1 or type(value.get('revision')) is not int \
            or value['revision'] < 0 or type(value.get('seed')) is not int or not isinstance(value.get('entries'), dict) \
            or len(value['entries']) > MAX_ROOMS * 2:
        raise ValueError('The room key needs schema 1, a revision, a seed and its entries')
    entries = {}
    for room, entry in value['entries'].items():
        if not isinstance(room, str) or not ROOM_ID.fullmatch(room) or not isinstance(entry, dict) \
                or set(entry) - {'title', 'text', 'gm'}:
            raise ValueError('Each room key entry needs a room and its title, text or game-master line')
        entries[room] = {key: _text(entry[key], 120 if key == 'title' else 2000, 'A room key ' + key)
                         for key in entry}
    return {'schema': 1, 'revision': value['revision'], 'seed': value['seed'], 'entries': entries}


def read_folder(folder):
    """The room key's saved words, checked (scene backups carry it)."""
    from pathlib import Path
    path = Path(folder) / FILENAME
    if path.is_symlink():
        raise ValueError('The room key must not be a symbolic link')
    if path.exists() and path.stat().st_size > MAX_BYTES:
        raise ValueError('The room key exceeds 512 KiB')
    default = {'schema': 1, 'revision': 0, 'seed': 1, 'entries': {}}
    return _clean(read_json(str(path), default) if path.exists() else default)


def _appearance(folder):
    from .cartography import DEFAULTS
    from .map_documents import read_document
    from .map_scene import clean as clean_scene
    saved = read_document(folder, 'composition')
    appearance = {**DEFAULTS, **(saved['settings'].get('appearance') or {})}
    appearance['scene'] = clean_scene(appearance['scene'])
    return saved, appearance


def _tables(folder):
    """The linked world's encounter, loot and hazard tables, by kind."""
    from . import scene_links, scene_projects
    link = scene_projects.metadata(folder).get('link')
    if not link:
        return {}
    try:
        world, manifest = scene_links.world(link['world_id'])
        if manifest.get('created_at') != link['world_created_at']:
            return {}
        from .roll_tables import read
        tables = read(str(world))['tables']
    except (OSError, ValueError, KeyError):
        return {}
    chosen = {}
    for kind in DRAWS:
        rows = [row for row in tables if row['kind'] == kind]
        # The table made for the linked place's own region or realm first.
        place = str(link.get('region_name') or link.get('feature_name') or '')
        rows.sort(key=lambda row: (place and place not in row['scope']['name'], row['title']))
        if rows:
            chosen[kind] = rows[0]
    return chosen


def _draw(seed, room, kind, use, tables):
    """This room's draw of a kind, or None: the same for the same seed."""
    rand = random.Random(int(hashlib.sha256(f'{seed}:{room}:{kind}'.encode()).hexdigest()[:12], 16))
    share, always = DRAWS[kind]
    if use not in always and rand.random() >= share:
        return None
    table = tables.get(kind)
    if table:
        rows = table['entries']
        roll = rand.randrange(sum(row['weight'] for row in rows))
        for row in rows:
            roll -= row['weight']
            if roll < 0:
                return f"{LABELS[kind]} ({table['title']}): {row['text']}"
    return f"{LABELS[kind]}: {rand.choice(PROMPTS[kind])}"


def _drafted(room, scene, seed, tables):
    """A room's entry as the map and the tables have it."""
    unit = {'ft': 'ft', 'm': 'm'}.get(scene.get('unit'), str(scene.get('unit') or 'ft'))
    text = f"{room['use']}, about {room['size'][0]} by {room['size'][1]} {unit}."
    if room['contents']:
        text += ' Here: ' + _counted(room['contents']) + '.'
    if room['water']:
        text += ' Water stands on the floor.'
    lines = [line for line in (_draw(seed, room['id'], kind, room['use'], tables) for kind in DRAWS) if line]
    return {'title': room['use'], 'text': text, 'gm': ' '.join(lines)}


def read(identifier: str) -> Dict[str, Any]:
    """The scene's room key: every numbered room, as drafted and as edited."""
    from . import scene_projects
    folder = scene_projects.resolve(identifier)
    with LOCK:
        stored = read_folder(folder)
    _saved, appearance = _appearance(folder)
    tables = _tables(folder)
    listed = []
    for room in rooms(appearance):
        draft = _drafted(room, appearance['scene'], stored['seed'], tables)
        edits = stored['entries'].get(room['id'], {})
        listed.append({**room, **draft, **edits, 'draft': draft, 'edited': sorted(edits)})
    captions = [row for row in appearance.get('page_labels') or []
                if str(row.get('source') or '').startswith(CAPTION_SOURCE)]
    # Whether the scene has a world at all, so the key can say which is
    # missing: the link, or the world's roll tables.
    linked = bool(scene_projects.metadata(folder).get('link'))
    return {'revision': stored['revision'], 'seed': stored['seed'], 'rooms': listed, 'linked': linked,
            'numbers_shown': bool(captions), 'tables': sorted(row['title'] for row in tables.values())}


def _numbers(folder, show, listed):
    """Put the room numbers on the saved map as captions, or take them off."""
    from .map_documents import save_document
    saved, _appearance_now = _appearance(folder)
    settings = saved['settings']
    appearance = settings.setdefault('appearance', {})
    labels = [row for row in appearance.get('page_labels') or []
              if not str(row.get('source') or '').startswith(CAPTION_SOURCE)]
    if show:
        room_ids = {room['id'] for room in listed}
        if len(labels) + len(room_ids) > 50:
            raise ValueError('A map holds up to 50 captions; remove some to number every room')
        for room in listed:
            labels.append({'text': str(room['number']), 'role': 'caption', 'source': CAPTION_SOURCE + room['id'],
                           'x': room['centre'][0], 'y': room['centre'][1], 'size': 1.4, 'font': 'display'})
        layers = settings.get('layers')
        if isinstance(layers, list) and 'captions' not in layers:
            layers.append('captions')
    appearance['page_labels'] = labels
    save_document(folder, {'id': saved['id'], 'revision': saved['revision'], 'name': saved['name'],
                           'settings': settings})


def save(identifier: str, command: Mapping[str, Any]) -> Dict[str, Any]:
    """Edit the key: ``save`` an entry's words, ``reroll`` the draws, or
    show or hide the ``numbers`` on the map. ``revert`` takes an entry back
    to its draft."""
    from . import scene_projects
    folder = scene_projects.resolve(identifier)
    with LOCK:
        stored = read_folder(folder)
        if type(command.get('revision')) is not int or command['revision'] != stored['revision']:
            from .map_documents import DocumentConflict
            raise DocumentConflict('The room key changed in another window. Reload it before saving again.')
        action = command.get('action')
        if action == 'numbers':
            _saved, appearance = _appearance(folder)
            _numbers(folder, bool(command.get('show')), rooms(appearance))
            return read(identifier)
        if action == 'save':
            room = command.get('room')
            if not isinstance(room, str) or not ROOM_ID.fullmatch(room):
                raise ValueError('Choose a room of the key')
            entry = command.get('entry')
            if not isinstance(entry, dict) or not entry or set(entry) - {'title', 'text', 'gm'}:
                raise ValueError('Give the room a title, text or game-master line')
            stored['entries'][room] = {**stored['entries'].get(room, {}), **entry}
        elif action == 'revert':
            stored['entries'].pop(str(command.get('room')), None)
        elif action == 'reroll':
            seed = command.get('seed')
            stored['seed'] = seed if type(seed) is int and 0 <= seed < 2 ** 31 else (stored['seed'] * 48271 + 11) % (2 ** 31 - 1)
        else:
            raise ValueError('Choose save, revert, reroll or numbers')
        stored['revision'] += 1
        stored = _clean(stored)
        atomic_write_json(str(folder / FILENAME), stored)
    return read(identifier)


def markdown(identifier: str, players: bool = False) -> str:
    """The key as Markdown, in room order. The players' copy has each room's
    number, title and description, and no game-master line."""
    from . import scene_projects
    name = scene_projects.metadata(scene_projects.resolve(identifier)).get('name') or 'Dungeon'
    key = read(identifier)
    lines = [f"# {name}: room key" + (" (players)" if players else ''), '']
    for room in key['rooms']:
        lines += [f"## {room['number']}. {room['title']}", '', room['text']]
        if room['gm'] and not players:
            lines += ['', f"*GM:* {room['gm']}"]
        lines.append('')
    if not key['rooms']:
        lines.append('This scene has no rooms yet. Lay rooms with the room tool, or generate a dungeon.')
    return '\n'.join(lines).rstrip() + '\n'


def pdf(identifier: str, players: bool = False) -> bytes:
    from .print_text import markdown_pdf
    text = markdown(identifier, players)
    return markdown_pdf(text, title=text.splitlines()[0].lstrip('# '))


#: How wide the scene sheet's battle map is drawn: about 200 dots an inch
#: across a landscape A4 page's margins.
SHEET_WIDTH = 2000


def sheet_settings(settings: Mapping[str, Any], key: Mapping[str, Any], players: bool = False) -> Dict[str, Any]:
    """The saved map's settings as the scene sheet draws them: its grid on
    (a square one when the scene has none, since the sheet is played on),
    each numbered room's number on the map so the picture and the key agree,
    and in the players' copy no secret doors."""
    from copy import deepcopy
    from .cartography import DEFAULTS
    from .map_scene import clean as clean_scene
    drawn = deepcopy(dict(settings))
    appearance = drawn['appearance'] = {**DEFAULTS, **(drawn.get('appearance') or {})}
    appearance['scene'] = clean_scene(appearance['scene'])
    if appearance['scene']['grid'] == 'none':
        appearance['scene']['grid'] = 'square'
    labels = [row for row in appearance.get('page_labels') or []
              if not str(row.get('source') or '').startswith(CAPTION_SOURCE)]
    # A little larger than on screen, to read on a printed page.
    labels += [{'text': str(room['number']), 'role': 'caption', 'source': CAPTION_SOURCE + room['id'],
                'x': room['centre'][0], 'y': room['centre'][1], 'size': 2.0, 'font': 'display'}
               for room in key['rooms']]
    appearance['page_labels'] = labels
    if players:
        appearance['objects'] = [{**item, 'visible': False} if item.get('kind') == 'door'
                                 and item.get('door_state') == 'secret' else item
                                 for item in appearance.get('objects') or []]
    layers = drawn.get('layers')
    if isinstance(layers, list):
        drawn['layers'] = layers + [name for name in ('scene_grid', 'captions') if name not in layers]
    # A saved map's order is the whole catalogue's, captions below the scene
    # paper; the numbers go above the paper, the stamps and the grid.
    order = drawn.get('layer_order')
    if isinstance(order, list) and 'captions' in order:
        order = [name for name in order if name != 'captions']
        last = max((order.index(name) for name in ('scene', 'objects', 'scene_relief', 'lighting', 'scene_grid')
                    if name in order), default=len(order) - 1)
        drawn['layer_order'] = order[:last + 1] + ['captions'] + order[last + 1:]
    return drawn


def sheet(identifier: str, players: bool = False, paper: str = 'a4') -> bytes:
    """The scene sheet: the battle map with its grid and room numbers on a
    page of its own, turned to suit it, then the room key (the players'
    copy without the game master's lines or the secret doors)."""
    import os
    import tempfile
    from . import render_studio, scene_projects
    from .map_documents import read_document
    folder = scene_projects.resolve(identifier)
    name = scene_projects.metadata(folder).get('name') or 'Dungeon'
    key = read(identifier)
    settings = sheet_settings(read_document(folder, 'composition')['settings'], key, players)
    options = {field: settings.get(field) for field in ('base', 'layers', 'textures', 'appearance', 'layer_order', 'language')}
    options['base'] = options['base'] or 'full'
    options['textures'] = options['textures'] or {}
    options['detail'] = float(settings.get('detail') or 0.0)
    with tempfile.TemporaryDirectory(prefix='cartovox-scene-sheet-') as scratch:
        target = os.path.join(scratch, 'sheet.png')
        render_studio.preview(str(folder), target, width=SHEET_WIDTH, **options)
        with open(target, 'rb') as handle:
            picture = handle.read()
    from .map_scene import scale_label
    text = markdown(identifier, players)
    title = text.splitlines()[0].lstrip('# ')
    from .print_text import markdown_pdf
    return markdown_pdf(text, title=title, paper=paper,
                        pictures=[(picture, f"{name} ({scale_label(settings['appearance']['scene'])})")])


def foundry_pins(identifier: str) -> List[Dict[str, Any]]:
    """One map note per room for the Foundry scene, its journal the room's
    entry (Foundry journals are the game master's alone, so the line stays)."""
    try:
        key = read(identifier)
    except (OSError, ValueError, KeyError):
        return []
    return [{'id': 'room-' + room['id'], 'label': f"{room['number']}. {room['title']}"[:80],
             'x': room['centre'][0], 'y': room['centre'][1], 'text': '',
             'body': room['text'] + (f"\n\nGM: {room['gm']}" if room['gm'] else '')}
            for room in key['rooms']]
