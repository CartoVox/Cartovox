"""A byte-limited cache of immutable geometry results
(docs/design/es1-geometry-reader.md, part 3).

The trade engine reads the same world many times: a graph per scope, the
verified corridors, totals per block. Those are immutable for one input,
so they are kept under a :class:`CacheKey` naming everything they depend
on: the source's digest (archive and revision), the frame, the extent, the
level, the fields read, the author's edits and pins, and the model version.

* **Shared reads.** Two callers asking for one key while it is being built
  share the one build.
* **Stale sources.** With ``stamp`` and ``check`` (a
  :class:`world.field_blocks.BlockReader`'s), the source is stamped before
  the build and checked after it; a change publishes nothing.
* **Byte limit.** Least recently used entries are dropped past
  ``max_bytes``; a value larger than the limit is returned, not kept.

Run state that changes year by year (stock, conductance, random streams)
belongs to its run, never here.
"""

from __future__ import annotations

import hashlib
import os
import threading
from collections import OrderedDict
from dataclasses import dataclass
from typing import Any, Callable, Dict, Iterable, NamedTuple, Optional

import numpy as np

from .field_blocks import StaleSource

MiB = 1024 * 1024

#: Files whose bytes are an author's edits and pins.
EDIT_FILES = ("overrides.json", "world_edits.json", "terrain_edits.json", "biome_edits.json",
              "deposit_edits.json", "vector_edits.json")
PIN_FILES = ("history_pins.json", "pins.json")


class CacheKey(NamedTuple):
    source_digest: str
    frame: str
    extent: str
    level: str
    fields: tuple
    edits_digest: str
    pins_digest: str
    model_version: str


def _files_digest(world_dir: Optional[str], names: Iterable[str]) -> str:
    out = hashlib.sha256()
    for name in names:
        path = os.path.join(world_dir, name) if world_dir else ""
        out.update(name.encode())
        try:
            with open(path, "rb") as handle:
                out.update(hashlib.sha256(handle.read()).digest())
        except OSError:
            out.update(b"-")
    return out.hexdigest()[:24]


def source_digest(world_dir: Optional[str]) -> str:
    """The saved archive's identity and the world's revision."""
    if not world_dir:
        return "memory"
    from .field_blocks import _revision
    parts = [_revision(world_dir)]
    for name in ("world_data.npz", "world_config.json"):
        try:
            st = os.stat(os.path.join(world_dir, name))
            parts.append(f"{name}:{st.st_size}:{st.st_mtime_ns}:{st.st_ino}")
        except OSError:
            parts.append(f"{name}:-")
    return hashlib.sha256("|".join(parts).encode()).hexdigest()[:24]


def key_for(world_dir: Optional[str], frame: Any, extent: Any, level: Any,
            fields: Iterable[str], model_version: str) -> CacheKey:
    """The key of a result read from ``world_dir`` (see :class:`CacheKey`)."""
    return CacheKey(source_digest(world_dir), str(frame), repr(extent), str(level),
                    tuple(sorted(fields)), _files_digest(world_dir, EDIT_FILES),
                    _files_digest(world_dir, PIN_FILES), str(model_version))


def size_of(value: Any) -> int:
    """Bytes a value holds: its ``nbytes``, or the sum over a container."""
    if isinstance(value, np.ndarray):
        return int(value.nbytes)
    nbytes = getattr(value, "nbytes", None)
    if isinstance(nbytes, (int, np.integer)):
        return int(nbytes)
    if isinstance(value, dict):
        return sum(size_of(v) for v in value.values()) + 64 * len(value)
    if isinstance(value, (list, tuple)):
        return sum(size_of(v) for v in value) + 8 * len(value)
    return 64


def _freeze(value: Any) -> Any:
    if isinstance(value, np.ndarray):
        value.setflags(write=False)
    elif isinstance(value, dict):
        for v in value.values():
            _freeze(v)
    elif isinstance(value, (list, tuple)):
        for v in value:
            _freeze(v)
    return value


@dataclass
class _Pending:
    done: threading.Event
    value: Any = None
    error: Optional[BaseException] = None


class GeometryCache:
    """Immutable results by key, at most ``max_bytes`` held."""

    def __init__(self, max_bytes: int = 128 * MiB):
        self.max_bytes = int(max_bytes)
        self._held: "OrderedDict[CacheKey, tuple]" = OrderedDict()
        self._pending: Dict[CacheKey, _Pending] = {}
        self._lock = threading.Lock()
        self.bytes = 0
        self.stats = {"hits": 0, "misses": 0, "shared": 0, "evicted": 0, "stale": 0,
                      "too_big": 0}

    def __len__(self) -> int:
        return len(self._held)

    def __contains__(self, key) -> bool:
        return key in self._held

    def get(self, key: CacheKey, build: Callable[[], Any], *,
            stamp: Optional[Callable[[], Any]] = None,
            check: Optional[Callable[[Any], None]] = None) -> Any:
        """The value for ``key``: held, being built by another caller (wait
        for it), or built now by ``build``."""
        with self._lock:
            if key in self._held:
                self._held.move_to_end(key)
                self.stats["hits"] += 1
                return self._held[key][0]
            pending = self._pending.get(key)
            if pending is None:
                pending = self._pending[key] = _Pending(threading.Event())
                mine = True
                self.stats["misses"] += 1
            else:
                mine = False
                self.stats["shared"] += 1
        if not mine:
            pending.done.wait()
            if pending.error is not None:
                raise pending.error
            return pending.value
        try:
            before = stamp() if stamp is not None else None
            value = build()
            if check is not None and stamp is not None:
                try:
                    check(before)
                except StaleSource:
                    with self._lock:
                        self.stats["stale"] += 1
                    raise
            value = _freeze(value)
            pending.value = value
            self._put(key, value)
            return value
        except BaseException as error:
            pending.error = error
            raise
        finally:
            with self._lock:
                self._pending.pop(key, None)
            pending.done.set()

    def _put(self, key: CacheKey, value: Any) -> None:
        size = size_of(value)
        with self._lock:
            if size > self.max_bytes:
                self.stats["too_big"] += 1
                return
            self._held[key] = (value, size)
            self.bytes += size
            while self.bytes > self.max_bytes and self._held:
                _old, (_value, old_size) = self._held.popitem(last=False)
                self.bytes -= old_size
                self.stats["evicted"] += 1

    def clear(self) -> None:
        with self._lock:
            self._held.clear()
            self.bytes = 0
