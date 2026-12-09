"""The author's own regions on a continent's, a region's and a disc's own map.

world/own_regions.py keeps one set of regions for the whole world, in
degrees, and reads them on the World map's grid. The finer maps a world
holds -- a continent's (world/continents.py), a region's
(world/region_maps.py) and a disc's, which is a region world's own region
(world/disc_worlds.py) -- draw their ground on an equal-area plane of their
own (``frames.LAEAFrame``; a disc's is centred on its hub). Here the same
regions are read on that plane:

* :func:`read_map` -- the regions on one map's cells, a grid at most
  :data:`MAX_SIDE` cells along its longer side: the Regions panel draws
  and paints there (own_regions.change ``map``), its tint is packed from it
  (own_regions.field_payload) and its list measured on it
  (own_regions.listing_for);
* :func:`natural_on` and :func:`masks_on` -- the natural regions as edited
  and the author's regions on any frame's own cells, for the continent
  catalogue's names, Find places and cards (world/continent_gazetteer.py);
* :func:`region_view` -- a region map's peoples record with the world's
  natural regions as edited (:func:`natural_rows`) and the author's
  regions laid out among its names (world/region_peoples.read), their
  cards (:func:`region_dossier`) and the author's regions' atlas plates;
* :func:`home_measured`, :func:`home_features` and :func:`home_here` -- a
  region world's regions read on its home map for its World map's
  measures, names and cell readings, whose host planet's cells are far
  coarser than the region drawn;
* :func:`disc_features` -- the regions on a disc's own plane, in km from
  its hub, for the disc's GeoJSON (world/disc_worlds.geojson).

Nothing is written: every read is a pure function of own_regions.json and
the saved map, kept for the few maps read last.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import threading
from collections import OrderedDict
from typing import Any, Dict, List, Mapping, Optional, Tuple

import numpy as np

from . import own_regions as own
from .ui_text import Text

#: The Regions panel's grid on a finer map: at most this many cells along
#: its longer side, the map's own cells taken in equal steps.
MAX_SIDE = 1024
#: A region map is read on the finest of its nested steps no longer than
#: this along its longer side (then taken in steps to :data:`MAX_SIDE`).
MAX_STEP_SIDE = 2 * MAX_SIDE
#: An own region named on a region map: its name's priority among the
#: region's own names (below the towns, above the ruling realm's).
REGION_MAP_PRIORITY = 70
#: A natural region named on a region map: below the author's own, above
#: the ruling realm's (world/region_peoples.REALM_LABEL_PRIORITY).
NATURAL_MAP_PRIORITY = 60
#: A natural region is named on a region map when it holds at least this
#: share of the map's land and this many of its cells: a sliver at the
#: map's edge is not.
NATURAL_MIN_SHARE = 0.005
NATURAL_MIN_CELLS = 16

_MAP = re.compile(r"(continent):(\d{1,4})|(region):([A-Za-z0-9_-]{1,80}):(standard|high|ultra)")
_LOCK = threading.Lock()
_HELD: "OrderedDict[tuple, Dict[str, Any]]" = OrderedDict()
_HOLD = 3


def parse_map(value: Any) -> Dict[str, Any]:
    """A map named by the panel: ``continent:3``, ``region:<id>:<level>``
    or the same as a record (``{"kind", "number"}`` or ``{"kind",
    "region", "level"}``)."""
    if isinstance(value, Mapping):
        if value.get("kind") == "continent":
            value = f"continent:{value.get('number')}"
        elif value.get("kind") == "region":
            value = f"region:{value.get('region')}:{value.get('level') or 'standard'}"
    match = _MAP.fullmatch(str(value or ""))
    if not match:
        raise ValueError(Text("That map is not one of this world's."))
    if match.group(1):
        return {"kind": "continent", "number": int(match.group(2))}
    return {"kind": "region", "region": match.group(4), "level": match.group(5)}


def map_key(ref: Mapping[str, Any]) -> str:
    if ref["kind"] == "continent":
        return f"continent:{ref['number']}"
    return f"region:{ref['region']}:{ref['level']}"


def sampled(frame, land: np.ndarray, natural: np.ndarray, side: int = MAX_SIDE):
    """A frame and its fields taken in equal steps of whole cells, so the
    longer side holds at most ``side`` cells. Returns (frame, land, natural)."""
    from .frames import LAEAFrame
    stride = max(1, int(math.ceil(max(frame.w, frame.h) / float(side))))
    if stride == 1:
        return frame, np.asarray(land, dtype=bool), np.asarray(natural, dtype=np.int32)
    width, height = -(-frame.w // stride), -(-frame.h // stride)
    rows = np.minimum(np.arange(height) * stride + stride // 2, frame.h - 1)
    cols = np.minimum(np.arange(width) * stride + stride // 2, frame.w - 1)
    coarse = LAEAFrame(frame.lat0, frame.lon0, frame.cell_km * stride, width, height,
                       frame.radius_km, x_min_km=frame.x_min_km, y_max_km=frame.y_max_km)
    return (coarse, np.asarray(land, dtype=bool)[np.ix_(rows, cols)],
            np.asarray(natural, dtype=np.int32)[np.ix_(rows, cols)])


def _continent_grid(world_dir: str, number: int):
    from . import continents as cn
    from .continent_generation import generated_fields
    record = cn.continent_record(world_dir, number)
    if record.get("status") not in ("generated", "partial"):
        raise FileNotFoundError("Generate this continent's map first")
    continent = cn._find(cn.analyse(world_dir), number)
    cf = continent["frames"]["standard"]
    fields = generated_fields(world_dir, number, ["land", "physiographic_region"])
    land = np.asarray(fields["land"], dtype=bool) & cf.inside()
    natural = np.where(land, np.asarray(fields["physiographic_region"], dtype=np.int32), -1)
    return cf.frame, land, natural


def region_frames(world_dir: str, rid: str, level: str):
    """A built region map's finest frame, and the step it is read on here."""
    from .region_views import _plan
    plan, _record = _plan(world_dir, rid, level)
    steps = plan["steps"]
    step = next((sf for sf in reversed(steps) if max(sf.frame.w, sf.frame.h) <= MAX_STEP_SIDE),
                steps[0])
    return plan, steps[-1].frame, step


