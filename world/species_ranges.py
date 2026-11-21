"""Where each crop, herd animal, wild animal, plant and sea creature could live.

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
  (beavers, crocodiles, the date palm); ``"oasis"``: rain *or* a river will
  do (paddy rice, sugarcane, cotton along a desert river); ``"likes"``: better
  beside water, possible without it (elephants, ducks).
  ``"irrigated"``: dry-ground cereal availability follows the Agricultural
  calendar's irrigation (decision_maps.irrigation_credit: a reliable river,
  fresh lake, oasis or spring, or half by a flooding river); excess rain
  still limits habitat. ``"watered"``: as ``"needs"``, or at an oasis or
  spring (the date palm).
* ``fertility`` -- how much good soil matters (0 for wild plants that make do,
  near 1 for a cereal crop).
* ``coast`` -- only on the shore (mangroves).
* ``requires`` -- lives only inside another species' range (the silkworm
  eats nothing but mulberry leaves).

Species of the ``sea`` group live in the ocean instead, and read the sea's
own saved fields: depth below sea level, the current-bent surface
temperature and the relative productivity index of the Fisheries map
(world/marine.py). The world saves no water clarity, salinity or sea-floor
type, so depth and warmth stand in for them and each note says so.

Suitability is the product of the factors, 0 to 1. It is habitat, not
history: whether anyone brought cattle to a continent is a story decision,
and these maps say where they would thrive if someone did.

Wild things are the exception. Nobody carried deer or oaks, so a wild
species that walks (or whose seeds fall near the tree) is mapped where it is
**native**: in the realm of wild life it thrives in most and the realms
joined to it by land within the age of its lineage (world/biogeography.py).
Across an older sea it never arrived, however good the ground. Birds, wind
and sea currents carry some (``DISPERSAL``), and they reach every realm.

Every species also names its ``uses`` (grain, wine, dye, wool, timber,
pearls ...), short plain words the map's search reads and the goods of a
world's markets can be traced back to.
"""

from __future__ import annotations

from functools import lru_cache
import json
import math
import os
from typing import Any, Dict, List, Mapping, Optional, Sequence

import numpy as np

from . import author_species
from .custom_biomes import SIGNATURE_GROUND_FIELDS
from .ui_text import Figure, Joined, Text, sidecars, signed_figure

#: Bumped when the catalogue or the picker's output changes shape (2: the
#: sea, bees and silkworms, uses, needs and the key; river reach in km).
SCHEMA_VERSION = 7
#: 2: configured sphere, periodic slope, exact water distance. 3: beside
#: water is beside the calendar's reliable water (decision_maps.
#: reliable_water: a perennial river still carrying 10 m3/s in its driest
#: season, or a fresh lake), not a 50,000 km2 catchment or any lake.
HABITAT_VERSION = 6
#: 4: wheat and barley may use the calendar's modeled irrigation availability
#: within its full 35 km reach, retaining the envelope's excess-rain limit.
#: 5: ...and from oases and springs, half from flooding rivers; the date palm
#: grows at an oasis or spring as beside a reliable river.
#: 6: a wild walker only in the realms of wild life it is native to
#: (world/biogeography.py).
DEFAULT_RADIUS_KM = 6100.0


def saved_radius_km(world_dir):
    """Use recorded radius; absent legacy settings use the generator default."""
    if not world_dir:
        return DEFAULT_RADIUS_KM
    try:
        with open(os.path.join(world_dir, "world_config.json"), encoding="utf-8") as handle:
            radius = float(json.load(handle).get("radius_km", DEFAULT_RADIUS_KM))
    except FileNotFoundError:
        return DEFAULT_RADIUS_KM
    if not math.isfinite(radius) or radius <= 0:
        raise ValueError("Habitat planet radius must be finite and positive")
    return radius

GROUPS = (
    ("crops", "Crops"),
    ("livestock", "Livestock"),
    ("husbandry", "Bees and silkworms"),
    ("wild_animals", "Wild animals"),
    ("wild_plants", "Wild plants and trees"),
    ("sea", "Sea and shore"),
    ("pests", "Pests"),
    ("medicinal", "Medicinal and culinary plants"),
    ("toxic", "Poisonous plants"),
)
MAP_GROUPS = (*GROUPS, ("fungi", "Fungi"), ("parasites", "Parasites"),
              ("pollinators", "Pollinators"), ("author_species", "Your species"))
GROUP_LABELS = dict(MAP_GROUPS)
#: Groups that live in the ocean rather than on land.
SEA_GROUPS = frozenset({"sea"})

