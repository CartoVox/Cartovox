"""The author's own regions, and their edits to the natural ones.

A world's natural regions (world/physiography.py) follow the ground: height,
relief, moisture and warmth. They are not what a people calls its land. A
tester: "they are based on altitude similarity more than cultural identity.
Add an option to change and add regions that don't follow terrain -- like
the US 'West Coast'."

Two kinds of author data live here, in ``own_regions.json`` beside the
world:

* **Own regions.** A named area the author drew -- a lasso, a polygon, or
  cells painted with a brush -- of a kind (cultural, political, historical,
  informal or other) and an optional colour. It may overlap the natural
  regions, the realms and the author's other regions, and may take in land
  and sea alike. A natural region split in two gives its second part to an
  own region of kind ``natural``.
* **Edits to the natural regions.** Ground painted onto one or taken off it,
  one merged into another, one hidden. These are deltas on top of the
  generated physiography, replayed in the order they were made, so a
  rebuild that redraws the natural regions keeps them: natural regions keep
  their numbers through a re-simulation (world/name_continuity.keep_regions),
  and an edit for a number the rebuilt world no longer has is left alone and
  reported, never moved onto another region.

Every shape is kept as longitude and latitude rings, read even-odd, never as
cells: a lasso is its own outline, and painted cells are traced round their
edges. The rings are rasterised again whenever the world is read, at
whatever resolution it now has, so a resolution upgrade or a rebuild of a
different size keeps every region where it was drawn. At the resolution the
cells were painted at the trace gives back exactly the cells painted. A ring
drawn round a pole (a disc's hub) takes in the pole.

An own region is one or more **parts** (a merge joins two regions' parts),
each an outline and the changes made to it since, in order: ground added,
taken away, or all but a cut kept (a split). Nothing is traced again when
a region changes, so ground painted on a continent's or a disc's own finer
map keeps its fine edges however the region is changed later on the World
map; only a region past :data:`MAX_REGION_EDITS` changes is traced once
into a single outline, on the map being worked on.

The same regions are read on every map of the world: the World map's grid
(:class:`Ground`) and the continent, region and disc maps' own frames
(:class:`FrameGround`, world/own_region_maps.py), each rasterising the
rings on its own cells.

Nothing here is simulated and nothing is written to the world's fields:
readers ask :func:`natural_map` for the natural regions as edited and
:func:`own_masks` for the author's regions.
"""

from __future__ import annotations

import json
import math
import os
import re
import struct
import threading
import time
from collections import OrderedDict
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

import numpy as np

from .manifest import atomic_write_json, read_json
from .ui_text import Text

FILE = "own_regions.json"
VERSION = 1
#: The kinds an author region may be. ``natural`` is the part split off a
#: natural region.
KINDS = ("cultural", "political", "historical", "informal", "other", "natural", "biome")
KIND_LABELS = {
    "cultural": "Cultural region", "political": "Political region",
    "historical": "Historical region", "informal": "Informal region",
    "other": "Region", "natural": "Natural region", "biome": "Biome region",
}
#: Offered to a new region in turn.
COLOURS = ("#d9a441", "#5f8fcf", "#c4665a", "#6aa86b", "#9a72c4", "#d98a3d",
           "#4fa8a0", "#c46a92")
MAX_REGIONS = 200
MAX_EDITS = 400
#: Changes one own region keeps before it is traced into one outline again.
MAX_REGION_EDITS = 120
#: What a change does to a part: ground added, taken away, or kept only
#: inside a cut.
SHAPE_OPS = ("add", "remove", "keep")
MAX_RINGS = 800
#: Vertices in one region's rings together, and in one drawn outline.
MAX_POINTS = 80_000
MAX_DRAWN_POINTS = 2_000
MAX_BYTES = 8 * 1024 * 1024
#: A brush's radius: down to half a kilometre for a region world's own
#: small map, whose cells are tens of metres across.
MIN_BRUSH_KM = 0.5
MAX_BRUSH_KM = 2_000.0
MAX_NAME = 120
MAX_NOTES = 4_000
#: A traced edge never runs further than this share of the world's width,
#: so a ring read back edge by edge never mistakes a long edge for one
#: crossing the date line the short way.
LONGEST_EDGE_SHARE = 0.125
FIELD_MAGIC = b"CVRF"
FIELD_CONTENT_TYPE = "application/x-cartovox-regions-field"
NATURAL_OPS = ("add", "remove", "merge", "hide")

_OWN_ID = re.compile(r"own_(\d{4,6})")
_NATURAL_ID = re.compile(r"phys_(\d{1,6})")
_COLOUR = re.compile(r"#[0-9a-fA-F]{6}")


class RegionConflict(ValueError):
    """The regions changed in another window since they were read."""


# ---------------------------------------------------------------------------
# The document
# ---------------------------------------------------------------------------

def empty() -> Dict[str, Any]:
    return {"version": VERSION, "revision": 0, "next": 1, "regions": [], "natural": []}


def _text(value: Any, limit: int) -> str:
    if not isinstance(value, str):
        return ""
    printable = re.sub(r"[\x00-\x08\x0b-\x1f\x7f]+", " ", value).strip()
    return printable[:limit].strip()


def _point(value: Any) -> Optional[List[float]]:
    if isinstance(value, Mapping):
        value = [value.get("lon"), value.get("lat")]
    if not isinstance(value, (list, tuple)) or len(value) != 2:
        return None
    try:
        lon, lat = float(value[0]), float(value[1])
    except (TypeError, ValueError):
        return None
    if not (math.isfinite(lon) and math.isfinite(lat)) or abs(lat) > 90.0 or abs(lon) > 540.0:
        return None
    return [round(lon, 5), round(lat, 5)]


def clean_ring(value: Any, *, limit: int = MAX_POINTS) -> Optional[List[List[float]]]:
    """A ring of [lon, lat] points, or None when it is not one."""
    if not isinstance(value, (list, tuple)) or not 3 <= len(value) <= limit:
        return None
    points = [_point(item) for item in value]
    if any(point is None for point in points):
        return None
    if points[0] == points[-1]:
        points = points[:-1]
    return points if len(points) >= 3 else None


def clean_rings(value: Any) -> List[List[List[float]]]:
    rings = []
    total = 0
    for item in value if isinstance(value, (list, tuple)) else []:
        ring = clean_ring(item)
        if ring is None:
            continue
        total += len(ring)
        if len(rings) >= MAX_RINGS or total > MAX_POINTS:
            break
        rings.append(ring)
    return rings


def _clean_part(value: Any) -> Optional[Dict[str, Any]]:
    """One part of an own region: its outline and its changes in order."""
    if not isinstance(value, Mapping):
        return None
    rings = clean_rings(value.get("rings"))
    if not rings:
        return None
    out: Dict[str, Any] = {"rings": rings}
    edits = []
    for edit in value.get("edits") if isinstance(value.get("edits"), list) else []:
        if not isinstance(edit, Mapping) or edit.get("op") not in SHAPE_OPS:
            continue
        edit_rings = clean_rings(edit.get("rings"))
        if edit_rings:
            edits.append({"op": edit["op"], "rings": edit_rings})
    if edits:
        out["edits"] = edits[:MAX_REGION_EDITS]
    return out


def _clean_parts(value: Any) -> List[Dict[str, Any]]:
    parts = []
    for part in map(_clean_part, value if isinstance(value, list) else []):
        if part is None:
            continue
        parts.append(part)
        if part_points(parts) > MAX_POINTS:
            parts.pop()
            break
    return parts


def part_points(parts: Sequence[Mapping[str, Any]]) -> int:
    """Vertices in a region's parts and their changes together."""
    total = 0
    for part in parts:
        total += sum(len(ring) for ring in part["rings"])
        for edit in part.get("edits") or ():
            total += sum(len(ring) for ring in edit["rings"])
    return total


def part_edits(parts: Sequence[Mapping[str, Any]]) -> int:
    return sum(len(part.get("edits") or ()) for part in parts)


