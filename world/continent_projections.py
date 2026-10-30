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


def _sheet(subject, projection: str, long_px: int):
    """The projection about the map, the projected box the sheet shows and
    the sheet's size in pixels."""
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
    return proj, (x0, x1, y0, y1), width, height


def sheet_point(subject, projection: str, sx: float, sy: float) -> Optional[Tuple[float, float]]:
    """Where a point of a sheet (fractions ``sx`` across, ``sy`` down) lies
    on the map's own frame, as fractions of it; None where the sheet shows
    the world beyond the map, or nothing. Readings are taken there."""
    proj, (x0, x1, y0, y1), _w, _h = _sheet(subject, projection, DEFAULT_PX)
    lat, lon = proj.inverse(x0 + float(sx) * (x1 - x0), y1 - float(sy) * (y1 - y0))
    if not (np.isfinite(lat) and np.isfinite(lon)):
        return None
    fx, fy = subject.frame.fractions(float(lat), float(lon))
    fx, fy = float(fx), float(fy)
    if not (np.isfinite(fx) and np.isfinite(fy) and 0.0 <= fx <= 1.0 and 0.0 <= fy <= 1.0):
        return None
    return fx, fy


def render(subject, view: str, projection: str, *, long_px: int = DEFAULT_PX,
           season: Optional[str] = None, labels: bool = True, code: str = "en") -> bytes:
    """One view of a continent or region map (a large-map ``subject``) as a
    PNG sheet in ``projection``: the map's names at its whole-map zoom
    (``labels``) and a caption naming the projection, in interface
    language ``code``."""
    from PIL import Image
    long_px = int(min(max(int(long_px), 256), MAX_PX))
    frame = subject.frame
    proj, (x0, x1, y0, y1), width, height = _sheet(subject, projection, long_px)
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
    to_px = _to_sheet(proj, (x0, x1, y0, y1), width, height)
    if labels:
        _draw_names(image, subject, to_px)
    _draw_caption(image, subject, proj, view, code)
    buffer = io.BytesIO()
    image.save(buffer, format="PNG", compress_level=4)
    return buffer.getvalue()


# ---------------------------------------------------------------------------
# Names and caption
# ---------------------------------------------------------------------------

NAME_INK = (36, 30, 24, 255)
HALO = (250, 247, 238, 255)


def _to_sheet(proj: Projection, box, width: int, height: int):
    x0, x1, y0, y1 = box

    def to_px(lat, lon):
        x, y = proj.forward(lat, lon)
        return ((np.asarray(x) - x0) / (x1 - x0) * width,
                (y1 - np.asarray(y)) / (y1 - y0) * height)
    return to_px


def _font(size: int, bold: bool = False):
    from .dynamic_map_paint import _region_label_font
    return _region_label_font(max(9, int(round(size))))


def whole_map_names(subject) -> list:
    """The names the map shows when it is seen whole (its shallowest label
    zoom), with their latitude and longitude, most important first."""
    try:
        placed = subject.labels()
    except (OSError, ValueError, KeyError):
        return []
    if not placed:
        return []
    record, shape = placed["placed"], placed["shape"]
    zooms = record.get("zooms") or [0]
    height, width = shape
    out = []
    for label in record.get("labels") or []:
        if label.get("zoom") != zooms[0] or not label.get("anchor"):
            continue
        col, row = label["anchor"]
        lat, lon = subject.frame.lonlat_at((float(col) + 0.5) / width, (float(row) + 0.5) / height)
        if not (np.isfinite(lat) and np.isfinite(lon)):
            continue
        out.append({**label, "lat": float(lat), "lon": float(lon)})
    out.sort(key=lambda row: (-float(row.get("priority") or 0), int(row.get("rank") or 9)))
    return out


def _draw_names(image, subject, to_px) -> None:
    """The map's names where they stand on the sheet, each with a halo, a
    place's with its mark; a name that would crowd another is left out."""
    from PIL import ImageDraw
    draw = ImageDraw.Draw(image)
    unit = max(image.width, image.height) / 1600.0
    taken = []
    for label in whole_map_names(subject):
        x, y = (float(v) for v in to_px(label["lat"], label["lon"]))
        if not (np.isfinite(x) and np.isfinite(y)):
            continue
        text = label["text"].upper() if label.get("upper") else label["text"]
        font = _font(min(float(label.get("size") or 12), 26.0) * unit * 1.3)
        left, top, right, bottom = draw.textbbox((0, 0), text, font=font, stroke_width=2)
        w, h = right - left, bottom - top
        mark = bool(label.get("mark"))
        tx, ty = (x + 5 * unit, y - h / 2) if mark else (x - w / 2, y - h / 2)
        box = (tx - 2, ty - 2, tx + w + 2, ty + h + 2)
        if box[0] < 0 or box[1] < 0 or box[2] > image.width or box[3] > image.height:
            continue
        if any(box[0] < b[2] and b[0] < box[2] and box[1] < b[3] and b[1] < box[3] for b in taken):
            continue
        taken.append(box)
        if mark:
            r = 2.6 * unit
            draw.ellipse((x - r, y - r, x + r, y + r), fill=NAME_INK, outline=HALO, width=1)
        draw.text((tx - left, ty - top), text, font=font, fill=NAME_INK, stroke_width=2,
                  stroke_fill=HALO)


TITLES = {"albers": "Albers equal-area conic", "equirectangular": "Equirectangular",
          "orthographic": "Globe centred on this map"}


def caption(subject, proj: Projection, view: str, code: str = "en") -> str:
    """What the sheet's corner says: its projection, and when the view is
    the world's, resampled, that it is drawn at world detail."""
    from .ui_text import Text, say
    lat = f"{abs(math.degrees(proj.lat0)):.1f}° {'N' if proj.lat0 >= 0 else 'S'}"
    lon = f"{abs(math.degrees(proj.lon0)):.1f}° {'E' if proj.lon0 >= 0 else 'W'}"
    parts = [say(Text("{projection}, centred {lat} {lon}",
                      projection=Text(TITLES[proj.kind]), lat=lat, lon=lon), code)]
    row = next((row for row in subject.views() if row["id"] == view), {})
    if row.get("detail") == "world":
        parts.append(say(Text("Drawn at world detail"), code))
    return " · ".join(parts)


def _draw_caption(image, subject, proj: Projection, view: str, code: str) -> None:
    from PIL import ImageDraw
    draw = ImageDraw.Draw(image)
    unit = max(image.width, image.height) / 1600.0
    font = _font(13 * unit)
    text = caption(subject, proj, view, code)
    left, top, right, bottom = draw.textbbox((0, 0), text, font=font)
    pad = 6 * unit
    x, y = 10 * unit, image.height - 10 * unit - (bottom - top) - 2 * pad
    draw.rectangle((x, y, x + right - left + 2 * pad, y + bottom - top + 2 * pad), fill=HALO)
    draw.text((x + pad - left, y + pad - top), text, font=font, fill=NAME_INK)


def describe() -> Dict[str, Any]:
    return {"projections": list(PROJECTIONS), "default_px": DEFAULT_PX, "max_px": MAX_PX}
