"""Very large maps: a continent map, a region map or the whole world
exported whole, up to 16,384 pixels on its long side (docs/region-worlds.md,
phase R6). The whole world is drawn in one of the World map's projections
(world/world_large_map.py).

Export › Large map… in the continent or region viewer asks for a size (4K, 8K, 16K or
any long side from 1,024 to 16,384 pixels), a view the map can draw, the
layers, a format (PNG, PDF or SVG) and a size for its lettering. Then:

* **An estimate first.** :func:`plan` gives the picture's size, the time,
  the disk and the memory it will take on this machine, and refuses what
  will not fit (too little disk or memory) before anything starts.
* **Tile by tile.** The raster is drawn in 512-pixel tiles, a band of them
  at a time across the picture; no array is ever larger than one band
  (512 rows by the picture's width). Each pixel is sampled from the map's
  own fine fields at its own place (bilinear for measures, smooth class
  edges for classes; world/continent_views.py), so two tiles agree on any
  pixel they share and the seams cannot be seen.
* **Vectors over the raster.** Coast, rivers, borders, an optional
  graticule, the map symbols (world/symbol_placement.py, at the level that
  matches the export) and the names (world/continent_labels.py, placed by
  the label engine at the zoom that matches and magnified with the map,
  so they stay clear of each other) are one scene (world/large_map_draw.py):
  anti-aliased into each band of a PNG, vectors in a PDF or an SVG over
  their raster tiles. A scale bar, a north arrow and a title cartouche
  stand on the map; names under them are left out. A settled region map
  (world/region_peoples.py) draws its own names, roads and divisions, and
  a continent (world/continent_peoples.py) its realm, state and county
  borders on the fine crests and rivers, and its roads, railways and sea
  lanes laid on the fine ground.
* **A background job.** :func:`run_job` runs it through the job registry,
  with progress and Stop; the file lands in the world's export cache and is
  downloaded under a name that ends in its format's extension
  (world/download_names.py).

The world, its continents and its regions are only read.
"""

from __future__ import annotations

import math
import os
import re
import shutil
import time
import uuid
from typing import Any, Callable, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple, Union

import numpy as np

from . import continent_views as cv
from .large_map_draw import Line, Lettering, Scene, Shape, Use, rgba, text_width
from .ui_text import Figure, Text, say
from .windows_safe import replace_file

#: The sizes on offer, by the long side in pixels.
SIZES = {"4k": 4096, "8k": 8192, "16k": 16384}
MIN_LONG_PX = 1024
MAX_LONG_PX = 16384
FORMATS = {"png": "image/png", "pdf": "application/pdf", "svg": "image/svg+xml"}
#: What can be drawn over the raster, and what is on unless asked.
LAYERS = ("coast", "rivers", "borders", "symbols", "labels", "places", "pins", "graticule",
          "furniture")
DEFAULT_LAYERS = ("coast", "rivers", "borders", "symbols", "labels", "places", "pins", "furniture")
#: How much larger than on screen names and symbols are set; a picture
#: viewed close as a print wants them larger.
TEXT_SCALES = (1.0, 1.5, 2.0, 3.0)
#: Raster tiles and bands, in pixels.
TILE_PX = 512
#: Raster tiles read their fields together this many pixels across.
CHUNK_PX = 2048
#: Coast lines are traced through samples this many pixels apart.
COAST_STEP_PX = 2
#: Where finished exports are kept: packed on request, so a cache.
EXPORT_DIR = os.path.join(".export-cache", "large-maps")
#: Finished exports kept per world; older ones are removed.
KEEP = 2
MAX_TITLE = 80

#: Cost on the reference Mac (M5 Pro), measured on 4K, 8K and 16K exports
#: of a Standard continent (docs/scientific-evidence/large-maps-r6-2026-10-29):
#: seconds per million pixels drawn for each format, and the scene's cost
#: before the first band (reading the fields, placing the names and the
#: symbols), which grows with the map's cells.
SECONDS_PER_MEGAPIXEL = {"png": 0.26, "pdf": 0.30, "svg": 0.26}
SECONDS_FIXED = 4.0
SECONDS_PER_CELL = 6e-6
#: A region's (and a disc's) scene does not grow with its frame's cells: its
#: tiles are read a chunk at a time and its rivers and symbols from a step
#: no larger than its VECTOR_CELLS, so its cost is the fixed one and the
#: pixels', which its tiles make dearer to draw. Measured on the owner's
#: 4,008-cell-square 3,000 km disc (high detail) on the reference Mac:
#: 4.0 s at 1K, 5.4 s at 2K, 9.9 s at 4K (PDF 11.7 s, SVG 10.2 s) and
#: 30.1 s at 8K, where the frame's cells had said 101 to 118 s.
REGION_SECONDS_PER_MEGAPIXEL = {"png": 0.38, "pdf": 0.46, "svg": 0.38}
#: Bytes on disk per pixel: a relief PNG takes 1.5 bytes a pixel at one
#: pixel a cell and less as the cells grow (smooth between them), falling
#: with the cell's size in pixels to the power 0.43; each format's share of
#: that, and a tenth more to be safe.
BYTES_PER_PIXEL_AT_ONE = 1.5
BYTES_FALL = 0.43
FORMAT_BYTES = {"png": 1.0, "pdf": 0.75, "svg": 0.95}
#: Memory beyond the map's own fields: a band of RGB, its RGBA drawing
#: layer and a tile's working arrays, with room for the scene.
TILE_WORK_BYTES = 192 * 1024 ** 2
#: What a continent's fields, names and symbols hold while it is drawn,
#: per cell of its frame (1.4 GB for the measured 2.35-million-cell frame).
CONTINENT_BYTES_PER_CELL = 640
DISK_RESERVE_BYTES = 1024 ** 3

#: The viewer's inks and halo (web/continent-labels.js INKS, HALO).
INKS = {"land": "rgb(70, 54, 38)", "relief": "rgb(92, 58, 30)", "life": "rgb(42, 78, 40)",
        "water": "rgb(28, 78, 122)", "peoples": "rgb(102, 30, 48)", "place": "rgb(24, 26, 30)"}
HALO = "rgba(250, 247, 238, 0.92)"
#: Each look's lettering, where it is not the viewer's cream halo and dark
#: inks: the halo (and its width, in type sizes) is the look's own paper, so
#: a name sits on its map rather than on a sticker; a dark look letters its
#: names pale on a dark halo, as the World map does (web/map-names.js).
LOOK_LETTERING = {
    "paper": {"halo": "rgba(239, 226, 194, 0.9)"},
    "parchment": {"halo": "rgba(236, 222, 190, 0.9)"},
    "vintage": {"halo": "rgba(240, 231, 208, 0.9)"},
    "ink_wash": {"halo": "rgba(242, 238, 228, 0.88)", "ink": "rgb(38, 36, 34)", "width": 0.24},
    "minimal": {"halo": "rgba(255, 255, 255, 0.82)", "width": 0.18},
    "fantasy": {"halo": "rgba(252, 249, 236, 0.9)"},
    "night": {"halo": "rgba(10, 13, 18, 0.82)", "ink": "rgb(238, 234, 222)",
              "water": "rgb(176, 210, 236)"},
    "blueprint": {"halo": "rgba(13, 34, 59, 0.82)", "ink": "rgb(226, 238, 246)",
                  "water": "rgb(186, 220, 244)"},
    "graphical": {"halo": "rgba(8, 20, 38, 0.8)", "ink": "rgb(240, 238, 228)",
                  "water": "rgb(176, 226, 236)"},
    "woodcut": {"halo": "rgba(241, 230, 204, 0.9)", "ink": "rgb(27, 23, 20)", "width": 0.24},
    "watercolour": {"halo": "rgba(251, 247, 238, 0.88)"},
    "portolan": {"halo": "rgba(239, 227, 200, 0.9)"},
    "admiralty": {"halo": "rgba(246, 241, 227, 0.9)"},
}
#: An ocean is the World map's (world/world_labels.py), lettered as its seas.
WATER_KINDS = frozenset(("ocean", "sea", "bay", "cove", "strait", "sound", "river", "tributary",
                         "lake"))
RELIEF_KINDS = frozenset(("range", "spur", "peak", "pass", "plateau", "valley", "gorge"))
LIFE_KINDS = frozenset(("forest", "desert", "dune_sea", "heath", "moor", "marsh"))
RIVER_INK = "rgba(54, 118, 178, 0.9)"
BORDER_INK = "rgba(122, 32, 52, 0.85)"
COAST_INK = "rgba(48, 62, 74, 0.75)"
GRATICULE_INK = "rgba(40, 52, 64, 0.38)"
#: A region's roads and a continent's routes (web/continent-maps.js
#: ROAD_STYLES): width and dash, px, and the ink of the routes not roads.
ROAD_INK = "rgba(120, 82, 44, 0.85)"
#: A story pin's name, beside its disc.
PIN_NAME_INK = "rgba(34, 34, 38, 0.95)"
ROAD_STYLES = {"main_road": (2.2, None), "road": (1.4, None), "track": (1.0, (4.0, 3.0)),
               "trunk": (2.2, None), "spur": (1.4, None), "railway": (1.6, (6.0, 2.0)),
               "sea_lane": (1.2, (5.0, 4.0))}
ROUTE_INKS = {"railway": "rgba(52, 52, 58, 0.9)", "sea_lane": "rgba(58, 130, 168, 0.85)"}
#: A continent's borders by level (web/continent-maps.js BORDER_STYLES):
#: width and dash, px.
DIVISION_STYLES = {"realm": (1.3, (5.0, 3.0)), "state": (0.9, (3.0, 3.0)),
                   "county": (0.6, (1.5, 2.5))}
LAKE_RGB = cv.LAKE_RGB


class LargeMapError(ValueError):
    """A request this app cannot export."""


class LargeMapStopped(Exception):
    """The author stopped the export."""


# ---------------------------------------------------------------------------
# What is asked for
# ---------------------------------------------------------------------------

def long_side(size: Any) -> int:
    """The long side in pixels of ``4k``, ``8k``, ``16k`` or a number."""
    if isinstance(size, str) and size.strip().lower() in SIZES:
        return SIZES[size.strip().lower()]
    try:
        value = int(float(size))
    except (TypeError, ValueError):
        raise LargeMapError("Choose 4K, 8K, 16K or a size in pixels") from None
    if not MIN_LONG_PX <= value <= MAX_LONG_PX:
        raise LargeMapError(f"A large map is {MIN_LONG_PX:,} to {MAX_LONG_PX:,} pixels "
                            "on its long side")
    return value


def default_text_scale(long_px: int) -> float:
    return 1.0 if long_px <= 4096 else 1.5 if long_px <= 8192 else 2.0


def clean_request(body: Mapping[str, Any]) -> Dict[str, Any]:
    """An export request, checked and written the one way it is kept."""
    body = dict(body or {})
    subject = body.get("subject") or {}
    kind = str(subject.get("kind") or "continent")
    if kind == "continent":
        raw = str(subject.get("number", ""))
        if not (raw.isdigit() and len(raw) <= 6):
            raise LargeMapError("A continent is named by its number")
        clean_subject: Dict[str, Any] = {"kind": "continent", "number": int(raw)}
    elif kind == "region":
        rid = str(subject.get("id") or "")
        if not re.fullmatch(r"r[0-9a-f]{10,40}", rid):
            raise LargeMapError("A region is named by its id")
        clean_subject = {"kind": "region", "id": rid, "level": str(subject.get("level") or "standard")}
    elif kind == "world":
        from .world_large_map import clean_projection
        clean_subject = {"kind": "world", "projection": clean_projection(subject.get("projection"))}
    else:
        raise LargeMapError("A large map is of a continent, a region or the whole world")
    long_px = long_side(body.get("size", "4k"))
    fmt = str(body.get("format") or "png").lower()
    if fmt not in FORMATS:
        raise LargeMapError("Choose PNG, PDF or SVG")
    layers = body.get("layers")
    if layers is None:
        layers = list(DEFAULT_LAYERS)
    if not isinstance(layers, (list, tuple)) or any(str(v) not in LAYERS for v in layers):
        raise LargeMapError("Layers are " + ", ".join(LAYERS))
    scale = body.get("text_scale")
    scale = default_text_scale(long_px) if scale in (None, "") else float(scale)
    if scale not in TEXT_SCALES:
        raise LargeMapError("Lettering is 1, 1.5, 2 or 3 times its size on screen")
    season = body.get("season") or None
    title = str(body.get("title") or "").strip()[:MAX_TITLE]
    out = {"subject": clean_subject, "long_px": long_px, "format": fmt,
           "view": str(body.get("view") or "relief"),
           "season": str(season) if season else None,
           "layers": [name for name in LAYERS if name in {str(v) for v in layers}],
           "text_scale": scale, "title": title}
    # The graticule at the viewer's grid spacing, while its grid is on
    # (web/continent-grid.js); the export picks one for its size otherwise.
    if body.get("graticule_step") not in (None, ""):
        from .continent_projections import grid_step
        try:
            out["graticule_step"] = grid_step(body["graticule_step"])
        except ValueError as exc:
            raise LargeMapError(str(exc)) from exc
    # Each summit's height after its name, in the reader's units, as the
    # World map's Peak heights switch writes it (world/world_labels.py).
    from .world_labels import clean_heights
    heights = clean_heights(body.get("peak_heights"))
    if heights:
        out["peak_heights"] = heights
    # The World map key's choices for the view, as on screen
    # (world/continent_catalog.py ``Choices``).
    if body.get("variant"):
        out["variant"] = str(body["variant"])[:80]
    if isinstance(body.get("choices"), Mapping):
        from .continent_catalog import clean_choices
        out["choices"] = clean_choices(body["choices"])
    # Render Studio's sheet of a closer map (web/large-map-export.js): a map
    # look for this picture alone, the World map's own left as it is, and a
    # disc's sheet cut round its Edge.
    if body.get("style") not in (None, ""):
        from .map_appearance import MAP_STYLES
        if str(body["style"]) not in MAP_STYLES:
            raise LargeMapError("Choose one of the map looks")
        out["style"] = str(body["style"])
    if body.get("round"):
        out["round"] = True
    # The sheet's art direction, painting and artwork (world/closer_sheet.py),
    # kept with the request so the export draws what the editor showed.
    if body.get("sheet"):
        from . import closer_sheet
        try:
            sheet = closer_sheet.clean(body["sheet"])
        except ValueError as exc:
            raise LargeMapError(str(exc)) from exc
        if sheet["art_direction"] or sheet["painting"]:
            out["sheet"] = sheet
    return out


# ---------------------------------------------------------------------------
# What is exported: a continent map or a region map
# ---------------------------------------------------------------------------

