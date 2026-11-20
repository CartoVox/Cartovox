"""A battle map's ground, read from the world place its scene is linked to.

Scene Studio's "From the linked place" starting layout lays a blank sheet out
from the saved world at the scene's linked place (Connect scenes -> World,
region and place): the biome and its tree cover, the slope and how rocky the
ground is, a river or a lake, marsh, dunes, a shore, a cave mouth or a hot
spring, and the houses of a settlement along its road. It reads the world
(world/cell_inspector.py, world/lore_map.py) and changes nothing.

The sheet stands for a few hundred feet, far smaller than a world cell, so
this is a reading of what such a place is like rather than a survey of it:
a river 170 metres wide is drawn as a broad river, not at its true width.
Where a region map built in the world covers the place (a region world's
home region or any other), the finest one's own cell under the place is
read for its biome, tree cover, rock and temperatures.
A season can be chosen: winter brings snow and ice where the place is cold
enough, spring mud, autumn turning leaves. The same scene, place and season
always give the same layout.
"""
from __future__ import annotations

import hashlib
import math
import os
import random
from typing import Any, Dict, List

#: Kinds of linked place read as a settlement, and the houses each tier
#: draws along the road.
SETTLEMENT_CATEGORIES = ("settlements", "capitals", "ports", "markets")
HOUSES = {"hamlet": 3, "village": 5, "town": 7, "city": 9}

GROUND = {
    "forest": "#6f8456", "woodland": "#879166", "grass": "#a3a26c", "dry": "#c3ad7c",
    "sand": "#d8c38f", "marsh": "#7a8a66", "tundra": "#b4b5a1", "ice": "#e3e7ea",
    "rock": "#9a9282", "ash": "#6e6862", "sea": "#5f8ea3",
}
INK = "#493d30"
WATER = "#6f98a8"
TRACK = "#ae9c77"
ICE = "#cfdde3"
SNOW = "#eef1f2"
MUD = "#7b6648"
#: The seasons a battle map can be laid out in; None reads the place as the
#: year runs (snow drifts only where the cold season is hard).
SEASONS = ("spring", "summer", "autumn", "winter")


def _family(biome: str) -> str:
    name = biome.lower()
    for words, family in [(("ice", "glacier"), "ice"), (("tundra", "alpine", "polar"), "tundra"),
                          (("desert", "dune", "erg"), "sand"), (("marsh", "bog", "fen", "swamp", "mangrove", "wetland"), "marsh"),
                          (("rainforest", "rain forest", "boreal", "taiga", "conifer", "forest"), "forest"),
                          (("woodland", "shrub", "scrub", "maquis", "chaparral"), "woodland"),
                          (("steppe", "semi-arid", "xeric", "dry"), "dry"),
                          (("savanna", "grass", "prairie", "meadow"), "grass")]:
        if any(word in name for word in words):
            return family
    return "grass"


#: Each kind of tree's crown seen from above (world/map_objects.py
#: BATTLE_SYMBOLS), as a battle map draws it.
CROWNS = {"tree": "pine_canopy", "broadleaf_tree": "tree_canopy", "palm_tree": "palm_canopy", "dead_tree": "dead_canopy"}


def _tree_kind(biome: str, family: str) -> str:
    name = biome.lower()
    if any(word in name for word in ("boreal", "taiga", "conifer", "montane", "alpine")):
        return "tree"
    if "tropical" in name or "savanna" in name or "mangrove" in name:
        return "palm_tree"
    if family in ("sand", "tundra", "dry"):
        return "dead_tree"
    return "broadleaf_tree"


def summary(cell: Dict[str, Any], feature: Dict[str, Any]) -> Dict[str, Any]:
    """What the layout reads from a cell inspection and the linked place."""
    surface = cell.get("surface") or {}
    ecology = cell.get("ecology") or {}
    hydrology = cell.get("hydrology") or {}
    geology = cell.get("surface_geology") or {}
    climate = cell.get("climate") or {}
    settled = (cell.get("civilization") or {}).get("settlement")
    biome = ecology.get("biome") or ""
    return {
        "place": feature.get("name") or "",
        "realm_id": (cell.get("civilization") or {}).get("realm_id"),
        "category": feature.get("category") or "",
        "water": surface.get("kind") == "water",
        "biome": biome,
        "family": _family(biome) if biome else "grass",
        "canopy": float(ecology.get("canopy_fraction") or 0.0),
        "slope": float(surface.get("terrain_slope_m_m") or 0.0),
        "rockiness": float(geology.get("rockiness") or 0.0),
        "rock": geology.get("rock") or "",
        "river": bool(hydrology.get("river")),
        "river_width_m": float(hydrology.get("bankfull_width_m") or 0.0),
        "lake": bool(hydrology.get("lake")),
        "wetland": bool(ecology.get("wetland")),
        "dunes": bool(ecology.get("dunes")),
        "coldest_c": climate.get("temperature_coldest_c"),
        "warmest_c": climate.get("temperature_warmest_c"),
        "rain_mm": climate.get("precipitation_annual_mm"),
        "fine_cell_km": None,
        "settlement": (settled or {}).get("tier", "").lower() if settled else (
            "village" if feature.get("category") in SETTLEMENT_CATEGORIES else ""),
    }


