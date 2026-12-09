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

from contextlib import contextmanager
from pathlib import Path
import os
from typing import Any, Mapping

import numpy as np

from .ui_text import Text, language, say, sidecars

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
           "palette_before", "source", "destination", "variant_of", "language")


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
        "language": language(data.get("language")),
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
        "epochs": list(EPOCHS),
        "epoch_name": {"wasteland": Text("Wasteland"), "pioneer": Text("Pioneer scrub"),
                       "grass": Text("Grass and forest"), "recovered": Text("Recovered")}[record["epoch"]],
    }
    return sidecars(body)


def observed_home(world_id: str, world_dir: str) -> dict:
    """A sheet's own home, or the saved home globe a ring drew its belt from."""
    from .manifest import load_manifest, read_shared_json
    sheet = Path(world_dir)
    home = sheet
    target = world_id
    ring = sheet.name if sheet.parent.name == "rings" else None
    if ring:
        from .ring_system import system_for_ring_dir, ring_dir
        context = system_for_ring_dir(world_dir)
        if context and context[1].get("system_mode") == "planet_ring":
            ring = context[1]["planet"]["id"]
            home = Path(ring_dir(context[0], ring))
    record = load(str(home))
    if record is None:
        if not (sheet / "flat_world.json").is_file():
            return {}
        config = read_shared_json(str(sheet / "world_config.json"), {}) or {}
        source = config.get("ring_globe")
        if config.get("flat_edge") != "ring" or not isinstance(source, str) or not source:
            return {}
        root = (sheet.parent.parent.parent if ring else sheet.parent).resolve()
        if source in (".", "..") or any(char in source for char in "/\\:"):
            return {}
        home = (root / source).resolve()
        if home.parent != root:
            return {}
        record = load(str(home))
        if record is None:
            return {}
        target, ring = source, None
    name = (load_manifest(str(home)) or {}).get("name") or home.name
    return {"home_fate": {**public(record), "world_id": target, "name": name, "ring": ring,
                          "globe": not (home / "flat_world.json").exists(),
                          "region": bool((load_manifest(str(home)) or {}).get("region_world"))}}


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


def _irradiated(seed: int, rows: int, cols: int, origin) -> np.ndarray:
    row, col = origin
    yy = np.asarray(row if np.ndim(row) else np.arange(row, row + rows), dtype=np.uint32)[:, None]
    xx = np.asarray(col if np.ndim(col) else np.arange(col, col + cols), dtype=np.uint32)[None, :]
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


def _compose(record, biome, canopy, land, elevation, temp, precip, seed: int, origin):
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
        # Grass and forest return with a climate-limited fraction of the saved canopy.
        thinned = np.array(canopy, copy=True)
        warmth = np.clip((temp + 4.0) / 26.0, 0, 1)
        moisture = np.clip(precip / 900.0, 0, 1)
        thinned[land] *= (0.25 + 0.40 * warmth * moisture)[land]
        return biome, thinned, None, False
    chosen = pioneer if epoch == "pioneer" else np.where(
        temp < 8.0, BIOME_INDEX["cold_desert"], BIOME_INDEX["hot_desert"])
    changed = land & ~keep & ~high
    out = np.array(biome, copy=True)
    out[changed] = np.asarray(chosen, dtype=out.dtype)[changed]
    out[high] = BIOME_INDEX["alpine"]
    cover = np.array(canopy, copy=True)
    if epoch == "wasteland":
        cover.fill(0.0)
        stage = np.zeros(biome.shape, dtype=np.uint8)
        stage[changed] = 1
        stage[changed & _irradiated(seed, *biome.shape, origin)] = 2
        return out, cover, stage, True
    cover[land] *= 0.20
    dry_ground = changed & np.isin(pioneer, _ids(_DESERT))
    cover[dry_ground] = canopy[dry_ground] * 0.15
    cover[high] = 0.0
    return out, cover, None, True


def shown(world_dir: str | None, biome, canopy, land, elevation, *,
          temp=None, precip=None, origin=(0, 0)):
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
    return _compose(record, biome, canopy, land, elevation, temp, precip, _seed(world_dir), origin)


def paint_stage(rgb, stage) -> None:
    """Scorched and irradiated ground, in place, before the sea is drawn."""
    if stage is None:
        return
    rgb[stage == 1] = SCORCHED_RGB
    rgb[stage == 2] = IRRADIATED_RGB


def dead_water(world_dir):
    return (load(world_dir) or {}).get("epoch") in ("wasteland", "pioneer")