class Subject:
    """A map that can be exported: its frame, name, views and fields."""

    kind = ""
    frame: Any = None
    name = ""
    map_style = "natural"
    #: The World map key's choices for the view drawn: its property
    #: (``variant``) and its classes, parameters and switches
    #: (world/continent_catalog.py ``Choices``); None for its defaults.
    variant: Optional[str] = None
    #: The world's name in the cartouche; None for the saved world's own.
    world_title: Optional[str] = None
    choices: Any = None
    #: The units summits' heights are written in after their names, or None
    #: for names alone (the request's ``peak_heights``).
    peak_heights: Optional[str] = None

    def choose(self, variant: Optional[str], choices) -> None:
        self.variant = variant or None
        self.choices = choices

    def views(self) -> List[Dict[str, Any]]:
        raise NotImplementedError

    def cells(self, names: Sequence[str], window: Tuple[int, int, int, int]) -> Dict[str, np.ndarray]:
        """Fields ``names`` over cells ``[r0, r1, c0, c1]`` of the frame."""
        raise NotImplementedError

    def rivers(self, km_per_px: float = 0.0) -> List[Tuple[np.ndarray, float]]:
        """Each river a picture of ``km_per_px`` draws (world/river_display.py;
        every river when 0), as plane km points and a weight."""
        return []

    def borders(self) -> List[np.ndarray]:
        """Realm borders as plane km points."""
        return []

    def division_borders(self) -> List[Tuple[np.ndarray, str]]:
        """Borders as plane km points and their level (realm, state or
        county): the realms' alone unless a map settles more."""
        return [(points, "realm") for points in self.borders()]

    def roads(self) -> List[Tuple[np.ndarray, str]]:
        """Roads and tracks as plane km points and their rank."""
        return []

    def symbol_source(self):
        """The field source symbols are placed on (its frame may be coarser
        than the export's), or None."""
        return None

    def symbol_fields(self):
        """The symbols' fields (world/symbol_placement.py ``SymbolFields``)
        read from :meth:`symbol_source`, or None."""
        from .symbol_placement import SymbolFields
        source = self.symbol_source()
        return None if source is None else SymbolFields(source)

    def labels(self) -> Optional[Dict[str, Any]]:
        """The placed labels and the frame shape they are placed on, and
        (``origin``) the row and column of that frame the export's first
        cell is, when it shows only part of it."""
        return None

    def shown_names(self, names: List[Dict[str, Any]], layout: "Layout") -> List[Dict[str, Any]]:
        """The placed names this map letters: all of them, unless some must
        not be read (a players' plate, world/region_book.py)."""
        return names

    def describe(self) -> Dict[str, Any]:
        return {"kind": self.kind, "name": self.name, "width": self.frame.w,
                "height": self.frame.h, "cell_km": round(self.frame.cell_km, 6)}


def _world_name(world_dir: str) -> str:
    from .manifest import load_manifest
    manifest = load_manifest(world_dir) or {}
    return str(manifest.get("name") or os.path.basename(os.path.normpath(world_dir)))


def _map_style(world_dir: str) -> str:
    from .presentation import load_presentation
    return load_presentation(world_dir).get("map_style") or "natural"


def _plane(frame, lat, lon) -> np.ndarray:
    x, y = frame.forward_km(np.asarray(lat, dtype=float), np.asarray(lon, dtype=float))
    return np.stack([np.asarray(x, dtype=float), np.asarray(y, dtype=float)], axis=-1)


def _world_lines(world_dir: str, frame, kind: str, km_per_px: float = 0.0) -> List[Any]:
    """The world's own rivers or realm borders near a frame, as plane km:
    the rivers a picture of ``km_per_px`` draws (world/river_display.py)."""
    from .sphere import Grid

    def near(lat, lon):
        fx, fy = frame.fractions(np.asarray(lat), np.asarray(lon))
        return np.isfinite(fx) & (fx > -0.02) & (fx < 1.02) & (fy > -0.02) & (fy < 1.02)

    with np.load(os.path.join(world_dir, "world_data.npz"), allow_pickle=False) as data:
        height, width = data["elevation"].shape
        land = np.asarray(data["land"], dtype=bool)
        realm = np.asarray(data["realm"]) if "realm" in data.files else None
    out: List[Any] = []
    if kind == "borders":
        if realm is None:
            return []
        for line in cv._realm_borders(realm, land, height, width, near):
            points = np.asarray(line, dtype=float)
            out.append(_plane(frame, points[:, 0], points[:, 1]))
        return out
    from .river_display import reaches_at
    from .upsample import saved_river_reaches
    reaches = saved_river_reaches(world_dir, Grid(width, height, frame.radius_km))
    for reach in reaches_at(reaches, km_per_px):
        geometry = reach.get("geometry_xy")
        points = np.asarray([] if geometry is None else geometry, dtype=float)
        if points.ndim != 2 or len(points) < 2:
            continue
        lon = points[:, 0] / width * 360.0 - 180.0
        lat = 90.0 - points[:, 1] / height * 180.0
        if not near(lat, lon).any():
            continue
        q = max(float(reach.get("mean_discharge_m3s") or 0.0), 0.01)
        order = max(int(reach.get("stream_order") or 1), 1)
        out.append((_plane(frame, lat, lon), _river_weight(order, q)))
    return out


def _river_weight(order: float, discharge: float) -> float:
    """The viewer's river weight (world/continent_views.py ``overlays``)."""
    return float(np.clip(0.48 + 0.18 * order + 0.16 * np.log10(max(discharge, 0.0) + 1), 0.62, 2.8))


def _reach_lines(frame, fields: Mapping[str, np.ndarray],
                 km_per_px: float = 0.0) -> List[Tuple[np.ndarray, float]]:
    """A frame's own rivers (world/continent_hydrology.py ``reach_graph``),
    those a picture of ``km_per_px`` draws (world/river_display.drawn_lines)."""
    from .continent_hydrology import reach_graph
    from .river_display import drawn_lines
    arrays, _summary = reach_graph(frame, fields)
    points = arrays["points_km"].astype(float)
    drawn = drawn_lines(arrays, km_per_px)
    out = []
    for start, count, order, q, shown in zip(arrays["reach_start"], arrays["reach_count"],
                                             arrays["reach_order"], arrays["reach_discharge_m3s"],
                                             drawn):
        if count < 2 or not shown:
            continue
        out.append((points[start:start + count], _river_weight(float(order), float(q))))
    return out


RIVER_FIELDS = ("is_river", "lake", "land", "flow_direction", "stream_order",
                "discharge_mean_m3s", "drainage_km2")


class ContinentSubject(Subject):
    kind = "continent"

    def __init__(self, world_dir: str, number: int):
        self.world_dir = os.path.realpath(world_dir)
        self.number = int(number)
        self.record = cv._record(self.world_dir, self.number)
        if self.record.get("status") not in ("generated", "partial"):
            raise LargeMapError("Generate this continent's map first")
        self.rev = cv.revision(self.world_dir, self.number, self.record)
        self.frame = cv._frame(self.world_dir, self.number)
        info = cv.describe(self.world_dir, self.number)
        self.name = info.get("name") or f"Continent {self.number}"
        self.map_style = _map_style(self.world_dir)
        self._views = info["views"]

    def views(self) -> List[Dict[str, Any]]:
        return list(self._views)

    def catalogue_target(self):
        from .continent_catalog import continent_target
        return continent_target(self.world_dir, self.number, self.rev)

    def cells(self, names, window):
        r0, r1, c0, c1 = window
        fields = cv.arrays(self.world_dir, self.number, names, self.rev)
        return {name: value[r0:r1, c0:c1] for name, value in fields.items()}

    def _on_whole(self, rows, cols):
        """Positions on this subject's frame as positions on the continent's."""
        return rows, cols

    def _finer(self, rows, cols, scale):
        """The continent's built finer level a block of pixels is drawn from
        (``continent_views._finer_at``) and the pixels' places on the whole
        frame, or None."""
        rows, cols = self._on_whole(np.asarray(rows, dtype=float), np.asarray(cols, dtype=float))
        finer = cv._finer_at(cv._detail(self.world_dir, self.number), scale, rows, cols)
        return None if finer is None else (finer, rows, cols)

    def finer_pixels(self, view: str, season: Optional[str], names, rows, cols, scale: float):
        """The view's fields ``names`` at pixels (positions ``rows`` by
        ``cols``, ``scale`` pixels a cell) from the finest built level finer
        than its cells there (world/continent_detail.py), Standard standing
        in where no finer tile is; None where none lies under them."""
        found = self._finer(rows, cols, scale)
        if found is None:
            return None
        finer, rows, cols = found
        satellite = view == "relief" and self.map_style == "satellite"
        return cv.finer_sampled(self.world_dir, self.number, self.rev, finer, view, season,
                                satellite, names, rows, cols, scale)

    def finer_signed(self, rows, cols, scale: float) -> Optional[np.ndarray]:
        """The signed height at points from the finest built level there
        (the coast's), or None."""
        found = self._finer(rows, cols, scale)
        if found is None:
            return None
        finer, rows, cols = found
        return cv.finer_ground(self.world_dir, self.number, self.rev, finer, rows, cols,
                               scale)["signed"]

    def rivers(self, km_per_px=0.0):
        from .continent_features import hydrology_stored
        if hydrology_stored():
            fields = cv.arrays(self.world_dir, self.number, RIVER_FIELDS, self.rev)
            if all(name in fields for name in RIVER_FIELDS):
                return _reach_lines(self.frame, fields, km_per_px)
        return _world_lines(self.world_dir, self.frame, "rivers", km_per_px)

    def places(self) -> Optional[Dict[str, Any]]:
        """The continent's borders and routes on its fine ground
        (world/continent_peoples.py), laid first when they are not yet;
        None when they cannot be."""
        if not hasattr(self, "_places"):
            from .continent_peoples import read
            try:
                self._places = read(self.world_dir, self.number)
            except (OSError, ValueError, KeyError):
                self._places = None
        return self._places

    def _plane_of(self, points) -> np.ndarray:
        """Fractions of the frame (x across, y down) as plane km."""
        f = self.frame
        p = np.asarray(points, dtype=float).reshape(-1, 2)
        return np.stack([f.x_min_km + p[:, 0] * f.w * f.cell_km,
                         f.y_max_km - p[:, 1] * f.h * f.cell_km], axis=1)

    def borders(self):
        return [points for points, level in self.division_borders() if level == "realm"]

    def division_borders(self):
        """The realms', states' and counties' borders settled on the fine
        crests and rivers; the world's realm borders until they are."""
        record = self.places()
        if record is None:
            return [(points, "realm") for points in _world_lines(self.world_dir, self.frame,
                                                                  "borders")]
        return [(self._plane_of(line), level) for level in ("county", "state", "realm")
                for line in record["borders"].get(level) or [] if len(line) >= 2]

    def roads(self):
        """The world's roads, railways and sea lanes laid on the fine ground."""
        record = self.places()
        if record is None:
            return []
        return [(self._plane_of(route["path"]), route["rank"])
                for route in record["routes"] if len(route["path"]) >= 2]

    def symbol_source(self):
        from .field_source import ContinentFieldSource, WorldFieldSource
        return ContinentFieldSource(WorldFieldSource(self.world_dir), self.number)

    def labels(self):
        from .continent_gazetteer import catalogue
        cat = catalogue(self.world_dir, self.number)
        if not self.peak_heights:
            return {"placed": cat["labels"], "shape": cat["shape"]}
        # The summits with their heights: the names laid out again, as the
        # longer names need their own room.
        from .continent_labels import candidates, place
        from .world_labels import height_text
        features = [{**feature, "name": {**feature["name"], "name": (
                        f"{feature['name']['name']} "
                        f"{height_text(feature['height_m'], self.peak_heights)}")}}
                    if feature.get("kind") == "peak" and feature.get("name")
                    and feature.get("height_m") is not None else feature
                    for feature in cat["features"]]
        sheet = cat["sheet"]
        land = np.asarray(sheet["fields"]["land"], dtype=bool) & sheet["inside"]
        return {"placed": place(candidates(features, cat["places"], cat["shape"]),
                                cat["shape"], land),
                "shape": cat["shape"]}


class RegionSubject(Subject):
    kind = "region"
    #: Rivers and symbols are read whole from the finest step no larger than this.
    VECTOR_CELLS = 2048

    def __init__(self, world_dir: str, rid: str, level: str):
        from . import region_generation as rg
        from . import region_maps as rm
        self.world_dir = os.path.realpath(world_dir)
        self.rid = rid
        self.level = level
        if level not in rm.LEVEL_ORDER:
            raise LargeMapError("Choose standard, high or ultra")
        self.spec = rm.read_spec(self.world_dir, rid)
        self.plan = rm.plan_level(self.world_dir, self.spec, level)
        status = rg.level_status(self.world_dir, self.spec, level, self.plan)
        if status.get("status") not in ("generated", "partial"):
            raise LargeMapError("Generate this region's map first")
        self.steps = self.plan["steps"]
        self.finest = self.steps[-1]
        self.frame = self.finest.frame
        self.name = self.spec.get("name") or "Region"
        self.map_style = _map_style(self.world_dir)
        self.available = set(rg.available_fields(self.finest.kind))
        # A disc world's own region is drawn as the disc, its Edge included
        # (world/disc_worlds.py).
        from .disc_worlds import disc_for_region
        self.disc = disc_for_region(self.world_dir, rid)

    def views(self):
        from .continent_catalog import views as catalogue_views
        out = []
        for key, spec in cv.VIEWS.items():
            if all(name in self.available for name in spec["fields"]):
                out.append({"id": key, "title": spec["title"], "seasonal": bool(spec.get("seasonal"))})
        # Every other catalogue view and style (world/continent_catalog.py).
        out += [{"id": row["id"], "title": row["title"], "seasonal": row["seasonal"],
                 "detail": row["detail"]}
                for row in catalogue_views(self.world_dir, region=True)]
        return out

    def catalogue_target(self):
        from .region_views import catalogue_target
        return catalogue_target(self.world_dir, self.rid, self.level)

    def _read(self, names, window, step=None):
        from .region_generation import level_fields
        return level_fields(self.world_dir, self.rid, self.level, names, window=window,
                            plan=self.plan, step=step)

    def cells(self, names, window):
        r0, r1, c0, c1 = window
        names = list(names)
        stored = [n for n in names if not n.startswith("_")]
        derived = [n for n in names if n.startswith("_")]
        out: Dict[str, np.ndarray] = {}
        if stored:
            out.update(self._read(stored, window))
        if "_koppen" in derived:
            fields = self._read(cv.VIEWS["koppen"]["fields"], window)
            out["_koppen"] = cv.koppen_classes(fields, cv._season_weights(self.world_dir))
        if "_signed" in derived or "_shade" in derived:
            # The shade's slopes are read two cells past the window, so a
            # window's edge is shaded as the cells beyond it say.
            grow = 2
            whole = self.finest.frame
            big = (max(r0 - grow, 0), min(r1 + grow, whole.h),
                   max(c0 - grow, 0), min(c1 + grow, whole.w))
            base = self._read(("elevation", "land"), big)
            signed = cv.signed_height(base["elevation"], base["land"])
            cut = (slice(r0 - big[0], r1 - big[0]), slice(c0 - big[2], c1 - big[2]))
            if "_signed" in derived:
                out["_signed"] = signed[cut]
            if "_shade" in derived:
                out["_shade"] = cv.hill_shade(signed, self.frame.cell_km)[cut]
        return out

    def finer_pixels(self, view: str, season: Optional[str], names, rows, cols, scale: float):
        """The view's fields ``names`` at pixels from the High or Ultra built
        over this level, where their cells are finer than the pixels and
        their tiles lie under them (region_views.finer_sampled), as the
        viewer draws them; None elsewhere."""
        from .region_views import finer_sampled
        satellite = view == "relief" and self.map_style == "satellite"
        return finer_sampled(self.world_dir, self.rid, self.level, view, season, satellite,
                             list(names), rows, cols, scale)

    def finer_signed(self, rows, cols, scale: float) -> Optional[np.ndarray]:
        """The signed height at points from the finer level built there (the
        coast's), or None."""
        from .region_views import finer_sampled
        found = finer_sampled(self.world_dir, self.rid, self.level, "relief", None, False,
                              ["_signed"], rows, cols, scale)
        return None if found is None else found["_signed"]

    def _vector_step(self):
        fit = [s for s in self.steps if max(s.frame.w, s.frame.h) <= self.VECTOR_CELLS]
        return fit[-1] if fit else self.steps[0]

    def rivers(self, km_per_px=0.0):
        """The region's own rivers from its finest simulated step that fits,
        once its tiles carry water (phase R3); the world's until then."""
        from .region_generation import available_fields
        steps = [s for s in self.steps if s.kind == "simulated"
                 and max(s.frame.w, s.frame.h) <= self.VECTOR_CELLS]
        if steps and all(name in available_fields(steps[-1].kind) for name in RIVER_FIELDS):
            fields = self._read(RIVER_FIELDS, None, step=steps[-1].step)
            lines = _reach_lines(steps[-1].frame, fields, km_per_px)
            if lines:
                return lines
        return _world_lines(self.world_dir, self.frame, "rivers", km_per_px)

    def peoples(self) -> Optional[Dict[str, Any]]:
        """The region's peoples record (world/region_peoples.py), settled
        first when it is not yet; None when it cannot be."""
        if not hasattr(self, "_peoples"):
            from . import region_peoples as rp
            try:
                self._peoples = rp.read(self.world_dir, self.rid, self.level)
            except (rp.PeoplesNotBuilt, OSError, ValueError, KeyError):
                self._peoples = None
        return self._peoples

    def _plane_of(self, points) -> np.ndarray:
        """Fractions of the finest frame (x across, y down) as plane km."""
        f = self.finest.frame
        p = np.asarray(points, dtype=float).reshape(-1, 2)
        return np.stack([f.x_min_km + p[:, 0] * f.w * f.cell_km,
                         f.y_max_km - p[:, 1] * f.h * f.cell_km], axis=1)

    def borders(self):
        """The region's own divisions once it is settled (each stays inside
        its world realm, so the realms' borders are among theirs); the
        world's realm borders until then."""
        record = self.peoples()
        if record is None:
            return _world_lines(self.world_dir, self.frame, "borders")
        out = []
        for division in record["divisions"]:
            for ring in division.get("outline") or []:
                if len(ring) >= 3:
                    out.append(self._plane_of([*ring, ring[0]]))
        return out

    def roads(self):
        record = self.peoples()
        if record is None:
            return []
        return [(self._plane_of(road["path"]), road["rank"])
                for road in record["roads"] if len(road["path"]) >= 2]

    def labels(self):
        record = self.peoples()
        if record is None:
            return None
        return {"placed": record["labels"],
                "shape": (record["frame"]["height"], record["frame"]["width"])}

    def symbol_source(self):
        from .field_source import RegionFieldSource, WorldFieldSource
        return RegionFieldSource(WorldFieldSource(self.world_dir), self.rid, self.level,
                                 step=self._vector_step().step)


