"""Portable saved hexcrawl/child-map bundles, without invented occlusion walls."""
from __future__ import annotations

import base64
import csv
from copy import copy
import hashlib
import io
import json
import math
import os
from pathlib import Path
import tempfile
import zipfile

from PIL import Image

from .foundry_module import (_dossier_html, _journal, _json, _ready, importer_script,
                             _text, _world_stamp as _base_stamp, _stamp, NotReady, point, region_image, region_source_path)
from .regional_art import ART_VIEWS
from .windows_safe import replace_file

MAX_PIXELS = 32_000_000
MAX_BYTES = 64 * 1024 * 1024
MAX_NOTES = 20_000
HEX_NOTE_TARGET = 2000
MAX_MAP_PINS = 128
MAX_LONG_SIDE = 8192
#: Foundry's CONST.GRID_TYPES for each hexcrawl grid (SQUARE, HEXODDR, HEXODDQ).
FOUNDRY_GRID_TYPES = {'square': 1, 'pointy': 2, 'flat': 4}


def _world_stamp(root):
    return (_base_stamp(root), _stamp(root, ('plates', 'handbooks', 'writing', 'history_states')))


def uvtt(image, width, height, density, metadata):
    """UVTT has square-resolution fields; hex calibration lives beside them."""
    return dict(format=.3, resolution=dict(map_origin=dict(x=0, y=0),
        map_size=dict(x=width / density, y=height / density), pixels_per_grid=density),
        image=base64.b64encode(image).decode('ascii'), line_of_sight=[], objects_line_of_sight=[],
        portals=[], lights=[], environment=dict(baked_lighting=True, ambient_light='ffffffff'),
        cartovox=metadata)


def _unnamed(dossier, secrets):
    """The dossier without a fact, story item or link that names one of ``secrets``."""
    if not secrets:
        return dossier

    def names(value):
        if isinstance(value, dict):
            return any(names(item) for item in value.values())
        if isinstance(value, (list, tuple)):
            return any(names(item) for item in value)
        return isinstance(value, str) and any(name in value for name in secrets)

    sections = [{**section, **{key: [row for row in section[key] if not names(row)]
                               for key in ('facts', 'items', 'paragraphs') if section.get(key)}}
                for section in dossier.get('sections') or []]
    return {**dossier, 'sections': sections,
            **{key: [row for row in dossier[key] if not names(row)]
               for key in ('related', 'neighbours') if dossier.get(key)},
            **({'senses': {sense: [row for row in rows if not names(row)]
                           for sense, rows in dossier['senses'].items()}} if dossier.get('senses') else {})}


