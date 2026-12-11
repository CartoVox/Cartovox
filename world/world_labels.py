"""The names on the World map, set as vectors at every zoom.

The continent and region viewers letter their maps from
``world/continent_labels.py``: each name ranked, placed once for every zoom,
clear of every other name at each zoom it shows at, curved names set along
their own river or range. The World map had no such names; its looks were
pictures, and only the political maps carried realm and town names (the lore
overlay). This module gives the World map the same lettering, from what a
saved world already holds:

* oceans and the seas and bays the coast encloses (``ocean_sites``,
  ``water_sites``), lettered on the water;
* continents, in spaced capitals over their land;
* mountain ranges, along the crest of the range (the high ground the atlas
  plates name, numbered the same way);
* rivers, along their lower course, where the atlas names them;
* lakes and deserts, over their own ground;
* the summits of the high ranges (``peak_sites``), beside a mark on the
  peak, each with its height when the author asks for heights;
* the largest natural regions of the lowlands and uplands (physiography),
  in spaced capitals, where the room the other names leave allows, as the
  author edited them (world/own_regions.py: a hidden or merged region is
  not named, a repainted one is named over its new ground);
* the author's own regions -- a West Coast, an old kingdom's bounds -- set
  along the region's long axis over land and sea alike, their type sized
  by area;
* the settlements, beside a mark: the realms' capitals from a close look,
  then the larger towns, then the rest, each class deeper than the last
  and the most important of a class first, so zooming in reveals towns
  between the names already shown. Where the Landmarks overlay draws the
  towns, the viewer leaves these out (web/map-names.js).

The World map shows few names at whole-world zoom and more as it is
zoomed: rivers, regions and lakes too small to hold a name at one zoom are
named at the next, down to the deepest label zoom.
The names are the world's current ones: the summary's, with the name
registry's canonical form laid over it, so an author's rename shows.

Nothing of the world is written; the placement is held in memory per
world and revision.
"""
from __future__ import annotations

from collections import OrderedDict
import hashlib
import json
import math
import os
import threading
from typing import Any, Dict, List, Mapping, Optional, Tuple

import numpy as np

from . import continent_labels

#: Bumped whenever the features or their placement change.
#: 2: placed round the date line (continent_labels.place ``wrap``).
#: 3: the high ranges' summits, by name and, if asked, height.
#: 4: type sized by rank within each kind (``_rank_sizes``).
#: 5: the largest natural regions, in spaced capitals.
#: 6: the author's own regions, and natural regions as edited; region type
#:    sized by area.
#: 7: no name under READABLE_PX; summits set from SUMMIT_PX.
#: 8: settlements, and more rivers, regions and lakes for the deeper zooms.
#: 9: names for every saved continent number, including kept numbers beyond eight.
#: 10: keep continent labels on their own land when the usual anchor will not fit.
#: 11: compact Fit lettering follows thin continents and clears open-water shores.
#: 12: retain a saved rename when a registry still holds the generated label.
#: 13: rivers numbered as their names are (hydrology_export.saved_named_rivers).
#: 14: a name enlarged for its rank never shows a zoom later for it (plain_size).
VERSION = 14
#: Natural regions lettered on the World map: the largest this many, each
#: at least this large; a smaller one first shows at a deeper zoom, where
#: its ground holds its name. A mountain or desert region is its range's or
#: its desert's, named as those are.
REGION_LIMIT = 160
REGION_NAMED_ELSEWHERE = frozenset(("range", "desert"))
REGION_MIN_KM2 = 60000.0
#: Their priority: after every other kind the World map names but the
#: smallest waters, so a region's name takes the room the others leave.
REGION_PRIORITY = 58.0
#: Kinds whose type is sized by rank, and the largest's and the least's
#: share of their kind's size (continent_labels.STYLES).
RANKED_SIZE_KINDS = frozenset(("ocean", "sea", "bay", "continent", "range", "river", "lake",
                               "desert", "peak", "region", "author_region"))
