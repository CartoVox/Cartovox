"""The battle simulator: a quick, plausible, explainable clash of saved forces.

A game master picks two or more sides (saved regiments and fleets, or quick
forces made up on the spot), a place on the map and a campaign day. This
module reads the place (ground, cover, a river to cross, the walls of a town
or a fort) and the day's weather from the world's weather year, and fights
the battle in rounds.

The model, and why it is this one (docs/battle-simulator.md has the long
form):

* **Attrition is Lanchester's square law in rounds.** Each round a side puts
  out of action a share (:data:`ATTRITION_RATE`) of its *effective* power in
  the enemy's ranks, so losses grow with the enemy's strength and a bigger
  host wins by more than its numbers alone. A frontage cap
  (:data:`FRONTAGE_RATIO`) stops a horde bringing every man to bear at once.
* **Effective power** is head count times each arm's weight
  (:data:`ARM_POWER`, :data:`SHIP_POWER`) times every modifier that applies
  -- quality, ground, cover, river, walls, weather, night, ambush. Each
  modifier is recorded with its factor and its reason, and the result shows
  them all ("Defenders on a ford: x1.5", "Rain: archers x0.7").
* **Morale breaks end it**, by the common wargame break test: once a side has
  lost its quality's share (:data:`QUALITY`) or takes a heavy round, it rolls
  two six-sided dice and holds on a roll at or under its morale target.
  Walls, a ford and numbers raise the target; losses, night and surprise
  lower it. A side that fails routs, and a rout costs extra
  (:data:`ROUT_BASE`, more against horsemen in pursuit).
* **Seeded.** One ``random.Random(seed)`` drives the round-to-round luck and
  the dice, so the same inputs and seed always give the same battle; "Fight
  again" asks for a new seed.

Nothing here changes a world. Reading the place and the weather is a lookup
in saved fields; the battle itself is arithmetic.
"""

from __future__ import annotations

import math
import os
import random
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

import numpy as np

from .ui_text import Joined, Text, and_list, messages

MODEL_VERSION = 1

# ---------------------------------------------------------------------------
# The model's constants. Every number the result can be traced to is here.
# ---------------------------------------------------------------------------

#: Rounds in a day's fighting (an hour or so each), at night, and in a gale
#: at sea, when the fleets cannot keep close for long.
MAX_ROUNDS = 12
NIGHT_ROUNDS = 6
STORM_ROUNDS = 8
GALE_ROUNDS = 4

#: Share of a side's effective power it puts out of action in the enemy's
#: ranks each round (Lanchester's attrition coefficient). 2.5% makes an even
#: fight between regulars reach its first break test in about five rounds.
ATTRITION_RATE = 0.025
#: The same at sea, where a hull is fought as a whole: slightly bloodier.
NAVAL_ATTRITION_RATE = 0.03
#: A side brings at most this many times the enemy's strength to bear.
FRONTAGE_RATIO = 3.0
#: Each round's losses vary by up to this share either way (the day's luck).
LUCK = 0.2
#: No side loses more than this share of itself in a single round.
MAX_ROUND_LOSS = 0.4
#: A round this costly forces a break test even before the threshold.
SHOCK_LOSS = 0.06

#: What each arm weighs in a fight, per head (land) ...
ARM_POWER = {"infantry": 1.0, "archers": 0.9, "cavalry": 1.6, "siege": 0.5}
#: ... and per ship or head at sea: a warship's guns and rams and decks, a
#: transport's few soldiers, a crew that can fight a little, marines who board.
SHIP_POWER = {"warships": 60.0, "transports": 6.0, "crew": 0.1, "marines": 1.0}
ARMY_UNITS = tuple(ARM_POWER)
FLEET_UNITS = tuple(SHIP_POWER)

#: Quality: power factor, morale target on two dice, and the share of
#: itself a side loses before it starts testing its nerve.
QUALITY = {
    "raw": {"label": "Raw levies", "power": 0.75, "morale": 6, "threshold": 0.08},
    "regular": {"label": "Regulars", "power": 1.0, "morale": 7, "threshold": 0.12},
    "veteran": {"label": "Veterans", "power": 1.2, "morale": 8, "threshold": 0.18},
    "elite": {"label": "Elite", "power": 1.4, "morale": 9, "threshold": 0.25},
}
#: Each full share of this lost past the threshold takes one off the target.
MORALE_LOSS_STEP = 0.10
#: Outnumbered (or outnumbering) by this ratio moves the target by one.
MORALE_ODDS = 2.0

#: A rout: the share of the broken side's remainder lost in flight, plus
#: more for every share of the pursuers that is horse; at sea, ships taken.
ROUT_BASE = 0.05
ROUT_CAVALRY = 0.3
NAVAL_ROUT = 0.12

#: Ground, from the steepest rise to a neighbouring cell and the height.
STEEP_M_PER_KM = 20.0
HILLS_M_PER_KM = 6.0
STEEP_ELEVATION_M = 2500.0
HILLS_ELEVATION_M = 1000.0
#: A river counts as one to cross when it drains at least this much.
RIVER_DRAINAGE_KM2 = 2000.0
#: A town or fort counts as at the place within this distance, or one cell.
PLACE_REACH_KM = 15.0

