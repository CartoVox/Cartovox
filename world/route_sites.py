"""The places a road makes: waystations, crossings, lights, towers, mines and
battlefields, proposed from the saved world for the landmarks overlay.

None of them is simulated and none is saved: each is read, on every overlay
read, from what the world already holds, and offered as a generated proposal
the author may keep (as a story pin) or ignore.

* **Waystations** stand a day's cart travel apart along the saved roads,
  where the road is more than half a day from any town.
* **Bridges, fords and ferries** stand where a road meets a river, chosen by
  the river's saved bankfull width and depth: a shallow stream is forded, a
  wide one ferried, the rest bridged.
* **Lighthouses** stand on the most exposed shore cell beside each port.
* **Watchtowers** stand at the held passes and where a road crosses from one
  realm into another.
* **Mines** are the worked deposits (world/deposits.py), under their own names.
* **Battlefields** are the battles a campaign's log has shown to its players
  and the Chronicle's wars that name a place.
* **Wrecks** lie on the sea lanes where they cross a reef, shoal water or a
  narrow strait, or run through storm-prone sea or gales, each named for
  the nearest port: "The Saltmere Wreck".
* **Hoards** lie at the lairs of the bestiary's dangerous creatures, in one
  named cave in three, and where the Chronicle ended a town.

Each is named for the nearest town, whose name is already in its people's
tongue: "Kelmar Ford", "Saltmere Light".
"""

from __future__ import annotations

import copy
import hashlib
import math
import os
import threading
from collections import OrderedDict
from typing import Any, Dict, Iterable, List, Mapping, Sequence

import numpy as np

#: A day's travel by cart on a made road, km.
DAY_KM = 40.0
#: The most of each kind one world offers, so a dense network stays legible.
LIMITS = {"waystation": 240, "bridge": 240, "ford": 160, "ferry": 80,
          "lighthouse": 120, "watchtower": 160, "mine": 160, "battlefield": 120,
          "wreck": 80, "hoard": 80}
#: Wrecks stand at least this far apart, km, on one lane or on two that
#: share a stretch of sea.
WRECK_SPACING_KM = 400.0
#: Sea shallower than this beside a lane is shoal water, m.
SHOAL_DEPTH_M = 12.0
#: Reef cover above which a lane is crossing a reef.
REEF_DENSITY = 0.5
#: Prevailing wind at or above which a lane runs through gales, m/s.
GALE_WIND_MS = 12.0
#: The bestiary's danger (1 harmless .. 5 deadly) from which a creature's lair holds a hoard.
HOARD_DANGER = 3
#: Rivers narrower and shallower than these are forded; wider than the
#: ferry width, crossed by boat.
FORD_DEPTH_M = 1.0
FORD_WIDTH_M = 60.0
FERRY_WIDTH_M = 400.0

TOWN_CATEGORIES = ("capitals", "settlements", "ports")

KINDS = {
    # kind: (label, icon, overlay category)
    "waystation": ("Waystation", "signpost", "route_sites"),
    "bridge": ("Bridge", "bridge", "route_sites"),
    "ford": ("Ford", "ford", "route_sites"),
    "ferry": ("Ferry", "ship", "route_sites"),
    "lighthouse": ("Lighthouse", "lighthouse", "route_sites"),
    "watchtower": ("Watchtower", "tower", "route_sites"),
    "mine": ("Mine", "pickaxe", "mines"),
    "battlefield": ("Battlefield", "swords", "battlefields"),
    "wreck": ("Wreck", "ship", "wrecks"),
    "hoard": ("Hoard", "chest", "hoards"),
}
#: What a wreck is called after its port, the first and the next ones there.
ORDINALS = ("", "Second ", "Third ", "Fourth ")
#: Why a ship was lost there, with the hook a game master reads out.
WRECK_HOOKS = {
    "reef": "A merchantman tore her hull on the reef off {port}. Divers say her strongroom is still sealed.",
    "strait": "A ship was driven onto the rocks in the narrows near {port}; the wreckers of that coast swear they found nothing.",
    "shoal": "A ship ran aground on the shoals off {port} and broke up in the next blow; her cargo still washes ashore after storms.",
    "storm": "A ship was lost in a storm on the lane past {port}, and what she carried was never landed.",
}
#: The name a site takes after its nearest town.
NAMES = {"waystation": "{town} Waystation", "bridge": "{town} Bridge", "ford": "{town} Ford",
         "ferry": "{town} Ferry", "lighthouse": "{town} Light", "watchtower": "{town} Watch"}


