"""Rivers read from the map an author brought.

A river drawn on somebody's map is a thin blue line inside their coastline,
and the coastline detector has no idea it is a river. It sees blue, calls it
water, and the line becomes a sea-level inlet slicing the continent in two:
on a measured test sheet 94% of the drawn river read as ocean, and the class
raster that feeds the climate never saw a river at all.

This module tells the two apart the way a reader does, by width. A sea or a
lake is *wide*; a river is narrow wherever you cut across it. A morphological
opening keeps everything wide and drops everything narrow, and what the
opening removed is the river network. It comes back as polylines in sheet
fractions, and the land mask comes back with the rivers filled in, so the
continent the author drew is whole again and the river is carried separately
as a river.

Nothing here decides which way the water runs. The drawn line is a shape;
where it starts and where it reaches the sea is decided in generation, on the
grid the simulation actually solves.
"""

from __future__ import annotations

from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

import numpy as np

SCHEMA_VERSION = 1

#: The widest a drawn line may be, as a share of the sheet's short side, and
#: still read as a river rather than a lake or a strait. A hand-drawn river on
#: a 1000px map is two to six pixels; an inland sea is tens. The gap between
#: them is wide enough that the exact number is not delicate.
MAX_RIVER_WIDTH_SHARE = 0.012
#: A minimum, so a small thumbnail still has a usable threshold.
MIN_RIVER_WIDTH_CELLS = 2
MAX_RIVER_WIDTH_CELLS = 14

#: A tendril shorter than this is a nick in the coast or a stray mark, not a
#: river, measured against the sheet's short side.
MIN_RIVER_LENGTH_SHARE = 0.03

#: How much of a narrow water thread's surroundings must be land before it
#: counts as a river. A strait between two islands is narrow too, and it is
#: not a river; it is open sea with land on two sides rather than all round.
MIN_ENCLOSURE = 0.55

#: Inland water this big is a lake the author drew. Below it, a wide patch cut
#: off from the sea is the blot where two drawn rivers cross: wide enough to
#: survive the opening, far too small to be an inland sea. Counting those as
#: lakes is what left every tributary stranded a few cells short of the trunk
#: it joins, which is the one defect that matters here -- a river that does
#: not reach the sea is a pit, not a river.
MIN_LAKE_CELLS_FACTOR = 2.0

#: A ceiling against a scan that is all lines, far past any drawn map: every
#: river of a densely drawn continent (about 1,300) is read and held.
MAX_RIVERS = 20000
MAX_POINTS_PER_RIVER = 400

#: Narrow water is only a river when it looks like a stroke someone drew.
#: Width alone also took the inlets of a pixel-edged coastline, the straits of
#: an archipelago and a coast drawn in dark ink: on a river-free outline it
#: filled 1.5% of the sheet as land and joined 67 landmasses into 38. A stroke
#: is long for its width, keeps one width along its course and runs inland
#: rather than along the open sea. Measured on 37 masks with and without drawn
#: rivers (docs/scientific-evidence/import-river-confidence-2026-10-22).
STROKE_ELONGATION = 8.0
#: Spread of the half-width along the centreline, as std / mean.
STROKE_WIDTH_SPREAD = 0.45
#: Share of the centreline within a river's width of the open sea.
STROKE_COAST_SHARE = 0.35

#: A clear pen stroke: what a river drawn on purpose leaves, and what a
#: coastline almost never makes by chance.
CLEAR_STROKE_ELONGATION = 12.0
CLEAR_STROKE_WIDTH_SPREAD = 0.2
CLEAR_STROKE_COAST_SHARE = 0.2

#: Drawn in a colour of its own: this far from the open sea's colour (summed
#: over the three channels, 0-255 each) and coloured rather than grey, so a
#: coast drawn in dark ink is not taken for a river drawn in blue.
OWN_COLOUR_DISTANCE = 40.0
#: A coast drawn in dark ink sits near 25 once its edges blend into the sea;
#: a blue river line is well over 100.
OWN_COLOUR_CHROMA = 40.0

#: Clear strokes in the sea's own colour reaching this share of the sheet's
#: short side between them are a river system someone drew; less is too
#: little to tell from the channels of a pixel-edged coast.
SAME_COLOUR_STROKE_SHARE = 0.5

#: How sure the reader is that the narrow water is rivers, and what it
#: suggests doing with it. Low confidence keeps the water as water.
CONFIDENCE_LEVELS = ("low", "medium", "high")


def _shift(mask: np.ndarray, dy: int, dx: int, wrap_x: bool) -> np.ndarray:
    """The mask moved by (dy, dx); off-sheet neighbours read as False."""
    out = np.roll(mask, (dy, dx), axis=(0, 1))
    if dy > 0:
        out[:dy, :] = False
    elif dy < 0:
        out[dy:, :] = False
    if not wrap_x:
        if dx > 0:
            out[:, :dx] = False
        elif dx < 0:
            out[:, dx:] = False
    return out


