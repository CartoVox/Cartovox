"""Where a continent map's names go, at every zoom (docs/continent-maps.md,
phase C6).

The continent viewer draws names as vectors over its tiles. This module
decides, once for the whole continent, which name is shown at which zoom and
where, and serves the names of one tile at one zoom:

* **Ranked.** Every named feature and every place is a candidate with a
  priority: its kind's (a continent before a realm, a capital before a
  river, a river before a cove) and then its size within its kind.
* **A zoom range per label.** A name first shows at the zoom where its
  subject is big enough on screen to hold it (an area as wide as the name,
  a line as long as it, a place by its class and rank) and where it collides
  with nothing already placed. From there it shows at every deeper zoom,
  in the same place: zooming in only adds less important names between
  those already shown. A continent's, a realm's and a sea's name leave once
  their subject is many screens wide.
* **Collision-free at every zoom.** Each label's boxes (each glyph's, for a
  curved name; its symbol's, for a place) are kept per zoom, and a label is
  placed only where they are clear at every zoom it will show at.
* **Set by kind.** Rivers, ranges, valleys, gorges, straits and walls are
  lettered along their own line; regions, realms and the continent in spaced
  capitals; bays, coves, straits, sounds and seas on the water, capes beside
  their point on the sea side, so a coast's names stand outside the land;
  places beside their mark (world/labels.POINT_OFFSETS), a long name broken
  onto two lines there before it is left out.

Zoom 0 fits the whole frame's longer side in one 512-pixel tile; each zoom
doubles it. Positions are given as fractions of the frame (``at``: x across,
y down), with pixel offsets for a place's name, so the viewer draws them in
its own projection of the frame.
"""

from __future__ import annotations

import math
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

import numpy as np

from .labels import (POINT_OFFSETS, glyphs_along, reading_orientations, reads_upright,
                     text_advances)

TILE_PX = 512
#: The deepest zoom labels are placed for: where a Standard cell is at
#: least this many pixels wide. A deeper view shows the deepest zoom's names.
DEEPEST_CELL_PX = 32
MAX_ZOOM = 9
#: Pixels kept clear round every label, and the bucket size of the
#: collision index.
PAD_PX = 2.0
BUCKET_PX = 64

#: How each kind is set: placement, type size (px), case, tracking (em),
#: weight, italic, its priority, and the shallowest zoom it may show at.
STYLES = {
    # kind:          placement, size, upper, track, bold, italic, priority, zoom
    # An ocean, in widely spaced capitals on the open water (the World map's
    # names, world/world_labels.py).
    "ocean":        ("water", 15, True, 0.32, False, True, 98, 0),
    "continent":    ("area", 24, True, 0.55, True, False, 100, 0),
    "sea":          ("water", 16, False, 0.30, False, True, 92, 0),
    "realm":        ("area", 15, True, 0.35, True, False, 90, 0),
    "region":       ("area", 12, True, 0.28, False, False, 80, 1),
    # A region the author drew (world/own_regions.py): over land and sea
    # alike, along its long axis, italic so it reads as the author's.
    "author_region": ("line", 13, True, 0.26, False, True, 81, 0),
    "range":        ("line", 12, True, 0.18, False, False, 78, 1),
    "river":        ("line", 11, False, 0.05, False, True, 72, 1),
    "lake":         ("area", 10, False, 0.05, False, True, 68, 1),
    "desert":       ("area", 12, True, 0.22, False, False, 66, 1),
    "forest":       ("area", 11, False, 0.10, False, True, 64, 1),
    "dune_sea":     ("area", 11, True, 0.20, False, False, 63, 1),
    "bay":          ("water", 11, False, 0.05, False, True, 62, 1),
    "strait":       ("line", 10, False, 0.08, False, True, 61, 2),
    "sound":        ("water", 10, False, 0.08, False, True, 60, 2),
    "peninsula":    ("area", 11, False, 0.10, False, False, 58, 1),
    "subregion":    ("area", 10, True, 0.20, False, False, 54, 2),
    "island":       ("area", 10, False, 0.04, False, False, 52, 1),
    "plateau":      ("area", 10, False, 0.08, False, False, 50, 2),
    "peak":         ("point", 9, False, 0.0, False, False, 48, 1),
    "marsh":        ("area", 10, False, 0.06, False, True, 45, 2),
    "moor":         ("area", 10, False, 0.06, False, False, 44, 2),
    "heath":        ("area", 10, False, 0.06, False, False, 43, 2),
    "valley":       ("line", 10, False, 0.06, False, False, 42, 2),
    "tributary":    ("line", 9, False, 0.04, False, True, 41, 2),
    "cape":         ("cape", 9, False, 0.0, False, False, 38, 2),
    "pass":         ("point", 9, False, 0.0, False, True, 36, 2),
    "gorge":        ("line", 9, False, 0.05, False, False, 35, 3),
    "spur":         ("line", 9, False, 0.08, False, False, 31, 3),
    "cove":         ("water", 9, False, 0.0, False, True, 30, 3),
    # A region map's baronies, shires or provinces (world/region_peoples.py).
    "division":     ("area", 11, True, 0.24, False, False, 70, 1),
}
#: Places, by class: their type size, weight, italic, priority and the
#: zoom a class's first place may show at.
PLACE_STYLES = {
    "capital":      (14, True, False, 88, 0),
    "city":         (12, True, False, 75, 1),
    "town":         (10, False, False, 55, 2),
    "power":        (11, False, True, 57, 1),
    "fort":         (10, False, False, 47, 2),
    "ruin":         (10, False, True, 46, 2),
    "pin":          (10, False, False, 40, 2),
    "label":        (10, False, True, 39, 1),
    "landmark":     (9, False, False, 34, 3),
    "built_island": (9, False, False, 33, 3),
    "pass":         (9, False, True, 36, 3),
    "wall":         (9, False, False, 32, 2),
    # A region map's own settlements and castles (world/region_peoples.py).
    "village":      (9, False, False, 44, 2),
    "hamlet":       (8, False, True, 30, 3),
    "castle":       (10, False, False, 47, 2),
}
#: A place's mark, kept clear like its name (px across).
MARK_PX = {"capital": 9, "city": 7, "town": 5, "village": 4, "hamlet": 3}
DEFAULT_MARK_PX = 6
#: An island this small (cells) is named beside it, not across it.
POINT_ISLAND_CELLS = 30
#: A continent's, a realm's or a sea's name leaves once its subject is this
#: many pixels across.
LEAVES_BEYOND_PX = 6 * TILE_PX