def _region_grid(world_dir: str, rid: str, level: str):
    from .region_generation import level_fields
    plan, _finest, step = region_frames(world_dir, rid, level)
    fields = level_fields(world_dir, rid, level, ["land", "physiographic_region"], step=step.step,
                          plan=plan)
    land = np.asarray(fields["land"], dtype=bool)
    natural = fields.get("physiographic_region")
    natural = (np.where(land, np.asarray(natural, dtype=np.int32), -1) if natural is not None
               and np.shape(natural) == land.shape else np.full(land.shape, -1, np.int32))
    return step.frame, land, natural


def _map_stamp(world_dir: str, ref: Mapping[str, Any]) -> tuple:
    if ref["kind"] == "continent":
        from .continents import record_path
        path = record_path(world_dir, int(ref["number"]))
    else:
        from .region_generation import build_path
        path = build_path(world_dir, ref["region"], ref["level"])
    try:
        info = os.stat(path)
        return (info.st_mtime_ns, info.st_size)
    except OSError:
        return (None, None)


def read_map(world_dir: str, value: Any) -> Dict[str, Any]:
    """The regions read on one finer map's cells (own_regions.read_on), with
    the map's ``ref``. Raises ``ValueError`` for a map the world does not
    have and ``FileNotFoundError`` for one not built."""
    ref = parse_map(value)
    held = own.state(world_dir)
    key = (os.path.realpath(world_dir), map_key(ref), own._stamp(world_dir),
           _map_stamp(world_dir, ref))
    with _LOCK:
        if key in _HELD:
            _HELD.move_to_end(key)
            return _HELD[key]
    try:
        if ref["kind"] == "continent":
            frame, land, natural = _continent_grid(world_dir, int(ref["number"]))
        else:
            frame, land, natural = _region_grid(world_dir, ref["region"], ref["level"])
    except (KeyError, LookupError) as exc:
        raise ValueError(Text("That map is not one of this world's.")) from exc
    frame, land, natural = sampled(frame, land, natural)
    read = own.read_on(own.FrameGround(frame, land, natural), held["document"], held["known"])
    read["ref"] = map_key(ref)
    with _LOCK:
        _HELD[key] = read
        while len(_HELD) > _HOLD:
            _HELD.popitem(last=False)
    return read


def natural_on(world_dir: str, frame, land: np.ndarray, natural: np.ndarray) -> np.ndarray:
    """A frame's natural regions (``natural``, on its own cells) as the
    author edited them, in the same type; unchanged with no edits."""
    if not os.path.isfile(os.path.join(world_dir, own.FILE)):
        return natural
    try:
        held = own.state(world_dir)
    except (OSError, ValueError, KeyError):
        return natural
    edits = held["document"]["natural"]
    if not edits:
        return natural
    land = np.asarray(land, dtype=bool)
    ground = own.FrameGround(frame, land, natural)
    edited = own.apply_natural_edits(np.where(land, natural, -1), land, edits, held["known"],
                                     rasterise=ground.mask)
    return np.where(land, edited, natural).astype(np.asarray(natural).dtype)