#: Temperatures are degrees C (annual mean, coldest month, warmest month),
#: rain is mm a year, altitude metres, canopy 0..1 (closed forest near 1).
#: A bound of None is open-ended. Sea species give depth in metres below
#: the surface, sea-surface temperature and the Fisheries productivity
#: index (0 blue desert .. 1 richest) instead.
SPECIES: tuple = (
    # ---------------------------------------------------------------- crops
    {"id": "wheat", "name": "Wheat", "group": "crops",
     "note": "Cool-season cereal of mild plains, rain-fed or with reliable irrigation; hates waterlogged tropics.",
     "uses": ("grain", "bread", "beer"),
     "temp_annual": (4, 20), "temp_warmest": (14, 31), "temp_coldest": (-25, 16),
     "precip": (250, 1100), "elevation": (None, 3200), "slope_max": 0.12, "fertility": 0.8,
     "water": "irrigated"},
    {"id": "barley", "name": "Barley", "group": "crops",
     "note": "Hardiest cereal: short cool summers, thin soils and high valleys, rain-fed or reliably irrigated; the brewer's grain.",
     "uses": ("grain", "beer", "spirits", "fodder"),
     "temp_annual": (2, 20), "temp_warmest": (12, 30), "temp_coldest": (-30, 14),
     "precip": (200, 1000), "elevation": (None, 4500), "slope_max": 0.15, "fertility": 0.6,
     "water": "irrigated"},
    {"id": "rye", "name": "Rye", "group": "crops",
     "note": "Cold-hardy cereal of poor, sandy northern ground where wheat fails.",
     "uses": ("grain", "bread", "spirits"),
     "temp_annual": (-1, 15), "temp_warmest": (12, 26), "temp_coldest": (-35, 8),
     "precip": (300, 1200), "elevation": (None, 3500), "slope_max": 0.15, "fertility": 0.3},
    {"id": "rice", "name": "Rice (paddy)", "group": "crops",
     "note": "Flooded fields on warm, flat, well-watered lowland: river plains and deltas.",
     "uses": ("grain", "rice wine"),
     "temp_annual": (17, 31), "temp_warmest": (22, None), "precip": (1100, 4500),
     "elevation": (None, 1800), "slope_max": 0.05, "fertility": 0.7, "water": "oasis"},
    {"id": "maize", "name": "Maize", "group": "crops",
     "note": "Summer-rain cereal; needs a warm, frost-free growing season.",
     "uses": ("grain", "beer", "fodder"),
     "temp_annual": (10, 29), "temp_warmest": (19, 34), "precip": (500, 1800),
     "elevation": (None, 3000), "slope_max": 0.14, "fertility": 0.75},
    {"id": "sorghum", "name": "Sorghum", "group": "crops",
     "note": "Drought-tough grain of hot savannas; porridge, flatbread and sorghum beer.",
     "uses": ("grain", "beer", "fodder"),
     "temp_annual": (18, 32), "temp_warmest": (24, 38), "temp_coldest": (5, None),
     "precip": (350, 1200), "elevation": (None, 2000), "slope_max": 0.12, "fertility": 0.4},
    {"id": "millet", "name": "Millet", "group": "crops",
     "note": "The driest-country cereal: a short, hot rainy season at the desert's edge.",
     "uses": ("grain", "beer"),
     "temp_annual": (15, 32), "temp_warmest": (22, 38), "precip": (250, 900),
     "elevation": (None, 2500), "slope_max": 0.15, "fertility": 0.3},
    {"id": "potato", "name": "Potato", "group": "crops",
     "note": "Tuber of cool uplands and cool-summer lowlands; wilts in heat.",
     "uses": ("food", "spirits"),
     "temp_annual": (4, 19), "temp_warmest": (11, 25), "precip": (400, 1600),
     "elevation": (None, 4200), "slope_max": 0.2, "fertility": 0.6},
    {"id": "coffee", "name": "Coffee", "group": "crops",
     "note": "Frost-free tropical highlands with steady rain; lowland heat stresses it.",
     "uses": ("drink", "stimulant"),
     "temp_annual": (16, 25), "temp_coldest": (10, None), "temp_warmest": (None, 30),
     "precip": (1200, 2800), "elevation": (250, 2400), "slope_max": 0.3, "fertility": 0.55},
    {"id": "tea", "name": "Tea", "group": "crops",
     "note": "Humid hills with heavy rain and good drainage; survives light frost.",
     "uses": ("drink", "stimulant"),
     "temp_annual": (13, 28), "temp_coldest": (-3, None), "precip": (1300, 4500),
     "elevation": (None, 2300), "slope_max": 0.35, "fertility": 0.45, "drainage": True},
    {"id": "cacao", "name": "Cacao", "group": "crops",
     "note": "Shade tree of hot, wet, frost-free lowland rainforest margins.",
     "uses": ("drink", "food", "stimulant"),
     "temp_annual": (21, 30), "temp_coldest": (16, None), "precip": (1400, 3800),
     "elevation": (None, 1000), "slope_max": 0.25, "fertility": 0.6},
    {"id": "sugarcane", "name": "Sugarcane", "group": "crops",
     "note": "Tall grass of hot, sunny, wet lowlands, or dry ones with a river to draw on.",
     "uses": ("sugar", "rum", "spirits"),
     "temp_annual": (20, 31), "temp_coldest": (10, None), "precip": (1100, 3000),
     "elevation": (None, 1200), "slope_max": 0.1, "fertility": 0.7, "water": "oasis"},
    {"id": "cotton", "name": "Cotton", "group": "crops",
     "note": "Needs a long hot summer and a dry harvest; irrigated along desert rivers.",
     "uses": ("fibre", "textiles", "oil"),
     "temp_annual": (15, 30), "temp_warmest": (23, 38), "temp_coldest": (-2, None),
     "precip": (450, 1400), "elevation": (None, 1500), "slope_max": 0.1, "fertility": 0.65,
     "water": "oasis"},
    {"id": "flax", "name": "Flax", "group": "crops",
     "note": "Cool, moist plains; linen from the stem, linseed oil from the seed.",
     "uses": ("fibre", "textiles", "linen", "oil"),
     "temp_annual": (4, 16), "temp_warmest": (13, 24), "precip": (400, 1100),
     "elevation": (None, 2000), "slope_max": 0.12, "fertility": 0.6},
    {"id": "hemp", "name": "Hemp", "group": "crops",
     "note": "Fast fibre crop of temperate river bottoms; rope, sailcloth and sacking.",
     "uses": ("fibre", "textiles", "rope", "oil"),
     "temp_annual": (5, 22), "temp_warmest": (16, 30), "precip": (500, 1500),
     "elevation": (None, 2500), "slope_max": 0.15, "fertility": 0.7},
    {"id": "olive", "name": "Olive", "group": "crops",
     "note": "Tree of mild winters and hot dry summers; tolerates poor, stony soil.",
     "uses": ("oil", "food"),
     "temp_annual": (13, 21), "temp_coldest": (-3, 13), "temp_warmest": (21, 33),
     "precip": (250, 950), "elevation": (None, 1200), "slope_max": 0.3, "fertility": 0.2},
    {"id": "grape", "name": "Grape vine", "group": "crops",
     "note": "Warm summers, cool winters and modest rain; loves sunny slopes.",
     "uses": ("wine", "fruit", "spirits"),
     "temp_annual": (9, 21), "temp_warmest": (17, 30), "temp_coldest": (-14, 10),
     "precip": (350, 1000), "elevation": (None, 1600), "slope_max": 0.3, "fertility": 0.25,
     "drainage": True},
    {"id": "hops", "name": "Hops", "group": "crops",
     "note": "Climbing bine of cool, moist valleys; needs a winter chill and long summer days. Beer's bitterness.",
     "uses": ("beer",),
     "temp_annual": (6, 14), "temp_warmest": (15, 26), "temp_coldest": (-15, 6),
     "precip": (500, 1200), "elevation": (None, 1200), "slope_max": 0.15, "fertility": 0.7,
     "drainage": True},
    {"id": "apple", "name": "Apple", "group": "crops",
     "note": "Orchard tree that needs a cold winter to fruit; cider country.",
     "uses": ("fruit", "cider"),
     "temp_annual": (5, 16), "temp_warmest": (16, 27), "temp_coldest": (-25, 5),
     "precip": (500, 1400), "elevation": (None, 2200), "slope_max": 0.25, "fertility": 0.5,
     "drainage": True},
    {"id": "citrus", "name": "Citrus", "group": "crops",
     "note": "Subtropical orchards: warm year-round, damaged by frost.",
     "uses": ("fruit",),
     "temp_annual": (16, 28), "temp_coldest": (3, None), "precip": (800, 2200),
     "elevation": (None, 1400), "slope_max": 0.2, "fertility": 0.5, "water": "oasis"},
    {"id": "banana", "name": "Banana", "group": "crops",
     "note": "Hot, humid, frost-free lowlands with rain in every season.",
     "uses": ("fruit", "food"),
     "temp_annual": (21, 30), "temp_coldest": (14, None), "precip": (1400, 4000),
     "elevation": (None, 1300), "slope_max": 0.2, "fertility": 0.6},
    {"id": "date_palm", "name": "Date palm", "group": "crops",
     "note": "Desert palm: 'feet in water, head in fire'. Oases and river valleys in dry heat.",
     "uses": ("fruit", "sugar"),
     "temp_annual": (19, 32), "temp_warmest": (28, None), "precip": (None, 350),
     "elevation": (None, 1300), "slope_max": 0.08, "fertility": 0.2, "water": "watered"},
    {"id": "tobacco", "name": "Tobacco", "group": "crops",
     "note": "Needs a frost-free summer of three months or more and light, well-drained soil.",
     "uses": ("stimulant",),
     "temp_annual": (15, 28), "temp_warmest": (20, 32), "temp_coldest": (-2, None),
     "precip": (500, 1600), "elevation": (None, 1800), "slope_max": 0.12, "fertility": 0.6,
     "drainage": True},
    {"id": "indigo", "name": "Indigo", "group": "crops",
     "note": "Dye shrub of hot, moist tropical lowlands; the deep blue of the world's cloth.",
     "uses": ("dye",),
     "temp_annual": (20, 30), "temp_coldest": (10, None), "precip": (700, 2500),
     "elevation": (None, 1200), "slope_max": 0.12, "fertility": 0.5},
    {"id": "saffron", "name": "Saffron", "group": "crops",
     "note": "Crocus of cold-winter, dry-summer uplands; three threads a flower, dearer than silver.",
     "uses": ("spice", "dye"),
     "temp_annual": (8, 18), "temp_coldest": (-12, 8), "temp_warmest": (20, 30),
     "precip": (250, 700), "elevation": (400, 2600), "slope_max": 0.25, "fertility": 0.3,
     "drainage": True},
    {"id": "cinnamon", "name": "Cinnamon", "group": "crops",
     "note": "Bark of an evergreen laurel of hot, wet tropical coasts and low hills.",
     "uses": ("spice",),
     "temp_annual": (22, 30), "temp_coldest": (17, None), "precip": (1500, 4000),
     "elevation": (None, 1000), "slope_max": 0.3, "fertility": 0.3},
    {"id": "black_pepper", "name": "Black pepper", "group": "crops",
     "note": "Climbing vine of hot, rain-soaked tropical hills; it needs a tree or pole to climb.",
     "uses": ("spice",),
     "temp_annual": (22, 30), "temp_coldest": (16, None), "precip": (1800, 4500),
     "elevation": (None, 1500), "slope_max": 0.35, "fertility": 0.5, "drainage": True},
    {"id": "clove", "name": "Clove", "group": "crops",
     "note": "Evergreen of hot, wet, frost-free islands and coasts; the spice is the flower bud.",
     "uses": ("spice", "oil"),
     "temp_annual": (23, 30), "temp_coldest": (19, None), "precip": (1800, 4500),
     "elevation": (None, 900), "slope_max": 0.25, "fertility": 0.4},
    {"id": "nutmeg", "name": "Nutmeg", "group": "crops",
     "note": "Tree of the hottest, wettest lowland tropics; nutmeg and mace from one fruit.",
     "uses": ("spice",),
     "temp_annual": (24, 30), "temp_coldest": (20, None), "precip": (2000, 4500),
     "elevation": (None, 700), "slope_max": 0.3, "fertility": 0.5},
    {"id": "vanilla", "name": "Vanilla", "group": "crops",
     "note": "Orchid vine of warm, humid, shaded forest edges; far from home each flower is hand-pollinated.",
     "uses": ("spice",),
     "temp_annual": (21, 30), "temp_coldest": (15, None), "precip": (1500, 3500),
     "elevation": (None, 800), "canopy": (0.3, None), "slope_max": 0.25, "fertility": 0.4},
    {"id": "cardamom", "name": "Cardamom", "group": "crops",
     "note": "Shade-loving ginger of humid tropical hill forest, roughly 600 to 1,500 m up.",
     "uses": ("spice",),
     "temp_annual": (18, 27), "temp_coldest": (12, None), "precip": (1500, 4500),
     "elevation": (500, 1600), "canopy": (0.3, None), "slope_max": 0.4, "fertility": 0.5},
    {"id": "mulberry", "name": "Mulberry", "group": "crops",
     "note": "Tree whose leaves are the silkworm's only food; hardy from warm-temperate to subtropical.",
     "uses": ("silk", "fruit"),
     "temp_annual": (8, 26), "temp_coldest": (-15, None), "temp_warmest": (18, 32),
     "precip": (500, 2000), "elevation": (None, 2200), "slope_max": 0.25, "fertility": 0.5},
    # ------------------------------------------------------------- livestock
    {"id": "cattle", "name": "Cattle", "group": "livestock",
     "note": "Grazers of open grassland and parkland with reliable water.",
     "uses": ("meat", "milk", "leather", "draught"),
     "temp_annual": (-1, 28), "precip": (350, 1900), "canopy": (None, 0.65),
     "elevation": (None, 3000), "slope_max": 0.18, "fertility": 0.35},
    {"id": "sheep", "name": "Sheep", "group": "livestock",
     "note": "Hardy grazers of cool hills and dry steppe; dislike steamy lowlands.",
     "uses": ("wool", "textiles", "meat", "milk"),
     "temp_annual": (-3, 23), "temp_warmest": (None, 32), "precip": (200, 1400),
     "canopy": (None, 0.5), "elevation": (None, 3800), "slope_max": 0.35, "fertility": 0.15},
    {"id": "goat", "name": "Goats", "group": "livestock",
     "note": "Browsers of scrub, rock and mountain; thrive where little else will.",
     "uses": ("milk", "meat", "leather", "wool"),
     "temp_annual": (0, 31), "precip": (100, 1300), "canopy": (None, 0.55),
     "elevation": (None, 4500), "slope_max": 0.6, "fertility": 0.05},
    {"id": "pig", "name": "Pigs", "group": "livestock",
     "note": "Forest-edge foragers of mild, moist country; need shade and water.",
     "uses": ("meat", "leather"),
     "temp_annual": (4, 28), "precip": (600, 2400), "canopy": (0.2, None),
     "elevation": (None, 2200), "slope_max": 0.25, "fertility": 0.3},
    {"id": "chicken", "name": "Chickens", "group": "livestock",
     "note": "Kept by nearly every farming people from steppe to jungle; only deep cold and high mountains stop them.",
     "uses": ("eggs", "meat", "feathers"),
     "temp_annual": (-2, 32), "precip": (150, 4000), "elevation": (None, 4000),
     "slope_max": 0.5},
    {"id": "duck", "name": "Ducks", "group": "livestock",
     "note": "Kept on ponds, paddies and river margins; at their best among rice fields.",
     "uses": ("eggs", "meat", "feathers"),
     "temp_annual": (2, 32), "precip": (500, 4000), "elevation": (None, 2000),
     "slope_max": 0.1, "water": "likes"},
    {"id": "horse", "name": "Horses", "group": "livestock",
     "note": "Animals of the open steppe and cool grassland.",
     "uses": ("transport", "draught", "milk"),
     "temp_annual": (-6, 24), "precip": (220, 1100), "canopy": (None, 0.45),
     "elevation": (None, 3200), "slope_max": 0.15, "fertility": 0.2},
    {"id": "donkey", "name": "Donkeys", "group": "livestock",
     "note": "Sure-footed carriers of dry, hot and stony country; they sicken in the wet.",
     "uses": ("transport", "draught", "milk"),
     "temp_annual": (8, 32), "precip": (100, 1200), "canopy": (None, 0.4),
     "elevation": (None, 3500), "slope_max": 0.5},
    {"id": "camel", "name": "Camels", "group": "livestock",
     "note": "Desert and semi-desert carriers, at home far from water.",
     "uses": ("transport", "milk", "wool", "meat"),
     "temp_annual": (8, 32), "temp_warmest": (22, None), "precip": (None, 450),
     "canopy": (None, 0.2), "elevation": (None, 2500), "slope_max": 0.15},
    {"id": "yak", "name": "Yaks", "group": "livestock",
     "note": "High, cold plateaus and mountain pasture; suffer below the snow country.",
     "uses": ("wool", "milk", "transport", "meat"),
     "temp_annual": (-12, 8), "temp_warmest": (None, 17), "precip": (150, 1200),
     "canopy": (None, 0.4), "elevation": (2500, None), "slope_max": 0.4},
    {"id": "llama", "name": "Llamas", "group": "livestock",
     "note": "Pack animals of cool, dry tropical and subtropical highlands.",
     "uses": ("transport", "wool", "meat"),
     "temp_annual": (0, 16), "temp_coldest": (-10, None), "precip": (150, 1000),
     "canopy": (None, 0.35), "elevation": (2200, 5000), "slope_max": 0.4},
    {"id": "alpaca", "name": "Alpacas", "group": "livestock",
     "note": "Fleece herds of the high, cold, wetter grassland near 3,500 to 5,000 m; finer wool than the llama.",
     "uses": ("wool", "textiles"),
     "temp_annual": (-2, 12), "temp_coldest": (-15, None), "precip": (300, 1200),
     "canopy": (None, 0.3), "elevation": (3000, 5000), "slope_max": 0.4},
    {"id": "reindeer", "name": "Reindeer", "group": "livestock",
     "note": "Herded across tundra and the open edge of the northern forest.",
     "uses": ("meat", "milk", "fur", "transport"),
     "temp_annual": (-16, 3), "temp_warmest": (None, 17), "precip": (150, 1000),
     "canopy": (None, 0.55), "slope_max": 0.25},
    {"id": "water_buffalo", "name": "Water buffalo", "group": "livestock",
     "note": "Wallowers of hot, wet lowlands, rivers and paddies.",
     "uses": ("draught", "milk", "meat", "leather"),
     "temp_annual": (19, 31), "precip": (900, 4000), "elevation": (None, 1200),
     "slope_max": 0.06, "fertility": 0.2, "water": "oasis"},
    # ------------------------------------------------------------- husbandry
    {"id": "honeybee", "name": "Honeybees", "group": "husbandry",
     "note": "Hives go wherever summers bring flowers; long hard winters and bare desert limit them. Honey, mead, wax.",
     "uses": ("honey", "mead", "wax"),
     "temp_annual": (2, 30), "temp_warmest": (14, None), "precip": (250, 3000),
     "elevation": (None, 3200), "slope_max": 0.6},
    {"id": "silkworm", "name": "Silkworms", "group": "husbandry",
     "note": "Reared indoors on mulberry leaves through a warm, humid season; lives only inside the mulberry's range.",
     "uses": ("silk", "textiles"),
     "temp_annual": (12, 26), "temp_coldest": (-8, None), "temp_warmest": (22, 32),
     "precip": (700, 2000), "elevation": (None, 1500), "slope_max": 0.2, "fertility": 0.4,
     "requires": "mulberry"},
    # ---------------------------------------------------------- wild animals
    {"id": "deer", "name": "Deer", "group": "wild_animals",
     "note": "Browsers of temperate woodland and its edges.",
     "uses": ("game", "meat", "leather"),
     "temp_annual": (-4, 22), "precip": (450, 2200), "canopy": (0.25, 0.9),
     "elevation": (None, 3000), "slope_max": 0.35},
    {"id": "wolf", "name": "Wolves", "group": "wild_animals",
     "note": "Wide-ranging hunters of forest, steppe and tundra in cool climates.",
     "uses": ("fur",),
     "temp_annual": (-15, 20), "precip": (150, 1800), "elevation": (None, 4000),
     "slope_max": 0.5},
    {"id": "bear", "name": "Bears", "group": "wild_animals",
     "note": "Forest and mountain omnivores of cool and cold country.",
     "uses": ("fur", "meat"),
     "temp_annual": (-10, 14), "precip": (300, 2200), "canopy": (0.25, None),
     "elevation": (None, 3800), "slope_max": 0.6},
    {"id": "bison", "name": "Bison and wild cattle", "group": "wild_animals",
     "note": "Herds of cool, dry grassland and prairie.",
     "uses": ("game", "meat", "leather"),
     "temp_annual": (-5, 16), "precip": (250, 900), "canopy": (None, 0.35),
     "elevation": (None, 2600), "slope_max": 0.12},
    {"id": "elephant", "name": "Elephants", "group": "wild_animals",
     "note": "Giants of warm savanna and tropical forest, never far from water.",
     "uses": ("ivory", "transport"),
     "temp_annual": (19, 31), "temp_coldest": (12, None), "precip": (450, 3500),
     "elevation": (None, 2500), "slope_max": 0.2, "water": "likes"},
    {"id": "great_cat", "name": "Great cats", "group": "wild_animals",
     "note": "Lions of the savanna, tigers and leopards of warm forest.",
     "uses": ("fur",),
     "temp_annual": (14, 31), "temp_coldest": (0, None), "precip": (300, 3500),
     "elevation": (None, 3000), "slope_max": 0.4},
    {"id": "beaver", "name": "Beavers", "group": "wild_animals",
     "note": "Dam-builders of wooded streams in cool country.",
     "uses": ("fur",),
     "temp_annual": (-8, 15), "precip": (300, 1800), "canopy": (0.2, None),
     "elevation": (None, 2800), "slope_max": 0.12, "water": "needs"},
    {"id": "ibex", "name": "Ibex and wild goats", "group": "wild_animals",
     "note": "Climbers of steep, open, high mountain ground.",
     "uses": ("game",),
     "temp_annual": (-10, 16), "precip": (150, 1500), "canopy": (None, 0.35),
     "elevation": (1500, None), "slope_min": 0.12},
    {"id": "crocodile", "name": "Crocodiles", "group": "wild_animals",
     "note": "Hunters of warm rivers, lakes, swamps and estuaries.",
     "uses": ("leather",),
     "temp_annual": (21, 32), "temp_coldest": (14, None), "elevation": (None, 1000),
     "slope_max": 0.08, "water": "needs"},
    # ----------------------------------------------------------- wild plants
    {"id": "oak", "name": "Oak", "group": "wild_plants",
     "note": "Broadleaf of the temperate forest, from mild coasts to cold interiors.",
     "uses": ("timber", "lumber", "tannin", "charcoal"),
     "temp_annual": (5, 19), "temp_coldest": (-18, 10), "precip": (450, 1700),
     "elevation": (None, 2200), "slope_max": 0.4},
    {"id": "pine", "name": "Pine and fir", "group": "wild_plants",
     "note": "Conifers of cold forest, mountain slopes and poor, sandy ground.",
     "uses": ("timber", "lumber", "resin", "pitch"),
     "temp_annual": (-8, 15), "precip": (300, 1800), "elevation": (None, 3600),
     "slope_max": 0.6},
    {"id": "birch", "name": "Birch", "group": "wild_plants",
     "note": "Pioneer tree of the cold north and the mountain treeline.",
     "uses": ("timber", "bark"),
     "temp_annual": (-10, 9), "temp_warmest": (10, 24), "precip": (300, 1500),
     "slope_max": 0.5},
    {"id": "palm", "name": "Palms", "group": "wild_plants",
     "note": "Frost-free warm coasts, forests and oases.",
     "uses": ("oil", "fibre", "timber", "palm wine"),
     "temp_annual": (19, 32), "temp_coldest": (6, None), "precip": (600, 4500),
     "elevation": (None, 1500), "slope_max": 0.3},
    {"id": "bamboo", "name": "Bamboo", "group": "wild_plants",
     "note": "Fast giant grass of warm, very wet hills and forest.",
     "uses": ("timber", "fibre", "paper"),
     "temp_annual": (12, 29), "temp_coldest": (-4, None), "precip": (1100, 4500),
     "elevation": (None, 3000), "slope_max": 0.5},
    {"id": "cactus", "name": "Cacti and succulents", "group": "wild_plants",
     "note": "Water-hoarders of hot and warm deserts.",
     "uses": ("food", "dye"),
     "temp_annual": (12, 32), "temp_coldest": (-4, None), "precip": (None, 450),
     "elevation": (None, 3000), "slope_max": 0.5},
    {"id": "mangrove", "name": "Mangroves", "group": "wild_plants",
     "note": "Salt-tolerant forest of warm tidal shores and deltas.",
     "uses": ("timber", "charcoal", "tannin"),
     "temp_annual": (21, 32), "temp_coldest": (16, None), "precip": (700, 5000),
     "elevation": (None, 25), "slope_max": 0.05, "coast": True},
    # ------------------------------------------------------------------- sea
    {"id": "pearl_oyster", "name": "Pearl oysters", "group": "sea",
     "note": "Warm, shallow lagoons and reef flats. The world saves no water clarity, so depth and warmth stand in.",
     "uses": ("pearls", "shell", "mother-of-pearl"),
     "depth": (None, 40), "sst": (24, 31), "sst_coldest": (20, None), "ice_max": 0.0},
    {"id": "murex", "name": "Murex (purple dye)", "group": "sea",
     "note": "Sea snail of warm-temperate rocky shallows; thousands of shells make a gram of royal purple.",
     "uses": ("dye", "shell"),
     "depth": (None, 60), "sst": (14, 27), "sst_coldest": (8, None), "ice_max": 0.0},
    {"id": "coral", "name": "Coral", "group": "sea",
     "note": "Reef-building coral of warm, clear, shallow water; muddy river water smothers it.",
     "uses": ("coral", "shell"),
     "depth": (None, 60), "sst": (23, 31), "sst_coldest": (18, None),
     "productivity": (None, 0.4), "ice_max": 0.0},
    {"id": "cod", "name": "Cod and cold-water fish", "group": "sea",
     "note": "Cold, rich shelf seas. No fish stock is saved; the Fisheries index (shelves, upwelling, river plumes) stands in.",
     "uses": ("fish", "oil"),
     "depth": (None, 600), "sst": (-1, 12), "productivity": (0.3, None), "ice_max": 0.5},
    {"id": "whale", "name": "Whales", "group": "sea",
     "note": "Feeding grounds: cold, rich water off the shelf edge, upwelling coasts and the ice edge. Whales cross every ocean to reach them.",
     "uses": ("oil", "whalebone", "meat"),
     "depth": (150, None), "sst": (-2, 16), "productivity": (0.2, None), "ice_max": 0.7},
)

