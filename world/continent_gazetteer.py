"""A continent map's named things, their data and their labels, served
(docs/continent-maps.md, phase C6).

:func:`catalogue` puts a generated continent's features
(world/continent_features.py), their names (world/continent_names.py), the
world's places on its fine ground (world/continent_places.py) and the
placed labels (world/continent_labels.py) together once, and keeps the
result for the few continents read last. It is rebuilt when the tiles, the
world's names or its places change. The endpoints read it:

* ``labels`` -- the names one tile shows at one zoom, for the viewer to
  draw as vectors;
* ``features`` -- every named feature and place, for Find places;
* ``dossier`` -- one named thing's card: its measured figures (height,
  length, area, discharge, climate, biome, realm), its name's meaning,
  the places nearest it and what it holds;
* ``focus`` -- a sub-region's summary for working on it alone: its climate,
  water, ground, life, peoples and places, the named things in it, the map
  types that answer questions about it, and its outline, so the viewer can
  frame it and dim the rest.

A continent's labels are a pure function of its tiles and the world's saved
files, so their layout is also kept on disk, among the world's kept answers
(:func:`labels`): the server drops the catalogue after a quiet spell
(world/read_caches.py), and building it again to answer one 1 KB label tile
took 10 to 14 s. A label tile reads the kept layout instead, keyed by
everything the catalogue's own key, its cities and the author's regions
follow, and the running code.
"""

from __future__ import annotations

import math
import os
import threading
from collections import OrderedDict
from typing import Any, Dict, List, Mapping, Optional

import numpy as np

from . import continent_features as cf

#: Names the rules of the whole catalogue; a change is a new id.
ALGORITHM = "continent-labels-1"
#: The world's files the names and places read; a change to any rebuilds.
DEPENDENCIES = ("world_summary.json", "world_lore.json", "overrides.json", "physiography.json",
                "world_brief.json", "world_features.geojson", "terrain_import_recipe.json",
                "underworld_edits.json")
#: Continents kept built: one, as a Full world's continent holds a few
#: hundred megabytes of fine fields.
_KEPT = 1
_CACHE: "OrderedDict[tuple, Dict[str, Any]]" = OrderedDict()
_LOCK = threading.Lock()
_BUILDING: Dict[tuple, threading.Lock] = {}

#: The deepest zoom a viewer may ask labels for.
MAX_ZOOM = 24
#: A point's surroundings, for a peak's, a pass's or a town's focus: cells.
SURROUNDINGS_CELLS = 6
#: The map types that answer questions about a region, by section.
MAP_TYPES = {
    "climate": ("temperature", "precipitation", "koppen", "seasonal_range", "aridity"),
    "water": ("drainage", "drainage_basins", "river_regimes", "groundwater"),
    "ground": ("relief", "natural_regions", "bedrock", "soils", "ridge_systems"),
    "life": ("biomes", "vegetation_types", "biodiversity", "domestication"),
    "peoples": ("realms", "languages", "faiths", "landmarks_routes"),
}


class FeatureNotFound(KeyError):
    """No named thing of that id on this continent."""


def _key(world_dir: str, number: int, level: str, record: Mapping[str, Any]) -> tuple:
    from .freshness import input_stamp
    # Each tile's ground and water: water routed again is a new catalogue.
    tiles = tuple((t.get("digest"), t.get("water_digest"))
                  for t in ((record.get("levels") or {}).get(level) or {}).get("tiles") or [])
    # The realms settled on the fine ground name and hold the features.
    places = ((record.get("generation") or {}).get("places") or {}).get("digest")
    # The author's edits to the natural regions name them again; their own
    # regions are laid in without it (_with_own_regions).
    from .own_region_maps import natural_digest
    return (os.path.realpath(world_dir), int(number), level, ALGORITHM,
            (record.get("generation") or {}).get("inputs"), tiles, places,
            input_stamp(world_dir, DEPENDENCIES), cf.hydrology_stored(record),
            natural_digest(world_dir))