def masks_on(world_dir: str, frame, shape: Tuple[int, int]):
    """The author's regions (records) and each one's cells on a frame's own
    cells; none for a world with no regions file."""
    if not os.path.isfile(os.path.join(world_dir, own.FILE)):
        return [], {}
    try:
        rows = own.load(world_dir)["regions"]
    except (OSError, ValueError):
        return [], {}
    blank = np.zeros(tuple(shape), dtype=bool)
    ground = own.FrameGround(frame, blank, np.full(tuple(shape), -1, np.int32))
    return rows, {row["id"]: own.shape_mask(row, ground.mask) for row in rows}


def _digest(value: Any) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode("utf-8")
                          ).hexdigest()[:16]


_DIGESTS: Dict[str, tuple] = {}


def _digests(world_dir: str) -> Tuple[str, str]:
    """The natural edits' and the own regions' digests, read once per saved
    state of the regions file (every label tile of a map asks)."""
    path = os.path.join(world_dir, own.FILE)
    try:
        info = os.stat(path)
        stamp = (info.st_mtime_ns, info.st_size)
    except OSError:
        return "", ""
    key = os.path.realpath(path)
    with _LOCK:
        held = _DIGESTS.get(key)
        if held and held[0] == stamp:
            return held[1]
    try:
        document = own.load(world_dir)
    except (OSError, ValueError):
        return "", ""
    digests = (_digest(document["natural"]) if document["natural"] else "",
               _digest([[row["id"], row["name"], row["kind"], row["parts"], bool(row.get("plate")),
                         row.get("notes")] for row in document["regions"]]) if document["regions"] else "")
    with _LOCK:
        _DIGESTS[key] = (stamp, digests)
    return digests


def natural_digest(world_dir: str) -> str:
    """Changes whenever an edit to the natural regions does: a map that
    names its natural regions finds them again."""
    return _digests(world_dir)[0]


def regions_digest(world_dir: str) -> str:
    """Changes whenever an own region's name, kind, ground, notes or plate do."""
    return _digests(world_dir)[1]


def regions_here(world_dir: str, ref: Mapping[str, Any], lat: float, lon: float) -> List[Dict[str, Any]]:
    """The author's regions that take in one point of a finer map, read on
    its own cells, for the map's cell reading."""
    if not os.path.isfile(os.path.join(world_dir, own.FILE)):
        return []
    try:
        read = read_map(world_dir, ref)
    except (OSError, ValueError, KeyError):
        return []
    ground = read["ground"]
    x, y = ground.frame.forward_km(np.array([float(lat)]), np.array([float(lon)]))
    if not (math.isfinite(float(x[0])) and math.isfinite(float(y[0]))):
        return []
    col = int(math.floor((float(x[0]) - ground.frame.x_min_km) / ground.cell_km))
    row = int(math.floor((ground.frame.y_max_km - float(y[0])) / ground.cell_km))
    if not (0 <= row < ground.height and 0 <= col < ground.width):
        return []
    return [{"id": region["id"], "name": region["name"], "kind": region["kind"],
             "kind_label": own.KIND_LABELS[region["kind"]]}
            for region in read["document"]["regions"] if read["masks"][region["id"]][row, col]]


def with_regions_here(world_dir: str, ref: Mapping[str, Any], cell: Dict[str, Any]) -> Dict[str, Any]:
    """A finer map's cell reading (``latitude``, ``longitude``) with the
    author's regions that take it in, as ``own_regions``."""
    try:
        here = regions_here(world_dir, ref, float(cell["latitude"]), float(cell["longitude"]))
    except (KeyError, TypeError, ValueError):
        here = []
    if here:
        cell["own_regions"] = here
    return cell


# ---------------------------------------------------------------------------
# A region world's World map, read on its home map
# ---------------------------------------------------------------------------

def home_ref(world_dir: str) -> Optional[Dict[str, Any]]:
    """A region world's own region, its home map, as a map; None for any
    other world."""
    from .manifest import load_manifest
    record = (load_manifest(world_dir) or {}).get("region_world")
    if not isinstance(record, Mapping) or not record.get("region"):
        return None
    return {"kind": "region", "region": str(record["region"]),
            "level": str(record.get("level") or "standard")}


def home_read(world_dir: str) -> Optional[Dict[str, Any]]:
    """A region world's regions read on its home map (:func:`read_map`),
    whose cells are far finer than its host planet's; None for any other
    world, one with no regions file or a home map not built."""
    if not os.path.isfile(os.path.join(world_dir, own.FILE)):
        return None
    ref = home_ref(world_dir)
    if ref is None:
        return None
    try:
        return read_map(world_dir, ref)
    except (OSError, ValueError, KeyError):
        return None