from .species_catalog import ADDITIONAL_SPECIES, MAP_WILDLIFE

SPECIES += ADDITIONAL_SPECIES
SPECIES_BY_ID = {row["id"]: row for row in SPECIES}
MAP_SPECIES = (*SPECIES, *MAP_WILDLIFE)
MAP_SPECIES_BY_ID = {row["id"]: row for row in MAP_SPECIES}
DEFAULT_SPECIES = "cattle"
#: Fields the envelopes read from world_data.npz.
REQUIRED_FIELDS = (
    "elevation", "land", "temp_annual", "temp_warmest", "temp_coldest",
    "precip_annual", "canopy", "soil_fertility", "soil_drainage",
    "is_river", "lake", "biome_id",
)
#: Read when present: the sea fields (without ``ice_fraction`` the sea
#: species have no range), and which rivers and lakes are reliable water
#: (decision_maps.RELIABLE_WATER_FIELDS; without a river's driest-season
#: flow only fresh lakes are), and which oases, springs and flooding rivers
#: water fields (decision_maps.IRRIGATION_FIELDS).
OPTIONAL_FIELDS = ("ice_fraction", "sst_anomaly", "current_v", "discharge_mean_m3s",
                   "discharge_min_m3s", "channel_regime_id", "lake_regime_id",
                   "aridity", "depth_to_water_m", "aquifer_thickness_m", "salt_pan",
                   "discharge_peak_m3s", "bio_realm", *SIGNATURE_GROUND_FIELDS)
