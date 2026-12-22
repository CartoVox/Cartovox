"""Rivers, roads, places and realm borders from an imported GeoJSON file.

A GeoJSON coastline import has always read only its polygons, as land; every
line and point in the file was ignored. A GIS author's file usually holds far
more than a coastline: named rivers, roads, towns and the borders of realms.
This reads them into exactly the records a blank-canvas drawing produces
(``world.drawn_rivers``), so generation carves the rivers, pins the towns,
seeds realms inside their borders and letters the labels without knowing the
geometry came from a file rather than a pen.

What a feature is comes from its properties, the way GIS files and
OpenStreetMap exports say it: ``kind``, ``type``, ``category``, ``class``,
``waterway``, ``highway``, ``place`` or ``natural``, and its name from
``name``, ``title`` or ``label``. A line that says neither river nor road, or
a point with no name, is counted and left out rather than guessed at.
Coordinates are GeoJSON's own ``[longitude, latitude]``, which is what the
drawn records hold. A file whose legacy ``crs`` member names Web Mercator or a
UTM zone is turned back into degrees first (world/crs.py), the same way the
land mask beside it is.
"""

from __future__ import annotations

import json
import re
from typing import Any, Dict, Iterable, List, Mapping, Optional, Tuple

import numpy as np

from .drawn_rivers import (left_out, normalise_cities, normalise_labels, normalise_realms,
                           normalise_rivers, normalise_roads)
from .route_kinds import RAIL_KINDS, ROAD_KINDS

#: Read whatever their case: a shapefile's own fields are often in capitals.
#: ``featurecla`` and ``fclass`` are Natural Earth's and Geofabrik's.
KIND_KEYS = ("kind", "type", "category", "class", "feature", "waterway", "highway",
             "railway", "place", "natural", "boundary", "featurecla", "fclass")
NAME_KEYS = ("name", "title", "label", "name_en")
COLOUR_KEYS = ("colour", "color", "fill", "stroke")

RIVER_WORDS = ("river", "stream", "creek", "brook", "waterway", "canal", "tributary", "rill", "burn")
#: A line that is a way over the water: read before the road words, so a
#: "sea route" is a lane and not a road (CartoVox's own GeoJSON export calls
#: its lanes "Sea Lane").
SEA_LANE_WORDS = ("sea lane", "sea route", "searoute", "searoutes", "shipping lane",
                  "shipping route", "ferry", "sea road", "sailing route")
ROAD_WORDS = ("road", "route", "highway", "path", "track", "trail", "street", "causeway",
              "motorway", "trunk", "primary", "secondary", "tertiary", "footway", "bridleway")
#: A line that is a railway: read before the road words, so a "rail road" is
#: a railway. A branch or light line is a branch line, the rest main lines.
RAIL_WORDS = ("railway", "railroad", "rail", "train line", "tramway", "light rail", "narrow gauge")
RAIL_BRANCH_WORDS = ("branch", "light rail", "tramway", "narrow gauge", "spur", "siding")
CAPITAL_WORDS = ("capital",)
TOWN_WORDS = ("city", "town", "village", "hamlet", "settlement", "port", "harbour", "harbor",
              "fort", "fortress", "castle", "keep", "citadel", "outpost")
REALM_WORDS = ("realm", "kingdom", "empire", "state", "nation", "country", "province", "duchy",
               "county", "territory", "principality", "dominion", "republic", "administrative")
LABEL_WORDS = {
    "range": ("mountain", "mountains", "range", "peak", "summit", "volcano", "hill", "hills"),
    "water": ("sea", "lake", "ocean", "bay", "gulf", "strait", "lagoon", "sound"),
    "river": RIVER_WORDS,
    "region": ("region", "area", "forest", "desert", "plain", "plains", "valley", "island",
               "peninsula", "wood", "marsh", "swamp"),
    "landmark": ("landmark", "ruin", "ruins", "temple", "tower", "monument", "shrine",
                 "tomb", "cave", "mine", "bridge"),
}
MAX_FEATURES = 20_000

#: Polygons that are water, not land. Inland water is cut out of the land it
#: lies on; a sea is only where the land is not.
INLAND_WATER_WORDS = ("lake", "water", "reservoir", "lagoon", "pond", "riverbank", "inland sea")
SEA_WORDS = ("sea", "ocean", "bay", "gulf", "strait", "sound", "fjord", "channel")
#: Said beside a water word, these make the polygon ground after all: a "sea
#: province", a "lake island".
GROUND_WORDS = ("land", "island", "islet", "continent", "coast", "coastline", "shore")


