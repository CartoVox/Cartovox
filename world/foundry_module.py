"""An offline, system-independent Foundry module from saved author sources.

The importer uses Foundry's document API, rather than pretending JSON files
are LevelDB compendium packs. No world is changed when the module is enabled.
"""
from __future__ import annotations

import hashlib
import html
import io
import json
import math
from pathlib import Path
import re
import tempfile
import zipfile

from PIL import Image
from .pin_icons import clean_colour, clean_icon, svg_file as pin_svg
from .windows_safe import replace_file

#: An ordinary world with one region in it has about 4,000 places; the importer
#: writes them in batches.
MAX_ENTRIES = 20_000
MAX_MAPS = 200
MAX_BYTES = 256 * 1024 * 1024
SOURCES = ('city_plans', 'projection_sources', 'styles', 'codex')


class NotReady(ValueError):
    """A saved world is busy, incomplete or changed during capture."""


#: What the shared importer's menu and button say for each kind of module.
IMPORT_WORDS = {
    'world': ('Import CartoVox world', 'Import saved world'),
    'scene': ('Import CartoVox scene', 'Import scene'),
}


def importer_script(module_id: str, counts: str, subject: str = 'world') -> bytes:
    """The shared Foundry importer (assets/foundry/importer.js) for one module.

    ``counts`` is the sentence the import dialog opens with; ``subject`` is
    what the menu imports ('world' for the world and map modules, 'scene'
    for a one-scene module).
    """
    from .paths import resource_path
    title, action = IMPORT_WORDS[subject]
    return (Path(resource_path('assets/foundry/importer.js')).read_bytes()
            .replace(b'__CARTOVOX_MODULE_ID__', module_id.encode())
            .replace(b'__CARTOVOX_COUNTS__', counts.encode())
            .replace(b'__CARTOVOX_IMPORT_TITLE__', title.encode())
            .replace(b'__CARTOVOX_IMPORT_ACTION__', action.encode()))


def _ready(root, manifest):
    from .jobs import REGISTRY
    if not manifest.get('active_revision') or manifest.get('project_status', 'completed') != 'completed':
        raise NotReady('Complete and save the world before exporting to Foundry')
    if REGISTRY.status_snapshot(manifest.get('id') or root.name, '', 0).get('status') in ('running', 'queued'):
        raise NotReady('Wait for this world’s running job to finish before exporting to Foundry')


#: A sheet drawn sharper for one export and kept (world/upsample.py). It comes
#: from the sheet beside it, so another export making it is no change.
_SHARPER = re.compile(r'@[0-9]+x\.[a-z]+(?:\.cache\.json)?$')


def _stamp(root, names):
    result = []
    for name in names:
        path = root / name
        if path.is_symlink():
            raise ValueError('Foundry sources must stay inside their project')
        paths = sorted(path.rglob('*')) if path.is_dir() else [path]
        for item in paths:
            if item.is_symlink():
                raise ValueError('Foundry sources must not be symbolic links')
            if item.is_file() and not _SHARPER.search(item.name):
                info = item.stat()
                result.append((item.relative_to(root).as_posix(), info.st_size,
                               info.st_mtime_ns, info.st_ino))
    return result


def _read(root, relative):
    if Path(relative).is_absolute() or '..' in Path(relative).parts:
        raise ValueError('Foundry asset resolved outside its project')
    path = root / relative
    if not path.resolve().is_relative_to(root.resolve()):
        raise ValueError('Foundry asset resolved outside its project')
    current = path
    while current != root.parent:
        if current.is_symlink():
            raise ValueError('Foundry sources must not be symbolic links')
        current = current.parent
    if path.stat().st_size > MAX_BYTES:
        raise ValueError('One Foundry asset exceeds 256 MiB')
    return path.read_bytes()


def _json(root, relative, default):
    return json.loads(_read(root, relative)) if (root / relative).exists() else default


def _text(value):
    return html.escape(str(value or ''), quote=True)


def _world_stamp(root, owner=None):
    # ``owner`` is the body whose world.json holds the revision (a planet+ring
    # planet's own folder); the VTT exports stamp the world folder alone.
    owner = root if owner is None else owner
    from .regional_refinement_settings import CACHE_DIR
    from .storage import BACKUP_FILES, EXPORT_FILES
    # Publishing a sibling download can replace a root file during capture.
    # It supplies no module content. Keep checking every other saved source.
    outputs = BACKUP_FILES | EXPORT_FILES
    files = {path.name for path in root.iterdir()
             if path.is_file() and not path.name.startswith('.') and path.name not in outputs}
    names = tuple(sorted(set(SOURCES) | {CACHE_DIR} | files))
    if (root / 'maps/relief.png').is_file():
        names += ('maps',)
    return _stamp(root, names), _stamp(owner, ('world.json',)) if owner != root else None


