"""One vocabulary for every author-placed mark on a map.

CartoVox grew four annotation systems independently:

    world/campaign.py           tracks (lines) and regions (circles)
    world/regional_projects.py  pins (points) and routes (lines)
    world/historical_maps.py    events (points, lines and areas)
    world/lore_map.py           generated feature pins (points)

They agree on what an annotation *is* — an identified mark with geometry, a
title, some prose, a colour and a visibility flag — and disagree on every
detail of how to validate it. `_text` was copied verbatim into three files.
So was the identifier generator. Coordinate parsing exists in four forms.

That duplication is not merely untidy; it is where bugs live. B13 was one
defect fixed three times, in three files, on three different days, because a
single unparsable record raised out of a list comprehension and took every
other record in the file with it. Each fix was written from scratch, so the
three surviving `_normalise_all` implementations had already drifted apart.

This module is the single place those decisions are made. It deliberately
does **not** change how anything is stored: the four systems keep their
existing on-disk shapes, so every saved world loads exactly as before. What
it unifies is validation, resilience, and the *geometry vocabulary* — which
is what lets styled regions, labels, measuring, grouping and clustering be
written once and appear in all four surfaces instead of four times.

Geometry is expressed two ways here:

    Storage form   whatever the owning module already wrote to disk
    Shape form     {"kind", "points", "radius_km"} — the common currency

`shape()` converts a normalised record into the common form regardless of
which system produced it. Anything that measures, draws, clusters or groups
annotations consumes shapes and never needs to know their origin.
"""

from __future__ import annotations

import math
import re
import time
import uuid
from typing import Any, Callable, Dict, Iterable, Mapping, Sequence

HEX_COLOUR = re.compile(r"^#[0-9a-fA-F]{6}$")
DEFAULT_COLOUR = "#e4b85f"

#: Geometry kinds the shape form can express.
POINT = "point"
LINE = "line"
AREA = "area"
CIRCLE = "circle"
KINDS = (POINT, LINE, AREA, CIRCLE)

#: Minimum number of vertices each kind needs to be drawable.
MINIMUM_POINTS = {POINT: 1, LINE: 2, AREA: 3, CIRCLE: 1}

#: Coordinates beyond this magnitude are clamped before wrapping. Longitude
#: wrapping is exact in float64 far past this, but a value this large is
#: never a real coordinate, and clamping keeps one absurd number from
#: producing a plausible-looking one.
COORDINATE_LIMIT = 1.0e12

#: Vertices kept per line or area. Beyond this a route is a raster, not an
#: annotation, and the payload starts to dominate the world file.
MAX_VERTICES = 500


# --------------------------------------------------------------------------
# Field validators
# --------------------------------------------------------------------------

def text(value: Any, limit: int) -> str:
    """Trim `value` to a stored string of at most `limit` characters."""
    return str(value or "").strip()[:limit]


def presentation_text(value: Any, limit: int) -> str:
    """Like `text`, but resolve Obsidian wiki links to their labels.

    Author prose is written with `[[Target|Label]]` links. Anything shown to
    players — or drawn on a map — wants the label, not the markup.
    """
    resolved = str(value or "")
    resolved = re.sub(r"\[\[([^\]|]+)\|([^\]]+)\]\]", r"\2", resolved)
    resolved = re.sub(r"\[\[([^\]]+)\]\]", r"\1", resolved)
    return resolved.strip()[:limit]


def identifier(prefix: str) -> str:
    """A fresh opaque id, namespaced by record kind."""
    return f"{prefix}_{uuid.uuid4().hex[:12]}"


def number(value: Any, low: float, high: float, label: str) -> float:
    """Coerce `value` to a finite float clamped into `[low, high]`.

    Raises `ValueError` rather than substituting a default, so a caller can
    decide whether a bad field skips one vertex or rejects a whole record.
    """
    try:
        parsed = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{label} must be a number") from exc
    if not math.isfinite(parsed):
        raise ValueError(f"{label} must be finite")
    return max(low, min(high, parsed))


def latitude(value: Any, *, limit: float = 90.0) -> float:
    """Latitude clamped to the poles, or to `limit` degrees from the equator.

    Circles pass a limit just short of 90: a disc centred exactly on a pole
    degenerates when projected, so campaign regions have always stopped at
    89.5 degrees.
    """
    return round(number(value, -limit, limit, "latitude"), 6)


