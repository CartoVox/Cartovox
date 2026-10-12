"""Places where the author says what the climate is.

"When I say there is a large desert in the center of the continent (which is
the main location in the world), it never inserts a desert." The thesis
reading heard "desert" and offered to make the whole planet arid, which is a
different request: one desert, in one place, on the continent the story is
set on.

A zone is that request written down: a climate (desert, dry, wet, cold,
warm), a place on a landmass (its centre, or a side of it) and a size. It is
resolved against the finished land -- the continent a sentence means is the
largest one, and "the centre" is its middle, not a coordinate chosen before
the land existed -- and applied to the solved climate the same way an
imported map's painted classes are: rainfall and temperature are blended
most of the way toward what the climate implies, with a soft edge, so the
winds, the rain shadows and the rivers that follow are still the model's.

A region described after the world is built ("desert" written in a drawn
circle) becomes a zone with the drawn shape instead of a resolved place.
"""
from __future__ import annotations

import math
import threading
from collections import OrderedDict
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

import numpy as np

#: What each climate asks of the ground, on the same 0..1 scales the map
#: reader uses for painted classes (see `world.map_intent`).
ZONE_CLIMATES: Dict[str, Dict[str, Any]] = {
    "desert": {"moisture": 0.0, "label": "desert"},
    "dry": {"moisture": 0.2, "label": "dry steppe"},
    "wet": {"moisture": 0.95, "label": "wet, green country"},
    "cold": {"temperature": 0.1, "label": "cold country"},
    "warm": {"temperature": 0.85, "label": "warm country"},
}

#: Where on a landmass a zone sits. The four sides are read against the
#: landmass itself, so "the north of the continent" is its northern part
#: wherever on the planet that continent is.
ZONE_PLACES = ("centre", "north", "south", "east", "west")

#: How big a zone is, as a share of the landmass's own radius (the radius of
#: a disc with its area).
ZONE_SIZES = {"small": 0.3, "medium": 0.45, "large": 0.6, "vast": 0.78}

MAX_ZONES = 8

#: How far toward the zone's climate the solved one is pulled at its core.
#: Most of the way, so a desert is a desert, but not all of it, so a river
#: that rises in wet mountains still runs through it.
PRECIP_STEER = 0.9
TEMP_STEER = 0.8
#: A desert has to be allowed to be far drier than the solve; the painted
#: class floor (40% of the solved rain) keeps a forest-green map honest and
#: would stop a desert at steppe.
PRECIP_FLOOR = 0.05


def normalise_zone(raw: Any) -> Optional[Dict[str, Any]]:
    """A zone as `{"climate", "where", "size"}`, or None if unreadable."""
    if not isinstance(raw, Mapping):
        return None
    climate = str(raw.get("climate") or "").strip().lower()
    where = str(raw.get("where") or "centre").strip().lower()
    size = str(raw.get("size") or "medium").strip().lower()
    if climate not in ZONE_CLIMATES or where not in ZONE_PLACES:
        return None
    if size not in ZONE_SIZES:
        size = "medium"
    return {"climate": climate, "where": where, "size": size}


def normalise_zones(raw: Any) -> List[Dict[str, Any]]:
    zones: List[Dict[str, Any]] = []
    seen = set()
    for item in raw if isinstance(raw, (list, tuple)) else []:
        zone = normalise_zone(item)
        if zone is None:
            continue
        key = (zone["climate"], zone["where"])
        if key in seen:
            continue
        seen.add(key)
        zones.append(zone)
        if len(zones) >= MAX_ZONES:
            break
    return zones


def describe_zone(zone: Mapping[str, Any]) -> str:
    """"a large desert across the centre of the largest continent"."""
    label = ZONE_CLIMATES[zone["climate"]]["label"]
    where = ("the centre" if zone["where"] == "centre"
             else f"the {zone['where']}")
    size = "" if zone["size"] == "medium" else f"{zone['size']} "
    return f"a {size}{label} across {where} of the largest continent"


def load_zones(world_dir: str) -> List[Dict[str, Any]]:
    """The zones the saved World Brief asks for."""
    from .manifest import load_world_brief
    return normalise_zones((load_world_brief(world_dir) or {}).get("climate_zones"))