def _neighbours(mask: np.ndarray, wrap_x: bool):
    for dy in (-1, 0, 1):
        for dx in (-1, 0, 1):
            if dy or dx:
                yield _shift(mask, dy, dx, wrap_x)


def _erode(mask: np.ndarray, rounds: int, wrap_x: bool) -> np.ndarray:
    out = np.asarray(mask, dtype=bool)
    for _round in range(max(0, rounds)):
        keep = out.copy()
        for shifted in _neighbours(out, wrap_x):
            keep &= shifted
        out = keep
    return out


def _dilate(mask: np.ndarray, rounds: int, wrap_x: bool) -> np.ndarray:
    out = np.asarray(mask, dtype=bool)
    for _round in range(max(0, rounds)):
        grown = out.copy()
        for shifted in _neighbours(out, wrap_x):
            grown |= shifted
        out = grown
    return out


def open_sea(wide: np.ndarray, wrap_x: bool) -> np.ndarray:
    """The body of open water the sheet's edges open onto.

    Flood-filled with Pillow rather than traced in Python: an ocean is half a
    million cells, and a per-cell walk over it turned a preview that answers
    while the author is still looking at it into a four-second wait.
    """
    from PIL import Image, ImageDraw

    wide = np.asarray(wide, dtype=bool)
    if not wide.any():
        return np.zeros(wide.shape, dtype=bool)
    height, width = wide.shape
    # `.copy()` is load-bearing: an image wrapped straight around a NumPy
    # buffer is read-only, and `floodfill` fills nothing at all on one.
    image = Image.fromarray(
        np.where(wide, 255, 0).astype(np.uint8), mode="L").copy()
    seeds = [(int(x), int(y)) for y in (0, height - 1)
             for x in np.nonzero(wide[y])[0]]
    seeds += [(int(x), int(y)) for x in (0, width - 1)
              for y in np.nonzero(wide[:, x])[0]]
    if not seeds:
        # A sheet with no water at its edge: take the widest water instead,
        # which is the one place an ocean can still be hiding.
        core = _erode(wide, 3, wrap_x)
        candidates = np.nonzero(core if core.any() else wide)
        if not len(candidates[0]):
            return np.zeros(wide.shape, dtype=bool)
        middle = len(candidates[0]) // 2
        seeds = [(int(candidates[1][middle]), int(candidates[0][middle]))]
    for x, y in seeds:
        if image.getpixel((x, y)) == 255:
            ImageDraw.floodfill(image, (x, y), 128)
    sea = np.asarray(image) == 128
    if wrap_x:
        # The seam is not a shore. Anything wide that meets a flooded cell
        # across it is the same ocean, so carry the fill round the back.
        for _pass in range(4):
            joined = ((np.roll(sea, 1, axis=1) | np.roll(sea, -1, axis=1))
                      & wide & ~sea)
            if not joined.any():
                break
            for y, x in zip(*np.nonzero(joined)):
                if image.getpixel((int(x), int(y))) == 255:
                    ImageDraw.floodfill(image, (int(x), int(y)), 128)
            sea = np.asarray(image) == 128
    return sea


def _components(mask: np.ndarray, wrap_x: bool):
    """Yield (rows, cols) for each 8-connected component of a sparse mask."""
    mask = np.asarray(mask, dtype=bool)
    height, width = mask.shape
    seen = np.zeros(mask.shape, dtype=bool)
    for start_y, start_x in zip(*np.nonzero(mask)):
        if seen[start_y, start_x]:
            continue
        seen[start_y, start_x] = True
        stack = [(int(start_y), int(start_x))]
        rows: List[int] = []
        cols: List[int] = []
        while stack:
            y, x = stack.pop()
            rows.append(y)
            cols.append(x)
            for dy in (-1, 0, 1):
                ny = y + dy
                if ny < 0 or ny >= height:
                    continue
                for dx in (-1, 0, 1):
                    if not (dy or dx):
                        continue
                    nx = x + dx
                    if wrap_x:
                        nx %= width
                    elif nx < 0 or nx >= width:
                        continue
                    if mask[ny, nx] and not seen[ny, nx]:
                        seen[ny, nx] = True
                        stack.append((ny, nx))
        yield np.asarray(rows), np.asarray(cols)


# ---------------------------------------------------------------------------
# Thinning
# ---------------------------------------------------------------------------

