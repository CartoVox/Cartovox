"""Interlocking map tiles for a home 3D printer: a world's, a continent's or
a region's ground cut into numbered square or hex tiles that join into one
relief map far larger than any printer's bed.

Each tile is a closed solid in millimetres: the ground on top, at one
vertical exaggeration for the whole map, straight walls, and a flat
underside with the tile's number and a north arrow pressed into it. Tiles
join by one of:

* ``dovetail``: a flared tab on one side of every shared edge and the
  matching socket on the other. The tile with the lower number holds the
  tab; the tab is narrowed by the clearance so the pair slides together
  from above. With no clearance the tab and the socket are the same line.
* ``magnet``: round sockets in the walls under the ground, at the same
  points along both sides of an edge, for disc magnets glued in.
* ``none``: plain edges that butt together.

The export is one zip: a binary STL a tile, one 3MF holding every tile as
its own object laid out as assembled, an assembly sheet PDF (the map with
the tiles' outlines and numbers over it) and a README with print settings.

Every tile is checked before it is written: each edge of the mesh is shared
by exactly two triangles running opposite ways, no two vertices sit at one
point, and the volume is positive. Heights come from the saved ground by
the same bilinear read on both sides of a seam, so neighbouring tiles'
edges meet at the same points and the same heights.
"""
from __future__ import annotations

import io
import math
import os
import tempfile
import zipfile
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple
from xml.sax.saxutils import escape, quoteattr

import numpy as np
from matplotlib.path import Path as PolygonPath

from .ui_text import Text

SHAPES = ("square", "hex")
JOINTS = ("none", "dovetail", "magnet")
#: ``flat`` prints the sea as a smooth plate at sea level; ``shelf`` keeps
#: the sea floor down to ``SHELF_DEPTH_M`` and flattens the deep ocean
#: below it; ``floor`` keeps the whole sea floor.
SEAS = ("flat", "shelf", "floor")
SHELF_DEPTH_M = 1000.0

#: What each setting may be. Tile sizes are what fits a home printer's bed
#: with a tab on it; the print width is a wall, not a city.
LIMITS = {
    "tile_mm": (60.0, 250.0),
    "width_mm": (100.0, 5000.0),
    "exaggeration": (1.0, 1000.0),
    "base_mm": (2.0, 20.0),
    "clearance_mm": (0.0, 0.8),
    "magnet_d_mm": (2.0, 15.0),
    "magnet_depth_mm": (1.0, 10.0),
    "bed_x_mm": (80.0, 1000.0),
    "bed_y_mm": (80.0, 1000.0),
    "bed_z_mm": (40.0, 1000.0),
    "sample_mm": (0.4, 4.0),
}
DEFAULTS: Dict[str, Any] = {
    "shape": "square", "tile_mm": 150.0, "width_mm": 600.0, "exaggeration": None,
    "base_mm": 5.0, "sea": "flat", "joint": "dovetail", "clearance_mm": 0.2,
    "magnet_d_mm": 6.0, "magnet_depth_mm": 3.0, "bed_x_mm": 220.0, "bed_y_mm": 220.0,
    "bed_z_mm": 250.0, "sample_mm": None, "threemf": True,
}
NAMES = {
    "tile_mm": "Tile size", "width_mm": "Whole map width", "exaggeration": "Vertical exaggeration",
    "base_mm": "Base thickness", "clearance_mm": "Clearance", "magnet_d_mm": "Magnet diameter",
    "magnet_depth_mm": "Magnet depth", "bed_x_mm": "Bed width", "bed_y_mm": "Bed depth",
    "bed_z_mm": "Bed height", "sample_mm": "Detail",
}

MAX_TILES = 400
#: A tile past this is a file a slicer stalls on; the whole set past
#: ``MAX_TRIANGLES`` is more than a gigabyte of STL.
MAX_TILE_TRIANGLES = 400_000
MAX_TRIANGLES = 16_000_000
#: The finest and coarsest sample spacing the automatic detail picks.
AUTO_SAMPLE_MM = (0.8, 2.0)

#: How deep the number and arrow are pressed into the underside.
DEBOSS_MM = 0.6
#: The walls' straight lower band stops this far below the lowest ground,
#: so the band never meets the relief.
BAND_GAP_MM = 0.5
#: Plastic kept round a magnet socket, and the sides of its circle.
MAGNET_WALL_MM = 0.8
MAGNET_PAD_MM = 1.0
CIRCLE_SIDES = 24
#: A dovetail's sides flare this far from square.
DOVETAIL_FLARE_DEG = 12.0


# ---------------------------------------------------------------------------
# Settings
# ---------------------------------------------------------------------------

def settings(values: Optional[Mapping[str, Any]] = None) -> Dict[str, Any]:
    """Checked settings; a value out of range is refused by name."""
    values = dict(values or {})
    out = dict(DEFAULTS)
    for key, (low, high) in LIMITS.items():
        raw = values.get(key)
        if raw in (None, "", "auto"):
            continue
        try:
            number = float(raw)
        except (TypeError, ValueError):
            raise ValueError(Text("{name} must be a number", name=Text(NAMES[key]))) from None
        if not math.isfinite(number) or not low <= number <= high:
            raise ValueError(Text("{name} must be between {low} and {high}",
                                  name=Text(NAMES[key]), low=f"{low:g}", high=f"{high:g}"))
        out[key] = number
    for key, choices in (("shape", SHAPES), ("sea", SEAS), ("joint", JOINTS)):
        raw = values.get(key)
        if raw in (None, ""):
            continue
        if raw not in choices:
            raise ValueError(Text("Choose a tile shape, a sea and a joint from the lists"))
        out[key] = raw
    if values.get("threemf") not in (None, ""):
        out["threemf"] = str(values["threemf"]).lower() not in ("0", "false", "no", "off")
    # A magnet's socket sits in the base's wall, so a base thinner than the
    # magnet is raised to the least that holds it rather than refused; the
    # plan says it did (``base_raised_from``).
    out["base_raised_from"] = None
    if out["joint"] == "magnet":
        need = magnet_base_mm(out)
        if out["base_mm"] < need:
            out["base_raised_from"] = out["base_mm"]
            out["base_mm"] = need
    return out


def magnet_base_mm(cfg: Mapping[str, Any]) -> float:
    """The thinnest base whose wall holds ``cfg``'s magnet socket, to the
    tenth of a millimetre above it."""
    need = cfg["magnet_d_mm"] + cfg["clearance_mm"] + 2.0 * MAGNET_WALL_MM + BAND_GAP_MM
    return math.ceil(round(need * 10, 6)) / 10


def _nice(value: float) -> float:
    """``value`` rounded to 1, 1.5, 2, 2.5, 3, 4, 5, 6 or 8 times a power of ten."""
    if value <= 0:
        return 1.0
    power = 10.0 ** math.floor(math.log10(value))
    for step in (1.0, 1.5, 2.0, 2.5, 3.0, 4.0, 5.0, 6.0, 8.0, 10.0):
        if value <= step * power * 1.0001:
            return step * power
    return 10.0 * power


# ---------------------------------------------------------------------------
# The ground as heights in millimetres
# ---------------------------------------------------------------------------

#: A last row or column narrower than this share of a tile is no tile: the map
#: is printed that little smaller instead.
SLIVER = 0.2


def _whole_tiles(width: float, ratio: float, cfg: Mapping[str, Any]) -> float:
    """``width`` (mm), made smaller where the map would end in a strip of a
    tile too thin to print or to hold: a region two and a bit tiles deep."""
    if cfg["shape"] != "square":
        return width
    size = float(cfg["tile_mm"])
    for _again in range(4):
        for side in (width, width * ratio):
            over = side % size
            if side > size and 1e-6 < over < SLIVER * size and size - over > 1e-6:
                width *= (side - over) / side
                break
        else:
            break
    return width


