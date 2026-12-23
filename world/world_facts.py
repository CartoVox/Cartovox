"""World facts: the records and statistics of one saved world, in tables.

What an author asks of a finished world -- the tallest and most prominent
peaks, the longest rivers and how much water they carry, the largest basins
and lakes, how much of the land each biome and climate holds, the hottest,
coldest, wettest, driest and windiest places, and, for its peoples, how much
ground and how many residents each realm and province holds and what its
markets trade -- gathered in one read for the World facts panel.

Everything is read from the saved world: the cell archive, the summary, the
hydrology graph and the lore. Nothing is invented. Where the model does not
compute something (settlement populations, demand, production, wealth, the
spread of a faith) the section says so in one line instead of showing a
number. Two things are computed here because no saved file holds them: the
prominence of every summit (world/prominence.py) and the area of each Köppen
climate (world/koppen.py classifies on request).

Values are canonical metric units; each column names a unit kind that the
panel converts to the author's units (web/units.js). Names are the
canonical ones -- the summary's ``names`` and the lore, with the author's
renames already applied.

The result is cached in-process until any file it reads changes.
"""

from __future__ import annotations

import math
import os
import re
import threading
import time
from collections import OrderedDict
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

import numpy as np

from .analysis import (CONTINENT_MIN_AREA_KM2, ISLAND_MIN_AREA_KM2,
                       LANDMASS_LIST_MIN_AREA_KM2, landmasses_by_area)
from .manifest import load_manifest, read_json
from .ui_text import Figure, Joined, Text

SCHEMA_VERSION = 1

#: A summit stands for a mountain of its own when it rises at least this far
#: above its key col (the usual threshold for a "P300" summit list).
DISTINCT_PEAK_PROMINENCE_M = 300.0
#: How many rows each ranked list keeps.
PEAK_ROWS = 40
RIVER_ROWS = 60
BASIN_ROWS = 30
LAKE_ROWS = 60
LANDMASS_ROWS = 40
#: Extreme places are kept this far apart, so the hottest ten are ten places
#: and not ten neighbouring cells of one desert.
EXTREME_SPACING_KM = 500.0
EXTREME_ROWS = 8

SOURCES = (
    "world_data.npz", "world_summary.json", "world_lore.json",
    "hydrology_graph.json", "world_config.json", "world.json",
    "provinces.json", "name_sites.json", "lore_overrides.json",
)

SEASONS = ("midwinter", "spring", "midsummer", "autumn")

FIELDS = (
    "elevation", "land", "lake", "realm", "biome_id",
    "temp_annual", "temp_warmest", "temp_coldest", "precip_annual",
    "wind_u", "wind_v", "discharge_mean_m3s", "discharge_peak_m3s",
    "drainage_basin_id", "lake_id",
    *(f"season_{season}_wind_{axis}" for season in SEASONS for axis in ("u", "v")),
)

LAKE_REGIMES = {
    "open": Text("Open lake"),
    "closed_fresh": Text("Closed fresh lake"),
    "closed_saline": Text("Salt lake"),
    "small_freshwater_lake": Text("Small freshwater lake"),
    "seasonal_salt_pan": Text("Seasonal salt pan"),
    "seasonal_lake": Text("Seasonal lake"),
}

TIER_LABELS = {0: Text("Founding hearth"), 1: Text("Regional centre"), 2: Text("Town")}

#: A market's tier and a route's kind, as the tables name them.
MARKET_TIERS = {"great market": Text("Great market"), "market": Text("Market")}
ROUTE_KINDS = {"road": Text("Road"), "sea_lane": Text("Sea lane"), "railway": Text("Railway")}

_CACHE: "OrderedDict[tuple, dict]" = OrderedDict()
_CACHE_LOCK = threading.Lock()
_CACHE_SIZE = 4


# --------------------------------------------------------------------------
# Table shape
# --------------------------------------------------------------------------

def column(key: str, label: str, kind: str = "text", **extra: Any) -> Dict[str, Any]:
    """One column. ``kind`` is ``text``, ``count``, ``number``, ``percent``
    (0-100), ``residents``, ``density-per-km2``, ``years``, ``measure`` (the
    row's own ``value_kind``) or a unit kind of web/units.js."""
    return {"key": key, "label": label, "kind": kind, **extra}


def table(key: str, title: str, columns: Sequence[Mapping[str, Any]],
          rows: Sequence[Mapping[str, Any]], *, sort: Optional[str] = None,
          descending: bool = True, note: str = "", empty: str = "") -> Dict[str, Any]:
    return {"key": key, "title": title, "columns": list(columns), "rows": list(rows),
            "sort": {"key": sort, "descending": bool(descending)} if sort else None,
            "note": note, "empty": empty}


def _round(value: Any, digits: int = 1) -> Optional[float]:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(number):
        return None
    return round(number, digits)


def measure_token(kind: str, value: float) -> str:
    """A measure inside a note, which the panel writes in the author's
    units: ``{{length-m:300}}`` reads "300 m" or "984 ft"."""
    return "{{%s:%s}}" % (kind, f"{float(value):g}")


def _peak_note(world_dir: str, cell_km: float) -> Text:
    """The summit tables' note: a globe's cell is named at the equator, a
    disc's near the hub, a flat sheet's on the sheet."""
    prominence = measure_token('length-m', DISTINCT_PEAK_PROMINENCE_M)
    cell = measure_token('distance-km', round(cell_km))
    from .disc_worlds import disc_of
    from .flat_closer import sheet_for
    tail = ("Prominence is the summit's height above the highest col linking it to higher ground; "
            "a landmass's highest summit is prominent by its whole height above the sea.")
    if disc_of(world_dir) is not None:
        return Text("Summits rising at least {prominence} above their key col, "
                    "read from the saved elevation at about {cell} a cell near the hub. "
                    + tail, prominence=prominence, cell=cell)
    if sheet_for(world_dir) is not None:
        return Text("Summits rising at least {prominence} above their key col, "
                    "read from the saved elevation at about {cell} a cell on the sheet. "
                    + tail, prominence=prominence, cell=cell)
    return Text("Summits rising at least {prominence} above their key col, "
                "read from the saved elevation at about {cell} a cell at the equator. "
                + tail, prominence=prominence, cell=cell)


def _of(plain: str, with_the: str, field: str, name: Any) -> Text:
    """A phrase about a named place, the name as it reads inside it:
    "Basin of the Motuwaka". A name's leading "The" is the phrase's own
    article (``with_the``), so each language words that its own way."""
    if not isinstance(name, Text) and str(name).startswith("The "):
        return Text(with_the, **{field: str(name)[4:]})
    return Text(plain, **{field: name})


def _place(lat: Any, lon: Any, label: str) -> Dict[str, Any]:
    lat, lon = _round(lat, 4), _round(lon, 4)
    if lat is None or lon is None:
        return {}
    return {"lat": lat, "lon": lon, "focus": label}


_COORD = re.compile(r"(-?\d+(?:\.\d+)?)\s*°\s*([NS])\s+(-?\d+(?:\.\d+)?)\s*°\s*([EW])")


def _parse_coord(text: Any) -> Tuple[Optional[float], Optional[float]]:
    """``"42.9°S 92.4°W"`` -> (-42.9, -92.4)."""
    match = _COORD.search(str(text or ""))
    if not match:
        return None, None
    lat = float(match.group(1)) * (-1.0 if match.group(2) == "S" else 1.0)
    lon = float(match.group(3)) * (-1.0 if match.group(4) == "W" else 1.0)
    return lat, lon


# --------------------------------------------------------------------------
# The grid
# --------------------------------------------------------------------------

class _Grid:
    def __init__(self, height: int, width: int, radius_km: float):
        self.h, self.w, self.radius = int(height), int(width), float(radius_km)
        self.lat = 90.0 - (np.arange(self.h) + 0.5) * 180.0 / self.h
        dlat = math.pi * self.radius / self.h
        dlon = 2.0 * math.pi * self.radius / self.w
        self.row_area = dlat * dlon * np.cos(np.radians(self.lat))
        self.area = np.repeat(self.row_area[:, None], self.w, axis=1)

    def latlon(self, row: int, col: int) -> Tuple[float, float]:
        return (90.0 - (row + 0.5) * 180.0 / self.h,
                -180.0 + (col + 0.5) * 360.0 / self.w)

    def cell_latlon(self, cell: int) -> Tuple[float, float]:
        row, col = divmod(int(cell), self.w)
        return self.latlon(row, col)

    def rowcol(self, lat: float, lon: float) -> Tuple[int, int]:
        row = int(min(self.h - 1, max(0, (90.0 - lat) / 180.0 * self.h)))
        col = int(((lon + 180.0) / 360.0 * self.w)) % self.w
        return row, col

    def distance_km(self, lat: float, lon: float, lats: np.ndarray, lons: np.ndarray) -> np.ndarray:
        p1, p2 = math.radians(lat), np.radians(lats)
        dphi = p2 - p1
        dlam = np.radians(lons - lon)
        a = np.sin(dphi / 2) ** 2 + math.cos(p1) * np.cos(p2) * np.sin(dlam / 2) ** 2
        return 2.0 * self.radius * np.arcsin(np.minimum(1.0, np.sqrt(a)))


def _read_fields(path: str) -> Dict[str, np.ndarray]:
    from .world_meaning import _read_fields as read
    return read(path, FIELDS)


def _wrap_labels(mask: np.ndarray) -> Tuple[np.ndarray, int]:
    """Four-connected components of ``mask``, joined across the seam."""
    import cv2

    count, labels = cv2.connectedComponents(mask.astype(np.uint8), connectivity=4)
    labels = labels.astype(np.int32)
    if count <= 1:
        return labels, 0
    left, right = labels[:, 0], labels[:, -1]
    joined = (left > 0) & (right > 0) & (left != right)
    if joined.any():
        parent = list(range(count))

        def find(node: int) -> int:
            while parent[node] != node:
                parent[node] = parent[parent[node]]
                node = parent[node]
            return node

        for a, b in zip(left[joined].tolist(), right[joined].tolist()):
            ra, rb = find(a), find(b)
            if ra != rb:
                parent[max(ra, rb)] = min(ra, rb)
        lookup = np.asarray([find(node) for node in range(count)], dtype=np.int32)
        labels = lookup[labels]
    return labels, count - 1


