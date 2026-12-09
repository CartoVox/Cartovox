"""Plates and relief on a plane (docs/design/flat-worlds.md, section 3.6).

The globe's tectonics (world/tectonics.py) move plates by rotations about
Euler poles and measure everything by arcs on the unit sphere. On a plane a
rigid plate moves by a translation and a turn about a point,
``v(p) = t + omega x (p - c)``, and distances are straight. This is P1's
planar tectonics:

1. **Plates.** Seeds spread over the world's cells (each the farthest of a
   few random tries from the seeds before it), a noise-warped Voronoi of
   the plane, each plate given a drift and a slow turn.
2. **Continental crust.** Warped blobs round a few centres, sized so the
   crust is a little more than the land the world asks for; on a ``sea``
   edge the centres stay clear of the edge.
3. **Boundaries.** Every pair of neighbouring cells on two plates is
   classified by the plates' motion across it: closing is convergent,
   opening divergent, sliding past transform. Each class's distance field
   comes from the planar distance transform, carrying which crusts met.
4. **Relief.** Shields and basins on the crust; collision ranges where two
   continents close, a coastal range and a trench offshore where an ocean
   plate goes under a continent, island arcs where two ocean plates close;
   rifts where a continent opens, mid-ocean ridges and an abyss that
   deepens away from them; noise at several scales.
5. **The sea.** The sea level is solved over the world's cells for the
   target land fraction. On a ``sea`` edge (and round any outline that is
   not a wall) the ground sinks toward the edge so a ring of sea runs
   round the world; outside the outline is the void, never land.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np

from .sphere import Noise3D

#: Boundary classes (``btype``), as the globe's tectonics numbers them.
NONE, CONVERGENT, DIVERGENT, TRANSFORM = 0, 1, 2, 3
#: Which crusts met at a convergent boundary.
CONT_CONT, CONT_OCEAN, OCEAN_OCEAN = 1, 2, 3
#: The area of sheet per plate, km2: a sheet of 24 million km2 has a dozen.
KM2_PER_PLATE = 2.0e6
PLATE_RANGE = (4, 40)
#: The area of sheet per continent, km2.
KM2_PER_CONTINENT = 6.0e6
CONTINENT_RANGE = (1, 9)
#: Crust is this much more than the land asked for: the shelves.
CRUST_OVER_LAND = 1.35
#: Plate drift, cm/yr, and turn, degrees per Myr.
DRIFT_CM_YR = (1.0, 8.0)
TURN_DEG_MYR = 0.6
#: Relative motion across a boundary below this share of the fastest is a
#: transform boundary.
TRANSFORM_SHARE = 0.25
#: How far a sea edge's sinking reaches in from the edge, as a share of the
#: sheet's shorter side, and the share of that always under the sea.
EDGE_SINK_SHARE = 0.09
EDGE_SEA_SHARE = 0.25
EDGE_SINK_M = 3500.0
#: Land heights are bent along a power curve so lowland is broad and high
#: ground narrow: a world's land is mostly low, as Earth's (median about
#: 400 m) is.
HYPSOMETRY_POWER = 1.6


@dataclass
class FlatTectonics:
    """The planar tectonics' fields, on the flat world's grid."""

    elevation: np.ndarray
    land: np.ndarray
    plate_id: np.ndarray
    btype: np.ndarray
    continental: np.ndarray
    vel_e: np.ndarray
    vel_n: np.ndarray
    sea_level_m: float
    plates: list = field(default_factory=list)
    globe_biomes: np.ndarray | None = None


def plate_count(grid) -> int:
    lo, hi = PLATE_RANGE
    return int(np.clip(round(grid.world_area_km2 / KM2_PER_PLATE), lo, hi))


def continent_count(grid) -> int:
    lo, hi = CONTINENT_RANGE
    return int(np.clip(round(grid.world_area_km2 / KM2_PER_CONTINENT), lo, hi))


def _level(grid, values, share_below):
    """The value with ``share_below`` of the world under it: by cells on a
    sheet of equal cells, by area on a doughnut, whose outer cells are
    wider than its inner (world/planar_grid.py ``TorusGrid``)."""
    inside = grid.inside
    if grid.torus is None:
        return float(np.quantile(values[inside], share_below))
    held = values[inside]
    order = np.argsort(held, kind="stable")
    area = grid.cell_area_km2[inside][order]
    total = np.cumsum(area)
    at = int(np.searchsorted(total, share_below * total[-1]))
    return float(held[order][min(at, held.size - 1)])


def edge_distance_km(grid) -> np.ndarray | None:
    """Every cell's distance to the world's edge: the sheet's edge for a
    rectangle, the void for an outline; None on a torus, which has none."""
    if grid.edge == "ring":
        return grid.height_km / 2.0 - np.abs(grid.y2d_km)
    if grid.wraps:
        return None
    if grid.inside.all():
        half_w = grid.width_km / 2.0
        half_h = grid.height_km / 2.0
        return np.minimum(half_w - np.abs(grid.x2d_km), half_h - np.abs(grid.y2d_km))
    dist, _ = grid.distance_to(~grid.inside)
    return dist


def _spread_seeds(grid, rng, count: int, allowed: np.ndarray, tries: int = 8):
    """``count`` cells of ``allowed`` spread apart: each the farthest of a
    few random tries from the seeds before it."""
    cells = np.flatnonzero(allowed.reshape(-1))
    xs = grid.x2d_km.reshape(-1)
    ys = grid.y2d_km.reshape(-1)
    chosen = [int(rng.choice(cells))]
    for _ in range(count - 1):
        tried = rng.choice(cells, size=min(tries, cells.size), replace=False)
        best, best_d = int(tried[0]), -1.0
        for cell in tried:
            d = min(float(grid.distance_km(xs[cell], ys[cell], xs[c], ys[c])) for c in chosen)
            if d > best_d:
                best, best_d = int(cell), d
        chosen.append(best)
    return [(float(xs[c]), float(ys[c])) for c in chosen]


def _voronoi(grid, seeds, wx, wy):
    """Each cell's nearest seed, read at the cell moved by the warp."""
    best = np.full((grid.h, grid.w), np.inf)
    owner = np.zeros((grid.h, grid.w), dtype=np.int32)
    px = grid.x2d_km + wx
    py = grid.y2d_km + wy
    for index, (sx, sy) in enumerate(seeds):
        d = grid.distance_km(px, py, sx, sy)
        nearer = d < best
        best = np.where(nearer, d, best)
        owner = np.where(nearer, index, owner)
    return owner


