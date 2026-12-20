"""Durable, versioned coastline tracing sessions, independent of browser storage."""
from __future__ import annotations

import base64
import io
import json
import math
import os
import re
import threading
from datetime import datetime, timezone
from pathlib import Path

from PIL import Image

from .import_limits import TRACING_DRAFT_BYTES
from .manifest import atomic_write_json
from .paths import data_root

#: The trace plus the largest picture the importer accepts (import_limits.py):
#: any map that can be imported can be kept as a draft while it is traced.
MAX_DRAFT_BYTES = TRACING_DRAFT_BYTES
_DRAFT_MB = MAX_DRAFT_BYTES // (1024 * 1024)
MAX_POINTS = 1_000_000
_LOCK = threading.RLock()
# The coastline panel's ways of reading a picture (world/outline_detection.py).
DETECTION_MODES = ('auto', 'colour', 'line-art', 'drawn-outline', 'light-land', 'dark-land', 'alpha')
# The panel reads at most 2048 px on the long side; leave room, refuse giants.
MAX_DETECTION_EDGE = 4096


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


def _detection(raw):
    """The coastline panel's settings, marks and painted corrections.

    Painting corrects only the detection preview, and a draft that left it
    out lost every correction when the window closed. The detection itself
    is not stored: the same picture, settings and marks read the same way.
    """
    if not isinstance(raw, dict):
        raise ValueError('Invalid coastline detection settings')
    mode = raw.get('mode', 'auto')
    if mode not in DETECTION_MODES:
        raise ValueError('Invalid coastline detection mode')
    width = _number(raw.get('width'), 8, MAX_DETECTION_EDGE)
    height = _number(raw.get('height'), 8, MAX_DETECTION_EDGE)
    gaps = _number(raw.get('close_gaps', 1), 0, 3)
    if int(width) != width or int(height) != height or int(gaps) != gaps:
        raise ValueError('Invalid coastline detection settings')
    samples = raw.get('samples', [])
    if not isinstance(samples, list) or len(samples) > 64:
        raise ValueError('A draft can carry up to 64 detection marks')
    marks = []
    for sample in samples:
        if not isinstance(sample, dict) or sample.get('kind') not in ('land', 'water'):
            raise ValueError('Invalid detection mark')
        marks.append({'x': _number(sample.get('x'), 0, 1), 'y': _number(sample.get('y'), 0, 1),
                      'kind': sample['kind']})
    url = raw.get('corrections_data_url', '')
    if not isinstance(url, str):
        raise ValueError('Invalid painted corrections')
    if url:
        header, _, encoded = url.partition(',')
        if header != 'data:image/png;base64':
            raise ValueError('Painted corrections must be a PNG')
        try:
            payload = base64.b64decode(encoded, validate=True)
            with Image.open(io.BytesIO(payload)) as image:
                if image.size != (int(width), int(height)):
                    raise ValueError('Painted corrections do not match the detection size')
            with Image.open(io.BytesIO(payload)) as check:
                check.verify()
        except (OSError, Image.DecompressionBombError, ValueError) as exc:
            raise ValueError('The painted corrections are damaged or do not match the detection size') from exc
    return {'mode': mode, 'sensitivity': _number(raw.get('sensitivity', 35), 0, 100),
            'close_gaps': int(gaps), 'min_area': _number(raw.get('min_area', 4), 1, 1000),
            'invert': raw.get('invert') is True, 'cleanup': raw.get('cleanup') is not False,
            'samples': marks, 'width': int(width), 'height': int(height),
            'corrections_data_url': url}


def contents(raw):
    """What a draft holds, for the list: an empty draft should read as empty."""
    polygons = [p for p in raw.get('polygons') or [] if isinstance(p, dict)]
    detection = raw.get('detection') if isinstance(raw.get('detection'), dict) else {}
    samples = detection.get('samples')
    return {'land': sum(1 for p in polygons if p.get('kind') == 'land'),
            'water': sum(1 for p in polygons if p.get('kind') == 'water'),
            'open': raw.get('active') is not None,
            'corrections': bool(detection.get('corrections_data_url')),
            'marks': len(samples) if isinstance(samples, list) else 0}