def water_polygon(properties: Mapping[str, Any]) -> str:
    """"lake" or "sea" for a polygon whose kind says it is water, else ""."""
    kind = _kind(properties)
    if not kind or _has(kind, GROUND_WORDS + REALM_WORDS):
        return ""
    return ("lake" if _has(kind, INLAND_WATER_WORDS) else "sea" if _has(kind, SEA_WORDS) else "")

#: What kind of road a road's words make it (world/route_kinds.py), the way
#: OpenStreetMap's highway classes and a GIS author's own words say it; the
#: first kind whose words match.
ROAD_RANK_WORDS = (
    ("royal", ("king's road", "kings road", "royal road", "imperial road", "paved road")),
    ("causeway", ("causeway", "raised road", "dike road", "dyke road")),
    ("old", ("old road", "ancient road", "ruined road", "ruined", "abandoned road")),
    ("pass", ("pass road", "mountain pass", "pass")),
    ("footpath", ("footpath", "footway", "path", "bridleway", "pedestrian")),
    ("cart", ("cart road", "cart track", "wagon road")),
    ("trunk", ("motorway", "trunk", "primary", "highway", "main")),
    ("track", ("track", "trail", "lane")),
    ("spur", ("secondary", "tertiary", "road", "route", "street", "residential")),
)
#: Properties that may state a road's kind or rank outright.
RANK_KEYS = ("road_kind", "road_class", "rank", "route_class")


def _words(value: Any) -> str:
    return re.sub(r"[_\-]+", " ", str(value or "")).strip().lower()


def _kind(properties: Mapping[str, Any]) -> str:
    """Every kind-like property, lowercased, as one string to search."""
    properties = _lower_keys(properties)
    parts = [_words(properties.get(key)) for key in KIND_KEYS if properties.get(key)]
    if properties.get("capital") in (True, "yes", "true", 1, "1"):
        parts.append("capital")
    return " ".join(parts)


def _has(text: str, words: Iterable[str]) -> bool:
    return any(re.search(r"(?<![a-z])" + re.escape(word) + r"(?![a-z])", text) for word in words)


def _lower_keys(properties: Mapping[str, Any]) -> Dict[str, Any]:
    """The properties under lowercase names; one already lowercase wins."""
    lowered = {str(key).lower(): value for key, value in properties.items()}
    lowered.update((key, value) for key, value in properties.items() if str(key).islower())
    return lowered


#: What a layer called this holds: a GIS author keeps one kind to a file, and
#: the file's name is often the only place that says which. Whole words only,
#: and plurals, so "Kingdom of the Lake" says nothing about its outlines.
LAYER_LINES = {
    "river": ("rivers", "streams", "waterways", "canals", "creeks"),
    "sea lane": ("sea lanes", "sea routes", "shipping lanes", "shipping routes", "ferries"),
    "railway": ("railways", "railroads", "rails"),
    "road": ("roads", "routes", "highways", "streets", "trails", "paths", "tracks"),
}
LAYER_POINTS = {
    "capital": ("capitals",),
    "town": ("cities", "towns", "villages", "settlements", "populated places", "burgs", "ports"),
    "mountain": ("mountains", "peaks", "summits", "volcanoes"),
    "landmark": ("landmarks", "ruins", "monuments", "temples"),
    "region": ("regions", "forests", "islands"),
    "lake": ("lakes", "seas", "bays"),
}
LAYER_REALMS = ("countries", "nations", "realms", "kingdoms", "empires", "states", "provinces",
                "duchies", "counties", "territories")
LAYER_WATER = ("lakes", "reservoirs", "ponds", "waterbodies", "water bodies")


def with_layer_kind(features: Iterable[Mapping[str, Any]], layer: str,
                    water: bool = False) -> List[Dict[str, Any]]:
    """The features of one layer, those that do not say what they are given
    the kind the layer's name says. A feature's own words always win.

    ``water`` lets a layer called "lakes" make its outlines water. That is
    only for a layer read beside another that holds the land: alone, its
    outlines are all the land there is.
    """
    text = _words(layer)
    lines = next((kind for kind, words in LAYER_LINES.items() if _has(text, words)), "")
    points = next((kind for kind, words in LAYER_POINTS.items() if _has(text, words)), "")
    area = ("country" if _has(text, LAYER_REALMS)
            else "lake" if water and not _has(text, GROUND_WORDS + tuple(f"{word}s" for word in GROUND_WORDS))
            and (_has(text, LAYER_WATER) or re.fullmatch(r"(?:[\W\d]*water[\W\d]*)+", text))
            else "")
    known = {
        "LineString": (lines, RIVER_WORDS + SEA_LANE_WORDS + RAIL_WORDS + ROAD_WORDS),
        "Point": (points, CAPITAL_WORDS + TOWN_WORDS
                  + tuple(word for words in LABEL_WORDS.values() for word in words)),
        "Polygon": (area, REALM_WORDS + INLAND_WATER_WORDS + SEA_WORDS + GROUND_WORDS),
    }
    out = []
    for feature in features:
        feature = dict(feature)
        shape = str((feature.get("geometry") or {}).get("type") or "").replace("Multi", "")
        said, words = known.get(shape, ("", ()))
        properties = feature.get("properties")
        properties = properties if isinstance(properties, Mapping) else {}
        if said and not _has(_kind(properties), words):
            kind = str(properties.get("kind") or "").strip()
            feature["properties"] = {**properties, "kind": f"{kind} {said}".strip()}
        out.append(feature)
    return out