def zoom_range(frame_h: int, frame_w: int) -> Tuple[int, int]:
    """The zooms labels are placed for: 0 to where a cell is DEEPEST_CELL_PX
    wide."""
    deepest = math.ceil(math.log2(max(1.0, DEEPEST_CELL_PX * max(frame_h, frame_w) / TILE_PX)))
    return 0, int(min(MAX_ZOOM, max(1, deepest)))


def cell_px(frame_h: int, frame_w: int, zoom: int) -> float:
    """Pixels per cell at a zoom."""
    return TILE_PX * 2.0 ** zoom / max(frame_h, frame_w)


class _Index:
    """The boxes placed at one zoom, bucketed for quick tests. ``wrap_px``:
    the frame is the whole world, this many pixels round, so a box over
    one edge also stands at the other (the date line)."""

    def __init__(self, wrap_px: Optional[float] = None):
        self.buckets: Dict[Tuple[int, int], List[Tuple[float, float, float, float]]] = {}
        self.wrap_px = wrap_px

    def _wrapped(self, boxes):
        """The boxes, and where the world wraps, each over an edge again on
        the far side of the frame."""
        if not self.wrap_px:
            return list(boxes)
        out = []
        for box in boxes:
            out.append(box)
            for turn in (-self.wrap_px, self.wrap_px):
                if box[0] + turn < self.wrap_px + PAD_PX and box[2] + turn > -PAD_PX:
                    out.append((box[0] + turn, box[1], box[2] + turn, box[3]))
        return out

    def _keys(self, box):
        x0, y0, x1, y1 = box
        for bx in range(int(math.floor(x0 / BUCKET_PX)), int(math.floor(x1 / BUCKET_PX)) + 1):
            for by in range(int(math.floor(y0 / BUCKET_PX)), int(math.floor(y1 / BUCKET_PX)) + 1):
                yield bx, by

    def clear(self, boxes) -> bool:
        for box in self._wrapped(boxes):
            x0, y0, x1, y1 = box
            for key in self._keys(box):
                for ox0, oy0, ox1, oy1 in self.buckets.get(key, ()):
                    if not (x1 + PAD_PX <= ox0 or x0 - PAD_PX >= ox1
                            or y1 + PAD_PX <= oy0 or y0 - PAD_PX >= oy1):
                        return False
        return True

    def add(self, boxes) -> None:
        for box in self._wrapped(boxes):
            for key in self._keys(box):
                self.buckets.setdefault(key, []).append(box)


def boxes_overlap(a, b, pad: float = 0.0) -> bool:
    return not (a[2] + pad <= b[0] or a[0] - pad >= b[2] or a[3] + pad <= b[1] or a[1] - pad >= b[3])


# ---------------------------------------------------------------------------
# Candidates
# ---------------------------------------------------------------------------

def _display(text: str, upper: bool) -> str:
    return text.upper() if upper else text


