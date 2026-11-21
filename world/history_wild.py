"""Food beyond the fields: each history parcel's fisheries, herds and wild food.

The agrarian ceiling (``history_capacity``) says what a parcel's fields can
grow. People also ate from the sea and lakes, from herds on ground too dry,
cold or steep to plough, and from the wild. This module measures, once per
run, how much of each a parcel's own ground and waters can give in a normal
year, in person-years of food:

* **Fisheries**: the water within ``FISH_REACH_KM`` of a parcel's shore,
  sea or lake. Each sea cell gives in proportion to the Fisheries map's
  relative productivity (``marine.productivity_arrays``: shelf, upwelling,
  river plumes, cold water, ice); a lake by its warmth and ice, a salt lake
  a third as much.
* **Herds**: grazing ground, by biome (prairie, steppe, savanna, the
  montane and flooded grasslands, scrub, tundra), times how well the herd
  animals of the species maps would thrive there (``species_ranges``: the
  best of cattle, sheep, goats, horses, camels, yaks, llamas and reindeer),
  on the share of the ground not under crops. A herd animal is kept only
  where it spread as a domesticate: tamed beside a farming cradle
  (domestication.json) and carried through the realms of wild life joined
  to it by land and those a narrow sea away (``Habitat.native(domestic=True)``,
  world/biogeography.py), as farming spreads; no herds of an animal its
  people never met.
* **Foraging**: wild food by biome, richest in wetlands and forest, on the
  ground not under crops.

These are scenario ceilings for storytelling, not stock assessments, herd
counts or measured hunter-gatherer densities. ``measure`` attaches them to a
built ground; a ground nobody measured has none, and its history eats from
its fields alone.
"""
from __future__ import annotations

import math
from typing import Any, Dict, Mapping

import numpy as np

#: 2: herd animals only where they spread as domesticates.
VERSION = 2
#: Fields read from the saved world beyond the ground's own. Missing ones
#: fall back as ``evidence['fallback_fields']`` says.
WILD_FIELDS = ("temp_annual", "temp_coldest", "temp_warmest", "ice_fraction", "sst_anomaly",
               "current_v", "discharge_mean_m3s", "canopy", "lake_regime_id", "biome_id",
               "soil_fertility", "soil_drainage", "is_river", "bio_realm")
#: How far from its shore a parcel fishes.
FISH_REACH_KM = 60.0
#: Person-years of food a km² of sea gives a year at productivity 1, and of lake.
SEA_FISH_DENSITY = 4.0
LAKE_FISH_DENSITY = 3.0
#: Pasture and wild food, person-years per km² of uncropped ground a year.
HERD_DENSITY = {
    "tall_grass_prairie": 2.5, "short_grass_prairie": 2.2, "temperate_grass": 2.5,
    "cold_steppe": 1.8, "savanna": 2.0, "flooded_grassland": 2.0, "montane_grassland": 1.5,
    "semi_arid": 0.8, "mediterranean": 1.0, "tundra": 0.4, "alpine": 0.5,
    "cold_desert": 0.3, "hot_desert": 0.2, "temperate_forest": 0.4, "monsoon_forest": 0.3,
    "taiga": 0.2, "marsh": 0.6, "salt_marsh": 0.6,
}
FORAGE_DENSITY = {
    "marsh": 0.72, "swamp": 0.66, "bog": 0.36, "salt_marsh": 0.6, "mangrove": 0.72, "flooded_grassland": 0.6,
    "temperate_forest": 0.48, "temperate_rain": 0.54, "monsoon_forest": 0.48, "tropical_rain": 0.42,
    "mediterranean": 0.36, "taiga": 0.24, "tall_grass_prairie": 0.3, "short_grass_prairie": 0.24,
    "temperate_grass": 0.3, "savanna": 0.36, "cold_steppe": 0.18, "montane_grassland": 0.18,
    "semi_arid": 0.12, "tundra": 0.09, "alpine": 0.06, "cold_desert": 0.024, "hot_desert": 0.018,
    "sand_dunes": 0.006,
}
#: The herd animals whose ranges say where herding can thrive.
GRAZERS = ("cattle", "sheep", "goat", "horse", "camel", "yak", "llama", "reindeer")
SOURCES = ("fisheries", "herds", "foraging")


def _by_biome(biome: np.ndarray, table: Mapping[str, float]) -> np.ndarray:
    from .biomes import BIOME_INDEX
    lookup = np.zeros(len(BIOME_INDEX), np.float64)
    for name, value in table.items():
        lookup[BIOME_INDEX[name]] = value
    ids = np.clip(np.asarray(biome, np.int64), 0, len(lookup) - 1)
    return lookup[ids]


