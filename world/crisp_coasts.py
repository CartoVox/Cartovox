"""Crisp edges: an island whose coast is the shape the author drew.

A tester asked for "an option for perfectly straight lines ... i need a
crisp island here". The Add island tool builds a dome to a summit, and every
map that draws finer than the world's cells gives its coast the natural
detail a coast has: the HD region and the continent and region maps grow
sub-cell relief over the coast band (world/downscale.py
``refine_elevation``, world/continent_terrain.py), the waves wear headlands
and bays into it (world/regional_coasts.py ``worn_detail``), the coast forms
draw spits, reefs and fjords on it, and the world map traces it between cell
centres, rounding a square's corners. A crisp island (``crisp: true`` on a
``mode: "island"`` record) opts out of all of it along its own edge:

- **Shape.** ``shape`` is ``"round"`` (the tool's ellipse, ``aspect``,
  ``bearing_deg`` and ``irregularity`` as ever), ``"ring"`` (that ellipse
  with a lagoon of ``inner_share`` of its size) or ``"polygon"`` (the
  ``polygon`` corners the author clicked or dragged out). Each is an outline
  of corners in latitude and longitude, edges straight between them, as a
  built island's are (:func:`loops`); a round one is
  :data:`ROUND_CORNERS` corners, a circle at any zoom.
- **Ground.** The cells whose centres the outline holds rise to the summit,
  from :data:`SHORE_M` at the edge, and the cells touching it outside stand
  on a shelf (:func:`apply`); nothing outside it is raised, so there is no
  apron of shallows beyond the drawn line.
- **Held.** The cells either side of the edge are held where they stand
  after the edits (:func:`hold`): the ice, the erosion and the drainage
  repair do not move the coast a cell.
- **Drawn.** Every map draws the edge as the outline itself where the saved
  world agrees with it (:func:`edge_shapes`, :func:`signed_distance_km`):
  the world map's tiles, the HD region, the continent and region maps and
  the exports, with no generated detail or coast form inside
  :data:`EDGE_BAND_CELLS` world cells of it.

- **On a disc.** ``plane: "disc"`` is an island drawn on a disc world's own
  map (world/disc_worlds.py). Its corners are still its hidden globe's
  latitudes and longitudes, but the disc is the globe's cap laid flat on the
  equal-area plane centred on the pole, so its edges are straight on that
  plane (:func:`disc_xy`), and a round island or a ring is round there, its
  size in km on the disc: a rectangle dragged on the disc is that rectangle,
  not a slice of a ring, and an outline round the hub holds the hub.

- **Overwrite.** ``overwrite: true`` replaces the ground instead of
  building on it (:func:`apply`, :func:`overwrite_dome`): inside the outline
  the ground is the island's own heights, higher ground included, and
  beyond it, out to :func:`overwrite_margin_km`, old land the outline does
  not cover comes down to the sea round it (:func:`surrounding_sea_m`,
  never deeper than the island's shelf),
  fading back into the old ground over the margin's outer part, so a coast
  drawn over an old one is the new coast alone. Islands placed together
  from one drawing share an ``overwrite_group``, and none clears another.

- **Drawn ground.** ``ground_drawn: true`` is an outline whose ground was
  drawn with it: an Exact shape outline filled on the Draw canvas before the
  world was built (world/recipe_coasts.py), its heights already in the
  heightmap the world was imported from. The island makes only its edge:
  the cells along the inside of the line are land (:data:`SHORE_M` at
  least) and the cells touching it outside stand on the shelf; nothing
  further in is raised or replaced, so the relief and the lakes the author
  painted inside it are theirs. With ``open_sea`` (the canvas has sea all
  round the line) the cells touching it outside are sea, on the shelf, even
  where the import read them as land: the importer's resampling widens the
  drawing's land by a cell. Overwriting, it clears only
  :data:`OVERWRITE_MARGIN_CELLS` cells round it, since the canvas cleared
  the old coast at its own scale already (:func:`margin_km`).

A round island without ``crisp`` is the tool's old dome, cell for cell, and
nothing here runs for it. A ring or a polygon island without ``crisp`` is
built the same way as a crisp one but its coast is drawn as a natural one.

Nothing here reads or writes a world directory.
"""

from __future__ import annotations

import math
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

import numpy as np

from .edit_schema import enabled_operations

MODE = "island"
SHAPES = ("round", "ring", "polygon")
#: The plane an outline is drawn on, when it is not the globe's own
#: latitude and longitude: a disc world's map.
DISC = "disc"
PLANES = (DISC,)
#: Corners of a round outline: a 96-gon departs from its circle by 0.05% of
#: the radius, under a pixel on any map that shows the whole island.
ROUND_CORNERS = 96
#: A ring's lagoon as a share of its size.
RING_INNER_DEFAULT = 0.5
RING_INNER_MIN = 0.2
RING_INNER_MAX = 0.85
#: The ground at a crisp edge, metres above the sea: a low clean shore, not
#: a cliff, rising to the summit inland.
SHORE_M = 20.0
#: The shelf the cells touching the edge outside stand on, as the Add island
#: tool's dome has always had (world/override.py).
SHELF_M = -240.0
SUMMIT_MIN_M = 50.0
#: How far either side of a crisp edge, in world cells, a finer map draws the
#: edge itself instead of its own coast.
EDGE_BAND_CELLS = 1.5
#: The straight ramp a map's heights are set on through a crisp edge, so a
#: coast traced between its samples is the edge (:func:`crisp_heights`): this
#: many metres a cell, out to this many cells either side. Steep, so that
#: what a later pass does to the heights there -- a river's channel cut at
#: its mouth moves a few metres -- moves the traced line a few hundredths of
#: a cell, not a third of one.
RAMP_M_PER_CELL = 60.0
RAMP_CELLS = 1.5
#: An overwriting island's margin: this share of its radius beyond its
#: outline, and never less than this many world cells, so a redrawn coast a
#: little inside the old one still clears the old one.
OVERWRITE_MARGIN_SHARE = 0.25
OVERWRITE_MARGIN_CELLS = 2.0
#: Over the margin's outer part (from this share of it outward) the cleared
#: ground fades back into the old one, so its far edge is no cliff or ring.
OVERWRITE_FADE_START = 0.6
#: The round dome's footprint reaches twice its radius; it fades over the
#: last quarter of it.
DOME_FADE_START = 0.75


