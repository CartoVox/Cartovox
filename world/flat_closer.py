"""Closer maps of a flat world: region and continent maps on the sheet
(docs/design/flat-worlds.md section 14).

The region and continent engines frame their maps on an equal-area plane
centred on the map and read the world through it (world/frames.py
``LAEAFrame``). A flat world needs no projection: its sheet is the plane.
While :func:`world.planar_grid.measuring` holds a flat world's sheet, every
frame the engines make is a window of the sheet (straight km from the
map's centre, frame degrees read linearly, the sheet's edge repeated past
a sheet that is not a torus), the world's grid is the sheet's own
(world/field_source.py), and a world cell's area is the sheet's. So the
engines' steps run unchanged on a flat world: terrain, geology, the climate
read down from the world's, the water, the surface and the peoples, nested
2, 4 and 8 times finer exactly as on a globe.

This module holds what puts a flat world's closer maps on the sheet:

* :func:`on_sheet` runs one tile inside the sheet's measure (a tile worker
  is a fresh process and has no measure of its own);
* :func:`sheet_for` is the sheet of a world's folder, or None;
* :func:`measured` runs a call inside a world's measure.
"""

from __future__ import annotations

from typing import Any, Callable, Mapping

from .planar_grid import Sheet, measuring, sheet_of


def sheet_for(world_dir: str | None) -> Sheet | None:
    """The sheet of the flat world in ``world_dir``, or None for a globe or
    a disc (one read of its saved settings)."""
    if not world_dir:
        return None
    return sheet_of(world_dir)


def on_sheet(sheet: Sheet, runner: Callable[[Mapping[str, Any]], Any],
             task: Mapping[str, Any]) -> Any:
    """Build one tile (``runner(task)``) on the flat world's sheet. A
    module-level function, so a tile worker process can be handed it."""
    with measuring(sheet):
        return runner(task)


def measured(world_dir: str | None, call: Callable[..., Any], *args: Any, **kwargs: Any) -> Any:
    """``call(*args, **kwargs)`` measured on the world's sheet when it is a
    flat world; on a globe or a disc, exactly the call."""
    with measuring(sheet_for(world_dir)):
        return call(*args, **kwargs)


# ---------------------------------------------------------------------------
# Framing on the sheet
# ---------------------------------------------------------------------------

import math  # noqa: E402

import numpy as np  # noqa: E402

#: A landmass of a flat world is a continent (and gets a continent map) from
#: the globe's two million km², or from this share of the sheet on a sheet
#: too small to hold one that large.
CONTINENT_SHEET_SHARE = 0.04


def _columns_span(grid, cols) -> tuple:
    """The first column and the count of the shortest run of columns that
    holds ``cols``: straight across a sheet, the shorter way round a torus."""
    from .continents import lon_span
    if not getattr(grid, "wraps", False):
        return int(np.min(cols)), int(np.max(cols)) - int(np.min(cols)) + 1
    occupied = np.zeros(grid.w, dtype=bool)
    occupied[np.asarray(cols)] = True
    span = lon_span(occupied)
    step = 360.0 / grid.w
    return (int(round((span["west"] + 180.0) / step)) % grid.w,
            int(round(span["lon_span_deg"] / step)))


def _rows_span(grid, rows) -> tuple:
    """As :func:`_columns_span`, down the sheet (a torus joins north and south)."""
    if not getattr(grid, "wraps_y", grid.wraps):
        return int(np.min(rows)), int(np.max(rows)) - int(np.min(rows)) + 1
    from .continents import lon_span
    occupied = np.zeros(grid.h, dtype=bool)
    occupied[np.asarray(rows)] = True
    span = lon_span(occupied)
    step = 360.0 / grid.h
    return (int(round((span["west"] + 180.0) / step)) % grid.h,
            int(round(span["lon_span_deg"] / step)))


def box_centre(grid, mask) -> tuple:
    """Frame degrees (lat, lon) of the middle of the box holding ``mask``'s
    cells on the sheet: a flat map has no stretch to keep small, so its
    frame is centred on the land's own box."""
    rows, cols = np.nonzero(np.asarray(mask, dtype=bool))
    r0, nr = _rows_span(grid, rows)
    c0, nc = _columns_span(grid, cols)
    row = (r0 + nr / 2.0) % grid.h if getattr(grid, "wraps_y", grid.wraps) else r0 + nr / 2.0
    col = (c0 + nc / 2.0) % grid.w if getattr(grid, "wraps", False) else c0 + nc / 2.0
    return 90.0 - row * 180.0 / grid.h, -180.0 + col * 360.0 / grid.w