# ---------------------------------------------------------------------------
# Resolving a zone on the finished land
# ---------------------------------------------------------------------------

def _anchor(grid, cells: np.ndarray, interior_km: np.ndarray, where: str):
    """The zone's middle: a well-inland cell of the landmass, on its side."""
    rows, cols = cells[:, 0], cells[:, 1]
    xyz = grid.xyz[rows, cols]
    middle = xyz.mean(axis=0)
    middle /= max(float(np.linalg.norm(middle)), 1e-12)
    lat = grid.lat2d_deg[rows, cols]
    # Longitude unwrapped around the landmass's own middle, so a continent
    # astride the seam has an east and a west rather than two halves.
    mid_lon = math.degrees(math.atan2(middle[1], middle[0]))
    lon = ((grid.lon2d_deg[rows, cols] - mid_lon + 180.0) % 360.0) - 180.0
    inland = interior_km[rows, cols]
    keep = inland >= 0.35 * float(inland.max())
    if where != "centre":
        axis = {"north": lat, "south": -lat, "east": lon, "west": -lon}[where]
        cut = np.percentile(axis, 70)
        side = axis >= cut
        if (side & keep).any():
            keep = side & keep
        elif side.any():
            keep = side
    candidates = np.nonzero(keep)[0]
    target = xyz[candidates].mean(axis=0)
    target /= max(float(np.linalg.norm(target)), 1e-12)
    best = candidates[int(np.argmax(xyz[candidates] @ target))]
    return xyz[best]


def zone_fields(grid, land: np.ndarray, zones: Sequence[Mapping[str, Any]],
                *, masks: Sequence[np.ndarray] = (),
                mask_climates: Sequence[str] = (),
                seed: int = 0) -> Dict[str, Any]:
    """The moisture and temperature intents the zones ask for.

    NaN where no zone has an opinion, and a confidence that eases from one at
    a zone's core to nothing at its edge. `masks` are drawn shapes (a region
    brief) with their climates in `mask_climates`. ``confidence`` holds each
    of ``zones``' own confidence, in order, for the checks that measure them
    (:func:`zone_shares`).
    """
    from .analysis import label_components
    from .sculpt_stroke import PortableNoise
    from .sphere import jump_flood_distance

    land = np.asarray(land, dtype=bool)
    shape = land.shape
    moisture = np.full(shape, np.nan)
    moisture_conf = np.zeros(shape)
    temperature = np.full(shape, np.nan)
    temperature_conf = np.zeros(shape)
    placed: List[Dict[str, Any]] = []
    each: List[np.ndarray] = []

    def lay(climate, confidence):
        spec = ZONE_CLIMATES[climate]
        for key, field, conf in (("moisture", moisture, moisture_conf),
                                 ("temperature", temperature, temperature_conf)):
            if key not in spec:
                continue
            stronger = confidence > conf
            field[stronger] = spec[key]
            conf[stronger] = confidence[stronger]

    noise = PortableNoise(int(seed) & 0x7FFFFFFF)
    if zones and land.any():
        labels, comps = label_components(grid, land)
        if comps:
            biggest = max(comps, key=lambda comp: comp["area_km2"])
            cells = np.asarray(biggest["cells"])
            interior_km, _nearest = jump_flood_distance(grid, ~land)
            own = labels == biggest["id"]
            reach_km = math.sqrt(float(biggest["area_km2"]) / math.pi)
            for zone in zones:
                centre = _anchor(grid, cells, interior_km, zone["where"])
                radius = ZONE_SIZES[zone["size"]] * reach_km
                angle = np.arccos(np.clip(grid.xyz @ centre, -1.0, 1.0))
                distance = angle * float(grid.radius_km)
                # Not a circle: the edge wanders by a quarter of the radius,
                # at a scale a few times smaller than the zone itself.
                frequency = max(1.5, float(grid.radius_km) / max(radius, 1.0) * 1.6)
                wander = noise.fbm(grid.xyz[..., 0], grid.xyz[..., 1],
                                   grid.xyz[..., 2], octaves=3, freq=frequency)
                reach = radius * (1.0 + 0.28 * wander)
                confidence = 1.0 - _smooth((distance - 0.65 * reach)
                                           / np.maximum(0.6 * reach, 1e-6))
                confidence = np.where(own, confidence, 0.0)
                each.append(confidence)
                lay(zone["climate"], confidence)
                placed.append({**zone, "radius_km": round(radius, 1),
                               "lat": round(float(math.degrees(math.asin(
                                   float(np.clip(centre[2], -1, 1))))), 2),
                               "lon": round(float(math.degrees(math.atan2(
                                   centre[1], centre[0]))), 2),
                               "land_km2": round(float(grid.cell_area_km2[
                                   (confidence > 0.5) & land].sum()), 0)})
    for mask, climate in zip(masks, mask_climates):
        mask = np.asarray(mask, dtype=bool)
        if not mask.any() or climate not in ZONE_CLIMATES:
            continue
        # A drawn shape eases in over a few cells rather than a step.
        inside_km, _ = jump_flood_distance(grid, ~mask)
        cell_km = math.pi * float(grid.radius_km) / max(grid.h, 1)
        confidence = np.where(mask, np.clip(inside_km / (4.0 * cell_km), 0.0, 1.0), 0.0)
        lay(climate, confidence)
        placed.append({"climate": climate, "where": "drawn",
                       "land_km2": round(float(grid.cell_area_km2[mask & land].sum()), 0)})
    return {"moisture": moisture, "moisture_confidence": moisture_conf,
            "temperature": temperature, "temperature_confidence": temperature_conf,
            "placed": placed,
            "confidence": each or [np.zeros(shape) for _zone in zones]}


