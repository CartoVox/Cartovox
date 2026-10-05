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
def _canonical_hash(path: str, stamp: tuple) -> str:
    with open(path, encoding='utf-8') as handle:
        value = json.load(handle)
    if not isinstance(value, dict):
        raise ValueError('Expected a saved JSON object')
    return digest(canonical_json(os.path.basename(path), value))


def source_record(world_dir: str, name: str) -> dict:
    """The input identity used by rendered views and refined overlays."""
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
            return {'file': name, 'canonical': _canonical_hash(os.path.realpath(path), stamp)}
        except (OSError, ValueError):
            # Damage changes the identity too; never keep a healthy drawing.
            return {'file': name, 'unreadable': True, 'stamp': list(stamp)}
    return {'file': name, 'size': stamp[0], 'mtime_ns': stamp[1],
            'ctime_ns': stamp[2], 'inode': stamp[3]}


def input_stamp(world_dir, names=CANONICAL_INPUTS) -> tuple:
    """Hashable interactive identities with the shared bookkeeping policy.

    Only summary JSON needs a canonical content read; other inputs use stat
    identities, including ctime/inode for timestamp-preserving replacements.
    Portable proofs continue to use content hashes rather than these stamps.
    """
    return tuple((name, digest(source_record(world_dir, name))) for name in names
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