#: Walls: the defenders' losses are divided by this, and they hold better.
FORTIFICATION = {
    "none": {"label": "No fortification", "protection": 1.0, "morale": 0},
    "field": {"label": "Field works", "protection": 1.5, "morale": 1},
    "town": {"label": "Town walls", "protection": 3.0, "morale": 2},
    "castle": {"label": "A castle", "protection": 5.0, "morale": 3},
}
#: Walls named inside a sentence ("Defenders behind town walls").
WALL_WORDS = {"field": Text("field works"), "town": Text("town walls"), "castle": Text("a castle")}
#: Siege engines are made for walls; horse is useless against them.
SIEGE_VS_WALLS = 3.0
CAVALRY_VS_WALLS = 0.3

#: Weather a game master may name, or that the weather year reads.
WEATHER = ("clear", "rain", "storm", "snow", "fog", "heat")
#: Rain this share of the world's wettest seasonal rainfall is a wet day
#: (the journey planner's own line, world/weather_route.py).
WET_SHARE = 0.45
HEAT_C = 32.0
FREEZING_C = 0.0
STRONG_WIND_MS = 12.0
#: Sea state from the wind (Beaufort): calm under 3 m/s, rough from force 6,
#: a gale from force 8.
CALM_MS = 3.0
ROUGH_MS = 10.8
GALE_MS = 17.2

_FOREST = ("forest", "rainforest", "woodland", "taiga", "jungle")
_MARSH = ("marsh", "swamp", "bog", "fen", "mangrove", "flooded")
_ICE = ("ice cap", "glacier")


# ---------------------------------------------------------------------------
# The place
# ---------------------------------------------------------------------------

_FIELDS: Dict[Any, Dict[str, np.ndarray]] = {}


def _fields(world_dir: str) -> Dict[str, np.ndarray]:
    from .freshness import input_stamp
    real = os.path.realpath(world_dir)
    key = (real, input_stamp(real, ("world_data.npz",)))
    held = _FIELDS.get(key)
    if held is not None:
        return held
    path = os.path.join(real, "world_data.npz")
    if not os.path.isfile(path):
        raise FileNotFoundError(Text("This world has no saved cell data"))
    fields = {}
    with np.load(path, allow_pickle=False) as data:
        if "elevation" not in data.files:
            raise ValueError("world_data.npz has no elevation grid")
        for name in ("elevation", "land", "biome_id", "is_river", "drainage_km2", "lake"):
            if name in data.files:
                fields[name] = np.asarray(data[name])
    for stale in [k for k in _FIELDS if k[0] == real]:
        _FIELDS.pop(stale, None)
    while len(_FIELDS) >= 2:
        _FIELDS.pop(next(iter(_FIELDS)))
    _FIELDS[key] = fields
    return fields


def _radius_km(world_dir: str) -> float:
    from .manifest import read_json
    config = read_json(os.path.join(world_dir, "world_config.json"), {}) or {}
    try:
        radius = float(config.get("radius_km") or 6371.0)
    except (TypeError, ValueError):
        radius = 6371.0
    return radius if math.isfinite(radius) and radius > 0 else 6371.0


def _distance_km(lat1, lon1, lat2, lon2, radius):
    from .planar_grid import current_sheet
    sheet = current_sheet()
    if sheet is not None:
        # A flat world's places, straight across its sheet.
        return sheet.km(lat1, lon1, lat2, lon2)
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(((lon2 - lon1 + 180.0) % 360.0) - 180.0)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * radius * math.asin(min(1.0, math.sqrt(a)))


def _cover(biome: str) -> str:
    name = biome.lower()
    if any(word in name for word in _MARSH):
        return "marsh"
    if any(word in name for word in _FOREST):
        return "forest"
    if any(word in name for word in _ICE):
        return "ice"
    return "open"


def _settlements(world_dir: str) -> List[Dict[str, Any]]:
    from .manifest import read_json
    summary = read_json(os.path.join(world_dir, "world_summary.json"), {}) or {}
    names = ((summary.get("names") or {}).get("cities") or {}) if isinstance(summary, Mapping) else {}
    rows = []
    for prefix, key, tier in (("C", "cradles", "capital"), ("s", "secondary_centres", "regional centre"),
                              ("t", "towns", "town")):
        for index, row in enumerate(summary.get(key) or [], 1):
            if not isinstance(row, Mapping):
                continue
            lat, lon = row.get("lat"), row.get("lon")
            if isinstance(lat, (int, float)) and isinstance(lon, (int, float)):
                ident = f"{prefix}{index}"
                rows.append({"id": ident, "name": str(names.get(ident) or ident), "tier": tier,
                             "lat": float(lat), "lon": float(lon)})
    return rows


def _forts(world_dir: str) -> List[Tuple[int, int]]:
    from .manifest import read_json
    source = read_json(os.path.join(world_dir, "atlas_source.json"), {}) or {}
    forts = ((source.get("settlement") or {}).get("forts") or []) if isinstance(source, Mapping) else []
    return [(int(row["row"]), int(row["col"])) for row in forts
            if isinstance(row, Mapping) and isinstance(row.get("row"), (int, float))
            and isinstance(row.get("col"), (int, float))]


