"""Market goods potential and route-based cost estimates, not a solved economy.

Raw availability adds settlement tier weights (3, 2, 1) for each qualifying
habitat, worked deposit or summary-description good. Crafts assume knowledge
and labour; the resulting supply index is not output tonnage. Every realm seat
has a market, including town seats. Other towns bring their goods to the market
they reach most cheaply along recorded roads, sea lanes and railways, their own
realm's first; a town no recorded route brings within ``REACH_KM`` of any market
joins its realm's nearest by straight line, and says so (``collection_paths``).
What the sea gives (``sea_catch``) is landed on the coast: a coastal town that
trades at an inland market lands its catch at the coastal market it reaches
most cheaply by recorded route, its own realm's first (``landing_paths``), and
an inland market only ever buys sea goods, never collects them. A catch no
coastal market is within reach to land is landed at the town itself and
carried inland (``carried_inland``): its own market, and any other within
reach of the town, buys it along its own road there. Only a catch whose town
no market reaches by recorded route is traded nowhere (``unlanded_catch``).
Either way its town keeps its specialty, and every output says where the
catch goes in the same words (``catch_note``).

Every good is priced along the same routes: a market's own towns' goods by the
way from its seat to the nearest town that makes them (only the seat's own are
free of carriage), another market's by the seat's own route straight to the
nearest town of that market that makes it, a craft by its dearest input (from
another market, along the seat's own routes to that market's workings that
supply it), and bronze where copper and tin workings meet within
``BRONZE_REACH_KM`` of one another (from another market, along the seat's own
route to the working it is cast at). Bidirectional edge costs are path kilometres times an explicit factor
(road/rail 1, sea 0.5). Physical path length is kept separately. No cargo,
demand, capacity, tariffs, border restrictions or actual shipments are
inferred. Legacy worlds without a transport source retain an explicitly
unverified straight-line distance proxy throughout.

Specialty names and descriptions are creative proposals based on qualifying
goods. Author overrides add/remove goods and name specialties; dependent crafts
and prices are recalculated after each edit, without promoting the whole model
to author canon. Resources and writing prompts use the same effective market
outputs through world/economic_facts.py.
"""
from __future__ import annotations

import contextlib
import contextvars
import copy
import hashlib
import math
import marshal
import pickle
import re
import threading
import zlib
from collections import OrderedDict
from collections.abc import Mapping as _MappingBase
from functools import lru_cache, partial
from typing import Any, Callable, Dict, Iterable, List, Mapping, Optional, Tuple

from .planar_grid import current_sheet

#: 2: habitat-backed staples and dependent charcoal. 3: towns join markets by
#: recorded route, every good is priced from its nearest maker, and bronze
#: needs copper and tin workings within reach of each other, not their seats.
#: 4: another market's good is priced straight to the town that makes it
#: (``maker_paths``), furs need a freezing winter, and wood pulp a pulping
#: chemical as well as timber. 5: another market's crafts and bronze are
#: priced along the seat's own routes to the workings that make them, not by
#: way of that market's seat. 6: an inland market collects nothing from the
#: sea; a coastal town of one lands its catch at a coastal market
#: (``landing_paths``), where the inland market buys it. 7: an inland market
#: records the catch of its coastal towns that no coastal market is within
#: reach to land (``unlanded_catch``), so every output can say it is not
#: traded. 8: a town too cold to farm by its seasons
#: (civilization.settlement_too_cold) credits no crop. 9: nor a town too dry
#: to farm, with no river or lake within reach to water its fields
#: (civilization.settlement_too_dry). 10: the crops a town grows beside water
#: and its too-dry verdict read one reliable water (decision_maps.
#: reliable_water: a perennial river still carrying 10 m3/s in its driest
#: season, or a fresh lake), not a 50,000 km2 catchment. 11: a catch no
#: coastal market is within reach to land is landed at its town and carried
#: inland (``carried_inland``), bought along each market's own road to the
#: town; only a town no market reaches by recorded route keeps an unlanded
#: catch.
MARKET_RULES_VERSION = 11

#: The goods' groups, in the order the market editor's picker shows them.
CATEGORIES: Tuple[Tuple[str, str], ...] = (
    ("staples", "Staples"),
    ("drinks", "Drinks"),
    ("textiles", "Textiles"),
    ("spices", "Spices"),
    ("materials", "Materials"),
    ("metals", "Metals"),
    ("gems", "Gems"),
    ("sea", "Sea goods"),
    ("luxuries", "Luxuries"),
)
CATEGORY_LABELS = dict(CATEGORIES)

#: id -> (label, category, value: a relative price where it is made). Grain
#: is 1; a good's value is roughly what a cartload fetched at the gate where
#: it was made, against a cartload of grain. The broad goods worlds had before
#: (``spices``, ``bullion``, ``dyes``, ``flax``, ``shells``) stay, for the
#: summary-only reckoning and for authors who chose them.
LISTED_GOODS: Dict[str, tuple] = {
    # staples
    "grain": ("grain", "staples", 1.0),
    "rice": ("rice", "staples", 1.1),
    "fruit": ("fruit", "staples", 1.5),
    "dates": ("dates", "staples", 1.8),
    "dairy": ("cheese and preserved dairy", "staples", 1.6),
    "livestock": ("livestock", "staples", 2.0),
    "salt": ("salt", "staples", 2.2),
    "honey": ("honey", "staples", 2.6),
    "oil": ("olive oil", "staples", 3.2),
    # drinks
    "beer": ("ale and beer", "drinks", 1.8),
    "cider": ("cider", "drinks", 2.0),
    "rice_wine": ("rice wine", "drinks", 2.8),
    "mead": ("mead", "drinks", 3.0),
    "wine": ("wine", "drinks", 4.0),
    "spirits": ("spirits", "drinks", 4.5),
    "tea": ("tea", "drinks", 5.0),
    "coffee": ("coffee", "drinks", 5.5),
    "cacao": ("cacao", "drinks", 6.0),
    # textiles
    "wool": ("wool", "textiles", 2.0),
    "flax": ("flax", "textiles", 2.0),
    "hemp_rope": ("hemp and rope", "textiles", 2.2),
    "cotton": ("cotton", "textiles", 2.8),
    "linen": ("linen", "textiles", 3.2),
    "textiles": ("woven cloth", "textiles", 4.0),
    "dyed_cloth": ("dyed cloth", "textiles", 6.5),
    "silk": ("silk", "textiles", 9.0),
    # spices
    "herbs": ("herbs and simples", "spices", 3.0),
    "sugar": ("sugar", "spices", 4.5),
    "spices": ("spices", "spices", 7.0),
    "pepper": ("pepper", "spices", 7.0),
    "cinnamon": ("cinnamon", "spices", 7.5),
    "cardamom": ("cardamom", "spices", 7.5),
    "vanilla": ("vanilla", "spices", 8.0),
    "cloves": ("cloves", "spices", 8.5),
    "nutmeg": ("nutmeg and mace", "spices", 9.0),
    "saffron": ("saffron", "spices", 10.0),
    # materials
    "reeds": ("reeds and thatch", "materials", 0.8),
    "peat": ("cut peat for fuel", "materials", 0.9),
    "charcoal": ("charcoal", "materials", 1.4),
    "timber": ("timber", "materials", 1.5),
    "stone": ("building stone", "materials", 1.6),
    "resin": ("resin and pitch pine", "materials", 2.0),
    "coal": ("coal and coke", "materials", 2.0),
    "lumber": ("sawn lumber", "materials", 2.2),
    "hides": ("hides and leather", "materials", 2.2),
    "pitch": ("pitch and lamp oil", "materials", 2.6),
    "sulphur": ("sulphur", "materials", 3.0),
    "obsidian": ("obsidian", "materials", 3.0),
    "hardwoods": ("hardwoods", "materials", 3.5),
    "alum": ("alum", "materials", 4.0),
    "marble": ("marble", "materials", 4.0),
    "saltpetre": ("saltpetre", "materials", 4.5),
    "dyes": ("dyestuffs", "materials", 5.0),
    "rare_minerals": ("rare minerals and glass flux", "materials", 6.0),
    "phosphate": ("phosphate rock", "materials", 2.5),
    "potash": ("potash salts", "materials", 2.8),
    "limestone": ("limestone", "materials", 1.5),
    "mica": ("insulating mica", "materials", 4.0),
    "abrasives": ("mineral abrasives", "materials", 3.0),
    "lime": ("burnt lime", "materials", 2.5),
    "dressed_marble": ("dressed marble", "materials", 5.5),
    "cellulose": ("cellulose pulp", "materials", 2.5),
    "paper": ("paper", "materials", 4.0),
    # metals
    "lead": ("lead", "metals", 3.0),
    "zinc": ("zinc", "metals", 3.2),
    "iron": ("iron and worked tools", "metals", 3.5),
    "copper": ("copper", "metals", 3.8),
    "tin": ("tin", "metals", 5.0),
    "bronze": ("bronze", "metals", 5.5),
    "steel": ("steel", "metals", 6.5),
    "mercury": ("quicksilver", "metals", 7.0),
    "silver": ("silver", "metals", 9.0),
    "bullion": ("silver and gold", "metals", 9.0),
    "gold": ("gold", "metals", 12.0),
    # gems
    "garnet": ("garnets", "gems", 6.0),
    "amethyst": ("amethyst", "gems", 7.0),
    "amber": ("amber", "gems", 8.0),
    "turquoise": ("turquoise", "gems", 8.0),
    "opal": ("opals", "gems", 10.0),
    "jade": ("jade", "gems", 11.0),
    "emerald": ("emeralds", "gems", 14.0),
    "sapphire": ("sapphires", "gems", 14.0),
    "ruby": ("rubies", "gems", 15.0),
    "diamond": ("diamonds", "gems", 18.0),
    # sea goods
    "fish": ("salt fish", "sea", 1.2),
    "shells": ("shells and shell goods", "sea", 3.0),
    "whale_oil": ("whale oil", "sea", 4.0),
    "coral": ("red coral", "sea", 8.0),
    "purple_dye": ("murex purple", "sea", 11.0),
    "pearls": ("pearls", "sea", 12.0),
    # luxuries
    "horses": ("horses", "luxuries", 4.5),
    "tobacco": ("tobacco", "luxuries", 4.5),
    "furs": ("furs", "luxuries", 5.5),
    "incense": ("incense and gums", "luxuries", 6.5),
    "ivory": ("ivory", "luxuries", 10.0),
}

# The author's own goods (world/deposit_edits.py ``goods``) for the world at
# work: installed for one world's work like its tongues (world/names.py), so
# every reader of GOODS -- the markets, their prices, the trade flows, the
# price lists, the inn cards and the pages written from them -- carries
# them, and they never leak into another world read at the same time.
_OWN_GOODS: "contextvars.ContextVar[Optional[Tuple[Dict[str, tuple], Tuple[Dict[str, Any], ...]]]]" = \
    contextvars.ContextVar("cartovox_own_goods", default=None)


class _Goods(_MappingBase):
    """GOODS: the listed goods, then the author's own for the world at work."""

    def __init__(self, listed: Dict[str, tuple]):
        self._listed = listed

    def __getitem__(self, good: str) -> tuple:
        row = self._listed.get(good)
        if row is not None:
            return row
        own = _OWN_GOODS.get()
        if own is not None and good in own[0]:
            return own[0][good]
        raise KeyError(good)

    def __contains__(self, good: object) -> bool:
        if good in self._listed:
            return True
        own = _OWN_GOODS.get()
        return own is not None and good in own[0]

    def get(self, good: str, default: Any = None) -> Any:
        row = self._listed.get(good)
        if row is not None:
            return row
        own = _OWN_GOODS.get()
        return own[0].get(good, default) if own is not None else default

    def __iter__(self):
        yield from self._listed
        own = _OWN_GOODS.get()
        if own is not None:
            yield from own[0]

    def __len__(self) -> int:
        own = _OWN_GOODS.get()
        return len(self._listed) + (len(own[0]) if own is not None else 0)


#: id -> (label, category, value) of every good a market may carry.
GOODS: Mapping[str, tuple] = _Goods(LISTED_GOODS)


def own_goods() -> Tuple[Dict[str, Any], ...]:
    """The author's own goods installed for the world at work."""
    own = _OWN_GOODS.get()
    return own[1] if own is not None else ()


@contextlib.contextmanager
def installed_goods(rows: Optional[Iterable[Mapping[str, Any]]]):
    """Install the author's own goods (rows of world/deposit_edits.py
    ``goods``) for the work inside; none leaves GOODS as listed."""
    rows = tuple(dict(row) for row in rows or () if isinstance(row, Mapping) and row.get("id"))
    token = _OWN_GOODS.set(({str(row["id"]): (str(row["name"]), str(row["group"]), float(row["price"]))
                             for row in rows}, rows) if rows else None)
    try:
        yield
    finally:
        _OWN_GOODS.reset(token)


def world_goods(world_dir: Optional[str]):
    """:func:`installed_goods` for a world's folder (its deposit_edits.json)."""
    from .deposit_edits import own_goods as saved_goods
    return installed_goods(saved_goods(world_dir) if world_dir else ())


def unit_of(good: str) -> str:
    """The unit an author's own good is sold by, or "" (a cartload)."""
    return next((str(row.get("unit") or "") for row in own_goods() if row["id"] == good), "")

_BIOME = {
    "Temperate broadleaf forest": ("timber", "charcoal", "herbs"),
    "Temperate rainforest": ("timber", "resin"),
    "Temperate grassland": ("grain", "wool", "livestock"),
    "Tall-grass prairie": ("grain", "livestock"),
    "Short-grass prairie": ("wool", "hides", "livestock"),
    "Montane grassland": ("wool", "herbs", "livestock"),
    "Flooded grassland": ("livestock", "fish", "reeds"),
    "Mediterranean woodland": ("wine", "oil", "fruit"),
    "Tropical savanna": ("hides", "livestock", "grain"),
    "Tropical rainforest": ("hardwoods", "dyes", "spices"),
    "Monsoon forest": ("rice", "hardwoods", "spices"),
    "Boreal forest": ("furs", "resin", "timber"),
    "Cold steppe": ("horses", "wool", "hides"),
    "Subtropical desert": ("dates", "incense"),
    "Semi-arid scrub": ("livestock", "hides"),
    "Cold desert": ("wool",),
    "Tundra": ("furs",),
    "Polar desert": ("furs",),
    "Alpine zone": ("stone", "wool", "herbs"),
    "Marsh": ("reeds", "fish", "rice"),
    "Mangrove coast": ("fish", "dyes", "timber"),
    # Bog iron is the limonite that settles out of bog water, the iron
    # Scandinavia and Russia smelted for a thousand years.
    "Bog and fen": ("peat", "iron", "furs"),
    "Swamp forest": ("timber", "fish", "hides"),
    "Salt marsh": ("salt", "livestock", "fish"),
}
_WAY_OF_LIFE = {
    "river-valley irrigation": ("grain", "flax"),
    "rain-fed agrarian heartland": ("grain", "fruit", "livestock"),
    "maritime / archipelagic": ("fish", "salt", "shells"),
    "steppe margin / pastoral": ("horses", "wool", "hides", "dairy"),
    "highland basin": ("iron", "stone", "wool"),
    "monsoon delta": ("rice", "reeds", "dyes", "fish"),
    # Too cold for a crop (civilization.COLD_MARGIN): what the hunt and the
    # herds give.
    "cold margin / hunting and herding": ("furs", "hides"),
}
_ROCK = {
    "Hydrocarbon basin": ("pitch",), "Coal-bearing basin": ("coal",), "Iron province": ("iron",),
    "Banded iron formation": ("iron",), "Copper and base-metal belt": ("copper",),
    "Precious-metal province": ("bullion",), "Salt and evaporite basin": ("salt",),
    "Strategic-mineral province": ("rare_minerals",), "Geothermal province": ("sulphur",),
}
# The modern families are not here: a settlement's record names the early
# families' leader (world/resources.py ``early_primary_id``).
PROSPECT = 0.3             # the prospectivity at which a rock is worked
TIER_WEIGHT = (3, 2, 1)    # a capital, a regional centre and a town bring this much
SEA = 0.5                  # a sea passage between two ports counts half its length
REACH_KM = 5000.0          # beyond this a good is not known here at all
PRICE_WORDS = ((0.0, "cheap"), (600.0, "fair"), (1800.0, "dear"), (3200.0, "rare"))
MAX_LIST = 10
NOTES_LIMIT = 2000
FAMOUS_LIMIT = 200

