"""Starter campaigns: a first campaign seeded from the world it is played in.

A world with no campaign offers a handful of starting shapes -- a sandbox
hexcrawl from a frontier town, intrigue in a capital, a quest across a
realm, a sea voyage between ports, a one-shot near a place of power. Each
reads the world's own places and lore and writes an ordinary campaign: a
profile, a party token at a real town, the first session's strong start
and secrets, a few quests drawn from the world's story hooks, wars,
creatures and places of power, a board card for the first session, and a
clock that starts in the season the shape suits, in the calendar of the
people who live there. Nothing is kept that marks it as a starter: once
made it is the author's campaign like any other.

A preview and the campaign it makes are read the same way from the same
saved files, so the preview's ``token`` names exactly what will be
written; a world rebuilt between the two is refused (``StarterConflict``)
rather than made into a campaign the author did not see.
"""
from __future__ import annotations

import hashlib
import json
import os
from typing import Any, Dict, List, Mapping, Optional

from .manifest import read_json
from .ui_text import Text

#: Each shape: where the party starts, the season the clock starts in, what
#: the party carries and how far it sees under fog. Titles and blurbs are
#: said by the client (web/campaign.js) in the reader's language.
STARTERS = (
    {"id": "hexcrawl", "title": "Sandbox hexcrawl", "start": "frontier", "season": "spring",
     "supplies_days": 14, "reveal_km": 60, "fog": True,
     # The players' map ends at the town: they know the places round it
     # and nothing past the fog (web/campaign.js campaignFeatureIsVisible).
     "categories": ("capitals", "settlements", "ports", "markets", "wonders")},
    {"id": "intrigue", "title": "City intrigue", "start": "capital", "season": "autumn",
     "supplies_days": None, "reveal_km": 0, "fog": False},
    {"id": "quest", "title": "Quest across the realm", "start": "capital", "season": "spring",
     "supplies_days": 10, "reveal_km": 40, "fog": False},
    {"id": "voyage", "title": "Sea voyage", "start": "port", "season": "summer",
     "supplies_days": 30, "reveal_km": 80, "fog": False},
    {"id": "oneshot", "title": "One-shot", "start": "wonder", "season": "winter",
     "supplies_days": None, "reveal_km": 0, "fog": False},
)
STARTER_IDS = tuple(row["id"] for row in STARTERS)
#: The calendar mark each season's clock starts on, northern hemisphere.
SEASON_MARKS = {"spring": "spring_equinox", "summer": "summer_solstice",
                "autumn": "autumn_equinox", "winter": "winter_solstice"}
MAX_HOOKS = 3
MAX_SECRETS = 4
#: The share of a region's sides, along its edges, no party starts in.
REGION_EDGE = 0.1
#: How many other towns lie within reach (km) of a region's frontier town.
NEAR_TOWNS, NEAR_KM = 3, 60.0
TIER_ORDER = {"Capital": 0, "Regional centre": 1, "Town": 2}


class StarterConflict(ValueError):
    """The world changed between the preview and the campaign it named."""


def _say(template: str, **values: Any) -> str:
    """Campaign text, written into the author's campaign in English like the
    world's generated lore; the author's own from then on."""
    return template.format(**values)


def _plain(text: Any) -> str:
    from .roll_table_templates import _plain as plain
    return " ".join(plain(text).split())


