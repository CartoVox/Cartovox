"""The living world on a continent or region map (docs/region-worlds.md).

A continent map and a region map draw their ground on their own Lambert
azimuthal equal-area frame (world/continent_views.py, region_views.py). The
World map has more that moves: the weather year's radar loop and its storms
(world/weather_year.py, weather_events.py) and the Satellite look's clouds
and night side (world/satellite_clouds.py, satellite_overlays.py). This
module draws them on a map's frame, as pictures the viewer lays over its
tiles:

* **The radar loop.** The weather is the world's by nature: the climate is
  solved on the planet's cells, and a continent's or region's map adds no
  weather of its own. A frame of the year is resampled into the map's frame
  smoothly and conservatively (:func:`resample`): bilinear between the
  world cells' centres, then corrected so that the mean over the pixels in
  each world cell is that cell's own value (Tobler's pycnophylactic
  interpolation, J. Am. Stat. Assoc. 74:519, 1979). Sea-only
  layers keep to the map's own fine sea, and the ice edge is drawn on it;
  the coast and rivers are the map's own, drawn over the picture by the
  viewer.
* **Clouds** are the World map's: the same season's kinds of cloud, wind
  and storms, resampled as the radar is, and the same seeded cells read at
  the frame's own points on the sphere and its own pixel size, so a finer
  map shows cells (cumulus a few hundred metres across) the World sheet
  can only show as a haze; shadows fall from the same sun.
* **Night** is the same sun on the same date, at an hour of local solar time
  at the frame's centre, read at every pixel's latitude and longitude. The
  lights are the map's own places: a region's towns, villages, hamlets and
  castles and its roads; on a continent, the world's settlements and roads
  inside it. Each glows over its own ground, sized by its people.
* **The weather at a point**: the date the weather year is at, the season as
  the people there name it, the day's temperature (the planet's, moved by
  the map's own ground against the world's there, as a region journey's
  is), the rain, the wind and any storm near.

Pictures are drawn on a sheet at most :data:`SHEET_PX` pixels long, the
texture and night a band of rows at a time, and kept a while in memory;
nothing is written.
"""

from __future__ import annotations

import io
import math
import os
import threading
from collections import OrderedDict
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

#: How these pictures are drawn (web/continent-weather.js DRAWN follows it).
VERSION = 2
#: The long side of a picture over the frame, in pixels.
SHEET_PX = 1024
#: Rows of the sheet drawn at a time.
BAND_ROWS = 128
#: Correction passes of the conservative resampling; the slowest mode of the
#: residual shrinks by three quarters a pass.
RESAMPLE_PASSES = 12
#: A place's lights cover about this many km in radius per square root of a
#: thousand people (a town of 10,000 about 1.1 km), never less than
#: LIGHT_MIN_PX across a pixel.
LIGHT_KM = 0.35
LIGHT_MIN_PX = 1.3
#: People a region's place stands for when it keeps no count.
CLASS_RESIDENTS = {"city": 8000, "town": 1500, "village": 250, "hamlet": 50, "castle": 80}

_LOCK = threading.Lock()
#: Pictures and readings kept (about a megabyte each), and the sheets'
#: latitudes and longitudes (16 MB each), kept for fewer maps.
_KEPT: "OrderedDict[tuple, Any]" = OrderedDict()
KEPT = 24
_GEO: "OrderedDict[tuple, Any]" = OrderedDict()
GEO_KEPT = 2


def _keep(key, value, store=None, limit=KEPT):
    store = _KEPT if store is None else store
    with _LOCK:
        store[key] = value
        while len(store) > limit:
            store.popitem(last=False)
    return value


def _kept(key, store=None):
    store = _KEPT if store is None else store
    with _LOCK:
        if key in store:
            store.move_to_end(key)
            return store[key]
    return None


# ---------------------------------------------------------------------------
# The map: its frame and ground
# ---------------------------------------------------------------------------