# ---------------------------------------------------------------------------
# What the ground makes, read from the species ranges and the deposits
# ---------------------------------------------------------------------------

#: A species "grows" at a town from this suitability up (the species maps'
#: own "thrives" line).
GROWS = 0.5
#: Crops and hives beyond its staples a town gives itself to: the ones its
#: ground suits best. Three keeps a vineyard town a vineyard town.
CASH_CROPS = 3
#: Copper and tin workings within this of one another (half by sea) make bronze.
BRONZE_REACH_KM = 1500.0
#: A market weaves cloth when its towns bring this much fibre (a capital's
#: own flocks, or three towns').
CLOTH_FIBRE = 3
#: Goods a staple species gives wherever it grows, whatever else the town does.
_STAPLE_SPECIES = (
    ("wheat", "grain"), ("barley", "grain"), ("rye", "grain"), ("maize", "grain"),
    ("sorghum", "grain"), ("millet", "grain"), ("rice", "rice"),
    ("sheep", "wool"), ("alpaca", "wool"), ("yak", "wool"), ("llama", "wool"),
    ("oak", "timber"), ("pine", "timber"),
    ("birch", "timber"), ("bamboo", "timber"),
)
#: A crop the ground suits: (good, species, weight). The weight ranks a crop
#: against the town's other candidates -- a hive does well almost anywhere,
#: so it seldom outranks the vines.
_CROPS = (
    ("wine", "grape", 1.0), ("oil", "olive", 0.9), ("tea", "tea", 1.0), ("coffee", "coffee", 1.0),
    ("cacao", "cacao", 1.0), ("sugar", "sugarcane", 1.0), ("cotton", "cotton", 0.95),
    ("linen", "flax", 0.9), ("hemp_rope", "hemp", 0.7), ("dates", "date_palm", 0.9),
    ("tobacco", "tobacco", 0.85), ("dyes", "indigo", 0.9), ("saffron", "saffron", 1.0),
    ("cinnamon", "cinnamon", 1.0), ("pepper", "black_pepper", 1.0), ("cloves", "clove", 1.0),
    ("nutmeg", "nutmeg", 1.0), ("vanilla", "vanilla", 1.0), ("cardamom", "cardamom", 1.0),
    ("silk", "silkworm", 1.0), ("ivory", "elephant", 0.6), ("rice_wine", "rice", 0.75),
    ("honey", "honeybee", 0.5),
)
#: What a pastoral people will give itself to beyond its herds.
_PASTORAL_CROPS = frozenset({"honey", "mead", "beer", "spirits"})
_PASTORAL = "steppe margin / pastoral"
#: Sea creatures near a port and what its boats bring in.
_SEA_GOODS = (("pearl_oyster", ("pearls", "shells")), ("murex", ("purple_dye", "shells")),
              ("coral", ("coral",)), ("cod", ("fish",)), ("whale", ("whale_oil",)),
              ("squid", ("fish",)), ("cephalopod", ("fish",)),
              ("mollusk", ("fish", "shells")), ("crab", ("fish",)),
              ("salmon", ("fish",)), ("eel", ("fish",)), ("warm_water_fish", ("fish",)))
#: Summary-word goods the species ranges decide instead, once they can be read.
_SPECIES_DECIDE = frozenset({"wine", "oil", "spices", "dyes", "dates", "rice", "flax",
                           "grain", "fruit", "wool", "livestock", "dairy", "horses",
                           "hides", "furs", "timber", "resin", "charcoal"})
#: Species a town sows or keeps hives of, not hunts, herds or gathers: none
#: is credited to a town too cold or too dry to ripen a crop (civilization.
#: settlement_cannot_farm), however well it grows on other ground within
#: LAND_REACH_KM. That reach is a cell or two on a saved grid, and on the
#: tundra's edge it found barley, potatoes and hives a few tenths of a
#: degree warmer than the town, which its kind says cannot farm.
_FARMED_GROUPS = frozenset({"crops", "husbandry"})
#: The summary-word goods (biome, way of life) that are field crops.
_FIELD_GOODS = frozenset({"grain", "rice", "fruit", "wine", "oil", "flax", "dates"})


@lru_cache(maxsize=None)
def _farmed(species_id: str) -> bool:
    from .species_ranges import SPECIES_BY_ID
    row = SPECIES_BY_ID.get(species_id)
    return bool(row) and row.get("group") in _FARMED_GROUPS


def _cannot_farm(place: Mapping[str, Any], site: Mapping[str, Any]) -> bool:
    """A cold-margin town, or any site too cold or too dry to ripen a crop
    (a harbour, upland or dry plain keeps its own kind): the verdicts its
    kind was chosen on (civilization.settlement_cannot_farm), so a town the
    Agricultural calendar gives no growing window -- its only wet seasons
    under 10 °C, or its warm seasons dry with no river or lake within reach
    to water them -- credits no crop. A dry town that can water its fields
    keeps its paddy, its cotton and its dates."""
    from .civilization import settlement_cannot_farm
    # The summary's own value first: the species reading rounds the site's
    # warmest month to a tenth, which would carry 9.96 °C over the line.
    return settlement_cannot_farm(place, site.get("warmest"))


@lru_cache(maxsize=1)
def _staple_sources():
    """Reuse the species catalogue's declared uses for ordinary local goods."""
    from .species_ranges import SPECIES, is_sea_species
    pairs = list(_STAPLE_SPECIES)
    uses_to_goods = {"grain": "grain", "fruit": "fruit", "milk": "dairy", "wool": "wool",
                     "leather": "hides", "fur": "furs", "timber": "timber", "resin": "resin"}
    for species in SPECIES:
        if is_sea_species(species):
            continue
        for use, good in uses_to_goods.items():
            if use in species.get("uses", ()) and not (species["id"] == "rice" and good == "grain"):
                pairs.append((species["id"], good))
        if species["group"] == "livestock":
            pairs.append((species["id"], "livestock"))
        if species["id"] == "horse":
            pairs.append((species["id"], "horses"))
    return tuple(dict.fromkeys(pairs))
#: Rock-province goods the worked deposits decide instead. Pitch stays with
#: the rock province too: a worked oil field adds it, but a hydrocarbon basin
#: with no field in reach still sells the tar that seeps from it.
_DEPOSITS_DECIDE = frozenset({"iron", "copper", "bullion", "salt", "coal", "sulphur", "rare_minerals"})
#: A worked deposit whose good is not called by its mineral's id. Natural gas
#: is none: a burning spring is a wonder, not something carried to market.
DEPOSIT_GOODS = {"petroleum": "pitch", "natural_gas": None,
                 # The modern minerals had no use and no market before industry.
                 "uranium": None, "lithium": None, "rare_earths": None, "bauxite": None,
                 "geothermal": None,
                 # Nor the rest of a modern economy's (world/deposits.py rules 12):
                 # no town's market changes with them.
                 **{mineral: None for mineral in (
                     "nickel", "cobalt", "platinum", "chromium", "manganese", "tungsten",
                     "molybdenum", "titanium", "graphite", "helium", "fluorite", "gypsum",
                     "kaolin", "silica_sand")}}
_FIBRES = ("wool", "cotton", "linen", "flax", "silk")
_DYES = ("dyes", "purple_dye", "saffron")
#: What wood is cooked to cellulose pulp with: sulphur for a sulphite liquor,
#: burnt lime to carry it, or potash lye. Timber alone gives charcoal and
#: lumber; pulp, and paper from it, need one of these as well.
_PULPING = ("sulphur", "lime", "potash")
#: Furs come where the winter freezes: a pelt is thick and worth trading only
#: in snow country, the coldest month at or below 0 C (the line koppen.py
#: draws between temperate and snow climates). Wolves and great cats range
#: far warmer, and credited furs to nearly every town of a warm world.
FUR_COLDEST_C = 0.0

#: Goods a town is known for by name: drinks first, then luxuries of the
#: ground and sea, then the stones and metals of a worked deposit.
_SPECIALTY_RANK = {good: 0 for good in ("wine", "spirits", "mead", "cider", "beer", "rice_wine",
                                        "tea", "coffee", "cacao")}
_SPECIALTY_RANK.update({good: 1 for good in (
    "silk", "saffron", "cinnamon", "pepper", "cloves", "nutmeg", "vanilla", "cardamom",
    "purple_dye", "pearls", "coral", "tobacco", "ivory", "spices", "incense")})
_SPECIALTY_RANK.update({good: 2 for good in (
    "diamond", "ruby", "sapphire", "emerald", "jade", "opal", "turquoise", "amber",
    "amethyst", "garnet", "gold", "silver", "marble")})
#: Share of drinks named in the realm's own tongue (the rest after the town).
NATIVE_SHARE = 3
_HEATH_BIOMES = frozenset({"Tundra", "Boreal forest", "Alpine zone", "Bog and fen", "Cold steppe"})
_FOREST_BIOMES = frozenset({"Temperate broadleaf forest", "Temperate rainforest", "Swamp forest"})


def label(good: str) -> str:
    return GOODS[good][0] if good in GOODS else str(good)


def good_word(good: str) -> str:
    """:func:`label` as the interface says it: a listed good's name is a
    message (tools/localisation/messages.tsv), an author's own good keeps
    the name they gave it."""
    from .ui_text import Text
    return Text(LISTED_GOODS[good][0]) if good in LISTED_GOODS else label(good)


def _value(good: str) -> float:
    return float(GOODS.get(good, ("", "", 0.0))[2])


def _ground_goods(place: Mapping[str, Any]) -> List[str]:
    return list(_BIOME.get(str(place.get("biome") or ""), ())
                + _WAY_OF_LIFE.get(str(place.get("kind") or ""), ())
                + (("fish",) if place.get("port") else ()))


def _rock_goods(place: Mapping[str, Any]) -> List[str]:
    try:
        prospect = float(place.get("resource_prospectivity") or 0.0)
        rock = int(place.get("primary_resource_id") or 0)
    except (TypeError, ValueError):
        prospect, rock = 0.0, 0
    if prospect < PROSPECT:
        return []
    from .resources import RESOURCE_NAMES
    return list(_ROCK.get(RESOURCE_NAMES[rock] if 0 <= rock < len(RESOURCE_NAMES) else "", ()))


def coastal(place: Mapping[str, Any]) -> bool:
    """A market seat or town on the coast: a port, or within
    civilization.COASTAL_KM of the sea's edge (``lives_by_the_sea``)."""
    from .civilization import lives_by_the_sea
    return lives_by_the_sea(place)


def sea_catch(good: str, place: Mapping[str, Any], basis: Optional[Mapping[str, Any]] = None) -> bool:
    """Whether a settlement's good comes out of the sea: a sea good its boats
    bring in, or salt boiled from sea water. Only a town on the coast catches
    anything; fish of a river or marsh (``freshwater_habitat_proxy``) and salt
    dug from a deposit or a salt basin are the land's."""
    if not coastal(place):
        return False
    basis = basis or {}
    if good == "salt":
        return not basis.get("deposit") and "salt" not in _rock_goods(place)
    return GOODS.get(good, ("", ""))[1] == "sea" and basis.get("method") != "freshwater_habitat_proxy"


def _unique(goods: Iterable[str]) -> List[str]:
    out: List[str] = []
    for good in goods:
        if good not in out:
            out.append(good)
    return out


def made_at(place: Mapping[str, Any]) -> List[str]:
    """The goods one settlement's ground and people make, from its summary's
    words alone (the reckoning for a world whose saved data cannot be read)."""
    ground = _ground_goods(place)
    if _cannot_farm(place, _site(place, {})):
        ground = [good for good in ground if good not in _FIELD_GOODS]
    return _unique(ground + _rock_goods(place))


def _site(place: Mapping[str, Any], evidence: Mapping[str, Any]) -> Dict[str, Any]:
    """The site as the species reading saw it, or as the summary keeps it."""
    site = dict(evidence.get("site") or {})
    for key, field in (("temp", "temp_annual_c"), ("warmest", "temp_warmest_c"),
                       ("coldest", "temp_coldest_c"), ("precip", "precip_mm"),
                       ("elevation", "elevation_m")):
        if key not in site and place.get(field) is not None:
            try:
                site[key] = float(place[field])
            except (TypeError, ValueError):
                pass
    return site


