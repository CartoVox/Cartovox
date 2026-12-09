"""A ruined or recovering home over a world that is already built.

The saved coasts, mountains, and climate stay in ``world_data.npz``. What
changes, and only when the author asks, is the picture and the places: an
ash palette, scorched or irradiated ground, dead seas, and each city kept
under its own name with its history as the past. A recovering home walks
the same climate back — wasteland, pioneer scrub, grass and forest, then
the world as it was saved — without a second build.

``home_fate.json`` is absent on an ordinary world. Every reader below
treats that absence as the saved arrays themselves.
"""

from __future__ import annotations

import os
from typing import Any, Mapping

import numpy as np

from .ui_text import Text, sidecars

FILE = "home_fate.json"
VERSION = 1
KINDS = ("ruined", "recovering")
EPOCHS = ("wasteland", "pioneer", "grass", "recovered")
DEFAULT_FALL = 0
DEFAULT_RETURN = 400
#: Bare peaks stay alpine instead of being painted as desert.
MOUNTAIN_M = 2800.0
ASH = "ash"
#: About this share of the scorched land is irradiated. The mask is a hash
#: of the world's seed and the cell, not the world RNG.
IRRADIATED_SHARE = 18
SCORCHED_RGB = (118.0, 108.0, 96.0)
IRRADIATED_RGB = (96.0, 114.0, 78.0)
DEAD_SEA_RGB = (58.0, 64.0, 62.0)
DEAD_WATER_RGB = (72.0, 76.0, 70.0)
_KEEP = ("ocean", "shelf", "reef", "lake", "salt_pan", "ice_cap",
         "polar_desert", "alpine", "built_ground")
_DESERT = ("hot_desert", "cold_desert", "sand_dunes", "semi_arid")
_EPOCH_YEARS = {"wasteland": 20, "pioneer": 80, "grass": 200}
_STORED = ("version", "kind", "epoch", "fall_year", "return_year",
           "palette_before", "source", "destination", "variant_of")


def _year(value: Any, default: int) -> int:
    try:
        number = int(value)
    except (TypeError, ValueError):
        return default
    return number if -10_000_000 <= number <= 10_000_000 else default


def load(world_dir: str) -> dict[str, Any] | None:
    """The sidecar, or None when this world was never ruined or set to recover."""
    path = os.path.join(world_dir, FILE)
    if not os.path.isfile(path):
        return None
    from .manifest import read_json
    data = read_json(path, None)
    if not isinstance(data, dict) or data.get("kind") not in KINDS:
        return None
    kind = str(data["kind"])
    epoch = "wasteland" if kind == "ruined" else str(data.get("epoch") or "pioneer")
    if epoch not in EPOCHS:
        epoch = "pioneer"
    source = data.get("source") if isinstance(data.get("source"), dict) else {}
    record = {
        "version": VERSION,
        "kind": kind,
        "epoch": epoch,
        "fall_year": _year(data.get("fall_year"), DEFAULT_FALL),
        "return_year": _year(data.get("return_year"), DEFAULT_RETURN),
        "palette_before": data.get("palette_before") if isinstance(data.get("palette_before"), str) else None,
        "source": {"world_id": source.get("world_id"), "name": source.get("name")},
        "destination": str(data.get("destination") or ""),
    }
    if isinstance(data.get("variant_of"), str) and data["variant_of"]:
        record["variant_of"] = data["variant_of"]
    return record


def stamp(world_dir: str):
    """Identity of the sidecar for a tile or a card, or None when there is none.

    An ordinary world must not gain a stamp entry from a file it does not have.
    """
    path = os.path.join(world_dir, FILE)
    if not os.path.isfile(path):
        return None
    from .freshness import stat_stamp
    return stat_stamp(path)


def years_since(record: Mapping[str, Any]) -> int:
    if record.get("kind") == "ruined":
        return 12
    epoch = str(record.get("epoch") or "pioneer")
    if epoch == "recovered":
        return max(0, int(record.get("return_year") or 0) - int(record.get("fall_year") or 0))
    return _EPOCH_YEARS.get(epoch, 20)


