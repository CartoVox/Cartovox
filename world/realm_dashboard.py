"""A realm's dashboard: its people, its harvest and its arms, its trade, and
how its speech shifts from town to town, read from the saved world.

Nothing here is saved and nothing is simulated afresh. Each part reads what
the world already holds, and says which of its figures are measured, which
are the world's own models and which are estimates made here:

* **People** (modelled): the reference residents the military reference and
  the Living History start from (world/population.py), and the settlements'
  own populations (world/settlement_population.py). Townsfolk are the people
  of the realm's settlements; the countryside is the rest.
* **Ages** (estimate): no world simulates ages. A life expectancy is set from
  the realm's own readings (:data:`LIFE_DRIVERS`: food to spare or short,
  markets, hot wet or cold country, crowded towns), a Siler mortality curve
  is scaled to give it, and the pyramid is the stable population of that
  curve growing at a rate set by the harvest (Coale and Demeny's method,
  with model rather than observed schedules).
* **Classes** (estimate): shares from the realm's townsfolk, its trade, its
  regiments and its government (:func:`classes`).
* **Grain and the army** (modelled, with one assumption): the harvest of a
  normal year is the history engine's own (world/population.py
  ``reference_population``: each worker grows ``LABOUR_YIELD`` rations, up to
  the ground's crop ceiling, world/history_capacity.py). Here the regiments
  and fleets do not farm, so their labour leaves the fields; every soldier
  and sailor eats a ration and every horse of the cavalry
  :data:`HORSE_RATIONS`. A campaign whose battles have cost the realm's
  forces men is read from its battle log (world/campaign_battles.py).
* **Trade** (modelled): every purchase the markets model records
  (world/markets.py ``buys``) between this realm's markets and towns of
  other realms, valued at the price index the buying market pays. It is an
  index of the model's cheapest routes, not money or tonnage.
* **Speech** (estimate): a wave model over a travel-time graph of the
  realm's towns. The going is the Journey Lab's on foot (world/travel.py),
  with high ground, wide rivers and the sea made dearer
  (:data:`HIGH_GROUND_M`, :data:`RIVER_M`, :data:`SEA_FACTOR`). A handful
  of sound changes, written as the Tongue studio writes a daughter
  tongue's (world/sound_changes.py), each start at one of the realm's
  larger towns and spread outward by travel time until the next town is the
  longest step away; that is where an isogloss runs. Towns that share the
  same changes speak one dialect, and the tongue's own roots are shown as
  each dialect says them.
"""
from __future__ import annotations

import hashlib
import heapq
import math
import os
import threading
from collections import OrderedDict
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

import numpy as np

from .ui_text import Figure, Joined, Text, say

SCHEMA_VERSION = 1
FORMATS = {"svg": "image/svg+xml", "png": "image/png", "pdf": "application/pdf",
           "md": "text/markdown; charset=utf-8"}
PARTS = ("people", "ages", "classes", "grain", "trade", "speech", "words")

#: A war horse kept on grain eats about as much as this many people.
HORSE_RATIONS = 2.5
#: Ground above this height is dear to cross, more so higher up.
HIGH_GROUND_M = 900.0
#: A river this wide (m) is crossed by ferry or ford, not waded; a recorded
#: road crosses it by bridge.
RIVER_M = 400.0
RIVER_DAYS = 1.0
#: A day at sea counts as this many days on foot to speech, and putting to
#: sea costs a further two days.
SEA_FACTOR = 2.5
EMBARK_DAYS = 2.0
#: A walker's day (km) on even ground (world/travel_settings.py ``foot``).
FOOT_KM_DAY = 30.0
#: The travel-time search runs on at most this many cells along either side.
MAX_CELLS = 150
MAX_TOWNS = 80
MAX_CHANGES = 6
MAX_WORDS = 8
MAX_LEDGER = 12

#: Sound changes a dialect may take, in the notation of a daughter tongue.
CHANGE_POOL = (
    "k > ch / _i", "t > s / _i", "k > ch / _e", "p > f / V_V", "t > d / V_V", "k > g / V_V",
    "s > z / V_V", "h > / #_", "s > h / #_", "a > o / _#", "u > o / _#", "e > i / _#",
    "i > e / _#", "ai > e", "au > o", "ae > e", "n > / _#", "r > l / #_", "l > r / V_V",
    "w > v", "g > y / V_V", "d > z / V_V", "b > v / V_V", "m > n / _#", "th > t", "sh > s",
    "kh > h", "o > u / _#", "a > e / _i", "ng > n",
)

#: The life expectancy at birth of a pre-industrial farming people, and
#: what moves it: each driver's most, in years.
LIFE_BASE = 30.0
LIFE_DRIVERS = {
    "food": (Text("Food to spare"), 4.0),
    "hunger": (Text("Short of food"), -6.0),
    "trade": (Text("Markets and trade"), 2.0),
    "fever": (Text("Hot, wet country (fevers)"), -5.0),
    "cold": (Text("Cold country"), -3.0),
    "towns": (Text("Crowded towns"), -4.0),
}
#: Siler hazards at the base: infancy, a constant, and old age.
SILER = (0.35, 0.9, 0.008, 0.0006, 0.085)
FEMALE_HAZARD = 0.94
BIRTH_SEX_RATIO = 1.05
AGE_BANDS = tuple((age, age + 4) for age in range(0, 80, 5)) + ((80, 100),)

CLASS_ROWS = (
    ("farmers", Text("Farmers, herders and fishers")),
    ("crafts", Text("Craftsfolk and labourers in towns")),
    ("merchants", Text("Merchants")),
    ("soldiers", Text("Soldiers and sailors")),
    ("clergy", Text("Clergy and the learned")),
    ("nobles", Text("Rulers and nobility")),
)

ESTIMATE = Text("Estimate")
PEOPLE_NOTE = Text("The world's agrarian reference residents (the same the regiments and the Living History start "
                   "from); townsfolk are its settlements' own populations, the countryside the rest.")
AGES_NOTE = Text("No world simulates ages. A life expectancy is set from the realm's own readings, a Siler "
                 "mortality curve is scaled to it, and the pyramid is the stable population of that curve.")
CLASSES_NOTE = Text("Estimated from the realm's townsfolk, trade, regiments and government; rulers and clergy "
                    "are fixed shares.")
GRAIN_NOTE = Text("The history engine's harvest of a normal year, in rations (a person's food for a year). Here "
                  "the regiments and fleets leave the fields: each soldier and sailor eats a ration and each horse "
                  "as much as {horse} people.", horse=Figure(HORSE_RATIONS, ".1f"))
TRADE_NOTE = Text("Purchases the markets model records between this realm and towns of other realms, valued at "
                  "the price index the buying market pays: an index of the cheapest routes, not money or tonnage.")
SPEECH_NOTE = Text("A wave model over the realm's towns: each sound change starts at a large town and spreads by "
                   "travel time on foot (high ground, wide rivers and the sea made dearer) until the next town is "
                   "the longest step away. Isoglosses mark where it stopped.")

_PALETTE_CHANGES = ("#8a3b1f", "#2f62a8", "#3d7a3a", "#a0712a", "#6b3fa0", "#1f7a7a")
_PALETTE_DIALECTS = ("#c0563c", "#3f74b8", "#5a9a4a", "#c89a3c", "#8a5cc0", "#2f9a9a", "#b0507a", "#707070")
PAPER = "#fbf8f1"
INK = "#2a2620"
FADED = "#6b6256"
#: The chart furniture (spines, zero lines) in the paper look.
RULE = "#9a9286"


# ---------------------------------------------------------------------------
# What the world holds about one realm
# ---------------------------------------------------------------------------

def _stable(*parts: Any) -> int:
    return int.from_bytes(hashlib.sha256("|".join(str(part) for part in parts).encode("utf-8")).digest()[:8], "big")


def _num(value: Any, default: float = 0.0) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    return number if math.isfinite(number) else default


class _Realm:
    """One realm's rows in the lore and the summary."""

    def __init__(self, world, key: str):
        self.world = world
        self.key = str(key)
        names = world.names.get("realms") or {}
        if self.key not in names:
            raise KeyError(Text("No realm of that name in this world."))
        self.name = str(names[self.key])
        try:
            self.index = int(self.key[1:]) - 1
        except ValueError:
            raise KeyError(Text("No realm of that name in this world.")) from None
        self.lore = world.lore_realm_by_fid.get(self.key) or {}
        self.id = str(self.lore.get("id") or f"realm_{self.index + 1}")
        listed = (world.lore.get("realm_settlements") or {}).get(self.id) or []
        self.members = [str(item.get("id") if isinstance(item, Mapping) else item) for item in listed]
        self.towns = [world.settlements_by_id[key] for key in self.members if key in world.settlements_by_id]


def _residents(world, realm: _Realm) -> float:
    reference = (world.lore.get("military_reference") or {}).get("population") \
        or world.summary.get("population_reference") or {}
    return _num((reference.get("realms") or {}).get(realm.id))


def _population(town: Mapping[str, Any]) -> int:
    return int(_num((town.get("data") or {}).get("population")))


def people(world, realm: _Realm) -> Dict[str, Any]:
    residents = _residents(world, realm)
    tiers = []
    labels = [("Capital", Text("Capital")), ("Regional centre", Text("Regional centres")), ("Town", Text("Towns"))]
    if any(town["tier"] == "City" for town in realm.towns):
        labels.insert(1, ("City", Text("Cities")))
    for tier, label in labels:
        rows = [town for town in realm.towns if town["tier"] == tier]
        tiers.append({"tier": tier, "label": label, "count": len(rows),
                      "people": sum(_population(town) for town in rows)})
    urban = sum(row["people"] for row in tiers)
    residents = max(residents, float(urban))
    largest = sorted(realm.towns, key=lambda town: (-_population(town), town["id"]))[:10]
    return {
        "residents": int(round(residents)), "urban": int(urban), "rural": int(round(residents - urban)),
        "urban_share": (urban / residents) if residents else 0.0, "tiers": tiers,
        "largest": [{"id": town["id"], "name": town["name"], "tier": town["tier"],
                     "population": _population(town)} for town in largest],
        "status": "modelled", "note": PEOPLE_NOTE,
    }


# ---- the harvest -----------------------------------------------------------

_FOOD: "OrderedDict[tuple, np.ndarray]" = OrderedDict()
_FOOD_LOCK = threading.Lock()


