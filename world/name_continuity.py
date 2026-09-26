"""Names hold still through a re-simulation.

Every generated name is seeded from its feature's own identity, but naming
runs as one pass that refuses a name too like one already given, so a
single change early in the pass -- one capital moved by a sculpt, one hearth
speaking another language -- changes which draw passes for everything after
it. Measured on a Sketch world: one deep edit at one capital took 277 of 441
settlement names off the map, with every continent's and 44 of 56 realms'.
With this pass, 421 of 441 settlement names stay (the 20 others moved). An author who has
written a chapter about Kurahara does not expect it to become Kazesato
because they lowered a coast on the other side of the world.

So an ordinary re-simulation carries the previous *generated* names forward
for everything that is still the same place:

* a settlement is the same place when it stands on the same cell, or, failing
  that, on the nearest cell within two that no other settlement claimed --
  most settlements a sculpt disturbs move by one cell;
* a realm, culture, people or demonym belongs to its capital (``C<i>``) and
  carries while that capital stands where it stood; a minor realm carries
  while its seat does;
* a continent, range, river, lake, sea, ocean, desert or place of power is
  the same when it lies within its kind's reach of where it lay, matched one
  to one, nearest first;
* the world keeps its own name.

Settlement ids are positions in the placement lists (``s3`` is the third
secondary centre, ``t42`` the forty-second town), so the same edit also
renumbered most towns -- 272 of 420 -- and everything the author keyed by id
(a chosen name, a town's written history, a manuscript scene's place) landed
on another town. :func:`keep_places` puts each secondary centre and town that
is still the same place back in its old slot before anything reads the
lists, and the realm builder does the same for minor realms
(:func:`seat_order`). Capitals keep their order: a capital's number chooses
its language. What the author wrote about a place that really moved stays
on its id, and :func:`displaced` names it in the rebuild's log.

What moved or is new keeps its freshly drawn name, redrawn if it collides
with a carried one. Locked and renamed names are the author's and are applied
afterwards as always, and a place the author named on the canvas keeps that
name, so this touches only what the generator would have chosen. Where each named thing stood is saved beside the names
(``name_sites.json``); a world built before that file existed falls back to
its gazetteer's positions, which cover every settlement and the major
features.
"""

from __future__ import annotations

import copy
import json
import math
import os
import re
from typing import Any, Callable, Dict, Iterable, List, Mapping, Optional, Tuple

SITES_FILE = "name_sites.json"
SCHEMA_VERSION = 2
#: How far a feature may move and still be the one it was, by kind.
REACH_KM = {"continents": 800.0, "ranges": 400.0, "rivers": 350.0, "lakes": 300.0,
            "waters": 500.0, "oceans": 800.0, "deserts": 500.0, "powers": 300.0}
#: Buckets that belong to a capital, keyed ``C<i>`` like the capital itself.
HEARTH_BUCKETS = ("realms", "cultures", "peoples", "demonyms")
SETTLEMENT_LISTS = (("C", "cradles"), ("s", "secondary"), ("t", "towns"))
EARTH_KM = 6371.0
#: How far, in cells, a settlement may move and still be the one it was.
SETTLEMENT_REACH_CELLS = 2.0


def _pair(lat: Any, lon: Any) -> Optional[List[float]]:
    try:
        lat, lon = float(lat), float(lon)
    except (TypeError, ValueError):
        return None
    if not (math.isfinite(lat) and math.isfinite(lon)):
        return None
    return [round(lat, 4), round(lon, 4)]


def _cell(grid: Any, row: Any, col: Any) -> Optional[List[float]]:
    try:
        row, col = int(row), int(col)
    except (TypeError, ValueError):
        return None
    return _pair(90.0 - (row + 0.5) / grid.h * 180.0, (col + 0.5) / grid.w * 360.0 - 180.0)


