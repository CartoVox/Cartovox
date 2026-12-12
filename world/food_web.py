"""Who eats whom in each biome, and what follows if one species vanishes or arrives.

A biome's food web is read from what already lives there: the wild species of
the Species & varieties catalogue whose range (world/species_ranges.py, read
only) covers at least ``PRESENT`` of the biome, the author's own species
(world/author_species.py) and the bestiary's creatures (world/bestiary.py)
wherever their ranges reach it. Grass and herbs on land and plankton at sea
stand for the plants and algae no catalogue lists one by one.

Who eats whom comes from three places, each marked:

* ``assumed``: a short table of broad diets for the built-in species
  (``DIETS``), kept to the partners that live in the same biome. When none
  of a species' usual food lives there, it eats whatever of the right level
  does (every herbivore for a wolf, every plant for a deer);
* ``species``: the relationships the author gave their own species in the
  Species editor (eats, eaten by, host, pollinated by, spread by, depends on);
* ``authored``: links the author draws here, and assumed links they cut,
  kept in ``food_web.json``. They describe feeding for this reading only and
  never move a range: the Species editor's relationships do that.

The cascade check is a signed network estimate, not a population model. Each
species leans equally on everything it eats; losing food lowers it in
proportion, gaining food raises it by half as much, and fewer (or more)
hunters raise (or lower) it by ``PRESSURE`` shared among them. The effect is
damped at every step (``ATTENUATION``) so it fades with distance in the web,
and the result is reported as words (vanishes, falls sharply, declines,
rises, booms), never as head counts. The same web gives the same answer.
"""
from __future__ import annotations

import math
import os
import threading
from collections import OrderedDict
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

import numpy as np

from .manifest import atomic_write_json
from .ui_text import Text

FILE = "food_web.json"
MAX_LINKS = 400
MAX_BYTES = 1024 * 1024
LOCK = threading.RLock()

#: A species belongs to a biome's web when it can live on this share of it.
PRESENT = 0.1
#: How far one step of the web carries an effect.
ATTENUATION = 0.85
#: How much a species' hunters, all together, hold it down.
PRESSURE = 0.8
#: More food helps by this share of what the same loss would cost.
GAIN = 0.5
#: How much a plant leans on its pollinators and seed spreaders together.
MUTUAL = 0.3
ROUNDS = 40

LEVELS = ("producer", "decomposer", "pollinator", "herbivore", "omnivore", "predator", "parasite")
LEVEL_LABELS = {"producer": "Plant or alga", "decomposer": "Decomposer", "pollinator": "Pollinator",
                "herbivore": "Plant-eater", "omnivore": "Eats anything", "predator": "Hunter",
                "parasite": "Parasite"}
RELATIONS = ("eats", "depends_on")

#: The two stand-ins for what no catalogue lists one by one.
GROUND = "ground_cover"
PLANKTON = "plankton"
IMPLICIT = {GROUND: ("Grass and herbs", "land"), PLANKTON: ("Plankton and seaweed", "sea")}

#: Groups a biome's web holds. Crops, herds, hives and silkworms are farmed,
#: not wild, and are left to the cuisine sheet (world/foodways.py).
WILD_GROUPS = frozenset({"wild_animals", "wild_plants", "sea", "pests", "medicinal", "toxic",
                         "fungi", "parasites", "pollinators"})
PRODUCER_GROUPS = frozenset({"wild_plants", "medicinal", "toxic"})

#: Pools a diet falls back on when none of its named food lives in the biome.
POOL = {"herbivore": ("producer",), "omnivore": ("producer", "herbivore"),
        "predator": ("herbivore", "omnivore"), "parasite": ("herbivore", "omnivore", "predator"),
        "decomposer": ("producer",), "pollinator": ("producer",)}