def catalogue(world_dir: str, number: int, level: str = "standard") -> Dict[str, Any]:
    """The continent's features, names, places and labels, built once."""
    from .continents import continent_record
    record = continent_record(world_dir, number)
    if record.get("status") not in ("generated", "partial"):
        raise cf.ContinentNotGenerated("Generate this continent's map first")
    key = _key(world_dir, number, level, record)
    # The catalogue is followed to the cities and the author's regions
    # outside the lock, which each takes while it lays the labels out again.
    with _LOCK:
        held = _CACHE.get(key)
        if held is not None:
            _CACHE.move_to_end(key)
        else:
            building = _BUILDING.setdefault(key, threading.Lock())
    if held is not None:
        return _with_own_regions(world_dir, _with_cities(world_dir, held))
    with building:
        with _LOCK:
            held = _CACHE.get(key)
        if held is not None:
            return _with_own_regions(world_dir, _with_cities(world_dir, held))
        result = _build(world_dir, number, level)
        with _LOCK:
            _CACHE[key] = result
            _BUILDING.pop(key, None)
            while len(_CACHE) > _KEPT:
                _CACHE.popitem(last=False)
    return _with_own_regions(world_dir, result)


#: The kept label layouts' file name, and their format's version.
LABELS_KEPT = "continent-labels"
LABELS_KEPT_VERSION = 1
#: Label layouts read back this session, by world, continent and level:
#: small (a few hundred labels), so a handful are held and the idle release
#: leaves them alone; each is checked against its key on every read.
_LABELS: "OrderedDict[tuple, tuple]" = OrderedDict()
_LABELS_HELD = 4


def _labels_token(world_dir: str, number: int, level: str) -> Optional[str]:
    """The kept layout's key: the catalogue's, its cities', the author's
    regions' and the code's. None for a continent with no catalogue."""
    import hashlib
    import json
    from .city_world import index_stamp
    from .continents import continent_record
    from .kept_answers import _code_revision
    from .own_region_maps import regions_digest
    record = continent_record(world_dir, number)
    if record.get("status") not in ("generated", "partial"):
        return None
    parts = [LABELS_KEPT_VERSION, _code_revision(), _key(world_dir, number, level, record),
             index_stamp(world_dir), regions_digest(world_dir)]
    return hashlib.sha256(json.dumps(parts, sort_keys=True, default=str).encode("utf-8")).hexdigest()


def _labels_path(world_dir: str, number: int, level: str) -> str:
    from .kept_answers import KEPT_DIR
    return os.path.join(world_dir, KEPT_DIR, f"{LABELS_KEPT}-{int(number)}-{level}.json")


def _label_layout(cat: Mapping[str, Any]) -> Dict[str, Any]:
    """What a label tile is answered from: the placed labels and the frame."""
    from .manifest import json_safe
    return json_safe(_plain({"labels": cat["labels"], "shape": list(cat["shape"]),
                             "frame": _frame_info(cat),
                             "water": "continent" if cat["sheet"]["hydrology"] else "world"}))