def chronicle_line(record: Mapping[str, Any]) -> Text:
    years = years_since(record)
    return Text("{years} years since the fall. The return is dated year {year}.",
                years=years, year=int(record.get("return_year") or DEFAULT_RETURN))


def public(record: Mapping[str, Any] | None) -> dict[str, Any]:
    """What the panel and the route say. Derived years are not stored."""
    if not record:
        return sidecars({
            "present": False,
            "kind": None,
            "epoch": None,
            "chronicle_line": Text("This world is still living."),
        })
    years = years_since(record)
    body = {
        "present": True,
        "kind": record["kind"],
        "epoch": record["epoch"],
        "fall_year": record["fall_year"],
        "return_year": record["return_year"],
        "years_since": years,
        "now_year": int(record["fall_year"]) + years,
        "chronicle_line": chronicle_line(record),
        "palette_before": record.get("palette_before"),
        "source": record.get("source") or {},
        "destination": record.get("destination") or "",
        "variant_of": record.get("variant_of"),
        "epochs": [row[0] for row in (
            ("wasteland", "Wasteland"), ("pioneer", "Pioneer scrub"),
            ("grass", "Grass and forest"), ("recovered", "Recovered"))],
    }
    return sidecars(body)


def _save(world_dir: str, record: Mapping[str, Any]) -> None:
    from .manifest import atomic_write_json
    stored = {key: record[key] for key in _STORED if key in record and record[key] is not None}
    stored["version"] = VERSION
    atomic_write_json(os.path.join(world_dir, FILE), stored)


def _seed(world_dir: str) -> int:
    from .manifest import read_json
    config = read_json(os.path.join(world_dir, "world_config.json"), {}) or {}
    if isinstance(config, dict) and isinstance(config.get("seed"), int) and not isinstance(config.get("seed"), bool):
        return int(config["seed"])
    manifest = read_json(os.path.join(world_dir, "world.json"), {}) or {}
    if isinstance(manifest, dict) and isinstance(manifest.get("seed"), int) and not isinstance(manifest.get("seed"), bool):
        return int(manifest["seed"])
    return 0


def _ids(keys: tuple[str, ...]) -> np.ndarray:
    from .biomes import BIOME_INDEX
    return np.array([BIOME_INDEX[key] for key in keys], dtype=np.int16)


def _irradiated(seed: int, rows: int, cols: int) -> np.ndarray:
    yy = np.arange(rows, dtype=np.uint32)[:, None]
    xx = np.arange(cols, dtype=np.uint32)[None, :]
    mixed = np.uint32(seed & 0xFFFFFFFF) ^ (yy * np.uint32(2246822519)) ^ (xx * np.uint32(3266489917))
    mixed = (mixed ^ (mixed >> np.uint32(16))) * np.uint32(0x7FEB352D)
    mixed = mixed ^ (mixed >> np.uint32(15))
    return (mixed % np.uint32(100)) < np.uint32(IRRADIATED_SHARE)


def _climate_pair(world_dir: str, shape: tuple[int, ...]):
    path = os.path.join(world_dir, "world_data.npz")
    if not os.path.isfile(path):
        return None, None
    with np.load(path, allow_pickle=False) as data:
        if "temp_warmest" not in data.files or "precip_annual" not in data.files:
            return None, None
        temp = np.asarray(data["temp_warmest"], dtype=np.float32)
        precip = np.asarray(data["precip_annual"], dtype=np.float32)
    if temp.shape != shape or precip.shape != shape:
        return None, None
    return temp, precip


