"""Which held passes belong to a named mountain range.

A held pass is a col a generated road crosses (``Settlements.find_passes``).
The range dossier and the realm prose both ask which passes a range has; one
rule keeps them from disagreeing. A range has no saved footprint, so its
reach is a circle about its centroid sized from its measured length and area.
"""
from __future__ import annotations

import math
import re
from typing import Any, Iterable, Mapping, Optional

from .measurements import spherical_distance_km


def range_reach_km(record: Mapping[str, Any]) -> float:
    """How far from a range's centroid its passes and approaches are counted."""
    def number(key: str) -> float:
        try:
            value = float(record.get(key) or 0.0)
        except (TypeError, ValueError):
            return 0.0
        return value if math.isfinite(value) else 0.0
    return max(400.0, number("length_km") * 0.5,
               math.sqrt(max(0.0, number("area_km2")) / math.pi) * 1.5)


def range_centre(record: Mapping[str, Any]) -> Optional[tuple[float, float]]:
    """A measured range's centroid as (latitude, longitude), or None."""
    if record.get("centroid_lat") is not None:
        return float(record["centroid_lat"]), float(record.get("centroid_lon", 0.0))
    match = re.search(r"([0-9.]+)°([NS])\s+([0-9.]+)°([EW])", str(record.get("centroid") or ""))
    if not match:
        return None
    return (float(match.group(1)) * (1 if match.group(2) == "N" else -1),
            float(match.group(3)) * (1 if match.group(4) == "E" else -1))


def pass_position(row: Mapping[str, Any], shape: tuple[int, int]
                  ) -> Optional[tuple[float, float]]:
    """A saved pass's cell centre as (latitude, longitude), or None."""
    height, width = shape
    try:
        r, c = int(row["row"]), int(row["col"])
    except (KeyError, TypeError, ValueError):
        return None
    if not (0 <= r < height):
        return None
    return (90.0 - (r + 0.5) * 180.0 / height,
            -180.0 + ((c % width) + 0.5) * 360.0 / width)


def passes_in_range(passes: Iterable[Any], centre: tuple[float, float],
                    record: Mapping[str, Any], shape: tuple[int, int],
                    radius_km: float) -> list[tuple[float, Mapping[str, Any], float, float]]:
    """Saved passes within a range's reach, nearest first.

    Each row is ``(distance_km, pass, latitude, longitude)``.
    """
    reach = range_reach_km(record)
    found = []
    for row in passes or []:
        if not isinstance(row, Mapping):
            continue
        at = pass_position(row, shape)
        if at is None:
            continue
        distance = spherical_distance_km(centre, at, radius_km)
        if distance <= reach:
            found.append((distance, row, at[0], at[1]))
    return sorted(found, key=lambda item: item[0])