#: The author's own regions: above the rivers and lakes, below the ranges,
#: since an author drew each one to be read.
AUTHOR_REGION_PRIORITY = 74.0
AUTHOR_REGION_LIMIT = 120
RANK_SIZE_RANGE = (1.2, 0.9)
#: The smallest type the World map sets (px at the zoom a name is placed
#: for): the 1.0 audit read its summits at about 9 px. Every name is placed
#: at its own size, so a larger one takes its room and the collision rules
#: still keep names apart.
READABLE_PX = 11.0
#: A summit's type before its rank sizes it: the continent maps' point size
#: is set for their closer view; on the whole world the high peaks are read
#: from 13 px down to READABLE_PX.
SUMMIT_PX = 11.0
#: How a summit's height is written after its name, by unit system.
HEIGHT_UNITS = {"metric": (1.0, "m"), "imperial": (3.28083989501312, "ft")}
#: Every saved file the names are read from.
DEPENDENCIES = ("world_data.npz", "world_summary.json", "hydrology_graph.json",
                "name_registry.json", "physiography.json", "own_regions.json",
                "world_lore.json")
#: Rivers named on the World map, largest first; the lesser show deeper,
#: where their course is long enough on screen to hold the name.
RIVER_LIMIT = 120
#: Ranges: the high ground the atlas plates name (world/atlas._draw_labels).
RANGE_FLOOR_M = 1800.0
RANGE_MIN_KM2 = 25000.0
RANGE_LIMIT = 40
#: A lake smaller than this is not lettered on the World map.
LAKE_MIN_KM2 = 1500.0
#: Settlements on the World map, by class: the shallowest label zoom the
#: class's first shows at (deeper by rank, continent_labels._size_zoom) and
#: its priority. Below the physical names that span the land, so a town
#: takes the room they leave rather than pushing a river's name deeper.
PLACE_ZOOM = {"capital": 2, "city": 2, "town": 3}
PLACE_PRIORITY = {"capital": 70.0, "city": 56.0, "town": 40.0}
#: Towns named on the World map, best sited first.
TOWN_LIMIT = 400
#: How the water bodies' own kinds are lettered.
WATER_KINDS = {"sea": "sea", "bay": "bay", "gulf": "bay", "bight": "bay",
               "strait": "strait", "sound": "sound", "cove": "cove"}
_LOCK = threading.Lock()
_PLACED: "OrderedDict[Tuple[str, str], Dict[str, Any]]" = OrderedDict()
_HELD = 4


def revision(world_dir: str) -> str:
    """The identity of what the names are placed from."""
    from .freshness import input_stamp
    records = input_stamp(world_dir, DEPENDENCIES)
    return hashlib.sha256(json.dumps((VERSION, continent_labels.STYLES.get("ocean"), records),
                                     default=str).encode()).hexdigest()[:24]


def current_names(world_dir: str, summary: Mapping[str, Any]) -> Dict[str, Any]:
    """The summary's names with the registry's canonical forms over them."""
    from .manifest import read_json
    names = json.loads(json.dumps(summary.get("names") or {}))
    registry = read_json(os.path.join(world_dir, "name_registry.json"), {}) or {}
    continent_ids = {f"L{row['number']}" for row in summary.get("continent_bounds") or []
                     if isinstance(row, Mapping) and row.get("number") is not None}
    for record in (registry.get("records") or []) if isinstance(registry, dict) else []:
        if not isinstance(record, dict):
            continue
        bucket, ident = str(record.get("type") or ""), str(record.get("feature_id") or "")
        canonical = record.get("canonical")
        if not canonical:
            continue
        table = names.get(bucket)
        if (record.get("status", "generated") == "generated" and canonical == record.get("generated")
                and isinstance(table, dict) and table.get(ident)):
            # Older saves can have the author's name in the summary while
            # the registry still repeats the original name.
            continue
        if bucket == "continents" and ident in continent_ids:
            names.setdefault(bucket, {})[ident] = str(canonical)
        elif isinstance(names.get(bucket), dict) and ident in names[bucket]:
            names[bucket][ident] = str(canonical)
    # The sites carry their names too: follow the registry there as well.
    for bucket, sites in (("oceans", "ocean_sites"), ("waters", "water_sites"),
                          ("lakes", "lake_sites")):
        table = names.get(bucket) or {}
        prefix = {"oceans": "O", "waters": "W", "lakes": "K"}[bucket]
        for index, site in enumerate(names.get(sites) or [], 1):
            if isinstance(site, dict) and f"{prefix}{index}" in table:
                site["name"] = table[f"{prefix}{index}"]
    # A summit's site carries its own id.
    peaks = names.get("peaks") or {}
    for site in names.get("peak_sites") or []:
        if isinstance(site, dict) and site.get("id") in peaks:
            site["name"] = peaks[site["id"]]
    return names