def _stamp(world_dir: str, names: Sequence[str]) -> tuple:
    out = []
    for name in names:
        try:
            info = os.stat(os.path.join(world_dir, name))
            out.append((info.st_mtime_ns, info.st_size))
        except OSError:
            out.append(None)
    return tuple(out)


def crop_ceiling(world_dir: str, radius_km: float) -> Optional[np.ndarray]:
    """Each cell's crop ceiling in rations a year (world/history_capacity.py
    ``food_density`` times the cell's area), or None for a world saved
    without the growing evidence."""
    from .decision_maps import season_weights_for
    from .flat_closer import sheet_for
    from .history_capacity import FOOD_FIELDS, FOOD_OPTIONAL_FIELDS, food_density
    from .history_ground import _cell_area_km2
    from .planar_grid import measuring
    key = (os.path.realpath(world_dir), _stamp(world_dir, ("world_data.npz", "world_config.json")))
    with _FOOD_LOCK:
        if key in _FOOD:
            return _FOOD[key]
    path = os.path.join(world_dir, "world_data.npz")
    with np.load(path, allow_pickle=False) as data:
        arrays = {name: np.asarray(data[name]) for name in (*FOOD_FIELDS, *FOOD_OPTIONAL_FIELDS) if name in data}
    with measuring(sheet_for(world_dir)):
        density, _evidence = food_density(arrays, radius_km, season_weights=season_weights_for(world_dir))
        if density is None:
            ceiling = None
        else:
            height, width = density.shape
            ceiling = density * _cell_area_km2(height, width, radius_km)
    with _FOOD_LOCK:
        _FOOD[key] = ceiling
        while len(_FOOD) > 2:
            _FOOD.popitem(last=False)
    return ceiling


def _realm_mask(world_dir: str, index: int) -> Optional[np.ndarray]:
    with np.load(os.path.join(world_dir, "world_data.npz"), allow_pickle=False) as data:
        if "realm" not in data.files:
            return None
        return (np.asarray(data["realm"]) == index) & np.asarray(data["land"], dtype=bool)


def _upkeep(soldiers: int, horses: int) -> Dict[str, int]:
    fodder = int(round(horses * HORSE_RATIONS))
    return {"rations": int(soldiers), "fodder": fodder, "total": int(soldiers) + fodder}


def _campaigns(world, realm_regiments: List[Mapping[str, Any]]) -> List[Dict[str, Any]]:
    """Each campaign whose table holds this realm's forces: what its battles
    have left of them (world/campaign_battles.py ``force_states``)."""
    if not world.campaigns or not realm_regiments:
        return []
    from .campaign_battles import force_states
    from .campaign_military import catalog
    from .regiments import total
    ids = {str(row.get("id")) for row in realm_regiments}
    try:
        sources = catalog(world.dir)["sources"]
    except (OSError, ValueError, KeyError, TypeError):
        return []
    out = []
    for campaign in world.campaigns:
        placed = sum(1 for token in campaign.get("tokens") or [] if isinstance(token, Mapping)
                     and ((token.get("military_source") or {}).get("source_id") in ids))
        try:
            states = force_states(campaign, sources)
        except (KeyError, TypeError, ValueError):
            states = {}
        touched = {key: state for key, state in states.items() if key in ids}
        if not placed and not touched:
            continue
        soldiers = horses = lost = 0
        for row in realm_regiments:
            units = row.get("units") or {}
            state = touched.get(str(row.get("id")))
            if state:
                units = {**units, **state.get("left", {})}
                lost += sum(int(number) for key, number in (state.get("lost") or {}).items()
                            if key not in ("warships", "transports"))
            soldiers += total(str(row.get("kind")), units)
            horses += int(units.get("cavalry") or 0)
        out.append({"id": str(campaign.get("id") or ""), "name": str(campaign.get("name") or ""),
                    "placed": placed, "battles": len({b for state in touched.values() for b in state["battles"]}),
                    "lost": lost, "soldiers": soldiers, "horses": horses, "upkeep": _upkeep(soldiers, horses)})
    return out[:3]


def grain(world, realm: _Realm, residents: float) -> Dict[str, Any]:
    from .population import LABOUR_YIELD
    from .regiments import of_realm
    rows = [row for row in of_realm(world.lore, realm.id) if isinstance(row, Mapping)]
    soldiers = sum(int(row.get("total") or 0) for row in rows)
    horses = sum(int((row.get("units") or {}).get("cavalry") or 0) for row in rows)
    ships = sum(int((row.get("units") or {}).get("warships") or 0) for row in rows)
    ceiling_grid = crop_ceiling(world.dir, world.radius_km)
    mask = _realm_mask(world.dir, realm.index)
    ceiling = None
    if ceiling_grid is not None and mask is not None and mask.shape == ceiling_grid.shape:
        ceiling = float(ceiling_grid[mask].sum())

    def balance(people_under_arms: int, horse_count: int) -> Dict[str, Any]:
        workers = max(residents - people_under_arms, 0.0)
        harvest = LABOUR_YIELD * workers if ceiling is None else min(LABOUR_YIELD * workers, ceiling)
        home = workers
        surplus = harvest - home
        upkeep = _upkeep(people_under_arms, horse_count)
        return {"harvest": int(round(harvest)), "home": int(round(home)), "surplus": int(round(surplus)),
                "upkeep": upkeep, "left": int(round(surplus - upkeep["total"])),
                "share": (upkeep["total"] / surplus) if surplus > 0 else None}

    value = {"ceiling": None if ceiling is None else int(round(ceiling)), "soldiers": soldiers, "horses": horses,
             "ships": ships, "labour_yield": LABOUR_YIELD, **balance(soldiers, horses),
             "regiments": [{"id": str(row.get("id")), "name": str(row.get("name") or ""), "kind": row.get("kind"),
                            "total": int(row.get("total") or 0), "station": str(row.get("station_name") or ""),
                            "authored": bool(row.get("authored"))} for row in rows],
             "status": "modelled", "note": GRAIN_NOTE}
    value["campaigns"] = []
    for row in _campaigns(world, rows):
        row.update({key: item for key, item in balance(row["soldiers"], row["horses"]).items()
                    if key in ("surplus", "left", "share")})
        value["campaigns"].append(row)
    return value


# ---- trade -----------------------------------------------------------------

def trade(world, realm: _Realm) -> Dict[str, Any]:
    from .markets import good_word
    lore = world.lore
    home: Dict[str, str] = {}
    for realm_id, rows in (lore.get("realm_settlements") or {}).items():
        for item in rows or ():
            home[str(item.get("id") if isinstance(item, Mapping) else item)] = str(realm_id)
    realm_names = {str(row.get("id")): str(row.get("name") or "") for row in lore.get("realms") or []
                   if isinstance(row, Mapping)}
    ledger: Dict[str, Dict[str, Any]] = {}

    def entry(good: str) -> Dict[str, Any]:
        return ledger.setdefault(good, {"good": good, "label": good_word(good), "exports": 0, "imports": 0,
                                        "export_value": 0.0, "import_value": 0.0, "to": set(), "from": set()})
    for market in lore.get("markets") or []:
        if not isinstance(market, Mapping):
            continue
        buyer = str(market.get("realm_id") or "")
        prices = market.get("prices") or {}
        for buy in market.get("buys") or ():
            if not isinstance(buy, Mapping) or not buy.get("good"):
                continue
            good = str(buy["good"])
            maker = home.get(str(buy.get("origin") or ""), "")
            value = _num((prices.get(good) or {}).get("price"), 1.0)
            if buyer == realm.id and maker != realm.id:
                row = entry(good)
                row["imports"] += 1
                row["import_value"] += value
                row["from"].add(realm_names.get(maker) or "")
            elif buyer != realm.id and maker == realm.id:
                row = entry(good)
                row["exports"] += 1
                row["export_value"] += value
                row["to"].add(realm_names.get(buyer) or "")
    rows = sorted(ledger.values(), key=lambda row: (-(row["export_value"] + row["import_value"]), row["good"]))
    for row in rows:
        row["to"] = sorted(name for name in row["to"] if name)
        row["from"] = sorted(name for name in row["from"] if name)
        row["export_value"] = round(row["export_value"], 2)
        row["import_value"] = round(row["import_value"], 2)
    exports = round(sum(row["export_value"] for row in rows), 2)
    imports = round(sum(row["import_value"] for row in rows), 2)
    flows = sum(row["exports"] + row["imports"] for row in rows)
    return {"rows": rows, "export_value": exports, "import_value": imports, "balance": round(exports - imports, 2),
            "flows": flows, "status": "modelled", "note": TRADE_NOTE}


# ---- ages and classes ------------------------------------------------------

def _climate(world_dir: str, mask: Optional[np.ndarray]) -> Tuple[float, float]:
    if mask is None or not mask.any():
        return 12.0, 800.0
    with np.load(os.path.join(world_dir, "world_data.npz"), allow_pickle=False) as data:
        temperature = np.asarray(data["temp_annual"], dtype=float) if "temp_annual" in data.files else None
        rain = np.asarray(data["precip_annual"], dtype=float) if "precip_annual" in data.files else None
    t = float(np.nanmean(temperature[mask])) if temperature is not None and temperature.shape == mask.shape else 12.0
    p = float(np.nanmean(rain[mask])) if rain is not None and rain.shape == mask.shape else 800.0
    return t, p


def _life_table(scale: float, female: bool = False) -> np.ndarray:
    """Survivors at each whole year 0..100 under the Siler curve times ``scale``."""
    a1, b1, a2, a3, b3 = SILER
    ages = np.arange(100) + 0.5
    hazard = scale * (a1 * np.exp(-b1 * ages) + a2 + a3 * np.exp(b3 * ages))
    if female:
        hazard = hazard * FEMALE_HAZARD
    return np.concatenate(([1.0], np.exp(-np.cumsum(hazard))))


def _e0(scale: float) -> float:
    alive = _life_table(scale)
    return float(((alive[:-1] + alive[1:]) / 2.0).sum())


def _scale_for(e0: float) -> float:
    low, high = 0.02, 30.0
    for _step in range(60):
        middle = math.sqrt(low * high)
        if _e0(middle) > e0:
            low = middle
        else:
            high = middle
    return math.sqrt(low * high)