def read_place(world_dir: str, latitude: Any, longitude: Any) -> Dict[str, Any]:
    """What the ground says about a battle here: what it is, and what it suggests."""
    from . import annotations as anno
    from .biomes import BIOMES
    lat, lon = anno.latitude(latitude), anno.longitude(longitude)
    fields = _fields(world_dir)
    elevation = fields["elevation"]
    height, width = elevation.shape
    row = min(height - 1, max(0, int((90.0 - lat) / 180.0 * height)))
    col = min(width - 1, max(0, int((lon + 180.0) / 360.0 * width)))
    radius = _radius_km(world_dir)
    cell_ns = math.pi * radius / height
    cell_ew = max(1.0, 2 * math.pi * radius / width * math.cos(math.radians(lat)))
    from .planar_grid import current_sheet
    sheet = current_sheet()
    if sheet is not None:
        # A flat world's cells are the sheet's, one size at every row.
        cell_ns, cell_ew = sheet.dy_km(height), sheet.dx_km(width)
    land_field = fields.get("land")
    land = bool(land_field[row, col]) if land_field is not None else float(elevation[row, col]) > 0
    lake = bool(fields["lake"][row, col]) if "lake" in fields else False
    here = float(elevation[row, col])
    reading: Dict[str, Any] = {"lat": round(lat, 4), "lon": round(lon, 4), "at_sea": not land,
                               "elevation_m": round(here)}
    biome_id = int(fields["biome_id"][row, col]) if "biome_id" in fields else -1
    biome = (Text(BIOMES[biome_id][1]) if 0 <= biome_id < len(BIOMES)
             else Text("Open ocean") if not land else Text("Unknown ground"))
    reading["biome"] = biome
    if not land or lake:
        reading.update(at_sea=True, ground="water", cover="water", river=None, settlement=None, fort=None,
                       water="lake" if lake else "sea",
                       suggested={"ford": False, "fortification": "none"})
        reading["label"] = Text("On a lake") if lake else Text("At sea")
        reading["i18n"] = messages(reading, ("label", "biome"))
        return reading
    rise = 0.0
    for dr, dc, km in ((-1, 0, cell_ns), (1, 0, cell_ns), (0, -1, cell_ew), (0, 1, cell_ew)):
        r, c = row + dr, (col + dc) % width
        if 0 <= r < height and (land_field is None or land_field[r, c]):
            rise = max(rise, abs(float(elevation[r, c]) - here) / km)
    ground = ("steep" if rise >= STEEP_M_PER_KM or here >= STEEP_ELEVATION_M
              else "hills" if rise >= HILLS_M_PER_KM or here >= HILLS_ELEVATION_M else "flat")
    reading.update(ground=ground, rise_m_per_km=round(rise, 1), cover=_cover(biome))
    river = None
    drainage = float(fields["drainage_km2"][row, col]) if "drainage_km2" in fields else 0.0
    on_river = bool(fields["is_river"][row, col]) if "is_river" in fields else False
    if on_river or drainage >= RIVER_DRAINAGE_KM2:
        river = {"drainage_km2": round(drainage)}
    reading["river"] = river
    reach = max(PLACE_REACH_KM, 0.75 * max(cell_ns, cell_ew))
    near = None
    for place in _settlements(world_dir):
        km = _distance_km(lat, lon, place["lat"], place["lon"], radius)
        if km <= reach and (near is None or km < near["distance_km"]):
            near = {**place, "distance_km": round(km, 1)}
    reading["settlement"] = near
    fort = None
    for f_row, f_col in _forts(world_dir):
        f_lat = 90.0 - (f_row + 0.5) * 180.0 / height
        f_lon = -180.0 + (f_col + 0.5) * 360.0 / width
        km = _distance_km(lat, lon, f_lat, f_lon, radius)
        if km <= reach and (fort is None or km < fort["distance_km"]):
            fort = {"lat": round(f_lat, 4), "lon": round(f_lon, 4), "distance_km": round(km, 1)}
    reading["fort"] = fort
    walls = ("castle" if fort else "town" if near and near["tier"] in ("capital", "regional centre")
             else "field" if near else "none")
    reading["suggested"] = {"ford": river is not None, "fortification": walls}
    words = [biome, {"flat": Text("level ground"), "hills": Text("hills"),
                     "steep": Text("steep ground")}[ground]]
    if river:
        words.append(Text("a river crossing"))
    if near:
        words.append(Text("by {place}", place=near["name"]))
    if fort:
        words.append(Text("a fort on the pass"))
    reading["label"] = Joined(words, ", ")
    reading["i18n"] = messages(reading, ("label", "biome"))
    return reading


# ---------------------------------------------------------------------------
# The weather on the day
# ---------------------------------------------------------------------------

def sea_state(wind_ms: float, storm: bool = False) -> str:
    if storm or wind_ms >= GALE_MS:
        return "gale"
    if wind_ms >= ROUGH_MS:
        return "rough"
    if wind_ms < CALM_MS:
        return "calm"
    return "moderate"


