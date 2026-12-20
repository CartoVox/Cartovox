"""Independent local scenes: no terrain archive, seed or simulated world."""
import base64
import io
import json
import math
from pathlib import Path
import re
import shutil
import tempfile
import time
from uuid import uuid4
import zipfile

from .paths import data_root
from .manifest import atomic_write_json
from . import map_documents as documents
from .scene_library_lock import current_root, synchronized as library_transaction
from .windows_safe import rename_path

FORMAT = 'atlas-scene-project'
LAYERS = ('scene', 'objects', 'lighting', 'scene_grid', 'captions')
#: What a standalone scene may also show: the map furniture a flat scene
#: carries (world/render_studio.py LOCAL_SCENE_LAYERS), off until chosen.
ALLOWED_LAYERS = (*LAYERS, 'scene_relief', 'compass', 'scale_bar', 'cartouche', 'border')
MAX_ARCHIVE = 1024 * 1024 * 1024
MAX_FILES = 10000
BACKUP_OVERHEAD = 768 * 1024 * 1024  # Retained 512 MiB Atlas ZIP, base64, notes and source metadata.


def root():
    folder = current_root() or Path(data_root()) / 'scenes'
    if folder.is_symlink():
        raise ValueError('Scene projects must stay inside their library')
    return folder


def resolve(identifier, *, trashed=False):
    if not isinstance(identifier, str) or not re.fullmatch(r'scene_[0-9a-f]{32}', identifier):
        raise ValueError('Invalid scene project ID')
    parent = root() / '.trash' if trashed else root()
    folder = parent / identifier
    if parent.is_symlink() or root().is_symlink() or folder.is_symlink():
        raise ValueError('Scene projects must stay inside their library')
    if not folder.is_dir():
        raise FileNotFoundError('Scene project not found')
    return folder


def metadata(folder):
    path = folder / 'scene.json'
    if path.is_symlink() or path.stat().st_size > 4096:
        raise ValueError('Invalid scene project metadata')
    value = json.loads(path.read_text(encoding='utf-8'))
    if (not isinstance(value, dict) or value.get('format') != FORMAT or value.get('version') != 1
            or not isinstance(value.get('name'), str) or not 1 <= len(value['name']) <= 80
            or not value['name'].strip() or any(ord(c) < 32 for c in value['name'])
            or type(value.get('created_at')) not in (int, float)
            or (type(value['created_at']) is float and not math.isfinite(value['created_at']))):
        raise ValueError('Damaged or unsupported scene project')
    from .scene_links import clean
    from .scene_hierarchy import clean as clean_parent
    if type(value.get('parent_revision', 0)) is not int or value.get('parent_revision', 0) < 0:
        raise ValueError('Invalid parent scene revision')
    for key in ('parent', 'source_parent'):
        if value.get(key) is not None:
            value[key] = clean_parent(value[key])
    if type(value.get('link_revision', 0)) is not int or value.get('link_revision', 0) < 0:
        raise ValueError('Invalid scene link revision')
    for key in ('link', 'source_link'):
        if value.get(key) is not None:
            value[key] = clean(value[key])
    if value.get('city') is not None:
        value['city'] = clean_city(value['city'])
    return value


def require_local(settings):
    appearance = settings.get('appearance') if isinstance(settings, dict) else None
    scene = appearance.get('scene') if isinstance(appearance, dict) else None
    if (not isinstance(scene, dict) or scene.get('space') != 'local'
            or not isinstance(settings.get('layers'), list) or not settings['layers']
            or any(layer not in ALLOWED_LAYERS for layer in settings['layers'])):
        raise ValueError('Standalone scenes require Local scene units and scene paper, grid, objects or captions. Import a scene recipe or create a scene layout.')


@library_transaction
def require_capacity():
    from .scene_tree import recover
    recover(root())
    from .world_scene_import import recover as recover_world
    recover_world(root())
    if len(list(root().glob('scene_*'))) >= 100:
        raise ValueError('The scene library holds up to 100 projects. Move an unused scene to trash first.')