def goods_at(place: Mapping[str, Any], evidence: Mapping[str, Any], *, species_known: bool = True,
             deposits_known: bool = True, sea_known: Optional[bool] = None) -> Tuple[List[str], Dict[str, Dict[str, Any]]]:
    """What one settlement makes from its ground, and why (for its specialty).

    ``evidence`` is one place of world/goods.py's reading: ``species`` and
    ``sea`` suitabilities, the ``site`` and the worked ``minerals``. Returns
    the goods in a steady order and, for the goods the ground decided, what
    decided them.
    """
    base = _ground_goods(place)
    sea_known = species_known if sea_known is None else sea_known
    if species_known:
        base = [good for good in base if good not in _SPECIES_DECIDE]
    if sea_known:
        # Marine habitat must support marine goods. Freshwater fish has no
        # species envelope here: retain only an explicit wetland/water proxy.
        freshwater = (place.get("biome") in {"Marsh", "Swamp forest"}
                      or place.get("kind") == "monsoon delta") and bool((evidence.get("site") or {}).get("water"))
        base = [good for good in base if good != "shells" and (good != "fish" or freshwater)]
    rock = _rock_goods(place)
    if deposits_known:
        base = [good for good in base if good not in _DEPOSITS_DECIDE]
        rock = [good for good in rock if good not in _DEPOSITS_DECIDE]
    site = _site(place, evidence)
    no_crop = _cannot_farm(place, site)
    if no_crop:
        base = [good for good in base if good not in _FIELD_GOODS]
    goods = base + rock
    why: Dict[str, Dict[str, Any]] = {}
    suit = {str(key): float(value) for key, value in (evidence.get("species") or {}).items()
            if not (no_crop and _farmed(str(key)))}
    grows = lambda species: suit.get(species, 0.0) >= GROWS  # noqa: E731

    if species_known:
        coldest = site.get("coldest")
        snow_winter = coldest is None or float(coldest) <= FUR_COLDEST_C
        for species, good in _staple_sources():
            if grows(species) and (good != "furs" or snow_winter):
                goods.append(good)
                why.setdefault(good, {"species": species, "suitability": round(suit[species], 3),
                                      "method": "habitat_potential"})
        # A pastoral people keeps no vineyards, so its hives and barley are its drink.
        wine_country = grows("grape") and str(place.get("kind") or "") != _PASTORAL
        temp = float(site.get("temp", 12.0))
        candidates: List[Tuple[float, str, Dict[str, Any]]] = []
        for good, species, weight in _CROPS:
            if grows(species):
                candidates.append((suit[species] * weight, good, {"species": species}))
        if not wine_country:
            # Ale, cider and mead are what cool country makes of its grain,
            # its orchards and its hives when the grape will not ripen.
            if grows("barley"):
                candidates.append((suit["barley"] * 0.85, "beer",
                                   {"species": "barley", "hops": grows("hops")}))
            else:
                other = max(("sorghum", "millet"), key=lambda key: (suit.get(key, 0.0), key))
                if grows(other):
                    candidates.append((suit[other] * 0.8, "beer", {"species": other}))
            if grows("apple"):
                candidates.append((suit["apple"] * 0.8, "cider", {"species": "apple"}))
            if grows("honeybee") and temp < 12.0:
                candidates.append((suit["honeybee"] * 0.6, "mead", {"species": "honeybee"}))
            if temp < 7.0 and (grows("rye") or grows("potato")):
                base_crop = "rye" if suit.get("rye", 0.0) >= suit.get("potato", 0.0) else "potato"
                candidates.append((suit[base_crop] * 0.7, "spirits", {"species": base_crop, "still": "grain"}))
        if str(place.get("kind") or "") == _PASTORAL:
            candidates = [row for row in candidates if row[1] in _PASTORAL_CROPS]
        chosen: List[str] = []
        for score, good, reason in sorted(candidates, key=lambda row: (-row[0], row[1])):
            if good in chosen or len(chosen) >= CASH_CROPS:
                continue
            chosen.append(good)
            why[good] = dict(reason, suitability=round(suit[reason["species"]], 3))
        for good in chosen:
            goods.append(good)
            # What a crop is made into where it is grown.
            if good == "sugar":
                goods.append("spirits")
                why.setdefault("spirits", {"species": "sugarcane", "still": "cane",
                                           "suitability": why["sugar"]["suitability"]})
            elif good == "mead":
                goods.append("honey")
            elif good == "cider":
                goods.append("fruit")
    if place.get("port") and sea_known:
        sea = {str(key): float(value) for key, value in (evidence.get("sea") or {}).items()}
        for species, made in _SEA_GOODS:
            if sea.get(species, 0.0) >= GROWS:
                for good in made:
                    goods.append(good)
                    why.setdefault(good, {"species": species, "sea": True,
                                          "suitability": round(sea[species], 3)})
    own = own_goods()
    for row in own:
        # The author's own goods, from the species they named: a land
        # species near the town, or a sea species off a port.
        for species in row.get("species") or ():
            if species_known and grows(species):
                goods.append(row["id"])
                why.setdefault(row["id"], {"species": species, "suitability": round(suit[species], 3),
                                           "method": "habitat_potential"})
            elif place.get("port") and sea_known and float((evidence.get("sea") or {}).get(species, 0.0)) >= GROWS:
                goods.append(row["id"])
                why.setdefault(row["id"], {"species": species, "sea": True,
                                           "suitability": round(float(evidence["sea"][species]), 3)})
    for record in evidence.get("minerals") or []:
        good = str(record.get("mineral") or "")
        good = DEPOSIT_GOODS.get(good, good) or ""
        if record.get("custom"):
            # An author's own kind sells as the good they chose, or as none
            # (world/deposit_edits.py).
            good = str(record.get("good") or "")
        # And as each good of the author's own its kind yields.
        yields = [good] + [row["id"] for row in own if record.get("mineral") in (row.get("deposits") or ())]
        for good in yields:
            if good not in GOODS:
                continue
            goods.append(good)
            held = why.get(good)
            if not held or _grade(record) > _grade(held.get("deposit") or {}):
                # A deposit hidden from the players lends its good, never its
                # name, to the market and the pages written from it.
                why[good] = {"deposit": {key: record.get(key) for key in (
                    "name", "grade", "size", "reason", "mineral_name")
                    if record.get(key) and not (key == "name" and record.get("secret"))}}
    for good in _unique(goods):
        reason = why.setdefault(good, {"method": "biome_or_settlement_proxy", "biome": place.get("biome"),
                                       "kind": place.get("kind"), "port": bool(place.get("port"))})
        if reason.get("species"):
            reason["method"] = "habitat_potential"
            witness = (evidence.get("sea_evidence" if reason.get("sea") else "species_evidence") or {}).get(reason["species"])
            if witness:
                reason["sample"] = dict(witness)
        if good == "fish" and reason.get("method") == "biome_or_settlement_proxy" and sea_known:
            reason["method"] = "freshwater_habitat_proxy"
    return _unique(goods), why


_GRADES = ("poor", "workable", "rich", "legendary")


def _grade(record: Mapping[str, Any]) -> int:
    grade = str(record.get("grade") or "")
    return _GRADES.index(grade) if grade in _GRADES else -1


# ---------------------------------------------------------------------------
# Specialties: what a town is known for, by name
# ---------------------------------------------------------------------------

def _pick(key: str, good: str, lines: Tuple[str, ...]) -> str:
    """One of several lines, steadily per town and good."""
    return lines[zlib.crc32(f"{key}:{good}:line".encode()) % len(lines)]


def _description(key: str, good: str, place: Mapping[str, Any], site: Mapping[str, Any],
                 reason: Mapping[str, Any]) -> Tuple[str, str, str]:
    """(noun, form, one line from the ground) for a town's specialty.

    ``form`` is how the name is put together from the town's name: ``town``
    ("Vaniath red"), ``of_town`` ("the saffron of Vaniath") or ``of_hills``
    ("the saffron of the Vaniath hills"). The line reads the site -- volcanic
    or limestone ground, height, warmth, rain, a harbour, a river -- and says
    what that ground does to the good.
    """
    from .goods import site_words
    words = site_words(site)
    temp = float(site.get("temp", 12.0))
    warmest = float(site.get("warmest", temp + 8.0))
    precip = float(site.get("precip", 800.0))
    biome = str(place.get("biome") or "")
    port, river = bool(place.get("port")), bool(site.get("water"))
    deposit = reason.get("deposit") or {}
    if good == "wine":
        colour = "red" if warmest >= 23.0 else "white"
        if words["volcanic"]:
            if colour == "red":
                return "black", "town", "a dark, mineral red from the volcanic slopes above the town"
            return "white", "town", "a smoky, mineral white from vines in the black volcanic soil"
        if words["limestone"]:
            return colour, "town", f"a pale, flinty {colour} from vines rooted in the limestone"
        if words["high"]:
            return colour, "town", f"a {colour} from terraced vineyards high above the town"
        if precip < 550.0 and warmest >= 25.0:
            return colour, "town", f"a heavy, sun-sweet {colour} from hot, dry hillsides"
        if warmest < 20.0:
            return "white", "town", "a thin, sharp white from vines at the very edge of ripening"
        if river:
            return colour, "town", f"a soft, easy {colour} from the vineyards along the river"
        return colour, "town", _pick(key, good, (
            f"a soft, fruity {colour} from the vineyards around the town",
            f"a {colour} laid down in the town's cellars for a year before it is sold"))
    if good == "beer":
        grain = str(reason.get("species") or "barley")
        if grain in ("sorghum", "millet"):
            return f"{grain} beer", "town", f"a sour, cloudy {grain} beer brewed for feast days"
        if temp < 6.0:
            return "black ale", "town", "a strong black ale, brewed dark against the long winters"
        if reason.get("hops"):
            return "pale ale", "town", "a bitter pale ale brewed with the valley's own hops"
        if river:
            return "brown ale", "town", "a sweet, malty brown ale brewed with the river's soft water"
        return "brown ale", "town", "a sweet, malty brown ale of barley country"
    if good == "cider":
        if temp < 7.0:
            return "cider", "town", "a hard, dry cider from orchards that know deep frosts"
        return "cider", "town", "a sharp, cloudy cider pressed from the orchards around the town"
    if good == "mead":
        if words["heath"] or biome in _HEATH_BIOMES:
            return "heather mead", "town", "a dark heather mead from hives set out on the moors"
        if biome in _FOREST_BIOMES:
            return "forest mead", "town", "a mead of lime-blossom and wild forest honey"
        return "mead", "town", "a golden mead from hives in the summer meadows"
    if good == "rice_wine":
        if words["high"]:
            return "rice wine", "town", "a cloudy rice wine brewed in the terraced hills"
        return "rice wine", "town", "a clear, dry rice wine from the paddies of the plain"
    if good == "spirits":
        still = reason.get("still")
        if still == "cane":
            if port:
                return "rum", "town", "a dark rum, aged in casks in the warehouses by the harbour"
            if words["high"]:
                return "cane spirit", "town", "a fiery white cane spirit from the hill mills"
            return "rum", "town", _pick(key, good, (
                "a dark cane spirit distilled from the molasses of the sugar mills",
                "a raw, sweet rum drunk young from the mill yards"))
        if still == "grain" and reason.get("species") == "potato":
            return "white spirit", "town", "a clear potato spirit, drunk ice-cold"
        if still == "grain":
            return "rye spirit", "town", "a fierce, clear spirit distilled from rye against the cold"
        return "brandy", "town", "a brandy distilled from the town's own wine"
    if good == "tea":
        if words["high"]:
            return "highland tea", "town", "a fragrant tea from misty hill gardens"
        return "black tea", "town", "a dark, strong tea from the lowland gardens"
    if good == "coffee":
        if words["volcanic"]:
            return "coffee", "town", "a bright coffee grown in the volcanic soil" + (" of the highlands" if words["high"] else "")
        if words["high"]:
            return "coffee", "town", "a sharp, fragrant coffee from the high groves above the town"
        return "coffee", "town", "a heavy, earthy coffee from shaded hillside groves"
    if good == "cacao":
        if river:
            return "cacao", "town", "bitter cacao beans from the shaded forests along the river"
        return "cacao", "town", "cacao beans fermented in banana leaves and dried in the town square"
    if good == "silk":
        if words["high"]:
            return "silk", "town", "raw silk reeled from cocoons in the hill villages"
        if port:
            return "silk", "town", "a light, lustrous silk woven for the ships that call at the harbour"
        return "silk", "town", _pick(key, good, (
            "a fine, lustrous silk spun from worms fed on the mulberry groves",
            "a heavy figured silk from the town's own looms"))
    if good == "saffron":
        return ("saffron", "of_hills" if words["high"] else "of_town",
                "crimson threads picked by hand from autumn crocus fields")
    if good in ("cinnamon", "pepper", "cloves", "nutmeg", "vanilla", "cardamom"):
        # The line says only what the site is: a coast for a port, hills where
        # the ground is high, no monsoon the climate was never asked about.
        return good, "town", {
            "cinnamon": "sweet bark peeled from laurels " + ("on the wet coast" if port else "in the wet forests"),
            "pepper": "black peppercorns from vines climbing the forest trees",
            "cloves": "dried flower buds with a sharp, numbing heat",
            "nutmeg": "nutmeg and mace from groves near the sea",
            "vanilla": "cured pods of a forest orchid, pollinated by hand",
            "cardamom": "green pods from the shade of the " + ("forested hills" if words["high"] else "forest"),
        }[good]
    if good == "tobacco":
        return "leaf", "town", "a dark, heavy tobacco cured in the barns of the " + ("hill farms" if words["high"] else "plain")
    if good == "pearls":
        return "pearls", "town", "pearls brought up by divers from the warm banks off the town"
    if good == "purple_dye":
        return ("purple", "town",
                "the murex purple, boiled from sea snails in the dye works by the shore")
    if good == "coral":
        return "red coral", "town", "red coral cut from the reefs and polished for beads"
    if good == "ivory":
        return "ivory", "town", "ivory from the elephant herds of the " + ("uplands" if words["high"] else "plains")
    if good == "spices":
        return "spice", "town", "spices of the hot, wet forests around the town"
    if good == "incense":
        return "incense", "town", "frankincense and myrrh bled from the desert trees"
    if deposit:
        noun = label(good)
        where = str(deposit.get("name") or "")
        where = where[4:] if where.startswith("The ") else where
        line = " ".join(part for part in (str(deposit.get("grade") or ""), noun) if part)
        if where:
            line += f" from the {where}"
        if deposit.get("reason"):
            line += f" ({deposit['reason']})"
        return noun, "town", line
    return label(good), "town", f"{label(good)} of the town's own making"


def _strength(good: str, why: Mapping[str, Any]) -> float:
    """How strongly the ground makes a good: its species' suitability, a
    deposit's grade, or a middling 0.6 for a good of the summary's words."""
    reason = why.get(good) or {}
    if reason.get("deposit"):
        return 0.4 + 0.2 * max(_grade(reason["deposit"]), 0)
    if reason.get("suitability") is not None:
        return float(reason["suitability"])
    return 0.6


def _specialty(key: str, place: Mapping[str, Any], goods: List[str], why: Mapping[str, Any],
               evidence: Mapping[str, Any], namer: Any = None, family: Optional[str] = None,
               makers: Optional[Mapping[str, int]] = None) -> Optional[Dict[str, Any]]:
    """The one thing a town is known for, if its ground makes anything worth a name.

    The best of its drinks and luxuries by how strongly its ground makes them,
    drinks a little ahead, and a good few other towns make ahead of one every
    town in the region makes (``makers``: how many settlements of the world
    make each good) -- a world of a hundred rum towns still has its one
    pearl harbour.
    """
    worthy = [good for good in goods if good in _SPECIALTY_RANK]
    if not worthy:
        return None
    makers = makers or {}

    def score(good: str) -> float:
        drink = 1.25 if _SPECIALTY_RANK[good] == 0 else 1.0
        return round(_strength(good, why) * drink / math.sqrt(makers.get(good, 1) + 2.0), 6)

    good = min(worthy, key=lambda item: (-score(item), _SPECIALTY_RANK[item], -_value(item), item))
    reason = dict(why.get(good) or {})
    noun, form, line = _description(key, good, place, _site(place, evidence), reason)
    record: Dict[str, Any] = {"settlement": key, "good": good, "noun": noun, "form": form,
                              "description": line, "score": score(good)}
    if (reason.get("deposit") or {}).get("name"):
        record["source"] = reason["deposit"]["name"]
    if namer is not None and _SPECIALTY_RANK[good] == 0 \
            and zlib.crc32(f"{key}:{good}:native".encode()) % NATIVE_SHARE == 0:
        word = namer.word(family, f"{key}:{good}")
        if word:
            record["native"] = word
    return record


def specialty_name(record: Mapping[str, Any], town: str) -> str:
    """A specialty's name, from the town's name as it stands.

    A name in the town's own tongue keeps what it is in brackets,
    "Skjoldeford (the cacao of Skjoldanes)": with a comma ("Skjoldeford, the
    cacao of Skjoldanes") every list of specialties, joined by commas, read
    it as two, "Skjoldeford," naming nothing and "the cacao of Skjoldanes"."""
    noun = str(record.get("noun") or label(str(record.get("good") or "")))
    native = record.get("native") or {}
    if native.get("word"):
        if record.get("good") == "wine":
            noun = f"{noun} wine"
        return f"{native['word']} (the {noun} of {town})"
    form = record.get("form")
    if form == "of_hills":
        return f"the {noun} of the {town} hills"
    if form == "of_town":
        return f"the {noun} of {town}"
    return f"{town} {noun}"


def _capital_of(realm_id: str, members: Iterable[str]) -> Optional[str]:
    """The realm's C-id, whose tongue its towns name things in."""
    number = str(realm_id).rsplit("_", 1)[-1]
    if number.isdigit():
        return f"C{int(number)}"
    return next((key for key in members if str(key).startswith("C")), None)


def _km(a: Mapping[str, float], b: Mapping[str, float], radius_km: float = 6100.0) -> float:
    sheet = current_sheet()
    if sheet is not None:
        # A flat world's markets measure straight across its sheet
        # (world/planar_grid.py ``measuring``).
        return sheet.km(a["lat"], a["lon"], b["lat"], b["lon"])
    la1, la2 = math.radians(a["lat"]), math.radians(b["lat"])
    cos = (math.sin(la1) * math.sin(la2)
           + math.cos(la1) * math.cos(la2) * math.cos(math.radians(b["lon"] - a["lon"])))
    return radius_km * math.acos(max(-1.0, min(1.0, cos)))


# ---------------------------------------------------------------------------
# Markets and what they hold
# ---------------------------------------------------------------------------

