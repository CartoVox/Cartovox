"""The war animator: a campaign's wars, told on the map as they unfold.

A war is a named set of sides (each a realm's colour, or one the game master
picks), the units that fight it (copies of the world's saved regiments and
fleets, or forces made up for it) and where each unit stands on given
campaign days. Between two of a unit's dated places it marches along the
world's roads, or sails its sea lanes, by the route finder Travel uses
(world/travel.py): it sets out on the first day, keeps the pace the route
gives, and waits where it arrives. A dated place it cannot reach in time is
said, with the day it would arrive instead.

Beside the units a war holds shapes that change over time: frontlines (a
line drawn on several days, morphing from one to the next), sieges (a ring
and a day count at a settlement), supply lines (dashed, along a route),
blockades (an arc across a strait or a port's mouth) and territory (a
realm's fill over an outline, from one day to another). Battles are the
campaign's own kept battles (world/campaign_battles.py): at its day a
battle flashes at its place with the losses its result gave, and the
troop-strength ticker of each side drops by them.

The war is saved inside its campaign (campaigns.json) like the board and
the battle log: author data that survives a rebuild. Its places are kept by
id and by where they stood, so a rebuild's moved marks follow them
(world/rebuild_follow.py) and a place whose id now names another town is
found again by where it stood (:func:`_resolve_place`).

:func:`plan` reads a war for playing: each unit's routed legs with the days
it sets out and arrives, every warning, the battles with their losses, the
ticker's steps and the date of every day in the war. The page interpolates
along it (web/war-timeline.js); nothing here changes a world.
"""
from __future__ import annotations

import math
import os
import threading
from collections import OrderedDict
from typing import Any, Dict, List, Mapping, Optional, Tuple

from . import annotations as anno
from .ui_text import Figure, Text, messages

MAX_WARS = 24
MAX_SIDES = 8
MAX_UNITS = 60
MAX_KEYFRAMES = 60
MAX_SHAPES = 200
MAX_VERSIONS = 40
MAX_POINTS = 200
MAX_BATTLES = 40
MAX_DAY = 1_000_000
MAX_STRENGTH = 10_000_000
#: The longest war whose every day is dated for the date bar. A longer one
#: is still played; its bar is dated every so many days.
MAX_DATED_DAYS = 3650
#: Points kept of a routed leg for the page; the leg's length is measured on
#: the whole path.
MAX_LEG_POINTS = 400
#: A unit's place counts as reached when it arrives within this much of a day.
LATE_TOLERANCE_DAYS = 0.5
#: How far a dated place may lie from a settlement and still be that
#: settlement's, in km: a click on the town's marker.
SNAP_KM = 40.0
SHAPE_KINDS = ("frontline", "siege", "supply", "blockade", "territory")
#: The ways a unit travels between dated places (world/travel_settings.py).
MODE = {"army": "march", "fleet": "ship"}
SIDE_COLOURS = ("#b3352b", "#2f5f9e", "#3f7d3a", "#c58a1d", "#6c4a9e", "#1f7f86", "#8c5a3c", "#555555")
ARMY_UNITS = ("infantry", "archers", "cavalry", "siege")
FLEET_UNITS = ("warships", "transports", "crew", "marines")

_text = anno.text


# ---------------------------------------------------------------------------
# The war as saved
# ---------------------------------------------------------------------------

def _day(value: Any, default: int = 0) -> int:
    try:
        return max(0, min(MAX_DAY, int(value)))
    except (TypeError, ValueError):
        return default


def _optional_day(value: Any) -> Optional[int]:
    return None if value in (None, "") else _day(value)


def _realm(value: Any) -> str:
    realm = _text(value, 20)
    return realm if realm[:1] == "C" and realm[1:].isdigit() else ""


def _place(value: Any) -> Optional[Dict[str, Any]]:
    """A dated place: a settlement's id and name, and where it stood."""
    if not isinstance(value, Mapping):
        return None
    try:
        lat, lon = anno.latitude(value.get("lat")), anno.longitude(value.get("lon"))
    except ValueError:
        return None
    return {"place_id": _text(value.get("place_id"), 40), "name": _text(value.get("name"), 120),
            "lat": lat, "lon": lon}


