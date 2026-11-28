"""The bestiary: the author's own creatures, and where in the world each lives.

A griffin keeps to cold high crags, a marsh wyrm to warm wetland near the
sea. The author describes each creature by the ground it can live on:
yearly temperature and rain, the biomes it keeps to, height, tree cover, how
far from the sea it strays, whether it keeps near volcanoes or places of
power, and the kind of lair it seeks. Its range is read from the saved world
with the species-range envelopes (world/species_ranges.py, read only): each
limit soft at its edge, so a range thins out instead of stopping at a line.

A creature has a page: its description, its range drawn on the world, how
much of the land it holds, the realms it is met in and the lairs it would
choose (the world's named caves, its highest crags, its deepest woods or its
rivers and lakes). Creatures join the encounter roll tables made for any
biome, realm or region their range reaches, weighted by how much of it they
hold. They are the author's fiction laid on measured ground; the world is
only read, and ``bestiary.json`` keeps them through rebuilds.
"""
from __future__ import annotations

import io
import json
import math
import os
import re
import secrets
import threading
from typing import Any, Dict, List, Mapping, Optional

import numpy as np

from .manifest import atomic_write_json

FILE = "bestiary.json"
MAX_CREATURES = 200
MAX_BYTES = 4 * 1024 * 1024
LOCK = threading.RLock()
IDENTITY = re.compile(r"[a-z0-9]{8,32}")
LAIRS = ("", "cave", "crag", "forest", "water")
# Side profiles on a 32 × 20 plate, used for the bestiary's printed figures.
PROFILES = {
    "quadruped": [(1,8),(6,10),(10,8),(17,8),(21,6),(23,2),(25,5),(28,4),(27,6),(31,7),
                  (28,9),(25,9),(22,13),(23,18),(25,19),(21,19),(19,14),(14,13),(11,15),
                  (9,19),(6,19),(8,17),(8,12),(5,12),(2,10)],
    "winged": [(1,3),(8,5),(13,8),(16,11),(18,10),(20,7),(23,6),(26,7),(30,8),(25,9),
               (21,12),(19,14),(22,18),(19,17),(17,15),(12,17),(7,19),(10,15),(4,16),
               (9,12),(5,11),(9,10),(4,7),(7,8)],
    "serpentine": [(1,14),(4,16),(11,17),(17,15),(20,12),(20,8),(22,4),(26,3),(29,5),
                   (31,6),(28,8),(25,7),(24,9),(24,13),(21,17),(16,19),(8,19),(3,17)],
    "finned": [(1,4),(8,8),(13,7),(16,3),(20,2),(19,6),(24,7),(29,9),(31,12),(27,14),
               (22,15),(20,19),(17,16),(12,15),(8,13),(2,17),(4,11)],
}

#: A cell is in a creature's range at or above this suitability.
IN_RANGE = 0.5
#: The limits a creature may set, and their bounds.
NUMBERS = {"temp_min": (-60.0, 60.0), "temp_max": (-60.0, 60.0), "rain_min": (0.0, 12000.0),
           "rain_max": (0.0, 12000.0), "elevation_min": (-500.0, 9000.0), "elevation_max": (-500.0, 9000.0),
           "canopy_min": (0.0, 1.0), "canopy_max": (0.0, 1.0), "sea_km_max": (0.0, 5000.0)}
#: How near a volcano or a place of power counts as near, in km.
NEAR_KM = 300.0
#: A creature's own stat line: at most this many rows, each a name the
#: author chooses (Armour, Hit dice, Morale...) and its value, so it suits
#: any rules system.
MAX_STATS = 24


def profile_picture(creature, ink, width):
    """Print the creature's chosen silhouette, or a profile suggested by its lair."""
    from PIL import Image, ImageDraw
    default = {"water": "finned", "crag": "winged", "cave": "serpentine"}.get(creature.get("lair"), "quadruped")
    points = PROFILES.get(creature.get("profile"), PROFILES[default])
    scale = max(1, width) * 2 / 32
    image = Image.new("RGBA", (round(32 * scale), round(20 * scale)))
    ImageDraw.Draw(image).polygon([(round(x * scale), round(y * scale)) for x, y in points], fill=ink)
    return image.resize((width, max(1, round(width * 20 / 32))), Image.Resampling.LANCZOS)


class Conflict(ValueError):
    pass


def _text(value: Any, limit: int, what: str, required: bool = False) -> str:
    if not isinstance(value, str) or len(value) > limit or any(ord(c) < 32 and c not in "\n\t" for c in value):
        raise ValueError(f"{what} must be text of at most {limit:,} characters")
    if required and not value.strip():
        raise ValueError(f"{what} must not be empty")
    return value.strip()


