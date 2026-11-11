"""The pen work on an imported map: inked rivers and drawn symbols.

A parchment or ink map says most of what it means with a pen rather than a
fill. Its land is one paper tone; its rivers are thin dark lines across that
tone; its mountains are rows of little carets and its forests a scatter of
small rings or dots. The colour reader (`map_reading`) is right to ignore
all of that -- it votes over a window wider than any symbol so that a field
of tree stamps reads as one forest -- but that same vote erases a pen line
three pixels across and a caret ten pixels wide.

This module reads the pen work on the picture itself, at working size:

* `ink_mask` -- every pixel distinctly darker than the paper around it and
  narrower than a river may be wide (a morphological black-hat on lightness).
* `inked_river_cells` -- the ink inside the land and away from open water,
  which `map_rivers` adds to the water it measures, so a river inked in the
  paper's own land is measured as a river like a blue one.

Only a sheet whose land is mostly one tone (`plain_land`) is read this way.
On a finished colour map the dark lines inside the land are borders, roads
and coloured shading, and the colours already say where the mountains and
forests are.
"""

from __future__ import annotations

from typing import Optional, Tuple

import numpy as np

#: A sheet's land is "plain" when this share of its pixels sits within
#: PLAIN_TONE_DISTANCE (summed over the three channels) of the land's
#: median colour: a paper tone with pen work on it, not a painted cover.
#: Measured on synthetic parchment (ink, carets and filled tree dots on tan,
#: 0.92), a tester's grey sheet with inked rivers (0.94), an Azgaar-style
#: biome map (0.71) and a satellite-style render (0.66).
PLAIN_LAND_SHARE = 0.82
PLAIN_TONE_DISTANCE = 45.0

#: Ink is at least this much darker than the closed (pen-free) paper around
#: it, as a share of the paper's own lightness, and never less than
#: INK_MIN_CONTRAST on the 0-255 scale; paper grain sits well under both.
INK_CONTRAST_SHARE = 0.22
INK_MIN_CONTRAST = 24.0


def _rgb255(rgb: np.ndarray) -> np.ndarray:
    pixels = np.asarray(rgb, dtype=np.float32)[..., :3]
    return pixels * 255.0 if pixels.size and float(pixels.max()) <= 1.0 else pixels


def plain_land(rgb: Optional[np.ndarray], land: np.ndarray) -> Tuple[bool, float]:
    """Whether the land is one paper tone with pen work on it, and the share
    of land pixels near that tone."""
    if rgb is None:
        return False, 0.0
    land = np.asarray(land, dtype=bool)
    pixels = _rgb255(rgb)
    if pixels.shape[:2] != land.shape or land.sum() < 64:
        return False, 0.0
    sample = pixels[land]
    if len(sample) > 200_000:
        sample = sample[:: len(sample) // 200_000 + 1]
    median = np.median(sample, axis=0)
    near = float((np.abs(sample - median).sum(axis=1) <= PLAIN_TONE_DISTANCE).mean())
    return near >= PLAIN_LAND_SHARE, round(near, 4)


def ink_mask(rgb: np.ndarray, land: np.ndarray, max_width_cells: int) -> np.ndarray:
    """Pixels distinctly darker than the paper around them, in marks no
    wider than ``max_width_cells``: pen lines, carets, dots and lettering."""
    import cv2
    pixels = _rgb255(rgb)
    lightness = pixels.mean(axis=2).astype(np.float32)
    size = 2 * max(1, int(max_width_cells)) + 1
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (size, size))
    paper = cv2.morphologyEx(lightness, cv2.MORPH_CLOSE, kernel)
    darker = paper - lightness
    land = np.asarray(land, dtype=bool)
    tone = float(np.median(lightness[land])) if land.any() else float(np.median(lightness))
    return darker >= max(INK_MIN_CONTRAST, INK_CONTRAST_SHARE * tone)


def shore_band(land: np.ndarray, max_width_cells: int) -> np.ndarray:
    """The ring of cells just outside open water and drawn lakes (anything
    wider than a river may be), half a river's width and a margin deep."""
    import cv2
    rounds = max(1, int(max_width_cells) // 2)
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * rounds + 1, 2 * rounds + 1))
    water = (~np.asarray(land, dtype=bool)).astype(np.uint8)
    wide = cv2.morphologyEx(water, cv2.MORPH_OPEN, kernel)
    reach = rounds + 2
    grown = cv2.dilate(wide, cv2.getStructuringElement(
        cv2.MORPH_ELLIPSE, (2 * reach + 1, 2 * reach + 1)))
    return (grown > 0) & (wide == 0)


def inked_river_cells(land: np.ndarray, rgb: Optional[np.ndarray],
                      max_width_cells: int
                      ) -> Optional[Tuple[np.ndarray, np.ndarray]]:
    """Ink inside the land that a river may be drawn with, and the shore band
    a river is measured clear of; None when the sheet is not a plain-land
    ink map.

    Ink in the shore band is left out: that is the coastline's own pen line,
    and joined to a river it would make the river read as coast. For the same
    reason the reader cuts narrow water at the band (`map_rivers`), so a
    river that runs into a fjord is measured on its own, inland course.
    """
    if rgb is None:
        return None
    land = np.asarray(land, dtype=bool)
    plain, _share = plain_land(rgb, land)
    if not plain:
        return None
    band = shore_band(land, max_width_cells)
    # Not limited to the land: a river inked in the sea's own colour reads as
    # water already, and its ink is what keeps the thread whole.
    cells = ink_mask(rgb, land, max_width_cells) & ~band
    return (cells, band) if cells.any() else None