class FrameMap:
    """A continent map (``number``) or a region map (``region`` at ``level``)
    as this module reads it: its frame, its fine ground and its places."""

    def __init__(self, world_dir: str, number: Optional[int] = None,
                 region: Optional[str] = None, level: str = "standard"):
        self.world_dir = os.path.realpath(world_dir)
        self.number = None if number is None else int(number)
        self.region = region
        self.level = level
        if region:
            from .region_views import catalogue_target
            self.target = catalogue_target(self.world_dir, region, level)
            self.key = ("region", self.world_dir, region, level, self.target.rev)
        else:
            from .continent_catalog import continent_target
            self.target = continent_target(self.world_dir, self.number)
            self.key = ("continent", self.world_dir, self.number, self.target.rev)
        self.frame = self.target.display
        # The ground bands read so far: one map drawn step after step (an
        # exported year, world/disc_sheet.py) reads its ground once.
        self._bands: Dict[Tuple[int, int], Dict[str, np.ndarray]] = {}

    def disc(self) -> Optional[Dict[str, Any]]:
        """The disc this map draws, when it is a disc world's own region
        (world/disc_worlds.py), else ``None``."""
        if not self.region:
            return None
        from .disc_worlds import disc_for_region
        return disc_for_region(self.world_dir, self.region)

    def shape(self) -> Tuple[int, int]:
        """The sheet's rows and columns: :data:`SHEET_PX` along its long side."""
        f = self.frame
        scale = SHEET_PX / float(max(f.w, f.h))
        return max(1, int(round(f.h * scale))), max(1, int(round(f.w * scale)))

    def geo(self) -> Tuple[np.ndarray, np.ndarray]:
        """Latitude and longitude (degrees) of every pixel of the sheet; NaN
        beyond the projection's reach."""
        held = _kept(self.key, _GEO)
        if held is not None:
            return held
        h, w = self.shape()
        fy = (np.arange(h) + 0.5) / h
        fx = (np.arange(w) + 0.5) / w
        lat, lon = self.frame.lonlat_at(*np.meshgrid(fx, fy))
        return _keep(self.key, (np.asarray(lat, dtype=np.float64), np.asarray(lon, dtype=np.float64)),
                     _GEO, GEO_KEPT)

    def ground(self, rows: slice) -> Dict[str, np.ndarray]:
        """The map's own land and heights under a band of the sheet's rows."""
        h, w = self.shape()
        f = self.frame
        scale = h / float(f.h)
        band = np.arange(h)[rows]
        held = self._bands.get((int(band[0]), len(band)))
        if held is not None:
            return held
        cell_rows = (band + 0.5) / scale - 0.5
        cell_cols = (np.arange(w) + 0.5) / scale - 0.5
        ground = self.target.ground(cell_rows, cell_cols, scale)
        self._bands[(int(band[0]), len(band))] = ground
        return ground

    def km_per_px(self) -> float:
        h, _w = self.shape()
        return self.frame.cell_km * self.frame.h / float(h)


def past_rim(fm: FrameMap, lat: np.ndarray) -> Optional[np.ndarray]:
    """The pixels of a disc's map past its rim, where there is no sky to
    draw; None on any other map."""
    disc = fm.disc()
    if disc is None:
        return None
    side = -1.0 if disc.get("face") == "back" else 1.0
    arc = np.radians(90.0 - side * np.nan_to_num(lat))
    return 2.0 * float(disc["globe_radius_km"]) * np.sin(arc / 2.0) > float(disc["rim_km"])


def frame_map(world_dir: str, number: Any = None, region: Any = None,
              level: str = "standard") -> FrameMap:
    return FrameMap(world_dir, number=number, region=region, level=level)


# ---------------------------------------------------------------------------
# Resampling a world field into the frame
# ---------------------------------------------------------------------------

def _positions(lat: np.ndarray, lon: np.ndarray, shape: Tuple[int, int]):
    """Fractional row and column (centres at whole numbers) of points on a
    world grid of ``shape``, row 0 at the north pole's edge."""
    rows, cols = shape
    r = (90.0 - lat) / 180.0 * rows - 0.5
    c = ((lon + 180.0) % 360.0) / 360.0 * cols - 0.5
    return r, c


def bilinear(values: np.ndarray, lat: np.ndarray, lon: np.ndarray) -> np.ndarray:
    """A world grid at latitudes and longitudes: bilinear between cell
    centres, longitude wrapping, latitude clamped at the poles' rows."""
    grid = np.asarray(values, dtype=np.float64)
    rows, cols = grid.shape
    r, c = _positions(lat, lon, grid.shape)
    r = np.clip(r, 0.0, rows - 1.0)
    r0 = np.minimum(np.floor(r).astype(np.int64), max(rows - 2, 0))
    c0 = np.floor(c).astype(np.int64)
    tr = r - r0
    tc = c - c0
    r1 = np.minimum(r0 + 1, rows - 1)
    c0, c1 = np.mod(c0, cols), np.mod(c0 + 1, cols)
    top = grid[r0, c0] * (1.0 - tc) + grid[r0, c1] * tc
    bottom = grid[r1, c0] * (1.0 - tc) + grid[r1, c1] * tc
    return top * (1.0 - tr) + bottom * tr


def world_cells(lat: np.ndarray, lon: np.ndarray, shape: Tuple[int, int]) -> np.ndarray:
    """The flat index of the world cell each point lies in (-1 for none)."""
    rows, cols = shape
    r = np.floor((90.0 - lat) / 180.0 * rows).astype(np.int64)
    c = np.floor(((lon + 180.0) % 360.0) / 360.0 * cols).astype(np.int64)
    inside = np.isfinite(lat) & np.isfinite(lon)
    r = np.clip(np.where(inside, r, 0), 0, rows - 1)
    c = np.mod(np.where(inside, c, 0), cols)
    return np.where(inside, r * cols + c, -1)


