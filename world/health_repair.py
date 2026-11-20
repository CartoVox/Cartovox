"""A health finding's setting repair: what it would change, before it runs.

Two findings are repaired by a setting rather than a stroke: isolated biome
cells (one more biome smoothing pass) and pits (a deeper drainage breach).
A setting takes a rebuild, so the repair is offered the way the Climate Lab
offers a change: here is what it changes and how far it reaches, measured on
the saved world, and nothing is written until the author applies it. Applied,
the world is rebuilt in place with a restore point, so Undo is the world's
own history.

The preview reads the saved fields and the saved health report; it writes
nothing (tests/test_health_repair.py hashes every file around it).
"""
from __future__ import annotations

import hashlib
import json
import os
from typing import Any, Dict, Mapping

import numpy as np

from .health_places import mask_place
from .ui_text import Figure, Text, messages

#: The settings a health finding may change, and how each is said.
SETTINGS = {
    "biome_smoothing_passes": Text("biome smoothing"),
    "hydro_breach_max_depth_m": Text("drainage breach depth"),
}


def _saved_report(world_dir: str) -> Mapping[str, Any]:
    from .health import normalize_simulation_health
    from .manifest import read_json
    saved = read_json(os.path.join(world_dir, "simulation_health.json"), {}) or {}
    if not isinstance(saved, Mapping):
        return {}
    return normalize_simulation_health(saved) or {}


def _shown(setting: str, value: Any) -> str:
    if setting == "biome_smoothing_passes":
        return f"{int(value)}"
    return f"{float(value):z,.0f} m"


def repair_plan(world_dir: str, check_id: str) -> Dict[str, Any]:
    """The setting a saved finding's repair changes, or ValueError."""
    from .config import LIMITS
    from .manifest import read_json
    check = next((row for row in (_saved_report(world_dir).get("checks") or [])
                  if isinstance(row, Mapping) and row.get("id") == check_id), None)
    repair = (check or {}).get("repair") if isinstance(check, Mapping) else None
    if not isinstance(repair, Mapping) or repair.get("kind") != "generation_setting":
        raise ValueError("This finding has no setting repair")
    setting = str(repair.get("setting") or "")
    if setting not in SETTINGS:
        raise ValueError("This finding's repair is not a setting a health repair may change")
    low, high = LIMITS[setting]
    try:
        value = float(repair["value"])
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError("This finding's repair has no usable value") from exc
    value = min(max(value, float(low)), float(high))
    if setting == "biome_smoothing_passes":
        value = int(round(value))
    saved = read_json(os.path.join(world_dir, "world_config.json"), {}) or {}
    from .config import CONFIG
    current = saved.get(setting, getattr(CONFIG, setting))
    if float(current) == float(value):
        raise ValueError("This world already has this setting.")
    title = repair.get("title") or check.get("title") or check_id
    label = Text("Health repair: {setting} {before} → {after}", setting=SETTINGS[setting],
                 before=_shown(setting, current), after=_shown(setting, value))
    plan = {
        "check_id": check_id,
        "title": title,
        "label": label,
        "fields": {setting: value},
        "changed": {setting: {"from": current, "to": value}},
        "attempt": {"check_id": check_id, "title": str(title), "tool": setting},
    }
    said = messages(plan, ("label",))
    if said is not None:
        plan["i18n"] = said
    return plan


def repair_preview(world_dir: str, plan: Mapping[str, Any]) -> Dict[str, Any]:
    """How far the repair reaches, measured on the saved world."""
    setting, value = next(iter(plan["fields"].items()))
    if setting == "biome_smoothing_passes":
        return _smoothing_preview(world_dir, int(plan["changed"][setting]["from"]), int(value))
    return _breach_preview(world_dir, plan["check_id"], float(value))


