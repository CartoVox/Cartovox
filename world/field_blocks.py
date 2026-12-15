"""Bounded reads of a saved archive (docs/design/es1-geometry-reader.md, part 1).

``WorldFieldSource`` decodes a whole ``.npy`` member and then cuts a window
from it. On a 16,384 x 8,192 world that is half a gigabyte per float field
for every window. A :class:`BlockReader` reads the same archive in row
blocks instead:

* every member's header is read first, and an archive whose members are
  not the plain numeric arrays a world saves is refused before anything is
  inflated (:class:`ArchiveRefused`);
* a pass opens each member it needs once and inflates it once, in storage
  order, top row first. It drops the rows above the window and stops at the
  window's last row, and holds one block of rows per member at a time;
* reductions run block by block in a fixed order, so their result does not
  depend on the block size;
* tiles a job visits again and again are spooled once into private,
  quota-limited scratch (:class:`Scratch`);
* :meth:`BlockReader.stamp` names the archive and the world revision it
  was read at, and :meth:`BlockReader.check` says whether that is still so,
  before a cache publishes what was read.

A member on a coarser frame (the half-size seasonal fields) is a group of
its own: one pass reads one frame, and :meth:`BlockReader.window_for` and
:meth:`BlockReader.frame_for` place a window of the grid on it.
"""

from __future__ import annotations

import math
import os
import shutil
import tempfile
import zipfile
from collections import Counter
from dataclasses import dataclass, field
from typing import Dict, Iterable, Iterator, Mapping, Optional, Sequence, Tuple

import numpy as np

MiB = 1024 * 1024

#: The dtype kinds a saved world's arrays use: bool, signed, unsigned, float.
NUMERIC_KINDS = frozenset("biuf")

#: Bytes inflated at a time when rows above a window are dropped.
SKIP_CHUNK = MiB


class ArchiveRefused(ValueError):
    """An archive, member or request outside what a world saves."""


class StaleSource(RuntimeError):
    """The archive or the world's revision changed since it was read."""


class ScratchFull(OSError):
    """Spooling these tiles would pass the scratch quota."""


@dataclass(frozen=True)
class Limits:
    """What a member and a request may be."""

    #: The longest side of a member's first two dimensions.
    max_side: int = 16384
    #: Cells of a member's first two dimensions (16,384 x 8,192).
    max_cells: int = 16384 * 8192
    #: A member's uncompressed array bytes (an 8-byte 16K field).
    max_member_bytes: int = 16384 * 8192 * 8
    #: Members an archive may hold.
    max_members: int = 4096
    #: Dimensions a member may have.
    max_ndim: int = 3
    #: One assembled window.
    max_window_bytes: int = 64 * MiB


@dataclass(frozen=True)
class MemberInfo:
    name: str
    dtype: np.dtype
    shape: Tuple[int, ...]
    header_bytes: int
    compressed_bytes: int

    @property
    def nbytes(self) -> int:
        return int(np.prod(self.shape, dtype=np.int64)) * self.dtype.itemsize

    @property
    def row_bytes(self) -> int:
        if not self.shape:
            return self.dtype.itemsize
        return int(np.prod(self.shape[1:], dtype=np.int64)) * self.dtype.itemsize


@dataclass
class Block:
    """Rows ``r0:r1`` and columns ``c0:c1`` of a pass (``c1`` past the
    width when the window runs over the east-west seam)."""

    r0: int
    r1: int
    c0: int
    c1: int
    arrays: Dict[str, np.ndarray]


@dataclass
class Stats:
    bytes_inflated: int = 0
    members_opened: int = 0
    passes: int = 0
    peak_block_bytes: int = 0

    def as_dict(self) -> Dict[str, int]:
        return dict(self.__dict__)


def _read_header(handle):
    major, minor = np.lib.format.read_magic(handle)
    if (major, minor) == (1, 0):
        return np.lib.format.read_array_header_1_0(handle)
    if (major, minor) in ((2, 0), (3, 0)):
        return np.lib.format.read_array_header_2_0(handle)
    raise ArchiveRefused(f"unknown .npy version {major}.{minor}")