def resample(values: np.ndarray, lat: np.ndarray, lon: np.ndarray,
             passes: int = RESAMPLE_PASSES) -> np.ndarray:
    """A world field on a frame's points, smooth and conservative.

    Bilinear between the world cells' centres, then each pass spreads back,
    bilinearly, how far each world cell's mean over the points in it falls
    from that cell's value (Tobler 1979), and what is left is laid inside
    each cell under a bump that vanishes on its edges, so every mean is the
    cell's own and the field stays continuous. A frame much smaller than a
    world cell reads the cell's own value, leaning towards its neighbours'
    at its edges. NaN where a point has no position.
    """
    grid = np.asarray(values, dtype=np.float64)
    finite = np.isfinite(lat) & np.isfinite(lon)
    safe_lat = np.where(finite, lat, 0.0)
    safe_lon = np.where(finite, lon, 0.0)

    def banded(read):
        # A sheet's working planes a band of rows at a time.
        out = np.empty(np.shape(safe_lat))
        for top in range(0, out.shape[0], BAND_ROWS):
            rows = slice(top, top + BAND_ROWS)
            out[rows] = read(safe_lat[rows], safe_lon[rows])
        return out

    out = banded(lambda la, lo: bilinear(grid, la, lo))
    cells = world_cells(lat, lon, grid.shape).ravel()
    inside = cells >= 0
    index = cells[inside]
    del cells
    count = np.bincount(index, minlength=grid.size)
    touched = count > 0
    target = grid.ravel()
    scale = max(1.0, float(np.nanmax(np.abs(target))))

    def residual_of(field):
        total = np.bincount(index, weights=field.ravel()[inside], minlength=grid.size)
        residual = np.zeros(grid.size)
        residual[touched] = target[touched] - total[touched] / count[touched]
        return residual

    for _ in range(int(passes)):
        residual = residual_of(out).reshape(grid.shape)
        if not np.any(np.abs(residual) > 1e-9 * scale):
            break
        out += banded(lambda la, lo: bilinear(residual, la, lo))
    # What the passes leave (most where the frame holds only a sliver of a
    # cell, whose difference from its neighbour bilinear cannot reach) is
    # added inside each cell under a bump that is nought on the cell's
    # edges: every mean exact, the field still continuous.
    residual = residual_of(out)

    def bump_at(la, lo):
        r, c = _positions(la, lo, grid.shape)
        return (np.sin(np.pi * np.clip(r + 0.5 - np.floor(r + 0.5), 0.0, 1.0))
                * np.sin(np.pi * np.clip(c + 0.5 - np.floor(c + 0.5), 0.0, 1.0)))

    flat = banded(bump_at).ravel()[inside]
    weight = np.bincount(index, weights=flat, minlength=grid.size)
    share = np.zeros(grid.size)
    share[touched] = residual[touched] / np.maximum(weight[touched] / count[touched], 1e-6)
    out.ravel()[inside] += share[index] * flat
    out[~finite] = np.nan
    return out


def cell_means(values: np.ndarray, lat: np.ndarray, lon: np.ndarray,
               shape: Tuple[int, int]) -> Tuple[np.ndarray, np.ndarray]:
    """The mean of frame values over the points in each world cell of
    ``shape``, and how many points each holds (for the conservation check)."""
    cells = world_cells(lat, lon, shape).ravel()
    keep = (cells >= 0) & np.isfinite(np.ravel(values))
    count = np.bincount(cells[keep], minlength=shape[0] * shape[1])
    total = np.bincount(cells[keep], weights=np.ravel(values)[keep], minlength=shape[0] * shape[1])
    with np.errstate(invalid="ignore", divide="ignore"):
        mean = np.where(count > 0, total / np.maximum(count, 1), np.nan)
    return mean.reshape(shape), count.reshape(shape)


# ---------------------------------------------------------------------------
# The radar loop
# ---------------------------------------------------------------------------

def _png(rgba: np.ndarray) -> bytes:
    body = io.BytesIO()
    Image.fromarray(rgba, "RGBA").save(body, format="PNG", compress_level=4)
    return body.getvalue()


def _webp(rgba: np.ndarray) -> bytes:
    body = io.BytesIO()
    Image.fromarray(rgba, "RGBA").save(body, format="WEBP", quality=84, method=2)
    return body.getvalue()


def _ice_edge(frozen: np.ndarray, open_sea: np.ndarray) -> np.ndarray:
    """Frozen sea bordering open sea on the sheet (the frame never wraps)."""
    near = np.zeros_like(open_sea)
    near[:, 1:] |= open_sea[:, :-1]
    near[:, :-1] |= open_sea[:, 1:]
    near[1:] |= open_sea[:-1]
    near[:-1] |= open_sea[1:]
    return frozen & near


