"""What a continent map's finer ground resolves, found and measured
(docs/continent-maps.md, phase C6; owner decision 2).

A continent map is for working on a sub-region without the world map's
limits, so everything its fine cells resolve is found here as a *feature*:

* **Natural regions and their parts.** The world's natural regions keep
  their ids on the fine frame (world/continent_geology.py re-traces them);
  each splits at fine scale into sub-regions of one landform.
* **Relief.** Ranges (the mountain ground) and their spurs, peaks ranked by
  prominence, the passes between them (each peak's key col), valleys and
  gorges (floors well below the ground round them), plateaus.
* **Cover.** Forests, deserts and dune seas, heaths and moors, marshes, from
  the biome each fine cell reads (the world's, cell by cell, until the
  continent's own surface phase saves a finer one).
* **Coasts.** Bays, coves, straits and sounds (sea a closing of the land
  takes in, by how many open seas it meets), capes and peninsulas (land an
  opening of it takes away) and every island.
* **Water.** Rivers and their tributaries and lakes, from the continent's
  own water (phase C4 routes every tile's: ``is_river``, ``lake``,
  ``drainage_km2``, each cell's ``flow_direction`` and each lake's
  ``lake_id``). A river follows its own water from its mouth up the larger
  branch; the world's rivers keep their names by their mouths and its lakes
  by their ids, and every fine tributary long enough is named as the rest
  are. A continent whose water is not routed yet has none here, and the
  dossiers read the world's water at world detail.

Each feature has an id made from its kind and the fine cell it is anchored
at (``peak-412-1033``), so the same ground gives the same id; a feature that
*is* one of the world's (a natural region, a range, a desert, a river, a
lake, a sea) carries the world's id and keeps the world's name. Each has a
rank by size within its kind (1 is the largest), and the measures it was
found by. :func:`measure` gives a feature's full data: height, length,
area, discharge, climate, biome, realm.

Everything is a pure function of the fields handed in (``extract``), so a
synthetic sheet tests it; :func:`load_sheet` reads a generated continent's.
Nothing is written.
"""

from __future__ import annotations

import math
import os
import re
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

import numpy as np

#: The fields a continent's features are found from, all on its frame.
SHEET_FIELDS = (
    "elevation", "land", "landform", "physiographic_region", "terrain_slope_m_m",
    "temp_annual", "temp_warmest", "temp_coldest", "precip_annual", "aridity",
    "snow_seasons", "land_ice", "runoff_annual_mm", "bedrock_id", "rock_family_id",
    "season_midwinter_precip_mm", "season_spring_precip_mm",
    "season_midsummer_precip_mm", "season_autumn_precip_mm",
)
#: Fields read at world detail (the world's value in each fine cell) until
#: a continent phase saves its own: the biome, the realm, the landmass, and
#: what the dossiers report of life and water.
WORLD_DETAIL_FIELDS = (
    "biome_id", "realm", "landmass_id", "canopy", "farming_potential",
    "discharge_mean_m3s", "drainage_km2", "is_river", "lake",
)
#: The continent's own water (phase C4). Features are found from these only
#: when the tiles store them; the world's values, read cell by cell, would
#: draw its rivers as staircases.
HYDROLOGY_FIELDS = ("is_river", "lake", "drainage_km2", "discharge_mean_m3s")
#: Read with them where the tiles keep them: the way each cell's water goes
#: (a river follows its own water, not the neighbour with most catchment)
#: and each lake's id (the world's for its lakes, so they keep its names).
OPTIONAL_HYDROLOGY_FIELDS = ("lake_depth_m", "flow_direction", "lake_id")

#: Landform numbers (world/physiography.LANDFORMS; -1 is off land).
COASTAL_PLAIN, PLAIN, BASIN, PLATEAU, HILLS, MOUNTAINS = range(6)

#: The kinds, in the order they are named and offered to the label placer's
#: tie-breaks. ``group`` says which part of the focus panel a kind belongs to.
KINDS = {
    "continent": "land", "realm": "peoples", "region": "land", "subregion": "land",
    # A region the author drew (world/own_regions.py), laid in by the
    # continent catalogue (world/continent_gazetteer.py), never found here.
    "author_region": "land",
    "range": "relief", "spur": "relief", "peak": "relief", "pass": "relief",
    "plateau": "relief", "valley": "relief", "gorge": "relief",
    "forest": "life", "desert": "life", "dune_sea": "life", "heath": "life",
    "moor": "life", "marsh": "life",
    "sea": "water", "bay": "coast", "cove": "coast", "strait": "coast", "sound": "coast",
    "peninsula": "coast", "cape": "coast", "island": "coast",
    "river": "water", "tributary": "water", "lake": "water",
}
KIND_ORDER = tuple(KINDS)

#: How big a feature must be to be found at all, in fine cells (for paths,
#: cells along them), at the Standard level. Finer levels hold the same
#: counts of their own smaller cells, so a finer level finds smaller things.
FIND_CELLS = {
    "subregion": 40, "range": 30, "spur": 6, "plateau": 30, "valley": 8, "gorge": 4,
    "forest": 24, "desert": 24, "dune_sea": 16, "heath": 16, "moor": 16, "marsh": 8,
    "bay": 6, "cove": 2, "strait": 3, "sound": 3, "peninsula": 30, "cape": 2,
    "island": 1, "river": 12, "tributary": 8, "lake": 3,
}
#: How big a feature must be to be *named*, the same way. A smaller one is
#: still found and measured (a region's focus counts it), but it is not given
#: a name or a label: naming every islet floods the map and the registry.
NAME_CELLS = {
    "subregion": 60, "range": 30, "spur": 10, "plateau": 40, "valley": 10, "gorge": 5,
    "forest": 40, "desert": 40, "dune_sea": 24, "heath": 24, "moor": 24, "marsh": 12,
    "bay": 8, "cove": 4, "strait": 3, "sound": 4, "peninsula": 40, "cape": 5,
    "island": 3, "river": 16, "tributary": 12, "lake": 4,
}
#: And no more of a kind are named than one per this much of the frame's
#: land, at Standard (each finer level names four times as many on the same
#: ground), the largest first: about as many as a detailed atlas of a
#: continent names.
AREA_PER_NAME_KM2 = {
    "subregion": 120_000, "spur": 300_000, "peak": 80_000, "pass": 300_000,
    "plateau": 300_000, "valley": 200_000, "gorge": 400_000,
    "forest": 150_000, "desert": 200_000, "dune_sea": 300_000, "heath": 300_000,
    "moor": 250_000, "marsh": 200_000, "bay": 150_000, "cove": 250_000,
    "strait": 400_000, "sound": 300_000, "peninsula": 300_000, "cape": 150_000,
    "island": 100_000, "tributary": 80_000, "lake": 100_000,
}
NAME_FLOOR = 5
#: A peak is found from this prominence and named from the second, in
#: metres at Standard; each finer level halves both (a finer map resolves
#: lesser summits).
PEAK_FIND_M = 150.0
PEAK_NAME_M = 300.0
LEVEL_SCALE = {"standard": 1.0, "fine": 0.5, "finest": 0.25}
LEVEL_ORDER = ("standard", "fine", "finest")

#: Spurs are mountain ground this close to a range (cells).
SPUR_REACH_CELLS = 4
#: A valley floor lies this far below the mean ground within VALLEY_RADIUS
#: cells, or a quarter of the ground's relief there if that is more.
VALLEY_RADIUS = 4
VALLEY_DEPTH_M = 150.0
#: A valley this deep below its sides and this narrow (km across, on
#: average) is a gorge: a continent of coarser cells resolves none.
GORGE_DEPTH_M = 450.0
GORGE_WIDTH_KM = 12.0
#: The bays-and-straits closing, and the coves' smaller one, in cells; the
#: capes' opening.
BAY_RADIUS = 6
COVE_RADIUS = 2
CAPE_RADIUS = 3
COVE_MAX_CELLS = 10
#: A strait whose sea is this many cells wide on average is a sound.
SOUND_WIDTH_CELLS = 3.0