class Relief:
    """The map's heights laid on the print: ``width_mm`` across, the cells
    square, and every height in millimetres above the bed by one scale for
    the whole map, so tiles printed apart still meet."""

    def __init__(self, ground, cfg: Mapping[str, Any]):
        elevation = np.asarray(ground.elevation, dtype=np.float64)
        if elevation.ndim != 2 or min(elevation.shape) < 2 or not np.isfinite(elevation).all():
            raise ValueError(Text("Saved terrain must be a finite 2D elevation grid"))
        land = np.asarray(ground.land, dtype=bool) if ground.land is not None else elevation > 0
        surface = elevation
        if cfg["sea"] == "flat":
            surface = np.where(land, elevation, 0.0)
        elif cfg["sea"] == "shelf":
            surface = np.where(land, elevation, np.maximum(elevation, -SHELF_DEPTH_M))
        self.surface = surface
        self.h, self.w = surface.shape
        self.width_mm = _whole_tiles(float(cfg["width_mm"]), self.h / self.w, cfg)
        self.depth_mm = self.width_mm * self.h / self.w
        self.cell_m = float(ground.cell_m)
        self.low = float(surface.min())
        self.high = float(surface.max())
        span = max(self.high - self.low, 1e-6)
        #: True scale: millimetres of print a metre of ground.
        self.true_mm_per_m = self.width_mm / (self.w * self.cell_m)
        self.auto = cfg.get("exaggeration") is None
        if self.auto:
            target = min(max(0.15 * float(cfg["tile_mm"]), 10.0), 40.0)
            wanted = target / (span * self.true_mm_per_m) if span > 1.0 else 1.0
            low, high = LIMITS["exaggeration"]
            self.exaggeration = min(max(_nice(wanted), low), high)
        else:
            self.exaggeration = float(cfg["exaggeration"])
        self.mm_per_m = self.true_mm_per_m * self.exaggeration
        self.base_mm = float(cfg["base_mm"])
        self.relief_mm = (self.high - self.low) * self.mm_per_m
        self.top_mm = self.base_mm + self.relief_mm
        self.cell_mm = self.width_mm / self.w

    def printed_top(self, spacing: float) -> float:
        """The highest point of the print itself: a peak that falls between
        the printed points is lower there than the map has it."""
        x = np.arange(0.0, self.width_mm + spacing / 2.0, spacing)
        return max(float(self.z(x, np.full_like(x, y)).max())
                   for y in np.arange(0.0, self.depth_mm + spacing / 2.0, spacing))

    def z(self, x, y):
        """Heights above the bed at print points (mm, X east, Y north)."""
        x = np.asarray(x, dtype=np.float64)
        y = np.asarray(y, dtype=np.float64)
        col = np.clip(x / self.width_mm * self.w - 0.5, 0.0, self.w - 1.0)
        row = np.clip((self.depth_mm - y) / self.depth_mm * self.h - 0.5, 0.0, self.h - 1.0)
        c0 = np.minimum(np.floor(col).astype(np.intp), self.w - 2)
        r0 = np.minimum(np.floor(row).astype(np.intp), self.h - 2)
        tc, tr = col - c0, row - r0
        s = self.surface
        top = s[r0, c0] * (1 - tc) + s[r0, c0 + 1] * tc
        bottom = s[r0 + 1, c0] * (1 - tc) + s[r0 + 1, c0 + 1] * tc
        height = top * (1 - tr) + bottom * tr
        return self.base_mm + (height - self.low) * self.mm_per_m


# ---------------------------------------------------------------------------
# The tiles' outlines and the joints on their shared edges
# ---------------------------------------------------------------------------

def _area(points: np.ndarray) -> float:
    x, y = points[:, 0], points[:, 1]
    return 0.5 * float(np.dot(x, np.roll(y, -1)) - np.dot(y, np.roll(x, -1)))


def centroid(points: np.ndarray) -> np.ndarray:
    """A polygon's centre of area."""
    x, y = points[:, 0], points[:, 1]
    x1, y1 = np.roll(x, -1), np.roll(y, -1)
    cross = x * y1 - x1 * y
    area = cross.sum() / 2.0
    if abs(area) < 1e-12:
        return points.mean(axis=0)
    return np.array([((x + x1) * cross).sum(), ((y + y1) * cross).sum()]) / (6.0 * area)


def _clip(polygon: List[Tuple[float, float]], width: float, depth: float) -> List[Tuple[float, float]]:
    """A convex polygon cut to the map's rectangle (Sutherland-Hodgman).

    A crossing is worked out from the edge's endpoints in a fixed order, so
    two tiles sharing an edge cut it at exactly the same point."""
    def cut(points, inside, cross):
        out = []
        for k, current in enumerate(points):
            previous = points[k - 1]
            if inside(current):
                if not inside(previous):
                    out.append(cross(previous, current))
                out.append(current)
            elif inside(previous):
                out.append(cross(previous, current))
        return out

    def at_x(value):
        def cross(a, b):
            p, q = sorted((a, b))
            t = (value - p[0]) / (q[0] - p[0])
            return (value, p[1] + t * (q[1] - p[1]))
        return cross

    def at_y(value):
        def cross(a, b):
            p, q = sorted((a, b), key=lambda point: (point[1], point[0]))
            t = (value - p[1]) / (q[1] - p[1])
            return (p[0] + t * (q[0] - p[0]), value)
        return cross

    points = list(polygon)
    for inside, cross in ((lambda p: p[0] >= 0.0, at_x(0.0)), (lambda p: p[0] <= width, at_x(width)),
                          (lambda p: p[1] >= 0.0, at_y(0.0)), (lambda p: p[1] <= depth, at_y(depth))):
        points = cut(points, inside, cross)
        if not points:
            return []
    return points


def _tidy(points: List[Tuple[float, float]]) -> np.ndarray:
    """Corners rounded to a millionth of a millimetre, repeats and
    straight-through corners dropped, anticlockwise."""
    rounded = [(round(x, 6) + 0.0, round(y, 6) + 0.0) for x, y in points]
    kept = []
    for point in rounded:
        if not kept or point != kept[-1]:
            kept.append(point)
    if len(kept) > 1 and kept[0] == kept[-1]:
        kept.pop()
    changed = True
    while changed and len(kept) > 3:
        changed = False
        for k in range(len(kept)):
            a, b, c = np.array(kept[k - 1]), np.array(kept[k]), np.array(kept[(k + 1) % len(kept)])
            cross = (b[0] - a[0]) * (c[1] - b[1]) - (b[1] - a[1]) * (c[0] - b[0])
            if abs(cross) < 1e-9:
                kept.pop(k)
                changed = True
                break
    array = np.array(kept, dtype=np.float64)
    if _area(array) < 0:
        array = array[::-1].copy()
    return array


def _outlines(width: float, depth: float, cfg: Mapping[str, Any]) -> List[Dict[str, Any]]:
    """The tiles' plain outlines, numbered from the north-west, row by row."""
    size = float(cfg["tile_mm"])
    tiles = []
    if cfg["shape"] == "square":
        columns = max(1, math.ceil(width / size - 1e-9))
        rows = max(1, math.ceil(depth / size - 1e-9))
        for r in range(rows):
            y1 = depth - r * size
            y0 = max(0.0, depth - (r + 1) * size)
            for c in range(columns):
                x0, x1 = c * size, min(width, (c + 1) * size)
                tiles.append({"row": r, "col": c,
                              "outline": _tidy([(x0, y0), (x1, y0), (x1, y1), (x0, y1)])})
        return _numbered(tiles)
    side = size / math.sqrt(3.0)
    pitch = 1.5 * side
    r = 0
    while True:
        cy = depth - side / 2.0 - r * pitch
        if cy + side <= 0.0:
            break
        offset = size / 2.0 if r % 2 else 0.0
        c = -1
        while True:
            cx = offset + size / 2.0 + c * size
            if cx - size / 2.0 >= width:
                break
            corners = [(cx + side * math.cos(math.radians(30 + 60 * k)),
                        cy + side * math.sin(math.radians(30 + 60 * k))) for k in range(6)]
            cut = _clip(corners, width, depth)
            if len(cut) >= 3:
                outline = _tidy(cut)
                if len(outline) >= 3 and _area(outline) > 1.0:
                    tiles.append({"row": r, "col": c, "outline": outline})
            c += 1
        r += 1
    return _numbered(tiles)