def read_weather(world_dir: str, latitude: float, longitude: float, day_of_year: float,
                 at_sea: bool = False) -> Dict[str, Any]:
    """The day's weather at the place, from the world's weather year.

    A world without one (the seasons were never saved) fights in clear
    weather and says so; the game master can always name the weather.
    """
    from .weather_year import load_year
    try:
        year = load_year(world_dir)
    except (LookupError, FileNotFoundError, ValueError) as exc:
        reading = {"source": "none", "condition": "clear", "sea_state": "moderate", "wind_ms": None,
                   "note": Text("No weather year to read ({reason}) Clear weather is assumed; "
                                "choose other weather if you like.", reason=str(exc))}
        reading["i18n"] = messages(reading, ("note",))
        return reading
    from .weather_events import DayClock, weather_events
    from .weather_route import StormField, _blend_at, _cell, _rain_reference
    clock = DayClock(year)
    day = float(day_of_year) % clock.year_days
    phase = clock.phase_for_day(day)
    row, col = _cell(year, latitude, longitude)
    u = _blend_at(year, "wind_u", phase, row, col)
    v = _blend_at(year, "wind_v", phase, row, col)
    wind = math.hypot(u, v)
    temperature = _blend_at(year, "temperature", phase, row, col)
    rain = _blend_at(year, "precip_raw", phase, row, col) / _rain_reference(year)
    try:
        storms = StormField(weather_events(world_dir, revision=year.source_revision,
                                           storms_only=True).get("events") or [])
        near = storms.near(day, latitude, longitude, clock.year_days, year.radius_km)
    except (LookupError, ValueError):
        near = []
    from .sea_ice_year import EXTENT_CONCENTRATION, concentration_at
    ice = at_sea and concentration_at(year, phase, row, col) >= EXTENT_CONCENTRATION
    storm = bool(near) or wind >= GALE_MS
    if storm:
        condition = "storm"
    elif rain >= WET_SHARE:
        condition = "snow" if temperature <= FREEZING_C else "rain"
    elif temperature >= HEAT_C:
        condition = "heat"
    else:
        condition = "clear"
    from .calendar import date_for_day
    from .weather_route import _label
    reading = {"source": "weather year", "condition": condition, "temperature_c": round(temperature, 1),
               "rain": round(rain, 2), "wind_ms": round(wind, 1), "ice": bool(ice),
               "storms": [row.get("name") or row["kind"] for row in near][:3],
               "sea_state": sea_state(wind, storm),
               "date": _label(day, date_for_day(year.calendar, round(day, 3)))}
    return reading


# ---------------------------------------------------------------------------
# The battle
# ---------------------------------------------------------------------------

def _x(value: float) -> str:
    return f"×{value:g}"


class _Side:
    def __init__(self, row: Mapping[str, Any], naval: bool):
        self.id = str(row["id"])
        self.name = str(row["name"])
        self.role = row.get("role") if row.get("role") in ("attack", "defend") else "attack"
        self.naval = naval
        weights = SHIP_POWER if naval else ARM_POWER
        self.contingents = []
        for item in row["contingents"]:
            units = {key: float(item["units"].get(key, 0) or 0) for key in weights}
            self.contingents.append({"id": item["id"], "quality": item["quality"], "units": units,
                                     "start": dict(units)})
        self.weights = weights
        self.start_size = self.size()
        size = self.start_size or 1.0
        mix = [(c["quality"], self._size(c["units"]) / size) for c in self.contingents]
        self.morale = sum(QUALITY[q]["morale"] * share for q, share in mix)
        self.threshold = sum(QUALITY[q]["threshold"] * share for q, share in mix)
        self.broken = False
        self.broke_round: Optional[int] = None
        self.rout_loss = 0.0
        # Multipliers: per arm, the whole side, its losses, its morale target.
        self.arm = {key: 1.0 for key in weights}
        self.power = 1.0
        self.protection = 1.0
        self.morale_bonus = 0
        self.first_round = 1.0

    def _size(self, units):
        return sum(units[key] * self.weights[key] for key in self.weights)

    def size(self):
        return sum(self._size(c["units"]) for c in self.contingents)

    def heads(self, key):
        return sum(c["units"][key] for c in self.contingents)

    def lost_share(self):
        return 1.0 - self.size() / self.start_size if self.start_size else 1.0

    def fire(self, round_number):
        total = 0.0
        for c in self.contingents:
            quality = QUALITY[c["quality"]]["power"]
            total += sum(c["units"][key] * self.weights[key] * self.arm[key] for key in self.weights) * quality
        return total * self.power * (self.first_round if round_number == 1 else 1.0)

    def lose(self, share):
        for c in self.contingents:
            for key in c["units"]:
                c["units"][key] *= (1.0 - share)


def _add(notes: List[Dict[str, Any]], row: Dict[str, Any]) -> None:
    """A modifier, with what the client needs to say it in the reader's language."""
    row["i18n"] = messages(row, ("text", "why"))
    notes.append(row)


