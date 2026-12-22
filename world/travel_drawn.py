"""A journey along a line the author draws, in place of a found route.

Travel normally searches for its way (world/travel.py, world/region_travel.py).
On fine ground, among ruins, over a pass only the story knows, the author may
draw the way instead: this module reads such a line. Nothing is searched and
nothing is moved: the line is followed exactly as drawn, straight on the map
from point to point and the short way round where the map wraps, and each
stretch takes the time its own ground, road or water asks.

A line may cross what the party cannot. It is never refused there; each kind
of ground has one stated assumption (:func:`crossing_surface`), and the
result says how far each was used and what it cost (:func:`crossings`).
"""

from __future__ import annotations

import math
from types import SimpleNamespace
from typing import Any, Dict, List, Mapping, Sequence, Tuple

import numpy as np

from .travel_settings import MODES, is_flying
from .ui_text import Text, messages

#: Points a drawn line may carry (a freehand stroke is thinned in the
#: browser first) and points its route is handed back with, which is what a
#: campaign track and the journey weather take.
MAX_POINTS = 400
ROUTE_POINTS = 600
#: Steps a line is read in per cell crossed, and the shortest piece of a
#: cell, in cells, that counts as crossing it: less is a corner brushed.
STEPS_PER_CELL = 4
LEAST_PIECE = 0.3
#: An end this near a settlement is that settlement; within the second
#: reach it is said to be near it (km).
AT_PLACE_KM = 25.0
NEAR_PLACE_KM = 300.0

#: What a line may cross that the party cannot, and how it is then taken.
SEA, LAKE, SHORE, PEAKS = 1, 2, 3, 4
KINDS = {SEA: "sea", LAKE: "lake", SHORE: "land", PEAKS: "peaks"}
#: Rounding a peak above a flyer's ceiling: twice the line's own length.
PEAK_DETOUR = 2.0
#: The mode that takes a stretch of sea, of lake, and of land off the water.
SEA_CRAFT, LAKE_CRAFT, ASHORE = "ship", "riverboat", "foot"


def drawn_points(value: Any) -> List[Tuple[float, float]]:
    """A drawn line's [longitude, latitude] points, checked."""
    if not isinstance(value, (list, tuple)):
        raise ValueError(Text("Draw a line of at least two points"))
    if len(value) > MAX_POINTS:
        raise ValueError(Text("A drawn line can have at most {count} points", count=MAX_POINTS))
    points: List[Tuple[float, float]] = []
    for row in value:
        try:
            lon, lat = float(row[0]), float(row[1])
        except (TypeError, ValueError, IndexError, KeyError):
            raise ValueError(Text("A drawn line's points must be longitude and latitude")) from None
        if not (math.isfinite(lon) and math.isfinite(lat)) or abs(lat) > 90.0 or abs(lon) > 540.0:
            raise ValueError(Text("A drawn line's points must be longitude and latitude"))
        lon = lon if -180.0 <= lon <= 180.0 else (lon + 180.0) % 360.0 - 180.0
        if not points or points[-1] != (lon, lat):
            points.append((lon, lat))
    if len(points) < 2:
        raise ValueError(Text("Draw a line of at least two points"))
    return points


class DrawnPath(list):
    """The cells a drawn line crosses, in order, with the line's own length
    in each.

    The journey's readings (world/travel_reading.py) take a found route's
    list of cells; a drawn line is the same list and also carries what the
    cells alone cannot say. ``edge_km`` is the line's length from the middle
    of one crossing to the middle of the next (the first and last reach the
    line's ends), ``before`` and ``after`` its part in each of the two cells,
    and ``bearings`` the way it runs there, unit (east, north).
    """

    def __init__(self, cells, before, after, bearings):
        super().__init__(cells)
        self.before = np.asarray(before, dtype=float)
        self.after = np.asarray(after, dtype=float)
        self.edge_km = self.before + self.after
        self.bearings = np.asarray(bearings, dtype=float).reshape(-1, 2)

    def part(self, begin: int, end: int | None = None) -> "DrawnPath":
        """The cells ``begin`` to ``end`` (exclusive), as a line of their own."""
        cells = self[begin:end]
        edges = slice(begin, begin + max(0, len(cells) - 1))
        return DrawnPath(cells, self.before[edges], self.after[edges], self.bearings[edges])

    def cell_km(self) -> np.ndarray:
        """The line's length in each cell."""
        km = np.zeros(len(self))
        km[:-1] += self.before
        km[1:] += self.after
        return km