def subject_for(world_dir: str, subject: Mapping[str, Any]) -> Subject:
    if subject["kind"] == "continent":
        return ContinentSubject(world_dir, subject["number"])
    if subject["kind"] == "world":
        from .world_large_map import WorldSubject
        return WorldSubject(world_dir, subject["projection"])
    return RegionSubject(world_dir, subject["id"], subject["level"])


# ---------------------------------------------------------------------------
# The picture's layout
# ---------------------------------------------------------------------------

class Layout:
    """Pixels of the export over its subject's frame: the picture's size,
    pixels per cell, and the label zoom and symbol level that match."""

    def __init__(self, frame, long_px: int, text_scale: float):
        self.frame = frame
        self.long_px = int(long_px)
        self.scale = self.long_px / float(max(frame.w, frame.h))
        self.width = max(1, int(round(frame.w * self.scale)))
        self.height = max(1, int(round(frame.h * self.scale)))
        self.text_scale = float(text_scale)

    @property
    def pixels(self) -> int:
        return self.width * self.height

    def bands(self) -> List[Tuple[int, int]]:
        return [(y, min(TILE_PX, self.height - y)) for y in range(0, self.height, TILE_PX)]

    def tiles(self) -> int:
        return math.ceil(self.width / TILE_PX) * math.ceil(self.height / TILE_PX)

    def px(self, points_km: np.ndarray) -> np.ndarray:
        """Plane km to export pixels (x across, y down)."""
        f = self.frame
        points = np.asarray(points_km, dtype=float)
        x = (points[..., 0] - f.x_min_km) / f.cell_km * self.scale
        y = (f.y_max_km - points[..., 1]) / f.cell_km * self.scale
        return np.stack([x, y], axis=-1)

    def km_per_px(self) -> float:
        return self.frame.cell_km / self.scale

    def label_zoom(self, zooms: Sequence[int], long_px: Optional[float] = None
                   ) -> Tuple[int, float]:
        """The label zoom whose names, magnified with the map, are nearest
        the lettering size asked for, and how much they are magnified.
        ``long_px`` is the long side, at this export's scale, of the frame
        the labels are placed on when the export shows only part of it."""
        long_px = float(self.long_px if long_px is None else long_px)
        first, last = int(zooms[0]), int(zooms[1])
        wanted = math.log2(max(long_px / (TILE_PX * self.text_scale), 1e-9))
        zoom = min(max(int(round(wanted)), first), last)
        return zoom, long_px / (TILE_PX * 2.0 ** zoom)

    def labels_long_px(self, shape: Tuple[int, int], origin) -> Optional[float]:
        """The long side of the labels' frame at this scale, for an export
        of part of it (``origin`` set); None for the whole frame."""
        return None if origin is None else self.scale * max(shape)


# ---------------------------------------------------------------------------
# The raster, tile by tile
# ---------------------------------------------------------------------------

#: The fields of a view drawn by the World map's painters
#: (world/continent_catalog.py): it reads its own.
CATALOGUE = ["_catalogue"]


def view_fields(subject: Subject, view: str, season: Optional[str]) -> List[str]:
    if not any(row["id"] == view for row in subject.views()):
        raise LargeMapError(f"This map cannot draw {view!r}")
    if view not in cv.VIEWS:
        return list(CATALOGUE)
    names = list(cv._field_names(view, season)) + ["_signed", "_shade"]
    if view == "koppen":
        names = ["_koppen", "_signed", "_shade"]
    if subject.kind == "continent" or "lake" in getattr(subject, "available", ()):
        names.append("lake")
    if view == "relief" and subject.kind == "world":
        # The whole world's water coloured from its softened floor.
        names.append("_sea_floor")
    return names


def _pixel_cells(start: int, count: int, scale: float) -> np.ndarray:
    """Cell positions (centres at whole numbers) of pixel centres."""
    return (start + np.arange(count) + 0.5) / scale - 0.5


def _window(rows: np.ndarray, cols: np.ndarray, frame) -> Tuple[int, int, int, int]:
    """The cells a pixel block samples, with two to spare on every side."""
    r0 = max(int(math.floor(rows[0])) - 2, 0)
    r1 = min(int(math.ceil(rows[-1])) + 3, frame.h)
    c0 = max(int(math.floor(cols[0])) - 2, 0)
    c1 = min(int(math.ceil(cols[-1])) + 3, frame.w)
    return r0, r1, c0, c1


def canopy_at(subject, view: str, rows: np.ndarray, cols: np.ndarray, scale: float):
    """Where the Tree canopy's crowns are drawn on a block of pixels (its
    places on the subject's frame and pixels a cell, with the crowns' seed:
    world/tree_canopy.py ``paint``), as the map's tiles place them; None for
    any other view."""
    if view != "tree_canopy":
        return None
    from .tree_canopy import seed
    number = getattr(subject, "number", None)
    ident = ("continent", int(number)) if number is not None else ("region", subject.rid)
    return (np.asarray(rows, dtype=float), np.asarray(cols, dtype=float), float(scale),
            seed(subject.world_dir, ident))


def paint_tile(fields: Mapping[str, np.ndarray], window: Tuple[int, int, int, int],
               rows: np.ndarray, cols: np.ndarray, layout: Layout, view: str,
               season: Optional[str], style: str, *, world_dir: Optional[str] = None,
               include=None, at=None) -> np.ndarray:
    """One block of pixels (``rows`` by ``cols`` cell positions) of a view,
    RGB uint8, from fields read over ``window``; ``include`` the World map
    key's classes shown (continent_views.hide_classes); ``at`` the Tree
    canopy's crowns' places (:func:`canopy_at`)."""
    r0, _r1, c0, _c1 = window
    lr, lc = rows - r0, cols - c0
    sampled = {}
    for name, value in fields.items():
        if name in cv._CLASS_FIELDS or name == "lake":
            sampled[name] = cv.sample_classes(value, lr, lc, layout.scale, at=(rows, cols))
        elif value.ndim == 3:
            # A colour field (natural colour), channel by channel.
            sampled[name] = np.stack([cv.sample(value[..., k], lr, lc)
                                      for k in range(value.shape[2])], axis=-1)
        else:
            sampled[name] = cv.sample(value, lr, lc)
    if at is not None:
        sampled["_canopy_at"] = at
    return paint_sampled(sampled, view, season, style, world_dir=world_dir, include=include)


def paint_sampled(sampled: Dict[str, np.ndarray], view: str, season: Optional[str], style: str,
                  *, world_dir: Optional[str] = None, include=None) -> np.ndarray:
    """A block of pixels of a view, RGB uint8, from its fields sampled at
    the pixels (``paint_tile``'s, or a finer level's)."""
    land = sampled["_signed"] > 0
    if "elevation" not in sampled:
        sampled["elevation"] = sampled["_signed"]
    # The sea in the World map's Shallows choice, as the viewers draw it.
    from .presentation import load_presentation
    from .planet_palette import EARTH, paint_view
    look = load_presentation(world_dir) if world_dir else {}
    shallows = look.get("shallows", "glow")
    rgb = cv.colour(view, sampled, land, sampled["_shade"], season, style=style,
                    shallows=shallows)
    if include is not None and world_dir:
        rgb = cv.hide_classes(world_dir, view, rgb, sampled[cv.class_field(view)], land,
                              sampled["_shade"], include)
    lake = None
    if "lake" in sampled:
        lake = np.asarray(sampled["lake"]).astype(bool) & land
        if lake.any():
            rgb = cv.draw_lakes(rgb, lake, sampled["_shade"])
    paint_view(rgb, look.get("planet_palette", EARTH), view, sampled["elevation"], land,
               biome_id=sampled.get("biome_id"), lake=lake)
    return np.clip(rgb + 0.5, 0, 255).astype(np.uint8)


def _catalogue_pixels(target, view: str, season: Optional[str], rows: np.ndarray,
                      cols: np.ndarray, scale: float, subject: Optional[Subject] = None
                      ) -> np.ndarray:
    from .continent_catalog import paint_block
    chosen = {"variant": getattr(subject, "variant", None),
              "choices": getattr(subject, "choices", None)}
    if len(rows) < 2 or len(cols) < 2:
        # The painters need a step between pixels: a one-pixel edge strip
        # is drawn as two and cut.
        rows2 = rows if len(rows) > 1 else np.array([rows[0], rows[0] + 1.0 / scale])
        cols2 = cols if len(cols) > 1 else np.array([cols[0], cols[0] + 1.0 / scale])
        rgb = paint_block(target, view, rows2, cols2, scale, season=season,
                          **chosen)[:len(rows), :len(cols)]
    else:
        rgb = paint_block(target, view, rows, cols, scale, season=season, **chosen)
    return np.clip(rgb + 0.5, 0, 255).astype(np.uint8)


def _with_edge(subject: Subject, layout: Layout, rows: np.ndarray, x0: int,
               rgb: np.ndarray) -> np.ndarray:
    """A block of pixels with a disc's Edge drawn on it; any other subject's
    as it was."""
    disc = getattr(subject, "disc", None)
    if disc is None:
        return rgb
    from .region_views import disc_edge
    cols = _pixel_cells(x0, rgb.shape[1], layout.scale)
    edged = disc_edge(disc, layout.frame, rows, cols, layout.scale, rgb.astype(float))
    return np.clip(np.round(edged), 0, 255).astype(np.uint8)


#: The paper a round sheet stands on past a disc's Edge: each look's own
#: (its lettering's halo), else a warm cream.
SHEET_PAPER = (246, 241, 228)


def round_sheet(subject: Subject, layout: Layout, y0: int, x0: int, rgb: np.ndarray) -> np.ndarray:
    """A block of a disc's sheet cut round: pixels past the Edge's falls
    and mist are the sheet's paper, so the picture is the disc. Any other
    subject's block is as it was."""
    disc = getattr(subject, "disc", None)
    if disc is None:
        return rgb
    from .disc_worlds import EDGE_BAND_MIN_PX, EDGE_BAND_SHARE
    f = layout.frame
    rows = _pixel_cells(y0, rgb.shape[0], layout.scale)
    cols = _pixel_cells(x0, rgb.shape[1], layout.scale)
    x = f.x_min_km + (cols + 0.5) * f.cell_km
    y = f.y_max_km - (rows + 0.5) * f.cell_km
    rim = float(disc["rim_km"])
    band = max(rim * EDGE_BAND_SHARE, EDGE_BAND_MIN_PX * layout.km_per_px())
    past = np.hypot(x[None, :], y[:, None]) > rim + 2.0 * band
    if not past.any():
        return rgb
    halo = LOOK_LETTERING.get(subject.map_style, {}).get("halo")
    paper = (np.array(rgba(halo)[:3], dtype=float) * 255.0 if halo else np.array(SHEET_PAPER))
    out = np.array(rgb, copy=True)
    out[past] = np.clip(np.round(paper), 0, 255).astype(np.uint8)
    return out


def raster_tiles(subject: Subject, layout: Layout, view: str, season: Optional[str],
                 y0: int, rows_px: int, names: Sequence[str]) -> Iterable[Tuple[int, np.ndarray]]:
    """The tiles of the band at pixel row ``y0``: each tile's left pixel and
    its RGB. Fields are read for a few tiles at a time."""
    rows = _pixel_cells(y0, rows_px, layout.scale)
    for tx, rgb in _raster_tiles(subject, layout, view, season, y0, rows_px, names):
        yield tx, _with_edge(subject, layout, rows, tx, rgb)


def _raster_tiles(subject: Subject, layout: Layout, view: str, season: Optional[str],
                  y0: int, rows_px: int, names: Sequence[str]) -> Iterable[Tuple[int, np.ndarray]]:
    style = subject.map_style
    if hasattr(subject, "paint_pixels"):
        # The whole world: each pixel goes back through its projection.
        for tx in range(0, layout.width, TILE_PX):
            yield tx, subject.paint_pixels(layout, view, season, names, y0, rows_px, tx,
                                           min(TILE_PX, layout.width - tx))
        return
    rows = _pixel_cells(y0, rows_px, layout.scale)
    if list(names) == CATALOGUE:
        target = subject.catalogue_target()
        for tx in range(0, layout.width, TILE_PX):
            cols = _pixel_cells(tx, min(TILE_PX, layout.width - tx), layout.scale)
            yield tx, _catalogue_pixels(target, view, season, rows, cols, layout.scale, subject)
        return
    include = getattr(subject.choices, "include", None)
    for x0 in range(0, layout.width, CHUNK_PX):
        chunk = min(CHUNK_PX, layout.width - x0)
        cols = _pixel_cells(x0, chunk, layout.scale)
        window = _window(rows, cols, layout.frame)
        fields = None
        for tx in range(x0, x0 + chunk, TILE_PX):
            width = min(TILE_PX, x0 + chunk - tx)
            tile_cols = cols[tx - x0:tx - x0 + width]
            rgb = _finer_tile(subject, layout, view, season, names, rows, tile_cols)
            if rgb is None:
                # Read once a chunk, and only where Standard draws it.
                fields = subject.cells(names, window) if fields is None else fields
                rgb = paint_tile(fields, window, rows, tile_cols, layout, view, season, style,
                                 world_dir=subject.world_dir, include=include,
                                 at=canopy_at(subject, view, rows, tile_cols, layout.scale))
            yield tx, rgb