def is_island(operation: Any) -> bool:
    return isinstance(operation, Mapping) and str(operation.get("mode") or "") == MODE


def shape_of(operation: Mapping[str, Any]) -> str:
    shape = str(operation.get("shape") or "round")
    if shape not in SHAPES:
        raise ValueError(f"An island's shape is one of {', '.join(SHAPES)}")
    return shape


def plane_of(operation: Mapping[str, Any]) -> Optional[str]:
    """``"disc"`` for an island drawn on a disc's own plane, else None."""
    plane = operation.get("plane")
    if plane is None:
        return None
    if plane not in PLANES:
        raise ValueError("An island's plane is the disc's, or none")
    return str(plane)


def disc_xy(lat, lon, radius_km: float = 1.0) -> Tuple[np.ndarray, np.ndarray]:
    """Places on a disc's plane: km right of the hub and toward the top of
    the map, the equal-area plane centred on the hidden globe's north pole
    (world/disc_worlds.plane_km's, without its frame)."""
    colat = np.radians(90.0 - np.asarray(lat, dtype=np.float64))
    rho = 2.0 * float(radius_km) * np.sin(colat / 2.0)
    lam = np.radians(np.asarray(lon, dtype=np.float64))
    return rho * np.sin(lam), -rho * np.cos(lam)


def disc_latlon(x, y, radius_km: float) -> np.ndarray:
    """The inverse of :func:`disc_xy`: (n, 2) latitude and longitude, degrees."""
    x = np.asarray(x, dtype=np.float64)
    y = np.asarray(y, dtype=np.float64)
    share = np.clip(np.hypot(x, y) / (2.0 * float(radius_km)), 0.0, 1.0)
    lat = 90.0 - np.degrees(2.0 * np.arcsin(share))
    lon = np.degrees(np.arctan2(x, -y))
    return np.column_stack((lat, lon))


def _disc_lat(rho_km: float, radius_km: float) -> float:
    """The latitude a plane distance from the hub lies at."""
    share = min(max(float(rho_km) / (2.0 * float(radius_km)), 0.0), 1.0)
    return 90.0 - math.degrees(2.0 * math.asin(share))


def _disc_band(vx: np.ndarray, vy: np.ndarray, radius_km: float, pad_km: float = 0.0
               ) -> Tuple[float, float]:
    """The latitudes between which an outline on the disc (``vx``, ``vy``
    km), grown by ``pad_km``, can hold a place: from its furthest corner from
    the hub to its nearest point to it (the hub itself when it holds it)."""
    origin = np.zeros(1)
    reach = float(np.hypot(vx, vy).max()) + pad_km
    if _inside(origin, origin, vx, vy)[0]:
        nearest = 0.0
    else:
        nearest = max(0.0, float(_edge_distance(origin, origin, vx, vy)[0]) - pad_km)
    # A hair either way, so a place on the band's edge is not lost to rounding.
    return _disc_lat(reach, radius_km) - 1e-9, _disc_lat(nearest, radius_km) + 1e-9


def _disc_mask(grid, corners) -> np.ndarray:
    """The cells whose centres an outline on the disc holds (even-odd)."""
    corners = np.asarray(corners, dtype=np.float64)
    vx, vy = disc_xy(corners[:, 0], corners[:, 1])
    low, high = _disc_band(vx, vy, 1.0)
    lat_deg = np.asarray(grid.lat_deg, dtype=np.float64)
    mask = np.zeros((grid.h, grid.w), dtype=bool)
    rows = np.nonzero((lat_deg >= low) & (lat_deg <= high))[0]
    if rows.size:
        x, y = disc_xy(lat_deg[rows][:, None], np.asarray(grid.lon_deg, dtype=np.float64)[None, :])
        mask[rows] = _inside(x, y, vx, vy)
    return mask


def shape_mask(grid, corners, plane: Optional[str] = None) -> np.ndarray:
    """The cells whose centres an outline holds: its edges straight in
    latitude and longitude (world.terrain_protection.polygon_mask), or on a
    disc's plane."""
    if plane == DISC:
        return _disc_mask(grid, corners)
    from .terrain_protection import polygon_mask
    return polygon_mask(grid, [tuple(point) for point in corners])


def disc_offsets_km(grid, lat: float, lon: float) -> Tuple[np.ndarray, np.ndarray]:
    """Every cell's (right, up) offset in km on a disc's plane from a place
    (degrees): a round dome's distances on the disc (world/override.py)."""
    x, y = disc_xy(np.asarray(grid.lat_deg, dtype=np.float64)[:, None],
                   np.asarray(grid.lon_deg, dtype=np.float64)[None, :], grid.radius_km)
    cx, cy = disc_xy(lat, lon, grid.radius_km)
    return x - float(cx), y - float(cy)


def is_water_cut(operation: Any) -> bool:
    return (isinstance(operation, Mapping) and operation.get("mode") == "cut_water"
            and operation.get("shape") == "polygon" and operation.get("crisp") is True)


def is_crisp(operation: Any) -> bool:
    return is_water_cut(operation) or (is_island(operation) and operation.get("crisp") is True)


def is_outlined(operation: Any) -> bool:
    """True when the island is built from an outline (:func:`apply`), not the
    old dome: a crisp one, a ring or a polygon."""
    if is_water_cut(operation):
        return True
    if not is_island(operation):
        return False
    try:
        return is_crisp(operation) or shape_of(operation) != "round"
    except ValueError:
        return False


