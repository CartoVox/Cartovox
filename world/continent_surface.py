"""Surface and life on a continent tile's finer ground (docs/continent-maps.md, C5).

Runs once every tile's ground and water are stored (world/continent_generation.py),
a third pass of the tile pool. A tile's window reads the ground and water each
tile stored, as the water pass does, so two windows classify the same cells the
same way where they overlap. It writes ``standard/surface/<tile>.npz``.

* **Biomes, wetlands and canopy** are the world's own classifier
  (world/biomes.py ``classify``) run on the fine cells: the fine climate (C3)
  and its soil-water year, the fine slopes, lakes and rivers, and the water C4
  found keeping the ground wet (``wetland_water``: floods, lake shores, deltas),
  so bog, fen, marsh, swamp forest and salt marsh follow the fine ground. The
  classes an author made (described dune seas, built islands) are the world's.
* **Soils** are the world's soil rules (world/surface.py ``_profiles``) on the
  fine slopes, climate, biomes and bedrock. Catchments are counted in world
  cells and the distances to volcanoes and old interiors are the world's, as
  the rules were calibrated on them.
* **Resources** are the world's nine deposit potentials, read smoothly between
  its cells (provinces hundreds of km across), and its own rule for the primary
  class, prospectivity and diversity on the fine land and its rockiness.
* **Dunes** are the world's sand seas on the fine ground that is still dry,
  open and unfrozen; their type and drift are the world's.
* **Glacial legacy, karst and volcanic ground** are the world's, read between
  its cells onto the fine land: an ice age's reach, limestone's caves and
  sinkholes, and the volcanic fronts, rifts and hot ground of the geosites.
* **Wild life's realms** keep the world's lineage: each fine cell is in the
  realm whose world cells weigh most at its place, so a realm's edge runs as a
  line between the world's cells.
* **Farming** is the world's crop envelopes (world/domestication.py) on the
  fine climate, soil and slope: the farming potential and the count of wild
  crop stands; where farming came from is the world's.

A tile is a pure function of the world, the frame, the stored ground and water
and the tile, so tiles are the same bytes in any order on any number of workers.
"""

from __future__ import annotations

import math
import os
import time
from types import SimpleNamespace
from typing import Any, Dict, Mapping, Optional, Sequence

import numpy as np

from .continent_tiles import TileWindow, WorldCrop
from .sphere import smoothstep

SEASONS = ("midwinter", "spring", "midsummer", "autumn")

#: Names the rules a tile's surface is classified by; a change to them
#: classifies every tile's surface again on the ground and water already built.
#: continent-surface-2: the modern resource families, and offshore oil and
#: gas on the fine shelf sea.
#: continent-surface-3: ice from Köppen's line, a warmest season below 0 °C
#: (biomes.ICE_CAP_WARMEST_C).
SURFACE_ALGORITHM = "continent-surface-3"

#: Where a level keeps its tiles' surface archives.
SURFACE_DIR = "surface"

#: The world's resource potentials, in its archive's names.
RESOURCE_KEYS = ("hydrocarbons", "coal", "iron", "banded_iron", "copper", "precious",
                 "evaporites", "strategic", "geothermal", "uranium", "lithium",
                 "rare_earths", "bauxite", "phosphate", "diamonds", "offshore_hydrocarbons")

#: The world's fields the surface reads, cell by cell.
FIELDS = ("biome_id", "salt_pan", "coastal_tidal_range_m", "ice_fraction",
          "substrate_permeability", "glacial_erosion_m", "glacial_deposition_m",
          "glacial_lake_potential", "glacial_intensity", "dune_type_id", "dune_height_m",
          "dune_drift_deg", "dune_sand_thickness_m", "bio_realm", "farming_origin",
          *(f"resource_{key}" for key in RESOURCE_KEYS))

#: Measured once on the world's grid for every tile.
AID_FIELDS = ("_volcanic_km", "_old_interior", "_sinkhole_potential", "_cave_potential",
              "_volcanic_ground")

#: The stored ground and water the surface is classified on.
GROUND_FIELDS = ("elevation", "land", "temp_annual", "temp_warmest",
                 "temp_coldest", "precip_annual", "aridity", "snowpack_mm", "bedrock_id",
                 *(f"season_{s}_temperature" for s in SEASONS),
                 *(f"season_{s}_precip_mm" for s in SEASONS))
WATER_FIELDS = ("lake", "is_river", "drainage_km2", "wetland_water", "lake_regime_id",
                "floodplain_exposure", "floodplain_width_km", "delta")

