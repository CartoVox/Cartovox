"""Single-parent scene navigation with durable identity and bounded depth."""
import math
import re
from .manifest import atomic_write_json
from .map_documents import DocumentConflict, synchronized
from .scene_library_lock import synchronized as library_transaction

MAX_DEPTH = 8


def clean(value):
    if value is None:
        return None
    if not isinstance(value, dict) or set(value) != {'id', 'name', 'created_at'}:
        raise ValueError('Invalid parent scene reference')
    if not isinstance(value['id'], str) or not re.fullmatch(r'scene_[0-9a-f]{32}', value['id']):
        raise ValueError('Invalid parent scene identity')
    if (not isinstance(value['name'], str) or not 1 <= len(value['name']) <= 80
            or any(ord(c) < 32 for c in value['name'])):
        raise ValueError('Invalid parent scene name')
    if type(value['created_at']) not in (int, float) or (
            type(value['created_at']) is float and not math.isfinite(value['created_at'])):
        raise ValueError('Invalid parent scene creation identity')
    return dict(value)


def reference(item):
    return clean({key: item[key] for key in ('id', 'name', 'created_at')})


def parent_of(item, rows):
    ref = item.get('parent')
    parent = rows.get(ref['id']) if ref else None
    return parent if parent and parent.get('created_at') == ref['created_at'] else None


def validate_forest(rows):
    """Validate the proposed active graph, including all descendants of a move."""
    for item in rows.values():
        seen = set()
        while item:
            if item['id'] in seen:
                raise ValueError('A scene cannot contain itself or one of its ancestors')
            seen.add(item['id'])
            if len(seen) > MAX_DEPTH:
                raise ValueError(f'Scene hierarchies support up to {MAX_DEPTH} levels')
            item = parent_of(item, rows)


def active_rows():
    from . import scene_projects as scenes
    return {row['id']: row for row in scenes.listing()['scenes']}


def choose(identifier, rows):
    if not isinstance(identifier, str):
        raise ValueError('Choose a parent scene or None')
    if not identifier:
        return None
    if identifier not in rows:
        raise ValueError('That parent scene is unavailable. Refresh scene navigation.')
    return reference(rows[identifier])


def attach_new(item, parent_id):
    rows = active_rows()
    item.update(parent=choose(parent_id, rows), parent_revision=0)
    validate_forest({**rows, item['id']: item})


def describe(item, rows):
    ancestors, seen, cursor = [], {item['id']}, item
    message = 'Top-level scene'
    while cursor.get('parent'):
        parent = parent_of(cursor, rows)
        if not parent:
            message = 'A parent scene is unavailable. Its reference is kept; restore it or choose another parent.'
            break
        if parent['id'] in seen or len(seen) >= MAX_DEPTH:
            message = 'The saved hierarchy needs repair. Choose None or another parent.'
            break
        ancestors.append(reference(parent)); seen.add(parent['id']); cursor = parent
    else:
        if ancestors:
            message = 'Inside ' + ancestors[0]['name']
        elif item.get('source_parent'):
            message = 'Imported scene: choose a parent to reconnect its original scene context.'
    candidates = []
    for candidate in sorted(rows.values(), key=lambda row: (row['name'].casefold(), row['id'])):
        proposal = {**item, 'parent': reference(candidate)}
        try:
            validate_forest({**rows, item['id']: proposal})
        except ValueError:
            continue
        candidates.append(reference(candidate))
    children = [reference(row) for row in rows.values() if parent_of(row, rows) == item]
    children.sort(key=lambda row: (row['name'].casefold(), row['id']))
    return dict(revision=item.get('parent_revision', 0), parent=item.get('parent'),
                source_parent=item.get('source_parent'), ancestors=list(reversed(ancestors)),
                children=children, choices=candidates, message=message, max_depth=MAX_DEPTH)


@library_transaction
@synchronized
def read(identifier):
    from . import scene_projects as scenes
    from .scene_inherit import describe as following
    item = {**scenes.metadata(scenes.resolve(identifier)), 'id': identifier}
    return {**describe(item, active_rows()), **following(item)}


@library_transaction
@synchronized
def save(identifier, command):
    from . import scene_projects as scenes
    folder = scenes.resolve(identifier)
    item = {**scenes.metadata(folder), 'id': identifier}
    revision = item.get('parent_revision', 0)
    if type(command.get('revision')) is not int or command['revision'] != revision:
        raise DocumentConflict('The parent changed in another window. Refresh scene navigation before editing.')
    rows = active_rows()
    item.update(parent=choose(command.get('parent_id', ''), rows), parent_revision=revision+1)
    item.pop('source_parent', None)
    validate_forest({**rows, identifier: item})
    atomic_write_json(str(folder / 'scene.json'), item)
    # A scene that follows its parent follows its new one.
    from .scene_inherit import describe as following, follow, propagate
    if follow(folder):
        propagate(folder)
    item = {**scenes.metadata(folder), 'id': identifier}
    return {**describe(item, active_rows()), **following(item)}