def _smooth(x):
    t = np.clip(x, 0.0, 1.0)
    return t * t * (3.0 - 2.0 * t)


def apply_zones(climate, grid, land, zones: Sequence[Mapping[str, Any]], *,
                masks: Sequence[np.ndarray] = (),
                mask_climates: Sequence[str] = (),
                seed: int = 0) -> Optional[Dict[str, Any]]:
    """Steer the solved climate toward the zones; None if there are none."""
    if not zones and not len(masks):
        return None
    from .map_intent import apply_climate_intent
    fields = zone_fields(grid, land, zones, masks=masks,
                         mask_climates=mask_climates, seed=seed)
    report = apply_climate_intent(
        climate, fields, land, precip_steer=PRECIP_STEER,
        temp_steer=TEMP_STEER, precip_floor=PRECIP_FLOOR)
    report["zones"] = fields["placed"]
    return report


# ---------------------------------------------------------------------------
# What a zone holds: the check a card and the world built from it share
# ---------------------------------------------------------------------------
#
# A placed desert used to be seen only in the built world: no card showed it
# and no check measured it. A card now applies the zones to a climate of its
# own (`world.card_climate`) and the built world is re-checked against the
# card by the check's id (`world.candidate_promise`), so both answer the same
# question: how much of the zone is the climate it was given.

#: How each climate is told on the ground, cell by cell (:func:`climate_holds`),
#: the share of a placed zone that has to be it (``floor``, percent), and the
#: most of a place the author avoids that may be it (``ceiling``, percent).
#: Desert and dry use the dryness test the biome map is drawn with (Köppen's
#: aridity below 0.5 is desert, below 1 steppe); cold is a coldest season
#: below -3 °C, Köppen's line for snowy winters.
#:
#: The floors are measured (2026-10-12, large zones on the Balanced shape,
#: 240 x 120 cards): a placed desert's share was 23-88% of its zone on 19 of
#: 26 seeds and under 15% on the other 7, so at 25% three cards in four pass.
#: Twelve of those seeds built at Quick passed on ten builds; card and build
#: agreed on eleven, their shares 5.6 points apart at the median (correlation
#: 0.90, the build 2.3 points drier on average). The seeds that fail are a
#: desert placed on a cool continent, where the 150 mm a placed desert is
#: steered to is still too wet for Köppen's test: the check says so rather
#: than pass a zone that is not a desert. A placed dry zone passed 12 of 14
#: cards at 25%, cold 12 of 14 at 30%, wet all 14 at 60%. Warm is not
#: proposed by any phrase yet.
ZONE_TESTS: Dict[str, Dict[str, Any]] = {
    "desert": {"is": "desert", "floor": 25, "ceiling": 25},
    "dry": {"is": "steppe or desert", "floor": 25, "ceiling": 40},
    "wet": {"is": "neither steppe nor desert", "floor": 60, "ceiling": 40},
    "cold": {"is": "frozen in winter", "floor": 30, "ceiling": 30},
    "warm": {"is": "warm all year", "floor": 50, "ceiling": 30},
}
#: The part of a zone its check measures: where its confidence is over half,
#: the area `zone_fields` already reports as the zone's land.
CORE_CONFIDENCE = 0.5