def paint_dead_water(rgb, land, lake, river) -> None:
    rgb[~land] = DEAD_SEA_RGB
    if lake is not None or river is not None:
        wet = np.zeros(land.shape, dtype=bool)
        if lake is not None:
            wet |= np.asarray(lake, dtype=bool)
        if river is not None:
            wet |= np.asarray(river, dtype=bool)
        rgb[wet] = DEAD_WATER_RGB


def cell_reading(world_dir: str, row: int, col: int, data=None):
    """Read one cell at its actual coordinates, sharing the inspector's archive."""
    record = load(world_dir)
    if record is None or record["epoch"] == "recovered":
        return None
    if data is None:
        with np.load(os.path.join(world_dir, "world_data.npz"), allow_pickle=False) as archive:
            return cell_reading(world_dir, row, col, archive)
    names = getattr(data, "files", data)
    if any(key not in names for key in ("biome_id", "land", "elevation")):
        return None
    def at(name):
        return np.asarray([[data[name][row, col]]])

    height, width = data["biome_id"].shape
    if not (0 <= row < height and 0 <= col < width):
        return None
    biome = at("biome_id")
    canopy = at("canopy") if "canopy" in names else np.zeros((1, 1))
    land = at("land")
    if (not land.item() or ("lake" in names and at("lake").item())) and record["epoch"] in ("wasteland", "pioneer"):
        return {"name": Text("Dead sea") if not land.item() else Text("Dead lake"),
                "biome_id": int(biome.item()), "canopy": None}
    if "temp_warmest" not in names or "precip_annual" not in names:
        return None
    out, cover, stage, _dead = _compose(
        record, biome, canopy, land, at("elevation"), at("temp_warmest"),
        at("precip_annual"), _seed(world_dir), (row, col))
    if stage is not None and stage.item():
        name = Text("Irradiated ground") if stage.item() == 2 else Text("Scorched ground")
    elif out.item() == biome.item():
        name = None
    else:
        from .biomes import BIOME_NAMES
        name = Text(BIOME_NAMES[int(out.item())])
    return {"name": name, "biome_id": int(out.item()),
            "canopy": float(cover.item()) if "canopy" in names else None}


def _palette(world_dir: str, record: dict[str, Any]) -> None:
    from .planet_palette import EARTH
    from .presentation import load_presentation, save_presentation
    current = load_presentation(world_dir).get("planet_palette", EARTH)
    if not record.get("palette_before"):
        record["palette_before"] = current
    if record["epoch"] in ("grass", "recovered"):
        save_presentation(world_dir, {"planet_palette": record.get("palette_before") or EARTH})
        return
    save_presentation(world_dir, {"planet_palette": ASH})


def _ruins(world_dir: str, code: str) -> None:
    """Each settlement keeps its name. Its history is the past; the line is a ruin."""
    from .lore_override import _authored_settlements, save_lore_overrides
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
    lore_path = os.path.join(world_dir, "world_lore.json")
    lore = read_json(lore_path, {}) or {}
    published_places = {row.get("id"): row for row in lore.get("settlements") or []
                        if isinstance(row, dict)}
    tiers = (Text("Capital"), Text("City"), Text("Town"))
    for place in places:
        entry = rows.get(place["id"])
        if not isinstance(entry, dict):
            entry = {}
        published = published_places.get(place["id"], {})
        for field in ("history", "summary", "known_for"):
            if field not in entry and published.get(field):
                entry[field] = published[field]
        history = str(entry.get("history") or "").strip()
        if not history:
            tier = tiers[place["tier"]] if 0 <= int(place["tier"]) < len(tiers) else Text("Town")
            history = say(Text("Before the fall, {name} was a {tier}.", name=place["name"], tier=tier), code)
        entry["history"] = history
        ruin = say(Text("The ruins of {name}", name=place["name"]), code)
        summary_before = str(entry.get("summary") or "")
        if not summary_before.startswith(ruin):
            entry["summary"] = f"{ruin}. {summary_before}" if summary_before else ruin
        if not str(entry.get("known_for") or "").strip():
            hook = (Text("Who holds the keys to the buried council chamber of {name}?", name=place["name"])
                    if place["tier"] == 0 else
                    Text("Which families still leave a light in the ruins of {name}?", name=place["name"]))
            entry["known_for"] = say(hook, code)
        rows[place["id"]] = entry
    save_lore_overrides(world_dir, data)
    # Publish the same settlement entries the Lore editor builds. Dossiers,
    # search and the Write vault consume the published lore, not its overrides.
    from .codex import refresh_settlement_pages
    from .manifest import atomic_write_json
    names = summary.get("names") or {}
    authored = _authored_settlements(rows, names)
    by_id = {r["id"]: r for r in authored}
    published = []
    for row in lore.get("settlements") or []:
        published.append({**row, **by_id.pop(row.get("id"), {})})
    lore["settlements"] = published + list(by_id.values())
    if isinstance(summary.get("lore"), dict):
        summary["lore"]["settlements"] = lore["settlements"]
        atomic_write_json(os.path.join(world_dir, "world_summary.json"), summary)
    atomic_write_json(lore_path, lore)
    refresh_settlement_pages(world_dir, lore, summary)


