"""Where the simulated world sits inside a rendered map raster.

Most rendered sheets are bare equirectangular plates: the whole PNG *is* the
world, ``-180..180`` by ``90..-90``, edge to edge.  The analytical sheets are
not.  They are matplotlib figures, and the plate is an axes box inset in a
white page that also carries a title, tick labels and a colour bar --
``04_tectonics.png`` is 1760x946 with the world occupying roughly x 53..1732
and y 47..906 of it.

The dashboard has to know the difference.  It draws lore markers and reads
cell coordinates by mapping longitude and latitude across the image it is
showing, and doing that across the whole raster of a framed sheet puts markers
on the title band and reports a longitude tens of degrees away from the one
under the cursor.

This module reports one *geographic frame* per rendered file: the fractions of
the raster that the plate occupies.  A bare plate has no frame at all, which
the dashboard reads as "the whole image".  The frame is measured from the
saved PNG rather than recorded at render time, so worlds already on disk are
described correctly without being re-rendered.
"""

from __future__ import annotations

import os
from typing import Optional

from .manifest import atomic_write_json, read_json


CACHE_FILE = "map_frames.json"
# 2: spines may be interrupted by a haloed label, and the bottom spine is the
# lowest row that agrees with the top one, so sheets measured as "no frame"
# under 1 are measured again.
# 3: a bottom spine with one end exact and the other within one gap is the
# same box (matplotlib 3.11 joins a corner mark to it). Every world built by
# a Delta V1 or V2 installer cached "no frame" for its charts, so they are
# all measured again.
CACHE_SCHEMA_VERSION = 3

# The plate has to be the dominant feature of the page and it has to be inset
# from every edge. Anything else is not the axes box of one of our figures,
# and reporting a guess would be worse than reporting nothing.
_MIN_COVERAGE = 0.50
_MAX_COVERAGE = 0.99
_MIN_INSET_PX = 2

# Spines are drawn in near-black on a white page.
_DARK = 128

# A marker or label drawn at the plate's edge -- a landmark at the pole, with
# the white halo every label wears -- interrupts a spine for a few pixels.
# Dark runs separated by no more than this are one spine, provided the
# bridged span is still nearly solid; a row of scattered dark data is not.
_MAX_SPINE_GAP_PX = 32
_MIN_SPINE_SOLIDITY = 0.85

_memory_cache: dict[tuple, Optional[dict]] = {}


def _longest_run(flags) -> tuple[int, int]:
    """Return ``(start, end_exclusive)`` of the longest True run, or (0, 0)."""
    import numpy as np

    padded = np.concatenate(([False], np.asarray(flags, dtype=bool), [False]))
    edges = np.flatnonzero(padded[1:] != padded[:-1])
    if edges.size < 2:
        return 0, 0
    starts, ends = edges[0::2], edges[1::2]
    widest = int(np.argmax(ends - starts))
    return int(starts[widest]), int(ends[widest])


def _spine_span(flags) -> tuple[int, int]:
    """Return ``(start, end_exclusive)`` of the widest dark span in a row.

    Gaps of up to ``_MAX_SPINE_GAP_PX`` are bridged. When the bridged span is
    not solid enough to be a drawn line, the plain longest run answers.
    """
    import numpy as np

    flags = np.asarray(flags, dtype=bool)
    dark = np.flatnonzero(flags)
    if dark.size == 0:
        return 0, 0
    breaks = np.flatnonzero(np.diff(dark) > _MAX_SPINE_GAP_PX)
    starts = np.concatenate(([dark[0]], dark[breaks + 1]))
    ends = np.concatenate((dark[breaks], [dark[-1]])) + 1
    widest = int(np.argmax(ends - starts))
    start, end = int(starts[widest]), int(ends[widest])
    if np.count_nonzero(flags[start:end]) < _MIN_SPINE_SOLIDITY * (end - start):
        return _longest_run(flags)
    return start, end


