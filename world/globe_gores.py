"""Paper globe gores: the world as orange-peel strips to cut out and glue.

The paper companion to the printed globe (world/print_globe.py) and the
folding polyhedral map (world/polyhedral_map.py). The sphere is cut along
12 or 24 meridians into gores. Each gore is drawn in the polyconic
projection centred on its own middle meridian, the projection globe makers
have used for gores since the nineteenth century: the middle meridian and
every parallel keep their true length, so the gore is exactly a twelfth (or
a twenty-fourth) of the circumference wide at the equator and its parallels
meet the next gore's parallels where the two are glued. The two meridian
edges of neighbouring gores are mirror images, so they are the same length
and close without a gap.

With polar caps the gores stop at 70 degrees and each pole is a disc in
orthographic projection, whose rim is exactly the 70th parallel's length, so
the cap's rim meets the gores' tops all the way round.

Every gore carries glue tabs on its eastern edge, which tuck under the next
gore; the cut line is solid, the fold line dashed and light, and each gore's
number stands in the margin under it. The sheets are sized for one paper
size: the globe is as large as the paper allows (or as large as fits all on
one sheet), its finished diameter is printed in the title cartouche with how
to put it together, and no gore is ever split across sheets.

The land is the look on screen the polyhedral map warps (relief, biomes,
political or any map drawn on request), resampled into every gore at 300
dots per inch. The PDF keeps the cut and fold lines as vectors with the
pictures at full resolution; the SVG stacks the sheets one under another
with each in its own layer, for a cutting machine.
"""
from __future__ import annotations

import io
import math
import os
import tempfile
from dataclasses import dataclass, field
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

import numpy as np
from PIL import Image

from . import vector_map as vm
from .windows_safe import replace_file

FORMATS = ("pdf", "svg")
GORE_COUNTS = (12, 24)
#: Paper sizes on offer, portrait (width, height) in millimetres.
PAPERS_MM = {"a4": (210.0, 297.0), "a3": (297.0, 420.0),
             "letter": (215.9, 279.4), "tabloid": (279.4, 431.8)}
ORIENTATIONS = ("auto", "portrait", "landscape")
#: The largest globe the paper allows on as many sheets as it takes, or the
#: largest whose gores all fit on one sheet.
FITS = ("largest", "one-page")
#: Where gores stop when the poles are caps.
CAP_LATITUDE = 70.0
RASTER_DPI = 300
MARGIN_MM = 10.0
#: The cartouche band at the top of every sheet.
BAND_MM = 34.0
#: Under each gore, its number.
NUMBER_MM = 7.0
GAP_MM = 2.0
#: The picture runs this far past the cut line, so a cut a hair outside
#: still lands on the map rather than on white paper.
BLEED_MM = 0.6
#: Glue tabs cover this many degrees of latitude each.
TAB_STEP_DEG = 10.0
#: Without caps, the tabs stop this far from the poles, where the gores'
#: points simply meet.
TAB_POLE_DEG = 80.0
SMALLEST_MM = 20.0
#: The largest globe gives way to one on a sheet fewer that is at least
#: this share of its diameter.
SHEET_SAVING = 0.9
CUT_INK = vm.INK
FOLD_INK = "#8f857a"
TAB_FILL = "#f1ece1"
NUMBER_INK = "#5a4632"
SVG_SHEET_GAP_MM = 12.0

_POLE = math.pi / 2.0 - 1e-9


# ---------------------------------------------------------------------------
# The projection
# ---------------------------------------------------------------------------

def gore_forward(lat: Any, dlon: Any) -> Tuple[np.ndarray, np.ndarray]:
    """The polyconic projection on the unit sphere: latitude and longitude
    from the gore's middle meridian, in radians, to (x east, y north) in
    radii, the gore's middle meridian at x = 0 and the equator at y = 0.

    Written with sinc so it has no special case at the equator: the usual
    form x = cot(lat) sin(E), y = lat + cot(lat) (1 - cos E), E = dlon
    sin(lat), divides by zero there."""
    phi = np.asarray(lat, dtype=np.float64)
    lam = np.asarray(dlon, dtype=np.float64)
    e = lam * np.sin(phi)
    cos = np.cos(phi)
    x = cos * lam * np.sinc(e / np.pi)
    y = phi + cos * lam * np.sin(e / 2.0) * np.sinc(e / (2.0 * np.pi))
    return x, y


def gore_inverse(x: Any, y: Any, iterations: int = 24
                 ) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """(lat, dlon, found) for points of a gore, by Newton's method from the
    sinusoidal guess; ``found`` is False where no point of the sphere lands
    there (past a pole)."""
    x = np.asarray(x, dtype=np.float64).ravel()
    y = np.asarray(y, dtype=np.float64).ravel()
    phi = np.clip(y, -_POLE, _POLE)
    lam = np.clip(x / np.maximum(np.cos(phi), 0.05), -math.pi, math.pi)
    active = np.ones(x.size, dtype=bool)
    step = 1e-7
    for _ in range(iterations):
        index = np.flatnonzero(active)
        if not index.size:
            break
        p, q = phi[index], lam[index]
        fx, fy = gore_forward(p, q)
        rx, ry = fx - x[index], fy - y[index]
        done = np.hypot(rx, ry) < 1e-11
        ax, ay = gore_forward(p + step, q)
        bx, by = gore_forward(p, q + step)
        j11, j21 = (ax - fx) / step, (ay - fy) / step
        j12, j22 = (bx - fx) / step, (by - fy) / step
        det = j11 * j22 - j12 * j21
        det = np.where(np.abs(det) < 1e-14, 1e-14, det)
        phi[index] = np.clip(p - (j22 * rx - j12 * ry) / det, -_POLE, _POLE)
        lam[index] = np.clip(q - (j11 * ry - j21 * rx) / det, -math.pi, math.pi)
        active[index[done]] = False
    fx, fy = gore_forward(phi, lam)
    found = np.hypot(fx - x, fy - y) < 1e-7
    return phi, lam, found


