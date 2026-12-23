"""The coastline of an imported picture, read again at the picture's own detail.

The import's review works on a small copy of a map (world/import_workshop.py
``MAX_WORKING_WIDTH``), and what the author confirms there decides what is
land. A region at its true size can hold far more than that copy, so its
coast is traced again on the picture itself (:func:`trace`):

* the confirmed map says *what* is land; the picture only says *where*
  the shore runs, and only within :data:`REACH_PX` of the confirmed one,
  so painted corrections, swapped land and sea and cleared islands stay;
* each side of the shore is known by its own colours nearby. Where the two
  look alike (a correction painted over open sea, an uncoloured outline)
  the confirmed shore is kept, smoothed;
* a speck the confirmed map does not hold is ink or lettering, and is left
  out; a picture that disagrees with the confirmed map is not used at all.

The result is kept packed, eight pixels to the byte, and read a window at a
time (:func:`window`).
"""

from __future__ import annotations

import math
from typing import Any, Mapping, Optional, Sequence, Tuple

import numpy as np

#: The traced coast is at most this many pixels, and this many on a side:
#: a 19,200 x 14,400 picture is read at 9,237 x 6,928.
MAX_PIXELS = 64_000_000
MAX_SIDE = 16_384
#: It is worth keeping only this many times finer than the confirmed map.
WORTH = 1.25
#: How far the shore may move from the confirmed one, in its pixels.
REACH_PX = 1.5
#: How far round a shore its two sides' colours are read, in its pixels.
AROUND_PX = 12
#: Two sides closer than this in colour (0..255, all channels) look alike.
ALIKE = 18.0
#: The share of the shore's confirmed pixels a tracing must agree with.
AGREES = 0.8
#: Changes to the picture that a tracing can follow, and those it need not.
FOLLOWED = {"rotate", "flip", "roll", "despeckle", "invert", "remove_ink", "threshold"}


def fine_shape(source: Sequence[int], base: Sequence[int]) -> Optional[Tuple[int, int]]:
    """The rows and columns to trace at, or ``None`` when the picture holds
    little more than the confirmed map does."""
    rows, cols = float(source[0]), float(source[1])
    scale = min(1.0, MAX_SIDE / max(rows, cols), math.sqrt(MAX_PIXELS / (rows * cols)))
    rows, cols = int(rows * scale), int(cols * scale)
    if min(rows / base[0], cols / base[1]) < WORTH:
        return None
    return rows, cols