#: Broad diets of the built-in wild species: (level, usual food). These are
#: worldbuilding analogues of real feeding, not a census of any real web.
DIETS: Dict[str, Tuple[str, Tuple[str, ...]]] = {
    # land animals
    "deer": ("herbivore", (GROUND, "berries", "oak", "birch")),
    "wolf": ("predator", ("deer", "elk", "caribou", "bison", "rabbit", "ibex", "muskox")),
    "bear": ("omnivore", ("berries", "salmon", "deer", "beaver", "oak", GROUND)),
    "bison": ("herbivore", (GROUND,)),
    "elephant": ("herbivore", (GROUND, "palm", "bamboo")),
    "great_cat": ("predator", ("deer", "monkey", "ostrich", "bison", "rabbit", "ibex", "great_ape")),
    "beaver": ("herbivore", ("birch", "swamp_cypress", "polar_willow")),
    "ibex": ("herbivore", (GROUND, "edelweiss")),
    "crocodile": ("predator", ("deer", "monkey", "bison", "eel", "shoebill")),
    "rabbit": ("herbivore", (GROUND,)),
    "elk": ("herbivore", (GROUND, "birch", "pine", "polar_willow")),
    "caribou": ("herbivore", (GROUND, "polar_willow")),
    "monkey": ("omnivore", ("palm", "berries", "bamboo", "cave_cricket")),
    "great_ape": ("herbivore", ("palm", "bamboo", "berries")),
    "ostrich": ("omnivore", (GROUND, "cave_cricket")),
    "muskox": ("herbivore", (GROUND, "polar_willow")),
    "brown_lemming": ("herbivore", (GROUND, "polar_willow")),
    "snowy_owl": ("predator", ("brown_lemming", "rock_ptarmigan", "rabbit", "pika")),
    "fennec": ("predator", ("rabbit", "cave_cricket", "desert_tortoise")),
    "desert_tortoise": ("herbivore", ("cactus", "saguaro", "welwitschia", GROUND)),
    "snow_leopard": ("predator", ("ibex", "pika", "rock_ptarmigan")),
    "pika": ("herbivore", (GROUND, "edelweiss")),
    "rock_ptarmigan": ("herbivore", ("polar_willow", GROUND)),
    "shoebill": ("predator", ("eel", "water_shrew")),
    "water_shrew": ("predator", ("mosquito", "leech", "cave_cricket")),
    "coconut_crab": ("omnivore", ("palm", "pandanus")),
    "tuatara": ("predator", ("cave_cricket", "wasp")),
    "cave_cricket": ("decomposer", ("oyster_mushroom", "glow_cap")),
    # small things
    "rat": ("omnivore", ("berries", GROUND)),
    "mosquito": ("parasite", ()),
    "flea": ("parasite", ()),
    "tick": ("parasite", ("deer", "elk", "rabbit", "bison")),
    "leech": ("parasite", ()),
    "wasp": ("predator", ("orchid_bee", "mason_bee", "hawk_moth", "cave_cricket")),
    "orchid_bee": ("pollinator", ()),
    "mason_bee": ("pollinator", ()),
    "hawk_moth": ("pollinator", ()),
    "oyster_mushroom": ("decomposer", ("oak", "birch", "pine")),
    "glow_cap": ("decomposer", ("oak", "pine", "swamp_cypress")),
    "mistletoe": ("parasite", ("oak", "birch")),
    "dodder": ("parasite", ("chamomile", "garlic", "berries", GROUND)),
    # the sea
    "coral": ("herbivore", (PLANKTON,)),
    "pearl_oyster": ("herbivore", (PLANKTON,)),
    "mollusk": ("herbivore", (PLANKTON,)),
    "deep_sea_glass_sponge": ("herbivore", (PLANKTON,)),
    "lanternfish": ("herbivore", (PLANKTON,)),
    "polar_cod": ("omnivore", (PLANKTON,)),
    "warm_water_fish": ("omnivore", (PLANKTON, "coral")),
    "murex": ("predator", ("mollusk", "pearl_oyster")),
    "crab": ("omnivore", ("mollusk", PLANKTON)),
    "cod": ("predator", ("lanternfish", "crab", "squid", "polar_cod")),
    "squid": ("predator", ("lanternfish", "crab", "warm_water_fish", "polar_cod")),
    "cephalopod": ("predator", ("crab", "mollusk", "lanternfish", "warm_water_fish")),
    "salmon": ("predator", ("lanternfish", "squid", "polar_cod")),
    "seal": ("predator", ("cod", "salmon", "polar_cod", "squid")),
    "shark": ("predator", ("seal", "ray", "cod", "squid", "warm_water_fish", "porpoise")),
    "porpoise": ("predator", ("cod", "salmon", "squid", "lanternfish")),
    "ray": ("predator", ("mollusk", "crab")),
    "eel": ("predator", ("crab", "warm_water_fish", "lanternfish", "squid")),
    "whale": ("omnivore", (PLANKTON, "lanternfish", "squid")),
    "penguin": ("predator", ("polar_cod", "lanternfish", "squid", "cod")),
    "giant_isopod": ("decomposer", ("whale", "shark", "squid")),
    "sea_pig": ("decomposer", (PLANKTON,)),
}
#: Plants a pollinator visits; grasses, conifers and bamboo are left to the wind.
FLOWERING = frozenset({"berries", "marsh_marigold", "edelweiss", "cactus", "saguaro", "welwitschia",
                       "pandanus", "palm"})
#: A fallback diet takes at most this many of the biome's commonest species.
POOL_LIMIT = 5
#: Food a decomposer or a scavenger takes from the dead: it does not thin
#: the living, so these links carry losses up the web but not hunting down.
SCAVENGERS = frozenset({"decomposer"})
#: How hard each kind of eater presses on what it eats, against the others
#: that eat the same: a parasite takes blood or sap, not lives.
HUNT_WEIGHT = {"parasite": 0.25, "omnivore": 0.6}


class Conflict(ValueError):
    pass


# ---------------------------------------------------------------------------
# Where every species lives: one reading per saved world
# ---------------------------------------------------------------------------

_CACHE: "OrderedDict[tuple, Presence]" = OrderedDict()
_CACHE_LOCK = threading.Lock()
_CACHE_SIZE = 4