def half_width(gores: int) -> float:
    """Half a gore's span of longitude, in radians."""
    return math.pi / gores


def gore_top(caps: bool) -> float:
    """The latitude a gore stops at, in radians."""
    return math.radians(CAP_LATITUDE) if caps else math.pi / 2.0


def gore_extent(gores: int, caps: bool) -> Tuple[float, float]:
    """A gore's half width (at the equator) and half height, in radii."""
    half = half_width(gores)
    _x, y = gore_forward(gore_top(caps), half)
    return half, float(y)


def gore_edge(gores: int, lats: Sequence[float], side: int = 1) -> np.ndarray:
    """Points of a gore's eastern (side 1) or western (side -1) edge at
    ``lats`` (radians), as (x, y) in radii."""
    lats = np.asarray(lats, dtype=np.float64)
    x, y = gore_forward(lats, np.full_like(lats, side * half_width(gores)))
    return np.column_stack([x, y])


def gore_outline(gores: int, caps: bool, step_deg: float = 0.5) -> np.ndarray:
    """A gore's outline anticlockwise from its south-west corner, in radii."""
    top = gore_top(caps)
    half = half_width(gores)
    count = max(8, int(round(math.degrees(2 * top) / step_deg)) + 1)
    lats = np.linspace(-top, top, count)
    west = gore_edge(gores, lats, -1)
    east = gore_edge(gores, lats[::-1], 1)
    parts = [west]
    if caps:
        lons = np.linspace(-half, half, 24)[1:-1]
        parts.append(np.column_stack(gore_forward(np.full_like(lons, top), lons)))
    parts.append(east)
    if caps:
        lons = np.linspace(half, -half, 24)[1:-1]
        parts.append(np.column_stack(gore_forward(np.full_like(lons, -top), lons)))
    ring = np.vstack(parts)
    if not caps:
        # The western and eastern edges meet in a point at each pole.
        ring = ring[np.r_[True, np.hypot(*np.diff(ring, axis=0).T) > 1e-12]]
        if np.hypot(*(ring[0] - ring[-1])) < 1e-12:
            ring = ring[:-1]
    return ring


def gore_centre_lon(index: int, gores: int) -> float:
    """Gore ``index`` (from 0)'s middle meridian in degrees; gore 1 starts
    at 180 W and they run eastwards."""
    return -180.0 + (index + 0.5) * 360.0 / gores


def cap_radius(caps_lat_deg: float = CAP_LATITUDE) -> float:
    """A polar cap's radius in radii: orthographic, so its rim is the
    parallel's true length."""
    return math.cos(math.radians(caps_lat_deg))


# ---------------------------------------------------------------------------
# Options and the plan
# ---------------------------------------------------------------------------

def clean_options(*, fmt: Any = "pdf", gores: Any = 12, caps: Any = False, paper: Any = "a4",
                  orientation: Any = "auto", fit: Any = "largest") -> Dict[str, Any]:
    """Validated choices; raises ValueError with an author-facing reason."""
    fmt = str(fmt or "pdf").strip().lower()
    if fmt not in FORMATS:
        raise ValueError("Paper globe gores are written as PDF or SVG.")
    try:
        count = int(gores if gores not in (None, "") else 12)
    except (TypeError, ValueError):
        raise ValueError("A paper globe has 12 or 24 gores.") from None
    if count not in GORE_COUNTS:
        raise ValueError("A paper globe has 12 or 24 gores.")
    paper = str(paper or "a4").strip().lower()
    if paper not in PAPERS_MM:
        raise ValueError("Paper globe gores are laid out on A4, A3, US Letter or US Tabloid paper.")
    orientation = str(orientation or "auto").strip().lower()
    if orientation not in ORIENTATIONS:
        raise ValueError("The sheets are portrait, landscape, or whichever makes the larger globe.")
    fit = str(fit or "largest").strip().lower()
    if fit not in FITS:
        raise ValueError("The globe is the largest the paper allows, or the largest on one sheet.")
    return {"format": fmt, "gores": count, "caps": _flag(caps), "paper": paper,
            "orientation": orientation, "fit": fit}


def _flag(value: Any) -> bool:
    if isinstance(value, str):
        return value.strip().lower() in ("1", "true", "yes", "on")
    return bool(value)


def tab_depth_mm(diameter_mm: float, gores: int) -> float:
    """How far a glue tab reaches past its edge: a fifth of a gore's width,
    between 3 and 6 mm."""
    return float(np.clip(0.2 * math.pi * diameter_mm / gores, 3.0, 6.0))


@dataclass
class _Item:
    kind: str           # "gore" or "caps"
    index: int          # the gore's index from 0; caps: 0 for both, 1 north, 2 south
    width: float
    height: float
    x: float = 0.0
    y: float = 0.0


@dataclass
class Layout:
    diameter_mm: float
    gores: int
    caps: bool
    paper: str
    orientation: str
    page_mm: Tuple[float, float]
    tab_mm: float
    sheets: List[List[_Item]] = field(default_factory=list)

    @property
    def radius_mm(self) -> float:
        return self.diameter_mm / 2.0


