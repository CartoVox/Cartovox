"""Where each crop, herd animal, wild animal and plant could live.

A tester asked for "agriculture / livestock maps for cows, coffee, teas, other
varieties of flora and fauna", a separate map for each. The domestication
layer answers a different question (where farming could *begin*); this one
answers "where would coffee grow here", species by species, from the saved
climate, soil, relief and water of the world.

Each species is an **envelope**: the band of annual, coldest-month and
warmest-month temperature, yearly rain, altitude, forest cover and slope it
tolerates, soft at the edges so a range thins out instead of stopping at a
line. Some need more than climate:

* ``water`` -- ``"needs"``: only beside rivers, lakes or where water gathers
  (rice paddies, water buffalo, beavers, crocodiles); ``"oasis"``: rain *or* a
  river will do (the date palm of a desert river valley).
* ``fertility`` -- how much good soil matters (0 for wild plants that make do,
  near 1 for a cereal crop).
* ``coast`` -- only on the shore (mangroves).

Suitability is the product of the factors, 0 to 1. It is habitat, not
history: whether anyone brought cattle to a continent is a story decision,
and these maps say where they would thrive if someone did.
"""

from __future__ import annotations

from functools import lru_cache
import os
from typing import Any, Dict, List, Mapping, Optional, Sequence

import numpy as np

SCHEMA_VERSION = 1

GROUPS = (
    ("crops", "Crops"),
    ("livestock", "Livestock"),
    ("wild_animals", "Wild animals"),
    ("wild_plants", "Wild plants and trees"),
)
GROUP_LABELS = dict(GROUPS)