def _keyframe(value: Any) -> Optional[Dict[str, Any]]:
    place = _place(value)
    if place is None:
        return None
    return {"day": _day(value.get("day")), **place}


def _units(kind: str, value: Any) -> Dict[str, int]:
    value = value if isinstance(value, Mapping) else {}
    out = {}
    for key in FLEET_UNITS if kind == "fleet" else ARMY_UNITS:
        try:
            out[key] = max(0, min(MAX_STRENGTH, int(value.get(key) or 0)))
        except (TypeError, ValueError):
            out[key] = 0
    return out


def strength(kind: str, units: Mapping[str, Any]) -> int:
    """The people in a unit: every arm of an army, a fleet's crew and marines."""
    keys = ("crew", "marines") if kind == "fleet" else ARMY_UNITS
    return int(sum(int(units.get(key) or 0) for key in keys))


def _unit(value: Mapping[str, Any]) -> Dict[str, Any]:
    kind = "fleet" if value.get("kind") == "fleet" else "army"
    frames = [row for row in (_keyframe(item) for item in (value.get("keyframes") or [])[:MAX_KEYFRAMES]) if row]
    frames.sort(key=lambda row: row["day"])
    return {"id": _text(value.get("id"), 80) or anno.identifier("unit"),
            "name": _text(value.get("name"), 120) or ("Fleet" if kind == "fleet" else "Army"),
            "side_id": _text(value.get("side_id"), 40),
            "kind": kind,
            # The saved regiment or fleet it was copied from, if any: battles
            # find their losses on it by this id.
            "source_id": _text(value.get("source_id"), 160),
            "units": _units(kind, value.get("units")),
            "keyframes": frames}


def _side(value: Mapping[str, Any], index: int) -> Dict[str, Any]:
    return {"id": _text(value.get("id"), 40) or f"side_{index + 1}",
            "name": _text(value.get("name"), 80) or f"Side {index + 1}",
            "realm": _realm(value.get("realm")),
            # "" takes the realm's colour, or the war's own for its place.
            "colour": anno.colour(value.get("colour"), "")}


def _version(value: Any) -> Optional[Dict[str, Any]]:
    if not isinstance(value, Mapping):
        return None
    try:
        points = anno.vertices(value.get("points"), limit=MAX_POINTS, label="frontline")
    except ValueError:
        return None
    return {"day": _day(value.get("day")), "points": points}


def _shape(value: Mapping[str, Any]) -> Dict[str, Any]:
    kind = value.get("kind")
    if kind not in SHAPE_KINDS:
        raise ValueError("Unknown war shape")
    row = {"id": _text(value.get("id"), 80) or anno.identifier(kind), "kind": kind,
           "side_id": _text(value.get("side_id"), 40), "label": _text(value.get("label"), 120)}
    if kind == "frontline":
        versions = [item for item in (_version(v) for v in (value.get("versions") or [])[:MAX_VERSIONS]) if item]
        if not versions:
            raise ValueError("A frontline needs at least one dated line")
        versions.sort(key=lambda item: item["day"])
        row["versions"] = versions
        row["until_day"] = _optional_day(value.get("until_day"))
        return row
    start = _day(value.get("from_day"))
    until = _optional_day(value.get("until_day"))
    row["from_day"], row["until_day"] = start, None if until is None else max(start, until)
    if kind == "siege":
        place = _place(value.get("place"))
        if place is None:
            raise ValueError("A siege needs its settlement")
        row["place"] = place
    elif kind == "supply":
        start_place, end_place = _place(value.get("from")), _place(value.get("to"))
        if start_place is None or end_place is None:
            raise ValueError("A supply line needs both ends")
        row["from"], row["to"] = start_place, end_place
        row["mode"] = "ship" if value.get("mode") == "ship" else "march"
    elif kind == "blockade":
        row["points"] = anno.vertices(value.get("points"), minimum=2, limit=2, label="blockade")
    else:
        row["realm"] = _realm(value.get("realm"))
        row["points"] = anno.vertices(value.get("points"), minimum=3, limit=MAX_POINTS, label="territory")
    return row


