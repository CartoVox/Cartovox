"""Size-capped copies of drawn map tiles, beside the continent or region.

The bytes are the ones just drawn. The file name is a digest of the same
key the memory cache uses, so a rebuild, a different look or a different
tile is a different file and an old file cannot be served for it. A folder
whose schema line is not this module's is emptied before anything is read
back. The folder stays at or under the pace's disk budget
(``world.performance.tile_disk_budget``) by dropping the least recently
read files. A tile larger than that budget is not stored.
"""
from __future__ import annotations

import hashlib
import json
import os
import threading
from typing import Optional

SCHEMA = "cvx-tile-1"
SCHEMA_NAME = "schema.txt"
_LOCK = threading.Lock()


def _plain(value):
    """A JSON value for a cache key. Named tuples keep their field names."""
    if isinstance(value, bool) or value is None or isinstance(value, (str, int, float)):
        return value
    if hasattr(value, "_asdict"):
        named = value._asdict()
        return {"__namedtuple__": type(value).__name__,
                **{name: _plain(named[name]) for name in named}}
    if isinstance(value, (tuple, list)):
        return [_plain(item) for item in value]
    if isinstance(value, dict):
        return {str(name): _plain(value[name]) for name in sorted(value, key=str)}
    raise TypeError(f"a tile key cannot hold {type(value).__name__}")


def _filename(key) -> str:
    # The drawing code is part of the name: the memory cache dies with the
    # process, but these files outlive an update or a retuned look, and a
    # tile drawn by older code must never be served for the new one
    # (world/render_cache.app_revision: the app version, and the renderer's
    # source hash when run from source).
    from .render_cache import app_revision
    text = json.dumps([app_revision(), _plain(key)], sort_keys=True,
                      separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _directory(key) -> str:
    world = os.path.realpath(key[1])
    ident = key[2]
    if isinstance(ident, int) and not isinstance(ident, bool):
        if ident < 0:
            raise ValueError("continent")
        leaf = os.path.join("continents", str(ident))
    else:
        rid = str(ident)
        hexits = "0123456789abcdef"
        if not (len(rid) == 11 and rid[0] == "r" and all(c in hexits for c in rid[1:])):
            raise ValueError("region")
        leaf = os.path.join("regions", rid)
    return os.path.join(world, leaf, ".tile_cache")


def _schema_current(directory: str) -> bool:
    try:
        with open(os.path.join(directory, SCHEMA_NAME), encoding="utf-8") as handle:
            return handle.read().strip() == SCHEMA
    except OSError:
        return False


def _wipe(directory: str) -> None:
    try:
        names = os.listdir(directory)
    except OSError:
        return
    for name in names:
        path = os.path.join(directory, name)
        if os.path.isfile(path) or os.path.islink(path):
            try:
                os.remove(path)
            except OSError:
                pass


def _write_schema(directory: str) -> None:
    from .windows_safe import atomic_write_text
    atomic_write_text(os.path.join(directory, SCHEMA_NAME), SCHEMA + "\n")


def _prune(directory: str, budget: int) -> None:
    files = []
    total = 0
    for name in os.listdir(directory):
        if name == SCHEMA_NAME or ".tmp" in name:
            continue
        path = os.path.join(directory, name)
        if not os.path.isfile(path):
            continue
        try:
            size = os.path.getsize(path)
            when = os.path.getmtime(path)
        except OSError:
            continue
        files.append((when, path, size))
        total += size
    files.sort()
    for _when, path, size in files:
        if total <= budget:
            break
        try:
            os.remove(path)
        except OSError:
            continue
        total -= size


def load(key) -> Optional[bytes]:
    """The stored tile, or None when this key has none.

    A folder recorded under a different schema is emptied and misses: those
    bytes were drawn by other rules.
    """
    with _LOCK:
        directory = _directory(key)
        if not os.path.isdir(directory):
            return None
        if not _schema_current(directory):
            _wipe(directory)
            return None
        path = os.path.join(directory, _filename(key))
        try:
            with open(path, "rb") as handle:
                body = handle.read()
        except OSError:
            return None
        try:
            os.utime(path, None)
        except OSError:
            pass
        return body


def store(key, body: bytes) -> None:
    """Remember ``body`` for ``key`` unless it is larger than the disk budget."""
    from .performance import tile_disk_budget
    from .windows_safe import atomic_write_bytes
    budget = int(tile_disk_budget())
    if budget <= 0 or len(body) > budget:
        return
    directory = _directory(key)
    with _LOCK:
        os.makedirs(directory, exist_ok=True)
        if not _schema_current(directory):
            _wipe(directory)
            _write_schema(directory)
        atomic_write_bytes(os.path.join(directory, _filename(key)), bytes(body))
        _prune(directory, budget)
