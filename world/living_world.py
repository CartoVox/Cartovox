"""The living world: what happens in a campaign's world while its clock runs.

The campaign clock (world/campaign.py) counts days; this reads, for any span
of them, what the world's own data says happened, the same every time it is
asked:

* **Wars** come from the realms' relations (world/diplomacy.py), changed by
  the campaign's own territory (``Politics``): a town the game master gives
  to another realm is that realm's for its news and prices, taking it starts
  a war, and a realm that has lost every town fights no more. Two realms at
  war send word of fighting every ``WAR_REPORT_DAYS`` from a town on the
  border between them. A port is blockaded only where an enemy's fleet lies
  off it.
* **Weather** is the seeded year's (world/weather_events.py): a storm that
  comes near a town strikes it, a heatwave or cold snap grips the country
  around one. Each campaign year is its own seeded year, the first being the
  Weather Year panel's own, so the years differ the way real years do.
* **Harvests** are reaped at each market on its hearth's harvest day
  (world/calendar_designer.py ``hearth_seasons``). A heatwave, a cold snap or a
  storm over its fields in the growing season, or a war its realm fights,
  makes it a poor harvest; two of them make it fail.
* **Creatures** of the bestiary (world/bestiary.py) are seen near the towns
  inside their range, the more dangerous ones more often.
* **Battles** the game master fought with the simulator and applied
  (world/campaign_battles.py) are told from the town nearest the field, by
  their players' summary.

News travels: a town hears of a thing on the day the news table's courier
(world/travel_reach.py) brings it, a port by sea when that is sooner. Market
prices (world/coinage.py) move with the season, a bad harvest, a blockade and
a war. Rumours are drawn from what a town has heard and what is coming, and
a session opens with what changed since the last one.

All of it is the game master's: it is read, never saved, except the news the
game master tells the players (the campaign's ``living.revealed``), which is
all the players are ever shown. It is a storyteller's reading of the saved
world, not a simulation of it.
"""
from __future__ import annotations

import math
import os
import threading
import zlib
from collections import OrderedDict
from typing import Any, Dict, Iterable, List, Mapping, Optional, Tuple

import numpy as np

from .ui_text import Text, and_list

#: How long a thing stays news: older than this, a town no longer speaks of it.
LOOKBACK_DAYS = 60
#: How often a war sends word from its border.
WAR_REPORT_DAYS = 10
#: The span in which a creature may be seen once.
SIGHTING_DAYS = 7
#: The chance in a hundred that a creature is seen in a span, by its danger (1 to 5).
SIGHTING_CHANCE = {1: 20, 2: 30, 3: 40, 4: 50, 5: 60}
#: A storm strikes a town it passes this near with at least this wind.
STORM_TOWN_KM = 150.0
STORM_NEWS_WIND = 20.0
#: A heatwave or cold snap is news when it is this far from the usual (and a
#: heatwave this hot).
EXTREME_NEWS_C = 5.0
HEAT_NEWS_PEAK_C = 30.0
#: A heatwave spoils a harvest when it is this far from the usual for this
#: many days; a cold snap in the growing season when it is this far.
HARVEST_HEAT_C = 6.0
HARVEST_HEAT_DAYS = 4
HARVEST_COLD_C = 4.0
#: A storm over a market's fields in its growing season, this near and this strong.
STORM_FIELDS_KM = 200.0
STORM_FIELDS_WIND = 25.0
#: How far grain's price swings through the year, cheapest just after the harvest.
SEASON_SWING = 0.12
#: What a poor and a failed harvest do to the price of what the fields grow.
HARVEST_PRICE = {"poor": 1.4, "failed": 2.0}
#: What a blockade does to what comes from elsewhere, and to the rest.
BLOCKADE_IMPORTS = 1.3
BLOCKADE_LOCAL = 1.05
#: What a war does to the price of what an army needs.
WAR_PRICE = 1.25
#: The most rows each list carries.
MAX_HEARD = 30
MAX_ROAD = 8
MAX_DIGEST_EVENTS = 40
MAX_REVEALED = 100

#: What the fields grow, and what is brewed from it (at half the harvest's effect).
FIELD_GOODS = frozenset({"grain", "rice", "fruit", "dates", "dairy", "livestock", "honey", "oil",
                         "wine", "flax"})
BREWED_GOODS = frozenset({"beer", "cider", "rice_wine", "mead", "spirits"})
WAR_GOODS = frozenset({"iron", "steel", "bronze", "horses", "hides", "timber", "saltpetre"})
#: What a traveller pays follows the price of grain.
TIER_RANK = {"Capital": 0, "Regional centre": 1, "Town": 2}

KIND_LABELS = {"war": Text("War"), "storm": Text("Storm"), "heatwave": Text("Heatwave"),
               "cold_snap": Text("Cold snap"), "harvest": Text("Harvest"), "sighting": Text("Sighting"),
               "battle": Text("Battle"), "conquest": Text("Conquest"), "peace": Text("Peace")}


def _hash(*parts: Any) -> int:
    return zlib.crc32(":".join(str(part) for part in parts).encode("utf-8"))


def _km(lat: float, lon: float, lats: np.ndarray, lons: np.ndarray, radius_km: float) -> np.ndarray:
    from .planar_grid import current_sheet
    sheet = current_sheet()
    if sheet is not None:
        # A flat world's places, measured straight on its sheet.
        return np.atleast_1d(np.asarray(sheet.km(lat, lon, np.asarray(lats, dtype=float),
                                                 np.asarray(lons, dtype=float)), dtype=float))
    lat1, lat2 = math.radians(lat), np.radians(lats)
    dlat = lat2 - lat1
    dlon = np.radians(lons) - math.radians(lon)
    a = np.sin(dlat / 2) ** 2 + math.cos(lat1) * np.cos(lat2) * np.sin(dlon / 2) ** 2
    return 2 * radius_km * np.arcsin(np.sqrt(np.clip(a, 0.0, 1.0)))


def _stamp(world_dir: str, names: Iterable[str]) -> tuple:
    out = [os.path.realpath(world_dir)]
    for name in names:
        try:
            out.append(os.stat(os.path.join(world_dir, name)).st_mtime_ns)
        except OSError:
            out.append(None)
    return tuple(out)


_LOCK = threading.Lock()
_FACTS: "OrderedDict[tuple, Facts]" = OrderedDict()
_WEATHER: "OrderedDict[tuple, Dict[str, Any]]" = OrderedDict()
_SEEDS: "OrderedDict[tuple, int]" = OrderedDict()
FACT_FILES = ("world_summary.json", "world_lore.json", "world_data.npz", "bestiary.json", "world_config.json")


