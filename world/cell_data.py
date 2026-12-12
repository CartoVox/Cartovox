"""Exact saved-cell reads with bounded, content-addressed numeric tiles.

Every request hashes the current archive bytes. Only decompression is reused:
no assumption about file timestamps, world identity, adjacent values or terrain
patterns decides whether a tile is current. JSON reports remain fresh reads.
"""
from collections import OrderedDict
from contextlib import contextmanager
import hashlib
import json
import os
import threading

import numpy as np

from .windows_safe import open_shared

TILE_SIZE = 32
MAX_CACHE_BYTES = 16 * 1024 * 1024
MAX_CACHE_ENTRIES = 4096
_tiles = OrderedDict()
_cache_bytes = 0
_lock = threading.Lock()


class WorldChangedError(ValueError):
    """A saved-cell read overlapped a change to its source world.

    ``reason`` names the check that failed, so a report of this message says
    which one: the archive's bytes, the file under the path, or the revision.
    """

    def __init__(self, reason: str = ''):
        self.reason = reason
        detail = f' ({reason})' if reason else ''
        super().__init__(
            f'The world changed while reading cell data{detail}. Try again.')


def clear_cache():
    global _cache_bytes
    with _lock:
        _tiles.clear()
        _cache_bytes = 0


def cache_info():
    with _lock:
        return {'bytes': _cache_bytes, 'entries': len(_tiles)}


def _get(key):
    with _lock:
        tile = _tiles.get(key)
        if tile is not None:
            _tiles.move_to_end(key)
        return tile


def _put(key, tile):
    global _cache_bytes
    if tile.nbytes > MAX_CACHE_BYTES:
        return
    tile.flags.writeable = False
    with _lock:
        old = _tiles.pop(key, None)
        if old is not None:
            _cache_bytes -= old.nbytes
        _tiles[key] = tile
        _cache_bytes += tile.nbytes
        while _cache_bytes > MAX_CACHE_BYTES or len(_tiles) > MAX_CACHE_ENTRIES:
            _, removed = _tiles.popitem(last=False)
            _cache_bytes -= removed.nbytes


def _stamp(stat):
    # Which file, how long, when last written. Not the change time: macOS and
    # Linux move st_ctime for metadata alone -- an extended attribute, a
    # permission, a sync client marking the file uploaded -- so a world whose
    # bytes never changed was refused on every click. The content digest is
    # what decides that the bytes are the same; this only notices a rewrite.
    return (stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns)


def _path_stamp(path):
    return _stamp(os.stat(path))


def _digest(stream):
    stream.seek(0)
    hasher = hashlib.sha256()
    for chunk in iter(lambda: stream.read(1024 * 1024), b''):
        hasher.update(chunk)
    return hasher.digest()


class _Field:
    def __init__(self, owner, name):
        self.owner, self.name = owner, name
        with owner.saved.zip.open(name + '.npy') as stream:
            version = np.lib.format.read_magic(stream)
            if version == (1, 0):
                self.shape, _, dtype = np.lib.format.read_array_header_1_0(stream)
            elif version == (2, 0):
                self.shape, _, dtype = np.lib.format.read_array_header_2_0(stream)
            else:
                # Unusual archive formats retain NumPy's normal reader.
                array = owner.saved[name]
                self.shape, dtype = array.shape, array.dtype
        if dtype.hasobject:
            raise ValueError('Object arrays cannot be loaded when allow_pickle=False')
        self.dtype = dtype
        self.ndim = len(self.shape)

    def __getitem__(self, position):
        # A stacked field (months, an Observed Earth lake's bit words) is
        # read [lead, row, col], its lead axis whole in the tile.
        *lead, row, col = position
        row, col = int(row), int(col)
        height, width = self.shape[-2:]
        if not (0 <= row < height and 0 <= col < width):
            raise IndexError('cell is outside the saved field')
        points = self.owner.points
        if points is not None and self.name != '_address' and self.name in points.dtype.fields:
            address = row * width + col
            index = points['_address'].searchsorted(address)
            if index < len(points) and points['_address'][index] == address:
                return points[self.name][index]
        y, x = row // TILE_SIZE * TILE_SIZE, col // TILE_SIZE * TILE_SIZE
        key = (*self.owner.key, self.name, y, x)
        tile = self.owner.pending.get(key)
        if tile is None:
            tile = _get(key)
        if tile is None:
            # Decode the exact field, retaining only a small, exact tile.
            # Copy avoids keeping the full grid alive through a NumPy view.
            tile = self.owner.saved[self.name][..., y:y + TILE_SIZE, x:x + TILE_SIZE].copy()
            # Publish only after the entire archive read passes its consistency
            # check. A concurrent writer must not poison the old content key.
            self.owner.remember(key, tile)
        return tile[(*lead, row - y, col - x)]


class _CellData:
    def __init__(self, saved, key):
        self.saved, self.key = saved, key
        self.files = saved.files
        self.points = _get((*key, "points"))
        self._fields = {}
        self.pending = OrderedDict()
        self.pending_bytes = 0

    def remember(self, key, tile):
        if tile.nbytes > MAX_CACHE_BYTES:
            return
        self.pending[key] = tile
        self.pending_bytes += tile.nbytes
        while (self.pending_bytes > MAX_CACHE_BYTES
               or len(self.pending) > MAX_CACHE_ENTRIES):
            _, removed = self.pending.popitem(last=False)
            self.pending_bytes -= removed.nbytes

    def __getitem__(self, name):
        if name not in self.files:
            raise KeyError(name)
        if name not in self._fields:
            field = _Field(self, name)
            # Archive scalars have no (row, col) tile. Keep their tiny exact
            # arrays available to readers of the saved orbital snapshot.
            self._fields[name] = (self.saved[name] if field.ndim < 2
                                  and np.prod(field.shape) <= 1 else field)
        return self._fields[name]


