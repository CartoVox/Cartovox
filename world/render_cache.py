"""Map pictures kept so that a second look at a view costs nothing.

Switching between map views redrew most of them every time. The dynamic maps
had a twelve-to-thirty-six entry memory cache, keyed on the modification
time of ``presentation.json``, so changing the projection threw it away, and
the warp into a projection was never kept at all. The saved-field sheets
(relief, biomes) had one file per view on disk, keyed the same way, so a
return to a look painted the whole relief again.

This module keeps finished pictures in two tiers:

* memory: one byte-bounded least-recently-used store for the process;
* disk: ``<world>/.render-cache/``, byte-bounded per world, oldest first.

A key names everything that can change the picture: the files it is drawn
from (size and modification time), the look, the request's own choices,
the scale and projection, and the app's renderer versions. Anything that
changes a picture therefore changes its key; nothing has to be invalidated
by hand, and an old entry just ages out.

The same file stamps give a short *revision* for each view. The map
catalogue puts it in the picture's address (``rev=``), and an address whose
revision is still current names exactly one picture, so the browser may keep
it without asking again.
"""

from __future__ import annotations

import os
from pathlib import Path
import sys
import tempfile
import threading
from collections import OrderedDict
from functools import lru_cache
from typing import Callable, Iterable
from .windows_safe import replace_file

#: Pictures held in memory across every open world.
MEMORY_MAX_BYTES = 320 * 1024 * 1024
#: Pictures kept on disk for one world.
DISK_MAX_BYTES = 768 * 1024 * 1024
#: A single picture larger than this share of the memory budget is kept on
#: disk only, so one 8K drawing cannot push out every other view.
MEMORY_ITEM_SHARE = 0.25
DIRNAME = ".render-cache"
#: Bumped when the meaning of a key changes.
SCHEMA_VERSION = 1

#: Files an author edits in place, without the world being reopened. A
#: picture drawn from one of these can change under the same address, so it
#: is never marked as permanent for the browser (the server still keeps it,
#: keyed by the file's stamp).
AUTHOR_EDITED_FILES = frozenset({
    "world_lore.json", "weather_sheet.json", "overrides.json",
    "world_features.geojson", "rock_overrides.json", "lore_overrides.json",
    "colour_ramps.json", "underworld_edits.json",
})

IMMUTABLE = "private, max-age=31536000, immutable"
REVALIDATE = "private, no-cache"


class ByteLRU:
    """A thread-safe least-recently-used map bounded by the bytes it holds."""

    def __init__(self, max_bytes: int):
        self.max_bytes = int(max_bytes)
        self._items: OrderedDict[tuple[str, str], bytes] = OrderedDict()
        self._bytes = 0
        self._lock = threading.Lock()

    @property
    def total_bytes(self) -> int:
        return self._bytes

    def __len__(self) -> int:
        return len(self._items)

    def get(self, key: tuple[str, str]) -> bytes | None:
        with self._lock:
            value = self._items.get(key)
            if value is not None:
                self._items.move_to_end(key)
            return value

    def put(self, key: tuple[str, str], value: bytes) -> bool:
        size = len(value)
        if size > self.max_bytes * MEMORY_ITEM_SHARE:
            return False
        with self._lock:
            old = self._items.pop(key, None)
            if old is not None:
                self._bytes -= len(old)
            self._items[key] = value
            self._bytes += size
            while self._bytes > self.max_bytes and self._items:
                _key, evicted = self._items.popitem(last=False)
                self._bytes -= len(evicted)
        return True

    def discard_world(self, world: str) -> None:
        with self._lock:
            for key in [key for key in self._items if key[0] == world]:
                self._bytes -= len(self._items.pop(key))

    def clear(self) -> None:
        with self._lock:
            self._items.clear()
            self._bytes = 0


MEMORY = ByteLRU(MEMORY_MAX_BYTES)
_LOCKS: dict[tuple[str, str], threading.Lock] = {}
_LOCK_USERS: dict[tuple[str, str], int] = {}
_LOCKS_GUARD = threading.Lock()
_STORES_SINCE_PRUNE: dict[str, int] = {}


@lru_cache(maxsize=1)
def renderer_source_hash() -> str:
    """Identify source renderer code once, alongside the code loaded at startup.

    Frozen builds use their release version. Source runs additionally protect
    caches when renderer code changes without a version bump.
    """
    if getattr(sys, "frozen", False):
        return "frozen"
    folder = Path(__file__).resolve().parent
    from .freshness import digest, file_hash
    return digest([(str(path.relative_to(folder)), file_hash(path))
                   for path in sorted(folder.rglob("*.py"))])


#: The app revision a helper process draws under, handed over by the server
#: that started it (:func:`adopt_app_revision`); None in the server itself.
_ADOPTED_APP_REVISION: str | None = None


def adopt_app_revision(value: str) -> None:
    """Draw under the server's :func:`app_revision` in this process.

    The World map's tile workers (world/map_tile_pool.py) are spawned after
    the server, and each worked out its own revision. Run from source, that
    hashes the renderer code as it is on disk then: code saved in between
    (another session editing world/, a pull) gave the workers a revision the
    server's tiles were never asked at, and every tile they drew came back
    "The world changed while the tile was drawing." (409) until a restart.
    The server's revision still changes with the code at its next start."""
    global _ADOPTED_APP_REVISION
    _ADOPTED_APP_REVISION = str(value) or None
    app_revision.cache_clear()


