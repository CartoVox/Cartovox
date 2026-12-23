"""Names hold still through a re-simulation.

Every generated name is seeded from its feature's own identity, but naming
runs as one pass that refuses a name too like one already given, so a
single change early in the pass -- one capital moved by a sculpt, one hearth
speaking another language -- changes which draw passes for everything after
it. Measured on a Sketch world: one deep edit at one capital took 277 of 441
settlement names off the map, with every continent's and 44 of 56 realms'.
With this pass, 421 of 441 settlement names stay (the 20 others moved). An author who has
written a chapter about Kurahara does not expect it to become Kazesato
because they lowered a coast on the other side of the world.

So an ordinary re-simulation carries the previous *generated* names forward
for everything that is still the same place:

* a settlement is the same place when it stands on the same cell, or, failing
  that, on the nearest cell within two that no other settlement claimed --
  most settlements a sculpt disturbs move by one cell;
* a realm, culture, people or demonym belongs to its capital (``C<i>``) and
  carries while that capital stands where it stood; a minor realm carries
  while its seat does, along with any culture it already carried;
* a continent, range, river, lake, sea, ocean, desert or place of power is
  the same when it lies within its kind's reach of where it lay, matched one
  to one, nearest first; a range's summit is the same while its range is
  (:func:`carry_peaks`);
* the world keeps its own name.

Settlement ids are positions in the placement lists (``s3`` is the third
secondary centre, ``t42`` the forty-second town), so the same edit also
renumbered most towns -- 272 of 420 -- and everything the author keyed by id
(a chosen name, a town's written history, a manuscript scene's place) landed
on another town. :func:`keep_places` puts each secondary centre and town that
is still the same place back in its old slot before anything reads the
lists, and the realm builder does the same for minor realms
(:func:`seat_order`). Capitals keep their order: a capital's number chooses
its language. Natural features are numbered by measured rank -- the largest
lake is ``K1`` -- so one lake that grew renumbered every lake after it;
:func:`keep_features` gives each continent, range, river, lake, water and
desert that is still within its kind's reach its old number too, and records
the rank each number now points at (``names["feature_order"]``) for every
reader that measures the map again (world/analysis.numbered).

What the author keyed by id follows the place (:func:`carry_author_data`):
where a place kept its number nothing moves; where it could not (a list that
shrank, a capital that changed order) the chosen names, renames, written
canon, campaign reveals, regional-project features and scene links are
re-keyed to the number the place has now; and where the place is gone they
are taken off the id -- left there they would attach to whatever stands
under that number next -- and put in the world's released-names review
(``world_name_reconciliation.json``), where the author can give each to
another place.

What moved or is new keeps its freshly drawn name, redrawn if it collides
with a carried one. Locked and renamed names are the author's and are applied
afterwards as always, and a place the author named on the canvas keeps that
name, so this touches only what the generator would have chosen. Where each named thing stood is saved beside the names
(``name_sites.json``); a world built before that file existed falls back to
its gazetteer's positions, which cover every settlement and the major
features.
"""

from __future__ import annotations

import contextlib
import contextvars
import copy
import json
import math
import os
import re
import zipfile
import zlib
from typing import Any, Callable, Dict, Iterable, List, Mapping, Optional, Tuple
from .windows_safe import replacing

SITES_FILE = "name_sites.json"
SCHEMA_VERSION = 2
#: How far a feature may move and still be the one it was, by kind.
REACH_KM = {"continents": 800.0, "ranges": 400.0, "rivers": 350.0, "lakes": 300.0,
            "waters": 500.0, "oceans": 800.0, "deserts": 500.0, "powers": 300.0}
#: Buckets that belong to a capital, keyed ``C<i>`` like the capital itself.
HEARTH_BUCKETS = ("realms", "cultures", "peoples", "demonyms")
SETTLEMENT_LISTS = (("C", "cradles"), ("s", "secondary"), ("t", "towns"))
EARTH_KM = 6371.0
#: How far, in cells, a settlement may move and still be the one it was.
SETTLEMENT_REACH_CELLS = 2.0


def _pair(lat: Any, lon: Any) -> Optional[List[float]]:
    try:
        lat, lon = float(lat), float(lon)
    except (TypeError, ValueError):
        return None
    if not (math.isfinite(lat) and math.isfinite(lon)):
        return None
    return [round(lat, 4), round(lon, 4)]


def _cell(grid: Any, row: Any, col: Any) -> Optional[List[float]]:
    try:
        row, col = int(row), int(col)
    except (TypeError, ValueError):
        return None
    return _pair(90.0 - (row + 0.5) / grid.h * 180.0, (col + 0.5) / grid.w * 360.0 - 180.0)


def current_sites(grid: Any, stats: Mapping[str, Any], civ: Any,
                  named: Mapping[str, Any], fantasy: Any = None,
                  settle: Any = None) -> Dict[str, Dict[str, List[float]]]:
    """Where naming put each named thing on this run, by bucket and id.

    A settlement the author named is listed under ``authored``: it keeps its
    place in the numbering, but its name is theirs, not the generator's, so
    there is nothing to carry.
    """
    sites: Dict[str, Any] = {"cities": _settlement_points(grid, civ), "realm_seats": {},
                             "authored": {"cities": _authored(civ)}}
    cradles = len(getattr(civ, "cradles", None) or [])
    seats = list(getattr(settle, "realm_seats", None) or []) if settle is not None else []
    for owner, seat in enumerate(seats[cradles:], cradles + 1):
        if isinstance(seat, Mapping):
            point = _cell(grid, seat.get("row"), seat.get("col"))
            if point:
                sites["realm_seats"][f"C{owner}"] = point
    sites.update(_measured_points(grid, stats))
    powers = {}
    for index, region in enumerate(getattr(fantasy, "regions", None) or [], 1):
        if isinstance(region, Mapping) and not (region.get("custom_lore") or region.get("author_named")):
            point = _pair(region.get("lat"), region.get("lon"))
            if point:
                powers[f"P{index}"] = point
    sites["powers"] = powers
    # A story pin or a described region has the author's name, as a town they
    # named does: never a generated one to carry or to draw again.
    sites["authored"]["powers"] = sorted(
        f"P{index}" for index, region in enumerate(getattr(fantasy, "regions", None) or [], 1)
        if isinstance(region, Mapping) and (region.get("custom_lore") or region.get("author_named")))
    # Only what was named: every landmass is measured, only continents named.
    for bucket in REACH_KM:
        named_ids = named.get(bucket)
        if isinstance(named_ids, Mapping):
            sites[bucket] = {key: point for key, point in sites[bucket].items() if key in named_ids}
    return sites


#: The measured feature lists a name bucket numbers, in the order the sites
#: file lists them: (bucket, list in the measurement, id prefix).
FEATURE_LISTS = (("continents", "landmasses", "L"), ("ranges", "mountain_ranges", "M"),
                 ("lakes", "lakes", "K"), ("deserts", "deserts", "D"), ("rivers", "rivers", "R"),
                 ("oceans", "ocean_sites", "O"), ("waters", "water_bodies", "W"))


def _measured_points(grid: Any, stats: Mapping[str, Any]) -> Dict[str, Dict[str, List[float]]]:
    """Where each measured feature lies, by bucket and number, as the lists stand."""
    out: Dict[str, Dict[str, List[float]]] = {}
    for bucket, key, prefix in FEATURE_LISTS:
        rows = {}
        for index, record in enumerate(stats.get(key) or [], 1):
            if not isinstance(record, Mapping):
                continue
            if bucket == "oceans":
                point = _cell(grid, record.get("row"), record.get("col"))
            elif bucket == "waters":
                point = _pair(record.get("lat"), record.get("lon"))
            else:
                point = (_pair(record.get("centroid_lat"), record.get("centroid_lon"))
                         or _cell(grid, record.get("row"), record.get("col")))
            if point:
                rows[f"{prefix}{index}"] = point
        out[bucket] = rows
    return out


def keep_features(before: Optional[Mapping[str, Any]], stats: Dict[str, Any], grid: Any,
                  radius_km: float = EARTH_KM) -> Dict[str, Any]:
    """Give each measured feature that is still the same one its old number.

    Reorders the lists in ``stats`` (the measurement naming reads) in place,
    before anything has numbered them: a feature within its kind's reach of
    where a previous one lay, nearest pairs first, takes that one's number;
    the rest fill the free numbers in rank order. Returns the pairing under
    the new numbers (new id -> previous id, for :func:`carry`), the rank each
    number now points at for every bucket whose order changed (saved as
    ``names["feature_order"]``; readers that label the map again pass it to
    world/analysis.numbered), and how many kept their number.

    Only the largest of a kind are named, but a place already named stays
    named while its ground is there: a desert one dry cell smaller than
    another used to fall off the end of the list, and the one that overtook
    it took its number under a new name. ``stats["spare"]`` holds the
    features past the named ones; those that are still a previous one join
    the list, and the rest are dropped.
    """
    old_sites = (before or {}).get("sites") or {}
    named_rows = {key: len(rows) for _bucket, key, _prefix in FEATURE_LISTS
                  if isinstance(rows := stats.get(key), list)}
    for key, rows in (stats.pop("spare", None) or {}).items():
        if rows:
            stats[key] = [*(stats.get(key) or []), *rows]
    points = _measured_points(grid, stats)
    pairs: Dict[str, Dict[str, str]] = {}
    order: Dict[str, List[int]] = {}
    kept = 0
    for bucket, key, prefix in FEATURE_LISTS:
        rows = stats.get(key)
        if not isinstance(rows, list) or not rows:
            continue
        old_points, new_points = old_sites.get(bucket) or {}, points.get(bucket) or {}
        matched = {}
        if bucket == "lakes" and not grid_changed(before, grid):
            # A lake's centre can move towards another lake as its shoreline
            # changes. Match native anchors first, so that neighbour cannot
            # take its name merely by winning the nearest-point pairing.
            names = (before or {}).get("names") or {}
            if names.get("lake_id_scheme") == "native-cell-anchors-1":
                old_ids = {site["lake_id"]: f"K{index}"
                           for index, site in enumerate(names.get("lake_sites") or [], 1)
                           if isinstance(site, Mapping) and type(site.get("lake_id")) is int
                           and site["lake_id"] >= 0 and f"K{index}" in old_points}
                matched = {f"K{index}": old_ids[row["lake_id"]]
                           for index, row in enumerate(rows, 1)
                           if isinstance(row, Mapping) and row.get("lake_id") in old_ids}
        used = set(matched.values())
        matched.update(_match({key: value for key, value in old_points.items() if key not in used},
                              {key: value for key, value in new_points.items() if key not in matched},
                              REACH_KM[bucket], radius_km))
        # A traced river that runs into a lake and is now the upper course of
        # the river leaving it (world/river_courses) has no name of its own:
        # the river it joined is named under the lowest stretch's number. The
        # river it was is spent on it -- left free, its name and everything
        # the author keyed to it would go to whichever river now lies within
        # reach -- and, unpaired, what the author keyed to it is released for
        # review instead of silently attaching to a number with no name.
        # A river past the largest that the sea did not drown names nothing
        # either, and is never paired with one that did.
        upper = {f"{prefix}{index}" for index, row in enumerate(rows, 1)
                 if isinstance(row, Mapping) and (row.get("upper_course") or row.get("unnamed"))}
        matched = {new: old for new, old in matched.items() if new not in upper}
        wanted = {int(new[1:]): int(old[1:]) for new, old in matched.items()
                  if old[:1] == prefix and old[1:].isdigit()}
        ranks = [index for index in range(1, len(rows) + 1)
                 if index <= named_rows.get(key, 0) or f"{prefix}{index}" in matched]
        wanted = {place: wanted[rank] for place, rank in enumerate(ranks, 1) if rank in wanted}
        slots = [ranks[place - 1] for place in _slots(len(ranks), wanted)]
        stats[key] = [rows[index - 1] for index in slots]
        renumbered = {f"{prefix}{index}": f"{prefix}{slot}" for slot, index in enumerate(slots, 1)}
        pairs[bucket] = {renumbered[new]: old for new, old in matched.items()}
        kept += sum(1 for new, old in pairs[bucket].items() if new == old)
        if slots != list(range(1, len(slots) + 1)):
            order[bucket] = [index - 1 for index in slots]
    return {"pairs": pairs, "order": order, "kept": kept,
            "of": sum(len(old_sites.get(bucket) or {}) for bucket, _key, _prefix in FEATURE_LISTS)}


