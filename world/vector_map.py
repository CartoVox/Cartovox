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
is drawn equirectangular and the file says so in its description. The
icosahedron is rebuilt face by face: every shape and line is clipped to each
of its twenty faces on the globe and drawn through that face alone.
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

from .route_kinds import (RAIL_INK, RAIL_KIND_LABELS, RAIL_KINDS, RAIL_SYMBOL, ROAD_KIND_LABELS,
                          ROAD_KINDS, VECTOR_STYLE, WALL_HALO, WALL_HALO_REACH, WALL_INK,
                          WALL_KIND_LABELS, WALL_KINDS, rail_kind, wall_kind, wall_symbol,
                          wall_ticks)
from .sea_basins import land_heights
from .atlas_projections import EXTENTS as ATLAS_EXTENTS, GOODE_LOBES, fraction_box_on_sheet
from .presentation import (BUTTERFLY_IDS, POLYHEDRAL_IDS, PROJECTIONS, forward_fraction,
                           inverse_fraction, projection_base, load_presentation,
                           normalise_projection, seam_breaks, sheet_aspect)
from .ui_text import Text, language, say
from .glyph_fallback import needs_fallback, path_covers, svg_fallback_css
from .windows_safe import replace_file

FORMATS = ("svg", "pdf")

#: A PDF's page edges: the sheet as it is, or set on a larger sheet with
#: 3 mm of bleed, crop marks at the trim and the TrimBox and BleedBox a
#: press reads (the bound atlas's print edges, world/pdf_atlas.py).
EDGES = ("margins", "bleed")
LAND_MODES = ("bands", "biomes", "flat")
DEFAULT_LAND = "bands"
#: Paper long edges in millimetres; the sheet is that wide and as tall as the
#: projection needs, so a Robinson world is not stretched to fill an A-sheet.
#: The sheet's width by paper: ISO, and the US sizes a print shop in North
#: America stocks (Letter and Tabloid landscape, 24 and 36 inch posters).
PAPER_MM = {"a4": 297.0, "a3": 420.0, "a2": 594.0, "a1": 841.0, "a0": 1189.0,
            "letter": 279.4, "tabloid": 431.8, "poster-24": 609.6, "poster-36": 914.4}
#: Exact posters, short side by long side in inches: the page is this size,
#: turned whichever way holds the map larger, and the map, title and key are
#: laid out to fill it (a print shop prints the PDF at the size it says).
POSTER_IN = {"poster-18x24": (18.0, 24.0), "poster-24x36": (24.0, 36.0),
             "poster-27x40": (27.0, 40.0)}
#: An exact sheet the author measures, in inches or millimetres.
CUSTOM_SIZE = "custom"
CUSTOM_MM = (100.0, 2000.0)
PAGE_UNITS = ("in", "mm")
SIZES = tuple(PAPER_MM) + tuple(POSTER_IN) + (CUSTOM_SIZE,)
#: The sheets measured in inches, for saying a size back in the author's units.
INCH_SIZES = frozenset({"letter", "tabloid", "poster-24", "poster-36", *POSTER_IN})
DEFAULT_SIZE = "a3"
PT_PER_MM = 72.0 / 25.4
#: A PDF's colour: as on screen, or separated for a press (world/pdf_cmyk.py).
COLOURS = ("srgb", "cmyk")
#: The least resolution a raster keeps at its printed size, pixels per inch:
#: what a print shop asks of every picture in a poster.
PRINT_DPI = 300.0
#: The shaded relief's two inks: a cool shadow and a warm light, each laid
#: over the land's fills at its own strength (see _Builder.shaded_relief).
RELIEF_SHADOW = (30, 36, 50)
RELIEF_LIGHT = (255, 249, 232)
#: The relief is lit as a wall map's is: one sun from the north-west, 45°
#: up, and a weaker one from the west so a ridge running towards the sun
#: still shows both its sides.
RELIEF_AZIMUTH = 315.0
RELIEF_ALTITUDE = 45.0
#: The slope, in degrees after exaggeration, that the world's steepest land
#: (RELIEF_STEEP_SHARE of it is steeper) is drawn at. The exaggeration is
#: found per world from its own slopes, so a world of gentle hills on a
#: coarse grid and one of sheer ranges on a fine one both shade their
#: mountains strongly and leave their plains near clear.
RELIEF_STEEP_DEG = 55.0
RELIEF_STEEP_SHARE = 0.02
#: The strongest each ink is laid (0-1). A shadow at full strength is the
#: shadow ink itself; the light is held lower, a sheen rather than a white.
RELIEF_SHADOW_MAX = 0.82
RELIEF_LIGHT_MAX = 0.5
#: How the strengths rise: under 1 lifts the middle slopes, so hills read as
#: well as the steepest faces.
RELIEF_CURVE = 0.8
#: Lowland relief is laid this much weaker than the highest ground's (aerial
#: perspective, as Swiss and Japanese wall maps draw it): plains stay clear.
RELIEF_LOWLAND = 0.55
#: Rows of the relief worked at once: a 24 x 36 inch poster's relief is
#: some 50 million pixels, never held as more than a band of floats.
RELIEF_BAND_ROWS = 256
#: (id, label, on by default), bottom to top.
LAYERS: Tuple[Tuple[str, str, bool], ...] = (
    ("ocean", "Ocean", True),
    ("sea-depths", "Sea depths", True),
    ("land", "Land", True),
    # The World map's light over the land, one raster at the print's resolution.
    ("shaded-relief", "Shaded relief", False),
    # Thematic views, each traced from the saved fields; off unless ticked.
    ("geology", "Bedrock geology", False),
    ("soils", "Soils", False),
    ("climate", "Köppen climate", False),
    ("resources", "Resource provinces", False),
    ("floodplains", "Floodplains", False),
    ("lakes", "Lakes", True),
    ("realm-fills", "Realm fills", False),
    ("realm-borders", "Realm borders", True),
    ("contours", "Elevation contours", False),
    ("coastline", "Coastline", True),
    ("rivers", "Rivers", True),
    ("deltas", "Deltas", False),
    ("currents", "Ocean currents", False),
    ("winds", "Prevailing winds", False),
    ("routes", "Roads and sea lanes", True),
    ("railways", "Railways", True),
    ("river_services", "River services", True),
    ("walls", "Walls", True),
    ("graticule", "Graticule", True),
    ("settlements", "Settlements", True),
    ("harbours", "Harbours", False),
    ("places-of-power", "Places of power", True),
    ("pins", "Story pins", True),
    ("labels", "Labels", True),
    ("soundings", "Soundings", False),
    ("deposits", "Deposits", False),
    ("frame", "Frame", True),
    ("key", "Map key and scale", True),
)
LAYER_IDS = tuple(layer for layer, _label, _on in LAYERS)
DEFAULT_LAYERS = tuple(layer for layer, _label, on in LAYERS if on)
LAYER_LABELS = {layer: label for layer, label, _on in LAYERS}
#: Looks the whole sheet can be set up in. "wall" is a printed wall map
#: (DM2): height tints in a wall map's colours, strong relief, ranked names
#: whose density grows with the paper, graticule labels round the edge, an
#: elevation scale and globe insets in the key.
STYLES = ("standard", "wall", "sea-chart")
DEFAULT_STYLE = "standard"
#: The wall map's layers when none are asked for: the standard sheet's, with
#: the relief on and the places of power left to the author to tick.
WALL_LAYERS = tuple(layer for layer in LAYER_IDS
                    if (layer in DEFAULT_LAYERS and layer != "places-of-power")
                    or layer == "shaded-relief")
SEA_CHART_LAYERS = ("ocean", "sea-depths", "land", "lakes", "coastline", "routes",
                    "graticule", "harbours", "labels", "soundings", "frame", "key")
CHART_INK = "#223c53"
CHART_LANE_INK = "#993768"
#: The print looks' graticule when the World map grid does not set one.
WALL_GRATICULE_STEP = 15.0
#: Height tints as a wall map prints them: lowland greens through tans and
#: browns to pale peaks; (lowest metres, colour) per band, low to high.
WALL_LAND_BANDS = (
    (0.0, "#78ac6e"), (100.0, "#96be78"), (200.0, "#b9d18e"), (500.0, "#dfdca2"),
    (1000.0, "#e8cd92"), (1500.0, "#d8b37b"), (2000.0, "#c39668"), (3000.0, "#a98263"),
    (4000.0, "#bfab9c"), (5000.0, "#ddd5ce"), (6000.0, "#f6f4f1"),
)
#: Sea depths, deepest first: (lowest metres, colour) per band.
WALL_SEA_BANDS = (
    (-11000.0, "#6b97c4"), (-6000.0, "#7ea6cf"), (-4000.0, "#93b6d9"),
    (-2000.0, "#a7c6e3"), (-1000.0, "#b9d5ec"), (-200.0, "#cce3f2"),
)
#: A wall map's realm border: its width (as width_of takes it) and its dash
#: and dot, in widths of the line.
WALL_BORDER_WIDTH = 0.85
WALL_BORDER_DASH = (6.0, 2.6, 1.2, 2.6)
#: The pale edge a wall map's names stand on, over relief and lines.
WALL_TEXT_HALO = "#fbf9f3"
#: Wall-map type and symbols grow with the square root of the sheet, not
#: with its width, so a poster holds many more names than an A3 sheet at a
#: size read from a step back.
WALL_TYPE_POWER = 0.5

#: The wall map's tint scale's two captions.
SEA_CAPTION = "Sea depth in metres"
LAND_CAPTION = "Land height in metres"

#: Which season's winds the wind layer draws; "annual" is the year's mean.
WIND_SEASONS = ("annual", "midwinter", "spring", "midsummer", "autumn")
DEFAULT_WIND_SEASON = "annual"

SERIF = "Georgia, 'Times New Roman', Times, serif"
# The PDF embeds its font, so it uses a face that ships with CartoVox under a
# licence that allows embedding (DejaVu Serif, bundled with Matplotlib, the
# face the bound atlas uses too) rather than whatever serif the author's
# system has: a system font's embedding terms are the font vendor's, not
# ours to promise. The SVG only names its fonts, so it can ask for Georgia.
PDF_SERIF = ["DejaVu Serif"]
#: A sans face for sheets set like a transit diagram (world/schematic_map.py):
#: Helvetica's family in the SVG, DejaVu Sans (bundled the same way) in the PDF.
SANS = "'Helvetica Neue', Helvetica, Arial, sans-serif"
PDF_SANS = ["DejaVu Sans"]
INK = "#2b2621"
COAST_INK = "#3a332b"
BORDER_INK = "#a84a3e"
ROAD_INK = "#7a4a2a"
LANE_INK = "#3d5f7a"
CANAL_INK = "#4fb3d9"
POWER_INK = "#6d28d9"
RANGE_INK = "#5a4632"
WATER_TEXT = "#2f5f80"
SALT_PAN = "#e2ded0"
CONTOUR_INK = "#6b5a48"
FLOODPLAIN = "#c9ad62"
WIND_INK = "#2b2621"
#: A story pin the author gave no icon or colour is drawn in the World map's
#: Author landmarks colour, with a flag.
PIN_ICON = "flag"
PIN_COLOUR = "#e57b6f"
#: A pin's disc radius in points on an A3 sheet.
PIN_RADIUS = 3.6
#: Deposit symbols by mineral group.
DEPOSIT_SHAPES = {"metals": "square", "gems": "diamond", "other": "circle"}
#: Arrows sit on a lattice this many degrees apart (about 16 points on any sheet).
ARROW_STEP_DEG = 5.0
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
    dash: Optional[Tuple[float, ...]] = None
    closed: bool = False
    #: "round", or "butt" for a railway's ties.
    cap: str = "round"
    #: The dash is in points on the sheet, in the PDF as in the SVG (the PDF
    #: writer would otherwise scale it by the line's width).
    exact_dash: bool = False


@dataclass
class Mark:
    id: str
    label: str
    shape: str          # square, circle, ring, star, diamond, triangle
    x: float
    y: float
    size: float
    fill: str
    stroke: str
    stroke_width: float


@dataclass
class Pin:
    """A story pin: the author's icon (world/pin_icons.py) in white on a
    coloured disc of radius ``size`` points."""
    id: str
    label: str
    icon: str
    x: float
    y: float
    size: float
    fill: str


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
    sans: bool = False
    #: A pale edge round the letters (a wall map's names over relief).
    halo: Optional[str] = None
    face: Optional[str] = None
    outline: float = 1.0
    plate_opacity: float = 0.0
    plate_width: float = 0.0


@dataclass
class Picture:
    """A raster under the vector layers (the polyhedral map's look on screen),
    as PNG bytes stretched over a box of the sheet."""
    id: str
    label: str
    png: bytes
    x: float
    y: float
    width: float
    height: float


@dataclass
class Shade:
    """Shaded relief over a box of the sheet, painted when it is written.

    Two inks, a shadow and a light, each laid at its own strength per pixel
    (``paint`` gives the strength, 0-255, and which ink, a band of rows at a
    time), so the fills underneath show through: shadow over a band colour is
    that colour multiplied darker, as the World map shades its relief. It is
    drawn ``dpi`` pixels to the inch of its printed box; a writer that needs
    fewer asks ``paint`` for fewer.
    """
    id: str
    label: str
    x: float
    y: float
    width: float
    height: float
    dpi: float
    paint: Any = field(repr=False, compare=False)
    shadow: Tuple[int, int, int] = RELIEF_SHADOW
    light: Tuple[int, int, int] = RELIEF_LIGHT

    def pixels(self, dpi: Optional[float] = None) -> Tuple[int, int]:
        """Columns and rows at ``dpi`` (the shade's own by default), rounded
        up so the resolution is never under what was asked."""
        dpi = self.dpi if dpi is None else float(dpi)
        return (max(1, int(math.ceil(self.width / 72.0 * dpi - 1e-6))),
                max(1, int(math.ceil(self.height / 72.0 * dpi - 1e-6))))

    def bands(self, columns: int, rows: int):
        """(top row, strength uint8, light bool) for every band of rows."""
        for top in range(0, rows, RELIEF_BAND_ROWS):
            bottom = min(rows, top + RELIEF_BAND_ROWS)
            strength, light = self.paint(columns, rows, top, bottom)
            yield top, strength, light

    def rgba(self, columns: int, rows: int) -> np.ndarray:
        """The shade as one RGBA picture, for a writer that takes only those."""
        out = np.zeros((rows, columns, 4), dtype=np.uint8)
        shadow, light = np.array(self.shadow, np.uint8), np.array(self.light, np.uint8)
        for top, strength, lit in self.bands(columns, rows):
            band = out[top:top + len(strength)]
            band[..., :3] = np.where(lit[..., None], light, shadow)
            band[..., 3] = strength
        return out

    def png(self, columns: int, rows: int) -> bytes:
        """The shade as a palette PNG: 128 strengths of each ink, one byte a
        pixel, so a poster's relief stays a size an editor opens."""
        from PIL import Image
        index = np.zeros((rows, columns), dtype=np.uint8)
        for top, strength, lit in self.bands(columns, rows):
            index[top:top + len(strength)] = (strength >> 1) + np.where(lit, 128, 0).astype(np.uint8)
        picture = Image.frombytes("P", (columns, rows), index.tobytes())
        del index
        palette = np.concatenate([np.tile(np.array(self.shadow, np.uint8), (128, 1)),
                                  np.tile(np.array(self.light, np.uint8), (128, 1))])
        picture.putpalette(palette.ravel().tolist())
        alphas = np.tile(np.arange(128, dtype=np.uint8) * 2, 2)
        buffer = io.BytesIO()
        picture.save(buffer, format="PNG", compress_level=6, transparency=alphas.tobytes())
        return buffer.getvalue()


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
    #: Whether the page is exactly the size asked for (a poster), or only as
    #: wide (the paper widths, whose height follows the map).
    exact: bool = False
    #: "landscape", "portrait" or "square": how the sheet stands.
    orientation: str = ""


def walk_items(layers: Iterable[Layer]):
    """Every item of the layers and their sublayers, bottom to top."""
    for layer in layers:
        yield from layer.items
        yield from walk_items(layer.sublayers)


def shift_layers(layers: Iterable[Layer], dx: float, dy: float) -> None:
    """Move everything drawn by (dx, dy) points, in place."""
    offset = np.array([dx, dy])
    for item in walk_items(layers):
        if isinstance(item, Area):
            item.rings = [ring + offset for ring in item.rings]
        elif isinstance(item, Lines):
            item.lines = [line + offset for line in item.lines]
        else:
            item.x += dx
            item.y += dy
            if isinstance(item, Label) and item.path is not None:
                item.path = item.path + offset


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
                 box: Tuple[float, float, float, float], tolerance: float,
                 solid: Any = None):
        # A flat sheet opened about its own central meridian is the plain
        # sheet turned by it: cut and drawn about the meridian on top of any
        # turn asked for.
        from .presentation import split_meridian
        projection, meridian = split_meridian(projection)
        self.projection = projection
        self.centre = _wrap_lon(float(centre_lon or 0.0) + meridian)
        self.box = box
        self.tolerance = tolerance
        self.curved = projection != "equirectangular"
        # Clip paths on the sphere before flattening each face into the net.
        self.solid = None
        base = projection_base(projection)
        self.butterfly = base in BUTTERFLY_IDS
        if base in POLYHEDRAL_IDS:
            from .presentation import polyhedral_shape
            self.solid = solid if solid is not None else polyhedral_shape(projection)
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

    # -- polyhedral faces ----------------------------------------------

    def _fraction_to_sheet(self, fx: np.ndarray, fy: np.ndarray) -> np.ndarray:
        left, top, width, height = self.box
        return np.column_stack([left + fx * width, top + fy * height])

    def _net_to_sheet(self, xy: np.ndarray) -> np.ndarray:
        normalise = self.solid.to_fraction
        return self._fraction_to_sheet(*normalise(xy[:, 0], xy[:, 1]))

    def _face_to_sheet(self, index: int, piece: np.ndarray) -> np.ndarray:
        face = self.solid.faces[index]
        net = np.column_stack(face.place(*face.plane(piece))) if self.butterfly else face.to_net(piece)
        return self._net_to_sheet(net)

    def _sphere_points(self, degrees: np.ndarray) -> np.ndarray:
        from .icosahedral import cartesian
        points = cartesian(degrees[:, 0], degrees[:, 1])
        return points if self.butterfly else self.solid.turn(points)

    def _faceted(self, points: np.ndarray, closed: bool) -> List[np.ndarray]:
        """A ring or line in degrees, clipped to each face, as sheet paths."""
        from .icosahedral import clip_line_to_faces, clip_ring_to_faces
        points = np.asarray(points, dtype=np.float64)
        if closed and len(points) >= 2 and np.allclose(points[0], points[-1]):
            points = points[:-1]
        if len(points) < (3 if closed else 2):
            return []
        if not closed:
            dense = densify(unwrap_longitudes(points), 1.0)
            turned = self._sphere_points(dense)
            return [self._face_to_sheet(face, piece)
                    for face, piece in clip_line_to_faces(self.solid, turned)]
        # A ring in degrees is a shape on the plane of longitude and latitude,
        # not always one on the globe: the ocean's outline runs up one side
        # of the date line and down the other, which on the globe is the same
        # meridian twice. Cut into tiles 60° square first, each tile is a
        # true shape inside one hemisphere, and clipping it to a face on the
        # globe is then exact.
        out = []
        for west in range(-180, 180, 60):
            column = _band_ring(points, 0, float(west), float(west + 60))
            if column is None or len(column) < 3:
                continue
            for south in (-90.0, -30.0, 30.0):
                tile = _band_ring(column, 1, south, south + 60.0)
                if tile is None or len(tile) < 3:
                    continue
                dense = densify(tile, 1.0, closed=True)
                turned = self._sphere_points(dense)
                out.extend(self._face_to_sheet(face, piece)
                           for face, piece in clip_ring_to_faces(self.solid, turned))
        return out

    def _atlas_pieces(self, points: np.ndarray, closed: bool) -> List[np.ndarray]:
        """Clip in geographic space, then draw each boundary in its own lobe."""
        from .atlas_projections import forward
        points = np.array(points, dtype=np.float64, copy=True) if closed else unwrap_longitudes(points)
        if len(points) < (3 if closed else 2):
            return []
        points[:, 0] -= self.centre
        boxes = GOODE_LOBES if self.projection == "goode-homolosine" else ((-90, 90, -90, 90, 0),)
        xmax, ymax = ATLAS_EXTENTS[self.projection]
        out = []
        for k, _, _ in self._windows(points[:, 0].min(), points[:, 0].max()):
            relative = points - [360 * k, 0]
            for index, (west, east, south, north, _) in enumerate(boxes):
                if not closed and north == 0 and np.all(relative[:, 1] >= 0):
                    continue  # The equator belongs to the northern lobes.
                if closed:
                    clipped = _band_ring(relative, 0, west, east)
                    if clipped is not None:
                        clipped = _band_ring(clipped, 1, south, north)
                    pieces = [] if clipped is None else [clipped]
                else:
                    pieces = [part for column in _band_line(relative, 0, west, east)
                              for part in _band_line(column, 1, south, north)]
                for piece in pieces:
                    lon, lat = np.radians(densify(piece, 1.0, closed=closed)).T
                    x, y = forward(self.projection, lon, lat, lobe=index)
                    out.append(self._fraction_to_sheet((x / xmax + 1) / 2, (1 - y / ymax) / 2))
        return out

    def sheet_lines(self, line: np.ndarray) -> List[np.ndarray]:
        """A line in degrees as the unsimplified sheet paths it is drawn as."""
        if self.solid is not None:
            return self._faceted(line, closed=False)
        if self.projection in ("orthographic", "goode-homolosine"):
            return self._atlas_pieces(line, closed=False)
        return [self.to_sheet(piece) for piece in self.cut_line(line)]

    def sheet_rings(self, ring: np.ndarray) -> List[np.ndarray]:
        if self.solid is not None:
            return self._faceted(ring, closed=True)
        if self.projection in ("orthographic", "goode-homolosine"):
            return self._atlas_pieces(ring, closed=True)
        return [self.to_sheet(piece, closed=True) for piece in self.cut_ring(ring)]

    def point(self, lon: float, lat: float) -> Tuple[float, float]:
        if self.solid is not None:
            fx, fy = self.solid.forward([float(lon)], [float(lat)])
            sx, sy = self._fraction_to_sheet(fx, fy)[0]
            return float(sx), float(sy)
        if self.projection == "gott" and abs(float(lat)) < 1e-9:
            lat = 1e-9
        turned = _wrap_lon(float(lon) - self.centre)
        x, y = self.to_sheet(np.array([[turned, float(lat)]]))[0]
        return float(x), float(y)

    def inverse(self, fx: np.ndarray, fy: np.ndarray
                ) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
        """Fractions of the map's box to (longitude, latitude, on the world),
        the world's own longitudes: the turn the sheet is drawn with undone."""
        fx = np.asarray(fx, dtype=np.float64)
        fy = np.asarray(fy, dtype=np.float64)
        if self.solid is not None:
            lon, lat, valid = self.solid.inverse(fx, fy)
            return np.asarray(lon, np.float64), np.asarray(lat, np.float64), np.asarray(valid, bool)
        lon, lat, valid = inverse_fraction(self.projection, fx, fy)
        lon = (np.asarray(lon, np.float64) + self.centre + 180.0) % 360.0 - 180.0
        lat = np.asarray(lat, np.float64)
        valid = np.asarray(valid, bool) & (np.abs(lat) <= self.lat_limit + 1e-9)
        return lon, lat, valid

    def visible(self, lat: float, lon: Optional[float] = None) -> bool:
        if lon is not None and self.projection == "orthographic" and abs(_wrap_lon(lon - self.centre)) > 90:
            return False
        return abs(float(lat)) <= self.lat_limit + 1e-9

    def whole(self, box: Tuple[float, float, float, float]) -> bool:
        """Whether a name's box stands on one piece of a butterfly's or the
        icosahedron's sheet: read along its top, middle and bottom, no point
        lies in the gap between two lobes and no two neighbours lie on faces
        the sheet has parted, however narrow the gap. Always on other sheets."""
        left, top, width, height = self.box
        x0, y0, x1, y1 = box
        if self.projection in ATLAS_EXTENTS:
            return fraction_box_on_sheet(self.projection, ((x0 - left) / width, (y0 - top) / height,
                                                           (x1 - left) / width, (y1 - top) / height))
        if projection_base(self.projection) not in POLYHEDRAL_IDS:
            return True
        if projection_base(self.projection) == "dymaxion":
            # A triangle is convex: all four corners inside it are sufficient
            # to keep the entire name on the same printed panel.
            corners = np.array([[(x-left)/width, (y-top)/height]
                                for x in (x0, x1) for y in (y0, y1)])
            for tri in self.solid.outlines():
                sides = np.roll(tri, -1, axis=0) - tri
                offsets = corners[:, None, :] - tri
                if np.all(sides[:, 0]*offsets[:, :, 1] - sides[:, 1]*offsets[:, :, 0] <= 1e-10):
                    return True
            return False
        xs = np.linspace(x0, x1, max(3, int(math.ceil((x1 - x0) / width * 600.0)) + 1))
        for y in (y0, (y0 + y1) / 2.0, y1):
            fx = (xs - left) / width
            fy = np.full_like(fx, (y - top) / height)
            lon, lat, valid = inverse_fraction(self.projection, fx, fy)
            if not np.all(valid) or seam_breaks(self.projection, lon, lat).any():
                return False
        return True

    def rings(self, rings: Iterable[np.ndarray], *, min_area: float = 0.0,
              orient: Optional[bool] = None) -> List[np.ndarray]:
        """Rings in degrees to simplified sheet rings. ``orient`` True winds
        outers positive, False winds holes negative, None keeps the winding."""
        out = []
        for ring in rings:
            for piece in self.sheet_rings(ring):
                sheet = simplify(piece, self.tolerance, True)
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
            for piece in self.sheet_lines(line):
                sheet = simplify(piece, self.tolerance, False)
                if len(sheet) < 2:
                    continue
                if min_length and _length(sheet) < min_length:
                    continue
                out.append(sheet)
        return out

    def butterfly_edges(self) -> List[np.ndarray]:
        """Edges that have no neighbour on the flattened butterfly net."""
        edges = {}
        for face in self.solid.faces:
            for a, b in zip(face.outline, np.roll(face.outline, -1, axis=0)):
                key = tuple(sorted((tuple(a.round(9)), tuple(b.round(9)))))
                if key in edges:
                    del edges[key]
                else:
                    edges[key] = np.array([a, b])
        return [self._net_to_sheet(edge) for edge in edges.values()]

    def outline_rings(self) -> List[np.ndarray]:
        """The whole world's edge on the sheet, as filled rings."""
        if self.solid is not None:
            return [self._net_to_sheet(face.outline if self.butterfly else face.net)
                    for face in self.solid.faces]
        if self.projection == "orthographic":
            angle = np.radians(np.arange(360))
            return [self._fraction_to_sheet((1 + np.cos(angle)) / 2, (1 + np.sin(angle)) / 2)]
        if self.projection == "goode-homolosine":
            ring = np.array([[-180, -90], [-180, 90], [180, 90], [180, -90]])
            return self._atlas_pieces(ring + [self.centre, 0], closed=True)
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


