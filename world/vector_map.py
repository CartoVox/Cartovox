"""The world as a layered vector map an artist can open and restyle.

A raster sheet is finished art; this is the drawing underneath it. One
document is built once from the saved world -- ocean, land, water, realms,
routes, places and their names -- in the projection and turn the author is
looking at, and written either as SVG (layers an editor recognises: Inkscape
through its own layer attributes, Illustrator and Affinity through named
top-level groups) or as a vector PDF whose text stays selectable.

Everything is traced from the saved fields in longitude and latitude and only
then projected, so a coastline is a smooth path in Robinson rather than a
warped picture of one. The order of work for every line and shape:

1. trace in degrees (marching squares between cell centres, the grid padded
   so shapes meet the date line instead of stopping half a cell short);
2. cut at the sheet's own seam (the date line moved by the turn) and, for the
   double disk, at the equator, and for Mercator at its latitude limit;
3. densify long straight runs, so a meridian edge bends with the projection;
4. project, and simplify in the sheet's own units so the file stays editable.

The butterfly projections are cut into eight faces that a path cannot cross
without being rebuilt face by face. Rather than fake that, a butterfly world
is drawn equirectangular and the file says so in its description.
"""
from __future__ import annotations

import io
import math
import os
import tempfile
from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple
from xml.sax.saxutils import escape, quoteattr

import numpy as np

from .presentation import (BUTTERFLY_IDS, PROJECTIONS, forward_fraction,
                           load_presentation, normalise_projection, sheet_aspect)

FORMATS = ("svg", "pdf")
LAND_MODES = ("bands", "biomes", "flat")
DEFAULT_LAND = "bands"
#: Paper long edges in millimetres; the sheet is that wide and as tall as the
#: projection needs, so a Robinson world is not stretched to fill an A-sheet.
PAPER_MM = {"a4": 297.0, "a3": 420.0, "a2": 594.0, "a1": 841.0, "a0": 1189.0}
DEFAULT_SIZE = "a3"
PT_PER_MM = 72.0 / 25.4
#: Projections whose interruptions a vector path cannot follow here.
FALLBACK_PROJECTIONS = frozenset(BUTTERFLY_IDS)

#: (id, label, on by default), bottom to top.
LAYERS: Tuple[Tuple[str, str, bool], ...] = (
    ("ocean", "Ocean", True),
    ("sea-depths", "Sea depths", True),
    ("land", "Land", True),
    ("lakes", "Lakes", True),
    ("realm-fills", "Realm fills", False),
    ("realm-borders", "Realm borders", True),
    ("contours", "Elevation contours", False),
    ("coastline", "Coastline", True),
    ("rivers", "Rivers", True),
    ("routes", "Roads and sea lanes", True),
    ("graticule", "Graticule", True),
    ("settlements", "Settlements", True),
    ("places-of-power", "Places of power", True),
    ("labels", "Labels", True),
    ("frame", "Frame", True),
)
LAYER_IDS = tuple(layer for layer, _label, _on in LAYERS)
DEFAULT_LAYERS = tuple(layer for layer, _label, on in LAYERS if on)
LAYER_LABELS = {layer: label for layer, label, _on in LAYERS}

SERIF = "Georgia, 'Times New Roman', Times, serif"
# The PDF embeds its font, so it uses a face that ships with CartoVox under a
# licence that allows embedding (DejaVu Serif, bundled with Matplotlib, the
# face the bound atlas uses too) rather than whatever serif the author's
# system has: a system font's embedding terms are the font vendor's, not
# ours to promise. The SVG only names its fonts, so it can ask for Georgia.
PDF_SERIF = ["DejaVu Serif"]
INK = "#2b2621"
COAST_INK = "#3a332b"
BORDER_INK = "#a84a3e"
ROAD_INK = "#7a4a2a"
LANE_INK = "#3d5f7a"
POWER_INK = "#6d28d9"
RANGE_INK = "#5a4632"
WATER_TEXT = "#2f5f80"
SALT_PAN = "#e2ded0"
CONTOUR_INK = "#6b5a48"
#: Contours drawn when the layer is on, in metres.
CONTOUR_INTERVAL_M = 1000.0


def _hex(colour: Sequence[float]) -> str:
    return "#{:02x}{:02x}{:02x}".format(*[int(round(float(v))) for v in colour[:3]])


# ---------------------------------------------------------------------------
# The document
# ---------------------------------------------------------------------------

@dataclass
class Area:
    """Filled shapes: rings in sheet points, outers wound one way, holes the other."""
    id: str
    label: str
    rings: List[np.ndarray]
    fill: str
    opacity: float = 1.0
    stroke: Optional[str] = None
    stroke_width: float = 0.0


@dataclass
class Lines:
    id: str
    label: str
    lines: List[np.ndarray]
    stroke: str
    width: float
    opacity: float = 1.0
    dash: Optional[Tuple[float, float]] = None
    closed: bool = False


@dataclass
class Mark:
    id: str
    label: str
    shape: str          # square, circle, ring, star
    x: float
    y: float
    size: float
    fill: str
    stroke: str
    stroke_width: float


@dataclass
class Label:
    id: str
    text: str
    x: float
    y: float
    size: float
    fill: str
    anchor: str = "start"      # start, middle, end
    italic: bool = False
    bold: bool = False
    spacing: float = 0.0
    path: Optional[np.ndarray] = None   # text set along this line, left to right


@dataclass
class Layer:
    id: str
    label: str
    items: List[Any] = field(default_factory=list)
    sublayers: List["Layer"] = field(default_factory=list)

    def empty(self) -> bool:
        return not self.items and all(sub.empty() for sub in self.sublayers)


@dataclass
class VectorMap:
    title: str
    description: str
    width_pt: float
    height_pt: float
    width_mm: float
    height_mm: float
    projection: str
    requested_projection: str
    centre_lon: float
    land: str
    size: str
    layers: List[Layer]
    fallback: bool = False


def _unique_ids():
    seen: Dict[str, int] = {}

    def make(text: str) -> str:
        base = "".join(ch if ch.isalnum() else "-" for ch in str(text)).strip("-")
        while "--" in base:
            base = base.replace("--", "-")
        base = base or "item"
        if not base[0].isalpha():
            base = "x-" + base
        count = seen.get(base, 0)
        seen[base] = count + 1
        return base if count == 0 else f"{base}-{count + 1}"
    return make


# ---------------------------------------------------------------------------
# Geometry in degrees: cutting, densifying, projecting
# ---------------------------------------------------------------------------

def clip_ring(ring: np.ndarray, axis: int, value: float, keep_greater: bool
              ) -> Optional[np.ndarray]:
    """One Sutherland-Hodgman pass: the part of a closed ring on one side of a line.

    Vectorised: each vertex contributes the crossing on its incoming edge (if
    any) and then itself (if kept), so the output order is the ring's own.
    """
    ring = np.asarray(ring, dtype=np.float64)
    offset = ring[:, axis] - value
    inside = offset >= 0 if keep_greater else offset <= 0
    if inside.all():
        return ring
    if not inside.any():
        return None
    previous = np.roll(ring, 1, axis=0)
    previous_offset = np.roll(offset, 1)
    crossing = inside != np.roll(inside, 1)
    denominator = np.where(crossing, previous_offset - offset, 1.0)
    t = np.where(crossing, previous_offset / denominator, 0.0)
    crossings = previous + (ring - previous) * t[:, None]
    crossings[:, axis] = np.where(crossing, value, crossings[:, axis])
    stacked = np.stack([crossings, ring], axis=1)
    keep = np.stack([crossing, inside], axis=1)
    out = stacked[keep]
    return out if len(out) >= 3 else None


def clip_line(line: np.ndarray, axis: int, value: float, keep_greater: bool
              ) -> List[np.ndarray]:
    """The runs of an open polyline on one side of a line, ends cut exactly on it."""
    line = np.asarray(line, dtype=np.float64)
    offset = line[:, axis] - value
    inside = offset >= 0 if keep_greater else offset <= 0
    if inside.all():
        return [line]
    if not inside.any():
        return []

    def cross(a: int, b: int) -> np.ndarray:
        t = offset[a] / (offset[a] - offset[b])
        point = line[a] + (line[b] - line[a]) * t
        point[axis] = value
        return point

    pieces: List[np.ndarray] = []
    count = len(line)
    index = 0
    while index < count:
        if not inside[index]:
            index += 1
            continue
        start = index
        while index < count and inside[index]:
            index += 1
        run = [line[start:index]]
        if start > 0:
            run.insert(0, cross(start - 1, start)[None, :])
        if index < count:
            run.append(cross(index - 1, index)[None, :])
        piece = np.vstack(run)
        if len(piece) >= 2:
            pieces.append(piece)
    return pieces


