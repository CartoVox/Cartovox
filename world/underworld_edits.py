"""The author's edits to the Underworld, kept beside the world in JSON.

One file, ``underworld_edits.json``, schema version 1, holds an ordered list
of edits laid over the rule reading of ``world/underworld.py``. Each edit has
a stable id, a depth tier (1-3) and a kind:

* ``add_cavern`` / ``erase_cavern`` -- a lat/lon polygon and a cavern kind
  (from ``CAVERN_KINDS``); an erase may name a kind to erase only those;
* ``add_tunnel`` / ``erase_tunnel`` -- a lat/lon polyline;
* ``add_river`` / ``erase_river`` -- a lat/lon polyline (an underground river);
* ``add_sea`` / ``erase_sea`` -- a lat/lon polygon;
* ``place_portal`` / ``move_portal`` / ``remove_portal`` -- a point (or a
  portal id to move/remove) and a kind from ``PORTAL_LABELS``;
* ``rename`` -- a place id and its new name.

Edits are stored in latitude and longitude, not cells, so a rebuild or a
change of resolution does not move them. An edit that can no longer be placed
(for example, a portal whose new site fell in the sea with no land to snap
to, or a rename whose place disappeared) stays in the file and is reported in
the reading as unplaced; it is never silently deleted.

The file carries an integer revision, incremented on every successful save.
Saving names the revision it was read at; a stale one raises
``DocumentConflict`` (the route answers 409 with the current document).
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import re
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

import numpy as np

from .map_documents import DocumentConflict, synchronized
from .manifest import UnreadableProjectFile, atomic_write_json, load_json
from .ui_text import Text

FILE = "underworld_edits.json"
SCHEMA_VERSION = 1
MAX_EDITS = 500
MAX_POINTS = 500
MAX_NAME = 120
_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")
FULL_KINDS = (
    "add_cavern", "erase_cavern", "add_tunnel", "erase_tunnel",
    "add_river", "erase_river", "add_sea", "erase_sea",
    "place_portal", "move_portal", "remove_portal", "rename",
)
CATEGORY_KINDS = {
    "cavern": "cavern", "tunnel": "tunnel", "river": "river",
    "underground_river": "river", "underground_tunnel": "tunnel",
    "sea": "sea", "underground_sea": "sea", "portal": "portal",
    "rename": "rename",
}
ACTIONS = {
    "cavern": {"add": "add_cavern", "erase": "erase_cavern"},
    "tunnel": {"add": "add_tunnel", "erase": "erase_tunnel"},
    "river": {"add": "add_river", "erase": "erase_river"},
    "sea": {"add": "add_sea", "erase": "erase_sea"},
    "portal": {"add": "place_portal", "place": "place_portal",
               "move": "move_portal", "remove": "remove_portal",
               "erase": "remove_portal"},
    "rename": {"rename": "rename", "change": "rename", "set": "rename"},
}


class UnreadableUnderworldEdits(ValueError):
    """The edits file exists but cannot be read as a valid document."""


def path(world_dir: str) -> str:
    return os.path.join(world_dir, FILE)


def empty() -> Dict[str, Any]:
    return {"schema_version": SCHEMA_VERSION, "revision": 0, "edits": []}


def _coord(value: Any, what: str = "point") -> Dict[str, float]:
    """One ``{lat, lon}`` point; accepts a two-number [lat, lon] pair too."""
    if isinstance(value, Mapping):
        raw_lat, raw_lon = value.get("lat"), value.get("lon")
    elif isinstance(value, (list, tuple)) and len(value) == 2:
        raw_lat, raw_lon = value
    else:
        raise ValueError(Text("An underworld {what} needs a latitude and longitude", what=what))
    try:
        lat, lon = float(raw_lat), float(raw_lon)
    except (TypeError, ValueError) as exc:
        raise ValueError(Text("An underworld {what} needs numeric latitude and longitude", what=what)) from exc
    if not (math.isfinite(lat) and -90.0 <= lat <= 90.0
            and math.isfinite(lon)):
        raise ValueError(Text("An underworld {what} must lie at latitude -90 to 90", what=what))
    lon = ((lon + 180.0) % 360.0) - 180.0
    return {"lat": round(lat, 5), "lon": round(lon, 5)}


def _polygon(raw: Any, what: str) -> List[Dict[str, float]]:
    if not isinstance(raw, list) or not 3 <= len(raw) <= MAX_POINTS:
        raise ValueError(Text("An underworld {what} needs a polygon of 3 to {count} points",
                              what=what, count=MAX_POINTS))
    points = [_coord(point, what) for point in raw]
    if len({(p["lat"], p["lon"]) for p in points}) < 3:
        raise ValueError(Text("An underworld {what} needs at least three distinct points", what=what))
    return points


def _line(raw: Any, what: str) -> List[Dict[str, float]]:
    if not isinstance(raw, list) or not 2 <= len(raw) <= MAX_POINTS:
        raise ValueError(Text("An underworld {what} needs a line of 2 to {count} points",
                              what=what, count=MAX_POINTS))
    return [_coord(point, what) for point in raw]


def _name(value: Any, required: bool = False) -> str:
    if value is None:
        value = ""
    if not isinstance(value, str) or any(ord(char) < 32 and char not in "\n\t" for char in value):
        raise ValueError(Text("An underworld name must be printable text"))
    clean = " ".join(value.split())[:MAX_NAME]
    if required and not clean:
        raise ValueError(Text("Give the place a name"))
    return clean


def _tier(value: Any) -> int:
    if isinstance(value, bool):
        raise ValueError(Text("An underworld edit needs a tier from 1 to 3"))
    try:
        tier = int(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(Text("An underworld edit needs a tier from 1 to 3")) from exc
    if isinstance(value, float) and not value.is_integer():
        raise ValueError(Text("An underworld edit needs a tier from 1 to 3"))
    if not 1 <= tier <= 3:
        raise ValueError(Text("An underworld edit needs a tier from 1 to 3"))
    return tier


def _id(value: Any, what: str = "underworld edit") -> str:
    text = str(value or "")
    if not _ID.fullmatch(text):
        raise ValueError(Text("An {what} needs a stable id of letters, digits, _ or -", what=what))
    return text


def _operation(raw: Mapping[str, Any]) -> str:
    raw_kind = str(raw.get("kind") or "").strip().lower().replace("-", "_").replace(" ", "_")
    if raw_kind in FULL_KINDS:
        return raw_kind
    category = CATEGORY_KINDS.get(raw_kind)
    if category is None:
        # Also accept a feature name with the action in kind, e.g. kind=add feature=cavern.
        action = str(raw.get("action") or "").strip().lower()
        if action in FULL_KINDS:
            return action
        if category is None:
            feature = str(raw.get("feature") or raw.get("type") or "").strip().lower()
            category = CATEGORY_KINDS.get(feature)
        action = str(raw.get("action") or "").strip().lower()
    else:
        action = str(raw.get("action") or "").strip().lower()
    if category is None:
        raise ValueError(Text("Choose an underworld edit kind"))
    op = ACTIONS.get(category, {}).get(action)
    if op is None:
        raise ValueError(Text("Choose an action for this underworld edit"))
    return op


def _cavern_kind(raw: Mapping[str, Any], *, required: bool) -> Optional[str]:
    from .underworld import CAVERN_KINDS
    value = raw.get("cavern_kind", raw.get("cavern", raw.get("setting")))
    if value in (None, ""):
        if required:
            raise ValueError(Text("Choose a cavern kind"))
        return None
    key = str(value).strip().lower()
    by_kind = {kind: setting for setting, kind in CAVERN_KINDS.items()}
    if key in by_kind:
        return key
    if key in CAVERN_KINDS:
        return CAVERN_KINDS[key]
    raise ValueError(Text("Choose a cavern kind from CAVERN_KINDS"))


def _portal_kind(raw: Mapping[str, Any], *, required: bool) -> Optional[str]:
    from .underworld import PORTAL_LABELS
    value = raw.get("portal_kind", raw.get("portal", raw.get("portal_type")))
    if value in (None, ""):
        if required:
            raise ValueError(Text("Choose a portal kind"))
        return None
    key = str(value).strip().lower().replace("-", "_").replace(" ", "_")
    if key not in PORTAL_LABELS:
        raise ValueError(Text("Choose a portal kind from PORTAL_LABELS"))
    return key


def _target(raw: Mapping[str, Any], required: bool = True) -> str:
    value = raw.get("target_id", raw.get("portal_id", raw.get("place_id")))
    if value in (None, ""):
        value = raw.get("target")
        if isinstance(value, Mapping):
            value = value.get("id")
    if value in (None, ""):
        if required:
            raise ValueError(Text("Choose the place to change by its id"))
        return ""
    return _id(value, "place")


def clean_edit(raw: Any, index: int = 0) -> Dict[str, Any]:
    """Validate and normalise one edit to the stored schema."""
    if not isinstance(raw, Mapping):
        raise ValueError(Text("Each underworld edit must be an object"))
    op = _operation(raw)
    edit: Dict[str, Any] = {
        "id": _id(raw.get("id"), "underworld edit") if raw.get("id") not in (None, "")
        else _auto_id(raw, index, op),
        "tier": _tier(raw.get("tier")),
        "kind": op,
    }
    if op in {"add_cavern", "erase_cavern"}:
        edit["polygon"] = _polygon(raw.get("polygon", raw.get("points", raw.get("area"))),
                                   "cavern area")
        kind = _cavern_kind(raw, required=(op == "add_cavern"))
        if kind:
            edit["cavern_kind"] = kind
    elif op in {"add_sea", "erase_sea"}:
        edit["polygon"] = _polygon(raw.get("polygon", raw.get("points", raw.get("area"))),
                                   "underground sea")
    elif op in {"add_tunnel", "erase_tunnel", "add_river", "erase_river"}:
        what = "underground river" if "river" in op else "tunnel"
        edit["points"] = _line(raw.get("points", raw.get("path", raw.get(
            "line", raw.get("polyline")))), what)
    elif op == "place_portal":
        raw_point = raw.get("point") if isinstance(raw.get("point"), Mapping) else raw
        point = _coord(raw_point, "portal")
        edit["lat"], edit["lon"] = point["lat"], point["lon"]
        edit["portal_kind"] = _portal_kind(raw, required=True)
    elif op == "move_portal":
        edit["target_id"] = _target(raw)
        raw_point = raw.get("point") if isinstance(raw.get("point"), Mapping) else raw
        point = _coord(raw_point, "portal")
        edit["lat"], edit["lon"] = point["lat"], point["lon"]
        kind = _portal_kind(raw, required=False)
        if kind:
            edit["portal_kind"] = kind
    elif op == "remove_portal":
        edit["target_id"] = _target(raw)
    elif op == "rename":
        edit["target_id"] = _target(raw)
        edit["name"] = _name(raw.get("name", raw.get("new_name")), required=True)
    if op not in {"rename", "remove_portal"}:
        name = _name(raw.get("name", raw.get("label")))
        if name:
            edit["name"] = name
    return edit


def _auto_id(raw: Mapping[str, Any], index: int, op: str) -> str:
    payload = {key: value for key, value in raw.items() if key not in {"id", "revision"}}
    digest = hashlib.sha256(json.dumps([index, payload], sort_keys=True, default=str).encode("utf-8")).hexdigest()[:12]
    return f"edit_uw_{op}_{digest}"


def clean_edits(raw: Any) -> List[Dict[str, Any]]:
    if not isinstance(raw, list):
        raise ValueError(Text("Underworld edits must be a list"))
    if len(raw) > MAX_EDITS:
        raise ValueError(Text("Underworld edits hold at most {count} edits", count=MAX_EDITS))
    edits: List[Dict[str, Any]] = []
    seen: set[str] = set()
    for index, item in enumerate(raw):
        edit = clean_edit(item, index)
        if edit["id"] in seen:
            raise ValueError(Text("Each underworld edit needs its own stable id"))
        seen.add(edit["id"])
        edits.append(edit)
    return edits


def _read_unlocked(world_dir: str) -> Dict[str, Any]:
    where = path(world_dir)
    if not os.path.exists(where):
        return empty()
    try:
        value = load_json(where)
        if not isinstance(value, dict) or value.get("schema_version") != SCHEMA_VERSION:
            raise ValueError("not an underworld edits document")
        if type(value.get("revision")) is not int or value["revision"] < 0:
            raise ValueError("invalid revision")
        edits = clean_edits(value.get("edits", []))
        return {"schema_version": SCHEMA_VERSION, "revision": value["revision"], "edits": edits}
    except (OSError, ValueError, TypeError, KeyError) as exc:
        raise UnreadableProjectFile(where, str(exc)) from exc


def read(world_dir: str) -> Dict[str, Any]:
    """The saved edits, or an empty document; an unreadable file is refused."""
    return _read_unlocked(world_dir)


@synchronized
def write(world_dir: str, body: Mapping[str, Any]) -> Dict[str, Any]:
    """Replace the whole edit list, refusing a stale revision."""
    before = _read_unlocked(world_dir)
    revision = body.get("revision") if isinstance(body, Mapping) else None
    if isinstance(revision, bool) or not isinstance(revision, int) or revision != before["revision"]:
        raise DocumentConflict(Text("The underworld edits changed in another window. Reload them before saving."))
    edits = clean_edits(body.get("edits") if isinstance(body, Mapping) else None)
    result = {"schema_version": SCHEMA_VERSION, "revision": before["revision"] + 1, "edits": edits}
    if os.path.islink(path(world_dir)):
        raise ValueError(Text("Underworld edits must be stored inside the world folder"))
    atomic_write_json(path(world_dir), result, compact=True)
    try:
        from .manager import invalidate_search_index
        invalidate_search_index(os.path.dirname(os.path.abspath(world_dir)))
    except (ImportError, OSError, ValueError):
        pass
    return result


save = write
replace = write


def has_edits(world_dir: str) -> bool:
    return os.path.exists(path(world_dir))


def active(world_dir: str) -> bool:
    """Whether the world has an edits file that changes its reading.

    Callers that add places of their own to a no-edit world's output use
    this: a world without an edits file, or with an empty edit list, keeps
    the bytes it had.
    """
    if not has_edits(world_dir):
        return False
    try:
        return bool(read(world_dir).get("edits"))
    except (OSError, ValueError, TypeError, RuntimeError):
        return True


# ---------------------------------------------------------------------------
# Applying edits to a rule reading
# ---------------------------------------------------------------------------

def _reading_cell(lat: float, lon: float, rows: int, cols: int) -> Tuple[int, int]:
    row = int(math.floor((90.0 - lat) / 180.0 * rows))
    col = int(math.floor((lon + 180.0) / 360.0 * cols))
    return max(0, min(rows - 1, row)), col % cols


def _cell_latlon(row: int, col: int, rows: int, cols: int) -> Tuple[float, float]:
    return (round(90.0 - (row + 0.5) * 180.0 / rows, 4),
            round(-180.0 + (col + 0.5) * 360.0 / cols, 4))


def _land_on_reading_grid(fields: Mapping[str, Any], rows: int, cols: int, factor: int) -> np.ndarray:
    land = np.asarray(fields.get("land"), dtype=bool)
    if land.shape == (rows, cols):
        return land
    if factor > 1 and land.shape == (rows * factor, cols * factor):
        return land[factor // 2::factor, factor // 2::factor]
    if factor > 1 and land.shape[0] >= rows * factor and land.shape[1] >= cols * factor:
        return land[factor // 2::factor, factor // 2::factor][:rows, :cols]
    out = np.zeros((rows, cols), dtype=bool)
    for row in range(rows):
        for col in range(cols):
            lat, lon = _cell_latlon(row, col, rows, cols)
            nr = max(0, min(land.shape[0] - 1, int((90.0 - lat) / 180.0 * land.shape[0])))
            nc = int((lon + 180.0) / 360.0 * land.shape[1]) % land.shape[1]
            out[row, col] = land[nr, nc]
    return out


def _snap_land(lat: float, lon: float, land: np.ndarray,
               radius_km: float) -> Optional[Tuple[float, float, int, int]]:
    rows, cols = land.shape
    row, col = _reading_cell(lat, lon, rows, cols)
    if land[row, col]:
        return round(lat, 4), round(lon, 4), row, col
    points = np.argwhere(land)
    if not len(points):
        return None
    lat0, lon0 = math.radians(lat), math.radians(lon)
    clat = np.radians(90.0 - (points[:, 0] + 0.5) * 180.0 / rows)
    clon = np.radians(-180.0 + (points[:, 1] + 0.5) * 360.0 / cols)
    a = (np.sin((clat - lat0) / 2.0) ** 2
         + np.cos(lat0) * np.cos(clat) * np.sin((clon - lon0) / 2.0) ** 2)
    distance = 2.0 * np.arcsin(np.sqrt(np.minimum(1.0, np.maximum(0.0, a))))
    k = int(np.argmin(distance))
    cell_km = math.pi * float(radius_km) / max(rows, 1)
    if float(distance[k]) * radius_km > 2.0 * cell_km + 1e-6:
        return None
    r, c = int(points[k, 0]), int(points[k, 1])
    flat, flon = _cell_latlon(r, c, rows, cols)
    return flat, flon, r, c


def _lonlat(points: Sequence[Mapping[str, Any]]) -> List[List[float]]:
    return [[float(point["lon"]), float(point["lat"])] for point in points]


def _polygon_mask(points: Sequence[Mapping[str, Any]], rows: int, cols: int) -> np.ndarray:
    from .drawn_rivers import polygon_mask
    return polygon_mask(_lonlat(points), cols, rows)


def _line_cells(points: Sequence[Mapping[str, Any]], rows: int, cols: int) -> List[Tuple[int, int]]:
    from .drawn_rivers import river_cells
    return river_cells(_lonlat(points), cols, rows)


def _polygon_centre(points: Sequence[Mapping[str, Any]]) -> Tuple[float, float]:
    from .drawn_rivers import polygon_centroid
    lon, lat = polygon_centroid(_lonlat(points))
    return round(lat, 4), round(lon, 4)


def _polygon_area(points: Sequence[Mapping[str, Any]], radius_km: float) -> float:
    from .drawn_rivers import polygon_area_km2
    return float(polygon_area_km2(_lonlat(points), radius_km))


def _path_length(points: Sequence[Mapping[str, Any]], radius_km: float) -> float:
    def km(a, b):
        p1, p2 = math.radians(a["lat"]), math.radians(b["lat"])
        dp = p2 - p1
        dl = math.radians(b["lon"] - a["lon"])
        value = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
        return 2.0 * radius_km * math.asin(math.sqrt(min(1.0, max(0.0, value))))
    return sum(km(a, b) for a, b in zip(points, points[1:]))


def _in_polygon(lat: float, lon: float, points: Sequence[Mapping[str, Any]]) -> bool:
    ring = _lonlat(points)
    x, y = lon, lat
    inside = False
    for index in range(len(ring)):
        x0, y0 = ring[index]
        x1, y1 = ring[(index + 1) % len(ring)]
        if (y0 > y) != (y1 > y):
            if x < (x1 - x0) * (y - y0) / (y1 - y0) + x0:
                inside = not inside
    return inside


def _clear_grids(grids: Mapping[str, np.ndarray], cells: Iterable[Tuple[int, int]],
                 passage_code: Optional[int] = None) -> None:
    passage = grids.get("passage")
    biome = grids.get("biome")
    tier = grids.get("tier")
    for row, col in cells:
        if 0 <= row < passage.shape[0] and 0 <= col < passage.shape[1]:
            if passage_code is None or passage[row, col] == passage_code:
                passage[row, col] = 0
            if passage[row, col] == 0:
                if biome is not None:
                    biome[row, col] = 0
                if tier is not None:
                    tier[row, col] = 0


def _clip_points(points: Sequence[Mapping[str, Any]], erased: set[Tuple[int, int]],
                 rows: int, cols: int) -> Optional[List[Dict[str, float]]]:
    """The longest surviving run of a polyline outside the erased cells."""
    if len(points) < 2:
        return None
    def as_dict(point):
        if isinstance(point, Mapping):
            return {"lat": float(point["lat"]), "lon": float(point["lon"])}
        return {"lat": float(point[1]), "lon": float(point[0])}

    clean = [as_dict(point) for point in points]
    segments: List[bool] = []
    for first, second in zip(clean, clean[1:]):
        cells = set(_line_cells([first, second], rows, cols))
        segments.append(not (cells & erased))
    if all(segments):
        return clean
    runs: List[List[Dict[str, float]]] = []
    current: List[Dict[str, float]] = [clean[0]]
    for index, ok in enumerate(segments):
        if ok:
            current.append(clean[index + 1])
        else:
            if len(current) >= 2:
                runs.append(current)
            current = [clean[index + 1]]
    if len(current) >= 2:
        runs.append(current)
    if not runs:
        return None
    return max(runs, key=len)


def _counts(records: Dict[str, Any], grids: Mapping[str, np.ndarray], radius_km: float,
            land: Optional[np.ndarray] = None) -> None:
    from .underworld import BIOMES, TIER_NAMES, PORTAL_LABELS
    rows, cols = records["shape"]
    area = np.empty((rows, cols), dtype=float)
    for row in range(rows):
        lat = math.radians(90.0 - (row + 0.5) * 180.0 / rows)
        area[row, :] = (2.0 * math.pi * radius_km * radius_km / rows / cols) * max(0.0, math.cos(lat))
    passage = grids["passage"]
    biome = grids["biome"]
    tier = grids["tier"]
    heat = grids["heat"]
    extent = passage > 0
    counts = records.setdefault("counts", {})
    counts.update({
        "caverns": len(records.get("caverns") or []),
        "tunnels": len(records.get("tunnels") or []),
        "rivers": len(records.get("rivers") or []),
        "seas": len(records.get("seas") or []),
        "portals": len(records.get("portals") or []),
        "portal_kinds": {kind: sum(1 for p in records.get("portals") or [] if p.get("kind") == kind)
                         for kind in PORTAL_LABELS if any(p.get("kind") == kind for p in records.get("portals") or [])},
        "extent_km2": round(float(area[extent].sum()), -3),
        "biomes_km2": {key: round(float(area[biome == value].sum()), -3)
                       for value, key, *_ in BIOMES if (biome == value).any()},
        "tiers_km2": {TIER_NAMES[value]: round(float(area[tier == value].sum()), -3)
                      for value in (1, 2, 3)},
        "tunnel_km": round(sum(float(t.get("length_km") or 0.0) for t in records.get("tunnels") or []), 1),
        "heat_km2": round(float(area[heat > 0].sum()), -3),
    })
    if land is not None:
        land_area = float(area[np.asarray(land, dtype=bool)].sum())
        counts["land_share"] = round(float(area[extent & np.asarray(land, dtype=bool)].sum())
                                      / max(land_area, 1.0), 3)


def apply(records: Dict[str, Any], grids: Dict[str, np.ndarray],
          edits: Sequence[Mapping[str, Any]], *, fields: Mapping[str, Any],
          radius_km: float) -> Dict[str, Any]:
    """Apply validated edits in order to the rule reading, in place.

    Author features do not count against the derived MAX_* caps. Returns the
    report placed on the records under ``underworld_edits`` and
    ``unplaced_edits``.
    """
    from .underworld import (
        BIOME_KEYS, BIOME_VALUES, CAVERN_KINDS, KIND_LABELS, PASSAGE_CAVERN,
        PASSAGE_PORTAL, PASSAGE_RIVER, PASSAGE_SEA, PASSAGE_TUNNEL, PORTAL_LABELS,
        TIER_DEPTH_M, TIER_NAMES,
    )
    rows, cols = records["shape"]
    factor = int(records.get("factor") or 1)
    land = _land_on_reading_grid(fields, rows, cols, factor)
    passage = grids["passage"]
    biome = grids["biome"]
    tier_grid = grids["tier"]
    caverns = records.setdefault("caverns", [])
    tunnels = records.setdefault("tunnels", [])
    rivers = records.setdefault("rivers", [])
    seas = records.setdefault("seas", [])
    portals = records.setdefault("portals", [])
    applied: List[Dict[str, Any]] = []
    unplaced: List[Dict[str, Any]] = []
    removed_portals: List[Dict[str, Any]] = []
    reverse_cavern = {value: key for key, value in CAVERN_KINDS.items()}

    passage_priority = {PASSAGE_TUNNEL: 1, PASSAGE_RIVER: 2, PASSAGE_SEA: 3,
                        PASSAGE_CAVERN: 4, PASSAGE_PORTAL: 5}

    def mark(cells: Iterable[Tuple[int, int]], code: int, biome_value: int, tier_value: int) -> None:
        for row, col in cells:
            if 0 <= row < rows and 0 <= col < cols:
                occurred = int(passage[row, col])
                # A tunnel drawn between two portals or through a hall must
                # not wipe out the portals and halls it joins: the travel
                # surface needs every portal marker to survive the crossing.
                if occurred == 0 or passage_priority.get(code, 0) >= passage_priority.get(occurred, 0):
                    passage[row, col] = code
                if biome[row, col] == 0:
                    biome[row, col] = biome_value
                if tier_grid[row, col] == 0:
                    tier_grid[row, col] = tier_value

    def gone(edit: Mapping[str, Any], reason: Text | str) -> None:
        unplaced.append({
            "id": edit["id"], "kind": edit["kind"], "tier": edit["tier"],
            "reason": str(reason),
        })

    for edit in edits:
        op = edit["kind"]
        tier = int(edit["tier"])
        tier_name = TIER_NAMES[tier]
        low, high = TIER_DEPTH_M[tier]
        if op in {"add_cavern", "erase_cavern"}:
            polygon = edit["polygon"]
            mask = _polygon_mask(polygon, rows, cols)
            if op == "add_cavern":
                if not mask.any():
                    gone(edit, Text("the cavern area is outside the underworld grid"))
                    continue
                lat, lon = _polygon_centre(polygon)
                row, col = _reading_cell(lat, lon, rows, cols)
                kind = edit["cavern_kind"]
                area = _polygon_area(polygon, radius_km)
                name = edit.get("name") or KIND_LABELS.get(kind, "Cavern")
                record = {
                    "id": edit["id"], "kind": kind, "setting": reverse_cavern.get(kind, "karst"),
                    "source": "author", "row": row, "col": col, "lat": lat, "lon": lon,
                    "tier": tier_name, "depth_m": int(round((low + high) / 2.0, -1)),
                    "span_km": round(max(4.0, 2.0 * math.sqrt(area / math.pi)), 1),
                    "openness": 1.0, "area_km2": round(area, -1),
                    "polygon": [dict(point) for point in polygon], "name": name,
                    "label": name, "kind_label": KIND_LABELS.get(kind, kind),
                    "reason": "Added by the author",
                    "biome": BIOME_KEYS.get(int(biome[row, col]), "dripstone"),
                }
                caverns.append(record)
                mark(np.argwhere(mask), PASSAGE_CAVERN, BIOME_VALUES["dripstone"], tier)
                applied.append({"id": edit["id"], "kind": op, "feature_id": record["id"]})
            else:
                wanted = edit.get("cavern_kind")
                def hit(row):
                    if row.get("polygon"):
                        return bool(_polygon_mask(row["polygon"], rows, cols)[mask].any())
                    return (_in_polygon(float(row["lat"]), float(row["lon"]), polygon)
                            or (row.get("row") is not None and mask[row["row"], row["col"]]))
                removed = [row for row in caverns
                           if (wanted is None or row.get("kind") == wanted) and hit(row)]
                if not removed:
                    gone(edit, Text("no cavern lies in the erased area"))
                    continue
                caverns[:] = [row for row in caverns if row not in removed]
                for row in removed:
                    cells = [tuple(cell) for cell in np.argwhere(_polygon_mask(row["polygon"], rows, cols))] \
                        if row.get("polygon") else []
                    if row.get("row") is not None:
                        cells.append((int(row["row"]), int(row["col"])))
                    _clear_grids(grids, cells, PASSAGE_CAVERN)
                _clear_grids(grids, np.argwhere(mask), PASSAGE_CAVERN)
                applied.append({"id": edit["id"], "kind": op, "removed": len(removed)})
        elif op in {"add_sea", "erase_sea"}:
            polygon = edit["polygon"]
            mask = _polygon_mask(polygon, rows, cols)
            if op == "add_sea":
                if not mask.any():
                    gone(edit, Text("the sea area is outside the underworld grid"))
                    continue
                lat, lon = _polygon_centre(polygon)
                row, col = _reading_cell(lat, lon, rows, cols)
                area = _polygon_area(polygon, radius_km)
                name = edit.get("name") or KIND_LABELS["underground_sea"]
                record = {
                    "id": edit["id"], "kind": "underground_sea", "source": "author",
                    "row": row, "col": col, "lat": lat, "lon": lon, "tier": tier_name,
                    "area_km2": round(area, -1), "depth_m": int(round((low + high) / 2.0, -1)),
                    "renewable": False, "polygon": [dict(point) for point in polygon],
                    "name": name, "label": name,
                    "kind_label": KIND_LABELS["underground_sea"],
                    "reason": "Added by the author",
                    "biome": BIOME_KEYS.get(int(biome[row, col]), "underground_sea"),
                }
                seas.append(record)
                mark(np.argwhere(mask), PASSAGE_SEA, BIOME_VALUES["underground_sea"], tier)
                applied.append({"id": edit["id"], "kind": op, "feature_id": record["id"]})
            else:
                def hit(row):
                    if row.get("polygon"):
                        return bool(_polygon_mask(row["polygon"], rows, cols)[mask].any())
                    return (_in_polygon(float(row["lat"]), float(row["lon"]), polygon)
                            or (row.get("row") is not None and mask[row["row"], row["col"]]))
                removed = [row for row in seas if hit(row)]
                if not removed:
                    gone(edit, Text("no underground sea lies in the erased area"))
                    continue
                seas[:] = [row for row in seas if row not in removed]
                _clear_grids(grids, np.argwhere(mask), PASSAGE_SEA)
                applied.append({"id": edit["id"], "kind": op, "removed": len(removed)})
        elif op in {"add_tunnel", "erase_tunnel", "add_river", "erase_river"}:
            points = edit["points"]
            is_river = "river" in op
            cells = _line_cells(points, rows, cols)
            if op.startswith("add_"):
                if not cells:
                    gone(edit, Text("the line is outside the underworld grid"))
                    continue
                length = _path_length(points, radius_km)
                name = edit.get("name") or ("Underground river" if is_river else "Tunnel")
                record = {
                    "id": edit["id"], "kind": "underground_river" if is_river else "tunnel",
                    "source": "author", "tier": tier_name,
                    "points": [[float(p["lon"]), float(p["lat"])] for p in points],
                    "lat": points[0]["lat"], "lon": points[0]["lon"],
                    "length_km": round(length, 1), "name": name, "label": name,
                    "outlet_lat": points[-1]["lat"], "outlet_lon": points[-1]["lon"],
                    "outlet": "sump", "under_sea_cells": int(sum(not land[r, c] for r, c in cells)),
                    "reason": "Added by the author",
                }
                if is_river:
                    rivers.append(record)
                    mark(cells, PASSAGE_RIVER, BIOME_VALUES["glow_lakes"], tier)
                else:
                    record["a"] = record["b"] = edit["id"]
                    tunnels.append(record)
                    mark(cells, PASSAGE_TUNNEL, BIOME_VALUES["dripstone"], tier)
                applied.append({"id": edit["id"], "kind": op, "feature_id": record["id"]})
                continue
            erased_cells = set(cells)
            group = rivers if is_river else tunnels
            removed_any = False
            kept = []
            for row in group:
                row_points = row.get("points") or []
                if not row_points:
                    kept.append(row)
                    continue
                clipped = _clip_points(row_points, erased_cells, rows, cols)
                if clipped is None:
                    removed_any = True
                    continue
                if len(clipped) != len(row_points):
                    removed_any = True
                    row["points"] = [[p["lon"], p["lat"]] for p in clipped]
                    row["length_km"] = round(_path_length(clipped, radius_km), 1)
                    row["lat"], row["lon"] = clipped[0]["lat"], clipped[0]["lon"]
                    if is_river:
                        row["outlet_lat"], row["outlet_lon"] = clipped[-1]["lat"], clipped[-1]["lon"]
                        row["outlet"] = "sump"
                kept.append(row)
            if not removed_any:
                gone(edit, Text("no tunnel or river crosses the erased line"))
                continue
            group[:] = kept
            _clear_grids(grids, erased_cells, PASSAGE_RIVER if is_river else PASSAGE_TUNNEL)
            applied.append({"id": edit["id"], "kind": op})
        elif op == "place_portal":
            snapped = _snap_land(float(edit["lat"]), float(edit["lon"]), land, radius_km)
            if snapped is None:
                gone(edit, Text("there is no land for the portal to stand on"))
                continue
            lat, lon, row, col = snapped
            kind = edit["portal_kind"]
            name = edit.get("name") or PORTAL_LABELS[kind]
            record = {
                "id": edit["id"], "kind": kind, "source": "author", "name": name,
                "label": name, "kind_label": PORTAL_LABELS[kind], "lat": lat, "lon": lon,
                "row": row, "col": col, "tier": tier_name,
                "biome": BIOME_KEYS.get(int(biome[row, col]), "dripstone"),
            }
            portals.append(record)
            mark([(row, col)], PASSAGE_PORTAL, BIOME_VALUES["dripstone"], tier)
            applied.append({"id": edit["id"], "kind": op, "feature_id": record["id"]})
        elif op in {"move_portal", "remove_portal"}:
            target = next((row for row in portals if str(row.get("id")) == edit["target_id"]), None)
            if target is None:
                gone(edit, Text("the portal no longer exists"))
                continue
            if op == "remove_portal":
                removed_portals.append({key: target.get(key) for key in
                                        ("id", "kind", "source", "source_id", "name", "lat", "lon")})
                portals.remove(target)
                _clear_grids(grids, [(int(target.get("row", -1)), int(target.get("col", -1)))],
                             PASSAGE_PORTAL)
                applied.append({"id": edit["id"], "kind": op, "feature_id": target.get("id")})
                continue
            snapped = _snap_land(float(edit["lat"]), float(edit["lon"]), land, radius_km)
            if snapped is None:
                gone(edit, Text("there is no land for the portal to stand on"))
                continue
            lat, lon, row, col = snapped
            _clear_grids(grids, [(int(target.get("row", -1)), int(target.get("col", -1)))],
                         PASSAGE_PORTAL)
            target.update({"lat": lat, "lon": lon, "row": row, "col": col, "tier": tier_name})
            if edit.get("portal_kind"):
                target["kind"] = edit["portal_kind"]
                target["kind_label"] = PORTAL_LABELS[edit["portal_kind"]]
            target["source"] = "author"
            target["moved"] = True
            mark([(row, col)], PASSAGE_PORTAL, BIOME_VALUES["dripstone"], tier)
            applied.append({"id": edit["id"], "kind": op, "feature_id": target.get("id")})
        elif op == "rename":
            groups = [caverns, seas, rivers, portals, tunnels]
            target = next((row for group in groups for row in group
                           if str(row.get("id")) == edit["target_id"]), None)
            if target is None:
                gone(edit, Text("the place to rename no longer exists"))
                continue
            target["name"] = edit["name"]
            target["label"] = edit["name"]
            target["renamed_by_author"] = True
            applied.append({"id": edit["id"], "kind": op, "feature_id": target.get("id")})
    report = {"count": len(edits), "applied": applied, "unplaced": unplaced}
    if removed_portals:
        report["removed_portals"] = removed_portals
    records["underworld_edits"] = report
    records["unplaced_edits"] = unplaced
    records["unplaced"] = unplaced
    _counts(records, grids, radius_km, land)
    return report
