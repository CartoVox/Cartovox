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
                    realms=None, plane=None, world=None) -> np.ndarray:
    """Wild species at home in each cell (sum of suitabilities where each is
    native, world/biogeography.py), plus wild crop ancestors; NaN at sea.
    On a frame's ``plane`` the habitat reads ``world``, the world's own
    (species_ranges.Habitat)."""
    from .species_ranges import Habitat
    habitat = Habitat(fields, radius_km=radius_km, realms=realms, plane=plane, world=world)
    total = np.zeros(habitat.shape, dtype=np.float64)
    for row in wild_species():
        total += habitat.native(row)
        habitat._memo.clear()
        if world is not None:
            world._memo.clear()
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


def _world_continents(land, radius_km: float):
    """The world's landmasses as endemism_arrays measures them: (labels,
    each label's area in km2, the largest area, distance in km from every
    cell to the nearest continent or None when there is none)."""
    from .deposits import distance_km
    rows, cols = land.shape
    lat = np.deg2rad(90.0 - (np.arange(rows) + 0.5) * 180.0 / rows)
    cell_km2 = (math.pi * radius_km / rows) * (2.0 * math.pi * radius_km / cols) \
        * np.cos(lat)[:, None] * np.ones((1, cols))
    labels, count = _landmasses(land)
    areas = np.bincount(labels[land].ravel(), weights=cell_km2[land].ravel(), minlength=count)
    largest = float(areas.max()) if land.any() else 0.0
    continent_ids = np.flatnonzero((areas >= ISLAND_SHARE * largest) | (areas >= CONTINENT_KM2))
    continent = land & np.isin(labels, continent_ids)
    far = distance_km(continent, radius_km) if continent.any() else None
    return labels, areas, largest, far


def plane_endemism_arrays(land, richness, plane, world_land, world_richness, *,
                          radius_km: float = DEFAULT_RADIUS_KM) -> np.ndarray:
    """``endemism_arrays`` on a continent's or a region's frame: each of its
    landmasses as large as the world's landmass it belongs to (an island the
    world cannot resolve is as small as the frame draws it), continents by the
    world's own measure, isolation by distance on the frame's plane or to a
    continent beyond it, rich ground against the world's own."""
    import cv2
    from .field_source import resample_global
    from .measurements import joined_distance_km, plane_distance_km
    land = np.asarray(land, dtype=bool)
    world_land = np.asarray(world_land, dtype=bool)
    w_labels, w_areas, largest, w_far = _world_continents(world_land, radius_km)
    if not land.any() or largest <= 0:
        return np.where(land, 0.0, np.nan).astype(np.float32)
    count, labels = cv2.connectedComponents(land.astype(np.uint8), connectivity=8)
    own = np.bincount(labels[land].ravel(), minlength=count) * plane.cell_km ** 2
    under = np.asarray(resample_global({"label": w_labels}, plane.frame)["label"])
    world_area = np.zeros(count)
    np.maximum.at(world_area, labels[land], np.where(under[land] > 0, w_areas[under[land]], 0.0))
    size = np.maximum(own, world_area)
    continent = land & ((size[labels] >= ISLAND_SHARE * largest) | (size[labels] >= CONTINENT_KM2))
    island = land & ~continent
    out = np.zeros(land.shape)
    if island.any() and (continent.any() or w_far is not None):
        far = plane_distance_km(continent, plane.cell_km).astype(float)
        if w_far is not None:
            # A continent past the frame's edge is as near as the world says.
            beyond = resample_global({"far": np.asarray(w_far, dtype=np.float32)}, plane.frame)["far"]
            far = joined_distance_km(far, plane, beyond)
        isolation = np.clip((far - ISOLATION_KM[0]) / (ISOLATION_KM[1] - ISOLATION_KM[0]), 0.0, 1.0)
        small = np.clip((np.log(INSULAR_KM2[1]) - np.log(np.maximum(size[labels], 1.0)))
                        / (np.log(INSULAR_KM2[1]) - np.log(INSULAR_KM2[0])), 0.0, 1.0)
        rich = np.nan_to_num(np.asarray(richness, dtype=float), nan=0.0)
        world_rich = np.nan_to_num(np.asarray(world_richness, dtype=float), nan=0.0)
        top = float(np.percentile(world_rich[world_land], 95)) if world_land.any() else 1.0
        habitat = np.clip(rich / max(top, 1e-6), 0.0, 1.0)
        out = np.where(island, np.sqrt(isolation) * (0.35 + 0.65 * small)
                       * (0.3 + 0.7 * habitat), 0.0)
    return np.where(land, out, np.nan).astype(np.float32)


def biodiversity_plane(source, plane) -> dict:
    """Habitat richness and island endemism on a continent's or a region's
    frame (``plane``, measurements.plane_of): the frame's own fine fields by
    the world's rules, with what is the world's alone read from it (where
    each species is native, the sea, the size of each landmass)."""
    from .biogeography import read_table
    from .species_ranges import Habitat, saved_fields
    world_source = source.world
    realms = read_table(source.world_dir)
    world_data = world_source.fields()
    world_habitat = Habitat(saved_fields(world_data), radius_km=world_source.radius_km,
                            realms=realms)
    data = source.fields()
    richness = richness_arrays(
        saved_fields(data),
        np.asarray(data["wild_crop_count"]) if "wild_crop_count" in data.files else None,
        radius_km=source.radius_km, realms=realms, plane=plane, world=world_habitat)
    world = biodiversity_saved_world(source.world_dir)
    endemism = plane_endemism_arrays(np.asarray(data["land"], dtype=bool), richness, plane,
                                     np.asarray(world_data["land"], dtype=bool),
                                     world["habitat_richness"], radius_km=source.radius_km)
    return {"habitat_richness": richness, "island_endemism": endemism}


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