class _World:
    """What the starters read from a saved world, once."""

    def __init__(self, world_dir: str):
        from .living_world import _km, facts
        self.dir = world_dir
        self.facts = facts(world_dir)
        lore = read_json(os.path.join(world_dir, "world_lore.json"), {}) or {}
        # A region world's campaign begins in its region, among what the
        # region holds of the planet's lore (world/region_worlds.py).
        from .region_worlds import scoped_lore
        self.lore = scoped_lore(world_dir, lore) if self.facts.region else lore
        self.km = lambda a, b: float(_km(a["lat"], a["lon"], [b["lat"]], [b["lon"]], self.facts.radius_km)[0])
        self.places = sorted(self.facts.places, key=lambda row: (TIER_ORDER.get(row.get("tier"), 3), str(row["id"])))
        self.realm_by_name = {str(row.get("name")): row for row in self.lore.get("realms") or []
                              if isinstance(row, Mapping) and row.get("name")}
        self._biomes = None
        overrides = read_json(os.path.join(world_dir, "overrides.json"), {}) or {}
        self.pins = [
            {**row, "link_kind": "pin", "link_id": str(row.get("id") or f"author_pin_{index}")}
            for index, row in enumerate(overrides.get("custom_pois") or [], 1)
            if isinstance(row, Mapping) and row.get("name")
            and row.get("lat") is not None and row.get("lon") is not None
        ]
        self.powers = self._power_places()
        try:
            from .roll_tables import read as read_tables
            self.tables = read_tables(world_dir)["tables"]
        except (OSError, ValueError):
            self.tables = []

    def _power_places(self) -> List[Dict[str, Any]]:
        summary = read_json(os.path.join(self.dir, "world_summary.json"), {}) or {}
        names = (summary.get("names") or {}).get("powers") or {}
        sources = {
            str(names.get(f"P{index}") or row.get("name") or "").casefold():
                (f"powers:P{index}", str(row.get("id") or f"power_{index}"))
            for index, row in enumerate(summary.get("places_of_power") or [], 1)
            if isinstance(row, Mapping)
        }
        powers = []
        for row in self.lore.get("places_of_power") or []:
            if (not isinstance(row, Mapping) or not row.get("name")
                    or row.get("lat") is None or row.get("lon") is None):
                continue
            link, feature_id = sources.get(str(row["name"]).casefold(), ("", ""))
            powers.append({**row, "id": feature_id, "link_kind": "place", "link_id": link})
        return powers

    def realm_of(self, place: Mapping[str, Any]) -> Optional[Mapping[str, Any]]:
        realm_id = self.facts.realm_of.get(place["id"])
        row = next((row for row in self.lore.get("realms") or [] if isinstance(row, Mapping)
                    and str(row.get("id")) == realm_id), None)
        return (row or self.realm_by_name.get(str(place.get("realm") or ""))
                or ({"id": "", "name": place["realm"]} if self.facts.region and place.get("realm") else None))

    def biome(self, place: Mapping[str, Any]) -> str:
        """The biome the town stands in, from the saved grid."""
        if self._biomes is None:
            import numpy as np
            from .biomes import BIOMES
            try:
                with np.load(os.path.join(self.dir, "world_data.npz"), allow_pickle=False) as data:
                    self._biomes = (np.array(data["biome_id"]), BIOMES)
            except (OSError, KeyError, ValueError):
                self._biomes = (None, BIOMES)
        grid, names = self._biomes
        if grid is None or place.get("row") is None:
            return ""
        row, col = int(place["row"]), int(place["col"])
        if not (0 <= row < grid.shape[0] and 0 <= col < grid.shape[1]):
            return ""
        index = int(grid[row, col])
        return str(names[index][1]).lower() if 0 <= index < len(names) else ""

    def nearest(self, origin: Mapping[str, Any], rows: List[Mapping[str, Any]]) -> Optional[Mapping[str, Any]]:
        rows = [row for row in rows if row.get("lat") is not None and row is not origin]
        return min(rows, key=lambda row: self.km(origin, row)) if rows else None

    def capital(self) -> Optional[Mapping[str, Any]]:
        return self.places[0] if self.places else None

    def frontier(self) -> Optional[Mapping[str, Any]]:
        """A town on the edge of its realm: where a war is fought, or else the
        town of the first capital's realm nearest another realm's towns."""
        # A region's edge is where its map stops, not a frontier: the party
        # there had half its first circle off the sheet. Nor is a skerry with
        # no other town in reach.
        inside = None
        from .disc_worlds import disc_of
        if self.facts.region and disc_of(self.dir) is None:
            from .region_worlds import window_test
            inside = window_test(self.dir, margin=REGION_EDGE)

        def off_the_edge(rows):
            if inside is None:
                return rows
            held = [row for row in rows if inside(row["lat"], row["lon"])]
            return ([row for row in held if sum(self.km(row, other) <= NEAR_KM for other in self.places) > NEAR_TOWNS]
                    or held or rows)

        for pair in self.facts.wars:
            towns = [self.facts.by_id[pid] for pid in self.facts.frontiers.get(pair) or []
                     if pid in self.facts.by_id]
            if towns:
                return off_the_edge(towns)[0]
        capital = self.capital()
        if capital is None:
            return None
        ours = self.facts.realm_of.get(capital["id"])
        mine = [self.facts.by_id[pid] for pid in self.facts.realm_towns.get(ours) or [] if pid != capital["id"]]
        others = [row for row in self.places if self.facts.realm_of.get(row["id"]) not in (None, ours)]
        mine = off_the_edge(mine)
        if mine and others:
            return min(mine, key=lambda row: min(self.km(row, other) for other in others))
        if mine:
            return max(mine, key=lambda row: self.km(capital, row))
        return next((row for row in self.places if row is not capital), capital)

    def port(self) -> Optional[Mapping[str, Any]]:
        return next((row for row in self.places if row.get("port")), None)

    def wonder(self) -> Optional[Mapping[str, Any]]:
        """The town nearest one of the world's places of power."""
        powers = [row for row in self.lore.get("places_of_power") or []
                  if isinstance(row, Mapping) and row.get("lat") is not None]
        best = None
        for power in powers:
            town = self.nearest(power, self.places)
            if town is not None and (best is None or self.km(power, town) < best[0]):
                best = (self.km(power, town), town)
        return best[1] if best else self.capital()

    def start(self, kind: str) -> Optional[Mapping[str, Any]]:
        found = {"capital": self.capital, "frontier": self.frontier,
                 "port": self.port, "wonder": self.wonder}[kind]()
        # A voyage needs a port; the others start in the capital at worst.
        return found or (None if kind == "port" else self.capital())


