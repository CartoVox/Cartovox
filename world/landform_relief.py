"""The world's own landforms in a continent or region map's ground.

The world finds and names tepuis, tower karst, mesa country, inselbergs
and badlands, among much else, from its saved rock, water and climate
(world/geosite_landforms.py). A world cell is tens of kilometres across, so
on the World map each is a marker on smooth ground. A continent or region
map's cells can be a kilometre or less: there the ground at each site takes
the landform's own shape (:func:`relief`), laid on the tile's fine ground
once it is eroded (world/continent_terrain.py ``tile_ground``), so the
erosion, whose routing reaches across the whole tile, wears the rest of the
ground as before:

==============  ===========================================================
kind            the shape laid on the ground
==============  ===========================================================
tepui           a flat-topped table with sheer walls, standing over a scree
                apron (Roraima, Auyán)
karst_towers    a field of steep, narrow towers rising from a plain
                (Guilin, Ha Long's hinterland)
mesa_country    flat-topped tables of a shared cap rock, their walls stepped
                in benches, standing apart over the worn plain between
                them (Monument Valley, the Colorado Plateau)
inselberg       a lone smooth dome, steepest at its foot (Uluru, Sugarloaf)
badlands        fine rills and knife-edged ribs (the Dakota Badlands)
==============  ===========================================================

The world's canyons are not laid here: a region's finer steps already cut
the world's rivers as valleys one cell wide and hundreds of metres deep
along their courses (world/continent_terrain.py ``course_valleys``), which
is a canyon's slot, and cutting deeper there would leave a hollow along the
river wherever the cut eased off downstream.

What keeps the water as it was:

* **Rivers run where they ran.** The tiles hold the world's river courses
  through whatever stands on them: the water is routed along the held
  courses and their channels are cut down from the reach above
  (world/continent_hydrology.py ``carve_channels``, a finer step's
  ``course_valleys``), so a river crossing a table cuts a gorge through it
  rather than being dammed by it.
* **No new lakes.** Towers, domes and mesas only raise the ground, and a
  tepui's top is set above the world's own table there, which stands over
  the ground round it. The small hollows left between towers, in the rills
  and on a table's knobs are shallower and narrower than the world's
  conditioning rule keeps as basins (world/continent_hydrology.py
  ``_preserved``): the water is routed over them and no lake stands in
  them.
* **Each cell keeps its mean.** Each cell takes the landform's mean over
  it, measured at enough points to see its grain, and what a step adds is
  taken back as a smooth field over each cell of the step above
  (world/continent_sculpt.py ``less_cell_means``), as an edit's mean is: a
  region's coarser step holds the landform as its cells' means, and each
  finer step adds the detail its own cells resolve.

A landform is laid on a map whose cells are no more than four times its
grain (:data:`GRAIN_KM`, :data:`LEAST_GRAIN_CELLS`); a coarser map, the
World map among them, keeps the smooth ground. Every number is a function
of the site and the cell's place on the sphere, so the same world gives the
same ground on every map, tile and worker.

Nothing here reads or writes a file.
"""

from __future__ import annotations

import math
from typing import Any, Dict, List, Mapping, Optional, Sequence

import numpy as np

#: The kinds laid in the ground, in the order they are laid.
KINDS = ("mesa_country", "badlands", "tepui", "inselberg", "karst_towers")
#: How far round the site each reaches, km: the landform falls to nothing
#: at this distance.
REACH_KM = {"tepui": 9.0, "karst_towers": 12.0, "mesa_country": 24.0, "inselberg": 4.0,
            "badlands": 12.0}
#: Each landform's grain, km: the size its shape is made of (a tepui's
#: table, the towers' spacing, a bench's width, the dome, the rills' spacing).
GRAIN_KM = {"tepui": 5.0, "karst_towers": 1.1, "mesa_country": 1.6, "inselberg": 2.4,
            "badlands": 0.8}
#: A landform is laid on a map whose cells are at most this many times its
#: grain; each cell measures it at enough points that its grain spans this
#: many of them, at most this many a side.
LEAST_GRAIN_CELLS = 0.25
GRAIN_SAMPLES = 3.0
MAX_SUBSAMPLES = 8