def sample_cells(field: np.ndarray, lon: np.ndarray, lat: np.ndarray) -> np.ndarray:
    """A grid field read bilinearly between cell centres at degrees, round
    the date line and held at the poles (the tracer's cell geometry)."""
    rows, columns = field.shape
    x = ((np.asarray(lon, np.float64) + 180.0) / 360.0 * columns - 0.5) % columns
    y = np.clip((90.0 - np.asarray(lat, np.float64)) / 180.0 * rows - 0.5, 0.0, rows - 1.0)
    x0 = np.floor(x)
    y0 = np.floor(y)
    tx = (x - x0).astype(np.float32)
    ty = (y - y0).astype(np.float32)
    x0 = x0.astype(np.intp) % columns
    x1 = (x0 + 1) % columns
    y0 = y0.astype(np.intp)
    y1 = np.minimum(y0 + 1, rows - 1)
    upper = field[y0, x0] * (1.0 - tx) + field[y0, x1] * tx
    lower = field[y1, x0] * (1.0 - tx) + field[y1, x1] * tx
    return upper * (1.0 - ty) + lower * ty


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

#: The graticule's spacings in degrees, as the World map grid offers them.
GRATICULE_STEPS = (1.0, 2.0, 5.0, 10.0, 15.0, 30.0)
GRATICULE_STEP = 30.0


def clean_options(*, projection: Any = None, centre_lon: Any = 0.0, land: Any = None,
                  layers: Any = None, size: Any = None, fmt: Any = "svg",
                  wind_season: Any = None, graticule_step: Any = None,
                  edges: Any = None, realm_palette: Any = None, page_width: Any = None,
                  page_height: Any = None, page_unit: Any = None,
                  colour: Any = None, style: Any = None, lang: Any = None) -> Dict[str, Any]:
    """Validated choices; raises ValueError with an author-facing reason.

    ``size`` is a paper width (the height follows the map), an exact poster,
    or "custom" with ``page_width`` and ``page_height`` in ``page_unit``
    ("in" or "mm"); ``colour`` is a PDF's, "srgb" or "cmyk". ``style`` is
    the look of the whole sheet: "standard", or "wall" for a printed wall
    map, whose layers, land and graticule default to its own.
    """
    style = str(style or DEFAULT_STYLE).strip().lower()
    if style not in STYLES:
        raise ValueError(Text("Choose the standard sheet, wall map or sea chart."))
    wall = style == "wall"
    sea_chart = style == "sea-chart"
    if (wall or sea_chart) and graticule_step in (None, ""):
        graticule_step = WALL_GRATICULE_STEP
    fmt = str(fmt or "svg").strip().lower()
    edges = str(edges or "margins").strip().lower()
    if edges not in EDGES:
        raise ValueError("Choose page edges of margins or bleed")
    # The graticule's spacing: the World map grid's own, when it is on.
    try:
        step = float(graticule_step) if graticule_step not in (None, "") else GRATICULE_STEP
    except (TypeError, ValueError):
        step = -1.0
    if step not in GRATICULE_STEPS:
        raise ValueError("The graticule is drawn every 1, 2, 5, 10, 15 or 30 degrees.")
    wind_season = str(wind_season or DEFAULT_WIND_SEASON).strip().lower()
    if wind_season not in WIND_SEASONS:
        raise ValueError("Winds are drawn for the year or for one of the four seasons.")
    if fmt not in FORMATS:
        raise ValueError("The vector map is written as SVG or PDF.")
    land = str(land or ("flat" if sea_chart else DEFAULT_LAND)).strip().lower()
    if land not in LAND_MODES:
        raise ValueError("Land is filled with elevation bands, biomes or one flat colour.")
    size = str(size or DEFAULT_SIZE).strip().lower()
    if size not in SIZES:
        raise ValueError("The sheet is sized to A4, A3, A2, A1 or A0 paper, US Letter, "
                         "US Tabloid, a 24 or 36 inch poster width, an exact 18 x 24, "
                         "24 x 36 or 27 x 40 inch poster, or a custom size.")
    page_mm: Optional[Tuple[float, float]] = None
    unit = "in" if size in INCH_SIZES else "mm"
    if size in POSTER_IN:
        page_mm = tuple(round(side * 25.4, 3) for side in POSTER_IN[size])
    elif size == CUSTOM_SIZE:
        unit = str(page_unit or "in").strip().lower()
        if unit not in PAGE_UNITS:
            raise ValueError("Give a custom size in inches or millimetres.")
        try:
            sides = [float(page_width), float(page_height)]
        except (TypeError, ValueError):
            raise ValueError("A custom size needs a width and a height.") from None
        sides = [side * (25.4 if unit == "in" else 1.0) for side in sides]
        low, high = CUSTOM_MM
        if not all(math.isfinite(side) and low - 1e-6 <= side <= high + 1e-6 for side in sides):
            raise ValueError("A custom sheet is 100 to 2,000 mm (about 4 to 78 in) on each side.")
        page_mm = (round(sides[0], 3), round(sides[1], 3))
    colour = str(colour or "srgb").strip().lower()
    if colour not in COLOURS:
        raise ValueError("Choose screen colour (sRGB) or print colour (CMYK).")
    if layers is None or layers == "" or layers == []:
        chosen = SEA_CHART_LAYERS if sea_chart else WALL_LAYERS if wall else DEFAULT_LAYERS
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
    from .colour_ramps import clean_realm_palette_id
    chosen_palette = clean_realm_palette_id(realm_palette) if realm_palette not in (None, "") else None
    return {"projection": requested, "centre_lon": _wrap_lon(centre), "land": land,
            "layers": [layer for layer in LAYER_IDS if layer in set(chosen)],
            "size": size, "format": fmt, "wind_season": wind_season, "graticule_step": step,
            # Bleed is a printed page's; an SVG is a drawing.
            "edges": edges if fmt == "pdf" else "margins",
            "realm_palette": chosen_palette,
            # An exact sheet's two sides in millimetres, as given; None for a
            # paper width. The unit is the one the size is said back in.
            "page_mm": page_mm, "page_unit": unit,
            # A press's colour is a printed page's; an SVG is in screen colour.
            "colour": colour if fmt == "pdf" else "srgb", "style": style, "lang": language(lang)}


#: The title band's height per unit of the map's width (6% of an A-sheet
#: whose map is 93% of it), so an exact sheet's title sits as a paper one's.
TITLE_SHARE = 0.06 / 0.93


def _exact_fit(width: float, height: float, aspect: float, titled: bool,
               reserve: float) -> Tuple[float, float, float]:
    """(margin, title band, map width) for an exact sheet: the largest map of
    ``aspect`` that fits with its title above and ``reserve`` points of key
    below it."""
    margin = round(min(width, height) * 0.035, 2)
    room = width - 2.0 * margin
    map_width = min(room, (height - 2.0 * margin - reserve) * aspect)
    title = margin
    if titled:
        titled_width = min(room, (height - margin - reserve) / (TITLE_SHARE + 1.0 / aspect))
        if titled_width * TITLE_SHARE >= margin:
            map_width, title = titled_width, round(titled_width * TITLE_SHARE, 2)
    return margin, title, max(map_width, 1.0)


def sheet_layout(options: Mapping[str, Any], aspect: float, titled: bool,
                 reserve: float = 0.0) -> Dict[str, Any]:
    """The sheet and the map's box on it, in points.

    A paper width is that wide and as tall as the title, the map and a margin
    need (the key grows it later). An exact sheet is its own size, turned
    whichever way holds the larger map, with the map centred across it.
    """
    page_mm = options.get("page_mm")
    if not page_mm:
        width = PAPER_MM[options["size"]] * PT_PER_MM
        margin = round(width * 0.035, 2)
        title_band = round(width * 0.06, 2) if titled else margin
        map_width = width - 2 * margin
        map_height = map_width / aspect
        height = round(title_band + map_height + margin, 2)
        return {"exact": False, "width": width, "height": height, "margin": margin,
                "box": (margin, title_band, map_width, map_height),
                "orientation": "landscape" if width >= height else "portrait"}
    short, long = sorted(float(side) * PT_PER_MM for side in page_mm)
    fits = []
    for orientation, (width, height) in (("landscape", (long, short)), ("portrait", (short, long))):
        margin, title, map_width = _exact_fit(width, height, aspect, titled, reserve)
        fits.append((map_width, orientation, width, height, margin, title))
    # The larger map wins; landscape on a tie, as a world map is drawn.
    map_width, orientation, width, height, margin, title = max(fits, key=lambda fit: fit[0])
    if abs(long - short) < 0.01:
        orientation = "square"
    return {"exact": True, "width": width, "height": height, "margin": margin,
            "box": (round((width - map_width) / 2.0, 2), title, map_width, map_width / aspect),
            "orientation": orientation}


# ---------------------------------------------------------------------------
# Building the document
# ---------------------------------------------------------------------------

def _band_colours(stops: Sequence[Tuple[float, Tuple[int, int, int]]]):
    """(lower bound, upper bound, colour) per band: each band coloured at its middle."""
    from .map_appearance import band_table
    return [(low, high, _hex(colour)) for low, high, colour in band_table(stops)]


_WIDTHS: Dict[Tuple[str, bool], float] = {}


def _measured_width(text: str, bold: bool = False, face: str = "look") -> float:
    """A line's advance at 1 point in the PDF's serif (PDF_SERIF), from the
    font file Matplotlib embeds, remembered."""
    key = (text, bool(bold), face)
    if key not in _WIDTHS:
        from matplotlib.font_manager import FontProperties
        from matplotlib.textpath import TextToPath
        engine = getattr(_measured_width, "engine", None)
        if engine is None:
            engine = _measured_width.engine = TextToPath()
        prop = FontProperties(family=PDF_SERIF, weight="bold" if bold else "normal", size=100.0)
        if face != "look":
            from .atlas import _face_path
            from .map_name_style import FACES
            prop.set_file(_face_path(FACES[face]))
        if len(_WIDTHS) > 50000:
            _WIDTHS.clear()
        _WIDTHS[key] = engine.get_text_width_height_descent(text, prop, ismath=False)[0] / 100.0
    return _WIDTHS[key]


def _wall_stops():
    """The wall map's tints as ramp stops, each band's colour at its middle,
    for whatever reads a colour off the ramp (the flat land, a dry hollow's
    band, the ink that stands out on open water)."""
    def rgb(colour: str) -> Tuple[int, int, int]:
        return tuple(int(colour[i:i + 2], 16) for i in (1, 3, 5))
    land = []
    for index, (low, colour) in enumerate(WALL_LAND_BANDS):
        high = WALL_LAND_BANDS[index + 1][0] if index + 1 < len(WALL_LAND_BANDS) else low + 2000.0
        land.append(((low + high) / 2.0, rgb(colour)))
    land.insert(0, (0.0, land[0][1]))
    sea = []
    for index, (low, colour) in enumerate(WALL_SEA_BANDS):
        high = WALL_SEA_BANDS[index + 1][0] if index + 1 < len(WALL_SEA_BANDS) else 0.0
        sea.append(((low + high) / 2.0, rgb(colour)))
    sea.append((0.0, sea[-1][1]))
    return land, sea


def delta_name(river: str) -> str:
    """"The Nakhlahr" -> "Nakhlahr Delta"; "The Water of Urutai" -> "Delta of the Water of Urutai"."""
    river = str(river).strip()
    if " of " in river:
        return "Delta of " + (("the " + river[4:]) if river[:4].lower() == "the " else river)
    return (river[4:] if river[:4].lower() == "the " else river) + " Delta"


def _format_metres(value: float) -> str:
    return f"{int(round(value)):,} m".replace(",", " ")


def sheet_projection(world_dir: str, options: Mapping[str, Any],
                     presentation: Optional[Mapping[str, Any]] = None) -> Dict[str, Any]:
    """The projection a sheet is drawn in and its turn."""
    from .presentation import (MERIDIAN_PROJECTIONS, split_meridian, viewing_projection,
                               with_world_meridian)
    if presentation is None:
        presentation = load_presentation(world_dir)
    requested = normalise_projection(options.get("projection")
                                     or viewing_projection(world_dir, presentation))
    if options.get("style") == "sea-chart" and projection_base(requested) not in BUTTERFLY_IDS:
        requested = "cahill"
    # A flat sheet asked for by name is drawn about the world's meridian.
    requested = with_world_meridian(world_dir, requested)
    projection, meridian = split_meridian(requested)
    # The flat sheets turn, about the world's meridian and any turn the
    # viewer was showing; the others keep the prime meridian.
    centre = (_wrap_lon(meridian + float(options.get("centre_lon") or 0.0))
              if projection in MERIDIAN_PROJECTIONS else 0.0)
    return {"requested": requested, "projection": projection, "fallback": False,
            "centre": centre}