def _battle(value: Any) -> Optional[Dict[str, Any]]:
    if not isinstance(value, Mapping):
        return None
    battle_id = _text(value.get("battle_id"), 80)
    if not battle_id:
        return None
    sides = value.get("sides") if isinstance(value.get("sides"), Mapping) else {}
    return {"battle_id": battle_id,
            # Which war side each of the battle's sides fought for; a side
            # not named here is matched by its saved forces (:func:`_battle_sides`).
            "sides": {_text(key, 40): _text(side, 40) for key, side in list(sides.items())[:8] if _text(side, 40)}}


def clean_war(value: Mapping[str, Any]) -> Dict[str, Any]:
    if not isinstance(value, Mapping):
        raise ValueError("Send the war")
    sides, seen = [], set()
    for index, item in enumerate((value.get("sides") or [])[:MAX_SIDES]):
        if isinstance(item, Mapping):
            side = _side(item, index)
            if side["id"] not in seen:
                seen.add(side["id"])
                sides.append(side)
    units = anno.normalise_children(value.get("units"), _unit, MAX_UNITS)
    battles, taken = [], set()
    for item in (value.get("battles") or [])[:MAX_BATTLES]:
        row = _battle(item)
        if row and row["battle_id"] not in taken:
            taken.add(row["battle_id"])
            battles.append(row)
    return {"id": _text(value.get("id"), 80) or anno.identifier("war"),
            "title": _text(value.get("title"), 120) or "War",
            "subtitle": _text(value.get("subtitle"), 200),
            "title_card": bool(value.get("title_card", True)),
            "start_day": _optional_day(value.get("start_day")),
            "end_day": _optional_day(value.get("end_day")),
            "sides": sides,
            "units": units,
            "shapes": anno.normalise_children(value.get("shapes"), _shape, MAX_SHAPES),
            "battles": battles,
            "created_at": anno.timestamp(value.get("created_at")),
            "updated_at": anno.timestamp(value.get("updated_at"))}


def clean(value: Any) -> List[Dict[str, Any]]:
    rows, seen = [], set()
    for item in value if isinstance(value, list) else []:
        try:
            war = clean_war(item)
        except (TypeError, ValueError):
            continue
        if war["id"] not in seen:
            seen.add(war["id"])
            rows.append(war)
    return rows[:MAX_WARS]


def save(campaign: Dict[str, Any], war: Any) -> Dict[str, Any]:
    row = clean_war(war)
    wars = [item for item in campaign.get("wars") or [] if item["id"] != row["id"]]
    if len(wars) >= MAX_WARS:
        raise ValueError(Text("A campaign holds up to {count} wars; remove one first.", count=MAX_WARS))
    campaign["wars"] = wars + [row]
    return row


def delete(campaign: Dict[str, Any], war_id: Any) -> None:
    campaign["wars"] = [item for item in campaign.get("wars") or [] if item["id"] != str(war_id or "")]


# ---------------------------------------------------------------------------
# Places and routes
# ---------------------------------------------------------------------------

def _km(lat1: float, lon1: float, lat2: float, lon2: float, radius: float) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * radius * math.asin(min(1.0, math.sqrt(a)))


def _radius_km(world_dir: str) -> float:
    from .manifest import read_json
    config = read_json(os.path.join(world_dir, "world_config.json"), {}) or {}
    try:
        radius = float(config.get("radius_km") or 6371.0)
    except (TypeError, ValueError):
        radius = 6371.0
    return radius if math.isfinite(radius) and radius > 0 else 6371.0


def places(world_dir: str) -> List[Dict[str, Any]]:
    """The settlements a unit can be dated at, as Travel lists them."""
    from .travel_inputs import travel_places
    try:
        rows = travel_places(world_dir)["places"]
    except (OSError, ValueError, KeyError, TypeError):
        return []
    return [{"id": row["id"], "name": row["name"], "lat": round(float(row["lat"]), 4),
             "lon": round(float(row["lon"]), 4), "port": "ship" in (row.get("modes") or [])} for row in rows]


