"""Groundwater as bodies with geometry, not as a number per cell.

CartoVox already solved groundwater: `substrate_permeability` says how readily
rock admits water, and `groundwater_storage_mm` is the equilibrated shallow
store. Both are scalars per cell. Neither answers the question an author
actually has, which is *where the water is and how much of it there is* —
whether a caravan road can cross this desert, whether that city on the dry
plain has any business existing.

This module reads the fields the simulation already produced and reports
**aquifers**: contiguous bodies of water-bearing rock, each with an extent,
a depth to the water table, a saturated thickness, a stored volume, an
annual recharge, and a verdict on whether it is renewable or fossil.

The story-bearing output is the last one. An aquifer under wet ground is
unremarkable; an aquifer under desert is a reason for a city to be there, and
a fossil aquifer under desert is a reason for one to have *failed*.

What is modelled, and what is asserted
--------------------------------------

* **Water table** follows a subdued replica of the ground surface, draining
  to the nearest surface water. That is the standard first-order description
  and it is what makes depth-to-water vary with terrain rather than being a
  constant.
* **Host rock** decides everything else. Sedimentary basins and carbonate
  platforms hold water; ancient shield does not. This uses the bedrock
  classification directly rather than inventing a porosity field.
* **Confinement** is asserted where a permeable body sits beneath low-
  permeability cover. Confined bodies are the artesian ones.
* **Fossil water** is storage without meaningful modern recharge — the
  aquifer under a desert that filled in a wetter age. Dry ground holds it
  (:func:`desert_water`), scaled by the world's own ice-age history, and its
  flat, deep table comes to the surface only in the lowest ground.

Nothing here re-runs the hydrology. Every input is a field the pipeline had
already solved, and a world missing one of them still gets an answer from
what remains.

Calibration
-----------

`stored_water_km3` counts *drainable pore water in delineated bodies*, which
sits between the two figures usually quoted for Earth: roughly 0.35 million
km3 of modern shallow groundwater, and roughly 23 million km3 of total
groundwater down to two kilometres. An Earth-like world here lands near
20,000 km3 per million km2 of land, against Earth's 2,300 for the shallow
figure and 154,000 for the total. Aquifer bodies covering something near a
third of the land also matches Earth.

The bodies are reported, not fed back. The per-cell table depth and
saturated thickness are: where the table comes out over rock that yields a
well is an oasis or spring (decision_maps.groundwater_sources), which waters
fields and draws towns.
"""

from __future__ import annotations

from typing import Any, Dict, Mapping, Optional

import numpy as np

from .analysis import label_components
from .sphere import jump_flood_distance

SCHEMA_VERSION = 1

#: How well each bedrock class holds and yields water, 0 to 1. Carbonate is
#: highest because karst conduits carry enormous yields; ancient shield is
#: near zero because intact crystalline rock stores water only in fractures.
BEDROCK_YIELD = {
    "water": 0.0,
    "ancient_shield": 0.06,
    "sedimentary_basin": 1.00,
    "continental": 0.34,
    "young_orogen": 0.18,
    "volcanic_arc": 0.30,
    "rift_basalt": 0.46,
    "carbonate_platform": 0.92,
    "flood_basalt": 0.52,
}

#: Cells below this productivity are not part of any aquifer.
PRODUCTIVITY_FLOOR = 0.18

#: An aquifer smaller than this is a spring line, not a body worth naming.
MIN_AQUIFER_KM2 = 40_000.0

#: Saturated thickness of a perfect host, in metres. Real basins run from
#: tens of metres to well over a kilometre; this is the scale factor.
MAX_SATURATED_THICKNESS_M = 900.0

#: Fraction of saturated rock that is actually drainable pore space.
SPECIFIC_YIELD = 0.14

#: How much flatter the water table is than the ground above it. Permeable
#: rock transmits water sideways more readily, so its water table is flatter
#: and therefore deeper beneath high ground.
WATER_TABLE_SUBDUED_MIN = 0.55
WATER_TABLE_SUBDUED_MAX = 0.92

