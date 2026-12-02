"""The hex key: the game master's notes on each hex of a hexcrawl, and the booklet.

An old-school hexcrawl is played from a keyed booklet: each numbered hex
with what is in it. The author writes a title and notes for any hex
(``hex_keys.json`` beside the world, kept through rebuilds), marking the ones
the players must not read as GM only. A hex is keyed by the sheet it belongs
to (its grid and size) and its column and row, so renumbering a sheet keeps
its notes.

What the world already knows fills in "what's here" for every hex: its
towns, caves, springs, volcanoes, landmarks and places of power, the deposit
under its middle, a river to cross, and the hours to cross it on foot and
on horseback, from its ground. A hex also names the biome roll table made
for its terrain, when there is one. Nothing is simulated.
"""
from __future__ import annotations

import json
import math
import os
import re
import threading
from typing import Any, Dict, List, Mapping, Optional

from .manifest import atomic_write_json

FILE = "hex_keys.json"
MAX_KEYS = 5000
MAX_BYTES = 8 * 1024 * 1024
LOCK = threading.RLock()
KEY = re.compile(r"(pointy|flat|square):\d+(\.\d+)?:\d{1,5}:\d{1,5}")
#: Point-of-interest icon stamps a GM may place on any hex without a rebuild.
POI_ICONS = ("ruin", "tower", "lair", "camp", "shrine", "hazard")
POI_LABELS = {
    "ruin": "Ruin", "tower": "Tower", "lair": "Lair",
    "camp": "Camp", "shrine": "Shrine", "hazard": "Hazard",
}
#: Terrain keys a GM may override a hex to (matches world/hex_map.TERRAINS).
TERRAIN_OVERRIDES = (
    "sea", "lake", "grassland", "steppe", "farmland", "forest", "taiga",
    "jungle", "hills", "mountains", "snow", "tundra", "desert", "badlands",
    "swamp", "marsh",
)
TERRAIN_LABELS = {name: name.capitalize() for name in TERRAIN_OVERRIDES}
_COLOUR_RE = re.compile(r"^#[0-9a-f]{6}$")
_ROW_KEYS = frozenset({"title", "notes", "gm_only", "poi", "terrain", "colour"})
#: Point features a hex lists, by gazetteer kind.
FEATURES = {"caves": "cave", "springs": "spring", "volcanoes": "volcano", "landmarks": "landmark",
            "powers": "place of power", "vents": "sea vent"}
#: Walking and riding pace on open ground, km an hour, and how the ground
#: slows it: a travel guide's rule of thumb, not a route solved on the map.
FOOT_KMH, HORSE_KMH = 4.5, 8.0
TRAVEL_HOURS = 8
SLOW = (("marsh", .4), ("swamp", .4), ("bog", .4), ("mangrove", .35), ("rain", .45), ("forest", .6),
        ("taiga", .6), ("ice", .4), ("tundra", .7), ("desert", .7), ("dune", .5), ("alpine", .5))


class Conflict(ValueError):
    pass


def key_of(grid: str, size_km: float, column: int, row: int) -> str:
    return f"{grid}:{float(size_km):g}:{int(column)}:{int(row)}"


def _text(value: Any, limit: int, what: str) -> str:
    if not isinstance(value, str) or len(value) > limit or any(ord(c) < 32 and c not in "\n\t" for c in value):
        raise ValueError(f"{what} must be text of at most {limit:,} characters")
    return value.strip()


def _clean_poi(value: Any) -> str:
    text = str(value or "").strip().lower()
    if text and text not in POI_ICONS:
        raise ValueError("Choose a valid point-of-interest icon")
    return text


def _clean_terrain(value: Any) -> str:
    text = str(value or "").strip().lower()
    if text and text not in TERRAIN_OVERRIDES:
        raise ValueError("Choose a valid hex terrain")
    return text


def _clean_colour(value: Any) -> str:
    text = str(value or "").strip().lower()
    if text and not _COLOUR_RE.fullmatch(text):
        raise ValueError("A hex colour must be a six-digit hex colour like #8aa450")
    return text


