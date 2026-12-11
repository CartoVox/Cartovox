"""What a biome *is like*, so the rest of the world can stop naming names.

CartoVox's biome vocabulary is two dozen Koeppen classes, and everything
downstream used to read them by name. `travel.py` asked whether a cell was
the one wetland class; `settlement.py` asked the same question again;
`fantasy.py` listed the three biomes it considered forest. That is fine for a
world with Earth's biomes and impossible for one without: an alien vocabulary
with no "wetland" raised a KeyError in six files.

The fix is not to add alien biomes beside the Terran ones. It is to notice
that none of those callers actually cares about wetlands. `travel.py` cares
that the ground is **waterlogged** and slow; `settlement.py` cares that it is
**unhealthy** to build on; `fantasy.py` cares that it is **forested** enough
to hide something. Those are traits, and a vocabulary that declares its traits
can be swapped for another that declares different ones.

So this module is the re-foundation S6b called for, done as a seam rather than
a rewrite:

* every biome declares a handful of numeric traits;
* physical consumers read traits;
* prose and cartography go on naming biomes, because a handbook describing a
  mangrove coast really is about mangroves;
* and a world records which vocabulary it used.

The Terran traits below were calibrated to reproduce the behaviour before
them exactly. Since the wetlands split into four kinds (biome model 3) they
also carry weights between 0 and 1: a marsh is softer going than dry land
but firmer than a bog, and less feverish than a swamp.
"""

from __future__ import annotations

from typing import Any, Dict, Iterable, List, Mapping, Optional

import numpy as np

SCHEMA_VERSION = 1

#: The traits a vocabulary must declare for every one of its biomes. Kept
#: small on purpose: each one exists because a real caller asked for it, and
#: a trait nobody consumes is a trait nobody maintains.
TRAITS = (
    # Standing water and soft ground: slow to cross.
    "waterlogged",
    # Standing *fresh* water that breeds fever. Distinct from waterlogged
    # because a tidal mangrove is just as soft to walk through and is
    # flushed twice a day, so it does not carry the same sickness.
    "fevered",
    # Permanent ice or bare rock at altitude: slow, exposed, unfarmable.
    "impassable_cold",
    # A standing ice sheet or cap: nobody founds a town on it, however mild
    # the summer air above a surveyed ice shelf (civilization.liveable_ground).
    "frozen",
    # Standing timber: cover, fuel, and somewhere for a story to hide.
    "forested",
    # Too dry to carry a traveller without planning for water.
    "parched",
    # Not land at all.
    "aquatic",
)

#: Traits for the Terran vocabulary. Every value is either 0 or 1 because the
#: behaviour being reproduced was a set membership test; a vocabulary is free
#: to use the range in between, and consumers already read them as weights.
TERRAN_TRAITS: Dict[str, Dict[str, float]] = {
    "ocean":            {"aquatic": 1.0},
    "shelf":            {"aquatic": 1.0},
    "reef":             {"aquatic": 1.0},
    "lake":             {"aquatic": 1.0},
    "salt_pan":         {"parched": 1.0},
    "ice_cap":          {"impassable_cold": 1.0, "frozen": 1.0},
    "polar_desert":     {"parched": 1.0},
    "tundra":           {},
    "alpine":           {"impassable_cold": 1.0},
    "taiga":            {"forested": 1.0},
    "cold_steppe":      {},
    "cold_desert":      {"parched": 1.0},
    "temperate_forest": {"forested": 1.0},
    "temperate_rain":   {"forested": 1.0},
    "temperate_grass":  {},
    "mediterranean":    {},
    "hot_desert":       {"parched": 1.0},
    "semi_arid":        {"parched": 1.0},
    "savanna":          {},
    "monsoon_forest":   {},
    "tropical_rain":    {},
    "marsh":            {"waterlogged": 0.8, "fevered": 0.6},
    "mangrove":         {"waterlogged": 1.0},
    # Forest standing in warm fresh water: the worst ground there is to
    # cross or to live beside.
    "swamp":            {"waterlogged": 1.0, "fevered": 1.0, "forested": 1.0},
    # A quaking peat surface is as slow as any swamp, but acid, cold and
    # rain-fed: it breeds no fever, it simply grows nothing a farmer wants.
    "bog":              {"waterlogged": 1.0},
    # Flushed by every tide, like the mangrove, and firm enough on its
    # upper turf to graze.
    "salt_marsh":       {"waterlogged": 0.7},
    "sand_dunes":       {"parched": 1.0},
    "tall_grass_prairie": {},
    "short_grass_prairie": {},
    "montane_grassland": {},
    "flooded_grassland": {"waterlogged": 0.6, "fevered": 0.3},
    # Paved stone: dry underfoot, nothing grows, nothing to cross but streets.
    "built_ground": {},
    # An author's own biomes take their host's traits when a world puts them
    # in the table (world/custom_biomes.py); an empty slot has none.
    **{f"custom_{number}": {} for number in range(1, 13)},
}

