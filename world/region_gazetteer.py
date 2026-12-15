"""A region map's peoples, served (docs/region-worlds.md, phase R4).

The reads behind a region map's places, roads, labels and cards, from its
peoples record (world/region_peoples.py), which each read builds first when
it is missing or out of date:

* ``places`` -- every settlement and castle, with its people, lord, what it
  lives by and its lore, and the divisions with their outlines;
* ``roads`` -- the roads and tracks, their crossings and the harbours;
* ``labels`` -- the names one tile shows at one zoom, placed once for all
  zooms like a continent map's (world/continent_labels.py);
* ``features`` -- every named place and division, and the natural and the
  author's own regions on the map, for Find places;
* ``dossier`` -- one place's, division's or region's card;
* ``focus`` -- a division's summary for working on it alone: its climate,
  water, ground, life, peoples and places (phase R5);
* ``settlement_ground`` -- a town's fine ground for Settlement Studio
  (world/settlement_context.py): its height, climate, relief, its rivers
  and the region's roads round it, at the town's true size.
"""

from __future__ import annotations

import math
from typing import Any, Dict, List, Mapping, Optional

import numpy as np

from . import region_peoples as rp

#: The deepest zoom a viewer may ask labels for.
MAX_ZOOM = 24
#: How far round a town Settlement Studio reads the fine ground, km.
SITE_REACH_KM = 3.0
#: Rivers handed to Settlement Studio reach this far round a town (km); a
#: road that does not end at it is handed over when it passes this near.
SITE_RIVERS_KM = 6.0
SITE_PASSING_KM = 1.5
SETTLEMENT_CLASSES = ("capital", "city", "town", "village", "hamlet")


class FeatureNotFound(KeyError):
    """No place or division of that id on this region map."""


def _frame(record: Mapping[str, Any]) -> Dict[str, Any]:
    return dict(record["frame"])


def _brief_place(place: Mapping[str, Any]) -> Dict[str, Any]:
    return {key: place[key] for key in ("id", "name", "class", "rank", "at", "lat", "lon",
                                        "population") if key in place}


def _brief_division(record: Mapping[str, Any], division: Mapping[str, Any]) -> Dict[str, Any]:
    return {"id": division["id"], "kind": "division", "group": "peoples",
            "name": division["name"], "rank": division["index"] + 1,
            "at": division["label_at"], "area_km2": division["area_km2"],
            "term": division["term"]}


def places(world_dir: str, rid: str, level: str = "standard",
           kind: Optional[str] = None) -> Dict[str, Any]:
    """Every place of the region (or of one class) and its divisions."""
    record = rp.read(world_dir, rid, level)
    rows = [p for p in record["places"] if not kind or p["class"] == kind]
    return {"region": rid, "level": level, "algorithm": rp.PEOPLES_ALGORITHM,
            "frame": _frame(record), "term": record["term"], "realms": record["realms"],
            "ruler": record["ruler"], "measured": record["measured"], "places": rows,
            "divisions": [{k: v for k, v in d.items() if k not in ("index",)}
                          for d in record["divisions"]]}


def roads(world_dir: str, rid: str, level: str = "standard") -> Dict[str, Any]:
    """The region's roads and tracks, crossings and harbours."""
    record = rp.read(world_dir, rid, level)
    names = {place["id"]: place["name"] for place in record["places"]}
    return {"region": rid, "level": level, "algorithm": rp.PEOPLES_ALGORITHM,
            "frame": _frame(record),
            "roads": [{**{k: v for k, v in road.items() if k != "work_path"},
                       "endpoint_names": [names.get(end) for end in road.get("endpoints", [])]}
                      for road in record["roads"]],
            "crossings": [{k: v for k, v in x.items() if k != "work_cell"}
                          for x in record["crossings"]],
            "harbours": record["harbours"],
            "lengths_km": record["measured"]["roads_km"]}