def _modifiers(sides: List[_Side], place: Mapping[str, Any], weather: Mapping[str, Any],
               options: Mapping[str, Any]) -> Tuple[List[Dict[str, Any]], int, float]:
    """Set every side's multipliers, and say what each one is and why."""
    notes: List[Dict[str, Any]] = []
    naval = sides[0].naval
    rounds, pursuit = MAX_ROUNDS, 1.0

    def note(label, value, why, who=None, kind="power"):
        # ``sides`` names who it applies to; empty is everyone.
        # "Rain: archers ×0.7", "Defenders on a ford: ×1.5", "Night: -1 to hold".
        if kind in ("power", "losses", "pursuit"):
            text = (Text("{label} {factor}", label=label, factor=_x(value)) if ":" in label
                    else Text("{label}: {factor}", label=label, factor=_x(value)))
        else:
            text = (Text("{label} {change} to hold", label=label, change=f"{value:+d}") if ":" in label
                    else Text("{label}: {change} to hold", label=label, change=f"{value:+d}"))
        _add(notes, {"sides": [side.id for side in who or []], "kind": kind, "value": value,
                     "text": text, "why": why})

    def each_arm(arm, factor, label, why, who=None):
        if who is not None and not who:
            return
        if not any(arm in side.arm and side.heads(arm) > 0 for side in (who or sides)):
            return
        for side in (who or sides):
            side.arm[arm] *= factor
        note(label, factor, why, who)

    def everyone(factor, label, why, who=None):
        if who is not None and not who:
            return
        for side in (who or sides):
            side.power *= factor
        note(label, factor, why, who)

    for side in sides:
        mix = {}
        for c in side.contingents:
            mix[c["quality"]] = mix.get(c["quality"], 0.0) + side._size(c["start"])
        for quality, weight in sorted(mix.items(), key=lambda item: -item[1]):
            factor = QUALITY[quality]["power"]
            if factor != 1.0:
                _add(notes, {"sides": [side.id], "kind": "power", "value": factor,
                             "text": Text("{quality} in {side}: {factor}", quality=Text(QUALITY[quality]["label"]),
                                          side=side.name, factor=_x(factor)),
                             "why": Text("Training and experience: how hard a soldier fights for each one "
                                         "in the line.")})
    defenders = [side for side in sides if side.role == "defend"]
    attackers = [side for side in sides if side.role == "attack"]
    if naval:
        state = weather.get("sea_state") or "moderate"
        if weather.get("condition") == "storm" and state != "gale":
            state = "gale"
        if state == "calm":
            each_arm("warships", 0.9, Text("Calm sea: warships"), Text("Little wind to manoeuvre under sail."))
            each_arm("marines", 1.2, Text("Calm sea: marines"), Text("Ships lie close and still: easy to board."))
        elif state == "rough":
            everyone(0.8, Text("Rough sea"), Text("Force six and over: guns and oars are hard to work."))
            each_arm("marines", 0.7, Text("Rough sea: marines"), Text("Boarding across a heaving gap is hard."))
            each_arm("transports", 0.6, Text("Rough sea: transports"), Text("Laden transports wallow."))
        elif state == "gale":
            everyone(0.5, Text("Gale"), Text("Ships fight the sea before each other."))
            rounds = min(rounds, GALE_ROUNDS)
            pursuit *= 0.3
            _add(notes, {"sides": [], "kind": "rounds", "value": GALE_ROUNDS,
                         "text": Text("Gale: at most {count} rounds", count=GALE_ROUNDS),
                         "why": Text("The fleets cannot keep close for long.")})
        if weather.get("condition") == "fog":
            everyone(0.7, Text("Fog at sea"), Text("Ships lose each other in it."))
    else:
        cover = place.get("cover")
        if cover == "open":
            each_arm("cavalry", 1.2, Text("Open ground: cavalry"), Text("Room to charge."))
        elif cover == "forest":
            each_arm("cavalry", 0.6, Text("Forest: cavalry"), Text("No room to charge between the trees."))
            each_arm("archers", 0.7, Text("Forest: archers"), Text("Branches stop arrows and hide targets."))
            pursuit *= 0.5
        elif cover == "marsh":
            everyone(0.85, Text("Marsh"), Text("Everyone fights up to the knees."))
            each_arm("cavalry", 0.5, Text("Marsh: cavalry"), Text("Horses founder in it."))
            each_arm("siege", 0.5, Text("Marsh: siege engines"), Text("Engines sink and cannot be brought up."))
            pursuit *= 0.5
        elif cover == "ice":
            everyone(0.8, Text("Ice"), Text("Cold, slipping footing."))
        ground = place.get("ground")
        if ground in ("hills", "steep") and defenders:
            factor = 1.3 if ground == "steep" else 1.15
            everyone(factor, Text("Defenders on the heights") if ground == "steep"
                     else Text("Defenders on rising ground"),
                     Text("Fighting downhill adds weight to every blow and arrow."), who=defenders)
        if ground == "steep":
            each_arm("cavalry", 0.7, Text("Steep ground: cavalry"), Text("Horses cannot charge up a slope."),
                     who=attackers)
            pursuit *= 0.7
        if options.get("ford") and defenders:
            river = place.get("river")
            why = (Text("They hold the bank while the enemy wades across.")
                   if river else Text("No river is mapped here; the ford is the game master's."))
            everyone(1.5, Text("Defenders on a ford"), why, who=defenders)
            each_arm("cavalry", 0.8, Text("Attackers crossing water: cavalry"),
                     Text("Horses lose their speed in the river."), who=attackers)
            for side in defenders:
                side.morale_bonus += 1
            note(Text("Defenders on a ford"), 1, Text("A narrow front is easy to hold."), defenders, kind="morale")
        walls = FORTIFICATION.get(options.get("fortification") or "none", FORTIFICATION["none"])
        if walls["protection"] > 1.0 and defenders:
            for side in defenders:
                side.protection *= walls["protection"]
                side.morale_bonus += walls["morale"]
            behind = WALL_WORDS[options.get("fortification")]
            _add(notes, {"sides": [side.id for side in defenders], "kind": "losses", "value": walls["protection"],
                         "text": Text("Defenders behind {walls}: their losses ÷{factor}", walls=behind,
                                      factor=f"{walls['protection']:g}"),
                         "why": Text("Walls stop most of what is thrown at them.")})
            note(Text("Defenders behind {walls}", walls=behind), walls["morale"], Text("Walls steady the nerve."),
                 defenders, kind="morale")
            each_arm("siege", SIEGE_VS_WALLS, Text("Siege engines against walls"),
                     Text("They are built to break walls."), who=attackers)
            each_arm("cavalry", CAVALRY_VS_WALLS, Text("Cavalry against walls"), Text("Horses cannot climb a wall."),
                     who=attackers)

    condition = weather.get("condition") or "clear"
    if not naval:
        if condition == "rain":
            each_arm("archers", 0.7, Text("Rain: archers"), Text("Wet bowstrings slacken and arrows fly short."))
            each_arm("siege", 0.8, Text("Rain: siege engines"), Text("Ropes stretch and the ground softens."))
            each_arm("cavalry", 0.9, Text("Rain: cavalry"), Text("Mud slows the charge."))
        elif condition == "storm":
            everyone(0.85, Text("Storm"), Text("Wind and rain beat on everyone."))
            each_arm("archers", 0.5, Text("Storm: archers"), Text("Arrows go where the wind sends them."))
            each_arm("siege", 0.6, Text("Storm: siege engines"), Text("No engine can be aimed in a gale."))
            rounds = min(rounds, STORM_ROUNDS)
        elif condition == "snow":
            everyone(0.85, Text("Snow"), Text("Cold hands and hidden footing."))
            each_arm("cavalry", 0.8, Text("Snow: cavalry"), Text("Horses flounder in drifts."))
            each_arm("archers", 0.8, Text("Snow: archers"), Text("Snow hides the targets."))
        elif condition == "fog":
            each_arm("archers", 0.6, Text("Fog: archers"), Text("No one can see what to shoot at."))
            each_arm("siege", 0.7, Text("Fog: siege engines"), Text("Engines cannot see their mark."))
        elif condition == "heat":
            everyone(0.9, Text("Heat"), Text("Thirst and exhaustion in armour."))
        wind = weather.get("wind_ms")
        if condition not in ("storm",) and isinstance(wind, (int, float)) and wind >= STRONG_WIND_MS:
            each_arm("archers", 0.8, Text("Strong wind: archers"),
                     Text("A {speed} m/s wind carries arrows aside.", speed=f"{wind:g}"))

    if options.get("night"):
        everyone(0.6, Text("Night"), Text("Nobody can see whom they fight."))
        each_arm("archers" if not naval else "warships", 0.5,
                 Text("Night: archers") if not naval else Text("Night: warships"), Text("Shooting blind."))
        rounds = min(rounds, NIGHT_ROUNDS)
        pursuit *= 0.5
        for side in sides:
            side.morale_bonus -= 1
        note(Text("Night"), -1, Text("Fear grows in the dark."), kind="morale")

    ambusher = next((side for side in sides if side.id == options.get("ambush")), None)
    if ambusher is not None:
        factor = 2.5 if place.get("cover") == "forest" else 2.0
        ambusher.first_round = factor
        _add(notes, {"sides": [ambusher.id], "kind": "power", "value": factor,
                     "text": Text("{side} strike from ambush: {factor} in the first round",
                                  side=ambusher.name, factor=_x(factor)),
                     "why": (Text("The enemy is caught strung out and unready, and the trees hid the trap.")
                             if factor > 2 else Text("The enemy is caught strung out and unready."))})
        _add(notes, {"sides": [side.id for side in sides if side is not ambusher], "kind": "morale", "value": -2,
                     "text": Text("Caught in an ambush: -2 to hold in the first two rounds"),
                     "why": Text("Surprise shakes even good troops.")})
    if pursuit != 1.0:
        _add(notes, {"sides": [], "kind": "pursuit", "value": round(pursuit, 3),
                     "text": Text("Pursuit after a rout: {factor}", factor=_x(round(pursuit, 3))),
                     "why": Text("The ground, the sea or the dark makes it hard to run a beaten enemy down.")})
    return notes, rounds, pursuit


