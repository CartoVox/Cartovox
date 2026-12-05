"""
Measuring the finished world.

Connected-component labelling on the wrapped sphere, plus the derived numbers
the world dossier reports: continent areas, mountain-range lengths, river
lengths, desert extents, island inventories and climate-zone budgets.
"""

from collections.abc import Mapping
import functools
import hashlib
import threading
from collections import OrderedDict
from contextlib import contextmanager

import numpy as np
from .measurements import area_mean


#: A landmass is a continent from this area up; smaller ones are islands and
#: microcontinents. The Worldbook, the codex and the counts all use it.
CONTINENT_MIN_AREA_KM2 = 2.0e6

#: A landmass is counted as an island from this area up to a continent. The
#: thesis reading tells the author so ("CartoVox counts an island once it holds
#: 40,000 km²"), the candidate search counts them at it, and the saved world's
#: island count uses it too: the saved landmass list runs down to 8,000 km² so
#: that small islands can be named, and counting that list made one world
#: read 63 islands on its candidate card and 135 in the library.
ISLAND_MIN_AREA_KM2 = 4.0e4

#: The saved landmass list (world_summary.json ``landmasses``, the World
#: facts landmass table) runs down to this area, so that small islands can be
#: named. Counts drawn from that list say so beside the 40,000 km² count.
LANDMASS_LIST_MIN_AREA_KM2 = 8.0e3

#: How the two thresholds are said to an author, wherever a count is shown.
ISLAND_DEFINITION = (f"landmasses of {ISLAND_MIN_AREA_KM2:,.0f} km² up to "
                     f"{CONTINENT_MIN_AREA_KM2 / 1e6:g} million km²")

COMPONENT_CACHE_BYTES = 64 * 1024**2
_COMPONENT_SCOPE = threading.local()


@contextmanager
def component_cache():
    """Reuse exact measurements only within this thread's publication.

    Every lookup hashes the actual mask. Returned label maps and records
    belong to the caller; their cell lists are shared read-only, so a
    dossier or validator cannot edit what is kept. Nothing survives the
    operation, even on failure.
    """
    if getattr(_COMPONENT_SCOPE, 'cache', None) is not None:
        yield
        return
    _COMPONENT_SCOPE.cache = OrderedDict()
    _COMPONENT_SCOPE.size = 0
    try:
        yield
    finally:
        _COMPONENT_SCOPE.cache = None
        _COMPONENT_SCOPE.size = 0


def memoized_components(function):
    @functools.wraps(function)
    def run(*args, **kwargs):
        with component_cache():
            return function(*args, **kwargs)
    return run


def cells_by_label(labels):
    """Flat cell indices of every label, each run ascending as ``flatnonzero``.

    Returns ``(values, cells, starts)``: label ``values[i]`` holds
    ``cells[starts[i]:starts[i + 1]]``. One sort replaces a whole-map
    comparison per label, which costs a map's worth per lake on a world of
    thousands of lakes.
    """
    flat = np.asarray(labels).ravel()
    cells = np.argsort(flat, kind="stable")
    values, starts = np.unique(flat[cells], return_index=True)
    return values, cells, np.r_[starts, flat.size]


def landmasses_by_area(rows):
    """Saved landmasses, largest first, with their original one-based IDs."""
    return sorted(((index, row) for index, row in enumerate(rows, 1)
                   if isinstance(row, Mapping)),
                  key=lambda item: float(item[1].get("area_km2") or 0.0),
                  reverse=True)


def landmass_counts(areas_km2):
    """``(continents, islands)`` among landmass areas, by the two thresholds."""
    areas = [float(area or 0.0) for area in areas_km2]
    continents = sum(area >= CONTINENT_MIN_AREA_KM2 for area in areas)
    islands = sum(ISLAND_MIN_AREA_KM2 <= area < CONTINENT_MIN_AREA_KM2
                  for area in areas)
    return continents, islands


def listed_island_count(areas_km2):
    """Islands in the saved landmass list: every landmass from
    ``LANDMASS_LIST_MIN_AREA_KM2`` up to a continent, the rows the landmass
    table shows. The Library says it beside the 40,000 km² count, so "1
    island" never contradicts a table of thirteen."""
    return sum(LANDMASS_LIST_MIN_AREA_KM2 <= float(area or 0.0) < CONTINENT_MIN_AREA_KM2
               for area in areas_km2)