def _distinct(grid: _Grid, values: np.ndarray, mask: np.ndarray, *, largest: bool,
              count: int = EXTREME_ROWS, spacing_km: float = EXTREME_SPACING_KM) -> List[int]:
    """The flat cells of the ``count`` most extreme places, kept apart."""
    flat = np.where(mask, values, np.nan).ravel()
    valid = np.flatnonzero(np.isfinite(flat))
    if not valid.size:
        return []
    take = min(valid.size, 6000)
    keyed = -flat[valid] if largest else flat[valid]
    pick = valid[np.argpartition(keyed, take - 1)[:take]] if take < valid.size else valid
    pick = pick[np.argsort(-flat[pick] if largest else flat[pick], kind="stable")]
    kept: List[int] = []
    lats: List[float] = []
    lons: List[float] = []
    for cell in pick.tolist():
        lat, lon = grid.cell_latlon(cell)
        if lats and np.min(grid.distance_km(lat, lon, np.asarray(lats), np.asarray(lons))) < spacing_km:
            continue
        kept.append(cell)
        lats.append(lat)
        lons.append(lon)
        if len(kept) >= count:
            break
    return kept


# --------------------------------------------------------------------------
# Reading context
# --------------------------------------------------------------------------

class _World:
    def __init__(self, world_dir: str):
        self.dir = world_dir
        self.summary = read_json(os.path.join(world_dir, "world_summary.json"), {}) or {}
        self.lore = read_json(os.path.join(world_dir, "world_lore.json"), {}) or {}
        self.graph = read_json(os.path.join(world_dir, "hydrology_graph.json"), {}) or {}
        self.config = read_json(os.path.join(world_dir, "world_config.json"), {}) or {}
        self.names = self.summary.get("names") or {}
        self.fields = _read_fields(os.path.join(world_dir, "world_data.npz"))
        if "elevation" not in self.fields or "land" not in self.fields:
            raise ValueError("world_data.npz has no elevation or land grid")
        try:
            radius = float(self.config.get("radius_km")
                           or (self.summary.get("planet") or {}).get("radius_km") or 6371.0)
        except (TypeError, ValueError):
            radius = 6371.0
        if not math.isfinite(radius) or radius <= 0:
            radius = 6371.0
        height, width = self.fields["elevation"].shape
        self.grid = _Grid(height, width, radius)
        self.land = np.asarray(self.fields["land"], dtype=bool)
        lake = self.fields.get("lake")
        self.lake = (np.asarray(lake, dtype=bool) if lake is not None
                     else np.zeros_like(self.land))
        self.dry = self.land & ~self.lake
        self.land_km2 = float(self.grid.area[self.land].sum()) or 1.0
        realm = self.fields.get("realm")
        self.realm = (np.asarray(realm, dtype=np.int32) if realm is not None
                      else np.full(self.land.shape, -1, dtype=np.int32))

    def realm_name(self, value: int) -> str:
        if value < 0:
            return ""
        found = (self.names.get("realms") or {}).get(f"C{value + 1}")
        return str(found) if found else Text("Realm {number}", number=value + 1)

    def realm_at(self, row: int, col: int) -> str:
        if not self.land[row, col]:
            return ""
        return self.realm_name(int(self.realm[row, col]))

    def nearest_settlement(self, lat: float, lon: float) -> Tuple[str, Optional[float]]:
        """The nearest settlement's name and how far it is, in km."""
        if not hasattr(self, "_places"):
            from .provinces import settlements as listed
            rows = listed(self.summary, self.names)
            self._places = ([row["name"] for row in rows],
                            np.asarray([row["lat"] for row in rows], dtype=float),
                            np.asarray([row["lon"] for row in rows], dtype=float))
        names, lats, lons = self._places
        if not names:
            return "", None
        distance = self.grid.distance_km(lat, lon, lats, lons)
        index = int(np.argmin(distance))
        return names[index], float(distance[index])

    def biome_at(self, row: int, col: int) -> str:
        biome = self.fields.get("biome_id")
        if biome is None:
            return ""
        from .biomes import BIOME_NAMES
        value = int(biome[row, col])
        return Text(BIOME_NAMES[value]) if 0 <= value < len(BIOME_NAMES) else ""


# --------------------------------------------------------------------------
# Land
# --------------------------------------------------------------------------

def _range_labels(world: _World) -> Tuple[np.ndarray, Dict[int, Tuple[str, str]]]:
    """The range each high cell belongs to: label grid and label -> (M id, name).

    A range is contiguous land above 1,800 m (worldbook.py); the numbered
    ones are matched by their recorded summit, or, for a world saved before
    summits were kept, by their summit height.
    """
    elevation = world.fields["elevation"]
    labels, _count = _wrap_labels(world.land & (elevation > 1800.0))
    names = world.names.get("ranges") or {}
    owners: Dict[int, Tuple[str, str]] = {}
    unmatched = []
    for index, row in enumerate(world.summary.get("mountain_ranges") or [], 1):
        if not isinstance(row, Mapping):
            continue
        fid = f"M{index}"
        name = _range_name(names, fid)
        summit = row.get("summit") if isinstance(row.get("summit"), Mapping) else None
        label = 0
        if summit is not None:
            try:
                label = int(labels[int(summit["row"]), int(summit["col"])])
            except (KeyError, TypeError, ValueError, IndexError):
                label = 0
        if label > 0:
            owners.setdefault(label, (fid, name))
        else:
            unmatched.append((fid, name, _round(row.get("max_elev_m"), 1)))
    if unmatched:
        high = labels > 0
        tops = np.zeros(int(labels.max()) + 1)
        np.maximum.at(tops, labels[high], elevation[high])
        for fid, name, height in unmatched:
            if height is None:
                continue
            close = np.flatnonzero(np.abs(tops - height) <= 1.0)
            for label in close.tolist():
                if label > 0 and label not in owners:
                    owners[label] = (fid, name)
                    break
    return labels, owners


