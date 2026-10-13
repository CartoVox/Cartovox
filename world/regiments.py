"""Armies: each realm's regiments and fleets, where they stand and what they are.

These are editable suggestions, not the fighting forces in a Living History
run. Their population basis is the same agrarian reference that starts history.
The one-percent mobilisation rate and government modifiers are scenario choices,
not empirical estimates. Old worlds without numerical evidence use an explicit
town-count fallback. Crews and troops share one integer personnel budget.
Regiments stand at the capital and at every provincial seat, in proportion to
each province's reference residents (the same reference, split by province);
an undivided realm keeps them at its capital and, with four settlements or
more, its next town of note, two to one, and its text says where; a realm
with ports keeps a fleet at its greatest one (two, with many ports) when its
sea share can crew a whole squadron, a government that rests on ships one
squadron whenever its whole budget can crew it, and its military text says
why when it keeps none. What an army is made of follows its realm's ground:
open grassland and desert breed horsemen, forest and mountain bowmen and
foot. Words in its culture's military ("horse archers", "pikes", "siege
engines") tip the balance.

An author's changes are lore overrides (``regiments``: ``edits`` by id --
name, station, units and notes -- and regiments ``added`` and ``removed``),
applied after every rename like any canon edit. A regiment's id is its
realm's and its station's, so an edit holds while the regiment stands there.
"""
from __future__ import annotations

import re
import math
from typing import Any, Dict, Iterable, List, Mapping, Optional

KINDS = ("army", "fleet")
ARMS = ("infantry", "archers", "cavalry", "siege")
NAVAL = ("warships", "transports", "crew", "marines")
UNITS = {"army": ARMS, "fleet": NAVAL}
WORDS = {"infantry": "foot", "archers": "archers", "cavalry": "horse", "siege": "siege crews",
         "warships": "warships", "transports": "transports", "crew": "crew", "marines": "marines"}
#: 3: armies stand at provincial seats by each province's reference
#: residents, not its area; a government that rests on ships keeps one
#: squadron when its budget can crew one. 4: an undivided realm's evidence
#: records where its armies stand (``stations``), which its text names.
MODEL_VERSION = 4
WARSHIP_CREW = 100
TRANSPORT_CREW = 30
SQUADRON_PEOPLE = 400  # two warships, one transport, 230 crew and 170 marines
LIMITS = ("Editable scenario suggestions, not a census or historical forces. "
          "The reference is agrarian; non-agrarian diets, technology, recruitment, "
          "equipment, military wages and campaign supply are not simulated. "
          "Troops remain part of the reference residents; military labour is not removed from harvests. "
          "Ports suggest fleets, not verified shipbuilding or an ocean route. "
          "Author choices may exceed the suggestion and are never reduced to fit it.")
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
_OPEN = ("grassland", "prairie", "savanna", "steppe", "desert", "shrubland", "tundra")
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


def _split(total: int, mix: Mapping[str, float]) -> Dict[str, int]:
    """Largest remainders: integer allocations sum exactly to the budget."""
    weights = {key: max(0., float(value)) for key, value in mix.items()}
    weight = sum(weights.values())
    if weight <= 0:
        return {key: 0 for key in weights}
    shares = {key: max(0, int(total)) * value / weight for key, value in weights.items()}
    units = {key: math.floor(value) for key, value in shares.items()}
    order = sorted(shares, key=lambda key: -(shares[key] - units[key]))
    for key in order[:max(0, int(total)) - sum(units.values())]:
        units[key] += 1
    return units


