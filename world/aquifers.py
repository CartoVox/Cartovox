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
  aquifer under a desert that filled in a wetter age.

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

This layer is **reported, not fed back**. Wiring aquifer extent into
settlement suitability would change where every existing world put its
cities, so whether a desert aquifer should attract a hearth is left as a
decision rather than made silently.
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
                 storage_mm=None, scale=None) -> np.ndarray:
    """How much water-bearing rock each cell has, 0 to 1.

    Three factors, each of which can veto: rock that admits water, rock that
    holds it, and water actually present. A world missing any of them falls
    back to a neutral value for that term rather than reporting no aquifers
    at all. ``scale`` is the storage that counts as fully wet
    (:func:`storage_scale`); a local rebuild passes the saved world's, so an
    edit does not rescale every aquifer on the planet.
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
                   held_ids: Optional[np.ndarray] = None) -> Dict[str, Any]:
    """Find aquifer bodies and describe each one.

    ``storage_scale_mm`` holds the storage scale (:func:`productivity`); by
    default it is measured on this world's land. ``held_ids`` (a local
    rebuild) is the saved ``aquifer_id``, whose numbers the same bodies keep.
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
    field = productivity(land, permeability, host_yield, storage_mm, storage_scale_mm)
    table = water_table(grid, elevation, land, permeability, surface_water)

    # Saturated thickness scales with how good the host is and how much head
    # there is above the local base level to hold water against.
    thickness = np.where(land, field * MAX_SATURATED_THICKNESS_M, 0.0)

    # Confined where permeable rock lies beneath cover that is not.
    confined = np.zeros(land.shape, dtype=bool)
    if permeability is not None:
        cover = np.asarray(permeability, dtype=float)
        confined = land & (field > PRODUCTIVITY_FLOOR) & (cover < 0.30)

    mask = land & (field >= PRODUCTIVITY_FLOOR)
    label_map, components = label_components(grid, mask)

    bodies = []
    for order, component in enumerate(
            sorted(components, key=lambda row: -row["area_km2"])):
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