def _band_ring(ring: np.ndarray, axis: int, low: float, high: float
               ) -> Optional[np.ndarray]:
    if ring[:, axis].min() < low:
        ring = clip_ring(ring, axis, low, True)
        if ring is None:
            return None
    if ring[:, axis].max() > high:
        ring = clip_ring(ring, axis, high, False)
    return ring


def _band_line(line: np.ndarray, axis: int, low: float, high: float) -> List[np.ndarray]:
    pieces = [line]
    if line[:, axis].min() < low:
        pieces = [p for piece in pieces for p in clip_line(piece, axis, low, True)]
    if line[:, axis].max() > high:
        pieces = [p for piece in pieces for p in clip_line(piece, axis, high, False)]
    return pieces


def unwrap_longitudes(points: np.ndarray) -> np.ndarray:
    """Make a path's longitudes continuous across the date line."""
    points = np.array(points, dtype=np.float64, copy=True)
    if len(points) >= 2:
        steps = np.diff(points[:, 0])
        jumps = np.cumsum(np.where(steps > 180.0, -360.0, np.where(steps < -180.0, 360.0, 0.0)))
        points[1:, 0] += jumps
    return points


def densify(points: np.ndarray, step: float, closed: bool = False) -> np.ndarray:
    """Points added so no straight run is longer than ``step`` degrees."""
    points = np.asarray(points, dtype=np.float64)
    if len(points) < 2:
        return points
    work = np.vstack([points, points[:1]]) if closed else points
    delta = np.diff(work, axis=0)
    length = np.hypot(delta[:, 0], delta[:, 1])
    counts = np.maximum(1, np.ceil(length / step).astype(np.int64))
    if (counts == 1).all():
        return points
    index = np.repeat(np.arange(len(delta)), counts)
    starts = np.repeat(np.cumsum(counts) - counts, counts)
    fraction = (np.arange(int(counts.sum())) - starts) / np.repeat(counts, counts)
    out = work[index] + delta[index] * fraction[:, None]
    return out if closed else np.vstack([out, work[-1:]])


def simplify(points: np.ndarray, tolerance: float, closed: bool) -> np.ndarray:
    """Douglas-Peucker in sheet points (OpenCV's, which is compiled)."""
    points = np.asarray(points, dtype=np.float64)
    if len(points) < (4 if closed else 3) or tolerance <= 0:
        return points
    import cv2
    simplified = cv2.approxPolyDP(points.astype(np.float32).reshape(-1, 1, 2),
                                  float(tolerance), bool(closed))
    return simplified.reshape(-1, 2).astype(np.float64)


def signed_area(ring: np.ndarray) -> float:
    x, y = ring[:, 0], ring[:, 1]
    return float(0.5 * (np.dot(x, np.roll(y, -1)) - np.dot(np.roll(x, -1), y)))


def _wrap_lon(value: float) -> float:
    return ((float(value) + 180.0) % 360.0 + 360.0) % 360.0 - 180.0


class Lens:
    """Degrees to sheet points in one projection, turned and boxed.

    ``box`` is the map's rectangle on the sheet, (left, top, width, height),
    in points. Only the plain grid can be turned (as in the viewer), but the
    cut here works for any centre.
    """

    def __init__(self, projection: str, centre_lon: float,
                 box: Tuple[float, float, float, float], tolerance: float):
        self.projection = projection
        self.centre = _wrap_lon(centre_lon)
        self.box = box
        self.tolerance = tolerance
        self.curved = projection != "equirectangular"
        if projection == "mercator":
            from .projection import SHEET_MERCATOR_MAX_LAT
            self.lat_limit = float(SHEET_MERCATOR_MAX_LAT)
        else:
            self.lat_limit = 90.0

    # -- cutting --------------------------------------------------------

    def _windows(self, lo: float, hi: float):
        first = int(math.floor((lo + 180.0) / 360.0))
        last = int(math.ceil((hi + 180.0) / 360.0)) - 1
        for k in range(first, max(first, last) + 1):
            yield k, -180.0 + 360.0 * k, 180.0 + 360.0 * k

    def _hemispheres(self):
        if self.projection == "gott":
            return ((0.0, 90.0, 0.0), (-90.0, 0.0, -1e-9))
        return ((-self.lat_limit, self.lat_limit, None),)

    def cut_ring(self, ring: np.ndarray) -> List[np.ndarray]:
        """A ring in degrees, as the pieces that land on the sheet, turned."""
        ring = np.array(ring, dtype=np.float64, copy=True)
        if len(ring) >= 2 and np.allclose(ring[0], ring[-1]):
            ring = ring[:-1]
        if len(ring) < 3:
            return []
        ring[:, 0] -= self.centre
        out = []
        for k, low, high in self._windows(float(ring[:, 0].min()), float(ring[:, 0].max())):
            piece = _band_ring(ring, 0, low, high)
            if piece is None or len(piece) < 3:
                continue
            piece = piece - np.array([360.0 * k, 0.0])
            for south, north, cap in self._hemispheres():
                part = _band_ring(piece, 1, south, north)
                if part is None or len(part) < 3:
                    continue
                if cap is not None:
                    part = part.copy()
                    part[:, 1] = np.minimum(part[:, 1], cap) if cap < 0 else part[:, 1]
                out.append(part)
        return out

    def cut_line(self, line: np.ndarray) -> List[np.ndarray]:
        line = unwrap_longitudes(line)
        if len(line) < 2:
            return []
        line[:, 0] -= self.centre
        out = []
        for k, low, high in self._windows(float(line[:, 0].min()), float(line[:, 0].max())):
            for piece in _band_line(line, 0, low, high):
                piece = piece - np.array([360.0 * k, 0.0])
                for south, north, cap in self._hemispheres():
                    for part in _band_line(piece, 1, south, north):
                        if cap is not None and cap < 0:
                            part = part.copy()
                            part[:, 1] = np.minimum(part[:, 1], cap)
                        if len(part) >= 2:
                            out.append(part)
        return out

    # -- projecting -----------------------------------------------------

    def to_sheet(self, points: np.ndarray, closed: bool = False) -> np.ndarray:
        """Turned degrees (already cut) to sheet points."""
        points = np.asarray(points, dtype=np.float64)
        if self.curved:
            points = densify(points, 1.0, closed=closed)
        lon = np.clip(points[:, 0], -180.0 + 1e-7, 180.0 - 1e-7)
        lat = np.clip(points[:, 1], -90.0, 90.0)
        fx, fy = forward_fraction(self.projection, lon, lat)
        left, top, width, height = self.box
        return np.column_stack([left + np.asarray(fx) * width, top + np.asarray(fy) * height])

    def point(self, lon: float, lat: float) -> Tuple[float, float]:
        if self.projection == "gott" and abs(float(lat)) < 1e-9:
            lat = 1e-9
        turned = _wrap_lon(float(lon) - self.centre)
        x, y = self.to_sheet(np.array([[turned, float(lat)]]))[0]
        return float(x), float(y)

    def visible(self, lat: float) -> bool:
        return abs(float(lat)) <= self.lat_limit + 1e-9

    def rings(self, rings: Iterable[np.ndarray], *, min_area: float = 0.0,
              orient: Optional[bool] = None) -> List[np.ndarray]:
        """Rings in degrees to simplified sheet rings. ``orient`` True winds
        outers positive, False winds holes negative, None keeps the winding."""
        out = []
        for ring in rings:
            for piece in self.cut_ring(ring):
                sheet = simplify(self.to_sheet(piece, closed=True), self.tolerance, True)
                if len(sheet) < 3:
                    continue
                area = signed_area(sheet)
                if abs(area) < min_area:
                    continue
                if orient is not None and (area > 0) != orient:
                    sheet = sheet[::-1]
                out.append(sheet)
        return out

    def lines(self, lines: Iterable[np.ndarray], *, min_length: float = 0.0) -> List[np.ndarray]:
        out = []
        for line in lines:
            for piece in self.cut_line(line):
                sheet = simplify(self.to_sheet(piece), self.tolerance, False)
                if len(sheet) < 2:
                    continue
                if min_length and _length(sheet) < min_length:
                    continue
                out.append(sheet)
        return out

    def outline_rings(self) -> List[np.ndarray]:
        """The whole world's edge on the sheet, as filled rings."""
        if self.projection == "gott":
            angles = np.linspace(0.0, 360.0, 361)[:-1]
            return [self.to_sheet(np.column_stack([angles - 180.0, np.full_like(angles, lat)]))
                    for lat in (1e-9, -1e-9)]
        south, north = -self.lat_limit, self.lat_limit
        ring = np.array([[-180.0, south], [-180.0, north], [180.0, north], [180.0, south]])
        return [self.to_sheet(densify(ring, 1.0, closed=True), closed=True)]


def _length(points: np.ndarray) -> float:
    if len(points) < 2:
        return 0.0
    delta = np.diff(points, axis=0)
    return float(np.hypot(delta[:, 0], delta[:, 1]).sum())


# ---------------------------------------------------------------------------
# Tracing the saved fields
# ---------------------------------------------------------------------------

