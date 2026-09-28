"""Armies: each realm's regiments and fleets, where they stand and what they are.

A world does not simulate war, so these are suggestions sized from what it
does know. A realm keeps about one in a hundred of its people under arms --
more under a warlord, fewer under merchants -- and its people are reckoned
from its towns: a capital, a regional centre and a town each stand for a
measure of townsfolk, and the countryside feeds five times as many.
Regiments stand at the capital and at every provincial seat; a realm with
ports keeps a fleet at its greatest one (two, with many ports). What an army
is made of follows its realm's ground: open grassland and desert breed
horsemen, forest and mountain bowmen and foot. Words in its culture's
military ("horse archers", "pikes", "siege engines") tip the balance.

An author's changes are lore overrides (``regiments``: ``edits`` by id --
name, station, units and notes -- and regiments ``added`` and ``removed``),
applied after every rename like any canon edit. A regiment's id is its
realm's and its station's, so an edit holds while the regiment stands there.
"""
from __future__ import annotations

import re
from typing import Any, Dict, Iterable, List, Mapping, Optional

KINDS = ("army", "fleet")
ARMS = ("infantry", "archers", "cavalry", "siege")
NAVAL = ("warships", "transports", "marines")
UNITS = {"army": ARMS, "fleet": NAVAL}
WORDS = {"infantry": "foot", "archers": "archers", "cavalry": "horse", "siege": "siege crews",
         "warships": "warships", "transports": "transports", "marines": "marines"}
#: How many townsfolk a capital, a regional centre and a town stand for.
TOWNSFOLK = (60_000, 20_000, 6_000)
COUNTRYSIDE = 5.0          # country people for every townsman
UNDER_ARMS = 0.01          # the share of its people a realm keeps under arms
FLEET_SHARE = 0.15         # of those, the share at sea when it has ports
MIN_REGIMENT = 200
MAX_UNITS = 1_000_000
NAME_LIMIT = 120
NOTES_LIMIT = 2000
MAX_ADDED = 200
MAX_EDITS = 2000

_MARTIAL = ("warlord", "horde", "khan", "military", "junta", "martial", "legion", "stratocra", "war ")
_MERCANTILE = ("merchant", "republic", "league", "guild", "estates", "council", "trade")
_OPEN = ("grassland", "savanna", "steppe", "desert", "shrubland", "tundra")
_CLOSED = ("forest", "taiga", "alpine", "rainforest", "wetland", "marsh", "swamp",
           "bog", "jungle")
_CULTURE_WORDS = (
    (("horse", "cavalry", "rider", "mounted", "camel", "chariot"), "cavalry", 1.6),
    (("bow", "archer", "arrow", "sling", "javelin"), "archers", 1.6),
    (("spear", "pike", "shield", "foot", "phalanx", "infantry", "sword"), "infantry", 1.3),
    (("siege", "engine", "catapult", "trebuchet", "ballista", "cannon"), "siege", 2.0),
)
_TEMPLATES = {"infantry": "{} Foot", "archers": "{} Bowmen", "cavalry": "{} Horse", "siege": "{} Foot"}


# ---------------------------------------------------------------------------
# What a realm fields
# ---------------------------------------------------------------------------

def _share(biomes: Iterable[Mapping[str, Any]], words) -> float:
    total = 0.0
    for row in biomes or []:
        name = str(row.get("biome") or "").lower()
        if any(word in name for word in words):
            total += float(row.get("share_pct") or 0.0)
    return min(1.0, total / 100.0)


def composition(biomes: Iterable[Mapping[str, Any]] = (), military: Any = "") -> Dict[str, float]:
    """The share of an army each arm makes up, from the ground and the culture."""
    biomes = list(biomes or [])
    open_ground, closed = _share(biomes, _OPEN), _share(biomes, _CLOSED)
    mix = {"infantry": 0.55 + 0.1 * closed, "archers": 0.2 + 0.15 * closed,
           "cavalry": max(0.03, 0.15 + 0.3 * open_ground - 0.08 * closed), "siege": 0.03}
    text = str(military or "").lower()
    for words, arm, factor in _CULTURE_WORDS:
        if any(word in text for word in words):
            mix[arm] *= factor
    total = sum(mix.values())
    return {arm: mix[arm] / total for arm in ARMS}