def _world_cells(lat, lon, shape: Tuple[int, int]) -> Tuple[np.ndarray, np.ndarray]:
    """Points' places on the World map's grid, in cells (a cell's centre at
    a half): rows down from the north pole, columns east of the date line."""
    height, width = shape
    rows = (90.0 - np.asarray(lat, dtype=float)) / 180.0 * height - 0.5
    cols = (np.asarray(lon, dtype=float) + 180.0) / 360.0 * width - 0.5
    return np.clip(rows, 0.0, height - 1.0), np.clip(cols, -0.5, width - 0.5)


def home_measured(world_dir: str, shape: Tuple[int, int]) -> Dict[str, Dict[str, Any]]:
    """A region world's own regions measured on its home map, by id, each
    one with ground there: its area, land share and centre are the home
    map's, its anchor's row and column the World map grid's cell under it.
    Empty for any other world."""
    read = home_read(world_dir)
    if read is None:
        return {}
    out = {}
    for row in own.measured_regions(read):
        if not row.get("area_km2") or not row.get("anchor"):
            continue
        anchor = row["anchor"]
        r, c = _world_cells(anchor["latitude_deg"], anchor["longitude_deg"], shape)
        out[row["id"]] = {**row, "anchor": {**anchor, "row": int(round(float(r))),
                                            "col": int(round(float(c))) % shape[1]}}
    return out


def home_features(world_dir: str, shape: Tuple[int, int]) -> Dict[str, Dict[str, Any]]:
    """A region world's own regions as its World map names them, by id: the
    label's anchor and spine found on the home map and carried onto the
    World map's grid (in its cells), and how far across each one is there.
    A region too small to cross a World cell is still named, over its
    ground. Empty for any other world."""
    from .continent_features import _axis, interior_cell, spine_path
    read = home_read(world_dir)
    if read is None:
        return {}
    ground = read["ground"]
    grid = (ground.height, ground.width)
    world_cell_km = math.pi * ground.radius_km / shape[0]
    out = {}
    for row in read["document"]["regions"]:
        mask = read["masks"].get(row["id"])
        if mask is None or not mask.any():
            continue
        cells = np.flatnonzero(mask.ravel())
        r, c = interior_cell(cells, grid)
        lat, lon = ground.centres(np.array([r]), np.array([c]))
        ar, ac = _world_cells(lat, lon, shape)
        across = (_axis(cells, grid)[0] if len(cells) > 1 else 1.0) * ground.cell_km
        entry = {"anchor": (float(ar[0]), float(ac[0])),
                 "extent_cells": max(1.0, across / world_cell_km), "path": None}
        if len(cells) >= 8:
            spine = spine_path(cells, grid)
            if len(spine) >= 2:
                lat, lon = ground.centres(np.array([p[0] for p in spine]), np.array([p[1] for p in spine]))
                pr, pc = _world_cells(lat, lon, shape)
                # Only a spine at least a World cell long, never across the seam.
                long_enough = math.hypot(float(pr[-1] - pr[0]), float(pc[-1] - pc[0])) >= 1.0
                if long_enough and float(np.ptp(pc)) < shape[1] / 2:
                    entry["path"] = list(zip(pr.tolist(), pc.tolist()))
        out[row["id"]] = entry
    return out


def _home_cells(read: Dict[str, Any], shape: Tuple[int, int]) -> np.ndarray:
    """The World map grid's cell (a flat index; -1 for none) under each of
    the home map's cells, worked out once per read."""
    key = ("world_cells", int(shape[0]), int(shape[1]))
    held = read.get(key)
    if held is None:
        ground = read["ground"]
        rows, cols = np.divmod(np.arange(ground.height * ground.width), ground.width)
        lat, lon = ground.centres(rows, cols)
        ok = np.isfinite(lat) & np.isfinite(lon)
        height, width = shape
        r = np.clip(np.floor((90.0 - np.where(ok, lat, 0.0)) / 180.0 * height), 0, height - 1)
        c = np.floor((np.where(ok, lon, 0.0) + 180.0) / 360.0 * width) % width
        held = np.where(ok, r * width + c, -1).astype(np.int64).reshape(ground.height, ground.width)
        read[key] = held
    return held


def home_here(world_dir: str, shape: Tuple[int, int], row: int, col: int) -> Optional[Dict[str, Any]]:
    """What a region world's home map holds under one cell of its World
    map: ``own_regions``, the author's regions with ground there, and
    ``natural``, the natural region (as edited) of most of the home map's
    ground in it (-1 for none). None where the home map does not reach that
    cell, or for any other world."""
    read = home_read(world_dir)
    if read is None:
        return None
    inside = _home_cells(read, shape) == int(row) * int(shape[1]) + int(col)
    if not inside.any():
        return None
    regions = [{"id": region["id"], "name": region["name"], "kind": region["kind"],
                "kind_label": own.KIND_LABELS[region["kind"]]}
               for region in read["document"]["regions"] if read["masks"][region["id"]][inside].any()]
    values = np.asarray(read["natural"])[inside]
    values = values[values >= 0]
    natural = -1
    if len(values):
        found, counts = np.unique(values, return_counts=True)
        natural = int(found[int(np.argmax(counts))])
    return {"own_regions": regions, "natural": natural}


