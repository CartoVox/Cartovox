"""A sharpened window on a curved World map (web/map-sharpen.js).

A window's plate is drawn on the World map's latitude and longitude, as the
Stretched map lays them out. Every other World-map projection is that same
sheet warped (world/presentation.py ``project_image``): each pixel of the
curved sheet reads the flat sheet at the latitude and longitude its
projection puts there (``inverse_fraction``). A plate is warped the same
way, only over the part of the curved sheet the window covers, and its coast
and rivers, which are lines, are carried point by point (``forward_fraction``).

Where a projection cuts the globe (the two disks' rim, a butterfly's or the
icosahedron's cut edges), a window across the cut lies in two places on the
sheet. It is drawn as one piece in each: a box round each part of the window
that lies together on the sheet.

Nothing here writes: pieces are returned as PNG bytes and lines.
"""

from __future__ import annotations

import io
import math
from typing import Any, Dict, List, Mapping, Sequence, Tuple

import numpy as np

#: Points along each side of a window projected to find its pieces.
SAMPLES = 33
#: Two neighbouring samples further apart on the sheet than this many times
#: their usual spacing lie on either side of a cut.
CUT_FACTOR = 6.0
#: The widest piece drawn, in pixels.
MAX_PIECE_PX = 4096
#: A line's step on the sheet more than this many times its usual step
#: crosses a cut: the line is broken there.
LINE_JUMP = 8.0


def flat(projection: str, centre_lon: float) -> bool:
    """Whether the World map is the Stretched map, unturned: a plate lies on
    it as drawn."""
    return projection == "equirectangular" and not float(centre_lon or 0.0)


def _turned(lon, centre_lon: float):
    """Longitude on the sheet of a meridian, the sheet opened at ``centre_lon``."""
    return (np.asarray(lon, dtype=float) - float(centre_lon) + 180.0) % 360.0 - 180.0


def to_sheet(projection: str, centre_lon: float, lat, lon) -> Tuple[np.ndarray, np.ndarray]:
    """Sheet fractions (x right, y down) of latitudes and longitudes."""
    from .presentation import forward_fraction
    fx, fy = forward_fraction(projection, _turned(lon, centre_lon), lat)
    return np.asarray(fx, dtype=float), np.asarray(fy, dtype=float)


def pieces(projection: str, centre_lon: float, extent: Sequence[float]) -> List[List[float]]:
    """The boxes ``[fx0, fy0, fx1, fy1]`` on the sheet the window
    ``extent`` (north, south, west, east) covers, one for each part of it
    that lies together there."""
    north, south, west, east = (float(value) for value in extent)
    lat = np.linspace(north, south, SAMPLES)
    lon = np.linspace(west, east, SAMPLES)
    glon, glat = np.meshgrid(lon, lat)
    fx, fy = to_sheet(projection, centre_lon, glat, glon)
    ok = np.isfinite(fx) & np.isfinite(fy)
    # Neighbours joined unless the sheet tears them apart.
    steps = [np.hypot(np.diff(fx, axis=axis), np.diff(fy, axis=axis)) for axis in (0, 1)]
    usual = np.nanmedian(np.concatenate([step[np.isfinite(step)].ravel() for step in steps]
                                        or [np.array([1e-3])]))
    limit = CUT_FACTOR * max(float(usual), 1e-6)
    label = np.where(ok, np.arange(ok.size).reshape(ok.shape), -1)
    parent = list(range(ok.size))

    def root(k):
        while parent[k] != k:
            parent[k] = parent[parent[k]]
            k = parent[k]
        return k

    for axis, step in enumerate(steps):
        near = np.isfinite(step) & (step <= limit)
        for r, c in zip(*np.nonzero(near)):
            a = label[r, c]
            b = label[r + 1, c] if axis == 0 else label[r, c + 1]
            if a >= 0 and b >= 0:
                parent[root(a)] = root(b)
    groups: Dict[int, List[int]] = {}
    for k in label[ok].ravel():
        groups.setdefault(root(int(k)), []).append(int(k))
    pad = float(usual)
    boxes = []
    for members in sorted(groups.values(), key=len, reverse=True):
        x, y = fx.ravel()[members], fy.ravel()[members]
        boxes.append([max(0.0, float(x.min()) - pad), max(0.0, float(y.min()) - pad),
                      min(1.0, float(x.max()) + pad), min(1.0, float(y.max()) + pad)])
    return boxes


def piece_size(projection: str, box: Sequence[float], sheet_px: int) -> Tuple[int, int]:
    """A piece's pixels: the box's share of a sheet ``sheet_px`` wide, at
    most MAX_PIECE_PX across."""
    from .presentation import sheet_aspect
    width = (box[2] - box[0]) * sheet_px
    height = (box[3] - box[1]) * sheet_px / sheet_aspect(projection)
    shrink = min(1.0, MAX_PIECE_PX / max(width, height, 1.0))
    return max(2, int(round(width * shrink))), max(2, int(round(height * shrink)))


