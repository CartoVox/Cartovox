"""Explicit scene context, using saved world, regional-project and lore IDs."""
import math
import re

from .manifest import atomic_write_json, load_manifest
from .map_documents import DocumentConflict, synchronized


def clean(value):
    if value is None:
        return None
    if not isinstance(value, dict):
        raise ValueError('Invalid scene world link')
    result = {}
    for key, limit in [('world_id', 120), ('region_id', 80), ('feature_id', 120),
                       ('article_id', 160),
                       ('world_name', 120), ('region_name', 120), ('feature_name', 120),
                       ('article_name', 160), ('world_revision', 80)]:
        item = value.get(key, '')
        if not isinstance(item, str) or len(item) > limit or any(ord(c) < 32 for c in item):
            raise ValueError('Invalid scene link ' + key)
        # A Compendium article is newer than every other part of a link; a link
        # without one keeps the shape it was saved with.
        if key.startswith('article_') and not item:
            continue
        result[key] = item
    if not re.fullmatch(r'[A-Za-z0-9_-]{1,120}', result['world_id']):
        raise ValueError('Invalid linked world ID')
    created = value.get('world_created_at')
    if type(created) not in (int, float) or (type(created) is float and not math.isfinite(created)):
        raise ValueError('The linked world has no durable creation identity')
    result['world_created_at'] = created
    return result


def world(identifier):
    from . import scene_projects as scenes
    if not isinstance(identifier, str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,120}', identifier):
        raise ValueError('Choose a saved world')
    library = scenes.root().parent / 'worlds'
    folder = library / identifier
    if library.is_symlink() or folder.is_symlink() or not folder.is_dir():
        raise FileNotFoundError('Linked world is unavailable; restore it or choose another world')
    manifest = load_manifest(str(folder))
    if not manifest or not manifest.get('active_revision') or manifest.get('id') != identifier:
        raise ValueError('Choose a world with a committed revision')
    return folder, manifest


def targets(identifier=None):
    from . import scene_projects as scenes
    if not identifier:
        worlds = []
        for folder in sorted((scenes.root().parent / 'worlds').glob('*')):
            try:
                _, manifest = world(folder.name)
                worlds.append({'id': folder.name, 'name': manifest.get('name') or folder.name})
            except (OSError, ValueError):
                continue
        return {'worlds': worlds}
    from .regional_projects import load_regional_projects
    from .lore_map import build_lore_overlay
    from .gazetteer import build_gazetteer_index
    folder, manifest = world(identifier)
    # Compendium articles are every dossier the gazetteer knows -- realms, peoples,
    # tongues and the rest, mapped or not -- named with their kind, since a
    # realm and its capital often share a name.
    articles = [{'id': row['id'], 'name': f"{row['name']} · {row.get('kind_label') or row['kind']}"}
                for row in build_gazetteer_index(str(folder))['entries'] if row.get('kind') != 'world']
    return {'world': manifest,
            'regions': [{'id': row['id'], 'name': row['title']} for row in
                        load_regional_projects(str(folder), decorate=False)['projects']],
            'features': [{'id': row['id'], 'name': row['name']} for row in
                         build_lore_overlay(str(folder))['features']],
            'articles': sorted(articles, key=lambda row: row['name'].casefold())}


def choose(command):
    if not command.get('world_id'):
        if command.get('region_id') or command.get('feature_id') or command.get('article_id'):
            raise ValueError('Choose a world before linking a region, place or article')
        return None
    data = targets(command['world_id'])
    manifest = data['world']
    link = dict(world_id=manifest['id'], world_created_at=manifest['created_at'],
                world_revision=manifest['active_revision'], world_name=str(manifest.get('name') or '')[:120])
    for key, collection in [('region', 'regions'), ('feature', 'features'), ('article', 'articles')]:
        identifier = command.get(key + '_id') or ''
        row = next((row for row in data[collection] if row['id'] == identifier), None)
        if identifier and not row:
            raise ValueError(f'That {key} is no longer in the selected world; reload the choices')
        link[key + '_id'] = identifier
        link[key + '_name'] = row['name'][:160 if key == 'article' else 120] if row else ''
    return clean(link)


def describe(item):
    link = clean(item.get('link'))
    result = {'revision': item.get('link_revision', 0), 'link': link,
              'source_link': item.get('source_link'), 'status': 'unlinked', 'message': 'Independent scene'}
    if not link:
        if item.get('source_link'):
            result['message'] = 'Imported scene: choose a world to reconnect its saved context'
        return result
    result['status'] = 'missing'
    try:
        data = targets(link['world_id'])
        manifest = data['world']
        if manifest.get('created_at') != link['world_created_at']:
            result['message'] = 'The world identity changed. Choose the intended world to reconnect.'
            return result
        if manifest['active_revision'] != link['world_revision']:
            result.update(status='changed', message='The world revision changed. Review the region and place before reconnecting.')
            return result
        names = [manifest.get('name') or link['world_name']]
        for key, collection in [('region', 'regions'), ('feature', 'features'), ('article', 'articles')]:
            if link.get(key + '_id'):
                row = next((row for row in data[collection] if row['id'] == link[key + '_id']), None)
                if not row:
                    result['message'] = f'The linked {key} is missing. The saved reference has been kept.'
                    return result
                names.append(row['name'])
        result.update(status='linked', message=' → '.join(names))
    except (OSError, ValueError) as error:
        result['message'] = str(error)
    return result


@synchronized
def read(identifier):
    from . import scene_projects as scenes
    return describe(scenes.metadata(scenes.resolve(identifier)))


@synchronized
def save(identifier, command):
    from . import scene_projects as scenes
    folder = scenes.resolve(identifier)
    item = scenes.metadata(folder)
    revision = item.get('link_revision', 0)
    if type(command.get('revision')) is not int or command['revision'] != revision:
        raise DocumentConflict('The scene link changed in another window. Reload its saved link before editing.')
    item.update(link=choose(command), link_revision=revision + 1)
    item.pop('source_link', None)
    atomic_write_json(str(folder / 'scene.json'), item)
    # Linked by hand, a child keeps its own place; its children follow it.
    from .scene_inherit import own_place, propagate
    own_place(folder)
    propagate(folder)
    return describe(item)