class _Sheet:
    """Objects on a 0-100 sheet, kept clear of the open ground in the middle
    and of the bands the river and the road take."""

    def __init__(self, seed: str):
        self.rng = random.Random(int(hashlib.sha256(seed.encode()).hexdigest()[:12], 16))
        self.objects: List[Dict[str, Any]] = []
        self.bands: List[tuple] = []

    def add(self, kind: str, x: float, y: float, size: float, **other: Any) -> None:
        self.objects.append({"kind": kind, "x": round(x, 2), "y": round(y, 2), "size": round(size, 2), **other})

    def free(self, x: float, y: float, clearing: float = 14) -> bool:
        if math.hypot(x - 50, y - 50) < clearing:
            return False
        return not any(axis == "y" and abs(y - at) < half or axis == "x" and abs(x - at) < half
                       for axis, at, half in self.bands)

    def scatter(self, count: int, kind: str, sizes: tuple, **other: Any) -> int:
        placed = 0
        for _ in range(count * 6):
            if placed >= count:
                break
            x, y, size = self.rng.uniform(4, 96), self.rng.uniform(4, 96), self.rng.uniform(*sizes)
            # Keep clear of what already stands: trees may touch, not stack.
            if not self.free(x, y) or any(math.hypot(x - o["x"], y - o["y"]) < (size + o["size"]) * .5
                                          for o in self.objects if o["size"] < 30):
                continue
            self.add(kind, x, y, size, **other)
            placed += 1
        return placed

    def wiggle(self, steps: int = 7, amount: float = .12) -> List[List[float]]:
        return [[round(-1 + 2 * i / (steps - 1), 3), round(self.rng.uniform(-amount, amount), 3)]
                for i in range(steps)]


def _mix(colour: str, other: str, share: float) -> str:
    a = [int(colour[i:i + 2], 16) for i in (1, 3, 5)]
    b = [int(other[i:i + 2], 16) for i in (1, 3, 5)]
    return "#" + "".join(f"{round(x + (y - x) * share):02x}" for x, y in zip(a, b))


