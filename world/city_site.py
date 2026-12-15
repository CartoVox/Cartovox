"""The ground a world's place offers a city (Delta V15, Workstream B).

``GET /api/worlds/{id}/places/{pid}/city-site`` answers with the city's frame
site, a TerrainField in document form (web/cartovox-city-terrain.js) and the
settlement recipe the city engine plans from.

The field is read from the finest ground the world holds at the place, finest
last so it wins where it reaches (docs/design/city-builder-v15.md §6B):

1. the world's own cells (25-110 km), always, as the background;
2. a generated continent map's tiles (Finest, Fine, then Standard);
3. a refined child map (a county lens), when the link names one;
4. a region map at Ultra, High, then Standard (5-400 m cells).

Each layer is resampled to the city's cells (bilinear between source cell
centres) and feathered into the coarser one at the edge of what it holds.
Where a source cell is coarser than the city's, the relief inside it is
drawn, not surveyed: fBm and ridges sized by the source's own roughness,
valleys cut along the rivers and wiggles on a coarse coast. The drawn part is
conserved: the field's mean over every source cell it covers is that cell's
height (the region-worlds rule).

Water is traced on the finest source, not the world's cells: the sea and
every lake as polygons (islands kept as keyhole cuts, so each body stays one
ring), each river as a centreline running downstream with its width from its
discharge (4 Q^0.5 m) and its world name. On a world-cell site the shore and
the river stand where the settlement recipe puts them (``waterSystem``), so
the city and Settlement Studio agree on which way the water lies.

The answer's ``fidelity`` reports what was measured against the sources: the
water mask's IoU against the source mask resampled to the city grid, and the
largest difference between a source cell and the field's mean over it.
"""
from __future__ import annotations

import base64
import gzip
import hashlib
import math
import os
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Tuple

import numpy as np

FORMAT = 'cartovox-city-site'
VERSION = 1
MIN_EXTENT_M = 500
MAX_EXTENT_M = 40_000
MAX_SIDE_CELLS = 8192
#: Source cells coarser than this get drawn sub-cell relief, coast forms and meanders.
PROCEDURAL_ABOVE_M = 200.0
#: A source's shore is smoothed when its cells are at least this many city cells wide.
SMOOTH_SHORE_CELLS = 8
#: Lattice points a side the frame's projection is evaluated on (smooth, so interpolated).
PROJECTION_LATTICE = 65
#: Fewest city cells across a source cell for the conservation check and correction.
CONSERVE_MIN_CELLS = 3
#: Ground steeper than this (rise over run, about 50 degrees) is drawn as a cliff...
CLIFF_SLOPE = 1.2
#: ...where it covers at least this many cells; at most this many cliff lines a site.
CLIFF_MIN_CELLS = 6
CLIFF_MAX_LINES = 400
#: River width from mean discharge (Leopold and Maddock): 4 Q^0.5 metres.
RIVER_WIDTH_PER_ROOT_Q = 4.0


def default_cell_m(population: int) -> float:
    """Owner decision D4: 10 m cells, 5 m for a city under 50,000 people."""
    return 5.0 if population < 50_000 else 10.0


def default_extent_m(population: int) -> float:
    """A sheet about four and a half plan radii across: 6 km at 200,000, 14 km at a million."""
    radius = 9 * math.sqrt(max(1, population) / 8)
    return float(min(MAX_EXTENT_M, max(2000, math.ceil(4.5 * radius / 100) * 100)))


def plan_radius_m(population: int) -> float:
    return 9 * math.sqrt(max(1, population) / 8)


def _number(value: Any) -> Optional[float]:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def river_width_m(discharge_m3s: Optional[float]) -> float:
    q = _number(discharge_m3s) or 0.0
    return float(max(3.0, min(2500.0, RIVER_WIDTH_PER_ROOT_Q * math.sqrt(max(q, 0.0)))))


# ---------------------------------------------------------------------------
# The city grid and its projection
# ---------------------------------------------------------------------------

class CityGrid:
    """The city's cells: ``side`` x ``side`` of ``cell`` metres, centred on the place.

    ``geo(x, y)`` gives latitude and longitude of frame metres (x east, y south);
    ``to_frame(lat, lon)`` the reverse. Both follow the primary frame: a region's or
    continent's equal-area plane where the site has one, else the local tangent plane
    Settlement Studio measures in (world/settlement_surroundings.py).
    """

    def __init__(self, side: int, cell: float, lat: float, lon: float, radius_km: float,
                 plane=None):
        self.side, self.cell = int(side), float(cell)
        self.half = self.side * self.cell / 2
        self.origin = (-self.half, -self.half)
        self.lat0, self.lon0, self.radius_km = float(lat), float(lon), float(radius_km)
        self.plane = plane
        self.k = math.pi * self.radius_km * 1000 / 180
        self.coslat = max(.05, math.cos(math.radians(self.lat0)))
        if plane is not None:
            x0, y0 = plane.forward_km(self.lat0, self.lon0)
            self.p0 = (float(x0), float(y0))
            # True north in the frame: clockwise from the frame's up (-y).
            xn, yn = plane.forward_km(min(89.99, self.lat0 + .01), self.lon0)
            self.north_rad = float(math.atan2(float(xn) - self.p0[0], float(yn) - self.p0[1]))
        else:
            self.p0 = None
            self.north_rad = 0.0
        self.centres = self.origin[0] + (np.arange(self.side) + .5) * self.cell

    def geo(self, x, y):
        x, y = np.asarray(x, dtype=np.float64), np.asarray(y, dtype=np.float64)
        if self.plane is None:
            return self.lat0 - y / self.k, self.lon0 + x / (self.k * self.coslat)
        lat, lon = self.plane.inverse_km(self.p0[0] + x / 1000, self.p0[1] - y / 1000)
        return np.asarray(lat), np.asarray(lon)

    def to_frame(self, lat, lon):
        lat, lon = np.asarray(lat, dtype=np.float64), np.asarray(lon, dtype=np.float64)
        if self.plane is None:
            return (((lon - self.lon0 + 180) % 360 - 180) * self.k * self.coslat, (self.lat0 - lat) * self.k)
        x, y = self.plane.forward_km(lat, lon)
        return (np.asarray(x) - self.p0[0]) * 1000, (self.p0[1] - np.asarray(y)) * 1000

    def lattice(self):
        """Frame metres of a coarse lattice over the cell centres, and its lat/lon."""
        n = min(self.side, PROJECTION_LATTICE)
        t = np.linspace(self.centres[0], self.centres[-1], n)
        x, y = np.meshgrid(t, t)
        lat, lon = self.geo(x, y)
        return n, lat, lon

    def spread(self, lattice_values: np.ndarray) -> np.ndarray:
        """A lattice's values at every cell centre, bilinear (the mapping is smooth)."""
        n = lattice_values.shape[0]
        if n == self.side:
            return lattice_values.astype(np.float32)
        t = np.linspace(0, n - 1, self.side)
        i0 = np.minimum(np.floor(t).astype(int), n - 2)
        w = (t - i0).astype(np.float64)
        rows = lattice_values[i0] * (1 - w)[:, None] + lattice_values[i0 + 1] * w[:, None]
        full = rows[:, i0] * (1 - w)[None, :] + rows[:, i0 + 1] * w[None, :]
        return full.astype(np.float32)


# ---------------------------------------------------------------------------
# Source layers
# ---------------------------------------------------------------------------

#: A world's lake regime that is a salt flat on the city's sheet (web/cartovox-city-terrain.js SALT_REGIME).
SALT_REGIME = 'seasonal_salt_pan'


class Layer:
    """One source's ground over a window of its cells, and how city cells find it.

    ``locate(lat, lon)`` gives fractional (row, col) in the window, cell centres at
    whole numbers. Arrays are float32 windows: ``elevation`` metres, ``sea`` and
    ``lake`` 1 where the source has that water, ``known`` 1 where it holds ground, ``salt``
    1 on a salt pan (dry crust the city draws as a salt flat, not water).
    ``rivers`` are source river lines as lists of (lat, lon) running downstream, each
    with a discharge and maybe a name.
    """

    def __init__(self, source: str, cell_m: float, locate: Callable, elevation: np.ndarray,
                 sea: np.ndarray, lake: np.ndarray, known: Optional[np.ndarray] = None,
                 lake_id: Optional[np.ndarray] = None, rivers: Sequence[Mapping[str, Any]] = (),
                 meta: Optional[Mapping[str, Any]] = None, salt: Optional[np.ndarray] = None):
        self.source, self.cell_m, self.locate = source, float(cell_m), locate
        self.elevation = np.asarray(elevation, dtype=np.float32)
        self.sea = np.asarray(sea, dtype=np.float32)
        self.lake = np.asarray(lake, dtype=np.float32)
        self.salt = (np.zeros_like(self.elevation) if salt is None else np.asarray(salt, dtype=np.float32))
        self.known = (np.ones_like(self.elevation) if known is None else np.asarray(known, dtype=np.float32))
        self.lake_id = lake_id
        self.rivers = list(rivers)
        self.meta = dict(meta or {})


def _remap(values: np.ndarray, rows: np.ndarray, cols: np.ndarray) -> np.ndarray:
    """Bilinear between cell centres at fractional (row, col), clamped at the edges.

    In full precision: OpenCV's remap steps its weights in 32nds of a cell, which on
    a 40 km world cell is a staircase of 1,250 m treads.
    """
    return _remap_many((values,), rows, cols)[0]


def _remap_many(fields: Sequence[np.ndarray], rows: np.ndarray, cols: np.ndarray) -> List[np.ndarray]:
    """Sample co-registered fields using the same bilinear weights.

    Work in strips so the four neighbours and double-precision fractions
    stay small even at the largest sheet size. Keep the arithmetic order of
    the original single-field interpolation, including its float32 inputs.
    """
    h, w = fields[0].shape
    sources = []
    for field in fields:
        v = np.asarray(field, dtype=np.float32)
        if h < 2 or w < 2:
            v = np.pad(v, ((0, max(0, 2 - h)), (0, max(0, 2 - w))), mode='edge')
        sources.append(v.ravel())
    h, w = max(h, 2), max(w, 2)
    rows, cols = np.broadcast_arrays(rows, cols)
    outputs = [np.empty(rows.shape, dtype=np.float32) for _ in fields]
    rr, cc = rows.ravel(), cols.ravel()
    strip = 16384
    for start in range(0, rr.size, strip):
        part = slice(start, start + strip)
        r = np.clip(rr[part].astype(np.float32, copy=False), 0, h - 1)
        c = np.clip(cc[part].astype(np.float32, copy=False), 0, w - 1)
        r0 = np.minimum(r.astype(np.int64), h - 2)
        c0 = np.minimum(c.astype(np.int64), w - 2)
        fr, fc = r - r0, c - c0
        left, upper = 1 - fc, 1 - fr
        i = r0 * w + c0
        right, down, corner = i + 1, i + w, i + w + 1
        for flat, output in zip(sources, outputs):
            top = flat[i] * left + flat[right] * fc
            bottom = flat[down] * left + flat[corner] * fc
            output.ravel()[part] = top * upper + bottom * fr
    return outputs


