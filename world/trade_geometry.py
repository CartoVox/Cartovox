"""A world's shape as a sparse graph for the ES-1 trade engine
(docs/design/es1-geometry-reader.md, part 2).

``build_trade_graph(world, scope)`` reads the land and its owners in bounded
bands of rows (world/field_blocks.py on a world archive, a region's step
tiles, a continent's owned tiles), splits each block of cells into
connected pieces of one class -- land of one owner and face, or water of
one face -- and joins pieces whose cells touch: inside a block, across
blocks and across the seams the world really has. Each piece is a node with
its physical area and native and geographic centre, and each join an edge
with its length on the world's own metric. Seats, named sites, passes,
ports, recorded routes and river junctions are explicit nodes joined to the
piece they stand in.

``verify_course(world, scope, points, mode)`` checks every native cell a
proposed course passes over, in native windows, before it may carry goods.

Shapes (``Geometry.kind``):

* ``globe`` -- the equirectangular grid: east joins west; row 0's cell
  ``c`` meets row 0's ``c + w/2`` across the pole (and the last row's);
* ``sheet`` -- a flat world: its own edge mode's wraps, the void outside its
  outline excluded, distances on the sheet;
* ``disc`` -- the globe grid of a disc world: cells beyond the rim
  excluded, a two-sided disc's faces kept apart (``scope.face`` takes one);
* ``torus`` -- both seams joined, the doughnut's own metric;
* ``ring`` -- a ringworld's floor: east joins west, the rim walls and any
  airless strip excluded; a ring system's ``scope.member`` picks the ring;
* ``region`` -- a built region map's finest step, on its LAEA frame;
* ``continent`` -- a generated continent map, read from its owned tiles.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import time
from dataclasses import dataclass, field, replace
from typing import Any, Dict, Iterator, List, Mapping, Optional, Sequence, Tuple

import numpy as np

from .field_blocks import ArchiveRefused, BlockReader, open_world

MODEL_VERSION = "es1-geometry-1"
#: Most blocks a graph is built from (the default block size keeps under it).
MAX_BLOCKS = 65_536
#: Most nodes a graph may hold: the Living History parcel bound.
MAX_NODES = 250_000
SITE_KINDS = ("seat", "town", "site", "pass", "port", "route", "junction")
MODES = ("land", "water", "any")
FACES = ("front", "back")
#: Rows a course check reads at a time.
COURSE_ROWS = 256
#: A cell class is face x _FACE_UNIT + owner + 2 (land) or 0 (sea).
_FACE_UNIT = 1 << 16
_OWNER_MAX = _FACE_UNIT - 3


class ScopeError(ValueError):
    """A scope this world cannot answer (no such member, face or map)."""


class ScopeTooLarge(ScopeError):
    """The graph would pass :data:`MAX_NODES`; ``block`` is a size that fits."""

    def __init__(self, message: str, block: int):
        super().__init__(message)
        self.block = int(block)


# ---------------------------------------------------------------------------
# Scope and sites
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class Site:
    id: str
    kind: str
    row: Optional[float] = None
    col: Optional[float] = None
    lat: Optional[float] = None
    lon: Optional[float] = None
    name: str = ""
    owner: Optional[int] = None

    @classmethod
    def of(cls, value) -> "Site":
        if isinstance(value, Site):
            site = value
        else:
            value = dict(value)
            site = cls(**{k: value[k] for k in cls.__dataclass_fields__ if k in value})
        if site.kind not in SITE_KINDS:
            raise ScopeError(f"unknown site kind {site.kind!r}")
        if not str(site.id):
            raise ScopeError("a site needs an id")
        if (site.row is None or site.col is None) and (site.lat is None or site.lon is None):
            raise ScopeError(f"site {site.id!r} needs a cell or a latitude and longitude")
        return site


@dataclass(frozen=True)
class Scope:
    member: Optional[str] = None
    face: Optional[str] = None
    region: Optional[str] = None
    level: str = "standard"
    continent: Optional[int] = None
    window: Optional[Tuple[int, int, int, int]] = None
    block: Optional[int] = None
    sites: Tuple[Site, ...] = ()
    owner_field: Optional[str] = "realm"

    @classmethod
    def of(cls, value) -> "Scope":
        if value is None:
            return cls()
        if isinstance(value, Scope):
            scope = value
        else:
            value = dict(value)
            unknown = set(value) - set(cls.__dataclass_fields__)
            if unknown:
                raise ScopeError(f"unknown scope keys {sorted(unknown)}")
            scope = cls(**value)
        if scope.face is not None and scope.face not in FACES:
            raise ScopeError(f"unknown face {scope.face!r}")
        window = None if scope.window is None else tuple(int(v) for v in scope.window)
        if window is not None and len(window) != 4:
            raise ScopeError("a window is (r0, r1, c0, c1)")
        block = None if scope.block is None else int(scope.block)
        if block is not None and block < 1:
            raise ScopeError("a block is at least one cell")
        sites = tuple(Site.of(s) for s in scope.sites)
        if len({s.id for s in sites}) != len(sites):
            raise ScopeError("site ids repeat")
        return replace(scope, window=window, block=block, sites=sites,
                       continent=None if scope.continent is None else int(scope.continent))

    def key(self) -> str:
        """The scope as canonical JSON (sites included), for digests and keys."""
        data = {k: getattr(self, k) for k in self.__dataclass_fields__ if k != "sites"}
        data["sites"] = [s.__dict__ for s in self.sites]
        return json.dumps(data, sort_keys=True, separators=(",", ":"), default=list)


# ---------------------------------------------------------------------------
# Geometry
# ---------------------------------------------------------------------------

class Geometry:
    """One map's cells: frame, wraps, exclusions, areas, distances and the
    band reader. Made by :func:`open_geometry`."""

    kind: str
    frame: Any
    wraps_x: bool = False
    wraps_y: bool = False
    pole_join: bool = False
    member: Optional[str] = None
    faces: Tuple[str, ...] = ("",)
    face: Optional[str] = None
    prefix: str = ""
    world_dir: Optional[str] = None

    @property
    def h(self) -> int:
        return int(self.frame.h)

    @property
    def w(self) -> int:
        return int(self.frame.w)

    @property
    def identity(self) -> str:
        """The frame and geometry, as text for keys and digests."""
        return f"{self.kind}|{self.prefix}|{self.frame!r}|{self.wraps_x}|{self.wraps_y}|{self.face}"

    # -- cells --------------------------------------------------------------

    def row_area_km2(self, rows: np.ndarray) -> np.ndarray:
        """Each listed row's cell area (every cell of a row is the same size
        on every frame here)."""
        raise NotImplementedError

    def face_index(self, rows: np.ndarray, cols: np.ndarray) -> np.ndarray:
        """0 for a one-faced map; 0 front, 1 back on a two-sided disc."""
        return np.zeros(np.broadcast(rows, cols).shape, dtype=np.int64)

    def excluded(self, rows: np.ndarray, cols: np.ndarray, band=None) -> np.ndarray:
        """Cells that are not ground or sea of this map (void, beyond a
        rim, the other face). ``band`` is the band's arrays when read."""
        return np.zeros(np.broadcast(rows, cols).shape, dtype=bool)

    def other_face(self, rows: np.ndarray, cols: np.ndarray) -> np.ndarray:
        if self.face is None or len(self.faces) < 2:
            return np.zeros(np.broadcast(rows, cols).shape, dtype=bool)
        return self.face_index(rows, cols) != FACES.index(self.face)

    # -- positions ------------------------------------------------------------

    def to_geo(self, row, col):
        """Latitude and longitude (frame degrees on a sheet) of native cell
        positions, cell centres at whole numbers."""
        lat, lon = self.frame.lonlat_at((np.asarray(col, dtype=float) + 0.5) / self.w,
                                        (np.asarray(row, dtype=float) + 0.5) / self.h)
        return np.asarray(lat, dtype=float), np.asarray(lon, dtype=float)

    def to_native(self, lat, lon):
        fx, fy = self.frame.fractions(np.asarray(lat, dtype=float), np.asarray(lon, dtype=float))
        return (np.asarray(fy, dtype=float) * self.h - 0.5,
                np.asarray(fx, dtype=float) * self.w - 0.5)

    def round_trip_error(self, lat, lon) -> float:
        """Largest angle, degrees, between points and their round trip
        through native cells."""
        row, col = self.to_native(lat, lon)
        back_lat, back_lon = self.to_geo(row, col)
        dlon = (np.asarray(back_lon) - np.asarray(lon) + 180.0) % 360.0 - 180.0
        return float(np.nanmax(np.abs(np.concatenate([np.ravel(back_lat - np.asarray(lat)),
                                                      np.ravel(dlon)]))))

    def distance_km(self, r0, c0, r1, c1) -> np.ndarray:
        """Ground distance between native positions, the short way round."""
        lat0, lon0 = self.to_geo(r0, c0)
        lat1, lon1 = self.to_geo(r1, c1)
        return _haversine(lat0, lon0, lat1, lon1, self.frame.radius_km)

    def wrap_col(self, col):
        return np.mod(col, self.w) if self.wraps_x else col

    # -- reading --------------------------------------------------------------

    def field_names(self, owner_field: Optional[str]) -> Tuple[str, ...]:
        raise NotImplementedError

    def bands(self, names: Sequence[str], rows: Tuple[int, int], cols: Tuple[int, int],
              block_rows: int) -> Iterator[Tuple[int, int, Dict[str, np.ndarray]]]:
        """``(r0, r1, arrays)`` for rows ``rows`` and columns ``cols`` (past
        the width across a wrapping seam), top to bottom."""
        raise NotImplementedError

    def stats(self) -> Dict[str, int]:
        return {}