def _compose(record, biome, canopy, land, elevation, temp, precip, seed: int):
    """Display arrays. The saved ones are not written. Recovered is the caller."""
    from .biomes import BIOME_INDEX
    epoch = record["epoch"]
    land = np.asarray(land, dtype=bool)
    elevation = np.asarray(elevation, dtype=np.float32)
    biome = np.asarray(biome)
    canopy = np.asarray(canopy, dtype=np.float32)
    keep = np.isin(biome, _ids(_KEEP))
    high = land & (elevation >= MOUNTAIN_M) & ~keep
    dry = precip < 300.0
    cold = temp < 8.0
    tropical = temp >= 26.0
    pioneer = np.where(
        cold, np.where(precip < 150.0, BIOME_INDEX["cold_desert"], BIOME_INDEX["tundra"]),
        np.where(dry, np.where(temp >= 18.0, BIOME_INDEX["semi_arid"], BIOME_INDEX["cold_desert"]),
                 np.where(tropical, BIOME_INDEX["savanna"], BIOME_INDEX["temperate_grass"])))
    if epoch == "grass":
        # The saved biome is the climax the climate already classified.
        # Canopy is still thin: the seas and the palette recover later.
        thinned = np.array(canopy, copy=True)
        thinned[land] = np.clip(canopy[land] * 0.65, 0.0, 1.0)
        return biome, thinned, None, False
    chosen = pioneer if epoch == "pioneer" else np.where(
        temp < 8.0, BIOME_INDEX["cold_desert"], BIOME_INDEX["hot_desert"])
    changed = land & ~keep & ~high
    out = np.array(biome, copy=True)
    out[changed] = np.asarray(chosen, dtype=out.dtype)[changed]
    out[high] = BIOME_INDEX["alpine"]
    cover = np.array(canopy, copy=True)
    if epoch == "wasteland":
        cover[changed | high] = 0.0
        stage = np.zeros(biome.shape, dtype=np.uint8)
        stage[changed] = 1
        stage[changed & _irradiated(seed, *biome.shape)] = 2
        return out, cover, stage, True
    cover[changed] = np.clip(np.maximum(canopy[changed] * 0.2, 0.08), 0.0, 1.0)
    cover[changed & np.isin(pioneer, _ids(_DESERT))] = np.clip(canopy[changed & np.isin(pioneer, _ids(_DESERT))] * 0.15, 0.0, 1.0)
    cover[high] = 0.0
    return out, cover, None, True


def shown(world_dir: str | None, biome, canopy, land, elevation, *,
          temp=None, precip=None):
    """Biome, canopy, scorched/irradiated stage, and whether the seas are dead.

    ``biome`` and ``canopy`` are the saved arrays. When the sidecar is absent,
    or the epoch is recovered, both come back as the same objects and the
    stage is None, so a living picture is unchanged.
    """
    if not world_dir:
        return biome, canopy, None, False
    record = load(world_dir)
    if record is None or record["epoch"] == "recovered":
        return biome, canopy, None, False
    shape = np.shape(biome)
    if temp is None or np.shape(temp) != shape or precip is None or np.shape(precip) != shape:
        temp, precip = _climate_pair(world_dir, shape)
    if temp is None:
        return biome, canopy, None, False
    return _compose(record, biome, canopy, land, elevation, temp, precip, _seed(world_dir))


def paint_stage(rgb, stage) -> None:
    """Scorched and irradiated ground, in place, before the sea is drawn."""
    if stage is None:
        return
    rgb[stage == 1] = SCORCHED_RGB
    rgb[stage == 2] = IRRADIATED_RGB


def paint_dead_water(rgb, land, lake, river) -> None:
    rgb[~land] = DEAD_SEA_RGB
    if lake is not None or river is not None:
        wet = np.zeros(land.shape, dtype=bool)
        if lake is not None:
            wet |= np.asarray(lake, dtype=bool)
        if river is not None:
            wet |= np.asarray(river, dtype=bool)
        rgb[wet] = DEAD_WATER_RGB