def _smooth_ring(ring: np.ndarray, sigma: float = .6, spacing: float = .2) -> np.ndarray:
    """A closed ring (cell units) eased along its length over about ``sigma`` cells, then
    scaled about its middle back to its own area, so a lake a cell across stays its size.
    """
    closed = np.vstack([ring, ring[:1]])
    points = _resample(closed, spacing)[:-1]
    n = len(points)
    reach = min(int(math.ceil(3 * sigma / spacing)), (n - 1) // 2)
    if reach < 1:
        return ring
    offsets = np.arange(-reach, reach + 1)
    weights = np.exp(-.5 * (offsets * spacing / sigma) ** 2)
    weights /= weights.sum()
    eased = sum(weight * np.roll(points, -int(k), axis=0) for k, weight in zip(offsets, weights))
    before, after = abs(_signed_area(ring)), abs(_signed_area(eased))
    if before > 0 and after > 0:
        middle = eased.mean(axis=0)
        eased = middle + (eased - middle) * math.sqrt(before / after)
    return eased


def _smooth_water(mask: np.ndarray, rows: np.ndarray, cols: np.ndarray) -> Optional[np.ndarray]:
    """A binary water mask sampled at fractional (row, col) with its shore smoothed.

    Bilinear between the cells of a mask holding only 0 and 1 puts the shore on a
    staircase of the source's cells: on a source cell 200 city cells wide, a straight
    coast came out as kilometre-long treads. Here the shore is traced on the source
    cells and eased along its length over about a cell, drawn into a
    raster finer than the source with its edge anti-aliased and sampled from that.
    A cell's worth of water or land is kept, rounded. None when no shore is in reach.
    """
    import cv2
    m = np.asarray(mask, dtype=bool)
    if m.ndim != 2 or min(m.shape) < 2:
        return None
    r0, r1, c0, c1 = _window(rows, cols, m.shape[0], m.shape[1])
    window = m[r0:r1, c0:c1]
    if window.all() or not window.any():
        return None
    h, w = window.shape
    factor = int(max(2, min(16, 4096 // max(h, w))))
    canvas = np.zeros((h * factor, w * factor), dtype=np.uint8)
    shift = 4
    polygons = []
    for ring in contour_rings(window.astype(np.float32), .5):
        ring = _smooth_ring(ring)
        # Cell units (centres on whole numbers) to canvas pixels (centres on whole numbers).
        pixels = (ring + .5) * factor - .5
        polygons.append(np.round(pixels * (1 << shift)).astype(np.int32).reshape(-1, 1, 2))
    if not polygons:
        return None
    cv2.fillPoly(canvas, polygons, 255, lineType=cv2.LINE_AA, shift=shift)
    soft = cv2.GaussianBlur(canvas.astype(np.float32) / 255, (0, 0), factor / 4, borderType=cv2.BORDER_REPLICATE)
    return _remap(soft, (np.asarray(rows) - r0 + .5) * factor - .5, (np.asarray(cols) - c0 + .5) * factor - .5)


def _window(rows: np.ndarray, cols: np.ndarray, height: int, width: Optional[int], margin: int = 3):
    """[r0, r1, c0, c1] of source cells round fractional coordinates (columns unclipped if width is None)."""
    r0 = max(0, int(math.floor(float(np.nanmin(rows)))) - margin)
    r1 = min(height, int(math.ceil(float(np.nanmax(rows)))) + margin + 1)
    c0 = int(math.floor(float(np.nanmin(cols)))) - margin
    c1 = int(math.ceil(float(np.nanmax(cols)))) + margin + 1
    if width is not None:
        c0, c1 = max(0, c0), min(width, c1)
    return r0, max(r0 + 1, r1), c0, max(c0 + 1, c1)


def world_layer(folder: str, lat_l: np.ndarray, lon_l: np.ndarray, radius_km: float,
                features: Sequence[Mapping[str, Any]], river_names: Mapping[str, str]) -> Layer:
    """The world's own cells round the place (an equirectangular grid, wrapping east-west)."""
    path = os.path.join(folder, 'world_data.npz')
    with np.load(path, allow_pickle=False) as data:
        land = np.asarray(data['land'])
        height, width = land.shape

        def frac(lat, lon):
            r = (90 - np.asarray(lat)) / 180 * height - .5
            c = ((np.asarray(lon) + 180) % 360) / 360 * width - .5
            return r, c
        r_l, c_l = frac(lat_l, lon_l)
        centre = float(c_l[c_l.shape[0] // 2, c_l.shape[1] // 2])
        c_l = centre + ((c_l - centre + width / 2) % width) - width / 2
        r0, r1, c0, c1 = _window(r_l, c_l, height, None)
        cols = np.arange(c0, c1) % width

        def cut(name, fill=0.0):
            if name not in data.files or np.shape(data[name]) != (height, width):
                return np.full((r1 - r0, c1 - c0), fill, dtype=np.float32)
            return np.asarray(data[name])[r0:r1][:, cols]
        lake = cut('lake').astype(bool)
        salt = cut('salt_pan').astype(bool)
        land_w = land[r0:r1][:, cols].astype(bool)
        elevation = cut('elevation').astype(np.float32)
        lake_id = cut('lake_id', -1).astype(np.int64) if 'lake_id' in data.files else None

    def locate(lat, lon):
        r, c = frac(lat, lon)
        c = centre + ((c - centre + width / 2) % width) - width / 2
        return r - r0, c - c0
    rivers = []
    # Only reaches that come near the sheet: a box round it a world cell and a half wider.
    pad_lat = 180 / height * 1.5
    lat_lo, lat_hi = float(np.min(lat_l)) - pad_lat, float(np.max(lat_l)) + pad_lat
    lon_mid = float(lon_l[lon_l.shape[0] // 2, lon_l.shape[1] // 2])
    lon_pad = float(np.max(np.abs((lon_l - lon_mid + 180) % 360 - 180))) + 360 / width * 1.5
    for feature in features:
        props, geometry = feature.get('properties') or {}, feature.get('geometry') or {}
        if props.get('type') != 'River Reach':
            continue
        coords = geometry.get('coordinates') or []
        parts = coords if geometry.get('type') == 'MultiLineString' else [coords]
        for part in parts:
            if len(part) < 2:
                continue
            line = np.asarray(part, dtype=np.float64)[:, :2]
            if (line[:, 1].max() < lat_lo or line[:, 1].min() > lat_hi
                    or np.min(np.abs((line[:, 0] - lon_mid + 180) % 360 - 180)) > lon_pad):
                continue
            river_id = props.get('river_id')
            rivers.append({'id': str(props.get('id') or f'reach-{len(rivers) + 1}'),
                           'points': [(float(p[1]), float(p[0])) for p in part],
                           'discharge_m3s': _number(props.get('mean_discharge_m3s')) or 0.0,
                           'name': river_names.get(river_id) if isinstance(river_id, str) else None})
    cell_m = math.pi * radius_km * 1000 / height
    return Layer('world', cell_m, locate, elevation, (~land_w & ~lake), lake, lake_id=lake_id,
                 rivers=rivers, meta={'grid': [height, width], 'window': [r0, r1, c0, c1]}, salt=salt & land_w & ~lake)


def _plane_layer(source: str, frame, fields: Mapping[str, np.ndarray], known: np.ndarray,
                 window: Sequence[int], rivers_from: Optional[Callable] = None,
                 meta: Optional[Mapping[str, Any]] = None) -> Layer:
    """A layer on an equal-area plane (a region's step or a continent's frame)."""
    r0, r1, c0, c1 = window

    def locate(lat, lon):
        x, y = frame.forward_km(lat, lon)
        return ((frame.y_max_km - np.asarray(y)) / frame.cell_km - .5 - r0,
                (np.asarray(x) - frame.x_min_km) / frame.cell_km - .5 - c0)
    shape = (r1 - r0, c1 - c0)
    land = np.asarray(fields.get('land', np.ones(shape, dtype=bool)), dtype=bool)
    lake = np.asarray(fields.get('lake', np.zeros(shape, dtype=bool)), dtype=bool)
    salt = np.asarray(fields.get('salt_pan', np.zeros(shape, dtype=bool)), dtype=bool)
    elevation = np.asarray(fields.get('elevation', np.zeros(shape)), dtype=np.float32)
    known = np.asarray(known, dtype=bool)
    if known.any() and not known.all():
        from .region_steps import nearest_fill
        elevation = nearest_fill(elevation, known)
        land = nearest_fill(land, known)
        lake = nearest_fill(lake, known)
        salt = nearest_fill(salt, known)
    lake_id = np.asarray(fields['lake_id']) if 'lake_id' in fields else None
    rivers = rivers_from() if rivers_from else []
    return Layer(source, frame.cell_km * 1000, locate, elevation, (~land & ~lake), lake, known=known,
                 lake_id=lake_id, rivers=rivers, meta=meta, salt=salt & land & ~lake)


def _plane_window(frame, lat_l, lon_l) -> Optional[List[int]]:
    x, y = frame.forward_km(lat_l, lon_l)
    rows = (frame.y_max_km - np.asarray(y)) / frame.cell_km - .5
    cols = (np.asarray(x) - frame.x_min_km) / frame.cell_km - .5
    if not (np.isfinite(rows).all() and np.isfinite(cols).all()):
        return None
    r0, r1, c0, c1 = _window(rows, cols, frame.h, frame.w)
    if r0 >= frame.h or c0 >= frame.w or r1 <= 0 or c1 <= 0:
        return None
    # The site must stand on this frame, not merely touch its edge.
    rc, cc = float(rows[rows.shape[0] // 2, rows.shape[1] // 2]), float(cols[cols.shape[0] // 2, cols.shape[1] // 2])
    if not (0 <= rc < frame.h and 0 <= cc < frame.w):
        return None
    return [r0, r1, c0, c1]


def _plane_rivers(fields, window, frame, names: Optional[str] = None) -> List[Dict[str, Any]]:
    """River lines of a plane window as (lat, lon) lists running downstream."""
    from .region_gazetteer import _river_lines
    if 'is_river' not in fields or not np.asarray(fields['is_river']).any():
        return []
    out = []
    for k, line in enumerate(_river_lines(fields, window, frame)):
        fx = np.array([p[0] for p in line['points']])
        fy = np.array([p[1] for p in line['points']])
        lat, lon = frame.lonlat_at(fx, fy)
        out.append({'id': f'{names or "river"}-{k + 1}', 'points': list(zip(np.asarray(lat).tolist(), np.asarray(lon).tolist())),
                    'discharge_m3s': float(line['discharge_m3s']), 'name': None})
    return out


REGION_FIELDS = ('elevation', 'land', 'lake', 'lake_id', 'is_river', 'discharge_mean_m3s', 'salt_pan')


def region_layers(folder: str, lat_l, lon_l, prefer: Optional[Tuple[str, str]] = None) -> List[Layer]:
    """The finest built level of every region map holding the site, finest first."""
    from . import region_maps as rm
    root = rm.regions_dir(folder)
    if not os.path.isdir(root):
        return []
    from . import region_generation as rg
    from . import region_steps as rs
    out = []
    for rid in sorted(os.listdir(root)):
        try:
            spec = rm.read_spec(folder, rid)
        except (KeyError, OSError, ValueError):
            continue
        if prefer and rid != prefer[0] and prefer[0]:
            continue
        levels = ([prefer[1]] if prefer and prefer[0] == rid and prefer[1] else
                  list(reversed(rm.LEVEL_ORDER)))
        for level in levels:
            try:
                plan = rm.plan_level(folder, spec, level)
                if rg.level_status(folder, spec, level, plan).get('status') not in ('generated', 'partial'):
                    continue
                sf = plan['steps'][-1]
                window = _plane_window(sf.frame, lat_l, lon_l)
                if window is None:
                    continue
                fields, known = rs.read_window(rg._step_tiles(folder, rid, level, sf), window,
                                               [n for n in REGION_FIELDS])
            except (KeyError, OSError, ValueError, rm.RegionError):
                continue
            if not known.any():
                continue
            frame = sf.frame
            out.append(_plane_layer(f'region:{level}', frame, fields, known, window,
                                    rivers_from=lambda f=fields, w=window, fr=frame, r=rid: _plane_rivers(f, w, fr, r),
                                    meta={'region_id': rid, 'level': level, 'step': sf.step}))
            break
    out.sort(key=lambda layer: layer.cell_m)
    return out


def continent_layers(folder: str, lat_l, lon_l) -> List[Layer]:
    """Every generated continent map holding the site, at its finest built level."""
    from . import continents as cn
    root = os.path.join(folder, cn.CACHE_DIR)
    if not os.path.isdir(root):
        return []
    from .continent_generation import tile_path, water_path
    from .manifest import read_json
    from . import region_steps as rs
    out = []
    for name in sorted(os.listdir(root)):
        if not name.isdigit():
            continue
        number = int(name)
        stored = read_json(cn.record_path(folder, number), None)
        if not isinstance(stored, Mapping) or stored.get('status') not in ('generated', 'partial'):
            continue
        try:
            analysis = cn.analyse(folder)
            continent = cn._find(analysis, number)
        except (KeyError, OSError, ValueError, cn.ContinentsUnavailable):  # made before continent maps
            continue
        for level in reversed(cn.LEVEL_ORDER):
            if level not in (stored.get('generated_levels') or ()):
                continue
            cf = continent['frames'][level]
            window = _plane_window(cf.frame, lat_l, lon_l)
            if window is None:
                continue
            tiles = [{'id': t['id'], 'path': tile_path(folder, number, t['id'], level),
                      'water': water_path(folder, number, t['id'], level),
                      'bounds': rs.window_bounds(t, cf.factor)} for t in cf.tiles]
            fields, known = rs.read_window(tiles, window, list(REGION_FIELDS))
            if not known.any():
                continue
            frame = cf.frame
            out.append(_plane_layer(f'continent:{level}', frame, fields, known, window,
                                    rivers_from=lambda f=fields, w=window, fr=frame, n=number: _plane_rivers(f, w, fr, f'L{n}'),
                                    meta={'continent': number, 'level': level}))
            break
    return out


def child_map_layer(folder: str, region: str, settlement_id: str) -> Optional[Layer]:
    """A refined child map's ground (world/regional_refinement.py), when the link names one."""
    from .regional_projects import load_regional_projects
    from .regional_refinement import _cached_arrays, is_fresh
    projects = load_regional_projects(folder, decorate=False)['projects']
    project = next((row for row in projects if row['id'] == str(region)), None)
    if project is None or not is_fresh(folder, project):
        return None
    data = _cached_arrays(folder, project)
    window, factor = data['window'], int(data['factor'])
    columns = int(round(360.0 / window['dlon']))

    def locate(lat, lon):
        r = ((90.0 - np.asarray(lat)) / window['dlat'] - window['row0']) * factor - .5
        c = ((((np.asarray(lon) + 180.0) / window['dlon'] - window['col0']) % columns) * factor) - .5
        return r, c
    land = np.asarray(data['land'], dtype=bool)
    lake = np.asarray(data['lake'], dtype=bool) if 'lake' in data else np.zeros_like(land)
    salt = np.asarray(data['salt_pan'], dtype=bool) if 'salt_pan' in data else np.zeros_like(land)
    return Layer('child-map', float(data['dy_km']) * 1000, locate, data['elevation'], (~land & ~lake), lake,
                 meta={'child_map_id': project['id']}, salt=salt & land & ~lake)


# ---------------------------------------------------------------------------
# Drawn detail
# ---------------------------------------------------------------------------

def _seed(*parts: Any) -> int:
    return int.from_bytes(hashlib.sha256(':'.join(str(p) for p in parts).encode()).digest()[:8], 'little') % (2 ** 62)


#: Gradient noise with standard normal gradients has about this spread; each octave
#: is scaled to the spread of the smoothstep value noise it replaced (0.56), so the
#: drawn relief keeps its height and ``fbm``'s ridges their shape.
GRADIENT_NOISE_STD = .305
OCTAVE_STD = .56
#: Samples per lattice spacing where an octave is worked out before it is
#: resampled (bicubic) onto the city's cells.
NOISE_SAMPLES_PER_SPACING = 8
NOISE_BAND_ROWS = 512
GOLDEN_ANGLE = math.pi * (3 - math.sqrt(5))


def _gradient_noise(seed: int, octave: int, u: np.ndarray, v: np.ndarray) -> np.ndarray:
    """Gradient (Perlin) noise at lattice coordinates ``u`` and ``v`` (2-D arrays),
    a standard normal gradient at every lattice point."""
    from .continent_tiles import lattice_normal
    iu, iv = np.floor(u).astype(np.int32), np.floor(v).astype(np.int32)
    fu, fv = u - iu, v - iv
    u0, v0 = int(iu.min()), int(iv.min())
    ids_u = np.arange(u0, int(iu.max()) + 2)
    ids_v = np.arange(v0, int(iv.max()) + 2)
    gu = lattice_normal(seed, 2 * octave, ids_v[:, None], ids_u[None, :]).astype(np.float32).ravel()
    gv = lattice_normal(seed, 2 * octave + 1, ids_v[:, None], ids_u[None, :]).astype(np.float32).ravel()
    width = len(ids_u)
    at = (iv - v0) * width + (iu - u0)
    # Quintic fade: the gradient is continuous across every lattice line.
    wu = fu * fu * fu * (fu * (fu * 6 - 15) + 10)
    wv = fv * fv * fv * (fv * (fv * 6 - 15) + 10)
    n00 = gu[at] * fu + gv[at] * fv
    n10 = gu[at + 1] * (fu - 1) + gv[at + 1] * fv
    n01 = gu[at + width] * fu + gv[at + width] * (fv - 1)
    n11 = gu[at + width + 1] * (fu - 1) + gv[at + width + 1] * (fv - 1)
    top = n00 + wu * (n10 - n00)
    bottom = n01 + wu * (n11 - n01)
    return top + wv * (bottom - top)


def octave_noise(seed: int, grid: CityGrid, spacing_m: float, octave: int) -> np.ndarray:
    """Smooth noise over the city's cells with no preferred direction, at about
    ``spacing_m`` between its lattice points and a spread near ``OCTAVE_STD``.

    Gradient noise on a lattice turned to its own angle and shifted by its own part
    of a spacing for every octave, so no two octaves share a line and none follows
    the sheet's axes (one lattice square to the sheet drew a faint grid of ridges up
    and across rough ground). Each octave is worked out on points about an eighth of
    its spacing apart, anchored at the place, and resampled bicubic onto the cells."""
    import cv2
    turn = (_seed(seed, 'turn') % 3600) / 3600 * 2 * math.pi + octave * GOLDEN_ANGLE
    shift = np.array([_seed(seed, 'shift', octave, axis) % 1000 / 1000 for axis in (0, 1)])
    step = max(1, int(spacing_m / (NOISE_SAMPLES_PER_SPACING * grid.cell)))
    if step == 1:
        xs = grid.centres
        first, pad = 0, 0
    else:
        # Points every ``step`` cells, on the multiples of ``step`` cells nearest the
        # place, and two more each side so the bicubic resampling has its support.
        pad = 2
        first = int(math.floor(-grid.side / (2 * step))) - pad
        count = int(math.ceil(grid.side / step)) + 2 * pad + 2
        xs = (first + np.arange(count)) * step * grid.cell
    c, s = math.cos(turn), math.sin(turn)
    x = (xs / spacing_m).astype(np.float32)[None, :]
    noise = np.empty((len(xs), len(xs)), dtype=np.float32)
    # In bands of rows, so a site thousands of cells across stays within memory.
    for top in range(0, len(xs), NOISE_BAND_ROWS):
        y = (xs[top:top + NOISE_BAND_ROWS] / spacing_m).astype(np.float32)[:, None]
        u = x * np.float32(c) + y * np.float32(s) + np.float32(shift[0])
        v = y * np.float32(c) - x * np.float32(s) + np.float32(shift[1])
        noise[top:top + NOISE_BAND_ROWS] = _gradient_noise(seed, octave, u, v)
    noise *= np.float32(OCTAVE_STD / GRADIENT_NOISE_STD)
    if step == 1:
        return noise
    # cv2.resize puts sample j at output index j * step + (step - 1) / 2; the city's
    # cell i sits at (i + 0.5) * cell - half, so the crop starts where sample 0 lands.
    big = cv2.resize(noise, (len(xs) * step, len(xs) * step), interpolation=cv2.INTER_CUBIC)
    start = int(round((step - 1) / 2 - (first * step * grid.cell + grid.half) / grid.cell + .5))
    return np.ascontiguousarray(big[start:start + grid.side, start:start + grid.side])


def fbm(seed: int, grid: CityGrid, longest_m: float, shortest_m: float, hurst: float = .8,
        ridged: bool = False, widest_m: float = math.inf) -> np.ndarray:
    """Octaves from ``longest_m`` down to ``shortest_m``, summed and divided by 0.67
    of their total amplitude (an RMS near 0.84). Octaves wider than ``widest_m``
    count in that total but are not drawn."""
    total = np.zeros((grid.side, grid.side), dtype=np.float32)
    spacing, amplitude, octave, power = float(longest_m), 1.0, 0, 0.0
    while spacing >= shortest_m and octave < 12:
        if spacing <= widest_m:
            n = octave_noise(seed, grid, spacing, octave)
            if ridged:
                n = 1.6 * (.6 - np.abs(n))
            total += amplitude * n
        power += amplitude * amplitude
        amplitude *= .5 ** hurst
        spacing /= 2
        octave += 1
    return total / max(.67 * math.sqrt(power), 1e-9)


def block_mean(values: np.ndarray, rows: np.ndarray, cols: np.ndarray, shape: Tuple[int, int]):
    """Mean and count of ``values`` per source cell (nearest cell of each city cell)."""
    r = np.floor(rows + .5).astype(np.int64)
    c = np.floor(cols + .5).astype(np.int64)
    ok = (r >= 0) & (r < shape[0]) & (c >= 0) & (c < shape[1])
    idx = (r * shape[1] + c)[ok]
    count = np.bincount(idx, minlength=shape[0] * shape[1]).astype(np.float64)
    total = np.bincount(idx, weights=values[ok].astype(np.float64), minlength=shape[0] * shape[1])
    with np.errstate(invalid='ignore', divide='ignore'):
        mean = np.where(count > 0, total / np.maximum(count, 1), np.nan)
    return mean.reshape(shape), count.reshape(shape), ok, idx


# ---------------------------------------------------------------------------
# Tracing water
# ---------------------------------------------------------------------------

def contour_rings(values: np.ndarray, level: float = 0.0) -> List[np.ndarray]:
    """Closed rings where ``values`` (on cell centres) cross ``level``, in cell units
    (x the column, y the row, cell centres at whole numbers + 0.5 from the grid corner).

    Marching squares on the grid padded with a ring below the level, so every
    contour closes (water at the sheet's edge closes half a cell beyond it). A saddle
    is split by its square's mean. Rings come back unoriented.
    """
    v = np.pad(np.asarray(values, dtype=np.float64) - level, 1, constant_values=-1.0)
    rows, cols = v.shape
    a, b, c, d = v[:-1, :-1], v[:-1, 1:], v[1:, 1:], v[1:, :-1]   # tl, tr, br, bl
    case = (a > 0) * 1 + (b > 0) * 2 + (c > 0) * 4 + (d > 0) * 8
    rr, cc = np.nonzero((case != 0) & (case != 15))
    W = cols

    def hid(r, col):  # edge between (r, col) and (r, col + 1)
        return (r * W + col) * 2

    def vid(r, col):  # edge between (r, col) and (r + 1, col)
        return (r * W + col) * 2 + 1
    points: Dict[int, Tuple[float, float]] = {}

    def point(eid):
        if eid in points:
            return
        cell, vertical = divmod(eid, 2)
        r, col = divmod(cell, W)
        if vertical:
            p, q = v[r, col], v[r + 1, col]
            t = p / (p - q)
            points[eid] = (col, r + t)
        else:
            p, q = v[r, col], v[r, col + 1]
            t = p / (p - q)
            points[eid] = (col + t, r)
    links: Dict[int, List[int]] = {}

    def link(e1, e2):
        point(e1)
        point(e2)
        links.setdefault(e1, []).append(e2)
        links.setdefault(e2, []).append(e1)
    for r, col, k in zip(rr.tolist(), cc.tolist(), case[rr, cc].tolist()):
        top, right, bottom, left = hid(r, col), vid(r, col + 1), hid(r + 1, col), vid(r, col)
        if k in (1, 14):
            link(left, top)
        elif k in (2, 13):
            link(top, right)
        elif k in (4, 11):
            link(right, bottom)
        elif k in (8, 7):
            link(bottom, left)
        elif k in (3, 12):
            link(left, right)
        elif k in (6, 9):
            link(top, bottom)
        else:  # saddles 5 and 10
            centre = (a[r, col] + b[r, col] + c[r, col] + d[r, col]) / 4
            if (k == 5) == (centre > 0):
                link(left, bottom)
                link(top, right)
            else:
                link(left, top)
                link(right, bottom)
    rings = []
    seen = set()
    for start in links:
        if start in seen:
            continue
        ring = [start]
        seen.add(start)
        prev, here = None, start
        while True:
            options = [e for e in links[here] if e != prev or len(links[here]) == 1]
            nxt = next((e for e in options if e not in seen), None)
            if nxt is None:
                break
            seen.add(nxt)
            ring.append(nxt)
            prev, here = here, nxt
        if len(ring) >= 3:
            # Back to grid units of the unpadded array: subtract the pad.
            rings.append(np.array([points[e] for e in ring], dtype=np.float64) - 1.0)
    return rings


def _signed_area(ring: np.ndarray) -> float:
    x, y = ring[:, 0], ring[:, 1]
    return float(0.5 * (np.dot(x, np.roll(y, -1)) - np.dot(y, np.roll(x, -1))))


def _inside(point, ring: np.ndarray) -> bool:
    x, y = point
    xs, ys = ring[:, 0], ring[:, 1]
    xj, yj = np.roll(xs, 1), np.roll(ys, 1)
    cross = ((ys > y) != (yj > y)) & (x < (xj - xs) * (y - ys) / np.where(yj - ys == 0, 1e-12, yj - ys) + xs)
    return bool(np.count_nonzero(cross) % 2)


def _simplify(ring: np.ndarray, tolerance: float) -> np.ndarray:
    import cv2
    if len(ring) <= 8 or tolerance <= 0:
        return ring
    out = cv2.approxPolyDP(ring.astype(np.float32).reshape(-1, 1, 2), float(tolerance), True).reshape(-1, 2)
    return out.astype(np.float64) if len(out) >= 3 else ring


def water_polygons(values: np.ndarray, *, tolerance: float = .3) -> List[np.ndarray]:
    """Water bodies of a wet indicator (wet above zero) as single rings, cell units.

    Each outer ring takes its holes (islands) through a keyhole cut: the ring runs in
    to the hole along a zero-width slit, round it and back, so even-odd and non-zero
    fills and the point-in-ring test all leave the island dry.
    """
    rings = contour_rings(values, 0.0)
    if not rings:
        return []
    v = np.asarray(values)
    rows, cols = v.shape
    outers, holes = [], []
    for ring in rings:
        # The first point lies on an edge between a wet and a dry centre; the ring is
        # an outer boundary of water when the wet one is inside it.
        p = ring[0]
        if abs(p[0] - round(p[0])) < 1e-9:  # on a vertical edge: x whole, y between rows
            col = int(round(p[0]))
            r = int(math.floor(p[1]))
            pa, pb = (col, r), (col, r + 1)
        else:
            r = int(round(p[1]))
            col = int(math.floor(p[0]))
            pa, pb = (col, r), (col + 1, r)

        def wet(q):
            cx, cy = q
            return 0 <= cy < rows and 0 <= cx < cols and v[cy, cx] > 0
        wet_point = pa if wet(pa) else pb
        simple = _simplify(ring, tolerance)
        (outers if _inside(wet_point, ring) else holes).append(simple)
    outers.sort(key=lambda ring: abs(_signed_area(ring)))
    assigned: List[List[np.ndarray]] = [[] for _ in outers]
    boxes = [(o[:, 0].min(), o[:, 1].min(), o[:, 0].max(), o[:, 1].max()) for o in outers]
    for hole in holes:
        x, y = hole[0]
        for i, outer in enumerate(outers):
            b = boxes[i]
            if b[0] <= x <= b[2] and b[1] <= y <= b[3] and _inside(hole[0], outer):
                assigned[i].append(hole)
                break
    out = []
    for outer, its_holes in zip(outers, assigned):
        ring = outer if _signed_area(outer) > 0 else outer[::-1]
        for hole in sorted(its_holes, key=lambda h: float(h[:, 0].min())):
            hole = hole if _signed_area(hole) < 0 else hole[::-1]
            d = np.hypot(ring[:, 0][:, None] - hole[:, 0][None, :], ring[:, 1][:, None] - hole[:, 1][None, :])
            i, j = np.unravel_index(int(np.argmin(d)), d.shape)
            hole_loop = np.concatenate([hole[j:], hole[:j + 1]])
            ring = np.concatenate([ring[:i + 1], hole_loop, ring[i:]])
        out.append(ring)
    return out


def rasterise(rings: Sequence[np.ndarray], side: int, origin: Tuple[float, float], cell: float) -> np.ndarray:
    """Which cell centres lie inside any ring (even-odd per ring), as a bool grid."""
    mask = np.zeros((side, side), dtype=bool)
    ys = origin[1] + (np.arange(side) + .5) * cell
    xs = origin[0] + (np.arange(side) + .5) * cell
    for ring in rings:
        ring = np.asarray(ring, dtype=np.float64)
        x0, y0 = ring[:, 0], ring[:, 1]
        x1, y1 = np.roll(x0, -1), np.roll(y0, -1)
        lo, hi = np.minimum(y0, y1), np.maximum(y0, y1)
        r_start = np.clip(np.ceil((lo - origin[1]) / cell - .5).astype(int), 0, side)
        r_end = np.clip(np.ceil((hi - origin[1]) / cell - .5).astype(int), 0, side)
        here = np.zeros((side, side), dtype=bool)
        for r in range(int(r_start.min(initial=0)), int(r_end.max(initial=0))):
            y = ys[r]
            active = (lo <= y) & (hi > y)
            if not active.any():
                continue
            xa = x0[active] + (y - y0[active]) * (x1[active] - x0[active]) / (y1[active] - y0[active])
            xa.sort()
            for left, right in zip(xa[0::2], xa[1::2]):
                c0 = int(math.ceil((left - origin[0]) / cell - .5))
                c1 = int(math.ceil((right - origin[0]) / cell - .5))
                c0, c1 = max(0, c0), min(side, c1)
                if c1 > c0:
                    here[r, c0:c1] ^= True
        mask |= here
    return mask


def iou(a: np.ndarray, b: np.ndarray) -> Optional[float]:
    union = np.count_nonzero(a | b)
    return None if union == 0 else float(np.count_nonzero(a & b) / union)


# ---------------------------------------------------------------------------
# Rivers
# ---------------------------------------------------------------------------

def _clip_line(points: np.ndarray, half: float) -> List[np.ndarray]:
    """Runs of a polyline inside the square of half-side ``half`` (with a little margin)."""
    inside = (np.abs(points[:, 0]) <= half) & (np.abs(points[:, 1]) <= half)
    runs, current = [], []
    for i, ok in enumerate(inside):
        if ok or (i + 1 < len(points) and inside[i + 1]) or (i > 0 and inside[i - 1]):
            current.append(points[i])
        elif current:
            runs.append(np.array(current))
            current = []
    if current:
        runs.append(np.array(current))
    return [run for run in runs if len(run) >= 2]


def _chaikin(points: np.ndarray, rounds: int = 2) -> np.ndarray:
    for _ in range(rounds):
        if len(points) < 3:
            return points
        a, b = points[:-1], points[1:]
        q, r = .75 * a + .25 * b, .25 * a + .75 * b
        points = np.vstack([points[:1], np.column_stack([q, r]).reshape(-1, 2), points[-1:]])
    return points


def _resample(points: np.ndarray, spacing: float) -> np.ndarray:
    seg = np.hypot(*np.diff(points, axis=0).T)
    s = np.concatenate([[0], np.cumsum(seg)])
    if s[-1] <= spacing:
        return points
    t = np.linspace(0, s[-1], max(2, int(math.ceil(s[-1] / spacing)) + 1))
    return np.column_stack([np.interp(t, s, points[:, 0]), np.interp(t, s, points[:, 1])])


def meander(points: np.ndarray, width: float, source_cell_m: float, seed: int) -> np.ndarray:
    """A coarse source's straight reach given bends: about eleven widths a wavelength,
    a few widths across, never more than a sixth of the source cell off its line."""
    amplitude = min(2.5 * width + 20.0, source_cell_m / 6)
    wavelength = max(60.0, 11.0 * width)
    line = _resample(points, wavelength / 8)
    if len(line) < 3:
        return line
    s = np.concatenate([[0], np.cumsum(np.hypot(*np.diff(line, axis=0).T))])
    rng = np.random.default_rng(seed)
    phases = rng.uniform(0, 2 * math.pi, 3)
    offset = (np.sin(2 * math.pi * s / wavelength + phases[0]) * .7
              + np.sin(2 * math.pi * s / (wavelength * 2.3) + phases[1]) * .3) * amplitude
    # Ends held, so a reach still meets the one it joins.
    ramp = np.minimum(1, np.minimum(s, s[-1] - s) / max(wavelength, 1))
    tangent = np.gradient(line, axis=0)
    tangent /= np.maximum(np.hypot(tangent[:, 0], tangent[:, 1])[:, None], 1e-9)
    normal = np.column_stack([-tangent[:, 1], tangent[:, 0]])
    return line + normal * (offset * ramp)[:, None]


def carve_river(height: np.ndarray, grid: CityGrid, line: np.ndarray, width: float,
                procedural: bool) -> Tuple[np.ndarray, float, np.ndarray]:
    """Cut a river's channel, floodplain and valley sides into the heights; returns the
    heights, the channel depth and the line as it runs (downstream). The water level
    falls downstream (never rises)."""
    import cv2
    side, cell = grid.side, grid.cell
    # The level is read and drawn along a copy of the line a cell apart: each stretch of
    # the line hands its level to the ground nearest it, so a level held over a long
    # stretch and dropped at its end put a step in the valley sides, a straight ridge
    # running out from the river on both banks along the bisector at that vertex.
    dense = _resample(np.asarray(line, dtype=np.float64), cell)
    pix = (dense - np.array(grid.origin)) / cell - .5
    cols = np.clip(np.round(pix[:, 0]).astype(int), -1, side)
    rows = np.clip(np.round(pix[:, 1]).astype(int), -1, side)
    ok = (cols >= 0) & (cols < side) & (rows >= 0) & (rows < side)
    if ok.sum() < 2:
        return height, 0.0, line
    samples = height[rows[ok], cols[ok]].astype(np.float64)
    tenth = max(1, len(samples) // 5)
    if samples[:tenth].mean() + 1.0 < samples[-tenth:].mean():
        # Drawn the wrong way: a river runs from its higher end.
        return carve_river(height, grid, line[::-1].copy(), width, procedural)
    # The level a little below the lowest ground near the line, falling downstream...
    lowest = np.minimum.accumulate(samples - .5)
    along = np.concatenate([[0], np.cumsum(np.hypot(*np.diff(dense, axis=0).T))])[ok]
    # ...and falling smoothly: each drop is eased in upstream at a grade a little steeper
    # than the river's own (never above the lowest ground), then softened over a few
    # widths, so the valley sides fall with it rather than in steps.
    grade = float(np.clip(1.5 * (lowest[0] - lowest[-1]) / max(along[-1] - along[0], cell), .004, .05))
    level = np.minimum.accumulate((lowest + grade * along)[::-1])[::-1] - grade * along
    sigma = max(3.0, width / cell)
    reach = int(math.ceil(3 * sigma))
    if len(level) > 2 and reach >= 1:
        kernel = np.exp(-.5 * (np.arange(-reach, reach + 1) / sigma) ** 2)
        level = np.convolve(np.pad(level, reach, mode='edge'), kernel / kernel.sum(), mode='valid')
        level = np.minimum.accumulate(level)
    idx = np.arange(len(dense))
    full = np.interp(idx, idx[ok], level)
    canvas = np.zeros((side, side), dtype=np.uint8)
    levels = np.zeros((side, side), dtype=np.float32)
    pts = np.round(pix * 16).astype(np.int32)
    for i in range(len(dense) - 1):
        cv2.line(canvas, tuple(pts[i]), tuple(pts[i + 1]), 255, 1, cv2.LINE_8, 4)
        cv2.line(levels, tuple(pts[i]), tuple(pts[i + 1]), float(full[i]), 1, cv2.LINE_8, 4)
    if not canvas.any():
        return height, 0.0, line
    dist, labels = cv2.distanceTransformWithLabels(np.where(canvas > 0, 0, 255).astype(np.uint8),
                                                   cv2.DIST_L2, 5, labelType=cv2.DIST_LABEL_PIXEL)
    on = np.flatnonzero(canvas.ravel() > 0)
    nearest_level = levels.ravel()[on[np.maximum(labels.ravel() - 1, 0)]].reshape(side, side)
    # The ground takes the level of its nearest stretch of line, so the level steps a
    # little from one stretch to the next; softened, those steps draw no rays of fine
    # lines fanning out from a bend. The rays part as they leave the line, so the
    # softening widens with the distance.
    nearest_level = nearest_level.astype(np.float32)
    near = cv2.GaussianBlur(nearest_level, (0, 0), 3, borderType=cv2.BORDER_REPLICATE)
    far = cv2.GaussianBlur(nearest_level, (0, 0), 12, borderType=cv2.BORDER_REPLICATE)
    t = np.clip(dist / 40.0, 0, 1)
    nearest_level = near * (1 - t) + far * t
    d = dist * cell
    half = width / 2
    depth = float(max(.8, min(6.0, width / 15)))
    # A floodplain a few widths either side on a drawn reach; the source's own valley
    # stands where the source is fine enough to have one.
    plain = (max(2.5 * width, 40.0) if procedural else max(.6 * width, 10.0))
    valley = nearest_level + np.where(d <= half, -depth,
                                      np.where(d <= half + plain, .6 + .004 * (d - half),
                                               .6 + .004 * plain + .07 * (d - half - plain)))
    return np.minimum(height, valley.astype(np.float32)), depth, line


# ---------------------------------------------------------------------------
# The site
# ---------------------------------------------------------------------------

def _feather(known: np.ndarray, cells: float) -> np.ndarray:
    """A weight rising from 0 at the edge of ``known`` to 1 ``cells`` inside it."""
    import cv2
    if known.all():
        return np.ones_like(known, dtype=np.float32)
    inside = cv2.distanceTransform(known.astype(np.uint8), cv2.DIST_L2, 5)
    return np.clip(inside / max(cells, 1.0), 0, 1).astype(np.float32)


def build_field(grid: CityGrid, layers: Sequence[Layer], *, seed: int,
                shore: Optional[Mapping[str, Any]] = None,
                main_river: Optional[Mapping[str, Any]] = None, salt_lakes: bool = False) -> Dict[str, Any]:
    """The field over ``grid`` from ``layers`` (coarsest first). Returns heights (float32
    metres), water bodies, cliffs, provenance and fidelity numbers.

    ``shore`` ({kind, bearing_deg, distance_m}) and ``main_river`` ({course, width_m,
    name}) carry the settlement recipe's placement for a coarse site: when the finest
    source is coarser than ``PROCEDURAL_ABOVE_M``, a recorded shore is drawn at the
    recipe's distance along its bearing (its shape still the source's), and the
    recipe's river course is the main river.

    A source's salt pans are salt flats (kind ``salt``): dry crust, dead level, outside the
    water. With ``salt_lakes`` (the recipe's lake is a seasonal salt pan,
    ``waterSystem.lakeRegime``), the lakes are salt flats too, the recipe's shore theirs.
    """
    side = grid.side
    n, lat_l, lon_l = grid.lattice()
    height = np.zeros((side, side), dtype=np.float32)
    sea = np.zeros((side, side), dtype=np.float32)
    lake = np.zeros((side, side), dtype=np.float32)
    salt = np.zeros((side, side), dtype=np.float32)
    # The water as plain bilinear resampling gives it, a smoothed shore's staircase.
    sea_ref = np.zeros((side, side), dtype=np.float32)
    lake_ref = np.zeros((side, side), dtype=np.float32)
    source_cell = np.zeros((side, side), dtype=np.float32)
    roughness = np.zeros((side, side), dtype=np.float32)
    lake_ids = np.full((side, side), -1, dtype=np.int64)
    coords = []
    provenance = []
    for layer in layers:
        r_l, c_l = layer.locate(lat_l, lon_l)
        rows, cols = grid.spread(np.asarray(r_l, dtype=np.float64)), grid.spread(np.asarray(c_l, dtype=np.float64))
        h, s_ref, lk_ref, sl, coverage = _remap_many(
            (layer.elevation, layer.sea, layer.lake, layer.salt, layer.known), rows, cols)
        s, lk = s_ref, lk_ref
        if layer.cell_m >= SMOOTH_SHORE_CELLS * grid.cell and side * grid.cell >= 1.5 * layer.cell_m:
            # A source whose cells are wide on the sheet and more than one across it: its
            # shore drawn as a curve, not as the staircase of its cells.
            smooth_sea = _smooth_water(layer.sea, rows, cols)
            smooth_lake = _smooth_water(layer.lake, rows, cols)
            s = s if smooth_sea is None else smooth_sea
            lk = lk if smooth_lake is None else smooth_lake
            if layer.salt.any():
                smooth_salt = _smooth_water(layer.salt, rows, cols)
                sl = sl if smooth_salt is None else smooth_salt
        known = coverage > .999
        inside = (rows > -.5) & (rows < layer.elevation.shape[0] - .5) & (cols > -.5) & (cols < layer.elevation.shape[1] - .5)
        known &= inside
        if not known.any():
            continue
        # Roughness: the spread of the source round each cell, which sizes drawn relief.
        spread = _remap(_local_std(layer.elevation), rows, cols)
        w = _feather(known, max(4.0, min(side / 10, 3 * layer.cell_m / grid.cell)))
        if not provenance:
            w = np.ones_like(w)
        height = height * (1 - w) + h * w
        sea = sea * (1 - w) + s * w
        lake = lake * (1 - w) + lk * w
        salt = salt * (1 - w) + sl * w
        sea_ref = sea_ref * (1 - w) + s_ref * w
        lake_ref = lake_ref * (1 - w) + lk_ref * w
        source_cell = source_cell * (1 - w) + layer.cell_m * w
        roughness = roughness * (1 - w) + spread * w
        if layer.lake_id is not None:
            ids = layer.lake_id[np.clip(np.round(rows).astype(int), 0, layer.lake_id.shape[0] - 1),
                                np.clip(np.round(cols).astype(int), 0, layer.lake_id.shape[1] - 1)]
            lake_ids = np.where((w > .5) & (ids >= 0), ids, lake_ids)
        coords.append((layer, rows, cols, known, w))
        provenance.append({'layer': 'height', 'source': layer.source, 'cell_m': round(layer.cell_m, 2),
                           'share': round(float(np.mean(w)), 4), **layer.meta})
    base = height.copy()
    finest = min((c[0] for c in coords), key=lambda layer: layer.cell_m) if coords else None
    coarse = finest is None or finest.cell_m > PROCEDURAL_ABOVE_M

    # Drawn relief inside coarse source cells, sized by the source's own roughness and
    # only at wavelengths the source cannot hold.
    detail = np.zeros_like(height)
    procedural = source_cell > PROCEDURAL_ABOVE_M
    if procedural.any():
        longest = float(np.percentile(source_cell[procedural], 50)) / 2
        shortest = max(4 * grid.cell, 20.0)
        if longest > shortest:
            # Even a plain the world calls level has some lie to it: 4 m, and up to
            # 24 m in a cell 50 km or more across.
            floor = 4.0 + .0004 * np.minimum(source_cell, 50_000.0)
            scale = np.clip(np.maximum(roughness, floor), 0, 1500) * .5
            rough = np.clip(roughness / 300.0, 0, 1)
            # Waves wider than the sheet would only tilt it: that lie is the world's
            # own heights' to give.
            widest = grid.side * grid.cell
            smooth = fbm(_seed(seed, 'relief'), grid, longest, shortest, hurst=.85, widest_m=widest)
            ridges = fbm(_seed(seed, 'ridges'), grid, longest, shortest, hurst=.9, ridged=True, widest_m=widest)
            detail = scale * ((1 - .6 * rough) * smooth + .6 * rough * ridges)
            # A source as fine as 200 m keeps almost all of its own shape.
            detail *= np.clip((source_cell - PROCEDURAL_ABOVE_M) / (4 * PROCEDURAL_ABOVE_M), 0, 1)
            provenance.append({'layer': 'height', 'source': 'drawn', 'kind': 'fbm+ridges',
                               'longest_m': round(longest, 1), 'shortest_m': round(shortest, 1),
                               'conserved_to': 'source cell means'})
    height = height + detail

    # Water indicators: wet above zero. A coarse coast gets drawn forms; a recorded
    # shore on a coarse site stands where the recipe draws it.
    wet_sea = sea - .5
    wet_lake = lake - .5
    # Fidelity is measured against the source as resampled (a coarse source's shore
    # smoothed), and against plain bilinear resampling for the record.
    reference = (sea >= .5) | (lake >= .5)
    bilinear = (sea_ref >= .5) | (lake_ref >= .5)
    shifted = None
    if coarse and shore and shore.get('kind') in ('coast', 'lake'):
        shifted = _place_shore(grid, wet_sea if shore['kind'] == 'coast' else wet_lake, shore)
        if shifted is not None:
            field, offset = shifted
            if shore['kind'] == 'coast':
                wet_sea = field
            else:
                wet_lake = field
            reference = (wet_sea > 0) | (wet_lake > 0)
            provenance.append({'layer': 'water', 'source': 'recipe', 'kind': f"{shore['kind']} placed",
                               'shift_m': round(offset, 1), 'bearing_deg': shore.get('bearing_deg')})
    forms = np.clip((source_cell - PROCEDURAL_ABOVE_M) / (4 * PROCEDURAL_ABOVE_M), 0, 1)
    if forms.any():
        # Displacement about 4% of the source cell, at most 60 m and 0.6% of the
        # sheet, on wavelengths below the cell and a third of the sheet: bends and
        # coves, never a shore moved bodily.
        displacement = np.minimum(np.minimum(.04 * source_cell, 60.0), .006 * grid.side * grid.cell) * forms
        wiggle = fbm(_seed(seed, 'coast'), grid,
                     max(8 * grid.cell, min(float(np.median(source_cell)) / 6, grid.side * grid.cell / 3)),
                     max(3 * grid.cell, 15.0), hurst=.7)
        gradient = _gradient_magnitude(wet_sea, grid.cell)
        wet_sea = wet_sea + wiggle * displacement * np.maximum(gradient, 1.0 / np.maximum(source_cell, 1))
        gradient = _gradient_magnitude(wet_lake, grid.cell)
        wet_lake = wet_lake + wiggle * displacement * np.maximum(gradient, 1.0 / np.maximum(source_cell, 1))
    lake_mask = wet_lake > 0
    sea_mask = (wet_sea > 0) & ~lake_mask
    # Salt flats: the source's salt pans, and its lakes where they are seasonal salt pans.
    wet_salt = salt - .5
    if salt_lakes:
        wet_salt = np.maximum(wet_salt, wet_lake)
        reference = reference & ~(lake_mask & ~sea_mask)
        bilinear = bilinear & ~(lake_ref >= .5)
        lake_mask = np.zeros_like(lake_mask)
        wet_lake = np.full_like(wet_lake, -1.0)
    salt_mask = (wet_salt > 0) & ~lake_mask & ~sea_mask
    if forms.any() and sea_mask.any():
        # A coarse source's heights say nothing of the shore itself: the land comes
        # down to the sea on a slope as rough as the ground round it.
        import cv2
        reach = cv2.distanceTransform((~sea_mask).astype(np.uint8), cv2.DIST_L2, 5) * grid.cell
        grade = np.clip(roughness / 2000.0, .01, .15)
        ramp = .5 + grade * reach
        height = np.where(forms > 0, height * (1 - forms) + np.minimum(height, ramp) * forms, height)

    # Rivers: the finest layer's lines in the frame, downstream, clipped to the sheet.
    rivers = _rivers(grid, coords, main_river, coarse, seed)
    for body in rivers:
        line = np.array(body['centreline'])
        height, depth, line = carve_river(height, grid, line, body['width_m'],
                                          procedural=body.pop('_procedural', coarse))
        body['centreline'] = np.round(line, 2).tolist()
        body['depth_m'] = round(depth, 2)

    # Conservation: the field's mean over each source cell is the cell's height,
    # wherever the cell is covered by enough city cells to say so.
    conservation = None
    finest_coords = next((c for c in coords if c[0] is finest), None)
    full = None
    if finest is not None and finest.cell_m >= CONSERVE_MIN_CELLS * grid.cell:
        _layer, rows, cols, known, w = finest_coords
        target = finest.elevation.astype(np.float64)
        # Only dry source cells: a shore cell's mean is the shore's business.
        full = _full_cells(rows, cols, target.shape, finest.cell_m / grid.cell) & (finest.sea < .5) & (finest.lake < .5)
        for _ in range(3):
            mean = block_mean(height, rows, cols, target.shape)[0]
            residual = np.nan_to_num(np.where(full, mean - target, 0.0))
            height = height - (_remap(_deconvolve(residual).astype(np.float32), rows, cols) * w)
        conservation = {'source': finest.source, 'cells': int(full.sum()),
                        **_conserved(height, finest_coords, full)}

    # The ground agrees with its water: the sea below its datum, lakes below their rim,
    # dry ground above the sea.
    height = np.where(sea_mask, np.minimum(height, -1.0), height)
    dry = ~sea_mask & ~lake_mask
    # Where the smoothed shore gave the land a strip the plain resampling had under water,
    # that strip is dry ground too.
    height = np.where(dry & ((base > 0) | bilinear), np.maximum(height, .3), height)
    bodies = []
    bodies += _standing_bodies(grid, wet_sea, sea_mask, 'sea', None, shore)
    lake_bodies = _standing_bodies(grid, wet_lake, lake_mask, 'lake', lake_ids, shore)
    for body in lake_bodies:
        body_mask = rasterise([np.array(body['polygon'])], side, grid.origin, grid.cell)
        rim = _rim(body_mask) & dry
        level = (float(np.percentile(height[rim], 20)) if rim.any() else
                 float(np.median(height[body_mask])) if body_mask.any() else 0.0)
        body['level_m'] = round(level, 2)
        height = np.where(body_mask, np.minimum(height, level - 1.0), height)
    bodies += lake_bodies
    # A salt flat's crust is dead level, at the low ground of its basin.
    salt_bodies = _standing_bodies(grid, wet_salt, salt_mask, 'salt', None, shore if salt_lakes else None)
    crust = np.zeros_like(dry)
    for body in salt_bodies:
        body_mask = rasterise([np.array(body['polygon'])], side, grid.origin, grid.cell) & dry
        if body_mask.any():
            level = max(.3, float(np.percentile(height[body_mask], 20)))
            body['level_m'] = round(level, 2)
            height = np.where(body_mask, level, height)
            crust |= body_mask
    bodies += salt_bodies
    bodies += rivers
    if conservation is not None:
        # The water's levels moved some shore cells; the dry ground takes the difference
        # back, so a source cell keeps its mean with its shore drawn in.
        _layer, rows, cols, known, w = finest_coords
        target = finest.elevation.astype(np.float64)
        for _ in range(2):
            mean = block_mean(height, rows, cols, target.shape)[0]
            residual = np.nan_to_num(np.where(full, mean - target, 0.0))
            correction = _remap(_deconvolve(residual).astype(np.float32), rows, cols) * w
            # A salt flat's crust keeps its level, as the water does.
            height = np.where(dry & ~crust, height - correction, height)
            height = np.where(dry & ~crust & (base > 0), np.maximum(height, .3), height)
        # The same measure once the water has its level.
        after = _conserved(height, finest_coords, full)
        conservation.update({f'after_water_{k}': v for k, v in after.items()})
    rms = None
    if finest_coords is not None:
        _layer, rows, cols, known, w = finest_coords
        sampled = _remap(finest.elevation, rows, cols)
        keep = known & dry & (np.abs(detail) < 1e9)
        if keep.any():
            rms = round(float(np.sqrt(np.mean((height[keep] - sampled[keep]) ** 2))), 3)
    cliffs = _cliffs(grid, height, dry)
    final_mask = rasterise([np.array(b['polygon']) for b in bodies if b.get('polygon') and b['kind'] != 'salt'], side, grid.origin, grid.cell)
    fidelity = {
        'water_iou': iou(final_mask, reference),
        'water_iou_bilinear': iou(final_mask, bilinear),
        'water_cells': int(final_mask.sum()), 'reference_cells': int(reference.sum()),
        'conservation': conservation,
        'height_rms_vs_source_m': rms,
        'finest_source': finest.source if finest else None,
        'finest_cell_m': round(finest.cell_m, 2) if finest else None,
    }
    provenance.append({'layer': 'water', 'source': finest.source if finest else 'none',
                       'bodies': len(bodies), 'rivers': len(rivers)})
    return {'height': height, 'water': bodies, 'cliffs': cliffs, 'provenance': provenance,
            'fidelity': fidelity, 'reference': reference, 'mask': final_mask}


def _deconvolve(residual: np.ndarray, rounds: int = 10) -> np.ndarray:
    """The node values whose bilinear spread has ``residual`` as its cell means.

    A bilinear hat's mean over its own cell is 3/4 in each axis and 1/8 over each
    neighbour, so the means are the nodes under the stencil (1/8, 3/4, 1/8) squared;
    Jacobi rounds on the small source grid undo it (the stencil is diagonally dominant).
    """
    k = np.array([.125, .75, .125])

    def smear(values):
        v = np.pad(values, 1, mode='edge')
        rows = k[0] * v[:-2] + k[1] * v[1:-1] + k[2] * v[2:]
        return k[0] * rows[:, :-2] + k[1] * rows[:, 1:-1] + k[2] * rows[:, 2:]
    nodes = residual / .5625
    for _ in range(rounds):
        nodes = nodes + (residual - smear(nodes)) / .5625
    return nodes


def _conserved(height: np.ndarray, coords, full: np.ndarray) -> Dict[str, Any]:
    layer, rows, cols, _known, _w = coords
    mean = block_mean(height, rows, cols, layer.elevation.shape)[0]
    diff = np.abs(mean - layer.elevation)[full]
    if not diff.size:
        return {'max_abs_m': None, 'mean_abs_m': None, 'within_1m_share': None}
    return {'max_abs_m': round(float(diff.max()), 3), 'mean_abs_m': round(float(diff.mean()), 3),
            'within_1m_share': round(float(np.mean(diff <= 1.0)), 4)}


def _local_std(values: np.ndarray) -> np.ndarray:
    v = np.pad(values.astype(np.float64), 1, mode='edge')
    stack = [v[1 + dr:v.shape[0] - 1 + dr, 1 + dc:v.shape[1] - 1 + dc] for dr in (-1, 0, 1) for dc in (-1, 0, 1)]
    stack = np.stack(stack)
    # Sea floor relief does not roughen a coast town's land.
    return np.std(np.maximum(stack, -50.0), axis=0).astype(np.float32)


def _gradient_magnitude(values: np.ndarray, cell: float) -> np.ndarray:
    gy, gx = np.gradient(values.astype(np.float64), cell)
    return np.hypot(gx, gy).astype(np.float32)


def _full_cells(rows: np.ndarray, cols: np.ndarray, shape, cells_across: float) -> np.ndarray:
    """Source cells the city grid covers wholly (their count of city cells near the full)."""
    _mean, count, _ok, _idx = block_mean(np.zeros(rows.shape, dtype=np.float32), rows, cols, shape)
    return count >= .9 * cells_across * cells_across


def _rim(mask: np.ndarray) -> np.ndarray:
    import cv2
    grown = cv2.dilate(mask.astype(np.uint8), np.ones((5, 5), np.uint8)) > 0
    return grown & ~mask


def _place_shore(grid: CityGrid, wet: np.ndarray, shore: Mapping[str, Any]):
    """Move a coarse shore so it stands ``distance_m`` from the centre along its bearing.

    Only the indicator moves (sampled again with an offset), so the shore keeps the
    shape the source gives it. Returns (indicator, offset metres) or None when the
    shore already stands near the recipe's distance.
    """
    bearing = math.radians(float(shore.get('bearing_deg') or 0.0))
    u = np.array([math.sin(bearing), -math.cos(bearing)])
    want = float(shore['distance_m'])
    # Where the indicator crosses zero along the bearing (from the centre outward).
    steps = np.arange(0, grid.half * 1.5, grid.cell / 2)
    xs, ys = steps * u[0], steps * u[1]
    c = np.clip(((xs - grid.origin[0]) / grid.cell - .5), 0, grid.side - 1)
    r = np.clip(((ys - grid.origin[1]) / grid.cell - .5), 0, grid.side - 1)
    along = _remap(wet, r[None, :].astype(np.float32), c[None, :].astype(np.float32))[0]
    crossing = np.flatnonzero(along > 0)
    found = float(steps[crossing[0]]) if crossing.size and along[0] <= 0 else (0.0 if along[0] > 0 else math.inf)
    if math.isfinite(found) and abs(found - want) <= max(.25 * want, 3 * grid.cell) and found > 0:
        return None
    if not math.isfinite(found):
        # No shore on the sheet: a straight one, square to the bearing, a ramp across
        # a cell of the source so the coast forms still have a gradient to bend.
        x = grid.centres
        X, Y = np.meshgrid(x, x)
        along_m = X * u[0] + Y * u[1]
        return ((along_m - want) / max(500.0, grid.half)).astype(np.float32), want
    offset = found - want
    rows = (np.arange(grid.side, dtype=np.float32)[:, None] + offset * u[1] / grid.cell) * np.ones((1, grid.side), np.float32)
    cols = (np.arange(grid.side, dtype=np.float32)[None, :] + offset * u[0] / grid.cell) * np.ones((grid.side, 1), np.float32)
    moved = _remap(wet, rows, cols)
    if offset > 0:
        # Water carried in from beyond the sheet's edge: continue the indicator's slope.
        x = grid.centres
        X, Y = np.meshgrid(x, x)
        beyond = (X + offset * u[0] < x[0]) | (X + offset * u[0] > x[-1]) | (Y + offset * u[1] < x[0]) | (Y + offset * u[1] > x[-1])
        if beyond.any():
            along_m = X * u[0] + Y * u[1]
            moved = np.where(beyond, np.maximum(moved, ((along_m - want) / max(500.0, grid.half))), moved)
    return moved.astype(np.float32), offset


def _standing_bodies(grid: CityGrid, wet: np.ndarray, mask: np.ndarray, kind: str,
                     lake_ids: Optional[np.ndarray], shore: Optional[Mapping[str, Any]]) -> List[Dict[str, Any]]:
    if not mask.any():
        return []
    values = np.where(mask, np.maximum(wet, 1e-3), np.minimum(wet, -1e-3))
    rings = water_polygons(values, tolerance=.3)
    out = []
    for k, ring in enumerate(rings):
        if abs(_signed_area(ring)) < 2:  # smaller than two cells
            continue
        metres = np.column_stack([grid.origin[0] + (ring[:, 0] + .5) * grid.cell,
                                  grid.origin[1] + (ring[:, 1] + .5) * grid.cell])
        body = {'id': f'{kind}-{len(out) + 1}', 'kind': kind, 'source': 'site',
                'polygon': np.round(metres, 2).tolist()}
        if kind == 'lake' and lake_ids is not None:
            inner = rasterise([metres], grid.side, grid.origin, grid.cell)
            ids = lake_ids[inner & (lake_ids >= 0)]
            if ids.size:
                identities, counts = np.unique(ids, return_counts=True)
                body['lake_id'] = int(identities[counts.argmax()])
        out.append(body)
    if shore and shore.get('name') and shore.get('kind') == ('coast' if kind == 'sea' else 'lake') and out:
        # The recipe's named water is the body nearest the centre.
        nearest = min(out, key=lambda b: _distance_to_ring((0.0, 0.0), np.array(b['polygon'])))
        nearest['name'] = str(shore['name'])[:80]
    return out


def _distance_to_ring(p, ring: np.ndarray) -> float:
    a, b = ring, np.roll(ring, -1, axis=0)
    d = b - a
    t = np.clip(((p[0] - a[:, 0]) * d[:, 0] + (p[1] - a[:, 1]) * d[:, 1]) / np.maximum((d ** 2).sum(1), 1e-12), 0, 1)
    return float(np.min(np.hypot(p[0] - a[:, 0] - t * d[:, 0], p[1] - a[:, 1] - t * d[:, 1])))


def _rivers(grid: CityGrid, coords, main_river, coarse: bool, seed: int) -> List[Dict[str, Any]]:
    """River centrelines in the frame from the finest layer that has any on the sheet."""
    half = grid.half * 1.05
    out: List[Dict[str, Any]] = []
    for layer, rows, cols, known, w in sorted(coords, key=lambda c: c[0].cell_m):
        if not layer.rivers and not (layer.source == 'world' and main_river):
            continue
        procedural = layer.cell_m > PROCEDURAL_ABOVE_M
        lines = []
        for river in layer.rivers:
            lat = np.array([p[0] for p in river['points']])
            lon = np.array([p[1] for p in river['points']])
            x, y = grid.to_frame(lat, lon)
            # Every source's lines run downstream; carve_river turns any that do not.
            points = np.column_stack([x, y])
            for run in _clip_line(points, half * 2):
                lines.append((river, run))
        if procedural and main_river and main_river.get('course'):
            # The recipe's main river replaces the reach it was drawn from.
            course = np.array(main_river['course'], dtype=np.float64)
            lines = [(r, run) for r, run in lines if _line_distance(run, course) > 3 * max(main_river['width_m'], 30)]
            lines.insert(0, ({'id': 'main', 'discharge_m3s': None, 'name': main_river.get('name'),
                              'width_m': main_river['width_m']}, course))
        kept = []
        for river, run in lines:
            width = float(river.get('width_m') or river_width_m(river.get('discharge_m3s')))
            # A river line on a coarse source is a few cells long; the city's sheet
            # shows its bends.
            run = _chaikin(run, 2) if not procedural else meander(run, width, layer.cell_m, _seed(seed, river['id']))
            inside = _clip_line(run, half)
            for part in inside:
                if len(part) < 2 or float(np.hypot(*np.diff(part, axis=0).T).sum()) < 2 * grid.cell:
                    continue
                body = {'id': f"river-{len(out) + len(kept) + 1}", 'kind': 'river', 'source': layer.source,
                        'centreline': np.round(part, 2).tolist(), 'width_m': round(width, 2),
                        '_procedural': procedural}
                if river.get('discharge_m3s'):
                    body['discharge_m3s'] = round(float(river['discharge_m3s']), 2)
                if river.get('name'):
                    body['name'] = str(river['name'])[:80]
                kept.append(body)
        if kept:
            out += kept
            break
    if main_river and main_river.get('name') and out and not any(b.get('name') == main_river['name'] for b in out):
        nearest = min(out, key=lambda b: _line_distance(np.array(b['centreline']), np.zeros((1, 2))))
        nearest['name'] = str(main_river['name'])[:80]
    return out


def _line_distance(a: np.ndarray, b: np.ndarray) -> float:
    """The least distance from any vertex of ``b`` to the polyline ``a``."""
    if len(a) < 2:
        return float(np.min(np.hypot(*(b[:, None, :] - a[None, :, :]).transpose(2, 0, 1))))
    p, q = a[:-1], a[1:]
    d = q - p
    best = math.inf
    for point in b[:: max(1, len(b) // 64)]:
        t = np.clip(((point[0] - p[:, 0]) * d[:, 0] + (point[1] - p[:, 1]) * d[:, 1]) / np.maximum((d ** 2).sum(1), 1e-12), 0, 1)
        best = min(best, float(np.min(np.hypot(point[0] - p[:, 0] - t * d[:, 0], point[1] - p[:, 1] - t * d[:, 1]))))
    return best


def _cliffs(grid: CityGrid, height: np.ndarray, dry: np.ndarray) -> List[List[List[float]]]:
    """Outlines of dry ground steeper than CLIFF_SLOPE, as closed polylines in the frame."""
    gy, gx = np.gradient(height.astype(np.float64), grid.cell)
    steep = (np.hypot(gx, gy) > CLIFF_SLOPE) & dry
    if np.count_nonzero(steep) < 4:
        return []
    # Outlines only (a cliff is a line to cross, not an area with holes), the largest
    # first, specks under CLIFF_MIN_CELLS left as merely steep ground.
    rings = [ring for ring in contour_rings(np.where(steep, 1.0, -1.0)) if abs(_signed_area(ring)) >= CLIFF_MIN_CELLS]
    rings.sort(key=lambda ring: -abs(_signed_area(ring)))
    out = []
    for ring in rings[:CLIFF_MAX_LINES]:
        ring = _simplify(ring, .6)
        metres = np.column_stack([grid.origin[0] + (ring[:, 0] + .5) * grid.cell,
                                  grid.origin[1] + (ring[:, 1] + .5) * grid.cell])
        out.append(np.round(np.vstack([metres, metres[:1]]), 2).tolist())
    return out


# ---------------------------------------------------------------------------
# The answer
# ---------------------------------------------------------------------------

def _river_names(folder: str) -> Dict[str, str]:
    from .manifest import read_json
    summary = read_json(os.path.join(folder, 'world_summary.json'), {}) or {}
    return dict(((summary.get('names') or {}).get('rivers') or {}))


def _features(folder: str) -> List[Dict[str, Any]]:
    from .manifest import read_json
    return (read_json(os.path.join(folder, 'world_features.geojson'), {}) or {}).get('features') or []


def site_layers(folder: str, grid: CityGrid, *, region: Optional[str], place_id: str,
                features: Sequence[Mapping[str, Any]]) -> List[Layer]:
    """Every source holding the site, coarsest first (the world always)."""
    from .region_gazetteer import parse_region
    n, lat_l, lon_l = grid.lattice()
    layers = [world_layer(folder, lat_l, lon_l, grid.radius_km, features, _river_names(folder))]
    try:
        layers += sorted(continent_layers(folder, lat_l, lon_l), key=lambda l: -l.cell_m)
    except (OSError, ValueError, KeyError):
        pass
    parsed = parse_region(region) if region else None
    if region and parsed is None:
        try:
            child = child_map_layer(folder, region, place_id)
        except (OSError, ValueError, KeyError):
            child = None
        if child is not None:
            layers.append(child)
    explicit = parsed if region and parsed and ':' in str(region) else ((parsed[0], None) if parsed else None)
    try:
        layers += sorted(region_layers(folder, lat_l, lon_l, explicit), key=lambda l: -l.cell_m)
    except (OSError, ValueError, KeyError):
        pass
    return layers


def _primary_plane(folder: str, lat: float, lon: float, region: Optional[str]):
    """The equal-area plane the city is framed on: the region map's or continent's that
    holds the place (finest first), else None for the local tangent plane."""
    from .region_gazetteer import parse_region
    from . import region_maps as rm
    lat_l, lon_l = np.array([[lat]]), np.array([[lon]])
    parsed = parse_region(region) if region else None
    root = rm.regions_dir(folder)
    if os.path.isdir(root):
        for rid in sorted(os.listdir(root)):
            if parsed and rid != parsed[0]:
                continue
            try:
                spec = rm.read_spec(folder, rid)
                plan = rm.plan_level(folder, spec, 'standard')
            except (KeyError, OSError, ValueError, rm.RegionError):  # not this site's
                continue
            frame = plan['steps'][-1].frame
            x, y = frame.forward_km(lat, lon)
            x0, x1, y0, y1 = spec['frame']['bounds_km']
            if np.isfinite(x) and x0 <= float(x) <= x1 and y0 <= float(y) <= y1:
                return frame
    return None


def city_site(folder: str, world_id: str, place_id: str, *, extent_m: float | None = None,
              cell_m: float | None = None, region: str | None = None,
              season: str = 'annual') -> dict:
    from .settlement_context import settlement_context
    # The city builder's reading: a fort opens as its walled garrison town, not the
    # castle alone that Settlement Studio draws.
    context = settlement_context(folder, world_id, place_id, season, region=region, for_city=True)
    recipe = context['recipe']
    # The town sheet can have named inns before an author saves its roster.
    # Take the same reading here, without writing a roster by opening a city.
    population = int(recipe['settlement']['population'])
    if not region:
        from .town_services import city_roster
        recipe['worldContext']['town_roster'] = city_roster(str(folder), place_id, population)
    cell = default_cell_m(population) if cell_m is None else float(cell_m)
    extent = default_extent_m(population) if extent_m is None else float(extent_m)
    area = recipe['settlement'].get('targetAreaKm2')
    if area and extent_m is None:
        extent = min(MAX_EXTENT_M, max(3000, math.ceil(38 * math.sqrt(area / math.pi)) * 100))
    if area and cell_m is None:
        cell = max(cell, math.ceil(extent / 2048))
    if not MIN_EXTENT_M <= extent <= MAX_EXTENT_M:
        raise ValueError(f'Choose a site from {MIN_EXTENT_M:,} to {MAX_EXTENT_M:,} metres across')
    if not 1 <= cell <= 100:
        raise ValueError('Choose terrain cells from 1 to 100 metres')
    side = math.ceil(extent / cell)
    if side > MAX_SIDE_CELLS:
        raise ValueError(f'A site is at most {MAX_SIDE_CELLS:,} cells across; use larger cells')
    world_context = recipe.get('worldContext') or {}
    evidence = world_context.get('evidence') or {}
    source = world_context.get('source') or {}
    lat, lon = _number(source.get('lat')), _number(source.get('lon'))
    from .manifest import read_json
    config = read_json(os.path.join(folder, 'world_config.json'), {}) or {}
    radius_km = _number(config.get('radius_km')) or 6371.0
    plane = _primary_plane(folder, lat, lon, region) if lat is not None and lon is not None else None
    from .planar_grid import sheet_of
    sheet = sheet_of(config)
    if sheet is not None:
        # A flat world's town is framed on its sheet, which frame degrees
        # map onto linearly (world/planar_grid.py ``Sheet``), its cells sized
        # by the sheet's equivalent radius.
        radius_km = sheet.radius_km
        plane = plane or sheet
    grid = CityGrid(side, cell, lat or 0.0, lon or 0.0, radius_km, plane)
    features = _features(folder)
    layers = site_layers(folder, grid, region=region, place_id=place_id, features=features)
    water = recipe.get('waterSystem') or {}
    surface = water.get('surface')
    shore = None
    radius = plan_radius_m(population)
    # The recipe measures on the local tangent plane; an equal-area frame is turned
    # from it by the site's grid convergence.
    turn = grid.north_rad
    if surface in ('coast', 'lake'):
        placed = _number(water.get('shoreDistanceM'))
        shore = {'kind': surface, 'bearing_deg': (_number(water.get('bearingDeg')) or 0.0) + math.degrees(turn),
                 'distance_m': max(placed, .3 * radius) if placed is not None else .72 * radius,
                 'name': water.get('waterName')}
    main_river = None
    if surface == 'river' and water.get('course'):
        course = np.asarray(water['course'], dtype=np.float64)
        course = np.column_stack([course[:, 0] * math.cos(turn) - course[:, 1] * math.sin(turn),
                                  course[:, 0] * math.sin(turn) + course[:, 1] * math.cos(turn)])
        main_river = {'course': course.tolist(), 'width_m':_number(water.get('riverWidthM')) or 20.0,
                      'name': water.get('waterName')}
    seed = _seed(config.get('seed', 0), world_id, place_id)
    # A town by a seasonal salt pan (world/hydrology.py LAKE_REGIME_NAMES) stands by a
    # salt flat, not a lake.
    built = build_field(grid, layers, seed=seed, shore=shore, main_river=main_river,
                        salt_lakes=surface == 'lake' and water.get('lakeRegime') == SALT_REGIME)
    heights = np.clip(np.round(built['height'] * 10), -32768, 32767).astype('<i2')
    relief = _number(evidence.get('regional_relief_m'))
    finest = built['fidelity']['finest_cell_m']
    level = 'region' if any(p.get('source', '').startswith(('region', 'child-map')) for p in built['provenance']) else 'world'
    region_id = region
    if region_id is None:
        region_id = next((p.get('region_id') for p in built['provenance'] if p.get('region_id')), None)
    return {
        'format': FORMAT, 'version': VERSION,
        'site': {
            'world_id': world_id, 'place_id': place_id, 'region_id': region_id,
            'level': level,
            'lonlat': [lon, lat],
            # A river town's site stands on its drawn river, off the place's
            # recorded centre (world/settlement_context.py); the city is on
            # its ground while the place stays there.
            **({'recorded_lonlat': [moved['recorded_lon'], moved['recorded_lat']]}
               if (moved := evidence.get('centre_on_river')) else {}),
            'north_rad': round(grid.north_rad, 6),
            'source_cell_m': round(finest) if finest else None,
        },
        'terrain': {
            'cell_m': cell, 'origin': [-grid.half, -grid.half], 'cols': side, 'rows': side,
            'height': {'encoding': 'int16-dm-gzip-base64',
                       'data': base64.b64encode(gzip.compress(heights.tobytes(), compresslevel=6, mtime=0)).decode('ascii')},
            'water': built['water'], 'cliffs': built['cliffs'],
            'provenance': built['provenance'],
        },
        'scalars': {'elevation_m': _number(recipe['settlement'].get('elevation')), 'relief_m': relief,
                    'uphill_rad': _number(evidence.get('uphill_angle_rad')),
                    'temperature_c': _number(recipe['settlement'].get('temperature'))},
        'fidelity': built['fidelity'],
        'settlement': context['settlement'],
        'recipe': recipe,
    }
