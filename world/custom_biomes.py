"""Biomes an author defines: a name, a colour, a map symbol and a climate.

An author's biome is a row of the one biome table (world/biomes.py), not a
layer beside it. ``BIOMES`` reserves ``MAX_CUSTOM_BIOMES`` slots at its end,
``custom_1`` onwards, so every reader that names, colours or counts a biome
by its saved number -- every biome map and key, the cell inspector, dossiers,
the Compendium, atlas legends and exports -- reads an author's biome the way
it reads tundra. A world's config (``custom_biomes``) says what each slot
holds; `install` writes those names and colours into the table's slot rows
and points each slot at the generated biome it behaves like (its *host*:
broadleaf forest, grassland, desert and so on), so the readers that ask what
ground is like -- travel, settlements, the illustrated map's trees, city
ground -- treat it as that.

The classifier assigns a cell to an author's biome where the cell's climate
falls inside the biome's envelope (`assign`): annual, warmest and coldest
temperature, rain, how seasonal the rain is, height, and how wet the soil
stays (the share of the year's evaporative demand it meets). ``priority``
orders an author's biomes among themselves (the higher wins where two
envelopes overlap); ``replaces`` limits which generated biomes it may take
(empty takes any land). Open water, lakes and salt pans are never taken.

The table is the process's, so it holds one world's biomes at a time: the
world a route opens (studio_routes/request.py), the config a build runs
with, or the saved config a job loads. A world with no biomes of its own
leaves every slot at its placeholder, and nothing is classified into one.
"""

from __future__ import annotations

import json
import os
import re
import threading
from typing import Any, Callable, Dict, Iterable, List, Mapping, Optional, Tuple

import numpy as np

MAX_CUSTOM_BIOMES = 12
SLOT_KEYS = tuple(f"custom_{number}" for number in range(1, MAX_CUSTOM_BIOMES + 1))
NAME_MAX = 40
DESCRIPTION_MAX = 400

#: The placeholder each empty slot keeps: a name an author never sees on a
#: map (nothing is classified into an empty slot) and a neutral swatch.
PLACEHOLDER_NAMES = tuple(f"Your biome {number}" for number in range(1, MAX_CUSTOM_BIOMES + 1))
PLACEHOLDER_COLOUR = (128, 128, 128)

#: What grows in an author's biome. Each kind names the generated biome it
#: behaves like wherever a reader asks what ground is like (its host), and
#: how much of the canopy the climate would grow it keeps.
KINDS: Dict[str, Tuple[str, float]] = {
    "broadleaf_forest": ("temperate_forest", 1.0),
    "conifer_forest": ("taiga", 1.0),
    "rainforest": ("tropical_rain", 1.0),
    "woodland": ("mediterranean", 0.55),
    "shrubland": ("semi_arid", 0.25),
    "grassland": ("temperate_grass", 0.12),
    "desert": ("hot_desert", 0.03),
    "tundra": ("tundra", 0.08),
    "wetland": ("marsh", 0.35),
    "bare_rock": ("alpine", 0.0),
    "ice": ("ice_cap", 0.0),
}
DEFAULT_KIND = "grassland"

#: The map symbol an author's biome is drawn with in keys and on the
#: illustrated map's stamps.
SYMBOLS = ("none", "broadleaf", "conifer", "palm", "grass", "shrub", "reed",
           "dune", "rock", "snow", "mushroom", "crystal", "flower", "bone")

#: The climate an envelope can bound, each with the range a bound may take.
ENVELOPE: Dict[str, Tuple[float, float]] = {
    "temp_mean_c": (-60.0, 50.0),
    "temp_warmest_c": (-60.0, 60.0),
    "temp_coldest_c": (-80.0, 50.0),
    "rain_mm": (0.0, 12000.0),
    "seasonality": (0.0, 1.0),
    "elevation_m": (-500.0, 10000.0),
    "wetness": (0.0, 1.0),
}