def label_components(grid, mask, min_area_km2=0.0, *, describe=True):
    """``describe=False`` leaves out each component's centroid, latitude
    span and extent (:func:`_describe_components`) for a caller that reads
    only its cells, id and area; the components come in the same order."""
    cache = getattr(_COMPONENT_SCOPE, 'cache', None)
    if cache is None:
        return _label_components(grid, mask, min_area_km2, describe=describe)
    mask = np.ascontiguousarray(mask, dtype=bool)
    # A Grid's cells follow from its width, height and radius, so the mask is
    # all that has to be hashed.
    key = (grid.w, grid.h, float(grid.radius_km), float(min_area_km2), mask.shape,
           hashlib.sha256(memoryview(mask).cast('B')).digest(), bool(describe), _seam_rows(grid))
    if key in cache:
        cache.move_to_end(key)
        return _handed_out(cache[key][0])
    result = _label_components(grid, mask, min_area_km2, describe=describe)
    # Include a conservative allowance for each Python record and array header.
    size = result[0].nbytes + sum(row['cells'].nbytes + 2048 for row in result[1])
    if size <= COMPONENT_CACHE_BYTES:
        while cache and _COMPONENT_SCOPE.size + size > COMPONENT_CACHE_BYTES:
            _old, (_value, removed) = cache.popitem(last=False)
            _COMPONENT_SCOPE.size -= removed
        # The records' cell lists are shared with every caller, read-only;
        # the label map and the records themselves are each caller's own.
        for row in result[1]:
            row['cells'].flags.writeable = False
        cache[key] = (_handed_out(result), size)
        _COMPONENT_SCOPE.size += size
    return result


def _handed_out(result):
    labels, rows = result
    return labels.copy(), [dict(row) for row in rows]


def _seam_rows(grid) -> bool:
    """Whether a grid's north and south edges meet: a flat world's sheet
    wrapped both ways (a doughnut planet's, world/torus_world.py, or a flat
    torus). A globe's poles and a ringworld's rims do not."""
    return bool(getattr(grid, 'plane', False) and getattr(grid, 'wraps_y', False))


def _join_rows(lab, comps):
    """Components meeting across the north and south edges joined into one,
    so a part crossing that seam has one number and one record: the cells
    and areas of the parts it joins, in fill order, numbered again densely
    in the order of the first fill of each."""
    parent = list(range(len(comps)))

    def find(a):
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    for a, b in zip(lab[0].tolist(), lab[-1].tolist()):
        if a >= 0 and b >= 0:
            ra, rb = find(a), find(b)
            if ra != rb:
                parent[max(ra, rb)] = min(ra, rb)
    roots = [find(a) for a in range(len(comps))]
    if roots == list(range(len(comps))):
        return lab, comps
    number = {root: k for k, root in enumerate(sorted(set(roots)))}
    joined = [None] * len(number)
    for index, comp in enumerate(comps):
        k = number[roots[index]]
        if joined[k] is None:
            joined[k] = {"id": k, "area_km2": float(comp["area_km2"]), "cells": comp["cells"],
                         "n_cells": comp["n_cells"]}
        else:
            whole = joined[k]
            whole["area_km2"] += float(comp["area_km2"])
            whole["cells"] = np.concatenate([whole["cells"], comp["cells"]])
            whole["n_cells"] = len(whole["cells"])
    lookup = np.array([number[root] for root in roots], dtype=np.int32)
    out = np.where(lab >= 0, lookup[np.clip(lab, 0, None)], -1).astype(np.int32)
    return out, joined