def _items(diameter: float, gores: int, caps: bool) -> Tuple[List[_Item], float]:
    radius = diameter / 2.0
    tab = tab_depth_mm(diameter, gores)
    half, high = gore_extent(gores, caps)
    width = 2.0 * half * radius + tab + BLEED_MM
    height = 2.0 * high * radius + 2.0 * BLEED_MM + NUMBER_MM
    items = [_Item("gore", index, width, height) for index in range(gores)]
    if caps:
        side = 2.0 * (cap_radius() * radius + tab) + 2.0
        if 2.0 * side + GAP_MM <= height:
            items.append(_Item("caps", 0, side, 2.0 * side + GAP_MM))
        else:
            items += [_Item("caps", 1, side, side), _Item("caps", 2, side, side)]
    return items, tab


def _pack(items: List[_Item], avail: Tuple[float, float]) -> Optional[List[List[_Item]]]:
    """Shelves left to right, top to bottom; a new sheet when one is full.
    None when an item is larger than a sheet."""
    width, height = avail
    sheets: List[List[_Item]] = [[]]
    x = y = row = 0.0
    for item in items:
        if item.width > width + 1e-9 or item.height > height + 1e-9:
            return None
        if x > 0.0 and x + item.width > width + 1e-9:
            x, y, row = 0.0, y + row + GAP_MM, 0.0
        if y + item.height > height + 1e-9:
            sheets.append([])
            x = y = row = 0.0
        sheets[-1].append(_Item(item.kind, item.index, item.width, item.height, x, y))
        x += item.width + GAP_MM
        row = max(row, item.height)
    return sheets


def _available(page: Tuple[float, float]) -> Tuple[float, float]:
    return page[0] - 2.0 * MARGIN_MM, page[1] - 2.0 * MARGIN_MM - BAND_MM


def _fits(diameter: float, gores: int, caps: bool, page: Tuple[float, float],
          most: Optional[int] = None) -> Optional[List[List[_Item]]]:
    """The sheets at ``diameter`` mm, or None when a gore will not fit a
    sheet or it takes more than ``most`` sheets."""
    items, _tab = _items(diameter, gores, caps)
    sheets = _pack(items, _available(page))
    if sheets is None or (most is not None and len(sheets) > most):
        return None
    return sheets


def _centre(sheets: List[List[_Item]], avail: Tuple[float, float]) -> None:
    """Each sheet's block of gores in the middle of its width."""
    for sheet in sheets:
        right = max(item.x + item.width for item in sheet)
        shift = max(0.0, (avail[0] - right) / 2.0)
        for item in sheet:
            item.x += shift


def _largest(gores: int, caps: bool, page: Tuple[float, float],
             most: Optional[int] = None) -> Optional[float]:
    low, high = SMALLEST_MM, 2.0 * max(page)
    if _fits(low, gores, caps, page, most) is None:
        return None
    for _ in range(48):
        middle = (low + high) / 2.0
        if _fits(middle, gores, caps, page, most) is None:
            high = middle
        else:
            low = middle
    # A whole millimetre, so the cartouche's figure is the globe's.
    return float(math.floor(low))


def plan_layout(**options: Any) -> Layout:
    """The globe's diameter and every gore's place on every sheet."""
    cleaned = clean_options(**options)
    gores, caps, fit = cleaned["gores"], cleaned["caps"], cleaned["fit"]
    portrait = PAPERS_MM[cleaned["paper"]]
    turns = ("portrait", "landscape") if cleaned["orientation"] == "auto" else (cleaned["orientation"],)
    best: Optional[Layout] = None
    for turn in turns:
        page = portrait if turn == "portrait" else (portrait[1], portrait[0])
        diameter = _largest(gores, caps, page, 1 if fit == "one-page" else None)
        if diameter is None:
            continue
        sheets = _fits(diameter, gores, caps, page)
        if sheets is None:
            continue
        # A sheet saved is worth a globe a little smaller: the largest globe
        # on one sheet fewer, while it stays within SHEET_SAVING of the largest.
        while len(sheets) > 1:
            fewer = _largest(gores, caps, page, len(sheets) - 1)
            if fewer is None or fewer < diameter * SHEET_SAVING:
                break
            diameter, sheets = fewer, _fits(fewer, gores, caps, page)
        layout = Layout(diameter, gores, caps, cleaned["paper"], turn, page,
                        tab_depth_mm(diameter, gores), sheets)
        if best is None or (diameter, -len(sheets)) > (best.diameter_mm, -len(best.sheets)):
            best = layout
    if best is None:
        raise ValueError("This many gores do not fit on that paper; choose larger paper or fewer gores.")
    _centre(best.sheets, _available(best.page_mm))
    return best


def plan_summary(layout: Layout) -> Dict[str, Any]:
    """What the setup says before the download: the globe's size and the sheets."""
    return {
        "diameter_mm": layout.diameter_mm,
        "diameter_in": round(layout.diameter_mm / 25.4, 1),
        "circumference_mm": round(math.pi * layout.diameter_mm, 1),
        "gores": layout.gores, "caps": layout.caps, "paper": layout.paper,
        "orientation": layout.orientation, "page_mm": list(layout.page_mm),
        "sheets": len(layout.sheets), "tab_mm": round(layout.tab_mm, 1),
        "raster_dpi": RASTER_DPI,
    }


# ---------------------------------------------------------------------------
# Pictures
# ---------------------------------------------------------------------------

def _sample(source: np.ndarray, lon: np.ndarray, lat: np.ndarray, valid: np.ndarray) -> np.ndarray:
    from .projection import _sample_projection_row
    return _sample_projection_row(source, lon, lat, valid)