def climate_holds(climate: str, *, aridity, temp_annual, temp_coldest) -> np.ndarray:
    """Where the ground is ``climate``, by the test :data:`ZONE_TESTS` names."""
    if climate == "desert":
        return np.asarray(aridity) < 0.5
    if climate == "dry":
        return np.asarray(aridity) < 1.0
    if climate == "wet":
        return np.asarray(aridity) >= 1.0
    if climate == "cold":
        return np.asarray(temp_coldest) < -3.0
    return np.asarray(temp_annual) >= 18.0


def zone_metric(zone: Mapping[str, Any]) -> str:
    """The metric a zone's share is read under: ``zone_desert_centre_large_share``."""
    return f"zone_{zone['climate']}_{zone['where']}_{zone['size']}_share"


def zone_shares(grid, land: np.ndarray, zones: Sequence[Mapping[str, Any]], *,
                seed: int, aridity, temp_annual, temp_coldest) -> Dict[str, float]:
    """Each zone's share of its own land that is its climate, 0 to 1.

    The zone is resolved on ``land`` exactly as the build resolves it (the
    largest landmass, its centre or side, the same seeded edge), whether or
    not it was applied: a place a rule avoids is measured the same way.
    """
    if not zones:
        return {}
    land = np.asarray(land, dtype=bool)
    fields = zone_fields(grid, land, zones, seed=int(seed))
    area = grid.cell_area_km2
    shares: Dict[str, float] = {}
    for zone, confidence in zip(zones, fields["confidence"]):
        core = (confidence > CORE_CONFIDENCE) & land
        total = float(area[core].sum())
        holds = climate_holds(zone["climate"], aridity=aridity,
                              temp_annual=temp_annual, temp_coldest=temp_coldest)
        shares[zone_metric(zone)] = (round(float(area[core & holds].sum()) / total, 4)
                                     if total > 0 else 0.0)
    return shares


_RULE_LISTS = (("must_have", "must", "Must have"), ("prefer", "prefer", "Prefer"),
               ("avoid", "avoid", "Avoid"))


def _negated(lowered: str, start: int) -> bool:
    from .brief import _NEGATION
    from .metrics import _NOT
    window = lowered[max(0, start - 40):start]
    return bool(_NEGATION.search(window) or _NOT.search(window))


def rule_zones(brief: Mapping[str, Any]) -> List[Dict[str, Any]]:
    """Every Must have, Prefer and Avoid rule that names a climate in a place.

    Read with the description's own phrases (``brief.zone_matches``), so
    "Must have: a large desert in the centre" is the same zone the
    description proposes. A rule is one check, so it is read for the first
    placed climate it names. ``places`` is whether the rule asks for the
    climate (Must have or Prefer) rather than against it (Avoid, or "no
    desert in the centre"), and ``said`` is the rule as the page shows it.
    """
    from .brief import zone_matches
    from .story_contract import rule_text
    rows: List[Dict[str, Any]] = []
    for key, mode, word in _RULE_LISTS:
        for index, rule in enumerate(brief.get(key) or []):
            text = rule_text(rule)
            lowered = text.lower()
            found = zone_matches(lowered)
            if not found:
                continue
            first = found[0]
            places = (mode == "avoid") == _negated(lowered, first["start"])
            rows.append({"key": key, "index": index, "mode": mode, "text": text,
                         "said": f"{word}: {text}", "zone": first["zone"],
                         "places": places, "evidence": first["evidence"],
                         "span": (first["start"], first["end"])})
    return rows