def manufacture(supply: Dict[str, int], blocked=()) -> None:
    """Craft potential from available feedstocks; no output tonnage is implied."""
    blocked = set(blocked)
    def add(good, count=1):
        if good not in blocked:
            supply[good] = count
    fibre = sum(supply.get(good, 0) for good in _FIBRES)
    if fibre >= CLOTH_FIBRE:
        add("textiles", min(fibre, TIER_WEIGHT[0]))
    if supply.get("textiles", 0) and any(supply.get(good, 0) for good in _DYES):
        add("dyed_cloth")
    if supply.get("timber", 0) > 0:
        add("charcoal", min(supply["timber"], TIER_WEIGHT[0]))
        add("lumber", min(supply["timber"], TIER_WEIGHT[0]))
    fuel = any(supply.get(key, 0) > 0 for key in ("charcoal", "coal"))
    if supply.get("limestone", 0) > 0 and fuel:
        add("lime")
    # Wood is cooked to pulp with a chemical, not merely felled.
    if supply.get("timber", 0) > 0 and any(supply.get(key, 0) > 0 for key in _PULPING):
        add("cellulose", min(supply["timber"], TIER_WEIGHT[0]))
    if any(supply.get(key, 0) > 0 for key in ("cellulose", "linen", "flax", "hemp_rope")) and fuel:
        add("paper")
    if supply.get("iron", 0) > 0 and fuel:
        add("steel")
    if supply.get("marble", 0) > 0:
        add("dressed_marble")
    if any(supply.get(key, 0) > 0 for key in ("garnet", "diamond", "ruby", "sapphire")):
        add("abrasives")


_FUEL = ("charcoal", "coal")
#: What each craft is made from, as ``manufacture`` makes it, in the order it
#: makes them: every group is needed, any good of a group will do, and the
#: number is how much of the group the market must gather (a capital's flocks
#: or three towns' for cloth). Bronze is apart: its copper and tin may come
#: from two markets' workings (``_bronze_way``).
_CRAFT_INPUTS = (
    ("textiles", ((_FIBRES, CLOTH_FIBRE),)),
    ("dyed_cloth", ((("textiles",), 1), (_DYES, 1))),
    ("charcoal", ((("timber",), 1),)),
    ("lumber", ((("timber",), 1),)),
    ("lime", ((("limestone",), 1), (_FUEL, 1))),
    ("cellulose", ((("timber",), 1), (_PULPING, 1))),
    ("paper", ((("cellulose", "linen", "flax", "hemp_rope"), 1), (_FUEL, 1))),
    ("steel", ((("iron",), 1), (_FUEL, 1))),
    ("dressed_marble", ((("marble",), 1),)),
    ("abrasives", ((("garnet", "diamond", "ruby", "sapphire"), 1),)),
)
_CRAFTS = frozenset([name for name, _groups in _CRAFT_INPUTS] + ["bronze"])
_LOCAL = {"cost_km": 0.0, "distance_km": 0.0, "path_ids": [], "basis": "local"}


def _sources(row: Mapping[str, Any], good: str) -> List[Tuple[str, int]]:
    """The settlements that bring a good to this market, with their weights:
    the towns that make it, or the seat itself for a good the author added
    there or a market that keeps no makers (a craft is not brought; see
    ``_local_ways``)."""
    if not (row.get("supply") or {}).get(good):
        return []
    makers = [(str(item["settlement"]), int(item.get("weight") or 1))
              for item in (row.get("goods_evidence") or {}).get(good) or []]
    if good in (row.get("added") or []) or (not makers and good not in _CRAFTS):
        makers.insert(0, (str(row.get("settlement")), int(row["supply"][good])))
    return makers


def _leg(row: Mapping[str, Any], key: str) -> Optional[Dict[str, Any]]:
    """The way from a market's seat to one of its towns, as it was assigned
    (``collection_paths``), or to a coastal town of an inland market that
    lands its catch here (``landing_paths``); None for a town that came by
    none."""
    if key == row.get("settlement"):
        return dict(_LOCAL, origin=key)
    path = (row.get("collection_paths") or {}).get(key) or (row.get("landing_paths") or {}).get(key)
    if not path:
        return None
    return dict(path, origin=key)


def _between(row: Mapping[str, Any], other: Mapping[str, Any], radius_km: float) -> Optional[Dict[str, Any]]:
    """The way from one market's seat to another's: the recorded path, or for
    a legacy world the straight line (half by sea between two ports)."""
    if other is row:
        return dict(_LOCAL)
    if row.get("market_connections") is not None:
        path = row["market_connections"].get(other["settlement"])
        return dict(path, basis="mapped_path_cost") if path else None
    length = _km(row, other, radius_km)
    return {"cost_km": length * (SEA if row.get("port") and other.get("port") else 1.0),
            "distance_km": length, "path_ids": [], "basis": "straight_line_proxy"}


def _join(*legs: Optional[Mapping[str, Any]]) -> Optional[Dict[str, Any]]:
    """Ways laid end to end, or None when one of them is not known. The far
    end's settlement is the joined way's origin."""
    if any(leg is None or leg.get("cost_km") is None for leg in legs):
        return None
    bases = [leg.get("basis") for leg in legs if leg.get("basis") not in (None, "local")]
    return {"cost_km": sum(float(leg["cost_km"]) for leg in legs),
            "distance_km": sum(float(leg["distance_km"]) for leg in legs),
            "path_ids": [edge for leg in legs for edge in leg.get("path_ids") or []],
            "basis": ("straight_line_proxy" if "straight_line_proxy" in bases
                      else bases[-1] if bases else "local"),
            "origin": next((leg["origin"] for leg in reversed(legs) if leg.get("origin")), None)}


def _cheapest(ways: Iterable[Optional[Mapping[str, Any]]]) -> Optional[Dict[str, Any]]:
    known = [dict(way) for way in ways if way is not None and way.get("cost_km") is not None]
    return min(known, key=lambda way: (way["cost_km"], way["distance_km"], str(way.get("origin")))) if known else None


def _maker_leg(row: Mapping[str, Any]) -> Callable[[str], Optional[Dict[str, Any]]]:
    """The way from this market's seat to a settlement of another market:
    the seat's own recorded route to it (``maker_paths``), None beyond reach."""
    paths = row.get("maker_paths") or {}

    def leg(key: str) -> Optional[Dict[str, Any]]:
        path = paths.get(key)
        return dict(path, basis="maker_path_cost", origin=key) if path else None
    return leg


def _bronze_way(row: Mapping[str, Any], rows: List[Mapping[str, Any]], radius_km: float,
                leg: Optional[Callable[[str], Optional[Dict[str, Any]]]] = None) -> Optional[Dict[str, Any]]:
    """Where this market's copper (or tin) meets the other metal within
    ``BRONZE_REACH_KM``, priced from the seat; None if they never meet.

    Bronze is tested between the settlements that supply the two metals --
    for a read world, the towns by its worked deposits -- along their own
    recorded route (``bronze_paths``), not between their market seats: a
    copper mine 1,100 road-km from a tin mine makes bronze even when their
    two markets lie 2,200 apart. The bronze is cast at the working this
    market collects from, so its way from the seat is the working's way in and
    the other metal's way on from it. A metal the author put at a seat has no
    working: it goes by the seats' own way, the bronze is cast at this seat,
    and its way is the dearer of the two metals' ways to it.

    ``leg`` prices it for another market's seat (``_maker_leg``): along that
    seat's own route to the working the bronze is cast at (or to this seat,
    for an author's metal), then the other metal's way to it, not by way of
    this market's seat. That way's origin is where the bronze is cast.
    """
    supply = row.get("supply") or {}
    seat = row.get("settlement")
    pairs = {(item["copper"], item["tin"]): item for item in row.get("bronze_paths") or []}

    def bought(way: Optional[Dict[str, Any]], cast: Any) -> Optional[Dict[str, Any]]:
        return way if leg is None or way is None else dict(way, origin=cast)

    ways = []
    for have, want in (("copper", "tin"), ("tin", "copper")):
        if not supply.get(have):
            continue
        for near, _weight in _sources(row, have):
            inward = _leg(row, near)
            if inward is None or inward.get("cost_km") is None:
                continue
            reach = inward if leg is None else leg(near)
            for other in rows:
                for far, _weight in _sources(other, want):
                    direct = pairs.get((near, far) if have == "copper" else (far, near))
                    if direct is not None:
                        # Saved from the copper end; walked the other way from tin.
                        edges = list(direct["path_ids"])
                        meet = dict(direct, origin=far,
                                    path_ids=edges if have == "copper" else edges[::-1])
                        if meet["cost_km"] <= BRONZE_REACH_KM:
                            ways.append(bought(_join(reach, meet), near))
                    elif near == seat or far == other.get("settlement"):
                        outward = _join(_between(row, other, radius_km), _leg(other, far))
                        if outward is not None and inward["cost_km"] + outward["cost_km"] <= BRONZE_REACH_KM:
                            dearer = max((inward, outward), key=lambda way: way["cost_km"])
                            ways.append(dearer if leg is None else bought(_join(leg(seat), dearer), seat))
                    # Otherwise two workings with no saved way within reach.
    return _cheapest(ways)


def _gather(row: Mapping[str, Any], goods: Iterable[str], need: int,
            ways: Mapping[str, Mapping[str, Any]],
            leg: Optional[Callable[[str], Optional[Dict[str, Any]]]] = None) -> Optional[Dict[str, Any]]:
    """The way to the farthest supplier this market must reach, nearest first,
    to gather ``need`` of any of ``goods``; None if the suppliers it can reach
    by a known way do not hold that much. A craft among ``goods`` is gathered
    where it is made, as its own way says. ``leg`` is the way to each
    supplier (the seat's collection paths by default)."""
    leg = leg or (lambda key: _leg(row, key))
    supply = row.get("supply") or {}
    found = []
    for good in goods:
        if not supply.get(good):
            continue
        if good in _CRAFTS:
            found.append((ways.get(good), int(supply[good])))
        else:
            found.extend((leg(key), weight) for key, weight in _sources(row, good))
    held = 0
    for way, weight in sorted(((way, weight) for way, weight in found
                               if way is not None and way.get("cost_km") is not None),
                              key=lambda item: (item[0]["cost_km"], item[0]["distance_km"],
                                                str(item[0].get("origin")))):
        held += weight
        if held >= need:
            return dict(way)
    return None


def _supplied_way(row, good, leg):
    legs = [leg(key) for key, _weight in _sources(row, good)]
    way = _cheapest(legs)
    if way is None and legs:
        stranded = next((item for item in legs if item is not None), {})
        return {"cost_km": None, "basis": "no_recorded_route", "origin": stranded.get("origin")}
    return way


def _bronze_price_way(row, rows, radius_km, direct, leg=None):
    cast = _bronze_way(row, rows, radius_km, leg)
    return (_cheapest([direct, cast])
            or {"cost_km": None, "basis": "no_recorded_route", "origin": None})


def _local_ways(row: Mapping[str, Any], rows: List[Mapping[str, Any]], radius_km: float,
                leg: Optional[Callable[[str], Optional[Dict[str, Any]]]] = None, *,
                crafts_only: bool = False) -> Dict[str, Dict[str, Any]]:
    """What each good in this market's own supply costs to bring to its seat.

    A good its towns make comes from the nearest of them, along the way each
    town was assigned by; only the seat's own goods cost nothing. A craft is
    made at the seat and costs its dearest input (cloth gathers its fibre from
    the nearest flocks first); bronze is cast where ``_bronze_way`` finds the
    two metals meet. A good whose every maker came by no recorded route has a
    way with no cost, which ``reckon`` prices as unknown, never as local.

    With ``leg`` (``_maker_leg``) the same goods are priced for another
    market's seat, along that seat's own routes to this market's towns: a
    craft costs its dearest input gathered from the workings that supply it,
    bronze the way to the working it is cast at.
    """
    own = leg is None
    leg = leg or (lambda key: _leg(row, key))
    supply = row.get("supply") or {}
    ways: Dict[str, Dict[str, Any]] = {}
    for good in supply:
        if crafts_only and (good not in _CRAFTS or good == "bronze"):
            continue
        way = _supplied_way(row, good, leg)
        if way is not None:
            ways[good] = way
    for craft, groups in _CRAFT_INPUTS:
        if craft not in supply or craft in (row.get("added") or []):
            continue
        inputs = [_gather(row, goods, need, ways, leg) for goods, need in groups]
        made = None if None in inputs else max(inputs, key=lambda way: way["cost_km"])
        ways[craft] = (_cheapest([ways.get(craft), made])
                       or {"cost_km": None, "basis": "no_recorded_route", "origin": None})
    if not crafts_only and "bronze" in supply and "bronze" not in (row.get("added") or []):
        ways["bronze"] = _bronze_price_way(row, rows, radius_km, ways.get("bronze"), None if own else leg)
    return ways


def _bought(row: Mapping[str, Any], other: Mapping[str, Any], good: str,
            link: Optional[Mapping[str, Any]], leg: Optional[Mapping[str, Any]],
            made: Optional[Callable[[], Mapping[str, Mapping[str, Any]]]] = None,
            *, sources=None) -> Optional[Dict[str, Any]]:
    """The cheapest way from this market's seat to a good another market holds.

    A good the other market's towns make, or its author put at its seat,
    comes straight along this seat's recorded route to the nearest of them
    (``maker_paths``), the path a buyer would walk: going by way of the
    other seat is never cheaper and was often dearer, doubling back on the
    road it came by. A craft or bronze comes the same way to the workings
    that make it (``made``: the other market's goods priced along this
    seat's routes, ``_local_ways``). A world saved without routes goes by
    way of the other seat (``link``, then the good's own ``leg`` there).
    """
    if not (other.get("supply") or {}).get(good):
        return None
    paths = row.get("maker_paths")
    if paths is None:
        return _join(link, leg) if link is not None and leg is not None else None
    if good in _CRAFTS:
        way = (made() if made is not None else {}).get(good)
        return dict(way, basis="maker_path_cost") if way and way.get("cost_km") is not None else None
    # ``_cheapest`` of the paths to the makers, ranked as it ranks them, with
    # only the cheapest copied: this runs for every market, good and other
    # market, and copying every path first was most of a reckoning.
    best, rank = None, None
    for key, _weight in (_sources(other, good) if sources is None else sources):
        if key not in paths:
            continue
        path = paths[key]
        cost = path.get("cost_km")
        if cost is None:
            continue
        candidate = (cost, path["distance_km"], str(key))
        if rank is None or candidate < rank:
            best, rank = key, candidate
    return None if best is None else dict(paths[best], basis="maker_path_cost", origin=best)


def _carried(row: Mapping[str, Any], other: Mapping[str, Any], key: str,
             link: Optional[Mapping[str, Any]]) -> Optional[Dict[str, Any]]:
    """The way from this market's seat to a coastal town of ``other`` whose
    catch is landed at the town and carried inland (``carried_inland``): for
    its own market the way the town's goods come by (``collection_paths``),
    for another this seat's own recorded route to it (``maker_paths``), as
    any good of another market's town is bought; a world saved without
    routes goes by way of the other seat. None beyond reach."""
    if other is row:
        return _leg(row, key)
    paths = row.get("maker_paths")
    if paths is None:
        return _join(link, _leg(other, key)) if link is not None else None
    return dict(paths[key], basis="maker_path_cost", origin=key) if key in paths else None


def _craft_markets(rows, radius_km):
    """Recompute dependent goods after every author's addition/removal."""
    for row in rows:
        if "raw_supply" not in row:
            continue  # A legacy record cannot separate feedstocks from crafts.
        blocked = set(row.get("removed") or []) - set(row.get("added") or [])
        supply = {good: value for good, value in row["raw_supply"].items() if good not in blocked}
        for good in row.get("added") or []:
            supply[good] = max(supply.get(good, 0), 1)
        manufacture(supply, blocked)
        row["supply"] = supply
    for row in rows:
        if "raw_supply" not in row or ("bronze" in row.get("removed", []) and "bronze" not in row.get("added", [])):
            continue
        if "bronze" not in row["supply"] and _bronze_way(row, rows, radius_km) is not None:
            row["supply"]["bronze"] = 1


