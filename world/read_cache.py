"""Bounded process-local memoization with isolated mutable results."""
from collections import OrderedDict
import copy
import sys
import threading

import numpy as np


def bounded_size(value, limit):
    """Conservative retained size; stop walking as soon as it cannot fit."""
    pending, seen, size = [value], set(), 0
    while pending:
        item = pending.pop()
        if id(item) in seen:
            continue
        seen.add(id(item))
        size += sys.getsizeof(item)
        if isinstance(item, np.ndarray):
            size += item.nbytes
        elif isinstance(item, dict):
            pending.extend(item.keys())
            pending.extend(item.values())
        elif isinstance(item, (list, tuple, set)):
            pending.extend(item)
        if size > limit:
            break
    return size


class ReadCache:
    def __init__(self, max_bytes, max_entries=16):
        self.max_bytes = max_bytes
        self.max_entries = max_entries
        self.entries = OrderedDict()
        self.bytes = 0
        self.lock = threading.RLock()

    def get(self, key):
        with self.lock:
            row = self.entries.get(key)
            if row is None:
                return None
            self.entries.move_to_end(key)
            value = row[0]
        return copy.deepcopy(value)

    def peek(self, key):
        """The kept value itself, not a copy: for a caller that only reads
        it and copies whatever it hands on."""
        with self.lock:
            row = self.entries.get(key)
            if row is None:
                return None
            self.entries.move_to_end(key)
            return row[0]

    def put(self, key, value):
        size = bounded_size(value, self.max_bytes)
        if size > self.max_bytes:
            with self.lock:
                old = self.entries.pop(key, None)
                if old:
                    self.bytes -= old[1]
            return
        detached = copy.deepcopy(value)
        with self.lock:
            old = self.entries.pop(key, None)
            if old:
                self.bytes -= old[1]
            self.entries[key] = detached, size
            self.bytes += size
            while self.bytes > self.max_bytes or len(self.entries) > self.max_entries:
                _, removed = self.entries.popitem(last=False)
                self.bytes -= removed[1]

    def clear(self):
        with self.lock:
            self.entries.clear()
            self.bytes = 0