def _finer_tile(subject: Subject, layout: Layout, view: str, season: Optional[str], names,
                rows: np.ndarray, cols: np.ndarray) -> Optional[np.ndarray]:
    """A block of pixels drawn from a continent's finer detail where it is
    built under them and finer than their cells; None elsewhere."""
    finer = getattr(subject, "finer_pixels", None)
    if finer is None or len(rows) < 2 or len(cols) < 2:
        return None
    sampled = finer(view, season, names, rows, cols, layout.scale)
    if sampled is None:
        return None
    at = canopy_at(subject, view, rows, cols, layout.scale)
    if at is not None:
        sampled["_canopy_at"] = at
    return paint_sampled(sampled, view, season, subject.map_style, world_dir=subject.world_dir,
                         include=getattr(subject.choices, "include", None))


def raster_block(subject: Subject, layout: Layout, view: str, season: Optional[str],
                 x0: int, y0: int, width: int, height: int) -> np.ndarray:
    """Any block of the raster, drawn on its own (for seam tests and
    previews): the same pixels the tiles draw."""
    names = view_fields(subject, view, season)
    if hasattr(subject, "paint_pixels"):
        return subject.paint_pixels(layout, view, season, names, y0, height, x0, width)
    rows = _pixel_cells(y0, height, layout.scale)
    cols = _pixel_cells(x0, width, layout.scale)
    if names == CATALOGUE:
        return _with_edge(subject, layout, rows, x0, _catalogue_pixels(
            subject.catalogue_target(), view, season, rows, cols, layout.scale, subject))
    rgb = _finer_tile(subject, layout, view, season, names, rows, cols)
    if rgb is None:
        window = _window(rows, cols, layout.frame)
        fields = subject.cells(names, window)
        rgb = paint_tile(fields, window, rows, cols, layout, view, season, subject.map_style,
                         world_dir=subject.world_dir,
                         include=getattr(subject.choices, "include", None),
                         at=canopy_at(subject, view, rows, cols, layout.scale))
    return _with_edge(subject, layout, rows, x0, rgb)


# ---------------------------------------------------------------------------
# The vectors
# ---------------------------------------------------------------------------

def _chaikin(points: np.ndarray, rounds: int = 2) -> np.ndarray:
    """A polyline rounded by corner cutting, its ends kept."""
    for _ in range(rounds):
        if len(points) < 3:
            return points
        q = 0.75 * points[:-1] + 0.25 * points[1:]
        r = 0.25 * points[:-1] + 0.75 * points[1:]
        middle = np.empty((2 * len(q), 2))
        middle[0::2], middle[1::2] = q, r
        points = np.vstack([points[:1], middle[1:-1], points[-1:]])
    return points


def _split_finite(points: np.ndarray) -> List[np.ndarray]:
    ok = np.isfinite(points).all(axis=1)
    out, start = [], None
    for i, good in enumerate(np.r_[ok, False]):
        if good and start is None:
            start = i
        elif not good and start is not None:
            if i - start >= 2:
                out.append(points[start:i])
            start = None
    return out


def _past_rim(subject: Subject, layout: Layout) -> Optional[Callable[[np.ndarray], np.ndarray]]:
    """For a disc, which export pixels ``(n, 2)`` stand past its rim, on the
    Edge or the dark beyond (world/disc_worlds.py ``outside``); None for any
    other subject. The disc's frame is square round it, so its corners hold
    the hidden globe's ground, whose coast and reefs are not the disc's."""
    disc = getattr(subject, "disc", None)
    if disc is None:
        return None
    from .disc_worlds import outside
    f = layout.frame

    def past(points: np.ndarray) -> np.ndarray:
        x = f.x_min_km + points[:, 0] / layout.scale * f.cell_km
        y = f.y_max_km - points[:, 1] / layout.scale * f.cell_km
        return outside(x, y, disc)
    return past


def coast_lines(subject: Subject, layout: Layout, stop: Callable[[], bool]) -> List[np.ndarray]:
    """The coast in export pixels, cut at a disc's rim."""
    lines = _coast_lines(subject, layout, stop)
    past = _past_rim(subject, layout)
    if past is None:
        return lines
    out: List[np.ndarray] = []
    for line in lines:
        cut = np.array(line, dtype=float)
        cut[past(cut)] = np.nan
        out += _split_finite(cut)
    return out


def _coast_lines(subject: Subject, layout: Layout, stop: Callable[[], bool]) -> List[np.ndarray]:
    """The coast in export pixels: the zero of the signed height, traced
    through samples :data:`COAST_STEP_PX` apart, band by band. Bands share
    their edge row of samples, so lines meet across them."""
    if hasattr(subject, "coast"):
        # The whole world's coast is traced on its grid and cut at the seams.
        return [part for line in subject.coast() for part in _split_finite(layout.px(line))]
    import contourpy
    step = COAST_STEP_PX
    xs = np.arange(0, layout.width + step, step, dtype=float)
    cols = (xs + 0.5) / layout.scale - 0.5
    out: List[np.ndarray] = []
    for y0, rows_px in layout.bands():
        if stop():
            raise LargeMapStopped("Stopped")
        ys = np.arange(y0, y0 + rows_px + step, step, dtype=float)
        ys = ys[ys <= layout.height + step]
        rows = (ys + 0.5) / layout.scale - 0.5
        finer = getattr(subject, "finer_signed", None)
        z = finer(rows, cols, layout.scale / step) if finer is not None else None
        if z is None:
            window = _window(rows, cols, layout.frame)
            signed = subject.cells(["_signed"], window)["_signed"]
            z = cv.sample(signed, rows - window[0], cols - window[2])
        if not (z.min() < 0 < z.max()):
            continue
        for line in contourpy.contour_generator(z=z).lines(0.0):
            if len(line) < 2:
                continue
            out.append(np.stack([xs[0] + line[:, 0] * step, ys[0] + line[:, 1] * step], axis=1))
    return out


#: The graticule's spacings in degrees, finest first: a region can be under
#: a degree across.
GRATICULE_STEPS = (0.1, 0.25, 0.5, 1, 2, 5, 10, 15, 30)


def _frame_bounds(layout: Layout) -> Tuple[float, float, float, float]:
    """The latitudes and longitudes a frame reaches: (lat_lo, lat_hi,
    lon_lo, lon_hi), the whole circle of longitude when a pole is on it."""
    f = layout.frame
    edge = np.linspace(0.0, 1.0, 41)
    xs = np.r_[edge * f.w, np.full(41, f.w), edge * f.w, np.zeros(41)]
    ys = np.r_[np.zeros(41), edge * f.h, np.full(41, f.h), edge * f.h]
    lat, lon = f.inverse_km(f.x_min_km + xs * f.cell_km, f.y_max_km - ys * f.cell_km)
    lat, lon = lat[np.isfinite(lat)], lon[np.isfinite(lon)]
    pole = None
    for value in (90.0, -90.0):
        px = layout.px(_plane(f, value, 0.0))
        if np.isfinite(px).all() and 0 <= px[0] <= layout.width and 0 <= px[1] <= layout.height:
            pole = value
    lat_lo, lat_hi = float(lat.min()), float(lat.max())
    if pole is not None:
        lat_lo, lat_hi = (lat_lo, 90.0) if pole > 0 else (-90.0, lat_hi)
        lon_lo, lon_hi = -180.0, 180.0
    else:
        offset = (lon - f.lon0 + 180.0) % 360.0 - 180.0
        lon_lo, lon_hi = f.lon0 + float(offset.min()), f.lon0 + float(offset.max())
    return lat_lo, lat_hi, lon_lo, lon_hi


def _steps(low: float, high: float, step: float) -> List[float]:
    """The multiples of ``step`` from ``low`` to ``high``, counted whole so
    a tenth of a degree does not drift."""
    first, last = math.ceil(low / step - 1e-9), math.floor(high / step + 1e-9)
    return [round(k * step, 6) for k in range(first, last + 1)]


def graticule(layout: Layout, step: Optional[float] = None
              ) -> Tuple[List[np.ndarray], List[Tuple[str, float, float, str]]]:
    """Parallels and meridians over the frame every ``step`` degrees (the
    viewer's grid spacing), or at a round interval for its size, and their
    degree labels where they meet the left and bottom edges."""
    f = layout.frame
    lat_lo, lat_hi, lon_lo, lon_hi = _frame_bounds(layout)
    span = max(lat_hi - lat_lo, (lon_hi - lon_lo) * math.cos(math.radians((lat_lo + lat_hi) / 2)))
    if not step:
        step = next((s for s in GRATICULE_STEPS if span / s <= 9), 30)
    lines, labels = [], []
    for value in _steps(lat_lo, lat_hi, step):
        if abs(value) >= 90:
            continue
        lons = np.linspace(lon_lo, lon_hi, 721)
        for part in _split_finite(layout.px(_plane(f, np.full_like(lons, value), lons))):
            lines.append(part)
            # Named where it meets the left edge: its leftmost point on the
            # picture, not one beyond it.
            shown = part[(part[:, 0] >= 0) & (part[:, 1] >= 0) & (part[:, 1] <= layout.height)]
            if not len(shown):
                continue
            left = shown[np.argmin(shown[:, 0])]
            if left[0] < layout.width * 0.05 and 0 < left[1] < layout.height:
                labels.append((_degrees(value, "N", "S"), max(left[0], 0.0), left[1], "lat"))
    for value in _steps(lon_lo, lon_hi, step):
        lats = np.linspace(max(lat_lo, -89.5), min(lat_hi, 89.5), 721)
        meridian = round(((value + 180.0) % 360.0) - 180.0, 6)
        for part in _split_finite(layout.px(_plane(f, lats, np.full_like(lats, meridian)))):
            lines.append(part)
            shown = part[(part[:, 1] <= layout.height) & (part[:, 0] >= 0) & (part[:, 0] <= layout.width)]
            if not len(shown):
                continue
            low = shown[np.argmax(shown[:, 1])]
            if low[1] > layout.height * 0.95 and 0 < low[0] < layout.width:
                labels.append((_degrees(meridian, "E", "W"), low[0], min(low[1], layout.height), "lon"))
    return lines, labels


#: A disc's rings are drawn every one of these many km from the hub, the
#: first that puts at most six inside the rim.
DISC_RING_STEPS_KM = (25, 50, 100, 200, 250, 500, 1000, 2000)
#: And its spokes every this many degrees of bearing.
DISC_SPOKE_DEG = 30