def _reference(root, project, *, players=False):
    from .gazetteer import build_gazetteer_index, build_gazetteer_entry, bulk_world
    from .world_hotspots import read_file
    from .hex_map import PLAYERS_COPY, revealed_to_players, shown_to_players
    revealed = revealed_to_players(str(root)) if players else ((), ())
    powers = _json(root, 'world_summary.json', {}).get('places_of_power') or []
    from .planar_grid import sheet_of
    sheet = sheet_of(root)
    data = region_image(root, project)
    with Image.open(io.BytesIO(data)) as image:
        width, height = image.size
    journals, pins = [], []
    entries = build_gazetteer_index(str(root)).get('entries', [])
    power_positions = {row['id']: row for row in entries if row.get('kind') == 'powers'}

    def power_visible(index, power):
        fid = f'P{index + 1}'
        position = power_positions.get('powers:' + fid, power)
        return (shown_to_players('wonders', fid, position.get('lat'), position.get('lon'), revealed)
                or shown_to_players('wonders', power.get('id') or f'power_{index + 1}',
                                    position.get('lat'), position.get('lon'), revealed))

    hidden = set()
    if players:
        # Gazetteer ids are powers:P1; campaigns also reveal the summary's
        # power_1 (or its saved id), and GeoJSON positions.
        for row in entries:
            if row.get('kind') == 'powers':
                index = int(row['id'].split(':', 1)[-1][1:]) - 1
                if not power_visible(index, powers[index] if 0 <= index < len(powers) else {}):
                    hidden.add(row['id'])
    # As the player vault does: a line naming a place players have not been
    # shown gives it away, wherever in a dossier it is.
    secrets = {str(row.get('name') or '') for row in entries if row['id'] in hidden}
    secrets = {name for name in secrets if len(name) >= 3}

    with bulk_world(str(root)) as world:
        sea_world = world
        if players:
            # Sea facts and realm geography list nearby powers. Filter their
            # structured source, and keep original P indices elsewhere.
            world = copy(world)
            world.summary = {**world.summary, 'realm_geography': {
                fid: {**geo, 'powers': [name for name in geo.get('powers') or [] if str(name) not in secrets]}
                if isinstance(geo, dict) and geo.get('powers') else geo
                for fid, geo in (world.summary.get('realm_geography') or {}).items()}}
            sea_world = copy(world)
            sea_world.summary = {**world.summary, 'places_of_power': [power
                for index, power in enumerate(powers)
                if isinstance(power, dict) and power_visible(index, power)]}
        for row in entries:
            if row.get('lat') is None or row.get('lon') is None:
                continue
            if row['id'] in hidden:
                continue
            pixel = point(row['lat'], row['lon'], project['bounds'], width, height, sheet=sheet)
            if pixel:
                journals.append(_journal(row['id'], row['name'], _dossier_html(_unnamed(
                    build_gazetteer_entry(str(root), row['id'],
                        world=sea_world if row.get('kind') in ('waters', 'oceans') else world), secrets))))
                pins.append(dict(key=row['id'], journal=row['id'], text=row['name'], x=pixel[0], y=pixel[1]))
    for row in read_file(str(root))['pins']:
        if players:
            continue  # Hotspots open author material, even when revealed.
        if row.get('map') and row['map'] != project['id']:
            continue
        pixel = point(row['lat'], row['lon'], project['bounds'], width, height, sheet=sheet)
        if not pixel:
            continue
        key = 'hotspot:' + row['id']
        body = '<p>' + _text(row.get('note')) + '</p><p>CartoVox reference: ' + _text(json.dumps(row['target'], ensure_ascii=False)) + '</p>'
        journals.append(_journal(key, row['label'], body))
        pins.append(dict(key=key, journal=key, text=row['label'], x=pixel[0], y=pixel[1]))
    for row in project.get('pins', []):
        if players and not row.get('player_visible', True):
            continue
        pixel = point(row['lat'], row['lon'], project['bounds'], width, height, sheet=sheet)
        if pixel:
            key = 'region-pin:' + row['id']
            journals.append(_journal(key, row['title'], '<p>' + _text(row.get('summary')) + '</p>'))
            pins.append(dict(key=key, journal=key, text=row['title'], x=pixel[0], y=pixel[1]))
    meta = dict(source='saved regional reference', view=project['view'], bounds=project['bounds'],
        width_px=width, height_px=height, reference_units='degrees', project_id=project['id'])
    if players:
        meta['players_copy'] = PLAYERS_COPY
    return data, meta, journals, pins, None