def _season_day(world: _World, season: str, lat: float) -> float:
    """The day of the year a season's mark falls on where the party stands."""
    calendar = world.facts.calendar or {}
    year = float((calendar.get("year") or {}).get("days") or 365.0)
    mark = next((row for row in calendar.get("marks") or []
                 if row.get("id") == SEASON_MARKS[season]), None)
    day = float(mark["day_of_year"]) if mark else {"spring": 0.0, "summer": .25, "autumn": .5,
                                                     "winter": .75}[season] * year
    # The seasons named are the start place's own: south of the equator the
    # northern spring is autumn.
    if lat < 0:
        day = (day + year / 2.0) % year
    return round(day, 3)


def _local_date(world: _World, place: Mapping[str, Any], day: float) -> Dict[str, Any]:
    try:
        from .calendar_designer import local_date
        return local_date(world.dir, place["lat"], place["lon"], day) or {}
    except (LookupError, OSError, ValueError, KeyError):
        return {}


# Saved facts fill the slots that suit each premise. A spare slot stays
# empty when the world has no relevant source for it.
_HOOK_ORDER = {
    "hexcrawl": ("creature", "war", "story", "trail", "rumour"),
    "intrigue": ("story", "rumour", "war"),
    "quest": ("story", "supplies", "war", "rumour"),
    "voyage": ("market", "story", "rumour"),
    "oneshot": ("story", "rumour", "creature"),
}


def _opening_hook(world: _World, starter: str, start: Mapping[str, Any],
                  destination: Optional[Mapping[str, Any]], power: Optional[Mapping[str, Any]]) -> tuple:
    town = start["name"]
    if starter == "hexcrawl":
        return (_say("Survey from {town}", town=town),
                _say("Start the survey at {town}, then choose what to explore beyond the known ground.", town=town),
                _say("The country beyond {town} is waiting to be mapped.", town=town), start)
    if starter == "intrigue":
        return (_say("Who speaks for {town}?", town=town),
                _say("Make {town} the meeting place and decide whose backing the party needs.", town=town),
                _say("Find an ally in {town}.", town=town), start)
    if starter == "quest" and destination:
        return (_say("The task leads to {town}", town=destination["name"]),
                _say("Take the task from {start} to its destination at {town}, {km} km away.",
                     start=town, town=destination["name"], km=round(world.km(start, destination))),
                _say("The task starts in {town}.", town=town), destination)
    if starter == "quest":
        return (_say("A task in {town}", town=town),
                _say("Choose where the task given in {town} will take the party.", town=town),
                _say("The task starts in {town}.", town=town), start)
    if starter == "voyage":
        notes = (_say("Choose the crossing from {start} to the port of {town}.",
                      start=town, town=destination["name"]) if destination
                 else _say("The voyage leaves the port of {town}. Choose the destination.", town=town))
        return (_say("Departure from {town}", town=town), notes,
                _say("Arrange passage from {town}.", town=town), destination or start)
    if power:
        wonder = _plain(power.get("supernatural_phenomenon") or power.get("origin_legend") or power.get("kind"))
        return (_say("One night near {place}", place=power["name"]),
                _say("Start in {town}. Use what the world records about {place}: {wonder}.",
                     town=town, place=power["name"], wonder=wonder),
                _say("Something unusual is happening outside {town}.", town=town), power)
    return (_say("One evening in {town}", town=town),
            _say("Set the whole encounter in {town}. Choose what has brought everyone together.", town=town),
            _say("What will happen tonight in {town}?", town=town), start)


