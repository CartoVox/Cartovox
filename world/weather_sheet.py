"""The weather sheet a world keeps: its chosen year of weather.

The Weather panel and the Travel tab both draw a year of storms from a seed
and three dials. Without a sheet those live only in the session, and a
player who found a year they liked had to write the seed on paper. The sheet
saves that choice beside the world, in ``weather_sheet.json``, so the same
year greets them next time and the Travel tab plans by it too.

The sheet is the only thing this module writes, and it is never read by the
simulation: forgetting it, or never saving one, leaves every saved field and
every map exactly as it was. When a sheet exists, anything a caller leaves
blank is taken from it; anything a caller states wins.
"""

from __future__ import annotations

import os
from typing import Any, Dict, Mapping, Optional

from .manifest import atomic_write_json, read_json

WEATHER_SHEET_SCHEMA_VERSION = 1
WEATHER_SHEET_FILE = "weather_sheet.json"

DIALS = ("frequency", "intensity", "variability")


def _blank(value: Any) -> bool:
    return value is None or value == ""


def sheet_path(world_dir: str) -> str:
    return os.path.join(world_dir, WEATHER_SHEET_FILE)


def default_sheet(world_dir: str) -> Dict[str, Any]:
    """What the world plays by when nothing has been saved."""
    from .weather_events import OPTION_LIMITS
    from .weather_year import DEFAULT_STEPS
    from .config import load_saved_config
    config, _ = load_saved_config(read_json(os.path.join(world_dir, "world_config.json"), {}) or {})
    return {
        "schema_version": WEATHER_SHEET_SCHEMA_VERSION,
        "saved": False,
        "seed": int(config.seed),
        "world_seed": int(config.seed),
        "frequency": OPTION_LIMITS["frequency"][2],
        "intensity": OPTION_LIMITS["intensity"][2],
        "variability": OPTION_LIMITS["variability"][2],
        "steps": DEFAULT_STEPS,
        "label": "",
        "note": ("No weather sheet is saved; the world plays its own seed with "
                 "the normal dials. Save one to keep a year you like."),
    }


def load_weather_sheet(world_dir: str) -> Dict[str, Any]:
    """The saved sheet, or the defaults marked as unsaved."""
    defaults = default_sheet(world_dir)
    raw = read_json(sheet_path(world_dir), None)
    if not isinstance(raw, Mapping):
        return defaults
    sheet = dict(defaults)
    try:
        sheet.update(_validated(world_dir, raw, defaults))
    except ValueError:
        # A hand-edited sheet that no longer parses is ignored rather than
        # breaking the year; the next save replaces it.
        return defaults
    sheet["saved"] = True
    sheet["note"] = (f"Saved weather sheet: seed {sheet['seed']}"
                     + (f" · {sheet['label']}" if sheet["label"] else "")
                     + ". The Weather panel and the Travel tab both play by it.")
    return sheet


def _validated(world_dir: str, body: Mapping[str, Any],
               defaults: Mapping[str, Any]) -> Dict[str, Any]:
    from .weather_events import normalise_option, normalise_seed
    from .weather_year import normalise_steps
    out: Dict[str, Any] = {}
    out["seed"] = normalise_seed(body.get("seed"), defaults["seed"])
    for dial in DIALS:
        value = body.get(dial)
        out[dial] = (defaults[dial] if _blank(value)
                     else normalise_option(dial, value))
    steps = body.get("steps")
    out["steps"] = defaults["steps"] if _blank(steps) else normalise_steps(steps)
    label = body.get("label", defaults.get("label", ""))
    if label is None:
        label = ""
    if not isinstance(label, str):
        raise ValueError("label must be text")
    out["label"] = label.strip()[:120]
    return out


def save_weather_sheet(world_dir: str, body: Mapping[str, Any]) -> Dict[str, Any]:
    """Validate and write the sheet; returns it as it will be read back."""
    if not os.path.isdir(world_dir):
        raise FileNotFoundError("World not found")
    defaults = default_sheet(world_dir)
    values = _validated(world_dir, body or {}, defaults)
    atomic_write_json(sheet_path(world_dir), {
        "schema_version": WEATHER_SHEET_SCHEMA_VERSION, **values})
    return load_weather_sheet(world_dir)


def clear_weather_sheet(world_dir: str) -> Dict[str, Any]:
    """Forget the sheet; the world returns to its own seed and normal dials."""
    try:
        os.remove(sheet_path(world_dir))
    except FileNotFoundError:
        pass
    return load_weather_sheet(world_dir)


def update_weather_sheet(world_dir: str, body: Mapping[str, Any]) -> Dict[str, Any]:
    """The mutation route's one entry point: save, or clear when asked."""
    if body and body.get("clear"):
        return clear_weather_sheet(world_dir)
    return save_weather_sheet(world_dir, body)


def resolve_weather_options(world_dir: str, *, seed: Any = None,
                            frequency: Any = None, intensity: Any = None,
                            variability: Any = None) -> Dict[str, Any]:
    """Explicit values win; blanks fall back to the saved sheet, then defaults.

    Returned values are still raw (the callers normalise them), so a caller's
    bad input is refused by name exactly as before a sheet existed.
    """
    sheet = load_weather_sheet(world_dir)
    resolved = {
        "seed": sheet["seed"] if _blank(seed) else seed,
        "frequency": sheet["frequency"] if _blank(frequency) else frequency,
        "intensity": sheet["intensity"] if _blank(intensity) else intensity,
        "variability": sheet["variability"] if _blank(variability) else variability,
        "sheet_saved": bool(sheet["saved"]),
    }
    return resolved
