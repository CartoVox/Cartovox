"""Tracing a big picture: a working image plus full-resolution tiles.

IM-1 part B. The tracing view used to load the whole upload into an
``<img>``; a 16384x8192 map then costs the browser 512 MB decoded, and a
32768-pixel one fails outright. Here the server reads the upload once, in
bands (world/import_picture.py), and writes:

* a working image no longer than ``WORKING_EDGE`` on its long side, which
  the view draws at every zoom and the magnetic lasso reads its edges from;
* a pyramid of ``TILE``-pixel tiles: level 0 is the picture's own pixels,
  each level above halves it (Pillow's 2x2 ``reduce``). The view fetches only
  the tiles on screen, at the level that matches the zoom.

Everything is built in one pass and kept in a cache folder keyed by the
upload's SHA-256, so reopening a trace reuses it. Pictures of up to
``TILED_ABOVE_PIXELS`` load whole, exactly as before.
"""

from __future__ import annotations

import json
import math
import os
import shutil
import tempfile
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
from PIL import Image

from .import_picture import Picture, open_picture
from .windows_safe import replace_file

TILE = 512
WORKING_EDGE = 4096
TILED_ABOVE_PIXELS = 4096 * 4096
CACHE_LIMIT_BYTES = 4 * 1024 ** 3
PYRAMID_VERSION = 1
JPEG_QUALITY = 88

_LOCKS: Dict[str, threading.Lock] = {}
_LOCKS_GUARD = threading.Lock()


def _lock(key: str) -> threading.Lock:
    with _LOCKS_GUARD:
        return _LOCKS.setdefault(key, threading.Lock())


def tiled(picture: Picture) -> bool:
    """Whether the view should read this picture as tiles.

    An Exif-turned picture keeps loading whole: the browser turns it, and a
    turned pyramid would need every band at once."""
    return (picture.width * picture.height > TILED_ABOVE_PIXELS
            and picture.orientation == 1)


def _has_alpha(picture: Picture) -> bool:
    return picture.mode in ("RGBA", "LA", "PA", "RGBa", "La") or "transparency" in picture.info


def _display(band: Image.Image, alpha: bool) -> Image.Image:
    """A band as the browser shows it: 8-bit RGB, or RGBA with alpha."""
    if band.mode.startswith("I;16"):
        band = Image.fromarray((np.asarray(band, dtype=np.uint16) >> 8).astype(np.uint8), "L")
    elif band.mode in ("I", "F"):
        values = np.asarray(band, dtype=np.float64)
        band = Image.fromarray(np.clip(values / 256.0, 0, 255).astype(np.uint8), "L")
    return band.convert("RGBA" if alpha else "RGB")


class _Pyramid:
    """Receives rows of one level, top to bottom; writes its tiles and hands
    the halved rows on to the level above."""

    def __init__(self, folder: Path, level: int, width: int, height: int,
                 alpha: bool, top_level: int, working_level: int):
        self.folder, self.level = folder, level
        self.width, self.height = width, height
        self.alpha = alpha
        self.top_level = top_level
        self.working_level = working_level
        self.pending: Optional[Image.Image] = None
        self.row = 0
        self.above: Optional[_Pyramid] = None
        if level < top_level:
            self.above = _Pyramid(folder, level + 1, math.ceil(width / 2),
                                  math.ceil(height / 2), alpha, top_level, working_level)
        self.working: Optional[Image.Image] = (
            Image.new("RGBA" if alpha else "RGB", (width, height))
            if level == working_level else None)
        self.received = 0
        (folder / str(level)).mkdir(parents=True, exist_ok=True)

    def levels(self) -> List[Dict[str, int]]:
        own = {"level": self.level, "width": self.width, "height": self.height,
               "columns": math.ceil(self.width / TILE), "rows": math.ceil(self.height / TILE)}
        return [own] + (self.above.levels() if self.above else [])

    def feed(self, rows: Image.Image) -> None:
        if self.working is not None:
            self.working.paste(rows, (0, self.received))
        self.received += rows.height
        if self.pending is None:
            self.pending = rows
        else:
            joined = Image.new(rows.mode, (self.width, self.pending.height + rows.height))
            joined.paste(self.pending, (0, 0))
            joined.paste(rows, (0, self.pending.height))
            self.pending = joined
        while self.pending is not None and self.pending.height >= TILE:
            strip = self.pending.crop((0, 0, self.width, TILE))
            rest = self.pending.height - TILE
            self.pending = (self.pending.crop((0, TILE, self.width, TILE + rest))
                            if rest else None)
            self._emit(strip)

    def finish(self) -> None:
        if self.pending is not None and self.pending.height:
            strip, self.pending = self.pending, None
            self._emit(strip)
        if self.above is not None:
            self.above.finish()

    def _emit(self, strip: Image.Image) -> None:
        suffix = "png" if self.alpha else "jpg"
        for column in range(math.ceil(self.width / TILE)):
            box = (column * TILE, 0, min(self.width, (column + 1) * TILE), strip.height)
            tile = strip.crop(box)
            path = self.folder / str(self.level) / f"{column}_{self.row}.{suffix}"
            if self.alpha:
                tile.save(path, "PNG", compress_level=1)
            else:
                tile.save(path, "JPEG", quality=JPEG_QUALITY)
        self.row += 1
        if self.above is not None:
            self.above.feed(strip.reduce(2))