def generated(lore: Mapping[str, Any], summary: Mapping[str, Any], realm_settlements: Mapping[str, List[str]],
              names: Optional[Mapping[str, Any]] = None, *, population=None, evidence=None) -> List[Dict[str, Any]]:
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
    # Each province's share of the reference residents (population.py); a
    # reference kept without its archive has none, and the seats then go by
    # each province's area, as they did before residents were split.
    residents_of = (population or {}).get("provinces") if population is not None else None
    sea_governments = _sea_governments()
    out: List[Dict[str, Any]] = []
    for realm in lore.get("realms") or []:
        if not isinstance(realm, Mapping) or not realm.get("id"):
            continue
        realm_id = str(realm["id"])
        held = [places[key] for key in realm_settlements.get(realm_id) or [] if key in places]
        if population is None:
            people = COUNTRYSIDE * sum(TOWNSFOLK[min(row["tier"], 2)] * (0.6 + 0.8 * min(1.0, max(0.0, row["score"])))
                                       for row in held)
            basis = 'legacy_town_proxy'
        else:
            people = float((population.get('realms') or {}).get(realm_id, 0.))
            basis = population['method']
        rate = UNDER_ARMS * martial_factor(realm.get("government_type"))
        under_arms = math.floor(people * rate)
        realm_evidence = {'reference_residents': people, 'population_basis': basis,
            'mobilisation_share': rate, 'personnel_budget': under_arms,
            'allocated_personnel': 0, 'units': 'people, including naval crew'}
        if evidence is not None:
            evidence[realm_id] = realm_evidence
        if under_arms <= 0 or not held:
            continue
        # The capital is the one the realm's provinces are seated from, where
        # it is divided, so its guard and its capital province agree.
        seat_of_capital = next((row.get("seat_id") for row in provinces_by_realm.get(realm_id) or []
                                if row.get("capital")), None)
        capital = places.get(seat_of_capital) if seat_of_capital in {row["id"] for row in held} else None
        capital = capital or _capital(held, realm)
        harbours = sorted((row for row in held if row["id"] in ports),
                          key=lambda row: (row is not capital, row["tier"], -row["score"], row["id"]))
        # Only complete, crewed squadrons are suggested. Unused allowance
        # remains with the army rather than inventing minimum-sized fleets.
        squadrons = math.floor(under_arms * FLEET_SHARE / SQUADRON_PEOPLE) if harbours else 0
        # A government that rests on ships (a Thalassocratic Court of 76,000
        # people) kept none when its sea share fell short of one squadron;
        # it keeps one whenever its whole budget can crew it.
        least = (bool(harbours) and not squadrons and under_arms >= SQUADRON_PEOPLE
                 and str(realm.get("government_type") or "") in sea_governments)
        squadrons = 1 if least else squadrons
        at_sea = squadrons * SQUADRON_PEOPLE
        # A realm with ports too small to crew a squadron says so (evidence_text).
        realm_evidence.update(ports=len(harbours), squadrons=squadrons, least_squadron=least)
        owner = (realm.get("provenance") or {}).get("realm_owner_id")
        key = f"C{owner + 1}" if isinstance(owner, int) and not isinstance(owner, bool) else ""
        mix = composition((geography.get(key) or {}).get("biomes") or [],
                          (cultures.get(str(realm.get("culture_id"))) or {}).get("military"))
        # Where the armies stand: the capital and every provincial seat, or,
        # in an undivided realm, the capital and its next town of note.
        seats = provinces_by_realm.get(realm_id) or []
        if seats:
            # By the people each province holds: by area (half again for the
            # capital's), the largest army stood outside the most populous
            # province in 11 of 27 divided realms.
            mine = {p['id'] for p in held}
            if residents_of is not None:
                stations = [(places[row["seat_id"]], float(residents_of.get(str(row.get("id"))) or 0.0))
                            for row in seats if row.get("seat_id") in mine]
            else:
                stations = [(places[row["seat_id"]],
                             float(row.get("share_pct") or 0.0) * (1.5 if row.get("capital") else 1.0))
                            for row in seats if row.get("seat_id") in mine]
            realm_evidence['station_basis'] = 'province_residents' if residents_of is not None else 'province_area'
        else:
            others = sorted((row for row in held if row is not capital), key=lambda row: (row["tier"], -row["score"], row["id"]))
            stations = [(capital, 1.0)] + ([(others[0], 0.5)] if len(held) >= 4 else [])
            realm_evidence['station_basis'] = 'undivided'
        army = under_arms - at_sea
        weight = sum(share for _place, share in stations) or 1.0
        stations = [(place, share) for place, share in stations if army * share / weight >= MIN_REGIMENT] \
            or [(capital, 1.0)]
        if realm_evidence['station_basis'] == 'undivided':
            # Where they stand, for its text: no provinces say so.
            realm_evidence['stations'] = [place['id'] for place, _share in stations]
        weight = sum(share for _place, share in stations) or 1.0
        # A duplicated/zero-share seat cannot duplicate its allotment.
        station_weights = {place['id']: share for place, share in stations}
        allocations = _split(army, station_weights)
        for station, men in allocations.items():
            if not men:
                continue
            place = places[station]
            units = _split(men, mix)
            dominant = max(ARMS[:3], key=lambda arm: units[arm])
            template = "{} Guard" if place is capital else _TEMPLATES[dominant]
            out.append(_row(f"regiment_{realm_id}_{place['id']}", realm_id, "army", template, place, units))
        fleets = harbours[:2] if len(harbours) >= 4 else harbours[:1]
        fleet_sizes = _split(squadrons, {p['id']: .65 if i == 0 else .35 for i, p in enumerate(fleets)})
        for place in fleets:
            size = fleet_sizes[place['id']]
            if not size:
                continue
            crew = size * (2 * WARSHIP_CREW + TRANSPORT_CREW)
            units = {"warships": 2 * size, "transports": size, "crew": crew,
                     "marines": size * SQUADRON_PEOPLE - crew}
            out.append(_row(f"fleet_{realm_id}_{place['id']}", realm_id, "fleet", "{} Fleet", place, units))
        realm_evidence['allocated_personnel'] = sum(row['total'] for row in out if row['realm_id'] == realm_id)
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
    """Recorded personnel; old/author fleets without crew have incomplete totals."""
    if kind == "fleet":
        return int(units.get("marines") or 0) + int(units.get("crew") or 0)
    return int(sum(int(units.get(arm) or 0) for arm in ARMS))