class Tracer:
    """Filled shapes and lines of a grid field, in degrees, seam-joined."""

    def __init__(self, shape: Tuple[int, int]):
        self.rows, self.columns = int(shape[0]), int(shape[1])

    def pad(self, field: np.ndarray) -> np.ndarray:
        field = np.asarray(field, dtype=np.float64)
        field = np.concatenate([field[:, -1:], field, field[:, :1]], axis=1)
        return np.concatenate([field[:1], field, field[-1:]], axis=0)

    def degrees(self, points: np.ndarray) -> np.ndarray:
        lon = -180.0 + (points[:, 0] - 1.0 + 0.5) * 360.0 / self.columns
        lat = np.clip(90.0 - (points[:, 1] - 1.0 + 0.5) * 180.0 / self.rows, -90.0, 90.0)
        return np.column_stack([lon, lat])

    def generator(self, field: np.ndarray):
        import contourpy
        return contourpy.contour_generator(
            z=self.pad(field), fill_type=contourpy.FillType.OuterOffset,
            line_type=contourpy.LineType.Separate)

    def polygons(self, generator, lower: float, upper: float
                 ) -> List[List[np.ndarray]]:
        """Each polygon as [outer, hole, ...] in degrees, trimmed to the date line."""
        points, offsets = generator.filled(lower, upper)
        out = []
        for chunk, bounds in zip(points, offsets):
            if chunk is None:
                continue
            rings = []
            for start, stop in zip(bounds[:-1], bounds[1:]):
                ring = self.degrees(np.asarray(chunk[start:stop]))
                ring = _band_ring(ring[:-1] if len(ring) > 3 else ring, 0, -180.0, 180.0)
                rings.append(ring)
            if rings and rings[0] is not None:
                out.append([ring for ring in rings if ring is not None and len(ring) >= 3])
        return out

    def lines(self, generator, level: float) -> List[np.ndarray]:
        out = []
        for line in generator.lines(level):
            line = self.degrees(np.asarray(line))
            out.extend(piece for piece in _band_line(line, 0, -180.0, 180.0) if len(piece) >= 2)
        return out


def cell_degrees(columns: np.ndarray, rows: np.ndarray, shape: Tuple[int, int],
                 centred: bool = True) -> np.ndarray:
    """Cell coordinates to degrees; ``centred`` adds the half cell."""
    height, width = shape
    half = 0.5 if centred else 0.0
    lon = -180.0 + (np.asarray(columns, dtype=np.float64) + half) * 360.0 / width
    lat = 90.0 - (np.asarray(rows, dtype=np.float64) + half) * 180.0 / height
    return np.column_stack([lon, np.clip(lat, -90.0, 90.0)])


# ---------------------------------------------------------------------------
# Options
# ---------------------------------------------------------------------------

def clean_options(*, projection: Any = None, centre_lon: Any = 0.0, land: Any = None,
                  layers: Any = None, size: Any = None, fmt: Any = "svg") -> Dict[str, Any]:
    """Validated choices; raises ValueError with an author-facing reason."""
    fmt = str(fmt or "svg").strip().lower()
    if fmt not in FORMATS:
        raise ValueError("The vector map is written as SVG or PDF.")
    land = str(land or DEFAULT_LAND).strip().lower()
    if land not in LAND_MODES:
        raise ValueError("Land is filled with elevation bands, biomes or one flat colour.")
    size = str(size or DEFAULT_SIZE).strip().lower()
    if size not in PAPER_MM:
        raise ValueError("The sheet is sized to A4, A3, A2, A1 or A0 paper.")
    if layers is None or layers == "" or layers == []:
        chosen = list(DEFAULT_LAYERS)
    else:
        if isinstance(layers, str):
            layers = [part for part in layers.split(",")]
        chosen = [str(part).strip().lower() for part in layers if str(part).strip()]
        unknown = sorted(set(chosen) - set(LAYER_IDS))
        if unknown:
            raise ValueError("Unknown vector layers: " + ", ".join(unknown))
        if not chosen:
            raise ValueError("Choose at least one layer.")
    try:
        centre = float(centre_lon or 0.0)
    except (TypeError, ValueError):
        raise ValueError("The centre longitude is a number of degrees.") from None
    if not math.isfinite(centre):
        raise ValueError("The centre longitude is a number of degrees.")
    requested = None if projection in (None, "") else str(projection)
    if requested is not None and normalise_projection(requested) != requested.strip().lower().replace("_", "-"):
        raise ValueError(f"Unknown projection: {requested}")
    return {"projection": requested, "centre_lon": _wrap_lon(centre), "land": land,
            "layers": [layer for layer in LAYER_IDS if layer in set(chosen)],
            "size": size, "format": fmt}


# ---------------------------------------------------------------------------
# Building the document
# ---------------------------------------------------------------------------

def _band_colours(stops: Sequence[Tuple[float, Tuple[int, int, int]]]):
    """(lower bound, colour) per band: each band coloured at its middle."""
    from .map_appearance import ramp
    heights = [float(height) for height, _colour in stops]
    out = []
    for index, low in enumerate(heights):
        high = heights[index + 1] if index + 1 < len(heights) else None
        middle = low if high is None else (low + high) / 2.0
        out.append((low, high, _hex(ramp(np.array([middle]), stops)[0])))
    return out


def _format_metres(value: float) -> str:
    return f"{int(round(value)):,} m".replace(",", " ")


