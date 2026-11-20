"""Let world HTTP reads finish before a recovery action moves their folders.

Readers of one or several worlds remain concurrent. A pending move reserves
only its affected paths, then waits for their readers to finish. The server
holds a read through response transmission, including FileResponse bodies.
These are in-process leases; they do not replace live-job registry guards.
"""
from __future__ import annotations

from contextlib import contextmanager
import os
import threading

_CONDITION = threading.Condition()
_READERS: dict[str, int] = {}
_WAITING: dict[str, int] = {}
_MOVING: set[str] = set()


def _key(directory: str) -> str:
    # Folder identities must stay the same on both sides of a rename.
    return os.path.normcase(os.path.realpath(directory))


@contextmanager
def reading(directory: str):
    key = _key(directory)
    with _CONDITION:
        _CONDITION.wait_for(lambda: key not in _MOVING and key not in _WAITING)
        _READERS[key] = _READERS.get(key, 0) + 1
    try:
        yield
    finally:
        with _CONDITION:
            count = _READERS[key] - 1
            if count:
                _READERS[key] = count
            else:
                del _READERS[key]
            _CONDITION.notify_all()


def writer_waiting(directory: str) -> bool:
    """Whether a move for this world is already waiting on active readers."""
    key = _key(directory)
    with _CONDITION:
        return key in _WAITING


@contextmanager
def moving(*directories: str):
    keys = {_key(directory) for directory in directories}
    with _CONDITION:
        for key in keys:
            _WAITING[key] = _WAITING.get(key, 0) + 1
        try:
            # Acquire both restore paths together: simultaneous restores
            # cannot each hold one path while waiting for the other.
            _CONDITION.wait_for(lambda: not keys.intersection(_MOVING)
                                and not any(key in _READERS for key in keys))
            _MOVING.update(keys)
        finally:
            for key in keys:
                count = _WAITING[key] - 1
                if count:
                    _WAITING[key] = count
                else:
                    del _WAITING[key]
            _CONDITION.notify_all()
    try:
        yield
    finally:
        with _CONDITION:
            _MOVING.difference_update(keys)
            _CONDITION.notify_all()
