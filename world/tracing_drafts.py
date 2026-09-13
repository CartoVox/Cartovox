"""Durable, versioned coastline tracing sessions, independent of browser storage."""
from __future__ import annotations

import base64
import io
import json
import math
import re
import threading
from datetime import datetime, timezone
from pathlib import Path

from PIL import Image

from .manifest import atomic_write_json
from .paths import data_root

MAX_DRAFT_BYTES = 96 * 1024 * 1024
MAX_POINTS = 1_000_000
_LOCK = threading.RLock()


class DraftConflict(ValueError):
    pass


def _id(value):
    if not isinstance(value, str) or not re.fullmatch(r'[a-f0-9]{32}', value):
        raise ValueError('Invalid tracing draft ID')
    return value


def _number(value, low, high):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or not low <= value <= high:
        raise ValueError('Invalid tracing draft coordinates or settings')
    return value


def validate_draft(raw, *, saved_source=None):
    """Strictly validate before replacing either a file or a live tracing session."""
    if not isinstance(raw, dict) or raw.get('format') != 'cartovox-tracing-draft' or raw.get('version') != 1:
        raise ValueError('Choose a CartoVox tracing draft (.cartovox-trace.json), version 1')
    width = _number(raw.get('source_width'), 8, 40000)
    height = _number(raw.get('source_height'), 8, 40000)
    if width * height > 80_000_000 or int(width) != width or int(height) != height:
        raise ValueError('The draft reference image is too large')
    points_left = MAX_POINTS

    def polygon(value, active=False):
        nonlocal points_left
        if not isinstance(value, dict) or value.get('kind') not in ('land', 'water'):
            raise ValueError('Invalid tracing outline')
        points = value.get('points')
        if not isinstance(points, list) or len(points) < (1 if active else 3):
            raise ValueError('Invalid tracing outline points')
        points_left -= len(points)
        if points_left < 0:
            raise ValueError('The draft exceeds one million points including undo history')
        clean = []
        for point in points:
            if not isinstance(point, list) or len(point) != 2:
                raise ValueError('Invalid tracing point')
            # Existing freehand drawing permits points just outside the image.
            clean.append([_number(point[0], -width * 10, width * 11),
                          _number(point[1], -height * 10, height * 11)])
        return {'kind': value['kind'], 'points': clean}

    def polygons(values):
        if not isinstance(values, list) or len(values) > 4096:
            raise ValueError('The draft exceeds 4096 outlines')
        return [polygon(value) for value in values]

    result = dict(format='cartovox-tracing-draft', version=1,
                  name=str(raw.get('name') or 'Untitled map')[:200],
                  source_width=int(width), source_height=int(height),
                  polygons=polygons(raw.get('polygons')),
                  active=polygon(raw['active'], True) if raw.get('active') is not None else None)
    for key in ('history', 'future'):
        values = raw.get(key, [])
        if not isinstance(values, list) or len(values) > 20:
            raise ValueError('A draft can carry up to 20 undo and redo steps')
        result[key] = [{'polygons': polygons(value.get('polygons'))} for value in values if isinstance(value, dict)]
        if len(result[key]) != len(values):
            raise ValueError('Invalid tracing undo history')
    view = raw.get('view') or {}
    if not isinstance(view, dict):
        raise ValueError('Invalid tracing view')
    result['view'] = dict(zoom=_number(view.get('zoom', 1), .001, 100),
                          x=_number(view.get('x', 0), -1e8, 1e8),
                          y=_number(view.get('y', 0), -1e8, 1e8))
    tool = raw.get('tool', 'land')
    if tool not in ('land', 'water', 'edit', 'pan'):
        raise ValueError('Invalid tracing tool')
    result.update(tool=tool, opacity=_number(raw.get('opacity', .55), .05, 1),
                  magnetic=raw.get('magnetic') is True,
                  smoothing=_number(raw.get('smoothing', .75), .25, 2),
                  min_area=_number(raw.get('min_area', 1), 1, 1000))
    for key in ('source_data_url', 'land_mask_data_url'):
        url = raw.get(key, '')
        if not isinstance(url, str):
            raise ValueError('Invalid draft reference image')
        if not url and key == 'land_mask_data_url':
            result[key] = ''
            continue
        if (key == 'source_data_url' and saved_source is not None
                and url == saved_source.get(key)
                and width == saved_source.get('source_width')
                and height == saved_source.get('source_height')):
            # Subsequent autosaves cannot change the embedded source. Avoid
            # decoding a large PNG every second; reads and file loads validate it.
            result[key] = url
            continue
        header, _, encoded = url.partition(',')
        if header not in ('data:image/png;base64', 'data:image/jpeg;base64', 'data:image/webp;base64',
                          'data:image/bmp;base64', 'data:image/gif;base64'):
            raise ValueError('Drafts must embed a PNG, JPEG, WebP, BMP or GIF reference image')
        try:
            payload = base64.b64decode(encoded, validate=True)
            with Image.open(io.BytesIO(payload)) as image:
                if image.width * image.height > 80_000_000:
                    raise ValueError('Draft reference image is too large')
                dimensions = image.size[::-1] if image.getexif().get(274) in (5, 6, 7, 8) else image.size
                if key == 'source_data_url' and dimensions != (width, height):
                    raise ValueError('Draft coordinates do not match its reference image')
            with Image.open(io.BytesIO(payload)) as check:
                check.verify()
        except (OSError, Image.DecompressionBombError, ValueError) as exc:
            raise ValueError('The draft reference image is damaged or does not match its coordinates') from exc
        result[key] = url
    if len(json.dumps(result, ensure_ascii=False).encode()) > MAX_DRAFT_BYTES:
        raise ValueError('Tracing drafts must be smaller than 96 MB')
    return result