#: The largest reference picture dimensions a tracing draft allows (supports
#: 16384x8192 = 134 MP maps and beyond while bounding runaway inputs).
MAX_DRAFT_PIXELS = 200_000_000
MAX_DRAFT_EDGE = 65536
#: Allowed MIME prefixes for embedded or referenced draft images.
_DATA_URL_MIMES = {
    'data:image/png;base64': ('image/png', '.png'),
    'data:image/jpeg;base64': ('image/jpeg', '.jpg'),
    'data:image/webp;base64': ('image/webp', '.webp'),
    'data:image/bmp;base64': ('image/bmp', '.bmp'),
    'data:image/gif;base64': ('image/gif', '.gif'),
    'data:image/tiff;base64': ('image/tiff', '.tif'),
}


def _check_image_path(path: Path, expected_size: tuple[int, int] | None = None) -> None:
    """Validate an uploaded reference image directly from disk without decoding pixels."""
    import warnings
    try:
        with warnings.catch_warnings():
            warnings.simplefilter('ignore', Image.DecompressionBombWarning)
            with Image.open(path) as image:
                if image.width * image.height > MAX_DRAFT_PIXELS:
                    raise ValueError('Draft reference image is too large')
                dimensions = image.size[::-1] if image.getexif().get(274) in (5, 6, 7, 8) else image.size
                if expected_size is not None and dimensions != expected_size:
                    raise ValueError('Draft coordinates do not match its reference image')
    except (OSError, Image.DecompressionBombError, ValueError) as exc:
        if isinstance(exc, ValueError) and str(exc) in (
            'Draft reference image is too large',
            'Draft coordinates do not match its reference image',
        ):
            raise
        raise ValueError('The draft reference image is damaged or does not match its coordinates') from exc


def validate_draft(raw, *, saved_source=None):
    """Strictly validate before replacing either a file or a live tracing session."""
    from .upload_stream import UploadError, resolve_upload
    if not isinstance(raw, dict) or raw.get('format') != 'cartovox-tracing-draft' or raw.get('version') != 1:
        raise ValueError('Choose a CartoVox tracing draft (.cartovox-trace.json), version 1')
    width = _number(raw.get('source_width'), 8, MAX_DRAFT_EDGE)
    height = _number(raw.get('source_height'), 8, MAX_DRAFT_EDGE)
    if width * height > MAX_DRAFT_PIXELS or int(width) != width or int(height) != height:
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
    if raw.get('detection') is not None:
        result['detection'] = _detection(raw['detection'])
    if raw.get('gaps') is True:
        # A picture combined from several files: its transparency is where no
        # file reached, and the coastline panel reads it that way on resume.
        result['gaps'] = True
    source_upload_id = raw.get('source_upload_id')
    if source_upload_id:
        uid = str(source_upload_id).strip()
        try:
            uploaded = resolve_upload(uid)
        except UploadError as exc:
            raise ValueError('The draft reference image could not be found on this device') from exc
        if not (saved_source is not None and saved_source.get('source_upload_id') == uid
                and width == saved_source.get('source_width')
                and height == saved_source.get('source_height')):
            _check_image_path(uploaded.path, (int(width), int(height)))
        result['source_upload_id'] = uid
        result['source_url'] = f'/api/uploads/{uid}/file'
        result['source_data_url'] = ''
    land_mask_upload_id = raw.get('land_mask_upload_id')
    if land_mask_upload_id:
        muid = str(land_mask_upload_id).strip()
        try:
            uploaded_mask = resolve_upload(muid)
        except UploadError as exc:
            raise ValueError('The draft land mask could not be found on this device') from exc
        if not (saved_source is not None and saved_source.get('land_mask_upload_id') == muid):
            _check_image_path(uploaded_mask.path)
        result['land_mask_upload_id'] = muid
        result['land_mask_url'] = f'/api/uploads/{muid}/file'
        result['land_mask_data_url'] = ''
    for key in ('source_data_url', 'land_mask_data_url'):
        if key == 'source_data_url' and source_upload_id:
            continue
        if key == 'land_mask_data_url' and land_mask_upload_id:
            continue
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
                if image.width * image.height > MAX_DRAFT_PIXELS:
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
        raise ValueError(f'Tracing drafts must be smaller than {_DRAFT_MB} MB')
    return result