#: A tepui's table: its radius, the walls' width (km) and the apron's
#: height as a share of the table's. Its top stands this share of the
#: site's relief above the site's own height.
TEPUI_RADIUS_KM = 5.0
TEPUI_WALL_KM = 0.35
TEPUI_APRON = 0.18
TEPUI_TOP_SHARE = 0.4
TEPUI_MIN_RELIEF_M = 500.0
#: The top's knobs: their height (m) and spacing (km).
TEPUI_ROUGH_M = 14.0
TEPUI_ROUGH_KM = 0.7
#: Tower karst: lattice spacing (km), the share of lattice cells holding a
#: tower, the towers' radius as a share of the spacing, and their heights.
TOWER_SPACING_KM = 1.1
TOWER_SHARE = 0.75
TOWER_RADIUS = (0.2, 0.32)
TOWER_HEIGHT_M = (80.0, 300.0)
TOWER_RELIEF_SHARE = 0.8
#: An inselberg: its long and short radii (km), the dome's exponent (below
#: one is steepest at its foot) and its height as a share of the site's rise.
DOME_RADII_KM = (2.6, 1.7)
DOME_EXPONENT = 0.6
DOME_SHARE = 0.6
#: Mesa country: lattice spacing of the tables (km), the share of lattice
#: cells holding one, their radii as a share of the spacing, the cap's
#: height over the site as a share of its relief (each table a little
#: lower or higher), and the bench halfway down every wall.
MESA_SPACING_KM = 4.5
MESA_SHARE = 0.7
MESA_RADIUS = (0.13, 0.26)
MESA_CAP_SHARE = 0.3
MESA_BENCH = 0.45
#: Badlands: rill spacing (km) and depth (share of the site's relief, at
#: most the metres), under the world's least kept hollow.
RILL_KM = 0.8
RILL_SHARE = 0.06
RILL_MAX_M = 20.0


def _smoothstep(edge0: float, edge1: float, x):
    t = np.clip((np.asarray(x, dtype=np.float64) - edge0) / (edge1 - edge0), 0.0, 1.0)
    return t * t * (3.0 - 2.0 * t)


def _hash(i, j, k: int) -> np.ndarray:
    """0 to 1 from integer lattice cells and a salt: a 32-bit integer hash,
    the same on every machine."""
    i = np.asarray(i, dtype=np.int64) & 0xFFFFFFFF
    j = np.asarray(j, dtype=np.int64) & 0xFFFFFFFF
    h = (i * 374761393 + j * 668265263 + int(k) * 2246822519) & 0xFFFFFFFF
    h = ((h ^ (h >> 13)) * 1274126177) & 0xFFFFFFFF
    h = h ^ (h >> 16)
    return h.astype(np.float64) / 4294967296.0


def _value_noise(x, y, spacing_km: float, salt: int) -> np.ndarray:
    """-1 to 1, smooth between the hashed values of a lattice ``spacing_km``
    apart in the site's own plane."""
    u, v = np.asarray(x) / spacing_km, np.asarray(y) / spacing_km
    i, j = np.floor(u).astype(np.int64), np.floor(v).astype(np.int64)
    fu, fv = _smoothstep(0.0, 1.0, u - i), _smoothstep(0.0, 1.0, v - j)
    a, b = _hash(i, j, salt), _hash(i + 1, j, salt)
    c, d = _hash(i, j + 1, salt), _hash(i + 1, j + 1, salt)
    return 2.0 * ((a * (1 - fu) + b * fu) * (1 - fv) + (c * (1 - fu) + d * fu) * fv) - 1.0


def _salt(site: Mapping[str, Any]) -> int:
    """A site's own salt: its kind and place, to the ten-thousandth of a
    degree the sites are saved at."""
    lat = int(round(float(site["lat"]) * 1e4))
    lon = int(round(float(site["lon"]) * 1e4))
    return (KINDS.index(site["kind"]) * 7919 + lat * 31 + lon * 17) & 0x7FFFFFFF


def sites_of(geosites: Mapping[str, Any] | None) -> List[Dict[str, Any]]:
    """The world's found landforms of the kinds laid in the ground (the
    author's stamped ones are already in it), as the tiles read them."""
    out = []
    for site in (geosites or {}).get("sites") or []:
        if not isinstance(site, Mapping) or site.get("kind") not in KINDS or site.get("authored"):
            continue
        try:
            lat, lon = float(site["lat"]), float(site["lon"])
        except (KeyError, TypeError, ValueError):
            continue
        if not (math.isfinite(lat) and math.isfinite(lon)):
            continue
        row = {"kind": site["kind"], "lat": round(lat, 4), "lon": round(lon, 4),
               "elevation_m": float(site.get("elevation_m") or 0.0)}
        for name in ("relief_m",):
            if site.get(name) is not None:
                row[name] = float(site[name])
        out.append(row)
    out.sort(key=lambda s: (KINDS.index(s["kind"]), s["lat"], s["lon"]))
    return out