class Facts:
    """What the living world reads from a saved world, loaded once."""

    def __init__(self, world_dir: str):
        from .campaign import world_calendar
        from .manifest import read_json
        from .travel_reach import kept_places
        self.dir = world_dir
        summary = read_json(os.path.join(world_dir, "world_summary.json"), {}) or {}
        lore = read_json(os.path.join(world_dir, "world_lore.json"), {}) or {}
        config = read_json(os.path.join(world_dir, "world_config.json"), {}) or {}
        self.seed = int(config.get("seed") or summary.get("seed") or 0)
        self.radius_km = float((summary.get("planet") or {}).get("radius_km") or config.get("radius_km") or 6371.0)
        self.calendar = world_calendar(world_dir)
        self.year_days = float((self.calendar or {}).get("year", {}).get("days") or 365.0)
        # A region world's campaign is played in its region: its towns are the
        # region's own, never those of the planet it lies on.
        from .region_worlds import home_towns, window_test
        region = home_towns(world_dir)
        self.region = region is not None
        inside = window_test(world_dir) if self.region else None
        # The news search's own towns (world/travel_reach.py), read once for both.
        self.places = region if region is not None else list(kept_places(world_dir)["places"])
        self.by_id = {row["id"]: row for row in self.places}
        self.lats = np.array([row["lat"] for row in self.places], dtype=float)
        self.lons = np.array([row["lon"] for row in self.places], dtype=float)
        self.rank = np.array([TIER_RANK.get(row.get("tier"), 3) for row in self.places])
        # Realms by lore id (realm_3) and by the map's key (C3), which the
        # campaign's territory and the board's links name them by.
        self.realms = {str(row["id"]): str(row.get("name") or row["id"]) for row in lore.get("realms") or []
                       if isinstance(row, Mapping) and row.get("id")}
        self.realm_towns: Dict[str, List[str]] = {}
        self.realm_of: Dict[str, str] = {}
        if self.region:
            held = {row["realm_id"]: row["realm"] for row in self.places if row["realm_id"]}
            self.realms = {key: self.realms.get(key) or name or key for key, name in held.items()}
            for row in self.places:
                if row["realm_id"]:
                    self.realm_towns.setdefault(row["realm_id"], []).append(row["id"])
                    self.realm_of[row["id"]] = row["realm_id"]
        for realm_id, rows in ({} if self.region else lore.get("realm_settlements") or {}).items():
            ids = [str(row.get("id")) for row in rows or [] if isinstance(row, Mapping) and row.get("id") in self.by_id]
            self.realm_towns[str(realm_id)] = ids
            for place_id in ids:
                self.realm_of[place_id] = str(realm_id)
        self.wars = sorted({tuple(sorted((str(pair["a"]), str(pair["b"]))))
                            for pair in (lore.get("diplomacy") or {}).get("pairs") or []
                            if isinstance(pair, Mapping) and pair.get("stance") == "war"
                            and str(pair.get("a")) in self.realms and str(pair.get("b")) in self.realms})
        self.enemies: Dict[str, List[str]] = {}
        for a, b in self.wars:
            self.enemies.setdefault(a, []).append(b)
            self.enemies.setdefault(b, []).append(a)
        self.frontiers = {pair: self._frontier(*pair) for pair in self.wars}
        self.markets: Dict[str, Dict[str, Any]] = {}
        self.market_of: Dict[str, str] = {}
        for row in lore.get("markets") or []:
            if not isinstance(row, Mapping) or not row.get("id") or row.get("lat") is None:
                continue
            if self.region and (str(row.get("realm_id") or "") not in self.realms or inside is None
                                or not inside(row["lat"], row["lon"])):
                continue
            market = {"id": str(row["id"]), "name": str(row.get("name") or row["id"]),
                      "settlement": str(row.get("settlement") or ""), "realm_id": str(row.get("realm_id") or ""),
                      "port": bool(row.get("port")), "lat": float(row["lat"]), "lon": float(row["lon"])}
            self.markets[market["id"]] = market
            for place_id in [market["settlement"], *[str(town) for town in row.get("towns") or []]]:
                self.market_of.setdefault(place_id, market["id"])
        if self.region and self.markets:
            # The region's towns trade at the nearest market that lies in it.
            for row in self.places:
                self.market_of[row["id"]] = min(self.markets.values(), key=lambda market: _km(
                    row["lat"], row["lon"], [market["lat"]], [market["lon"]], self.radius_km)[0])["id"]
        for market in self.markets.values():
            market.update(self._season(market))
        # The realms that keep a navy, and where its fleets lie in harbour:
        # the fleets the military lore records, or, in a world that records
        # none, every realm whose markets reach the sea.
        self.fleet_stations: Dict[str, List[Tuple[float, float]]] = {}
        for row in lore.get("regiments") or []:
            if isinstance(row, Mapping) and row.get("kind") == "fleet" and row.get("realm_id"):
                station = self.by_id.get(str(row.get("station") or ""))
                self.fleet_stations.setdefault(str(row["realm_id"]), []).extend(
                    [(station["lat"], station["lon"])] if station else [])
        self.seafaring = (set(self.fleet_stations) if self.fleet_stations
                          else {market["realm_id"] for market in self.markets.values() if market["port"]})
        self.creatures = self._creatures()

    def _frontier(self, a: str, b: str, pairs: int = 4, ours: Optional[List[str]] = None,
                  theirs: Optional[List[str]] = None) -> List[str]:
        """The towns nearest the border between two realms, either side: the
        lore's towns of each, or the ones each holds when they are given."""
        ours = (self.realm_towns.get(a) or []) if ours is None else ours
        theirs = (self.realm_towns.get(b) or []) if theirs is None else theirs
        if not ours or not theirs:
            return [place for place in (ours[:1] + theirs[:1])]
        their_lats = np.array([self.by_id[place]["lat"] for place in theirs])
        their_lons = np.array([self.by_id[place]["lon"] for place in theirs])
        best = []
        for place in ours:
            row = self.by_id[place]
            distance = _km(row["lat"], row["lon"], their_lats, their_lons, self.radius_km)
            index = int(np.argmin(distance))
            best.append((float(distance[index]), place, theirs[index]))
        best.sort()
        out: List[str] = []
        for _distance, here, there in best[:pairs]:
            for place in (here, there):
                if place not in out:
                    out.append(place)
        return out

    def _season(self, market: Mapping[str, Any]) -> Dict[str, Any]:
        """When the market's fields are sown and reaped."""
        hearth = None
        if self.calendar:
            from .calendar_designer import hearth_seasons
            try:
                hearth = hearth_seasons(self.dir, market["lat"], market["lon"], self.calendar)
            except Exception:  # noqa: BLE001 - a hearth reading is a refinement
                hearth = None
        if hearth:
            return {"harvest_day": float(hearth["harvest_day"]),
                    "growing_days": max(30.0, float(hearth["growing_days"]) * 0.8)}
        from .calendar_designer import too_cold_for_fields
        if too_cold_for_fields(self.dir, market["lat"], market["lon"]):
            # Nothing is sown here, so no harvest comes in or fails and food
            # costs the same all year.
            return {"harvest_day": 0.0, "growing_days": 0.0, "fields": False}
        # Fields that grow all year, or a world without a weather year: the
        # harvest comes in at the autumn equinox of the market's hemisphere.
        autumn = self.year_days / 2.0 if market["lat"] >= 0 else 0.0
        return {"harvest_day": autumn, "growing_days": self.year_days / 3.0}

    def _creatures(self) -> List[Dict[str, Any]]:
        """The bestiary's creatures, each with the towns inside its range."""
        from .bestiary import IN_RANGE, World, read, suitability
        try:
            creatures = read(self.dir)["creatures"]
        except (OSError, ValueError):
            return []
        if not creatures or not os.path.exists(os.path.join(self.dir, "world_data.npz")):
            return []
        world = World(self.dir)
        cells = [world.cell(row["lat"], row["lon"]) for row in self.places]
        out = []
        for creature in creatures:
            fit = suitability(world, creature)
            towns = [row["id"] for row, cell in zip(self.places, cells) if fit[cell] >= IN_RANGE]
            if towns:
                out.append({"id": creature["id"], "name": creature["name"], "danger": int(creature["danger"]),
                            "towns": towns})
        return out

    def nearest(self, lat: float, lon: float) -> Optional[Dict[str, Any]]:
        if not self.places:
            return None
        return self.places[int(np.argmin(_km(lat, lon, self.lats, self.lons, self.radius_km)))]

    def realm_key(self, realm_id: str) -> str:
        return f"C{realm_id.split('_', 1)[1]}" if realm_id.startswith("realm_") else realm_id

    def realm_id(self, key: Any) -> str:
        key = str(key or "")
        return f"realm_{key[1:]}" if key[:1] == "C" and key[1:].isdigit() else key


def facts(world_dir: str) -> Facts:
    """The world's facts, read once while its saved files stay as they are."""
    from .region_worlds import home_peoples_file
    key = _stamp(world_dir, (*FACT_FILES, "world.json", *home_peoples_file(world_dir)))
    with _LOCK:
        if key in _FACTS:
            _FACTS.move_to_end(key)
            return _FACTS[key]
    found = Facts(world_dir)
    with _LOCK:
        _FACTS[key] = found
        while len(_FACTS) > 2:
            _FACTS.popitem(last=False)
    return found


# ---------------------------------------------------------------------------
# Who holds what, and who fights whom
# ---------------------------------------------------------------------------

#: A war a conquest started is over this many days after the conquest,
#: unless the land is handed back sooner or a later conquest carries it on.
CONQUEST_WAR_DAYS = 180
#: An enemy fleet lying this near a port blockades it.
BLOCKADE_KM = 150.0
_POLITICS: "OrderedDict[tuple, Politics]" = OrderedDict()


def _fleet_realm(world: Facts, token: Mapping[str, Any]) -> str:
    """The realm (lore id) a fleet token sails for: a copied saved force's
    own, else the realm the game master chose for a fleet placed by hand;
    "" for a token that is no fleet or sails for no one."""
    if token.get("kind") != "fleet":
        return ""
    snapshot = (token.get("military_source") or {}).get("snapshot") or {}
    if snapshot.get("realm_id"):
        return str(snapshot["realm_id"])
    return world.realm_id(token["realm"]) if token.get("realm") else ""


def _towns_inside(world: Facts, points: List[List[float]]) -> List[str]:
    """The towns inside a territory change's outline, by place id."""
    from .campaign_fog import _inside_area
    if len(points) < 3 or not world.places:
        return []
    lats = [float(point[1]) for point in points]
    candidates = np.nonzero((world.lats >= min(lats)) & (world.lats <= max(lats)))[0]
    return [world.places[index]["id"] for index in candidates
            if _inside_area((float(world.lons[index]), float(world.lats[index])), points)]


