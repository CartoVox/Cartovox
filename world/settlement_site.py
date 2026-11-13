"""Where a settlement stands inside its cell: on its river's bank or its shore.

The world records a place by its cell, and a cell is twenty-odd kilometres
across. The river the map draws (world/river_course.py) swings across that
cell and the coast crosses it between cell centres, so a town drawn at the
cell's centre stood kilometres off its own river or inland of its own
harbour, while the city builder planned it on the water.

Each place keeps its cell (``row``/``col``: every reading that finds it by
its cell still does) and gains a site inside it, ``site_row``/``site_col`` in
cells with the cell's centre at its integer row and column, from which its
``lat``/``lon`` are reckoned:

* a river town stands on the drawn course's nearest point inside its cell,
  half the channel's width short of the line (the city builder's bank,
  world/settlement_context.py);
* a town on the sea stands just inland of where its ground crosses sea level
  toward its nearest sea neighbour (the vector coastline: marching squares
  between cell centres);
* a town on a lake, just inside the lake outline (the mask's midpoint);
* any other place stays at its cell's centre.

A site never leaves its cell: it stays ``MAX_OFFSET_CELLS`` short of the
cell's edge along each axis.
"""
from __future__ import annotations

import math
from typing import Any, Mapping, Optional, Sequence, Tuple

import numpy as np

#: Furthest a site moves off its cell's centre along each axis, in cells:
#: short of the edge, so a place found by its position is found in its cell.
MAX_OFFSET_CELLS = 0.45
#: How far a shore town stands back from the drawn shoreline, in cells, so
#: its dot is drawn on its land rather than in the water.
SHORE_SETBACK_CELLS = 0.08
#: Bankfull width on mean flow, Leopold and Maddock: about 4 Q^0.5 metres
#: (as world/settlement_context.py._local_river_width).
_WIDTH_PER_ROOT_DISCHARGE = 4.0

_NEIGHBOURS = ((-1, 0), (1, 0), (0, -1), (0, 1), (-1, -1), (-1, 1), (1, -1), (1, 1))


def site_cell(record: Mapping[str, Any]) -> Tuple[float, float]:
    """A place's (row, col) as drawn: its site inside its cell, or its cell's
    centre where it records none (a region map's or an author's place)."""
    return (float(record.get("site_row", record["row"])),
            float(record.get("site_col", record["col"])))


def site_lonlat(site_row: float, site_col: float, width: int, height: int) -> Tuple[float, float]:
    """(lon, lat) of a site, on the grid's cell-centre convention (world/sphere.py)."""
    lat = 90.0 - (site_row + 0.5) * 180.0 / height
    lon = (-180.0 + (site_col + 0.5) * 360.0 / width + 180.0) % 360.0 - 180.0
    return lon, lat


def _channel_half_width_km(reach: Mapping[str, Any]) -> float:
    discharge = float(reach.get("mean_discharge_m3s") or 0.0)
    width_m = _WIDTH_PER_ROOT_DISCHARGE * math.sqrt(discharge) if discharge > 0 else 8.0
    return max(3.0, min(400.0, width_m)) / 2000.0