def _stats(rows: Any) -> List[Dict[str, str]]:
    """The author's stat line, checked: named rows of text, in order."""
    if not isinstance(rows, list) or len(rows) > MAX_STATS:
        raise ValueError(f"A stat line has at most {MAX_STATS} rows")
    out = []
    for row in rows:
        if not isinstance(row, Mapping):
            raise ValueError("Each stat is a name and a value")
        name = _text(row.get("name", ""), 40, "A stat's name", True)
        value = _text(row.get("value", ""), 200, "A stat's value")
        out.append({"name": name, "value": value})
    return out


def clean(row: Any) -> Dict[str, Any]:
    """One creature, checked: its words, its limits and its lair."""
    from .biomes import BIOMES
    if not isinstance(row, Mapping):
        raise ValueError("A creature is a set of fields")
    out: Dict[str, Any] = {
        "id": str(row.get("id") or secrets.token_hex(8)),
        "name": _text(row.get("name", ""), 80, "A creature's name", True),
        "description": _text(row.get("description", ""), 4000, "A creature's description"),
        "danger": row.get("danger", 2),
        "lair": row.get("lair", ""),
        "near_volcanoes": row.get("near_volcanoes", False),
        "near_power": row.get("near_power", False),
        "biomes": row.get("biomes") or [],
    }
    profile = row.get("profile", "")
    if not isinstance(profile, str) or (profile and profile not in PROFILES):
        raise ValueError("Unknown creature silhouette")
    if profile:
        out["profile"] = profile
    out["stats"] = _stats(row.get("stats") or [])
    if not IDENTITY.fullmatch(out["id"]):
        raise ValueError("Invalid creature identity")
    if type(out["danger"]) is not int or not 1 <= out["danger"] <= 5:
        raise ValueError("A creature's danger is 1 to 5")
    if out["lair"] not in LAIRS:
        raise ValueError("A lair is a cave, a crag, a forest or water, or none")
    if type(out["near_volcanoes"]) is not bool or type(out["near_power"]) is not bool:
        raise ValueError("Say whether the creature keeps near volcanoes or places of power")
    known = {key for key, _name, _rgb in BIOMES}
    if not isinstance(out["biomes"], list) or len(out["biomes"]) > len(known) \
            or any(item not in known for item in out["biomes"]):
        raise ValueError("Choose the creature's biomes from the world's biomes")
    for key, (low, high) in NUMBERS.items():
        value = row.get(key)
        if value is None or value == "":
            out[key] = None
            continue
        if type(value) not in (int, float) or not math.isfinite(value) or not low <= value <= high:
            raise ValueError(f"{key.replace('_', ' ').capitalize()} must be between {low:g} and {high:g}")
        out[key] = float(value)
    for low, high in (("temp_min", "temp_max"), ("rain_min", "rain_max"), ("elevation_min", "elevation_max"),
                      ("canopy_min", "canopy_max")):
        if out[low] is not None and out[high] is not None and out[low] > out[high]:
            raise ValueError("A creature's lowest limit cannot be above its highest")
    return out


def read(world_dir: str) -> Dict[str, Any]:
    path = os.path.join(world_dir, FILE)
    if os.path.islink(path):
        raise ValueError("The bestiary must not be a symbolic link")
    if not os.path.exists(path):
        return {"schema": 1, "revision": 0, "creatures": []}
    if os.path.getsize(path) > MAX_BYTES:
        raise ValueError("The bestiary exceeds 4 MiB")
    with open(path, encoding="utf-8") as handle:
        value = json.load(handle)
    if not isinstance(value, dict) or value.get("schema") != 1 or type(value.get("revision")) is not int \
            or not isinstance(value.get("creatures"), list) or len(value["creatures"]) > MAX_CREATURES:
        raise ValueError("Bestiary storage needs schema 1, a revision and its creatures")
    value["creatures"] = [clean(row) for row in value["creatures"]]
    return value