def _position(token: Mapping[str, Any], day: int) -> Optional[Tuple[float, float]]:
    """Where a campaign token stood on a day: the last step of its trail by
    then; None before it was first placed."""
    trail = token.get("trail") or []
    if not trail:
        return (float(token["lat"]), float(token["lon"])) if token.get("lat") is not None else None
    before = [row for row in trail if int(row.get("day") or 0) <= day]
    return (float(before[-1]["lat"]), float(before[-1]["lon"])) if before else None


class Politics:
    """Who holds each town and which realms are at war, day by day: the
    lore's realms and wars, changed by the campaign's own territory.

    A town inside a territory change belongs to the realm it was given to
    while the change holds. Taking towns from a realm starts a war with it
    that lasts ``CONQUEST_WAR_DAYS`` after the conquest, or until the land is
    handed back; a realm that has lost every town is at war with no one.
    Blockades follow the fleets: the campaign's own fleets of a realm where
    it has placed them, else the stations of the realm's fleets in the
    military lore, else (a world that records no fleets) every realm whose
    markets reach the sea."""

    def __init__(self, world: Facts, campaign: Mapping[str, Any]):
        self.world = world
        self.start = _clock(campaign)[1]
        self.conquests: List[Dict[str, Any]] = []
        for order, row in enumerate(campaign.get("territory") or []):
            towns = _towns_inside(world, row.get("points") or [])
            if not towns:
                continue
            until = row.get("until_day")
            self.conquests.append({"id": str(row.get("id") or order), "order": order, "towns": towns,
                                   "realm": world.realm_id(row["realm"]) if row.get("realm") else "",
                                   "from": int(row.get("from_day") or 0),
                                   "until": None if until is None else int(until)})
        self.conquests.sort(key=lambda row: (row["from"], row["order"]))
        # Whom each conquest took its towns from: their holders the day before it.
        for conquest in self.conquests:
            held = self._overrides(conquest["from"], upto=conquest)
            conquest["taken_from"] = sorted({held.get(town, world.realm_of.get(town, ""))
                                             for town in conquest["towns"]} - {conquest["realm"], ""})
        self.fleets: Dict[str, List[Mapping[str, Any]]] = {}
        for token in campaign.get("tokens") or []:
            realm = _fleet_realm(world, token)
            if realm:
                self.fleets.setdefault(realm, []).append(token)
        # The days on which anything changes, and what holds from each.
        points = {0}
        for conquest in self.conquests:
            points |= {conquest["from"], conquest["from"] + CONQUEST_WAR_DAYS}
            if conquest["until"] is not None:
                points.add(conquest["until"])
        self.starts = sorted(points)
        self.segments = [self._segment(day) for day in self.starts]
        self._frontiers: Dict[tuple, List[str]] = {}
        # Each market's harvest of each year, with the weather it was read from.
        self.harvests: Dict[tuple, tuple] = {}

    def _overrides(self, day: int, upto: Optional[Mapping[str, Any]] = None) -> Dict[str, str]:
        out: Dict[str, str] = {}
        for conquest in self.conquests:
            if conquest is upto:
                break
            if conquest["from"] <= day and (conquest["until"] is None or day < conquest["until"]):
                out.update({town: conquest["realm"] for town in conquest["towns"]})
        return out

    def _segment(self, day: int) -> Dict[str, Any]:
        overrides = self._overrides(day)
        pairs = set(self.world.wars)
        for conquest in self.conquests:
            end = conquest["from"] + CONQUEST_WAR_DAYS
            if conquest["until"] is not None:
                end = min(end, conquest["until"])
            if conquest["realm"] and conquest["from"] <= day < end:
                pairs |= {tuple(sorted((conquest["realm"], loser))) for loser in conquest["taken_from"]}
        held = {realm: self._held(realm, overrides) for pair in pairs for realm in pair}
        fallen = {realm for realm, towns in held.items() if not towns and self.world.realm_towns.get(realm)}
        wars = sorted(pair for pair in pairs if not fallen & set(pair)
                      and pair[0] in self.world.realms and pair[1] in self.world.realms)
        enemies: Dict[str, List[str]] = {}
        for a, b in wars:
            enemies.setdefault(a, []).append(b)
            enemies.setdefault(b, []).append(a)
        return {"overrides": overrides, "wars": wars, "enemies": enemies, "held": held}

    def _held(self, realm: str, overrides: Mapping[str, str]) -> List[str]:
        own = [town for town in self.world.realm_towns.get(realm) or [] if overrides.get(town, realm) == realm]
        return own + [town for town, holder in overrides.items()
                      if holder == realm and self.world.realm_of.get(town) != realm]

    def index(self, day: int) -> int:
        import bisect
        return max(0, bisect.bisect_right(self.starts, int(day)) - 1)

    def at(self, day: int) -> Dict[str, Any]:
        return self.segments[self.index(day)]

    def holder(self, place_id: str, day: int, default: str = "") -> str:
        """The realm (lore id) that holds a town on a day; "" for no one."""
        overrides = self.at(day)["overrides"]
        return overrides[place_id] if place_id in overrides else self.world.realm_of.get(place_id, default)

    def realm_name(self, place: Mapping[str, Any], day: int) -> str:
        overrides = self.at(day)["overrides"]
        if place["id"] not in overrides:
            return place.get("realm") or ""
        return self.world.realms.get(overrides[place["id"]], "")

    def wars(self, day: int) -> List[Tuple[str, str]]:
        return self.at(day)["wars"]

    def enemies(self, realm: str, day: int) -> List[str]:
        return self.at(day)["enemies"].get(realm) or []

    def fought(self, realm: str, first: int, last: int) -> bool:
        """Whether a realm was at war on any day from ``first`` to ``last``."""
        return any(segment["enemies"].get(realm) for segment in self.segments[self.index(first):self.index(last) + 1])

    def spans(self) -> Dict[Tuple[str, str], List[Tuple[int, Optional[int]]]]:
        """Each war's spans of days: from its first day to the day it was
        over (None while it goes on)."""
        out: Dict[Tuple[str, str], List[List[Any]]] = {}
        for number, segment in enumerate(self.segments):
            end = self.starts[number + 1] if number + 1 < len(self.starts) else None
            for pair in segment["wars"]:
                rows = out.setdefault(pair, [])
                if rows and rows[-1][1] == self.starts[number]:
                    rows[-1][1] = end
                else:
                    rows.append([self.starts[number], end])
        return {pair: [(start, end) for start, end in rows] for pair, rows in out.items()}

    def frontier(self, pair: Tuple[str, str], day: int) -> List[str]:
        """The towns on the border between two realms at war, as they hold it on a day."""
        number = self.index(day)
        key = (pair, number)
        if key not in self._frontiers:
            segment = self.segments[number]
            if not segment["overrides"] and pair in self.world.frontiers:
                self._frontiers[key] = self.world.frontiers[pair]
            else:
                held = segment["held"]
                self._frontiers[key] = self.world._frontier(
                    *pair, ours=held.get(pair[0], self._held(pair[0], segment["overrides"])),
                    theirs=held.get(pair[1], self._held(pair[1], segment["overrides"])))
        return self._frontiers[key]

    def market_realm(self, market: Mapping[str, Any], day: int) -> str:
        return self.holder(market["settlement"], day, market["realm_id"])

    def blockaders(self, market: Mapping[str, Any], day: int) -> List[str]:
        """The enemies whose fleets blockade a port market on a day."""
        if not market["port"]:
            return []
        out = []
        for enemy in self.enemies(self.market_realm(market, day), day):
            if enemy in self.fleets:
                where = [at for at in (_position(token, day) for token in self.fleets[enemy]) if at]
            elif self.world.fleet_stations:
                where = self.world.fleet_stations.get(enemy) or []
            else:
                if enemy in self.world.seafaring:
                    out.append(enemy)
                continue
            if where and float(_km(market["lat"], market["lon"], np.array([at[0] for at in where]),
                                   np.array([at[1] for at in where]), self.world.radius_km).min()) <= BLOCKADE_KM:
                out.append(enemy)
        return out


