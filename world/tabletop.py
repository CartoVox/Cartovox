"""Local, system-neutral tabletop engine over saved scene maps.

The map remains author data. Tokens, door overrides, fog, turns and rolls live
in a separate revisioned file, per document and floor. The public projection
deliberately omits GM names, notes, hit points and unrevealed tokens.
"""
from copy import deepcopy
from functools import lru_cache
import json
import hashlib
import math
import re
import secrets
import threading
import time
from uuid import uuid4

from . import map_documents as documents, scene_fog, scene_projects as scenes
from .manifest import atomic_write_json

FILENAME = 'tabletop.json'
MAX_BYTES = 4 * 1024 * 1024
MAX_MAPS = 100
MAX_TOKENS = 120
MAX_VISION = 12
#: Spell and blast areas placed on one map (circle, cone, line, square).
MAX_TEMPLATES = 30
TEMPLATE_SHAPES = ('circle', 'cone', 'line', 'square')
TEMPLATE_COLOUR = '#f08a5d'
#: A token's aura ring (a paladin's aura, a torch's glow) unless coloured otherwise.
AURA_COLOUR = '#f6ce74'
#: Conditions on one token; each may count down a number of rounds.
MAX_CONDITIONS = 12
#: Pen strokes drawn on one map, and the points one stroke keeps.
MAX_DRAWINGS = 100
MAX_STROKE_POINTS = 400
#: Notes pinned on one map; a shown note can be read on the player window.
MAX_PINS = 40
#: What happened at the table, kept for the session recap (oldest go first).
MAX_EVENTS = 300
EVENT_KINDS = ('harm', 'heal', 'hp', 'temp', 'defeated', 'standing', 'conditions', 'initiative', 'round',
               'turn', 'end', 'shown', 'removed', 'encounter', 'door', 'reveal', 'area', 'pin',
               # What a player did from their own device (world/tabletop_invite.py):
               # the player is the name, the token or the note the value.
               'moved', 'noted')
#: How long the game master's pointer stays on the player window.
POINTER_SECONDS = 6
ID = re.compile(r'[A-Za-z0-9_-]{1,80}')
MAP_KEY = re.compile(r'[A-Za-z0-9_-]{1,80}@-?\d{1,2}')
#: NdS, optionally keeping the highest or lowest K (2d20kh1 is advantage),
#: plus or minus a modifier.
ROLL = re.compile(r'(\d{1,2})?d(\d{1,4})(k[hl]\d{1,2})?([+-]\d{1,4})?', re.I)
ROLL_FIELDS = {'id', 'at', 'expression', 'values', 'modifier', 'total', 'public'}
#: Wakes the online players' streams (world/tabletop_invite.py) after a save.
CHANGED = threading.Condition()
changes = 0


def notify():
    global changes
    with CHANGED:
        changes += 1
        CHANGED.notify_all()


def _text(value, limit, *, empty=True):
    if not isinstance(value, str) or len(value) > limit or (not empty and not value.strip()) \
            or any(ord(c) < 32 and c not in '\n\t' for c in value):
        raise ValueError('Invalid tabletop text')
    return value


def _number(value, lo, hi):
    if type(value) not in (int, float) or not math.isfinite(value) or not lo <= value <= hi:
        raise ValueError(f'Tabletop number must be between {lo:g} and {hi:g}')
    return value


def _world_identity(value):
    if value is None: return None
    if not isinstance(value, dict) or set(value) != {'id', 'created_at'} or not isinstance(value['id'], str) \
            or not re.fullmatch(r'[A-Za-z0-9_-]{1,120}', value['id']):
        raise ValueError('Invalid tabletop source world')
    _number(value['created_at'], 0, 1e12)
    return value


def token(value):
    defaults = dict(id=uuid4().hex, name='Token', label='Token', kind='npc', color='#ae7857',
                    x=50, y=50, size=1, visible=False, vision=0, hp=None, max_hp=None,
                    initiative=None, initiative_bonus=0, defeated=False, conditions=[], notes='', source='',
                    source_world=None, temp_hp=None, group='', show_health=False,
                    aura=0, aura_color=AURA_COLOUR, elevation=None, facing=None, token_image='')
    if not isinstance(value, dict) or set(value) - set(defaults):
        raise ValueError('Invalid tabletop token')
    result = {**defaults, **value}
    _world_identity(result['source_world'])
    if not isinstance(result['id'], str) or not ID.fullmatch(result['id']):
        raise ValueError('Invalid token identity')
    for key, limit in [('name', 80), ('label', 80), ('notes', 2000), ('source', 240), ('group', 40), ('token_image', 320)]:
        _text(result[key], limit, empty=key not in ('name', 'label'))
    img_url = result['token_image'].strip()
    if img_url and (not img_url.startswith('/api/worlds/') or '/export/token-png' not in img_url or '..' in img_url):
        raise ValueError('Invalid tabletop token image')
    result['token_image'] = img_url
    result['conditions'] = conditions(result['conditions'])
    if result['kind'] not in ('party', 'npc', 'marker') or type(result['visible']) is not bool \
            or type(result['defeated']) is not bool or type(result['show_health']) is not bool \
            or not all(isinstance(result[key], str) and re.fullmatch(r'#[0-9a-fA-F]{6}', result[key])
                       for key in ('color', 'aura_color')):
        raise ValueError('Invalid token kind, visibility or colour')
    for key, low, high in [('x', 0, 100), ('y', 0, 100), ('size', .25, 10), ('vision', 0, 1000),
                           ('initiative_bonus', -50, 50), ('aura', 0, 1000)]:
        _number(result[key], low, high)
    for key, low, high in [('hp', -100000, 100000), ('max_hp', 0, 100000), ('initiative', -1000, 1000),
                           ('temp_hp', 0, 100000), ('elevation', -100000, 100000), ('facing', 0, 359.99)]:
        if result[key] is not None:
            _number(result[key], low, high)
    return result


def conditions(value):
    """A token's conditions as chips: a name, and the rounds left or None.

    A counted condition loses a round at the start of its token's turn and
    ends when none are left (``_tick``); an uncounted one stays until the
    game master removes it. Typed text such as "Prone, Poisoned 3" reads as
    one chip per comma, a trailing number counting its rounds.
    """
    if isinstance(value, str):
        _text(value, 600)
        value = [dict(name=match[1], rounds=int(match[2]) if match[2] else None)
                 for part in value.split(',') if part.strip()
                 for match in [re.fullmatch(r'\s*(.*?)\s*(?:\b(\d{1,4}))?\s*', part)]]
        value = [row if row['name'] else dict(name=str(row['rounds']), rounds=None) for row in value]
    if not isinstance(value, list) or len(value) > MAX_CONDITIONS:
        raise ValueError(f'A token carries up to {MAX_CONDITIONS} conditions')
    result = []
    for row in value:
        if not isinstance(row, dict) or set(row) != {'name', 'rounds'}:
            raise ValueError('Invalid token condition')
        _text(row['name'], 40, empty=False)
        if row['rounds'] is not None and (type(row['rounds']) is not int or not 1 <= row['rounds'] <= 1000):
            raise ValueError('A condition lasts 1 to 1,000 rounds, or until removed')
        result.append(dict(name=row['name'].strip(), rounds=row['rounds']))
    return result


def template(value):
    """An area on the map: its shape, its origin and the point it was drawn to.

    A circle is centred on the origin with the far point on its edge; a cone
    and a line run from the origin towards the far point (a cone as wide at
    its end as it is long, a line one cell wide); a square has the origin at
    one corner and its side as the larger of the two offsets. A label marks
    what the area is ("Difficult terrain", "Fire"), written on it.
    """
    if isinstance(value, dict): value = {'color': TEMPLATE_COLOUR, 'label': '', **value}
    if not isinstance(value, dict) or set(value) != {'id', 'shape', 'x', 'y', 'to_x', 'to_y', 'color', 'label'} \
            or not isinstance(value['id'], str) or not ID.fullmatch(value['id']) \
            or value['shape'] not in TEMPLATE_SHAPES \
            or not isinstance(value['color'], str) or not re.fullmatch(r'#[0-9a-fA-F]{6}', value['color']):
        raise ValueError('Invalid tabletop area')
    for key in ('x', 'y', 'to_x', 'to_y'):
        _number(value[key], 0, 100)
    _text(value['label'], 40)
    return dict(value, label=value['label'].strip())


def drawing(value):
    """A pen stroke on the table: its points (percent of the sheet), colour and width."""
    if not isinstance(value, dict) or set(value) != {'id', 'points', 'color', 'width'} \
            or not isinstance(value['id'], str) or not ID.fullmatch(value['id']) \
            or not isinstance(value['color'], str) or not re.fullmatch(r'#[0-9a-fA-F]{6}', value['color']) \
            or type(value['width']) is not int or not 1 <= value['width'] <= 12 \
            or not isinstance(value['points'], list) or not 1 <= len(value['points']) <= MAX_STROKE_POINTS:
        raise ValueError('Invalid tabletop drawing')
    points = []
    for point in value['points']:
        if not isinstance(point, list) or len(point) != 2:
            raise ValueError('Invalid tabletop drawing')
        points.append([round(_number(point[0], 0, 100), 3), round(_number(point[1], 0, 100), 3)])
    return dict(value, points=points)


