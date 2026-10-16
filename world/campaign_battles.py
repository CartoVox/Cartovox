"""The campaign's battle log: battles fought with the simulator, kept with the campaign.

A game master sets a battle up (sides of saved regiments and fleets or quick
forces, a place, a campaign day, a few options), fights it with
world/battle_sim.py, and may keep it in the campaign's log. A kept battle can
then be applied: its losses come off the saved forces *in this campaign* (the
world's own military lore never changes, as for campaign tokens), and the
beaten are marked routed. Applying is undone exactly, because a force's
strength is never stored: it is read as the saved record less the losses of
every applied battle (:func:`force_states`).

Battles are the game master's. A battle shown to players appears in player
mode and the player handout as its player summary only: who met where and
when, who held the field and how costly it was -- never the numbers, the
modifiers or the dice.

The log is saved inside the campaign (campaigns.json), and every change
names the revision it was made from, as the campaign board's saves do: a
change made from an older read is refused with the log as it now stands.
"""

from __future__ import annotations

import hashlib
import json
import random
from typing import Any, Dict, List, Mapping, Optional

from . import annotations as anno
from . import battle_sim
from .ui_text import Text, kept, messages

MAX_BATTLES = 200
MAX_SIDES = 4
MAX_CONTINGENTS = 12
MAX_UNITS = 1_000_000
MAX_SEED = 2 ** 31 - 1
OPTIONS_WEATHER = ("auto",) + battle_sim.WEATHER

_text = anno.text


class BattleConflict(Exception):
    """A change made from an older read of the battle log than the one saved now."""

    def __init__(self, battles: List[Dict[str, Any]], held: str):
        super().__init__(Text("The battle log changed in another window since this one read it. "
                              "It now shows the saved log; make your change again."))
        self.battles = battles
        self.revision = held


# ---------------------------------------------------------------------------
# The log as saved
# ---------------------------------------------------------------------------

def _seed(value: Any) -> int:
    try:
        return max(0, min(MAX_SEED, int(value)))
    except (TypeError, ValueError):
        return 0


def _record(value: Any) -> Optional[Dict[str, Any]]:
    if not isinstance(value, Mapping) or not isinstance(value.get("result"), Mapping):
        return None
    ident = _text(value.get("id"), 80)
    if not ident:
        return None
    try:
        day = max(0, min(1_000_000, int(value.get("day") or 0)))
    except (TypeError, ValueError):
        day = 0
    return {
        "id": ident,
        "title": _text(value.get("title"), 160) or "Battle",
        "day": day,
        "place": dict(value.get("place") or {}) if isinstance(value.get("place"), Mapping) else {},
        "weather": dict(value.get("weather") or {}) if isinstance(value.get("weather"), Mapping) else {},
        "setup": dict(value.get("setup") or {}) if isinstance(value.get("setup"), Mapping) else {},
        "seed": _seed(value.get("seed")),
        "result": dict(value["result"]),
        "player_summary": _text(value.get("player_summary"), 1200),
        "i18n": kept({**value, "title": _text(value.get("title"), 160) or "Battle",
                      "player_summary": _text(value.get("player_summary"), 1200)}, ("title", "player_summary")),
        # GM-only until shown; applied losses are read back by force_states.
        "player_visible": bool(value.get("player_visible", False)),
        "applied": bool(value.get("applied", False)),
        "applied_at": anno.timestamp(value["applied_at"]) if value.get("applied_at") else None,
        "created_at": anno.timestamp(value.get("created_at")),
    }


def clean(value: Any) -> List[Dict[str, Any]]:
    rows, seen = [], set()
    for item in value if isinstance(value, list) else []:
        record = _record(item)
        if record and record["id"] not in seen:
            seen.add(record["id"])
            rows.append(record)
    return rows[-MAX_BATTLES:]