#: The surface fields a tile keeps, with their archive types: the world
#: archive's, except the 0-1 deposit and cave potentials, kept at half
#: precision (a thousandth is finer than the rules that make them).
TILE_FIELDS = {
    "biome_id": np.int16, "canopy": np.float32,
    "soil_id": np.int16, "soil_depth_m": np.float32, "soil_fertility": np.float32,
    "soil_rockiness": np.float32, "soil_drainage": np.float32,
    "soil_organic_carbon": np.float32,
    **{f"resource_{key}": np.float16 for key in RESOURCE_KEYS},
    "resource_primary_id": np.int16, "resource_prospectivity": np.float32,
    "resource_diversity": np.int16, "resource_development_potential": np.float32,
    "dune_type_id": np.int8, "dune_height_m": np.float32, "dune_drift_deg": np.float32,
    "dune_sand_thickness_m": np.float32,
    "glacial_intensity": np.float32,
    "sinkhole_potential": np.float16, "cave_potential": np.float16,
    "volcanic_ground": np.int16,
    "bio_realm": np.int16,
    "farming_potential": np.float32, "wild_crop_count": np.int16, "farming_origin": np.int16,
}

#: Classes an author makes, not the climate: the world's stand.
AUTHORED_BIOMES = ("sand_dunes", "built_ground")


# ---------------------------------------------------------------------------
# Measured once on the world
# ---------------------------------------------------------------------------

def world_aids(world_dir: str, grid, fields: Mapping[str, np.ndarray], cfg) -> Dict[str, np.ndarray]:
    """What every tile's surface reads off the world's whole grid: the
    soils' distance to volcanic ground and the old interiors (world/surface.py
    ``_parent_material`` on the world's own fields), the karst potentials
    (world/geosite_caves.py) and the volcanic ground the geosites tint
    (world/geosites.py, measured afresh: nothing is cached in the world)."""
    from .surface import SurfaceGeology
    land = np.asarray(fields["land"], dtype=bool)
    shape = land.shape
    zeros = np.zeros(shape)
    out: Dict[str, np.ndarray] = {}
    if "biome_id" in fields:
        tectonics = SimpleNamespace(
            btype=np.asarray(fields.get("boundary_type", zeros), dtype=np.int16),
            continental_mask=np.asarray(fields.get("continental_crust", land), dtype=bool),
            igneous_province_intensity=np.asarray(
                fields.get("igneous_province_intensity", zeros), dtype=float))
        if "surface_crust_age_myr" in fields:
            # The crust age the world's soils read their old interiors from
            # (its foundation's, or the one it derived from them).
            tectonics.foundation_crust_age_myr = np.asarray(fields["surface_crust_age_myr"],
                                                            dtype=float)
        climate = SimpleNamespace(temp_annual=np.asarray(fields["temp_annual"], dtype=float))
        hydrology = SimpleNamespace(max_slope=np.asarray(
            fields.get("terrain_slope_m_m", zeros), dtype=float))
        surface = SurfaceGeology(grid, cfg, fields["elevation"], land, tectonics, climate,
                                 hydrology, fields["biome_id"],
                                 np.asarray(fields.get("aridity", zeros), dtype=float))
        surface._parent_material()
        out["_volcanic_km"] = np.minimum(surface.volcanic_distance_km, 1.0e6).astype(np.float32)
        out["_old_interior"] = np.asarray(surface.old_interior, dtype=np.float32)
    try:
        from .geosite_maps import karst_native
        karst = karst_native(world_dir)
        out["_sinkhole_potential"] = np.asarray(karst["sinkhole_potential"], dtype=np.float32)
        out["_cave_potential"] = np.asarray(karst["cave_potential"], dtype=np.float32)
    except (OSError, KeyError, ValueError):
        pass
    try:
        from .geosites import build
        out["_volcanic_ground"] = np.asarray(build(world_dir)["_volcanic_ground"], dtype=np.int16)
    except (OSError, KeyError, ValueError, TypeError):
        pass
    return out


# ---------------------------------------------------------------------------
# The window as the world's classifiers read a grid
# ---------------------------------------------------------------------------