def _png(pixels: np.ndarray) -> bytes:
    buffer = io.BytesIO()
    Image.fromarray(pixels, mode="RGBA").save(buffer, format="PNG", compress_level=6)
    return buffer.getvalue()


def _pixels(size_mm: float) -> int:
    return max(2, int(math.ceil(size_mm / 25.4 * RASTER_DPI)))


def gore_picture(source: np.ndarray, layout: Layout, index: int) -> Tuple[bytes, float, float]:
    """Gore ``index``'s map at RASTER_DPI, transparent round it, with the
    size in millimetres of the box it fills (centred on the gore)."""
    radius = layout.radius_mm
    half, high = gore_extent(layout.gores, layout.caps)
    width_mm = 2.0 * (half * radius + BLEED_MM)
    height_mm = 2.0 * (high * radius + BLEED_MM)
    columns, rows = _pixels(width_mm), _pixels(height_mm)
    width_mm, height_mm = columns * 25.4 / RASTER_DPI, rows * 25.4 / RASTER_DPI
    xs = ((np.arange(columns) + 0.5) / columns - 0.5) * width_mm / radius
    ys = (0.5 - (np.arange(rows) + 0.5) / rows) * height_mm / radius
    gx, gy = np.meshgrid(xs, ys)
    lat, dlon, found = gore_inverse(gx, gy)
    bleed = BLEED_MM / radius
    top = gore_top(layout.caps)
    valid = found & (np.abs(dlon) <= half + bleed / np.maximum(np.cos(lat), 0.2)) \
        & (np.abs(lat) <= top + bleed)
    centre = math.radians(gore_centre_lon(index, layout.gores))
    lon = (centre + dlon + math.pi) % (2.0 * math.pi) - math.pi
    pixels = _sample(source, lon, lat, valid).reshape(rows, columns, 4)
    return _png(pixels), width_mm, height_mm


def cap_picture(source: np.ndarray, layout: Layout, north: bool) -> Tuple[bytes, float]:
    """A polar cap's map at RASTER_DPI, seen from outside the globe, with its
    side in millimetres; 0 degrees east points away from the equator's gores
    (down the page for the north, up for the south)."""
    radius = layout.radius_mm
    rim = cap_radius() * radius + BLEED_MM
    count = _pixels(2.0 * rim)
    side = count * 25.4 / RASTER_DPI
    axis = ((np.arange(count) + 0.5) / count - 0.5) * side
    px, py = np.meshgrid(axis, axis)
    rho = np.hypot(px, py) / radius
    lat = np.arccos(np.clip(rho, 0.0, 1.0))
    if north:
        lon = np.arctan2(px, py)
    else:
        lat = -lat
        lon = np.arctan2(px, -py)
    valid = (rho <= cap_radius() + BLEED_MM / radius).ravel()
    pixels = _sample(source, lon.ravel(), lat.ravel(), valid).reshape(count, count, 4)
    return _png(pixels), side


def cap_point(north: bool, lon_deg: Any, rho: float) -> np.ndarray:
    """A point of a cap at longitude ``lon_deg`` and distance ``rho`` from its
    pole, as (x, y) on the page (y down) from the cap's centre."""
    lon = np.radians(np.asarray(lon_deg, dtype=np.float64))
    y = rho * np.cos(lon)
    return np.column_stack([rho * np.sin(lon), y if north else -y])


# ---------------------------------------------------------------------------
# The sheets
# ---------------------------------------------------------------------------

PT = vm.PT_PER_MM


def _tab(base: np.ndarray, start: np.ndarray, end: np.ndarray, normal: np.ndarray,
         depth: float) -> Tuple[np.ndarray, np.ndarray]:
    """A tab's outer corners, ``depth`` out along ``normal`` from the chord
    ``start``-``end`` and drawn in a little at each end."""
    chord = end - start
    length = float(np.hypot(*chord)) or 1.0
    along = chord / length
    taper = min(0.6 * depth, 0.3 * length)
    return start + normal * depth + along * taper, end + normal * depth - along * taper