def _revision_token(path):
    try:
        with open(os.path.join(os.path.dirname(path), 'world.json'), 'rb') as stream:
            content = stream.read()
        try:
            manifest = json.loads(content)
        except (ValueError, UnicodeDecodeError):
            # An incomplete or malformed manifest must still invalidate a read.
            return content
        if not isinstance(manifest, dict):
            return content
        # Names, notes, favorites and health reports do not change cell data.
        # The archive itself is checked independently, including legacy worlds.
        return manifest.get('active_revision')
    except FileNotFoundError:
        return None


def _check_unchanged(stream, digest, before, path, path_before, revision):
    """Refuse a finished read if anything it depended on moved under it."""
    if _digest(stream) != digest:
        raise WorldChangedError('archive bytes changed during the read')
    if _stamp(os.fstat(stream.fileno())) != before:
        raise WorldChangedError('archive written during the read')
    try:
        if _path_stamp(path) != path_before:
            raise WorldChangedError('archive replaced during the read')
        if _revision_token(path) != revision:
            raise WorldChangedError('world revision changed during the read')
    except FileNotFoundError:
        raise WorldChangedError('archive removed during the read') from None


@contextmanager
def open_cell_data(path):
    """Pin one archive; refuse a result if it or the revision changes mid-read."""
    # Preserve the selected world's metadata location even for linked archives.
    path = os.path.abspath(path)
    revision = _revision_token(path)
    # Compare each kind of stat with itself. Windows may report different file
    # metadata through a pathname and an open descriptor even for the same
    # unchanged file; cross-comparing os.stat(path) with os.fstat(fd) would
    # reject every cell read, and retries cannot make that mismatch settle.
    path_before = _path_stamp(path)
    # A buffered reader may satisfy the second digest from bytes retained before
    # an in-place rewrite, especially for small archives. Always reread the file.
    with open_shared(path, 'rb', buffering=0) as stream:
        before = _stamp(os.fstat(stream.fileno()))
        digest = _digest(stream)
        if _stamp(os.fstat(stream.fileno())) != before:
            raise WorldChangedError('archive written while it was hashed')
        stream.seek(0)
        with np.load(stream, allow_pickle=False) as saved:
            data = _CellData(saved, (path, digest))
            yield data
        # Windows ctime can mean creation time. Check content again so even an
        # in-place edit that preserves all timestamps cannot poison a cache key.
        _check_unchanged(stream, digest, before, path, path_before, revision)
        for key, tile in data.pending.items():
            _put(key, tile)


def warm_points(path, shape, points):
    """Sample scattered named cells once per grid, within the tile budget.

    Only ordinary 2-D fields on this grid participate. The sparse table is
    another read-only tile under the archive digest. Unknown cells and
    stacked/lower-resolution fields still take the normal path.
    """
    h, w = shape
    addresses = sorted({r * w + c for r, c in points if 0 <= r < h and 0 <= c < w})
    if not addresses:
        return
    with open_cell_data(path) as data:
        if data.points is not None:
            return
        columns = [('_address', np.int64)]
        for name in data.files:
            field = data[name]
            if name != '_address' and field.shape == shape and field.dtype.kind in 'biuf':
                columns.append((name, field.dtype))
        dtype = np.dtype(columns)
        if dtype.itemsize * len(addresses) > MAX_CACHE_BYTES // 2:
            return
        table = np.empty(len(addresses), dtype=dtype)
        table['_address'] = addresses
        cells = np.divmod(table['_address'], w)
        for name, _ in columns[1:]:
            table[name] = data.saved[name][cells]
        data.remember((*data.key, "points"), table)


class _PinnedCellData:
    """Whole decoded fields of one pinned archive, decoded once each."""

    def __init__(self, saved):
        self.saved = saved
        self.files = saved.files
        self._fields = {}
        #: Derived whole-grid readings (the seasons' temperatures) made once
        #: per scope; read-only, like the fields they come from.
        self.memo = {}

    def __getitem__(self, name):
        if name not in self.files:
            raise KeyError(name)
        field = self._fields.get(name)
        if field is None:
            field = np.asarray(self.saved[name])
            field.flags.writeable = False
            self._fields[name] = field
        return field


@contextmanager
def pinned_cell_data(path):
    """One archive for many cell reads: checked once when opened, once at the end.

    ``open_cell_data`` digests the archive twice per read and keeps only small
    tiles, which is right for one inspector click and ruinous for a book of
    dossiers: every scattered place decoded whole fields again, and a Full
    world's archive was hashed twice per place. Inside this scope each field
    is decoded once and kept until the scope closes, so memory is bounded by
    the fields actually read. The same change checks guard the whole scope.
    """
    path = os.path.abspath(path)
    revision = _revision_token(path)
    path_before = _path_stamp(path)
    with open_shared(path, 'rb', buffering=0) as stream:
        before = _stamp(os.fstat(stream.fileno()))
        digest = _digest(stream)
        if _stamp(os.fstat(stream.fileno())) != before:
            raise WorldChangedError('archive written while it was hashed')
        stream.seek(0)
        with np.load(stream, allow_pickle=False) as saved:
            yield _PinnedCellData(saved)
        _check_unchanged(stream, digest, before, path, path_before, revision)