def describe(row: Mapping[str, Any]) -> str:
    """"6,800 foot, 2,500 archers and 2,000 horse" or "12 warships, 6 transports and 1,200 marines"."""
    units = row.get("units") or {}
    parts = [f"{int(units.get(arm) or 0):,} {WORDS[arm]}" for arm in UNITS.get(row.get("kind"), ARMS)
             if int(units.get(arm) or 0) > 0]
    if not parts:
        return "no one"
    return parts[0] if len(parts) == 1 else ", ".join(parts[:-1]) + " and " + parts[-1]


def regenerate(lore, context, names=None, *, overrides=None):
    """Run after government/culture/province edits, before army overrides."""
    evidence = {}
    lore['regiments'] = generated(lore, context['summary'], context['realms'], names,
        population=context.get('population'), evidence=evidence)
    lore['military_reference'] = {'version': MODEL_VERSION, 'realms': evidence,
        'population': context.get('population'), 'limits': LIMITS,
        'fleet': {'warship_crew': WARSHIP_CREW, 'transport_crew': TRANSPORT_CREW,
                  'squadron_people': SQUADRON_PEOPLE, 'maximum_personnel_share': FLEET_SHARE}}
    for realm_id, row in evidence.items():
        row['explanation'] = evidence_text(lore, realm_id)
    # A new zero/small budget must not discard a regiment the author edited.
    # Keep that saved formation as author canon until the author resets it.
    from copy import deepcopy
    edited = clean_overrides(overrides)['edits']
    present = {row['id'] for row in lore['regiments']}
    realms = {row['id'] for row in lore.get('realms') or []}
    for previous in context.get('previous') or []:
        if previous['id'] in edited and previous['id'] not in present and previous.get('realm_id') in realms:
            row = deepcopy(previous)
            row['retained_author_formation'] = True
            lore['regiments'].append(row)
            present.add(row['id'])


def evidence_text(lore, realm_id):
    """One explanation used in generated pages and dossiers, including no armies."""
    reference = lore.get('military_reference') or {}
    row = (reference.get('realms') or {}).get(str(realm_id))
    if not row:
        return 'Legacy suggestions: no saved population budget. Fleet crews may be unrecorded.'
    basis = ('Legacy town-count proxy; crop support unverified'
             if row['population_basis'] == 'legacy_town_proxy' else 'Shared agrarian reference')
    population = reference.get('population') or {}
    if (population.get('food_evidence') or {}).get('method') == 'legacy_suitability_fallback':
        basis += '; crop support unverified in this legacy save'
    text = (f"{basis}: {row['reference_residents']:,.0f} residents. "
            f"Suggested personnel budget: {row['personnel_budget']:,} "
            f"({100 * row['mobilisation_share']:.2g}%); {row['allocated_personnel']:,} allocated, including crew. "
            'A suggested squadron uses two warships, one transport, 230 crew and 170 marines. ')
    return text + _stations_text(lore, realm_id, row) + _fleet_text(lore, realm_id, row) + LIMITS


