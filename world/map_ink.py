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
* `read_symbols` -- each small ink mark sorted by shape into a mountain
  caret or a tree mark, and the places where they gather turned into
  mountain ranges and forests for the class raster the build honours.

Only a sheet whose land is mostly one tone (`plain_land`) is read this way.
On a finished colour map the dark lines inside the land are borders, roads
and coloured shading, and the colours already say where the mountains and
forests are.
"""

from __future__ import annotations

from typing import Any, Dict, Optional, Tuple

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

#: A drawn symbol is no larger than this share of the sheet's short side
#: (a 1,000 px map draws carets of 8-30 px) and no smaller than
#: SYMBOL_MIN_CELLS across.
SYMBOL_MAX_SHARE = 0.05
SYMBOL_MIN_CELLS = 3
#: A tree mark is smaller still: a dot or ring of a few pixels, under the
#: height of the map's lettering, so an "o" in a name is not a tree.
TREE_MAX_SHARE = 0.016

#: Symbols count as a range or a forest only where they gather: this many
#: of a kind within SYMBOL_WINDOW_SHARE of the short side of each other.
MOUNTAIN_MIN_GATHERED = 3
FOREST_MIN_GATHERED = 5
SYMBOL_WINDOW_SHARE = 0.06


#: Lettering: marks no taller than a symbol may be (SYMBOL_MAX_SHARE), side
#: by side on one line -- their heights overlapping by LETTER_OVERLAP of the
#: shorter and no more than LETTER_GAP of the taller apart -- LETTER_ROW of
#: them or more, of unlike widths (LETTER_WIDTHS, largest over smallest), as
#: letters are and a row of one tree stamp is not. A word whose letters ran
#: together is one mark at least LETTER_WIDE times as wide as tall whose pen
#: runs LETTER_STROKE times its width: up and down every letter. A river
#: inked across the sheet runs little more than its own width.
LETTER_OVERLAP = 0.5
LETTER_GAP = 0.5
LETTER_ROW = 3
LETTER_WIDTHS = 1.4
LETTER_WIDE = 2.0
LETTER_STROKE = 2.2
#: The widest a line of lettering is taken to be, as a share of the short side.
LETTER_LINE_SHARE = 0.3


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


def lettering(ink: np.ndarray) -> np.ndarray:
    """The ink that is the map's lettering: its names, letter by letter.

    Letters are small marks standing side by side on one line, close
    together and of unlike widths (a row of one tree stamp is all one
    width, and spaced further apart), or a word whose letters ran together
    into one short, wide mark whose pen goes up and down every letter. A
    tree mark or a caret among them, or a river under them, is not read
    from them (`read_symbols`, `inked_river_cells`): an "o" beside a forest
    would widen it, and overlapping names would read as an inked river."""
    import cv2
    from .map_rivers import thin
    ink = np.asarray(ink, dtype=bool)
    out = np.zeros(ink.shape, dtype=bool)
    short_side = max(1, min(ink.shape))
    tallest = max(8, int(round(short_side * SYMBOL_MAX_SHARE)))
    widest = max(tallest, int(round(short_side * LETTER_LINE_SHARE)))
    count, labels, stats, _centres = cv2.connectedComponentsWithStats(ink.astype(np.uint8), connectivity=8)
    if count <= 1:
        return out
    x, y, w, h = (stats[:, k].astype(int) for k in range(4))
    small = (h <= tallest) & (w <= widest) & (h >= 2)
    small[0] = False
    marks = np.flatnonzero(small)
    if not len(marks):
        return out
    # How far the pen runs in each mark, along its centreline.
    stroke = np.bincount(labels[thin(small[labels])], minlength=count)
    word = small & (w >= LETTER_WIDE * h) & (stroke >= LETTER_STROKE * w)
    # Link the marks on one line: union-find over neighbours, read left to right.
    parent = {int(m): int(m) for m in marks}

    def root(m):
        while parent[m] != m:
            parent[m] = parent[parent[m]]
            m = parent[m]
        return m

    order = sorted(marks.tolist(), key=lambda m: x[m])
    for index, a in enumerate(order):
        right = x[a] + w[a]
        for b in order[index + 1:]:
            gap = x[b] - right
            if gap > LETTER_GAP * tallest:
                break
            if gap > LETTER_GAP * max(h[a], h[b]):
                continue
            overlap = min(y[a] + h[a], y[b] + h[b]) - max(y[a], y[b])
            if overlap >= LETTER_OVERLAP * min(h[a], h[b]) and max(h[a], h[b]) <= 2.5 * min(h[a], h[b]):
                parent[root(a)] = root(b)
    rows: Dict[int, list] = {}
    for m in marks.tolist():
        rows.setdefault(root(m), []).append(m)
    letters = np.zeros(count, dtype=bool)
    letters[word] = True
    for row in rows.values():
        widths = w[row]
        if (word[row].any() and len(row) >= 2) or \
                (len(row) >= LETTER_ROW and widths.max() >= LETTER_WIDTHS * widths.min()):
            letters[row] = True
    return letters[labels]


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
    # water already, and its ink is what keeps the thread whole. The map's
    # names are not rivers, however their letters run together (`lettering`).
    ink = ink_mask(rgb, land, max_width_cells)
    cells = ink & ~band & ~lettering(ink)
    return (cells, band) if cells.any() else None


def _component_shapes(ink: np.ndarray, max_side: int):
    """Small ink marks and what shape each one is."""
    import cv2
    count, labels, stats, centres = cv2.connectedComponentsWithStats(
        ink.astype(np.uint8), connectivity=8)
    for index in range(1, count):
        x, y, w, h, area = (int(value) for value in stats[index])
        if max(w, h) > max_side or max(w, h) < SYMBOL_MIN_CELLS:
            continue
        mark = labels[y:y + h, x:x + w] == index
        yield index, (x, y, w, h, area), mark, centres[index]


def _is_caret(mark: np.ndarray, w: int, h: int, area: int) -> bool:
    """An inverted V or a small triangle: its top in the middle, its feet at
    both lower corners, wider than tall or nearly so."""
    if w < 5 or h < 3 or not (0.8 <= w / h <= 4.0):
        return False
    if area / float(w * h) > 0.75:
        return False
    rows = np.nonzero(mark.any(axis=1))[0]
    top = rows[0]
    top_cols = np.nonzero(mark[top])[0]
    if not len(top_cols):
        return False
    peak = float(top_cols.mean()) / max(1, w - 1)
    if not 0.25 <= peak <= 0.75:
        return False
    lower = mark[h // 2:]
    third = max(1, w // 3)
    left = lower[:, :third].any()
    right = lower[:, w - third:].any()
    # The upper corners of a caret are empty: that is what tells it from a
    # letter, a box or a blot.
    upper = mark[: max(1, h // 3)]
    corners = upper[:, : max(1, w // 5)].any() or upper[:, w - max(1, w // 5):].any()
    return bool(left and right and not corners)


def _is_tree(mark: np.ndarray, w: int, h: int, area: int, small: int) -> bool:
    """A small round mark: a filled dot, a ring, or a lollipop tree."""
    if max(w, h) > small or not (0.5 <= w / max(1, h) <= 1.6):
        return False
    fill = area / float(w * h)
    return fill >= 0.35


def _gathered(points: np.ndarray, shape: Tuple[int, int], window: int,
              minimum: int) -> np.ndarray:
    """Cells within reach of at least ``minimum`` marks of one kind."""
    import cv2
    height, width = shape
    counts = np.zeros(shape, dtype=np.float32)
    if len(points):
        ys = np.clip(points[:, 1].round().astype(int), 0, height - 1)
        xs = np.clip(points[:, 0].round().astype(int), 0, width - 1)
        np.add.at(counts, (ys, xs), 1.0)
    size = 2 * window + 1
    density = cv2.boxFilter(counts, -1, (size, size), normalize=False)
    seeds = (density >= minimum) & (counts > 0)
    if not seeds.any():
        return np.zeros(shape, dtype=bool)
    # Each gathered mark claims the ground around it, so a range is the
    # band its carets were drawn along rather than a few pixels.
    reach = max(2, window // 2)
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * reach + 1, 2 * reach + 1))
    region = cv2.dilate(seeds.astype(np.uint8), kernel)
    return cv2.morphologyEx(region, cv2.MORPH_CLOSE, kernel) > 0


def read_symbols(rgb: Optional[np.ndarray], land: np.ndarray) -> Dict[str, Any]:
    """Mountain carets and tree marks drawn on a plain-land map.

    Returns ``mountains`` and ``forest`` masks at the picture's size (land
    only), the counts of each mark, how many ranges and forests they make,
    and ``found`` -- False, with empty masks, on any other kind of sheet.
    """
    land = np.asarray(land, dtype=bool)
    empty = {"found": False, "carets": 0, "trees": 0, "ranges": 0, "forests": 0,
             "mountains": np.zeros(land.shape, dtype=bool),
             "forest": np.zeros(land.shape, dtype=bool)}
    if rgb is None or _rgb255(rgb).shape[:2] != land.shape:
        return empty
    plain, _share = plain_land(rgb, land)
    if not plain:
        return empty
    import cv2
    short_side = max(1, min(land.shape))
    max_side = max(8, int(round(short_side * SYMBOL_MAX_SHARE)))
    ink = ink_mask(rgb, land, max_side // 2)
    # Away from the coastline's own pen line.
    inland = cv2.erode(land.astype(np.uint8), np.ones((5, 5), np.uint8)) > 0
    ink &= inland
    small = max(6, int(round(short_side * TREE_MAX_SHARE)))
    # A letter of a name beside a forest is no tree mark (`lettering`).
    letters = lettering(ink)
    carets, trees = [], []
    for _index, (x, y, w, h, area), mark, centre in _component_shapes(ink, max_side):
        if _is_caret(mark, w, h, area):
            carets.append(centre)
        elif _is_tree(mark, w, h, area, small) and not letters[y:y + h, x:x + w][mark].any():
            trees.append(centre)
    window = max(6, int(round(short_side * SYMBOL_WINDOW_SHARE)))
    carets_arr = np.asarray(carets, dtype=float).reshape(-1, 2)
    trees_arr = np.asarray(trees, dtype=float).reshape(-1, 2)
    mountains = _gathered(carets_arr, land.shape, window, MOUNTAIN_MIN_GATHERED) & land
    forest = _gathered(trees_arr, land.shape, window, FOREST_MIN_GATHERED) & land & ~mountains
    if not mountains.any() and not forest.any():
        return {**empty, "carets": len(carets), "trees": len(trees)}
    range_count = cv2.connectedComponents(mountains.astype(np.uint8), connectivity=8)[0] - 1
    forest_count = cv2.connectedComponents(forest.astype(np.uint8), connectivity=8)[0] - 1
    return {"found": True, "carets": len(carets), "trees": len(trees),
            "ranges": int(range_count), "forests": int(forest_count),
            "mountains": mountains, "forest": forest}