def _hook_link(place: Optional[Mapping[str, Any]]) -> List[Dict[str, str]]:
    if not place:
        return []
    ident = place.get("link_id", f"cities:{place['id']}" if place.get("id") else "")
    return [{"kind": place.get("link_kind", "place"), "id": ident, "label": place["name"]}] if ident else []


def _hooks(world: _World, starter: str, start: Mapping[str, Any], realm: Optional[Mapping[str, Any]],
           destination: Optional[Mapping[str, Any]]) -> List[Dict[str, Any]]:
    """A beginning for this premise, then relevant facts from the saved world."""
    realm_name = str((realm or {}).get("name") or "")
    town = start["name"]
    power = world.nearest(start, world.powers) if starter == "oneshot" else None
    anchors = [row for row in (start, destination, power) if row is not None]
    names = {row["name"].casefold() for row in anchors}
    options = {"opening": _opening_hook(world, starter, start, destination, power)}

    # A story belongs to the places it names. Use an existing town, power
    # site or author pin when its saved location resolves unambiguously.
    stories = []
    for row in world.lore.get("story_hooks") or []:
        if not isinstance(row, Mapping) or not row.get("title"):
            continue
        location = str(row.get("key_location") or "").casefold()
        linked = [place for place in [*world.pins, *world.powers, *world.places]
                  if place["name"].casefold() == location]
        place = linked[0] if len(linked) == 1 else None
        at_destination = bool(destination and destination["name"].casefold() == location)
        if location in names:
            # Generated capital politics are a better source for intrigue
            # than for a voyage or for a task whose destination is elsewhere.
            category = str(row.get("category") or "").casefold()
            if (starter in ("quest", "voyage") and destination and not at_destination
                    and category == "hearth and authority"):
                continue
            relevant = 0 if at_destination else 1
        elif starter == "intrigue" and realm_name and location == realm_name.casefold():
            relevant = 2
        elif starter in ("hexcrawl", "oneshot") and place and world.km(start, place) <= 180:
            relevant = 2
        else:
            continue
        stories.append((relevant, row, place))
    if stories:
        _, story, place = min(stories, key=lambda row: row[0])
        # The report, title and link belong to the GM. A player blurb never
        # repeats details from a pin or an unpublished story record.
        options["story"] = (_plain(story["title"]), _plain(story.get("synopsis")) + " (From the world's story hooks.)",
                            _say("There is a story to follow up near {town}.", town=town), place)

    scope_names = names | {realm_name.casefold()}
    for table in world.tables:
        scope = table.get("scope") or {}
        scopes = {str(name).casefold() for name in [*(scope.get("places") or []), scope.get("name") or ""]}
        if table.get("kind") == "rumours" and scope_names & scopes and table.get("entries"):
            rumour = max(table["entries"], key=lambda row: row["weight"])
            options["rumour"] = (_say("A rumour from {table}", table=table["title"]), rumour["text"],
                                 _say("Listen for rumours in {town}.", town=town), start)
            break
    ours = world.facts.realm_of.get(start["id"])
    enemy = next(iter(world.facts.enemies.get(ours) or []), None)
    if enemy:
        theirs = world.facts.realms.get(enemy, enemy)
        options["war"] = (_say("War with {realm}", realm=theirs),
                          _say("{ours} is at war with {theirs}; the living world moves the war on as the clock runs.",
                               ours=realm_name or town, theirs=theirs),
                          _say("Soldiers on the roads, and talk of a war."), start)
    for creature in world.facts.creatures:
        if start["id"] in (creature.get("towns") or []):
            options["creature"] = (
                _say("The {creature} about {town}", creature=creature["name"], town=town),
                _say("A {creature} (danger {danger}) ranges around {town} (from the world's bestiary).",
                     creature=creature["name"], danger=creature["danger"], town=town),
                _say("Look for signs of the creatures around {town}.", town=town), start)
            break
    market = world.facts.markets.get(world.facts.market_of.get(start["id"]) or "")
    if market and market["port"]:
        options["market"] = (_say("Cargo from {market}", market=market["name"]),
                             _say("The saved market at {market} trades by sea. Pick a cargo to take aboard.",
                                  market=market["name"]),
                             _say("Ask what cargo is waiting at the harbour."),
                             world.facts.by_id.get(market["settlement"]))

    if market:
        options["supplies"] = (
            _say("Resupply at {market}", market=market["name"]),
            _say("The market at {market} serves {town}. Decide what to take for the journey.",
                 market=market["name"], town=town),
            _say("Check supplies before setting out."), world.facts.by_id.get(market["settlement"]))
    if starter == "hexcrawl":
        nearby = world.nearest(start, world.places)
        if nearby:
            options["trail"] = (
                _say("A trail towards {town}", town=nearby["name"]),
                _say("{town} is {km} km from {start}. Choose where the party looks for a way there.",
                     town=nearby["name"], km=round(world.km(start, nearby)), start=town),
                _say("Look for a way through the country around {town}.", town=town), nearby)

    hooks = []
    seen = set()
    for key in ("opening", *_HOOK_ORDER[starter]):
        if key not in options:
            continue
        title, notes, player_text, place = options[key]
        if title not in seen:
            hooks.append({"title": title[:160], "notes": notes[:2000], "player_text": player_text[:600],
                          "place": place})
            seen.add(title)
        if len(hooks) == MAX_HOOKS:
            break
    return hooks