def continent_bounds(grid, labels, landmass_rows) -> list:
    """``continent_bounds`` (world/continents.py) for a flat world: its
    landmasses large enough to be continents, in number order, measured on
    the sheet (cells of one size, the box's edges in frame degrees)."""
    from .analysis import CONTINENT_MIN_AREA_KM2
    labels = np.asarray(labels)
    cell_km2 = float(grid.cell_km) ** 2
    sheet_km2 = float(grid.width_km) * float(grid.height_km)
    least = min(CONTINENT_MIN_AREA_KM2, CONTINENT_SHEET_SHARE * sheet_km2)
    out = []
    numbers = sorted(int(row.get("id") or index)
                     for index, row in enumerate(landmass_rows or (), 1)
                     if isinstance(row, Mapping))
    dlat, dlon = 180.0 / grid.h, 360.0 / grid.w
    for number in numbers:
        rows, cols = np.nonzero(labels == number)
        area = rows.size * cell_km2
        if rows.size == 0 or area < least:
            continue
        lat, lon = box_centre(grid, labels == number)
        r0, nr = _rows_span(grid, rows)
        c0, nc = _columns_span(grid, cols)
        west = -180.0 + c0 * dlon
        east = (west + nc * dlon + 180.0) % 360.0 - 180.0 if nc < grid.w else 180.0
        out.append({"number": number, "id": f"L{number}", "label": number,
                    "area_km2": round(area, 1), "cells": int(rows.size),
                    "centroid_lat": round(float(lat), 6), "centroid_lon": round(float(lon), 6),
                    "north": round(90.0 - r0 * dlat, 6),
                    "south": round(90.0 - (r0 + nr) * dlat, 6),
                    "west": round(west, 6), "east": round(east, 6),
                    "lon_span_deg": round(nc * dlon, 6),
                    "crosses_date_line": bool(east < west), "encircles": nc >= grid.w})
    return out


def sheet_shape(extent: Mapping[str, Any], sheet: Sheet, radius_km: float):
    """A region's extent (``region_maps.clean_extent``: a rectangle, a centre
    and size or a drawn shape, in frame degrees) on a flat world's sheet: a
    ``RegionShape`` centred on its box, its outline straight km from there.
    Past the edge of a sheet that is not a torus the outline is held to the
    sheet; a region is at most the whole sheet."""
    from .region_maps import (KM_PER_MILE, OUTLINE_SAMPLES, RegionError, RegionShape,
                              _outline)
    kind = extent["kind"]
    if kind in ("centre", "center"):
        scale = KM_PER_MILE if extent["unit"] == "mi" else 1.0
        half_w = min(extent["width"] * scale, sheet.width_km) / 2.0
        half_h = min(extent["height"] * scale, sheet.height_km) / 2.0
        lat0, lon0 = float(extent["lat"]), float(extent["lon"])
        outline = np.array([[-half_w, half_h], [half_w, half_h], [half_w, -half_h],
                            [-half_w, -half_h]])
        latlon = None
    else:
        if kind == "rectangle":
            west, east = float(extent["west"]), float(extent["east"])
            south, north = float(extent["south"]), float(extent["north"])
            if east <= west and not sheet.wraps:
                if west == east:
                    # All the way across the sheet.
                    west, east = -180.0, 180.0
                else:
                    west, east = east, west
            span = (east - west) % 360.0 or 360.0
            n = OUTLINE_SAMPLES // 4
            t = np.arange(n) / n
            lat = np.concatenate([np.full(n, north), north + (south - north) * t,
                                  np.full(n, south), south + (north - south) * t])
            lon = np.concatenate([west + span * t, np.full(n, west + span),
                                  west + span * (1.0 - t), np.full(n, west)])
        else:
            lat, lon = _outline(extent)
            lon = np.asarray(lon, dtype=float)
            # A drawn shape's edges are straight on the sheet, unwrapped from
            # its first corner on a torus.
            if sheet.wraps:
                lon = lon[0] + (lon - lon[0] + 180.0) % 360.0 - 180.0
        lat, lon = np.asarray(lat, dtype=float), np.asarray(lon, dtype=float)
        lat0 = 0.5 * (float(lat.min()) + float(lat.max()))
        lon0 = 0.5 * (float(lon.min()) + float(lon.max()))
        x = (lon - lon0) / 360.0 * sheet.width_km
        y = (lat - lat0) / 180.0 * sheet.height_km
        outline = np.stack([x, y], axis=1)
        lon = (lon + 180.0) % 360.0 - 180.0
        latlon = np.stack([lat, lon], axis=1)
        lon0 = (lon0 + 180.0) % 360.0 - 180.0
    if not sheet.wraps:
        # Held to the sheet: the box's centre within it, the outline no
        # farther than its edges.
        lat0 = min(max(lat0, -90.0), 90.0)
        lon0 = min(max(lon0, -180.0), 180.0)
        cx, cy = sheet.forward_km(lat0, lon0)
        outline = np.stack([
            np.clip(outline[:, 0], -sheet.width_km / 2.0 - cx, sheet.width_km / 2.0 - cx),
            np.clip(outline[:, 1], -sheet.height_km / 2.0 - cy, sheet.height_km / 2.0 - cy),
        ], axis=1)
    if sheet.wraps and not sheet.wraps_y:
        cy = lat0 / 180 * sheet.height_km
        outline[:, 1] = np.clip(outline[:, 1], -sheet.height_km / 2 - cy, sheet.height_km / 2 - cy)
    x0, x1 = float(outline[:, 0].min()), float(outline[:, 0].max())
    y0, y1 = float(outline[:, 1].min()), float(outline[:, 1].max())
    if x1 - x0 <= 0.0 or y1 - y0 <= 0.0:
        raise RegionError("The region lies off the flat world's sheet")
    shape = RegionShape(lat0, lon0, radius_km, outline, outline_latlon=latlon)
    shape.sheet = sheet
    return shape