def thin(mask: np.ndarray, wrap_x: bool = False,
         max_passes: int = 64) -> np.ndarray:
    """Zhang-Suen thinning: a drawn stroke reduced to a one-cell centreline.

    A river drawn with a five-pixel pen is five cells of water; its *course*
    is one. Carving a five-cell trench would put a fifty-kilometre canyon
    where the author drew a river, so the stroke is thinned to its centre
    before anything is cut.
    """
    image = np.asarray(mask, dtype=bool).copy()
    for _pass in range(max(1, max_passes)):
        changed = False
        for step in (0, 1):
            # P2..P9 clockwise from north, the classic Zhang-Suen numbering.
            p = [_shift(image, dy, dx, wrap_x) for dy, dx in (
                (1, 0), (1, -1), (0, -1), (-1, -1),
                (-1, 0), (-1, 1), (0, 1), (1, 1))]
            neighbours = sum(part.astype(np.uint8) for part in p)
            ring = p + [p[0]]
            transitions = sum(((~ring[i]) & ring[i + 1]).astype(np.uint8)
                              for i in range(8))
            condition = (image & (neighbours >= 2) & (neighbours <= 6)
                         & (transitions == 1))
            if step == 0:
                condition &= ~(p[0] & p[2] & p[4])
                condition &= ~(p[2] & p[4] & p[6])
            else:
                condition &= ~(p[0] & p[2] & p[6])
                condition &= ~(p[0] & p[4] & p[6])
            if condition.any():
                image &= ~condition
                changed = True
        if not changed:
            break
    return image


# ---------------------------------------------------------------------------
# Tracing
# ---------------------------------------------------------------------------

def _trace_polylines(skeleton: np.ndarray, wrap_x: bool
                     ) -> List[List[Tuple[int, int]]]:
    """Walk a one-cell skeleton into polylines, splitting at junctions.

    Every branch becomes its own line from an end or a junction to the next
    one, so a tributary is a river in its own right rather than a detour
    inside somebody else's.
    """
    height, width = skeleton.shape
    cells = {(int(y), int(x)) for y, x in zip(*np.nonzero(skeleton))}

    def around(cell):
        y, x = cell
        for dy in (-1, 0, 1):
            ny = y + dy
            if ny < 0 or ny >= height:
                continue
            for dx in (-1, 0, 1):
                if not (dy or dx):
                    continue
                nx = x + dx
                if wrap_x:
                    nx %= width
                elif nx < 0 or nx >= width:
                    continue
                if (ny, nx) in cells:
                    yield (ny, nx)

    degree = {cell: sum(1 for _ in around(cell)) for cell in cells}
    nodes = {cell for cell, count in degree.items() if count != 2}
    walked: set[frozenset] = set()
    lines: List[List[Tuple[int, int]]] = []

    def walk(start, first):
        line = [start, first]
        walked.add(frozenset((start, first)))
        previous, current = start, first
        while degree.get(current, 0) == 2:
            nxt = next((c for c in around(current) if c != previous), None)
            if nxt is None or frozenset((current, nxt)) in walked:
                break
            walked.add(frozenset((current, nxt)))
            line.append(nxt)
            previous, current = current, nxt
        return line

    for node in sorted(nodes):
        for neighbour in around(node):
            if frozenset((node, neighbour)) in walked:
                continue
            lines.append(walk(node, neighbour))
    # Closed loops have no node to start from: an oxbow, or a river drawn
    # round an island. Open each one at an arbitrary cell.
    for cell in sorted(cells):
        if degree.get(cell, 0) != 2:
            continue
        if any(frozenset((cell, other)) in walked for other in around(cell)):
            continue
        neighbour = next(iter(around(cell)), None)
        if neighbour is not None:
            lines.append(walk(cell, neighbour))
    return lines


def _simplify(points: Sequence[Tuple[float, float]],
              tolerance: float) -> List[Tuple[float, float]]:
    """Douglas-Peucker, so a traced line travels as a handful of vertices."""
    if len(points) < 3:
        return list(points)
    keep = np.zeros(len(points), dtype=bool)
    keep[0] = keep[-1] = True
    stack = [(0, len(points) - 1)]
    array = np.asarray(points, dtype=float)
    while stack:
        start, end = stack.pop()
        if end <= start + 1:
            continue
        a, b = array[start], array[end]
        span = b - a
        length = float(np.hypot(*span))
        segment = array[start + 1:end]
        if length < 1e-9:
            distance = np.hypot(*(segment - a).T)
        else:
            distance = np.abs(span[0] * (a[1] - segment[:, 1])
                              - span[1] * (a[0] - segment[:, 0])) / length
        index = int(np.argmax(distance))
        if float(distance[index]) > tolerance:
            keep[start + 1 + index] = True
            stack.append((start, start + 1 + index))
            stack.append((start + 1 + index, end))
    return [tuple(point) for point in array[keep]]