#: What a road out of each biome carries to market. Prose rather than physics,
#: so it stays keyed by name and simply has no entry for a biome that trades
#: in something nobody has thought of a phrase for. Only what the ground
#: gives: a dossier reads it as "The land gives", and a craft such as
#: charcoal is made at a market, not given by the land.
TERRAN_TRADE_GOODS: Dict[str, str] = {
    "temperate_forest": "timber and woodland herbs",
    "temperate_grass": "grain, wool and livestock",
    "tall_grass_prairie": "grain, fodder and livestock",
    "short_grass_prairie": "wool, hides and livestock",
    "montane_grassland": "wool, mountain herbs and livestock",
    "flooded_grassland": "seasonal pasture, fish and reeds",
    "mediterranean": "wine, oil and dried fruit",
    "savanna": "hides, livestock and hardy grains",
    "tropical_rain": "hardwoods, dyes and spices",
    "taiga": "furs, resin and softwood timber",
    "marsh": "reeds for thatch, eels and wildfowl",
    "swamp": "rot-proof timber, fish and hides",
    "bog": "cut peat, bog iron and furs",
    "salt_marsh": "salt, samphire and marsh-fattened sheep",
}

TERRAN_VOCABULARY = "terran"


class Vocabulary:
    """One biome vocabulary: its keys, its names, and their traits."""

    __slots__ = ("name", "keys", "labels", "traits", "trade_goods")

    def __init__(self, name: str, keys: Iterable[str],
                 labels: Iterable[str] = (),
                 traits: Mapping[str, Mapping[str, float]] = None,
                 trade_goods: Mapping[str, str] = None):
        self.name = str(name)
        self.keys = list(keys)
        labels = list(labels)
        self.labels = labels if len(labels) == len(self.keys) else list(self.keys)
        declared = dict(traits or {})
        self.traits = {key: {trait: float(declared.get(key, {}).get(trait, 0.0))
                             for trait in TRAITS}
                       for key in self.keys}
        self.trade_goods = dict(trade_goods or {})

    def index(self, key: str) -> int:
        return self.keys.index(key)

    def trait_array(self, trait: str) -> np.ndarray:
        """Trait value per biome id, for indexing straight by a biome map."""
        if trait not in TRAITS:
            raise KeyError(f"Unknown biome trait {trait!r}")
        return np.array([self.traits[key][trait] for key in self.keys],
                        dtype=float)

    def mask(self, biome_id: np.ndarray, trait: str,
             threshold: float = 0.5) -> np.ndarray:
        """Cells whose biome carries `trait` at or above `threshold`."""
        values = self.trait_array(trait)
        index = np.clip(np.asarray(biome_id, dtype=int), 0, len(values) - 1)
        return values[index] >= float(threshold)

    def weight(self, biome_id: np.ndarray, trait: str) -> np.ndarray:
        """Trait value per cell, as a weight rather than a set membership."""
        values = self.trait_array(trait)
        index = np.clip(np.asarray(biome_id, dtype=int), 0, len(values) - 1)
        return values[index]

    def goods_for(self, biome_id: int) -> Optional[str]:
        if 0 <= int(biome_id) < len(self.keys):
            return self.trade_goods.get(self.keys[int(biome_id)])
        return None

    def describe(self) -> Dict[str, Any]:
        return {
            "schema_version": SCHEMA_VERSION,
            "name": self.name,
            "biome_count": len(self.keys),
            "biomes": [{"key": key, "label": label,
                        "traits": {trait: value
                                   for trait, value in self.traits[key].items()
                                   if value}}
                       for key, label in zip(self.keys, self.labels)],
        }


