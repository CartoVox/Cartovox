"""Saved world material for native Atlas maps, linked notes and a lossless return."""
from __future__ import annotations

import io
import json
import math
from pathlib import Path
import re
import tempfile

from PIL import Image

from .manifest import read_json

MAX_MAPS = 512
MAX_NOTES = 20_000
MAX_BUNDLE = 512 * 1024 * 1024
INDEX = 'cartovox-world-index'


def project_point(lat, lon, metadata, sheet=None):
    """Original coordinates on the exported image, never a hex's midpoint."""
    if sheet is None:
        from .foundry_module import point
        return point(lat, lon, metadata['bounds'], metadata['width_px'], metadata['height_px'])
    region = sheet['region']
    offset = (float(lon) - region['west']) % 360
    if not region['south'] <= lat <= region['north'] or offset > region['east'] - region['west']:
        return None
    degree = 2 * math.pi * sheet['radius_km'] / 360
    squeeze = max(math.cos(math.radians(sheet['middle_latitude'])), .05)
    width = metadata['hex_width_px']
    x = offset * degree * squeeze / sheet['size_km'] * width + width / 2
    y = (region['north'] - lat) * degree / sheet['size_km'] * width + width / math.sqrt(3)
    return (x, y) if 0 <= x < metadata['width_px'] and 0 <= y < metadata['height_px'] else None


def _picture(path):
    """Atlas's native map ceiling; the project attachment keeps original bytes."""
    with Image.open(path) as image:
        scale = min(1., 8192 / max(image.size), math.sqrt(32_000_000 / (image.width * image.height)))
        if scale == 1 and image.format == 'PNG':
            image.verify()
            return path.read_bytes()
        if scale < 1:
            image = image.resize((max(1, int(image.width * scale)), max(1, int(image.height * scale))), Image.Resampling.LANCZOS)
        image = image.convert('RGBA' if 'A' in image.getbands() or 'transparency' in image.info else 'RGB')
        output = io.BytesIO()
        image.save(output, 'PNG')
        return output.getvalue()


def capture(world_dir, *, sheet, map_metadata):
    from .gazetteer import build_gazetteer_index, build_gazetteer_entry, bulk_world
    from .foundry_module import _dossier_html
    from .project_backup import export_project_backup
    root = Path(world_dir)
    notes, entities, pins, maps = [], [], [], []
    summary = read_json(str(root/'world_summary.json'), {}) or {}
    lore = read_json(str(root/'world_lore.json'), {}) or {}

    def note(key, name, text, **extra):
        notes.append(dict(key=key, name=str(name), text=text, **extra))

    # The complete Gazetteer includes every individual settlement/landmark,
    # not just the majority owner and names which happened to fall in a hex.
    with bulk_world(str(root)) as world:
        for entry in build_gazetteer_index(str(root)).get('entries', []):
            key = entry['id']
            dossier = build_gazetteer_entry(str(root), key, world=world)
            links = '\n\n' + '\n'.join('[[' + row['id'] + '|' + str(row.get('name') or row['id']) + ']]'
                for row in dossier.get('related', []) if row.get('id'))
            note(key, entry.get('name') or key, _dossier_html(dossier) + links, html=True, source_record=entry)
            entities.append(dict(entry, note_key=key))
            if entry.get('lat') is not None and entry.get('lon') is not None:
                position = project_point(entry['lat'], entry['lon'], map_metadata, sheet)
                if position:
                    pins.append(dict(key=key, journal=key, text=entry.get('name') or key,
                        x=position[0], y=position[1], priority=-1 if entry.get('kind') == 'cities' else 1))
    existing = {row['key'] for row in notes}
    for identity, name in (summary.get('names', {}).get('realms') or {}).items():
        key = 'realms:' + identity
        if key not in existing:
            note(key, name, 'Original realm ID: `' + identity + '`\n\n' +
                 json.dumps((summary.get('realm_geography') or {}).get(identity, {}), ensure_ascii=False, indent=2))
            entities.append(dict(id=key, name=name, kind='realms', note_key=key))
    # Every structured section travels, including cultures, religions,
    # diplomacy, trade, markets and history when the source world has them.
    for section, value in lore.items():
        if isinstance(value, (dict, list)) and value:
            note('records:' + section, section.replace('_', ' ').title(),
                 'Original structured records (IDs and relationships retained):\n\n```json\n' +
                 json.dumps(value, ensure_ascii=False, indent=2) + '\n```')
            if isinstance(value, list):
                for index, row in enumerate(value):
                    if isinstance(row, dict) and (row.get('id') or row.get('name')):
                        key = 'lore:' + section + ':' + str(row.get('id') or index)
                        note(key, row.get('name') or row.get('id') or section,
                             json.dumps(row, ensure_ascii=False, indent=2), source_record=row)
                        entities.append(dict(id=key, name=row.get('name') or row.get('id'), kind=section, note_key=key))
    for filename in ('historical_map.json', 'history_pins.json', 'chronicle.json',
                     'lore_overrides.json', 'entity_identities.json', 'roll_tables.json',
                     'transport_source.json', 'markets.json', 'regiments.json', 'diplomacy.json'):
        value = read_json(str(root/filename), None)
        if value:
            note('records:' + filename, Path(filename).stem.replace('_', ' ').title(),
                 '```json\n' + json.dumps(value, ensure_ascii=False, indent=2) + '\n```')
    for folder in ('codex', 'handbooks', 'writing'):
        directory = root/folder
        if directory.is_symlink():
            raise ValueError('Atlas material must stay inside its world')
        for path in sorted(directory.rglob('*.md')) if directory.is_dir() else []:
            if path.is_symlink():
                raise ValueError('Atlas notes cannot be linked files')
            relative = path.relative_to(root).as_posix()
            note('source:' + relative, path.stem.replace('_', ' '), path.read_text(encoding='utf-8'), source_path=relative)
    for filename in ('WORLDBOOK.md', 'notes.md'):
        if (root/filename).is_file():
            note('source:' + filename, Path(filename).stem, (root/filename).read_text(encoding='utf-8'), source_path=filename)
    pictures = [p for p in root.iterdir() if re.fullmatch(r'\d{2}_.+\.(?:png|webp|jpg|jpeg)', p.name, re.I)]
    for folder in ('plates', 'city_plans'):
        directory = root/folder
        if directory.is_symlink():
            raise ValueError('Atlas maps cannot be linked directories')
        pictures.extend(p for p in directory.glob('*') if p.suffix.lower() in {'.png', '.webp', '.jpg', '.jpeg'})
    if len(pictures) > MAX_MAPS or len(notes) + 1 > MAX_NOTES:
        raise ValueError('The world exceeds 512 maps or 20,000 reference notes. Export the project backup separately or turn off world material.')
    bytes_used = 0
    for path in sorted(pictures):
        if path.is_symlink():
            raise ValueError('Atlas maps cannot be linked files')
        data = _picture(path)
        bytes_used += len(data)
        if bytes_used > MAX_BUNDLE:
            raise ValueError('World pictures exceed 512 MiB; turn off world material and export a project backup separately.')
        maps.append(dict(key=path.relative_to(root).as_posix(), name=path.stem.replace('_', ' '), image=data))
    # This is the existing project-backup contract, including scenes and
    # authored state. Write outside the world so export cannot mutate it.
    with tempfile.TemporaryDirectory(prefix='cartovox-atlas-world-') as temporary:
        backup = export_project_backup(str(root), include_cache=True,
            output_path=str(Path(temporary)/'world.cartovox'), include_vtt_exports=False)
        if Path(backup).stat().st_size + bytes_used > MAX_BUNDLE:
            raise ValueError('World material exceeds 512 MiB; turn it off and export a project backup separately.')
        backup_bytes = Path(backup).read_bytes()
    note(INDEX, 'World index',
         'This collection includes individual places, all realms, structured world records, saved maps and author text. '
         'Atlas maps, notes, pins and route strokes are editable. Cultures, religions, politics and history remain '
         'structured reference records; Atlas does not run CartoVox simulations.\n\n'
         'The attached original project restores in CartoVox through Import project backup, including when '
         'you choose this collection ZIP. Atlas edits stay in Atlas; the original project is a snapshot.\n\n'
         + '\n'.join('- [[' + row['key'] + '|' + row['name'] + ']]' for row in notes))
    return dict(notes=notes, maps=maps, entities=entities,
                pins=pins,
                backup=backup_bytes, routes=routes(root, map_metadata, sheet),
                counts=dict(maps=len(maps), notes=len(notes), entities=len(entities)))