@library_transaction
@documents.synchronized
def saved_state(folder):
    """When the scene's map was last saved, and which version that is, so
    the library can date a card and draw its thumbnail of that version."""
    from .map_documents import saved_version
    try:
        version = saved_version(folder, 'composition')
    except (OSError, ValueError, TypeError, KeyError):
        return {}
    result = {'modified_at': version['saved_at'], 'map_revision': version['revision']}
    from .tabletop import FILENAME
    try:
        result['table_saved_at'] = (folder / FILENAME).stat().st_mtime
    except OSError:
        pass
    return result


def listing(world_id=None, region_id=None, feature_id=None, article_id=None):
    from .scene_tree import recover
    from .world_scene_import import PREFIX, recover as recover_world
    # Recovery takes the library's write lock, which waits behind any save
    # of any document; a read that took it whenever it listed scenes failed
    # as "busy" beside a long Compendium save. Only an interrupted import
    # leaves a staging folder behind, so only then is there anything to
    # recover (one that is running now holds the lock and is not ours).
    folder = root()
    if folder.is_dir() and any(folder.glob('.tree-import-*')):
        recover(folder)
    if folder.is_dir() and any(folder.glob(PREFIX + '*')):
        recover_world(folder)
    result = {'scenes': [], 'trash': [], 'damaged': []}
    for category, parent in (('scenes', root()), ('trash', root() / '.trash')):
        for folder in sorted(parent.glob('scene_*')):
            try:
                resolve(folder.name, trashed=category == 'trash')
                item = metadata(folder)
                if any(value and (item.get('link') or {}).get(key) != value for key, value in
                       [('world_id', world_id), ('region_id', region_id), ('feature_id', feature_id),
                        ('article_id', article_id)]):
                    continue
                result[category].append({**item, 'id': folder.name})
            except (OSError, ValueError, TypeError):
                result['damaged'].append(folder.name)
    return result


def clean_city(value):
    """A scene's city: the city document it shows and the view of it.

    ``{viewport: {centre: [x, y], mpp}}`` for a world's city: the city of
    the place the scene is linked to, so a rebuild that renumbers the town,
    or a backup brought into another library, moves both at once
    (world/name_continuity.py, the scene link). ``{city_id, viewport}`` for
    a blank city. The view is in the city's frame metres (x east, y south of
    the town) at metres per screen pixel.
    """
    from .city_document import CITY_ID
    if not isinstance(value, dict) or set(value) - {'city_id', 'viewport'}:
        raise ValueError('A scene city names its saved city, or its place by the link, and a view')
    out = {}
    if value.get('city_id') is not None:
        if not (isinstance(value['city_id'], str) and CITY_ID.fullmatch(value['city_id'])):
            raise ValueError('Invalid city id for the scene')
        out['city_id'] = value['city_id']
    view = value.get('viewport')
    if view is not None:
        view = view if isinstance(view, dict) else {}
        centre, mpp = view.get('centre'), view.get('mpp')
        if not (isinstance(centre, list) and len(centre) == 2
                and all(type(v) in (int, float) and math.isfinite(v) and abs(v) <= 100_000 for v in centre)
                and type(mpp) in (int, float) and math.isfinite(mpp) and 0.005 <= mpp <= 1000):
            raise ValueError('A scene city view is a centre in metres and metres per pixel')
        out['viewport'] = {'centre': [round(float(v), 2) for v in centre], 'mpp': round(float(mpp), 4)}
    return out