def overwrites(operation: Any) -> bool:
    """True when the island replaces the ground under it (``overwrite``)."""
    return is_island(operation) and operation.get("overwrite") is True


def overwrite_group(operation: Mapping[str, Any]) -> Optional[str]:
    """The drawing an overwriting island was placed with, or None."""
    group = operation.get("overwrite_group")
    return str(group) if isinstance(group, str) and group else None


def overwrite_margin_km(grid, radius_km: float) -> float:
    """How far beyond its outline an overwriting island clears old land."""
    cell_km = math.pi * float(grid.radius_km) / float(grid.h)
    return max(OVERWRITE_MARGIN_CELLS * cell_km, OVERWRITE_MARGIN_SHARE * float(radius_km))


def ground_drawn(operation: Any) -> bool:
    """True when the island's ground was drawn with its outline (the Draw
    canvas's Exact shape) and the island makes only its edge."""
    return (is_island(operation) or is_water_cut(operation)) and operation.get("ground_drawn") is True


def margin_km(grid, operation: Mapping[str, Any]) -> float:
    """How far beyond its outline this overwriting island clears old land:
    :func:`overwrite_margin_km`, or a few cells for drawn ground."""
    if ground_drawn(operation):
        return OVERWRITE_MARGIN_CELLS * math.pi * float(grid.radius_km) / float(grid.h)
    radius = max(10.0, float(operation.get("radius_km", 200.0)))
    return overwrite_margin_km(grid, radius)


def surrounding_sea_m(heights: np.ndarray) -> float:
    """The sea floor round an island: the median of the sea cells among
    ``heights``, or the shelf when there are none (an island drawn in the
    middle of a continent)."""
    values = np.asarray(heights, dtype=np.float64)
    sea = values[values <= 0.0]
    return float(np.median(sea)) if sea.size else SHELF_M


def overwrite_fade(t: np.ndarray, start: float) -> np.ndarray:
    """1 out to ``start`` of the way across a margin, then a cosine to 0
    at its edge."""
    t = np.asarray(t, dtype=np.float64)
    u = np.clip((t - start) / (1.0 - start), 0.0, 1.0)
    return np.where(t >= 1.0, 0.0, 0.5 * (1.0 + np.cos(np.pi * u)))


def overwrite_dome(old: np.ndarray, target: np.ndarray, distance_km: np.ndarray,
                   radius_km: float) -> np.ndarray:
    """The round dome's footprint (``override.apply_elevation_nudges``),
    overwriting: the land the dome stands for (``target`` above the sea)
    is ``target`` exactly; below its coast old ground higher than the
    dome's shelf (or a shallower sea round it) comes down to it, fading into
    the old ground over the footprint's last quarter, and deeper sea rises
    to the shelf as the dome has always raised it."""
    old = np.asarray(old, dtype=np.float64)
    land = target > 0.0
    # Never deeper than the dome's own shelf, nor than a shallow sea round it.
    floor = np.maximum(target, surrounding_sea_m(old[~land]))
    fade = overwrite_fade(np.asarray(distance_km) / (2.0 * float(radius_km)), DOME_FADE_START)
    lowered = old + (floor - old) * fade
    return np.where(land, target, np.where(old > floor, lowered, np.maximum(old, target)))


def inner_share(operation: Mapping[str, Any]) -> float:
    raw = operation.get("inner_share")
    try:
        value = float(RING_INNER_DEFAULT if raw is None else raw)
    except (TypeError, ValueError) as exc:
        raise ValueError("A ring island's lagoon needs a share of its size") from exc
    if not (math.isfinite(value) and RING_INNER_MIN <= value <= RING_INNER_MAX):
        raise ValueError(f"A ring island's lagoon is {RING_INNER_MIN:g} to "
                         f"{RING_INNER_MAX:g} of its size")
    return value


def validate(operation: Mapping[str, Any]) -> Dict[str, Any]:
    """An island record's shape fields, or ``ValueError``."""
    if not (is_island(operation) or is_water_cut(operation)):
        raise ValueError("Not an outlined coast")
    if operation.get("crisp") not in (None, True, False):
        raise ValueError("An island's crisp edge is true or false")
    shape = shape_of(operation)
    plane = plane_of(operation)
    out: Dict[str, Any] = {"shape": shape, "crisp": operation.get("crisp") is True}
    if plane is not None:
        out["plane"] = plane
    if shape == "ring":
        out["inner_share"] = inner_share(operation)
    if shape == "polygon":
        if plane == DISC:
            out["corners"] = _disc_corners(operation)
        else:
            from .terrain_protection import protection_polygon
            out["corners"] = protection_polygon(operation, what="A drawn island")
    return out


def _disc_corners(operation: Mapping[str, Any]) -> List[Tuple[float, float]]:
    """A disc outline's corners as (lat, lon): on the disc's plane an outline
    may go round the hub, so its longitudes are taken as they are."""
    from .terrain_protection import MAX_POLYGON_VERTICES
    points = operation.get("polygon")
    if not isinstance(points, list) or not 3 <= len(points) <= MAX_POLYGON_VERTICES:
        raise ValueError(f"A drawn island needs 3 to {MAX_POLYGON_VERTICES} corners")
    corners = []
    for point in points:
        try:
            lat, lon = float(point["lat"]), float(point["lon"])
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError("Each corner needs a latitude and longitude") from exc
        if not (math.isfinite(lat) and -90 <= lat <= 90 and math.isfinite(lon) and -180 <= lon <= 180):
            raise ValueError("Corner latitude must be -90 to 90 and longitude -180 to 180")
        corners.append((lat, lon))
    return corners


def _irregular_factor(angle: np.ndarray, amount: float, seed: int) -> np.ndarray:
    from .override import _irregular_boundary_factor
    return _irregular_boundary_factor(angle, amount, seed)