def _resolve_place(place: Mapping[str, Any], by_id: Mapping[str, Mapping[str, Any]],
                   rows: List[Mapping[str, Any]], radius: float) -> Optional[Mapping[str, Any]]:
    """The settlement a dated place means now: its id while that settlement
    still stands where the place was kept, else the settlement nearest where
    it stood, within :data:`SNAP_KM`; None for a place in open country or at sea."""
    lat, lon = place["lat"], place["lon"]
    held = by_id.get(place.get("place_id") or "")
    if held is not None and _km(lat, lon, held["lat"], held["lon"], radius) <= SNAP_KM:
        return held
    best, best_km = None, SNAP_KM
    for row in rows:
        km = _km(lat, lon, row["lat"], row["lon"], radius)
        if km <= best_km:
            best, best_km = row, km
    return best


#: Solved legs kept between reads, by world folder, its saved ground's
#: stamp, the two places and the way of travel.
_LEGS: "OrderedDict[tuple, Optional[Dict[str, Any]]]" = OrderedDict()
_LEGS_LOCK = threading.Lock()
_LEGS_KEPT = 512


def _stamp(world_dir: str) -> tuple:
    from .freshness import stat_stamp
    return tuple(stat_stamp(os.path.join(world_dir, name))
                 for name in ("world_data.npz", "world_summary.json", "atlas_source.json"))


def _thin(path: List[List[float]], limit: int = MAX_LEG_POINTS) -> List[List[float]]:
    if len(path) <= limit:
        return [[round(p[0], 4), round(p[1], 4)] for p in path]
    step = (len(path) - 1) / (limit - 1)
    picked = [path[round(i * step)] for i in range(limit)]
    return [[round(p[0], 4), round(p[1], 4)] for p in picked]


def _solve(world_dir: str, context: Any, start_id: str, end_id: str, mode: str) -> Optional[Dict[str, Any]]:
    """The route between two settlements as Travel solves it, or None when
    no route of this kind joins them."""
    key = (os.path.realpath(world_dir), _stamp(world_dir), start_id, end_id, mode)
    with _LEGS_LOCK:
        if key in _LEGS:
            _LEGS.move_to_end(key)
            return _LEGS[key]
    from .travel import solve_travel_route
    from .travel_ground import TravelRouteUnavailable
    try:
        result = solve_travel_route(world_dir, start_id, end_id, mode=mode, brief=True,
                                    alternatives=False, context=context)
        leg = {"path": _thin(result["route"]["coordinates"]), "km": float(result["distance_km"]),
               "days": float(result["travel_days"])}
    except (TravelRouteUnavailable, ValueError, KeyError):
        leg = None
    with _LEGS_LOCK:
        _LEGS[key] = leg
        while len(_LEGS) > _LEGS_KEPT:
            _LEGS.popitem(last=False)
    return leg


def _straight(a: Mapping[str, Any], b: Mapping[str, Any], mode: str, radius: float) -> Dict[str, Any]:
    """A leg drawn straight, at the mode's open-country pace, where no route joins two places."""
    from .travel_settings import MODES
    km = _km(a["lat"], a["lon"], b["lat"], b["lon"], radius)
    speed = float(MODES[mode]["speed_km_day"])
    return {"path": [[a["lon"], a["lat"]], [b["lon"], b["lat"]]], "km": km, "days": km / speed}