#: Temperatures are degrees C (annual mean, coldest month, warmest month),
#: rain is mm a year, altitude metres, canopy 0..1 (closed forest near 1).
#: A bound of None is open-ended.
SPECIES: tuple = (
    # ---------------------------------------------------------------- crops
    {"id": "wheat", "name": "Wheat", "group": "crops",
     "note": "Cool-season cereal of mild, moderately dry plains; hates waterlogged tropics.",
     "temp_annual": (4, 20), "temp_warmest": (14, 31), "temp_coldest": (-25, 16),
     "precip": (250, 1100), "elevation": (None, 3200), "slope_max": 0.12, "fertility": 0.8},
    {"id": "rice", "name": "Rice (paddy)", "group": "crops",
     "note": "Flooded fields on warm, flat, well-watered lowland: river plains and deltas.",
     "temp_annual": (17, 31), "temp_warmest": (22, None), "precip": (1100, 4500),
     "elevation": (None, 1800), "slope_max": 0.05, "fertility": 0.7, "water": "oasis"},
    {"id": "maize", "name": "Maize", "group": "crops",
     "note": "Summer-rain cereal; needs a warm, frost-free growing season.",
     "temp_annual": (10, 29), "temp_warmest": (19, 34), "precip": (500, 1800),
     "elevation": (None, 3000), "slope_max": 0.14, "fertility": 0.75},
    {"id": "potato", "name": "Potato", "group": "crops",
     "note": "Tuber of cool uplands and cool-summer lowlands; wilts in heat.",
     "temp_annual": (4, 19), "temp_warmest": (11, 25), "precip": (400, 1600),
     "elevation": (None, 4200), "slope_max": 0.2, "fertility": 0.6},
    {"id": "coffee", "name": "Coffee", "group": "crops",
     "note": "Frost-free tropical highlands with steady rain; lowland heat stresses it.",
     "temp_annual": (16, 25), "temp_coldest": (10, None), "temp_warmest": (None, 30),
     "precip": (1200, 2800), "elevation": (250, 2400), "slope_max": 0.3, "fertility": 0.55},
    {"id": "tea", "name": "Tea", "group": "crops",
     "note": "Humid hills with heavy rain and good drainage; survives light frost.",
     "temp_annual": (13, 28), "temp_coldest": (-3, None), "precip": (1300, 4500),
     "elevation": (None, 2300), "slope_max": 0.35, "fertility": 0.45, "drainage": True},
    {"id": "cacao", "name": "Cacao", "group": "crops",
     "note": "Shade tree of hot, wet, frost-free lowland rainforest margins.",
     "temp_annual": (21, 30), "temp_coldest": (16, None), "precip": (1400, 3800),
     "elevation": (None, 1000), "slope_max": 0.25, "fertility": 0.6},
    {"id": "sugarcane", "name": "Sugarcane", "group": "crops",
     "note": "Tall grass of hot, sunny, wet lowlands, or dry ones with a river to draw on.",
     "temp_annual": (20, 31), "temp_coldest": (10, None), "precip": (1100, 3000),
     "elevation": (None, 1200), "slope_max": 0.1, "fertility": 0.7, "water": "oasis"},
    {"id": "cotton", "name": "Cotton", "group": "crops",
     "note": "Needs a long hot summer and a dry harvest; irrigated along desert rivers.",
     "temp_annual": (15, 30), "temp_warmest": (23, 38), "temp_coldest": (-2, None),
     "precip": (450, 1400), "elevation": (None, 1500), "slope_max": 0.1, "fertility": 0.65,
     "water": "oasis"},
    {"id": "olive", "name": "Olive", "group": "crops",
     "note": "Tree of mild winters and hot dry summers; tolerates poor, stony soil.",
     "temp_annual": (13, 21), "temp_coldest": (-3, 13), "temp_warmest": (21, 33),
     "precip": (250, 950), "elevation": (None, 1200), "slope_max": 0.3, "fertility": 0.2},
    {"id": "grape", "name": "Grape vine", "group": "crops",
     "note": "Warm summers, cool winters and modest rain; loves sunny slopes.",
     "temp_annual": (9, 21), "temp_warmest": (17, 30), "temp_coldest": (-14, 10),
     "precip": (350, 1000), "elevation": (None, 1600), "slope_max": 0.3, "fertility": 0.25,
     "drainage": True},
    {"id": "citrus", "name": "Citrus", "group": "crops",
     "note": "Subtropical orchards: warm year-round, damaged by frost.",
     "temp_annual": (16, 28), "temp_coldest": (3, None), "precip": (800, 2200),
     "elevation": (None, 1400), "slope_max": 0.2, "fertility": 0.5, "water": "oasis"},
    {"id": "banana", "name": "Banana", "group": "crops",
     "note": "Hot, humid, frost-free lowlands with rain in every season.",
     "temp_annual": (21, 30), "temp_coldest": (14, None), "precip": (1400, 4000),
     "elevation": (None, 1300), "slope_max": 0.2, "fertility": 0.6},
    {"id": "date_palm", "name": "Date palm", "group": "crops",
     "note": "Desert palm: 'feet in water, head in fire'. Oases and river valleys in dry heat.",
     "temp_annual": (19, 32), "temp_warmest": (28, None), "precip": (None, 350),
     "elevation": (None, 1300), "slope_max": 0.08, "fertility": 0.2, "water": "needs"},
    # ------------------------------------------------------------- livestock
    {"id": "cattle", "name": "Cattle", "group": "livestock",
     "note": "Grazers of open grassland and parkland with reliable water.",
     "temp_annual": (-1, 28), "precip": (350, 1900), "canopy": (None, 0.65),
     "elevation": (None, 3000), "slope_max": 0.18, "fertility": 0.35},
    {"id": "sheep", "name": "Sheep", "group": "livestock",
     "note": "Hardy grazers of cool hills and dry steppe; dislike steamy lowlands.",
     "temp_annual": (-3, 23), "temp_warmest": (None, 32), "precip": (200, 1400),
     "canopy": (None, 0.5), "elevation": (None, 3800), "slope_max": 0.35, "fertility": 0.15},
    {"id": "goat", "name": "Goats", "group": "livestock",
     "note": "Browsers of scrub, rock and mountain; thrive where little else will.",
     "temp_annual": (0, 31), "precip": (100, 1300), "canopy": (None, 0.55),
     "elevation": (None, 4500), "slope_max": 0.6, "fertility": 0.05},
    {"id": "pig", "name": "Pigs", "group": "livestock",
     "note": "Forest-edge foragers of mild, moist country; need shade and water.",
     "temp_annual": (4, 28), "precip": (600, 2400), "canopy": (0.2, None),
     "elevation": (None, 2200), "slope_max": 0.25, "fertility": 0.3},
    {"id": "horse", "name": "Horses", "group": "livestock",
     "note": "Animals of the open steppe and cool grassland.",
     "temp_annual": (-6, 24), "precip": (220, 1100), "canopy": (None, 0.45),
     "elevation": (None, 3200), "slope_max": 0.15, "fertility": 0.2},
    {"id": "camel", "name": "Camels", "group": "livestock",
     "note": "Desert and semi-desert carriers, at home far from water.",
     "temp_annual": (8, 32), "temp_warmest": (22, None), "precip": (None, 450),
     "canopy": (None, 0.2), "elevation": (None, 2500), "slope_max": 0.15},
    {"id": "yak", "name": "Yaks", "group": "livestock",
     "note": "High, cold plateaus and mountain pasture; suffer below the snow country.",
     "temp_annual": (-12, 8), "temp_warmest": (None, 17), "precip": (150, 1200),
     "canopy": (None, 0.4), "elevation": (2500, None), "slope_max": 0.4},
    {"id": "llama", "name": "Llamas and alpacas", "group": "livestock",
     "note": "Grazers of cool, dry tropical and subtropical highlands.",
     "temp_annual": (0, 16), "temp_coldest": (-10, None), "precip": (150, 1000),
     "canopy": (None, 0.35), "elevation": (2200, 5000), "slope_max": 0.4},
    {"id": "reindeer", "name": "Reindeer", "group": "livestock",
     "note": "Herded across tundra and the open edge of the northern forest.",
     "temp_annual": (-16, 3), "temp_warmest": (None, 17), "precip": (150, 1000),
     "canopy": (None, 0.55), "slope_max": 0.25},
    {"id": "water_buffalo", "name": "Water buffalo", "group": "livestock",
     "note": "Wallowers of hot, wet lowlands, rivers and paddies.",
     "temp_annual": (19, 31), "precip": (900, 4000), "elevation": (None, 1200),
     "slope_max": 0.06, "fertility": 0.2, "water": "oasis"},
    # ---------------------------------------------------------- wild animals
    {"id": "deer", "name": "Deer", "group": "wild_animals",
     "note": "Browsers of temperate woodland and its edges.",
     "temp_annual": (-4, 22), "precip": (450, 2200), "canopy": (0.25, 0.9),
     "elevation": (None, 3000), "slope_max": 0.35},
    {"id": "wolf", "name": "Wolves", "group": "wild_animals",
     "note": "Wide-ranging hunters of forest, steppe and tundra in cool climates.",
     "temp_annual": (-15, 20), "precip": (150, 1800), "elevation": (None, 4000),
     "slope_max": 0.5},
    {"id": "bear", "name": "Bears", "group": "wild_animals",
     "note": "Forest and mountain omnivores of cool and cold country.",
     "temp_annual": (-10, 14), "precip": (300, 2200), "canopy": (0.25, None),
     "elevation": (None, 3800), "slope_max": 0.6},
    {"id": "bison", "name": "Bison and wild cattle", "group": "wild_animals",
     "note": "Herds of cool, dry grassland and prairie.",
     "temp_annual": (-5, 16), "precip": (250, 900), "canopy": (None, 0.35),
     "elevation": (None, 2600), "slope_max": 0.12},
    {"id": "elephant", "name": "Elephants", "group": "wild_animals",
     "note": "Giants of warm savanna and tropical forest, never far from water.",
     "temp_annual": (19, 31), "temp_coldest": (12, None), "precip": (450, 3500),
     "elevation": (None, 2500), "slope_max": 0.2, "water": "likes"},
    {"id": "great_cat", "name": "Great cats", "group": "wild_animals",
     "note": "Lions of the savanna, tigers and leopards of warm forest.",
     "temp_annual": (14, 31), "temp_coldest": (0, None), "precip": (300, 3500),
     "elevation": (None, 3000), "slope_max": 0.4},
    {"id": "beaver", "name": "Beavers", "group": "wild_animals",
     "note": "Dam-builders of wooded streams in cool country.",
     "temp_annual": (-8, 15), "precip": (300, 1800), "canopy": (0.2, None),
     "elevation": (None, 2800), "slope_max": 0.12, "water": "needs"},
    {"id": "ibex", "name": "Ibex and wild goats", "group": "wild_animals",
     "note": "Climbers of steep, open, high mountain ground.",
     "temp_annual": (-10, 16), "precip": (150, 1500), "canopy": (None, 0.35),
     "elevation": (1500, None), "slope_min": 0.12},
    {"id": "crocodile", "name": "Crocodiles", "group": "wild_animals",
     "note": "Hunters of warm rivers, lakes, swamps and estuaries.",
     "temp_annual": (21, 32), "temp_coldest": (14, None), "elevation": (None, 1000),
     "slope_max": 0.08, "water": "needs"},
    # ----------------------------------------------------------- wild plants
    {"id": "oak", "name": "Oak", "group": "wild_plants",
     "note": "Broadleaf of the temperate forest, from mild coasts to cold interiors.",
     "temp_annual": (5, 19), "temp_coldest": (-18, 10), "precip": (450, 1700),
     "elevation": (None, 2200), "slope_max": 0.4},
    {"id": "pine", "name": "Pine and fir", "group": "wild_plants",
     "note": "Conifers of cold forest, mountain slopes and poor, sandy ground.",
     "temp_annual": (-8, 15), "precip": (300, 1800), "elevation": (None, 3600),
     "slope_max": 0.6},
    {"id": "birch", "name": "Birch", "group": "wild_plants",
     "note": "Pioneer tree of the cold north and the mountain treeline.",
     "temp_annual": (-10, 9), "temp_warmest": (10, 24), "precip": (300, 1500),
     "slope_max": 0.5},
    {"id": "palm", "name": "Palms", "group": "wild_plants",
     "note": "Frost-free warm coasts, forests and oases.",
     "temp_annual": (19, 32), "temp_coldest": (6, None), "precip": (600, 4500),
     "elevation": (None, 1500), "slope_max": 0.3},
    {"id": "bamboo", "name": "Bamboo", "group": "wild_plants",
     "note": "Fast giant grass of warm, very wet hills and forest.",
     "temp_annual": (12, 29), "temp_coldest": (-4, None), "precip": (1100, 4500),
     "elevation": (None, 3000), "slope_max": 0.5},
    {"id": "cactus", "name": "Cacti and succulents", "group": "wild_plants",
     "note": "Water-hoarders of hot and warm deserts.",
     "temp_annual": (12, 32), "temp_coldest": (-4, None), "precip": (None, 450),
     "elevation": (None, 3000), "slope_max": 0.5},
    {"id": "mangrove", "name": "Mangroves", "group": "wild_plants",
     "note": "Salt-tolerant forest of warm tidal shores and deltas.",
     "temp_annual": (21, 32), "temp_coldest": (16, None), "precip": (700, 5000),
     "elevation": (None, 25), "slope_max": 0.05, "coast": True},
)

