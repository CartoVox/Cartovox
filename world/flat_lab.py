"""The Climate Lab's "change one thing" on a flat world
(docs/design/flat-worlds.md, P4).

A globe's comparison (world/climate_lab.py ``compare_climate``) re-solves
the globe's climate twice at a coarse working grid; a flat world's climate
is its own (world/flat_climate.py) and whole in a few seconds at the
world's own sheet, so it is solved twice there, on the world's saved ground,
with the one thing changed: the same answer's shape, so the Lab reads it as
it reads a globe's. Applying the change rebuilds the flat world with it
(studio_routes/flat_worlds.py ``post_flat_climate_apply``): the plates and
the author's Sculpt marks make the same ground from the same seed, so the
terrain stands still and the review says so.

What a flat world's climate reads, and so what may be changed: the global
temperature and rainfall (the greenhouse warming and the planet's water
budget, which scales the sea's evaporation), the star's flux, the year's
length, and the flat sun and spin (``flat_sun_height_km``,
``flat_sun_reach``, ``flat_season_swing``, ``flat_wind_turn_deg``,
``flat_spin_gradient``). A globe's tilt, day length, pressure and orbit do
nothing on a plane and are refused.
"""

from __future__ import annotations

import dataclasses
import math
import os
from typing import Any, Dict, Mapping

import numpy as np

from .ui_text import Text

#: The flat world's own settings a comparison may change, and their names.
FLAT_SETTINGS = {
    "flat_sun_height_km": "Sun height",
    "flat_sun_reach": "Sunlight reach",
    "flat_season_swing": "Season swing",
    "flat_wind_turn_deg": "Wind turn",
    "flat_spin_gradient": "Spin gradient",
}
#: The globe's settings a flat world's climate reads too.
SHARED_SETTINGS = ("stellar_irradiance_wm2", "year_length_days", "atmospheric_greenhouse_c",
                   "global_mean_precip_mm", "season_strength", "season_hold")


def requested(base_cfg, changes: Mapping[str, Any]):
    """``(fields, changed, rejected)`` as world/climate_lab.py
    ``requested_changes`` returns them, for a flat world's climate."""
    from .climate_lab import CHANGES, requested_changes
    from .config import clamp_field
    shared = {name: value for name, value in (changes or {}).items()
              if name in CHANGES or name in SHARED_SETTINGS}
    fields, changed, rejected = requested_changes(base_cfg, shared)
    for name, value in (changes or {}).items():
        if name in shared:
            continue
        if name not in FLAT_SETTINGS:
            rejected[name] = "not a setting a flat world's climate reads"
            continue
        try:
            number = None if isinstance(value, bool) else float(value)
        except (TypeError, ValueError):
            number = None
        if number is None or not math.isfinite(number):
            rejected[name] = f"{FLAT_SETTINGS[name].lower()} must be a number"
            continue
        wanted = clamp_field(name, number)[0]
        fields[name] = wanted
        changed[name] = {"label": FLAT_SETTINGS[name], "field": name,
                         "from": getattr(base_cfg, name, None), "to": wanted}
    return fields, changed, rejected


def _saved(world_dir: str):
    from .config import load_saved_config
    from .flat_library import saved_grid
    from .manifest import read_json
    cfg, _migration = load_saved_config(
        read_json(os.path.join(world_dir, "world_config.json"), {}) or {})
    path = os.path.join(world_dir, "world_data.npz")
    if not os.path.isfile(path):
        raise FileNotFoundError("This flat world has no saved ground to compare on")
    with np.load(path, allow_pickle=False) as data:
        elevation = np.asarray(data["elevation"], dtype=float)
        land = np.asarray(data["land"], dtype=bool)
        inside = np.asarray(data["flat_inside"], dtype=bool) if "flat_inside" in data.files else None
    grid = saved_grid(world_dir, {"flat_inside": inside} if inside is not None else None)
    return cfg, grid, elevation, land


def _ice(grid, clim, land) -> np.ndarray:
    """Each cell's ice: the year's share of months its sea freezes, or its
    land under an ice cap."""
    from .biomes import BIOME_INDEX
    sea = grid.inside & ~land
    ice = np.where(sea, clim.sea_ice_months / 12.0, 0.0)
    return np.where(land & (clim.biome == BIOME_INDEX["ice_cap"]), 1.0, ice)


