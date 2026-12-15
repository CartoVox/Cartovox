"""Moved islands: a landmass picked up and set down somewhere else on the sphere.

The owner asked to "select any island and move it around in the world". One
record in the edit list does it (``mode: "island_move"`` in
``elevation_nudges``), in its place in the history like any brush:

- **What moves.** The cells inside the outline the Sculptor traced round the
  landmass (``polygon``, latitude and longitude, so the record survives a
  rebuild and a change of resolution), plus any land touching them within
  :data:`FRINGE_STEPS` cells (a coast the outline cut), plus the sea floor
  round it out to :data:`SHELF_KM` through the sea -- the island's shelf --
  fading from all of it at the coast to none of it at the far edge. Another
  island's land is never crossed, so a neighbour stays where it is.
- **Where it goes.** One rotation of the sphere: the one that carries the
  source centre to the target centre along their great circle, then turns
  the island about the target centre by ``rotation_deg`` (clockwise on the
  map). A rotation keeps every distance and angle on the sphere, so the
  island keeps its shape and its true size wherever it lands -- near a pole,
  over one, or across the date line -- with none of the stretching a shift
  in latitude and longitude would give it.
- **A landmass all the way round the world** (``wraps``: a band round the
  planet, or a cap over a pole) has no middle to carry along a great
  circle. Its outline is the band between its north and south sides, a row
  of corners along the pole where it reaches one
  (world/region_island_moves.py ``_band_outline``), and it moves by a shift
  (:class:`Placement`): east or west a roll of the sphere about its axis,
  which keeps it exactly, north or south by the same latitude everywhere.
  It is not turned.
- **The old site.** Lowered to the sea floor round it: every cell the island
  and its shelf covered takes the inverse-distance mean of the sea cells
  just outside (:data:`RING_SAMPLES` of them), never shallower than
  :data:`FILL_CEILING_M`, blended over the shelf band exactly as the shelf
  was taken, so there is no pit and no ridge where it stood.
- **The new site.** Each cell there reads the island's ground (and how much
  of it is the island) at the matching point of the old site, between the
  four nearest cells, and rises toward it. Ground already higher stays: an
  island set down on land merges with it.

The rebuild applies it before the climate, so the island's climate, rivers,
biomes, towns and names are the ones its new latitude gives. Names, towns,
story pins and built islands on it follow it (:func:`follow`): the places the
previous build saved are carried through the same rotation, so name
continuity finds them where they now stand.

The browser's sculpt engine (web/sculpt-engine.js ``applyIslandMove``) is the
same arithmetic, so the Sculptor shows the island where the rebuild will put
it; tests/test_sculpt_engine_parity.py holds them together.

Nothing here reads or writes a world directory except :func:`follow` and
:func:`write_applied`.
"""

from __future__ import annotations

import json
import math
import os
from typing import Any, Dict, Iterable, List, Mapping, Optional, Tuple

import numpy as np

from .edit_schema import enabled_operations

MODE = "island_move"
#: The most corners an outline may have.
MAX_CORNERS = 400
#: How far the island's shelf reaches into the sea round it.
SHELF_KM = 120.0
#: The shelf band, in cells, at least and at most.
MIN_SHELF_CELLS = 2
MAX_SHELF_CELLS = 12
#: Land touching the outline within this many cells is the island's own
#: coast, which the outline cut.
FRINGE_STEPS = 2
#: Sea cells round the old site the floor is interpolated from.
RING_SAMPLES = 128
#: The old site is sea at least this deep.
FILL_CEILING_M = -10.0
#: With no sea round it at all (a world of one landmass), this deep.
EMPTY_FLOOR_M = -200.0
#: Which moves the saved world's places were last carried through.
APPLIED_FILE = "island_moves.json"


def is_island_move(operation: Any) -> bool:
    return isinstance(operation, Mapping) and str(operation.get("mode") or "") == MODE


def _point(raw: Any, what: str) -> Tuple[float, float]:
    try:
        lat, lon = float(raw["lat"]), float(raw["lon"])
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError(f"A moved island needs a {what} latitude and longitude") from exc
    if not (math.isfinite(lat) and -90.0 <= lat <= 90.0
            and math.isfinite(lon) and -180.0 <= lon <= 180.0):
        raise ValueError(f"The moved island's {what} must lie at latitude -90 to 90 "
                         "and longitude -180 to 180")
    return lat, lon


