"""Editable world drawings on disk, independent of a browser's origin/cache.

Autosaves update one draft with optimistic revisions. Explicit saves create
independent copies, so clearing a canvas never erases an exported drawing.
Copies the app takes on its own (before clearing or tracing, beside a drawing
export, a recovered browser cache) are backups: only the newest few are kept,
because each one can be as large as the drawing. Drafts and copies the author
saved stay until the author deletes them. Unreadable records are reported and
left untouched.
"""
from __future__ import annotations

import base64
import io
import json
import math
import re
import threading
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
from PIL import Image

from .manifest import atomic_write_json
from .paths import data_root

MAX_DRAFT_BYTES = 96 * 1024 * 1024
MAX_CELLS = 3072 * 1536
KINDS = ('draft', 'saved', 'backup')
# A full-size drawing copy is about 38 MB; the newest backups are what an
# author reaches for after an unwanted clear, trace or recovery.
BACKUPS_KEPT = 5
_LOCK = threading.RLock()


class DraftConflict(ValueError):
    pass


def _id(value):
    if not isinstance(value, str) or not re.fullmatch(r'[a-f0-9]{32}', value):
        raise ValueError('Invalid drawing ID')
    return value


def validate_text(text, *, allow_previous=True):
    if not isinstance(text, str) or len(text.encode('utf-8')) > MAX_DRAFT_BYTES:
        raise ValueError('Drawing drafts must be smaller than 96 MB')
    raw = json.loads(text)
    if not isinstance(raw, dict) or type(raw.get('version')) is not int or raw['version'] not in (1, 2, 3, 4):
        raise ValueError('Choose a CartoVox drawing draft')
    previous = raw.get('drawing_before_trace')
    if previous is not None:
        if not allow_previous:
            raise ValueError('Drawing recovery copies cannot be nested')
        validate_text(previous, allow_previous=False)
    width, height = raw.get('width'), raw.get('height')
    if (type(width) is not int or type(height) is not int or width < 16 or height < 8
            or width > 3072 or height > 1536 or width * height > MAX_CELLS):
        raise ValueError('Invalid drawing dimensions')
    cells = width * height
    layers = {'field': cells, 'cover': cells, 'biomes': cells, 'field_float32': cells * 4}
    for key, size in layers.items():
        encoded = raw.get(key)
        if key != 'field' and encoded is None:
            continue
        label = 'biome layer' if key == 'biomes' else key
        if not isinstance(encoded, str):
            raise ValueError(f'Invalid drawing {label}')
        try:
            data = base64.b64decode(encoded, validate=True)
        except ValueError as exc:
            raise ValueError(f'Invalid drawing {label}') from exc
        if len(data) != size:
            raise ValueError(f'Drawing {label} does not match its dimensions')
        if key == 'field_float32':
            heights = np.frombuffer(data, dtype='<f4')
            if not np.isfinite(heights).all() or (heights < 0).any() or (heights > 1).any():
                raise ValueError('Invalid drawing heights')
    # Bound all author objects, including unfinished outlines; retain their
    # supported properties rather than silently dropping an author's edits.
    budget = [1_000_000]

    def check(value, depth=0):
        budget[0] -= 1
        if budget[0] < 0 or depth > 12:
            raise ValueError('Drawing has too many objects')
        if isinstance(value, dict):
            for key, child in value.items():
                if not isinstance(key, str) or len(key) > 100:
                    raise ValueError('Invalid drawing object')
                check(child, depth + 1)
        elif isinstance(value, list):
            for child in value:
                check(child, depth + 1)
        elif isinstance(value, float) and not math.isfinite(value):
            raise ValueError('Invalid drawing coordinates')
        elif isinstance(value, str) and len(value) > 4000:
            raise ValueError('Drawing label is too long')

    for key, value in raw.items():
        if key not in layers and key not in ('reference', 'detection', 'drawing_before_trace'):
            check(value)
    if raw.get('detection') is not None:
        from .tracing_drafts import _detection
        _detection(raw['detection'])
    pending = raw.get('pending', {})
    if not isinstance(pending, dict):
        raise ValueError('Invalid unfinished drawing objects')
    for shape in pending.values():
        if shape is None:
            continue
        if not isinstance(shape, dict) or not isinstance(shape.get('points'), list) or not 1 <= len(shape['points']) <= 4096:
            raise ValueError('Invalid unfinished drawing outline')
        for point in shape['points']:
            if (not isinstance(point, list) or len(point) != 2
                    or any(type(value) not in (int, float) or not math.isfinite(value) for value in point)):
                raise ValueError('Invalid unfinished drawing coordinates')
    reference = raw.get('reference')
    if reference:
        if not isinstance(reference, str):
            raise ValueError('Invalid drawing reference')
        header, _, encoded = reference.partition(',')
        if header not in ('data:image/png;base64', 'data:image/jpeg;base64', 'data:image/webp;base64',
                          'data:image/bmp;base64', 'data:image/gif;base64'):
            raise ValueError('Drawing reference image format is unsupported')
        try:
            payload = base64.b64decode(encoded, validate=True)
            with Image.open(io.BytesIO(payload)) as image:
                if image.width * image.height > 160_000_000:
                    raise ValueError('Drawing reference is too large')
                image.verify()
        except (OSError, ValueError, Image.DecompressionBombError) as exc:
            raise ValueError('Drawing reference is damaged') from exc
    return raw


def _folder():
    folder = Path(data_root()) / 'drawing-drafts'
    if folder.is_symlink():
        raise ValueError('Drawing folder must not be a symbolic link')
    return folder


