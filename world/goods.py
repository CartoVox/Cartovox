"""What the ground around each settlement offers its market, read from a saved world.

The markets (world/markets.py) reckon what every place makes. Without a saved
world they read only the words the summary keeps -- a biome, a way of life, a
rock province -- and that is how every world got its goods before this module.
With one, three readings go further:

* the species ranges (world/species_ranges.py): how well each crop, herd,
  hive and tree would do on the ground around the town (the best of its own
  cell and the eight about it), and for a port the best water for each sea
  creature within a day or two's sail (``SEA_REACH_KM``);
* the worked deposits (world/deposits.py) whose nearest settlement it is --
  a tin lode, a sapphire field, a marble quarry, each with its name;
* the site itself: warmth, rain, height, how rugged the ground is, its
  bedrock and soil, and whether a big river or lake is near. The markets use
  these only to *describe* what a town is known for ("a dark, mineral red
  from the volcanic slopes above the town"), never to decide it.

Everything here is read from the files a finished world has saved, so a
build reckons its goods once they are written (world/override.py), and the
same reading on every later lore save gives the same markets. Nothing here
writes to the world; the species sampling is kept in memory per file stamp,
and the deposits are read from their own cache when it is current but never
written into it from here.

Names in the realm's own tongue for a few specialties come from the same
dictionaries the map's names are built from (``Namer``), seeded from the
world, so they are the same on every reading.
"""
from __future__ import annotations

import json
import math
import os
import zlib
from functools import lru_cache
from typing import Any, Dict, Mapping, Optional, Tuple

import numpy as np

#: Land species kept at a settlement only from this suitability up (the
#: markets' rules read 0.5); keeps the reading small.
KEEP = 0.15
#: How far out a port's boats work for pearls, coral, murex, cod and whales.
SEA_REACH_KM = 250.0

_VOLCANIC_ROCK = ("volcanic_arc", "rift_basalt", "flood_basalt")


def _read_json(path: str) -> Any:
    try:
        with open(path, "r", encoding="utf-8") as handle:
            return json.load(handle)
    except (OSError, ValueError):
        return None


def _cell(row: Mapping[str, Any], shape: Tuple[int, int]) -> Optional[Tuple[int, int]]:
    rows, cols = shape
    try:
        r, c = int(row["row"]), int(row["col"])
    except (KeyError, TypeError, ValueError):
        try:
            r = int((90.0 - float(row["lat"])) / 180.0 * rows)
            c = int((float(row["lon"]) + 180.0) / 360.0 * cols)
        except (KeyError, TypeError, ValueError, OverflowError):
            return None
    return min(max(r, 0), rows - 1), c % cols


def _window(r: int, c: int, k: int, shape: Tuple[int, int]):
    rows, cols = shape
    rr = np.arange(max(r - k, 0), min(r + k, rows - 1) + 1)
    cc = np.arange(c - k, c + k + 1) % cols
    return np.ix_(rr, cc)