def _unit(lat: np.ndarray, lon: np.ndarray) -> np.ndarray:
    la, lo = np.radians(lat), np.radians(lon)
    return np.stack([np.cos(la) * np.cos(lo), np.cos(la) * np.sin(lo), np.sin(la)], axis=-1)


class _Towns:
    """The overlay's named towns, for naming a site and measuring how far
    it is from shelter."""

    def __init__(self, features: Iterable[Mapping[str, Any]], radius_km: float):
        rows = [row for row in features if row.get("category") in TOWN_CATEGORIES and row.get("name")]
        self.names = [str(row["name"]) for row in rows]
        self.radius = radius_km
        self.xyz = (_unit(np.array([row["lat"] for row in rows], float),
                          np.array([row["lon"] for row in rows], float))
                    if rows else np.zeros((0, 3)))

    def nearest(self, lat: np.ndarray, lon: np.ndarray) -> tuple:
        """The nearest town's index and distance (km) for each point."""
        points = _unit(np.atleast_1d(lat), np.atleast_1d(lon))
        if not len(self.names):
            return np.full(points.shape[0], -1), np.full(points.shape[0], np.inf)
        cosine = np.clip(points @ self.xyz.T, -1.0, 1.0)
        index = np.argmax(cosine, axis=1)
        return index, self.radius * np.arccos(cosine[np.arange(points.shape[0]), index])

    def name(self, index: int) -> str:
        return self.names[index] if 0 <= index < len(self.names) else ""


def _summary_towns(world_dir: str) -> List[Dict[str, Any]]:
    """Every settlement the summary holds, named as the overlay names them:
    the overlay itself keeps only the likeliest towns, and a waystation is
    measured from any town at all."""
    from .manifest import read_json

    summary = read_json(os.path.join(world_dir, "world_summary.json"), {}) or {}
    names = (summary.get("names") or {}).get("cities") or {}
    rows = []
    for group, prefix in (("cradles", "C"), ("secondary_centres", "s"), ("towns", "t")):
        for index, item in enumerate(summary.get(group) or [], 1):
            if not isinstance(item, Mapping) or item.get("lat") is None or item.get("lon") is None:
                continue
            name = names.get(f"{prefix}{index}") or item.get("name")
            if name:
                rows.append({"category": "settlements", "name": str(name),
                             "lat": float(item["lat"]), "lon": float(item["lon"])})
    return rows


def _densify(line: Sequence[Sequence[float]], step_km: float, radius_km: float) -> tuple:
    """A road as points about ``step_km`` apart (lat, lon), with the distance
    along it to each."""
    lonlat = np.asarray(line, float)
    if lonlat.ndim != 2 or lonlat.shape[0] < 2:
        return np.zeros(0), np.zeros(0), np.zeros(0)
    xyz = _unit(lonlat[:, 1], lonlat[:, 0])
    legs = radius_km * np.arccos(np.clip(np.sum(xyz[1:] * xyz[:-1], axis=1), -1.0, 1.0))
    lats, lons, kms = [lonlat[:1, 1]], [lonlat[:1, 0]], [np.zeros(1)]
    done = 0.0
    for index, leg in enumerate(legs):
        count = max(1, int(math.ceil(leg / step_km)))
        t = np.arange(1, count + 1) / count
        # Short legs between neighbouring cells: a straight blend is exact enough.
        a, b = xyz[index], xyz[index + 1]
        points = a[None, :] * (1.0 - t[:, None]) + b[None, :] * t[:, None]
        points /= np.linalg.norm(points, axis=1, keepdims=True)
        lats.append(np.degrees(np.arcsin(np.clip(points[:, 2], -1.0, 1.0))))
        lons.append(np.degrees(np.arctan2(points[:, 1], points[:, 0])))
        kms.append(done + t * leg)
        done += leg
    return np.concatenate(lats), np.concatenate(lons), np.concatenate(kms)


