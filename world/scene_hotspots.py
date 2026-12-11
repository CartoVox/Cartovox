"""Map-specific scene navigation pins with durable destination identity."""
import math
import re
from .manifest import atomic_write_json
from .map_documents import synchronized, DocumentConflict, read_document
from . import scene_hierarchy as hierarchy

MAX_BYTES = 65536
MAX_PINS = 100
#: A game master's note is shown only in Scene Studio; short enough to keep 100 pins in one small file.
MAX_NOTE = 400


#: What a pin opens besides a scene: a saved viewpoint (of this scene, or of
#: the scene in ``target``), a Compendium page or a file kept with the Compendium (a
#: PDF of the old campaign notes) of the world the scene is linked to.
DESTINATIONS = ('view', 'article', 'attachment')
_WORLD = re.compile(r'[A-Za-z0-9_-]{1,120}')
#: Where the Compendium keeps files that came with imported notes.
_ATTACHMENT = re.compile(r'codex/Imported lore/[A-Za-z0-9_-]{1,80}/attachments/[^/\\\x00-\x1f]{1,180}')


def _printable(value, limit):
    return isinstance(value, str) and value.strip() and len(value) <= limit and not any(ord(c) < 32 for c in value)


def clean_destination(value):
    """A pin's ``destination``, when it opens something other than a scene."""
    if not isinstance(value, dict) or value.get('kind') not in DESTINATIONS:
        raise ValueError('A hotspot opens a scene, a viewpoint, a Compendium page or a file')
    kind = value['kind']
    if kind == 'view':
        if (set(value) != {'kind', 'view', 'name'} or not isinstance(value['view'], str)
                or not re.fullmatch(r'[a-zA-Z0-9_-]{1,80}', value['view']) or not _printable(value['name'], 80)):
            raise ValueError('A viewpoint destination needs its viewpoint and name')
        return value
    if set(value) != {'kind', 'world_id', 'path', 'name'} or not isinstance(value['world_id'], str) \
            or not _WORLD.fullmatch(value['world_id']) or not _printable(value['name'], 200) \
            or not isinstance(value['path'], str) or len(value['path']) > 400 or '..' in value['path'].split('/'):
        raise ValueError('A Compendium destination needs its world, page and name')
    if kind == 'attachment' and not _ATTACHMENT.fullmatch(value['path']):
        raise ValueError('A file destination is one kept with the Compendium')
    if kind == 'article' and (not value['path'].endswith('.md') or value['path'].startswith('/')):
        raise ValueError('A Compendium destination is a page in the Compendium')
    return value


def clean(value):
    if (not isinstance(value, dict) or set(value) != {'version', 'revision', 'pins'}
            or type(value['version']) is not int or value['version'] != 1
            or type(value['revision']) is not int or value['revision'] < 0
            or not isinstance(value['pins'], list) or len(value['pins']) > MAX_PINS):
        raise ValueError('Invalid scene hotspots; up to 100 pins are supported')
    seen = set()
    for pin in value['pins']:
        keys = {'id', 'document', 'label', 'x', 'y', 'target', 'source_target'}
        if (not isinstance(pin, dict) or not set(pin) <= keys | {'destination', 'note'}
                or not {'id', 'document', 'label', 'x', 'y', 'target', 'source_target'} <= set(pin)
                or not isinstance(pin['id'], str) or not re.fullmatch(r'[a-zA-Z0-9_-]{1,80}', pin['id'])
                or pin['id'] in seen or not isinstance(pin['document'], str)
                or not re.fullmatch(r'[a-zA-Z0-9_-]{1,80}', pin['document'])
                or not isinstance(pin['label'], str) or not pin['label'].strip() or len(pin['label']) > 80
                or any(ord(c) < 32 for c in pin['label'])
                or any(type(pin[k]) not in (int, float) or not 0 <= pin[k] <= 100 or not math.isfinite(pin[k]) for k in ('x', 'y'))):
            raise ValueError('Invalid scene hotspot label, identity or position')
        if 'note' in pin and (not isinstance(pin['note'], str) or len(pin['note']) > MAX_NOTE
                or any(ord(c) < 32 and c not in '\n\t' for c in pin['note'])):
            raise ValueError('A scene hotspot note is text up to {count} characters'.format(count=MAX_NOTE))
        seen.add(pin['id'])
        for key in ('target', 'source_target'):
            hierarchy.clean(pin[key])
        if 'destination' in pin:
            clean_destination(pin['destination'])
            if pin['destination']['kind'] != 'view' and (pin['target'] or pin['source_target']):
                raise ValueError('A hotspot opens a page or a file, or a scene, not both')
        elif not pin['target'] and not pin['source_target']:
            raise ValueError('A hotspot needs a destination or original destination')
    return value