def pin(value):
    """A note pinned on the table. ``shown`` lets the players read it; ``by``
    names the online player who pinned it (world/tabletop_invite.py)."""
    defaults = dict(id=uuid4().hex, x=50, y=50, title='Note', text='', shown=False, by='')
    if not isinstance(value, dict) or set(value) - set(defaults):
        raise ValueError('Invalid tabletop note')
    result = {**defaults, **value}
    if not isinstance(result['id'], str) or not ID.fullmatch(result['id']) or type(result['shown']) is not bool:
        raise ValueError('Invalid tabletop note')
    _text(result['title'], 80, empty=False); _text(result['text'], 2000); _text(result['by'], 40)
    for key in ('x', 'y'):
        _number(result[key], 0, 100)
    result['title'] = result['title'].strip()
    return result


def _event_row(value):
    if not isinstance(value, dict) or set(value) != {'at', 'round', 'kind', 'name', 'value'} \
            or value['kind'] not in EVENT_KINDS or type(value['round']) is not int or not 0 <= value['round'] <= 100000:
        raise ValueError('Invalid tabletop event')
    _number(value['at'], 0, 1e12); _text(value['name'], 80)
    if value['value'] is not None and not isinstance(value['value'], str):
        _number(value['value'], -100000, 100000)
    elif isinstance(value['value'], str):
        _text(value['value'], 600)
    return value


def _event(state, kind, name='', value=None):
    """Note what happened for the session recap."""
    row = dict(at=time.time(), round=state['round'], kind=kind, name=name[:80], value=value)
    state['events'] = (state['events'] + [_event_row(row)])[-MAX_EVENTS:]


def empty_map():
    return dict(tokens=[], doors={}, fog=[], fog_undo=[], visibility='manual', snap=True,
                round=0, active=None, log=[], notes='', campaign='', campaign_world=None, templates=[],
                drawings=[], pins=[], events=[])


def clean_map(value):
    if isinstance(value, dict):
        value.setdefault('campaign_world', None)
        for key in ('templates', 'drawings', 'pins', 'events'):
            value.setdefault(key, [])
    if not isinstance(value, dict) or set(value) != set(empty_map()):
        raise ValueError('Invalid tabletop map state')
    for key, limit, check, what in [('drawings', MAX_DRAWINGS, drawing, 'drawings'), ('pins', MAX_PINS, pin, 'notes'),
                                    ('events', MAX_EVENTS, _event_row, 'events')]:
        if not isinstance(value[key], list) or len(value[key]) > limit:
            raise ValueError(f'A tabletop map holds up to {limit} {what}')
        value[key] = [check(row) for row in value[key]]
    if not isinstance(value['templates'], list) or len(value['templates']) > MAX_TEMPLATES:
        raise ValueError(f'A tabletop map holds up to {MAX_TEMPLATES} areas')
    value['templates'] = [template(row) for row in value['templates']]
    tokens = value['tokens']
    if not isinstance(tokens, list) or len(tokens) > MAX_TOKENS:
        raise ValueError('A tabletop map supports up to 120 tokens')
    value['tokens'] = [token(row) for row in tokens]
    if len({row['id'] for row in value['tokens']}) != len(tokens):
        raise ValueError('Token identities must be unique')
    if sum(row['visible'] and row['vision'] > 0 for row in value['tokens']) > MAX_VISION:
        raise ValueError('Up to 12 shared tokens can provide vision on one map')
    if not isinstance(value['doors'], dict) or len(value['doors']) > 1000 or any(
            not isinstance(k, str) or not ID.fullmatch(k) or v not in ('closed', 'open', 'locked', 'secret')
            for k, v in value['doors'].items()):
        raise ValueError('Invalid tabletop door overrides')
    if not isinstance(value['fog'], list) or len(value['fog']) > scene_fog.MAX_STEPS \
            or not isinstance(value['fog_undo'], list) or len(value['fog_undo']) > 20:
        raise ValueError('Invalid tabletop fog history')
    for steps in [value['fog'], *value['fog_undo']]:
        if not isinstance(steps, list) or len(steps) > scene_fog.MAX_STEPS:
            raise ValueError('Invalid tabletop fog steps')
        for step in steps:
            scene_fog.clean_step(step)
    if value['visibility'] not in ('manual', 'party') or type(value['snap']) is not bool \
            or type(value['round']) is not int or not 0 <= value['round'] <= 100000 \
            or (value['active'] is not None and value['active'] not in {row['id'] for row in tokens}):
        raise ValueError('Invalid tabletop visibility or turn state')
    _text(value['notes'], 12000); _text(value['campaign'], 80)
    _world_identity(value['campaign_world'])
    if not isinstance(value['log'], list) or len(value['log']) > 100:
        raise ValueError('Invalid tabletop dice log')
    for row in value['log']:
        # `by` names the online player who rolled (world/tabletop_invite.py).
        if not isinstance(row, dict) or set(row) not in (ROLL_FIELDS, ROLL_FIELDS | {'by'}) \
                or not isinstance(row['id'], str) or not ID.fullmatch(row['id']) \
                or type(row['public']) is not bool:
            raise ValueError('Invalid tabletop roll')
        if 'by' in row: _text(row['by'], 40, empty=False)
        count, sides, modifier = dice_spec(row['expression'])
        if not isinstance(row['values'], list) or len(row['values']) != count \
                or any(type(n) is not int or not 1 <= n <= sides for n in row['values']) \
                or type(row['modifier']) is not int or row['modifier'] != modifier \
                or type(row['total']) is not int or row['total'] != _kept_total(row['values'], row['expression']) + modifier:
            raise ValueError('Invalid tabletop roll results')
        _number(row['at'], 0, 1e12)
    return value


def clean(value):
    if not isinstance(value, dict) or set(value) != {'version', 'revision', 'maps'} \
            or type(value['version']) is not int or value['version'] != 1 \
            or type(value['revision']) is not int or value['revision'] < 0 \
            or not isinstance(value['maps'], dict) or len(value['maps']) > MAX_MAPS:
        raise ValueError('Invalid tabletop save')
    for key, state in value['maps'].items():
        if not isinstance(key, str) or not MAP_KEY.fullmatch(key):
            raise ValueError('Invalid tabletop map or floor identity')
        from .map_objects import MIN_LEVEL, MAX_LEVEL
        if not MIN_LEVEL <= int(key.rsplit('@', 1)[1]) <= MAX_LEVEL:
            raise ValueError('Invalid tabletop floor')
        clean_map(state)
    return value


def read_folder(folder):
    path = folder / FILENAME
    if path.is_symlink():
        raise ValueError('Tabletop saves cannot be symbolic links')
    if not path.exists():
        return dict(version=1, revision=0, maps={})
    if path.stat().st_size > MAX_BYTES:
        raise ValueError('Tabletop save exceeds 4 MiB')
    return clean(json.loads(path.read_text(encoding='utf-8')))


def _write(folder, value):
    clean(value)
    if (folder / FILENAME).is_symlink():
        raise ValueError('Tabletop saves cannot be symbolic links')
    if len(json.dumps(value, ensure_ascii=False, indent=2).encode('utf-8')) > MAX_BYTES:
        raise ValueError('Tabletop save exceeds 4 MiB; export a backup before simplifying fog history')
    atomic_write_json(str(folder / FILENAME), value)
    notify()


def seed_residents(folder, names, standing, columns, rows):
    """Set up a new interior's GM table once, before its parent gets a link."""
    value = read_folder(folder)
    key = scene_fog.key('composition', 0)
    if key in value['maps']:
        return
    state = empty_map()
    for i, (name, (x, y)) in enumerate(zip(names[:MAX_TOKENS], standing)):
        state['tokens'].append(token(dict(id=f'resident-{i}', kind='npc', name=name, label=name,
                                          visible=False, x=x*100/columns, y=y*100/rows)))
    value['maps'][key] = state
    value['revision'] += 1
    _write(folder, value)


def _map(folder, value, document, floor=None):
    if not isinstance(document, str) or not ID.fullmatch(document):
        raise ValueError('Choose a saved scene map')
    saved = deepcopy(documents.read_document(folder, document))
    scenes.require_local(saved['settings'])
    appearance = saved['settings']['appearance']
    if floor is not None:
        from .map_objects import MIN_LEVEL, MAX_LEVEL
        if type(floor) is not int or not MIN_LEVEL <= floor <= MAX_LEVEL:
            raise ValueError('Choose a floor from -5 to 10')
        appearance['scene']['level'] = floor
    floor = scene_fog._floor(appearance)
    key = scene_fog.key(document, floor)
    state = deepcopy(value['maps'].get(key)) or empty_map()
    if key not in value['maps']:
        # Seed the first visit from the Studio's fog; later tabletop changes
        # have their own state and do not overwrite the original players view.
        state['fog'] = deepcopy(scene_fog.read_folder(folder)['maps'].get(key, []))
    return saved, key, state