def labels(world_dir: str, rid: str, zoom: int, x: Optional[int] = None,
           y: Optional[int] = None, level: str = "standard") -> Dict[str, Any]:
    """The labels one tile shows at one zoom (every label at that zoom with
    no tile), with the frame and the zoom range they are placed for."""
    from .continent_labels import TILE_PX, tile_grid, tile_labels
    record = rp.read(world_dir, rid, level)
    shape = (record["frame"]["height"], record["frame"]["width"])
    zoom = int(zoom)
    if not 0 <= zoom <= MAX_ZOOM:
        raise ValueError(f"A zoom runs from 0 to {MAX_ZOOM}")
    columns, rows = tile_grid(shape, zoom)
    return {"region": rid, "level": level, "algorithm": rp.PEOPLES_ALGORITHM, "zoom": zoom,
            "tile": None if x is None else {"x": int(x), "y": int(y), "size_px": TILE_PX},
            "tiles": {"columns": columns, "rows": rows, "size_px": TILE_PX},
            "zooms": record["labels"]["zooms"], "frame": _frame(record), "water": "region",
            "labels": tile_labels(record["labels"], shape, zoom, x, y)}


def feature_list(world_dir: str, rid: str, *, kind: Optional[str] = None,
                 query: Optional[str] = None, level: str = "standard") -> Dict[str, Any]:
    """Every named place and division of the region (or of one kind, or
    whose name holds ``query``)."""
    record = rp.read(world_dir, rid, level)
    needle = (query or "").strip().casefold()
    rows = []
    for division in record["divisions"]:
        if kind and kind != "division":
            continue
        if needle and needle not in division["name"].casefold():
            continue
        rows.append(_brief_division(record, division))
    found = []
    for place in record["places"]:
        if kind and kind not in ("place", place["class"]):
            continue
        if needle and needle not in place["name"].casefold():
            continue
        found.append({key: place[key] for key in ("id", "name", "class", "rank", "at", "lat", "lon")})
    # The world's natural regions on the region and the author's own regions
    # over it (world/own_region_maps.py).
    from .own_region_maps import region_brief
    shape = (record["frame"]["height"], record["frame"]["width"])
    natural = record.get("natural_regions") or []
    own = record.get("own_regions") or []
    for row_kind, group in (("region", natural), ("author_region", own)):
        for row in group:
            if kind and kind != row_kind:
                continue
            if needle and needle not in row["name"].casefold():
                continue
            rows.append(region_brief(row, shape))
    counts: Dict[str, int] = {"division": len(record["divisions"])}
    for feature in record.get("earth_features", ()):
        feature_kind = feature["kind"]
        counts[feature_kind] = counts.get(feature_kind, 0) + 1
        if (not kind or kind == feature_kind) and needle in feature["name"].casefold():
            rows.append(feature)
    for feature in record.get("underworld_features", ()):
        counts["underworld"] = counts.get("underworld", 0) + 1
        matches_kind = (not kind or kind in ("underworld", feature.get("feature_kind"),
                                              feature.get("group")))
        if matches_kind and needle in feature["name"].casefold():
            rows.append(feature)
    if natural:
        counts["region"] = counts.get("region", 0) + len(natural)
    if own:
        counts["author_region"] = len(own)
    for place in record["places"]:
        counts[place["class"]] = counts.get(place["class"], 0) + 1
    return {"region": rid, "level": level, "algorithm": rp.PEOPLES_ALGORITHM, "water": "region",
            "found": counts, "features": rows, "places": found}


def _radius_km(world_dir: str) -> float:
    import os
    from .manifest import read_json
    config = read_json(os.path.join(world_dir, "world_config.json"), {}) or {}
    try:
        return float(config.get("radius_km") or 6371.0)
    except (TypeError, ValueError):
        return 6371.0


def _tongue(world_dir: str, realm_index: Optional[int]) -> Optional[Dict[str, Any]]:
    import os
    from .continent_gazetteer import _tongue as tongue
    from .manifest import read_json
    if realm_index is None or realm_index < 0:
        return None
    summary = read_json(os.path.join(world_dir, "world_summary.json"), {}) or {}
    return tongue({"summary": summary}, int(realm_index))


