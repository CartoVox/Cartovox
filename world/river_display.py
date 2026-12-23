"""Which rivers a map draws at its scale, and where a drawn river meets the sea.

Hydrology owns which cells are channels; this module owns only how many of
them a drawing inks and how a drawn course ends at the drawn coast. Nothing
here changes routing, the saved graph, or any reading that looks a river up
by cell.

**Density.** A cartographer selects rivers by size for the map's scale: a
world map shows the great rivers, a regional map their tributaries, a local
map the brooks. Two thresholds, both squares of the drawing's pixels, make
the selection. A river system (a channel network and the one mouth or
closed lake it ends at) is drawn only if its whole basin would cover a
square ``BASIN_PX`` pixels on a side; within a system that is drawn, a
channel is drawn from the point where the land it drains would cover a
square ``SPACING_PX`` pixels on a side. The first picks the great rivers
and leaves out the short coastal ones; the second, much smaller, draws the
great ones from far upstream. Both scale with the square of the km per
pixel, so every zoom step of two admits basins and channels a quarter the
size. A river's upper course below the threshold is left out, so it begins
where it has gathered enough water to be drawn, as on a printed map; its
lower course and every reach downstream of a drawn one are always drawn,
by following the channel network through confluences and open lakes. Natural
Earth's tiered river sets are the yardstick (docs/scientific-evidence/river-density-2026-10-29).

**Mouths.** A river's last routed cell is the sea cell it flows into, so the
course used to run half a cell past the shore into open water, and wherever
the sea cell lay diagonally along the shore the course ran along the coast
before reaching it. A drawn course now stops where it first crosses the
drawing's own coast; when it reaches the shore at a slant it turns in its
last cell to meet the coast square on.
"""

from __future__ import annotations

import math
from typing import Any, Callable, Dict, Iterable, List, Optional

import numpy as np

#: The side, in drawing pixels, of the square the land a river drains must
#: cover before the river is drawn, within a system that is drawn. At 1x
#: (1,440 pixels across, about 1:110 million) a Full world draws channels
#: draining 70,000 km2 and more; at 4x every channel of a Full world is.
SPACING_PX = 10.0
#: The side, in drawing pixels, of the square a river system's whole basin
#: must cover before any of it is drawn: 1.1 million km2 at 1x, the dozen
#: or so great rivers Natural Earth's 1:110m set draws; 280,000 at 2x.
BASIN_PX = 40.0
#: The fewest river systems a drawing shows: however small it is, the basin
#: threshold is lowered to admit the largest six, as Natural Earth's 1:10m
#: set shows on a world map 1,024 pixels across. A Quick world's 1x sheet
#: and the World map's smallest level would otherwise show none or one.
LEAST_SYSTEMS = 6

#: A river the author drew (a reach's ``authored``) is drawn this many times
#: closer: a map shows it as if its land and its basin were this many times
#: as wide. Which rivers matter was their choice, and a map drawn river by
#: river keeps most of them on a world sheet and all of them soon after.
AUTHOR_CLOSER = 4.0

#: How far up a river the mouth may be redrawn, and how far past the end of
#: the course the coast is looked for, in simulation cells.
MOUTH_REACH_CELLS = 1.0
MOUTH_SEARCH_CELLS = 1.5
#: A drawn course that meets the coast more than this far from square on
#: (degrees from the coast's normal) has its last cell redrawn.
MOUTH_SLANT_DEG = 35.0


#: The same for a window of real detail (world/downscale.py), whose rivers
#: are solved on generated sub-grid ground with a channel at every 45 fine
#: cells of catchment: at the world's spacing every one of them was drawn,
#: a comb down every slope. Twice the world's old 12-pixel spacing draws
#: the rivers the window's ground organises, and the rills as the window is
#: zoomed further. A window has no basin threshold: it shows one region.
WINDOW_SPACING_PX = 24.0