#: Recharge below this share of storage per year is not keeping the body
#: topped up on any human timescale: the water in it is fossil.
FOSSIL_RECHARGE_FRACTION = 0.002

#: Ground drier than this moisture index counts as arid for the "is a city
#: possible here" verdict. Matches the Koeppen steppe boundary.
ARID_MOISTURE = 1.0

#: An aquifer counts as supporting arid settlement when this much of its
#: extent lies under dry ground and it yields usefully.
ARID_SHARE_FOR_VERDICT = 0.35
USEFUL_YIELD_M3_PER_DAY = 250.0

# Fossil water and the desert water table
# ---------------------------------------
#
# Under dry ground the present recharge is near zero, so storage sized from
# it alone left every desert without a well (seed 20260914's placed core:
# 3,390 of 10,170 cells within 12 m of water, none yielding 250 m3/day). Real
# deserts hold water from wetter ages: the Nubian sandstone under the eastern
# Sahara and the Arabian basins were filled in the pluvials, last in the
# African Humid Period, 14,500 to 5,000 years ago.
#
# Two things change on dry ground (moisture under ARID_MOISTURE, in full at
# DESERT_TABLE_MOISTURE and below):
#
# * **Storage** gains a past-climate term, scaled by the world's own ice-age
#   history (:func:`pluvial_strength`) and largest in lowland, so a thick,
#   porous host (a sedimentary basin, a carbonate platform) holds fossil water
#   while shield and young ranges still do not.
# * **The water table** stops following the ground. A table that is a subdued
#   replica of the topography describes humid ground, where recharge keeps it
#   up; where recharge is too small to do that the table is flat and deep,
#   near the region's base level (Haitjema and Mitchell-Bruker 2005,
#   "recharge-controlled" tables). It stands at the lowest ground within
#   FOSSIL_REACH_KM, raised by what the wetter past left of its mound and,
#   where a fault cuts the aquifer, by the confined head the fault lets rise.
#   Water reaches the surface only where the ground falls to that level: the
#   depressions (Siwa, Kharga, Qattara's edge), escarpment feet and faults,
#   the oases of decision_maps.groundwater_sources.

#: Moisture at and under which the desert table and fossil storage apply in
#: full; between it and ARID_MOISTURE they fade out, so wet ground keeps its
#: table to the bit.
DESERT_TABLE_MOISTURE = 0.5

#: The pluvial storage of a lowland desert cell, as a share of a fully wet
#: cell's (the ``wet`` term of :func:`productivity`), on an Earth-like ice-age
#: history. Ground this wet fills a porous sedimentary host (permeability
#: near 0.27, the deserts' median) to some 350 m, which is about Nubian
#: sandstone's drainable store: near 50 m of water over its footprint. A host
#: that holds less (continental crust, basalt) stays under a useful well.
FOSSIL_WETNESS = 0.35

#: How far the desert table reaches for its base level, and over what
#: distance it is smoothed. Large basins drain to outlets some hundreds of
#: kilometres away; the Nubian system's spring depressions lie 200-600 km
#: apart.
FOSSIL_REACH_KM = 300.0

#: Height above the regional mean over which fossil storage falls to its
#: floor share: water drained off the uplands into the basins.
FOSSIL_LOWLAND_RELIEF_M = 600.0
FOSSIL_UPLAND_SHARE = 0.25

#: The share of the way from the regional low to the regional mean ground
#: that the table still stands at, on an Earth-like ice-age history: the
#: remnant of the mound the wetter past built. Without a wetter past it is 0.
FOSSIL_MOUND_SHARE = 0.6

#: Where the table reaches a broad floor, the water comes out at its lowest
#: ground and drains the rest: under ground standing above its lowest land
#: neighbour the table lies at least this share of that height down. Without
#: it a basin floor at the table was a spring along its whole width, up to
#: eleven cells together on a Quick world.
SEEPAGE_SHARE = 0.5