def _catchments(places: Mapping[str, Mapping[str, Any]], markets: List[Mapping[str, Any]],
                realm_of: Mapping[str, str], routes: Optional[Mapping[str, Mapping[str, Any]]],
                radius_km: float) -> Tuple[Dict[str, List[str]], Dict[str, Dict[str, Dict[str, Any]]]]:
    """Which market each settlement brings its goods to, and the way it goes.

    A town joins the market of its own realm it reaches most cheaply along
    recorded roads, sea lanes and railways (``routes``: every seat's cheapest
    paths within ``REACH_KM``); failing one, the cheapest market of any realm,
    as a town of no realm always does. A town no recorded route brings within
    reach of any market joins its realm's nearest by straight line and is
    marked so, since a straight line across a sea or beyond reach would let
    its goods read as lying at the market's gate. A legacy world, saved
    without routes, keeps the straight-line rule and an explicit straight-line
    cost.
    """
    catchment: Dict[str, List[str]] = {market["id"]: [market["id"]] for market in markets}
    collection: Dict[str, Dict[str, Dict[str, Any]]] = {market["id"]: {} for market in markets}
    for place in places.values():
        key = place["id"]
        if key in catchment:
            continue
        realm = realm_of.get(key)
        own = [market for market in markets if realm and realm_of.get(market["id"]) == realm]
        chosen, way = None, None
        for pool, basis in ((own, "recorded_route"), (markets, "recorded_route_other_realm" if own else "recorded_route")):
            reached = [market for market in pool if key in ((routes or {}).get(market["id"]) or {})]
            if reached:
                chosen = min(reached, key=lambda market: (routes[market["id"]][key]["cost_km"], market["id"]))
                way = dict(routes[chosen["id"]][key], basis=basis)
                break
        if chosen is None:
            chosen = min(own or markets, key=lambda market: (_km(place, market, radius_km), market["id"]))
            length = round(_km(place, chosen, radius_km), 3)
            if routes is None:
                way = {"cost_km": round(length * (SEA if place["port"] and chosen["port"] else 1.0), 3),
                       "distance_km": length, "path_ids": [], "basis": "straight_line_proxy"}
            else:
                way = {"cost_km": None, "distance_km": None, "path_ids": [], "straight_line_km": length,
                       "basis": "no_recorded_route"}
        catchment[chosen["id"]].append(key)
        collection[chosen["id"]][key] = way
    return catchment, collection


def _landings(catches: Mapping[str, Iterable[str]], places: Mapping[str, Mapping[str, Any]],
              markets: List[Mapping[str, Any]], realm_of: Mapping[str, str],
              routes: Optional[Mapping[str, Mapping[str, Any]]], radius_km: float
              ) -> Dict[str, Dict[str, Dict[str, Any]]]:
    """Where a coastal town of an inland market lands its sea catch: the
    coastal market it reaches most cheaply along recorded routes, its own
    realm's first, within ``REACH_KM`` -- the rule a town joins its market
    by, among the markets on the coast. A town no recorded route brings to
    one lands its catch nowhere: an inland market cannot collect it. A
    legacy world, saved without routes, lands it at the nearest coastal
    market by straight line, at an explicit straight-line cost.

    ``catches``: each such town's id (the goods are the caller's). Returns
    {market id: {town id: way}}.
    """
    landed: Dict[str, Dict[str, Dict[str, Any]]] = {}
    for key in sorted(catches):
        realm = realm_of.get(key)
        own = [market for market in markets if realm and realm_of.get(market["id"]) == realm]
        chosen, way = None, None
        for pool, basis in ((own, "recorded_route"), (markets, "recorded_route_other_realm" if own else "recorded_route")):
            reached = [market for market in pool if key in ((routes or {}).get(market["id"]) or {})]
            if reached:
                chosen = min(reached, key=lambda market: (routes[market["id"]][key]["cost_km"], market["id"]))
                way = dict(routes[chosen["id"]][key], basis=basis)
                break
        if chosen is None and routes is None and markets:
            place = places[key]
            chosen = min(own or markets, key=lambda market: (_km(place, market, radius_km), market["id"]))
            length = round(_km(place, chosen, radius_km), 3)
            way = {"cost_km": round(length * (SEA if place["port"] and chosen["port"] else 1.0), 3),
                   "distance_km": length, "path_ids": [], "basis": "straight_line_proxy"}
        if chosen is not None:
            landed.setdefault(chosen["id"], {})[key] = way
    return landed


def _outside(routes: Optional[Mapping[str, Mapping[str, Any]]], seat: str,
             members: Iterable[str]) -> Optional[Dict[str, Dict[str, Any]]]:
    """The seat's cheapest recorded route to every settlement within reach
    but ``members`` (the towns whose every good it collects); None for a
    world saved without routes."""
    if routes is None:
        return None
    own = set(members)
    return {key: path for key, path in (routes.get(seat) or {}).items() if key not in own}


def _bronze_paths(made_by: Mapping[str, Tuple[List[str], Any]], places: Mapping[str, Mapping[str, Any]],
                  transport: Optional[List[Dict[str, Any]]], radius_km: float) -> List[Dict[str, Any]]:
    """Every copper working and tin working within ``BRONZE_REACH_KM`` of one
    another: the recorded route between the two settlements that supply them,
    or for a legacy world the straight line (half by sea between ports)."""
    copper = sorted(key for key, (made, _why) in made_by.items() if "copper" in made)
    tin = sorted(key for key, (made, _why) in made_by.items() if "tin" in made)
    if not copper or not tin:
        return []
    from .market_transport import reach
    routes = reach(transport, copper, BRONZE_REACH_KM, targets=tin)
    pairs = []
    for near in copper:
        for far in tin:
            if routes is not None:
                path = routes[near].get(far)
                if path is not None:
                    pairs.append({"copper": near, "tin": far, **path, "basis": "mapped_path_cost"})
                continue
            length = _km(places[near], places[far], radius_km)
            cost = length * (SEA if places[near]["port"] and places[far]["port"] else 1.0)
            if cost <= BRONZE_REACH_KM:
                pairs.append({"copper": near, "tin": far, "cost_km": round(cost, 3), "distance_km": round(length, 3),
                              "path_ids": [], "basis": "straight_line_proxy"})
    return pairs


#: The last few readings of the markets from a saved world (``generated``)
#: and pricings of them (``reckon``), pickled, by a digest of everything each
#: read. Every lore save read and priced every market again, a third of the
#: save, though a description, a note or a timeline entry changes neither.
_MEMO: Dict[str, bytes] = {}
_MEMO_LIMIT = 6
_MEMO_LOCK = threading.Lock()
_ABSENT = "<no market counts>"


def _memo_key(*parts: Any) -> str:
    """A digest of ``parts``. Pickled, not encoded as JSON: 1 and 1.0, a
    tuple and a list, all key apart, so an equal key is an equal input."""
    return hashlib.blake2b(pickle.dumps(parts, protocol=5), digest_size=24).hexdigest()


def _memo_get(key: str) -> Any:
    with _MEMO_LOCK:
        held = _MEMO.get(key)
    # A fresh copy for every caller: what comes back is changed in place.
    return None if held is None else pickle.loads(held)


def _memo_put(key: str, value: Any) -> None:
    held = pickle.dumps(value, protocol=5)
    with _MEMO_LOCK:
        _MEMO.pop(key, None)
        _MEMO[key] = held
        while len(_MEMO) > _MEMO_LIMIT:
            _MEMO.pop(next(iter(_MEMO)))


def generated(lore: Mapping[str, Any], summary: Mapping[str, Any], realm_settlements: Mapping[str, List[str]],
              names: Optional[Mapping[str, Any]] = None, radius_km: float = 6100.0, *,
              world_dir: Optional[str] = None, ground: Optional[Mapping[str, Any]] = None,
              transport: Optional[List[Dict[str, Any]]] = None, strict_ground: bool = False
              ) -> List[Dict[str, Any]]:
    """Every market: where it is, the towns that trade there, what they make
    and what they are known for.

    With ``world_dir`` (a finished world's folder) the goods are read from its
    species ranges and worked deposits (world/goods.py); ``ground`` hands in
    such a reading directly. Without either, from the summary's words alone.
    Prices are left to ``apply``, which reckons them from every market's goods
    once the author's changes are in.

    A reading from a world's folder is kept (``_MEMO``) by everything it
    reads: the settlements and names handed in, each realm's capital, the
    counts the lore was written with, and the folder's ground
    (``goods.ground_key``). The next lore save that changes none of them is
    handed a copy.

    The author's own goods (world/deposit_edits.py) are read from the
    folder too, and kept with the lore (``own_goods``) for every reader of
    the markets written from it.

    On a flat world (``world_dir``'s, or the sheet the caller measures on,
    world/planar_grid.py ``measuring``) every distance is straight across
    the sheet, and each market row says so (``sheet``) for the later
    readers of its prices.
    """
    if world_dir and current_sheet() is None:
        from .planar_grid import measuring, sheet_of
        sheet = sheet_of(world_dir)
        if sheet is not None:
            with measuring(sheet):
                return generated(lore, summary, realm_settlements, names, radius_km,
                                 world_dir=world_dir, ground=ground, transport=transport,
                                 strict_ground=strict_ground)
    if not world_dir:
        return _generated_with_memo(lore, summary, realm_settlements, names, radius_km, world_dir=world_dir,
                                    ground=ground, transport=transport, strict_ground=strict_ground)
    with world_goods(world_dir):
        if isinstance(lore, dict):
            if own_goods():
                lore["own_goods"] = [dict(row) for row in own_goods()]
            else:
                lore.pop("own_goods", None)
        return _generated_with_memo(lore, summary, realm_settlements, names, radius_km, world_dir=world_dir,
                                    ground=ground, transport=transport, strict_ground=strict_ground)


def _generated_with_memo(lore: Mapping[str, Any], summary: Mapping[str, Any],
                         realm_settlements: Mapping[str, List[str]], names: Optional[Mapping[str, Any]],
                         radius_km: float, *, world_dir: Optional[str], ground: Optional[Mapping[str, Any]],
                         transport: Optional[List[Dict[str, Any]]], strict_ground: bool) -> List[Dict[str, Any]]:
    key = None
    if world_dir and ground is None and transport is None:
        from .goods import ground_key
        try:
            key = _memo_key(
                "generated", MARKET_RULES_VERSION, ground_key(world_dir), bool(strict_ground),
                float(radius_km) if current_sheet() is None else (float(radius_km), current_sheet().key()),
                [summary.get(part) for part in ("cradles", "secondary_centres", "towns")],
                names, None if names else summary.get("names"),
                [(row.get("id"), row.get("capital")) for row in lore.get("realms") or []],
                lore.get("market_counts"), realm_settlements,
                *(["seasons_by_light"] if lore.get("seasons_by_light") else []))
        except (pickle.PicklingError, TypeError, AttributeError):
            key = None
        held = _memo_get(key) if key else None
        if held is not None:
            out, counts = held
            if counts != _ABSENT and isinstance(lore, dict):
                lore["market_counts"] = counts
            return out
    out = _generated(lore, summary, realm_settlements, names, radius_km, world_dir=world_dir,
                     ground=ground, transport=transport, strict_ground=strict_ground)
    if key:
        _memo_put(key, (out, lore.get("market_counts", _ABSENT) if isinstance(lore, dict) else _ABSENT))
    return out