class _Reading:
    """The saved fields every range reads, in the shape bestiary.suitability
    expects (world/bestiary.py ``World``), with the biogeographic realms a
    wild species' native range keeps to."""

    def __init__(self, world_dir: str):
        from .bestiary import World
        from .biogeography import read_table
        from .grid_for import is_flat, world_config
        from .planar_grid import saved_planar_grid
        from .species_ranges import OPTIONAL_FIELDS, REQUIRED_FIELDS, Habitat, saved_radius_km
        self.dir = world_dir
        config = world_config(world_dir)
        self.plane = None
        with np.load(os.path.join(world_dir, "world_data.npz"), allow_pickle=False) as data:
            # Soils are optional to a range: Habitat reads them as middling.
            fields = {name: np.asarray(data[name]) for name in (*REQUIRED_FIELDS, *OPTIONAL_FIELDS)
                      if name in data.files}
            self.realm = np.asarray(data["realm"]) if "realm" in data.files else None
            if is_flat(config):
                rows, cols = fields["land"].shape
                outline = data["flat_inside"] if "flat_inside" in data.files else None
                self.plane = saved_planar_grid(config, cols, rows, inside=outline)
        self.habitat = Habitat(fields, radius_km=saved_radius_km(world_dir), plane=self.plane,
                               realms=read_table(world_dir))
        self.biome = np.asarray(fields["biome_id"])
        self.shape = self.habitat.shape
        rows, cols = self.shape
        self.lats = 90.0 - (np.arange(rows) + 0.5) * 180.0 / rows
        self.lons = -180.0 + (np.arange(cols) + 0.5) * 360.0 / cols
        if self.plane is None:
            self.area = np.broadcast_to(np.cos(np.radians(self.lats))[:, None], self.shape)
            self.cell_km = 2 * math.pi * self.habitat.radius_km / cols
        else:
            self.area = self.plane.cell_area_km2
            self.cell_km = self.plane.cell_km
        self._places = None
        # Borrow the bestiary's geometry helpers (places, cell, within, near).
        for name in ("places", "cell", "within", "near"):
            setattr(self, name, getattr(World, name).__get__(self))


class Presence:
    """Each species' share of every biome and realm, and whether it lives at
    each settlement's cell. ``ids`` orders the rows of every table."""

    def __init__(self, ids, rows, biome_share, realm_share, town_ids, town_lives, biome_area, sea_flags):
        self.ids = list(ids)
        self.index = {key: number for number, key in enumerate(self.ids)}
        self.rows = rows
        self.biome_share = biome_share
        self.realm_share = realm_share
        self.town_index = {key: number for number, key in enumerate(town_ids)}
        self.town_lives = town_lives
        self.biome_area = biome_area
        self.sea = sea_flags

    def in_biome(self, key: str, biome: int) -> float:
        number = self.index.get(key)
        if number is None or not 0 <= biome < self.biome_share.shape[1]:
            return 0.0
        return float(self.biome_share[number, biome])

    def in_realm(self, key: str, realm: int) -> float:
        number = self.index.get(key)
        if number is None or self.realm_share is None or not 0 <= realm < self.realm_share.shape[1]:
            return 0.0
        return float(self.realm_share[number, realm])

    def at_town(self, key: str, town: str) -> bool:
        number, place = self.index.get(key), self.town_index.get(str(town))
        return number is not None and place is not None and bool(self.town_lives[number, place])


def _stamp(world_dir: str) -> tuple:
    from .freshness import stat_stamp
    return tuple(stat_stamp(os.path.join(world_dir, name))
                 for name in ("world_data.npz", "world_config.json", "bestiary.json", "world_summary.json"))


def presence(world_dir: str, *, only: frozenset[str] | None = None) -> Presence:
    """Where each wild species, author species and creature can live, read
    once per saved world and kept in memory against the files' stamps.
    A reader can ask for just the species it uses. A full web can answer
    such a request, while a partial reading must never supply a full web."""
    base = (os.path.realpath(world_dir), _stamp(world_dir))
    key = (*base, only)
    with _CACHE_LOCK:
        if only is not None and (*base, None) in _CACHE:
            key = (*base, None)
        if key in _CACHE:
            _CACHE.move_to_end(key)
            return _CACHE[key]
    value = _read_presence(world_dir, only)
    with _CACHE_LOCK:
        _CACHE[key] = value
        while len(_CACHE) > _CACHE_SIZE:
            _CACHE.popitem(last=False)
    return value


def _creature_id(creature: Mapping[str, Any]) -> str:
    return f"creature:{creature['id']}"