def _corners(points: Any) -> List[Tuple[float, float]]:
    """The outline's corners, longitudes unwrapped from the first."""
    if not isinstance(points, list) or not 3 <= len(points) <= MAX_CORNERS:
        raise ValueError(f"A moved island's outline needs 3 to {MAX_CORNERS} corners")
    corners = [_point(point, "outline corner") for point in points]
    unwrapped = [corners[0]]
    for lat, lon in corners[1:]:
        step = lon - unwrapped[-1][1]
        while step > 180.0:
            step -= 360.0
        while step < -180.0:
            step += 360.0
        unwrapped.append((lat, unwrapped[-1][1] + step))
    closing = corners[0][1] - unwrapped[-1][1]
    while closing > 180.0:
        closing -= 360.0
    while closing < -180.0:
        closing += 360.0
    if abs(unwrapped[-1][1] + closing - unwrapped[0][1]) > 1e-9:
        raise ValueError("A landmass that reaches round a pole cannot be moved as one piece")
    return unwrapped


def rotation_deg(operation: Mapping[str, Any]) -> float:
    try:
        value = float(operation.get("rotation_deg") or 0.0)
    except (TypeError, ValueError) as exc:
        raise ValueError("A moved island's turn must be a number of degrees") from exc
    if not math.isfinite(value):
        raise ValueError("A moved island's turn must be a number of degrees")
    return value


def validate(operation: Mapping[str, Any]) -> Dict[str, Any]:
    """Its outline (unwrapped), source and target centres, turn and whether
    it reaches all the way round the world (``wraps``), or ``ValueError``."""
    if not is_island_move(operation):
        raise ValueError("Not a moved island")
    params = {"corners": _corners(operation.get("polygon")),
              "source": _point(operation.get("source"), "source"),
              "target": _point(operation.get("target"), "target"),
              "rotation_deg": rotation_deg(operation),
              "wraps": bool(operation.get("wraps"))}
    if "family_selection" in operation:
        from .island_families import validate as validate_selection
        validate_selection(operation["family_selection"])
        params["family_selection"] = operation["family_selection"]
    if params["wraps"] and params["rotation_deg"]:
        raise ValueError("A landmass that reaches all the way round the world moves north, "
                         "south, east or west; it cannot be turned")
    return params


class Placement:
    """Where a move carries a point: one rotation of the sphere
    (:func:`rotation`), or for a landmass that reaches all the way round the
    world (``wraps``) a shift: east or west a roll of the sphere about its
    axis, north or south by the same latitude everywhere, so the band keeps
    every longitude it held."""

    def __init__(self, params: Mapping[str, Any]):
        self.wraps = bool(params.get("wraps"))
        source, target = params["source"], params["target"]
        self.shift = (float(target[0]) - float(source[0]), float(target[1]) - float(source[1]))
        self.matrix = None if self.wraps else rotation(source, target, params["rotation_deg"])

    def forward(self, lat: float, lon: float) -> Tuple[float, float]:
        if self.wraps:
            return (max(-90.0, min(90.0, lat + self.shift[0])),
                    _wrap_lon(lon + self.shift[1]))
        return move_point(self.matrix, lat, lon)

    def back(self, lat: float, lon: float) -> Tuple[float, float]:
        if self.wraps:
            return (max(-90.0, min(90.0, lat - self.shift[0])),
                    _wrap_lon(lon - self.shift[1]))
        return move_point(self.matrix, lat, lon, inverse=True)


def _wrap_lon(lon: float) -> float:
    return lon - 360.0 * math.floor((lon + 180.0) / 360.0)


def unit(lat: float, lon: float) -> np.ndarray:
    a, b = math.radians(lat), math.radians(lon)
    return np.array([math.cos(a) * math.cos(b), math.cos(a) * math.sin(b), math.sin(a)])


def _rodrigues(axis: np.ndarray, cos_t: float, sin_t: float) -> np.ndarray:
    x, y, z = (float(v) for v in axis)
    one = 1.0 - cos_t
    return np.array([
        [cos_t + x * x * one, x * y * one - z * sin_t, x * z * one + y * sin_t],
        [y * x * one + z * sin_t, cos_t + y * y * one, y * z * one - x * sin_t],
        [z * x * one - y * sin_t, z * y * one + x * sin_t, cos_t + z * z * one],
    ])


def rotation(source: Tuple[float, float], target: Tuple[float, float],
             turn_deg: float = 0.0) -> np.ndarray:
    """The 3x3 rotation carrying the source centre to the target centre along
    their great circle, then turning ``turn_deg`` clockwise (seen on the map,
    north up) about the target centre."""
    s = unit(*source)
    t = unit(*target)
    cross = np.cross(s, t)
    sin_t = float(np.sqrt(np.dot(cross, cross)))
    cos_t = float(np.clip(np.dot(s, t), -1.0, 1.0))
    if sin_t > 1e-12:
        carry = _rodrigues(cross / sin_t, cos_t, sin_t)
    elif cos_t > 0.0:
        carry = np.eye(3)
    else:
        # Antipodal: any great circle through both will do; this one is fixed.
        axis = np.cross(s, np.array([0.0, 0.0, 1.0]))
        if float(np.dot(axis, axis)) < 1e-18:
            axis = np.cross(s, np.array([1.0, 0.0, 0.0]))
        carry = _rodrigues(axis / float(np.sqrt(np.dot(axis, axis))), -1.0, 0.0)
    angle = -math.radians(turn_deg)
    turn = _rodrigues(t, math.cos(angle), math.sin(angle))
    return turn @ carry