def _generated(lore: Mapping[str, Any], summary: Mapping[str, Any], realm_settlements: Mapping[str, List[str]],
               names: Optional[Mapping[str, Any]], radius_km: float, *, world_dir: Optional[str],
               ground: Optional[Mapping[str, Any]], transport: Optional[List[Dict[str, Any]]],
               strict_ground: bool) -> List[Dict[str, Any]]:
    from .provinces import settlements as all_settlements
    rows = {f"{prefix}{index}": row for prefix, key in (("C", "cradles"), ("s", "secondary_centres"), ("t", "towns"))
            for index, row in enumerate(summary.get(key) or [], 1) if isinstance(row, Mapping)}
    places = {row["id"]: {**row, "port": bool((rows.get(row["id"]) or {}).get("port"))}
              for row in all_settlements(summary, names)}
    realm_of = {key: str(realm_id) for realm_id, ids in (realm_settlements or {}).items() for key in ids}
    # Secondary polities may be seated in a town. They need a local market;
    # otherwise their goods were silently assigned to another realm's capital.
    realm_rows = {str(row["id"]): row for row in lore.get("realms") or [] if row.get("id")}
    seats = {realm_id: next((key for key in members if key in places
                            and places[key]["name"] == realm_rows.get(realm_id, {}).get("capital")), None)
             for realm_id, members in (realm_settlements or {}).items()}
    for realm_id, members in (realm_settlements or {}).items():
        if not seats[realm_id] and not any(key in places and places[key]["tier"] < 2 for key in members):
            candidates = [key for key in members if key in places]
            seats[realm_id] = min(candidates, key=lambda key: (places[key]["tier"], key), default=None)
    markets = [place for place in places.values() if place["tier"] < 2 or place["id"] in seats.values()]
    if not markets:
        return []
    if ground is None and world_dir:
        from .goods import read as read_ground
        ground = read_ground(world_dir, {key: rows.get(key) or places[key] for key in places}, strict=strict_ground)
    reading = (ground or {}).get("places") or {}
    namer = (ground or {}).get("namer")
    capital = {str(realm_id): seats.get(realm_id) or _capital_of(str(realm_id), ids)
               for realm_id, ids in (realm_settlements or {}).items()}
    from .market_transport import connections, reach, saved_records
    if transport is None and world_dir:
        transport = saved_records(world_dir, names or summary.get("names") or {})
    routes = reach(transport, [market["id"] for market in markets], REACH_KM)
    catchment, collection = _catchments(places, markets, realm_of, routes, radius_km)
    ordered = sorted(markets, key=lambda row: (row["tier"], row["id"]))
    access = connections(transport, catchment, REACH_KM)

    # What every place makes first: a town's specialty is weighed against how
    # many places in the whole world make the same good.
    made_by: Dict[str, Tuple[List[str], Dict[str, Any]]] = {}
    # A changed archive does not imply changed goods at every settlement.
    # Read its current evidence first; retain only the pure local decision.
    from .publication_cache import ResultMemo, json_digest
    from .publication_reuse import renderer_identity
    local_goods = (ResultMemo(world_dir, 'market-local-goods',
                             identity=(renderer_identity(), own_goods())) if world_dir else None)
    for key in places:
        row = rows.get(key) or {}
        if ground is not None:
            evidence = reading.get(key) or {}
            flags = dict(species_known=bool(ground.get("species_known")),
                         sea_known=bool(ground.get("sea_known", ground.get("species_known"))),
                         deposits_known=bool(ground.get("deposits_known")))
            # These are saved JSON inputs. A fresh JSON read can remove Python
            # object aliases without changing any of the goods' evidence.
            stamp = json_digest((row, evidence, flags)) if local_goods else None
            held = local_goods.get(stamp) if local_goods else None
            if held is None:
                made_by[key] = goods_at(row, evidence, **flags)
                if local_goods:
                    local_goods.put(stamp, list(made_by[key]))
            else:
                made_by[key] = tuple(held)
        else:
            made_by[key] = (made_at(row), {})
    if local_goods:
        local_goods.save()
    makers: Dict[str, int] = {}
    for made, _why in made_by.values():
        for good in made:
            makers[good] = makers.get(good, 0) + 1
    # Read as the saved text was written (``held_counts``), and kept with
    # the lore for the next rebuild.
    counts = _market_counts(lore)
    makers = counts["makers"] = dict(sorted(held_counts(makers, counts.get("makers")).items()))
    if isinstance(lore, dict):
        lore["market_counts"] = counts
    # What the sea gives is landed on the coast: an inland market collects
    # none of it (17 inland seats of the compact test world listed pearls,
    # coral or murex their ports brought), and a coastal town trading there
    # lands its catch at the coastal market it reaches most cheaply, where
    # the inland market buys it like any other market's good.
    shore = {market["id"]: coastal(rows.get(market["id"]) or market) for market in markets}
    catches: Dict[str, List[str]] = {}
    for market in markets:
        if shore[market["id"]]:
            continue
        for key in catchment[market["id"]]:
            made, why = made_by[key]
            caught = [good for good in made if sea_catch(good, rows.get(key) or places[key], why.get(good))]
            if caught:
                catches[key] = caught
    landed = _landings(catches, places, [market for market in markets if shore[market["id"]]],
                       realm_of, routes, radius_km)
    landed_anywhere = {key for towns in landed.values() for key in towns}
    # A catch no coastal market is within reach to land (9 towns of the
    # compact test world, 8 of them on one road network whose six markets
    # are all inland, and 4 of the default one; 5,100 to 10,000
    # road-equivalent km from a coastal market) is landed at the town
    # itself and carried inland: its own market buys it along the road the
    # town's goods come by, any other market along its own road there, as
    # every market buys a good it does not collect. Still never collected
    # at an inland seat. Only a town no market reaches by recorded route
    # (it joined its market by straight line: 1 of the compact world's 9, 0
    # of the default's 4) has a catch traded nowhere, and that is said
    # wherever the town's specialty is.
    home = {key: market["id"] for market in markets for key in catchment[market["id"]]}
    carried = {key: goods for key, goods in catches.items() if key not in landed_anywhere
               and collection[home[key]][key].get("cost_km") is not None}
    unlanded = {key: goods for key, goods in catches.items() if key not in landed_anywhere and key not in carried}
    supplies: Dict[str, Dict[str, int]] = {}
    raw_supplies, evidence_by_market = {}, {}
    specialties: Dict[str, List[Dict[str, Any]]] = {}
    for market in ordered:
        supply: Dict[str, int] = {}
        found: List[Dict[str, Any]] = []
        contributors = {}

        def bring(key: str, good: str, why: Mapping[str, Any]) -> None:
            row = rows.get(key) or {}
            supply[good] = supply.get(good, 0) + TIER_WEIGHT[places[key]["tier"]]
            contributors.setdefault(good, []).append({"settlement": key,
                "weight": TIER_WEIGHT[places[key]["tier"]],
                "basis": copy.deepcopy(why.get(good)) or {
                    "method": "settlement_description", "biome": row.get("biome"),
                    "kind": row.get("kind"), "port": bool(row.get("port"))}})
        for key in catchment[market["id"]]:
            row = rows.get(key) or {}
            made, why = made_by[key]
            caught = set(catches.get(key) or ())
            for good in made:
                if good not in caught:
                    bring(key, good, why)
            family = namer.family(capital.get(realm_of.get(key, ""))) if namer is not None else None
            record = _specialty(key, row, made, why, reading.get(key) or {}, namer, family, makers)
            if record:
                if lore.get("seasons_by_light"):
                    # No summer stands apart in this world (world/author_seasons.py).
                    record["description"] = record["description"].replace("the summer meadows", "the open meadows")
                found.append(record)
        # The catch of coastal towns whose own market is inland.
        for key in sorted(landed.get(market["id"]) or {}):
            for good in catches[key]:
                bring(key, good, made_by[key][1])
        raw_supplies[market["id"]] = dict(supply)
        evidence_by_market[market["id"]] = contributors
        supplies[market["id"]] = supply
        specialties[market["id"]] = sorted(
            found, key=lambda item: (places[item["settlement"]]["tier"], -item["score"], item["settlement"]))
    bronze = _bronze_paths(made_by, places, transport, radius_km)
    if access is not None:
        limits = ("Potential goods, not measured output. Towns bring goods to the market they reach most cheaply "
                  "along recorded routes, their own realm's first; a town with no recorded route within "
                  f"{REACH_KM:,.0f} road-km of any market joins the nearest by distance and its goods are not "
                  "priced. A market inland collects nothing from the sea: a coastal town trading there lands its "
                  "catch at the coastal market it reaches most cheaply, where the inland market may buy it; a "
                  f"catch no coastal market within {REACH_KM:,.0f} road-km can land is landed at the town itself "
                  "and carried inland, bought along each market's own road to the town; and a catch whose town no "
                  "market reaches by recorded route is not traded. Each "
                  "good is priced along the cheapest recorded route from the seat to the nearest town that makes "
                  "it, whichever market that town trades at or lands its catch at; a craft by the dearest of its "
                  "inputs, gathered from the nearest workings that supply them, and bronze along the route to the "
                  "working it is cast at, then the other metal's way to it. Craft knowledge is assumed; labour, "
                  "yield and demand are not solved.")
    else:
        limits = ("Potential goods, not measured output. Towns join their realm's nearest market by straight line "
                  "and goods are priced by straight-line distance to their nearest maker; mapped connectivity is "
                  "unverified. A market inland collects nothing from the sea: a coastal town trading there lands "
                  "its catch at the nearest coastal market, or where there is none at the town itself, whence it "
                  "is carried inland. Craft knowledge is assumed; labour, yield and demand are not solved.")
    out = []
    for market in ordered:
        supply = supplies[market["id"]]
        from .freshness import digest
        members = catchment[market["id"]]
        landing = dict(sorted((landed.get(market["id"]) or {}).items()))
        inputs = {key: {"summary": rows.get(key) or {}, "ground": reading.get(key) or {}}
                  for key in [*members, *landing]}
        provenance = {"version": MARKET_RULES_VERSION,
                      "source_fingerprint": digest(inputs, default=str),
                      "scope": {"settlements": members, **({"landed": list(landing)} if landing else {})},
                      "method": "habitat_and_deposit_potential" if ground and ground.get("species_known") and ground.get("deposits_known")
                          else "partial_ground_potential" if ground and (ground.get("species_known") or ground.get("deposits_known"))
                          else "summary_suggestions",
                      "species_known": bool((ground or {}).get("species_known")),
                      "sea_known": bool((ground or {}).get("sea_known")),
                      "deposits_known": bool((ground or {}).get("deposits_known")),
                      "ground_evidence": copy.deepcopy((ground or {}).get("evidence") or {
                          "method": "summary_only", "missing": ["saved species and deposit readings"]}),
                      "supply_units": "relative goods availability index",
                      "raw_supply_units": "weighted supplying-settlement index",
                      "tier_weights": list(TIER_WEIGHT),
                      "collection": {"method": "cheapest_recorded_route" if access is not None else "straight_line_proxy",
                                     "reach_km": REACH_KM, "cost_units": "road-equivalent km"},
                      "limits": limits}
        out.append({"id": f"market_{market['id']}", "settlement": market["id"], "name": market["name"],
                    "radius_km": float(radius_km),
                    **({"sheet": [current_sheet().width_km, current_sheet().height_km,
                                  current_sheet().wraps, *([False] if current_sheet().wraps and not current_sheet().wraps_y else [])]}
                       if current_sheet() is not None else {}),
                    "realm_id": realm_of.get(market["id"], ""), "tier": "great market" if market["tier"] == 0 else "market",
                    "lat": round(market["lat"], 4), "lon": round(market["lon"], 4), "port": market["port"],
                    "towns": [key for key in catchment[market["id"]] if key != market["id"]],
                    # How each town's goods come to the seat: the recorded
                    # route it was assigned by, or why it has none.
                    "collection_paths": collection[market["id"]],
                    # A coastal market: the way to each coastal town of an
                    # inland market that lands its sea catch here.
                    "landing_paths": landing,
                    # An inland market: the sea catch of its coastal towns
                    # that no coastal market is within reach to land, landed
                    # at the town and carried inland, which it and every
                    # market within reach of the town buy and none collects
                    # (``reckon``); and the catch of those no market reaches
                    # by recorded route, traded nowhere (``catch_note``).
                    "carried_inland": {key: list(carried[key]) for key in sorted(members) if key in carried},
                    "unlanded_catch": {key: list(unlanded[key]) for key in sorted(members) if key in unlanded},
                    # The seat's own way to every other market's town within
                    # reach, and to its own towns that land their catch at
                    # another market: a good bought from another market is
                    # priced straight to the town that makes it, not by way
                    # of that market's seat (``reckon``). None for a legacy
                    # world.
                    "maker_paths": _outside(routes, market["id"],
                                            [key for key in members if key not in landed_anywhere]),
                    "bronze_paths": [pair for pair in bronze if pair["copper"] in members or pair["tin"] in members],
                    "supply": dict(sorted(supply.items(), key=lambda item: (-item[1], item[0]))),
                    "specialties": specialties[market["id"]],
                    "raw_supply": raw_supplies[market["id"]],
                    "goods_evidence": evidence_by_market[market["id"]], "provenance": provenance,
                    "market_connections": access["connections"][market["id"]] if access is not None else None,
                    "transport_basis": {key: value for key, value in access.items() if key != "connections"}
                        if access is not None else {"method": "straight_line_proxy", "verified": False}})
    _craft_markets(out, radius_km)
    return out


def _price_word(distance: Optional[float]) -> str:
    if distance is None:
        return "unknown"
    word = PRICE_WORDS[0][1]
    for limit, name in PRICE_WORDS:
        if distance >= limit:
            word = name
    return word


def reckon(rows: List[Dict[str, Any]], radius_km: float = 6100.0,
           held: Optional[Mapping[str, Any]] = None) -> Dict[str, int]:
    """Every market's prices, and what it sells and buys, from all markets' goods.

    ``sells`` is what sets the market apart, its common goods are ``staples``
    (``_distinctive``), by how many markets hold each good as
    :func:`held_counts` reads it against ``held``; returns those counts.

    A good costs the cheapest way from this market's seat to where it is made,
    within ``REACH_KM``: through its own towns (``_local_ways``), or straight
    along the seat's recorded route to the nearest town of another market
    that makes it (``maker_paths``), whichever is cheaper. Another market's
    craft costs its dearest input gathered along the seat's own routes to the
    workings that supply it, and its bronze the route to the working it is
    cast at, then the other metal's way there (``_bought``). Every good of a
    legacy world, which saved no routes, comes by way of the other market's
    seat. A good the market holds but cannot reach by any known way is priced
    unknown, so a town across the sea never sells at the gate.

    A sea catch landed at a coastal town no coastal market reaches, and
    carried inland (``carried_inland``), is held in no market's goods: every
    market that reaches the town buys it there (``_carried``), its own along
    the road the town's goods come by, and the price says so.

    The fields a reckoning writes are kept (``_MEMO``) by the rows and counts
    it read, so a lore save that changed no market's goods prices none again.
    """
    try:
        key = _memo_key("reckon", MARKET_RULES_VERSION, rows, float(radius_km), held)
    except (pickle.PicklingError, TypeError, AttributeError):
        key = None
    found = _memo_get(key) if key else None
    if found is None:
        counts = _reckon(rows, radius_km, held)
        if key:
            _memo_put(key, ([{field: row[field] for field in _RECKONED} for row in rows], counts))
        return counts
    priced, counts = found
    for row, fields in zip(rows, priced):
        row.update(fields)
    return counts


#: What :func:`reckon` writes into every market row, in the order it does.
_RECKONED = ("prices", "buys", "generated_famous_for", "sells", "staples")


# Shared by successive reckonings in one publication worker. Bound both the
# entry count and retained payload; only detached byte strings live here.
_CRAFT_WAYS = OrderedDict()
_CRAFT_WAYS_BYTES = 0
_CRAFT_WAYS_LIMIT = 2 * 1024**2


def _craft_stamp(*parts):
    try:
        # Format 2 retains mapping order and primitive types without tracking
        # shared object references. Unsupported in-memory values just miss.
        return hashlib.sha256(marshal.dumps(parts, 2)).digest()
    except (TypeError, ValueError):
        return None


def _foreign_crafts(row, rows, radius_km, reach, buyer_stamp, seller_stamp):
    """Craft routes factored into buyer paths and a seller's ordered inputs."""
    global _CRAFT_WAYS_BYTES
    key = (buyer_stamp, seller_stamp) if buyer_stamp and seller_stamp else None
    packed = None
    if key is not None:
        with _MEMO_LOCK:
            packed = _CRAFT_WAYS.get(key)
            if packed is not None:
                _CRAFT_WAYS.move_to_end(key)
    if packed is not None:
        ways = pickle.loads(packed)
    else:
        ways = _local_ways(row, rows, radius_km, reach, crafts_only=True)
        if key is not None:
            packed = pickle.dumps(ways, protocol=5)
            with _MEMO_LOCK:
                if key not in _CRAFT_WAYS and len(packed) <= _CRAFT_WAYS_LIMIT:
                    _CRAFT_WAYS[key] = packed
                    _CRAFT_WAYS_BYTES += len(packed)
                    while len(_CRAFT_WAYS) > 4096 or _CRAFT_WAYS_BYTES > _CRAFT_WAYS_LIMIT:
                        _old_key, old = _CRAFT_WAYS.popitem(last=False)
                        _CRAFT_WAYS_BYTES -= len(old)
    # Bronze can change when any other seat's metals, routes, or geometry
    # change. Neither those inputs nor its output belong in this memo.
    supply = row.get("supply") or {}
    if "bronze" in supply:
        direct = _supplied_way(row, "bronze", reach)
        if "bronze" not in (row.get("added") or []):
            direct = _bronze_price_way(row, rows, radius_km, direct, reach)
        if direct is not None:
            ways["bronze"] = direct
    return ways


