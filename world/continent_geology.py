"""Geology on a continent tile's finer ground (docs/continent-maps.md, phase C2).

The world's geology is global by nature (plates move over the whole sphere),
so a continent map does not solve it again: it reads it from the world and
draws it on its own finer ground.

* **Plates.** Each fine cell is on the plate whose world cells weigh most
  at its position, read smoothly between their centres, so a boundary runs
  as a line between the world's cells, not round their edges. The boundary
  type is the world's; its distance is measured again on the fine cells.
* **Crust.** Crust ages are read between the world cells of the fine cell's
  own plate; continental crust smoothly, as the land is.
* **Bedrock and rocks.** The world's parent-material rules
  (world/surface.py) are read again on the fine ground for what depends on
  height and slope (basins, carbonate platforms, young mountain belts); the
  provinces of the distance rules (shields, rifts, arcs, flood basalts) are
  the world's. The named rocks are the world's classifier
  (world/lithology.py) on the fine fields.
* **Ridges.** The world's ridge evidence (world/ridge_skeleton.py) is read on
  the fine relief with the world's own scales and cut, and thinned to
  centrelines there; a centreline on a world range carries its number.
* **Natural regions.** A fine cell keeps its world cell's region, except
  where world cells of several regions meet: there it takes the nearby
  region whose landform its own ground has (world/physiography.py), so the
  regions' edges follow the finer relief.

Distances longer than a tile's halo are the world's, measured on its grid.
"""

from __future__ import annotations

import math
from typing import Any, Dict, Mapping

import numpy as np

from .continent_tiles import TileWindow, WorldCrop, coordinate_fbm
from .tectonics import ARC, COLLIDE, RIFT, SUBDUCT

#: The world's own fields a tile's geology reads.
FIELDS = ("plate_id", "boundary_type", "boundary_intensity", "continental_crust",
          "surface_crust_age_myr", "bedrock_id", "biome_id", "salt_pan", "resource_evaporites",
          "glacial_deposition_m", "soil_id", "lake", "ice_fraction", "temp_annual",
          "igneous_province_intensity", "physiographic_region", "ridge_skeleton_id",
          "ridge_evidence")

#: Distances and fields measured once on the world's grid for every tile.
AID_FIELDS = ("_plate_boundary_km", "_active_km", "_collide_km", "_rift_km", "_collision_km",
              "_reef_km", "_sea_km", "_ridge_broad_m", "_ridge_boundary_km", "_ridge_system",
              "_landform")

#: Salt for the noise that bends natural regions' edges inside a world cell.
REGION_WARP_SALT = 0xC0_6E09
REGION_WARP_CELLS = 0.35


# ---------------------------------------------------------------------------
# Measured once on the world
# ---------------------------------------------------------------------------

