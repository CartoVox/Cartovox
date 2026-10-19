"""Bounded native Atlas collection import into an independent local scene."""
from __future__ import annotations

import base64
import hashlib
import io
import json
import math
from pathlib import Path
import zipfile

MAX_ARCHIVE = 512 * 1024 * 1024
MAX_CONTENTS = 1024 * 1024 * 1024
FILENAME = 'atlas-vtt-source.json'
MAX_DISPLAY_NOTES = 2000
MAX_DISPLAY_NOTE_BYTES = 512 * 1024
MAX_DISPLAY_TEXT_BYTES = 16 * 1024 * 1024


def safe_path(path):
    return (isinstance(path, str) and 0 < len(path) <= 1024 and ':' not in path
            and '\\' not in path and all(ord(c) >= 32 for c in path)
            and all(part and not part.startswith('.') for part in path.split('/')))


def _json(data):
    if len(data) > 64 * 1024 * 1024:
        raise ValueError('Atlas scene and manifest documents support up to 64 MiB each')
    try:
        return json.loads(data, parse_constant=lambda _: (_ for _ in ()).throw(ValueError('Nonfinite Atlas value')))
    except (UnicodeError, json.JSONDecodeError) as error:
        raise ValueError('The Atlas collection contains a damaged JSON document') from error


def unpack(encoded):
    if not isinstance(encoded, str) or len(encoded) > (MAX_ARCHIVE + 2) // 3 * 4:
        raise ValueError('Atlas collection imports support up to 512 MiB')
    raw = base64.b64decode(encoded, validate=True)
    if len(raw) > MAX_ARCHIVE:
        raise ValueError('Atlas collection imports support up to 512 MiB')
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        entries = archive.infolist()
        names = [entry.filename for entry in entries]
        if (len(entries) > 100000 or len(set(names)) != len(names)
                or sum(entry.file_size for entry in entries) > MAX_CONTENTS):
            raise ValueError('Atlas collection exceeds its file or uncompressed size limit')
        for entry in entries:
            name = entry.filename.rstrip('/') if entry.is_dir() else entry.filename
            if (not safe_path(name) or (entry.external_attr >> 16) & 0o170000 == 0o120000
                    or entry.flag_bits & 1):
                raise ValueError('Atlas collection contains an unsafe path, link or encrypted file')
        if 'manifest.json' not in names:
            raise ValueError('Choose an Atlas VTT collection export (.atlas-collection.zip)')
        manifest = _json(archive.read('manifest.json'))
        if (not isinstance(manifest, dict) or type(manifest.get('format')) is not int
                or not 2 <= manifest['format'] <= 9 or not isinstance(manifest.get('collection'), dict)
                or not isinstance(manifest.get('assets'), list) or not isinstance(manifest.get('files'), list)):
            raise ValueError('Unsupported or damaged Atlas collection manifest')
        files = {}
        for entry in manifest['files']:
            path = entry.get('vaultPath') if isinstance(entry, dict) else None
            if not safe_path(path) or path in files or 'files/' + path not in names:
                raise ValueError('Atlas collection contains an unsafe, duplicated or missing file')
            data = archive.read('files/' + path)
            digest = entry.get('sha256')
            if digest is not None and (not isinstance(digest, str) or hashlib.sha256(data).hexdigest() != digest):
                raise ValueError('An Atlas collection file does not match its saved checksum')
            files[path] = data
    scenes = []
    for asset in manifest['assets']:
        if not isinstance(asset, dict) or asset.get('type') != 'scene':
            continue
        data = asset.get('data') or {}
        if not isinstance(data, dict):
            raise ValueError('Damaged Atlas scene record')
        path = data.get('mapPath')
        if not path and asset.get('filePath') in files:
            record = _json(files[asset['filePath']])
            if not isinstance(record, dict):
                raise ValueError('Damaged Atlas scene record')
            path = record.get('mapPath')
        if path not in files or not str(path).endswith('.atlasmap'):
            raise ValueError('An Atlas scene is missing its native map file')
        scenes.append(dict(path=path, name=str(asset.get('name') or 'Atlas map')[:80], owner=asset.get('id')))
    if not scenes or len(scenes) > 513 or len({row['path'] for row in scenes}) != len(scenes):
        raise ValueError('Choose a collection with 1–513 distinct native Atlas scenes')
    return raw, manifest, files, scenes


def inspect(encoded):
    _, manifest, _, scenes = unpack(encoded)
    return dict(name=str(manifest['collection'].get('name') or 'Atlas collection')[:120],
                scenes=[dict(name=row['name'], path=row['path']) for row in scenes])