def move_point(matrix: np.ndarray, lat: float, lon: float, inverse: bool = False
               ) -> Tuple[float, float]:
    v = unit(lat, lon)
    p = (v @ matrix) if inverse else (matrix @ v)
    return (math.degrees(math.asin(max(-1.0, min(1.0, float(p[2]))))),
            math.degrees(math.atan2(float(p[1]), float(p[0]))))


def inside(corners: List[Tuple[float, float]], lat: float, lon: float) -> bool:
    """Whether a point lies inside the outline (even-odd, in latitude and
    longitude, as world/terrain_protection.polygon_mask reads a cell)."""
    west = min(x for _, x in corners)
    east = max(x for _, x in corners)
    for winding in range(math.ceil((west - lon) / 360), math.floor((east - lon) / 360) + 1):
        x = lon + 360 * winding
        hit = False
        j = len(corners) - 1
        for i in range(len(corners)):
            yi, xi = corners[i]
            yj, xj = corners[j]
            if (yi > lat) != (yj > lat):
                if x < (xj - xi) * (lat - yi) / (yj - yi) + xi:
                    hit = not hit
            j = i
        if hit:
            return True
    return False


def shelf_cells(grid) -> int:
    # Rounded half up, as the browser's Math.round does.
    cells = int(math.floor(SHELF_KM / grid.dlat_km + 0.5))
    return int(min(MAX_SHELF_CELLS, max(MIN_SHELF_CELLS, cells)))


def _grow(mask: np.ndarray) -> np.ndarray:
    """``mask`` and its eight neighbours; longitude wraps, the poles do not."""
    grown = mask.copy()
    grown[1:, :] |= mask[:-1, :]
    grown[:-1, :] |= mask[1:, :]
    return grown | np.roll(grown, 1, axis=1) | np.roll(grown, -1, axis=1)


def _land(grid, elevation: np.ndarray) -> np.ndarray:
    """The world's land on ``elevation`` (world/sea_basins.land_mask): ground
    above the datum and every hollow below it the sea does not reach. A dry
    hollow below sea level is the island's as the land round it is; read as
    sea it could not be picked up and was left behind when the island moved
    (web/sculpt-engine.js landOf)."""
    from .sea_basins import land_mask
    return land_mask(grid, elevation)


def footprint(grid, elevation: np.ndarray, corners: List[Tuple[float, float]],
              land: Optional[np.ndarray] = None, *, selection=None, family=None) -> Tuple[np.ndarray, np.ndarray]:
    """(weight, reached): how much of each cell is the island, 1 on the island
    and fading to 0 across its shelf, and every cell with any of it.
    ``land``: :func:`_land` of ``elevation``, worked out if not given."""
    from .terrain_protection import polygon_mask
    land = _land(grid, elevation) if land is None else land
    if selection:
        from .island_families import selected
        region = selected(grid, selection, family) & land
    else:
        region = polygon_mask(grid, corners)
    frontier = region
    for _ in range(0 if selection else FRINGE_STEPS):
        added = _grow(frontier) & land & ~region
        if not added.any():
            break
        region = region | added
        frontier = added
    steps = shelf_cells(grid)
    level = np.zeros(region.shape, dtype=np.int32)
    reached = region.copy()
    frontier = region
    for k in range(1, steps + 1):
        added = _grow(frontier) & ~land & ~reached
        if not added.any():
            break
        level[added] = k
        reached |= added
        frontier = added
    weight = region.astype(np.float64)
    band = level > 0
    s = 1.0 - level[band] / float(steps + 1)
    weight[band] = s * s * (3.0 - 2.0 * s)
    return weight, reached