def _reckon(rows: List[Dict[str, Any]], radius_km: float,
            held: Optional[Mapping[str, Any]]) -> Dict[str, int]:
    local = [_local_ways(row, rows, radius_km) for row in rows]
    # Supplies and their makers do not change during a reckoning. Share their
    # ordered lists across buyers, without retaining anything across edits.
    makers = [{good: _sources(row, good) for good in row.get('supply') or {}
               if good not in _CRAFTS} for row in rows]
    carried: Dict[Tuple[int, str], List[str]] = {}
    for other, row in enumerate(rows):
        for key, catch in (row.get("carried_inland") or {}).items():
            for good in catch or []:
                carried.setdefault((other, good), []).append(key)
    producer_stamps = [
        _craft_stamp(row.get("settlement"), row.get("supply"), row.get("added"), row.get("goods_evidence"))
        if _CRAFTS.intersection(row.get("supply") or {}) else None
        for row in rows
    ]
    goods = sorted({good for ways in local for good in ways} | {good for _other, good in carried})
    held, common = _common(rows, held)
    sellers = {good: [other for other, row in enumerate(rows)
                      if (row.get("supply") or {}).get(good) or (other, good) in carried]
               for good in goods}
    for index, row in enumerate(rows):
        prices: Dict[str, Dict[str, Any]] = {}
        links = [None if other is row else _between(row, other, radius_km) for other in rows]
        # Another market's goods as this seat would reach them, worked out
        # only for a market whose craft or bronze it prices.
        seen: Dict[int, Dict[str, Dict[str, Any]]] = {}
        reach = _maker_leg(row)
        buyer_stamp = _craft_stamp(row["maker_paths"]) if row.get("maker_paths") is not None else None

        def made(other: int) -> Dict[str, Dict[str, Any]]:
            if other not in seen:
                seen[other] = _foreign_crafts(rows[other], rows, radius_km, reach,
                                              buyer_stamp, producer_stamps[other])
            return seen[other]
        for good in goods:
            best, source, inland = None, None, False
            # Its own goods first: on an equal cost the market's own maker
            # stands. Only markets that hold the good, or buy a catch carried
            # inland, can sell it; the rest give no way and are passed over.
            for other in [index] + [other for other in sellers[good] if other != index]:
                way = local[index].get(good) if other == index else _bought(
                    row, rows[other], good, links[other], local[other].get(good),
                    partial(made, other) if good in _CRAFTS else None,
                    sources=makers[other].get(good, ()))
                ways = [(way, False)] + [(_carried(row, rows[other], key, links[other]), True)
                                         for key in carried.get((other, good), ())]
                for way, by_land in ways:
                    if way is None or way.get("cost_km") is None:
                        continue
                    if float(way["cost_km"]) <= REACH_KM and (best is None or float(way["cost_km"]) < best["cost_km"]):
                        best, source, inland = dict(way), rows[other], by_land
            if best is None:
                stranded = local[index].get(good)
                if stranded is not None:
                    prices[good] = {"price": None, "word": _price_word(None), "from": row["id"], "from_name": row["name"],
                                    "origin": stranded.get("origin"), "distance_km": None, "cost_km": None,
                                    "cost_units": "road-equivalent km", "price_units": "relative price index",
                                    "path_ids": [], "method": "no_recorded_route" if stranded.get("cost_km") is None
                                    else "beyond_reach"}
                continue
            cost = float(best["cost_km"])
            value = GOODS.get(good, ("", "", 3.0))[2]
            method = ("straight_line_proxy" if best.get("basis") == "straight_line_proxy"
                      else "local" if source is row and cost == 0 and not inland
                      else "collection_path_cost" if source is row
                      else "maker_path_cost" if best.get("basis") == "maker_path_cost" else "mapped_path_cost")
            prices[good] = {"price": round(value * (0.7 if cost == 0 else 1.0 + cost / 1500.0), 2),
                            "word": _price_word(cost), "from": source["id"], "from_name": source["name"],
                            "origin": best.get("origin"), "distance_km": round(float(best["distance_km"]), 1),
                            "cost_km": round(cost, 1), "cost_units": "road-equivalent km",
                            "price_units": "relative price index", "path_ids": list(best.get("path_ids") or []),
                            "method": method}
            if best.get("origin") in (source.get("landing_paths") or {}):
                # A coastal town of an inland market, whose catch is landed
                # at the market it is bought from (``supplier`` says so).
                prices[good]["landed"] = True
            if inland:
                # Landed at the town itself and carried inland: no market
                # holds it, ``source`` is the market the town trades at.
                prices[good]["carried_inland"] = True
        row["prices"] = dict(sorted(prices.items()))
        supply = row.get("supply") or {}
        wanted = sorted((good for good in prices if good not in supply and prices[good]["word"] in ("dear", "rare")),
                        key=lambda good: (-prices[good]["price"], good))
        row["buys"] = [{"good": good, "label": label(good), "word": prices[good]["word"],
                        "from": prices[good]["from"], "from_name": prices[good]["from_name"],
                        "origin": prices[good]["origin"],
                        "distance_km": prices[good]["distance_km"], "cost_km": prices[good]["cost_km"],
                        "method": prices[good]["method"], "path_ids": prices[good]["path_ids"],
                        **({"landed": True} if prices[good].get("landed") else {}),
                        **({"carried_inland": True} if prices[good].get("carried_inland") else {})}
                       for good in wanted[:MAX_LIST]]
        valued = sorted(supply, key=lambda good: (-GOODS.get(good, ("", "", 0))[2], -supply[good], good))
        # Famous for a specialty it holds: a coastal town of an inland
        # market keeps its pearls among the market's towns' specialties,
        # but they are landed and sold at a coastal market, not here.
        known = [item for item in row.get("specialties") or [] if item.get("good") in supply]
        own = next((item for item in known if item.get("settlement") == row.get("settlement")), None)
        best = own or (known[0] if known else None)
        row["generated_famous_for"] = (best["name"] if best else label(valued[0]) if valued else "")
        famous = best.get("good") if best and best.get("good") in supply else valued[0] if valued else None
        row["sells"], row["staples"] = _distinctive(supply, held, common, famous)
    return held


#: A good at least this share of the world's markets hold (and at least three)
#: tells a reader nothing about any one of them: it is summarised as a common
#: staple, and what the market has that few others do is listed instead.
COMMON_SHARE = 0.5

#: How far the world's count of a good's makers or markets may move from the
#: count the text was written with before the text follows it: a tenth of
#: it, and at least two places (``held_counts``). Two, because a local
#: rebuild places a few towns again: on world 991 a 1,500 m ridge took rice
#: wine from 12 towns to 10 and rescored every rice-wine town of the world.
COUNT_HOLD_SHARE = 0.1
COUNT_HOLD_PLACES = 2


def _market_counts(lore: Mapping[str, Any]) -> Dict[str, Any]:
    """The counts of makers and markets the lore's text was written with."""
    counts = lore.get("market_counts") if isinstance(lore, Mapping) else None
    return dict(counts) if isinstance(counts, Mapping) else {}


def held_counts(fresh: Mapping[str, int], held: Optional[Mapping[str, Any]]) -> Dict[str, int]:
    """The world's counts of each good's makers or markets, as the text reads them.

    A good's rarity is the world's: how many towns make it, how many markets
    hold it, and nothing nearer says how rare it is. But read exactly, one
    town placed again near an edit moved a count by one and reordered the
    specialties and goods of markets on the far side of the planet. ``held``
    is the count the saved text was written with (``lore["market_counts"]``):
    it stands while the world's count stays within :data:`COUNT_HOLD_SHARE`
    of it, or :data:`COUNT_HOLD_PLACES`; past that the text follows the
    world. A full rebuild counts afresh.
    """
    if not isinstance(held, Mapping):
        return dict(fresh)
    out: Dict[str, int] = {}
    for good, count in fresh.items():
        saved = held.get(good)
        keep = (isinstance(saved, int) and not isinstance(saved, bool) and saved > 0
                and abs(count - saved) <= max(COUNT_HOLD_PLACES, COUNT_HOLD_SHARE * saved))
        out[good] = saved if keep else count
    return out


def _common(rows: List[Mapping[str, Any]], held: Optional[Mapping[str, Any]] = None
            ) -> Tuple[Dict[str, int], frozenset]:
    """How many markets hold each good (as :func:`held_counts` reads them),
    and the goods most of them hold."""
    fresh: Dict[str, int] = {}
    for row in rows:
        for good in row.get("supply") or {}:
            fresh[good] = fresh.get(good, 0) + 1
    counts = held_counts(fresh, held)
    floor = max(3.0, COMMON_SHARE * len(rows))
    return counts, frozenset(good for good, count in counts.items() if count >= floor)


def _distinctive(supply: Mapping[str, int], held: Mapping[str, int], common: Iterable[str],
                 famous: Optional[str]) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """The goods that set a market apart, and the common staples it shares.

    The good it is famous for comes first, then the goods fewest of the
    world's markets hold (the dearer first among equals), up to ``MAX_LIST``;
    the goods most markets hold are its staples, listed apart. "Potential
    goods" was the ten goods of largest supply, so four markets in five
    showed the same seven staples and a third of them none of the drink,
    luxury or stone they were famous for.
    """
    common = set(common)
    first = [famous] if famous in supply else []
    rest = sorted((good for good in supply if good not in common and good not in first),
                  key=lambda good: (held.get(good, 0), -_value(good), -supply[good], good))
    staples = sorted((good for good in supply if good in common and good not in first),
                     key=lambda good: (-held.get(good, 0), -supply[good], good))
    row = lambda good: {"good": good, "label": label(good), "supply": supply[good],  # noqa: E731
                        "markets": held.get(good, 0)}
    return [row(good) for good in (first + rest)[:MAX_LIST]], [row(good) for good in staples]


def goods_line(row: Mapping[str, Any], staples_named: int = 3) -> str:
    """"pearls, coffee and silk; common staples: grain, timber, livestock and
    4 more" -- what sets a market apart, then the staples it shares with most
    markets, summarised."""
    sells = [str(item.get("label")) for item in row.get("sells") or [] if isinstance(item, Mapping)]
    staples = [str(item.get("label")) for item in row.get("staples") or [] if isinstance(item, Mapping)]
    parts = [", ".join(sells)] if sells else []
    if len(staples) > staples_named + 1:
        parts.append(f"common staples: {', '.join(staples[:staples_named])} and {len(staples) - staples_named} more")
    elif staples:
        parts.append("common staples: " + (f"{', '.join(staples[:-1])} and {staples[-1]}" if len(staples) > 1
                                           else staples[0]))
    return "; ".join(parts)


# ---------------------------------------------------------------------------
# The author's part
# ---------------------------------------------------------------------------

def clean_town_specialties(value: Any) -> Dict[str, Dict[str, str]]:
    """Validate authored narrative without attaching goods or route claims.

    Keys are saved settlement IDs, remapped by rebuild continuity, not names
    or market memberships. No
    truncation or coercion: a rejected save must leave the author's bytes intact.
    """
    if not isinstance(value, Mapping) or len(value) > 10000:
        raise ValueError("Town specialties must be an object with at most 10000 towns")
    out = {}
    for key, entry in value.items():
        if not isinstance(key, str) or not re.fullmatch(r"[Cst][1-9][0-9]*", key):
            raise ValueError("Town specialties require stable settlement IDs (C1, s1 or t1)")
        if not isinstance(entry, Mapping) or set(entry) - {"name", "description"}:
            raise ValueError(f"{key}: specialty accepts only name and description")
        name, description = entry.get("name"), entry.get("description", "")
        if not isinstance(name, str) or not name.strip() or len(name) > FAMOUS_LIMIT:
            raise ValueError(f"{key}: specialty name must contain 1 to {FAMOUS_LIMIT} characters")
        if not isinstance(description, str) or len(description) > NOTES_LIMIT:
            raise ValueError(f"{key}: specialty description must contain at most {NOTES_LIMIT} characters")
        if any(ord(char) < 32 and char not in "\n\t" for char in name + description):
            raise ValueError(f"{key}: specialty contains unsupported control characters")
        out[key] = {"name": name.strip(), "description": description.strip()}
    return out

CURRENCY_LIMITS = "Author-calibrated suggestions from relative route estimates; not measured monetary prices, production or demand."
REFERENCE_BASIS = "1 reference lot (quantity unspecified)"


def clean_currency(value: Any) -> Dict[str, Any]:
    """A presentation scale, independent of currency narrative and physical evidence."""
    if value is None or value == {}:
        return {}
    if not isinstance(value, Mapping) or set(value) - {"name", "per_index", "bases"}:
        raise ValueError("Currency must contain name, per_index and optional goods bases")
    def text(item: Any, limit: int) -> str:
        if not isinstance(item, str) or not item.strip() or len(item) > limit or any(ord(c) < 32 for c in item):
            raise ValueError(f"Currency text must contain 1 to {limit} characters without controls")
        return item.strip()
    name = text(value.get("name"), 60)
    scale = value.get("per_index")
    if isinstance(scale, bool) or not isinstance(scale, (float, int)) or not math.isfinite(scale) or not 0.0001 <= scale <= 1000000:
        raise ValueError("Currency units per index must be finite and between 0.0001 and 1000000")
    bases = value.get("bases", {})
    if not isinstance(bases, Mapping) or set(bases) - set(GOODS):
        raise ValueError("Currency bases must target known goods")
    return {"name": name, "per_index": float(scale),
            "bases": {good: text(basis, 100) for good, basis in bases.items()}}


def present_prices(rows: List[Dict[str, Any]], currency: Any) -> None:
    currency = clean_currency(currency)
    for row in rows:
        row.pop("currency", None)
        if currency:
            row["currency"] = copy.deepcopy(currency)
        for good, price in (row.get("prices") or {}).items():
            price.pop("suggested_currency", None)
            if currency:
                # A good of the author's own is priced by the unit they sell
                # it by, unless they set its lot here.
                unit = unit_of(good)
                basis = currency["bases"].get(good) or (f"1 {unit}" if unit else "")
                price["suggested_currency"] = {
                    "amount": round(price["price"] * currency["per_index"], 6) if price.get("price") is not None and basis else None,
                    "name": currency["name"], "basis": basis or REFERENCE_BASIS,
                    "status": "author_calibrated_suggestion", "limits": CURRENCY_LIMITS}


def _amount(value: float) -> str:
    """A price as prose writes it: grouped, never in exponent form
    (2,555,000 copper pennies, not 2.555e+06), to the six places it is kept."""
    return f"{value:,.6f}".rstrip("0").rstrip(".")


def price_line(good: str, price: Mapping[str, Any]) -> str:
    suggestion = price.get("suggested_currency") or {}
    if suggestion:
        amount = suggestion.get("amount")
        quote = f"{_amount(amount)} {suggestion['name']}" if amount is not None else ("unpriced (no recorded route)" if price.get("price") is None else "unpriced (author must define a lot)")
        return f"{label(good)}: {quote} per {suggestion['basis']}"
    amount = price.get("price")
    unit = unit_of(good)
    per = f" per {unit}" if unit else ""
    return f"{label(good)}: {_amount(amount)} relative index{per} ({price.get('word', 'unknown')})" if amount is not None else f"{label(good)}: unpriced (no recorded route)"


def clean_overrides(value: Any) -> Dict[str, Any]:
    value = value if isinstance(value, Mapping) else {}
    edits: Dict[str, Dict[str, Any]] = {}
    for key, edit in list((value.get("edits") or {}).items())[:2000]:
        if not isinstance(edit, Mapping):
            continue
        row = {
            "added": sorted({str(good) for good in edit.get("added") or [] if str(good) in GOODS}),
            "removed": sorted({str(good) for good in edit.get("removed") or [] if str(good) in GOODS}),
            "famous_for": " ".join(str(edit.get("famous_for") or "").split())[:FAMOUS_LIMIT],
            "notes": str(edit.get("notes") or "").strip()[:NOTES_LIMIT],
        }
        row = {field: item for field, item in row.items() if item}
        if row:
            edits[str(key)] = row
    out = {"edits": edits}
    if "currency" in value:
        out["currency"] = clean_currency(value["currency"])
    if "town_specialties" in value:
        out["town_specialties"] = clean_town_specialties(value["town_specialties"])
    return out


def apply(lore: Dict[str, Any], overrides: Any, names: Optional[Mapping[str, Any]] = None) -> List[Dict[str, Any]]:
    """The markets with the author's goods in, then every price reckoned
    again: with the author's own goods the lore keeps (``own_goods``)."""
    held = lore.get("own_goods")
    # A flat world's markets say so (``generated``): their prices are
    # reckoned straight across its sheet.
    sheet = None
    if current_sheet() is None:
        from .planar_grid import Sheet
        saved = next((row.get("sheet") for row in lore.get("markets") or []
                      if isinstance(row, _MappingBase) and row.get("sheet")), None)
        if isinstance(saved, (list, tuple)) and len(saved) >= 3:
            sheet = Sheet(*saved[:4])
    if sheet is not None:
        from .planar_grid import measuring
        with measuring(sheet):
            return apply(lore, overrides, names)
    with installed_goods(held) if held else contextlib.nullcontext():
        return _apply(lore, overrides, names)