def effective_appearance(appearance, state):
    result = deepcopy(appearance)
    hidden_layers = {row['id'] for row in result.get('object_layers', []) if not row.get('visible', True)}
    for row in result.get('objects') or []:
        if row.get('layer', 'base') in hidden_layers: row['visible'] = False
        if row.get('kind') == 'door' and row.get('id') in state['doors']:
            row['door_state'] = state['doors'][row['id']]
    return result


def door_rows(appearance, state):
    from .map_objects import effective
    result = []
    for raw in effective_appearance(appearance, state).get('objects') or []:
        row = effective(raw, appearance)
        if row['kind'] == 'door' and row['visible'] and raw.get('id'):
            result.append(dict(id=raw['id'], name=row['name'], x=row['x'], y=row['y'],
                               state=state['doors'].get(raw['id'], row['door_state'])))
    return result


def _inside(point, polygon):
    # Canvas fills with the nonzero winding rule. Match it when filtering
    # tokens, including repeated loops in a restored cover polygon.
    x, y = point; winding = 0
    for i, (ax, ay) in enumerate(polygon):
        bx, by = polygon[i - 1]
        cross = (bx - ax) * (y - ay) - (x - ax) * (by - ay)
        if abs(cross) < 1e-9 and min(ax, bx) <= x <= max(ax, bx) and min(ay, by) <= y <= max(ay, by):
            return True
        if ay <= y < by and cross > 0: winding += 1
        elif by <= y < ay and cross < 0: winding -= 1
    return winding != 0


def _clip_radius(polygon, x, y, radius, spec):
    """Clip sight to a convex 64-edge circle in physical sheet coordinates."""
    from .map_scene import ratio
    w, h = ratio(spec['canvas'])
    rx = radius / (spec['columns'] * spec['cell_size']) * 100
    ry = rx * w / h
    circle = [[x + rx * math.cos(i * math.tau / 64), y + ry * math.sin(i * math.tau / 64)] for i in range(64)]
    out = polygon
    for a, b in zip(circle, circle[1:] + circle[:1]):
        incoming, out = out, []
        if not incoming: break
        dx, dy = b[0] - a[0], b[1] - a[1]
        side = lambda p: dx * (p[1] - a[1]) - dy * (p[0] - a[0])
        p = incoming[-1]; ps = side(p)
        for q in incoming:
            qs = side(q)
            if (ps >= 0) != (qs >= 0):
                f = ps / (ps - qs)
                out.append([p[0] + f * (q[0] - p[0]), p[1] + f * (q[1] - p[1])])
            if qs >= 0: out.append(q)
            p, ps = q, qs
    return [[round(max(0, min(100, n)), 4) for n in p] for p in out]


@lru_cache(maxsize=24)
def _vision_cached(encoded):
    appearance, tokens = json.loads(encoded)
    return [_clip_radius(scene_fog.sight(appearance, row['x'], row['y']), row['x'], row['y'],
                         row['vision'], appearance['scene']) for row in tokens]


def vision(appearance, state):
    sources = [{k: row[k] for k in ('x', 'y', 'vision')} for row in state['tokens'] if row['visible'] and row['vision'] > 0]
    geometry = {k: v for k, v in effective_appearance(appearance, state).items() if k in ('scene', 'objects', 'object_layers', 'object_groups')}
    # Cached vision never holds the potentially large embedded map image.
    return deepcopy(_vision_cached(json.dumps([geometry, sources], sort_keys=True))) if sources else []


def _shown(point, steps):
    shown = False
    for step in steps:
        if _inside(point, step['points']): shown = step['op'] == 'reveal'
    return shown


def _view(folder, value, document, player=False, floor=None):
    saved, key, state = _map(folder, value, document, floor)
    polygons = vision(saved['settings']['appearance'], state) if state['visibility'] == 'party' else []
    result = dict(version=1, revision=value['revision'], document=document, floor=int(key.rsplit('@', 1)[1]),
                  map_revision=saved['revision'], name=saved['name'], grid=saved['settings']['appearance']['scene'], vision=polygons)
    result['render_key'] = hashlib.sha256(json.dumps([saved['revision'], result['floor'], state['doors']], sort_keys=True).encode()).hexdigest()
    if not player:
        return {**result, 'state': state, 'doors': door_rows(saved['settings']['appearance'], state),
                'display': display(folder, key)}
    visible = [row for row in state['tokens'] if row['visible'] and (
        any(_inside((row['x'], row['y']), p) for p in polygons) if state['visibility'] == 'party'
        else _shown((row['x'], row['y']), state['fog']))]
    seen = {row['id'] for row in visible}
    # The turn order as the players may know it: the slots of the tokens they
    # can see, in order, without the initiative numbers.
    order = [[row['id'] for row in slot if row['id'] in seen] for slot in _slots(state)]
    return {**result, 'name': 'Encounter map', 'state': dict(visibility=state['visibility'], fog=state['fog'] if state['visibility'] == 'manual' else [],
            tokens=[_player_token(row) for row in visible],
            active=state['active'] if state['active'] in seen else None,
            round=state['round'], log=[row for row in state['log'] if row['public']],
            templates=state['templates'], drawings=state['drawings'], order=[slot for slot in order if slot],
            pins=[{**{k: row[k] for k in ('id', 'x', 'y', 'title', 'text')}, **({'by': row['by']} if row['by'] else {})}
                  for row in state['pins'] if row['shown']]),
            'pointer': pointers(folder, key), 'display': display(folder, key)}


def _player_token(row):
    """A token as the players see it. A token whose health the game master
    shares carries its share of its maximum (a whole percent), never the
    hit points themselves."""
    result = {k: row[k] for k in ('id', 'label', 'color', 'x', 'y', 'size', 'conditions', 'defeated')}
    # What the players can see on the map: its aura, how high it stands
    # and the way it faces.
    if row['aura']:
        result.update(aura=row['aura'], aura_color=row['aura_color'])
    for key in ('elevation', 'facing'):
        if row[key] is not None:
            result[key] = row[key]
    if row['show_health'] and row['hp'] is not None and row['max_hp']:
        result['health'] = max(0, min(100, round(row['hp'] / row['max_hp'] * 100)))
    if row.get('token_image'):
        result['token_image'] = row['token_image']
    return result


#: The game master's recent pointer marks, per scene folder and map: in
#: memory only, as a pointer is a moment and not part of the table.
_POINTERS = {}
_POINTERS_LOCK = threading.Lock()


def pointers(folder, key):
    now = time.time()
    with _POINTERS_LOCK:
        rows = [row for row in _POINTERS.get((str(folder), key), []) if now - row['at'] < POINTER_SECONDS]
        _POINTERS[(str(folder), key)] = rows
        return [dict(row) for row in rows]


def point(identifier, document, floor, x, y):
    """Show the players a place: a pointer mark on the player window."""
    folder = scenes.resolve(identifier); scenes.metadata(folder)
    _, key, _ = _map(folder, read_folder(folder), document, floor)
    row = dict(id=uuid4().hex, x=round(_number(x, 0, 100), 3), y=round(_number(y, 0, 100), 3), at=time.time())
    with _POINTERS_LOCK:
        _POINTERS[(str(folder), key)] = (_POINTERS.get((str(folder), key), []) + [row])[-10:]
    notify()
    return dict(pointer=row)


#: What the game master is doing with the players' screen, per scene folder
#: and map: the view they were last shown and a held screen. It is how the
#: table is being shown, not part of the table, so it is kept beside the
#: table in a small file of its own (no revision, never a conflict) and
#: survives a restart of the app.
DISPLAY_FILENAME = 'tabletop-display.json'
#: A held screen's picture is a file of its own in this folder beside the
#: display file, named for its contents; the display file names it.
HOLD_FOLDER = 'tabletop-hold'
_DISPLAY = {}
#: A held screen's picture, kept apart so the projection names it only.
_HOLD_PICTURES = {}
#: Scene folders whose saved display has been read into memory.
_DISPLAY_READ = set()
MAX_HOLD_PICTURE = 3 * 1024 * 1024
HOLD_PICTURE_TYPES = {'image/png': b'\x89PNG\r\n\x1a\n', 'image/jpeg': b'\xff\xd8\xff', 'image/webp': b'RIFF'}
HOLD_PICTURE_ENDINGS = {'image/png': 'png', 'image/jpeg': 'jpg', 'image/webp': 'webp'}
HOLD_PICTURE_NAME = re.compile(r'[0-9a-f]{16}\.(?:png|jpg|webp)')


def _hold_name(data, kind):
    return hashlib.sha256(data).hexdigest()[:16] + '.' + HOLD_PICTURE_ENDINGS[kind]