class _Builder:
    def __init__(self, world_dir: str, options: Mapping[str, Any]):
        from .map_appearance import ramp_stops
        from .render_studio import Source, water_inks

        self.world_dir = world_dir
        self.options = options
        self.source = Source(world_dir)
        self.shape = self.source.elevation.shape
        presentation = load_presentation(world_dir)
        requested = normalise_projection(options.get("projection") or presentation["projection"])
        self.requested = requested
        self.fallback = requested in FALLBACK_PROJECTIONS
        self.projection = "equirectangular" if self.fallback else requested
        # Only the plain grid turns, as in the viewer.
        self.centre = float(options.get("centre_lon") or 0.0) if self.projection == "equirectangular" else 0.0
        self.style = presentation["map_style"]
        self.land_stops, self.sea_stops = ramp_stops(self.style)
        self.inks = {key: _hex(value) for key, value in water_inks(self.style).items()}
        self.layers_on = set(options["layers"])
        self.tracer = Tracer(self.shape)
        self.ids = _unique_ids()
        self.names = self.source.summary.get("names") or {}
        self._elevation_gen = None

        width_mm = PAPER_MM[options["size"]]
        self.width = width_mm * PT_PER_MM
        margin = round(self.width * 0.035, 2)
        title_band = round(self.width * 0.06, 2) if "labels" in self.layers_on else margin
        map_width = self.width - 2 * margin
        map_height = map_width / sheet_aspect(self.projection)
        self.height = round(title_band + map_height + margin, 2)
        self.width_mm = width_mm
        self.height_mm = self.height / PT_PER_MM
        self.box = (margin, title_band, map_width, map_height)
        # One unit of type and line: 1.0 on an A3 sheet.
        self.scale = map_width / 1130.0
        # A cell is about this many points across; simplification never
        # moves a line by more than a fraction of one, and never by more
        # than a fifth of a millimetre.
        cell = map_width / self.shape[1]
        self.tolerance = float(np.clip(cell * 0.35, 0.12, 0.2 * PT_PER_MM))
        self.lens = Lens(self.projection, self.centre, self.box, self.tolerance)
        self.min_area = max(0.02, (cell * 0.6) ** 2)
        self.occupied: List[Tuple[float, float, float, float]] = []

    # -- helpers --------------------------------------------------------

    @property
    def elevation_gen(self):
        if self._elevation_gen is None:
            self._elevation_gen = self.tracer.generator(self.source.elevation)
        return self._elevation_gen

    def polygon_rings(self, polygons: Iterable[List[np.ndarray]]) -> List[np.ndarray]:
        rings: List[np.ndarray] = []
        for polygon in polygons:
            outer = self.lens.rings(polygon[:1], min_area=self.min_area, orient=True)
            if not outer:
                continue
            rings.extend(outer)
            rings.extend(self.lens.rings(polygon[1:], min_area=self.min_area, orient=False))
        return rings

    def mask_polygons(self, mask: np.ndarray) -> List[List[np.ndarray]]:
        generator = self.tracer.generator(np.asarray(mask, dtype=np.float64))
        return self.tracer.polygons(generator, 0.5, 2.0)

    def size(self, points: float, minimum: float = 4.0) -> float:
        return round(max(minimum, points * self.scale), 2)

    def width_of(self, points: float, minimum: float = 0.2) -> float:
        return round(max(minimum, points * self.scale ** 0.6), 3)

    # -- layers ---------------------------------------------------------

    def ocean(self) -> Layer:
        layer = Layer(self.ids("Ocean"), "Ocean")
        if "sea-depths" in self.layers_on:
            colour = _band_colours(self.sea_stops)[-1][2]
        else:
            from .map_appearance import FLAT_SEA_DEPTH_M, ramp
            colour = _hex(ramp(np.array([FLAT_SEA_DEPTH_M]), self.sea_stops)[0])
        rings = [simplify(ring, self.tolerance, True) for ring in self.lens.outline_rings()]
        rings = [ring if signed_area(ring) > 0 else ring[::-1] for ring in rings]
        layer.items.append(Area(self.ids("sea"), "Sea", rings, colour))
        return layer

    def sea_depths(self) -> Layer:
        layer = Layer(self.ids("Sea-depths"), "Sea depths")
        bands = _band_colours(self.sea_stops)
        floor = float(np.nanmin(self.source.elevation)) - 1.0
        # Stacked, deepest last: each shape is "deeper than", so neighbouring
        # bands can never leave a gap between them.
        for low, high, colour in reversed(bands[:-1]):
            if high is None or high > 0 or high <= floor:
                continue
            rings = self.polygon_rings(self.tracer.polygons(self.elevation_gen, floor, high))
            if rings:
                label = f"Sea deeper than {_format_metres(-high)}"
                layer.items.append(Area(self.ids(label), label, rings, colour))
        return layer

    def land(self) -> Layer:
        mode = self.options["land"]
        label = {"bands": "Land by elevation", "biomes": "Land by biome", "flat": "Land"}[mode]
        layer = Layer(self.ids("Land"), label)
        top = float(np.nanmax(self.source.elevation)) + 1.0
        bands = _band_colours(self.land_stops)
        if mode != "bands":
            from .map_appearance import ramp
            base = _hex(ramp(np.array([300.0]), self.land_stops)[0])
            rings = self.polygon_rings(self.tracer.polygons(self.elevation_gen, 0.0, top))
            layer.items.append(Area(self.ids("land"), "Land", rings, base))
            if mode == "biomes":
                layer.sublayers.append(self.biomes())
            return layer
        for low, _high, colour in bands:
            if low >= top:
                continue
            rings = self.polygon_rings(self.tracer.polygons(self.elevation_gen, low, top))
            if not rings:
                continue
            name = "Land" if low <= 0 else f"Land above {_format_metres(low)}"
            layer.items.append(Area(self.ids(name), name, rings, colour))
        return layer

    def biomes(self) -> Layer:
        from .biomes import BIOME_COLORS, BIOME_NAMES
        layer = Layer(self.ids("Biomes"), "Biomes")
        biome = np.asarray(self.source.biome_id, dtype=np.int64)
        land = (self.source.elevation > 0.0) & ~np.asarray(self.source.lake, dtype=bool)
        present = np.unique(biome[land])
        counts = {int(value): int(((biome == value) & land).sum()) for value in present}
        for value in sorted(counts, key=lambda key: -counts[key]):
            if value < 0 or value >= len(BIOME_COLORS) or counts[value] < 2:
                continue
            rings = self.polygon_rings(self.mask_polygons((biome == value) & land))
            if rings:
                name = str(BIOME_NAMES[value])
                layer.items.append(Area(self.ids(name), name, rings, _hex(BIOME_COLORS[value])))
        return layer

    def lakes(self) -> Layer:
        layer = Layer(self.ids("Lakes"), "Lakes and salt pans")
        lake = np.asarray(self.source.lake, dtype=bool)
        pans = np.asarray(self.source.salt_pan, dtype=bool) & ~lake
        if lake.any():
            rings = self.polygon_rings(self.mask_polygons(lake))
            if rings:
                layer.items.append(Area(self.ids("lakes"), "Lakes", rings, self.inks["lake"],
                                        stroke=self.inks["river"], stroke_width=self.width_of(0.35)))
        if pans.any():
            rings = self.polygon_rings(self.mask_polygons(pans))
            if rings:
                layer.items.append(Area(self.ids("salt-pans"), "Salt pans", rings, SALT_PAN))
        return layer

    def realm_rows(self) -> List[Dict[str, Any]]:
        if not hasattr(self, "_realm_rows"):
            from .realm_shapes import realm_shapes
            try:
                self._realm_rows = list(realm_shapes(self.world_dir).get("realms") or [])
            except (OSError, ValueError, KeyError):
                self._realm_rows = []
        return self._realm_rows

    @staticmethod
    def realm_colour(row: Mapping[str, Any]) -> str:
        from .styles import REALM_PALETTE
        key = str(row.get("key") or "C1")
        number = int(key[1:]) if key[1:].isdigit() else 1
        return _hex(REALM_PALETTE[(number - 1) % len(REALM_PALETTE)])

    def realm_fills(self) -> Layer:
        # Traced from the realm grid the way the borders are, between cell
        # centres, so a fill meets its border instead of stepping round it.
        layer = Layer(self.ids("Realm-fills"), "Realm fills")
        realm = np.asarray(self.source.realm)
        land = self.source.elevation > 0.0
        for row in self.realm_rows():
            key = str(row.get("key") or "")
            if not key[1:].isdigit():
                continue
            mask = (realm == int(key[1:]) - 1) & land
            if int(mask.sum()) < 2:
                continue
            rings = self.polygon_rings(self.mask_polygons(mask))
            if rings:
                name = str(row.get("name") or row.get("id"))
                layer.items.append(Area(self.ids(f"realm {name}"), name, rings,
                                        self.realm_colour(row), opacity=0.35))
        return layer

    def realm_borders(self) -> Layer:
        from .render_studio import border_polylines
        layer = Layer(self.ids("Realm-borders"), "Realm borders")
        try:
            polylines = border_polylines(self.source, {})
        except Exception:  # noqa: BLE001 -- a world without realms has no borders
            polylines = []
        lines = [cell_degrees(line[:, 0], line[:, 1], self.shape) for line in polylines]
        sheet = self.lens.lines(lines, min_length=1.0)
        if sheet:
            layer.items.append(Lines(self.ids("borders"), "Realm borders", sheet, BORDER_INK,
                                     self.width_of(0.7), opacity=0.85, dash=None))
        return layer

    def contours(self) -> Layer:
        layer = Layer(self.ids("Elevation-contours"), "Elevation contours")
        top = float(np.nanmax(self.source.elevation))
        level = CONTOUR_INTERVAL_M
        while level < top:
            sheet = self.lens.lines(self.tracer.lines(self.elevation_gen, level), min_length=2.0)
            if sheet:
                name = f"Contour {_format_metres(level)}"
                layer.items.append(Lines(self.ids(name), name, sheet, CONTOUR_INK,
                                         self.width_of(0.3), opacity=0.7, closed=False))
            level += CONTOUR_INTERVAL_M
        return layer

    def coastline(self) -> Layer:
        layer = Layer(self.ids("Coastline"), "Coastline")
        sheet = self.lens.lines(self.tracer.lines(self.elevation_gen, 0.0), min_length=1.0)
        if sheet:
            layer.items.append(Lines(self.ids("coast"), "Coastline", sheet, COAST_INK,
                                     self.width_of(0.6)))
        return layer

    def reaches(self) -> List[Dict[str, Any]]:
        if getattr(self, "_reaches", None) is None:
            self._reaches = saved_reaches(self.world_dir, self.shape, self.source.radius_km)
        return self._reaches

    def rivers(self) -> Layer:
        layer = Layer(self.ids("Rivers"), "Rivers")
        reaches = self.reaches()
        # A small sheet keeps the rivers that carry a name's worth of water;
        # the first-order rills are a blue wash below A2.
        lowest = 1 if self.width >= PAPER_MM["a2"] * PT_PER_MM else 2
        by_order: Dict[int, List[np.ndarray]] = {}
        for reach in reaches:
            order = int(reach.get("stream_order", 1))
            points = np.asarray(reach.get("geometry_xy") or [], dtype=np.float64)
            if order < lowest or len(points) < 2:
                continue
            by_order.setdefault(order, []).append(
                cell_degrees(points[:, 0], points[:, 1], self.shape, centred=False))
        for order in sorted(by_order):
            sheet = self.lens.lines(by_order[order], min_length=0.5)
            if sheet:
                name = f"Rivers of order {order}"
                layer.items.append(Lines(self.ids(name), name, sheet, self.inks["river"],
                                         self.width_of(0.25 + 0.3 * order)))
        return layer

    def routes(self) -> Layer:
        from .feature_routes import saved_routes
        from .render import _chaikin
        layer = Layer(self.ids("Roads-and-sea-lanes"), "Roads and sea lanes")
        try:
            routes = saved_routes(self.world_dir, self.shape)
        except (OSError, ValueError, KeyError):
            routes = []
        cities = self.names.get("cities") if isinstance(self.names.get("cities"), dict) else {}
        for kind, label, ink, dash in (("road", "Road", ROAD_INK, None),
                                       ("sea_lane", "Sea lane", LANE_INK, (3.0, 2.0))):
            for route in routes:
                if route["kind"] != kind:
                    continue
                cells = np.asarray(route["path"], dtype=np.float64).reshape(-1, 2)
                if len(cells) < 2:
                    continue
                degrees = unwrap_longitudes(cell_degrees(cells[:, 1], cells[:, 0], self.shape))
                degrees = _chaikin(degrees, rounds=2)
                sheet = self.lens.lines([degrees])
                if not sheet:
                    continue
                ends = " – ".join(str(cities.get(role, role)) for role in route.get("roles", []))
                if route.get("drawn"):
                    # A road or sea lane the author drew or imported, under
                    # the name it goes by.
                    from .feature_routes import drawn_road_name
                    name = f"{label}: " + drawn_road_name(
                        route.get("name"), route.get("roles"), cities,
                        int(route.get("number") or 1), kind)
                else:
                    name = f"{label}: {ends}" if ends else label
                scaled = None if dash is None else (dash[0] * self.scale, dash[1] * self.scale)
                layer.items.append(Lines(self.ids(name), name, sheet, ink,
                                         self.width_of(0.55 if kind == "road" else 0.45),
                                         opacity=0.9, dash=scaled))
        return layer

    def graticule(self) -> Layer:
        layer = Layer(self.ids("Graticule"), "Graticule")
        step = 30.0
        meridians = []
        for lon in np.arange(-180.0, 180.0, step):
            lats = np.linspace(-self.lens.lat_limit, self.lens.lat_limit, 181)
            meridians.append(np.column_stack([np.full_like(lats, lon), lats]))
        parallels, equator = [], []
        for lat in np.arange(-60.0, 61.0, step):
            if not self.lens.visible(lat):
                continue
            lons = np.linspace(-180.0, 180.0, 361) + self.centre
            line = np.column_stack([lons, np.full_like(lons, lat)])
            (equator if abs(lat) < 1e-9 else parallels).append(line)
        ink = "#3a3530"
        for name, lines, width, opacity in (("Meridians", meridians, 0.3, 0.35),
                                            ("Parallels", parallels, 0.3, 0.35),
                                            ("Equator", equator, 0.45, 0.5)):
            sheet = self.lens.lines(lines)
            if sheet:
                layer.items.append(Lines(self.ids(name), name, sheet, ink, self.width_of(width),
                                         opacity=opacity))
        return layer

    # -- places ---------------------------------------------------------

    def _place_degrees(self, entry: Mapping[str, Any]) -> Optional[Tuple[float, float]]:
        try:
            if "lon" in entry and "lat" in entry:
                return float(entry["lon"]), float(entry["lat"])
            point = cell_degrees(np.array([float(entry["col"])]), np.array([float(entry["row"])]),
                                 self.shape)[0]
            return float(point[0]), float(point[1])
        except (KeyError, TypeError, ValueError):
            return None

    def settlement_rows(self) -> List[Dict[str, Any]]:
        if hasattr(self, "_settlements"):
            return self._settlements
        summary = self.source.summary
        cities = self.names.get("cities") if isinstance(self.names.get("cities"), dict) else {}
        rows: List[Dict[str, Any]] = []
        for group, prefix, tier in (("cradles", "C", "capital"),
                                    ("secondary_centres", "s", "city"),
                                    ("towns", "t", "town")):
            for index, entry in enumerate(summary.get(group) or [], start=1):
                if not isinstance(entry, Mapping):
                    continue
                where = self._place_degrees(entry)
                if where is None or not self.lens.visible(where[1]):
                    continue
                identifier = f"{prefix}{index}"
                name = cities.get(identifier) or entry.get("name") or ""
                x, y = self.lens.point(*where)
                rows.append({"id": identifier, "name": str(name), "tier": tier, "x": x, "y": y,
                             "suitability": float(entry.get("suitability") or 0.0)})
        # Towns are thinned so symbols do not touch: the most suitable first.
        kept: List[Dict[str, Any]] = []
        gap = 9.0 * self.scale
        limit = int(self.width / 9.0)
        towns = 0
        for row in sorted(rows, key=lambda r: ({"capital": 0, "city": 1, "town": 2}[r["tier"]],
                                               -r["suitability"])):
            if row["tier"] == "town":
                if towns >= limit or any((row["x"] - other["x"]) ** 2 + (row["y"] - other["y"]) ** 2
                                         < gap ** 2 for other in kept):
                    continue
                towns += 1
            kept.append(row)
        self._settlements = kept
        return kept

    def settlements(self) -> Layer:
        layer = Layer(self.ids("Settlements"), "Settlements")
        tiers = {"capital": Layer(self.ids("Capitals"), "Capitals"),
                 "city": Layer(self.ids("Cities"), "Cities"),
                 "town": Layer(self.ids("Towns"), "Towns")}
        for row in self.settlement_rows():
            tier = row["tier"]
            size = {"capital": 2.6, "city": 2.0, "town": 1.3}[tier] * self.scale ** 0.8
            shape = {"capital": "square", "city": "circle", "town": "ring"}[tier]
            fill = "#ffffff" if tier == "town" else INK
            tiers[tier].items.append(Mark(
                self.ids(f"{tier} {row['name'] or row['id']}"), row["name"] or row["id"], shape,
                row["x"], row["y"], round(size, 2), fill,
                "#ffffff" if tier != "town" else INK, self.width_of(0.4 if tier != "town" else 0.35)))
        layer.sublayers.extend(tiers[key] for key in ("capital", "city", "town"))
        return layer

    def power_rows(self) -> List[Dict[str, Any]]:
        powers = self.names.get("powers") if isinstance(self.names.get("powers"), dict) else {}
        rows = []
        for index, entry in enumerate(self.source.summary.get("places_of_power") or [], start=1):
            if not isinstance(entry, Mapping):
                continue
            where = self._place_degrees(entry)
            if where is None or not self.lens.visible(where[1]):
                continue
            x, y = self.lens.point(*where)
            rows.append({"id": f"P{index}", "x": x, "y": y,
                         "name": str(powers.get(f"P{index}") or entry.get("name") or f"Place of power {index}")})
        return rows

    def places_of_power(self) -> Layer:
        layer = Layer(self.ids("Places-of-power"), "Places of power")
        for row in self.power_rows():
            layer.items.append(Mark(self.ids(f"power {row['name']}"), row["name"], "star",
                                    row["x"], row["y"], round(3.2 * self.scale ** 0.8, 2),
                                    "#8b5cf6", "#3b0764", self.width_of(0.35)))
        return layer

    # -- labels ---------------------------------------------------------

    def _fits(self, box: Tuple[float, float, float, float]) -> bool:
        left, top, width, height = self.box
        if box[0] < left or box[2] > left + width or box[1] < top or box[3] > top + height:
            return False
        return not any(box[0] < other[2] and box[2] > other[0] and box[1] < other[3]
                       and box[3] > other[1] for other in self.occupied)

    @staticmethod
    def _text_width(text: str, size: float, spacing: float = 0.0, caps: bool = False) -> float:
        return len(text) * size * (0.62 if caps else 0.5) + max(0, len(text) - 1) * spacing

    def _place(self, text: str, x: float, y: float, size: float, offset: float,
               *, force: bool = False, spacing: float = 0.0, caps: bool = False
               ) -> Optional[Tuple[float, float, str]]:
        width = self._text_width(text, size, spacing, caps)
        ascent, descent = size * 0.72, size * 0.25
        options = (
            (x + offset, y + size * 0.35, "start"),
            (x - offset, y + size * 0.35, "end"),
            (x, y - offset - descent, "middle"),
            (x, y + offset + ascent, "middle"),
        )
        for tx, ty, anchor in options:
            left = tx if anchor == "start" else tx - width if anchor == "end" else tx - width / 2
            box = (left, ty - ascent, left + width, ty + descent)
            if self._fits(box):
                self.occupied.append(box)
                return tx, ty, anchor
        if force:
            tx, ty, anchor = options[0]
            self.occupied.append((tx, ty - ascent, tx + width, ty + descent))
            return options[0]
        return None

    def _centred(self, text: str, x: float, y: float, size: float, *, spacing: float = 0.0,
                 caps: bool = False, force: bool = False) -> bool:
        width = self._text_width(text, size, spacing, caps)
        box = (x - width / 2, y - size * 0.72, x + width / 2, y + size * 0.25)
        if force or self._fits(box):
            self.occupied.append(box)
            return True
        return False

    def labels(self) -> Layer:
        layer = Layer(self.ids("Labels"), "Labels")
        title = Layer(self.ids("World-name"), "World name")
        realms = Layer(self.ids("Realm-names"), "Realm names")
        places = Layer(self.ids("Settlement-names"), "Settlement names")
        waters = Layer(self.ids("Water-names"), "Water names")
        ranges = Layer(self.ids("Range-names"), "Range names")
        rivers = Layer(self.ids("River-names"), "River names")
        powers = Layer(self.ids("Power-names"), "Places of power names")

        world_name = str(self.names.get("world") or "").strip()
        if world_name:
            size = self.size(20.0)
            left, top, width, _height = self.box
            title.items.append(Label(self.ids("title"), world_name, left + width / 2,
                                     top * 0.62 + size * 0.3, size, INK, anchor="middle",
                                     bold=True, spacing=round(size * 0.12, 2)))

        # Symbols first, so no name sits on a place.
        if "settlements" in self.layers_on:
            for row in self.settlement_rows():
                r = 2.6 * self.scale
                self.occupied.append((row["x"] - r, row["y"] - r, row["x"] + r, row["y"] + r))
        if "places-of-power" in self.layers_on:
            for row in self.power_rows():
                r = 3.2 * self.scale
                self.occupied.append((row["x"] - r, row["y"] - r, row["x"] + r, row["y"] + r))

        tiers = {"capital": (7.0, True), "city": (6.0, False), "town": (5.0, False)}
        rows = self.settlement_rows() if "settlements" in self.layers_on else []
        for tier in ("capital", "city"):
            for row in rows:
                if row["tier"] != tier or not row["name"]:
                    continue
                size = self.size(tiers[tier][0])
                spot = self._place(row["name"], row["x"], row["y"], size, 3.4 * self.scale,
                                   force=tier == "capital")
                if spot:
                    places.items.append(Label(self.ids(f"name {row['name']}"), row["name"], spot[0],
                                              spot[1], size, INK, anchor=spot[2], bold=tiers[tier][1]))

        self._realm_labels(realms)
        self._water_labels(waters, ("ocean_sites", "water_sites"))

        if "places-of-power" in self.layers_on:
            for row in self.power_rows():
                size = self.size(5.5)
                spot = self._place(row["name"], row["x"], row["y"], size, 4.0 * self.scale)
                if spot:
                    powers.items.append(Label(self.ids(f"name {row['name']}"), row["name"], spot[0],
                                              spot[1], size, POWER_INK if self.sea_text() == WATER_TEXT else "#a98bff",
                                              anchor=spot[2], italic=True))

        self._range_labels(ranges)
        self._river_labels(rivers)

        for row in rows:
            if row["tier"] != "town" or not row["name"]:
                continue
            size = self.size(tiers["town"][0])
            spot = self._place(row["name"], row["x"], row["y"], size, 2.6 * self.scale)
            if spot:
                places.items.append(Label(self.ids(f"name {row['name']}"), row["name"], spot[0],
                                          spot[1], size, INK, anchor=spot[2]))
        self._water_labels(waters, ("lake_sites",))
        layer.sublayers.extend([title, realms, waters, ranges, rivers, places, powers])
        return layer

    def _realm_labels(self, target: Layer) -> None:
        realm_rows = self.realm_rows()
        if not realm_rows:
            return
        import cv2
        realm = np.asarray(self.source.realm)
        step = max(1, -(-realm.shape[1] // 720))
        grid = realm[::step, ::step]
        land = (self.source.elevation > 0.0)[::step, ::step]
        rows = []
        for row in realm_rows:
            key = str(row.get("key") or "")
            if not key[1:].isdigit():
                continue
            mask = ((grid == int(key[1:]) - 1) & land).astype(np.uint8)
            count = int(mask.sum())
            if count < 12:
                continue
            distance = cv2.distanceTransform(mask, cv2.DIST_L2, 5)
            r, c = np.unravel_index(int(np.argmax(distance)), distance.shape)
            lon, lat = cell_degrees(np.array([c]), np.array([r]), grid.shape)[0]
            rows.append((count, str(row.get("name") or row.get("id")), float(lon), float(lat)))
        total = float(grid.size)
        for count, name, lon, lat in sorted(rows, reverse=True):
            if not self.lens.visible(lat):
                continue
            x, y = self.lens.point(lon, lat)
            size = self.size(float(np.clip(6.0 + 60.0 * math.sqrt(count / total), 6.0, 13.0)))
            text = name.upper()
            spacing = round(size * 0.18, 2)
            if self._centred(text, x, y, size, spacing=spacing, caps=True):
                target.items.append(Label(self.ids(f"realm name {name}"), text, x, y + size * 0.3, size,
                                          "#5b4636", anchor="middle", spacing=spacing))

    def _water_labels(self, target: Layer, keys: Sequence[str]) -> None:
        for key in keys:
            for entry in self.names.get(key) or []:
                if not isinstance(entry, Mapping) or not entry.get("name"):
                    continue
                where = self._place_degrees(entry)
                if where is None or not self.lens.visible(where[1]):
                    continue
                x, y = self.lens.point(*where)
                area = float(entry.get("area_km2") or 0.0)
                base = 5.0 if key == "lake_sites" else (9.0 if key == "ocean_sites" or area > 5e6 else 7.0)
                size = self.size(base)
                name = str(entry["name"])
                spacing = round(size * (0.15 if base >= 7 else 0.0), 2)
                ink = WATER_TEXT if key == "lake_sites" else self.sea_text()
                if self._centred(name, x, y, size, spacing=spacing):
                    target.items.append(Label(self.ids(f"water {name}"), name, x, y + size * 0.3, size,
                                              ink, anchor="middle", italic=True, spacing=spacing))

    def sea_text(self) -> str:
        """Sea names in a colour that reads on this style's open water."""
        from .map_appearance import FLAT_SEA_DEPTH_M, ramp
        depth = -2000.0 if "sea-depths" in self.layers_on else FLAT_SEA_DEPTH_M
        red, green, blue = ramp(np.array([depth]), self.sea_stops)[0] / 255.0
        luminance = 0.2126 * red + 0.7152 * green + 0.0722 * blue
        return "#dce8ee" if luminance < 0.4 else WATER_TEXT

    def _path_label(self, target: Layer, name: str, degrees: np.ndarray, size: float, fill: str,
                    *, italic: bool = False, caps: bool = False, spacing: float = 0.0) -> None:
        pieces = self.lens.cut_line(degrees)
        if len(pieces) != 1:
            return      # a name does not jump the seam
        sheet = self.lens.to_sheet(pieces[0])
        if len(sheet) < 2:
            return
        if sheet[-1, 0] < sheet[0, 0]:
            sheet = sheet[::-1]
        text = name.upper() if caps else name
        need = self._text_width(text, size, spacing, caps)
        run = _length(sheet)
        if run < need * 0.5:
            return
        if run < need * 1.05:
            sheet = _extend(sheet, (need * 1.05 - run) / 2.0 + size)
        sheet = simplify(sheet, self.tolerance, False)
        target.items.append(Label(self.ids(f"{'range' if caps else 'river'} name {name}"), text,
                                  float(sheet[len(sheet) // 2, 0]), float(sheet[len(sheet) // 2, 1]),
                                  size, fill, anchor="middle", italic=italic, spacing=spacing,
                                  path=sheet))

    def _range_labels(self, target: Layer) -> None:
        from .analysis import label_components, numbered
        from .labels import _smooth_polyline, spine
        from .sphere import Grid
        names = self.names.get("ranges") if isinstance(self.names.get("ranges"), dict) else {}
        if not names:
            return
        order = self.names.get("feature_order") if isinstance(self.names.get("feature_order"), dict) else {}
        grid = Grid(self.shape[1], self.shape[0], self.source.radius_km)
        elevation = self.source.elevation
        high = (elevation > 0.0) & (elevation > 1800.0)
        try:
            _labels, components = label_components(grid, high, min_area_km2=25000.0)
        except Exception:  # noqa: BLE001 -- names are a courtesy on this sheet
            return
        for number, component in numbered(components, order.get("ranges"), 40):
            name = names.get(f"M{number}")
            cells = np.asarray(component.get("cells", []), dtype=np.float64)
            if not name or len(cells) < 6:
                continue
            cells = cells.copy()
            if cells[:, 1].max() - cells[:, 1].min() > self.shape[1] / 2:
                cells[:, 1] = np.where(cells[:, 1] < self.shape[1] / 2, cells[:, 1] + self.shape[1], cells[:, 1])
            points = spine(cells)
            if len(points) < 3:
                continue
            points = np.asarray(_smooth_polyline(points, window=3))
            degrees = cell_degrees(points[:, 1], points[:, 0], self.shape)
            size = self.size(6.0)
            self._path_label(target, str(name), degrees, size, RANGE_INK, caps=True,
                             spacing=round(size * 0.2, 2))

    def _river_labels(self, target: Layer) -> None:
        from types import SimpleNamespace

        from .analysis import numbered
        from .export import _river_polylines
        from .labels import _smooth_polyline
        names = self.names.get("rivers") if isinstance(self.names.get("rivers"), dict) else {}
        if not names:
            return
        reaches = self.reaches()
        order = self.names.get("feature_order") if isinstance(self.names.get("feature_order"), dict) else {}
        hydro = SimpleNamespace(rivers=[], river_reaches=[dict(r) for r in reaches])
        for number, (_kind, points) in numbered(list(_river_polylines(hydro, 1.0, 1.0)),
                                                order.get("rivers")):
            name = names.get(f"R{number}")
            if not name or len(points) < 3:
                continue
            points = unwrap_longitudes(cell_degrees(
                np.asarray(points)[:, 0], np.asarray(points)[:, 1], self.shape, centred=False))
            points = np.asarray(_smooth_polyline([tuple(p) for p in points], window=7))
            self._path_label(target, str(name), points, self.size(5.0), self.inks["river"],
                             italic=True)

    def frame(self) -> Layer:
        layer = Layer(self.ids("Frame"), "Frame")
        left, top, width, height = self.box
        pad = round(self.width * 0.012, 2)
        neat = np.array([[left - pad, top - pad], [left + width + pad, top - pad],
                         [left + width + pad, top + height + pad], [left - pad, top + height + pad]])
        layer.items.append(Lines(self.ids("neatline"), "Neatline", [neat], INK,
                                 self.width_of(0.8), closed=True))
        if self.projection != "equirectangular":
            edges = [simplify(ring, self.tolerance, True) for ring in self.lens.outline_rings()]
            layer.items.append(Lines(self.ids("map-edge"), "Map edge", edges, INK,
                                     self.width_of(0.5), closed=True))
        return layer

    # -- the whole ------------------------------------------------------

    def build(self) -> VectorMap:
        makers = {
            "ocean": self.ocean, "sea-depths": self.sea_depths, "land": self.land,
            "lakes": self.lakes, "realm-fills": self.realm_fills,
            "realm-borders": self.realm_borders, "contours": self.contours,
            "coastline": self.coastline, "rivers": self.rivers, "routes": self.routes,
            "graticule": self.graticule, "settlements": self.settlements,
            "places-of-power": self.places_of_power, "labels": self.labels,
            "frame": self.frame,
        }
        layers = []
        for layer_id in LAYER_IDS:
            if layer_id in self.layers_on:
                layer = makers[layer_id]()
                if not layer.empty():
                    layers.append(layer)
        spec = PROJECTIONS[self.projection]
        world_name = str(self.names.get("world") or "").strip() or "Untitled world"
        turn = ""
        if self.centre:
            turn = (f" turned so {abs(self.centre):.0f}°{'E' if self.centre > 0 else 'W'} "
                    "is at the centre")
        description = [
            f"{world_name}, drawn by CartoVox as a layered vector map.",
            f"Projection: {spec['short']}{turn}.",
        ]
        if self.fallback:
            description.append(
                f"This world is shown in the {PROJECTIONS[self.requested]['short']} projection, "
                "whose cut faces a vector path cannot follow here, so this file is drawn "
                "equirectangular instead.")
        description.append(
            f"Sheet {self.width_mm:.0f} x {self.height_mm:.0f} mm; one drawing unit is one "
            "point (1/72 inch). Each layer is a named group; names are live text.")
        return VectorMap(
            title=f"{world_name} — vector map", description=" ".join(description),
            width_pt=round(self.width, 2), height_pt=round(self.height, 2),
            width_mm=round(self.width_mm, 2), height_mm=round(self.height_mm, 2),
            projection=self.projection, requested_projection=self.requested,
            centre_lon=self.centre, land=self.options["land"], size=self.options["size"],
            layers=layers, fallback=self.fallback)


#: Rebuilt river courses by world, while its saved graph and fields are
#: unchanged. The courses are most of an export's time (about 1.5 s for
#: 3,000 reaches, 4.5 s for 8,000), and an author who takes the SVG and then
#: the PDF, or tries two land fills, asks for the same ones again.
_REACH_CACHE: Dict[Tuple[str, Tuple[Tuple[int, int], ...]], List[Dict[str, Any]]] = {}
_REACH_CACHE_SIZE = 4


def saved_reaches(world_dir: str, shape: Tuple[int, int], radius_km: float
                  ) -> List[Dict[str, Any]]:
    """The world's river reaches with their drawn courses, remembered."""
    from .sphere import Grid
    from .upsample import saved_river_reaches

    stamps = []
    for name in ("hydrology_graph.json", "world_data.npz"):
        try:
            stat = os.stat(os.path.join(world_dir, name))
            stamps.append((int(stat.st_mtime_ns), int(stat.st_size)))
        except OSError:
            stamps.append((0, 0))
    key = (os.path.realpath(world_dir), tuple(stamps))
    if key in _REACH_CACHE:
        return _REACH_CACHE[key]
    try:
        reaches = saved_river_reaches(world_dir, Grid(int(shape[1]), int(shape[0]), float(radius_km)))
    except (OSError, ValueError, KeyError):
        return []
    while len(_REACH_CACHE) >= _REACH_CACHE_SIZE:
        _REACH_CACHE.pop(next(iter(_REACH_CACHE)))
    _REACH_CACHE[key] = reaches
    return reaches


def _extend(points: np.ndarray, by: float) -> np.ndarray:
    """The line carried straight on at both ends by ``by`` points."""
    first, second = points[0], points[1]
    head = first - (second - first) / (np.hypot(*(second - first)) or 1.0) * by
    before, last = points[-2], points[-1]
    tail = last + (last - before) / (np.hypot(*(last - before)) or 1.0) * by
    return np.vstack([head, points, tail])


def build_vector_map(world_dir: str, **options: Any) -> VectorMap:
    """The document for a saved world. See :func:`clean_options` for the choices."""
    cleaned = clean_options(**options)
    return _Builder(world_dir, cleaned).build()


# ---------------------------------------------------------------------------
# Writing SVG
# ---------------------------------------------------------------------------

def _number(value: float) -> str:
    text = f"{value:.2f}".rstrip("0").rstrip(".")
    return "0" if text in ("-0", "") else text


def path_data(paths: Iterable[np.ndarray], closed: bool) -> str:
    parts = []
    for points in paths:
        if len(points) < 2:
            continue
        coords = np.round(np.asarray(points, dtype=np.float64), 2)
        body = "L".join(f"{_number(x)} {_number(y)}" for x, y in coords)
        parts.append("M" + body + ("Z" if closed else ""))
    return "".join(parts)


def _attrs(values: Mapping[str, Any]) -> str:
    return "".join(f" {key}={quoteattr(str(value))}" for key, value in values.items()
                   if value is not None)


def _layer_attrs(layer: Layer) -> Dict[str, str]:
    return {"id": layer.id, "inkscape:groupmode": "layer", "inkscape:label": layer.label}


def _star(x: float, y: float, radius: float) -> np.ndarray:
    angles = np.radians(-90.0 + np.arange(10) * 36.0)
    radii = np.where(np.arange(10) % 2 == 0, radius, radius * 0.45)
    return np.column_stack([x + radii * np.cos(angles), y + radii * np.sin(angles)])


def _svg_item(item: Any, out: List[str], defs: List[str], indent: str) -> None:
    if isinstance(item, Area):
        if not item.rings:
            return
        out.append(f"{indent}<path" + _attrs({
            "id": item.id, "inkscape:label": item.label, "fill": item.fill,
            "fill-opacity": None if item.opacity >= 1 else f"{item.opacity:.2f}",
            "fill-rule": "evenodd",
            "stroke": item.stroke or "none",
            "stroke-width": _number(item.stroke_width) if item.stroke else None,
            "stroke-linejoin": "round" if item.stroke else None,
            "d": path_data(item.rings, True)}) + "/>")
    elif isinstance(item, Lines):
        if not item.lines:
            return
        out.append(f"{indent}<path" + _attrs({
            "id": item.id, "inkscape:label": item.label, "fill": "none", "stroke": item.stroke,
            "stroke-width": _number(item.width),
            "stroke-opacity": None if item.opacity >= 1 else f"{item.opacity:.2f}",
            "stroke-linecap": "round", "stroke-linejoin": "round",
            "stroke-dasharray": None if not item.dash else f"{_number(item.dash[0])} {_number(item.dash[1])}",
            "d": path_data(item.lines, item.closed)}) + "/>")
    elif isinstance(item, Mark):
        common = {"id": item.id, "inkscape:label": item.label, "fill": item.fill,
                  "stroke": item.stroke, "stroke-width": _number(item.stroke_width)}
        if item.shape == "square":
            half = item.size
            out.append(f"{indent}<rect" + _attrs({**common, "x": _number(item.x - half),
                                                  "y": _number(item.y - half),
                                                  "width": _number(2 * half),
                                                  "height": _number(2 * half)}) + "/>")
        elif item.shape == "star":
            out.append(f"{indent}<path" + _attrs({**common, "stroke-linejoin": "round",
                                                  "d": path_data([_star(item.x, item.y, item.size)], True)}) + "/>")
        else:
            out.append(f"{indent}<circle" + _attrs({**common, "cx": _number(item.x), "cy": _number(item.y),
                                                    "r": _number(item.size)}) + "/>")
    elif isinstance(item, Label):
        attrs = {"id": item.id, "font-family": SERIF, "font-size": _number(item.size),
                 "fill": item.fill,
                 "font-style": "italic" if item.italic else None,
                 "font-weight": "bold" if item.bold else None,
                 "letter-spacing": _number(item.spacing) if item.spacing else None,
                 "text-anchor": item.anchor if item.anchor != "start" else None}
        text = escape(item.text)
        if item.path is not None:
            guide = f"{item.id}-path"
            defs.append(f'    <path id={quoteattr(guide)} d={quoteattr(path_data([item.path], False))}/>')
            out.append(f"{indent}<text" + _attrs({**attrs, "text-anchor": "middle"}) + ">"
                       f'<textPath xlink:href="#{guide}" href="#{guide}" startOffset="50%">'
                       f"{text}</textPath></text>")
        else:
            out.append(f"{indent}<text" + _attrs({**attrs, "x": _number(item.x),
                                                  "y": _number(item.y)}) + f">{text}</text>")


def _svg_layer(layer: Layer, out: List[str], defs: List[str], depth: int) -> None:
    indent = "  " * depth
    out.append(f"{indent}<g" + _attrs(_layer_attrs(layer)) + ">")
    out.append(f"{indent}  <title>{escape(layer.label)}</title>")
    for item in layer.items:
        _svg_item(item, out, defs, indent + "  ")
    for sub in layer.sublayers:
        if not sub.empty():
            _svg_layer(sub, out, defs, depth + 1)
    out.append(f"{indent}</g>")


def to_svg(document: VectorMap) -> str:
    """SVG 1.1 with Inkscape layers; plain attributes, no stylesheet."""
    body: List[str] = []
    defs: List[str] = []
    for layer in document.layers:
        _svg_layer(layer, body, defs, 1)
    head = [
        '<?xml version="1.0" encoding="UTF-8" standalone="no"?>',
        '<svg xmlns="http://www.w3.org/2000/svg"'
        ' xmlns:xlink="http://www.w3.org/1999/xlink"'
        ' xmlns:inkscape="http://www.inkscape.org/namespaces/inkscape"'
        ' xmlns:sodipodi="http://sodipodi.sourceforge.net/DTD/sodipodi-0.dtd"'
        f' version="1.1" width="{_number(document.width_mm)}mm" height="{_number(document.height_mm)}mm"'
        f' viewBox="0 0 {_number(document.width_pt)} {_number(document.height_pt)}">',
        f"  <title>{escape(document.title)}</title>",
        f"  <desc>{escape(document.description)}</desc>",
        '  <sodipodi:namedview id="namedview" inkscape:document-units="mm" pagecolor="#ffffff"/>',
        "  <defs>",
        *defs,
        "  </defs>",
    ]
    return "\n".join(head + body + ["</svg>", ""])


# ---------------------------------------------------------------------------
# Writing PDF
# ---------------------------------------------------------------------------

def to_pdf(document: VectorMap) -> bytes:
    """A one-page vector PDF: paths stay paths, names stay selectable text.

    PDF has no layers here; the order is the SVG's, and every name is a real
    text object in an embedded TrueType font. A name set along a line in the
    SVG is set straight along that line's middle here.
    """
    import logging

    import matplotlib
    from matplotlib.backends.backend_pdf import FigureCanvasPdf
    from matplotlib.collections import LineCollection
    from matplotlib.figure import Figure
    from matplotlib.patches import Circle, PathPatch, Polygon, Rectangle
    from matplotlib.path import Path as MplPath

    logging.getLogger("matplotlib.font_manager").setLevel(logging.ERROR)
    width, height = document.width_pt, document.height_pt
    with matplotlib.rc_context({"pdf.fonttype": 42, "pdf.compression": 6,
                                "svg.fonttype": "none"}):
        figure = Figure(figsize=(width / 72.0, height / 72.0), dpi=72)
        FigureCanvasPdf(figure)
        axes = figure.add_axes((0, 0, 1, 1))
        axes.set_xlim(0, width)
        axes.set_ylim(height, 0)
        axes.axis("off")
        z = [0]

        def order() -> int:
            z[0] += 1
            return z[0]

        def draw(item: Any) -> None:
            if isinstance(item, Area) and item.rings:
                vertices, codes = [], []
                for ring in item.rings:
                    vertices.extend(ring.tolist())
                    vertices.append(ring[0].tolist())
                    codes.extend([MplPath.MOVETO] + [MplPath.LINETO] * (len(ring) - 1)
                                 + [MplPath.CLOSEPOLY])
                patch = PathPatch(MplPath(vertices, codes), facecolor=item.fill,
                                  alpha=None if item.opacity >= 1 else item.opacity,
                                  edgecolor=item.stroke or "none",
                                  linewidth=item.stroke_width if item.stroke else 0,
                                  joinstyle="round", zorder=order())
                axes.add_patch(patch)
            elif isinstance(item, Lines) and item.lines:
                segments = [np.vstack([line, line[:1]]) if item.closed else line for line in item.lines]
                collection = LineCollection(
                    segments, colors=item.stroke, linewidths=item.width, alpha=item.opacity,
                    capstyle="round", joinstyle="round",
                    linestyles=[(0, item.dash)] if item.dash else "solid", zorder=order())
                axes.add_collection(collection)
            elif isinstance(item, Mark):
                style = dict(facecolor=item.fill, edgecolor=item.stroke,
                             linewidth=item.stroke_width, zorder=order())
                if item.shape == "square":
                    axes.add_patch(Rectangle((item.x - item.size, item.y - item.size),
                                             2 * item.size, 2 * item.size, **style))
                elif item.shape == "star":
                    axes.add_patch(Polygon(_star(item.x, item.y, item.size), closed=True, **style))
                else:
                    axes.add_patch(Circle((item.x, item.y), item.size, **style))
            elif isinstance(item, Label):
                x, y, angle = item.x, item.y, 0.0
                if item.path is not None and len(item.path) >= 2:
                    x, y, angle = _midpoint_angle(item.path)
                axes.text(x, y, item.text, fontsize=item.size, color=item.fill,
                          family=PDF_SERIF, style="italic" if item.italic else "normal",
                          weight="bold" if item.bold else "normal",
                          ha={"start": "left", "end": "right"}.get(item.anchor, "center"),
                          va="baseline" if item.path is None else "center",
                          rotation=angle, rotation_mode="anchor", zorder=order())

        def walk(layer: Layer) -> None:
            for item in layer.items:
                draw(item)
            for sub in layer.sublayers:
                walk(sub)

        for layer in document.layers:
            walk(layer)
        buffer = io.BytesIO()
        figure.savefig(buffer, format="pdf", metadata={
            "Title": document.title, "Subject": document.description,
            "Creator": "CartoVox"})
    return buffer.getvalue()


def _midpoint_angle(path: np.ndarray) -> Tuple[float, float, float]:
    """The middle of a line and its direction there, in screen degrees."""
    delta = np.diff(path, axis=0)
    lengths = np.hypot(delta[:, 0], delta[:, 1])
    total = float(lengths.sum())
    if total <= 0:
        return float(path[0, 0]), float(path[0, 1]), 0.0
    cumulative = np.concatenate([[0.0], np.cumsum(lengths)])
    middle = total / 2.0
    x = float(np.interp(middle, cumulative, path[:, 0]))
    y = float(np.interp(middle, cumulative, path[:, 1]))
    reach = total * 0.25
    ax, ay = np.interp(middle - reach, cumulative, path[:, 0]), np.interp(middle - reach, cumulative, path[:, 1])
    bx, by = np.interp(middle + reach, cumulative, path[:, 0]), np.interp(middle + reach, cumulative, path[:, 1])
    # Sheet y runs down; matplotlib's rotation is counter-clockwise on screen.
    angle = -math.degrees(math.atan2(by - ay, bx - ax))
    if angle > 90:
        angle -= 180
    elif angle < -90:
        angle += 180
    return x, y, angle


# ---------------------------------------------------------------------------
# Saving
# ---------------------------------------------------------------------------

def export_vector_map(world_dir: str, **options: Any) -> Dict[str, Any]:
    """Write the file under ``exports/`` and say what it is."""
    cleaned = clean_options(**options)
    document = _Builder(world_dir, cleaned).build()
    fmt = cleaned["format"]
    payload = to_svg(document).encode("utf-8") if fmt == "svg" else to_pdf(document)
    directory = os.path.join(world_dir, "exports")
    os.makedirs(directory, exist_ok=True)
    target = os.path.join(directory, f"vector_map.{fmt}")
    handle, temporary = tempfile.mkstemp(dir=directory, suffix=".tmp")
    try:
        with os.fdopen(handle, "wb") as stream:
            stream.write(payload)
        os.replace(temporary, target)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)
    return {"path": target, "format": fmt, "bytes": len(payload),
            "projection": document.projection, "fallback": document.fallback,
            "content_type": "image/svg+xml" if fmt == "svg" else "application/pdf"}