def ages(world, realm: _Realm, *, food_ratio: float, trade_activity: float, urban_share: float) -> Dict[str, Any]:
    temperature, rain = _climate(world.dir, _realm_mask(world.dir, realm.index))
    weights = {
        "food": float(np.clip((food_ratio - 1.0) / 0.3, 0.0, 1.0)),
        "hunger": float(np.clip((1.0 - food_ratio) / 0.3, 0.0, 1.0)),
        "trade": float(np.clip(trade_activity, 0.0, 1.0)),
        "fever": float(np.clip((temperature - 20.0) / 8.0, 0.0, 1.0) * np.clip(rain / 1500.0, 0.0, 1.0)),
        "cold": float(np.clip((2.0 - temperature) / 12.0, 0.0, 1.0)),
        "towns": float(np.clip((urban_share - 0.05) / 0.25, 0.0, 1.0)),
    }
    drivers = [{"id": key, "label": LIFE_DRIVERS[key][0], "years": round(LIFE_DRIVERS[key][1] * weight, 1)}
               for key, weight in weights.items() if weight > 0.01]
    e0 = float(np.clip(LIFE_BASE + sum(row["years"] for row in drivers), 20.0, 45.0))
    growth = 0.002 + 0.006 * weights["food"] - 0.004 * weights["hunger"]
    scale = _scale_for(e0)
    years = np.arange(100) + 0.5
    stable = np.exp(-growth * years)
    shares = {}
    for sex, female in (("male", False), ("female", True)):
        alive = _life_table(scale, female)
        lived = (alive[:-1] + alive[1:]) / 2.0 * stable
        births = 1.0 / (1.0 + BIRTH_SEX_RATIO) if female else BIRTH_SEX_RATIO / (1.0 + BIRTH_SEX_RATIO)
        shares[sex] = lived * births
    total = shares["male"].sum() + shares["female"].sum()
    bands = []
    for low, high in AGE_BANDS:
        label = f"{low}+" if high >= 100 else f"{low}–{high}"
        bands.append({"label": label, "male": round(float(shares["male"][low:high + 1].sum() / total), 4),
                      "female": round(float(shares["female"][low:high + 1].sum() / total), 4)})
    under_15 = sum(row["male"] + row["female"] for row in bands[:3])
    over_60 = sum(row["male"] + row["female"] for row in bands[12:])
    return {"e0": round(e0, 1), "growth": round(growth, 4), "base": LIFE_BASE, "drivers": drivers,
            "bands": bands, "under_15": round(under_15, 3), "over_60": round(over_60, 3),
            "temperature_c": round(temperature, 1), "rain_mm": round(rain),
            "status": "estimate", "note": AGES_NOTE}


def classes(world, realm: _Realm, *, residents: float, urban_share: float, soldiers: int,
            trade_activity: float) -> Dict[str, Any]:
    from .regiments import martial_factor
    martial = martial_factor(realm.lore.get("government_type"))
    nobles = 0.012 if martial <= 1.0 else 0.018
    clergy = 0.01
    under_arms = min(soldiers / residents, 0.2) if residents else 0.0
    merchants = urban_share * (0.12 + 0.28 * float(np.clip(trade_activity, 0.0, 1.0)))
    crafts = max(urban_share - merchants, 0.0)
    farmers = max(1.0 - nobles - clergy - under_arms - merchants - crafts, 0.0)
    shares = {"farmers": farmers, "crafts": crafts, "merchants": merchants, "soldiers": under_arms,
              "clergy": clergy, "nobles": nobles}
    total = sum(shares.values()) or 1.0
    rows = [{"id": key, "label": label, "share": round(shares[key] / total, 4),
             "people": int(round(residents * shares[key] / total))} for key, label in CLASS_ROWS]
    return {"rows": rows, "status": "estimate", "note": CLASSES_NOTE,
            "assumptions": [Text("Rulers and nobility: {share}% of the people, more under a martial government.",
                                 share=Figure(nobles * 100, ".1f")),
                            Text("Clergy and the learned: {share}%.", share=Figure(clergy * 100, ".0f")),
                            Text("Merchants: an eighth of the townsfolk, up to two-fifths where trade is busy."),
                            Text("Soldiers and sailors: the regiments and fleets the realm keeps.")]}


# ---------------------------------------------------------------------------
# Speech: a travel-time graph of the towns, and the waves of change over it
# ---------------------------------------------------------------------------

def _columns(occupied: np.ndarray, width: int, wraps: bool, margin: int) -> np.ndarray:
    """The column indices a crop around ``occupied`` columns takes, across
    the seam of a wrapping world."""
    columns = np.nonzero(occupied)[0]
    if not wraps or len(columns) == 0:
        low = max(int(columns.min()) - margin, 0) if len(columns) else 0
        high = min(int(columns.max()) + margin, width - 1) if len(columns) else width - 1
        return np.arange(low, high + 1)
    gaps = np.diff(np.concatenate((columns, [columns[0] + width])))
    widest = int(np.argmax(gaps))
    start = int(columns[(widest + 1) % len(columns)])
    span = (int(columns[widest]) - start) % width + 1
    span = min(span + 2 * margin, width)
    return (start - margin + np.arange(span)) % width


