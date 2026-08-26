"""Persist the light object graph required to finish atlas plates later."""

from __future__ import annotations

import dataclasses
import json
import os
from types import SimpleNamespace
from typing import Any, Callable, Mapping

import numpy as np

from . import atlas
from .config import CONFIG, apply_dict_overrides
from .manifest import atomic_write_json, read_json
from .plate_memory import deferred_plate, out_of_memory_note
from .sphere import Grid


SOURCE_FILE = "atlas_source.json"


def _plain(value: Any) -> Any:
    if isinstance(value, np.ndarray):
        return value.tolist()
    if isinstance(value, np.generic):
        return value.item()
    if isinstance(value, Mapping):
        return {str(key): _plain(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_plain(item) for item in value]
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    return str(value)


def write_atlas_source(world_dir: str, hydrology: Any, civilization: Any,
                       settlement: Any, fantasy: Any) -> str:
    """Save non-raster linework and point records used by atlas rendering."""
    payload = {
        "schema_version": 1,
        "hydrology": {
            "river_reaches": _plain(getattr(hydrology, "river_reaches", []) or []),
            "deltas": _plain(getattr(hydrology, "deltas", []) or []),
        },
        "civilization": {
            "cradles": _plain(getattr(civilization, "cradles", []) or []),
            "secondary": _plain(getattr(civilization, "secondary", []) or []),
            "towns": _plain(getattr(civilization, "towns", []) or []),
        },
        "settlement": {
            "roads": _plain(getattr(settlement, "roads", []) or []),
            "road_class": _plain(getattr(settlement, "road_class", []) or []),
            "sea_lanes": _plain(getattr(settlement, "sea_lanes", []) or []),
            "sea_lane_ends": _plain(getattr(settlement, "sea_lane_ends", []) or []),
            "forts": _plain(getattr(settlement, "forts", []) or []),
        },
        "fantasy": {
            "regions": _plain(getattr(fantasy, "regions", []) or []) if fantasy else [],
            "leylines": _plain(getattr(fantasy, "leylines", []) or []) if fantasy else [],
        },
    }
    path = os.path.join(world_dir, SOURCE_FILE)
    atomic_write_json(path, payload)
    return path


def _records(rows: list[dict]) -> list[dict]:
    converted = []
    for row in rows or []:
        item = dict(row)
        for key in ("path", "geometry_xy"):
            if key in item:
                item[key] = np.asarray(item[key])
        converted.append(item)
    return converted


def render_deferred_atlas(
        world_dir: str,
        *,
        progress_callback: Callable[[float, str], None] | None = None,
        stop_callback: Callable[[], bool] | None = None,
        log_callback: Callable[[str], None] | None = None,
        quality: str = "",
) -> dict:
    """Render deferred plate definitions from authoritative saved fields.

    ``quality="draft"`` retries at one sample per pixel and smaller sheets,
    which is what a plate deferred for want of memory needs: the same plate at
    the same settings would fail the same way.
    """
    summary_path = os.path.join(world_dir, "world_summary.json")
    summary = read_json(summary_path, {}) or {}
    render_state = dict(summary.get("atlas_render") or {})
    deferred = list(render_state.get("deferred") or [])
    if not deferred:
        return {"completed": [], "deferred": [], "atlas_render": render_state}

    source = read_json(os.path.join(world_dir, SOURCE_FILE), {}) or {}
    if not source:
        raise FileNotFoundError(
            "This world predates deferred-atlas sources; re-simulate it once to enable later plate rendering")
    config = read_json(os.path.join(world_dir, "world_config.json"), {}) or {}
    cfg = apply_dict_overrides(CONFIG, config)
    if str(quality).lower() == "draft":
        cfg = dataclasses.replace(
            cfg,
            atlas_supersample=1,
            plate_width_world=min(int(cfg.plate_width_world), 2400),
            plate_width_continent=min(int(cfg.plate_width_continent), 2100),
            plate_width_region=min(int(cfg.plate_width_region), 1800),
        )
    data_path = os.path.join(world_dir, "world_data.npz")
    if not os.path.isfile(data_path):
        raise FileNotFoundError("This world has no saved numerical fields")

    with np.load(data_path, allow_pickle=False) as saved:
        land = np.asarray(saved["land"], dtype=bool)
        height, width = land.shape
        grid = Grid(width, height, float(config.get("radius_km", cfg.radius_km)))
        elevation = np.asarray(saved["elevation"], dtype=float)
        biome_id = np.asarray(saved["biome_id"])
        canopy = np.asarray(saved["canopy"], dtype=float)
        hyd_source = source.get("hydrology") or {}
        hydrology = SimpleNamespace(
            is_river=np.asarray(saved["is_river"], dtype=bool),
            drainage_km2=np.asarray(saved["drainage_km2"], dtype=float),
            lake=np.asarray(saved["lake"], dtype=bool),
            salt_pan=np.asarray(saved["salt_pan"], dtype=bool),
            river_reaches=_records(hyd_source.get("river_reaches") or []),
            deltas=list(hyd_source.get("deltas") or []),
        )
        civ_source = source.get("civilization") or {}
        civilization = SimpleNamespace(
            cradles=list(civ_source.get("cradles") or []),
            secondary=list(civ_source.get("secondary") or []),
            towns=list(civ_source.get("towns") or []),
        )
        settlement_source = source.get("settlement") or {}
        settlement = SimpleNamespace(
            realm=np.asarray(saved["realm"]),
            roads=[np.asarray(row) for row in settlement_source.get("roads") or []],
            road_class=list(settlement_source.get("road_class") or []),
            sea_lanes=[np.asarray(row) for row in settlement_source.get("sea_lanes") or []],
            sea_lane_ends=list(settlement_source.get("sea_lane_ends") or []),
            forts=list(settlement_source.get("forts") or []),
        )
        fantasy_source = source.get("fantasy") or {}
        fantasy = SimpleNamespace(
            id_map=np.asarray(saved["fantasy_id"]),
            intensity=np.asarray(saved["fantasy_intensity"], dtype=float),
            regions=list(fantasy_source.get("regions") or []),
            leylines=list(fantasy_source.get("leylines") or []),
        )
        tectonics = SimpleNamespace(
            btype=np.asarray(saved["boundary_type"]), hotspot_mask=None)

    names = summary.get("names") or {}
    completed = []
    still_deferred = []
    plates_dir = os.path.join(world_dir, "plates")
    os.makedirs(plates_dir, exist_ok=True)
    total = len(deferred)

    def plate_width(plate: Mapping) -> int:
        width = int(plate.get("width_px") or cfg.plate_width_region)
        # A width recorded at publication size has to come down too, or asking
        # for Draft would retry the same doomed allocation.
        cap = {"world": cfg.plate_width_world,
               "continent": cfg.plate_width_continent,
               "region": cfg.plate_width_region}.get(str(plate.get("kind")))
        return min(width, int(cap)) if cap else width

    resolved = [dict(plate, width_px=plate_width(plate)) for plate in deferred]
    memory = atlas.atlas_memory_report(grid, cfg, resolved)
    if log_callback:
        for line in memory["lines"]:
            log_callback(line)

    for index, plate in enumerate(resolved):
        if stop_callback and stop_callback():
            # extend, not assign: a plate already deferred for memory earlier
            # in this batch must not be dropped by a later pause.
            still_deferred.extend(deferred[index:])
            break
        if progress_callback:
            progress_callback(index / max(total, 1),
                              f"Rendering the atlas plates — plate {index + 1} of {total}, {plate['file'][3:]}")
        output_path = os.path.join(plates_dir, plate["file"] + ".png")
        try:
            atlas.render_atlas(
                grid, cfg, elevation, land, hydrology, biome_id, canopy,
                output_path, civ=civilization, fantasy=fantasy,
                settle=settlement, tec=tectonics, names=names,
                region=tuple(plate.get("region") or (-90, 90, -180, 180)),
                width_px=plate["width_px"],
                title=plate.get("title"), mode=plate.get("mode"), seed=cfg.seed,
            )
        except MemoryError as exc:
            # Keep it deferred rather than losing it, and say why. The other
            # plates in this batch still get their turn.
            note = out_of_memory_note(exc)
            if log_callback:
                log_callback(f"{plate['file']} deferred again — {note}")
            still_deferred.append(deferred_plate(deferred[index], note))
            if progress_callback:
                progress_callback((index + 1) / max(total, 1),
                                  f"Rendering the atlas plates — deferred plate {index + 1} of {total}")
            continue
        record = dict(plate)
        record["path"] = os.path.relpath(output_path, world_dir)
        completed.append(record)
        if progress_callback:
            progress_callback((index + 1) / max(total, 1),
                              f"Rendering the atlas plates — completed plate {index + 1} of {total}: {plate['file'][3:]}")
        if stop_callback and stop_callback() and index + 1 < total:
            still_deferred.extend(deferred[index + 1:])
            break

    previous = list(summary.get("atlas_plates") or [])
    by_file = {str(row.get("file")): row for row in [*previous, *completed]}
    summary["atlas_plates"] = list(by_file.values())
    render_state.update({
        "completed_count": len(summary["atlas_plates"]),
        "deferred": still_deferred,
        "complete": not still_deferred,
        "memory": memory,
    })
    summary["atlas_render"] = render_state
    atomic_write_json(summary_path, summary)
    return {"completed": completed, "deferred": still_deferred,
            "atlas_render": render_state}