@lru_cache(maxsize=1)
def app_revision() -> str:
    """What the running app draws with: a new build is a new picture."""
    if _ADOPTED_APP_REVISION:
        return _ADOPTED_APP_REVISION
    import world
    from .map_appearance import APPEARANCE_VERSION
    from .presentation import PRESENTATION_CACHE_VERSION
    from .upsample import SCALED_RENDER_CACHE_SCHEMA_VERSION, SCALED_RENDER_VERSION
    from .cartography import CARTOGRAPHY_RENDER_VERSION
    return (f"{world.__version__}/{SCHEMA_VERSION}/{SCALED_RENDER_VERSION}/"
            f"{SCALED_RENDER_CACHE_SCHEMA_VERSION}/{APPEARANCE_VERSION}/"
            f"{PRESENTATION_CACHE_VERSION}/{CARTOGRAPHY_RENDER_VERSION}/{renderer_source_hash()}")


def key(*parts) -> str:
    """A stable digest of every part that names one picture."""
    from .freshness import digest
    return digest([app_revision(), *parts], ensure_ascii=True, default=str)


def picture_key(view: str, parts: tuple, appearance: tuple, records: list,
                projection: str, caption: bool, centre_lon: float,
                keyed: bool, globe: bool) -> str:
    """Identity of the final projected picture, including any viewing controls."""
    return key("picture", view, parts, list(appearance), records, projection, caption,
               round(centre_lon, 4), keyed, "spherical-v1" if globe else None)


def etag(cache_key: str) -> str:
    return f'"cv-{cache_key[:40]}"'


def _world(world_dir: str) -> str:
    return os.path.realpath(world_dir)


def directory(world_dir: str) -> str:
    return os.path.join(world_dir, DIRNAME)


def _path(world_dir: str, cache_key: str) -> str:
    return os.path.join(directory(world_dir), f"{cache_key}.png")


def lookup(world_dir: str, cache_key: str) -> bytes | None:
    """The kept picture, from memory or else from the world's disk cache."""
    world = _world(world_dir)
    body = MEMORY.get((world, cache_key))
    if body is not None:
        return body
    path = _path(world_dir, cache_key)
    try:
        with open(path, "rb") as handle:
            body = handle.read()
        os.utime(path, None)  # recently used: last to be pruned
    except OSError:
        return None
    if not body:
        return None
    MEMORY.put((world, cache_key), body)
    return body


def kept(world_dir: str, cache_key: str) -> bool:
    """Whether the picture is kept already, without reading it."""
    if MEMORY.get((_world(world_dir), cache_key)) is not None:
        return True
    return os.path.isfile(_path(world_dir, cache_key))


def store(world_dir: str, cache_key: str, body: bytes, *,
          persist: bool = True) -> None:
    if not body:
        return
    world = _world(world_dir)
    MEMORY.put((world, cache_key), body)
    if not persist:
        return
    folder = directory(world_dir)
    try:
        os.makedirs(folder, exist_ok=True)
        descriptor, temporary = tempfile.mkstemp(prefix=".tmp-", suffix=".png", dir=folder)
        try:
            with os.fdopen(descriptor, "wb") as handle:
                handle.write(body)
            replace_file(temporary, _path(world_dir, cache_key))
        finally:
            if os.path.exists(temporary):
                os.unlink(temporary)
    except OSError:
        return  # A read-only or full disk still has the memory copy.
    count = _STORES_SINCE_PRUNE.get(world, 0) + 1
    _STORES_SINCE_PRUNE[world] = count
    if count >= 16:
        _STORES_SINCE_PRUNE[world] = 0
        prune(world_dir)


def _lock_for(world_dir: str, cache_key: str) -> threading.Lock:
    with _LOCKS_GUARD:
        identity = (_world(world_dir), cache_key)
        _LOCK_USERS[identity] = _LOCK_USERS.get(identity, 0) + 1
        return _LOCKS.setdefault(identity, threading.Lock())


def _release_lock(world_dir: str, cache_key: str) -> None:
    with _LOCKS_GUARD:
        identity = (_world(world_dir), cache_key)
        users = _LOCK_USERS.get(identity, 0) - 1
        if users <= 0:
            _LOCK_USERS.pop(identity, None)
            _LOCKS.pop(identity, None)
        else:
            _LOCK_USERS[identity] = users


def cached(world_dir: str, cache_key: str, produce: Callable[[], bytes], *,
           persist: bool = True,
           keep: Callable[[], bool] | None = None) -> bytes:
    """The picture for `cache_key`, drawn once however many ask at once.

    `keep` is asked after drawing: a picture whose inputs changed while it
    was being drawn is returned to its caller but not kept.
    """
    body = lookup(world_dir, cache_key)
    if body is not None:
        return body
    lock = _lock_for(world_dir, cache_key)
    try:
        with lock:
            body = lookup(world_dir, cache_key)
            if body is not None:
                return body
            body = produce()
            if keep is None or keep():
                store(world_dir, cache_key, body, persist=persist)
            return body
    finally:
        _release_lock(world_dir, cache_key)