def layout(ground: Dict[str, Any], seed: str, season: Any = None) -> Dict[str, Any]:
    """The sheet's ground colour, its objects and the sentences that say why."""
    if season is not None and season not in SEASONS:
        raise ValueError("Choose spring, summer, autumn or winter")
    sheet = _Sheet(seed if season is None else f"{seed}:{season}")
    coldest, warmest = ground.get("coldest_c"), ground.get("warmest_c")
    # Snow lies in a winter whose coldest month freezes; rivers freeze over
    # where it is well below.
    snowy = season == "winter" and (ground["family"] in ("ice", "tundra") or (coldest is not None and coldest <= 0))
    frozen = snowy and coldest is not None and coldest <= -5
    said: List[Dict[str, Any]] = []

    def say(key: str, **values: Any) -> None:
        # Sentences go out as interface messages, said in the reader's language.
        said.append({"key": key, "values": values})

    shore_place = ground["category"] in ("coastal_landforms", "ports")
    family = "sea" if ground["water"] and not shore_place else "sand" if ground["water"] else ground["family"]
    if ground["category"] in ("volcanoes", "active_volcanoes"):
        family = "ash"
    background = GROUND[family]
    if snowy and family != "sea":
        background = _mix(background, SNOW, .7)
    elif season == "summer" and family in ("grass", "dry") and warmest is not None and warmest >= 24:
        background = _mix(background, GROUND["dry"], .5)
    if ground["biome"]:
        say("{biome}, about {percent}% tree cover", biome=ground["biome"], percent=round(ground["canopy"] * 100))
    if ground.get("fine_cell_km"):
        say("read from the region map's {size} km cells", size=round(ground["fine_cell_km"], 2))
    if ground["water"] and not shore_place:
        say("Open water: nothing to stand on but a ship's deck")
        return {"background": background, "objects": sheet.objects, "reading": said}

    # A road where people live or pass, straight down the sheet; the river
    # crosses it at a bridge, or wild ground at a ford.
    road = ground["settlement"] or ground["category"] in ("passes", "markets")
    road_x = sheet.rng.uniform(40, 60) if road else None
    bridge = None
    if ground["river"]:
        width = ground["river_width_m"]
        stroke = 8 if width < 20 else 16 if width < 80 else 28
        if season == "spring" and not frozen:
            stroke = round(stroke * 1.3)  # the thaw's high water
        y = sheet.rng.uniform(38, 62)
        sheet.bands.append(("y", y, stroke / 4 + 4))
        sheet.add("path", 50, y, 100, points=sheet.wiggle(7, .04), width=stroke, stroke=ICE if frozen else WATER,
                  fill="none", name="Frozen river" if frozen else "River", cap="round")
        if frozen:
            say("the river frozen over")
        if width:
            say("a river about {width} m wide", width=round(width))
        else:
            say("a stream")
        if road_x is not None:
            # Long enough to span the river's stroke (pixels on a 1,024 sheet).
            bridge = (road_x, y, round(stroke / 1024 * 100 * 2.4, 2))
        else:
            crossing_x = sheet.rng.uniform(30, 70)
            for offset in (-1.5, 0, 1.5):
                sheet.add("ellipse", crossing_x + sheet.rng.uniform(-.6, .6), y + offset * stroke / 10, 1.6,
                          fill="#9b958a", stroke=INK, width=1, name="Ford stone", shadow=.3)
    if ground["lake"] or shore_place:
        shore = "lake" if ground["lake"] else "sea"
        # A full-width strip along the top: the beach under the water's edge.
        sheet.bands.append(("y", 12, 14))
        sheet.add("rectangle", 50, 12, 25, aspect=4, fill=GROUND["sand"], stroke=GROUND["sand"], width=1,
                  name="Beach", opacity=.9)
        sheet.add("rectangle", 50, 4, 25, aspect=4, fill=WATER if shore == "lake" else GROUND["sea"],
                  stroke=WATER, width=1, name="Lake shore" if shore == "lake" else "Shore")
        say("a lake shore" if shore == "lake" else "the sea shore")

    if road_x is not None:
        sheet.bands.append(("x", road_x, 6))
        sheet.add("path", road_x, 50, 100, points=[[-1, 0], [1, 0]], angle=90, width=14, stroke=TRACK,
                  fill="none", name="Road", cap="butt")
        if bridge:
            sheet.add("rectangle", bridge[0], bridge[1], max(2.5, bridge[2]), aspect=.7, fill="#8a6e4e",
                      stroke=INK, width=2, name="Bridge", height=2)
        houses = HOUSES.get(ground["settlement"], 4 if ground["settlement"] else 0)
        for index in range(houses):
            side = -1 if index % 2 else 1
            y = 14 + index * (72 / max(1, houses - 1)) if houses > 1 else 30
            hx = road_x + side * sheet.rng.uniform(9, 13)
            if sheet.free(hx, y, clearing=10):
                sheet.add("house_roof", hx, y, sheet.rng.uniform(6, 8), fill="#a7613f", stroke=INK, shadow=.4,
                          angle=round(sheet.rng.uniform(-8, 8), 1), height=6)
        if houses:
            say("houses along the road")
        else:
            say("a track across the ground")

    # The ground cover, from the biome and its canopy.
    if ground["family"] == "marsh" or ground["wetland"]:
        sheet.scatter(10, "marsh_reeds", (4, 6), fill="none", stroke="#5f6b3e", width=1.5, name="Reeds")
        sheet.scatter(4, "ellipse", (5, 9), fill=WATER, stroke=WATER, width=1, aspect=1.6, name="Pool", opacity=.85)
        say("standing water and reeds")
    if ground["family"] == "sand" or ground["dunes"]:
        sheet.scatter(6, "hill", (10, 16), fill="#e2cf9c", stroke="#b39a63", width=1, name="Dune", opacity=.9)
        say("drifting dunes")
    trees = int(round(min(1.0, ground["canopy"]) * 42))
    if ground["family"] == "forest":
        trees = max(trees, 18)
    if trees:
        kind = _tree_kind(ground["biome"], ground["family"])
        colour = "#5c7444" if kind == "tree" else "#809764" if kind == "broadleaf_tree" else "#8c8f62"
        name = {"tree": "Pine", "broadleaf_tree": "Tree", "palm_tree": "Palm", "dead_tree": "Dead tree"}[kind]
        if kind == "broadleaf_tree" and season == "autumn":
            colour = "#b5763a"
        elif kind == "broadleaf_tree" and snowy:
            kind, colour, name = "dead_tree", "#7d6f5c", "Bare tree"
        elif kind == "tree" and snowy:
            colour = _mix(colour, SNOW, .35)
        # A battle map is seen from straight above: crowns, not side views.
        placed = sheet.scatter(trees, CROWNS[kind], (6, 11), fill=colour, stroke=INK, shadow=.35, name=name, height=12)
        say("{count} trees", count=placed)
        if season == "autumn" and kind == "broadleaf_tree":
            say("autumn leaves")

    # Rock and slope: boulders on rocky ground, a ridge line where it is steep.
    boulders = int(round(ground["rockiness"] * 10 + min(1.0, ground["slope"] / .05) * 6))
    if ground["category"] in ("volcanoes", "active_volcanoes", "caves", "passes"):
        boulders += 6
    if boulders:
        sheet.scatter(boulders, "ellipse", (1.6, 4.5), fill="#8f8a80", stroke=INK, width=1, shadow=.45,
                      aspect=1.3, name="Boulder", height=3)
        if ground["rock"]:
            say("{rock} boulders", rock=ground["rock"].lower())
        else:
            say("boulders")
    if ground["slope"] > .03:
        side = sheet.rng.choice((12, 88))
        sheet.add("path", side, 50, 100, points=sheet.wiggle(6, .05), angle=90, width=5, stroke=INK,
                  fill="none", name="Ridge edge", dash="dashed")
        say("steep ground with a ridge edge")

    # The place's own landmark.
    if ground["category"] == "caves":
        sheet.add("ellipse", 50, 10, 12, aspect=1.6, fill="#2e2a26", stroke=INK, width=3, name="Cave mouth", shadow=.6)
        say("a cave mouth")
    elif ground["category"] == "hot_springs":
        sheet.add("ellipse", 70, 30, 10, aspect=1.4, fill="#8fc2c0", stroke="#d9e2dc", width=3, name="Hot spring")
        say("a steaming hot spring")
    elif ground["category"] in ("volcanoes", "active_volcanoes"):
        sheet.add("path", 50, 50, 100, points=sheet.wiggle(5, .25), angle=35, width=10, stroke="#b4512f",
                  fill="none", name="Old lava flow")
        say("an old lava flow")
    if snowy:
        sheet.scatter(12, "ellipse", (6, 12), fill="#f2f4f5", stroke="#d6dde2", width=1, aspect=1.8,
                      name="Snow drift", opacity=.85)
        say("winter snow on the ground")
    elif season == "winter":
        say("a mild winter: no snow lies here")
    elif season is None and (ground["family"] in ("ice", "tundra") or (coldest is not None and coldest <= -10)):
        sheet.scatter(6, "ellipse", (6, 12), fill="#f2f4f5", stroke="#d6dde2", width=1, aspect=1.8,
                      name="Snow drift", opacity=.85)
        say("snow drifts in the cold season")
    if season == "spring" and ground["family"] not in ("sand", "ice") and (ground.get("rain_mm") or 600) >= 300:
        sheet.scatter(6, "ellipse", (4, 8), fill=MUD, stroke=MUD, width=1, aspect=1.5, name="Mud", opacity=.8)
        say("spring mud")
    return {"background": background, "objects": sheet.objects, "reading": said}


