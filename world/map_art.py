"""Portable, bounded PNG art owned by the composition (no remote references).

Every asset carries a working copy (`data`): a PNG of at most 512 pixels a
side that travels inside the composition, the editor, previews, recipes and
art packs. An image imported larger than that also keeps its original
(`original`), stored once beside the project's map documents and named by its
content. A sheet draws a stamp from the original only when the stamp is drawn
larger than its working copy, reduced from the original to the size it is
drawn at, so a preview draws exactly what it always did and a 16K sheet gets
the artist's own pixels.
"""
from __future__ import annotations

import base64
import binascii
from collections import OrderedDict
import hashlib
import io
import math
import os
from pathlib import Path
import re
import threading
import time
from PIL import Image, ImageOps

#: Custom artworks a composition holds, within MAX_TOTAL_BYTES: a thousand
#: small stamps, or fewer large ones (C-14; 96 before).
MAX_ASSETS = 1000
MAX_ASSET_BYTES = 256 * 1024
MAX_TOTAL_BYTES = 8 * 1024 * 1024
MAX_SIDE = 512
PREFIX = 'data:image/png;base64,'

#: Originals: stored up to 4,096 pixels a side (a stamp a quarter of a 16K
#: sheet across). A larger image is reduced to that on import, and the reply
#: says so. Refused outright, before any pixel is decoded: files over 24 MiB,
#: images over 16,384 pixels a side or 64 million pixels (a decompression bomb
#: declares a huge canvas in a tiny file), animations and anything that is
#: not a PNG, JPEG or WebP.
ORIGINAL_SIDE = 4096
ORIGINAL_FILE_BYTES = 24 * 1024 * 1024
ORIGINAL_INPUT_SIDE = 16384
ORIGINAL_INPUT_PIXELS = 64_000_000
#: A stored original is a square RGBA PNG; one that compresses worse than
#: this (photographic noise at 4,096 pixels) is refused rather than stored.
ORIGINAL_STORED_BYTES = 32 * 1024 * 1024
ORIGINAL_NAME = re.compile(r'original-[0-9a-f]{64}\.png')
#: A large stamp is drawn from the original reduced to its drawn size,
#: rounded up to this step so copies of a stamp at nearly the same size share
#: one reduction. Sampling at about one source pixel per sheet pixel keeps the
#: bicubic transform from aliasing the artist's fine lines.
LEVEL_STEP = 256
#: Reduced originals a render holds at once, in pixels (512 MiB of RGBA).
#: A sheet whose large stamps need more is drawn from smaller reductions
#: (see `ArtReader`), never with more memory.
LEVEL_CACHE_PIXELS = 128 * 1024 * 1024
#: An original nobody's saved map refers to yet (uploaded, not saved) is kept
#: this long before a save's clean-up may remove it.
ORIGINAL_GRACE_SECONDS = 24 * 3600
_IMPORT_FORMATS = {'PNG', 'JPEG', 'WEBP'}
_DATA_URL = re.compile(r'data:image/(?:png|jpeg|webp);base64,')


def decode(data):
    if not isinstance(data, str) or not data.startswith(PREFIX) or len(data) > MAX_ASSET_BYTES * 4 // 3 + 30:
        raise ValueError('art must be an embedded PNG of at most 256 KiB')
    try:
        raw = base64.b64decode(data[len(PREFIX):], validate=True)
        if not raw.endswith(b'\x00\x00\x00\x00IEND\xaeB`\x82'):
            raise ValueError('PNG artwork is incomplete')
        if len(raw) > MAX_ASSET_BYTES:
            raise ValueError('art must be at most 256 KiB')
        with Image.open(io.BytesIO(raw)) as image:
            if image.format != 'PNG' or max(image.size) > MAX_SIDE or min(image.size) < 1 or getattr(image, 'n_frames', 1) != 1:
                raise ValueError('art must be a single PNG image, at most 512 pixels per side')
            image.verify()
        with Image.open(io.BytesIO(raw)) as image:
            image.load()
            return image.convert('RGBA'), len(raw)
    except (OSError, binascii.Error, Image.DecompressionBombError) as error:
        raise ValueError('invalid embedded PNG artwork') from error