def terran_vocabulary() -> Vocabulary:
    """The vocabulary CartoVox has always used (an author's biomes' slots
    as placeholders: `get_vocabulary` fills them for the world at work)."""
    from .biomes import GENERATED_BIOMES
    return Vocabulary(TERRAN_VOCABULARY, [row[0] for row in GENERATED_BIOMES],
                      [row[1] for row in GENERATED_BIOMES], TERRAN_TRAITS, TERRAN_TRADE_GOODS)


_REGISTRY: Dict[str, Vocabulary] = {}


def register(vocabulary: Vocabulary) -> Vocabulary:
    """Make a vocabulary available by name.

    This is the seam an extension uses: a user vocabulary registered here is
    selectable from config without any of it living in this repository.
    """
    _REGISTRY[vocabulary.name] = vocabulary
    return vocabulary


def get_vocabulary(name: str = TERRAN_VOCABULARY) -> Vocabulary:
    """The named vocabulary, falling back to Terran.

    Falling back rather than raising: a world whose vocabulary has since been
    uninstalled should still open, with its biome ids read against the
    default and a reader told what happened by `available()`.
    """
    name = str(name or TERRAN_VOCABULARY)
    if name == TERRAN_VOCABULARY:
        if TERRAN_VOCABULARY not in _REGISTRY:
            register(terran_vocabulary())
        base = _REGISTRY[TERRAN_VOCABULARY]
        # The world at work reads its own biomes' slots (world/custom_biomes.py).
        from .custom_biomes import current
        table = current()
        if not table.specs:
            return base
        return table.derived(f"terran_vocabulary:{id(base)}",
                             lambda held: _with_own_biomes(base, held))
    return _REGISTRY.get(name) or get_vocabulary(TERRAN_VOCABULARY)


def _with_own_biomes(base: Vocabulary, table) -> Vocabulary:
    """The Terran vocabulary for a world with biomes of its own: each slot
    has its biome's name and its host's traits and trade goods, so travel
    and settlements read an author's forest as forest."""
    from .custom_biomes import SLOT_KEYS
    from .biomes import BIOME_INDEX
    vocabulary = Vocabulary(base.name, base.keys, base.labels, base.traits, base.trade_goods)
    for key in SLOT_KEYS:
        index = BIOME_INDEX[key]
        if index >= len(vocabulary.keys):
            continue
        host = table.biomes[int(table.hosts[index])][0]
        vocabulary.labels[index] = table.names[index]
        vocabulary.traits[key] = dict(vocabulary.traits.get(host) or {
            trait: 0.0 for trait in TRAITS})
        goods = TERRAN_TRADE_GOODS.get(host)
        if host != key and goods:
            vocabulary.trade_goods[key] = goods
        else:
            vocabulary.trade_goods.pop(key, None)
    return vocabulary


def available() -> List[str]:
    get_vocabulary(TERRAN_VOCABULARY)
    return sorted(_REGISTRY)


def validate(vocabulary: Vocabulary) -> List[str]:
    """Complaints about a vocabulary, or an empty list if it is usable."""
    problems = []
    if not vocabulary.keys:
        problems.append("a vocabulary needs at least one biome")
    if len(set(vocabulary.keys)) != len(vocabulary.keys):
        problems.append("biome keys must be unique")
    if not any(vocabulary.traits[key]["aquatic"] for key in vocabulary.keys):
        problems.append("no biome is marked aquatic; water would read as land")
    for key in vocabulary.keys:
        for trait, value in vocabulary.traits[key].items():
            if not 0.0 <= value <= 1.0:
                problems.append(f"{key}.{trait} is outside 0 to 1")
    return problems
