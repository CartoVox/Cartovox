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
