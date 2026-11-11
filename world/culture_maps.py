"""Language and faith maps, read from the realms a world already has.

**Languages.** Every realm names its places in one tongue family
(``world_summary.json`` ``names.languages``, keyed C1, C2 ... by realm), so
the language map paints each realm in its family's colour and the key lists
each family with its flavour. Where the world saved how far each realm had
grown to take its ground (``realm_growth_km``), speech is held strongest
near the seat and thins towards the realm's far edge; there, at a frontier
with a realm of another family, the two blend into a band of mixed speech.
A world without that field gets clean borders: nothing else says where a
frontier's speech would mix.

**Faiths.** A generated world does not invent religions: its lore asks, for
its leading realms, whether they keep a public faith ("Faith question for
...", world/lore.py). The faith map paints each such realm under the lore's
own name for that faith -- the question's, until the author writes one --
and every other realm as having no faith in the lore yet. An imported map's
faiths name the realms that follow them, and are painted across all of them.

Unclaimed land is left unpainted on both.
"""

from __future__ import annotations

import colorsys
from functools import lru_cache
import os
import re
import zlib
from typing import Any, Dict, List, Mapping, Optional, Tuple

import numpy as np

from .freshness import input_stamp
from .manifest import load_json, saved_world_stamp

#: A colour for each of the six built-in families; a tongue gets one from
#: its id.
FAMILY_COLOURS = {
    "vahlen": (84, 128, 176), "aeloria": (120, 182, 150), "qadir": (214, 160, 84),
    "shen": (196, 92, 92), "motu": (72, 168, 186), "khorash": (124, 96, 140),
}
NO_FAITH_COLOUR = (224, 216, 194)
#: Faith colours in the order the lore lists them (an imported faith keeps
#: the colour its map gave it).
FAITH_COLOURS = ((146, 108, 188), (64, 150, 148), (198, 104, 118), (206, 160, 66),
                 (96, 132, 198), (132, 168, 84), (176, 120, 72), (118, 96, 150))
#: How far a frontier's mixed speech reaches either side (km).
FRONTIER_KM = 160.0
#: The share of a realm's reach beyond which its own speech starts to thin,
#: and the least hold it keeps at its very edge.
HOLD_FROM = 0.55
HOLD_EDGE = 0.35


def _json(path: str) -> Any:
    try:
        return load_json(path)
    except (OSError, ValueError):
        return None


def _hashed_colour(key: str) -> Tuple[int, int, int]:
    hue = (zlib.crc32(key.encode("utf-8")) % 360) / 360.0
    red, green, blue = colorsys.hsv_to_rgb(hue, 0.5, 0.78)
    return (int(round(red * 255)), int(round(green * 255)), int(round(blue * 255)))


def family_flavour(key: str, spec: Mapping[str, Any]) -> str:
    """A family's flavour in a few words: a built-in family's own first line
    ("Northern"), a tongue's inspirations ("Norse and Latin")."""
    blurb = str(spec.get("blurb") or "")
    inspired = re.search(r"inspired by (.+?)\.", blurb)
    if inspired:
        return inspired.group(1)
    first = blurb.split(".")[0].strip()
    return first[:1].lower() + first[1:] if first else ""


def _realm_families(source) -> Dict[int, str]:
    summary = _json(source.path("world_summary.json")) or {}
    languages = (summary.get("names") or {}).get("languages") or {}
    out = {}
    for key, family in languages.items():
        match = re.fullmatch(r"C(\d+)", str(key))
        if match and family:
            out[int(match.group(1)) - 1] = str(family)
    return out