def _saved_picture(folder, row):
    """A held picture the display file names, or (an older display file)
    carries inline; None when it is missing, damaged or not a picture."""
    import base64
    kind, name, encoded = row.get('picture_type'), row.get('picture_file'), row.get('picture')
    if kind not in HOLD_PICTURE_TYPES:
        return None
    if isinstance(name, str) and HOLD_PICTURE_NAME.fullmatch(name):
        path = folder / HOLD_FOLDER / name
        if path.is_symlink() or not path.is_file() or path.stat().st_size > MAX_HOLD_PICTURE:
            return None
        data = path.read_bytes()
    elif isinstance(encoded, str):
        data = base64.b64decode(encoded, validate=True)
    else:
        return None
    return data if len(data) <= MAX_HOLD_PICTURE and data.startswith(HOLD_PICTURE_TYPES[kind]) else None


def _read_display(folder):
    """Read a folder's saved display once (call holding _POINTERS_LOCK).
    A damaged or foreign file is ignored: the screen is simply not held.
    A picture still kept inline in the display file moves to a file of its
    own beside it."""
    if str(folder) in _DISPLAY_READ:
        return
    _DISPLAY_READ.add(str(folder))
    path = folder / DISPLAY_FILENAME
    if path.is_symlink() or not path.is_file() or path.stat().st_size > MAX_BYTES * 2:
        return
    inline = False
    try:
        saved = json.loads(path.read_text(encoding='utf-8'))
        for key, row in (saved.get('maps') or {}).items():
            if not isinstance(key, str) or not MAP_KEY.fullmatch(key) or not isinstance(row, dict):
                continue
            view, hold = row.get('view'), row.get('hold')
            entry = {}
            if isinstance(view, dict) and isinstance(view.get('id'), str):
                entry['view'] = dict(id=view['id'][:40], x=round(_number(view.get('x'), 0, 100), 3),
                                     y=round(_number(view.get('y'), 0, 100), 3),
                                     span=round(_number(view.get('span'), 1, 400), 3))
            if isinstance(hold, dict):
                entry['hold'] = dict(caption=_text(hold.get('caption') or '', 200).strip(), picture='')
                data = _saved_picture(folder, row)
                if data is not None:
                    _HOLD_PICTURES[(str(folder), key)] = (data, row['picture_type'])
                    entry['hold']['picture'] = hashlib.sha256(data).hexdigest()[:16]
                    inline = inline or 'picture' in row
            if entry:
                _DISPLAY[(str(folder), key)] = entry
    except (ValueError, TypeError, OSError):
        return
    if inline:
        try:
            _write_display(folder)
        except (ValueError, OSError):
            pass  # still held from memory; the move is tried at the next save


def _write_display(folder):
    """Save a folder's display (call holding _POINTERS_LOCK): the display
    file, each held picture as a file beside it, and no picture no longer held."""
    from .windows_safe import atomic_write_bytes
    maps, kept = {}, set()
    pictures = folder / HOLD_FOLDER
    if pictures.is_symlink():
        raise ValueError('Tabletop saves cannot be symbolic links')
    for (where, key), row in _DISPLAY.items():
        if where != str(folder) or not (row.get('view') or row.get('hold')):
            continue
        maps[key] = {name: row[name] for name in ('view', 'hold') if row.get(name)}
        picture = _HOLD_PICTURES.get((where, key)) if row.get('hold') else None
        if picture:
            name = _hold_name(*picture)
            if not (pictures / name).is_file():
                pictures.mkdir(exist_ok=True)
                atomic_write_bytes(pictures / name, picture[0])
            kept.add(name)
            maps[key].update(picture_file=name, picture_type=picture[1])
    path = folder / DISPLAY_FILENAME
    if path.is_symlink():
        raise ValueError('Tabletop saves cannot be symbolic links')
    if maps:
        atomic_write_json(str(path), dict(version=2, maps=maps))
    else:
        path.unlink(missing_ok=True)
    if pictures.is_dir():
        for stale in pictures.iterdir():
            if HOLD_PICTURE_NAME.fullmatch(stale.name) and stale.name not in kept:
                stale.unlink(missing_ok=True)
        if not any(pictures.iterdir()):
            pictures.rmdir()


#: The sound layers of the table's ambience (web/tabletop-ambience.js LAYERS).
AMBIENCE_LAYERS = ('wind', 'rain', 'surf', 'river', 'birds', 'night', 'cave', 'city', 'fire')
AMBIENCE_RAIN = ('none', 'light', 'heavy', 'storm')


def ambience(value):
    """The ambience the game master plays, as the players' devices are sent
    it: on or off, a master volume and each layer's level, all 0-1, with the
    kind of rain. Sound is never sent, only this; each device makes its own."""
    if not isinstance(value, dict) or set(value) != {'on', 'volume', 'layers', 'rain'} \
            or type(value['on']) is not bool or value['rain'] not in AMBIENCE_RAIN \
            or not isinstance(value['layers'], dict) or set(value['layers']) != set(AMBIENCE_LAYERS):
        raise ValueError('Invalid tabletop ambience')
    return dict(on=value['on'], volume=round(_number(value['volume'], 0, 1), 3), rain=value['rain'],
                layers={name: round(_number(value['layers'][name], 0, 1), 3) for name in AMBIENCE_LAYERS})


def display(folder, key):
    """The players' screen as the game master set it: ``view`` (a place to
    look at: its centre and the share of the sheet's width to show, with an
    identity so the players are moved once), ``hold`` (a caption and the
    name of a picture, or None when the screen is not held) and
    ``ambience`` (what the table sounds like, or None when it is silent;
    held in memory only, as the game master's desk sends it again)."""
    with _POINTERS_LOCK:
        _read_display(folder)
        row = _DISPLAY.get((str(folder), key)) or {}
        return dict(view=dict(row['view']) if row.get('view') else None,
                    hold=dict(row['hold']) if row.get('hold') else None,
                    ambience=deepcopy(row['ambience']) if row.get('ambience') else None)


def hold_picture(identifier, document, floor):
    """The held screen's picture and its type, or None."""
    folder = scenes.resolve(identifier); scenes.metadata(folder)
    _, key, _ = _map(folder, read_folder(folder), document, floor)
    with _POINTERS_LOCK:
        _read_display(folder)
        return _HOLD_PICTURES.get((str(folder), key))


def _picture(value):
    """A picture sent as a data URL: PNG, JPEG or WebP, up to 3 MiB."""
    import base64
    import binascii
    if not isinstance(value, str) or not value.startswith('data:'):
        raise ValueError('Choose a PNG, JPEG or WebP picture')
    header, _, encoded = value.partition(',')
    kind = header.removeprefix('data:').removesuffix(';base64')
    if kind not in HOLD_PICTURE_TYPES or not header.endswith(';base64') or len(encoded) > MAX_HOLD_PICTURE * 4 // 3 + 4:
        raise ValueError('Choose a PNG, JPEG or WebP picture of up to 3 MB')
    try:
        data = base64.b64decode(encoded, validate=True)
    except binascii.Error:
        raise ValueError('The picture could not be read') from None
    if len(data) > MAX_HOLD_PICTURE or not data.startswith(HOLD_PICTURE_TYPES[kind]):
        raise ValueError('Choose a PNG, JPEG or WebP picture of up to 3 MB')
    return data, kind


def show_display(identifier, command):
    """Move the players' view to a place, hold or release their screen, or
    set the ambience their devices play."""
    folder = scenes.resolve(identifier); scenes.metadata(folder)
    _, key, _ = _map(folder, read_folder(folder), command.get('document', 'composition'), command.get('floor'))
    where = (str(folder), key)
    action = command.get('action')
    if action == 'show-here':
        view = dict(id=uuid4().hex, x=round(_number(command.get('x'), 0, 100), 3),
                    y=round(_number(command.get('y'), 0, 100), 3), span=round(_number(command.get('span'), 1, 400), 3))
        change = {'view': view}
        picture = None
    elif action == 'ambience':
        change, picture = {'ambience': ambience(command.get('ambience'))}, None
    elif action == 'hold':
        caption = _text(command.get('caption') or '', 200).strip()
        picture = _picture(command['picture']) if command.get('picture') else None
        change = {'hold': dict(caption=caption, picture=hashlib.sha256(picture[0]).hexdigest()[:16] if picture else '')}
    else:
        change, picture = {'hold': None}, None
    with _POINTERS_LOCK:
        _read_display(folder)
        _DISPLAY[where] = {**_DISPLAY.get(where, {}), **change}
        if 'hold' in change:
            if picture: _HOLD_PICTURES[where] = picture
            else: _HOLD_PICTURES.pop(where, None)
        if 'ambience' not in change:
            _write_display(folder)
    notify()
    return dict(display=display(folder, key))