def _read_presence(world_dir: str, only: frozenset[str] | None = None) -> Presence:
    from . import bestiary, species_ranges
    from .settlement_context import settlement_records
    reading = _Reading(world_dir)
    habitat = reading.habitat
    authored, study = species_ranges._range_study(habitat, world_dir)
    try:
        creatures = bestiary.read(world_dir)["creatures"]
    except (OSError, ValueError):
        creatures = []
    biome = np.clip(reading.biome.astype(np.int64), 0, None)
    count = int(biome.max()) + 1 if biome.size else 1
    area = np.asarray(reading.area, dtype=np.float64)
    biome_area = np.bincount(biome.ravel(), weights=area.ravel(), minlength=count)
    realm = reading.realm
    realm_count = int(realm.max()) + 1 if realm is not None and realm.size and realm.max() >= 0 else 0
    land = habitat.land
    if realm_count:
        on_land = land & (realm >= 0)
        realm_area = np.bincount(realm[on_land].astype(np.int64), weights=area[on_land], minlength=realm_count)
    try:
        _summary, towns = settlement_records(world_dir)
    except (OSError, ValueError, KeyError, TypeError):
        towns = []
    town_ids, town_cells = [], []
    height, width = reading.shape
    for town in towns:
        try:
            row, col = int(town["row"]), int(town["col"])
        except (KeyError, TypeError, ValueError):
            continue
        if 0 <= row < height and 0 <= col < width:
            town_ids.append(str(town["id"]))
            town_cells.append((row, col))
    town_rows = np.array([cell[0] for cell in town_cells], dtype=np.int64)
    town_cols = np.array([cell[1] for cell in town_cells], dtype=np.int64)

    entries: List[Tuple[str, Dict[str, Any], np.ndarray, bool]] = []
    for row in species_ranges.MAP_SPECIES:
        if only is not None and row["id"] not in only:
            continue
        if row["group"] not in WILD_GROUPS and row["group"] not in ("crops", "livestock", "husbandry"):
            continue
        field = species_ranges._range_field(habitat, study, row, native=True)
        entries.append((row["id"], row, field >= species_ranges.LIVES, species_ranges.is_sea_species(row)))
        habitat._memo.clear()
    for row in authored:
        if only is not None and row["id"] not in only:
            continue
        record = species_ranges.author_species.habitat_row(row)
        field = species_ranges._range_field(habitat, study, record)
        entries.append((row["id"], record, field >= species_ranges.LIVES, row["domain"] == "sea"))
        habitat._memo.clear()
    for creature in creatures:
        if only is not None and _creature_id(creature) not in only:
            continue
        field = bestiary.suitability(reading, creature)
        entries.append((_creature_id(creature), {**creature, "group": "creature"},
                        field >= bestiary.IN_RANGE, False))
    ids, rows, sea_flags = [], {}, {}
    biome_share = np.zeros((len(entries), count), dtype=np.float32)
    realm_share = np.zeros((len(entries), realm_count), dtype=np.float32) if realm_count else None
    town_lives = np.zeros((len(entries), len(town_ids)), dtype=bool)
    for number, (key, row, lives, sea) in enumerate(entries):
        ids.append(key)
        rows[key] = row
        sea_flags[key] = sea
        held = np.bincount(biome[lives], weights=area[lives], minlength=count)
        biome_share[number] = np.divide(held, biome_area, out=np.zeros(count), where=biome_area > 0)
        if realm_count:
            inside = lives & land & (realm >= 0)
            held = np.bincount(realm[inside].astype(np.int64), weights=area[inside], minlength=realm_count)
            realm_share[number] = np.divide(held, realm_area, out=np.zeros(realm_count), where=realm_area > 0)
        if town_ids:
            town_lives[number] = lives[town_rows, town_cols]
    return Presence(ids, rows, biome_share, realm_share, town_ids, town_lives, biome_area, sea_flags)


# ---------------------------------------------------------------------------
# The author's own links
# ---------------------------------------------------------------------------

def _empty() -> Dict[str, Any]:
    return {"schema": 1, "revision": 0, "links": [], "cut": [], "roles": {}}


def read(world_dir: str) -> Dict[str, Any]:
    """The author's links, cut links and roles, as saved."""
    path = os.path.join(world_dir, FILE)
    if os.path.islink(path):
        raise ValueError(Text("The food web must not be a symbolic link."))
    if not os.path.exists(path):
        return _empty()
    if os.path.getsize(path) > MAX_BYTES:
        raise ValueError(Text("The food web file is too large to read."))
    from .manifest import read_json
    value = read_json(path, None)
    if not isinstance(value, Mapping) or value.get("schema") != 1 or type(value.get("revision")) is not int:
        raise ValueError(Text("The food web file could not be read."))
    return {"schema": 1, "revision": value["revision"],
            "links": [_link(row) for row in value.get("links") or []],
            "cut": [_pair(row) for row in value.get("cut") or []],
            "roles": {str(key): str(level) for key, level in (value.get("roles") or {}).items()
                      if level in LEVELS}}


def _pair(row: Any) -> Dict[str, str]:
    if not isinstance(row, Mapping) or not isinstance(row.get("source"), str) \
            or not isinstance(row.get("target"), str) or row["source"] == row["target"]:
        raise ValueError(Text("A food web link joins two different species."))
    return {"source": row["source"][:80], "target": row["target"][:80]}


def _link(row: Any) -> Dict[str, str]:
    pair = _pair(row)
    relation = row.get("relation", "eats")
    if relation not in RELATIONS:
        raise ValueError(Text("A food web link either eats or depends on its partner."))
    return {**pair, "relation": relation}