class _Router:
    """The legs of one plan, sharing one routing context."""

    def __init__(self, world_dir: str):
        from .travel import RoutingContext
        self.world_dir = world_dir
        self.context = RoutingContext(world_dir)
        self.radius = _radius_km(world_dir)
        self.places = places(world_dir)
        self.by_id = {row["id"]: row for row in self.places}

    def resolve(self, place: Mapping[str, Any]) -> Optional[Mapping[str, Any]]:
        return _resolve_place(place, self.by_id, self.places, self.radius)

    def leg(self, a: Mapping[str, Any], b: Mapping[str, Any], mode: str) -> Tuple[Dict[str, Any], bool]:
        """The leg from a to b and whether it follows a route."""
        start, end = self.resolve(a), self.resolve(b)
        if start is not None and end is not None and start["id"] == end["id"]:
            return {"path": [[a["lon"], a["lat"]], [b["lon"], b["lat"]]], "km": 0.0, "days": 0.0}, True
        if start is not None and end is not None:
            solved = _solve(self.world_dir, self.context, start["id"], end["id"], mode)
            if solved is not None:
                return solved, True
        return _straight(a, b, mode, self.radius), False


# ---------------------------------------------------------------------------
# Reading a war for playing
# ---------------------------------------------------------------------------

def _warning(kind: str, text: Text, **ids: str) -> Dict[str, Any]:
    row = {"kind": kind, "text": text, **ids}
    row["i18n"] = messages(row, ("text",))
    return row


def unit_legs(unit: Mapping[str, Any], router: Any, label) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """A unit's legs between its dated places, and what cannot be done in time.

    Each leg sets out on its first place's day, or on the day the unit got
    there if it was late, and arrives after the route's travel days. A leg
    that arrives after its place's day is late: the warning says when it
    would arrive, and the next leg sets out from then.
    """
    mode = MODE[unit["kind"]]
    frames = unit["keyframes"]
    legs, warnings = [], []
    ready = float(frames[0]["day"]) if frames else 0.0
    for a, b in zip(frames, frames[1:]):
        leg, routed = router.leg(a, b, mode)
        depart = max(float(a["day"]), ready)
        arrive = depart + leg["days"]
        late = arrive > b["day"] + LATE_TOLERANCE_DAYS
        row = {"from": a, "to": b, "depart_day": round(depart, 3), "arrive_day": round(arrive, 3),
               "due_day": b["day"], "km": round(leg["km"], 1), "days": round(leg["days"], 2),
               "path": leg["path"], "routed": routed, "late": late,
               "arrival_label": label(math.ceil(arrive - 1e-9))}
        if isinstance(row["arrival_label"], Text):
            row["i18n"] = messages(row, ("arrival_label",))
        legs.append(row)
        where = b["name"] or Text("its next place")
        if not routed and (a["place_id"] or b["place_id"]):
            warnings.append(_warning("unrouted", Text(
                "No road or sea lane joins {from_place} and {to_place} for {unit}; it is drawn straight across.",
                from_place=a["name"] or Text("its last place"), to_place=where, unit=unit["name"]),
                unit_id=unit["id"]))
        if late:
            warnings.append(_warning("late", Text(
                "{unit} cannot reach {place} by {due}: the way takes {days} days, so it arrives on {arrival}.",
                unit=unit["name"], place=where, due=label(b["day"]), days=Figure(leg["days"], ".1f"),
                arrival=row["arrival_label"]), unit_id=unit["id"]))
        ready = max(arrive, float(b["day"]))
    return legs, warnings


def _battle_sides(entry: Mapping[str, Any], battle: Mapping[str, Any], war: Mapping[str, Any]) -> Dict[str, str]:
    """Which war side each side of a battle fought for.

    Named in the war first; else the side whose units were copied from the
    saved forces in it; else the war side of the same name; else in turn."""
    by_source = {unit["source_id"]: unit["side_id"] for unit in war["units"] if unit["source_id"]}
    by_name = {side["name"].casefold(): side["id"] for side in war["sides"]}
    ids = [side["id"] for side in war["sides"]]
    chosen = dict(entry.get("sides") or {})
    out = {}
    for index, side in enumerate((battle.get("setup") or {}).get("sides") or []):
        ident = side.get("id")
        if chosen.get(ident) in ids:
            out[ident] = chosen[ident]
            continue
        found = next((by_source[item["source_id"]] for item in side.get("contingents") or []
                      if item.get("source_id") in by_source), None)
        if found is None:
            found = by_name.get(str(side.get("name") or "").casefold())
        if found is None and index < len(ids):
            found = ids[index]
        if found is not None:
            out[ident] = found
    return out