def _secrets(world: _World, start: Mapping[str, Any], hooks: List[Mapping[str, Any]]) -> List[str]:
    """What the party may learn in the first session: true things the world records."""
    rows: List[str] = []
    regiment = next((row for row in world.lore.get("regiments") or [] if isinstance(row, Mapping)
                     and str(row.get("station")) == start["id"] and row.get("name")), None)
    if regiment:
        rows.append(str(_say("{name} holds {town}: {count} soldiers.", name=regiment["name"], town=start["name"],
                             count=f"{int(regiment.get('total') or 0):,}")))
    market_id = world.facts.market_of.get(start["id"])
    market = world.facts.markets.get(market_id or "")
    if market and market["settlement"] != start["id"]:
        rows.append(str(_say("{town} sells its goods at the market in {market}.", town=start["name"], market=market["name"])))
    elif market:
        rows.append(str(_say("{town} is a market town; the country around brings its goods here.", town=start["name"])))
    for hook in hooks:
        place = hook.get("place")
        if place and place is not start:
            rows.append(str(_say("{place} lies {km} km from {town}.", place=place["name"], town=start["name"],
                                 km=f"{round(world.km(start, place)):,}")))
    biome = world.biome(start)
    if biome:
        rows.append(str(_say("The country about {town} is {biome}.", town=start["name"], biome=biome)))
    return rows[:MAX_SECRETS]


def _destination(world: _World, starter: Mapping[str, Any], start: Mapping[str, Any]) -> Optional[Mapping[str, Any]]:
    if starter["id"] == "quest":
        ours = world.facts.realm_of.get(start["id"])
        towns = [world.facts.by_id[pid] for pid in world.facts.realm_towns.get(ours) or [] if pid != start["id"]]
        return max(towns, key=lambda row: world.km(start, row)) if towns else world.nearest(start, world.places)
    if starter["id"] == "voyage":
        ports = [row for row in world.places if row.get("port") and row is not start]
        theirs = [row for row in ports if world.facts.realm_of.get(row["id"]) != world.facts.realm_of.get(start["id"])]
        if world.facts.region:
            # A region's harbours lie close together: a voyage goes some way.
            ports = theirs = [row for row in ports if world.km(start, row) >= 100.0] or ports
        return world.nearest(start, theirs or ports)
    return None