def _boundaries(grid, plate_id, vel_e, vel_n, crust):
    """Boundary class, closing speed and which crusts met, per cell."""
    h, w = plate_id.shape
    closing = np.zeros((h, w))
    touching = np.zeros((h, w), dtype=bool)
    other_crust = np.zeros((h, w), dtype=bool)
    # East and north neighbours: the normal from this cell to that one.
    for shift_x, shift_y, nx, ny in ((-1, 0, 1.0, 0.0), (1, 0, -1.0, 0.0),
                                     (0, 1, 0.0, 1.0), (0, -1, 0.0, -1.0)):
        if shift_x:
            other = grid.roll_x(plate_id, shift_x)
            oe, on = grid.roll_x(vel_e, shift_x), grid.roll_x(vel_n, shift_x)
            oc = grid.roll_x(crust, shift_x)
        else:
            other = grid.roll_y(plate_id, shift_y)
            oe, on = grid.roll_y(vel_e, shift_y), grid.roll_y(vel_n, shift_y)
            oc = grid.roll_y(crust, shift_y)
        differs = other != plate_id
        # Positive when this cell moves toward the other faster than it
        # moves toward this one: the gap between them closes.
        rate = (vel_e - oe) * nx + (vel_n - on) * ny
        stronger = differs & (np.abs(rate) > np.abs(closing))
        closing = np.where(stronger, rate, closing)
        touching |= differs
        # Continental crust across any of the boundary's sides.
        other_crust |= differs & oc
    fastest = max(float(np.abs(closing[touching]).max()) if touching.any() else 0.0, 1e-9)
    btype = np.zeros((h, w), dtype=np.int8)
    btype[touching & (closing > TRANSFORM_SHARE * fastest)] = CONVERGENT
    btype[touching & (closing < -TRANSFORM_SHARE * fastest)] = DIVERGENT
    btype[touching & (np.abs(closing) <= TRANSFORM_SHARE * fastest)] = TRANSFORM
    kind = np.zeros((h, w), dtype=np.int8)
    both = crust & other_crust
    neither = ~crust & ~other_crust
    kind[touching] = CONT_OCEAN
    kind[touching & both] = CONT_CONT
    kind[touching & neither] = OCEAN_OCEAN
    return btype, closing / fastest, kind