def read(world_dir: str) -> Dict[str, Any]:
    path = os.path.join(world_dir, FILE)
    if os.path.islink(path):
        raise ValueError("Hex keys must not be a symbolic link")
    if not os.path.exists(path):
        return {"schema": 1, "revision": 0, "keys": {}}
    if os.path.getsize(path) > MAX_BYTES:
        raise ValueError("Hex keys exceed 8 MiB")
    with open(path, encoding="utf-8") as handle:
        value = json.load(handle)
    if not isinstance(value, dict) or value.get("schema") != 1 or type(value.get("revision")) is not int \
            or not isinstance(value.get("keys"), dict) or len(value["keys"]) > MAX_KEYS:
        raise ValueError("Hex key storage needs schema 1, a revision and its keys")
    normalised: Dict[str, Dict[str, Any]] = {}
    for key, row in value["keys"].items():
        if not KEY.fullmatch(str(key)) or not isinstance(row, dict) or not set(row).issubset(_ROW_KEYS) \
                or not {"title", "notes", "gm_only"}.issubset(row) or type(row["gm_only"]) is not bool:
            raise ValueError("Invalid hex key")
        normalised[str(key)] = {
            "title": _text(row["title"], 120, "A hex's title"),
            "notes": _text(row["notes"], 8000, "A hex's notes"),
            "gm_only": row["gm_only"],
            "poi": _clean_poi(row.get("poi", "")),
            "terrain": _clean_terrain(row.get("terrain", "")),
            "colour": _clean_colour(row.get("colour", "")),
        }
    value["keys"] = normalised
    return value


def update(world_dir: str, command: Mapping[str, Any]) -> Dict[str, Any]:
    """Write one hex's key, POI stamp and terrain/colour overrides (all empty removes it)."""
    with LOCK:
        value = read(world_dir)
        if type(command.get("revision")) is not int or command["revision"] != value["revision"]:
            raise Conflict("The hex key changed in another window. Reload it before saving; your text is kept.")
        key = str(command.get("key") or "")
        if not KEY.fullmatch(key):
            raise ValueError("Choose a hex on a hexcrawl sheet")
        existing = value["keys"].get(key) or {"title": "", "notes": "", "gm_only": False, "poi": "", "terrain": "", "colour": ""}
        row = {
            "title": _text(command["title"], 120, "A hex's title") if "title" in command else existing["title"],
            "notes": _text(command["notes"], 8000, "A hex's notes") if "notes" in command else existing["notes"],
            "gm_only": command["gm_only"] if "gm_only" in command else existing["gm_only"],
            "poi": _clean_poi(command["poi"]) if "poi" in command else existing["poi"],
            "terrain": _clean_terrain(command["terrain"]) if "terrain" in command else existing["terrain"],
            "colour": _clean_colour(command["colour"]) if "colour" in command else existing["colour"],
        }
        if type(row["gm_only"]) is not bool:
            raise ValueError("Say whether the hex's key is for the GM only")
        if any((row["title"], row["notes"], row["poi"], row["terrain"], row["colour"])):
            if key not in value["keys"] and len(value["keys"]) >= MAX_KEYS:
                raise ValueError(f"A world keeps notes for up to {MAX_KEYS:,} hexes")
            value["keys"][key] = row
        else:
            value["keys"].pop(key, None)
        value["revision"] += 1
        atomic_write_json(os.path.join(world_dir, FILE), value)
        return value


def crossing_hours(size_km: float, terrain: str, highest_m: float) -> Dict[str, float]:
    """Hours to cross a hex flat side to flat side, on foot and on horseback."""
    name = str(terrain or "").lower()
    pace = min([factor for word, factor in SLOW if word in name] or [1.0])
    if highest_m >= 2500:
        pace *= .6
    elif highest_m >= 1200:
        pace *= .8
    return {"foot": round(size_km / (FOOT_KMH * pace), 1), "horse": round(size_km / (HORSE_KMH * pace), 1)}