def _stations_text(lore, realm_id, row):
    """Where a realm's armies stand: spread over its provincial seats, or in
    an undivided realm at the capital and, with four settlements or more, its
    next town of note, two to one (named as the realm's settlements are now)."""
    basis = row.get('station_basis')
    if basis == 'province_residents':
        return "Armies stand at the capital and provincial seats in proportion to each province's reference residents. "
    if basis == 'province_area':
        return ("Armies stand at the capital and provincial seats in proportion to each province's area, half again "
                "for the capital's: this save keeps no split of its residents by province. ")
    if basis == 'undivided':
        names = {str(item.get('id')): str(item.get('name') or item.get('id'))
                 for item in (lore.get('realm_settlements') or {}).get(str(realm_id)) or [] if isinstance(item, Mapping)}
        stations = [names.get(str(key), str(key)) for key in row.get('stations') or []]
        why = ("the realm is not divided into provinces, so there are no provincial seats to spread them over "
               "by residents. ")
        if len(stations) > 1:
            return (f"Armies stand at the capital, {stations[0]}, and at its next town of note, {stations[1]}, "
                    f"two to one: {why}")
        return f"Armies stand at the capital{f', {stations[0]}' if stations else ''}: {why}"
    return ''


def _fleet_text(lore, realm_id, row):
    """Why a realm with ports keeps no fleet: its sea share cannot crew one
    squadron. A government that rests on ships keeps one squadron whenever
    its whole budget can crew it, and says so; one too small even for that
    says what its ships are instead, rather than leave a Thalassocratic
    Court with no ship in the record and no word why."""
    ports = int(row.get('ports') or 0)
    if not ports or (row.get('squadrons') and not row.get('least_squadron')):
        return ''
    budget = int(row.get('personnel_budget') or 0)
    sea = math.floor(budget * FLEET_SHARE)
    realm = next((item for item in lore.get('realms') or [] if isinstance(item, Mapping)
                  and str(item.get('id')) == str(realm_id)), {})
    government = str(realm.get('government_type') or '')
    article = "an" if government[:1].upper() in "AEIOU" else "a"
    if row.get('least_squadron'):
        return (f"Its government, {article} {government}, rests on ships, so it keeps one {SQUADRON_PEOPLE}-person "
                f"squadron though the {FLEET_SHARE:.0%} sea share of this budget is {sea:,} people; the rest serve "
                "on land. ")
    ports_text = f"It has {ports:,} port{'s' if ports != 1 else ''} but no suggested fleet: "
    if government not in _sea_governments():
        return (ports_text + f"the {FLEET_SHARE:.0%} sea share of this budget, {sea:,} people, cannot crew one "
                f"{SQUADRON_PEOPLE}-person squadron. ")
    short = (f"its whole budget, {budget:,} people, cannot crew one {SQUADRON_PEOPLE}-person squadron. "
             if budget < SQUADRON_PEOPLE else
             f"the {FLEET_SHARE:.0%} sea share of this budget, {sea:,} people, cannot crew one "
             f"{SQUADRON_PEOPLE}-person squadron. ")
    return (ports_text + short + f"Its government, {article} {government}, rests on ships: at this size they are "
            "merchant, hired or allied hulls this suggestion does not count, or a fleet the author raises beyond "
            "the budget. ")


def _sea_governments():
    """The governments the lore offers a maritime people (world/lore.py)."""
    from .lore import GOVERNMENT_ALTERNATIVES
    return {option[0] for option in GOVERNMENT_ALTERNATIVES.get('maritime / archipelagic') or ()}


def personnel_complete(rows):
    return all(row.get('kind') != 'fleet' or 'crew' in (row.get('units') or {}) for row in rows)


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