class PlaneGrid:
    """A tile window's fine cells as the sphere grid the world's classifiers
    read (``sphere.Grid``): their positions, their sizes, neighbours that
    repeat the window's edge rather than wrap, and smoothing over them.

    The window's outermost ring of cells is given an area no patch can fall
    below, so a patch the window cuts off (a desert reaching past it) is never
    taken for a small one: only patches the window holds whole are folded."""

    def __init__(self, window: TileWindow, radius_km: float):
        self.h, self.w = window.shape
        self.radius_km = float(radius_km)
        self.cell_km = float(window.cell_km)
        self.lat2d_deg = np.asarray(window.lat, dtype=float)
        self.lon2d_deg = np.asarray(window.lon, dtype=float)
        self.lat2d = np.deg2rad(self.lat2d_deg)
        self.lon2d = np.deg2rad(self.lon2d_deg)
        cos_lat = np.cos(self.lat2d)
        self.xyz = np.stack((cos_lat * np.cos(self.lon2d), cos_lat * np.sin(self.lon2d),
                             np.sin(self.lat2d)), axis=-1)
        self.dlat_km = self.cell_km
        self.dlon_km = np.full((self.h, self.w), self.cell_km)
        area = np.full((self.h, self.w), self.cell_km ** 2)
        area[[0, -1], :] = 1.0e12
        area[:, [0, -1]] = 1.0e12
        self.cell_area_km2 = area
        self.gpu_backend = None

    def roll_x(self, a, n):
        from .frames import _clamped_shift
        return _clamped_shift(np.asarray(a), int(n), axis=1)

    def roll_y(self, a, n):
        from .frames import _clamped_shift
        return _clamped_shift(np.asarray(a), int(n), axis=0)

    def neighbors8(self, a):
        """The 8 neighbours in ``sphere.Grid``'s order (N, NE, E, SE, S, SW, W, NW)."""
        n = self.roll_y(a, 1)
        s = self.roll_y(a, -1)
        return np.stack([n, self.roll_x(n, -1), self.roll_x(a, -1), self.roll_x(s, -1),
                         s, self.roll_x(s, 1), self.roll_x(a, 1), self.roll_x(n, 1)])

    def smooth(self, field, passes=1, weight=0.5, isotropic=True):
        """``sphere.Grid.smooth``'s stencil, on the window. The globe's
        east-west row spread (GR3) is not applied here: ``isotropic`` is
        taken for the same calls and changes nothing."""
        out = np.asarray(field, dtype=np.float64).copy()
        for _ in range(int(passes)):
            north, south = self.roll_y(out, 1), self.roll_y(out, -1)
            card = (north + self.roll_x(out, -1) + south + self.roll_x(out, 1)) * 0.175
            diag = (self.roll_x(north, -1) + self.roll_x(south, -1) + self.roll_x(south, 1)
                    + self.roll_x(north, 1)) * 0.075
            out = out * (1.0 - weight) + (card + diag) * weight
        return out


# ---------------------------------------------------------------------------
# On the tile
# ---------------------------------------------------------------------------

def _weighted_class(crop: WorldCrop, ids: np.ndarray, fy, fx, shape) -> np.ndarray:
    """Each fine cell's class: the one whose world cells weigh most at its
    place, read smoothly between their centres (as the plates are,
    world/continent_geology.py), so an edge runs between the world's cells."""
    best = np.full(shape, 0.0)
    out = np.full(shape, -1, dtype=np.int64)
    # A fine coast past the world's own takes the nearest class, not "none".
    for value in [v for v in np.unique(ids).tolist() if v >= 0]:
        weight = crop.bilinear((ids == value).astype(float), fy, fx)
        better = weight > best
        best = np.where(better, weight, best)
        out = np.where(better, value, out)
    return out


def world_scale_grade(window: TileWindow, crop: WorldCrop, z: np.ndarray,
                      texture: float = 0.0) -> np.ndarray:
    """The grade the world's classifiers read on the fine ground, m/m.

    Their grades (a bog's flat, dissected country, a closed canopy's gentle
    ground) are thresholds calibrated on the world's cell-to-cell slope, and a
    threshold does not keep a share when the slope it reads spreads out:
    - cell to cell on the fine ground every hillside steepens and the flats
      all but vanish (bog a fifth of the world's share);
    - over a world cell's length, even with each world cell's mean kept to
      the world's, the wider spread puts more cells under the bog's grade
      (bog half as much again as the world's).
    So they read the world's own slope, smoothly between its cells; the fine
    ground speaks through the fine climate, lakes, rivers and the water that
    keeps it wet (docs/scientific-evidence/continent-c5-2026-10-29). A world
    without a saved slope reads the fine ground's over a world cell's length.

    ``texture`` (a region's finer steps, world/region_surface.py) lets the
    fine ground shade that grade by :func:`ground_texture`: read smoothly
    between cells a hundred kilometres apart, a bog's edge on a region map
    was an arc of the world's cells, not the lie of the land."""
    world = crop.fields.get("terrain_slope_m_m")
    if world is None:
        return _grade_over(z, window.cell_km, window.factor)
    fy, fx = crop.local(window.lat, window.lon)
    base = np.maximum(crop.bilinear(np.asarray(world, dtype=float), fy, fx), 0.0)
    if texture <= 0.0:
        return base
    return base * ground_texture(z, window.cell_km, window.factor, texture)


#: Below the tundra's line on a region map the canopy thins to nothing over
#: this many degrees of the warmest month, °C.
TREELESS_C = 4.0
#: The flattest grade the texture reads, m/m: a lake's floor or a delta
#: has no grade to compare.
TEXTURE_FLOOR = 1e-4
#: The most the texture steepens or flattens the world's grade, either way.
TEXTURE_RANGE = 4.0