#: How far a fault lets the confined head rise, at boundary intensity 1:
#: Kharga's and Dakhla's springs rise along faults through the cap rock.
FAULT_HEAD_RISE_M = 200.0

#: The ice-age cooling an Earth-like history has (config.glacial_max_cooling_c
#: at its default), which the pluvial strength is measured against.
EARTH_GLACIAL_COOLING_C = 7.0


def pluvial_strength(cfg) -> float:
    """How strong the world's wetter past was, 0 to 2 (Earth 1).

    The pluvials that filled the desert aquifers came with the ice-age cycles,
    so this is the world's own ice-age history: ``glacial_history_strength``
    times how deep its ice ages cooled (``glacial_max_cooling_c``) against
    Earth's. A world with its glacial history off had no wetter past.
    Deep Time records plates, not rainfall, so it does not enter.
    """
    if cfg is None or not bool(getattr(cfg, "glaciation_enabled", True)):
        return 0.0
    strength = float(np.clip(float(getattr(cfg, "glacial_history_strength", 1.0)), 0.0, 2.0))
    cooling = max(float(getattr(cfg, "glacial_max_cooling_c", EARTH_GLACIAL_COOLING_C)), 0.0)
    return float(np.clip(strength * cooling / EARTH_GLACIAL_COOLING_C, 0.0, 2.0))


def arid_weight(land, moisture) -> np.ndarray:
    """How fully a cell's water is the desert's, 0 to 1: 1 at and under
    DESERT_TABLE_MOISTURE, 0 at ARID_MOISTURE and wetter."""
    moisture = np.asarray(moisture, dtype=float)
    weight = np.clip((ARID_MOISTURE - moisture)
                     / (ARID_MOISTURE - DESERT_TABLE_MOISTURE), 0.0, 1.0)
    return np.where(np.asarray(land, dtype=bool), weight, 0.0)


def _regional_levels(grid, elevation, land, reach_km=FOSSIL_REACH_KM):
    """The regional mean ground and the lowest ground within ``reach_km``,
    both smoothed over land, so they do not step at a cell edge."""
    land_f = land.astype(float)
    weight = np.maximum(grid.smooth_km(land_f, reach_km), 1e-6)
    mean = grid.smooth_km(np.where(land, elevation, 0.0), reach_km) / weight
    low = np.where(land, elevation, np.inf)
    cell_km = np.pi * float(grid.radius_km) / float(grid.h)
    for _ in range(max(1, int(round(reach_km / cell_km)))):
        np.minimum(low, np.min(grid.neighbors8(low), axis=0), out=low)
    low = np.where(np.isfinite(low), low, elevation)
    half = reach_km / 2.0
    low = (grid.smooth_km(np.where(land, low, 0.0), half)
           / np.maximum(grid.smooth_km(land_f, half), 1e-6))
    return mean, low


def desert_water(grid, elevation, land, moisture, *, pluvial=0.0,
                 fault_intensity=None) -> Dict[str, np.ndarray]:
    """The desert's water table and fossil storage (see the notes above).

    Returns ``weight`` (:func:`arid_weight`), ``depth_m`` (depth to the
    desert table) and ``fossil_wet`` (the past-climate storage term, 0 to 1,
    for :func:`productivity`). Each is zero, or the table unused, where the
    weight is zero.
    """
    elevation = np.asarray(elevation, dtype=float)
    land = np.asarray(land, dtype=bool)
    weight = arid_weight(land, moisture)
    mean, low = _regional_levels(grid, elevation, land)
    head = low + FOSSIL_MOUND_SHARE * float(pluvial) * np.maximum(mean - low, 0.0)
    if fault_intensity is not None:
        head = head + FAULT_HEAD_RISE_M * np.clip(
            np.nan_to_num(np.asarray(fault_intensity, dtype=float)), 0.0, 1.0)
    lowest_beside = np.min(grid.neighbors8(np.where(land, elevation, np.inf)), axis=0)
    depth = np.where(land, np.maximum(np.maximum(elevation - head, 0.0),
                                      SEEPAGE_SHARE * (elevation - lowest_beside)), 0.0)
    lowland = np.clip(1.0 - (elevation - mean) / FOSSIL_LOWLAND_RELIEF_M,
                      FOSSIL_UPLAND_SHARE, 1.0)
    fossil_wet = FOSSIL_WETNESS * float(pluvial) * weight * lowland
    return {"weight": weight, "depth_m": depth, "fossil_wet": fossil_wet}