def longitude(value: Any) -> float:
    """Longitude wrapped into `[-180, 180)`."""
    parsed = number(value, -COORDINATE_LIMIT, COORDINATE_LIMIT, "longitude")
    return round(((parsed + 180.0) % 360.0) - 180.0, 6)


def colour(value: Any, fallback: str = DEFAULT_COLOUR) -> str:
    """A lowercase `#rrggbb` string, falling back when the input is not one."""
    candidate = str(value or fallback)
    return candidate.lower() if HEX_COLOUR.fullmatch(candidate) else fallback


def timestamp(value: Any = None) -> int:
    """A whole-second epoch stamp, defaulting to now when unusable."""
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        return int(time.time())
    return parsed if parsed > 0 else int(time.time())


def unique_strings(values: Iterable[Any], limit: int = 160,
                   width: int = 120, *,
                   clean: Callable[[Any, int], str] = text) -> list[str]:
    """Deduplicated, order-preserving list of non-empty strings."""
    output: list[str] = []
    for value in values or []:
        item = clean(value, width)
        if item and item not in output:
            output.append(item)
        if len(output) >= limit:
            break
    return output


# --------------------------------------------------------------------------
# Geometry
# --------------------------------------------------------------------------

def vertex(value: Any) -> list[float] | None:
    """One `[lon, lat]` pair, or None when the input is not a coordinate."""
    if not isinstance(value, (list, tuple)) or len(value) < 2:
        return None
    try:
        return [longitude(value[0]), latitude(value[1])]
    except ValueError:
        return None


def vertices(values: Any, *, minimum: int = 2, limit: int = MAX_VERTICES,
             label: str = "shape") -> list[list[float]]:
    """Parse a coordinate list, skipping unusable vertices.

    A single malformed vertex should not discard a route the author spent a
    session drawing, so bad entries are dropped individually. Falling below
    `minimum` means there is no drawable shape left, which *is* worth
    raising over.
    """
    output: list[list[float]] = []
    for item in values or []:
        point = vertex(item)
        if point is not None:
            output.append(point)
        if len(output) >= limit:
            break
    if len(output) < minimum:
        raise ValueError(
            f"A {label} needs at least {minimum} valid coordinates")
    return output


def shape(kind: str, points: Sequence[Sequence[float]],
          radius_km: float | None = None) -> Dict[str, Any]:
    """Build the common geometry form used across all four systems."""
    return {"kind": kind,
            "points": [list(point) for point in points],
            "radius_km": radius_km}


def point_shape(record: Mapping[str, Any], *,
                lat_key: str = "lat", lon_key: str = "lon") -> Dict[str, Any]:
    """Shape form for a record storing one coordinate as flat fields."""
    return shape(POINT, [[record[lon_key], record[lat_key]]])


def circle_shape(record: Mapping[str, Any], *, lat_key: str = "lat",
                 lon_key: str = "lon",
                 radius_key: str = "radius_km") -> Dict[str, Any]:
    """Shape form for a record storing a disc as flat fields."""
    return shape(CIRCLE, [[record[lon_key], record[lat_key]]],
                 float(record.get(radius_key) or 0.0))


def line_shape(record: Mapping[str, Any],
               key: str = "coordinates") -> Dict[str, Any]:
    """Shape form for a record storing a polyline as a coordinate list."""
    return shape(LINE, record.get(key) or [])


def tagged_shape(record: Mapping[str, Any],
                 key: str = "geometry") -> Dict[str, Any]:
    """Shape form for a record already storing `{type, coordinates}`."""
    geometry = record.get(key) or {}
    kind = str(geometry.get("type") or POINT)
    return shape(kind if kind in KINDS else POINT,
                 geometry.get("coordinates") or [])


# --------------------------------------------------------------------------
# Collections
# --------------------------------------------------------------------------