def cell_reading(world_dir: str, row: int, col: int):
    """The name a cell shows, or None when the sidecar does not change it.

    None leaves the inspector's saved biome name untouched, including on a
    world that has no sidecar.
    """
    record = load(world_dir)
    if record is None or record["epoch"] == "recovered":
        return None
    path = os.path.join(world_dir, "world_data.npz")
    if not os.path.isfile(path):
        return None
    with np.load(path, allow_pickle=False) as data:
        if "biome_id" not in data.files or "elevation" not in data.files or "land" not in data.files:
            return None
        saved = np.asarray(data["biome_id"])
        if not (0 <= row < saved.shape[0] and 0 <= col < saved.shape[1]):
            return None
        biome = saved[row:row + 1, col:col + 1]
        elevation = np.asarray(data["elevation"])[row:row + 1, col:col + 1]
        land = np.asarray(data["land"])[row:row + 1, col:col + 1]
        canopy = (np.asarray(data["canopy"])[row:row + 1, col:col + 1]
                  if "canopy" in data.files else np.zeros((1, 1), dtype=np.float32))
        temp = np.asarray(data["temp_warmest"])[row:row + 1, col:col + 1] if "temp_warmest" in data.files else None
        precip = np.asarray(data["precip_annual"])[row:row + 1, col:col + 1] if "precip_annual" in data.files else None
    if not bool(land[0, 0]):
        return None
    out, _cover, stage, _dead = shown(
        world_dir, biome, canopy, land, elevation, temp=temp, precip=precip)
    if stage is not None and int(stage[0, 0]) == 2:
        name = Text("Irradiated ground")
    elif stage is not None and int(stage[0, 0]) == 1:
        name = Text("Scorched ground")
    elif int(out[0, 0]) == int(biome[0, 0]):
        return None
    else:
        from .biomes import BIOME_NAMES
        name = Text(BIOME_NAMES[int(out[0, 0])])
    return {"name": name, "biome_id": int(out[0, 0])}


def _palette(world_dir: str, record: dict[str, Any]) -> None:
    from .planet_palette import EARTH
    from .presentation import load_presentation, save_presentation
    if record["epoch"] == "recovered":
        save_presentation(world_dir, {"planet_palette": record.get("palette_before") or EARTH})
        return
    current = load_presentation(world_dir).get("planet_palette", EARTH)
    if current != ASH and not record.get("palette_before"):
        record["palette_before"] = current
    save_presentation(world_dir, {"planet_palette": ASH})


def _ruins(world_dir: str) -> None:
    """Each settlement keeps its name. Its history is the past; the line is a ruin."""
    from .lore_override import save_lore_overrides
    from .manifest import read_json
    from .provinces import settlements
    summary = read_json(os.path.join(world_dir, "world_summary.json"), {}) or {}
    if not isinstance(summary, dict):
        return
    places = settlements(summary)
    if not places:
        return
    path = os.path.join(world_dir, "lore_overrides.json")
    data = read_json(path, {}) or {}
    if not isinstance(data, dict):
        data = {}
    rows = data.get("settlements")
    if not isinstance(rows, dict):
        rows = {}
        data["settlements"] = rows
    tiers = ("capital", "city", "town")
    for place in places:
        entry = rows.get(place["id"])
        if not isinstance(entry, dict):
            entry = {}
        history = str(entry.get("history") or "").strip()
        if not history:
            tier = tiers[place["tier"]] if 0 <= int(place["tier"]) < len(tiers) else "town"
            history = f"It was {place['name']}, a {tier}."
        entry["history"] = history
        if not str(entry.get("summary") or "").startswith("The ruins of "):
            entry["summary"] = f"The ruins of {place['name']}"
        if not str(entry.get("known_for") or "").strip():
            entry["known_for"] = f"Who returns to {place['name']}, and what they still want of it."
        rows[place["id"]] = entry
    save_lore_overrides(world_dir, data)