def _site(kind: str, key: str, lat: float, lon: float, name: str, summary: str,
          **extra: Any) -> Dict[str, Any]:
    label, icon, category = KINDS[kind]
    return {"id": f"site_{kind}_{key}", "kind": kind, "kind_label": label, "icon": icon,
            "category": category, "name": name, "lat": round(float(lat), 5),
            "lon": round(float(lon), 5), "summary": summary, **extra}


def _road_sites(routes: Iterable[Mapping[str, Any]], fields: Mapping[str, np.ndarray],
                shape: tuple, radius_km: float, towns: _Towns) -> List[Dict[str, Any]]:
    from .terrain_profile import cell_of

    cell_km = math.pi * radius_km / shape[0]
    step = max(cell_km / 3.0, 1.0)
    river = fields.get("is_river")
    land = fields["land"].astype(bool)
    realm = fields.get("realm")
    width = fields.get("channel_width_m")
    depth = fields.get("channel_depth_m")
    crossings: Dict[tuple, Dict[str, Any]] = {}
    borders: Dict[tuple, Dict[str, Any]] = {}
    stops: List[tuple] = []
    for route in routes:
        if route.get("category") != "roads":
            continue
        for segment in route.get("segments") or []:
            lat, lon, km = _densify(segment, step, radius_km)
            if lat.size < 2:
                continue
            rows, cols = cell_of(shape, lat, lon)
            on_land = land[rows, cols]
            if river is not None:
                wet = river[rows, cols].astype(bool) & on_land
                entering = np.flatnonzero(wet & ~np.concatenate([[False], wet[:-1]]))
                for index in entering:
                    cell = (int(rows[index]), int(cols[index]))
                    if width is not None and not float(width[cell]) > 0.0:
                        continue  # No saved channel here to cross.
                    crossings.setdefault(cell, {"lat": lat[index], "lon": lon[index],
                                                "road": route.get("name") or ""})
            if realm is not None:
                owner = realm[rows, cols].astype(int)
                change = np.flatnonzero((owner[1:] != owner[:-1]) & (owner[1:] > 0) & (owner[:-1] > 0)
                                        & on_land[1:] & on_land[:-1]) + 1
                for index in change:
                    cell = (int(rows[index]), int(cols[index]))
                    borders.setdefault(cell, {"lat": lat[index], "lon": lon[index],
                                              "road": route.get("name") or ""})
            # A stop each day along the road, where no town is within half a day.
            _nearest, away = towns.nearest(lat, lon)
            next_stop = DAY_KM
            for index in range(km.size):
                if km[index] < next_stop:
                    continue
                if away[index] > DAY_KM / 2.0 and on_land[index]:
                    stops.append((float(lat[index]), float(lon[index]), float(away[index]),
                                  route.get("name") or ""))
                    next_stop = km[index] + DAY_KM
                else:
                    next_stop = km[index] + DAY_KM / 4.0

    sites: List[Dict[str, Any]] = []
    if crossings:
        cells = list(crossings)
        lat = np.array([crossings[cell]["lat"] for cell in cells])
        lon = np.array([crossings[cell]["lon"] for cell in cells])
        nearest, _away = towns.nearest(lat, lon)
        for index, cell in enumerate(cells):
            wide = float(width[cell]) if width is not None else 0.0
            deep = float(depth[cell]) if depth is not None else 0.0
            kind = ("ferry" if wide >= FERRY_WIDTH_M
                    else "ford" if wide < FORD_WIDTH_M and deep <= FORD_DEPTH_M else "bridge")
            town = towns.name(int(nearest[index]))
            summary = (f"Where {crossings[cell]['road'] or 'the road'} meets a river about "
                       f"{wide:,.0f} m wide and {deep:,.1f} m deep at bankfull.")
            sites.append(_site(kind, f"{cell[0]}_{cell[1]}", lat[index], lon[index],
                               NAMES[kind].format(town=town) if town else KINDS[kind][0],
                               summary, width_m=round(wide, 1), depth_m=round(deep, 2)))
    if borders:
        cells = list(borders)
        lat = np.array([borders[cell]["lat"] for cell in cells])
        lon = np.array([borders[cell]["lon"] for cell in cells])
        nearest, _away = towns.nearest(lat, lon)
        for index, cell in enumerate(cells):
            town = towns.name(int(nearest[index]))
            sites.append(_site("watchtower", f"{cell[0]}_{cell[1]}", lat[index], lon[index],
                               NAMES["watchtower"].format(town=town) if town else "Watchtower",
                               f"Where {borders[cell]['road'] or 'the road'} crosses from one realm into the next."))
    # Two roads sharing a stretch share their stops: one a cell.
    seen = set()
    stops.sort(key=lambda row: -row[2])
    for lat_s, lon_s, away, road in stops:
        rows, cols = cell_of(shape, np.array([lat_s]), np.array([lon_s]))
        cell = (int(rows[0]), int(cols[0]))
        if cell in seen:
            continue
        seen.add(cell)
        nearest, _away = towns.nearest(np.array([lat_s]), np.array([lon_s]))
        # Named for a town within two days; deeper in the wild, for its road.
        town = towns.name(int(nearest[0])) if away <= 2.0 * DAY_KM else ""
        name = (NAMES["waystation"].format(town=town) if town
                else f"Waystation on the {road}" if road else "Waystation")
        sites.append(_site("waystation", f"{cell[0]}_{cell[1]}", lat_s, lon_s, name,
                           f"A day's travel along {road or 'the road'}, {away:,.0f} km from the nearest town."))
    return sites