def update(world_dir: str, command: Mapping[str, Any]) -> Dict[str, Any]:
    """Save a creature (new or changed) or delete one."""
    with LOCK:
        value = read(world_dir)
        if type(command.get("revision")) is not int or command["revision"] != value["revision"]:
            raise Conflict("The bestiary changed in another window. Reload it before saving; your text is kept.")
        action = command.get("action")
        if action == "save":
            row = clean(command.get("creature"))
            index = next((i for i, item in enumerate(value["creatures"]) if item["id"] == row["id"]), None)
            if index is None:
                if len(value["creatures"]) >= MAX_CREATURES:
                    raise ValueError(f"A bestiary holds up to {MAX_CREATURES} creatures")
                value["creatures"].append(row)
            else:
                value["creatures"][index] = row
        elif action == "delete":
            before = len(value["creatures"])
            value["creatures"] = [row for row in value["creatures"] if row["id"] != command.get("id")]
            if len(value["creatures"]) == before:
                raise KeyError("That creature is no longer in the bestiary")
        else:
            raise ValueError("Choose save or delete")
        value["revision"] += 1
        atomic_write_json(os.path.join(world_dir, FILE), value)
        return value


class World:
    """The saved fields a range reads, loaded once for many creatures."""

    def __init__(self, world_dir: str):
        from .species_ranges import REQUIRED_FIELDS, Habitat, saved_radius_km
        from .grid_for import is_flat, world_config
        from .planar_grid import saved_planar_grid
        self.dir = world_dir
        config = world_config(world_dir)
        self.plane = None
        with np.load(os.path.join(world_dir, "world_data.npz"), allow_pickle=False) as data:
            # Soils are optional to a creature: Habitat reads them as middling.
            fields = {name: np.asarray(data[name]) for name in REQUIRED_FIELDS if name in data.files}
            self.realm = np.asarray(data["realm"]) if "realm" in data.files else None
            if is_flat(config):
                rows, cols = fields["land"].shape
                outline = data["flat_inside"] if "flat_inside" in data.files else None
                self.plane = saved_planar_grid(config, cols, rows, inside=outline)
        self.habitat = Habitat(fields, radius_km=saved_radius_km(world_dir), plane=self.plane)
        self.biome = np.asarray(fields["biome_id"])
        self.shape = self.habitat.shape
        rows, cols = self.shape
        self.lats = 90.0 - (np.arange(rows) + 0.5) * 180.0 / rows
        self.lons = -180.0 + (np.arange(cols) + 0.5) * 360.0 / cols
        if self.plane is None:
            self.area = np.broadcast_to(np.cos(np.radians(self.lats))[:, None], self.shape)
            self.cell_km = 2 * math.pi * self.habitat.radius_km / cols
        else:
            self.area = self.plane.cell_area_km2
            self.cell_km = self.plane.cell_km
        self._places: Optional[List[Mapping[str, Any]]] = None

    def places(self) -> List[Mapping[str, Any]]:
        if self._places is None:
            from .gazetteer import build_gazetteer_index
            self._places = [row for row in build_gazetteer_index(self.dir).get("entries", [])
                            if row.get("lat") is not None and row.get("lon") is not None]
        return self._places

    def cell(self, lat: float, lon: float):
        if self.plane is not None:
            return self.plane.cell_at(*self.plane.frame_point(lat, lon))
        rows, cols = self.shape
        return (min(rows - 1, max(0, int((90 - float(lat)) / 180 * rows))),
                int((float(lon) + 180) % 360 / 360 * cols) % cols)

    def within(self, mask: np.ndarray, km: float) -> np.ndarray:
        """Cells in reach of this habitat or feature, using the world's geometry."""
        from .species_ranges import _dilate
        if self.plane is None:
            return _dilate(mask, round(km / self.cell_km))
        mask = mask & self.plane.inside
        if not mask.any() or km == 0:
            return mask
        if km == self.cell_km:
            return (mask | self.plane.roll_x(mask, 1) | self.plane.roll_x(mask, -1)
                    | self.plane.roll_y(mask, 1) | self.plane.roll_y(mask, -1)) & self.plane.inside
        distance, _ = self.plane.distance_to(mask)
        return (distance <= km) & self.plane.inside

    def near(self, kinds, km: float) -> np.ndarray:
        """Cells within ``km`` of the named features of these kinds."""
        mask = np.zeros(self.shape, dtype=bool)
        for row in self.places():
            if row.get("kind") in kinds:
                mask[self.cell(row["lat"], row["lon"])] = True
        return self.within(mask, max(self.cell_km, km) if self.plane is None else km) if mask.any() else mask


