"""Biodiversity: how much wild life the ground could hold, and where it is its own.

Two readings, both computed on request from world_data.npz:

* **Habitat richness** -- how many of the app's wild species (the animals
  and wild plants of the Species & varieties map, world/species_ranges.py)
  live in each cell, each counted by its habitat suitability where it is
  native (a deer never reached a realm across the sea; world/biogeography.py),
  plus the wild ancestors of crops the domestication model found there
  (``wild_crop_count``). A cell where deer, wolf, oak and three wild grains
  all thrive scores about six.
* **Island endemism** -- where isolation would breed life found nowhere else:
  land on islands small and far from any continent, weighted by how rich
  their habitat is. Madagascar, New Zealand, Hawaii and the Galapagos are the
  pattern: the further and the smaller, the more of its life is its own.

Neither is a census. The species list is the app's, not a world's full flora
and fauna, so richness compares places on one world rather than counting
species.
"""

from __future__ import annotations

from functools import lru_cache
import math
import os

import numpy as np

from .manifest import saved_world_stamp
from .species_ranges import DEFAULT_RADIUS_KM

WILD_GROUPS = ("wild_animals", "wild_plants")
#: A landmass this share of the largest or smaller is an island, not a
#: continent; one of this many km2 or more is always a continent.
ISLAND_SHARE = 0.06
CONTINENT_KM2 = 3_000_000.0
#: Isolation grows from this distance to the nearest continent to full at the
#: second (the Galapagos lie about 900 km out, Hawaii 3,800 km).
ISOLATION_KM = (100.0, 1500.0)
#: Islands smaller than the first are fully insular; at the second they hold
#: as much shared life as a continent.
INSULAR_KM2 = (50_000.0, 1_500_000.0)


def wild_species():
    from .species_ranges import SPECIES
    return [row for row in SPECIES if row["group"] in WILD_GROUPS]


def richness_arrays(fields, wild_crop_count=None, *, radius_km=DEFAULT_RADIUS_KM,
                    realms=None) -> np.ndarray:
    """Wild species at home in each cell (sum of suitabilities where each is
    native, world/biogeography.py), plus wild crop ancestors; NaN at sea."""
    from .species_ranges import Habitat
    habitat = Habitat(fields, radius_km=radius_km, realms=realms)
    total = np.zeros(habitat.shape, dtype=np.float64)
    for row in wild_species():
        total += habitat.native(row)
        habitat._memo.clear()
    if wild_crop_count is not None:
        total += np.clip(np.asarray(wild_crop_count, dtype=float), 0.0, None)
    return np.where(habitat.land, total, np.nan).astype(np.float32)


def _landmasses(land: np.ndarray):
    """Connected landmasses with the date line joined: (labels, count)."""
    import cv2
    count, labels = cv2.connectedComponents(land.astype(np.uint8), connectivity=8)
    labels = labels.astype(np.int32)
    # Join components that meet across the seam.
    parent = list(range(count))

    def find(a):
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a
    left, right = labels[:, 0], labels[:, -1]
    for a, b in zip(left[(left > 0) & (right > 0)], right[(left > 0) & (right > 0)]):
        ra, rb = find(int(a)), find(int(b))
        if ra != rb:
            parent[max(ra, rb)] = min(ra, rb)
    roots = np.array([find(k) for k in range(count)], dtype=np.int32)
    return roots[labels], count


def endemism_arrays(land, richness, *, radius_km: float = DEFAULT_RADIUS_KM) -> np.ndarray:
    """0..1 island endemism on land, 0 on continents; NaN at sea."""
    from .deposits import distance_km
    land = np.asarray(land, dtype=bool)
    rows, cols = land.shape
    lat = np.deg2rad(90.0 - (np.arange(rows) + 0.5) * 180.0 / rows)
    cell_km2 = (math.pi * radius_km / rows) * (2.0 * math.pi * radius_km / cols) \
        * np.cos(lat)[:, None] * np.ones((1, cols))
    labels, count = _landmasses(land)
    areas = np.bincount(labels[land].ravel(), weights=cell_km2[land].ravel(),
                        minlength=count)
    if not land.any() or areas.max() <= 0:
        return np.where(land, 0.0, np.nan).astype(np.float32)
    largest = float(areas.max())
    continent_ids = np.flatnonzero((areas >= ISLAND_SHARE * largest) | (areas >= CONTINENT_KM2))
    continent = land & np.isin(labels, continent_ids)
    island = land & ~continent
    out = np.zeros(land.shape)
    if island.any() and continent.any():
        far = distance_km(continent, radius_km)
        isolation = np.clip((far - ISOLATION_KM[0]) / (ISOLATION_KM[1] - ISOLATION_KM[0]), 0.0, 1.0)
        size = areas[labels]
        small = np.clip((np.log(INSULAR_KM2[1]) - np.log(np.maximum(size, 1.0)))
                        / (np.log(INSULAR_KM2[1]) - np.log(INSULAR_KM2[0])), 0.0, 1.0)
        rich = np.nan_to_num(np.asarray(richness, dtype=float), nan=0.0)
        top = float(np.percentile(rich[land], 95)) if land.any() else 1.0
        habitat = np.clip(rich / max(top, 1e-6), 0.0, 1.0)
        # An island near a continent shares its life; a far, small one keeps
        # its own, and the richer its ground the more of it there is.
        out = np.where(island, np.sqrt(isolation) * (0.35 + 0.65 * small)
                       * (0.3 + 0.7 * habitat), 0.0)
    return np.where(land, out, np.nan).astype(np.float32)


def biodiversity_from_data(data, *, radius_km: float = DEFAULT_RADIUS_KM, realms=None) -> dict:
    from .species_ranges import saved_fields
    richness = richness_arrays(
        saved_fields(data),
        np.asarray(data["wild_crop_count"]) if "wild_crop_count" in data.files else None,
        radius_km=radius_km, realms=realms)
    endemism = endemism_arrays(np.asarray(data["land"], dtype=bool), richness,
                               radius_km=radius_km)
    return {"habitat_richness": richness, "island_endemism": endemism}


def biodiversity_source(source) -> dict:
    """Habitat richness and island endemism for a field source's frame."""
    from .biogeography import read_table
    return biodiversity_from_data(source.fields(), radius_km=source.radius_km,
                                  realms=read_table(source.world_dir))


@lru_cache(maxsize=4)
def _cached(world_dir: str, stamp: tuple) -> dict:
    del stamp
    from .field_source import WorldFieldSource
    return biodiversity_source(WorldFieldSource(world_dir))


def biodiversity_saved_world(world_dir: str) -> dict:
    real = os.path.realpath(world_dir)
    return _cached(real, saved_world_stamp(real))
