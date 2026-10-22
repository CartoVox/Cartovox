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

#: Ceilings, so a noisy scan cannot produce a hundred thousand fragments.
MAX_RIVERS = 240
MAX_POINTS_PER_RIVER = 400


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


def read_rivers(water: np.ndarray, *, wrap_x: bool = False,
                max_width_cells: Optional[int] = None,
                min_length_cells: Optional[int] = None,
                preserve_separate_banks: bool = False) -> Dict[str, Any]:
    """Split an import's water into open water and the rivers drawn on it.

    ``water`` is everything the map reads as water at working size -- see
    `wet_mask`. Returns the river mask, the water that remains once the rivers
    are taken out of it, and the network as polylines in sheet fractions --
    (0, 0) top left, (1, 1) bottom right -- so it survives every later resize
    and placement.
    """
    water = np.asarray(water, dtype=bool)
    height, width = water.shape
    short_side = max(1, min(height, width))
    if max_width_cells is None:
        max_width_cells = int(round(short_side * MAX_RIVER_WIDTH_SHARE))
    max_width_cells = int(np.clip(max_width_cells, MIN_RIVER_WIDTH_CELLS,
                                  MAX_RIVER_WIDTH_CELLS))
    if min_length_cells is None:
        min_length_cells = max(6, int(round(short_side * MIN_RIVER_LENGTH_SHARE)))

    empty = {
        "schema_version": SCHEMA_VERSION, "count": 0, "cells": 0,
        "rivers": [], "river_mask": np.zeros(water.shape, dtype=bool),
        "open_water": water, "max_width_cells": max_width_cells,
        "min_length_cells": int(min_length_cells),
    }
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
    bank_labels = None
    if preserve_separate_banks:
        # A categorical silhouette cannot distinguish an inter-island sea
        # channel from a drawn loop/delta. Preserve that ambiguous water
        # rather than merging its separate land bodies. Default river
        # inference is unchanged; the import's bounded flat-mask reader opts in.
        import cv2
        count, bank_labels = cv2.connectedComponents(
            land.astype(np.uint8), connectivity=8)
        if wrap_x:
            parent = np.arange(count)

            def find(value):
                while parent[value] != value:
                    parent[value] = parent[parent[value]]
                    value = parent[value]
                return value

            for row in range(height):
                for other in range(max(0, row - 1), min(height, row + 2)):
                    left, right = bank_labels[row, 0], bank_labels[other, -1]
                    if left and right:
                        parent[find(int(left))] = find(int(right))
            bank_labels = np.asarray([find(i) for i in range(count)])[bank_labels]
        empty.update(ambiguous_water_components=0, ambiguous_water_cells=0)
    rivers: List[Dict[str, Any]] = []
    kept = np.zeros(water.shape, dtype=bool)
    for rows, cols in _components(narrow, wrap_x):
        if rows.size < min_length_cells:
            continue
        piece = np.zeros(water.shape, dtype=bool)
        piece[rows, cols] = True
        # A strait is narrow too. A river is narrow *and* enclosed: most of
        # what it touches, other than more of itself, is the author's land.
        border = _dilate(piece, 1, wrap_x) & ~piece
        touched = int(border.sum())
        if not touched:
            continue
        enclosure = float((border & land).sum()) / touched
        if enclosure < MIN_ENCLOSURE:
            continue
        if bank_labels is not None and len(np.unique(bank_labels[border & land])) > 1:
            empty["ambiguous_water_components"] += 1
            empty["ambiguous_water_cells"] += int(rows.size)
            continue
        kept |= piece
    if not kept.any():
        return empty

    skeleton = thin(kept, wrap_x)
    tolerance = max(0.75, short_side * 0.0015)
    if wrap_x:
        traced = _trace_polylines(skeleton, wrap_x)
    else:
        # Thinning leaves every diagonal a stair whose corners have three
        # neighbours, and tracing split each at every one: a drawn tributary
        # came back as two-cell pieces, all under the length floor, and was
        # lost. The stairs go first, a fork's cells are one node, and a river
        # runs on straight through a fork (world/river_guide.py).
        from .river_guide import _merge_at_junctions, _trace, _without_stairs
        traced = _merge_at_junctions(_trace(_without_stairs(skeleton), spur=max_width_cells + 2))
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
        rivers.append({
            "cells": len(line),
            "points": [[round((x + 0.5) / width, 6),
                        round((y + 0.5) / height, 6)] for x, y in simplified],
        })
    rivers.sort(key=lambda row: -row["cells"])
    del rivers[MAX_RIVERS:]
    if not rivers:
        return empty
    return {
        "schema_version": SCHEMA_VERSION,
        "count": len(rivers),
        "cells": int(kept.sum()),
        "rivers": rivers,
        "river_mask": kept,
        # The continent, whole again: what the author drew as a river is no
        # longer a sea-level inlet through the middle of their land.
        "open_water": water & ~kept,
        "max_width_cells": max_width_cells,
        "min_length_cells": int(min_length_cells),
        "water_share_before": round(float(water.mean()), 5),
        "water_share_after": round(float((water & ~kept).mean()), 5),
        **({key: empty[key] for key in (
            "ambiguous_water_components", "ambiguous_water_cells")}
           if preserve_separate_banks else {}),
    }


def read_from_map(land: np.ndarray, rgb: Optional[np.ndarray] = None, *,
                  wrap_x: bool = False, **options: Any) -> Dict[str, Any]:
    """The rivers drawn on an imported map, from its coastline and colours.

    The one call the import workshop makes. ``land`` is the confirmed
    coastline; ``rgb`` is the cleaned sheet, when there is one.
    """
    return read_rivers(wet_mask(land, rgb), wrap_x=wrap_x, **options)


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