#: Biome numbers (world/biomes.BIOME_NAMES) for each kind of cover.
FOREST_BIOMES = (9, 12, 13, 15, 19, 20)
DESERT_BIOMES = (11, 16)
DUNE_BIOMES = (26,)
#: Wetlands, with the naming vocabulary each takes (world/names.py).
MARSH_BIOMES = {21: "marsh", 22: "swamp", 23: "swamp", 24: "bog", 25: "marsh", 29: "marsh"}
#: Open, treeless ground: moor on the uplands (or wherever it is wet bog
#: above the lowland), heath below.
OPEN_BIOMES = (7, 17, 30)
MOOR_FLOOR_M = 300.0
#: A world's sand thickness this deep makes a desert a dune sea as well.
DUNE_SAND_M = 2.0


class ContinentNotGenerated(Exception):
    """A continent's features need its generated tiles."""


# ---------------------------------------------------------------------------
# Small shared tools
# ---------------------------------------------------------------------------

def _components(mask: np.ndarray, connectivity: int = 8) -> Tuple[np.ndarray, int]:
    """Connected components of ``mask``: labels from 1 (0 is background)."""
    import cv2
    mask = np.ascontiguousarray(mask, dtype=np.uint8)
    if not mask.any():
        return np.zeros(mask.shape, dtype=np.int32), 0
    count, labels = cv2.connectedComponents(mask, connectivity=connectivity)
    return labels.astype(np.int32), int(count) - 1


def _groups(labels: np.ndarray, count: int) -> List[np.ndarray]:
    """The flat cell indices of each label 1..count, in row-major order.

    Each group is its own array: a slice would keep the whole frame's sort
    alive in every feature made from it, and a continent's catalogue held
    gigabytes of them (one per lake)."""
    flat = labels.ravel()
    order = np.argsort(flat, kind="stable")
    sizes = np.bincount(flat, minlength=count + 1)
    ends = np.cumsum(sizes)
    return [order[ends[k - 1]:ends[k]].copy() for k in range(1, count + 1)]


def _disc(radius: int) -> np.ndarray:
    import cv2
    size = 2 * int(radius) + 1
    return cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (size, size))


def _morph(mask: np.ndarray, operation: str, radius: int) -> np.ndarray:
    """A closing or opening of ``mask`` by a disc, with the frame's edge
    padded so nothing outside it is taken for land or sea."""
    import cv2
    pad = int(radius) + 1
    value = 1 if operation == "close" else 0
    padded = cv2.copyMakeBorder(np.ascontiguousarray(mask, dtype=np.uint8), pad, pad, pad, pad,
                                cv2.BORDER_REPLICATE if operation == "close" else cv2.BORDER_CONSTANT,
                                value=value)
    op = cv2.MORPH_CLOSE if operation == "close" else cv2.MORPH_OPEN
    out = cv2.morphologyEx(padded, op, _disc(radius))
    return out[pad:-pad, pad:-pad].astype(bool)


def _crop(cells: np.ndarray, shape: Tuple[int, int], pad: int = 1):
    """A boolean crop holding ``cells`` with ``pad`` cells round them:
    (mask, row0, col0)."""
    rows, cols = np.divmod(cells, shape[1])
    r0, c0 = max(int(rows.min()) - pad, 0), max(int(cols.min()) - pad, 0)
    r1, c1 = min(int(rows.max()) + pad + 1, shape[0]), min(int(cols.max()) + pad + 1, shape[1])
    mask = np.zeros((r1 - r0, c1 - c0), dtype=bool)
    mask[rows - r0, cols - c0] = True
    return mask, r0, c0


def interior_cell(cells: np.ndarray, shape: Tuple[int, int]) -> Tuple[int, int]:
    """The cell of ``cells`` farthest inside it (its pole of inaccessibility;
    the first such cell in row order), where its name is written."""
    import cv2
    if len(cells) == 1:
        return tuple(int(v) for v in divmod(int(cells[0]), shape[1]))
    mask, r0, c0 = _crop(cells, shape)
    depth = cv2.distanceTransform(mask.astype(np.uint8), cv2.DIST_L2, 5)
    at = int(np.argmax(depth))
    r, c = divmod(at, mask.shape[1])
    return r + r0, c + c0


def _axis(cells: np.ndarray, shape: Tuple[int, int]) -> Tuple[float, float]:
    """Length along the cells' long axis and their mean width across it, in
    cells."""
    rows, cols = np.divmod(cells, shape[1])
    points = np.stack([rows, cols], axis=1).astype(float)
    if len(points) < 3:
        return float(len(points)), 1.0
    centred = points - points.mean(axis=0)
    values, vectors = np.linalg.eigh(centred.T @ centred / len(points))
    t = centred @ vectors[:, int(np.argmax(values))]
    length = float(t.max() - t.min()) + 1.0
    return length, len(points) / max(length, 1.0)


def spine_path(cells: np.ndarray, shape: Tuple[int, int]) -> List[List[float]]:
    """A centreline down the cells' long axis, as [row, col] points
    (world/labels.spine), for writing a name along a range or a valley."""
    from .labels import _smooth_polyline, spine
    rows, cols = np.divmod(cells, shape[1])
    length, _width = _axis(cells, shape)
    line = spine(np.stack([rows, cols], axis=1), nbins=int(np.clip(length / 3.0, 3, 24)))
    line = _smooth_polyline(line, window=3)
    return [[round(float(r), 2), round(float(c), 2)] for r, c in line]


def path_length_cells(path: Sequence[Sequence[float]]) -> float:
    if len(path) < 2:
        return 0.0
    a = np.asarray(path, dtype=float)
    return float(np.hypot(*(a[1:] - a[:-1]).T).sum())


def _feature(kind: str, cells: np.ndarray, shape, *, anchor=None, measure: float,
             **extra) -> Dict[str, Any]:
    """A feature record: its id from its kind and anchor cell, its cells,
    and what it was found by. ``measure`` ranks it within its kind."""
    if anchor is None:
        anchor = interior_cell(cells, shape)
    row, col = int(anchor[0]), int(anchor[1])
    out = {"id": f"{kind.replace('_', '')}-{row}-{col}", "kind": kind,
           "anchor": [row, col], "cells": np.asarray(cells, dtype=np.int64),
           "measure": float(measure), "size_cells": int(len(cells))}
    out.update(extra)
    return out


def _named_size(feature: Mapping[str, Any], level: str) -> bool:
    """Whether a feature is big enough at this level to carry a name."""
    kind = feature["kind"]
    if kind == "peak":
        return feature["prominence_m"] >= PEAK_NAME_M * LEVEL_SCALE.get(level, 1.0)
    if kind == "pass":
        return feature["depth_m"] >= PEAK_NAME_M * LEVEL_SCALE.get(level, 1.0)
    if kind in ("continent", "realm", "region", "sea"):
        return True
    need = NAME_CELLS.get(kind, 1)
    size = feature.get("path_cells") if kind in ("river", "tributary") else feature["size_cells"]
    return float(size or 0) >= need


# ---------------------------------------------------------------------------
# Land: continents, islands, realms, natural regions
# ---------------------------------------------------------------------------

def _landmasses(land: np.ndarray, inside: np.ndarray,
                landmass: Optional[np.ndarray]) -> List[Dict[str, Any]]:
    """Every piece of land in the frame, as an island; the pieces of the
    world's continents become continents when the world's names are read
    (:func:`adopt_world`). Each carries the world landmass most of it is on."""
    labels, count = _components(land & inside, connectivity=4)
    out = []
    for cells in _groups(labels, count):
        feature = _feature("island", cells, land.shape, measure=len(cells))
        if landmass is not None:
            values = np.asarray(landmass).ravel()[cells]
            values = values[values > 0]
            if values.size:
                kinds, counts = np.unique(values, return_counts=True)
                feature["landmass"] = int(kinds[int(np.argmax(counts))])
        out.append(feature)
    return out


def _realms(realm: np.ndarray, land: np.ndarray) -> List[Dict[str, Any]]:
    """Each realm's largest piece of the frame's land (its name is written
    there); a realm's other pieces are part of it, not features of their own."""
    out = []
    shape = land.shape
    for value in np.unique(realm[land & (realm >= 0)]):
        labels, count = _components(land & (realm == value), connectivity=8)
        groups = _groups(labels, count)
        if not groups:
            continue
        whole = np.flatnonzero((land & (realm == value)).ravel())
        biggest = max(groups, key=lambda cells: (len(cells), -int(cells[0])))
        feature = _feature("realm", whole, shape, anchor=interior_cell(biggest, shape),
                           measure=len(whole), realm_index=int(value))
        feature["id"] = f"realm-C{int(value) + 1}"
        out.append(feature)
    return out