def _label_components(grid, mask, min_area_km2=0.0, *, describe=True):
    """
    Flood-fill connected regions of `mask`, four-connected.

    Longitude wraps, so a landmass crossing the map seam is one component.
    Latitude does *not*: the top and bottom rows are treated as edges rather
    than as rings meeting at a pole. On a sphere every cell in the top row
    touches every other one at the pole, so two separate lobes that meet only
    across the pole are reported here as two components rather than one.

    That case is rare — a polar cap occupies the whole row and is already
    joined by the longitude wrap — and closing it would change measured
    continent counts on existing polar worlds, so it is recorded as a known
    limit rather than quietly fixed.

    A flat world's sheet wrapped both ways (:func:`_seam_rows`) has no such
    poles: its north and south edges are one line, and parts meeting across
    it are one component (:func:`_join_rows`).

    Returns (label_map, list of {id, area_km2, cells, centroid, bbox}).
    """
    h, w = grid.h, grid.w
    area = grid.cell_area_km2
    comps = []
    cur = 0

    # The same fill compiled (world/flood_kernel.py): the same cells listed
    # in the same order and each area added in the same order.
    from .flood_kernel import label4
    filled = label4(np.asarray(mask, dtype=bool),
                    np.broadcast_to(np.asarray(area, dtype=float), (h, w)))
    if filled is not None:
        lab, flat, starts, areas = filled
        rows, cols = np.divmod(flat, w)
        listed = np.column_stack((rows, cols)).astype(np.int_, copy=False)
        for cur, (first, last) in enumerate(zip(starts[:-1].tolist(), starts[1:].tolist())):
            cells = listed[first:last].copy()
            comps.append({"id": cur, "area_km2": float(areas[cur]), "cells": cells,
                          "n_cells": len(cells)})
        if _seam_rows(grid):
            lab, comps = _join_rows(lab, comps)
        comps = [c for c in comps if c["area_km2"] >= min_area_km2]
        _describe_components(grid, comps, area, describe=describe)
        return lab, comps

    # The fill visits every masked cell once in Python, so its state lives
    # in flat lists (no NumPy scalar per read): the same cells in the same
    # order, and each area added in the same order.
    inside = np.asarray(mask, dtype=bool).ravel().tolist()
    cell_area = np.broadcast_to(np.asarray(area, dtype=float), (h, w)).ravel().tolist()
    lab = [-1] * (h * w)
    stack = []
    for start in np.flatnonzero(inside).tolist():
        if lab[start] != -1:
            continue
        stack.append(start)
        lab[start] = cur
        cells = []
        a = 0.0
        while stack:
            index = stack.pop()
            y, x = divmod(index, w)
            cells.append((y, x))
            a += cell_area[index]
            # South, north, east, west, as (dy, dx) = (1, 0), (-1, 0),
            # (0, 1), (0, -1); longitude wraps, latitude does not.
            for ny, nx in ((y + 1, x), (y - 1, x), (y, (x + 1) % w), (y, (x - 1) % w)):
                if ny < 0 or ny >= h:
                    continue
                other = ny * w + nx
                if inside[other] and lab[other] == -1:
                    lab[other] = cur
                    stack.append(other)
        cells = np.array(cells)
        comps.append(
            {
                "id": cur,
                "area_km2": float(a),
                "cells": cells,
                "n_cells": len(cells),
            }
        )
        cur += 1
    lab = np.array(lab, dtype=np.int32).reshape(h, w)
    if _seam_rows(grid):
        lab, comps = _join_rows(lab, comps)

    comps = [c for c in comps if c["area_km2"] >= min_area_km2]
    _describe_components(grid, comps, area, describe=describe)
    return lab, comps


def label_by_id(grid, ids, min_area_km2=0.0):
    """The cells of each non-negative id as one feature, largest first.

    For features the simulation already identifies -- a settled lake is one
    lake node however its cells touch, diagonally included -- so a measured
    and named lake is the lake the hydrology solved, not a four-connected
    piece of it. Records have :func:`label_components`' shape, with the id
    as ``id``.
    """
    ids = np.asarray(ids)
    area = np.broadcast_to(grid.cell_area_km2, ids.shape)
    flat = ids.reshape(-1)
    where = np.flatnonzero(flat >= 0)
    where = where[np.argsort(flat[where], kind="stable")]
    values, starts = np.unique(flat[where], return_index=True)
    comps = []
    for value, group in zip(values, np.split(where, starts[1:])):
        cells = np.column_stack(np.unravel_index(group, ids.shape))
        total = float(area[cells[:, 0], cells[:, 1]].sum())
        if total >= min_area_km2:
            comps.append({"id": int(value), "area_km2": total, "cells": cells,
                          "n_cells": len(cells)})
    _describe_components(grid, comps, area)
    return comps


def _describe_components(grid, comps, area, *, describe=True):
    """Centroid, latitude span and extent of each component, then largest first."""
    for c in (comps if describe else ()):
        cells = c["cells"]
        xyz = grid.xyz[cells[:, 0], cells[:, 1]]
        centroid = np.average(xyz, axis=0,
                              weights=area[cells[:, 0], cells[:, 1]])
        centroid /= max(np.linalg.norm(centroid), 1e-12)
        c["centroid_lat"] = float(np.rad2deg(np.arcsin(np.clip(centroid[2], -1, 1))))
        c["centroid_lon"] = float(np.rad2deg(np.arctan2(centroid[1], centroid[0])))
        c["lat_min"] = float(grid.lat2d_deg[cells[:, 0], cells[:, 1]].min())
        c["lat_max"] = float(grid.lat2d_deg[cells[:, 0], cells[:, 1]].max())
        c["extent_km"] = span_km(grid, cells)
    comps.sort(key=lambda c: -c["area_km2"])


