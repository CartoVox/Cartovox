"""A continent or region map in another projection (docs/continent-maps.md, C7).

The map itself is drawn on its Lambert azimuthal equal-area frame. Its
projections folder offers three more sheets of any view, each a whole
picture reprojected from that frame:

* **Albers equal-area conic**, its standard parallels a sixth of the way in
  from the frame's southern and northern edges;
* **equirectangular**, centred on the map, its longitudes shortened by the
  cosine of the centre's latitude so the middle of the map is true;
* **a globe**, orthographic, centred on the map: the map in its place on
  the planet, the rest of the world drawn plainly at world detail.

Every pixel is read back to latitude and longitude, then to its place on the
frame's picture (``large_maps.raster_tiles``, the export's own pixels) and
sampled between pixels. Past the frame the world's own land and sea show,
plainly; past the globe's edge the sheet is clear. A graticule every ten
degrees helps read it.

Nothing here writes: the sheet is returned as PNG bytes.
"""

from __future__ import annotations

import io
import math
from typing import Any, Dict, Optional, Tuple

import numpy as np

PROJECTIONS = ("albers", "equirectangular", "orthographic")
#: The sheet's long side, in pixels: the default and the most asked for.
DEFAULT_PX = 1600
MAX_PX = 4096
#: The frame's picture is drawn this much finer than the sheet, so the
#: reprojection samples between pixels without blurring.
OVERSAMPLE = 1.25
GRATICULE_DEG = 10.0
GRATICULE_INK = np.array((40.0, 52.0, 64.0))
SPACE = (0, 0, 0, 0)


# ---------------------------------------------------------------------------
# The projections, on a unit sphere
# ---------------------------------------------------------------------------

class Projection:
    """Forward and inverse of one projection about the map's centre."""

    def __init__(self, kind: str, lat0: float, lon0: float, lat_range: Tuple[float, float]):
        if kind not in PROJECTIONS:
            raise ValueError("a projection is one of " + ", ".join(PROJECTIONS))
        self.kind = kind
        self.lat0 = math.radians(lat0)
        self.lon0 = math.radians(lon0)
        if kind == "albers":
            low, high = (math.radians(v) for v in lat_range)
            span = high - low
            p1, p2 = low + span / 6.0, high - span / 6.0
            n = (math.sin(p1) + math.sin(p2)) / 2.0
            # A map astride the equator: a gentle cone rather than none.
            if abs(n) < 0.05:
                n = math.copysign(0.05, n if n else (self.lat0 or 1.0))
            self.n = n
            self.c = math.cos(p1) ** 2 + 2.0 * n * math.sin(p1)
            self.rho0 = math.sqrt(max(self.c - 2.0 * n * math.sin(self.lat0), 0.0)) / n
        if kind == "equirectangular":
            self.k = max(math.cos(self.lat0), 0.2)

    def _dlon(self, lon):
        return (lon - self.lon0 + math.pi) % (2.0 * math.pi) - math.pi

    def forward(self, lat_deg, lon_deg):
        lat = np.radians(np.asarray(lat_deg, dtype=float))
        lon = np.radians(np.asarray(lon_deg, dtype=float))
        d = self._dlon(lon)
        if self.kind == "equirectangular":
            return d * self.k, lat
        if self.kind == "albers":
            rho = np.sqrt(np.maximum(self.c - 2.0 * self.n * np.sin(lat), 0.0)) / self.n
            theta = self.n * d
            return rho * np.sin(theta), self.rho0 - rho * np.cos(theta)
        x = np.cos(lat) * np.sin(d)
        y = math.cos(self.lat0) * np.sin(lat) - math.sin(self.lat0) * np.cos(lat) * np.cos(d)
        return x, y

    def inverse(self, x, y):
        """(lat, lon) in degrees; NaN where the projection does not reach."""
        x = np.asarray(x, dtype=float)
        y = np.asarray(y, dtype=float)
        if self.kind == "equirectangular":
            lat, lon = y, x / self.k + self.lon0
            bad = (np.abs(lat) > math.pi / 2) | (np.abs(x / self.k) > math.pi)
        elif self.kind == "albers":
            sign = 1.0 if self.n > 0 else -1.0
            rho = sign * np.hypot(x, self.rho0 - y)
            theta = np.arctan2(sign * x, sign * (self.rho0 - y))
            value = (self.c - (rho * self.n) ** 2) / (2.0 * self.n)
            lat = np.arcsin(np.clip(value, -1.0, 1.0))
            lon = self.lon0 + theta / self.n
            bad = (np.abs(value) > 1.0) | (np.abs(theta / self.n) > math.pi)
        else:
            rho = np.hypot(x, y)
            c = np.arcsin(np.clip(rho, 0.0, 1.0))
            safe = np.where(rho > 0, rho, 1.0)
            lat = np.arcsin(np.clip(np.cos(c) * math.sin(self.lat0)
                                    + y * np.sin(c) * math.cos(self.lat0) / safe, -1.0, 1.0))
            lat = np.where(rho > 0, lat, self.lat0)
            lon = self.lon0 + np.arctan2(x * np.sin(c), rho * np.cos(c) * math.cos(self.lat0)
                                         - y * np.sin(c) * math.sin(self.lat0))
            bad = rho > 1.0
        lat_deg = np.where(bad, np.nan, np.degrees(lat))
        lon_deg = np.where(bad, np.nan, (np.degrees(lon) + 180.0) % 360.0 - 180.0)
        return lat_deg, lon_deg