@lru_cache(maxsize=4)
def _sample(path: str, stamp: int, cells: tuple, ports: frozenset, radius_km: float) -> Dict[str, Any]:
    """Per cell: land species (>= KEEP), sea species near ports, and the site."""
    del stamp  # a cache key only
    from .species_ranges import (REQUIRED_FIELDS, OPTIONAL_FIELDS, SPECIES, Habitat,
                                 is_sea_species, saved_fields)
    from .surface import BEDROCKS, SOILS
    with np.load(path, allow_pickle=False) as data:
        if any(name not in data.files for name in REQUIRED_FIELDS):
            return {}
        fields = saved_fields(data)
        extra = {name: np.asarray(data[name]) for name in ("bedrock_id", "soil_id")
                 if name in data.files}
    habitat = Habitat(fields)
    shape = habitat.shape
    land = habitat.land
    cell_km = math.pi * float(radius_km) / shape[0]
    reach = max(1, int(math.ceil(SEA_REACH_KM / max(cell_km, 1e-6))))
    windows = {cell: _window(cell[0], cell[1], 1, shape) for cell in cells}
    seas = {cell: _window(cell[0], cell[1], reach, shape) for cell in cells if cell in ports}
    out: Dict[Tuple[int, int], Dict[str, Any]] = {cell: {"species": {}, "sea": {}} for cell in cells}
    for species in SPECIES:
        suit = habitat.suitability(species)
        if is_sea_species(species):
            for cell, index in seas.items():
                value = float(np.max(suit[index])) if suit[index].size else 0.0
                if value >= KEEP:
                    out[cell]["sea"][species["id"]] = round(value, 3)
        else:
            for cell, index in windows.items():
                ground = land[index]
                value = float(np.max(np.where(ground, suit[index], 0.0))) if ground.any() else 0.0
                if value >= KEEP:
                    out[cell]["species"][species["id"]] = round(value, 3)
        if species["id"] != "mulberry":
            # One species' field at a time: a fine grid would otherwise
            # hold every range in memory at once.
            habitat._memo.pop(species["id"], None)
    bedrock_names = [row[0] for row in BEDROCKS]
    soil_names = [row[0] for row in SOILS]
    for cell in cells:
        r, c = cell
        site = {
            "temp": round(float(habitat.temp_annual[r, c]), 1),
            "warmest": round(float(habitat.temp_warmest[r, c]), 1),
            "coldest": round(float(habitat.temp_coldest[r, c]), 1),
            "precip": round(float(habitat.precip[r, c])),
            "elevation": round(float(habitat.elevation[r, c])),
            "rugged": round(float(np.max(habitat.ruggedness[windows[cell]])), 3),
            "water": bool(habitat.water[r, c] >= 0.4),
        }
        if "bedrock_id" in extra:
            index = int(extra["bedrock_id"][r, c])
            site["bedrock"] = bedrock_names[index] if 0 <= index < len(bedrock_names) else ""
        if "soil_id" in extra:
            index = int(extra["soil_id"][r, c])
            site["soil"] = soil_names[index] if 0 <= index < len(soil_names) else ""
        out[cell]["site"] = site
    return out


_MINERALS: Dict[str, Tuple[str, Dict[str, list]]] = {}


def _deposit_key(world_dir: str) -> str:
    """What the deposits read, less the summary's own file stamp.

    Every lore save rewrites world_summary.json, and the deposits' cache is
    keyed by its stamp; but the deposits read only its settlements and names.
    Keyed by those instead, a save does not place every deposit again.
    """
    import hashlib
    from .deposits import FINGERPRINT_FILES, RULES_VERSION, SCHEMA_VERSION
    parts = [f"schema={SCHEMA_VERSION}", f"rules={RULES_VERSION}"]
    for name in FINGERPRINT_FILES:
        if name == "world_summary.json":
            continue
        try:
            stat = os.stat(os.path.join(world_dir, name))
            parts.append(f"{name}:{stat.st_size}:{stat.st_mtime_ns}")
        except OSError:
            parts.append(f"{name}:missing")
    summary = _read_json(os.path.join(world_dir, "world_summary.json")) or {}
    names = summary.get("names") or {}
    places = [[row.get("lat"), row.get("lon")] for key in ("cradles", "secondary_centres", "towns",
                                                           "villages", "settlements")
              for row in summary.get(key) or [] if isinstance(row, Mapping)]
    parts.append(json.dumps([places, names.get("cities"), names.get("languages")],
                            sort_keys=True, default=str))
    return hashlib.sha256("|".join(parts).encode("utf-8")).hexdigest()


def _minerals(world_dir: str) -> Optional[Dict[str, list]]:
    """Worked deposits by settlement id; None when the world has none to read."""
    try:
        from .deposits import world_deposits
        where = os.path.abspath(world_dir)
        key = _deposit_key(where)
        held = _MINERALS.get(where)
        if held and held[0] == key:
            return held[1]
        # Read, never cached beside the world from here: a build rewrites
        # its summary right after, which would leave the cache stale, and a
        # world's files should not depend on who asked first.
        result: Dict[str, list] = {}
        for record in world_deposits(where, write_cache=False).get("deposits") or []:
            nearest = record.get("nearest_settlement") or {}
            if record.get("worked") and nearest.get("id"):
                result.setdefault(str(nearest["id"]), []).append(record)
    except (OSError, ValueError, KeyError, TypeError, IndexError, ImportError):
        return None
    _MINERALS[where] = (key, result)
    if len(_MINERALS) > 8:
        _MINERALS.pop(next(iter(_MINERALS)))
    return result


