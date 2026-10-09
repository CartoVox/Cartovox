"""Longitude-wrapped lines with explicit, interpolated map-seam endpoints.

Segments are straight in the saved longitude/latitude plane, as in the native
equirectangular drawing. Cutting a segment is not a new geodesic measurement.
"""
from __future__ import annotations

import numpy as np


def split_longitude(points) -> list[list[list[float]]]:
    """Cut a continuous lon/lat line at +/-180 without dropping either half.

    Consecutive vertices follow the shorter longitude arc. Exactly 180-degree
    differences retain their direction; a full turn needs intermediate vertices.
    Separate input lines must be passed separately, never spliced across a gap.
    """
    points = np.asarray(points, dtype=float)
    if points.size == 0:
        return []
    if (points.ndim != 2 or points.shape[1] != 2 or not np.isfinite(points).all()
            or np.any(np.abs(points[:, 1]) > 90)):
        raise ValueError("Line geometry must contain finite longitude/latitude pairs")
    points = points.copy()
    points[:, 0] = (points[:, 0] + 180) % 360 - 180
    output, current = [], [points[0].tolist()]

    def finish():
        rounded = []
        for point in current:
            point = [round(float(value), 6) for value in point]
            if not rounded or point != rounded[-1]:
                rounded.append(point)
        if len(rounded) >= 2:
            output.append(rounded)

    for x, y in points[1:]:
        px, py = current[-1]
        delta = x - px
        if abs(delta) > 180:
            edge = -180. if delta > 0 else 180.
            unwrapped = x - 360 if delta > 0 else x + 360
            fraction = (edge - px) / (unwrapped - px)
            latitude = py + fraction * (y - py)
            current.append([edge, latitude])
            finish()
            current = [[-edge, latitude]]
        current.append([float(x), float(y)])
    finish()
    return output


def line_geometry(points) -> dict:
    lines = split_longitude(points)
    return ({"type": "LineString", "coordinates": lines[0]} if len(lines) == 1 else
            {"type": "MultiLineString", "coordinates": lines})


def cell_centres(grid, points) -> np.ndarray:
    """Saved route row/column indices to the same centres used by Grid."""
    points = np.asarray(points, dtype=float)
    return np.column_stack((-180 + (points[:, 1] + .5) * 360 / grid.w,
                            90 - (points[:, 0] + .5) * 180 / grid.h))