def _read(identifier):
    path = _folder() / (_id(identifier) + '.json')
    if path.is_symlink() or path.stat().st_size > MAX_DRAFT_BYTES:
        raise ValueError('Drawing file is unreadable or too large')
    raw = json.loads(path.read_text(encoding='utf-8'))
    if (not isinstance(raw, dict) or raw.get('id') != identifier
            or type(raw.get('revision')) is not int or raw['revision'] < 1
            or raw.get('kind') not in KINDS
            or not isinstance(raw.get('text'), str)
            or not isinstance(raw.get('name'), str)
            or not isinstance(raw.get('saved_at'), str)):
        raise ValueError('Drawing metadata is damaged')
    return raw


def _drawing_files():
    # A save in progress writes a hidden temporary file beside the drawings.
    return [path for path in _folder().glob('*.json') if not path.name.startswith('.')]


def _miniature(drawing):
    """Sample the compact height channel. Avoid another full-size surface."""
    from io import BytesIO
    from PIL import Image

    size = drawing['width'], drawing['height']
    field = np.frombuffer(base64.b64decode(drawing['field']), dtype=np.uint8).reshape(size[::-1])
    y = np.linspace(0, size[1] - 1, 48, dtype=int)
    x = np.linspace(0, size[0] - 1, 96, dtype=int)
    heights = field[np.ix_(y, x)]
    palette = np.array([[28, 67, 100], [53, 118, 153], [121, 159, 108],
                        [174, 153, 111], [238, 233, 215]], dtype=np.uint8)
    out = BytesIO()
    Image.fromarray(palette[np.digitize(heights, [95, 128, 155, 198])]).save(out, 'PNG')
    return 'data:image/png;base64,' + base64.b64encode(out.getvalue()).decode('ascii')


def _listing():
    """Every readable drawing, newest first. Validating a full-size drawing
    takes a moment, so this runs without the lock: saves are atomic renames,
    and a file deleted meanwhile is simply no longer listed."""
    rows, damaged = [], 0
    for path in _drawing_files():
        try:
            raw = _read(path.stem)
            drawing = validate_text(raw['text'])
        except FileNotFoundError:
            continue
        except (OSError, ValueError, TypeError, KeyError):
            damaged += 1
            continue
        rows.append(dict({key: raw[key] for key in ('id', 'name', 'revision', 'saved_at', 'kind')},
                         width=drawing['width'], height=drawing['height'],
                         source_name=str(drawing.get('source_name') or '')[:200],
                         thumbnail=_miniature(drawing)))
    return sorted(rows, key=lambda row: row['saved_at'], reverse=True), damaged


def _prune_backups():
    """Keep only the newest backups. Backups are immutable, so reading them
    outside the lock cannot race a save."""
    backups = []
    for path in _drawing_files():
        try:
            raw = _read(path.stem)
        except (OSError, ValueError, TypeError, KeyError):
            continue
        if raw['kind'] == 'backup':
            backups.append((raw['saved_at'], path))
    for _saved_at, path in sorted(backups, reverse=True)[BACKUPS_KEPT:]:
        with _LOCK:
            path.unlink(missing_ok=True)


def drawing_action(body):
    # Reads and validation take no lock: saves are atomic renames, and only
    # the revision check and the write itself must not interleave.
    action = body.get('action')
    if action == 'list':
        rows, damaged = _listing()
        return {'drafts': rows, 'damaged': damaged}
    if action == 'validate':
        validate_text(body.get('text'))
        return {'text': body['text']}
    identifier = _id(body.get('id'))
    if action == 'read':
        raw = _read(identifier)
        validate_text(raw['text'])
        return {'draft': raw}
    if action not in ('save', 'delete'):
        raise ValueError('Unknown drawing action')
    saved = _write(action, identifier, body)
    if action == 'save' and saved['kind'] == 'backup':
        _prune_backups()
    return saved


def _write(action, identifier, body):
    with _LOCK:
        path = _folder() / (identifier + '.json')
        if action == 'delete':
            if path.is_symlink() or not path.exists():
                raise FileNotFoundError(identifier)
            path.unlink()
            return {'id': identifier, 'deleted': True}
        old = _read(identifier) if path.exists() else None
        revision = old['revision'] if old else 0
        if type(body.get('revision', 0)) is not int:
            raise DraftConflict('This drawing changed in another window. Save a copy to keep your edits.')
        if old is None and body.get('revision', 0) > 0:
            # Deleted since it was opened: not a conflict, nothing newer exists.
            raise FileNotFoundError(identifier)
        if body.get('revision', 0) != revision:
            raise DraftConflict('This drawing changed in another window. Save a copy to keep your edits.')
        text = body.get('text')
        validate_text(text)
        kind = body.get('kind', 'draft')
        if kind not in KINDS or (old and old['kind'] != 'draft'):
            raise ValueError('Saved drawings are kept as separate copies')
        raw = dict(id=identifier, revision=revision + 1, text=text, kind=kind,
                   name=str(body.get('name') or 'Untitled drawing').strip()[:200] or 'Untitled drawing',
                   saved_at=datetime.now(timezone.utc).isoformat())
        if len(json.dumps(raw, ensure_ascii=False).encode('utf-8')) > MAX_DRAFT_BYTES:
            raise ValueError('Drawing drafts must be smaller than 96 MB')
        atomic_write_json(str(path), raw, compact=True)
        return {key: raw[key] for key in ('id', 'revision', 'saved_at', 'kind', 'name')}