def _regions(region: np.ndarray, landform: np.ndarray, land: np.ndarray,
             level_cells: Mapping[str, int]) -> List[Dict[str, Any]]:
    """The world's natural regions on the fine frame, and their sub-regions:
    each piece of one landform big enough to be a place of its own."""
    shape = land.shape
    out = []
    for value in np.unique(region[land & (region >= 0)]):
        inside = land & (region == value)
        whole = np.flatnonzero(inside.ravel())
        labels, count = _components(inside, connectivity=8)
        pieces = _groups(labels, count)
        biggest = max(pieces, key=lambda cells: (len(cells), -int(cells[0])))
        region_id = f"phys_{int(value):04d}"
        feature = _feature("region", whole, shape, anchor=interior_cell(biggest, shape),
                           measure=len(whole), region_index=int(value))
        feature["id"] = region_id
        out.append(feature)
        # Its parts: one landform each, contiguous, not nearly all of it.
        mask, r0, c0 = _crop(whole, shape)
        forms = landform[r0:r0 + mask.shape[0], c0:c0 + mask.shape[1]]
        for form in np.unique(forms[mask]):
            part = mask & (forms == form)
            sub_labels, sub_count = _components(part, connectivity=8)
            for cells in _groups(sub_labels, sub_count):
                if len(cells) < level_cells["subregion"] or len(cells) > 0.8 * len(whole):
                    continue
                rows, cols = np.divmod(cells, mask.shape[1])
                flat = (rows + r0) * shape[1] + cols + c0
                out.append(_feature("subregion", np.sort(flat), shape, measure=len(flat),
                                    parent=region_id, landform=int(form)))
    return out


# ---------------------------------------------------------------------------
# Relief
# ---------------------------------------------------------------------------

def _ranges(landform: np.ndarray, level_cells) -> List[Dict[str, Any]]:
    shape = landform.shape
    labels, count = _components(landform == MOUNTAINS, connectivity=8)
    groups = _groups(labels, count)
    ranges = [cells for cells in groups if len(cells) >= level_cells["range"]]
    out = []
    near = np.zeros(shape, dtype=bool)
    for cells in ranges:
        path = spine_path(cells, shape)
        out.append(_feature("range", cells, shape, measure=len(cells), path=path,
                            path_cells=path_length_cells(path)))
        near.ravel()[cells] = True
    if ranges:
        import cv2
        near = cv2.dilate(near.astype(np.uint8), _disc(SPUR_REACH_CELLS)).astype(bool)
    for cells in groups:
        if not (level_cells["spur"] <= len(cells) < level_cells["range"]) or not ranges:
            continue
        if not near.ravel()[cells].any():
            continue
        path = spine_path(cells, shape)
        out.append(_feature("spur", cells, shape, measure=len(cells), path=path,
                            path_cells=path_length_cells(path)))
    return out


def prominence(elevation: np.ndarray, land: np.ndarray, *, find_m: float,
               window: int = 2) -> Dict[str, np.ndarray]:
    """Peaks and their topographic prominence.

    A peak is a land cell highest in the ``2*window+1`` square round it. Its
    prominence is its height above its key col: the highest ground from
    which no higher way leads to a higher peak. It is measured by flooding
    from the top down in steps (at most 160 of them, never under 20 m): at
    each level the ground above it is split into its connected pieces, and
    a peak whose piece holds a higher peak has met its key col there. The
    answer is good to one step; a continent's highest peak in each landmass
    stands its full height above the sea.

    Returns ``rows``, ``cols``, ``height``, ``prominence``, ``col_m`` and
    ``parent`` (the index of the higher peak it meets at its col, -1 for
    none), for the peaks of at least ``find_m`` prominence, highest first.
    """
    import cv2
    z = np.where(land, elevation, -np.inf).astype(np.float64)
    size = 2 * window + 1
    top = cv2.dilate(np.where(land, elevation, -1e9).astype(np.float32),
                     np.ones((size, size), np.uint8))
    candidates = land & (elevation > 0) & (elevation >= top)
    rows, cols = np.nonzero(candidates)
    heights = z[rows, cols]
    # Highest first; between equal heights, the first in row order.
    order = np.lexsort((rows * z.shape[1] + cols, -heights))
    rows, cols, heights = rows[order], cols[order], heights[order]
    # One peak per summit: candidate cells that touch are one flat top, kept
    # at its first cell (highest, then in row order).
    tops, _count = _components(candidates, connectivity=8)
    _first, keep = np.unique(tops[rows, cols], return_index=True)
    keep = np.sort(keep)
    rows, cols, heights = rows[keep], cols[keep], heights[keep]
    n = len(rows)
    empty = np.zeros(0)
    if n == 0:
        return {"rows": empty.astype(int), "cols": empty.astype(int), "height": empty,
                "prominence": empty, "col_m": empty, "parent": empty.astype(int)}
    highest = float(heights[0])
    step = max(20.0, highest / 160.0)
    col_m = np.full(n, np.nan)
    parent = np.full(n, -1, dtype=np.int64)
    index = np.arange(n)
    level = highest - step
    while level > 0.0 and np.isnan(col_m).any():
        above = (z >= level).astype(np.uint8)
        count, labels = cv2.connectedComponents(above, connectivity=8)
        live = heights >= level
        piece = np.where(live, labels[rows, cols], 0)
        best = np.full(count, n, dtype=np.int64)
        np.minimum.at(best, piece[live], index[live])
        met = live & np.isnan(col_m) & (best[piece] < index)
        col_m[met] = level
        parent[met] = best[piece[met]]
        level -= step
    col_m = np.where(np.isnan(col_m), 0.0, col_m)
    prom = heights - col_m
    kept = prom >= find_m
    return {"rows": rows[kept], "cols": cols[kept], "height": heights[kept],
            "prominence": prom[kept], "col_m": col_m[kept],
            "parent": np.where(parent[kept] >= 0, parent[kept], -1),
            "_all_index": index[kept], "_step": step}


def _peaks_and_passes(elevation, land, landform, level: str, cell_km: float):
    """Peaks of at least the level's prominence, and the pass at each one's
    key col where it lies on high ground."""
    import cv2
    scale = LEVEL_SCALE.get(level, 1.0)
    found = prominence(elevation, land, find_m=PEAK_FIND_M * scale)
    shape = elevation.shape
    peaks = []
    for r, c, h, p in zip(found["rows"], found["cols"], found["height"], found["prominence"]):
        peaks.append(_feature("peak", np.array([int(r) * shape[1] + int(c)]), shape,
                              anchor=(int(r), int(c)), measure=float(p),
                              height_m=round(float(h), 1), prominence_m=round(float(p), 1)))
    # The key col of each peak: where, a step below the col, its piece and
    # its parent's meet. Found per col level, so each level is split once.
    passes = []
    if not len(found["rows"]):
        return peaks, passes
    step = found["_step"]
    z = np.where(land, elevation, -np.inf)
    all_rows = {int(i): (int(r), int(c)) for i, r, c in
                zip(found["_all_index"], found["rows"], found["cols"])}
    by_level: Dict[float, List[int]] = {}
    for k, (col, parent) in enumerate(zip(found["col_m"], found["parent"])):
        # Only a col deep enough below its peak to be named is a pass.
        if parent < 0 or found["prominence"][k] < PEAK_NAME_M * scale:
            continue
        by_level.setdefault(float(col), []).append(k)
    kernel = np.ones((3, 3), np.uint8)
    for col_level in sorted(by_level, reverse=True):
        _count, above = cv2.connectedComponents((z >= col_level + step).astype(np.uint8),
                                                connectivity=8)
        _count, joined, stats, _centres = cv2.connectedComponentsWithStats(
            (z >= col_level).astype(np.uint8), connectivity=8)
        for k in by_level[col_level]:
            r, c = int(found["rows"][k]), int(found["cols"][k])
            x0, y0, width, height = (int(v) for v in stats[joined[r, c], :4])
            window = (slice(y0, y0 + height), slice(x0, x0 + width))
            piece = joined[window] == joined[r, c]
            tops = above[window]
            own = tops == above[r, c]
            pr, pc = all_rows.get(int(found["parent"][k]), (None, None))
            if pr is None or not (y0 <= pr < y0 + height and x0 <= pc < x0 + width):
                # The higher peak it meets is under the find threshold:
                # the highest ground of the joined piece outside its own.
                at = int(np.argmax(np.where(piece & ~own, z[window], -np.inf)))
                pr, pc = divmod(at, width)
                pr, pc = pr + y0, pc + x0
            other = tops == above[pr, pc]
            band = piece & ~own & ~other
            if not band.any():
                continue
            touch = cv2.dilate(own.astype(np.uint8), kernel).astype(bool)
            reach = cv2.distanceTransform((~other).astype(np.uint8), cv2.DIST_L2, 5)
            choice = np.where(band & touch, -reach, -np.inf)
            if not np.isfinite(choice).any():
                continue
            at = int(np.argmax(choice))
            row, col = divmod(at, width)
            row, col = row + y0, col + x0
            if landform[row, col] not in (HILLS, MOUNTAINS, PLATEAU):
                continue
            depth = float(found["height"][k]) - float(elevation[row, col])
            passes.append(_feature("pass", np.array([row * shape[1] + col]), shape,
                                   anchor=(row, col), measure=depth,
                                   height_m=round(float(elevation[row, col]), 1),
                                   depth_m=round(depth, 1),
                                   peaks=[f"peak-{r}-{c}", f"peak-{pr}-{pc}"]))
    # Two peaks can share a col: keep one pass per cell.
    unique = {}
    for feature in passes:
        if feature["id"] not in unique or feature["measure"] > unique[feature["id"]]["measure"]:
            unique[feature["id"]] = feature
    return peaks, list(unique.values())