def _smoothing_preview(world_dir: str, before: int, after: int) -> Dict[str, Any]:
    """The isolated cells the extra passes reach on the saved biome map.

    The rebuild runs the whole biome step again -- deserts fold, water takes
    its labels -- so this is the reach of the smoothing, not the result.
    """
    from .biomes import POLAR_WARMEST_C, smooth_biome_boundaries
    from .manifest import read_json
    from .grid_for import grid_for
    with np.load(os.path.join(world_dir, "world_data.npz"), allow_pickle=False) as saved:
        biome = np.asarray(saved["biome_id"])
        land = np.asarray(saved["land"], dtype=bool)
        fixed = np.zeros(land.shape, dtype=bool)
        for key in ("lake", "salt_pan"):
            if key in saved.files:
                fixed |= np.asarray(saved[key], dtype=bool)
        polar = (np.asarray(saved["temp_warmest"]) < POLAR_WARMEST_C
                 if "temp_warmest" in saved.files else None)
    config = read_json(os.path.join(world_dir, "world_config.json"), {}) or {}
    grid = grid_for(config, biome.shape[1], biome.shape[0], float(config.get("radius_km") or 6100.0))
    smoothed = smooth_biome_boundaries(grid, biome, land & ~fixed,
                                       passes=max(after - before, 0), polar=polar)
    changed = smoothed != biome

    def share(field: np.ndarray) -> float:
        agreement = (grid.neighbors8(field) == field).sum(axis=0)
        return float((land & (agreement <= 1)).sum()) / max(int(land.sum()), 1)

    count = int(changed.sum())
    return {
        "cells": count,
        "isolated_share_now": round(share(biome), 5),
        "message": (Text("On the saved map one more pass reaches {count} isolated cells. The "
                         "rebuild runs the whole biome step again, so the result can differ.",
                         count=Figure(count, ",")) if after - before == 1 else
                    Text("On the saved map the extra passes reach {count} isolated cells. The "
                         "rebuild runs the whole biome step again, so the result can differ.",
                         count=Figure(count, ","))),
        "place": mask_place(changed, "cells") if count else None,
    }


def _breach_preview(world_dir: str, check_id: str, value: float) -> Dict[str, Any]:
    """The pits the deeper breach reaches, from the finding's own record."""
    check = next((row for row in (_saved_report(world_dir).get("checks") or [])
                  if isinstance(row, Mapping) and row.get("id") == check_id), {})
    repair = check.get("repair") or {}
    reach = repair.get("reach") or {}
    place = check.get("place") or {}
    width, height = (place.get("grid") or [0, 0])[:2] if place.get("grid") else (0, 0)
    mask = None
    if width and height:
        mask = np.zeros((int(height), int(width)), dtype=bool)
        for row in repair.get("drained") or []:
            try:
                cell = int(row["cell"])
            except (KeyError, TypeError, ValueError):
                continue
            if 0 <= cell < mask.size:
                mask.ravel()[cell] = True
    drained = int(reach.get("drained_pits") or 0)
    pits = int(reach.get("pits") or 0)
    broad = int(reach.get("drained_broad_basins") or 0)
    values = {"drained": f"{drained:,}", "pits": f"{pits:,}", "broad": f"{broad:,}",
              "level": f"{value:z,.0f} m"}
    if not broad:
        message = Text("{drained} of the {pits} pits drain at {level}; the setting reaches "
                       "the whole world.", **values)
    elif broad == 1:
        message = Text("{drained} of the {pits} pits drain at {level}, and 1 broad sink as "
                       "shallow with them; the setting reaches the whole world.", **values)
    else:
        message = Text("{drained} of the {pits} pits drain at {level}, and {broad} broad sinks "
                       "as shallow with them; the setting reaches the whole world.", **values)
    return {
        "cells": drained,
        "message": message,
        "place": mask_place(mask, "cells") if mask is not None and mask.any() else None,
    }


def said(preview: Dict[str, Any]) -> Dict[str, Any]:
    """The preview with its message's sidecar for the client to say."""
    words = messages(preview, ("message",))
    if words is not None:
        preview["i18n"] = words
    return preview


BASIN_CHECK = "hydrology.closed_basins"
BASIN_CUT_LIMIT_M = 3000.0
BASIN_PATH_LIMIT = 18


def _chosen_pit(world_dir, cell):
    if type(cell) is not int or cell < 0:
        raise ValueError(Text("Choose a basin from the drainage finding."))
    check = next((row for row in _saved_report(world_dir).get("checks", [])
                  if row.get("id") == BASIN_CHECK), {})
    candidates = ((check.get("evidence") or {}).get("outlet_candidates")
                  or (check.get("repair") or {}).get("drained") or [])
    if not any(isinstance(row, Mapping) and row.get("cell") == cell for row in candidates):
        raise ValueError(Text("Choose a basin from the drainage finding."))
    return cell


def _downstream(start, receiver, land, forbidden):
    path = []
    seen = set()
    cell = int(start)
    while 0 <= cell < land.size and cell not in seen:
        if forbidden[cell]:
            break
        path.append(cell)
        if not land[cell]:
            return path
        seen.add(cell)
        cell = int(receiver[cell])
    raise ValueError(Text("No safe outlet to the sea was found within the repair limits."))