# ---------------------------------------------------------------------------
# A continent map's features
# ---------------------------------------------------------------------------

def author_features(rows: List[Mapping[str, Any]], masks: Mapping[str, np.ndarray],
                    shape: Tuple[int, int]) -> List[Dict[str, Any]]:
    """The author's regions as a continent map's features
    (world/continent_features.py): kind ``author_region``, ranked by their
    ground on the frame, each named as the author named it and lettered
    along its long axis."""
    from .continent_features import interior_cell, spine_path
    out = []
    for row in rows:
        mask = masks.get(row["id"])
        if mask is None or mask.shape != tuple(shape) or not mask.any():
            continue
        cells = np.flatnonzero(mask.ravel())
        feature = {"id": row["id"], "kind": "author_region", "anchor": list(interior_cell(cells, shape)),
                   "cells": cells, "measure": float(len(cells)), "size_cells": int(len(cells)),
                   "name": {"name": row["name"], "named_by": "author"}, "nameable": True,
                   "own_kind": row["kind"], "kind_label": own.KIND_LABELS[row["kind"]],
                   "realm_index": -1}
        if len(cells) >= 8:
            path = spine_path(cells, shape)
            if len(path) >= 2:
                feature["path"] = path
        if row.get("notes"):
            feature["notes"] = row["notes"]
        if row.get("plate"):
            feature["plate"] = True
            feature["digest"] = _digest(row["parts"])
        out.append(feature)
    out.sort(key=lambda f: (-f["measure"], f["id"]))
    for rank, feature in enumerate(out, 1):
        feature["rank"] = rank
    return out


# ---------------------------------------------------------------------------
# A region map's names and cards
# ---------------------------------------------------------------------------

def _to_finest(grid_frame, finest, rows, cols) -> Tuple[np.ndarray, np.ndarray]:
    """Cell positions on the panel's grid as positions in the region's
    finest cells, through their shared plane."""
    x = grid_frame.x_min_km + (np.asarray(cols, dtype=float) + 0.5) * grid_frame.cell_km
    y = grid_frame.y_max_km - (np.asarray(rows, dtype=float) + 0.5) * grid_frame.cell_km
    return ((finest.y_max_km - y) / finest.cell_km - 0.5, (x - finest.x_min_km) / finest.cell_km - 0.5)


def _map_row(mask: np.ndarray, ground, finest) -> Dict[str, Any]:
    """One set of cells on a region map's panel grid as its names read it:
    measured on its cells, its label's anchor and spine in the region's
    finest cells."""
    from .continent_features import _axis, interior_cell, spine_path
    shape = (ground.height, ground.width)
    scale = ground.cell_km / finest.cell_km
    cells = np.flatnonzero(mask.ravel())
    r, c = interior_cell(cells, shape)
    ar, ac = _to_finest(ground.frame, finest, r, c)
    entry = {"label_cell": [float(ar), float(ac)],
             "extent_cells": float(_axis(cells, shape)[0] * scale) if len(cells) > 1 else scale,
             **own.extent(mask, ground)}
    if len(cells) >= 8:
        spine = spine_path(cells, shape)
        if len(spine) >= 2:
            pr, pc = _to_finest(ground.frame, finest, [p[0] for p in spine], [p[1] for p in spine])
            entry["path"] = [[round(float(a), 2), round(float(b), 2)] for a, b in zip(pr, pc)]
    return entry


def region_rows(world_dir: str, rid: str, level: str) -> List[Dict[str, Any]]:
    """The author's regions on a region map: each one with ground there,
    measured on its cells, its label's anchor and spine in the region's
    finest cells."""
    if not os.path.isfile(os.path.join(world_dir, own.FILE)):
        return []
    try:
        read = read_map(world_dir, {"kind": "region", "region": rid, "level": level})
        _plan, finest, _step = region_frames(world_dir, rid, level)
    except (OSError, ValueError, KeyError):
        return []
    ground = read["ground"]
    out = []
    for row in read["document"]["regions"]:
        mask = read["masks"].get(row["id"])
        if mask is None or not mask.any():
            continue
        entry = {"id": row["id"], "name": row["name"], "kind": row["kind"],
                 "kind_label": own.KIND_LABELS[row["kind"]], **_map_row(mask, ground, finest)}
        if row.get("colour"):
            entry["colour"] = row["colour"]
        if row.get("notes"):
            entry["notes"] = row["notes"]
        if row.get("plate"):
            # Its atlas plate's frame and outline: rings in fractions of the
            # finest frame, as a division's are.
            entry["plate"] = True
            entry["digest"] = _digest(row["parts"])
            entry["outline"] = _outline(ground, finest, mask)
        out.append(entry)
    out.sort(key=lambda entry: (-entry["area_km2"], entry["id"]))
    return out