def world_sites(world_dir: str) -> List[Dict[str, Any]]:
    """:func:`sites_of` the saved world's geosites (world/geosites.py); none
    for a world whose saved fields cannot be read for them."""
    from .geosites import world_geosites
    try:
        return sites_of(world_geosites(world_dir))
    except (OSError, KeyError, ValueError):
        return []


def laid(kind: str, cell_km: float) -> bool:
    """Whether a map of ``cell_km`` cells lays a landform: its grain is at
    least :data:`LEAST_GRAIN_CELLS` of a cell, so its mean over a cell
    shows. A coarser cell's mean of it is laid too, so a region's finer
    step adds only the detail its own cells resolve."""
    return GRAIN_KM[kind] >= LEAST_GRAIN_CELLS * float(cell_km)


def subsamples(kind: str, cell_km: float) -> int:
    """Points a side each cell measures a landform at: enough that its grain
    spans :data:`GRAIN_SAMPLES` of them, at most :data:`MAX_SUBSAMPLES`."""
    need = GRAIN_SAMPLES * float(cell_km) / GRAIN_KM[kind]
    return int(min(MAX_SUBSAMPLES, max(1, math.ceil(need))))


def reaching(sites: Sequence[Mapping[str, Any]], frame, row0: int, row1: int, col0: int,
             col1: int) -> List[Dict[str, Any]]:
    """The sites a map of ``frame``'s cells shows whose reach touches rows
    ``row0:row1`` and columns ``col0:col1`` of its plane."""
    out = []
    cell = float(frame.cell_km)
    for site in sites:
        if not laid(site["kind"], cell):
            continue
        x, y = frame.forward_km(np.array([site["lat"]]), np.array([site["lon"]]))
        if not (np.isfinite(x[0]) and np.isfinite(y[0])):
            continue
        reach = 2.0 * REACH_KM[site["kind"]] / cell + 2.0
        col = (float(x[0]) - frame.x_min_km) / cell
        row = (frame.y_max_km - float(y[0])) / cell
        if row + reach >= row0 and row - reach < row1 and col + reach >= col0 \
                and col - reach < col1:
            out.append(dict(site))
    return out


def _local_km(site: Mapping[str, Any], lat: np.ndarray, lon: np.ndarray,
              radius_km: float):
    """East and north of the site, km, on the plane touching the sphere at
    it, and the cells on its side of the sphere."""
    a, b = math.radians(float(site["lat"])), math.radians(float(site["lon"]))
    centre = np.array([math.cos(a) * math.cos(b), math.cos(a) * math.sin(b), math.sin(a)])
    east = np.array([-math.sin(b), math.cos(b), 0.0])
    north = np.array([-math.sin(a) * math.cos(b), -math.sin(a) * math.sin(b), math.cos(a)])
    p, q = np.radians(lat), np.radians(lon)
    xyz = np.stack([np.cos(p) * np.cos(q), np.cos(p) * np.sin(q), np.sin(p)], axis=-1)
    near = xyz @ centre > 0.0
    return xyz @ east * radius_km, xyz @ north * radius_km, near


def _outline(x, y, salt: int, wander: float) -> np.ndarray:
    """The distance from the site with its outline wandering by ``wander``
    of itself: a few low harmonics of the bearing, phased by the site."""
    r = np.hypot(x, y)
    theta = np.arctan2(y, x)
    bend = np.zeros_like(r)
    for k, weight in ((2, 0.5), (3, 0.3), (5, 0.2)):
        bend += weight * np.sin(k * theta + 6.2832 * float(_hash(salt, k, 71)))
    return r * (1.0 + wander * bend)


def _fade(x, y, salt: int, wander: float, kind: str, start: float = 0.55) -> np.ndarray:
    """1 over a landform's field, falling to 0 at its wandering edge, which
    stays inside its reach (:data:`REACH_KM`) whichever way it wanders."""
    end = REACH_KM[kind] * (1.0 - wander)
    return 1.0 - _smoothstep(start * end, end, _outline(x, y, salt, wander))