def _round_offsets(operation: Mapping[str, Any], scale: float = 1.0
                   ) -> Tuple[np.ndarray, np.ndarray]:
    """The round outline's corners as (east, north) km from its centre: the
    boundary the tool's ellipse reaches its radius at, lobes and all."""
    radius = max(10.0, float(operation.get("radius_km", 200.0)))
    aspect = min(8.0, max(1.0, float(operation.get("aspect", 1.0))))
    irregularity = min(1.0, max(0.0, float(operation.get("irregularity", 0.0))))
    bearing = math.radians(float(operation.get("bearing_deg", 0.0)))
    angle = np.arange(ROUND_CORNERS) * (2.0 * math.pi / ROUND_CORNERS)
    reach = np.full(ROUND_CORNERS, radius * scale)
    if irregularity > 0.0:
        from .override import _brush_detail_seed
        seed = _brush_detail_seed(float(operation.get("lat", 0.0)),
                                  float(operation.get("lon", 0.0)),
                                  operation.get("detail_seed"))
        reach = reach * _irregular_factor(angle, irregularity, seed)
    along = reach * np.cos(angle) * aspect
    across = reach * np.sin(angle)
    north = along * math.cos(bearing) - across * math.sin(bearing)
    east = along * math.sin(bearing) + across * math.cos(bearing)
    return east, north


def _destination(lat: float, lon: float, east: np.ndarray, north: np.ndarray,
                 radius_km: float) -> np.ndarray:
    """The places (east, north) km from (lat, lon) on the ground, as the
    azimuthal equidistant offsets world.sphere.ground_offsets_km measures:
    (n, 2) latitude and longitude, degrees."""
    phi = math.radians(lat)
    distance = np.hypot(east, north) / float(radius_km)
    azimuth = np.arctan2(east, north)
    sin_lat = np.clip(math.sin(phi) * np.cos(distance)
                      + math.cos(phi) * np.sin(distance) * np.cos(azimuth), -1.0, 1.0)
    out_lat = np.arcsin(sin_lat)
    out_lon = math.radians(lon) + np.arctan2(np.sin(azimuth) * np.sin(distance) * math.cos(phi),
                                             np.cos(distance) - math.sin(phi) * sin_lat)
    return np.column_stack((np.degrees(out_lat), np.degrees(out_lon)))


def _unwrapped(corners: np.ndarray) -> np.ndarray:
    """Corners with longitudes wrapped onto the map and then unwrapped from
    the first, as a drawn polygon's are (terrain_protection.protection_polygon,
    and the browser's polygonCorners); ``ValueError`` when the outline goes
    all the way round a pole, where it has no inside on the map."""
    from .terrain_protection import protection_polygon
    points = [{"lat": float(lat), "lon": float((lon + 180.0) % 360.0 - 180.0)}
              for lat, lon in np.asarray(corners, dtype=float)]
    return np.asarray(protection_polygon({"polygon": points}, what="A drawn island"),
                      dtype=float)


def loops(operation: Mapping[str, Any], radius_km: float
          ) -> List[Tuple[np.ndarray, bool]]:
    """The island's outline: (corners, land) pairs, corners (n, 2) latitude
    and longitude in degrees, longitudes unwrapped. Land is inside the first;
    a ring's second is its lagoon, sea inside it."""
    params = validate(operation)
    if params["shape"] == "polygon":
        return [(np.asarray(params["corners"], dtype=float), not is_water_cut(operation))]
    lat = float(operation.get("lat", 0.0))
    lon = float(operation.get("lon", 0.0))
    if params.get("plane") == DISC:
        # Round on the disc: its corners the radius from its middle there.
        cx, cy = disc_xy(lat, lon, radius_km)
        east, north = _round_offsets(operation)
        out = [(disc_latlon(cx + east, cy + north, radius_km), True)]
        if params["shape"] == "ring":
            east, north = _round_offsets(operation, params["inner_share"])
            out.append((disc_latlon(cx + east, cy + north, radius_km), False))
        return out
    out = [(_unwrapped(_destination(lat, lon, *_round_offsets(operation), radius_km)), True)]
    if params["shape"] == "ring":
        inner = _round_offsets(operation, params["inner_share"])
        out.append((_unwrapped(_destination(lat, lon, *inner, radius_km)), False))
    return out


def island_mask(grid, operation: Mapping[str, Any]) -> np.ndarray:
    """The cells whose centres the outline holds (outside a ring's lagoon)."""
    plane = plane_of(operation)
    if is_water_cut(operation):
        corners, _ = loops(operation, grid.radius_km)[0]
        return shape_mask(grid, corners, plane)
    mask = np.zeros((grid.h, grid.w), dtype=bool)
    for corners, land in loops(operation, grid.radius_km):
        cells = shape_mask(grid, corners, plane)
        mask = (mask | cells) if land else (mask & ~cells)
    return mask


def _grown(mask: np.ndarray) -> np.ndarray:
    """``mask`` and every cell touching it, corners included: columns wrap
    round the world, rows stop at the poles."""
    out = mask.copy()
    rows = mask.shape[0]
    for dy in (-1, 0, 1):
        index = np.clip(np.arange(rows) + dy, 0, rows - 1)
        shifted = mask[index]
        for dx in (-1, 0, 1):
            if dx or dy:
                out |= np.roll(shifted, dx, axis=1)
    return out


def _plane(lat, lon, centre_lat: float, centre_lon: float, radius_km: float):
    """Places as (x, y) km on a plane laid at a shape's centre, longitude
    scaled by the centre's latitude: edges straight in latitude and longitude
    are straight here too, so distances to them are distances to the drawn
    line."""
    k = math.pi * float(radius_km) / 180.0
    dlon = (np.asarray(lon, dtype=float) - centre_lon + 180.0) % 360.0 - 180.0
    x = dlon * math.cos(math.radians(centre_lat)) * k
    y = (np.asarray(lat, dtype=float) - centre_lat) * k
    return x, y


def _centre(corners: np.ndarray) -> Tuple[float, float]:
    lat = (float(corners[:, 0].min()) + float(corners[:, 0].max())) / 2.0
    lon = (float(corners[:, 1].min()) + float(corners[:, 1].max())) / 2.0
    return lat, lon