def _valleys(elevation, land, landform, level_cells, cell_km: float) -> List[Dict[str, Any]]:
    """Valley floors in the uplands: ground well below the mean of the ground
    round it. A deep, narrow one is a gorge."""
    import cv2
    shape = elevation.shape
    size = 2 * VALLEY_RADIUS + 1
    ground = np.where(land, elevation, 0.0).astype(np.float32)
    weight = land.astype(np.float32)
    mean = cv2.blur(ground, (size, size)) / np.maximum(cv2.blur(weight, (size, size)), 1e-6)
    high = cv2.dilate(ground, np.ones((size, size), np.uint8))
    low = -cv2.dilate(-np.where(land, ground, 1e6).astype(np.float32), np.ones((size, size), np.uint8))
    relief = np.maximum(high - low, 0.0)
    deficit = mean - ground
    upland = np.isin(landform, (HILLS, MOUNTAINS, PLATEAU))
    floor = land & upland & (deficit >= np.maximum(VALLEY_DEPTH_M, 0.25 * relief))
    labels, count = _components(floor, connectivity=8)
    out = []
    for cells in _groups(labels, count):
        if len(cells) < min(level_cells["valley"], level_cells["gorge"]):
            continue
        length, width = _axis(cells, shape)
        if length < 2.5 * width:
            continue
        depth = float(np.mean(deficit.ravel()[cells]))
        kind = "gorge" if depth >= GORGE_DEPTH_M and width * cell_km <= GORGE_WIDTH_KM else "valley"
        if len(cells) < level_cells[kind]:
            continue
        path = spine_path(cells, shape)
        out.append(_feature(kind, cells, shape, measure=len(cells), path=path,
                            path_cells=path_length_cells(path), depth_m=round(depth, 1),
                            width_cells=round(width, 2)))
    return out


def _plateaus(landform, level_cells) -> List[Dict[str, Any]]:
    labels, count = _components(landform == PLATEAU, connectivity=8)
    return [_feature("plateau", cells, landform.shape, measure=len(cells))
            for cells in _groups(labels, count) if len(cells) >= level_cells["plateau"]]


# ---------------------------------------------------------------------------
# Cover
# ---------------------------------------------------------------------------

def _cover(biome, land, elevation, level_cells, sand=None) -> List[Dict[str, Any]]:
    shape = land.shape
    out = []
    upland = elevation >= MOOR_FLOOR_M
    open_ground = np.isin(biome, OPEN_BIOMES)
    bog = biome == 24
    classes = [
        ("forest", np.isin(biome, FOREST_BIOMES), {}),
        ("desert", np.isin(biome, DESERT_BIOMES), {}),
        ("dune_sea", np.isin(biome, DUNE_BIOMES)
         | (np.isin(biome, DESERT_BIOMES) & (sand >= DUNE_SAND_M) if sand is not None else False),
         {}),
        ("moor", (open_ground | bog) & upland, {}),
        ("heath", open_ground & ~upland, {}),
    ]
    for kind, mask, extra in classes:
        labels, count = _components(land & mask, connectivity=8)
        for cells in _groups(labels, count):
            if len(cells) >= level_cells[kind]:
                out.append(_feature(kind, cells, shape, measure=len(cells), **extra))
    wet = np.isin(biome, tuple(MARSH_BIOMES)) & ~(bog & upland)
    labels, count = _components(land & wet, connectivity=8)
    for cells in _groups(labels, count):
        if len(cells) < level_cells["marsh"]:
            continue
        values, counts = np.unique(biome.ravel()[cells], return_counts=True)
        dominant = int(values[int(np.argmax(counts))])
        out.append(_feature("marsh", cells, shape, measure=len(cells),
                            wetland=MARSH_BIOMES.get(dominant, "marsh")))
    return out


# ---------------------------------------------------------------------------
# Coasts
# ---------------------------------------------------------------------------

def _enclosed_water(land, inside, radius: int):
    """Sea a closing of the land by ``radius`` takes in, as components, each
    with how many mouths it has: separate stretches of its edge where it
    meets the open sea (the rest). A bay has one; a strait or a sound, the
    water between two shores, has one at each end, even where the sea joins
    round the island beyond them."""
    import cv2
    sea = ~land & inside
    closed = _morph(land, "close", radius)
    # The open sea is what the closing leaves that still reaches the frame's
    # edge (or the edge of what the continent holds), and the largest piece:
    # a bay wider than the closing keeps its belly as a piece of its own,
    # which is part of the bay.
    open_labels, open_count = _components(sea & ~closed, connectivity=4)
    outer = np.zeros(open_count + 1, dtype=bool)
    edge = ~inside | np.pad(np.zeros((land.shape[0] - 2, land.shape[1] - 2), dtype=bool), 1,
                            constant_values=True)
    near_edge = cv2.dilate(edge.astype(np.uint8), np.ones((3, 3), np.uint8)).astype(bool)
    outer[np.unique(open_labels[near_edge])] = True
    if open_count:
        sizes = np.bincount(open_labels.ravel(), minlength=open_count + 1)
        sizes[0] = 0
        outer[int(np.argmax(sizes))] = True
    outer[0] = False
    open_sea = outer[open_labels]
    enclosed = sea & ~open_sea
    labels, count = _components(enclosed, connectivity=8)
    out = []
    kernel = np.ones((3, 3), np.uint8)
    for cells in _groups(labels, count):
        mask, r0, c0 = _crop(cells, land.shape, pad=2)
        grown = cv2.dilate(mask.astype(np.uint8), kernel).astype(bool)
        contact = grown & ~mask & open_sea[r0:r0 + mask.shape[0], c0:c0 + mask.shape[1]]
        _labels, mouths = _components(contact, connectivity=8)
        out.append((cells, mouths))
    return out


def _coasts(land, inside, level_cells) -> List[Dict[str, Any]]:
    import cv2
    shape = land.shape
    out = []
    for cells, seas in _enclosed_water(land, inside, BAY_RADIUS):
        if seas >= 2:
            length, width = _axis(cells, shape)
            kind = "sound" if width >= SOUND_WIDTH_CELLS else "strait"
            if len(cells) >= level_cells[kind]:
                path = spine_path(cells, shape) if len(cells) >= 6 else []
                out.append(_feature(kind, cells, shape, measure=len(cells), path=path,
                                    path_cells=path_length_cells(path), width_cells=round(width, 2)))
        elif len(cells) >= level_cells["bay"] and len(cells) > COVE_MAX_CELLS:
            out.append(_feature("bay", cells, shape, measure=len(cells)))
    for cells, seas in _enclosed_water(land, inside, COVE_RADIUS):
        if seas == 1 and level_cells["cove"] <= len(cells) <= COVE_MAX_CELLS:
            out.append(_feature("cove", cells, shape, measure=len(cells)))
    # Capes and peninsulas: land an opening takes away, still joined to the
    # land it keeps (an islet the opening takes whole is an island).
    opened = _morph(land, "open", CAPE_RADIUS)
    beyond = cv2.distanceTransform((~opened).astype(np.uint8), cv2.DIST_L2, 5)
    kept_near = cv2.dilate(opened.astype(np.uint8), np.ones((3, 3), np.uint8)).astype(bool)
    labels, count = _components(land & ~opened & inside, connectivity=8)
    for cells in _groups(labels, count):
        if len(cells) < level_cells["cape"] or not kept_near.ravel()[cells].any():
            continue
        kind = "peninsula" if len(cells) >= level_cells["peninsula"] else "cape"
        # A cape is named at its tip; a peninsula inside its own ground.
        tip = int(cells[int(np.argmax(beyond.ravel()[cells]))])
        anchor = divmod(tip, shape[1]) if kind == "cape" else None
        out.append(_feature(kind, cells, shape, anchor=anchor, measure=len(cells),
                            tip=list(divmod(tip, shape[1]))))
    return out


