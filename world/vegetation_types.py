"""Vegetation types: what the plant cover looks like, read over the biomes.

A tester asked for forests split by kind -- needleleaf, broadleaf deciduous,
broadleaf evergreen, mixed -- and grasslands with more depth than "temperate
grassland" and "cold steppe": tall-grass prairie, short-grass steppe, humid
pampas, tree and grass savanna, shrub steppe.

This remains a reading over the saved biome vocabulary, the way an atlas's vegetation map reads a
climate map: each biome is split by the saved climate of its own cell --
coldest and warmest month, annual rain, how even the rain is through the
year -- and by the saved canopy and height. It is computed on request from
world_data.npz, so every saved world has it without a rebuild. Model 4's
explicit prairie, montane and flooded-grassland classes retain their saved
meaning rather than being split again by this older overlay.

The rules, with the places on Earth they follow:

* Boreal forest is needleleaf evergreen (spruce, fir, pine), and needleleaf
  deciduous where winters are fiercest and summers short (the larch forests of
  eastern Siberia).
* Temperate broadleaf forest is mixed where winters are hard (Great Lakes,
  Russian plain), deciduous where they are cold but bearable (beech and oak),
  evergreen where frost is rare and rain falls all year (laurel forests of
  southern Japan and the Canaries), and needleleaf high in the mountains.
* Temperate rainforest is needleleaf where summers are cool (the Pacific
  Northwest) and broadleaf evergreen where they are warm (Valdivia, New
  Zealand's lowland forests).
* Tropical rainforest is broadleaf evergreen; monsoon forest sheds its
  leaves in the dry season; Mediterranean woodland is sclerophyll.
* Savanna carries trees where the rain is ample and the canopy holds
  (miombo, cerrado) and is open grass where it is not (Serengeti plains).
* Boreal forest with milder winters and warm summers is mixed (the southern
  taiga, where birch and aspen join the conifers).
* Temperate grassland is humid pampas where winters are mild and rain is
  plentiful, tall-grass prairie where rain is ample, and short-grass steppe
  where it is not; cold steppe is short-grass where it is wetter and shrub
  steppe (sagebrush) where it is dry; semi-arid scrub is shrub steppe where
  winters freeze and thorn scrub where they do not.
"""

from __future__ import annotations

from functools import lru_cache
import os

import numpy as np

from .biomes import BIOME_INDEX
from .manifest import saved_world_stamp

#: key, label, colour, value (0 is "not vegetation": sea, lakes).
#: No two colours are near-twins (tests/test_map_colour_vision.py).
VEGETATION_CLASSES = (
    ("needleleaf_evergreen", "Needleleaf evergreen forest", (46, 92, 76), 1),
    ("needleleaf_deciduous", "Larch forest (needleleaf deciduous)", (118, 137, 80), 2),
    ("mixed", "Mixed forest", (79, 121, 77), 3),
    ("broadleaf_deciduous", "Broadleaf deciduous forest", (104, 150, 62), 4),
    ("broadleaf_evergreen_temperate", "Temperate broadleaf evergreen forest", (54, 128, 92), 5),
    ("broadleaf_evergreen_tropical", "Tropical broadleaf evergreen forest", (24, 98, 56), 6),
    ("tropical_seasonal", "Tropical dry-season deciduous forest", (128, 150, 58), 7),
    ("sclerophyll", "Sclerophyll woodland", (150, 151, 90), 8),
    ("tree_savanna", "Tree savanna", (168, 162, 70), 9),
    ("grass_savanna", "Grass savanna", (206, 190, 104), 10),
    ("tall_grass", "Tall-grass prairie", (150, 182, 88), 11),
    ("humid_grassland", "Humid grassland (pampas)", (120, 172, 116), 12),
    ("short_grass", "Short-grass steppe", (190, 186, 122), 13),
    ("shrub_steppe", "Shrub steppe", (187, 171, 144), 14),
    ("thorn_scrub", "Thorn scrub", (196, 166, 106), 15),
    ("desert", "Desert", (230, 206, 150), 16),
    ("tundra", "Tundra", (156, 162, 140), 17),
    ("alpine", "Alpine meadow and fell", (184, 176, 172), 18),
    ("wetland", "Marsh, fen and bog", (118, 146, 136), 19),
    ("swamp_forest", "Swamp forest", (53, 75, 66), 20),
    ("mangrove", "Mangrove", (72, 120, 96), 21),
    ("ice", "Ice and polar desert", (236, 241, 246), 22),
    ("salt_pan", "Salt pan", (214, 208, 194), 23),
    ("flooded_grassland", "Seasonally flooded grassland potential", (112, 160, 128), 24),
    ("montane_grassland", "Montane grassland", (144, 166, 118), 25),
    ("built", "Built ground", (148, 140, 130), 26),
)
VEGETATION_BY_KEY = {row[0]: row for row in VEGETATION_CLASSES}
VEGETATION_BY_VALUE = {row[3]: row for row in VEGETATION_CLASSES}
#: The classes an author asked about, grouped as the key groups them.
FOREST_KEYS = ("needleleaf_evergreen", "needleleaf_deciduous", "mixed", "broadleaf_deciduous",
               "broadleaf_evergreen_temperate", "broadleaf_evergreen_tropical",
               "tropical_seasonal", "sclerophyll", "swamp_forest", "mangrove")