def world_aids(grid, fields: Mapping[str, np.ndarray], ridge_report: Mapping[str, Any],
               landform_thresholds: Mapping[str, float]) -> Dict[str, np.ndarray]:
    """What every tile's geology reads off the world's whole grid: distances
    (km) to its plate boundaries, active and colliding margins, rifts, reefs
    and the sea; its ridge evidence's broad surface and boundary distance;
    the number of the ridge system each world cell's ridge belongs to; and
    each world cell's landform."""
    from . import physiography
    from .analysis import label_components
    from .biomes import BIOME_INDEX
    from .sphere import jump_flood_distance

    def distance(mask):
        mask = np.asarray(mask, dtype=bool)
        if not mask.any():
            return np.full(mask.shape, 1.0e6, dtype=np.float32)
        return jump_flood_distance(grid, mask)[0].astype(np.float32)

    land = np.asarray(fields["land"], dtype=bool)
    elevation = np.asarray(fields["elevation"], dtype=float)
    plate = np.asarray(fields.get("plate_id", np.zeros(land.shape, dtype=np.int16)))
    edge = np.zeros(plate.shape, dtype=bool)
    edge[:, :] |= plate != np.roll(plate, 1, axis=1)
    edge[:, :] |= plate != np.roll(plate, -1, axis=1)
    edge[1:] |= plate[1:] != plate[:-1]
    edge[:-1] |= plate[:-1] != plate[1:]
    boundary = np.asarray(fields.get("boundary_type", np.zeros(plate.shape)), dtype=np.int16)
    biome = np.asarray(fields.get("biome_id", np.zeros(plate.shape)), dtype=np.int16)
    out = {
        "_plate_boundary_km": distance(edge),
        "_active_km": distance(land & np.isin(boundary, (COLLIDE, SUBDUCT, ARC, RIFT))),
        "_collide_km": distance(land & np.isin(boundary, (COLLIDE, SUBDUCT))),
        "_rift_km": distance(land & np.isin(boundary, (RIFT,))),
        "_collision_km": distance(boundary == COLLIDE),
        "_reef_km": distance(biome == BIOME_INDEX["reef"]),
        "_sea_km": distance(~land),
        "_ridge_broad_m": grid.smooth_km(np.maximum(elevation, 0.0), 180.0).astype(np.float32),
        "_ridge_boundary_km": distance(np.isin(boundary, (COLLIDE, SUBDUCT, ARC)) & land),
    }
    # The ridge systems: the world's ridge cells, joined as the world joins
    # them, each carrying the number its centreline is saved under.
    system = np.zeros(plate.shape, dtype=np.int16)
    evidence = fields.get("ridge_evidence")
    skeleton = fields.get("ridge_skeleton_id")
    if evidence is not None and skeleton is not None:
        threshold = float(ridge_report.get("evidence_threshold")
                          or (ridge_report.get("scales") or {}).get("threshold") or 1.0)
        candidate = land & (np.asarray(evidence) >= threshold)
        _labels, components = label_components(grid, candidate)
        skeleton = np.asarray(skeleton)
        for component in components:
            cells = np.asarray(component["cells"], dtype=np.int64)
            ids = skeleton[cells[:, 0], cells[:, 1]]
            ids = ids[ids > 0]
            if ids.size:
                found, counts = np.unique(ids, return_counts=True)
                system[cells[:, 0], cells[:, 1]] = int(found[np.argmax(counts)])
    out["_ridge_system"] = system
    relief = physiography.local_relief(grid, elevation)
    out["_landform"] = physiography.classify_landform(
        grid, elevation, land, relief, out["_sea_km"].astype(float),
        dict(landform_thresholds)).astype(np.int16)
    return out


# ---------------------------------------------------------------------------
# On the tile
# ---------------------------------------------------------------------------

def _shift(values, dy, dx):
    """out[i, j] = values[i + dy, j + dx], the window's edges repeated."""
    height, width = values.shape
    padded = np.pad(values, 1, mode="edge")
    return padded[1 + dy:1 + dy + height, 1 + dx:1 + dx + width]


def max_descent(z: np.ndarray, cell_km: float) -> np.ndarray:
    """Steepest drop to any of the eight neighbours, metres per metre (as
    ``terrain_metrics.maximum_descent`` on the world's grid)."""
    best = np.zeros(z.shape)
    for dy in (-1, 0, 1):
        for dx in (-1, 0, 1):
            if dy or dx:
                step = math.hypot(dy, dx) * cell_km * 1000.0
                np.maximum(best, (z - _shift(z, dy, dx)) / step, out=best)
    return best


def _edt_km(source: np.ndarray, cell_km: float) -> np.ndarray:
    """Distance from every cell to the nearest ``source`` cell, km."""
    import cv2
    if not source.any():
        return np.full(source.shape, np.inf)
    return cv2.distanceTransform((~source).astype(np.uint8), cv2.DIST_L2,
                                 cv2.DIST_MASK_PRECISE).astype(float) * cell_km


def _joined_distance(fine_km: np.ndarray, world_km: np.ndarray, limit_km: float) -> np.ndarray:
    """A distance measured on the fine cells where the tile holds it (within
    its halo), and the world's beyond."""
    return np.where(fine_km <= limit_km, fine_km, np.maximum(world_km, limit_km))


def _relief(z: np.ndarray, cell_km: float, sea_level: float = 0.0) -> np.ndarray:
    """``physiography.local_relief`` on the fine cells: the land surface's
    range within the world's relief window, the window's edges repeated."""
    from .physiography import RELIEF_WINDOW_KM, _sweep
    radius = max(1, int(round(RELIEF_WINDOW_KM / max(cell_km, 1e-6))))
    field = np.maximum(np.asarray(z, dtype=float), float(sea_level))
    highest = _sweep(_sweep(field, radius, 0, "edge", np.maximum), radius, 1, "edge", np.maximum)
    lowest = _sweep(_sweep(field, radius, 0, "edge", np.minimum), radius, 1, "edge", np.minimum)
    return highest - lowest