def _second_tongues(source, realm: np.ndarray, held: np.ndarray, frame) -> List[tuple]:
    """``(family, cells)`` for each nation the author gave a second language:
    the stretch of its ground its names were drawn in that language
    (world/realm_tongues.py), so the map shows the two peoples the names do."""
    from .realm_tongues import applied, owner_of
    summary = _json(source.path("world_summary.json")) or {}
    rows = applied(summary.get("names"))
    zones = [(key, spec) for key, spec in rows.items()
             if spec.get("also") and isinstance(spec.get("zone"), Mapping)]
    if not zones:
        return []
    radius_km = float((_json(source.path("world_config.json")) or {}).get("radius_km") or 6371.0)
    lat = np.radians(np.asarray(frame.lat_deg, dtype=float))
    lon = np.radians(np.asarray(frame.lon_deg, dtype=float))
    if lat.ndim == 1 and lon.ndim == 1:
        lat, lon = np.meshgrid(lat, lon, indexing="ij")
    lat, lon = np.broadcast_to(lat, realm.shape), np.broadcast_to(lon, realm.shape)
    out = []
    for key, spec in zones:
        owner = owner_of(key)
        mine = held & (realm == owner)
        if owner is None or not mine.any():
            continue
        try:
            zlat, zlon = np.radians(float(spec["zone"]["lat"])), np.radians(float(spec["zone"]["lon"]))
            reach = float(spec["zone"]["km"]) / radius_km
        except (KeyError, TypeError, ValueError):
            continue
        cosine = (np.sin(lat) * np.sin(zlat)
                  + np.cos(lat) * np.cos(zlat) * np.cos(lon - zlon))
        out.append((str(spec["also"]), mine & (cosine >= np.cos(reach))))
    return out


def _blur(field: np.ndarray, radius: int, frame) -> np.ndarray:
    """Box mean over (2r+1) cells, wrapping east-west where the frame does."""
    import cv2
    if radius < 1:
        return field.astype(np.float32)
    padded = frame.pad_x(field, radius)
    out = cv2.blur(padded.astype(np.float32), (2 * radius + 1, 2 * radius + 1),
                   borderType=cv2.BORDER_REPLICATE)
    return out[:, radius:-radius]


def language_regions(world_dir: str) -> Optional[Dict[str, Any]]:
    """``{"categories": [...], "weights": float32 (F, H, W), "blended": bool}``
    or None when the world has no realms with a family."""
    real = os.path.realpath(world_dir)
    return _languages_cached(real, saved_world_stamp(real) + input_stamp(
        real, ("world_summary.json", "world_brief.json")))


@lru_cache(maxsize=4)
def _languages_cached(world_dir: str, stamp: tuple):
    del stamp
    from .field_source import WorldFieldSource
    return language_regions_from(WorldFieldSource(world_dir))


def language_regions_from(source) -> Optional[Dict[str, Any]]:
    """``language_regions`` for any field source; tongues, names and realm
    families are the source's world's."""
    families = _realm_families(source)
    if not families:
        return None
    data = source.fields(("realm", "land", "realm_growth_km"))
    if "realm" not in data.files:
        return None
    realm = np.asarray(data["realm"], dtype=np.int32)
    land = np.asarray(data["land"], dtype=bool)
    growth = (np.asarray(data["realm_growth_km"], dtype=np.float32)
              if "realm_growth_km" in data.files else None)
    from .names import family_label, family_order, family_specs, installed_tongues
    try:
        from .tongues import specs_from_world_dir
        specs = specs_from_world_dir(source.world_dir)
    except (OSError, ValueError, TypeError, ImportError):
        specs = {}
    held = land & (realm >= 0)
    zones = _second_tongues(source, realm, held, data.frame)
    present = sorted({families[r] for r in np.unique(realm[held]).tolist() if r in families}
                     | {family for family, _mask in zones})
    if not present:
        return None
    with installed_tongues(specs):
        order = [key for key in family_order() if key in present] \
            + [key for key in present if key not in family_order()]
        all_specs = family_specs()
        categories = []
        for value, key in enumerate(order, 1):
            spec = all_specs.get(key) or {}
            flavour = family_flavour(key, spec)
            label = family_label(key) + (f" · {flavour}" if flavour else "")
            categories.append({"key": f"family_{key}", "family": key, "label": label,
                               "color": FAMILY_COLOURS.get(key) or _hashed_colour(key),
                               "value": value})
    index = {row["family"]: row["value"] for row in categories}
    lookup = np.zeros(int(realm.max()) + 2 if realm.size else 1, dtype=np.int16)
    for r, family in families.items():
        if 0 <= r < lookup.size - 1 and family in index:
            lookup[r] = index[family]
    family_grid = np.where(held, lookup[np.clip(realm, 0, lookup.size - 2)], 0).astype(np.int16)
    for family, mask in zones:
        if family in index:
            family_grid[mask] = index[family]
    weights = np.stack([(family_grid == row["value"]).astype(np.float32) for row in categories])
    blended = growth is not None and bool((growth[held] > 0).any())
    if blended:
        # A realm's hold thins over the far part of its reach (its own 95th
        # percentile of growth, so a small realm is judged by its own size).
        rows = land.shape[0]
        radius_km = float((_json(source.path("world_config.json")) or {})
                          .get("radius_km") or 6371.0)
        cell_km = np.pi * radius_km / rows
        reach = np.zeros(lookup.size, dtype=np.float32)
        for r in np.unique(realm[held]).tolist():
            values = growth[held & (realm == r)]
            values = values[values >= 0]
            reach[r] = float(np.percentile(values, 95)) if values.size else 0.0
        own = reach[np.clip(realm, 0, lookup.size - 1)]
        share = np.where(own > 0, growth / np.maximum(own, 1e-6), 0.0)
        t = np.clip((share - HOLD_FROM) / (1.0 - HOLD_FROM), 0.0, 1.0)
        hold = np.where(held, 1.0 - (1.0 - HOLD_EDGE) * t * t * (3.0 - 2.0 * t), 1.0)
        radius = max(1, int(round(FRONTIER_KM / cell_km)))
        spread = np.stack([_blur(layer, radius, data.frame) for layer in weights])
        total = spread.sum(axis=0)
        spread = np.where(total > 0, spread / np.maximum(total, 1e-6), 0.0)
        weights = np.where(held, hold * weights + (1.0 - hold) * spread, 0.0).astype(np.float32)
    return {"categories": categories, "weights": weights, "family_grid": family_grid,
            "blended": blended}


