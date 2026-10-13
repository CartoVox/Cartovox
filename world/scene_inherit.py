"""A child scene lives in its parent's world unless it says otherwise.

The inside of a tavern is in the same town, on the same evening, under the
same lamps-lit dark as the street outside. So a child scene follows its
parent in three things until the author sets one of its own:

``place``
    The world link: world, regional map, place and Compendium article
    (``scene_links``).
``sun``
    The time of day and the season, which is what the scene's one sun is
    (``scene_sun``: whether it shines, where from and how high).
``lighting``
    How dark it is: whether the lighting is on, its darkness and its shade.
    Not the lamps -- a lamp stands somewhere on the parent's sheet, and means
    nothing on the child's.

What a child follows is kept in its ``scene.json`` as ``inherit``, and only
on scenes made as children since this was added: a scene without the key
follows nothing and is left exactly as it is. Following is by copying: when
the parent's link or a saved map changes, each child that follows it is
updated in turn (and its own children after it), so every reader of a child
-- its renders, its tabletop export, its players' view -- sees the values
it is actually drawn with. When the author changes one of these in the
child itself, the child stops following it; ticking it again takes the
parent's back.
"""
from .manifest import atomic_write_json
from .map_documents import DocumentConflict, list_documents, read_document, save_document, synchronized
from .scene_library_lock import synchronized as library_transaction

PARTS = ('place', 'sun', 'lighting')
#: What of the lighting a child takes: the dark, not the parent's lamps.
LIGHTING_KEYS = ('enabled', 'darkness', 'shade')
LINK_KEYS = ('link',)


def following(item):
    """The parts a scene follows, in their fixed order."""
    chosen = item.get('inherit')
    if not isinstance(chosen, list):
        return []
    return [part for part in PARTS if part in chosen]


def clean(value):
    if not isinstance(value, list) or len(set(value)) != len(value) or any(part not in PARTS for part in value):
        raise ValueError('A child scene follows its parent’s place, sun or lighting')
    return [part for part in PARTS if part in value]


def _parent(item):
    """The live parent of a scene's metadata, with its folder, or None."""
    from . import scene_projects as scenes
    from .scene_hierarchy import active_rows, parent_of
    parent = parent_of(item, active_rows()) if item.get('parent') else None
    if not parent:
        return None
    return parent, scenes.resolve(parent['id'])


def _looks(folder):
    """The sun and the lighting of a scene's main map."""
    appearance = read_document(folder, 'composition')['settings'].get('appearance') or {}
    return appearance.get('scene_sun'), appearance.get('lighting')


def _dark(lighting):
    return {key: lighting[key] for key in LIGHTING_KEYS if key in lighting} if isinstance(lighting, dict) else None


def appearance_from(parent_folder, parts=PARTS):
    """What a new child's first map takes from its parent's main map."""
    sun, lighting = _looks(parent_folder)
    result = {}
    if 'sun' in parts and sun is not None:
        result['scene_sun'] = dict(sun)
    if 'lighting' in parts and lighting is not None:
        result['lighting'] = {**_dark(lighting), 'lights': []}
    return result


def start(item, parent_folder):
    """A new child scene follows everything, starting with its parent's place."""
    from . import scene_projects as scenes
    item['inherit'] = list(PARTS)
    parent = scenes.metadata(parent_folder)
    if parent.get('link'):
        item.update(link=dict(parent['link']), link_revision=1)


def _apply_maps(folder, parts, sun, lighting):
    """Give every saved map of a scene the parent's sun and dark; True if any changed."""
    changed = False
    for row in list_documents(folder)['documents']:
        current = read_document(folder, row['id'])
        settings = dict(current['settings'])
        appearance = dict(settings.get('appearance') or {})
        before = (appearance.get('scene_sun'), _dark(appearance.get('lighting')))
        if 'sun' in parts and sun is not None:
            appearance['scene_sun'] = dict(sun)
        if 'lighting' in parts and lighting is not None:
            appearance['lighting'] = {**(appearance.get('lighting') or {}), **_dark(lighting)}
        if (appearance.get('scene_sun'), _dark(appearance.get('lighting'))) == before:
            continue
        settings['appearance'] = appearance
        save_document(folder, {'id': row['id'], 'revision': current['revision'], 'name': current['name'],
                               'settings': settings})
        changed = True
    return changed


def follow(folder, parts=None):
    """Bring a child up to its parent in what it follows; True if anything changed."""
    from . import scene_projects as scenes
    item = scenes.metadata(folder)
    parts = following(item) if parts is None else parts
    found = _parent({**item, 'id': folder.name})
    if not parts or not found:
        return False
    parent, parent_folder = found
    changed = False
    if 'place' in parts and parent.get('link') != item.get('link'):
        if parent.get('link'):
            item.update(link=dict(parent['link']), link_revision=item.get('link_revision', 0) + 1)
        else:
            item.pop('link', None)
            item['link_revision'] = item.get('link_revision', 0) + 1
        atomic_write_json(str(folder / 'scene.json'), item)
        changed = True
    if 'sun' in parts or 'lighting' in parts:
        sun, lighting = _looks(parent_folder)
        changed = _apply_maps(folder, parts, sun, lighting) or changed
    return changed