def _projector(corners: np.ndarray, plane: Optional[str], radius_km: float):
    """The plane a shape's distances are measured on, as a function of
    latitude and longitude: the disc's own (:func:`disc_xy`), or one laid at
    the shape's centre (:func:`_plane`)."""
    if plane == DISC:
        return lambda lat, lon: disc_xy(lat, lon, radius_km)
    centre_lat, centre_lon = _centre(corners)
    return lambda lat, lon: _plane(lat, lon, centre_lat, centre_lon, radius_km)


def _edge_distance(x: np.ndarray, y: np.ndarray, vx: np.ndarray, vy: np.ndarray) -> np.ndarray:
    """Least distance from each point to the closed polygon's edges."""
    best = np.full(np.shape(x), np.inf)
    for i in range(len(vx)):
        x0, y0, x1, y1 = vx[i - 1], vy[i - 1], vx[i], vy[i]
        dx, dy = x1 - x0, y1 - y0
        length = dx * dx + dy * dy
        t = 0.0 if length <= 0.0 else np.clip(((x - x0) * dx + (y - y0) * dy) / length, 0.0, 1.0)
        best = np.minimum(best, np.hypot(x - x0 - t * dx, y - y0 - t * dy))
    return best


def _inside(x: np.ndarray, y: np.ndarray, vx: np.ndarray, vy: np.ndarray) -> np.ndarray:
    """Even-odd rule, as world.terrain_protection.polygon_mask decides."""
    inside = np.zeros(np.shape(x), dtype=bool)
    for i in range(len(vx)):
        x0, y0, x1, y1 = vx[i - 1], vy[i - 1], vx[i], vy[i]
        crosses = (y1 > y) != (y0 > y)
        with np.errstate(divide="ignore", invalid="ignore"):
            at = (x0 - x1) * (y - y1) / (y0 - y1) + x1
        inside ^= crosses & (x < at)
    return inside


def apply(grid, out: np.ndarray, operation: Mapping[str, Any],
          keep: Optional[np.ndarray] = None) -> np.ndarray:
    """Raise the island inside its outline, in place, toward a dome from
    :data:`SHORE_M` at the edge to the summit at the point furthest from it;
    the cells touching the edge outside stand at least on the shelf. Only
    ever raises, as the round dome does -- unless it overwrites
    (:func:`overwrites`): then the inside is the dome exactly and the margin
    is cleared (:func:`_clear_margin`), sparing the cells of ``keep``. Drawn
    ground (:func:`ground_drawn`) raises only the cells along the inside of
    the edge. Answers the cells the outline holds."""
    summit = max(SUMMIT_MIN_M, abs(float(operation.get("delta_m", 1500.0))))
    shapes = loops(operation, grid.radius_km)
    plane = plane_of(operation)
    inside = island_mask(grid, operation)
    if is_water_cut(operation):
        # The heightmap supplies the interior, including later brushwork.
        # Only correct cells along the drawn shore, keeping deeper soundings.
        rim = inside & _grown(~inside)
        out[rim] = np.minimum(out[rim], SHELF_M)
        if operation.get("surrounding_land") is True:
            beside = _grown(inside) & ~inside
            out[beside] = np.maximum(out[beside], SHORE_M)
        return inside
    replace = overwrites(operation)
    project = _projector(shapes[0][0], plane, grid.radius_km)
    if replace:
        # Read before the island is raised: the margin lies outside it.
        _clear_margin(grid, out, operation, shapes[0][0], project, plane, keep)
    if ground_drawn(operation):
        # Its ground is the drawing's: only the inside of the line is made
        # land, so the coast is on it whatever the import did to that cell.
        rim = inside & _grown(~inside)
        out[rim] = np.maximum(out[rim], SHORE_M)
    elif inside.any():
        rows, cols = np.nonzero(inside)
        x, y = project(grid.lat_deg[rows], grid.lon_deg[cols])
        distance = np.full(rows.shape, np.inf)
        for corners, _land in shapes:
            vx, vy = project(corners[:, 0], corners[:, 1])
            distance = np.minimum(distance, _edge_distance(x, y, vx, vy))
        share = np.clip(distance / max(float(distance.max()), 1e-6), 0.0, 1.0)
        height = SHORE_M + (summit - SHORE_M) * (1.0 - (1.0 - share) ** 2)
        out[rows, cols] = height if replace else np.maximum(out[rows, cols], height)
    shelf = _grown(inside) & ~inside
    if shapes[1:]:
        # The lagoon's floor, within a cell of its shore, too.
        lagoon = shape_mask(grid, shapes[1][0], plane)
        if replace:
            # A lagoon drawn over old land is a lagoon: water on the shelf.
            out[lagoon] = np.minimum(out[lagoon], SHELF_M)
        shelf |= lagoon & _grown(~lagoon)
    if ground_drawn(operation) and operation.get("open_sea") is True:
        # The drawing has sea there; the import read a cell of land.
        out[shelf] = np.minimum(out[shelf], SHELF_M)
    out[shelf] = np.maximum(out[shelf], SHELF_M)
    return inside