def _folder():
    return Path(data_root()) / 'tracing-drafts'


def _read(identifier):
    path = _folder() / (_id(identifier) + '.json')
    if path.stat().st_size > MAX_DRAFT_BYTES:
        raise ValueError(f'Tracing draft exceeds {_DRAFT_MB} MB')
    raw = json.loads(path.read_text(encoding='utf-8'))
    if (not isinstance(raw, dict) or raw.get('id') != identifier
            or type(raw.get('revision')) is not int or raw['revision'] < 1
            or not isinstance(raw.get('name'), str)
            or not isinstance(raw.get('saved_at'), str)):
        raise ValueError('Tracing draft metadata is damaged')
    return raw


def _miniature(raw):
    """Draw the saved outlines, including the unfinished line, without
    fetching or decoding the author's potentially multi-gigabyte original."""
    from PIL import ImageDraw

    w, h = raw['source_width'], raw['source_height']
    scale = min(96 / w, 60 / h)
    image = Image.new('RGB', (max(1, round(w * scale)), max(1, round(h * scale))), '#204867')
    draw = ImageDraw.Draw(image)
    for row in raw.get('polygons', []):
        points = [(x * scale, y * scale) for x, y in row['points']]
        if len(points) >= 3:
            draw.polygon(points, fill='#98ba82' if row['kind'] == 'land' else '#204867')
    if raw.get('active'):
        pts = [(x * scale, y * scale) for x, y in raw['active']['points']]
        if len(pts) > 1:
            draw.line(pts, fill='#ffce72', width=2)
    out = io.BytesIO()
    image.save(out, 'PNG')
    return 'data:image/png;base64,' + base64.b64encode(out.getvalue()).decode('ascii')


def draft_action(body):
    """Serialize saves and reject stale clients rather than overwriting newer work."""
    action = body.get('action')
    with _LOCK:
        if action == 'list':
            rows, damaged = [], 0
            for path in _folder().glob('*.json'):
                try:
                    raw = _read(path.stem)
                    rows.append(dict({key: raw[key] for key in ('id', 'name', 'revision', 'saved_at')},
                                     contents=contents(raw), thumbnail=_miniature(raw)))
                except (OSError, ValueError, KeyError, TypeError, ArithmeticError):
                    damaged += 1
            return {'drafts': sorted(rows, key=lambda r: r['saved_at'], reverse=True), 'damaged': damaged}
        if action == 'validate':
            return {'draft': validate_draft(body.get('draft'))}
        if action == 'import_file':
            return {'draft': _import_uploaded_draft_file(body.get('upload_id'))}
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
            if old.get('source_upload_id') and not raw.get('source_upload_id'):
                raw = dict(raw, source_upload_id=old['source_upload_id'])
            elif old.get('source_data_url') and not raw.get('source_upload_id'):
                raw = dict(raw, source_data_url=old['source_data_url'])
        draft = validate_draft(raw, saved_source=old)
        from .upload_stream import pin_upload, unpin_upload
        owner = f'tracing-draft:{identifier}'
        held = {draft.get(key) for key in ('source_upload_id', 'land_mask_upload_id')} - {None, ''}
        for uid in held:
            pin_upload(uid, owner)
        draft.update(id=identifier, revision=revision + 1, saved_at=datetime.now(timezone.utc).isoformat())
        atomic_write_json(str(path), draft, compact=True)
        # A picture the draft no longer uses is let go only once the new
        # draft is on disk, so a failed save never leaves it unpinned.
        for key in ('source_upload_id', 'land_mask_upload_id'):
            if old and old.get(key) and old[key] not in held:
                unpin_upload(old[key], owner)
        return {key: draft[key] for key in ('id', 'revision', 'saved_at')}