def politics(world_dir: str, campaign: Mapping[str, Any]) -> Politics:
    """The campaign's politics over the world's, read once while its
    territory, fleets and clock stay as they are."""
    import json
    world = facts(world_dir)
    fleets = [[token.get("id"), token.get("lat"), token.get("lon"), token.get("trail"), _fleet_realm(world, token)]
              for token in campaign.get("tokens") or [] if token.get("kind") == "fleet"]
    key = (id(world), _clock(campaign)[1],
           json.dumps([campaign.get("territory") or [], fleets], sort_keys=True, default=str))
    with _LOCK:
        if key in _POLITICS:
            _POLITICS.move_to_end(key)
            return _POLITICS[key]
    found = Politics(world, campaign)
    with _LOCK:
        _POLITICS[key] = found
        while len(_POLITICS) > 8:
            _POLITICS.popitem(last=False)
    return found


# ---------------------------------------------------------------------------
# A year's weather
# ---------------------------------------------------------------------------

def weather_seed(world_dir: str, year_index: int) -> int:
    """The seed of a campaign year's weather: the Weather Year panel's own
    seed for the first year, the next seed for each year after it."""
    from .weather_sheet import resolve_weather_options, sheet_path
    # Reading the panel's options reads the saved configuration: once while
    # it and the sheet stay as they are, not once a market a year.
    key = (*_stamp(world_dir, ("world_config.json",)), _stamp(os.path.dirname(sheet_path(world_dir)) or world_dir,
                                                             (os.path.basename(sheet_path(world_dir)),)))
    with _LOCK:
        base = _SEEDS.get(key)
    if base is None:
        try:
            base = int(resolve_weather_options(world_dir)["seed"])
        except (TypeError, ValueError, OSError):
            base = facts(world_dir).seed
        with _LOCK:
            _SEEDS[key] = base
            while len(_SEEDS) > 4:
                _SEEDS.popitem(last=False)
    return base + int(year_index)


def year_weather(world_dir: str, year_index: int) -> Optional[Dict[str, Any]]:
    """One campaign year's storms and extremes, or None for a world that kept no weather year."""
    from .weather_sheet import sheet_path
    seed = weather_seed(world_dir, year_index)
    key = (*_stamp(world_dir, ("world_data.npz",)), _stamp(os.path.dirname(sheet_path(world_dir)) or world_dir,
                                                          (os.path.basename(sheet_path(world_dir)),)), seed)
    with _LOCK:
        if key in _WEATHER:
            _WEATHER.move_to_end(key)
            return _WEATHER[key]
    try:
        from .weather_events import weather_events
        drawn = weather_events(world_dir, seed=seed)
        found = {"seed": seed, "storms": list(drawn.get("events") or []),
                 "extremes": list((drawn.get("extremes") or {}).get("events") or [])}
    except Exception:  # noqa: BLE001 - weather is one source among several
        found = None
    with _LOCK:
        _WEATHER[key] = found
        while len(_WEATHER) > 4:
            _WEATHER.popitem(last=False)
    return found


def storm_field(world_dir: str, year_index: int):
    """The year's storms ready for the Today card's lookups (world/weather_route.py)."""
    from .weather_route import StormField
    weather = year_weather(world_dir, year_index)
    if weather is None:
        return None
    if "_field" not in weather:
        weather["_field"] = StormField(weather["storms"])
    return weather["_field"]


# ---------------------------------------------------------------------------
# What happened
# ---------------------------------------------------------------------------

def _clock(campaign: Mapping[str, Any]) -> Tuple[int, float]:
    clock = campaign.get("clock") or {}
    return int(clock.get("day") or 0), float(clock.get("start_day_of_year") or 0.0)


def _event(kind: str, day: int, place: Mapping[str, Any], text: Text, key: str, severity: int = 1,
           **extra: Any) -> Dict[str, Any]:
    return {"id": f"{kind}:{key}:{day}", "kind": kind, "day": int(day), "place": place["id"],
            "place_name": place["name"], "realm": place.get("realm") or "", "lat": place["lat"],
            "lon": place["lon"], "text": text, "severity": severity, **extra}


def _year_span(start: float, first: int, last: int, year_days: float) -> range:
    return range(int(math.floor((start + first) / year_days)), int(math.floor((start + last) / year_days)) + 1)


def _weather_events(world: Facts, start: float, first: int, last: int) -> List[Dict[str, Any]]:
    """Storms that strike towns, and heatwaves and cold snaps that grip them."""
    out = []
    for year_index in _year_span(start, first, last, world.year_days):
        weather = year_weather(world.dir, year_index)
        if weather is None:
            continue
        offset = year_index * world.year_days - start
        for storm in weather["storms"]:
            for point in storm.get("track") or []:
                day = int(math.floor(offset + float(point["day"])))
                if day > last:
                    break
                if float(point["wind"]) < STORM_NEWS_WIND:
                    continue
                distance = _km(float(point["lat"]), float(point["lon"]), world.lats, world.lons, world.radius_km)
                index = int(np.argmin(distance))
                if distance[index] > STORM_TOWN_KM:
                    continue
                if day >= first:
                    place = world.places[index]
                    name = storm.get("name") or Text("A storm")
                    out.append(_event("storm", day, place, Text(
                        "{storm}, a {category}, strikes near {town} with winds of {wind} m/s.", storm=name,
                        category=Text(str(storm.get("category") or storm.get("kind") or "storm")),
                        town=place["name"], wind=round(float(point["wind"]))), f"{year_index}:{storm['id']}",
                        2 if float(point["wind"]) >= 33 else 1))
                break
        for extreme in weather["extremes"]:
            if extreme.get("kind") not in ("heatwave", "cold_snap"):
                continue
            if abs(float(extreme.get("anomaly_c") or 0.0)) < EXTREME_NEWS_C:
                continue
            if extreme["kind"] == "heatwave" and float(extreme.get("peak_c") or 0.0) < HEAT_NEWS_PEAK_C:
                continue
            day = int(math.floor(offset + float(extreme["start_day"])))
            if not first <= day <= last:
                continue
            distance = _km(float(extreme["lat"]), float(extreme["lon"]), world.lats, world.lons, world.radius_km)
            inside = np.nonzero(distance <= float(extreme.get("radius_km") or 0.0))[0]
            if inside.size == 0:
                continue
            # The largest town gripped, the nearest of them to the heart of it.
            index = int(min(inside, key=lambda item: (world.rank[item], distance[item])))
            place = world.places[index]
            text = (Text("A heatwave grips the country around {town}: {peak} °C.", town=place["name"],
                         peak=round(float(extreme.get("peak_c") or 0.0)))
                    if extreme["kind"] == "heatwave" else
                    Text("A cold snap grips the country around {town}: {low} °C.", town=place["name"],
                         low=round(float(extreme.get("low_c") or 0.0))))
            out.append(_event(extreme["kind"], day, place, text, f"{year_index}:{extreme['id']}",
                              2 if abs(float(extreme.get("anomaly_c") or 0.0)) >= 8 else 1,
                              towns=int(inside.size)))
    return out


def harvest(world: Facts, market: Mapping[str, Any], year_index: int, politics: Politics) -> Dict[str, Any]:
    """How a market's harvest of one campaign year came in, and why: the
    weather over its fields, and a war fought in the growing season by the
    realm that holds the market when it is reaped."""
    weather = year_weather(world.dir, year_index)
    # Every reading of a market's prices asks for its last harvest: worked
    # out once a market a year while the year's weather is the same.
    kept = politics.harvests.get((market["id"], year_index))
    if kept is not None and kept[0] is weather:
        return kept[1]
    if market.get("fields") is False:
        return {"market": market["id"], "verdict": "good", "why": [],
                "absolute_day": int(math.floor(year_index * world.year_days))}
    reap = float(market["harvest_day"])
    sow = reap - float(market["growing_days"])
    why: List[Text] = []

    def growing(day: float) -> bool:
        # The growing season may run over the year's end.
        return (float(day) - sow) % world.year_days <= reap - sow

    if weather is not None:
        for extreme in weather["extremes"]:
            if extreme.get("kind") not in ("heatwave", "cold_snap") or not growing(extreme["start_day"]):
                continue
            strength = abs(float(extreme.get("anomaly_c") or 0.0))
            if (strength < HARVEST_HEAT_C or int(extreme.get("days") or 0) < HARVEST_HEAT_DAYS
                    if extreme["kind"] == "heatwave" else strength < HARVEST_COLD_C):
                continue
            distance = float(_km(market["lat"], market["lon"], np.array([extreme["lat"]]),
                                 np.array([extreme["lon"]]), world.radius_km)[0])
            reason = (Text("a heatwave in the growing season") if extreme["kind"] == "heatwave"
                      else Text("a cold snap in the growing season"))
            if distance <= float(extreme.get("radius_km") or 0.0) and reason not in why:
                why.append(reason)
        for storm in weather["storms"]:
            points = [point for point in storm.get("track") or []
                      if float(point["wind"]) >= STORM_FIELDS_WIND and growing(point["day"])]
            if not points:
                continue
            distance = _km(market["lat"], market["lon"], np.array([point["lat"] for point in points]),
                           np.array([point["lon"] for point in points]), world.radius_km)
            if float(distance.min()) <= STORM_FIELDS_KM:
                why.append(Text("{storm} over the fields", storm=storm.get("name") or Text("a storm")))
                break
    day = int(math.floor(year_index * world.year_days + reap))
    reaped = day - int(math.floor(politics.start))
    if politics.fought(politics.market_realm(market, reaped), int(reaped - (reap - sow)), reaped):
        why.append(Text("the war"))
    verdict = "good" if not why else "poor" if len(why) == 1 else "failed"
    found = {"market": market["id"], "verdict": verdict, "why": why, "absolute_day": day}
    politics.harvests[(market["id"], year_index)] = (weather, found)
    return found