def read_folder(folder):
    import json
    path = folder / 'hotspots.json'
    if path.is_symlink():
        raise ValueError('Hotspots must not be symbolic links')
    if not path.exists():
        return dict(version=1, revision=0, pins=[])
    if path.stat().st_size > MAX_BYTES:
        raise ValueError('Scene hotspots exceed 64 KiB')
    return clean(json.loads(path.read_text(encoding='utf-8')))


def write_folder(folder, value):
    import json
    clean(value)
    if len((json.dumps(value, ensure_ascii=False, indent=2)+'\n').encode()) > MAX_BYTES:
        raise ValueError('Scene hotspots exceed 64 KiB')
    atomic_write_json(str(folder / 'hotspots.json'), value)


def _codex(world_id, folder=None):
    """The Compendium pages and kept files of a saved world, by path."""
    from pathlib import Path
    from .scene_links import world
    if folder is None:
        try:
            folder, _ = world(world_id)
        except (OSError, ValueError):
            return None, [], []
    folder = Path(folder)
    from .world_hotspots import _articles
    articles = [{'kind': 'article', 'world_id': world_id, 'path': row['path'], 'name': row['title']}
                for row in _articles(str(folder))]
    files = []
    try:
        from . import lore_import
        active = lore_import.safe_folder(folder, lore_import.ACTIVE)
        for path in sorted(active.iterdir()) if active.is_dir() else []:
            if not re.fullmatch(r'lore-[a-f0-9]{32}', path.name):
                continue
            batch_folder = lore_import.batch_folder(folder, path.name)
            report = lore_import.report_at(batch_folder)
            for row in lore_import.attachment_list(batch_folder, report):
                if row.get('exists'):
                    files.append({'kind': 'attachment', 'world_id': world_id, 'path': row['path'],
                                  'name': row['name']})
    except (OSError, ValueError, KeyError, TypeError):
        pass
    files.sort(key=lambda row: (row['name'].casefold(), row['path']))
    return folder, articles, files


def _viewpoints(rows, identifier):
    """Every saved viewpoint: this scene's first, then each other scene's."""
    from . import scene_projects as scenes
    from .scene_views import read_folder
    found = []
    for row in sorted(rows.values(), key=lambda row: (row['id'] != identifier, row['name'].casefold(), row['id'])):
        try:
            views = read_folder(scenes.resolve(row['id']))['viewpoints']
        except (OSError, ValueError):
            continue
        for view in views:
            found.append({'kind': 'view', 'view': view['id'], 'name': view['name'],
                          'scene': None if row['id'] == identifier else hierarchy.reference(row)})
    return found


def _reachable(pin, identifier, rows, codex):
    """Whether a pin's destination is still there to open."""
    destination = pin.get('destination')
    target = pin['target']
    if target:
        live = rows.get(target['id'])
        if not (live and live['created_at'] == target['created_at'] and live['id'] != identifier):
            return False
    if not destination:
        return bool(target)
    if destination['kind'] == 'view':
        from . import scene_projects as scenes
        from .scene_views import viewpoint
        try:
            return viewpoint(scenes.resolve(target['id'] if target else identifier), destination['view']) is not None
        except (OSError, ValueError):
            return False
    rows_of = codex(destination['world_id'])
    return any(row['path'] == destination['path'] for row in rows_of[1 if destination['kind'] == 'article' else 2])


