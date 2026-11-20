"""Disposable, bounded results qualified by exact inputs and implementation.

Only JSON values are read from disk. A damaged record is a miss; callers
continue to read their current inputs, including the bytes of numerical fields.
No file stamp, edit radius or earlier publication verdict grants reuse.
"""
from __future__ import annotations

import copy
from contextlib import contextmanager
from contextvars import ContextVar
import hashlib
import json
import pickle
import os
import struct
import sys
from collections.abc import Mapping
from pathlib import Path

import numpy as np

from .publication_reuse import fingerprint, renderer_identity
from .manifest import atomic_write_json


_READ_ONLY = ContextVar('read_only_publication_results', default=False)


@contextmanager
def read_only_results():
    """Inspection may use these caches, but none of its nested readers writes."""
    token = _READ_ONLY.set(True)
    try:
        yield
    finally:
        _READ_ONLY.reset(token)


def input_digest(value):
    """Hash typed in-memory inputs in one traversal; never unpickle a cache."""
    return hashlib.sha256(pickle.dumps(value, protocol=5)).hexdigest()


def json_digest(value):
    """Hash JSON-shaped evidence independently of shared object identities."""
    try:
        encoded = json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False)
    except (TypeError, ValueError):
        # Non-JSON callers still work; extra alias-sensitive misses are safe.
        return input_digest(value)
    return hashlib.sha256(encoded.encode('utf-8')).hexdigest()


def _receipt(identity, key, value):
    # Publication preserves mapping order in its saved bytes, so the
    # receipt also treats a reordered result as damaged.
    return hashlib.sha256(json.dumps((identity, key, value), ensure_ascii=False,
                                     allow_nan=False).encode('utf-8')).hexdigest()


def archive_member_key(archive, name):
    """Hash a member's actual compressed bytes, not its CRC or file stamp.

    A previously validated, identical member needs no repeated inflation.
    The local header (except ZIP dates), filename, sizes, CRC and compression
    flags qualify it too. Unsupported NumPy/ZIP readers simply use the full
    validation path. This never deserializes a cache with pickle.
    """
    members = getattr(archive, '_files', None)
    if not isinstance(members, Mapping):
        return None
    try:
        zipped = archive.zip
        entry = zipped.getinfo(members[name])
        with zipped._lock:
            handle = zipped.fp
            position = handle.tell()
            before = os.fstat(handle.fileno())
            try:
                handle.seek(entry.header_offset)
                header = handle.read(30)
                parts = struct.unpack('<4s5H3I2H', header)
                if parts[0] != b'PK\x03\x04':
                    return None
                digest = hashlib.sha256()
                digest.update(header[:10] + header[14:])
                digest.update(repr((entry.filename, entry.flag_bits, entry.compress_type,
                                    entry.CRC, entry.file_size, entry.compress_size)).encode())
                remaining = parts[-2] + parts[-1] + entry.compress_size
                while remaining:
                    chunk = handle.read(min(remaining, 1024 * 1024))
                    if not chunk:
                        return None
                    digest.update(chunk)
                    remaining -= len(chunk)
                after = os.fstat(handle.fileno())
                if ((before.st_size, before.st_mtime_ns, before.st_ctime_ns) !=
                        (after.st_size, after.st_mtime_ns, after.st_ctime_ns)):
                    return None
                return digest.hexdigest()
            finally:
                handle.seek(position)
    except (OSError, ValueError, KeyError, AttributeError, struct.error):
        return None


class ResultMemo:
    MAX_BYTES = 8 * 1024**2
    MAX_ENTRIES = 8192

    def __init__(self, root, name, *, identity=None, read=True):
        self.path = Path(root) / '.stage-cache' / (name + '.json')
        self.identity = fingerprint((renderer_identity() if identity is None else identity,
                                     np.__version__, sys.version_info[:2]))
        self.old, self.next = {}, {}
        self.bytes = self.hits = self.misses = 0
        self.read = read
        if not read:
            return
        try:
            if self.path.stat().st_size <= self.MAX_BYTES:
                data = json.loads(self.path.read_text(encoding="utf-8"))
                if data.get('identity') == self.identity and isinstance(data.get('entries'), dict):
                    self.old = data['entries']
        except (OSError, ValueError, AttributeError, RecursionError):
            pass

    def get(self, key, *, accept=None):
        if not self.read:
            return None
        record = self.next.get(key, self.old.get(key))
        if isinstance(record, dict) and set(record) == {'value', 'digest'}:
            value = record['value']
            try:
                intact = record['digest'] == _receipt(self.identity, key, value)
            except (ValueError, RecursionError):
                intact = False
            if intact and (accept is None or accept(value)):
                self._keep(key, record)
                self.hits += 1
                return copy.deepcopy(value)
        self.misses += 1
        return None

    def put(self, key, value):
        # Preserve tuple/list and integer/string-key distinctions. A caller
        # with richer results must encode them explicitly, or simply miss.
        try:
            encoded = json.loads(json.dumps(value, allow_nan=False))
            if encoded != value:
                return
            record = {'value': encoded, 'digest': _receipt(self.identity, key, encoded)}
            self._keep(key, record)
        except (TypeError, ValueError):
            pass

    def _keep(self, key, record):
        if key in self.next:
            return
        size = len(json.dumps(record, ensure_ascii=False).encode('utf-8')) + len(key) + 16
        if len(self.next) < self.MAX_ENTRIES and self.bytes + size < self.MAX_BYTES - 1024:
            self.next[key] = record
            self.bytes += size

    def save(self):
        if _READ_ONLY.get():
            return
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            atomic_write_json(str(self.path), {'identity': self.identity, 'entries': self.next}, compact=True)
        except OSError:
            pass
