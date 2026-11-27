"""A map for a book: black ink on white, sized to the book's trim.

A novel's map is printed in black on the page, small, beside text: not the
coloured relief the World map shows. This draws one from the saved world for
a chosen trim (5 x 8 in, 6 x 9 in, A5 and the other common sizes) at 300 or
600 dpi, as a single page or a double-page spread:

* **Line art only.** The coast is a firm line with two fainter ones offshore,
  lakes are outlined, rivers thicken downstream, and the land is drawn with
  the line-art symbol family (world/map_symbols.py ``line_art``) where the
  World map would put its symbols (world/symbol_placement.py): hatched
  mountains, scalloped woods, tufted marsh. Black ink (1-bit, for the
  cleanest print) or greyscale.
* **Inside the safe margins.** The map and its double-rule neatline stand half
  an inch inside the trim on every side, and on a spread no name is set
  across the fold, where the binding would swallow it.
* **Names from the world.** Capitals, regional centres and as many towns as
  fit, the continents, seas and ranges, placed so they do not overlap and
  set with a white halo over the drawing.
* **Borders and roads**, if asked: the realms' borders as a dash-and-dot
  line (world/divisions.py ``realm_borders``) and the recorded roads as a
  fine dashed one (transport_source.json), under the names.
* **The ground**: the largest continent, any one continent the author picks
  (:func:`continent_choices`), or all the land.
* **The furniture** (world/map_furniture.py): the border, a scale bar true at
  the map's centre, a compass and a cartouche with the title.

PNG and TIFF carry their dpi for the printer; a PDF keeps the map as vectors
and, for a spread, holds its two pages split at the gutter. Nothing in the
world is changed, except that a figure for the manuscript is saved under
``renders/manuscript/figures`` when asked for.
"""
from __future__ import annotations

import io
import math
import os
import re
from types import SimpleNamespace
from typing import Any, Dict, List, Mapping, Optional, Tuple

import numpy as np

from .ui_text import Text, say

#: Trim sizes, width x height in inches.
TRIMS: Dict[str, Tuple[float, float, str]] = {
    "5x8": (5.0, 8.0, "5 × 8 in"),
    "5.25x8": (5.25, 8.0, "5.25 × 8 in"),
    "5.5x8.5": (5.5, 8.5, "5.5 × 8.5 in"),
    "6x9": (6.0, 9.0, "6 × 9 in"),
    "6.14x9.21": (6.14, 9.21, "Royal 6.14 × 9.21 in"),
    "a5": (5.83, 8.27, "A5"),
    "b-format": (5.06, 7.81, "B-format 5.06 × 7.81 in"),
    "letter": (8.5, 11.0, "US Letter"),
    "a4": (8.27, 11.69, "A4"),
}
DEFAULT_TRIM = "6x9"
DPIS = (300, 600)
INKS = ("black", "grey")
PAGES = ("single", "spread")
FOCI = ("continent", "world")
FORMATS = {"png": "image/png", "tiff": "image/tiff", "pdf": "application/pdf"}
#: The book's own page sizes (web/manuscript-text.js PAGE_SIZES) as trims.
BOOK_PAGE_TRIMS = {"trade": "6x9", "letter": "letter", "a4": "a4"}
#: Distance from the trim to the neatline, inches, on every side.
SAFE_IN = 0.5
#: On a spread, names keep this far either side of the fold, inches.
FOLD_CLEAR_IN = 0.35
#: The symbol level is the one whose cells are about this wide, inches: its
#: symbols stand about a cell across, coarser ones up to ``CAP`` cells.
CELL_IN = 0.09
#: Symbols smaller than this are left out; larger ones show more of their hatching.
SYMBOL_MIN_IN = 0.06
LOD_FROM_IN = (0.0, 0.12, 0.2)
#: Samples per inch for the coast.
COAST_SAMPLES_PER_IN = 60
#: The latitudes a book map reaches, north and south.
LAT_LIMIT = 84.0
#: The most towns named on one page.
TOWNS_PER_PAGE = 30
INK_RGB = {"black": "#000000", "grey": "#1a1a1a"}
PAPER = "#ffffff"
MAX_TITLE = 120


#: A continent asked for by its number in the summary's landmasses (L3).
CONTINENT_FOCUS = re.compile(r"L[1-9][0-9]{0,4}")
#: Continents smaller than this are not offered for a page of their own.
CONTINENT_MIN_KM2 = 2.0e5
#: The most continents the Ground choice lists.
CONTINENT_CHOICES = 24
#: The borders' and the roads' strokes, points: width and dash pattern.
BORDER_STROKE = (0.7, (0, (5.0, 1.6, 1.0, 1.6)))
ROAD_STROKE = (0.45, (0, (2.4, 1.6)))


class BookMapError(ValueError):
    pass


def _flag(values: Mapping[str, Any], name: str, default: bool) -> bool:
    value = values.get(name)
    if value is None or str(value).strip() == "":
        return default
    return str(value).strip().lower() not in ("0", "no", "off", "false")