#: A portable draft's embedded pictures, found as they stream past.
#: Only the source picture is large; the land mask is a small working-size
#: PNG the page reads inline, so it stays in the draft as it is.
_EMBEDDED = re.compile(r'"(source_data_url)"\s*:\s*"(data:[A-Za-z0-9/\\+.-]+;base64),')
_PORTABLE_BLOCK = 4 * 1024 * 1024


def _split_portable(path):
    """Read a portable draft file without holding its pictures in memory.

    Everything but the embedded base64 pictures is collected as JSON text
    (the trace, bounded by TRACE_BYTES); each picture is decoded straight
    into a scratch file in the upload store as it streams past. Returns
    ``(json_text, {key: (header, scratch_path)})``.
    """
    from .import_limits import TRACE_BYTES
    from .upload_stream import scratch_path
    kept, pictures = [], {}
    kept_bytes = 0
    pending = ''      # undecided text in normal state
    state = None      # (key, header, handle, leftover) while inside a picture
    try:
        with open(path, 'r', encoding='utf-8') as source:
            while True:
                block = source.read(_PORTABLE_BLOCK)
                text = pending + block
                pending = ''
                while text:
                    if state is None:
                        match = _EMBEDDED.search(text)
                        if match is None:
                            # Keep a tail that could be the start of a key.
                            cut = max(0, len(text) - 256) if block else len(text)
                            kept.append(text[:cut])
                            kept_bytes += cut
                            pending = text[cut:]
                            text = ''
                            break
                        key, header = match.group(1), match.group(2).replace('\\/', '/')
                        if key in pictures:
                            raise ValueError('Invalid draft reference image')
                        kept.append(text[:match.start(2) - 1] + '""')
                        kept_bytes += match.start(2) + 1
                        target = scratch_path()
                        pictures[key] = (header, target)
                        state = [key, header, open(target, 'wb'), '']
                        text = text[match.end():]
                    else:
                        quote = text.find('"')
                        body = text if quote < 0 else text[:quote]
                        chunk = state[3] + body.replace('\\/', '/')
                        usable = len(chunk) - len(chunk) % 4 if quote < 0 else len(chunk)
                        try:
                            state[2].write(base64.b64decode(chunk[:usable], validate=True))
                        except ValueError as exc:
                            raise ValueError('The draft reference image could not be decoded') from exc
                        state[3] = chunk[usable:]
                        if quote < 0:
                            text = ''
                            break
                        state[2].close()
                        state = None
                        text = text[quote + 1:]
                    if kept_bytes > TRACE_BYTES + 1024 * 1024:
                        raise ValueError(f'Tracing draft files must be smaller than {_DRAFT_MB} MB')
                if not block:
                    break
        if state is not None:
            raise ValueError('The draft file is not valid JSON')
        kept.append(pending)
        return ''.join(kept), pictures
    except BaseException:
        if state is not None:
            state[2].close()
        for _header, target in pictures.values():
            target.unlink(missing_ok=True)
        raise