def _faith_realms(record: Mapping[str, Any], by_name: Mapping[str, int],
                  by_id: Mapping[str, int]) -> List[int]:
    ids = [by_id[str(v)] for v in record.get("follower_realm_ids") or [] if str(v) in by_id]
    if ids:
        return ids
    for key in ("realm_id", "realm"):
        value = record.get(key)
        if value is not None and str(value) in by_id:
            return [by_id[str(value)]]
        if value is not None and str(value).casefold() in by_name:
            return [by_name[str(value).casefold()]]
    # A generated faith question names its realm.
    for text, pattern in ((record.get("name"), r"^Faith question for (.+)$"),
                          (record.get("author_question"), r"^Does (.+?) recognise ")):
        match = re.match(pattern, str(text or ""))
        if match and match.group(1).casefold() in by_name:
            return [by_name[match.group(1).casefold()]]
    return []


def faith_label(record: Mapping[str, Any]) -> str:
    """A faith's name on the map and in its key. A faith question names its
    realm; until the author writes the faith, the key says whose it is and
    that it is not yet written."""
    name = str(record.get("name") or "Unnamed faith")
    asked = re.match(r"^Faith question for (.+)$", name)
    return f"{asked.group(1)} · unwritten" if asked else name


def faith_regions(world_dir: str) -> Optional[Dict[str, Any]]:
    """``{"categories": [...], "grid": int16 (H, W), "written": int}`` or None
    when the world has no realms or no faiths in its lore."""
    real = os.path.realpath(world_dir)
    return _faiths_cached(real, saved_world_stamp(real) + input_stamp(
        real, ("world_lore.json", "world_summary.json")))


@lru_cache(maxsize=4)
def _faiths_cached(world_dir: str, stamp: tuple):
    del stamp
    from .field_source import WorldFieldSource
    return faith_regions_from(WorldFieldSource(world_dir))