def _clean_original(value):
    if (not isinstance(value, dict) or set(value) != {'file', 'side'}
            or not isinstance(value['file'], str) or not ORIGINAL_NAME.fullmatch(value['file'])
            or type(value['side']) is not int or not MAX_SIDE < value['side'] <= ORIGINAL_SIDE):
        raise ValueError('invalid original artwork reference')
    return {'file': value['file'], 'side': value['side']}


def clean_assets(value):
    if not isinstance(value, list) or len(value) > MAX_ASSETS:
        raise ValueError(f'use at most {MAX_ASSETS} custom art assets')
    result, seen, total = [], set(), 0
    for entry in value:
        if not isinstance(entry, dict) or set(entry) - {'original'} != {'id', 'name', 'tags', 'pack', 'data'}:
            raise ValueError('invalid custom art asset')
        item = dict(entry)
        if 'original' in item:
            item['original'] = _clean_original(item['original'])
        if not isinstance(item['id'], str) or not re.fullmatch(r'[a-zA-Z0-9_-]{1,80}', item['id']) or item['id'] in seen:
            raise ValueError('invalid or duplicate art ID')
        seen.add(item['id'])
        for key, limit in (('name',80), ('pack',40), ('tags',160)):
            text = item[key]
            if not isinstance(text,str) or len(text) > limit or any(ord(c) < 32 for c in text) or (key == 'name' and not text.strip()):
                raise ValueError(f'invalid art {key}')
            item[key] = text.strip()
        _, count = decode(item['data'])
        total += count
        if total > MAX_TOTAL_BYTES:
            raise ValueError('composition artwork must total at most 8 MiB; use smaller images')
        result.append(item)
    return result


# ---------------------------------------------------------------------------
# Originals
# ---------------------------------------------------------------------------

def _encode(image):
    output = io.BytesIO()
    image.save(output, format='PNG', optimize=False, compress_level=6)
    return output.getvalue()


def working_copy(image):
    """The 512-pixel PNG that stands in for an original everywhere but a
    large drawing. Busy artwork that will not fit 256 KiB at 512 pixels is
    reduced further, a sixteenth at a time, rather than refused."""
    side = min(MAX_SIDE, image.width)
    while True:
        small = image if side == image.width else image.resize((side, side), Image.Resampling.LANCZOS)
        data = _encode(small)
        if len(data) <= MAX_ASSET_BYTES or side <= 64:
            break
        side -= MAX_SIDE // 16
    if len(data) > MAX_ASSET_BYTES:
        raise ValueError('This artwork is too detailed to keep a working copy within 256 KiB')
    return PREFIX + base64.b64encode(data).decode('ascii')