def measure_plate_frame(path: str) -> Optional[dict]:
    """Measure the axes box of one matplotlib sheet, or ``None`` if unclear.

    ``None`` means "treat the whole raster as the plate" -- the behaviour a
    bare plate wants anyway, and the safe answer for a sheet whose layout this
    does not recognise.
    """
    try:
        import numpy as np
        from PIL import Image

        with Image.open(path) as handle:
            grey = np.asarray(handle.convert("L"), dtype=np.uint8)
    except Exception:
        return None

    if grey.ndim != 2 or grey.shape[0] < 32 or grey.shape[1] < 32:
        return None
    height, width = grey.shape
    dark = grey < _DARK

    # A spine row spans the plate. Filtering on the cheap total first keeps the
    # span scan to the handful of rows that could possibly qualify -- on a data
    # fill that is itself dark, that is still only the rows inside the axes.
    minimum = _MIN_SPINE_SOLIDITY * _MIN_COVERAGE * width
    spans = {}
    for row in np.flatnonzero(dark.sum(axis=1) >= minimum):
        span = _spine_span(dark[row])
        if span[1] - span[0] >= _MIN_COVERAGE * width:
            spans[int(row)] = span
    spine_rows = sorted(spans)
    if len(spine_rows) < 2:
        return None

    top = spine_rows[0]
    left, right = spans[top]
    # The two spines have to describe the same box. A colour bar sharing the
    # axes' vertical extent adds its own runs; the widest span on each row is
    # the plate, and the two must agree. The bottom spine is the lowest row
    # that agrees: a dark ocean band lying against the top spine qualifies as
    # a row of its own and must not be mistaken for the bottom of the box.
    bottom = None
    for row in reversed(spine_rows):
        far_left, far_right = spans[row]
        if row > top and abs(left - far_left) <= 4 and abs(right - far_right) <= 4:
            bottom = row
            break
    if bottom is None:
        # Matplotlib 3.11 (the release pin) draws a corner mark close enough
        # to one end of a spine that its run joins it, ten pixels out on a
        # 1x sheet. One end agreeing exactly and the other within one gap is
        # the same box; the vertical spines below settle the sides.
        for row in reversed(spine_rows):
            far_left, far_right = spans[row]
            ends = sorted((abs(left - far_left), abs(right - far_right)))
            if row > top and ends[0] <= 4 and ends[1] <= _MAX_SPINE_GAP_PX:
                bottom = row
                break
    if bottom is None:
        return None

    # Refine the sides against the vertical spines. The horizontal run picked
    # up the outward tick mark at the top corner as well as the spine itself,
    # which put the left edge about four pixels -- nearly a degree of
    # longitude -- outside the plate.
    column_dark = dark[top:bottom + 1].sum(axis=0)
    spine_columns = np.flatnonzero(column_dark >= 0.9 * (bottom - top + 1))
    spine_columns = spine_columns[(spine_columns >= left) & (spine_columns < right)]
    if spine_columns.size >= 2:
        left, right = int(spine_columns[0]), int(spine_columns[-1])

    if not (_MIN_INSET_PX <= top and bottom <= height - 1 - _MIN_INSET_PX):
        return None
    if not (_MIN_INSET_PX <= left and right <= width - 1 - _MIN_INSET_PX):
        return None

    # The four spines *are* the data boundary: matplotlib draws the -180 tick
    # on the left spine and the +180 tick on the right one. So the frame runs
    # from spine centre to spine centre, not around the outside of them.
    # Plain floats, not numpy scalars: this ends up in a JSON response.
    frame = {
        "x0": float(left) / width,
        "y0": float(top) / height,
        "x1": float(right) / width,
        "y1": float(bottom) / height,
    }
    covered_x = frame["x1"] - frame["x0"]
    covered_y = frame["y1"] - frame["y0"]
    if not (_MIN_COVERAGE <= covered_x <= _MAX_COVERAGE):
        return None
    if not (_MIN_COVERAGE <= covered_y <= _MAX_COVERAGE):
        return None
    return {key: round(value, 6) for key, value in frame.items()}


def _stamp(path: str) -> Optional[tuple]:
    try:
        info = os.stat(path)
    except OSError:
        return None
    return (int(info.st_mtime_ns), int(info.st_size))


def plate_frame(world_dir: str, relative_path: str) -> Optional[dict]:
    """The geographic frame of one rendered file, measured once and cached.

    Cached twice on purpose: in memory so a dashboard refresh costs nothing,
    and in ``map_frames.json`` beside the maps so a restarted desktop shell
    does not decode every analytical sheet again.  Both caches are keyed by
    size and modification time, so a re-rendered map is re-measured.
    """
    path = os.path.join(world_dir, relative_path)
    stamp = _stamp(path)
    if stamp is None:
        return None

    key = (os.path.abspath(path), stamp)
    if key in _memory_cache:
        return _memory_cache[key]

    cache_path = os.path.join(world_dir, CACHE_FILE)
    stored = read_json(cache_path, {}) or {}
    if not isinstance(stored, dict) or stored.get("schema_version") != CACHE_SCHEMA_VERSION:
        stored = {"schema_version": CACHE_SCHEMA_VERSION, "frames": {}}
    frames = stored.get("frames")
    if not isinstance(frames, dict):
        frames = {}
        stored["frames"] = frames

    cache_key = relative_path.replace(os.sep, "/")
    entry = frames.get(cache_key)
    if (isinstance(entry, dict) and entry.get("mtime_ns") == stamp[0]
            and entry.get("size") == stamp[1]):
        frame = entry.get("frame")
        frame = frame if isinstance(frame, dict) else None
        _memory_cache[key] = frame
        return frame

    frame = measure_plate_frame(path)
    _memory_cache[key] = frame
    frames[cache_key] = {"mtime_ns": stamp[0], "size": stamp[1], "frame": frame}
    try:
        atomic_write_json(cache_path, stored)
    except OSError:
        # A read-only or shared library still gets the right answer; it just
        # pays for the measurement once per process instead of once ever.
        pass
    return frame
