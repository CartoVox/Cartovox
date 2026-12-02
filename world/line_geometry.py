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


def split_sheet_line(points, periods, *, wrap_rows=True):
    """Cut a torus route at either edge, in travel order, retaining both sides.

    Input vertices are native cell centres in coordinates centred on the
    sheet. A diagonal can leave one edge before it leaves the other.
    """
    points = np.asarray(points, dtype=float).reshape(-1, 2)
    if len(points) < 2:
        return []
    periods = np.asarray(periods, dtype=float)
    segments = np.diff(points, axis=0)
    turns = np.rint(segments / periods).astype(int)
    if not wrap_rows:
        turns[:, 1] = 0
    runs = []
    head = points[0]
    first = 1
    for i in np.flatnonzero(turns.any(axis=1)):
        a = points[i]
        delta = segments[i] - turns[i] * periods
        axes = np.flatnonzero(turns[i])
        crossings = sorted(((np.copysign(periods[k] / 2, delta[k]) - a[k]) / delta[k], k)
                           for k in axes)
        events = []
        for fraction, axis in crossings:
            if events and abs(fraction - events[-1][0]) <= 1e-12:
                events[-1][1].append(axis)
            else:
                events.append((fraction, [axis]))
        run = [head, *points[first:i + 1]]
        shift = np.zeros(2)
        for fraction, axes in events:
            edge = a + fraction * delta
            edge[axes] = np.copysign(periods[axes] / 2, delta[axes])
            runs.append([*run, edge + shift])
            shift[axes] += turns[i, axes] * periods[axes]
            run = [edge + shift]
        head = run[0]
        first = i + 1
    runs.append([head, *points[first:]])
    return [np.round(run, 6).tolist() for run in runs if len(run) >= 2]


def line_geometry(points) -> dict:
    lines = split_longitude(points)
    return ({"type": "LineString", "coordinates": lines[0]} if len(lines) == 1 else
            {"type": "MultiLineString", "coordinates": lines})


def cell_centres(grid, points) -> np.ndarray:
    """Saved route row/column indices to the same centres used by Grid."""
    points = np.asarray(points, dtype=float)
    return np.column_stack((-180 + (points[:, 1] + .5) * 360 / grid.w,
                            90 - (points[:, 0] + .5) * 180 / grid.h))