def _numbered(tiles):
    tiles.sort(key=lambda tile: (tile["row"], tile["col"]))
    for number, tile in enumerate(tiles, 1):
        tile["number"] = number
    return tiles


def _key(point) -> Tuple[float, float]:
    return (round(float(point[0]), 5) + 0.0, round(float(point[1]), 5) + 0.0)


def _corner_angles(outline: np.ndarray) -> np.ndarray:
    """Each corner's inside angle, radians."""
    before = np.roll(outline, 1, axis=0) - outline
    after = np.roll(outline, -1, axis=0) - outline
    cos = np.sum(before * after, axis=1) / (np.linalg.norm(before, axis=1) * np.linalg.norm(after, axis=1))
    return np.arccos(np.clip(cos, -1.0, 1.0))


def dovetail(length: float, size: float) -> Dict[str, float]:
    """A dovetail's neck width, head width and depth on an edge."""
    reference = min(length, size)
    neck = min(max(0.2 * reference, 8.0), 30.0)
    depth = min(max(0.1 * reference, 5.0), 14.0)
    head = neck + 2.0 * depth * math.tan(math.radians(DOVETAIL_FLARE_DEG))
    return {"neck": neck, "head": head, "depth": depth}


def magnet_spots(length: float, cfg: Mapping[str, Any], room: float) -> List[float]:
    """Where along an edge its magnet sockets sit, as distances from one end:
    the same from either end, so both tiles' sockets face each other."""
    radius = (cfg["magnet_d_mm"] + cfg["clearance_mm"]) / 2.0
    need = room * (radius + cfg["magnet_depth_mm"] + MAGNET_WALL_MM)
    if length >= 60.0 and length / 4.0 >= need:
        return [length / 4.0, 3.0 * length / 4.0]
    if length / 2.0 >= need and length >= 2.0 * (radius + MAGNET_PAD_MM) + 4.0:
        return [length / 2.0]
    return []


def _socket_fits(outline: np.ndarray, edge: Mapping[str, Any], shape: Mapping[str, float]) -> bool:
    """Whether a dovetail socket, with plastic round it, lies inside the tile
    it is cut into (a narrow edge tile has no room for one)."""
    p, q = np.asarray(edge["p"]), np.asarray(edge["q"])
    length = float(np.linalg.norm(q - p))
    along = (q - p) / length
    inward = -np.array([along[1], -along[0]])
    deep = shape["depth"] + 3.0
    probes = [p + along * (length / 2.0 + offset) + inward * deep
              for offset in (-shape["head"] / 2.0 - 2.0, 0.0, shape["head"] / 2.0 + 2.0)]
    return bool(PolygonPath(outline).contains_points(np.array(probes)).all())


def layout(width: float, depth: float, cfg: Mapping[str, Any]) -> List[Dict[str, Any]]:
    """The numbered tiles, each with its edges in anticlockwise order and
    what each edge carries: ``border`` (the map's edge), ``plain``,
    ``male``/``female`` (a dovetail's tab or socket) or ``magnet``."""
    tiles = _outlines(width, depth, cfg)
    owners: Dict[tuple, List[tuple]] = {}
    for tile in tiles:
        outline = tile["outline"]
        angles = _corner_angles(outline)
        tile["edges"] = []
        for k in range(len(outline)):
            p, q = outline[k], outline[(k + 1) % len(outline)]
            edge = {"p": p, "q": q, "kind": "border", "neighbour": None,
                    "angles": (float(angles[k]), float(angles[(k + 1) % len(outline)]))}
            tile["edges"].append(edge)
            owners.setdefault(tuple(sorted((_key(p), _key(q)))), []).append((tile, edge))
    size = float(cfg["tile_mm"])
    for pair in owners.values():
        if len(pair) != 2:
            continue
        (a, edge_a), (b, edge_b) = pair
        edge_a["neighbour"], edge_b["neighbour"] = b["number"], a["number"]
        length = float(np.linalg.norm(edge_a["q"] - edge_a["p"]))
        sharpest = min(edge_a["angles"] + edge_b["angles"])
        kind = "plain"
        if cfg["joint"] == "dovetail":
            shape = dovetail(length, size)
            # The socket's deep corners must stay clear of the next edges,
            # and the whole socket inside the tile it is cut into.
            reach = (length - shape["head"]) / 2.0
            female_tile, female_edge = (b, edge_b) if a["number"] < b["number"] else (a, edge_a)
            if (reach >= 8.0 and reach * math.tan(min(sharpest, math.radians(89.0))) >= shape["depth"] + 3.0
                    and _socket_fits(female_tile["outline"], female_edge, shape)):
                kind = "dovetail"
                for edge in (edge_a, edge_b):
                    edge["dovetail"] = shape
        elif cfg["joint"] == "magnet":
            room = 1.0 / max(math.sin(min(sharpest, math.pi / 2.0)), 0.25)
            spots = magnet_spots(length, cfg, room)
            if spots:
                kind = "magnet"
                for edge in (edge_a, edge_b):
                    edge["spots"] = spots
        if kind == "dovetail":
            male, female = (edge_a, edge_b) if a["number"] < b["number"] else (edge_b, edge_a)
            male["kind"], female["kind"] = "male", "female"
        else:
            edge_a["kind"] = edge_b["kind"] = kind
    return tiles


# ---------------------------------------------------------------------------
# The outline as the mesh walks it
# ---------------------------------------------------------------------------

def _run(a, b, spacing: float) -> List[np.ndarray]:
    """Points from ``a`` towards ``b`` at no more than ``spacing`` apart,
    ``a`` included and ``b`` not; the same set walked either way."""
    a, b = np.asarray(a, dtype=np.float64), np.asarray(b, dtype=np.float64)
    length = float(np.linalg.norm(b - a))
    if length < 1e-9:
        return []
    count = max(1, math.ceil(length / spacing - 1e-9))
    return [a + (b - a) * (k / count) for k in range(count)]