def current_sites(grid: Any, stats: Mapping[str, Any], civ: Any,
                  named: Mapping[str, Any], fantasy: Any = None,
                  settle: Any = None) -> Dict[str, Dict[str, List[float]]]:
    """Where naming put each named thing on this run, by bucket and id.

    A settlement the author named is listed under ``authored``: it keeps its
    place in the numbering, but its name is theirs, not the generator's, so
    there is nothing to carry.
    """
    sites: Dict[str, Any] = {"cities": _settlement_points(grid, civ), "realm_seats": {},
                             "authored": {"cities": sorted(
                                 f"{prefix}{index}" for prefix, attribute in SETTLEMENT_LISTS
                                 for index, site in enumerate(getattr(civ, attribute, None) or [], 1)
                                 if isinstance(site, Mapping) and site.get("author_name"))}}
    cradles = len(getattr(civ, "cradles", None) or [])
    seats = list(getattr(settle, "realm_seats", None) or []) if settle is not None else []
    for owner, seat in enumerate(seats[cradles:], cradles + 1):
        if isinstance(seat, Mapping):
            point = _cell(grid, seat.get("row"), seat.get("col"))
            if point:
                sites["realm_seats"][f"C{owner}"] = point
    for bucket, key, prefix in (("continents", "landmasses", "L"), ("ranges", "mountain_ranges", "M"),
                                ("lakes", "lakes", "K"), ("deserts", "deserts", "D"),
                                ("rivers", "rivers", "R")):
        rows = {}
        for index, record in enumerate(stats.get(key) or [], 1):
            if not isinstance(record, Mapping):
                continue
            point = (_pair(record.get("centroid_lat"), record.get("centroid_lon"))
                     or _cell(grid, record.get("row"), record.get("col")))
            if point:
                rows[f"{prefix}{index}"] = point
        sites[bucket] = rows
    sites["oceans"] = {f"O{index}": point for index, record in enumerate(named.get("ocean_sites") or [], 1)
                       if isinstance(record, Mapping)
                       for point in [_cell(grid, record.get("row"), record.get("col"))] if point}
    sites["waters"] = {f"W{index}": point for index, record in enumerate(named.get("water_sites") or [], 1)
                       if isinstance(record, Mapping)
                       for point in [_pair(record.get("lat"), record.get("lon"))] if point}
    powers = {}
    for index, region in enumerate(getattr(fantasy, "regions", None) or [], 1):
        if isinstance(region, Mapping) and not (region.get("custom_lore") or region.get("author_named")):
            point = _pair(region.get("lat"), region.get("lon"))
            if point:
                powers[f"P{index}"] = point
    sites["powers"] = powers
    # Only what was named: every landmass is measured, only continents named.
    for bucket in REACH_KM:
        named_ids = named.get(bucket)
        if isinstance(named_ids, Mapping):
            sites[bucket] = {key: point for key, point in sites[bucket].items() if key in named_ids}
    return sites


def _settlement_points(grid: Any, civ: Any) -> Dict[str, List[float]]:
    points = {}
    for prefix, attribute in SETTLEMENT_LISTS:
        for index, site in enumerate(getattr(civ, attribute, None) or [], 1):
            if isinstance(site, Mapping):
                point = (_pair(site.get("lat"), site.get("lon"))
                         or _cell(grid, site.get("row"), site.get("col")))
                if point:
                    points[f"{prefix}{index}"] = point
    return points


def settlement_reach_km(grid: Any, radius_km: float) -> float:
    return SETTLEMENT_REACH_CELLS * math.pi * float(radius_km) / grid.h


def pair_settlements(before: Mapping[str, List[float]], after: Mapping[str, List[float]],
                     reach_km: float, radius_km: float = EARTH_KM) -> Dict[str, str]:
    """New settlement id -> previous id: the same cell first, then nearest within reach."""
    at_site = {tuple(point): old_id for old_id, point in before.items()}
    pairs = {new_id: at_site[tuple(point)] for new_id, point in after.items() if tuple(point) in at_site}
    taken = set(pairs.values())
    if reach_km > 0:
        pairs.update(_match({key: point for key, point in before.items() if key not in taken},
                            {key: point for key, point in after.items() if key not in pairs},
                            reach_km, radius_km))
    return pairs