#: Foundry's ownership level that lets a player read a journal.
OBSERVER = 2


def _journal(key, name, content):
    return dict(key=key, name=str(name), pages=[dict(name=str(name), type='text',
                text=dict(format=1, content=content))], ownership={'default': 0})


#: The name of a shared journal's GM-only page of secrets.
SECRETS_PAGE = 'Secrets (GM only)'


def _secrets_page(secrets):
    """A shared lore page's secrets as a page of its own that only the GM
    can open (page ownership 0 inside an observer journal)."""
    items = ''.join('<li>' + _text(line) + '</li>' for line in secrets)
    return dict(name=SECRETS_PAGE, type='text', text=dict(format=1, content='<ul>' + items + '</ul>'),
                ownership={'default': 0})


def _dossier_html(dossier):
    pieces = [f"<h1>{_text(dossier.get('name'))}</h1>"]
    if dossier.get('subtitle'):
        pieces.append('<p>' + _text(dossier['subtitle']) + '</p>')
    pronunciation = dossier.get('pronunciation') or {}
    if pronunciation.get('say'):
        pieces.append('<p>Said ' + _text(pronunciation['say']) +
                      ('; means ' + _text(pronunciation['gloss']) if pronunciation.get('gloss') else '') + '</p>')
    for section in dossier.get('sections') or []:
        if section.get('id') in ('books', 'imported', 'lore'):
            continue
        pieces.append(f"<h2>{_text(section.get('title'))}</h2>"
                      + ('<p>' + _text(section['status']) + '</p>' if section.get('status') else '') + '<dl>')
        for fact in section.get('facts') or []:
            pieces.append(f"<dt>{_text(fact.get('label'))}</dt><dd>{_text(fact.get('value'))}"
                          f" <small>({_text(fact.get('status'))})</small>"
                          + ('<p>' + _text(fact['note']) + '</p>' if fact.get('note') else '') + '</dd>')
        pieces.append('</dl>')
        for paragraph in section.get('paragraphs') or []:
            pieces.append('<p>' + _text(paragraph) + '</p>')
        for item in section.get('items') or []:
            if isinstance(item, dict):
                pieces.append('<p><strong>' + _text(item.get('title') or item.get('name')) +
                              '</strong> ' + _text(item.get('text') or item.get('description')) + '</p>')
            else:
                pieces.append('<p>' + _text(item) + '</p>')
    if dossier.get('seasons'):
        pieces.append('<h2>A year here</h2><ul>')
        for season in dossier['seasons']:
            # The local name: south of the equator "Midwinter" is high summer.
            local = season.get('local_label')
            label = str(season.get('label') or '')
            details = [label + (f' (local {local})' if local and local != label.lower() else '')]
            for key, unit in (('temperature_c', ' °C'), ('rain_mm', ' mm rain'), ('daylight_hours', ' h daylight')):
                if season.get(key) is not None:
                    details.append(str(season[key]) + unit)
            if season.get('wind_from'):
                details.append('wind from ' + str(season['wind_from']))
            details.extend(season.get('notes') or [])
            pieces.append('<li>' + _text(' · '.join(details)) + '</li>')
        pieces.append('</ul>')
    for sense, rows in (dossier.get('senses') or {}).items():
        pieces.append('<h2>' + _text(sense.capitalize()) + '</h2>')
        pieces.extend('<p>' + _text(row) + '</p>' for row in rows)
    for title, rows in (('Related', dossier.get('related') or []), ('Roads out', dossier.get('neighbours') or [])):
        if rows:
            pieces.append('<h2>' + title + '</h2><ul>')
            for row in rows:
                description = row.get('name') or row.get('id') or ''
                if row.get('distance_km') is not None:
                    description += f" — {row['distance_km']} km {row.get('bearing') or ''}"
                pieces.append('<li>' + _text(description) + '</li>')
            pieces.append('</ul>')
    pieces.extend('<p><em>' + _text(caveat) + '</em></p>' for caveat in dossier.get('caveats') or [])
    return ''.join(pieces)