def _sea_floor(grid, elevation: np.ndarray, reached: np.ndarray,
               land: np.ndarray) -> np.ndarray:
    """The floor under the old site, interpolated from the sea round it."""
    ring = _grow(reached) & ~reached & ~land
    cells = np.flatnonzero(reached)
    indices = np.flatnonzero(ring)
    count = len(indices)
    if not count:
        return np.full(len(cells), EMPTY_FLOOR_M)
    samples = min(count, RING_SAMPLES)
    picked = indices[(np.arange(samples, dtype=np.int64) * count) // samples]
    xyz = grid.xyz.reshape(-1, 3)
    ring_xyz = xyz[picked]
    ring_z = elevation.reshape(-1)[picked]
    out = np.empty(len(cells))
    for start in range(0, len(cells), 8192):
        here = xyz[cells[start:start + 8192]]
        diff = here[:, None, :] - ring_xyz[None, :, :]
        d2 = diff[:, :, 0] ** 2 + diff[:, :, 1] ** 2 + diff[:, :, 2] ** 2
        weights = 1.0 / (d2 + 1e-12)
        out[start:start + 8192] = (weights * ring_z).sum(axis=1) / weights.sum(axis=1)
    return np.minimum(out, FILL_CEILING_M)


def _corners_of(field: np.ndarray, rows: np.ndarray, cols: np.ndarray):
    """The four cells round each point and their bilinear weights."""
    h, w = field.shape
    r0 = np.floor(rows)
    tr = rows - r0
    c0 = np.floor(cols)
    tc = cols - c0
    ra = np.clip(r0, 0, h - 1).astype(np.int64)
    rb = np.clip(r0 + 1, 0, h - 1).astype(np.int64)
    ca = np.mod(c0, w).astype(np.int64)
    cb = np.mod(c0 + 1, w).astype(np.int64)
    return ([(ra, ca), (ra, cb), (rb, ca), (rb, cb)],
            [(1.0 - tr) * (1.0 - tc), (1.0 - tr) * tc, tr * (1.0 - tc), tr * tc])


def _bilinear(field: np.ndarray, rows: np.ndarray, cols: np.ndarray) -> np.ndarray:
    cells, weights = _corners_of(field, rows, cols)
    return sum(k * field[cell] for cell, k in zip(cells, weights))


def _ground(field: np.ndarray, island: np.ndarray, rows: np.ndarray, cols: np.ndarray
            ) -> Tuple[np.ndarray, np.ndarray]:
    """(ground, on the island) between the four nearest cells, coast kept.

    Plain bilinear sampling mixes a shore cell with the shelf beside it and
    drowns half a cell of coast all round: a small island shrank by a third.
    So a point is on the island where the island's land holds at least half
    of the weight, and then reads only that land among its four cells (off
    it, only the rest): the coast is the half-way line between land and sea
    cells, as a contour of the land is, and the relief is smooth on either
    side of it. Land that is not the island's (a neighbour beyond the shelf)
    never counts as the island.
    """
    cells, weights = _corners_of(field, rows, cols)
    values = [field[cell] for cell in cells]
    marks = [island[cell] for cell in cells]
    land_weight = sum(k * m for m, k in zip(marks, weights))
    land_sum = sum(k * v * m for v, m, k in zip(values, marks, weights))
    rest_sum = sum(k * v * ~m for v, m, k in zip(values, marks, weights))
    on_land = land_weight >= 0.5
    with np.errstate(divide="ignore", invalid="ignore"):
        land = land_sum / land_weight
        rest = rest_sum / (1.0 - land_weight)
    return np.where(on_land, land, rest), on_land


def apply(grid, out: np.ndarray, operation: Mapping[str, Any], holds=None,
          landings: Optional[list] = None, *, family=None) -> np.ndarray:
    """Move the island in ``out`` (in place); returns the cells changed.

    ``holds`` are (mask, values) pairs of whole-grid arrays, the ground kept
    areas and built ground hold at their heights. The island takes the held
    ground standing on it along (:func:`_ride`). ``landings``, a list, is
    given (cells, source cells): each cell of the island's land at the new
    site and the cell it came from, for the crust to follow it
    (:func:`carry_crust`).
    """
    params = validate(operation)
    before = out.copy()
    land = _land(grid, before)
    selection = params.get("family_selection")
    weight, reached = footprint(grid, before, params["corners"], land, selection=selection, family=family)
    changed = np.zeros(out.shape, dtype=bool)
    if not reached.any():
        return changed
    # The old site: lowered to the floor round it, as the shelf was taken.
    floor = _sea_floor(grid, before, reached, land)
    flat = out.reshape(-1)
    cells = np.flatnonzero(reached)
    taken = weight.reshape(-1)[cells]
    flat[cells] = before.reshape(-1)[cells] + taken * (floor - before.reshape(-1)[cells])
    changed.reshape(-1)[cells] = True
    # The new site: every cell near the target reads the old site through the
    # inverse rotation (a landmass round the world, through the shift back).
    if params["wraps"]:
        dlat = params["target"][0] - params["source"][0]
        dlon = params["target"][1] - params["source"][1]
        lat_rows = np.asarray(grid.lat_deg, dtype=np.float64) - dlat
        rows_in = np.flatnonzero((lat_rows >= -90.0) & (lat_rows <= 90.0))
        near = (rows_in[:, None] * grid.w + np.arange(grid.w)[None, :]).reshape(-1)
        if not len(near):
            return changed
        lat = np.repeat(lat_rows[rows_in], grid.w)
        lon = np.tile(np.asarray(grid.lon_deg, dtype=np.float64) - dlon, len(rows_in))
    else:
        matrix = rotation(params["source"], params["target"], params["rotation_deg"])
        xyz = grid.xyz.reshape(-1, 3)
        s = unit(*params["source"])
        t = unit(*params["target"])
        reach = math.acos(max(-1.0, min(1.0, float((xyz[cells] @ s).min()))))
        cap = math.cos(min(math.pi, reach + 2.0 * math.pi / grid.h))
        near = np.flatnonzero(xyz @ t >= cap)
        if not len(near):
            return changed
        p = xyz[near] @ matrix
        lat = np.arcsin(np.clip(p[:, 2], -1.0, 1.0)) * (180.0 / math.pi)
        lon = np.arctan2(p[:, 1], p[:, 0]) * (180.0 / math.pi)
    rows = (90.0 - lat) / 180.0 * grid.h - 0.5
    cols = (lon + 180.0) / 360.0 * grid.w - 0.5
    share = _bilinear(weight, rows, cols)
    ground, on_land = _ground(before, land & reached, rows, cols)
    keep = share > 0.0
    if selection:
        # The sea between members can contain someone else's island.
        keep &= ~(land & ~reached).ravel()[near]
        ground = np.where(on_land, ground, np.minimum(ground, 0.0))
    near, share, ground, on_land = near[keep], share[keep], ground[keep], on_land[keep]
    # The island's land stands whole; its shelf fades into the sea floor.
    share = np.where(on_land, 1.0, share)
    current = flat[near]
    flat[near] = current + share * np.maximum(0.0, ground - current)
    changed.reshape(-1)[near] = True
    if holds or landings is not None or family:
        # The cell each landed point came from: of the island's land among
        # its four nearest at the source, the one weighing most (the first
        # of equals).
        corners, shares = _corners_of(before, rows[keep], cols[keep])
        marks = land & reached
        pull = np.stack([k * marks[cell] for cell, k in zip(corners, shares)])
        best = np.argmax(pull, axis=0)
        flat_corners = np.stack([r * grid.w + c for r, c in corners])
        source = flat_corners[best, np.arange(len(best))]
        island = (weight >= 1.0).reshape(-1)
        landed = on_land & island[source]
        if family:
            tags = family.tags.ravel()
            carried = tags[source[landed]]
            tags[island] = 0
            if not (selection and selection.get("detach")):
                tags[near[landed]] = carried
        if landings is not None:
            landings.append((near[landed], source[landed]))
        for mask, values in holds or ():
            _ride(mask, values, flat, island, near[landed], source[landed])
    return changed


def _ride(mask: np.ndarray, values: np.ndarray, flat: np.ndarray, island: np.ndarray,
          cells: np.ndarray, sources: np.ndarray) -> None:
    """Held ground on the island goes with it.

    A kept area drawn on the island, or built ground on it, held its height
    at the old site, so the island left a piece of itself behind and arrived
    with a hole. Now the old site lets go of it and the cells it landed on
    hold it, at the height the island set down there: later edits leave it
    alone where it now stands.
    """
    held = mask.reshape(-1)
    riding = held[sources]
    held[island] = False
    held[cells[riding]] = True
    values.reshape(-1)[cells[riding]] = flat[cells[riding]]


#: The crust's own fields, which the island's rocks and mineral deposits are
#: read from (world/surface.py, world/resources.py): its margin, how much of
#: it is continental, its shield and its age, and the flood basalts on it.
CRUST_FIELDS = ("btype", "continental_mask", "craton_field",
                "foundation_crust_age_myr", "igneous_province_intensity")


def carry_crust(tectonics, landings: Iterable[Tuple[np.ndarray, np.ndarray]]) -> None:
    """The moved islands' crust, set down with their land (in place).

    Read where it now stands, an arc island became the plain shield of the
    ocean floor it landed on, with that place's rocks and deposits. Each move
    in turn: the cells its land landed on take their source cells' crust.
    """
    for cells, sources in landings:
        if not len(cells):
            continue
        for name in CRUST_FIELDS:
            field = getattr(tectonics, name, None)
            if not isinstance(field, np.ndarray) or field.size <= int(sources.max()):
                continue
            carried = field.copy()
            carried.reshape(-1)[cells] = field.reshape(-1)[sources]
            setattr(tectonics, name, carried)


def masks(grid, operation: Mapping[str, Any], elevation: np.ndarray
          ) -> Tuple[np.ndarray, np.ndarray]:
    """(old site, new site) on ``grid``, for the edit's reach."""
    work = np.asarray(elevation, dtype=np.float64).copy()
    _weight, reached = footprint(grid, work, validate(operation)["corners"],
                                 selection=operation.get("family_selection"))
    changed = apply(grid, work, operation)
    return reached, changed & ~reached


# ----- places that follow the island ---------------------------------------

def _compact(operation: Mapping[str, Any]) -> Optional[Dict[str, Any]]:
    try:
        params = validate(operation)
    except ValueError:
        return None
    return {"id": str(operation.get("id") or ""),
            **({"family_selection": params["family_selection"]} if "family_selection" in params else {}),
            "polygon": [{"lat": float(lat), "lon": float(lon)} for lat, lon in params["corners"]],
            "source": {"lat": params["source"][0], "lon": params["source"][1]},
            "target": {"lat": params["target"][0], "lon": params["target"][1]},
            "rotation_deg": params["rotation_deg"],
            **({"wraps": True} if params["wraps"] else {})}


def moves(operations: Iterable[Mapping[str, Any]]) -> List[Dict[str, Any]]:
    """The enabled, readable moves in edit order, as :func:`follow` compares them."""
    rows = []
    for operation in enabled_operations(operations or ()):
        if is_island_move(operation):
            row = _compact(operation)
            if row is not None:
                rows.append(row)
    return rows


class _Move:
    def __init__(self, row: Mapping[str, Any]):
        params = validate({**row, "mode": MODE})
        self.selection = params.get("family_selection")
        self.corners = params["corners"]
        self.placement = Placement(params)

    def on_source(self, lat: float, lon: float) -> bool:
        if self.selection:
            from bisect import bisect_right
            w, h = self.selection["width"], self.selection["height"]
            cell = min(h-1, int((90-lat)*h/180))*w + math.floor((lon+180)*w/360) % w
            runs = self.selection["runs"]
            at = bisect_right(runs, [cell, w*h+1]) - 1
            return at >= 0 and cell < sum(runs[at])
        return inside(self.corners, lat, lon)

    def forward(self, lat: float, lon: float) -> Tuple[float, float]:
        return self.placement.forward(lat, lon)

    def back(self, lat: float, lon: float) -> Tuple[float, float]:
        return self.placement.back(lat, lon)


def carrier(previous: List[Mapping[str, Any]], current: List[Mapping[str, Any]]):
    """A function taking a saved place's (lat, lon) to where it stands after
    this rebuild's moves, or None when no move changed since the last build.

    A place on an island the last build moved is first taken home through
    that move; then whatever move stands now (the same one adjusted, or none
    when it was removed) carries it on. A place on an island no build has
    moved yet is carried when it lies inside the new move's outline.
    """
    before = {row["id"]: row for row in previous if isinstance(row, Mapping) and row.get("id")}
    now = {row["id"]: row for row in current}
    order = [key for key in before] + [key for key in now if key not in before]
    steps = []
    arrivals = []
    move_ids = []
    for key in order:
        old, new = before.get(key), now.get(key)
        if old == new:
            continue
        try:
            steps.append((_Move(old) if old else None, _Move(new) if new else None))
        except ValueError:
            continue
        arrivals.append(new)
        move_ids.append(key)
    if not steps:
        return None

    def carry(lat: float, lon: float, decided: Optional[List[bool]] = None):
        """(lat, lon, decisions): ``decided`` replays the decisions one point
        made for another, so a built island's corners move with its middle."""
        made = []
        for index, (old, new) in enumerate(steps):
            if old is not None:
                home = old.back(lat, lon)
                hit = old.on_source(*home) if decided is None else decided[index]
                if hit:
                    lat, lon = new.forward(*home) if new is not None else home
            else:
                hit = new.on_source(lat, lon) if decided is None else decided[index]
                if hit:
                    lat, lon = new.forward(lat, lon)
            made.append(hit)
        return lat, lon, made

    # The move each step leaves a carried place on (None: it went home).
    carry.arrivals = arrivals
    carry.move_ids = move_ids
    return carry


def read_applied(world_dir: str) -> List[Dict[str, Any]]:
    try:
        with open(os.path.join(world_dir, APPLIED_FILE), encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError):
        return []
    rows = data.get("moves") if isinstance(data, Mapping) else None
    return [row for row in rows or [] if isinstance(row, Mapping)]


def write_applied(world_dir: str, rows: List[Mapping[str, Any]]) -> None:
    from .manifest import atomic_write_json
    path = os.path.join(world_dir, APPLIED_FILE)
    if not rows:
        if os.path.isfile(path):
            os.unlink(path)
        return
    atomic_write_json(path, {"schema_version": 1, "moves": list(rows)})


def _carry_pair(carry, point: Any, decided: Optional[List[bool]] = None):
    """(new point or the same one, decisions)."""
    try:
        lat, lon = float(point[0]), float(point[1])
    except (TypeError, ValueError, IndexError):
        return point, None
    new_lat, new_lon, made = carry(lat, lon, decided)
    if not any(made):
        return point, made
    return [round(new_lat, 4), round(new_lon, 4)], made


def follow(world_dir: str, overrides: Dict[str, Any],
           names_before: Optional[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Carry the saved world's places through the moves that changed.

    In place: the previous build's name sites (so name continuity, the
    settlements a rebuild holds and the realms' seats find each place where
    it stands now), story pins, built islands and authored lines on the island.
    Returns the moves to record as applied once the rebuild commits.
    """
    current = moves(overrides.get("elevation_nudges") or [])
    carry = carrier(read_applied(world_dir), current)
    if carry is None:
        return current
    sites = (names_before or {}).get("sites")
    if isinstance(sites, dict):
        groups = [{"ids": [], "move": row} for row in carry.arrivals]
        for bucket, points in sites.items():
            if bucket == "authored" or not isinstance(points, dict):
                continue
            for key, point in list(points.items()):
                points[key], made = _carry_pair(carry, point)
                if bucket != "cities" or not made:
                    continue
                for index, hit in enumerate(made):
                    if hit and groups[index]["move"] is not None:
                        groups[index]["ids"].append(key)
        # The towns an island took with it, for name continuity to pair with
        # the towns its new climate places on it (:func:`pair_on_islands`).
        names_before["island_groups"] = [group for group in groups if group["ids"]]
    for pin in overrides.get("custom_pois") or []:
        if isinstance(pin, dict) and pin.get("lat") is not None and pin.get("lon") is not None:
            moved, made = _carry_pair(carry, [pin["lat"], pin["lon"]])
            if made and any(made):
                pin["lat"], pin["lon"] = moved
                if isinstance(pin.get("geometry"), dict):
                    pin["geometry"] = {"type": "Point", "coordinates": [moved[1], moved[0]]}
    # A built island on a moved island goes with it whole: every corner is
    # carried as its middle was, even one standing off the coast.
    for operation in overrides.get("elevation_nudges") or []:
        if not (isinstance(operation, dict) and operation.get("mode") == "built_island"):
            continue
        centre, made = _carry_pair(carry, [operation.get("lat"), operation.get("lon")])
        if not (made and any(made)):
            continue
        corners = []
        for corner in operation.get("polygon") or []:
            moved, _made = _carry_pair(carry, [corner.get("lat"), corner.get("lon")], made)
            corners.append({"lat": moved[0], "lon": moved[1]})
        operation["polygon"] = corners
        operation["lat"], operation["lon"] = centre
        if isinstance(operation.get("geometry"), dict):
            operation["geometry"] = {"type": "Point", "coordinates": [centre[1], centre[0]]}
    # A wall, road or railway the author drew on it goes with it whole when
    # most of its line stands on it; one that only touches it stays.
    for operation in overrides.get("feature_removals") or []:
        if not _drawn_line(operation):
            continue
        points = operation["points"]
        decisions = [_carry_pair(carry, [point[1], point[0]])[1] for point in points]
        riding = [made for made in decisions if made and any(made)]
        if len(riding) * 2 <= len(points):
            continue
        carried = [_carry_pair(carry, [point[1], point[0]], riding[0])[0] for point in points]
        operation["points"] = [[point[1], point[0]] for point in carried]
    _follow_river_lines(world_dir, overrides, carry)
    return current


#: The lines an author draws that stand on the ground: they go with a moved
#: island. A sea lane runs between harbours, not on an island.
DRAWN_LINE_TYPES = ("wall", "road", "railway")


def _drawn_line(operation: Any) -> bool:
    if not (isinstance(operation, dict) and operation.get("domain") == "settlement"
            and operation.get("action") == "draw"
            and operation.get("feature_type") in DRAWN_LINE_TYPES):
        return False
    points = operation.get("points")
    return isinstance(points, list) and len(points) >= 2 and all(
        isinstance(point, (list, tuple)) and len(point) >= 2 for point in points)


def _follow_river_lines(world_dir, overrides, carry):
    from .river_inclusion import is_line

    nudges = overrides.get("elevation_nudges") or []
    lines = [op for op in overrides.get("feature_removals") or [] if is_line(op)]
    if not lines:
        return
    carves = {}
    for operation in nudges:
        if operation.get("mode") == "stroke" and operation.get("source_line_id"):
            carves.setdefault(str(operation["source_line_id"]), []).append(operation)
    previous_order = {}
    if carves and any(row is None for row in carry.arrivals):
        # A removed or disabled move may no longer be in the submitted list.
        # Its saved position tells us whether that move already carried the cut.
        from .override import get_world_overrides
        previous = get_world_overrides(world_dir).get("elevation_nudges") or []
        previous_order = {op.get("id"): index for index, op in enumerate(previous)}
    current_order = {op.get("id"): index for index, op in enumerate(nudges)}

    def valid_points(points):
        return isinstance(points, (list, tuple)) and all(
            isinstance(point, (list, tuple)) and len(point) >= 2 for point in points)

    def carried_points(points, riding):
        carried = [_carry_pair(carry, [lat, lon], riding)[0]
                   for lon, lat, *_ in points]
        return [[lon, lat] for lat, lon in carried]

    def carry_location(location, riding):
        if isinstance(location, dict) and "lat" in location and "lon" in location:
            point, _ = _carry_pair(carry, [location["lat"], location["lon"]], riding)
            location["lat"], location["lon"] = point
            geometry = location.get("geometry")
            if isinstance(geometry, dict) and geometry.get("type") == "Point":
                geometry["coordinates"] = [point[1], point[0]]

    for line in lines:
        points = line.get("points") or []
        if not valid_points(points) or len(points) < 2:
            continue
        decisions = [_carry_pair(carry, [lat, lon])[1] for lon, lat, *_ in points]
        # The whole river rides each move whose footprint covers most of its
        # vertices. A river touching the island at one end stays in place.
        riding = [sum(bool(row and row[index]) for row in decisions) * 2 > len(points)
                  for index in range(len(carry.move_ids))]
        if not any(riding):
            continue
        line["points"] = carried_points(points, riding)
        carry_location(line, riding)
        branch = line.get("branch")
        if isinstance(branch, dict):
            carry_location(branch.get("joins"), riding)
        replaces = line.get("replaces")
        if isinstance(replaces, dict):
            if valid_points(replaces.get("points")):
                replaces["points"] = carried_points(replaces["points"], riding)
            for field in ("leaves", "meets"):
                carry_location(replaces.get(field), riding)
        for carve in carves.get(str(line.get("id")), ()):
            # A cut earlier in edit history is in the island's source ground.
            # Replaying the move will carry it; changing its path would cut
            # the destination before the island gets there. Only a later cut
            # needs its own coordinates updated on adjustment or undo.
            direct = []
            for ride, key, arrival in zip(riding, carry.move_ids, carry.arrivals):
                order = previous_order if arrival is None else current_order
                carve_at = order.get(carve.get("id"), len(order))
                direct.append(ride and key in order and order[key] < carve_at)
            if any(direct):
                carry_location(carve, direct)
                for node in carve.get("path") or []:
                    carry_location(node, direct)


def pair_on_islands(groups: Iterable[Mapping[str, Any]], before: Mapping[str, List[float]],
                    after: Mapping[str, List[float]], pairs: Mapping[str, str],
                    radius_km: float, match) -> Dict[str, str]:
    """New settlement id -> previous id for the towns a moved island took
    with it and the towns its rebuild placed on it, beyond the usual reach.

    The island's new climate re-scores every site on it, so a town can rise
    a few hundred kilometres from the spot it was carried to; paired only
    within two cells, its name was released and a fresh one drawn. Here the
    island's own unpaired towns pair with the unpaired towns standing on it
    now, nearest first and rank with rank first (``match`` is name
    continuity's one-to-one nearest pairing).
    """
    taken_old = set(pairs.values())
    out: Dict[str, str] = {}
    for group in groups or ():
        try:
            mover = _Move(group["move"])
        except (KeyError, TypeError, ValueError):
            continue

        def on_island(point) -> bool:
            home = mover.back(float(point[0]), float(point[1]))
            return mover.on_source(*home)

        old = {key: before[key] for key in group.get("ids") or ()
               if key in before and key not in taken_old}
        new = {key: point for key, point in after.items()
               if key not in pairs and key not in out and on_island(point)}
        for rank in ("C", "s", "t", None):
            got = match({k: v for k, v in old.items() if rank is None or k[:1] == rank},
                        {k: v for k, v in new.items() if rank is None or k[:1] == rank},
                        float("inf"), radius_km)
            out.update(got)
            for new_id, old_id in got.items():
                old.pop(old_id, None)
                new.pop(new_id, None)
        taken_old.update(out.values())
    return out