def keep_places(before: Optional[Mapping[str, Any]], civ: Any, grid: Any,
                radius_km: float = EARTH_KM) -> Dict[str, Any]:
    """Give each secondary centre and town that is still the same place its old number.

    Reorders ``civ.secondary`` and ``civ.towns`` in place, before anything has
    read them. Returns the settlement pairing under the new numbers (for
    :func:`carry`) and how many kept their number.
    """
    old = ((before or {}).get("sites") or {}).get("cities") or {}
    pairs = pair_settlements(old, _settlement_points(grid, civ),
                             settlement_reach_km(grid, radius_km), radius_km)
    renumbered: Dict[str, str] = {}
    for prefix, attribute in SETTLEMENT_LISTS:
        rows = list(getattr(civ, attribute, None) or [])
        if prefix == "C" or not rows:
            renumbered.update({f"{prefix}{index}": f"{prefix}{index}" for index in range(1, len(rows) + 1)})
            continue
        wanted = {}
        for index in range(1, len(rows) + 1):
            old_id = pairs.get(f"{prefix}{index}") or ""
            if old_id[:1] == prefix and old_id[1:].isdigit():
                wanted[index] = int(old_id[1:])
        slots = _slots(len(rows), wanted)
        setattr(civ, attribute, [rows[index - 1] for index in slots])
        renumbered.update({f"{prefix}{index}": f"{prefix}{slot}" for slot, index in enumerate(slots, 1)})
    moved = {renumbered.get(new_id, new_id): old_id for new_id, old_id in pairs.items()}
    return {"pairs": moved, "kept": sum(1 for new_id, old_id in moved.items() if new_id == old_id),
            "of": len(renumbered), "before": len(old)}


#: What an id looks like in each bucket an author can key things by.
ID_PATTERNS = {"cities": r"[Cst][1-9][0-9]*", "realms": r"C[1-9][0-9]*", "cultures": r"C[1-9][0-9]*",
               "continents": r"L[1-9][0-9]*", "ranges": r"M[1-9][0-9]*", "rivers": r"R[1-9][0-9]*",
               "lakes": r"K[1-9][0-9]*", "waters": r"W[1-9][0-9]*", "oceans": r"O[1-9][0-9]*",
               "deserts": r"D[1-9][0-9]*", "powers": r"P[1-9][0-9]*"}
#: lore_overrides sections keyed by an entity's id or name, and their bucket.
OVERRIDE_SECTIONS = (("settlements", "cities"), ("realms", "realms"), ("cultures", "cultures"),
                     ("places_of_power", "powers"))


def authored_ids(world_dir: str) -> Dict[str, set]:
    """Every id the author keyed a name choice, rename or canon entry by, by bucket."""
    out: Dict[str, set] = {}

    def add(bucket: str, key: Any) -> None:
        key = str(key).removeprefix(f"{bucket}:")
        if bucket in ID_PATTERNS and re.fullmatch(ID_PATTERNS[bucket], key):
            out.setdefault(bucket, set()).add(key)

    choices = _read(os.path.join(world_dir, "name_choices.json"))
    for key in ((choices.get("entities") or {}) if isinstance(choices, dict) else ()):
        bucket, _, ident = str(key).partition(":")
        add(bucket, ident)
    overrides = _read(os.path.join(world_dir, "lore_overrides.json"))
    if isinstance(overrides, dict):
        for bucket, keys in (overrides.get("renames") or {}).items():
            for key in (keys if isinstance(keys, dict) else ()):
                add(bucket, key)
        for section, bucket in OVERRIDE_SECTIONS:
            for key in (overrides.get(section) or {}):
                add(bucket, key)
    return out


def displaced(world_dir: str, pairs: Mapping[str, Mapping[str, str]],
              before: Optional[Mapping[str, Any]] = None) -> List[str]:
    """What the author keyed by id whose id now belongs to another place.

    ``pairs`` is new id -> previous id by bucket. A chosen name, rename or
    written canon stays on its id; where that id is now a different place (or
    none), the rebuild names it by the name it had, so the author can move it.
    """
    old_names = (before or {}).get("names") or {}
    out = []
    for bucket, ids in sorted(authored_ids(world_dir).items()):
        same = {new for new, old in (pairs.get(bucket) or {}).items() if new == old}
        for ident in sorted(ids - same):
            name = (old_names.get(bucket) or {}).get(ident)
            out.append(f"{bucket}:{ident}" + (f" ({name})" if isinstance(name, str) and name else ""))
    return out