def _features(world_dir: str, sheet: Mapping[str, Any]) -> Dict[tuple, List[str]]:
    """The gazetteer's point features, by the (column, row) they stand in."""
    import numpy as np
    from .gazetteer import build_gazetteer_index
    from .hexcrawl import _cell_of, degree_scale, east_offset
    region = sheet["region"]
    km_per_degree, squeeze = degree_scale(sheet["radius_km"], sheet["middle_latitude"], sheet.get("sheet_km"))
    found: Dict[tuple, List[str]] = {}
    for entry in build_gazetteer_index(world_dir, write_cache=False).get("entries", []):
        kind = FEATURES.get(entry.get("kind"))
        if not kind or entry.get("lat") is None or entry.get("lon") is None:
            continue
        offset = east_offset(float(entry["lon"]), region["west"], sheet.get("wraps", True))
        if not (region["south"] <= float(entry["lat"]) <= region["north"]
                and 0 <= offset <= region["east"] - region["west"]):
            continue
        column, row = _cell_of(np.array(offset * km_per_degree * squeeze),
                               np.array((region["north"] - float(entry["lat"])) * km_per_degree),
                               float(sheet["size_km"]), sheet.get("grid", "pointy"))
        found.setdefault((int(column), int(row)), []).append(f"{entry['name']} ({kind})")
    return found


def _deposits(world_dir: str, sheet: Mapping[str, Any]) -> Dict[str, str]:
    """The deposit kind under each land hex's middle, where one is likely."""
    import numpy as np
    from .resources import RESOURCE_NAMES
    from .hexcrawl import _sheet_cells
    path = os.path.join(world_dir, "world_data.npz")
    if not os.path.exists(path):
        return {}
    with np.load(path, allow_pickle=False) as data:
        if "resource_primary_id" not in data.files:
            return {}
        kinds = np.asarray(data["resource_primary_id"])
        likely = np.asarray(data["resource_prospectivity"]) if "resource_prospectivity" in data.files else None
    height, width = kinds.shape
    out = {}
    for cell in sheet["hexes"]:
        if cell["land_share"] < .5:
            continue
        if sheet.get("sheet_km"):
            row, col = _sheet_cells(cell["latitude"], cell["longitude"], kinds.shape, sheet["wraps"], sheet.get("wraps_y"))
        else:
            row = min(height - 1, max(0, int((90 - cell["latitude"]) / 180 * height)))
            col = int((cell["longitude"] + 180) % 360 / 360 * width) % width
        index = int(kinds[row, col])
        if 0 < index < len(RESOURCE_NAMES) and (likely is None or float(likely[row, col]) >= .5):
            out[cell["hex"]] = RESOURCE_NAMES[index].lower()
    return out


def _tables(world_dir: str) -> Dict[str, str]:
    """The roll table made for each biome, by biome name."""
    from .biomes import BIOMES
    from .roll_tables import read as read_tables
    names = {key: name for key, name, _rgb in BIOMES}
    out: Dict[str, str] = {}
    try:
        rows = read_tables(world_dir)["tables"]
    except (OSError, ValueError):
        return out
    for row in rows:
        scope = str(row["scope"].get("id") or "")
        if scope.startswith("biome:") and names.get(scope[6:]):
            out.setdefault(names[scope[6:]], row["title"])
    return out


def whats_here(world_dir: str, sheet: Mapping[str, Any]) -> Dict[str, List[str]]:
    """What the simulation puts in each hex, as short lines, by hex number."""
    features = _features(world_dir, sheet)
    deposits = _deposits(world_dir, sheet)
    tables = _tables(world_dir)
    out: Dict[str, List[str]] = {}
    for cell in sheet["hexes"]:
        lines = []
        if cell["settlements"]:
            lines.append("Towns: " + ", ".join(cell["settlements"]))
        here = features.get((cell["column"] - 1, cell["row"] - 1))
        if here:
            lines.append("Also here: " + ", ".join(here))
        if cell["hex"] in deposits:
            lines.append(f"Ground: a likely {deposits[cell['hex']]}")
        if cell["river"]:
            lines.append("A river to cross" + (f" (at {cell['settlements'][0]})" if cell["settlements"] else
                                                ": a ford or a ferry is needed"))
        if cell["lake"]:
            lines.append("A lake")
        if cell["land_share"] >= .5:
            hours = crossing_hours(float(sheet["size_km"]), cell["terrain"], cell["highest_m"])
            if hours["foot"] <= TRAVEL_HOURS:
                lines.append(f"Crossing: about {hours['foot']:g} h on foot, {hours['horse']:g} h on horseback")
            else:
                # A big hex is crossed in days of travel, not hours.
                lines.append(f"Crossing: about {math.ceil(hours['foot'] / TRAVEL_HOURS)} days on foot, "
                             f"{math.ceil(hours['horse'] / TRAVEL_HOURS)} on horseback "
                             f"({TRAVEL_HOURS} hours' travel a day)")
        if cell["terrain"] in tables:
            lines.append(f"Roll on: {tables[cell['terrain']]}")
        out[cell["hex"]] = lines
    return out