class _Sheets:
    """Every sheet's drawing as vector-map layers, in points."""

    def __init__(self, layout: Layout, source: np.ndarray, world: str):
        self.layout = layout
        self.source = source
        self.world = world
        self.ids = vm._unique_ids()
        self.radius = layout.radius_mm
        self.half, self.high = gore_extent(layout.gores, layout.caps)
        self.tabs = self._tab_lats()

    def _tab_lats(self) -> List[Tuple[float, float]]:
        """The (north, south) latitudes of each tab down an edge, in degrees."""
        reach = CAP_LATITUDE if self.layout.caps else TAB_POLE_DEG
        edges = np.arange(reach, -reach - 1e-9, -TAB_STEP_DEG)
        return [(float(a), float(b)) for a, b in zip(edges[:-1], edges[1:])]

    # -- a gore ------------------------------------------------------------

    def _gore_to_page(self, points: np.ndarray, origin: Tuple[float, float]) -> np.ndarray:
        """Gore points in radii (y north) to page points (y down)."""
        ox, oy = origin
        out = np.empty_like(points)
        out[:, 0] = (ox + points[:, 0] * self.radius) * PT
        out[:, 1] = (oy - points[:, 1] * self.radius) * PT
        return out

    def gore_layers(self, item: _Item, offset: Tuple[float, float]) -> Dict[str, List[Any]]:
        layout = self.layout
        number = item.index + 1
        after = number % layout.gores + 1
        # The gore's middle at the equator, in millimetres on the page.
        cx = offset[0] + item.x + self.half * self.radius + BLEED_MM
        cy = offset[1] + item.y + self.high * self.radius + BLEED_MM
        origin = (cx, cy)
        depth = layout.tab_mm / self.radius
        top = math.degrees(gore_top(layout.caps))
        tab_rings, folds, labels = [], [], []
        # Up the western edge (and across the top when the poles are caps),
        # then down the eastern edge with the tabs.
        if layout.caps:
            lats = np.radians(np.linspace(-top, top, int(2 * top / 0.5) + 1))
            lons = np.linspace(-self.half, self.half, 24)[1:-1]
            ring = np.vstack([gore_edge(layout.gores, lats, -1),
                              np.column_stack(gore_forward(np.full_like(lons, math.radians(top)), lons))])
        else:
            ring = gore_edge(layout.gores, np.linspace(-math.pi / 2.0, math.pi / 2.0, 361), -1)
        down: List[np.ndarray] = []
        marks = [top] + [lat for pair in self.tabs for lat in pair] + [-top]
        stops = sorted(set(round(value, 6) for value in marks), reverse=True)
        tabbed = {(round(a, 6), round(b, 6)) for a, b in self.tabs}
        for north, south in zip(stops[:-1], stops[1:]):
            span = np.radians(np.linspace(north, south, max(2, int((north - south) / 0.5) + 1)))
            edge = gore_edge(layout.gores, span, 1)
            if (north, south) not in tabbed:
                down.append(edge)
                continue
            start, end = edge[-1], edge[0]       # south, north
            chord = end - start
            normal = np.array([chord[1], -chord[0]]) / (float(np.hypot(*chord)) or 1.0)
            outer_south, outer_north = _tab(edge, start, end, normal, depth)
            down.append(np.vstack([edge[:1], outer_north[None], outer_south[None], edge[-1:]]))
            folds.append(edge)
            tab_rings.append(np.vstack([edge, outer_south[None], outer_north[None]]))
            if north == 0.0 or south == 0.0:
                middle = (start + end + outer_south + outer_north) / 4.0
                labels.append((middle, str(after)))
        right = np.vstack(down)
        if layout.caps:
            lons = np.linspace(self.half, -self.half, 24)[1:-1]
            right = np.vstack([right, np.column_stack(gore_forward(np.full_like(lons, -math.radians(top)), lons))])
        cut = np.vstack([ring, right])
        cut = cut[np.r_[True, np.hypot(*np.diff(cut, axis=0).T) > 1e-12]]
        if np.hypot(*(cut[0] - cut[-1])) < 1e-12:
            cut = cut[:-1]
        layers: Dict[str, List[Any]] = {"tabs": [], "map": [], "folds": [], "cut": [], "numbers": []}
        layers["tabs"].append(vm.Area(self.ids(f"gore {number} tabs"), f"Gore {number} tabs",
                                      [self._ccw(self._gore_to_page(t, origin)) for t in tab_rings],
                                      TAB_FILL))
        png, width_mm, height_mm = gore_picture(self.source, layout, item.index)
        layers["map"].append(vm.Picture(self.ids(f"gore {number} map"), f"Gore {number}", png,
                                        (cx - width_mm / 2.0) * PT, (cy - height_mm / 2.0) * PT,
                                        width_mm * PT, height_mm * PT))
        layers["folds"].append(vm.Lines(self.ids(f"gore {number} folds"), f"Gore {number} folds",
                                        [self._gore_to_page(f, origin) for f in folds], FOLD_INK,
                                        0.4, dash=(2.4, 1.6), exact_dash=True, cap="butt"))
        layers["cut"].append(vm.Lines(self.ids(f"gore {number} cut"), f"Gore {number} cut",
                                      [self._gore_to_page(cut, origin)], CUT_INK, 0.5, closed=True))
        tab_size = round(min(6.0, layout.tab_mm * PT * 0.55), 2)
        for middle, text in labels:
            x, y = self._gore_to_page(middle[None], origin)[0]
            layers["numbers"].append(vm.Label(self.ids(f"gore {number} tab {text}"), text, x,
                                              y + tab_size * 0.35, tab_size, NUMBER_INK,
                                              anchor="middle"))
        bottom = cy + self.high * self.radius + BLEED_MM
        size = 9.0
        layers["numbers"].append(vm.Label(self.ids(f"gore {number}"), str(number), cx * PT,
                                          (bottom + NUMBER_MM * 0.62) * PT, size, CUT_INK,
                                          anchor="middle", bold=True))
        return layers

    @staticmethod
    def _ccw(ring: np.ndarray) -> np.ndarray:
        return ring if vm.signed_area(ring) > 0 else ring[::-1]

    # -- the caps ----------------------------------------------------------

    def cap_layers(self, north: bool, centre: Tuple[float, float]) -> Dict[str, List[Any]]:
        layout = self.layout
        name = "North cap" if north else "South cap"
        rim = cap_radius() * self.radius
        depth = layout.tab_mm
        cx, cy = centre
        cut, tabs, labels = [], [], []
        step = 360.0 / layout.gores
        for index in range(layout.gores):
            middle = gore_centre_lon(index, layout.gores)
            arc = cap_point(north, np.linspace(middle - step / 2.0, middle + step / 2.0, 12), rim)
            start, end = arc[0], arc[-1]
            outward = (start + end) / 2.0
            normal = outward / (float(np.hypot(*outward)) or 1.0)
            outer_start, outer_end = _tab(arc, start, end, normal, depth)
            cut.append(np.vstack([start[None], outer_start[None], outer_end[None]]))
            tabs.append(np.vstack([arc, outer_end[None], outer_start[None]]))
            label = cap_point(north, middle, rim + depth * 0.5)[0]
            labels.append((label, str(index + 1)))
        offset = np.array([cx, cy])
        ring = np.vstack(cut) + offset
        layers: Dict[str, List[Any]] = {"tabs": [], "map": [], "folds": [], "cut": [], "numbers": []}
        layers["tabs"].append(vm.Area(self.ids(f"{name} tabs"), f"{name} tabs",
                                      [self._ccw((t + offset) * PT) for t in tabs], TAB_FILL))
        png, side = cap_picture(self.source, layout, north)
        layers["map"].append(vm.Picture(self.ids(f"{name} map"), name, png, (cx - side / 2.0) * PT,
                                        (cy - side / 2.0) * PT, side * PT, side * PT))
        circle = cap_point(north, np.linspace(-180.0, 180.0, 181), rim) + offset
        layers["folds"].append(vm.Lines(self.ids(f"{name} fold"), f"{name} fold", [circle * PT],
                                        FOLD_INK, 0.4, dash=(2.4, 1.6), exact_dash=True, cap="butt"))
        layers["cut"].append(vm.Lines(self.ids(f"{name} cut"), f"{name} cut", [ring * PT], CUT_INK,
                                      0.5, closed=True))
        size = round(min(6.0, depth * PT * 0.55), 2)
        for point, text in labels:
            x, y = (point + offset) * PT
            layers["numbers"].append(vm.Label(self.ids(f"{name} tab {text}"), text, x,
                                              y + size * 0.35, size, NUMBER_INK, anchor="middle"))
        pole = vm.Label(self.ids(f"{name} name"), "N" if north else "S", cx * PT, (cy + 1.2) * PT,
                        7.0, CUT_INK, anchor="middle", bold=True)
        layers["numbers"].append(pole)
        return layers

    def caps_layers(self, item: _Item, offset: Tuple[float, float]) -> List[Dict[str, List[Any]]]:
        side = item.width
        x = offset[0] + item.x + side / 2.0
        y = offset[1] + item.y + side / 2.0
        if item.index == 0:
            return [self.cap_layers(True, (x, y)), self.cap_layers(False, (x, y + side + GAP_MM))]
        return [self.cap_layers(item.index == 1, (x, y))]

    # -- the cartouche -----------------------------------------------------

    def cartouche(self, number: int, offset: Tuple[float, float]) -> List[Any]:
        layout = self.layout
        ox, oy = offset
        width = layout.page_mm[0] - 2.0 * MARGIN_MM
        left, top = ox + MARGIN_MM, oy + MARGIN_MM
        height = BAND_MM - 4.0
        box = np.array([[left, top], [left + width, top], [left + width, top + height],
                        [left, top + height]]) * PT
        items: List[Any] = [vm.Lines(self.ids(f"sheet {number} frame"), "Cartouche", [box], CUT_INK,
                                     0.6, closed=True)]
        inner = np.array([[left + 1.0, top + 1.0], [left + width - 1.0, top + 1.0],
                          [left + width - 1.0, top + height - 1.0], [left + 1.0, top + height - 1.0]]) * PT
        items.append(vm.Lines(self.ids(f"sheet {number} inner frame"), "Cartouche", [inner], CUT_INK,
                              0.25, closed=True))
        count = len(layout.sheets)
        column = width * (0.46 if number == 1 else 1.0)
        name_size = _fit_size(self.world, (column - 8.0) * PT, 16.0 if number == 1 else 12.0, 8.0, bold=True)
        x = (left + 4.0) * PT
        items.append(vm.Label(self.ids(f"sheet {number} title"), self.world, x, (top + 8.5) * PT,
                              name_size, CUT_INK, bold=True, italic=True))
        inches = layout.diameter_mm / 25.4
        caps = ", polar caps" if layout.caps else ""
        lines = [f"Paper globe, {layout.gores} gores{caps}",
                 f"Finished globe {layout.diameter_mm:.0f} mm across ({inches:.1f} in)"]
        gores_here = [item.index + 1 for item in layout.sheets[number - 1] if item.kind == "gore"]
        here = (f"gores {gores_here[0]}–{gores_here[-1]}" if len(gores_here) > 1
                else f"gore {gores_here[0]}" if gores_here else "polar caps")
        lines.append(f"Sheet {number} of {count}: {here}")
        for row, text in enumerate(lines):
            items.append(vm.Label(self.ids(f"sheet {number} line {row}"), text, x,
                                  (top + 12.8 + row * 3.2) * PT, 7.0, CUT_INK, italic=row == 0))
        # A 50 mm bar to check the sheet printed at actual size.
        bar_y = top + height - 3.0
        bar_x = left + 4.0
        items.append(vm.Lines(self.ids(f"sheet {number} scale"), "50 mm check",
                              [np.array([[bar_x, bar_y - 1.2], [bar_x, bar_y], [bar_x + 50.0, bar_y],
                                         [bar_x + 50.0, bar_y - 1.2]]) * PT], CUT_INK, 0.5, cap="butt"))
        items.append(vm.Label(self.ids(f"sheet {number} scale label"),
                              "50 mm when printed at actual size", (bar_x + 25.0) * PT,
                              (bar_y - 1.0) * PT, 5.0, CUT_INK, anchor="middle"))
        if number == 1:
            note_left = left + width * 0.48
            note_width = (width * 0.52 - 4.0) * PT
            items.append(vm.Label(self.ids("how to assemble"), "How to assemble", note_left * PT,
                                  (top + 5.0) * PT, 7.0, CUT_INK, bold=True))
            size = 5.8
            rows = []
            for step, text in enumerate(assembly_steps(layout), 1):
                rows += _wrap(f"{step}. {text}", note_width, size, indent="    ")
            # The note is set smaller until it fits inside the frame.
            room = height - 8.6 - 2.5
            leading = size * 1.25 / PT
            while (len(rows) - 1) * leading > room and size > 4.4:
                size -= 0.2
                leading = size * 1.25 / PT
                rows = []
                for step, text in enumerate(assembly_steps(layout), 1):
                    rows += _wrap(f"{step}. {text}", note_width, size, indent="    ")
            for row, text in enumerate(rows):
                items.append(vm.Label(self.ids(f"how to {row}"), text, note_left * PT,
                                      (top + 8.6 + row * leading) * PT, round(size, 2), CUT_INK))
        return items

    # -- a whole sheet -----------------------------------------------------

    def sheet(self, number: int, offset: Tuple[float, float] = (0.0, 0.0)) -> List[vm.Layer]:
        """Sheet ``number`` (from 1) as layers, its top-left corner at ``offset`` mm."""
        content = (offset[0] + MARGIN_MM, offset[1] + MARGIN_MM + BAND_MM)
        merged: Dict[str, List[Any]] = {"tabs": [], "map": [], "folds": [], "cut": [], "numbers": []}
        for item in self.layout.sheets[number - 1]:
            parts = ([self.gore_layers(item, content)] if item.kind == "gore"
                     else self.caps_layers(item, content))
            for part in parts:
                for key, values in part.items():
                    merged[key] += values
        labels = {"tabs": "Glue tabs", "map": "Map", "folds": "Fold lines", "cut": "Cut lines",
                  "numbers": "Gore numbers"}
        layers = []
        for key in ("tabs", "map", "folds", "cut", "numbers"):
            layer = vm.Layer(self.ids(f"sheet {number} {labels[key]}"), labels[key], merged[key])
            if not layer.empty():
                layers.append(layer)
        layers.append(vm.Layer(self.ids(f"sheet {number} cartouche"), "Cartouche",
                               self.cartouche(number, offset)))
        return layers


