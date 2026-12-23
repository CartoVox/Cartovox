"""Realms, towns, lakes, names and the author's pins, for the GIS exports.

The saved ``world_features.geojson`` carries the coastline, the capitals,
places of power, roads, sea lanes, river reaches and lake nodes. A map-maker
taking a world into QGIS or Felt also wants its political map and all of its
settlements, as Azgaar's GeoJSON export gives states and burgs, the shapes
of its lakes and the names that stand on the map. These are read from what the world already saved (the realm grid, the summary's
settlements and ``overrides.json``) when the GeoJSON or GeoPackage is
exported; nothing here is simulated or saved.
"""

from __future__ import annotations

import os
from typing import Any, Dict, List, Mapping, Optional, Tuple

import numpy as np

from .manifest import read_json

#: A realm smaller than this many cells is a speck, not a shape worth a row.
MIN_REALM_CELLS = 2


def _degrees(entry: Mapping[str, Any], shape: Tuple[int, int]) -> Optional[Tuple[float, float]]:
    """(lon, lat) of a saved settlement: its own degrees, else its cell's centre."""
    try:
        if "lon" in entry and "lat" in entry:
            return float(entry["lon"]), float(entry["lat"])
        rows, cols = shape
        row, col = float(entry["row"]), float(entry["col"])
    except (KeyError, TypeError, ValueError):
        return None
    return -180.0 + (col + 0.5) * 360.0 / cols, 90.0 - (row + 0.5) * 180.0 / rows


def _point(lon: float, lat: float, properties: Dict[str, Any]) -> Dict[str, Any]:
    return {"type": "Feature", "properties": properties,
            "geometry": {"type": "Point", "coordinates": [round(lon, 4), round(lat, 4)]}}


def realm_features(world_dir: str, realm: np.ndarray, land: np.ndarray) -> List[Dict[str, Any]]:
    """Each realm's held land as one MultiPolygon, with its map colour."""
    from .coastline import land_polygons
    from .nations import author_colours
    from .provinces import _realm_rows
    from .styles import realm_colour_hex

    lore = read_json(os.path.join(world_dir, "world_lore.json"), {}) or {}
    colours = author_colours(world_dir)
    out = []
    for value, row in sorted(_realm_rows(lore).items()):
        mask = (realm == value) & land
        cells = int(mask.sum())
        if cells < MIN_REALM_CELLS:
            continue
        polygons = land_polygons(mask)
        if not polygons:
            continue
        out.append({"type": "Feature", "properties": {
            "id": str(row["id"]), "name": str(row.get("name") or row["id"]), "type": "Realm",
            "colour": realm_colour_hex(value, colours), "cells": cells},
            "geometry": {"type": "MultiPolygon", "coordinates": polygons}})
    return out


def settlement_features(world_dir: str, shape: Tuple[int, int],
                        present: set) -> List[Dict[str, Any]]:
    """The cities and towns the saved features leave out (they carry only the
    capitals, or the regional centres of a world without them)."""
    summary = read_json(os.path.join(world_dir, "world_summary.json"), {}) or {}
    names = (summary.get("names") or {}).get("cities") or {}
    out = []
    for group, prefix, kind in (("secondary_centres", "s", "City"), ("towns", "t", "Town")):
        for index, entry in enumerate(summary.get(group) or [], start=1):
            identifier = f"{prefix}{index}"
            if not isinstance(entry, Mapping) or identifier in present:
                continue
            where = _degrees(entry, shape)
            if where is None:
                continue
            properties = {"id": identifier, "name": str(names.get(identifier) or entry.get("name") or identifier),
                          "type": kind}
            if entry.get("port") is not None:
                properties["port"] = bool(entry.get("port"))
            out.append(_point(*where, properties))
    return out


def story_pin_features(world_dir: str) -> List[Dict[str, Any]]:
    """The author's story pins, with the icon and colour each was given."""
    from .pin_icons import clean_colour, clean_icon

    overrides = read_json(os.path.join(world_dir, "overrides.json"), {}) or {}
    out = []
    for index, item in enumerate(overrides.get("custom_pois") or [], start=1):
        if not isinstance(item, Mapping):
            continue
        try:
            lon, lat = float(item["lon"]), float(item["lat"])
        except (KeyError, TypeError, ValueError):
            continue
        if not (np.isfinite(lon) and np.isfinite(lat)):
            continue
        out.append(_point(lon, lat, {
            "id": str(item.get("id") or f"author_pin_{index}"),
            "name": str(item.get("name") or f"Story pin {index}"), "type": "Story Pin",
            "description": str(item.get("description") or ""),
            "icon": clean_icon(item.get("icon")) or "",
            "colour": clean_colour(item.get("colour")) or ""}))
    return out