def basin_plan(world_dir, cell):
    """Measure one actual cut against the active native terrain and its receivers."""
    from .drainage_escape import alternate_escape
    from .freshness import input_stamp
    from .grid_for import grid_for
    from .hydrography import priority_flood
    from .manifest import load_manifest, read_json
    from .override import get_world_overrides
    from .region_briefs import terrain_operations
    from .terrain_protection import TerrainProtection, sculpt_protection_mask
    from .terrain_footprint import ENCODING

    files = ("world_data.npz", "world_config.json", "simulation_health.json",
             "overrides.json", "terrain_preservation.npz")
    stamp = input_stamp(world_dir, files)
    revision = str((load_manifest(world_dir) or {}).get("active_revision") or "legacy")
    pit = _chosen_pit(world_dir, cell)
    cfg = read_json(os.path.join(world_dir, "world_config.json"), {}) or {}
    with np.load(os.path.join(world_dir, "world_data.npz"), allow_pickle=False) as saved:
        keys = ("elevation", "land", "drainage_basin_id", "channel_receiver", "depression_depth_m")
        if not set(keys) <= set(saved.files):
            raise ValueError(Text("This world needs saved drainage data before an outlet can be planned."))
        elevation, land, basin, receiver, depth = (np.asarray(saved[key]) for key in keys)
        stored_protection = (np.asarray(saved["drainage_terrain_protected"], dtype=bool)
                             if "drainage_terrain_protected" in saved else np.zeros(land.shape, bool))
    if elevation.ndim != 2 or not elevation.size:
        raise ValueError(Text("This world needs saved drainage data before an outlet can be planned."))
    height, width = elevation.shape
    grid = grid_for(world_dir, width, height, float(cfg.get("radius_km") or 6100))
    if not all(array.shape == elevation.shape for array in (land, basin, receiver, depth, stored_protection)):
        raise ValueError(Text("This world needs saved drainage data before an outlet can be planned."))
    z = elevation.astype(np.float64).ravel()
    sea = float(cfg.get("sea_level_m") or 0.)
    dry = np.asarray(land, dtype=bool).ravel() & (z > sea)
    labels = basin.ravel()
    if (not np.isfinite(z).all() or pit >= z.size or not dry[pit] or depth.ravel()[pit] <= 0
            or not 0 < labels[pit] <= z.size or not dry[int(labels[pit]) - 1]):
        raise ValueError(Text("This warning no longer identifies a closed basin in the saved terrain."))
    selected = labels == labels[pit]
    terminals = np.clip(labels - 1, 0, z.size - 1)
    other_closed = (labels > 0) & (labels != labels[pit]) & dry[terminals]
    overrides = get_world_overrides(world_dir)
    edits = list(overrides.get("elevation_nudges") or []) + list(terrain_operations(overrides.get("region_briefs") or []))
    blocked = stored_protection.copy()
    protection = TerrainProtection.from_world(grid, world_dir, edits)
    if protection is not None:
        blocked |= protection.mask
    for op in edits:
        if op.get("mode") == "protect" and op.get("enabled", True):
            blocked |= sculpt_protection_mask(grid, op)
    filled, _ = priority_flood(grid, elevation, dry.reshape(elevation.shape))
    neighbours = grid.neighbors8(np.arange(z.size).reshape(elevation.shape)).reshape(8, -1)
    escape = alternate_escape(pit, z, z, filled.ravel(), blocked.ravel() | other_closed, neighbours,
                              max_steps=BASIN_PATH_LIMIT, max_cut=BASIN_CUT_LIMIT_M, land=dry, sea_level=sea)
    if escape is None:
        raise ValueError(Text("No safe outlet to the sea was found within the repair limits."))
    path, heads = escape
    lowered = z[path] > heads
    cut, targets = path[lowered], heads[lowered].astype(np.float32)
    if not cut.size or np.any(other_closed[path]) or np.any(targets <= sea):
        raise ValueError(Text("No safe outlet to the sea was found within the repair limits."))
    downstream = _downstream(path[-1], receiver.ravel(), dry, other_closed | selected)
    corrected = elevation.copy()
    corrected.ravel()[cut] = targets
    after, _ = priority_flood(grid, corrected, dry.reshape(elevation.shape))
    if (after.ravel()[pit] > z[pit] + 1e-5
            or np.any(after.ravel()[other_closed] < filled.ravel()[other_closed] - 1e-5)):
        raise ValueError(Text("This outlet would also change another closed basin."))
    outside = list(dict.fromkeys([int(node) for node in path if not selected[node]] + downstream))
    route_cells = list(dict.fromkeys(path.tolist() + downstream))

    def place(indices, kind):
        mask = np.zeros(elevation.shape, dtype=bool)
        mask.ravel()[indices] = True
        return mask_place(mask, kind, whole=True)

    cuts = [{"cell": int(index), "before_m": float(z[index]), "after_m": float(target)}
            for index, target in zip(cut, targets)]
    body = {"revision": revision, "pit": pit, "cuts": cuts}
    token = hashlib.sha256(json.dumps([stamp, body], sort_keys=True).encode()).hexdigest()[:24]
    if stamp != input_stamp(world_dir, files) or revision != str((load_manifest(world_dir) or {}).get("active_revision") or "legacy"):
        raise RuntimeError(Text("This world changed after the outlet was previewed. Preview it again."))
    operations = []
    row, column = divmod(pit, width)
    for index, target in zip(cut, targets):
        y, x = divmod(int(index), width)
        operations.append({
            "id": f"basin-outlet-{token}-{index}", "mode": "footprint_target",
            "strength": 1, "target_m": float(target), "basin_outlet": True,
            "footprint": {"encoding": ENCODING, "width": width, "height": height,
                          "spans": [[y, x, x + 1]]},
        })
    preview = {**body, "token": token, "depth_m": float(max(z[cut] - targets)),
               "downstream_cells": sum(bool(dry[node]) for node in outside),
               "catchment_km2": round(float(grid.cell_area_km2.ravel()[selected].sum())),
               "basin": mask_place(selected.reshape(elevation.shape), "region", focus=(row, column), whole=True),
               "cut": place(cut, "cells"), "downstream": place(outside, "reach"),
               "place": place(route_cells, "reach")}
    return preview, operations