def _two_dice(rng: random.Random) -> Tuple[int, int]:
    return rng.randint(1, 6), rng.randint(1, 6)


def _target(side: _Side, sides: List[_Side], round_number: int, ambusher: Optional[str]) -> Tuple[int, List[Text]]:
    reasons = [Text("base {value}", value=round(side.morale))]
    target = round(side.morale) + side.morale_bonus
    if side.morale_bonus:
        reasons.append(Text("place and hour {change}", change=f"{side.morale_bonus:+d}"))
    past = side.lost_share() - side.threshold
    if past >= MORALE_LOSS_STEP:
        steps = int(past / MORALE_LOSS_STEP)
        target -= steps
        reasons.append(Text("losses -{steps}", steps=steps))
    enemies = sum(other.size() for other in sides if other is not side and not other.broken)
    own = side.size()
    if own and enemies >= MORALE_ODDS * own:
        target -= 1
        reasons.append(Text("outnumbered -1"))
    elif enemies and own >= MORALE_ODDS * enemies:
        target += 1
        reasons.append(Text("outnumbering +1"))
    if ambusher and side.id != ambusher and round_number <= 2:
        target -= 2
        reasons.append(Text("ambushed -2"))
    return target, reasons


def resolve(sides: Sequence[Mapping[str, Any]], place: Mapping[str, Any], weather: Mapping[str, Any],
            options: Mapping[str, Any], seed: int) -> Dict[str, Any]:
    """Fight the battle. ``sides`` carry their contingents' units and quality.

    The answer has every modifier and why, the rounds with each side's losses
    and every break test's dice, each contingent's losses, the outcome, and
    a short account.
    """
    naval = bool(place.get("at_sea"))
    fighters = [_Side(row, naval) for row in sides]
    if len(fighters) < 2:
        raise ValueError(Text("A battle needs at least two sides."))
    for side in fighters:
        if side.start_size <= 0:
            raise ValueError(Text("{side} has no one to fight.", side=side.name))
    if naval and weather.get("ice"):
        raise ValueError(Text("The sea is frozen here on that day: no fleet can fight on it."))
    notes, max_rounds, pursuit = _modifiers(fighters, place, weather, options)
    rng = random.Random(int(seed))
    ambusher = options.get("ambush") or None
    rate = NAVAL_ATTRITION_RATE if naval else ATTRITION_RATE
    rounds: List[Dict[str, Any]] = []
    for number in range(1, max_rounds + 1):
        standing = [side for side in fighters if not side.broken]
        if len(standing) < 2:
            break
        fire = {}
        for side in standing:
            enemy = sum(other.size() for other in standing if other is not side)
            reach = min(1.0, FRONTAGE_RATIO * enemy / side.size()) if side.size() else 0.0
            fire[side.id] = side.fire(number) * reach
        losses = {side.id: 0.0 for side in standing}
        for side in standing:
            enemies = [other for other in standing if other is not side]
            total = sum(other.size() for other in enemies)
            for other in enemies:
                luck = rng.uniform(1.0 - LUCK, 1.0 + LUCK)
                losses[other.id] += rate * fire[side.id] * (other.size() / total) * luck / other.protection
        entry = {"round": number, "sides": []}
        for side in standing:
            share = min(MAX_ROUND_LOSS, losses[side.id] / side.size()) if side.size() else 1.0
            side.lose(share)
            entry["sides"].append({"side": side.id, "lost": round(share, 4), "lost_total": round(side.lost_share(), 4)})
        for side, row in zip(standing, entry["sides"]):
            if side.lost_share() < side.threshold and row["lost"] < SHOCK_LOSS:
                continue
            target, reasons = _target(side, fighters, number, ambusher)
            dice = _two_dice(rng)
            held = sum(dice) <= target
            row["test"] = {"dice": list(dice), "target": target, "held": held, "why": Joined(reasons, ", ")}
            row["test"]["i18n"] = messages(row["test"], ("why",))
            if not held:
                side.broken, side.broke_round = True, number
        rounds.append(entry)

    standing = [side for side in fighters if not side.broken]
    if len(standing) == 1:
        outcome, winner = "victory", standing[0]
    else:
        outcome, winner = "stalemate", None
    # Routs: the beaten run, and the unbroken ride them down.
    for side in fighters:
        if not side.broken or not standing:
            continue
        if naval:
            share = NAVAL_ROUT
        else:
            pursuers = sum(other.size() for other in standing) or 1.0
            horse = sum(other.heads("cavalry") * ARM_POWER["cavalry"] for other in standing) / pursuers
            share = ROUT_BASE + ROUT_CAVALRY * horse
        share = min(0.6, share * pursuit)
        side.rout_loss = share
        side.lose(share)

    results = []
    for side in fighters:
        contingents = []
        for c in side.contingents:
            remaining = {key: int(round(value)) for key, value in c["units"].items()}
            start = {key: int(round(value)) for key, value in c["start"].items()}
            lost = {key: max(0, start[key] - min(start[key], remaining[key])) for key in start}
            contingents.append({"id": c["id"], "start": {k: v for k, v in start.items() if v or lost[k]},
                                "lost": {k: v for k, v in lost.items() if v}})
        people = [key for key in side.weights if key not in ("warships", "transports")]
        results.append({
            "side": side.id, "name": side.name, "role": side.role,
            "start_people": sum(sum(c["start"].get(k, 0) for k in people) for c in contingents),
            "lost_people": sum(sum(c["lost"].get(k, 0) for k in people) for c in contingents),
            "start_ships": sum(c["start"].get("warships", 0) + c["start"].get("transports", 0) for c in contingents),
            "lost_ships": sum(c["lost"].get("warships", 0) + c["lost"].get("transports", 0) for c in contingents),
            "lost_share": round(side.lost_share(), 4),
            "broken": side.broken, "broke_round": side.broke_round, "routed": side.broken and side.rout_loss > 0,
            "rout_loss": round(side.rout_loss, 4),
            "contingents": contingents,
        })
    result = {"model_version": MODEL_VERSION, "seed": int(seed), "naval": naval,
              "outcome": outcome, "winner": winner.id if winner else None,
              "rounds_fought": len(rounds), "max_rounds": max_rounds,
              "modifiers": notes, "rounds": rounds, "sides": results}
    result["narrative"] = narrative(result, place, weather, options)
    result["i18n"] = messages(result, ("narrative",))
    return result