def _same_place(left: Mapping[str, Any], right: Mapping[str, Any]) -> bool:
    return left["climate"] == right["climate"] and left["where"] == right["where"]


def zone_plan(brief: Mapping[str, Any]) -> Dict[str, List[Dict[str, Any]]]:
    """Which zones a card applies, and which it measures.

    ``applied`` are the brief's placed climates, as the build applies them;
    ``measured`` are those and every place a rule says to avoid a climate
    in, which is measured on the climate as it comes and never placed.
    """
    applied = normalise_zones(brief.get("climate_zones"))
    measured = list(applied)
    keys = {zone_metric(zone) for zone in applied}
    for row in rule_zones(brief):
        if row["places"] or zone_metric(row["zone"]) in keys:
            continue
        keys.add(zone_metric(row["zone"]))
        measured.append(row["zone"])
    return {"applied": applied, "measured": measured}


def _where_word(zone: Mapping[str, Any]) -> str:
    return "centre" if zone["where"] == "centre" else zone["where"]


def _placed_check(zone: Mapping[str, Any], mode: str, metrics: Any) -> Dict[str, Any]:
    from .metrics import _measure, _new_check
    test = ZONE_TESTS[zone["climate"]]
    label = (f"Placed {ZONE_CLIMATES[zone['climate']]['label']}, {_where_word(zone)}: "
             f"share of the zone that is {test['is']}")
    check = _new_check("range", mode, mode == "must", label,
                       f"placed {zone['climate']} {zone['where']} {zone['size']}",
                       metric=zone_metric(zone), low=test["floor"], unit="%",
                       method=("Resolved on the largest landmass as the build "
                               f"places it: {describe_zone(zone)}."))
    return _measure(check, metrics, 100)


def _avoided_check(row: Mapping[str, Any], metrics: Any) -> Dict[str, Any]:
    from .metrics import _measure, _new_check
    zone = row["zone"]
    test = ZONE_TESTS[zone["climate"]]
    label = (f"Avoided {ZONE_CLIMATES[zone['climate']]['label']}, {_where_word(zone)}: "
             f"share of that land that is {test['is']}")
    check = _new_check("range", "avoid", True, label, f"avoided {row['text']}",
                       metric=zone_metric(zone), high=test["ceiling"], unit="%",
                       method=("Measured on the climate as it comes, nothing "
                               f"placed: {describe_zone(zone)}."))
    return _measure(check, metrics, 100)


#: Why a rule that places a climate is left to the author until it is placed.
UNPLACED = ("A climate in a place is placed rather than searched for: Apply "
            "“{label}” in What CartoVox read, and each card and the world built "
            "from it are measured for it.")


def zone_checks(brief: Mapping[str, Any], metrics: Any = None
                ) -> Tuple[Dict[Tuple[str, int], Optional[Dict[str, Any]]],
                           List[Dict[str, Any]]]:
    """The checks placed climates make, and the rules that name one.

    Returns ``(by_rule, placed)``. ``by_rule`` maps a rule, as ``(list,
    position)``, to the check that stands for it, or None when another
    rule's check already does. ``placed`` are the checks of placed climates
    no rule asked for.

    A placed climate is measured: a Must have that asks for it makes the
    check a must, otherwise it is a preference. A rule that asks for a
    climate not yet placed is left to the author with the way to place it
    (:data:`UNPLACED`); a rule against one ("Avoid: a desert in the centre")
    places nothing and is measured on the climate as it comes.
    """
    from .metrics import _new_check
    rows = rule_zones(brief)
    by_rule: Dict[Tuple[str, int], Optional[Dict[str, Any]]] = {}
    placed: List[Dict[str, Any]] = []
    for zone in normalise_zones(brief.get("climate_zones")):
        claims = [row for row in rows if row["places"] and _same_place(row["zone"], zone)]
        # "Avoid: no desert in the centre" asks for one as firmly as a must.
        firm = [row for row in claims if row["mode"] != "prefer"]
        check = _placed_check(zone, "must" if firm else "prefer", metrics)
        if not claims:
            placed.append(check)
            continue
        first = (firm or claims)[0]
        for row in claims:
            by_rule[(row["key"], row["index"])] = check if row is first else None
    for row in rows:
        where = (row["key"], row["index"])
        if where in by_rule:
            continue
        if row["places"]:
            label = ("Avoid: " if row["mode"] == "avoid" else "") + row["text"]
            by_rule[where] = _new_check(
                "unread", row["mode"], row["mode"] != "prefer", label, row["text"],
                unmeasured=UNPLACED.format(label=describe_zone(row["zone"])))
        else:
            by_rule[where] = _avoided_check(row, metrics)
    return by_rule, placed


