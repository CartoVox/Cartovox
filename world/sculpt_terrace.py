"""Slope reconstruction and height quantisation for staged terrain edits."""
from __future__ import annotations

import math
from collections.abc import Mapping

import numpy as np

from .ui_text import Text

TOOLS = ("deterrace", "reterrace")
LEVEL_EPSILON_M = 0.05
# Bounded by the fine-map tile halo, so tiles can reconstruct the same tread.
TREAD_CELLS = 24


def quantise(height: np.ndarray, step_m: float, softness: float) -> np.ndarray:
    """Round to the nearest step, widening the riser as softness increases."""
    if softness == 1.0:
        return height
    level = height / step_m
    lower = np.floor(level)
    fraction = level - lower
    if softness == 0.0:
        return np.floor(level + 0.5) * step_m
    riser = np.clip((fraction - (1.0 - softness) / 2.0) / softness, 0.0, 1.0)
    eased = riser * riser * (3.0 - 2.0 * riser)
    return (lower + riser * softness + eased * (1.0 - softness)) * step_m


def _ramps(lines, change, votes, wrap, limit):
    """For each flat run bracketed by a downhill and uphill cell, put its
    ends halfway to the neighbouring levels and interpolate across its tread.
    A summit or basin has two flanks of the same sign and stays in place."""
    length = lines.shape[1]
    # Include a flank on both ends of a tread crossing the longitude seam.
    pad = min(limit, length - 1) if wrap else 0
    for start in range(0, len(lines), 32):
        band = lines[start:start + 32]
        field = np.pad(band, ((0, 0), (pad, pad)), mode="wrap") if pad else band
        width = field.shape[1]
        indices = np.arange(width)
        breaks = np.abs(np.diff(field, axis=1)) > LEVEL_EPSILON_M
        left = np.maximum.accumulate(np.where(breaks, indices[:-1], -1), axis=1)
        right = np.minimum.accumulate(np.where(breaks, indices[1:], width)[:, ::-1],
                                      axis=1)[:, ::-1]
        low = np.pad(left, ((0, 0), (1, 0)), constant_values=-1)[:, pad:pad + length]
        high = np.pad(right, ((0, 0), (0, 1)), constant_values=width)[:, pad:pad + length]
        a = np.take_along_axis(field, np.maximum(0, low), axis=1)
        b = np.take_along_axis(field, np.minimum(width - 1, high), axis=1)
        size = high - low - 1
        first, last = a - band, b - band
        bracketed = ((low >= 0) & (high < width) & (size >= 2) & (size <= limit)
                     & (a > 0) & (b > 0)
                     & (((first < -LEVEL_EPSILON_M) & (last > LEVEL_EPSILON_M))
                        | ((last < -LEVEL_EPSILON_M) & (first > LEVEL_EPSILON_M))))
        along = (np.arange(pad, pad + length) - low - 0.5) / np.maximum(size, 1)
        change[start:start + len(band)] += np.where(
            bracketed, 0.5 * (first + (last - first) * along), 0.0)
        votes[start:start + len(band)] += bracketed


def deterraced_ground(height: np.ndarray, *, wrap_x=False, wrap_y=False,
                       limit=TREAD_CELLS) -> np.ndarray:
    """Replace contour treads with ramps in one pass from the original field.

    Read both axes so a tread across a diagonal slope is reconstructed too.
    Leave the sea and the ring of land cells touching it at their exact heights.
    """
    z = np.asarray(height, dtype=np.float64)
    if min(z.shape) < 2:
        return z
    change = np.zeros(z.shape, dtype=np.float64)
    votes = np.zeros(z.shape, dtype=np.uint8)
    _ramps(z, change, votes, wrap_x, limit)
    _ramps(z.T, change.T, votes.T, wrap_y, limit)
    inland = z > 0.0
    land = inland.copy()
    for dy in (-1, 0, 1):
        for dx in (-1, 0, 1):
            if dx or dy:
                inland &= np.roll(land, (dy, dx), axis=(0, 1))
    if not wrap_x:
        inland[:, [0, -1]] = False
    if not wrap_y:
        inland[[0, -1], :] = False
    np.divide(change, votes, out=change, where=votes > 0)
    return np.where(inland, z + change, z)


def region_area(shape, sheet=None):
    """Keep the extent in its own plane, where polar and seam-crossing
    regions have ordinary outlines. The frame's padding is outside it."""
    from .flat_closer import sheet_record

    return {"lat": shape.lat0, "lon": (shape.lon0 + 180.0) % 360.0 - 180.0,
            **({"boxes": shape.boxes.tolist(), "reach_km": shape.reach_km}
               if shape.boxes is not None else {"outline_km": shape.outline_km.tolist()}),
            **({"sheet": sheet_record(sheet)} if sheet is not None else {})}


def validate_area(raw):
    from .planar_grid import Sheet
    from .region_maps import RegionShape

    if not isinstance(raw, Mapping):
        raise ValueError(Text("A whole-region pass needs its region outline"))
    try:
        lat, lon = float(raw["lat"]), float(raw["lon"])
        boxes = np.asarray(raw["boxes"], dtype=float) if "boxes" in raw else None
        outline = np.asarray(raw.get("outline_km", []), dtype=float)
        reach = raw.get("reach_km")
        if reach is not None:
            reach = float(reach)
        if not (math.isfinite(lat) and abs(lat) <= 90 and math.isfinite(lon)
                and abs(lon) <= 360 and (reach is None or math.isfinite(reach))):
            raise ValueError
        if boxes is not None:
            if boxes.ndim != 2 or boxes.shape[1] != 4 or not 0 < len(boxes) <= 16384:
                raise ValueError
            if not np.isfinite(boxes).all() or not ((boxes[:, 0] < boxes[:, 1])
                                                   & (boxes[:, 2] < boxes[:, 3])).all():
                raise ValueError
            x0, x1 = boxes[:, 0].min(), boxes[:, 1].max()
            y0, y1 = boxes[:, 2].min(), boxes[:, 3].max()
            outline = np.array([[x0, y0], [x1, y0], [x1, y1], [x0, y1]])
        if (outline.ndim != 2 or outline.shape[1] != 2 or not 3 <= len(outline) <= 1500
                or not np.isfinite(outline).all()):
            raise ValueError
        sheet = raw.get("sheet")
        if sheet is not None:
            w, h = float(sheet["width_km"]), float(sheet["height_km"])
            if not (0 < w < math.inf and 0 < h < math.inf):
                raise ValueError
            wraps = bool(sheet.get("wraps"))
            sheet = Sheet(w, h, wraps, bool(sheet.get("wraps_y", wraps)))
    except (KeyError, TypeError, ValueError, OverflowError) as exc:
        raise ValueError(Text("A whole-region pass needs its region outline")) from exc
    area = RegionShape(lat, lon, 1.0, outline, boxes=boxes, reach_km=reach)
    area.sheet = sheet
    return area


def area_mask(area, lat, lon, radius_km):
    from .frames import LAEAFrame

    frame = LAEAFrame(area.lat0, area.lon0, 1.0, 1, 1, radius_km, sheet=area.sheet)
    return area.contains(*frame.forward_km(lat, lon))