def _slots(count: int, wanted: Mapping[int, int]) -> List[int]:
    """Which current position (1-based) goes in each slot.

    Each position asks for the slot it held; a slot outside the list, or
    already given, is not granted. Everything else fills the free slots in its
    placement order, so a list that lost one entry moves one entry, not every
    entry after the gap.
    """
    slots: List[Optional[int]] = [None] * count
    placed = set()
    for index, slot in wanted.items():
        if 1 <= slot <= count and slots[slot - 1] is None:
            slots[slot - 1] = index
            placed.add(index)
    rest = iter(index for index in range(1, count + 1) if index not in placed)
    return [slot if slot is not None else next(rest) for slot in slots]


def seat_order(seats: List[Mapping[str, Any]], cradles: int, previous: Optional[Mapping[str, Any]],
               grid: Any, radius_km: float = EARTH_KM) -> Optional[List[int]]:
    """The order that gives each minor realm whose seat is still the same place its old number.

    ``seats`` is the realm builder's seat list (capitals first, which keep
    their order); ``previous`` the saved ``realm_seats`` sites. Returns the
    current index (0-based) for each final position, or None to keep the
    order as it is.
    """
    old = {key: point for key, point in (previous or {}).items()
           if str(key)[:1] == "C" and str(key)[1:].isdigit() and int(str(key)[1:]) > cradles}
    if not old or len(seats) <= cradles:
        return None
    now = {f"C{index}": point for index, seat in enumerate(seats[cradles:], cradles + 1)
           for point in [_cell(grid, seat.get("row"), seat.get("col"))] if point}
    pairs = pair_settlements(old, now, settlement_reach_km(grid, radius_km), radius_km)
    minors = len(seats) - cradles
    wanted = {int(new[1:]) - cradles: int(old_id[1:]) - cradles for new, old_id in pairs.items()}
    order = list(range(cradles)) + [cradles + slot - 1 for slot in _slots(minors, wanted)]
    return None if order == list(range(len(seats))) else order


def write_sites(world_dir: str, sites: Mapping[str, Any], story_seed: int) -> str:
    path = os.path.join(world_dir, SITES_FILE)
    temporary = path + ".tmp"
    with open(temporary, "w", encoding="utf-8") as handle:
        json.dump({"schema_version": SCHEMA_VERSION, "story_seed": int(story_seed),
                   "sites": sites}, handle)
    os.replace(temporary, path)
    return path


def _read(path: str) -> Any:
    try:
        with open(path, encoding="utf-8") as handle:
            return json.load(handle)
    except (OSError, ValueError):
        return None


def previous(world_dir: str) -> Optional[Dict[str, Any]]:
    """The names and sites of the world as it stands, before a rebuild.

    Read before the rebuild writes anything. ``story_seed`` is the seed those
    names were drawn with: a world whose story seed has since changed asked
    for new names and gets them.
    """
    names = _read(os.path.join(world_dir, "world_names.generated.json"))
    if not isinstance(names, dict):
        return None
    saved = _read(os.path.join(world_dir, SITES_FILE))
    if isinstance(saved, dict) and saved.get("schema_version") == SCHEMA_VERSION:
        sites, seed = saved.get("sites") or {}, saved.get("story_seed")
    else:
        registry = _read(os.path.join(world_dir, "name_registry.json"))
        sites = _gazetteer_sites(world_dir)
        seed = registry.get("seed") if isinstance(registry, dict) else None
    return {"names": names, "sites": sites, "story_seed": seed}


def applies(before: Optional[Mapping[str, Any]], story_seed: int) -> bool:
    """Whether the saved names were drawn for this story seed."""
    if not before:
        return False
    seed = before.get("story_seed")
    return seed is None or int(seed) == int(story_seed)


def _gazetteer_sites(world_dir: str) -> Dict[str, Dict[str, List[float]]]:
    try:
        from .gazetteer import build_gazetteer_index
        index = build_gazetteer_index(world_dir)
    except Exception:  # noqa: BLE001 - an older world without one keeps nothing
        return {}
    sites: Dict[str, Dict[str, List[float]]] = {}
    for entry in index.get("entries") or []:
        bucket, _, ident = str(entry.get("id") or "").partition(":")
        point = _pair(entry.get("lat"), entry.get("lon"))
        if bucket == "realms":
            bucket = "realm_seats"      # the gazetteer puts a realm at its seat
        if bucket and ident and point and bucket in ("cities", "realm_seats", *REACH_KM):
            sites.setdefault(bucket, {})[ident] = point
    return sites