def _lighthouses(features: Iterable[Mapping[str, Any]], fields: Mapping[str, np.ndarray],
                 shape: tuple) -> List[Dict[str, Any]]:
    from .terrain_profile import cell_of

    land = fields["land"].astype(bool)
    height, width = shape
    sites = []
    for row in features:
        if row.get("category") != "ports":
            continue
        rows, cols = cell_of(shape, np.array([row["lat"]]), np.array([row["lon"]]))
        r0, c0 = int(rows[0]), int(cols[0])
        best = None
        # The land cell within two cells of the port with the most sea round it.
        for r in range(max(0, r0 - 2), min(height, r0 + 3)):
            for dc in range(-2, 3):
                c = (c0 + dc) % width
                if not land[r, c]:
                    continue
                window = land[max(0, r - 2):r + 3, [(c + k) % width for k in range(-2, 3)]]
                sea = int(window.size - window.sum())
                if sea and (best is None or sea > best[0]):
                    best = (sea, r, c)
        if best is None:
            continue
        _sea, r, c = best
        lat = 90.0 - (r + 0.5) * 180.0 / height
        lon = -180.0 + (c + 0.5) * 360.0 / width
        sites.append(_site("lighthouse", f"{r}_{c}", lat, lon, f"{row['name']} Light",
                           f"The most exposed shore beside the port of {row['name']}."))
    return sites


def _pass_towers(features: Iterable[Mapping[str, Any]]) -> List[Dict[str, Any]]:
    return [_site("watchtower", f"pass_{row['id']}", row["lat"], row["lon"], f"{row['name']} Watch",
                  f"Keeps the pass of {row['name']}.")
            for row in features if row.get("category") == "passes" and row.get("name")]