def _place_dossier(world_dir: str, record: Mapping[str, Any], place: Mapping[str, Any]
                   ) -> Dict[str, Any]:
    from .continent_places import nearest
    radius = _radius_km(world_dir)
    division = next((d for d in record["divisions"] if d["id"] == place.get("division")), None)
    within = []
    if division is not None:
        within.append(_brief_division(record, division))
    if place.get("realm"):
        within.append({"id": f"realm-{place['realm']['id']}", "kind": "realm",
                       "name": place["realm"].get("name"), "group": "peoples"})
    neighbours = [n for n in nearest(record["places"], place["lat"], place["lon"], radius, count=4,
                                     classes=SETTLEMENT_CLASSES + ("castle",))
                  if n["id"] != place["id"]][:3]
    joined = []
    for road in record["roads"]:
        if place["id"] in road["endpoints"]:
            other = road["endpoints"][1] if road["endpoints"][0] == place["id"] else road["endpoints"][0]
            target = rp.place_of(record, other)
            joined.append({"id": road["id"], "rank": road["rank"], "length_km": road["length_km"],
                           "toward": target["name"] if target else other})
    joined.sort(key=lambda r: ({"main_road": 0, "road": 1, "track": 2}[r["rank"]], r["length_km"],
                               r["id"]))
    card = {key: place[key] for key in ("id", "name", "class", "rank", "at", "lat", "lon",
                                        "realm", "port", "actions", "from_world") if key in place}
    return {"region": record["region"], "type": "place", "place": card,
            "height_m": place["height_m"],
            "climate": {"temp_annual_c": place["temp_annual_c"], "precip_mm": place["precip_mm"]},
            "population": place["population"], "lives_by": place["lives_by"],
            "lord": place.get("lord"), "castellan": place.get("castellan"),
            "features": place["features"], "lore": place["lore"], "naming": place["naming"],
            "tongue": _tongue(world_dir, (place.get("realm") or {}).get("index")),
            "in": within, "nearest_places": neighbours, "roads": joined[:8]}


def _division_dossier(world_dir: str, record: Mapping[str, Any], division: Mapping[str, Any]
                      ) -> Dict[str, Any]:
    from .continent_places import nearest
    held = [p for p in record["places"] if p.get("division") == division["id"]]
    counts: Dict[str, int] = {}
    for p in held:
        counts[p["class"]] = counts.get(p["class"], 0) + 1
    people = sum(p["population"] for p in held)
    seat = rp.place_of(record, division["seat"])
    lat, lon = (seat["lat"], seat["lon"]) if seat else (None, None)
    nearest_rows = (nearest(record["places"], lat, lon, _radius_km(world_dir), count=3)
                    if seat else [])
    held.sort(key=lambda p: (rp.CLASSES.index(p["class"]), p["rank"]))
    return {"region": record["region"], "type": "feature", **_brief_division(record, division),
            "latlon": [lat, lon] if seat else None,
            "naming": {"name": division["name"], "named_by": "region"},
            "data": {"area_km2": division["area_km2"], "seat": division["seat_name"],
                     "lord": division["lord"], "population": int(people),
                     "places_by_class": counts, "realm": division.get("realm")},
            "nearest_places": nearest_rows,
            "holds": [_brief_place(p) for p in held[:24]],
            "outline": division["outline"],
            "tongue": _tongue(world_dir, (division.get("realm") or {}).get("index"))}