def _candidate(subject: Mapping[str, Any], text: str, style: Mapping[str, Any],
               *, shape: Tuple[int, int], count: int) -> Dict[str, Any]:
    rank = int(subject.get("rank") or 1)
    size = 1.0 - (rank - 1) / max(count, 1)
    return {"id": subject["id"], "text": text, "rank": rank,
            "priority": round(style["priority"] + 10.0 * size, 3), **style}


def candidates(features: Iterable[Mapping[str, Any]], places: Iterable[Mapping[str, Any]],
               shape: Tuple[int, int]) -> List[Dict[str, Any]]:
    """Every name to place, highest priority first (ties by id)."""
    features = [f for f in features if f.get("name") and f["kind"] in STYLES]
    counts: Dict[str, int] = {}
    for feature in features:
        counts[feature["kind"]] = counts.get(feature["kind"], 0) + 1
    out = []
    for feature in features:
        placement, size, upper, track, bold, italic, priority, zoom = STYLES[feature["kind"]]
        if feature["kind"] == "island" and feature["size_cells"] < POINT_ISLAND_CELLS:
            placement = "point"
        if placement == "line" and len(feature.get("path") or []) < 2:
            placement = "water" if feature["kind"] == "strait" else "area"
        style = {"kind": feature["kind"], "class": feature["kind"], "placement": placement,
                 "size": size, "upper": upper, "tracking": track, "bold": bold,
                 "italic": italic, "priority": priority, "zoom": zoom,
                 "anchor": [float(feature["anchor"][0]), float(feature["anchor"][1])],
                 "extent_cells": _extent_cells(feature, shape),
                 "path": feature.get("path"), "feature": feature["id"],
                 "cells": feature.get("cells"), "mark": placement == "point"}
        out.append(_candidate(feature, _display(feature["name"]["name"], upper), style,
                              shape=shape, count=counts[feature["kind"]]))
    places = list(places)
    place_counts: Dict[str, int] = {}
    for place in places:
        place_counts[place["class"]] = place_counts.get(place["class"], 0) + 1
    for place in places:
        size, bold, italic, priority, zoom = PLACE_STYLES.get(place["class"], PLACE_STYLES["pin"])
        line = place["class"] == "wall" and len(place.get("path") or []) >= 2
        style = {"kind": "place", "class": place["class"],
                 "placement": "line" if line else "point", "size": size,
                 "upper": line, "tracking": 0.15 if line else 0.0, "bold": bold,
                 "italic": italic, "priority": priority, "zoom": zoom,
                 "anchor": [float(place["cell"][0]), float(place["cell"][1])],
                 "extent_cells": 1.0, "path": place.get("path"), "place": place["id"],
                 "mark": not line, "mark_px": MARK_PX.get(place["class"], DEFAULT_MARK_PX)}
        out.append(_candidate(place, _display(place["name"], line), style, shape=shape,
                              count=place_counts[place["class"]]))
    out.sort(key=lambda c: (-c["priority"], c["id"]))
    return out


def _extent_cells(feature: Mapping[str, Any], shape) -> float:
    """How far across a feature is, in cells: along its long axis."""
    from .continent_features import _axis, path_length_cells
    if feature.get("extent_cells"):
        # A body known by its size, not its cells (an ocean, a lake).
        return float(feature["extent_cells"])
    if feature.get("path"):
        return path_length_cells(feature["path"])
    cells = feature.get("cells")
    if cells is None or len(cells) < 2:
        return 1.0
    return _axis(np.asarray(cells), shape)[0]


# ---------------------------------------------------------------------------
# Geometry of one label at one zoom
# ---------------------------------------------------------------------------

def _text_box(cx: float, cy: float, width: float, height: float, align: str):
    """A text box round its anchor point: ``align`` is the anchor's place on
    the box (l/m/r across, t/m/s down, as world/labels.POINT_OFFSETS)."""
    across, down = align[0], align[1]
    x0 = cx if across == "l" else cx - width if across == "r" else cx - width / 2
    y0 = cy if down == "t" else cy - height if down == "s" else cy - height / 2
    return (x0, y0, x0 + width, y0 + height)


def line_boxes(box, widths: Sequence[float], height: float,
               align: str) -> List[Tuple[float, float, float, float]]:
    """The boxes of a name set on more than one line inside its text box
    ``box``, one ``height`` each: ranged left or right to the mark beside
    it (``align`` l or r), centred above or below it."""
    x0, y0, x1, _y1 = box
    out = []
    for index, width in enumerate(widths):
        left = x0 if align[0] == "l" else x1 - width if align[0] == "r" else (x0 + x1 - width) / 2
        top = y0 + index * height
        out.append((left, top, left + width, top + height))
    return out