#: The generated biomes a ``replaces`` family names.
FAMILIES: Dict[str, Tuple[str, ...]] = {
    "forest": ("taiga", "temperate_forest", "temperate_rain", "mediterranean",
               "monsoon_forest", "tropical_rain", "swamp", "mangrove"),
    "grassland": ("cold_steppe", "temperate_grass", "savanna", "semi_arid",
                  "tall_grass_prairie", "short_grass_prairie",
                  "flooded_grassland", "montane_grassland"),
    "desert": ("hot_desert", "cold_desert", "polar_desert", "sand_dunes", "semi_arid"),
    "cold": ("tundra", "polar_desert", "ice_cap", "alpine"),
    "wetland": ("marsh", "swamp", "bog", "salt_marsh", "mangrove", "flooded_grassland"),
}

PRIORITY_RANGE = (1, 9)
DEFAULT_PRIORITY = 5
_HEX = re.compile(r"^#?([0-9a-fA-F]{6})$")


def _hex_colour(value: Any) -> Optional[str]:
    match = _HEX.match(str(value or "").strip())
    return "#" + match.group(1).lower() if match else None


def rgb(colour: str) -> Tuple[int, int, int]:
    text = (_hex_colour(colour) or "#808080")[1:]
    return tuple(int(text[i:i + 2], 16) for i in (0, 2, 4))


def _bound(value: Any, lo: float, hi: float) -> Optional[float]:
    if value is None or value == "" or isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if not np.isfinite(number):
        return None
    return float(min(max(number, lo), hi))


def _envelope(raw: Any) -> Dict[str, Dict[str, Optional[float]]]:
    out = {}
    raw = raw if isinstance(raw, Mapping) else {}
    for name, (lo, hi) in ENVELOPE.items():
        given = raw.get(name)
        given = given if isinstance(given, Mapping) else {}
        low = _bound(given.get("min"), lo, hi)
        high = _bound(given.get("max"), lo, hi)
        if low is not None and high is not None and low > high:
            low, high = high, low
        if low is not None or high is not None:
            out[name] = {"min": low, "max": high}
    return out


def normalise(raw: Any) -> List[Dict[str, Any]]:
    """An author's biomes as the config keeps them, or [] for nothing usable.

    Each keeps its slot (``id``) across edits, so renaming or recolouring a
    biome never moves it to another saved number; one without a slot, or
    whose slot another already holds, takes the first free one. Anything
    past ``MAX_CUSTOM_BIOMES``, nameless, or not an object is dropped.
    """
    if isinstance(raw, str):
        try:
            raw = json.loads(raw) if raw.strip() else []
        except ValueError:
            return []
    if not isinstance(raw, (list, tuple)):
        return []
    rows = []
    taken = set()
    for item in raw:
        if not isinstance(item, Mapping):
            continue
        name = re.sub(r"\s+", " ", str(item.get("name") or "")).strip()[:NAME_MAX]
        if not name:
            continue
        slot = str(item.get("id") or "")
        if slot not in SLOT_KEYS or slot in taken:
            slot = ""
        else:
            taken.add(slot)
        kind = str(item.get("kind") or DEFAULT_KIND)
        symbol = str(item.get("symbol") or "none")
        try:
            priority = int(item.get("priority", DEFAULT_PRIORITY))
        except (TypeError, ValueError):
            priority = DEFAULT_PRIORITY
        replaces = item.get("replaces")
        replaces = [str(family) for family in replaces
                    if str(family) in FAMILIES] if isinstance(replaces, (list, tuple)) else []
        rows.append({
            "id": slot,
            "name": name,
            "colour": _hex_colour(item.get("colour") or item.get("color")) or "#808080",
            "symbol": symbol if symbol in SYMBOLS else "none",
            "kind": kind if kind in KINDS else DEFAULT_KIND,
            "priority": min(max(priority, PRIORITY_RANGE[0]), PRIORITY_RANGE[1]),
            "replaces": sorted(set(replaces), key=list(FAMILIES).index),
            "envelope": _envelope(item.get("envelope")),
            "description": re.sub(r"\s+", " ", str(item.get("description") or "")).strip()[:DESCRIPTION_MAX],
        })
        if len(rows) == MAX_CUSTOM_BIOMES:
            break
    free = [key for key in SLOT_KEYS if key not in taken]
    for row in rows:
        if not row["id"]:
            row["id"] = free.pop(0)
    return rows