def _land_section(world: _World, timing: Dict[str, float]) -> Dict[str, Any]:
    from .prominence import summits

    grid = world.grid
    elevation = world.fields["elevation"]
    started = time.perf_counter()
    found = summits(elevation, world.land)
    timing["prominence"] = round((time.perf_counter() - started) * 1000.0, 1)
    labels, owners = _range_labels(world)
    range_of = lambda cell: owners.get(int(labels.ravel()[cell]))  # noqa: E731
    distinct = [peak for peak in found if peak.prominence_m >= DISTINCT_PEAK_PROMINENCE_M]
    highest_cell = found[0].cell if found else None
    peak_counts: Dict[str, int] = {}
    summit_of = set()   # each range's highest summit (``found`` is highest first)
    for peak in distinct:
        owner = range_of(peak.cell)
        if owner:
            if owner[0] not in peak_counts:
                summit_of.add(peak.cell)
            peak_counts[owner[0]] = peak_counts.get(owner[0], 0) + 1

    def name_of(cell: int) -> str:
        owner = range_of(cell)
        if cell == highest_cell:
            return Text("Highest point of the world")
        if cell in summit_of and owner:
            return _of("Summit of {range}", "Summit of the {range}", "range", owner[1])
        if owner:
            return _of("Peak of {range}", "Peak of the {range}", "range", owner[1])
        return Text("Unnamed summit")

    def peak_row(peak) -> Dict[str, Any]:
        row, col = divmod(peak.cell, grid.w)
        lat, lon = grid.latlon(row, col)
        owner = range_of(peak.cell)
        name = name_of(peak.cell)
        return {"name": name, "height_m": _round(peak.height_m, 0),
                "prominence_m": _round(peak.prominence_m, 0),
                "col_m": _round(peak.col_m, 0) if peak.col_m is not None else None,
                "parent": (name_of(peak.parent_cell) if peak.parent_cell is not None
                           else Text("None: highest of its landmass")),
                "range": owner[1] if owner else "",
                "realm": world.realm_at(row, col),
                **_place(lat, lon, name)}

    peak_columns = [
        column("name", Text("Summit")), column("height_m", Text("Height"), "length-m"),
        column("prominence_m", Text("Prominence"), "length-m"),
        column("col_m", Text("Key col"), "length-m"),
        column("range", Text("Range")), column("realm", Text("Realm")),
        column("parent", Text("Parent summit")),
    ]
    tallest = [peak_row(peak) for peak in distinct[:PEAK_ROWS]]
    prominent = [peak_row(peak) for peak in sorted(
        distinct, key=lambda item: (-item.prominence_m, item.cell))[:PEAK_ROWS]]
    cell_km = 2.0 * math.pi * grid.radius / grid.w
    peak_note = _peak_note(world.dir, cell_km)
    no_summit = Text("No summit rises {height} above its surroundings.",
                     height=measure_token('length-m', DISTINCT_PEAK_PROMINENCE_M))

    ranges = []
    for index, row in enumerate(world.summary.get("mountain_ranges") or [], 1):
        if not isinstance(row, Mapping):
            continue
        fid = f"M{index}"
        name = _range_name(world.names.get("ranges") or {}, fid)
        summit = row.get("summit") if isinstance(row.get("summit"), Mapping) else None
        if summit is not None:
            try:
                lat, lon = grid.latlon(int(summit["row"]), int(summit["col"]))
            except (KeyError, TypeError, ValueError):
                lat, lon = _parse_coord(row.get("centroid"))
        else:
            lat, lon = _parse_coord(row.get("centroid"))
        ranges.append({"name": name, "length_km": _round(row.get("length_km"), 0),
                       "area_km2": _round(row.get("area_km2"), 0),
                       "highest_m": _round(row.get("max_elev_m"), 0),
                       "mean_m": _round(row.get("mean_elev_m"), 0),
                       "peaks": peak_counts.get(fid, 0),
                       "origin": str(row.get("origin") or ""),
                       **_place(lat, lon, name)})

    landmasses = []
    continents = world.names.get("continents") or {}
    ranked_landmasses = landmasses_by_area(world.summary.get("landmasses") or [])
    for index, row in ranked_landmasses[:LANDMASS_ROWS]:
        found = continents.get(f"L{index}")
        name = str(found) if found else Text("Island {number}", number=index)
        lat, lon = _parse_coord(row.get("centroid"))
        landmasses.append({"name": name, "area_km2": _round(row.get("area_km2"), 0),
                           "share": _round(100.0 * float(row.get("area_km2") or 0.0) / world.land_km2, 2),
                           "extent_km": _round(row.get("extent_km"), 0),
                           "highest_m": _round(row.get("max_elev_m"), 0),
                           "mean_m": _round(row.get("mean_elev_m"), 0),
                           **_place(lat, lon, name)})

    highlights = []
    if tallest:
        highlights.append(_highlight(Text("Highest summit"), tallest[0]["height_m"], "length-m", tallest[0]))
    if prominent:
        highlights.append(_highlight(Text("Most prominent"), prominent[0]["prominence_m"], "length-m", prominent[0]))
    if ranges:
        longest = max(ranges, key=lambda row: row["length_km"] or 0)
        highlights.append(_highlight(Text("Longest range"), longest["length_km"], "distance-km", longest))
    if landmasses:
        highlights.append(_highlight(Text("Largest landmass"), landmasses[0]["area_km2"], "area-km2", landmasses[0]))
    craters, crater_note = _impact_craters(world)
    if craters:
        highlights.append(_highlight(Text("Largest impact crater"), craters[0]["diameter_km"],
                                     "distance-km", craters[0]))
    return {
        "key": "land", "label": Text("Land"), "highlights": highlights,
        "tables": [
            table("tallest_peaks", Text("Tallest summits"), peak_columns, tallest, sort="height_m",
                  note=peak_note, empty=no_summit),
            table("prominent_peaks", Text("Most prominent summits"), peak_columns, prominent,
                  sort="prominence_m", note=peak_note, empty=no_summit),
            table("ranges", Text("Mountain ranges"), [
                column("name", Text("Range")), column("length_km", Text("Length"), "distance-km"),
                column("area_km2", Text("Area"), "area-km2"),
                column("highest_m", Text("Highest point"), "length-m"),
                column("mean_m", Text("Typical height"), "length-m"),
                column("peaks", Text("Distinct summits"), "count"),
                column("origin", Text("How it formed")),
            ], ranges, sort="length_km",
                note=Text("A range is contiguous land above {height}; its length is the greatest "
                          "distance across it. Show on map goes to its highest point.",
                          height=measure_token('length-m', 1800)),
                empty=Text("No land stands above {height} over a wide enough area to count as a range.",
                           height=measure_token('length-m', 1800))),
            table("landmasses", Text("Landmasses"), [
                column("name", Text("Landmass")), column("area_km2", Text("Area"), "area-km2"),
                column("share", Text("Share of land"), "percent"),
                column("extent_km", Text("Greatest extent"), "distance-km"),
                column("highest_m", Text("Highest point"), "length-m"),
                column("mean_m", Text("Mean height"), "length-m"),
            ], landmasses, sort="area_km2",
                # The Library counts at two other sizes; say all three, so
                # "1 island" there and thirteen rows here never disagree.
                note=Text("Every landmass from {listed}. The Library counts a continent from "
                          "{continent} and an island from {island}.",
                          listed=measure_token('area-km2', LANDMASS_LIST_MIN_AREA_KM2),
                          continent=measure_token('area-km2', CONTINENT_MIN_AREA_KM2),
                          island=measure_token('area-km2', ISLAND_MIN_AREA_KM2))),
            table("impact_craters", Text("Impact craters"), [
                column("name", Text("Crater")),
                column("diameter_km", Text("Diameter"), "distance-km"),
                column("age_myr", Text("Age (million years)"), "number"),
                column("state", Text("State")),
                column("realm", Text("Where")),
            ], craters, sort="diameter_km", note=crater_note,
                empty=Text("No crater of this world's impact history is left to see.")),
        ],
        "notes": [],
    }


#: How many of the impact history's craters the facts list.
CRATER_ROWS = 40
CRATER_STATES = {"fresh": Text("Fresh"), "worn": Text("Worn"), "eroded": Text("Eroded")}


def _impact_craters(world: _World) -> Tuple[List[Dict[str, Any]], Any]:
    """The largest craters of the world's impact history
    (world/impact_history.py), and a line of its numbers."""
    from .impact_history import impact_history
    try:
        history = impact_history(world.dir)
    except (LookupError, OSError, ValueError):
        return [], ""
    rows = []
    for index, crater in enumerate(history["craters"][:CRATER_ROWS]):
        row, col = world.grid.rowcol(crater["lat"], crater["lon"])
        name = Text("Crater {number}", number=index + 1)
        where = Text("Under the sea") if crater["sea"] else world.realm_at(row, col)
        rows.append({"name": name, "diameter_km": crater["diameter_km"],
                     "age_myr": crater["age_myr"], "state": CRATER_STATES[crater["state"]],
                     "realm": where, **_place(crater["lat"], crater["lon"], f"Crater {index + 1}")})
    note = Text("Drawn from an impact rate scaled to this world's gravity, air and erosion: "
                "{total} craters of {size} and wider survive, {sea} of them under the sea; "
                "{fresh} fresh, {worn} worn and {eroded} eroded to a ring. "
                "A history, not a survey; the Sculptor's Crater tool can stamp one.",
                total=history["total"], size=measure_token("distance-km", history["counted_from_km"]),
                sea=history["under_sea"], fresh=history["states"]["fresh"],
                worn=history["states"]["worn"], eroded=history["states"]["eroded"])
    return rows, note


def _range_name(names: Mapping[str, Any], fid: str) -> str:
    """A mountain range's saved name, or its id where it has none."""
    found = names.get(fid)
    return str(found) if found else Text("Range {id}", id=fid)


def _highlight(label: str, value: Any, kind: str, row: Mapping[str, Any]) -> Dict[str, Any]:
    name = row.get("name") or ""
    out = {"label": label, "value": value, "kind": kind,
           "name": name if isinstance(name, str) else str(name)}
    if row.get("lat") is not None:
        out.update(lat=row["lat"], lon=row["lon"], focus=row.get("focus") or out["name"])
    return out


# --------------------------------------------------------------------------
# Water
# --------------------------------------------------------------------------

def _river_names(world: _World) -> Dict[str, str]:
    out = {}
    for bucket in ("rivers_far", "rivers"):
        for key, value in (world.names.get(bucket) or {}).items():
            if value:
                out[str(key)] = str(value)
    return out


def _lake_names(world: _World) -> Dict[int, str]:
    out: Dict[int, str] = {}
    for site in world.names.get("lake_sites") or []:
        if not isinstance(site, Mapping) or not site.get("name"):
            continue
        lake_id = site.get("lake_id")
        if isinstance(lake_id, int) and lake_id >= 0:
            out.setdefault(lake_id, str(site["name"]))
            continue
        lake_grid = world.fields.get("lake_id")
        try:
            row, col = int(site["row"]), int(site["col"])
        except (KeyError, TypeError, ValueError):
            continue
        if lake_grid is not None and 0 <= row < world.grid.h:
            value = int(lake_grid[row, col % world.grid.w])
            if value >= 0:
                out.setdefault(value, str(site["name"]))
    return out


def _near_max(field: Optional[np.ndarray], row: int, col: int) -> Optional[float]:
    """The field at a cell, or, where the cell itself holds none (a mouth
    recorded on the sea cell beside the channel), the most of its eight
    neighbours."""
    if field is None:
        return None
    here = float(field[row, col])
    if math.isfinite(here) and here > 0:
        return here
    height, width = field.shape
    rows = slice(max(0, row - 1), min(height, row + 2))
    window = np.take(field[rows], [(col + d) % width for d in (-1, 0, 1)], axis=1)
    value = float(np.nanmax(window)) if window.size else float("nan")
    return value if math.isfinite(value) else None