def _built_regions(folder: Any) -> List[tuple]:
    """Every (region, level) of the world whose region map has been built."""
    from . import region_maps as rm
    from .region_generation import build_path
    root = rm.regions_dir(str(folder))
    out = []
    for rid in sorted(os.listdir(root)) if os.path.isdir(root) else []:
        for level in rm.LEVEL_ORDER:
            if os.path.isfile(build_path(str(folder), rid, level)):
                out.append((rid, level))
    return out


def _finer(folder: Any, lat: float, lon: float) -> Dict[str, Any] | None:
    """The finest region map's own cell under the place: of every region of
    the world built at any level whose ground covers it (a region world's
    home region, or any other region map built in the world), the one with
    the smallest cells. None where no built region map covers it."""
    from . import region_maps as rm
    from .region_views import _plan, read_cell
    best = None
    for rid, level in _built_regions(folder):
        try:
            plan, _record = _plan(str(folder), rid, level)
            fx, fy = (float(v) for v in plan["steps"][-1].frame.fractions(lat, lon))
            if not (0.0 <= fx <= 1.0 and 0.0 <= fy <= 1.0):
                continue
            cell = read_cell(str(folder), rid, level, fx, fy)
        except (OSError, ValueError, KeyError, IndexError, rm.RegionError):
            # A frame's corner outside the region's tiles, or a level
            # whose build is incomplete: it does not cover the place.
            continue
        if cell.get("edge"):
            continue
        if best is None or float(cell.get("cell_km") or 1e9) < float(best.get("cell_km") or 1e9):
            best = cell
    return best