def _mines(world_dir: str) -> List[Dict[str, Any]]:
    try:
        from .deposits import select, world_deposits
        # Read, never cached beside the world from here (as world/goods.py
        # reads them): the lore overlay is drawn by rebuilds, continents and
        # undo, and a world's files should not depend on who asked first.
        rows = select(world_deposits(world_dir, write_cache=False), status="worked")
    except (OSError, ValueError, KeyError, TypeError):
        return []
    return [_site("mine", str(row["id"]), row["lat"], row["lon"],
                  str(row.get("name") or row.get("label") or "Mine"),
                  f"{row.get('mineral_name') or 'Ore'} worked here: {row.get('reason') or ''}".strip(),
                  mineral=row.get("mineral"),
                  # Hidden from the players by its author (world/deposit_edits.py).
                  **({"secret": True} if row.get("secret") else {}))
            for row in rows if row.get("lat") is not None and row.get("lon") is not None]


def _battlefields(world_dir: str) -> List[Dict[str, Any]]:
    from .manifest import read_json

    sites = []
    # Every battle of every campaign's log, for the game master. Each says
    # its campaign and whether that campaign has shown it to its players
    # (``players``): player mode and every player export keep the rest
    # secret (world/player_handout.py ``visible``).
    raw = read_json(os.path.join(world_dir, "campaigns.json"), {}) or {}
    for campaign in raw.get("campaigns") or [] if isinstance(raw, Mapping) else []:
        if not isinstance(campaign, Mapping):
            continue
        for battle in campaign.get("battles") or []:
            if not isinstance(battle, Mapping):
                continue
            place = battle.get("place") if isinstance(battle.get("place"), Mapping) else {}
            try:
                lat, lon = float(place["lat"]), float(place["lon"])
            except (KeyError, TypeError, ValueError):
                continue
            shown = bool(battle.get("player_visible"))
            summary = str(battle.get("player_summary") or "A battle of the campaign.")
            if not shown:
                summary = "Not shown to players. " + summary
            sites.append(_site("battlefield", str(battle.get("id") or len(sites)), lat, lon,
                               str(battle.get("title") or "Battlefield"), summary,
                               players=shown, campaign_id=str(campaign.get("id") or "")))
    # The Chronicle's wars that happened at a place.
    history = read_json(os.path.join(world_dir, "historical_map.json"), {}) or {}
    try:
        from .historical_maps import _lines
        lines, _skipped = _lines(history if isinstance(history, Mapping) else {})
    except (KeyError, TypeError, ValueError):
        lines = []
    # The canon line is first; a branch's wars are its own what-if.
    from .history_years import reader_eras
    for era in reader_eras(world_dir, lines[0]["eras"] if lines else []):
        for event in era.get("events") or []:
            geometry = event.get("geometry") or {}
            if event.get("type") != "war" or str(geometry.get("type") or "").lower() != "point":
                continue
            try:
                lon, lat = (float(value) for value in geometry["coordinates"][:2])
            except (KeyError, TypeError, ValueError):
                continue
            # The world's own history: anyone at the table may know it.
            sites.append(_site("battlefield", f"event_{event.get('id')}", lat, lon,
                               str(event.get("title") or "Battlefield"),
                               str(event.get("description") or "A war of the Chronicle."),
                               players=True))
    return sites


def _bare(name: str) -> str:
    """A name without its article, to say "The Tholrond Caves Hoard" once."""
    return name[4:] if name.lower().startswith("the ") else name


def _within(name: str) -> str:
    """A name inside a sentence: "deep in the Awakohatu Lava Tube", its
    article not capitalised mid-sentence."""
    return "the " + name[4:] if name.startswith("The ") else name