def clean_request(values: Mapping[str, Any]) -> Dict[str, Any]:
    """A book map request, checked: trim, dpi, ink, page, labels, focus, format, title."""
    def pick(name, allowed, default):
        value = str(values.get(name) or default).strip().lower()
        if value not in allowed:
            raise BookMapError(f"{name} must be one of {', '.join(map(str, allowed))}")
        return value
    trim = str(values.get("trim") or DEFAULT_TRIM).strip().lower()
    trim = BOOK_PAGE_TRIMS.get(trim, trim)
    if trim not in TRIMS:
        raise BookMapError("Choose a trim size: " + ", ".join(TRIMS))
    try:
        dpi = int(values.get("dpi") or 300)
    except (TypeError, ValueError) as exc:
        raise BookMapError("dpi is 300 or 600") from exc
    if dpi not in DPIS:
        raise BookMapError("dpi is 300 or 600")
    labels = _flag(values, "labels", True)
    focus = str(values.get("focus") or "continent").strip()
    if focus.lower() in FOCI:
        focus = focus.lower()
    elif not CONTINENT_FOCUS.fullmatch(focus):
        raise BookMapError(f"focus must be one of {', '.join(FOCI)} or a continent (L1, L2, …)")
    title = " ".join(str(values.get("title") or "").split())[:MAX_TITLE]
    if any(ord(c) < 32 for c in title):
        raise BookMapError("The title must be printable")
    return {"trim": trim, "dpi": dpi, "ink": pick("ink", INKS, "black"),
            "page": pick("page", PAGES, "single"), "labels": labels,
            "focus": focus, "borders": _flag(values, "borders", True), "roads": _flag(values, "roads", False),
            "format": pick("format", tuple(FORMATS), "png"), "title": title,
            "units": pick("units", ("metric", "imperial"), "metric")}


# ---------------------------------------------------------------------------
# The world's fields, sampled anywhere
# ---------------------------------------------------------------------------

class _World:
    def __init__(self, world_dir: str):
        from .config import load_saved_config
        from .manifest import read_json
        self.dir = world_dir
        with np.load(os.path.join(world_dir, "world_data.npz"), allow_pickle=False) as data:
            self.land = np.asarray(data["land"], dtype=bool)
            self.lake = (np.asarray(data["lake"], dtype=bool) if "lake" in data.files
                         else np.zeros_like(self.land))
            self.landmass = (np.asarray(data["landmass_id"]) if "landmass_id" in data.files else None)
        self.height, self.width = self.land.shape
        cfg, _report = load_saved_config(read_json(os.path.join(world_dir, "world_config.json"), {}) or {})
        self.radius_km = float(cfg.radius_km)
        self.summary = read_json(os.path.join(world_dir, "world_summary.json"), {}) or {}

    def sample(self, field: np.ndarray, lon: np.ndarray, lat: np.ndarray) -> np.ndarray:
        """Bilinear, across the date line, clamped at the poles."""
        x = ((np.asarray(lon) + 180.0) / 360.0 * self.width - 0.5)
        y = np.clip((90.0 - np.asarray(lat)) / 180.0 * self.height - 0.5, 0.0, self.height - 1.0)
        x0 = np.floor(x).astype(int)
        y0 = np.floor(y).astype(int)
        fx, fy = x - x0, y - y0
        y1 = np.minimum(y0 + 1, self.height - 1)
        a, b = x0 % self.width, (x0 + 1) % self.width
        f = np.asarray(field, dtype=np.float32)
        return ((f[y0, a] * (1 - fx) + f[y0, b] * fx) * (1 - fy)
                + (f[y1, a] * (1 - fx) + f[y1, b] * fx) * fy)


def _blur(values: np.ndarray, sigma: float) -> np.ndarray:
    """A separable Gaussian, wrapping east to west."""
    if sigma <= 0:
        return values
    radius = max(1, int(math.ceil(3 * sigma)))
    kernel = np.exp(-0.5 * (np.arange(-radius, radius + 1) / sigma) ** 2)
    kernel /= kernel.sum()
    padded = np.concatenate([values[:, -radius:], values, values[:, :radius]], axis=1)
    across = np.apply_along_axis(lambda row: np.convolve(row, kernel, mode="valid"), 1, padded)
    edge = np.concatenate([np.repeat(across[:1], radius, 0), across, np.repeat(across[-1:], radius, 0)], axis=0)
    return np.apply_along_axis(lambda col: np.convolve(col, kernel, mode="valid"), 0, edge)