def _clear_margin(grid, out: np.ndarray, operation: Mapping[str, Any], corners: np.ndarray,
                  project, plane: Optional[str], keep: Optional[np.ndarray]) -> None:
    """An overwriting island's margin, in place: old ground outside the
    outline and within :func:`overwrite_margin_km` of it that stands above
    the sea round the island comes down to it -- the shelf, or a shallower
    sea's floor -- fading back into the old ground over the margin's outer
    part. Deeper sea is left as it is: a trench there would ring the island.
    ``project`` is the plane its distances are measured on (:func:`_projector`)."""
    margin = margin_km(grid, operation)
    lat_deg = np.asarray(grid.lat_deg, dtype=np.float64)
    vx, vy = project(corners[:, 0], corners[:, 1])
    if plane == DISC:
        low, high = _disc_band(vx, vy, grid.radius_km, margin)
    else:
        reach_deg = margin / (math.pi * float(grid.radius_km) / 180.0)
        low = float(corners[:, 0].min()) - reach_deg
        high = float(corners[:, 0].max()) + reach_deg
    near = np.nonzero((lat_deg >= low) & (lat_deg <= high))[0]
    if not near.size:
        return
    rows = np.repeat(near, grid.w)
    cols = np.tile(np.arange(grid.w), near.size)
    x, y = project(lat_deg[rows], np.asarray(grid.lon_deg, dtype=np.float64)[cols])
    close = ((x > float(vx.min()) - margin) & (x < float(vx.max()) + margin)
             & (y > float(vy.min()) - margin) & (y < float(vy.max()) + margin))
    outline = shape_mask(grid, corners, plane)
    close &= ~outline[rows, cols]
    if keep is not None:
        close &= ~keep[rows, cols]
    rows, cols, x, y = rows[close], cols[close], x[close], y[close]
    distance = _edge_distance(x, y, vx, vy)
    band = distance < margin
    rows, cols, distance = rows[band], cols[band], distance[band]
    if not rows.size:
        return
    old = np.asarray(out[rows, cols], dtype=np.float64)
    floor = max(surrounding_sea_m(old), SHELF_M)
    fade = overwrite_fade(distance / margin, OVERWRITE_FADE_START)
    out[rows, cols] = np.where(old > floor, old + (floor - old) * fade, old)


def crisp_islands(operations: Iterable[Mapping[str, Any]]) -> List[Dict[str, Any]]:
    """The enabled crisp island records, in edit order."""
    return [op for op in enabled_operations(operations or ()) if is_crisp(op)]


def hold(grid, operations: Sequence[Mapping[str, Any]], elevation: np.ndarray,
         protection=None):
    """``protection`` (a TerrainProtection, or None) widened to hold the
    cells either side of each crisp edge at ``elevation``, the ground as the
    edits left it, where it agrees with the edge (land inside, sea outside);
    unchanged when no island is crisp."""
    islands = crisp_islands(operations)
    if not islands:
        return protection
    z = np.asarray(elevation, dtype=np.float64)
    mask = np.zeros(z.shape, dtype=bool)
    for operation in islands:
        try:
            inside = island_mask(grid, operation)
        except ValueError:
            continue
        rim = inside & _grown(~inside)
        beside = _grown(inside) & ~inside
        if is_water_cut(operation):
            rim, beside = beside, rim
        mask |= (rim & (z > 0.0)) | (beside & (z <= 0.0))
    if not mask.any():
        return protection
    from .terrain_protection import TerrainProtection
    held = z
    if protection is not None:
        # A kept area, a built island or a kept crater keeps its own values.
        held = z.copy()
        held[protection.mask] = protection.values
        mask = mask | protection.mask
    return TerrainProtection(mask, np.asarray(held[mask], dtype=np.float64).copy())


# ---------------------------------------------------------------------------
# Drawn finer than the grid
# ---------------------------------------------------------------------------

def edge_shapes(operations: Iterable[Mapping[str, Any]], radius_km: float
                ) -> List[Dict[str, Any]]:
    """Every crisp edge as drawn: ``corners`` (n, 2) latitude and longitude,
    ``land`` (True when land is inside it), and ``plane`` when its edges are
    straight on a disc's plane. A ring gives its lagoon too. A built island
    with Straight edges (world/built_islands.py) is one too, in edit order
    after the islands, with ``height_m``: its platform's height, which a
    finer map's ground stands at on its side of the line (:func:`tile_edges`)."""
    from .built_islands import built_islands, is_straight, validate as validate_built
    shapes = []
    for operation in crisp_islands(operations):
        try:
            plane = plane_of(operation)
            for corners, land in loops(operation, radius_km):
                shape = {"corners": corners, "land": land}
                if plane is not None:
                    shape["plane"] = plane
                shapes.append(shape)
        except (TypeError, ValueError):
            continue
    for operation in built_islands(operations):
        if not is_straight(operation):
            continue
        try:
            params = validate_built(operation)
        except (TypeError, ValueError):
            continue
        shape = {"corners": np.asarray(params["corners"], dtype=float), "land": True,
                 "height_m": params["height_m"]}
        if params["plane"] is not None:
            shape["plane"] = params["plane"]
        shapes.append(shape)
    return shapes


def world_edges(world_dir: str) -> Tuple[List[Dict[str, Any]], float]:
    """A saved world's crisp edges (:func:`edge_shapes`) and its radius in
    km; no edges when its edit list cannot be read."""
    from .override import get_world_overrides
    from .upsample import load_saved_config
    cfg, saved = load_saved_config(world_dir)
    radius_km = float(saved.get("radius_km", getattr(cfg, "radius_km", 6100.0)))
    try:
        operations = get_world_overrides(world_dir).get("elevation_nudges") or []
    except (OSError, ValueError):
        return [], radius_km
    return edge_shapes(operations, radius_km), radius_km


