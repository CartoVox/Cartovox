"""Height targets and saved brush levels shared by the sculptors."""

import math
import os
import threading

import numpy as np

from .manifest import atomic_write_json, read_json
from .ui_text import Text

TARGET_MODES = ("set", "raise-to", "lower-to")
HEIGHT_TOOLS = ("raise", "lower", "flatten")
MIN_HEIGHT_M, MAX_HEIGHT_M = -12000.0, 12000.0
PALETTE_LIMIT = 6
_palette_lock = threading.Lock()


def level_metres(value):
    try:
        metres = float(value)
    except (TypeError, ValueError):
        metres = math.nan
    if not math.isfinite(metres) or not MIN_HEIGHT_M <= metres <= MAX_HEIGHT_M:
        raise ValueError(Text("Enter a height between {low} and {high} metres",
                              low=int(MIN_HEIGHT_M), high=int(MAX_HEIGHT_M)))
    return round(metres, 2)


def target_fields(operation, tool):
    mode = operation.get("height_mode")
    if mode in (None, "relative") or tool not in HEIGHT_TOOLS:
        return {}
    if mode not in TARGET_MODES:
        raise ValueError(Text("Choose Set, Raise to or Lower to for the height brush"))
    return {"height_mode": mode, "target_m": level_metres(operation.get("target_m"))}


def height_gap(ground, mode, target_m):
    gap = target_m - ground
    if mode == "raise-to":
        return np.maximum(gap, 0.0)
    if mode == "lower-to":
        return np.minimum(gap, 0.0)
    return gap


def palette(world_dir, action="read", level=None):
    if action not in ("read", "add", "remove"):
        raise ValueError(Text("Choose whether to save or remove a height level"))
    path = os.path.join(world_dir, "sculpt_levels.json")
    with _palette_lock:
        levels = read_json(path, [])
        if action == "read":
            return levels
        metres = level_metres(level)
        updated = [height for height in levels if height != metres]
        if action == "add":
            if len(updated) >= PALETTE_LIMIT:
                raise ValueError(Text("Remove a saved level before adding another"))
            updated.append(metres)
        updated.sort()
        if updated != levels:
            atomic_write_json(path, updated)
        return updated