@library_transaction
@documents.synchronized
def create(name, canvas='square', parent_id='', *, settlement_source=None, image=None, request_id=None, link=None,
           atlas_source=None, imported_appearance=None, grid=None, table=None, city=None,
           imported_map=False):
    """A new scene. ``table`` is a region world's campaign table
    (world/region_table.py): its picture as the reference filling the sheet,
    and its grid as the scene's, in miles or kilometres. ``city`` makes it
    a scene of a city document (:func:`clean_city`): it references the city
    and a view of it, and embeds nothing of it."""
    from .map_scene import clean
    if not isinstance(name, str) or not name.strip() or len(name) > 80 or any(ord(c) < 32 for c in name):
        raise ValueError('Give the scene a name of 1–80 printable characters')
    source = None
    reference = None
    chosen_link = None
    scale = {}
    if link is not None:
        from .scene_links import choose
        chosen_link = choose(link)
    city = clean_city(city) if city is not None else None
    if city is not None and not city.get('city_id') and not (chosen_link or {}).get('feature_id'):
        raise ValueError("A world city's scene is linked to its place")
    if image is not None and settlement_source is None:
        from .scene_image_import import background
        reference, canvas = background(name, image)
    if settlement_source is not None:
        from . import settlement_source as interchange
        from .map_reference import clean as clean_reference, DEFAULT
        from .map_scene import fitted_scale
        source = interchange.clean(settlement_source)
        if parent_id or canvas != 'square' or not isinstance(request_id, str) or not re.fullmatch(r'[0-9a-f]{32}', request_id):
            raise ValueError('Settlement imports need a square canvas and a valid request identity')
        # The sheet is the plan's own ground, so the tabletop's ruler and area
        # read a 1,200 m town as 3,937 ft, not as the 200 ft battle map a
        # blank scene starts as. The picture fills the sheet but for the part
        # of one cell that the whole-foot scale rounds up.
        plan_m = interchange.sheet_metres(source)
        scale, sheet_m = fitted_scale(plan_m)
        reference = clean_reference({**DEFAULT, 'name': name, 'data': image, 'width': 2048, 'height': 2048, 'opacity': 1, 'export': True,
                                     'width_percent': 100 * plan_m / sheet_m})
        digest = interchange.fingerprint(name, source, image)
        existing = root() / ('scene_' + request_id)
        if existing.exists():
            previous = metadata(resolve(existing.name))
            if previous.get('settlement_fingerprint') != digest:
                raise ValueError('This import request already saved different content')
            return previous
    if table is not None:
        from .map_reference import clean as clean_reference
        if image is not None or settlement_source is not None or atlas_source is not None or parent_id:
            raise ValueError('A campaign table is a scene of its own')
        reference = clean_reference(table['reference'])
        scale = {key: table['scene'][key] for key in ('grid', 'columns', 'cell_size', 'unit', 'opacity', 'color')}
    if grid is not None and not reference:
        # A blank scene sized in its own units: a 60 ft chamber on a 5 ft
        # grid is twelve columns of five feet (map_scene.clean checks them).
        if not isinstance(grid, dict) or set(grid) - {'columns', 'cell_size', 'unit'}:
            raise ValueError('Give a scene grid as columns, distance per cell and unit')
        from .map_scene import DRAWN_MIN_COLUMNS
        if isinstance(grid.get('columns'), (int, float)) and grid['columns'] < DRAWN_MIN_COLUMNS:
            raise ValueError(f'A drawn scene has at least {DRAWN_MIN_COLUMNS} columns')
        scale = dict(grid)
    scene = clean({'canvas': canvas, 'space': 'local', **({'grid': 'none'} if reference and table is None else {}), **scale})
    require_capacity()
    root().mkdir(parents=True, exist_ok=True)
    identifier = 'scene_' + (request_id if source else uuid4().hex)
    if source and (root() / '.trash' / identifier).exists():
        raise ValueError('This import was moved to trash. Restore it from the scene library.')
    staged = Path(tempfile.mkdtemp(prefix='.create-', dir=root()))
    try:
        item = dict(format=FORMAT, version=1, id=identifier, name=name.strip(), created_at=time.time())
        from .scene_hierarchy import attach_new
        attach_new(item, parent_id)
        inherited = {}
        if item.get('parent') and not source:
            # A child scene starts in its parent's world, time and dark.
            from . import scene_inherit
            parent_folder = resolve(item['parent']['id'])
            scene_inherit.start(item, parent_folder)
            inherited = scene_inherit.appearance_from(parent_folder)
        if chosen_link:
            item.update(link=chosen_link, link_revision=1)
        if city:
            item['city'] = city
        if (reference and not source) or (imported_map and imported_appearance):
            # imported_map: an imported battle map (world/uvtt_import.py)
            # brings its own picture in ``imported_appearance``.
            item['imported_map'] = True
        if atlas_source is not None:
            if not imported_appearance or parent_id or settlement_source is not None:
                raise ValueError('Atlas collections create independent scenes')
            from .atlas_vtt_import import FILENAME
            item.update(atlas_vtt_source=True, imported_map=True)
            atomic_write_json(str(staged / FILENAME), atlas_source)
        if source:
            item.update(settlement_source=True, settlement_fingerprint=digest)
            context = source['geojson']['metadata'].get('cartovox_generator', {}).get('recipe', {}).get('worldContext', {}).get('source', {})
            if context.get('world_id') and context.get('world_created_at') is not None:
                from .scene_links import choose
                try:
                    # Linked to its place too, so the town's "Linked scenes"
                    # on the map lists the plan made from it. A place the map
                    # does not draw (a minor town) leaves the world link.
                    try:
                        link = choose({'world_id': context['world_id'],
                                       'feature_id': str(context.get('settlement_id') or '')})
                    except ValueError:
                        link = choose({'world_id': context['world_id']})
                    if link and link['world_created_at'] == context['world_created_at']:
                        item.update(link=link, link_revision=1)
                except (OSError, ValueError, KeyError):
                    # Cross-installation imports keep the complete source snapshot;
                    # they must not bind to an unrelated world with a reused id.
                    pass
            atomic_write_json(str(staged / 'settlement-source.json'), source)
        atomic_write_json(str(staged / 'scene.json'), item)
        appearance = imported_appearance or {'scene': scene, **inherited, **({'reference': reference} if reference else {})}
        if source:
            from .looks import apply_scene_look
            apply_scene_look(appearance, source)
        documents.save_document(staged, dict(id='composition', revision=0, name=name.strip(), settings={
            'base': 'full', 'resolution': '1k', 'layers': list(LAYERS), 'appearance': appearance}))
        if atlas_source is not None:
            # The retained collection and editable map must fit one portable
            # scene backup before the import becomes visible in the library.
            export_folder(staged)
        rename_path(staged, root() / identifier)
    except Exception:
        shutil.rmtree(staged, ignore_errors=True)
        raise
    return item