# ---------------------------------------------------------------------------
# The account
# ---------------------------------------------------------------------------

def _count(n: int) -> str:
    return f"{n:,}"


def _severity(share: float) -> str:
    return "light" if share < 0.1 else "heavy" if share < 0.3 else "grievous"


SEVERITY = {"light": Text("light"), "heavy": Text("heavy"), "grievous": Text("grievous")}


def _losses(row: Mapping[str, Any]) -> Any:
    people = _count(row["lost_people"])
    if row["lost_ships"] == 1:
        return Text("{people} and 1 ship", people=people)
    if row["lost_ships"]:
        return Text("{people} and {ships} ships", people=people, ships=row["lost_ships"])
    return people


def narrative(result: Mapping[str, Any], place: Mapping[str, Any], weather: Mapping[str, Any],
              options: Mapping[str, Any]) -> Joined:
    """A few plain sentences of what happened, in the order it happened."""
    sides = result["sides"]
    names = {row["side"]: row["name"] for row in sides}
    met = dict(sides=and_list(names[row["side"]] for row in sides[:-1]), enemy=sides[-1]["name"],
               place=where(result, place))
    defenders = and_list(row["name"] for row in sides if row["role"] == "defend")
    walls = FORTIFICATION.get(options.get("fortification") or "none")
    night = bool(options.get("night"))
    if defenders and options.get("ford"):
        lead = (Text("{sides} met {enemy} {place}, with {defenders} holding the ford, by night.",
                     defenders=defenders, **met) if night
                else Text("{sides} met {enemy} {place}, with {defenders} holding the ford.",
                          defenders=defenders, **met))
    elif defenders and walls and walls["protection"] > 1:
        behind = WALL_WORDS[options["fortification"]]
        lead = (Text("{sides} met {enemy} {place}, with {defenders} behind {walls}, by night.",
                     defenders=defenders, walls=behind, **met) if night
                else Text("{sides} met {enemy} {place}, with {defenders} behind {walls}.",
                          defenders=defenders, walls=behind, **met))
    else:
        lead = (Text("{sides} met {enemy} {place}, by night.", **met) if night
                else Text("{sides} met {enemy} {place}.", **met))
    sentences: List[Any] = [lead]
    ambusher = options.get("ambush")
    if ambusher in names:
        sentences.append(Text("{side} struck first, from ambush.", side=names[ambusher]))
    condition = weather.get("condition")
    if result["naval"] and weather.get("sea_state") in ("rough", "gale", "calm"):
        sentences.append({"rough": Text("A rough sea worked against every ship."),
                          "gale": Text("A gale blew: the fleets fought the sea as much as each other."),
                          "calm": Text("The sea lay calm, and the ships could close and board.")}[weather["sea_state"]])
    elif condition in ("rain", "storm", "snow", "fog", "heat"):
        sentences.append({"rain": Text("Rain spoiled the archers' work."), "storm": Text("A storm beat on both lines."),
                          "snow": Text("They fought in snow."), "fog": Text("Fog hid the field."),
                          "heat": Text("The heat wore everyone down.")}[condition])
    broke = sorted((row for row in sides if row["broken"]), key=lambda row: row["broke_round"])
    for row in broke:
        test = next((s.get("test") for r in result["rounds"] if r["round"] == row["broke_round"]
                     for s in r["sides"] if s["side"] == row["side"]), None)
        when = dict(number=row["broke_round"], side=row["name"])
        if test and result["naval"]:
            sentences.append(Text("In round {number}, the nerve of {side} broke (rolled {total} against {target}).",
                                  total=sum(test["dice"]), target=test["target"], **when))
        elif test:
            sentences.append(Text("In hour {number}, the nerve of {side} broke (rolled {total} against {target}).",
                                  total=sum(test["dice"]), target=test["target"], **when))
        elif result["naval"]:
            sentences.append(Text("In round {number}, the nerve of {side} broke.", **when))
        else:
            sentences.append(Text("In hour {number}, the nerve of {side} broke.", **when))
        if row["routed"] and row["rout_loss"] > 0:
            sentences.append(Text("The rout cost them dearly.") if row["rout_loss"] >= 0.15
                             else Text("They fled."))
    if result["outcome"] == "victory":
        sentences.append(Text("{side} held the field.", side=names[result["winner"]]))
    elif broke:
        sentences.append(Text("No one held the field: every side broke."))
    elif result["naval"]:
        sentences.append(Text("After {count} rounds neither side would give way, and they drew apart.",
                              count=result["rounds_fought"]))
    else:
        sentences.append(Text("After {count} hours neither side would give way, and they drew apart.",
                              count=result["rounds_fought"]))
    sentences.append(Text("Losses: {list}.", list=Joined(
        [Text("{side} {losses} ({severity})", side=row["name"], losses=_losses(row),
              severity=SEVERITY[_severity(row["lost_share"])]) for row in sides], "; ")))
    return Joined(sentences, " ")