SPECIES_BY_ID = {row["id"]: row for row in SPECIES}
DEFAULT_SPECIES = "cattle"
#: Fields the envelopes read from world_data.npz.
REQUIRED_FIELDS = (
    "elevation", "land", "temp_annual", "temp_warmest", "temp_coldest",
    "precip_annual", "canopy", "soil_fertility", "soil_drainage",
    "is_river", "lake", "drainage_km2", "biome_id",
)
#: Suitability at or above this is "thrives" in the reported shares.
THRIVES = 0.5
#: A river worth settling along, as its catchment.
RIVER_CATCHMENT_KM2 = 50_000.0
#: ...and at or above this, "can live".
LIVES = 0.15

# Edge softness per factor: how far past a bound a range fades to nothing.
_SOFT = {"temp_annual": 3.0, "temp_warmest": 3.0, "temp_coldest": 3.0,
         "elevation": 350.0, "canopy": 0.15}


def _band(value: np.ndarray, low: Optional[float], high: Optional[float],
          soft: float) -> np.ndarray:
    """1 inside [low, high], fading linearly to 0 over `soft` beyond each end."""
    value = np.asarray(value, dtype=np.float32)
    result = np.ones(value.shape, dtype=np.float32)
    if low is not None:
        result = np.minimum(result, np.clip((value - (low - soft)) / soft, 0.0, 1.0))
    if high is not None:
        result = np.minimum(result, np.clip(((high + soft) - value) / soft, 0.0, 1.0))
    return result