# ---------------------------------------------------------------------------
# Water (phase C4's fields)
# ---------------------------------------------------------------------------

_NEIGHBOURS = ((-1, -1), (-1, 0), (-1, 1), (0, -1), (0, 1), (1, -1), (1, 0), (1, 1))


def _downstream(river: np.ndarray, drainage: np.ndarray,
                direction: Optional[np.ndarray] = None) -> np.ndarray:
    """Each river cell's next river cell downstream (-1 at a mouth): where
    its water goes (``direction``, phase C4's ``flow_direction``, a move in
    ``_NEIGHBOURS`` order), or without it the neighbour on the river with
    the most upstream area above its own."""
    h, w = river.shape
    if direction is not None:
        code = np.asarray(direction, dtype=np.int64)
        rows, cols = np.indices((h, w))
        dy = np.array([d[0] for d in _NEIGHBOURS] + [0])[code]
        dx = np.array([d[1] for d in _NEIGHBOURS] + [0])[code]
        tr, tc = rows + dy, cols + dx
        on = (code >= 0) & (tr >= 0) & (tr < h) & (tc >= 0) & (tc < w)
        target = np.where(on, tr * w + tc, 0)
        return np.where(river & on & river.ravel()[target], target, -1)
    best = np.where(river, drainage, -np.inf).astype(np.float64)
    target = np.full((h, w), -1, dtype=np.int64)
    flat = np.arange(h * w).reshape(h, w)
    padded = np.pad(np.where(river, drainage, -np.inf), 1, constant_values=-np.inf)
    padded_index = np.pad(flat, 1, constant_values=-1)
    for dr, dc in _NEIGHBOURS:
        value = padded[1 + dr:1 + dr + h, 1 + dc:1 + dc + w]
        index = padded_index[1 + dr:1 + dr + h, 1 + dc:1 + dc + w]
        better = river & (value > best)
        best = np.where(better, value, best)
        target = np.where(better, index, target)
    return target