def point(lat, lon, bounds, width, height, *, sheet=None):
    """Geographic position on a wrap-aware sheet; off-sheet points omitted."""
    if type(lat) not in (int, float) or type(lon) not in (int, float):
        return None
    if not math.isfinite(lat) or not math.isfinite(lon):
        return None
    south, north, west, east = bounds
    x = lon - west
    if sheet is None or sheet.wraps:
        x %= 360
    if sheet and sheet.wraps_y:
        lat = north - ((north - lat) % 180)
    span = east - west
    if not south <= lat <= north or not 0 <= x <= span:
        return None
    return (min(width - 1, x / span * width),
            min(height - 1, (north - lat) / (north - south) * height))


def _crop(data, bounds, sheet=None):
    """Resample at exact pixel-centre bounds, including the date line."""
    import numpy as np
    south, north, west, east = bounds
    with Image.open(io.BytesIO(data)) as image:
        image.load()
        array = np.asarray(image.convert('RGB'))
    width = min(1800, max(360, round(array.shape[1] * (east - west) / 360)))
    aspect = (north - south) / (east - west)
    if sheet:
        aspect *= 2 * sheet.height_km / sheet.width_km
    height = max(2, round(width * aspect))
    if width * height > 16_000_000:
        raise ValueError('This regional map is too tall for a Foundry sheet')
    lat = north - (np.arange(height) + .5) / height * (north - south)
    lon = west + (np.arange(width) + .5) / width * (east - west)
    rows = np.floor((90 - lat) / 180 * array.shape[0]).astype(int)
    cols = np.floor((lon + 180) / 360 * array.shape[1]).astype(int)
    rows = rows % array.shape[0] if sheet and sheet.wraps_y else rows.clip(0, array.shape[0] - 1)
    cols = cols.clip(0, array.shape[1] - 1) if sheet and not sheet.wraps else cols % array.shape[1]
    output = io.BytesIO()
    Image.fromarray(array[rows][:, cols]).save(output, format='PNG')
    return output.getvalue()


def region_source_path(world_dir, view):
    """Require geographic pixels, never a legacy printable plate fallback."""
    root = Path(world_dir).absolute()
    from .grid_for import is_flat
    if is_flat(root):
        from .regions import FLAT_VIEW_FILES
        if view not in FLAT_VIEW_FILES:
            raise ValueError('Choose a saved flat-world geographic view')
        return str(root / 'maps' / (FLAT_VIEW_FILES[view] + '.png'))
    if view in ('relief', 'biomes'):
        relative = 'projection_sources/' + ('01_relief.png' if view == 'relief' else '02_biomes.png')
        if not (root / relative).is_file():
            from .projection import render_saved_projection_source
            render_saved_projection_source(str(root), view)
    elif view == 'realms':
        relative = 'styles/style_realms.png'
        if not (root / relative).is_file():
            from .styles import render_saved_derived_style
            render_saved_derived_style(str(root), 'realms')
    else:
        raise ValueError('Choose a saved relief, biome or realm geographic source')
    return str(root / relative)


def region_image(world_dir, project, source_files=None):
    """One saved child view on its exact geographic sheet, without simulation."""
    from .regional_refinement import is_fresh, refinement_dir
    from .regional_art import ART_VIEWS, cache_name, render_parent
    root = Path(world_dir).absolute()
    view = project['view']
    if project.get('refinement'):
        if not is_fresh(str(root), project):
            raise NotReady(f"Refresh the saved refinement for {project['title']} before exporting")
        folder = Path(refinement_dir(str(root), project['id'], project['refinement'].get('input_digest', '')))
        if view in ART_VIEWS:
            picture = folder / cache_name(view)
            if picture.is_file() and picture.stat().st_size:
                return _read(root, picture.relative_to(root).as_posix())
            from .regional_refinement import _load_arrays
            from .regional_refinement_render import render_sheet
            try:
                arrays = _read(root, (folder / 'refinement.npz').relative_to(root).as_posix())
            except FileNotFoundError as error:
                raise NotReady(f"Open {project['title']} to restore its saved refinement before exporting") from error
            data = _load_arrays(str(folder), body=arrays)
            if data['input_digest'] != project['refinement'].get('input_digest', ''):
                raise NotReady(f"Refresh the saved refinement for {project['title']} before exporting")
            # Rendering from existing cells writes no cache during capture.
            from .nations import author_colours
            return render_sheet(data, project['bounds'], view, realm_colours=(
                author_colours(str(root)) if view == 'realms' else None))
        return _read(root, (folder / f'{view}.png').relative_to(root).as_posix())
    from .planar_grid import sheet_of
    sheet = sheet_of(root)
    if sheet:
        path = Path(region_source_path(root, view)).relative_to(root).as_posix()
        return _crop(_read(root, path), project['bounds'], sheet)
    if view in ART_VIEWS:
        return render_parent(str(root), project['bounds'], view)
    if view == 'precipitation':
        from .dynamic_maps import render_dynamic_map
        source = render_dynamic_map(str(root), 'precipitation', labels=False, graticule=False)
    else:
        path = (source_files or {}).get(view)
        if not path:
            path = Path(region_source_path(root, view)).relative_to(root).as_posix()
        source = _read(root, path)
    return _crop(source, project['bounds'])