def read_import(data):
    """Decode an imported image with every refusal made before its pixels are.

    Returns the image as a square RGBA canvas, centred as the editor places
    it, at its own resolution or `ORIGINAL_SIDE` if that is smaller, and the
    size it arrived at.
    """
    if not isinstance(data, str) or not _DATA_URL.match(data):
        raise ValueError('Choose a PNG, JPEG or WebP image')
    if len(data) > ORIGINAL_FILE_BYTES * 4 // 3 + 40:
        raise ValueError('Artwork files must be at most 24 MiB')
    try:
        raw = base64.b64decode(data.split(',', 1)[1], validate=True)
    except (binascii.Error, ValueError) as error:
        raise ValueError('The artwork file is not valid base64 image data') from error
    if len(raw) > ORIGINAL_FILE_BYTES:
        raise ValueError('Artwork files must be at most 24 MiB')
    try:
        with Image.open(io.BytesIO(raw)) as probe:
            width, height = probe.size
            if probe.format not in _IMPORT_FORMATS:
                raise ValueError('Choose a PNG, JPEG or WebP image')
            if getattr(probe, 'n_frames', 1) != 1:
                raise ValueError('Animated images are not supported as artwork')
            if (min(width, height) < 1 or max(width, height) > ORIGINAL_INPUT_SIDE
                    or width * height > ORIGINAL_INPUT_PIXELS):
                raise ValueError(
                    f'This image is {width:,} × {height:,} pixels. Artwork can be at most '
                    f'{ORIGINAL_INPUT_SIDE:,} pixels a side and {ORIGINAL_INPUT_PIXELS // 1_000_000} '
                    'million pixels in all; originals are kept at up to '
                    f'{ORIGINAL_SIDE:,} pixels a side.')
            probe.load()
            image = ImageOps.exif_transpose(probe).convert('RGBA')
    except Image.DecompressionBombError as error:
        # Pillow's own ceiling, far above ours, refuses at the header.
        raise ValueError(f'This image declares more than {ORIGINAL_INPUT_PIXELS // 1_000_000} million '
                         'pixels, which is more than artwork can be.') from error
    except (OSError, SyntaxError) as error:
        raise ValueError('The artwork file could not be read as an image') from error
    side = max(image.size)
    canvas = Image.new('RGBA', (side, side))
    canvas.paste(image, ((side - image.width) // 2, (side - image.height) // 2))
    if side > ORIGINAL_SIDE:
        canvas = canvas.resize((ORIGINAL_SIDE, ORIGINAL_SIDE), Image.Resampling.LANCZOS)
    return canvas, (width, height)


def store_original(folder, data):
    """Keep an imported image's original beside the project's map documents.

    Returns the asset's working copy, its `original` reference (None when the
    image is no larger than a working copy, which then is the original) and a
    note for the author when the image was reduced.
    """
    from .map_documents import LOCK, MAX_STORE_BYTES
    image, (width, height) = read_import(data)
    note = ''
    if max(width, height) > ORIGINAL_SIDE:
        note = (f'Reduced from {width:,} × {height:,} to {ORIGINAL_SIDE:,} pixels a side, '
                'the largest original CartoVox keeps.')
    working = working_copy(image)
    if image.width <= MAX_SIDE:
        return {'data': working, 'original': None, 'note': note}
    stored = _encode(image)
    if len(stored) > ORIGINAL_STORED_BYTES:
        raise ValueError('This image is too detailed to store at full size (over 32 MiB as a PNG). '
                         'Reduce it or simplify its texture, and import it again.')
    name = f'original-{hashlib.sha256(stored).hexdigest()}.png'
    folder = Path(folder)
    from .document_lock import document_lock
    with document_lock(folder.parent), LOCK:
        if folder.is_symlink():
            raise ValueError('Map documents must be stored inside their project')
        folder.mkdir(parents=True, exist_ok=True)
        target = folder / name
        if not target.exists():
            used = sum(p.stat().st_size for p in folder.iterdir() if p.is_file())
            if used + len(stored) > MAX_STORE_BYTES:
                raise ValueError("This project's saved maps and artwork originals would exceed 256 MiB. "
                                 'Import a smaller image; originals no saved map uses are cleared a day '
                                 'after their import.')
            temporary = folder / f'.tmp-{name}'
            try:
                with temporary.open('wb') as handle:
                    handle.write(stored)
                    handle.flush()
                    os.fsync(handle.fileno())
                temporary.replace(target)
            finally:
                temporary.unlink(missing_ok=True)
        else:
            os.utime(target)  # a fresh upload restarts its grace period
    return {'data': working, 'original': {'file': name, 'side': image.width}, 'note': note}


def _read_original(folder, reference):
    """The stored original, or None when this project does not hold it (an
    asset copied from another world, a pack or a recipe) or it is damaged."""
    if not folder or not reference:
        return None
    path = Path(folder) / reference['file']
    try:
        if path.is_symlink() or not path.is_file() or path.stat().st_size > ORIGINAL_STORED_BYTES:
            return None
        raw = path.read_bytes()
        if hashlib.sha256(raw).hexdigest() != reference['file'][9:-4]:
            return None
        with Image.open(io.BytesIO(raw)) as image:
            if image.format != 'PNG' or image.size != (reference['side'], reference['side']):
                return None
            image.load()
            return image.convert('RGBA')
    except (OSError, SyntaxError, Image.DecompressionBombError):
        return None


class ArtReader:
    """Decoded artwork for one render, at the size each stamp needs.

    A stamp drawn no larger than its working copy is drawn from the working
    copy, as it always was. A larger one is drawn from the original reduced
    to its drawn size (in `LEVEL_STEP`s, never above the original's own).

    The sizes are settled for the whole sheet before its first tile, from
    every stamp it carries (`demands`: asset id and drawn size), so every
    tile draws a stamp from the same pixels. Copies of one artwork drawn
    within a factor of two share the larger reduction. When the reductions
    together would pass `LEVEL_CACHE_PIXELS`, all of them shrink by one
    factor until they fit: a sheet crowded with large art is drawn a little
    softer rather than with more memory, and each reduction is still decoded
    only once. A size nobody planned for (no demands given) is reduced on
    request and kept least recently used first out, within the same budget.
    """

    def __init__(self, assets, folder=None, demands=()):
        self.assets = {asset['id']: asset for asset in assets}
        self.folder = folder
        self.working = {}
        self.levels = OrderedDict()
        self.pixels = 0
        self.lock = threading.Lock()
        self.planned = self._plan(demands)

    def _raw(self, original, drawn):
        return min(original['side'], -(-int(math.ceil(drawn)) // LEVEL_STEP) * LEVEL_STEP)

    def _plan(self, demands):
        wanted = {}
        for identifier, drawn in demands:
            original = self.assets.get(identifier, {}).get('original')
            if original and drawn > MAX_SIDE:
                wanted.setdefault(identifier, set()).add(self._raw(original, drawn))
        shared = {}
        for identifier, levels in wanted.items():
            kept = None
            for level in sorted(levels, reverse=True):
                if kept is None or level * 2 <= kept:
                    kept = level
                shared[(identifier, level)] = kept
        total = sum(level * level for level in {(i, k): k for (i, _), k in shared.items()}.values())
        factor = min(1.0, math.sqrt(LEVEL_CACHE_PIXELS / total)) if total else 1.0
        planned = {}
        for key, level in shared.items():
            level = level if factor == 1.0 else int(level * factor) // LEVEL_STEP * LEVEL_STEP
            planned[key] = level if level > MAX_SIDE else None
        return planned

    def __call__(self, identifier, drawn=0):
        asset = self.assets[identifier]
        original = asset.get('original')
        if original and drawn > MAX_SIDE:
            raw = self._raw(original, drawn)
            level = self.planned.get((identifier, raw), raw)
            image = self._level(identifier, original, level) if level else None
            if image is not None:
                return image
        if identifier not in self.working:
            self.working[identifier] = decode(asset['data'])[0]
        return self.working[identifier]

    def _level(self, identifier, original, level):
        key = (identifier, level)
        with self.lock:
            if key in self.levels:
                self.levels.move_to_end(key)
                return self.levels[key]
        image = _read_original(self.folder, original)
        if image is None:
            return None
        if image.width != level:
            image = image.resize((level, level), Image.Resampling.LANCZOS)
        with self.lock:
            self.levels[key] = image
            self.pixels += level * level
            while self.pixels > LEVEL_CACHE_PIXELS and len(self.levels) > 1:
                (_, old), _dropped = self.levels.popitem(last=False)
                self.pixels -= old * old
        return image


def originals_in(assets):
    return {asset['original']['file'] for asset in assets if asset.get('original')}


def prune_originals(folder, keep, now=None):
    """Remove originals no saved map refers to, once their grace has passed."""
    now = time.time() if now is None else now
    for path in Path(folder).glob('original-*.png'):
        if (ORIGINAL_NAME.fullmatch(path.name) and path.name not in keep and not path.is_symlink()
                and now - path.stat().st_mtime > ORIGINAL_GRACE_SECONDS):
            path.unlink()


# ---------------------------------------------------------------------------
# Originals travelling with artwork: libraries on this device, portable files
# ---------------------------------------------------------------------------

def _verified_original(data, name):
    """The bytes of an original, if they are the file ``name`` says they are."""
    if (not isinstance(name, str) or not ORIGINAL_NAME.fullmatch(name) or not isinstance(data, (bytes, bytearray))
            or len(data) > ORIGINAL_STORED_BYTES or hashlib.sha256(data).hexdigest() != name[9:-4]):
        return None
    try:
        with Image.open(io.BytesIO(data)) as image:
            if image.format != 'PNG' or image.width != image.height or not MAX_SIDE < image.width <= ORIGINAL_SIDE:
                return None
    except (OSError, SyntaxError, Image.DecompressionBombError):
        return None
    return bytes(data)


def gather_originals(assets, sources):
    """The originals ``assets`` name, read from the first of ``sources`` that
    holds each: a folder, or originals already in hand (name → bytes, from a
    portable file). An original found nowhere is let go: its asset keeps
    only its working copy (the reference is removed from the asset in place).
    """
    found = {}
    for asset in assets:
        reference = asset.get('original')
        if not reference:
            continue
        name = reference['file']
        for folder in sources:
            if name in found or folder is None:
                continue
            if isinstance(folder, dict):
                if _verified_original(folder.get(name), name) is not None:
                    found[name] = folder[name]
                continue
            path = Path(folder) / name
            try:
                if not path.is_symlink() and path.is_file() and path.stat().st_size <= ORIGINAL_STORED_BYTES:
                    data = path.read_bytes()
                    if hashlib.sha256(data).hexdigest() == name[9:-4]:
                        found[name] = data
            except OSError:
                continue
        if name not in found:
            del asset['original']
    return found


def adopt_originals(payload, project):
    """Keep originals (name → bytes) beside a project's saved maps.

    Files already there are kept, their grace period restarted; the project's
    size limit applies as it does to an import. Returns how many were copied.
    """
    from .map_documents import LOCK, MAX_STORE_BYTES
    target = Path(project) / 'map_documents'
    copied = 0
    from .document_lock import document_lock
    with document_lock(project), LOCK:
        if target.is_symlink():
            raise ValueError('Map documents must be stored inside their project')
        target.mkdir(parents=True, exist_ok=True)
        used = sum(p.stat().st_size for p in target.iterdir() if p.is_file())
        for name, data in payload.items():
            if _verified_original(data, name) is None:
                continue
            path = target / name
            if path.exists():
                os.utime(path)
                continue
            if used + len(data) > MAX_STORE_BYTES:
                raise ValueError("This project's saved maps and artwork originals would exceed 256 MiB; "
                                 'the artwork keeps its working copy.')
            temporary = target / f'.tmp-{name}'
            try:
                with temporary.open('wb') as handle:
                    handle.write(data)
                    handle.flush()
                    os.fsync(handle.fileno())
                temporary.replace(path)
            finally:
                temporary.unlink(missing_ok=True)
            used += len(data)
            copied += 1
    return copied


def encode_originals(folder, names):
    """Originals kept in ``folder`` as PNG data URLs, for a portable file."""
    out = {}
    for name in names:
        if not isinstance(name, str) or not ORIGINAL_NAME.fullmatch(name):
            raise ValueError('invalid original artwork reference')
        path = Path(folder) / name
        if path.is_symlink() or not path.is_file():
            continue
        data = _verified_original(path.read_bytes(), name)
        if data is not None:
            out[name] = 'data:image/png;base64,' + base64.b64encode(data).decode('ascii')
    return out


def decode_originals(encoded):
    """Originals from a portable file (name → PNG data URL), checked: only a
    file whose content is what its name says is kept."""
    if not isinstance(encoded, dict) or len(encoded) > MAX_ASSETS:
        raise ValueError(f'a file carries at most {MAX_ASSETS} artwork originals')
    out = {}
    for name, value in encoded.items():
        if not isinstance(value, str) or not value.startswith(PREFIX):
            continue
        try:
            data = base64.b64decode(value[len(PREFIX):], validate=True)
        except (binascii.Error, ValueError):
            continue
        data = _verified_original(data, name)
        if data is not None:
            out[name] = data
    return out