def signed_distance_km(lat: np.ndarray, lon: np.ndarray, shape: Mapping[str, Any],
                       radius_km: float, band_km: float) -> np.ndarray:
    """Each place's distance to ``shape``'s edge, km, positive on its land
    side, NaN further than ``band_km`` from it. ``lat`` and ``lon`` are
    arrays of one shape, degrees."""
    corners = np.asarray(shape["corners"], dtype=float)
    plane = shape.get("plane")
    project = _projector(corners, plane, radius_km)
    lat = np.asarray(lat, dtype=float)
    lon = np.asarray(lon, dtype=float)
    out = np.full(np.broadcast(lat, lon).shape, np.nan)
    lat, lon = np.broadcast_arrays(lat, lon)
    vx, vy = project(corners[:, 0], corners[:, 1])
    if plane == DISC:
        low, high = _disc_band(vx, vy, radius_km, band_km)
        near = (lat >= low) & (lat <= high)
    else:
        k = math.pi * float(radius_km) / 180.0
        pad = band_km / k
        near = ((lat >= corners[:, 0].min() - pad) & (lat <= corners[:, 0].max() + pad))
    if not near.any():
        return out
    x, y = project(lat[near], lon[near])
    within = ((x >= vx.min() - band_km) & (x <= vx.max() + band_km)
              & (y >= vy.min() - band_km) & (y <= vy.max() + band_km))
    if not within.any():
        return out
    xs, ys = x[within], y[within]
    distance = _edge_distance(xs, ys, vx, vy)
    signed = np.where(_inside(xs, ys, vx, vy), distance, -distance)
    if not shape["land"]:
        signed = -signed
    values = np.full(x.shape, np.nan)
    values[within] = np.where(distance <= band_km, signed, np.nan)
    out[near] = values
    return out


def shape_inside(lat: np.ndarray, lon: np.ndarray, shape: Mapping[str, Any],
                 radius_km: float) -> np.ndarray:
    """Whether each place (``lat``, ``lon``, arrays of one shape, degrees)
    lies inside ``shape``'s outline, its edges straight on its plane."""
    corners = np.asarray(shape["corners"], dtype=float)
    plane = shape.get("plane")
    project = _projector(corners, plane, radius_km)
    lat, lon = np.broadcast_arrays(np.asarray(lat, dtype=float), np.asarray(lon, dtype=float))
    out = np.zeros(lat.shape, dtype=bool)
    vx, vy = project(corners[:, 0], corners[:, 1])
    if plane == DISC:
        low, high = _disc_band(vx, vy, radius_km)
    else:
        low, high = float(corners[:, 0].min()), float(corners[:, 0].max())
    near = (lat >= low) & (lat <= high)
    if not near.any():
        return out
    x, y = project(lat[near], lon[near])
    within = (x >= vx.min()) & (x <= vx.max()) & (y >= vy.min()) & (y <= vy.max())
    values = np.zeros(x.shape, dtype=bool)
    values[within] = _inside(x[within], y[within], vx, vy)
    out[near] = values
    return out


def edge_field(lat: np.ndarray, lon: np.ndarray, shapes: Sequence[Mapping[str, Any]],
               radius_km: float, band_km: float, off=None) -> Optional[np.ndarray]:
    """The signed distance (km, positive on land) to the nearest crisp edge
    at each place within ``band_km`` of one, NaN elsewhere; None when no
    place is that near any. Where two are near, the nearer edge wins.
    ``off(shape)``, when given, is where a shape's edge is not used."""
    field = None
    for shape in shapes:
        signed = signed_distance_km(lat, lon, shape, radius_km, band_km)
        if off is not None:
            skip = off(shape)
            if skip is not None:
                signed = np.where(skip, np.nan, signed)
        if not np.isfinite(signed).any():
            continue
        if field is None:
            field = signed
        else:
            take = np.isfinite(signed) & ~(np.isfinite(field) & (np.abs(field) <= np.abs(signed)))
            field = np.where(take, signed, field)
    return field


def agreement(grid_lat: np.ndarray, grid_lon: np.ndarray, land: np.ndarray,
              shapes: Sequence[Mapping[str, Any]]) -> np.ndarray:
    """Where a grid of cells (``grid_lat`` by ``grid_lon``, 1-D degrees, the
    world's or a window's) agrees with every crisp edge near it: its land
    inside the edge's land side and its sea outside. A later edit that
    raised land across the line, or cut into it, leaves the coast there to
    the cells."""
    from types import SimpleNamespace
    rows, columns = np.asarray(land).shape
    grid = SimpleNamespace(h=rows, w=columns, lat_deg=np.asarray(grid_lat, dtype=float),
                           lon_deg=np.asarray(grid_lon, dtype=float))
    agree = np.ones((rows, columns), dtype=bool)
    land = np.asarray(land, dtype=bool)
    for shape in shapes:
        inside = shape_mask(grid, shape["corners"], shape.get("plane"))
        if not inside.any():
            continue
        side = inside if shape["land"] else ~inside
        near = _grown(inside) & _grown(~inside)
        agree &= ~near | (side == land)
    return agree


def crisp_heights(z: np.ndarray, signed_km: Optional[np.ndarray], cell_km: float, *,
                  sea_level: float = 0.0, use: Optional[np.ndarray] = None) -> np.ndarray:
    """Heights ``z`` with each place within :data:`RAMP_CELLS` cells of a
    crisp edge set on a straight ramp through the edge
    (:data:`RAMP_M_PER_CELL`), and the rest of the band kept on its side. A
    coast traced between samples where the heights cross the sea (bilinear
    or by marching squares) then runs along the drawn edge itself."""
    if signed_km is None:
        return z
    near = np.isfinite(signed_km)
    if use is not None:
        near &= use
    if not near.any():
        return z
    signed = np.where(near, signed_km, 0.0)
    ramp = sea_level + RAMP_M_PER_CELL * signed / max(float(cell_km), 1e-9)
    close = near & (np.abs(signed) <= RAMP_CELLS * cell_km)
    out = np.asarray(z, dtype=float).copy()
    out = np.where(close, ramp, out)
    landward = near & ~close & (signed > 0)
    seaward = near & ~close & (signed <= 0)
    out = np.where(landward, np.maximum(out, sea_level + SHORE_M), out)
    out = np.where(seaward, np.minimum(out, sea_level - SHORE_M), out)
    return out