def _levels_for(width: int, height: int) -> Tuple[int, int]:
    """(top level, working level): the top fits in one tile; the working
    level is the first no longer than WORKING_EDGE."""
    level, w, h = 0, width, height
    working = None
    while True:
        if working is None and max(w, h) <= WORKING_EDGE:
            working = level
        if max(w, h) <= TILE and working is not None:
            return level, working
        w, h = math.ceil(w / 2), math.ceil(h / 2)
        level += 1


def build(picture: Picture, folder: Path) -> Dict[str, Any]:
    """Read the picture once and write its pyramid and working image."""
    alpha = _has_alpha(picture)
    started = time.perf_counter()
    bands = picture.bands()
    first_top, first = next(bands)
    # A JPEG over the whole-decode cap arrives already DCT-scaled: its
    # pyramid starts at the level that scale reaches.
    scale = picture.width / first.width
    base = max(0, int(round(math.log2(scale)))) if scale > 1 else 0
    width = math.ceil(picture.width / 2 ** base)
    height = math.ceil(picture.height / 2 ** base)
    top, working_level = _levels_for(width, height)
    root = _Pyramid(folder, base, width, height, alpha, base + top, base + working_level)
    root.feed(_display(first, alpha))
    for _, band in bands:
        root.feed(_display(band, alpha))
    root.finish()
    pyramid = root
    while pyramid.working is None:
        assert pyramid.above is not None
        pyramid = pyramid.above
    working = pyramid.working
    working_name = "working.png" if alpha else "working.jpg"
    if alpha:
        working.save(folder / working_name, "PNG", compress_level=1)
    else:
        working.save(folder / working_name, "JPEG", quality=92)
    record = {
        "version": PYRAMID_VERSION, "tiled": True,
        "width": picture.width, "height": picture.height,
        "tile": TILE, "base_level": base, "levels": root.levels(),
        "format": "png" if alpha else "jpg",
        "working": {"width": working.width, "height": working.height,
                    "level": pyramid.level, "file": working_name},
        "seconds": round(time.perf_counter() - started, 2),
    }
    (folder / "pyramid.json").write_text(json.dumps(record), encoding="utf-8")
    return record


def cache_root() -> Path:
    """Where pyramids are kept: beside the upload store when there is one."""
    try:
        from .upload_stream import uploads_root  # IM-1 part A
        return Path(uploads_root()).parent / "picture-tiles"
    except ImportError:  # pragma: no cover - before part A lands
        return Path(tempfile.gettempdir()) / "cartovox-picture-tiles"


def _evict(root: Path, keep: str) -> None:
    """Drop the least recently used pyramids past ``CACHE_LIMIT_BYTES``."""
    entries = []
    for folder in root.iterdir() if root.is_dir() else ():
        record = folder / "pyramid.json"
        if not folder.is_dir() or folder.name == keep or not record.is_file():
            continue
        size = sum(p.stat().st_size for p in folder.rglob("*") if p.is_file())
        entries.append((record.stat().st_mtime, size, folder))
    total = sum(size for _, size, _ in entries)
    for _, size, folder in sorted(entries):
        if total <= CACHE_LIMIT_BYTES:
            break
        shutil.rmtree(folder, ignore_errors=True)
        total -= size


def _valid_key(key: str) -> bool:
    return 16 <= len(key) <= 64 and all(c in "0123456789abcdef" for c in key)


def describe(source: os.PathLike, key: str, *, root: Optional[Path] = None) -> Dict[str, Any]:
    """The picture's pyramid record, building it on first use.

    ``key`` is the upload's SHA-256 (hex). A picture too small to need
    tiles answers ``{"tiled": False, ...}`` and builds nothing."""
    if not _valid_key(key):
        raise ValueError("Invalid picture key")
    picture = open_picture(source)
    if not tiled(picture):
        return {"tiled": False, "width": picture.width, "height": picture.height}
    root = Path(root or cache_root())
    folder = root / key
    record_path = folder / "pyramid.json"
    with _lock(key):
        if record_path.is_file():
            record = json.loads(record_path.read_text(encoding="utf-8"))
            if record.get("version") == PYRAMID_VERSION:
                os.utime(record_path)
                return record
        root.mkdir(parents=True, exist_ok=True)
        staging = Path(tempfile.mkdtemp(prefix=f".{key[:12]}-", dir=root))
        try:
            record = build(picture, staging)
            if folder.exists():
                shutil.rmtree(folder, ignore_errors=True)
            replace_file(staging, folder)
        except BaseException:
            shutil.rmtree(staging, ignore_errors=True)
            raise
        _evict(root, key)
        return record


def tile_file(key: str, level: int, column: int, row: int, *,
              root: Optional[Path] = None) -> Optional[Path]:
    """The file of one tile of a built pyramid, or None."""
    if not _valid_key(key):
        return None
    folder = Path(root or cache_root()) / key
    record_path = folder / "pyramid.json"
    if not record_path.is_file():
        return None
    record = json.loads(record_path.read_text(encoding="utf-8"))
    for entry in record.get("levels", ()):
        if entry["level"] == level:
            if not (0 <= column < entry["columns"] and 0 <= row < entry["rows"]):
                return None
            path = folder / str(level) / f"{column}_{row}.{record['format']}"
            return path if path.is_file() else None
    return None


def working_file(key: str, *, root: Optional[Path] = None) -> Optional[Path]:
    if not _valid_key(key):
        return None
    folder = Path(root or cache_root()) / key
    record_path = folder / "pyramid.json"
    if not record_path.is_file():
        return None
    record = json.loads(record_path.read_text(encoding="utf-8"))
    path = folder / record["working"]["file"]
    return path if path.is_file() else None
