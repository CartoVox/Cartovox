"""One vocabulary for every author-placed mark on a map.

Atlas Studio grew four annotation systems independently:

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

    Every collection in Atlas Studio has a selected member whose id may name
    a record that has since been deleted, or that never existed because the
    id arrived from a client. Pointing at the first surviving record keeps
    the tab populated instead of blank.
    """
    active = text(active_id, limit)
    if any(row.get("id") == active for row in records):
        return active
    return records[0]["id"] if records else None