def normalise_all(rows: Any,
                  normalise: Callable[..., Dict[str, Any]], *,
                  indexed: bool = False) -> tuple[list[Dict[str, Any]], int]:
    """Normalise every record that parses; count the ones that do not.

    This is the shape of the B13 fix, written once. A single unparsable
    record used to raise out of a list comprehension and take the entire
    file with it — one bad `order` value lost a whole chronicle, one bad
    coordinate lost every campaign in the world.

    Set `indexed` when the normaliser needs the record's position, as an
    era does to default its own ordering.
    """
    records: list[Dict[str, Any]] = []
    skipped = 0
    for index, row in enumerate(rows or []):
        if not isinstance(row, Mapping):
            skipped += 1
            continue
        try:
            records.append(normalise(row, index) if indexed
                           else normalise(row))
        except (TypeError, ValueError):
            skipped += 1
    return records, skipped


def normalise_children(rows: Any,
                       normalise: Callable[[Mapping[str, Any]],
                                           Dict[str, Any]],
                       limit: int) -> list[Dict[str, Any]]:
    """Normalise a record's own annotations, dropping the unusable ones."""
    children: list[Dict[str, Any]] = []
    for row in rows or []:
        if not isinstance(row, Mapping):
            continue
        try:
            children.append(normalise(row))
        except (TypeError, ValueError):
            continue
        if len(children) >= limit:
            break
    return children


def resolve_active(records: Sequence[Mapping[str, Any]],
                   active_id: Any, *, limit: int = 80) -> str | None:
    """The selected record's id, falling back to the first one that exists.

    Every collection in CartoVox has a selected member whose id may name
    a record that has since been deleted, or that never existed because the
    id arrived from a client. Pointing at the first surviving record keeps
    the tab populated instead of blank.
    """
    active = text(active_id, limit)
    if any(row.get("id") == active for row in records):
        return active
    return records[0]["id"] if records else None


# --------------------------------------------------------------------------
# Measurement and the catalogue
# --------------------------------------------------------------------------

EARTH_RADIUS_KM = 6371.0


def _haversine_km(a: Sequence[float], b: Sequence[float],
                  radius_km: float = EARTH_RADIUS_KM) -> float:
    lon1, lat1 = math.radians(float(a[0])), math.radians(float(a[1]))
    lon2, lat2 = math.radians(float(b[0])), math.radians(float(b[1]))
    h = (math.sin((lat2 - lat1) / 2) ** 2
         + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2)
    return 2.0 * radius_km * math.asin(min(1.0, math.sqrt(h)))


def length_km(points: Sequence[Sequence[float]],
              radius_km: float = EARTH_RADIUS_KM) -> float:
    """Great-circle length of a polyline."""
    rows = [row for row in points if len(row) >= 2]
    return sum(_haversine_km(rows[i - 1], rows[i], radius_km)
               for i in range(1, len(rows)))


def area_km2(points: Sequence[Sequence[float]],
             radius_km: float = EARTH_RADIUS_KM) -> float:
    """Spherical polygon area, the same excess formula the map's measuring
    tool uses, so an authored area and a measured box agree."""
    rows = [row for row in points if len(row) >= 2]
    if len(rows) < 3:
        return 0.0
    total = 0.0
    for index, row in enumerate(rows):
        nxt = rows[(index + 1) % len(rows)]
        d_lon = math.radians(float(nxt[0]) - float(row[0]))
        if d_lon > math.pi:
            d_lon -= 2 * math.pi
        if d_lon < -math.pi:
            d_lon += 2 * math.pi
        total += d_lon * (2 + math.sin(math.radians(float(row[1])))
                          + math.sin(math.radians(float(nxt[1]))))
    return abs(total) * radius_km * radius_km / 2.0


def measure(shape_record: Mapping[str, Any],
            radius_km: float = EARTH_RADIUS_KM) -> Dict[str, float]:
    """What a shape measures: length, perimeter and area, or a disc's radius."""
    kind = str(shape_record.get("kind") or POINT)
    points = shape_record.get("points") or []
    if kind == LINE:
        return {"length_km": round(length_km(points, radius_km), 1)}
    if kind == AREA:
        return {"perimeter_km": round(length_km([*points, points[0]], radius_km), 1)
                if points else 0.0,
                "area_km2": round(area_km2(points, radius_km), 1)}
    if kind == CIRCLE:
        radius = float(shape_record.get("radius_km") or 0.0)
        return {"radius_km": round(radius, 1),
                "area_km2": round(math.pi * radius * radius, 1)}
    return {}