def _water_section(world: _World) -> Dict[str, Any]:
    from .river_courses import course_number

    grid = world.grid
    river_names = _river_names(world)
    lake_names = _lake_names(world)
    order = (world.names.get("feature_order") or {}).get("rivers")
    mean_q = world.fields.get("discharge_mean_m3s")
    peak_q = world.fields.get("discharge_peak_m3s")
    basin_grid = world.fields.get("drainage_basin_id")

    rivers: List[Dict[str, Any]] = []
    course_by_basin: Dict[int, Dict[str, Any]] = {}
    courses = [row for row in world.graph.get("river_courses") or [] if isinstance(row, Mapping)]

    def lake_label(lake_id: Any) -> str:
        if not (isinstance(lake_id, int) and lake_id >= 0):
            return Text("a lake")
        return lake_names.get(int(lake_id)) or Text("Lake {number}", number=int(lake_id))

    # A river into the sea ends on the sea cell its basin drains to (the
    # basin's terminal cell); one into a lake ends inside its basin.
    terminal_basin = {int(row["terminal_cell"]): int(row["id"])
                      for row in world.graph.get("drainage_basins") or []
                      if isinstance(row, Mapping) and isinstance(row.get("terminal_cell"), int)
                      and isinstance(row.get("id"), int)}
    if courses:
        by_rank = {int(row["rank"]): row for row in courses if isinstance(row.get("rank"), int)}
        named_by_rank = {}
        for rank in by_rank:
            number = course_number(rank - 1, order)
            name = river_names.get(f"R{number}") if number is not None else None
            if name:
                named_by_rank[rank] = name
        for index, course in enumerate(courses):
            rank = course.get("rank") if isinstance(course.get("rank"), int) else index + 1
            name = named_by_rank.get(rank)
            if rank > RIVER_ROWS and not name:
                continue
            end = course.get("end") or {}
            try:
                end_row, end_col = int(end["row"]), int(end["column"])
            except (KeyError, TypeError, ValueError):
                end_row = end_col = None
            label = name or Text("Unnamed river {number}", number=rank)
            ends_in = str(course.get("ends_in") or "")
            joins = course.get("flows_into")
            # One message for each way a river ends, and for each going on.
            onward = ((named_by_rank.get(joins) or Text("unnamed river {number}", number=joins))
                      if isinstance(joins, int) and joins > 0 else None)
            if ends_in == "lake":
                lake = lake_label(course.get('end_lake_id'))
                ends = (Text("Lake: {lake}, then on as {river}", lake=lake, river=onward)
                        if onward is not None else Text("Lake: {lake}", lake=lake))
            elif ends_in == "sea":
                ends = (Text("The sea, then on as {river}", river=onward)
                        if onward is not None else Text("The sea"))
            else:
                ends = (Text("A closed basin, then on as {river}", river=onward)
                        if onward is not None else Text("A closed basin"))
            mean = _round(course.get("end_mean_discharge_m3s"), 1)
            peak = None
            if end_row is not None:
                if mean is None:
                    mean = _round(_near_max(mean_q, end_row, end_col), 1)
                peak = _round(_near_max(peak_q, end_row, end_col), 1)
            lat, lon = end.get("latitude"), end.get("longitude")
            source = course.get("source") or {}
            row_out = {"name": label, "length_km": _round(course.get("length_km"), 0),
                       "basin_km2": _round(course.get("drainage_km2"), 0),
                       "mean_m3s": mean, "peak_m3s": peak, "ends": ends,
                       "source": (_coord_text(source.get("latitude"), source.get("longitude"))
                                  if source else ""),
                       **_place(lat, lon, _of("Mouth of {river}", "Mouth of the {river}", "river", label))}
            rivers.append(row_out)
            if end_row is not None:
                basin = terminal_basin.get(end_row * grid.w + end_col, 0)
                if not basin and basin_grid is not None:
                    basin = int(basin_grid[end_row, end_col])
                held = course_by_basin.get(basin)
                if basin > 0 and (held is None or (row_out["basin_km2"] or 0) > (held["basin_km2"] or 0)):
                    course_by_basin[basin] = row_out
    else:
        for index, row in enumerate(world.summary.get("rivers") or [], 1):
            if not isinstance(row, Mapping):
                continue
            rank = row["rank"] if isinstance(row.get("rank"), int) else index
            label = river_names.get(f"R{rank}") or Text("Unnamed river {number}", number=rank)
            lat, lon = _parse_coord(row.get("mouth"))
            rivers.append({"name": label, "length_km": _round(row.get("length_km"), 0),
                           "basin_km2": _round(row.get("basin_km2"), 0),
                           "mean_m3s": _round(row.get("discharge_m3s"), 1), "peak_m3s": None,
                           "ends": {"sea": Text("The sea"), "lake": Text("A lake")}.get(str(row.get("ends_in") or ""), ""),
                           "source": str(row.get("source") or ""),
                           **_place(lat, lon, _of("Mouth of {river}", "Mouth of the {river}", "river", label))})

    basins = []
    basin_rows = sorted((row for row in world.graph.get("drainage_basins") or []
                         if isinstance(row, Mapping) and isinstance(row.get("id"), int)),
                        key=lambda row: -float(row.get("area_km2") or 0.0))[:BASIN_ROWS]
    for rank, row in enumerate(basin_rows, 1):
        basin_id = int(row["id"])
        terminal = row.get("terminal_kind")
        river = course_by_basin.get(basin_id)
        lake_id = row.get("lake_id")
        if river:
            name = _of("Basin of {name}", "Basin of the {name}", "name", river['name'])
        elif isinstance(lake_id, int) and lake_id >= 0:
            name = _of("Basin of {name}", "Basin of the {name}", "name", lake_label(lake_id))
        else:
            name = Text("Basin {number}", number=rank)
        lat = lon = None
        outflow = None
        if isinstance(row.get("terminal_cell"), int) and row["terminal_cell"] >= 0:
            lat, lon = grid.cell_latlon(row["terminal_cell"])
            # The water that leaves by the outlet: the discharge where the
            # basin ends, not its largest anywhere -- a dry lowland or a lake
            # loses water, so a river can carry more upstream than at its mouth.
            if mean_q is not None:
                out_row, out_col = divmod(int(row["terminal_cell"]), grid.w)
                outflow = _near_max(mean_q, out_row, out_col)
        basins.append({"name": name, "area_km2": _round(row.get("area_km2"), 0),
                       "share": _round(100.0 * float(row.get("area_km2") or 0.0) / world.land_km2, 2),
                       "outlet": {"ocean": Text("The sea"),
                                  "closed_lake": Text("Closed lake: {lake}", lake=lake_label(lake_id)),
                                  "closed_sink": Text("A closed hollow")}.get(str(terminal), str(terminal or "")),
                       "outflow_m3s": _round(outflow, 1),
                       "river": river["name"] if river else "",
                       **_place(lat, lon, name)})

    lakes = []
    from .lake_facts import saved_facts
    budgets = (saved_facts(world.dir) or {}).get("lakes") or {}
    lake_rows = sorted((row for row in world.graph.get("lakes") or []
                        if isinstance(row, Mapping) and isinstance(row.get("id"), int)),
                       key=lambda row: -float(row.get("area_km2") or 0.0))[:LAKE_ROWS]
    for row in lake_rows:
        lake_id = int(row["id"])
        name = lake_names.get(lake_id) or Text("Unnamed lake {number}", number=lake_id)
        budget = budgets.get(lake_id) or {}
        pit = row.get("pit") or {}
        lakes.append({"name": name,
                      "kind": LAKE_REGIMES.get(str(row.get("regime")), str(row.get("regime") or "").replace("_", " ")),
                      "area_km2": _round(row.get("area_km2"), 0),
                      "depth_m": _round(row.get("maximum_depth_m"), 0),
                      "volume_km3": _round(row.get("volume_km3"), 2),
                      "level_m": _round(row.get("level_m"), 0),
                      "inflow_m3s": _round(budget.get("inflow_m3s"), 1),
                      "outflow_m3s": _round(budget.get("outflow_m3s"), 1),
                      "residence_years": _round(row.get("residence_time_years"), 1),
                      **_place(pit.get("latitude"), pit.get("longitude"), name)})

    highlights = []
    if rivers:
        longest = max(rivers, key=lambda row: row["length_km"] or 0)
        highlights.append(_highlight(Text("Longest river"), longest["length_km"], "distance-km", longest))
        mightiest = max(rivers, key=lambda row: row["mean_m3s"] or 0)
        highlights.append(_highlight(Text("Greatest mean flow"), mightiest["mean_m3s"], "flow-m3s", mightiest))
    if basins:
        highlights.append(_highlight(Text("Largest basin"), basins[0]["area_km2"], "area-km2", basins[0]))
    if lakes:
        highlights.append(_highlight(Text("Largest lake"), lakes[0]["area_km2"], "area-km2", lakes[0]))
        deepest = max(lakes, key=lambda row: row["depth_m"] or 0)
        highlights.append(_highlight(Text("Deepest lake"), deepest["depth_m"], "length-m", deepest))
    return {
        "key": "water", "label": Text("Water"), "highlights": highlights,
        "tables": [
            table("rivers", Text("Rivers"), [
                column("name", Text("River")), column("length_km", Text("Length"), "distance-km"),
                column("basin_km2", Text("Basin"), "area-km2"),
                column("mean_m3s", Text("Mean flow at mouth"), "flow-m3s"),
                column("peak_m3s", Text("Peak seasonal flow"), "flow-m3s"),
                column("ends", Text("Ends in")),
            ], rivers, sort="length_km",
                note=Text("Each river is measured from its farthest source to where it ends, through any "
                          "lake it crosses. Flows are the saved discharge at the mouth: the yearly mean, "
                          "and the highest of the four seasons."),
                empty=Text("This world has no traced rivers.")),
            table("basins", Text("Drainage basins"), [
                column("name", Text("Basin")), column("area_km2", Text("Area"), "area-km2"),
                column("share", Text("Share of land"), "percent"),
                column("outflow_m3s", Text("Mean flow at outlet"), "flow-m3s"),
                column("outlet", Text("Drains to")),
            ], basins, sort="area_km2",
                note=Text("All the land whose water leaves by one outlet. Show on map goes to the outlet."),
                empty=Text("This world saved no drainage basins.")),
            table("lakes", Text("Lakes"), [
                column("name", Text("Lake")), column("kind", Text("Kind")),
                column("area_km2", Text("Area"), "area-km2"),
                column("depth_m", Text("Greatest depth"), "length-m"),
                column("volume_km3", Text("Volume"), "volume-km3"),
                column("level_m", Text("Surface height"), "length-m"),
                column("inflow_m3s", Text("Inflow"), "flow-m3s"),
                column("outflow_m3s", Text("Outflow"), "flow-m3s"),
                column("residence_years", Text("Water stays"), "years"),
            ], lakes, sort="area_km2",
                note=Text("From the settled lake model: each lake's yearly water balance. A closed lake "
                          "has no outflow; it loses its water to the air and the ground."),
                empty=Text("This world has no lakes.")),
        ],
        "notes": [],
    }


def _coord_text(lat: Any, lon: Any) -> str:
    lat, lon = _round(lat, 1), _round(lon, 1)
    if lat is None or lon is None:
        return ""
    return f"{abs(lat):.1f}°{'N' if lat >= 0 else 'S'} {abs(lon):.1f}°{'E' if lon >= 0 else 'W'}"


# --------------------------------------------------------------------------
# Climate
# --------------------------------------------------------------------------