@library_transaction
@documents.synchronized
def move(identifier, *, restore=False):
    from .document_lock import document_lock
    # Membership ownership also drains direct map-document saves before a
    # directory move. Neither side can recreate a half-saved former location.
    with document_lock(resolve(identifier, trashed=restore)):
        return _move(identifier, restore=restore)


def _move(identifier, *, restore=False):
    folder = resolve(identifier, trashed=restore)
    if restore:
        require_capacity()
        from .scene_hierarchy import active_rows, validate_forest
        validate_forest({**active_rows(), identifier: {**metadata(folder), 'id': identifier}})
    destination = root() / identifier if restore else root() / '.trash' / identifier
    if destination.parent.is_symlink():
        raise ValueError('Scene trash must stay inside its library')
    destination.parent.mkdir(parents=True, exist_ok=True)
    if destination.exists():
        raise ValueError('A scene with this identity already exists')
    rename_path(folder, destination)


@library_transaction
@documents.synchronized
def export_backup(identifier):
    return export_folder(resolve(identifier))


def export_folder(folder):
    return _export_folder(folder)


@documents.synchronized
def _export_folder(world_dir):
    # The directory parameter activates namespace→project snapshot ordering
    # even when a caller uses this lower-level helper outside export_backup.
    folder = Path(world_dir)
    if folder.is_symlink() or (folder / 'map_documents').is_symlink():
        raise ValueError('Scene folders must not be symbolic links')
    metadata(folder)
    from . import scene_hotspots
    scene_hotspots.read_folder(folder)
    output = io.BytesIO()
    paths = [folder / 'scene.json', *sorted((folder / 'map_documents').iterdir())]
    if (folder / 'hotspots.json').exists():
        paths.append(folder / 'hotspots.json')
    from . import scene_views
    if (folder / scene_views.FILENAME).exists():
        scene_views.read_folder(folder)
        paths.append(folder / scene_views.FILENAME)
    from . import tabletop
    if (folder / tabletop.FILENAME).exists():
        tabletop.read_folder(folder)
        paths.append(folder / tabletop.FILENAME)
    from . import room_key
    if (folder / room_key.FILENAME).exists():
        room_key.read_folder(folder)
        paths.append(folder / room_key.FILENAME)
    from .settlement_source import read as read_settlement
    settlement = read_settlement(folder)
    if bool(metadata(folder).get('settlement_source')) != (settlement is not None):
        raise ValueError('Scene is missing its settlement source')
    if settlement is not None:
        paths.append(folder / 'settlement-source.json')
    from .cave_scenes import read as read_cave
    cave = read_cave(folder)
    if bool(metadata(folder).get('cave_source')) != (cave is not None):
        raise ValueError('Scene is missing its cave source')
    if cave is not None:
        paths.append(folder / 'cave-source.json')
    from .site_builder import read as read_site, FILENAME as SITE_SOURCE
    if read_site(folder) is not None:
        paths.append(folder / SITE_SOURCE)
    from .atlas_vtt_import import read as read_atlas, FILENAME as ATLAS_SOURCE
    atlas = read_atlas(folder)
    if bool(metadata(folder).get('atlas_vtt_source')) != (atlas is not None):
        raise ValueError('Scene is missing its Atlas VTT source')
    if atlas is not None:
        paths.append(folder / ATLAS_SOURCE)
    paths = [p for p in paths if not p.name.startswith('.tmp-')]
    if len(paths) > MAX_FILES:
        raise ValueError('This scene has too many history assets for one backup')
    if sum(path.stat().st_size for path in paths) > documents.MAX_STORE_BYTES + BACKUP_OVERHEAD:
        raise ValueError('This scene exceeds the supported backup size')
    with zipfile.ZipFile(output, 'w', zipfile.ZIP_DEFLATED) as archive:
        for path in paths:
            if path.is_symlink() or not path.is_file():
                raise ValueError('The scene contains an unsupported asset')
            archive.write(path, path.relative_to(folder).as_posix())
    if output.tell() > MAX_ARCHIVE:
        raise ValueError('Scene backups support up to 1 GiB compressed. Export individual recipes for larger projects.')
    return output.getvalue()