def _calendars(world_dir, world_name, journals):
    """Each culture's calendar as a Simple Calendar import file, and a journal
    with its months and festivals (world/calendar_export.py)."""
    from .calendar_designer import list_calendars, world_calendar
    from .calendar_export import simple_calendar
    world_cal = world_calendar(world_dir)
    if not world_cal:
        return {}
    files = {}
    for design in list_calendars(world_dir)['calendars']:
        slug = ''.join(ch if ch.isalnum() else '-' for ch in str(design['id'])).strip('-') or 'calendar'
        files[f'calendars/{slug}.simple-calendar.json'] = json.dumps(
            simple_calendar(design, world_cal, world_name), ensure_ascii=False).encode()
        months = ''.join(f'<li>{_text(row["name"])}' + (f' <em>({_text(row["meaning"])})</em>' if row.get('meaning') else '')
                         + '</li>' for row in design['months'])
        feasts = ''.join(f'<li><strong>{_text(row.get("date") or "")}</strong> {_text(row["name"])}: '
                         f'{_text(row.get("notes") or row.get("meaning") or "")}</li>' for row in design['festivals'])
        weekdays = ', '.join(_text(row['name']) for row in design['weekdays'])
        journals.append(_journal('calendar:' + str(design['id']), str(design['name']),
                                 f'<h1>{_text(design["name"])}</h1><h2>Months</h2><ol>{months}</ol>'
                                 f'<h2>Weekdays</h2><p>{weekdays}</p><h2>Festivals</h2><ul>{feasts}</ul>'))
    return files