class _Builder:
    def __init__(self, world_dir: str, options: Mapping[str, Any], *, reserve: float = 0.0,
                 source: Any = None):
        from .map_appearance import band_ramp_stops
        from .render_studio import Source, water_inks

        self.world_dir = world_dir
        self.options = options
        self.source = source if source is not None else Source(world_dir)
        self.shape = self.source.elevation.shape
        presentation = load_presentation(world_dir)
        from .map_name_style import read as read_names
        self.name_style = read_names(presentation)
        sheet = sheet_projection(world_dir, options, presentation)
        self.requested = sheet["requested"]
        self.fallback = sheet["fallback"]
        self.projection = sheet["projection"]
        self.centre = sheet["centre"]
        self.sea_chart = options.get("style") == "sea-chart"
        self.style = "admiralty" if self.sea_chart else presentation["map_style"]
        self.coast_ink = CHART_INK if self.sea_chart else COAST_INK
        #: A printed wall map (STYLES): its own tints, type and furniture.
        self.wall = options.get("style") == "wall"
        # A layer-tint look's bands, so the file and the sheet agree; the
        # wall map's are its own, each band's colour at its middle.
        self.land_stops, self.sea_stops = (_wall_stops() if self.wall
                                           else band_ramp_stops(self.style))
        from . import planet_palette
        self.planet_palette = presentation.get("planet_palette", planet_palette.EARTH)
        if self.planet_palette != planet_palette.EARTH:
            self.land_stops = tuple((height, planet_palette.tint(
                rgb, self.planet_palette, planet_palette.height_material(height)))
                for height, rgb in self.land_stops)
            self.sea_stops = tuple((depth, planet_palette.tint(rgb, self.planet_palette, "ocean"))
                                   for depth, rgb in self.sea_stops)
        self.inks = {key: _hex(value) for key, value in water_inks(self.style, presentation).items()}
        self.layers_on = set(options["layers"])
        self.tracer = Tracer(self.shape)
        self.ids = _unique_ids()
        self.names = self.source.summary.get("names") or {}
        self._elevation_gen = None
        self._surface_gen = None
        self._shore_gen = None

        layout = sheet_layout(options, sheet_aspect(self.projection),
                              "labels" in self.layers_on, reserve)
        self.exact = layout["exact"]
        self.orientation = layout["orientation"]
        self.margin = layout["margin"]
        self.width = layout["width"]
        self.height = layout["height"]
        self.width_mm = self.width / PT_PER_MM if self.exact else PAPER_MM[options["size"]]
        self.height_mm = self.height / PT_PER_MM
        self.box = layout["box"]
        map_width = self.box[2]
        #: How far the map and key run past an exact sheet's foot, less than
        #: nothing while there is room to spare (see build).
        self.overflow = self.box[1] + self.box[3] + self.margin - self.height
        # One unit of type and line: 1.0 on an A3 sheet.
        self.scale = map_width / 1130.0
        # One unit of names and symbols: the sheet's, or on a wall map one
        # that grows more slowly, so a larger sheet holds more names.
        self.type = self.scale ** WALL_TYPE_POWER if self.wall or self.sea_chart else self.scale
        self.mark_scale = self.type if self.wall else self.scale ** 0.8
        # A cell is about this many points across; simplification never
        # moves a line by more than a fraction of one, and never by more
        # than a fifth of a millimetre.
        cell = map_width / self.shape[1]
        self.tolerance = float(np.clip(cell * 0.35, 0.12, 0.2 * PT_PER_MM))
        self.lens = Lens(self.projection, self.centre, self.box, self.tolerance)
        self.min_area = max(0.02, (cell * 0.6) ** 2)
        # A thematic class drops specks under about three cells: a lone cell
        # of one soil inside another is the surrounding soil on paper, and
        # the file stays a size an editor opens quickly.
        self.class_min_area = max(self.min_area, 3.0 * cell ** 2)
        self.cell = cell
        self.occupied: List[Tuple[float, float, float, float]] = []
        self.legends: List[Tuple[Layer, List[Tuple[str, str, str]]]] = []
        #: Keys drawn as a whole rather than as rows: (layer, title, width,
        #: height, draw, first), draw(x, y) giving the items with their top
        #: left at (x, y), placed before the rows of keys when ``first``.
        #: The wall map's elevation scale and globes.
        self.panels: List[Tuple[Layer, str, float, float, Any, bool]] = []
        #: Each settlement's symbol, and on a wall map the places whose names
        #: were set: a town whose name found no room is left off (build).
        self._place_marks: List[Tuple[str, str, Layer, Mark]] = []
        self._named_places: set = set()

    # -- helpers --------------------------------------------------------

    @property
    def elevation_gen(self):
        if self._elevation_gen is None:
            self._elevation_gen = self.tracer.generator(self.source.elevation)
        return self._elevation_gen

    @property
    def shore_gen(self):
        """The heights signed by the saved land, for the coast and the land's
        outline: a dry hollow below the datum is land, not a hole to the sea."""
        heights = land_heights(self.source)
        if heights is self.source.elevation:
            return self.elevation_gen
        if self._shore_gen is None:
            self._shore_gen = self.tracer.generator(heights)
        return self._shore_gen

    @property
    def surface_gen(self):
        """The ground as it is seen, an ice sheet's surface over its bed, for
        the land's height bands and contours; the coast stays the bed's."""
        if self.source.surface is self.source.elevation:
            return self.elevation_gen
        if self._surface_gen is None:
            self._surface_gen = self.tracer.generator(self.source.surface)
        return self._surface_gen

    def polygon_rings(self, polygons: Iterable[List[np.ndarray]],
                      min_area: Optional[float] = None) -> List[np.ndarray]:
        floor = self.min_area if min_area is None else min_area
        rings: List[np.ndarray] = []
        for polygon in polygons:
            outer = self.lens.rings(polygon[:1], min_area=floor, orient=True)
            if not outer:
                continue
            rings.extend(outer)
            rings.extend(self.lens.rings(polygon[1:], min_area=floor, orient=False))
        return rings

    def mask_polygons(self, mask: np.ndarray) -> List[List[np.ndarray]]:
        generator = self.tracer.generator(np.asarray(mask, dtype=np.float64))
        return self.tracer.polygons(generator, 0.5, 2.0)

    def t(self, key: str, **values: Any) -> str:
        return say(Text(key, **values), self.options["lang"])

    def size(self, points: float, minimum: float = 4.0) -> float:
        return round(max(minimum, points * self.type), 2)

    def land_bands(self) -> List[Tuple[float, Optional[float], str]]:
        """(lower bound, upper bound, colour) per land band, low to high."""
        if self.wall and self.planet_palette == "earth":
            return [(low, WALL_LAND_BANDS[i + 1][0] if i + 1 < len(WALL_LAND_BANDS) else None, colour)
                    for i, (low, colour) in enumerate(WALL_LAND_BANDS)]
        return _band_colours(self.land_stops)

    def sea_bands(self) -> List[Tuple[float, Optional[float], str]]:
        """The same for the sea, deepest first, ending with the open water
        above the shallowest band (the sea's own colour under them all)."""
        if self.wall and self.planet_palette == "earth":
            rows = [(low, WALL_SEA_BANDS[i + 1][0] if i + 1 < len(WALL_SEA_BANDS) else 0.0, colour)
                    for i, (low, colour) in enumerate(WALL_SEA_BANDS)]
            return rows + [(0.0, None, WALL_SEA_BANDS[-1][1])]
        return _band_colours(self.sea_stops)

    def width_of(self, points: float, minimum: float = 0.2) -> float:
        return round(max(minimum, points * self.scale ** 0.6), 3)

    # -- layers ---------------------------------------------------------

    def ocean(self) -> Layer:
        layer = Layer(self.ids("Ocean"), "Ocean")
        if "sea-depths" in self.layers_on:
            colour = self.sea_bands()[-1][2]
        else:
            from .map_appearance import FLAT_SEA_DEPTH_M, ramp
            colour = _hex(ramp(np.array([FLAT_SEA_DEPTH_M]), self.sea_stops)[0])
        rings = [simplify(ring, self.tolerance, True) for ring in self.lens.outline_rings()]
        rings = [ring if signed_area(ring) > 0 else ring[::-1] for ring in rings]
        layer.items.append(Area(self.ids("sea"), "Sea", rings, colour))
        return layer

    def sea_depths(self) -> Layer:
        layer = Layer(self.ids("Sea-depths"), "Sea depths")
        bands = self.sea_bands()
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
        top = float(np.nanmax(self.source.surface)) + 1.0
        bands = self.land_bands()
        if mode != "bands":
            from .map_appearance import ramp
            base = _hex(ramp(np.array([300.0]), self.land_stops)[0])
            rings = self.polygon_rings(self.tracer.polygons(self.shore_gen, 0.0, top))
            layer.items.append(Area(self.ids("land"), "Land", rings, base))
            if mode == "biomes":
                layer.sublayers.append(self.biomes())
            else:
                layer.items.extend(self.built_ground())
            return layer
        for low, _high, colour in bands:
            if low >= top:
                continue
            generator = self.shore_gen if low <= 0 else self.surface_gen
            rings = self.polygon_rings(self.tracer.polygons(generator, low, top))
            if not rings:
                continue
            name = "Land" if low <= 0 else f"Land above {_format_metres(low)}"
            layer.items.append(Area(self.ids(name), name, rings, colour))
            if low <= 0:
                layer.items.extend(self.below_sea_land())
        layer.items.extend(self.built_ground())
        return layer

    def relief_tone(self) -> np.ndarray:
        """The relief's tone per cell, -1 (deepest shadow) to 1 (fullest
        light), 0 on flat ground: a wall map's hill shading of the ground
        as it is seen (an ice sheet's surface, not its bed).

        Lit from the north-west (RELIEF_AZIMUTH) with a weaker western fill,
        at an exaggeration found from this world's own slopes: the steepest
        RELIEF_STEEP_SHARE of the land is drawn at RELIEF_STEEP_DEG, so the
        shading is as strong on a coarse grid of gentle hills as on a fine
        one of sheer ranges. The sea is levelled first, so a coast is not
        shaded as a cliff into the deep; lowland tone is weakened towards
        RELIEF_LOWLAND of the highest ground's.
        """
        if getattr(self, "_relief_tone", None) is not None:
            return self._relief_tone
        from .render import hillshade
        from .sphere import Grid
        rows, columns = self.shape
        grid = Grid(int(columns), int(rows), float(self.source.radius_km))
        heights = np.asarray(land_heights(self.source), dtype=np.float64)
        land = heights > 0.0
        ground = np.where(land, np.maximum(np.asarray(self.source.surface, dtype=np.float64), 0.0), 0.0)
        # The ground's slope at no exaggeration, from the same differences
        # the hill light takes (world/render.py _hillshade_cpu).
        dzdx = (np.roll(ground, -1, 1) - np.roll(ground, 1, 1)) / (
            2.0 * np.broadcast_to(grid.dlon_km, ground.shape) * 1000.0)
        dzdy = (grid.roll_y(ground, -1) - grid.roll_y(ground, 1)) / (2.0 * grid.dlat_km * 1000.0)
        gradient = np.hypot(dzdx, dzdy)[land]
        del dzdx, dzdy
        steep = float(np.quantile(gradient, 1.0 - RELIEF_STEEP_SHARE)) if gradient.size else 0.0
        exaggeration = float(np.clip(math.tan(math.radians(RELIEF_STEEP_DEG)) / max(steep, 1e-9),
                                     1.0, 2000.0))
        self.relief_exaggeration = exaggeration
        sun = hillshade(grid, ground, exaggeration, RELIEF_AZIMUTH, RELIEF_ALTITUDE)
        fill = hillshade(grid, ground, exaggeration, RELIEF_AZIMUTH - 45.0, RELIEF_ALTITUDE)
        light = 0.75 * np.asarray(sun, np.float64) + 0.25 * np.asarray(fill, np.float64)
        del sun, fill
        flat = math.sin(math.radians(RELIEF_ALTITUDE))
        tone = np.where(light < flat, (light - flat) / flat, (light - flat) / (1.0 - flat))
        top = float(np.quantile(heights[land], 0.95)) if land.any() else 1.0
        weight = RELIEF_LOWLAND + (1.0 - RELIEF_LOWLAND) * np.clip(heights / max(top, 100.0), 0.0, 1.0)
        tone = np.clip(tone * weight, -1.0, 1.0)
        tone[~land] = 0.0
        self._relief_tone = tone.astype(np.float32)
        return self._relief_tone

    def shaded_relief(self) -> Layer:
        """The land's hill shading as a raster drawn for this sheet:
        PRINT_DPI pixels to the inch of the map's printed box, each pixel
        found on the globe through the sheet's own projection.

        Shadow is the shadow ink laid over the fills at up to
        RELIEF_SHADOW_MAX, light the warm light ink at up to
        RELIEF_LIGHT_MAX, both rising along RELIEF_CURVE (see relief_tone).
        Sea and anything off the world are left clear, so the sea's depths,
        lakes and the paper show as they are.
        """
        layer = Layer(self.ids("Shaded-relief"), "Shaded relief")
        tone = self.relief_tone()
        heights = np.asarray(land_heights(self.source), dtype=np.float32)
        lens = self.lens

        def paint(columns: int, rows: int, top: int, bottom: int):
            fx = (np.arange(columns, dtype=np.float64) + 0.5) / columns
            fy = (np.arange(top, bottom, dtype=np.float64) + 0.5) / rows
            gx, gy = np.meshgrid(fx, fy)
            lon, lat, valid = lens.inverse(gx.ravel(), gy.ravel())
            del gx, gy
            on_land = valid & (sample_cells(heights, lon, lat) > 0.0)
            shade = sample_cells(tone, lon, lat)
            del lon, lat
            lit = shade > 0.0
            amount = np.abs(shade) ** RELIEF_CURVE
            strength = amount * np.where(lit, RELIEF_LIGHT_MAX, RELIEF_SHADOW_MAX)
            strength[~on_land] = 0.0
            shape = (bottom - top, columns)
            return (np.rint(strength * 255.0).astype(np.uint8).reshape(shape),
                    (lit & on_land).reshape(shape))

        left, top, width, height = self.box
        layer.items.append(Shade(self.ids("relief"), "Shaded relief", left, top, width, height,
                                 PRINT_DPI, paint))
        return layer

    def built_ground(self) -> List[Area]:
        """A built island's paved ground in its own colour over the land
        (world/built_islands.py); nothing on a world without one."""
        from .biomes import BIOME_COLORS, BIOME_INDEX
        biome = getattr(self.source, "biome_id", None)
        if biome is None:
            return []
        built = ((np.asarray(biome) == BIOME_INDEX["built_ground"])
                 & (land_heights(self.source) > 0.0))
        if not built.any():
            return []
        rings = self.polygon_rings(self.mask_polygons(built))
        if not rings:
            return []
        name = "Built ground"
        return [Area(self.ids(name), name, rings,
                     _hex(BIOME_COLORS[BIOME_INDEX["built_ground"]]))]

    def below_sea_land(self) -> List[Area]:
        """Dry ground below the sea's level, in its own band over the land."""
        hollow = (np.asarray(self.source.elevation) < 0.0) & (land_heights(self.source) > 0.0)
        if not hollow.any():
            return []
        from .map_appearance import below_sea_land_colour
        rings = self.polygon_rings(self.mask_polygons(hollow))
        if not rings:
            return []
        name = "Land below sea level"
        return [Area(self.ids(name), name, rings, _hex(below_sea_land_colour(self.land_stops)))]

    def biomes(self) -> Layer:
        from .biomes import BIOME_COLORS, BIOME_NAMES, BIOMES
        from .planet_palette import class_colour
        layer = Layer(self.ids("Biomes"), "Biomes")
        biome = np.asarray(self.source.biome_id, dtype=np.int64)
        land = (land_heights(self.source) > 0.0) & ~np.asarray(self.source.lake, dtype=bool)
        present = np.unique(biome[land])
        counts = {int(value): int(((biome == value) & land).sum()) for value in present}
        for value in sorted(counts, key=lambda key: -counts[key]):
            if value < 0 or value >= len(BIOME_COLORS) or counts[value] < 2:
                continue
            rings = self.polygon_rings(self.mask_polygons((biome == value) & land))
            if rings:
                name = str(BIOME_NAMES[value])
                row = {"key": BIOMES[value][0], "value": value, "color": _hex(BIOME_COLORS[value])}
                colour = class_colour("biomes", row, self.planet_palette)
                layer.items.append(Area(self.ids(name), name, rings, colour))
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
        # The reservoirs behind the author's dams, as lakes, and each dam a
        # heavy pale bar across its valley (world/dams.py).
        from .dams import saved_dams, saved_reservoir_mask
        from .walls import wall_segments
        flooded = saved_reservoir_mask(self.world_dir, lake.shape)
        if flooded is not None:
            rings = self.polygon_rings(self.mask_polygons(flooded & ~lake))
            if rings:
                layer.items.append(Area(self.ids("reservoirs"), "Reservoirs", rings, self.inks["lake"],
                                        stroke=self.inks["river"], stroke_width=self.width_of(0.35)))
        for row in saved_dams(self.world_dir):
            sheet = self.lens.lines([np.asarray(run, dtype=np.float64)
                                     for run in wall_segments(row["points"])])
            if not sheet:
                continue
            name = f"Dam: {row.get('name') or 'Dam'}"
            layer.items.append(Lines(self.ids(f"{name} casing"), f"{name} casing", sheet, COAST_INK,
                                     self.width_of(1.8), cap="butt"))
            layer.items.append(Lines(self.ids(name), name, sheet, WALL_HALO, self.width_of(1.0), cap="butt"))
        return layer

    def realm_rows(self) -> List[Dict[str, Any]]:
        if not hasattr(self, "_realm_rows"):
            from .realm_shapes import realm_shapes
            try:
                self._realm_rows = list(realm_shapes(self.world_dir).get("realms") or [])
            except (OSError, ValueError, KeyError):
                self._realm_rows = []
        return self._realm_rows

    def realm_colour(self, row: Mapping[str, Any]) -> str:
        """The realm's map colour: the author's per-nation choice wins, else
        the selected realm palette, else the built-in palette."""
        from .styles import realm_colour
        if not hasattr(self, "_author_colours"):
            from .colour_ramps import realm_palette_colours
            from .nations import author_colours
            self._author_colours = author_colours(self.world_dir)
            self._realm_palette = realm_palette_colours(
                self.world_dir, self.options.get("realm_palette"))
        key = str(row.get("key") or "C1")
        number = int(key[1:]) if key[1:].isdigit() else 1
        return _hex(realm_colour(number - 1, self._author_colours, self._realm_palette))

    def realm_fills(self) -> Layer:
        # Traced from the realm grid the way the borders are, between cell
        # centres, so a fill meets its border instead of stepping round it.
        layer = Layer(self.ids("Realm-fills"), "Realm fills")
        realm = np.asarray(self.source.realm)
        land = land_heights(self.source) > 0.0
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
        if sheet and self.wall:
            # A wall map's border: a dash and a dot, so it is never taken
            # for a road or a river.
            width = self.width_of(WALL_BORDER_WIDTH)
            dash = tuple(round(value * width, 3) for value in WALL_BORDER_DASH)
            layer.items.append(Lines(self.ids("borders"), "Realm borders", sheet, BORDER_INK,
                                     width, opacity=0.95, dash=dash, cap="butt", exact_dash=True))
        elif sheet:
            layer.items.append(Lines(self.ids("borders"), "Realm borders", sheet, BORDER_INK,
                                     self.width_of(0.7), opacity=0.85, dash=None))
        return layer

    def contours(self) -> Layer:
        layer = Layer(self.ids("Elevation-contours"), "Elevation contours")
        top = float(np.nanmax(self.source.surface))
        level = CONTOUR_INTERVAL_M
        while level < top:
            sheet = self.lens.lines(self.tracer.lines(self.surface_gen, level), min_length=2.0)
            if sheet:
                name = f"Contour {_format_metres(level)}"
                layer.items.append(Lines(self.ids(name), name, sheet, CONTOUR_INK,
                                         self.width_of(0.3), opacity=0.7, closed=False))
            level += CONTOUR_INTERVAL_M
        return layer

    def coastline(self) -> Layer:
        layer = Layer(self.ids("Coastline"), "Coastline")
        sheet = self.lens.lines(self.tracer.lines(self.shore_gen, 0.0), min_length=1.0)
        if sheet:
            layer.items.append(Lines(self.ids("coast"), "Coastline", sheet, self.coast_ink,
                                     self.width_of(0.85 if self.sea_chart else 0.6)))
        return layer

    def reaches(self) -> List[Dict[str, Any]]:
        if getattr(self, "_reaches", None) is None:
            self._reaches = saved_reaches(self.world_dir, self.shape, self.source.radius_km)
        return self._reaches

    def rivers(self) -> Layer:
        layer = Layer(self.ids("Rivers"), "Rivers")
        # The rivers the paper's scale calls for, each ended at the coast the
        # sheet traces from the heights (world/river_display.py).
        from .river_display import (basin_threshold_km2, drawn_reaches, drawn_threshold_km2,
                                    ends_in_sea, heights_sea, meet_the_sea, paper_km_per_px)
        map_mm = self.box[2] / PT_PER_MM
        paper = paper_km_per_px(2.0 * math.pi * float(self.source.radius_km) / map_mm)
        reaches = drawn_reaches(self.reaches(), drawn_threshold_km2(paper),
                                basin_km2=basin_threshold_km2(paper))
        is_sea = heights_sea(land_heights(self.source))
        by_order: Dict[int, List[np.ndarray]] = {}
        for reach in reaches:
            order = int(reach.get("stream_order", 1))
            # A reach drawn_reaches cut to the paper's scale holds its course
            # as an array, whose truth is ambiguous; test it for None.
            geometry = reach.get("geometry_xy")
            points = np.asarray(geometry if geometry is not None else [], dtype=np.float64)
            if len(points) < 2:
                continue
            points = meet_the_sea(points, is_sea, 1.0, mouth=ends_in_sea(reach, None),
                                  width=self.shape[1])
            from .river_course import projected_parts
            for part in projected_parts(points, self.shape[1], self.shape[0]):
                part = np.asarray(part)
                by_order.setdefault(order, []).append(
                    cell_degrees(part[:, 0], part[:, 1], self.shape, centred=False))
        for order in sorted(by_order):
            sheet = self.lens.lines(by_order[order], min_length=0.5)
            if sheet:
                name = f"Rivers of order {order}"
                layer.items.append(Lines(self.ids(name), name, sheet, self.inks["river"],
                                         self.width_of(0.25 + 0.3 * order)))
        return layer

    def saved_route_rows(self) -> List[Dict[str, Any]]:
        from .feature_routes import saved_routes
        if not hasattr(self, "_saved_route_rows"):
            try:
                self._saved_route_rows = saved_routes(self.world_dir, self.shape)
            except (OSError, ValueError, KeyError):
                self._saved_route_rows = []
        return self._saved_route_rows

    def routes(self) -> Layer:
        from .render import _chaikin
        layer = Layer(self.ids("Roads-and-sea-lanes"),
                      self.t("Sea lanes") if self.sea_chart else "Roads and sea lanes")
        routes = self.saved_route_rows()
        cities = self.names.get("cities") if isinstance(self.names.get("cities"), dict) else {}
        keyed = set()
        lane = ("sea_lane", self.t("Sea lane") if self.sea_chart else "Sea lane",
                CHART_LANE_INK if self.sea_chart else LANE_INK, (3.0, 2.0))
        kinds = (lane,) if self.sea_chart else (("road", "Road", ROAD_INK, None), lane)
        for kind, label, ink, dash in kinds:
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
                if kind == "road" and route.get("class") in VECTOR_STYLE:
                    # A road of a kind beyond the ranks, under its own symbol.
                    layer.items.extend(self.route_lines(name, sheet, "road", route["class"]))
                    keyed.add(route["class"])
                    continue
                keyed.add(kind)
                scaled = None if dash is None else (dash[0] * self.scale, dash[1] * self.scale)
                width = 0.8 if self.sea_chart else 0.55 if kind == "road" else 0.45
                layer.items.append(Lines(self.ids(name), name, sheet, ink,
                                         self.width_of(width),
                                         opacity=0.9, dash=scaled))
        # The author's canals (world/canals.py): the waterway as drawn, a
        # water-blue line on a dark casing, with the sea lanes that sail it.
        from .canals import saved_canals
        from .walls import wall_segments
        for row in saved_canals(self.world_dir):
            runs = [np.asarray(run, dtype=np.float64) for run in wall_segments(row["points"])]
            sheet = self.lens.lines(runs)
            if not sheet:
                continue
            name = f"Canal: {row.get('name') or 'Canal'}"
            layer.items.append(Lines(self.ids(f"{name} casing"), f"{name} casing", sheet,
                                     COAST_INK, self.width_of(1.3), opacity=0.85))
            layer.items.append(Lines(self.ids(name), name, sheet, CANAL_INK, self.width_of(0.75)))
        if self.sea_chart and "sea_lane" in keyed:
            self._chart_lanes_drawn = True
        # The map key (key) shows a plain road when this layer drew one.
        self._roads_drawn = "road" in keyed
        if keyed & set(VECTOR_STYLE):
            # A key only where a road is more than a road; the ranks share
            # one symbol here, so one row.
            self.legend(layer, ([("route:road:spur", "", "Road")] if "road" in keyed else [])
                        + [(f"route:road:{kind}", "", ROAD_KIND_LABELS[kind])
                           for kind in ROAD_KINDS if kind in keyed and kind in VECTOR_STYLE])
        return layer

    def route_lines(self, name: str, sheet: List[np.ndarray], feature: str,
                    kind: str) -> List[Lines]:
        """One road of a kind beyond the ranks, or one railway, as sheet lines
        (world/route_kinds.py): a railway is its line and the ties across it,
        a wall its stone line and the teeth on one side of it."""
        if feature == "wall":
            line, _length, tooth, _spacing = wall_symbol(kind)
            unit = self.width_of(0.8)
            ink = WALL_INK.get(kind, WALL_INK["great_wall"])
            teeth = [np.array([start, end]) for piece in sheet
                     for start, end in wall_ticks(piece, kind, unit)]
            # The pale edge under the stone line, as on the plates.
            out = [Lines(self.ids(f"{name} edge"), f"{name} edge", sheet, WALL_HALO,
                         round(unit * (line + 2 * WALL_HALO_REACH), 3), opacity=0.75, cap="butt"),
                   Lines(self.ids(name), name, sheet, ink, round(unit * line, 3),
                         opacity=0.95, cap="butt")]
            if teeth:
                out.append(Lines(self.ids(f"{name} teeth"), f"{name} teeth", teeth, ink,
                                 round(unit * tooth, 3), opacity=0.95, cap="butt"))
            return out
        if feature == "river_service":
            from .route_kinds import RIVER_SERVICE_HALO, RIVER_SERVICE_INK, river_service_chevrons
            direction = kind if kind in ("both", "downstream", "upstream") else "both"
            unit = self.width_of(0.8)
            dash = (round(3.6 * self.scale ** 0.6, 3), round(1.8 * self.scale ** 0.6, 3))
            out = [
                Lines(self.ids(f"{name} halo"), f"{name} halo", sheet, RIVER_SERVICE_HALO,
                      round(unit * 1.9, 3), opacity=0.75, cap="round"),
                Lines(self.ids(name), name, sheet, RIVER_SERVICE_INK, round(unit * 0.95, 3),
                      opacity=0.95, dash=dash, cap="round", exact_dash=True),
            ]
            chevrons = [np.array([start, end]) for piece in sheet
                        for start, end in river_service_chevrons(piece, max(6.0, unit * 12.0),
                                                                 max(1.8, unit * 2.8), direction)]
            if chevrons:
                out.append(Lines(self.ids(f"{name} chevrons"), f"{name} chevrons", chevrons,
                                 RIVER_SERVICE_INK, round(unit * 0.8, 3), opacity=0.92, cap="round"))
            return out
        if feature == "railway":
            line, tie, length, gap = RAIL_SYMBOL.get(kind, RAIL_SYMBOL["mainline"])
            return [Lines(self.ids(name), name, sheet, RAIL_INK, self.width_of(line * 0.5),
                          opacity=0.95),
                    Lines(self.ids(f"{name} ties"), f"{name} ties", sheet, RAIL_INK,
                          self.width_of(length * 0.5), opacity=0.95,
                          dash=(round(tie * 0.5 * self.scale ** 0.6, 3),
                                round(gap * 0.5 * self.scale ** 0.6, 3)),
                          cap="butt", exact_dash=True)]
        width, dash, ink, opacity = VECTOR_STYLE[kind]
        scaled = None if dash is None else tuple(round(value * self.scale, 3) for value in dash)
        return [Lines(self.ids(name), name, sheet, ink, self.width_of(width), opacity=opacity,
                      dash=scaled, exact_dash=True)]

    def railways(self) -> Layer:
        """The author's railways, each a line with ties across it."""
        from .feature_routes import drawn_road_name, saved_routes
        from .render import _chaikin
        layer = Layer(self.ids("Railways"), "Railways")
        try:
            routes = [route for route in saved_routes(self.world_dir, self.shape)
                      if route["kind"] == "railway"]
        except (OSError, ValueError, KeyError):
            routes = []
        cities = self.names.get("cities") if isinstance(self.names.get("cities"), dict) else {}
        keyed = set()
        for route in routes:
            cells = np.asarray(route["path"], dtype=np.float64).reshape(-1, 2)
            if len(cells) < 2:
                continue
            degrees = _chaikin(unwrap_longitudes(cell_degrees(cells[:, 1], cells[:, 0], self.shape)),
                               rounds=2)
            sheet = self.lens.lines([degrees])
            if not sheet:
                continue
            kind = rail_kind(route.get("class"))
            name = "Railway: " + drawn_road_name(route.get("name"), route.get("roles"), cities,
                                                 int(route.get("number") or 1), "railway")
            layer.items.extend(self.route_lines(name, sheet, "railway", kind))
            keyed.add(kind)
        if keyed:
            self.legend(layer, [(f"route:railway:{kind}", "", RAIL_KIND_LABELS[kind])
                                for kind in RAIL_KINDS if kind in keyed])
        return layer

    def river_services(self) -> Layer:
        """Recorded navigable river services: haloed teal dashed line with chevrons."""
        from .feature_routes import drawn_road_name, saved_routes
        from .render import _chaikin
        layer = Layer(self.ids("River services"), "River services")
        try:
            routes = [route for route in saved_routes(self.world_dir, self.shape)
                      if route["kind"] == "river_service"]
        except (OSError, ValueError, KeyError):
            routes = []
        if not routes:
            return layer
        cities = self.names.get("cities") if isinstance(self.names.get("cities"), dict) else {}
        drawn_any = False
        for route in routes:
            cells = np.asarray(route["path"], dtype=np.float64).reshape(-1, 2)
            if len(cells) < 2:
                continue
            degrees = _chaikin(unwrap_longitudes(cell_degrees(cells[:, 1], cells[:, 0], self.shape)),
                               rounds=2) if len(cells) > 2 else unwrap_longitudes(
                                   cell_degrees(cells[:, 1], cells[:, 0], self.shape))
            sheet = self.lens.lines([degrees])
            if not sheet:
                continue
            direction = str(route.get("direction") or "both")
            name = "River service: " + drawn_road_name(route.get("name"), route.get("roles"), cities,
                                                       int(route.get("number") or 1), "river_service")
            layer.items.extend(self.route_lines(name, sheet, "river_service", direction))
            drawn_any = True
        if drawn_any:
            self.legend(layer, [("route:river_service:both", "", "River service")])
        return layer

    def walls(self) -> Layer:
        """The author's walls (world/walls.py): the line as drawn, over sea
        and land, its teeth on one side and its name along it."""
        from .walls import saved_walls, wall_segments
        layer = Layer(self.ids("Walls"), "Walls")
        keyed = set()
        for row in saved_walls(self.world_dir):
            kind = wall_kind(row.get("kind"))
            runs = [np.asarray(run, dtype=np.float64) for run in wall_segments(row["points"])]
            sheet = self.lens.lines(runs)
            if not sheet:
                continue
            name = str(row.get("name") or "Wall")
            layer.items.extend(self.route_lines(f"Wall: {name}", sheet, "wall", kind))
            keyed.add(kind)
            self._wall_label(layer, name, max(sheet, key=_length), kind)
        if keyed:
            self.legend(layer, [(f"route:wall:{kind}", "", WALL_KIND_LABELS[kind])
                                for kind in WALL_KINDS if kind in keyed])
        return layer

    def _wall_label(self, layer: Layer, name: str, line: np.ndarray, kind: str) -> None:
        """A wall's name set along it, on the side away from its teeth (the
        right of the way it was drawn), reading left to right."""
        size = self.size(6.0)
        line = np.asarray(line, dtype=np.float64)
        if len(line) < 2:
            return
        need = self._text_width(name, size)
        if _length(line) < need * 1.05:
            line = _extend(line, (need * 1.05 - _length(line)) / 2.0)
        reversed_ = line[-1, 0] < line[0, 0]
        # The right of the way the wall runs, with y downwards: (-uy, ux).
        # Read eastwards the name hangs below the wall, so it stands off a
        # whole line; read westwards it sits above it.
        unit = self.width_of(0.8)
        gap = unit * 1.5 + (size * 0.35 if reversed_ else size * 1.05)
        steps = np.diff(line, axis=0)
        lengths = np.hypot(steps[:, 0], steps[:, 1])
        steps = steps / np.where(lengths > 0, lengths, 1.0)[:, None]
        normals = np.column_stack([-steps[:, 1], steps[:, 0]])
        at_points = np.vstack([normals[:1], (normals[:-1] + normals[1:]) / 2.0, normals[-1:]])
        at_points /= np.maximum(np.hypot(at_points[:, 0], at_points[:, 1]), 1e-9)[:, None]
        path = line + at_points * gap
        if reversed_:
            path = path[::-1]
        path = simplify(path, self.tolerance, False)
        middle = path[len(path) // 2]
        layer.items.append(Label(self.ids(f"wall name {name}"), name, float(middle[0]),
                                 float(middle[1]), size, WALL_INK[kind], anchor="middle",
                                 italic=True, path=path))

    def graticule(self) -> Layer:
        layer = Layer(self.ids("Graticule"), "Graticule")
        step = float(self.options.get("graticule_step") or GRATICULE_STEP)
        meridian = lambda lon: np.column_stack([np.full(181, lon), np.linspace(
            -self.lens.lat_limit, self.lens.lat_limit, 181)])
        parallel = lambda lat: np.column_stack([np.linspace(-180.0, 180.0, 361) + self.centre,
                                                np.full(361, lat)])
        meridians = [meridian(lon) for lon in np.arange(-180.0, 180.0, step)]
        parallels, equator = [], []
        for lat in np.arange(-90.0 + step, 90.0 - step / 2, step):
            if not self.lens.visible(lat):
                continue
            (equator if abs(lat) < 1e-9 else parallels).append(parallel(lat))
        ink = "#3a3530"
        for name, lines, width, opacity in (("Meridians", meridians, 0.3, 0.35),
                                            ("Parallels", parallels, 0.3, 0.35),
                                            ("Equator", equator, 0.45, 0.5)):
            sheet = self.lens.lines(lines)
            if sheet:
                layer.items.append(Lines(self.ids(name), name, sheet, ink, self.width_of(width),
                                         opacity=opacity))
        # The lines the author marked on the World map's grid: the world's
        # tropics and polar circles, and their own, named where they start.
        from .presentation import marked_lines
        for row in marked_lines(self.world_dir):
            if row["axis"] == "lat" and not self.lens.visible(row["value"]):
                continue
            line = parallel(row["value"]) if row["axis"] == "lat" else meridian(row["value"])
            sheet = self.lens.lines([line])
            if not sheet:
                continue
            title = row["name"] or (f"{abs(row['value']):g}° {'N' if row['value'] >= 0 else 'S'}"
                                    if row["axis"] == "lat"
                                    else f"{abs(row['value']):g}° {'E' if row['value'] >= 0 else 'W'}")
            layer.items.append(Lines(self.ids(f"marked {title}"), title, sheet, row["ink"],
                                     self.width_of(0.6), opacity=0.9, dash=(3.0, 2.0)))
            if self.lens.projection in ATLAS_EXTENTS:
                size = self.size(4.5)
                for part in sheet:
                    middle = part[len(part) // 2]
                    spot = self._place(title, *middle, size, 2.0)
                    if spot:
                        layer.items.append(Label(self.ids(f"marked name {title}"), title,
                                                 spot[0], spot[1], size, row["ink"], anchor=spot[2]))
                        break
                continue
            start = sheet[0][0]
            layer.items.append(Label(self.ids(f"marked name {title}"), title, float(start[0]) + 2.0,
                                     float(start[1]) - 1.5, self.size(4.5), row["ink"]))
        if self.wall:
            edge = self.graticule_edge_labels(step)
            if not edge.empty():
                layer.sublayers.append(edge)
        return layer

    def graticule_edge_labels(self, step: float) -> Layer:
        """A wall map's graticule numbered round its edge: each meridian at
        the top and foot of the map, each parallel at its left and right,
        in the margin between the map and the neatline. A projection whose
        poles are points (Mollweide) numbers its meridians along the
        equator instead; the icosahedron and Gott's disks are not numbered."""
        from .presentation import MERIDIAN_PROJECTIONS
        layer = Layer(self.ids("Graticule-labels"), "Graticule labels")
        base = projection_base(self.projection)
        if base not in MERIDIAN_PROJECTIONS or self.solid_sheet() or base in ("orthographic", "goode-homolosine"):
            return layer
        left, top, width, height = self.box
        size = self.size(5.2)
        gap = size * 0.45
        ink = "#3a3530"

        def degrees(value: float, positive: str, negative: str) -> str:
            value = round(float(value), 6)
            if abs(value) < 1e-9 or abs(abs(value) - 180.0) < 1e-9:
                return f"{abs(value):g}°"
            return f"{abs(value):g}°{positive if value > 0 else negative}"

        pointed = base in ("mollweide", "sinusoidal")
        limit = self.lens.lat_limit
        for lon in np.arange(-180.0, 180.0, step):
            # The world's meridian, where the turned sheet draws it.
            turned = _wrap_lon(float(lon) - self.centre)
            if abs(abs(turned) - 180.0) < 1e-6:
                continue        # the sheet's own edge
            text = degrees(_wrap_lon(float(lon)), "E", "W")
            if pointed:
                x, y = self.lens.point(float(lon), 0.0)
                layer.items.append(Label(self.ids(f"meridian {text}"), text, x + gap, y - gap,
                                         size, ink, halo=WALL_TEXT_HALO))
                continue
            for lat, above in ((limit, True), (-limit, False)):
                x, _y = self.lens.point(float(lon), lat)
                y = top - gap if above else top + height + gap + size * 0.72
                layer.items.append(Label(self.ids(f"meridian {text}"), text, x, y, size, ink,
                                         anchor="middle"))
        for lat in np.arange(-90.0 + step, 90.0 - step / 2.0, step):
            if not self.lens.visible(lat):
                continue
            text = degrees(lat, "N", "S")
            west, y = self.lens.point(_wrap_lon(self.centre - 180.0 + 1e-6), float(lat))
            east, _y = self.lens.point(_wrap_lon(self.centre + 180.0 - 1e-6), float(lat))
            baseline = y + size * 0.35
            layer.items.append(Label(self.ids(f"parallel {text}"), text, west - gap, baseline, size,
                                     ink, anchor="end"))
            layer.items.append(Label(self.ids(f"parallel {text}"), text, east + gap, baseline, size,
                                     ink))
        return layer

    def solid_sheet(self) -> bool:
        """Whether the sheet is the icosahedron's net."""
        return self.lens.solid is not None

    # -- thematic views -------------------------------------------------

    def saved(self, name: str) -> Optional[np.ndarray]:
        """One saved field by name; None when this world has none."""
        cache = self.__dict__.setdefault("_saved", {})
        if name not in cache:
            try:
                with np.load(os.path.join(self.world_dir, "world_data.npz"),
                             allow_pickle=False) as data:
                    cache[name] = np.asarray(data[name]) if name in data.files else None
            except (OSError, ValueError):
                cache[name] = None
        return cache[name]

    def dry_land(self) -> np.ndarray:
        return (land_heights(self.source) > 0.0) & ~np.asarray(self.source.lake, dtype=bool)

    def legend(self, layer: Layer, entries: Sequence[Tuple[str, str, str]]) -> None:
        """A key for this layer under the map: (kind, colour, text) per row."""
        if entries:
            self.legends.append((layer, list(entries)))

    def class_areas(self, layer: Layer, values: np.ndarray, names: Sequence[str],
                    colours: Sequence[Sequence[int]], *, skip: Iterable[int] = (),
                    name_of=None) -> None:
        """Each class of a categorical field on land as one filled shape."""
        values = np.asarray(values, dtype=np.int64)
        land = self.dry_land()
        present, counts = np.unique(values[land], return_counts=True)
        skip = set(skip)
        keyed = []
        for value, count in zip(present.tolist(), counts.tolist()):
            if value in skip or value < 0 or value >= len(names) or count < 2:
                continue
            rings = self.polygon_rings(self.mask_polygons((values == value) & land),
                                       self.class_min_area)
            if not rings:
                continue
            name = name_of(value) if name_of else str(names[value])
            colour = _hex(colours[value])
            # Edged in its own colour, so neighbouring classes, each traced
            # and simplified on its own, meet without a hairline between.
            layer.items.append(Area(self.ids(name), name, rings, colour, stroke=colour,
                                    stroke_width=round(self.cell * 0.4, 3)))
            keyed.append(("swatch", colour, name))
        self.legend(layer, keyed)

    def geology(self) -> Layer:
        from .surface import BEDROCK_COLORS, BEDROCK_NAMES
        layer = Layer(self.ids("Bedrock-geology"), "Bedrock geology")
        values = self.saved("bedrock_id")
        if values is not None:
            self.class_areas(layer, values, BEDROCK_NAMES, BEDROCK_COLORS, skip={0})
        return layer

    def soils(self) -> Layer:
        from .surface import SOIL_COLORS, SOIL_NAMES
        layer = Layer(self.ids("Soils"), "Soils")
        values = self.saved("soil_id")
        if values is not None:
            self.class_areas(layer, values, SOIL_NAMES, SOIL_COLORS, skip={0})
        return layer

    def climate(self) -> Layer:
        from .koppen import KOPPEN_CLASSES, classify_saved_world
        layer = Layer(self.ids("Koppen-climate"), "Köppen climate")
        try:
            values = classify_saved_world(self.world_dir)
        except (OSError, ValueError, KeyError):
            return layer
        self.class_areas(layer, values, [row[1] for row in KOPPEN_CLASSES],
                         [row[2] for row in KOPPEN_CLASSES],
                         name_of=lambda value: f"{KOPPEN_CLASSES[value][0]} {KOPPEN_CLASSES[value][1]}")
        return layer

    def resources(self) -> Layer:
        from .resources import RESOURCE_COLORS, RESOURCE_NAMES
        layer = Layer(self.ids("Resource-provinces"), "Resource provinces")
        values = self.saved("resource_primary_id")
        if values is not None:
            # Class 0 is "no dominant prospect": the land shows through.
            self.class_areas(layer, values, RESOURCE_NAMES, RESOURCE_COLORS, skip={0})
        return layer

    def floodplains(self) -> Layer:
        layer = Layer(self.ids("Floodplains"), "Floodplains")
        width = self.saved("floodplain_width_km")
        if width is None:
            return layer
        # Every river cell has some floodplain; the sheet shows the plains at
        # least a quarter of a cell wide, which read as ground, not as a river.
        cell_km = 2.0 * math.pi * float(self.source.radius_km) / self.shape[1]
        mask = (np.asarray(width, dtype=np.float64) >= 0.25 * cell_km) & self.dry_land()
        if int(mask.sum()) >= 2:
            rings = self.polygon_rings(self.mask_polygons(mask))
            if rings:
                layer.items.append(Area(self.ids("floodplain"), "Floodplain", rings,
                                        FLOODPLAIN, opacity=0.8))
                self.legend(layer, [("swatch", FLOODPLAIN, "Floodplain")])
        return layer

    def deltas(self) -> Layer:
        from .deltas import distributaries, scaled_sites, summary_rows
        from .sphere import Grid
        layer = Layer(self.ids("Deltas"), "Deltas")
        records = summary_rows(self.source.summary)
        if not records:
            return layer
        sites, _plain = scaled_sites(self.source.summary, 1, self.shape)
        grid = Grid(self.shape[1], self.shape[0], self.source.radius_km)
        saved_land = self.saved("land")
        land = (np.asarray(saved_land, dtype=bool) if saved_land is not None
                else land_heights(self.source) > 0.0)
        blocked = np.asarray(self.source.lake, dtype=bool) | np.asarray(self.source.salt_pan, dtype=bool)
        channels = Layer(self.ids("Delta-channels"), "Delta channels")
        names = Layer(self.ids("Delta-names"), "Delta names")
        rivers = self.names.get("rivers") if isinstance(self.names.get("rivers"), dict) else {}
        lines = []
        for site in sites:
            for arm in distributaries(grid, land, site, blocked=blocked):
                points = np.asarray(arm, dtype=np.float64)
                lines.append(cell_degrees(points[:, 0], points[:, 1], self.shape, centred=False))
        sheet = self.lens.lines(lines, min_length=0.5)
        if sheet:
            channels.items.append(Lines(self.ids("distributaries"), "Distributaries", sheet,
                                        self.inks["river"], self.width_of(0.45)))
        if "labels" in self.layers_on:
            self._reserve_symbols()
            for record in records:
                river = str(rivers.get(str(record.get("river_id"))) or record.get("river") or "").strip()
                where = self._place_degrees(record)
                if not river or where is None or not self.lens.visible(where[1], where[0]):
                    continue
                text = delta_name(river)
                x, y = self.lens.point(*where)
                size = self.size(5.0)
                spot = self._place(text, x, y, size, 2.5 * self.scale)
                if spot:
                    names.items.append(Label(self.ids(f"delta name {text}"), text, spot[0], spot[1],
                                             size, WATER_TEXT, anchor=spot[2], italic=True))
        layer.sublayers.extend([channels, names])
        if not channels.empty():
            self.legend(layer, [("line", self.inks["river"], "Delta channel")])
        return layer

    def _arrow_samples(self, u: np.ndarray, v: np.ndarray, mask: np.ndarray
                       ) -> List[Tuple[float, float, float, float]]:
        """(lon, lat, east, north): block means on an even lattice."""
        rows, cols = self.shape
        u = np.asarray(u, dtype=np.float64)
        v = np.asarray(v, dtype=np.float64)
        mask = np.asarray(mask, dtype=bool) & np.isfinite(u) & np.isfinite(v)
        step = ARROW_STEP_DEG
        out = []
        for lat in np.arange(90.0 - step / 2.0, -90.0, -step):
            if abs(lat) > 80.0 or not self.lens.visible(lat):
                continue
            r0 = int(round((90.0 - (lat + step / 2.0)) * rows / 180.0))
            r1 = max(r0 + 1, int(round((90.0 - (lat - step / 2.0)) * rows / 180.0)))
            # Fewer arrows towards the poles, so they stay about as far apart.
            count = max(1, int(round(360.0 / (step / max(math.cos(math.radians(lat)), 0.2)))))
            for index in range(count):
                c0 = int(round(index * cols / count))
                c1 = max(c0 + 1, int(round((index + 1) * cols / count)))
                block = mask[r0:r1, c0:c1]
                if block.mean() < 0.5:
                    continue
                lon = -180.0 + (index + 0.5) * 360.0 / count
                out.append((lon, float(lat), float(u[r0:r1, c0:c1][block].mean()),
                            float(v[r0:r1, c0:c1][block].mean())))
        return out

    def _arrow_lines(self, samples: Sequence[Tuple[float, float, float, float]]
                     ) -> List[np.ndarray]:
        """Shaft and head per sample; longer is faster, calm water draws none."""
        if not samples:
            return []
        speeds = np.array([math.hypot(east, north) for _lon, _lat, east, north in samples])
        reference = float(np.percentile(speeds, 90)) or 1.0
        per_degree = self.box[2] / 360.0
        spacing = ARROW_STEP_DEG * per_degree
        nudge = 0.25
        out: List[np.ndarray] = []
        for (lon, lat, east, north), speed in zip(samples, speeds):
            if not self.lens.visible(lat, lon) or speed < 0.15 * reference:
                continue
            target_lat = lat + north / speed * nudge
            target_lon = lon + east / speed * nudge / max(math.cos(math.radians(lat)), 0.05)
            x0, y0 = self.lens.point(lon, lat)
            x1, y1 = self.lens.point(target_lon, target_lat)
            dx, dy = x1 - x0, y1 - y0
            reach = math.hypot(dx, dy)
            if not 1e-9 < reach <= nudge * per_degree * 12.0:
                continue        # across the seam or a cut
            dx, dy = dx / reach, dy / reach
            length = spacing * 0.85 * float(np.clip(speed / reference, 0.3, 1.0))
            tail = np.array([x0 - dx * length / 2, y0 - dy * length / 2])
            tip = np.array([x0 + dx * length / 2, y0 + dy * length / 2])
            head = min(length * 0.4, spacing * 0.22)
            back = tip - np.array([dx, dy]) * head
            side = np.array([-dy, dx]) * head * 0.5
            if self.lens.projection in ATLAS_EXTENTS:
                bounds = np.vstack([tail, tip, back + side, back - side])
                if not self.lens.whole((*bounds.min(axis=0), *bounds.max(axis=0))):
                    continue
            out.append(np.vstack([tail, tip]))
            out.append(np.vstack([back + side, tip, back - side]))
        return out

    def currents(self) -> Layer:
        layer = Layer(self.ids("Ocean-currents"), "Ocean currents")
        u, v = self.saved("current_u"), self.saved("current_v")
        if u is None or v is None:
            return layer
        sea = (self.source.elevation <= 0.0) & ~np.asarray(self.source.lake, dtype=bool)
        lines = self._arrow_lines(self._arrow_samples(u, v, sea))
        if lines:
            ink = self.current_ink()
            layer.items.append(Lines(self.ids("current-arrows"), "Currents", lines, ink,
                                     self.width_of(0.55), opacity=0.9))
            # A pale arrow is keyed on a patch of its sea, or the paper hides it.
            from .map_appearance import ramp
            sea = _hex(ramp(np.array([-2000.0]), self.sea_stops)[0])
            self.legend(layer, [(f"arrow:{sea}", ink, "Ocean current; longer is faster")])
        return layer

    def winds(self) -> Layer:
        season = self.options.get("wind_season") or DEFAULT_WIND_SEASON
        title = "Prevailing winds" if season == "annual" else f"{season.capitalize()} winds"
        layer = Layer(self.ids("Prevailing-winds"), title)
        prefix = "wind" if season == "annual" else f"season_{season}_wind"
        u, v = self.saved(f"{prefix}_u"), self.saved(f"{prefix}_v")
        if u is None or v is None:
            return layer
        lines = self._arrow_lines(self._arrow_samples(u, v, np.ones(self.shape, dtype=bool)))
        if lines:
            layer.items.append(Lines(self.ids("wind-arrows"), title, lines, WIND_INK,
                                     self.width_of(0.5), opacity=0.85))
            what = "the year" if season == "annual" else season
            self.legend(layer, [("arrow", WIND_INK, f"Wind over {what}; longer is stronger")])
        return layer

    def deposit_rows(self) -> List[Dict[str, Any]]:
        if hasattr(self, "_deposits"):
            return self._deposits
        from .deposits import world_deposits
        try:
            records = world_deposits(self.world_dir).get("deposits") or []
        except (OSError, ValueError, KeyError, TypeError):
            records = []
        rows = []
        for record in records:
            try:
                lon, lat = float(record["lon"]), float(record["lat"])
            except (KeyError, TypeError, ValueError):
                continue
            if not self.lens.visible(lat, lon):
                continue
            x, y = self.lens.point(lon, lat)
            rows.append({"x": x, "y": y, "mineral": str(record.get("mineral") or ""),
                         "name": str(record.get("mineral_name") or record.get("mineral") or ""),
                         "label": str(record.get("name") or record.get("label") or ""),
                         "group": str(record.get("group") or "other")})
        self._deposits = rows
        return rows

    def deposits(self) -> Layer:
        from .deposits import MINERALS_BY_ID
        layer = Layer(self.ids("Deposits"), "Deposits")
        rows = self.deposit_rows()
        if not rows:
            return layer
        self._reserve_symbols()
        marks = Layer(self.ids("Deposit-symbols"), "Deposit symbols")
        names = Layer(self.ids("Deposit-names"), "Deposit names")
        size = round(1.5 * self.scale ** 0.8, 2)
        keyed: Dict[str, Tuple[str, str, str]] = {}
        for row in rows:
            colour = str((MINERALS_BY_ID.get(row["mineral"]) or {}).get("colour") or INK)
            shape = DEPOSIT_SHAPES.get(row["group"], "circle")
            marks.items.append(Mark(self.ids(f"deposit {row['label'] or row['name']}"),
                                    row["label"] or row["name"], shape, row["x"], row["y"],
                                    size, colour, INK, self.width_of(0.25)))
            keyed.setdefault(row["mineral"], (f"mark:{shape}", colour, row["name"]))
        if "labels" in self.layers_on:
            text_size = self.size(4.0)
            for row in rows:
                spot = self._place(row["name"], row["x"], row["y"], text_size, 2.2 * self.scale)
                if spot:
                    names.items.append(Label(self.ids(f"deposit name {row['name']}"), row["name"],
                                             spot[0], spot[1], text_size, INK, anchor=spot[2]))
        layer.sublayers.extend([marks, names])
        self.legend(layer, sorted(keyed.values(), key=lambda entry: entry[2]))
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
        from .nations import settlement_roles
        roles = settlement_roles(summary.get("names") or {})
        for group, prefix, base_tier in (("cradles", "C", "capital"),
                                    ("secondary_centres", "s", "city"),
                                    ("towns", "t", "town")):
            for index, entry in enumerate(summary.get(group) or [], start=1):
                if not isinstance(entry, Mapping):
                    continue
                where = self._place_degrees(entry)
                if where is None or not self.lens.visible(where[1], where[0]):
                    continue
                identifier = f"{prefix}{index}"
                name = cities.get(identifier) or entry.get("name") or ""
                x, y = self.lens.point(*where)
                tier = roles.get(identifier, base_tier).lower()
                if self.wall:
                    # A wall map ranks by what a place is now: the seat of
                    # a realm, a city (a regional centre or a founding
                    # hearth that holds no realm), or a town.
                    tier = ("capital" if identifier in self.capital_ids()
                            else "town" if tier == "town" else "city")
                rows.append({"id": identifier, "name": str(name), "tier": tier, "x": x, "y": y,
                             "suitability": float(entry.get("suitability") or 0.0)})
        # Towns are thinned so symbols do not touch: the most suitable first.
        kept: List[Dict[str, Any]] = []
        gap = 9.0 * self.scale
        limit = int(self.width / 9.0)
        if self.wall:
            # As many towns as the paper holds at a size read from a step
            # back: one to about every 4,000 square type units of map.
            gap = 6.5 * self.type
            limit = int(self.box[2] * self.box[3] / (4000.0 * self.type ** 2))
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

    def capital_ids(self) -> frozenset:
        """The name-registry ids of the realms' seats (world/nations.py)."""
        if getattr(self, "_capital_ids", None) is None:
            ids = set()
            try:
                from .nations import nation_rows
                for row in nation_rows(self.world_dir).get("nations") or []:
                    capital = (row.get("capital") or {}).get("id") if isinstance(row, Mapping) else None
                    if isinstance(capital, str) and ":" in capital:
                        ids.add(capital.split(":", 1)[1])
            except (OSError, ValueError, KeyError, TypeError):
                # No saved realm map to read: each founding hearth is still
                # its realm's seat, as nations.py counts them.
                ids = {f"C{index}" for index, _row in
                       enumerate(self.source.summary.get("cradles") or [], start=1)}
            self._capital_ids = frozenset(ids)
        return self._capital_ids

    def settlements(self) -> Layer:
        layer = Layer(self.ids("Settlements"), "Settlements")
        tiers = {"capital": Layer(self.ids("Capitals"), "Capitals"),
                 "city": Layer(self.ids("Cities"), "Cities"),
                 "town": Layer(self.ids("Towns"), "Towns")}
        for row in self.settlement_rows():
            tier = row["tier"]
            size = {"capital": 2.6, "city": 2.0, "town": 1.3}[tier] * self.mark_scale
            shape = {"capital": "square", "city": "circle", "town": "ring"}[tier]
            fill = "#ffffff" if tier == "town" else INK
            mark = Mark(
                self.ids(f"{tier} {row['name'] or row['id']}"), row["name"] or row["id"], shape,
                row["x"], row["y"], round(size, 2), fill,
                "#ffffff" if tier != "town" else INK, self.width_of(0.4 if tier != "town" else 0.35))
            tiers[tier].items.append(mark)
            self._place_marks.append((row["id"], tier, tiers[tier], mark))
        layer.sublayers.extend(tiers[key] for key in ("capital", "city", "town"))
        return layer

    def underworld_rows(self) -> List[Dict[str, Any]]:
        """Author-edited Underworld places on the sheet, so the vector export
        follows the Underworld editor. A world without an edits file draws
        none and its sheet stays as it was."""
        if hasattr(self, "_underworld"):
            return self._underworld
        rows: List[Dict[str, Any]] = []
        try:
            from . import underworld_edits
            if underworld_edits.active(self.world_dir):
                from .underworld import named_places, world_underworld
                records, _grids = world_underworld(self.world_dir, write_cache=False)
                for row in named_places(records):
                    if not row.get("name") or row.get("lat") is None or row.get("lon") is None:
                        continue
                    lat, lon = float(row["lat"]), float(row["lon"])
                    if not (math.isfinite(lat) and math.isfinite(lon)) or not self.lens.visible(lat, lon):
                        continue
                    x, y = self.lens.point(lon, lat)
                    rows.append({"id": f"underworld_{row['id']}", "name": str(row["name"]),
                                 "kind": row.get("kind"), "group": row.get("group"),
                                 "source": row.get("source"), "x": x, "y": y})
        except (OSError, ValueError, KeyError, TypeError):
            rows = []
        self._underworld = rows
        return rows

    def power_rows(self) -> List[Dict[str, Any]]:
        powers = self.names.get("powers") if isinstance(self.names.get("powers"), dict) else {}
        rows = []
        for index, entry in enumerate(self.source.summary.get("places_of_power") or [], start=1):
            if not isinstance(entry, Mapping):
                continue
            where = self._place_degrees(entry)
            if where is None or not self.lens.visible(where[1], where[0]):
                continue
            x, y = self.lens.point(*where)
            rows.append({"id": f"P{index}", "x": x, "y": y, "lon": where[0], "lat": where[1],
                         "name": str(powers.get(f"P{index}") or entry.get("name") or f"Place of power {index}")})
        return rows

    def places_of_power(self) -> Layer:
        layer = Layer(self.ids("Places-of-power"), "Places of power")
        for row in self.power_rows():
            layer.items.append(Mark(self.ids(f"power {row['name']}"), row["name"], "star",
                                    row["x"], row["y"], round(3.2 * self.scale ** 0.8, 2),
                                    "#8b5cf6", "#3b0764", self.width_of(0.35)))
        for row in self.underworld_rows():
            layer.items.append(Mark(self.ids(f"underworld {row['name']}"), row["name"], "diamond",
                                    row["x"], row["y"], round(2.8 * self.scale ** 0.8, 2),
                                    "#7b61a8", "#2e1b4d", self.width_of(0.35)))
        return layer

    def pin_rows(self) -> List[Dict[str, Any]]:
        """The author's story pins on the sheet, with the icon and colour each
        was given on the World map."""
        if hasattr(self, "_pins"):
            return self._pins
        from .manifest import read_json
        from .pin_icons import clean_colour, clean_icon
        overrides = read_json(os.path.join(self.world_dir, "overrides.json"), {}) or {}
        rows = []
        for index, item in enumerate(overrides.get("custom_pois") or [], start=1):
            if not isinstance(item, Mapping):
                continue
            try:
                lon, lat = float(item["lon"]), float(item["lat"])
            except (KeyError, TypeError, ValueError):
                continue
            if not (math.isfinite(lon) and math.isfinite(lat)) or not self.lens.visible(lat, lon):
                continue
            x, y = self.lens.point(lon, lat)
            rows.append({"id": str(item.get("id") or f"author_pin_{index}"),
                         "name": str(item.get("name") or f"Story pin {index}"),
                         "icon": clean_icon(item.get("icon")) or PIN_ICON,
                         "colour": clean_colour(item.get("colour")) or PIN_COLOUR,
                         "x": x, "y": y})
        self._pins = rows
        return rows

    def pins(self) -> Layer:
        layer = Layer(self.ids("Story-pins"), "Story pins")
        # Settlements and places first, so a pin's name keeps off them too.
        self._reserve_symbols()
        radius = round(PIN_RADIUS * self.scale ** 0.8, 2)
        size = round(7.0 * self.scale, 2)
        for row in self.pin_rows():
            layer.items.append(Pin(self.ids(f"pin {row['name']}"), row["name"], row["icon"],
                                   row["x"], row["y"], radius, row["colour"]))
            self.occupied.append((row["x"] - radius, row["y"] - radius,
                                  row["x"] + radius, row["y"] + radius))
        if "labels" in self.layers_on:
            for row in self.pin_rows():
                spot = self._place(row["name"], row["x"], row["y"], size, radius + 1.2 * self.scale)
                if spot:
                    layer.items.append(Label(self.ids(f"pin name {row['name']}"), row["name"],
                                             spot[0], spot[1], size, INK, anchor=spot[2],
                                             italic=True))
        return layer

    # -- labels ---------------------------------------------------------

    def _fits(self, box: Tuple[float, float, float, float]) -> bool:
        left, top, width, height = self.box
        if box[0] < left or box[2] > left + width or box[1] < top or box[3] > top + height:
            return False
        if any(box[0] < other[2] and box[2] > other[0] and box[1] < other[3]
               and box[3] > other[1] for other in self.occupied):
            return False
        return self.lens.whole(box)

    def name_size(self, points: float) -> float:
        return self.size(points) * (self.name_style["scale"] / 100)

    def style_names(self, target: Layer) -> None:
        from .map_name_style import OUTLINE, background_alpha
        opacity = background_alpha(self.name_style)
        for item in walk_items([target]):
            if not isinstance(item, Label):
                continue
            face = self.name_style["font"]
            if face != "look":
                item.face = face
                item.italic = face == "italic"
            item.outline = OUTLINE[self.name_style["outline"]]
            if opacity:
                item.plate_opacity = opacity
                item.plate_width = self._text_width(item.text, item.size, item.spacing, bold=item.bold)

    def _text_width(self, text: str, size: float, spacing: float = 0.0, caps: bool = False,
                    bold: bool = False) -> float:
        """A name's width in points. A wall map measures it in the face the
        PDF embeds (its names are packed close, so a guess would let them
        touch); the standard sheet keeps its guess."""
        # A builder made for measuring alone has no world's name style.
        face = getattr(self, "name_style", {}).get("font", "look")
        single_face = getattr(self, "projection", "").startswith("dymaxion")
        if self.wall or face != "look" or single_face:
            bold = bold or single_face  # allow room for bold realm and settlement names
            return (_measured_width(text, bold, face) * size * 1.03
                    + max(0, len(text) - 1) * spacing)
        return len(text) * size * (0.62 if caps else 0.5) + max(0, len(text) - 1) * spacing

    def _place(self, text: str, x: float, y: float, size: float, offset: float,
               *, force: bool = False, spacing: float = 0.0, caps: bool = False,
               bold: bool = False) -> Optional[Tuple[float, float, str]]:
        width = self._text_width(text, size, spacing, caps, bold)
        ascent, descent = size * 0.72, size * 0.25
        options = (
            (x + offset, y + size * 0.35, "start"),
            (x - offset, y + size * 0.35, "end"),
            (x, y - offset - descent, "middle"),
            (x, y + offset + ascent, "middle"),
        )
        if self.wall:
            # A dense sheet tries the four corners too, as a cartographer
            # sets a name up or down beside its place.
            lean = offset * 0.75
            options += ((x + lean, y - lean - descent, "start"), (x + lean, y + lean + ascent, "start"),
                        (x - lean, y - lean - descent, "end"), (x - lean, y + lean + ascent, "end"))
        for tx, ty, anchor in options:
            left = tx if anchor == "start" else tx - width if anchor == "end" else tx - width / 2
            box = (left, ty - ascent, left + width, ty + descent)
            if self._fits(box):
                self.occupied.append(box)
                return tx, ty, anchor
        if force and not self.projection.startswith("dymaxion"):
            tx, ty, anchor = options[0]
            self.occupied.append((tx, ty - ascent, tx + width, ty + descent))
            return options[0]
        return None

    def _centred(self, text: str, x: float, y: float, size: float, *, spacing: float = 0.0,
                 caps: bool = False, force: bool = False, bold: bool = False) -> bool:
        width = self._text_width(text, size, spacing, caps, bold)
        box = (x - width / 2, y - size * 0.72, x + width / 2, y + size * 0.25)
        if force or self._fits(box):
            self.occupied.append(box)
            return True
        return False

    def _reserve_symbols(self) -> None:
        """Symbols first, so no name sits on a place. Once, before any name."""
        if getattr(self, "_reserved", False):
            return
        self._reserved = True
        if "settlements" in self.layers_on:
            for row in self.settlement_rows():
                r = 2.6 * self.scale
                if self.wall:
                    r = {"capital": 2.9, "city": 2.3, "town": 1.6}[row["tier"]] * self.mark_scale
                self.occupied.append((row["x"] - r, row["y"] - r, row["x"] + r, row["y"] + r))
        if "places-of-power" in self.layers_on:
            for row in self.power_rows():
                r = 3.2 * self.scale
                self.occupied.append((row["x"] - r, row["y"] - r, row["x"] + r, row["y"] + r))
        for row in self.underworld_rows():
            r = 3.2 * self.scale
            self.occupied.append((row["x"] - r, row["y"] - r, row["x"] + r, row["y"] + r))
        if "key" in self.layers_on:
            # The scale bar's corner (scale_bar), so no name runs under it,
            # and the north arrow's (north_arrow).
            left, top, width, height = self.box
            text = self.size(6.0)
            self.occupied.append((left + width * 5 / 6 - text * 3, top + height - text * 4.5,
                                  left + width, top + height))
            if self.wall:
                self.occupied.append((left + width - text * 4.6, top,
                                      left + width, top + text * 9.2))
        if "deposits" in self.layers_on:
            for row in self.deposit_rows():
                r = 1.6 * self.scale
                self.occupied.append((row["x"] - r, row["y"] - r, row["x"] + r, row["y"] + r))

    def harbours(self) -> Layer:
        title = self.t("Harbours")
        layer = Layer(self.ids("Harbours"), title)
        route_ends = {role for route in self.saved_route_rows() if route["kind"] == "sea_lane"
                      for role in route.get("roles", [])}
        cities = self.names.get("cities") if isinstance(self.names.get("cities"), dict) else {}
        radius = 2.8 * self.mark_scale
        harbours = []
        for group, prefix in (("cradles", "C"), ("secondary_centres", "s"), ("towns", "t")):
            for index, row in enumerate(self.source.summary.get(group) or [], start=1):
                identifier = f"{prefix}{index}"
                if not isinstance(row, Mapping) or not (row.get("port") or identifier in route_ends):
                    continue
                where = self._place_degrees(row)
                if where is None or not self.lens.visible(where[1], where[0]):
                    continue
                x, y = self.lens.point(*where)
                name = str(cities.get(identifier) or row.get("name") or "")
                harbours.append((identifier not in route_ends, not bool(name), x, y, name))
        kept = []
        for _off_route, _unnamed, x, y, name in sorted(harbours):
            if any(math.hypot(x - xx, y - yy) < 3 * radius for xx, yy, _ in kept):
                continue
            kept.append((x, y, name))
            self.occupied.append((x - radius, y - radius, x + radius, y + radius))
            layer.items.append(Mark(self.ids("harbour"), name or self.t("Harbour"), "ring",
                                    x, y, radius, "#fbfcfb", CHART_INK, self.width_of(0.9)))
        self._chart_harbours_drawn = bool(kept)
        if "labels" in self.layers_on:
            size = self.size(7.0)
            for x, y, name in kept:
                if name and (spot := self._place(name, x, y, size, 1.4 * radius)):
                    layer.items.append(Label(self.ids("harbour name"), name, spot[0], spot[1],
                                             size, CHART_INK, anchor=spot[2], bold=True))
        return layer

    def soundings(self) -> Layer:
        layer = Layer(self.ids("Soundings"), self.t("Soundings"))
        # Sample actual charted sea cells on a staggered grid on the paper.
        # This keeps the numbers spaced even where the net changes scale.
        left, top, width, height = self.box
        step = self.size(46)
        xs, ys = np.meshgrid(np.arange(left + step / 2, left + width, step),
                             np.arange(top + step / 2, top + height, step))
        xs[1::2] += step / 2
        xs, ys = xs.ravel(), ys.ravel()
        lon, lat, valid = self.lens.inverse((xs - left) / width, (ys - top) / height)
        xs, ys, lon, lat = xs[valid], ys[valid], lon[valid], lat[valid]
        rows, cols = self.shape
        i = ((lon + 180) * cols / 360).astype(int) % cols
        j = np.clip(((90 - lat) * rows / 180).astype(int), 0, rows - 1)
        depth = -self.source.elevation[j, i]
        sea = (self.source.land_elevation[j, i] <= 0) & ~self.source.lake[j, i].astype(bool)
        valid_depth = sea & np.isfinite(depth) & (depth > 0)
        size = self.size(6.4)
        for x, y, metres in zip(xs[valid_depth], ys[valid_depth], depth[valid_depth]):
            label = str(max(1, round(float(metres))))
            if self._centred(label, x, y, size):
                layer.items.append(Label(self.ids("sounding"), label, x, y, size, CHART_INK,
                                         anchor="middle", italic=True, halo="#f8faf9"))
        self._chart_soundings_drawn = bool(layer.items)
        return layer

    def labels(self) -> Layer:
        if self.sea_chart:
            return self.chart_labels()
        if self.wall:
            return self.wall_labels()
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

        self._reserve_symbols()

        tiers = {"capital": (7.0, True), "city": (6.0, False), "town": (5.0, False)}
        rows = self.settlement_rows() if "settlements" in self.layers_on else []
        for tier in ("capital", "city"):
            for row in rows:
                if row["tier"] != tier or not row["name"]:
                    continue
                size = self.name_size(tiers[tier][0])
                spot = self._place(row["name"], row["x"], row["y"], size, 3.4 * self.scale,
                                   force=tier == "capital")
                if spot:
                    places.items.append(Label(self.ids(f"name {row['name']}"), row["name"], spot[0],
                                              spot[1], size, INK, anchor=spot[2], bold=tiers[tier][1]))

        own = self._own_labels()
        self._realm_labels(realms)
        self._water_labels(waters, ("ocean_sites", "water_sites"))

        if "places-of-power" in self.layers_on:
            for row in self.power_rows():
                size = self.name_size(5.5)
                spot = self._place(row["name"], row["x"], row["y"], size, 4.0 * self.scale)
                if spot:
                    powers.items.append(Label(self.ids(f"name {row['name']}"), row["name"], spot[0],
                                              spot[1], size, self._power_ink(row),
                                              anchor=spot[2], italic=True))
        underworld = None
        if self.underworld_rows():
            underworld = Layer(self.ids("Underworld-names"), "Underworld names")
            for row in self.underworld_rows():
                size = self.name_size(5.5)
                spot = self._place(row["name"], row["x"], row["y"], size, 3.2 * self.scale)
                if spot:
                    underworld.items.append(Label(self.ids(f"underworld name {row['name']}"), row["name"],
                                                  spot[0], spot[1], size, "#7457a4" if self.sea_text() != WATER_TEXT else INK,
                                                  anchor=spot[2], italic=True))

        self._range_labels(ranges)
        self._river_labels(rivers)

        for row in rows:
            if row["tier"] != "town" or not row["name"]:
                continue
            size = self.name_size(tiers["town"][0])
            spot = self._place(row["name"], row["x"], row["y"], size, 2.6 * self.scale)
            if spot:
                places.items.append(Label(self.ids(f"name {row['name']}"), row["name"], spot[0],
                                          spot[1], size, INK, anchor=spot[2]))
        self._water_labels(waters, ("lake_sites",))
        layer.sublayers.extend([title, realms, waters, ranges, rivers, places, powers])
        if own.items:
            layer.sublayers.append(own)
        if underworld is not None and underworld.items:
            layer.sublayers.append(underworld)
        # Built islands are named like other places (world/built_islands.py);
        # the layer is there only when the world has one.
        built_rows = [row for row in self.source.summary.get("built_islands") or []
                      if isinstance(row, Mapping) and row.get("name")]
        if built_rows:
            built = Layer(self.ids("Built-island-names"), "Built island names")
            for row in built_rows:
                where = self._place_degrees(row)
                if where is None or not self.lens.visible(where[1], where[0]):
                    continue
                x, y = self.lens.point(*where)
                size = self.name_size(5.5)
                spot = self._place(str(row["name"]), x, y, size, 3.0 * self.scale)
                if spot:
                    built.items.append(Label(self.ids(f"name {row['name']}"), str(row["name"]),
                                             spot[0], spot[1], size, INK, anchor=spot[2]))
            layer.sublayers.append(built)
        return layer

    def wall_labels(self) -> Layer:
        """A wall map's names, ranked: the world's title; realm seats, then
        cities, in bold and regular type a size apart; realms in wide-spaced
        capitals; oceans and seas; summits with their heights; ranges and
        rivers along their lines; towns; lakes. Each name is placed only
        where it is clear of every name and symbol before it, so a larger
        sheet, whose type grows more slowly than its map (WALL_TYPE_POWER),
        holds more of them. Every name on the map stands on a pale edge."""
        layer = Layer(self.ids("Labels"), "Labels")
        title = Layer(self.ids("World-name"), "World name")
        realms = Layer(self.ids("Realm-names"), "Realm names")
        places = Layer(self.ids("Settlement-names"), "Settlement names")
        waters = Layer(self.ids("Water-names"), "Water names")
        summits = Layer(self.ids("Summits"), "Summits")
        ranges = Layer(self.ids("Range-names"), "Range names")
        rivers = Layer(self.ids("River-names"), "River names")
        powers = Layer(self.ids("Power-names"), "Places of power names")

        world_name = str(self.names.get("world") or "").strip()
        if world_name:
            size = round(max(4.0, 22.0 * self.scale), 2)
            left, top, width, _height = self.box
            title.items.append(Label(self.ids("title"), world_name.upper(), left + width / 2,
                                     top * 0.62 + size * 0.3, size, INK, anchor="middle",
                                     bold=True, spacing=round(size * 0.18, 2)))
        self._reserve_symbols()
        # (base size, bold, offset) by rank, in type units.
        ranks = {"capital": (8.0, True, 3.4), "city": (6.8, False, 2.9), "town": (5.6, False, 2.3)}
        rows = self.settlement_rows() if "settlements" in self.layers_on else []

        def name_places(tiers: Sequence[str]) -> None:
            for tier in tiers:
                base, bold, offset = ranks[tier]
                size = self.name_size(base)
                for row in rows:
                    if row["tier"] != tier or not row["name"]:
                        continue
                    spot = self._place(row["name"], row["x"], row["y"], size, offset * self.type,
                                       force=tier == "capital", bold=bold)
                    if spot:
                        self._named_places.add(row["id"])
                        places.items.append(Label(self.ids(f"name {row['name']}"), row["name"],
                                                  spot[0], spot[1], size, INK, anchor=spot[2],
                                                  bold=bold))

        name_places(("capital", "city"))
        own = self._own_labels()
        self._water_labels(waters, ("ocean_sites", "water_sites"))
        self._range_labels(ranges)
        self._realm_labels(realms)
        self._summit_labels(summits)
        if "places-of-power" in self.layers_on:
            for row in self.power_rows():
                size = self.name_size(5.6)
                spot = self._place(row["name"], row["x"], row["y"], size, 4.0 * self.type)
                if spot:
                    powers.items.append(Label(self.ids(f"name {row['name']}"), row["name"], spot[0],
                                              spot[1], size, POWER_INK, anchor=spot[2], italic=True))
        underworld = None
        if self.underworld_rows():
            underworld = Layer(self.ids("Underworld-names"), "Underworld names")
            for row in self.underworld_rows():
                size = self.name_size(5.6)
                spot = self._place(row["name"], row["x"], row["y"], size, 3.2 * self.type)
                if spot:
                    underworld.items.append(Label(self.ids(f"underworld name {row['name']}"), row["name"],
                                                  spot[0], spot[1], size, "#7457a4", anchor=spot[2], italic=True))
        self._river_labels(rivers)
        name_places(("town",))
        self._water_labels(waters, ("lake_sites",))
        for item in walk_items([realms, waters, summits, ranges, rivers, places, powers, own]):
            if isinstance(item, Label):
                item.halo = WALL_TEXT_HALO
        layer.sublayers.extend([title, realms, waters, summits, ranges, rivers, places, powers])
        if own.items:
            layer.sublayers.append(own)
        if underworld is not None and underworld.items:
            layer.sublayers.append(underworld)
        return layer

    def summit_rows(self) -> List[Dict[str, Any]]:
        """The world's named peaks (names.peak_sites) and, for each high range
        without one, its summit as an unnamed spot height: x, y, name and
        height on the sheet, highest first."""
        if getattr(self, "_summits", None) is not None:
            return self._summits
        named = []
        for site in self.names.get("peak_sites") or []:
            if not isinstance(site, Mapping):
                continue
            try:
                named.append((int(site["row"]), int(site["col"]), str(site.get("name") or ""),
                              float(site.get("height_m") or 0.0)))
            except (KeyError, TypeError, ValueError):
                continue
        spots = []
        for record in self.source.summary.get("mountain_ranges") or []:
            summit = record.get("summit") if isinstance(record, Mapping) else None
            try:
                row, col = int(summit["row"]), int(summit["col"])
                height = float(record.get("max_elev_m") or 0.0)
            except (KeyError, TypeError, ValueError):
                continue
            if height < 1500.0 or any(abs(row - r) <= 3 and abs(col - c) <= 3
                                      for r, c, _name, _height in named):
                continue
            spots.append((row, col, "", height))
        rows: List[Dict[str, Any]] = []
        for row, col, name, height in sorted(named + spots, key=lambda item: -item[3]):
            if not (0 <= row < self.shape[0] and 0 <= col < self.shape[1]):
                continue
            if not height:
                height = float(self.source.surface[row, col])
            lon, lat = cell_degrees(np.array([col]), np.array([row]), self.shape)[0]
            if not self.lens.visible(lat, lon):
                continue
            x, y = self.lens.point(float(lon), float(lat))
            rows.append({"x": x, "y": y, "name": name, "height": height})
        self._summits = rows
        return rows

    def _summit_labels(self, target: Layer) -> None:
        """A summit as a wall map marks it: a small dark triangle, its name
        and its height in metres; an unnamed one by its height alone."""
        radius = round(1.5 * self.mark_scale, 2)
        size = self.name_size(5.4)
        for row in self.summit_rows():
            box = (row["x"] - radius, row["y"] - radius, row["x"] + radius, row["y"] + radius)
            if not self._fits(box):
                continue
            text = (f"{row['name']} {_format_metres(row['height'])}" if row["name"]
                    else _format_metres(row["height"]))
            self.occupied.append(box)
            spot = self._place(text, row["x"], row["y"], size, radius + 1.0 * self.type)
            if not spot:
                self.occupied.remove(box)
                continue
            target.items.append(Mark(self.ids(f"summit {text}"), text, "triangle", row["x"], row["y"],
                                     radius, RANGE_INK, WALL_TEXT_HALO, self.width_of(0.3)))
            target.items.append(Label(self.ids(f"summit name {text}"), text, spot[0], spot[1], size,
                                      RANGE_INK, anchor=spot[2], italic=not row["name"]))

    def _realm_labels(self, target: Layer) -> None:
        realm_rows = self.realm_rows()
        if not realm_rows:
            return
        import cv2
        realm = np.asarray(self.source.realm)
        step = max(1, -(-realm.shape[1] // 720))
        grid = realm[::step, ::step]
        land = (land_heights(self.source) > 0.0)[::step, ::step]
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
            if not self.lens.visible(lat, lon):
                continue
            x, y = self.lens.point(lon, lat)
            if self.wall:
                # Wide-spaced capitals in the borders' own red-brown, a step
                # up or down from the realm's heart when a place sits there.
                size = self.name_size(float(np.clip(7.0 + 80.0 * math.sqrt(count / total), 7.0, 15.0)))
                text = name.upper()
                spacing = round(size * 0.3, 2)
                for dy in (0.0, -1.3, 1.3, -2.6, 2.6):
                    if self._centred(text, x, y + dy * size, size, spacing=spacing, caps=True):
                        target.items.append(Label(self.ids(f"realm name {name}"), text, x,
                                                  y + dy * size + size * 0.3, size, "#7b4335",
                                                  anchor="middle", spacing=spacing))
                        break
                continue
            size = self.name_size(float(np.clip(6.0 + 60.0 * math.sqrt(count / total), 6.0, 13.0)))
            text = name.upper()
            spacing = round(size * 0.18, 2)
            if self._centred(text, x, y, size, spacing=spacing, caps=True):
                target.items.append(Label(self.ids(f"realm name {name}"), text, x, y + size * 0.3, size,
                                          "#5b4636", anchor="middle", spacing=spacing))

    def _own_labels(self) -> Layer:
        """The names the author wrote on the map or brought with one (the
        World map's hand-written labels), set before any name the world made
        so that none of those takes their place."""
        from .gis_places import author_labels
        layer = Layer(self.ids("Your-labels"), "Your labels")
        for row in author_labels(self.world_dir):
            if not self.lens.visible(row["lat"], row["lon"]):
                continue
            x, y = self.lens.point(row["lon"], row["lat"])
            region, water = row["kind"] in ("region", "range"), row["kind"] in ("water", "river")
            size = self.name_size(6.5 if region or row["kind"] == "water" else 5.5)
            text = row["text"].upper() if region else row["text"]
            spacing = round(size * (0.15 if region else 0.0), 2)
            for dy in (0.0, -1.3, 1.3, -2.6, 2.6):
                if self._centred(text, x, y + dy * size, size, spacing=spacing, caps=region):
                    layer.items.append(Label(
                        self.ids(f"label {row['text']}"), text, x, y + dy * size + size * 0.3, size,
                        self.sea_text(row["lon"], row["lat"]) if water else "#5b4636" if region else INK,
                        anchor="middle", italic=water, spacing=spacing))
                    break
        return layer

    def _water_labels(self, target: Layer, keys: Sequence[str]) -> None:
        for key in keys:
            for entry in self.names.get(key) or []:
                if not isinstance(entry, Mapping) or not entry.get("name"):
                    continue
                where = self._place_degrees(entry)
                if where is None or not self.lens.visible(where[1], where[0]):
                    continue
                x, y = self.lens.point(*where)
                area = float(entry.get("area_km2") or 0.0)
                base = 5.0 if key == "lake_sites" else (9.0 if key == "ocean_sites" or area > 5e6 else 7.0)
                if self.wall:
                    base = (5.6 if key == "lake_sites" else 14.0 if key == "ocean_sites"
                            else 10.0 if area > 5e6 else 7.5)
                size = self.name_size(base)
                name = str(entry["name"])
                spacing = round(size * (0.15 if base >= 7 else 0.0), 2)
                ink = WATER_TEXT if key == "lake_sites" else self.sea_text(*where)
                x = self._inside_edge(x, y, self._text_width(name, size, spacing))
                if self._centred(name, x, y, size, spacing=spacing):
                    target.items.append(Label(self.ids(f"water {name}"), name, x, y + size * 0.3, size,
                                              ink, anchor="middle", italic=True, spacing=spacing))

    def _power_ink(self, row: Mapping[str, Any]) -> str:
        """A place of power's name in violet, paler where it stands in deep water."""
        rows, cols = self.shape
        at = (int(np.clip((90.0 - row["lat"]) / 180.0 * rows, 0, rows - 1)),
              int((row["lon"] + 180.0) / 360.0 * cols) % cols)
        dark = (self.sea_text(row["lon"], row["lat"]) if self.source.elevation[at] < 0 else self.sea_text()) != WATER_TEXT
        return "#c9b8ff" if dark and self.source.elevation[at] < 0 else "#a98bff" if dark else POWER_INK

    def _inside_edge(self, x: float, y: float, width: float) -> float:
        """A sea name's middle, moved in from the round edge of the sheet the
        name would run over. Where the row is too narrow for it, unmoved."""
        left, top, wide, high = self.box
        across = np.linspace(0.0, 1.0, 201)
        _lon, _lat, on = self.lens.inverse(across, np.full(across.shape, (y - top) / high))
        middle = int(np.clip(round((x - left) / wide * 200.0), 0, 200))
        if on.all() or not on[middle]:
            return x
        off = np.nonzero(~on)[0]
        low = left + (max([i for i in off if i < middle], default=-1) + 1) * wide / 200.0
        high_x = left + (min([i for i in off if i > middle], default=201) - 1) * wide / 200.0
        if high_x - low < width * 1.1:
            return x
        return min(max(x, low + width * 0.55), high_x - width * 0.55)

    def sea_text(self, lon: Optional[float] = None, lat: Optional[float] = None) -> str:
        """Sea names in a colour that reads on this style's open water, or on
        the water at one place: the deep floor is far darker than the shelf."""
        from .map_appearance import FLAT_SEA_DEPTH_M, ramp
        depth = -2000.0 if "sea-depths" in self.layers_on else FLAT_SEA_DEPTH_M
        if lon is not None and lat is not None and "sea-depths" in self.layers_on:
            rows, cols = self.shape
            row = int(np.clip((90.0 - lat) / 180.0 * rows, 0, rows - 1))
            reach = max(1, cols // 90)      # about the length of a sea's name
            window = self.source.elevation[max(0, row - reach // 4):row + reach // 4 + 1][
                :, np.arange(int((lon + 180.0) / 360.0 * cols) - reach,
                             int((lon + 180.0) / 360.0 * cols) + reach + 1) % cols]
            if (window < 0).any():
                depth = float(np.median(window[window < 0]))
        red, green, blue = ramp(np.array([depth]), self.sea_stops)[0] / 255.0
        luminance = 0.2126 * red + 0.7152 * green + 0.0722 * blue
        return "#dce8ee" if luminance < 0.4 else WATER_TEXT

    def current_ink(self) -> str:
        """Arrows that stand out from the open water: pale on mid and dark seas."""
        from .map_appearance import ramp
        red, green, blue = ramp(np.array([-2000.0]), self.sea_stops)[0] / 255.0
        luminance = 0.2126 * red + 0.7152 * green + 0.0722 * blue
        return "#f2f6f7" if luminance < 0.6 else "#16324a"

    def _path_label(self, target: Layer, name: str, degrees: np.ndarray, size: float, fill: str,
                    *, italic: bool = False, caps: bool = False, spacing: float = 0.0,
                    clear_of: Sequence[Tuple[float, float]] = ()) -> Optional[Tuple[float, float]]:
        """Set a name along a line; where it was set on the sheet, or None.

        ``clear_of`` holds where the same name is already set: the name is set
        again only on a stretch of the line that holds all of it at least
        twice its length from each of those, never overhanging the line.
        """
        pieces = self.lens.sheet_lines(degrees)
        if len(pieces) != 1:
            return None      # a name does not jump the seam or a fold
        sheet = pieces[0]
        if len(sheet) < 2:
            return None
        if sheet[-1, 0] < sheet[0, 0]:
            sheet = sheet[::-1]
        text = name.upper() if caps else name
        need = self._text_width(text, size, spacing, caps)
        if clear_of:
            from .labels import clear_run
            sheet = np.asarray(clear_run(sheet, clear_of, 2.0 * need), dtype=float).reshape(-1, 2)
            if len(sheet) < 2 or _length(sheet) < need * 1.05:
                return None
        run = _length(sheet)
        if run < need * 0.5:
            return None
        if run < need * 1.05:
            sheet = _extend(sheet, (need * 1.05 - run) / 2.0 + size)
        sheet = simplify(sheet, self.tolerance, False)
        if self.wall:
            sheet = self._clear_stretch(sheet, need, size)
            if sheet is None:
                return None
        if self.projection.startswith("dymaxion"):
            low = sheet.min(axis=0) - size
            high = sheet.max(axis=0) + size
            if not self.lens.whole((*low, *high)):
                return None
        where = (float(sheet[len(sheet) // 2, 0]), float(sheet[len(sheet) // 2, 1]))
        target.items.append(Label(self.ids(f"{'range' if caps else 'river'} name {name}"), text,
                                  where[0], where[1],
                                  size, fill, anchor="middle", italic=italic, spacing=spacing,
                                  path=sheet))
        return where

    def _clear_stretch(self, sheet: np.ndarray, need: float, size: float) -> Optional[np.ndarray]:
        """On a wall map, the stretch of a line a name is set along: its
        middle if that is clear of every other name and symbol, else the
        first clear stretch out from it, each a little longer than the name;
        None if none is clear (see _claim_run)."""
        run = _length(sheet)
        stretches = [sheet]
        if run > need * 1.5:
            steps = np.diff(sheet, axis=0)
            along = np.concatenate([[0.0], np.cumsum(np.hypot(steps[:, 0], steps[:, 1]))])
            half = need * 0.6
            stretches = []
            for fraction in (0.5, 0.35, 0.65, 0.2, 0.8, 0.1, 0.9):
                middle = float(np.clip(run * fraction, half, run - half))
                inner = (along > middle - half) & (along < middle + half)
                start = np.column_stack([np.interp(middle - half, along, sheet[:, 0]),
                                         np.interp(middle - half, along, sheet[:, 1])])
                end = np.column_stack([np.interp(middle + half, along, sheet[:, 0]),
                                       np.interp(middle + half, along, sheet[:, 1])])
                stretches.append(np.vstack([start, sheet[inner], end]))
        # On the line first, then just beside it on either side, as a name
        # is set along a river or a range where a town holds its middle.
        for shift in (0.0, 1.1, -1.1):
            for stretch in stretches:
                if shift:
                    chord = stretch[-1] - stretch[0]
                    length = float(np.hypot(*chord))
                    if length <= 0:
                        continue
                    stretch = stretch + np.array([-chord[1], chord[0]]) / length * shift * size
                if self._claim_run(stretch, need, size):
                    return stretch
        return None

    def _claim_run(self, sheet: np.ndarray, need: float, size: float) -> bool:
        """On a wall map, a name set along a line keeps clear of every other
        name and symbol: the boxes it covers where the PDF sets it (straight
        through the line's middle, _midpoint_angle) must be free, and are
        then taken."""
        x, y, angle = _midpoint_angle(sheet)
        dx, dy = math.cos(math.radians(-angle)), math.sin(math.radians(-angle))
        half = size * 0.55
        steps = max(2, int(math.ceil(need / max(size * 0.8, 1e-6))) + 1)
        boxes = []
        for t in np.linspace(-need / 2.0, need / 2.0, steps):
            cx, cy = x + dx * t, y + dy * t
            boxes.append((cx - half, cy - half, cx + half, cy + half))
        if not all(self._fits(box) for box in boxes):
            return False
        self.occupied.extend(boxes)
        return True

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
            size = self.name_size(6.8 if self.wall else 6.0)
            self._path_label(target, str(name), degrees, size, RANGE_INK, caps=True,
                             spacing=round(size * (0.28 if self.wall else 0.2), 2))

    def _river_labels(self, target: Layer) -> None:
        from types import SimpleNamespace

        from .analysis import numbered
        from .export import _river_polylines
        from .labels import _smooth_polyline
        names = self.names.get("rivers") if isinstance(self.names.get("rivers"), dict) else {}
        if not names:
            return
        from .hydrology_export import saved_course_reaches_of
        reaches = self.reaches()
        order = self.names.get("feature_order") if isinstance(self.names.get("feature_order"), dict) else {}
        # Each named river's own reaches, as generation traced it, read once
        # per saved graph rather than on every sheet.
        hydro = SimpleNamespace(rivers=[], river_reaches=[dict(r) for r in reaches],
                                saved_river_courses=saved_course_reaches_of(self.world_dir))
        for number, (_kind, points, above) in numbered(list(_river_polylines(hydro, 1.0, 1.0)),
                                                       order.get("rivers")):
            name = names.get(f"R{number}")
            if not name:
                continue
            # A river that runs through lakes is named on its lowest stretch,
            # and again on each stretch above a lake that holds the whole
            # name clear of where it is already set (world/river_courses).
            set_at = []
            for stretch in [points, *above]:
                if len(stretch) < 3:
                    continue
                stretch = unwrap_longitudes(cell_degrees(
                    np.asarray(stretch)[:, 0], np.asarray(stretch)[:, 1], self.shape, centred=False))
                stretch = np.asarray(_smooth_polyline([tuple(p) for p in stretch], window=7))
                where = self._path_label(target, str(name), stretch,
                                         self.name_size(5.4 if self.wall else 5.0), self.inks["river"],
                                         italic=True, clear_of=set_at)
                if where is not None:
                    set_at.append(where)

    def frame_pad(self) -> float:
        """The gap between the map and its neatline; a wall map's holds the
        graticule's numbers."""
        pad = round(self.width * 0.012, 2)
        if self.wall:
            pad = round(max(pad, self.size(5.2) * 4.4), 2)
        return pad

    def frame(self) -> Layer:
        layer = Layer(self.ids("Frame"), "Frame")
        left, top, width, height = self.box
        pad = self.frame_pad()
        neat = np.array([[left - pad, top - pad], [left + width + pad, top - pad],
                         [left + width + pad, top + height + pad], [left - pad, top + height + pad]])
        layer.items.append(Lines(self.ids("neatline"), "Neatline", [neat], INK,
                                 self.width_of(0.8), closed=True))
        if self.wall:
            # A wall map's frame is a heavy outer rule with a fine one inside.
            outer = pad + self.width_of(2.2)
            ring = np.array([[left - outer, top - outer], [left + width + outer, top - outer],
                             [left + width + outer, top + height + outer],
                             [left - outer, top + height + outer]])
            layer.items.append(Lines(self.ids("outer neatline"), "Outer neatline", [ring], INK,
                                     self.width_of(2.0), closed=True))
            if self.projection == "equirectangular":
                edge = np.array([[left, top], [left + width, top], [left + width, top + height],
                                 [left, top + height]])
                layer.items.append(Lines(self.ids("map-edge"), "Map edge", [edge], INK,
                                         self.width_of(0.4), closed=True))
        if self.lens.butterfly:
            layer.items.append(Lines(self.ids("map-edge"), "Map edge", self.lens.butterfly_edges(),
                                     self.coast_ink, self.width_of(0.5)))
        elif self.projection != "equirectangular":
            edges = [simplify(ring, self.tolerance, True) for ring in self.lens.outline_rings()]
            layer.items.append(Lines(self.ids("map-edge"), "Map edge", edges, INK,
                                     self.width_of(0.5), closed=True))
        return layer

    def chart_labels(self) -> Layer:
        layer = Layer(self.ids("Labels"), "Labels")
        left, top, width, _height = self.box
        x = left + width / 2
        name = str(self.names.get("world") or "").strip()
        title = self.t("Sea chart of {world}", world=name) if name else self.t("Sea chart")
        size = min(self.size(28), width * 0.9 / max(1.0, self._text_width(title, 1.0, bold=True)))
        layer.items.append(Label(self.ids("title"), title, x, top * 0.49, size, CHART_INK,
                                 anchor="middle", bold=True))
        projection = self.t(PROJECTIONS[projection_base(self.projection)]["short"])
        layer.items.append(Label(self.ids("chart projection"), projection, x, top * 0.74,
                                 self.size(11.5), CHART_INK, anchor="middle"))
        self._water_labels(layer, ("ocean_sites", "water_sites"))
        return layer

    def key(self) -> Layer:
        """The map's own key and a scale bar, as a print layout would carry.

        The key names the symbols of the layers that are on (the thematic
        layers key themselves); the scale bar is true along the equator,
        where every projection here keeps its scale or says how it bends.
        """
        layer = Layer(self.ids("Key"), "Key")
        entries: List[Tuple[str, str, str]] = []
        on = self.layers_on
        if "settlements" in on and self.settlement_rows():
            tiers = {row["tier"] for row in self.settlement_rows()}
            entries += [entry for tier, entry in (
                ("capital", ("mark:square", INK, "Realm capital" if self.wall else "Capital")),
                ("city", ("mark:circle", INK, "City")),
                ("town", ("mark:circle", "#ffffff", "Town"))) if tier in tiers]
        if self.wall and "labels" in on and self.summit_rows():
            entries.append(("mark:triangle", RANGE_INK, "Summit, height in metres"))
        if self.wall and "lakes" in on and np.asarray(self.source.lake, dtype=bool).any():
            entries.append(("swatch", self.inks["lake"], "Lake"))
        if "places-of-power" in on and self.power_rows():
            entries.append(("mark:star", "#8b5cf6", "Place of power"))
        if self.underworld_rows():
            entries.append(("mark:diamond", "#7b61a8", "Underworld place"))
        if "rivers" in on:
            entries.append(("line", self.inks["river"], "River"))
        if "realm-borders" in on and self.realm_rows():
            entries.append(("border" if self.wall else "line", BORDER_INK, "Realm border"))
        if "coastline" in on:
            entries.append(("line", self.coast_ink, self.t("Coast") if self.sea_chart else "Coast"))
        if getattr(self, "_chart_harbours_drawn", False):
            entries.append(("harbour", CHART_INK, self.t("Harbour")))
        if getattr(self, "_chart_lanes_drawn", False):
            entries.append(("sea-lane", CHART_LANE_INK, self.t("Sea lane")))
        if getattr(self, "_chart_soundings_drawn", False):
            entries.append(("sounding", CHART_INK, self.t("Soundings in metres below sea level")))
        # A road, unless the roads' own key (routes) already shows one.
        keyed = {label for _layer, rows in self.legends for _kind, _colour, label in rows}
        if "routes" in on and "Road" not in keyed and getattr(self, "_roads_drawn", False):
            entries.append(("route:road:spur", "", "Road"))
        self.legend(layer, entries)
        self.scale_bar(layer)
        if self.sea_chart:
            self.compass_panel(layer)
            self.elevation_panel(layer)
        else:
            self.north_arrow(layer)
        if self.wall:
            self.elevation_panel(layer)
            self.globe_panel(layer)
        return layer

    def elevation_panel(self, layer: Layer) -> None:
        """The wall map's tint scale: the sea's depth bands, deepest first,
        then the land's height bands up to the world's highest, as one strip
        with the metres at every step beneath it."""
        land_on = not self.sea_chart and "land" in self.layers_on and self.options["land"] == "bands"
        if not (land_on or self.sea_chart):
            return
        floor = float(np.nanmin(self.source.elevation))
        sea = []
        if "sea-depths" in self.layers_on:
            sea = [(low, high, colour) for low, high, colour in self.sea_bands()[:-1]
                   if high is not None and high > floor]
        land = []
        if land_on:
            peak = float(np.nanmax(self.source.surface))
            land = [(low, high, colour) for low, high, colour in self.land_bands() if low < peak]
        bands = sea + land
        if not bands:
            return
        box_w, box_h = round(26.0 * self.type, 2), round(9.0 * self.type, 2)
        text = self.size(5.0)
        note = self.size(5.0)
        count = len(bands)
        # Both captions on one line over the strip, never over each other.
        sea_caption = self.t(SEA_CAPTION) if self.sea_chart else SEA_CAPTION
        width = max(box_w * count, (self._text_width(sea_caption, note)
                                    + self._text_width(LAND_CAPTION, note)) * 1.15)
        box_w = round(width / count, 2)
        height = note * 1.5 + box_h + text * 1.9

        def number(value: float) -> str:
            return f"{int(round(abs(value))):,}".replace(",", "\u2009")

        def draw(x: float, y: float) -> List[Any]:
            items: List[Any] = []
            strip_top = y + note * 1.5
            for index, (low, _high, colour) in enumerate(bands):
                a = x + index * box_w
                ring = np.array([[a, strip_top + box_h], [a + box_w, strip_top + box_h],
                                 [a + box_w, strip_top], [a, strip_top]])
                items.append(Area(self.ids(f"tint {low:g}"), f"Tint from {_format_metres(low)}",
                                  [ring], colour))
            outline = np.array([[x, strip_top], [x + box_w * count, strip_top],
                                [x + box_w * count, strip_top + box_h], [x, strip_top + box_h]])
            items.append(Lines(self.ids("tint frame"), "Tint scale frame", [outline], "#8a8178",
                               self.width_of(0.25, 0.1), closed=True))
            # The metres at each step between two bands.
            for index in range(1, count):
                at = x + index * box_w
                value = bands[index][0]
                items.append(Label(self.ids(f"tint step {value:g}"), number(value), at,
                                   strip_top + box_h + text * 1.1, text, INK, anchor="middle"))
            if sea and not self.sea_chart:
                items.append(Label(self.ids("tint sea"), sea_caption, x, y + note, note,
                                   WATER_TEXT, italic=True))
            if land:
                items.append(Label(self.ids("tint land"), LAND_CAPTION,
                                   x + box_w * count, y + note, note, INK, italic=True, anchor="end"))
            return items

        heading = sea_caption if self.sea_chart else "Height and depth"
        self.panels.append((layer, heading, round(box_w * count, 2), height, draw, True))

    def globe_panel(self, layer: Layer) -> None:
        """Insets a whole-world sheet carries: the world as a globe seen from
        over the sheet's centre, and from over each pole, the two places
        every flat projection stretches most."""
        diameter = round(70.0 * self.type, 2)
        gap = round(12.0 * self.type, 2)
        text = self.size(5.2)
        if self.exact:
            # An exact sheet's room under the map goes to the globes, up to
            # nearly twice their least size, instead of to blank paper.
            head = self.size(7.5)
            room = (self.height - self.margin - text * 2.2 - head * 2.8
                    - (self.box[1] + self.box[3] + self.frame_pad()))
            diameter = round(float(np.clip(room, 70.0 * self.type, 130.0 * self.type)), 2)
        centre_lat = self._land_latitude()
        views = (("North pole", 0.0, 90.0),
                 ("Facing the sheet's centre", self.centre, centre_lat),
                 ("South pole", 0.0, -90.0))
        widths = [max(diameter, self._text_width(caption, text)) for caption, _lon, _lat in views]
        width = sum(widths) + gap * (len(views) - 1)
        height = diameter + text * 1.9

        def draw(x: float, y: float) -> List[Any]:
            items: List[Any] = []
            cx = x
            for (caption, lon, lat), column in zip(views, widths):
                left = cx + (column - diameter) / 2.0
                pixels = int(math.ceil(diameter / 72.0 * PRINT_DPI)) + 1
                items.append(Picture(self.ids(f"globe {caption}"), f"Globe: {caption}",
                                     self.globe_png(lon, lat, pixels), left, y, diameter, diameter))
                items.append(Mark(self.ids(f"globe rim {caption}"), f"Globe rim: {caption}", "circle",
                                  left + diameter / 2.0, y + diameter / 2.0, diameter / 2.0, "none",
                                  COAST_INK, self.width_of(0.45)))
                items.append(Label(self.ids(f"globe caption {caption}"), caption, cx + column / 2.0,
                                   y + diameter + text * 1.3, text, INK, anchor="middle", italic=True))
                cx += column + gap
            return items

        self.panels.append((layer, "The world as a globe", width, height, draw, False))

    def _land_latitude(self) -> float:
        """The latitude the land leans to, by area, for the globe that faces
        the sheet's centre: the equator on a world with land both sides."""
        land = np.asarray(land_heights(self.source)) > 0.0
        if not land.any():
            return 0.0
        rows = land.shape[0]
        lat = 90.0 - (np.arange(rows) + 0.5) * 180.0 / rows
        weight = land.sum(axis=1) * np.cos(np.radians(lat))
        mean = float((weight * lat).sum() / max(weight.sum(), 1e-9))
        return float(np.clip(round(mean / 5.0) * 5.0, -45.0, 45.0))

    def globe_png(self, lon0: float, lat0: float, pixels: int) -> bytes:
        """The world as seen from far over (lon0, lat0), an orthographic disc
        ``pixels`` across: tints and relief as on the sheet, the coast, and
        the graticule every 30 degrees; clear outside the disc."""
        from PIL import Image
        n = int(pixels)
        u = (np.arange(n, dtype=np.float64) + 0.5) / n * 2.0 - 1.0
        x, y = np.meshgrid(u, -u)
        rho = np.hypot(x, y)
        inside = rho <= 1.0
        c = np.arcsin(np.clip(rho, 0.0, 1.0))
        phi0, lam0 = math.radians(lat0), math.radians(lon0)
        with np.errstate(invalid="ignore", divide="ignore"):
            lat = np.arcsin(np.clip(np.cos(c) * math.sin(phi0)
                                    + np.where(rho > 0, y * np.sin(c) * math.cos(phi0) / rho, 0.0),
                                    -1.0, 1.0))
            lon = lam0 + np.arctan2(x * np.sin(c),
                                    rho * np.cos(c) * math.cos(phi0) - y * np.sin(c) * math.sin(phi0))
        lat_d = np.degrees(lat)
        lon_d = (np.degrees(lon) + 180.0) % 360.0 - 180.0
        heights = np.asarray(land_heights(self.source), dtype=np.float32)
        elevation = np.asarray(self.source.surface, dtype=np.float32)
        on_land = sample_cells(heights, lon_d, lat_d) > 0.0
        ground = sample_cells(elevation, lon_d, lat_d)
        rgb = np.zeros((n, n, 3), dtype=np.float64)
        for bands, mask, value in ((self.land_bands(), on_land, np.maximum(ground, 0.0)),
                                   (self.sea_bands(), ~on_land, ground)):
            lows = np.array([low for low, _high, _colour in bands])
            colours = np.array([[int(colour[i:i + 2], 16) for i in (1, 3, 5)]
                                for _low, _high, colour in bands], dtype=np.float64)
            index = np.clip(np.searchsorted(lows, value, side="right") - 1, 0, len(lows) - 1)
            rgb[mask] = colours[index[mask]]
        lakes = sample_cells(np.asarray(self.source.lake, dtype=np.float32), lon_d, lat_d) > 0.5
        lake_ink = np.array([int(self.inks["lake"][i:i + 2], 16) for i in (1, 3, 5)], dtype=np.float64)
        rgb[lakes & on_land] = lake_ink
        tone = sample_cells(self.relief_tone(), lon_d, lat_d)
        shadow = np.clip(-tone, 0.0, 1.0) ** RELIEF_CURVE * RELIEF_SHADOW_MAX * 0.8
        light = np.clip(tone, 0.0, 1.0) ** RELIEF_CURVE * RELIEF_LIGHT_MAX * 0.8
        rgb = rgb * (1.0 - shadow[..., None]) + np.array(RELIEF_SHADOW) * shadow[..., None]
        rgb = rgb * (1.0 - light[..., None]) + np.array(RELIEF_LIGHT) * light[..., None]
        # The coast: a land pixel beside a sea pixel.
        coast = np.zeros_like(on_land)
        coast[1:, :] |= on_land[1:, :] != on_land[:-1, :]
        coast[:, 1:] |= on_land[:, 1:] != on_land[:, :-1]
        rgb[coast & on_land] = rgb[coast & on_land] * 0.35 + np.array([58, 51, 43]) * 0.65
        # The graticule every 30 degrees, about a pixel and a half wide.
        reach = 1.5 / n * 180.0 / math.pi * 1.2
        near_lat = np.abs(lat_d - np.round(lat_d / 30.0) * 30.0) < reach
        cos_lat = np.maximum(np.cos(lat), 0.05)
        near_lon = (np.abs(lon_d - np.round(lon_d / 30.0) * 30.0) * cos_lat < reach) & (np.abs(lat_d) < 89.0)
        grid_line = (near_lat | near_lon) & inside
        rgb[grid_line] = rgb[grid_line] * 0.6 + np.array([58, 53, 48]) * 0.4
        # A soft darkening towards the rim, so the disc reads as a ball.
        rgb *= (1.0 - 0.18 * rho ** 4)[..., None]
        alpha = np.where(inside, 255, 0).astype(np.uint8)
        out = np.dstack([np.clip(np.rint(rgb), 0, 255).astype(np.uint8), alpha])
        buffer = io.BytesIO()
        Image.fromarray(out, "RGBA").save(buffer, format="PNG", compress_level=6)
        return buffer.getvalue()

    def compass_panel(self, layer: Layer) -> None:
        title = self.t("Compass rose")
        text = self.size(7)
        diameter = text * 9

        def draw(x: float, y: float) -> List[Any]:
            centre = np.array([x + diameter / 2, y + diameter / 2])
            ring = Mark(self.ids("compass ring"), title, "ring", *centre, text * 2.2,
                        "none", CHART_INK, self.width_of(0.5))
            items: List[Any] = [ring]
            for index in range(8):
                angle = index * math.pi / 4
                axis = np.array([math.sin(angle), -math.cos(angle)])
                across = np.array([-axis[1], axis[0]])
                length = text * (3.2 if index % 2 == 0 else 1.9)
                tip = centre + length * axis
                for side, colour in ((1, CHART_INK), (-1, "#ffffff")):
                    base = centre + across * side * text * 0.53
                    points = np.array([centre, tip, base])
                    items.append(Area(self.ids("compass point"), title, [points], colour,
                                      stroke=CHART_INK, stroke_width=self.width_of(0.28)))
            items.append(Label(self.ids("compass north"), self.t("N"), centre[0], y + text * 0.8,
                               text, CHART_INK, anchor="middle", bold=True))
            return items

        self.panels.append((layer, title, diameter, diameter, draw, False))

    def north_arrow(self, layer: Layer) -> None:
        """A north arrow at the map's upper right, along the central meridian.

        Every projection here draws its central meridian straight, so the
        arrow follows it as the projection draws it; away from that meridian
        north leans with the graticule, which the arrow does not pretend to
        show.
        """
        try:
            x0, y0 = self.lens.point(self.centre, 0.0)
            x1, y1 = self.lens.point(self.centre, 10.0)
        except (ValueError, ZeroDivisionError):
            return
        dx, dy = x1 - x0, y1 - y0
        reach = math.hypot(dx, dy)
        if not (math.isfinite(reach) and reach > 0):
            return
        ux, uy = dx / reach, dy / reach  # towards north on the sheet
        px, py = -uy, ux  # across it
        left, top, width, _height = self.box
        text = self.size(6.0)
        length = text * 4.2
        half = length * 0.22
        cx = left + width - text * 2.6
        cy = top + text * 1.4 + length / 2.0 + text * 1.2
        tip = np.array([cx + ux * length / 2.0, cy + uy * length / 2.0])
        tail = np.array([cx - ux * length / 2.0, cy - uy * length / 2.0])
        notch = np.array([cx - ux * length * 0.3, cy - uy * length * 0.3])
        side_a = tail + np.array([px, py]) * half
        side_b = tail - np.array([px, py]) * half
        pad = text * 0.8
        backing = np.array([[cx - half - pad, cy + length / 2.0 + pad],
                            [cx + half + pad, cy + length / 2.0 + pad],
                            [cx + half + pad, cy - length / 2.0 - text * 1.6],
                            [cx - half - pad, cy - length / 2.0 - text * 1.6]])
        layer.items.append(Area(self.ids("north backing"), "North arrow backing", [backing],
                                "#ffffff", opacity=0.75))
        # Two halves, one dark and one light, the way a compass needle is drawn.
        layer.items.append(Area(self.ids("north arrow dark"), "North arrow",
                                [np.array([tip, notch, side_a])], INK, stroke=INK,
                                stroke_width=self.width_of(0.3)))
        layer.items.append(Area(self.ids("north arrow light"), "North arrow",
                                [np.array([tip, side_b, notch])], "#ffffff", stroke=INK,
                                stroke_width=self.width_of(0.3)))
        letter = tip + np.array([ux, uy]) * text * 0.5
        layer.items.append(Label(self.ids("north letter"), "N", float(letter[0]),
                                 float(letter[1]), round(text * 1.2, 2), INK, anchor="middle",
                                 bold=True))

    def scale_bar(self, layer: Layer) -> None:
        """A bar of round kilometres at the map's lower right, true at the equator."""
        span = 20.0
        local_centre = 35.0 if self.lens.butterfly else self.centre
        try:
            x0, y0 = self.lens.point(local_centre - span / 2, 0.0)
            x1, y1 = self.lens.point(local_centre + span / 2, 0.0)
        except (ValueError, ZeroDivisionError):
            return
        points = math.hypot(x1 - x0, y1 - y0)
        km = 2.0 * math.pi * float(self.source.radius_km) * span / 360.0
        if not (math.isfinite(points) and points > 0 and km > 0):
            return
        per_point = km / points
        left, top, width, height = self.box
        # The longest round length that fits in a sixth of the map's width.
        target = per_point * width / 6.0
        step = 10 ** math.floor(math.log10(target))
        length = max(value * step for value in (1, 2, 5) if value * step <= target)
        bar = length / per_point
        thick = self.size(2.2, minimum=1.5)
        text = self.size(6.0)
        # Top to bottom: the numbers, the bar, then what the bar is true for.
        right = left + width - text * 1.5
        x = right - bar
        base = top + height - text * 0.7
        note_y = base - text * 0.2
        bar_bottom = note_y - text * 1.1
        bar_top = bar_bottom - thick
        label_y = bar_top - text * 0.35
        backing = np.array([[x - text * 1.2, base + text * 0.3], [right + text * 1.2, base + text * 0.3],
                            [right + text * 1.2, label_y - text * 1.0],
                            [x - text * 1.2, label_y - text * 1.0]])
        layer.items.append(Area(self.ids("scale backing"), "Scale bar backing", [backing], "#ffffff",
                                opacity=0.75))
        quarters = 4
        for index in range(quarters):
            a = x + bar * index / quarters
            b = x + bar * (index + 1) / quarters
            ring = np.array([[a, bar_bottom], [b, bar_bottom], [b, bar_top], [a, bar_top]])
            layer.items.append(Area(self.ids(f"scale {index}"), "Scale bar", [ring],
                                    INK if index % 2 == 0 else "#ffffff", stroke=INK,
                                    stroke_width=self.width_of(0.3)))
        for value, at in ((0, x), (length / 2, x + bar / 2), (length, right)):
            words = f"{value:,.0f}" + (" km" if at == right else "")
            layer.items.append(Label(self.ids(f"scale {words}"), words, at, label_y, text, INK,
                                     anchor="middle"))
        caption = (self.t("Equator, 25°–45°E") if self.lens.butterfly
                   else "Scale at the equator")
        layer.items.append(Label(self.ids("scale note"), caption, right, note_y,
                                 round(text * 0.85, 2), INK, anchor="end", italic=True))

    def lay_out_legends(self) -> None:
        """Each thematic layer's key in a band under the map, left to right.

        The key is a sublayer of its own layer, so hiding the layer in an
        editor hides its key too. The sheet grows to hold the band.
        """
        if not self.legends and not self.panels:
            return
        left, top, width, height = self.box
        margin = self.margin if self.exact else left
        text = self.size(8.2 if self.sea_chart else 6.5)
        head = self.size(9.3 if self.sea_chart else 7.5)
        row = round(text * 1.7, 2)
        swatch_w, swatch_h = round(text * 1.8, 2), round(text * 1.1, 2)
        gap = round(text * 2.5, 2)
        per_column = 8
        x = left
        line_top = top + height + self.frame_pad() + head * 2.2
        bottom = line_top

        def place_panel(panel, x, line_top, bottom):
            layer, title, panel_width, panel_height, draw, first = panel
            block = max(panel_width, self._text_width(title, head))
            if x > left and x + block > left + width:
                x = left
                line_top = bottom + gap
            elif not first:
                # A closing panel (the globes) stands at the right of the
                # band, so the key spans the sheet's width.
                x = max(x, left + width - block)
            key = Layer(self.ids(f"{title} key"), f"{title} key")
            key.items.append(Label(self.ids(f"{title} key title"), title, x, line_top, head, INK,
                                   bold=True))
            key.items.extend(draw(x, line_top + head * 0.6))
            layer.sublayers.append(key)
            return x + block + gap, line_top, max(bottom, line_top + head * 0.6 + panel_height)

        for panel in self.panels:
            if panel[5]:
                x, line_top, bottom = place_panel(panel, x, line_top, bottom)
        for layer, entries in self.legends:
            columns = [entries[i:i + per_column] for i in range(0, len(entries), per_column)]
            widths = [swatch_w + text * 0.6 + max(self._text_width(entry[2], text) for entry in column)
                      for column in columns]
            block = max(sum(widths) + gap * 0.6 * (len(columns) - 1),
                        self._text_width(layer.label, head))
            if x > left and x + block > left + width:
                x = left
                line_top = bottom + gap
            key = Layer(self.ids(f"{layer.label} key"), f"{layer.label} key")
            key.items.append(Label(self.ids(f"{layer.label} key title"), layer.label, x, line_top,
                                   head, INK, bold=True))
            cx = x
            for column, column_width in zip(columns, widths):
                cy = line_top + head * 0.6
                for kind, colour, label in column:
                    middle = cy + swatch_h / 2.0
                    if kind == "swatch":
                        ring = np.array([[cx, cy + swatch_h], [cx + swatch_w, cy + swatch_h],
                                         [cx + swatch_w, cy], [cx, cy]])
                        key.items.append(Area(self.ids(f"key {label}"), label, [ring], colour,
                                              stroke="#8a8178", stroke_width=self.width_of(0.2, 0.1)))
                    elif kind in ("line", "sea-lane"):
                        dash = (3.0 * self.scale, 2.0 * self.scale) if kind == "sea-lane" else None
                        key.items.append(Lines(self.ids(f"key {label}"), label,
                                               [np.array([[cx, middle], [cx + swatch_w, middle]])],
                                               colour, self.width_of(0.6), dash=dash))
                    elif kind == "harbour":
                        key.items.append(Mark(self.ids(f"key {label}"), label, "ring",
                                              cx + swatch_w / 2.0, middle, swatch_h * 0.42,
                                              "#fbfcfb", colour, self.width_of(0.9)))
                    elif kind == "sounding":
                        key.items.append(Label(self.ids(f"key {label}"), "25",
                                               cx + swatch_w / 2, middle + text * 0.35,
                                               text, colour, anchor="middle", italic=True))
                    elif kind == "border":
                        # The wall map's dash and dot (realm_borders).
                        rule = self.width_of(WALL_BORDER_WIDTH)
                        key.items.append(Lines(self.ids(f"key {label}"), label,
                                               [np.array([[cx, middle], [cx + swatch_w, middle]])],
                                               colour, rule, dash=tuple(round(v * rule, 3)
                                                                        for v in WALL_BORDER_DASH),
                                               cap="butt", exact_dash=True))
                    elif kind.startswith("arrow"):
                        if ":" in kind:
                            ring = np.array([[cx, cy + swatch_h], [cx + swatch_w, cy + swatch_h],
                                             [cx + swatch_w, cy], [cx, cy]])
                            key.items.append(Area(self.ids(f"key {label} water"), label, [ring],
                                                  kind.split(":", 1)[1]))
                        inset = swatch_w * 0.15 if ":" in kind else 0.0
                        tip = np.array([cx + swatch_w - inset, middle])
                        barb = swatch_h * 0.45
                        key.items.append(Lines(self.ids(f"key {label}"), label, [
                            np.array([[cx + inset, middle], tip]),
                            np.array([[tip[0] - barb, middle - barb * 0.6], tip,
                                      [tip[0] - barb, middle + barb * 0.6]])],
                            colour, self.width_of(0.45)))
                    elif kind.startswith("route:"):
                        _route, feature, route_kind = kind.split(":", 2)
                        sample = [np.array([[cx, middle], [cx + swatch_w, middle]])]
                        if feature == "road" and route_kind not in VECTOR_STYLE:
                            key.items.append(Lines(self.ids(f"key {label}"), label, sample,
                                                   ROAD_INK, self.width_of(0.55), opacity=0.9))
                        else:
                            key.items.extend(self.route_lines(f"key {label}", sample, feature,
                                                              route_kind))
                    elif kind.startswith("mark:"):
                        key.items.append(Mark(self.ids(f"key {label}"), label, kind[5:],
                                              cx + swatch_w / 2.0, middle, round(swatch_h * 0.42, 2),
                                              colour, WALL_TEXT_HALO if kind == "mark:triangle" else INK,
                                              self.width_of(0.25)))
                    key.items.append(Label(self.ids(f"key {label} name"), label,
                                           cx + swatch_w + text * 0.6, middle + text * 0.35, text, INK))
                    cy += row
                cx += column_width + gap * 0.6
            bottom = max(bottom, line_top + head * 0.6 + len(columns[0]) * row)
            layer.sublayers.append(key)
            x += block + gap
        for panel in self.panels:
            if not panel[5]:
                x, line_top, bottom = place_panel(panel, x, line_top, bottom)
        if self.exact:
            # An exact sheet keeps its size: build() checks the key fits.
            self.overflow = bottom + margin - self.height
            return
        self.height = round(bottom + margin, 2)
        self.height_mm = self.height / PT_PER_MM

    # -- the whole ------------------------------------------------------

    def build(self, fit: bool = False) -> Optional[VectorMap]:
        """The document. With ``fit``, an exact sheet whose key would run off
        its foot gives None instead (``overflow`` says by how much), so the
        map can be drawn again smaller; without, it is drawn as it is."""
        makers = {
            "ocean": self.ocean, "sea-depths": self.sea_depths, "land": self.land,
            "shaded-relief": self.shaded_relief,
            "lakes": self.lakes, "realm-fills": self.realm_fills,
            "realm-borders": self.realm_borders, "contours": self.contours,
            "coastline": self.coastline, "rivers": self.rivers, "routes": self.routes,
            "railways": self.railways, "river_services": self.river_services, "walls": self.walls,
            "graticule": self.graticule, "settlements": self.settlements,
            "places-of-power": self.places_of_power, "pins": self.pins,
            "harbours": self.harbours,
            "labels": self.labels, "soundings": self.soundings,
            "frame": self.frame, "key": self.key,
            "geology": self.geology, "soils": self.soils, "climate": self.climate,
            "resources": self.resources, "floodplains": self.floodplains,
            "deltas": self.deltas, "currents": self.currents, "winds": self.winds,
            "deposits": self.deposits,
        }
        layers = []
        for layer_id in LAYER_IDS:
            if layer_id in self.layers_on:
                layer = makers[layer_id]()
                if layer_id == "labels":
                    for branch in layer.sublayers:
                        if branch.label != "World name":
                            self.style_names(branch)
                if not layer.empty():
                    layers.append(layer)
        if self.wall and "labels" in self.layers_on:
            # A wall map names every town it marks: one whose name found no
            # room is not drawn, rather than left as an anonymous dot.
            for identifier, tier, holder, mark in self._place_marks:
                if tier == "town" and identifier not in self._named_places:
                    holder.items.remove(mark)
            layers = [layer for layer in layers if not layer.empty()]
        self.lay_out_legends()
        if self.exact:
            if fit and self.overflow > 0.5:
                return None
            # The title, map and key stand in the middle of the sheet's height.
            spare = -self.overflow if self.overflow < 0 else 0.0
            if spare > 0.5:
                shift_layers(layers, 0.0, round(spare / 2.0, 2))
        spec = PROJECTIONS[projection_base(self.projection)]
        world_name = str(self.names.get("world") or "").strip() or "Untitled world"
        turn = ""
        if self.centre:
            turn = (f" turned so {abs(self.centre):.0f}°{'E' if self.centre > 0 else 'W'} "
                    "is at the centre")
        description = [
            f"{world_name}, drawn by CartoVox as a layered vector map.",
            f"Projection: {spec['short']}{turn}.",
        ]
        description.append(
            f"Sheet {self.width_mm:.0f} x {self.height_mm:.0f} mm; one drawing unit is one "
            "point (1/72 inch). Each layer is a named group; names are live text.")
        return VectorMap(
            title=f"{world_name} — vector map", description=" ".join(description),
            width_pt=round(self.width, 2), height_pt=round(self.height, 2),
            width_mm=round(self.width_mm, 2), height_mm=round(self.height_mm, 2),
            projection=self.projection, requested_projection=self.requested,
            centre_lon=self.centre, land=self.options["land"], size=self.options["size"],
            layers=layers, fallback=self.fallback, exact=self.exact,
            orientation=(self.orientation if self.exact
                         else "landscape" if self.width >= self.height else "portrait"))


#: Rebuilt river courses by world, while its saved graph and fields are
#: unchanged. The courses are most of an export's time (about 1.5 s for
#: 3,000 reaches, 4.5 s for 8,000), and an author who takes the SVG and then
#: the PDF, or tries two land fills, asks for the same ones again.
_REACH_CACHE: Dict[tuple, List[Dict[str, Any]]] = {}
_REACH_CACHE_SIZE = 4


def saved_reaches(world_dir: str, shape: Tuple[int, int], radius_km: float
                  ) -> List[Dict[str, Any]]:
    """The world's river reaches with their drawn courses, remembered."""
    from .sphere import Grid
    from .upsample import saved_river_reaches

    from .freshness import stat_stamp
    stamps = tuple(stat_stamp(os.path.join(world_dir, name)) for name in
                   ("world_config.json", "hydrology_graph.json", "world_data.npz"))
    key = (os.path.realpath(world_dir), shape, float(radius_km), stamps)
    if key in _REACH_CACHE:
        return _REACH_CACHE[key]
    try:
        grid = Grid(int(shape[1]), int(shape[0]), float(radius_km))
        reaches = saved_river_reaches(world_dir, grid, as_lists=False)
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
    return _build_document(world_dir, clean_options(**options))


def _build_document(world_dir: str, cleaned: Mapping[str, Any]) -> VectorMap:
    """Build; on an exact sheet whose key would run off its foot, build the
    map again smaller with that much room kept under it (at most twice: the
    key's type shrinks with the map, so the second try nearly always fits)."""
    builder = _Builder(world_dir, cleaned)
    reserve = 0.0
    for attempt in range(3):
        document = builder.build(fit=attempt < 2)
        if document is not None:
            return document
        reserve += builder.overflow + 1.0
        builder = _Builder(world_dir, cleaned, reserve=reserve, source=builder.source)
    raise AssertionError("unreachable")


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


def _diamond(x: float, y: float, radius: float) -> np.ndarray:
    r = radius * 1.25
    return np.array([[x, y - r], [x + r, y], [x, y + r], [x - r, y]])


def _triangle(x: float, y: float, radius: float) -> np.ndarray:
    """A summit's triangle, point up, centred on its place."""
    r = radius * 1.3
    return np.array([[x, y - r], [x + r * 0.95, y + r * 0.6], [x - r * 0.95, y + r * 0.6]])


def _svg_item(item: Any, out: List[str], defs: List[str], indent: str,
              fallback: bool = False) -> None:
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
            "stroke-linecap": item.cap, "stroke-linejoin": "round",
            "stroke-dasharray": None if not item.dash else " ".join(_number(v) for v in item.dash),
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
        elif item.shape == "diamond":
            out.append(f"{indent}<path" + _attrs({**common, "stroke-linejoin": "round",
                                                  "d": path_data([_diamond(item.x, item.y, item.size)], True)}) + "/>")
        elif item.shape == "triangle":
            out.append(f"{indent}<path" + _attrs({**common, "stroke-linejoin": "round",
                                                  "d": path_data([_triangle(item.x, item.y, item.size)], True)}) + "/>")
        else:
            out.append(f"{indent}<circle" + _attrs({**common, "cx": _number(item.x), "cy": _number(item.y),
                                                    "r": _number(item.size)}) + "/>")
    elif isinstance(item, Pin):
        from .pin_icons import svg_mark
        # svg_mark draws the disc 6.2 units across its radius.
        mark = svg_mark(item.icon, item.fill, item.x, item.y, item.size / 6.2)
        out.append(f"{indent}<g" + _attrs({"id": item.id, "inkscape:label": item.label})
                   + ">" + mark + "</g>")
    elif isinstance(item, Picture):
        import base64
        data = "data:image/png;base64," + base64.b64encode(item.png).decode("ascii")
        out.append(f"{indent}<image" + _attrs({
            "id": item.id, "inkscape:label": item.label, "x": _number(item.x), "y": _number(item.y),
            "width": _number(item.width), "height": _number(item.height),
            "preserveAspectRatio": "none", "xlink:href": data}) + "/>")
    elif isinstance(item, Shade):
        import base64
        data = "data:image/png;base64," + base64.b64encode(item.png(*item.pixels())).decode("ascii")
        out.append(f"{indent}<image" + _attrs({
            "id": item.id, "inkscape:label": item.label, "x": _number(item.x), "y": _number(item.y),
            "width": _number(item.width), "height": _number(item.height),
            "preserveAspectRatio": "none", "xlink:href": data}) + "/>")
    elif isinstance(item, Label):
        from .map_name_style import FAMILIES
        family = FAMILIES.get(item.face, SANS if item.sans else SERIF)
        if fallback and needs_fallback(item.text):
            family += ", 'CartoVox Fallback Sans'" if item.sans else ", 'CartoVox Fallback Serif'"
        attrs = {"id": item.id, "font-family": family,
                 "font-size": _number(item.size),
                 "fill": item.fill,
                 "font-style": "italic" if item.italic else None,
                 "font-weight": "bold" if item.bold else None,
                 "letter-spacing": _number(item.spacing) if item.spacing else None,
                 "text-anchor": item.anchor if item.anchor != "start" else None}
        if item.halo and item.outline:
            # The pale edge under the letters, drawn first (paint-order).
            attrs.update({"stroke": item.halo, "stroke-width": _number(_halo_width(item.size) * item.outline),
                          "stroke-linejoin": "round", "paint-order": "stroke"})
        text = escape(item.text)
        if item.plate_opacity:
            x, y, angle = item.x, item.y, 0.0
            if item.path is not None and len(item.path) >= 2:
                x, y, angle = _midpoint_angle(item.path)
            width = item.plate_width + item.size * 0.3
            offset = {"middle": width / 2, "end": width}.get(item.anchor, item.size * 0.15)
            top = y - item.size * (0.65 if item.path is not None else 0.96)
            out.append(f"{indent}<rect" + _attrs({
                "x": _number(x - offset), "y": _number(top), "width": _number(width),
                "height": _number(item.size * 1.25), "fill": item.halo or "#fff",
                "fill-opacity": _number(item.plate_opacity),
                "transform": f"rotate({_number(-angle)} {_number(x)} {_number(y)})" if angle else None,
            }) + "/>")
        if item.path is not None:
            guide = f"{item.id}-path"
            defs.append(f'    <path id={quoteattr(guide)} d={quoteattr(path_data([item.path], False))}/>')
            out.append(f"{indent}<text" + _attrs({**attrs, "text-anchor": "middle"}) + ">"
                       f'<textPath xlink:href="#{guide}" href="#{guide}" startOffset="50%">'
                       f"{text}</textPath></text>")
        else:
            out.append(f"{indent}<text" + _attrs({**attrs, "x": _number(item.x),
                                                  "y": _number(item.y)}) + f">{text}</text>")


def _svg_layer(layer: Layer, out: List[str], defs: List[str], depth: int,
               fallback: bool = False) -> None:
    indent = "  " * depth
    out.append(f"{indent}<g" + _attrs(_layer_attrs(layer)) + ">")
    out.append(f"{indent}  <title>{escape(layer.label)}</title>")
    for item in layer.items:
        _svg_item(item, out, defs, indent + "  ", fallback)
    for sub in layer.sublayers:
        if not sub.empty():
            _svg_layer(sub, out, defs, depth + 1, fallback)
    out.append(f"{indent}</g>")


def to_svg(document: VectorMap) -> str:
    """SVG 1.1 with Inkscape layers; plain attributes, no stylesheet."""
    body: List[str] = []
    defs: List[str] = []
    fallback = any(isinstance(item, Label) and needs_fallback(item.text)
                   for item in walk_items(document.layers))
    if fallback:
        defs.append("    <style>" + svg_fallback_css(False) + svg_fallback_css(True) + "</style>")
    for layer in document.layers:
        _svg_layer(layer, body, defs, 1, fallback)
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

def to_pdf(document: VectorMap, edges: str = "margins") -> bytes:
    """A one-page vector PDF: paths stay paths, names stay selectable text.

    PDF has no layers here; the order is the SVG's, and every name is a real
    text object in an embedded TrueType font. A name set along a line in the
    SVG is set straight along that line's middle here.

    With ``edges="bleed"`` the sheet is the trim of a larger page: 3 mm of
    bleed, hairline crop marks outside it at each corner, and the page's
    TrimBox and BleedBox set, as a print shop asks.
    """
    payload = _render(document, "pdf", edges=edges)
    shades = [item for item in walk_items(document.layers) if isinstance(item, Shade)]
    if shades:
        payload = _fill_shades(payload, shades)
    return _print_boxes(payload, document) if edges == "bleed" else payload


#: The stand-in Matplotlib draws where a shade goes, a size no picture of
#: CartoVox's has: _fill_shades finds it and writes the shade in its place.
SHADE_STUB = (3, 5)


def _shade_stub(shade: Shade) -> np.ndarray:
    """Two inks and two strengths, so Matplotlib writes the stand-in as the
    shade itself is written: an indexed picture with a soft mask."""
    rows, columns = SHADE_STUB
    stub = np.zeros((rows, columns, 4), dtype=np.uint8)
    stub[..., :3] = shade.shadow
    stub[0, 0, :3] = shade.light
    stub[..., 3] = 96
    stub[0, 0, 3] = 32
    return stub


def _stub_turn(image: Any, shade: Shade) -> Tuple[bool, bool]:
    """Whether Matplotlib wrote the stand-in's rows (and columns) reversed:
    where its one light pixel, painted top left, landed in the file."""
    space = image["/ColorSpace"].get_object()
    table = space[3].get_object()
    # A stream, or a string pypdf may have read as text (as pdf_cmyk reads it).
    table = (table.get_data() if hasattr(table, "get_data")
             else getattr(table, "original_bytes", None) or bytes(table))
    entries = [tuple(table[i:i + 3]) for i in range(0, len(table) - 2, 3)]
    light = entries.index(tuple(shade.light)) if tuple(shade.light) in entries else 0
    rows, columns = SHADE_STUB
    depth = int(image.get("/BitsPerComponent", 8))
    data = np.frombuffer(image.get_data(), dtype=np.uint8)
    if depth == 8:
        index = data[:rows * columns].reshape(rows, columns)
    else:
        index = np.unpackbits(data.reshape(rows, -1), axis=1, bitorder="big")
        index = index.reshape(rows, -1, depth)[:, :columns]
        index = (index * (1 << np.arange(depth - 1, -1, -1))).sum(axis=2)
    row, column = (int(v[0]) for v in np.nonzero(index == light))
    return row == rows - 1, column == columns - 1


def _fill_shades(payload: bytes, shades: Sequence[Shade]) -> bytes:
    """Write each shade into the stand-in drawn for it, at the shade's own
    resolution: a one-bit picture of which ink (shadow or light) and a
    soft mask of its strength, each compressed a band of rows at a time.

    Matplotlib would hold a picture four times over as RGBA floats on its
    way into the file; a 24 x 36 inch poster's relief is 50 million pixels,
    so it is written here instead, in the place and order Matplotlib drew
    the stand-in, which keeps it under the lakes and over the land.
    """
    import re
    import zlib

    from pypdf import PdfWriter
    from pypdf.generic import ArrayObject, ByteStringObject, NameObject, NumberObject

    writer = PdfWriter(clone_from=io.BytesIO(payload))
    remaining = list(shades)
    for page in writer.pages:
        resources = page.get("/Resources")
        xobjects = resources.get("/XObject") if resources else None
        if not xobjects:
            continue
        xobjects = xobjects.get_object()
        content = page.get_contents().get_data()
        for match in re.finditer(rb"/([^\s/\[\]()<>{}%]+)\s+Do\b", content):
            name = "/" + match.group(1).decode("latin-1")
            image = xobjects.get(name)
            image = image.get_object() if image is not None else None
            if (image is None or not remaining or image.get("/Subtype") != "/Image"
                    or (int(image.get("/Height", 0)), int(image.get("/Width", 0))) != SHADE_STUB
                    or "/SMask" not in image):
                continue
            shade = remaining.pop(0)
            flip_rows, flip_columns = _stub_turn(image, shade)
            columns, rows = shade.pixels()
            inks, strengths = zlib.compressobj(6), zlib.compressobj(6)
            ink_parts: List[bytes] = []
            strength_parts: List[bytes] = []
            # Matplotlib stores a picture as its matrix draws it (bottom row
            # first under a sheet whose y runs down): the stand-in's light
            # pixel, painted at its top left, says which way.
            tops = list(range(0, rows, RELIEF_BAND_ROWS))
            for top in (reversed(tops) if flip_rows else tops):
                bottom = min(rows, top + RELIEF_BAND_ROWS)
                strength, lit = shade.paint(columns, rows, top, bottom)
                if flip_rows:
                    strength, lit = strength[::-1], lit[::-1]
                if flip_columns:
                    strength, lit = strength[:, ::-1], lit[:, ::-1]
                # One bit a pixel, each row padded to a byte, high bit first.
                ink_parts.append(inks.compress(np.packbits(lit, axis=1).tobytes()))
                strength_parts.append(strengths.compress(np.ascontiguousarray(strength).tobytes()))
            ink_parts.append(inks.flush())
            strength_parts.append(strengths.flush())
            mask = image["/SMask"].get_object()
            for stream, data, depth, space in (
                    (image, b"".join(ink_parts), 1, ArrayObject([
                        NameObject("/Indexed"), NameObject("/DeviceRGB"), NumberObject(1),
                        ByteStringObject(bytes(shade.shadow) + bytes(shade.light))])),
                    (mask, b"".join(strength_parts), 8, NameObject("/DeviceGray"))):
                for key in ("/DecodeParms", "/Decode", "/Interpolate"):
                    if key in stream:
                        del stream[key]
                stream[NameObject("/Width")] = NumberObject(columns)
                stream[NameObject("/Height")] = NumberObject(rows)
                stream[NameObject("/BitsPerComponent")] = NumberObject(depth)
                stream[NameObject("/ColorSpace")] = space
                stream[NameObject("/Filter")] = NameObject("/FlateDecode")
                # Already compressed: set as pypdf holds a stream it read,
                # with no decoded copy of the stand-in left to write.
                stream._data = data
                if hasattr(stream, "decoded_self"):
                    stream.decoded_self = None
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


def _bleed_sheet(document: VectorMap) -> Dict[str, float]:
    """The trimmed sheet on its larger page, in inches (pdf_atlas's shape)."""
    from .pdf_atlas import BLEED_MM, SLUG_MM
    slug = SLUG_MM / 25.4
    width, height = document.width_pt / 72.0, document.height_pt / 72.0
    return {"trim_w": width, "trim_h": height, "offset": slug,
            "sheet_w": width + 2 * slug, "sheet_h": height + 2 * slug,
            "bleed": BLEED_MM / 25.4}


def _print_boxes(payload: bytes, document: VectorMap) -> bytes:
    """Set the page's TrimBox and BleedBox, the boxes a press reads."""
    from pypdf import PdfWriter
    from pypdf.generic import RectangleObject

    sheet = _bleed_sheet(document)
    writer = PdfWriter(clone_from=io.BytesIO(payload))
    pt, off, bleed = 72.0, sheet["offset"], sheet["bleed"]
    trim = [off * pt, off * pt, (off + sheet["trim_w"]) * pt, (off + sheet["trim_h"]) * pt]
    for page in writer.pages:
        page.trimbox = RectangleObject(trim)
        page.bleedbox = RectangleObject([trim[0] - bleed * pt, trim[1] - bleed * pt,
                                         trim[2] + bleed * pt, trim[3] + bleed * pt])
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


def to_png(document: VectorMap, width_px: int) -> bytes:
    """The same drawing as the PDF, rasterised ``width_px`` pixels wide."""
    return _render(document, "png", dpi=72.0 * int(width_px) / document.width_pt)


def _render(document: VectorMap, fmt: str, dpi: float = 72.0, edges: str = "margins") -> bytes:
    import logging

    import matplotlib
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    from matplotlib.backends.backend_pdf import FigureCanvasPdf
    from matplotlib.collections import LineCollection
    from matplotlib.figure import Figure
    from matplotlib.patches import Circle, PathPatch, Polygon, Rectangle
    from matplotlib.path import Path as MplPath

    logging.getLogger("matplotlib.font_manager").setLevel(logging.ERROR)
    width, height = document.width_pt, document.height_pt
    with matplotlib.rc_context({"pdf.fonttype": 42, "pdf.compression": 6,
                                "svg.fonttype": "none"}):
        if edges == "bleed":
            # The sheet is the trim, in the middle of a page grown by the
            # bleed, the crop marks and a spare millimetre on every side.
            from .pdf_atlas import _crop_marks
            sheet = _bleed_sheet(document)
            sw, sh, off = sheet["sheet_w"], sheet["sheet_h"], sheet["offset"]
            figure = Figure(figsize=(sw, sh), dpi=72)
            (FigureCanvasPdf if fmt == "pdf" else FigureCanvasAgg)(figure)
            furniture = figure.add_axes((0, 0, 1, 1), zorder=-1)
            furniture.set_axis_off()
            furniture.set_xlim(0, sw)
            furniture.set_ylim(0, sh)
            _crop_marks(furniture, sheet)
            axes = figure.add_axes((off / sw, off / sh, sheet["trim_w"] / sw, sheet["trim_h"] / sh))
        else:
            figure = Figure(figsize=(width / 72.0, height / 72.0), dpi=72)
            (FigureCanvasPdf if fmt == "pdf" else FigureCanvasAgg)(figure)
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
                dash = item.dash
                if dash and item.exact_dash and item.width > 0:
                    # Matplotlib scales a dash by the line's width.
                    dash = tuple(value / item.width for value in dash)
                collection = LineCollection(
                    segments, colors=item.stroke, linewidths=item.width, alpha=item.opacity,
                    capstyle=item.cap, joinstyle="round",
                    linestyles=[(0, dash)] if dash else "solid", zorder=order())
                axes.add_collection(collection)
            elif isinstance(item, Mark):
                style = dict(facecolor=item.fill, edgecolor=item.stroke,
                             linewidth=item.stroke_width, zorder=order())
                if item.shape == "square":
                    axes.add_patch(Rectangle((item.x - item.size, item.y - item.size),
                                             2 * item.size, 2 * item.size, **style))
                elif item.shape == "star":
                    axes.add_patch(Polygon(_star(item.x, item.y, item.size), closed=True, **style))
                elif item.shape == "diamond":
                    axes.add_patch(Polygon(_diamond(item.x, item.y, item.size), closed=True, **style))
                elif item.shape == "triangle":
                    axes.add_patch(Polygon(_triangle(item.x, item.y, item.size), closed=True, **style))
                else:
                    axes.add_patch(Circle((item.x, item.y), item.size, **style))
            elif isinstance(item, Pin):
                from .pin_icons import path as icon_path
                from .svg_path import polylines
                scale = item.size / 6.2
                axes.add_patch(Circle((item.x, item.y), item.size, facecolor=item.fill,
                                      edgecolor="#1b1b1b", linewidth=0.8 * scale, zorder=order()))
                strokes = [np.vstack([points, points[:1]]) if closed else points
                           for points, closed in polylines(icon_path(item.icon) or "")]
                if strokes:
                    axes.add_collection(LineCollection(
                        [stroke * scale + (item.x, item.y) for stroke in strokes],
                        colors="#ffffff", linewidths=1.2 * scale, capstyle="round",
                        joinstyle="round", zorder=order()))
            elif isinstance(item, Picture):
                from PIL import Image as PILImage
                with PILImage.open(io.BytesIO(item.png)) as picture:
                    pixels = np.asarray(picture.convert("RGBA"))
                # A PDF keeps a picture's own pixels when they are already
                # PRINT_DPI or finer at its printed size; a coarser one is
                # resampled to PRINT_DPI (savefig's dpi below), never down
                # to the page's 72 points to the inch.
                native = pixels.shape[1] / max(item.width / 72.0, 1e-9)
                axes.imshow(pixels, extent=(item.x, item.x + item.width, item.y + item.height, item.y),
                            interpolation=("none" if fmt == "pdf" and native >= PRINT_DPI - 0.5
                                           else "bilinear"), zorder=order())
            elif isinstance(item, Shade):
                extent = (item.x, item.x + item.width, item.y + item.height, item.y)
                if fmt == "pdf":
                    # A stand-in the shade is written over (_fill_shades).
                    axes.imshow(_shade_stub(item), extent=extent, interpolation="none",
                                aspect="auto", zorder=order())
                else:
                    columns, rows = item.pixels(min(item.dpi, dpi))
                    axes.imshow(item.rgba(columns, rows), extent=extent, interpolation="bilinear",
                                aspect="auto", zorder=order())
            elif isinstance(item, Label):
                x, y, angle = item.x, item.y, 0.0
                if item.path is not None and len(item.path) >= 2:
                    x, y, angle = _midpoint_angle(item.path)
                text = dict(fontsize=item.size, color=item.fill,
                            family=PDF_SANS if item.sans else PDF_SERIF,
                            style="italic" if item.italic else "normal",
                            weight="bold" if item.bold else "normal",
                            ha={"start": "left", "end": "right"}.get(item.anchor, "center"),
                            va="baseline" if item.path is None else "center",
                            rotation=angle, rotation_mode="anchor")
                if item.face:
                    from matplotlib.font_manager import FontProperties
                    from .atlas import _face_path
                    from .map_name_style import FACES
                    face = FontProperties(fname=_face_path(FACES[item.face]))
                    if any(not path_covers(face.get_file(), ch) for ch in item.text):
                        from .glyph_fallback import mpl_font_dir
                        import os
                        fallback_name = "DejaVuSans.ttf" if item.sans else "DejaVuSerif.ttf"
                        face = FontProperties(fname=os.path.join(mpl_font_dir(), fallback_name))
                    text["fontproperties"] = face
                if item.plate_opacity:
                    text["bbox"] = dict(boxstyle="square,pad=0.15", facecolor=item.halo or "#fff",
                                        edgecolor="none", alpha=item.plate_opacity)
                if item.halo and item.outline:
                    # The pale edge as outlines under the name, which itself
                    # stays live text in the embedded font.
                    from matplotlib.patheffects import Stroke
                    axes.text(x, y, item.text, zorder=order(), path_effects=[Stroke(
                        linewidth=_halo_width(item.size) * item.outline, foreground=item.halo,
                        joinstyle="round")], **text)
                    text.pop("bbox", None)
                axes.text(x, y, item.text, zorder=order(), **text)

        def walk(layer: Layer) -> None:
            for item in layer.items:
                draw(item)
            for sub in layer.sublayers:
                walk(sub)

        for layer in document.layers:
            walk(layer)
        axes.set_xlim(0, width)
        axes.set_ylim(height, 0)
        buffer = io.BytesIO()
        if fmt == "pdf":
            # The dpi is the pictures' only: paths and text stay vector.
            figure.savefig(buffer, format="pdf", dpi=PRINT_DPI, metadata={
                "Title": document.title, "Subject": document.description,
                "Creator": "CartoVox"})
        else:
            figure.patch.set_facecolor("white")
            figure.savefig(buffer, format="png", dpi=dpi, metadata={
                "Title": document.title, "Description": document.description,
                "Software": "CartoVox"})
    return buffer.getvalue()


def _halo_width(size: float) -> float:
    """The stroke of a name's pale edge, in points: about a fifth of its
    size, never so wide that a large name sits in a pale band."""
    return round(min(max(0.8, size * 0.22), 3.0), 2)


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

def vector_file_suffix(fmt: str, edges: str, colour: str = "srgb") -> str:
    """What tells a print-ready PDF from the plain one in a file name (the
    atlas's "-print" and "-cmyk")."""
    if fmt != "pdf":
        return ""
    return ("-print" if edges == "bleed" else "") + ("-cmyk" if colour == "cmyk" else "")


def _record_options(cleaned: Mapping[str, Any]) -> Dict[str, Any]:
    """The choices as a saved record holds them (lists, not tuples)."""
    import json
    return json.loads(json.dumps(dict(cleaned)))


def write_sheet_file(target, payload: bytes, options, metadata):
    """Publish a sheet and record the measurements of the same finished PDF."""
    import json

    from .freshness import file_hash

    target = os.fspath(target)
    directory = os.path.dirname(target)
    os.makedirs(directory, exist_ok=True)
    record_path = target + ".json"
    handle, temporary = tempfile.mkstemp(dir=directory, suffix=".tmp")
    facts = None
    record = None
    try:
        with os.fdopen(handle, "wb") as stream:
            stream.write(payload)
        if options["colour"] == "cmyk":
            from .pdf_cmyk import convert_pdf
            convert_pdf(temporary)
        if options["format"] == "pdf":
            from .pdf_preflight import inspect_pdf
            facts = {**inspect_pdf(temporary), **metadata}
            record = {"options": _record_options(options), "pdf_hash": file_hash(temporary),
                      "facts": facts}
        replace_file(temporary, target)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)
    if record is not None:
        handle, temporary = tempfile.mkstemp(dir=directory, suffix=".tmp")
        try:
            with os.fdopen(handle, "w", encoding="utf-8") as stream:
                json.dump(record, stream, indent=1)
            replace_file(temporary, record_path)
        finally:
            if os.path.exists(temporary):
                os.unlink(temporary)
    elif os.path.exists(record_path):
        os.unlink(record_path)
    return facts


def sheet_preflight(target, options):
    """Read the recorded check only if it still matches the bytes and choices."""
    import json

    from .freshness import file_hash

    try:
        with open(os.fspath(target) + ".json", encoding="utf-8") as stream:
            record = json.load(stream)
        if (isinstance(record, dict) and record.get("options") == _record_options(options)
                and record.get("pdf_hash") == file_hash(target)):
            return record.get("facts")
    except (OSError, ValueError):
        pass
    return None


def export_vector_map(world_dir: str, **options: Any) -> Dict[str, Any]:
    """Write the file under ``exports/`` and say what it is.

    A PDF is measured once written (world/pdf_preflight.py) and the facts
    kept beside it as ``<file>.json``, so the export panel can say what the
    file is from the file itself; "cmyk" separates it first (world/pdf_cmyk.py).
    """
    cleaned = clean_options(**options)
    fmt = cleaned["format"]
    if cleaned["colour"] == "cmyk":
        from . import pdf_cmyk
        if not pdf_cmyk.available():
            raise ValueError(pdf_cmyk.UNAVAILABLE)
    document = _build_document(world_dir, cleaned)
    payload = (to_svg(document).encode("utf-8") if fmt == "svg"
               else to_pdf(document, edges=cleaned["edges"]))
    suffix = vector_file_suffix(fmt, cleaned["edges"], cleaned["colour"])
    target = os.path.join(world_dir, "exports", f"vector_map{suffix}.{fmt}")
    facts = write_sheet_file(target, payload, cleaned, {
        "exact": document.exact, "orientation": document.orientation,
        "unit": cleaned["page_unit"], "relief": "shaded-relief" in cleaned["layers"],
        "style": cleaned["style"],
    })
    size = os.path.getsize(target)
    return {"path": target, "format": fmt, "bytes": size, "edges": cleaned["edges"],
            "colour": cleaned["colour"], "projection": document.projection,
            "fallback": document.fallback, "preflight": facts,
            "content_type": "image/svg+xml" if fmt == "svg" else "application/pdf"}


def vector_map_plan(world_dir: str, **options: Any) -> Dict[str, Any]:
    """What a vector map with these choices will be, before it is drawn, and
    what the last file written with exactly these choices measured, if it is
    still the file on disk.

    The sheet is laid out (not traced): an exact poster's size and the way it
    stands are known now; a paper width's height waits on its key.
    """
    cleaned = clean_options(**options)
    if not os.path.isfile(os.path.join(world_dir, "world_data.npz")):
        raise FileNotFoundError("world_data.npz is required to draw this world")
    sheet = sheet_projection(world_dir, cleaned)
    layout = sheet_layout(cleaned, sheet_aspect(sheet["projection"]), "labels" in cleaned["layers"])
    from . import pdf_cmyk
    predicted = {
        "format": cleaned["format"], "size": cleaned["size"], "exact": layout["exact"],
        "unit": cleaned["page_unit"], "edges": cleaned["edges"], "colour": cleaned["colour"],
        "width_in": round(layout["width"] / 72.0, 3),
        "height_in": round(layout["height"] / 72.0, 3) if layout["exact"] else None,
        "orientation": layout["orientation"] if layout["exact"] else None,
        "relief_dpi": PRINT_DPI if "shaded-relief" in cleaned["layers"] else None,
        "style": cleaned["style"],
    }
    measured = None
    if cleaned["format"] == "pdf":
        suffix = vector_file_suffix("pdf", cleaned["edges"], cleaned["colour"])
        target = os.path.join(world_dir, "exports", f"vector_map{suffix}.pdf")
        measured = sheet_preflight(target, cleaned)
    return {"predicted": predicted, "measured": measured,
            "cmyk_available": pdf_cmyk.available()}