def _rivers(fields, level_cells, cell_km: float) -> List[Dict[str, Any]]:
    """Main stems from each mouth and their tributaries, each a run of
    river cells: up from the mouth along the larger branch at every
    confluence; every other branch starts a tributary of its own."""
    river = np.asarray(fields["is_river"], dtype=bool) & np.asarray(fields["land"], dtype=bool)
    lake = np.asarray(fields.get("lake", np.zeros_like(river)), dtype=bool)
    river &= ~lake
    drainage = np.asarray(fields["drainage_km2"], dtype=np.float64)
    discharge = np.asarray(fields.get("discharge_mean_m3s", np.zeros_like(drainage)), dtype=np.float64)
    shape = river.shape
    down = _downstream(river, drainage, fields.get("flow_direction")).ravel()
    cells = np.flatnonzero(river.ravel())
    upstream: Dict[int, List[int]] = {}
    for cell in cells.tolist():
        target = int(down[cell])
        if target >= 0:
            upstream.setdefault(target, []).append(cell)
    flat_drainage = drainage.ravel()
    for target in upstream:
        upstream[target].sort(key=lambda c: (-flat_drainage[c], c))
    mouths = [int(c) for c in cells.tolist() if down[c] < 0]
    mouths.sort(key=lambda c: (-flat_drainage[c], c))
    from collections import deque
    out = []
    work = deque((mouth, 0, None) for mouth in mouths)
    while work:
        start, order, parent = work.popleft()
        run = [start]
        branches = []
        at = start
        while upstream.get(at):
            ups = upstream[at]
            branches.extend((c, at) for c in ups[1:])
            at = ups[0]
            run.append(at)
        run.reverse()  # source to mouth
        kind = "river" if order == 0 else "tributary"
        rows, cols = np.divmod(np.asarray(run), shape[1])
        path = [[float(r), float(c)] for r, c in zip(rows, cols)]
        length_cells = path_length_cells(path)
        feature_id = None
        if length_cells >= level_cells[kind]:
            mouth = run[-1]
            anchor = divmod(run[len(run) // 2], shape[1])
            feature = _feature(kind, np.asarray(run), shape, anchor=anchor,
                               measure=float(flat_drainage[mouth]), path=path,
                               path_cells=length_cells, order=order,
                               mouth=list(divmod(mouth, shape[1])),
                               source=list(divmod(run[0], shape[1])),
                               discharge_m3s=round(float(discharge.ravel()[mouth]), 2),
                               basin_km2=round(float(flat_drainage[mouth]), 1),
                               length_km=round(length_cells * cell_km, 1))
            feature["id"] = f"{kind}-{feature['mouth'][0]}-{feature['mouth'][1]}"
            if parent:
                feature["parent"] = parent
            out.append(feature)
            feature_id = feature["id"]
        for cell, _joins in branches:
            work.append((cell, order + 1, feature_id or parent))
    return out


def _lakes(fields, level_cells) -> List[Dict[str, Any]]:
    """Each lake: its water, one lake to an id where phase C4 gives them
    (``lake_id``: the world's own for its lakes, so they keep their names;
    a fine hollow's its own), so two lakes that touch stay two."""
    lake = np.asarray(fields["lake"], dtype=bool)
    ids = fields.get("lake_id")
    out = []
    if ids is None:
        labels, count = _components(lake, connectivity=4)
        for cells in _groups(labels, count):
            if len(cells) >= level_cells["lake"]:
                out.append(_feature("lake", cells, lake.shape, measure=len(cells)))
        return out
    ids = np.where(lake, np.asarray(ids, dtype=np.int64), -1)
    # Each body of water once, then each lake of it within its own box: the
    # whole frame read once per lake took half a minute on a continent.
    width = lake.shape[1]
    found = []
    labels, count = _components(ids >= 0, connectivity=4)
    for body in _groups(labels, count):
        held = ids.ravel()[body]
        for lake_id in np.unique(held).tolist():
            mine = body[held == lake_id]
            if len(mine) == len(body):
                parts = [mine]
            else:
                rows, cols = np.divmod(mine, width)
                r0, c0 = int(rows.min()), int(cols.min())
                box = np.zeros((int(rows.max()) - r0 + 1, int(cols.max()) - c0 + 1), dtype=bool)
                box[rows - r0, cols - c0] = True
                local, pieces = _components(box, connectivity=4)
                parts = []
                for cells in _groups(local, pieces):
                    r, c = np.divmod(cells, box.shape[1])
                    parts.append((r + r0) * width + (c + c0))
            for cells in parts:
                if len(cells) >= level_cells["lake"]:
                    found.append((int(lake_id), int(cells[0]), cells))
    # In the order a frame-wide pass per lake gave: by lake, then by where
    # each piece first appears.
    for lake_id, _first, cells in sorted(found, key=lambda row: row[:2]):
        out.append(_feature("lake", cells, lake.shape, measure=len(cells), lake_id=lake_id))
    return out


# ---------------------------------------------------------------------------
# Everything
# ---------------------------------------------------------------------------

def level_cells(level: str = "standard") -> Dict[str, int]:
    """The find threshold of each kind at a level, in its own cells: the
    same counts at every level, so a finer level finds smaller things."""
    return dict(FIND_CELLS)


def extract(fields: Mapping[str, np.ndarray], cell_km: float, *, level: str = "standard",
            inside: Optional[np.ndarray] = None, hydrology: bool = False) -> List[Dict[str, Any]]:
    """Every feature of a sheet of fine fields (``SHEET_FIELDS`` and the
    world-detail ones), ranked within its kind. ``inside`` is the part of
    the frame the continent holds (the rest is open sea read from the
    world); ``hydrology`` says the sheet carries the continent's own water.
    """
    land = np.asarray(fields["land"], dtype=bool)
    shape = land.shape
    inside = np.ones(shape, dtype=bool) if inside is None else np.asarray(inside, dtype=bool)
    land = land & inside
    elevation = np.asarray(fields["elevation"], dtype=np.float64)
    landform = np.asarray(fields.get("landform", np.full(shape, -1)), dtype=np.int16)
    landform = np.where(land, landform, -1)
    cells_needed = level_cells(level)
    features: List[Dict[str, Any]] = []
    features += _landmasses(land, inside, fields.get("landmass_id"))
    if "realm" in fields:
        features += _realms(np.asarray(fields["realm"]), land)
    if "physiographic_region" in fields:
        features += _regions(np.asarray(fields["physiographic_region"]), landform, land,
                             cells_needed)
    features += _ranges(landform, cells_needed)
    peaks, passes = _peaks_and_passes(elevation, land, landform, level, cell_km)
    features += peaks + passes
    features += _valleys(elevation, land, landform, cells_needed, cell_km)
    features += _plateaus(landform, cells_needed)
    if "biome_id" in fields:
        sand = fields.get("dune_sand_thickness_m")
        features += _cover(np.asarray(fields["biome_id"]), land, elevation, cells_needed,
                           None if sand is None else np.asarray(sand))
    features += _coasts(land, inside, cells_needed)
    if hydrology:
        features += _rivers(fields, cells_needed, cell_km)
        features += _lakes(fields, cells_needed)
    _attach(features, shape)
    rank(features)
    land_km2 = float(land.sum()) * cell_km * cell_km
    cap = {kind: max(NAME_FLOOR, int(land_km2 / per * 4 ** LEVEL_ORDER.index(level)))
           for kind, per in AREA_PER_NAME_KM2.items()}
    for feature in features:
        feature["nameable"] = (_named_size(feature, level)
                               and feature["rank"] <= cap.get(feature["kind"], 1 << 30))
    return features


def _attach(features: List[Dict[str, Any]], shape) -> None:
    """Each feature's natural region, and each spur's, peak's and pass's
    range, by the cell it is anchored at."""
    region_at = np.full(shape[0] * shape[1], -1, dtype=np.int64)
    range_at = np.full(shape[0] * shape[1], -1, dtype=np.int64)
    regions = [f for f in features if f["kind"] == "region"]
    ranges = [f for f in features if f["kind"] == "range"]
    for index, feature in enumerate(regions):
        region_at[feature["cells"]] = index
    for index, feature in enumerate(ranges):
        range_at[feature["cells"]] = index
    for feature in features:
        if feature["kind"] in ("continent", "island", "realm", "region"):
            continue
        at = feature["anchor"][0] * shape[1] + feature["anchor"][1]
        if feature["kind"] != "subregion" and region_at[at] >= 0:
            feature.setdefault("region", regions[region_at[at]]["id"])
        if feature["kind"] in ("peak", "pass", "valley", "gorge") and range_at[at] >= 0:
            feature.setdefault("range", ranges[range_at[at]]["id"])


def rank(features: List[Dict[str, Any]]) -> None:
    """Each feature's rank within its kind: 1 for the largest (by its
    measure), ties by id."""
    by_kind: Dict[str, List[Dict[str, Any]]] = {}
    for feature in features:
        by_kind.setdefault(feature["kind"], []).append(feature)
    for group in by_kind.values():
        group.sort(key=lambda f: (-f["measure"], f["id"]))
        for index, feature in enumerate(group, 1):
            feature["rank"] = index


# ---------------------------------------------------------------------------
# The world's own features on the frame
# ---------------------------------------------------------------------------

_COORD = re.compile(r"([0-9.]+)\s*°\s*([NS])\s+([0-9.]+)\s*°\s*([EW])")


def parse_coordinate(text: Any) -> Optional[Tuple[float, float]]:
    """(lat, lon) from the summary's "17.5°S 94.5°E"."""
    match = _COORD.search(str(text or ""))
    if not match:
        return None
    lat = float(match.group(1)) * (-1 if match.group(2) == "S" else 1)
    lon = float(match.group(3)) * (-1 if match.group(4) == "W" else 1)
    return lat, lon


def frame_cell(frame, lat: float, lon: float) -> Optional[Tuple[int, int]]:
    """The frame cell holding a point, or None off the frame."""
    x, y = frame.forward_km(np.array([lat]), np.array([lon]))
    x, y = float(x[0]), float(y[0])
    if not (math.isfinite(x) and math.isfinite(y)):
        return None
    col = int(math.floor((x - frame.x_min_km) / frame.cell_km))
    row = int(math.floor((frame.y_max_km - y) / frame.cell_km))
    if 0 <= row < frame.h and 0 <= col < frame.w:
        return row, col
    return None


def world_cell_point(grid_h: int, grid_w: int, row: float, col: float) -> Tuple[float, float]:
    """Latitude and longitude of a world cell's centre."""
    return 90.0 - (float(row) + 0.5) * 180.0 / grid_h, -180.0 + (float(col) + 0.5) * 360.0 / grid_w


def _nearest_feature(features, kinds, cell, shape, reach_cells: float):
    """The feature of ``kinds`` holding ``cell``, else the one anchored
    nearest it within ``reach_cells``."""
    flat = cell[0] * shape[1] + cell[1]
    best, best_distance = None, None
    for feature in features:
        if feature["kind"] not in kinds:
            continue
        if holds(feature, flat):
            return feature
        distance = math.hypot(feature["anchor"][0] - cell[0], feature["anchor"][1] - cell[1])
        if distance <= reach_cells and (best_distance is None or distance < best_distance):
            best, best_distance = feature, distance
    return best


def holds(feature, flat: int) -> bool:
    """Whether a feature's ground holds the flat cell index ``flat``."""
    cells = feature.get("_sorted")
    if cells is None:
        cells = feature["cells"]
        if len(cells) > 1 and np.any(cells[1:] < cells[:-1]):
            cells = np.sort(cells)
        feature["_sorted"] = cells
    at = int(np.searchsorted(cells, flat))
    return at < len(cells) and int(cells[at]) == int(flat)


def adopt_world(features: List[Dict[str, Any]], frame, world: Mapping[str, Any],
                factor: int) -> None:
    """Give the features that are the world's own its ids and names.

    ``world`` holds the saved summary's ``names`` and rows, the
    physiography report and the world grid's shape. Natural regions already
    carry the world's ids. A world range is the fine mountain ground holding
    its summit; where one stretch of mountains holds several world ranges'
    summits, it is shared among them by nearest summit. Deserts hold their
    centroid, rivers their mouth, lakes and seas their site.
    """
    names = world.get("names") or {}
    shape = (frame.h, frame.w)
    grid_h, grid_w = world["grid_shape"]
    reach = 1.5 * factor
    regions = {str(row.get("id")): row for row in (world.get("physiography") or {}).get("regions") or []}
    for feature in features:
        if feature["kind"] == "region":
            row = regions.get(feature["id"]) or {}
            if row.get("name"):
                feature["world"] = {"id": feature["id"], "name": row["name"], "bucket": "physiography"}
            feature["naming_kind"] = row.get("naming_kind") or "continent"
            feature["character"] = row.get("character")
        if feature["kind"] == "realm":
            key = f"C{feature['realm_index'] + 1}"
            name = (names.get("realms") or {}).get(key)
            if name:
                feature["world"] = {"id": key, "name": name, "bucket": "realms"}
    # A sub-region is named in the vocabulary its landform takes in its
    # region's character, as the world names its regions.
    from .physiography import DEFAULT_NAMING_KIND, LANDFORMS, NAMING_KINDS
    characters = {f["id"]: f.get("character") for f in features if f["kind"] == "region"}
    for feature in features:
        if feature["kind"] == "subregion":
            form = LANDFORMS[feature["landform"]] if 0 <= feature["landform"] < len(LANDFORMS) else None
            feature["naming_kind"] = NAMING_KINDS.get((form, characters.get(feature["parent"])),
                                                      DEFAULT_NAMING_KIND)
    # Continents: the largest piece of each world continent in the frame.
    continents = {}
    labels = world.get("landmass_labels") or {}
    for feature in features:
        if feature["kind"] != "island" or "landmass" not in feature:
            continue
        number = labels.get(feature["landmass"])
        if number is None:
            continue
        key = f"L{number}"
        if key in (names.get("continents") or {}):
            held = continents.get(key)
            if held is None or feature["measure"] > held["measure"]:
                continents[key] = feature
    for key, feature in continents.items():
        feature["kind"] = "continent"
        feature["id"] = key
        feature["world"] = {"id": key, "name": names["continents"][key], "bucket": "continents"}
    # Ranges, shared by nearest summit.
    summits = []
    for index, row in enumerate(world.get("mountain_ranges") or [], 1):
        summit = row.get("summit") or {}
        key = f"M{row.get('rank', index)}"
        if key not in (names.get("ranges") or {}) or summit.get("row") is None:
            continue
        cell = frame_cell(frame, *world_cell_point(grid_h, grid_w, summit["row"], summit["col"]))
        if cell is not None:
            summits.append((key, cell, float(row.get("area_km2") or 0.0)))
    claimed = _share_ranges(features, [(k, c) for k, c, _a in summits], names, shape, reach)
    if world.get("landform") is not None:
        _upland_ranges(features, [s for s in summits if s[0] not in claimed], names,
                       np.asarray(world["landform"]), frame.cell_km)
    # Deserts by their centroid.
    for index, row in enumerate(world.get("deserts") or [], 1):
        key = f"D{row.get('rank', index)}"
        name = (names.get("deserts") or {}).get(key)
        point = parse_coordinate(row.get("centroid"))
        cell = frame_cell(frame, *point) if point and name else None
        if cell is None:
            continue
        found = _nearest_feature(features, ("desert", "dune_sea"), cell, shape, reach)
        if found is not None and "world" not in found:
            found["world"] = {"id": key, "name": name, "bucket": "deserts"}
    # Seas round the continent: a point feature at the world's site.
    for bucket, sites, prefix in (("oceans", "ocean_sites", "O"), ("waters", "water_sites", "W")):
        for index, site in enumerate(names.get(sites) or [], 1):
            key = f"{prefix}{index}"
            name = (names.get(bucket) or {}).get(key) or site.get("name")
            if not name or site.get("row") is None:
                continue
            cell = frame_cell(frame, *world_cell_point(grid_h, grid_w, site["row"], site["col"]))
            if cell is None or not world["inside"][cell] or world["land"][cell]:
                continue
            found = _nearest_feature(features, ("bay", "strait", "sound"), cell, shape, 0)
            if found is not None and "world" not in found:
                found["world"] = {"id": key, "name": name, "bucket": bucket}
                continue
            flat = np.array([cell[0] * shape[1] + cell[1]])
            sea = _feature("sea", flat, shape, anchor=cell, measure=float(site.get("area_km2") or 0.0),
                           sea_kind=site.get("kind") or ("ocean" if prefix == "O" else "sea"))
            sea["id"] = key
            sea["world"] = {"id": key, "name": name, "bucket": bucket}
            features.append(sea)
    # Rivers by their mouth, lakes by their site.
    for index, row in enumerate(world.get("rivers") or [], 1):
        key = f"R{row.get('rank', index)}"
        name = (names.get("rivers") or {}).get(key)
        point = parse_coordinate(row.get("mouth"))
        cell = frame_cell(frame, *point) if point and name else None
        if cell is None:
            continue
        best = None
        for feature in features:
            if feature["kind"] != "river" or "world" in feature:
                continue
            distance = math.hypot(feature["mouth"][0] - cell[0], feature["mouth"][1] - cell[1])
            if distance <= reach and (best is None or distance < best[0]):
                best = (distance, feature)
        if best is not None:
            best[1]["world"] = {"id": key, "name": name, "bucket": "rivers"}
    # A lake the continent's water holds at the world's level carries the
    # world's lake id: the site's lake is its largest piece on the frame.
    world_lakes = world.get("lake_ids")
    by_lake: Dict[int, Dict[str, Any]] = {}
    for feature in features:
        if feature["kind"] == "lake" and feature.get("lake_id") is not None:
            held = by_lake.get(feature["lake_id"])
            if held is None or feature["measure"] > held["measure"]:
                by_lake[feature["lake_id"]] = feature
    for index, site in enumerate(names.get("lake_sites") or [], 1):
        key = f"K{index}"
        name = (names.get("lakes") or {}).get(key) or site.get("name")
        if not name or site.get("row") is None:
            continue
        found = None
        if world_lakes is not None:
            r, c = int(site["row"]), int(site["col"])
            if 0 <= r < world_lakes.shape[0] and 0 <= c < world_lakes.shape[1]:
                found = by_lake.get(int(world_lakes[r, c]))
        if found is None:
            cell = frame_cell(frame, *world_cell_point(grid_h, grid_w, site["row"], site["col"]))
            found = _nearest_feature(features, ("lake",), cell, shape, reach) if cell else None
        if found is not None and "world" not in found:
            found["world"] = {"id": key, "name": name, "bucket": "lakes"}
    # Named coastal landforms (world/geosites.py) keep their names on the
    # fine cape, sound, bay or cove nearest them.
    coastal = {"Headland": ("cape", "peninsula"), "Sound": ("sound", "strait", "bay"),
               "Fjord": ("bay", "cove", "sound"), "Drowned valley": ("bay", "cove"),
               "Estuary": ("bay", "cove"), "Isthmus": ()}
    for site in world.get("coastal_sites") or []:
        kinds = coastal.get(str(site.get("kind") or ""), ())
        cell = frame_cell(frame, float(site["lat"]), float(site["lon"])) if kinds else None
        found = _nearest_feature(features, kinds, cell, shape, reach) if cell else None
        if found is not None and "world" not in found:
            found["world"] = {"id": str(site.get("id")), "name": site["name"], "bucket": "geosites"}
    for feature in features:
        if "world" in feature:
            feature["nameable"] = True
    rank(features)


def _upland_ranges(features, summits, names, landform: np.ndarray, cell_km: float) -> None:
    """A world range whose summit lies on no fine stretch of mountains (its
    ground is hills at this detail) is the upland round its summit: the
    hills and mountains joined to it, out to the radius of the world
    range's own area."""
    shape = landform.shape
    upland, _count = _components(np.isin(landform, (HILLS, MOUNTAINS)), connectivity=8)
    rows, cols = np.indices(shape)
    for key, (r, c), area_km2 in summits:
        piece = upland[r, c]
        if piece == 0:
            continue
        radius = max(3.0, math.sqrt(max(area_km2, 0.0) / math.pi) / cell_km)
        mask = (upland == piece) & ((rows - r) ** 2 + (cols - c) ** 2 <= radius * radius)
        cells = np.flatnonzero(mask.ravel())
        if len(cells) < 3:
            continue
        path = spine_path(cells, shape)
        feature = _feature("range", cells, shape, measure=len(cells), path=path,
                           path_cells=path_length_cells(path))
        feature["world"] = {"id": key, "name": names["ranges"][key], "bucket": "ranges"}
        features.append(feature)


def _share_ranges(features, summits, names, shape, reach) -> set:
    """Give each world range the fine range holding its summit; a stretch of
    mountains holding several summits is split among them, cell by cell, by
    nearest summit. Returns the world ranges given one."""
    ranges = [f for f in features if f["kind"] == "range"]
    claims: Dict[int, List[Tuple[str, Tuple[int, int]]]] = {}
    for key, cell in summits:
        found = _nearest_feature(ranges, ("range",), cell, shape, reach)
        if found is not None:
            claims.setdefault(id(found), []).append((key, cell))
    for feature in list(ranges):
        held = claims.get(id(feature))
        if not held:
            continue
        held.sort(key=lambda pair: int(pair[0][1:]))
        if len(held) == 1:
            key, _cell = held[0]
            feature["world"] = {"id": key, "name": names["ranges"][key], "bucket": "ranges"}
            continue
        rows, cols = np.divmod(feature["cells"], shape[1])
        centres = np.asarray([cell for _key, cell in held], dtype=float)
        distance = (rows[:, None] - centres[None, :, 0]) ** 2 + (cols[:, None] - centres[None, :, 1]) ** 2
        owner = np.argmin(distance, axis=1)
        features.remove(feature)
        for index, (key, cell) in enumerate(held):
            part = feature["cells"][owner == index]
            if not len(part):
                continue
            path = spine_path(part, shape)
            piece = _feature("range", part, shape, measure=len(part), path=path,
                             path_cells=path_length_cells(path))
            piece["world"] = {"id": key, "name": names["ranges"][key], "bucket": "ranges"}
            features.append(piece)
    return {key for held in claims.values() for key, _cell in held}


# ---------------------------------------------------------------------------
# A generated continent's sheet
# ---------------------------------------------------------------------------

def hydrology_stored(record: Optional[Mapping[str, Any]] = None) -> bool:
    """Whether a continent's tiles carry their own water (phase C4): every
    tile of its record routed by the current rules. Without a record,
    whether continent tiles keep water at all."""
    from .continent_generation import LEVEL, stored_fields
    from .continent_hydrology import WATER_ALGORITHM
    stored = stored_fields()
    if not all(name in stored for name in ("is_river", "lake", "drainage_km2")):
        return False
    if record is None:
        return True
    tiles = ((record.get("levels") or {}).get(LEVEL) or {}).get("tiles") or []
    return bool(tiles) and all(t.get("water_digest") and t.get("water_algorithm") == WATER_ALGORITHM
                               for t in tiles)


#: The surface and life a continent's tiles keep (phase C5) of the fields
#: the sheet reads at world detail before it.
SURFACE_FIELDS = ("biome_id", "canopy", "farming_potential")


def surface_stored() -> bool:
    """Whether continent tiles carry their own biomes (phase C5): the
    biome, canopy and farming the sheet reads are then the continent's."""
    from .continent_generation import stored_fields
    return all(name in stored_fields() for name in SURFACE_FIELDS)


def load_sheet(world_dir: str, number: int, level: str = "standard", *,
               settled: bool = True) -> Dict[str, Any]:
    """A generated continent's fields on its frame (``fields``), the frame
    and its level's description, which part of it the continent holds
    (``inside``) and whether its water is its own (``hydrology``). With
    ``settled``, the realm is each fine cell's own once its borders are laid
    on the fine ground (world/continent_peoples.py), not its world cell's.

    Raises :class:`ContinentNotGenerated` when no tile is built.
    """
    from . import continents as cn
    from .continent_generation import generated_fields, stored_fields
    if level != "standard":
        raise ValueError("Only the Standard level of a continent map is built so far")
    record = cn.continent_record(world_dir, number)
    if record.get("status") not in ("generated", "partial"):
        raise ContinentNotGenerated("Generate this continent's map first")
    analysis = cn.analyse(world_dir)
    continent = cn._find(analysis, number)
    cf = continent["frames"][level]
    hydrology = hydrology_stored(record)
    names = list(SHEET_FIELDS) + list(WORLD_DETAIL_FIELDS)
    if hydrology:
        names += list(HYDROLOGY_FIELDS) + [n for n in OPTIONAL_HYDROLOGY_FIELDS if n in stored_fields()]
    with np.load(os.path.join(world_dir, "world_data.npz"), allow_pickle=False) as data:
        if "dune_sand_thickness_m" in data.files:
            names.append("dune_sand_thickness_m")
    fields = generated_fields(world_dir, number, dict.fromkeys(names))
    inside = cf.inside()
    # Cells no tile stores read the world: only the listed tiles' cores are
    # the continent's own ground.
    built = np.zeros(cf.frame.shape, dtype=bool)
    for tile in cf.tiles:
        r0, r1, c0, c1 = tile["core"]
        built[r0:r1, c0:c1] = True
    if hydrology:
        # The world's rivers read cell by cell there would be staircases, and
        # its flow codes are not the frame's.
        fields["is_river"] = np.asarray(fields["is_river"], dtype=bool) & built
        if "flow_direction" in fields:
            fields["flow_direction"] = np.where(built, fields["flow_direction"], -1)
    if settled:
        from .continent_peoples import labels as settled_labels
        divisions = settled_labels(world_dir, number, record)
        if divisions is not None and np.shape(divisions["realm"]) == cf.frame.shape:
            fields["realm"] = divisions["realm"]
    return {"fields": fields, "frame": cf.frame, "cf": cf, "level": level,
            "inside": inside & built, "hydrology": hydrology, "record": record,
            "analysis": analysis, "continent": continent}


# ---------------------------------------------------------------------------
# A feature's data
# ---------------------------------------------------------------------------

def _shares(values: np.ndarray, names: Mapping[int, str], top: int = 4) -> List[Dict[str, Any]]:
    values = np.asarray(values)
    if not values.size:
        return []
    kinds, counts = np.unique(values, return_counts=True)
    order = np.lexsort((kinds, -counts))
    out = []
    for at in order[:top]:
        label = names.get(int(kinds[at]))
        if label is None:
            continue
        out.append({"id": int(kinds[at]), "name": label,
                    "share": round(float(counts[at]) / values.size, 3)})
    return out


def _stat(values: np.ndarray, digits: int = 1) -> Optional[Dict[str, float]]:
    values = np.asarray(values, dtype=np.float64)
    values = values[np.isfinite(values)]
    if not values.size:
        return None
    return {"min": round(float(values.min()), digits), "mean": round(float(values.mean()), digits),
            "max": round(float(values.max()), digits)}


def measure(feature: Mapping[str, Any], fields: Mapping[str, np.ndarray], cell_km: float, *,
            hydrology: bool, realm_names: Mapping[int, str],
            fine: Iterable[str] = ()) -> Dict[str, Any]:
    """A feature's data from the fine fields: height, length, area,
    discharge, climate, biome and realm. ``fine`` names the fields the
    continent holds of its own (the rest are the world's, cell by cell),
    so each figure says which it is."""
    fine = frozenset(fine)
    from .biomes import BIOME_NAMES
    cells = feature["cells"]
    land = np.asarray(fields["land"], dtype=bool).ravel()[cells]
    on = cells[land] if land.any() else cells

    def read(name, where=on):
        return np.asarray(fields[name]).ravel()[where] if name in fields else np.zeros(0)

    out: Dict[str, Any] = {"area_km2": round(len(cells) * cell_km * cell_km, 1)}
    height = _stat(read("elevation", cells), 0)
    if height:
        out["height_m"] = height
    if feature.get("path"):
        out["length_km"] = round(path_length_cells(feature["path"]) * cell_km, 1)
    elif len(cells) > 1:
        out["length_km"] = round(_axis(cells, np.asarray(fields["land"]).shape)[0] * cell_km, 1)
    for key in ("prominence_m", "depth_m", "height_m"):
        if key in feature and not isinstance(feature[key], dict):
            out[key] = feature[key]
    climate = {}
    for key, name, digits in (("temp_annual_c", "temp_annual", 1),
                              ("temp_warmest_c", "temp_warmest", 1),
                              ("temp_coldest_c", "temp_coldest", 1),
                              ("precip_mm", "precip_annual", 0), ("aridity", "aridity", 2)):
        values = read(name)
        values = values[np.isfinite(values)] if values.size else values
        if values.size:
            climate[key] = round(float(np.mean(values)), digits)
    seasons = {}
    for season in ("midwinter", "spring", "midsummer", "autumn"):
        values = read(f"season_{season}_precip_mm")
        if values.size:
            seasons[season] = round(float(np.mean(values.astype(np.float64))), 0)
    if seasons:
        climate["season_precip_mm"] = seasons
    snow = read("snow_seasons")
    if snow.size:
        climate["snow_seasons"] = round(float(np.mean(snow)), 1)
    if climate:
        out["climate"] = climate
    biomes = _shares(read("biome_id"), dict(enumerate(BIOME_NAMES)))
    if biomes:
        out["biome"] = {"dominant": biomes[0]["name"], "shares": biomes,
                        "basis": "continent" if "biome_id" in fine else "world"}
    realms = _shares(read("realm"), realm_names, top=3)
    if realms:
        out["realm"] = {"dominant": realms[0]["name"], "shares": realms}
    discharge = feature.get("discharge_m3s")
    if discharge is not None:
        out["discharge_m3s"] = {"value": discharge, "basis": "continent"}
    elif "discharge_mean_m3s" in fields:
        values = read("discharge_mean_m3s", cells)
        if values.size and float(np.max(values)) > 0:
            out["discharge_m3s"] = {"value": round(float(np.max(values)), 1),
                                    "basis": "continent" if hydrology else "world"}
    return out