def _hexes(root, size_km, bounds, options, kind):
    from . import hex_map, hexcrawl
    long_side = int(options.get('long_side', 4096))
    if long_side not in hex_map.LONG_SIDES or long_side > MAX_LONG_SIDE:
        raise ValueError('VTT bundles support 2K, 4K or 8K pictures')
    cfg = _json(root, 'world_config.json', {})
    # The hexcrawl's own grid: pointy-top or flat-top hexes, or squares.
    grid = options.get('grid', 'pointy')
    from .planar_grid import sheet_of
    plane = sheet_of(cfg)
    layout = hexcrawl.plan(float(cfg.get('radius_km') or 6371), size_km, bounds, grid,
                           sheet_km=(plane.width_km, plane.height_km) if plane else None)
    if not layout['within_limit']:
        raise ValueError('Choose larger hexes or a smaller region: exports support at most 100,000 hexes')
    shape = hex_map.pixel_plan(layout['columns'], layout['rows'], long_side,
                               minimum=50 if kind == 'foundry' else hex_map.MIN_HEX_PX, grid=grid)
    native_pixels = (shape['width'] - 2*shape['margin']) * (shape['height'] - 2*shape['margin'])
    if not shape['ok'] or native_pixels > MAX_PIXELS:
        raise ValueError(shape['reason'] or 'VTT maps support at most 32 million pixels; choose a smaller picture')
    reading = hex_map.Reading(str(root), size_km, bounds, project_id=options.get('project_id', ''),
                              players=bool(options.get('players')), grid=grid,
                              numbering=options.get('numbering', 'ccrr'))
    image, meta = hex_map.render(str(root), size_km, bounds, reading=reading, **options)
    # Each hex's notes name the pins the picture marks in it: on a players'
    # copy only the ones players may see.
    pinned = {}
    for pin in meta.get('pins') or []:
        if pin['name']:
            pinned.setdefault(pin['hex'], []).append(pin['name'])
    for cell in reading.sheet['hexes']:
        if cell['hex'] in pinned:
            cell['pins'] = pinned[cell['hex']]
    # Remove the renderer's paper margin so its first hex centre coincides
    # with native grid (0,0). No background shifts or guessed offsets.
    margin = shape['margin']
    image = image.crop((margin, margin, image.width - margin, image.height - margin))
    first = hex_map.cell_centre(grid, 0, 0, meta['hex_width_px'])
    meta.update(width_px=image.width, height_px=image.height, source='illustrated hexcrawl',
                first_hex_centre_px=[round(first[0], 4), round(first[1], 4)], paper_margin_removed_px=margin)
    stream = io.BytesIO(); image.save(stream, format='PNG')
    journals, pins = [], []
    if kind in ('foundry', 'atlas'):
        cells = reading.sheet['hexes']
        # The game master's hex key goes with each hex's notes; a players'
        # copy carries only the keys not marked GM only.
        from .hex_key import keys_for
        keyed = keys_for(str(root), reading.sheet)
        group_size = max(1, math.ceil(len(cells) / HEX_NOTE_TARGET))
        for offset in range(0, len(cells), group_size):
            group = cells[offset:offset + group_size]
            key = 'hex:' + group[0]['hex']
            bodies = []
            for cell in group:
                own = keyed.get(cell['hex'])
                if own and options.get('players') and own['gm_only']:
                    own = None
                author = ('<p><strong>' + _text(own['title']) + '</strong></p>' if own and own['title'] else '') \
                    + ('<p>' + _text(own['notes']).replace('\n', '<br>') + '</p>' if own and own['notes'] else '')
                bodies.append('<h3>' + _text(cell['hex']) + '</h3>' + author + _hex_facts(cell))
            title = group[0]['hex'] + (' – ' + group[-1]['hex'] if len(group) > 1 else ' · ' + group[0]['terrain'])
            journals.append(_journal(key, title, ''.join(bodies)))
            for cell in group:
                x, y = hex_map.cell_centre(grid, cell['column'] - 1, cell['row'] - 1, meta['hex_width_px'])
                if x < image.width and y < image.height:
                    pins.append(dict(key='hex:' + cell['hex'], journal=key, text=cell['hex'], x=x, y=y,
                                     priority=0 if cell.get('settlements') or cell.get('pins') else 5))
        meta.update(hex_note_group_size=group_size, hex_note_count=len(journals),
                    map_pin_count=len(pins), map_pin_limit=MAX_MAP_PINS)
    return stream.getvalue(), meta, journals, pins, reading.sheet