def _waters(labels: np.ndarray, water: np.ndarray, steps: int) -> np.ndarray:
    """Each water cell within ``steps`` cells of a parcel's shore takes that
    parcel's label. The east and west edges meet on a globe and on a flat
    world's torus; a flat sheet's do not (world/history_ground.py ``_wraps``)."""
    from .history_ground import _wraps
    wraps = _wraps()
    owner = np.where(water, -1, labels).astype(np.int32)
    for _ in range(steps):
        grown = owner.copy()
        if wraps:
            sideways = (np.roll(owner, 1, axis=1), np.roll(owner, -1, axis=1))
        else:
            west, east = np.full_like(owner, -1), np.full_like(owner, -1)
            west[:, 1:], east[:, :-1] = owner[:, :-1], owner[:, 1:]
            sideways = (west, east)
        for shifted in sideways:
            take = water & (grown < 0) & (shifted >= 0)
            grown[take] = shifted[take]
        below, above = np.full_like(owner, -1), np.full_like(owner, -1)
        below[1:], above[:-1] = owner[:-1], owner[1:]
        for shifted in (below, above):
            take = water & (grown < 0) & (shifted >= 0)
            grown[take] = shifted[take]
        owner = grown
    return np.where(water, owner, -1)


def authored_staples(world_dir):
    """The world-owned species the author explicitly linked to a staple good."""
    from .author_species import ID_PATTERN, configuration
    from .deposit_edits import own_goods

    by_species = {}
    for good in own_goods(world_dir):
        if good["group"] == "staples":
            for key in good["species"]:
                if ID_PATTERN.fullmatch(key):
                    by_species.setdefault(key, []).append(good["name"])
    if not by_species:
        return []
    species, _mode = configuration(world_dir)
    return [{**{key: row[key] for key in ("id", "name", "domain", "envelope")},
             "goods": sorted(by_species[row["id"]])}
            for row in sorted(species, key=lambda record: record["id"]) if row["id"] in by_species]


def _habitat(arrays, radius_km, realms=None):
    from .planar_grid import current_sheet, sheet_grid
    from .species_ranges import Habitat

    sheet = current_sheet()
    plane = None if sheet is None else sheet_grid(sheet, *np.asarray(arrays["land"]).shape)
    return Habitat(arrays, radius_km=radius_km, realms=realms, plane=plane)


def _grazing(arrays: Mapping[str, Any], radius_km: float, missing: list,
             realms: Mapping[str, Any] = None, cradles=None) -> np.ndarray:
    from .species_ranges import REQUIRED_FIELDS, species_by_id
    absent = [name for name in REQUIRED_FIELDS if name not in arrays]
    if absent:
        missing.extend(name for name in absent if name not in missing)
        return np.ones(np.asarray(arrays["land"]).shape)
    # On a flat world's sheet the habitat reads the sheet's own cells: its
    # slopes, water reach, coast and cell areas, the edges joined only on a
    # torus (world/species_ranges.py ``Habitat`` on its world's own plane).
    habitat = _habitat(arrays, radius_km, realms)
    return np.max([habitat.native(species_by_id(name), domestic=True, cradles=cradles)
                   for name in GRAZERS], axis=0).astype(np.float64)