def assembly_steps(layout: Layout) -> List[str]:
    """How to put the globe together, in the order it is done."""
    steps = [
        "Print at actual size (100%, no scaling) on thin card or heavy paper; "
        "the 50 mm bar checks it.",
        "Cut along the solid lines. Score the dashed lines lightly and fold every tab back.",
        f"Glue each gore's tabs under the next gore's edge: 1 under 2, 2 under 3, and "
        f"{layout.gores} under 1 to close the ring. The number on a tab names its gore.",
    ]
    if layout.caps:
        steps.append("Glue a polar cap over each end last, its tabs under the tops of the "
                     "gores with the same numbers.")
    else:
        steps.append("Bring the points together at each pole and glue them down.")
    steps.append(f"For the roundest globe, work over a ball {layout.diameter_mm:.0f} mm across.")
    return steps


def _text_width(text: str, size: float, bold: bool = False) -> float:
    """A safe guess at a serif line's width in points (DejaVu Serif runs wide)."""
    return len(text) * size * (0.62 if bold else 0.56)


def _fit_size(text: str, width: float, size: float, smallest: float, bold: bool = False) -> float:
    while size > smallest and _text_width(text, size, bold) > width:
        size -= 0.5
    return size


def _wrap(text: str, width: float, size: float, indent: str = "") -> List[str]:
    words = text.split()
    rows: List[str] = []
    line = ""
    for word in words:
        trial = f"{line} {word}" if line else word
        if line and _text_width(trial, size) > width:
            rows.append(line)
            line = indent + word
        else:
            line = trial
    if line:
        rows.append(line)
    return rows