def from_config(cfg: Any) -> List[Dict[str, Any]]:
    return normalise(getattr(cfg, "custom_biomes", ()) or ())


# ---- the biome table's slot rows ---------------------------------------

_LOCK = threading.RLock()
_ACTIVE: Tuple[Dict[str, Any], ...] = ()
_FINGERPRINT = ""
_LISTENERS: List[Callable[[], None]] = []


def on_install(listener: Callable[[], None]) -> None:
    """Call ``listener`` now and whenever the slots change: a module that
    keeps its own per-biome table (world/map_illustration.py) copies each
    slot's row from its host there."""
    with _LOCK:
        _LISTENERS.append(listener)
        listener()


def active() -> Tuple[Dict[str, Any], ...]:
    """The biomes the table holds now."""
    return _ACTIVE


def install(specs: Iterable[Mapping[str, Any]]) -> bool:
    """Write an author's biomes into the table's slot rows; True if it changed.

    Empty slots go back to their placeholders, so a world without biomes of
    its own never shows another world's names.
    """
    global _ACTIVE, _FINGERPRINT
    rows = normalise(list(specs or ()))
    fingerprint = json.dumps(rows, sort_keys=True)
    with _LOCK:
        if fingerprint == _FINGERPRINT:
            return False
        from . import biomes as table
        by_slot = {row["id"]: row for row in rows}
        for number, key in enumerate(SLOT_KEYS):
            index = table.BIOME_INDEX[key]
            row = by_slot.get(key)
            if row is None:
                name, colour, host = PLACEHOLDER_NAMES[number], PLACEHOLDER_COLOUR, key
            else:
                name, colour, host = row["name"], rgb(row["colour"]), KINDS[row["kind"]][0]
            table.BIOMES[index] = (key, name, tuple(colour))
            table.BIOME_NAMES[index] = name
            table.BIOME_COLORS[index] = colour
            table.BIOME_HOSTS[index] = table.BIOME_INDEX[host]
        _ACTIVE = tuple(rows)
        _FINGERPRINT = fingerprint
        for listener in list(_LISTENERS):
            listener()
    _refresh_vocabulary()
    return True


def _refresh_vocabulary() -> None:
    """The Terran vocabulary's traits and trade goods for each slot are its
    host's (world/biome_traits.py), so travel and settlements read an
    author's forest as forest."""
    from . import biome_traits
    from . import biomes as table
    vocabulary = biome_traits._REGISTRY.get(biome_traits.TERRAN_VOCABULARY)
    if vocabulary is None:
        return
    for key in SLOT_KEYS:
        index = table.BIOME_INDEX[key]
        if index >= len(vocabulary.keys):
            continue
        host = table.BIOMES[int(table.BIOME_HOSTS[index])][0]
        vocabulary.labels[index] = table.BIOME_NAMES[index]
        vocabulary.traits[key] = dict(vocabulary.traits.get(host) or {
            trait: 0.0 for trait in biome_traits.TRAITS})
        goods = biome_traits.TERRAN_TRADE_GOODS.get(host)
        if host != key and goods:
            vocabulary.trade_goods[key] = goods
        else:
            vocabulary.trade_goods.pop(key, None)


def install_config(cfg: Any) -> bool:
    return install(from_config(cfg))


_WORLD_CACHE: Dict[str, Tuple[int, Tuple[Dict[str, Any], ...]]] = {}


def world_specs(world_dir: str) -> Tuple[Dict[str, Any], ...]:
    """The biomes a saved world's config holds, read once per file change."""
    path = os.path.join(world_dir, "world_config.json")
    try:
        stamp = os.stat(path).st_mtime_ns
    except OSError:
        return ()
    held = _WORLD_CACHE.get(path)
    if held is not None and held[0] == stamp:
        return held[1]
    try:
        with open(path, encoding="utf-8") as handle:
            saved = json.load(handle)
    except (OSError, ValueError):
        saved = {}
    specs = tuple(normalise(saved.get("custom_biomes") if isinstance(saved, dict) else ()))
    _WORLD_CACHE[path] = (stamp, specs)
    return specs