def measure(world: Mapping[str, Any], ground) -> Dict[str, Any]:
    """Attach ``fish``, ``herds`` and ``forage`` ceilings (person-years a normal year) to ``ground``."""
    from .history_ground import HISTORY_FIELDS, _cell_area_km2
    from .history_capacity import PEAK_FOOD_DENSITY
    arrays = world["arrays"]
    labels = ground.labels
    H, W = labels.shape
    P = ground.count
    missing: list = []

    def get(name, fallback):
        if name in arrays and np.asarray(arrays[name]).shape == (H, W):
            return np.asarray(arrays[name], np.float64)
        missing.append(name)
        return fallback()

    land = np.asarray(arrays["land"], bool)
    lake = np.asarray(arrays.get("lake", np.zeros_like(land)), bool)
    elev = get("elevation", lambda: np.where(land, 200.0, -3000.0))
    area = _cell_area_km2(H, W, ground.radius_km)
    temp = get("temp_annual", lambda: np.full((H, W), 12.0))
    cold = get("temp_coldest", lambda: temp - 10.0)
    ice = get("ice_fraction", lambda: np.zeros((H, W)))

    def optional(name):
        value = arrays.get(name)
        return None if value is None or np.asarray(value).shape != (H, W) else np.asarray(value)
    from .marine import productivity_arrays
    sea = ~land
    sea_yield = np.nan_to_num(productivity_arrays(
        elevation=elev, land=land, temp_annual=temp, temp_coldest=cold, ice_fraction=ice,
        sst_anomaly=optional("sst_anomaly"), discharge_mean_m3s=optional("discharge_mean_m3s"),
        is_river=optional("is_river"), current_v=optional("current_v")), nan=0.0)
    regime = optional("lake_regime_id")
    if regime is None:
        salt = np.zeros_like(lake)
    else:
        from .decision_maps import SALINE_LAKE_REGIMES
        salt = lake & np.isin(regime, SALINE_LAKE_REGIMES)
    lake_yield = (np.clip((temp + 5.0) / 25.0, 0.1, 1.0) * (1.0 - 0.75 * np.clip(ice, 0.0, 1.0))
                  * np.where(salt, 1 / 3, 1.0))
    water = sea | lake
    step_km = math.pi * ground.radius_km / H
    from .planar_grid import current_sheet
    sheet = current_sheet()
    if sheet is not None:
        # A flat world's cell, its mean side on the sheet.
        step_km = math.sqrt(sheet.cell_km2(H, W))
    steps = max(1, int(round(FISH_REACH_KM / step_km)))
    fished = _waters(labels, water, steps)
    density = np.where(lake, LAKE_FISH_DENSITY * lake_yield, SEA_FISH_DENSITY * sea_yield)
    on = fished >= 0
    fish = np.bincount(fished[on], weights=(area * density)[on], minlength=P)

    # Herds and wild food on the parcels' own ground not under crops.
    biome = optional("biome_id")
    if biome is None:
        missing.append("biome_id")
        biome = np.zeros((H, W), np.int64)
    crops = getattr(ground, "crop_density", None)
    wild_share = (np.ones((H, W)) if crops is None
                  else 1.0 - np.clip(np.asarray(crops, np.float64) / PEAK_FOOD_DENSITY, 0.0, 1.0))
    grazing_fields = {name: arrays[name] for name in HISTORY_FIELDS if name in arrays}
    grazing = _grazing(grazing_fields, ground.radius_km, missing, world.get("bio_realms"),
                       world.get("farming_cradles"))
    held = labels >= 0
    idx = labels[held]
    weight = (area * wild_share)[held]
    herds = np.bincount(idx, weights=weight * (_by_biome(biome, HERD_DENSITY) * grazing)[held], minlength=P)
    forage = np.bincount(idx, weights=weight * _by_biome(biome, FORAGE_DENSITY)[held], minlength=P)
    ground.fish, ground.herds, ground.forage = fish, herds, forage
    evidence = {
        "version": VERSION, "units": "person-years of food in a normal year",
        "fisheries": float(fish.sum()), "herds": float(herds.sum()), "foraging": float(forage.sum()),
        "fish_reach_km": FISH_REACH_KM, "fish_reach_cells": steps,
        "basis": ("Fisheries: water within 60 km of a parcel's shore, 4 person-years a km² of sea at the "
                  "Fisheries map's productivity 1 and 3 of lake by its warmth and ice (a salt lake a third). "
                  "Herds: pasture by biome on the ground not under crops, times the best herd animal's "
                  "habitat on the species maps, among those that spread there as domesticates. Foraging: wild food by biome on the ground not under crops. "
                  "Scenario ceilings, not stock assessments, herd counts or measured forager densities."),
        "fallback_fields": sorted(set(missing)),
    }
    ground.evidence["wild_food"] = evidence
    if staples := world.get("authored_staples"):
        ground.evidence["authored_staples"] = _staple_evidence(staples, arrays, ground, fished)
    return evidence


def _staple_evidence(staples, arrays, ground, fished):
    """Record overlap with parcels or their fishing reach without assigning yields."""
    from .species_ranges import LIVES, REQUIRED_FIELDS

    available = all(key in arrays for key in REQUIRED_FIELDS)
    habitat = _habitat(arrays, ground.radius_km) if available else None
    by_domain = {"land": ground.labels, "sea": fished}
    results = []
    for row in staples:
        parcels = None
        if habitat is not None and (row["domain"] == "land" or "ice_fraction" in arrays):
            labels = by_domain[row["domain"]]
            # Omit the ID so Habitat keeps shared terrain but no per-species grid.
            scores = habitat.suitability({"domain": row["domain"], **row["envelope"]})
            parcels = int(np.unique(labels[(labels >= 0) & (scores >= LIVES)]).size)
        results.append({"id": row["id"], "name": row["name"], "goods": row["goods"], "parcels": parcels})
    return results