def _harvest_events(world: Facts, start: float, first: int, last: int,
                    politics: Politics) -> List[Dict[str, Any]]:
    out = []
    for year_index in _year_span(start, first, last, world.year_days):
        for market in world.markets.values():
            reaped = harvest(world, market, year_index, politics)
            day = int(reaped["absolute_day"] - math.floor(start))
            if reaped["verdict"] == "good" or not first <= day <= last:
                continue
            place = world.by_id.get(market["settlement"]) or {
                "id": market["settlement"], "name": market["name"], "lat": market["lat"], "lon": market["lon"]}
            text = (Text("The harvest fails at {market}: {why}.", market=market["name"], why=and_list(reaped["why"]))
                    if reaped["verdict"] == "failed" else
                    Text("A poor harvest at {market}: {why}.", market=market["name"], why=and_list(reaped["why"])))
            out.append(_event("harvest", day, place, text, f"{year_index}:{market['id']}",
                              2 if reaped["verdict"] == "failed" else 1, market=market["id"],
                              verdict=reaped["verdict"]))
    return out


def _war_events(world: Facts, politics: Politics, first: int, last: int) -> List[Dict[str, Any]]:
    """Word of the fighting from the border every ``WAR_REPORT_DAYS`` while
    two realms are at war, and word that a war is over on the day it ends."""
    out = []
    for pair, spans in politics.spans().items():
        names = {"a": world.realms[pair[0]], "b": world.realms[pair[1]]}
        keys = [world.realm_key(realm) for realm in pair]
        shift = _hash(world.seed, "war", *pair) % WAR_REPORT_DAYS
        for begin, end in spans:
            low, high = max(first, begin), last if end is None else min(last, end - 1)
            for period in range(max(0, (low - shift) // WAR_REPORT_DAYS), (high - shift) // WAR_REPORT_DAYS + 1):
                day = period * WAR_REPORT_DAYS + shift
                if not low <= day <= high:
                    continue
                frontier = politics.frontier(pair, day)
                if not frontier:
                    continue
                place = world.by_id[frontier[_hash(world.seed, "front", *pair, period) % len(frontier)]]
                out.append(_event("war", day, place, Text("Fighting between {a} and {b} near {town}.", **names,
                                                          town=place["name"]), "|".join(pair), 2, realms=keys))
            frontier = politics.frontier(pair, end - 1) if end is not None and first <= end <= last else []
            if frontier:
                out.append(_event("peace", end, world.by_id[frontier[0]],
                                  Text("The war between {a} and {b} is over.", **names), "|".join(pair), 2,
                                  realms=keys))
    return out


def _conquest_events(world: Facts, politics: Politics, first: int, last: int) -> List[Dict[str, Any]]:
    """Word of the towns the campaign's territory changes give to a realm,
    from the largest of them, on the day each is taken and handed back."""
    out = []
    for conquest in politics.conquests:
        towns = sorted(conquest["towns"], key=lambda town: (TIER_RANK.get(world.by_id[town].get("tier"), 3), town))
        place = world.by_id[towns[0]]
        if first <= conquest["from"] <= last:
            realm = world.realms.get(conquest["realm"])
            text = (Text("{town} is held by no one now.", town=place["name"]) if not realm else
                    Text("{realm} takes {town}.", realm=realm, town=place["name"]) if len(towns) == 1 else
                    Text("{realm} takes {town} and {count} other towns.", realm=realm, town=place["name"],
                         count=len(towns) - 1))
            out.append(_event("conquest", conquest["from"], place, text, conquest["id"], 2,
                              towns=len(towns), territory=conquest["id"]))
        until = conquest["until"]
        holder = politics.holder(place["id"], until) if until is not None else ""
        if until is not None and first <= until <= last and holder != conquest["realm"] and world.realms.get(holder):
            out.append(_event("conquest", until, place, Text("{town} is handed back to {realm}.",
                                                             town=place["name"], realm=world.realms[holder]),
                              f"{conquest['id']}:back", 1, territory=conquest["id"]))
    return out


def _sightings(world: Facts, first: int, last: int) -> List[Dict[str, Any]]:
    out = []
    for creature in world.creatures:
        for period in range(max(0, first // SIGHTING_DAYS), last // SIGHTING_DAYS + 1):
            draw = _hash(world.seed, "seen", creature["id"], period)
            if draw % 100 >= SIGHTING_CHANCE.get(creature["danger"], 30):
                continue
            day = period * SIGHTING_DAYS + (draw // 100) % SIGHTING_DAYS
            if not first <= day <= last:
                continue
            place = world.by_id[creature["towns"][(draw // 1000) % len(creature["towns"])]]
            out.append(_event("sighting", day, place, Text("{creature} seen near {town}.", creature=creature["name"],
                                                           town=place["name"]), creature["id"],
                              2 if creature["danger"] >= 4 else 1, creature=creature["id"]))
    return out


def _battle_events(world: Facts, campaign: Mapping[str, Any], first: int, last: int) -> List[Dict[str, Any]]:
    """The campaign's own battles, once the game master has applied them:
    word of each spreads from the town nearest the field, told as the
    players' summary of it (who met, who held the field), never its numbers."""
    out = []
    for battle in campaign.get("battles") or []:
        place = battle.get("place") or {}
        if not battle.get("applied") or place.get("lat") is None or not first <= int(battle.get("day") or 0) <= last:
            continue
        town = world.nearest(float(place["lat"]), float(place["lon"]))
        if town is None:
            continue
        summary = battle.get("player_summary") or battle.get("title") or ""
        out.append(_event("battle", int(battle["day"]), town, Text("A battle near {town}: {summary}",
                                                                   town=town["name"], summary=summary),
                          str(battle.get("id")), 2))
    return out


def events(world_dir: str, campaign: Mapping[str, Any], first: int, last: int) -> List[Dict[str, Any]]:
    """Everything that happened in the world between two campaign days, in order."""
    world = facts(world_dir)
    _day, start = _clock(campaign)
    first, last = max(0, int(first)), int(last)
    if last < first:
        return []
    held = politics(world_dir, campaign)
    found = (_war_events(world, held, first, last) + _conquest_events(world, held, first, last)
             + _weather_events(world, start, first, last) + _harvest_events(world, start, first, last, held)
             + _sightings(world, first, last) + _battle_events(world, campaign, first, last))
    found.sort(key=lambda row: (row["day"], row["kind"], row["id"]))
    label = date_label(world_dir, campaign)
    for row in found:
        row["date"] = label(row["day"])
        row["kind_label"] = KIND_LABELS[row["kind"]]
        # The realm that holds the town on the day, for a town the campaign has given away.
        if row["place"] in world.by_id:
            row["realm"] = held.realm_name(world.by_id[row["place"]], row["day"])
    return found


def date_label(world_dir: str, campaign: Mapping[str, Any]):
    """A campaign day as the campaign's clock writes it."""
    from .campaign import campaign_calendar, clock_label
    world = facts(world_dir)
    design = campaign_calendar(world_dir, campaign, world.calendar)
    _day, start = _clock(campaign)
    return lambda day: clock_label(world.calendar, {"day": day, "start_day_of_year": start}, design)


def festivals(world_dir: str, campaign: Mapping[str, Any], first: int, last: int) -> List[Dict[str, Any]]:
    """The feasts the campaign's calendar keeps between two campaign days."""
    from .campaign import campaign_calendar
    world = facts(world_dir)
    design = campaign_calendar(world_dir, campaign, world.calendar)
    if design is None:
        return []
    from .calendar_designer import civil_date
    _day, start = _clock(campaign)
    out = []
    for day in range(max(0, int(first)), int(last) + 1):
        date = civil_date(design, world.calendar, start + day)
        out += [{"day": day, "name": name, "date": date["text"]} for name in date.get("festivals") or []]
    return out


# ---------------------------------------------------------------------------
# What a town has heard
# ---------------------------------------------------------------------------

def place_for(world_dir: str, campaign: Mapping[str, Any], place_id: Any = None) -> Optional[Dict[str, Any]]:
    """The town asked for, or the one nearest the party token."""
    world = facts(world_dir)
    if place_id:
        place = world.by_id.get(str(place_id))
        if place is None:
            raise KeyError("No town of this world has that id")
        return place
    from .campaign_today import _party
    party = _party(campaign)
    return world.nearest(float(party["lat"]), float(party["lon"])) if party else None


#: Word in a region goes by rider along its roads: this far a day, on roads
#: this much longer than the straight line.
REGION_NEWS_KM_DAY = 60.0
REGION_ROAD_WINDING = 1.3


def _region_news(world: Facts, place: Mapping[str, Any], origins: List[str]) -> Dict[str, tuple]:
    """Days for word to reach a region's town from others of its region."""
    if not origins:
        return {}
    rows = [world.by_id[key] for key in origins if key in world.by_id]
    away = _km(place["lat"], place["lon"], np.array([row["lat"] for row in rows]),
               np.array([row["lon"] for row in rows]), world.radius_km)
    return {row["id"]: (float(km) * REGION_ROAD_WINDING / REGION_NEWS_KM_DAY, "land")
            for row, km in zip(rows, away)}


def heard(world_dir: str, campaign: Mapping[str, Any], place_id: Any = None,
          day: Optional[int] = None) -> Dict[str, Any]:
    """What a town has heard by a campaign day (today by default), newest
    first, and the word still on the road to it."""
    from .travel_reach import news_days_to
    world = facts(world_dir)
    today = _clock(campaign)[0] if day is None else int(day)
    place = place_for(world_dir, campaign, place_id)
    out: Dict[str, Any] = {"place": None, "day": today, "heard": [], "on_the_road": []}
    if place is None:
        out["note"] = Text("Place a party token on the map to hear the news where it stands.")
        return out
    out["place"] = {key: place.get(key) for key in ("id", "name", "realm", "lat", "lon", "tier")}
    found = [row for row in events(world_dir, campaign, today - LOOKBACK_DAYS, today + LOOKBACK_DAYS // 2)]
    elsewhere = sorted({row["place"] for row in found if row["place"] != place["id"]})
    roads = (_region_news(world, place, elsewhere) if world.region
             else news_days_to(world_dir, place["id"], elsewhere))
    label = date_label(world_dir, campaign)
    for row in found:
        if row["place"] == place["id"]:
            days, by = 0.0, "here"
        elif roads.get(row["place"]):
            days, by = roads[row["place"]]
        else:
            continue
        arrives = row["day"] + int(math.ceil(days))
        if row["day"] > today:
            continue
        item = {**row, "heard_day": arrives, "heard_date": label(arrives), "days_on_road": round(days, 1), "by": by}
        (out["heard"] if arrives <= today else out["on_the_road"]).append(item)
    out["heard"].sort(key=lambda row: (-row["heard_day"], -row["severity"], row["id"]))
    out["on_the_road"].sort(key=lambda row: (row["heard_day"], row["id"]))
    out["heard"] = out["heard"][:MAX_HEARD]
    out["on_the_road"] = out["on_the_road"][:MAX_ROAD]
    revealed = {row["id"] for row in (campaign.get("living") or {}).get("revealed") or []}
    for row in out["heard"] + out["on_the_road"]:
        row["revealed"] = row["id"] in revealed
    return out


# ---------------------------------------------------------------------------
# Markets
# ---------------------------------------------------------------------------

def _last_harvest(world: Facts, market: Mapping[str, Any], absolute: float) -> Tuple[int, float]:
    """The campaign year index of the latest harvest on or before a day, and the days since it."""
    reap = float(market["harvest_day"])
    year_index = int(math.floor((absolute - reap) / world.year_days))
    return year_index, absolute - (year_index * world.year_days + reap)


def _price_moves(world_dir: str, campaign: Mapping[str, Any], market_id: str,
                day: Optional[int] = None) -> Dict[str, Any]:
    """What moves a market's prices on a campaign day: a factor per good and why."""
    world = facts(world_dir)
    market = world.markets.get(str(market_id))
    if market is None:
        raise KeyError("No market of this world has that id")
    today, start = _clock(campaign)
    today = today if day is None else int(day)
    absolute = start + today
    year_index, since = _last_harvest(world, market, absolute)
    held = politics(world_dir, campaign)
    reaped = harvest(world, market, year_index, held)
    realm = held.market_realm(market, today)
    blockaders = held.blockaders(market, today)
    # Cheapest just after the harvest, dearest just before the next.
    season = 1.0 + SEASON_SWING * (2.0 * min(1.0, since / world.year_days) - 1.0)
    if market.get("fields") is False:
        season = 1.0
    crops = HARVEST_PRICE.get(reaped["verdict"], 1.0)
    reasons = {"season": (Text("just after the harvest") if since < world.year_days / 3
                          else Text("before the harvest") if since > 2 * world.year_days / 3 else None),
               "harvest": (Text("the harvest failed") if reaped["verdict"] == "failed"
                           else Text("the harvest was poor") if reaped["verdict"] == "poor" else None),
               "blockade": (Text("blockaded by {enemy}", enemy=and_list([world.realms[enemy] for enemy in blockaders]))
                            if blockaders else None),
               "war": (Text("the war") if held.enemies(realm, today) else None)}

    def factor(good: str, made_here: bool) -> Tuple[float, List[Text]]:
        pushes: List[Tuple[float, Optional[Text]]] = []
        if good in FIELD_GOODS or good in BREWED_GOODS:
            pushes.append((season, reasons["season"]))
            if crops > 1.0:
                pushes.append((crops if good in FIELD_GOODS else 1.0 + (crops - 1.0) / 2.0, reasons["harvest"]))
        if blockaders:
            pushes.append((BLOCKADE_LOCAL if made_here else BLOCKADE_IMPORTS, reasons["blockade"]))
        if reasons["war"] and good in WAR_GOODS:
            pushes.append((WAR_PRICE, reasons["war"]))
        value = math.prod(push for push, _reason in pushes)
        # The reasons are the ones that push the price the way it went.
        why = [reason for push, reason in pushes
               if reason is not None and abs(push - 1.0) >= 0.04 and (push > 1.0) == (value > 1.0)]
        return round(value, 3), why

    return {"market": {**{key: market[key] for key in ("id", "name", "port")}, "realm_id": realm},
            "day": today, "harvest": {"verdict": reaped["verdict"], "why": reaped["why"],
                                      "days_ago": int(since)},
            "blockaded_by": blockaders, "factor": factor, "grain": factor("grain", True)}


def market_today(world_dir: str, campaign: Mapping[str, Any], market_id: Any = None,
                 day: Optional[int] = None, place_id: Any = None) -> Dict[str, Any]:
    """A market's price list on a campaign day: every good and every
    traveller's cost in the realm's coins, before and now, and why it moved."""
    from .coinage import in_coins, price_list
    world = facts(world_dir)
    if not market_id:
        place = place_for(world_dir, campaign, place_id)
        market_id = world.market_of.get(place["id"]) if place else None
        if market_id is None:
            raise LookupError("No market trades with the town where the party stands")
    sheet = price_list(world_dir, str(market_id))
    moves = _price_moves(world_dir, campaign, str(market_id), day)
    coins = sheet["coinage"]["coins"]
    goods, costs = [], []
    for row in sheet["goods"]:
        made_here = row["from"] in ("", sheet["market"]["name"])
        value, why = moves["factor"](row["id"], made_here)
        goods.append({**row, "base_price": row["price"], "factor": value, "why": why,
                      "price": in_coins(row["amount"] * value, coins), "amount": round(row["amount"] * value)})
    grain, grain_why = moves["grain"]
    for row in sheet["costs"]:
        # Board, lodging and a day's hire follow the price of grain; passage by
        # ship pays the blockade's toll too.
        value, why = (grain, grain_why) if not str(row["id"]).startswith("passage:") else moves["factor"]("", False)
        costs.append({**row, "base_price": row["price"], "factor": value, "why": why,
                      "price": in_coins(row["amount"] * value, coins), "amount": round(row["amount"] * value)})
    movers = sorted((row for row in goods if abs(row["factor"] - 1.0) >= 0.1),
                    key=lambda row: (-abs(row["factor"] - 1.0), row["label"]))
    return {"market": sheet["market"], "coinage": sheet["coinage"], "day": moves["day"],
            "date": date_label(world_dir, campaign)(moves["day"]), "harvest": moves["harvest"],
            "goods": goods, "costs": costs, "movers": _movers(movers)[:6],
            "basis": sheet["basis"], "caveat": sheet["caveat"]}


def market_markdown(sheet: Mapping[str, Any]) -> str:
    """A market's prices on the day as the Markdown price list
    (world/coinage.py), headed by the day and what moved them."""
    from .coinage import price_list_markdown
    body = price_list_markdown(sheet).split("\n", 1)
    lines = [f"# {sheet['market']['name']} — prices on {sheet['date']}", ""]
    lines += [f"- {row['text']}" for row in sheet["movers"]] or ["- Prices stand as usual."]
    return "\n".join(lines) + "\n" + (body[1] if len(body) > 1 else "")


def _movers(rows: List[Mapping[str, Any]]) -> List[Dict[str, Any]]:
    """The goods whose prices moved, the ones moved alike and for the same
    reasons said together, the most moved first."""
    groups: "OrderedDict[tuple, List[Mapping[str, Any]]]" = OrderedDict()
    for row in rows:
        percent = round((row["factor"] - 1.0) * 100)
        groups.setdefault((percent, tuple(str(reason) for reason in row["why"])), []).append(row)
    out = []
    for (percent, _why), members in groups.items():
        why = and_list(members[0]["why"])
        labels = [row["label"] for row in members]
        labels[0] = labels[0][:1].upper() + labels[0][1:]
        goods = names = (labels[0] if len(labels) == 1 else
                         Text("{first} and {second}", first=", ".join(labels[:-1]), second=labels[-1]))
        if len(members) == 1:
            text = (Text("{good} costs {percent}% more: {why}.", good=goods, percent=percent, why=why) if percent > 0
                    else Text("{good} costs {percent}% less: {why}.", good=goods, percent=-percent, why=why))
        else:
            text = (Text("{goods} cost {percent}% more: {why}.", goods=names, percent=percent, why=why) if percent > 0
                    else Text("{goods} cost {percent}% less: {why}.", goods=names, percent=-percent, why=why))
        out.append({"percent": percent, "why": members[0]["why"], "text": text,
                    "goods": [{"id": row["id"], "label": row["label"], "price": row["price"],
                               "base_price": row["base_price"]} for row in members]})
    return out


# ---------------------------------------------------------------------------
# Rumours
# ---------------------------------------------------------------------------

def rumours(world_dir: str, campaign: Mapping[str, Any], place_id: Any = None,
            day: Optional[int] = None, count: int = 6,
            news: Optional[Mapping[str, Any]] = None) -> List[Dict[str, Any]]:
    """What folk in a town are saying, from the world as it stands: the news
    it has heard, the feasts ahead, its market, its realm's wars, the
    creatures of its country and the weather coming."""
    world = facts(world_dir)
    today = _clock(campaign)[0] if day is None else int(day)
    place = place_for(world_dir, campaign, place_id)
    if place is None:
        return []
    out: List[Dict[str, Any]] = []

    def add(kind: str, text: Text) -> None:
        out.append({"kind": kind, "text": text})

    # The news the town has heard, unless the caller has read it already.
    if news is None or (news.get("place") or {}).get("id") != place["id"] or news.get("day") != today:
        news = heard(world_dir, campaign, place["id"], today)
    for row in news["heard"][:3]:
        add("news", row["text"])
    for feast in festivals(world_dir, campaign, today + 1, today + 14)[:2]:
        add("festival", Text("The feast of {name} is {count} days away, and {town} is making ready.",
                             name=feast["name"], count=feast["day"] - today, town=place["name"]))
    market_id = world.market_of.get(place["id"])
    if market_id:
        moves = _price_moves(world_dir, campaign, market_id, today)
        grain, why = moves["grain"]
        if grain >= 1.2:
            add("market", Text("Bread is dear at {market}: {why}.", market=world.markets[market_id]["name"],
                               why=and_list(why)))
        elif grain <= 0.92:
            add("market", Text("Bread is cheap at {market} this season.", market=world.markets[market_id]["name"]))
        if moves["blockaded_by"]:
            add("market", Text("Ships of {enemy} lie off the coast; little comes into {market} by sea.",
                               enemy=and_list([world.realms[realm] for realm in moves["blockaded_by"]]),
                               market=world.markets[market_id]["name"]))
    held = politics(world_dir, campaign)
    realm = held.holder(place["id"], today)
    for enemy in held.enemies(realm, today)[:2]:
        add("war", Text("{realm} is at war with {enemy}, and there is talk of levies.",
                        realm=world.realms[realm], enemy=world.realms[enemy]))
    for creature in world.creatures:
        if place["id"] in creature["towns"]:
            add("creature", Text("Folk around {town} tell of a {creature} in the wild country.",
                                 town=place["name"], creature=creature["name"]))
    _day, start = _clock(campaign)
    field = storm_field(world_dir, int(math.floor((start + today) / world.year_days)))
    if field is not None:
        for ahead in range(1, 6):
            absolute = start + today + ahead
            if field.near(absolute % world.year_days, place["lat"], place["lon"], world.year_days, world.radius_km):
                add("weather", Text("Old hands say a storm is coming within the week."))
                break
    # A few of each kind, the same ones all day: the day picks which.
    kinds: Dict[str, List[Dict[str, Any]]] = {}
    for row in out:
        kinds.setdefault(row["kind"], []).append(row)
    chosen: List[Dict[str, Any]] = []
    while len(chosen) < count and any(kinds.values()):
        for kind in list(kinds):
            if kinds[kind] and len(chosen) < count:
                rows = kinds[kind]
                chosen.append(rows.pop(_hash(world.seed, place["id"], today, kind, len(rows)) % len(rows)))
    return chosen


# ---------------------------------------------------------------------------
# Faction clocks moved by the world
# ---------------------------------------------------------------------------

DRIVER_KINDS = ("war", "famine")


def driver_ticks(world_dir: str, campaign: Mapping[str, Any], driver: Mapping[str, Any],
                 first: int, last: int) -> Tuple[int, List[Text]]:
    """How many segments a driven clock moves for days ``first`` (after it)
    to ``last``: once every ``every_days`` while its realm is at war, or once
    for each poor harvest (twice for a failed one) at its market or its
    realm's markets."""
    world = facts(world_dir)
    held = politics(world_dir, campaign)
    if last <= first:
        return 0, []
    realm = world.realm_id(driver.get("realm"))
    if driver["kind"] == "war":
        every = int(driver.get("every_days") or 7)
        # A tick on each ``every``-th day the realm is at war on.
        days = [day for day in range((first // every + 1) * every, last + 1, every) if held.enemies(realm, day)]
        enemies: List[str] = []
        for day in days:
            enemies += [enemy for enemy in held.enemies(realm, day) if enemy not in enemies]
        return len(days), ([Text("{realm} is at war with {enemy}", realm=world.realms[realm],
                                 enemy=and_list([world.realms[enemy] for enemy in enemies]))] if days else [])
    ticks, why = 0, []
    for row in _harvest_events(world, _clock(campaign)[1], first + 1, last, held):
        market = world.markets[row["market"]]
        if (row["market"] == str(driver["market"]) if driver.get("market")
                else held.market_realm(market, row["day"]) == realm):
            ticks += 2 if row["verdict"] == "failed" else 1
            why.append(row["text"])
    return ticks, why


def drive_clocks(world_dir: str, campaign: Dict[str, Any], first: int, last: int) -> List[Dict[str, Any]]:
    """Move every clock tied to the world for the days the clock just ran;
    the cards moved. The board is changed in place."""
    moved = []
    for card in (campaign.get("board") or {}).get("cards") or []:
        clock = card.get("clock")
        if not clock or not clock.get("driver") or clock["filled"] >= clock["segments"]:
            continue
        ticks, why = driver_ticks(world_dir, campaign, clock["driver"], first, last)
        if ticks:
            step = min(ticks, clock["segments"] - clock["filled"])
            clock["filled"] += step
            moved.append({"card": card["id"], "title": card["title"], "step": step, "why": why[:3],
                          "full": clock["filled"] >= clock["segments"]})
    return moved


# ---------------------------------------------------------------------------
# Since the last session
# ---------------------------------------------------------------------------

def since(world_dir: str, campaign: Mapping[str, Any], first: int, last: int) -> Dict[str, Any]:
    """What changed in the world from one campaign day to another: the
    feasts kept, what happened, what reached the party, the clocks the world
    moved, the party's market, and the campaign's own quests and battles."""
    first, last = max(0, int(first)), max(0, int(last))
    label = date_label(world_dir, campaign)
    out: Dict[str, Any] = {"from_day": first, "to_day": last, "from_date": label(first), "to_date": label(last),
                           "days": max(0, last - first), "festivals": [], "events": [], "counts": {},
                           "heard": [], "clocks": [], "market": None, "quests": [], "battles": []}
    if last <= first:
        out["note"] = Text("No days have passed on the clock since the last session.")
        return out
    found = events(world_dir, campaign, first + 1, last)
    for row in found:
        out["counts"][row["kind"]] = out["counts"].get(row["kind"], 0) + 1
    out["events"] = sorted(found, key=lambda row: (-row["severity"], row["day"]))[:MAX_DIGEST_EVENTS]
    out["events"].sort(key=lambda row: row["day"])
    out["festivals"] = festivals(world_dir, campaign, first + 1, last)
    news = heard(world_dir, campaign, None, last)
    if news["place"]:
        out["place"] = news["place"]
        out["heard"] = [row for row in news["heard"] if first < row["heard_day"] <= last]
    for card in (campaign.get("board") or {}).get("cards") or []:
        driver = (card.get("clock") or {}).get("driver")
        if driver:
            ticks, why = driver_ticks(world_dir, campaign, driver, first, last)
            if ticks:
                out["clocks"].append({"title": card["title"], "ticks": min(ticks, card["clock"]["segments"]),
                                      "why": why[:3]})
    world = facts(world_dir)
    place = place_for(world_dir, campaign)
    market_id = world.market_of.get(place["id"]) if place else None
    if market_id:
        before, _why = _price_moves(world_dir, campaign, market_id, first)["grain"]
        after, why = _price_moves(world_dir, campaign, market_id, last)["grain"]
        out["market"] = {"id": market_id, "name": world.markets[market_id]["name"],
                         "grain_before": before, "grain_now": after, "why": why,
                         "change_percent": round((after / before - 1.0) * 100) if before else 0}
    for quest in campaign.get("quests") or []:
        if first < (quest.get("opened_day") or 0) <= last:
            out["quests"].append({"title": quest.get("title") or "", "status": "opened"})
        if quest.get("closed_day") is not None and first < quest["closed_day"] <= last:
            out["quests"].append({"title": quest.get("title") or "", "status": quest.get("status")})
    for battle in campaign.get("battles") or []:
        if first < int(battle.get("day") or 0) <= last:
            out["battles"].append({"id": battle.get("id"), "title": battle.get("title") or battle.get("place_name") or "",
                                   "day": battle.get("day")})
    return out


def session_digest(world_dir: str, campaign: Mapping[str, Any], session_id: Any = None) -> Dict[str, Any]:
    """The digest a session opens with: from the start of the session before
    it to its own start (the latest session by default)."""
    sessions = sorted(campaign.get("sessions") or [], key=lambda row: row["number"])
    if not sessions:
        today = _clock(campaign)[0]
        return {**since(world_dir, campaign, today, today), "session": None}
    index = next((number for number, row in enumerate(sessions) if row["id"] == str(session_id)), len(sessions) - 1) \
        if session_id else len(sessions) - 1
    session = sessions[index]
    first = sessions[index - 1]["start_day"] if index > 0 else 0
    digest = since(world_dir, campaign, first, session["start_day"])
    digest["session"] = {"id": session["id"], "number": session["number"], "title": session.get("title") or ""}
    return digest


# ---------------------------------------------------------------------------
# What the players are told
# ---------------------------------------------------------------------------

#: How deep and how long a told piece of news's message may be.
MESSAGE_DEPTH = 6
MESSAGE_CHARS = 4000


def _message(value: Any, depth: int = 0) -> Any:
    """A news message as world/ui_text.py writes it (``{"key", "values"}``
    or ``{"join", "separator"}``, its values numbers, words or messages),
    or None when it is not one."""
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        return value if math.isfinite(value) else None
    if isinstance(value, str):
        return value[:400]
    if not isinstance(value, Mapping) or depth >= MESSAGE_DEPTH:
        return None
    if isinstance(value.get("key"), str) and value["key"]:
        values = value.get("values") if isinstance(value.get("values"), Mapping) else {}
        cleaned = {str(name)[:40]: _message(item, depth + 1) for name, item in list(values.items())[:12]}
        return {"key": value["key"][:400], "values": {name: item for name, item in cleaned.items() if item is not None}}
    if isinstance(value.get("join"), list):
        parts = [_message(part, depth + 1) for part in value["join"][:12]]
        separator = value.get("separator") if isinstance(value.get("separator"), str) else " "
        return {"join": [part for part in parts if part is not None], "separator": separator[:8]}
    return None


def clean_living(value: Any) -> Dict[str, Any]:
    """The campaign's living-world record: the news told to the players,
    each in English and as the message the reader's language says it from."""
    import json
    from . import annotations as anno
    value = value if isinstance(value, Mapping) else {}
    revealed, seen = [], set()
    for row in value.get("revealed") if isinstance(value.get("revealed"), list) else []:
        if not isinstance(row, Mapping):
            continue
        ident, text = anno.text(row.get("id"), 160), anno.text(row.get("text"), 400)
        if not ident or not text or ident in seen:
            continue
        seen.add(ident)
        try:
            day = max(0, int(row.get("day") or 0))
        except (TypeError, ValueError):
            day = 0
        row_out = {"id": ident, "text": text, "day": day}
        # Where it was told from, for the Chronicle the campaign writes (world/play_chronicle.py).
        try:
            row_out.update({"lat": anno.latitude(row["lat"]), "lon": anno.longitude(row["lon"])})
        except (KeyError, TypeError, ValueError):
            pass
        said = _message(row.get("message"))
        if isinstance(said, Mapping) and len(json.dumps(said, ensure_ascii=False)) <= MESSAGE_CHARS:
            row_out["message"] = said
        revealed.append(row_out)
    return {"revealed": revealed[-MAX_REVEALED:]}


def reveal(campaign: Dict[str, Any], news: Any, shown: Any) -> None:
    """Tell the players one piece of news, or take it back. The news comes
    as the Today card shows it: its English and, beside it, its message
    (the ``i18n`` sidecar's ``text``), which player mode says in the
    player's own language."""
    if not isinstance(news, Mapping) or not news.get("id"):
        raise ValueError("Say which news to tell the players")
    living = clean_living(campaign.get("living"))
    rows = [row for row in living["revealed"] if row["id"] != str(news["id"])]
    if shown is not False:
        text = news.get("text")
        message = news.get("message") or (text.message() if isinstance(text, Text) else None)
        rows.append({"id": news["id"], "text": text, "day": news.get("day"), "message": message,
                     "lat": news.get("lat"), "lon": news.get("lon")})
    campaign["living"] = clean_living({"revealed": rows})


def player_news(campaign: Mapping[str, Any], limit: int = 12) -> List[str]:
    """The news the players have been told, newest first."""
    rows = clean_living(campaign.get("living"))["revealed"]
    return [row["text"] for row in sorted(rows, key=lambda row: -row["day"])[:limit]]


# ---------------------------------------------------------------------------
# The Today card's section
# ---------------------------------------------------------------------------

def today(world_dir: str, campaign: Mapping[str, Any]) -> Dict[str, Any]:
    """The world as it stands on the campaign's day: the news at the party's
    town, its market's movers, the rumours there and the digest the latest
    session opened with."""
    news = heard(world_dir, campaign)
    out: Dict[str, Any] = {"day": news["day"], "place": news["place"], "heard": news["heard"][:8],
                           "on_the_road": news["on_the_road"][:4], "note": news.get("note") or "",
                           "market": None, "rumours": [], "digest": session_digest(world_dir, campaign),
                           "wars": [], "revealed": clean_living(campaign.get("living"))["revealed"]}
    world = facts(world_dir)
    out["wars"] = [{"a": world.realms[a], "b": world.realms[b]} for a, b in politics(world_dir, campaign).wars(news["day"])]
    if news["place"]:
        out["rumours"] = rumours(world_dir, campaign, news=news)
        market_id = world.market_of.get(news["place"]["id"])
        if market_id:
            try:
                sheet = market_today(world_dir, campaign, market_id)
                out["market"] = {"id": market_id, "name": sheet["market"]["name"], "harvest": sheet["harvest"],
                                 "movers": sheet["movers"][:5],
                                 "costs": [row for row in sheet["costs"] if row["id"] in ("meal", "bed", "room")]}
            except (LookupError, ValueError):
                out["market"] = None
    return out