def _clean_region(row: Any) -> Optional[Dict[str, Any]]:
    if not isinstance(row, Mapping) or not isinstance(row.get("id"), str) \
            or not _OWN_ID.fullmatch(row["id"]):
        return None
    parts = _clean_parts(row.get("parts"))
    name = _text(row.get("name"), MAX_NAME)
    if not parts or not name:
        return None
    kind = row.get("kind") if row.get("kind") in KINDS else "other"
    out = {"id": row["id"], "name": name, "kind": kind, "parts": parts}
    colour = row.get("colour")
    if isinstance(colour, str) and _COLOUR.fullmatch(colour):
        out["colour"] = colour.lower()
    notes = _text(row.get("notes"), MAX_NOTES)
    if notes:
        out["notes"] = notes
    # The words the author attached. Absent on every region saved before
    # describing lived here, and still absent until they write some.
    description = _text(row.get("description"), MAX_NOTES)
    if description:
        out["description"] = description
    if row.get("plate") is True:
        out["plate"] = True
    if isinstance(row.get("from"), str) and _NATURAL_ID.fullmatch(row["from"]):
        out["from"] = row["from"]
    # Only a biome region carries which biome it paints. Other kinds stay
    # the records they were.
    if kind == "biome":
        from .biome_author import paintable_key
        biome = row.get("biome")
        if paintable_key(biome):
            out["biome"] = str(biome)
    return out


def _clean_edit(row: Any) -> Optional[Dict[str, Any]]:
    if not isinstance(row, Mapping) or row.get("op") not in NATURAL_OPS:
        return None
    region = row.get("region")
    if not isinstance(region, str) or not _NATURAL_ID.fullmatch(region):
        return None
    out = {"op": row["op"], "region": region}
    if row["op"] in ("add", "remove"):
        rings = clean_rings(row.get("rings"))
        if not rings:
            return None
        out["rings"] = rings
    elif row["op"] == "merge":
        into = row.get("into")
        if not isinstance(into, str) or not _NATURAL_ID.fullmatch(into) or into == region:
            return None
        out["into"] = into
    return out


def clean(value: Any) -> Dict[str, Any]:
    """The document as kept: every record that does not parse is dropped on
    its own, so one bad record never takes the others with it."""
    if not isinstance(value, Mapping):
        return empty()
    regions, seen = [], set()
    for row in (value.get("regions") if isinstance(value.get("regions"), list) else [])[:MAX_REGIONS]:
        region = _clean_region(row)
        if region is None or region["id"] in seen:
            continue
        seen.add(region["id"])
        regions.append(region)
    edits = [edit for edit in map(_clean_edit, (value.get("natural") if isinstance(value.get("natural"), list)
                                                 else [])[:MAX_EDITS]) if edit]
    revision = value.get("revision")
    revision = revision if type(revision) is int and revision >= 0 else 0
    numbers = [int(_OWN_ID.fullmatch(row["id"]).group(1)) for row in regions]
    following = value.get("next")
    following = following if type(following) is int and following > 0 else 1
    return {"version": VERSION, "revision": revision,
            "next": max([following, *[number + 1 for number in numbers]]),
            "regions": regions, "natural": edits}


def load(world_dir: str) -> Dict[str, Any]:
    path = os.path.join(world_dir, FILE)
    if os.path.islink(path) or not os.path.isfile(path):
        return empty()
    if os.path.getsize(path) > MAX_BYTES:
        raise ValueError(Text("Your regions file is larger than 8 MB and was not read."))
    return clean(read_json(path, {}) or {})


def _write(world_dir: str, document: Dict[str, Any]) -> None:
    document["revision"] = int(document.get("revision") or 0) + 1
    document["modified"] = int(time.time())
    atomic_write_json(os.path.join(world_dir, FILE), document, compact=True)


# ---------------------------------------------------------------------------
# Rings and cells
# ---------------------------------------------------------------------------

def _unwrap(ring: Sequence[Sequence[float]]) -> np.ndarray:
    """Longitudes carried on past the date line the short way, point to point."""
    points = np.asarray(ring, dtype=np.float64)
    lons = points[:, 0].copy()
    steps = np.diff(lons)
    steps = (steps + 180.0) % 360.0 - 180.0
    lons[1:] = lons[0] + np.cumsum(steps)
    return np.stack([lons, points[:, 1]], axis=1)


def closed_round_pole(points: np.ndarray) -> np.ndarray:
    """An unwrapped ring that winds round a pole, closed over that pole.

    A ring drawn round a disc's hub, or round a pole on a globe, runs once
    round in longitude: unwrapped it does not meet itself. It is closed
    along the pole it goes round -- the north when most of it lies north of
    the equator -- so it takes in the cap it encircles.
    """
    lons = points[:, 0]
    closing = (lons[0] - lons[-1] + 180.0) % 360.0 - 180.0
    turns = int(round((lons[-1] + closing - lons[0]) / 360.0))
    if not turns:
        return points
    pole = 90.0 if float(np.mean(points[:, 1])) >= 0.0 else -90.0
    back = lons[0] + 360.0 * turns
    return np.concatenate([points, [[back, points[0, 1]], [back, pole], [lons[0], pole]]])


def fill(xs: np.ndarray, ys: np.ndarray, width: int, height: int, *, wrap: bool) -> np.ndarray:
    """The cells whose centres lie inside one polygon given in cell units
    (x across, y down, a cell's centre at +0.5), read even-odd. ``wrap``
    carries spans past the right edge round to the left, as longitude does;
    without it they stop at the edges."""
    mask = np.zeros((height, width), dtype=bool)
    if len(xs) < 3:
        return mask
    x0, y0 = xs, ys
    x1, y1 = np.roll(xs, -1), np.roll(ys, -1)
    low, high = np.minimum(y0, y1), np.maximum(y0, y1)
    # A row's centre line y = r + 0.5 crosses an edge when low <= y < high.
    first = np.clip(np.ceil(low - 0.5), 0, height).astype(np.int64)
    last = np.clip(np.ceil(high - 0.5), 0, height).astype(np.int64)
    counts = np.maximum(last - first, 0)
    if not counts.any():
        return mask
    edge = np.repeat(np.arange(len(xs)), counts)
    starts = np.repeat(first, counts)
    offsets = np.arange(len(edge)) - np.repeat(np.cumsum(counts) - counts, counts)
    rows = starts + offsets
    y = rows + 0.5
    dy = y1[edge] - y0[edge]
    x = x0[edge] + (y - y0[edge]) * (x1[edge] - x0[edge]) / dy
    order = np.lexsort((x, rows))
    rows, x = rows[order], x[order]
    # Crossings pair up along each row: inside between the first and the
    # second, the third and the fourth.
    boundaries = np.flatnonzero(np.r_[True, rows[1:] != rows[:-1]])
    position = np.arange(len(rows)) - np.repeat(boundaries, np.diff(np.r_[boundaries, len(rows)]))
    even = position % 2 == 0
    starts_at = np.flatnonzero(even)
    starts_at = starts_at[starts_at + 1 < len(rows)]
    starts_at = starts_at[rows[starts_at + 1] == rows[starts_at]]
    span_rows = rows[starts_at]
    first_col = np.floor(x[starts_at] + 0.5).astype(np.int64)
    last_col = np.floor(x[starts_at + 1] - 0.5).astype(np.int64)
    if not wrap:
        first_col = np.maximum(first_col, 0)
        last_col = np.minimum(last_col, width - 1)
    length = last_col - first_col + 1
    keep = length > 0
    span_rows, first_col, length = span_rows[keep], first_col[keep], length[keep]
    length = np.minimum(length, width)
    begin = np.mod(first_col, width) if wrap else first_col
    end = begin + length
    diff = np.zeros((height, width + 1), dtype=np.int32)
    np.add.at(diff, (span_rows, begin), 1)
    np.add.at(diff, (span_rows, np.minimum(end, width)), -1)
    wrapped = end > width
    np.add.at(diff, (span_rows[wrapped], 0), 1)
    np.add.at(diff, (span_rows[wrapped], end[wrapped] - width), -1)
    return np.cumsum(diff[:, :width], axis=1) > 0


def ring_mask(ring: Sequence[Sequence[float]], width: int, height: int) -> np.ndarray:
    """The cells whose centres lie inside one ring, wrapped in longitude."""
    if len(ring) < 3:
        return np.zeros((height, width), dtype=bool)
    points = closed_round_pole(_unwrap(ring))
    xs = (points[:, 0] + 180.0) / 360.0 * width
    ys = (90.0 - points[:, 1]) / 180.0 * height
    return fill(xs, ys, width, height, wrap=True)


def rings_mask(rings: Iterable[Sequence[Sequence[float]]], width: int, height: int) -> np.ndarray:
    """The cells inside rings read even-odd: a ring inside another is a hole."""
    mask = np.zeros((height, width), dtype=bool)
    for ring in rings:
        mask ^= ring_mask(ring, width, height)
    return mask


def trace(mask: np.ndarray) -> List[List[List[float]]]:
    """The edges of a set of World map cells as longitude and latitude
    rings (:func:`trace_corners`)."""
    mask = np.asarray(mask, dtype=bool)
    height, width = mask.shape
    longest = max(2, int(width * LONGEST_EDGE_SHARE))
    return [[[round(x / width * 360.0 - 180.0, 5), round(90.0 - y / height * 180.0, 5)]
             for x, y in ring] for ring in trace_corners(mask, longest)]