def _km(a: List[float], b: List[float], radius: float) -> float:
    p1, p2 = math.radians(a[0]), math.radians(b[0])
    dl = math.radians(((b[1] - a[1] + 180.0) % 360.0) - 180.0)
    h = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2.0 * radius * math.asin(min(1.0, math.sqrt(h)))


def _match(before: Mapping[str, List[float]], after: Mapping[str, List[float]],
           reach: float, radius: float) -> Dict[str, str]:
    """New id -> previous id, one to one, nearest pairs first."""
    pairs = sorted((_km(point, old, radius), new, previous_id)
                   for new, point in after.items() for previous_id, old in before.items())
    taken_new, taken_old, out = set(), set(), {}
    for distance, new, previous_id in pairs:
        if distance > reach:
            break
        if new in taken_new or previous_id in taken_old:
            continue
        out[new] = previous_id
        taken_new.add(new)
        taken_old.add(previous_id)
    return out


def carry(before: Mapping[str, Any], named: Dict[str, Any], sites: Mapping[str, Any],
          *, radius_km: float = EARTH_KM, settlement_reach: float = 0.0,
          settlement_pairs: Optional[Mapping[str, str]] = None,
          redraw: Optional[Callable[[str, str], Optional[Tuple[str, Mapping[str, Any]]]]] = None,
          reserve: Optional[Callable[[Iterable[str]], None]] = None) -> Dict[str, Any]:
    """Carry the previous generated names onto ``named`` in place; say what moved.

    ``settlement_pairs`` (new id -> previous id) is :func:`keep_places`'s
    pairing; without it settlements are paired here, within
    ``settlement_reach`` km (0: the same cell only). Minor realms pair by
    their seats the same way. ``reserve`` is
    told the carried names before anything is redrawn, so a redraw cannot land
    on one of them; ``redraw(bucket, id)`` returns a fresh ``(name,
    etymology)`` or None.
    """
    old_names = before.get("names") or {}
    old_sites = before.get("sites") or {}
    etymology = named.setdefault("etymology", {})
    old_etymology = old_names.get("etymology") or {}
    carried: Dict[str, Dict[str, str]] = {}

    def take(bucket: str, new_id: str, old_id: str) -> None:
        old = (old_names.get(bucket) or {}).get(old_id)
        if not isinstance(old, str) or not old or not isinstance(named.get(bucket), dict) \
                or new_id not in named[bucket] or new_id in carried.get(bucket, {}) \
                or old_id in carried.get(bucket, {}).values():
            return
        named[bucket][new_id] = old
        record = (old_etymology.get(bucket) or {}).get(old_id)
        if isinstance(record, Mapping) and isinstance(etymology.get(bucket), dict):
            etymology[bucket][new_id] = copy.deepcopy(dict(record))
        carried.setdefault(bucket, {})[new_id] = old_id

    if isinstance(old_names.get("world"), str) and old_names["world"]:
        named["world"] = old_names["world"]
        if isinstance(old_etymology.get("world"), (Mapping, dict)):
            etymology["world"] = copy.deepcopy(old_etymology["world"])

    # Settlements: the same place, whatever its id now is. A place the author
    # named, now or then, keeps the name they gave it.
    if settlement_pairs is None:
        settlement_pairs = pair_settlements(old_sites.get("cities") or {}, sites.get("cities") or {},
                                            settlement_reach, radius_km)
    authored = set((sites.get("authored") or {}).get("cities") or ())
    authored_before = set((old_sites.get("authored") or {}).get("cities") or ())
    for new_id, old_id in settlement_pairs.items():
        if new_id not in authored and old_id not in authored_before:
            take("cities", new_id, old_id)
        # What belongs to a capital carries while the capital stands where it
        # stood, even if the capitals were numbered in another order.
        if new_id.startswith("C") and old_id.startswith("C"):
            for bucket in HEARTH_BUCKETS:
                take(bucket, new_id, old_id)
    # A minor realm is its seat's.
    for new_id, old_id in pair_settlements(old_sites.get("realm_seats") or {}, sites.get("realm_seats") or {},
                                           settlement_reach, radius_km).items():
        take("realms", new_id, old_id)
    # Features: the nearest previous one of the same kind within reach.
    for bucket, reach in REACH_KM.items():
        for new_id, old_id in _match(old_sites.get(bucket) or {}, sites.get(bucket) or {},
                                     reach, radius_km).items():
            take(bucket, new_id, old_id)
            if bucket == "rivers" and old_id in (old_names.get("rivers_far") or {}) \
                    and isinstance(named.get("rivers_far"), dict):
                named["rivers_far"][new_id] = old_names["rivers_far"][old_id]

    # A freshly drawn name may now repeat one carried elsewhere: redraw it.
    held_names = {named[bucket][key] for bucket, keys in carried.items() for key in keys}
    held = {name.casefold() for name in held_names}
    if reserve is not None:
        reserve(held_names)
    redrawn, repeated = 0, 0
    for bucket in ("cities", "realms", *REACH_KM):
        rows = named.get(bucket)
        if not isinstance(rows, dict):
            continue
        for key, name in list(rows.items()):
            if key in (carried.get(bucket) or {}) or not isinstance(name, str):
                continue
            if name.casefold() in held:
                fresh = redraw(bucket, key) if redraw else None
                if fresh:
                    rows[key] = fresh[0]
                    if isinstance(etymology.get(bucket), dict):
                        etymology[bucket][key] = dict(fresh[1])
                    redrawn += 1
                else:
                    repeated += 1
    _in_step(named)
    counts = {bucket: len(rows) for bucket, rows in carried.items()}
    totals = {bucket: len(named[bucket]) for bucket in counts if isinstance(named.get(bucket), dict)}
    return {"carried": counts, "of": totals, "redrawn": redrawn, "repeated": repeated,
            "pairs": {**carried, "cities": dict(settlement_pairs)}}