def battles_of(war: Mapping[str, Any], campaign: Mapping[str, Any]) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """The war's battles as they are played: day, place, each war side's
    numbers and losses from the kept result; and the battles no longer kept."""
    kept = {row["id"]: row for row in campaign.get("battles") or []}
    rows, warnings = [], []
    for entry in war["battles"]:
        battle = kept.get(entry["battle_id"])
        if battle is None:
            warnings.append(_warning("battle", Text("A battle in this war is no longer in the battle log."),
                                     battle_id=entry["battle_id"]))
            continue
        mapping = _battle_sides(entry, battle, war)
        place = battle.get("place") or {}
        result = battle.get("result") or {}
        sides = []
        for side in result.get("sides") or []:
            sides.append({"battle_side": side.get("side"), "war_side": mapping.get(side.get("side"), ""),
                          "name": side.get("name") or "", "start": int(side.get("start_people") or 0),
                          "lost": int(side.get("lost_people") or 0),
                          "lost_ships": int(side.get("lost_ships") or 0), "routed": bool(side.get("routed"))})
        winner = result.get("winner")
        row = {"battle_id": battle["id"], "title": battle.get("title") or "Battle", "day": int(battle.get("day") or 0),
               "lat": float(place.get("lat", (battle.get("setup") or {}).get("place", {}).get("lat", 0.0))),
               "lon": float(place.get("lon", (battle.get("setup") or {}).get("place", {}).get("lon", 0.0))),
               "outcome": result.get("outcome") or "", "winner_side": mapping.get(winner, "") if winner else "",
               "sides": sides, "losses": _unit_losses(battle, war)}
        if battle.get("i18n"):
            row["i18n"] = {key: value for key, value in battle["i18n"].items() if key == "title"}
        rows.append(row)
    rows.sort(key=lambda row: row["day"])
    return rows, warnings


def _unit_losses(battle: Mapping[str, Any], war: Mapping[str, Any]) -> Dict[str, int]:
    """The people each war unit lost in a battle, by the saved force it was copied from."""
    by_source = {unit["source_id"]: unit for unit in war["units"] if unit["source_id"]}
    sources = {}
    for side in (battle.get("setup") or {}).get("sides") or []:
        for item in side.get("contingents") or []:
            if item.get("source_id") in by_source:
                sources[item.get("id")] = by_source[item["source_id"]]
    out: Dict[str, int] = {}
    for side in (battle.get("result") or {}).get("sides") or []:
        for item in side.get("contingents") or []:
            unit = sources.get(item.get("id"))
            if unit is None:
                continue
            lost = item.get("lost") or {}
            keys = ("crew", "marines") if unit["kind"] == "fleet" else ARMY_UNITS
            out[unit["id"]] = out.get(unit["id"], 0) + int(sum(int(lost.get(key) or 0) for key in keys))
    return out


def ticker(war: Mapping[str, Any], battles: List[Mapping[str, Any]]) -> List[Dict[str, Any]]:
    """Each side's troop strength through the war: its units' people at the
    start, less each battle's losses on the battle's day."""
    rows = []
    for side in war["sides"]:
        start = sum(strength(unit["kind"], unit["units"]) for unit in war["units"] if unit["side_id"] == side["id"])
        now, steps = start, []
        for battle in battles:
            lost = sum(row["lost"] for row in battle["sides"] if row["war_side"] == side["id"])
            if lost:
                now = max(0, now - lost)
                steps.append({"day": battle["day"], "strength": now, "battle_id": battle["battle_id"]})
        rows.append({"side_id": side["id"], "start": start, "steps": steps})
    return rows


def strength_on(rows: List[Mapping[str, Any]], side_id: str, day: float) -> int:
    """A side's strength on a day, from :func:`ticker`'s steps."""
    row = next((item for item in rows if item["side_id"] == side_id), None)
    if row is None:
        return 0
    value = row["start"]
    for step in row["steps"]:
        if step["day"] <= day:
            value = step["strength"]
    return value