def _rain_band(precip: np.ndarray, low: Optional[float], high: Optional[float]) -> np.ndarray:
    """Rain fades proportionally: 100 mm matters in a desert, not in a jungle."""
    result = np.ones(precip.shape, dtype=np.float32)
    if low is not None:
        soft = max(60.0, 0.3 * low)
        result = np.minimum(result, np.clip((precip - (low - soft)) / soft, 0.0, 1.0))
    if high is not None:
        soft = max(80.0, 0.3 * high)
        result = np.minimum(result, np.clip(((high + soft) - precip) / soft, 0.0, 1.0))
    return result


def _dilate(mask: np.ndarray, steps: int) -> np.ndarray:
    """Grow a mask by `steps` cells, wrapping east to west."""
    grown = np.asarray(mask, dtype=bool).copy()
    for _ in range(max(0, steps)):
        step = grown.copy()
        step[1:] |= grown[:-1]
        step[:-1] |= grown[1:]
        step |= np.roll(grown, 1, axis=1) | np.roll(grown, -1, axis=1)
        grown = step
    return grown


class Habitat:
    """The saved fields every envelope reads, derived once per world."""

    def __init__(self, fields: Mapping[str, Any]):
        f = {name: np.asarray(fields[name]) for name in fields}
        self.shape = f["elevation"].shape
        self.land = np.asarray(f.get("land", f["elevation"] > 0), dtype=bool)
        self.elevation = np.asarray(f["elevation"], dtype=np.float32)
        self.temp_annual = np.asarray(f["temp_annual"], dtype=np.float32)
        self.temp_warmest = np.asarray(f["temp_warmest"], dtype=np.float32)
        self.temp_coldest = np.asarray(f["temp_coldest"], dtype=np.float32)
        self.precip = np.asarray(f["precip_annual"], dtype=np.float32)
        self.canopy = np.asarray(f.get("canopy", np.zeros(self.shape)), dtype=np.float32)
        self.fertility = np.clip(np.asarray(
            f.get("soil_fertility", np.full(self.shape, 0.5)), dtype=np.float32), 0.0, 1.0)
        self.drainage_quality = np.clip(np.asarray(
            f.get("soil_drainage", np.full(self.shape, 0.5)), dtype=np.float32), 0.0, 1.0)
        rows, cols = self.shape
        # Slope as metres per metre on the saved grid (a sphere of Earth's
        # size is close enough for a habitat threshold).
        cell_m = 40_030_000.0 / cols
        lat = np.deg2rad(90.0 - (np.arange(rows) + 0.5) * 180.0 / rows)
        dx = cell_m * np.maximum(np.cos(lat), 0.05)[:, None]
        gy, gx = np.gradient(self.elevation)
        self.slope = np.hypot(gx / dx, gy / cell_m).astype(np.float32)
        river = np.asarray(f.get("is_river", np.zeros(self.shape)), dtype=bool)
        lake = np.asarray(f.get("lake", np.zeros(self.shape)), dtype=bool)
        drainage = np.asarray(f.get("drainage_km2", np.zeros(self.shape)), dtype=np.float32)
        # Real rivers, not every channel: the saved river mask marks about an
        # eighth of the land, and reach to all of it made a paddy crop or a
        # crocodile of every plain. A catchment of 50,000 km2 is a river a
        # people would farm along; lakes count whole.
        wet = lake | (river & (drainage > RIVER_CATCHMENT_KM2))
        self.water = np.where(_dilate(wet, 1), 1.0,
                              np.where(_dilate(wet, 2), 0.4, 0.0)).astype(np.float32)
        self.coast = (self.land & _dilate(~self.land, 1)).astype(np.float32)
        # Slope over a saved cell tens of kilometres wide is small whatever the
        # ground, and smaller on a coarser grid; so steepness is judged against
        # this world's own rugged ground (its 95th percentile of land slope).
        rugged = float(np.percentile(self.slope[self.land], 95)) if self.land.any() else 0.0
        self.ruggedness = (self.slope / max(rugged, 1e-5)).astype(np.float32)
        biome = np.asarray(f.get("biome_id", np.zeros(self.shape)), dtype=int)
        from .biomes import BIOME_INDEX
        self.barren = self.land & np.isin(biome, [BIOME_INDEX["ice_cap"], BIOME_INDEX["salt_pan"],
                                                  BIOME_INDEX["lake"]])
        weights = np.cos(lat)[:, None] * np.ones((1, cols), dtype=np.float32)
        self.area = weights.astype(np.float32)

    def suitability(self, species: Mapping[str, Any]) -> np.ndarray:
        """0..1 habitat suitability for one species, zero at sea."""
        s = species
        value = _band(self.temp_annual, *_bounds(s, "temp_annual"), _SOFT["temp_annual"])
        for key in ("temp_warmest", "temp_coldest", "elevation", "canopy"):
            if key in s:
                value *= _band(getattr(self, key),
                               *_bounds(s, key), _SOFT[key])
        rain = _rain_band(self.precip, *_bounds(s, "precip")) if "precip" in s else None
        water = s.get("water")
        if water == "needs":
            value *= self.water
            if rain is not None:
                value *= rain
        elif water == "oasis":
            # Enough rain, or a river to make up for its lack.
            value *= np.maximum(rain if rain is not None else 1.0, self.water)
        else:
            if rain is not None:
                value *= rain
            if water == "likes":
                value *= 0.6 + 0.4 * self.water
        if "slope_max" in s:
            limit = _ruggedness_limit(s["slope_max"])
            value *= np.clip(1.0 - (self.ruggedness - limit) / limit, 0.0, 1.0)
        if "slope_min" in s:
            floor = _ruggedness_limit(s["slope_min"])
            value *= np.clip(self.ruggedness / floor, 0.0, 1.0)
        fertility = float(s.get("fertility", 0.0))
        if fertility:
            value *= (1.0 - fertility) + fertility * (0.25 + 0.75 * self.fertility)
        if s.get("drainage"):
            value *= 0.45 + 0.55 * self.drainage_quality
        if s.get("coast"):
            value *= self.coast
        value = np.where(self.land & ~self.barren, value, 0.0)
        return np.clip(value, 0.0, 1.0).astype(np.float32)

    def shares(self, suitability: np.ndarray) -> Dict[str, float]:
        land_area = float(self.area[self.land].sum()) or 1.0
        return {
            "thrives": float(self.area[suitability >= THRIVES].sum()) / land_area,
            "lives": float(self.area[suitability >= LIVES].sum()) / land_area,
        }