def use_world(world_dir: Optional[str]) -> bool:
    """Put a saved world's biomes in the table before anything reads it."""
    if not world_dir:
        return False
    return install(world_specs(world_dir))


# ---- reading the table --------------------------------------------------

def slot_ids() -> Tuple[int, ...]:
    from .biomes import BIOME_INDEX
    return tuple(BIOME_INDEX[key] for key in SLOT_KEYS)


def unused_ids() -> frozenset:
    """Saved numbers of the slots no biome of the world's holds: readers that
    list every biome (keys, choices, roll tables) leave these out."""
    from .biomes import BIOME_INDEX
    used = {row["id"] for row in _ACTIVE}
    return frozenset(BIOME_INDEX[key] for key in SLOT_KEYS if key not in used)


def listed(index: int) -> bool:
    """Whether a biome number belongs in a list of every biome."""
    return int(index) not in unused_ids()


def spec_for(index: int) -> Optional[Dict[str, Any]]:
    """The author's record for a biome number, or None for a generated one."""
    from .biomes import BIOMES
    if not 0 <= int(index) < len(BIOMES):
        return None
    key = BIOMES[int(index)][0]
    return next((row for row in _ACTIVE if row["id"] == key), None)


def host_ids(biome_id: Any) -> np.ndarray:
    """Each cell's biome number with an author's biome read as its host."""
    from .biomes import BIOME_HOSTS
    ids = np.asarray(biome_id)
    clipped = np.clip(ids.astype(np.int64), 0, len(BIOME_HOSTS) - 1)
    return np.where((ids >= 0) & (ids < len(BIOME_HOSTS)), BIOME_HOSTS[clipped], ids).astype(ids.dtype)


def host_key(key: str) -> str:
    """A biome key with an author's biome read as its host's key."""
    from .biomes import BIOME_HOSTS, BIOME_INDEX, BIOMES
    index = BIOME_INDEX.get(key)
    if index is None:
        return key
    return BIOMES[int(BIOME_HOSTS[index])][0]


#: How each kind reads in a sentence.
KIND_WORDS = {
    "broadleaf_forest": "broadleaf forest", "conifer_forest": "conifer forest",
    "rainforest": "rainforest", "woodland": "open woodland", "shrubland": "shrubland",
    "grassland": "grassland", "desert": "desert", "tundra": "tundra",
    "wetland": "wetland", "bare_rock": "bare rock", "ice": "ice",
}

#: Each envelope bound in a sentence, with its unit.
_ENVELOPE_WORDS = {
    "temp_mean_c": ("a mean year of {low} to {high} °C", "a mean year above {low} °C",
                    "a mean year below {high} °C"),
    "temp_warmest_c": ("a warmest month of {low} to {high} °C", "a warmest month above {low} °C",
                       "a warmest month below {high} °C"),
    "temp_coldest_c": ("a coldest month of {low} to {high} °C", "a coldest month above {low} °C",
                       "a coldest month below {high} °C"),
    "rain_mm": ("{low} to {high} mm of rain a year", "more than {low} mm of rain a year",
                "less than {high} mm of rain a year"),
    "seasonality": ("rain {low} to {high} seasonal", "rain at least {low} seasonal",
                    "rain at most {high} seasonal"),
    "elevation_m": ("ground {low} to {high} m high", "ground above {low} m",
                    "ground below {high} m"),
    "wetness": ("soil {low} to {high} wet", "soil at least {low} wet", "soil at most {high} wet"),
}


def _figure(name: str, value: float) -> str:
    if name in ("seasonality", "wetness"):
        return f"{round(100 * value)}%"
    return f"{value:,.0f}"


