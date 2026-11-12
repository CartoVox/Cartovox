"""Independent Atlas VTT native collection writer; no upstream runtime code.

Collection 6 and scene 4, checked against atlas-vtt/atlas-vtt 3d682211.
Images and all coordinates travel together. Geography never invents walls.
"""
from __future__ import annotations

import hashlib
import io
import json
import posixpath
import re
import time
from uuid import NAMESPACE_URL, uuid5
import zipfile

from PIL import Image

from . import vtt_export as vtt

MAX_BYTES = 512 * 1024 * 1024
MAX_IMAGE_BYTES = 64 * 1024 * 1024


def encode(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False).encode('utf-8')


def grid(size, *, enabled=True, unit='meters', distance=1, kind='square'):
    return dict(enabled=enabled, visible=False, snapToGrid=enabled, type=kind,
                size=size, offsetX=0, offsetY=0, opacity=.35, unitType=unit,
                unitDistance=distance, unitDistanceOverride=distance,
                lineType='solid', lineWidth=1, measurementType='units', autoDetect=False)


def state(name, calibration):
    return dict(schema='atlas-vtt', version=4, name=name, background=None,
                grid=calibration, objects={key: {} for key in
                    ('tokens', 'fog', 'pins', 'texts', 'drawings', 'walls', 'lights')},
                camera=dict(x=0, y=0, scale=1), lighting=dict(enabled=False, ambient=1))


def image_size(data):
    if not isinstance(data, bytes) or not data or len(data) > MAX_IMAGE_BYTES:
        raise ValueError('Atlas VTT needs the map picture; export a preview first')
    try:
        with Image.open(io.BytesIO(data)) as image:
            if image.format != 'PNG' or max(image.size) > 8192 or image.width * image.height > 32_000_000:
                raise ValueError('Atlas maps support PNG pictures up to 8K and 32 million pixels')
            image.verify()
            return image.size
    except (OSError, Image.DecompressionBombError) as error:
        raise ValueError('Atlas VTT needs a complete PNG picture') from error


def geometry(geojson, image, *, name='Map', square=vtt.DEFAULT_GRID, extent=None,
             lights=(), scene=None):
    """Metres to actual image pixels, retaining fractional grid calibration."""
    width, height = image_size(image)
    features = vtt._features(geojson)
    x0, y0, x1, y1 = extent if extent is not None else vtt._extent(features)
    if x1 <= x0 or y1 <= y0:
        raise ValueError('The map needs a nonzero extent')
    metres = vtt._grid_metres(square)
    sx, sy = width / (x1 - x0), height / (y1 - y0)
    if scene:
        units = {'ft': 'feet', 'm': 'meters', 'squares': 'units'}
        unit, distance = units.get(scene['unit']), scene['cell_size']
        if unit is None:
            # A region table's miles and kilometres travel as metres.
            from .scene_height import UNIT_METRES
            unit, distance = 'meters', distance * UNIT_METRES[scene['unit']]
        calibration = grid(width / scene['columns'], enabled=scene['grid'] != 'none',
                           unit=unit, distance=distance)
        # CartoVox's pointy-top hex layout uses a different origin convention.
        # Its image remains the guide until native hex calibration is qualified.
        if scene['grid'] == 'hex':
            calibration['enabled'] = calibration['snapToGrid'] = False
    else:
        feet = isinstance(square, str) and square.endswith('ft')
        calibration = grid(metres * sx, unit='feet' if feet else 'meters',
                           distance=metres / .3048 if feet else metres)
    result = state(name, calibration)
    objects = result['objects']

    def point(p):
        return dict(x=(p[0] - x0) * sx, y=(p[1] - y0) * sy)

    def wall(start, end, door=None):
        identifier = 'wall-' + str(len(objects['walls']) + 1)
        row = dict(id=identifier, kind='wall', type='solid', p1=point(start), p2=point(end))
        if door:
            row.update(type='secret-door' if door == 'secret' else 'door',
                       closed=door != 'open', locked=door == 'locked')
        objects['walls'][identifier] = row

    for feature in features:
        kind = vtt._kind(feature)
        shape = feature.get('geometry') or {}
        for ring in vtt._rings(shape):
            points = vtt._points(ring)
            if len(points) < 2:
                continue
            if kind in vtt.PORTAL_KINDS:
                wall(*vtt._door_span(points), door=(feature.get('properties') or {}).get('door_state') or 'closed')
            elif kind in vtt.BLOCKING_KINDS:
                for a, b in zip(points, points[1:]):
                    wall(a, b)
        if kind in vtt.LIGHT_KINDS:
            centre = vtt._centroid(shape)
            if centre is not None:
                lights = (*lights, dict(x=centre[0], y=centre[1], radius_m=vtt.FORGE_LIGHT_RADIUS_M,
                                       color='#b06a40', intensity=1))
    unit_m = .3048 if calibration['unitType'] == 'feet' else (metres / calibration['unitDistance'])
    for index, light in enumerate(lights):
        identifier = 'light-' + str(index + 1)
        objects['lights'][identifier] = dict(id=identifier, kind='light',
            **point((light['x'], light['y'])), hidden=True,
            emission=dict(bright=0, dim=float(light['radius_m']) / unit_m,
                          color=light['color'], intensity=float(light.get('intensity', 1)),
                          animation='none', kind='custom'))
    return result