def warp(plate: bytes, extent: Sequence[float], projection: str, centre_lon: float,
         box: Sequence[float], size: Tuple[int, int]) -> bytes:
    """The flat plate (PNG over ``extent``) drawn on the sheet's ``box`` at
    ``size`` pixels, clear wherever the window does not reach: each pixel
    reads the plate at the latitude and longitude the projection puts there,
    between its pixels, as the World map's own warp reads its sheet
    (projection ``_sample_projection_row``)."""
    from PIL import Image

    from .presentation import inverse_fraction

    north, south, west, east = (float(value) for value in extent)
    with Image.open(io.BytesIO(plate)) as image:
        source = np.asarray(image.convert("RGBA"), dtype=np.float32)
    height, width = source.shape[:2]
    out_w, out_h = int(size[0]), int(size[1])
    fx = box[0] + (np.arange(out_w) + 0.5) / out_w * (box[2] - box[0])
    fy = box[1] + (np.arange(out_h) + 0.5) / out_h * (box[3] - box[1])
    gx, gy = np.meshgrid(fx, fy)
    lon, lat, valid = inverse_fraction(projection, gx, gy)
    lon = np.asarray(lon, dtype=float) + float(centre_lon)
    # Longitude east of the window's west edge, the short way round.
    east_of = (lon - west) % 360.0
    x = east_of / max(east - west, 1e-9) * width - 0.5
    y = (north - np.asarray(lat, dtype=float)) / max(north - south, 1e-9) * height - 0.5
    inside = (np.asarray(valid, dtype=bool) & (x >= -0.5) & (x <= width - 0.5)
              & (y >= -0.5) & (y <= height - 0.5))
    x = np.clip(x, 0.0, width - 1.0)
    y = np.clip(y, 0.0, height - 1.0)
    x0 = np.floor(x).astype(np.int64)
    y0 = np.floor(y).astype(np.int64)
    x1 = np.minimum(x0 + 1, width - 1)
    y1 = np.minimum(y0 + 1, height - 1)
    wx = (x - x0)[..., None]
    wy = (y - y0)[..., None]
    top = source[y0, x0] * (1.0 - wx) + source[y0, x1] * wx
    bottom = source[y1, x0] * (1.0 - wx) + source[y1, x1] * wx
    drawn = top * (1.0 - wy) + bottom * wy
    drawn[~inside] = 0.0
    buffer = io.BytesIO()
    Image.fromarray(np.clip(np.rint(drawn), 0, 255).astype(np.uint8), "RGBA").save(
        buffer, format="PNG", compress_level=4)
    return buffer.getvalue()


def _points(d: str) -> List[np.ndarray]:
    """An SVG path of M and L steps (map_tiles ``_path``) as its runs."""
    runs: List[List[Tuple[float, float]]] = []
    for token in d.replace("M", " M").replace("L", " L").split():
        kind, numbers = token[0], token[1:]
        try:
            x, y = (float(value) for value in numbers.split(","))
        except ValueError:
            continue
        if kind == "M" or not runs:
            runs.append([])
        runs[-1].append((x, y))
    return [np.asarray(run, dtype=float) for run in runs if len(run) >= 2]


def warp_paths(paths: Sequence[Mapping[str, Any]], flat_size: Tuple[float, float],
               extent: Sequence[float], projection: str, centre_lon: float,
               box: Sequence[float], size: Tuple[int, int]) -> List[Dict[str, Any]]:
    """The plate's lines (in its flat pixels, ``flat_size``) carried onto the
    piece: each point to the latitude and longitude it stands for, then onto
    the sheet; a line is broken where it crosses a cut or leaves the piece."""
    from .map_tiles import _path
    from .presentation import seam_breaks

    north, south, west, east = (float(value) for value in extent)
    flat_w, flat_h = float(flat_size[0]), float(flat_size[1])
    out = []
    for path in paths:
        pieces_d = []
        for run in _points(str(path.get("d") or "")):
            lon = west + run[:, 0] / flat_w * (east - west)
            lat = north - run[:, 1] / flat_h * (north - south)
            fx, fy = to_sheet(projection, centre_lon, lat, lon)
            px = (fx - box[0]) / max(box[2] - box[0], 1e-12) * size[0]
            py = (fy - box[1]) / max(box[3] - box[1], 1e-12) * size[1]
            ok = (np.isfinite(px) & np.isfinite(py) & (fx >= box[0]) & (fx <= box[2])
                  & (fy >= box[1]) & (fy <= box[3]))
            steps = np.hypot(np.diff(fx), np.diff(fy))
            usual = np.nanmedian(steps) if np.isfinite(steps).any() else 0.0
            # A long step, or one between faces the sheet has parted.
            jump = (~(steps <= LINE_JUMP * max(float(usual), 1e-7))
                    | seam_breaks(projection, _turned(lon, centre_lon), lat))
            start = 0
            for k in range(1, len(run) + 1):
                broken = k == len(run) or not ok[k] or not ok[k - 1] or jump[k - 1]
                if broken:
                    segment = np.stack([px[start:k], py[start:k]], axis=-1)[ok[start:k]]
                    if len(segment) >= 2:
                        pieces_d.append(_path(segment))
                    start = k
        if pieces_d:
            out.append({**path, "d": " ".join(pieces_d)})
    return out