def _chronicle(world_dir: str, record: Mapping[str, Any]) -> None:
    from .historical_maps import HISTORY_FILE
    from .manifest import atomic_write_json, read_json
    path = os.path.join(world_dir, HISTORY_FILE)
    raw = read_json(path, {}) or {}
    if not isinstance(raw, dict):
        raw = {}
    eras = list(raw.get("eras") or [])
    code = record["language"]
    sentence = say(chronicle_line(record), code)
    event = {
        "id": "home-fate",
        "source_event_id": "home-fate",
        "type": "disaster",
        "title": say(Text("The fall"), code),
        "description": sentence,
        "year": int(record["fall_year"]),
        "geometry": {"type": "area", "coordinates": []},
    }
    era = next((item for item in eras if isinstance(item, dict)
                and any(e.get("source_event_id") == "home-fate"
                        for e in item.get("events", []) if isinstance(e, dict))), None)
    if era is None:
        era_id = "after-the-fall"
        while any(item.get("id") == era_id for item in eras if isinstance(item, dict)):
            era_id += "-home"
        era = {"id": era_id, "title": say(Text("After the fall"), code), "order": len(eras),
               "year_label": str(record["fall_year"]), "events": []}
        eras.append(era)
    era.update(start_year=record["fall_year"], end_year=record["return_year"], summary=sentence)
    events = [event]
    if record["kind"] == "recovering":
        events.append({**event, "id": "home-return", "source_event_id": "home-return",
                       "year": record["return_year"], "title": say(Text("Return home"), code), "type": "migration"})
    for update in events:
        existing = next((e for e in era["events"] if isinstance(e, dict)
                         and e.get("source_event_id") == update["source_event_id"]), None)
        if existing is None:
            era["events"].append(update)
        else:
            existing.update(year=update["year"], description=sentence)
    # Only these entries in canon belong to the fate. Preserve the author's
    # active branch, draft, imported events, and other branches verbatim.
    raw["eras"] = eras
    raw.setdefault("active_era_id", era["id"])
    raw.setdefault("base_map_view", "style_realms")
    atomic_write_json(path, raw)


@contextmanager
def _fate_edit(world_dir, *, places=False):
    """Serialize map/sky edits and restore the source documents on a failed write."""
    from .document_lock import document_lock
    from .presentation import PRESENTATION_FILE
    from .windows_safe import atomic_write_bytes
    names = [FILE, PRESENTATION_FILE, "historical_map.json"]
    if places:
        names.extend(("lore_overrides.json", "world_lore.json", "world_summary.json"))
    with document_lock(world_dir):
        paths = [Path(world_dir) / name for name in names]
        before = {p: p.read_bytes() if p.exists() else None for p in paths}
        try:
            yield
        except Exception:
            for path, data in before.items():
                if data is None:
                    path.unlink(missing_ok=True)
                elif not path.exists() or path.read_bytes() != data:
                    atomic_write_bytes(path, data)
            raise