def _chronicle(world_dir: str, record: Mapping[str, Any]) -> None:
    from .historical_maps import save_historical_map
    from .manifest import read_json
    path = os.path.join(world_dir, "historical_map.json")
    raw = read_json(path, {}) or {}
    if not isinstance(raw, dict):
        raw = {}
    eras = list(raw.get("eras") or [])
    years = years_since(record)
    sentence = (f"{years} years since the fall. The return is dated year "
                f"{int(record['return_year'])}.")
    event = {
        "id": "home-fate",
        "source_event_id": "home-fate",
        "type": "disaster",
        "title": "The fall",
        "description": sentence,
        "year": int(record["fall_year"]),
        "geometry": {"type": "area", "coordinates": []},
    }
    found = False
    for era in eras:
        if not isinstance(era, dict):
            continue
        for current in era.get("events") or []:
            if not isinstance(current, dict):
                continue
            if current.get("source_event_id") == "home-fate" or current.get("id") == "home-fate":
                current["description"] = sentence
                current["year"] = int(record["fall_year"])
                current["title"] = current.get("title") or "The fall"
                found = True
    if not found:
        eras.append({
            "id": "after-the-fall",
            "title": "After the fall",
            "year_label": str(record["fall_year"]),
            "start_year": int(record["fall_year"]),
            "end_year": int(record["return_year"]),
            "summary": sentence,
            "order": len(eras),
            "events": [event],
        })
    raw = dict(raw)
    raw["eras"] = eras
    raw["branch_id"] = "canon"
    raw.setdefault("base_map_view", "style_realms")
    raw["active_era_id"] = raw.get("active_era_id") or "after-the-fall"
    save_historical_map(world_dir, raw)


def apply_in_place(world_dir: str, *, kind: str, epoch: str | None = None,
                   source: Mapping[str, Any] | None = None,
                   destination: str = "inplace", variant_of: str | None = None) -> dict[str, Any]:
    """Write the sidecar, the ash palette, the ruins, and the chronicle line.

    Elevation, land, and ``biome_id`` are not written.
    """
    if kind not in KINDS:
        raise ValueError(Text("Ask for a ruined or a recovering home."))
    previous = load(world_dir) or {}
    chosen = "wasteland" if kind == "ruined" else (epoch or previous.get("epoch") or "pioneer")
    if chosen not in EPOCHS:
        raise ValueError(Text("Choose wasteland, pioneer scrub, grass and forest, or recovered."))
    record = {
        "version": VERSION,
        "kind": kind,
        "epoch": chosen,
        "fall_year": _year(previous.get("fall_year"), DEFAULT_FALL),
        "return_year": _year(previous.get("return_year"), DEFAULT_RETURN),
        "palette_before": previous.get("palette_before"),
        "source": dict(source or previous.get("source") or {}),
        "destination": destination,
    }
    if variant_of:
        record["variant_of"] = variant_of
    elif previous.get("variant_of"):
        record["variant_of"] = previous["variant_of"]
    _palette(world_dir, record)
    _ruins(world_dir)
    _chronicle(world_dir, record)
    _save(world_dir, record)
    return public(load(world_dir))


def apply_created(world_dir: str, kind: str | None, *, name: str = "") -> dict[str, Any] | None:
    """A Create preset: the world just built is the new world, not a copy of an older one."""
    if kind not in KINDS:
        return None
    epoch = "wasteland" if kind == "ruined" else "pioneer"
    return apply_in_place(world_dir, kind=kind, epoch=epoch,
                          source={"world_id": None, "name": name}, destination="created")


def set_epoch(world_dir: str, epoch: str) -> dict[str, Any]:
    record = load(world_dir)
    if record is None:
        raise ValueError(Text("This world has no ruined or recovering home."))
    if record["kind"] != "recovering":
        raise ValueError(Text("A ruined home stays in the wasteland."))
    if epoch not in EPOCHS:
        raise ValueError(Text("Choose wasteland, pioneer scrub, grass and forest, or recovered."))
    record["epoch"] = epoch
    _palette(world_dir, record)
    _chronicle(world_dir, record)
    _save(world_dir, record)
    return public(load(world_dir))


def forecast(world_dir: str) -> dict[str, Any]:
    """What a copy costs, from the saved ground, before anything is written."""
    path = os.path.join(world_dir, "world_data.npz")
    if not os.path.isfile(path):
        raise FileNotFoundError(Text("This world has no saved ground to ruin."))
    size = os.path.getsize(path)
    peak = max(size * 3, 128 * 1024 * 1024)
    seconds = max(1.0, size / (40 * 1024 * 1024))
    from .job_costs import cost, machine_room
    return cost(peak, seconds, room=machine_room(),
                fallback=Text("Free some memory, then ruin a copy of this world."))