def radar_png(world_dir: str, fm: FrameMap, layer: str, step: Any = 0,
              steps: Any = 12, ice: bool = True, *, revision: Optional[str] = None) -> bytes:
    """One frame of the weather year over the map's frame, as PNG: the
    layer's colours over the radar's quiet ground, on the map's own land and
    sea, with the ice edge; clear beyond the projection's reach."""
    from . import weather_year as wy
    if layer not in wy.LAYERS:
        raise ValueError(f"Unknown weather layer {layer!r}")
    count = wy.normalise_steps(steps)
    index = wy.normalise_step(step, count)
    year = wy.load_year(world_dir, revision=revision)
    key = ("radar", VERSION, fm.key, year.source_revision, layer, index, count, bool(ice))
    held = _kept(key)
    if held is not None:
        return held
    spec = wy.LAYERS[layer]
    lat, lon = fm.geo()
    world = wy.scalar_field(year, layer, index, count)
    if layer == "hydrography":
        # Classes, not a quantity: each pixel takes its world cell's.
        cells = world_cells(lat, lon, world.shape)
        values = np.where(cells >= 0, np.ravel(world)[np.maximum(cells, 0)], np.nan)
    else:
        values = resample(world, lat, lon)
    temperature = None
    if ice and layer != "tide":
        # The sea ice the year grew (world/sea_ice_year.py), as its cover, where
        # the World map draws its 15% line.
        from .sea_ice_year import EXTENT_CONCENTRATION, concentration
        phase = wy.step_phase(index, count)
        temperature = resample(wy.blended_field(year, "temperature", phase), lat, lon)
        cover = resample(concentration(year, phase), lat, lon)
    lo, hi = year.bounds[layer]
    h, w = values.shape
    land = np.zeros((h, w), dtype=bool)
    height = np.zeros((h, w), dtype=np.float32)
    for top in range(0, h, BAND_ROWS):
        rows = slice(top, top + BAND_ROWS)
        ground = fm.ground(rows)
        land[rows] = ground["land"]
        height[rows] = np.where(ground["land"], np.maximum(ground["elevation"], 0.0), 0.0)
    peak = float(np.percentile(height[land], 98.0)) if land.any() else 1.0
    shade = np.clip(height / max(peak, 1.0), 0.0, 1.0)[..., None]
    rgb = np.empty((h, w, 3), dtype=np.float32)
    rgb[:] = wy.SEA_BASE_RGB
    low = np.array(wy.LAND_LOW_RGB, dtype=np.float32)
    high = np.array(wy.LAND_HIGH_RGB, dtype=np.float32)
    rgb = np.where(land[..., None], low + (high - low) * shade, rgb)
    unit = np.clip((values - lo) / max(hi - lo, 1e-9), 0.0, 1.0)
    if layer == "rain":
        unit = np.power(unit, wy.RAIN_GAMMA)
    colour = np.nan_to_num(wy.ramp_rgb(layer, np.nan_to_num(unit)))
    covers = spec["covers"]
    mask = wy.cover_mask(covers, land, values)
    alpha = np.where(mask, wy.LAYER_ALPHA, 0.0)[..., None].astype(np.float32)
    rgb = rgb * (1.0 - alpha) + colour * alpha
    if temperature is not None:
        sea = (~land) & np.isfinite(temperature)
        frozen = sea & (np.nan_to_num(cover) >= EXTENT_CONCENTRATION)
        edge = _ice_edge(frozen, sea & ~frozen)
        rgb[edge] = rgb[edge] * (1.0 - wy.ICE_ALPHA) + np.array(wy.ICE_RGB) * wy.ICE_ALPHA
    if layer == "hydrography":
        rgb[:] = (229, 231, 232)
        for value, ink in ((3, (108, 165, 202)), (2, (52, 130, 192)), (1, (19, 101, 180))):
            rgb[values == value] = ink
    out = np.zeros((h, w, 4), dtype=np.uint8)
    out[..., :3] = np.clip(rgb + 0.5, 0, 255)
    out[..., 3] = np.where(np.isfinite(lat), 255, 0)
    beyond = past_rim(fm, lat)
    if beyond is not None:
        from .disc_worlds import VOID_RGB
        out[beyond, :3] = VOID_RGB.astype(np.uint8)
    wy.assert_year_current(year)
    return _keep(key, _png(out))


# ---------------------------------------------------------------------------
# Clouds
# ---------------------------------------------------------------------------

def _points(lat: np.ndarray, lon: np.ndarray):
    """Unit vectors and latitude/longitude in radians, as
    satellite_clouds._sphere gives them for the World sheet."""
    la = np.deg2rad(lat).astype(np.float32)
    lo = np.deg2rad(lon).astype(np.float32)
    cos_lat = np.cos(la)
    return (cos_lat * np.cos(lo), cos_lat * np.sin(lo), np.sin(la)), la, lo