def _story(starter: Mapping[str, Any], start: Mapping[str, Any], realm_name: str, biome: str,
           destination: Optional[Mapping[str, Any]], seasonless: bool = False) -> Dict[str, str]:
    """The profile's title and summary and the first session's strong start."""
    town, there = start["name"], (destination or {}).get("name") or start["name"]
    land = biome or _say("unmapped country")
    realm = realm_name or town
    return {
        "hexcrawl": {"title": _say("The marches beyond {town}", town=town),
                     "summary": _say("The map ends at {town}. Everything past it is for the party to find.", town=town),
                     "strong_start": _say("The last inn of {town}, on the edge of {realm}: a stranger pays the party "
                                          "in coin they have never seen to go and look at what lies beyond, "
                                          "{land} that no map of theirs shows.", town=town, realm=realm, land=land)},
        "intrigue": {"title": _say("The court of {town}", town=town),
                     "summary": _say("Who holds {town}, and who wants it.", town=town),
                     "strong_start": _say("A body in the market square of {town} at dawn, the seal of {realm} "
                                          "in its fist, and the watch already looking for someone to blame.",
                                          town=town, realm=realm)},
        "quest": {"title": _say("The road from {town} to {there}", town=town, there=there),
                  "summary": _say("A task that leads from {town} across {realm} to {there}.", town=town,
                                  realm=realm, there=there),
                  "strong_start": _say("In {town}, the party is handed something that must reach {there} before "
                                       "the year turns, and told not to open it." if seasonless else
                                       "In {town}, the party is handed something that must reach {there} before "
                                       "the season turns, and told not to open it.", town=town, there=there)},
        "voyage": {"title": _say("The crossing from {town}", town=town),
                   "summary": _say("A ship out of {town}, bound for {there}.", town=town, there=there),
                   "strong_start": _say("The harbour of {town} at the turn of the tide: the ship for {there} sails "
                                        "within the hour, a berth short, and someone on the quay wants the party "
                                        "off it.", town=town, there=there)},
        "oneshot": {"title": _say("One night in {town}", town=town),
                    "summary": _say("A single evening's adventure in {town}.", town=town),
                    "strong_start": _say("Midwinter in {town}: the road is snowed shut, the lamps are going out one "
                                         "by one, and something is knocking at the gate.", town=town)},
    }[starter["id"]]