def _bedrock_yield_map(bedrock_id, bedrock_index) -> Optional[np.ndarray]:
    """Per-cell host-rock yield from the bedrock classification."""
    if bedrock_id is None or bedrock_index is None:
        return None
    bedrock_id = np.asarray(bedrock_id)
    out = np.full(bedrock_id.shape, 0.34, dtype=float)
    for name, index in bedrock_index.items():
        if name in BEDROCK_YIELD:
            out[bedrock_id == index] = BEDROCK_YIELD[name]
    return out


def water_table(grid, elevation, land, permeability=None,
                surface_water=None) -> Dict[str, np.ndarray]:
    """Depth from the ground to the water table, and its elevation.

    The table is a subdued replica of the topography that meets the ground
    wherever there is surface water. Under a hill it lies deep; beside a
    river it outcrops. A constant depth would make every upland spring and
    every desert well equally plausible, which is the thing this is for.
    """
    elevation = np.asarray(elevation, dtype=float)
    land = np.asarray(land, dtype=bool)
    if surface_water is None:
        surface_water = ~land
    surface_water = np.asarray(surface_water, dtype=bool) | ~land

    # Elevation of the nearest surface water: the local base level the table
    # drains to.
    _distance, seed = jump_flood_distance(grid, surface_water)
    flat = elevation.reshape(-1)
    base = np.where(seed >= 0, flat[np.clip(seed, 0, flat.size - 1)],
                    elevation)
    base = np.minimum(base, elevation)

    if permeability is None:
        subdued = np.full(elevation.shape, 0.75)
    else:
        permeability = np.asarray(permeability, dtype=float)
        subdued = (WATER_TABLE_SUBDUED_MIN
                   + (WATER_TABLE_SUBDUED_MAX - WATER_TABLE_SUBDUED_MIN)
                   * np.clip(permeability / 0.82, 0.0, 1.0))

    head = np.maximum(elevation - base, 0.0)
    depth = np.where(land, head * (1.0 - subdued), 0.0)
    return {"depth_to_water_m": depth,
            "water_table_elevation_m": np.where(land, elevation - depth,
                                                elevation),
            "base_level_m": base}


def storage_scale(land, storage_mm) -> float:
    """The storage a cell needs to count as fully wet: the land's 88th percentile."""
    land = np.asarray(land, dtype=bool)
    return float(np.percentile(np.asarray(storage_mm, dtype=float)[land], 88)) if land.any() else 1.0


def productivity(land, permeability=None, host_yield=None,
                 storage_mm=None, scale=None, fossil_wet=None) -> np.ndarray:
    """How much water-bearing rock each cell has, 0 to 1.

    Three factors, each of which can veto: rock that admits water, rock that
    holds it, and water actually present. A world missing any of them falls
    back to a neutral value for that term rather than reporting no aquifers
    at all. ``scale`` is the storage that counts as fully wet
    (:func:`storage_scale`); a local rebuild passes the saved world's, so an
    edit does not rescale every aquifer on the planet. ``fossil_wet`` is the
    water a wetter past left (:func:`desert_water`): a cell holds whichever
    is more, so ground the present already fills is unchanged.
    """
    land = np.asarray(land, dtype=bool)
    admits = (np.clip(np.asarray(permeability, dtype=float) / 0.82, 0.0, 1.0)
              if permeability is not None else np.full(land.shape, 0.5))
    holds = (np.clip(np.asarray(host_yield, dtype=float), 0.0, 1.0)
             if host_yield is not None else np.full(land.shape, 0.5))
    if storage_mm is None:
        wet = np.full(land.shape, 0.6)
    else:
        storage = np.asarray(storage_mm, dtype=float)
        if scale is None:
            scale = storage_scale(land, storage)
        wet = np.clip(storage / max(scale, 1e-6), 0.0, 1.0)
    if fossil_wet is not None:
        wet = np.maximum(wet, np.asarray(fossil_wet, dtype=float))
    # Geometric-ish mean: a body needs all three, so one near-zero term ends
    # the matter. Arithmetic averaging let intact shield with heavy rainfall
    # read as a productive aquifer.
    return np.where(land, (admits ** 0.45) * (holds ** 0.75) * (wet ** 0.35),
                    0.0)