def tile_geology(window: TileWindow, crop: WorldCrop, ground: Mapping[str, np.ndarray], *,
                 seed: int, ridge_report: Mapping[str, Any],
                 landform_thresholds: Mapping[str, float]) -> Dict[str, np.ndarray]:
    """The geology fields of one tile's window, on its finished ground."""
    from . import lithology
    from .physiography import classify_landform
    from .ridge_skeleton import _normalise, _thin
    from .surface import (BEDROCK_INDEX, FLOOD_BASALT_INTENSITY, basin_ground, broad_lowland,
                          orogen_ground, warm_coast_ground)

    fields = crop.fields
    shape = window.shape
    cell_km = window.cell_km
    halo_km = (window.tile["core"][0] - window.tile["halo"][0] or 32) * cell_km
    z = np.asarray(ground["elevation"], dtype=float)
    land = np.asarray(ground["land"], dtype=bool)
    fy, fx = crop.local(window.lat, window.lon)
    row, col = crop.cell_of(window.lat, window.lon)

    def raw(name, default=0.0):
        # A world without one of these (made before it was saved) reads its
        # empty value: no boundary, no province, no region.
        value = fields.get(name)
        return np.full(crop.shape, default) if value is None else np.asarray(value)

    def smooth(name, default=0.0):
        return crop.bilinear(raw(name, default).astype(float), fy, fx)

    def nearest(name, default=0.0):
        return raw(name, default)[row, col]

    out: Dict[str, np.ndarray] = {}

    # -- plates ---------------------------------------------------------------
    plates = raw("plate_id", 0).astype(np.int16)
    best = np.full(shape, -1.0)
    plate = np.zeros(shape, dtype=np.int16)
    for value in np.unique(plates).tolist():
        weight = crop.bilinear((plates == value).astype(float), fy, fx)
        better = weight > best
        best = np.where(better, weight, best)
        plate = np.where(better, value, plate).astype(np.int16)
    out["plate_id"] = plate
    edge = np.zeros(shape, dtype=bool)
    for dy, dx in ((0, 1), (1, 0), (0, -1), (-1, 0)):
        edge |= plate != _shift(plate, dy, dx)
    # The world types its boundary on the cells either side; a fine boundary
    # cell takes the type of its world cell, or of the nearest typed one.
    btype = raw("boundary_type", 0).astype(np.int16)
    filled = btype.copy()
    for dy, dx in ((-1, 0), (1, 0), (0, -1), (0, 1), (-1, -1), (-1, 1), (1, -1), (1, 1)):
        filled = np.where(filled == 0, _shift(btype, dy, dx), filled)
    out["boundary_type"] = np.where(edge, filled[row, col], 0).astype(np.int8)
    out["plate_boundary_distance_km"] = _joined_distance(
        _edt_km(edge, cell_km), smooth("_plate_boundary_km"), halo_km).astype(np.float32)
    out["boundary_intensity"] = smooth("boundary_intensity").astype(np.float32)

    # -- crust ------------------------------------------------------------------
    out["continental_crust"] = smooth("continental_crust") >= 0.5
    age = raw("surface_crust_age_myr").astype(float)
    on_plate = np.zeros(shape)
    total = np.zeros(shape)
    for value in np.unique(plate).tolist():
        own = (plates == value).astype(float)
        mine = plate == value
        share = crop.bilinear(own, fy, fx)
        aged = crop.bilinear(age * own, fy, fx)
        on_plate = np.where(mine, aged, on_plate)
        total = np.where(mine, share, total)
    out["surface_crust_age_myr"] = np.where(total > 1e-9, on_plate / np.maximum(total, 1e-9),
                                            nearest("surface_crust_age_myr")).astype(np.float32)

    # -- bedrock: the world's relief rules on the fine ground ------------------
    slope = max_descent(z, cell_km)
    out["terrain_slope_m_m"] = slope.astype(np.float32)
    world_rock = raw("bedrock_id", -1).astype(np.int16)

    def province(key):
        return crop.bilinear((world_rock == BEDROCK_INDEX[key]).astype(float), fy, fx) >= 0.5

    continental = out["continental_crust"]
    shield = province("ancient_shield")
    active = smooth("_active_km")
    rock = np.full(shape, BEDROCK_INDEX["water"], dtype=np.int16)
    rock[land] = BEDROCK_INDEX["continental"]
    rock[land & shield] = BEDROCK_INDEX["ancient_shield"]
    # Old interior is not saved; a shield is one, and nothing else is.
    old_interior = np.where(shield, 1.0, 0.0)
    rock[basin_ground(land, continental, broad_lowland(z, slope), active, old_interior)] = \
        BEDROCK_INDEX["sedimentary_basin"]
    rock[warm_coast_ground(land, z, smooth("temp_annual"), smooth("_sea_km"), slope, active,
                           smooth("_reef_km"))] = BEDROCK_INDEX["carbonate_platform"]
    rock[orogen_ground(land, smooth("_collide_km"), z, slope)] = BEDROCK_INDEX["young_orogen"]
    for key in ("rift_basalt", "volcanic_arc"):
        rock[land & province(key)] = BEDROCK_INDEX[key]
    flood = smooth("igneous_province_intensity") > FLOOD_BASALT_INTENSITY
    rock[land & (flood | province("flood_basalt"))] = BEDROCK_INDEX["flood_basalt"]
    out["bedrock_id"] = rock

    # -- named rocks: the world's classifier on the fine fields -----------------
    classify_fields = {
        "land": land, "elevation": z, "bedrock_id": rock, "continental_crust": continental,
        "boundary_type": out["boundary_type"],
        "biome_id": nearest("biome_id", -1), "salt_pan": nearest("salt_pan"),
        "resource_evaporites": smooth("resource_evaporites"),
        "glacial_deposition_m": smooth("glacial_deposition_m"),
        "soil_id": nearest("soil_id", -1), "lake": nearest("lake"),
        "ice_fraction": smooth("ice_fraction"),
    }
    frame = _WindowPoints(window)
    rocks = lithology.classify(
        classify_fields, seed=seed, radius_km=crop.radius_km, frame=frame,
        distances={"reef": smooth("_reef_km"), "collision": smooth("_collision_km")})
    for name in ("lithology_id", "rock_family_id", "surface_cover_id"):
        out[name] = np.asarray(rocks[name], dtype=np.int16)

    # -- ridges -----------------------------------------------------------------
    # The world's scales and cut, so the fine relief is read as the world
    # read its own; a measure the world did not scale adds nothing.
    scales = dict(ridge_report.get("scales") or {})

    def scaled(values, name, low=20.0, high=92.0):
        if name not in scales:
            return np.zeros(shape)
        return _normalise(values, land, low, high, name=name, held=scales)

    surface = np.maximum(z, 0.0)
    relief = _relief(z, cell_km)
    crest = np.maximum(surface - smooth("_ridge_broad_m"), 0.0)
    boundary_near = np.exp(-((smooth("_ridge_boundary_km") / 420.0) ** 2))
    signal = boundary_near * (0.55 + 0.45 * scaled(out["boundary_intensity"],
                                                   "boundary_intensity"))
    evidence = land * np.clip(
        0.34 * scaled(crest, "crest") + 0.28 * scaled(relief, "relief")
        + 0.20 * scaled(surface, "surface", 45.0, 95.0) + 0.18 * signal, 0.0, 1.0)
    evidence = np.clip(evidence + 0.10 * land * scaled(smooth("igneous_province_intensity"),
                                                       "igneous"), 0.0, 1.0)
    # A world without a ridge report draws no ridge (a cut of 1 nothing reaches).
    threshold = float(scales.get("threshold") or ridge_report.get("evidence_threshold") or 1.01)
    floor = float(scales.get("height_floor_m") or ridge_report.get("height_floor_m") or 450.0)
    candidate = land & (evidence >= threshold) & ((surface >= floor) | (signal >= 0.62))
    padded = np.pad(candidate, 1)
    skeleton = _thin(padded)[1:-1, 1:-1] & candidate
    systems = np.asarray(fields["_ridge_system"], dtype=np.int16)
    spread = systems.copy()
    for dy, dx in ((-1, 0), (1, 0), (0, -1), (0, 1)):
        spread = np.where(spread == 0, _shift(systems, dy, dx), spread)
    out["ridge_evidence"] = evidence.astype(np.float32)
    out["ridge_skeleton_id"] = np.where(skeleton, spread[row, col], 0).astype(np.int16)
    out["ridge_skeleton"] = skeleton

    # -- natural regions ----------------------------------------------------------
    sea_km = _joined_distance(_edt_km(~land, cell_km), smooth("_sea_km"), halo_km)
    landform = classify_landform(None, z, land, np.maximum(relief, 0.0), sea_km,
                                 dict(landform_thresholds))
    out["landform"] = landform.astype(np.int8)
    out["physiographic_region"] = _regions(window, crop, land, landform, row, col, seed)
    return out