def collection(image, native, *, name, identity=None, notes=(), pins=(), metadata=None, world=None):
    """One native scene, background, library records and portable Markdown notes."""
    image_size(image)
    uid = str(uuid5(NAMESPACE_URL, 'cartovox:atlas:' + str(identity or hashlib.sha256(image).hexdigest())))
    collection_id = 'cartovox-' + uid
    prefix = 'atlas-vtt/collections/' + collection_id
    now = int(time.time() * 1000)
    map_id, scene_id = 'map-' + uid, 'scene-' + uid
    background = prefix + '/maps/background.png'
    scene_path = prefix + '/scenes/map.atlasmap'
    files, assets, roles = {}, [], {}

    def add(path, content, role, owners):
        files[path] = content
        roles[path] = dict(vaultPath=path, role=role, sha256=hashlib.sha256(content).hexdigest(), owners=owners)

    def asset(identifier, kind, label, **extra):
        row = dict(id=identifier, type=kind, name=label, tags=[], collection=collection_id,
                   createdAt=now, modifiedAt=now, **extra)
        assets.append(row)
        return row

    map_record = prefix + '/maps/' + map_id + '.json'
    map_asset = asset(map_id, 'map', name, mapFilePath=background, filePath=map_record)
    add(background, image, 'background', [map_id, scene_id])
    add(map_record, encode(map_asset), 'asset-file', [map_id])
    scene_record = prefix + '/scenes/' + scene_id + '.json'
    asset(scene_id, 'scene', name, mapId=map_id, data=dict(mapPath=scene_path), filePath=scene_record)
    add(scene_record, encode(dict(mapPath=scene_path)), 'asset-file', [scene_id])
    native = json.loads(encode(native))
    native['background'] = background
    base_notes = list(notes)
    world_notes = list((world or {}).get('notes') or [])
    for group in (base_notes, world_notes):
        keys = [str(note.get('key', index)) for index, note in enumerate(group)]
        if len(keys) != len(set(keys)):
            raise ValueError('Atlas notes need unique source IDs; repair duplicated world references before exporting')
    # A regional reference and the world Gazetteer can name the same entity.
    # Keep one richer original record, with both sets of pins linked to it.
    merged = {str(note.get('key', index)): note for index, note in enumerate(base_notes)}
    merged.update({str(note['key']): note for note in world_notes})
    notes = list(merged.values())
    if len(notes) > 20_000:
        raise ValueError('Atlas collections support up to 20,000 linked notes; turn off world material or export a smaller region')
    note_keys = [str(note.get('key', index)) for index, note in enumerate(notes)]
    if len(note_keys) != len(set(note_keys)):
        raise ValueError('Atlas notes need unique source IDs; repair duplicated world references before exporting')
    world_keys = {str(note['key']) for note in (world or {}).get('notes', [])}
    def note_id(index):
        key = note_keys[index]
        suffix = hashlib.sha256(key.encode()).hexdigest()[:16] if key in world_keys else str(index + 1)
        return 'note-' + suffix + '-' + uid
    def map_id_for(item):
        return 'world-map-' + hashlib.sha256(item['key'].encode()).hexdigest()[:16] + '-' + uid
    paths = {}
    source_paths = {}
    map_paths = {item['key']: prefix+'/maps/'+map_id_for(item)+'.png'
                 for item in (world or {}).get('maps', [])}
    for index, note in enumerate(notes):
        identifier = note_id(index)
        path = prefix + '/notes/' + identifier + '.md'
        paths[str(note.get('key', index))] = path
        if note.get('source_path'):
            source_paths[note['source_path']] = path
    for index, note in enumerate(notes):
        identifier = note_id(index)
        path = paths[str(note.get('key', index))]
        label = str(note.get('name') or note.get('title') or 'Map note')[:120]
        text = str(note.get('text') or '')
        if note.get('html'):
            from html.parser import HTMLParser
            class Text(HTMLParser):
                def __init__(self):
                    super().__init__(); self.parts = []
                def handle_data(self, value):
                    self.parts.append(value)
                def handle_endtag(self, tag):
                    if tag in {'p', 'li', 'dt', 'dd', 'h1', 'h2', 'h3'}:
                        self.parts.append('\n')
            parser = Text(); parser.feed(text); text = ''.join(parser.parts)
        if world and note.get('key') == 'cartovox-world-index':
            text += '\n\n## Saved maps\n' + '\n'.join('[[' + item['key'] + '|' + item['name'] + ']]' for item in world['maps'])
        text = _remap_links(text, note.get('source_path'), paths, {**source_paths, **map_paths})
        if world and note.get('key') == 'cartovox-world-index':
            text += '\n\n[[%s/notes/cartovox-project.cartovox|Original CartoVox project backup]]\n' % prefix
            text += '\n[[%s/notes/cartovox-world.json|Structured entity and original-path index]]\n' % prefix
        content = text if note.get('source_path') else '# ' + label + '\n\n' + text
        if note.get('source_record') is not None:
            content = '---\ncartovox: ' + json.dumps(note['source_record'], ensure_ascii=False) + '\n---\n\n' + content
        add(path, (content + '\n').encode('utf-8'), 'linked-note', [identifier, scene_id])
        asset(identifier, 'note', label, notePath=path)
    if world:
        from .vtt_maps import sparse_pins
        native['objects']['drawings'].update({row['id']: row for row in world['routes']})
        combined = list({(str(pin.get('journal') or pin.get('key')), round(pin['x'],6), round(pin['y'],6)): pin
                         for pin in list(pins) + list(world['pins'])}.values())
        pins = ([] if world.get('pin_mode') == 'none' else combined
                if world.get('pin_mode') == 'all' else sparse_pins(combined, *image_size(image)))
        if metadata is not None:
            metadata.update(map_pin_count=len(pins), world_material=world['counts'])
    for index, pin in enumerate(pins):
        path = paths.get(str(pin.get('journal') or pin.get('key')))
        if not path:
            continue
        identifier = 'pin-' + str(index + 1)
        native['objects']['pins'][identifier] = dict(id=identifier, kind='pin',
            x=float(pin['x']), y=float(pin['y']), notePath=path,
            label=str(pin.get('text') or 'Map note')[:120], gmOnly=bool(pin.get('gm_only', True)))
    if metadata:
        add(prefix + '/notes/cartovox-grid.json', encode(metadata), 'note-attachment', [scene_id])
    add(scene_path, encode(dict(state=native, version=4)), 'scene-map', [scene_id])
    if world:
        index_path = paths['cartovox-world-index']
        backup_path = prefix + '/notes/cartovox-project.cartovox'
        add(backup_path, world['backup'], 'note-attachment', [scene_id])
        roles[backup_path]['linkedFrom'] = [index_path]
        records = dict(schema_version=1, source='CartoVox saved world',
            entities=[dict(row, notePath=paths.get(row['note_key'])) for row in world['entities']],
            original_note_paths=source_paths, original_map_paths=map_paths, counts=world['counts'])
        add(prefix+'/notes/cartovox-world.json', encode(records), 'note-attachment', [scene_id])
        for index, item in enumerate(world['maps']):
            mid = map_id_for(item)
            sid = mid.replace('world-map-', 'world-scene-', 1)
            picture_path = prefix+'/maps/'+mid+'.png'
            record_path = prefix+'/maps/'+mid+'.json'
            asset_record = asset(mid, 'map', item['name'], mapFilePath=picture_path, filePath=record_path)
            add(picture_path, item['image'], 'background', [mid, sid])
            add(record_path, encode(asset_record), 'asset-file', [mid])
            spath = prefix+'/scenes/'+sid+'.atlasmap'
            srecord = prefix+'/scenes/'+sid+'.json'
            asset(sid, 'scene', item['name'], mapId=mid, data=dict(mapPath=spath), filePath=srecord)
            add(srecord, encode(dict(mapPath=spath)), 'asset-file', [sid])
            saved = state(item['name'], grid(100, enabled=False, unit='units'))
            saved['background'] = picture_path
            add(spath, encode(dict(state=saved, version=4)), 'scene-map', [sid])
    manifest = dict(format=6, exportedAt=now,
        collection=dict(id=collection_id, uid=uid, version=1, name=name, tags={},
                        settings=dict(conditions=[], gridDefaults=dict(unitType=native['grid']['unitType'],
                            unitDistance=native['grid']['unitDistance'],
                            measurementMode='abstract' if native['grid']['measurementType'] == 'abstract' else 'metric')),
                        createdAt=now, modifiedAt=now, description='Maps and notes from CartoVox'),
        release=dict(kind='share'), assets=assets, files=list(roles.values()))
    if world:
        manifest['cartovoxProject'] = dict(vaultPath=backup_path,
            sha256=hashlib.sha256(world['backup']).hexdigest(), counts=world['counts'])
    readme = (name + '\n\nIn Atlas VTT (Obsidian desktop), open Asset Manager → Import collection, '
        'choose this .atlas-collection.zip, review and import. Open the scene in the imported collection.\n'
        'Backgrounds, native walls, doors, grid and linked Markdown notes are included. '
        'Lights are editable but hidden initially: the picture already includes CartoVox lighting. '
        'Low obstacles are painted in the background; Atlas has no movement-only wall equivalent. '
        'Hex/geographic references use a gridless native scene; see the grid note for their original scale.\n'
        'In Atlas, export the collection after editing. Scene Studio → Bring your map → Import Atlas VTT '
        'collection creates a new CartoVox scene. Supported walls, doors and lights become editable; '
        'the original collection is retained with its notes and unsupported features.\n'
        'Review GM notes before sharing. This bridge does not install or embed Obsidian or Atlas VTT.\n')
    if world:
        readme += ('\nWORLD MATERIAL\nSaved maps and city plans are separate native maps/scenes. '
            'Places keep individual coordinates, IDs and linked notes. Cultures, religions, politics, '
            'markets, diplomacy, trade and history are editable reference notes with original structured data, '
            'not Atlas simulation systems. Roads, railways and sea lanes are editable drawing strokes, not walls. '
            'All hexes remain in grouped reference notes; sparse map pins keep the background readable. '
            'The original CartoVox project includes author state and original image bytes, even when a native '
            'map must fit Atlas\'s 8K/32-million-pixel ceiling. Restore this original collection ZIP using '
            'CartoVox Import project backup. Atlas edits are separate from that source snapshot. '
            'Keep the original download: Atlas re-exports image/PDF attachments, not the .cartovox project attachment.\n')
    if sum(map(len, files.values())) > MAX_BYTES:
        raise ValueError('Atlas collections support up to 512 MiB; turn off world material or choose a smaller map')
    output = io.BytesIO()
    with zipfile.ZipFile(output, 'w', zipfile.ZIP_DEFLATED) as archive:
        archive.writestr('manifest.json', encode(manifest))
        archive.writestr('README.txt', readme)
        for path, content in files.items():
            archive.writestr('files/' + path, content)
    if output.tell() > MAX_BYTES:
        raise ValueError('Atlas collections support up to 512 MiB')
    return output.getvalue()