def suitability(world: World, creature: Mapping[str, Any]) -> np.ndarray:
    """How well each cell suits the creature, 0 to 1, from its limits."""
    from .biomes import BIOMES
    from .species_ranges import _SOFT, _band, _rain_band
    habitat = world.habitat
    fit = np.where(habitat.land | (creature["lair"] == "water"), 1.0, 0.0).astype(np.float32)
    if creature["lair"] == "water":
        # A water creature keeps to rivers and lakes, or the shore.
        river = np.asarray(habitat._fields.get("is_river", np.zeros(world.shape)), dtype=bool)
        lake = np.asarray(habitat._fields.get("lake", np.zeros(world.shape)), dtype=bool)
        fit *= (river | lake | (habitat.land & world.within(~habitat.land, world.cell_km))).astype(np.float32)
    fit *= _band(habitat.temp_annual, creature["temp_min"], creature["temp_max"], _SOFT["temp_annual"])
    fit *= _rain_band(habitat.precip, creature["rain_min"], creature["rain_max"])
    fit *= _band(habitat.elevation, creature["elevation_min"], creature["elevation_max"], _SOFT["elevation"])
    fit *= _band(habitat.canopy, creature["canopy_min"], creature["canopy_max"], _SOFT["canopy"])
    if creature["biomes"]:
        index = {key: number for number, (key, _name, _rgb) in enumerate(BIOMES)}
        inside = np.isin(world.biome, [index[key] for key in creature["biomes"]])
        # A biome's edge is soft too: a cell beside its biomes half suits it.
        fit *= np.where(inside, 1.0, np.where(world.within(inside, world.cell_km), 0.5, 0.0)).astype(np.float32)
    if creature["sea_km_max"] is not None:
        fit *= world.within(~habitat.land, creature["sea_km_max"])
    if creature["near_volcanoes"]:
        fit *= world.near({"volcanoes", "vents"}, NEAR_KM).astype(np.float32)
    if creature["near_power"]:
        fit *= world.near({"powers"}, NEAR_KM).astype(np.float32)
    if world.plane is not None:
        fit *= world.plane.inside
    return fit


def _lairs(world: World, creature: Mapping[str, Any], inside: np.ndarray, limit: int = 5) -> List[str]:
    """Where in its range the creature would make its lair."""
    habitat, lair = world.habitat, creature["lair"]
    if lair == "cave":
        return [row["name"] for row in world.places() if row.get("kind") == "caves"
                and inside[world.cell(row["lat"], row["lon"])]][:limit]
    if lair in ("crag", "forest", "water"):
        kinds = {"crag": {"ranges", "volcanoes", "landmarks"}, "forest": {"lands", "landmarks"},
                 "water": {"lakes", "rivers", "springs"}}[lair]
        named = [row["name"] for row in world.places() if row.get("kind") in kinds
                 and inside[world.cell(row["lat"], row["lon"])]]
        if named:
            return named[:limit]
        score = habitat.elevation if lair == "crag" else habitat.canopy if lair == "forest" else None
        if score is not None and inside.any():
            best = np.unravel_index(np.argmax(np.where(inside, score, -np.inf)), world.shape)
            if world.plane is not None:
                return [f"{world.plane.x_km[best[1]]:z.1f}, {world.plane.y_km[best[0]]:z.1f} km"]
            return [f"{world.lats[best[0]]:z.1f}°, {world.lons[best[1]]:z.1f}°"]
    return []


def page(world: World, creature: Mapping[str, Any]) -> Dict[str, Any]:
    """A creature's page: its range share, its realms and its lairs."""
    fit = suitability(world, creature)
    inside = fit >= IN_RANGE
    land = world.habitat.land
    share = float(world.area[inside & land].sum() / max(world.area[land].sum(), 1e-9))
    realms: List[str] = []
    if world.realm is not None and inside.any():
        from .manifest import read_json
        names = ((read_json(os.path.join(world.dir, "world_summary.json"), {}) or {}).get("names") or {}).get("realms") or {}
        held = world.realm[inside & (world.realm >= 0)].astype(int)
        if held.size:
            counts = np.bincount(held)
            realms = [names.get(f"C{index + 1}", f"Realm {index + 1}") for index in np.argsort(-counts)[:5]
                      if counts[index] > 0]
    return {**creature, "range_share": round(share, 4), "realms": realms, "lairs": _lairs(world, creature, inside)}


def describe(world_dir: str) -> Dict[str, Any]:
    """The bestiary with every creature's page."""
    from .author_species import configuration
    from .biomes import BIOMES
    value = read(world_dir)
    if value["creatures"] and os.path.exists(os.path.join(world_dir, "world_data.npz")):
        world = World(world_dir)
        value["creatures"] = [page(world, row) for row in value["creatures"]]
    from .custom_biomes import listed
    value["biomes"] = [{"id": key, "name": name} for index, (key, name, _rgb) in enumerate(BIOMES)
                       if listed(index)]
    value["lairs"] = list(LAIRS)
    authored, _mode = configuration(world_dir)
    if authored:
        value["species"] = [{"id": row["id"], "name": row["name"]} for row in authored]
    return value