def _bump(d, width):
    return np.exp(-(d / width) ** 2)


def globe_terrain(grid, cfg, destination=None, *, source=None):
    """The globe floor and its finished rims, also used for the picker's relief.
    Its heights depend on the source and rim noise, independently of the plates."""
    from .ringworld import finish_rims, globe_floor
    floor, biomes = globe_floor(grid, cfg, destination, source=source)
    rim_noise = grid.fbm(Noise3D(int(cfg.seed) + 101), 5, 3.0, 2.05, 0.55, offset=351.0)
    return finish_rims(grid, cfg, floor, rim_noise), floor > 0, biomes


def build(grid, cfg, rng: np.random.Generator, *, destination=None, globe_source=None) -> FlatTectonics:
    """The flat world's plates, crust and relief, re-datumed to its sea."""
    noise = Noise3D(int(cfg.seed) + 101)
    inside = grid.inside
    edge_km = edge_distance_km(grid)
    short_km = min(grid.width_km, grid.height_km)
    sink_km = EDGE_SINK_SHARE * short_km
    sinks = edge_km is not None and (grid.edge == "sea" or not inside.all())
    sinks = sinks and grid.edge != "walled"

    # 1. Plates: a warped Voronoi of spread seeds, each with a drift and a turn.
    n_plates = plate_count(grid)
    seeds = _spread_seeds(grid, rng, n_plates, inside)
    warp_km = float(cfg.plate_boundary_warp) * math.sqrt(grid.world_area_km2 / n_plates) * 0.6
    wx = grid.fbm(noise, 4, 1.7, 2.0, 0.55, offset=0.0) * warp_km
    wy = grid.fbm(noise, 4, 1.7, 2.0, 0.55, offset=31.7) * warp_km
    plate_id = _voronoi(grid, seeds, wx, wy)
    plates = []
    vel_e = np.zeros((grid.h, grid.w))
    vel_n = np.zeros((grid.h, grid.w))
    for index, (sx, sy) in enumerate(seeds):
        speed = float(rng.uniform(*DRIFT_CM_YR))
        heading = float(rng.uniform(0.0, 2.0 * math.pi))
        turn = float(rng.uniform(-TURN_DEG_MYR, TURN_DEG_MYR))
        plates.append({"id": index, "x_km": round(sx, 1), "y_km": round(sy, 1),
                       "speed_cm_yr": round(speed, 2),
                       "heading_deg": round(math.degrees(heading) % 360.0, 1),
                       "turn_deg_myr": round(turn, 3)})
        mine = plate_id == index
        east, north = grid.offsets_km(sx, sy)
        # cm/yr from a turn: degrees per Myr x km is 1e5 cm per 1e6 yr.
        spin = math.radians(turn) * 0.1
        vel_e[mine] = (speed * math.cos(heading) - spin * north)[mine]
        vel_n[mine] = (speed * math.sin(heading) + spin * east)[mine]

    if grid.edge == "ring" and cfg.ring_globe:
        elevation, crust, globe_biomes = globe_terrain(grid, cfg, destination, source=globe_source)
        btype, _, _ = _boundaries(grid, plate_id, vel_e, vel_n, crust)
        return FlatTectonics(elevation=elevation, land=(elevation > 0) & inside,
                             plate_id=plate_id, btype=btype, continental=crust,
                             vel_e=vel_e, vel_n=vel_n, sea_level_m=0.0, plates=plates, globe_biomes=globe_biomes)

    # 2. Continental crust: warped blobs, sized for the land asked for.
    land_share = float(np.clip(float(cfg.target_land_fraction), 0.02, 0.95))
    n_continents = continent_count(grid)
    if grid.edge == "ring":
        # A belt's land layouts add blobs (world/ringworld.py continent_count).
        from .ringworld import continent_count as ring_continent_count
        n_continents = ring_continent_count(grid, cfg)
    allowed = inside.copy()
    if sinks:
        allowed &= edge_km > 2.2 * sink_km
        if not allowed.any():
            allowed = inside.copy()
    centres = _spread_seeds(grid, rng, n_continents, allowed)
    crust_area = min(0.97, land_share * CRUST_OVER_LAND) * grid.world_area_km2
    weights = rng.uniform(0.6, 1.4, n_continents)
    radii = np.sqrt(crust_area * weights / weights.sum() / math.pi)
    cx = grid.fbm(noise, 5, 3.0, 2.05, 0.55, offset=310.0)
    cy = grid.fbm(noise, 5, 3.0, 2.05, 0.55, offset=351.0)
    warp = float(cfg.craton_warp) * 3.0
    score = np.full((grid.h, grid.w), -np.inf)
    for (x0, y0), radius in zip(centres, radii):
        east, north = grid.offsets_km(x0, y0)
        de = east + cx * warp * radius
        dn = north + cy * warp * radius
        if grid.edge == "ring":
            # A belt's continents are sized to its width: a blob's radius
            # across is at most 45 % of the belt's width, and the rest of
            # its area stretches along the belt instead of over the rims.
            across = min(radius, 0.45 * grid.height_km)
            r = np.hypot(de * across / (radius * radius), dn / across)
        else:
            r = np.hypot(de, dn) / radius
        score = np.maximum(score, 1.0 - r)
    if grid.edge == "ring" and cfg.ring_landform in ("continental", "many"):
        from .ringworld import continental_shelves
        score = 0.15 * score + continental_shelves(grid, cfg, cy)
    score += 0.35 * grid.fbm(noise, 4, float(cfg.craton_gulf_scale), 2.0, 0.5, offset=77.0)
    if sinks:
        score -= 2.0 * np.clip(1.0 - edge_km / (2.0 * sink_km), 0.0, 1.0)
    province = None
    if grid.edge == "ring":
        from . import ring_landforms
        from .ringworld import shape_continents
        if cfg.ring_pattern_strength and cfg.ring_landform in ring_landforms.LAYOUTS:
            province = ring_landforms.province_for(grid, cfg, cy)
        score = shape_continents(score, grid, cfg, cy, province)
    elif grid.edge == "torus":
        from .torus_world import shape_continents
        score = shape_continents(score, grid, cfg, cy)
    cut = _level(grid, score, 1.0 - crust_area / grid.world_area_km2)
    crust = (score > cut) & inside
    soft = np.clip((score - cut) / 0.12 + 0.5, 0.0, 1.0)
    soft = grid.smooth(soft, passes=2, weight=0.5)

    # 3. Boundaries and their distance fields.
    btype, closing, kind = _boundaries(grid, plate_id, vel_e, vel_n, crust)
    d_conv, conv_kind = grid.distance_to(btype == CONVERGENT, labels=kind)
    _, conv_rate = grid.distance_to(btype == CONVERGENT, labels=np.abs(closing))
    d_div, _ = grid.distance_to(btype == DIVERGENT)
    d_tr, _ = grid.distance_to(btype == TRANSFORM)
    d_cont, _ = grid.distance_to(crust)

    # 4. Relief.
    max_m = float(cfg.max_orogeny_m)
    trench_m = float(cfg.trench_depth_m)
    ridge_m = float(cfg.ridge_height_m)
    shield = 450.0 + 380.0 * grid.fbm(noise, 5, 4.0, 2.0, 0.5, offset=5.1)
    basins = -260.0 * np.clip(grid.fbm(noise, 3, 2.2, 2.0, 0.5, offset=19.3), 0.0, 1.0)
    fabric = 0.55 + 0.45 * grid.ridged(noise, 6, 9.0, 2.05, 0.5, offset=13.1)
    if grid.edge == "torus":
        from .torus_world import ruggedness
        fabric = fabric * ruggedness(grid)
    rate = np.clip(conv_rate, 0.0, 1.0)
    collision = (conv_kind == CONT_CONT) * max_m * (0.45 + 0.55 * rate) * _bump(d_conv, 260.0)
    coastal = (conv_kind == CONT_OCEAN) * 0.55 * max_m * (0.4 + 0.6 * rate) * _bump(d_conv, 180.0)
    rift = -700.0 * _bump(d_div, 70.0)
    continental = shield + basins + (collision + coastal) * fabric + rift \
        + 120.0 * _bump(d_tr, 60.0) * fabric
    if province is not None:
        # The high ground on these chains belongs to each edifice. Preserve
        # plate relief as pattern strength fades back to the underlying crust.
        weight = 1 - (1 - cfg.ring_pattern_strength) ** 2
        volcanic = shield + basins + max_m * province.uplift * fabric
        continental = (1 - weight) * continental + weight * volcanic
    age = np.clip(d_div / 2500.0, 0.0, 1.0)
    ocean = -2600.0 - 2300.0 * np.sqrt(age) + ridge_m * 0.45 * _bump(d_div, float(cfg.ridge_reach_km))
    arc = (conv_kind == OCEAN_OCEAN) * 3800.0 * (0.4 + 0.6 * rate) \
        * _bump(np.abs(d_conv - 90.0), 55.0) * fabric
    trench_reach = float(cfg.trench_reach_km)
    trench = (conv_kind != CONT_CONT) * (trench_m + 4200.0) * _bump(d_conv, trench_reach) \
        * np.clip(d_cont / 120.0, 0.0, 1.0)
    ocean = ocean + arc + trench
    if grid.edge == "ring" and cfg.ring_landform in ("continental", "many", "inland", "isles", "belt"):
        # Lift shelf interiors above the shallows without adding mountains.
        continental += 700 * np.clip((score - cut) / 0.45, 0, 1)
    elev = soft * continental + (1.0 - soft) * ocean
    elev += 260.0 * grid.fbm(noise, 6, 8.0, 2.1, 0.52, offset=7.7)
    elev += 90.0 * grid.fbm(noise, 4, 26.0, 2.0, 0.5, offset=88.9)
    elev = grid.smooth(elev, passes=1, weight=0.35)

    # 5. The sea: the edge sinks, the level is solved, the void is held.
    if sinks:
        # Toward the deep sea, not deeper than it: a trench near the edge
        # keeps its depth.
        level = _level(grid, elev, 1.0 - land_share)
        towards = np.clip(1.0 - edge_km / sink_km, 0.0, 1.0) ** 1.5
        elev = elev + (np.minimum(elev, level - EDGE_SINK_M) - elev) * towards
    level = _level(grid, elev, 1.0 - land_share)
    if sinks:
        always_sea = edge_km < EDGE_SEA_SHARE * sink_km
        elev = np.where(always_sea, np.minimum(elev, level - 150.0), elev)
    elev = np.where(inside, elev, level - 4000.0)
    elevation = np.maximum(elev - level, trench_m).astype(np.float64)
    if province is not None:
        # Shallow aprons can connect neighbours under water even where the
        # sea level leaves separate islands. Keep the solved shoreline.
        water = np.minimum(elevation, 0)
        bank = (1 - (1 - cfg.ring_pattern_strength) ** 3) * province.shelf
        elevation += bank * (np.maximum(water, -100.) - water)
        elevation += cfg.ring_pattern_strength * province.trench * np.maximum(-1800, water)
        np.maximum(elevation, trench_m, out=elevation)
    top = float(elevation.max())
    if top > 0.0:
        above = elevation > 0.0
        elevation[above] = top * (elevation[above] / top) ** HYPSOMETRY_POWER
    if grid.edge == "ring":
        from .ringworld import finish_rims
        elevation = finish_rims(grid, cfg, elevation, cy)
    land = (elevation > 0.0) & inside
    return FlatTectonics(elevation=elevation, land=land, plate_id=plate_id, btype=btype,
                         continental=crust, vel_e=vel_e, vel_n=vel_n, sea_level_m=level,
                         plates=plates)