def _remap_links(text, source, paths, originals):
    """Preserve original note destinations after Atlas assigns portable paths."""
    def resolve(target):
        if target in paths:
            return paths[target]
        candidates = [target, target + '.md']
        if source:
            candidates += [posixpath.normpath(posixpath.join(posixpath.dirname(source), value)) for value in candidates[:]]
        for candidate in candidates:
            if candidate in originals:
                return originals[candidate]
        matches = [path for original, path in originals.items()
                   if target in {posixpath.basename(original), posixpath.splitext(posixpath.basename(original))[0]}]
        return matches[0] if len(matches) == 1 else None
    def wiki(match):
        target, heading, label = match.group(1), match.group(2) or '', match.group(3)
        destination = resolve(target)
        return '[[' + destination + heading + '|' + (label or target) + ']]' if destination else match.group(0)
    text = re.sub(r'\[\[([^\]|#]+)(#[^\]|]+)?(?:\|([^\]]+))?\]\]', wiki, text)
    return re.sub(r'\[([^\]]+)\]\(([^)#]+\.(?:md|png|webp|jpg|jpeg))(#[^)]*)?\)',
        lambda m: '['+m[1]+']('+ (resolve(m[2]) or m[2]) +(m[3] or '')+')', text)


def table_pieces(table, image, *, drawings=True, notes=True):
    """The table's pen strokes as native Atlas drawings (pixels of the
    picture, the pen as wide as on the table) and its pinned notes as notes
    and pins; a note the players were never shown stays GM only."""
    width, height = image_size(image)
    state = table['state']
    strokes = {}
    for row in state['drawings'] if drawings else ():
        identifier = 'table-drawing-' + row['id']
        strokes[identifier] = dict(id=identifier, kind='drawing', type='pen', timestamp=0,
            points=[dict(x=x / 100 * width, y=y / 100 * height) for x, y in row['points']],
            color=row['color'], width=max(1, round(row['width'] * width / 400)), opacity=1)
    found, pins = [], []
    for row in state['pins'] if notes else ():
        key = 'table-note-' + row['id']
        found.append(dict(key=key, name=row['title'], text=row['text']))
        pins.append(dict(key=key, journal=key, text=row['title'], x=row['x'] / 100 * width,
                         y=row['y'] / 100 * height, gm_only=not row['shown']))
    return strokes, found, pins


def scene_notes(folder, appearance, image):
    """Scene connections become GM Markdown notes and pins, without reading attachments."""
    from .scene_hotspots import read_folder
    width, height = image_size(image)
    notes, pins = [], []
    for pin in read_folder(folder)['pins']:
        if pin['document'] != 'composition':
            continue
        key = pin['id']
        target = pin.get('destination') or pin.get('target') or pin.get('source_target') or {}
        notes.append(dict(key=key, name=pin['label'], text=str(pin.get('note') or '') +
                          '\n\nCartoVox connection: `' + json.dumps(target, ensure_ascii=False) + '`'))
        pins.append(dict(key=key, journal=key, text=pin['label'], x=pin['x'] * width / 100,
                         y=pin['y'] * height / 100))
    return notes, pins