def two_lines(text: str) -> Optional[List[str]]:
    """A name broken at the space that leaves its two lines most even
    (world/labels.LabelPlacer._two_lines); None for a single word."""
    from .labels import LabelPlacer
    lines = LabelPlacer._two_lines(text)
    return list(lines) if lines else None


def _variants(candidate: Mapping[str, Any], sea_direction=None) -> List[Any]:
    placement = candidate["placement"]
    if placement in ("point", "cape"):
        offsets = list(POINT_OFFSETS)
        if sea_direction is not None:
            # A cape's name stands on the sea side of its point.
            sx, sy = sea_direction
            offsets.sort(key=lambda o: -(o[0] * sx + o[1] * sy))
        return offsets
    if placement == "line":
        return [0.5, 0.34, 0.66, 0.2, 0.8]
    steps = [(0.0, 0.0), (0.0, -1.0), (0.0, 1.0), (-1.5, 0.0), (1.5, 0.0)]
    if candidate["kind"] == "realm":
        # A realm that holds most of its continent shares the continent's
        # anchor, and one of its own lines is too small a step to clear the
        # continent's larger name: the Emirate of Haj-Istan, 71% of
        # Wahat-Sepat, was lettered only at the one zoom before it leaves
        # (Continent Map Journey, 2026-12-12). Further rows, each centred and
        # then a step and a half either way (a ragged coast takes one end of
        # a long title into the sea), before a zoom deeper.
        steps += [(dx, dy) for dy in (2.0, -2.0, 3.0, -3.0) for dx in (0.0, -1.5, 1.5)]
    return steps


def layout(candidate: Mapping[str, Any], variant, zoom: int, shape: Tuple[int, int]
           ) -> Optional[Dict[str, Any]]:
    """The label's boxes (frame pixels at ``zoom``) and what the viewer draws:
    the anchor, the offset or the glyphs. None where it does not fit."""
    ppc = cell_px(shape[0], shape[1], zoom)
    size = float(candidate["size"])
    height = size * 1.25
    advances = text_advances(candidate["text"], size, candidate["tracking"])
    width = float(sum(advances))
    ar, ac = candidate["anchor"]
    ax, ay = (ac + 0.5) * ppc, (ar + 0.5) * ppc
    placement = candidate["placement"]
    if placement in ("point", "cape"):
        dx_em, dy_em, align = variant
        mark = float(candidate.get("mark_px") or DEFAULT_MARK_PX)
        ox, oy = dx_em * (mark / 2 + 2), dy_em * size
        lines = candidate.get("lines")
        if lines:
            widths = [float(sum(text_advances(line, size, candidate["tracking"]))) for line in lines]
            box = _text_box(ax + ox, ay + oy, max(widths), height * len(lines), align)
            boxes = line_boxes(box, widths, height, align)
        else:
            box = _text_box(ax + ox, ay + oy, width, height, align)
            boxes = [box]
        geometry = {"text_box": box, "offset_px": [round(ox, 1), round(oy, 1)], "align": align}
        if lines:
            geometry["line_boxes"] = list(boxes)
        if candidate.get("mark"):
            boxes = boxes + [(ax - mark / 2, ay - mark / 2, ax + mark / 2, ay + mark / 2)]
        return {"boxes": boxes, **geometry}
    if placement == "line":
        path = candidate.get("path") or []
        line = [((c + 0.5) * ppc, (r + 0.5) * ppc) for r, c in path]
        if len(line) < 2:
            return None
        from .labels import _arclength
        total = float(_arclength(line)[-1])
        if width > total * 0.94:
            return None
        for oriented in reading_orientations(line):
            start = (total - width) * float(variant)
            glyphs = glyphs_along(oriented, advances, start)
            if glyphs is None:
                continue
            angles = [g[2] for g in glyphs]
            if not reads_upright(angles):
                continue
            boxes = [(gx - size * 0.45, gy - size * 0.55, gx + size * 0.45, gy + size * 0.55)
                     for (gx, gy, _a), ch in zip(glyphs, candidate["text"]) if not ch.isspace()]
            return {"boxes": boxes, "glyphs": glyphs}
        return None
    # An area, or water: centred on the anchor, slid by whole lines.
    sx, sy = variant
    box = _text_box(ax + sx * height, ay + sy * height, width, height, "mm")
    return {"boxes": [box], "text_box": box}


def _samples(box, ppc: float, shape, wrap: bool = False) -> List[Tuple[int, int]]:
    """Nine cells under a box (its corners, edges' middles and centre);
    across the date line on a whole world (``wrap``)."""
    x0, y0, x1, y1 = box
    out = []
    for fx in (0.1, 0.5, 0.9):
        for fy in (0.2, 0.5, 0.8):
            col = int(math.floor((x0 + (x1 - x0) * fx) / ppc))
            row = int(math.floor((y0 + (y1 - y0) * fy) / ppc))
            col = col % shape[1] if wrap else min(max(col, 0), shape[1] - 1)
            out.append((min(max(row, 0), shape[0] - 1), col))
    return out