def propagate(folder, depth=0):
    """After a scene changed, update each child that follows it, and theirs."""
    from . import scene_projects as scenes
    from .scene_hierarchy import MAX_DEPTH, active_rows, parent_of
    if depth >= MAX_DEPTH:
        return
    rows = active_rows()
    me = rows.get(folder.name)
    if not me:
        return
    for row in rows.values():
        if following(row) and parent_of(row, rows) == me:
            child = scenes.resolve(row['id'])
            follow(child)
            propagate(child, depth + 1)


def _part(appearance, part):
    """A followed part of an appearance, in the form a saved map keeps it,
    so a sun saved before a field was added reads the same as one after."""
    if not isinstance(appearance, dict):
        return None
    try:
        if part == 'sun':
            from .scene_height import clean as clean_sun
            return clean_sun(appearance.get('scene_sun'))
        from .map_lighting import clean as clean_lighting
        return _dark(clean_lighting(appearance.get('lighting')))
    except (TypeError, ValueError):
        return None


@library_transaction
def settle(folder, document):
    """A scene's map was saved: a sun or dark the author set here that is not
    its parent's means it no longer follows that; then its children follow it.

    Only a change the save itself made is the author's: a part the map had
    before this save (or a new map, which had nothing) and that differs from
    the parent's is out of date, not set by hand. A new map is given the
    parent's values; an older one keeps following and takes them the next
    time the parent changes. Comparing with the parent alone let any save of
    a map that had fallen behind -- a new map, a copy, one a failed update
    missed -- silently end following. Returns True when the saved map was
    brought up to the parent here, so the caller can hand back the new
    version."""
    from . import scene_projects as scenes
    item = scenes.metadata(folder)
    parts = following(item)
    found = _parent({**item, 'id': folder.name}) if parts else None
    refreshed = False
    if found and ('sun' in parts or 'lighting' in parts):
        sun, lighting = _looks(found[1])
        parent = {'sun': sun, 'lighting': lighting}
        current = read_document(folder, document)
        appearance = current['settings'].get('appearance') or {}
        previous = None
        if current['revision'] > 1:
            try:
                previous = read_document(folder, document, current['revision'] - 1)['settings'].get('appearance')
            except ValueError:
                previous = None                      # its history was pruned
        stale = []
        kept = []
        for part in parts:
            if part == 'place' or parent[part] is None:
                kept.append(part)
                continue
            saved, theirs = _part(appearance, part), _part({'scene_sun': sun, 'lighting': lighting}, part)
            if saved == theirs:
                kept.append(part)
            elif previous is not None and saved != _part(previous, part):
                continue                              # the author set it here
            else:
                kept.append(part)
                stale.append(part)
        if kept != parts:
            item['inherit'] = kept
            atomic_write_json(str(folder / 'scene.json'), item)
        if stale and previous is None:
            refreshed = _apply_maps(folder, stale, sun, lighting)
    propagate(folder)
    return refreshed


def own_place(folder):
    """The author linked this scene themselves: it keeps its own place."""
    from . import scene_projects as scenes
    item = scenes.metadata(folder)
    if 'place' in following(item):
        item['inherit'] = [part for part in following(item) if part != 'place']
        atomic_write_json(str(folder / 'scene.json'), item)


def describe(item):
    """What the scene navigation panel shows about following."""
    found = _parent(item) if item.get('parent') else None
    return {'inherit': following(item), 'can_inherit': bool(found)}


@library_transaction
@synchronized
def save(identifier, command):
    """Choose what a child follows; anything newly followed is taken now."""
    from . import scene_projects as scenes
    from .scene_hierarchy import describe as hierarchy, active_rows
    folder = scenes.resolve(identifier)
    item = {**scenes.metadata(folder), 'id': identifier}
    revision = item.get('parent_revision', 0)
    if type(command.get('revision')) is not int or command['revision'] != revision:
        raise DocumentConflict('The parent changed in another window. Refresh scene navigation before editing.')
    if not _parent(item):
        raise ValueError('Only a scene inside another one can follow it')
    chosen = clean(command.get('inherit'))
    added = [part for part in chosen if part not in following(item)]
    item.update(inherit=chosen, parent_revision=revision + 1)
    atomic_write_json(str(folder / 'scene.json'), item)
    follow(folder, added)
    propagate(folder)
    item = {**scenes.metadata(folder), 'id': identifier}
    return {**hierarchy(item, active_rows()), **describe(item)}