def table_doors(identifier, appearance, document='composition', floor=None):
    """A scene's appearance with each door in the state the table last left
    it (opened, closed, locked or found during play), for an export that
    carries the table: its tabletop files show the doors as they stand.
    ``floor`` reads that floor's table (each floor keeps its own doors)."""
    from .map_objects import DOOR_STATES
    try:
        doors = read(identifier, document, floor=floor)['state']['doors']
    except (ValueError, FileNotFoundError):
        return appearance
    if not doors:
        return appearance
    result = deepcopy(appearance)
    for row in result.get('objects') or []:
        if row.get('kind') == 'door' and doors.get(row.get('id')) in DOOR_STATES:
            row['door_state'] = doors[row['id']]
    return result


def foundry_pieces(identifier, width, height, grid_px, distance, document='composition',
                   drawings=True, notes=True):
    """The table as Foundry VTT documents, in the scene's pixels.

    ``width`` and ``height`` are the Foundry scene's pixels, ``grid_px`` one
    square and ``distance`` the units one square stands for. Answers
    ``tokens``, measured ``templates``, pen ``drawings``, pinned ``notes``
    (``foundry_scene`` map notes; a note shown to the players carries
    ``shown`` so its journal opens to them) and ``regions`` for the areas
    the game master marked, difficult terrain where the mark says so.
    ``drawings`` and ``notes`` false leave the pen strokes and the pinned
    notes behind, as the export's two "Include table" boxes ask.

    A token kept for the game master goes in hidden; the party is friendly,
    other creatures hostile and markers neutral. Tokens carry no actor: the
    game master links them to their own system's actors in Foundry. A
    token's aura goes in its flags, its radius in Foundry's units too
    (``distance``), and the scene module draws it as a faint ring of colour
    round the token (assets/foundry/importer.js). It is not sent as the
    token's light: Foundry has no aura of its own, and a light would light
    the ground round the token in a dark scene.
    """
    try:
        view = read(identifier, document)
    except (ValueError, FileNotFoundError):
        # a scene never set up for play has no table to carry
        return dict(tokens=[], templates=[], drawings=[], notes=[], regions=[])
    state = view['state']
    # An aura is in the scene's units; Foundry's distance in the units one of
    # its squares stands for.
    per_unit = distance / float(view['grid']['cell_size'])
    tokens = [{
        "name": row["name"], "x": round(row["x"] / 100 * width - row["size"] * grid_px / 2, 2),
        "y": round(row["y"] / 100 * height - row["size"] * grid_px / 2, 2),
        "width": row["size"], "height": row["size"], "hidden": not row["visible"],
        "disposition": {"party": 1, "npc": -1}.get(row["kind"], 0),
        "texture": {"src": "icons/svg/mystery-man.svg", "tint": row["color"]},
        "sight": {"enabled": row["vision"] > 0, "range": row["vision"]},
        # Foundry's own elevation (in the scene's units) and rotation (degrees
        # clockwise from up, as the facing is).
        "elevation": row["elevation"] or 0, "rotation": row["facing"] or 0, "lockRotation": False,
        "flags": {"cartovox": {"label": row["label"], "conditions": row["conditions"], "group": row["group"],
                               **({"aura": {"radius": row["aura"], "color": row["aura_color"],
                                            "distance": round(row["aura"] * per_unit, 2)}} if row["aura"] else {})}},
    } for row in state['tokens']]
    templates = []
    for row in state['templates']:
        x, y = row['x'] / 100 * width, row['y'] / 100 * height
        dx, dy = row['to_x'] / 100 * width - x, row['to_y'] / 100 * height - y
        length = math.hypot(dx, dy) / grid_px * distance
        item = {"x": round(x, 2), "y": round(y, 2), "direction": round(math.degrees(math.atan2(dy, dx)) % 360, 2),
                "distance": round(length, 2), "fillColor": row['color'],
                "flags": {"cartovox": {"label": row['label']}}}
        if row['shape'] == 'circle':
            item.update(t='circle', direction=0)
        elif row['shape'] == 'cone':
            # As wide at its end as it is long: twice atan(1/2).
            item.update(t='cone', angle=53.13)
        elif row['shape'] == 'line':
            item.update(t='ray', width=distance)
        else:
            side = max(abs(dx), abs(dy))
            item.update(t='rect', distance=round(side * math.sqrt(2) / grid_px * distance, 2),
                        direction=round(math.degrees(math.atan2(math.copysign(side, dy), math.copysign(side, dx))) % 360, 2))
        templates.append(item)
    return dict(tokens=tokens, templates=templates,
                drawings=_foundry_drawings(state, width, height) if drawings else [],
                notes=[dict(id='table-note-' + row['id'], label=row['title'], x=row['x'], y=row['y'],
                            text='', body=row['text'], shown=row['shown']) for row in state['pins']] if notes else [],
                regions=_foundry_marked_regions(state, width, height, grid_px))


def uvtt_notes(identifier, map_size, document='composition', floor=None):
    """The notes pinned on the table, for a ``.notes.json`` kept beside a
    Universal VTT map (the format has no notes of its own): each note's
    title, text, whether the players were shown it, and where it is, in the
    map's grid squares as the ``.dd2vtt`` places everything. None when the
    table has no notes."""
    try:
        pins = read(identifier, document, floor=floor)['state']['pins']
    except (ValueError, FileNotFoundError):
        return None
    if not pins:
        return None
    columns, rows = map_size['x'], map_size['y']
    return dict(format='cartovox-table-notes', version=1, map_size=dict(x=columns, y=rows), notes=[
        dict(id=row['id'], title=row['title'], text=row['text'], shown=row['shown'],
             position=dict(x=round(row['x'] / 100 * columns, 4), y=round(row['y'] / 100 * rows, 4)))
        for row in pins])


def _foundry_drawings(state, width, height):
    """Pen strokes as Foundry freehand drawings: a polygon shape whose points
    are offsets from the drawing's own corner, the pen as wide as on the
    table (a 400th of the sheet's width a step, web/tabletop.js strokePath)."""
    out = []
    for row in state['drawings']:
        points = [(x / 100 * width, y / 100 * height) for x, y in row['points']]
        if len(points) == 1:
            points.append((points[0][0] + 1, points[0][1]))
        left, top = min(p[0] for p in points), min(p[1] for p in points)
        flat = [round(n, 2) for x, y in points for n in (x - left, y - top)]
        out.append({
            "x": round(left, 2), "y": round(top, 2),
            "shape": {"type": "p", "points": flat,
                      "width": round(max(p[0] for p in points) - left, 2),
                      "height": round(max(p[1] for p in points) - top, 2)},
            "bezierFactor": 0.5, "fillType": 0, "strokeWidth": max(1, round(row['width'] * width / 400)),
            "strokeColor": row['color'], "strokeAlpha": 1, "hidden": False, "locked": False,
            "flags": {"cartovox": {"drawing": row['id']}},
        })
    return out


def _area_outline(row, width, height, grid_px):
    """An area's outline in pixels, as the desk draws it (web/tabletop.js areaPath)."""
    ax, ay = row['x'] / 100 * width, row['y'] / 100 * height
    bx, by = row['to_x'] / 100 * width, row['to_y'] / 100 * height
    dx, dy = bx - ax, by - ay
    length = math.hypot(dx, dy)
    if row['shape'] == 'circle':
        return {"type": "circle", "x": round(ax, 2), "y": round(ay, 2), "radius": round(length, 2), "hole": False}
    if row['shape'] == 'square':
        side = max(abs(dx), abs(dy))
        return {"type": "rectangle", "x": round(ax - side if dx < 0 else ax, 2), "y": round(ay - side if dy < 0 else ay, 2),
                "width": round(side, 2), "height": round(side, 2), "rotation": 0, "hole": False}
    if not length:
        return None
    ux, uy = dx / length, dy / length
    half = length / 2 if row['shape'] == 'cone' else grid_px / 2
    start = 0 if row['shape'] == 'cone' else half
    corners = [(ax - uy * start, ay + ux * start), (bx - uy * half, by + ux * half),
               (bx + uy * half, by - ux * half), (ax + uy * start, ay - ux * start)]
    return {"type": "polygon", "hole": False,
            "points": [round(min(limit, max(0.0, n)), 2) for x, y in corners for n, limit in ((x, width), (y, height))]}


def _foundry_marked_regions(state, width, height, grid_px):
    """The areas the game master marked ("Difficult terrain", "Deep water",
    "Fire") as Foundry Regions under their mark. A mark naming ground that
    slows a walker carries V13's difficult terrain, as a scene's own
    difficult ground does (world/vtt_export.py foundry_regions); Foundry V12
    gets the same Regions without it (``for_foundry_v12``)."""
    from .vtt_export import DIFFICULT_COST, DIFFICULT_WORDS, REGION_COLOURS
    out = []
    for row in state['templates']:
        shape = _area_outline(row, width, height, grid_px) if row['label'] else None
        if not shape:
            continue
        found = DIFFICULT_WORDS.search(row['label'])
        terrain = found.group(1).lower() if found else ''
        cost = DIFFICULT_COST if terrain else 1
        out.append({
            "name": row['label'][:80],
            "color": REGION_COLOURS["water" if terrain == "water" else "difficult" if terrain else "named"],
            "shapes": [shape], "elevation": {"bottom": None, "top": None},
            "behaviors": [{"name": "Difficult terrain", "type": "modifyMovementCost", "disabled": False,
                           "system": {"difficulties": {"walk": cost, "crawl": cost}}}] if terrain else [],
            "visibility": 0, "locked": False,
            "flags": {"cartovox": {"terrain": terrain, "movement_cost": cost, "area": row['id']}},
        })
    return out