def read(world_dir: str, places: Mapping[str, Mapping[str, Any]]) -> Dict[str, Any]:
    """What the ground offers each settlement (by id: C1, s3, t12 ...).

    Returns ``{"species_known", "deposits_known", "places": {id: {"species",
    "sea", "site", "minerals"}}, "namer"}``; a world whose saved data cannot
    be read says so in the two flags and the markets fall back to the words
    of its summary.
    """
    config = _read_json(os.path.join(world_dir, "world_config.json")) or {}
    try:
        radius_km = float(config.get("radius_km") or 6100.0)
        seed = int(config.get("seed") or 0)
    except (TypeError, ValueError):
        radius_km, seed = 6100.0, 0
    path = os.path.join(world_dir, "world_data.npz")
    sampled: Dict[Any, Any] = {}
    cell_of: Dict[str, Tuple[int, int]] = {}
    try:
        stamp = os.stat(path).st_mtime_ns
        with np.load(path, allow_pickle=False) as data:
            shape = tuple(int(n) for n in data["elevation"].shape) if "elevation" in data.files else None
    except (OSError, ValueError, KeyError):
        stamp, shape = None, None
    if shape is not None:
        for key, row in places.items():
            cell = _cell(row, shape)
            if cell is not None:
                cell_of[key] = cell
        cells = tuple(sorted(set(cell_of.values())))
        ports = frozenset(cell_of[key] for key, row in places.items()
                          if key in cell_of and row.get("port"))
        try:
            sampled = _sample(path, stamp, cells, ports, radius_km)
        except (OSError, ValueError, KeyError, IndexError) as exc:
            print(f"Warning: the species ranges were not read for the markets: {exc}")
            sampled = {}
    minerals = _minerals(world_dir)
    out: Dict[str, Dict[str, Any]] = {}
    for key in places:
        reading = sampled.get(cell_of.get(key)) or {}
        out[key] = {"species": dict(reading.get("species") or {}),
                    "sea": dict(reading.get("sea") or {}),
                    "site": dict(reading.get("site") or {}),
                    "minerals": [dict(record) for record in (minerals or {}).get(key) or []]}
    return {"species_known": bool(sampled), "deposits_known": minerals is not None,
            "places": out, "namer": Namer(world_dir, seed)}


class Namer:
    """A word in a realm's own tongue for a drink ("Aurvel", 'golden water'),
    the way the deposits and the map name things: the realm's language family
    from the saved names, the author's tongues installed, seeded per world."""

    def __init__(self, world_dir: Optional[str], seed: int):
        self.seed = int(seed)
        self.languages: Dict[str, Any] = {}
        summary = (_read_json(os.path.join(world_dir, "world_summary.json")) or {}) if world_dir else {}
        names = summary.get("names") or {}
        self.families = dict(names.get("languages") or {})
        self.taken = {str(v).casefold() for v in (names.get("cities") or {}).values()}
        self.specs: Dict[str, Any] = {}
        if world_dir:
            try:
                from .tongues import specs_from_world_dir
                self.specs = specs_from_world_dir(world_dir)
            except (OSError, ValueError, TypeError, ImportError):
                self.specs = {}

    def family(self, capital_id: Optional[str]) -> Optional[str]:
        return self.families.get(str(capital_id)) if capital_id else None

    def word(self, family: Optional[str], key: str, kind: str = "river") -> Optional[Dict[str, Any]]:
        if not family:
            return None
        from .names import FAMILIES, Language, installed_tongues
        rng = np.random.default_rng(zlib.crc32(f"{self.seed}:specialty-name:{key}".encode()))
        try:
            with installed_tongues(self.specs):
                if family not in FAMILIES and family not in self.specs:
                    return None
                language = self.languages.get(family)
                if language is None:
                    language = self.languages[family] = Language(
                        family, zlib.crc32(f"{self.seed}:specialties:{family}".encode()))
                for _ in range(8):
                    composed = language.compose(rng, kind)
                    stem = str(composed.get("stem") or "").strip()
                    if stem and len(stem) <= 12 and stem.casefold() not in self.taken:
                        self.taken.add(stem.casefold())
                        return {"word": stem, "meaning": composed.get("gloss") or "",
                                "say": composed.get("say") or "", "lang": family}
        except (KeyError, ValueError, TypeError, ImportError):
            return None
        return None


def site_words(site: Mapping[str, Any]) -> Dict[str, bool]:
    """Plain facts about a site the descriptions read."""
    bedrock, soil = str(site.get("bedrock") or ""), str(site.get("soil") or "")
    return {"volcanic": bedrock in _VOLCANIC_ROCK or soil == "volcanic",
            "limestone": bedrock == "carbonate_platform",
            "high": float(site.get("elevation") or 0.0) >= 700.0 or float(site.get("rugged") or 0.0) >= 0.6,
            "heath": soil in ("podzol", "peat")}