#: Groups whose members only walk (or drop their seed nearby) across the
#: land, and so keep to the realms of wild life they could reach. People
#: carried the crops, livestock, garden herbs and their pests.
WILD_WALKER_GROUPS = frozenset({"wild_animals", "wild_plants", "toxic"})
#: Wild species that cross the sea on their own: by air (birds, wind-borne
#: seed, berries in a bird's crop) or by sea (floating seed, swimming).
DISPERSAL = {"birch": "air", "berries": "air", "palm": "sea", "mangrove": "sea",
             "crocodile": "sea"}
#: How long ago a species' lineage spread, in millions of years: realms parted
#: before then hold none of it. Mammal families mostly radiated within the
#: last 30 Myr; tree genera are older; the flightless ostrich's kin are
#: Gondwanan, spread before the southern continents parted.
LINEAGE_MYR = {"wild_animals": 30.0, "wild_plants": 60.0, "toxic": 40.0}
LINEAGE_OVERRIDES = {"ostrich": 100.0, "pine": 120.0, "cactus": 30.0}
#: Suitability at or above this is "thrives" in the reported shares.
THRIVES = 0.5
#: ...and at or above this, "can live".
LIVES = 0.15
#: How far from reliable water (decision_maps.reliable_water) still counts
#: as beside it, fully and in part. In kilometres, not cells: on a coarse
#: grid one cell is over 100 km wide, and reach counted in cells made a paddy
#: or a date palm of half the land (a lattice of river corridors on every
#: Sketch world).
WATER_REACH_KM = (35.0, 70.0)

# Edge softness per factor: how far past a bound a range fades to nothing.
_SOFT = {"temp_annual": 3.0, "temp_warmest": 3.0, "temp_coldest": 3.0,
         "elevation": 350.0, "canopy": 0.15, "sst": 2.0, "sst_coldest": 2.0,
         "productivity": 0.08}


def saved_fields(data: Any) -> Dict[str, np.ndarray]:
    """The arrays the envelopes read from a loaded world_data.npz: every
    required field, and the sea fields the world has."""
    files = set(getattr(data, "files", None) or data.keys())
    names = list(REQUIRED_FIELDS) + [name for name in OPTIONAL_FIELDS if name in files]
    return {name: np.asarray(data[name]) for name in names}


def is_sea_species(species: Mapping[str, Any]) -> bool:
    return species.get("domain") == "sea" or species.get("group") in SEA_GROUPS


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