def _fits_ground(candidate, geometry, zoom, shape, land: np.ndarray, wrap: bool = False) -> bool:
    """Water names stand on water (a coast's outside the land); land names
    of areas on land."""
    placement = candidate["placement"]
    if placement not in ("water", "cape", "area"):
        return True
    ppc = cell_px(shape[0], shape[1], zoom)
    cells = _samples(geometry["text_box"], ppc, shape, wrap)
    wet = sum(1 for r, c in cells if not land[r, c])
    if placement == "water":
        return wet >= 7
    if placement == "cape":
        return wet >= 6
    if candidate["kind"] in ("continent", "realm", "region", "subregion", "division", "island",
                             "peninsula",
                             "forest", "desert", "dune_sea", "heath", "moor", "marsh", "plateau"):
        return wet <= 2
    return True


def _sea_direction(candidate, land: np.ndarray) -> Optional[Tuple[float, float]]:
    """Which way the sea lies from a cape's point: (x, y), unit."""
    r, c = (int(v) for v in candidate["anchor"])
    r0, r1 = max(r - 4, 0), min(r + 5, land.shape[0])
    c0, c1 = max(c - 4, 0), min(c + 5, land.shape[1])
    rows, cols = np.nonzero(~land[r0:r1, c0:c1])
    if not len(rows):
        return None
    dy, dx = float(np.mean(rows + r0 - r)), float(np.mean(cols + c0 - c))
    norm = math.hypot(dx, dy)
    return (dx / norm, dy / norm) if norm > 0 else None