def envelope_words(envelope: Mapping[str, Mapping[str, Optional[float]]]) -> List[Any]:
    """Each bound an envelope sets, as a translatable phrase."""
    from .ui_text import Text
    out = []
    for name, (both, above, below) in _ENVELOPE_WORDS.items():
        bounds = (envelope or {}).get(name) or {}
        low, high = bounds.get("min"), bounds.get("max")
        if low is not None and high is not None:
            out.append(Text(both, low=_figure(name, low), high=_figure(name, high)))
        elif low is not None:
            out.append(Text(above, low=_figure(name, low)))
        elif high is not None:
            out.append(Text(below, high=_figure(name, high)))
    return out


def reading(index: int) -> Optional[Dict[str, Any]]:
    """What the cell inspector and a biome's dossier say of an author's
    biome: what it is, the climate it was drawn in, and the author's words."""
    from .ui_text import Joined, Text
    spec = spec_for(index)
    if spec is None:
        return None
    bounds = envelope_words(spec["envelope"])
    kind = Text(KIND_WORDS[spec["kind"]])
    if bounds:
        why = Text("{name} is a biome of your own, {kind}, drawn where the climate has {bounds}.",
                   name=spec["name"], kind=kind, bounds=Joined(bounds, ", "))
    else:
        why = Text("{name} is a biome of your own, {kind}, drawn wherever it may replace the generated biomes.",
                   name=spec["name"], kind=kind)
    return {"kind": spec["id"], "name": spec["name"], "why": why,
            "description": spec["description"], "symbol": spec["symbol"],
            "colour": spec["colour"]}


def host_name(name: str) -> str:
    """A biome's name with an author's biome read as its host's name, for
    readers that go by the words (a city plan's arid or cold ground)."""
    from .biomes import BIOME_HOSTS, BIOME_INDEX, BIOME_NAMES
    for row in _ACTIVE:
        if row["name"] == name:
            return BIOME_NAMES[int(BIOME_HOSTS[BIOME_INDEX[row["id"]]])]
    return name


# ---- the classifier's step ----------------------------------------------

def envelope_mask(envelope: Mapping[str, Mapping[str, Optional[float]]],
                  fields: Mapping[str, np.ndarray], shape) -> np.ndarray:
    """Cells whose climate lies inside every bound an envelope sets."""
    inside = np.ones(shape, dtype=bool)
    for name, bounds in (envelope or {}).items():
        value = fields.get(name)
        if value is None:
            continue
        value = np.asarray(value, dtype=float)
        if bounds.get("min") is not None:
            inside &= value >= float(bounds["min"])
        if bounds.get("max") is not None:
            inside &= value <= float(bounds["max"])
    return inside


def assign(out: np.ndarray, mutable: np.ndarray, specs: Iterable[Mapping[str, Any]],
           fields: Mapping[str, np.ndarray]) -> Tuple[np.ndarray, np.ndarray]:
    """Author's biomes over the generated ones, and each cell's canopy share.

    ``fields`` holds the climate an envelope reads, by `ENVELOPE` name.
    A biome takes the ``mutable`` cells inside its envelope whose generated
    biome its ``replaces`` families allow, the higher ``priority`` winning
    where two overlap (the later in the list on a tie). The second array is
    the share of the climate's canopy each cell keeps (1 where nothing
    changed).
    """
    from .biomes import BIOME_INDEX
    base = np.asarray(out, dtype=np.int16)
    result = base.copy()
    canopy = np.ones(base.shape, dtype=float)
    rows = [row for row in normalise(list(specs or ()))]
    if not rows:
        return result, canopy
    mutable = np.asarray(mutable, dtype=bool)
    order = sorted(range(len(rows)), key=lambda i: (rows[i]["priority"], i))
    for i in order:
        row = rows[i]
        cells = mutable & envelope_mask(row["envelope"], fields, base.shape)
        if row["replaces"]:
            allowed = [BIOME_INDEX[key] for family in row["replaces"]
                       for key in FAMILIES[family] if key in BIOME_INDEX]
            cells &= np.isin(base, allowed)
        if not cells.any():
            continue
        result[cells] = BIOME_INDEX[row["id"]]
        canopy[cells] = KINDS[row["kind"]][1]
    return result, canopy