def _span(war: Mapping[str, Any], legs: Mapping[str, List[Mapping[str, Any]]],
          battles: List[Mapping[str, Any]], clock_day: int) -> Tuple[int, int]:
    days: List[float] = []
    for unit in war["units"]:
        days.extend(frame["day"] for frame in unit["keyframes"])
        days.extend(leg["arrive_day"] for leg in legs.get(unit["id"], []))
    for shape in war["shapes"]:
        if shape["kind"] == "frontline":
            days.extend(version["day"] for version in shape["versions"])
        else:
            days.append(shape["from_day"])
            if shape["until_day"] is not None:
                days.append(shape["until_day"])
    days.extend(battle["day"] for battle in battles)
    start = war["start_day"] if war["start_day"] is not None else int(min(days)) if days else clock_day
    end = war["end_day"] if war["end_day"] is not None else int(math.ceil(max(days))) if days else start + 30
    return start, max(start + 1, end)


def plan(world_dir: str, campaign: Mapping[str, Any], war: Any, *, router: Any = None) -> Dict[str, Any]:
    """A war read for playing on the map and for exporting (module docstring)."""
    from .campaign import campaign_calendar, clock_label, day_label, world_calendar, world_realms
    war = clean_war(war)
    calendar = world_calendar(world_dir)
    design = campaign_calendar(world_dir, campaign, calendar)
    clock = campaign.get("clock") or {}

    def label(day: int):
        return day_label(calendar, clock, int(day), design)

    def long_label(day: int):
        return clock_label(calendar, {**clock, "day": int(day)}, design)

    router = router or _Router(world_dir)
    realms = {row["key"]: row for row in world_realms(world_dir)}
    sides = []
    for index, side in enumerate(war["sides"]):
        colour = (side["colour"] or (realms[side["realm"]]["colour"] if side["realm"] in realms else "")
                  or SIDE_COLOURS[index % len(SIDE_COLOURS)])
        sides.append({**side, "colour": colour})
    warnings: List[Dict[str, Any]] = []
    known = {side["id"] for side in sides}
    units, legs_by_unit = [], {}
    for unit in war["units"]:
        legs, said = unit_legs(unit, router, label)
        legs_by_unit[unit["id"]] = legs
        warnings.extend(said)
        if unit["side_id"] not in known:
            warnings.append(_warning("side", Text("{unit} fights for no side of this war.", unit=unit["name"]),
                                     unit_id=unit["id"]))
        if not unit["keyframes"]:
            warnings.append(_warning("place", Text("{unit} has no dated place yet, so it is not on the map.",
                                                   unit=unit["name"]), unit_id=unit["id"]))
        units.append({**unit, "strength": strength(unit["kind"], unit["units"]), "legs": legs})
    battles, said = battles_of(war, campaign)
    warnings.extend(said)
    shapes = []
    for shape in war["shapes"]:
        row = dict(shape)
        if shape["kind"] == "supply":
            leg, routed = router.leg(shape["from"], shape["to"], shape["mode"])
            row["path"], row["routed"] = leg["path"], routed
        elif shape["kind"] == "territory" and shape["realm"] in realms:
            row["colour"] = realms[shape["realm"]]["colour"]
        shapes.append(row)
    start, end = _span(war, legs_by_unit, battles, int(clock.get("day") or 0))
    step = max(1, math.ceil((end - start + 1) / MAX_DATED_DAYS))
    dates = []
    for day in range(start, end + 1, step):
        row = {"day": day, "label": label(day), "long": long_label(day)}
        said_row = messages(row, ("label", "long"))
        if said_row:
            row["i18n"] = said_row
        dates.append(row)
    return {"war_id": war["id"], "title": war["title"], "subtitle": war["subtitle"],
            "title_card": war["title_card"], "start_day": start, "end_day": end, "date_step": step,
            "sides": sides, "units": units, "shapes": shapes, "battles": battles,
            "ticker": ticker(war, battles), "warnings": warnings, "dates": dates,
            "places": router.places, "realms": list(realms.values())}