def verify_basin_repair(world_dir, plan, elevation, land, hyd):
    """Decline to publish an outlet whose actual ground or receivers disagree."""
    from .manifest import read_json

    with np.load(os.path.join(world_dir, "world_data.npz"), allow_pickle=False) as saved:
        old_height = saved["elevation"].ravel()
        old_land = saved["land"].ravel()
        old_basins = saved["drainage_basin_id"].ravel()
    pit = plan["pit"]
    new_height = np.asarray(elevation, dtype=np.float32).ravel()
    new_land = np.asarray(land, dtype=bool).ravel()
    new_basins = np.asarray(hyd.drainage_basin_id).ravel()
    cfg = read_json(os.path.join(world_dir, "world_config.json"), {}) or {}
    sea = float(cfg.get("sea_level_m") or 0.)
    dry_before = old_land & (old_height > sea)
    old_terminal = np.clip(old_basins - 1, 0, old_height.size - 1)
    closed = (old_basins > 0) & (old_basins != old_basins[pit]) & dry_before[old_terminal]
    if (not np.array_equal(old_land, new_land) or not np.array_equal(old_basins[closed], new_basins[closed])
            or new_basins[pit] == old_basins[pit]
            or any(new_height[row["cell"]] != np.float32(row["after_m"]) for row in plan["cuts"])):
        raise ValueError(Text("The rebuilt outlet did not match the preview or keep the other closed basins safe. No repair was saved."))
    _downstream(pit, np.asarray(hyd.channel_downstream).ravel(), new_land & (new_height > sea), closed)


BIOME_WARNING = "ecology.biome_speckle"
SHORE_WARNING = "terrain.compact_inland_seas"
BIOME_FIXED_FIELDS = ("elevation", "land", "lake", "salt_pan", "channel_receiver",
                      "ice_fraction", "precip_annual", "temp_annual")


def _finding(world_dir, check_id):
    return next((row for row in _saved_report(world_dir).get("checks", [])
                 if row.get("id") == check_id), {})


def _authored_ground(world_dir, grid):
    """Use the existing conservative saved-grid coverage for authored ground."""
    from .edit_schema import enabled_operations
    from .local_regeneration import _mask_for_operation
    from .saved_overrides import get_world_overrides
    from .region_briefs import terrain_operations

    edits = get_world_overrides(world_dir)
    operations = [*enabled_operations(edits.get("elevation_nudges") or []),
                  *terrain_operations(edits.get("region_briefs") or [])]
    for edit in enabled_operations(edits.get("feature_removals") or []):
        if edit.get("domain") == "hydrology":
            operations.append(edit)
    mask = np.zeros((grid.h, grid.w), dtype=bool)
    for edit in operations:
        covered, _reason, exact = _mask_for_operation(world_dir, grid, edit)
        if not exact and not covered.any():
            # A record without a recoverable footprint cannot prove that a
            # shoreline draft leaves the ground that record authored intact.
            mask[:] = True
            break
        mask |= covered
    return mask