#: The gazetteer's kinds of ground and water, whose names stand on the map
#: and are no feature of the saved file: a point each, its label the type.
NAMED_GROUND = ("continents", "oceans", "waters", "ranges", "lands", "deserts", "divisions")


def named_ground_features(world_dir: str) -> List[Dict[str, Any]]:
    """Continents, seas, ranges, natural regions, deserts and provinces, each
    at the point its name stands on, as the KML of the same world has them."""
    from . import gazetteer
    try:
        index = gazetteer.build_gazetteer_index(world_dir, write_cache=False)
    except (OSError, ValueError, KeyError, TypeError):
        return []
    labels = {row["id"]: row["label"] for row in index.get("kinds") or []}
    out = []
    for entry in index["entries"]:
        if entry["kind"] not in NAMED_GROUND or entry.get("lat") is None or entry.get("lon") is None:
            continue
        out.append(_point(float(entry["lon"]), float(entry["lat"]), {
            "id": str(entry["id"]), "name": str(entry["name"]),
            "type": str(labels.get(entry["kind"]) or entry["kind"]),
            "kind_label": str(entry.get("kind_label") or "")}))
    return out


def label_features(world_dir: str) -> List[Dict[str, Any]]:
    """The names the author wrote on the map themselves: on the canvas, or
    brought in with an imported map."""
    from .drawn_rivers import LABEL_KINDS
    return [_point(row["lon"], row["lat"], {
        "id": row["id"], "name": row["text"], "type": "Label",
        "kind": row["kind"], "kind_label": LABEL_KINDS.get(row["kind"], "Place")})
        for row in author_labels(world_dir)]


def author_labels(world_dir: str) -> List[Dict[str, Any]]:
    """Those labels as rows, numbered as the map numbers them (world/lore_map.py)."""
    from .drawn_rivers import normalise_labels
    recipe = read_json(os.path.join(world_dir, "terrain_import_recipe.json"), {}) or {}
    rows: List[Dict[str, Any]] = []
    drawn = recipe.get("drawn_canvas") if isinstance(recipe, Mapping) else None
    if isinstance(drawn, Mapping):
        rows += [{**item, "id": f"drawn_label_{index}"}
                 for index, item in enumerate(normalise_labels(drawn.get("labels")), 1)]
    if isinstance(recipe, Mapping) and isinstance(recipe.get("map_labels"), Mapping):
        from .map_text import recipe_names
        rows += [{**item, "id": f"map_label_{index}"}
                 for index, item in enumerate(recipe_names(recipe)["labels"], 1)]
    return rows


def lake_features(world_dir: str, saved: Any) -> List[Dict[str, Any]]:
    """Each lake's shape. The land outline runs over lakes, and the saved
    file has only a point for one a river enters."""
    from .coastline import window_polygons
    if "lake" not in saved or "lake_id" not in saved:
        return []
    lake, numbers = np.asarray(saved["lake"]).astype(bool), np.asarray(saved["lake_id"])
    if not lake.any():
        return []
    names = (read_json(os.path.join(world_dir, "world_summary.json"), {}) or {}).get("names") or {}
    named = {int(row["lake_id"]): str(row["name"]) for row in names.get("lake_sites") or []
             if isinstance(row, Mapping) and row.get("name") and type(row.get("lake_id")) is int}
    order = np.argsort(numbers[lake], kind="stable")
    rows, cols = (axis[order] for axis in np.nonzero(lake))
    values, starts = np.unique(numbers[rows, cols], return_index=True)
    out = []
    for value, r, c in zip(values.tolist(), np.split(rows, starts[1:]), np.split(cols, starts[1:])):
        # Traced in a window of its own, so a world of thousands of lakes is
        # not a trace of the whole grid for each.
        top, left = int(r.min()), int(c.min())
        window = np.zeros((int(r.max()) - top + 1, int(c.max()) - left + 1), dtype=bool)
        window[r - top, c - left] = True
        polygons = window_polygons(window, top, left, lake.shape)
        if not polygons:
            continue
        properties = {"id": f"lake_area_{value}", "type": "Lake", "lake_id": int(value), "cells": int(len(r))}
        if value in named:
            properties["name"] = named[value]
        out.append({"type": "Feature", "properties": properties,
                    "geometry": {"type": "MultiPolygon", "coordinates": polygons}})
    return out