def build(world_dir):
    from .gazetteer import build_gazetteer_index, build_gazetteer_entry, bulk_world
    from .lore_scope import with_lore, catalog, split_secrets
    from .regional_projects import load_regional_projects
    from .ring_system import system_for_ring_dir
    from .regional_art import ART_VIEWS
    from .world_hotspots import read_file

    root = Path(world_dir).absolute()
    # Planet + ring saves one revision for the whole project. The planet
    # has its own name and assets, but its body manifest has no revision.
    member = system_for_ring_dir(str(root))
    owner = Path(member[0]) if member and member[2].get('role') == 'planet' else root
    _world_stamp(root, owner)
    _ready(owner, _json(owner, 'world.json', {}))
    from .planar_grid import sheet_of
    sheet = sheet_of(root)
    world_relief = 'maps/relief.png' if sheet else 'projection_sources/01_relief.png'
    if not sheet:
        # The whole map and every regional crop of it are cut from this one.
        from .vtt_exporters import world_picture
        world_relief = Path(world_picture(str(root))).relative_to(root).as_posix()
    # Prepare missing presentation caches before capture. Subsequent reads
    # remain coherent with the author's saved regional view selection.
    preliminary = load_regional_projects(str(root), decorate=False)
    if preliminary.get('skipped_records'):
        raise ValueError('Repair damaged regional project records before exporting to Foundry')
    source_files = {'relief': world_relief}
    for project in preliminary.get('projects') or []:
        view = project['view']
        if not project.get('refinement') and view != 'precipitation' and view not in ART_VIEWS and view not in source_files:
            source = region_source_path(root, view)
            if view == 'biomes' and not sheet:
                from .vtt_exporters import world_picture
                source = world_picture(str(root), view)
            source_files[view] = Path(source).relative_to(root).as_posix()
    before = _world_stamp(root, owner)
    manifest = _json(owner, 'world.json', {})
    _ready(owner, manifest)
    if owner != root:
        planet = _json(root, 'world.json', {})
        if planet.get('project_status') != 'completed':
            raise NotReady('Complete and save the world before exporting to Foundry')
        manifest['name'] = planet.get('name') or member[2]['name']
    identity = [manifest.get('id') or root.name, manifest.get('created_at')]
    module_id = 'cartovox-world-' + hashlib.sha256(json.dumps(identity).encode()).hexdigest()[:16]
    entries = with_lore(build_gazetteer_index(str(root)), str(root)).get('entries') or []
    if len(entries) > MAX_ENTRIES:
        raise ValueError(f'Foundry modules support up to {MAX_ENTRIES:,} gazetteer entries')
    name = manifest.get('name') or next((row['name'] for row in entries if row['kind'] == 'world'), root.name)
    journals, scenes, assets, warnings = [], [], {}, []
    authored = {row['id']: row for row in catalog(str(root), text=True)['entries']}
    with bulk_world(str(root)) as world:
        if world.scope is not None:
            # The ground under every place, read in one batch before the
            # dossiers ask for it one place at a time.
            from .cell_inspector import prefetch_ground
            prefetch_ground(world.scope, [(entry.get('lat'), entry.get('lon')) for entry in entries
                                          if entry['id'] not in authored])
        for entry in entries:
            if entry['id'] in authored:
                row = authored[entry['id']]
                # Export the complete accepted/written note, not the six-paragraph
                # gazetteer preview. Treat its source as text, never executable HTML.
                # A page shared with the players arrives open to them (an
                # observer journal) without its secret blocks; the secrets
                # follow as a second page only the GM can open.
                shared = row.get('players') is True
                public, secrets = split_secrets(row.get('text') or '') if shared else (row.get('text') or '', [])
                body = '<h1>' + _text(row['title']) + '</h1><p>' + _text(
                    row['category_label'] + ' · ' + row['scope']['label']) + '</p>'
                body += '<p>' + _text('Imported note' if row['source'] == 'imported' else 'Your note') + '</p>'
                body += '<pre style="white-space:pre-wrap">' + _text(public) + '</pre>'
                journals.append(_journal(entry['id'], entry['name'], body))
                if shared:
                    journals[-1]['ownership'] = {'default': OBSERVER}
                if secrets:
                    journals[-1]['pages'].append(_secrets_page(secrets))
                continue
            journals.append(_journal(entry['id'], entry['name'], _dossier_html(
                build_gazetteer_entry(str(root), entry['id'], world=world))))
    journal_keys = {row['key'] for row in journals}

    def note_texture(icon=None, colour=None):
        """A note's icon: the pin's own symbol (world/pin_icons.py) as an SVG
        in the module, or Foundry's book for a place without one."""
        icon = clean_icon(icon)
        if not icon:
            return {'src': 'icons/svg/book.svg'}
        colour = clean_colour(colour) or '#e57b6f'
        filename = f'icons/{icon}-{colour[1:]}.svg'
        assets[filename] = pin_svg(icon, colour)
        return {'src': f'modules/{module_id}/{filename}'}

    # A story pin is a place of power or landmark once the world is rebuilt;
    # its note wears the icon the author chose for the pin on the World map.
    pin_styles = {}
    for pin in _json(root, 'overrides.json', {}).get('custom_pois') or []:
        if isinstance(pin, dict) and clean_icon(pin.get('icon')):
            pin_styles.setdefault(str(pin.get('name') or '').strip().lower(), []).append(pin)

    def entry_texture(entry):
        for pin in pin_styles.get(str(entry.get('name') or '').strip().lower(), ()):
            try:
                near = (abs(float(pin['lat']) - float(entry['lat'])) <= 1.0 and
                        abs((float(pin['lon']) - float(entry['lon']) + 180.0) % 360.0 - 180.0) <= 1.0)
            except (KeyError, TypeError, ValueError):
                near = False
            if near:
                return note_texture(pin.get('icon'), pin.get('colour'))
        return note_texture()

    def add_map(key, title, data, bounds=None, scene=None):
        if len(scenes) >= MAX_MAPS:
            raise ValueError('Foundry modules support up to 200 maps')
        with Image.open(io.BytesIO(data)) as image:
            if image.width * image.height > 32_000_000:
                raise ValueError('Foundry map images support up to 32 million pixels')
            image.load()
            width, height = image.size
            if image.format != 'PNG':
                # City plans are kept as WebP; the module takes PNG, same pixels.
                converted = io.BytesIO()
                image.save(converted, 'PNG')
                data = converted.getvalue()
        filename = hashlib.sha256(key.encode()).hexdigest()[:20] + '.png'
        assets['maps/' + filename] = data
        if sum(map(len, assets.values())) > MAX_BYTES:
            raise ValueError('Foundry module exceeds 256 MiB; reduce the number of saved maps')
        document = dict(name=title, width=width, height=height, padding=0,
                        grid={'type': 0, 'size': 100, 'distance': 100, 'units': 'px'},
                        tokenVision=False, navigation=False, active=False,
                        ownership={'default': 0}, fog={'exploration': False})
        if scene:
            document.update(scene)
        elif bounds:
            document['grid'].update(distance=(bounds[3] - bounds[2]) / width * 100, units='degrees')
        document['_id'] = hashlib.sha256((module_id + ':' + key).encode()).hexdigest()[:16]
        document['background'] = {'src': f'modules/{module_id}/maps/{filename}'}
        document['notes'] = []
        scenes.append(dict(key=key, document=document, bounds=bounds))
        return scenes[-1]

    # Only uncaptained projection sheets have geographic pixels all the way
    # to their edges. Never place geographic pins on a decorated atlas plate.
    world_image = _read(root, world_relief)
    add_map('world', name, world_image, [-90, 90, -180, 180])['journal'] = 'world:world'
    regional = load_regional_projects(str(root), decorate=False)
    if regional.get('skipped_records'):
        raise ValueError('Repair damaged regional project records before exporting to Foundry')
    projects = regional.get('projects') or []
    if projects != preliminary.get('projects', []):
        raise NotReady('The saved regional maps changed during export. Retry with their latest saved views.')
    for project in projects:
        key = 'region:' + project['id']
        bounds = project['bounds']
        view = project['view']
        data = region_image(root, project, source_files)
        add_map(key, project['title'], data, bounds)['view'] = view
        journals.append(_journal(key, project['title'], '<p>' + _text(project.get('description')) + '</p>'))
        journal_keys.add(key)
        for pin in project['pins']:
            pin_key = key + ':pin:' + pin['id']
            journals.append(_journal(pin_key, pin['title'], '<p>' + _text(pin['summary']) + '</p>'))
            journal_keys.add(pin_key)
            document = scenes[-1]['document']
            pixel = point(pin['lat'], pin['lon'], bounds, document['width'], document['height'], sheet=sheet)
            if pixel:
                document['notes'].append(dict(key=pin_key, journal=pin_key, x=pixel[0], y=pixel[1],
                    text=pin['title'], texture=note_texture(pin.get('icon'), pin.get('colour')),
                    iconSize=32))
    for town in _json(root, 'city_plans/city_plans.json', {}).get('plans') or []:
        key = 'town:' + town['key']
        add_map(key, town['name'], _read(root, town['path']))
        journals.append(_journal(key, town['name'], '<p>' + _text(town.get('why')) +
                                 '</p><p>Saved town reference plan; gridless, without encounter walls.</p>'))
        journal_keys.add(key)

    # Saved linked encounter maps retain their own grid, authored geometry
    # and pins. Render only the saved composition; never run terrain or
    # refinement simulation as a side effect of an export.
    from . import map_documents, scene_projects
    from .scene_hotspots import read_folder
    from .vtt_export import foundry_scene, scene_features, scene_picture, scene_regions
    scene_stamps = []
    linked = scene_projects.listing(world_id=identity[0])['scenes']
    for item in linked:
        link = item['link']
        if link['world_created_at'] != manifest.get('created_at') or link['world_revision'] != manifest.get('active_revision'):
            raise NotReady(f"Reconnect the saved world link for {item['name']} before exporting")
        folder = scene_projects.resolve(item['id'])
        names = ('scene.json', 'hotspots.json', 'map_documents')
        stamp = _stamp(folder, names)
        settings = map_documents.read_document(folder, 'composition')['settings']
        # Its doors as the table last left them (world/tabletop.py).
        from .tabletop import table_doors
        appearance = table_doors(item['id'], settings['appearance'])
        geojson, extent, grid, lights = scene_features(appearance)
        columns = float(appearance['scene']['columns'])
        pixels = max(20, min(100, 2 * math.ceil(512 / columns)))
        document = foundry_scene(geojson, name=item['name'], grid=grid,
                                 pixels_per_grid=pixels, extent=extent, lights_m=lights,
                                 regions_m=scene_regions(appearance))
        original_unit_m = .3048 if document['grid']['units'] == 'ft' else 1.0
        target_unit_m = .3048 if appearance['scene']['unit'] == 'ft' else 1.0
        for lamp in document.get('lights') or []:
            for field in ('bright', 'dim'):
                lamp['config'][field] *= original_unit_m / target_unit_m
        document['grid'].update(distance=appearance['scene']['cell_size'], units=appearance['scene']['unit'])
        if appearance['scene']['grid'] != 'square':
            document['grid']['type'] = 0
            if appearance['scene']['grid'] == 'hex':
                warnings.append(f"{item['name']}: the drawn hex grid is retained; Foundry's interactive grid is disabled")
        # Exactly the scene's whole squares at its pixels a square, as its
        # walls are laid (world/vtt_export.py scene_picture).
        data = scene_picture(folder, settings, settings['appearance'], pixels)
        key = 'scene:' + item['id']
        exported = add_map(key, item['name'], data, scene=document)
        journals.append(_journal(key, item['name'], '<p>Saved encounter map from CartoVox.</p>'))
        journal_keys.add(key)
        for pin in read_folder(folder)['pins']:
            if pin['document'] != 'composition':
                warnings.append(f"{item['name']}: hotspot {pin['label']} belongs to another saved sheet")
                continue
            pin_key = key + ':hotspot:' + pin['id']
            destination = pin.get('destination') or pin.get('target') or pin.get('source_target') or {}
            journals.append(_journal(pin_key, pin['label'], '<p>CartoVox destination: ' +
                _text(destination.get('name') or destination.get('kind') or 'unavailable') + '</p>'))
            reference = pin.get('target') or pin.get('source_target')
            match = next((row for row in linked if reference and row['id'] == reference['id']
                          and row['created_at'] == reference['created_at']), None)
            if match:
                journals[-1]['sceneLinks'] = ['scene:' + match['id']]
            journal_keys.add(pin_key)
            exported['document']['notes'].append(dict(key=pin_key, journal=pin_key,
                x=min(document['width'] - 1, pin['x'] / 100 * document['width']),
                y=min(document['height'] - 1, pin['y'] / 100 * document['height']),
                text=pin['label'], texture={'src': 'icons/svg/book.svg'}, iconSize=32))
        scene_stamps.append((folder, names, stamp))

    # World and child-map pins use real latitude and longitude, and ordinary
    # gazetteer places are pins too. A hotspot's destination is recorded as
    # text; manuscripts and imported attachments are not copied into the ZIP.
    hotspots = read_file(str(root))['pins']
    for pin in hotspots:
        key = 'hotspot:' + pin['id']
        target = pin['target']
        summary = target.get('name') or target.get('title') or target.get('kind')
        journals.append(_journal(key, pin['label'], '<p>' + _text(pin.get('note')) +
                                 '</p><p>CartoVox destination: ' + _text(summary) +
                                 '. Open the original in CartoVox.</p>'))
        if target['kind'] in ('scene', 'view'):
            reference = target if target['kind'] == 'scene' else target['scene']
            match = next((row for row in linked if row['id'] == reference['id'] and
                          row['created_at'] == reference['created_at']), None)
            if match:
                journals[-1]['sceneLinks'] = ['scene:' + match['id']]
        journal_keys.add(key)
    for scene in scenes:
        if not scene['bounds']:
            continue
        document = scene['document']
        places = [(row['id'], row['name'], row.get('lat'), row.get('lon'),
                   entry_texture(row) if row.get('kind') == 'powers' else None) for row in entries]
        places += [('hotspot:' + row['id'], row['label'], row['lat'], row['lon'], None) for row in hotspots
                   if not row.get('map') or scene['key'] == 'region:' + row['map']]
        for key, label, lat, lon, texture in places:
            pixel = point(lat, lon, scene['bounds'], document['width'], document['height'], sheet=sheet)
            if pixel and key in journal_keys:
                document['notes'].append(dict(key=key, journal=key, x=pixel[0], y=pixel[1],
                    text=label, texture=texture or note_texture(), iconSize=32))
    journal_rows = {row['key']: row for row in journals}
    for scene in scenes:
        key = scene['key']
        journal = journal_rows.get(scene.get('journal') or key)
        if journal:
            journal.setdefault('sceneLinks', []).append(key)
        if key.startswith('town:'):
            place = journal_rows.get('cities:' + key.removeprefix('town:'))
            if place:
                place.setdefault('sceneLinks', []).append(key)
    from .roll_tables import read as read_roll_tables, foundry as foundry_roll_table
    roll_tables = [{'key': 'roll-table:' + row['id'], 'document': foundry_roll_table(row)}
                   for row in read_roll_tables(root)['tables']]
    calendars = _calendars(str(root), name, journals)
    for key, data in calendars.items():
        assets[key] = data
    from .token_composer import export_vtt_tokens
    bundled_tokens = export_vtt_tokens(str(root), size_px=140)
    for tok in bundled_tokens:
        assets[tok['filename']] = tok['bytes']
    after = _world_stamp(root, owner)
    current_linked = scene_projects.listing(world_id=identity[0])['scenes']
    if before != after or linked != current_linked or any(
            stamp != _stamp(folder, names) for folder, names, stamp in scene_stamps):
        raise NotReady('The saved world changed during export. Retry with the latest saved revision.')
    _ready(owner, manifest)
    content = dict(schema=1, module=module_id, name=name, journals=journals, scenes=scenes, rollTables=roll_tables,
                   warnings=warnings, source_revision=manifest.get('active_revision'))
    content['fingerprint'] = hashlib.sha256(json.dumps(content, sort_keys=True).encode()).hexdigest()
    assets['content.json'] = json.dumps(content, ensure_ascii=False, allow_nan=False).encode()
    assets['importer.js'] = importer_script(module_id,
        f"{len(scenes)} maps, {len(journals)} journals, {len(roll_tables)} roll tables and "
        f"{sum(len(row['document']['notes']) for row in scenes)} pins")
    assets['module.json'] = json.dumps(dict(id=module_id, title='CartoVox: ' + name,
        description='Saved maps, gazetteer and pins. Import from Module Settings as GM.',
        version='1.0.0', compatibility={'minimum': '13', 'maximum': '14'},
        authors=[{'name': 'CartoVox'}], esmodules=['importer.js'])).encode()
    assets['README.txt'] = (f'CartoVox: {name}\n\nExtract {module_id} into Foundry Data/modules/. '
        'Restart Foundry, enable this module in your game, then Configure Settings > Module Settings '
        '> Import CartoVox world. Only a GM can import. Enabling never imports automatically.\n\n'
        'Lore pages you shared with the players arrive open to them; their secrets follow on a second page, '
        '"Secrets (GM only)", that only the GM can open. Every other '
        'imported scene, journal and roll table is GM-only. Grant player access in Foundry when ready. '
        'Roll tables are editable story suggestions, not simulated events. Their weights and ranges match the author edition. '
        'Gazetteer story material, Your lore (including accepted imported note text) and hotspot notes may contain spoilers. Manuscripts, books and '
        'imported attachments are excluded. Hotspot destinations remain CartoVox references.\n\n'
        'Repeated import preserves existing documents and adds missing documents/pins after failure. '
        'Re-exporting the same world does not overwrite Foundry edits. For a replacement edition, '
        'delete the imported documents first, or use an independent world copy. Keep the module '
        'installed: its maps are backgrounds for the imported scenes.\n\n'
        'World/region/town reference maps are gridless (geographic maps in degrees, town images '
        'in pixels); linked encounter maps retain their saved '
        'grid, walls, doors, lights and units. Native journal links open included town and scene '
        'maps; other destinations remain CartoVox references. Only composition-sheet scene pins are included. '
        'Inspect content.json warnings for other saved-sheet pins. Foundry 13/14 API targets; native Foundry '
        'qualification is pending. No verified-version claim or remote manifest URL is supplied.\n'
        + ('\nCalendars: each culture\'s calendar is in calendars/ as a Simple Calendar Reborn import file '
           '(Simple Calendar > Configuration > Import), and as a journal listing its months and festivals.\n'
           if calendars else '')).encode()
    if sum(map(len, assets.values())) > MAX_BYTES:
        raise ValueError('Foundry module exceeds 256 MiB; reduce the number of saved maps')
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, 'w', zipfile.ZIP_DEFLATED) as archive:
        for relative, data in assets.items():
            archive.writestr(f'{module_id}/{relative}', data)
    return dict(zip=buffer.getvalue(), module=module_id, scenes=len(scenes),
                journals=len(journals), pins=sum(len(row['document']['notes']) for row in scenes))


def export(world_dir):
    """Unique, atomic derived artifact; concurrent responses never share files."""
    built = build(world_dir)
    root = Path(world_dir)
    directory = root / 'exports'
    if directory.is_symlink():
        raise ValueError('Exports must stay inside their world')
    directory.mkdir(exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(prefix='.foundry-', suffix='.tmp', dir=directory)
    import os
    target = Path(temporary).with_suffix('.zip')
    try:
        with os.fdopen(descriptor, 'wb') as stream:
            stream.write(built['zip'])
        replace_file(temporary, target)
    finally:
        Path(temporary).unlink(missing_ok=True)
    return str(target)