def chart_of(grid) -> SimpleNamespace:
    """The map a planet's or a sheet's line is straight on: columns and rows
    of cells, whether each wraps, and km between two points of it."""
    plane = bool(getattr(grid, "plane", False))
    wraps = bool(grid.wraps) if plane else True
    wraps_y = bool(grid.wraps_y) if plane else False
    h, w = grid.h, grid.w

    def of(lon, lat):
        return (np.asarray(lon, dtype=float) + 180.0) / 360.0 * w, (90.0 - np.asarray(lat, dtype=float)) / 180.0 * h

    def degrees(x, y):
        return np.asarray(x, dtype=float) / w * 360.0 - 180.0, 90.0 - np.asarray(y, dtype=float) / h * 180.0

    def km(x0, y0, x1, y1):
        if plane:
            dx, dy = np.asarray(x1) - x0, np.asarray(y1) - y0
            dx = dx - w * np.round(dx / w) if wraps else dx
            dy = dy - h * np.round(dy / h) if wraps_y else dy
            return np.hypot(dx, dy) * grid.cell_km
        lon0, lat0 = (np.radians(v) for v in degrees(x0, y0))
        lon1, lat1 = (np.radians(v) for v in degrees(x1, y1))
        half = (np.sin((lat1 - lat0) / 2.0) ** 2
                + np.cos(lat0) * np.cos(lat1) * np.sin((lon1 - lon0) / 2.0) ** 2)
        return 2.0 * grid.radius_km * np.arcsin(np.sqrt(np.clip(half, 0.0, 1.0)))

    def eastward(dx, y):
        """An eastward step's length against a northward one's at row ``y``."""
        return dx if plane else dx * (360.0 / w) / (180.0 / h) * np.cos(np.radians(degrees(0.0, y)[1]))
    return SimpleNamespace(h=h, w=w, wraps=wraps, wraps_y=wraps_y, of=of, degrees=degrees, km=km,
                           eastward=eastward)