def landmass_rows(rows) -> list:
    """A flat world's summary ``landmasses`` rows as the continents read a
    globe's: the label is the number its cells carry in ``landmass_id``
    (the flat summary names it ``L<n>``)."""
    out = []
    for index, row in enumerate(rows or (), 1):
        if not isinstance(row, Mapping):
            continue
        number = int(row.get("id") or index)
        out.append({**row, "rank": number, "label": number})
    return out


def missing_figures(world_dir: str | None) -> frozenset:
    """The closer maps' figure views (world/continent_catalog.py
    ``FIGURES``) a flat world cannot draw: those whose field it does not
    save (its currents are its own, it has no tides). Nothing on a globe or
    a disc, whose listing is what it always was."""
    if sheet_for(world_dir) is None:
        return frozenset()
    from .continent_catalog import FIGURES
    from .field_source import WorldFieldSource
    saved = WorldFieldSource(world_dir).available()
    return frozenset(view for view, row in FIGURES.items()
                     if row.get("field") and row["field"] not in saved)


def sheet_record(sheet: Sheet) -> dict:
    """A sheet as the browser and a region's record keep it."""
    return {"width_km": round(sheet.width_km, 6), "height_km": round(sheet.height_km, 6),
            "wraps": bool(sheet.wraps), **({"wraps_y": False} if sheet.wraps != sheet.wraps_y else {})}


def with_sheet(frame, described: dict) -> dict:
    """A frame's description for the browser, with its flat world's sheet
    when it is a window of one (web/map-projection-laea.js then places
    points on it straight, with no projection)."""
    sheet = getattr(frame, "sheet", None)
    if sheet is not None:
        described = {**described, "sheet": sheet_record(sheet)}
    return described


def sheet_facts(frame) -> dict | None:
    """What an export of a closer map says of its frame on a flat world:
    no projection, the map's middle in km east and north of the sheet's
    middle, and the sheet. None on a globe or a disc."""
    sheet = getattr(frame, "sheet", None)
    if sheet is None:
        return None
    x, y = sheet.forward_km(frame.lat0, frame.lon0)
    return {"projection": "flat_sheet", "centre_km": [round(float(x), 3), round(float(y), 3)],
            "sheet": sheet_record(sheet)}


def sheet_centres(sheet: Sheet, spacing_km: float, width_km: float = 0.0,
                  height_km: float = 0.0) -> tuple:
    """Window centres for a region world's search on a flat world's sheet,
    as frame degrees (lat, lon): a lattice ``spacing_km`` apart, each row
    offset by half a step, kept a half window inside a sheet that is not a
    torus (a window there would lie partly off the world)."""
    spacing = max(float(spacing_km), 1e-6)
    half_w = 0.0 if sheet.wraps else min(width_km / 2.0, sheet.width_km / 2.0)
    half_h = 0.0 if sheet.wraps_y else min(height_km / 2.0, sheet.height_km / 2.0)
    ys = np.arange(-sheet.height_km / 2.0 + half_h + spacing / 2.0,
                   sheet.height_km / 2.0 - half_h, spacing)
    if ys.size == 0:
        ys = np.array([0.0])
    lats, lons = [], []
    for k, y in enumerate(ys):
        offset = (k % 2) * spacing / 2.0
        xs = np.arange(-sheet.width_km / 2.0 + half_w + spacing / 2.0 + offset,
                       sheet.width_km / 2.0 - half_w, spacing)
        if xs.size == 0:
            xs = np.array([0.0])
        lat, lon = sheet.inverse_km(xs, np.full(xs.shape, y))
        lats.append(lat)
        lons.append(lon)
    return np.concatenate(lats), np.concatenate(lons)


def on_world_sheet(at: int = 0):
    """A decorator: the function, whose argument ``at`` is a world's folder,
    runs measured on that world's sheet when it is a flat world (a region
    world on a flat host read by the Library or a route that is not one of
    the closer maps'). On a globe or a disc it is the function."""
    import functools

    def wrap(function):
        @functools.wraps(function)
        def measured_call(*args, **kwargs):
            world_dir = args[at] if len(args) > at else kwargs.get("world_dir")
            with measuring(sheet_for(world_dir)):
                return function(*args, **kwargs)
        return measured_call
    return wrap