def height_text(height_m: float, units: str = "metric") -> str:
    """A summit's height as the World map writes it after its name."""
    factor, unit = HEIGHT_UNITS.get(units, HEIGHT_UNITS["metric"])
    return f"{int(round(float(height_m) * factor)):,} {unit}"


def _flat(rows, cols, width: int) -> np.ndarray:
    return (np.asarray(rows, dtype=np.int64) * width + np.asarray(cols, dtype=np.int64))


def _cell_of(lat: float, lon: float, shape: Tuple[int, int]) -> Tuple[float, float]:
    height, width = shape
    row = (90.0 - float(lat)) / 180.0 * height - 0.5
    col = (float(lon) + 180.0) / 360.0 * width - 0.5
    return (float(np.clip(row, 0, height - 1)), float(np.clip(col, 0, width - 1)))


def _site_cell(site: Mapping[str, Any], shape: Tuple[int, int]) -> Optional[Tuple[float, float]]:
    """Where a named site stands: its saved cell, or the cell of its
    latitude and longitude for a site written with only those (an import's
    or an author's water). None when it says neither, rather than a 400 for
    the whole map's names."""
    if site.get("row") is not None and site.get("col") is not None:
        return (site["row"], site["col"])
    if site.get("lat") is not None and site.get("lon") is not None:
        return _cell_of(site["lat"], site["lon"], shape)
    return None


def _feature(fid: str, kind: str, name: str, anchor, *, rank: int, cells=None, path=None,
             extent: Optional[float] = None, size_cells: int = 0) -> Dict[str, Any]:
    feature = {"id": fid, "kind": kind, "name": {"name": str(name)}, "rank": int(rank),
               "anchor": [float(anchor[0]), float(anchor[1])], "size_cells": int(size_cells)}
    if cells is not None:
        feature["cells"] = np.asarray(cells, dtype=np.int64)
    if path is not None:
        feature["path"] = [[round(float(r), 2), round(float(c), 2)] for r, c in path]
    if extent is not None:
        feature["extent_cells"] = float(extent)
    return feature


