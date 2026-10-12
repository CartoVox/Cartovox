"""Bounded gzip negotiation/cache for buffered textual HTTP responses."""
from __future__ import annotations

import gzip
import math
from functools import lru_cache

MIN_GZIP_BYTES = 1024
MAX_CACHED_BODY_BYTES = 1024 * 1024
TEXT_MIME_TYPES = frozenset({
    'application/json', 'application/javascript', 'application/xml',
})


def textual(content_type: str) -> bool:
    mime = content_type.split(';', 1)[0].strip().lower()
    return mime.startswith('text/') or mime in TEXT_MIME_TYPES


def encoding_preferences(header: str | None) -> tuple[bool, float]:
    """Return gzip and identity quality, respecting explicit exclusions.

    No field means identity. Unknown encodings never imply gzip support.
    Invalid q values are rejected rather than treated as permission.
    """
    qualities = {}
    for item in str(header or '').split(','):
        pieces = item.strip().lower().split(';')
        name = pieces[0].strip()
        if not name:
            continue
        quality = 1.0
        for parameter in pieces[1:]:
            if parameter.strip().startswith('q='):
                try:
                    quality = float(parameter.strip()[2:])
                    if not math.isfinite(quality) or not 0 <= quality <= 1:
                        quality = 0.0
                except ValueError:
                    quality = 0.0
        qualities[name] = min(quality, qualities.get(name, 1.0))
    gzip_q = qualities.get('gzip', qualities.get('*', 0.0))
    identity_q = qualities.get('identity', 0.0 if qualities.get('*') == 0 else 1.0)
    # An implicit identity preference permits the server to choose gzip.
    prefer_gzip = gzip_q > 0 and ('identity' not in qualities or gzip_q >= identity_q)
    return prefer_gzip, identity_q


@lru_cache(maxsize=32)
def cached_gzip(body: bytes) -> bytes:
    """At most 32 bodies of <=1 MiB, including keys and encoded values."""
    return gzip.compress(body, compresslevel=3, mtime=0)


def encode_gzip(body: bytes, *, cache: bool = False) -> bytes:
    if cache and len(body) <= MAX_CACHED_BODY_BYTES:
        return cached_gzip(body)
    return gzip.compress(body, compresslevel=3, mtime=0)


def vary_accept_encoding(existing: str = '') -> str:
    values = [part.strip() for part in existing.split(',') if part.strip()]
    if '*' not in values and not any(value.lower() == 'accept-encoding' for value in values):
        values.append('Accept-Encoding')
    return ', '.join(values)