def clouds_webp(world_dir: str, fm: FrameMap, season: str, frame: Any = 0) -> bytes:
    """The Satellite look's clouds over the map's frame, as WebP: the World
    sheet's kinds, cells and shadows (world/satellite_clouds.py), drawn at
    the map's own pixel, so a finer map shows cells the World cannot."""
    from . import satellite_clouds as sc
    from .config import load_saved_config, rotation_sign
    from .manifest import read_json
    season, frame = sc.normalise_season(season), sc.normalise_frame(frame)
    key = ("clouds", VERSION, fm.key, sc.revision(world_dir), season, frame)
    held = _kept(key)
    if held is not None:
        return held
    cover = sc.season_cover(world_dir, season)
    if cover is None:
        raise LookupError("This world keeps no saved seasons to read clouds from.")
    cfg, _ = load_saved_config(read_json(os.path.join(world_dir, "world_config.json"), {}))
    hours = float(frame) * sc.DRIFT_STEP_HOURS
    period = sc.DRIFT_FRAMES * sc.DRIFT_STEP_HOURS
    storms = sc.season_storms(world_dir, season, hours)
    spin = rotation_sign(cfg)
    radius_km = float(cfg.radius_km)
    km_per_px = fm.km_per_px()
    lat_all, lon_all = fm.geo()
    h, w = lat_all.shape
    finite = np.isfinite(lat_all)
    amounts = sc.diurnal_amounts(world_dir, season, cover, hours)
    kinds = {name: resample(amounts[name], lat_all, lon_all) for name in sc.KINDS}
    drift_u, drift_v = sc.drift_wind(cover, radius_km)
    wind_u = resample(drift_u, lat_all, lon_all)
    wind_v = resample(drift_v, lat_all, lon_all)
    warmth = resample(cover["temperature"], lat_all, lon_all)
    alpha = np.zeros((h, w), dtype=np.float32)
    brightness = np.zeros((h, w), dtype=np.float32)
    shade = np.zeros((h, w), dtype=np.float32)
    lift = np.zeros((h, w), dtype=np.float32)
    for top in range(0, h, BAND_ROWS):
        rows = slice(top, top + BAND_ROWS)
        points, la, lo = _points(np.nan_to_num(lat_all[rows]), np.nan_to_num(lon_all[rows]))
        a, b, s, z = sc.draw_clouds(
            points, la, lo,
            {name: np.clip(np.nan_to_num(kinds[name][rows]), 0.0, 1.0).astype(np.float32) for name in sc.KINDS},
            np.nan_to_num(wind_u[rows]).astype(np.float32), np.nan_to_num(wind_v[rows]).astype(np.float32),
            km_per_px=km_per_px, radius_km=radius_km, seed=int(cfg.seed or 0), hours=hours,
            period=period, storms=storms, spin=spin,
            temperature=np.nan_to_num(warmth[rows]).astype(np.float32))
        alpha[rows] = np.where(finite[rows], a, 0.0)
        brightness[rows], shade[rows], lift[rows] = b, np.where(finite[rows], s, 0.0), z
    # Shadows from the same sun as the World sheet's, carried from km on the
    # ground into the frame's own pixels.
    sun = sc.sun_at(world_dir, season, hours)
    east, north = sc.sun_offsets(sun, sc._sun_lat(world_dir, np.nan_to_num(lat_all)), np.nan_to_num(lon_all))
    col_per_km, row_per_km = _pixels_per_km(lat_all, lon_all, radius_km)
    dx = -lift * (east * col_per_km[0] + north * col_per_km[1])
    dy = -lift * (east * row_per_km[0] + north * row_per_km[1])
    cast = sc._displaced(shade, np.nan_to_num(dx), np.nan_to_num(dy), 0, wrap=False)
    out = np.zeros((h, w, 4), dtype=np.uint8)
    for top in range(0, h, BAND_ROWS):
        rows = slice(top, top + BAND_ROWS)
        out[rows] = sc.cloud_pixels(alpha[rows], brightness[rows], cast[rows])
    out[~finite] = 0
    beyond = past_rim(fm, lat_all)
    if beyond is not None:
        out[beyond] = 0
    return _keep(key, _webp(out))


def _pixels_per_km(lat: np.ndarray, lon: np.ndarray, radius_km: float):
    """How far (columns, rows) a km east and a km north move on the frame:
    ``((col per km east, col per km north), (row per km east, row per km
    north))``, from the frame's own latitudes and longitudes."""
    la = np.nan_to_num(lat)
    lo = np.degrees(np.unwrap(np.radians(np.nan_to_num(lon)), axis=1))
    dlat_r, dlat_c = np.gradient(la)
    dlon_r, dlon_c = np.gradient(lo)
    km_deg = math.pi * radius_km / 180.0
    cos = np.maximum(np.cos(np.radians(la)), 0.02)
    # Ground km per pixel step: east and north components of a column and a row.
    e_c, n_c = dlon_c * km_deg * cos, dlat_c * km_deg
    e_r, n_r = dlon_r * km_deg * cos, dlat_r * km_deg
    det = e_c * n_r - e_r * n_c
    det = np.where(np.abs(det) > 1e-12, det, np.inf)
    return (n_r / det, -e_r / det), (-n_c / det, e_c / det)


# ---------------------------------------------------------------------------
# Night and the map's own lights
# ---------------------------------------------------------------------------

def _region_lights(fm: FrameMap) -> Optional[Tuple[List[Dict[str, Any]], List[np.ndarray]]]:
    """A region map's own places and roads, at fractions of its frame; None
    while it has no peoples of its own."""
    from . import region_peoples as rp
    try:
        record = rp.read(fm.world_dir, fm.region, fm.level)
    except (rp.PeoplesNotBuilt, OSError, ValueError, KeyError):
        return None
    lights = []
    for place in record.get("places") or []:
        at = place.get("at") or ()
        if len(at) != 2:
            continue
        try:
            residents = float(place.get("population") or 0.0)
        except (TypeError, ValueError):
            residents = 0.0
        if not math.isfinite(residents) or residents <= 0:
            residents = float(CLASS_RESIDENTS.get(str(place.get("class")), 100))
        lights.append({"fx": float(at[0]), "fy": float(at[1]), "residents": residents,
                       "id": place.get("id"), "name": place.get("name")})
    roads = [np.asarray(road["path"], dtype=float).reshape(-1, 2)
             for road in record.get("roads") or [] if len(road.get("path") or ()) >= 2]
    return lights, roads