def build_aquifers(grid, elevation, land, *, permeability=None,
                   storage_mm=None, bedrock_id=None, bedrock_index=None,
                   recharge_mm=None, recharge_field=None, moisture=None, surface_water=None,
                   minimum_km2: float = MIN_AQUIFER_KM2,
                   storage_scale_mm: Optional[float] = None,
                   held_ids: Optional[np.ndarray] = None,
                   pluvial: float = 0.0,
                   fault_intensity=None,
                   held_water: Optional[Mapping[str, Any]] = None) -> Dict[str, Any]:
    """Find aquifer bodies and describe each one.

    ``storage_scale_mm`` holds the storage scale (:func:`productivity`); by
    default it is measured on this world's land. ``held_ids`` (a local
    rebuild) is the saved ``aquifer_id``, whose numbers the same bodies keep.
    ``pluvial`` is the world's wetter past (:func:`pluvial_strength`) and
    ``fault_intensity`` the plate-boundary intensity where faults cut the
    ground; with ``moisture`` they give dry ground its own table and fossil
    water (:func:`desert_water`). Ground no drier than ARID_MOISTURE keeps
    the replica table and present storage exactly. ``held_water`` (a local
    rebuild: the saved ``thickness_m``, ``depth_m`` and the edit's
    ``footprint``) keeps the saved thickness and table outside the edit,
    which the desert's regional reading would otherwise reach past.
    """
    elevation = np.asarray(elevation, dtype=float)
    land = np.asarray(land, dtype=bool)
    area = np.asarray(grid.cell_area_km2, dtype=float)
    if recharge_mm is not None:
        recharge_mm = np.asarray(recharge_mm)
        if (recharge_mm.shape != land.shape or recharge_mm.dtype.kind not in 'iuf'
                or not np.isfinite(recharge_mm).all() or (recharge_mm < 0).any()
                or np.any(recharge_mm[~land])):
            raise ValueError('Aquifer recharge must be finite nonnegative native land depths in mm/year')
    if recharge_field is not None and (
            recharge_field != 'groundwater_recharge_mm_yr' or recharge_mm is None):
        raise ValueError('Recorded aquifer recharge must name its supplied native source field')

    host_yield = _bedrock_yield_map(bedrock_id, bedrock_index)
    if storage_mm is not None and storage_scale_mm is None:
        storage_scale_mm = storage_scale(land, storage_mm)
    table = water_table(grid, elevation, land, permeability, surface_water)
    dry_water = None
    if moisture is not None and arid_weight(land, moisture).any():
        dry_water = desert_water(grid, elevation, land, moisture, pluvial=pluvial,
                                 fault_intensity=fault_intensity)
        dry = dry_water["weight"] > 0.0
        table["depth_to_water_m"] = np.where(
            dry, dry_water["weight"] * dry_water["depth_m"]
            + (1.0 - dry_water["weight"]) * table["depth_to_water_m"],
            table["depth_to_water_m"])
        table["water_table_elevation_m"] = np.where(
            land, elevation - table["depth_to_water_m"], elevation)
    present = productivity(land, permeability, host_yield, storage_mm, storage_scale_mm)
    field = (present if dry_water is None else
             productivity(land, permeability, host_yield, storage_mm, storage_scale_mm,
                          fossil_wet=dry_water["fossil_wet"]))

    # Saturated thickness scales with how good the host is and how much head
    # there is above the local base level to hold water against.
    thickness = np.where(land, field * MAX_SATURATED_THICKNESS_M, 0.0)
    if held_water is not None and all(
            np.shape(held_water.get(key)) == land.shape
            for key in ("thickness_m", "depth_m", "footprint")):
        keep = land & ~np.asarray(held_water["footprint"], dtype=bool)
        thickness = np.where(keep, np.asarray(held_water["thickness_m"], dtype=float), thickness)
        field = np.where(keep, thickness / MAX_SATURATED_THICKNESS_M, field)
        table["depth_to_water_m"] = np.where(
            keep, np.asarray(held_water["depth_m"], dtype=float), table["depth_to_water_m"])

    # Confined where permeable rock lies beneath cover that is not.
    confined = np.zeros(land.shape, dtype=bool)
    if permeability is not None:
        cover = np.asarray(permeability, dtype=float)
        confined = land & (field > PRODUCTIVITY_FLOOR) & (cover < 0.30)

    mask = land & (field >= PRODUCTIVITY_FLOOR)
    # Each body's own centre and extent are measured below.
    label_map, components = label_components(grid, mask, describe=False)

    bodies = []
    for order, component in enumerate(
            sorted(components, key=lambda row: -row["area_km2"])):
        if component["area_km2"] < minimum_km2:
            # Measured before its mask is: most of the pieces are too small.
            continue
        body = label_map == component["id"]
        body &= mask
        if not body.any() or component["area_km2"] < minimum_km2:
            continue
        cell_area = area[body]
        total_area = float(cell_area.sum())

        # Drainable water: saturated thickness times specific yield, over the
        # body's footprint. Metres times square kilometres gives 1e-3 km3.
        volume_km3 = float(np.sum(thickness[body] * SPECIFIC_YIELD
                                  * cell_area) / 1000.0)
        # The share of it a wetter past left: what the present alone would
        # not hold.
        modern_km3 = float(np.sum(present[body] * MAX_SATURATED_THICKNESS_M
                                  * SPECIFIC_YIELD * cell_area) / 1000.0)
        fossil_share = (0.0 if volume_km3 <= 0.0
                        else max(0.0, 1.0 - modern_km3 / volume_km3))
        if recharge_mm is None:
            recharge_km3 = None
            renewable = None
        else:
            arriving = np.asarray(recharge_mm, dtype=float)[body]
            recharge_km3 = float(np.sum(arriving * cell_area) / 1.0e6)
            renewable = bool(volume_km3 <= 0.0
                             or recharge_km3 / max(volume_km3, 1e-9)
                             > FOSSIL_RECHARGE_FRACTION)

        # A rough sustainable well yield, for the settlement question.
        yield_m3_day = float(np.median(thickness[body])
                             * float(np.median(field[body])) * 4.0)

        arid_share = None
        if moisture is not None:
            dry = np.asarray(moisture, dtype=float)[body] < ARID_MOISTURE
            arid_share = float(np.average(dry, weights=cell_area))

        longitudes = grid.lon2d[body]
        entry = {
            "id": f"aq_{order:04d}",
            "area_km2": round(total_area, 1),
            "area_share_of_land": round(
                total_area / max(float(area[land].sum()), 1.0), 5),
            "cells": int(body.sum()),
            "centroid": {
                "latitude_deg": round(float(np.average(
                    np.rad2deg(grid.lat2d[body]), weights=cell_area)), 3),
                # Longitude is circular; an arithmetic mean would place a
                # seam-straddling body on the far side of the planet.
                "longitude_deg": round(float(np.rad2deg(np.arctan2(
                    np.average(np.sin(longitudes), weights=cell_area),
                    np.average(np.cos(longitudes), weights=cell_area)))), 3),
            },
            "depth_to_water_m": {
                "median": round(float(np.median(
                    table["depth_to_water_m"][body])), 1),
                "p90": round(float(np.percentile(
                    table["depth_to_water_m"][body], 90)), 1),
            },
            "saturated_thickness_m": round(float(np.median(thickness[body])), 1),
            "stored_water_km3": round(volume_km3, 2),
            "fossil_water_share": round(fossil_share, 4),
            "annual_recharge_km3": (None if recharge_km3 is None
                                    else round(recharge_km3, 3)),
            "renewable": renewable,
            "confined_share": round(float(np.average(confined[body],
                                                     weights=cell_area)), 4),
            "productivity": round(float(np.median(field[body])), 4),
            "estimated_well_yield_m3_day": round(yield_m3_day, 1),
            "arid_surface_share": (None if arid_share is None
                                   else round(arid_share, 4)),
        }
        # The story-bearing verdict: water under dry ground is a reason for a
        # settlement to exist where the surface says it should not.
        entry["supports_arid_settlement"] = bool(
            arid_share is not None
            and arid_share >= ARID_SHARE_FOR_VERDICT
            and yield_m3_day >= USEFUL_YIELD_M3_PER_DAY)
        bodies.append(entry)

    published = np.full(land.shape, -1, dtype=np.int32)
    for order, component in enumerate(
            sorted(components, key=lambda row: -row["area_km2"])):
        if order < len(bodies) and component["area_km2"] >= minimum_km2:
            published[(label_map == component["id"]) & mask] = order
    if held_ids is not None and np.shape(held_ids) == land.shape and bodies:
        # Numbered by area over the world: in a local rebuild a body that is
        # still the same ground keeps its saved number
        # (world/name_continuity.overlap_slots).
        from .name_continuity import overlap_slots
        slots, _pairs = overlap_slots(published, held_ids, len(bodies))
        lookup = np.full(len(bodies), -1, dtype=np.int32)
        reordered = []
        for slot, index in enumerate(slots):
            lookup[index - 1] = slot
            reordered.append(dict(bodies[index - 1], id=f"aq_{slot:04d}"))
        bodies = reordered
        published = np.where(published >= 0, lookup[np.maximum(published, 0)], -1).astype(np.int32)

    fossil = [row for row in bodies if row["renewable"] is False]
    desert = [row for row in bodies if row["supports_arid_settlement"]]
    return {
        "schema_version": SCHEMA_VERSION,
        'recharge_provenance': {
            'schema_version': 1 if recharge_field is not None else None,
            'field': recharge_field,
            'scope': ('Modeled local shallow-groundwater recharge before surface routing/source exclusions; '
                      'not deep aquifer replenishment, lake-seepage return, measured fossil age or a pumping allowance.'
                      if recharge_field is not None else
                      'Recharge source is unrecorded.' if recharge_mm is not None else
                      'Recharge is unavailable; renewal is unknown.'),
        },
        # The wetter past the fossil water came from (desert_water).
        "past_climate": {
            "pluvial_strength": round(float(pluvial), 4),
            "source": "glacial_history_strength x glacial_max_cooling_c / 7 C (0 with glaciation off)",
            "desert_table": dry_water is not None,
            "fossil_stored_water_km3": round(sum(
                row["stored_water_km3"] * row["fossil_water_share"] for row in bodies), 1),
        },
        "aquifer_count": len(bodies),
        "fossil_aquifer_count": len(fossil),
        "arid_settlement_aquifer_count": len(desert),
        "total_stored_water_km3": round(
            sum(row["stored_water_km3"] for row in bodies), 1),
        "land_share_over_aquifer": round(
            sum(row["area_share_of_land"] for row in bodies), 4),
        "minimum_aquifer_km2": float(minimum_km2),
        "storage_scale_mm": (None if storage_scale_mm is None else float(storage_scale_mm)),
        "inputs_used": sorted(
            name for name, value in (("permeability", permeability),
                                     ("groundwater_storage", storage_mm),
                                     ("bedrock", bedrock_id),
                                     ("recharge", recharge_mm),
                                     ("moisture", moisture))
            if value is not None),
        "aquifers": bodies,
        "aquifer_map": published,
        "depth_to_water_m": table["depth_to_water_m"],
        "saturated_thickness_m": thickness,
        "productivity_field": field,
    }