def _size_zoom(candidate, shape, zooms) -> int:
    """The shallowest zoom at which the subject can hold its name."""
    first, last = zooms
    zoom = max(first, int(candidate["zoom"]))
    if candidate["placement"] in ("point", "cape"):
        # Places and points: deeper as their rank in their kind falls.
        rank = max(1, int(candidate["rank"]))
        return min(last, zoom + int(math.log2(rank)) // 2)
    width = float(sum(text_advances(candidate["text"], candidate["size"], candidate["tracking"])))
    extent = float(candidate["extent_cells"])
    need = 1.1 if candidate["placement"] == "line" else 0.85
    while zoom < last and extent * cell_px(shape[0], shape[1], zoom) < width * need:
        zoom += 1
    return zoom


def _leaves(candidate, shape, zooms) -> int:
    """The deepest zoom a label shows at."""
    first, last = zooms
    if candidate["kind"] not in ("continent", "realm", "sea", "ocean"):
        return last
    zoom = last
    while zoom > first and candidate["extent_cells"] * cell_px(shape[0], shape[1], zoom) > LEAVES_BEYOND_PX:
        zoom -= 1
    return zoom


# ---------------------------------------------------------------------------
# Placement
# ---------------------------------------------------------------------------

def _over_seam(geometry, zoom: int, shape) -> bool:
    """Whether a label's boxes run over the frame's left or right edge: on a
    whole world, across the date line, where the map is cut."""
    across = shape[1] * cell_px(shape[0], shape[1], zoom)
    return any(box[0] < 0 or box[2] > across for box in geometry["boxes"])


def _inside_seam(candidate, variants, start: int, shape) -> List[Any]:
    """An area's or the water's name near the date line, slid along its row
    by whole lines until it is clear of the seam at the zoom it first shows
    at: deeper, its anchor only stands further from the edge. Tried after
    the name's own variants."""
    if candidate["placement"] not in ("water", "area"):
        return []
    out = []
    height = float(candidate["size"]) * 1.25
    for sx, sy in variants:
        geometry = layout(candidate, (sx, sy), start, shape)
        if geometry is None:
            continue
        across = shape[1] * cell_px(shape[0], shape[1], start)
        x0, _y0, x1, _y1 = geometry["text_box"]
        if x0 < 0 and x1 - x0 < across:
            out.append((sx + math.ceil((PAD_PX - x0) / height), sy))
        elif x1 > across and x1 - x0 < across:
            out.append((sx - math.ceil((x1 - across + PAD_PX) / height), sy))
    return out


def _choose(candidate, first: int, last: int, shape, land, indexes, wrap: bool, sea,
            *, latest_start: Optional[int] = None):
    """The shallowest zoom from ``first`` and the first variant at which a
    candidate is clear at every zoom to ``last``: (start, variant,
    geometries by zoom), or None."""
    start_limit = last if latest_start is None else min(last, latest_start)
    for start in range(first, start_limit + 1):
        variants = _variants(candidate, sea)
        if wrap:
            variants = variants + _inside_seam(candidate, variants, start, shape)
        for variant in variants:
            geometries = {}
            for zoom in range(start, last + 1):
                geometry = layout(candidate, variant, zoom, shape)
                if (geometry is None or (wrap and _over_seam(geometry, zoom, shape))
                        or not indexes[zoom].clear(geometry["boxes"])
                        or not _fits_ground(candidate, geometry, zoom, shape, land, wrap)):
                    geometries = None
                    break
                geometries[zoom] = geometry
            if geometries:
                return start, variant, geometries
    return None


def _continent_fit(candidate, first, last, shape, indexes, wrap):
    """Find room elsewhere on this continent at its first eligible zoom."""
    cells = np.asarray(candidate["cells"], dtype=np.intp)
    if not cells.size:
        return None
    rows, cols = np.unravel_index(cells, shape)
    component = np.zeros(shape, dtype=bool)
    component.flat[cells] = True
    # A bounded search over the breadth of the continent. The deepest
    # inland cell can lie on a compact lobe beside a much wider land belt.
    row_start, col_start = rows.min(), cols.min()
    row_step = max(1, (rows.max() - row_start + 1) // 24)
    col_step = max(1, (cols.max() - col_start + 1) // 24)
    lattice = ((rows - row_start) % row_step == 0) & ((cols - col_start) % col_step == 0)
    rows, cols = rows[lattice], cols[lattice]
    anchor_row, anchor_col = candidate["anchor"]
    dx = np.abs(cols - anchor_col)
    if wrap:
        dx = np.minimum(dx, shape[1] - dx)
    closest = np.lexsort((cols, rows, (rows - anchor_row) ** 2 + dx ** 2))
    for i in closest:
        moved = {**candidate, "anchor": [int(rows[i]), int(cols[i])]}
        chosen = _choose(moved, first, last, shape, component, indexes, wrap, None,
                         latest_start=first)
        if chosen is not None:
            return moved, chosen
    return None


def place(candidates_list: Sequence[Mapping[str, Any]], shape: Tuple[int, int],
          land: np.ndarray, zooms: Optional[Tuple[int, int]] = None,
          wrap: bool = False, *, fit_continents: bool = False) -> Dict[str, Any]:
    """Place every candidate, highest priority first, at the shallowest zoom
    from which it is clear at every zoom it shows at. Returns the placed
    labels (each with ``min_zoom``, ``max_zoom`` and its variant) and the
    ones left out. ``zooms`` bounds the zooms placed for (the frame's own
    range by default). ``wrap``: the frame is the whole world, round in
    longitude (the World map's names, world/world_labels.py): names on
    either side of the date line are kept clear of each other, none is set
    over the seam, and a name that would be is slid clear of it rather than
    dropped."""
    zooms = tuple(zooms) if zooms is not None else zoom_range(*shape)
    indexes = {z: _Index(shape[1] * cell_px(shape[0], shape[1], z) if wrap else None)
               for z in range(zooms[0], zooms[1] + 1)}
    placed, dropped = [], []
    for candidate in candidates_list:
        last = _leaves(candidate, shape, zooms)
        first = _size_zoom(candidate, shape, zooms)
        plain = candidate.get("plain_size")
        if plain is not None and float(plain) < float(candidate["size"]):
            # A name set larger for its rank (the largest ocean's, world/
            # world_labels._rank_sizes) is set at its kind's own size where
            # the enlargement alone would hold it back a zoom: the inland
            # sea a world was made for went unnamed at fit while the least
            # ocean was named (world sweep, 2026-12-11).
            settled = {**candidate, "size": float(plain)}
            if _size_zoom(settled, shape, zooms) < first:
                candidate, first = settled, _size_zoom(settled, shape, zooms)
        if first > last:
            dropped.append(candidate["id"])
            continue
        sea = _sea_direction(candidate, land) if candidate["placement"] == "cape" else None
        chosen = _choose(candidate, first, last, shape, land, indexes, wrap, sea)
        if (fit_continents and candidate["kind"] == "continent" and candidate.get("cells") is not None
                and (chosen is None or chosen[0] > first)):
            fallback = _continent_fit(candidate, first, last, shape, indexes, wrap)
            if fallback is not None:
                candidate, chosen = fallback
        if chosen is None and candidate["kind"] == "place" and candidate["placement"] == "point":
            # A place's long name is broken onto two lines beside its mark
            # before it is left out, as an atlas plate breaks it.
            lines = two_lines(candidate["text"])
            if lines:
                candidate = {**candidate, "lines": lines}
                chosen = _choose(candidate, first, last, shape, land, indexes, wrap, sea)
        if chosen is None:
            dropped.append(candidate["id"])
            continue
        start, variant, geometries = chosen
        for zoom, geometry in geometries.items():
            indexes[zoom].add(geometry["boxes"])
        placed.append({**{k: v for k, v in candidate.items() if k != "cells"},
                       "min_zoom": start, "max_zoom": last, "variant": variant})
    return {"zooms": list(zooms), "labels": placed, "dropped": dropped}


def _boxes_on_mask(boxes, ppc, mask):
    """Check every grid cell touched by the ink, including thin land bars."""
    height, width = mask.shape
    for x0, y0, x1, y1 in boxes:
        left, top = math.floor(x0 / ppc), math.floor(y0 / ppc)
        right, bottom = math.ceil(x1 / ppc), math.ceil(y1 / ppc)
        if not (0 <= left < right <= width and 0 <= top < bottom <= height):
            return False
        if not mask[top:bottom, left:right].all():
            return False
    return True


def _fit_continent_line(candidate, zoom, land, index):
    """Fit compact type along a diagonal arm of an unusually thin continent."""
    shape = land.shape
    cells = np.asarray(candidate["cells"], dtype=np.intp)
    component = np.zeros(shape, dtype=bool)
    component.flat[cells] = True
    rows, cols = np.unravel_index(cells, shape)
    if not len(rows):
        return None
    step = max(1, max(np.ptp(rows), np.ptp(cols)) // 24)
    keep = ((rows - rows.min()) % step == 0) & ((cols - cols.min()) % step == 0)
    points = np.column_stack((rows[keep], cols[keep]))
    distance = np.sum((points - candidate["anchor"]) ** 2, axis=1)
    ppc = cell_px(*shape, zoom)
    for size in (16.0, 13.0):
        style = {**candidate, "placement": "line", "tracking": 0.1, "size": size}
        half = 0.56 * sum(text_advances(style["text"], size, style["tracking"])) / ppc
        for point in points[np.argsort(distance, kind="stable")]:
            for angle in (0.0, 45.0, -45.0, 60.0, -60.0, 30.0, -30.0):
                angle = math.radians(angle)
                delta = half * np.array([math.sin(angle), math.cos(angle)])
                samples = np.rint(point + np.linspace(-0.9, 0.9, 7)[:, None] * delta).astype(int)
                if np.any(samples < 0) or np.any(samples >= shape) or not component[tuple(samples.T)].all():
                    continue
                moved = {**style, "anchor": point.tolist(),
                         "path": [(point - delta).tolist(), (point + delta).tolist()]}
                drawn = layout(moved, 0.5, zoom, shape)
                if drawn and _boxes_on_mask(drawn["boxes"], ppc, component) and index.clear(drawn["boxes"]):
                    return moved, 0.5, drawn
    return None


def _fit_water(candidate, zoom, shape, sea, index):
    """Give a long open-water name narrower type before it crosses a shore."""
    ppc = cell_px(*shape, zoom)
    for size, tracking in ((candidate["size"], candidate["tracking"]), (16.0, 0.09), (13.0, 0.05)):
        compact = {**candidate, "size": min(candidate["size"], size), "tracking": tracking}
        variants = _variants(compact)
        for variant in variants + _inside_seam(compact, variants, zoom, shape):
            geometry = layout(compact, variant, zoom, shape)
            if _boxes_on_mask(geometry["boxes"], ppc, sea) and index.clear(geometry["boxes"]):
                return compact, variant, geometry
    return None


def fit_world_names(placed, candidates_list, land):
    """Fit bands can use compact lettering while close views keep the standard labels."""
    shape = land.shape
    sea = ~land
    labels = {label["id"]: label for label in placed["labels"]}
    fit = {}
    for zoom in range(placed["zooms"][0], min(placed["zooms"][1], 1) + 1):
        ppc = cell_px(*shape, zoom)
        index = _Index(shape[1] * ppc)
        fit[zoom] = []
        for candidate in candidates_list:
            ready = labels.get(candidate["id"])
            active = ready and ready["min_zoom"] <= zoom <= ready["max_zoom"]
            chosen = None
            if active:
                geometry = layout(ready, ready["variant"], zoom, shape)
                open_water = ready["kind"] in ("ocean", "sea", "bay") and ready["placement"] == "water"
                if (geometry and index.clear(geometry["boxes"])
                        and (not open_water or _boxes_on_mask(geometry["boxes"], ppc, sea))):
                    chosen = ready, ready["variant"], geometry
                elif open_water:
                    chosen = _fit_water(candidate, zoom, shape, sea, index)
            if chosen is None and candidate["kind"] == "continent" and candidate.get("cells") is not None:
                chosen = _fit_continent_line(candidate, zoom, land, index)
            if chosen is None:
                continue
            label, variant, geometry = chosen
            index.add(geometry["boxes"])
            fit[zoom].append(ready if label is ready else {
                **label, "min_zoom": zoom, "max_zoom": zoom, "variant": variant})
    return fit


# ---------------------------------------------------------------------------
# One tile
# ---------------------------------------------------------------------------

def tile_grid(shape: Tuple[int, int], zoom: int) -> Tuple[int, int]:
    """Columns and rows of 512-pixel tiles covering the frame at a zoom."""
    ppc = cell_px(shape[0], shape[1], zoom)
    return (max(1, math.ceil(shape[1] * ppc / TILE_PX)),
            max(1, math.ceil(shape[0] * ppc / TILE_PX)))


def _fraction(x: float, y: float, shape, ppc) -> List[float]:
    return [round(x / (shape[1] * ppc), 6), round(y / (shape[0] * ppc), 6)]


def drawn(label: Mapping[str, Any], zoom: int, shape) -> Dict[str, Any]:
    """What the viewer draws for a placed label at a zoom it shows at."""
    asked = int(zoom)
    geometry = layout(label, label["variant"], zoom, shape)
    if geometry is None:
        # Past the deepest zoom placed, a name along a winding line may not
        # read upright on its new stretch: it keeps the deepest's setting.
        zoom = label["max_zoom"]
        geometry = layout(label, label["variant"], zoom, shape)
    ppc = cell_px(shape[0], shape[1], zoom)
    scale = 2.0 ** (asked - int(zoom))
    ar, ac = label["anchor"]
    x0 = min(b[0] for b in geometry["boxes"]) * scale
    y0 = min(b[1] for b in geometry["boxes"]) * scale
    x1 = max(b[2] for b in geometry["boxes"]) * scale
    y1 = max(b[3] for b in geometry["boxes"]) * scale
    out = {
        "id": label["id"], "text": label["text"], "kind": label["kind"],
        "class": label["class"], "rank": label["rank"], "priority": label["priority"],
        "min_zoom": label["min_zoom"], "max_zoom": label["max_zoom"],
        "placement": label["placement"],
        "style": {"size_px": label["size"], "tracking_em": label["tracking"],
                  "upper": label["upper"], "bold": label["bold"], "italic": label["italic"]},
        "at": _fraction((ac + 0.5) * ppc, (ar + 0.5) * ppc, shape, ppc),
        "box_px": [round(x0, 1), round(y0, 1), round(x1, 1), round(y1, 1)],
    }
    if label.get("feature"):
        out["feature"] = label["feature"]
    if label.get("place"):
        out["place"] = label["place"]
    if "offset_px" in geometry:
        out["offset_px"] = geometry["offset_px"]
        out["align"] = geometry["align"]
        out["mark"] = bool(label.get("mark"))
        if label.get("lines"):
            # A long name set on two lines beside its mark: the viewer sets
            # each line in turn, ranged to the mark as ``align`` says.
            out["lines"] = list(label["lines"])
    if "glyphs" in geometry:
        out["glyphs"] = [[ch, *_fraction(gx, gy, shape, ppc), round(angle, 1)]
                         for (gx, gy, angle), ch in zip(geometry["glyphs"], label["text"])]
        # Where along its line the name was set: the viewer keeps it there
        # between zooms (web/continent-labels.js).
        out["variant"] = float(label["variant"])
    elif "offset_px" not in geometry:
        # An area's or the water's name slid off its anchor by whole lines,
        # in pixels at every zoom: the viewer sets it there, so it does not
        # jump as the zoom changes.
        sx, sy = label["variant"]
        height = float(label["size"]) * 1.25
        out["slide_px"] = [round(sx * height, 1), round(sy * height, 1)]
    return out


def tile_labels(placed: Mapping[str, Any], shape: Tuple[int, int], zoom: int,
                x: Optional[int] = None, y: Optional[int] = None) -> List[Dict[str, Any]]:
    """The labels shown at ``zoom`` that touch tile ``(x, y)`` (every label
    shown at the zoom when no tile is given). A zoom past the deepest placed
    shows the deepest's names, set at the zoom asked for (only smaller
    against the ground, so still clear of each other)."""
    first, last = placed["zooms"]
    at = min(max(int(zoom), first), last)
    if x is not None and y is not None:
        columns, rows = tile_grid(shape, zoom)
        if not (0 <= x < columns and 0 <= y < rows):
            raise ValueError("That tile is outside the continent's frame")
    out = []
    for label in placed["labels"]:
        if not (label["min_zoom"] <= at <= label["max_zoom"]):
            continue
        record = drawn(label, max(int(zoom), first), shape)
        if x is not None and y is not None:
            tile = (x * TILE_PX, y * TILE_PX, (x + 1) * TILE_PX, (y + 1) * TILE_PX)
            if not boxes_overlap(record["box_px"], tile):
                continue
        out.append(record)
    return out