def _entry(system: str, owner: str, record: Mapping[str, Any],
           shape_record: Mapping[str, Any], radius_km: float, **extra: Any) -> Dict[str, Any]:
    row = {
        "system": system,
        "owner": owner,
        "id": str(record.get("id") or ""),
        "title": str(record.get("title") or record.get("name") or ""),
        "kind": str(shape_record.get("kind") or POINT),
        "shape": dict(shape_record),
        "colour": str(record.get("colour") or DEFAULT_COLOUR),
        "player_visible": bool(record.get("player_visible", True)),
        "measure": measure(shape_record, radius_km),
    }
    row.update(extra)
    return row


def catalogue(world_dir: str) -> Dict[str, Any]:
    """Every author's mark on this world, in one list and one vocabulary.

    Campaign tracks and regions, regional-project pins and routes, Chronicle
    events and the generated lore pins are gathered through each system's
    own loader -- nothing is re-read from disk in a fifth format -- and each
    is handed back as a shape with its measurement, so a listing, a legend,
    a measuring readout or a clustering pass can be written once.
    """
    import os

    from .manifest import read_json

    summary = read_json(os.path.join(world_dir, "world_summary.json"), {}) or {}
    planet = summary.get("planet") if isinstance(summary, Mapping) else None
    radius_km = float((planet or {}).get("radius_km") or EARTH_RADIUS_KM)
    rows: list[Dict[str, Any]] = []
    skipped: Dict[str, int] = {}

    from .campaign import load_campaigns, region_shape, track_shape
    campaigns = load_campaigns(world_dir)
    skipped["campaigns"] = int(campaigns.get("skipped_records") or 0)
    for campaign in campaigns.get("campaigns") or []:
        owner = str(campaign.get("name") or campaign.get("id") or "campaign")
        for track in campaign.get("tracks") or []:
            rows.append(_entry("campaign", owner, track, track_shape(track), radius_km,
                               campaign_id=campaign.get("id")))
        for region in campaign.get("regions") or []:
            rows.append(_entry("campaign", owner, region, region_shape(region), radius_km,
                               campaign_id=campaign.get("id")))

    from .regional_projects import load_regional_projects, pin_shape, route_shape
    projects = load_regional_projects(world_dir, decorate=False)
    skipped["regional_projects"] = int(projects.get("skipped_records") or 0)
    for project in projects.get("projects") or []:
        owner = str(project.get("title") or project.get("name") or project.get("id") or "project")
        for pin in project.get("pins") or []:
            rows.append(_entry("regional", owner, pin, pin_shape(pin), radius_km,
                               project_id=project.get("id")))
        for route in project.get("routes") or []:
            rows.append(_entry("regional", owner, route, route_shape(route), radius_km,
                               project_id=project.get("id")))

    from .historical_maps import event_shape, load_historical_map
    history = load_historical_map(world_dir, branch="canon")   # what-if branches are not the map's
    skipped["chronicle"] = int(history.get("skipped_records") or 0)
    from .history_years import reader_eras
    for era in reader_eras(world_dir, history.get("eras") or []):
        owner = str(era.get("title") or era.get("name") or era.get("id") or "era")
        for event in era.get("events") or []:
            rows.append(_entry("chronicle", owner, event, event_shape(event), radius_km,
                               era_id=era.get("id"), event_type=event.get("type")))

    try:
        from .lore_map import build_lore_overlay
        overlay = build_lore_overlay(world_dir)
    except (FileNotFoundError, OSError, ValueError):
        overlay = {}
    for feature in overlay.get("features") or []:
        try:
            shape_record = point_shape(feature)
        except (KeyError, TypeError, ValueError):
            continue
        rows.append(_entry("lore", str(feature.get("category") or "lore"), feature,
                           shape_record, radius_km, feature_id=feature.get("id")))

    counts: Dict[str, int] = {}
    for row in rows:
        counts[row["system"]] = counts.get(row["system"], 0) + 1
    return {
        "schema_version": 1,
        "radius_km": radius_km,
        "count": len(rows),
        "by_system": counts,
        "skipped_records": skipped,
        "annotations": rows,
    }