def _plain(value: Any) -> Any:
    """JSON's own types for a layout: NumPy numbers and arrays as Python's."""
    if isinstance(value, dict):
        return {str(key): _plain(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_plain(item) for item in value]
    if isinstance(value, np.ndarray):
        return _plain(value.tolist())
    if isinstance(value, np.generic):
        return value.item()
    return value


def _read_layout(world_dir: str, number: int, level: str, token: str) -> Optional[Dict[str, Any]]:
    import json
    held_key = (os.path.realpath(world_dir), int(number), level)
    with _LOCK:
        held = _LABELS.get(held_key)
        if held is not None and held[0] == token:
            _LABELS.move_to_end(held_key)
            return held[1]
    try:
        with open(_labels_path(world_dir, number, level), "r", encoding="utf-8") as handle:
            if handle.readline().rstrip("\n") != token:
                return None
            layout = json.loads(handle.read())
    except (OSError, ValueError):
        return None
    _hold_layout(held_key, token, layout)
    return layout


def _hold_layout(held_key: tuple, token: str, layout: Dict[str, Any]) -> None:
    with _LOCK:
        _LABELS[held_key] = (token, layout)
        _LABELS.move_to_end(held_key)
        while len(_LABELS) > _LABELS_HELD:
            _LABELS.popitem(last=False)


def _keep_layout(world_dir: str, number: int, level: str, token: str,
                 layout: Dict[str, Any]) -> None:
    import json
    from .windows_safe import atomic_write_text
    _hold_layout((os.path.realpath(world_dir), int(number), level), token, layout)
    path = _labels_path(world_dir, number, level)
    try:
        # Never makedirs: a world moved or put in the Trash meanwhile must
        # not be made again as a folder holding only this.
        try:
            os.mkdir(os.path.dirname(path))
        except FileExistsError:
            pass
        atomic_write_text(path, token + "\n" + json.dumps(layout, allow_nan=False,
                                                          separators=(",", ":")))
    except (OSError, ValueError):
        pass


def label_layout(world_dir: str, number: int, level: str = "standard") -> Dict[str, Any]:
    """The continent's placed labels and frame, from the kept layout when its
    key holds, else from the catalogue (built if it must be), then kept."""
    token = _labels_token(world_dir, number, level)
    if token is not None:
        layout = _read_layout(world_dir, number, level, token)
        if layout is not None:
            return layout
    cat = catalogue(world_dir, number, level)
    layout = _label_layout(cat)
    # Kept only under the key it was built for: files that moved meanwhile
    # are a new key, and the next tile builds again.
    if token is not None and _labels_token(world_dir, number, level) == token:
        _keep_layout(world_dir, number, level, token, layout)
    return layout


def warm_when_quiet(world_dir: str, number: int, log=None) -> None:
    """Keep a freshly generated continent's description and label layout
    once the server is quiet (world/kept_answers.py ``_idle_open``), so
    its first open does not build them: about 5 s and 11 s on a Full world."""
    from .kept_answers import _idle_open
    try:
        if not _idle_open(world_dir):
            return
        from .continent_views import describe
        describe(world_dir, number)
        if _idle_open(world_dir):
            label_layout(world_dir, number)
    except Exception as exc:  # noqa: BLE001 - the first open builds them itself
        if log:
            log(f"[continent] the map's names were not kept ahead of its first open: {exc}")


def warm_in_background(world_dir: str, number: int, log=None) -> threading.Thread:
    thread = threading.Thread(target=warm_when_quiet, args=(world_dir, int(number), log),
                              name=f"continent-warm-{int(number)}", daemon=True)
    thread.start()
    return thread


def _settle_places(world_dir: str, cat: Dict[str, Any], overlay: Mapping[str, Any]) -> None:
    """The world's places on the catalogue's sheet, and the labels laid out with them."""
    from .city_world import index_stamp
    from .continent_labels import candidates, place
    from .continent_places import places as world_places
    sheet, shape = cat["sheet"], cat["shape"]
    land = np.asarray(sheet["fields"]["land"], dtype=bool) & sheet["inside"]
    # A river town's dot and name stand where its built city does
    # (continent_places.at_city), as on the World map.
    from .city_world import map_marks
    from .continent_places import at_city
    marks = map_marks(world_dir)
    places = [at_city(place, marks.get(place["id"]), sheet["frame"])
              for place in world_places(world_dir, sheet, summary=cat["summary"], overlay=overlay)]
    from .trade_regions import continent_towns
    for town in continent_towns(world_dir, cat["number"], sheet["frame"]):
        places.append(dict(town, rank=len(places)+1))
    width = shape[1]
    cat.update({"places": places, "places_by_id": {p["id"]: p for p in places},
                "place_cells": np.array([p["cell"][0] * width + p["cell"][1] for p in places], dtype=np.int64),
                "labels": place(candidates(cat["features"], places, shape), shape, land),
                "cities": index_stamp(world_dir)})


def _with_cities(world_dir: str, cat: Dict[str, Any]) -> Dict[str, Any]:
    """A built catalogue whose places follow the cities the author has built since:
    a city saved, grown or renamed changes a town's name and size, so its places and
    labels are laid out again; the named ground, the heavy part, is kept."""
    from .city_world import index_stamp
    if cat.get("cities") == index_stamp(world_dir):
        return cat
    from .lore_map import build_lore_overlay
    try:
        overlay = build_lore_overlay(world_dir, prepare=False)
    except (FileNotFoundError, OSError, ValueError):
        overlay = {"features": [], "routes": []}
    with _LOCK:
        _settle_places(world_dir, cat, overlay)
    return cat


def _with_own_regions(world_dir: str, cat: Dict[str, Any]) -> Dict[str, Any]:
    """A built catalogue with the author's own regions (world/own_regions.py)
    among its features, named as the author named them and laid out with
    the rest: a region drawn, changed or renamed since lays the labels out
    again; the named ground is kept."""
    from .own_region_maps import author_features, masks_on, regions_digest
    digest = regions_digest(world_dir)
    if cat.get("own_regions", "") == digest:
        return cat
    sheet = cat["sheet"]
    rows, masks = masks_on(world_dir, sheet["frame"], cat["shape"])
    from .lore_map import build_lore_overlay
    try:
        overlay = build_lore_overlay(world_dir, prepare=False)
    except (FileNotFoundError, OSError, ValueError):
        overlay = {"features": [], "routes": []}
    with _LOCK:
        features = [f for f in cat["features"] if f["kind"] != "author_region"]
        features += author_features(rows, masks, cat["shape"])
        width = cat["shape"][1]
        cat.update({"features": features, "by_id": {f["id"]: f for f in features},
                    "anchors": np.array([f["anchor"][0] * width + f["anchor"][1] for f in features],
                                        dtype=np.int64),
                    "own_regions": digest})
        _settle_places(world_dir, cat, overlay)
    return cat


def _realm_lookup(realm: np.ndarray, land: np.ndarray, cell_km: float):
    """The realm whose tongue names each cell: the one it lies in, else the
    nearest within continent_names.NEAREST_REALM_KM."""
    import cv2
    from .continent_names import NEAREST_REALM_KM
    held = land & (realm >= 0)
    if not held.any():
        return np.full(realm.shape, -1, dtype=np.int64)
    distance, labels = cv2.distanceTransformWithLabels(
        (~held).astype(np.uint8), cv2.DIST_L2, 5, labelType=cv2.DIST_LABEL_PIXEL)
    rows, cols = np.nonzero(held)
    # Label k is the k-th zero pixel in row order (OpenCV's numbering).
    nearest = np.full(int(labels.max()) + 1, -1, dtype=np.int64)
    nearest[labels[rows, cols]] = realm[rows, cols]
    out = nearest[labels]
    return np.where(distance * cell_km <= NEAREST_REALM_KM, out, -1)


def _world_lake_ids(world_dir: str) -> Optional[np.ndarray]:
    """The world's lake id at each of its cells (where its lakes' names
    are kept), or None for a world that saves none."""
    with np.load(os.path.join(world_dir, "world_data.npz"), allow_pickle=False) as data:
        if "lake_id" not in data.files:
            return None
        ids = np.asarray(data["lake_id"], dtype=np.int64)
        lake = np.asarray(data["lake"], dtype=bool) if "lake" in data.files else ids >= 0
    return np.where(lake, ids, -1)


def _build(world_dir: str, number: int, level: str) -> Dict[str, Any]:
    from .continent_names import ContinentNamer, name_features
    from .lore_map import build_lore_overlay
    from .manifest import read_json
    sheet = cf.load_sheet(world_dir, number, level)
    frame = sheet["frame"]
    fields = sheet["fields"]
    shape = (frame.h, frame.w)
    summary = read_json(os.path.join(world_dir, "world_summary.json"), {}) or {}
    physiography = read_json(os.path.join(world_dir, "physiography.json"), {}) or {}
    if "physiographic_region" in fields:
        # The natural regions as the author edited them (world/own_regions.py):
        # painted on or off, merged, hidden, on the frame's own cells.
        from .own_region_maps import natural_on
        land = np.asarray(fields["land"], dtype=bool) & sheet["inside"]
        fields["physiographic_region"] = natural_on(world_dir, frame, land,
                                                    np.asarray(fields["physiographic_region"]))
    features = cf.extract(fields, frame.cell_km, level=level, inside=sheet["inside"],
                          hydrology=sheet["hydrology"])
    analysis = sheet["analysis"]
    try:
        overlay = build_lore_overlay(world_dir, prepare=False)
    except (FileNotFoundError, OSError, ValueError):
        overlay = {"features": [], "routes": []}
    coastal = [f for f in overlay.get("features") or [] if f.get("category") == "coastal_landforms"]
    world = {"names": summary.get("names") or {}, "physiography": physiography,
             "grid_shape": (analysis["grid"].h, analysis["grid"].w),
             "mountain_ranges": summary.get("mountain_ranges") or [],
             "deserts": summary.get("deserts") or [], "rivers": summary.get("rivers") or [],
             "landmass_labels": analysis["label_numbers"], "coastal_sites": coastal,
             "inside": sheet["inside"], "land": np.asarray(fields["land"], dtype=bool),
             "landform": np.where(np.asarray(fields["land"], dtype=bool) & sheet["inside"],
                                  np.asarray(fields["landform"]), -1),
             "lake_ids": _world_lake_ids(world_dir)}
    cf.adopt_world(features, frame, world, int(sheet["cf"].factor))
    land = np.asarray(fields["land"], dtype=bool) & sheet["inside"]
    realm = np.asarray(fields.get("realm", np.full(shape, -1)), dtype=np.int64)
    tongue_realm = _realm_lookup(realm, land, frame.cell_km)

    def realm_at(feature):
        if feature["kind"] == "realm":
            return feature["realm_index"]
        r, c = feature["anchor"]
        value = int(tongue_realm[r, c])
        return value if value >= 0 else None

    namer = ContinentNamer(world_dir, number, summary=summary)
    from .realm_tongues import frame_latlon
    namer.locate = lambda feature: frame_latlon(frame, *feature["anchor"])
    name_features(namer, features, realm_at)
    for feature in features:
        value = realm_at(feature)
        feature["realm_index"] = value if value is not None else -1
    realm_names = {int(k[1:]) - 1: v for k, v in ((summary.get("names") or {}).get("realms") or {}).items()
                   if str(k).startswith("C") and str(k)[1:].isdigit()}
    by_id = {f["id"]: f for f in features}
    width = shape[1]
    anchors = np.array([f["anchor"][0] * width + f["anchor"][1] for f in features], dtype=np.int64)
    cat = {"sheet": sheet, "features": features, "by_id": by_id, "anchors": anchors,
           "realm_names": realm_names, "summary": summary, "number": int(number),
           "level": level, "shape": shape, "world_dir": os.path.realpath(world_dir)}
    _settle_places(world_dir, cat, overlay)
    return cat


# ---------------------------------------------------------------------------
# Reading it
# ---------------------------------------------------------------------------

def _frame_info(cat) -> Dict[str, Any]:
    frame = cat["sheet"]["frame"]
    return {"width": frame.w, "height": frame.h, "cell_km": round(frame.cell_km, 6),
            "lat0": frame.lat0, "lon0": frame.lon0}


def _at(cat, row: float, col: float) -> List[float]:
    frame = cat["sheet"]["frame"]
    return [round((col + 0.5) / frame.w, 6), round((row + 0.5) / frame.h, 6)]


def _latlon(cat, row: int, col: int) -> List[float]:
    frame = cat["sheet"]["frame"]
    return [round(float(frame.lat_deg[row, col]), 5), round(float(frame.lon_deg[row, col]), 5)]


def _brief(cat, feature) -> Dict[str, Any]:
    r, c = feature["anchor"]
    out = {"id": feature["id"], "kind": feature["kind"], "group": cf.KINDS.get(feature["kind"]),
           "name": (feature.get("name") or {}).get("name"), "rank": feature["rank"],
           "at": _at(cat, r, c), "latlon": _latlon(cat, r, c),
           "area_km2": round(feature["size_cells"] * cat["sheet"]["frame"].cell_km ** 2, 1)}
    if feature.get("world"):
        out["world_id"] = feature["world"]["id"]
    for key in ("region", "range", "parent"):
        if feature.get(key):
            out[key] = feature[key]
    return out


def labels(world_dir: str, number: int, zoom: int, x: Optional[int] = None,
           y: Optional[int] = None, level: str = "standard") -> Dict[str, Any]:
    """The labels one tile shows at one zoom (every label at that zoom with
    no tile), with the frame and the zoom range they are placed for."""
    from .continent_labels import TILE_PX, tile_grid, tile_labels
    layout = label_layout(world_dir, number, level)
    shape = tuple(layout["shape"])
    zoom = int(zoom)
    if not 0 <= zoom <= MAX_ZOOM:
        raise ValueError(f"A zoom runs from 0 to {MAX_ZOOM}")
    columns, rows = tile_grid(shape, zoom)
    return {"continent": int(number), "level": level, "algorithm": ALGORITHM, "zoom": zoom,
            "tile": None if x is None else {"x": int(x), "y": int(y), "size_px": TILE_PX},
            "tiles": {"columns": columns, "rows": rows, "size_px": TILE_PX},
            "zooms": layout["labels"]["zooms"], "frame": layout["frame"],
            "water": layout["water"],
            "labels": tile_labels(layout["labels"], shape, zoom, x, y)}


def feature_list(world_dir: str, number: int, *, kind: Optional[str] = None,
                 query: Optional[str] = None, level: str = "standard") -> Dict[str, Any]:
    """Every named feature and place of the continent (or of one kind, or
    whose name holds ``query``), ranked."""
    cat = catalogue(world_dir, number, level)
    needle = (query or "").strip().casefold()
    rows = []
    for feature in cat["features"]:
        if not feature.get("name") or (kind and feature["kind"] != kind):
            continue
        brief = _brief(cat, feature)
        if needle and needle not in brief["name"].casefold():
            continue
        rows.append(brief)
    order = {k: i for i, k in enumerate(cf.KIND_ORDER)}
    rows.sort(key=lambda r: (order.get(r["kind"], len(order)), r["rank"], r["id"]))
    places = []
    for place in cat["places"]:
        if kind and kind not in ("place", place["class"]):
            continue
        if needle and needle not in place["name"].casefold():
            continue
        places.append({key: place[key] for key in ("id", "name", "class", "rank", "at", "lat", "lon")
                       if key in place})
    counts: Dict[str, int] = {}
    for feature in cat["features"]:
        counts[feature["kind"]] = counts.get(feature["kind"], 0) + 1
    return {"continent": int(number), "level": level, "algorithm": ALGORITHM,
            "water": "continent" if cat["sheet"]["hydrology"] else "world",
            "found": counts, "features": rows, "places": places}


def _place_dossier(cat, place) -> Dict[str, Any]:
    from .continent_places import nearest
    r, c = place["cell"]
    flat = r * cat["shape"][1] + c
    held = []
    for feature in cat["features"]:
        if feature.get("name") and feature["kind"] in ("region", "subregion", "realm", "range",
                                                       "valley", "island", "continent", "forest",
                                                       "marsh", "plateau", "desert"):
            if cf.holds(feature, flat):
                held.append(_brief(cat, feature))
    radius = float(cat["sheet"]["analysis"]["grid"].radius_km)
    neighbours = [n for n in nearest(cat["places"], place["lat"], place["lon"], radius, count=4)
                  if n["id"] != place["id"]][:3]
    fields = cat["sheet"]["fields"]
    values = {name: np.asarray(fields[name])[r, c]
              for name in ("elevation", "temp_annual", "precip_annual") if name in fields}
    if cat.get("level", "standard") == "standard" and cat.get("world_dir"):
        # The finest level built under the place, where there is one
        # (world/continent_detail.py); its mark stays where it is.
        from .continent_views import finer_point
        shape = cat["shape"]
        fine = finer_point(cat["world_dir"], cat["number"], (c + 0.5) / shape[1],
                           (r + 0.5) / shape[0], list(values))
        if fine is not None:
            values.update(fine["values"])
    climate = {}
    for key, name, digits in (("temp_annual_c", "temp_annual", 1), ("precip_mm", "precip_annual", 0)):
        if name in values:
            climate[key] = round(float(values[name]), digits)
    return {"continent": cat["number"], "type": "place", "place": place,
            "height_m": round(float(values["elevation"]), 0),
            "climate": climate, "in": held, "nearest_places": neighbours}


def dossier(world_dir: str, number: int, feature_id: str, level: str = "standard") -> Dict[str, Any]:
    """One named thing's card: what it is, its name and meaning, its
    measured figures, the places nearest it and the named things it holds."""
    from .continent_places import nearest
    cat = catalogue(world_dir, number, level)
    feature = cat["by_id"].get(str(feature_id))
    if feature is None:
        place = cat["places_by_id"].get(str(feature_id))
        if place is None:
            raise FeatureNotFound(f"This continent has no feature {feature_id}")
        return _place_dossier(cat, place)
    sheet = cat["sheet"]
    fine = (set(cf.SHEET_FIELDS) | ({*cf.HYDROLOGY_FIELDS} if sheet["hydrology"] else set())
            | (set(cf.SURFACE_FIELDS) if cf.surface_stored() else set()))
    data = cf.measure(feature, sheet["fields"], sheet["frame"].cell_km,
                      hydrology=sheet["hydrology"], realm_names=cat["realm_names"], fine=fine)
    lat, lon = _latlon(cat, *feature["anchor"])
    radius = float(sheet["analysis"]["grid"].radius_km)
    out = {"continent": cat["number"], "type": "feature", **_brief(cat, feature),
           "naming": feature.get("name"), "data": data,
           "nearest_places": nearest(cat["places"], lat, lon, radius)}
    for key in ("prominence_m", "depth_m", "peaks", "wetland", "order", "landform", "character",
                "own_kind", "kind_label", "notes"):
        if feature.get(key) is not None:
            out[key] = feature[key]
    if feature.get("path"):
        out["path"] = [_at(cat, r, c) for r, c in feature["path"]]
    out["holds"] = _held(cat, feature, limit=24)
    if feature.get("realm_index", -1) >= 0:
        out["tongue"] = _tongue(cat, feature["realm_index"])
    return out


def _held(cat, feature, limit: int) -> List[Dict[str, Any]]:
    """The named features and places anchored inside a feature's ground."""
    if len(feature["cells"]) <= 1:
        return []
    within = np.isin(cat["anchors"], feature["cells"])
    out = []
    for other, inside in zip(cat["features"], within):
        if not inside or other is feature or not other.get("name") \
                or other["kind"] in ("continent", "realm"):
            continue
        if other["kind"] == "region" and feature["kind"] != "realm":
            continue
        out.append(_brief(cat, other))
    order = {k: i for i, k in enumerate(cf.KIND_ORDER)}
    out.sort(key=lambda r: (order.get(r["kind"], 99), r["rank"]))
    return out[:limit]


def _tongue(cat, realm_index: int) -> Optional[Dict[str, Any]]:
    from .names import family_label
    names = cat["summary"].get("names") or {}
    key = f"C{realm_index + 1}"
    family = (names.get("languages") or {}).get(key)
    if not family:
        return None
    tongues = names.get("tongues") or {}
    label = (tongues.get(family) or {}).get("label") or family_label(family)
    return {"family": family, "label": label,
            "people": (names.get("peoples") or {}).get(key)}


# ---------------------------------------------------------------------------
# Focus on a sub-region
# ---------------------------------------------------------------------------

def _focus_cells(cat, feature=None, place=None) -> np.ndarray:
    """The ground a focus reads: a feature's own cells, or for a point (a
    peak, a pass, a town) the ground round it."""
    shape = cat["shape"]
    if feature is not None and len(feature["cells"]) > 1:
        return feature["cells"]
    r, c = feature["anchor"] if feature is not None else place["cell"]
    rows, cols = np.ogrid[:shape[0], :shape[1]]
    disc = (rows - r) ** 2 + (cols - c) ** 2 <= SURROUNDINGS_CELLS ** 2
    return np.flatnonzero(disc.ravel())


def _outline(cat, cells: np.ndarray) -> Dict[str, Any]:
    """The cells' bounding box and outline, in fractions of the frame."""
    import cv2
    shape = cat["shape"]
    mask, r0, c0 = cf._crop(cells, shape, pad=1)
    contours, _ = cv2.findContours(mask.astype(np.uint8), cv2.RETR_EXTERNAL,
                                   cv2.CHAIN_APPROX_SIMPLE)
    rings = []
    for contour in sorted(contours, key=lambda c: -cv2.contourArea(c))[:12]:
        simple = cv2.approxPolyDP(contour, 0.8, True).reshape(-1, 2)
        if len(simple) >= 3:
            rings.append([[round((x + c0 + 0.5) / shape[1], 5), round((y + r0 + 0.5) / shape[0], 5)]
                          for x, y in simple.tolist()])
    rows, cols = np.divmod(cells, shape[1])
    return {"bbox": [round(int(cols.min()) / shape[1], 5), round(int(rows.min()) / shape[0], 5),
                     round((int(cols.max()) + 1) / shape[1], 5),
                     round((int(rows.max()) + 1) / shape[0], 5)],
            "outline": rings}


def focus(world_dir: str, number: int, feature_id: str, level: str = "standard") -> Dict[str, Any]:
    """A named region's (or range's, valley's, town's...) summary for
    working on it alone: climate, water, ground, life, peoples and places."""
    from .biomes import BIOME_NAMES
    from .physiography import LANDFORMS
    from .surface import BEDROCK_NAMES
    cat = catalogue(world_dir, number, level)
    feature = cat["by_id"].get(str(feature_id))
    place = None if feature is not None else cat["places_by_id"].get(str(feature_id))
    if feature is None and place is None:
        raise FeatureNotFound(f"This continent has no feature {feature_id}")
    sheet = cat["sheet"]
    fields = sheet["fields"]
    cell_km = sheet["frame"].cell_km
    cells = _focus_cells(cat, feature, place)
    cells = cells[np.asarray(sheet["inside"]).ravel()[cells]]
    if not len(cells):
        raise FeatureNotFound(f"{feature_id} has no ground on this continent")
    land_flat = np.asarray(fields["land"], dtype=bool).ravel()
    on_land = cells[land_flat[cells]]
    ground_cells = on_land if len(on_land) else cells
    area = {"id": f"focus:{feature_id}", "kind": "focus", "cells": ground_cells,
            "anchor": (feature or {}).get("anchor") or place["cell"]}
    fine = (set(cf.SHEET_FIELDS) | ({*cf.HYDROLOGY_FIELDS} if sheet["hydrology"] else set())
            | (set(cf.SURFACE_FIELDS) if cf.surface_stored() else set()))
    data = cf.measure(area, fields, cell_km, hydrology=sheet["hydrology"],
                      realm_names=cat["realm_names"], fine=fine)

    def read(name, where=ground_cells):
        return np.asarray(fields[name]).ravel()[where] if name in fields else np.zeros(0)

    within = np.isin(cat["anchors"], cells)
    named = [f for f, inside in zip(cat["features"], within)
             if inside and f.get("name") and f is not feature
             and f["kind"] not in ("continent", "realm")]
    named.sort(key=lambda f: (cf.KIND_ORDER.index(f["kind"]), f["rank"]))

    def of_group(*groups):
        return [_brief(cat, f) for f in named if cf.KINDS.get(f["kind"]) in groups][:20]

    climate = dict(data.get("climate") or {})
    seasons = climate.get("season_precip_mm") or {}
    if seasons:
        climate["wettest_season"] = max(seasons, key=lambda s: (seasons[s], s))
        climate["driest_season"] = min(seasons, key=lambda s: (seasons[s], s))
    ice = read("land_ice")
    if ice.size:
        climate["ice_share"] = round(float(np.mean(ice)), 3)
    shore = 0
    if len(cells):
        import cv2
        sea = (~np.asarray(fields["land"], dtype=bool)).astype(np.uint8)
        near_sea = cv2.dilate(sea, np.ones((3, 3), np.uint8)).astype(bool).ravel()
        shore = int((land_flat[ground_cells] & near_sea[ground_cells]).sum())
    water = {"basis": "continent" if sheet["hydrology"] else "world",
             "coast_km": round(shore * cell_km, 0),
             "rivers": of_group("water"), "coasts": of_group("coast")}
    for key, name in (("river_share", "is_river"), ("lake_share", "lake")):
        values = read(name)
        if values.size:
            water[key] = round(float(np.mean(values.astype(bool))), 3)
    if "discharge_m3s" in data:
        water["largest_discharge_m3s"] = data["discharge_m3s"]["value"]
    runoff = read("runoff_annual_mm")
    if runoff.size:
        water["runoff_mm"] = round(float(np.mean(runoff)), 0)
    landforms = cf._shares(read("landform"), dict(enumerate(LANDFORMS)), top=6)
    slope = read("terrain_slope_m_m")
    ground = {"height_m": data.get("height_m"), "landforms": landforms,
              "bedrock": cf._shares(read("bedrock_id"), dict(enumerate(BEDROCK_NAMES)), top=3),
              "mean_slope_m_m": round(float(np.mean(slope)), 4) if slope.size else None,
              "relief": of_group("relief")}
    life = {"biomes": (data.get("biome") or {}).get("shares") or
            cf._shares(read("biome_id"), dict(enumerate(BIOME_NAMES))),
            "basis": (data.get("biome") or {}).get("basis", "world"),
            "cover": of_group("life")}
    for key, name, digits in (("canopy", "canopy", 2), ("farming_potential", "farming_potential", 2)):
        values = read(name)
        if values.size:
            life[key] = round(float(np.mean(values)), digits)
    realms = (data.get("realm") or {}).get("shares") or []
    peoples = {"realms": [{**row, "tongue": _tongue(cat, row["id"])} for row in realms]}
    held_places = [p for p, inside in zip(cat["places"], np.isin(cat["place_cells"], cells))
                   if inside]
    counts: Dict[str, int] = {}
    for p in held_places:
        counts[p["class"]] = counts.get(p["class"], 0) + 1
    peoples["places_by_class"] = counts
    places = [{k: p[k] for k in ("id", "name", "class", "rank", "at") if k in p}
              for p in held_places[:40]]
    subject = (_brief(cat, feature) if feature is not None
               else {k: place[k] for k in ("id", "name", "class", "at") if k in place})
    return {"continent": cat["number"], "level": level, "subject": subject,
            "naming": (feature or {}).get("name"),
            "area_km2": round(len(ground_cells) * cell_km * cell_km, 1),
            "frame": _outline(cat, cells), "climate": climate, "water": water,
            "ground": ground, "life": life, "peoples": peoples, "places": places,
            "named": [_brief(cat, f) for f in named[:60]],
            "map_types": {k: list(v) for k, v in MAP_TYPES.items()}}