def keys_for(world_dir: str, sheet: Mapping[str, Any]) -> Dict[str, Dict[str, Any]]:
    """The author's keys on this sheet, by hex number."""
    grid, size = sheet.get("grid", "pointy"), float(sheet["size_km"])
    keys = read(world_dir)["keys"]
    out = {}
    for cell in sheet["hexes"]:
        row = keys.get(key_of(grid, size, cell["column"], cell["row"]))
        if row:
            out[cell["hex"]] = row
    return out


def booklet(world_dir: str, sheet: Mapping[str, Any], players: bool = False,
            here: Optional[Mapping[str, List[str]]] = None) -> str:
    """The keyed booklet as Markdown: every hex with a key or something in
    it, in number order. The players' copy leaves out the GM-only keys and
    what the world puts in a hex they have not been told of (only towns, the
    terrain and crossing times stay)."""
    here = here if here is not None else whats_here(world_dir, sheet)
    keys = keys_for(world_dir, sheet)
    title = sheet.get("world") or "this world"
    lines = [f"# Hex key: {title}", "",
             f"*{len(sheet['hexes']):,} hexes, {float(sheet['size_km']):g} km across"
             + (" · players' copy*" if players else "*"), ""]
    for cell in sorted(sheet["hexes"], key=lambda row: row["hex"]):
        key = keys.get(cell["hex"])
        if key and players and key["gm_only"]:
            key = None
        facts = list(here.get(cell["hex"]) or [])
        if players:
            facts = [line for line in facts if line.startswith(("Towns:", "Crossing:", "A river", "A lake"))]
        stamp_facts = []
        if key:
            if key.get("poi"):
                stamp_facts.append(f"Point of interest: {POI_LABELS.get(key['poi'], key['poi'].capitalize())}")
            if key.get("terrain"):
                stamp_facts.append(f"Terrain override: {TERRAIN_LABELS.get(key['terrain'], key['terrain'].capitalize())}")
            if key.get("colour"):
                stamp_facts.append(f"Colour override: {key['colour']}")
        facts = stamp_facts + facts
        if not (key or (cell["settlements"] if players else facts)):
            continue
        terrain_name = (TERRAIN_LABELS.get(key["terrain"], key["terrain"].capitalize())
                        if key and key.get("terrain") else (cell["terrain"] or "Water"))
        heading = f"## {cell['hex']} · {terrain_name}"
        if key and key["title"]:
            heading += f" · {key['title']}"
        lines.extend([heading, ""])
        lines.extend(f"- {line}" for line in facts)
        if key and key["notes"]:
            lines.extend(["", key["notes"] + (" *(GM only)*" if key["gm_only"] else "")])
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def booklet_pdf(world_dir: str, sheet: Mapping[str, Any], players: bool = False,
                here: Optional[Mapping[str, List[str]]] = None, paper: str = "a4") -> bytes:
    """The keyed booklet printed as pages (world/print_text.py)."""
    from .print_text import markdown_pdf
    title = f"Hex key: {sheet.get('world') or 'this world'}" + (" (players)" if players else "")
    return markdown_pdf(booklet(world_dir, sheet, players=players, here=here), title=title, paper=paper)
