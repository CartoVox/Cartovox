"""Canonical saved inputs, separated from derived display bookkeeping.

Large numerical inputs use cheap filesystem stamps for interactive caches.
Portable atlas provenance uses memoized content hashes. Both share the same
canonical JSON policy; recording a render never changes the simulated inputs.
"""
from __future__ import annotations

from functools import lru_cache
import hashlib
import json
import os

CANONICAL_INPUTS = (
    'world_data.npz', 'world_config.json', 'world_summary.json',
    'world_lore.json', 'world_features.geojson', 'overrides.json',
    'terrain_import_recipe.json', 'terrain_import.json', 'rock_overrides.json',
)
BOOKKEEPING_FILES = frozenset({'atlas-provenance.json', 'build_timings.json'})
SUMMARY_BOOKKEEPING_KEYS = frozenset({
    'atlas_render', 'atlas_edition', 'atlas_plates', 'build_timings',
})

#: What a build writes into the world summary after its map is ready: the
#: lore, arms, flags and city plans. No map tile and no saved-field picture
#: reads them, unless its own record names the summary (upsample.py
#: SCALED_VIEW_REGISTRY). Counted, they redrew every tile of a new world while
#: its author was looking at them, and its pictures at the next open.
SUMMARY_WRITTEN_LATE = frozenset({
    'lore', 'lore_presentation', 'arms', 'flags', 'city_plans',
})


def digest(value, *, ensure_ascii=False, allow_nan=True, default=None) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':'),
                                     ensure_ascii=ensure_ascii, allow_nan=allow_nan,
                                     default=default).encode()).hexdigest()


def canonical_json(name: str, value):
    if name == 'world_summary.json' and isinstance(value, dict):
        return {key: row for key, row in value.items() if key not in SUMMARY_BOOKKEEPING_KEYS}
    return value


def stat_stamp(path) -> tuple:
    """An atomic replacement must invalidate a process-local file cache."""
    try:
        stat = os.stat(path)
        return stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns, stat.st_ino
    except FileNotFoundError:
        return ('missing',)
    except OSError:
        return ('unreadable',)


@lru_cache(maxsize=256)
def _canonical_hash(path: str, stamp: tuple, without: frozenset = frozenset()) -> str:
    from .manifest import load_json
    value = load_json(path)
    if not isinstance(value, dict):
        raise ValueError('Expected a saved JSON object')
    value = canonical_json(os.path.basename(path), value)
    return digest({key: row for key, row in value.items() if key not in without}
                  if without else value)


def source_record(world_dir: str, name: str, without: frozenset = frozenset()) -> dict:
    """The input identity used by rendered views and refined overlays.

    ``without``: the parts of the world summary the drawing never reads."""
    if name in BOOKKEEPING_FILES:
        return {'file': name, 'bookkeeping': True}
    path = os.path.join(world_dir, name)
    stamp = stat_stamp(path)
    if stamp == ('missing',):
        return {'file': name, 'missing': True}
    if stamp == ('unreadable',):
        return {'file': name, 'unreadable': True}
    if name == 'world_summary.json':
        try:
            return {'file': name, 'canonical': _canonical_hash(
                os.path.realpath(path), stamp, without)}
        except (OSError, ValueError):
            # Damage changes the identity too; never keep a healthy drawing.
            return {'file': name, 'unreadable': True, 'stamp': list(stamp)}
    return {'file': name, 'size': stamp[0], 'mtime_ns': stamp[1],
            'ctime_ns': stamp[2], 'inode': stamp[3]}


def input_stamp(world_dir, names=CANONICAL_INPUTS, *, without: frozenset = frozenset()) -> tuple:
    """Hashable interactive identities with the shared bookkeeping policy.

    Only summary JSON needs a canonical content read; other inputs use stat
    identities, including ctime/inode for timestamp-preserving replacements.
    Portable proofs continue to use content hashes rather than these stamps.
    ``without`` is as :func:`source_record`'s.
    """
    return tuple((name, digest(source_record(world_dir, name, without))) for name in names
                 if name not in BOOKKEEPING_FILES)


@lru_cache(maxsize=128)
def _file_hash(path: str, stamp: tuple) -> str:
    result = hashlib.sha256()
    with open(path, 'rb') as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b''):
            result.update(chunk)
    return result.hexdigest()


def file_hash(path) -> str:
    stamp = stat_stamp(path)
    if len(stamp) == 1:
        return stamp[0]
    try:
        return _file_hash(os.path.realpath(path), stamp)
    except FileNotFoundError:
        return 'missing'
    except OSError:
        return 'unreadable'