def known_ids(world_dir: str) -> set:
    """Every id a link may name: the catalogue, the author's species, the
    bestiary's creatures and the two stand-ins."""
    from . import author_species, bestiary, species_ranges
    authored, _mode = author_species.configuration(world_dir)
    try:
        creatures = bestiary.read(world_dir)["creatures"]
    except (OSError, ValueError):
        creatures = []
    return ({row["id"] for row in species_ranges.MAP_SPECIES} | {row["id"] for row in authored}
            | {_creature_id(row) for row in creatures} | set(IMPLICIT))


def update(world_dir: str, command: Mapping[str, Any]) -> Dict[str, Any]:
    """Add or remove one link, cut or restore an assumed one, or set a role.

    ``action`` is ``link`` or ``unlink`` (with ``source``, ``target`` and
    ``relation``), ``cut`` or ``restore`` (an assumed link, by ``source`` and
    ``target``), or ``role`` (``source`` and ``level``, or no level to go back
    to the assumed one). ``revision`` must be the saved one.
    """
    with LOCK:
        value = read(world_dir)
        if type(command.get("revision")) is not int or command["revision"] != value["revision"]:
            raise Conflict(Text("The food web changed in another window. Open it again to see the current links."))
        action = command.get("action")
        known = known_ids(world_dir)
        source = command.get("source")
        if source not in known:
            raise ValueError(Text("Choose a species of this world."))
        if action in ("link", "unlink", "cut", "restore"):
            if command.get("target") not in known:
                raise ValueError(Text("Choose a species of this world."))
        if action == "link":
            row = _link(command)
            if row not in value["links"]:
                if len(value["links"]) >= MAX_LINKS:
                    raise ValueError(Text("A food web holds at most {count} links of your own.", count=MAX_LINKS))
                value["links"].append(row)
            pair = _pair(command)
            value["cut"] = [item for item in value["cut"] if item != pair]
        elif action == "unlink":
            row = _link(command)
            value["links"] = [item for item in value["links"] if item != row]
        elif action == "cut":
            pair = _pair(command)
            if pair not in value["cut"]:
                if len(value["cut"]) >= MAX_LINKS:
                    raise ValueError(Text("A food web holds at most {count} links of your own.", count=MAX_LINKS))
                value["cut"].append(pair)
            value["links"] = [item for item in value["links"]
                              if (item["source"], item["target"]) != (pair["source"], pair["target"])]
        elif action == "restore":
            pair = _pair(command)
            value["cut"] = [item for item in value["cut"] if item != pair]
        elif action == "role":
            level = command.get("level")
            if level in (None, ""):
                value["roles"].pop(source, None)
            elif level in LEVELS:
                value["roles"][source] = level
            else:
                raise ValueError(Text("Choose what this species is in the food web."))
        else:
            raise ValueError(Text("Choose link, unlink, cut, restore or role."))
        value["revision"] += 1
        atomic_write_json(os.path.join(world_dir, FILE), value)
        return value


# ---------------------------------------------------------------------------
# One biome's web
# ---------------------------------------------------------------------------

def _author_level(row: Mapping[str, Any], levels: Mapping[str, str]) -> str:
    kind = row.get("kind")
    if kind == "plant":
        return "producer"
    if kind == "fungus":
        return "decomposer"
    if kind == "parasite":
        return "parasite"
    eaten = [link["target"] for link in row.get("links") or () if link["relation"] == "eats"]
    plants = sum(1 for key in eaten if levels.get(key) == "producer")
    animals = len(eaten) - plants
    if animals and plants:
        return "omnivore"
    return "predator" if animals else "herbivore"


def _level_of(key: str, row: Mapping[str, Any], roles: Mapping[str, str],
              levels: Mapping[str, str]) -> str:
    if key in roles:
        return roles[key]
    if key in IMPLICIT:
        return "producer"
    if key in DIETS:
        return DIETS[key][0]
    group = row.get("group")
    if group == "creature":
        return "predator" if int(row.get("danger") or 2) >= 3 else "omnivore"
    if group == "author_species":
        return _author_level(row, levels)
    if group in PRODUCER_GROUPS:
        return "producer"
    return "herbivore"


def _name(key: str, row: Mapping[str, Any]) -> Any:
    if key in IMPLICIT:
        return Text(IMPLICIT[key][0])
    if row.get("group") in ("author_species", "creature"):
        return str(row.get("name") or key)
    return Text(str(row.get("name") or key))


def biomes(world_dir: str) -> List[Dict[str, Any]]:
    """The biomes this world has, largest first, each with its land or sea."""
    from .biomes import BIOME_INDEX, BIOME_NAMES
    from .custom_biomes import reading as own_reading
    seen = presence(world_dir)
    water = {BIOME_INDEX[key] for key in ("ocean", "shelf", "reef", "lake") if key in BIOME_INDEX}
    total = float(seen.biome_area.sum()) or 1.0
    out = []
    for index, area in enumerate(seen.biome_area):
        if area <= 0 or index >= len(BIOME_NAMES):
            continue
        own = own_reading(index)
        out.append({"id": index, "name": own["name"] if own else Text(BIOME_NAMES[index]),
                    "sea": index in water, "share": round(float(area) / total, 4)})
    out.sort(key=lambda row: (-row["share"], row["id"]))
    return out