def faith_regions_from(source) -> Optional[Dict[str, Any]]:
    """``faith_regions`` for any field source; the lore is its world's."""
    lore = _json(source.path("world_lore.json")) or {}
    religions = [row for row in lore.get("religions") or [] if isinstance(row, Mapping)]
    if not religions:
        return None
    data = source.fields(("realm", "land"))
    if "realm" not in data.files:
        return None
    realm = np.asarray(data["realm"], dtype=np.int32)
    land = np.asarray(data["land"], dtype=bool)
    held = land & (realm >= 0)
    if not held.any():
        return None
    summary = _json(source.path("world_summary.json")) or {}
    names = (summary.get("names") or {}).get("realms") or {}
    by_name, by_id = {}, {}
    for key, name in names.items():
        match = re.fullmatch(r"C(\d+)", str(key))
        if match:
            number = int(match.group(1))
            by_name[str(name).casefold()] = number - 1
            by_id[f"realm_{number}"] = number - 1
    for row in lore.get("realms") or []:
        match = re.fullmatch(r"realm_(\d+)", str(row.get("id") or ""))
        if match and row.get("name"):
            by_name.setdefault(str(row["name"]).casefold(), int(match.group(1)) - 1)
            by_id.setdefault(str(row["id"]), int(match.group(1)) - 1)
    lookup = np.zeros(int(realm.max()) + 2, dtype=np.int16)
    categories = []
    for record in religions:
        realms = [r for r in _faith_realms(record, by_name, by_id) if 0 <= r < lookup.size - 1]
        realms = [r for r in realms if lookup[r] == 0]
        if not realms:
            continue
        value = len(categories) + 1
        lookup[realms] = value
        name = str(record.get("name") or "Unnamed faith")
        label = faith_label(record)
        colour = record.get("colour") if isinstance(record.get("colour"), str) \
            and re.fullmatch(r"#[0-9a-fA-F]{6}", record.get("colour")) \
            else FAITH_COLOURS[(value - 1) % len(FAITH_COLOURS)]
        categories.append({"key": f"faith_{value}", "label": label, "color": colour,
                           "value": value, "realms": len(realms),
                           "written": not name.startswith("Faith question")})
    if not categories:
        return None
    none_value = len(categories) + 1
    grid = np.where(held, lookup[np.clip(realm, 0, lookup.size - 2)], 0).astype(np.int16)
    unrecorded = held & (grid == 0)
    if unrecorded.any():
        grid[unrecorded] = none_value
        categories.append({"key": "no_faith", "label": "No faith in the lore yet",
                           "color": NO_FAITH_COLOUR, "value": none_value})
    return {"categories": categories, "grid": grid,
            "written": sum(1 for row in categories if row.get("written"))}


def _hex(colour) -> str:
    if isinstance(colour, str):
        return colour
    return "#" + "".join(f"{int(value):02x}" for value in colour)


def _traced(grid: np.ndarray, rows: List[Mapping[str, Any]], category: str,
            word: str) -> List[Dict[str, Any]]:
    from .realm_shapes import trace
    owners = {int(row["value"]): {"id": str(row["key"]), "name": str(row["label"])}
              for row in rows}
    colours = {str(row["key"]): _hex(row["color"]) for row in rows}
    out = []
    for shape in trace(grid, owners)["realms"]:
        rings = shape["rings"]
        largest = max(rings, key=len)
        out.append({
            "id": f"{category}_{shape['id']}", "name": shape["name"], "category": category,
            "colour": colours[shape["id"]], "rings": rings, "source": "generated",
            "summary": f"Where this {word} is held, by realm.",
            "centre": {"lat": round(sum(p[1] for p in largest) / len(largest), 3),
                       "lon": round(sum(p[0] for p in largest) / len(largest), 3)},
        })
    return out


def area_layers(world_dir: str) -> Dict[str, List[Dict[str, Any]]]:
    """The language and faith regions as filled areas for the map's Borders
    and places layers (world/lore_map.py): rings of [lon, lat] per family or
    faith, each with its colour and a centre for its name."""
    out: Dict[str, List[Dict[str, Any]]] = {"languages": [], "religions": []}
    try:
        languages = language_regions(world_dir)
        if languages:
            out["languages"] = _traced(languages["family_grid"], languages["categories"],
                                       "languages", "tongue")
        faiths = faith_regions(world_dir)
        if faiths:
            rows = [row for row in faiths["categories"] if row["key"] != "no_faith"]
            out["religions"] = _traced(faiths["grid"], rows, "religions", "faith")
    except (OSError, ValueError, KeyError, TypeError):
        return {"languages": [], "religions": []}
    return out