def _apply(lore: Dict[str, Any], overrides: Any, names: Optional[Mapping[str, Any]]) -> List[Dict[str, Any]]:
    cleaned = clean_overrides(overrides)
    edits = cleaned["edits"]
    cities = (names or {}).get("cities") or {}
    authored = cleaned.get("town_specialties") or {}
    if authored:
        lore["town_specialties"] = {
            key: {**entry, "settlement": key, "settlement_name": str(cities.get(key) or key),
                  "field_status": {"name": "author", "description": "author"},
                  "provenance": {"source": "author_lore_override", "kind": "narrative",
                                 "limits": "Author narrative; does not establish goods, production, catch or routes"}}
            for key, entry in authored.items()}
    else:
        lore.pop("town_specialties", None)
    rows = [row for row in lore.get("markets") or [] if isinstance(row, dict) and row.get("id")]
    radius_km = float((rows[0].get("radius_km") if rows else None) or 6100.0)
    for row in rows:
        edit = edits.get(row["id"]) or {}
        baseline = row["generated_supply"] if "generated_supply" in row else row.get("supply") or {}
        row["generated_supply"] = dict(baseline)
        supply = dict(baseline)
        for good in edit.get("removed") or []:
            supply.pop(good, None)
        for good in edit.get("added") or []:
            supply[good] = max(supply.get(good, 0), 1)
        row["supply"] = supply
        row["added"] = list(edit.get("added") or [])
        row["removed"] = list(edit.get("removed") or [])
    _craft_markets(rows, radius_km)
    # The market that collects each town's good: its own, or for the sea
    # catch of a coastal town of an inland market, the coastal market it is
    # landed at. A specialty stands while that market holds its good; a
    # catch no coastal market is within reach to land is collected by none
    # (carried inland, or not traded), and its town keeps its name for it.
    collects = {(str(item.get("settlement")), good): row for row in rows
                for good, items in (row.get("goods_evidence") or {}).items()
                for item in items or [] if isinstance(item, Mapping)}
    for row in rows:
        edit = edits.get(row["id"]) or {}
        supply = row["supply"]
        row["name"] = str(cities.get(row.get("settlement")) or row.get("name") or row.get("settlement"))
        # The towns' specialties, named from the towns' names as they stand;
        # a good the author struck from the market that collects it takes
        # its specialties.
        raw = row["generated_specialties"] if "generated_specialties" in row else row.get("specialties") or []
        raw = [{key: item[key] for key in item if key not in ("name", "settlement_name")}
               for item in raw if isinstance(item, Mapping)]
        row["generated_specialties"] = raw
        named = []
        for item in raw:
            # A legacy market keeps no makers: its own goods are the test.
            holder = collects.get((str(item.get("settlement")), item.get("good"))) or (
                None if row.get("goods_evidence") is not None else row)
            if holder is not None and item.get("good") not in holder["supply"]:
                continue
            town = str(cities.get(item.get("settlement")) or item.get("settlement_name")
                       or (row["name"] if item.get("settlement") == row.get("settlement") else item.get("settlement")))
            named.append({**item, "settlement_name": town, "name": specialty_name(item, town)})
        row["specialties"] = named
        row["notes"] = edit.get("notes") or ""
        row["authored"] = bool(edit)
        row["field_status"] = {"famous_for": "author" if edit.get("famous_for") else "generated_suggestion",
                               "notes": "author" if edit.get("notes") else "unset",
                               "supply": "mixed" if row["added"] or row["removed"] else "modelled",
                               "specialties": "generated_suggestion", "prices": "modelled"}
        row["_famous"] = edit.get("famous_for") or ""
    # The counts the text was written with go with the lore (``held_counts``).
    counts = lore["market_counts"] = _market_counts(lore)
    counts["markets"] = dict(sorted(reckon(rows, radius_km, counts.get("markets")).items()))
    for row in rows:
        row["famous_for"] = row.pop("_famous") or row.get("generated_famous_for") or ""
    present_prices(rows, cleaned.get("currency"))
    lore["markets"] = rows
    from .economic_facts import sync
    sync(lore)
    return rows


def market_of(lore: Mapping[str, Any], settlement_id: str) -> Optional[Mapping[str, Any]]:
    """The market a settlement trades at (its own, if it is one)."""
    for row in lore.get("markets") or []:
        if isinstance(row, Mapping) and (row.get("settlement") == settlement_id
                                         or settlement_id in (row.get("towns") or [])):
            return row
    return None


def landing_of(lore: Mapping[str, Any], settlement_id: str) -> Optional[Tuple[Mapping[str, Any], Mapping[str, Any]]]:
    """The coastal market a coastal town of an inland market lands its sea
    catch at, and the way there (``landing_paths``); None for any other."""
    for row in lore.get("markets") or []:
        if isinstance(row, Mapping) and settlement_id in (row.get("landing_paths") or {}):
            return row, row["landing_paths"][settlement_id]
    return None


def unlanded_catch(lore: Mapping[str, Any], settlement_id: str) -> List[str]:
    """The sea catch of a coastal town of an inland market that no coastal
    market is within reach to land and no market reaches by recorded route
    to carry it inland (``unlanded_catch``): traded nowhere in this model.
    [] for any other town."""
    for row in lore.get("markets") or []:
        if isinstance(row, Mapping) and settlement_id in (row.get("unlanded_catch") or {}):
            return list(row["unlanded_catch"][settlement_id] or [])
    return []


def carried_inland(lore: Mapping[str, Any], settlement_id: str) -> List[str]:
    """The sea catch of a coastal town of an inland market that no coastal
    market is within reach to land, landed at the town itself and carried
    inland (``carried_inland``): bought by its own market and any other that
    reaches it, collected by none. [] for any other town."""
    for row in lore.get("markets") or []:
        if isinstance(row, Mapping) and settlement_id in (row.get("carried_inland") or {}):
            return list(row["carried_inland"][settlement_id] or [])
    return []


#: How every output names a specialty that is a sea catch traded nowhere:
#: no coastal market is within reach to land it, and no market reaches its
#: town by recorded route to carry it inland (the market editor says it in
#: the same words).
NOT_TRADED = "not traded: no market is within reach of its town by recorded route"


def carried_note(town: str) -> str:
    """How every output names a specialty that is a sea catch landed at its
    own town and carried inland (the market editor says it alike)."""
    return f"landed at {town} and carried inland"


def catch_note(lore: Mapping[str, Any], item: Mapping[str, Any], link: Callable[[str], str] = str) -> str:
    """Where a town's specialty that comes out of the sea is traded when its
    own market lies inland, in the words the dossiers, the codex and the
    market editor share: "landed at Seagate" (``landing_paths``), "landed
    at Pearlhithe and carried inland" (``carried_inland``: the town's own
    name, not linked, as the codex names towns), or ``NOT_TRADED``
    (``unlanded_catch``); "" for any other specialty, which its own market
    holds. ``link`` wraps the market's name."""
    return CatchNotes(lore).note(item, link)


class CatchNotes:
    """:func:`catch_note` for many specialties of one lore's markets: each
    market is looked through once, not once a specialty (the Compendium's
    trade page asked of every market for each of 470 specialties)."""

    def __init__(self, lore: Mapping[str, Any]):
        self.lore = lore
        self.unlanded: Dict[str, Any] = {}
        self.carried: Dict[str, Any] = {}
        self.landing: Dict[str, Any] = {}
        # A town takes the first market that names it, as each lookup does.
        self.indexed = True
        for row in lore.get("markets") or []:
            if not isinstance(row, Mapping):
                continue
            for field, index in (("unlanded_catch", self.unlanded), ("carried_inland", self.carried),
                                 ("landing_paths", self.landing)):
                held = row.get(field) or {}
                if not isinstance(held, Mapping):
                    self.indexed = False
                    continue
                for town in held:
                    index.setdefault(town, row)

    def note(self, item: Mapping[str, Any], link: Callable[[str], str] = str) -> str:
        lore = self.lore
        town, good = str(item.get("settlement") or ""), item.get("good")
        if self.indexed:
            row = self.unlanded.get(town)
            unlanded = list(row["unlanded_catch"][town] or []) if row is not None else []
            row = self.carried.get(town)
            carried = list(row["carried_inland"][town] or []) if row is not None else []
            row = self.landing.get(town)
            landing = (row, row["landing_paths"][town]) if row is not None else None
        else:
            unlanded, carried = unlanded_catch(lore, town), carried_inland(lore, town)
            landing = landing_of(lore, town)
        if good in unlanded:
            return NOT_TRADED
        if good in carried:
            return carried_note(str(item.get("settlement_name") or town))
        if landing and any(isinstance(row, Mapping) and row.get("settlement") == town
                           for row in (landing[0].get("goods_evidence") or {}).get(good) or []):
            return f"landed at {link(str(landing[0].get('name')))}"
        return ""


def specialty_of(lore: Mapping[str, Any], settlement_id: str) -> Optional[Mapping[str, Any]]:
    """What a settlement is known for, by name, if anything."""
    author = (lore.get("town_specialties") or {}).get(settlement_id)
    if isinstance(author, Mapping):
        return author
    market = market_of(lore, settlement_id)
    for item in (market or {}).get("specialties") or []:
        if isinstance(item, Mapping) and item.get("settlement") == settlement_id:
            return item
    return None


def specialty_line(item: Mapping[str, Any]) -> str:
    """"Vaniath red — a dark, mineral red from the volcanic slopes above the town"."""
    line = str(item.get("name") or "")
    if (item.get("provenance") or {}).get("source") == "author_lore_override":
        line = "Author specialty: " + line
    if item.get("description"):
        line += f" — {item['description']}"
    native = item.get("native") or {}
    if native.get("meaning"):
        line += f" (its name means “{native['meaning']}”)"
    return line


def supplier(item: Mapping[str, Any], cities: Optional[Mapping[str, Any]] = None,
             link: Callable[[str], str] = str) -> str:
    """Where a good a market buys comes from: "from Gulloy, which trades at
    Bababad" -- the town its price runs to (its maker; for a craft, the
    working its dearest input comes from; for bronze, the working it is cast
    at), then the market that town trades at -- or "from Bababad" where the
    market's seat is the maker. A sea good of a coastal town whose own
    market is inland names the coastal market it lands its catch at ("from
    Gulloy, which lands its catch at Bababad"), and a catch landed at a
    town no coastal market reaches names that town alone ("from Gulloy,
    landed there and carried inland": no market holds it). The seat dossier
    and the codex say it alike; ``link`` wraps the market's name (the codex
    links its page)."""
    market = str(item.get("from_name") or item.get("from") or "")
    origin = item.get("origin")
    town = str((cities or {}).get(origin) or "") if origin else ""
    if item.get("carried_inland") and (town or origin):
        return f"from {town or origin}, landed there and carried inland"
    if item.get("method") == "maker_path_cost" and town and town != market:
        return f"from {town}, which {'lands its catch' if item.get('landed') else 'trades'} at {link(market)}"
    return f"from {link(market)}"


def realm_members(lore: Optional[Mapping[str, Any]], realm_id: Any) -> Optional[frozenset]:
    """The settlements on a realm's own ground (``realm_settlements``, or its
    provinces'); None where the lore records neither."""
    lore = lore or {}
    listed = lore.get("realm_settlements")
    if isinstance(listed, Mapping) and listed:
        return frozenset(str(item.get("id") if isinstance(item, Mapping) else item)
                         for item in listed.get(str(realm_id)) or [])
    provinces = [row for row in lore.get("provinces") or [] if isinstance(row, Mapping)]
    if provinces:
        return frozenset(str(key) for row in provinces if row.get("realm_id") == realm_id
                         for key in row.get("settlements") or [])
    return None


def made_by_seat(row: Mapping[str, Any]) -> List[str]:
    """The goods of a market that its seat itself makes, or that its author
    put there; the rest come from its towns or are crafts of the market."""
    seat = row.get("settlement")
    evidence = row.get("goods_evidence") or {}
    added = set(row.get("added") or [])
    out = []
    for good in row.get("supply") or {}:
        makers = {str(item.get("settlement")) for item in evidence.get(good) or [] if isinstance(item, Mapping)}
        if good in added or seat in makers or (not makers and good not in _CRAFTS):
            out.append(good)
    return out


def market_crafts(row: Mapping[str, Any]) -> List[str]:
    """The goods a market makes from what its towns bring (cloth, charcoal,
    paper, steel, bronze ...), not given by any one town's ground."""
    evidence = row.get("goods_evidence") or {}
    added = set(row.get("added") or [])
    return [good for good in row.get("supply") or {} if good in _CRAFTS and not evidence.get(good) and good not in added]


def realm_trade(lore: Mapping[str, Any], realm_id: str) -> Dict[str, Any]:
    """What a realm's markets sell that is dear elsewhere, and what they all must buy.

    Its exports come from its own ground: a good made by a settlement of the
    realm, put at one of its seats by the author, or made in one of its market
    towns. A realm's market also collects from towns of no realm and of other
    realms beyond the reach of their own markets; what comes only from them
    is ``passed_on``, with where it comes from (``passed_on_from``), not
    called the realm's export. The sea catch its coastal towns land at a
    coastal market of another realm, their own being inland, is its own
    ground's too, and so is the catch they land at home and carry inland
    when no coastal market is within reach (``carried_inland``), which no
    market collects, so none passes it on. Its suggested specialties are
    its own towns'; those that are a sea catch traded nowhere are also named
    in ``untraded_specialties``.
    """
    mine = [row for row in lore.get("markets") or [] if isinstance(row, Mapping) and row.get("realm_id") == realm_id]
    others = [row for row in lore.get("markets") or [] if isinstance(row, Mapping) and row.get("realm_id") != realm_id]
    members = realm_members(lore, realm_id)
    made, through = set(), {}
    for ours, rows in ((True, mine), (False, others)):
        for row in rows:
            for key, catch in (row.get("carried_inland") or {}).items():
                if (key in members) if members is not None else ours:
                    made.update(catch or [])
    for row in others if members is not None else ():
        landing = row.get("landing_paths") or {}
        for good in row.get("supply") or {}:
            if any(isinstance(item, Mapping) and item.get("settlement") in landing and item.get("settlement") in members
                   for item in (row.get("goods_evidence") or {}).get(good) or []):
                made.add(good)
    for row in mine:
        evidence = row.get("goods_evidence") or {}
        own = set(made_by_seat(row)) | set(market_crafts(row))
        for good in row.get("supply") or {}:
            makers = {str(item.get("settlement")) for item in evidence.get(good) or [] if isinstance(item, Mapping)}
            if members is None or good in own or makers & members:
                made.add(good)
            else:
                through.setdefault(good, set()).update(makers)
    through = {good: sources for good, sources in through.items() if good not in made}
    dear = lambda good: any((row.get("prices") or {}).get(good, {}).get("word") in ("dear", "rare")  # noqa: E731
                            and good not in (row.get("supply") or {}) for row in others)
    order = lambda good: (-GOODS.get(good, ("", "", 0))[2], good)  # noqa: E731
    exports = sorted((good for good in made if dear(good)), key=order)
    passed = sorted((good for good in through if dear(good)), key=order)[:MAX_LIST]
    imports = sorted({item["good"] for row in mine for item in row.get("buys") or []} - made - set(through), key=order)
    suggested = [item for row in mine for item in row.get("specialties") or []
                 if item.get("name") and (members is None or item.get("settlement") in members)][:MAX_LIST]
    return {"exports": [label(good) for good in exports[:MAX_LIST]],
            "passed_on": [label(good) for good in passed],
            "passed_on_from": sorted({key for good in passed for key in through[good]}),
            "imports": [label(good) for good in imports[:MAX_LIST]],
            "specialties": [str(item.get("name")) for item in suggested],
            # Of those, the sea catches no coastal market is within reach to
            # land: suggested, and not traded (``catch_note``).
            "untraded_specialties": [str(item.get("name")) for item in suggested
                                     if catch_note(lore, item) == NOT_TRADED]}


def options() -> List[Dict[str, str]]:
    """Every good, in its group's order, for the market editor's picker."""
    return [{"id": key, "label": value[0], "category": value[1],
             "category_label": CATEGORY_LABELS[value[1]]} for key, value in GOODS.items()]


def categories() -> List[Dict[str, str]]:
    return [{"id": key, "label": value} for key, value in CATEGORIES]