def _biome_is_sea(index: int) -> bool:
    from .biomes import BIOME_INDEX
    return index in {BIOME_INDEX.get(key) for key in ("ocean", "shelf", "reef")}


def web(world_dir: str, biome: int, *, extra: Optional[str] = None) -> Dict[str, Any]:
    """The species living in one biome and who eats whom among them.

    ``extra`` adds one species that does not live there (for an
    introduction), with the links it would have.
    """
    from . import author_species
    seen = presence(world_dir)
    saved = read(world_dir)
    authored, _mode = author_species.configuration(world_dir)
    if not 0 <= biome < len(seen.biome_area) or seen.biome_area[biome] <= 0:
        raise KeyError(Text("This world has none of that biome."))
    sea = _biome_is_sea(biome)
    members = [key for key in seen.ids
               if seen.rows[key].get("group") in WILD_GROUPS | {"author_species", "creature"}
               and seen.in_biome(key, biome) >= PRESENT]
    implicit = PLANKTON if sea else GROUND
    nodes: Dict[str, Dict[str, Any]] = {implicit: {"id": implicit, "name": _name(implicit, {}), "origin": "assumed",
                                                   "share": 1.0}}
    for key in members:
        row = seen.rows[key]
        origin = ("author" if row.get("group") == "author_species" else "creature"
                  if row.get("group") == "creature" else "catalogue")
        nodes[key] = {"id": key, "name": _name(key, row), "origin": origin,
                      "share": round(seen.in_biome(key, biome), 3)}
    if extra and extra not in nodes:
        row = seen.rows.get(extra) or ({} if extra in IMPLICIT else None)
        if row is None:
            raise KeyError(Text("Choose a species of this world."))
        nodes[extra] = {"id": extra, "name": _name(extra, row), "origin": "introduced",
                        "share": round(seen.in_biome(extra, biome), 3)}
    # Levels: the author's species read theirs from what they eat.
    levels: Dict[str, str] = {}
    for key in nodes:
        row = seen.rows.get(key, {})
        if row.get("group") != "author_species":
            levels[key] = _level_of(key, row, saved["roles"], levels)
    for key in nodes:
        row = seen.rows.get(key, {})
        if row.get("group") == "author_species":
            levels[key] = _level_of(key, row, saved["roles"], levels)
    for key, level in levels.items():
        nodes[key]["level"] = level
        if key in saved["roles"]:
            nodes[key]["role_authored"] = True

    links: Dict[Tuple[str, str], Dict[str, Any]] = {}

    def add(source, target, relation, origin):
        if source in nodes and target in nodes and source != target:
            links.setdefault((source, target), {"source": source, "target": target,
                                                "relation": relation, "origin": origin})

    # The author's own species first: what they said they eat or need.
    by_id = {row["id"]: row for row in authored}
    for key in nodes:
        row = by_id.get(key)
        if not row:
            continue
        for link in row["links"]:
            kind, target = link["relation"], link["target"]
            if kind == "eats":
                add(key, target, "eats", "species")
            elif kind == "eaten_by":
                add(target, key, "eats", "species")
            elif kind == "host":
                add(key, target, "eats", "species")
            elif kind == "hosts":
                add(target, key, "eats", "species")
            elif kind in ("pollinated_by", "spread_by"):
                add(key, target, "depends_on", "species")
                add(target, key, "depends_on", "species")
            elif kind == "depends_on":
                add(key, target, "depends_on", "species")
    for row in saved["links"]:
        add(row["source"], row["target"], row["relation"], "authored")
    cut = {(row["source"], row["target"]) for row in saved["cut"]}
    own_diet = {source for source, _target in links}
    for key, node in nodes.items():
        if key in own_diet and seen.rows.get(key, {}).get("group") in ("author_species", "creature"):
            continue
        level = node["level"]
        usual = [target for target in DIETS.get(key, ("", ()))[1] if target in nodes and target != key]
        if level == "pollinator":
            usual = [target for target, other in nodes.items() if target in FLOWERING
                     or seen.rows.get(target, {}).get("group") in ("medicinal", "toxic")]
        pool = ("producer",) if seen.rows.get(key, {}).get("group") == "parasites" else POOL.get(level)
        fallback = not usual and bool(pool)
        if fallback:
            usual = [target for target, other in nodes.items() if target != key and other["level"] in pool]
        if len(usual) > POOL_LIMIT and (fallback or level == "pollinator"):
            # A fallback diet keeps to the commonest few, so a flea is not
            # drawn feeding on every animal of the biome.
            usual = sorted(usual, key=lambda target: (-nodes[target]["share"], target))[:POOL_LIMIT]
        for target in usual:
            if (key, target) not in cut:
                add(key, target, "depends_on" if level == "pollinator" else "eats", "assumed")
    # A layer for drawing: plants at the bottom, each eater one above the
    # highest thing it eats (cycles stop at four).
    layer = {key: 0 for key in nodes}
    for _ in range(4):
        for row in links.values():
            if row["relation"] == "eats":
                layer[row["source"]] = max(layer[row["source"]], min(4, layer[row["target"]] + 1))
    for key, node in nodes.items():
        side = node["level"] in ("producer", "decomposer", "pollinator", "parasite")
        node["layer"] = 0 if node["level"] == "producer" else 1 if side else max(1, layer[key])
    from .biomes import BIOME_NAMES
    from .custom_biomes import reading as own_reading
    own = own_reading(biome)
    ordered = sorted(nodes.values(), key=lambda row: (row["layer"], -row["share"], str(row["name"])))
    return {"schema_version": 1, "revision": saved["revision"], "biome": biome,
            "name": own["name"] if own else Text(BIOME_NAMES[biome]) if biome < len(BIOME_NAMES) else str(biome),
            "sea": sea, "nodes": ordered,
            "links": sorted(links.values(), key=lambda row: (row["source"], row["target"])),
            "cut": [row for row in saved["cut"] if row["source"] in nodes and row["target"] in nodes],
            "levels": [{"id": level, "label": Text(LEVEL_LABELS[level])} for level in LEVELS],
            "caveat": Text("Who eats whom is read from broad diets and your own links, kept to the species "
                           "whose ranges reach this biome; it is a sketch of feeding, not a census.")}