def tepui(site, x, y, z) -> np.ndarray:
    """A flat-topped table: the ground inside its wandering outline set to
    the top's level, falling over sheer walls to a low scree apron raised
    round its foot. Set, not only raised, so a finer step's table is as flat
    as the coarser step's it refines."""
    salt = _salt(site)
    r = _outline(x, y, salt, 0.16)
    table = 1.0 - _smoothstep(TEPUI_RADIUS_KM - TEPUI_WALL_KM, TEPUI_RADIUS_KM + TEPUI_WALL_KM, r)
    apron = TEPUI_APRON * (1.0 - _smoothstep(TEPUI_RADIUS_KM, REACH_KM["tepui"], np.hypot(x, y)))
    relief = max(float(site.get("relief_m") or 0.0), TEPUI_MIN_RELIEF_M)
    top = float(site["elevation_m"]) + TEPUI_TOP_SHARE * relief
    # The top is bare rock worn into low knobs and joints, not a floor.
    rough = TEPUI_ROUGH_M * (_value_noise(x, y, TEPUI_ROUGH_KM, salt + 7)
                             + 0.5 * _value_noise(x, y, 0.5 * TEPUI_ROUGH_KM, salt + 8))
    rise = top + rough - z
    return np.where(table >= apron, table * rise, apron * np.maximum(rise, 0.0))


def karst_towers(site, x, y, z) -> np.ndarray:
    """A field of steep round-topped towers standing apart on a lattice,
    each jittered, sized and kept by a hash of its lattice cell."""
    salt = _salt(site)
    s = TOWER_SPACING_KM
    u, v = x / s, y / s
    i, j = np.floor(u).astype(np.int64), np.floor(v).astype(np.int64)
    relief = float(site.get("relief_m") or 0.0)
    tallest = float(np.clip(TOWER_RELIEF_SHARE * relief, *TOWER_HEIGHT_M))
    out = np.zeros(np.shape(x))
    # Each cell looks at its own lattice cell and the eight round it: a
    # tower can stand across a lattice edge.
    for di in (-1, 0, 1):
        for dj in (-1, 0, 1):
            ii, jj = i + di, j + dj
            keep = _hash(ii, jj, salt + 1) < TOWER_SHARE
            cx = ii + 0.2 + 0.6 * _hash(ii, jj, salt + 2)
            cy = jj + 0.2 + 0.6 * _hash(ii, jj, salt + 3)
            size = TOWER_RADIUS[0] + (TOWER_RADIUS[1] - TOWER_RADIUS[0]) * _hash(ii, jj, salt + 4)
            height = tallest * (0.45 + 0.55 * _hash(ii, jj, salt + 5))
            d = np.hypot(u - cx, v - cy) / size
            tower = height * np.clip(1.0 - d * d, 0.0, None) ** 0.3
            out = np.maximum(out, np.where(keep, tower, 0.0))
    return out * _fade(x, y, salt, 0.2, "karst_towers", 0.6)


def inselberg(site, x, y, z) -> np.ndarray:
    """A lone smooth dome, a little longer than wide, steepest at its foot."""
    salt = _salt(site)
    bearing = math.pi * float(_hash(salt, 1, 91))
    c, s = math.cos(bearing), math.sin(bearing)
    along, across = c * x + s * y, -s * x + c * y
    d = np.hypot(along / DOME_RADII_KM[0], across / DOME_RADII_KM[1])
    height = DOME_SHARE * float(site.get("relief_m") or 0.0)
    return height * np.clip(1.0 - d * d, 0.0, None) ** DOME_EXPONENT