def routes(root, metadata, sheet):
    """Native pen strokes, never visibility walls; original topology is in the backup."""
    source = read_json(str(root/'transport_source.json'), {}) or read_json(str(root/'atlas_source.json'), {}) or {}
    values = source.get('settlement') or {}
    grid = source.get('grid') or read_json(str(root/'world_config.json'), {}) or {}
    width, height = grid.get('width', 0), grid.get('height', 0)
    strokes = []
    paths = []
    for kind, color in (('roads', '#bb8855'), ('sea_lanes', '#569db7'), ('railways', '#777777'),
                        ('river_services', '#1f8ea3')):
        for index, path in enumerate(values.get(kind) or []):
            if width and height:
                paths.append((kind, color, [(90-(row+.5)*180/height, -180+(col+.5)*360/width) for row,col in path]))
    if not paths:
        features = read_json(str(root/'world_features.geojson'), {}) or {}
        for feature in features.get('features', []):
            kind = str((feature.get('properties') or {}).get('type') or '').lower()
            if not any(value in kind for value in ('road', 'sea lane', 'railway', 'river service')):
                continue
            geometry = feature.get('geometry') or {}
            lines = [geometry.get('coordinates') or []] if geometry.get('type') == 'LineString' else geometry.get('coordinates') or []
            for line in lines:
                paths.append((kind, '#1f8ea3' if 'river service' in kind else '#569db7' if 'sea' in kind else '#bb8855', [(lat,lon) for lon,lat in line]))
    for index,(kind,color,path) in enumerate(paths):
        segment = []
        def flush():
            if len(segment) >= 2:
                strokes.append(dict(id=f'{kind}-{index}-{len(strokes)}', kind='drawing', type='pen',
                    timestamp=0, points=list(segment), color=color, width=2, opacity=.8))
            segment.clear()
        for lat,lon in path:
            p = project_point(lat, lon, metadata, sheet)
            if p is None or segment and abs(p[0]-segment[-1]['x']) > metadata['width_px']/2:
                flush()
            if p is not None:
                segment.append(dict(x=p[0], y=p[1]))
        flush()
    return strokes