@library_transaction(directory='destination_root')
@documents.synchronized
def import_backup(encoded, *, destination_root=None, world_rebind=None, nested=False,
                  elsewhere=None):
    destination_root = Path(destination_root) if destination_root is not None else root()
    from .scene_tree import recover
    from .world_scene_import import recover as recover_world
    recover(destination_root)
    recover_world(destination_root)
    if destination_root.is_symlink() or len(list(destination_root.glob('scene_*'))) >= 100:
        raise ValueError('The scene library is unavailable or already holds 100 projects')
    if not isinstance(encoded, str) or len(encoded) > MAX_ARCHIVE * 4 // 3 + 4:
        raise ValueError('Scene backups must be at most 1 GiB')
    data = base64.b64decode(encoded, validate=True)
    if len(data) > MAX_ARCHIVE:
        raise ValueError('Scene backups must be at most 1 GiB')
    destination_root.mkdir(parents=True, exist_ok=True)
    staged = Path(tempfile.mkdtemp(prefix='.import-', dir=destination_root))
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            items = archive.infolist()
            names = [item.filename for item in items]
            if (len(items) > MAX_FILES or len(names) != len(set(names))
                    or sum(item.file_size for item in items) > documents.MAX_STORE_BYTES + BACKUP_OVERHEAD):
                raise ValueError('Scene backup exceeds its supported contents')
            for item in items:
                name = item.filename
                valid = name in ('scene.json', 'hotspots.json', 'views.json', 'tabletop.json', 'room_key.json', 'settlement-source.json', 'cave-source.json', 'atlas-vtt-source.json', 'site-source.json') or re.fullmatch(r'map_documents/(?:map-[a-zA-Z0-9_-]{1,80}\.json|snapshot-[0-9a-f]{64}\.json|(?:art|document|original)-[0-9a-f]{64}\.png)', name)
                if not valid or (item.external_attr >> 16) & 0o170000 == 0o120000:
                    raise ValueError('Scene backup contains an unsafe path or link')
                target = staged / name
                target.parent.mkdir(parents=True, exist_ok=True)
                with archive.open(item) as source, target.open('wb') as destination:
                    shutil.copyfileobj(source, destination, 1024*1024)
        item = metadata(staged)
        from .settlement_source import read as read_settlement
        source = read_settlement(staged)
        if bool(item.get('settlement_source')) != (source is not None):
            raise ValueError('Scene backup is missing its settlement source')
        from .cave_scenes import read as read_cave
        if bool(item.get('cave_source')) != (read_cave(staged) is not None):
            raise ValueError('Scene backup is missing its cave source')
        from .site_builder import read as read_site
        read_site(staged)
        from .atlas_vtt_import import read as read_atlas
        if bool(item.get('atlas_vtt_source')) != (read_atlas(staged) is not None):
            raise ValueError('Scene backup is missing its Atlas VTT source')
        index = documents.list_documents(staged)
        if (index['damaged'] or not any(row['id'] == 'composition' for row in index['documents'])
                or len(index['documents']) > documents.MAX_DOCUMENTS):
            raise ValueError('Scene backup has missing or damaged documents')
        for row in index['documents']:
            doc = documents.read_document(staged, row['id'])
            for revision in doc['history']:
                require_local(documents.read_document(staged, row['id'], revision['revision'])['settings'])
        from . import scene_hotspots
        for pin in scene_hotspots.read_folder(staged)['pins']:
            documents.read_document(staged, pin['document'])
        scene_hotspots.detach(staged)
        from . import scene_views
        scene_views.read_folder(staged)
        from . import tabletop
        table = tabletop.read_folder(staged)
        from . import room_key
        room_key.read_folder(staged)
        item.update(id='scene_' + uuid4().hex, name=(item['name'][:69] + ' (Imported)'))
        if item.get('link') and elsewhere is not None and world_rebind:
            # ``elsewhere``: a world backup carries this scene, linked to
            # another world, because it sits under one of its own. It is linked
            # to that world again when the library holds it (the refreshed
            # link), else it keeps the link as its original context.
            if elsewhere:
                item['link'] = elsewhere
            else:
                item['source_link'] = item.pop('link')
        elif item.get('link'):
            if world_rebind:
                source_id, manifest = world_rebind
                if item['link']['world_id'] != source_id or item['link']['world_created_at'] != manifest.get('created_at'):
                    raise ValueError('The embedded scene belongs to a different world')
                item['link'].update(world_id=manifest['id'], world_name=str(manifest.get('name') or '')[:120])
            else:
                item['source_link'] = item.pop('link')
        elif world_rebind and not nested:
            # ``nested``: a world backup vouches that this unlinked scene sits
            # under one of its linked scenes, and travels with it unlinked.
            raise ValueError('The embedded scene has no world link')
        if item.get('parent'):
            item['source_parent'] = item.pop('parent')
        item['parent_revision'] = 0
        item['link_revision'] = 0
        def table_scope(scope):
            # A linked-world backup vouches for its exact source identity.
            # Independent scene copies do not bind to a similarly named world.
            if not scope or not world_rebind: return None
            source_id, manifest = world_rebind
            if scope['id'] == source_id and scope['created_at'] == manifest.get('created_at'):
                return dict(id=manifest['id'], created_at=manifest['created_at'])
            link = item.get('link') or {}
            return scope if scope['id'] == link.get('world_id') and scope['created_at'] == link.get('world_created_at') else None
        for state in table['maps'].values():
            state['campaign_world'] = table_scope(state['campaign_world'])
            if not state['campaign_world']: state['campaign'] = ''
            for row in state['tokens']:
                row['source_world'] = table_scope(row['source_world'])
                if not row['source_world']: row['source'] = ''
        if (staged / tabletop.FILENAME).exists():
            tabletop._write(staged, table)
        atomic_write_json(str(staged / 'scene.json'), item)
        rename_path(staged, destination_root / item['id'])
        return item
    except Exception:
        shutil.rmtree(staged, ignore_errors=True)
        raise
