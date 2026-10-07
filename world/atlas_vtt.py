"""Independent Atlas VTT native collection writer; no upstream runtime code.

Format pinned to ByteMirror/atlas-vtt 40743f02 (collection 6, scene 4).
Images and all coordinates travel together. Geography never invents walls.
"""
from __future__ import annotations

import hashlib
import io
import json
import time
from uuid import NAMESPACE_URL, uuid5
import zipfile

from PIL import Image

from . import vtt_export as vtt

MAX_BYTES = 64 * 1024 * 1024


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
    if not isinstance(data, bytes) or not data or len(data) > MAX_BYTES:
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
        calibration = grid(width / scene['columns'], enabled=scene['grid'] != 'none',
                           unit=units[scene['unit']], distance=scene['cell_size'])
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


def collection(image, native, *, name, identity=None, notes=(), pins=(), metadata=None):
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
    paths = {}
    for index, note in enumerate(notes):
        identifier = 'note-' + str(index + 1) + '-' + uid
        path = prefix + '/notes/' + identifier + '.md'
        label = str(note.get('name') or note.get('title') or 'Map note')[:120]
        text = str(note.get('text') or '')
        add(path, ('# ' + label + '\n\n' + text + '\n').encode('utf-8'), 'linked-note', [identifier, scene_id])
        asset(identifier, 'note', label, notePath=path)
        paths[str(note.get('key', index))] = path
    for index, pin in enumerate(pins):
        path = paths.get(str(pin.get('journal') or pin.get('key')))
        if not path:
            continue
        identifier = 'pin-' + str(index + 1)
        native['objects']['pins'][identifier] = dict(id=identifier, kind='pin',
            x=float(pin['x']), y=float(pin['y']), notePath=path,
            label=str(pin.get('text') or 'Map note')[:120], gmOnly=True)
    if metadata:
        add(prefix + '/notes/cartovox-grid.json', encode(metadata), 'note-attachment', [scene_id])
    add(scene_path, encode(dict(state=native, version=4)), 'scene-map', [scene_id])
    manifest = dict(format=6, exportedAt=now,
        collection=dict(id=collection_id, uid=uid, version=1, name=name, tags={},
                        settings=dict(conditions=[], gridDefaults=dict(unitType=native['grid']['unitType'],
                            unitDistance=native['grid']['unitDistance'],
                            measurementMode='abstract' if native['grid']['measurementType'] == 'abstract' else 'metric')),
                        createdAt=now, modifiedAt=now, description='Maps and notes from CartoVox'),
        release=dict(kind='share'), assets=assets, files=list(roles.values()))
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
    if sum(map(len, files.values())) > MAX_BYTES:
        raise ValueError('Atlas collections support up to 64 MiB; choose a smaller map')
    output = io.BytesIO()
    with zipfile.ZipFile(output, 'w', zipfile.ZIP_DEFLATED) as archive:
        archive.writestr('manifest.json', encode(manifest))
        archive.writestr('README.txt', readme)
        for path, content in files.items():
            archive.writestr('files/' + path, content)
    if output.tell() > MAX_BYTES:
        raise ValueError('Atlas collections support up to 64 MiB')
    return output.getvalue()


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