class _WindowPoints:
    """The window's cells' positions, as ``lithology.classify`` reads a frame."""

    def __init__(self, window: TileWindow):
        self.lat_deg = window.lat
        self.lon_deg = window.lon


def _regions(window: TileWindow, crop: WorldCrop, land, landform, row, col, seed) -> np.ndarray:
    """Each fine land cell's natural region: its world cell's, or where the
    world cells round it hold other regions, the nearest of them whose
    landform its own ground has (the nearest of any where none has)."""
    regions = np.asarray(crop.fields.get("physiographic_region",
                                         np.full(crop.shape, -1)), dtype=np.int64)
    world_form = np.asarray(crop.fields["_landform"], dtype=np.int64)
    height, width = regions.shape
    # Every crop cell's centre in fine cells of the window.
    centre_lat = 90.0 - (crop.rows + 0.5) * crop.dlat
    centre_lon = -180.0 + (crop.cols + 0.5) * crop.dlon
    lat2, lon2 = np.meshgrid(centre_lat, centre_lon, indexing="ij")
    x, y = window.frame.forward_km(lat2, lon2)
    cy = (window.frame.y_max_km - y) / window.cell_km - window.row0
    cx = (x - window.frame.x_min_km) / window.cell_km - window.col0
    fine_y, fine_x = np.indices(land.shape).astype(float) + 0.5
    warp = REGION_WARP_CELLS * window.factor
    fine_y = fine_y + warp * coordinate_fbm(seed ^ REGION_WARP_SALT, window.y_km, window.x_km,
                                            window.cell_km * window.factor, 3, 0.72)
    fine_x = fine_x + warp * coordinate_fbm((seed ^ REGION_WARP_SALT) + 1, window.y_km,
                                            window.x_km, window.cell_km * window.factor, 3, 0.72)
    best_match = np.full(land.shape, np.inf)
    match = np.full(land.shape, -1, dtype=np.int64)
    best_any = np.full(land.shape, np.inf)
    anyone = np.full(land.shape, -1, dtype=np.int64)
    for dy in (-1, 0, 1):
        for dx in (-1, 0, 1):
            r = np.clip(row + dy, 0, height - 1)
            c = np.clip(col + dx, 0, width - 1) if not crop.full else np.mod(col + dx, width)
            candidate = regions[r, c]
            usable = candidate >= 0
            with np.errstate(invalid="ignore"):
                cost = np.hypot(fine_y - cy[r, c], fine_x - cx[r, c])
            cost = np.where(np.isfinite(cost), cost, np.inf)
            closer = usable & (cost < best_any)
            best_any = np.where(closer, cost, best_any)
            anyone = np.where(closer, candidate, anyone)
            same = usable & (world_form[r, c] == landform) & (cost < best_match)
            best_match = np.where(same, cost, best_match)
            match = np.where(same, candidate, match)
    own = regions[row, col]
    mixed = np.zeros(land.shape, dtype=bool)
    for dy in (-1, 0, 1):
        for dx in (-1, 0, 1):
            r = np.clip(row + dy, 0, height - 1)
            c = np.clip(col + dx, 0, width - 1) if not crop.full else np.mod(col + dx, width)
            mixed |= regions[r, c] != own
    chosen = np.where(match >= 0, match, anyone)
    picked = np.where(mixed | (own < 0), chosen, own)
    return np.where(land, picked, -1).astype(np.int16)