# ---------------------------------------------------------------------------
# What follows when one species vanishes or arrives
# ---------------------------------------------------------------------------

EFFECTS = (("vanishes", -0.85), ("falls", -0.35), ("declines", -0.12))
RISES = (("booms", 0.35), ("rises", 0.12))
EFFECT_LABELS = {"gone": "Gone", "arrives": "Arrives", "vanishes": "Would vanish here",
                 "falls": "Falls sharply", "declines": "Declines", "rises": "Rises", "booms": "Booms"}


def _effect(value: float) -> Optional[str]:
    for word, line in EFFECTS:
        if value <= line:
            return word
    for word, line in RISES:
        if value >= line:
            return word
    return None


def propagate(nodes: Iterable[str], links: Sequence[Mapping[str, Any]], levels: Mapping[str, str],
              fixed: Mapping[str, float]) -> Tuple[Dict[str, float], Dict[str, List[Tuple[float, str, str]]]]:
    """Each species' change, -1 to 1, and what moved it.

    ``fixed`` holds the species removed (-1) or added (+1). Every other
    species moves by its food (bottom up) and its hunters (top down), damped
    at each step, for a fixed number of rounds; the last two rounds are
    averaged so a ringing loop settles.
    """
    nodes = list(nodes)
    food: Dict[str, List[Tuple[str, float, str]]] = {key: [] for key in nodes}
    hunters: Dict[str, List[Tuple[str, float]]] = {key: [] for key in nodes}
    for row in links:
        source, target = row["source"], row["target"]
        if source not in food or target not in food:
            continue
        if row["relation"] == "eats":
            food[source].append((target, 1.0, "food"))
            if levels.get(source) not in SCAVENGERS:
                hunters[target].append((source, HUNT_WEIGHT.get(levels.get(source), 1.0)))
        else:
            food[source].append((target, MUTUAL if levels.get(source) == "producer" else 1.0, "need"))
            if levels.get(source) == "pollinator" and levels.get(target) == "producer" \
                    and all(other != source for other, _weight, _kind in food[target]):
                # A pollinator lives on nectar; the plant it visits leans on it in turn.
                food[target].append((source, MUTUAL, "need"))
    delta = {key: float(fixed.get(key, 0.0)) for key in nodes}
    previous = dict(delta)
    reasons: Dict[str, List[Tuple[float, str, str]]] = {}
    for _step in range(ROUNDS):
        new = {}
        why: Dict[str, List[Tuple[float, str, str]]] = {}
        for key in nodes:
            if key in fixed:
                new[key] = delta[key]
                continue
            parts: List[Tuple[float, str, str]] = []
            eaten = [row for row in food[key] if row[1] >= 1.0]
            needed = [row for row in food[key] if row[1] < 1.0]
            for group, share in ((eaten, 1.0), (needed, MUTUAL)):
                for target, _weight, kind in group:
                    value = delta[target]
                    value = value if value < 0 else GAIN * value
                    parts.append((share * value / len(group), kind, target))
            pressing = sum(weight for _hunter, weight in hunters[key])
            for hunter, weight in hunters[key]:
                kind = "fed_on" if levels.get(hunter) == "parasite" else "eaten"
                parts.append((-PRESSURE * delta[hunter] * weight / pressing, kind, hunter))
            total = sum(part[0] for part in parts)
            new[key] = max(-1.0, min(1.0, ATTENUATION * total))
            why[key] = parts
        previous, delta = delta, new
        reasons = why
    settled = {key: (delta[key] + previous[key]) / 2 if key not in fixed else delta[key] for key in nodes}
    return settled, reasons