def _unique_name(root: str, stem: str) -> str:
    from .manifest import load_manifest
    taken = set()
    try:
        for entry in os.listdir(root):
            other = load_manifest(os.path.join(root, entry)) or {}
            if other.get("name"):
                taken.add(str(other["name"]))
    except OSError:
        pass
    if stem not in taken:
        return stem
    number = 2
    while f"{stem} {number}" in taken:
        number += 1
    return f"{stem} {number}"


def copy_name(source_name: str, kind: str, destination: str) -> str:
    if destination == "variant":
        label = "ruined variant" if kind == "ruined" else "recovering variant"
    else:
        label = "ruined home" if kind == "ruined" else "recovering home"
    return f"{source_name} ({label})"


def copy_and_apply(source_dir: str, worlds_root: str, *, kind: str,
                   destination: str, name: str | None = None) -> dict[str, Any]:
    """A new world or a variant. The source folder is not modified."""
    from .manifest import (atomic_write_json, load_manifest, new_world_id,
                           read_json, record_revision)
    from .version_update import copy_world_folder
    manifest = load_manifest(source_dir) or {}
    source_id = str(manifest.get("id") or os.path.basename(source_dir))
    source_name = str(manifest.get("name") or source_id)
    label = name.strip() if isinstance(name, str) and name.strip() else copy_name(source_name, kind, destination)
    label = _unique_name(worlds_root, label)
    target_id = new_world_id(label)
    target = os.path.join(worlds_root, target_id)
    copy_world_folder(source_dir, target)
    try:
        copied = load_manifest(target) or dict(manifest)
        now = int(__import__("time").time())
        copied.update(id=target_id, name=label, created_at=now, updated_at=now,
                      project_status="completed",
                      duplicated_from={"world_id": source_id, "name": source_name, "at": now})
        atomic_write_json(os.path.join(target, "world.json"), copied)
        record_revision(target, kind="duplicate",
                        label=Text("Duplicated from {name}", name=source_name),
                        resolved_config=read_json(os.path.join(target, "world_config.json"), {}))
        variant_of = source_id if destination == "variant" else None
        applied = apply_in_place(
            target, kind=kind,
            epoch="wasteland" if kind == "ruined" else "pioneer",
            source={"world_id": source_id, "name": source_name},
            destination=destination, variant_of=variant_of)
    except BaseException:
        from .windows_safe import remove_tree
        remove_tree(target)
        raise
    _refresh_library(worlds_root)
    return {"world_id": target_id, "world_dir": target, "name": label, "fate": applied}


def _refresh_library(worlds_root: str) -> None:
    from .manager import invalidate_search_index, rebuild_index, worlds_dir
    if os.path.abspath(worlds_root) != os.path.abspath(worlds_dir()):
        return
    rebuild_index()
    invalidate_search_index()


def run_job(handle, source_dir: str, worlds_root: str, *, kind: str,
            destination: str, name: str | None = None) -> None:
    """The costed job: a copy, or the original when the author chose that."""
    if destination == "overwrite":
        from .manifest import load_manifest
        manifest = load_manifest(source_dir) or {}
        applied = apply_in_place(
            source_dir, kind=kind,
            epoch="wasteland" if kind == "ruined" else "pioneer",
            source={"world_id": manifest.get("id"), "name": manifest.get("name")},
            destination="overwrite")
        target_id = str(manifest.get("id") or os.path.basename(source_dir))
        label = str(manifest.get("name") or target_id)
    else:
        made = copy_and_apply(source_dir, worlds_root, kind=kind,
                              destination=destination, name=name)
        applied = made["fate"]
        target_id = made["world_id"]
        label = made["name"]
    finish = getattr(handle, "complete", None)
    if finish is not None:
        finish(Text("The ruined world is ready."),
               outputs={"world_id": target_id, "name": label,
                        "kind": kind, "epoch": applied.get("epoch")})
    else:
        handle.update(world_id=target_id, world_name=label)