class DrawnLine:
    """A drawn line on a chart: the cells it crosses (``path``) and its own
    geometry, exactly as drawn."""

    def __init__(self, chart, x: Sequence[float], y: Sequence[float]):
        self.chart = chart
        x, y = np.asarray(x, dtype=float), np.asarray(y, dtype=float)
        dx, dy = np.diff(x), np.diff(y)
        # The short way round, as a hand draws across a map's seam.
        if chart.wraps:
            dx = dx - chart.w * np.round(dx / chart.w)
        if chart.wraps_y:
            dy = dy - chart.h * np.round(dy / chart.h)
        self.vx = np.concatenate([[x[0]], x[0] + np.cumsum(dx)])
        self.vy = np.concatenate([[y[0]], y[0] + np.cumsum(dy)])
        counts = np.maximum(2, np.ceil(STEPS_PER_CELL * np.maximum(np.abs(dx), np.abs(dy)))).astype(int)
        px, py, corner = [np.array([self.vx[0]])], [np.array([self.vy[0]])], [np.array([True])]
        for i, n in enumerate(counts):
            t = np.arange(1, n + 1) / n
            px.append(self.vx[i] + dx[i] * t)
            py.append(self.vy[i] + dy[i] * t)
            corner.append(t >= 1.0)
        #: The line in short steps, its drawn points among them (``corner``).
        self.x, self.y = np.concatenate(px), np.concatenate(py)
        self.corner = np.concatenate(corner)
        self.step_km = np.asarray(chart.km(self.x[:-1], self.y[:-1], self.x[1:], self.y[1:]), dtype=float)
        self._cross()

    def _cross(self) -> None:
        chart = self.chart
        mx, my = (self.x[:-1] + self.x[1:]) / 2.0, (self.y[:-1] + self.y[1:]) / 2.0
        col, row = np.floor(mx).astype(int), np.floor(my).astype(int)
        col = col % chart.w if chart.wraps else np.clip(col, 0, chart.w - 1)
        row = row % chart.h if chart.wraps_y else np.clip(row, 0, chart.h - 1)
        cell = row * chart.w + col
        size = np.hypot(np.diff(self.x), np.diff(self.y))

        def runs():
            starts = np.concatenate([[0], np.flatnonzero(np.diff(cell)) + 1])
            return starts, np.concatenate([starts[1:], [len(cell)]])

        # A corner brushed is not a cell crossed: it goes to the cell before.
        starts, ends = runs()
        for begin, end in zip(starts, ends):
            if 0 < begin and end < len(cell) and size[begin:end].sum() < LEAST_PIECE:
                cell[begin:end] = cell[begin - 1]
        starts, ends = runs()
        if len(starts) == 1:
            # All in one cell: the line's two halves, so it still has a way.
            middle = max(1, len(cell) // 2)
            starts, ends = np.array([0, middle]), np.array([middle, len(cell)])
        self.starts, self.ends = starts, ends
        km = np.add.reduceat(self.step_km, starts)
        half = km / 2.0
        before, after = half[:-1].copy(), half[1:].copy()
        before[0], after[-1] = km[0], km[-1]
        # Each step's way, from the middle of one crossing to the next's.
        middles = (starts + ends) // 2
        middles[0], middles[-1] = 0, len(cell)
        east = chart.eastward(np.diff(self.x[middles]), (self.y[middles[:-1]] + self.y[middles[1:]]) / 2.0)
        north = -np.diff(self.y[middles])
        norm = np.hypot(east, north)
        norm[norm == 0.0] = 1.0
        cells = [(int(cell[i]) // chart.w, int(cell[i]) % chart.w) for i in starts]
        self.path = DrawnPath(cells, before, after, np.stack([east / norm, north / norm], axis=-1))
        self.km = float(self.step_km.sum())

    def _points(self, keep: np.ndarray) -> List[List[float]]:
        """The kept steps' ends in degrees, a seam's two sides both given so
        the line reaches the map's edge and goes on from the other."""
        chart, out = self.chart, []
        previous = None
        for i in keep:
            x, y = float(self.x[i]), float(self.y[i])
            sheet = (math.floor(x / chart.w) if chart.wraps else 0,
                     math.floor(y / chart.h) if chart.wraps_y else 0)
            if previous is not None and sheet != previous[2]:
                x0, y0, (a0, b0) = previous
                a1, b1 = sheet
                # One seam at a time; a step crosses at most one of each.
                if a1 != a0:
                    edge = max(a0, a1) * chart.w
                    t = (edge - x0) / (x - x0) if x != x0 else 0.0
                    lat = float(chart.degrees(0.0, y0 + (y - y0) * t - b0 * chart.h)[1])
                    out += [[180.0 if a1 > a0 else -180.0, lat], [-180.0 if a1 > a0 else 180.0, lat]]
                if b1 != b0:
                    edge = max(b0, b1) * chart.h
                    t = (edge - y0) / (y - y0) if y != y0 else 0.0
                    lon = float(chart.degrees(x0 + (x - x0) * t - a1 * chart.w, 0.0)[0])
                    lon = min(180.0, max(-180.0, lon))
                    out += [[lon, -90.0 if b1 > b0 else 90.0], [lon, 90.0 if b1 > b0 else -90.0]]
            lon, lat = chart.degrees(x - sheet[0] * chart.w, y - sheet[1] * chart.h)
            out.append([round(min(180.0, max(-180.0, float(lon))), 6),
                        round(min(90.0, max(-90.0, float(lat))), 6)])
            previous = (x, y, sheet)
        return out

    def kept(self, limit: int = ROUTE_POINTS) -> np.ndarray:
        """The steps the line is handed back with: every drawn point, and
        points between them so that a map in any projection draws the same
        line."""
        corners = np.flatnonzero(self.corner)
        # Room for the seams it may cross.
        room = max(0, limit - len(corners) - 40)
        between = np.flatnonzero(~self.corner)
        if room and len(between):
            between = between[::max(1, int(math.ceil(len(between) / room)))]
        else:
            between = between[:0]
        return np.union1d(corners, between)

    def coordinates(self, limit: int = ROUTE_POINTS) -> List[List[float]]:
        """The line as [longitude, latitude] (:meth:`kept`)."""
        return self._points(self.kept(limit))

    def kept_between(self, first: int, last: int) -> np.ndarray:
        """The steps of the line's cells ``first`` to ``last``, both included."""
        begin, end = int(self.starts[first]), int(self.ends[last])
        inside = np.arange(begin, end + 1)
        every = max(1, len(inside) // 60)
        keep = inside[(np.arange(len(inside)) % every == 0) | self.corner[inside]]
        return np.union1d(keep, [begin, end])

    def stretch(self, first: int, last: int) -> List[List[float]]:
        """The line through its cells ``first`` to ``last``."""
        return self._points(self.kept_between(first, last))


def draw_line(grid, points: Sequence[Tuple[float, float]]) -> DrawnLine:
    """A drawn line on a planet's or a flat world's own cells."""
    chart = chart_of(grid)
    x, y = chart.of([p[0] for p in points], [p[1] for p in points])
    return DrawnLine(chart, x, y)


def crossing_surface(ground, surface: Mapping[str, Any], mode: str) -> Tuple[Dict[str, Any], np.ndarray]:
    """A mode's going with an answer everywhere, and which cells needed one.

    Where the mode cannot go, one assumption for each kind of ground:

    * open sea is crossed by ship at the sailing pace, sea ice slowing it;
      a river boat keeps its own pace along the coast;
    * a lake is crossed by boat at the river boat's still-water pace;
    * land, for a ship or away from the Underworld's passages, is walked;
    * a peak above a flyer's ceiling is flown round, twice the way.
    """
    from .travel import _overland_cost, mode_surface
    land, lakes = ground.land, ground.lakes
    off = ~np.asarray(surface["passable"], dtype=bool)
    kinds = np.zeros(off.shape, dtype=np.uint8)
    cost = np.array(surface["cost"], dtype=float)
    speed = float(MODES[mode]["speed_km_day"])
    if is_flying(mode):
        kinds[off] = PEAKS
        cost[off] = PEAK_DETOUR
    else:
        lake = off & lakes
        sea = off & ~land & ~lakes
        ashore = off & land & ~lakes
        kinds[lake], kinds[sea], kinds[ashore] = LAKE, SEA, SHORE
        cost[lake] = speed / MODES[LAKE_CRAFT]["speed_km_day"]
        if sea.any():
            cost[sea] = (1.0 if mode == "riverboat" else
                         mode_surface(ground, SEA_CRAFT)["cost"][sea]
                         * speed / MODES[SEA_CRAFT]["speed_km_day"])
        if ashore.any():
            cost[ashore] = _overland_cost(ground, ASHORE)[ashore] * speed / MODES[ASHORE]["speed_km_day"]
    return {**surface, "passable": np.ones_like(off), "cost": cost}, kinds


def half_costs(grid, path: DrawnPath, cost: np.ndarray, kinds: np.ndarray, *,
               current_u=None, current_v=None, edge_factor=None) -> Tuple[np.ndarray, np.ndarray]:
    """Each step's effective km in the cell it leaves and the one it enters:
    the line's length there at that ground's going, with the wind or current
    along the line where the party goes by its own mode."""
    from .travel_ground import _current_factor
    cells = np.asarray(list(path), dtype=int)
    going = cost[cells[:, 0], cells[:, 1]]
    own = kinds[cells[:, 0], cells[:, 1]] == 0
    factor = np.ones(len(path) - 1)
    if edge_factor is not None or current_u is not None:
        for i in np.flatnonzero(own[:-1] & own[1:]):
            a, b, bearing = path[i], path[i + 1], path.bearings[i]
            factor[i] = (edge_factor(a, b, bearing) if edge_factor is not None else
                         _current_factor(grid, a, b, current_u, current_v, bearing))
    return path.before * going[:-1] * factor, path.after * going[1:] * factor


def crossings(line: DrawnLine, kinds: np.ndarray, cell_days: np.ndarray, mode: str) -> List[Dict[str, Any]]:
    """What the line crosses that the party cannot, by kind, the longest
    first: how far, how long, what takes it there and each stretch's line."""
    path = line.path
    km = path.cell_km()
    found: Dict[int, Dict[str, Any]] = {}
    i = 0
    while i < len(path):
        kind = int(kinds[path[i]])
        j = i
        while j + 1 < len(path) and int(kinds[path[j + 1]]) == kind:
            j += 1
        if kind:
            row = found.setdefault(kind, {"kind": KINDS[kind], "km": 0.0, "days": 0.0, "stretches": []})
            row["km"] += float(km[i:j + 1].sum())
            row["days"] += float(cell_days[i:j + 1].sum())
            row["stretches"].append(line.stretch(i, j))
        i = j + 1
    by = {SEA: mode if mode == "riverboat" else SEA_CRAFT, LAKE: LAKE_CRAFT, SHORE: ASHORE, PEAKS: mode}
    out = []
    for kind, row in sorted(found.items(), key=lambda item: -item[1]["km"]):
        out.append({**row, "km": round(row["km"], 1), "days": round(row["days"], 1), "by": by[kind],
                    "share": round(row["km"] / (line.km or 1.0), 3),
                    "km_day": round(row["km"] / row["days"], 1) if row["days"] > 0 else None})
    return out


def passing(ground, points: Sequence[Tuple[float, float]], mode: str,
            towns: Sequence[Mapping[str, Any]], within_km: float) -> List[Tuple[int, float]]:
    """The towns a drawn line goes by, in the order it does: (its place in
    ``towns``, the day a party going by ``mode`` along the line comes to it)
    for each no further than ``within_km`` from the line."""
    from .travel import mode_surface
    line = draw_line(ground.grid, points)
    surface, kinds = crossing_surface(ground, mode_surface(ground, mode), mode)
    before, after = half_costs(ground.grid, line.path, surface["cost"], kinds, edge_factor=surface["edge_factor"])
    cell_days = np.zeros(len(line.path))
    cell_days[:-1] += before
    cell_days[1:] += after
    cell_days /= float(MODES[mode]["speed_km_day"])
    # Each cell's days spread over the line's length in it.
    share = line.step_km / np.repeat(np.maximum(np.add.reduceat(line.step_km, line.starts), 1e-9),
                                     line.ends - line.starts)
    days = np.concatenate([[0.0], np.cumsum(share * np.repeat(cell_days, line.ends - line.starts))])
    found = []
    for index, town in enumerate(towns):
        x, y = line.chart.of(town["lon"], town["lat"])
        away = line.chart.km(x, y, line.x, line.y)
        nearest = int(np.argmin(away))
        if away[nearest] <= within_km:
            found.append((index, float(days[nearest])))
    return sorted(found, key=lambda row: (row[1], row[0]))


def line_end(which: str, lon: float, lat: float, places: Sequence[Mapping[str, Any]], km,
             *, at_km: float = AT_PLACE_KM, near_km: float = NEAR_PLACE_KM) -> Dict[str, Any]:
    """A drawn line's end as a journey's end: where the line itself ends,
    named by the settlement there or the one it is near. ``km`` measures
    from the end to every place at once."""
    distances = np.asarray(km(places), dtype=float) if places else np.empty(0)
    nearest = int(np.argmin(distances)) if distances.size else -1
    away = float(distances[nearest]) if nearest >= 0 else math.inf
    here = {"id": f"drawn:{which}", "tier": "", "kind": "drawn", "port": False, "modes": [],
            "coast_distance_km": None, "coast": None, "realm": None}
    if away <= at_km:
        here.update(dict(places[nearest]))
    elif away <= near_km:
        here["name"] = Text("Near {place}", place=places[nearest]["name"])
    else:
        here["name"] = Text("Start of the line") if which == "start" else Text("End of the line")
    here.update(lon=float(lon), lat=float(lat), drawn=True)
    if nearest >= 0:
        # The settlement a scene at this end is set in or leaves from.
        here["nearest"] = {"id": places[nearest]["id"], "name": places[nearest]["name"],
                           "km": round(away, 1), "at": away <= at_km}
    here["i18n"] = {**(here.get("i18n") or {}), **(messages(here, ("name",)) or {})}
    return here
