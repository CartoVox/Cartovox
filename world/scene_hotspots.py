"""Map-specific scene navigation pins with durable destination identity."""
import math
import re
from .manifest import atomic_write_json
from .map_documents import synchronized, DocumentConflict, read_document
from . import scene_hierarchy as hierarchy

MAX_BYTES = 65536
MAX_PINS = 100


def clean(value):
    if (not isinstance(value, dict) or set(value) != {'version', 'revision', 'pins'}
            or type(value['version']) is not int or value['version'] != 1
            or type(value['revision']) is not int or value['revision'] < 0
            or not isinstance(value['pins'], list) or len(value['pins']) > MAX_PINS):
        raise ValueError('Invalid scene hotspots; up to 100 pins are supported')
    seen = set()
    for pin in value['pins']:
        if (not isinstance(pin, dict) or set(pin) != {'id', 'document', 'label', 'x', 'y', 'target', 'source_target'}
                or not isinstance(pin['id'], str) or not re.fullmatch(r'[a-zA-Z0-9_-]{1,80}', pin['id'])
                or pin['id'] in seen or not isinstance(pin['document'], str)
                or not re.fullmatch(r'[a-zA-Z0-9_-]{1,80}', pin['document'])
                or not isinstance(pin['label'], str) or not pin['label'].strip() or len(pin['label']) > 80
                or any(ord(c) < 32 for c in pin['label'])
                or any(type(pin[k]) not in (int, float) or not math.isfinite(pin[k]) or not 0 <= pin[k] <= 100 for k in ('x', 'y'))):
            raise ValueError('Invalid scene hotspot label, identity or position')
        seen.add(pin['id'])
        for key in ('target', 'source_target'):
            hierarchy.clean(pin[key])
        if not pin['target'] and not pin['source_target']:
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
    return clean(json.loads(path.read_text()))


def write_folder(folder, value):
    import json
    clean(value)
    if len((json.dumps(value, ensure_ascii=False, indent=2)+'\n').encode()) > MAX_BYTES:
        raise ValueError('Scene hotspots exceed 64 KiB')
    atomic_write_json(str(folder / 'hotspots.json'), value)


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
    pins = []
    for pin in value['pins']:
        target = pin['target']; live = rows.get(target['id']) if target else None
        available = bool(live and live['created_at'] == target['created_at'] and live['id'] != identifier)
        pins.append({**pin, 'available': available})
    return {**value, 'pins': pins, 'choices': choices, 'choice_labels': labels}


def buildings(folder):
    # A scene made from a settlement has buildings to step inside.
    return {'buildings': (folder / 'settlement-source.json').is_file()}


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
    for pin in value['pins']:
        read_document(folder, pin['document'])
        target = pin['target']; live = rows.get(target['id']) if target else None
        if target and (not live or live['created_at'] != target['created_at'] or live['id'] == identifier):
            # Restoring a local undo snapshot may retain unavailable references.
            # Identity checks still keep these pins non-navigable.
            if target['id'] == identifier or (not command.get('undo') and old.get(pin['id'], {}).get('target') != target):
                raise ValueError('That hotspot destination is unavailable. Reload hotspots and choose a scene.')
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