def range_png(world_dir: str, creature_id: str, width: int = 720) -> bytes:
    """The creature's range on the world: land grey, its range in red,
    deeper where it suits best."""
    from PIL import Image
    creature = next((row for row in read(world_dir)["creatures"] if row["id"] == creature_id), None)
    if creature is None:
        raise KeyError("That creature is no longer in the bestiary")
    world = World(world_dir)
    fit = np.clip(suitability(world, creature), 0.0, 1.0)
    land = world.habitat.land
    base = np.where(land[..., None], np.array([196, 188, 168], np.float32), np.array([132, 160, 182], np.float32))
    red = np.array([168, 40, 32], np.float32)
    alpha = (np.where(fit >= IN_RANGE, 0.35 + 0.6 * fit, 0.0))[..., None]
    picture = (base * (1 - alpha) + red * alpha).astype(np.uint8)
    height = width // 2
    if world.plane is not None:
        from .flat_world import VOID_RGB
        picture[~world.plane.inside] = VOID_RGB
        height = max(1, round(width * world.plane.h / world.plane.w))
    image = Image.fromarray(picture, "RGB").resize((width, height), Image.NEAREST)
    stream = io.BytesIO()
    image.save(stream, format="PNG")
    return stream.getvalue()


def encounter_rows(world_dir: str, mask: np.ndarray) -> List[Dict[str, Any]]:
    """The creatures whose range reaches a scope, as encounter rows weighted
    by how much of the scope they hold."""
    creatures = read(world_dir)["creatures"]
    if not creatures:
        return []
    world = World(world_dir)
    if mask.shape != world.shape:
        return []
    area = world.area[mask]
    total = float(area.sum())
    rows = []
    for creature in creatures:
        held = float(area[(suitability(world, creature) >= IN_RANGE)[mask]].sum() / max(total, 1e-9))
        if held <= 0.01:
            continue
        danger = "harmless" if creature["danger"] == 1 else "dangerous" if creature["danger"] >= 4 else ""
        text = f"{creature['name']}" + (f" ({danger})" if danger else "") \
            + (f": {creature['description'].splitlines()[0][:400]}" if creature["description"] else ".")
        rows.append({"text": text, "weight": max(1, min(100, round(held * 10)))})
    return rows


#: The words a lair is shown by on a creature's statblock.
LAIR_WORDS = {"cave": "A cave", "crag": "A high crag", "forest": "Deep forest",
              "water": "Rivers and lakes"}


def _yaml(value: Any) -> str:
    """A value as YAML the Fantasy Statblocks plugin reads: JSON, which is
    YAML, so names with colons and quotes stay one value."""
    return json.dumps(value, ensure_ascii=False)


def statblock(creature: Mapping[str, Any]) -> str:
    """The creature as a Fantasy Statblocks (Obsidian) ``statblock`` block:
    its name, its danger as its type, and its own stat line, lair and range
    as traits, which every layout of the plugin shows. Nothing is invented:
    a creature with no stat line shows only what the bestiary holds."""
    traits = [{"name": row["name"], "desc": row["value"]} for row in creature.get("stats") or []]
    if creature.get("lair"):
        traits.append({"name": "Lair", "desc": LAIR_WORDS[creature["lair"]]})
    if creature.get("range_share") is not None:
        realms = creature.get("realms") or []
        traits.append({"name": "Range", "desc": f"{creature['range_share'] * 100:.1f}% of the land"
                       + (f"; met in {', '.join(realms)}" if realms else "")})
    danger = f"creature, danger {creature['danger']} of 5"
    lines = ["```statblock", f"name: {_yaml(creature['name'])}", f"type: {_yaml(danger)}"]
    if traits:
        lines.append(f"traits: {_yaml(traits)}")
    lines.append("```")
    return "\n".join(lines)


def vault_page(creature: Mapping[str, Any]) -> str:
    """A creature's page for the Obsidian vault: its description and its
    statblock."""
    from .codex import PAGE_ID, properties_lines
    lines = properties_lines({"type": "creature", "tags": ["cartovox/creature"],
                              "danger": str(creature["danger"]), PAGE_ID: creature["id"]})
    lines += ["", f"# {creature['name']}", ""]
    if creature.get("description"):
        lines += [creature["description"], ""]
    lines += [statblock(creature), ""]
    return "\n".join(lines)