def _world_lights(fm: FrameMap) -> Tuple[List[Dict[str, Any]], List[np.ndarray]]:
    """The world's settlements and roads inside the frame."""
    from .satellite_overlays import _roads, town_lights
    lights = []
    for light in town_lights(fm.world_dir):
        fx, fy = fm.frame.fractions(light["lat"], light["lon"])
        fx, fy = float(fx), float(fy)
        if math.isfinite(fx) and math.isfinite(fy) and 0.0 <= fx <= 1.0 and 0.0 <= fy <= 1.0:
            lights.append({"fx": fx, "fy": fy, "residents": light["residents"]})
    roads = []
    for run in _roads(fm.world_dir):
        lon = np.array([p[0] for p in run])
        lat = np.array([p[1] for p in run])
        fx, fy = fm.frame.fractions(lat, lon)
        points = np.stack([fx, fy], axis=1)
        if np.isfinite(points).all() and ((points >= -0.05) & (points <= 1.05)).all(axis=1).any():
            roads.append(points)
    return lights, roads


def map_lights(fm: FrameMap) -> Tuple[List[Dict[str, Any]], List[np.ndarray]]:
    """The places that light this map, and its roads: a region's own, or on
    a continent (and a region not yet settled) the world's inside it."""
    from .satellite_overlays import revision
    # The world's towns are lit by its cities and lore too (town_lights).
    key = ("lights", fm.key, revision(fm.world_dir))
    held = _kept(key)
    if held is not None:
        return held
    found = _region_lights(fm) if fm.region else None
    return _keep(key, found if found is not None else _world_lights(fm))


def light_field(fm: FrameMap, lights, roads) -> np.ndarray:
    """Where the lights are, 0-1 on the sheet: each place a glow over its
    own ground, roads faint threads between them."""
    from .satellite_overlays import LIGHT_RADIUS_MAX_PX, ROAD_BRIGHTNESS, SHEET_WIDTH, light_size
    h, w = fm.shape()
    km = fm.km_per_px()
    # Never wider than the World sheet draws the biggest glow.
    widest_px = LIGHT_RADIUS_MAX_PX * 2.0 * math.pi * fm.frame.radius_km / SHEET_WIDTH / km
    field = np.zeros((h, w), dtype=np.float32)
    for light in lights:
        _radius, brightness = light_size(light["residents"])
        radius = LIGHT_KM * math.sqrt(max(light["residents"], 1.0) / 1000.0) / km
        radius = max(LIGHT_MIN_PX, min(radius, widest_px))
        x, y = light["fx"] * w, light["fy"] * h
        reach = int(math.ceil(radius * 2.5))
        rows = np.arange(int(y) - reach, int(y) + reach + 1)
        cols = np.arange(int(x) - reach, int(x) + reach + 1)
        rows = rows[(rows >= 0) & (rows < h)]
        cols = cols[(cols >= 0) & (cols < w)]
        if not rows.size or not cols.size:
            continue
        dy = (rows + 0.5 - y)[:, None] / radius
        dx = (cols + 0.5 - x)[None, :] / radius
        glow = brightness * (np.exp(-(dx * dx + dy * dy)) + 0.6 * np.exp(-4.0 * (dx * dx + dy * dy)))
        field[rows[0]:rows[-1] + 1, cols[0]:cols[-1] + 1] += glow.astype(np.float32)
    if roads:
        threads = Image.new("L", (w, h), 0)
        pen = ImageDraw.Draw(threads)
        for path in roads:
            pen.line([(float(px) * w, float(py) * h) for px, py in path], fill=255, width=1)
        threads = threads.filter(ImageFilter.GaussianBlur(0.6))
        field += np.asarray(threads, dtype=np.float32) * (ROAD_BRIGHTNESS / 255.0)
    # Overlapping glows saturate rather than clip.
    return 1.0 - np.exp(-1.6 * field)


def prime_meridian_hour(fm: FrameMap, hour: float, day_hours: float, spin: float) -> float:
    """The prime meridian's solar hour when it is ``hour`` of local solar
    time at the frame's centre (later to the east on a prograde world)."""
    return (float(hour) - spin * fm.frame.lon0 / 360.0 * float(day_hours)) % float(day_hours)


#: Under a sun standing over a disc's hub the light is lower toward the
#: rim: the ground is shaded by up to this much where the sun is on the
#: horizon (none where it is overhead), in the dusk's colour.
LOW_SUN_OPACITY = 0.55
LOW_SUN_RGB = (40.0, 34.0, 52.0)