def _sea_hazards(world_dir: str, shape: tuple) -> Dict[str, np.ndarray]:
    """Where a ship comes to grief, each as a mask of sea cells: reefs, shoal
    water, narrow straits, and storm-prone sea or gales (the weather year's
    warm-sea storm belt, world/weather_year.py storm_index, read off the
    warmest month's temperature)."""
    from .weather_year import (STORM_FADE_LATITUDE_DEG, STORM_FULL_LATITUDE_DEG, STORM_MAX_LATITUDE_DEG,
                               STORM_MIN_LATITUDE_DEG, STORM_SEA_TEMPERATURE_C, STORM_SEA_TEMPERATURE_FULL_C,
                               storm_warmth_shift_c)
    wanted = ("elevation", "land", "reef_density", "temp_warmest", "wind_u", "wind_v")
    with np.load(os.path.join(world_dir, "world_data.npz"), allow_pickle=False) as data:
        fields = {name: np.asarray(data[name]) for name in wanted if name in data.files}
    fields = {name: value for name, value in fields.items() if value.shape == shape}
    if "elevation" not in fields:
        return {}
    land = fields["land"].astype(bool) if "land" in fields else fields["elevation"] > 0.0
    sea = ~land
    north, south = np.roll(land, 1, axis=0), np.roll(land, -1, axis=0)
    north[0], south[-1] = False, False
    east, west = np.roll(land, -1, axis=1), np.roll(land, 1, axis=1)
    out = {"strait": sea & ((north & south) | (east & west)),
           "shoal": sea & (fields["elevation"] > -SHOAL_DEPTH_M)}
    if "reef_density" in fields:
        out["reef"] = sea & (fields["reef_density"] > REEF_DENSITY)
    stormy = np.zeros(shape, dtype=bool)
    if "temp_warmest" in fields:
        latitude = np.abs(90.0 - (np.arange(shape[0]) + 0.5) * 180.0 / shape[0])[:, None]
        # Sea warm for its own climate, as the weather year reads it.
        shift = storm_warmth_shift_c(world_dir)
        warmth = np.clip((fields["temp_warmest"] - shift - STORM_SEA_TEMPERATURE_C)
                         / (STORM_SEA_TEMPERATURE_FULL_C - STORM_SEA_TEMPERATURE_C), 0.0, 1.0)
        spin = np.clip((latitude - STORM_MIN_LATITUDE_DEG) / (STORM_FULL_LATITUDE_DEG - STORM_MIN_LATITUDE_DEG), 0.0, 1.0)
        reach = np.clip((STORM_MAX_LATITUDE_DEG - latitude) / (STORM_MAX_LATITUDE_DEG - STORM_FADE_LATITUDE_DEG), 0.0, 1.0)
        stormy |= warmth * spin * reach >= 0.5
    if "wind_u" in fields and "wind_v" in fields:
        stormy |= np.hypot(fields["wind_u"], fields["wind_v"]) >= GALE_WIND_MS
    out["storm"] = sea & stormy
    return out