def disc_graticule(layout: Layout, disc: Mapping[str, Any]
                   ) -> Tuple[List[np.ndarray], List[Tuple[str, float, float, str]]]:
    """A disc's grid: rings round the hub at a round distance and spokes
    every :data:`DISC_SPOKE_DEG` degrees out to the rim, each ring named in
    km where it crosses the spoke to the top of the map. The hidden globe's
    degrees mean nothing on a disc."""
    rim = float(disc["rim_km"])
    step = next((s for s in DISC_RING_STEPS_KM if rim / s <= 6), DISC_RING_STEPS_KM[-1])
    turn = np.linspace(0.0, 2.0 * math.pi, 721)
    lines, labels = [], []
    for k in range(1, int(rim // step) + 1):
        radius = k * step
        if radius >= rim - 1e-6:
            break
        lines.append(layout.px(np.stack([radius * np.sin(turn), radius * np.cos(turn)], axis=-1)))
        x, y = layout.px(np.array([0.0, radius]))
        labels.append((f"{radius:,.0f} km", float(x), float(y), "lat"))
    reach = np.linspace(0.0, rim, 200)
    for bearing in range(0, 360, DISC_SPOKE_DEG):
        angle = math.radians(bearing)
        lines.append(layout.px(np.stack([reach * math.sin(angle), reach * math.cos(angle)], axis=-1)))
    return lines, labels


def frame_marked_lines(subject: Subject, layout: Layout) -> List[Tuple[List[np.ndarray], str, str]]:
    """The lines marked on the world's grid (world/presentation.py
    ``marked_lines``: its tropics and polar circles, the author's own)
    across a continent's or region's frame, each as its pieces in picture
    pixels, its ink and its name."""
    from .presentation import marked_lines
    f = layout.frame
    lat_lo, lat_hi, lon_lo, lon_hi = _frame_bounds(layout)
    out = []
    for row in marked_lines(subject.world_dir):
        value = float(row["value"])
        if row["axis"] == "lat":
            if not (lat_lo <= value <= lat_hi):
                continue
            lons = np.linspace(lon_lo, lon_hi, 721)
            points = _plane(f, np.full_like(lons, value), lons)
        else:
            if (value - lon_lo) % 360.0 > (lon_hi - lon_lo):
                continue
            lats = np.linspace(max(lat_lo, -89.5), min(lat_hi, 89.5), 721)
            points = _plane(f, lats, np.full_like(lats, value))
        pieces = _split_finite(layout.px(points))
        if pieces:
            out.append((pieces, row["ink"], row["name"]))
    return out


def _degrees(value: float, positive: str, negative: str) -> str:
    if abs(value) < 1e-9:
        return "0°"
    return f"{abs(value):g}° {positive if value > 0 else negative}"


def _symbols(subject: Subject, layout: Layout, scene: Scene, stop) -> List[Use]:
    """The map symbols at the level the export's size calls for, as the
    browser chooses and sizes them (web/map-symbols.js)."""
    from . import map_symbols
    from . import symbol_placement as sp
    fields = subject.symbol_fields()
    if fields is None:
        return []
    sf = fields.frame
    base_x, _base_y = sp.base_tiles(sf)
    k = layout.text_scale
    # The symbol frame's width in export pixels.
    plate = sf.w * sf.cell_km / layout.km_per_px()
    css = plate / k
    level = int(math.floor(math.log2(max(1.0, css) / (base_x * sp.LATTICE * 10))))
    level = max(0, min(sp.MAX_LEVEL, level))
    columns, rows = sp.tile_count(sf, level)
    across = base_x * sp.LATTICE * 2 ** level
    cell = plate / across
    same = sf.same_grid(layout.frame)
    library = map_symbols.library(map_symbols.set_for_style(subject.map_style))
    lod_from = library["lod_from_px"]
    # Only the symbol tiles over the export's own frame: an atlas plate of
    # one town reads a few of its region's tiles, not all of them.
    x0, x1, y0, y1 = 0, columns, 0, rows
    lf = layout.frame
    same_plane = (not sf.wraps and not lf.wraps
                  and (getattr(sf, "lat0", None), getattr(sf, "lon0", None))
                  == (getattr(lf, "lat0", None), getattr(lf, "lon0", None)))
    if same_plane:
        across, down = sf.w * sf.cell_km, sf.h * sf.cell_km
        x0 = max(0, int(math.floor((lf.x_min_km - sf.x_min_km) / across * columns)) - 1)
        x1 = min(columns, int(math.ceil((lf.x_min_km + lf.w * lf.cell_km - sf.x_min_km)
                                        / across * columns)) + 1)
        y0 = max(0, int(math.floor((sf.y_max_km - lf.y_max_km) / down * rows)) - 1)
        y1 = min(rows, int(math.ceil((sf.y_max_km - lf.y_max_km + lf.h * lf.cell_km)
                                     / down * rows)) + 1)
    placed = []
    for y in range(y0, y1):
        if stop():
            raise LargeMapStopped("Stopped")
        for x in range(x0, x1):
            placed.extend(sp.place_tile(fields, level, x, y))
    if not placed:
        return []
    fx = np.array([p["x"] for p in placed])
    fy = np.array([p["y"] for p in placed])
    if same:
        xy = np.stack([fx * layout.frame.w * layout.scale, fy * layout.frame.h * layout.scale], axis=1)
    else:
        xy = layout.px(_plane(layout.frame, [p["lat"] for p in placed], [p["lon"] for p in placed]))
    past = _past_rim(subject, layout)
    # No reef or crag stands on a disc's Edge.
    keep = ~past(xy) if past is not None else np.ones(len(xy), dtype=bool)
    out = []
    for record, (x, y), kept in zip(placed, xy, keep):
        if not kept:
            continue
        size = min(float(record["s"]) * plate,
                   map_symbols.drawn_cap(record["id"], sp.CAP) * cell)
        if not (size > 1.0) or not (np.isfinite(x) and np.isfinite(y)):
            continue
        if x < -size or y < -size or x > layout.width + size or y > layout.height + size:
            continue
        lod = 0
        for index in range(1, len(lod_from)):
            if size / k >= lod_from[index]:
                lod = index
        key = f"{record['id']}@{lod}"
        if key not in scene.symbols:
            from .large_map_draw import symbol_drawing
            drawing = library["symbols"].get(record["id"])
            if drawing is None:
                continue
            scene.symbols[key] = symbol_drawing(drawing, lod, library["paint"])
        out.append(Use(key, float(x), float(y), size, float(record.get("r", 0.0)),
                       bool(record.get("m"))))
    out.sort(key=lambda use: (use.y, use.x))
    return out


def story_pins(subject: Subject, layout: Layout, *, names: bool
               ) -> Tuple[List[Any], List[Lettering]]:
    """The author's story pins on the map: each a disc in the colour the
    author chose with its icon in white over it, as the World map and the
    vector map draw them (world/pin_icons.py), and its name beside it."""
    from matplotlib.path import Path
    from .manifest import read_json
    from .pin_icons import clean_colour, clean_icon, path as icon_path
    from .svg_path import polylines
    from .vector_map import PIN_COLOUR, PIN_ICON
    overrides = read_json(os.path.join(subject.world_dir, "overrides.json"), {}) or {}
    rows = []
    for index, item in enumerate(overrides.get("custom_pois") or [], start=1):
        if not isinstance(item, Mapping):
            continue
        try:
            lat, lon = float(item["lat"]), float(item["lon"])
        except (KeyError, TypeError, ValueError):
            continue
        if not (math.isfinite(lat) and math.isfinite(lon)):
            continue
        if subject.kind != "world":
            # A continent's or a region's frame is a projection about its
            # middle; a pin on the far side of the world would land on it
            # somewhere it is not.
            frame = subject.frame
            near = (math.sin(math.radians(lat)) * math.sin(math.radians(frame.lat0))
                    + math.cos(math.radians(lat)) * math.cos(math.radians(frame.lat0))
                    * math.cos(math.radians(lon - frame.lon0)))
            if near <= 0.0:
                continue
        rows.append((lat, lon, str(item.get("name") or f"Story pin {index}"),
                     clean_icon(item.get("icon")) or PIN_ICON,
                     clean_colour(item.get("colour")) or PIN_COLOUR))
    if not rows:
        return [], []
    x, y = subject.frame.forward_km(np.array([row[0] for row in rows]), np.array([row[1] for row in rows]))
    points = layout.px(np.stack([np.asarray(x, dtype=float), np.asarray(y, dtype=float)], axis=-1))
    k = layout.text_scale
    radius = 7.0 * k
    scale = radius / 6.2
    marks: List[Any] = []
    letters: List[Lettering] = []
    for (_lat, _lon, name, icon, colour), (px, py) in zip(rows, points.tolist()):
        if not (math.isfinite(px) and math.isfinite(py)
                and -radius <= px <= layout.width + radius and -radius <= py <= layout.height + radius):
            continue
        disc = Path.circle((px, py), radius)
        marks.append(Shape(np.asarray(disc.vertices), np.asarray(disc.codes), fill=rgba(colour),
                           stroke=rgba("#1b1b1b"), width=0.9 * k))
        for stroke, closed in polylines(icon_path(icon) or ""):
            line = np.vstack([stroke, stroke[:1]]) if closed else stroke
            marks.append(Line(line * scale + (px, py), rgba("#ffffff"), 1.2 * scale))
        if names:
            letter = _text_line(name, "italic", 10.0 * k, px + radius + 3.0 * k, py,
                                rgba(PIN_NAME_INK))
            letter.halo, letter.halo_width = rgba(HALO), 2.0 * k
            letters.append(letter)
    return marks, letters


def _group(label: Mapping[str, Any]) -> str:
    kind = label["kind"]
    if kind == "place":
        return "place"
    if kind == "realm":
        return "peoples"
    if kind in WATER_KINDS:
        return "water"
    if kind in RELIEF_KINDS:
        return "relief"
    if kind in LIFE_KINDS:
        return "life"
    return "land"


def _face(label: Mapping[str, Any], satellite: bool) -> str:
    if satellite:
        return "sans"
    # Water is lettered in the italic face, an ocean's spaced capitals
    # included, as the World map letters it (web/map-names.js).
    if label.get("italic") and label["kind"] in WATER_KINDS:
        return "italic"
    if label.get("upper"):
        return "caps"
    if label.get("italic"):
        return "italic"
    return "sans"


def _mark(kind: str, x: float, y: float, size: float, ink, halo, ratio: float) -> List[Shape]:
    """A place's mark, as the viewer draws it (web/continent-labels.js ``markPath``)."""
    from matplotlib.path import Path
    r = size / 2.0
    outline = 2.5 * ratio
    if kind == "peak":
        vertices = np.array([[x, y - r], [x + r, y + r * 0.8], [x - r, y + r * 0.8], [x, y - r]])
        codes = np.array([1, 2, 2, 79], dtype=np.uint8)
    elif kind in ("fort", "ruin", "built_island"):
        vertices = np.array([[x - r, y - r], [x + r, y - r], [x + r, y + r], [x - r, y + r], [x - r, y - r]])
        codes = np.array([1, 2, 2, 2, 79], dtype=np.uint8)
    elif kind in ("capital", "city", "town", "island", "pass"):
        circle = Path.circle((x, y), r)
        vertices, codes = np.asarray(circle.vertices), np.asarray(circle.codes)
    else:
        vertices = np.array([[x, y - r], [x + r, y], [x, y + r], [x - r, y], [x, y - r]])
        codes = np.array([1, 2, 2, 2, 79], dtype=np.uint8)
    hollow = kind in ("pass", "ruin")
    shapes = [Shape(vertices, codes, fill=None, stroke=halo, width=outline)]
    if hollow:
        shapes.append(Shape(vertices, codes, fill=None, stroke=ink, width=1.2 * ratio))
    else:
        shapes.append(Shape(vertices, codes, fill=ink))
    if kind == "capital":
        dot = Path.circle((x, y), r * 0.42)
        shapes.append(Shape(np.asarray(dot.vertices), np.asarray(dot.codes), fill=halo))
    return shapes


def export_labels(placed: Mapping[str, Any], shape: Tuple[int, int], layout: Layout, *,
                  features: bool = True, places: bool = True, satellite: bool = False,
                  keep_out: Sequence[Tuple[float, float, float, float]] = (),
                  origin: Optional[Tuple[float, float]] = None,
                  geographic: bool = False,
                  typography: Optional[Mapping[str, Any]] = None
                  ) -> Tuple[List[Dict[str, Any]], int]:
    """The names shown at the export's label zoom, magnified with the map:
    each with its boxes (export pixels), its glyphs, face and mark. Names
    that would cross the picture's edge or the map furniture are left out.
    ``origin`` (row, column of the labels' frame) is the export's first
    cell when it shows only part of that frame. ``geographic``: the labels
    were placed on the world's own grid and the export is a sheet in a
    projection, so each letter is carried through it (_projected_glyphs).
    Returns the names and the zoom they were set at."""
    from .continent_labels import cell_px, layout as label_layout
    from .labels import text_advances
    zoom, ratio = layout.label_zoom(placed["zooms"], layout.labels_long_px(shape, origin))
    ppc = cell_px(shape[0], shape[1], zoom)
    # The export's first pixel, in the labels' own pixels at this ratio.
    oy, ox = (0.0, 0.0) if origin is None else (origin[0] * layout.scale, origin[1] * layout.scale)
    from .map_name_style import DEFAULT
    typography = typography or DEFAULT
    name_scale = typography["scale"] / 100
    family = {"look": None, "display": "caps", "serif": "serif",
              "italic": "italic", "sans": "sans"}[typography["font"]]
    from .atlas_projections import EXTENTS, fraction_box_on_sheet
    from .presentation import projection_base
    projection = getattr(layout.frame, "projection", None)
    atlas = geographic and isinstance(projection, str) and projection_base(projection) in EXTENTS

    def box_on_sheet(box, pad):
        width, height = layout.frame.w * layout.scale, layout.frame.h * layout.scale
        x0, y0, x1, y1 = box
        return fraction_box_on_sheet(projection_base(projection),
                                     ((x0 - pad) / width, (y0 - pad) / height,
                                      (x1 + pad) / width, (y1 + pad) / height))

    out = []
    for label in placed["labels"]:
        if not (label["min_zoom"] <= zoom <= label["max_zoom"]):
            continue
        is_place = label["kind"] == "place"
        if (is_place and not places) or (not is_place and not features):
            continue
        if name_scale != 1:
            label = {**label, "size": label["size"] * name_scale}
        geometry = label_layout(label, label["variant"], zoom, shape)
        if geometry is None:
            continue
        boxes = [(box[0] * ratio - ox, box[1] * ratio - oy, box[2] * ratio - ox, box[3] * ratio - oy)
                 for box in geometry["boxes"]]
        if any(b[0] < 0 or b[1] < 0 or b[2] > layout.width or b[3] > layout.height for b in boxes):
            continue
        if any(_overlaps(b, k) for b in boxes for k in keep_out):
            continue
        size = float(label["size"]) * ratio
        advances = [a * ratio for a in text_advances(label["text"], label["size"], label["tracking"])]
        glyphs = []
        if "glyphs" in geometry:
            for (gx, gy, angle), ch, advance in zip(geometry["glyphs"], label["text"], advances):
                glyphs.append((ch, gx * ratio - ox, gy * ratio - oy, float(angle), advance))
        elif "line_boxes" in geometry:
            # A long place name on two lines beside its mark, each line in
            # its own box (world/continent_labels.line_boxes).
            for line, line_box in zip(label["lines"], geometry["line_boxes"]):
                x0, y0, _x1, y1 = (v * ratio for v in line_box)
                x0, y0, y1 = x0 - ox, y0 - oy, y1 - oy
                for ch, advance in zip(line, text_advances(line, label["size"], label["tracking"])):
                    glyphs.append((ch, x0 + advance * ratio / 2.0, (y0 + y1) / 2.0, 0.0,
                                   advance * ratio))
                    x0 += advance * ratio
        else:
            x0, y0, _x1, y1 = (v * ratio for v in geometry["text_box"])
            x0, y0, y1 = x0 - ox, y0 - oy, y1 - oy
            x = x0
            for ch, advance in zip(label["text"], advances):
                glyphs.append((ch, x + advance / 2.0, (y0 + y1) / 2.0, 0.0, advance))
                x += advance
            if label["kind"] in ARCHED_KINDS:
                glyphs = arched(glyphs, size)
                if not geographic:
                    boxes = [(x - size * 0.45, y - size * 0.55, x + size * 0.45, y + size * 0.55)
                             for ch, x, y, _angle, _advance in glyphs if not ch.isspace()]
                    if any(b[0] < 0 or b[1] < 0 or b[2] > layout.width or b[3] > layout.height
                           for b in boxes) or any(_overlaps(b, k) for b in boxes for k in keep_out):
                        continue
        if geographic:
            glyphs = _projected_glyphs(glyphs, ppc * ratio, shape, layout, size)
            if glyphs is None:
                continue
            boxes = [(x - size * 0.45, y - size * 0.55, x + size * 0.45, y + size * 0.55)
                     for ch, x, y, _angle, _advance in glyphs if not ch.isspace()]
            if any(b[0] < 0 or b[1] < 0 or b[2] > layout.width or b[3] > layout.height for b in boxes):
                continue
            if any(_overlaps(b, k) for b in boxes for k in keep_out):
                continue
            if atlas and not all(box_on_sheet(box, size * 0.22) for box in boxes):
                continue
        mark = None
        if label.get("mark") and "offset_px" in geometry:
            ar, ac = label["anchor"]
            mark = ((ac + 0.5) * ppc * ratio - ox, (ar + 0.5) * ppc * ratio - oy,
                    float(label.get("mark_px") or 6) * ratio)
            if geographic:
                # A summit's mark, on the peak where the sheet's projection
                # puts it, as its letters are.
                lon = (ac + 0.5) / shape[1] * 360.0 - 180.0
                lat = 90.0 - (ar + 0.5) / shape[0] * 180.0
                at = layout.px(_plane(layout.frame, np.array([lat]), np.array([lon])))[0]
                mark = (float(at[0]), float(at[1]), mark[2])
                if atlas:
                    x, y, radius = mark
                    if not box_on_sheet((x - radius, y - radius, x + radius, y + radius), 1.0):
                        continue
        out.append({"id": label["id"], "kind": label["kind"], "class": label["class"],
                    "text": label["text"], "boxes": boxes, "glyphs": glyphs, "size": size,
                    "face": family or _face(label, satellite), "bold": bool(label.get("bold")),
                    "group": _group(label), "mark": mark, "priority": label["priority"]})
    if name_scale > 1:
        kept = []
        for name in sorted(out, key=lambda row: (-row["priority"], str(row["id"]))):
            if not any(_overlaps(box, other) for row in kept for other in row["boxes"]
                       for box in name["boxes"]):
                kept.append(name)
        out = kept
    return out, zoom


#: Names an atlas arches gently across their water (web/map-names.js ARCHED).
ARCHED_KINDS = ("ocean", "sea")


def arched(glyphs, size: float):
    """A straight name's letters bowed upward, highest at its middle, as the
    World map arches an ocean's name across its water (web/map-names.js
    ``namePath``): the bow is 4% of the name's width, at most 0.6 of its type
    size, so it stays within the room the placement kept round its box.
    Each letter turns with the curve. ``glyphs`` are (ch, x, y, angle,
    advance), y down; angles counter-clockwise in degrees."""
    if len(glyphs) < 3:
        return glyphs
    x0, x1 = glyphs[0][1], glyphs[-1][1]
    span = x1 - x0
    if span <= 0:
        return glyphs
    width = sum(g[4] for g in glyphs)
    bow = min(width * 0.04, size * 0.6)
    out = []
    for ch, x, y, _angle, advance in glyphs:
        t = (x - x0) / span * 2.0 - 1.0
        slope = 4.0 * bow * t / span
        out.append((ch, x, y - bow * (1.0 - t * t), math.degrees(math.atan(-slope)), advance))
    return out


def _projected_glyphs(glyphs, cell_px: float, shape: Tuple[int, int], layout: "Layout",
                      size: float):
    """Letters placed on the world's grid (centres in that grid's pixels at
    ``cell_px`` a cell), carried through the sheet's projection: each centre
    goes to its longitude and latitude and on to the sheet, and each letter
    turns to the line through its neighbours. None where a letter falls off
    the sheet or two neighbours land far apart (a cut of the projection)."""
    height, width = shape
    cols = np.array([g[1] for g in glyphs], dtype=float) / cell_px - 0.5
    rows = np.array([g[2] for g in glyphs], dtype=float) / cell_px - 0.5
    lon = (cols + 0.5) / width * 360.0 - 180.0
    lat = 90.0 - (rows + 0.5) / height * 180.0
    xy = layout.px(_plane(layout.frame, lat, lon))
    if not np.all(np.isfinite(xy)):
        return None
    projection = getattr(layout.frame, "projection", None)
    if isinstance(projection, str):
        # Neighbours on two faces the sheet has parted, however close the
        # gap between them brings their letters.
        from .presentation import seam_breaks
        if seam_breaks(projection, lon, lat).any():
            return None
    for index in range(1, len(glyphs)):
        if np.hypot(*(xy[index] - xy[index - 1])) > size * 3.0 + glyphs[index][4] * 2.0:
            return None
    # Read upright: a name whose letters run leftward (or straight up) on the
    # sheet, as on a butterfly's or the icosahedron's turned lobe, is set
    # again along its line from the other end, its angle in (-90°, 90°].
    head, tail = xy[0], xy[-1]
    if len(glyphs) > 1 and (tail[0] < head[0] or (tail[0] == head[0] and tail[1] < head[1])):
        xy = _relaid(xy[::-1], [g[4] for g in glyphs])
    out = []
    for index, (ch, _x, _y, _angle, advance) in enumerate(glyphs):
        before = xy[max(index - 1, 0)]
        after = xy[min(index + 1, len(glyphs) - 1)]
        angle = math.degrees(math.atan2(-(after[1] - before[1]), after[0] - before[0])) if len(glyphs) > 1 else 0.0
        out.append((ch, float(xy[index][0]), float(xy[index][1]), angle, advance))
    return out


def _relaid(points: np.ndarray, advances: Sequence[float]) -> np.ndarray:
    """Letter centres set in order along a polyline, the run centred on it
    and spaced by the letters' own advances (web/continent-labels.js
    relay)."""
    points = np.asarray(points, dtype=float)
    steps = np.hypot(*np.diff(points, axis=0).T)
    lengths = np.concatenate([[0.0], np.cumsum(steps)])
    total = float(lengths[-1])
    span = sum(advances) - advances[0] / 2.0 - advances[-1] / 2.0
    at = total / 2.0 - span / 2.0
    out = []
    for index, advance in enumerate(advances):
        if index:
            at += (advances[index - 1] + advance) / 2.0
        reach = min(max(at, 0.0), total)
        x = np.interp(reach, lengths, points[:, 0]) if total > 0 else points[0, 0]
        y = np.interp(reach, lengths, points[:, 1]) if total > 0 else points[0, 1]
        out.append((x, y))
    return np.asarray(out, dtype=float)


def _overlaps(a, b, pad: float = 2.0) -> bool:
    return not (a[2] + pad <= b[0] or a[0] - pad >= b[2] or a[3] + pad <= b[1] or a[1] - pad >= b[3])


def _shaped_lines(glyphs: Sequence[tuple]) -> List[tuple]:
    """Each line of a name's glyphs, shaped (world/large_map_draw.shaped)."""
    from .large_map_draw import shaped
    straight = all(abs(g[3]) < 1e-6 for g in glyphs)
    out: List[tuple] = []
    line: List[tuple] = []
    for item in glyphs:
        if straight and line and abs(item[2] - line[-1][2]) > 1e-6:
            out += shaped(line)
            line = []
        line.append(item)
    return out + shaped(line)


def _lettering_items(names: Sequence[Mapping[str, Any]], ratio: float,
                     satellite: bool, style: str = "natural",
                     lettering: Optional[Mapping[str, str]] = None,
                     typography: Optional[Mapping[str, Any]] = None
                     ) -> Tuple[List[Shape], List[Union[Shape, Lettering]]]:
    """Each name's mark and lettering in the look's inks, or in an art
    direction's (``lettering``: its ink, water ink and halo)."""
    marks: List[Shape] = []
    from .map_name_style import DEFAULT, OUTLINE, background_alpha
    typography = typography or DEFAULT
    opacity = background_alpha(typography)
    letters: List[Union[Shape, Lettering]] = []
    look = {**LOOK_LETTERING.get(style, {}), **(lettering or {})}
    halo = rgba(look.get("halo", HALO))
    width = float(look.get("width", 0.28))
    # Lowest priority first, so the most important are drawn on top.
    for name in sorted(names, key=lambda n: (n["priority"], n["id"])):
        if satellite:
            ink = rgba("rgb(244, 240, 230)")
        elif "ink" in look:
            ink = rgba(look.get("water", look["ink"]) if name["group"] == "water" else look["ink"])
        else:
            ink = rgba(INKS[name["group"]])
        mark_halo = rgba("rgba(12, 16, 20, 0.85)") if satellite else halo
        size = name["size"]
        if name["mark"]:
            x, y, across = name["mark"]
            kind = name["class"] if name["kind"] == "place" else name["kind"]
            marks.extend(_mark(kind, x, y, across, ink, mark_halo, ratio))
        if opacity:
            from matplotlib.path import Path
            # Each glyph contributes one step of a plate along its baseline.
            # A compound fill gives their overlaps the same opacity.
            rectangles = []
            for _ch, x, y, _angle, advance in name["glyphs"]:
                left, right = x - advance / 2 - ratio, x + advance / 2 + ratio
                top, bottom = y - size * 0.58 - ratio, y + size * 0.58 + ratio
                rectangles.append(Path(np.array([(left, top), (right, top), (right, bottom),
                                                 (left, bottom), (left, top)]),
                                       [1, 2, 2, 2, 79]))
            if rectangles:
                plate = Path.make_compound_path(*rectangles)
                letters.append(Shape(plate.vertices, plate.codes, fill=mark_halo[:3] + (opacity,)))
        letters.append(Lettering(_shaped_lines(name["glyphs"]), name["face"], size, ink,
                                 halo=mark_halo,
                                 halo_width=max(2.0 * ratio, size * width) * OUTLINE[typography["outline"]],
                                 bold=name["bold"]))
    return marks, letters


# ---------------------------------------------------------------------------
# The map furniture
# ---------------------------------------------------------------------------

def _nice(value: float) -> float:
    """The largest of 1, 2 or 5 times a power of ten not above ``value``."""
    if value <= 0:
        return 0.0
    power = 10 ** math.floor(math.log10(value))
    for step in (5, 2, 1):
        if step * power <= value:
            return step * power
    return power


def _two_figures(value: float) -> float:
    """``value`` rounded to two significant figures."""
    if value <= 0:
        return 0.0
    return round(value, 1 - int(math.floor(math.log10(value))))


def _rect(x0, y0, x1, y1) -> Tuple[np.ndarray, np.ndarray]:
    return (np.array([[x0, y0], [x1, y0], [x1, y1], [x0, y1], [x0, y0]], dtype=float),
            np.array([1, 2, 2, 2, 79], dtype=np.uint8))


def _text_line(text: str, face: str, size: float, x: float, y: float, ink, *,
               anchor: str = "start", tracking_em: float = 0.0) -> Lettering:
    """A straight line of the cartouche, set at its face's own widths;
    ``y`` is the line's middle."""
    from .large_map_draw import glyph, text_pieces
    width = text_width(face, text, size, tracking_em)
    x0 = x if anchor == "start" else x - width / 2.0 if anchor == "middle" else x - width
    glyphs = []
    for ch in text_pieces(text):
        advance = glyph(face, ch)[2] * size
        glyphs.append((ch, x0 + advance / 2.0, y, 0.0, None))
        x0 += advance + tracking_em * size
    return Lettering(glyphs, face, size, ink)


def _scale_bar(x: float, y: float, length_px: float, length: float, unit: str,
               u: float, ink, paper) -> Tuple[List[Shape], List[Lettering]]:
    """A bar of four alternating segments with its ends and middle numbered."""
    shapes: List[Shape] = []
    height = 1.6 * u
    for index in range(4):
        x0 = x + index * length_px / 4
        vertices, codes = _rect(x0, y, x0 + length_px / 4, y + height)
        shapes.append(Shape(vertices, codes, fill=ink if index % 2 == 0 else paper,
                            stroke=ink, width=0.35 * u))
    texts = []
    for fraction in (0.0, 0.5, 1.0):
        value = length * fraction
        label = f"{value:g}" + (f" {unit}" if fraction == 1.0 else "")
        texts.append(_text_line(label, "sans", BAR_TEXT_U * u, x + length_px * fraction,
                                y + height + 2.6 * u, ink, anchor="middle"))
    return shapes, texts


#: The scale bars' numbers, in thousandths of the picture's long side.
BAR_TEXT_U = 3.2


def furniture(layout: Layout, subject: Subject, title: str, subtitle: str, *, world: str,
              code: str = "en", world_detail: bool = False
              ) -> Tuple[List[Shape], List[Lettering], List[Tuple[float, float, float, float]]]:
    """The title cartouche with its scale bars (bottom left) and the north
    arrow (top right); and the boxes they take, kept clear of names. The
    cartouche's own words are in interface language ``code``
    (world/ui_text.py); the title and the world's name are the author's."""
    u = layout.long_px / 1000.0
    ink = rgba("rgb(42, 36, 30)")
    paper = rgba("rgba(250, 247, 238, 0.94)")
    margin = 12.0 * u
    f = layout.frame
    km_per_px = layout.km_per_px()
    sheet = getattr(f, "sheet", None)
    if subject.kind == "world" and sheet is None:
        return _world_furniture(layout, subject, title, subtitle, world=world, code=code)
    # Scale bars: true at the frame's centre (an equal-area plane), and
    # everywhere on a flat world's sheet.
    target = layout.width * 0.16
    km = _nice(target * km_per_px)
    km_px = km / km_per_px
    miles = _nice(km / 1.609344)
    mile_px = miles * 1.609344 / km_per_px
    lat0 = f"{abs(f.lat0):.1f}° {'N' if f.lat0 >= 0 else 'S'}"
    lon0 = f"{abs(f.lon0):.1f}° {'E' if f.lon0 >= 0 else 'W'}"
    ratio = km_per_px * 1000.0 / (0.0254 / 300.0)
    projection = Text("Lambert azimuthal equal-area, centred {lat} {lon} · {cell} km cells · "
                      "1 : {ratio} at 300 dpi", lat=lat0, lon=lon0, cell=Figure(f.cell_km, ".2f"),
                      ratio=Figure(_two_figures(ratio), ",.0f"))
    if sheet is not None and subject.kind == "world":
        # A flat world's whole world is its sheet, as it lies.
        projection = Text("The whole flat sheet, {width} × {height} km, drawn as it lies · "
                          "{cell} km cells · 1 : {ratio} at 300 dpi",
                          width=Figure(sheet.width_km, ",.0f"), height=Figure(sheet.height_km, ",.0f"),
                          cell=Figure(f.cell_km, ".2f"), ratio=Figure(_two_figures(ratio), ",.0f"))
    elif sheet is not None:
        # A flat world's closer map is a window of its sheet: no projection,
        # its middle said in km from the sheet's middle.
        east, north = (float(v) for v in sheet.forward_km(f.lat0, f.lon0))
        projection = Text("A window of the flat sheet, drawn as it lies, its middle {east} km east "
                          "and {north} km north of the sheet's middle · {cell} km cells · "
                          "1 : {ratio} at 300 dpi", east=Figure(east, ",.0f"),
                          north=Figure(north, ",.0f"), cell=Figure(f.cell_km, ".2f"),
                          ratio=Figure(_two_figures(ratio), ",.0f"))
    disc = getattr(subject, "disc", None)
    if disc is not None:
        # A disc is drawn flat as it is: no globe's degrees, and no north.
        projection = Text("A disc {size} km across, drawn flat from its hub · {cell} km cells · "
                          "1 : {ratio} at 300 dpi", size=Figure(float(disc['diameter_km']), ",.0f"),
                          cell=Figure(f.cell_km, ".2f"), ratio=Figure(_two_figures(ratio), ",.0f"))
    units = {"km": say(Text("km"), code), "miles": say(Text("miles"), code)}
    lines = [
        (title, "caps", 13.0 * u, 0.12),
        (subtitle, "sans", 4.6 * u, 0.0),
        (f"{world}", "sans", 3.6 * u, 0.0),
        (say(projection, code), "sans", 3.0 * u, 0.0),
    ]
    if world_detail:
        # A view whose field is the world's, resampled (the viewer's badge,
        # world/continent_catalog.py DETAIL): the sheet says so too.
        lines.insert(2, (say(Text("Drawn at world detail"), code), "sans", 3.6 * u, 0.0))
    widths = [text_width(face, text, size, track) for text, face, size, track in lines]
    last = text_width("sans", f"{km:g} {units['km']}", BAR_TEXT_U * u)
    inner = max(max(widths), km_px + last / 2.0 + 4.0 * u)
    pad = 6.0 * u
    heights = [size * 1.45 for _t, _f, size, _k in lines]
    bars = 2 * (1.6 * u + 6.4 * u)
    box_w = inner + 2 * pad
    box_h = sum(heights) + bars + 3 * pad
    x0 = margin
    y1 = layout.height - margin
    y0 = y1 - box_h
    vertices, codes = _rect(x0, y0, x0 + box_w, y1)
    shapes = [Shape(vertices, codes, fill=paper, stroke=ink, width=0.6 * u)]
    inset, inset_codes = _rect(x0 + 1.6 * u, y0 + 1.6 * u, x0 + box_w - 1.6 * u, y1 - 1.6 * u)
    shapes.append(Shape(inset, inset_codes, stroke=ink, width=0.25 * u))
    texts = []
    y = y0 + pad
    for (text, face, size, track), height in zip(lines, heights):
        y += height / 2.0
        texts.append(_text_line(text, face, size, x0 + pad, y, ink, tracking_em=track))
        y += height / 2.0
    y += pad
    for length, unit, px in ((km, "km", km_px), (miles, "miles", mile_px)):
        bar_shapes, bar_texts = _scale_bar(x0 + pad + 2 * u, y, px, length, units[unit], u, ink, paper)
        shapes.extend(bar_shapes)
        texts.extend(bar_texts)
        y += 1.6 * u + 6.4 * u
    boxes = [(x0, y0, x0 + box_w, y1)]
    if disc is not None:
        return shapes, texts, boxes
    # The north arrow, pointing to the pole from where it stands.
    size = 22.0 * u
    cx, cy = layout.width - margin - size * 0.5, margin + size * 0.75
    cell_x = cx / layout.scale - 0.5
    cell_y = cy / layout.scale - 0.5
    lat, lon = f.inverse_km(f.x_min_km + (cell_x + 0.5) * f.cell_km,
                            f.y_max_km - (cell_y + 0.5) * f.cell_km)
    angle = 0.0
    if np.isfinite(lat) and np.isfinite(lon):
        here = layout.px(_plane(f, float(lat), float(lon)))
        north = layout.px(_plane(f, min(float(lat) + 0.05, 89.999), float(lon)))
        dx, dy = north[0] - here[0], north[1] - here[1]
        if math.hypot(dx, dy) > 0:
            angle = math.degrees(math.atan2(dx, -dy))
    turn = math.radians(angle)

    def at(px_, py_):
        return (cx + px_ * math.cos(turn) - py_ * math.sin(turn),
                cy + px_ * math.sin(turn) + py_ * math.cos(turn))

    half = size / 2.0
    tip, tail, left, right = at(0, -half), at(0, half * 0.55), at(-half * 0.32, half * 0.75), at(half * 0.32, half * 0.75)
    dark = np.array([tip, tail, left, tip], dtype=float)
    light = np.array([tip, right, tail, tip], dtype=float)
    shape_codes = np.array([1, 2, 2, 79], dtype=np.uint8)
    shapes.append(Shape(light, shape_codes, fill=paper, stroke=ink, width=0.5 * u))
    shapes.append(Shape(dark, shape_codes, fill=ink, stroke=ink, width=0.5 * u))
    nx, ny = at(0, -half - 5.0 * u)
    texts.append(_text_line("N", "caps", 7.0 * u, nx, ny, ink, anchor="middle"))
    boxes.append((cx - half - 8 * u, cy - half - 10 * u, cx + half + 8 * u, cy + half + 4 * u))
    return shapes, texts, boxes


def _world_furniture(layout: Layout, subject: Subject, title: str, subtitle: str, *,
                     world: str, code: str
                     ) -> Tuple[List[Shape], List[Lettering], List[Tuple[float, float, float, float]]]:
    """The whole world's cartouche: its title and projection, bottom left.
    A world sheet has no one scale and, cut into faces, no one north, so
    it carries neither a scale bar nor a north arrow."""
    u = layout.long_px / 1000.0
    ink = rgba("rgb(42, 36, 30)")
    paper = rgba("rgba(250, 247, 238, 0.94)")
    margin = 12.0 * u
    meridian = float(getattr(subject, "central_meridian", 0.0) or 0.0)
    if getattr(subject, "turned", False):
        projection = Text("{projection}, turned for the fewest cuts · the whole world",
                          projection=say(Text(subject.projection_name), code))
    elif meridian:
        projection = Text("{projection}, centred on {longitude} · the whole world",
                          projection=say(Text(subject.projection_name), code),
                          longitude=f"{abs(meridian):g}°{'E' if meridian > 0 else 'W'}")
    else:
        projection = Text("{projection} · the whole world",
                          projection=say(Text(subject.projection_name), code))
    lines = [(title, "caps", 13.0 * u, 0.12), (subtitle, "sans", 4.6 * u, 0.0),
             (f"{world}", "sans", 3.6 * u, 0.0), (say(projection, code), "sans", 3.0 * u, 0.0)]
    widths = [text_width(face, text, size, track) for text, face, size, track in lines]
    pad = 6.0 * u
    heights = [size * 1.45 for _t, _f, size, _k in lines]
    box_w = max(widths) + 2 * pad
    box_h = sum(heights) + 2 * pad
    x0 = margin
    y1 = layout.height - margin
    y0 = y1 - box_h
    vertices, codes = _rect(x0, y0, x0 + box_w, y1)
    shapes = [Shape(vertices, codes, fill=paper, stroke=ink, width=0.6 * u)]
    inset, inset_codes = _rect(x0 + 1.6 * u, y0 + 1.6 * u, x0 + box_w - 1.6 * u, y1 - 1.6 * u)
    shapes.append(Shape(inset, inset_codes, stroke=ink, width=0.25 * u))
    texts = []
    y = y0 + pad
    for (text, face, size, track), height in zip(lines, heights):
        y += height / 2.0
        texts.append(_text_line(text, face, size, x0 + pad, y, ink, tracking_em=track))
        y += height / 2.0
    return shapes, texts, [(x0, y0, x0 + box_w, y1)]


# ---------------------------------------------------------------------------
# The scene
# ---------------------------------------------------------------------------

def _world_detail(subject: Subject, request: Mapping[str, Any], view: Mapping[str, Any]) -> bool:
    """Whether the view is drawn at world detail on this map: by the
    classification, or because a fine view fell back to the world's."""
    if view.get("detail") == "world":
        return True
    if request["view"] in cv.VIEWS or view.get("detail") is None:
        return False
    from .continent_catalog import bundle
    try:
        made = bundle(subject.catalogue_target(), request["view"], variant=subject.variant,
                      season=request.get("season"))
    except (KeyError, ValueError, OSError):
        return False
    return made.get("detail") == "world"


def build_scene(subject: Subject, layout: Layout, request: Mapping[str, Any], *,
                stop: Callable[[], bool] = lambda: False,
                progress: Callable[[float, str], None] = lambda *_a: None
                ) -> Tuple[Scene, Dict[str, Any]]:
    """Everything drawn over the raster, in export pixels, and an account
    of it (counts, the label zoom, the symbol level)."""
    layers = set(request["layers"])
    k = layout.text_scale
    scene = Scene(layout.width, layout.height)
    # An art direction's inks for the lines and names (world/closer_sheet.py).
    from .closer_sheet import direction_inks
    inks = direction_inks((request.get("sheet") or {}).get("art_direction"))
    info: Dict[str, Any] = {}
    satellite = subject.map_style == "satellite"
    keep_out: List[Tuple[float, float, float, float]] = []
    furniture_items: Tuple[List[Shape], List[Lettering]] = ([], [])
    if "furniture" in layers:
        view = next((row for row in subject.views() if row["id"] == request["view"]), {})
        title = request.get("title") or subject.name
        subtitle = request.get("subtitle") or view.get("title") or request["view"]
        if request.get("season"):
            subtitle += f" · {request['season']}"
        shapes, texts, keep_out = furniture(layout, subject, title, subtitle,
                                            world=(getattr(subject, "world_title", None)
                                                   or _world_name(subject.world_dir)),
                                            code=request.get("language") or "en",
                                            world_detail=_world_detail(subject, request, view))
        furniture_items = (shapes, texts)
    if "graticule" in layers and hasattr(subject, "graticule"):
        # The whole world's parallels and meridians, cut at the seams.
        scene.add("graticule", [Line(part, rgba(GRATICULE_INK), 0.9 * k)
                                for line in subject.graticule()
                                for part in _split_finite(layout.px(line))])
        # The lines marked on the World map's grid, in their own inks and
        # named where they start.
        marked, names = [], []
        for pieces, ink, name in getattr(subject, "marked_lines", lambda: [])():
            parts = [part for line in pieces for part in _split_finite(layout.px(line))]
            marked += [Line(part, rgba(ink, 0.9), 1.6 * k) for part in parts]
            if name and parts:
                letter = _text_line(name, "sans", 9.0 * k, parts[0][0][0] + 4 * k,
                                    parts[0][0][1] - 7 * k, rgba(ink))
                letter.halo, letter.halo_width = rgba(HALO), 2.0 * k
                names.append(letter)
        if marked:
            scene.add("graticule-marked", marked)
        if names:
            scene.add("graticule-labels", names)
    elif "graticule" in layers:
        disc = getattr(subject, "disc", None)
        lines, labels = (disc_graticule(layout, disc) if disc is not None
                         else graticule(layout, request.get("graticule_step")))
        ink = rgba(GRATICULE_INK)
        scene.add("graticule", [Line(line, ink, 0.9 * k) for line in lines])
        # The lines marked on the world's grid, as the viewer draws them,
        # named where they enter the picture; a disc's would be its hidden
        # globe's.
        marked, names = [], []
        for pieces, mark_ink, name in ([] if disc is not None
                                       else frame_marked_lines(subject, layout)):
            marked += [Line(part, rgba(mark_ink, 0.9), 1.6 * k) for part in pieces]
            inside = [point for part in pieces for point in part
                      if 0 <= point[0] <= layout.width and 0 <= point[1] <= layout.height]
            if name and inside:
                letter = _text_line(name, "sans", 9.0 * k, inside[0][0] + 4 * k, inside[0][1] - 7 * k,
                                    rgba(mark_ink))
                letter.halo, letter.halo_width = rgba(HALO), 2.0 * k
                names.append(letter)
        if marked:
            scene.add("graticule-marked", marked)
        if names:
            scene.add("graticule-marked-labels", names)
        size = 9.0 * k
        letters = []
        for text, x, y, kind in labels:
            if kind == "lat":
                letters.append(_text_line(text, "sans", size, x + 4 * k, y - size * 0.7, ink))
            else:
                letters.append(_text_line(text, "sans", size, x, y - size * 0.9, ink, anchor="middle"))
        for letter in letters:
            letter.halo, letter.halo_width = rgba(HALO), 2.0 * k
        scene.add("graticule-labels", letters)
    if "rivers" in layers:
        progress(0.01, Text("Drawing the rivers…"))
        ink = rgba(inks.get("river", RIVER_INK))
        rivers = []
        # The rivers this picture's scale calls for (world/river_display.py).
        for points, weight in subject.rivers(layout.frame.cell_km / layout.scale):
            for part in _split_finite(layout.px(points)):
                rivers.append(Line(_chaikin(part), ink, weight * k * 1.1))
        scene.add("rivers", rivers)
    if "coast" in layers:
        progress(0.02, Text("Tracing the coast…"))
        ink = rgba(inks.get("coast", COAST_INK))
        scene.add("coast", [Line(line, ink, 1.1 * k) for line in coast_lines(subject, layout, stop)])
    if "borders" in layers:
        ink = rgba(inks.get("border", BORDER_INK))
        borders = []
        # Counties under states under realms, each as its viewer draws it.
        for points, level in subject.division_borders():
            width, dash = DIVISION_STYLES.get(level, DIVISION_STYLES["realm"])
            for part in _split_finite(layout.px(points)):
                borders.append(Line(_chaikin(part, 3), ink, width * k,
                                    dash=(dash[0] * k, dash[1] * k)))
        scene.add("borders", borders)
    if "places" in layers:
        # A region's roads and a continent's routes, under the names, as
        # their viewer draws them.
        roads = []
        for points, rank in subject.roads():
            width, dash = ROAD_STYLES.get(rank, ROAD_STYLES["track"])
            ink = rgba(ROUTE_INKS.get(rank, inks.get("road", ROAD_INK)))
            for part in _split_finite(layout.px(points)):
                roads.append(Line(part, ink, width * k,
                                  dash=None if dash is None else (dash[0] * k, dash[1] * k)))
        if roads:
            scene.add("roads", roads)
    if "symbols" in layers:
        progress(0.04, Text("Placing the map symbols…"))
        scene.add("symbols", _symbols(subject, layout, scene, stop))
    if "labels" in layers or "places" in layers:
        progress(0.08, Text("Placing the names…"))
        subject.peak_heights = request.get("peak_heights")
        placed = subject.labels()
        if placed is not None:
            from .map_name_style import read as read_names
            from .presentation import load_presentation
            typography = read_names(load_presentation(subject.world_dir))
            origin = placed.get("origin")
            names, zoom = export_labels(placed["placed"], placed["shape"], layout,
                                        features="labels" in layers, places="places" in layers,
                                        satellite=satellite, keep_out=keep_out, origin=origin,
                                        geographic=bool(placed.get("geographic")), typography=typography)
            shown = getattr(subject, "shown_names", None)
            names = names if shown is None else shown(names, layout)
            _zoom, ratio = layout.label_zoom(placed["placed"]["zooms"],
                                             layout.labels_long_px(placed["shape"], origin))
            marks, letters = _lettering_items(names, ratio, satellite, subject.map_style,
                                              inks.get("lettering"), typography)
            scene.add("place-marks", marks)
            scene.add("names", letters)
            info.update({"label_zoom": zoom, "label_ratio": round(ratio, 4), "names": len(names)})
    if "pins" in layers:
        # Over the names, as the World map draws its pins over its lettering.
        marks, letters = story_pins(subject, layout, names="labels" in layers)
        if marks:
            scene.add("pins", marks)
            scene.add("pin-names", letters)
            info["pins"] = sum(isinstance(mark, Shape) for mark in marks)
    if furniture_items[0] or furniture_items[1]:
        scene.add("furniture", furniture_items[0])
        scene.add("furniture-text", furniture_items[1])
    info["counts"] = scene.count()
    return scene, info


# ---------------------------------------------------------------------------
# The estimate
# ---------------------------------------------------------------------------

def estimate(layout: Layout, fmt: str, room: Mapping[str, int], *, fields_bytes: int = 0,
             kind: str = "continent") -> Dict[str, Any]:
    """Time, disk and memory of an export on this machine, and whether it
    fits (``fits``, else ``refusal``). ``kind`` is the subject's: a region's
    time does not grow with its frame's cells."""
    from .generation_performance import RESERVE_BYTES
    from .region_maps import _gb
    megapixels = layout.pixels / 1e6
    if kind == "region":
        seconds = SECONDS_FIXED + megapixels * REGION_SECONDS_PER_MEGAPIXEL[fmt]
    else:
        cells = layout.frame.w * layout.frame.h
        seconds = SECONDS_FIXED + cells * SECONDS_PER_CELL + megapixels * SECONDS_PER_MEGAPIXEL[fmt]
    per_pixel = BYTES_PER_PIXEL_AT_ONE * max(layout.scale, 1.0) ** -BYTES_FALL
    disk = int(layout.pixels * per_pixel * FORMAT_BYTES[fmt] * 1.1)
    band = layout.width * TILE_PX * (3 + 4 + 4)
    peak = int(band + TILE_WORK_BYTES + fields_bytes)
    free = int(room.get("disk_free_bytes") or 0)
    available = int(room.get("memory_available_bytes") or 0)
    refusal = None
    if free and disk + DISK_RESERVE_BYTES > free:
        refusal = {"reason": "disk", "needed_bytes": disk + DISK_RESERVE_BYTES, "free_bytes": free,
                   "message": (f"This map needs about {_gb(disk)} on disk, and {_gb(free)} is "
                               f"free with {_gb(DISK_RESERVE_BYTES)} to keep spare. Choose a "
                               "smaller size, or free some space.")}
    elif available and peak + RESERVE_BYTES > available:
        refusal = {"reason": "memory", "needed_bytes": peak + RESERVE_BYTES, "free_bytes": available,
                   "message": (f"Drawing this map needs about {_gb(peak)} of memory and "
                               f"{_gb(available)} is free now. Close other apps and try again.")}
    return {"seconds": round(seconds, 1), "disk_bytes": disk, "peak_bytes": peak,
            "band_bytes": int(band), "fits": refusal is None, "refusal": refusal,
            "estimated": True}


def _fields_bytes(subject: Subject, names: Sequence[str]) -> int:
    """Memory the subject's fields take while drawing: a continent keeps its
    whole frame of each field, its names and the symbols' pooled fields; a
    region reads a chunk of tiles at a time, and its rivers and symbols from
    a coarser step."""
    if subject.kind == "continent":
        return int(subject.frame.w * subject.frame.h * CONTINENT_BYTES_PER_CELL)
    if subject.kind == "world":
        return subject.fields_bytes(names)
    step = subject._vector_step().frame
    return int(TILE_PX * CHUNK_PX * 4 * (len(names) + 4) * 4 + step.w * step.h * 100)


def detail(world_dir: str, subject: Subject, long_px: int) -> Dict[str, Any]:
    """What the map holds against the size asked: its finest cells along
    its longer side (``native_px``, a pixel a cell), whether ``long_px`` is
    above that (the picture is the map enlarged), and for a region, the
    finer detail level that would fill it (``fills``), if any."""
    frame = subject.frame
    native = int(max(frame.w, frame.h))
    out = {"native_px": native, "cell_km": round(float(frame.cell_km), 6),
           "enlarged": int(long_px) > native, "times": round(int(long_px) / max(native, 1), 2),
           "fills": None, "finer": None}
    if subject.kind == "world":
        # Frame units depend on the projection. The saved world grid does not.
        out["grid_km"] = round((subject.sheet.width_km if subject.sheet is not None
                                else 2 * math.pi * subject.radius_km) / subject.grid[1], 6)
    if isinstance(subject, ContinentSubject):
        # A continent's finer detail is drawn where it is built: its finest
        # level's cells along the same side.
        state = cv._detail(subject.world_dir, subject.number)
        if state:
            row = state["levels"][-1]
            finer = int(native * row["per"])
            out["finer"] = {"level": row["level"], "native_px": finer,
                            "cell_km": round(float(row["step"].frame.cell_km), 6),
                            "enlarged": int(long_px) > finer}
    if out["enlarged"] and isinstance(subject, RegionSubject):
        from . import region_maps as rm
        for level in rm.LEVEL_ORDER[rm.LEVEL_ORDER.index(subject.level) + 1:]:
            finest = rm.plan_level(subject.world_dir, subject.spec, level)["steps"][-1].frame
            if max(finest.w, finest.h) >= int(long_px):
                out["fills"] = {"level": level, "cell_km": round(float(finest.cell_km), 6),
                                "native_px": int(max(finest.w, finest.h))}
                break
    return out


def plan(world_dir: str, body: Mapping[str, Any], room: Optional[Mapping[str, int]] = None
         ) -> Dict[str, Any]:
    """What an export request will make, and its estimate."""
    from .region_maps import machine_room
    request = clean_request(body)
    subject = subject_for(world_dir, request["subject"])
    names = view_fields(subject, request["view"], request["season"])
    if request["season"] and not any(row["id"] == request["view"] and row.get("seasonal")
                                     for row in subject.views()):
        raise LargeMapError("This view has no seasons")
    layout = Layout(subject.frame, request["long_px"], request["text_scale"])
    room = room if room is not None else machine_room(_export_root(world_dir))
    from .generation_performance import RESERVE_BYTES
    from .job_costs import cost
    from .ui_text import Text

    fields_bytes = _fields_bytes(subject, names)

    def estimate_at(size):
        return estimate(Layout(subject.frame, size, request["text_scale"]), request["format"],
                        room, fields_bytes=fields_bytes, kind=subject.kind)

    estimated = estimate_at(request["long_px"])
    smaller = ((Text("Choose a long edge of {size} px.", size=size), estimate_at(size)["peak_bytes"])
               for size in (8192, 4096, 2048, MIN_LONG_PX) if size < request["long_px"])
    forecast = cost(estimated["peak_bytes"], estimated["seconds"],
                    room=(room.get("memory_available_bytes", 0), room.get("memory_total_bytes", 0)),
                    reserve=RESERVE_BYTES, smaller=smaller,
                    fallback=Text("Choose a smaller size or free some memory."))
    if forecast["fits"] is False and (estimated["refusal"] or {}).get("reason") != "disk":
        estimated.update(fits=False, refusal={"reason": "memory",
                         "needed_bytes": estimated["peak_bytes"] + RESERVE_BYTES,
                         "free_bytes": forecast["available_bytes"], "message": forecast["error"]})
    out = {"request": request, "subject": subject.describe(), "views": subject.views(),
            "detail": detail(world_dir, subject, request["long_px"]),
            "seasons": list(cv.SEASONS), "sizes": SIZES,
            "layers": list(getattr(subject, "LAYERS", LAYERS)),
            "formats": list(FORMATS), "text_scales": list(TEXT_SCALES),
            "width": layout.width, "height": layout.height,
            "km_per_px": round(layout.km_per_px(), 6), "tiles": layout.tiles(),
            "bands": len(layout.bands()),
            "estimate": estimated, "cost": forecast}
    if subject.kind == "world":
        from .relief_detail import shows
        from .world_large_map import projections
        out["detail"]["fine_relief"] = request["view"] == "relief" and shows(layout.scale)
        out["projections"] = projections()
        if getattr(subject, "sheet", None) is not None:
            # A flat world's sheet has no projection to choose.
            out["projections"] = [{"id": "equirectangular", "label": subject.projection_name}]
    return out


# ---------------------------------------------------------------------------
# Exporting
# ---------------------------------------------------------------------------

def _export_root(world_dir: str) -> str:
    return os.path.join(world_dir, EXPORT_DIR)


def export_dir(world_dir: str, export_id: str) -> str:
    if not re.fullmatch(r"lm_[0-9a-f]{16}", str(export_id or "")):
        raise LargeMapError("An export is named by its id")
    return os.path.join(_export_root(world_dir), export_id)


def new_export_id() -> str:
    return "lm_" + uuid.uuid4().hex[:16]


def download_title(world_dir: str, subject: Subject, request: Mapping[str, Any]) -> str:
    """The name a finished export is saved under, before its extension:
    the world's, then the map's (once, when the map is the world itself, as
    a disc's is), its view and size. Render Studio's round sheet of a disc
    says so, so it is not saved over a plain large map of the same size."""
    from .world_ids import export_stem, world_slug
    view = next((row["title"] for row in subject.views() if row["id"] == request["view"]),
                request["view"])
    season = f" {request['season']}" if request.get("season") else ""
    stem = export_stem(world_dir)
    named = subject.name if world_slug(subject.name) == stem else f"{stem} - {subject.name}"
    sheet = " round sheet" if request.get("round") else ""
    # A two-sided disc's face is said, so the front and back are saved apart.
    disc = getattr(subject, "disc", None)
    face = f" {disc['face']}" if isinstance(disc, Mapping) and disc.get("face") else ""
    return f"{named}{face} - {view}{season}{sheet} {request['long_px']} px"


#: What an export's veil never covers: the subject has already left out every
#: name that must not be read (``Subject.shown_names``).
OVER_VEIL = ("place-marks", "names", "furniture", "furniture-text")


def export(world_dir: str, request: Mapping[str, Any], target: str, *,
           progress: Callable[[float, str], None] = lambda *_a: None,
           stop: Callable[[], bool] = lambda: False,
           subject: Optional[Subject] = None,
           decorate: Optional[Callable[[Scene, Layout], None]] = None,
           veil: Optional[Callable[[np.ndarray, int, Layout], None]] = None) -> Dict[str, Any]:
    """Draw ``request`` (as :func:`clean_request` writes it) into ``target``:
    band by band, tile by tile. Returns what was drawn and what it took.
    ``subject`` draws a subject made elsewhere (an atlas plate's part of a
    region); ``decorate`` adds to the scene before it is drawn; ``veil``
    covers part of each finished band of a PNG in place, under the names and
    the cartouche (a players' plate, world/region_book.py)."""
    from .large_map_draw import draw_band, pdf_content, svg_content
    from .large_map_writers import BandedPNG, TiledPDF, TiledSVG
    started = time.time()
    subject = subject or subject_for(world_dir, request["subject"])
    if request.get("variant") or request.get("choices"):
        from .continent_catalog import choices_from_record
        subject.choose(request.get("variant"), choices_from_record(request.get("choices")))
    from . import closer_sheet
    sheet = request.get("sheet") or {}
    if request.get("style"):
        subject.map_style = request["style"]
    elif closer_sheet.direction_look(sheet.get("art_direction")):
        subject.map_style = closer_sheet.direction_look(sheet["art_direction"])
    layout = Layout(subject.frame, request["long_px"], request["text_scale"])
    names = view_fields(subject, request["view"], request["season"])
    scene, info = build_scene(subject, layout, request, stop=stop, progress=progress)
    # The sheet's painting, over its ground, lines and names, as the editor
    # lays it over the preview (web/closer-sheet.js).
    painter = closer_sheet.Painter(sheet, layout.width, layout.height,
                                   closer_sheet.sheet_ratio(subject.frame), subject.map_style)
    if decorate is not None:
        decorate(scene, layout)
    over = None
    if veil is not None:
        if request["format"] != "png":
            raise ValueError("Only a PNG can be veiled")
        over = Scene(scene.width, scene.height, symbols=scene.symbols,
                     layers=[row for row in scene.layers if row[0] in OVER_VEIL])
        scene = Scene(scene.width, scene.height, symbols=scene.symbols,
                      layers=[row for row in scene.layers if row[0] not in OVER_VEIL])
    scene_seconds = time.time() - started
    fmt = request["format"]
    title = request.get("title") or subject.name
    bands = layout.bands()
    temporary = target + ".partial"
    try:
        with open(temporary, "wb") as stream:
            if fmt == "png":
                writer: Any = BandedPNG(stream, layout.width, layout.height,
                                        text={"Title": title, "Software": "CartoVox"})
            elif fmt == "pdf":
                writer = TiledPDF(stream, layout.width, layout.height, title=title)
            else:
                writer = TiledSVG(stream, layout.width, layout.height, title=title)
            for index, (y0, rows_px) in enumerate(bands):
                if stop():
                    raise LargeMapStopped("Stopped")
                band = np.empty((rows_px, layout.width, 3), dtype=np.uint8) if fmt == "png" else None
                for x0, tile in raster_tiles(subject, layout, request["view"], request["season"],
                                             y0, rows_px, names):
                    if request.get("round"):
                        tile = round_sheet(subject, layout, y0, x0, tile)
                    if band is not None:
                        band[:, x0:x0 + tile.shape[1]] = tile
                    else:
                        writer.image(x0, y0, painter.paint(tile, x0, y0))
                if band is not None:
                    draw_band(scene, band, y0)
                    if over is not None:
                        veil(band, y0, layout)
                        draw_band(over, band, y0)
                    writer.write(painter.paint(band, 0, y0))
                progress(0.1 + 0.85 * (index + 1) / len(bands),
                         Text("Drawing band {number} of {total}…", number=index + 1, total=len(bands)))
            if fmt == "pdf":
                pdf_content(scene, writer)
            elif fmt == "svg":
                for piece in svg_content(scene):
                    writer.write(piece)
            writer.close()
        replace_file(temporary, target)
    finally:
        if os.path.exists(temporary):
            os.remove(temporary)
    return {"width": layout.width, "height": layout.height, "format": fmt,
            "bytes": os.path.getsize(target), "seconds": round(time.time() - started, 1),
            "scene_seconds": round(scene_seconds, 1), "tiles": layout.tiles(),
            "bands": len(bands), **info}


def _prune(world_dir: str, keep: str) -> None:
    """Keep the newest :data:`KEEP` finished exports (and ``keep``)."""
    root = _export_root(world_dir)
    if not os.path.isdir(root):
        return
    rows = []
    for name in os.listdir(root):
        path = os.path.join(root, name)
        if re.fullmatch(r"lm_[0-9a-f]{16}", name) and os.path.isdir(path) and name != keep:
            rows.append((os.path.getmtime(path), path))
    rows.sort(reverse=True)
    for _mtime, path in rows[KEEP - 1:]:
        shutil.rmtree(path, ignore_errors=True)


def file_record(world_id: str, meta: Mapping[str, Any]) -> Dict[str, Any]:
    """A finished export as the job's outputs and the Large map panel name
    it: its id, the name it downloads under, its address and its size."""
    from urllib.parse import quote
    return {"id": meta["id"], "name": meta["download_name"],
            "url": f"/api/worlds/{quote(world_id)}/large-map/download?id={meta['id']}",
            **{k: meta["result"][k] for k in ("width", "height", "format", "bytes", "seconds")}}


def latest_file(world_dir: str, world_id: str, subject: Mapping[str, Any]) -> Optional[Dict[str, Any]]:
    """The newest finished export of ``subject`` still kept, or None: the
    Large map panel offers it again when it opens, however long ago the
    export ran (web/large-map-export.js). The whole world's is its newest
    in any projection."""
    from .manifest import read_json
    wanted = clean_request({"subject": subject})["subject"]
    root = _export_root(world_dir)
    if not os.path.isdir(root):
        return None
    rows = []
    for name in os.listdir(root):
        path = os.path.join(root, name)
        if re.fullmatch(r"lm_[0-9a-f]{16}", name) and os.path.isdir(path):
            rows.append((os.path.getmtime(path), path))
    for mtime, path in sorted(rows, reverse=True):
        meta = read_json(os.path.join(path, "export.json"), None)
        if not isinstance(meta, Mapping) or not os.path.isfile(os.path.join(path, str(meta.get("file")))):
            continue
        made = (meta.get("request") or {}).get("subject") or {}
        same = made.get("kind") == "world" if wanted["kind"] == "world" else made == wanted
        if same:
            return {**file_record(world_id, meta), "finished_at": round(mtime)}
    return None


def finished_file(world_dir: str, export_id: str) -> Tuple[str, str]:
    """The finished file of an export and the name it downloads under."""
    from .manifest import read_json
    folder = export_dir(world_dir, export_id)
    meta = read_json(os.path.join(folder, "export.json"), None)
    if not meta:
        raise FileNotFoundError("This large map is not available. Export it again.")
    path = os.path.join(folder, meta["file"])
    if not os.path.isfile(path):
        raise FileNotFoundError("This large map is not available. Export it again.")
    return path, meta["download_name"]


def run_export(world_dir: str, request: Mapping[str, Any], export_id: str, *,
               progress: Callable[[float, str], None] = lambda *_a: None,
               stop: Callable[[], bool] = lambda: False) -> Dict[str, Any]:
    """Export into the world's export cache under ``export_id``."""
    from .download_names import download_name
    from .manifest import atomic_write_json
    folder = export_dir(world_dir, export_id)
    os.makedirs(folder, exist_ok=True)
    try:
        subject = subject_for(world_dir, request["subject"])
        fmt = request["format"]
        name = download_name(download_title(world_dir, subject, request), FORMATS[fmt])
        target = os.path.join(folder, f"large-map.{fmt}")
        result = export(world_dir, request, target, progress=progress, stop=stop)
    except BaseException:
        shutil.rmtree(folder, ignore_errors=True)
        raise
    meta = {"id": export_id, "file": os.path.basename(target), "download_name": name,
            "content_type": FORMATS[fmt], "request": dict(request), "result": result}
    atomic_write_json(os.path.join(folder, "export.json"), meta)
    _prune(world_dir, export_id)
    return meta


#: Render Studio's live preview of a closer map's sheet, on its long side.
PREVIEW_PX = 1024


def preview(world_dir: str, body: Mapping[str, Any]) -> bytes:
    """Render Studio's live preview of a continent, region or disc sheet
    (web/large-map-export.js): the export ``body`` asks for, drawn as a PNG
    :data:`PREVIEW_PX` pixels on its long side, its names, symbols and lines
    shrunk with the picture, so it is the render in small. Nothing is
    written but a scratch file, removed before this returns."""
    import tempfile
    request = clean_request(body)
    shrink = PREVIEW_PX / float(request["long_px"])
    small = {**request, "long_px": PREVIEW_PX, "format": "png",
             "text_scale": request["text_scale"] * shrink}
    with tempfile.TemporaryDirectory(prefix="cartovox-sheet-preview-") as scratch:
        target = os.path.join(scratch, "preview.png")
        export(world_dir, small, target)
        with open(target, "rb") as handle:
            return handle.read()


def run_job(handle, world_dir: str, world_id: str, request: Mapping[str, Any], export_id: str) -> None:
    """The background job behind ``POST …/large-map/export``."""
    from .jobs import GenerationCancelled
    try:
        meta = run_export(world_dir, request, export_id, progress=handle.progress,
                          stop=handle.stop_requested)
    except (GenerationCancelled, LargeMapStopped) as exc:
        handle.cancelled(exc, Text("Large map stopped"), "[large map] stopped; nothing was kept")
        return
    except Exception as exc:
        handle.fail(exc, Text("The large map failed: {error}", error=str(exc)))
        return
    handle.complete(Text("The large map is ready to download"),
                    outputs={"large_map": file_record(world_id, meta)})