def _depth_band(depth: np.ndarray, low: Optional[float], high: Optional[float]) -> np.ndarray:
    """Depth fades proportionally too: 20 m matters on a reef, not off the shelf."""
    result = np.ones(depth.shape, dtype=np.float32)
    if low is not None:
        soft = max(20.0, 0.3 * low)
        result = np.minimum(result, np.clip((depth - (low - soft)) / soft, 0.0, 1.0))
    if high is not None:
        soft = max(20.0, 0.3 * high)
        result = np.minimum(result, np.clip(((high + soft) - depth) / soft, 0.0, 1.0))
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
    """The saved fields every envelope reads, derived once per world.

    On a continent's or a region's frame (``plane``, measurements.plane_of)
    the same rules read the frame's fine fields: slope between ground a
    world cell apart, judged against the world's own rugged ground, water
    and coast by distance on the frame's plane. What is the world's alone
    comes from ``world``, the world's own Habitat: the realms a species is
    native to, and the sea's warmth, ice and productivity (resampled).
    """

    def __init__(self, fields: Mapping[str, Any], *, radius_km: float = DEFAULT_RADIUS_KM,
                 realms: Optional[Mapping[str, Any]] = None, plane=None,
                 world: Optional["Habitat"] = None):
        # A flat world's own sheet (world/planar_grid.py, ``plane`` True) is
        # its world: no other habitat stands behind it.
        if plane is not None and world is None and not getattr(plane, "plane", False):
            raise ValueError("a habitat on a frame reads the world's own habitat")
        self.plane = plane
        self._world = world
        if not math.isfinite(radius_km) or radius_km <= 0:
            raise ValueError("Habitat planet radius must be finite and positive")
        self.radius_km = float(radius_km)
        f = {name: np.asarray(fields[name]) for name in fields}
        self._fields = f
        self.shape = f["elevation"].shape
        self.land = np.asarray(f.get("land", f["elevation"] > 0), dtype=bool)
        self.elevation = np.asarray(f["elevation"], dtype=np.float32)
        self.temp_annual = np.asarray(f["temp_annual"], dtype=np.float32)
        self.temp_warmest = np.asarray(f["temp_warmest"], dtype=np.float32)
        self.temp_coldest = np.asarray(f["temp_coldest"], dtype=np.float32)
        self.precip = np.asarray(f["precip_annual"], dtype=np.float32)
        self.canopy = np.asarray(f.get("signature_base_canopy", f.get("canopy", np.zeros(self.shape))),
                                 dtype=np.float32)
        self.fertility = np.clip(np.asarray(
            f.get("soil_fertility", np.full(self.shape, 0.5)), dtype=np.float32), 0.0, 1.0)
        self.drainage_quality = np.clip(np.asarray(
            f.get("soil_drainage", np.full(self.shape, 0.5)), dtype=np.float32), 0.0, 1.0)
        rows, cols = self.shape
        if plane is None:
            # Physical gradient on the configured sphere. East-west is periodic;
            # latitude edges use one-sided derivatives, never polar wrapping.
            dy = math.pi * self.radius_km * 1000 / rows
            cell_m = 2 * math.pi * self.radius_km * 1000 / cols
            lat = np.deg2rad(90.0 - (np.arange(rows) + 0.5) * 180.0 / rows)
            dx = cell_m * np.cos(lat)[:, None]
            gx = (np.roll(self.elevation, -1, axis=1) - np.roll(self.elevation, 1, axis=1)) / 2
            gy = np.gradient(self.elevation, axis=0) if rows > 1 else np.zeros_like(self.elevation)
            self.slope = np.hypot(gx / dx, gy / dy).astype(np.float32)
        else:
            from .environment_maps import plane_relief_and_slope
            self.slope = plane_relief_and_slope(self.elevation, plane)[1].astype(np.float32)
        river = np.asarray(f.get("is_river", np.zeros(self.shape)), dtype=bool)
        lake = np.asarray(f.get("lake", np.zeros(self.shape)), dtype=bool)
        self.ocean = ~self.land & ~lake
        # Water a people can draw on all year, the water the Agricultural
        # calendar waters fields from (decision_maps.reliable_water): a
        # perennial river still carrying 10 m3/s in its driest season, or a
        # fresh lake. Not every channel: a stream that dwindles in the dry
        # season grows no paddy, nor does a salt lake. The river's own cell
        # always counts; its neighbours only when they lie within reach.
        from .decision_maps import RELIABLE_WATER_FIELDS, reliable_water
        wet = reliable_water({"is_river": river, "lake": lake,
                              **{name: f[name] for name in RELIABLE_WATER_FIELDS if name in f}})
        from .measurements import nearest_mask_distance_km, plane_distance_km
        if plane is None:
            distance = nearest_mask_distance_km(wet, self.radius_km, max_distance_km=WATER_REACH_KM[1])
        else:
            distance = plane_distance_km(wet, plane.cell_km)
        self.water = np.where(distance <= WATER_REACH_KM[0], 1.0,
                              np.where(distance <= WATER_REACH_KM[1], 0.4, 0.0)).astype(np.float32)
        if plane is None:
            self.coast = (self.land & _dilate(self.ocean, 1)).astype(np.float32)
        else:
            # The world's coast is the land a world cell from the sea.
            near_sea = plane_distance_km(self.ocean, plane.cell_km) <= plane.span * plane.cell_km
            self.coast = (self.land & near_sea).astype(np.float32)
        # Slope over a saved cell tens of kilometres wide is small whatever the
        # ground, and smaller on a coarser grid; so steepness is judged against
        # this world's own rugged ground (its 95th percentile of land slope).
        if world is not None:
            rugged = world.rugged
        else:
            rugged = float(np.percentile(self.slope[self.land], 95)) if self.land.any() else 0.0
        self.rugged = rugged
        self.ruggedness = (self.slope / max(rugged, 1e-5)).astype(np.float32)
        biome = np.asarray(f.get("signature_base_biome", f.get("biome_id", np.zeros(self.shape))), dtype=int)
        from .biomes import BIOME_INDEX
        self._biome = biome
        self.barren = self.land & np.isin(biome, [BIOME_INDEX["ice_cap"], BIOME_INDEX["salt_pan"],
                                                  BIOME_INDEX["lake"]])
        if "signature_base_biome" in f or "signature_base_canopy" in f:
            self.barren |= self.land & (biome == BIOME_INDEX["built_ground"])
        if plane is None:
            weights = np.cos(lat)[:, None] * np.ones((1, cols), dtype=np.float32)
        else:
            # Every cell of an equal-area frame is the same size.
            weights = np.ones(self.shape, dtype=np.float32)
        self.area = weights.astype(np.float32)
        self._sea: Optional[Dict[str, np.ndarray]] = None
        self._irrigation: Optional[np.ndarray] = None
        self._memo: Dict[str, np.ndarray] = {}
        # The realms of wild life (world/biogeography.py), when the world
        # saved them: a walker's range keeps to the realms it could reach.
        realm = f.get("bio_realm")
        if world is not None:
            realms = world.realms
        self.realms = (realms if realm is not None and realms and realms.get("realms")
                       and np.shape(realm) == self.shape else None)
        self.bio_realm = np.asarray(realm, dtype=np.int64) if self.realms else None

    def at_cells(self, rows: np.ndarray, cols: np.ndarray) -> "Habitat":
        """Read envelopes only at these cells, with the world's derived ground.

        Slopes, water reach, sea productivity and native-realm mass still use
        the whole world. Cropping raw fields would change those readings at
        the crop boundary; this view samples their finished values instead.
        It is short lived and shares the source habitat's lifetime.
        """
        return _SampledHabitat(self, rows, cols)

    def irrigation(self) -> np.ndarray:
        """The calendar's irrigation credit (decision_maps.irrigation_credit):
        1 within reach of a reliable river, fresh lake, oasis or spring, half
        by a flooding river, else 0."""
        if self._irrigation is None:
            from .decision_maps import IRRIGATION_FIELDS, irrigation_credit
            f = self._fields
            self._irrigation = irrigation_credit(
                {"land": self.land,
                 "is_river": f.get("is_river", np.zeros(self.shape, dtype=bool)),
                 "lake": f.get("lake", np.zeros(self.shape, dtype=bool)),
                 **{name: f[name] for name in IRRIGATION_FIELDS if name in f}},
                radius_km=self.radius_km, plane=self.plane)
        return self._irrigation

    def sea(self) -> Optional[Dict[str, np.ndarray]]:
        """Depth, current-bent surface temperature, coldest month, ice and
        the Fisheries productivity index; None when the world saved no sea
        ice (the one sea field the envelopes cannot do without)."""
        if self._sea is None and self._world is not None:
            # The sea's warmth, ice and productivity are the world's, read
            # where its seas meet the frame; the depth is the frame's own.
            world = self._world.sea()
            if world is None:
                return None
            from .field_source import resample_global
            read = resample_global({k: v for k, v in world.items() if k != "depth"},
                                   self.plane.frame)
            self._sea = {"depth": np.maximum(-self.elevation, 0.0).astype(np.float32),
                         **{k: np.nan_to_num(np.asarray(v, dtype=np.float32), nan=0.0)
                            for k, v in read.items()}}
        if self._sea is None:
            f = self._fields
            if "ice_fraction" not in f:
                return None
            from .marine import effective_sst, productivity_arrays

            def optional(name):
                return f.get(name)
            sst = effective_sst(self.temp_annual, self.land,
                                sst_anomaly=optional("sst_anomaly"),
                                current_v=optional("current_v"))
            productivity = productivity_arrays(
                elevation=self.elevation, land=self.land,
                temp_annual=self.temp_annual, temp_coldest=self.temp_coldest,
                ice_fraction=f["ice_fraction"], sst_anomaly=optional("sst_anomaly"),
                discharge_mean_m3s=optional("discharge_mean_m3s"),
                is_river=optional("is_river"), current_v=optional("current_v"))
            self._sea = {
                "depth": np.maximum(-self.elevation, 0.0).astype(np.float32),
                "sst": np.asarray(sst, dtype=np.float32),
                "sst_coldest": self.temp_coldest,
                "productivity": np.nan_to_num(productivity, nan=0.0).astype(np.float32),
                "ice": np.clip(np.asarray(f["ice_fraction"], dtype=np.float32), 0.0, 1.0),
            }
        return self._sea

    def suitability(self, species: Mapping[str, Any]) -> np.ndarray:
        """0..1 habitat suitability for one species: zero at sea for a land
        species, zero on land for a sea one."""
        key = str(species.get("id") or "")
        if key and key in self._memo:
            return self._memo[key]
        value = (self._sea_suitability(species) if is_sea_species(species)
                 else self._land_suitability(species))
        if key:
            self._memo[key] = value
        return value

    def native_realms(self, species: Mapping[str, Any], *, domestic: bool = False,
                      cradles: Optional[Sequence[Sequence[int]]] = None) -> Optional[List[int]]:
        """The realms a species is native to, or None when it is anywhere it
        can live: not a walker, or the world saved no realms. The first is
        the realm it is at home in, the one holding most of its habitat.

        ``domestic`` treats it as a domesticate a people kept: it spreads
        through the realms joined by land to its home and across narrow seas
        (domestication.SEA_CROSSING_KM), as farming does. With ``cradles``
        (the farming cradles' (row, column)), it was tamed beside every cradle
        whose realms joined by land hold ground it can live on, and spreads
        from each."""
        if self._world is not None:
            # Where a species is at home is decided on the whole world.
            return self._world.native_realms(species, domestic=domestic, cradles=cradles)
        if self.realms is None or (not domestic and (
                species.get("group") not in WILD_WALKER_GROUPS
                or species.get("dispersal") or DISPERSAL.get(str(species.get("id"))))):
            return None
        value = self.suitability(species)
        count = len(self.realms["realms"])
        held = self.land & (self.bio_realm >= 0) & (self.bio_realm < count)
        mass = np.bincount(self.bio_realm[held], weights=(value * self.area)[held], minlength=count)
        if not mass.any():
            return []
        home = int(np.argmax(mass))
        from .biogeography import land_groups, reachable
        if domestic:
            from .domestication import SEA_CROSSING_KM
            group = land_groups(self.realms)
            homes = [home]
            if cradles:
                lives = np.bincount(self.bio_realm[held], weights=(
                    (value >= LIVES) * self.area)[held], minlength=count) > 0
                at = [int(self.bio_realm[int(r), int(c)]) for r, c in cradles]
                homes = [k for k in dict.fromkeys(at) if 0 <= k < count
                         and any(lives[b] for b in range(count) if group[b] == group[k])]
                if not homes:
                    return []
                home = homes[0]
            gap = np.asarray([[np.inf if v is None else v for v in row]
                              for row in self.realms["gap_km"]], dtype=float)
            kept = {group[k] for k in homes}
            mine = [b for b in range(count) if group[b] in kept]
            near = {group[b] for b in range(count) if min(gap[a, b] for a in mine) <= SEA_CROSSING_KM}
            reach = [b for b in range(count) if group[b] in near or group[b] in kept]
        else:
            lineage = LINEAGE_OVERRIDES.get(str(species.get("id")),
                                            LINEAGE_MYR.get(str(species.get("group")), 30.0))
            reach = reachable(self.realms, home, lineage)
        return [home] + [b for b in reach if b != home]

    def native(self, species: Mapping[str, Any], *, domestic: bool = False,
               cradles: Optional[Sequence[Sequence[int]]] = None) -> np.ndarray:
        """Suitability where the species is native (see :meth:`native_realms`),
        zero in realms it never reached."""
        value = self.suitability(species)
        realms = self.native_realms(species, domestic=domestic, cradles=cradles)
        if realms is None or self.bio_realm is None:
            return value
        return np.where(np.isin(self.bio_realm, realms), value, 0.0).astype(np.float32)

    def _land_suitability(self, species: Mapping[str, Any]) -> np.ndarray:
        s = species
        value = _band(self.temp_annual, *_bounds(s, "temp_annual"), _SOFT["temp_annual"])
        for key in ("temp_warmest", "temp_coldest", "elevation", "canopy"):
            if key in s:
                value *= _band(getattr(self, key),
                               *_bounds(s, key), _SOFT[key])
        water = s.get("water")
        precipitation = self.precip
        if water == "irrigated":
            from .decision_maps import IRRIGATION_AVAILABILITY_MM_YEAR
            # The calendar waters fields only within the full reach of a
            # reliable river, fresh lake, oasis or spring, and half by a
            # flooding river. The marginal habitat fringe is not irrigation
            # access. This is potential availability; it creates no rainfall,
            # river flow, withdrawal or crop yield, and does not erase excess rain.
            credit = self.irrigation()
            precipitation = np.where(credit > 0.0, np.maximum(
                self.precip, credit * np.float32(IRRIGATION_AVAILABILITY_MM_YEAR)), self.precip)
        rain = _rain_band(precipitation, *_bounds(s, "precip")) if "precip" in s else None
        if water in ("needs", "watered"):
            beside = self.water
            if water == "watered":
                # An oasis or spring waters a palm grove as a river does.
                beside = np.maximum(beside, (self.irrigation() >= 1.0).astype(np.float32))
            value *= beside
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
            elif water == "wetland":
                from .biomes import BIOME_INDEX, WETLAND_CLASSES
                value *= np.isin(self._biome, [BIOME_INDEX[key] for key in WETLAND_CLASSES])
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
        if s.get("requires"):
            value = np.minimum(value, self.suitability(species_by_id(s["requires"])))
        value = np.where(self.land & ~self.barren, value, 0.0)
        return np.clip(value, 0.0, 1.0).astype(np.float32)

    def _sea_suitability(self, species: Mapping[str, Any]) -> np.ndarray:
        s = species
        sea = self.sea()
        if sea is None:
            return np.zeros(self.shape, dtype=np.float32)
        value = _depth_band(sea["depth"], *_bounds(s, "depth"))
        for key in ("sst", "sst_coldest", "productivity"):
            if key in s:
                value *= _band(sea[key], *_bounds(s, key), _SOFT[key])
        if "ice_max" in s:
            limit = float(s["ice_max"])
            value *= np.clip(1.0 - (sea["ice"] - limit) / 0.25, 0.0, 1.0)
        value = np.where(self.ocean, value, 0.0)
        return np.clip(value, 0.0, 1.0).astype(np.float32)

    def shares(self, suitability: np.ndarray, *, sea: bool = False) -> Dict[str, float]:
        """Shares of the world's land (or, for a sea species, its sea)."""
        home = self.ocean if sea else self.land
        total = float(self.area[home].sum()) or 1.0
        return {
            "thrives": float(self.area[home & (suitability >= THRIVES)].sum()) / total,
            "lives": float(self.area[home & (suitability >= LIVES)].sum()) / total,
        }