def refine(ground: Dict[str, Any], fine: Dict[str, Any] | None) -> Dict[str, Any]:
    """The world cell's reading with the region map's finer cell laid over
    it: its biome, tree cover, rock and temperatures where it has them."""
    if not fine or not fine.get("land"):
        return ground
    out = dict(ground, fine_cell_km=fine.get("cell_km"))
    if fine.get("biome"):
        out.update(biome=fine["biome"], family=_family(fine["biome"]))
    if fine.get("canopy") is not None:
        out["canopy"] = float(fine["canopy"])
    if fine.get("rock"):
        out["rock"] = fine["rock"]
    for key, field in (("coldest_c", "coldest_c"), ("warmest_c", "warmest_c"), ("rain_mm", "precipitation_mm")):
        if fine.get(field) is not None:
            out[key] = fine[field]
    return out


def _linked(identifier: str):
    """The scene's link, its world's folder and the linked place."""
    from . import scene_links
    from .lore_map import build_lore_overlay

    link = scene_links.read(identifier).get("link")
    if not link or not (link.get("feature_id") or link.get("article_id")):
        raise ValueError("Link this scene to a place first: Connect scenes, then World, region and place.")
    folder, _manifest = scene_links.world(link["world_id"])
    feature = None
    if link.get("feature_id"):
        feature = next((row for row in build_lore_overlay(str(folder))["features"]
                        if row["id"] == link["feature_id"]), None)
    elif link.get("article_id"):
        from .gazetteer import build_gazetteer_entry
        article = build_gazetteer_entry(str(folder), link["article_id"])
        if article.get("site_map") and article.get("location"):
            feature = {"name": article["name"], "category": article["kind"], **article["location"]}
    if not feature or feature.get("lat") is None:
        raise ValueError("The linked place is no longer in its world; choose it again.")
    return link, folder, feature


#: What each kind of cave is called in the reading.
CAVE_KINDS = {"karst": "a limestone cave of wide galleries", "lava-tube": "a lava tube",
              "fissure": "a fissure cave of narrow cracks"}


def cave(rock_key: str, rock: str) -> Dict[str, Any]:
    """What kind of cave the rock makes, for a battle map of its inside
    (laid out on the scene's grid by web/render-scenes.js caveCells):
    carbonate rock dissolves into wide karst galleries, basalt leaves a
    long lava tube, and other hard rock opens in narrow fissures, as
    world/cave_scenes.py reads it."""
    from . import cave_scenes
    kind = "karst" if rock_key in cave_scenes.CARBONATES else "lava-tube" if rock_key == "basalt" else "fissure"
    said = [{"key": "Inside the cave: " + CAVE_KINDS[kind] + " in {rock}", "values": {"rock": (rock or "the rock").lower()}},
            {"key": "two chambers walled as an old dungeon", "values": {}}]
    return {"kind": kind, "rock": rock, "background": "#2b2824", "objects": [], "reading": said}


def read_cave(identifier: str) -> Dict[str, Any]:
    """The rock under the scene's linked place, read as a cave."""
    import numpy as np
    from . import lithology

    _link, folder, feature = _linked(identifier)
    with np.load(os.path.join(str(folder), "world_data.npz"), allow_pickle=False) as fields:
        h, w = fields["land"].shape
        row = min(h - 1, max(0, int((90 - feature["lat"]) / 180 * h)))
        col = int(((feature["lon"] + 180) % 360) / 360 * w) % w
        rock = lithology.cell_reading(str(folder), row, col, fields)
    return {"place": feature.get("name") or "", **cave(rock.get("rock_key") or "", rock.get("rock") or "")}