def sheet_box(projection: Projection, frame) -> Tuple[float, float, float, float]:
    """The projected box (x0, x1, y0, y1) the sheet shows: the frame's
    whole reach, or the whole globe."""
    if projection.kind == "orthographic":
        return -1.02, 1.02, -1.02, 1.02
    step = max(1, max(frame.w, frame.h) // 200)
    lat = np.asarray(frame.lat_deg)[::step, ::step]
    lon = np.asarray(frame.lon_deg)[::step, ::step]
    keep = np.isfinite(lat) & np.isfinite(lon)
    x, y = projection.forward(lat[keep], lon[keep])
    pad_x = 0.03 * (x.max() - x.min())
    pad_y = 0.03 * (y.max() - y.min())
    return x.min() - pad_x, x.max() + pad_x, y.min() - pad_y, y.max() + pad_y


# ---------------------------------------------------------------------------
# Drawing the sheet
# ---------------------------------------------------------------------------

def _bilinear(image: np.ndarray, px: np.ndarray, py: np.ndarray) -> np.ndarray:
    """``image`` (h, w, 3) at fractional pixel positions, edges clamped."""
    h, w = image.shape[:2]
    x = np.clip(px, 0.0, w - 1.0)
    y = np.clip(py, 0.0, h - 1.0)
    x0 = np.minimum(np.floor(x).astype(np.int64), max(w - 2, 0))
    y0 = np.minimum(np.floor(y).astype(np.int64), max(h - 2, 0))
    x1 = np.minimum(x0 + 1, w - 1)
    y1 = np.minimum(y0 + 1, h - 1)
    fx = (x - x0)[..., None]
    fy = (y - y0)[..., None]
    img = image.astype(np.float32)
    top = img[y0, x0] * (1 - fx) + img[y0, x1] * fx
    bottom = img[y1, x0] * (1 - fx) + img[y1, x1] * fx
    return top * (1 - fy) + bottom * fy


def _frame_picture(subject, view: str, season: Optional[str], long_px: int):
    """The view on the map's own frame, the export's pixels, and its layout."""
    from .large_maps import Layout, raster_tiles, view_fields
    layout = Layout(subject.frame, long_px, 1.0)
    names = view_fields(subject, view, season)
    picture = np.empty((layout.height, layout.width, 3), dtype=np.uint8)
    for y0, rows_px in layout.bands():
        for x0, tile in raster_tiles(subject, layout, view, season, y0, rows_px, names):
            picture[y0:y0 + rows_px, x0:x0 + tile.shape[1]] = tile
    return picture, layout


def _world_plain(world_dir: str, lat: np.ndarray, lon: np.ndarray, style: str) -> np.ndarray:
    """The world's land and sea at points, plainly, as the dynamic views'
    neutral ground is drawn."""
    from types import SimpleNamespace
    from .dynamic_map_paint import neutral_colours
    from .field_source import resample_global
    with np.load(f"{world_dir}/world_data.npz", allow_pickle=False) as data:
        arrays = {"elevation": np.asarray(data["elevation"], dtype=np.float32),
                  "land": np.asarray(data["land"], dtype=bool)}
    points = SimpleNamespace(lat_deg=lat, lon_deg=lon, radius_km=1.0)
    plain = resample_global(arrays, points)
    z = np.nan_to_num(plain["elevation"])
    return neutral_colours(z, plain["land"], np.full(z.shape, 0.75), style)


def render(subject, view: str, projection: str, *, long_px: int = DEFAULT_PX,
           season: Optional[str] = None) -> bytes:
    """One view of a continent or region map (a large-map ``subject``) as a
    PNG sheet in ``projection``."""
    from PIL import Image
    long_px = int(min(max(int(long_px), 256), MAX_PX))
    frame = subject.frame
    lat_all = np.asarray(frame.lat_deg)
    finite = np.isfinite(lat_all)
    lat_range = (float(np.min(lat_all[finite])), float(np.max(lat_all[finite])))
    proj = Projection(projection, frame.lat0, frame.lon0, lat_range)
    x0, x1, y0, y1 = sheet_box(proj, frame)
    if (x1 - x0) >= (y1 - y0):
        width, height = long_px, max(1, int(round(long_px * (y1 - y0) / (x1 - x0))))
    else:
        width, height = max(1, int(round(long_px * (x1 - x0) / (y1 - y0)))), long_px
    xs = x0 + (np.arange(width) + 0.5) / width * (x1 - x0)
    ys = y1 - (np.arange(height) + 0.5) / height * (y1 - y0)
    gx, gy = np.meshgrid(xs, ys)
    lat, lon = proj.inverse(gx, gy)
    reached = np.isfinite(lat) & np.isfinite(lon)

    picture, layout = _frame_picture(subject, view, season,
                                     int(min(MAX_PX, long_px * OVERSAMPLE)))
    fx, fy = frame.fractions(np.nan_to_num(lat), np.nan_to_num(lon))
    fx = np.where(reached, fx, np.nan)
    fy = np.where(reached, fy, np.nan)
    on_map = reached & np.isfinite(fx) & np.isfinite(fy) & (fx >= 0) & (fx <= 1) & (fy >= 0) & (fy <= 1)
    rgb = _world_plain(subject.world_dir, lat, lon, subject.map_style)
    if on_map.any():
        drawn = _bilinear(picture, np.nan_to_num(fx) * layout.width - 0.5,
                          np.nan_to_num(fy) * layout.height - 0.5)
        rgb = np.where(on_map[..., None], drawn, rgb)
    # The graticule, one pixel wide wherever a line of ten degrees passes.
    per_px_lat = np.abs(np.gradient(np.nan_to_num(lat), axis=0)) + np.abs(np.gradient(np.nan_to_num(lat), axis=1))
    per_px_lon = np.abs(np.gradient(np.nan_to_num(lon), axis=1)) + np.abs(np.gradient(np.nan_to_num(lon), axis=0))
    per_px_lon = np.minimum(per_px_lon, 5.0)
    near_lat = np.abs((lat + 90.0) % GRATICULE_DEG - GRATICULE_DEG / 2.0) >= GRATICULE_DEG / 2.0 - per_px_lat / 2.0
    near_lon = np.abs((lon + 180.0) % GRATICULE_DEG - GRATICULE_DEG / 2.0) >= GRATICULE_DEG / 2.0 - per_px_lon / 2.0
    lines = reached & (near_lat | near_lon)
    rgb = np.where(lines[..., None], rgb * 0.62 + GRATICULE_INK * 0.38, rgb)
    alpha = np.where(reached, 255, 0).astype(np.uint8)
    image = Image.fromarray(np.dstack([np.clip(rgb + 0.5, 0, 255).astype(np.uint8), alpha]), "RGBA")
    buffer = io.BytesIO()
    image.save(buffer, format="PNG", compress_level=4)
    return buffer.getvalue()


def describe() -> Dict[str, Any]:
    return {"projections": list(PROJECTIONS), "default_px": DEFAULT_PX, "max_px": MAX_PX}