class _SampledHabitat(Habitat):
    """Pointwise suitability over a selection, without changing global rules."""

    def __init__(self, source: Habitat, rows: np.ndarray, cols: np.ndarray):
        self.__dict__.update(source.__dict__)
        self._source = source
        self._indices = (rows, cols)
        for name, value in source.__dict__.items():
            if isinstance(value, np.ndarray) and value.shape == source.shape:
                setattr(self, name, value[self._indices])
        self.shape = self.land.shape
        self._world = source
        self._memo = {}
        self._sea = None
        self._irrigation = None

    def irrigation(self):
        if self._irrigation is None:
            self._irrigation = self._source.irrigation()[self._indices]
        return self._irrigation

    def sea(self):
        if self._sea is None:
            sea = self._source.sea()
            if sea is not None:
                self._sea = {key: value[self._indices] for key, value in sea.items()}
        return self._sea


def _ruggedness_limit(slope: float) -> float:
    """An envelope's slope (as a gradient on fine ground: 0.05 flat paddy,
    0.3 terraced hills, 0.6 crags) on the ruggedness scale, where 1 is the
    world's 95th-percentile land slope."""
    return 0.2 + 2.7 * float(slope)


def _bounds(species: Mapping[str, Any], key: str):
    low, high = species.get(key, (None, None))
    return (None if low is None else float(low), None if high is None else float(high))


def species_by_id(species_id: str) -> Mapping[str, Any]:
    return SPECIES_BY_ID[str(species_id)]


def catalogue_rows(world_dir: str) -> tuple:
    """Map species that can be listed without loading any numerical fields."""
    authored, _mode = author_species.configuration(world_dir)
    builtins = MAP_SPECIES if os.path.isfile(os.path.join(world_dir, "world_data.npz")) else ()
    return (*builtins, *map(author_species.habitat_row, authored))