def underworld_features(world_dir: str) -> List[Dict[str, Any]]:
    """The author-edited Underworld's named places for GeoJSON/GeoPackage.

    A world with no edits file adds none; an edited cavern or portal carries
    its author name, and an erased one is absent from the reading.
    """
    try:
        from . import underworld_edits
        if not underworld_edits.active(world_dir):
            return []
        from .underworld import named_places, world_underworld
        records, _grids = world_underworld(world_dir, write_cache=False)
    except (ImportError, OSError, ValueError, KeyError, TypeError):
        return []
    out: List[Dict[str, Any]] = []
    for row in named_places(records):
        name = str(row.get("name") or "").strip()
        if not name:
            continue
        group = str(row.get("group") or "underworld")
        properties = {
            "id": f"underworld:{row['id']}", "name": name, "type": "Underworld place",
            "kind": str(row.get("kind") or group), "group": group,
            "tier": str(row.get("tier") or ""), "source": str(row.get("source") or "derived"),
        }
        if row.get("kind_label"):
            properties["kind_label"] = str(row["kind_label"])
        if row.get("reason"):
            properties["description"] = str(row["reason"])
        if group in ("tunnels", "rivers") and row.get("points"):
            coords = [[float(point[0]), float(point[1])] for point in row["points"]]
            if len(coords) >= 2:
                out.append({"type": "Feature", "properties": properties,
                            "geometry": {"type": "LineString", "coordinates": coords}})
                continue
        if row.get("polygon") and len(row["polygon"]) >= 3:
            ring = [[float(p["lon"]), float(p["lat"])] for p in row["polygon"]]
            ring.append(ring[0])
            out.append({"type": "Feature", "properties": properties,
                        "geometry": {"type": "Polygon", "coordinates": [ring]}})
            continue
        if row.get("lat") is None or row.get("lon") is None:
            continue
        out.append(_point(float(row["lon"]), float(row["lat"]), properties))
    return out


#: The kinds a program that takes only so many names should meet first, and
#: those it should meet last. Every other kind stands between them.
FIRST_KINDS = ("Land", "Capital City", "Regional Centre", "City", "Town", "Label", "Story Pin",
               "Continent", "Ocean", "Sea or bay", "Place of Power", "Mountain range", "Desert",
               "Natural region")
LAST_KINDS = ("Division", "Deposit")
ROAD_ORDER = {"trunk": 0, "road": 1}


def reading_order(feature: Mapping[str, Any]) -> Tuple[int, float]:
    """Where a feature stands in the file: the great before the small.

    A reader with a limit, our own import among them, takes features in the
    order the file lists them. Provinces came before the author's labels and
    a brook before the river it joins, so a world brought back lost those.
    """
    properties = feature.get("properties") or {}
    kind = str(properties.get("type") or "")
    if kind in FIRST_KINDS:
        rank = FIRST_KINDS.index(kind)
    elif kind in LAST_KINDS:
        rank = 100 + LAST_KINDS.index(kind)
    else:
        rank = 50
    if kind == "River Reach":
        return rank, -float(properties.get("mean_discharge_m3s") or 0.0)
    if kind == "Road":
        return rank, float(ROAD_ORDER.get(str(properties.get("route_class")), 2))
    return rank, 0.0


def geojson_features(world_dir: str, saved: Any, existing: List[Mapping[str, Any]]
                     ) -> List[Dict[str, Any]]:
    """Realms, the remaining settlements and story pins, from an open archive."""
    land = np.asarray(saved["land"] if "land" in saved else saved["elevation"] > 0).astype(bool)
    out: List[Dict[str, Any]] = []
    if "realm" in saved:
        out.extend(realm_features(world_dir, np.asarray(saved["realm"]), land))
    present = {str((feature.get("properties") or {}).get("id")) for feature in existing}
    out.extend(settlement_features(world_dir, land.shape, present))
    out.extend(story_pin_features(world_dir))
    out.extend(lake_features(world_dir, saved))
    out.extend(named_ground_features(world_dir))
    out.extend(label_features(world_dir))
    return out