def martial_factor(government: Any) -> float:
    text = f" {str(government or '').lower()} "
    if any(word in text for word in _MARTIAL):
        return 1.6
    if any(word in text for word in _MERCANTILE):
        return 0.7
    return 1.0


def _round(value: float, step: int = 10) -> int:
    return int(round(value / step)) * step


def _split(total: int, mix: Mapping[str, float]) -> Dict[str, int]:
    units = {arm: _round(total * share) for arm, share in mix.items()}
    return {arm: count for arm, count in units.items()}


def generated(lore: Mapping[str, Any], summary: Mapping[str, Any], realm_settlements: Mapping[str, List[str]],
              names: Optional[Mapping[str, Any]] = None) -> List[Dict[str, Any]]:
    """Every realm's regiments and fleets, as the world would suggest them.

    ``realm_settlements`` maps a lore realm id to the ids of the settlements
    on its ground (``provinces.json`` records it for every realm).
    """
    from .provinces import settlements as all_settlements
    places = {row["id"]: row for row in all_settlements(summary, names)}
    ports = {f"{prefix}{index}" for prefix, key in (("C", "cradles"), ("s", "secondary_centres"), ("t", "towns"))
             for index, row in enumerate(summary.get(key) or [], 1)
             if isinstance(row, Mapping) and row.get("port")}
    geography = summary.get("realm_geography") or {}
    cultures = {str(row.get("id")): row for row in lore.get("cultures") or [] if isinstance(row, Mapping)}
    provinces_by_realm: Dict[str, List[Mapping[str, Any]]] = {}
    for row in lore.get("provinces") or []:
        if isinstance(row, Mapping):
            provinces_by_realm.setdefault(str(row.get("realm_id")), []).append(row)
    out: List[Dict[str, Any]] = []
    for realm in lore.get("realms") or []:
        if not isinstance(realm, Mapping) or not realm.get("id"):
            continue
        realm_id = str(realm["id"])
        held = [places[key] for key in realm_settlements.get(realm_id) or [] if key in places]
        if not held:
            continue
        people = COUNTRYSIDE * sum(TOWNSFOLK[min(row["tier"], 2)] * (0.6 + 0.8 * min(1.0, max(0.0, row["score"])))
                                   for row in held)
        under_arms = people * UNDER_ARMS * martial_factor(realm.get("government_type"))
        # The capital is the one the realm's provinces are seated from, where
        # it is divided, so its guard and its capital province agree.
        seat_of_capital = next((row.get("seat_id") for row in provinces_by_realm.get(realm_id) or []
                                if row.get("capital")), None)
        capital = places.get(seat_of_capital) if seat_of_capital in {row["id"] for row in held} else None
        capital = capital or _capital(held, realm)
        harbours = sorted((row for row in held if row["id"] in ports),
                          key=lambda row: (row is not capital, row["tier"], -row["score"], row["id"]))
        at_sea = under_arms * FLEET_SHARE if harbours else 0.0
        owner = (realm.get("provenance") or {}).get("realm_owner_id")
        key = f"C{owner + 1}" if isinstance(owner, int) and not isinstance(owner, bool) else ""
        mix = composition((geography.get(key) or {}).get("biomes") or [],
                          (cultures.get(str(realm.get("culture_id"))) or {}).get("military"))
        # Where the armies stand: the capital and every provincial seat, or,
        # in an undivided realm, the capital and its next town of note.
        seats = provinces_by_realm.get(realm_id) or []
        if seats:
            stations = [(places[row["seat_id"]], float(row.get("share_pct") or 0.0) * (1.5 if row.get("capital") else 1.0))
                        for row in seats if row.get("seat_id") in places]
        else:
            others = sorted((row for row in held if row is not capital), key=lambda row: (row["tier"], -row["score"], row["id"]))
            stations = [(capital, 1.0)] + ([(others[0], 0.5)] if len(held) >= 4 else [])
        army = under_arms - at_sea
        weight = sum(share for _place, share in stations) or 1.0
        stations = [(place, share) for place, share in stations if army * share / weight >= MIN_REGIMENT] \
            or [(capital, 1.0)]
        weight = sum(share for _place, share in stations) or 1.0
        for place, share in stations:
            men = max(MIN_REGIMENT, army * share / weight)
            units = _split(int(men), mix)
            dominant = max(ARMS[:3], key=lambda arm: units[arm])
            template = "{} Guard" if place is capital else _TEMPLATES[dominant]
            out.append(_row(f"regiment_{realm_id}_{place['id']}", realm_id, "army", template, place, units))
        fleets = harbours[:2] if len(harbours) >= 4 else harbours[:1]
        for index, place in enumerate(fleets):
            men = at_sea * (0.65 if len(fleets) > 1 and index == 0 else 0.35 if len(fleets) > 1 else 1.0)
            warships = max(2, int(round(men / 250)))
            units = {"warships": warships, "transports": max(1, warships // 2), "marines": _round(men * 0.4)}
            out.append(_row(f"fleet_{realm_id}_{place['id']}", realm_id, "fleet", "{} Fleet", place, units))
    return out


def _capital(held: List[Dict[str, Any]], realm: Mapping[str, Any]) -> Dict[str, Any]:
    name = str(realm.get("capital") or "").casefold()
    named = [row for row in held if row["name"].casefold() == name]
    if named:
        return named[0]
    return sorted(held, key=lambda row: (row["tier"], -row["score"], row["id"]))[0]


def _row(row_id: str, realm_id: str, kind: str, template: str, place: Mapping[str, Any],
         units: Dict[str, int]) -> Dict[str, Any]:
    return {"id": row_id, "realm_id": realm_id, "kind": kind, "template": template,
            "name": template.replace("{}", place["name"]), "station": place["id"], "station_name": place["name"],
            "units": units, "total": total(kind, units)}


def total(kind: str, units: Mapping[str, int]) -> int:
    """Men under arms: a fleet counts its marines, not its hulls."""
    if kind == "fleet":
        return int(units.get("marines") or 0)
    return int(sum(int(units.get(arm) or 0) for arm in ARMS))


def describe(row: Mapping[str, Any]) -> str:
    """"6,800 foot, 2,500 archers and 2,000 horse" or "12 warships, 6 transports and 1,200 marines"."""
    units = row.get("units") or {}
    parts = [f"{int(units.get(arm) or 0):,} {WORDS[arm]}" for arm in UNITS.get(row.get("kind"), ARMS)
             if int(units.get(arm) or 0) > 0]
    if not parts:
        return "no one"
    return parts[0] if len(parts) == 1 else ", ".join(parts[:-1]) + " and " + parts[-1]


# ---------------------------------------------------------------------------
# The author's part
# ---------------------------------------------------------------------------

def _units(kind: str, value: Any) -> Dict[str, int]:
    out = {}
    for arm, count in (value or {}).items() if isinstance(value, Mapping) else ():
        if arm in UNITS[kind]:
            try:
                out[arm] = max(0, min(MAX_UNITS, int(count)))
            except (TypeError, ValueError):
                continue
    return out


def _text(value: Any, limit: int) -> str:
    return " ".join(str(value or "").split())[:limit]


def clean_overrides(value: Any, realm_ids: Optional[set] = None) -> Dict[str, Any]:
    """An author's armies with anything unusable left out (not an error)."""
    value = value if isinstance(value, Mapping) else {}
    edits: Dict[str, Dict[str, Any]] = {}
    for key, edit in list((value.get("edits") or {}).items())[:MAX_EDITS]:
        if not isinstance(edit, Mapping):
            continue
        kind = "fleet" if str(key).startswith("fleet_") else "army"
        row = {"name": _text(edit.get("name"), NAME_LIMIT), "station": _text(edit.get("station"), 40),
               "units": _units(kind, edit.get("units")), "notes": str(edit.get("notes") or "").strip()[:NOTES_LIMIT]}
        row = {field: item for field, item in row.items() if item}
        if row:
            edits[str(key)] = row
    added: List[Dict[str, Any]] = []
    seen = set()
    for item in list(value.get("added") or [])[:MAX_ADDED]:
        if not isinstance(item, Mapping):
            continue
        kind = item.get("kind") if item.get("kind") in KINDS else "army"
        row_id = str(item.get("id") or "")
        if not re.fullmatch(r"regiment_author_[A-Za-z0-9_-]{1,40}", row_id) or row_id in seen:
            continue
        realm_id = str(item.get("realm_id") or "")
        name = _text(item.get("name"), NAME_LIMIT)
        if not realm_id or not name or (realm_ids is not None and realm_id not in realm_ids):
            continue
        seen.add(row_id)
        added.append({"id": row_id, "realm_id": realm_id, "kind": kind, "name": name,
                      "station": _text(item.get("station"), 40), "units": _units(kind, item.get("units")),
                      "notes": str(item.get("notes") or "").strip()[:NOTES_LIMIT]})
    removed = sorted({str(key) for key in list(value.get("removed") or [])[:MAX_EDITS] if key})
    return {"edits": edits, "added": added, "removed": removed}


def apply(lore: Dict[str, Any], overrides: Any, names: Optional[Mapping[str, Any]] = None) -> List[Dict[str, Any]]:
    """The lore's armies with the author's changes, in place, once every name is final."""
    realm_ids = {str(row.get("id")) for row in lore.get("realms") or [] if isinstance(row, Mapping) and row.get("id")}
    mine = clean_overrides(overrides, realm_ids)
    cities = (names or {}).get("cities") or {}
    known_stations = {str(item.get("id")): str(item.get("name") or "")
                      for places in (lore.get("realm_settlements") or {}).values() if isinstance(places, list)
                      for item in places if isinstance(item, Mapping)}
    known_stations.update({str(row.get("station")): str(row.get("station_name") or "")
                           for row in lore.get("regiments") or [] if isinstance(row, Mapping)})
    rows = []
    for row in lore.get("regiments") or []:
        if not isinstance(row, dict) or not row.get("id") or row["id"] in mine["removed"]:
            continue
        edit = mine["edits"].get(row["id"]) or {}
        station = edit.get("station") or row.get("station")
        row["station"] = station
        row["station_name"] = str(cities.get(station) or known_stations.get(str(station)) or station)
        row["generated_name"] = str(row.get("template") or "{}").replace("{}", row["station_name"])
        row["name"] = edit.get("name") or row["generated_name"]
        row["units"] = {**(row.get("units") or {}), **(edit.get("units") or {})}
        row["notes"] = edit.get("notes") or ""
        row["authored"] = bool(edit)
        row["total"] = total(row.get("kind"), row["units"])
        rows.append(row)
    for item in mine["added"]:
        if item["id"] in mine["removed"]:
            continue
        station = item["station"]
        rows.append({**item, "template": "", "generated_name": "", "authored": True,
                     "station_name": str(cities.get(station) or known_stations.get(station) or station),
                     "total": total(item["kind"], item["units"])})
    lore["regiments"] = rows
    # Where each realm could station a regiment, under today's names.
    lore["realm_settlements"] = {
        str(realm_id): [{"id": str(item.get("id")), "name": str(cities.get(item.get("id")) or item.get("name") or item.get("id"))}
                        for item in places if isinstance(item, Mapping) and item.get("id")]
        for realm_id, places in (lore.get("realm_settlements") or {}).items() if isinstance(places, list)}
    return rows


def stations(realm_settlements: Mapping[str, List[str]], summary: Mapping[str, Any],
             names: Optional[Mapping[str, Any]] = None) -> Dict[str, List[Dict[str, str]]]:
    """Every realm's settlements as [{id, name}], for the lore."""
    from .provinces import settlements as all_settlements
    places = {row["id"]: row["name"] for row in all_settlements(summary, names)}
    return {str(realm_id): [{"id": key, "name": places[key]} for key in ids if key in places]
            for realm_id, ids in (realm_settlements or {}).items()}


def of_realm(lore: Mapping[str, Any], realm_id: str) -> List[Mapping[str, Any]]:
    return [row for row in lore.get("regiments") or []
            if isinstance(row, Mapping) and str(row.get("realm_id")) == str(realm_id)]


def at_station(lore: Mapping[str, Any], settlement_id: str) -> List[Mapping[str, Any]]:
    return [row for row in lore.get("regiments") or []
            if isinstance(row, Mapping) and str(row.get("station")) == str(settlement_id)]