def _on_disc(world_dir: str, rid: str, record: Mapping[str, Any], card: Dict[str, Any],
             lat, lon) -> Dict[str, Any]:
    """``card`` with where it is on a disc world's own region: its distance
    from the hub and its bearing (``hub``), as the map's readings say it,
    never its hidden globe's degrees; and its nearest places' directions on
    the map (north is the top of the map), not on the globe."""
    from .disc_worlds import disc_for_region, hub_of, plane_km
    disc = disc_for_region(world_dir, rid)
    if disc is None or lat is None or lon is None:
        return card
    card["hub"] = hub_of(disc, lat, lon)
    x0, y0 = plane_km(disc, lat, lon)
    points = ("N", "NE", "E", "SE", "S", "SW", "W", "NW")
    for row in card.get("nearest_places") or []:
        other = rp.place_of(record, row["id"])
        if other is None:
            continue
        x, y = plane_km(disc, other["lat"], other["lon"])
        angle = math.degrees(math.atan2(float(x - x0), float(y - y0))) % 360.0
        row["direction"] = points[int((angle + 22.5) // 45) % 8]
    return card


def dossier(world_dir: str, rid: str, feature_id: str, level: str = "standard") -> Dict[str, Any]:
    """One place's or division's card."""
    record = rp.read(world_dir, rid, level)
    for feature in record.get("earth_features", ()):
        if feature["id"] == feature_id:
            return {**feature, "region": rid, "type": "feature",
                    "naming": {"name": feature["name"], "named_by": feature["source"]},
                    "data": {k: feature[k] for k in ("height_m",) if k in feature},
                    "holds": [], "nearest_places": []}
    for feature in record.get("underworld_features", ()):
        if feature["id"] == str(feature_id) or feature.get("gazetteer_id") == str(feature_id):
            return {**feature, "region": rid, "type": "feature",
                    "naming": {"name": feature["name"],
                               "named_by": "author" if feature.get("source") == "author" else "underworld"},
                    "data": {"kind": feature.get("kind_label")},
                    "holds": [], "nearest_places": []}
    place = rp.place_of(record, feature_id)
    if place is not None:
        return _on_disc(world_dir, rid, record, _place_dossier(world_dir, record, place),
                        place["lat"], place["lon"])
    division = next((d for d in record["divisions"] if d["id"] == str(feature_id)), None)
    if division is not None:
        card = _division_dossier(world_dir, record, division)
        return _on_disc(world_dir, rid, record, card, *(card["latlon"] or (None, None)))
    if any(row["id"] == str(feature_id)
           for row in [*(record.get("natural_regions") or []), *(record.get("own_regions") or [])]):
        # A natural region on this map, or one the author drew over it
        # (world/own_region_maps.py).
        from .own_region_maps import region_dossier
        card = region_dossier(world_dir, record, str(feature_id))
        return _on_disc(world_dir, rid, record, card, *(card["latlon"] or (None, None)))
    ruler = record.get("ruler")
    if ruler and str(feature_id) == f"realm-{ruler['id']}":
        return {"region": rid, "type": "feature", "id": feature_id, "kind": "realm",
                "group": "peoples", "name": ruler.get("name"), "rank": 1,
                "naming": ruler.get("naming") or {"name": ruler.get("name"), "named_by": "world"},
                "data": {"share": ruler.get("share"), "divisions": len(record["divisions"]),
                         # A crowned region's own realm: its kind, capital and ruler.
                         **({"kind": ruler.get("kind"), "capital": ruler.get("capital_name"),
                             "ruler": ruler.get("ruler")} if ruler.get("crowned") else {})},
                "holds": [_brief_division(record, d) for d in record["divisions"]],
                "tongue": _tongue(world_dir, ruler.get("index")), "nearest_places": []}
    if not ruler and str(feature_id) == f"region-{rid}":
        # The region's own name across a map no realm rules (world/
        # region_peoples.py _labels): a wild land's card says it is one.
        measured = record.get("measured") or {}
        return {"region": rid, "type": "feature", "id": feature_id,
                "kind": "wild_land" if record.get("wild") else "unruled_land",
                "group": "peoples", "name": record.get("name") or rid, "rank": 1,
                "naming": {"name": record.get("name") or rid, "named_by": "author"},
                "data": {"area_km2": measured.get("land_km2"),
                         "population": measured.get("people"), "wild": bool(record.get("wild"))},
                "holds": [_brief_place(p) for p in record["places"][:12]],
                "nearest_places": []}
    raise FeatureNotFound(f"This region map has no place {feature_id}")


# ---------------------------------------------------------------------------
# Focus on a division
# ---------------------------------------------------------------------------

#: The fields a division's focus reads on the region's working step.
FOCUS_FIELDS = ("elevation", "land", "temp_annual", "temp_coldest", "temp_warmest",
                "precip_annual", "season_midwinter_precip_mm", "season_spring_precip_mm",
                "season_midsummer_precip_mm", "season_autumn_precip_mm", "snow_seasons",
                "land_ice", "is_river", "lake", "discharge_mean_m3s", "runoff_annual_mm",
                "landform", "bedrock_id", "terrain_slope_m_m", "biome_id", "canopy",
                "farming_potential")


def _division_cells(division: Mapping[str, Any], finest, frame) -> np.ndarray:
    """A division's cells on a step's ``frame``, from its outline. The
    outline is in fractions of the ``finest`` step's frame, which covers
    less ground than a coarser step's: it is placed through the plane."""
    import cv2
    width, height = frame.w, frame.h
    mask = np.zeros((height, width), dtype=np.uint8)
    rings = []
    for ring in division.get("outline") or []:
        if len(ring) < 3:
            continue
        points = np.asarray(ring, dtype=float)
        x = finest.x_min_km + points[:, 0] * finest.w * finest.cell_km
        y = finest.y_max_km - points[:, 1] * finest.h * finest.cell_km
        cols = (x - frame.x_min_km) / frame.cell_km - 0.5
        rows = (frame.y_max_km - y) / frame.cell_km - 0.5
        rings.append(np.round(np.stack([cols, rows], axis=1)).astype(np.int32))
    if rings:
        cv2.fillPoly(mask, rings, 1)
    return mask.astype(bool)


def focus(world_dir: str, rid: str, feature_id: str, level: str = "standard") -> Dict[str, Any]:
    """A division's summary for working on it alone, as a continent's focus
    gives one (world/continent_gazetteer.py ``focus``): its climate, water,
    ground, life, peoples and places, measured on the region's working
    step over the division's ground."""
    from .biomes import BIOME_NAMES
    from .continent_features import _shares
    from .continent_gazetteer import MAP_TYPES
    from .physiography import LANDFORMS
    from .region_generation import available_fields, level_fields
    from .region_maps import plan_level, read_spec
    from .surface import BEDROCK_NAMES
    record = rp.read(world_dir, rid, level)
    division = next((d for d in record["divisions"] if d["id"] == str(feature_id)), None)
    if division is None:
        raise FeatureNotFound(f"This region map has no {record.get('term') or 'division'} "
                              f"{feature_id}")
    plan = plan_level(world_dir, read_spec(world_dir, rid), level)
    step = plan["steps"][int(record["work"]["step"])]
    names = [n for n in FOCUS_FIELDS if n in available_fields(step.kind)]
    fields = level_fields(world_dir, rid, level, names, step=step.step, plan=plan)
    inside = _division_cells(division, plan["steps"][-1].frame, step.frame)
    land = np.asarray(fields.get("land", np.ones(inside.shape)), dtype=bool)
    ground = inside & land if (inside & land).any() else inside
    cell_km = float(step.frame.cell_km)

    def read(name, where=ground):
        return np.asarray(fields[name])[where] if name in fields else np.zeros(0)

    def mean(name, digits=1):
        values = read(name)
        return round(float(np.mean(values)), digits) if values.size else None

    climate: Dict[str, Any] = {}
    for key, name in (("temp_annual_c", "temp_annual"), ("temp_coldest_c", "temp_coldest"),
                      ("temp_warmest_c", "temp_warmest")):
        if mean(name) is not None:
            climate[key] = mean(name)
    if mean("precip_annual", 0) is not None:
        climate["precip_mm"] = mean("precip_annual", 0)
    seasons = {s: mean(f"season_{s}_precip_mm", 0)
               for s in ("midwinter", "spring", "midsummer", "autumn")}
    seasons = {s: v for s, v in seasons.items() if v is not None}
    if seasons:
        climate["wettest_season"] = max(seasons, key=lambda s: (seasons[s], s))
        climate["driest_season"] = min(seasons, key=lambda s: (seasons[s], s))
    if mean("snow_seasons") is not None:
        climate["snow_seasons"] = mean("snow_seasons")
    if read("land_ice").size and float(np.mean(read("land_ice"))) > 0:
        climate["ice_share"] = round(float(np.mean(read("land_ice"))), 3)
    import cv2
    sea = (~land).astype(np.uint8)
    near_sea = cv2.dilate(sea, np.ones((3, 3), np.uint8)).astype(bool)
    water: Dict[str, Any] = {"basis": "region",
                             "coast_km": round(float((ground & land & near_sea).sum()) * cell_km, 0),
                             "rivers": [], "coasts": []}
    for key, name in (("river_share", "is_river"), ("lake_share", "lake")):
        values = read(name, inside)
        if values.size:
            water[key] = round(float(np.mean(values.astype(bool))), 3)
    flow = read("discharge_mean_m3s")
    if flow.size and float(flow.max()) > 0:
        water["largest_discharge_m3s"] = round(float(flow.max()), 1)
    if mean("runoff_annual_mm", 0) is not None:
        water["runoff_mm"] = mean("runoff_annual_mm", 0)
    height = read("elevation")
    slope = read("terrain_slope_m_m")
    ground_out = {
        "height_m": ({"min": round(float(height.min()), 0), "max": round(float(height.max()), 0),
                      "mean": round(float(height.mean()), 0)} if height.size else None),
        "landforms": _shares(read("landform"), dict(enumerate(LANDFORMS)), top=6),
        "bedrock": _shares(read("bedrock_id"), dict(enumerate(BEDROCK_NAMES)), top=3),
        "mean_slope_m_m": round(float(np.mean(slope)), 4) if slope.size else None,
        "relief": []}
    life: Dict[str, Any] = {"biomes": _shares(read("biome_id"), dict(enumerate(BIOME_NAMES))),
                            "basis": "region", "cover": []}
    for key, name in (("canopy", "canopy"), ("farming_potential", "farming_potential")):
        if mean(name, 2) is not None:
            life[key] = mean(name, 2)
    held = [p for p in record["places"] if p.get("division") == division["id"]]
    held.sort(key=lambda p: (rp.CLASSES.index(p["class"]), p["rank"]))
    counts: Dict[str, int] = {}
    for p in held:
        counts[p["class"]] = counts.get(p["class"], 0) + 1
    realm = division.get("realm")
    peoples = {"realms": ([{**realm, "share": 1.0,
                            "tongue": _tongue(world_dir, realm.get("index"))}]
                          if realm and realm.get("name") else []),
               "places_by_class": counts, "population": int(sum(p["population"] for p in held)),
               "lord": division.get("lord"), "seat": division.get("seat_name")}
    rings = division.get("outline") or []
    points = np.asarray([p for ring in rings for p in ring], dtype=float)
    bbox = ([round(float(v), 5) for v in (*points.min(axis=0), *points.max(axis=0))]
            if len(points) else [0.0, 0.0, 1.0, 1.0])
    return {"region": rid, "level": level, "subject": _brief_division(record, division),
            "naming": {"name": division["name"], "named_by": "region"},
            "area_km2": division["area_km2"], "frame": {"bbox": bbox, "outline": rings},
            "climate": climate, "water": water, "ground": ground_out, "life": life,
            "peoples": peoples, "places": [_brief_place(p) for p in held[:40]],
            "named": [], "map_types": {k: list(v) for k, v in MAP_TYPES.items()}}


# ---------------------------------------------------------------------------
# Settlement Studio
# ---------------------------------------------------------------------------

def parse_region(value: Any) -> Optional[tuple]:
    """``(region id, level)`` from a Settlement Studio link's ``region``
    (``<id>`` or ``<id>:<level>``), or None for a child map's id."""
    text = str(value or "")
    rid, _sep, level = text.partition(":")
    if not (len(rid) == 11 and rid[0] == "r" and all(ch in "0123456789abcdef" for ch in rid[1:])):
        return None
    from .region_maps import DETAIL_LEVELS
    level = level or "standard"
    if level not in DETAIL_LEVELS:
        return None
    return rid, level


def _lonlat_path(frame, path) -> List[List[float]]:
    xs = frame.x_min_km + np.array([p[0] for p in path]) * frame.cell_km * frame.w
    ys = frame.y_max_km - np.array([p[1] for p in path]) * frame.cell_km * frame.h
    lat, lon = frame.inverse_km(xs, ys)
    return [[round(float(b), 6), round(float(a), 6)] for a, b in zip(lat, lon)]


def _river_lines(ground_fields: Mapping[str, np.ndarray], window, frame, min_cells: int = 3):
    """The rivers of a window of the finest step as reaches running to each
    piece's lowest cell: a tree over the piece's cells grown from its
    outlet, read back from every source (a cell nothing flows into) to the
    outlet or to a reach already read, each with the largest flow on it."""
    import cv2
    from collections import deque
    river = np.asarray(ground_fields["is_river"], dtype=bool)
    elevation = np.asarray(ground_fields["elevation"], dtype=np.float64)
    discharge = np.asarray(ground_fields.get("discharge_mean_m3s", np.zeros(river.shape)),
                           dtype=np.float64)
    r0, _r1, c0, _c1 = window
    count, labels = cv2.connectedComponents(river.astype(np.uint8), connectivity=8)
    out = []
    for label in range(1, count):
        rows, cols = np.nonzero(labels == label)
        if len(rows) < min_cells:
            continue
        cells = set(zip(rows.tolist(), cols.tolist()))
        outlet = min(cells, key=lambda rc: (elevation[rc], rc))
        parent = {outlet: None}
        depth = {outlet: 0}
        queue = deque([outlet])
        while queue:
            r, c = queue.popleft()
            for dr, dc in rp.STEPS8:
                other = (r + dr, c + dc)
                if other in cells and other not in parent:
                    parent[other] = (r, c)
                    depth[other] = depth[(r, c)] + 1
                    queue.append(other)
        fed = {p for p in parent.values() if p is not None}
        sources = sorted((rc for rc in cells if rc not in fed), key=lambda rc: (-depth[rc], rc))
        done: set = set()
        for source in sources:
            line = [source]
            while parent[line[-1]] is not None and line[-1] not in done:
                line.append(parent[line[-1]])
            done.update(line)
            if len(line) < min_cells:
                continue
            flow = max(float(discharge[rc]) for rc in line)
            out.append({"points": [[(c0 + c + 0.5) / frame.w, (r0 + r + 0.5) / frame.h]
                                   for r, c in line], "discharge_m3s": round(flow, 2)})
    return out


def settlement_ground(world_dir: str, rid: str, level: str, place_id: str,
                      *, author_site: Optional[Mapping] = None) -> Optional[Dict[str, Any]]:
    """A region place's fine ground for Settlement Studio, or None when the
    place is not on the region map: its site (a region place's own record),
    height, climate, relief and slope from the finest step round it, the
    region's rivers there as reaches and its roads near it."""
    from .region_generation import level_fields
    from .region_maps import plan_level, read_spec
    record = rp.read(world_dir, rid, level)
    place = rp.place_of(record, place_id)
    if place is None and author_site is None:
        return None
    spec = read_spec(world_dir, rid)
    plan = plan_level(world_dir, spec, level)
    finest = plan["steps"][-1]
    frame = finest.frame
    if place is None:
        lat, lon = author_site["lat"], author_site["lon"]
        x, y = frame.forward_km(np.array([lat]), np.array([lon]))
        fx = float(x[0] - frame.x_min_km) / (frame.cell_km * frame.w)
        fy = float(frame.y_max_km - y[0]) / (frame.cell_km * frame.h)
        if not (0 <= fx <= 1 and 0 <= fy <= 1):
            return None
        place = {**author_site, "population": None, "at": [fx, fy],
                 "cell": [min(frame.h - 1, int(fy * frame.h)), min(frame.w - 1, int(fx * frame.w))]}
    row, col = place["cell"]
    reach = max(2, int(math.ceil(SITE_REACH_KM / frame.cell_km)))
    window = (max(0, row - reach), min(frame.h, row + reach + 1),
              max(0, col - reach), min(frame.w, col + reach + 1))
    names = ["elevation", "is_river", "temp_annual", "precip_annual", "biome_id"]
    fields = level_fields(world_dir, rid, level, names, window=window, plan=plan)
    r, c = row - window[0], col - window[2]
    z = np.asarray(fields["elevation"], dtype=np.float64)
    relief = float(z.max() - z.min()) if z.size else None
    # The uphill direction as settlement_context measures it: atan2 of the
    # rise southward (rows run south) and the rise eastward.
    gy, gx = np.gradient(z, frame.cell_km * 1000.0)
    east, south = float(gx[r, c]), float(gy[r, c])
    uphill = math.atan2(south, east) if abs(east) + abs(south) > 1e-9 else None
    river = np.asarray(fields["is_river"], dtype=bool)
    near = river[max(0, r - 2):r + 3, max(0, c - 2):c + 3].any()
    rivers = []
    lines_reach = min(600, max(reach, int(math.ceil(SITE_RIVERS_KM / frame.cell_km))))
    big = (max(0, row - lines_reach), min(frame.h, row + lines_reach + 1),
           max(0, col - lines_reach), min(frame.w, col + lines_reach + 1))
    wide = level_fields(world_dir, rid, level, ["is_river", "elevation", "discharge_mean_m3s"],
                        window=big, plan=plan)
    for k, line in enumerate(_river_lines(wide, big, frame)):
        rivers.append({"type": "Feature",
                       "geometry": {"type": "LineString",
                                    "coordinates": _lonlat_path(frame, line["points"])},
                       "properties": {"type": "River Reach", "id": f"{rid}_river_{k + 1}",
                                      "mean_discharge_m3s": line["discharge_m3s"],
                                      "source": "region"}})
    transport = []
    lat0, lon0 = place["lat"], place["lon"]
    for road in record["roads"]:
        if place["id"] not in road["endpoints"]:
            # Only roads that pass through the town's own ground.
            ax, ay = place["at"]
            close = any(math.hypot((px - ax) * frame.w, (py - ay) * frame.h) * frame.cell_km
                        <= SITE_PASSING_KM for px, py in road["path"])
            if not close:
                continue
        names_of = [rp.place_of(record, e) for e in road["endpoints"]]
        transport.append({"id": f"{rid}:{road['id']}", "kind": road["kind"],
                          "name": None, "category": "roads",
                          "coordinates": _lonlat_path(frame, road["path"]),
                          "endpoints": [p["id"] for p in names_of if p]})
    return {"site": place, "lat": lat0, "lon": lon0,
            "elevation": float(z[r, c]) if z.size else None,
            "temp_annual": float(fields["temp_annual"][r, c]),
            "precip_annual": float(fields["precip_annual"][r, c]),
            # The town's own biome on the region's ground, which decides the
            # Studio's landscape: the planet's cell under a cold fjord town
            # was "temperate" (Delta V13 audit).
            "biome_id": (int(fields["biome_id"][r, c]) if "biome_id" in fields
                         and np.asarray(fields["biome_id"]).size else None),
            "relief_m": relief, "uphill_angle_rad": uphill,
            "beside_river": bool(near), "fine_cell_km": round(frame.cell_km, 4),
            "fine_cell_east_km": round(frame.cell_km, 4),
            "child_map_id": rid, "child_map": spec.get("name") or "Region map",
            "factor": None, "relief_reach_km": SITE_REACH_KM, "transport": transport,
            "rivers": rivers, "level": level}