def _readinto(stream, buffer) -> int:
    view = memoryview(buffer)
    got = 0
    while got < len(view):
        n = stream.readinto(view[got:])
        if not n:
            break
        got += n
    return got


class BlockReader:
    """Bounded reads of one ``.npz`` archive (see the module's note).

    ``expected`` maps a member name to ``(kind_or_dtype, shape_or_None)``:
    every one must be there and match. ``world_dir`` is the world whose
    manifest revision the stamp records (default: the archive's folder).
    """

    def __init__(self, path: str, *, expected: Optional[Mapping[str, tuple]] = None,
                 limits: Limits = Limits(), world_dir: Optional[str] = None):
        self.path = os.fspath(path)
        self.limits = limits
        self.world_dir = os.fspath(world_dir) if world_dir else os.path.dirname(self.path)
        self.stats = Stats()
        self.members: Dict[str, MemberInfo] = {}
        self._infos: Dict[str, zipfile.ZipInfo] = {}
        self._inspect()
        if expected:
            self._expect(expected)

    def __repr__(self) -> str:
        return f"BlockReader({self.path!r})"

    # -- headers ----------------------------------------------------------

    def _inspect(self) -> None:
        try:
            archive = zipfile.ZipFile(self.path)
        except zipfile.BadZipFile as error:
            raise ArchiveRefused(f"not a zip archive: {error}") from None
        with archive:
            infos = archive.infolist()
            if len(infos) > self.limits.max_members:
                raise ArchiveRefused("too many members")
            for info in infos:
                if info.is_dir():
                    continue
                if not info.filename.endswith(".npy") or "/" in info.filename \
                        or "\\" in info.filename:
                    raise ArchiveRefused(f"{info.filename!r} is not a saved array")
                if info.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
                    raise ArchiveRefused(f"{info.filename!r} uses an unknown compression")
                name = info.filename[:-4]
                with archive.open(info) as handle:
                    try:
                        shape, fortran, dtype = _read_header(handle)
                    except ValueError as error:
                        raise ArchiveRefused(f"{name!r}: {error}") from None
                    header = handle.tell() if hasattr(handle, "tell") else None
                if header is None:  # pragma: no cover - zipfile streams tell
                    raise ArchiveRefused(f"{name!r}: header length unknown")
                dtype = np.dtype(dtype)
                if dtype.kind not in NUMERIC_KINDS or dtype.fields is not None \
                        or dtype.subdtype is not None:
                    raise ArchiveRefused(f"{name!r} is not a plain numeric array ({dtype})")
                if dtype.byteorder == ">" or (dtype.byteorder == "=" and not np.little_endian):
                    raise ArchiveRefused(f"{name!r} is big-endian")
                if fortran and len(shape) > 1:
                    raise ArchiveRefused(f"{name!r} is Fortran-ordered")
                shape = tuple(int(v) for v in shape)
                if len(shape) > self.limits.max_ndim or any(v < 0 for v in shape):
                    raise ArchiveRefused(f"{name!r} has shape {shape}")
                if len(shape) >= 2:
                    if max(shape[:2]) > self.limits.max_side or \
                            shape[0] * shape[1] > self.limits.max_cells:
                        raise ArchiveRefused(f"{name!r} is larger than a world ({shape})")
                info_member = MemberInfo(name, dtype, shape, int(header), info.compress_size)
                if info_member.nbytes > self.limits.max_member_bytes:
                    raise ArchiveRefused(f"{name!r} is larger than a world's field")
                if info.file_size != header + info_member.nbytes:
                    raise ArchiveRefused(f"{name!r} does not hold the array its header names")
                self.members[name] = info_member
                self._infos[name] = info

    def _expect(self, expected: Mapping[str, tuple]) -> None:
        for name, (kind, shape) in expected.items():
            member = self.members.get(name)
            if member is None:
                raise ArchiveRefused(f"{name!r} is missing")
            if isinstance(kind, str) and len(kind) == 1:
                if member.dtype.kind != kind:
                    raise ArchiveRefused(f"{name!r} is {member.dtype}, not kind {kind!r}")
            elif kind is not None and member.dtype != np.dtype(kind):
                raise ArchiveRefused(f"{name!r} is {member.dtype}, not {np.dtype(kind)}")
            if shape is not None and tuple(shape) != member.shape:
                raise ArchiveRefused(f"{name!r} is {member.shape}, not {tuple(shape)}")

    @property
    def files(self) -> Tuple[str, ...]:
        return tuple(self.members)

    @property
    def grid(self) -> Tuple[int, int]:
        """The world's grid: the shape of its heights, or its most common
        2-D shape."""
        if "elevation" in self.members and len(self.members["elevation"].shape) == 2:
            return self.members["elevation"].shape
        shapes = Counter(m.shape[:2] for m in self.members.values() if len(m.shape) >= 2)
        if not shapes:
            raise ArchiveRefused("the archive holds no grid")
        return max(shapes.items(), key=lambda item: (item[1], item[0]))[0]

    def groups(self, names: Iterable[str]) -> Dict[Tuple[int, int], Tuple[str, ...]]:
        """``names`` grouped by their frame (first two dimensions)."""
        out: Dict[Tuple[int, int], list] = {}
        for name in names:
            member = self._member(name)
            if len(member.shape) < 2:
                raise ArchiveRefused(f"{name!r} is not on a grid")
            out.setdefault(member.shape[:2], []).append(name)
        return {shape: tuple(group) for shape, group in out.items()}

    def _member(self, name: str) -> MemberInfo:
        try:
            return self.members[name]
        except KeyError:
            raise KeyError(name) from None

    # -- frames -----------------------------------------------------------

    def window_for(self, name: str, rows: Sequence[int], cols: Sequence[int]):
        """A window ``rows``/``cols`` of the grid placed on ``name``'s own
        frame: the start rounded down, the end up."""
        h, w = self.grid
        mh, mw = self._member(name).shape[:2]
        if (mh, mw) == (h, w):
            return (int(rows[0]), int(rows[1])), (int(cols[0]), int(cols[1]))
        sy, sx = mh / h, mw / w
        return ((int(math.floor(rows[0] * sy)), int(math.ceil(rows[1] * sy))),
                (int(math.floor(cols[0] * sx)), int(math.ceil(cols[1] * sx))))

    def frame_for(self, name: str, frame):
        """The frame ``name`` is sampled on: ``frame`` itself when it is on
        the grid, the same world sampled more coarsely when not."""
        mh, mw = self._member(name).shape[:2]
        if (mh, mw) == tuple(frame.shape):
            return frame
        from .frames import GlobalFrame
        from .grid_for import grid_for, is_flat
        if self.world_dir and is_flat(self.world_dir):
            return GlobalFrame.of(grid_for(self.world_dir, mw, mh, 0.0))
        return GlobalFrame(mw, mh, frame.radius_km)

    # -- stamps -----------------------------------------------------------

    def stamp(self) -> tuple:
        """The archive and the world revision this reader reads."""
        try:
            st = os.stat(self.path)
            identity = (os.path.realpath(self.path), st.st_size, st.st_mtime_ns, st.st_ino)
        except OSError:
            identity = (os.path.realpath(self.path), None, None, None)
        import hashlib
        crcs = hashlib.sha256(repr(sorted((name, info.CRC) for name, info in
                                          self._infos.items())).encode()).hexdigest()[:16]
        return identity + (crcs, _revision(self.world_dir))

    def check(self, stamp: tuple) -> None:
        """Raise :class:`StaleSource` unless the archive and revision are
        still the ones ``stamp`` names."""
        now = self.stamp()
        if now[:4] != stamp[:4] or now[-1] != stamp[-1]:
            raise StaleSource(f"{self.path} changed while it was read")

    # -- passes -----------------------------------------------------------

    def _window(self, shape, rows, cols):
        h, w = shape[:2]
        r0, r1 = (0, h) if rows is None else (int(rows[0]), int(rows[1]))
        c0, c1 = (0, w) if cols is None else (int(cols[0]), int(cols[1]))
        if not (0 <= r0 <= r1 <= h):
            raise ArchiveRefused(f"rows {r0}:{r1} are not on a {h}-row grid")
        if not (0 <= c0 < max(w, 1) and c0 <= c1 and c1 - c0 <= w and c1 <= 2 * w):
            raise ArchiveRefused(f"columns {c0}:{c1} are not on a {w}-column grid")
        return r0, r1, c0, c1

    def blocks(self, names: Iterable[str], rows=None, cols=None,
               block_rows: int = 256) -> Iterator[Block]:
        """Rows of ``names`` (one frame) in blocks of ``block_rows``, in
        storage order. Each member is inflated once; rows above the window
        are dropped as they are inflated and nothing below it is read."""
        names = list(dict.fromkeys(names))
        if not names:
            return
        groups = self.groups(names)
        if len(groups) != 1:
            raise ArchiveRefused("one pass reads one frame; group the names first")
        shape = self._member(names[0]).shape
        r0, r1, c0, c1 = self._window(shape, rows, cols)
        w = shape[1]
        block_rows = max(1, int(block_rows))
        self.stats.passes += 1
        with zipfile.ZipFile(self.path) as archive:
            streams = {}
            try:
                for name in names:
                    handle = archive.open(self._infos[name])
                    streams[name] = handle
                    self.stats.members_opened += 1
                    header = self.members[name].header_bytes
                    self._skip(handle, header + r0 * self.members[name].row_bytes)
                for start in range(r0, r1, block_rows):
                    count = min(block_rows, r1 - start)
                    arrays = {}
                    held = 0
                    for name in names:
                        member = self.members[name]
                        size = count * member.row_bytes
                        raw = bytearray(size)
                        if _readinto(streams[name], raw) != size:
                            raise ArchiveRefused(f"{name!r} ended early")
                        self.stats.bytes_inflated += size
                        held += size
                        rows_of = np.frombuffer(raw, dtype=member.dtype).reshape(
                            (count,) + member.shape[1:])
                        arrays[name] = _cut_cols(rows_of, c0, c1, w)
                    self.stats.peak_block_bytes = max(self.stats.peak_block_bytes, held)
                    yield Block(start, start + count, c0, c1, arrays)
            finally:
                for handle in streams.values():
                    handle.close()

    def _skip(self, handle, count: int) -> None:
        buffer = bytearray(min(SKIP_CHUNK, max(count, 1)))
        left = count
        while left > 0:
            part = memoryview(buffer)[:min(left, len(buffer))]
            got = _readinto(handle, part)
            if got != len(part):
                raise ArchiveRefused("a member ended early")
            self.stats.bytes_inflated += got
            left -= got

    def read_window(self, names: Iterable[str], rows=None, cols=None, *,
                    block_rows: int = 256) -> Dict[str, np.ndarray]:
        """One window of ``names`` (one frame), assembled from blocks."""
        names = list(dict.fromkeys(names))
        if not names:
            return {}
        shape = self._member(names[0]).shape
        r0, r1, c0, c1 = self._window(shape, rows, cols)
        size = sum((r1 - r0) * (c1 - c0) * self.members[n].row_bytes // max(shape[1], 1)
                   for n in names)
        if size > self.limits.max_window_bytes:
            raise ArchiveRefused(f"a window of {size} bytes is over the limit")
        parts: Dict[str, list] = {name: [] for name in names}
        for block in self.blocks(names, (r0, r1), (c0, c1), block_rows):
            for name in names:
                parts[name].append(block.arrays[name])
        out = {}
        for name in names:
            member = self.members[name]
            if parts[name]:
                out[name] = np.concatenate(parts[name], axis=0)
            else:
                out[name] = np.zeros((0, c1 - c0) + member.shape[2:], dtype=member.dtype)
        return out

    def reduce(self, name: str, factor: int, how: str = "sum", rows=None, cols=None
               ) -> np.ndarray:
        """``name`` reduced over ``factor`` x ``factor`` cell blocks (the last
        ones partial), block row by block row in a fixed order."""
        member = self._member(name)
        if len(member.shape) != 2:
            raise ArchiveRefused(f"{name!r} is not a 2-D field")
        factor = max(1, int(factor))
        r0, r1, c0, c1 = self._window(member.shape, rows, cols)
        if how not in REDUCERS:
            raise ValueError(f"unknown reduction {how!r}")
        cstarts = np.arange(0, c1 - c0, factor)
        coarse = -(-(r1 - r0) // factor)
        acc = None
        per = factor * max(1, 256 // factor) if factor <= 256 else 256
        for block in self.blocks([name], (r0, r1), (c0, c1), per):
            local = np.arange(block.r0 - r0, block.r1 - r0) // factor
            starts = np.flatnonzero(np.r_[True, local[1:] != local[:-1]])
            part = _reduce_block(block.arrays[name], starts, cstarts, how)
            if acc is None:
                acc = np.zeros((coarse, cstarts.size), dtype=part.dtype)
                if how in ("min", "all"):
                    acc[...] = _top(part.dtype)
                elif how == "max":
                    acc[...] = _bottom(part.dtype)
            for k, group in enumerate(local[starts].tolist()):
                acc[group] = _combine(acc[group], part[k], how)
        if acc is None:
            return np.zeros((0, cstarts.size))
        if how == "mean":
            heights = np.minimum(factor, (r1 - r0) - np.arange(coarse) * factor)
            widths = np.minimum(factor, (c1 - c0) - cstarts)
            return acc / (heights[:, None] * widths[None, :])
        return acc


REDUCERS = ("sum", "mean", "min", "max", "any", "all", "count")


def _reduce_block(value, rstarts, cstarts, how):
    """``value`` reduced over row groups starting at ``rstarts`` and column
    groups at ``cstarts``. Rows reduce group by group with buffered casts,
    so nothing as large as the block is widened."""
    ends = list(rstarts[1:]) + [value.shape[0]]
    rows = []
    for start, end in zip(rstarts.tolist(), ends):
        part = value[start:end]
        if how in ("sum", "mean"):
            kind = np.int64 if part.dtype.kind in "biu" and how == "sum" else np.float64
            rows.append(part.sum(axis=0, dtype=kind))
        elif how == "count":
            rows.append(np.count_nonzero(part, axis=0).astype(np.int64))
        elif how == "min":
            rows.append(part.min(axis=0))
        elif how == "max":
            rows.append(part.max(axis=0))
        elif how == "any":
            rows.append(part.any(axis=0))
        else:
            rows.append(part.all(axis=0))
    rows = np.stack(rows)
    if how in ("sum", "mean", "count"):
        return np.add.reduceat(rows, cstarts, axis=1)
    if how in ("min", "all"):
        return np.minimum.reduceat(rows, cstarts, axis=1)
    return np.maximum.reduceat(rows, cstarts, axis=1)


def _combine(left, right, how):
    if how in ("sum", "mean", "count"):
        return left + right
    if how in ("min", "all"):
        return np.minimum(left, right)
    return np.maximum(left, right)


def _top(dtype):
    if dtype == np.bool_:
        return True
    return np.inf if dtype.kind == "f" else np.iinfo(dtype).max


def _bottom(dtype):
    if dtype == np.bool_:
        return False
    return -np.inf if dtype.kind == "f" else np.iinfo(dtype).min


def _cut_cols(rows: np.ndarray, c0: int, c1: int, w: int) -> np.ndarray:
    if c0 == 0 and c1 == w:
        return rows
    if c1 <= w:
        return np.ascontiguousarray(rows[:, c0:c1])
    return np.concatenate([rows[:, c0:], rows[:, :c1 - w]], axis=1)


def _revision(world_dir: Optional[str]) -> str:
    if not world_dir:
        return ""
    try:
        from .editable_terrain import revision_token
        return revision_token(world_dir)
    except Exception:  # noqa: BLE001 - an unreadable manifest is "no revision"
        return ""


def open_world(world_dir: str, **kwargs) -> BlockReader:
    """A reader on a saved world's ``world_data.npz``."""
    return BlockReader(os.path.join(os.fspath(world_dir), "world_data.npz"),
                       world_dir=world_dir, **kwargs)


# ---------------------------------------------------------------------------
# Scratch
# ---------------------------------------------------------------------------

@dataclass
class Scratch:
    """A private folder of spooled tiles, at most ``quota_bytes`` on disk.

    ``root`` is the job's own folder (the system's temporary folder when
    None). The folder is made 0700 and removed by :meth:`close`.
    """

    root: Optional[str] = None
    quota_bytes: int = 256 * MiB
    path: str = field(init=False)
    used: int = field(init=False, default=0)
    tiles: Dict[Tuple[int, int, int, int], int] = field(init=False, default_factory=dict)

    def __post_init__(self):
        if self.root:
            os.makedirs(self.root, mode=0o700, exist_ok=True)
        self.path = tempfile.mkdtemp(prefix="cvx-es1-", dir=self.root)
        os.chmod(self.path, 0o700)

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        self.close()

    def close(self) -> None:
        shutil.rmtree(self.path, ignore_errors=True)
        self.used = 0
        self.tiles.clear()

    def _file(self, tile, name) -> str:
        r0, r1, c0, c1 = tile
        return os.path.join(self.path, f"{r0}-{r1}-{c0}-{c1}.{name}.npy")

    def spool(self, reader: BlockReader, names: Iterable[str],
              tiles: Iterable[Sequence[int]], *, block_rows: int = 256) -> Dict[tuple, Dict[str, str]]:
        """Write each tile ``(r0, r1, c0, c1)`` of ``names`` (one frame) to
        its own file in one pass. Refuses before writing past the quota."""
        names = list(dict.fromkeys(names))
        tiles = [tuple(int(v) for v in t) for t in tiles]
        tiles = [t for t in dict.fromkeys(tiles) if t not in self.tiles]
        if not names or not tiles:
            return {}
        shape = reader._member(names[0]).shape
        w = shape[1]
        need = 0
        for tile in tiles:
            reader._window(shape, tile[:2], tile[2:])
            cells = (tile[1] - tile[0]) * (tile[3] - tile[2])
            need += sum(cells * reader.members[n].row_bytes // max(w, 1) + 128 for n in names)
        if self.used + need > self.quota_bytes:
            raise ScratchFull(f"spooling {need} bytes would pass the {self.quota_bytes}-byte quota")
        top = min(t[0] for t in tiles)
        bottom = max(t[1] for t in tiles)
        maps = {}
        for tile in tiles:
            for name in names:
                member = reader.members[name]
                maps[tile, name] = np.lib.format.open_memmap(
                    self._file(tile, name), mode="w+", dtype=member.dtype,
                    shape=(tile[1] - tile[0], tile[3] - tile[2]) + member.shape[2:])
        for block in reader.blocks(names, (top, bottom), None, block_rows):
            for tile in tiles:
                lo, hi = max(tile[0], block.r0), min(tile[1], block.r1)
                if lo >= hi:
                    continue
                for name in names:
                    rows = block.arrays[name][lo - block.r0:hi - block.r0]
                    maps[tile, name][lo - tile[0]:hi - tile[0]] = _cut_cols(rows, tile[2], tile[3], w)
        out: Dict[tuple, Dict[str, str]] = {}
        for (tile, name), mm in maps.items():
            mm.flush()
            del mm
            out.setdefault(tile, {})[name] = self._file(tile, name)
        for tile in tiles:
            self.tiles[tile] = 1
        self.used += need
        return out

    def load(self, tile: Sequence[int], name: str) -> np.ndarray:
        """A spooled tile, memory-mapped read-only."""
        tile = tuple(int(v) for v in tile)
        if tile not in self.tiles:
            raise KeyError(tile)
        return np.load(self._file(tile, name), mmap_mode="r", allow_pickle=False)