def natural_names(world_dir: str, *, author_only: bool = False) -> Dict[str, Dict[str, Any]]:
    """The world's natural regions by id (world/physiography.py's report),
    each named as the World map names it: an author's rename in the name
    registry, else the report's own name."""
    from .manifest import read_json
    registry = read_json(os.path.join(world_dir, "name_registry.json"), {}) or {}
    renamed = {str(record.get("feature_id")): str(record.get("canonical"))
               for record in (registry.get("records") or [])
               if isinstance(record, dict) and record.get("type") == "regions"
               and record.get("canonical")
               and (not author_only or record.get("status") in ("accepted", "locked"))}
    out = {}
    for row in own._report_regions(world_dir):
        name = renamed.get(row["id"]) if author_only else renamed.get(row["id"]) or row.get("name")
        if name:
            out[row["id"]] = {**row, "name": str(name)}
    return out


def natural_rows(world_dir: str, rid: str, level: str, *, author_only: bool = False) -> List[Dict[str, Any]]:
    """The world's natural regions on a region map, as the author edited
    them (world/own_regions.py: a hidden one is gone, a merged one is the
    region it joined, a repainted one has its new ground), each with ground
    there and a name: measured on the map's cells, its label's anchor and
    spine in the region's finest cells, largest first. A sliver at the
    map's edge, under :data:`NATURAL_MIN_SHARE` of its land, is not named."""
    try:
        read = read_map(world_dir, {"kind": "region", "region": rid, "level": level})
        _plan, finest, _step = region_frames(world_dir, rid, level)
    except (OSError, ValueError, KeyError, FileNotFoundError):
        return []
    names = natural_names(world_dir, author_only=author_only)
    if not names:
        return []
    ground = read["ground"]
    natural = np.asarray(read["natural"])
    on_land = natural[ground.land]
    least = max(NATURAL_MIN_CELLS, NATURAL_MIN_SHARE * float(ground.land.sum()))
    values, counts = np.unique(on_land[on_land >= 0], return_counts=True)
    out = []
    for value, count in zip(values.tolist(), counts.tolist()):
        row = names.get(own.natural_id(value))
        if row is None or count < least:
            continue
        entry = {"id": row["id"], "name": row["name"], "kind": "region",
                 **_map_row(natural == value, ground, finest)}
        for key in ("label", "landform", "character"):
            if row.get(key):
                entry[key] = row[key]
        out.append(entry)
    out.sort(key=lambda entry: (-entry["area_km2"], entry["id"]))
    return out


def _outline(ground, finest, mask: np.ndarray) -> List[List[List[float]]]:
    """A set of cells on the panel's grid traced round, as rings in
    fractions of a region's finest frame (x across, y down)."""
    width_km, height_km = finest.w * finest.cell_km, finest.h * finest.cell_km
    rings = []
    for ring in own.trace_corners(mask, ground.LONGEST_CELLS):
        corners = np.asarray(ring, dtype=float)
        x = ground.frame.x_min_km + corners[:, 0] * ground.cell_km
        y = ground.frame.y_max_km - corners[:, 1] * ground.cell_km
        rings.append([[round(float(a), 6), round(float(b), 6)]
                      for a, b in zip((x - finest.x_min_km) / width_km, (finest.y_max_km - y) / height_km)])
    return rings


def label_candidates(rows: List[Mapping[str, Any]], shape: Tuple[int, int], *,
                     kind: str = "author_region") -> List[Dict[str, Any]]:
    """A region map's label candidates for the author's regions, or with
    ``kind="region"`` for the natural regions (world/continent_labels.py),
    along each one's spine where it has one; a natural region is set
    across its ground as a continent sets one."""
    from .continent_labels import STYLES, _candidate
    placement, size, upper, track, bold, italic, _priority, zoom = STYLES[kind]
    priority = REGION_MAP_PRIORITY if kind == "author_region" else NATURAL_MAP_PRIORITY
    out = []
    for rank, row in enumerate(rows, 1):
        path = row.get("path") if placement == "line" else None
        style = {"kind": kind, "class": kind,
                 "placement": placement if path or placement != "line" else "area", "size": size,
                 "upper": upper, "tracking": track, "bold": bold, "italic": italic,
                 "priority": priority, "zoom": zoom,
                 "anchor": [float(v) for v in row["label_cell"]],
                 "extent_cells": float(row["extent_cells"]), "path": path, "feature": row["id"],
                 "mark": False}
        text = row["name"].upper() if upper else row["name"]
        out.append(_candidate({"id": row["id"], "rank": rank}, text, style, shape=shape,
                              count=len(rows)))
    return out