def species(species_id: Optional[str], *, world_dir=None, authored=None) -> Mapping[str, Any]:
    """Resolve a map species in the world that owns the selection."""
    key = str(species_id or DEFAULT_SPECIES)
    if key in MAP_SPECIES_BY_ID:
        return MAP_SPECIES_BY_ID[key]
    if authored is None:
        authored, _mode = author_species.configuration(world_dir)
    for row in authored:
        if row["id"] == key:
            return author_species.habitat_row(row)
    raise ValueError(Text("That species is unavailable in this world."))


def _range_study(habitat, world_dir):
    rows, ecosystem_mode = author_species.configuration(world_dir)
    return rows, author_species.Ranges(habitat, rows, ecosystem_mode, MAP_SPECIES_BY_ID, LIVES)


def _range_field(habitat, study, row, *, native=False):
    if row["id"] in study.rows:
        return study.field(row["id"])
    return habitat.native(row) if native else habitat.suitability(row)


def suitability_fields(fields: Mapping[str, Any], species_id: Optional[str], *, radius_km=DEFAULT_RADIUS_KM,
                       realms: Optional[Mapping[str, Any]] = None, plane=None,
                       world: Optional[Habitat] = None, world_dir=None) -> Dict[str, np.ndarray]:
    """The resolved habitat drawn by the map for one world-aware selection."""
    habitat = Habitat(fields, radius_km=radius_km, realms=realms, plane=plane, world=world)
    authored, study = _range_study(habitat, world_dir)
    selected = species(species_id, authored=authored)
    return {"species_suitability": _range_field(habitat, study, selected, native=True)}


def comparison_fields(fields: Mapping[str, Any], first_id: Optional[str], second_id: str,
                      *, radius_km=DEFAULT_RADIUS_KM, plane=None,
                      world: Optional[Habitat] = None, world_dir=None,
                      realms=None) -> Dict[str, np.ndarray]:
    """The resolved habitat of each selection, on comparable cells only."""
    habitat = Habitat(fields, radius_km=radius_km, plane=plane, world=world, realms=realms)
    authored, study = _range_study(habitat, world_dir)
    first, second = species(first_id, authored=authored), species(second_id, authored=authored)
    a, b = (_range_field(habitat, study, row) for row in (first, second))
    same = is_sea_species(first) == is_sea_species(second)
    home = habitat.ocean if is_sea_species(first) else habitat.land
    known = not is_sea_species(first) or habitat.sea() is not None
    valid = home if same and known else np.zeros(habitat.shape, dtype=bool)
    return {
        "species_difference": np.where(valid, a - b, np.nan).astype(np.float32),
        "species_overlap": np.where(valid, np.minimum(a, b), np.nan).astype(np.float32),
    }


# ------------------------------------------------------------ plain words

_SLOPE_WORDS = ((0.06, "Flat ground only"), (0.15, "Level or gently rolling ground"),
                (0.3, "Up to hill country"), (0.45, "Hills and terraces"),
                (None, "Steep, rocky ground as well"))


def needs(row: Mapping[str, Any]) -> List[Dict[str, Any]]:
    """The measured bounds of an envelope, for the key to print in the
    author's units: label, low, high (None when open) and a metric unit."""
    if is_sea_species(row):
        order = (("depth", "Water depth", "m"), ("sst", "Sea surface, year round", "°C"),
                 ("sst_coldest", "Coldest month", "°C"),
                 ("productivity", "Fisheries index", ""))
    else:
        order = (("temp_annual", "Yearly mean", "°C"), ("temp_coldest", "Coldest month", "°C"),
                 ("temp_warmest", "Warmest month", "°C"), ("precip", "Rain a year", "mm"),
                 ("elevation", "Altitude", "m"))
    rows = []
    for key, label, unit in order:
        if key not in row:
            continue
        low, high = _bounds(row, key)
        if key == "depth" and low is None:
            low = 0.0
        rows.append({"key": key, "label": label, "low": low, "high": high, "unit": unit})
    return rows


def habits(row: Mapping[str, Any]) -> List[str]:
    """What the envelope asks beyond the measured bounds, in words."""
    words: List[str] = []
    water = row.get("water")
    if water == "needs":
        words.append("Beside a reliable river or fresh lake")
    elif water == "watered":
        words.append("Beside a reliable river or fresh lake, or at an oasis or spring")
    elif water == "oasis":
        words.append("Rain, or a reliable river or fresh lake to draw on")
    elif water == "irrigated":
        words.append("Rain, or modeled irrigation within 35 km of a reliable river or fresh lake "
                     "or 8 km of an oasis or spring; half as much within 15 km of a river that floods "
                     "in its wet season")
        words.append("Irrigation supports dry ground; excess rain still limits suitability")
    elif water == "likes":
        words.append("Best near rivers and lakes")
    elif water == "wetland":
        words.append("Wetlands only")
    if row.get("coast"):
        words.append("On the shore only")
    low, high = _bounds(row, "canopy")
    if high is not None and high <= 0.5:
        words.append("Open country, little forest")
    elif low is not None and low >= 0.2:
        words.append("Needs woodland or forest cover")
    if "slope_min" in row:
        words.append("Steep mountain ground only")
    elif "slope_max" in row:
        slope = float(row["slope_max"])
        words.append(next(text for limit, text in _SLOPE_WORDS
                          if limit is None or slope <= limit))
    fertility = float(row.get("fertility", 0.0))
    if fertility >= 0.6:
        words.append("Rich soil matters a great deal")
    elif fertility >= 0.35:
        words.append("Better on good soil")
    elif not is_sea_species(row) and fertility <= 0.2:
        words.append("Makes do with poor soil")
    if row.get("drainage"):
        words.append("Well-drained soil")
    if row.get("requires"):
        words.append("Only where " + species_by_id(row["requires"])["name"].lower() + " grows")
    if "ice_max" in row:
        limit = float(row["ice_max"])
        words.append("Ice-free water" if limit <= 0.05 else "Tolerates some sea ice")
    way = row.get("dispersal") or DISPERSAL.get(str(row.get("id")))
    if way:
        words.append("Crosses the sea on its own, " + ("on the wind or with birds" if way == "air"
                                                       else "floating or swimming"))
    elif row.get("group") in WILD_WALKER_GROUPS:
        words.append("Cannot cross the open sea: native only to the realms of wild life it reached")
    return words


def key_rows() -> Dict[str, Any]:
    """What each colour on a species map means, sampled from the painter,
    for a land species and for a sea one.

    Suitability is painted from YlGn over the plain map, blended in from
    0.03 to full at the can-live threshold (world/upsample.py), so a low value is a faint tint
    of the ground (or the sea) rather than the colormap's own pale cream.
    The stops are that blend over the natural style's median lowland, and
    over its shelf sea, so the key shows what the eye sees on the map."""
    from matplotlib import colormaps
    ramp = colormaps["YlGn"]
    land, sea = "#918f85", "#21515f"
    grounds = {"land": np.array([145.0, 144.0, 133.0]), "sea": np.array([84.0, 132.0, 146.0])}

    def colour(value: float, ground: np.ndarray) -> str:
        alpha = float(np.clip((value - 0.03) / (LIVES - 0.03), 0.0, 1.0))
        rgb = ground * (1.0 - alpha) + np.asarray(ramp(float(value))[:3]) * 255.0 * alpha
        return "#%02x%02x%02x" % tuple(int(round(channel)) for channel in rgb)

    context = {
        "land": [
            {"color": land, "label": "Plain relief, no green: land it cannot live on "
             "(too cold, hot, dry, wet, high or steep; ice caps and salt flats)"},
            {"color": sea, "label": "Blue: the sea, darker where deeper; not mapped for a land species"},
        ],
        "sea": [
            {"color": sea, "label": "Plain blue, no green: sea it cannot live in "
             "(too deep, cold, warm, icy or poor); paler blue is shallow water"},
            {"color": land, "label": "Plain relief: land; not mapped for a sea species"},
        ],
    }
    result: Dict[str, Any] = {}
    for domain, ground in grounds.items():
        result[domain] = {
            "stops": [
                {"value": 0.0, "label": "Cannot live", "color": colour(0.0, ground)},
                {"value": LIVES, "label": "Marginal", "color": colour(LIVES, ground)},
                {"value": THRIVES, "label": "Thrives", "color": colour(THRIVES, ground)},
                {"value": 1.0, "label": "Ideal", "color": colour(1.0, ground)},
            ],
            "gradient": [colour(value, ground) for value in (0.0, 0.25, 0.5, 0.75, 1.0)],
            "context": context[domain],
        }
    return result


# ----------------------------------------------------------- the picker