def _name(properties: Mapping[str, Any]) -> str:
    properties = _lower_keys(properties)
    for key in NAME_KEYS:
        value = properties.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return ""


def rail_line(properties: Mapping[str, Any], kind: str = "") -> str:
    """A railway's kind from what its properties say; a main line by default."""
    for key in RANK_KEYS:
        value = _words(properties.get(key))
        if value in RAIL_KINDS:
            return value
    return "branch" if _has(kind or _kind(properties), RAIL_BRANCH_WORDS) else "mainline"


def road_rank(properties: Mapping[str, Any], kind: str = "") -> str:
    """A road's kind from what its properties say; a spur (a plain road) when
    they say nothing."""
    for key in RANK_KEYS:
        value = _words(properties.get(key))
        if value in ROAD_KINDS:
            return value
    kind = kind or _kind(properties)
    for rank, words in ROAD_RANK_WORDS:
        if _has(kind, words):
            return rank
    return "spur"


def _colour(properties: Mapping[str, Any]) -> Optional[str]:
    for key in COLOUR_KEYS:
        value = properties.get(key)
        if isinstance(value, str) and re.fullmatch(r"#[0-9a-fA-F]{6}", value.strip()):
            return value.strip().lower()
    return None


def _features(document: Any) -> Iterable[Tuple[Mapping[str, Any], Mapping[str, Any]]]:
    """(properties, geometry) for every feature, however the file nests them."""
    stack = [(document, {})]
    seen = 0
    while stack:
        item, inherited = stack.pop()
        if not isinstance(item, Mapping):
            continue
        kind = item.get("type")
        if kind == "FeatureCollection":
            stack.extend((child, {}) for child in reversed(item.get("features") or []))
        elif kind == "Feature":
            properties = item.get("properties") if isinstance(item.get("properties"), Mapping) else {}
            if isinstance(item.get("geometry"), Mapping):
                stack.append((item["geometry"], properties))
        elif kind == "GeometryCollection":
            stack.extend((child, inherited) for child in reversed(item.get("geometries") or []))
        else:
            seen += 1
            if seen > MAX_FEATURES:
                raise ValueError("The GeoJSON holds too many features to read")
            yield inherited, item


def _lines(geometry: Mapping[str, Any]) -> List[List[Any]]:
    if geometry.get("type") == "LineString":
        return [geometry.get("coordinates") or []]
    if geometry.get("type") == "MultiLineString":
        return list(geometry.get("coordinates") or [])
    return []


def _points(geometry: Mapping[str, Any]) -> List[Any]:
    if geometry.get("type") == "Point":
        return [geometry.get("coordinates")]
    if geometry.get("type") == "MultiPoint":
        return list(geometry.get("coordinates") or [])
    return []


def _outer_rings(geometry: Mapping[str, Any]) -> List[List[Any]]:
    """The exterior rings of a polygon or multipolygon, widest first."""
    polygons = ([geometry.get("coordinates") or []] if geometry.get("type") == "Polygon"
                else list(geometry.get("coordinates") or []) if geometry.get("type") == "MultiPolygon"
                else [])
    rings = [polygon[0] for polygon in polygons if polygon and polygon[0]]

    def ground(ring: List[Any]) -> float:
        """Its area in square degrees, narrowed toward the poles. The ring
        with the most points is often a ragged islet, not the mainland."""
        try:
            points = np.asarray([point[:2] for point in ring], dtype=float)
        except (TypeError, ValueError):
            return 0.0
        if points.ndim != 2 or points.shape[0] < 3:
            return 0.0
        x = points[:, 0] * np.cos(np.radians(points[:, 1].mean()))
        y = points[:, 1]
        return abs(float(np.sum(x * np.roll(y, -1) - np.roll(x, -1) * y))) / 2.0

    return sorted(rings, key=ground, reverse=True)