GRASSLAND_KEYS = ("tree_savanna", "grass_savanna", "tall_grass", "humid_grassland",
                  "short_grass", "shrub_steppe", "thorn_scrub",
                  "flooded_grassland", "montane_grassland")

REQUIRED_FIELDS = frozenset({"land", "elevation", "biome_id", "temp_coldest", "temp_warmest",
                             "precip_annual"})
OPTIONAL_FIELDS = ("canopy",)
SEASONAL_FIELDS = tuple(f"season_{season}_precip_raw"
                        for season in ("midwinter", "spring", "midsummer", "autumn"))

#: Thresholds (°C, mm a year, 0..1).
LARCH_COLDEST_C = -25.0        # Yakutia's winters; below this larch replaces spruce
LARCH_WARMEST_C = 18.0
MIXED_COLDEST_C = -3.0         # harder winters than this mix conifers into broadleaf
MIXED_TAIGA_COLDEST_C = -14.0  # a milder taiga with warm summers is mixed too
MIXED_TAIGA_WARMEST_C = 17.5
EVERGREEN_COLDEST_C = 5.0      # milder winters than this keep broadleaf leaves
EVENNESS_EVERGREEN = 0.45      # driest season over the mean: rain all year
MONTANE_CONIFER_M = 1600.0
RAINFOREST_CONIFER_WARMEST_C = 17.0
TREE_SAVANNA_CANOPY = 0.28
TREE_SAVANNA_RAIN_MM = 1100.0
PAMPAS_COLDEST_C = 3.0
PAMPAS_RAIN_MM = 500.0
TALL_GRASS_RAIN_MM = 470.0
SHRUB_STEPPE_RAIN_MM = 140.0
THORN_SCRUB_COLDEST_C = 4.0


def rain_evenness(seasonal_precip: np.ndarray | None, shape) -> np.ndarray:
    """The driest season's rain over the mean season's, 0 (a dry season with
    no rain) to 1 (even all year). Without seasons, assume even rain."""
    if seasonal_precip is None:
        return np.ones(shape)
    seasons = np.maximum(np.asarray(seasonal_precip, dtype=float), 0.0)
    mean = seasons.mean(axis=0)
    return np.clip(seasons.min(axis=0) / np.maximum(mean, 1e-9), 0.0, 1.0)


def classify_arrays(*, land, elevation, biome_id, temp_coldest, temp_warmest, precip_annual,
                    canopy=None, seasonal_precip=None) -> np.ndarray:
    """Vegetation class values (``VEGETATION_CLASSES``) for every cell; 0 at sea."""
    land = np.asarray(land, dtype=bool)
    shape = land.shape
    # An author's own biome reads as what grows in it (world/custom_biomes.py).
    from .custom_biomes import host_ids
    biome = host_ids(np.asarray(biome_id, dtype=np.int32))
    cold = np.asarray(temp_coldest, dtype=float)
    warm = np.asarray(temp_warmest, dtype=float)
    rain = np.maximum(np.asarray(precip_annual, dtype=float), 0.0)
    height = np.asarray(elevation, dtype=float)
    cover = (np.clip(np.asarray(canopy, dtype=float), 0.0, 1.0) if canopy is not None
             else np.full(shape, 0.5))
    even = rain_evenness(seasonal_precip, shape)
    out = np.zeros(shape, dtype=np.int16)

    def put(mask, key):
        out[mask & land & (out == 0)] = VEGETATION_BY_KEY[key][3]

    def biome_is(*keys):
        return np.isin(biome, [BIOME_INDEX[key] for key in keys])

    # Ice, bare ground and the wetlands keep their biome's own reading. A
    # tall-grass prairie (500 mm and more, summer rain) with mild winters is
    # the pampas: since the prairie classes, that is where humid grassland is.
    prairie = biome_is("tall_grass_prairie")
    put(prairie & (cold >= PAMPAS_COLDEST_C) & (rain >= PAMPAS_RAIN_MM), "humid_grassland")
    put(prairie, "tall_grass")
    put(biome_is("short_grass_prairie"), "short_grass")
    put(biome_is("flooded_grassland"), "flooded_grassland")
    put(biome_is("montane_grassland"), "montane_grassland")
    put(biome_is("built_ground"), "built")
    put(biome_is("ice_cap", "polar_desert"), "ice")
    put(biome_is("salt_pan"), "salt_pan")
    put(biome_is("hot_desert", "cold_desert", "sand_dunes"), "desert")
    put(biome_is("tundra"), "tundra")
    put(biome_is("alpine"), "alpine")
    put(biome_is("mangrove"), "mangrove")
    put(biome_is("swamp"), "swamp_forest")
    put(biome_is("marsh", "bog", "salt_marsh"), "wetland")

    # Boreal forest.
    taiga = biome_is("taiga")
    put(taiga & (cold < LARCH_COLDEST_C) & (warm < LARCH_WARMEST_C), "needleleaf_deciduous")
    put(taiga & (cold >= MIXED_TAIGA_COLDEST_C) & (warm >= MIXED_TAIGA_WARMEST_C), "mixed")
    put(taiga, "needleleaf_evergreen")

    # Temperate broadleaf forest, split by winter, rain and height.
    broadleaf = biome_is("temperate_forest")
    put(broadleaf & (height >= MONTANE_CONIFER_M), "needleleaf_evergreen")
    put(broadleaf & (cold < MIXED_COLDEST_C), "mixed")
    put(broadleaf & (cold >= EVERGREEN_COLDEST_C) & (even >= EVENNESS_EVERGREEN),
        "broadleaf_evergreen_temperate")
    put(broadleaf, "broadleaf_deciduous")

    rainforest = biome_is("temperate_rain")
    put(rainforest & ((warm < RAINFOREST_CONIFER_WARMEST_C) | (height >= MONTANE_CONIFER_M)),
        "needleleaf_evergreen")
    put(rainforest, "broadleaf_evergreen_temperate")

    put(biome_is("tropical_rain"), "broadleaf_evergreen_tropical")
    put(biome_is("monsoon_forest"), "tropical_seasonal")
    put(biome_is("mediterranean"), "sclerophyll")

    savanna = biome_is("savanna")
    # The saved savanna canopy is high almost everywhere, so rain decides; a
    # sparse canopy still opens the grass.
    put(savanna & (cover >= TREE_SAVANNA_CANOPY) & (rain >= TREE_SAVANNA_RAIN_MM),
        "tree_savanna")
    put(savanna, "grass_savanna")

    grass = biome_is("temperate_grass")
    put(grass & (cold >= PAMPAS_COLDEST_C) & (rain >= PAMPAS_RAIN_MM), "humid_grassland")
    put(grass & (rain >= TALL_GRASS_RAIN_MM), "tall_grass")
    put(grass, "short_grass")

    steppe = biome_is("cold_steppe")
    put(steppe & (rain < SHRUB_STEPPE_RAIN_MM), "shrub_steppe")
    put(steppe, "short_grass")

    scrub = biome_is("semi_arid")
    put(scrub & (cold >= THORN_SCRUB_COLDEST_C), "thorn_scrub")
    put(scrub, "shrub_steppe")
    return out