def _folder():
    return Path(data_root()) / 'tracing-drafts'


def _read(identifier):
    path = _folder() / (_id(identifier) + '.json')
    if path.stat().st_size > MAX_DRAFT_BYTES:
        raise ValueError('Tracing draft exceeds 96 MB')
    raw = json.loads(path.read_text(encoding='utf-8'))
    if (not isinstance(raw, dict) or raw.get('id') != identifier
            or type(raw.get('revision')) is not int or raw['revision'] < 1
            or not isinstance(raw.get('name'), str)
            or not isinstance(raw.get('saved_at'), str)):
        raise ValueError('Tracing draft metadata is damaged')
    return raw


def draft_action(body):
    """Serialize saves and reject stale clients rather than overwriting newer work."""
    action = body.get('action')
    with _LOCK:
        if action == 'list':
            rows, damaged = [], 0
            for path in _folder().glob('*.json'):
                try:
                    raw = _read(path.stem)
                    rows.append({key: raw[key] for key in ('id', 'name', 'revision', 'saved_at')})
                except (OSError, ValueError, KeyError):
                    damaged += 1
            return {'drafts': sorted(rows, key=lambda r: r['saved_at'], reverse=True), 'damaged': damaged}
        if action == 'validate':
            return {'draft': validate_draft(body.get('draft'))}
        identifier = _id(body.get('id'))
        if action == 'read':
            raw = _read(identifier)
            return {'draft': dict(validate_draft(raw), **{key: raw[key] for key in ('id', 'revision', 'saved_at')})}
        if action != 'save':
            raise ValueError('Unknown tracing draft action')
        path = _folder() / (identifier + '.json')
        old = _read(identifier) if path.exists() else None
        revision = old['revision'] if old else 0
        if body.get('revision', 0) != revision:
            raise DraftConflict('This draft was updated in another window. Save a draft file to keep your edits, then reopen the saved draft.')
        raw = body.get('draft')
        if not isinstance(raw, dict):
            raise ValueError('Invalid tracing draft')
        if old:
            # Image payloads need only cross the local connection once per draft.
            raw = dict(raw, source_data_url=old['source_data_url'])
        draft = validate_draft(raw, saved_source=old)
        draft.update(id=identifier, revision=revision + 1, saved_at=datetime.now(timezone.utc).isoformat())
        atomic_write_json(str(path), draft, compact=True)
        return {key: draft[key] for key in ('id', 'revision', 'saved_at')}