def read(document: Any) -> Dict[str, Any]:
    """Drawn-canvas geometry from a parsed GeoJSON document, with counts.

    Raises ValueError (world.crs.CRSError) when the document's ``crs`` names
    a system that cannot be turned back into longitude and latitude.
    """
    from .crs import from_geojson, reproject_geojson
    found = from_geojson(document)
    if found is not None and found.reprojects:
        document = reproject_geojson(document, found)
    if document.get("type") == "FeatureCollection" and isinstance(document.get("name"), str):
        # GDAL and QGIS write the layer's own name here.
        document = {**document, "features": with_layer_kind(
            [item for item in document.get("features") or [] if isinstance(item, Mapping)],
            document["name"])}
    rivers, roads, sea_lanes, cities, labels, realms = [], [], [], [], [], []
    skipped = {"lines": 0, "points": 0}
    for properties, geometry in _features(document):
        kind, name = _kind(properties), _name(properties)
        lines = _lines(geometry)
        if lines:
            target = (rivers if _has(kind, RIVER_WORDS)
                      else sea_lanes if _has(kind, SEA_LANE_WORDS)
                      else "rail" if _has(kind, RAIL_WORDS)
                      else roads if _has(kind, ROAD_WORDS) else None)
            if target is None:
                skipped["lines"] += 1
                continue
            if target == "rail":
                # A railway rides with the roads, under a railway kind; the
                # build lays it as the author's own railway
                # (world/recipe_roads.py).
                extra = {"road_class": rail_line(properties, kind)}
                if name:
                    extra["name"] = name
                roads.extend({"points": line, **extra} for line in lines)
                continue
            if target is roads:
                # A road keeps its name and its rank: a trunk road, a spur
                # off one, a track (world/settlement.ROAD_CLASSES).
                extra = {"road_class": road_rank(properties, kind)}
                if name:
                    extra["name"] = name
                roads.extend({"points": line, **extra} for line in lines)
                continue
            if target is sea_lanes:
                # The author's own sea lane, under its name.
                sea_lanes.extend({"points": line, **({"name": name} if name else {})}
                                 for line in lines)
                continue
            target.extend({"points": line} for line in lines)
            if target is rivers and name:
                # A named river keeps its name on the map, at its middle.
                middle = lines[0][len(lines[0]) // 2] if lines[0] else None
                if isinstance(middle, (list, tuple)) and len(middle) >= 2:
                    labels.append({"text": name, "kind": "river", "lon": middle[0], "lat": middle[1]})
            continue
        points = _points(geometry)
        if points:
            if not name:
                skipped["points"] += 1
                continue
            for point in points:
                if not isinstance(point, (list, tuple)) or len(point) < 2:
                    continue
                if _has(kind, CAPITAL_WORDS) or _has(kind, TOWN_WORDS):
                    cities.append({"name": name, "kind": "capital" if _has(kind, CAPITAL_WORDS) else "town",
                                   "realm": str(properties.get("realm") or ""),
                                   "lon": point[0], "lat": point[1]})
                else:
                    label_kind = next((label for label, words in LABEL_WORDS.items()
                                       if _has(kind, words)), "place")
                    labels.append({"text": name, "kind": label_kind, "lon": point[0], "lat": point[1]})
            continue
        if geometry.get("type") in ("Polygon", "MultiPolygon") and name and _has(kind, REALM_WORDS):
            rings = _outer_rings(geometry)
            if rings:
                realms.append({"name": name, "colour": _colour(properties), "points": rings[0],
                               **({"parts": rings[1:]} if len(rings) > 1 else {})})
    geometry = {"rivers": normalise_rivers(rivers), "roads": normalise_roads(roads),
                "sea_lanes": normalise_roads(sea_lanes),
                "cities": normalise_cities(cities), "labels": normalise_labels(labels),
                "realms": normalise_realms(realms)}
    skipped.update(left_out({"rivers": rivers, "roads": roads, "sea_lanes": sea_lanes,
                             "cities": cities, "labels": labels, "realms": realms}, geometry))
    geometry["skipped"] = skipped
    return geometry


def read_bytes(data: bytes) -> Optional[Dict[str, Any]]:
    """The geometry of a GeoJSON upload or a zipped shapefile, or None when
    it is neither."""
    if data[:4] == b"PK\x03\x04":
        from .terrain_interchange import holds_shapefile, shapefile_document
        return read(shapefile_document(data, "shapefile.zip")[0]) if holds_shapefile(data) else None
    try:
        document = json.loads(data)
    except (ValueError, UnicodeDecodeError):
        return None
    if not isinstance(document, Mapping) or document.get("type") not in (
            "FeatureCollection", "Feature", "GeometryCollection"):
        return None
    return read(document)


def carried(geometry: Mapping[str, Any]) -> Dict[str, int]:
    """How many of each record the file gives the world."""
    return {key: len(geometry.get(key) or [])
            for key in ("rivers", "roads", "sea_lanes", "cities", "labels", "realms")}