def _haversine(lat0, lon0, lat1, lon1, radius_km):
    p0, p1 = np.radians(lat0), np.radians(lat1)
    dp = p1 - p0
    dl = np.radians(np.asarray(lon1) - np.asarray(lon0))
    a = np.sin(dp / 2.0) ** 2 + np.cos(p0) * np.cos(p1) * np.sin(dl / 2.0) ** 2
    return 2.0 * float(radius_km) * np.arcsin(np.sqrt(np.clip(a, 0.0, 1.0)))


class _ArchiveGeometry(Geometry):
    """A map read from a saved world archive (globe, disc, sheet, torus, ring)."""

    def __init__(self, world_dir: str, reader: BlockReader):
        self.world_dir = world_dir
        self.reader = reader

    def field_names(self, owner_field):
        names = ["land"]
        if owner_field and owner_field in self.reader.members:
            names.append(owner_field)
        return tuple(names)

    def bands(self, names, rows, cols, block_rows):
        for block in self.reader.blocks(names, rows, cols, block_rows):
            yield block.r0, block.r1, block.arrays

    def stats(self):
        return self.reader.stats.as_dict()


class GlobeGeometry(_ArchiveGeometry):
    kind = "globe"
    wraps_x = True

    def __init__(self, world_dir, reader, frame, cfg=None):
        super().__init__(world_dir, reader)
        self.frame = frame
        self.cfg = cfg
        self.pole_join = frame.w % 2 == 0
        self._lat = 90.0 - (np.arange(frame.h) + 0.5) * (180.0 / frame.h)

    def row_area_km2(self, rows):
        # sphere.Grid's own arithmetic: dlat_km * max(cos(lat) * 2 pi R / w, 1e-6).
        radius = self.frame.radius_km
        lat = np.deg2rad(self._lat[np.asarray(rows)])
        dlon = np.maximum(np.cos(lat) * (2.0 * np.pi * radius / self.frame.w), 1e-6)
        return (np.pi * radius / self.frame.h) * dlon


class DiscGeometry(GlobeGeometry):
    kind = "disc"

    def __init__(self, world_dir, reader, frame, cfg, face=None):
        super().__init__(world_dir, reader, frame, cfg)
        from .disc_shape import rim_deg, two_sided
        self.two = two_sided(cfg)
        self.rim = rim_deg(cfg)
        self.faces = FACES if self.two else ("front",)
        if face is not None and face not in self.faces:
            raise ScopeError(f"this disc has no {face} face")
        self.face = face

    def _rows_lat(self, rows):
        return self._lat[np.asarray(rows)]

    def face_index(self, rows, cols):
        lat = np.broadcast_to(self._rows_lat(rows), np.broadcast(rows, cols).shape)
        if not self.two:
            return np.zeros(lat.shape, dtype=np.int64)
        return (lat < 0.0).astype(np.int64)

    def excluded(self, rows, cols, band=None):
        lat = np.broadcast_to(self._rows_lat(rows), np.broadcast(rows, cols).shape)
        arc = 90.0 - np.abs(lat) if self.two else 90.0 - lat
        out = arc > self.rim
        return out | self.other_face(rows, cols)