def _picture(source: Any, report: Mapping[str, Any], base: Sequence[int]) -> Optional[np.ndarray]:
    """The upload as the review framed and turned it, in RGBA, at the size
    the coast is traced at (a 16-bit grey stays one)."""
    from PIL import Image
    from .import_picture import PictureTooLarge, open_picture
    frame = report.get("source_frame") or {}
    steps = [dict(step) for step in report.get("operations") or []]
    if (frame.get("applied") and frame.get("kind") == "sheet") \
            or any(str(step.get("op")) not in FOLLOWED for step in steps):
        return None
    picture = open_picture(source)
    deep = picture.mode.startswith("I;16")
    if picture.mode.startswith(("I", "F")) and not deep:
        return None
    sideways = picture.orientation in (5, 6, 7, 8)
    width, height = (picture.height, picture.width) if sideways else (picture.width, picture.height)
    left, top, right, bottom = 0, 0, width, height
    if frame.get("applied") and len(frame.get("bounds") or ()) == 4:
        left, top, right, bottom = (int(value) for value in frame["bounds"])
    turned = sum(int(step.get("quarter_turns") or 0) for step in steps if step["op"] == "rotate") % 2
    cut = (bottom - top, right - left)
    shape = fine_shape(cut[::-1] if turned else cut, base)
    if shape is None:
        return None
    scale = shape[1] / (cut[0] if turned else cut[1])
    side = max(1, round(picture.width * scale)), max(1, round(picture.height * scale))
    try:
        # Pillow cannot halve a 16-bit grey first, only resize it outright.
        image = picture.thumbnail(side, Image.Resampling.BOX, reducing_gap=None if deep else 2.0)
    except PictureTooLarge:
        # A JPEG decodes at a half, a quarter or an eighth of its size.
        image = picture.thumbnail((side[0] // 2, side[1] // 2), Image.Resampling.BOX)
    image = picture.upright(image)
    if not deep:
        image = image.convert("RGBA")
    x, y = image.width / width, image.height / height
    if (left, top, right, bottom) != (0, 0, width, height):
        image = image.crop((round(left * x), round(top * y), round(right * x), round(bottom * y)))
    pixels = np.asarray(image)
    for step in steps:
        if step["op"] == "rotate":
            pixels = np.rot90(pixels, int(step.get("quarter_turns") or 0))
        elif step["op"] == "flip":
            pixels = np.flip(pixels, axis=int(step.get("axis") or 0))
        elif step["op"] == "roll":
            pixels = np.roll(pixels, round(int(step.get("columns") or 0) * pixels.shape[1] / base[1]), axis=1)
    if min(pixels.shape[0] / base[0], pixels.shape[1] / base[1]) < WORTH:
        return None
    return np.ascontiguousarray(pixels)


def _grey(pixels: np.ndarray) -> np.ndarray:
    return pixels if pixels.ndim == 2 else pixels[..., :3] @ np.float32([0.299, 0.587, 0.114])


def _beside(colours: np.ndarray, side: np.ndarray, near: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
    """The colours of one side of the shore round every pixel, and whether
    any of that side is near. Pixels away from the shore are read first:
    those on it are mixed with the other side, or are its drawn line."""
    import cv2
    size = (2 * AROUND_PX + 1,) * 2
    total = np.zeros(colours.shape, np.float32)
    count = np.zeros(side.shape, np.float32)
    for chosen in (side & ~near, side):
        weight = cv2.blur(chosen.astype(np.float32), size)
        summed = cv2.blur(colours * chosen[..., None], size)
        first = count <= 0
        total[first], count[first] = summed[first], weight[first]
    return total / np.maximum(count, 1e-6)[..., None], count > 0


def _water_line(tones: np.ndarray, land: np.ndarray) -> float:
    """The grey that best parts the confirmed land from the sea."""
    order = np.argsort(tones, kind="stable")
    tones, land = tones[order], land[order]
    wrong = np.cumsum(land) + (~land).sum() - np.cumsum(~land)
    wrong = np.where(np.append(tones[1:] > tones[:-1], True), wrong, wrong.max() + 1)
    at = int(np.argmin(wrong))
    return float((tones[at] + tones[min(at + 1, len(tones) - 1)]) / 2.0)


def trace(source: Any, report: Mapping[str, Any], land: np.ndarray,
          heights: bool = False) -> Optional[np.ndarray]:
    """The confirmed ``land`` with its shore traced on the ``source`` picture
    (a path or its bytes), or ``None`` when the picture has nothing to add or
    cannot be followed. On a picture of ``heights`` the shore is the contour
    of its water line, not a change of colour."""
    import cv2
    land = np.asarray(land, dtype=bool)
    if land.all() or not land.any() or report.get("mosaic"):
        return None
    try:
        pixels = _picture(source, report, land.shape)
    except (OSError, ValueError, SyntaxError):
        return None  # Not a picture, or one only the importer's own readers open.
    if pixels is None or (pixels.ndim == 2 and not heights):
        return None
    if heights:
        # Averages of greys fall between the picture's own steps.
        pixels = _grey(pixels).astype(np.float32)
    base_rows, base_cols = land.shape
    rows, cols = pixels.shape[:2]
    grown = max(1, int(math.ceil(REACH_PX)))
    ring = np.ones((2 * grown + 1,) * 2, np.uint8)
    near = (cv2.dilate(land.astype(np.uint8), ring) > 0) & (cv2.erode(land.astype(np.uint8), ring) == 0)
    small = cv2.resize(pixels, (base_cols, base_rows), interpolation=cv2.INTER_AREA).astype(np.float32)
    if heights:
        line = _water_line(small[near], land[near])
        told = np.ones(land.shape, np.float32)
    else:
        # Clear pixels hold any colour at all, so colours count as far as they show.
        small[..., :3] *= small[..., 3:] / 255.0
        ours, has_land = _beside(small, land, near)
        theirs, has_sea = _beside(small, ~land, near)
        axis = ours - theirs
        apart = (axis * axis).sum(axis=2)
        told = (has_land & has_sea & (apart > ALIKE * ALIKE)).astype(np.float32)
        # A pixel is land when it lies nearer the land's colour: along * colour > middle.
        along = axis / np.maximum(apart, 1e-6)[..., None]
        middle = (along * (ours + theirs)).sum(axis=2) * 0.5
    fine = np.zeros((rows, cols), np.uint8)
    base = land.astype(np.float32)
    band = near.astype(np.float32)
    step = max(1, 4_000_000 // cols)
    across = np.float32((np.arange(cols) + 0.5) * base_cols / cols - 0.5)
    for first in range(0, rows, step):
        last = min(rows, first + step)
        down = np.float32((np.arange(first, last) + 0.5) * base_rows / rows - 0.5)
        at = np.meshgrid(across, down)
        read = lambda field: cv2.remap(field, *at, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
        kept = read(base) > 0.5
        part = pixels[first:last].astype(np.float32)
        if heights:
            is_land = part > line
        else:
            part[..., :3] *= part[..., 3:] / 255.0
            is_land = (part * read(along)).sum(axis=2) > read(middle)
        use = (read(band) > 0.25) & (read(told) > 0.5)
        fine[first:last] = np.where(use, is_land, kept)
    del pixels
    fine = _without_specks(fine, land)
    # The traced coast seen at the confirmed size has to be the confirmed one.
    seen = cv2.resize(fine * np.uint8(255), (base_cols, base_rows), interpolation=cv2.INTER_AREA) > 127
    if near.any() and (seen == land)[near].mean() < AGREES:
        return None
    return fine.astype(bool)


def _without_specks(fine: np.ndarray, land: np.ndarray) -> np.ndarray:
    """``fine`` without islands or pools that hold none of the confirmed
    map's own land or water."""
    import cv2
    rows, cols = fine.shape
    centre_r = np.minimum(((np.arange(land.shape[0]) + 0.5) * rows / land.shape[0]).astype(int), rows - 1)
    centre_c = np.minimum(((np.arange(land.shape[1]) + 0.5) * cols / land.shape[1]).astype(int), cols - 1)
    for value in (1, 0):
        count, label = cv2.connectedComponents((fine == value).astype(np.uint8), connectivity=8 if value else 4)
        held = np.zeros(count, bool)
        middles = label[np.ix_(centre_r, centre_c)]
        held[middles[(land == bool(value)) & (middles > 0)]] = True
        held[0] = True
        fine[~held[label]] = 1 - value
    return fine


def pack(fine: np.ndarray) -> np.ndarray:
    return np.packbits(np.asarray(fine, dtype=bool), axis=1)


def window(packed: np.ndarray, cols: int, r0: int, r1: int, c0: int, c1: int) -> np.ndarray:
    """Rows ``r0:r1`` and columns ``c0:c1`` of a packed coast."""
    first = c0 // 8
    bits = np.unpackbits(packed[r0:r1, first:(min(c1, cols) + 7) // 8], axis=1)
    return bits[:, c0 - first * 8:c1 - first * 8].astype(bool)
