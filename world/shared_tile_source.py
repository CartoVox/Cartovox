"""One temporary, read-only mapping per prepared tile source.

The parent holds a fresh NamedTemporaryFile through the prepare barrier.
Only raw numerical buffers go there. The object graph travels exclusively
over the process pool's trusted channel, never via a world or cache file.
After all processes map it the parent closes/unlinks it. On Windows every
opener shares delete access and the OS reclaims it after the last view.
"""
from __future__ import annotations

import copy
import mmap
import os
import pickle
import threading
import zlib


def _open(path, flags):
    return os.open(path, flags | getattr(os, "O_TEMPORARY", 0))


def write(world_dir, levels, path):
    """Prepare once, including drainage and the first river levels."""
    from . import map_tiles
    map_tiles.warm_source(world_dir, levels)
    key, source = next(reversed(map_tiles._SOURCES.items()))
    source = copy.copy(source)
    has_lock = hasattr(source, "level_run_lock")
    if has_lock:
        del source.level_run_lock
    spans = []
    with open(path, "r+b", opener=_open) as file:
        def place(buffer):
            raw = buffer.raw()
            if not raw.nbytes:
                return True
            offset = (file.tell() + 63) & ~63
            file.seek(offset)
            file.write(raw)
            spans.append((offset, raw.nbytes))
            return False

        # Include short river lines too. Tens of thousands of them in a
        # Full source otherwise exceed the process channel's message budget.
        description = zlib.compress(pickle.dumps(source, protocol=5, buffer_callback=place), 1)
    if not spans or len(description) > 16 * 1024**2:
        return None
    return key, has_lock, description, spans


def install(path, snapshot):
    """Buffers retain their mapping through ndarray.base. Mutable caches,
    lock and level dictionaries are local to each drawing process."""
    from . import map_tiles
    from .allocator import release_freed_blocks, trim_heap
    key, has_lock, description, spans = snapshot
    with open(path, "rb", opener=_open) as file:
        data = memoryview(mmap.mmap(file.fileno(), 0, access=mmap.ACCESS_READ))
    buffers = (data[offset:offset+size] for offset, size in spans)
    source = pickle.loads(zlib.decompress(description), buffers=buffers)
    if has_lock:
        source.level_run_lock = threading.Lock()
    map_tiles._SOURCES.clear()
    map_tiles._SOURCES[key] = source
    trim_heap()
    release_freed_blocks()