_VIEWS: "OrderedDict[tuple, tuple]" = OrderedDict()


def _view_stamp(world_dir: str) -> tuple:
    """What a region map's names over its peoples record are read from:
    the regions file, the world's natural regions and their renames."""
    try:
        info = os.stat(os.path.join(world_dir, "name_registry.json"))
        registry = (info.st_mtime_ns, info.st_size)
    except OSError:
        registry = (None, None)
    return own._stamp(world_dir) + (registry,)


def region_view(world_dir: str, record: Dict[str, Any]) -> Dict[str, Any]:
    """A region map's peoples record as the maps read it: ``natural_regions``
    holds the world's natural regions with ground there, as the author
    edited them, ``own_regions`` each of the author's regions there, and
    the labels are laid out again with their names. The saved record is
    never written."""
    rid, level = str(record.get("region")), str(record.get("level") or "standard")
    stamp = _view_stamp(world_dir)
    key = (id(record), stamp)
    with _LOCK:
        held = _VIEWS.get(key)
        if held is not None and held[0] is record:
            return held[1]
    rows = region_rows(world_dir, rid, level)
    # Earth supplies natural features at their observed locations. Its host
    # physiography still contributes any names the author chose explicitly.
    natural = natural_rows(world_dir, rid, level, author_only="earth_features" in record)
    if not rows and not natural:
        return record
    from . import region_peoples as rp
    view = {**record, "own_regions": rows, "natural_regions": natural}
    view["labels"] = rp._labels(view)
    with _LOCK:
        _VIEWS[key] = (record, view)
        while len(_VIEWS) > _HOLD:
            _VIEWS.popitem(last=False)
    return view


def region_brief(row: Mapping[str, Any], shape: Tuple[int, int]) -> Dict[str, Any]:
    """An own region, or a natural one, in a region map's Find places."""
    r, c = row["label_cell"]
    out = {"id": row["id"], "kind": row.get("kind") if row.get("kind") == "region" else "author_region",
           "group": "land", "name": row["name"], "rank": 1,
           "at": [round((c + 0.5) / shape[1], 6), round((r + 0.5) / shape[0], 6)],
           "area_km2": row["area_km2"]}
    if row.get("kind_label"):
        out["kind_label"] = row["kind_label"]
    if row.get("label"):
        out["label"] = row["label"]
    return out


def _held_places(ground, mask: np.ndarray, record: Mapping[str, Any]) -> List[Dict[str, Any]]:
    """The region map's places inside a set of the panel grid's cells."""
    holds = []
    for place in record.get("places") or []:
        lat, lon = place.get("lat"), place.get("lon")
        if lat is None or lon is None:
            continue
        x, y = ground.frame.forward_km(np.array([float(lat)]), np.array([float(lon)]))
        col = int(math.floor((float(x[0]) - ground.frame.x_min_km) / ground.cell_km))
        line = int(math.floor((ground.frame.y_max_km - float(y[0])) / ground.cell_km))
        if 0 <= line < ground.height and 0 <= col < ground.width and mask[line, col]:
            holds.append({key: place[key] for key in ("id", "name", "class", "rank", "at") if key in place})
    return holds


def region_dossier(world_dir: str, record: Mapping[str, Any], region_id: str) -> Dict[str, Any]:
    """An own region's card on a region map, or a natural region's, as the
    map's other cards are (world/region_gazetteer.dossier): its kind, its
    area on the map and how much of it is land, the places inside it, the
    author's notes."""
    natural = next((row for row in record.get("natural_regions") or [] if row["id"] == region_id), None)
    row = natural or next((row for row in record.get("own_regions") or [] if row["id"] == region_id), None)
    if row is None:
        raise KeyError(region_id)
    read = read_map(world_dir, {"kind": "region", "region": record["region"],
                                "level": record.get("level") or "standard"})
    ground = read["ground"]
    if natural is not None:
        mask = np.asarray(read["natural"]) == own._number(region_id)
    else:
        mask = read["masks"][region_id]
    holds = _held_places(ground, mask, record)
    shape = (record["frame"]["height"], record["frame"]["width"])
    brief = region_brief(row, shape)
    out = {"region": record["region"], "type": "feature", **brief,
           "naming": {"name": row["name"], "named_by": "world" if natural is not None else "author"},
           "data": {"area_km2": row["area_km2"], "land_share": row.get("land_share")},
           "holds": holds[:40], "nearest_places": [],
           "latlon": [row["anchor"]["latitude_deg"], row["anchor"]["longitude_deg"]]
           if row.get("anchor") else None}
    if natural is not None:
        for key in ("landform", "character"):
            if row.get(key):
                out[key] = row[key]
    else:
        out["own_kind"] = row["kind"]
    if row.get("notes"):
        out["notes"] = row["notes"]
    return out


