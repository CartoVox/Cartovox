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

Each is named for the nearest town, whose name is already in its people's
tongue: "Kelmar Ford", "Saltmere Light".
"""

from __future__ import annotations

import math
import os
from typing import Any, Dict, Iterable, List, Mapping, Sequence

import numpy as np

#: A day's travel by cart on a made road, km.
DAY_KM = 40.0
#: The most of each kind one world offers, so a dense network stays legible.
LIMITS = {"waystation": 240, "bridge": 240, "ford": 160, "ferry": 80,
          "lighthouse": 120, "watchtower": 160, "mine": 160, "battlefield": 120}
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
                  mineral=row.get("mineral"))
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
    for era in (lines[0]["eras"] if lines else []):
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


def route_sites(world_dir: str, features: Sequence[Mapping[str, Any]],
                routes: Sequence[Mapping[str, Any]]) -> List[Dict[str, Any]]:
    """Every proposed site, at most ``LIMITS`` of each kind."""
    from .terrain_profile import saved_fields

    try:
        saved = saved_fields(world_dir)
    except (OSError, ValueError):
        return []
    towns = _Towns(list(features) + _summary_towns(world_dir), saved["radius_km"])
    sites = _road_sites(routes, saved["fields"], saved["shape"], saved["radius_km"], towns)
    sites += _lighthouses(features, saved["fields"], saved["shape"])
    sites += _pass_towers(features)
    sites += _mines(world_dir)
    sites += _battlefields(world_dir)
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