def cascade(world_dir: str, biome: int, species: str, change: str = "remove") -> Dict[str, Any]:
    """What an estimate of the web says follows if ``species`` vanished from
    the biome (``remove``) or arrived in it (``introduce``)."""
    if change not in ("remove", "introduce"):
        raise ValueError(Text("Choose whether the species vanishes or arrives."))
    shown = web(world_dir, biome, extra=species if change == "introduce" else None)
    nodes = {row["id"]: row for row in shown["nodes"]}
    if species not in nodes:
        raise KeyError(Text("That species does not live in this biome."))
    levels = {key: row["level"] for key, row in nodes.items()}
    names = {key: row["name"] for key, row in nodes.items()}
    links = shown["links"]
    result: Dict[str, Any] = {"schema_version": 1, "biome": biome, "biome_name": shown["name"],
                              "species": species, "species_name": names[species], "change": change,
                              "estimate": True}
    food = [row["target"] for row in links if row["source"] == species and row["relation"] == "eats"]
    if change == "introduce":
        share = nodes[species]["share"]
        result["habitat_share"] = share
        seen = presence(world_dir)
        if seen.rows.get(species, {}).get("group") in WILD_GROUPS and bool(seen.sea.get(species)) != shown["sea"]:
            result.update(establishes=False, changes=[], caveat=_CAVEAT, note=Text(
                "{name} lives on land and could not take hold at sea." if shown["sea"] else
                "{name} lives at sea and could not take hold on land.", name=names[species]))
            return result
        if levels[species] != "producer" and not food and not any(
                row["source"] == species for row in links):
            result.update(establishes=False, changes=[], note=Text(
                "Nothing {name} eats lives here, so it would not take hold.", name=names[species]))
            result["caveat"] = _CAVEAT
            return result
        result["establishes"] = True
        if share < PRESENT:
            result["note"] = Text("The climate here suits {name} on only {share}% of the biome; an "
                                  "introduction would need help to last.", name=names[species],
                                  share=f"{share * 100:.0f}")
    settled, reasons = propagate(nodes, links, levels, {species: -1.0 if change == "remove" else 1.0})
    changes = [{"id": species, "name": names[species], "level": levels[species],
                "effect": "gone" if change == "remove" else "arrives",
                "label": Text(EFFECT_LABELS["gone" if change == "remove" else "arrives"]),
                "score": settled[species], "why": []}]
    for key in sorted(nodes, key=lambda item: (-abs(settled[item]), str(names[item]))):
        if key == species:
            continue
        word = _effect(settled[key])
        if not word:
            continue
        parts = sorted(reasons.get(key, ()), key=lambda part: -abs(part[0]))
        sign = 1 if settled[key] > 0 else -1
        why = [_reason(kind, names[other], value, settled[other])
               for value, kind, other in parts if value * sign > 0.01][:3]
        changes.append({"id": key, "name": names[key], "level": levels[key], "effect": word,
                        "label": Text(EFFECT_LABELS[word]), "score": round(settled[key], 3), "why": why})
    result["changes"] = changes
    result["quiet"] = len(nodes) - len(changes)
    result["caveat"] = _CAVEAT
    return result


_CAVEAT = Text("An estimate from who eats whom, not a population model: each species is taken to lean "
               "equally on everything it eats, and effects fade at each step through the web.")


def _reason(kind: str, name: Any, value: float, other: float) -> Text:
    fewer = other < 0
    if kind == "food":
        return Text("loses {name}, which it eats", name=name) if fewer else Text("more {name} to eat", name=name)
    if kind == "need":
        return Text("loses {name}, which it needs", name=name) if fewer else Text("more {name} to rely on", name=name)
    if kind == "fed_on":
        return Text("fewer {name} feed on it", name=name) if fewer else Text("more {name} feed on it", name=name)
    return Text("fewer {name} eat it", name=name) if fewer else Text("more {name} eat it", name=name)


def candidates(world_dir: str, biome: int) -> List[Dict[str, Any]]:
    """Species of this world that do not live in the biome, for an
    introduction: the wild catalogue of the biome's own land or sea, the
    author's species and the creatures."""
    seen = presence(world_dir)
    sea = _biome_is_sea(biome)
    out = []
    for key in seen.ids:
        row = seen.rows[key]
        group = row.get("group")
        if group not in WILD_GROUPS | {"author_species", "creature"}:
            continue
        if group in WILD_GROUPS and bool(seen.sea.get(key)) != sea:
            continue
        if seen.in_biome(key, biome) >= PRESENT:
            continue
        out.append({"id": key, "name": _name(key, row), "share": round(seen.in_biome(key, biome), 3)})
    out.sort(key=lambda row: (str(row["name"]).casefold(), row["id"]))
    return out


def main_biome(world_dir: str, species: str) -> Optional[int]:
    """The biome a species holds the most of, for opening its web."""
    seen = presence(world_dir)
    number = seen.index.get(species)
    if number is None:
        return None
    shares = seen.biome_share[number] * (seen.biome_area > 0)
    if not shares.size or float(shares.max()) < PRESENT:
        return None
    return int(np.argmax(shares * seen.biome_area))