def region_mask_on(world_dir: str, rid: str, level: str, region_id: str):
    """An own region's cells on a region map's panel grid, with the grid's
    frame; None when it has no ground there."""
    try:
        read = read_map(world_dir, {"kind": "region", "region": rid, "level": level})
    except (OSError, ValueError, KeyError):
        return None
    mask = read["masks"].get(region_id)
    if mask is None or not mask.any():
        return None
    return mask, read["ground"].frame


# ---------------------------------------------------------------------------
# A disc's GeoJSON
# ---------------------------------------------------------------------------

def plane_polygons(rings: List[List[List[float]]]) -> List[List[List[List[float]]]]:
    """Rings on a plane read even-odd as GeoJSON polygons: each outer ring
    anticlockwise with the holes inside it clockwise."""
    def area(ring):
        x, y = np.asarray(ring, dtype=float).T
        return 0.5 * float(np.sum(x * np.roll(y, -1) - np.roll(x, -1) * y))

    def inside(point, ring):
        result = False
        for (x1, y1), (x2, y2) in zip(ring, ring[1:] + ring[:1]):
            if (y1 > point[1]) != (y2 > point[1]) and point[0] < x1 + (point[1] - y1) * (x2 - x1) / (y2 - y1):
                result = not result
        return result

    def probe(ring):
        (x1, y1), (x2, y2) = ring[0], ring[1]
        return [(x1 + x2) / 2.0 + (y2 - y1) * 1e-4, (y1 + y2) / 2.0 - (x2 - x1) * 1e-4]

    depth = [sum(1 for j, other in enumerate(rings) if j != i and inside(probe(ring), other))
             for i, ring in enumerate(rings)]
    out = []
    for index, ring in enumerate(rings):
        if depth[index] % 2:
            continue
        shell = ring if area(ring) > 0 else ring[::-1]
        polygon = [shell + [shell[0]]]
        for other_index, other in enumerate(rings):
            if depth[other_index] == depth[index] + 1 and inside(probe(other), ring):
                hole = other if area(other) < 0 else other[::-1]
                polygon.append(hole + [hole[0]])
        out.append(polygon)
    return out


def disc_features(world_dir: str, rid: str, level: str) -> List[Dict[str, Any]]:
    """The author's regions as GeoJSON MultiPolygons on a disc's own plane,
    in km from its hub: each region's cells on the disc's own map traced
    round there (the plane's y runs toward the top of the map)."""
    if not os.path.isfile(os.path.join(world_dir, own.FILE)):
        return []
    try:
        read = read_map(world_dir, {"kind": "region", "region": rid, "level": level})
    except (OSError, ValueError, KeyError):
        return []
    ground = read["ground"]
    frame = ground.frame
    out = []
    for region in read["document"]["regions"]:
        mask = read["masks"].get(region["id"])
        if mask is None or not mask.any():
            continue
        rings = [[[round(frame.x_min_km + x * ground.cell_km, 3), round(frame.y_max_km - y * ground.cell_km, 3)]
                  for x, y in ring] for ring in own.trace_corners(mask, ground.LONGEST_CELLS)]
        properties = {"kind": "author_region", "id": region["id"], "name": region["name"],
                      "region_kind": region["kind"], "kind_label": own.KIND_LABELS[region["kind"]],
                      "area_km2": own.extent(mask, ground)["area_km2"]}
        if region.get("colour"):
            properties["colour"] = region["colour"]
        if region.get("notes"):
            properties["notes"] = region["notes"]
        out.append({"type": "Feature", "properties": properties,
                    "geometry": {"type": "MultiPolygon", "coordinates": plane_polygons(rings)}})
    return out


__all__ = [
    "MAX_SIDE", "author_features", "disc_features", "home_features", "home_here", "home_measured",
    "home_read", "home_ref", "label_candidates", "map_key", "plane_polygons",
    "masks_on", "natural_digest", "natural_names", "natural_on", "natural_rows", "parse_map",
    "read_map", "region_dossier", "region_rows", "region_view", "regions_digest", "regions_here",
    "sampled", "with_regions_here",
]