def _hex_facts(cell):
    facts = {name: cell.get(name) for name in ('terrain', 'land_share', 'elevation_m', 'highest_m',
             'river', 'lake', 'coast', 'realm', 'realms', 'settlements', 'latitude', 'longitude')}
    if cell.get('pins'):
        facts['pins'] = cell['pins']
    return '<dl>' + ''.join('<dt>' + _text(name.replace('_', ' ')) + '</dt><dd>' + _text(
        ', '.join(value) if isinstance(value, list) else value) + '</dd>' for name, value in facts.items()) + '</dl>'


def sparse_pins(pins, width, height):
    """Keep notes complete while preventing a whole-world wall of glyphs."""
    if len(pins) <= MAX_MAP_PINS:
        return pins
    spacing = max(width, height) / 16
    kept = []
    for pin in sorted(pins, key=lambda row: (row.get('priority', 1), row.get('text', ''))):
        if all((pin['x']-other['x'])**2+(pin['y']-other['y'])**2 >= spacing**2 for other in kept):
            kept.append(pin)
            if len(kept) >= MAX_MAP_PINS:
                break
    return kept


def build(world_dir, kind, size_km=100, bounds=None, *, project_id='', reference=False, options=None,
          world_material=True, pin_mode='sparse'):
    from .regional_projects import load_regional_projects
    if kind not in ('dd2vtt', 'foundry', 'atlas'):
        raise ValueError('Choose Universal VTT, Foundry or Atlas VTT')
    if pin_mode not in {'sparse', 'all', 'none'}:
        raise ValueError('Choose sparse, all or no VTT note pins')
    root = Path(world_dir).absolute()
    _world_stamp(root)
    manifest = _json(root, 'world.json', {})
    _ready(root, manifest)
    project = None
    if reference:
        projects = load_regional_projects(str(root), decorate=False)
        if projects.get('skipped_records'):
            raise ValueError('Repair damaged regional projects before export')
        project = next((row for row in projects.get('projects', []) if row['id'] == project_id), None)
        if project is None:
            raise ValueError('Choose a saved working map for a regional reference')
        if not project.get('refinement') and project['view'] != 'precipitation' and project['view'] not in ART_VIEWS:
            region_source_path(root, project['view'])
    before = _world_stamp(root)
    if project is not None:
        latest = load_regional_projects(str(root), decorate=False)
        current = next((row for row in latest.get('projects', []) if row['id'] == project_id), None)
        if latest.get('skipped_records') or current != project:
            raise NotReady('The saved working map changed while preparing its source. Retry the latest saved view.')
    manifest = _json(root, 'world.json', {})
    _ready(root, manifest)
    # A child map's hexes read as its own map: its refined rivers and its pins.
    hex_options = {**dict(options or {}), **({'project_id': project_id} if project_id and not reference else {})}
    image, meta, journals, pins, sheet = (_reference(root, project, players=bool(hex_options.get('players'))) if reference else
        _hexes(root, size_km, bounds, hex_options, kind))
    pins = ([] if pin_mode == 'none' else sparse_pins(pins, meta['width_px'], meta['height_px'])
            if pin_mode == 'sparse' else pins)
    meta.update(pin_mode=pin_mode, map_pin_count=len(pins))
    if len(journals) > MAX_NOTES:
        raise ValueError('Native map bundles support at most 20,000 reference notes; choose a smaller region')
    if meta['width_px'] * meta['height_px'] > MAX_PIXELS or len(image) > MAX_BYTES:
        raise ValueError('VTT map exceeds its 32-million-pixel or 64-MiB bound')
    if before != _world_stamp(root):
        raise NotReady('The saved world changed during VTT export. Retry its latest edition.')
    _ready(root, manifest)
    name = project['title'] if project else str(manifest.get('name') or sheet['world'] or root.name) + ' hexcrawl'
    identity = [manifest.get('id') or root.name, manifest.get('created_at'), project_id if reference else bounds,
                'reference' if reference else size_km]
    module_id = 'cartovox-map-' + hashlib.sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()[:16]
    density = 100 if reference else meta['hex_width_px']
    grid = None if reference else meta.get('grid', 'pointy')
    meta.update(source_revision=manifest.get('active_revision'), name=name, native_qualification='pending',
                scale_note=('Geographic reference: disable the consumer grid; no metric distance is assigned.' if reference else
                            ('Square size is side to side' if grid == 'square' else 'Hex size is flat-side to flat-side')
                            + (', at the same scale across the flat sheet.' if sheet.get('sheet_km') else
                               ', correct at the middle latitude; east-west ground scale changes with latitude.')),
                wall_note='No walls, doors or lights are inferred from terrain, coasts, rivers or realm borders.')
    if kind == 'atlas':
        from . import atlas_vtt
        from html.parser import HTMLParser
        class PlainNote(HTMLParser):
            def __init__(self):
                super().__init__(); self.parts = []
            def handle_data(self, data):
                self.parts.append(data)
            def handle_endtag(self, tag):
                if tag in ('p', 'dd', 'dt', 'li', 'h1', 'h2', 'h3'):
                    self.parts.append('\n')
        notes = [dict(key='map', name=name, text=meta['scale_note'] + '\n\n' + meta['wall_note']
                      + ('\n\n' + meta['players_copy'] if meta.get('players_copy') else ''))]
        for journal in journals:
            parser = PlainNote(); parser.feed(journal['pages'][0]['text']['content'])
            notes.append(dict(key=journal['key'], name=journal['name'], text=''.join(parser.parts)))
        calibration = atlas_vtt.grid(density, enabled=False, unit='units', distance=1)
        calibration['measurementType'] = 'abstract'
        native = atlas_vtt.state(name, calibration)
        world = None
        if world_material and not hex_options.get('players'):
            from .atlas_world import capture
            world = capture(str(root), sheet=sheet, map_metadata=meta)
            world['pin_mode'] = pin_mode
            if before != _world_stamp(root):
                raise NotReady('The saved world changed during Atlas export. Retry its latest edition.')
        return atlas_vtt.collection(image, native, name=name, identity=module_id, notes=notes,
                                    pins=pins, metadata=meta, world=world), meta
    files = {'map.png': image, 'grid.json': json.dumps(meta, ensure_ascii=False, indent=2).encode()}
    if sheet:
        files['hexes.json'] = json.dumps(sheet, ensure_ascii=False).encode()
        stream = io.StringIO(); writer = csv.writer(stream)
        fields = ['hex', 'latitude', 'longitude', 'terrain', 'realm', 'settlements']
        writer.writerow(fields)
        for cell in sheet['hexes']:
            writer.writerow(['; '.join(cell[key]) if isinstance(cell[key], list) else cell[key] for key in fields])
        files['hexes.csv'] = stream.getvalue().encode('utf-8')
    if kind == 'dd2vtt':
        files['map.dd2vtt'] = json.dumps(uvtt(image, meta['width_px'], meta['height_px'], density, meta)).encode()
        files['pins.json'] = json.dumps(dict(journals=journals, pins=pins), ensure_ascii=False).encode()
        laid = ('a square grid of the stated size and distance' if grid == 'square' else
                'flat-top hexes, odd columns shifted south' if grid == 'flat' else
                'pointy-top hexes, odd rows shifted east')
        instructions = ('Import map.dd2vtt through a Universal VTT importer. The embedded image equals map.png. '
            'UVTT cannot declare hex orientation, gridless mode or kilometre distance: use grid.json to configure '
            f'{laid}, the cell width and distance in the consumer'
            + ('. ' if grid == 'square' else '; disable its square grid. ') +
            'For a regional reference, use gridless mode. pins.json is a reference; UVTT does not import journals/pins. ')
    else:
        scene_id = hashlib.sha256((module_id + ':map').encode()).hexdigest()[:16]
        # Foundry's grid types: 1 square, 2 hexagonal rows with odd rows
        # shifted (pointy-top), 4 hexagonal columns with odd columns shifted
        # (flat-top). Its size is a hex's flat side to flat side.
        grid = dict(type=0, size=100, distance=1, units='px') if reference else dict(
            type=FOUNDRY_GRID_TYPES[grid], size=meta['hex_width_px'], distance=size_km, units='km', alpha=0)
        document = dict(_id=scene_id, name=name, width=meta['width_px'], height=meta['height_px'], padding=0,
            background={'src':f'modules/{module_id}/map.png'}, grid=grid, active=False, navigation=False,
            tokenVision=False, fog={'exploration':False}, ownership={'default':0}, walls=[], lights=[],
            notes=[{**pin, 'texture':{'src':'icons/svg/book.svg'}, 'iconSize':24} for pin in pins])
        journals.insert(0, _journal('map', name, '<p>' + _text(meta['scale_note']) + '</p><p>' + _text(meta['wall_note']) + '</p>'
            + ('<p>' + _text(meta['players_copy']) + '</p>' if meta.get('players_copy') else '')))
        for journal in journals:
            journal['sceneLinks'] = ['map']
        content = dict(schema=1, module=module_id, name=name, journals=journals,
                       scenes=[dict(key='map', document=document)], rollTables=[], warnings=[meta['scale_note']])
        files['content.json'] = json.dumps(content, ensure_ascii=False).encode()
        files['module.json'] = json.dumps(dict(id=module_id, title='CartoVox map: ' + name, version='1.0.0',
            compatibility={'minimum':'13', 'maximum':'14'}, authors=[{'name':'CartoVox'}], esmodules=['importer.js'])).encode()
        files['importer.js'] = importer_script(
            module_id, f'1 map, {len(journals)} journals, 0 roll tables and {len(pins)} pins')
        instructions = (f'Extract {module_id} into Foundry Data/modules/, restart Foundry, enable the module, '
            'then Configure Settings > Module Settings > Import CartoVox world. The active GM explicitly imports '
            'the map and journals; enabling imports nothing. Keep the module installed for its background. '
            'Retries preserve Foundry edits and add missing documents/pins. Native Foundry qualification is pending. ')
    files['README.txt'] = (name + '\n\n' + instructions + '\n\nAll map material and notes are GM-facing; '
        'review before sharing. Manuscripts and imported attachments are excluded. ' + meta['scale_note'] + ' ' +
        meta['wall_note'] + ('\n' + meta['players_copy'] + (' The reference pins and their notes leave them out too.'
                             if reference else ' The hex notes leave them out too.')
                             if meta.get('players_copy') else '') +
        '\nSaved arrays were read; no simulation ran.\n').encode('utf-8')
    if sum(map(len, files.values())) > MAX_BYTES:
        raise ValueError('VTT bundle exceeds 64 MiB; choose a smaller picture or region')
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, 'w', zipfile.ZIP_DEFLATED) as archive:
        for name, data in files.items():
            archive.writestr((module_id + '/' if kind == 'foundry' else '') + name, data)
    return stream.getvalue(), meta


def export(world_dir, kind, size_km=100, bounds=None, **kwargs):
    data, meta = build(world_dir, kind, size_km, bounds, **kwargs)
    directory = Path(world_dir) / 'exports'
    if directory.is_symlink():
        raise ValueError('VTT exports must stay inside their world')
    directory.mkdir(exist_ok=True)
    descriptor, name = tempfile.mkstemp(prefix='.vtt-map-', suffix='.tmp', dir=directory)
    temporary = Path(name); target = temporary.with_suffix('.zip')
    try:
        with os.fdopen(descriptor, 'wb') as stream:
            stream.write(data)
        replace_file(temporary, target)
    finally:
        temporary.unlink(missing_ok=True)
    return str(target), meta