def trace_corners(mask: np.ndarray, longest: int) -> List[List[Tuple[int, int]]]:
    """The edges of a set of cells as rings of cell corners (x across, y
    down), on whichever grid the cells are.

    Every cell side between a cell in the set and one outside it is an edge;
    the edges are joined into closed rings, straight runs are kept as one
    edge (never longer than ``longest`` cells), and the grid's left and
    right edges are edges too, so on the World map a set across the date
    line is two rings that meet there. Read back even-odd at the same size
    the rings give exactly these cells.
    """
    mask = np.asarray(mask, dtype=bool)
    height, width = mask.shape
    if not mask.any():
        return []
    padded = np.zeros((height + 2, width + 2), dtype=bool)
    padded[1:-1, 1:-1] = mask
    inner = padded[1:-1, 1:-1]
    sides = []
    # Each cell's outline runs (c+1, r) -> (c, r) -> (c, r+1) -> (c+1, r+1)
    # -> (c+1, r); a side is kept where the neighbour across it is outside.
    for neighbour, start, stop in (
            (padded[:-2, 1:-1], (1, 0), (0, 0)),     # top: right to left
            (padded[1:-1, :-2], (0, 0), (0, 1)),     # left: down
            (padded[2:, 1:-1], (0, 1), (1, 1)),      # bottom: left to right
            (padded[1:-1, 2:], (1, 1), (1, 0))):     # right: up
        rows, cols = np.nonzero(inner & ~neighbour)
        sides.append(np.stack([cols + start[0], rows + start[1],
                               cols + stop[0], rows + stop[1]], axis=1))
    edges = np.concatenate(sides)
    stride = width + 1
    begin = edges[:, 1] * stride + edges[:, 0]
    finish = edges[:, 3] * stride + edges[:, 2]
    outgoing: Dict[int, List[int]] = {}
    for index, key in enumerate(begin.tolist()):
        outgoing.setdefault(key, []).append(index)
    used = np.zeros(len(edges), dtype=bool)
    finish_list = finish.tolist()
    rings = []
    for seed in range(len(edges)):
        if used[seed]:
            continue
        loop = []
        current = seed
        while not used[current]:
            used[current] = True
            loop.append(current)
            choices = outgoing.get(finish_list[current]) or []
            following = next((item for item in choices if not used[item]), None)
            if following is None:
                break
            current = following
        vertices = [(int(edges[index, 0]), int(edges[index, 1])) for index in loop]
        rings.append(_simplified(vertices, longest))
    return [ring for ring in rings if len(ring) >= 3]


def _simplified(vertices: List[Tuple[int, int]], longest: int) -> List[Tuple[int, int]]:
    """Corners only, with a vertex at least every ``longest`` cells."""
    count = len(vertices)
    kept = []
    for index in range(count):
        before = vertices[index - 1]
        here = vertices[index]
        after = vertices[(index + 1) % count]
        turn = (here[0] - before[0], here[1] - before[1]) != (after[0] - here[0], after[1] - here[1])
        if turn or not kept or abs(here[0] - kept[-1][0]) + abs(here[1] - kept[-1][1]) >= longest:
            kept.append(here)
    return kept


def cell_areas_km2(height: int, width: int, radius_km: float) -> np.ndarray:
    """Each row's cell area on the sphere, as a column (height, 1)."""
    edges = np.radians(90.0 - np.arange(height + 1) * 180.0 / height)
    band = np.abs(np.sin(edges[:-1]) - np.sin(edges[1:]))
    return (radius_km ** 2 * band * 2.0 * math.pi / width)[:, None]


def brush_mask(path: Sequence[Sequence[float]], radius_km: float, width: int, height: int,
               planet_km: float) -> np.ndarray:
    """The cells within ``radius_km`` of a painted path, on the sphere."""
    mask = np.zeros((height, width), dtype=bool)
    points = _unwrap(path) if len(path) > 1 else np.asarray(path, dtype=np.float64)
    if not len(points):
        return mask
    reach = float(radius_km) / float(planet_km)
    # A dab at least every half brush along the path.
    dense = [points[0]]
    for a, b in zip(points[:-1], points[1:]):
        span = math.radians(math.hypot((b[0] - a[0]) * math.cos(math.radians((a[1] + b[1]) / 2)),
                                       b[1] - a[1]))
        steps = max(1, int(math.ceil(span / max(reach / 2.0, 1e-6))))
        for step in range(1, steps + 1):
            dense.append(a + (b - a) * step / steps)
    lats = np.radians(90.0 - (np.arange(height) + 0.5) * 180.0 / height)
    lons = np.radians(-180.0 + (np.arange(width) + 0.5) * 360.0 / width)
    band = math.degrees(reach) / 180.0 * height + 1.0
    for lon, lat in dense:
        row = (90.0 - lat) / 180.0 * height
        top, bottom = max(0, int(row - band)), min(height, int(row + band) + 1)
        if top >= bottom:
            continue
        phi, lam = math.radians(lat), math.radians(lon)
        a = (np.sin((lats[top:bottom, None] - phi) / 2.0) ** 2
             + np.cos(phi) * np.cos(lats[top:bottom, None]) * np.sin((lons[None, :] - lam) / 2.0) ** 2)
        mask[top:bottom] |= 2.0 * np.arcsin(np.sqrt(np.clip(a, 0.0, 1.0))) <= reach
    return mask


# ---------------------------------------------------------------------------
# The world they are read against
# ---------------------------------------------------------------------------