def describe(identifier, value):
    rows = hierarchy.active_rows()
    choices = [hierarchy.reference(row) for row in rows.values() if row['id'] != identifier]
    choices.sort(key=lambda row: (row['name'].casefold(), row['id']))
    labels = {}; used = {}
    for choice in choices:
        label = choice['name']
        if sum(row['name'].casefold() == label.casefold() for row in choices) > 1:
            ancestors = []; cursor = rows[choice['id']]; seen = {cursor['id']}
            while (cursor := hierarchy.parent_of(cursor, rows)) and cursor['id'] not in seen:
                seen.add(cursor['id']); ancestors.append(cursor['name'])
            label = ' → '.join([*reversed(ancestors), label])
        used[label] = used.get(label, 0) + 1
        labels[choice['id']] = label + (f' ({used[label]})' if used[label] > 1 else '')
    cache = {}

    def codex(world_id):
        if world_id not in cache:
            cache[world_id] = _codex(world_id)
        return cache[world_id]
    pins = [{**pin, 'available': _reachable(pin, identifier, rows, codex)} for pin in value['pins']]
    # Pages and files come from the world this scene is set in.
    from . import scene_projects as scenes
    link = scenes.metadata(scenes.resolve(identifier)).get('link') or {}
    _, articles, files = codex(link['world_id']) if link.get('world_id') else (None, [], [])
    return {**value, 'pins': pins, 'choices': choices, 'choice_labels': labels,
            'destinations': {'view': _viewpoints(rows, identifier), 'article': articles, 'attachment': files}}


def buildings(folder):
    # A scene made from a settlement has buildings to step inside, and so has
    # any map with a building drawn on it (scene_interiors.buildings).
    if (folder / 'settlement-source.json').is_file():
        return {'buildings': True}
    from .map_documents import list_documents
    from .scene_interiors import buildings as drawn
    for row in list_documents(folder)['documents']:
        try:
            if drawn(read_document(folder, row['id'])['settings'].get('appearance') or {}):
                return {'buildings': True}
        except (OSError, ValueError, KeyError, TypeError):
            continue
    return {'buildings': False}


@synchronized
def read(identifier):
    from . import scene_projects as scenes
    folder = scenes.resolve(identifier); scenes.metadata(folder)
    return describe(identifier, read_folder(folder)) | buildings(folder)


@synchronized
def save(identifier, command):
    from . import scene_projects as scenes
    folder = scenes.resolve(identifier); scenes.metadata(folder)
    before = read_folder(folder)
    if type(command.get('revision')) is not int or command['revision'] != before['revision']:
        raise DocumentConflict('Hotspots changed in another window. Reload hotspots before editing.')
    value = clean(dict(version=1, revision=before['revision']+1, pins=command.get('pins')))
    if type(command.get('undo', False)) is not bool:
        raise ValueError('Invalid hotspot undo operation')
    rows = hierarchy.active_rows(); old = {pin['id']: pin for pin in before['pins']}
    cache = {}

    def codex(world_id):
        if world_id not in cache:
            cache[world_id] = _codex(world_id)
        return cache[world_id]
    for pin in value['pins']:
        read_document(folder, pin['document'])
        target = pin['target']; live = rows.get(target['id']) if target else None
        if target and (not live or live['created_at'] != target['created_at'] or live['id'] == identifier):
            # Restoring a local undo snapshot may retain unavailable references.
            # Identity checks still keep these pins non-navigable.
            if target['id'] == identifier or (not command.get('undo') and old.get(pin['id'], {}).get('target') != target):
                raise ValueError('That hotspot destination is unavailable. Reload hotspots and choose a scene.')
        # A new viewpoint, page or file must be there; one that has gone may stay.
        if pin.get('destination') and not command.get('undo') \
                and (old.get(pin['id'], {}).get('destination'), old.get(pin['id'], {}).get('target')) \
                != (pin['destination'], target) and not _reachable(pin, identifier, rows, codex):
            raise ValueError('That hotspot destination is unavailable. Reload hotspots and choose again.')
    write_folder(folder, value)
    return describe(identifier, value) | buildings(folder)


def detach(folder):
    value = read_folder(folder)
    if not value['pins']:
        return
    for pin in value['pins']:
        if pin['target']:
            pin['source_target'] = pin['target']; pin['target'] = None
    value['revision'] = 0
    write_folder(folder, value)


def rebind(folder, originals, imported, original_pins):
    value = read_folder(folder)
    live_targets = {pin['id']: pin['target'] for pin in original_pins}
    for pin in value['pins']:
        source = live_targets.get(pin['id'])
        original = originals.get(source['id']) if source else None
        if original and original['created_at'] == source['created_at']:
            pin['target'] = hierarchy.reference(imported[source['id']]); pin['source_target'] = None
    if value['pins']:
        write_folder(folder, value)