def _edge_path(edge: Mapping[str, Any], cfg: Mapping[str, Any], spacing: float):
    """An edge as points, its start included and its end not, with each
    magnet socket's panel as (first point, last point, distance along)."""
    p, q = np.asarray(edge["p"]), np.asarray(edge["q"])
    length = float(np.linalg.norm(q - p))
    along = (q - p) / length
    outward = np.array([along[1], -along[0]])

    def at(s, t=0.0):
        return p + along * s + outward * t

    kind = edge["kind"]
    if kind in ("male", "female"):
        shape = edge["dovetail"]
        middle, neck, head, depth = length / 2.0, shape["neck"], shape["head"], shape["depth"]
        if kind == "female":
            corners = [at(0.0), at(middle - neck / 2), at(middle - head / 2, -depth),
                       at(middle + head / 2, -depth), at(middle + neck / 2), at(length)]
        else:
            gap = cfg["clearance_mm"]
            shift = gap / math.cos(math.radians(DOVETAIL_FLARE_DEG))
            flare = math.tan(math.radians(DOVETAIL_FLARE_DEG))
            reach = depth - gap
            corners = [at(0.0), at(middle - neck / 2)]
            if shift > 1e-6:
                corners.append(at(middle - neck / 2 + shift))
            corners += [at(middle - neck / 2 - reach * flare + shift, reach),
                        at(middle + neck / 2 + reach * flare - shift, reach)]
            if shift > 1e-6:
                corners.append(at(middle + neck / 2 - shift))
            corners += [at(middle + neck / 2), at(length)]
        points = []
        for a, b in zip(corners[:-1], corners[1:]):
            points += _run(a, b, spacing)
        return points, []
    if kind == "magnet":
        radius = (cfg["magnet_d_mm"] + cfg["clearance_mm"]) / 2.0
        half = radius + MAGNET_PAD_MM
        stops = [0.0]
        for spot in edge["spots"]:
            stops += [spot - half, spot + half]
        stops.append(length)
        points, panels = [], []
        for k, (s0, s1) in enumerate(zip(stops[:-1], stops[1:])):
            first = len(points)
            points += _run(at(s0), at(s1), spacing)
            if k % 2 == 1:
                spot = edge["spots"][k // 2]
                panels.append({"first": first, "last": len(points), "spot": spot - s0,
                               "along": along, "outward": outward})
        return points, panels
    return _run(p, q, spacing), []


def _outer(tile: Mapping[str, Any], cfg: Mapping[str, Any], spacing: float):
    """The tile's whole outline as the mesh walks it, and its magnet panels
    with point numbers on the outline. A panel's last point is the first of
    the run after it, which a later edge path may make point 0."""
    points: List[np.ndarray] = []
    panels = []
    for edge in tile["edges"]:
        path, own = _edge_path(edge, cfg, spacing)
        offset = len(points)
        points += path
        for panel in own:
            panel = dict(panel)
            panel["first"] += offset
            panel["last"] += offset
            panels.append(panel)
    loop = np.array(points, dtype=np.float64)
    for panel in panels:
        panel["last"] %= len(loop)
    return loop, panels


# ---------------------------------------------------------------------------
# The number and the north arrow pressed into the underside
# ---------------------------------------------------------------------------

#: Seven segments a digit, as in a clock: a top, b upper right, c lower
#: right, d bottom, e lower left, f upper left, g middle.
SEGMENTS = {
    "0": "abcdef", "1": "bc", "2": "abged", "3": "abgcd", "4": "fgbc",
    "5": "afgcd", "6": "afgedc", "7": "abc", "8": "abcdefg", "9": "abcdfg",
}
DIGIT_WIDTH = 0.66
STROKE = 0.15
GAP = 0.05


def _segment(name: str) -> Tuple[float, float, float, float]:
    """A segment's rectangle in a digit one unit tall: x0, y0, x1, y1."""
    w, t, g = DIGIT_WIDTH, STROKE, GAP
    across = (t + g, w - t - g)
    return {
        "a": (across[0], 1 - t, across[1], 1.0),
        "g": (across[0], 0.5 - t / 2, across[1], 0.5 + t / 2),
        "d": (across[0], 0.0, across[1], t),
        "f": (0.0, 0.5 + g, t, 1 - g),
        "e": (0.0, g, t, 0.5 - g),
        "b": (w - t, 0.5 + g, w, 1 - g),
        "c": (w - t, g, w, 0.5 - g),
    }[name]


def label_shapes(number: int, centre, height: float) -> List[np.ndarray]:
    """The number and a north arrow as small separate polygons, mirrored
    east to west so they read the right way round on the turned-over tile.
    Each is anticlockwise; none touches another."""
    text = str(int(number))
    pitch = DIGIT_WIDTH + 0.22
    width = len(text) * pitch - 0.22
    shapes = []
    for k, digit in enumerate(text):
        x = k * pitch - width / 2.0
        for name in SEGMENTS[digit]:
            x0, y0, x1, y1 = _segment(name)
            shapes.append(np.array([(x + x0, y0), (x + x1, y0), (x + x1, y1), (x + x0, y1)]))
    # The arrow points north above the number.
    shapes.append(np.array([(-0.25, 1.25), (0.25, 1.25), (0.0, 1.7)]))
    cx, cy = float(centre[0]), float(centre[1])
    out = []
    for shape in shapes:
        placed = np.column_stack((cx - shape[:, 0] * height, cy + (shape[:, 1] - 0.85) * height))
        if _area(placed) < 0:
            placed = placed[::-1].copy()
        out.append(placed)
    return out


def _label(tile: Mapping[str, Any], footprint: np.ndarray, cfg: Mapping[str, Any]):
    """The tile's pressed-in label, as large as fits well inside it, or
    nothing on a sliver too small for a readable number."""
    outline = tile["outline"]
    centre = centroid(outline)
    span = outline.max(axis=0) - outline.min(axis=0)
    height = min(20.0, 0.13 * float(min(span)))
    path = PolygonPath(footprint)
    margin = 3.0
    while height >= 4.0:
        shapes = label_shapes(tile["number"], centre, height)
        every = np.concatenate(shapes)
        low, high = every.min(axis=0) - margin, every.max(axis=0) + margin
        xs, ys = np.meshgrid(np.linspace(low[0], high[0], 6), np.linspace(low[1], high[1], 6))
        if path.contains_points(np.column_stack((xs.ravel(), ys.ravel()))).all():
            return shapes, height
        height *= 0.8
    return [], 0.0


# ---------------------------------------------------------------------------
# Triangulating a flat outline
# ---------------------------------------------------------------------------

class _Unconforming(Exception):
    """Some outline segments are not edges of the triangulation."""

    def __init__(self, missing):
        super().__init__("outline segments missing")
        self.missing = missing


def _loop_segments(loops: Sequence[np.ndarray]):
    """Each loop's segments as point-number pairs in one shared numbering."""
    pairs, offset = [], 0
    for loop in loops:
        n = len(loop)
        index = np.arange(n) + offset
        pairs.append(np.column_stack((index, np.roll(index, -1))))
        offset += n
    return np.concatenate(pairs)


def _interior_grid(outer: np.ndarray, spacing: float) -> np.ndarray:
    """Grid points well inside the outline: none in any outline segment's
    circle, so every segment stays an edge of the Delaunay triangulation."""
    low, high = outer.min(axis=0), outer.max(axis=0)
    xs = np.arange(math.ceil(low[0] / spacing), math.floor(high[0] / spacing) + 1) * spacing
    ys = np.arange(math.ceil(low[1] / spacing), math.floor(high[1] / spacing) + 1) * spacing
    if not len(xs) or not len(ys):
        return np.zeros((0, 2))
    gx, gy = np.meshgrid(xs, ys)
    keep = PolygonPath(outer).contains_points(np.column_stack((gx.ravel(), gy.ravel()))).reshape(gx.shape)
    every = outer
    pairs = _loop_segments([outer])
    a, b = every[pairs[:, 0]], every[pairs[:, 1]]
    middle = (a + b) / 2.0
    radius = np.maximum(0.55 * np.linalg.norm(b - a, axis=1), 0.35 * spacing)
    reach = int(math.ceil(float(radius.max()) / spacing)) + 1
    base_x = np.floor((middle[:, 0] - xs[0]) / spacing).astype(np.intp)
    base_y = np.floor((middle[:, 1] - ys[0]) / spacing).astype(np.intp)
    for dx in range(-reach + 1, reach + 1):
        for dy in range(-reach + 1, reach + 1):
            ix, iy = base_x + dx, base_y + dy
            valid = (ix >= 0) & (ix < len(xs)) & (iy >= 0) & (iy < len(ys))
            ix, iy = ix[valid], iy[valid]
            close = np.hypot(xs[ix] - middle[valid, 0], ys[iy] - middle[valid, 1]) <= radius[valid]
            keep[iy[close], ix[close]] = False
    return np.column_stack((gx[keep], gy[keep]))


def _triangulate(loops: Sequence[np.ndarray], interior: np.ndarray):
    """A triangulation of the outline ``loops[0]`` with every loop's segments
    as edges; triangles are anticlockwise, numbered into the loops' points
    then ``interior``. Raises _Unconforming naming segments that are not
    edges, to be split and tried again."""
    from matplotlib.tri import Triangulation
    every = np.concatenate(list(loops) + [interior.reshape(-1, 2)])
    low, high = every.min(axis=0), every.max(axis=0)
    centre, reach = (low + high) / 2.0, float(np.linalg.norm(high - low)) + 10.0
    angles = np.linspace(0.0, 2.0 * math.pi, 12, endpoint=False)
    # A far ring keeps the real points off the hull, where a straight run of
    # outline points would make flat triangles.
    ring = centre + reach * np.column_stack((np.cos(angles), np.sin(angles)))
    points = np.concatenate((every, ring))
    triangles = Triangulation(points[:, 0], points[:, 1]).triangles.astype(np.int64)
    triangles = triangles[(triangles < len(every)).all(axis=1)]
    corners = every[triangles]
    centroids = corners.mean(axis=1)
    inside = PolygonPath(loops[0]).contains_points(centroids)
    triangles = triangles[inside]
    corners = corners[inside]
    signed = ((corners[:, 1, 0] - corners[:, 0, 0]) * (corners[:, 2, 1] - corners[:, 0, 1])
              - (corners[:, 1, 1] - corners[:, 0, 1]) * (corners[:, 2, 0] - corners[:, 0, 0]))
    flip = signed < 0
    triangles[flip] = triangles[flip][:, [0, 2, 1]]
    n = len(every)
    edges = np.concatenate((triangles[:, [0, 1]], triangles[:, [1, 2]], triangles[:, [2, 0]]))
    have = set((np.minimum(edges[:, 0], edges[:, 1]) * n + np.maximum(edges[:, 0], edges[:, 1])).tolist())
    pairs = _loop_segments(loops)
    want = np.minimum(pairs[:, 0], pairs[:, 1]) * n + np.maximum(pairs[:, 0], pairs[:, 1])
    missing = [k for k, key in enumerate(want.tolist()) if key not in have]
    if missing:
        raise _Unconforming(missing)
    if (np.abs(signed) < 1e-12).any():
        raise ValueError(Text("A tile's outline folded on itself; choose another detail"))
    return triangles, every


def _split(loops: List[np.ndarray], panels: List[dict], missing: Sequence[int]):
    """Each missing segment cut at its middle (loops and panel numbers kept
    in step)."""
    sizes = [len(loop) for loop in loops]
    starts = np.cumsum([0] + sizes[:-1])
    by_loop: Dict[int, List[int]] = {}
    for k in missing:
        which = int(np.searchsorted(starts, k, side="right") - 1)
        by_loop.setdefault(which, []).append(int(k - starts[which]))
    for which, segments in by_loop.items():
        loop = loops[which]
        n = len(loop)
        for local in sorted(segments, reverse=True):
            middle = (loop[local] + loop[(local + 1) % n]) / 2.0
            loop = np.insert(loop, local + 1, middle, axis=0)
            if which == 0:
                for panel in panels:
                    if panel["first"] > local:
                        panel["first"] += 1
                    if panel["last"] > local:
                        panel["last"] += 1
        loops[which] = loop


def _flat_faces(loops: List[np.ndarray], panels: List[dict], spacing: float):
    """The top's fine triangulation (with grid points inside) and the
    underside's (outline and label only), both holding every outline segment
    as an edge. A segment either needs split is split for both, so the
    walls, top and underside share one outline."""
    for _round in range(10):
        interior = _interior_grid(loops[0], spacing)
        try:
            top, top_points = _triangulate([loops[0]], interior)
            bottom, bottom_points = _triangulate(loops, np.zeros((0, 2)))
        except _Unconforming as exc:
            _split(loops, panels, exc.missing)
            continue
        return top, top_points, bottom, bottom_points
    raise ValueError(Text("A tile's outline could not be meshed; choose another detail"))


# ---------------------------------------------------------------------------
# One tile's solid
# ---------------------------------------------------------------------------

def _annulus(outer: np.ndarray, inner: np.ndarray, centre) -> np.ndarray:
    """Triangles between a convex outline and a circle well inside it, both
    anticlockwise, as point numbers (outer first, then inner)."""
    def ordered(points):
        angle = np.arctan2(points[:, 1] - centre[1], points[:, 0] - centre[0])
        start = int(np.argmin(angle))
        order = np.roll(np.arange(len(points)), -start)
        unwrapped = np.unwrap(angle[order])
        return order, unwrapped

    o_order, o_angle = ordered(outer)
    i_order, i_angle = ordered(inner)
    no, ni = len(outer), len(inner)
    o_ext = np.concatenate((o_angle, o_angle + 2 * math.pi, [o_angle[0] + 4 * math.pi]))
    i_ext = np.concatenate((i_angle, i_angle + 2 * math.pi, [i_angle[0] + 4 * math.pi]))
    triangles = []
    i = j = 0
    while i < no or j < ni:
        take_outer = j >= ni or (i < no and o_ext[i + 1] <= i_ext[j + 1])
        o_here, i_here = o_order[i % no], no + i_order[j % ni]
        if take_outer:
            triangles.append((o_here, o_order[(i + 1) % no], i_here))
            i += 1
        else:
            triangles.append((o_here, no + i_order[(j + 1) % ni], i_here))
            j += 1
    return np.array(triangles, dtype=np.int64)


def tile_mesh(tile: Mapping[str, Any], relief: Relief, cfg: Mapping[str, Any], spacing: float):
    """One tile as a closed solid: vertices (mm, the map's own coordinates)
    and anticlockwise-outward triangles, with what it holds."""
    loop, panels = _outer(tile, cfg, spacing)
    labels, label_mm = _label(tile, loop, cfg)
    loops = [loop] + [_densify(shape, min(0.5, spacing / 2.0, label_mm * 0.04)) for shape in labels]
    top, top_points, bottom, bottom_points = _flat_faces(loops, panels, spacing)
    loop = loops[0]
    nb = len(loop)
    band = relief.base_mm - BAND_GAP_MM

    vertices = [np.column_stack((top_points, relief.z(top_points[:, 0], top_points[:, 1])))]
    faces = [top]
    count = len(top_points)

    def add(points3):
        nonlocal count
        vertices.append(np.asarray(points3, dtype=np.float64))
        first = count
        count += len(points3)
        return first

    # Top points: the outline is first (0..nb-1). The band's upper line and
    # the underside follow.
    middle = add(np.column_stack((loop, np.full(nb, band))))
    under = add(np.column_stack((bottom_points, np.zeros(len(bottom_points)))))
    # The underside faces down: its triangles turned over, the label's holes
    # left out.
    holes = np.zeros(len(bottom), dtype=bool)
    if len(loops) > 1:
        centroids = bottom_points[bottom].mean(axis=1)
        for shape in loops[1:]:
            holes |= PolygonPath(shape).contains_points(centroids)
    faces.append(under + bottom[~holes][:, [0, 2, 1]])

    k = np.arange(nb)
    k1 = (k + 1) % nb
    t0, t1 = k, k1
    m0, m1 = middle + k, middle + k1
    b0, b1 = under + k, under + k1
    faces.append(np.column_stack((m0, m1, t1)))
    faces.append(np.column_stack((m0, t1, t0)))
    in_panel = np.zeros(nb, dtype=bool)
    for panel in panels:
        first, last = panel["first"], panel["last"]
        span = (np.arange(first, first + ((last - first) % nb)) % nb)
        in_panel[span] = True
    plain = ~in_panel
    faces.append(np.column_stack((b0[plain], b1[plain], m1[plain])))
    faces.append(np.column_stack((b0[plain], m1[plain], m0[plain])))

    radius = (cfg["magnet_d_mm"] + cfg["clearance_mm"]) / 2.0
    deep = cfg["magnet_depth_mm"] + cfg["clearance_mm"]
    for panel in panels:
        first, last = panel["first"], panel["last"]
        index = np.arange(first, first + ((last - first) % nb) + 1) % nb
        along, outward = panel["along"], panel["outward"]
        origin = loop[index[0]]
        u = (loop[index] - origin) @ along
        # The panel's outline in the wall's own plane (u along, w up):
        # bottom left to right, then the band's top right to left.
        outline_uw = np.concatenate((np.column_stack((u, np.zeros(len(u)))),
                                     np.column_stack((u[::-1], np.full(len(u), band)))))
        numbers = np.concatenate((under + index, middle + index[::-1]))
        centre = np.array([panel["spot"], band / 2.0])
        angle = np.linspace(-math.pi, math.pi, CIRCLE_SIDES, endpoint=False)
        circle = centre + radius * np.column_stack((np.cos(angle), np.sin(angle)))
        flat = _annulus(outline_uw, circle, centre)
        mouth = add(np.column_stack((origin + np.outer(circle[:, 0], along), circle[:, 1])))
        inward = -outward * deep
        back = add(np.column_stack((origin + np.outer(circle[:, 0], along) + inward, circle[:, 1])))
        hub = add([[*(origin + along * centre[0] + inward), centre[1]]])
        lookup = np.concatenate((numbers, mouth + np.arange(CIRCLE_SIDES)))
        faces.append(lookup[flat])
        c = np.arange(CIRCLE_SIDES)
        c1 = (c + 1) % CIRCLE_SIDES
        faces.append(np.column_stack((mouth + c, mouth + c1, back + c1)))
        faces.append(np.column_stack((mouth + c, back + c1, back + c)))
        faces.append(np.column_stack((np.full(CIRCLE_SIDES, hub), back + c, back + c1)))

    # Each pressed-in shape: walls up from the underside and a ceiling.
    offset = nb
    for shape in loops[1:]:
        n = len(shape)
        ring = under + offset + np.arange(n)
        ring1 = under + offset + (np.arange(n) + 1) % n
        roof = add(np.column_stack((shape, np.full(n, DEBOSS_MM))))
        r0, r1 = roof + np.arange(n), roof + (np.arange(n) + 1) % n
        faces.append(np.column_stack((ring1, ring, r0)))
        faces.append(np.column_stack((ring1, r0, r1)))
        inside = bottom[holes]
        mine = inside[(inside >= offset).all(axis=1) & (inside < offset + n).all(axis=1)]
        faces.append(roof + (mine - offset)[:, [0, 2, 1]])
        offset += n

    vertices = np.concatenate(vertices)
    faces = np.concatenate(faces).astype(np.int64)
    holds = {"magnets": sum(1 for _ in panels), "label_mm": round(label_mm, 1),
             "tabs": sum(1 for edge in tile["edges"] if edge["kind"] == "male"),
             "sockets": sum(1 for edge in tile["edges"] if edge["kind"] == "female")}
    return vertices, faces, holds


def _densify(shape: np.ndarray, spacing: float) -> np.ndarray:
    points = []
    for k in range(len(shape)):
        points += _run(shape[k], shape[(k + 1) % len(shape)], spacing)
    return np.array(points)


def check_solid(vertices: np.ndarray, faces: np.ndarray) -> Dict[str, Any]:
    """Whether a mesh is a closed, consistently wound solid: every edge in
    exactly two triangles running opposite ways, no vertex repeated at a
    point, no flat triangle, and a positive volume (mm³)."""
    n = len(vertices)
    directed = np.concatenate((faces[:, [0, 1]], faces[:, [1, 2]], faces[:, [2, 0]]))
    forward = directed[:, 0] * n + directed[:, 1]
    backward = directed[:, 1] * n + directed[:, 0]
    unique = len(np.unique(forward)) == len(forward)
    paired = bool(np.isin(backward, forward).all())
    used = np.unique(faces)
    positions = np.round(vertices[used], 5)
    distinct = len(np.unique(positions, axis=0)) == len(used)
    corners = vertices[faces]
    cross = np.cross(corners[:, 1] - corners[:, 0], corners[:, 2] - corners[:, 0])
    flat = int((np.linalg.norm(cross, axis=1) < 1e-10).sum())
    volume = float(np.einsum("ij,ij->i", corners[:, 0], np.cross(corners[:, 1], corners[:, 2])).sum() / 6.0)
    return {"closed": unique and paired, "distinct": distinct, "flat_triangles": flat,
            "volume_mm3": volume, "ok": unique and paired and distinct and flat == 0 and volume > 0}


def compact(vertices: np.ndarray, faces: np.ndarray):
    """Only the vertices the faces use, renumbered."""
    used, inverse = np.unique(faces.ravel(), return_inverse=True)
    return vertices[used], inverse.reshape(faces.shape)


# ---------------------------------------------------------------------------
# The plan: what the export will be, before anyone waits for it
# ---------------------------------------------------------------------------

def _footprint_box(tile, cfg) -> np.ndarray:
    """The tile's extent with its tabs, mm."""
    points = [tile["outline"]]
    for edge in tile["edges"]:
        if edge["kind"] == "male":
            path, _ = _edge_path(edge, cfg, 1e9)
            points.append(np.array(path))
    every = np.concatenate(points)
    return every.max(axis=0) - every.min(axis=0)


def _spacing(relief: Relief, cfg: Mapping[str, Any]) -> float:
    if cfg.get("sample_mm") is not None:
        return float(cfg["sample_mm"])
    low, high = AUTO_SAMPLE_MM
    spacing = min(max(relief.cell_mm, low), high)
    # A tile of the largest size stays under the per-tile ceiling.
    area = float(cfg["tile_mm"]) ** 2 * 1.2
    return max(spacing, math.sqrt(2.0 * area / (0.9 * MAX_TILE_TRIANGLES)))


def _estimate(tile, spacing: float) -> int:
    outline = tile["outline"]
    area = abs(_area(outline))
    perimeter = float(np.sum(np.linalg.norm(np.roll(outline, -1, axis=0) - outline, axis=1)))
    return int(2.0 * area / spacing ** 2 + 5.0 * perimeter / spacing + 900)


def plan(ground, values: Optional[Mapping[str, Any]] = None) -> Dict[str, Any]:
    """What a tile set of ``ground`` with ``values`` would be: the tiles,
    their sizes against the bed, the relief and the files' sizes."""
    cfg = settings(values)
    relief = Relief(ground, cfg)
    tiles = layout(relief.width_mm, relief.depth_mm, cfg)
    if len(tiles) > MAX_TILES:
        raise ValueError(Text("That makes {count} tiles; the most is {most}. Choose larger tiles or a narrower print",
                              count=len(tiles), most=MAX_TILES))
    spacing = _spacing(relief, cfg)
    bed = sorted((cfg["bed_x_mm"], cfg["bed_y_mm"]))
    oversize, largest, triangles, per_tile = [], np.zeros(2), 0, 0
    for tile in tiles:
        box = _footprint_box(tile, cfg)
        largest = np.maximum(largest, box)
        if sorted(box.tolist())[0] > bed[0] + 1e-6 or sorted(box.tolist())[1] > bed[1] + 1e-6:
            oversize.append(tile["number"])
        estimate = _estimate(tile, spacing)
        per_tile = max(per_tile, estimate)
        triangles += estimate
    tall = relief.top_mm > cfg["bed_z_mm"]
    joints = sum(1 for tile in tiles for edge in tile["edges"] if edge["kind"] == "male")
    magnets = sum(len(edge.get("spots") or []) for tile in tiles for edge in tile["edges"]
                  if edge["kind"] == "magnet")
    stl_bytes = len(tiles) * 84 + triangles * 50
    # Measured on rough and smooth maps: binary STL deflates to about two
    # fifths, and the 3MF's zipped XML is about a fifth of the STL it repeats.
    estimate_bytes = int(stl_bytes * 0.42 + (stl_bytes * 0.22 if cfg["threemf"] else 0) + 400_000)
    columns = max(tile["col"] for tile in tiles) - min(tile["col"] for tile in tiles) + 1
    rows = max(tile["row"] for tile in tiles) + 1
    km_per_mm = relief.cell_m * relief.w / relief.width_mm / 1000.0
    return {
        "scope": ground.scope, "name": ground.name, "shape": cfg["shape"], "joint": cfg["joint"],
        "sea": cfg["sea"], "tiles": len(tiles), "rows": rows, "columns": columns,
        "tile_mm": cfg["tile_mm"], "map_mm": [round(relief.width_mm, 1), round(relief.depth_mm, 1)],
        "largest_mm": [round(float(largest[0]), 1), round(float(largest[1]), 1)],
        "height_mm": round(relief.printed_top(spacing), 1), "relief_mm": round(relief.relief_mm, 1),
        "base_mm": cfg["base_mm"], "base_raised_from": cfg["base_raised_from"],
        "magnet_d_mm": cfg["magnet_d_mm"], "exaggeration": relief.exaggeration,
        "exaggeration_auto": relief.auto, "km_per_mm": round(km_per_mm, 4),
        "relief_m": [round(relief.low), round(relief.high)],
        "sample_mm": round(spacing, 3), "cell_mm": round(relief.cell_mm, 3),
        "triangles": triangles, "tile_triangles": per_tile,
        "stl_bytes": stl_bytes, "bytes": estimate_bytes,
        "joints": joints, "magnets": magnets, "threemf": cfg["threemf"],
        "bed_mm": [cfg["bed_x_mm"], cfg["bed_y_mm"], cfg["bed_z_mm"]],
        "oversize": oversize, "too_tall": tall,
        "fits_bed": not oversize and not tall,
        "within_limit": per_tile <= MAX_TILE_TRIANGLES and triangles <= MAX_TRIANGLES,
    }


# ---------------------------------------------------------------------------
# Files
# ---------------------------------------------------------------------------

def stl_bytes(vertices: np.ndarray, faces: np.ndarray, header: str) -> bytes:
    """Binary STL (terrain_interchange's encoder)."""
    from .terrain_interchange import _encode
    return _encode(vertices, faces, "stl", header)


THREEMF_TYPES = (
    '<?xml version="1.0" encoding="UTF-8"?>\n'
    '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
    '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
    '<Default Extension="model" ContentType="application/vnd.ms-package.3dmanufacturing-3dmodel+xml"/>'
    '</Types>\n')
THREEMF_RELS = (
    '<?xml version="1.0" encoding="UTF-8"?>\n'
    '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
    '<Relationship Target="/3D/3dmodel.model" Id="rel0" '
    'Type="http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel"/>'
    '</Relationships>\n')
THREEMF_CORE = "http://schemas.microsoft.com/3dmanufacturing/core/2015/02"


class ThreeMF:
    """A 3MF package written a tile at a time: each tile its own object, the
    build placing each where it sits in the assembled map."""

    def __init__(self, path: str, title: str):
        self.archive = zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED, compresslevel=6)
        self.archive.writestr("[Content_Types].xml", THREEMF_TYPES)
        self.archive.writestr("_rels/.rels", THREEMF_RELS)
        self.model = self.archive.open("3D/3dmodel.model", "w", force_zip64=True)
        self.items: List[Tuple[int, float, float]] = []
        self._write(f'<?xml version="1.0" encoding="UTF-8"?>\n'
                    f'<model unit="millimeter" xml:lang="en-US" xmlns="{THREEMF_CORE}">\n'
                    f'<metadata name="Title">{escape(title)}</metadata>\n'
                    '<metadata name="Application">CartoVox</metadata>\n<resources>\n')

    def _write(self, text: str) -> None:
        self.model.write(text.encode("utf-8"))

    def add(self, name: str, vertices: np.ndarray, faces: np.ndarray, at: Tuple[float, float]) -> None:
        number = len(self.items) + 1
        self._write(f'<object id="{number}" type="model" name={quoteattr(name)}><mesh><vertices>\n')
        stream = io.StringIO()
        np.savetxt(stream, vertices, fmt='<vertex x="%.4f" y="%.4f" z="%.4f"/>')
        self._write(stream.getvalue())
        self._write('</vertices><triangles>\n')
        stream = io.StringIO()
        np.savetxt(stream, faces, fmt='<triangle v1="%d" v2="%d" v3="%d"/>')
        self._write(stream.getvalue())
        self._write('</triangles></mesh></object>\n')
        self.items.append((number, float(at[0]), float(at[1])))

    def close(self) -> None:
        self._write('</resources>\n<build>\n')
        for number, x, y in self.items:
            self._write(f'<item objectid="{number}" transform="1 0 0 0 1 0 0 0 1 {x:.4f} {y:.4f} 0"/>\n')
        self._write('</build>\n</model>\n')
        self.model.close()
        self.archive.close()