def ground_texture(z: np.ndarray, cell_km: float, factor: int, strength: float) -> np.ndarray:
    """How much steeper or flatter the fine ground is than the ground round
    it, as a factor on the world's grade: its grade over a cell above's
    length (``factor`` cells), smoothed over half that, against the
    geometric mean of the same within a cell above all round, raised to
    ``strength``. The median factor is one, so the world's grade still sets
    how much of the country is flat; the fine ground sets where. Every
    reading lies within three cells above of the cell, inside the margin
    every tile's window keeps, so two tiles read a cell alike."""
    from .continent_climate import _box_mean
    reach = max(1, int(factor))
    grade = _grade_over(np.asarray(z, dtype=float), cell_km, reach)
    local = _box_mean(np.log(np.maximum(grade, TEXTURE_FLOOR)), max(1, reach // 2))
    around = _box_mean(local, reach)
    return np.clip(np.exp(float(strength) * (local - around)), 1.0 / TEXTURE_RANGE,
                   TEXTURE_RANGE)


def _grade_over(z: np.ndarray, cell_km: float, factor: int) -> np.ndarray:
    """The steepest drop of ``z`` smoothed over ``factor`` cells to the
    cells ``factor`` away, m/m."""
    from .continent_climate import _box_mean
    factor = max(1, int(factor))
    smooth = _box_mean(z, max(1, factor // 2))
    height, width = z.shape
    rows = np.arange(height)
    cols = np.arange(width)
    best = np.zeros(z.shape)
    for dy in (-1, 0, 1):
        for dx in (-1, 0, 1):
            if not (dy or dx):
                continue
            r = np.clip(rows + dy * factor, 0, height - 1)
            c = np.clip(cols + dx * factor, 0, width - 1)
            step = math.hypot(dy, dx) * factor * cell_km * 1000.0
            np.maximum(best, (smooth - smooth[np.ix_(r, c)]) / step, out=best)
    return best


def _world_folded_deserts(biome: np.ndarray, world_biome: np.ndarray,
                          world_aridity: np.ndarray, land: np.ndarray) -> np.ndarray:
    """Fine desert the world folded into the country round it.

    A desert is a region, not a county (``biomes.fold_small_deserts``): the
    world measured each dry patch whole and folded the small ones. A tile
    sees a patch only as far as its window, so where the world's own cell is
    desert-dry but the world folded it, the fine cell takes the world's
    class: the fold is the world's, at the scale it was decided."""
    from .biomes import BIOME_INDEX, DESERT_CLASSES
    deserts = [BIOME_INDEX[key] for key in DESERT_CLASSES]
    folded = land & np.isin(biome, deserts) & ~np.isin(world_biome, deserts) \
        & (world_aridity < 0.5) & (world_biome >= BIOME_INDEX["ice_cap"])
    return np.where(folded, world_biome, biome).astype(np.int16)


def _wetland_sources(window, ground, land, lake, river, grade, weights) -> np.ndarray:
    """What keeps the fine ground wet: the water C4 found (``wetland_water``),
    and C4's own rules (``continent_hydrology._wetland_water``) read again on
    the grade the classifier reads. C4 judged the flats by the fine cell's own
    slope, under which a floodplain's marsh all but vanished (one region's
    marsh 19% of the world's ground, 0.1% of the fine); every source C4 found
    is kept, and a flat the world's grade finds is added."""
    from .continent_hydrology import _wetland_water
    found = np.asarray(ground["wetland_water"], dtype=float).round().astype(np.int8)
    rules = _wetland_water(window, ground, land & ~lake, lake, river,
                           np.asarray(ground["floodplain_width_km"], dtype=float),
                           np.asarray(ground["delta"], dtype=float) > 0.5, grade, weights)
    return np.where(found > 0, found, rules).astype(np.int8)


def _intertidal(z, land, sea, tide_range, cell_km):
    """The tidal flats of the fine coast, by the world's own rule
    (world/tides.py): a shore cell's share of the beach band below half the
    coastal tide."""
    from .regional_refinement_geometry import _neighbourhood
    coast = land & _neighbourhood(sea, np.max)
    half = 0.5 * tide_range
    scale = max(8.0, 0.7 * cell_km)
    share = np.clip((half + scale - z) / scale, 0.0, 1.0)
    share = share * share * (3.0 - 2.0 * share)
    width = np.clip(tide_range / (0.0035 * 1000.0), 0.0, 20.0)
    cap = np.clip(0.5 * width / cell_km, 0.0, 0.65)
    return coast & (share * cap > 0.001)


def tile_surface(window: TileWindow, crop: WorldCrop, ground: Mapping[str, np.ndarray], cfg, *,
                 weights: Sequence[float],
                 samples: Mapping[str, Mapping[str, float]],
                 painted: Optional[Mapping[str, Any]] = None,
                 texture: float = 0.0,
                 peat: Optional[Mapping[str, Any]] = None) -> Dict[str, np.ndarray]:
    """The surface and life fields of one tile's window, on the ground and
    water every tile stored (``continent_hydrology.assemble``). ``painted``
    is a drawn region's biome guide on the window (world/region_drawing.py),
    followed as the world import follows one; ``texture`` is the fine
    ground's say in the grade (:func:`world_scale_grade`) and ``peat`` a
    region map's patches of wetter ground (region_surface.peat_ground)."""
    from .allocator import release_freed_blocks
    from .biomes import BIOME_INDEX, classify
    from .disc_shape import ROUND_FIELDS, plane_xy, round_bodies, round_share
    from .soil_water import canopy_interception, solve
    fields = crop.fields
    shape = window.shape
    z = np.asarray(ground["elevation"], dtype=float)
    land = np.asarray(ground["land"], dtype=bool)
    slope = world_scale_grade(window, crop, z, texture)
    lake =np.asarray(ground["lake"], dtype=float) > 0.5
    river = (np.asarray(ground["is_river"], dtype=float) > 0.5) & land
    fy, fx = crop.local(window.lat, window.lon)
    row, col = crop.cell_of(window.lat, window.lon)

    def raw(name, default=0.0):
        value = fields.get(name)
        return np.full(crop.shape, default) if value is None else np.asarray(value)

    def smooth(name, default=0.0):
        return crop.bilinear(raw(name, default).astype(float), fy, fx)

    def nearest(name, default=0.0):
        return raw(name, default)[row, col]

    world_land = raw("land", 0).astype(float)
    land_share = crop.bilinear(world_land, fy, fx)

    def land_smooth(name, default=0.0):
        # A field of the world's land, read between its land cells only: a
        # fine coast past the world's own would otherwise blend in the sea's
        # zeros (a mountain belt's ores halved at the shore).
        total = crop.bilinear(raw(name, default).astype(float) * world_land, fy, fx)
        return np.where(land_share > 1e-6, total / np.maximum(land_share, 1e-6),
                        nearest(name, default))

    # -- the climate as the classifier reads it ------------------------------
    weights = np.asarray(weights, dtype=float)
    weights = weights / max(float(weights.sum()), 1e-12)
    temps = np.stack([np.asarray(ground[f"season_{s}_temperature"], dtype=float) for s in SEASONS])
    rains = np.stack([np.maximum(np.asarray(ground[f"season_{s}_precip_mm"], dtype=float), 0.0)
                      for s in SEASONS])
    precip = np.asarray(ground["precip_annual"], dtype=float)
    rows_i, cols_i = np.indices(shape)
    warm_idx, cold_idx = temps.argmax(axis=0), temps.argmin(axis=0)
    order = np.argsort(temps, axis=0)
    weighted = rains * weights[:, None, None]
    warm_half = (weighted[order[2], rows_i, cols_i] + weighted[order[3], rows_i, cols_i])
    cold_half = (weighted[order[0], rows_i, cols_i] + weighted[order[1], rows_i, cols_i])
    seasons = {season: {"precip_mm": rains[k], "temperature": temps[k], "precip_raw": rains[k],
                        "declination_deg": float((samples.get(season) or {})
                                                 .get("declination_deg", 0.0)),
                        "stellar_flux_wm2": (samples.get(season) or {}).get("stellar_flux_wm2")}
               for k, season in enumerate(SEASONS)}
    climate = SimpleNamespace(
        temp_annual=np.asarray(ground["temp_annual"], dtype=float),
        temp_warmest=np.asarray(ground["temp_warmest"], dtype=float),
        temp_coldest=np.asarray(ground["temp_coldest"], dtype=float),
        precip_annual=precip, precip_wettest=rains.max(axis=0), precip_driest=rains.min(axis=0),
        precip_warm_season=rains[warm_idx, rows_i, cols_i],
        precip_cold_season=rains[cold_idx, rows_i, cols_i],
        precip_warm_half=warm_half, precip_cold_half=cold_half,
        precip_warm_half_share=warm_half / np.maximum(warm_half + cold_half, 1e-9),
        seasons=seasons, season_weights=weights, orbital_state=None,
        ice_fraction=np.clip(smooth("ice_fraction"), 0.0, 1.0))
    # The seasons' order and indices were only for the halves above.
    del rows_i, cols_i, warm_idx, cold_idx, order, weighted
    where = SimpleNamespace(lat2d=np.deg2rad(window.lat), lon2d=np.deg2rad(window.lon))
    permeability = (land_smooth("substrate_permeability") if "substrate_permeability" in fields
                    else np.full(shape, 0.4))
    infiltrability = np.clip(permeability * float(cfg.runoff_infiltration_scale), 0.0, 1.0)
    soil_water = solve(where, cfg, climate, land, infiltrability=infiltrability,
                       interception=canopy_interception(cfg, precip, climate.temp_annual))
    release_freed_blocks()

    # -- biomes, wetlands and canopy: the world's classifier -----------------
    grid = PlaneGrid(window, crop.radius_km)
    salt = land & ~lake & (nearest("salt_pan") > 0.5)
    pans = round_bodies(fields, "salt")
    if pans:
        # A disc's small salt pans near its hub (disc_shape.round_hub_water)
        # are circles of their own area, not the slivers their cells are.
        px, py = plane_xy(window.lat, window.lon, crop.radius_km)
        salt &= ~np.isfinite(nearest(ROUND_FIELDS["salt"][2], np.nan))
        for body in pans:
            salt |= land & ~lake & (round_share(px, py, body) <= 1.0)
    sea = ~land
    tide = smooth("coastal_tidal_range_m")
    tides = SimpleNamespace(enabled="coastal_tidal_range_m" in fields,
                            intertidal=_intertidal(z, land, sea, tide, window.cell_km),
                            coastal_range_m=tide)
    hydro = SimpleNamespace(max_slope=slope, lake=lake & ~salt, salt_pan=salt, is_river=river,
                            tides=tides)
    if peat:
        from .region_surface import peat_ground
        hydro.peat_ground = peat_ground(window, peat)
    world_biome = nearest("biome_id", -1).astype(np.int16)
    from .custom_biomes import from_config, signature_ids
    habitat_plane = None
    if signature_ids(from_config(cfg)):
        hydro.sealed = land & (world_biome == BIOME_INDEX["built_ground"])
        hydro.lake_regime_id = np.asarray(ground["lake_regime_id"])
        hydro.discharge_min_m3s = smooth("discharge_min_m3s")
        habitat_plane = SimpleNamespace(plane=True, cell_km=window.cell_km, span=window.factor)
    wet = _wetland_sources(window, ground, land, lake, river, slope, weights)
    release_freed_blocks()
    woodland = None
    if painted is not None:
        from .biomes import painted_woodland
        woodland = painted_woodland(painted["classes"], painted["class_ids"])
    biome, canopy, aridity = classify(grid, cfg, z, land, climate, hydro, woodland=woodland,
                                      painted=painted, soil_water=soil_water,
                                      wetland_sources=wet, habitat_plane=habitat_plane)
    # What the classifier alone read goes, and the blocks freed so far are
    # handed back before the soils make their own (world/allocator.py).
    del soil_water, grid, hydro, wet
    release_freed_blocks()
    authored = land & np.isin(world_biome, [BIOME_INDEX[key] for key in AUTHORED_BIOMES])
    biome = np.where(authored, world_biome, biome).astype(np.int16)
    biome = _world_folded_deserts(biome, world_biome, nearest("aridity", 1.0), land)
    canopy = np.where(authored, 0.0, canopy)
    if peat and painted is None:
        # A region map: past the tundra's line no month is warm enough to
        # grow a tree, and the last ones stand in the first few degrees. The
        # world's canopy reads the year's mean, and a land held at 4 °C all
        # year stood in conifers.
        from .biomes import biome_lines
        line = biome_lines(cfg)["tundra"]
        canopy = canopy * smoothstep(line - TREELESS_C, line, climate.temp_warmest)
    if "_airless" in fields:
        # A ring's strip beyond its field: bare regolith, nothing grows
        # (the world's class for it, world/flat_climate.py).
        space = land & (nearest("_airless", 0) > 0.5)
        biome = np.where(space, BIOME_INDEX["polar_desert"], biome).astype(np.int16)
        canopy = np.where(space, 0.0, canopy)
    out: Dict[str, np.ndarray] = {"biome_id": biome, "canopy": canopy.astype(np.float32)}

    # -- soils: the world's soil rules on the fine ground ---------------------
    out.update(_soils(window, crop, cfg, z, land, slope, lake, biome, aridity, climate, ground,
                      land_smooth, row))

    # -- resources: the world's potentials, its rule for the primary class ----
    release_freed_blocks()
    from .resources import SHELF_DEPTH_M
    out.update(_resources(cfg, land, land_smooth, out["soil_rockiness"], sea_smooth=smooth,
                          shelf=(~land) & (z < 0.0) & (z > -SHELF_DEPTH_M)))

    # -- dunes: the world's sand seas on fine ground still dry and open --------
    from .dune_fields import SNOWBOUND_WARMEST_C, STEPPE_ARIDITY, VEGETATED_CANOPY
    frozen = np.isin(biome, [BIOME_INDEX[key] for key in ("ice_cap", "polar_desert")]) \
        | (climate.temp_warmest < SNOWBOUND_WARMEST_C)
    sandy = land & ~lake & ~salt & ~frozen & (aridity < STEPPE_ARIDITY) \
        & (canopy < VEGETATED_CANOPY) & (nearest("dune_type_id") > 0)
    out["dune_type_id"] = np.where(sandy, nearest("dune_type_id"), 0).astype(np.int8)
    out["dune_drift_deg"] = np.where(sandy, nearest("dune_drift_deg"), 0.0).astype(np.float32)
    for name in ("dune_height_m", "dune_sand_thickness_m"):
        out[name] = np.where(sandy, np.maximum(land_smooth(name), 0.0), 0.0).astype(np.float32)

    # -- glacial legacy, karst, volcanic ground: the world's, on fine land ---
    out["glacial_intensity"] = np.where(
        land, np.clip(land_smooth("glacial_intensity"), 0.0, 1.0), 0.0).astype(np.float32)
    for name in ("sinkhole_potential", "cave_potential"):
        out[name] = np.where(land & ~lake, np.clip(land_smooth(f"_{name}"), 0.0, 1.0), 0.0)
    volcanic = nearest("_volcanic_ground", 0).astype(np.int16)
    out["volcanic_ground"] = np.where(land | (z > -800.0), volcanic, 0).astype(np.int16)

    # -- wild life's realms: the world's lineage, fine edges -------------------
    realms = raw("bio_realm", -1).astype(np.int64)
    out["bio_realm"] = np.where(land, _weighted_class(crop, realms, fy, fx, shape),
                                -1).astype(np.int16)

    # -- farming: the world's crop envelopes on the fine ground ----------------
    out.update(_farming(land, climate, aridity, z, out["soil_fertility"], slope,
                        _weighted_class(crop, raw("farming_origin", -1).astype(np.int64),
                                        fy, fx, shape)))
    return out


def _soils(window, crop, cfg, z, land, slope, lake, biome, aridity, climate, ground, smooth,
           row) -> Dict[str, np.ndarray]:
    """The world's soil profiles (world/surface.py) on the fine cells."""
    from .sphere import Noise3D
    from .surface import SurfaceGeology
    import cv2
    cell_area = crop.cell_area_km2()[row]
    xyz = PlaneGrid(window, crop.radius_km).xyz
    # A river's alluvium lies on the ground its flood reaches (C4's flood
    # exposure), which carries the river's catchment; elsewhere a fine
    # cell's own.
    drainage = np.asarray(ground["drainage_km2"], dtype=float)
    river = np.asarray(ground["is_river"], dtype=float) > 0.5
    reach = cv2.dilate(np.where(river, drainage, 0.0).astype(np.float32),
                       np.ones((3, 3), np.uint8)).astype(float)
    flooded = np.asarray(ground["floodplain_exposure"], dtype=float) > 0.0
    drainage = np.where(flooded, np.maximum(drainage, reach), drainage)
    profile = SimpleNamespace(
        cfg=cfg, land=land, elevation=z, aridity=aridity, biome_id=biome,
        bedrock_id=np.asarray(ground["bedrock_id"], dtype=float).round().astype(np.int16),
        # Catchments are counted in world cells, as the rules were calibrated.
        g=SimpleNamespace(cell_area_km2=cell_area, xyz=xyz),
        hydrology=SimpleNamespace(max_slope=slope, drainage_km2=drainage, water=lake),
        climate=climate,
        glaciation=SimpleNamespace(erosion_m=smooth("glacial_erosion_m"),
                                   deposition_m=smooth("glacial_deposition_m"),
                                   lake_potential=smooth("glacial_lake_potential")),
        volcanic_distance_km=smooth("_volcanic_km", 1.0e6),
        old_interior=np.clip(smooth("_old_interior"), 0.0, 1.0),
        noise=Noise3D(int(cfg.seed) + 73013))
    SurfaceGeology._profiles(profile)
    return {"soil_id": profile.soil_id, "soil_depth_m": profile.soil_depth_m,
            "soil_fertility": profile.fertility, "soil_rockiness": profile.rockiness,
            "soil_drainage": profile.drainage, "soil_organic_carbon": profile.organic_carbon}


def _resources(cfg, land, smooth, rockiness, *, sea_smooth=None,
               shelf=None) -> Dict[str, np.ndarray]:
    """The world's deposit potentials between its cells, and its rule for
    the readable class (world/resources.py ``primary_classes``) on the fine
    ground: the land families on the fine land, offshore oil and gas on the
    fine shelf sea."""
    from .resources import OFFSHORE_KEYS, PREINDUSTRIAL_KEYS, primary_classes
    out = {}
    potentials = {}
    for key in RESOURCE_KEYS:
        if key in OFFSHORE_KEYS:
            where = shelf if shelf is not None else np.zeros(land.shape, dtype=bool)
            read = sea_smooth or smooth
        else:
            where, read = land, smooth
        value = np.where(where, np.clip(read(f"resource_{key}"), 0.0, 1.0), 0.0)
        potentials[key] = value
        out[f"resource_{key}"] = value
    # The world's resource switch (world/resources.py): off, no deposits.
    enabled = bool(getattr(cfg, "resource_model_enabled", True))
    floor = float(cfg.resource_min_prospectivity) if enabled else np.inf
    primary, prospectivity, diversity = primary_classes(potentials, land, floor)
    out["resource_primary_id"] = primary
    out["resource_prospectivity"] = prospectivity
    out["resource_diversity"] = diversity
    early = np.stack([potentials[key] for key in PREINDUSTRIAL_KEYS]).max(axis=0)
    out["resource_development_potential"] = np.where(
        land, early * (0.72 + 0.28 * (1.0 - rockiness)), 0.0)
    return out


def _farming(land, climate, aridity, z, fertility, slope, world_origin) -> Dict[str, np.ndarray]:
    """The world's crop envelopes (world/domestication.py) on the fine cells:
    farming potential as the world reads it, the count of wild crop stands,
    and the world's farming origin where a package still grows."""
    from .domestication import CROPS, MIN_STANDS, STAND_THRESHOLD, crop_envelope
    envelopes = np.stack([crop_envelope(
        crop, land=land, temp_annual=climate.temp_annual, temp_coldest=climate.temp_coldest,
        precip_mm=climate.precip_annual, moisture=aridity, elevation=z,
        soil_fertility=fertility, slope=slope) for crop in CROPS])
    stands = envelopes >= STAND_THRESHOLD
    count = stands.sum(axis=0)
    breadth = count / float(len(CROPS))
    strength = np.sort(envelopes, axis=0)[-MIN_STANDS:].mean(axis=0) * breadth
    return {"farming_potential": np.where(land, strength, 0.0).astype(np.float32),
            "wild_crop_count": np.where(land, count, 0).astype(np.int16),
            "farming_origin": np.where(land & (count > 0), world_origin, -1).astype(np.int16)}


# ---------------------------------------------------------------------------
# One tile's pass (run in a worker process)
# ---------------------------------------------------------------------------

def surface_path(world_dir: str, number: int, tile_id: str, level: str = "standard") -> str:
    """A tile's surface archive, beside its water archive."""
    from .continent_generation import TILE_SUFFIX, continent_dir
    return os.path.join(continent_dir(world_dir, number), level, SURFACE_DIR,
                        f"{tile_id}{TILE_SUFFIX}")


def run_surface(task: Mapping[str, Any], window: TileWindow, crop: WorldCrop, owned: np.ndarray,
                cfg, started: float, timings: Dict[str, float]) -> Dict[str, Any]:
    """Classify one tile's surface on the ground and water every tile stored
    and write its surface archive."""
    from .allocator import release_freed_blocks
    from .continent_generation import _peak_rss_bytes, owned_fields, write_archive
    from .continent_hydrology import assemble
    surface = task["surface"]
    clock = time.perf_counter()
    ground = assemble(window, crop, surface["archives"], GROUND_FIELDS)
    # The heights are the water archive's: the ground with its channels cut.
    ground.update({name: value for name, value in
                   assemble(window, crop, surface["water_archives"],
                            (*WATER_FIELDS, "elevation", "land")).items()
                   if name in WATER_FIELDS or name == "elevation"})
    timings["assemble"] = round(time.perf_counter() - clock, 4)
    # Each archive is read whole and cut to the window: those reads are freed
    # now, and handed back before the classifiers start.
    release_freed_blocks()
    clock = time.perf_counter()
    from .region_drawing import tile_painted
    result = tile_surface(window, crop, ground, cfg, weights=task["season_weights"],
                          samples=task["season_samples"],
                          painted=tile_painted(task.get("drawing"), window),
                          texture=float(task.get("texture") or 0.0), peat=task.get("peat"))
    timings["surface"] = round(time.perf_counter() - clock, 4)
    del ground
    release_freed_blocks()
    arrays = {"owned": owned,
              "window": np.array([window.row0, window.row1, window.col0, window.col1,
                                  window.factor], dtype=np.int64)}
    arrays.update(owned_fields(result, TILE_FIELDS, owned))
    clock = time.perf_counter()
    digest = write_archive(task["path"], arrays)
    timings["write"] = round(time.perf_counter() - clock, 4)
    return {"id": task["tile"]["id"], "digest": digest, "bytes": os.path.getsize(task["path"]),
            "seconds": round(time.perf_counter() - started, 3), "timings": timings,
            "peak_rss_bytes": _peak_rss_bytes()}
