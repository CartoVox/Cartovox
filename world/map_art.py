"""Portable, bounded PNG art owned by the composition (no remote references)."""
from __future__ import annotations

import base64
import binascii
import io
import re
from PIL import Image

MAX_ASSETS = 96
MAX_ASSET_BYTES = 256 * 1024
MAX_TOTAL_BYTES = 8 * 1024 * 1024
MAX_SIDE = 512
PREFIX = 'data:image/png;base64,'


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


def clean_assets(value):
    if not isinstance(value, list) or len(value) > MAX_ASSETS:
        raise ValueError(f'use at most {MAX_ASSETS} custom art assets')
    result, seen, total = [], set(), 0
    for entry in value:
        if not isinstance(entry, dict) or set(entry) != {'id', 'name', 'tags', 'pack', 'data'}:
            raise ValueError('invalid custom art asset')
        item = dict(entry)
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