def _entries(world_dir: str) -> list[tuple[str, int, int]]:
    folder = directory(world_dir)
    rows = []
    try:
        names = os.listdir(folder)
    except OSError:
        return rows
    for name in names:
        if name.startswith(".tmp-"):
            continue
        path = os.path.join(folder, name)
        try:
            stat = os.stat(path)
        except OSError:
            continue
        rows.append((path, int(stat.st_size), int(stat.st_mtime_ns)))
    return rows


def disk_bytes(world_dir: str) -> int:
    return sum(size for _path_, size, _mtime in _entries(world_dir))


def prune(world_dir: str, max_bytes: int | None = None) -> int:
    """Delete the least recently used pictures until the world is under budget."""
    limit = DISK_MAX_BYTES if max_bytes is None else max(0, int(max_bytes))
    rows = sorted(_entries(world_dir), key=lambda row: row[2])
    total = sum(row[1] for row in rows)
    removed = 0
    for path, size, _mtime in rows:
        if total <= limit:
            break
        try:
            os.unlink(path)
        except OSError:
            continue
        total -= size
        removed += 1
    return removed


def clear(world_dir: str) -> dict:
    """Forget every kept picture of one world (memory and disk)."""
    MEMORY.discard_world(_world(world_dir))
    removed_files = removed_bytes = 0
    for path, size, _mtime in _entries(world_dir):
        try:
            os.unlink(path)
        except OSError:
            continue
        removed_files += 1
        removed_bytes += size
    return {"removed_files": removed_files, "removed_bytes": removed_bytes}


# ---------------------------------------------------------------------------
# Revisions: what a picture is drawn from, without the look.

def view_files(view_id: str) -> tuple[str, ...]:
    """The saved files a registered saved-field view is drawn from."""
    from .upsample import (SCALED_SOURCE_DEPENDENCIES, SCALED_VIEW_REGISTRY,
                           scaled_view_required_files)
    if view_id not in SCALED_VIEW_REGISTRY:
        return ()
    names = [name for name in SCALED_SOURCE_DEPENDENCIES if name != "presentation.json"]
    names.extend(sorted(scaled_view_required_files(view_id)))
    names.extend(SCALED_VIEW_REGISTRY[view_id].get("cache_dependencies") or ())
    if SCALED_VIEW_REGISTRY[view_id].get("scalar") or SCALED_VIEW_REGISTRY[view_id].get("variants"):
        # A scalar map may be painted with one of the author's own ramps,
        # whose colours an edit changes under the same choice.
        from .colour_ramps import SAVED_FILE as COLOUR_RAMPS
        names.append(COLOUR_RAMPS)
    return tuple(dict.fromkeys(names))


def view_preparation_files(view_id: str) -> tuple[str, ...]:
    """Operational reads used to prepare a view, outside its pixel identity.

    Political hierarchy completion consults the publication guard before any
    write. Its build IDs, timestamps and phase are not saved image inputs;
    any completed geometry changes are tracked by view_files instead.
    """
    from .upsample import SCALED_VIEW_REGISTRY
    return tuple((SCALED_VIEW_REGISTRY.get(view_id) or {}).get("preparation_dependencies") or ())


def view_records(world_dir: str, view_id: str) -> list:
    from .freshness import source_record
    from .upsample import SCALED_VIEW_REGISTRY, unread_summary_parts
    without = unread_summary_parts(view_id)
    rows = [source_record(world_dir, name, without) for name in view_files(view_id)]
    if view_id == "natural_colour":
        from .home_fate import FILE, stamp
        if stamp(world_dir) is not None:
            rows.append(source_record(world_dir, FILE))
    recipe = (SCALED_VIEW_REGISTRY.get(view_id) or {}).get("recipe_version")
    if recipe is not None:
        rows.append(["recipe_version", int(recipe)])
    return rows


def revision_of(view_id: str, records: list) -> str:
    return key("view", view_id, records)[:16]


def view_revision(world_dir: str, view_id: str) -> str:
    """A short token that changes whenever a saved-field view's inputs do."""
    return revision_of(view_id, view_records(world_dir, view_id))


def file_revision(path: str) -> str:
    """A short token that changes whenever a saved file does."""
    from .freshness import stat_stamp
    return key("file", stat_stamp(path))[:16]


def is_volatile(view_id: str) -> bool:
    """Whether an author edit can redraw this view under the same address."""
    return bool(AUTHOR_EDITED_FILES.intersection(view_files(view_id)))


def cache_control(requested: str | None, current: str, *,
                  volatile: bool = False) -> str:
    """Permanent only for an address that names the current picture."""
    if requested and not volatile and requested == current:
        return IMMUTABLE
    return REVALIDATE


def revisions(world_dir: str, view_ids: Iterable[str]) -> dict[str, str]:
    return {view_id: view_revision(world_dir, view_id) for view_id in view_ids}
