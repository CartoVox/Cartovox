"""Brush geometry in an unrolled world's map kilometres.

Frame degrees are addresses only. Even a doughnut uses the rectangular
chart for painting, independent of the varying circumference of its tube.
The matching cell and segment calculations live in web/sculpt-engine.js.
"""
from __future__ import annotations

import numpy as np


def sheet_grid(grid):
    """Keep the chart's square cells when the simulation uses a curved tube."""
    if getattr(grid, "torus", None) is not None:
        from .planar_grid import PlanarGrid
        return PlanarGrid(grid.w, grid.h, grid.cell_km, edge=grid.edge, inside=grid.inside)
    return grid


def _near(d, period, wraps):
    return d - period * np.floor(d / period + .5) if wraps else d


def chart_offsets(sheet, lat0, lon0, lat, lon):
    """(east, north) chart km from the frame point (lat0, lon0) to cells at
    ``lat``, ``lon``, the nearest way round a join. ``sheet`` is a closer
    map's stroke sheet, (width_km, height_km, wraps, wraps_y)
    (:func:`stroke_sheet`)."""
    width, height, wraps, wraps_y = sheet
    east = _near((np.asarray(lon, dtype=np.float64) - lon0) * width / 360.0, width, wraps)
    north = _near((np.asarray(lat, dtype=np.float64) - lat0) * height / 180.0, height, wraps_y)
    return east, north


def stroke_sheet(sheet=None):
    """The chart a continent or region stroke is measured on: ``sheet`` (a
    ``planar_grid.Sheet``), else the one being measured on, as
    (width_km, height_km, wraps, wraps_y); None on a globe or a disc. A
    doughnut paints on its rectangular chart, as its World map does."""
    if sheet is None:
        from .planar_grid import current_sheet
        sheet = current_sheet()
    if sheet is None:
        return None
    return (float(sheet.width_km), float(sheet.height_km), bool(sheet.wraps), bool(sheet.wraps_y))


def offsets(grid, lat, lon):
    """The signed distances east and north from the dab, in chart km."""
    x, y = grid.frame_point(lat, lon)
    return (_near(grid.x2d_km - x, grid.width_km, grid.wraps),
            _near(grid.y2d_km - y, grid.height_km, grid.wraps_y))


def turned(grid, params):
    from .landform_stamps import turn_km
    lat, lon, _ = params["nodes"][0]
    return turn_km(*offsets(grid, lat, lon), params["bearing_deg"])


def stamp_frame(grid, params):
    right, up = turned(grid, params)
    ex, ey = params["stamp_extent"]
    return right / (params["radius_km"] * ex), up / (params["radius_km"] * ey)


def segments(grid, nodes, reach):
    """Yield just the cells in each expanded segment box. Unwrap around
    its midpoint so a stroke crossing a join paints both margins."""
    for a, b in zip(nodes, nodes[1:] or nodes):
        x, y = grid.frame_point(*a[:2])
        dx = _near((b[1] - a[1]) * grid.width_km / 360, grid.width_km, grid.wraps)
        dy = _near((b[0] - a[0]) * grid.height_km / 180, grid.height_km, grid.wraps_y)
        east = _near(grid.x_km - (x + dx / 2), grid.width_km, grid.wraps)
        north = _near(grid.y_km - (y + dy / 2), grid.height_km, grid.wraps_y)
        rows = np.flatnonzero(np.abs(north) <= reach + abs(dy) / 2)
        cols = np.flatnonzero(np.abs(east) <= reach + abs(dx) / 2)
        if not rows.size or not cols.size:
            continue
        u = east[cols][None, :] + dx / 2
        v = north[rows][:, None] + dy / 2
        length2 = dx * dx + dy * dy
        along = np.clip((u * dx + v * dy) / length2, 0., 1.) if length2 else 0.
        distance = np.hypot(u - dx * along, v - dy * along)
        yield np.ix_(rows, cols), distance, along, dx * v - dy * u, a, b


def stroke_weights(grid, params):
    from .sculpt_stroke import MIN_PRESSURE_SIZE, cliff_face, cliff_face_km, falloff
    radius, mode = params["radius_km"], params["pressure"]
    weights = np.zeros((grid.h, grid.w))
    cliff = params["tool"] == "cliff"
    if cliff:
        signed = np.full_like(weights, np.inf)
        flip = -1 if params.get("side") == "right" else 1
    for cells, distance, along, cross, a, b in segments(grid, params["nodes"], radius):
        pressure = a[2] + (b[2] - a[2]) * along
        size = MIN_PRESSURE_SIZE + (1 - MIN_PRESSURE_SIZE) * pressure if mode in ("size", "both") else 1.
        weight = falloff(distance / (radius * size), params["hardness"])
        if mode in ("strength", "both"):
            weight *= pressure
        weights[cells] = np.maximum(weights[cells], weight)
        if cliff:
            held = signed[cells]
            side = np.where(cross >= 0, flip, -flip)
            signed[cells] = np.where(distance < np.abs(held), distance * side, held)
    if cliff:
        weights *= cliff_face(signed, cliff_face_km(grid, radius))
    weights[~grid.inside] = 0
    return weights, 0, grid.h - 1