def read(identifier: str, season: Any = None) -> Dict[str, Any]:
    """The linked place's ground and the layout it gives, for one scene."""
    from .cell_inspector import inspect_world_cell

    link, folder, feature = _linked(identifier)
    ground = summary(inspect_world_cell(str(folder), feature["lat"], feature["lon"]), feature)
    ground = refine(ground, _finer(folder, feature["lat"], feature["lon"]))
    if link.get("article_id") and ground["realm_id"] is not None:
        from .manifest import read_json
        lore = read_json(str(folder / "world_lore.json"), {}) or {}
        realm = next((row for row in (lore.get("realms") or [])
                      if (row.get("provenance") or {}).get("realm_owner_id") == ground["realm_id"]), {})
        culture = next((row for row in (lore.get("cultures") or [])
                        if row.get("id") == realm.get("culture_id")), {})
        ground["culture_environment"] = culture.get("environment")

    result = layout(ground, f"{link['world_id']}:{link.get('feature_id') or link.get('article_id')}:{identifier}", season or None)
    return {"place": ground["place"], "ground": ground, **result}


def campaign_season(world_dir: str, campaign: Dict[str, Any], lat: float) -> str | None:
    """The season on the campaign's clock where the party stands: the
    world calendar's northern season, turned round south of the equator."""
    from .calendar import date_for_day
    from .campaign import world_calendar

    calendar = world_calendar(world_dir)
    if not calendar:
        return None
    clock = campaign.get("clock") or {}
    absolute = float(clock.get("start_day_of_year") or 0.0) + int(clock.get("day") or 0)
    season = date_for_day(calendar, absolute).get("season")
    if season not in SEASONS:
        return None
    if lat < 0:
        season = SEASONS[(SEASONS.index(season) + 2) % 4]
    return season


def make_for_campaign(world_id: str, campaign_id: Any) -> Dict[str, Any]:
    """A battle map of where a campaign's party stands, as a new scene.

    The tabletop's "Make a battle map here": the ground under the party
    token (biome, trees, rock, water, a town's houses) laid out as Scene
    Studio's "From the linked place" lays it, in the season on the
    campaign's clock. The scene is linked to the world, so the table finds
    the campaign's tokens and bestiary; the world itself is not changed.
    """
    import uuid

    from . import scene_projects as scenes
    from .campaign import find_campaign, load_campaigns, town_near
    from .campaign_today import _party
    from .cell_inspector import inspect_world_cell
    from .map_objects import DEFAULT
    from .map_scene import clean as clean_scene
    from .scene_links import choose, world
    from .ui_text import Text

    folder, _manifest = world(world_id)
    campaign = find_campaign(str(folder), campaign_id or load_campaigns(str(folder)).get("active_id"))
    if campaign is None:
        raise ValueError(Text("Choose a campaign of this world first"))
    party = _party(campaign)
    if party is None:
        raise ValueError(Text("Place a party token on the campaign map first: the battle map is laid out where it stands."))
    lat, lon = float(party["lat"]), float(party["lon"])
    town = town_near(str(folder), lat, lon)
    place = town["name"] if town else ""
    ground = summary(inspect_world_cell(str(folder), lat, lon), {"name": place, "category": ""})
    ground = refine(ground, _finer(folder, lat, lon))
    season = campaign_season(str(folder), campaign, lat)
    day = int((campaign.get("clock") or {}).get("day") or 0)
    result = layout(ground, f"{world_id}:{campaign['id']}:{day}:{lat:.4f}:{lon:.4f}", season)
    objects = [{**DEFAULT, "id": uuid.uuid4().hex, "layer": "base",
                "name": item["kind"][0].upper() + item["kind"][1:].replace("_", " "), **item}
               for item in result["objects"]]
    scene = clean_scene({"canvas": "square", "space": "local", "background": result["background"]})
    name = (f"Battle map near {place}" if place else "Battle map")[:80]
    item = scenes.create(name, "square", link=choose({"world_id": world_id}),
                         imported_appearance={"scene": scene, "objects": objects})
    # The table opens on it with the party already standing there.
    from .tabletop import seat_party
    seated = seat_party(item["id"], campaign["id"])
    return {"scene": item, "place": place, "season": season, "reading": result["reading"],
            "party_tokens": seated}