@documents.synchronized
def read(identifier, document='composition', *, player=False, floor=None):
    folder = scenes.resolve(identifier); scenes.metadata(folder)
    return _view(folder, read_folder(folder), document, player, floor)


def dice_spec(expression):
    if not isinstance(expression, str) or len(expression) > 20:
        raise ValueError('Use dice such as d20, 2d6 or 2d6+3')
    match = ROLL.fullmatch(expression.strip())
    if not match: raise ValueError('Use dice such as d20, 2d6 or 2d6+3')
    count, sides, modifier = int(match[1] or 1), int(match[2]), int(match[4] or 0)
    if not 1 <= count <= 50 or not 2 <= sides <= 1000:
        raise ValueError('Roll 1–50 dice with 2–1,000 sides each')
    if match[3] and not 1 <= int(match[3][2:]) <= count:
        raise ValueError('Keep at least one die and no more than you roll')
    return count, sides, modifier


def _kept_total(values, expression):
    """The dice that count: all of them, or the highest or lowest few."""
    keep = ROLL.fullmatch(expression.strip())[3]
    if not keep: return sum(values)
    ordered = sorted(values, reverse=keep[1].lower() == 'h')
    return sum(ordered[:int(keep[2:])])


def _roll(expression, public):
    if type(public) is not bool: raise ValueError('Choose whether the roll is shared')
    count, sides, modifier = dice_spec(expression)
    values = [secrets.randbelow(sides) + 1 for _ in range(count)]
    return dict(id=uuid4().hex, at=time.time(), expression=expression.strip().lower(),
                values=values, modifier=modifier, total=_kept_total(values, expression) + modifier, public=public)


def _fog_change(state, steps):
    state['fog_undo'] = (state['fog_undo'] + [deepcopy(state['fog'])])[-20:]
    state['fog'] = steps


def _snap(row, spec, enabled):
    if not enabled or spec['grid'] != 'square': return
    from .map_scene import ratio
    w, h = ratio(spec['canvas'])
    step_x = 100 / spec['columns']; step_y = step_x * w / h
    for key, step in [('x', step_x), ('y', step_y)]:
        row[key] = round(min(100 - step / 2, max(step / 2, (math.floor(row[key] / step) + .5) * step)), 4)


#: How an encounter's creatures stand when they are placed together.
FORMATIONS = ('pack', 'line', 'ring', 'doors')
#: A creature's token colour and size (in squares) by its danger, 1 to 5.
DANGER_LOOK = {1: ('#7a8b5a', 1), 2: ('#ae7857', 1), 3: ('#b5653a', 1), 4: ('#a1402f', 2), 5: ('#7d2430', 3)}