# ---------------------------------------------------------------------------
# Writing
# ---------------------------------------------------------------------------

def _draw_pdf(pages: Sequence[Tuple[float, float, List[vm.Layer]]], title: str,
              description: str) -> bytes:
    """A vector PDF, one page per sheet: cut and fold lines stay paths, the
    names stay text and each gore's picture goes in at its own resolution."""
    import logging

    import matplotlib
    from matplotlib.backends.backend_pdf import FigureCanvasPdf, PdfPages
    from matplotlib.collections import LineCollection
    from matplotlib.figure import Figure
    from matplotlib.patches import PathPatch
    from matplotlib.path import Path as MplPath

    logging.getLogger("matplotlib.font_manager").setLevel(logging.ERROR)
    buffer = io.BytesIO()
    with matplotlib.rc_context({"pdf.fonttype": 42, "pdf.compression": 6}):
        with PdfPages(buffer, metadata={"Title": title, "Subject": description,
                                        "Creator": "CartoVox"}) as pdf:
            for width, height, layers in pages:
                figure = Figure(figsize=(width / 72.0, height / 72.0), dpi=72)
                FigureCanvasPdf(figure)
                axes = figure.add_axes((0, 0, 1, 1))
                axes.axis("off")
                z = [0]

                def order() -> int:
                    z[0] += 1
                    return z[0]

                def draw(item: Any) -> None:
                    if isinstance(item, vm.Area) and item.rings:
                        vertices, codes = [], []
                        for ring in item.rings:
                            vertices.extend(ring.tolist())
                            vertices.append(ring[0].tolist())
                            codes.extend([MplPath.MOVETO] + [MplPath.LINETO] * (len(ring) - 1)
                                         + [MplPath.CLOSEPOLY])
                        axes.add_patch(PathPatch(MplPath(vertices, codes), facecolor=item.fill,
                                                 edgecolor="none", linewidth=0, zorder=order()))
                    elif isinstance(item, vm.Lines) and item.lines:
                        segments = [np.vstack([line, line[:1]]) if item.closed else line
                                    for line in item.lines]
                        dash = item.dash
                        if dash and item.exact_dash and item.width > 0:
                            dash = tuple(value / item.width for value in dash)
                        axes.add_collection(LineCollection(
                            segments, colors=item.stroke, linewidths=item.width, alpha=item.opacity,
                            capstyle=item.cap, joinstyle="round",
                            linestyles=[(0, dash)] if dash else "solid", zorder=order()))
                    elif isinstance(item, vm.Picture):
                        with Image.open(io.BytesIO(item.png)) as picture:
                            pixels = np.asarray(picture.convert("RGBA"))
                        # Unsampled: the PDF holds the picture's own pixels.
                        axes.imshow(pixels, extent=(item.x, item.x + item.width,
                                                    item.y + item.height, item.y),
                                    interpolation="none", aspect="auto", zorder=order())
                    elif isinstance(item, vm.Label):
                        axes.text(item.x, item.y, item.text, fontsize=item.size, color=item.fill,
                                  family=vm.PDF_SERIF, style="italic" if item.italic else "normal",
                                  weight="bold" if item.bold else "normal",
                                  ha={"start": "left", "end": "right"}.get(item.anchor, "center"),
                                  va="baseline", zorder=order())

                def walk(layer: vm.Layer) -> None:
                    for item in layer.items:
                        draw(item)
                    for sub in layer.sublayers:
                        walk(sub)

                for layer in layers:
                    walk(layer)
                axes.set_xlim(0, width)
                axes.set_ylim(height, 0)
                pdf.savefig(figure)
    return buffer.getvalue()