def coverage(biome_id: np.ndarray, land: Optional[np.ndarray] = None,
             area: Optional[np.ndarray] = None) -> List[Dict[str, Any]]:
    """How much ground each of the world's biomes took, for the editor."""
    from .biomes import BIOME_INDEX
    ids = np.asarray(biome_id)
    held = np.ones(ids.shape, dtype=bool) if land is None else np.asarray(land, dtype=bool)
    weights = np.ones(ids.shape, dtype=float) if area is None else np.broadcast_to(
        np.asarray(area, dtype=float), ids.shape)
    total = float(weights[held].sum()) or 1.0
    out = []
    for row in _ACTIVE:
        cells = held & (ids == BIOME_INDEX[row["id"]])
        out.append({"id": row["id"], "name": row["name"],
                    "cells": int(cells.sum()),
                    "land_share": round(float(weights[cells].sum()) / total, 4)})
    return out


# ---- a saved world's rules and biomes -------------------------------------

def _setting_label(name: str) -> str:
    """A rule's name as the Advanced sheet shows it."""
    from .config import CONFIG
    from .setting_help import option_label, unit_for
    return option_label(name, unit_for(name, getattr(CONFIG, name)))


def rules_reading(world_dir: str) -> Dict[str, Any]:
    """A saved world's rules (world/config.py RULE_FIELDS), Earth's, and its
    own biomes with the ground each took, for the rules panel."""
    from .config import CONFIG, LIMITS, RULE_FIELDS, load_saved_config
    from .manifest import read_json
    saved = read_json(os.path.join(world_dir, "world_config.json"), {}) or {}
    cfg, _report = load_saved_config(saved)
    covered: List[Dict[str, Any]] = []
    path = os.path.join(world_dir, "world_data.npz")
    if os.path.exists(path) and active():
        try:
            with np.load(path, allow_pickle=False) as data:
                if "biome_id" in data.files:
                    land = data["land"] if "land" in data.files else None
                    covered = coverage(data["biome_id"], land)
        except (OSError, ValueError, KeyError):
            covered = []
    return {
        "rules": {name: getattr(cfg, name) for name in RULE_FIELDS},
        "earth": {name: getattr(CONFIG, name) for name in RULE_FIELDS},
        "limits": {name: list(LIMITS[name]) for name in RULE_FIELDS if name in LIMITS},
        "labels": {name: _setting_label(name) for name in RULE_FIELDS},
        "custom_biomes": [dict(row) for row in from_config(cfg)],
        "coverage": covered,
        "max_custom_biomes": MAX_CUSTOM_BIOMES,
    }


def rules_plan(world_dir: str, rules: Any, custom: Any) -> Dict[str, Any]:
    """The settings applying these rules and biomes to a saved world writes.

    ``rules`` is ``{field: value}`` over RULE_FIELDS (anything else is
    refused); ``custom`` the whole list of the world's own biomes, or None
    to keep them. ValueError when nothing would change.
    """
    from .config import RULE_FIELDS, _coerce_config_value, clamp_field, load_saved_config
    from .manifest import read_json
    from .ui_text import Text
    saved = read_json(os.path.join(world_dir, "world_config.json"), {}) or {}
    if not saved:
        raise ValueError(Text("This world has no saved configuration to rebuild from"))
    cfg, _report = load_saved_config(saved)
    fields: Dict[str, Any] = {}
    rules = rules if isinstance(rules, Mapping) else {}
    unknown = sorted(str(name) for name in rules if name not in RULE_FIELDS)
    if unknown:
        raise ValueError(Text("These are not rules of the world: {names}", names=", ".join(unknown)))
    for name, raw in rules.items():
        value, _clamped = clamp_field(name, _coerce_config_value(name, raw, getattr(cfg, name)))
        if value != getattr(cfg, name):
            fields[name] = value
    if custom is not None:
        rows = normalise(custom)
        if rows != from_config(cfg):
            fields["custom_biomes"] = rows
    if not fields:
        raise ValueError(Text("These rules and biomes are already the world’s."))
    return {"fields": fields, "changed": sorted(fields)}