def mesa_country(site, x, y, z) -> np.ndarray:
    """Flat-topped tables on a lattice, each jittered, sized and kept by a
    hash of its lattice cell: the ground raised to its cap inside a
    wandering outline, over a wall stepped by a bench halfway down."""
    salt = _salt(site)
    s = MESA_SPACING_KM
    u, v = x / s, y / s
    i, j = np.floor(u).astype(np.int64), np.floor(v).astype(np.int64)
    relief = float(site.get("relief_m") or 0.0)
    cap = float(site["elevation_m"]) + MESA_CAP_SHARE * relief
    wall = TEPUI_WALL_KM / s
    out = np.zeros(np.shape(x))
    for di in (-1, 0, 1):
        for dj in (-1, 0, 1):
            ii, jj = i + di, j + dj
            keep = _hash(ii, jj, salt + 11) < MESA_SHARE
            cx = ii + 0.25 + 0.5 * _hash(ii, jj, salt + 12)
            cy = jj + 0.25 + 0.5 * _hash(ii, jj, salt + 13)
            size = MESA_RADIUS[0] + (MESA_RADIUS[1] - MESA_RADIUS[0]) * _hash(ii, jj, salt + 14)
            top = cap + 0.15 * relief * (_hash(ii, jj, salt + 15) - 0.5)
            du, dv = u - cx, v - cy
            theta = np.arctan2(dv, du)
            bend = 1.0 + 0.2 * np.sin(3.0 * theta + 6.2832 * _hash(ii, jj, salt + 16)) \
                + 0.1 * np.sin(5.0 * theta + 6.2832 * _hash(ii, jj, salt + 17))
            r = np.hypot(du, dv) * bend
            # The cap's wall, then a bench, then the lower wall.
            upper = 1.0 - _smoothstep(size - wall, size + wall, r)
            lower = 1.0 - _smoothstep(size + 1.5 * wall, size + 2.5 * wall, r)
            table = (1.0 - MESA_BENCH) * upper + MESA_BENCH * lower
            out = np.maximum(out, np.where(keep, table * np.maximum(top - z, 0.0), 0.0))
    return out * _fade(x, y, salt, 0.25, "mesa_country")


def badlands(site, x, y, z) -> np.ndarray:
    """Fine rills between knife-edged ribs: a ridged pattern of crossing
    waves at the rills' spacing, the rills cut down from the ground."""
    salt = _salt(site)
    k = 2.0 * math.pi / RILL_KM
    turn = math.pi * float(_hash(salt, 2, 37))
    c, s = math.cos(turn), math.sin(turn)
    u, v = c * x + s * y, -s * x + c * y
    ribs = np.abs(np.cos(k * u + 1.3 * np.sin(0.37 * k * v)))
    spurs = np.abs(np.cos(0.61 * k * (u + v) + 0.9 * np.sin(0.29 * k * (u - v))))
    rilled = 1.0 - (0.7 * ribs + 0.3 * spurs)
    depth = min(RILL_SHARE * float(site.get("relief_m") or 0.0) or RILL_MAX_M, RILL_MAX_M)
    return -depth * rilled * _fade(x, y, salt, 0.25, "badlands", 0.5)


_SHAPES = {"tepui": tepui, "karst_towers": karst_towers, "inselberg": inselberg,
           "mesa_country": mesa_country, "badlands": badlands}


def relief(sites: Sequence[Mapping[str, Any]], lat: np.ndarray, lon: np.ndarray,
           z: np.ndarray, cell_km: float, planet_radius_km: float, *,
           land: np.ndarray) -> Optional[np.ndarray]:
    """What the landforms at ``sites`` add to the ground ``z`` at ``lat``,
    ``lon`` (a tile's window of ``cell_km`` cells), metres, on ``land``
    only; None when none reaches it. Each cell takes the landform's mean
    over it, measured at :func:`subsamples` points a side."""
    z = np.asarray(z, dtype=np.float64)
    change = None
    for site in sites:
        if not laid(site["kind"], cell_km):
            continue
        x, y, near = _local_km(site, lat, lon, planet_radius_km)
        within = near & (np.hypot(x, y) < REACH_KM[site["kind"]] + cell_km) & land
        if not within.any():
            continue
        rows, cols = np.nonzero(within)
        box = (slice(rows.min(), rows.max() + 1), slice(cols.min(), cols.max() + 1))
        bx, by = x[box], y[box]
        current = (z if change is None else z + change)[box]
        n = subsamples(site["kind"], cell_km)
        add = np.zeros(bx.shape)
        for a in range(n):
            for b in range(n):
                dx = ((a + 0.5) / n - 0.5) * cell_km
                dy = ((b + 0.5) / n - 0.5) * cell_km
                add += _SHAPES[site["kind"]](site, bx + dx, by + dy, current)
        add /= n * n
        if change is None:
            change = np.zeros(z.shape)
        change[box] += np.where(within[box], add, 0.0)
    if change is None or not np.any(change):
        return None
    return change