def _import_uploaded_draft_file(upload_id):
    """Parse an uploaded portable .cartovox-trace.json, moving any embedded
    base64 picture into a committed upload on disk, streamed: a draft whose
    picture is a gigabyte never sits in memory whole."""
    from .paths import worlds_root
    from .upload_stream import UploadError, resolve_upload, store_committed_file
    try:
        uploaded = resolve_upload(str(upload_id or ''))
    except UploadError as exc:
        raise ValueError(str(exc)) from exc
    if uploaded.size > MAX_DRAFT_BYTES:
        raise ValueError(f'Tracing draft files must be smaller than {_DRAFT_MB} MB')
    try:
        text, pictures = _split_portable(uploaded.path)
    except (OSError, UnicodeDecodeError) as exc:
        raise ValueError('The draft file is not valid JSON') from exc
    try:
        try:
            raw = json.loads(text)
        except ValueError as exc:
            raise ValueError('The draft file is not valid JSON') from exc
        if not isinstance(raw, dict):
            raise ValueError('Choose a CartoVox tracing draft (.cartovox-trace.json), version 1')
        for key, (header, target) in pictures.items():
            id_key = 'source_upload_id'
            mime_ext = _DATA_URL_MIMES.get(header)
            if mime_ext is None:
                raise ValueError('Drafts must embed a PNG, JPEG, WebP, BMP or GIF reference image')
            if raw.get(id_key):
                # A file naming an upload on another device: its own picture wins.
                raw.pop(id_key)
            mime, ext = mime_ext
            stored = store_committed_file(
                target,
                filename=f"{str(raw.get('name') or 'draft')[:120]}{ext}",
                worlds_root=worlds_root(),
                purpose='tracing_source',
                content_type=mime,
                move=True,
            )
            raw[id_key] = stored['upload_id']
            raw[key] = ''
        return validate_draft(raw)
    finally:
        for _header, target in pictures.values():
            target.unlink(missing_ok=True)


def _portable_mime(path):
    """The data-URL type a stored picture travels as, by what it really is."""
    with Image.open(path) as image:
        kind = (image.format or 'PNG').upper()
    return {'JPEG': 'image/jpeg', 'WEBP': 'image/webp', 'BMP': 'image/bmp', 'GIF': 'image/gif',
            'TIFF': 'image/tiff'}.get(kind, 'image/png')


def export_portable_draft_file(draft_id: str) -> tuple[Path, str]:
    """Stream a portable .cartovox-trace.json to a temp file, base64-encoding
    any referenced source_upload_id in 3 MiB aligned chunks (zero RAM spike)."""
    import tempfile
    from .upload_stream import resolve_upload

    with _LOCK:
        raw = _read(_id(draft_id))
        draft = validate_draft(raw)
    stem = re.sub(r'[^\w.-]+', '-', re.sub(r'\.[^.]+$', '', str(draft.get('name') or 'map'))) or 'map'
    download_name = f'{stem}.cartovox-trace.json'

    source_uid = draft.pop('source_upload_id', None)
    draft.pop('source_url', None)
    mask_uid = draft.pop('land_mask_upload_id', None)
    draft.pop('land_mask_url', None)

    folder = _folder()
    folder.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix='.export-draft-', suffix='.json', dir=str(folder))
    tmp_path = Path(tmp_name)

    def _stream_b64(handle, path: Path, mime: str) -> None:
        handle.write(f'"data:{mime};base64,')
        # 3 MiB is divisible by 3 so every base64 chunk has zero mid-stream padding.
        chunk_size = 3 * 1024 * 1024
        with open(path, 'rb') as src:
            while True:
                buf = src.read(chunk_size)
                if not buf:
                    break
                handle.write(base64.b64encode(buf).decode('ascii'))
        handle.write('"')

    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as out:
            out.write('{')
            first = True
            for key, value in draft.items():
                if key == 'source_data_url' and source_uid:
                    continue
                if key == 'land_mask_data_url' and mask_uid:
                    continue
                if not first:
                    out.write(',')
                first = False
                out.write(json.dumps(key, ensure_ascii=False))
                out.write(':')
                out.write(json.dumps(value, ensure_ascii=False, separators=(',', ':')))
            if source_uid:
                uploaded = resolve_upload(str(source_uid))
                if not first:
                    out.write(',')
                first = False
                out.write('"source_data_url":')
                _stream_b64(out, uploaded.path, _portable_mime(uploaded.path))
            if mask_uid:
                uploaded_mask = resolve_upload(str(mask_uid))
                if not first:
                    out.write(',')
                out.write('"land_mask_data_url":')
                _stream_b64(out, uploaded_mask.path, _portable_mime(uploaded_mask.path))
            out.write('}')
    except BaseException:
        tmp_path.unlink(missing_ok=True)
        raise
    return tmp_path, download_name
