"""Which held passes belong to a named mountain range.

A held pass is a col a generated road crosses (``Settlements.find_passes``).
It belongs to the range whose high ground flanks it: the Worldbook records
that attribution on each pass (``range``, the range's feature id, or None)
when it measures the ranges, and the range dossier, the realm prose and the
saved lore check all read it rather than each guessing from distances.
"""
from __future__ import annotations

import math
from typing import Any, Iterable, Mapping, Optional

import numpy as np


def range_reach_km(record: Mapping[str, Any]) -> float:
    """How far from a range's centroid its approaches are looked for."""
    def number(key: str) -> float:
        try:
            value = float(record.get(key) or 0.0)
        except (TypeError, ValueError):
            return 0.0
        return value if math.isfinite(value) else 0.0
    return max(400.0, number("length_km") * 0.5,
               math.sqrt(max(0.0, number("area_km2")) / math.pi) * 1.5)


def attribute_passes(passes: Iterable[dict], range_cells: Mapping[str, np.ndarray],
                     grid: Any) -> None:
    """Record on each pass the range whose high ground flanks it.

    A pass is a col with higher ground on both sides within
    ``PASS_FLANK_REACH_KM`` (never less than two cells), so the range it
    crosses is the one with a cell that near; when several are, the nearest.
    A pass with no measured range that near records None.
    """
    from .settlement import PASS_FLANK_REACH_KM
    reach = max(PASS_FLANK_REACH_KM, 2.0 * float(grid.dlat_km))
    xyz = np.asarray(grid.xyz)
    points = {key: xyz[cells[:, 0], cells[:, 1]] for key, cells in range_cells.items()
              if len(cells)}
    for row in passes:
        here = xyz[int(row["row"]), int(row["col"])]
        best = None
        for key, cells in points.items():
            km = float(np.arccos(np.clip(cells @ here, -1.0, 1.0)).min()) * float(grid.radius_km)
            if km <= reach and (best is None or km < best[0]):
                best = (km, key)
        row["range"] = best[1] if best else None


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


def range_passes(passes: Iterable[Any], range_id: str, shape: tuple[int, int]
                 ) -> list[tuple[Mapping[str, Any], float, float]]:
    """The saved passes attributed to one range: ``(pass, latitude, longitude)``."""
    found = []
    for row in passes or []:
        if not isinstance(row, Mapping) or row.get("range") != range_id:
            continue
        at = pass_position(row, shape)
        if at is not None:
            found.append((row, at[0], at[1]))
    return found