def compare(world_dir: str, changes: Mapping[str, Any]) -> Dict[str, Any]:
    """The flat world's climate solved as it is and with one change, on its
    saved ground and its own sheet, and the difference, in
    world/climate_lab.py ``compare_climate``'s shape."""
    from . import flat_climate, flat_sun
    from .climate_lab import SCHEMA_VERSION, _comparison_maps, _locations_from
    base_cfg, grid, elevation, land = _saved(world_dir)
    fields, changed, rejected = requested(base_cfg, changes)
    if not fields:
        raise ValueError("Nothing comparable was changed. Comparable on a flat world: "
                         + ", ".join(sorted(["global_temperature_change_c",
                                             "global_rainfall_change_pct", *SHARED_SETTINGS,
                                             *FLAT_SETTINGS])))
    after_cfg = dataclasses.replace(base_cfg, **fields)
    globe_biomes = None
    if grid.edge == "ring" and base_cfg.ring_globe_land_mode.endswith("_biomes"):
        from .ringworld import globe_floor
        _, globe_biomes = globe_floor(grid, base_cfg, world_dir)
    solved = []
    for cfg in (base_cfg, after_cfg):
        sun = flat_sun.sunlight(grid, cfg)
        clim = flat_climate.simulate(grid, cfg, sun, elevation, land, globe_biomes=globe_biomes)
        solved.append({"temp_annual": clim.temperature_c, "precip_annual": clim.precipitation_mm,
                       "ice_fraction": _ice(grid, clim, land)})
    inside = grid.inside
    area = inside.astype(float)
    comparisons = []
    for key, label, unit, digits in (
            ("temp_annual", "Annual mean temperature", "C", 2),
            ("precip_annual", "Annual rainfall", "mm", 1),
            ("ice_fraction", "Ice cover", "share", 4)):
        first = np.where(inside, solved[0][key], 0.0)
        second = np.where(inside, solved[1][key], 0.0)
        difference = second - first
        on_land = land & np.isfinite(difference)
        found = _locations_from(on_land, difference, difference.shape, unit)
        comparisons.append({
            "field": key, "label": label, "unit": unit,
            "before_mean": round(float(np.average(first, weights=area)), digits),
            "after_mean": round(float(np.average(second, weights=area)), digits),
            "mean_change": round(float(np.average(difference, weights=area)), digits),
            "land_mean_change": (round(float(difference[land].mean()), digits)
                                 if land.any() else None),
            "largest_changes": found["locations"],
            **({"maps": _comparison_maps(first, second, land, key, inside)}
               if key in ("temp_annual", "precip_annual") else {}),
        })
    return {
        "schema_version": SCHEMA_VERSION, "flat_world": True,
        "changed": changed, "rejected": rejected,
        "resolution": {"width": grid.w, "height": grid.h},
        "comparisons": comparisons,
        "note": Text("The ground is held fixed and taken from this flat world, so the only "
                     "difference between the two runs is what you changed. Both are solved on "
                     "the world's own sheet, {width} x {height} cells.",
                     width=grid.w, height=grid.h),
    }


def plan(world_dir: str, changes: Mapping[str, Any]) -> Dict[str, Any]:
    """What applying a compared change writes into the flat world's config,
    in world/climate_lab.py ``apply_plan``'s shape. ValueError when nothing
    would change."""
    from .climate_lab import change_label
    base_cfg, _grid, _elevation, _land = _saved(world_dir)
    fields, changed, rejected = requested(base_cfg, changes)
    if rejected:
        raise ValueError("; ".join(f"{name}: {why}" for name, why in rejected.items()))
    if not fields:
        raise ValueError("Nothing was changed. Pick a parameter and a value.")
    if all(getattr(base_cfg, field, None) == value for field, value in fields.items()):
        raise ValueError("This world already has that climate setting.")
    return {"fields": fields, "changed": changed, "label": change_label(changed)}


def current_settings(world_dir: str) -> Dict[str, Any]:
    """A flat world's own value of each setting its comparison may change."""
    from .config import load_saved_config
    from .manifest import read_json
    cfg, _migration = load_saved_config(
        read_json(os.path.join(world_dir, "world_config.json"), {}) or {})
    names = (*SHARED_SETTINGS, *FLAT_SETTINGS)
    return {name: getattr(cfg, name) for name in names
            if isinstance(getattr(cfg, name, None), (int, float))
            and not isinstance(getattr(cfg, name), bool)}