@lru_cache(maxsize=8)
def _world_summary(data_path: str, mtime_ns: tuple, schema: int, radius_km: float,
                   rules_stamp: tuple) -> tuple:
    del mtime_ns, schema, rules_stamp  # cache keys only
    from .biogeography import read_table
    with np.load(data_path, allow_pickle=False) as data:
        missing = [name for name in REQUIRED_FIELDS if name not in data.files]
        if missing:
            return ()
        habitat = Habitat(saved_fields(data), radius_km=radius_km,
                          realms=read_table(os.path.dirname(data_path)))
    authored, study = _range_study(habitat, os.path.dirname(data_path))
    names = [row.get("name") for row in (habitat.realms or {}).get("realms") or []]
    rows = []
    for row in (*MAP_SPECIES, *map(author_species.habitat_row, authored)):
        sea = is_sea_species(row)
        range_values = _range_field(habitat, study, row, native=True)
        shares = habitat.shares(range_values, sea=sea)
        native = habitat.native_realms(row)
        potential = None
        if row["id"] in study.rows and not shares["lives"]:
            potential = bool(np.any(habitat.suitability(row) >= LIVES))
        rows.append((row["id"], round(shares["thrives"], 4), round(shares["lives"], 4),
                     None if native is None else tuple(names[k] for k in native), potential))
        habitat._memo.clear()
    return tuple(rows)


def world_summary(world_dir: str) -> Dict[str, Dict[str, float]]:
    """Per species, the share of land (sea, for a sea species) where it
    thrives and where it can live. Empty when the world has no saved climate
    to read."""
    path = os.path.join(world_dir, "world_data.npz")
    try:
        from .freshness import stat_stamp
        stamp = stat_stamp(path)
        if len(stamp) == 1:
            return {}
    except OSError:
        return {}
    return {key: {"thrives": thrives, "lives": lives, "native_realms": native,
                  **({"potential_lives": potential} if potential is not None else {})}
            for key, thrives, lives, native, potential in _world_summary(
                path, stamp, SCHEMA_VERSION, saved_radius_km(world_dir),
                stat_stamp(os.path.join(world_dir, "world_config.json")))}


def species_parameter(world_dir: str) -> Optional[Dict[str, Any]]:
    """The map's species picker, grouped, each with its note, its needs and
    its shares of this world's land (or sea); None when the world cannot be
    read."""
    from .freshness import stat_stamp

    summary = world_summary(world_dir)
    if not summary:
        return None
    options: List[Dict[str, Any]] = []
    counts: Dict[str, int] = {}
    authored, ecosystem_mode = author_species.configuration(world_dir)
    links = author_species.requirement_groups(authored)
    names_by_id = {row["id"]: row["name"] for row in (*MAP_SPECIES, *authored)}
    relationships = author_species.relationship_notes(authored, names_by_id)
    for row in (*MAP_SPECIES, *map(author_species.habitat_row, authored)):
        shares = summary.get(row["id"], {"thrives": 0.0, "lives": 0.0})
        sea = is_sea_species(row)
        unit = "% of sea" if sea else "% of land"
        counts[row["group"]] = counts.get(row["group"], 0) + 1
        native = shares.get("native_realms")
        found: List[Any] = [*habits(row), *relationships.get(row["id"], ())]
        if shares.get("potential_lives") is False:
            found.append(Text("No ground meets this species’ habitat requirements."))
        elif shares.get("potential_lives") is True:
            partners = sorted({target for group in links[row["id"]] for target in group})
            if partners:
                found.append(Text("No suitable range under these relationships: {names}.",
                                  names=", ".join(names_by_id[target] for target in partners)))
            else:
                found.append(Text("No suitable range. Add a host or spreader for this species."))
        if native:
            # The realms' names are the world's own; the sentence round
            # them is said in the reader's language (world/ui_text.py).
            more = len(native) - 3
            names = ", ".join(native[:3])
            found.append(Text("Native here to the {realms} and {count} more", realms=names, count=more)
                         if more > 0 else Text("Native here to the {realms}", realms=names))
        options.append(sidecars({
            "key": row["id"], "label": row["name"],
            "group": GROUP_LABELS[row["group"]],
            "group_key": row["group"],
            "domain": "sea" if sea else "land",
            "note": row["note"],
            "author": row["id"] in links,
            **({"broad_range": True} if row["id"] in links and not sea and shares["lives"] > 0.6 else {}),
            "uses": list(row.get("uses") or ()),
            "needs": needs(row),
            "habits": found,
            "metrics": [
                {"label": "Thrives on", "value": round(100 * shares["thrives"], 1),
                 "unit": unit},
                {"label": "Can live on", "value": round(100 * shares["lives"], 1),
                 "unit": unit},
            ],
            **({"native_realms": list(native)} if native is not None else {}),
        }))
    return {
        "key": "species", "label": "Species", "default": DEFAULT_SPECIES,
        "note": "Where it would thrive from this world's climate, soil, relief and water; "
                "whether anyone brought it here is yours to decide. Wild animals and plants "
                "that cannot cross the sea are shown only in the realms of wild life they reached.",
        # The map's key draws a browser for this picker: a search over names
        # and uses, the groups as filters, and a key for the colours.
        "browse": True,
        "ecosystem_mode": ecosystem_mode,
        "rules_revision": "-".join(map(str, stat_stamp(os.path.join(world_dir, "world_config.json")))),
        "groups": [{"key": key, "label": label, "count": counts.get(key, 0)}
                   for key, label in MAP_GROUPS if counts.get(key, 0)],
        "legend": key_rows(),
        "options": options,
    }


@lru_cache(maxsize=4)
def _hover_envelopes(path: str, stamp: tuple, first: str, second: str,
                     radius_km: float, rules_stamp: tuple):
    del stamp, rules_stamp
    from .biogeography import read_table
    with np.load(path, allow_pickle=False) as data:
        habitat = Habitat(saved_fields(data), radius_km=radius_km,
                          realms=read_table(os.path.dirname(path)))
    authored, study = _range_study(habitat, os.path.dirname(path))
    a = species(first, authored=authored)
    b = species(second, authored=authored) if second != "none" else None
    realms = habitat.native_realms(a)
    absent = None
    if realms is not None:
        # Where it could live but never arrived: the realm's name, by cell.
        names = [row.get("name") for row in habitat.realms["realms"]]
        absent = (habitat.bio_realm, names, frozenset(realms))
    return (habitat.land, habitat.ocean, _range_field(habitat, study, a),
            _range_field(habitat, study, b) if b else None, habitat.sea() is not None, absent)


def envelope_reading(world_dir: str, latitude: float, longitude: float,
                     first_id: Optional[str], second_id: str = "none",
                     variant: str = "suitability", *, translate: bool = True) -> Dict[str, Any]:
    """Native-cell readings keyed by source stamp and both selections."""
    from .freshness import stat_stamp
    authored, _mode = author_species.configuration(world_dir)
    first = species(first_id, authored=authored)
    second = species(second_id, authored=authored) if second_id != "none" else None
    if variant not in {"suitability", "difference", "overlap"}:
        raise ValueError("Unknown species comparison property")
    path = os.path.join(world_dir, "world_data.npz")
    land, ocean, a, b, sea_known, absent = _hover_envelopes(
        path, stat_stamp(path), first["id"], second_id, saved_radius_km(world_dir),
        stat_stamp(os.path.join(world_dir, "world_config.json")))
    h, w = land.shape
    row = min(h - 1, max(0, int((90 - max(-90, min(90, latitude))) / 180 * h)))
    col = min(w - 1, int(((longitude + 180) % 360) / 360 * w))
    home = bool((ocean if is_sea_species(first) else land)[row, col])
    compared = variant != "suitability"
    # The hover line is said in the reader's language (world/ui_text.py),
    # a species' name with it; a realm's name passes through as it is.
    if compared and second is None:
        line = Text("Choose a second species to compare habitat envelopes")
    elif compared and is_sea_species(first) != is_sea_species(second):
        line = Text("Land and sea habitat envelopes are incomparable; no shared domain")
    elif is_sea_species(first) and not sea_known:
        line = Text("Marine habitat data unavailable; missing sea ice field is not zero suitability")
    elif not home:
        line = Text("Outside the selected habitat domain (including unmapped lake surfaces); plain geography")
    else:
        av = float(a[row, col])
        parts = [Text("{name}: {value} habitat suitability", name=Text(first["name"]), value=Figure(av, ".2f"))]
        if (not compared and absent is not None and av >= LIVES
                and int(absent[0][row, col]) not in absent[2] and int(absent[0][row, col]) >= 0):
            realm = absent[1][int(absent[0][row, col])]
            parts = [Text("{name}: {value} habitat suitability, but it never reached the {realm}: native range 0.00",
                          name=Text(first["name"]), value=Figure(av, ".2f"), realm=realm)]
        if compared:
            bv = float(b[row, col])
            value = av - bv if variant == "difference" else min(av, bv)
            label = Text("first − second") if variant == "difference" else Text("shared minimum")
            parts += [Text("{name}: {value}", name=Text(second["name"]), value=Figure(bv, ".2f")),
                      Text("{label}: {value}", label=label, value=signed_figure(value, 2))]
        parts.append(Text("habitat envelope, not observed occurrence"))
        line = Joined(parts, " · ")
    result = {"species": {"line": line}, "cell": {"row": row, "col": col}}
    return sidecars(result) if translate else result