class Sites:
    """Sites for the places of one world, read from its drawn rivers and ground."""

    def __init__(self, width: int, height: int, dlat_km: float, *, reaches: Sequence = (),
                 is_river=None, elevation=None, land=None, lake=None):
        self.w, self.h, self.dlat_km = int(width), int(height), float(dlat_km)
        self.is_river = None if is_river is None else np.asarray(is_river, dtype=bool)
        self.elevation = None if elevation is None else np.asarray(elevation, dtype=float)
        self.land = None if land is None else np.asarray(land, dtype=bool)
        self.lake = None if lake is None else np.asarray(lake, dtype=bool)
        points, owner, self.reaches = [], [], []
        for reach in reaches or ():
            xy = reach.get("geometry_xy") if isinstance(reach, Mapping) else None
            if xy is None:
                continue
            xy = np.asarray(xy, dtype=float)
            if xy.ndim != 2 or len(xy) < 2:
                continue
            points.append(xy[:, :2])
            owner.append(np.full(len(xy), len(self.reaches)))
            self.reaches.append(reach)
        self.points = np.concatenate(points) if points else np.zeros((0, 2))
        self.owner = np.concatenate(owner) if owner else np.zeros(0, dtype=int)
        self.starts = np.cumsum([0] + [len(p) for p in points])

    def _km(self, row: int) -> Tuple[float, float]:
        """(east, south) kilometres per cell on this row."""
        lat = math.radians(90.0 - (row + 0.5) * 180.0 / self.h)
        return self.dlat_km * max(0.05, math.cos(lat)), self.dlat_km

    def _river(self, row: int, col: int) -> Optional[Tuple[float, float]]:
        """The bank of the drawn course nearest the cell's centre, inside the cell,
        as (south, east) cells off its centre; None where no course crosses it."""
        if self.is_river is None or not self.is_river[row, col] or not len(self.points):
            return None
        from .settlement_surroundings import nearest_in_box, nearest_on_line
        east_km, south_km = self._km(row)
        cx, cy = col + 0.5, row + 0.5
        dx = (self.points[:, 0] - cx + self.w / 2) % self.w - self.w / 2
        dy = self.points[:, 1] - cy
        near = np.flatnonzero((np.abs(dx) < 2.0) & (np.abs(dy) < 2.0))
        best = None
        for k in np.unique(self.owner[near]):
            mine = near[self.owner[near] == k]
            # The reach's run past the cell, one point beyond either end, so a
            # segment crossing the cell between two samples outside it counts.
            first, last = max(self.starts[k], mine.min() - 1), min(self.starts[k + 1] - 1, mine.max() + 1)
            line = [(dx[i] * east_km, dy[i] * south_km) for i in range(first, last + 1)]
            # Inside the cell where the course crosses it; where it swings just
            # past the cell, its nearest point (the site then stops at the edge).
            point = nearest_in_box(line, east_km / 2, south_km / 2)
            if point is None:
                distance, point = nearest_on_line(line)[:2]
                if distance > max(east_km, south_km):
                    continue
            if best is None or math.hypot(*point) < math.hypot(*best[0]):
                best = (point, self.reaches[k])
        if best is None:
            return None
        (x, y), reach = best
        reach_km, bank = math.hypot(x, y), _channel_half_width_km(reach)
        step = max(0.0, reach_km - bank) / reach_km if reach_km > 0 else 0.0
        return y * step / south_km, x * step / east_km

    def course_bearing(self, row: int, col: int) -> Optional[float]:
        """The compass bearing of the drawn course nearest the cell's centre, along
        its line (either way: a crossing reads only the line), where one runs
        within two cells; None elsewhere."""
        if not len(self.points):
            return None
        east_km, south_km = self._km(row)
        cx, cy = col + 0.5, row + 0.5
        dx = (self.points[:, 0] - cx + self.w / 2) % self.w - self.w / 2
        dy = self.points[:, 1] - cy
        near = np.flatnonzero((np.abs(dx) < 2.0) & (np.abs(dy) < 2.0))
        if not len(near):
            return None
        at = int(near[np.argmin(np.hypot(dx[near] * east_km, dy[near] * south_km))])
        k = int(self.owner[at])
        first, last = max(self.starts[k], at - 1), min(self.starts[k + 1] - 1, at + 1)
        if last <= first:
            return None
        east = (dx[last] - dx[first]) * east_km
        north = -(dy[last] - dy[first]) * south_km
        if abs(east) < 1e-9 and abs(north) < 1e-9:
            return None
        return math.degrees(math.atan2(east, north)) % 360

    def _shore(self, row: int, col: int) -> Optional[Tuple[str, Tuple[float, float]]]:
        """Just inland of where the cell's ground meets the sea (its height's zero
        crossing toward a sea neighbour) or a lake (the mask's midpoint), as
        (kind, (south, east) cells off its centre); None inland."""
        if self.land is None or not self.land[row, col] or (self.lake is not None and self.lake[row, col]):
            return None
        east_km, south_km = self._km(row)
        here = self.elevation[row, col] if self.elevation is not None else 1.0
        here = here if here > 0 else 1.0
        found = {}
        for dr, dc in _NEIGHBOURS:
            r, c = row + dr, (col + dc) % self.w
            if not 0 <= r < self.h or self.land[r, c]:
                lake = 0 <= r < self.h and self.lake is not None and self.lake[r, c]
                if not lake:
                    continue
                kind, t = "lake", 0.5
            else:
                kind = "coast"
                there = self.elevation[r, c] if self.elevation is not None else -1.0
                there = there if there < 0 else -1.0
                t = here / (here - there)
            # Marching squares crosses only between edge neighbours; a corner
            # neighbour counts where no edge neighbour is wet.
            diagonal = dr != 0 and dc != 0
            km = t * math.hypot(dr * south_km, dc * east_km)
            candidate = (diagonal, km, (dr * t, dc * t))
            if kind not in found or candidate < found[kind]:
                found[kind] = candidate
        kind = "coast" if "coast" in found else "lake" if "lake" in found else None
        if kind is None:
            return None
        _diagonal, _km, (sy, sx) = found[kind]
        length = math.hypot(sy, sx)
        step = max(0.0, length - SHORE_SETBACK_CELLS) / length if length > 0 else 0.0
        return kind, (sy * step, sx * step)

    def site(self, row: int, col: int) -> Tuple[float, float, Optional[str]]:
        """(site_row, site_col, what it stands on) for a place in cell (row, col)."""
        on, offset = None, None
        river = self._river(row, col)
        if river is not None:
            on, offset = "river", river
        else:
            shore = self._shore(row, col)
            if shore is not None:
                on, offset = shore
        if offset is None:
            return float(row), float(col), None
        sy, sx = (max(-MAX_OFFSET_CELLS, min(MAX_OFFSET_CELLS, v)) for v in offset)
        if abs(sy) < 1e-6 and abs(sx) < 1e-6:
            return float(row), float(col), on
        return round(row + sy, 4), round(col + sx, 4), on


def for_world(grid, hydro, elevation, land) -> Sites:
    """Sites over a world's drawn river courses, heights and water."""
    return Sites(grid.w, grid.h, grid.dlat_km,
                 reaches=getattr(hydro, "river_reaches", None) or (),
                 is_river=getattr(hydro, "is_river", None), elevation=elevation, land=land,
                 lake=getattr(hydro, "lake", None))