def _wrecks(world_dir: str, routes: Iterable[Mapping[str, Any]], features: Iterable[Mapping[str, Any]],
            shape: tuple, radius_km: float, towns: _Towns) -> List[Dict[str, Any]]:
    """A wreck where each run of a sea lane crosses a hazard, the worst
    hazard first (a reef, then a strait, shoals, a storm belt), a wreck's
    spacing apart along the lane."""
    from .terrain_profile import cell_of

    lanes = [route for route in routes if route.get("category") == "sea_lanes"]
    if not lanes:
        return []
    hazards = _sea_hazards(world_dir, shape)
    if not hazards:
        return []
    ports = _Towns([row for row in features if row.get("category") == "ports"], radius_km)
    if not ports.names:
        ports = towns
    order = [kind for kind in ("reef", "strait", "shoal", "storm") if kind in hazards]
    step = max(math.pi * radius_km / shape[0] / 2.0, 1.0)
    sites: List[Dict[str, Any]] = []
    placed: List[np.ndarray] = []
    named: Dict[str, int] = {}
    spacing = math.cos(WRECK_SPACING_KM / radius_km)
    for route in lanes:
        for segment in route.get("segments") or []:
            lat, lon, km = _densify(segment, step, radius_km)
            if lat.size < 2:
                continue
            rows, cols = cell_of(shape, lat, lon)
            cause = np.full(lat.size, "", dtype=object)
            for kind in reversed(order):
                cause[hazards[kind][rows, cols]] = kind
            last_km = -math.inf
            index = 0
            while index < lat.size:
                if not cause[index]:
                    index += 1
                    continue
                end = index
                while end + 1 < lat.size and cause[end + 1]:
                    end += 1
                run = range(index, end + 1)
                # The run's worst hazard, at its middle.
                worst = min((order.index(cause[i]) for i in run))
                picks = [i for i in run if order.index(cause[i]) == worst]
                at = picks[len(picks) // 2]
                cell = (int(rows[at]), int(cols[at]))
                here = _unit(np.array([lat[at]]), np.array([lon[at]]))[0]
                apart = not placed or float(np.max(np.asarray(placed) @ here)) < spacing
                if km[at] - last_km >= WRECK_SPACING_KM and apart:
                    placed.append(here)
                    last_km = km[at]
                    nearest, _away = ports.nearest(np.array([lat[at]]), np.array([lon[at]]))
                    port = _bare(ports.name(int(nearest[0])))
                    kind = order[worst]
                    count = named.get(port, 0)
                    named[port] = count + 1
                    name = (f"The {ORDINALS[count]}{port} Wreck" if count < len(ORDINALS)
                            else f"The {port} Wreck {count + 1}") if port else "Wreck"
                    sites.append(_site("wreck", f"{cell[0]}_{cell[1]}", lat[at], lon[at], name,
                                       WRECK_HOOKS[kind].format(port=port or "the coast"), cause=kind))
                index = end + 1
    return sites


def _hoards(world_dir: str, features: Sequence[Mapping[str, Any]]) -> List[Dict[str, Any]]:
    """Hoards at the lairs of the bestiary's dangerous creatures, in one
    named cave in three, and where the Chronicle ended a town."""
    import zlib
    from .manifest import read_json

    sites: List[Dict[str, Any]] = []
    by_name = {str(row.get("name")): row for row in features if row.get("name")}
    from .bestiary import read as bestiary
    if any(row.get("danger", 0) >= HOARD_DANGER for row in bestiary(world_dir)["creatures"]):
        from .bestiary import describe
        for creature in describe(world_dir)["creatures"]:
            if creature.get("danger", 0) < HOARD_DANGER:
                continue
            for lair in creature.get("lairs") or []:
                place = by_name.get(lair)
                if place is not None:
                    lat, lon = float(place["lat"]), float(place["lon"])
                else:
                    try:
                        lat, lon = (float(part.strip().rstrip("°")) for part in str(lair).split(","))
                    except ValueError:
                        continue
                sites.append(_site("hoard", f"lair_{creature['id']}_{len(sites)}", lat, lon,
                                   f"The {_bare(creature['name'])}'s Hoard",
                                   f"Where the {_bare(creature['name'])} makes its lair"
                                   + (f" at {lair}" if place is not None else "")
                                   + ": coin, bones and whatever it took from travellers on the road."))
    for row in features:
        if row.get("category") != "caves" or not row.get("name"):
            continue
        # One cave in three, the same three each time.
        if zlib.crc32(str(row.get("id") or row["name"]).encode("utf-8")) % 3:
            continue
        sites.append(_site("hoard", f"cave_{row.get('id') or row['name']}", row["lat"], row["lon"],
                           f"The {_bare(row['name'])} Hoard",
                           f"Deep in {_within(row['name'])}: a cache buried by someone who never came back for it."))
    history = read_json(os.path.join(world_dir, "historical_map.json"), {}) or {}
    try:
        from .historical_maps import _lines
        lines, _skipped = _lines(history if isinstance(history, Mapping) else {})
    except (KeyError, TypeError, ValueError):
        lines = []
    # The canon line's events that end a town: by its state change, or by
    # the places it names as ended (world/historical_maps.py).
    from .history_years import reader_eras
    for era in reader_eras(world_dir, lines[0]["eras"] if lines else []):
        for event in era.get("events") or []:
            geometry = event.get("geometry") or {}
            ended = [(str(change.get("target_id") or "").split(":")[-1], change.get("name"))
                     for change in event.get("state_changes") or [] if change.get("action") == "end"]
            ended += [("", name) for name in event.get("ends") or []]
            for target, name in ended:
                place = next((row for row in features if target and str(row.get("id")) == target), None) \
                    or by_name.get(str(name or ""))
                try:
                    lon, lat = ((float(place["lon"]), float(place["lat"])) if place is not None
                                else (float(value) for value in geometry["coordinates"][:2]))
                except (KeyError, TypeError, ValueError):
                    continue
                town = (place or {}).get("name") or name or event.get("title") or "the town"
                sites.append(_site("hoard", f"ended_{event.get('id')}_{target or town}", lat, lon,
                                   f"The Lost Hoard of {town}",
                                   f"When {town} fell ({event.get('title') or 'in the Chronicle'}), its "
                                   "treasury was hidden and never recovered."))
    return sites


#: The road sites of the last few overlays, by the saved cells, the roads and
#: the towns they were found from: every lore-map read walked every road
#: again (a third of the overlay's time at Quick) for the same answer.
_ROAD_SITES: "OrderedDict[tuple, List[Dict[str, Any]]]" = OrderedDict()
_ROAD_SITES_LOCK = threading.Lock()


def _kept_road_sites(world_dir: str, routes: Sequence[Mapping[str, Any]], saved: Mapping[str, Any],
                     towns: _Towns) -> List[Dict[str, Any]]:
    from .terrain_profile import _stamp
    roads = hashlib.blake2b(digest_size=20)
    for route in routes:
        if route.get("category") == "roads":
            roads.update(repr(route.get("segments") or []).encode())
            roads.update(b"\0")
    key = (_stamp(world_dir), tuple(saved["shape"]), float(saved["radius_km"]), roads.hexdigest(),
           tuple(towns.names), towns.xyz.tobytes())
    with _ROAD_SITES_LOCK:
        kept = _ROAD_SITES.get(key)
        if kept is not None:
            _ROAD_SITES.move_to_end(key)
            return copy.deepcopy(kept)
    sites = _road_sites(routes, saved["fields"], saved["shape"], saved["radius_km"], towns)
    with _ROAD_SITES_LOCK:
        _ROAD_SITES[key] = copy.deepcopy(sites)
        while len(_ROAD_SITES) > 4:
            _ROAD_SITES.popitem(last=False)
    return sites


def route_sites(world_dir: str, features: Sequence[Mapping[str, Any]],
                routes: Sequence[Mapping[str, Any]]) -> List[Dict[str, Any]]:
    """Every proposed site, at most ``LIMITS`` of each kind."""
    from .terrain_profile import saved_fields

    try:
        saved = saved_fields(world_dir)
    except (OSError, ValueError):
        return []
    towns = _Towns(list(features) + _summary_towns(world_dir), saved["radius_km"])
    sites = _kept_road_sites(world_dir, routes, saved, towns)
    sites += _lighthouses(features, saved["fields"], saved["shape"])
    sites += _pass_towers(features)
    sites += _mines(world_dir)
    sites += _battlefields(world_dir)
    try:
        sites += _wrecks(world_dir, routes, features, saved["shape"], saved["radius_km"], towns)
    except (OSError, KeyError, ValueError):
        pass
    try:
        sites += _hoards(world_dir, features)
    except (OSError, KeyError, TypeError, ValueError):
        pass
    kept: List[Dict[str, Any]] = []
    counts: Dict[str, int] = {}
    seen = set()
    for site in sites:
        if site["id"] in seen or counts.get(site["kind"], 0) >= LIMITS[site["kind"]]:
            continue
        seen.add(site["id"])
        counts[site["kind"]] = counts.get(site["kind"], 0) + 1
        kept.append(site)
    return kept