def _load(source) -> dict:
    """The saved fields the classes read.

    The temperatures are the coldest and warmest month, saved on the land
    grid at each cell's own height; no season's temperature is read. The
    four seasonal rainfall samples are saved at half resolution and grown to
    the land grid as the Agricultural calendar, Köppen and the storm map grow
    them (grid_sampling.linear_grid, convex). A bicubic grew them before:
    beside a wet cell it overshot into negative rain (172-394 season samples
    on the land of the compact 576601 and 60613 and Dim Star 576601 worlds),
    a rainless season that took broadleaf forest off the evergreen side of
    the rain-evenness line.
    """
    from .grid_sampling import linear_grid
    from .field_source import source_for
    source = source_for(source)
    data = source.fields(REQUIRED_FIELDS | set(OPTIONAL_FIELDS) | set(SEASONAL_FIELDS))
    missing = sorted(REQUIRED_FIELDS - set(data.files))
    if missing:
        raise ValueError("saved vegetation fields missing: " + ", ".join(missing))
    fields = {name: np.asarray(data[name]) for name in REQUIRED_FIELDS}
    for name in OPTIONAL_FIELDS:
        fields[name] = np.asarray(data[name]) if name in data.files else None
    shape = fields["land"].shape
    if set(SEASONAL_FIELDS).issubset(data.files):
        from .seasonal_inputs import validate_seasonal_fields
        validate_seasonal_fields(data, SEASONAL_FIELDS)
        fields["seasonal_precip"] = np.stack([
            linear_grid(np.asarray(data[name], dtype=float), shape)
            for name in SEASONAL_FIELDS])
    else:
        fields["seasonal_precip"] = None
    return fields


def classify_source(source) -> np.ndarray:
    """Vegetation types for every land cell of a field source's frame."""
    fields = _load(source)
    return classify_arrays(
        land=fields["land"], elevation=fields["elevation"], biome_id=fields["biome_id"],
        temp_coldest=fields["temp_coldest"], temp_warmest=fields["temp_warmest"],
        precip_annual=fields["precip_annual"], canopy=fields["canopy"],
        seasonal_precip=fields["seasonal_precip"])


@lru_cache(maxsize=8)
def _classify_cached(world_dir: str, stamp: tuple) -> np.ndarray:
    del stamp
    from .field_source import WorldFieldSource
    return classify_source(WorldFieldSource(world_dir))


def classify_saved_world(world_dir: str) -> np.ndarray:
    real = os.path.realpath(world_dir)
    return _classify_cached(real, saved_world_stamp(real))


def class_row(value: int):
    return VEGETATION_BY_VALUE.get(int(value))