def warning_draft_plan(world_dir, check_id, identifier):
    """Server-generated actions for an isolated, measured comparison."""
    from .health import REPAIR_MEASURES
    from .manifest import read_json
    from .sculpt_preview import calculate_delta
    from .terrain_footprint import encode_mask
    from .world_reproduction import enabled

    row = _finding(world_dir, check_id)
    if check_id not in (BIOME_WARNING, SHORE_WARNING) or row.get("status") != "warning":
        raise ValueError(Text("This warning has no verified repair available."))
    repair = row.get("repair") or {}
    metric = REPAIR_MEASURES[check_id]
    before = (row.get("evidence") or {}).get(metric)
    if not isinstance(before, (int, float)):
        raise ValueError(Text("This warning has no verified repair available."))
    draft = {"check": check_id, "measure": metric, "before": before,
             "overrides": {}, "settings": {}}
    if check_id == BIOME_WARNING:
        draft["settings"] = repair_plan(world_dir, check_id)["fields"]
        return draft

    settings = read_json(os.path.join(world_dir, "world_config.json"), {}) or {}
    if (settings.get("terrain_heightmap_path") or settings.get("geologic_foundation_path")
            or enabled(world_dir)):
        raise ValueError(Text("This shoreline belongs to imported or fixed ground. Its elevation is preserved."))
    if repair.get("kind") != "prepared_sculpt" or not isinstance(repair.get("edit"), dict):
        raise ValueError(Text("This warning has no verified repair available."))
    edit = {**repair["edit"], "id": f"edit_shore_repair_{identifier}", "enabled": True}
    grid, _elevation, delta = calculate_delta(world_dir, [edit])
    authored = _authored_ground(world_dir, grid)
    if (authored & (delta != 0)).any():
        raise ValueError(Text("The proposed shore edit overlaps painted or protected ground."))
    if not np.any(delta):
        raise ValueError(Text("This warning has no verified repair available."))
    draft["protected"] = encode_mask(authored) if authored.any() else None
    draft["planned_cells"] = int(np.count_nonzero(delta))
    draft["overrides"] = {"elevation_nudges": [edit]}
    return draft


def verify_warning_draft(plan, before, after):
    """Read the rebuilt draft before it ever becomes eligible for adoption."""
    from pathlib import Path
    from .terrain_footprint import decode_mask

    check_id = plan["check"]
    result = {"check": check_id, "measure": plan["measure"], "before": plan["before"],
              "planned_cells": plan.get("planned_cells")}
    with np.load(Path(before) / "world_data.npz", allow_pickle=False) as old, \
            np.load(Path(after) / "world_data.npz", allow_pickle=False) as new:
        terrain = old["elevation"] != new["elevation"]
        result["elevation_cells"] = int(terrain.sum())
        result["biome_cells"] = (int(np.count_nonzero(old["biome_id"] != new["biome_id"]))
                                 if "biome_id" in old and "biome_id" in new else None)
        unsafe = False
        if check_id == BIOME_WARNING:
            for key in BIOME_FIXED_FIELDS:
                if key in old or key in new:
                    if key not in old or key not in new or not np.array_equal(old[key], new[key], equal_nan=True):
                        unsafe = True
                        break
        elif plan.get("protected"):
            authored = decode_mask(plan["protected"], terrain.shape)
            unsafe = bool(np.any(terrain & authored)
                          or not np.array_equal(old["land"][authored], new["land"][authored]))
    finding = _finding(str(after), check_id)
    measured = (finding.get("evidence") or {}).get(plan["measure"])
    result["after"] = measured
    result["cleared"] = finding.get("status") == "pass"
    improved = (finding.get("status") in ("pass", "warning")
                and (result["cleared"] or (isinstance(measured, (float, int))
                                          and measured < plan["before"])))
    reason = None
    if unsafe:
        reason = Text("The comparison changed ground or water that this repair must preserve.")
    elif not improved:
        reason = Text("The comparison did not improve this warning.")
    if reason is not None:
        result["reason"] = str(reason)
        result["i18n"] = {"reason": reason.message()}
    result["safe_to_apply"] = reason is None
    return result