# ---------------------------------------------------------------------------
# The reading
# ---------------------------------------------------------------------------

def wet_mask(land: np.ndarray, rgb: Optional[np.ndarray] = None) -> np.ndarray:
    """Everything the map reads as water, coastline and colours together.

    Neither source is enough on its own. The coastline detector resolves a
    drawn river unevenly -- on a measured sheet it kept two thirds of one
    tributary and lost the rest, because a river's blue is lighter than its
    ocean's and lands near whatever threshold separates land from sea, and
    because the detector's own cleanup is entitled to drop a three-pixel
    thread. The colour reading has no such trouble: the river is its own
    cluster and that cluster is blue. Taking the union means a cell has to
    read dry both ways before it counts as dry ground -- which is what
    reconnected every tributary to the trunk it joins.

    The colour reading is taken *without* coherence. Coherence votes over a
    window wider than any map symbol, which is right for turning a field of
    tree stamps back into a forest and fatal for a river three pixels across.
    """
    wet = ~np.asarray(land, dtype=bool)
    if rgb is None:
        return wet
    from . import map_reading
    reading = map_reading.read_classes(
        np.asarray(rgb, dtype=float), ~wet, coherence=False)
    water_id = map_reading.CLASS_IDS.index("water")
    fine = reading.get("class_index_fine")
    if fine is None:
        fine = reading["class_index"]
    return wet | (np.asarray(fine) == water_id)


def _labels(mask: np.ndarray, wrap_x: bool) -> Tuple[np.ndarray, int]:
    """8-connected component ids from 1, joined across the seam when the
    sheet wraps; 0 is background."""
    import cv2
    mask = np.asarray(mask, dtype=bool)
    count, labels = cv2.connectedComponents(mask.astype(np.uint8), connectivity=8)
    if wrap_x and count > 2:
        parent = np.arange(count)

        def root(value):
            while parent[value] != value:
                parent[value] = parent[parent[value]]
                value = parent[value]
            return value

        height = mask.shape[0]
        for dy in (-1, 0, 1):
            rows = np.arange(max(0, -dy), height - max(0, dy))
            for a, b in zip(labels[rows, 0], labels[rows + dy, -1]):
                if a and b:
                    first, second = root(int(a)), root(int(b))
                    parent[max(first, second)] = min(first, second)
        roots = np.asarray([root(index) for index in range(count)])
        kept = np.unique(roots[1:])
        lookup = np.zeros(count, dtype=np.int32)
        lookup[kept] = np.arange(1, len(kept) + 1)
        return lookup[roots][labels], int(len(kept))
    return labels.astype(np.int32), int(count - 1)


def _border_pairs(labels: np.ndarray, wrap_x: bool) -> Tuple[np.ndarray, np.ndarray]:
    """Every (cell, component) pair where the cell is outside the component
    and touches it, once each: the ring of cells around each piece."""
    height, width = labels.shape
    flat = np.arange(labels.size, dtype=np.int64).reshape(labels.shape)
    keys = []
    for dy in (-1, 0, 1):
        for dx in (-1, 0, 1):
            if not (dy or dx):
                continue
            moved = np.roll(labels, (dy, dx), axis=(0, 1))
            if dy > 0:
                moved[:dy, :] = 0
            elif dy < 0:
                moved[dy:, :] = 0
            if not wrap_x:
                if dx > 0:
                    moved[:, :dx] = 0
                elif dx < 0:
                    moved[:, dx:] = 0
            touch = (moved > 0) & (moved != labels)
            keys.append(flat[touch] * (int(labels.max()) + 1) + moved[touch])
    if not keys:
        return np.zeros(0, np.int64), np.zeros(0, np.int64)
    unique = np.unique(np.concatenate(keys))
    span = int(labels.max()) + 1
    return unique // span, unique % span


def river_width_cells(shape: Sequence[int]) -> int:
    """The widest a drawn river may be on a sheet of this shape, in cells."""
    short_side = max(1, min(int(shape[0]), int(shape[1])))
    return int(np.clip(int(round(short_side * MAX_RIVER_WIDTH_SHARE)),
                       MIN_RIVER_WIDTH_CELLS, MAX_RIVER_WIDTH_CELLS))