def encounter(creature, count, formation, x, y, spec, doors=(), world=None):
    """Tokens for ``count`` of a bestiary creature, stood in a formation.

    A pack crowds round (x, y), a line stands across it, a ring stands round
    it (round the party, when a party token is the centre), and guards stand
    at the floor's doors, one door each in turn. Each is hidden from the
    players, keeps its creature as its source and shares a group, so the
    pack rolls initiative together. Positions are percent of the sheet.
    """
    from .map_scene import ratio
    if type(count) is not int or not 1 <= count <= 20:
        raise ValueError('Place 1 to 20 creatures at a time')
    if formation not in FORMATIONS:
        raise ValueError('Choose a pack, a line, a ring or the doors')
    x, y = _number(x, 0, 100), _number(y, 0, 100)
    colour, size = DANGER_LOOK.get(creature.get('danger', 2), DANGER_LOOK[2])
    w, h = ratio(spec['canvas'])
    step_x = 100 / spec['columns'] * size
    step_y = step_x * w / h
    if formation == 'pack':
        # The nearest cells first, round and round.
        cells = sorted(((dx, dy) for dx in range(-4, 5) for dy in range(-4, 5)),
                       key=lambda cell: (math.hypot(cell[0], cell[1]), math.atan2(cell[1], cell[0])))
        places = [(x + dx * step_x, y + dy * step_y) for dx, dy in cells[:count]]
    elif formation == 'line':
        ranks = 1 if count <= 8 else 2
        across = math.ceil(count / ranks)
        places = [(x + (i % across - (across - 1) / 2) * step_x, y + (i // across) * step_y) for i in range(count)]
    elif formation == 'ring':
        radius = max(2.0, count * 1.3 / (2 * math.pi))
        places = [(x + math.cos(i / count * 2 * math.pi) * radius * step_x,
                   y + math.sin(i / count * 2 * math.pi) * radius * step_y) for i in range(count)]
    else:
        if not doors:
            raise ValueError('This floor has no doors to guard')
        places = [(doors[i % len(doors)]['x'] + (i // len(doors)) * step_x, doors[i % len(doors)]['y'])
                  for i in range(count)]
    name = creature['name'][:74]
    return [token(dict(name=f'{name} {i + 1}' if count > 1 else name, label=name, kind='npc', color=colour,
                       x=round(min(100, max(0, px)), 4), y=round(min(100, max(0, py)), 4), size=size,
                       visible=False, source='bestiary:' + creature['id'], source_world=world,
                       group=name[:40]))
            for i, (px, py) in enumerate(places)]


def _creature(identifier, creature_id):
    """A creature from the bestiary of the world this scene is linked to."""
    from . import bestiary, scene_links
    link = scenes.metadata(scenes.resolve(identifier)).get('link')
    if not link:
        raise ValueError('Link this scene to a world in Scene Studio to use its bestiary')
    world, manifest = scene_links.world(link['world_id'])
    if manifest.get('created_at') != link['world_created_at']:
        raise ValueError('Reconnect this scene to its world to use its bestiary')
    row = next((row for row in bestiary.read(str(world))['creatures'] if row['id'] == creature_id), None)
    if not row:
        raise ValueError('That creature is no longer in the bestiary')
    return row, dict(id=link['world_id'], created_at=link['world_created_at'])


def _token_row(state, identifier):
    row = next((row for row in state['tokens'] if row['id'] == identifier), None)
    if not row: raise ValueError('That token is no longer on the table')
    return row


def _slots(state):
    """The turn order as slots: one per token, or one per initiative group.

    Tokens sharing a group name and an initiative act together in one slot
    (group initiative), so the order has a single turn for the whole pack.
    """
    ordered = sorted((row for row in state['tokens'] if row['initiative'] is not None),
                     key=lambda row: (-row['initiative'], row['group'], row['id']))
    slots = []
    for row in ordered:
        last = slots[-1] if slots else None
        if row['group'] and last and last[0]['group'] == row['group'] and last[0]['initiative'] == row['initiative']:
            last.append(row)
        else:
            slots.append([row])
    return slots


def _tick(slot):
    """A new turn for these tokens: their counted conditions lose a round."""
    for row in slot:
        row['conditions'] = [dict(item, rounds=item['rounds'] - 1) if item['rounds'] else item
                             for item in row['conditions'] if item['rounds'] != 1]


def _turn(state, step):
    """Move the turn one place on (``step`` 1) or back (-1).

    Defeated tokens keep their place in the order but are passed over, as a
    virtual tabletop's "skip defeated" does. The round counts up when the
    order wraps forward and back down (never below one) when it wraps back.
    A turn reached going forward counts down its tokens' conditions; going
    back does not give the rounds back.
    """
    if step not in (1, -1): raise ValueError('A turn moves one place on or back')
    slots = _slots(state)
    if not slots: raise ValueError('Set initiative on a token or roll initiative first')
    acting = [any(not row['defeated'] for row in slot) for slot in slots]
    if not any(acting): raise ValueError('Every token in the turn order is defeated')
    index = next((i for i, slot in enumerate(slots) if state['active'] in {row['id'] for row in slot}),
                 -1 if step == 1 else 0)
    active_known = any(state['active'] in {row['id'] for row in slot} for slot in slots)
    if step == -1 and state['round'] <= 1 and active_known and not any(acting[:index]):
        raise ValueError('This is the first turn of the fight')
    while True:
        index += step
        if index >= len(slots):
            index = 0; state['round'] += 1
        elif index < 0:
            index = len(slots) - 1; state['round'] = max(1, state['round'] - 1)
        if acting[index]: break
    if state['round'] == 0: state['round'] = 1
    slot = slots[index]
    state['active'] = next(row['id'] for row in slot if not row['defeated'])
    if step == 1: _tick(slot)


def _hurt(row, command):
    """Apply ``delta`` (harm below zero, healing above) or set ``hp`` outright.

    Healing stops at the token's maximum when it has one. An NPC brought to
    zero is marked defeated, and healed above zero stands again; a party
    member at zero is down, not out, so the order still reaches them.
    Temporary hit points take harm first and are never healed; ``temp_hp``
    sets them (zero clears them).
    """
    if 'temp_hp' in command:
        temp = _number(command['temp_hp'], 0, 100000)
        row['temp_hp'] = temp or None
        return
    if 'hp' in command:
        row['hp'] = _number(command['hp'], -100000, 100000)
    else:
        delta = _number(command.get('delta'), -100000, 100000)
        start = row['hp'] if row['hp'] is not None else row['max_hp']
        if start is None: raise ValueError('Give the token hit points first')
        if delta < 0 and row['temp_hp']:
            absorbed = min(row['temp_hp'], -delta)
            row['temp_hp'] = row['temp_hp'] - absorbed or None
            delta += absorbed
        value = start + delta
        if delta > 0 and row['max_hp'] is not None: value = min(value, max(start, row['max_hp']))
        row['hp'] = max(-100000, min(100000, value))
    if row['kind'] == 'npc': row['defeated'] = row['hp'] <= 0


@documents.synchronized
def save(identifier, command):
    folder = scenes.resolve(identifier); scenes.metadata(folder)
    if command.get('action') == 'point':
        # A pointer is shown, not saved: no revision to match or bump.
        return point(identifier, command.get('document', 'composition'), command.get('floor'),
                     command.get('x'), command.get('y'))
    if command.get('action') in ('show-here', 'hold', 'release', 'ambience'):
        # Nor is how the players' screen is shown.
        return show_display(identifier, command)
    value = read_folder(folder)
    if type(command.get('revision')) is not int or command['revision'] != value['revision']:
        raise documents.DocumentConflict('This table changed in another window. Reload saved table before editing; your pending change was not written.')
    document = command.get('document', 'composition')
    saved, key, state = _map(folder, value, document, command.get('floor'))
    if command.get('map_revision') != saved['revision']:
        raise documents.DocumentConflict('The saved map or floor changed. Reload the table before editing.')
    action = command.get('action'); appearance = saved['settings']['appearance']
    climbed = None
    if action == 'token':
        row = token(command.get('token'))
        _snap(row, appearance['scene'], state['snap'])
        index = next((i for i, item in enumerate(state['tokens']) if item['id'] == row['id']), None)
        if row['visible'] and (index is None or not state['tokens'][index]['visible']):
            _event(state, 'shown', row['name'])
        if index is None: state['tokens'].append(row)
        else: state['tokens'][index] = row
    elif action == 'encounter':
        creature, world = _creature(identifier, command.get('creature'))
        rows = encounter(creature, command.get('count'), command.get('formation'), command.get('x', 50),
                         command.get('y', 50), appearance['scene'], door_rows(appearance, state), world)
        if len(state['tokens']) + len(rows) > MAX_TOKENS:
            raise ValueError(f'A table holds up to {MAX_TOKENS} tokens')
        for row in rows:
            _snap(row, appearance['scene'], state['snap'])
        state['tokens'].extend(rows)
        _event(state, 'encounter', creature['name'], len(rows))
    elif action == 'move':
        row = next((row for row in state['tokens'] if row['id'] == command.get('id')), None)
        if not row: raise ValueError('That token is no longer on the table')
        start = _stair(appearance, state, row['x'], row['y'])
        row.update(x=_number(command.get('x'), 0, 100), y=_number(command.get('y'), 0, 100))
        _snap(row, appearance['scene'], state['snap'])
        stair = _stair(appearance, state, row['x'], row['y'])
        if stair and (not start or start['id'] != stair['id']):
            climbed = _climb(folder, value, document, state, row, stair)
        if command.get('by') is not None:
            # A player's own move, for the recap: who moved which token.
            _event(state, 'moved', _text(command['by'], 40, empty=False), row['label'])
    elif action == 'remove':
        gone = next((row for row in state['tokens'] if row['id'] == command.get('id')), None)
        if gone: _event(state, 'removed', gone['name'])
        state['tokens'] = [row for row in state['tokens'] if row['id'] != command.get('id')]
        if state['active'] == command.get('id'): state['active'] = None
    elif action == 'door':
        if command.get('id') not in {row['id'] for row in door_rows(appearance, state)}:
            raise ValueError('That door is no longer on this floor')
        state['doors'][command['id']] = command.get('state')
        door = next(row for row in door_rows(appearance, state) if row['id'] == command['id'])
        if command.get('state') in ('closed', 'open', 'locked', 'secret'):
            _event(state, 'door', door['name'] or '', command['state'])
    elif action == 'options':
        for field in ('visibility', 'snap', 'notes', 'campaign'):
            if field in command: state[field] = command[field]
        if 'campaign' in command:
            state['campaign_world'] = None
            if command['campaign']:
                available = context(identifier)
                if command['campaign'] not in {row['id'] for row in available['campaigns']}:
                    raise ValueError('Choose a campaign from this scene\'s linked world')
                link = available['scene']['link']
                state['campaign_world'] = dict(id=link['world_id'], created_at=link['world_created_at'])
    elif action == 'roll':
        row = _roll(command.get('expression'), command.get('public', False))
        if command.get('by') is not None: row['by'] = _text(command['by'], 40, empty=False)
        state['log'] = (state['log'] + [row])[-100:]
    elif action == 'initiative':
        # "rest" rolls only for tokens nobody has given a value, as a virtual
        # tabletop's "Roll NPCs" does, so the players' own typed rolls stay.
        # A group rolls once, with its first member's bonus, so the pack
        # shares one place in the order (group initiative).
        scope = command.get('scope', 'all')
        if scope not in ('all', 'rest'): raise ValueError('Choose whom to roll initiative for')
        groups = {}
        rolled = 0
        for row in state['tokens']:
            if row['kind'] != 'marker' and (scope == 'all' or row['initiative'] is None):
                rolled += 1
                if row['group'] and row['group'] in groups:
                    row['initiative'] = groups[row['group']]
                    continue
                row['initiative'] = _roll('d20', False)['total'] + row['initiative_bonus']
                if row['group']: groups[row['group']] = row['initiative']
        if scope == 'all': state.update(round=0, active=None)
        # "Roll for the rest" with everyone already rolled changes nothing,
        # and the recap does not say initiative was rolled again.
        if rolled: _event(state, 'initiative', '', scope)
    elif action == 'turn':
        before = state['round']
        _turn(state, command.get('step', 1))
        if state['round'] != before and command.get('step', 1) == 1: _event(state, 'round', '', state['round'])
        _event(state, 'turn', _token_row(state, state['active'])['name'])
    elif action == 'hp':
        row = _token_row(state, command.get('id'))
        before = dict(hp=row['hp'] if row['hp'] is not None else row['max_hp'], temp=row['temp_hp'] or 0, defeated=row['defeated'])
        _hurt(row, command)
        _hp_events(state, row, command, before)
    elif action == 'conditions':
        row = _token_row(state, command.get('id'))
        row['conditions'] = conditions(command.get('conditions'))
        _event(state, 'conditions', row['name'], ', '.join(item['name'] for item in row['conditions']))
    elif action == 'defeated':
        row = _token_row(state, command.get('id'))
        if type(command.get('defeated')) is not bool: raise ValueError('Say whether the token is defeated')
        if row['defeated'] != command['defeated']: _event(state, 'defeated' if command['defeated'] else 'standing', row['name'])
        row['defeated'] = command['defeated']
    elif action == 'end-combat':
        if state['round']: _event(state, 'end', '', state['round'])
        state.update(round=0, active=None)
    elif action == 'template':
        row = template({'id': uuid4().hex, **(command.get('template') or {})})
        if len(state['templates']) >= MAX_TEMPLATES:
            raise ValueError(f'Up to {MAX_TEMPLATES} areas can stand on one map; remove one first')
        state['templates'].append(row)
        _event(state, 'area', row['label'], row['shape'])
    elif action == 'template-update':
        # Moved, turned or recoloured: the same area under its own identity.
        row = template(command.get('template'))
        index = next((i for i, item in enumerate(state['templates']) if item['id'] == row['id']), None)
        if index is None: raise ValueError('That area is no longer on the table')
        state['templates'][index] = row
    elif action == 'template-remove':
        state['templates'] = [row for row in state['templates'] if row['id'] != command.get('id')]
    elif action == 'template-clear': state['templates'] = []
    elif action == 'draw':
        row = drawing({'id': uuid4().hex, **(command.get('drawing') or {})})
        if len(state['drawings']) >= MAX_DRAWINGS:
            raise ValueError(f'Up to {MAX_DRAWINGS} drawings can stand on one map; erase one first')
        state['drawings'].append(row)
    elif action == 'draw-remove':
        state['drawings'] = [row for row in state['drawings'] if row['id'] != command.get('id')]
    elif action == 'draw-clear': state['drawings'] = []
    elif action == 'pin':
        row = pin(command.get('pin'))
        index = next((i for i, item in enumerate(state['pins']) if item['id'] == row['id']), None)
        if index is None and len(state['pins']) >= MAX_PINS:
            raise ValueError(f'Up to {MAX_PINS} notes can be pinned on one map; remove one first')
        if row['by'] and index is None:
            _event(state, 'noted', row['by'], row['title'])
        elif row['shown'] and (index is None or not state['pins'][index]['shown']):
            _event(state, 'pin', row['title'])
        if index is None: state['pins'].append(row)
        else: state['pins'][index] = row
    elif action == 'pin-remove':
        state['pins'] = [row for row in state['pins'] if row['id'] != command.get('id')]
    elif action == 'events-clear': state['events'] = []
    elif action == 'fog':
        op = command.get('op')
        if op == 'undo':
            if not state['fog_undo']: raise ValueError('No fog change to undo')
            state['fog'] = state['fog_undo'].pop()
        elif op == 'clear-history': state['fog_undo'] = []
        elif op == 'reset': _fog_change(state, [])
        elif op == 'all': _fog_change(state, [dict(op='reveal', points=[[0, 0], [100, 0], [100, 100], [0, 100]])])
        elif op == 'party':
            polygons = vision(appearance, state)
            if not polygons: raise ValueError('Give a shared token a vision range first')
            _fog_change(state, state['fog'] + [dict(op='reveal', points=p) for p in polygons if len(p) >= 3])
        elif op == 'sight':
            x, y = _number(command.get('x'), 0, 100), _number(command.get('y'), 0, 100)
            _fog_change(state, state['fog'] + [dict(op='reveal', points=scene_fog.sight(effective_appearance(appearance, state), x, y))])
        elif op in ('reveal', 'cover'):
            step = scene_fog.clean_step(dict(op=op, points=command.get('points')))
            if any(max(p[i] for p in step['points']) - min(p[i] for p in step['points']) < scene_fog.MIN_SPAN for i in (0, 1)):
                raise ValueError('Drag across a larger area')
            _fog_change(state, state['fog'] + [step])
        else: raise ValueError('Unknown tabletop fog operation')
        if op in ('all', 'party', 'sight', 'reveal'): _event(state, 'reveal', '', op)
    elif action == 'restore': state = clean_map(deepcopy(command.get('state')))
    else: raise ValueError('Unknown tabletop action')
    clean_map(state)
    value['maps'][key] = state; value['revision'] += 1
    _write(folder, value)
    result = _view(folder, value, document, floor=int(key.rsplit('@', 1)[1]))
    if climbed: result['stairs'] = climbed
    return result


def _hp_events(state, row, command, before):
    """The recap's line for a change of hit points, and a fall or a rise."""
    if 'temp_hp' in command:
        _event(state, 'temp', row['name'], row['temp_hp'] or 0)
    elif 'hp' in command:
        _event(state, 'hp', row['name'], row['hp'])
    elif command['delta'] < 0:
        _event(state, 'harm', row['name'], -command['delta'])
    else:
        _event(state, 'heal', row['name'], (row['hp'] or 0) - (before['hp'] or 0))
    if row['defeated'] != before['defeated']:
        _event(state, 'defeated' if row['defeated'] else 'standing', row['name'])


def _stair(appearance, state, x, y):
    """The linked stair under a point on this floor (world/map_objects.py)."""
    from .map_objects import stair_under
    return stair_under(effective_appearance(appearance, state), x, y)


def _climb(folder, value, document, state, row, stair):
    """Take a token that stepped onto a stair to its partner on the other floor.

    The token leaves this floor's table and stands on the partner stair in
    the other floor's, with everything it carries (hit points, conditions,
    initiative). Its turn, if it had one, ends here. Answers what to tell
    the game master.
    """
    from .map_objects import floor_of
    appearance = documents.read_document(folder, document)['settings']['appearance']
    partner = next((item for item in appearance.get('objects') or [] if item.get('id') == stair['stair_to']), None)
    if partner is None: return None
    level = floor_of(partner, appearance)
    _, other_key, other = _map(folder, value, document, level)
    if len(other['tokens']) >= MAX_TOKENS:
        raise ValueError(f'The table on that floor already holds {MAX_TOKENS} tokens')
    state['tokens'] = [item for item in state['tokens'] if item['id'] != row['id']]
    if state['active'] == row['id']: state['active'] = None
    arrived = {**row, 'x': partner['x'], 'y': partner['y']}
    if any(item['id'] == arrived['id'] for item in other['tokens']): arrived['id'] = uuid4().hex
    other['tokens'].append(token(arrived))
    clean_map(other)
    value['maps'][other_key] = other
    return dict(token=row['name'], stair=stair['name'], floor=level)


#: How far apart a party gathered at a battle map's middle stands, in
#: percent of the map's width: about a square on a 20-square map.
PARTY_SPACING = 5.0


@documents.synchronized
def seat_party(identifier, campaign_id, document='composition'):
    """A new battle map's table (battle_ground.make_for_campaign): linked to
    the campaign it was made for, with that campaign's party tokens stood
    together at the map's middle, where the fight begins. Returns how many
    tokens were placed (none when the scene's world has no such campaign)."""
    available = context(identifier)
    campaign = next((row for row in available['campaigns'] if row['id'] == campaign_id), None)
    if campaign is None:
        return 0
    link = available['scene']['link']
    world = dict(id=link['world_id'], created_at=link['world_created_at'])
    folder = scenes.resolve(identifier)
    value = read_folder(folder)
    saved, key, state = _map(folder, value, document)
    state['campaign'], state['campaign_world'] = campaign['id'], dict(world)
    party = [row for row in campaign['tokens'] if row['kind'] == 'party'][:MAX_TOKENS]
    for index, row in enumerate(party):
        # One at the middle; more in a ring round it.
        angle = 2.0 * math.pi * index / max(1, len(party))
        reach = 0.0 if len(party) == 1 else PARTY_SPACING
        colour = row['color'] if re.fullmatch(r'#[0-9a-fA-F]{6}', str(row['color'])) else '#3a7bd5'
        name = str(row['name'] or 'Token')[:80]
        # A party the players see on the campaign map they see on its
        # battle map too; seated GM only, the players' window stayed black.
        seated = token(dict(name=name, label=name if row['visible'] else 'Token', kind='party',
                            visible=bool(row['visible']),
                            color=colour, source=(campaign['id'] + ':' + row['id'])[:240],
                            source_world=dict(world),
                            x=round(50.0 + reach * math.cos(angle), 4),
                            y=round(50.0 + reach * math.sin(angle), 4)))
        _snap(seated, saved['settings']['appearance']['scene'], state['snap'])
        state['tokens'].append(seated)
    value['maps'][key] = state
    value['revision'] += 1
    _write(folder, value)
    return len(party)


@documents.synchronized
def context(identifier):
    """GM-only context; identity-check the world before offering campaign data."""
    from . import scene_links, scene_hierarchy
    folder = scenes.resolve(identifier); item = scenes.metadata(folder)
    from . import scene_hotspots
    result = dict(scene=item, hierarchy=scene_hierarchy.read(identifier), campaigns=[], characters=[], creatures=[], link=scene_links.describe(item),
                  pins=scene_hotspots.read(identifier)['pins'], imported_notes=[])
    if item.get('atlas_vtt_source'):
        from .atlas_vtt_import import read as read_atlas
        result['imported_notes'] = read_atlas(folder)['notes']
    link = item.get('link')
    if link:
        try:
            world, manifest = scene_links.world(link['world_id'])
            if manifest.get('created_at') != link['world_created_at']: return result
            from .campaign import load_campaigns
            data = load_campaigns(str(world))
            result['campaigns'] = [dict(id=row['id'], name=row['name'], clock_label=row.get('clock_label', ''),
                tokens=[dict(id=t['id'], name=t['name'], kind=t['kind'], color=t.get('colour', '#3a7bd5'),
                             visible=t.get('player_visible', False)) for t in row['tokens']],
                known=row['revealed_feature_ids']) for row in data['campaigns']]
            result['characters'] = [{**row, 'path': 'codex/characters/' + row['id'].removeprefix('characters:') + '.md'} for row in data['characters']]
            from .bestiary import read as read_bestiary
            result['creatures'] = [dict(id=row['id'], name=row['name'], danger=row['danger'])
                                   for row in read_bestiary(str(world))['creatures']]
            from .token_composer import list_tokens as list_composed_tokens
            wid = link['world_id']
            result['composed_tokens'] = [
                dict(
                    id=tok['id'],
                    name=tok['name'],
                    subject_kind=tok['subject_kind'],
                    subject_key=tok['subject_key'],
                    image_url=f"/api/worlds/{wid}/export/token-png?id={tok['id']}&size=140",
                )
                for tok in list_composed_tokens(str(world)).get('tokens', [])
            ]
        except (OSError, ValueError): pass
    return result