def plan(world_dir: str, starter_id: Any, world: Optional[_World] = None) -> Dict[str, Any]:
    """What one starter would make in this world: the campaign (not yet
    normalised, without ids) and the preview the author is shown."""
    starter = next((row for row in STARTERS if row["id"] == starter_id), None)
    if starter is None:
        raise KeyError(Text("No such campaign starter"))
    world = world or _World(world_dir)
    start = world.start(starter["start"])
    if start is None:
        raise ValueError(Text("This world has no towns to start a campaign in"))
    realm = world.realm_of(start)
    realm_name = str((realm or {}).get("name") or start.get("realm") or "")
    destination = _destination(world, starter, start)
    hooks = _hooks(world, starter["id"], start, realm, destination)
    secrets = _secrets(world, start, hooks)
    seasonless = bool((world.facts.calendar or {}).get("seasonless"))
    story = _story(starter, start, realm_name, world.biome(start), destination, seasonless)
    day = _season_day(world, starter["season"], float(start["lat"]))
    date = _local_date(world, start, day)
    realm_key = world.facts.realm_key(str((realm or {}).get("id") or "")) if realm else ""
    links = _hook_link(start)
    if realm_key:
        links.append({"kind": "realm", "id": realm_key, "label": realm_name})
    if destination:
        links += _hook_link(destination)
    session_body = "\n".join([str(story["strong_start"]), "", str(_say("Secrets and clues:")),
                              *[f"- {row}" for row in secrets]])
    cards = [{"lane": "lane_next", "kind": "session", "title": str(_say("Session 1 at {town}", town=start["name"])),
              "body": session_body, "day": 0, "links": links}]
    ours = world.facts.realm_of.get(start["id"])
    enemy = next(iter(world.facts.enemies.get(ours) or []), None)
    if enemy and realm_key:
        cards.append({"lane": "lane_ideas", "kind": "threat",
                      "title": str(_say("The war comes to {town}", town=start["name"])),
                      "body": str(_say("Ticks while {realm} is at war.", realm=realm_name)),
                      "links": [{"kind": "realm", "id": realm_key, "label": realm_name}],
                      "clock": {"segments": 6, "driver": {"kind": "war", "realm": realm_key, "label": realm_name,
                                                          "every_days": 14}}})
    for hook in hooks:
        place = hook.get("place")
        cards.append({"lane": "lane_ideas", "kind": "quest", "title": str(hook["title"]), "body": str(hook["notes"]),
                      "links": _hook_link(place)})
    from .campaign_board import empty as empty_board
    board = empty_board()
    board["cards"] = cards
    party = {"name": str(_say("The party")), "kind": "party", "lat": float(start["lat"]), "lon": float(start["lon"]),
             "player_visible": True, "reveal_km": starter["reveal_km"], "supplies_days": starter["supplies_days"],
             "notes": str(_say("A placeholder for the party: write each player's character here, "
                               "with what they want and what they owe."))}
    fog = {"enabled": bool(starter["fog"]), "steps": []}
    if starter["fog"] and starter["reveal_km"]:
        # The party has seen the country round where it stands; the fog
        # hides the rest from the first evening (world/campaign_fog.py).
        fog["steps"].append({"op": "reveal", "kind": "circle", "radius_km": starter["reveal_km"],
                             "points": [[float(start["lon"]), float(start["lat"])]]})
    campaign = {
        "name": f"{starter['title']}: {start['name']}",
        "player_title": str(story["title"]),
        "player_summary": str(story["summary"]),
        "clock": {"day": 0, "start_day_of_year": day},
        "calendar": str(date.get("calendar") or ""),
        "visible_lore_categories": list(starter.get("categories") or ()),
        "fog": fog,
        "starting_place": {
            "id": start["id"], "name": start["name"],
            "category": ("capitals" if start.get("tier") == "Capital"
                         else "ports" if start.get("port") else "settlements"),
            "lat": party["lat"], "lon": party["lon"],
        },
        "tokens": [party],
        "quests": [{"title": str(hook["title"]), "notes": str(hook["notes"]), "player_text": str(hook["player_text"]),
                    "player_visible": False, "feature_ids": [hook["place"]["id"]]
                    if hook.get("place") and hook["place"].get("id") else []}
                   for hook in hooks],
        # The town alone: the session list already says "Session 1: ", and
        # the board card's "Session 1 at" read twice there.
        "sessions": [{"number": 1, "title": str(start["name"]),
                      "strong_start": str(story["strong_start"])[:600], "start_day": 0,
                      "secrets": [{"text": row[:240]} for row in secrets]}],
        "board": board,
    }
    preview = {
        # Where the places stand, so the card can show the world's own map
        # round them (web/campaign.js starterArt).
        "id": starter["id"], "start": {"id": start["id"], "name": start["name"], "tier": start.get("tier") or "",
                                       "realm": realm_name, "port": bool(start.get("port")),
                                       "lat": round(float(start["lat"]), 4), "lon": round(float(start["lon"]), 4)},
        "destination": {"id": destination["id"], "name": destination["name"],
                        "lat": round(float(destination["lat"]), 4),
                        "lon": round(float(destination["lon"]), 4)} if destination else None,
        # A world whose sun stands still has no seasons to start in.
        "season": "" if seasonless else starter["season"],
        **({"by_light": True} if (world.facts.calendar or {}).get("seasons_by_light") else {}),
        "southern": float(start["lat"]) < 0,
        "date": date.get("text") or "", "calendar_name": date.get("culture") or "",
        "hooks": [str(hook["title"]) for hook in hooks], "secrets": len(secrets),
        "fog": bool(starter["fog"]), "name": campaign["name"],
    }
    preview["token"] = hashlib.sha256(json.dumps(campaign, sort_keys=True, default=str).encode("utf-8")).hexdigest()[:32]
    return {"campaign": campaign, "preview": preview}


def previews(world_dir: str) -> Dict[str, Any]:
    """Every starter this world can make, as the author is shown them."""
    try:
        world = _World(world_dir)
    except (OSError, KeyError, ValueError):
        # A world with nothing saved to read yet ("This world has no saved
        # summary": a region sheet, a build under way) has no starters; the
        # Campaign tab's empty state says so rather than reporting an error.
        return {"starters": []}
    rows = []
    for starter in STARTERS:
        try:
            rows.append(plan(world_dir, starter["id"], world)["preview"])
        except (KeyError, ValueError):
            continue
    return {"starters": rows}


def campaign_from(world_dir: str, starter_id: Any, token: Any, name: Any = None) -> Dict[str, Any]:
    """The campaign a starter makes, as the preview named it."""
    made = plan(world_dir, starter_id)
    if token and str(token) != made["preview"]["token"]:
        raise StarterConflict(Text("The world changed since this starter was shown. Look at it again before "
                                   "you start the campaign."))
    campaign = made["campaign"]
    name = " ".join(str(name or "").split())[:80]
    if name:
        campaign["name"] = name
    return campaign