class SheetGeometry(_ArchiveGeometry):
    """A flat world's sheet: rectangle or outline, edge mode's wraps."""

    kind = "sheet"

    def __init__(self, world_dir, reader, frame, config):
        super().__init__(world_dir, reader)
        from .planar_grid import _sheet_settings
        self.frame = frame
        self.config = config

        def get(name, default):
            return config.get(name, default) if config.get(name) is not None else default

        width_km, height_km, outline, edge = _sheet_settings(get)
        self.edge = edge
        self.outline = outline
        self.wraps_x = edge in ("wrap", "ring", "torus")
        self.wraps_y = edge in ("wrap", "torus")
        self.width_km, self.height_km = width_km, height_km
        self.dx = width_km / frame.w
        self.dy = height_km / frame.h
        self.metric = None
        if edge == "torus":
            from .planar_grid import saved_planar_grid
            # Only the metric is read: the outline is the whole sheet.
            self.metric = saved_planar_grid(config, frame.w, frame.h,
                                            inside=np.broadcast_to(np.True_, (frame.h, frame.w)))
            self.kind = "torus"
        self.has_inside = "flat_inside" in reader.members and \
            reader.members["flat_inside"].shape == (frame.h, frame.w)

    def field_names(self, owner_field):
        names = list(super().field_names(owner_field))
        if self.has_inside and self.outline != "rectangle":
            names.append("flat_inside")
        return tuple(names)

    def row_area_km2(self, rows):
        rows = np.asarray(rows)
        if self.metric is not None:
            area = np.asarray(self.metric.cell_area_km2, dtype=float)
            area = area[:, 0] if area.ndim == 2 else np.broadcast_to(area, (self.h,))
            return area[rows]
        return np.full(rows.shape, self.dx * self.dy)

    def excluded(self, rows, cols, band=None):
        shape = np.broadcast(rows, cols).shape
        if self.outline == "rectangle":
            return np.zeros(shape, dtype=bool)
        if band is not None and "flat_inside" in band:
            return ~np.asarray(band["flat_inside"], dtype=bool)
        if self.outline == "ellipse":
            x = ((np.asarray(cols) + 0.5) / self.w - 0.5) * 2.0
            y = ((np.asarray(rows) + 0.5) / self.h - 0.5) * 2.0
            return np.broadcast_to(x ** 2 + y ** 2 > 1.0, shape)
        # A custom outline whose saved mask is not read here: whole cells only.
        return np.zeros(shape, dtype=bool)

    def _km(self, row, col):
        x = (np.asarray(col, dtype=float) + 0.5) * self.dx - self.width_km / 2.0
        y = self.height_km / 2.0 - (np.asarray(row, dtype=float) + 0.5) * self.dy
        return x, y

    def distance_km(self, r0, c0, r1, c1):
        xa, ya = self._km(r0, c0)
        xb, yb = self._km(r1, c1)
        if self.metric is not None:
            return np.asarray(self.metric.distance_km(xa, ya, xb, yb), dtype=float)
        dx = np.abs(xb - xa)
        dy = np.abs(yb - ya)
        if self.wraps_x:
            dx = np.minimum(dx, self.width_km - dx)
        if self.wraps_y:
            dy = np.minimum(dy, self.height_km - dy)
        return np.hypot(dx, dy)


class RingGeometry(SheetGeometry):
    """A ringworld's floor: east joins west; rim walls and airless strips
    are excluded."""

    kind = "ring"

    def __init__(self, world_dir, reader, frame, config, cfg, member=None):
        super().__init__(world_dir, reader, frame, config)
        from .ringworld import field_inset_km, rim_height, wall_width_share
        self.member = member
        y = self.height_km / 2.0 - (np.arange(frame.h) + 0.5) * self.dy
        inset = (self.height_km - self.dy) / 2.0 - np.abs(y)
        wall = np.zeros(frame.h, dtype=bool)
        if rim_height(cfg) > 0.0:
            wall = inset < wall_width_share(cfg.ring_air_holder) * self.height_km
        airless = (self.height_km / 2.0 - np.abs(y)) < field_inset_km(cfg)
        self._rim_rows = wall | airless

    def excluded(self, rows, cols, band=None):
        out = super().excluded(rows, cols, band)
        return out | np.broadcast_to(self._rim_rows[np.asarray(rows)], out.shape)