def _river_run(path, shape: Tuple[int, int], culvert=None) -> List[Tuple[float, float]]:
    """The lower three quarters of a river's longest unbroken run, as cells.

    A run breaks where the river crosses the date line or goes under built
    ground; the name is set on the lower river, where the eye follows it to
    the sea (world/atlas._draw_labels)."""
    height, width = shape
    runs, current, last = [], [], None
    for flat in np.asarray(path, dtype=np.int64).reshape(-1):
        row, col = divmod(int(flat), width)
        if culvert is not None and culvert[row, col]:
            if current:
                runs.append(current)
            current, last = [], None
            continue
        if last is not None and abs(col - last) > width // 2:
            runs.append(current)
            current = []
        current.append((float(row), float(col)))
        last = col
    if current:
        runs.append(current)
    if not runs:
        return []
    run = max(runs, key=len)
    run = run[len(run) // 4:]
    from .labels import _smooth_polyline
    return [(float(r), float(c)) for r, c in _smooth_polyline(run, window=5)]


def world_features(world_dir: str, heights: Optional[str] = None
                   ) -> Tuple[List[Dict[str, Any]], np.ndarray]:
    """Every named physical feature of a saved world as a label candidate
    feature (``continent_labels.candidates``), and the land mask.
    ``heights`` (a unit system) writes each summit's height after its name."""
    from .analysis import CONTINENT_MIN_AREA_KM2, label_components, numbered
    from .continent_features import spine_path
    from .hydrology_export import saved_named_rivers
    from .labels import component_interior_points
    from .manifest import read_json
    from .river_courses import course_stretches, numbered_courses
    from .sphere import Grid

    summary = read_json(os.path.join(world_dir, "world_summary.json"), {}) or {}
    config = read_json(os.path.join(world_dir, "world_config.json"), {}) or {}
    names = current_names(world_dir, summary)
    with np.load(os.path.join(world_dir, "world_data.npz")) as data:
        elevation = np.asarray(data["elevation"], dtype=np.float32)
        land = np.asarray(data["land"], dtype=bool)
        culvert = (np.asarray(data["channel_exclusion_mask"], dtype=bool)
                   if "channel_exclusion_mask" in data.files else None)
    shape = land.shape
    height, width = shape
    grid = Grid(width, height, float(config.get("radius_km", 6371.0)))
    cell_km = float(grid.dlat_km)
    order = names.get("feature_order") or {}
    out: List[Dict[str, Any]] = []

    # Oceans: as far across as their open water reaches from the shore.
    for index, site in enumerate(names.get("ocean_sites") or [], 1):
        at = _site_cell(site, shape)
        if not site.get("name") or at is None:
            continue
        reach = float(site.get("shore_distance_km") or 1000.0)
        out.append(_feature(f"O{index}", "ocean", site["name"], at,
                            rank=index, extent=2.0 * reach / cell_km))
    for index, site in enumerate(names.get("water_sites") or [], 1):
        at = _site_cell(site, shape)
        if not site.get("name") or at is None:
            continue
        across = math.sqrt(max(float(site.get("area_km2") or 0.0), 1.0)) / cell_km
        kind = WATER_KINDS.get(str(site.get("kind") or "bay"), "bay")
        out.append(_feature(f"W{index}", kind, site["name"], at,
                            rank=index, extent=across * 1.2))
    for index, site in enumerate(names.get("lake_sites") or [], 1):
        area = float(site.get("area_km2") or 0.0)
        at = _site_cell(site, shape)
        if not site.get("name") or area < LAKE_MIN_KM2 or at is None:
            continue
        out.append(_feature(f"K{index}", "lake", site["name"], at,
                            rank=index, extent=math.sqrt(area) / cell_km * 1.4))

    # Continents, numbered as every reader numbers them.
    _labels, comps = label_components(grid, land, min_area_km2=CONTINENT_MIN_AREA_KM2)
    for number, comp in numbered(comps, order.get("continents")):
        name = (names.get("continents") or {}).get(f"L{number}")
        if not name:
            continue
        cells = np.asarray(comp["cells"])
        points = component_interior_points(cells, shape, n=1)
        if not points:
            continue
        out.append(_feature(f"L{number}", "continent", name, points[0][:2], rank=number,
                            cells=_flat(cells[:, 0], cells[:, 1], width),
                            size_cells=len(cells)))

    # Ranges, along the crest of the high ground.
    range_names = names.get("ranges") or {}
    if range_names:
        _labels, ranges = label_components(grid, land & (elevation > RANGE_FLOOR_M),
                                           min_area_km2=RANGE_MIN_KM2)
        for number, comp in numbered(ranges, order.get("ranges"), RANGE_LIMIT):
            name = range_names.get(f"M{number}")
            cells = np.asarray(comp["cells"])
            if not name or len(cells) < 8:
                continue
            flat = _flat(cells[:, 0], cells[:, 1], width)
            line = spine_path(flat, shape)
            points = component_interior_points(cells, shape, n=1)
            anchor = points[0][:2] if points else (cells[0][0], cells[0][1])
            out.append(_feature(f"M{number}", "range", name, anchor, rank=number,
                                cells=flat, path=line if len(line) >= 2 else None,
                                size_cells=len(cells)))

    # Summits, highest first, beside a mark on the peak.
    peaks = sorted((site for site in names.get("peak_sites") or []
                    if isinstance(site, dict) and site.get("name") and _site_cell(site, shape)),
                   key=lambda site: (-float(site.get("height_m") or 0.0), str(site.get("id"))))
    for rank, site in enumerate(peaks, 1):
        text = str(site["name"])
        if heights:
            text = f"{text} {height_text(site.get('height_m') or 0.0, heights)}"
        out.append(_feature(str(site["id"]), "peak", text, _site_cell(site, shape),
                            rank=rank))

    # The largest natural regions, over their own ground (an author's
    # rename shows: the registry's canonical name, or the region's own).
    from .own_regions import effective_natural_regions
    regions = effective_natural_regions(world_dir)
    renamed = {str(record.get("feature_id")): str(record.get("canonical"))
               for record in ((read_json(os.path.join(world_dir, "name_registry.json"), {}) or {})
                              .get("records") or [])
               if isinstance(record, dict) and record.get("type") == "regions"
               and record.get("canonical")}
    chosen = sorted((row for row in regions if isinstance(row, dict) and row.get("name")
                     and row.get("naming_kind") not in REGION_NAMED_ELSEWHERE
                     and float(row.get("area_km2") or 0.0) >= REGION_MIN_KM2
                     and isinstance(row.get("centroid"), dict)),
                    key=lambda row: (-float(row["area_km2"]), str(row.get("id"))))[:REGION_LIMIT]
    for rank, row in enumerate(chosen, 1):
        centre = row["centroid"]
        anchor = _cell_of(centre.get("latitude_deg", 0.0), centre.get("longitude_deg", 0.0), shape)
        if isinstance(row.get("anchor"), dict):
            # A region the author repainted is named on its own ground.
            anchor = (float(row["anchor"]["row"]), float(row["anchor"]["col"]))
        if not land[int(round(anchor[0])), int(round(anchor[1]))]:
            continue
        out.append(_feature(str(row["id"]), "region", renamed.get(str(row["id"]), row["name"]),
                            anchor, rank=rank,
                            extent=math.sqrt(float(row["area_km2"])) / cell_km))

    out.extend(_author_region_features(world_dir, shape))

    # Rivers, on their lower course.
    river_names = names.get("rivers") or {}
    hydro = saved_named_rivers(world_dir, land) if river_names else None
    if hydro is not None:
        for number, course in numbered_courses(hydro, order.get("rivers"), RIVER_LIMIT):
            name = river_names.get(f"R{number}")
            if not name:
                continue
            stretches = course_stretches(hydro, course)
            run = _river_run(stretches[0], shape, culvert) if stretches else []
            if len(run) < 4:
                continue
            middle = run[len(run) // 2]
            out.append(_feature(f"R{number}", "river", name, middle, rank=number, path=run))

    # Deserts, over their own ground.
    desert_sites = ((read_json(os.path.join(world_dir, "name_sites.json"), {}) or {})
                    .get("sites") or {}).get("deserts") or {}
    areas = {int(row.get("rank", 0)): float(row.get("area_km2") or 0.0)
             for row in summary.get("deserts") or [] if isinstance(row, dict)}
    for ident, name in (names.get("deserts") or {}).items():
        site = desert_sites.get(ident)
        if not name or not isinstance(site, (list, tuple)) or len(site) < 2:
            continue
        number = int(str(ident).lstrip("D") or 0)
        area = areas.get(number, 0.0)
        if area <= 0.0:
            continue
        out.append(_feature(ident, "desert", name, _cell_of(site[0], site[1], shape),
                            rank=number, extent=math.sqrt(area) / cell_km))
    return out, land


def _author_region_features(world_dir: str, shape: Tuple[int, int]) -> List[Dict[str, Any]]:
    """The author's own regions, largest first, each along its long axis.

    A region across the map's seam is named over its ground, not along a
    line that would run the long way round the world."""
    from .continent_features import spine_path
    from .own_region_maps import home_features
    from .own_regions import own_masks, own_regions
    try:
        masks = own_masks(world_dir)
    except (OSError, ValueError, KeyError):
        return []
    rows = sorted((row for row in own_regions(world_dir) if row.get("area_km2") and row.get("anchor")),
                  key=lambda row: (-float(row["area_km2"]), row["id"]))[:AUTHOR_REGION_LIMIT]
    # A region world's regions are named from its home map, where a region
    # may lie inside one cell of the planet (world/own_region_maps.py).
    home = home_features(world_dir, shape)
    height, width = shape
    out = []
    for rank, row in enumerate(rows, 1):
        found = home.get(row["id"])
        if found is not None:
            out.append(_feature(row["id"], "author_region", row["name"], found["anchor"], rank=rank,
                                path=found["path"], extent=found["extent_cells"]))
            continue
        mask = masks.get(row["id"])
        if mask is None or mask.shape != tuple(shape):
            continue
        rows_, cols = np.nonzero(mask)
        flat = _flat(rows_, cols, width)
        seam = cols.min() == 0 and cols.max() == width - 1
        line = spine_path(flat, shape) if len(flat) >= 8 and not seam else []
        anchor = (float(row["anchor"]["row"]), float(row["anchor"]["col"]))
        out.append(_feature(row["id"], "author_region", row["name"], anchor, rank=rank,
                            cells=flat, path=line if len(line) >= 2 else None,
                            size_cells=len(flat)))
    return out


def world_places(world_dir: str, shape: Tuple[int, int]) -> List[Dict[str, Any]]:
    """The settlements as place candidates (``continent_labels.candidates``):
    each realm's capital, the founding hearths and regional centres as
    cities, and the best-sited towns, ranked within their class by how well
    they are sited; their names the registry's."""
    from .manifest import read_json
    from .provinces import capitals, settlements
    summary = read_json(os.path.join(world_dir, "world_summary.json"), {}) or {}
    lore = read_json(os.path.join(world_dir, "world_lore.json"), {}) or {}
    names = current_names(world_dir, summary)
    rows = settlements(summary, names)
    seats = capitals(lore if isinstance(lore, Mapping) else {}, summary, names) if rows else {}
    by_class: Dict[str, List[Dict[str, Any]]] = {"capital": [], "city": [], "town": []}
    for row in rows:
        cls = "capital" if row["id"] in seats else "city" if row["tier"] < 2 else "town"
        by_class[cls].append(row)
    out: List[Dict[str, Any]] = []
    for cls, members in by_class.items():
        members.sort(key=lambda row: (-row["score"], row["id"]))
        if cls == "town":
            members = members[:TOWN_LIMIT]
        for rank, row in enumerate(members, 1):
            out.append({"id": f"place:{row['id']}", "class": cls, "name": row["name"],
                        "cell": list(_cell_of(row["lat"], row["lon"], shape)), "rank": rank})
    return out


def _rank_sizes(candidates: List[Dict[str, Any]]) -> None:
    """Type sized by importance within each kind, as an atlas sets it: the
    largest ocean, river or range a fifth larger than its kind's type, the
    least a tenth smaller, the rest between by rank (half-pixel steps); a
    summit from SUMMIT_PX, and none smaller than READABLE_PX."""
    counts: Dict[str, int] = {}
    for candidate in candidates:
        counts[candidate["kind"]] = counts.get(candidate["kind"], 0) + 1
    for candidate in candidates:
        if candidate["kind"] == "peak":
            candidate["size"] = max(float(candidate["size"]), SUMMIT_PX)
        if candidate["kind"] in RANKED_SIZE_KINDS:
            # Its kind's own size, which a name enlarged for its rank falls
            # back to where the enlargement alone would show it a zoom later
            # (continent_labels.place).
            candidate["plain_size"] = max(float(candidate["size"]), READABLE_PX)
            spread = max(counts[candidate["kind"]] - 1, 1)
            share = min(max(int(candidate["rank"]) - 1, 0), spread) / spread
            size = float(candidate["size"]) * (RANK_SIZE_RANGE[0] - (RANK_SIZE_RANGE[0] - RANK_SIZE_RANGE[1]) * share)
            candidate["size"] = round(size * 2.0) / 2.0
        candidate["size"] = max(float(candidate["size"]), READABLE_PX)


def clean_heights(value: Any) -> Optional[str]:
    """The unit system a request asks summit heights in, or None for none."""
    text = str(value or "").strip().lower()
    if text in ("", "0", "false", "off", "none"):
        return None
    return text if text in HEIGHT_UNITS else "metric"


def placed_names(world_dir: str, heights: Optional[str] = None) -> Dict[str, Any]:
    """The world's names placed for every label zoom, held per revision;
    ``heights`` (a unit system) sets each summit's height after its name,
    which takes room, so it is a placement of its own."""
    stamp = revision(world_dir)
    if heights:
        stamp = hashlib.sha256(f"{stamp}|{heights}".encode()).hexdigest()[:24]
    key = (os.path.realpath(world_dir), stamp)
    with _LOCK:
        if key in _PLACED:
            _PLACED.move_to_end(key)
            return _PLACED[key]
    features, land = world_features(world_dir, heights)
    shape = land.shape
    candidates = continent_labels.candidates(features, world_places(world_dir, shape), shape)
    for candidate in candidates:
        if candidate["kind"] == "place":
            # Settlements show from a closer look than on a continent map,
            # each class a zoom deeper than the last (PLACE_ZOOM).
            cls = candidate["class"]
            style_priority = continent_labels.PLACE_STYLES[cls][3]
            candidate["zoom"] = PLACE_ZOOM[cls]
            candidate["priority"] = round(PLACE_PRIORITY[cls] + (candidate["priority"] - style_priority), 3)
        elif candidate["kind"] == "region":
            # The continent maps' region is a top-level name; on the whole
            # world it is the last of the land's, below its rivers and lakes.
            candidate["priority"] = round(REGION_PRIORITY + candidate["priority"] / 100.0, 3)
        elif candidate["kind"] == "author_region":
            candidate["priority"] = round(AUTHOR_REGION_PRIORITY + candidate["priority"] / 100.0, 3)
    _rank_sizes(candidates)
    candidates.sort(key=lambda c: (-c["priority"], c["id"]))
    # The world is round: names either side of the date line are placed
    # as neighbours, and none is set over the map's seam.
    placed = continent_labels.place(candidates, shape, land, wrap=True, fit_continents=True)
    placed = {**placed, "revision": stamp, "shape": list(shape),
              "fit_labels": continent_labels.fit_world_names(placed, candidates, land)}
    with _LOCK:
        _PLACED[key] = placed
        while len(_PLACED) > _HELD:
            _PLACED.popitem(last=False)
    return placed


def labels_at(world_dir: str, zoom: int, heights: Optional[str] = None) -> Dict[str, Any]:
    """What the World map draws at one label zoom: every name shown there,
    positioned as fractions of the whole world (x across from 180° W, y down
    from the north pole); summits with their heights when ``heights``."""
    if isinstance(zoom, bool) or not isinstance(zoom, int) or not 0 <= zoom <= continent_labels.MAX_ZOOM:
        raise ValueError(f"label zoom must be an integer from 0 to {continent_labels.MAX_ZOOM}")
    placed = placed_names(world_dir, heights)
    shape = tuple(placed["shape"])
    fit = placed["fit_labels"].get(zoom)
    labels = ([continent_labels.drawn(label, zoom, shape) for label in fit] if fit is not None
              else continent_labels.tile_labels(placed, shape, zoom))
    return {"revision": placed["revision"], "zooms": placed["zooms"], "zoom": zoom,
            "frame": {"width": shape[1], "height": shape[0]}, "labels": labels}