def drawn_threshold_km2(km_per_px: float, spacing_px: Optional[float] = None) -> float:
    """The drainage area a river must reach to be drawn at this scale, with
    rivers ``spacing_px`` apart (``SPACING_PX`` unless given)."""
    spacing = SPACING_PX if spacing_px is None else float(spacing_px)
    return float(spacing * max(float(km_per_px), 0.0)) ** 2


def basin_threshold_km2(km_per_px: float) -> float:
    """The whole basin a river system must have to be drawn at this scale."""
    return drawn_threshold_km2(km_per_px, BASIN_PX)


def basin_field(basin_id: np.ndarray, drainage: np.ndarray) -> np.ndarray:
    """Each land cell's whole basin, in square kilometres: the most any cell
    of its drainage basin (``drainage_basin_id``, followed through open
    lakes to the sea or a closed one) drains. NaN off the basins."""
    ids = np.asarray(basin_id, dtype=np.int64).reshape(-1)
    area = np.asarray(drainage, dtype=float).reshape(-1)
    valid = ids > 0
    identities, inverse = np.unique(ids[valid], return_inverse=True)
    largest = np.zeros(identities.size)
    np.maximum.at(largest, inverse, area[valid])
    out = np.full(ids.shape, np.nan)
    out[valid] = largest[inverse]
    return out.reshape(np.shape(basin_id))


def reach_basin(reach: Dict[str, Any], basins: Optional[np.ndarray]) -> Optional[float]:
    """The whole basin a reach's system drains, if known: its saved
    ``basin_km2``, or read off a ``basin_field`` along its routed cells."""
    if "basin_km2" in reach:
        saved = reach["basin_km2"]
        return None if saved is None else float(saved)
    path = reach.get("path")
    if basins is None or path is None:
        return None
    flat = np.asarray(basins, dtype=float).reshape(-1)
    cells = np.asarray(path, dtype=np.int64)
    if cells.size == 0 or cells.max() >= flat.size or cells.min() < 0:
        return None
    known = flat[cells][np.isfinite(flat[cells])]
    return float(known.max()) if known.size else None


def basin_floor(basins: Iterable[Optional[float]], basin_km2: float) -> float:
    """``basin_km2``, lowered if need be to the ``LEAST_SYSTEMS``-th largest
    of the systems' ``basins`` (one each, or repeated per reach: a basin is
    told apart by its size), so that many are drawn."""
    known = sorted({float(value) for value in basins
                    if value is not None and math.isfinite(float(value))}, reverse=True)
    if not known:
        return float(basin_km2)
    return min(float(basin_km2), known[min(LEAST_SYSTEMS, len(known)) - 1])


def km_per_px(radius_km: float, drawing_width_px: float) -> float:
    """Kilometres per pixel along the equator of a whole-world drawing."""
    return 2.0 * math.pi * float(radius_km) / max(float(drawing_width_px), 1.0)


def paper_km_per_px(km_per_mm: float) -> float:
    """The kilometres per screen pixel (96 to the inch) a printed sheet of
    ``km_per_mm`` reads at, so paper keeps the screen's spacing."""
    return float(km_per_mm) * 25.4 / 96.0


def display_share(reach: Dict[str, Any]) -> float:
    """What a reach's drainage and basin count for when a map chooses its
    rivers: more for the author's own (``AUTHOR_CLOSER``)."""
    return AUTHOR_CLOSER ** 2 if reach.get("authored") else 1.0


def path_drainage(reach: Dict[str, Any], drainage: Optional[np.ndarray]) -> Optional[np.ndarray]:
    """The drainage area at each routed cell of a reach, if known."""
    if "path_drainage_km2" in reach:
        saved = reach["path_drainage_km2"]
        return None if saved is None else np.asarray(saved, dtype=float)
    path = reach.get("path")
    if drainage is None or path is None:
        return None
    flat = np.asarray(drainage, dtype=float).reshape(-1)
    cells = np.asarray(path, dtype=np.int64)
    if cells.size == 0 or cells.max() >= flat.size or cells.min() < 0:
        return None
    return flat[cells]