def _skeleton_shape(skeleton: np.ndarray, labels: np.ndarray, count: int
                    ) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Per component: free ends of its centreline, how straight it is
    (the short axis of its spread over the long one, 0 for a ruled line),
    and its extent along the long axis in cells (a caret or a letter is a
    few cells across, a river a good share of the sheet)."""
    import cv2
    work = skeleton.astype(np.uint8)
    around = cv2.filter2D(work, -1, np.ones((3, 3), np.float32),
                          borderType=cv2.BORDER_CONSTANT) - work
    ends = np.bincount(labels[skeleton & (around == 1)], minlength=count + 1)
    ys, xs = np.nonzero(skeleton)
    owner = labels[ys, xs]
    n = np.maximum(np.bincount(owner, minlength=count + 1), 1).astype(float)
    mx = np.bincount(owner, weights=xs, minlength=count + 1) / n
    my = np.bincount(owner, weights=ys, minlength=count + 1) / n
    sxx = np.bincount(owner, weights=xs.astype(float) ** 2, minlength=count + 1) / n - mx ** 2
    syy = np.bincount(owner, weights=ys.astype(float) ** 2, minlength=count + 1) / n - my ** 2
    sxy = np.bincount(owner, weights=xs.astype(float) * ys, minlength=count + 1) / n - mx * my
    middle = (sxx + syy) / 2.0
    spread = np.sqrt(np.maximum(((sxx - syy) / 2.0) ** 2 + sxy ** 2, 0.0))
    major = np.maximum(middle + spread, 1e-9)
    minor = np.maximum(middle - spread, 0.0)
    return ends, np.sqrt(minor / major), np.sqrt(12.0 * major)


#: An inked stroke this straight (short axis over long) is a ruled line --
#: a grid line, a border, a scale bar -- not a river.
INK_RULED = 0.03
#: A line of lettering doubles back on itself in every letter: its
#: centreline is many times its extent. A river with its tributaries runs
#: under this many times its own length end to end.
INK_WIGGLE = 3.0


def read_rivers(water: np.ndarray, *, wrap_x: bool = False,
                max_width_cells: Optional[int] = None,
                min_length_cells: Optional[int] = None,
                preserve_separate_banks: bool = False,
                rgb: Optional[np.ndarray] = None,
                ink: Optional[np.ndarray] = None) -> Dict[str, Any]:
    """Split an import's water into open water and the rivers drawn on it.

    ``ink`` is the pen work inside the land of a plain-land ink map
    (`map_ink.inked_river_cells`): measured as water, so a river inked in the
    paper's own land is read like a blue one, and a long, unbranched, curving
    stroke made of it is evidence of a river in its own right.

    ``water`` is everything the map reads as water at working size -- see
    `wet_mask`. Returns the river mask, the water that remains once the rivers
    are taken out of it, and the network as polylines in sheet fractions --
    (0, 0) top left, (1, 1) bottom right -- so it survives every later resize
    and placement.

    Every narrow thread is measured as a stroke (`STROKE_ELONGATION` and the
    two beside it) and only strokes are rivers; the rest stays water and is
    counted as ``channels_left``. ``confidence`` says how sure the reading is
    that the strokes are rivers, from how clearly they read as pen strokes and
    whether they were drawn in a colour of their own (``rgb``, the sheet), and
    ``recommended_mode`` is what to do about it: keep them as rivers, or, when
    the evidence is thin, leave the water as the author drew it.
    """
    import cv2
    water = np.asarray(water, dtype=bool)
    height, width = water.shape
    short_side = max(1, min(height, width))
    drawn_water = water
    if ink is not None:
        ink = np.asarray(ink, dtype=bool)
        if ink.shape != water.shape or not ink.any():
            ink = None
        else:
            water = water | ink
    if max_width_cells is None:
        max_width_cells = river_width_cells(water.shape)
    max_width_cells = int(np.clip(max_width_cells, MIN_RIVER_WIDTH_CELLS,
                                  MAX_RIVER_WIDTH_CELLS))
    if min_length_cells is None:
        min_length_cells = max(6, int(round(short_side * MIN_RIVER_LENGTH_SHARE)))

    empty = {
        "schema_version": SCHEMA_VERSION, "count": 0, "cells": 0,
        "rivers": [], "river_mask": np.zeros(water.shape, dtype=bool),
        "open_water": water, "max_width_cells": max_width_cells,
        "min_length_cells": int(min_length_cells),
        "candidates": 0, "strokes": 0, "channels_left": 0,
        "confidence": "low", "recommended_mode": "water", "evidence": [],
    }
    if preserve_separate_banks:
        empty.update(ambiguous_water_components=0, ambiguous_water_cells=0)
    if not water.any() or water.all():
        return empty

    # Wide water survives an opening; a drawn line does not. What the opening
    # removed is every narrow thread on the sheet -- plus, once the sea and
    # the author's real lakes are set aside, the small wide blots where two
    # of those threads cross.
    rounds = max(1, max_width_cells // 2)
    wide = _dilate(_erode(water, rounds, wrap_x), rounds, wrap_x) & water
    sea = open_sea(wide, wrap_x)
    minimum_lake = max(32, int(MIN_LAKE_CELLS_FACTOR * max_width_cells ** 2))
    lakes = np.zeros(water.shape, dtype=bool)
    for rows, cols in _components(wide & ~sea, wrap_x):
        if rows.size >= minimum_lake:
            lakes[rows, cols] = True
    narrow = water & ~sea & ~lakes
    if not narrow.any():
        return empty

    land = ~water
    labels, count = _labels(narrow, wrap_x)
    sizes = np.bincount(labels.ravel(), minlength=count + 1)
    # A strait is narrow too. A river is narrow *and* enclosed: most of what
    # it touches, other than more of itself, is the author's land.
    cells, owners = _border_pairs(np.where(sizes[labels] >= min_length_cells,
                                           labels, 0), wrap_x)
    on_land = land.ravel()[cells]
    touched = np.bincount(owners, minlength=count + 1)
    landward = np.bincount(owners, weights=on_land, minlength=count + 1)
    enclosed = ((sizes >= min_length_cells) & (touched > 0)
                & (landward >= MIN_ENCLOSURE * np.maximum(touched, 1)))
    enclosed[0] = False
    if not enclosed.any():
        return empty

    if preserve_separate_banks:
        # A categorical silhouette cannot distinguish an inter-island sea
        # channel from a drawn loop/delta. Preserve that ambiguous water
        # rather than merging its separate land bodies. Default river
        # inference is unchanged; the import's bounded flat-mask reader opts in.
        bank_labels, _banks = _labels(land, wrap_x)
        banks = bank_labels.ravel()[cells[on_land]]
        pairs = np.unique(owners[on_land].astype(np.int64) * (int(bank_labels.max()) + 1) + banks)
        bank_count = np.bincount(pairs // (int(bank_labels.max()) + 1), minlength=count + 1)
        ambiguous = enclosed & (bank_count > 1)
        empty["ambiguous_water_components"] = int(ambiguous.sum())
        empty["ambiguous_water_cells"] = int(sizes[ambiguous].sum())
        enclosed &= ~ambiguous
        if not enclosed.any():
            return empty

    # Each enclosed thread measured as a stroke along its own centreline:
    # how long it is for its width, how even that width is, and how much of
    # it runs beside the open sea rather than inland.
    candidates = enclosed[labels]
    skeleton = thin(candidates, wrap_x)
    half_width = cv2.distanceTransform(water.astype(np.uint8), cv2.DIST_L2, 3)
    reach = 2 * max_width_cells + 1
    beside_sea = cv2.dilate(sea.astype(np.uint8),
                            np.ones((reach, reach), np.uint8)) > 0
    spine = labels[skeleton]
    length = np.bincount(spine, minlength=count + 1).astype(float)
    hw_sum = np.bincount(spine, weights=half_width[skeleton], minlength=count + 1)
    hw_square = np.bincount(spine, weights=half_width[skeleton] ** 2, minlength=count + 1)
    coast = np.bincount(spine, weights=beside_sea[skeleton], minlength=count + 1)
    with np.errstate(divide="ignore", invalid="ignore"):
        mean_hw = np.where(length > 0, hw_sum / np.maximum(length, 1), 0.0)
        spread = np.where(mean_hw > 0, np.sqrt(np.maximum(
            hw_square / np.maximum(length, 1) - mean_hw ** 2, 0.0)) / np.maximum(mean_hw, 1e-6), 9.0)
        elongation = np.where(mean_hw > 0, length / np.maximum(2.0 * mean_hw, 1.0), 0.0)
        coast_share = np.where(length > 0, coast / np.maximum(length, 1), 1.0)
    stroke = (enclosed & (length >= 2) & (elongation >= STROKE_ELONGATION)
              & (spread <= STROKE_WIDTH_SPREAD) & (coast_share <= STROKE_COAST_SHARE))
    if ink is not None:
        # A thread that is pen work on dry paper, not drawn water, is judged
        # only as ink (below): an even ruled line is not a river.
        pen_only = np.bincount(labels[candidates], weights=(ink & ~drawn_water)[candidates],
                               minlength=count + 1) / np.maximum(sizes, 1)
        stroke &= pen_only < 0.5
    clear = (stroke & (elongation >= CLEAR_STROKE_ELONGATION)
             & (spread <= CLEAR_STROKE_WIDTH_SPREAD)
             & (coast_share <= CLEAR_STROKE_COAST_SHARE)
             & (length >= 2 * min_length_cells))
    own_colour = np.zeros(count + 1, dtype=bool)
    if rgb is not None and sea.any() and land.any():
        pixels = np.asarray(rgb, dtype=float)
        if pixels.shape[:2] == water.shape:
            pixels = pixels[..., :3] * (255.0 if pixels.max() <= 1.0 else 1.0)
            # Pixel by pixel, so a thread whose edge pixels are the land's
            # colour does not average into a colour of its own: most of it
            # must be neither the sea's colour nor the land's, and coloured.
            inside = candidates & stroke[labels]
            sample = pixels[inside]
            apart = ((np.abs(sample - pixels[sea].mean(axis=0)).sum(axis=1) >= OWN_COLOUR_DISTANCE)
                     & (np.abs(sample - pixels[land].mean(axis=0)).sum(axis=1) >= OWN_COLOUR_DISTANCE)
                     & (sample.max(axis=1) - sample.min(axis=1) >= OWN_COLOUR_CHROMA))
            share = np.bincount(labels[inside], weights=apart, minlength=count + 1) \
                / np.maximum(sizes, 1)
            own_colour = stroke & (share >= 0.5)
    # Inked in the land's own paper: mostly pen, inland, unbranched (a word
    # of lettering is all ends), and curving (a ruled line is not a river).
    inked = np.zeros(count + 1, dtype=bool)
    if ink is not None:
        ink_share = np.bincount(labels[candidates], weights=ink[candidates],
                                minlength=count + 1) / np.maximum(sizes, 1)
        ends, straightness, extent = _skeleton_shape(skeleton, labels, count)
        # A pen line one or two pixels wide has no even width to measure
        # (every diagonal step reads wider), so it is judged by being thin
        # and long rather than by the spread of its width.
        inked = (enclosed & (ink_share >= 0.5) & (length >= 2)
                 & (elongation >= STROKE_ELONGATION)
                 & (mean_hw <= max(1.5, max_width_cells / 4.0))
                 & (coast_share <= CLEAR_STROKE_COAST_SHARE)
                 & (extent >= 2 * min_length_cells)
                 & (length <= INK_WIGGLE * extent)
                 & (ends <= 2 + length / max(1, min_length_cells))
                 & ~((straightness < INK_RULED) & (length >= 3 * min_length_cells)))

    candidate_count = int(enclosed.sum())
    stroke_count = int(stroke.sum())
    clear_length = float(length[clear].sum())
    own_length = float(length[own_colour].sum())
    inked_length = float(length[inked].sum())
    evidence: List[str] = []
    if own_length >= 2 * min_length_cells:
        confidence = "high"
        evidence.append("The lines are drawn in a colour of their own, apart from the sea's.")
    elif inked_length >= 2 * min_length_cells:
        confidence = "high"
        evidence.append("Thin pen lines wind through the land the way rivers are inked.")
    elif clear_length >= SAME_COLOUR_STROKE_SHARE * short_side:
        confidence = "medium"
        evidence.append("Long lines of one even width run inland, as a pen draws a river.")
    else:
        confidence = "low"
        evidence.append("Nothing marks the narrow water as rivers someone drew: no long "
                        "line of one even width runs inland in a colour of its own, so it "
                        "reads as inlets, straits and channels as easily.")
    if candidate_count > stroke_count:
        evidence.append(f"{candidate_count - stroke_count} narrow "
                        f"{'channel' if candidate_count - stroke_count == 1 else 'channels'} "
                        "that do not read as drawn lines stay water either way.")
    measured = {
        "candidates": candidate_count, "strokes": stroke_count,
        "channels_left": candidate_count - stroke_count,
        "clear_strokes": int(clear.sum()),
        "own_colour_strokes": int((stroke & own_colour).sum()),
        **({"inked_strokes": int(inked.sum())} if ink is not None else {}),
        "confidence": confidence,
        "recommended_mode": "author" if confidence != "low" else "water",
        "evidence": evidence,
    }
    empty.update(measured)
    if not (stroke | inked).any():
        return empty

    # Rivers drawn in a colour of their own are those strokes; a thread in
    # the sea's colour beside them is the coast's, not one of them.
    kept = ((own_colour | inked) if confidence == "high" else stroke)[labels]
    tolerance = max(0.75, short_side * 0.0015)
    if wrap_x:
        traced = _trace_polylines(skeleton & kept, wrap_x)
    else:
        # Thinning leaves every diagonal a stair whose corners have three
        # neighbours, and tracing split each at every one: a drawn tributary
        # came back as two-cell pieces, all under the length floor, and was
        # lost. The stairs go first, a fork's cells are one node, and a river
        # runs on straight through a fork (world/river_guide.py).
        from .river_guide import _merge_at_junctions, _trace, _without_stairs
        traced = _merge_at_junctions(_trace(_without_stairs(skeleton & kept),
                                            spur=max_width_cells + 2))
    rivers: List[Dict[str, Any]] = []
    carried = set()
    for line in traced:
        if len(line) < min_length_cells:
            continue
        simplified = _simplify([(float(x), float(y)) for y, x in line], tolerance)
        if len(simplified) < 2:
            continue
        if len(simplified) > MAX_POINTS_PER_RIVER:
            step = len(simplified) / MAX_POINTS_PER_RIVER
            simplified = [simplified[min(len(simplified) - 1, int(i * step))]
                          for i in range(MAX_POINTS_PER_RIVER)]
        carried.update(int(labels[y, x]) for y, x in line[::max(1, len(line) // 8)])
        rivers.append({
            "cells": len(line),
            "points": [[round((x + 0.5) / width, 6),
                        round((y + 0.5) / height, 6)] for x, y in simplified],
        })
    rivers.sort(key=lambda row: -row["cells"])
    del rivers[MAX_RIVERS:]
    carried.discard(0)
    if not rivers or not carried:
        # Nothing long enough to be a river traced out of the strokes, so
        # there is nothing to be sure of and nothing keeping them would add.
        empty.update(confidence="low", recommended_mode="water", evidence=[
            "No line long enough to be a river runs through the narrow water."])
        return empty
    # Only the strokes a river was traced along are filled: a piece that
    # traced to nothing long enough is a nick in the coast, and stays water.
    filled = np.isin(labels, np.fromiter(carried, dtype=np.int32))
    return {
        "schema_version": SCHEMA_VERSION,
        "count": len(rivers),
        "cells": int(filled.sum()),
        "rivers": rivers,
        "river_mask": filled,
        # The continent, whole again: what the author drew as a river is no
        # longer a sea-level inlet through the middle of their land.
        "open_water": water & ~filled,
        "max_width_cells": max_width_cells,
        "min_length_cells": int(min_length_cells),
        "water_share_before": round(float(water.mean()), 5),
        "water_share_after": round(float((water & ~filled).mean()), 5),
        **measured,
        **({key: empty[key] for key in (
            "ambiguous_water_components", "ambiguous_water_cells")}
           if preserve_separate_banks else {}),
    }


def read_from_map(land: np.ndarray, rgb: Optional[np.ndarray] = None, *,
                  wrap_x: bool = False, **options: Any) -> Dict[str, Any]:
    """The rivers drawn on an imported map, from its coastline and colours.

    The one call the import workshop makes. ``land`` is the confirmed
    coastline; ``rgb`` is the cleaned sheet, when there is one. On a sheet
    whose land is one paper tone, the pen lines inside the land are measured
    too (`map_ink`), so rivers inked in the land's own colour are found.
    """
    from .map_ink import inked_river_cells
    water = wet_mask(land, rgb)
    # A flat two-colour mask has no pen work apart from its water, and its
    # narrow water's ambiguity is judged as drawn (preserve_separate_banks).
    inked = None if options.get("preserve_separate_banks") else inked_river_cells(
        land, rgb, options.get("max_width_cells") or river_width_cells(np.shape(land)))
    if inked is None:
        return read_rivers(water, wrap_x=wrap_x, rgb=rgb, **options)
    # An ink map's rivers are measured on their inland course: narrow water
    # in the shore band is read as ground here, so a river running out
    # through a fjord is not one piece with the coast.
    ink, band = inked
    return read_rivers(water & ~band, wrap_x=wrap_x, rgb=rgb, ink=ink, **options)


def repaired_land(land: np.ndarray, reading: Mapping[str, Any]) -> np.ndarray:
    """The coastline with its rivers filled back in as ground.

    A river is not a bay. Left in the coastline it is a sea-level inlet
    slicing the author's continent; the world is built on the land they drew,
    and the river travels beside it as a river.
    """
    mask = reading.get("river_mask")
    if mask is None:
        return np.asarray(land, dtype=bool)
    return np.asarray(land, dtype=bool) | np.asarray(mask, dtype=bool)


def json_safe(reading: Dict[str, Any]) -> Dict[str, Any]:
    """The reportable part, without the rasters."""
    return {key: value for key, value in reading.items()
            if key not in ("river_mask", "open_water")}


def as_geometry(reading: Dict[str, Any]) -> List[Dict[str, Any]]:
    """The network as drawn-river rows, in whole-sheet longitude/latitude.

    The same shape `drawn_rivers` uses for a canvas drawing, so an imported
    river and a drawn one are one kind of thing from here on.
    """
    rows = []
    for index, river in enumerate(reading.get("rivers") or [], 1):
        points = [[round(fx * 360.0 - 180.0, 6), round(90.0 - fy * 180.0, 6)]
                  for fx, fy in river["points"]]
        if len(points) >= 2:
            rows.append({"name": f"River {index}", "points": points,
                         "source": "imported-map"})
    return rows