#: How much of a natural region must lie where a previous one lay for the two
#: to be the same region: more than half of the smaller of the two.
REGION_OVERLAP = 0.5
REGION_MAP = "physiographic_region"


def _previous_region_map(world_dir: str) -> Optional[Any]:
    """The natural-region raster of the world as it stands, before a rebuild."""
    import numpy as np
    path = os.path.join(world_dir, "world_data.npz")
    try:
        with np.load(path, allow_pickle=False) as saved:
            return np.asarray(saved[REGION_MAP]) if REGION_MAP in saved.files else None
    except (OSError, ValueError, KeyError, EOFError, zipfile.BadZipFile, zlib.error):
        return None


def overlap_slots(now: Any, before: Any, count: int) -> Tuple[List[int], Dict[int, int]]:
    """Which of ``count`` labelled areas keeps a previous number.

    ``now`` labels the areas 0..count-1 and ``before`` the previous ones
    (negative: none). An area is the same as a previous one when more than
    :data:`REGION_OVERLAP` of the smaller of the two lies on the same cells;
    the largest shared ground is paired first. Returns :func:`_slots`'s order
    (1-based positions, one per number) and the pairing (position -> previous
    number, both 1-based).
    """
    import numpy as np
    old = np.asarray(before, dtype=np.int64)
    new = np.asarray(now, dtype=np.int64)
    wanted: Dict[int, int] = {}
    if count <= 0 or not (old >= 0).any():
        return _slots(count, wanted), wanted
    old_count = int(old.max()) + 1
    both = (old >= 0) & (new >= 0) & (new < count)
    codes, overlap = np.unique(old[both] * count + new[both], return_counts=True)
    old_size = np.bincount(old[old >= 0], minlength=old_count)
    new_size = np.bincount(new[(new >= 0) & (new < count)], minlength=count)
    # Largest shared ground first; ties in a fixed order.
    ranked = sorted(zip((-overlap).tolist(), (codes // count).tolist(), (codes % count).tolist()))
    taken_old = set()
    for negative, previous, after in ranked:
        if after + 1 in wanted or previous in taken_old:
            continue
        if -negative <= REGION_OVERLAP * min(int(old_size[previous]), int(new_size[after])):
            continue
        wanted[after + 1] = previous + 1
        taken_old.add(previous)
    return _slots(count, wanted), wanted


def keep_regions(world_dir: str, physiography: Dict[str, Any]) -> Dict[str, Any]:
    """Give each natural region that is still the same ground its old number.

    Natural regions are numbered by area (``phys_0000`` is the largest), and
    the name forge draws each one's name in that order, refusing names too
    like one already given; so a sculpt that grew one region renumbered and
    renamed nearly all of them -- 190 of 237 regions on a Sketch world, and
    every ``[[… (phys_0042)]]`` link an author had written with them. A
    region is the same one when more than half of the smaller of the two
    lies on the same cells. Each such region takes the previous one's
    number (the raster, the list and the neighbour lists are renumbered in
    place, before anything names or reads them); the rest fill the free
    numbers in area order. Returns the pairing under the new numbers (new
    id -> previous id) and how many kept their number.
    """
    import numpy as np
    regions = physiography.get("regions")
    now = physiography.get("region_map")
    previous = _previous_region_map(world_dir)
    empty = {"pairs": {}, "kept": 0, "of": 0}
    if not isinstance(regions, list) or not regions or now is None or previous is None \
            or np.shape(previous) != np.shape(now):
        return empty
    old = np.asarray(previous, dtype=np.int64)
    count = len(regions)
    if not (old >= 0).any():
        return empty
    old_count = int(old.max()) + 1
    slots, wanted = overlap_slots(now, old, count)
    pairs = {f"phys_{slot - 1:04d}": f"phys_{wanted[index] - 1:04d}"
             for slot, index in enumerate(slots, 1) if index in wanted}
    result = {"pairs": pairs, "kept": sum(1 for new_id, old_id in pairs.items() if new_id == old_id),
              "of": old_count}
    if slots == list(range(1, count + 1)):
        return result
    renamed = {regions[index - 1]["id"]: f"phys_{slot - 1:04d}" for slot, index in enumerate(slots, 1)}
    lookup = np.arange(count, dtype=np.int64)
    for slot, index in enumerate(slots, 1):
        lookup[index - 1] = slot - 1
    reordered = []
    for index in slots:
        region = regions[index - 1]
        region["id"] = renamed[region["id"]]
        region["neighbours"] = sorted(renamed.get(value, value) for value in region.get("neighbours") or [])
        reordered.append(region)
    physiography["regions"] = reordered
    raster = np.asarray(now)
    inside = (raster >= 0) & (raster < count)
    physiography["region_map"] = np.where(inside, lookup[np.clip(raster, 0, count - 1)],
                                          raster).astype(raster.dtype)
    return result


def carry_region_names(before: Optional[Mapping[str, Any]], regions: List[Dict[str, Any]],
                       pairs: Mapping[str, str], forge: Any = None,
                       retongued: bool = False, taken: Iterable[str] = (),
                       anchors: Optional[Mapping[str, Any]] = None) -> int:
    """Give each natural region that is the same ground its previous generated name.

    Runs after the forge has named the regions (world/physiography.name_regions),
    which is after every other feature is named and carried, and before the
    author's region renames are applied. ``taken`` is the names the rest of
    the world holds: the regions are named last so that a region merged or
    split cannot change another feature's draw, so nothing else avoided the
    names they carry, and a region whose name another feature now holds (or
    another region carried) is named again; the other feature keeps its own.
    ``anchors`` (physiography.region_anchors) seeds that draw from the
    region's own ground, as its first draw was.
    """
    old = (((before or {}).get("names") or {}).get("etymology") or {}).get("physiography") or {}
    speaks = carried_tongues(before, forge)
    others = {str(name).casefold() for name in taken if isinstance(name, str) and name}
    carried, held, kept = [], set(), set()
    for region in regions:
        record = old.get(pairs.get(str(region.get("id")), ""))
        if not isinstance(record, Mapping) or not isinstance(record.get("name"), str) or not record["name"]:
            continue
        if speaks is not None and record.get("lang") and record["lang"] not in speaks:
            continue  # a tongue the world no longer speaks (see carry)
        if retongued and forge is not None:
            fresh = (forge.etymology.get("physiography") or {}).get(str(region.get("id"))) or {}
            if speech_changed(retongued, record, fresh):
                continue  # the ground speaks another tongue now
        if record["name"].casefold() in others or record["name"].casefold() in held:
            continue  # another feature, or another region, holds it now
        held.add(record["name"].casefold())
        kept.add(str(region.get("id")))
        if record["name"] == region.get("name"):
            continue
        region["name"] = record["name"]
        if forge is not None:
            forge.etymology.setdefault("physiography", {})[region["id"]] = copy.deepcopy(dict(record))
        carried.append(record["name"])
    if forge is None:
        return len(carried)
    reserve, redraw = forge_hands(forge)
    if carried:
        reserve(carried)
    # A region drew its name from its own ground, so beside a carried name,
    # or a name an author gave a town, it may repeat one; and a region that is
    # not the one that held its number, wearing that one's name, would read
    # as the region a rebuild released. Either way it gets a new one.
    for region in regions:
        ident, name = str(region.get("id")), region.get("name")
        if ident in kept or not isinstance(name, str):
            continue
        previous = old.get(ident)
        vacated = (ident not in pairs and isinstance(previous, Mapping)
                   and str(previous.get("name") or "").casefold() == name.casefold())
        if vacated or name.casefold() in held or name.casefold() in others:
            anchor = (anchors or {}).get(ident)
            fresh = redraw("physiography", ident,
                           ("region", *anchor) if anchor is not None else None)
            if fresh:
                region["name"] = fresh[0]
                forge.etymology.setdefault("physiography", {})[ident] = dict(fresh[1])
        held.add(str(region.get("name")).casefold())
    return len(carried)


def names_in_use(named: Mapping[str, Any]) -> List[str]:
    """Every name ``named`` (NameForge.name_world, after the carry) gives a place."""
    out = [named["world"]] if isinstance(named.get("world"), str) else []
    for bucket in ("continents", "oceans", "waters", "ranges", "rivers", "rivers_far", "lakes",
                   "deserts", "cities", "realms", "powers"):
        out.extend(name for name in (named.get(bucket) or {}).values() if isinstance(name, str))
    return out


def _authored(civ: Any) -> List[str]:
    return sorted(f"{prefix}{index}" for prefix, attribute in SETTLEMENT_LISTS
                  for index, site in enumerate(getattr(civ, attribute, None) or [], 1)
                  if isinstance(site, Mapping) and site.get("author_name"))


def _settlement_points(grid: Any, civ: Any) -> Dict[str, List[float]]:
    points = {}
    for prefix, attribute in SETTLEMENT_LISTS:
        for index, site in enumerate(getattr(civ, attribute, None) or [], 1):
            if isinstance(site, Mapping):
                # By its cell, as the realm seats are: a place stands on its
                # river's bank or shore inside it (world/settlement_site.py).
                point = (_cell(grid, site.get("row"), site.get("col"))
                         or _pair(site.get("lat"), site.get("lon")))
                if point:
                    points[f"{prefix}{index}"] = point
    return points


def settlement_reach_km(grid: Any, radius_km: float,
                        before: Optional[Mapping[str, Any]] = None) -> float:
    """How far a settlement may move and still be the one it was: two cells.

    Two cells of the coarser grid when the previous world was built on one.
    A resolution upgrade places every settlement afresh on a grid two or four
    times as fine, and two of the new cells is shorter than where a coarse
    cell's centre already put the old place: measured on Sketch to Full
    upgrades, 7% of renamed settlements kept their names at the new grid's
    reach and 58% at the old one's.
    """
    rows = int(grid.h)
    previous_rows = previous_grid_rows(before)
    if previous_rows and 0 < previous_rows < rows:
        rows = previous_rows
    return SETTLEMENT_REACH_CELLS * math.pi * float(radius_km) / rows


def previous_grid_rows(before: Optional[Mapping[str, Any]]) -> Optional[int]:
    try:
        rows = int((before or {}).get("grid_rows") or 0)
    except (TypeError, ValueError):
        return None
    return rows or None


def previous_cells(before: Optional[Mapping[str, Any]], grid: Any) -> Optional[Dict[str, List[int]]]:
    """The saved world's settlements as cells of this grid, by tier, in their saved order.

    What a whole rebuild holds its towns to (world/civilization.Civilization
    ``previous``): the same places name continuity keeps the names of. None
    on a grid of another size, where every settlement is placed afresh, and
    a site the author named is theirs to place, not one to hold.
    """
    if not before or grid_changed(before, grid):
        return None
    sites = before.get("sites") or {}
    authored = set((sites.get("authored") or {}).get("cities") or [])
    h, w = int(grid.h), int(grid.w)
    cells: Dict[str, List[int]] = {}
    for prefix, attribute in SETTLEMENT_LISTS:
        rows = []
        for key, point in (sites.get("cities") or {}).items():
            key = str(key)
            if key[:1] != prefix or not key[1:].isdigit() or key in authored:
                continue
            try:
                lat, lon = float(point[0]), float(point[1])
            except (TypeError, ValueError, IndexError):
                continue
            row = int(round((90.0 - lat) / 180.0 * h - 0.5))
            col = int(round((lon + 180.0) / 360.0 * w - 0.5)) % w
            if 0 <= row < h:
                rows.append((int(key[1:]), row * w + col))
        cells[attribute] = [cell for _number, cell in sorted(rows)]
    return cells if any(cells.values()) else None


def standing_cells(grid: Any, civ: Any) -> Optional[Dict[str, List[int]]]:
    """What :func:`previous_cells` will read back of this placement on the next rebuild."""
    return previous_cells({"sites": {"cities": _settlement_points(grid, civ),
                                     "authored": {"cities": _authored(civ)}},
                           "grid_rows": int(grid.h)}, grid)


def grid_changed(before: Optional[Mapping[str, Any]], grid: Any) -> bool:
    """The previous world was built on a grid of another size (an upgrade)."""
    rows = previous_grid_rows(before)
    return bool(rows) and rows != int(grid.h)


def pair_settlements(before: Mapping[str, List[float]], after: Mapping[str, List[float]],
                     reach_km: float, radius_km: float = EARTH_KM, *,
                     capitals_apart: bool = False) -> Dict[str, str]:
    """New settlement id -> previous id: the same cell first, then nearest within reach.

    ``capitals_apart`` pairs a capital only with a capital. On a grid of a
    new size the realms are founded afresh and a capital is rarely still a
    capital -- 0 or 1 of 7 in measured upgrades -- so a renamed capital paired
    by position gave its name, its realm's and its people's to whatever
    town now stood nearby. Unpaired, it goes to the author's review instead.
    """
    if capitals_apart:
        def side(points: Mapping[str, List[float]], capital: bool) -> Dict[str, List[float]]:
            return {key: point for key, point in points.items() if str(key).startswith("C") == capital}
        return {**pair_settlements(side(before, True), side(after, True), reach_km, radius_km),
                **pair_settlements(side(before, False), side(after, False), reach_km, radius_km)}
    at_site = {tuple(point): old_id for old_id, point in before.items()}
    pairs = {new_id: at_site[tuple(point)] for new_id, point in after.items() if tuple(point) in at_site}
    taken = set(pairs.values())
    if reach_km > 0:
        pairs.update(_match({key: point for key, point in before.items() if key not in taken},
                            {key: point for key, point in after.items() if key not in pairs},
                            reach_km, radius_km))
    return pairs


def keep_places(before: Optional[Mapping[str, Any]], civ: Any, grid: Any,
                radius_km: float = EARTH_KM) -> Dict[str, Any]:
    """Give each secondary centre and town that is still the same place its old number.

    Reorders ``civ.secondary`` and ``civ.towns`` in place, before anything has
    read them. Returns the settlement pairing under the new numbers (for
    :func:`carry`) and how many kept their number.
    """
    old = ((before or {}).get("sites") or {}).get("cities") or {}
    now = _settlement_points(grid, civ)
    pairs = pair_settlements(old, now, settlement_reach_km(grid, radius_km, before), radius_km,
                             capitals_apart=grid_changed(before, grid))
    # A moved island's towns keep their names on it wherever its new climate
    # places them (world/island_moves.py).
    if (before or {}).get("island_groups"):
        from .island_moves import pair_on_islands
        pairs.update(pair_on_islands(before["island_groups"], old, now, pairs, radius_km, _match))
    renumbered: Dict[str, str] = {}
    for prefix, attribute in SETTLEMENT_LISTS:
        rows = list(getattr(civ, attribute, None) or [])
        if prefix == "C" or not rows:
            renumbered.update({f"{prefix}{index}": f"{prefix}{index}" for index in range(1, len(rows) + 1)})
            continue
        wanted = {}
        for index in range(1, len(rows) + 1):
            old_id = pairs.get(f"{prefix}{index}") or ""
            if old_id[:1] == prefix and old_id[1:].isdigit():
                wanted[index] = int(old_id[1:])
        slots = _slots(len(rows), wanted)
        setattr(civ, attribute, [rows[index - 1] for index in slots])
        renumbered.update({f"{prefix}{index}": f"{prefix}{slot}" for slot, index in enumerate(slots, 1)})
    moved = {renumbered.get(new_id, new_id): old_id for new_id, old_id in pairs.items()}
    return {"pairs": moved, "kept": sum(1 for new_id, old_id in moved.items() if new_id == old_id),
            "of": len(renumbered), "before": len(old)}


#: What an id looks like in each bucket an author can key things by.
ID_PATTERNS = {"cities": r"[Cst][1-9][0-9]*", "realms": r"C[1-9][0-9]*", "cultures": r"C[1-9][0-9]*",
               "continents": r"L[1-9][0-9]*", "ranges": r"M[1-9][0-9]*", "rivers": r"R[1-9][0-9]*",
               "lakes": r"K[1-9][0-9]*", "waters": r"W[1-9][0-9]*", "oceans": r"O[1-9][0-9]*",
               "deserts": r"D[1-9][0-9]*", "powers": r"P[1-9][0-9]*",
               # Natural regions: renamed under ``regions``, filed in the
               # gazetteer (and so linked from a scene) under ``lands``.
               "regions": r"phys_[0-9]{4}", "lands": r"phys_[0-9]{4}"}
#: lore_overrides sections keyed by an entity's id or name, and their bucket.
OVERRIDE_SECTIONS = (("settlements", "cities"), ("realms", "realms"), ("cultures", "cultures"),
                     ("places_of_power", "powers"), ("realm_powers", "realms"))


#: The ids a campaign reveals, a regional project inherits or a scene links
#: to are the map overlay's: a settlement's or a place of power's own id.
OVERLAY_BUCKETS = (("cities", ID_PATTERNS["cities"]), ("powers", ID_PATTERNS["powers"]))
#: Files the author's id-keyed data lives in, as the rebuild rewrites them.
AUTHOR_FILES = ("name_choices.json", "lore_overrides.json", "campaigns.json", "regional_projects.json")


class Fates:
    """What becomes of each id the author keyed something by.

    ``pairs`` is new id -> previous id by bucket (:func:`carry`); ``before``
    the previous world's names and sites. An id is judged only when the
    previous world had a place under it: one it never had is left alone.
    """

    def __init__(self, pairs: Mapping[str, Mapping[str, str]], before: Optional[Mapping[str, Any]]):
        old_sites = (before or {}).get("sites") or {}
        cities = set(old_sites.get("cities") or {})
        capitals = {key for key in cities if key.startswith("C")}
        self.known = {bucket: set(old_sites.get(bucket) or {}) for bucket in ID_PATTERNS}
        self.known["cities"] = cities
        self.known["realms"] = capitals | set(old_sites.get("realm_seats") or {})
        self.names = (before or {}).get("names") or {}
        self.known["cultures"] = capitals | (self.known["realms"] & set(self.names.get("cultures") or {}))
        self.now = {bucket: {old: new for new, old in (rows or {}).items()} for bucket, rows in pairs.items()}
        # Natural regions are judged only when the rebuild could pair them
        # (a world saved without its region raster keeps what it has).
        regions = (self.names.get("etymology") or {}).get("physiography") or {}
        if "regions" in self.now:
            self.known["regions"] = self.known["lands"] = set(regions)
            self.now["lands"] = self.now["regions"]
        self.sites = old_sites

    def of(self, bucket: str, ident: Any) -> Tuple[str, Optional[str]]:
        """``("keep" | "move" | "release", the id it has now)``."""
        ident = str(ident)
        if (bucket not in ID_PATTERNS or not re.fullmatch(ID_PATTERNS[bucket], ident)
                or ident not in self.known.get(bucket, ())):
            return "keep", ident
        new = self.now.get(bucket, {}).get(ident)
        if new is None:
            return "release", None
        return ("keep" if new == ident else "move"), new

    def name(self, bucket: str, ident: str) -> str:
        if bucket in ("regions", "lands"):
            record = ((self.names.get("etymology") or {}).get("physiography") or {}).get(ident)
            name = record.get("name") if isinstance(record, Mapping) else None
            return name if isinstance(name, str) else ""
        name = (self.names.get(bucket) or {}).get(ident)
        return name if isinstance(name, str) else ""

    def site(self, bucket: str, ident: str) -> Optional[List[float]]:
        """Where the place stood, for the review to rank its neighbours by."""
        if bucket in ("realms", "cultures"):
            bucket = "realm_seats" if ident in (self.sites.get("realm_seats") or {}) else "cities"
        point = (self.sites.get(bucket) or {}).get(ident)
        return list(point) if isinstance(point, list) and len(point) == 2 else None


def _overlay_fate(fates: Fates, ident: Any) -> Tuple[str, Optional[str], str]:
    for bucket, pattern in OVERLAY_BUCKETS:
        if isinstance(ident, str) and re.fullmatch(pattern, ident):
            return (*fates.of(bucket, ident), bucket)
    return "keep", ident, ""


def _place_fate(fates: Fates, ident: Any) -> Tuple[str, Optional[str], str, str, Optional[str]]:
    """``(fate, id now, bucket, number, number now)`` of a gazetteer or overlay id.

    A campaign board card links a place by its gazetteer id (``rivers:R3``,
    ``lands:phys_0042``); a reveal, a quest or a pin by the overlay's own id
    (``t7``, ``P2``). The id it has now is in the same form.
    """
    kind, colon, number = str(ident).partition(":")
    if colon and kind in ID_PATTERNS:
        fate, new = fates.of(kind, number)
        return fate, (f"{kind}:{new}" if new is not None else None), kind, number, new
    fate, new, bucket = _overlay_fate(fates, ident)
    return fate, new, bucket, str(ident), new


#: Board link kinds that name a place the rebuild pairs; a realm link holds
#: the realm's own id (``C3``), the others a gazetteer or overlay id.
_BOARD_PLACES = {"place": None, "pin": None, "realm": "realms"}


def _follow_campaign_table(campaign: Dict[str, Any], fates: Fates,
                           moved: Callable[[str, str, str], None],
                           released_entry: Callable[..., None]) -> bool:
    """Re-key a campaign's quests and board links to their places' numbers now.

    A quest's place the rebuild did not find leaves the quest, as a reveal
    does. A board link to one stays on its card, marked ``released``, so the
    card says what it had pointed at and never opens whatever holds the
    number now; a later rebuild leaves a released link alone.
    """
    changed = False
    for quest in campaign.get("quests") or []:
        if not isinstance(quest, dict) or not isinstance(quest.get("feature_ids"), list):
            continue
        rows: List[Any] = []
        for ident in quest["feature_ids"]:
            fate, new, bucket, number, number_now = _place_fate(fates, ident)
            if fate == "move":
                moved(bucket, number, number_now)
                changed, ident = True, new
            elif fate == "release":
                released_entry("quest", bucket, number, owner=str(quest.get("title") or "")[:160])
                changed = True
                continue
            if ident not in rows:
                rows.append(ident)
        quest["feature_ids"] = rows
    board = campaign.get("board")
    for card in (board.get("cards") or []) if isinstance(board, dict) else []:
        if not isinstance(card, dict) or not isinstance(card.get("links"), list):
            continue
        for link in card["links"]:
            if not isinstance(link, dict) or link.get("released") or link.get("kind") not in _BOARD_PLACES:
                continue
            bucket = _BOARD_PLACES[link["kind"]]
            if bucket:
                fate, new = fates.of(bucket, link.get("id"))
                number, number_now = str(link.get("id")), new
            else:
                fate, new, bucket, number, number_now = _place_fate(fates, link.get("id"))
            if fate == "move":
                moved(bucket, number, number_now)
                link["id"] = new
                changed = True
            elif fate == "release":
                released_entry("board", bucket, number, owner=str(card.get("title") or "")[:160])
                link["released"] = True
                changed = True
    return changed


def _history_fate(fates: Fates, ident: Any) -> Tuple[str, Any, str, str]:
    """``(fate, id now, bucket, number)`` of a settlement (``s1``) or a realm
    as lore files it (``realm_4``, the names' ``C4``)."""
    realm = re.fullmatch(r"realm_(\d+)", str(ident or ""))
    if realm:
        number = f"C{realm.group(1)}"
        fate, new = fates.of("realms", number)
        return fate, (f"realm_{new[1:]}" if new is not None else None), "realms", number
    if isinstance(ident, str) and re.fullmatch(ID_PATTERNS["cities"], ident):
        return (*fates.of("cities", ident), "cities", ident)
    return "keep", ident, "", str(ident or "")


def _follow_history(world_dir: str, fates: Fates, moved: Callable[..., None],
                    released_entry: Callable[..., None], write: Callable[[str, Any], None]) -> None:
    """The author's history follows its places: the pins of Living History and
    a Chronicle event's dated map changes name settlements and realms by id.
    Left as they were, "Zhar'Azoth is renamed in 40" renamed whichever town
    took its number. One whose place is gone is taken out and listed."""
    def follow(record: Dict[str, Any], keys: Tuple[str, ...]) -> Tuple[bool, List[Tuple[str, str]]]:
        changed, gone = False, []
        for key in keys:
            fate, new, bucket, number = _history_fate(fates, record.get(key))
            if fate == "move":
                record[key], changed = new, True
                moved(bucket, number, fates.of(bucket, number)[1])
            elif fate == "release":
                gone.append((bucket, number))
        return changed, gone

    pins = _read(os.path.join(world_dir, "history_pins.json"))
    if isinstance(pins, dict) and isinstance(pins.get("pins"), list):
        changed, kept = False, []
        for pin in pins["pins"]:
            touched, gone = follow(pin, ("realm", "other", "settlement")) if isinstance(pin, dict) else (False, [])
            changed = changed or touched or bool(gone)
            for bucket, number in gone:
                released_entry("history_pin", bucket, number)
            if not gone:
                kept.append(pin)
        if changed:
            write("history_pins.json", {**pins, "pins": kept})

    chronicle = _read(os.path.join(world_dir, "historical_map.json"))
    if not isinstance(chronicle, dict):
        return
    changed = False
    lines = [chronicle, *(row for row in chronicle.get("branches") or [] if isinstance(row, dict))]
    for event in (event for line in lines for era in line.get("eras") or [] if isinstance(era, dict)
                  for event in era.get("events") or [] if isinstance(event, dict)):
        kept = []
        for row in event.get("state_changes") or []:
            touched, gone = follow(row, ("target_id", "realm_id")) if isinstance(row, dict) else (False, [])
            changed = changed or touched or bool(gone)
            for bucket, number in gone:
                released_entry("chronicle", bucket, number, owner=str(event.get("title") or "")[:160])
            if not gone:
                kept.append(row)
        if len(kept) != len(event.get("state_changes") or []):
            event["state_changes"] = kept
    if changed:
        write("historical_map.json", chronicle)


def _given_names(world_dir: str) -> Dict[Tuple[str, str], str]:
    """The author's own name for each place, by bucket and id."""
    given: Dict[Tuple[str, str], str] = {}
    choices = _read(os.path.join(world_dir, "name_choices.json"))
    entities = choices.get("entities") if isinstance(choices, dict) else None
    for key, choice in (entities.items() if isinstance(entities, dict) else ()):
        selected = choice.get("selected") if isinstance(choice, Mapping) else None
        if isinstance(selected, str) and selected:
            bucket, _, ident = str(key).partition(":")
            given[bucket, ident] = selected
    overrides = _read(os.path.join(world_dir, "lore_overrides.json"))
    renames = overrides.get("renames") if isinstance(overrides, dict) else None
    for bucket, rows in (renames.items() if isinstance(renames, dict) else ()):
        for ident, name in (rows.items() if isinstance(rows, dict) else ()):
            if isinstance(name, str) and name:
                given.setdefault((bucket, str(ident)), name)
    return given


def carry_author_data(world_dir: str, pairs: Mapping[str, Mapping[str, str]],
                      before: Optional[Mapping[str, Any]], *, hold: Any = None,
                      power_rows=None) -> Dict[str, Any]:
    """Re-key what the author keyed by id to the number its place has now.

    Chosen names, renames and written canon (``name_choices.json``,
    ``lore_overrides.json``), campaign reveals and regional-project features
    follow their place; what was written for a place the rebuild did not
    find is taken off its id and listed as released (``released_names`` for
    names, ``released_entries`` for the rest), for :func:`write_released`
    after the commit point. Scene links are only planned here (they live
    outside the world folder): :func:`remap_scene_links` writes them after
    the commit. Each file written before the commit is told to ``hold``, so
    a cancelled rebuild puts it back.
    """
    fates = Fates(pairs, before)
    report: Dict[str, Any] = {"moved": [], "released_names": [], "released_entries": [],
                              "scenes": [], "previous": read_released(world_dir)}

    def moved(bucket: str, ident: str, new: str) -> None:
        name = fates.name(bucket, ident)
        report["moved"].append(f"{bucket}:{ident} → {new}" + (f" ({name})" if name else ""))

    def released_name(bucket: str, ident: str, *, choice: Any = None, rename: Any = None) -> None:
        selected = choice.get("selected") if isinstance(choice, Mapping) else None
        name = selected if isinstance(selected, str) and selected else rename
        generated = fates.name(bucket, ident)
        report["released_names"].append({
            "bucket": bucket, "feature_id": ident, "name": name if isinstance(name, str) else generated,
            "choice": choice, "rename": rename if isinstance(rename, str) else None,
            "generated_fallback": generated, "released_by": "rebuild", "site": fates.site(bucket, ident)})

    # What the author called the place, read before the names are let go: a
    # note on Port Wren was kept under the name it was generated with.
    given = _given_names(world_dir)

    def released_entry(section: str, bucket: str, ident: str, **extra: Any) -> None:
        report["released_entries"].append({"section": section, "bucket": bucket, "feature_id": ident,
                                           "name": given.get((bucket, ident)) or fates.name(bucket, ident),
                                           "released_by": "rebuild",
                                           "site": fates.site(bucket, ident), **extra})

    def write(name: str, payload: Any) -> None:
        from .manifest import atomic_write_json
        atomic_write_json(os.path.join(world_dir, name), payload)
        if hold is not None:
            hold.wrote(name)

    # Name choices: cities:t7 and the like.
    choices = _read(os.path.join(world_dir, "name_choices.json"))
    if isinstance(choices, dict) and isinstance(choices.get("entities"), dict):
        kept, moving, changed = {}, {}, False
        for key, choice in choices["entities"].items():
            bucket, _, ident = str(key).partition(":")
            fate, new = fates.of(bucket, ident)
            if fate == "keep":
                kept[key] = choice
            elif fate == "move":
                moving[f"{bucket}:{new}"] = choice
                moved(bucket, ident, new)
                changed = True
            else:
                released_name(bucket, ident, choice=choice)
                changed = True
        if changed:
            # A moved choice lands on its place's number, over anything the
            # author keyed to a number the previous world never had.
            choices["entities"] = {**kept, **moving}
            write("name_choices.json", choices)

    # Lore overrides: renames by id, and the canon sections keyed by id.
    overrides = _read(os.path.join(world_dir, "lore_overrides.json"))
    if isinstance(overrides, dict):
        from .power_places import authored_pairs, power_id
        changed = False
        renames = overrides.get("renames")
        if power_rows and (overrides.get("places_of_power") or (renames or {}).get("powers")):
            known, authored = authored_pairs(*power_rows)
            fates.known["powers"].update(known)
            fates.now.setdefault("powers", {}).update({old: new for new, old in authored.items()})
        if isinstance(renames, dict):
            for bucket, rows in list(renames.items()):
                if not isinstance(rows, dict):
                    continue
                kept, moving = {}, {}
                for key, value in rows.items():
                    ident = (power_id(key) or key) if bucket == "powers" else key
                    fate, new = fates.of(bucket, ident)
                    if fate == "keep":
                        kept[key] = value
                    elif fate == "move":
                        moving[new] = value
                        moved(bucket, str(ident), new)
                        changed = True
                    else:
                        released_name(bucket, str(ident), rename=value)
                        changed = True
                renames[bucket] = {**kept, **moving}
        for section, bucket in OVERRIDE_SECTIONS:
            rows = overrides.get(section)
            if not isinstance(rows, dict):
                continue
            kept, moving = {}, {}
            for key, entry in rows.items():
                prefix = f"{bucket}:" if str(key).startswith(f"{bucket}:") else ""
                ident = str(key)[len(prefix):]
                if bucket == "powers":
                    ident = power_id(ident) or ident
                fate, new = fates.of(bucket, ident)
                if fate == "keep":
                    kept[key] = entry
                elif fate == "move":
                    moving[f"{prefix}{new}"] = entry
                    moved(bucket, ident, new)
                    changed = True
                else:
                    released_entry(section, bucket, ident, entry=entry)
                    changed = True
            overrides[section] = {**kept, **moving}
        market_choices = overrides.get("markets")
        if isinstance(market_choices, dict) and isinstance(market_choices.get("town_specialties"), dict):
            kept, moving = {}, {}
            for ident, entry in market_choices["town_specialties"].items():
                fate, new = fates.of("cities", ident)
                if fate == "keep":
                    kept[ident] = entry
                elif fate == "move":
                    moving[new] = entry
                    moved("cities", ident, new)
                    changed = True
                else:
                    released_entry("markets.town_specialties", "cities", ident, entry=entry)
                    changed = True
            market_choices["town_specialties"] = {**kept, **moving}
        # The author's arms for a town are keyed by its settlement id, and a
        # province's by its seat's (``province_t23``, world/provinces.py), so
        # both follow the town, through a rebuild and a resolution upgrade
        # alike (the upgrade's re-simulation hands over through here).
        arms = overrides.get("arms")
        if isinstance(arms, dict) and isinstance(arms.get("places"), dict):
            kept, moving = {}, {}
            for ident, spec in arms["places"].items():
                prefix = "province_" if str(ident).startswith("province_") else ""
                seat = str(ident)[len(prefix):]
                fate, new = fates.of("cities", seat)
                if fate == "keep":
                    kept[ident] = spec
                elif fate == "move":
                    moving[prefix + new] = spec
                    moved("cities", seat, new)
                    changed = True
                else:
                    released_entry("arms.places", "cities", seat, entry=spec)
                    changed = True
            arms["places"] = {**kept, **moving}
        # A province's name and description are keyed by its seat too, and a
        # deeper division's by its level and seat (``d2_t45``,
        # world/divisions.py); a manor's seat is no town's and stays as it is.
        province_settings = overrides.get("provinces")
        if isinstance(province_settings, dict) and isinstance(province_settings.get("edits"), dict):
            kept, moving = {}, {}
            for ident, edit in province_settings["edits"].items():
                match = re.fullmatch(r"(province_|d\d+_)(.+)", str(ident))
                prefix, seat = (match.group(1), match.group(2)) if match else ("", str(ident))
                fate, new = fates.of("cities", seat) if match else ("keep", seat)
                if fate == "keep":
                    kept[ident] = edit
                elif fate == "move":
                    moving[prefix + new] = edit
                    moved("cities", seat, new)
                    changed = True
                else:
                    released_entry("provinces.edits", "cities", seat, entry=edit, prefix=prefix)
                    changed = True
            province_settings["edits"] = {**kept, **moving}
        if changed:
            write("lore_overrides.json", overrides)

    # The author's lettering corrections on the atlas plates, keyed by the
    # place's id (world/atlas_label_edits.py). A correction for a place the
    # rebuild did not find is let go: a name moved by hand would otherwise
    # be set over whatever now holds the number.
    from . import atlas_label_edits
    lettering = _read(os.path.join(world_dir, atlas_label_edits.FILENAME))
    if isinstance(lettering, dict):
        carried, changes = atlas_label_edits.carry(lettering, fates.of)
        for fate, ref, ref_now in changes:
            bucket, _, ident = ref.partition(":")
            if fate == "move":
                moved(bucket, ident, ref_now.partition(":")[2])
            else:
                released_entry("atlas_labels", bucket, ident)
        if changes:
            write(atlas_label_edits.FILENAME, carried)

    # The author's edits to the plates themselves (world/atlas_plate_edits.py):
    # a settlement's stamp, a stamp linked to a place, a plate framed on one.
    from . import atlas_plate_edits
    plate_edits = _read(os.path.join(world_dir, atlas_plate_edits.FILENAME))
    if isinstance(plate_edits, dict):
        carried, changes = atlas_plate_edits.carry(plate_edits, fates.of)
        for fate, ref, ref_now in changes:
            bucket, _, ident = ref.partition(":")
            if fate == "move":
                moved(bucket, ident, ref_now.partition(":")[2])
            else:
                released_entry("atlas_plates", bucket, ident)
        if changes:
            write(atlas_plate_edits.FILENAME, carried)

    # Campaign reveals and regional-project features: lists of overlay ids;
    # a campaign's quests and board links too.
    for name, collection, field, section in (
            ("campaigns.json", "campaigns", "revealed_feature_ids", "campaign"),
            ("regional_projects.json", "projects", "inherited_feature_ids", "region")):
        data = _read(os.path.join(world_dir, name))
        if not isinstance(data, dict) or not isinstance(data.get(collection), list):
            continue
        changed = False
        for item in data[collection]:
            if not isinstance(item, dict):
                continue
            if collection == "campaigns" and _follow_campaign_table(item, fates, moved, released_entry):
                changed = True
            if not isinstance(item.get(field), list):
                continue
            rows = []
            for ident in item[field]:
                fate, new, bucket = _overlay_fate(fates, ident)
                if fate == "move":
                    moved(bucket, ident, new)
                    changed = True
                    ident = new
                elif fate == "release":
                    released_entry(section, bucket, ident,
                                   owner=str(item.get("name") or item.get("title") or item.get("id") or "")[:160])
                    changed = True
                    continue
                if ident not in rows:
                    rows.append(ident)
            item[field] = rows
            # A campaign's discovery snapshots hold the reveals as they were;
            # restoring one after the rebuild must reveal the same places.
            # A vanished place is dropped from them quietly: the live reveal
            # above already reports it.
            for snapshot in item.get("snapshots") or [] if collection == "campaigns" else []:
                state = snapshot.get("state") if isinstance(snapshot, dict) else None
                if not isinstance(state, dict) or not isinstance(state.get(field), list):
                    continue
                kept_ids: List[Any] = []
                for ident in state[field]:
                    fate, new, _bucket = _overlay_fate(fates, ident)
                    if fate == "release":
                        changed = True
                        continue
                    if fate == "move":
                        changed = True
                        ident = new
                    if ident not in kept_ids:
                        kept_ids.append(ident)
                state[field] = kept_ids
        if changed:
            write(name, data)

    _follow_history(world_dir, fates, moved, released_entry, write)
    report["scenes"] = _scene_moves(world_dir, fates, released_entry, moved)
    # A town's city follows its number (world/city_world.py); planned here,
    # its folder moved after the commit, as the scene links are.
    from .city_world import plan_moves
    report["cities"] = plan_moves(world_dir, lambda ident: fates.of("cities", ident),
                                  lambda ident: fates.name("cities", ident))
    for move in report["cities"]:
        if move["fate"] == "move":
            moved("cities", move["was"], move["now"])
        elif move["fate"] == "release":
            released_entry("city", "cities", move["was"])
    # Author cultures follow the naming ids they were hung on. Absent
    # overlay: nothing is written (world/culture_tree.py carry).
    from .culture_tree import carry as carry_culture_tree
    culture_moves = carry_culture_tree(world_dir, fates)
    if culture_moves:
        report["culture_tree"] = culture_moves
    return report


def _scene_moves(world_dir: str, fates: Fates, released_entry: Callable[..., None],
                 moved: Callable[[str, str, str], None]) -> List[Dict[str, Any]]:
    """The scene links that point at this world by an id that changed."""
    from .manifest import load_manifest
    manifest = load_manifest(world_dir) or {}
    world_id = manifest.get("id")
    if not world_id:
        return []
    try:
        from . import scene_projects
        folders = sorted(scene_projects.root().glob("scene_*"))
    except (OSError, ValueError):
        return []
    out = []
    for folder in folders:
        try:
            item = scene_projects.metadata(folder)
        except (OSError, ValueError, TypeError):
            continue
        link = item.get("link") or {}
        if not isinstance(link, dict) or link.get("world_id") != world_id:
            continue
        new_link, changed = dict(link), False
        fate, new, bucket = _overlay_fate(fates, link.get("feature_id") or "")
        if fate == "move":
            new_link["feature_id"] = new
            moved(bucket, link["feature_id"], new)
            changed = True
        elif fate == "release":
            new_link["feature_id"], new_link["feature_name"] = "", ""
            released_entry("scene", bucket, link["feature_id"], owner=str(item.get("name") or "")[:160],
                           scene_id=folder.name)
            changed = True
        article = str(link.get("article_id") or "")
        bucket, _, ident = article.partition(":")
        if bucket and ident:
            fate, new = fates.of(bucket, ident)
            if fate == "move":
                new_link["article_id"] = f"{bucket}:{new}"
                moved(bucket, ident, new)
                changed = True
            elif fate == "release":
                new_link["article_id"], new_link["article_name"] = "", ""
                released_entry("scene", bucket, ident, owner=str(item.get("name") or "")[:160],
                               scene_id=folder.name)
                changed = True
        if changed:
            out.append({"folder": str(folder), "was": link, "link": new_link})
    return out


def remap_scene_links(moves: Iterable[Mapping[str, Any]]) -> int:
    """Write the scene links :func:`carry_author_data` planned; after the commit.

    A scene whose link changed since it was read is left alone.
    """
    from pathlib import Path
    from . import scene_projects
    from .manifest import atomic_write_json
    from .map_documents import synchronized
    written = 0

    @synchronized
    def _write(move: Mapping[str, Any]) -> bool:
        folder = Path(move["folder"])
        item = scene_projects.metadata(folder)
        if item.get("link") != move["was"]:
            return False
        item["link"] = move["link"]
        item["link_revision"] = int(item.get("link_revision", 0)) + 1
        atomic_write_json(str(folder / "scene.json"), item)
        return True

    for move in moves:
        try:
            written += bool(_write(move))
        except (OSError, ValueError, TypeError):
            continue
    return written


RELEASED_FILE = "world_name_reconciliation.json"


def read_released(world_dir: str) -> Dict[str, List[Dict[str, Any]]]:
    """The released names and entries the world's review still holds."""
    value = _read(os.path.join(world_dir, RELEASED_FILE))
    out: Dict[str, List[Dict[str, Any]]] = {"released_names": [], "released_entries": []}
    if isinstance(value, dict):
        for key in out:
            out[key] = [row for row in (value.get(key) or []) if isinstance(row, dict)] \
                if isinstance(value.get(key), list) else []
    return out


def _author_named(row: Mapping[str, Any]) -> bool:
    rename = row.get("rename")
    choice = row.get("choice")
    selected = choice.get("selected") if isinstance(choice, Mapping) else None
    return (isinstance(rename, str) and bool(rename)) or (isinstance(selected, str) and bool(selected))


def review_waiting(world_dir: str) -> Dict[str, int]:
    """How many names and notes wait in the review, and how many of those
    are renamed capitals the finer grid left unpaired."""
    held = read_released(world_dir)
    names, entries = held["released_names"], held["released_entries"]
    capitals = 0
    for row in names:
        ident = str(row.get("feature_id") or "")
        if row.get("bucket") == "cities" and ident.startswith("C") and _author_named(row):
            capitals += 1
    return {"waiting": len(names) + len(entries), "capitals": capitals}


def write_released(world_dir: str, report: Mapping[str, Any], named: Mapping[str, Any]) -> Optional[str]:
    """Write the released-names review after the commit point.

    Rows released by earlier rebuilds stay until a name is carried again by
    something of its kind (given back, or drawn again), so a name is never
    lost between rebuilds; a review with nothing in it is not written.
    """
    from .manifest import atomic_write_json
    previous = report.get("previous") or {}
    names, entries, seen = [], [], set()
    for row in [*previous.get("released_names", []), *report.get("released_names", [])]:
        bucket, ident, name = row.get("bucket") or "cities", str(row.get("feature_id") or ""), row.get("name")
        if not isinstance(name, str) or not name or (bucket, ident, name.casefold()) in seen:
            continue
        held = {value.casefold() for value in (named.get(bucket) or {}).values() if isinstance(value, str)}
        if name.casefold() in held:
            continue
        seen.add((bucket, ident, name.casefold()))
        names.append({**row, "bucket": bucket})
    for row in [*previous.get("released_entries", []), *report.get("released_entries", [])]:
        key = json.dumps(row, sort_keys=True, default=str)
        if key in seen:
            continue
        seen.add(key)
        entries.append(row)
    if not names and not entries:
        return None
    path = os.path.join(world_dir, RELEASED_FILE)
    atomic_write_json(path, {"version": 1, "released_names": names, "released_entries": entries})
    return path


def _slots(count: int, wanted: Mapping[int, int]) -> List[int]:
    """Which current position (1-based) goes in each slot.

    Each position asks for the slot it held; a slot outside the list, or
    already given, is not granted. Everything else fills the free slots in its
    placement order, so a list that lost one entry moves one entry, not every
    entry after the gap.
    """
    slots: List[Optional[int]] = [None] * count
    placed = set()
    for index, slot in wanted.items():
        if 1 <= slot <= count and slots[slot - 1] is None:
            slots[slot - 1] = index
            placed.add(index)
    rest = iter(index for index in range(1, count + 1) if index not in placed)
    return [slot if slot is not None else next(rest) for slot in slots]


def seat_order(seats: List[Mapping[str, Any]], cradles: int, previous: Optional[Mapping[str, Any]],
               grid: Any, radius_km: float = EARTH_KM, *,
               previous_rows: Optional[int] = None) -> Optional[List[int]]:
    """The order that gives each minor realm whose seat is still the same place its old number.

    ``seats`` is the realm builder's seat list (capitals first, which keep
    their order); ``previous`` the saved ``realm_seats`` sites. Returns the
    current index (0-based) for each final position, or None to keep the
    order as it is. ``previous_rows`` is the grid the seats were placed on,
    so an upgrade matches them within the coarser grid's reach, as it does
    settlements (:func:`settlement_reach_km`).
    """
    old = {key: point for key, point in (previous or {}).items()
           if str(key)[:1] == "C" and str(key)[1:].isdigit() and int(str(key)[1:]) > cradles}
    if not old or len(seats) <= cradles:
        return None
    now = {f"C{index}": point for index, seat in enumerate(seats[cradles:], cradles + 1)
           for point in [_cell(grid, seat.get("row"), seat.get("col"))] if point}
    pairs = pair_settlements(old, now, settlement_reach_km(grid, radius_km, {"grid_rows": previous_rows}),
                             radius_km)
    minors = len(seats) - cradles
    wanted = {int(new[1:]) - cradles: int(old_id[1:]) - cradles for new, old_id in pairs.items()}
    order = list(range(cradles)) + [cradles + slot - 1 for slot in _slots(minors, wanted)]
    return None if order == list(range(len(seats))) else order


def fallen_hearths(before: Optional[Mapping[str, Any]],
                   settlement_pairs: Mapping[str, str], hearths: int) -> Dict[str, List[float]]:
    """The previous hearths whose number another hearth now has: id -> where its capital stood.

    Capitals keep their order, so a hearth whose capital moved is still its
    number, wherever it now stands. But when the hearths themselves change --
    an edit re-ranks the cradles and one stops being a founding hearth -- the
    next hearth's capital is paired to that number and the old hearth's realm
    has no number at all: a raise ended Ghuluzbad (2.1% of the land) while its
    capital stood. It is a realm still, and the realm builder seats it as a
    minor realm (Settlements.previous_hearths). ``hearths`` is how many
    there are now: a number past them is gone too.
    """
    cities = ((before or {}).get("sites") or {}).get("cities") or {}
    paired = {old_id for new_id, old_id in settlement_pairs.items()
              if new_id[:1] == "C" and old_id[:1] == "C"}
    taken = {new_id for new_id, old_id in settlement_pairs.items()
             if new_id[:1] == "C" and old_id[:1] == "C" and new_id != old_id}
    return {key: point for key, point in cities.items()
            if key[:1] == "C" and key[1:].isdigit() and key not in paired
            and (key in taken or int(key[1:]) > hearths)}


def previous_seat_ids(seats: List[Mapping[str, Any]], cradles: int,
                      previous: Optional[Mapping[str, Any]], grid: Any,
                      radius_km: float = EARTH_KM, *,
                      previous_rows: Optional[int] = None) -> Dict[int, str]:
    """The realm id each minor seat had in the previous world, by seat index.

    Paired as :func:`carry` pairs the minor realms (every previous seat
    against every seat now, within the settlement reach), so what the author
    set on a realm before the rebuild finds the realm the names follow.
    """
    now = {f"C{index}": point for index, seat in enumerate(seats[cradles:], cradles + 1)
           for point in [_cell(grid, seat.get("row"), seat.get("col"))] if point}
    if not previous or not now:
        return {}
    pairs = pair_settlements(dict(previous), now, settlement_reach_km(
        grid, radius_km, {"grid_rows": previous_rows}), radius_km)
    return {int(new[1:]) - 1: old_id for new, old_id in pairs.items()}


def write_sites(world_dir: str, sites: Mapping[str, Any], story_seed: int,
                grid_rows: Optional[int] = None) -> str:
    """Save where every named place stands, and the grid it was placed on.

    ``grid_rows`` lets the next rebuild see a resolution upgrade coming:
    the reach a place may move is measured on the coarser grid then
    (:func:`settlement_reach_km`)."""
    path = os.path.join(world_dir, SITES_FILE)
    record = {"schema_version": SCHEMA_VERSION, "story_seed": int(story_seed), "sites": sites}
    if grid_rows:
        record["grid_rows"] = int(grid_rows)
    with replacing(path, if_changed=True) as temporary:
        with open(temporary, "w", encoding="utf-8") as handle:
            json.dump(record, handle)
    return path


def _read(path: str) -> Any:
    from .manifest import load_json
    try:
        return load_json(path)
    except (OSError, ValueError):
        return None


def previous(world_dir: str) -> Optional[Dict[str, Any]]:
    """The names and sites of the world as it stands, before a rebuild.

    Read before the rebuild writes anything. ``story_seed`` is the seed those
    names were drawn with: a world whose story seed has since changed asked
    for new names and gets them.
    """
    names = _read(os.path.join(world_dir, "world_names.generated.json"))
    if not isinstance(names, dict):
        return None
    saved = _read(os.path.join(world_dir, SITES_FILE))
    rows = None
    if isinstance(saved, dict) and saved.get("schema_version") == SCHEMA_VERSION:
        sites, seed = saved.get("sites") or {}, saved.get("story_seed")
        rows = saved.get("grid_rows")
    else:
        registry = _read(os.path.join(world_dir, "name_registry.json"))
        sites = _gazetteer_sites(world_dir)
        seed = registry.get("seed") if isinstance(registry, dict) else None
    return {"names": names, "sites": sites, "story_seed": seed, "grid_rows": rows}


def applies(before: Optional[Mapping[str, Any]], story_seed: int) -> bool:
    """Whether the saved names were drawn for this story seed."""
    if not before:
        return False
    seed = before.get("story_seed")
    return seed is None or int(seed) == int(story_seed)


def _gazetteer_sites(world_dir: str) -> Dict[str, Dict[str, List[float]]]:
    try:
        from .gazetteer import build_gazetteer_index
        index = build_gazetteer_index(world_dir)
    except Exception:  # noqa: BLE001 - an older world without one keeps nothing
        return {}
    sites: Dict[str, Dict[str, List[float]]] = {}
    for entry in index.get("entries") or []:
        bucket, _, ident = str(entry.get("id") or "").partition(":")
        point = _pair(entry.get("lat"), entry.get("lon"))
        if bucket == "realms":
            bucket = "realm_seats"      # the gazetteer puts a realm at its seat
        if bucket and ident and point and bucket in ("cities", "realm_seats", *REACH_KM):
            sites.setdefault(bucket, {})[ident] = point
    return sites


#: A flat world's sheet while its peoples are placed and named
#: (:func:`on_sheet`): (width km, height km, whether it wraps). Unset on a
#: globe or a disc, where every distance below is a great circle.
_SHEET: contextvars.ContextVar = contextvars.ContextVar("name_continuity_sheet", default=None)


@contextlib.contextmanager
def on_sheet(grid: Any):
    """Measure every pairing below on a flat world's plane while inside.

    A site is saved in frame degrees on a flat world too
    (world/planar_grid.py), so the same files serve both; only the distance
    between two of them differs: straight km across the sheet, the nearest
    way round on a torus, instead of a great circle. Outside a flat world
    (``grid.plane`` unset) nothing changes.
    """
    if not getattr(grid, "plane", False):
        yield
        return
    token = _SHEET.set((float(grid.width_km), float(grid.height_km), bool(grid.wraps), getattr(grid, "wraps_y", grid.wraps)))
    try:
        yield
    finally:
        _SHEET.reset(token)


def _km(a: List[float], b: List[float], radius: float) -> float:
    sheet = _SHEET.get()
    if sheet is not None:
        width, height, wraps, wraps_y = sheet
        east = (b[1] - a[1]) / 360.0 * width
        north = (b[0] - a[0]) / 180.0 * height
        if wraps:
            east -= width * round(east / width)
        if wraps_y:
            north -= height * round(north / height)
        return math.hypot(east, north)
    p1, p2 = math.radians(a[0]), math.radians(b[0])
    dl = math.radians(((b[1] - a[1] + 180.0) % 360.0) - 180.0)
    h = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2.0 * radius * math.asin(min(1.0, math.sqrt(h)))


def _match(before: Mapping[str, List[float]], after: Mapping[str, List[float]],
           reach: float, radius: float) -> Dict[str, str]:
    """New id -> previous id, one to one, nearest pairs first."""
    pairs = sorted((_km(point, old, radius), new, previous_id)
                   for new, point in after.items() for previous_id, old in before.items())
    taken_new, taken_old, out = set(), set(), {}
    for distance, new, previous_id in pairs:
        if distance > reach:
            break
        if new in taken_new or previous_id in taken_old:
            continue
        out[new] = previous_id
        taken_new.add(new)
        taken_old.add(previous_id)
    return out


def carry(before: Mapping[str, Any], named: Dict[str, Any], sites: Mapping[str, Any],
          *, radius_km: float = EARTH_KM, settlement_reach: float = 0.0,
          settlement_pairs: Optional[Mapping[str, str]] = None,
          feature_pairs: Optional[Mapping[str, Mapping[str, str]]] = None,
          redraw: Optional[Callable[[str, str], Optional[Tuple[str, Mapping[str, Any]]]]] = None,
          reserve: Optional[Callable[[Iterable[str]], None]] = None,
          spoken: Optional[Iterable[str]] = None,
          retongued: bool = False,
          seat_moves: Optional[Mapping[str, List[float]]] = None) -> Dict[str, Any]:
    """Carry the previous generated names onto ``named`` in place; say what moved.

    ``seat_moves`` (previous realm id -> where its seat stands now) is the
    realm builder's for a minor realm whose capital was gone and which took
    another town of its homeland as its seat, and for a hearth that is a
    hearth no longer and is seated as a minor realm
    (Settlements.seat_successors): the realm is still the one it was, and
    pairs at its new seat. A town that seated a minor realm and is now a
    hearth's capital gives that hearth's realm the minor realm's name.

    ``spoken`` is the tongues the rebuilt world names in. A name in a tongue
    it no longer speaks is not carried: an author who forbade Motu, or
    allowed only their own tongue, asked for those names to go, and carrying
    them kept every one (620 of 620 on a Sketch world, all still Motu).
    The rebuild passes it only when the author changed what they asked of
    the tongues (:func:`carried_tongues`); None carries a name in any tongue.
    ``retongued`` says the families the world may name in changed since the
    last build (:func:`families_changed`): then a place whose own tongue
    changed is named again in its new one too, so a realm that now speaks the
    newly allowed family is called something in it. An ordinary rebuild
    leaves ``retongued`` off and every name held, whichever hearth a sculpt
    happened to tip into a neighbour's speech.

    ``settlement_pairs`` (new id -> previous id) is :func:`keep_places`'s
    pairing; without it settlements are paired here, within
    ``settlement_reach`` km (0: the same cell only). Minor realms pair by
    their seats the same way. ``feature_pairs`` (by bucket) is
    :func:`keep_features`'s; a bucket without one is paired here, nearest
    first within its kind's reach. ``reserve`` is
    told the carried names before anything is redrawn, so a redraw cannot land
    on one of them; ``redraw(bucket, id)`` returns a fresh ``(name,
    etymology)`` or None.

    The returned ``pairs`` are the whole pairing by bucket (new id ->
    previous id), whether or not a name was carried: a realm's is its
    capital's or its seat's. A founding culture follows that realm even if
    its capital becomes a minor seat.
    """
    old_names = before.get("names") or {}
    old_sites = before.get("sites") or {}
    etymology = named.setdefault("etymology", {})
    old_etymology = old_names.get("etymology") or {}
    carried: Dict[str, Dict[str, str]] = {}
    speaks = set(spoken) if spoken is not None else None

    def unspoken(bucket: str, old_id: str) -> bool:
        if speaks is None:
            return False
        record = (old_etymology.get(bucket) or {}).get(old_id)
        if not isinstance(record, Mapping) and bucket in HEARTH_BUCKETS:
            # A people is named from its capital, in its capital's tongue.
            record = (old_etymology.get("cities") or {}).get(old_id)
            if record is None:
                # A former hearth may now seat a minor realm. Its seat's
                # record still identifies the tongue that named its people.
                record = (old_etymology.get("realms") or {}).get(old_id)
        lang = record.get("lang") if isinstance(record, Mapping) else None
        return bool(lang) and lang not in speaks

    def retongue(bucket: str, new_id: str, old_id: str) -> bool:
        if not retongued:
            return False
        # A people is named from its capital, in its capital's tongue; a
        # realm seated in a town has a record of its own as well.
        sources = ("cities", bucket) if bucket in HEARTH_BUCKETS else (bucket,)
        return any(speech_changed(retongued, (old_etymology.get(source) or {}).get(old_id),
                                  (etymology.get(source) or {}).get(new_id))
                   for source in sources)

    def take(bucket: str, new_id: str, old_id: str, *, inherited: bool = False) -> None:
        old = (old_names.get(bucket) or {}).get(old_id)
        if not isinstance(old, str) or not old or not isinstance(named.get(bucket), dict) \
                or (new_id not in named[bucket] and not inherited) or new_id in carried.get(bucket, {}) \
                or old_id in carried.get(bucket, {}).values() or unspoken(bucket, old_id) \
                or retongue(bucket, new_id, old_id):
            return
        named[bucket][new_id] = old
        record = (old_etymology.get(bucket) or {}).get(old_id)
        if isinstance(record, Mapping) and isinstance(etymology.get(bucket), dict):
            etymology[bucket][new_id] = copy.deepcopy(dict(record))
        carried.setdefault(bucket, {})[new_id] = old_id

    if isinstance(old_names.get("world"), str) and old_names["world"] \
            and not unspoken("world", "world") and not retongue("world", "world", "world"):
        named["world"] = old_names["world"]
        if isinstance(old_etymology.get("world"), (Mapping, dict)):
            etymology["world"] = copy.deepcopy(old_etymology["world"])

    # Settlements: the same place, whatever its id now is. A place the author
    # named, now or then, keeps the name they gave it.
    if settlement_pairs is None:
        settlement_pairs = pair_settlements(old_sites.get("cities") or {}, sites.get("cities") or {},
                                            settlement_reach, radius_km)
    authored = set((sites.get("authored") or {}).get("cities") or ())
    authored_before = set((old_sites.get("authored") or {}).get("cities") or ())
    pairs: Dict[str, Dict[str, str]] = {"cities": dict(settlement_pairs), "realms": {}, "cultures": {}}
    seat_at = {tuple(point): key for key, point in (old_sites.get("realm_seats") or {}).items()}
    for new_id, old_id in settlement_pairs.items():
        if new_id not in authored and old_id not in authored_before:
            take("cities", new_id, old_id)
        # What belongs to a capital carries while the capital stands where it
        # stood, even if the capitals were numbered in another order.
        if new_id.startswith("C") and old_id.startswith("C"):
            pairs["realms"][new_id] = old_id
            take("realms", new_id, old_id)
        elif new_id.startswith("C"):
            # A town that seated a minor realm is a founding hearth's capital
            # now: the realm rules on as the hearth's, under its own name.
            seat_id = seat_at.get(tuple((old_sites.get("cities") or {}).get(old_id) or ()))
            if seat_id:
                pairs["realms"][new_id] = seat_id
                take("realms", new_id, seat_id)
    # A minor realm is its seat's.
    old_seats = {key: point for key, point in {**(old_sites.get("realm_seats") or {}),
                                               **(seat_moves or {})}.items()
                 if key not in pairs["realms"].values()}
    for new_id, old_id in pair_settlements(old_seats, sites.get("realm_seats") or {},
                                           settlement_reach, radius_km).items():
        pairs["realms"][new_id] = old_id
        take("realms", new_id, old_id)
    # Fresh names include a culture only for founding capitals. When a
    # hearth survives as a minor seat, its realm still has the same people.
    for new_id, old_id in pairs["realms"].items():
        if old_id in (old_names.get("cultures") or {}):
            pairs["cultures"][new_id] = old_id
            for bucket in ("cultures", "peoples", "demonyms"):
                take(bucket, new_id, old_id, inherited=True)
    # Features: the nearest previous one of the same kind within reach.
    for bucket, reach in REACH_KM.items():
        matched = (feature_pairs or {}).get(bucket)
        if matched is None:
            matched = _match(old_sites.get(bucket) or {}, sites.get(bucket) or {}, reach, radius_km)
        pairs[bucket] = dict(matched)
        for new_id, old_id in matched.items():
            take(bucket, new_id, old_id)
            if bucket == "rivers" and old_id in (old_names.get("rivers_far") or {}) \
                    and (carried.get("rivers") or {}).get(new_id) == old_id \
                    and isinstance(named.get("rivers_far"), dict):
                named["rivers_far"][new_id] = old_names["rivers_far"][old_id]

    # A freshly drawn name may now repeat one carried elsewhere: redraw it.
    held_names = {named[bucket][key] for bucket, keys in carried.items() for key in keys}
    held = {name.casefold() for name in held_names}
    if reserve is not None:
        reserve(held_names)
    # A name is drawn from its place's number, so a new place that took the
    # number of one that is gone drew that place's name too -- a town 400 km
    # away became Cuiledor, and every link to Cuiledor opened it. A new place
    # gets a new name. Capitals are left alone: C1 is the first hearth's
    # capital wherever it now stands, and its realm and people are named by it.
    # A name the author gave is theirs wherever its number now falls: a story
    # pin kept its number and its name, and used to read as a new place that
    # had drawn a vanished one's name, so the rebuild renamed "Lantern
    # Observatory" to a generated name and no search found it.
    by_author = {bucket: set(keys or ()) for bucket, keys in (sites.get("authored") or {}).items()}
    vacated = {(bucket, key) for bucket in ("cities", *REACH_KM)
               for key, name in (named.get(bucket) or {}).items()
               if key not in pairs.get(bucket, {}) and not key.startswith("C")
               and key not in authored and key not in by_author.get(bucket, ())
               and isinstance(name, str)
               and isinstance((old_names.get(bucket) or {}).get(key), str)
               and old_names[bucket][key].casefold() == name.casefold()}
    # A minor realm is named from its number too: a new seat in an ended
    # realm's number took its name, and "Shadow of Skarnkarak" stood 6,000 km
    # from the land it had ruled. A hearth's realm is its capital's, as above.
    vacated |= {("realms", key) for key, name in (named.get("realms") or {}).items()
                if key in (sites.get("realm_seats") or {}) and key not in pairs["realms"]
                and isinstance(name, str)
                and isinstance((old_names.get("realms") or {}).get(key), str)
                and old_names["realms"][key].casefold() == name.casefold()}
    redrawn, repeated = 0, 0
    for bucket in ("cities", "realms", *REACH_KM):
        rows = named.get(bucket)
        if not isinstance(rows, dict):
            continue
        for key, name in list(rows.items()):
            if key in (carried.get(bucket) or {}) or not isinstance(name, str) \
                    or (bucket == "powers" and key in by_author.get(bucket, ())):
                continue
            if name.casefold() in held or (bucket, key) in vacated:
                fresh = redraw(bucket, key) if redraw else None
                if fresh:
                    rows[key] = fresh[0]
                    if isinstance(etymology.get(bucket), dict):
                        etymology[bucket][key] = dict(fresh[1])
                    redrawn += 1
                else:
                    repeated += 1
    _in_step(named)
    counts = {bucket: len(rows) for bucket, rows in carried.items()}
    totals = {bucket: len(named[bucket]) for bucket in counts if isinstance(named.get(bucket), dict)}
    return {"carried": counts, "of": totals, "redrawn": redrawn, "repeated": repeated,
            "pairs": pairs}


def summit_pairs(range_pairs: Mapping[str, str]) -> Dict[str, str]:
    """The summits paired by their ranges' pairing (new id -> previous id):
    ``S<i>`` is range ``M<i>``'s (world/names.name_peaks)."""
    return {f"S{new_id[1:]}": f"S{old_id[1:]}" for new_id, old_id in range_pairs.items()}


def carry_peaks(before: Optional[Mapping[str, Any]], named: Dict[str, Any],
                range_pairs: Mapping[str, str], *, spoken: Optional[Iterable[str]] = None,
                retongued: Any = False) -> int:
    """Each summit keeps its previous generated name while its range is the
    same range (``range_pairs``, :func:`carry`'s); returns how many kept one.

    Summits are named last of all, after the natural regions, so their draws
    take whatever the pass has left: a ridge raised on one continent renamed
    a summit 8,000 km away on another, in the Tongues page and on the map.
    ``spoken`` and ``retongued`` are :func:`carry`'s: a summit in a tongue
    the author no longer allows, or whose ground now speaks a newly allowed
    family, keeps its fresh name.
    """
    old_names = (before or {}).get("names") or {}
    old_peaks = old_names.get("peaks") or {}
    old_etymology = (old_names.get("etymology") or {}).get("peaks") or {}
    peaks = named.get("peaks")
    if not isinstance(peaks, dict) or not isinstance(old_peaks, Mapping):
        return 0
    etymology = named.setdefault("etymology", {}).setdefault("peaks", {})
    speaks = set(spoken) if spoken is not None else None
    kept = 0
    for new_id, old_id in summit_pairs(range_pairs).items():
        name = old_peaks.get(old_id)
        record = old_etymology.get(old_id)
        if new_id not in peaks or not isinstance(name, str) or not name:
            continue
        lang = record.get("lang") if isinstance(record, Mapping) else None
        if speaks is not None and lang and lang not in speaks:
            continue
        if retongued and speech_changed(retongued, record, etymology.get(new_id)):
            continue
        peaks[new_id] = name
        if isinstance(record, Mapping):
            etymology[new_id] = copy.deepcopy(dict(record))
        kept += 1
    sync_site_names(named)
    return kept


def sync_site_names(named: Dict[str, Any]) -> None:
    """Seas, enclosed waters, lakes and summits are listed twice: by id
    (``O2``) and as sites the atlas and gazetteer label. Site i is feature i
    (a summit's site says its id); make each site say the name its feature
    has now."""
    for listing, bucket, prefix in (("ocean_sites", "oceans", "O"), ("water_sites", "waters", "W"),
                                    ("lake_sites", "lakes", "K")):
        rows = named.get(bucket) or {}
        for index, record in enumerate(named.get(listing) or [], 1):
            if isinstance(record, dict) and isinstance(rows.get(f"{prefix}{index}"), str):
                record["name"] = rows[f"{prefix}{index}"]
    # A summit's site carries its own id (``S27``), not its place in the list.
    peaks = named.get("peaks") or {}
    for record in named.get("peak_sites") or []:
        if isinstance(record, dict) and isinstance(peaks.get(record.get("id")), str):
            record["name"] = peaks[record["id"]]


def _in_step(named: Dict[str, Any]) -> None:
    """The lists that repeat a name say the name it has now."""
    sync_site_names(named)
    cities = named.get("cities") or {}
    for tongue in (named.get("tongues") or {}).values():
        if isinstance(tongue, dict) and isinstance(tongue.get("hearth_ids"), list):
            tongue["hearth_names"] = [cities.get(ident, f"Hearth {str(ident)[1:]}")
                                      for ident in tongue["hearth_ids"]]


#: The kind of name each bucket draws, when its etymology does not say.
KIND_BY_BUCKET = {"cities": "city", "realms": "realm", "continents": "continent", "ranges": "range",
                  "rivers": "river", "lakes": "lake", "waters": "bay", "oceans": "sea",
                  "deserts": "desert", "powers": "desert"}


def speech_changed(retongued: Any, before: Any, after: Any) -> bool:
    """Whether a place's name is drawn again because its tongue changed.

    ``retongued`` is True when the families the world may name in changed
    (any place whose tongue changed), or the set of nations whose language
    the author changed (:func:`retongued`): then only a place named under
    one of those nations' choices, before or now, whose tongue changed.
    """
    if not retongued or not isinstance(before, Mapping) or not isinstance(after, Mapping):
        return False
    before_lang, after_lang = before.get("lang"), after.get("lang")
    if not (before_lang and after_lang) or before_lang == after_lang:
        return False
    if retongued is True:
        return True
    return before.get("realm_tongue") in retongued or after.get("realm_tongue") in retongued


def retongued(before: Optional[Mapping[str, Any]], forge: Any) -> Any:
    """What a rebuild names again for a changed tongue: True when the
    world's families changed (:func:`families_changed`), else the nations
    whose language the author changed since the last names
    (world/realm_tongues.py), an empty set when none did."""
    if families_changed(before, forge):
        return True
    from .realm_tongues import changed
    applied = (getattr(forge, "language_intent", None) or {}).get("realm_tongues") or {}
    return frozenset(changed((before or {}).get("names"), applied))


def families_changed(before: Optional[Mapping[str, Any]], forge: Any) -> bool:
    """Whether the families the world may name in changed since its names
    were drawn (a family allowed, forbidden or given back)."""
    previous = (((before or {}).get("names") or {}).get("language_intent") or {}).get(
        "available_families")
    current = (getattr(forge, "language_intent", None) or {}).get("available_families")
    if previous is None or current is None:
        return False
    return set(previous) != set(current)


def _language_request(intent: Mapping[str, Any]) -> Tuple[Any, ...]:
    """What the author asked of the world's tongues, out of a language intent:
    the family pool, how the families relate, how many, and each realm's ask."""
    asks = sorted((str(row.get("requested_family")), str(row.get("request_mode")))
                  for row in intent.get("assignments") or []
                  if isinstance(row, Mapping) and row.get("requested_family"))
    return (sorted(intent.get("available_families") or []), intent.get("relation"),
            list(intent.get("requested_range") or []), asks)


def language_request_changed(before: Optional[Mapping[str, Any]], forge: Any) -> bool:
    """Whether the author changed what they asked of the tongues since the
    names were drawn: a family allowed or forbidden, the families' relation
    or range, or a realm's own family."""
    previous = ((before or {}).get("names") or {}).get("language_intent")
    current = getattr(forge, "language_intent", None)
    if not isinstance(previous, Mapping) or not isinstance(current, Mapping):
        return False
    return _language_request(previous) != _language_request(current)


def carried_tongues(before: Optional[Mapping[str, Any]], forge: Any) -> Optional[set]:
    """The tongues a carried name may be in, or None for any.

    A name in a tongue the world no longer speaks is not carried when the
    author asked for that (:func:`language_request_changed`): one who forbade
    Motu wants the Motu names gone. When they asked for nothing new, a family
    can still fall silent on its own: the family count follows the hearths'
    geography, so an island raised in the open sea that moved one capital
    3,500 km away took a Quick world from five language regions to four, and
    every name in the silent family -- towns, rivers, lakes, deserts and
    regions on every continent -- was drawn again: 121 names moved, 13 once
    they are held. They stay, as a place's name stays when a sculpt tips its
    hearth into a neighbour's speech.
    """
    if forge is None or not language_request_changed(before, forge):
        return None
    return spoken_by(forge)


def spoken_by(forge: Any) -> set:
    """The tongues a NameForge names in: its hearths' and its old tongue."""
    every = getattr(forge, "languages_in_use", None)
    tongues = {getattr(lang, "key", None) for lang in
               (every() if callable(every) else getattr(forge, "hearth_lang", None) or [])}
    ancient = getattr(forge, "ancient", None)
    if ancient is not None:
        tongues.add(getattr(ancient, "key", None))
    tongues.discard(None)
    return tongues


def forge_hands(forge: Any) -> Tuple[Callable[[Iterable[str]], None],
                                     Callable[[str, str], Optional[Tuple[str, Mapping[str, Any]]]]]:
    """``reserve`` and ``redraw`` for :func:`carry`, drawing from a NameForge."""
    every = getattr(forge, "languages_in_use", None)
    tongues = {lang.key: lang for lang in
               (every() if callable(every) else [*getattr(forge, "hearth_lang", []), forge.ancient])}

    def reserve(names: Iterable[str]) -> None:
        record = getattr(forge, "_record_collision_event", None)
        # A rebuild commonly supplies a set. A reservation batch precedes all
        # redraws, so its order is immaterial to collisions but must be stable
        # for the next process to recognize the same history.
        for name in sorted(names):
            forge._names.add(name)
            spine, opening = forge._shape({"name": name, "stem": name})
            forge._skeletons.add(spine)
            forge._openings.add(opening)
            alikes = getattr(forge, "_alikes", None)
            if alikes is not None:
                alikes.add(name)
            if record is not None:
                record("reserve", name, spine, opening)

    def redraw(bucket: str, key: str, draw: Any = None) -> Optional[Tuple[str, Mapping[str, Any]]]:
        record = (forge.etymology.get(bucket) or {}).get(key) or {}
        kind = record.get("kind") or KIND_BY_BUCKET.get(bucket, "city")
        tongue = tongues.get(record.get("lang"), forge.ancient)
        fresh = forge._fresh(tongue, ("continuity", bucket, key if draw is None else draw), kind)
        return (fresh["name"], fresh) if fresh else None

    return reserve, redraw