class Ground:
    """The World map's grid the regions are rasterised against: its land
    and its generated natural regions, cells in equal steps of latitude and
    longitude that wrap round the date line."""

    #: A region on this grid may run on round the world.
    bounded = False

    def __init__(self, land: np.ndarray, natural: np.ndarray, radius_km: float):
        self.land = np.asarray(land, dtype=bool)
        self.natural = np.asarray(natural, dtype=np.int32)
        self.height, self.width = self.land.shape
        self.radius_km = float(radius_km)

    def mask(self, rings) -> np.ndarray:
        return rings_mask(rings, self.width, self.height)

    def trace(self, mask: np.ndarray) -> List[List[List[float]]]:
        return trace(mask)

    def brush(self, path: Sequence[Sequence[float]], radius_km: float) -> np.ndarray:
        return brush_mask(path, radius_km, self.width, self.height, self.radius_km)

    def areas(self) -> np.ndarray:
        """Each cell's area, km², broadcast to the grid."""
        return np.broadcast_to(cell_areas_km2(self.height, self.width, self.radius_km),
                               (self.height, self.width))

    def centres(self, rows: np.ndarray, cols: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
        """Latitude and longitude (degrees) of cells' centres."""
        return (90.0 - (np.asarray(rows) + 0.5) * 180.0 / self.height,
                -180.0 + (np.asarray(cols) + 0.5) * 360.0 / self.width)


class FrameGround:
    """A continent's, region's or disc's own map the regions are rasterised
    against: the cells of an equal-area plane (``frames.LAEAFrame``: a
    disc's is centred on its hub), its land and its natural regions.

    A ring is read on the plane: its points, closer together than a cell
    wherever its edges run long, are carried onto the plane and filled
    there, so a shape drawn on this map comes back as drawn, and one drawn
    on the World map is bent as the plane bends it. Cells painted here are
    traced round on the plane and their corners read back to degrees. A
    brush reaches its radius on the plane, which on a disc is the disc's
    own distance.
    """

    #: A region on a frame may reach past it.
    bounded = True
    #: Traced edges are kept short, so a ring read back as straight runs of
    #: latitude and longitude still follows the plane's straight edges.
    LONGEST_CELLS = 4

    def __init__(self, frame, land: np.ndarray, natural: np.ndarray):
        self.frame = frame
        self.land = np.asarray(land, dtype=bool)
        self.natural = np.asarray(natural, dtype=np.int32)
        self.height, self.width = self.land.shape
        self.radius_km = float(frame.radius_km)
        self.cell_km = float(frame.cell_km)

    def _cells(self, ring: Sequence[Sequence[float]]) -> Tuple[np.ndarray, np.ndarray]:
        """A ring's points in this grid's cell units, densified."""
        points = closed_round_pole(_unwrap(ring)) if len(ring) >= 3 else np.asarray(ring, float)
        step = math.degrees(self.cell_km / self.radius_km)
        points = densified(points, step)
        x, y = self.frame.forward_km(points[:, 1], points[:, 0])
        xs = (np.asarray(x) - self.frame.x_min_km) / self.cell_km
        ys = (self.frame.y_max_km - np.asarray(y)) / self.cell_km
        finite = np.isfinite(xs) & np.isfinite(ys)
        return xs[finite], ys[finite]

    def mask(self, rings) -> np.ndarray:
        mask = np.zeros((self.height, self.width), dtype=bool)
        for ring in rings:
            if len(ring) >= 3:
                xs, ys = self._cells(ring)
                mask ^= fill(xs, ys, self.width, self.height, wrap=False)
        return mask

    def trace(self, mask: np.ndarray) -> List[List[List[float]]]:
        out = []
        for ring in trace_corners(mask, self.LONGEST_CELLS):
            corners = np.asarray(ring, dtype=np.float64)
            lat, lon = self.frame.inverse_km(self.frame.x_min_km + corners[:, 0] * self.cell_km,
                                             self.frame.y_max_km - corners[:, 1] * self.cell_km)
            lat, lon = np.asarray(lat), np.asarray(lon)
            if not (np.isfinite(lat).all() and np.isfinite(lon).all()):
                continue
            out.append([[round(float(a), 5), round(float(b), 5)] for a, b in zip(lon, lat)])
        return [ring for ring in out if len(ring) >= 3]

    def brush(self, path: Sequence[Sequence[float]], radius_km: float) -> np.ndarray:
        mask = np.zeros((self.height, self.width), dtype=bool)
        points = np.asarray(path, dtype=np.float64)
        if not len(points):
            return mask
        x, y = self.frame.forward_km(points[:, 1], points[:, 0])
        xs = (np.asarray(x) - self.frame.x_min_km) / self.cell_km
        ys = (self.frame.y_max_km - np.asarray(y)) / self.cell_km
        finite = np.isfinite(xs) & np.isfinite(ys)
        xs, ys = xs[finite], ys[finite]
        if not len(xs):
            return mask
        return _dabbed(mask, xs, ys, float(radius_km) / self.cell_km)

    def areas(self) -> np.ndarray:
        """Each cell's area, km²: the plane is equal-area."""
        return np.broadcast_to(np.float64(self.cell_km * self.cell_km), (self.height, self.width))

    def centres(self, rows: np.ndarray, cols: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
        lat, lon = self.frame.inverse_km(
            self.frame.x_min_km + (np.asarray(cols) + 0.5) * self.cell_km,
            self.frame.y_max_km - (np.asarray(rows) + 0.5) * self.cell_km)
        return np.asarray(lat), np.asarray(lon)


def _dabbed(mask: np.ndarray, xs: np.ndarray, ys: np.ndarray, reach: float) -> np.ndarray:
    """``mask`` with every cell within ``reach`` cells of the path through
    (``xs``, ``ys``), in cell units on a plane, set: a dab at least every
    half brush along the path."""
    height, width = mask.shape
    dabs_x, dabs_y = [xs[:1]], [ys[:1]]
    for x0, y0, x1, y1 in zip(xs[:-1], ys[:-1], xs[1:], ys[1:]):
        steps = max(1, int(math.ceil(math.hypot(x1 - x0, y1 - y0) / max(reach / 2.0, 0.5))))
        share = np.arange(1, steps + 1) / steps
        dabs_x.append(x0 + (x1 - x0) * share)
        dabs_y.append(y0 + (y1 - y0) * share)
    for cx, cy in zip(np.concatenate(dabs_x), np.concatenate(dabs_y)):
        r0, r1 = max(0, int(cy - reach - 1)), min(height, int(cy + reach + 2))
        c0, c1 = max(0, int(cx - reach - 1)), min(width, int(cx + reach + 2))
        if r0 >= r1 or c0 >= c1:
            continue
        rows = np.arange(r0, r1)[:, None] + 0.5
        cols = np.arange(c0, c1)[None, :] + 0.5
        mask[r0:r1, c0:c1] |= (rows - cy) ** 2 + (cols - cx) ** 2 <= reach * reach
    return mask


class SheetGround(Ground):
    """A flat world's World map (world/planar_grid.py): the frame degrees'
    cells are its sheet's square cells, so a ring fills as on a globe's
    map, but every cell is the same size and a brush reaches its radius
    straight across the sheet. A region may run off its edge only on a
    torus."""

    def __init__(self, land: np.ndarray, natural: np.ndarray, sheet):
        super().__init__(land, natural, math.sqrt(sheet.width_km * sheet.height_km / (4.0 * math.pi)))
        self.sheet = sheet
        self.bounded = not sheet.wraps
        self.cell_km = sheet.dx_km(self.width)

    def brush(self, path: Sequence[Sequence[float]], radius_km: float) -> np.ndarray:
        mask = np.zeros((self.height, self.width), dtype=bool)
        points = np.asarray(path, dtype=np.float64).reshape(-1, 2)
        if not len(points):
            return mask
        xs = (points[:, 0] + 180.0) / 360.0 * self.width
        ys = (90.0 - points[:, 1]) / 180.0 * self.height
        finite = np.isfinite(xs) & np.isfinite(ys)
        if not finite.any():
            return mask
        return _dabbed(mask, xs[finite], ys[finite], float(radius_km) / self.cell_km)

    def areas(self) -> np.ndarray:
        return np.broadcast_to(np.float64(self.sheet.cell_km2(self.height, self.width)),
                               (self.height, self.width))


def densified(points: np.ndarray, step_deg: float, limit: int = 2_000_000) -> np.ndarray:
    """A closed ring's (or a path's) points with more between them wherever
    two are further apart than ``step_deg`` degrees, so each straight run of
    latitude and longitude is carried onto a plane as a curve; never more
    than ``limit`` points, the step growing to keep under it."""
    points = np.asarray(points, dtype=np.float64)
    if len(points) < 2:
        return points
    following = np.roll(points, -1, axis=0)
    span = np.abs(following - points).max(axis=1)
    step = max(float(step_deg), float(span.sum()) / limit, 1e-6)
    counts = np.maximum(1, np.ceil(span / step).astype(np.int64))
    start = np.repeat(points, counts, axis=0)
    end = np.repeat(following, counts, axis=0)
    share = (np.arange(int(counts.sum())) - np.repeat(np.cumsum(counts) - counts, counts)) \
        / np.repeat(counts, counts)
    return start + (end - start) * share[:, None]


def shape_mask(row: Mapping[str, Any], rasterise) -> np.ndarray:
    """An own region's cells, its parts and their changes replayed through
    ``rasterise`` (rings -> cells) on one grid."""
    mask = None
    for part in row["parts"]:
        cells = rasterise(part["rings"])
        for edit in part.get("edits") or ():
            cut = rasterise(edit["rings"])
            if edit["op"] == "add":
                cells = cells | cut
            elif edit["op"] == "remove":
                cells = cells & ~cut
            else:
                cells = cells & cut
        mask = cells if mask is None else mask | cells
    return mask


def region_mask(row: Mapping[str, Any], width: int, height: int) -> np.ndarray:
    """An own region's cells on a World map grid of ``width`` by ``height``."""
    return shape_mask(row, lambda rings: rings_mask(rings, width, height))


def read_ground(world_dir: str) -> Ground:
    data_path = os.path.join(world_dir, "world_data.npz")
    if not os.path.isfile(data_path):
        raise FileNotFoundError("This world has no saved map")
    with np.load(data_path, allow_pickle=False) as saved:
        land = np.asarray(saved["land"], dtype=bool) if "land" in saved.files \
            else np.asarray(saved["elevation"]) > 0
        natural = (np.asarray(saved["physiographic_region"], dtype=np.int32)
                   if "physiographic_region" in saved.files else np.full(land.shape, -1, np.int32))
    config = read_json(os.path.join(world_dir, "world_config.json"), {}) or {}
    from .planar_grid import sheet_of
    sheet = sheet_of(config)
    if sheet is not None:
        return SheetGround(land, natural, sheet)
    return Ground(land, natural, float(config.get("radius_km") or 6371.0))


def _number(region_id: str) -> int:
    return int(_NATURAL_ID.fullmatch(region_id).group(1))


def natural_id(value: int) -> str:
    return f"phys_{int(value):04d}"


def apply_natural_edits(natural: np.ndarray, land: np.ndarray,
                        edits: Sequence[Mapping[str, Any]],
                        known: Optional[Iterable[str]] = None,
                        rasterise=None) -> np.ndarray:
    """The generated natural-region map with the author's edits replayed,
    their rings read on the World map's grid or through ``rasterise``
    (rings -> cells) on another map's.

    An edit for a region this world does not have (``known``) is skipped:
    it waits, reported, rather than landing on another region's number.
    """
    out = np.array(natural, dtype=np.int32, copy=True)
    land = np.asarray(land, dtype=bool)
    height, width = out.shape
    if rasterise is None:
        def rasterise(rings):
            return rings_mask(rings, width, height)
    have = None if known is None else set(known)
    for edit in edits:
        region = edit["region"]
        if have is not None and region not in have:
            continue
        value = _number(region)
        if edit["op"] == "add":
            out[rasterise(edit["rings"]) & land] = value
        elif edit["op"] == "remove":
            out[rasterise(edit["rings"]) & (out == value)] = -1
        elif edit["op"] == "merge":
            if have is not None and edit["into"] not in have:
                continue
            out[out == value] = _number(edit["into"])
        elif edit["op"] == "hide":
            out[out == value] = -1
    return out


# ---------------------------------------------------------------------------
# Read once per saved state
# ---------------------------------------------------------------------------

_LOCK = threading.Lock()
_HELD: "OrderedDict[Tuple[str, Any], Dict[str, Any]]" = OrderedDict()
_HOLD = 3


def _stamp(world_dir: str) -> Tuple[Any, ...]:
    out = []
    for name in (FILE, "world_data.npz", "physiography.json"):
        try:
            info = os.stat(os.path.join(world_dir, name))
            out.append((name, info.st_mtime_ns, info.st_size))
        except OSError:
            out.append((name, None, None))
    return tuple(out)


def _report_regions(world_dir: str) -> List[Dict[str, Any]]:
    report = read_json(os.path.join(world_dir, "physiography.json"), {}) or {}
    rows = report.get("regions") if isinstance(report, dict) else None
    return [row for row in rows or [] if isinstance(row, dict) and isinstance(row.get("id"), str)
            and _NATURAL_ID.fullmatch(row["id"])]


def state(world_dir: str) -> Dict[str, Any]:
    """The document, the ground, the natural map as edited and each own
    region's cells, read once per saved state of the three files."""
    key = (os.path.realpath(world_dir), _stamp(world_dir))
    with _LOCK:
        if key in _HELD:
            _HELD.move_to_end(key)
            return _HELD[key]
    document = load(world_dir)
    ground = read_ground(world_dir)
    report = _report_regions(world_dir)
    known = {row["id"] for row in report} | {natural_id(value) for value in np.unique(ground.natural)
                                             if value >= 0}
    held = read_on(ground, document, known)
    held["report"] = report
    with _LOCK:
        _HELD[key] = held
        while len(_HELD) > _HOLD:
            _HELD.popitem(last=False)
    return held


def read_on(ground, document: Mapping[str, Any], known: Iterable[str]) -> Dict[str, Any]:
    """The regions read on one grid: the natural regions as edited and each
    own region's cells."""
    known = set(known)
    natural = apply_natural_edits(ground.natural, ground.land, document["natural"], known,
                                  rasterise=ground.mask)
    masks = {row["id"]: shape_mask(row, ground.mask) for row in document["regions"]}
    return {"document": document, "ground": ground, "natural": natural, "masks": masks,
            "known": known}


def natural_map(world_dir: str) -> np.ndarray:
    """The natural regions as the author edited them (-1 where none)."""
    return state(world_dir)["natural"]


def own_masks(world_dir: str) -> Dict[str, np.ndarray]:
    return state(world_dir)["masks"]


def own_regions(world_dir: str) -> List[Dict[str, Any]]:
    """The author's regions, without their rings, with their extent.

    A region world's are measured on its home map, whose cells are far
    finer than its host planet's World map (world/own_region_maps.py
    home_measured): a region drawn there may cover no whole cell of the
    planet. Their anchors' rows and columns stay the World map grid's."""
    try:
        held = state(world_dir)
    except (OSError, ValueError, KeyError):
        return []
    rows = measured_regions(held)
    from .own_region_maps import home_measured
    home = home_measured(world_dir, (held["ground"].height, held["ground"].width))
    return [home.get(row["id"]) or row for row in rows] if home else rows


def measured_regions(held: Mapping[str, Any]) -> List[Dict[str, Any]]:
    """Each own region of a read (:func:`read_on`), measured on its grid."""
    ground = held["ground"]
    out = []
    for row in held["document"]["regions"]:
        mask = held["masks"].get(row["id"])
        if mask is None or not mask.any():
            out.append({**_public(row), "area_km2": 0.0, "land_share": 0.0, "centroid": None})
            continue
        out.append({**_public(row), **extent(mask, ground)})
    return out


def _public(row: Mapping[str, Any]) -> Dict[str, Any]:
    return {key: value for key, value in row.items() if key != "parts"}


def extent(mask: np.ndarray, ground) -> Dict[str, Any]:
    """A set of cells' area, its land share and an anchor inside it, on the
    grid ``ground`` (:class:`Ground` or :class:`FrameGround`)."""
    weights = ground.areas()
    total = float(weights[mask].sum())
    on_land = float(weights[mask & ground.land].sum())
    rows, cols = np.nonzero(mask)
    lat_deg, lon_deg = ground.centres(rows, cols)
    lat = np.radians(lat_deg)
    lon = np.radians(lon_deg)
    w = weights[rows, cols]
    vector = np.array([np.sum(w * np.cos(lat) * np.cos(lon)), np.sum(w * np.cos(lat) * np.sin(lon)),
                       np.sum(w * np.sin(lat))])
    norm = float(np.linalg.norm(vector))
    if norm > 0:
        vector /= norm
        centre = (math.degrees(math.asin(max(-1.0, min(1.0, vector[2])))),
                  math.degrees(math.atan2(vector[1], vector[0])))
    else:
        centre = (float(np.degrees(lat[0])), float(np.degrees(lon[0])))
    # The cell of the region nearest its centre, so a crescent's anchor is
    # on its own ground.
    clat, clon = math.radians(centre[0]), math.radians(centre[1])
    near = np.argmax(np.sin(lat) * math.sin(clat) + np.cos(lat) * math.cos(clat) * np.cos(lon - clon))
    return {"area_km2": round(total, 1), "land_share": round(on_land / total, 4) if total else 0.0,
            "centroid": {"latitude_deg": round(centre[0], 4), "longitude_deg": round(centre[1], 4)},
            "anchor": {"row": int(rows[near]), "col": int(cols[near]),
                       "latitude_deg": round(float(np.degrees(lat[near])), 4),
                       "longitude_deg": round(float(np.degrees(lon[near])), 4)}}


def effective_natural_regions(world_dir: str) -> List[Dict[str, Any]]:
    """The physiography report's regions as edited: a hidden or merged region
    is gone, an edited one carries its new area and centre and ``edited``.
    Unedited regions are the report's own rows."""
    rows = _report_regions(world_dir)
    try:
        held = state(world_dir)
    except (OSError, ValueError, KeyError):
        return rows
    edits = held["document"]["natural"]
    if not edits:
        return rows
    touched = {edit["region"] for edit in edits} | {edit["into"] for edit in edits if edit.get("into")}
    ground = held["ground"]
    natural = held["natural"]
    out = []
    for row in rows:
        if row["id"] not in touched:
            out.append(row)
            continue
        mask = natural == _number(row["id"])
        if not mask.any():
            continue
        measured = extent(mask, ground)
        out.append({**row, "area_km2": measured["area_km2"], "centroid": measured["centroid"],
                    "anchor": measured["anchor"], "edited": True})
    return out


def natural_status(world_dir: str) -> Dict[str, Dict[str, Any]]:
    """What the author did to each natural region: edited, hidden, merged."""
    out: Dict[str, Dict[str, Any]] = {}
    for edit in load(world_dir)["natural"]:
        row = out.setdefault(edit["region"], {})
        if edit["op"] in ("add", "remove"):
            row["edited"] = True
        elif edit["op"] == "hide":
            row["hidden"] = True
        elif edit["op"] == "merge":
            row["merged_into"] = edit["into"]
        if edit.get("into"):
            out.setdefault(edit["into"], {})["edited"] = True
    return out


# ---------------------------------------------------------------------------
# Changing them
# ---------------------------------------------------------------------------

def _shape_mask(ground, shape: Any) -> Tuple[np.ndarray, List[List[List[float]]]]:
    """The cells a drawn shape covers on the grid it was drawn on, and the
    rings it is kept as: a lasso's or a polygon's own outline, a brush
    stroke's cells traced round.

    A shape is ``{"ring": [[lon, lat], ...]}`` (a lasso or a polygon) or
    ``{"path": [...], "radius_km": r}`` (a brush stroke).
    """
    if not isinstance(shape, Mapping):
        raise ValueError(Text("Draw a shape on the map first."))
    if shape.get("ring") is not None:
        ring = clean_ring(shape.get("ring"), limit=MAX_DRAWN_POINTS)
        if ring is None:
            raise ValueError(Text("A drawn outline needs at least three points."))
        return ground.mask([ring]), [ring]
    raw = shape.get("path")
    path = [point for point in map(_point, raw if isinstance(raw, list) else [])
            if point is not None][:MAX_DRAWN_POINTS]
    if not path:
        raise ValueError(Text("Draw a shape on the map first."))
    try:
        radius = float(shape.get("radius_km"))
    except (TypeError, ValueError):
        radius = float("nan")
    if not (math.isfinite(radius) and MIN_BRUSH_KM <= radius <= MAX_BRUSH_KM):
        raise ValueError(Text("A brush is {low} to {high} km across.",
                              low=MIN_BRUSH_KM, high=int(MAX_BRUSH_KM)))
    mask = ground.brush(path, radius)
    return mask, ground.trace(mask)


def _find(document: Mapping[str, Any], region_id: Any) -> Dict[str, Any]:
    row = next((row for row in document["regions"] if row["id"] == region_id), None)
    if row is None:
        raise KeyError(Text("That region is no longer in this world."))
    return row


def _name(value: Any) -> str:
    name = _text(value, MAX_NAME)
    if not name:
        raise ValueError(Text("Give the region a name."))
    return name


def _biome_choice(value: Any) -> str:
    from .biome_author import paintable_key
    biome = str(value or "")
    if not paintable_key(biome):
        raise ValueError(Text("Choose a biome for this region."))
    return biome


def _kind(value: Any, default: str = "cultural") -> str:
    if value in (None, ""):
        return default
    if value not in KINDS:
        raise ValueError(Text("A region is cultural, political, historical, informal or other."))
    return value


def _colour(value: Any) -> Optional[str]:
    if value in (None, ""):
        return None
    if not isinstance(value, str) or not _COLOUR.fullmatch(value):
        raise ValueError(Text("A colour is written #rrggbb."))
    return value.lower()


def _new_id(document: Dict[str, Any]) -> str:
    number = int(document.get("next") or 1)
    document["next"] = number + 1
    return f"own_{number:04d}"


def _require_cells(mask: np.ndarray) -> None:
    if not mask.any():
        raise ValueError(Text("The shape covers no cell of the map. Draw it larger."))


def _natural(held: Mapping[str, Any], region_id: Any) -> str:
    if not isinstance(region_id, str) or not _NATURAL_ID.fullmatch(region_id) \
            or region_id not in held["known"]:
        raise KeyError(Text("That natural region is no longer in this world."))
    return region_id


def change(world_dir: str, body: Mapping[str, Any]) -> Dict[str, Any]:
    """One change from the Regions panel, saved, and the listing after it.

    ``body`` names the ``revision`` it read and an ``action``:

    * ``create`` -- ``name``, ``kind``, ``colour``, ``shape``: a new region;
    * ``update`` -- ``id`` and any of ``name``, ``kind``, ``colour``,
      ``notes``, ``description``, ``plate``;
    * ``paint`` -- ``id`` (own or natural), ``mode`` add or remove, ``shape``;
    * ``delete`` -- ``id`` of an own region;
    * ``merge`` -- ``id`` into ``into``, both own or both natural;
    * ``split`` -- ``id`` (own or natural), ``shape``, ``name``: the part
      inside the shape becomes a region of its own;
    * ``hide`` / ``show`` / ``reset`` -- ``id`` of a natural region; reset
      takes back every edit made to it;
    * ``forget`` -- drop the edits waiting for regions the world no longer has.

    A ``map`` (world/own_region_maps.py ``parse_map``: a continent's, a
    region's or a disc's own map) says which map the shape was drawn on:
    the shape is read on that map's cells, and a split is measured there.
    The regions saved are the world's, in degrees, whichever map drew them.
    """
    from .document_lock import document_lock

    action = body.get("action") if isinstance(body, Mapping) else None
    with document_lock(world_dir):
        held = state(world_dir)
        document = json.loads(json.dumps(held["document"]))
        expected = body.get("revision")
        if expected is not None and expected != document["revision"]:
            raise RegionConflict(Text("Your regions changed in another window. They have been read again."))
        on = held
        if body.get("map"):
            from .own_region_maps import read_map
            on = read_map(world_dir, body.get("map"))
        ground = on["ground"]
        region_id = body.get("id")
        message = None
        renamed = False
        if action == "create":
            mask, rings = _shape_mask(ground, body.get("shape"))
            _require_cells(mask)
            if len(document["regions"]) >= MAX_REGIONS:
                raise ValueError(Text("A world holds at most {count} regions of your own.", count=MAX_REGIONS))
            row = {"id": _new_id(document), "name": _name(body.get("name")),
                   "kind": _kind(body.get("kind")), "parts": [{"rings": rings}]}
            if row["kind"] == "biome":
                row["biome"] = _biome_choice(body.get("biome"))
            colour = _colour(body.get("colour")) or COLOURS[(len(document["regions"])) % len(COLOURS)]
            row["colour"] = colour
            if "description" in body:
                description = _text(body.get("description"), MAX_NOTES)
                if description:
                    row["description"] = description
            document["regions"].append(row)
            message = Text("Added {name}.", name=row["name"])
            region_id = row["id"]
        elif action == "update":
            row = _find(document, region_id)
            if "name" in body:
                name = _name(body.get("name"))
                renamed = row["name"] != name
                row["name"] = name
            if "kind" in body:
                row["kind"] = _kind(body.get("kind"), row["kind"])
            if row.get("kind") == "biome" and ("biome" in body or "kind" in body):
                row["biome"] = _biome_choice(body.get("biome", row.get("biome")))
            elif row.get("kind") != "biome":
                row.pop("biome", None)
            if "colour" in body:
                colour = _colour(body.get("colour"))
                if colour:
                    row["colour"] = colour
                else:
                    row.pop("colour", None)
            if "notes" in body:
                notes = _text(body.get("notes"), MAX_NOTES)
                if notes:
                    row["notes"] = notes
                else:
                    row.pop("notes", None)
            if "description" in body:
                description = _text(body.get("description"), MAX_NOTES)
                if description:
                    row["description"] = description
                else:
                    row.pop("description", None)
            if "plate" in body:
                if body.get("plate") is True:
                    row["plate"] = True
                else:
                    row.pop("plate", None)
            message = Text("Saved {name}.", name=row["name"])
        elif action == "paint":
            mode = body.get("mode")
            if mode not in ("add", "remove"):
                raise ValueError(Text("Paint adds ground or takes it away."))
            mask, rings = _shape_mask(ground, body.get("shape"))
            _require_cells(mask)
            if isinstance(region_id, str) and _OWN_ID.fullmatch(region_id):
                row = _find(document, region_id)
                if mode == "add":
                    row["parts"][-1].setdefault("edits", []).append({"op": "add", "rings": rings})
                else:
                    for part in row["parts"]:
                        part.setdefault("edits", []).append({"op": "remove", "rings": rings})
                    if not _has_ground(row, on, held):
                        raise ValueError(Text("That would take away all of {name}. Delete it instead.",
                                              name=row["name"]))
                _compact(row, on, held)
                message = Text("Changed {name}.", name=row["name"])
            else:
                natural = _natural(held, region_id)
                if len(document["natural"]) >= MAX_EDITS:
                    raise ValueError(Text("The natural regions hold at most {count} edits.", count=MAX_EDITS))
                document["natural"].append({"op": mode, "region": natural, "rings": rings})
                message = Text("Changed a natural region.")
        elif action == "delete":
            row = _find(document, region_id)
            document["regions"].remove(row)
            message = Text("Deleted {name}.", name=row["name"])
            region_id = None
        elif action == "merge":
            into = body.get("into")
            if region_id == into:
                raise ValueError(Text("Choose two different regions to merge."))
            if isinstance(region_id, str) and _OWN_ID.fullmatch(region_id):
                row, target = _find(document, region_id), _find(document, into)
                # Both regions' parts, each as it was drawn and changed.
                target["parts"].extend(row["parts"])
                document["regions"].remove(row)
                _compact(target, on, held)
                message = Text("{name} merged into {into}.", name=row["name"], into=target["name"])
                region_id = into
            else:
                natural, target = _natural(held, region_id), _natural(held, into)
                document["natural"].append({"op": "merge", "region": natural, "into": target})
                message = Text("Merged two natural regions.")
                region_id = target
        elif action == "split":
            mask, rings = _shape_mask(ground, body.get("shape"))
            name = _name(body.get("name"))
            if isinstance(region_id, str) and _OWN_ID.fullmatch(region_id):
                row = _find(document, region_id)
                current = on["masks"][region_id]
                if not (current & mask).any() or not (current & ~mask).any() and on is held:
                    raise ValueError(Text("Draw across {name} so that some of it is on each side.", name=row["name"]))
                # The cut kept from every part is the new region, and taken
                # from every part what is left: the two meet exactly on the
                # cut, at every map's detail.
                cut = [{**json.loads(json.dumps(part)),
                        "edits": [*(part.get("edits") or []), {"op": "keep", "rings": rings}]}
                       for part in row["parts"]]
                for part in row["parts"]:
                    part.setdefault("edits", []).append({"op": "remove", "rings": rings})
                if not _has_ground(row, on, held):
                    raise ValueError(Text("Draw across {name} so that some of it is on each side.", name=row["name"]))
                _compact(row, on, held)
                new_row = {"id": _new_id(document), "name": name, "kind": row["kind"], "parts": cut,
                           **({"colour": row["colour"]} if row.get("colour") else {})}
                _compact(new_row, on, held)
                document["regions"].append(new_row)
            else:
                natural = _natural(held, region_id)
                current = on["natural"] == _number(natural)
                part, rest = current & mask, current & ~mask
                if not part.any() or not rest.any() and on is held:
                    raise ValueError(Text("Draw across the region so that some of it is on each side."))
                rings = ground.trace(part)
                document["natural"].append({"op": "remove", "region": natural, "rings": rings})
                document["regions"].append({"id": _new_id(document), "name": name, "kind": "natural",
                                            "parts": [{"rings": rings}], "from": natural,
                                            "colour": COLOURS[len(document["regions"]) % len(COLOURS)]})
            message = Text("Split off {name}.", name=name)
            region_id = document["regions"][-1]["id"]
        elif action in ("hide", "show", "reset"):
            natural = region_id if action != "hide" else _natural(held, region_id)
            if not isinstance(natural, str) or not _NATURAL_ID.fullmatch(natural):
                raise KeyError(Text("That natural region is no longer in this world."))
            if action == "hide":
                document["natural"].append({"op": "hide", "region": natural})
                message = Text("Hidden. It is no longer named on the map or in the gazetteer.")
            elif action == "show":
                document["natural"] = [edit for edit in document["natural"]
                                       if not (edit["op"] == "hide" and edit["region"] == natural)]
                message = Text("Shown again.")
            else:
                document["natural"] = [edit for edit in document["natural"]
                                       if edit["region"] != natural and edit.get("into") != natural]
                message = Text("Put back as the world made it.")
        elif action == "forget":
            document["natural"] = [edit for edit in document["natural"]
                                   if edit["region"] in held["known"]
                                   and (not edit.get("into") or edit["into"] in held["known"])]
            message = Text("Dropped the edits whose regions are gone.")
        else:
            raise ValueError(Text("Unknown change to the regions."))
        document = clean(document)
        _write(world_dir, document)
        if renamed and os.path.isfile(os.path.join(world_dir, "atlas-provenance.json")):
            from .atlas_freshness import pending_label_refresh
            from .manifest import update_manifest
            update_manifest(world_dir, {"health": pending_label_refresh()})
    _invalidate(world_dir)
    listing = listing_for(world_dir, body.get("map") if on is not held else None)
    listing["message"] = message
    listing["selected"] = region_id
    return listing


def _has_ground(row: Mapping[str, Any], on: Mapping[str, Any], held: Mapping[str, Any]) -> bool:
    """Whether a changed own region still holds ground: on the map it was
    changed on, or, from a continent's or a disc's own map, anywhere on the
    World map past it."""
    if shape_mask(row, on["ground"].mask).any():
        return True
    return on is not held and bool(shape_mask(row, held["ground"].mask).any())


def _compact(row: Dict[str, Any], on: Mapping[str, Any], held: Mapping[str, Any]) -> None:
    """A region past :data:`MAX_REGION_EDITS` changes, or holding too many
    points, traced into one outline: on the map it is being changed on when
    it lies wholly inside it, else on the World map."""
    if part_edits(row["parts"]) <= MAX_REGION_EDITS and part_points(row["parts"]) <= MAX_POINTS:
        return
    ground = on["ground"]
    mask = shape_mask(row, ground.mask)
    if ground.bounded and (mask[0].any() or mask[-1].any() or mask[:, 0].any() or mask[:, -1].any()):
        ground = held["ground"]
        mask = shape_mask(row, ground.mask)
    rings = ground.trace(mask)
    if rings:
        row["parts"] = [{"rings": rings}]


def _invalidate(world_dir: str) -> None:
    """Everything that reads the regions is read again: the search index."""
    try:
        from .manager import invalidate_search_index
        invalidate_search_index(os.path.dirname(os.path.abspath(world_dir)))
    except Exception:  # noqa: BLE001 -- a stale search is never worth a failed save
        pass


# ---------------------------------------------------------------------------
# What the panel, the map and the exports read
# ---------------------------------------------------------------------------

def listing_for(world_dir: str, map_ref: Any = None) -> Dict[str, Any]:
    """The Regions panel's list: the author's regions and the natural ones,
    with what was done to each, and the edits waiting for a lost region.

    On a continent's, a region's or a disc's own map (``map_ref``,
    world/own_region_maps.py) each region is measured on that map's cells,
    a region with no ground there is marked ``elsewhere`` with its World
    map measure, and only the natural regions the map holds are listed."""
    held = state(world_dir)
    document = held["document"]
    on = held
    if map_ref:
        from .own_region_maps import read_map
        on = read_map(world_dir, map_ref)
    status = natural_status(world_dir)
    try:
        from .lore_override import GENERATED_REGION_NAME
    except ImportError:  # pragma: no cover
        GENERATED_REGION_NAME = "generated_name"
    effective = {row["id"]: row for row in effective_natural_regions(world_dir)}
    present = None
    measured_here: Dict[str, Dict[str, Any]] = {}
    if on is not held:
        values = np.unique(np.concatenate([on["ground"].natural.ravel(), on["natural"].ravel()]))
        present = {natural_id(value) for value in values if value >= 0}
        for value in np.unique(on["natural"]):
            if value >= 0:
                measured_here[natural_id(value)] = extent(on["natural"] == value, on["ground"])
    natural = []
    for row in held["report"]:
        if present is not None and row["id"] not in present:
            continue
        current = measured_here.get(row["id"]) if present is not None else effective.get(row["id"])
        if present is not None and current is None:
            # Hidden or merged away on this map: its own measure stands.
            current = effective.get(row["id"]) or row
        entry = {"id": row["id"], "name": row.get("name") or row.get("label") or row["id"],
                 "label": row.get("label") or "", "area_km2": float((current or row).get("area_km2") or 0.0),
                 "centroid": (current or row).get("centroid")}
        if (current or {}).get("anchor"):
            entry["anchor"] = current["anchor"]
        if row.get(GENERATED_REGION_NAME):
            entry["generated_name"] = row[GENERATED_REGION_NAME]
        entry.update(status.get(row["id"], {}))
        natural.append(entry)
    natural.sort(key=lambda row: (-row["area_km2"], row["id"]))
    stale = [edit for edit in document["natural"]
             if edit["region"] not in held["known"] or (edit.get("into") and edit["into"] not in held["known"])]
    regions = own_regions(world_dir)
    if on is not held:
        here = {row["id"]: row for row in measured_regions(on)}
        regions = [here[row["id"]] if here.get(row["id"], {}).get("area_km2")
                   else {**row, "elsewhere": True} for row in regions]
    ground = on["ground"]
    out = {
        "revision": document["revision"],
        "regions": regions,
        "natural": natural,
        "kinds": [{"id": kind, "label": Text(KIND_LABELS[kind])} for kind in KINDS],
        "waiting": len(stale),
        "brush_km": {"min": MIN_BRUSH_KM, "max": MAX_BRUSH_KM},
        "width": ground.width, "height": ground.height, "radius_km": ground.radius_km,
    }
    if on is not held:
        out["map"] = on["ref"]
    return out


def field_payload(world_dir: str, map_ref: Any = None) -> bytes:
    """The natural regions as edited, the land and each own region's cells,
    packed for the Regions panel's map tint, on the World map's grid or on
    a continent's, region's or disc's own map (``map_ref``), whose plane the
    header's ``frame`` gives.

    ``CVRF``, a little-endian header length, the JSON header, the natural
    map (int16), the land (uint8) and one packed bit mask per own region in
    the header's ``regions`` order."""
    held = state(world_dir)
    on = held
    if map_ref:
        from .own_region_maps import read_map
        on = read_map(world_dir, map_ref)
    ground = on["ground"]
    order = [row["id"] for row in held["document"]["regions"]]
    header = {
        "version": VERSION, "width": ground.width, "height": ground.height,
        "radius_km": ground.radius_km, "revision": held["document"]["revision"],
        "regions": order,
    }
    if on is not held:
        frame = ground.frame
        header["frame"] = {"lat0": frame.lat0, "lon0": frame.lon0, "radius_km": frame.radius_km,
                           "cell_km": frame.cell_km, "width": frame.w, "height": frame.h,
                           "x_min_km": frame.x_min_km, "y_max_km": frame.y_max_km}
        header["map"] = on["ref"]
    header = json.dumps(header, separators=(",", ":")).encode("utf-8")
    parts = [FIELD_MAGIC, struct.pack("<I", len(header)), header,
             np.ascontiguousarray(on["natural"].astype("<i2")).tobytes(),
             np.ascontiguousarray(ground.land.astype(np.uint8)).tobytes()]
    for region_id in order:
        parts.append(np.packbits(on["masks"][region_id].reshape(-1)).tobytes())
    return b"".join(parts)


def polygons(rings: Sequence[Sequence[Sequence[float]]]) -> List[List[List[List[float]]]]:
    """Rings read even-odd as GeoJSON polygons: each outer ring with the
    holes inside it, outer rings anticlockwise and holes clockwise."""
    def area(ring):
        points = _unwrap(ring)
        x, y = points[:, 0], points[:, 1]
        return 0.5 * float(np.sum(x * np.roll(y, -1) - np.roll(x, -1) * y))

    def inside(point, ring):
        points = _unwrap(ring)
        lon = point[0]
        while lon < points[:, 0].min() - 1e-9:
            lon += 360.0
        while lon > points[:, 0].max() + 1e-9:
            lon -= 360.0
        result = False
        for (x1, y1), (x2, y2) in zip(points, np.roll(points, -1, axis=0)):
            if (y1 > point[1]) != (y2 > point[1]) and lon < x1 + (point[1] - y1) * (x2 - x1) / (y2 - y1):
                result = not result
        return result

    rings = [list(map(list, ring)) for ring in rings if len(ring) >= 3]
    depth = [sum(1 for j, other in enumerate(rings) if j != i and inside(_probe(ring), other))
             for i, ring in enumerate(rings)]
    out = []
    for index, ring in enumerate(rings):
        if depth[index] % 2:
            continue
        shell = ring if area(ring) > 0 else ring[::-1]
        polygon = [shell + [shell[0]]]
        for other_index, other in enumerate(rings):
            if depth[other_index] == depth[index] + 1 and inside(_probe(other), ring):
                hole = other if area(other) < 0 else other[::-1]
                polygon.append(hole + [hole[0]])
        out.append(polygon)
    return out


def _probe(ring: Sequence[Sequence[float]]) -> List[float]:
    """A point just inside a ring's first edge's middle, for containment.

    A traced ring shares its corners with the rings around it, so a test on
    a corner is ambiguous; the middle of an edge nudged off it is not.
    """
    (x1, y1), (x2, y2) = ring[0], ring[1]
    return [(x1 + x2) / 2.0 + (y2 - y1) * 1e-4, (y1 + y2) / 2.0 - (x2 - x1) * 1e-4]


def geojson_features(world_dir: str) -> List[Dict[str, Any]]:
    """The author's regions as GeoJSON MultiPolygons, one layer of the
    GeoJSON and GeoPackage exports."""
    try:
        document = load(world_dir)
    except (OSError, ValueError):
        return []
    rows = {row["id"]: row for row in own_regions(world_dir)}
    try:
        ground = state(world_dir)["ground"]
    except (OSError, ValueError, KeyError):
        return []
    out = []
    for region in document["regions"]:
        measured = rows.get(region["id"]) or {}
        properties = {"id": region["id"], "name": region["name"], "type": "Author region",
                      "kind": region["kind"], "kind_label": KIND_LABELS[region["kind"]],
                      "area_km2": measured.get("area_km2"),
                      "land_share": measured.get("land_share")}
        if region.get("colour"):
            properties["colour"] = region["colour"]
        if region.get("notes"):
            properties["notes"] = region["notes"]
        if region.get("description"):
            properties["description"] = region["description"]
        out.append({"type": "Feature", "properties": properties,
                    "geometry": {"type": "MultiPolygon", "coordinates": polygons(outline(region, ground))}})
    return out


def outline(region: Mapping[str, Any], ground) -> List[List[List[float]]]:
    """An own region's rings as one outline: its own when it is one part
    never changed, else its cells on ``ground`` traced round."""
    parts = region["parts"]
    if len(parts) == 1 and not parts[0].get("edits"):
        return parts[0]["rings"]
    return ground.trace(shape_mask(region, ground.mask))


def write_vault_pages(world_dir: str) -> int:
    """Each own region's page in the Compendium's generated Lands folder,
    ``Name (own_0001).md``, so the vault and the [[links]] that name a
    region find it; a page for a region since deleted goes. Returns the
    number written."""
    from .codex import _slug
    from .gazetteer import build_gazetteer_entry
    from .windows_safe import windows_safe_name

    folder = os.path.join(world_dir, "codex", "_generated", "lands")
    try:
        regions = load(world_dir)["regions"]
    except (OSError, ValueError):
        return 0
    wanted = {}
    for region in regions:
        stem = windows_safe_name(_slug(region["name"]) or "Region", "_")
        wanted[f"{stem} ({region['id']}).md"] = region
    if os.path.isdir(folder):
        for name in os.listdir(folder):
            if re.search(r"\(own_\d+\)\.md$", name) and name not in wanted:
                os.remove(os.path.join(folder, name))
    if not wanted:
        return 0
    os.makedirs(folder, exist_ok=True)
    for file_name, region in wanted.items():
        lines = [f"# {region['name']}", "", f"*{KIND_LABELS[region['kind']]}, drawn by the author.*", ""]
        try:
            dossier = build_gazetteer_entry(world_dir, f"lands:{region['id']}")
        except (KeyError, OSError, ValueError):
            dossier = {}
        for section in dossier.get("sections") or []:
            if section.get("id") != "region":
                continue
            for fact in section.get("facts") or []:
                lines.append(f"- **{fact.get('label')}:** {fact.get('value')}")
            lines.append("")
        related = [row for row in dossier.get("related") or [] if row.get("name")]
        if related:
            lines.append("## Inside it")
            lines.append("")
            lines.extend(f"- [[{row['name']}]] ({row.get('relation')})" for row in related)
            lines.append("")
        if region.get("notes"):
            lines.extend(["## Notes", "", region["notes"], ""])
        if region.get("description"):
            lines.extend(["## Description", "", region["description"], ""])
        text = "\n".join(lines).rstrip() + "\n"
        path = os.path.join(folder, file_name)
        try:
            with open(path, encoding="utf-8") as handle:
                if handle.read() == text:
                    continue
        except OSError:
            pass
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(text)
    return len(wanted)


def subject_mask(world_dir: str, region_id: str, shape: Tuple[int, int]) -> Optional[np.ndarray]:
    """An own region's cells on a grid of ``shape``, for an atlas plate."""
    try:
        document = load(world_dir)
    except (OSError, ValueError):
        return None
    row = next((row for row in document["regions"] if row["id"] == region_id), None)
    if row is None:
        return None
    mask = region_mask(row, int(shape[1]), int(shape[0]))
    return mask if mask.any() else None


def regions_at(world_dir: str, row: int, col: int) -> List[Dict[str, Any]]:
    """The author's regions that take in one cell."""
    try:
        held = state(world_dir)
    except (OSError, ValueError, KeyError):
        return []
    out = []
    for region in held["document"]["regions"]:
        mask = held["masks"].get(region["id"])
        if mask is not None and 0 <= row < mask.shape[0] and 0 <= col < mask.shape[1] and mask[row, col]:
            out.append({"id": region["id"], "name": region["name"], "kind": region["kind"],
                        "kind_label": KIND_LABELS[region["kind"]]})
    return out


__all__ = [
    "FILE", "FrameGround", "Ground", "KINDS", "KIND_LABELS", "RegionConflict",
    "apply_natural_edits", "brush_mask", "change", "clean", "effective_natural_regions",
    "field_payload", "geojson_features", "listing_for", "load", "natural_map", "outline",
    "own_masks", "own_regions", "polygons", "read_on", "region_mask", "regions_at",
    "ring_mask", "rings_mask", "shape_mask", "subject_mask", "trace",
]