def _wind_speed(world: _World) -> Tuple[Optional[np.ndarray], str]:
    """Mean wind speed through the year: the four seasons' speeds averaged,
    or the annual mean wind where the seasons were not saved."""
    seasons = []
    for season in SEASONS:
        u = world.fields.get(f"season_{season}_wind_u")
        v = world.fields.get(f"season_{season}_wind_v")
        if u is None or v is None:
            seasons = []
            break
        seasons.append(np.hypot(u.astype(np.float32), v.astype(np.float32)))
    if seasons:
        coarse = np.mean(seasons, axis=0)
        rows = np.minimum((np.arange(world.grid.h) * coarse.shape[0]) // world.grid.h, coarse.shape[0] - 1)
        cols = np.minimum((np.arange(world.grid.w) * coarse.shape[1]) // world.grid.w, coarse.shape[1] - 1)
        return coarse[rows][:, cols], "the four seasons' mean wind speeds averaged"
    u, v = world.fields.get("wind_u"), world.fields.get("wind_v")
    if u is None or v is None:
        return None, ""
    return np.hypot(u, v), "the annual mean wind"


def _climate_section(world: _World, timing: Dict[str, float]) -> Dict[str, Any]:
    grid = world.grid
    area = grid.area
    tables = []
    notes = []
    surface_km2 = float(area.sum()) or 1.0

    biome = world.fields.get("biome_id")
    biome_rows = []
    if biome is not None:
        from .biomes import BIOME_NAMES
        ids = np.clip(biome.astype(np.int64), 0, None)
        total = np.bincount(ids.ravel(), weights=area.ravel(), minlength=len(BIOME_NAMES))
        on_land = np.bincount(ids[world.land], weights=area[world.land], minlength=len(BIOME_NAMES))
        for value in np.flatnonzero(total).tolist():
            name = Text(BIOME_NAMES[value]) if value < len(BIOME_NAMES) else Text("Biome {number}", number=value)
            land_share = 100.0 * on_land[value] / world.land_km2 if value < on_land.size else 0.0
            biome_rows.append({"name": name, "area_km2": _round(total[value], 0),
                               "land_share": _round(land_share, 2) if on_land[value] > 0 else None,
                               "surface_share": _round(100.0 * total[value] / surface_km2, 2)})
    tables.append(table("biomes", Text("Biomes"), [
        column("name", Text("Biome")), column("area_km2", Text("Area"), "area-km2"),
        column("land_share", Text("Share of land"), "percent"),
        column("surface_share", Text("Share of the planet"), "percent"),
    ], biome_rows, sort="area_km2", empty=Text("This world saved no biome map.")))

    climate_rows = []
    started = time.perf_counter()
    try:
        from .koppen import KOPPEN_CLASSES, classify_saved_world
        pending = getattr(world, "koppen", None)
        classes = pending.result() if pending is not None else classify_saved_world(world.dir)
        held = world.land & (classes >= 0)
        counts = np.bincount(classes[held].astype(np.int64), weights=area[held],
                             minlength=len(KOPPEN_CLASSES))
        for value in np.flatnonzero(counts).tolist():
            code, name, _rgb = KOPPEN_CLASSES[value]
            climate_rows.append({"code": code, "name": Text(name), "area_km2": _round(counts[value], 0),
                                 "land_share": _round(100.0 * counts[value] / world.land_km2, 2)})
    except (OSError, ValueError, KeyError) as exc:
        notes.append(Text("Köppen climates could not be read from this world: {error}.", error=str(exc)))
    timing["koppen"] = round((time.perf_counter() - started) * 1000.0, 1)
    tables.append(table("climates", Text("Climate zones (Köppen)"), [
        column("code", Text("Code")), column("name", Text("Climate")),
        column("area_km2", Text("Area"), "area-km2"), column("land_share", Text("Share of land"), "percent"),
    ], climate_rows, sort="area_km2",
        note=Text("Classified from the saved seasonal temperature and rainfall, land only."),
        empty=Text("This world's saved climate is not complete enough to classify.")))

    wind, wind_basis = _wind_speed(world)
    t_ann = world.fields.get("temp_annual")
    t_hot = world.fields.get("temp_warmest")
    t_cold = world.fields.get("temp_coldest")
    rain = world.fields.get("precip_annual")
    elevation = world.fields["elevation"]
    swing = (t_hot - t_cold) if t_hot is not None and t_cold is not None else None
    measures = [
        ("hottest", Text("Hottest year-round"), t_ann, True, "temperature-c"),
        ("hottest_season", Text("Hottest season"), t_hot, True, "temperature-c"),
        ("coldest", Text("Coldest year-round"), t_ann, False, "temperature-c"),
        ("coldest_season", Text("Coldest season"), t_cold, False, "temperature-c"),
        ("wettest", Text("Wettest"), rain, True, "precipitation-mm-year"),
        ("driest", Text("Driest"), rain, False, "precipitation-mm-year"),
        ("windiest", Text("Windiest"), wind, True, "wind-ms"),
        ("seasonal", Text("Greatest seasonal swing"), swing, True, "temperature-delta-c"),
    ]
    records = []
    places: Dict[int, set] = {}
    for key, label, field, largest, kind in measures:
        if field is None:
            continue
        cells = _distinct(grid, field, world.dry, largest=largest)
        if not cells:
            continue
        for cell in cells:
            places.setdefault(cell, set()).add(label)
        row, col = divmod(cells[0], grid.w)
        lat, lon = grid.latlon(row, col)
        where = world.realm_at(row, col) or Text("Unclaimed land")
        near, near_km = world.nearest_settlement(lat, lon)
        records.append({"record": label, "value": _round(field[row, col], 1), "value_kind": kind,
                        "where": where, "near": near, "near_km": _round(near_km, 0),
                        "biome": world.biome_at(row, col),
                        "elevation_m": _round(elevation[row, col], 0),
                        **_place(lat, lon, Text("{record}: {place}", record=label, place=where))})
    records.extend(_settlement_records(world))

    def at(field, row, col, digits=1):
        return _round(field[row, col], digits) if field is not None else None

    extreme_rows = []
    for cell, why in places.items():
        row, col = divmod(cell, grid.w)
        lat, lon = grid.latlon(row, col)
        realm = world.realm_at(row, col)
        biome = world.biome_at(row, col) or Text("Land")
        # Named by its ground and its realm: most extremes are unclaimed, and
        # "Unclaimed land" alone told one place from another by nothing.
        where = (Text("{biome} in {realm}", biome=biome, realm=realm) if realm
                 else Text("{biome}, unclaimed", biome=biome))
        near, near_km = world.nearest_settlement(lat, lon)
        extreme_rows.append({"where": where, "realm": realm, "near": near,
                             "near_km": _round(near_km, 0),
                             "why": Joined(sorted(why), ", "),
                             "annual_c": at(t_ann, row, col), "warmest_c": at(t_hot, row, col),
                             "coldest_c": at(t_cold, row, col), "rain_mm": at(rain, row, col, 0),
                             "wind_ms": at(wind, row, col), "biome": world.biome_at(row, col),
                             "elevation_m": _round(elevation[row, col], 0),
                             **_place(lat, lon, where)})
    near_columns = [column("near", Text("Nearest settlement")),
                    column("near_km", Text("Distance to it"), "distance-km")]
    tables.insert(0, table("climate_records", Text("Climate records"), [
        column("record", Text("Record")), column("value", Text("Value"), "measure"),
        column("where", Text("Where")), *near_columns, column("biome", Text("Biome")),
        column("elevation_m", Text("Height"), "length-m"),
    ], records, note=_RECORDS_NOTES.get(wind_basis, _RECORDS_NOTES[""]),
        empty=Text("This world saved no climate.")))
    tables.insert(1, table("extreme_places", Text("Extreme places"), [
        column("where", Text("Place")), near_columns[0],
        column("annual_c", Text("Year-round"), "temperature-c"),
        column("warmest_c", Text("Warmest season"), "temperature-c"),
        column("coldest_c", Text("Coldest season"), "temperature-c"),
        column("rain_mm", Text("Rain and snow"), "precipitation-mm-year"),
        column("wind_ms", Text("Wind"), "wind-ms"),
        column("elevation_m", Text("Height"), "length-m"), column("why", Text("Among the")),
    ], extreme_rows, sort="annual_c",
        note=Text("The {count} most extreme places for each record, at least {spacing} apart. "
                  "Sort any column to read the hottest, coldest, wettest, driest or windiest first.",
                  count=EXTREME_ROWS, spacing=measure_token('distance-km', EXTREME_SPACING_KM)),
        empty=Text("This world saved no climate.")))
    highlights = [
        {"label": row["record"], "value": row["value"], "kind": row["value_kind"],
         "name": row["where"], **{k: row[k] for k in ("lat", "lon", "focus") if k in row}}
        for row in records if row["record"] in ("Hottest year-round", "Coldest year-round", "Wettest", "Driest")
    ]
    return {"key": "climate", "label": Text("Climate"), "highlights": highlights,
            "tables": tables, "notes": notes}


#: The climate records' note, by what the wind figures were read from
#: (``_wind_speed``'s basis).
_RECORDS_NOTES = {
    "the four seasons' mean wind speeds averaged": Text(
        "Read from every land cell outside the lakes. Year-round figures are annual means; a season is "
        "a quarter of the year. Wind is the four seasons' mean wind speeds averaged."),
    "the annual mean wind": Text(
        "Read from every land cell outside the lakes. Year-round figures are annual means; a season is "
        "a quarter of the year. Wind is the annual mean wind."),
    "": Text(
        "Read from every land cell outside the lakes. Year-round figures are annual means; a season is "
        "a quarter of the year. Wind is not saved for this world."),
}


def _biome_word(value: Any) -> str:
    """A saved biome's name, said in the reader's language where it is one."""
    from .biomes import BIOME_NAMES
    name = str(value or "")
    return Text(name) if name in BIOME_NAMES else name


def _settlement_records(world: _World) -> List[Dict[str, Any]]:
    from .provinces import settlements as listed

    raw = {}
    for prefix, key in (("C", "cradles"), ("s", "secondary_centres"), ("t", "towns")):
        for index, row in enumerate(world.summary.get(key) or [], 1):
            if isinstance(row, Mapping):
                raw[f"{prefix}{index}"] = row
    rows = [(place, raw.get(place["id"]) or {}) for place in listed(world.summary, world.names)]
    out = []
    for label, key, largest, kind in (
            (Text("Hottest settlement"), "temp_annual_c", True, "temperature-c"),
            (Text("Coldest settlement"), "temp_annual_c", False, "temperature-c"),
            (Text("Wettest settlement"), "precip_mm", True, "precipitation-mm-year"),
            (Text("Driest settlement"), "precip_mm", False, "precipitation-mm-year"),
            (Text("Highest settlement"), "elevation_m", True, "length-m")):
        scored = [(float(data[key]), place, data) for place, data in rows
                  if isinstance(data.get(key), (int, float)) and math.isfinite(float(data[key]))]
        if not scored:
            continue
        value, place, data = (max if largest else min)(scored, key=lambda item: item[0])
        row, col = place["row"], place["col"] % world.grid.w
        realm = world.realm_at(row, col) if 0 <= row < world.grid.h else ""
        out.append({"record": label, "value": _round(value, 1), "value_kind": kind,
                    "where": realm or Text("Unclaimed land"), "near": place["name"], "near_km": 0.0,
                    "biome": _biome_word(data.get("biome")),
                    "elevation_m": _round(data.get("elevation_m"), 0),
                    **_place(place["lat"], place["lon"], place["name"])})
    return out


# --------------------------------------------------------------------------
# Peoples
# --------------------------------------------------------------------------

def _listed(names: Sequence[str], limit: int = 6) -> str:
    shown = (Joined(names[:limit], ", ") if any(isinstance(name, (Text, Joined)) for name in names[:limit])
             else ", ".join(names[:limit]))
    return (Text("{names} and {count} more", names=shown, count=len(names) - limit)
            if len(names) > limit else shown)


def _owner(realm: Mapping[str, Any]) -> Optional[int]:
    owner = (realm.get("provenance") or {}).get("realm_owner_id")
    if isinstance(owner, int) and not isinstance(owner, bool):
        return owner
    number = str(realm.get("id") or "").rsplit("_", 1)[-1]
    return int(number) - 1 if number.isdigit() else None


def _peoples_section(world: _World) -> Dict[str, Any]:
    from .provinces import capitals as capital_ids, settlements as listed

    grid = world.grid
    lore = world.lore
    reference = world.summary.get("population_reference") or {}
    realm_residents = reference.get("realms") or {}
    province_residents = reference.get("provinces") or {}
    has_reference = bool(realm_residents)
    lore_realms = {}
    for realm in lore.get("realms") or []:
        if isinstance(realm, Mapping) and realm.get("id"):
            owner = _owner(realm)
            if owner is not None:
                lore_realms.setdefault(owner, realm)
    members = lore.get("realm_settlements") or {}
    provinces = [row for row in lore.get("provinces") or [] if isinstance(row, Mapping)]
    provinces_by_realm: Dict[str, int] = {}
    province_of: Dict[str, str] = {}
    for row in provinces:
        provinces_by_realm[str(row.get("realm_id"))] = provinces_by_realm.get(str(row.get("realm_id")), 0) + 1
        for settlement in row.get("settlements") or []:
            province_of.setdefault(str(settlement), str(row.get("name") or ""))

    held = world.land & (world.realm >= 0)
    top = int(world.realm[held].max()) + 1 if held.any() else 0
    area_by = (np.bincount(world.realm[held], weights=grid.area[held], minlength=top)
               if top else np.zeros(0))
    try:
        from .nations import nation_rows
        nations = {row["value"]: row for row in nation_rows(world.dir).get("nations") or []}
    except (OSError, ValueError, KeyError):
        nations = {}
    places = listed(world.summary, world.names)
    count_by_value: Dict[int, int] = {}
    for place in places:
        if 0 <= place["row"] < grid.h:
            value = int(world.realm[place["row"], place["col"] % grid.w])
            if value >= 0 and world.land[place["row"], place["col"] % grid.w]:
                count_by_value[value] = count_by_value.get(value, 0) + 1

    realms = []
    values = sorted(set(range(top)) | set(nations))
    for value in values:
        area = float(area_by[value]) if value < area_by.size else 0.0
        if area <= 0 and value not in nations:
            continue
        lore_row = lore_realms.get(value) or {}
        lore_id = str(lore_row.get("id") or f"realm_{value + 1}")
        nation = nations.get(value) or {}
        capital = nation.get("capital") or {}
        name = str(nation["name"]) if nation.get("name") else world.realm_name(value)
        residents = realm_residents.get(lore_id)
        settled = members.get(lore_id)
        realms.append({
            "name": name,
            "capital": str(capital.get("name") or lore_row.get("capital") or ""),
            "area_km2": _round(area, 0),
            "share": _round(100.0 * area / world.land_km2, 2),
            "residents": _round(residents, 0),
            "density": _round(residents / area, 2) if residents and area > 0 else None,
            "settlements": len(settled) if isinstance(settled, list) else count_by_value.get(value, 0),
            "provinces": provinces_by_realm.get(lore_id, 0),
            "culture": str(lore_row.get("culture_name") or ""),
            "government": str(lore_row.get("government_type") or ""),
            **_place(capital.get("lat"), capital.get("lon"), name),
        })

    province_rows = []
    for row in provinces:
        area = float(row.get("area_km2") or 0.0)
        residents = province_residents.get(str(row.get("id")))
        label = row.get("label") or {}
        name = str(row.get("name") or row.get("id") or "")
        province_rows.append({
            "name": name, "realm": str(row.get("realm_name") or ""),
            "seat": str(row.get("seat") or ""),
            "area_km2": _round(area, 0), "residents": _round(residents, 0),
            "density": _round(residents / area, 2) if residents and area > 0 else None,
            "settlements": len(row.get("settlements") or []),
            **_place(label.get("lat"), label.get("lon"), name),
        })

    capitals = capital_ids(lore, world.summary, world.names) if lore.get("realms") else {}
    raw = {}
    for prefix, key in (("C", "cradles"), ("s", "secondary_centres"), ("t", "towns")):
        for index, row in enumerate(world.summary.get(key) or [], 1):
            if isinstance(row, Mapping):
                raw[f"{prefix}{index}"] = row
    settlement_rows = []
    for place in places:
        data = raw.get(place["id"]) or {}
        capital = place["id"] in capitals
        row, col = place["row"], place["col"] % grid.w
        settlement_rows.append({
            "name": place["name"],
            "kind": Text("Capital") if capital else TIER_LABELS.get(place["tier"], Text("Settlement")),
            "rank": 0 if capital else place["tier"] + 1,
            "realm": world.realm_at(row, col) if 0 <= row < grid.h else "",
            "province": province_of.get(place["id"], ""),
            "port": Text("Harbour") if data.get("port") else "",
            "elevation_m": _round(data.get("elevation_m"), 0),
            "annual_c": _round(data.get("temp_annual_c"), 1),
            "rain_mm": _round(data.get("precip_mm"), 0),
            # To the sea's edge, 0 where the sea touches the town's cell: the
            # reading every other view gives (world/coast_reading.py).
            "coast_km": _round(data.get("shore_distance_km"), 0),
            **_place(place["lat"], place["lon"], place["name"]),
        })
    settlement_rows.sort(key=lambda row: (row["rank"], row["name"]))

    from .lore import culture_way
    from .lore_status import field_status
    culture_rows = []
    realm_by_culture: Dict[str, List[Dict[str, Any]]] = {}
    for value, lore_row in lore_realms.items():
        realm_by_culture.setdefault(str(lore_row.get("culture_id") or ""), []).append(
            {"value": value, "id": str(lore_row.get("id") or "")})
    realm_area = {value: float(area_by[value]) for value in range(area_by.size)}
    from .culture_tree import present_cultures
    for culture in present_cultures(world.dir, lore.get("cultures") or []):
        if not isinstance(culture, Mapping):
            continue
        held_realms = realm_by_culture.get(str(culture.get("id") or ""), [])
        area = sum(realm_area.get(item["value"], 0.0) for item in held_realms)
        residents = sum(float(realm_residents.get(item["id"]) or 0.0) for item in held_realms)
        culture_rows.append({
            "name": str(culture.get("name") or culture.get("id") or ""),
            # Said in the reader's language unless the author wrote it.
            "way": culture_way(culture.get("archetype"), field_status(culture, "archetype"))
            if culture.get("archetype") else culture_way(culture.get("environment")),
            "realms": len(held_realms),
            "realm_names": _listed([world.realm_name(item["value"]) for item in held_realms]),
            "area_km2": _round(area, 0),
            "residents": _round(residents, 0) if has_reference else None,
        })

    faith_rows, faith_note = _faith_rows(world, lore_realms, realm_area, realm_residents, has_reference)

    notes = []
    if has_reference:
        notes.append(Text("Residents are the model's reference population: an agrarian estimate of how many "
                          "people the farmed ground could feed, spread over each realm and province. It is "
                          "not a census, and it does not change with the story's years."))
    else:
        notes.append(Text("This world was saved before residents were estimated: rebuild its peoples to see them."))
    notes.append(Text("Settlement populations are not modelled: settlements are ranked by role "
                      "(capital, founding hearth, regional centre, town), not by size."))
    total = _round(reference.get("reference_residents"), 0) if has_reference else None
    highlights = []
    if total:
        highlights.append({"label": Text("Residents in all"), "value": total, "kind": "residents",
                           "name": Text("the reference estimate")})
    if realms:
        largest = max(realms, key=lambda row: row["area_km2"] or 0)
        highlights.append(_highlight(Text("Largest realm"), largest["area_km2"], "area-km2", largest))
        if has_reference:
            populous = max(realms, key=lambda row: row["residents"] or 0)
            highlights.append(_highlight(Text("Most residents"), populous["residents"], "residents", populous))
    if province_rows and has_reference:
        dense = max(province_rows, key=lambda row: row["density"] or 0)
        if dense["density"]:
            highlights.append(_highlight(Text("Densest province"), dense["density"], "density-per-km2", dense))
    residents_col = column("residents", Text("Residents (estimate)"), "residents")
    density_col = column("density", Text("Density"), "density-per-km2")
    return {
        "key": "peoples", "label": Text("Peoples"), "highlights": highlights,
        "tables": [
            table("realms", Text("Realms"), [
                column("name", Text("Realm")), column("capital", Text("Capital")),
                column("area_km2", Text("Area"), "area-km2"), column("share", Text("Share of land"), "percent"),
                residents_col, density_col,
                column("settlements", Text("Settlements"), "count"),
                column("culture", Text("Culture")),
            ], realms, sort="area_km2", empty=Text("This world has no realms.")),
            table("provinces", Text("Provinces"), [
                column("name", Text("Province")), column("realm", Text("Realm")), column("seat", Text("Seat")),
                column("area_km2", Text("Area"), "area-km2"), residents_col, density_col,
                column("settlements", Text("Settlements"), "count"),
            ], province_rows, sort="area_km2", empty=Text("This world's realms are not divided into provinces.")),
            table("settlements", Text("Settlements"), [
                column("name", Text("Settlement")), column("kind", Text("Role")),
                column("realm", Text("Realm")), column("province", Text("Province")), column("port", Text("Harbour")),
                column("elevation_m", Text("Height"), "length-m"),
                column("annual_c", Text("Year-round"), "temperature-c"),
                column("rain_mm", Text("Rain and snow"), "precipitation-mm-year"),
                column("coast_km", Text("From the coast"), "distance-km"),
            ], settlement_rows, sort="rank", descending=False,
                note=Text("Listed by role, capitals first. Settlement populations are not modelled. "
                          "From the coast is to the sea's edge on the world map's cells: 0 means the "
                          "sea touches the town's cell."),
                empty=Text("This world has no settlements.")),
            table("cultures", Text("Cultures"), [
                column("name", Text("Culture")), column("way", Text("Way of life")),
                column("realms", Text("Realms"), "count"), column("realm_names", Text("Realms held")),
                column("area_km2", Text("Ground held"), "area-km2"), residents_col,
            ], culture_rows, sort="area_km2", empty=Text("This world's lore names no cultures.")),
            table("faiths", Text("Faiths"), [
                column("name", Text("Faith")), column("status", Text("Status")),
                column("realms", Text("Realms"), "count"), column("realm_names", Text("Followed in")),
                column("area_km2", Text("Ground"), "area-km2"), residents_col,
                column("sacred_site", Text("Sacred site")),
            ], faith_rows, sort="area_km2", note=faith_note,
                empty=Text("This world's lore holds no faiths.")),
        ],
        "notes": notes,
    }


def _faith_rows(world: _World, lore_realms: Mapping[int, Mapping[str, Any]],
                realm_area: Mapping[int, float], realm_residents: Mapping[str, Any],
                has_reference: bool) -> Tuple[List[Dict[str, Any]], str]:
    from .culture_maps import _faith_realms

    by_name: Dict[str, int] = {}
    by_id: Dict[str, int] = {}
    for key, name in (world.names.get("realms") or {}).items():
        match = re.fullmatch(r"C(\d+)", str(key))
        if match:
            by_name[str(name).casefold()] = int(match.group(1)) - 1
            by_id[f"realm_{match.group(1)}"] = int(match.group(1)) - 1
    for value, realm in lore_realms.items():
        by_id.setdefault(str(realm.get("id")), value)
        if realm.get("name"):
            by_name.setdefault(str(realm["name"]).casefold(), value)
    rows = []
    questions = 0
    for record in world.lore.get("religions") or []:
        if not isinstance(record, Mapping):
            continue
        values = _faith_realms(record, by_name, by_id)
        name = str(record["name"]) if record.get("name") else Text("Unnamed faith")
        asked = re.match(r"^Faith question for (.+)$", name)
        written = not asked and record.get("canon_status") != "generated_suggestion"
        questions += 0 if written else 1
        ids = [str((lore_realms.get(value) or {}).get("id") or f"realm_{value + 1}") for value in values]
        residents = sum(float(realm_residents.get(key) or 0.0) for key in ids)
        rows.append({
            "name": Text("{realm}: not yet written", realm=asked.group(1)) if asked else name,
            "status": Text("Written") if written else Text("Question for the author"),
            "realms": len(values),
            "realm_names": _listed([world.realm_name(value) for value in values]),
            "area_km2": _round(sum(realm_area.get(value, 0.0) for value in values), 0),
            "residents": _round(residents, 0) if has_reference and values else None,
            "sacred_site": str(record.get("sacred_site") or record.get("centre") or ""),
        })
    note = Text("A faith's ground is the realms that follow it, whole: how a faith spreads, converts or "
                "splits is not modelled, and believers are not counted apart from the residents of those realms.")
    if questions:
        note = Joined([note, Text("A generated world does not invent religions: it asks, for its leading "
                                  "realms, whether they keep a public faith, and leaves the answer to the author.")])
    return rows, note


# --------------------------------------------------------------------------
# Economy
# --------------------------------------------------------------------------

def _economy_section(world: _World) -> Dict[str, Any]:
    from .markets import label as good_label, realm_trade
    from .provinces import settlements as listed

    lore = world.lore
    markets = [row for row in lore.get("markets") or [] if isinstance(row, Mapping)]
    realm_names = {str(realm.get("id")): str(realm.get("name") or "")
                   for realm in lore.get("realms") or [] if isinstance(realm, Mapping)}
    market_rows = []
    goods: Dict[str, Dict[str, Any]] = {}
    for market in markets:
        supply = {key: value for key, value in (market.get("supply") or {}).items()
                  if isinstance(value, (int, float)) and value > 0}
        name = str(market.get("name") or market.get("id") or "")
        market_rows.append({
            "name": name, "realm": realm_names.get(str(market.get("realm_id")), ""),
            "tier": MARKET_TIERS.get(str(market.get("tier") or "market"),
                                     str(market.get("tier") or "market").capitalize()),
            "port": Text("Harbour") if market.get("port") else "",
            "towns": len(market.get("towns") or []),
            "goods": len(supply),
            "famous_for": str(market.get("famous_for") or ""),
            **_place(market.get("lat"), market.get("lon"), name),
        })
        for good, value in supply.items():
            entry = goods.setdefault(good, {"good": good, "label": good_label(good), "markets": 0,
                                            "supply": 0.0, "best": None, "best_supply": -1.0,
                                            "dear": 0})
            entry["markets"] += 1
            entry["supply"] += float(value)
            if float(value) > entry["best_supply"]:
                entry["best_supply"] = float(value)
                entry["best"] = market
        for good, price in (market.get("prices") or {}).items():
            if isinstance(price, Mapping) and price.get("word") in ("dear", "rare"):
                goods.setdefault(good, {"good": good, "label": good_label(good), "markets": 0,
                                        "supply": 0.0, "best": None, "best_supply": -1.0,
                                        "dear": 0})["dear"] += 1
    good_rows = []
    for entry in goods.values():
        best = entry["best"] or {}
        best_name = str(best.get("name") or "")
        good_rows.append({
            "name": entry["label"], "markets": entry["markets"],
            "supply": _round(entry["supply"], 0),
            "best": best_name, "dear": entry["dear"],
            **(_place(best.get("lat"), best.get("lon"), Text("{good}: {market}", good=entry['label'], market=best_name))
               if best else {}),
        })

    places = {place["id"]: place for place in listed(world.summary, world.names)}
    route_rows = []
    for route in (lore.get("trade") or {}).get("routes") or []:
        if not isinstance(route, Mapping):
            continue
        ends = [places.get(str(key)) for key in route.get("endpoint_ids") or []]
        start = next((place for place in ends if place), None)
        name = str(route.get("name") or route.get("id") or "")
        route_rows.append({
            "name": name,
            "kind": ROUTE_KINDS.get(
                str(route.get("kind")), str(route.get("kind") or "").replace("_", " ").capitalize()),
            "origin": str(route.get("origin") or ""), "destination": str(route.get("destination") or ""),
            "length_km": _round(route.get("length_km"), 0),
            **(_place(start["lat"], start["lon"], name) if start else {}),
        })

    trade_rows = []
    for realm in lore.get("realms") or []:
        if not isinstance(realm, Mapping) or not realm.get("id"):
            continue
        if not any(market.get("realm_id") == realm["id"] for market in markets):
            continue
        try:
            trade = realm_trade(lore, str(realm["id"]))
        except (KeyError, TypeError, ValueError):
            continue
        seat = (realm.get("provenance") or {}).get("seat") or {}
        name = str(realm.get("name") or realm["id"])
        trade_rows.append({
            "name": name,
            "exports": ", ".join(trade.get("exports") or []),
            "imports": ", ".join(trade.get("imports") or []),
            "export_count": len(trade.get("exports") or []),
            "import_count": len(trade.get("imports") or []),
            **_place(seat.get("lat"), seat.get("lon"), name),
        })

    notes = [Text("Supply is the model's relative index of what the ground around a market yields "
                  "(0 to 9 per good), not a tonnage. Demand, production volumes, wealth and prices in coin "
                  "are not modelled; a price is only a word (cheap, fair, dear, rare) from how far the "
                  "nearest maker is.")]
    if not markets:
        notes = [Text("This world's lore has no markets yet: rebuild its peoples to reckon them.")]
    highlights = []
    if markets:
        highlights.append({"label": Text("Markets"), "value": len(markets), "kind": "count", "name": ""})
    if good_rows:
        highlights.append({"label": Text("Goods traded"), "value": len(good_rows), "kind": "count", "name": ""})
    if route_rows:
        highlights.append({"label": Text("Trade routes"), "value": len(route_rows), "kind": "count", "name": ""})
        longest = max(route_rows, key=lambda row: row["length_km"] or 0)
        if longest["length_km"]:
            highlights.append(_highlight(Text("Longest route"), longest["length_km"], "distance-km", longest))
    return {
        "key": "economy", "label": Text("Economy"), "highlights": highlights,
        "tables": [
            table("markets", Text("Markets"), [
                column("name", Text("Market")), column("realm", Text("Realm")), column("tier", Text("Kind")),
                column("port", Text("Harbour")), column("towns", Text("Towns served"), "count"),
                column("goods", Text("Goods offered"), "count"), column("famous_for", Text("Famous for")),
            ], market_rows, sort="goods", empty=Text("This world's lore has no markets.")),
            table("goods", Text("Goods"), [
                column("name", Text("Good")), column("markets", Text("Markets offering"), "count"),
                column("supply", Text("Total supply index"), "number"),
                column("best", Text("Best supplied at")),
                column("dear", Text("Markets where dear"), "count"),
            ], good_rows, sort="supply",
                note=Text("Total supply adds each market's index for the good; markets where dear counts "
                          "the markets that must fetch it from far away."),
                empty=Text("No goods are offered at any market.")),
            table("realm_trade", Text("What realms trade"), [
                column("name", Text("Realm")), column("export_count", Text("Exports"), "count"),
                column("exports", Text("Sells to others")), column("import_count", Text("Imports"), "count"),
                column("imports", Text("Must buy")),
            ], trade_rows, sort="export_count",
                note=Text("Exports are goods a realm's own ground makes that are dear elsewhere; imports "
                          "are what its markets fetch from other realms' makers."),
                empty=Text("No realm has a market.")),
            table("routes", Text("Trade routes"), [
                column("name", Text("Route")), column("kind", Text("Kind")),
                column("origin", Text("From")), column("destination", Text("To")),
                column("length_km", Text("Length"), "distance-km"),
            ], route_rows, sort="length_km",
                note=Text("The mapped roads, sea lanes and railways between named places. Traffic, cargo "
                          "and hazards are not measured."),
                empty=Text("This world has no mapped trade routes.")),
        ],
        "notes": notes,
    }


# --------------------------------------------------------------------------
# Entry point
# --------------------------------------------------------------------------

def _stamp(path: str) -> tuple:
    try:
        stat = os.stat(path)
    except OSError:
        return (path, None)
    return (path, stat.st_mtime_ns, stat.st_size)


def measure(world_dir: str) -> Dict[str, Any]:
    """Every section of the facts, measured now (uncached)."""
    from .generation_performance import SidePool
    from .koppen import classify_saved_world

    started = time.perf_counter()
    timing: Dict[str, float] = {}
    # The Köppen classes are the slowest read (about half a second on a
    # 1440 x 720 world, mostly NumPy, which lets go of the interpreter):
    # classified beside the rest rather than after it.
    with SidePool(max_workers=1) as pool:
        koppen = pool.submit(classify_saved_world, world_dir)
        world = _World(world_dir)
        world.koppen = koppen
        timing["read"] = round((time.perf_counter() - started) * 1000.0, 1)
        sections = []
        for key, build in (("land", lambda: _land_section(world, timing)),
                           ("water", lambda: _water_section(world)),
                           ("climate", lambda: _climate_section(world, timing)),
                           ("peoples", lambda: _peoples_section(world)),
                           ("economy", lambda: _economy_section(world))):
            begun = time.perf_counter()
            sections.append(build())
            timing[key] = round((time.perf_counter() - begun) * 1000.0, 1)
    manifest = load_manifest(world_dir) or {}
    planet = world.summary.get("planet") or {}
    return {
        "schema_version": SCHEMA_VERSION,
        "world": str(world.names.get("world") or manifest.get("name") or ""),
        "active_revision": str(manifest.get("active_revision") or "legacy"),
        "grid": {"width": world.grid.w, "height": world.grid.h, "radius_km": world.grid.radius},
        "planet": {"surface_km2": _round(float(world.grid.area.sum()), 0),
                   "land_km2": _round(world.land_km2, 0),
                   "land_share": _round(100.0 * world.land_km2 / float(world.grid.area.sum()), 2),
                   "highest_m": _round(planet.get("highest_point_m"), 0),
                   "deepest_m": _round(planet.get("deepest_point_m"), 0)},
        "sections": sections,
        "timing_ms": {**timing, "total": round((time.perf_counter() - started) * 1000.0, 1)},
    }


def _disc_biomes(biome: np.ndarray, area: np.ndarray, cells: np.ndarray, land: np.ndarray,
                 disc_km2: float, land_km2: float) -> List[Dict[str, Any]]:
    """The Biomes table's rows over a disc's own cells (``cells``)."""
    from .biomes import BIOME_NAMES
    ids = np.clip(biome.astype(np.int64), 0, None)
    total = np.bincount(ids[cells], weights=area[cells], minlength=len(BIOME_NAMES))
    held = cells & land
    on_land = np.bincount(ids[held], weights=area[held], minlength=len(BIOME_NAMES))
    rows = []
    for value in np.flatnonzero(total).tolist():
        name = Text(BIOME_NAMES[value]) if value < len(BIOME_NAMES) else Text("Biome {number}", number=value)
        rows.append({"name": name, "area_km2": _round(total[value], 0),
                     "land_share": _round(100.0 * on_land[value] / max(land_km2, 1e-9), 2)
                     if on_land[value] > 0 else None,
                     "surface_share": _round(100.0 * total[value] / disc_km2, 2)})
    return rows


def _disc_facts(world_dir: str, facts: Mapping[str, Any], disc: Mapping[str, Any]) -> Dict[str, Any]:
    """World facts as a disc world reads them (docs/design/disc-worlds.md):
    a disc is the cap of a hidden globe, so its records are the globe's on
    the disc only. Places past the rim are left out, a place's where is its
    distance from the hub and its bearing, a share of the planet is a share
    of the disc, and the disc's surface, land, highest and deepest points
    are the disc's own."""
    from .disc_worlds import hub_of
    rim_km = float(disc["rim_km"])

    def on_disc(row: Mapping[str, Any]) -> bool:
        if row.get("lat") is None or row.get("lon") is None:
            return True
        return hub_of(disc, row["lat"], row["lon"])["distance_km"] <= rim_km

    def hub_text(lat: float, lon: float) -> Text:
        at = hub_of(disc, lat, lon)
        return Text("{distance} km from the hub, bearing {bearing}°",
                    distance=Figure(at['distance_km'], ",.0f"), bearing=Figure(at['bearing_deg'], ".0f"))

    def row_of(row: Mapping[str, Any]) -> Dict[str, Any]:
        out = dict(row)
        for key, value in row.items():
            # A place written in the globe's degrees (a river's source).
            lat, lon = _parse_coord(value) if isinstance(value, str) else (None, None)
            if lat is not None and lon is not None:
                out[key] = hub_text(lat, lon)
        if row.get("lat") is not None and row.get("lon") is not None:
            out["hub"] = hub_of(disc, row["lat"], row["lon"])
        return out

    # The disc's own ground, read on the globe's cells inside the rim.
    with np.load(os.path.join(world_dir, "world_data.npz"), allow_pickle=False) as data:
        land = np.asarray(data["land"]) > 0.5
        elevation = np.asarray(data["elevation"], dtype=float)
        biome = np.asarray(data["biome_id"]) if "biome_id" in data.files else None
    grid = _Grid(land.shape[0], land.shape[1], float(facts["grid"]["radius_km"]))
    inside = (90.0 - grid.lat)[:, None] <= float(disc["rim_deg"])
    cells = np.broadcast_to(inside, land.shape)
    area = np.broadcast_to(grid.row_area[:, None], land.shape)
    disc_km2 = math.pi * rim_km ** 2
    land_km2 = float(area[cells & land].sum())
    sections = []
    for section in facts["sections"]:
        tables = []
        for table in section.get("tables") or []:
            rows = [row_of(row) for row in table.get("rows") or [] if on_disc(row)]
            columns = list(table.get("columns") or [])
            if table.get("key") == "biomes" and biome is not None:
                # The biomes' ground on the disc, its sea within the rim.
                rows = _disc_biomes(biome, area, cells, land, disc_km2, land_km2)
                columns = [dict(column, label=Text("Share of the disc"))
                           if column.get("key") == "surface_share" else column for column in columns]
            tables.append({**table, "columns": columns, "rows": rows})
        highlights = [row_of(item) for item in section.get("highlights") or [] if on_disc(item)]
        notes = list(section.get("notes") or [])
        if section.get("key") == "land":
            notes.insert(0, Text("A disc world's facts are its disc's own: places past the rim "
                                 "are left out, and where a place lies is its distance from "
                                 "the hub and its bearing."))
        sections.append({**section, "tables": tables, "highlights": highlights, "notes": notes})
    planet = dict(facts.get("planet") or {})
    planet.update({
        "surface_km2": _round(disc_km2, 0), "land_km2": _round(land_km2, 0),
        "land_share": _round(100.0 * land_km2 / disc_km2, 2),
        "highest_m": _round(float(elevation[cells & land].max()), 0) if (cells & land).any() else None,
        "deepest_m": _round(float(elevation[cells & ~land].min()), 0) if (cells & ~land).any() else None,
    })
    return {**facts, "planet": planet, "sections": sections,
            "disc": {"rim_km": rim_km, "sun": disc.get("sun")}}


def world_facts(world_dir: str) -> Dict[str, Any]:
    """The World facts panel's tables for one saved world, kept until any
    file they are read from changes. A disc world's are its disc's
    (:func:`_disc_facts`)."""
    world_dir = os.path.abspath(world_dir)
    if not os.path.isfile(os.path.join(world_dir, "world_data.npz")):
        raise FileNotFoundError(Text("This world has no saved cell data"))
    key = (world_dir,) + tuple(_stamp(os.path.join(world_dir, name)) for name in SOURCES)
    with _CACHE_LOCK:
        cached = _CACHE.get(key)
        if cached is not None:
            _CACHE.move_to_end(key)
            return {**cached, "cached": True}
    result = measure(world_dir)
    from .disc_worlds import disc_of
    disc = disc_of(world_dir)
    if disc is not None:
        result = _disc_facts(world_dir, result, disc)
    with _CACHE_LOCK:
        _CACHE[key] = result
        while len(_CACHE) > _CACHE_SIZE:
            _CACHE.popitem(last=False)
    return {**result, "cached": False}