def zone_conflicts(brief: Mapping[str, Any]) -> List[str]:
    """A climate both placed and avoided in the same place."""
    placed = normalise_zones(brief.get("climate_zones"))
    return [f"“{row['said']}” avoids {describe_zone(row['zone'])}, which the "
            "brief places. Remove the placed climate or the rule."
            for row in rule_zones(brief)
            if not row["places"] and any(_same_place(row["zone"], zone) for zone in placed)]


def rule_notes(brief: Mapping[str, Any]) -> List[Tuple[str, str]]:
    """``(list, note)`` for each rule asking for a climate not yet placed."""
    placed = normalise_zones(brief.get("climate_zones"))
    return [(row["key"], f"{row['said'].split(': ', 1)[0]}: “{row['text']}” is "
             "left to you until it is placed. "
             + UNPLACED.format(label=describe_zone(row["zone"])))
            for row in rule_zones(brief)
            if row["places"] and not any(_same_place(row["zone"], zone) for zone in placed)]


# ---------------------------------------------------------------------------
# The saved world, measured the way its card was
# ---------------------------------------------------------------------------

_SAVED_CACHE: "OrderedDict[tuple, Dict[str, float]]" = OrderedDict()
_SAVED_CACHE_MAX = 16
_SAVED_LOCK = threading.Lock()


def saved_zone_metrics(world_dir: str, brief: Mapping[str, Any]) -> Dict[str, float]:
    """Each measured zone's share on the saved world's own climate.

    The zone is resolved on the saved land at the saved seed, as the build
    resolved it, and read on the saved dryness and temperatures. Empty when
    the brief measures no zone or the archive cannot be read.
    """
    import json
    import os

    from .config import CONFIG
    from .manifest import read_json
    from .sphere import Grid

    measured = zone_plan(brief)["measured"]
    if not measured:
        return {}
    archive = os.path.join(world_dir, "world_data.npz")
    try:
        stat = os.stat(archive)
    except OSError:
        return {}
    key = (os.path.realpath(archive), stat.st_mtime_ns, stat.st_size,
           json.dumps(measured, sort_keys=True))
    with _SAVED_LOCK:
        cached = _SAVED_CACHE.get(key)
        if cached is not None:
            _SAVED_CACHE.move_to_end(key)
            return dict(cached)
    saved = read_json(os.path.join(world_dir, "world_config.json"), {}) or {}
    try:
        radius_km = float(saved.get("radius_km") or CONFIG.radius_km)
        seed = int(saved.get("seed") or 0)
        with np.load(archive, allow_pickle=False) as fields:
            land = np.asarray(fields["land"], dtype=bool)
            aridity = np.asarray(fields["aridity"], dtype=np.float64)
            temp_annual = np.asarray(fields["temp_annual"], dtype=np.float64)
            temp_coldest = np.asarray(fields["temp_coldest"], dtype=np.float64)
    except (OSError, KeyError, ValueError, TypeError):
        return {}
    if land.ndim != 2 or aridity.shape != land.shape or not radius_km > 0:
        return {}
    height, width = land.shape
    shares = zone_shares(Grid(int(width), int(height), radius_km), land, measured,
                         seed=seed, aridity=aridity, temp_annual=temp_annual,
                         temp_coldest=temp_coldest)
    with _SAVED_LOCK:
        _SAVED_CACHE[key] = dict(shares)
        _SAVED_CACHE.move_to_end(key)
        while len(_SAVED_CACHE) > _SAVED_CACHE_MAX:
            _SAVED_CACHE.popitem(last=False)
    return shares