def sync_site_names(named: Dict[str, Any]) -> None:
    """Seas, enclosed waters and lakes are listed twice: by id (``O2``) and
    as sites the atlas and gazetteer label. Site i is feature i; make each
    site say the name its feature has now."""
    for listing, bucket, prefix in (("ocean_sites", "oceans", "O"), ("water_sites", "waters", "W"),
                                    ("lake_sites", "lakes", "K")):
        rows = named.get(bucket) or {}
        for index, record in enumerate(named.get(listing) or [], 1):
            if isinstance(record, dict) and isinstance(rows.get(f"{prefix}{index}"), str):
                record["name"] = rows[f"{prefix}{index}"]


def _in_step(named: Dict[str, Any]) -> None:
    """The lists that repeat a name say the name it has now."""
    sync_site_names(named)
    cities = named.get("cities") or {}
    for tongue in (named.get("tongues") or {}).values():
        if isinstance(tongue, dict) and isinstance(tongue.get("hearth_ids"), list):
            tongue["hearth_names"] = [cities.get(ident, f"Hearth {str(ident)[1:]}")
                                      for ident in tongue["hearth_ids"]]


#: The kind of name each bucket draws, when its etymology does not say.
KIND_BY_BUCKET = {"cities": "city", "realms": "realm", "continents": "continent", "ranges": "range",
                  "rivers": "river", "lakes": "lake", "waters": "bay", "oceans": "sea",
                  "deserts": "desert", "powers": "desert"}


def forge_hands(forge: Any) -> Tuple[Callable[[Iterable[str]], None],
                                     Callable[[str, str], Optional[Tuple[str, Mapping[str, Any]]]]]:
    """``reserve`` and ``redraw`` for :func:`carry`, drawing from a NameForge."""
    tongues = {lang.key: lang for lang in [*getattr(forge, "hearth_lang", []), forge.ancient]}

    def reserve(names: Iterable[str]) -> None:
        for name in names:
            forge._names.add(name)
            spine, opening = forge._shape({"name": name, "stem": name})
            forge._skeletons.add(spine)
            forge._openings.add(opening)

    def redraw(bucket: str, key: str) -> Optional[Tuple[str, Mapping[str, Any]]]:
        record = (forge.etymology.get(bucket) or {}).get(key) or {}
        kind = record.get("kind") or KIND_BY_BUCKET.get(bucket, "city")
        tongue = tongues.get(record.get("lang"), forge.ancient)
        fresh = forge._fresh(tongue, ("continuity", bucket, key), kind)
        return (fresh["name"], fresh) if fresh else None

    return reserve, redraw