def _ruggedness_limit(slope: float) -> float:
    """An envelope's slope (as a gradient on fine ground: 0.05 flat paddy,
    0.3 terraced hills, 0.6 crags) on the ruggedness scale, where 1 is the
    world's 95th-percentile land slope."""
    return 0.2 + 2.7 * float(slope)


def _bounds(species: Mapping[str, Any], key: str):
    low, high = species.get(key, (None, None))
    return (None if low is None else float(low), None if high is None else float(high))


def species(species_id: Optional[str]) -> Mapping[str, Any]:
    """One species by id; the default for an empty id; ValueError otherwise."""
    key = str(species_id or DEFAULT_SPECIES)
    if key not in SPECIES_BY_ID:
        raise ValueError("species must be one of " + ", ".join(sorted(SPECIES_BY_ID)))
    return SPECIES_BY_ID[key]


def suitability_fields(fields: Mapping[str, Any], species_id: Optional[str]) -> Dict[str, np.ndarray]:
    """The derived field the map draws, for one species."""
    return {"species_suitability": Habitat(fields).suitability(species(species_id))}


@lru_cache(maxsize=8)
def _world_summary(data_path: str, mtime_ns: int) -> tuple:
    del mtime_ns  # cache key only
    with np.load(data_path, allow_pickle=False) as data:
        missing = [name for name in REQUIRED_FIELDS if name not in data.files]
        if missing:
            return ()
        habitat = Habitat({name: data[name] for name in REQUIRED_FIELDS})
    rows = []
    for row in SPECIES:
        shares = habitat.shares(habitat.suitability(row))
        rows.append((row["id"], round(shares["thrives"], 4), round(shares["lives"], 4)))
    return tuple(rows)