def where(result: Mapping[str, Any], place: Mapping[str, Any]) -> Text:
    """Where it was fought, as a phrase: "by Westhaven", "at a river crossing", "at sea"."""
    if result["naval"]:
        return Text("on the lake") if place.get("water") == "lake" else Text("at sea")
    if (place.get("settlement") or {}).get("name"):
        return Text("by {place}", place=place["settlement"]["name"])
    if place.get("river"):
        return Text("at a river crossing")
    return {"forest": Text("in the forest"), "marsh": Text("in the marshes"), "ice": Text("on the ice")}.get(
        place.get("cover"), {"steep": Text("in the mountains"), "hills": Text("in the hills")}.get(
            place.get("ground"), Text("on open ground")))


def player_summary(result: Mapping[str, Any], place: Mapping[str, Any], date_label: str) -> Joined:
    """What players may be told: who met where and when, who won, how costly. No numbers, no dice."""
    sides = result["sides"]
    names = {row["side"]: row["name"] for row in sides}
    meeting = dict(sides=and_list(row["name"] for row in sides), place=where(result, place))
    sentences: List[Any] = [Text("{date}: {sides} fought {place}.", date=date_label, **meeting) if date_label
                            else Text("{sides} fought {place}.", **meeting)]
    if result["outcome"] == "victory":
        sentences.append(Text("{side} held the field.", side=names[result["winner"]]))
    else:
        sentences.append(Text("Neither side carried the day."))
    for row in sides:
        fled = row["routed"]
        sentences.append({
            "light": Text("{side} suffered light losses and fled.", side=row["name"]) if fled
            else Text("{side} suffered light losses.", side=row["name"]),
            "heavy": Text("{side} suffered heavy losses and fled.", side=row["name"]) if fled
            else Text("{side} suffered heavy losses.", side=row["name"]),
            "grievous": Text("{side} suffered grievous losses and fled.", side=row["name"]) if fled
            else Text("{side} suffered grievous losses.", side=row["name"]),
        }[_severity(row["lost_share"])])
    return Joined(sentences, " ")