def point_drainage(reach: Dict[str, Any], count: int,
                   drainage: Optional[np.ndarray] = None) -> Optional[np.ndarray]:
    """The drainage at each of a course's ``count`` points: each leg reads
    the cell it leaves, as a running maximum down the reach. None where the
    drainage is unknown or the course does not sample its legs evenly."""
    area = path_drainage(reach, drainage)
    if area is None or area.size < 2 or count < 2:
        return None
    legs = area.size - 1
    samples = (count - 1) // legs
    if samples < 1 or samples * legs != count - 1:
        return None
    area = np.maximum.accumulate(area)
    return area[np.minimum(np.arange(count) // samples, legs)]


def drawn_reaches(reaches: Iterable[Dict[str, Any]], threshold_km2: float, *,
                  drainage: Optional[np.ndarray] = None,
                  basin_km2: float = 0.0,
                  basins: Optional[np.ndarray] = None) -> List[Dict[str, Any]]:
    """The reaches drawn at a threshold, each cut to the stretch above it.

    Given ``basin_km2``, a reach is drawn only if its system's whole basin
    (``reach_basin``, from ``basins`` where the reach does not say) reaches
    it, or is among the ``LEAST_SYSTEMS`` largest (``basin_floor``). A
    reach whose drainage or basin is unknown is not held back by it.
    Returned reaches are shallow copies; a cut one carries its shortened
    ``geometry_xy``.
    """
    from .hydrology_metrics import network_downstream

    reaches = list(reaches)
    threshold = float(threshold_km2)
    if threshold <= 0 and basin_km2 <= 0:
        return reaches
    shown = {}
    systems = [None if basin is None else basin * display_share(reach) for reach, basin in
               ((reach, reach_basin(reach, basins)) for reach in reaches)] if basin_km2 > 0.0 else []
    if systems:
        basin_km2 = basin_floor(systems, basin_km2)
    for index, reach in enumerate(reaches):
        if systems:
            basin = systems[index]
            if basin is not None and basin < basin_km2:
                continue
        area = path_drainage(reach, drainage)
        if area is None or area.size == 0 or threshold <= 0.0:
            shown[index] = reach
            continue
        # Drainage only grows downstream along a channel; a lake it passes
        # can dip it, so read it as its running maximum.
        area = np.maximum.accumulate(area) * display_share(reach)
        if area[-1] < threshold:
            continue
        first = int(np.argmax(area >= threshold))
        if first == 0:
            shown[index] = reach
            continue
        if first >= area.size - 1:
            continue
        geometry = reach.get("geometry_xy")
        if geometry is None:
            shown[index] = reach
            continue
        points = np.asarray(geometry, dtype=float)
        legs = area.size - 1
        samples = (len(points) - 1) // legs if legs else 0
        if samples < 1 or samples * legs != len(points) - 1:
            shown[index] = reach
            continue
        cut = dict(reach)
        cut["geometry_xy"] = points[first * samples:]
        # Its own feeders are not drawn, so it starts narrow.
        cut["upstream_reaches"] = []
        shown[index] = cut
    # An open lake can restart the drainage count, and a diversion can
    # split it. Once a feeder is visible, draw the connected outlet from
    # its actual start even if its local area alone would hide or trim it.
    by_id = {int(row["id"]): index for index, row in enumerate(reaches) if "id" in row}
    pending = list(shown)
    followed = set()
    while pending:
        index = pending.pop()
        if index in followed:
            continue
        followed.add(index)
        onward = by_id.get(network_downstream(reaches[index]))
        if onward is not None:
            shown[onward] = reaches[onward]
            pending.append(onward)
    return [shown[index] for index in range(len(reaches)) if index in shown]


def reaches_at(reaches: Iterable[Dict[str, Any]], km_per_px: float, *,
               drainage: Optional[np.ndarray] = None,
               basins: Optional[np.ndarray] = None) -> List[Dict[str, Any]]:
    """The reaches a drawing of ``km_per_px`` draws: both thresholds at its
    scale (``drawn_reaches``). Every reach when the scale is not known."""
    return drawn_reaches(reaches, drawn_threshold_km2(km_per_px), drainage=drainage,
                         basin_km2=basin_threshold_km2(km_per_px), basins=basins)


def drawn_lines(arrays: Dict[str, np.ndarray], km_per_px: float, *, spacing_px: Optional[float] = None) -> np.ndarray:
    """Which reaches of a frame's own reach graph (world/continent_hydrology
    ``reach_graph``) a drawing of ``km_per_px`` draws, by both thresholds.

    The graph keeps each reach's drainage at its last cell and the reach it
    runs on into, so a reach is drawn whole once it has gathered enough
    water, and a system's basin is the most its reaches gather down to where
    it leaves the rivers (the sea, a lake, a sink or the frame's edge).
    """
    drainage = np.asarray(arrays["reach_drainage_km2"], dtype=float)
    downstream = np.asarray(arrays["reach_downstream"], dtype=np.int64)
    count = drainage.size
    basin = np.full(count, -1.0)
    for start in range(count):
        walk = []
        cursor = start
        while 0 <= cursor < count and basin[cursor] < 0 and cursor not in walk:
            walk.append(cursor)
            cursor = int(downstream[cursor])
        largest = basin[cursor] if 0 <= cursor < count and basin[cursor] >= 0 else 0.0
        for step in reversed(walk):
            largest = max(largest, float(drainage[step]))
        for step in walk:
            basin[step] = largest
    least = basin_floor(basin, basin_threshold_km2(km_per_px))
    shown = (drainage >= drawn_threshold_km2(km_per_px, spacing_px)) & (basin >= least)
    for start in np.flatnonzero(shown):
        cursor = int(downstream[start])
        while 0 <= cursor < count and not shown[cursor]:
            shown[cursor] = True
            cursor = int(downstream[cursor])
    return shown


def through_hidden_lakes(reaches: Iterable[Dict[str, Any]], *, cell: float,
                         shown_water: Callable[[np.ndarray], np.ndarray],
                         is_sea: Optional[Callable[[np.ndarray], np.ndarray]] = None,
                         width: Optional[float] = None) -> List[Dict[str, Any]]:
    """Drawn reaches carried across the lakes the drawing hides.

    A channel stops at a lake's shore and the river leaving the lake starts
    at its outlet; a map that does not paint a small lake (world/lake_display)
    showed a river ending on open ground and another beginning a few cells
    on. Each reach whose water runs on through such a lake
    (``lake_outlet_reach``) to a reach that is drawn is joined to it, as a
    printed map draws a river through a lake too small to show. The join is
    the reach's own ``lake_crossing_xy`` where its course carries one
    (world/river_course.py ``lake_crossing``: across the lake's cells and
    down the ground below its outlet, never over a ridge); a reach that
    carries none is joined by a curve leaving along its own last leg and
    arriving along the outlet reach's first, up to ``BRIDGE_MAX_CELLS``. A
    join that meets a lake the drawing shows ends there: the river runs on
    through the hidden lake to the lake drawn below it (one that meets it
    within ``SHOWN_WATER_NEAR_CELLS`` of the shore is the river entering a
    lake the drawing shows, and is not joined). A join that would cross the
    sea is left out.

    ``reaches`` are the reaches drawn, with ``geometry_xy`` in drawing
    units; ``cell`` is the drawing units of one simulation cell; the two
    callables say which points are drawn standing water and sea. ``width``,
    the drawing's width, lets a join cross the seam. Returned reaches are
    shallow copies where joined (``through_hidden_lake``).
    """
    rows = list(reaches)
    by_id = {int(reach.get("id", index)): reach for index, reach in enumerate(rows)}
    out = []
    for reach in rows:
        if "lake_outflow_into" in reach and not _lake_shown(reach, cell, shown_water, width):
            # A lake's own short outflow to the river it joins
            # (world/river_course.py ``lake_outflow_reaches``) is left out
            # with the lake: it would be a spur off the river to nothing.
            continue
        target = by_id.get(int(reach.get("lake_outlet_reach", -1)))
        bridge = None
        if target is not None and target is not reach:
            if "lake_crossing_xy" in reach:
                bridge = _crossing_bridge(reach.get("geometry_xy"), target.get("geometry_xy"),
                                          reach["lake_crossing_xy"], cell, shown_water,
                                          is_sea, width)
            else:
                bridge = _lake_bridge(reach.get("geometry_xy"), target.get("geometry_xy"),
                                      cell, shown_water, is_sea, width)
        if bridge is None:
            out.append(reach)
            continue
        points = np.asarray(reach["geometry_xy"], dtype=float)
        out.append(dict(reach, geometry_xy=np.vstack([points, bridge]),
                        through_hidden_lake=True))
    return out


def _lake_shown(reach: Dict[str, Any], cell: float,
                shown_water: Callable[[np.ndarray], np.ndarray],
                width: Optional[float]) -> bool:
    """Whether a drawing paints the lake a lake's outflow reach leaves: its
    path's first cell, the lake's. Shown where the drawing's width is not
    known, which leaves its simulation cells unknown too."""
    path = reach.get("path")
    if path is None or not width or cell <= 0.0 or len(path) < 1:
        return True
    columns = int(round(float(width) / float(cell)))
    row, column = divmod(int(path[0]), max(columns, 1))
    centre = np.array([[(column + 0.5) * cell, (row + 0.5) * cell]], dtype=float)
    return bool(np.asarray(shown_water(centre), dtype=bool)[0])


#: The longest join, in simulation cells, across a lake a drawing hides. A
#: hidden lake is small (under 24,000 km2 on a balanced map), so its inlet
#: and outlet lie a few cells apart.
BRIDGE_MAX_CELLS = 12.0
#: A join meeting drawn water within this many simulation cells of where it
#: starts is a river entering a lake the drawing shows: it is not joined.
SHOWN_WATER_NEAR_CELLS = 1.0


def _to_water(bridge, start, cell, shown_water, is_sea, width):
    """``bridge`` (drawing units, from ``start``) up to the first point the
    drawing paints as standing water, that point kept, so the river reaches
    the lake drawn below a hidden one; the whole bridge where it meets none;
    None where it meets water within ``SHOWN_WATER_NEAR_CELLS`` of
    ``start`` (the river enters a lake the drawing shows) or crosses the
    sea before it."""
    probe = bridge.copy()
    if width:
        probe[:, 0] = np.mod(probe[:, 0], width)
    wet = np.asarray(shown_water(probe), dtype=bool)
    sea = (np.asarray(is_sea(probe), dtype=bool) if is_sea is not None
           else np.zeros(len(probe), dtype=bool))
    if not wet.any():
        return None if sea.any() else (probe if width else bridge)
    first = int(np.flatnonzero(wet)[0])
    if sea[:first + 1].any():
        return None
    steps = np.linalg.norm(np.diff(np.vstack([start, bridge[:first + 1]]), axis=0), axis=1)
    if first < 1 or float(steps.sum()) <= SHOWN_WATER_NEAR_CELLS * cell:
        return None
    return (probe if width else bridge)[:first + 1]


def _lake_bridge(own, onward, cell, shown_water, is_sea, width):
    """The points joining the end of ``own`` to the start of ``onward``,
    the end excluded and the start included, or None."""
    if own is None or onward is None or len(own) < 2 or len(onward) < 2 or cell <= 0.0:
        return None
    own = np.asarray(own, dtype=float)
    onward = np.asarray(onward, dtype=float)
    start, end = own[-1], onward[0].copy()
    if width:
        end[0] += width * round((start[0] - end[0]) / width)
    span = float(np.linalg.norm(end - start))
    if span <= 1e-9:
        return None
    if span > BRIDGE_MAX_CELLS * cell:
        return None
    leaving = own[-1] - own[-2]
    arriving = onward[1] - onward[0]
    if width:
        leaving[0] -= width * round(leaving[0] / width)
        arriving[0] -= width * round(arriving[0] / width)
    leaving_norm = float(np.linalg.norm(leaving))
    arriving_norm = float(np.linalg.norm(arriving))
    if leaving_norm <= 1e-9 or arriving_norm <= 1e-9:
        return None
    count = max(4, int(math.ceil(6.0 * span / cell)))
    bridge = _hermite(start, leaving / leaving_norm * span, end,
                      arriving / arriving_norm * span, count)
    return _to_water(bridge, start, cell, shown_water, is_sea, width)


def _crossing_bridge(own, onward, crossing, cell, shown_water, is_sea, width):
    """A reach's saved crossing (``lake_crossing_xy``) as the points joining
    the end of ``own`` to the start of ``onward``, the end excluded and the
    start included, or None. The crossing was drawn between the two courses
    whole; where the drawing cut the leaving reach's upper course, the join
    runs on to where its drawn course now starts."""
    if own is None or onward is None or crossing is None or cell <= 0.0:
        return None
    own = np.asarray(own, dtype=float)
    onward = np.asarray(onward, dtype=float)
    path = np.asarray(crossing, dtype=float)
    if len(own) < 1 or len(onward) < 1 or len(path) < 2:
        return None
    path = path.copy()
    if width:
        path[:, 0] += width * round((own[-1, 0] - path[0, 0]) / width)
    if float(np.linalg.norm(path[0] - own[-1])) > 0.5 * cell:
        return None
    end = onward[0].copy()
    if width:
        end[0] += width * round((path[-1, 0] - end[0]) / width)
    bridge = path[1:]
    gap = float(np.linalg.norm(bridge[-1] - end))
    if gap > 1.5 * cell:
        return None
    if gap > 1e-6:
        bridge = np.vstack([bridge, end])
    return _to_water(bridge, path[0], cell, shown_water, is_sea, width)


def ends_in_sea(reach: Dict[str, Any], land: Optional[np.ndarray]) -> bool:
    """Whether the routing ends a reach in the sea: its last cell is not
    land. A saved reach says so itself (``ends_in_sea``)."""
    if "ends_in_sea" in reach:
        return bool(reach["ends_in_sea"])
    path = reach.get("path")
    if land is None or path is None or len(path) < 2:
        return False
    flat = np.asarray(land, dtype=bool).reshape(-1)
    last = int(np.asarray(path, dtype=np.int64)[-1])
    return 0 <= last < flat.size and not bool(flat[last])


def mask_sea(land: np.ndarray) -> Callable[[np.ndarray], np.ndarray]:
    """Whether points (drawing units, one pixel of ``land`` each) are sea."""
    land = np.asarray(land, dtype=bool)
    height, width = land.shape

    def is_sea(points: np.ndarray) -> np.ndarray:
        points = np.asarray(points, dtype=float).reshape(-1, 2)
        rows = np.clip(np.floor(points[:, 1]).astype(np.int64), 0, height - 1)
        columns = np.mod(np.floor(points[:, 0]).astype(np.int64), width)
        return ~land[rows, columns]

    return is_sea


def heights_sea(signed: np.ndarray) -> Callable[[np.ndarray], np.ndarray]:
    """Whether points (cell units) are sea where the coast is drawn from the
    land-signed heights, bilinear between cell centres (the map's tiles)."""
    field = np.asarray(signed, dtype=float)
    height, width = field.shape

    def is_sea(points: np.ndarray) -> np.ndarray:
        if isinstance(points, np.ndarray) and points.shape == (2,):
            # One point, as a coast crossing's bisection asks for ten at a
            # time (2,700 reaches at Quick): the same sums in Python floats,
            # without the dozen array calls around them.
            px, py = float(points[0]), float(points[1])
            if math.isfinite(px) and math.isfinite(py):
                x, y = px - 0.5, py - 0.5
                x0, y0 = math.floor(x), math.floor(y)
                fx, fy = x - x0, y - y0
                top, bottom = min(max(y0, 0), height - 1), min(max(y0 + 1, 0), height - 1)
                left, right = x0 % width, (x0 + 1) % width
                value = ((field[top, left] * (1 - fx) + field[top, right] * fx) * (1 - fy)
                         + (field[bottom, left] * (1 - fx) + field[bottom, right] * fx) * fy)
                return np.array([value <= 0.0])
        points = np.asarray(points, dtype=float).reshape(-1, 2)
        x = points[:, 0] - 0.5
        y = points[:, 1] - 0.5
        x0, y0 = np.floor(x).astype(np.int64), np.floor(y).astype(np.int64)
        fx, fy = x - x0, y - y0
        top, bottom = np.clip(y0, 0, height - 1), np.clip(y0 + 1, 0, height - 1)
        left, right = np.mod(x0, width), np.mod(x0 + 1, width)
        value = ((field[top, left] * (1 - fx) + field[top, right] * fx) * (1 - fy)
                 + (field[bottom, left] * (1 - fx) + field[bottom, right] * fx) * fy)
        return value <= 0.0

    return is_sea


def _crossing(a: np.ndarray, b: np.ndarray, is_sea) -> np.ndarray:
    """The point between dry ``a`` and wet ``b`` where the coast lies."""
    low, high = 0.0, 1.0
    for _ in range(10):
        middle = 0.5 * (low + high)
        if is_sea(a + (b - a) * middle)[0]:
            high = middle
        else:
            low = middle
    return a + (b - a) * high


def _coast_normal(point: np.ndarray, is_sea, radius: float) -> Optional[np.ndarray]:
    """The direction from land to sea at a point on the coast."""
    angles = np.linspace(0.0, 2.0 * math.pi, 24, endpoint=False)
    ring = np.column_stack((np.cos(angles), np.sin(angles)))
    wet = is_sea(point + ring * radius)
    if wet.all() or not wet.any():
        return None
    vector = (ring * np.where(wet, 1.0, -1.0)[:, None]).sum(axis=0)
    norm = float(np.linalg.norm(vector))
    return vector / norm if norm > 1e-9 else None


def _hermite(p0, m0, p1, m1, count):
    t = np.linspace(0.0, 1.0, count + 1)[1:, None]
    t2, t3 = t * t, t * t * t
    return ((2 * t3 - 3 * t2 + 1) * p0 + (t3 - 2 * t2 + t) * m0
            + (-2 * t3 + 3 * t2) * p1 + (t3 - t2) * m1)


def _march(origin: np.ndarray, direction: np.ndarray, is_sea, cell: float):
    """The first coast crossing from ``origin`` along ``direction``, within
    ``MOUTH_SEARCH_CELLS``, or None."""
    step = direction * cell * 0.1
    probe = np.asarray(origin, dtype=float).copy()
    for _ in range(int(MOUTH_SEARCH_CELLS * 10)):
        ahead = probe + step
        if is_sea(ahead)[0]:
            return _crossing(probe, ahead, is_sea)
        probe = ahead
    return None


def _onto_land(points: np.ndarray, wet: np.ndarray, is_sea, cell: float) -> np.ndarray:
    """Points over the drawn sea moved inland onto the nearest drawn land.

    The coast a denser drawing draws from the heights runs close inside a
    low shore cell, and a river routed along that cell sat on it. Each such
    point steps away from the sea, up to half a cell; one with no land that
    near stays where it is.
    """
    out = points.copy()
    for index in np.flatnonzero(wet):
        normal = _coast_normal(out[index], is_sea, 0.5 * cell)
        if normal is None:
            continue
        for k in range(1, 11):
            trial = out[index] - normal * cell * 0.05 * k
            if not is_sea(trial)[0]:
                out[index] = trial - normal * cell * 0.05
                break
    return out


def _square_on(course: np.ndarray, is_sea, cell: float) -> np.ndarray:
    """A course ending on the coast, its last cell turned to meet the coast
    square on when it arrives at a slant."""
    end = course[-1]
    lengths = np.linalg.norm(np.diff(course, axis=0), axis=1)
    back = np.cumsum(lengths[::-1])
    steps = int(np.searchsorted(back, MOUTH_REACH_CELLS * cell)) + 1
    start = max(0, len(course) - 1 - steps)
    origin = course[start]
    arrival = end - origin
    distance = float(np.linalg.norm(arrival))
    normal = _coast_normal(end, is_sea, 0.75 * cell)
    if normal is None or distance <= 1e-9:
        return course
    slant = math.degrees(math.acos(float(np.clip(np.dot(arrival / distance, normal), -1.0, 1.0))))
    if slant <= MOUTH_SLANT_DEG:
        return course
    leaving = course[start + 1] - origin
    leaving_norm = float(np.linalg.norm(leaving))
    if leaving_norm <= 1e-9:
        return course
    count = max(4, len(course) - 1 - start)
    # Square on from the point up the river; failing that, halfway between
    # square on and the way it was going.
    halfway = normal + arrival / distance
    for direction in (normal, halfway / max(float(np.linalg.norm(halfway)), 1e-9)):
        target = _march(origin, direction, is_sea, cell)
        if target is None:
            continue
        span = float(np.linalg.norm(target - origin))
        if span <= 1e-9:
            continue
        bend = _hermite(origin, leaving / leaving_norm * span, target, direction * span, count)
        if not is_sea(bend[:-1]).any():
            return np.vstack([course[: start + 1], bend])
    return course


def meet_the_sea(points: np.ndarray, is_sea, cell: float, *,
                 mouth: bool, width: Optional[float] = None) -> np.ndarray:
    """A drawn course kept on the drawing's land and ended at its coast.

    ``points`` are in drawing units, ``cell`` the drawing units of one
    simulation cell. ``mouth`` says the routing ends this reach in the sea:
    the course stops where it first crosses the coast for good, or is
    carried on to a coast drawn beyond its last point, and its last cell
    meets the coast square on. A course that never touches the sea, and is
    no mouth, is returned as it is. ``width``, the drawing's width, says the
    course wraps round the world: it is followed across the seam and
    returned wrapped.
    """
    points = np.asarray(points, dtype=float)
    if len(points) < 2 or cell <= 0.0:
        return points
    if width:
        points = points.copy()
        jumps = np.diff(points[:, 0])
        shift = np.where(jumps > width / 2, -width, np.where(jumps < -width / 2, width, 0.0))
        points[1:, 0] += np.cumsum(shift)
        drawn = _meet_the_sea(points, is_sea, cell, mouth)
        drawn[:, 0] = np.mod(drawn[:, 0], width)
        return drawn
    return _meet_the_sea(points, is_sea, cell, mouth)


def _meet_the_sea(points: np.ndarray, is_sea, cell: float, mouth: bool) -> np.ndarray:
    wet = is_sea(points)
    if not wet.any() and not mouth:
        return points
    # The final run over water is the mouth; anything wetter before it is a
    # course the drawn coast crept over.
    final = len(points)
    while final > 0 and wet[final - 1]:
        final -= 1
    if final == 0:
        return points
    if wet[:final].any():
        points = np.vstack([_onto_land(points[:final], wet[:final], is_sea, cell),
                            points[final:]])
    if final < len(points):
        course = np.vstack([points[:final],
                            _crossing(points[final - 1], points[final], is_sea)])
    elif mouth:
        # The drawn coast lies past the routed sea cell's centre: carry the
        # river on along its last leg to it.
        tangent = points[-1] - points[-2]
        norm = float(np.linalg.norm(tangent))
        target = _march(points[-1], tangent / norm, is_sea, cell) if norm > 1e-9 else None
        if target is None:
            return points
        course = np.vstack([points, target])
    else:
        return points
    return _square_on(course, is_sea, cell) if mouth else course