def _number(value):
    if (isinstance(value, bool) or not isinstance(value, (float, int)) or abs(value) > 1e9
            or not math.isfinite(value)):
        raise ValueError('Atlas coordinates and distances must be finite numbers')
    return float(value)


def prepare(encoded, scene_path):
    _, manifest, files, scenes = unpack(encoded)
    choice = next((row for row in scenes if row['path'] == scene_path), None)
    if choice is None:
        raise ValueError('Choose a scene from this Atlas collection')
    envelope = _json(files[scene_path])
    native = envelope.get('state') if isinstance(envelope, dict) else None
    if not isinstance(native, dict) or native.get('schema') != 'atlas-vtt' or native.get('version') != 4:
        raise ValueError('This bridge supports native Atlas scene version 4')
    image_path = native.get('background')
    if not isinstance(image_path, str) or image_path not in files:
        raise ValueError('The Atlas scene needs a bundled PNG or JPEG background')
    from PIL import Image
    from .map_reference import MAX_BYTES, MAX_PIXELS
    warnings = []
    try:
        with Image.open(io.BytesIO(files[image_path])) as image:
            if (image.format not in ('PNG', 'JPEG') or getattr(image, 'n_frames', 1) != 1
                    or max(image.size) > 8192 or image.width * image.height > 32_000_000):
                raise ValueError('Choose a still Atlas map up to 8K and 32 million pixels')
            width, height = image.size
            scale = min(1., math.sqrt(MAX_PIXELS / (width * height)))
            image = image.convert('RGBA')
            if scale < 1:
                image = image.resize((max(1, int(width * scale)), max(1, int(height * scale))), Image.Resampling.LANCZOS)
            while True:
                output = io.BytesIO()
                image.save(output, 'PNG')
                if output.tell() <= MAX_BYTES:
                    break
                image = image.resize((max(1, int(image.width * .8)), max(1, int(image.height * .8))), Image.Resampling.LANCZOS)
            if image.size != (width, height):
                warnings.append('The scene preview is reduced to fit local image limits. The original image and Atlas coordinates remain in the retained collection.')
    except (OSError, Image.DecompressionBombError) as error:
        raise ValueError('The Atlas background is damaged or exceeds image limits') from error
    from .scene_image_import import background
    reference, canvas = background(choice['name'], 'data:image/png;base64,' + base64.b64encode(output.getvalue()).decode())
    from .map_scene import clean as clean_scene, ratio
    native_grid = native.get('grid') or {}
    if not isinstance(native_grid, dict) or not isinstance(native.get('lighting') or {}, dict):
        raise ValueError('Damaged Atlas grid or lighting settings')
    settings = manifest['collection'].get('settings') or {}
    if not isinstance(settings, dict) or not isinstance(settings.get('gridDefaults') or {}, dict):
        raise ValueError('Damaged Atlas collection measurement settings')
    collection_grid = settings.get('gridDefaults') or {}
    cell_px = _number(native_grid.get('size', 70))
    # Atlas follows the collection. A copied scene unitDistance can be stale;
    # only unitDistanceOverride supersedes the collection's current distance.
    abstract = (collection_grid.get('measurementMode') == 'abstract' if collection_grid else
                native_grid.get('measurementType') != 'units')
    distance = 1. if abstract else _number(native_grid.get('unitDistanceOverride') or
        collection_grid.get('unitDistance', native_grid.get('unitDistance', 5)))
    if cell_px <= 0 or distance <= 0:
        raise ValueError('The Atlas grid needs positive size and distance')
    unit = 'units' if abstract else collection_grid.get('unitType', native_grid.get('unitType', 'feet'))
    if abstract:
        warnings.append('Atlas abstract range bands remain in the original collection. This local scene uses game squares.')
    multiplier = 3 if unit == 'yards' else 1
    local_unit = {'feet': 'ft', 'yards': 'ft', 'meters': 'm', 'units': 'squares'}.get(unit, 'squares')
    columns = min(100, max(10, round(width / cell_px)))
    fit_scale = reference['width_percent'] / 100
    cell_size = distance * multiplier * width / cell_px / columns / fit_scale
    if not 1 <= cell_size <= 100:
        columns, cell_size, local_unit = 40, 1, 'squares'
        warnings.append('The original grid scale exceeds CartoVox scene limits; use the retained collection for its exact measurement.')
    exact_grid = (native_grid.get('type') == 'square' and native_grid.get('offsetX', 0) == 0
                  and native_grid.get('offsetY', 0) == 0 and math.isclose(width / cell_px, columns)
                  and not native_grid.get('autoDetect') and .5 <= width / height <= 2)
    if native_grid.get('enabled') and not exact_grid:
        warnings.append('The native grid has an offset, hex layout, fractional columns or pending auto-detection. The imported scene is gridless; original calibration is retained.')
    scene = clean_scene(dict(canvas=canvas, space='local', grid='square' if exact_grid and native_grid.get('enabled') else 'none',
                             columns=columns, cell_size=cell_size, unit=local_unit,
                             opacity=.3 if native_grid.get('visible') else 0))
    across, down = ratio(canvas)
    canvas_height = width * down / across
    scale = fit_scale
    left = width * (1 - scale) / 2
    top = (canvas_height - height * scale) / 2
    # Walls become ordinary height-bearing objects; door leaf coordinates
    # compensate for CartoVox's .89 local y offset exactly.
    from .map_objects import DEFAULT, clean_objects
    from .map_lighting import DEFAULT as LIGHTING, LIGHT_DEFAULT, clean as clean_lighting
    objects, lights, retained = [], [], 0
    native_objects = native.get('objects') or {}
    if not isinstance(native_objects, dict):
        raise ValueError('Damaged Atlas scene objects')
    for category in ('walls', 'lights', 'pins', 'tokens', 'fog', 'texts', 'drawings', 'lightZones'):
        if not isinstance(native_objects.get(category, {}), dict):
            raise ValueError('Atlas scene objects must be indexed records')
    native_lights = native_objects.get('lights') or {}
    if any(isinstance(row, dict) and isinstance(row.get('emission'), dict)
           and (row['emission'].get('animation', 'none') != 'none' or row['emission'].get('bright', 0) > 0)
           for row in native_lights.values()):
        warnings.append('CartoVox uses a radial light falloff. Atlas animation and separate bright/dim bands remain in the original collection.')
    mixed_lights = any(not row.get('hidden') for row in native_lights.values() if isinstance(row, dict))
    for key, wall in (native_objects.get('walls') or {}).items():
        if not isinstance(wall, dict):
            raise ValueError('Damaged Atlas wall')
        if wall.get('type') not in ('solid', 'door', 'secret-door') or wall.get('direction') or wall.get('limited') or wall.get('blocks'):
            retained += 1
            continue
        a, b = wall.get('p1') or {}, wall.get('p2') or {}
        x1, y1 = left + _number(a.get('x')) * scale, top + _number(a.get('y')) * scale
        x2, y2 = left + _number(b.get('x')) * scale, top + _number(b.get('y')) * scale
        length = math.hypot(x2 - x1, y2 - y1)
        if not length:
            retained += 1
            continue
        angle = math.atan2(y2 - y1, x2 - x1)
        size = min(100., max(.25, length / width * 100))
        aspect = max(1., length / width * 100 / size)
        is_door = wall['type'] != 'solid'
        cx, cy = (x1 + x2) / 2, (y1 + y2) / 2
        if is_door:
            if length / width * 100 < .25:
                retained += 1
                continue
            cx += math.sin(angle) * .89 * size * width / 200
            cy -= math.cos(angle) * .89 * size * width / 200
        if not 0 <= cx <= width or not 0 <= cy <= canvas_height or aspect > 4:
            retained += 1
            continue
        item = dict(DEFAULT, id='atlas_' + hashlib.sha256(str(key).encode()).hexdigest()[:24],
            kind='door' if is_door else 'path', name=('Atlas door' if is_door else 'Atlas wall'),
            x=cx / width * 100, y=cy / canvas_height * 100, size=size, aspect=aspect,
            angle=math.degrees(angle), height=2 / (.3048 if local_unit == 'ft' else 1),
            points=[] if is_door else [[-length / (size * width / 100 * aspect), 0], [length / (size * width / 100 * aspect), 0]],
            door_state='secret' if wall['type'] == 'secret-door' else ('locked' if wall.get('locked') else 'closed' if wall.get('closed', True) else 'open'))
        objects.append(item)
    for key, light in native_lights.items():
        if not isinstance(light, dict):
            raise ValueError('Damaged Atlas light')
        if mixed_lights and light.get('hidden'):
            retained += 1
            continue
        emission = light.get('emission') or {}
        if not isinstance(emission, dict):
            raise ValueError('Damaged Atlas light emission')
        if emission.get('darkness') or 0 < _number(emission.get('angle', 360)) < 360 or light.get('activeBelowAmbient') is not None:
            retained += 1
            continue
        x = (left + _number(light.get('x')) * scale) / width * 100
        y = (top + _number(light.get('y')) * scale) / canvas_height * 100
        radius = max(_number(emission.get('bright', 0)), _number(emission.get('dim', 0))) * cell_px / distance * scale / width * 100
        if not 0 <= x <= 100 or not 0 <= y <= 100 or not .5 <= radius <= 100:
            retained += 1
            continue
        lights.append(dict(LIGHT_DEFAULT, id='atlas_' + hashlib.sha256(str(key).encode()).hexdigest()[:24],
            name='Atlas light', x=x, y=y, radius=radius, intensity=min(1., max(0., _number(emission.get('intensity', 1)))),
            color=emission.get('color', '#ffd58a')))
    extra = sum(len(native_objects.get(key) or {}) for key in ('tokens', 'fog', 'texts', 'drawings', 'lightZones'))
    if extra or retained:
        warnings.append(f'{extra + retained} Atlas elements remain in the original collection. Tokens, fog, drawings, light zones, directional walls and special lights are not converted.')
    notes, paths = [], set()
    note_bytes, loaded_pins = 0, 0
    for pin in (native_objects.get('pins') or {}).values():
        if not isinstance(pin, dict):
            raise ValueError('Damaged Atlas note pin')
        path = pin.get('notePath')
        if isinstance(path, str) and path in files and len(files[path]) <= MAX_DISPLAY_NOTE_BYTES and len(notes) < MAX_DISPLAY_NOTES and note_bytes + len(files[path]) * 3 <= MAX_DISPLAY_TEXT_BYTES:
            note_bytes += len(files[path]) * 3
            loaded_pins += 1
            paths.add(path)
            notes.append(dict(name=str(pin.get('label') or Path(path).stem)[:120],
                              text=files[path].decode('utf-8', errors='replace'),
                              x=(left + _number(pin.get('x', 0)) * scale) / width * 100,
                              y=(top + _number(pin.get('y', 0)) * scale) / canvas_height * 100))
    # Scene-owned notes without a pin (for example the map's scale/GM guide)
    # are useful too; do not attach unrelated notes from a multi-scene bundle.
    names = {asset.get('notePath'): str(asset.get('name') or 'Atlas note')[:120]
             for asset in manifest['assets'] if isinstance(asset, dict) and asset.get('type') == 'note'
             and isinstance(asset.get('notePath'), str)}
    for file in manifest['files']:
        path = file['vaultPath']
        if (file.get('role') == 'linked-note' and choice['owner'] in (file.get('owners') or [])
                and path not in paths and path.endswith('.md') and len(files[path]) <= MAX_DISPLAY_NOTE_BYTES
                and len(notes) < MAX_DISPLAY_NOTES and note_bytes + len(files[path]) * 3 <= MAX_DISPLAY_TEXT_BYTES):
            note_bytes += len(files[path]) * 3
            notes.append(dict(name=names.get(path, Path(path).stem), text=files[path].decode('utf-8', errors='replace'), x=None, y=None))
    if len(native_objects.get('pins') or {}) > loaded_pins:
        warnings.append('Some note pins are available only in the original collection; the scene shows up to 2,000 bundled text notes within 16 MiB.')
    darkness = min(.95, max(0., 1 - _number((native.get('lighting') or {}).get('ambient', 1))))
    lighting = clean_lighting(dict(LIGHTING, lights=lights, darkness=darkness,
        enabled=bool((native.get('lighting') or {}).get('enabled')) and (not native_lights or mixed_lights)))
    source = dict(version=1, archive=encoded, scene_path=scene_path, notes=notes, warnings=warnings)
    return choice['name'], dict(scene=scene, reference=reference, objects=clean_objects(objects), lighting=lighting), source


def read(folder):
    path = Path(folder) / FILENAME
    if not path.exists():
        return None
    if path.is_symlink() or path.stat().st_size > (MAX_ARCHIVE + 2) // 3 * 4 + 64 * 1024 * 1024:
        raise ValueError('Damaged Atlas source snapshot')
    source = json.loads(path.read_text(encoding='utf-8'))
    if not isinstance(source, dict) or source.get('version') != 1:
        raise ValueError('Unsupported Atlas source snapshot')
    # Rebuild the display data from the archive, rather than trusting a backup's
    # independently supplied notes or warnings.
    _, _, canonical = prepare(source.get('archive'), source.get('scene_path'))
    return canonical


def import_scene(encoded, scene_path, *, link=None):
    name, appearance, source = prepare(encoded, scene_path)
    from .scene_projects import create
    return create(name, appearance['scene']['canvas'], link=link, atlas_source=source,
                  imported_appearance=appearance)