def _world_name(world_dir: str) -> str:
    from .manifest import read_json
    summary = read_json(os.path.join(world_dir, "world_summary.json"), {}) or {}
    names = summary.get("names") if isinstance(summary, Mapping) else None
    name = str((names or {}).get("world") or "").strip() if isinstance(names, Mapping) else ""
    return name or "Untitled world"


def build_globe_gores(world_dir: str, picture: str, **options: Any) -> Tuple[bytes, Layout]:
    """The gores as a PDF or SVG payload, and the layout they follow."""
    cleaned = clean_options(**options)
    layout = plan_layout(**options)
    with Image.open(picture) as image:
        source = np.asarray(image.convert("RGBA"), dtype=np.float32)
    world = _world_name(world_dir)
    sheets = _Sheets(layout, source, world)
    width_pt = layout.page_mm[0] * PT
    height_pt = layout.page_mm[1] * PT
    caps = " and two polar caps" if layout.caps else ""
    title = f"{world} — paper globe gores"
    description = (f"{world}, drawn by CartoVox as {layout.gores} polyconic globe gores{caps} on "
                   f"{len(layout.sheets)} {layout.paper.upper() if layout.paper.startswith('a') else layout.paper.title()} "
                   f"sheet{'s' if len(layout.sheets) != 1 else ''}, {layout.orientation}, for a globe "
                   f"{layout.diameter_mm:.0f} mm across. Cut the solid lines, fold the dashed ones. "
                   "One drawing unit is one point (1/72 inch).")
    if cleaned["format"] == "pdf":
        pages = [(width_pt, height_pt, sheets.sheet(number)) for number in range(1, len(layout.sheets) + 1)]
        return _draw_pdf(pages, title, description), layout
    gap = SVG_SHEET_GAP_MM
    layers: List[vm.Layer] = []
    edges = []
    for number in range(1, len(layout.sheets) + 1):
        top = (number - 1) * (layout.page_mm[1] + gap)
        layers.append(vm.Layer(sheets.ids(f"Sheet {number}"), f"Sheet {number}",
                               sublayers=sheets.sheet(number, (0.0, top))))
        edges.append(np.array([[0.0, top], [layout.page_mm[0], top],
                               [layout.page_mm[0], top + layout.page_mm[1]],
                               [0.0, top + layout.page_mm[1]]]) * PT)
    layers.insert(0, vm.Layer(sheets.ids("Sheet edges"), "Sheet edges", [vm.Lines(
        sheets.ids("sheet edges"), "Sheet edges", edges, "#c8c2b8", 0.3, closed=True)]))
    count = len(layout.sheets)
    total_mm = count * layout.page_mm[1] + (count - 1) * gap
    document = vm.VectorMap(
        title=title, description=description, width_pt=round(width_pt, 2),
        height_pt=round(total_mm * PT, 2), width_mm=round(layout.page_mm[0], 2),
        height_mm=round(total_mm, 2), projection="polyconic gores", requested_projection="polyconic gores",
        centre_lon=0.0, land="picture", size=layout.paper, layers=layers)
    return vm.to_svg(document).encode("utf-8"), layout


def export_globe_gores(world_dir: str, *, picture: Optional[str] = None,
                       **options: Any) -> Dict[str, Any]:
    """Write the gores under ``exports/`` and say what they are."""
    cleaned = clean_options(**options)
    if not picture:
        raise ValueError("Choose a map look to draw on the gores.")
    payload, layout = build_globe_gores(world_dir, picture, **options)
    fmt = cleaned["format"]
    directory = os.path.join(world_dir, "exports")
    os.makedirs(directory, exist_ok=True)
    target = os.path.join(directory, f"globe_gores.{fmt}")
    handle, temporary = tempfile.mkstemp(dir=directory, suffix=".tmp")
    try:
        with os.fdopen(handle, "wb") as stream:
            stream.write(payload)
        replace_file(temporary, target)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)
    types = {"svg": "image/svg+xml", "pdf": "application/pdf"}
    return {"path": target, "format": fmt, "bytes": len(payload), "content_type": types[fmt],
            **plan_summary(layout)}