def apply_in_place(world_dir: str, *, kind: str, epoch: str | None = None,
                   source: Mapping[str, Any] | None = None,
                   destination: str = "inplace", variant_of: str | None = None, code=None) -> dict[str, Any]:
    """Write the sidecar, the ash palette, the ruins, and the chronicle line.

    Elevation, land, and ``biome_id`` are not written.
    """
    if kind not in KINDS:
        raise ValueError(Text("Ask for a ruined or a recovering home."))
    with _fate_edit(world_dir, places=True):
        previous = load(world_dir) or {}
        chosen = "wasteland" if kind == "ruined" else (epoch or previous.get("epoch") or "pioneer")
        if chosen not in EPOCHS:
            raise ValueError(Text("Choose wasteland, pioneer scrub, grass and forest, or recovered."))
        record = {
            "version": VERSION,
            "kind": kind,
            "language": language(previous.get("language") or code),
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
        _ruins(world_dir, record["language"])
        _chronicle(world_dir, record)
        _save(world_dir, record)
        return public(load(world_dir))


def apply_created(world_dir: str, kind: str | None, *, name: str = "", code=None) -> dict[str, Any] | None:
    """A Create preset: the world just built is the new world, not a copy of an older one."""
    if kind not in KINDS:
        return None
    epoch = "wasteland" if kind == "ruined" else "pioneer"
    return apply_in_place(world_dir, kind=kind, epoch=epoch,
                          source={"world_id": None, "name": name}, destination="created", code=code)


def set_epoch(world_dir: str, epoch: str) -> dict[str, Any]:
    with _fate_edit(world_dir):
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


def forecast(world_dir: str, *, copy_from=None) -> dict[str, Any]:
    """What a copy costs, from the saved ground, before anything is written."""
    path = os.path.join(world_dir, "world_data.npz")
    if not os.path.isfile(path):
        raise FileNotFoundError(Text("This world has no saved ground to ruin."))
    # The ZIP directory lists fields without expanding the climate grids.
    with np.load(path, allow_pickle=False) as archive:
        if not {"biome_id", "land", "elevation", "temp_warmest", "precip_annual"}.issubset(archive.files):
            raise ValueError(Text("Rebuild this world to save the climate needed for recovery."))
    size = os.path.getsize(path)
    peak = max(size * 3, 128 * 1024 * 1024)
    from .version_update import folder_bytes
    volume = folder_bytes(copy_from) if copy_from else size
    seconds = max(1.0, volume / (40 * 1024 * 1024))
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


def copy_name(source_name: str, kind: str, destination: str, code=None) -> str:
    loc = language(code)
    fate = say(Text("Ruined home") if kind == "ruined" else Text("Recovering home"), loc)
    if destination == "variant":
        fate = f"{fate}, {say(Text('A variant'), loc)}"
    suffix = f" ({fate})"
    return source_name[:120 - len(suffix)].rstrip() + suffix


def copy_and_apply(source_dir: str, worlds_root: str, *, kind: str,
                   destination: str, name: str | None = None, ring=None, code=None, cancel=lambda: None) -> dict[str, Any]:
    """A new world or a variant. The source folder is not modified."""
    from .manifest import (load_manifest, new_world_id,
                           read_json, record_revision)
    from .version_update import copy_world_folder
    manifest = load_manifest(source_dir) or {}
    source_id = str(manifest.get("id") or os.path.basename(source_dir))
    source_name = str(manifest.get("name") or source_id)
    label = name.strip() if isinstance(name, str) and name.strip() else copy_name(source_name, kind, destination, code)
    from .project_name import clean_name
    label = _unique_name(worlds_root, clean_name(label))
    target_id = new_world_id(label)
    target = os.path.join(worlds_root, target_id)
    from .document_lock import document_lock
    from .folder_access import reading
    with reading(source_dir), document_lock(source_dir, shared=True):
        copy_world_folder(source_dir, target, cancel=cancel)
    try:
        from .manager import set_duplicate_identity
        set_duplicate_identity(target, target_id, label, manifest, source_id, source_name)
        variant_of = source_id if destination == "variant" else None
        from .ring_system import ring_dir
        applied = apply_in_place(
            ring_dir(target, ring), kind=kind,
            epoch="wasteland" if kind == "ruined" else "pioneer",
            source={"world_id": source_id, "name": source_name},
            destination=destination, variant_of=variant_of, code=code)
        cancel()
        record_revision(target, kind="duplicate", label=Text("Duplicated from {name}", name=source_name),
                        resolved_config=read_json(os.path.join(target, "world_config.json"), {}))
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
            destination: str, name: str | None = None, ring=None, code=None) -> None:
    """The costed job: a copy, or the original when the author chose that."""
    if destination == "overwrite":
        from .manifest import load_manifest
        manifest = load_manifest(source_dir) or {}
        from .ring_system import ring_dir
        applied = apply_in_place(
            ring_dir(source_dir, ring), kind=kind,
            epoch="wasteland" if kind == "ruined" else "pioneer",
            source={"world_id": manifest.get("id"), "name": manifest.get("name")},
            destination="overwrite", code=code)
        target_id = str(manifest.get("id") or os.path.basename(source_dir))
        label = str(manifest.get("name") or target_id)
        _refresh_library(worlds_root)
    else:
        from .jobs import GenerationCancelled
        try:
            made = copy_and_apply(source_dir, worlds_root, kind=kind,
                                  destination=destination, name=name, ring=ring, code=code,
                                  cancel=getattr(handle, "cancel", lambda: None))
        except GenerationCancelled as exc:
            handle.cancelled(exc, Text("Cancelled."), Text("Cancelled."))
            return
        applied = made["fate"]
        target_id = made["world_id"]
        label = made["name"]
    finish = getattr(handle, "complete", None)
    if finish is not None:
        finish(Text("Ready"),
               outputs={"world_id": target_id, "name": label,
                        "kind": kind, "epoch": applied.get("epoch")})
    else:
        handle.update(world_id=target_id, world_name=label)