def tile_name(number: int, count: int) -> str:
    return f"tile-{number:0{max(2, len(str(count)))}d}"


def _sheet_picture(ground, relief: Relief, tiles, max_px: int = 2400) -> bytes:
    """The assembly sheet's map: the ground shaded, the tiles outlined and
    numbered."""
    from PIL import Image, ImageDraw, ImageFont
    from .continent_views import hill_shade
    elevation = np.asarray(ground.elevation, dtype=np.float32)
    land = np.asarray(ground.land, dtype=bool)
    h, w = elevation.shape
    scale = max_px / max(relief.width_mm, relief.depth_mm)
    size = (max(1, round(relief.width_mm * scale)), max(1, round(relief.depth_mm * scale)))
    light = hill_shade(elevation, ground.cell_m / 1000.0)
    sea = np.array([168, 192, 205], dtype=np.float32)
    ground_ink = np.array([214, 200, 165], dtype=np.float32)
    colour = np.where(land[..., None], ground_ink, sea) * (0.55 + 0.45 * light[..., None])
    picture = Image.fromarray(np.clip(colour, 0, 255).astype(np.uint8), "RGB").resize(size, Image.BILINEAR)
    draw = ImageDraw.Draw(picture)
    import matplotlib
    font_path = os.path.join(matplotlib.get_data_path(), "fonts", "ttf", "DejaVuSans-Bold.ttf")
    tile_px = float(np.median([float(np.ptp(tile["outline"][:, 0])) for tile in tiles])) * scale
    font = ImageFont.truetype(font_path, max(10, int(tile_px * 0.18)))

    def px(points):
        return [(float(x) * scale, (relief.depth_mm - float(y)) * scale) for x, y in points]

    for tile in tiles:
        draw.polygon(px(tile["outline"]), outline=(40, 34, 28), width=max(2, int(scale * 0.8)))
    for tile in tiles:
        x, y = px([centroid(tile["outline"])])[0]
        draw.text((x, y), str(tile["number"]), font=font, fill=(25, 22, 18), anchor="mm",
                  stroke_width=max(2, font.size // 8), stroke_fill=(250, 247, 240))
    stream = io.BytesIO()
    picture.save(stream, format="PNG", optimize=True)
    return stream.getvalue()


def readme(facts: Mapping[str, Any], notes: Sequence[str] = ()) -> str:
    """The README's Markdown: what was cut, how to print it and how it joins."""
    scope = {"world": "the World map", "continent": "a continent map", "region": "a region map",
             "disc": "a disc world's map"}.get(facts["scope"], "a map")
    shape = "square" if facts["shape"] == "square" else "hexagonal"
    name = facts.get("name") or "Map"
    lines = [
        f"# {name}: interlocking map tiles",
        "",
        f"Exported by CartoVox from {scope}: {facts['tiles']} {shape} tiles of {facts['tile_mm']:g} mm "
        f"({facts['rows']} rows), joining into a relief map {facts['map_mm'][0]:g} x {facts['map_mm'][1]:g} mm.",
        "",
        "## Scale",
        f"- Across the map, 1 mm is {facts['km_per_mm']:,.4g} km.",
        f"- Heights are exaggerated {facts['exaggeration']:g} times: the ground from "
        f"{facts['relief_m'][0]:,} m to {facts['relief_m'][1]:,} m stands {facts['relief_mm']:g} mm "
        f"on a {facts['base_mm']:g} mm base; the highest point of the print is {facts['height_mm']:g} mm"
        + (" (a peak narrower than the printed detail comes out lower)."
           if facts["height_mm"] < facts["base_mm"] + facts["relief_mm"] - 0.15 else "."),
        {"flat": "- The sea is a smooth plate at sea level.",
         "shelf": f"- The sea floor is kept down to {SHELF_DEPTH_M:,.0f} m; the deep ocean below it is flat.",
         "floor": "- The whole sea floor is kept."}[facts["sea"]],
        f"- The ground is sampled every {facts['sample_mm']:g} mm; the map's own cells are "
        f"{facts['cell_mm']:g} mm on the print. Detail finer than a cell is read between cells and adds no relief.",
    ]
    lines += [f"- {note}" for note in notes]
    if facts["scope"] == "disc":
        lines.append("- Past the disc's rim the print is a flat plate.")
    lines += [
        "",
        "## Printing",
        "- Every file is in millimetres and lies as it prints: flat underside down. No supports are needed.",
        "- Print every tile with the same printer, filament and settings, so their heights match.",
        "- A 0.2 mm layer height suits most maps; 0.12 mm brings out low hills. Three walls and 10 to 15% infill.",
        "- Turn the brim off: a brim along an edge stops the tiles meeting.",
    ]
    bed = facts["bed_mm"]
    if facts["fits_bed"]:
        lines.append(f"- Every tile fits a {bed[0]:g} x {bed[1]:g} x {bed[2]:g} mm bed "
                     f"(the largest, tabs included, is {facts['largest_mm'][0]:g} x {facts['largest_mm'][1]:g} mm).")
    else:
        if facts["oversize"]:
            lines.append(f"- Tiles {', '.join(str(n) for n in facts['oversize'])} are larger than a "
                         f"{bed[0]:g} x {bed[1]:g} mm bed.")
        if facts["too_tall"]:
            lines.append(f"- The highest ground, {facts['height_mm']:g} mm, is taller than the bed's {bed[2]:g} mm.")
    lines += ["", "## Putting it together",
              "- Tile 1 is the north-west corner; numbers run west to east, a row at a time, "
              "as on the assembly sheet. Each tile's number and a north arrow are pressed into its underside.",
              ]
    if facts["joint"] == "dovetail":
        lines += [
            "- On each shared edge the tile with the lower number holds the dovetail tab and the other the "
            "socket. Lay out a row, then lower each tile onto its neighbours from above: dovetails slide "
            "together downwards, not sideways.",
            f"- Tabs are {facts['clearance_mm']:g} mm narrower than their sockets. Too tight: sand the tab or "
            "export again with more clearance. Too loose: a drop of glue, or less clearance.",
        ]
    elif facts["joint"] == "magnet":
        lines += [
            f"- Each socket takes a {facts['magnet_d_mm']:g} x {facts['magnet_depth_mm']:g} mm disc magnet; "
            f"there are {facts['magnets']} in all, two sides of each joint. Glue them flush.",
            "- Poles: in every socket facing east or south (towards a higher-numbered tile) put the north pole "
            "out; in every socket facing west or north, the south pole out. Check each with a spare magnet "
            "before the glue sets, so every pair pulls rather than pushes.",
        ]
    else:
        lines.append("- The edges are plain: the tiles butt together on a board, glued or held in a frame.")
    lines += ["", "## Files",
              "- `tiles/`: one binary STL a tile, named by its number.",
              ]
    if facts["threemf"]:
        lines.append("- `map-tiles.3mf`: every tile as its own object, laid out as assembled; "
                     "a slicer can arrange them onto plates.")
    lines += ["- `assembly-sheet.pdf`: the map with every tile's outline and number, and these notes.", ""]
    return "\n".join(lines)


def write_tiles(ground, directory: str, values: Optional[Mapping[str, Any]] = None) -> Dict[str, Any]:
    """The tile set as a zip in ``directory`` (removed by the caller once
    sent), with its download name and facts."""
    from .engine_pack import file_stem
    from .print_text import markdown_pdf
    facts = plan(ground, values)
    if not facts["within_limit"]:
        raise ValueError(Text("That many triangles is more than a tile set may hold here. Choose a coarser detail or larger tiles"))
    if not facts["fits_bed"]:
        if facts["oversize"]:
            raise ValueError(Text("Some tiles are larger than the printer's bed. Choose smaller tiles or a larger bed"))
        raise ValueError(Text("The highest ground is taller than the printer's bed. Choose less exaggeration"))
    cfg = settings(values)
    facts.update(clearance_mm=cfg["clearance_mm"], magnet_d_mm=cfg["magnet_d_mm"],
                 magnet_depth_mm=cfg["magnet_depth_mm"])
    relief = Relief(ground, cfg)
    tiles = layout(relief.width_mm, relief.depth_mm, cfg)
    spacing = facts["sample_mm"]
    os.makedirs(directory, exist_ok=True)
    handle, path = tempfile.mkstemp(prefix=".print-tiles-", suffix=".zip", dir=directory)
    os.close(handle)
    model_path = None
    stem = file_stem(ground.name, ground.scope)
    try:
        with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
            three = None
            if cfg["threemf"]:
                model_handle, model_path = tempfile.mkstemp(prefix=".print-tiles-", suffix=".3mf", dir=directory)
                os.close(model_handle)
                three = ThreeMF(model_path, f"{ground.name or 'Map'} tiles")
            made = 0
            for tile in tiles:
                vertices, faces, _holds = tile_mesh(tile, relief, cfg, spacing)
                vertices, faces = compact(vertices, faces)
                check = check_solid(vertices, faces)
                if not check["ok"]:
                    raise ValueError(Text("Tile {number} did not close into a solid; choose another detail",
                                          number=tile["number"]))
                origin = vertices[:, :2].min(axis=0)
                local = vertices - np.array([origin[0], origin[1], 0.0])
                name = tile_name(tile["number"], len(tiles))
                header = f"CartoVox map tile {tile['number']} of {len(tiles)}; mm; solid"
                archive.writestr(f"tiles/{name}.stl", stl_bytes(local, faces, header))
                if three is not None:
                    three.add(f"Tile {tile['number']}", local, faces, (origin[0], origin[1]))
                made += len(faces)
            if three is not None:
                three.close()
                archive.write(model_path, "map-tiles.3mf", compress_type=zipfile.ZIP_STORED)
            text = readme(facts, getattr(ground, "detail_notes", ()) or ())
            archive.writestr("README.md", text)
            picture = _sheet_picture(ground, relief, tiles)
            archive.writestr("assembly-sheet.pdf", markdown_pdf(
                text, title=f"{ground.name or 'Map'} tiles",
                pictures=[(picture, f"{ground.name or 'Map'}: {facts['tiles']} tiles")]))
        facts["triangles"] = made
    except BaseException:
        if os.path.exists(path):
            os.unlink(path)
        raise
    finally:
        if model_path and os.path.exists(model_path):
            os.unlink(model_path)
    return {"path": path, "facts": facts,
            "download_name": f"{stem}_map_tiles_{facts['shape']}_{facts['tiles']}.zip"}