class _WorldSampler:
    """The world's own fields at points of another frame, read in bounded
    windows of its archive: the nearest cell for classes, the world's land
    where its bilinear share is half or more (continent_generation's rule).

    The last window read is kept, a margin of rows beyond what was asked,
    so the bands of a closer map, which move down the world a little at a
    time, mostly reuse it instead of inflating the archive again."""

    MARGIN_ROWS = 128

    def __init__(self, world_dir: str):
        self.reader = open_world(world_dir)
        self.h, self.w = self.reader.grid
        self._held = None  # (names, r0, r1, c0, n, arrays)

    def _window(self, names, r0, r1, c0, n):
        held = self._held
        if held is not None and set(names) <= set(held[0]) and held[1] <= r0 and r1 <= held[2]:
            h0, h1, hc, hn = held[1:5]
            if hn >= self.w or (hn - n >= (c0 - hc) % self.w):
                return held
        row_bytes = sum(self.reader.members[name].row_bytes for name in names) or 1
        spare = self.reader.limits.max_window_bytes // max(row_bytes * n // max(self.w, 1), 1)
        extra = max(0, min(self.MARGIN_ROWS, (spare - (r1 - r0)) // 2))
        r0, r1 = max(r0 - extra, 0), min(r1 + extra, self.h)
        arrays = self.reader.read_window(names, (r0, r1), (c0, c0 + n)) if names else {}
        self._held = (tuple(names), r0, r1, c0, n, arrays)
        return self._held

    def sample(self, names, lat, lon) -> Dict[str, np.ndarray]:
        from .continent_tiles import WorldCrop
        lat = np.nan_to_num(np.asarray(lat, dtype=float))
        lon = np.nan_to_num(np.asarray(lon, dtype=float))
        if lat.size == 0:
            return {}
        rows = np.clip(np.floor((90.0 - lat) / (180.0 / self.h)), 0, self.h - 1).astype(int)
        cols = np.floor((lon + 180.0) / (360.0 / self.w)).astype(int) % self.w
        r0, r1 = max(int(rows.min()) - 2, 0), min(int(rows.max()) + 3, self.h)
        span = np.sort(np.unique(cols))
        # The smallest arc of columns holding every point, two more each side.
        gaps = np.diff(np.concatenate([span, [span[0] + self.w]]))
        k = int(np.argmax(gaps))
        start = int(span[(k + 1) % span.size])
        ncols = self.w - int(gaps[k]) + 1
        c0, n = start - 2, ncols + 4
        if n >= self.w:
            c0, n = 0, self.w
        c0 %= self.w
        names = [name for name in names if name in self.reader.members
                 and self.reader.members[name].shape == (self.h, self.w)]
        _names, hr0, hr1, hc0, hn, arrays = self._window(names, r0, r1, c0, n)
        crop = WorldCrop(self.h, self.w, 1.0, hr0, hr1, hc0, hn, arrays)
        row, col = crop.cell_of(lat, lon)
        fy, fx = crop.local(lat, lon)
        out = {}
        for name in names:
            value = arrays[name]
            if value.dtype == np.bool_:
                out[name] = crop.bilinear(value.astype(np.float32), fy, fx) >= 0.5
            else:
                out[name] = value[row, col]
        return out


class RegionGeometry(Geometry):
    """A built region map's step (finest by default) on its LAEA frame."""

    kind = "region"

    def __init__(self, world_dir: str, rid: str, level: str):
        from .field_source import RegionFieldSource, WorldFieldSource
        self.world_dir = world_dir
        self.source = RegionFieldSource(WorldFieldSource(world_dir), rid, level)
        if not self.source.available():
            raise ScopeError(f"region {rid!r} has no generated {level!r} level")
        self.frame = self.source.frame
        self.prefix = f"region:{rid}:{level}/"
        self._world = None
        self._reads = 0

    def row_area_km2(self, rows):
        return np.full(np.asarray(rows).shape, self.frame.cell_km ** 2)

    def field_names(self, owner_field):
        return ("land",) + ((owner_field,) if owner_field else ())

    def bands(self, names, rows, cols, block_rows):
        from .region_generation import available_fields
        own = set(available_fields(self.source._step_frame().kind))
        mine = [n for n in names if n in own]
        theirs = [n for n in names if n not in own]
        for r0 in range(rows[0], rows[1], block_rows):
            r1 = min(r0 + block_rows, rows[1])
            got = self.source.fields(mine, window=(slice(r0, r1), slice(cols[0], cols[1])))
            arrays = {n: np.asarray(got[n]) for n in mine}
            self._reads += 1
            if theirs:
                if self._world is None:
                    self._world = _WorldSampler(self.world_dir)
                rr, cc = np.meshgrid(np.arange(r0, r1), np.arange(cols[0], cols[1]), indexing="ij")
                lat, lon = self.to_geo(rr, cc)
                arrays.update(self._world.sample(theirs, lat, lon))
            for n in theirs:
                arrays.setdefault(n, np.full((r1 - r0, cols[1] - cols[0]), -1, dtype=np.int32))
            yield r0, r1, arrays

    def stats(self):
        out = {"band_reads": self._reads}
        if self._world is not None:
            out.update({f"world_{k}": v for k, v in self._world.reader.stats.as_dict().items()})
        return out


class ContinentGeometry(Geometry):
    """A generated continent map's Standard frame, read from its owned
    tiles band by band (``continent_generation.read_tile``); cells no tile
    owns read the world's, and the realms are the continent's settled ones
    where laid, the world's otherwise."""

    kind = "continent"

    def __init__(self, world_dir: str, number: int):
        from . import continents as cn
        from .continent_generation import tile_path
        from .continent_generation import water_path
        from .continent_surface import surface_path
        self.world_dir = world_dir
        self.number = int(number)
        cf = cn.map_frame(world_dir, self.number)
        self.frame = cf.frame
        self.prefix = f"continent:{self.number}/"
        self._tiles = []
        for tile in cf.tiles:
            paths = {"ground": tile_path(world_dir, self.number, tile["id"]),
                     "water": water_path(world_dir, self.number, tile["id"]),
                     "surface": surface_path(world_dir, self.number, tile["id"])}
            if not os.path.isfile(paths["ground"]):
                continue
            with np.load(paths["ground"], allow_pickle=False) as data:
                window = tuple(int(v) for v in data["window"][:4])
            self._tiles.append((window, paths))
        self._world = _WorldSampler(world_dir)
        self._labels = None
        from .continent_peoples import archive_path, held
        from .continents import continent_record
        record = continent_record(world_dir, self.number)
        if held(world_dir, self.number, record):
            self._labels = BlockReader(archive_path(world_dir, self.number),
                                       world_dir=world_dir)
        self._tile_reads = 0

    def row_area_km2(self, rows):
        return np.full(np.asarray(rows).shape, self.frame.cell_km ** 2)

    def field_names(self, owner_field):
        return ("land",) + ((owner_field,) if owner_field else ())

    def bands(self, names, rows, cols, block_rows):
        from .continent_generation import read_tile, stored_fields
        kept = stored_fields()
        held: Dict[tuple, Dict[str, np.ndarray]] = {}
        c0, c1 = cols
        for r0 in range(rows[0], rows[1], block_rows):
            r1 = min(r0 + block_rows, rows[1])
            shape = (r1 - r0, c1 - c0)
            rr, cc = np.meshgrid(np.arange(r0, r1), np.arange(c0, c1), indexing="ij")
            lat, lon = self.to_geo(rr, cc)
            world_names = [n for n in names if not (n == "realm" and self._labels is not None)]
            arrays = self._world.sample(world_names, lat, lon)
            for n in names:
                if n not in arrays and not (n == "realm" and self._labels is not None):
                    arrays[n] = np.zeros(shape, dtype=np.dtype(kept.get(n, np.int32)))
                if n in arrays and n in kept:
                    arrays[n] = arrays[n].astype(np.dtype(kept[n]))
            if "realm" in names and self._labels is not None:
                arrays["realm"] = self._labels.read_window(["realm"], (r0, r1), (c0, c1))["realm"]
            # Tiles under the band, kept while the next band still needs them.
            for key in [k for k in held if k[1] <= r0]:
                del held[key]
            tile_names = [n for n in names if n in kept]
            for window, paths in self._tiles:
                tr0, tr1, tc0, tc1 = window
                if tr1 <= r0 or tr0 >= r1 or tc1 <= c0 or tc0 >= c1 or not tile_names:
                    continue
                if window not in held:
                    tile = {}
                    for part in ("ground", "water", "surface"):
                        try:
                            got = read_tile(paths[part], tile_names)
                        except FileNotFoundError:
                            continue
                        self._tile_reads += 1
                        tile.setdefault("owned", got.pop("owned", None))
                        got.pop("window", None)
                        tile.update(got)
                    held[window] = tile
                tile = held[window]
                owned = tile.get("owned")
                if owned is None:
                    continue
                lo, hi = max(tr0, r0, 0), min(tr1, r1)
                left, right = max(tc0, c0, 0), min(tc1, c1)
                part = np.asarray(owned)[lo - tr0:hi - tr0, left - tc0:right - tc0]
                for n in tile_names:
                    if n not in tile:
                        continue
                    target = arrays[n][lo - r0:hi - r0, left - c0:right - c0]
                    target[part] = np.asarray(tile[n])[lo - tr0:hi - tr0,
                                                       left - tc0:right - tc0][part]
            yield r0, r1, arrays

    def stats(self):
        out = {"tile_reads": self._tile_reads}
        out.update({f"world_{k}": v for k, v in self._world.reader.stats.as_dict().items()})
        return out


def _archive_frame(world_dir: str, reader: BlockReader, config: Mapping[str, Any]):
    """The world's frame from the archive's headers alone
    (``WorldFieldSource.frame`` inflates the heights to learn their shape)."""
    from .frames import GlobalFrame
    from .grid_for import is_flat
    member = reader.members.get("elevation")
    if member is None or len(member.shape) != 2:
        raise ScopeError("the world saves no grid")
    h, w = member.shape
    if is_flat(config):
        from .planar_grid import saved_planar_grid
        # Only positions and sizes are read from it: the outline is not.
        return GlobalFrame.of(saved_planar_grid(config, w, h,
                                                inside=np.broadcast_to(np.True_, (h, w))))
    from .species_ranges import saved_radius_km
    return GlobalFrame(w, h, saved_radius_km(world_dir))


def open_geometry(world, scope=None) -> Geometry:
    """The geometry ``scope`` names in ``world`` (a folder, a field source
    or a geometry already open)."""
    if isinstance(world, Geometry):
        return world
    scope = Scope.of(scope)
    from .field_source import FieldSource
    world_dir = world.world_dir if isinstance(world, FieldSource) else os.fspath(world)
    if not world_dir or not os.path.isdir(world_dir):
        raise ScopeError("no saved world folder")
    if scope.region is not None:
        return RegionGeometry(world_dir, scope.region, scope.level)
    if scope.continent is not None:
        return ContinentGeometry(world_dir, scope.continent)
    member = None
    from .ring_system import is_ring_system, load_system, resolve_ring, ring_dir
    if is_ring_system(world_dir):
        system = load_system(world_dir) or {}
        try:
            ring = resolve_ring(system, scope.member)
        except (KeyError, ValueError) as error:
            raise ScopeError(f"no ring {scope.member!r} in this system") from error
        member = str(ring.get("id") or ring.get("ring_id"))
        world_dir = ring_dir(world_dir, member)
    elif scope.member is not None:
        raise ScopeError("this world has no members")
    from .grid_for import is_flat, world_config
    reader = open_world(world_dir)
    config = dict(world_config(world_dir) or {})
    frame = _archive_frame(world_dir, reader, config)
    if is_flat(config):
        edge = str(config.get("flat_edge") or "sea")
        if edge == "ring":
            from .config import load_saved_config
            cfg = load_saved_config(config)[0]
            geo = RingGeometry(world_dir, reader, frame, config, cfg, member)
        else:
            geo = SheetGeometry(world_dir, reader, frame, config)
        if scope.face is not None:
            raise ScopeError("a sheet has one face")
    elif str(config.get("world_shape") or "globe") == "disc":
        from .config import load_saved_config
        cfg = load_saved_config(config)[0]
        geo = DiscGeometry(world_dir, reader, frame, cfg, scope.face)
    else:
        if scope.face is not None:
            raise ScopeError("a globe has one face")
        geo = GlobeGeometry(world_dir, reader, frame)
    geo.member = member
    geo.prefix = f"ring:{member}/" if member else ""
    return geo


# ---------------------------------------------------------------------------
# The graph
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class Node:
    id: str
    kind: str
    owner: int
    face: str
    cells: int
    area_km2: float
    row: float
    col: float
    lat: float
    lon: float
    site: Optional[str] = None
    name: str = ""


@dataclass(frozen=True)
class Edge:
    id: str
    a: str
    b: str
    kind: str
    km: float
    contact: int
    seam: str = ""


@dataclass
class TradeGraph:
    nodes: Tuple[Node, ...]
    edges: Tuple[Edge, ...]
    omitted: Tuple[Dict[str, Any], ...]
    geometry: Geometry
    scope: Scope
    block: int
    digest: str
    stats: Dict[str, Any] = field(default_factory=dict)

    def __post_init__(self):
        self.index = {node.id: k for k, node in enumerate(self.nodes)}
        self._adjacent: Optional[Dict[str, List[str]]] = None

    def node(self, node_id: str) -> Node:
        return self.nodes[self.index[node_id]]

    def neighbours(self, node_id: str) -> List[str]:
        if self._adjacent is None:
            adjacent: Dict[str, List[str]] = {}
            for edge in self.edges:
                adjacent.setdefault(edge.a, []).append(edge.b)
                adjacent.setdefault(edge.b, []).append(edge.a)
            self._adjacent = {k: sorted(v) for k, v in adjacent.items()}
        return self._adjacent.get(node_id, [])

    def component_of(self, node_id: str, kinds: Sequence[str] = ("land", "water", "coast",
                                                                  "site")) -> List[str]:
        """Every node reachable from ``node_id`` over edges of ``kinds``."""
        allowed = set(kinds)
        by: Dict[str, List[str]] = {}
        for edge in self.edges:
            if edge.kind in allowed:
                by.setdefault(edge.a, []).append(edge.b)
                by.setdefault(edge.b, []).append(edge.a)
        seen = {node_id}
        stack = [node_id]
        while stack:
            for nxt in by.get(stack.pop(), ()):
                if nxt not in seen:
                    seen.add(nxt)
                    stack.append(nxt)
        return sorted(seen)

    @property
    def nbytes(self) -> int:
        return 160 * len(self.nodes) + 120 * len(self.edges) + 64

    def to_dict(self) -> Dict[str, Any]:
        return {"schema": 1, "model": MODEL_VERSION, "geometry": self.geometry.identity,
                "kind": self.geometry.kind, "block": self.block, "digest": self.digest,
                "nodes": [n.__dict__ for n in self.nodes],
                "edges": [e.__dict__ for e in self.edges],
                "omitted": list(self.omitted)}


def default_block(h: int, w: int) -> int:
    block = 8
    while math.ceil(h / block) * math.ceil(w / block) > MAX_BLOCKS:
        block *= 2
    return block


def _window_of(geo: Geometry, scope: Scope) -> Tuple[int, int, int, int]:
    if scope.window is None:
        return 0, geo.h, 0, geo.w
    r0, r1, c0, c1 = scope.window
    if not (0 <= r0 < r1 <= geo.h) or not (0 <= c0 < geo.w) or c1 <= c0 \
            or c1 - c0 > geo.w or (c1 > geo.w and not geo.wraps_x):
        raise ScopeError(f"window {scope.window} is not on the {geo.h}x{geo.w} frame")
    return r0, r1, c0, c1


class _Builder:
    """One pass over the bands, gathering nodes, edges and site cells."""

    def __init__(self, geo: Geometry, scope: Scope, block: int, window):
        self.geo = geo
        self.scope = scope
        self.block = block
        self.r0, self.r1, self.c0, self.c1 = window
        self.width = self.c1 - self.c0
        self.full_x = self.width == geo.w
        self.full_y = self.r0 == 0 and self.r1 == geo.h
        # node attributes, appended in id order
        self.ids: List[str] = []
        self.kind: List[str] = []
        self.owner: List[int] = []
        self.face: List[int] = []
        # cells, area, area x row, area x column per node, grown as needed
        self.acc = np.zeros((4, 1024), dtype=np.float64)
        self.pairs: List[np.ndarray] = []
        self.counts: List[np.ndarray] = []
        self.seams: Dict[Tuple[int, int], str] = {}
        self.first_row: Optional[np.ndarray] = None
        self.last_row: Optional[np.ndarray] = None
        self.lookups: Dict[Tuple[int, int], int] = {}
        self.node_count = 0

    # -- per band ---------------------------------------------------------

    def band(self, b0: int, b1: int, arrays: Dict[str, np.ndarray]):
        import cv2
        geo, block = self.geo, self.block
        rows = np.arange(b0, b1)[:, None]
        cols = geo.wrap_col(np.arange(self.c0, self.c1))[None, :]
        land = np.asarray(arrays["land"], dtype=bool)
        owner_name = self.scope.owner_field
        # A cell's class: face x 65,536 + (owner + 2 on land, 0 at sea);
        # -1 where the cell is not this map's.
        if owner_name and owner_name in arrays:
            code = np.asarray(arrays[owner_name]).astype(np.int32)
            np.clip(code, -1, _OWNER_MAX, out=code)
            code += 2
            code[~land] = 0
        else:
            code = land.astype(np.int32)
        face = np.asarray(geo.face_index(rows, cols))
        if face.any():
            code += np.broadcast_to(face, land.shape).astype(np.int32) * _FACE_UNIT
        code[np.broadcast_to(np.asarray(geo.excluded(rows, cols, arrays), dtype=bool),
                             land.shape)] = -1
        label = np.full(land.shape, -1, dtype=np.int32)
        brow = (b0 - self.r0) // block
        band_first = self.node_count
        for bc, x0 in enumerate(range(0, self.width, block)):
            x1 = min(x0 + block, self.width)
            sub = code[:, x0:x1]
            found = []
            labels = {}
            for value in np.unique(sub):
                if value < 0:
                    continue
                n, lab = cv2.connectedComponents((sub == value).astype(np.uint8),
                                                 connectivity=4, ltype=cv2.CV_32S)
                labels[int(value)] = (lab, np.full(n, -1, dtype=np.int32))
                # Each piece's first cell in raster order orders the block.
                numbers, firsts = np.unique(lab.ravel(), return_index=True)
                for number, first in zip(numbers.tolist(), firsts.tolist()):
                    if number:
                        found.append((int(first), int(value), number))
            found.sort(key=lambda item: item[0])
            for k, (_first, value, number) in enumerate(found):
                node = self.node_count
                self.node_count += 1
                labels[value][1][number] = node
                self.ids.append(f"{geo.prefix}b{brow:04d}.{bc:04d}:{k:04d}")
                fidx, rest = divmod(value, _FACE_UNIT)
                self.face.append(int(fidx))
                self.kind.append("land" if rest > 0 else "water")
                self.owner.append(int(rest - 2) if rest > 0 else -1)
            view = label[:, x0:x1]
            for value, (lab, mapping) in labels.items():
                mine = (sub == value) & (lab > 0)
                view[mine] = mapping[lab[mine]]
            if self.node_count > MAX_NODES:
                raise ScopeTooLarge(f"more than {MAX_NODES} nodes at block {block}", block * 2)
        size = self.node_count
        if size > self.acc.shape[1]:
            grown = np.zeros((4, max(size, 2 * self.acc.shape[1])), dtype=np.float64)
            grown[:, :self.acc.shape[1]] = self.acc
            self.acc = grown
        count = size - band_first
        part = self.acc[:, band_first:size]
        area_rows = geo.row_area_km2(np.arange(b0, b1))
        native_cols = np.arange(self.c0, self.c1, dtype=np.float64)
        # Row by row: a row's cells share one area, so nothing as large as
        # the band is widened to floats.
        for i in range(b1 - b0):
            row = label[i]
            valid = row >= 0
            local = row[valid] - band_first
            cells = np.bincount(local, minlength=count)
            part[0] += cells
            part[1] += cells * area_rows[i]
            part[2] += cells * (area_rows[i] * (b0 + i))
            part[3] += np.bincount(local, weights=native_cols[valid], minlength=count) * area_rows[i]
        # Touching pairs: across columns, down rows, and from the band above.
        self._pairs(label[:, :-1], label[:, 1:])
        self._pairs(label[:-1], label[1:])
        if self.last_row is not None:
            self._pairs(self.last_row[None, :], label[:1])
        if self.full_x and geo.wraps_x:
            self._pairs(label[:, -1:], label[:, :1], seam="x")
        if self.first_row is None:
            self.first_row = label[0].copy()
        self.last_row = label[-1].copy()
        for (r, c), slot in list(self.lookups.items()):
            if b0 <= r < b1:
                x = (c - self.c0) % geo.w if geo.wraps_x else c - self.c0
                if 0 <= x < self.width:
                    self.found[slot] = int(label[r - b0, x])

    def _pairs(self, a, b, seam: str = ""):
        a = np.asarray(a).ravel()
        b = np.asarray(b).ravel()
        keep = (a >= 0) & (b >= 0) & (a != b)
        if not keep.any():
            return
        lo = np.minimum(a[keep], b[keep]).astype(np.int64)
        hi = np.maximum(a[keep], b[keep]).astype(np.int64)
        keys, counts = np.unique((lo << 32) | hi, return_counts=True)
        self.pairs.append(keys)
        self.counts.append(counts)
        if seam:
            for key in keys.tolist():
                self.seams.setdefault((key >> 32, key & 0xFFFFFFFF), seam)

    def finish(self):
        geo = self.geo
        if self.full_y and self.first_row is not None:
            if geo.wraps_y:
                self._pairs(self.last_row, self.first_row, seam="y")
            if geo.pole_join and self.full_x and geo.w % 2 == 0:
                half = geo.w // 2
                for row in (self.first_row, self.last_row):
                    self._pairs(row[:half], row[half:], seam="pole")


def build_trade_graph(world, scope=None, *, cache=None, block_rows: Optional[int] = None
                      ) -> TradeGraph:
    """The world's sparse trade graph for ``scope`` (see the module's note).

    ``cache`` is a :class:`world.geometry_cache.GeometryCache`; the graph is
    kept under the world's source digest, frame, extent, level, fields,
    edit and pin digests and :data:`MODEL_VERSION`. ``block_rows`` only
    changes how many rows are read at a time (a test hook); the graph is
    the same for any value.
    """
    scope = Scope.of(scope)
    geo = open_geometry(world, scope)
    if cache is not None:
        from .geometry_cache import key_for
        window = _window_of(geo, scope)
        key = key_for(geo.world_dir, geo.identity, (window, scope.key()), scope.level,
                      geo.field_names(scope.owner_field), MODEL_VERSION)
        reader = getattr(geo, "reader", None)
        stamp = reader.stamp if reader is not None else None
        check = reader.check if reader is not None else None
        return cache.get(key, lambda: _build(geo, scope, block_rows), stamp=stamp, check=check)
    return _build(geo, scope, block_rows)


def _build(geo: Geometry, scope: Scope, block_rows: Optional[int]) -> TradeGraph:
    started = time.perf_counter()
    window = _window_of(geo, scope)
    r0, r1, c0, c1 = window
    block = scope.block or default_block(r1 - r0, c1 - c0)
    builder = _Builder(geo, scope, block, window)
    sites, omitted = _place_sites(geo, scope, window)
    slots = []
    for site, row, col, _fr, _fc in sites:
        cells = [(row, col)]
        if site.kind == "port":
            cells += [(row + dr, col + dc) for dr in (-1, 0, 1) for dc in (-1, 0, 1)
                      if (dr or dc) and 0 <= row + dr < geo.h]
        for cell in cells:
            cell = (cell[0], int(geo.wrap_col(cell[1])))
            if cell not in builder.lookups:
                builder.lookups[cell] = len(builder.lookups)
        slots.append(cells)
    builder.found = [-1] * len(builder.lookups)
    names = geo.field_names(scope.owner_field)
    step = block if block_rows is None else max(1, int(block_rows))
    if step % block and block % step:
        step = block
    # One pass over the rows (each member inflated once); rows are gathered
    # into bands of whole blocks, so a block never straddles two bands.
    pending: Dict[str, List[np.ndarray]] = {}
    start = r0
    held = 0
    for p0, p1, arrays in geo.bands(names, (r0, r1), (c0, c1), step):
        for n, v in arrays.items():
            pending.setdefault(n, []).append(v)
        held = p1
        while held - start >= block or (held == r1 and start < r1):
            b1 = min(start + block, r1)
            joined = {n: v[0] if len(v) == 1 else np.concatenate(v, axis=0)
                      for n, v in pending.items()}
            if "land" not in joined:
                raise ScopeError("the map saves no land")
            builder.band(start, b1, {n: v[:b1 - start] for n, v in joined.items()})
            pending = {n: [v[b1 - start:]] for n, v in joined.items() if v.shape[0] > b1 - start}
            start = b1
            if start >= r1:
                break
    builder.finish()
    size = builder.node_count
    acc = builder.acc[:, :size]
    cells = acc[0].astype(np.int64)
    area = acc[1]
    crow = acc[2] / np.maximum(area, 1e-300)
    ccol = acc[3] / np.maximum(area, 1e-300)
    ccol_native = geo.wrap_col(ccol)
    lat, lon = geo.to_geo(crow, ccol_native)
    face_names = geo.faces
    nodes = []
    for k in range(size):
        nodes.append(Node(builder.ids[k], builder.kind[k], builder.owner[k],
                          face_names[builder.face[k]] if len(face_names) > 1 else face_names[0],
                          int(cells[k]), _q(area[k]), _q(crow[k]), _q(ccol_native[k]),
                          _q(lat[k]), _q(lon[k])))
    # Edges between pieces.
    edges = []
    if builder.pairs:
        keys = np.concatenate(builder.pairs)
        counts = np.concatenate(builder.counts)
        order = np.argsort(keys, kind="stable")
        keys, counts = keys[order], counts[order]
        unique, starts = np.unique(keys, return_index=True)
        totals = np.add.reduceat(counts, starts)
        a = (unique >> 32).astype(np.int64)
        b = (unique & 0xFFFFFFFF).astype(np.int64)
        km = geo.distance_km(crow[a], ccol[a], crow[b], ccol[b])
        for k in range(unique.size):
            ia, ib = int(a[k]), int(b[k])
            ka, kb = builder.kind[ia], builder.kind[ib]
            kind = ka if ka == kb else "coast"
            na, nb = nodes[ia].id, nodes[ib].id
            first, second = (na, nb) if na < nb else (nb, na)
            edges.append(Edge(f"{first}~{second}", first, second, kind, _q(km[k]),
                              int(totals[k]), builder.seams.get((ia, ib), "")))
    # Sites.
    for (site, row, col, frow, fcol), cells_of in zip(sites, slots):
        here = builder.lookups[(cells_of[0][0], int(geo.wrap_col(cells_of[0][1])))]
        found = builder.found[here]
        if found < 0:
            reason = "face" if bool(np.asarray(geo.other_face(np.array([row]),
                                                               np.array([col])))[0]) else "excluded"
            omitted.append({"id": site.id, "kind": site.kind, "reason": reason})
            continue
        sid = f"{geo.prefix}site:{site.kind}:{site.id}"
        srow, scol = float(frow), float(fcol)
        slat, slon = geo.to_geo(np.array([srow]), np.array([scol]))
        if site.lat is not None and site.lon is not None:
            slat, slon = np.array([float(site.lat)]), np.array([float(site.lon)])
        owner = site.owner if site.owner is not None else nodes[found].owner
        nodes.append(Node(sid, "site", int(owner), nodes[found].face, 0, 0.0, _q(srow), _q(scol),
                          _q(slat[0]), _q(slon[0]), site=site.kind, name=site.name))
        joined = {found}
        if site.kind == "port":
            for cell in cells_of[1:]:
                slot = builder.lookups[(cell[0], int(geo.wrap_col(cell[1])))]
                other = builder.found[slot]
                if other >= 0 and builder.kind[other] == "water" \
                        and builder.face[other] == builder.face[found]:
                    joined.add(other)
        for other in sorted(joined):
            target = nodes[other]
            km = float(geo.distance_km(np.array([srow]), np.array([scol]),
                                       np.array([target.row]), np.array([target.col]))[0])
            first, second = (sid, target.id) if sid < target.id else (target.id, sid)
            edges.append(Edge(f"{first}~{second}", first, second, "site", _q(km), 1, ""))
    nodes.sort(key=lambda n: n.id)
    edges.sort(key=lambda e: (e.a, e.b))
    if len(nodes) > MAX_NODES:
        raise ScopeTooLarge(f"more than {MAX_NODES} nodes at block {block}", block * 2)
    digest = _digest(geo, block, window, nodes, edges, omitted)
    stats = {"blocks": math.ceil((r1 - r0) / block) * math.ceil((c1 - c0) / block),
             "seconds": round(time.perf_counter() - started, 3), **geo.stats()}
    return TradeGraph(tuple(nodes), tuple(edges), tuple(omitted), geo, scope, block, digest,
                      stats)


def _digest(geo, block, window, nodes, edges, omitted) -> str:
    """SHA-256 of the graph's canonical payload, fed line by line."""
    out = hashlib.sha256()

    def line(value):
        out.update(json.dumps(value, separators=(",", ":"), sort_keys=True).encode("utf-8"))
        out.update(b"\n")

    line({"model": MODEL_VERSION, "geometry": geo.identity, "block": block,
          "window": list(window), "omitted": omitted})
    for node in nodes:
        line(list(node.__dict__.values()))
    for edge in edges:
        line(list(edge.__dict__.values()))
    return out.hexdigest()


def _q(value) -> float:
    """Serialized values to a fixed precision, so digests do not depend on
    the last bit of a sum's order."""
    return float(round(float(value), 6))


def _place_sites(geo: Geometry, scope: Scope, window):
    r0, r1, c0, c1 = window
    placed, omitted = [], []
    for site in sorted(scope.sites, key=lambda s: (s.kind, str(s.id))):
        closer = geo.kind in ("region", "continent")
        if closer and (site.lat is None or site.lon is None):
            # Its cell is a world cell, not one of this map's.
            omitted.append({"id": site.id, "kind": site.kind, "reason": "no_place"})
            continue
        if not closer and site.row is not None and site.col is not None:
            row, col = float(site.row), float(site.col)
        else:
            row, col = (float(v) for v in geo.to_native(site.lat, site.lon))
        if not (math.isfinite(row) and math.isfinite(col)):
            omitted.append({"id": site.id, "kind": site.kind, "reason": "outside"})
            continue
        r, c = int(round(row)), int(round(col))
        if geo.wraps_x:
            c %= geo.w
        x = (c - c0) % geo.w if geo.wraps_x else c - c0
        if not (r0 <= r < r1) or not (0 <= x < c1 - c0) or not (0 <= c < geo.w):
            omitted.append({"id": site.id, "kind": site.kind, "reason": "outside"})
            continue
        placed.append((site, r, c, row, geo.wrap_col(col)))
    return placed, omitted


# ---------------------------------------------------------------------------
# Sites a world records
# ---------------------------------------------------------------------------

def world_sites(world_dir: str) -> Tuple[Site, ...]:
    """The places a saved world records, as sites: every settlement
    (``provinces.settlements``), a realm's capital as ``seat``, a harbour
    town as ``port``, the rest as ``town``; and every mountain pass as
    ``pass``. Each carries its world cell and its latitude and longitude
    (a region or continent places it by the latter)."""
    from .manifest import read_json
    from .provinces import capitals, settlements
    summary = read_json(os.path.join(world_dir, "world_summary.json"), {}) or {}
    lore = read_json(os.path.join(world_dir, "world_lore.json"), {}) or {}
    rows = {key: {f"{prefix}{k}": row for k, row in enumerate(summary.get(key) or [], 1)}
            for prefix, key in (("C", "cradles"), ("s", "secondary_centres"), ("t", "towns"))}
    seats = capitals(lore, summary)
    out = []
    for town in settlements(summary):
        raw = next((group[town["id"]] for group in rows.values() if town["id"] in group), {})
        kind = "seat" if town["id"] in seats else "port" if raw.get("port") else "town"
        out.append(Site(town["id"], kind, row=float(town["row"]), col=float(town["col"]),
                        lat=float(town["lat"]), lon=float(town["lon"]), name=town["name"]))
    passes = summary.get("passes") or []
    if passes:
        # A pass records its world cell; its place is that cell's centre on
        # the world's frame (frame degrees on a sheet).
        h, w = open_world(world_dir).grid
    for k, row in enumerate(passes, 1):
        try:
            r, c = int(row["row"]), int(row["col"])
        except (KeyError, TypeError, ValueError):
            continue
        out.append(Site(f"p{k}", "pass", row=float(r), col=float(c),
                        lat=90.0 - (r + 0.5) * 180.0 / h, lon=-180.0 + (c + 0.5) * 360.0 / w,
                        name=str(row.get("range") or "")))
    return tuple(out)


# ---------------------------------------------------------------------------
# Courses
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class CourseCheck:
    ok: bool
    reason: str
    blocked_at: Optional[Tuple[int, int]]
    length_km: float
    cells: int
    windows: int


def _course_cells(geo: Geometry, points: Sequence[Tuple[float, float]]):
    """Native cells along the course, consecutive cells 8-adjacent; a
    diagonal step lists the two cells it passes between."""
    cells: List[Tuple[int, int]] = []
    corners: List[Tuple[int, Tuple[int, int], Tuple[int, int]]] = []
    for (ra, ca), (rb, cb) in zip(points[:-1], points[1:]):
        dr, dc = rb - ra, cb - ca
        if geo.wraps_x:
            dc = (dc + geo.w / 2.0) % geo.w - geo.w / 2.0
        if geo.wraps_y:
            dr = (dr + geo.h / 2.0) % geo.h - geo.h / 2.0
        steps = max(1, int(math.ceil(max(abs(dr), abs(dc)) * 2.0)))
        t = np.linspace(0.0, 1.0, steps + 1)
        for r, c in zip(np.rint(ra + t * dr).astype(np.int64), np.rint(ca + t * dc).astype(np.int64)):
            cell = (int(r), int(c))
            if cells and cells[-1] == cell:
                continue
            if cells:
                pr, pc = cells[-1]
                if abs(cell[0] - pr) == 1 and abs(cell[1] - pc) == 1:
                    corners.append((len(cells), (pr, cell[1]), (cell[0], pc)))
            cells.append(cell)
    return cells, corners


def verify_course(world, scope, points, mode: str = "land", *,
                  max_cells: int = 2_000_000) -> CourseCheck:
    """Whether a course can be travelled cell by cell on the map (see the
    module's note). ``points`` are native ``(row, col)`` or ``{"lat",
    "lon"}``; ``mode`` is ``land``, ``water`` or ``any``."""
    if mode not in MODES:
        raise ValueError(f"unknown mode {mode!r}")
    scope = Scope.of(scope)
    geo = open_geometry(world, scope)
    native = []
    for point in points:
        if isinstance(point, Mapping):
            r, c = geo.to_native(point["lat"], point["lon"])
            native.append((float(r), float(c)))
        else:
            native.append((float(point[0]), float(point[1])))
    if len(native) < 2:
        raise ValueError("a course needs two points")
    if not all(math.isfinite(v) for p in native for v in p):
        return CourseCheck(False, "outside", None, 0.0, 0, 0)
    length = float(np.sum(geo.distance_km(np.array([p[0] for p in native[:-1]]),
                                          np.array([p[1] for p in native[:-1]]),
                                          np.array([p[0] for p in native[1:]]),
                                          np.array([p[1] for p in native[1:]]))))
    cells, corners = _course_cells(geo, native)
    if len(cells) > max_cells:
        return CourseCheck(False, "too_long", None, _q(length), len(cells), 0)

    def place(cell):
        r, c = cell
        if geo.wraps_y:
            r %= geo.h
        if geo.wraps_x:
            c %= geo.w
        return r, c

    wanted = sorted({place(c) for c in cells} | {place(x) for _k, a, b in corners for x in (a, b)})
    for cell in cells:
        r, c = place(cell)
        if not (0 <= r < geo.h and 0 <= c < geo.w):
            return CourseCheck(False, "outside", (r, c), _q(length), len(cells), 0)
    wanted = [(r, c) for r, c in wanted if 0 <= r < geo.h and 0 <= c < geo.w]
    status: Dict[Tuple[int, int], Tuple[bool, bool, bool]] = {}
    names = geo.field_names(None)
    windows = 0
    if wanted:
        lo = min(r for r, _ in wanted)
        hi = max(r for r, _ in wanted) + 1
        c0, c1 = _col_span(sorted({c for _, c in wanted}), geo)
        by_row: Dict[int, List[int]] = {}
        for r, c in wanted:
            by_row.setdefault(r, []).append(c)
        for p0, p1, arrays in geo.bands(names, (lo, hi), (c0, c1), COURSE_ROWS):
            windows += 1
            land = np.asarray(arrays["land"], dtype=bool)
            for r in range(p0, p1):
                for c in by_row.get(r, ()):
                    x = (c - c0) % geo.w if geo.wraps_x else c - c0
                    rows, colv = np.array([[r]]), np.array([[c]])
                    one = {k: np.asarray(v)[r - p0:r - p0 + 1, x:x + 1] for k, v in arrays.items()}
                    excluded = bool(np.asarray(geo.excluded(rows, colv, one)).ravel()[0])
                    other = bool(np.asarray(geo.other_face(rows, colv)).ravel()[0])
                    status[(r, c)] = (excluded, other, bool(land[r - p0, x]))
    start_face = int(np.asarray(geo.face_index(np.array([[place(cells[0])[0]]]),
                                               np.array([[place(cells[0])[1]]]))).ravel()[0])

    def fails(cell) -> str:
        if place(cell) not in status:
            return "outside"
        excluded, other, land = status[place(cell)]
        if other:
            return "face"
        if excluded:
            return "excluded"
        rr, cc = place(cell)
        if int(np.asarray(geo.face_index(np.array([[rr]]), np.array([[cc]]))).ravel()[0]) != start_face:
            return "face"
        if mode == "land" and not land:
            return "water"
        if mode == "water" and land:
            return "land"
        return ""

    corner_at = {k: (a, b) for k, a, b in corners}
    for k, cell in enumerate(cells):
        reason = fails(cell)
        if reason:
            return CourseCheck(False, reason, place(cell), _q(length), len(cells), windows)
        if k in corner_at:
            a, b = corner_at[k]
            ra, rb = fails(a), fails(b)
            if ra and rb:
                return CourseCheck(False, ra, place(a), _q(length), len(cells), windows)
    return CourseCheck(True, "", None, _q(length), len(cells), windows)


def _col_span(cols: Sequence[int], geo: Geometry) -> Tuple[int, int]:
    """The smallest run of columns holding ``cols`` (across the seam where
    the map wraps), as ``(c0, c1)`` with ``c1`` past the width when it
    crosses."""
    if not geo.wraps_x:
        return min(cols), max(cols) + 1
    span = np.asarray(sorted(set(cols)))
    gaps = np.diff(np.concatenate([span, [span[0] + geo.w]]))
    k = int(np.argmax(gaps))
    start = int(span[(k + 1) % span.size])
    width = geo.w - int(gaps[k]) + 1
    if start + width > geo.w and width < geo.w:
        return start, start + width
    if width >= geo.w:
        return 0, geo.w
    return start, start + width