def low_sun_pixels(elevation, out):
    """The light of a sun that never sets, lower toward a disc's rim: the
    ground shaded by how far the sun stands from overhead, written into
    ``out`` (RGBA uint8, the same shape)."""
    height = np.clip(np.sin(np.deg2rad(np.asarray(elevation, dtype=np.float64))), 0.0, 1.0)
    alpha = LOW_SUN_OPACITY * (1.0 - height) ** 2
    out[..., :3] = np.array(LOW_SUN_RGB, dtype=np.float64)
    out[..., 3] = np.clip(alpha * 255.0, 0, 255)
    return out


def night_png(world_dir: str, fm: FrameMap, season: str, hour: Any,
              day: Any = None, prime_hour: Any = None) -> bytes:
    """The night side over the map's frame, as PNG: the season's date (the
    weather year's day for it) at ``hour`` of local solar time at the
    frame's centre, with the map's own places lit. A disc's sun is placed
    over its climate's latitudes (world/disc_shape.py climate_lat_deg), and
    under a sun standing over its hub there is no night, only the light
    lower toward the rim (:func:`low_sun_pixels`).

    ``day`` (of the year, from 0) and ``prime_hour`` (solar time on the
    prime meridian) place the sun at a moment of their own instead, as the
    Day & night view draws its moment on a disc's own map."""
    from . import satellite_overlays as so
    from .config import rotation_sign
    from .disc_shape import climate_lat_deg
    from .satellite_clouds import normalise_season, season_day
    from .sky_observatory import saved_sky, sun_direction
    season = normalise_season(season)
    cfg, setup = saved_sky(world_dir)
    local = so.normalise_hour(hour, cfg.day_length_hours)
    moment = None
    if day is not None and prime_hour is not None:
        moment = (float(day) % float(cfg.year_length_days),
                  so.normalise_hour(float(prime_hour) % float(cfg.day_length_hours),
                                    cfg.day_length_hours))
    key = ("night", VERSION, fm.key, so.revision(world_dir), season, local, moment)
    held = _kept(key)
    if held is not None:
        return held
    if moment is None:
        hour_pm = prime_meridian_hour(fm, local, cfg.day_length_hours, rotation_sign(cfg))
        sun = sun_direction(cfg, setup, season_day(world_dir, season) or 0.0, hour_pm)
    else:
        sun = sun_direction(cfg, setup, moment[0], moment[1])
    disc = fm.disc()
    held_up = disc is not None and disc.get("sun") == "hub"
    lights, roads = map_lights(fm)
    lit = None if held_up else light_field(fm, lights, roads)
    lat, lon = fm.geo()
    from .planet_ring import light_for_sheet
    paired_light = light_for_sheet(world_dir)
    if paired_light:
        phase = .25 + (moment[0] if moment else (season_day(world_dir, season) or 0)) / cfg.year_length_days
    h, w = lat.shape
    out = np.zeros((h, w, 4), dtype=np.uint8)
    for top in range(0, h, BAND_ROWS):
        rows = slice(top, top + BAND_ROWS)
        at = climate_lat_deg(np.nan_to_num(lat[rows]), cfg)
        elevation = so.sun_elevation(at, np.nan_to_num(lon[rows]), sun)
        if held_up:
            low_sun_pixels(elevation, out[rows])
        else:
            so.night_pixels(elevation, lit[rows], out[rows])
            if paired_light:
                paired_light.shade_overlay(out[rows], at, np.nan_to_num(lon[rows]), sun, phase)
    out[~np.isfinite(lat)] = 0
    beyond = past_rim(fm, lat)
    if beyond is not None:
        out[beyond] = 0
    return _keep(key, _png(out))


def sky_info(world_dir: str, fm: FrameMap, season: str) -> Dict[str, Any]:
    """What the clouds and night over the map are drawn from: the World
    map's season summary, and the places lit here."""
    from .satellite_clouds import season_summary
    from .satellite_overlays import night_summary
    body = season_summary(world_dir, season)
    try:
        night = night_summary(world_dir, season)
    except (OSError, ValueError, KeyError) as exc:
        night = {"available": False, "error": str(exc)}
    lights, _roads = map_lights(fm)
    night["towns"] = len(lights)
    night["local_time"] = True
    night["centre_lon"] = round(fm.frame.lon0, 3)
    disc = fm.disc()
    if disc is not None and disc.get("sun") == "hub":
        # A sun standing over the hub never sets: there is no night side to
        # sweep, only the light lower toward the rim, which the night layer
        # draws instead (night_png), the same at every hour.
        night.update({"available": False, "permanent_day": True})
    return {**body, "night": night, "sheet": list(fm.shape())}


# ---------------------------------------------------------------------------
# The weather at a point
# ---------------------------------------------------------------------------

def _reading(world_dir: str, fm: FrameMap, fx: float, fy: float) -> Dict[str, Any]:
    if fm.region:
        from .region_views import read_cell
        return read_cell(world_dir, fm.region, fm.level, fx, fy)
    from .continent_views import read_cell
    return read_cell(world_dir, fm.number, fx, fy)