def numbered(items, order=None, limit=None):
    """``(number, item)`` pairs: the feature each number names.

    Features are numbered by their measured rank -- the largest range is
    ``M1`` -- so a sculpt that grew one range renumbered every range after
    it, and everything the author had keyed by number moved. A rebuild that
    keeps names (world/name_continuity.keep_features) records the rank each
    kept number now points at as ``names["feature_order"][bucket]``; every
    reader that labels components again passes it here so the dossier, the
    plates, the handbooks and the exports agree on which range is ``M3``.

    Without an order the numbers are the ranks. ``limit`` caps the numbers,
    not the ranks: number 3 may name the eighth-largest range. A number whose
    rank is beyond the list (a shorter list than the one numbered) is
    skipped, as a number with no name would be.
    """
    if not order:
        rows = items if limit is None else items[:limit]
        yield from enumerate(rows, 1)
        return
    for number, rank in enumerate(order, 1):
        if limit is not None and number > limit:
            return
        if 0 <= int(rank) < len(items):
            yield number, items[int(rank)]


def span_km(grid, cells, sample=520):
    """
    Greatest great-circle distance between any two cells of a region -- the
    honest way to quote the length of a mountain range or a continent.
    """
    if len(cells) == 0:
        return 0.0
    if len(cells) > sample:
        idx = np.linspace(0, len(cells) - 1, sample).astype(int)
        cells = cells[idx]
    xyz = grid.xyz[cells[:, 0], cells[:, 1]]
    dots = np.clip(xyz @ xyz.T, -1.0, 1.0)
    return float(np.arccos(dots).max() * grid.radius_km)


def latitude_band_summary(grid, land, climate, biome_id, bands=None):
    if bands is None:
        bands = [(-90, -66), (-66, -35), (-35, -23), (-23, 0),
                 (0, 23), (23, 35), (35, 66), (66, 90)]
    rows = []
    lat = grid.lat2d_deg
    area = grid.cell_area_km2
    for lo, hi in bands:
        m = (lat >= lo) & (lat < hi)
        ml = m & land
        # One row shape for every band. The empty case used to emit a
        # differently-formatted label and four fewer keys, so an ocean world's
        # `latitude_bands` came out of world_summary.json with two schemas in
        # it. The dossier happened to filter those rows out; nothing else did.
        row = {
            "band": f"{lo:+d}° to {hi:+d}°",
            "land_km2": float(area[ml].sum()) if ml.any() else 0.0,
            "land_share": 0.0,
            "temp_c": None,
            "temp_range_c": None,
            "precip_mm": None,
        }
        if ml.any():
            row.update({
                "land_share": float(area[ml].sum() / max(area[m].sum(), 1e-9)),
                "temp_c": area_mean(climate.temp_annual, area, ml),
                "temp_range_c": area_mean(
                    climate.temp_warmest - climate.temp_coldest, area, ml),
                "precip_mm": area_mean(climate.precip_annual, area, ml),
            })
        rows.append(row)
    return rows


def biome_areas(grid, biome_id, names):
    area = grid.cell_area_km2
    out = []
    for i, nm in enumerate(names):
        m = biome_id == i
        if not m.any():
            continue
        out.append({"biome": nm, "area_km2": float(area[m].sum())})
    out.sort(key=lambda r: -r["area_km2"])
    return out


def published_features(stats):
    """The numbered features each measured list keeps, by name bucket.

    Names are made for every feature the first measurement found (sixty
    rivers, say) so a feature that moves up keeps its name, but the summary,
    maps and dossiers keep only the largest (twenty). Readers that list or
    count named features use these ids, not every name ever made.
    """
    out = {}
    for bucket, key, prefix in (("rivers", "rivers", "R"), ("ranges", "mountain_ranges", "M"),
                                ("deserts", "deserts", "D")):
        rows = [row for row in stats.get(key) or [] if isinstance(row, dict)]
        out[bucket] = {f"{prefix}{row['rank'] if isinstance(row.get('rank'), int) else index}"
                       for index, row in enumerate(rows, 1)}
    return out