def world_summary(world_dir: str) -> Dict[str, Dict[str, float]]:
    """Per species, the share of land where it thrives and where it can live.
    Empty when the world has no saved climate to read."""
    path = os.path.join(world_dir, "world_data.npz")
    try:
        stamp = os.stat(path).st_mtime_ns
    except OSError:
        return {}
    return {key: {"thrives": thrives, "lives": lives}
            for key, thrives, lives in _world_summary(path, stamp)}


def species_parameter(world_dir: str) -> Optional[Dict[str, Any]]:
    """The map's species picker, grouped, each with its note and its shares
    of this world's land; None when the world cannot be read."""
    summary = world_summary(world_dir)
    if not summary:
        return None
    options: List[Dict[str, Any]] = []
    for row in SPECIES:
        shares = summary.get(row["id"], {"thrives": 0.0, "lives": 0.0})
        options.append({
            "key": row["id"], "label": row["name"],
            "group": GROUP_LABELS[row["group"]],
            "note": row["note"],
            "metrics": [
                {"label": "Thrives on", "value": round(100 * shares["thrives"], 1),
                 "unit": "% of land"},
                {"label": "Can live on", "value": round(100 * shares["lives"], 1),
                 "unit": "% of land"},
            ],
        })
    return {
        "key": "species", "label": "Species", "default": DEFAULT_SPECIES,
        "note": "Where it would thrive from this world's climate, soil, relief and water; "
                "whether anyone brought it here is yours to decide.",
        "options": options,
    }