def world_coast_heights(world_dir: str, heights: np.ndarray, land: np.ndarray) -> np.ndarray:
    """A saved world's land-signed ``heights`` on its own grid with each
    crisp edge set on a straight ramp through it where the world agrees with
    it (:func:`crisp_heights`), so a coast traced at zero between the cell
    centres -- an export's, a large map's -- is the edge drawn; the same
    array when the world has none."""
    shapes, radius_km = world_edges(world_dir)
    if not shapes:
        return heights
    rows, columns = np.shape(heights)
    lat = 90.0 - (np.arange(rows) + 0.5) * 180.0 / rows
    lon = -180.0 + (np.arange(columns) + 0.5) * 360.0 / columns
    cell_km = math.pi * float(radius_km) / rows
    agree = ~_grown(~agreement(lat, lon, np.asarray(land, dtype=bool), shapes))
    signed = edge_field(lat[:, None], lon[None, :], shapes, radius_km,
                        EDGE_BAND_CELLS * cell_km)
    if signed is None:
        return heights
    return crisp_heights(heights, signed, cell_km, use=agree).astype(np.asarray(heights).dtype)


def drawn_coast(signed: np.ndarray, lat: np.ndarray, lon: np.ndarray, cell_lat: np.ndarray,
                cell_lon: np.ndarray, cell_land: np.ndarray, shapes: Sequence[Mapping[str, Any]],
                radius_km: float, cell_km: float) -> np.ndarray:
    """A coast field sampled at a drawing's pixels (``signed``, positive on
    land, at ``lat`` and ``lon``) with each crisp edge exact at every pixel
    within two cells of it, so its corners are as sharp as its sides are
    straight. A pixel is drawn from the edge only where the cell nearest it
    (``cell_lat``, ``cell_lon``, ``cell_land``, each at the pixels) is on
    the edge's side it should be."""
    if not shapes:
        return signed
    band = 2.0 * float(cell_km)
    exact = edge_field(lat, lon, shapes, radius_km, band)
    if exact is None:
        return signed
    near = edge_field(cell_lat, cell_lon, shapes, radius_km, band + float(cell_km))
    if near is None:
        return signed
    use = np.isfinite(exact) & np.isfinite(near) & ((near > 0.0) == np.asarray(cell_land, dtype=bool))
    return np.where(use, RAMP_M_PER_CELL * np.where(use, exact, 0.0) / float(cell_km),
                    signed).astype(np.asarray(signed).dtype)


# ---------------------------------------------------------------------------
# Continent and region maps
# ---------------------------------------------------------------------------

def task_edges(world_dir: str, land: np.ndarray) -> Optional[Dict[str, Any]]:
    """A saved world's crisp edges for a continent or region map's tiles, as
    plain lists, or None without one. Each shape carries ``off``: the world
    cells near its edge, and those beside them, where the saved ``land``
    does not agree with it; there the tiles keep their own coast."""
    shapes, radius_km = world_edges(world_dir)
    if not shapes:
        return None
    land = np.asarray(land) > 0.5
    rows, columns = land.shape
    lat = 90.0 - (np.arange(rows) + 0.5) * 180.0 / rows
    lon = -180.0 + (np.arange(columns) + 0.5) * 360.0 / columns
    out = []
    for shape in shapes:
        off = _grown(~agreement(lat, lon, land, [shape]))
        row = {"corners": np.asarray(shape["corners"], dtype=float).tolist(),
               "land": bool(shape["land"]),
               "off": np.flatnonzero(off).astype(int).tolist()}
        if shape.get("plane"):
            row["plane"] = shape["plane"]
        if shape.get("height_m") is not None:
            row["height_m"] = float(shape["height_m"])
        out.append(row)
    return {"shapes": out, "grid": [int(rows), int(columns)], "radius_km": radius_km}


def tile_edges(z: np.ndarray, land: np.ndarray, lat: np.ndarray, lon: np.ndarray,
               edges: Optional[Mapping[str, Any]], cell_km: float, *, sea_level: float = 0.0):
    """A continent or region tile's ground with each crisp edge as its coast
    (:func:`task_edges`): within :data:`EDGE_BAND_CELLS` world cells of an
    edge, land on its land side and sea on the other, the heights on a
    straight ramp through it (:func:`crisp_heights`). ``lat`` and ``lon``
    are the tile's fine cells', ``cell_km`` their size. Returns the heights,
    the land and the cells held; None for those, and the same arrays, when
    no edge is near."""
    if not edges:
        return z, land, None
    rows, columns = edges["grid"]
    radius_km = float(edges["radius_km"])
    lat = np.asarray(lat, dtype=float)
    lon = np.asarray(lon, dtype=float)
    world = (np.clip(np.floor((90.0 - lat) * rows / 180.0), 0, rows - 1).astype(np.int64) * columns
             + np.floor((lon + 180.0) * columns / 360.0).astype(np.int64) % columns)
    shapes = [{"corners": np.asarray(shape["corners"], dtype=float), "land": shape["land"],
               "off": shape.get("off") or [], "plane": shape.get("plane"),
               "height_m": shape.get("height_m")}
              for shape in edges["shapes"]]
    band_km = EDGE_BAND_CELLS * math.pi * radius_km / rows

    def off(shape):
        return np.isin(world, shape["off"]) if shape["off"] else None

    field = edge_field(lat, lon, shapes, radius_km, band_km, off=off)
    if field is None:
        use = np.zeros(np.shape(z), dtype=bool)
    else:
        use = np.isfinite(field)
        z = crisp_heights(z, field, cell_km, sea_level=sea_level, use=use)
        land = np.where(use, field > 0.0, land)
    for shape in shapes:
        if shape["height_m"] is None:
            continue
        # A built island's paving: every cell inside the drawn wall stands
        # at its height, right up to the wall (not on the ramp a natural
        # shore rises on) and all across it, so no generated hill or hollow
        # is left on the paving. Not where the edge field says sea (a
        # nearer edge's water side) or the world's cells disagree with it.
        paved = shape_inside(lat, lon, shape, radius_km) & ~(use & ~land)
        skip = off(shape)
        if skip is not None:
            paved &= ~skip
        if paved.any():
            z = np.where(paved, sea_level + float(shape["height_m"]), z)
            land = land | paved
            use = use | paved
    if not use.any():
        return z, land, None
    return z, land, use