def revision(battles: Any) -> str:
    """What a change names: the hash of the log as it would be saved."""
    text = json.dumps(clean(battles), sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def _check(campaign: Mapping[str, Any], made_from: Any) -> None:
    if not isinstance(made_from, str) or not made_from:
        raise ValueError(Text("This change did not say which saved battle log it changes. "
                              "Reload the campaign and make the change again."))
    held = revision(campaign.get("battles"))
    if made_from != held:
        raise BattleConflict(clean(campaign.get("battles")), held)


def _find(campaign: Mapping[str, Any], battle_id: Any) -> Dict[str, Any]:
    battle = next((row for row in campaign.get("battles") or [] if row["id"] == str(battle_id or "")), None)
    if battle is None:
        raise KeyError(Text("Battle not found"))
    return battle


# ---------------------------------------------------------------------------
# The forces: what each saved force has left in this campaign
# ---------------------------------------------------------------------------

def force_states(campaign: Mapping[str, Any], sources: List[Mapping[str, Any]]) -> Dict[str, Dict[str, Any]]:
    """Each saved force that has been in an applied battle: lost, left, routed.

    Read from the applied battles in campaign order, never stored, so undoing
    a battle gives back exactly what it took.
    """
    by_id = {row["id"]: row for row in sources}
    states: Dict[str, Dict[str, Any]] = {}
    battles = sorted((row for row in campaign.get("battles") or [] if row.get("applied")),
                     key=lambda row: (row["day"], row.get("applied_at") or 0, row["created_at"]))
    for battle in battles:
        sources_of = {}
        for side in battle["setup"].get("sides") or []:
            for item in side.get("contingents") or []:
                if item.get("source") == "saved" and item.get("source_id"):
                    sources_of[item["id"]] = item["source_id"]
        for side in battle["result"].get("sides") or []:
            for item in side.get("contingents") or []:
                source = sources_of.get(item.get("id"))
                if not source:
                    continue
                state = states.setdefault(source, {"lost": {}, "battles": [], "routed": False})
                for key, number in (item.get("lost") or {}).items():
                    state["lost"][key] = state["lost"].get(key, 0) + int(number)
                state["battles"].append(battle["id"])
                state["routed"] = bool(side.get("routed"))
    for source_id, state in states.items():
        units = (by_id.get(source_id) or {}).get("source", {}).get("snapshot", {}).get("units") or {}
        state["left"] = {key: max(0, int(units.get(key, 0)) - state["lost"].get(key, 0)) for key in units}
    return states


# ---------------------------------------------------------------------------
# Setting a battle up and fighting it
# ---------------------------------------------------------------------------

def _units(value: Any, keys) -> Dict[str, int]:
    value = value if isinstance(value, Mapping) else {}
    out = {}
    for key in keys:
        try:
            number = int(value.get(key) or 0)
        except (TypeError, ValueError):
            number = 0
        out[key] = max(0, min(MAX_UNITS, number))
    return out


def setup_sides(setup: Mapping[str, Any], sources: List[Mapping[str, Any]],
                states: Mapping[str, Mapping[str, Any]]) -> List[Dict[str, Any]]:
    """The sides as fought: every contingent with its kind, name, units and quality."""
    by_id = {row["id"]: row for row in sources}
    raw = setup.get("sides") if isinstance(setup.get("sides"), list) else []
    if len(raw) < 2:
        raise ValueError(Text("Choose at least two sides."))
    if len(raw) > MAX_SIDES:
        raise ValueError(Text("A battle has at most {count} sides.", count=MAX_SIDES))
    sides, seen, count = [], set(), 0
    for index, side in enumerate(raw, 1):
        side = side if isinstance(side, Mapping) else {}
        ident = _text(side.get("id"), 40) or f"side_{index}"
        if ident in seen:
            ident = f"side_{index}"
        seen.add(ident)
        contingents = []
        for item in (side.get("contingents") if isinstance(side.get("contingents"), list) else [])[:MAX_CONTINGENTS]:
            if not isinstance(item, Mapping):
                continue
            count += 1
            quality = _text(item.get("quality"), 20)
            chosen = quality in battle_sim.QUALITY
            quality = quality if chosen else "regular"
            if item.get("source") == "saved":
                row = by_id.get(_text(item.get("source_id"), 160))
                if row is None:
                    raise ValueError(Text("A saved regiment or fleet in this battle is no longer in the world's "
                                          "military lore. Reload the campaign and choose again."))
                # A saved force fights at the quality read from its type and its
                # realm's history (world/force_quality.py) unless the GM chose one.
                if not chosen:
                    quality = (row.get("quality") or {}).get("quality") or "regular"
                saved = row["source"]["snapshot"]["units"]
                left = (states.get(row["id"]) or {}).get("left")
                units = dict(left) if left is not None else dict(saved)
                keys = battle_sim.FLEET_UNITS if row["kind"] == "fleet" else battle_sim.ARMY_UNITS
                contingents.append({"id": f"k{count}", "source": "saved", "source_id": row["id"],
                                    "name": row["name"], "kind": row["kind"], "quality": quality,
                                    "units": _units(units, keys)})
            else:
                kind = "fleet" if item.get("kind") == "fleet" else "army"
                keys = battle_sim.FLEET_UNITS if kind == "fleet" else battle_sim.ARMY_UNITS
                units = _units(item.get("units"), keys)
                if kind == "fleet" and not units["crew"]:
                    # A quick fleet is crewed as the military model crews ships.
                    from .regiments import TRANSPORT_CREW, WARSHIP_CREW
                    units["crew"] = units["warships"] * WARSHIP_CREW + units["transports"] * TRANSPORT_CREW
                contingents.append({"id": f"k{count}", "source": "custom",
                                    "name": _text(item.get("name"), 120) or ("Quick fleet" if kind == "fleet" else "Quick force"),
                                    "kind": kind, "quality": quality, "units": units})
        if not contingents:
            named = _text(side.get("name"), 80)
            raise ValueError(Text("Give {side} at least one force.", side=named) if named
                             else Text("Give side {number} at least one force.", number=index))
        name = _text(side.get("name"), 80) or " and ".join(item["name"] for item in contingents[:2])
        role = side.get("role") if side.get("role") in ("attack", "defend") else "attack"
        sides.append({"id": ident, "name": name, "role": role, "contingents": contingents})
    used = [item["source_id"] for side in sides for item in side["contingents"] if item["source"] == "saved"]
    if len(used) != len(set(used)):
        raise ValueError(Text("A saved force can fight on one side only."))
    return sides


def _options(setup: Mapping[str, Any], sides: List[Mapping[str, Any]]) -> Dict[str, Any]:
    value = setup.get("options") if isinstance(setup.get("options"), Mapping) else {}
    walls = _text(value.get("fortification"), 20)
    weather = _text(value.get("weather"), 20)
    ambush = _text(value.get("ambush"), 40)
    options = {"ford": bool(value.get("ford")), "night": bool(value.get("night")),
               "fortification": walls if walls in battle_sim.FORTIFICATION else "none",
               "weather": weather if weather in OPTIONS_WEATHER else "auto",
               "ambush": ambush if ambush in {side["id"] for side in sides} else ""}
    if (options["ford"] or options["fortification"] != "none") and not any(
            side["role"] == "defend" for side in sides):
        raise ValueError(Text("Holding a ford or walls needs a side that defends. Set one side to defend."))
    return options


def _day(campaign: Mapping[str, Any], value: Any) -> int:
    clock = campaign.get("clock") or {}
    try:
        return max(0, min(1_000_000, int(value if value not in (None, "") else clock.get("day") or 0)))
    except (TypeError, ValueError):
        raise ValueError(Text("The battle's day must be a whole campaign day.")) from None


def read(world_dir: str, campaign: Mapping[str, Any], place: Any, day: Any = None) -> Dict[str, Any]:
    """What the simulator reads at a place on a day, before a battle is fought there."""
    place = place if isinstance(place, Mapping) else {}
    if "lat" not in place or "lon" not in place:
        raise ValueError(Text("Choose where the battle is fought."))
    reading = battle_sim.read_place(world_dir, place["lat"], place["lon"])
    start = float((campaign.get("clock") or {}).get("start_day_of_year") or 0.0)
    weather = battle_sim.read_weather(world_dir, reading["lat"], reading["lon"], start + _day(campaign, day),
                                      reading["at_sea"])
    return {"place": reading, "weather": weather}


def fight(world_dir: str, campaign: Mapping[str, Any], setup: Any, seed: Any = None,
          sources: Optional[List[Mapping[str, Any]]] = None, calendar: Any = None) -> Dict[str, Any]:
    """Fight a battle as set up, and return it as the log would keep it (unsaved)."""
    from .campaign import clock_label
    if not isinstance(setup, Mapping):
        raise ValueError(Text("Send the battle's setup."))
    if sources is None:
        from .campaign_military import catalog
        sources = catalog(world_dir)["sources"]
    states = force_states(campaign, sources)
    sides = setup_sides(setup, sources, states)
    options = _options(setup, sides)
    place_in = setup.get("place") if isinstance(setup.get("place"), Mapping) else {}
    if "lat" not in place_in or "lon" not in place_in:
        raise ValueError(Text("Choose where the battle is fought."))
    place = battle_sim.read_place(world_dir, place_in["lat"], place_in["lon"])
    kinds = {item["kind"] for side in sides for item in side["contingents"]}
    if place["at_sea"] and kinds != {"fleet"}:
        raise ValueError(Text("This place is on the water: only fleets can fight here. "
                              "Choose a place on land, or fight with fleets only."))
    if not place["at_sea"] and "fleet" in kinds:
        raise ValueError(Text("Fleets fight on the water. Choose a place at sea, or leave the fleets out."))
    day = _day(campaign, setup.get("day"))
    start = float((campaign.get("clock") or {}).get("start_day_of_year") or 0.0)
    weather = battle_sim.read_weather(world_dir, place["lat"], place["lon"], start + day, place["at_sea"])
    if options["weather"] != "auto":
        chosen = options["weather"]
        weather = {**weather, "source": "chosen", "condition": chosen,
                   "sea_state": "gale" if chosen == "storm" else weather.get("sea_state") or "moderate",
                   "note": Text("Chosen by the game master.")}
        weather["i18n"] = messages(weather, ("note",))
    if seed in (None, ""):
        seed = random.randint(1, MAX_SEED)
    try:
        seed = max(1, min(MAX_SEED, int(seed)))
    except (TypeError, ValueError):
        raise ValueError(Text("The seed must be a whole number.")) from None
    result = battle_sim.resolve(sides, place, weather, options, seed)
    date = clock_label(calendar, {"day": day, "start_day_of_year": start})
    title = _text(setup.get("title"), 160) or Text("Battle {place}", place=battle_sim.where(result, place))
    battle = {"id": anno.identifier("battle"), "title": title, "day": day, "date_label": date,
              "place": place, "weather": weather,
              "setup": {"sides": sides, "options": options, "place": {"lat": place["lat"], "lon": place["lon"]}},
              "seed": seed, "result": result,
              "player_summary": battle_sim.player_summary(result, place, date),
              "player_visible": False, "applied": False, "applied_at": None,
              "created_at": anno.timestamp()}
    battle["i18n"] = messages(battle, ("title", "player_summary"))
    return battle


# ---------------------------------------------------------------------------
# Commands on the log (each named the revision it was made from)
# ---------------------------------------------------------------------------

def record(world_dir: str, campaign: Dict[str, Any], setup: Any, seed: Any, made_from: Any,
           calendar: Any = None) -> Dict[str, Any]:
    """Fight the battle again from its setup and seed (the same battle) and keep it."""
    _check(campaign, made_from)
    if seed in (None, ""):
        raise ValueError(Text("Keep a battle by its seed, so the kept battle is the one fought."))
    battle = fight(world_dir, campaign, setup, seed, calendar=calendar)
    battle.pop("date_label", None)
    campaign["battles"] = clean([*campaign.get("battles", []), battle])
    return battle


def apply(campaign: Dict[str, Any], battle_id: Any, made_from: Any) -> Dict[str, Any]:
    _check(campaign, made_from)
    battle = _find(campaign, battle_id)
    if battle["applied"]:
        raise ValueError(Text("This battle's losses are already applied."))
    battle["applied"], battle["applied_at"] = True, anno.timestamp()
    return battle


def undo(campaign: Dict[str, Any], battle_id: Any, made_from: Any) -> Dict[str, Any]:
    _check(campaign, made_from)
    battle = _find(campaign, battle_id)
    if not battle["applied"]:
        raise ValueError(Text("This battle's losses are not applied."))
    battle["applied"], battle["applied_at"] = False, None
    return battle


def share(campaign: Dict[str, Any], battle_id: Any, shown: Any, made_from: Any) -> Dict[str, Any]:
    _check(campaign, made_from)
    battle = _find(campaign, battle_id)
    battle["player_visible"] = bool(shown)
    return battle


def delete(campaign: Dict[str, Any], battle_id: Any, made_from: Any) -> None:
    _check(campaign, made_from)
    battle = _find(campaign, battle_id)
    if battle["applied"]:
        raise ValueError(Text("Undo this battle's losses before removing it from the log."))
    campaign["battles"] = [row for row in campaign["battles"] if row["id"] != battle["id"]]


def player_battles(campaign: Mapping[str, Any]) -> List[Dict[str, Any]]:
    """The battles players are told of: title and summary, nothing else."""
    return [{"title": row["title"], "summary": row["player_summary"]}
            for row in clean(campaign.get("battles")) if row["player_visible"]]