def weather_at(world_dir: str, fm: FrameMap, fx: float, fy: float, step: Any = 0,
               steps: Any = 12) -> Dict[str, Any]:
    """The weather year's day at a point of the map: its date and season,
    and the temperature, rain, wind and storms there."""
    from . import weather_year as wy
    from .weather_route import CYCLONE_REACH_KM, WET_DAY_SHARE, ExtremeField, StormField, _compass
    if not (0.0 <= fx <= 1.0 and 0.0 <= fy <= 1.0):
        raise ValueError("the point is outside the map's frame")
    count = wy.normalise_steps(steps)
    index = wy.normalise_step(step, count)
    try:
        year = wy.load_year(world_dir)
    except LookupError as exc:
        from .ui_text import unavailable_note
        return {"available": False, **unavailable_note(exc)}
    lat, lon = (float(v) for v in fm.frame.lonlat_at(fx, fy))
    phase = wy.step_phase(index, count)
    date = wy.step_date(year, index, count)
    point_lat, point_lon = np.array([lat]), np.array([lon])

    def at(field):
        return float(bilinear(wy.blended_field(year, field, phase), point_lat, point_lon)[0])

    u, v = at("wind_u"), at("wind_v")
    planet = at("temperature")
    rain = at("precip_raw") / max(year.bounds["rain"][1], 1e-6)
    # The map's own ground against the world's there: a valley's warmth,
    # a fell's cold (as world/region_travel.py ``route_weather`` moves a
    # journey's days).
    cell = _reading(world_dir, fm, fx, fy)
    with np.load(os.path.join(world_dir, "world_data.npz"), allow_pickle=False) as data:
        world_annual = float(bilinear(np.asarray(data["temp_annual"]), point_lat, point_lon)[0])
    offset = float(cell["temperature_c"]) - world_annual
    temperature = planet + offset
    southern = lat < 0
    season = date["southern_season"] if southern else date["northern_season"]
    from .weather_events import weather_events
    storms_year = weather_events(world_dir, steps=count, revision=year.source_revision)
    near = spells = []
    if storms_year.get("available", True):
        clock_days = float(year.orbit["year_length_days"])
        near = StormField(storms_year.get("events") or []).near(
            float(date["day_of_year"]), lat, lon, clock_days, year.radius_km)
        spells = ExtremeField((storms_year.get("extremes") or {}).get("events") or []).at(
            float(date["day_of_year"]), lat, lon, clock_days, year.radius_km)
    from .weather_extremes import point_reading
    extremes = point_reading(year, lat, lon)
    from .sea_ice_year import EXTENT_CONCENTRATION, concentration
    cover = float(bilinear(concentration(year, phase), point_lat, point_lon)[0])
    frozen = (not cell["land"]) and cover >= EXTENT_CONCENTRATION
    wy.assert_year_current(year)
    disc = fm.disc()
    if disc is not None:
        # A disc's place is so far from its hub, and its date names no
        # hemisphere (it has one side); under a sun standing over the hub
        # the year has no seasons to name.
        label = wy.date_label(float(date["day_of_year"]),
                              {key: date[key] for key in ("month_index", "day_of_month")
                               if date.get(key) is not None})
        date = {**date, "label": label, "i18n": {"label": label.message()}}
        extra = {"disc": {"sun": disc.get("sun")}, "hub": cell.get("hub")}
        if disc.get("sun") == "hub":
            season = None
        # The wind's way on the map, north the top of it: the globe's east
        # runs round the hub there, its north toward the hub.
        east = (math.cos(math.radians(lon)), math.sin(math.radians(lon)))
        north = (-math.sin(math.radians(lon)), math.cos(math.radians(lon)))
        toward = _compass(u * east[0] + v * north[0], u * east[1] + v * north[1])
    else:
        extra = {}
        toward = _compass(u, v)
    from .calendar import counted_day_note
    counted = counted_day_note(year.calendar)
    return {
        **extra, **({"day_note": counted} if counted else {}),
        "available": True, "step": index, "steps": count,
        "date": date["label"], "i18n": {"date": date["i18n"]["label"],
                                           **({"day_note": counted.message()} if counted else {})},
        "day_of_year": date["day_of_year"],
        "season": season, **({"by_light": True} if date.get("by_light") else {}), "hemisphere": "southern" if southern else "northern",
        "latitude": round(lat, 4), "longitude": round(lon, 4), "land": bool(cell["land"]),
        "temperature_c": round(temperature, 1), "planet_temperature_c": round(planet, 1),
        "ground_offset_c": round(offset, 1),
        "rain": round(rain, 2), "wet": bool(rain >= WET_DAY_SHARE),
        "wind_ms": round(math.hypot(u, v), 1), "wind_toward": toward,
        "pressure_hpa": round(at("pressure"), 1), "frozen_sea": bool(frozen),
        "storms": near, "storm_reach_km": CYCLONE_REACH_KM,
        "extremes": extremes, "spells": spells,
        "note": ("The weather year's day, read from the planet's solved seasons at this "
                 "point; the temperature is moved by this map's own ground. Never a forecast."),
    }