def _span(columns: np.ndarray, width: int) -> Tuple[float, float]:
    """The narrowest run of longitudes, west to east, that holds every column.

    Ground that holds every column (a continent round the world) is cut
    where it is thinnest, a few degrees' run of the fewest cells, not at the
    date line, which may run through its heart."""
    held = np.zeros(width, dtype=bool)
    held[np.unique(columns)] = True
    if held.all():
        counts = np.bincount(columns, minlength=width).astype(float)
        run = max(1, width // 72)
        thin = np.convolve(np.concatenate([counts, counts[:run - 1]]), np.ones(run), mode="valid")
        # The middle of the first stretch as thin as the thinnest.
        lowest = np.flatnonzero(thin <= thin.min())
        stretch = lowest[:int(np.argmax(np.diff(np.append(lowest, -2)) != 1)) + 1]
        seam = (int(stretch[len(stretch) // 2]) + run // 2) % width
        west = seam / width * 360.0 - 180.0
        return west, west + 360.0
    # The widest gap of empty columns, round the date line, is outside it.
    empty = ~held
    doubled = np.concatenate([empty, empty])
    best_start, best_len, run_start = 0, 0, None
    for index, value in enumerate(doubled):
        if value and run_start is None:
            run_start = index
        if (not value or index == len(doubled) - 1) and run_start is not None:
            end = index if not value else index + 1
            if end - run_start > best_len:
                best_start, best_len = run_start, min(end - run_start, width)
            run_start = None
    first = (best_start + best_len) % width
    last = (best_start - 1) % width
    west = first / width * 360.0 - 180.0
    east = (last + 1) / width * 360.0 - 180.0
    if east <= west:
        east += 360.0
    return west, east


def continent_choices(world_dir: str) -> List[Dict[str, Any]]:
    """The named continents a book map may be drawn of, largest first:
    ``{id, name, area_km2}``, the id the request's ``focus`` takes (L3)."""
    from .manifest import read_json
    summary = read_json(os.path.join(world_dir, "world_summary.json"), {}) or {}
    names = ((summary.get("names") or {}).get("continents") or {}) if isinstance(summary, Mapping) else {}
    rows = [row for row in (summary.get("landmasses") or []) if isinstance(row, Mapping)
            and row.get("label") is not None and float(row.get("area_km2") or 0) >= CONTINENT_MIN_KM2]
    rows.sort(key=lambda row: row.get("rank", 1e9))
    out = []
    for row in rows:
        ident = f"L{int(row['label'])}"
        if names.get(ident):
            out.append({"id": ident, "name": str(names[ident]),
                        "area_km2": int(round(float(row.get("area_km2") or 0)))})
    return out[:CONTINENT_CHOICES]


def window(world: _World, focus: str, aspect: float) -> Dict[str, float]:
    """The ground the map shows: the largest landmass, the one asked for
    (``L3``) or every land, padded and widened or heightened to the map's
    own shape."""
    chosen = CONTINENT_FOCUS.fullmatch(str(focus))
    if (focus == "continent" or chosen) and world.landmass is not None:
        if chosen:
            label = int(str(focus)[1:])
        else:
            ranked = [row for row in world.summary.get("landmasses") or [] if isinstance(row, Mapping)]
            ranked.sort(key=lambda row: row.get("rank", 1e9))
            label = ranked[0].get("label") if ranked else None
        cells = (world.landmass == label) if label is not None else world.land
        if not cells.any():
            cells = world.land
    else:
        cells = world.land
    rows, cols = np.nonzero(cells)
    if not len(rows):
        rows, cols = np.array([0, world.height - 1]), np.array([0, world.width - 1])
    west, east = _span(cols, world.width)
    north = 90.0 - rows.min() / world.height * 180.0
    south = 90.0 - (rows.max() + 1) / world.height * 180.0
    # Never more than the world round: ground that wraps most of the way
    # round is padded only into the sea beyond it, so no coast comes twice.
    pad_x = min((east - west) * 0.06, (360.0 - (east - west)) / 2.0)
    pad_y = (north - south) * 0.06
    west, east = west - pad_x, east + pad_x
    north, south = min(84.0, north + pad_y), max(-84.0, south - pad_y)
    lat0 = (north + south) / 2.0
    k = math.cos(math.radians(lat0))
    wide, tall = (east - west) * k, north - south
    share = width_share = 1.0
    if wide / tall < aspect:
        grow = min((tall * aspect / k - (east - west)) / 2.0, (360.0 - (east - west)) / 2.0)
        west, east = west - grow, east + grow
        # Widened to the whole world round and still narrower than the
        # page: the map keeps its shape, centred, with paper either side.
        width_share = (east - west) * k / (tall * aspect)
    else:
        grow = (wide / aspect - tall) / 2.0
        if north + grow <= LAT_LIMIT and south - grow >= -LAT_LIMIT:
            north, south = north + grow, south - grow
        else:
            # Past a pole there is no more ground: the map keeps the ground it
            # has, centred between the rules, and the rest of the page is paper.
            north = min(LAT_LIMIT, north + grow)
            south = max(-LAT_LIMIT, south - grow)
            share = (north - south) / (wide / aspect)
    return {"west": west, "east": east, "south": south, "north": north, "lat0": lat0,
            "lon0": (west + east) / 2.0, "k": k, "height_share": min(1.0, share),
            "width_share": min(1.0, width_share)}


# ---------------------------------------------------------------------------
# Drawing
# ---------------------------------------------------------------------------

def _layout(request: Mapping[str, Any]) -> Dict[str, Any]:
    trim_w, trim_h, label = TRIMS[request["trim"]]
    pages = 2 if request["page"] == "spread" else 1
    sheet_w = trim_w * pages
    return {"trim_w": trim_w, "trim_h": trim_h, "pages": pages, "sheet_w": sheet_w, "sheet_h": trim_h,
            "map": (SAFE_IN, SAFE_IN, sheet_w - 2 * SAFE_IN, trim_h - 2 * SAFE_IN),
            "fold": trim_w if pages == 2 else None, "label": label}


def _symbols(world_dir: str, view: Mapping[str, float], ppd: float, ink: str):
    """The line-art symbols inside the window, as (paper polygons, dot
    polygons, stroked lines with their widths in points), back to front."""
    from . import map_symbols
    from . import symbol_placement as sp
    from .symbol_paths import subpaths
    fields = sp._fields_for(world_dir, sp.revision(world_dir))
    base_x, _base_y = sp.base_tiles(fields.frame)
    k = view["k"]
    # A level-0 cell's width on the page, and the level whose cells are CELL_IN.
    coarsest = 360.0 * k * ppd / 72.0 / (base_x * sp.LATTICE)
    level = max(1, min(sp.MAX_LEVEL, int(round(math.log2(max(coarsest / CELL_IN, 1.0))))))
    cell = coarsest / 2 ** level
    columns, rows = sp.tile_count(fields.frame, level)
    west, east = view["west"], view["east"]
    x0 = int(math.floor((west + 180.0) / 360.0 * columns))
    x1 = int(math.floor((east + 180.0) / 360.0 * columns))
    y0 = max(0, int(math.floor((90.0 - view["north"]) / 180.0 * rows)))
    y1 = min(rows - 1, int(math.floor((90.0 - view["south"]) / 180.0 * rows)))
    placed = []
    for ty in range(y0, y1 + 1):
        for tx in range(x0, x1 + 1):
            placed.extend(sp.place_tile(fields, level, tx % columns, ty))
    library = map_symbols.library(map_symbols.LINE_ART)
    placed.sort(key=lambda row: -row["lat"])
    out = []
    for record in placed:
        lon = record["lon"]
        while lon < west - 1.0:
            lon += 360.0
        while lon > east + 1.0:
            lon -= 360.0
        if not (west <= lon <= east and view["south"] <= record["lat"] <= view["north"]):
            continue
        # As the browser and the large maps size them: a coarser symbol is
        # larger, up to CAP of this level's cells.
        size_in = min(float(record["s"]) * 360.0 * k * ppd / 72.0,
                      map_symbols.drawn_cap(record["id"], sp.CAP) * cell)
        size = size_in * 72.0 / ppd
        if size_in < SYMBOL_MIN_IN:
            continue
        lod = max(i for i, edge in enumerate(LOD_FROM_IN) if size_in >= edge)
        drawing = library["symbols"].get(record["id"])
        if drawing is None:
            continue
        cx, cy = (lon - view["lon0"]) * k, record["lat"]
        turn = math.radians(float(record.get("r", 0.0)))
        flip = -1.0 if record.get("m") else 1.0
        cos_t, sin_t = math.cos(turn), math.sin(turn)

        def at(points):
            return [(cx + (x * cos_t - y * sin_t) * flip * size, cy - (x * sin_t + y * cos_t) * size)
                    for x, y in points]
        shapes = {"paper": [], "dot": [], "lines": []}
        for layer in drawing["layers"]:
            if layer["lod"] > lod:
                continue
            for points, closed in subpaths(layer["d"]):
                placed_points = at(points)
                if layer.get("stroke"):
                    if closed:
                        placed_points = placed_points + placed_points[:1]
                    shapes["lines"].append((placed_points, float(layer["width"]) * size * ppd))
                elif layer["role"] == "dot":
                    shapes["dot"].append(placed_points)
                else:
                    shapes["paper"].append(placed_points)
        out.append(shapes)
    return out


def _text_box(x, y, words, size_pt, ppd, ha="left"):
    """A label's box in map units, estimated from its length."""
    width = len(words) * size_pt * 0.56 / ppd
    height = size_pt * 1.25 / ppd
    left = x if ha == "left" else x - width if ha == "right" else x - width / 2
    return (left, y - height / 2, left + width, y + height / 2)


def _labels(world_dir: str, world: _World, view: Mapping[str, float], ppd: float,
            fold_x: Optional[float]) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """Markers and names: the places first, then the land and water, each
    kept only where it clears what is already set and the fold."""
    from .gazetteer import _World as Gazetteer
    k, lon0 = view["k"], view["lon0"]
    xmin, xmax = (view["west"] - lon0) * k, (view["east"] - lon0) * k
    taken: List[Tuple[float, float, float, float]] = []

    def x_of(lon):
        while lon < view["west"]:
            lon += 360.0
        while lon > view["east"]:
            lon -= 360.0
        return (lon - lon0) * k

    def fits(box):
        a0, b0, a1, b1 = box
        if a0 < xmin or a1 > xmax or b0 < view["south"] or b1 > view["north"]:
            return False
        if fold_x is not None and a0 < fold_x + FOLD_CLEAR_IN * 72 / ppd and a1 > fold_x - FOLD_CLEAR_IN * 72 / ppd:
            return False
        return not any(a0 < c1 and a1 > c0 and b0 < d1 and b1 > d0 for c0, d0, c1, d1 in taken)

    markers, names = [], []
    gazetteer = Gazetteer(world_dir)
    tiers = {"Capital": (0, 7.5, 0.05), "Regional centre": (1, 6.8, 0.038), "Town": (2, 6.0, 0.026)}
    towns = 0
    for row in sorted(gazetteer.settlements, key=lambda r: (tiers.get(r["tier"], (3,))[0],
                                                             -float((r.get("data") or {}).get("suitability") or 0))):
        if row.get("lat") is None or row.get("lon") is None or row["tier"] not in tiers:
            continue
        rank, size, radius_in = tiers[row["tier"]]
        if not (view["south"] <= row["lat"] <= view["north"]):
            continue
        x, y = x_of(row["lon"]), row["lat"]
        if not (xmin <= x <= xmax):
            continue
        if rank == 2 and towns >= TOWNS_PER_PAGE:
            continue
        r = radius_in * 72 / ppd
        mark = (x - r, y - r, x + r, y + r)
        if any(mark[0] < c1 and mark[2] > c0 and mark[1] < d1 and mark[3] > d0 for c0, d0, c1, d1 in taken):
            continue
        name = str(row["name"])
        gap = r * 1.6
        for ha, nx in (("left", x + gap), ("right", x - gap)):
            box = _text_box(nx, y, name, size, ppd, ha)
            if fits(box):
                taken.extend([mark, box])
                markers.append({"x": x, "y": y, "rank": rank, "r": r})
                names.append({"x": nx, "y": y, "text": name, "size": size, "ha": ha,
                              "weight": "bold" if rank == 0 else "normal", "style": "normal"})
                towns += rank == 2
                break
    found = gazetteer.names or {}

    def add(text, lat, lon, size, style="italic", spaced=False):
        if not text or lat is None or lon is None:
            return
        words = " ".join(str(text)) if spaced else str(text)
        x = x_of(float(lon))
        box = _text_box(x, float(lat), words, size, ppd, "center")
        if fits(box):
            taken.append(box)
            names.append({"x": x, "y": float(lat), "text": words, "size": size, "ha": "center",
                          "weight": "bold" if spaced else "normal", "style": style})

    def degrees(text):
        match = re.match(r"\s*([\d.]+)°([NS])\s+([\d.]+)°([EW])", str(text or ""))
        if not match:
            return None, None
        lat = float(match.group(1)) * (1 if match.group(2) == "N" else -1)
        lon = float(match.group(3)) * (1 if match.group(4) == "E" else -1)
        return lat, lon
    for row in world.summary.get("landmasses") or []:
        name = (found.get("continents") or {}).get(f"L{row.get('label')}")
        if name and float(row.get("area_km2") or 0) > 2e6:
            add(name, *degrees(row.get("centroid")), size=13, style="normal", spaced=True)
    for row in found.get("ocean_sites") or []:
        add(row.get("name"), 90.0 - (float(row["row"]) + 0.5) * 180.0 / world.height,
            (float(row["col"]) + 0.5) * 360.0 / world.width - 180.0, size=10)
    for row in found.get("water_sites") or []:
        add(row.get("name"), row.get("lat"), row.get("lon"), size=8.5)
    for row in world.summary.get("mountain_ranges") or []:
        name = (found.get("ranges") or {}).get(f"M{row.get('rank')}")
        add(name, *degrees(row.get("centroid")), size=7.5)
    return markers, names


def _view_lines(lines: List[List[List[float]]], view: Mapping[str, float]) -> List[np.ndarray]:
    """Lines of ``[lon, lat]`` in the map's own coordinates: brought round
    to the side of the date line the map is on, cut where they jump across
    it, and only those that reach into the map."""
    k, lon0 = view["k"], view["lon0"]
    out = []
    for points in lines:
        points = np.asarray(points, dtype=float)
        if points.ndim != 2 or len(points) < 2:
            continue
        lon, lat = points[:, 0], points[:, 1]
        lon = np.where(lon < view["west"], lon + 360.0, np.where(lon > view["east"], lon - 360.0, lon))
        if not ((lat >= view["south"]) & (lat <= view["north"])
                & (lon >= view["west"]) & (lon <= view["east"])).any():
            continue
        line = np.stack([(lon - lon0) * k, lat], axis=1)
        jumps = np.nonzero(np.abs(np.diff(lon)) > 90.0)[0] + 1
        out += [piece for piece in np.split(line, jumps) if len(piece) >= 2]
    return out


def border_lines(world_dir: str) -> List[List[List[float]]]:
    """The realms' borders on land, as lines of ``[lon, lat]``."""
    from .divisions import realm_borders
    return [line for border in realm_borders(world_dir).get("borders") or [] for line in border["lines"]]


def road_lines(world_dir: str) -> List[List[List[float]]]:
    """The recorded roads, cell centre to cell centre, as lines of ``[lon, lat]``."""
    from .transport_facts import read_transport_source
    try:
        source = read_transport_source(world_dir)
    except (OSError, ValueError):
        return []
    if not source:
        return []
    width, height = int(source["grid"]["width"]), int(source["grid"]["height"])
    return [[[(float(col) + 0.5) * 360.0 / width - 180.0, 90.0 - (float(row) + 0.5) * 180.0 / height]
             for row, col in cells]
            for cells in (source["settlement"].get("roads") or []) if len(cells) >= 2]


def _page(world_dir: str, world: _World, request: Mapping[str, Any], layout: Mapping[str, Any],
          view: Mapping[str, float], offset_in: float, page_w: float, language: str):
    """One figure ``page_w`` inches wide, cut from the sheet ``offset_in``
    inches from its left edge: the whole sheet, or one page of a spread."""
    from matplotlib.collections import LineCollection, PolyCollection
    from matplotlib import patheffects
    from .climograph import new_figure, plain
    from . import map_furniture as mf

    sheet_w, sheet_h = layout["sheet_w"], layout["sheet_h"]
    ink = INK_RGB[request["ink"]]
    figure = new_figure(page_w, sheet_h)
    figure.set_facecolor(PAPER)

    def box(left_in, bottom_in, width_in, height_in):
        return ((left_in - offset_in) / page_w, bottom_in / sheet_h, width_in / page_w, height_in / sheet_h)

    mx, my, mw, mh = layout["map"]
    # A frame whose ground ends at a pole is shorter than the page's map area.
    shown = mh * view.get("height_share", 1.0)
    my, mh = my + (mh - shown) / 2.0, shown
    shown = mw * view.get("width_share", 1.0)
    mx, mw = mx + (mw - shown) / 2.0, shown
    axes = figure.add_axes(box(mx, my, mw, mh))
    axes.axis("off")
    k, lon0 = view["k"], view["lon0"]
    xlim = ((view["west"] - lon0) * k, (view["east"] - lon0) * k)
    axes.set_xlim(*xlim)
    axes.set_ylim(view["south"], view["north"])
    ppd = mw * 72.0 / (xlim[1] - xlim[0])

    # The coast: a firm line, and two fainter ones out to sea.
    nx = max(64, int(mw * COAST_SAMPLES_PER_IN))
    ny = max(64, int(mh * COAST_SAMPLES_PER_IN))
    xs = np.linspace(xlim[0], xlim[1], nx)
    ys = np.linspace(view["south"], view["north"], ny)
    gx, gy = np.meshgrid(xs, ys)
    lon, lat = gx / k + lon0, gy
    land = world.land.astype(np.float32)
    sharp = world.sample(_blur(land, 0.6), lon, lat)
    wide = np.where(sharp > 0.5, 1.0, world.sample(_blur(land, 2.2), lon, lat))
    axes.contour(gx, gy, wide, levels=[0.1, 0.24], colors=[ink], linewidths=[0.25, 0.35], zorder=1)
    axes.contourf(gx, gy, sharp, levels=[0.5, 2.0], colors=[PAPER], zorder=1.5)
    axes.contour(gx, gy, sharp, levels=[0.5], colors=[ink], linewidths=[0.9], zorder=2)
    if world.lake.any():
        lake = world.sample(_blur(world.lake.astype(np.float32), 0.5), lon, lat)
        axes.contour(gx, gy, lake, levels=[0.5], colors=[ink], linewidths=[0.5], zorder=2)

    # Rivers, thickening downstream.
    from .river_display import reaches_at
    from .grid_for import grid_for
    from .upsample import saved_river_reaches
    km_per_px = (xlim[1] - xlim[0]) * math.pi / 180.0 * world.radius_km / (mw * request["dpi"])
    try:
        reaches = reaches_at(saved_river_reaches(world_dir, grid_for(world_dir, world.width, world.height, world.radius_km)),
                             km_per_px)
    except (OSError, ValueError, KeyError):
        reaches = []
    segments, widths = [], []
    for reach in reaches:
        points = np.asarray(reach.get("geometry_xy") if reach.get("geometry_xy") is not None else [], dtype=float)
        if points.ndim != 2 or len(points) < 2:
            continue
        rlon = points[:, 0] / world.width * 360.0 - 180.0
        rlat = 90.0 - points[:, 1] / world.height * 180.0
        rlon = np.where(rlon < view["west"], rlon + 360.0, np.where(rlon > view["east"], rlon - 360.0, rlon))
        if not ((rlat >= view["south"]) & (rlat <= view["north"])).any():
            continue
        order = max(int(reach.get("stream_order") or 1), 1)
        line = np.stack([(rlon - lon0) * k, rlat], axis=1)
        # A reach across the date line is cut there, not drawn back across the map.
        jumps = np.nonzero(np.abs(np.diff(rlon)) > 90.0)[0] + 1
        for piece in np.split(line, jumps):
            if len(piece) >= 2:
                segments.append(piece)
                widths.append(min(1.2, 0.25 + 0.16 * order))
    if segments:
        axes.add_collection(LineCollection(segments, colors=ink, linewidths=widths, capstyle="round",
                                           joinstyle="round", zorder=2.5))

    # The roads, then the realms' borders, over the land and its symbols and
    # under the names.
    for wanted, lines, (width, dashes), z in ((request.get("roads"), road_lines, ROAD_STROKE, 3.4),
                                               (request.get("borders"), border_lines, BORDER_STROKE, 3.5)):
        drawn = _view_lines(lines(world_dir), view) if wanted else []
        if drawn:
            axes.add_collection(LineCollection(drawn, colors=ink, linewidths=width, linestyles=[dashes],
                                               capstyle="butt", joinstyle="round", zorder=z))

    # The land's symbols, back to front.
    for shapes in _symbols(world_dir, view, ppd, request["ink"]):
        if shapes["paper"]:
            axes.add_collection(PolyCollection(shapes["paper"], facecolors=PAPER, edgecolors="none", zorder=3))
        if shapes["dot"]:
            axes.add_collection(PolyCollection(shapes["dot"], facecolors=ink, edgecolors="none", zorder=3))
        if shapes["lines"]:
            axes.add_collection(LineCollection([line for line, _w in shapes["lines"]], colors=ink,
                                               linewidths=[w for _l, w in shapes["lines"]],
                                               capstyle="round", joinstyle="round", zorder=3))

    if request["labels"]:
        fold_x = None
        if layout["fold"] is not None:
            fold_x = xlim[0] + (layout["fold"] - mx) / mw * (xlim[1] - xlim[0])
        markers, names = _labels(world_dir, world, view, ppd, fold_x)
        halo = [patheffects.withStroke(linewidth=2.2, foreground=PAPER)]
        for mark in markers:
            from matplotlib.patches import Circle
            if mark["rank"] == 0:
                axes.add_patch(Circle((mark["x"], mark["y"]), mark["r"], facecolor=PAPER, edgecolor=ink,
                                      linewidth=0.8, zorder=4))
                axes.add_patch(Circle((mark["x"], mark["y"]), mark["r"] * 0.45, facecolor=ink, zorder=4))
            elif mark["rank"] == 1:
                axes.add_patch(Circle((mark["x"], mark["y"]), mark["r"], facecolor=ink, zorder=4))
            else:
                axes.add_patch(Circle((mark["x"], mark["y"]), mark["r"], facecolor=PAPER, edgecolor=ink,
                                      linewidth=0.6, zorder=4))
        for name in names:
            axes.text(name["x"], name["y"], plain(name["text"]), fontsize=name["size"], ha=name["ha"],
                      va="center", family="DejaVu Serif", style=name["style"], weight=name["weight"],
                      color=ink, path_effects=halo, zorder=5)

    # The furniture over everything, in the sheet's own pixels.
    dpi = request["dpi"]
    width_px, height_px = int(round(sheet_w * dpi)), int(round(sheet_h * dpi))
    base = min(width_px, 2 * height_px)
    styles = {"color": ink, "halo_color": PAPER}
    lon_span = (view["east"] - view["west"]) * sheet_w / mw
    lat_span = (view["north"] - view["south"]) * sheet_h / mh
    plan = {
        "resolution": {"width": width_px, "height": height_px},
        "window": {"degrees": {"west": lon0 - lon_span / 2, "east": lon0 + lon_span / 2,
                               "north": view["lat0"] + lat_span / 2, "south": view["lat0"] - lat_span / 2}},
        "appearance": {"scale_unit": "mi" if request.get("units") == "imperial" else "km",
                       "layer_styles": {
                           "border": {**styles, "design": "double",
                                      "inset": min(mf.BORDER_INSET[1], SAFE_IN * dpi / base * 100.0)},
                           "scale_bar": {**styles, "design": "ticks", "x": 6.0 if layout["pages"] == 1 else 4.0,
                                         "y": 94.0},
                           "compass": {**styles, "design": "simple", "x": 90.0 if layout["pages"] == 1 else 94.0,
                                       "y": 10.0},
                           "cartouche": {**styles, "design": "engraved",
                                         **({"title": request["title"]} if request.get("title") else {}),
                                         "x": 26.0 if layout["pages"] == 1 else 16.0, "y": 10.0},
                       }},
        "layer_ids": ["border", "scale_bar", "compass", "cartouche"],
    }
    source = SimpleNamespace(radius_km=world.radius_km, summary=world.summary, world_dir=world_dir)
    sheet = figure.add_axes(box(0.0, 0.0, sheet_w, sheet_h))
    sheet.axis("off")
    sheet.set_xlim(0, width_px)
    sheet.set_ylim(height_px, 0)
    sheet.set_facecolor("none")
    cache: Dict[str, Any] = {}
    z = 10
    for layer in plan["layer_ids"]:
        if layer == "cartouche" and not request["labels"]:
            continue
        z = mf.draw_operations(sheet, mf.operations(plan, source, layer, cache), 72.0 / dpi, z=z)
    return figure


def _world_dir_check(world_dir: str) -> None:
    if not os.path.isfile(os.path.join(world_dir, "world_data.npz")):
        raise FileNotFoundError("This world has no saved map data to draw a book map from")


def render(world_dir: str, request: Mapping[str, Any], language: str = "en") -> bytes:
    """The book map as the file the request asks for."""
    from .climograph import figure_bytes
    _world_dir_check(world_dir)
    layout = _layout(request)
    world = _World(world_dir)
    mx, my, mw, mh = layout["map"]
    view = window(world, request["focus"], mw / mh)
    dpi = request["dpi"]
    if request["format"] == "pdf":
        import matplotlib
        from matplotlib.backends.backend_pdf import PdfPages
        buffer = io.BytesIO()
        with matplotlib.rc_context({"pdf.fonttype": 42}):
            with PdfPages(buffer, metadata={"Creator": "CartoVox", "Title": "Book map"}) as pages:
                if layout["pages"] == 2:
                    for offset in (0.0, layout["trim_w"]):
                        pages.savefig(_page(world_dir, world, request, layout, view, offset,
                                            layout["trim_w"], language), dpi=dpi)
                else:
                    pages.savefig(_page(world_dir, world, request, layout, view, 0.0,
                                        layout["sheet_w"], language), dpi=dpi)
        return buffer.getvalue()
    figure = _page(world_dir, world, request, layout, view, 0.0, layout["sheet_w"], language)
    from PIL import Image
    image = Image.open(io.BytesIO(figure_bytes(figure, "png", dpi))).convert("L")
    if request["ink"] == "black":
        # Line art: one bit, ink or paper, as a printer's line-art plate is.
        image = image.point(lambda value: 255 if value >= 150 else 0).convert("1")
    out = io.BytesIO()
    if request["format"] == "tiff":
        image.save(out, format="TIFF", dpi=(dpi, dpi),
                   compression="group4" if image.mode == "1" else "tiff_lzw")
    else:
        image.save(out, format="PNG", dpi=(dpi, dpi), optimize=True)
    return out.getvalue()


def download_name(request: Mapping[str, Any]) -> str:
    return (f"book-map-{request['trim']}-{request['page']}-{request['dpi']}dpi"
            f".{'tif' if request['format'] == 'tiff' else request['format']}")


def save_figure(world_dir: str, request: Mapping[str, Any], language: str = "en") -> Dict[str, Any]:
    """The book map saved as a manuscript figure (a PNG under
    ``renders/manuscript/figures``), and the caption to set under it."""
    from .manuscript.scene_map import FIGURES_DIR
    request = dict(request, format="png")
    body = render(world_dir, request, language)
    root = os.path.realpath(world_dir)
    folder = os.path.join(root, FIGURES_DIR)
    os.makedirs(folder, exist_ok=True)
    name = f"book-map-{request['trim'].replace('.', '-')}-{request['page']}.png"
    target = os.path.realpath(os.path.join(folder, name))
    if not target.startswith(folder + os.sep):
        raise BookMapError("The figure path is outside the world")
    from .windows_safe import replace_file
    temporary = target + ".part"
    with open(temporary, "wb") as handle:
        handle.write(body)
    replace_file(temporary, target)
    caption = say(Text("Map of {world}", world=_world_title(world_dir, request)), language)
    from .manuscript.figure_refresh import remember
    remember(world_dir, f"{FIGURES_DIR.replace(os.sep, '/')}/{name}",
             {"kind": "book_map", "request": dict(request), "language": language})
    return {"path": f"{FIGURES_DIR.replace(os.sep, '/')}/{name}", "caption": caption,
            "trim": TRIMS[request["trim"]][2], "dpi": request["dpi"]}


def _world_title(world_dir: str, request: Mapping[str, Any]) -> str:
    from .map_furniture import world_title
    if request.get("title"):
        return request["title"]
    return world_title(SimpleNamespace(summary=_World(world_dir).summary, world_dir=world_dir))


def options() -> Dict[str, Any]:
    """What the Write tab offers."""
    return {"trims": [{"id": key, "label": label} for key, (_w, _h, label) in TRIMS.items()],
            "dpis": list(DPIS), "inks": list(INKS), "pages": list(PAGES), "foci": list(FOCI),
            "formats": list(FORMATS), "book_pages": dict(BOOK_PAGE_TRIMS)}