def _block(values: np.ndarray, factor: int, how: str) -> np.ndarray:
    if factor == 1:
        return values
    height = -(-values.shape[0] // factor) * factor
    width = -(-values.shape[1] // factor) * factor
    padded = np.pad(values, ((0, height - values.shape[0]), (0, width - values.shape[1])), mode="edge")
    cells = padded.reshape(height // factor, factor, width // factor, factor)
    if how == "max":
        return cells.max(axis=(1, 3))
    if how == "any":
        return cells.any(axis=(1, 3))
    return cells.mean(axis=(1, 3))


class _SpeechGround:
    """The crop of the world the realm's speech is read on."""

    def __init__(self, world, realm: _Realm):
        from .travel import load_ground, mode_surface
        ground = load_ground(world.dir, "annual")
        surface = mode_surface(ground, "foot")
        grid = ground.grid
        plane = bool(getattr(grid, "plane", False))
        wraps = bool(getattr(grid, "wraps", False)) if plane else True
        inside = (np.asarray(ground.realm) == realm.index) & ground.land
        if not inside.any():
            raise KeyError(Text("This realm holds no ground on the map."))
        height, width = inside.shape
        rows = np.nonzero(inside.any(axis=1))[0]
        r0, r1 = max(int(rows.min()) - 3, 0), min(int(rows.max()) + 3, height - 1)
        cols = _columns(inside.any(axis=0), width, wraps, 3)
        factor = max(1, math.ceil(max(r1 - r0 + 1, len(cols)) / MAX_CELLS))
        take = lambda field: np.asarray(field)[r0:r1 + 1][:, cols]  # noqa: E731
        land = take(ground.land & ~ground.lakes)
        self.factor = factor
        self.r0, self.cols = r0, cols
        self.land = _block(land, factor, "mean") >= 0.5
        self.inside = _block(take(inside), factor, "mean") >= 0.5
        self.elevation = _block(take(ground.elevation), factor, "mean")
        going = take(np.where(surface["passable"], surface["cost"], np.nan))
        going = np.where(np.isfinite(going), going, 1.0)
        self.going = _block(going, factor, "mean")
        self.river = _block(take(ground.channel_width) >= RIVER_M, factor, "any") & self.land
        self.road = _block(take(ground.roads), factor, "any")
        self.shape = self.land.shape
        crop_rows = r0 + (np.arange(self.shape[0]) * factor + factor / 2.0)
        self.dy = float(grid.dlat_km) * factor
        if plane:
            self.dx = np.full(self.shape[0], float(grid.cell_km) * factor)
            self.mean_lat = 0.0
        else:
            lat = np.radians(90.0 - np.clip(crop_rows, 0, height) * 180.0 / height)
            self.dx = 2.0 * math.pi * float(ground.radius) * np.cos(lat) / width * factor
            self.mean_lat = float(np.degrees(np.mean(lat[self.inside.any(axis=1)]))) if self.inside.any() else 0.0
        # The going of each cell to speech: the walker's, dearer on high ground.
        high = np.clip((self.elevation - HIGH_GROUND_M) / 1500.0, 0.0, 2.0)
        self.cost = np.where(self.land, self.going + high, SEA_FACTOR)
        self.width = width
        self.height = height

    def cell(self, row: Any, col: Any) -> Optional[Tuple[int, int]]:
        if not isinstance(row, (int, float)) or not isinstance(col, (int, float)):
            return None
        r = (int(row) - self.r0) // self.factor
        where = np.nonzero(self.cols == int(col) % self.width)[0]
        if len(where) == 0 or not 0 <= r < self.shape[0]:
            return None
        return r, int(where[0]) // self.factor

    def step(self, a: Tuple[int, int], b: Tuple[int, int]) -> float:
        """Days to speech from one cell to its neighbour."""
        (r, c), (rr, cc) = a, b
        km = math.hypot((cc - c) * 0.5 * (self.dx[r] + self.dx[rr]), (rr - r) * self.dy)
        days = km * 0.5 * (self.cost[r, c] + self.cost[rr, cc]) / FOOT_KM_DAY
        if self.land[r, c] != self.land[rr, cc]:
            days += EMBARK_DAYS / 2.0
        if (self.river[rr, cc] and not self.river[r, c]) and not (self.road[r, c] and self.road[rr, cc]):
            days += RIVER_DAYS
        return days


_EIGHT = ((-1, -1), (-1, 0), (-1, 1), (0, -1), (0, 1), (1, -1), (1, 0), (1, 1))


def _label(ground: _SpeechGround, seeds: Sequence[Tuple[int, int]]) -> Tuple[np.ndarray, np.ndarray]:
    """Days from the nearest seed to every cell, and which seed is nearest."""
    height, width = ground.shape
    dist = np.full((height, width), np.inf)
    owner = np.full((height, width), -1, dtype=np.int32)
    heap: List[Tuple[float, int, int, int]] = []
    for index, (r, c) in enumerate(seeds):
        if owner[r, c] < 0:
            dist[r, c], owner[r, c] = 0.0, index
            heap.append((0.0, r, c, index))
    heapq.heapify(heap)
    while heap:
        d, r, c, seed = heapq.heappop(heap)
        if d > dist[r, c] or owner[r, c] != seed:
            continue
        for dr, dc in _EIGHT:
            rr, cc = r + dr, c + dc
            if not (0 <= rr < height and 0 <= cc < width):
                continue
            nd = d + ground.step((r, c), (rr, cc))
            if nd < dist[rr, cc]:
                dist[rr, cc], owner[rr, cc] = nd, seed
                heapq.heappush(heap, (nd, rr, cc, seed))
    return dist, owner


def _graph(ground: _SpeechGround, dist: np.ndarray, owner: np.ndarray, count: int) -> np.ndarray:
    """Days between every pair of seeds over the travel-time graph: seeds are
    joined where their ground meets, by the quickest way across that edge."""
    edges = np.full((count, count), np.inf)
    height, width = ground.shape
    for r in range(height):
        for c in range(width):
            a = owner[r, c]
            if a < 0:
                continue
            for dr, dc in ((0, 1), (1, 0), (1, 1), (1, -1)):
                rr, cc = r + dr, c + dc
                if not (0 <= rr < height and 0 <= cc < width):
                    continue
                b = owner[rr, cc]
                if b < 0 or b == a:
                    continue
                days = dist[r, c] + dist[rr, cc] + ground.step((r, c), (rr, cc))
                if days < edges[a, b]:
                    edges[a, b] = edges[b, a] = days
    np.fill_diagonal(edges, 0.0)
    # Every pair by the quickest chain of towns (Floyd-Warshall on a small graph).
    for k in range(count):
        edges = np.minimum(edges, edges[:, k:k + 1] + edges[k:k + 1, :])
    return edges


def _roots(spec: Mapping[str, Any]) -> List[Dict[str, Any]]:
    seen, out = set(), []
    for bank in ("stems", "prefixes", "suffixes"):
        for root in spec.get(bank) or []:
            form = str(root.get("form") or "").lower()
            meaning = str(root.get("meaning") or "").strip()
            if len(form) < 2 or not meaning or form in seen:
                continue
            seen.add(form)
            out.append({"form": form, "meaning": meaning, "was": str(root.get("was") or "")})
    return out


def _rule_text(rule: Mapping[str, Any]) -> Text:
    """A sound change in plain words (world/sound_changes.py ``describe``),
    its sides' "a vowel" and "a consonant" said in the reader's language."""
    from .sound_changes import SIDE_WORDS, describe, side_pieces
    row = describe([rule])[0]
    values = dict(row["values"])
    for side, tokens in (("after", rule["before"]), ("before", rule["after"])):
        if side in values:
            pieces = side_pieces(tokens)
            values[side] = Joined([Text(piece) if piece in SIDE_WORDS.values() else piece for piece in pieces],
                                  " + ")
    return Text(row["text"], **values)


def speech(world, realm: _Realm) -> Dict[str, Any]:
    from .sound_changes import DEFAULT_VOWELS, apply, parse, write
    language = (world.names.get("languages") or {}).get(realm.key)
    spec = world.tongue_specs.get(language) if language else None
    tongue = ((world.names.get("tongues") or {}).get(language) or {}) if language else {}
    out: Dict[str, Any] = {"tongue": {"family": language, "label": str(tongue.get("label") or language or "")},
                           "dialects": [], "changes": [], "words": [], "status": "estimate", "note": SPEECH_NOTE}
    towns = sorted(realm.towns, key=lambda town: (-_population(town), town["id"]))[:MAX_TOWNS]
    if not spec or len(towns) < 3:
        out["empty"] = (Text("This realm's tongue is not recorded.") if not spec
                        else Text("Too few towns to tell dialects apart."))
        return out
    ground = _SpeechGround(world, realm)
    cells, placed = [], []
    for town in towns:
        cell = ground.cell(town.get("row"), town.get("col"))
        if cell is not None:
            cells.append(cell)
            placed.append(town)
    if len(placed) < 3:
        out["empty"] = Text("Too few towns to tell dialects apart.")
        return out
    # Towns in one cell share it: the first holds the cell, the rest join it.
    seeds, seat = [], []
    for cell in cells:
        if cell not in seeds:
            seeds.append(cell)
        seat.append(seeds.index(cell))
    dist, owner = _label(ground, seeds)
    between = _graph(ground, dist, owner, len(seeds))
    days = between[np.ix_(seat, seat)]
    n = len(placed)

    vowels = list((spec.get("sounds") or {}).get("vowels") or DEFAULT_VOWELS)
    roots = _roots(spec)
    rng = np.random.default_rng(_stable(world.summary.get("planet", {}).get("seed"), realm.key, "speech")
                                % (2 ** 32))
    pool = [parse(text)[0][0] for text in CHANGE_POOL]
    order = rng.permutation(len(pool))
    count = int(np.clip(n // 3, 2, MAX_CHANGES))
    chosen = []
    for index in order:
        rule = pool[int(index)]
        if sum(1 for root in roots if apply(root["form"], [rule], vowels) != root["form"]) >= 2:
            chosen.append(rule)
        if len(chosen) >= count:
            break
    if not chosen:
        out["empty"] = Text("None of the sound changes a dialect might take touch this tongue's roots.")
        return out
    # Each change starts at one of the larger towns and spreads outward until
    # the next town is the longest step away.
    leaders = list(range(min(n, max(3, n // 3))))
    foci: List[int] = []
    adopted = np.zeros((n, len(chosen)), dtype=bool)
    low, high = max(1, math.ceil(0.2 * n)), max(1, min(n - 1, int(0.8 * n)))
    for i, _rule in enumerate(chosen):
        free = [town for town in leaders if town not in foci] or leaders
        focus = free[int(rng.integers(len(free)))]
        foci.append(focus)
        reach = days[focus]
        ranked = np.argsort(reach, kind="stable")
        sorted_days = np.where(np.isfinite(reach[ranked]), reach[ranked], 1e9)
        best, cut = -1.0, high
        for k in range(low, high + 1):
            gap = sorted_days[k] - sorted_days[k - 1]
            if gap > best + 1e-9:
                best, cut = gap, k
        adopted[ranked[:cut], i] = True

    bundles = {}
    for town in range(n):
        bundles.setdefault(tuple(adopted[town]), []).append(town)
    dialects = []
    for bundle, members in sorted(bundles.items(), key=lambda item: (-sum(_population(placed[t]) for t in item[1]),
                                                                       item[1][0])):
        head = placed[members[0]]
        dialects.append({"id": f"d{len(dialects) + 1}", "name": Text("Speech of {town}", town=head["name"]),
                         "town": head["name"], "changes": [i for i, on in enumerate(bundle) if on],
                         "towns": [placed[t]["id"] for t in members],
                         "people": sum(_population(placed[t]) for t in members),
                         "colour": _PALETTE_DIALECTS[len(dialects) % len(_PALETTE_DIALECTS)]})
    dialect_of = {town: d for d, row in enumerate(dialects) for town in
                  [i for i in range(n) if placed[i]["id"] in set(row["towns"])]}

    # The isoglosses on the crop: where neighbouring ground is reached
    # first from towns on either side of a change.
    town_of_seed = {}
    for town, s in enumerate(seat):
        town_of_seed.setdefault(s, town)
    cell_town = np.full(ground.shape, -1, dtype=np.int32)
    held = owner >= 0
    cell_town[held] = np.vectorize(lambda s: town_of_seed.get(int(s), -1))(owner[held])
    segments: List[List[Tuple[Tuple[float, float], Tuple[float, float], int]]] = [[] for _ in chosen]
    crossing = [[] for _ in chosen]
    tally = [{"high": 0, "river": 0, "water": 0, "open": 0} for _ in chosen]
    every_step = []
    height, width = ground.shape
    for r in range(height):
        for c in range(width):
            a = cell_town[r, c]
            for dr, dc in ((0, 1), (1, 0)):
                rr, cc = r + dr, c + dc
                if rr >= height or cc >= width:
                    continue
                b = cell_town[rr, cc]
                if a < 0 or b < 0 or not (ground.inside[r, c] or ground.inside[rr, cc]):
                    continue
                step = ground.step((r, c), (rr, cc))
                every_step.append(step)
                if a == b:
                    continue
                where = ("water" if not (ground.land[r, c] and ground.land[rr, cc]) else
                         "river" if ground.river[r, c] or ground.river[rr, cc] else
                         "high" if max(ground.elevation[r, c], ground.elevation[rr, cc]) >= HIGH_GROUND_M else
                         "open")
                line = (((c + 1, r), (c + 1, r + 1)) if dc else ((c, r + 1), (c + 1, r + 1)))
                for i in range(len(chosen)):
                    if adopted[a, i] != adopted[b, i]:
                        segments[i].append(line)
                        crossing[i].append(step)
                        tally[i][where] += 1
    typical = float(np.median(every_step)) if every_step else 1.0
    changes = []
    for i, rule in enumerate(chosen):
        length = sum(tally[i].values()) or 1
        changes.append({
            "rule": write(rule), "text": _rule_text(rule), "focus": placed[foci[i]]["name"],
            "reached": int(adopted[:, i].sum()), "towns": n,
            "colour": _PALETTE_CHANGES[i % len(_PALETTE_CHANGES)],
            "along": {key: round(value / length, 3) for key, value in tally[i].items()},
            "dearer": round(float(np.mean(crossing[i])) / typical, 2) if crossing[i] and typical > 0 else None,
        })
    scored = sorted(roots, key=lambda root: (-sum(1 for rule in chosen
                                                  if apply(root["form"], [rule], vowels) != root["form"]),
                                             _stable(root["form"], realm.key)))
    words = []
    for root in scored[:MAX_WORDS]:
        forms = {}
        for row in dialects:
            rules = [chosen[i] for i in row["changes"]]
            said = apply(root["form"], rules, vowels)
            forms[row["id"]] = said if len(said) >= 2 else root["form"]
        if len(set(forms.values())) < 2 and len(words) >= 3:
            continue
        words.append({"meaning": root["meaning"], "form": root["form"], "was": root["was"], "forms": forms})
    out.update(dialects=dialects, changes=changes, words=words, towns=n,
               cell_km=round(ground.dy, 1), typical_step_days=round(typical, 2))
    out["_map"] = {"ground": ground, "segments": segments, "cell_town": cell_town,
                   "towns": [{"cell": cells[i], "lat": 90 - (placed[i]["row"] + 0.5) * 180 / ground.height,
                              "lon": (placed[i]["col"] + 0.5) * 360 / ground.width - 180, "name": placed[i]["name"], "dialect": dialect_of.get(i, 0),
                              "capital": placed[i]["tier"] == "Capital", "population": _population(placed[i])}
                             for i in range(n)]}
    return out


# ---------------------------------------------------------------------------
# The dashboard
# ---------------------------------------------------------------------------

_KEPT: "OrderedDict[tuple, Dict[str, Any]]" = OrderedDict()
_KEPT_LOCK = threading.Lock()
_INPUTS = ("world_data.npz", "world_lore.json", "world_summary.json", "campaigns.json", "transport_source.json",
           "lexicon.json", "tongues.json", "world_config.json")


def dashboard(world_dir: str, realm_key: str, *, world=None, with_speech: bool = True) -> Dict[str, Any]:
    """The dashboard of realm ``C3`` (the gazetteer's realm key). KeyError
    when the world has no such realm. Read-only; the last few are kept while
    the files they read are unchanged."""
    key = (os.path.realpath(world_dir), _stamp(world_dir, _INPUTS), str(realm_key), bool(with_speech))
    with _KEPT_LOCK:
        if key in _KEPT:
            _KEPT.move_to_end(key)
            return _KEPT[key]
    from .gazetteer import _World
    world = world if world is not None else _World(world_dir)
    realm = _Realm(world, realm_key)
    crowd = people(world, realm)
    residents = float(crowd["residents"])
    harvest = grain(world, realm, residents)
    goods = trade(world, realm)
    activity = float(np.clip(goods["flows"] / 40.0, 0.0, 1.0))
    ratio = (harvest["harvest"] / harvest["home"]) if harvest["home"] else 1.0
    value = {
        "schema_version": SCHEMA_VERSION,
        "realm": {"key": realm.key, "id": realm.id, "name": realm.name, "capital": str(realm.lore.get("capital") or ""),
                  "government": str(realm.lore.get("government_type") or ""), "world": world.world_name},
        "people": crowd,
        "ages": ages(world, realm, food_ratio=ratio, trade_activity=activity, urban_share=crowd["urban_share"]),
        "classes": classes(world, realm, residents=residents, urban_share=crowd["urban_share"],
                           soldiers=harvest["soldiers"], trade_activity=activity),
        "grain": harvest,
        "trade": goods,
        "speech": speech(world, realm) if with_speech else None,
        "estimate": ESTIMATE,
    }
    with _KEPT_LOCK:
        _KEPT[key] = value
        while len(_KEPT) > 6:
            _KEPT.popitem(last=False)
    return value


def public(value: Mapping[str, Any]) -> Dict[str, Any]:
    """The dashboard as JSON: the map's arrays left out."""
    def clean(item):
        if isinstance(item, Mapping):
            return {key: clean(part) for key, part in item.items() if not str(key).startswith("_")}
        if isinstance(item, (list, tuple)) and not isinstance(item, str):
            return [clean(part) for part in item]
        return item
    return clean(value)


# ---------------------------------------------------------------------------
# Drawing
# ---------------------------------------------------------------------------

def _figure(width_in: float, height_in: float):
    from .climograph import new_figure
    figure = new_figure(width_in, height_in)
    figure.set_facecolor(PAPER)
    return figure


def _plain(words: Any) -> str:
    from .climograph import plain
    return plain(words)


def _wrap(text: str, width: int) -> str:
    import textwrap
    return "\n".join(textwrap.wrap(text, width)) if text else ""


def _y(figure, box, inches: float) -> float:
    """The figure height ``inches`` below the top of ``box``."""
    return box[1] + box[3] - inches / figure.get_figheight()


def _inch(figure, inches: float) -> float:
    return inches / figure.get_figheight()


def _rect(figure, box, across: float, wide: float, top_in: float, bottom_in: float):
    """An axes rectangle inside ``box``: ``across`` and ``wide`` as shares of
    its width, ``top_in`` and ``bottom_in`` inches in from its top and foot."""
    left, bottom, width, _height = box
    low = bottom + _inch(figure, bottom_in)
    return (left + across * width, low, wide * width, max(_y(figure, box, top_in) - low, _inch(figure, 0.3)))


def _title(figure, box, heading: Any, lang: str, *, estimate: bool = False) -> None:
    left, bottom, width, height = box
    figure.text(left + 0.01, _y(figure, box, 0.08), _plain(say(heading, lang)), fontsize=10.5, color=INK,
                weight="bold", va="top")
    if estimate:
        figure.text(left + width - 0.01, _y(figure, box, 0.09), _plain(say(ESTIMATE, lang).upper()),
                    fontsize=6.5, color="#8a3b1f", weight="bold", va="top", ha="right",
                    bbox={"boxstyle": "round,pad=0.25", "facecolor": "#f3e2d6", "edgecolor": "#8a3b1f",
                          "linewidth": 0.6})


def _note(figure, box, note: Any, lang: str, width_chars: int = 110) -> None:
    left, bottom, _width, _height = box
    figure.text(left + 0.01, bottom + _inch(figure, 0.04), _plain(_wrap(say(note, lang), width_chars)), fontsize=5.8,
                color=FADED, va="bottom")


def _style(axes) -> None:
    axes.set_facecolor(PAPER)
    for name, spine in axes.spines.items():
        spine.set_visible(name in ("left", "bottom"))
        spine.set_color(RULE)
        spine.set_linewidth(0.6)
    axes.tick_params(colors=INK, labelsize=6.5, length=2)


def _figure_text(number: float, lang: str, spec: str = ",.0f") -> str:
    return say(Figure(number, spec), lang)


def _compact(number: float, lang: str) -> str:
    value = abs(number)
    if value >= 1e6:
        text = say(Text("{n} M", n=Figure(number / 1e6, ".1f")), lang)
    elif value >= 1e4:
        text = say(Text("{n} k", n=Figure(number / 1e3, ".0f")), lang)
    else:
        text = _figure_text(number, lang)
    return text


def draw_people(figure, box, value, lang):
    crowd = value["people"]
    _title(figure, box, Text("Townsfolk and countryside"), lang)
    left, bottom, width, height = box
    axes = figure.add_axes((left + 0.06 * width, bottom + _inch(figure, 0.62), 0.88 * width, _inch(figure, 0.24)))
    _style(axes)
    urban, rural = crowd["urban"], crowd["rural"]
    total = max(urban + rural, 1)
    axes.barh([0], [urban], color="#8a3b1f", height=0.8)
    axes.barh([0], [rural], left=[urban], color="#c9b98f", height=0.8)
    axes.set_xlim(0, total)
    axes.set_yticks([])
    axes.set_xticks([])
    for name in ("left", "bottom"):
        axes.spines[name].set_visible(False)
    axes.text(0, 1.25, _plain(say(Text("Townsfolk {share}%", share=Figure(urban / total * 100, ".1f")), lang)),
              transform=axes.transAxes, fontsize=7, color="#8a3b1f", va="bottom")
    axes.text(1, 1.25, _plain(say(Text("Countryside {share}%", share=Figure(rural / total * 100, ".1f")), lang)),
              transform=axes.transAxes, fontsize=7, color="#6b5a2e", va="bottom", ha="right")
    lines = [say(Text("{people} people", people=Figure(crowd["residents"], ",")), lang)]
    for row in crowd["tiers"]:
        if row["count"]:
            lines.append(say(Text("{label} ({count}): {people} people", label=row["label"], count=row["count"],
                                  people=Figure(row["people"], ",")), lang))
    figure.text(left + 0.06 * width, _y(figure, box, 0.36), _plain("\n".join(lines)), fontsize=7.2, color=INK,
                va="top", linespacing=1.45)
    largest = crowd["largest"][:5]
    if largest:
        figure.text(left + 0.62 * width, _y(figure, box, 0.36),
                    _plain("\n".join([say(Text("Largest settlements"), lang)] +
                                     [f"{row['name']}  {_figure_text(row['population'], lang)}" for row in largest])),
                    fontsize=6.8, color=INK, va="top", linespacing=1.45)
    _note(figure, box, crowd["note"], lang, 70)


def draw_ages(figure, box, value, lang):
    data = value["ages"]
    _title(figure, box, Text("Age pyramid"), lang, estimate=True)
    left, bottom, width, height = box
    axes = figure.add_axes(_rect(figure, box, 0.12, 0.62, 0.4, 0.62))
    _style(axes)
    bands = data["bands"]
    y = np.arange(len(bands))
    male = [-row["male"] * 100 for row in bands]
    female = [row["female"] * 100 for row in bands]
    axes.barh(y, male, color="#3f74b8", height=0.86)
    axes.barh(y, female, color="#c0563c", height=0.86)
    reach = max(max(female), -min(male)) * 1.1
    axes.set_xlim(-reach, reach)
    axes.set_yticks(y)
    axes.set_yticklabels([row["label"] for row in bands], fontsize=5.6)
    axes.xaxis.set_major_formatter(_percent_formatter(lang))
    axes.axvline(0, color=RULE, linewidth=0.5)
    axes.text(0.02, 0.98, _plain(say(Text("Men"), lang)), transform=axes.transAxes, fontsize=6.5, color="#3f74b8",
              va="top")
    axes.text(0.98, 0.98, _plain(say(Text("Women"), lang)), transform=axes.transAxes, fontsize=6.5, color="#c0563c",
              va="top", ha="right")
    lines = [say(Text("Life expectancy at birth: {years} years", years=Figure(data["e0"], ".0f")), lang),
             say(Text("Under 15: {share}%", share=Figure(data["under_15"] * 100, ".0f")), lang),
             say(Text("Over 60: {share}%", share=Figure(data["over_60"] * 100, ".0f")), lang),
             say(Text("Starting point: {years} years", years=Figure(data["base"], ".0f")), lang)]
    lines += [f"{say(row['label'], lang)}: {'+' if row['years'] > 0 else ''}{_figure_text(row['years'], lang, '.1f')}"
              for row in data["drivers"]]
    figure.text(left + 0.77 * width, _y(figure, box, 0.4), _plain("\n".join(_wrap(line, 26) for line in lines)),
                fontsize=5.9, color=INK, va="top", linespacing=1.35)
    _note(figure, box, data["note"], lang, 70)


def _percent_formatter(lang):
    from matplotlib.ticker import FuncFormatter
    return FuncFormatter(lambda number, _p: _figure_text(abs(number), lang, ".0f") + "%")


def draw_classes(figure, box, value, lang):
    data = value["classes"]
    _title(figure, box, Text("Classes"), lang, estimate=True)
    left, bottom, width, height = box
    axes = figure.add_axes(_rect(figure, box, 0.04, 0.92, 0.36, 0.5))
    axes.set_axis_off()
    rows = data["rows"]
    colours = ("#e3d6b4", "#d6c29a", "#cdb488", "#c4b4cc", "#b4c2d4", "#dfae98")
    widest = max(math.sqrt(row["share"]) for row in rows) or 1.0
    for level, (row, colour) in enumerate(zip(rows, colours)):
        span = 0.06 + 0.9 * math.sqrt(row["share"]) / widest
        axes.add_patch(_rectangle((0.5 - span / 2, level), span, 0.84, colour))
        axes.text(0.5, level + 0.42, _plain(f"{say(row['label'], lang)} · {_figure_text(row['share'] * 100, lang, '.1f')}%"),
                  ha="center", va="center", fontsize=6.4, color=INK)
    axes.set_xlim(0, 1)
    axes.set_ylim(-0.1, len(rows))
    _note(figure, box, data["note"], lang, 70)


def _rectangle(xy, width, height, colour):
    from matplotlib.patches import Rectangle
    return Rectangle(xy, width, height, facecolor=colour, edgecolor=PAPER, linewidth=0.8)


def draw_grain(figure, box, value, lang):
    data = value["grain"]
    _title(figure, box, Text("Grain and the army"), lang)
    left, bottom, width, height = box
    axes = figure.add_axes(_rect(figure, box, 0.32, 0.6, 0.62, 0.78))
    _style(axes)
    labels = [Text("Harvest of a normal year"), Text("Eaten at home"), Text("Surplus"),
              Text("Army upkeep"), Text("Left after the army")]
    numbers = [data["harvest"], data["home"], data["surplus"], data["upkeep"]["total"], data["left"]]
    colours = ["#c89a3c", "#a68a5b", "#5a9a4a", "#8a3b1f", "#3d7a3a" if data["left"] >= 0 else "#b8322a"]
    for campaign in data.get("campaigns") or []:
        labels.append(Text("Left after {campaign}'s battles", campaign=campaign["name"] or "—"))
        numbers.append(campaign["left"])
        colours.append("#3d7a3a" if campaign["left"] >= 0 else "#b8322a")
    y = np.arange(len(numbers))[::-1]
    axes.barh(y, numbers, color=colours, height=0.7)
    axes.axvline(0, color=RULE, linewidth=0.5)
    axes.set_yticks(y)
    axes.set_yticklabels([_plain(_wrap(say(label, lang), 28)) for label in labels], fontsize=6)
    from matplotlib.ticker import FuncFormatter
    axes.xaxis.set_major_formatter(FuncFormatter(lambda number, _p: _compact(number, lang)))
    for row, number in zip(y, numbers):
        axes.text(number, row, " " + _compact(number, lang) + " ", va="center",
                  ha="left" if number >= 0 else "right", fontsize=5.8, color=INK)
    low, high = min(0, min(numbers)), max(0, max(numbers))
    axes.set_xlim(low - 0.18 * (high - low or 1), high + 0.18 * (high - low or 1))
    facts = [say(Text("Under arms: {men}, {horses} horses, {ships} warships", men=Figure(data["soldiers"], ","),
                      horses=Figure(data["horses"], ","), ships=Figure(data["ships"], ",")), lang)]
    if data.get("share") is not None:
        facts.append(say(Text("The army eats {share}% of the surplus", share=Figure(data["share"] * 100, ".0f")),
                         lang))
    elif data["surplus"] <= 0:
        facts.append(say(Text("No surplus: the realm buys or begs its bread"), lang))
    figure.text(left + 0.02 * width, _y(figure, box, 0.34), _plain("\n".join(facts)), fontsize=6.4, color=INK,
                va="top")
    _note(figure, box, data["note"], lang, 70)


def draw_trade(figure, box, value, lang):
    data = value["trade"]
    _title(figure, box, Text("Trade ledger"), lang)
    left, bottom, width, height = box
    rows = data["rows"][:MAX_LEDGER]
    axes = figure.add_axes(_rect(figure, box, 0.2, 0.62, 0.72, 0.62))
    _style(axes)
    if not rows:
        axes.set_axis_off()
        axes.text(0.5, 0.5, _plain(say(Text("No trade with other realms is recorded."), lang)), ha="center",
                  va="center", fontsize=8, color=FADED, transform=axes.transAxes)
    else:
        y = np.arange(len(rows))[::-1]
        axes.barh(y, [row["export_value"] for row in rows], color="#3d7a3a", height=0.7)
        axes.barh(y, [-row["import_value"] for row in rows], color="#b8322a", height=0.7)
        axes.axvline(0, color=RULE, linewidth=0.6)
        axes.set_yticks(y)
        axes.set_yticklabels([_plain(say(row["label"], lang)) for row in rows], fontsize=6.2)
        reach = max(max(row["export_value"], row["import_value"]) for row in rows) * 1.15 or 1.0
        axes.set_xlim(-reach, reach)
        from matplotlib.ticker import FuncFormatter
        axes.xaxis.set_major_formatter(FuncFormatter(lambda number, _p: _figure_text(abs(number), lang, ".0f")))
        axes.text(0.0, 1.02, _plain(say(Text("◀ Bought in"), lang)), transform=axes.transAxes, fontsize=6.5,
                  color="#b8322a", va="bottom")
        axes.text(1.0, 1.02, _plain(say(Text("Sold abroad ▶"), lang)), transform=axes.transAxes, fontsize=6.5,
                  color="#3d7a3a", va="bottom", ha="right")
        for row, item in zip(y, rows):
            partners = item["to"] or item["from"]
            if partners:
                axes.text(reach, row, " " + _plain(", ".join(partners[:2])) + ("…" if len(partners) > 2 else ""),
                          fontsize=5.2, color=FADED, va="center", ha="left")
    balance = data["balance"]
    words = say(Text("Sold abroad {exports} · bought in {imports} · balance {balance}",
                     exports=Figure(data["export_value"], ",.1f"), imports=Figure(data["import_value"], ",.1f"),
                     balance=Figure(balance, "+,.1f")), lang)
    figure.text(left + 0.02 * width, _y(figure, box, 0.34), _plain(words), fontsize=6.8,
                color="#3d7a3a" if balance >= 0 else "#b8322a", va="top")
    _note(figure, box, data["note"], lang, 130)


def _relief(ground) -> np.ndarray:
    """The crop's ground as colour: sea, then land by height, foreign ground faded."""
    elevation = ground.elevation
    land = ground.land
    stops = np.array([0.0, 300.0, 900.0, 1800.0, 3200.0])
    colours = np.array([[0.80, 0.86, 0.70], [0.88, 0.88, 0.70], [0.86, 0.78, 0.60], [0.74, 0.66, 0.56],
                        [0.93, 0.92, 0.90]])
    rgb = np.stack([np.interp(elevation, stops, colours[:, k]) for k in range(3)], axis=-1)
    rgb[~land] = (0.79, 0.86, 0.92)
    outside = land & ~ground.inside
    rgb[outside] = rgb[outside] * 0.45 + 0.55 * np.array((0.97, 0.96, 0.94))
    rgb[ground.river & ground.inside] = (0.45, 0.62, 0.82)
    return rgb


def _local_speech(axes, drawn, data, sheet):
    """Show the realm's existing survey on a closer frame, retaining world-cell resolution."""
    from .closer_sheets import pixels
    ground = drawn["ground"]
    row, col, valid = pixels(sheet, (ground.height, ground.width))
    # cols can cross longitude zero or the antimeridian, in travel-grid order.
    column = np.full(ground.width, -1, dtype=int)
    column[ground.cols] = np.arange(len(ground.cols)) // ground.factor
    cc = column[col]
    rr = (row - ground.r0) // ground.factor
    valid &= (rr >= 0) & (rr < ground.shape[0]) & (cc >= 0)
    rr = rr.clip(0, ground.shape[0] - 1)
    cc = cc.clip(0, ground.shape[1] - 1)
    axes.imshow(np.where(valid[..., None], _relief(ground)[rr, cc], 0.96), interpolation="nearest")
    inside = valid & ground.inside[rr, cc]
    held = drawn["cell_town"][rr, cc]
    if inside.any() and not inside.all():
        axes.contour(inside, levels=[0.5], colors=[INK], linewidths=0.8)
    towns = drawn["towns"]
    for index, change in enumerate(data["changes"]):
        adopted = np.array([index in data["dialects"][town["dialect"]]["changes"] for town in towns])
        mask = np.ma.array(adopted[held.clip(0)], mask=~inside | (held < 0))
        if mask.count() and mask.min() != mask.max():
            axes.contour(mask, levels=[0.5], colors=[change["colour"]], linewidths=1.3)
    height, width = row.shape
    for town in towns:
        lat, lon = town["lat"], town["lon"]
        fx, fy = sheet.frame.fractions(lat, lon)
        if 0 <= fx < 1 and 0 <= fy < 1 and valid[int(fy * height), int(fx * width)]:
            x, y = fx * width - 0.5, fy * height - 0.5
            axes.scatter([x], [y], s=16, marker="*" if town["capital"] else "o",
                         color=data["dialects"][town["dialect"]]["colour"], edgecolors=INK, linewidths=0.4)
            axes.annotate(_plain(town["name"]), (x, y), xytext=(3, 2), textcoords="offset points",
                          fontsize=5.6, clip_on=True)
    axes.set_xlim(-0.5, width - 0.5)
    axes.set_ylim(height - 0.5, -0.5)
    axes.set_title(_plain(sheet.name), fontsize=7, color=INK)


def draw_speech(figure, box, value, lang):
    data = value.get("speech") or {}
    _title(figure, box, Text("Dialects and isoglosses"), lang, estimate=True)
    left, bottom, width, height = box
    if data.get("empty") or not data.get("_map"):
        figure.text(left + 0.5 * width, bottom + 0.5 * height,
                    _plain(say(data.get("empty") or Text("This realm's tongue is not recorded."), lang)),
                    ha="center", va="center", fontsize=8, color=FADED)
        return
    from matplotlib.collections import LineCollection
    drawn = data["_map"]
    ground = drawn["ground"]
    axes = figure.add_axes(_rect(figure, box, 0.02, 0.62, 0.36, 0.5))
    axes.set_axis_off()
    if value.get("_speech_sheet") is not None:
        _local_speech(axes, drawn, data, value["_speech_sheet"])
    else:
        rows, cols = ground.shape
        axes.imshow(_relief(ground), extent=(0, cols, rows, 0), interpolation="nearest")
        axes.contour(np.arange(cols) + 0.5, np.arange(rows) + 0.5, ground.inside.astype(float), levels=[0.5],
                     colors=[INK], linewidths=0.9)
        counts: Dict[tuple, int] = {}
        for lines in drawn["segments"]:
            for line in lines:
                counts[line] = counts.get(line, 0) + 1
        bundled = [line for line, number in counts.items() if number >= 2]
        if bundled:
            axes.add_collection(LineCollection(bundled, colors=INK, linewidths=3.2, alpha=0.35, zorder=3))
        for i, lines in enumerate(drawn["segments"]):
            if lines:
                offset = (i - len(drawn["segments"]) / 2.0) * 0.06
                shifted = [((a[0] + offset, a[1] + offset), (b[0] + offset, b[1] + offset)) for a, b in lines]
                axes.add_collection(LineCollection(shifted, colors=data["changes"][i]["colour"], linewidths=1.3,
                                                   linestyles=("solid", (0, (3, 1.5)), (0, (1, 1)))[i % 3], zorder=4))
        dialects = data["dialects"]
        for town in drawn["towns"]:
            r, c = town["cell"]
            size = 10 + 30 * math.sqrt(town["population"] / max(1, max(t["population"] for t in drawn["towns"])))
            axes.scatter([c + 0.5], [r + 0.5], s=size * (2.2 if town["capital"] else 1.0),
                         marker="*" if town["capital"] else "o", color=dialects[town["dialect"]]["colour"],
                         edgecolors=INK, linewidths=0.4, zorder=5)
        for row in dialects:
            head = next((town for town in drawn["towns"] if town["name"] == row["town"]), None)
            if head:
                r, c = head["cell"]
                axes.text(c + 0.9, r + 0.4, _plain(row["town"]), fontsize=5.6, color=INK, zorder=6,
                          bbox={"boxstyle": "round,pad=0.15", "facecolor": PAPER, "edgecolor": "none", "alpha": 0.75})
        axes.set_xlim(0, cols)
        axes.set_ylim(rows, 0)
        axes.set_aspect(1.0 / max(math.cos(math.radians(ground.mean_lat)), 0.2))
    key_x = left + 0.66 * width
    y = _y(figure, box, 0.4)
    figure.text(key_x, y, _plain(say(Text("Tongue: {tongue}", tongue=data["tongue"]["label"]), lang)), fontsize=6.4,
                color=INK, va="top", weight="bold")
    step = _inch(figure, 0.13)
    y -= step * 1.6
    for i, change in enumerate(data["changes"]):
        along = change["along"]
        barrier = max(("high", "river", "water"), key=lambda name: along.get(name, 0))
        where = {"high": Text("high ground"), "river": Text("wide rivers"), "water": Text("the sea")}[barrier]
        figure.text(key_x, y, _plain(f"{i + 1}. {change['rule']}"), fontsize=6.4, color=change["colour"],
                    va="top", weight="bold")
        detail = [say(Text("from {town}, {reached} of {towns} towns", town=change["focus"],
                           reached=change["reached"], towns=change["towns"]), lang)]
        if along.get(barrier):
            detail.append(say(Text("{share}% of its line on {where}", share=Figure(along[barrier] * 100, ".0f"),
                                   where=where), lang))
        figure.text(key_x + 0.012, y - step, _plain(_wrap(" · ".join(detail), 44)), fontsize=5.6, color=INK,
                    va="top", linespacing=1.2)
        y -= step * 3.2
    _note(figure, box, data["note"], lang, 130)


def draw_words(figure, box, value, lang):
    data = value.get("speech") or {}
    _title(figure, box, Text("The same words across the realm"), lang, estimate=True)
    left, bottom, width, height = box
    words, dialects = data.get("words") or [], (data.get("dialects") or [])[:5]
    if not words or not dialects:
        figure.text(left + 0.5 * width, bottom + 0.5 * height,
                    _plain(say(data.get("empty") or Text("No sample words."), lang)),
                    ha="center", va="center", fontsize=8, color=FADED)
        return
    columns = [say(Text("Meaning"), lang)] + [row["town"] for row in dialects]
    widths = [0.28] + [0.72 / len(dialects)] * len(dialects)
    top = _y(figure, box, 0.36)
    step = min(_inch(figure, 0.2), (top - bottom - _inch(figure, 0.1)) / (len(words) + 1.6))
    x = left + 0.02 * width
    for column, share in zip(columns, widths):
        figure.text(x, top, _plain(_wrap(column, 14)), fontsize=6.4, weight="bold", color=INK, va="top")
        x += share * width * 0.96
    for index, word in enumerate(words):
        y = top - step * (index + 1.4)
        x = left + 0.02 * width
        figure.text(x, y, _plain(_wrap(word["meaning"], 24)), fontsize=6.2, color=FADED, va="top")
        x += widths[0] * width * 0.96
        for row in dialects:
            form = word["forms"].get(row["id"], word["form"])
            figure.text(x, y, _plain(form.capitalize()), fontsize=6.8, va="top",
                        color=row["colour"] if form != word["form"] else INK,
                        weight="bold" if form != word["form"] else "normal")
            x += widths[1] * width * 0.96


DRAWERS = {"people": draw_people, "ages": draw_ages, "classes": draw_classes, "grain": draw_grain,
           "trade": draw_trade, "speech": draw_speech, "words": draw_words}
PART_SIZES = {"people": (6.4, 2.4), "ages": (6.4, 4.0), "classes": (6.4, 3.4), "grain": (6.4, 3.6),
              "trade": (6.4, 4.2), "speech": (7.2, 5.0), "words": (6.4, 3.4)}


def _pages(value, lang) -> List[Any]:
    """The dashboard on two A4 pages."""
    pages = []
    layout = (
        (("people", (0.04, 0.70, 0.44, 0.22)), ("ages", (0.52, 0.62, 0.44, 0.30)),
         ("classes", (0.04, 0.40, 0.44, 0.28)), ("grain", (0.52, 0.30, 0.44, 0.30)),),
        (("trade", (0.04, 0.60, 0.92, 0.33)), ("speech", (0.04, 0.24, 0.92, 0.35)),
         ("words", (0.04, 0.03, 0.92, 0.20)),),
    )
    for number, boxes in enumerate(layout):
        figure = _figure(8.27, 11.69)
        realm = value["realm"]
        heading = say(Text("{realm}: realm dashboard", realm=realm["name"]), lang)
        figure.text(0.04, 0.975, _plain(heading), fontsize=15, weight="bold", color=INK, va="top")
        sub = [realm["world"]]
        if realm["capital"]:
            sub.append(say(Text("Capital {name}", name=realm["capital"]), lang))
        if realm["government"]:
            sub.append(realm["government"])
        figure.text(0.04, 0.948, _plain("  ·  ".join(sub)), fontsize=8, color=FADED, va="top")
        figure.text(0.96, 0.975, f"{number + 1} / {len(layout)}", fontsize=7, color=FADED, va="top", ha="right")
        for part, box in boxes:
            DRAWERS[part](figure, box, value, lang)
        pages.append(figure)
    return pages


# ---------------------------------------------------------------------------
# The screen look: the dashboard drawn in the reader's theme
# ---------------------------------------------------------------------------

#: The app's interface face, then the face every chart here was laid out in
#: for any character it lacks. An SVG keeps its text as text, so once the
#: dialog places it in the page the page's own Archivo draws it.
SCREEN_FONT = ["Archivo", "DejaVu Sans"]
ARCHIVO = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                       "web", "vendor", "fonts", "Archivo-Variable.ttf")
_FONT_READY = threading.Lock()
_font_registered = False


def screen_look(paper: str, ink: str, muted: str) -> Dict[str, Any]:
    """The reader's theme for one drawing: its surface, its ink and its
    secondary ink, each a ``#rrggbb`` colour the dialog read from the page.
    A dark surface lifts the paper palette's series colours toward the ink,
    which the paper look's deep reds and blues need to read on it."""
    from matplotlib.colors import to_rgb
    colours = {}
    for name, colour in (("paper", paper), ("ink", ink), ("muted", muted)):
        text = str(colour or "").strip()
        if len(text) != 7 or not text.startswith("#"):
            raise ValueError(Text("The realm dashboard's colours must be written as #rrggbb."))
        try:
            colours[name] = to_rgb(text)
        except ValueError:
            raise ValueError(Text("The realm dashboard's colours must be written as #rrggbb.")) from None
    luminance = sum(weight * channel for weight, channel in zip((0.2126, 0.7152, 0.0722), colours["paper"]))
    colours["lift"] = 0.32 if luminance < 0.4 else 0.0
    return colours


def _register_font() -> None:
    global _font_registered
    with _FONT_READY:
        if not _font_registered and os.path.exists(ARCHIVO):
            from matplotlib import font_manager
            font_manager.fontManager.addfont(ARCHIVO)
        _font_registered = True


def _restyle(figure, look: Mapping[str, Any]) -> None:
    """Redraw a paper-look figure in the reader's theme: paper becomes the
    dialog's own surface, the paper ink and grey its inks, the furniture a
    rule of the ink, and on a dark surface every other colour is lifted."""
    import numpy as np
    from matplotlib.collections import Collection
    from matplotlib.colors import to_hex, to_rgba
    from matplotlib.lines import Line2D
    from matplotlib.patches import Patch
    from matplotlib.text import Text as Label

    # Tick labels exist only once the figure has been laid out.
    figure.canvas.draw()
    paper, ink, muted, lift = look["paper"], look["ink"], look["muted"], look["lift"]
    rule = tuple(0.45 * i + 0.55 * p for i, p in zip(ink, paper))
    named = {PAPER: paper, INK: ink, FADED: muted, RULE: rule}

    def colour(value):
        if isinstance(value, str) and value.lower() == "none":
            return value
        rgba = to_rgba(value)
        if rgba[3] == 0:
            return rgba
        known = named.get(to_hex(rgba, keep_alpha=False))
        if known is not None:
            return (*known, rgba[3])
        return (*(c + (i - c) * lift for c, i in zip(rgba[:3], ink)), rgba[3])

    def colours(values):
        values = np.atleast_2d(values)
        return [colour(tuple(row)) for row in values] if values.size else values

    for surface in [figure.patch] + [axes.patch for axes in figure.axes]:
        surface.set_facecolor("none")
    for artist in figure.findobj():
        if artist is figure.patch or any(artist is axes.patch for axes in figure.axes):
            continue
        if isinstance(artist, Label):
            artist.set_color(colour(artist.get_color()))
            artist.set_fontfamily(SCREEN_FONT)
            box = artist.get_bbox_patch()
            if box is not None:
                face = box.get_facecolor()
                if to_hex(face, keep_alpha=False) in named:
                    box.set_facecolor(colour(face))
                else:
                    # A badge (Estimate): a wash of its own ink on the
                    # surface, as the app's own badges are drawn.
                    word = to_rgba(artist.get_color())
                    box.set_facecolor((*(0.85 * p + 0.15 * w for p, w in zip(paper, word[:3])), face[3]))
                box.set_edgecolor(colour(box.get_edgecolor()))
        elif isinstance(artist, Line2D):
            artist.set_color(colour(artist.get_color()))
            artist.set_markeredgecolor(colour(artist.get_markeredgecolor()))
            artist.set_markerfacecolor(colour(artist.get_markerfacecolor()))
        elif isinstance(artist, Patch):
            artist.set_facecolor(colour(artist.get_facecolor()))
            artist.set_edgecolor(colour(artist.get_edgecolor()))
        elif isinstance(artist, Collection):
            artist.set_facecolor(colours(artist.get_facecolor()))
            artist.set_edgecolor(colours(artist.get_edgecolor()))


def draw(value: Mapping[str, Any], fmt: str = "svg", *, part: Optional[str] = None, lang: str = "en",
         look: Optional[Mapping[str, Any]] = None) -> bytes:
    """The dashboard (or one ``part`` of it) as SVG, PNG or PDF. ``look``
    (:func:`screen_look`) draws one part in the reader's theme for the
    dialog; the downloads keep the paper look."""
    from .climograph import figure_bytes
    if fmt not in ("svg", "png", "pdf"):
        raise ValueError(Text("The realm dashboard downloads as SVG, PNG, PDF or Markdown."))
    if part:
        if part not in DRAWERS:
            raise ValueError(Text("Unknown part of the realm dashboard."))
        if look is not None:
            _register_font()
        figure = _figure(*PART_SIZES[part])
        DRAWERS[part](figure, (0.0, 0.0, 1.0, 1.0), value, lang)
        if look is not None:
            _restyle(figure, look)
        return figure_bytes(figure, fmt, 160.0)
    if fmt != "pdf":
        # SVG and PNG: both pages' parts on one tall sheet.
        return figure_bytes(_stack(value, lang), fmt, 120.0)
    import io
    import matplotlib
    from matplotlib.backends.backend_pdf import PdfPages
    stream = io.BytesIO()
    with matplotlib.rc_context({"pdf.fonttype": 42}):
        with PdfPages(stream, metadata={"Title": str(value["realm"]["name"]), "Creator": "CartoVox"}) as pdf:
            for figure in _pages(value, lang):
                pdf.savefig(figure, facecolor=figure.get_facecolor())
    return stream.getvalue()


def _stack(value, lang):
    """Both pages' parts on one tall sheet, for SVG and PNG."""
    figure = _figure(8.27, 23.38)
    realm = value["realm"]
    figure.text(0.04, 0.988, _plain(say(Text("{realm}: realm dashboard", realm=realm["name"]), lang)), fontsize=15,
                weight="bold", color=INK, va="top")
    figure.text(0.04, 0.975, _plain("  ·  ".join(part for part in (realm["world"], realm["capital"],
                                                                 realm["government"]) if part)),
                fontsize=8, color=FADED, va="top")
    boxes = (("people", (0.04, 0.855, 0.44, 0.11)), ("ages", (0.52, 0.815, 0.44, 0.15)),
             ("classes", (0.04, 0.705, 0.44, 0.14)), ("grain", (0.52, 0.655, 0.44, 0.15)),
             ("trade", (0.04, 0.47, 0.92, 0.17)), ("speech", (0.04, 0.12, 0.92, 0.34)),
             ("words", (0.04, 0.005, 0.92, 0.11)))
    for part, box in boxes:
        DRAWERS[part](figure, box, value, lang)
    return figure


# ---------------------------------------------------------------------------
# Words: Markdown for the download and the World Bible
# ---------------------------------------------------------------------------

def markdown(value: Mapping[str, Any], lang: str = "en", *, heading: bool = True, plain: bool = False) -> str:
    """The dashboard in words, in interface language ``lang``; ``plain``
    leaves out the emphasis, for the World Bible's text pages."""
    lines: List[str] = []
    mark = "" if plain else "*"
    realm = value["realm"]
    if heading:
        lines += [f"# {say(Text('{realm}: realm dashboard', realm=realm['name']), lang)}", ""]
    crowd = value["people"]
    lines += [f"## {say(Text('Townsfolk and countryside'), lang)}", "",
              f"- {say(Text('{people} people', people=Figure(crowd['residents'], ',')), lang)}",
              f"- {say(Text('Townsfolk {share}%', share=Figure(crowd['urban_share'] * 100, '.1f')), lang)}"]
    lines += [f"- {say(Text('{label} ({count}): {people} people', label=row['label'], count=row['count'], people=Figure(row['people'], ',')), lang)}"
              for row in crowd["tiers"] if row["count"]]
    lines += ["", f"{mark}{say(crowd['note'], lang)}{mark}", ""]
    data = value["ages"]
    lines += [f"## {say(Text('Age pyramid'), lang)} ({say(ESTIMATE, lang)})", "",
              f"- {say(Text('Life expectancy at birth: {years} years', years=Figure(data['e0'], '.0f')), lang)}",
              f"- {say(Text('Under 15: {share}%', share=Figure(data['under_15'] * 100, '.0f')), lang)}",
              f"- {say(Text('Over 60: {share}%', share=Figure(data['over_60'] * 100, '.0f')), lang)}"]
    lines += [f"- {say(row['label'], lang)}: {'+' if row['years'] > 0 else ''}{say(Figure(row['years'], '.1f'), lang)}"
              for row in data["drivers"]]
    lines += ["", f"{mark}{say(data['note'], lang)}{mark}", ""]
    data = value["classes"]
    lines += [f"## {say(Text('Classes'), lang)} ({say(ESTIMATE, lang)})", ""]
    lines += [f"- {say(row['label'], lang)}: {say(Figure(row['share'] * 100, '.1f'), lang)}% "
              f"({say(Figure(row['people'], ','), lang)})" for row in reversed(data["rows"])]
    lines += [""] + [f"- {mark}{say(line, lang)}{mark}" for line in data["assumptions"]] + [""]
    data = value["grain"]
    lines += [f"## {say(Text('Grain and the army'), lang)}", ""]
    for label, number in ((Text("Harvest of a normal year"), data["harvest"]), (Text("Eaten at home"), data["home"]),
                          (Text("Surplus"), data["surplus"]), (Text("Army upkeep"), data["upkeep"]["total"]),
                          (Text("Left after the army"), data["left"])):
        lines.append(f"- {say(label, lang)}: {say(Figure(number, ','), lang)}")
    for campaign in data.get("campaigns") or []:
        lines.append(f"- {say(Text('Left after {campaign}' + chr(39) + 's battles', campaign=campaign['name']), lang)}: "
                     f"{say(Figure(campaign['left'], ','), lang)}")
    lines.append(f"- {say(Text('Under arms: {men}, {horses} horses, {ships} warships', men=Figure(data['soldiers'], ','), horses=Figure(data['horses'], ','), ships=Figure(data['ships'], ',')), lang)}")
    lines += ["", f"{mark}{say(data['note'], lang)}{mark}", ""]
    data = value["trade"]
    lines += [f"## {say(Text('Trade ledger'), lang)}", ""]
    if not data["rows"]:
        lines.append(f"- {say(Text('No trade with other realms is recorded.'), lang)}")
    for row in data["rows"][:MAX_LEDGER]:
        parts = []
        if row["exports"]:
            parts.append(say(Text("sold abroad {value} (to {partners})", value=Figure(row["export_value"], ",.1f"),
                                  partners=", ".join(row["to"][:3]) or "—"), lang))
        if row["imports"]:
            parts.append(say(Text("bought in {value} (from {partners})", value=Figure(row["import_value"], ",.1f"),
                                  partners=", ".join(row["from"][:3]) or "—"), lang))
        lines.append(f"- {say(row['label'], lang)}: {'; '.join(parts)}")
    lines += ["", "- " + say(Text("Sold abroad {exports} · bought in {imports} · balance {balance}",
                                  exports=Figure(data["export_value"], ",.1f"),
                                  imports=Figure(data["import_value"], ",.1f"),
                                  balance=Figure(data["balance"], "+,.1f")), lang),
              "", f"{mark}{say(data['note'], lang)}{mark}", ""]
    data = value.get("speech")
    if data:
        lines += [f"## {say(Text('Dialects and isoglosses'), lang)} ({say(ESTIMATE, lang)})", ""]
        if data.get("empty"):
            lines.append(f"- {say(data['empty'], lang)}")
        for row in data.get("dialects") or []:
            lines.append(f"- {say(row['name'], lang)}: "
                         f"{say(Text('{count} towns, {people} people', count=len(row['towns']), people=Figure(row['people'], ',')), lang)}")
        for change in data.get("changes") or []:
            lines.append(f"- `{change['rule']}` — {say(change['text'], lang)} "
                         f"{say(Text('from {town}, {reached} of {towns} towns', town=change['focus'], reached=change['reached'], towns=change['towns']), lang)}")
        words, dialects = data.get("words") or [], data.get("dialects") or []
        if words and dialects:
            lines += ["", "| " + " | ".join([say(Text("Meaning"), lang)] + [row["town"] for row in dialects]) + " |",
                      "|" + "---|" * (len(dialects) + 1)]
            lines += ["| " + " | ".join([word["meaning"]] + [word["forms"].get(row["id"], word["form"])
                                                             for row in dialects]) + " |" for word in words]
        lines += ["", f"{mark}{say(data['note'], lang)}{mark}", ""]
    return "\n".join(lines).strip() + "\n"


def bible_rows(world_dir: str, lang: str = "en") -> List[Tuple[str, str]]:
    """Every realm's dashboard in words for the World Bible, without the
    speech map (one travel search per realm would hold up the book)."""
    from .gazetteer import _World
    world = _World(world_dir)
    realms = world.names.get("realms") or {}
    rows = []
    for fid in sorted(realms, key=lambda key: (len(str(key)), str(key))):
        try:
            value = dashboard(world_dir, fid, world=world, with_speech=False)
        except (KeyError, OSError, ValueError):
            continue
        rows.append((str(realms[fid]), markdown(value, lang, heading=False, plain=True)))
    return rows
