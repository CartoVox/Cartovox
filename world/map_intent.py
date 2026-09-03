"""Carry a map's meaning into the world built on it.

`map_reading` turns a coloured import into a class per cell: forest, desert,
mountains, ice and the rest. This module is where those classes reach the
simulation, in two bounded ways:

* **Relief.** Painted mountains become ridges in the imported heightfield,
  rising toward the middle of the painted range; painted ice sits on
  higher ground. The coastline the author confirmed does not move.
* **Climate steer.** After the climate model has run, rainfall and
  temperature over classed land are blended part of the way toward what the
  class implies -- wet under forest, dry under desert, cold under ice -- with
  the same per-cell factor applied to every season, so the seasonal shape the
  model solved is kept and only its level shifts. Bounds are explicit and
  recorded: rainfall never drops below 0.4x of the solved value nor rises
  more than the steer fraction of the way to what the class implies, and
  temperature never moves by more than ten degrees.

Everything is gated on the class sidecar that the import writes beside the
prepared heightfield. A world without an imported colour map, or with an
import made before this existed, is byte-for-byte what it was.
"""
from __future__ import annotations

import os
from typing import Any, Dict, Mapping, Optional

import numpy as np

from .map_reading import CLASS_IDS, CLASSES

SIDECAR_SUFFIX = ".classes.npz"
NO_READING = 255
PRECIP_FLOOR_FACTOR = 0.4
#: A dry solve under a painted forest can sit at 50 mm; a ratio ceiling there
#: would keep it a desert. The bound on wetting is the steer itself: never
#: more than PRECIP_STEER of the way to the class target.
PRECIP_CEILING_FACTOR = None
TEMP_LIMIT_C = 10.0
PRECIP_STEER = 0.6
TEMP_STEER = 0.5


# ---------------------------------------------------------------------------
# The sidecar
# ---------------------------------------------------------------------------

def sidecar_path(heightfield_path: str) -> str:
    """The class raster lives beside the prepared heightfield."""
    stem, _ext = os.path.splitext(str(heightfield_path))
    return stem + SIDECAR_SUFFIX


def write_sidecar(path: str, class_index: np.ndarray,
                  class_ids: Optional[Any] = None) -> str:
    """Write the class raster atomically and return its path."""
    raster = np.asarray(class_index)
    ids = np.array(list(class_ids or CLASS_IDS), dtype="U16")
    temp = path + ".tmp"
    np.savez_compressed(temp, class_index=raster.astype(np.uint8), class_ids=ids)
    # numpy appends .npz to the temporary name
    written = temp if os.path.exists(temp) else temp + ".npz"
    os.replace(written, path)
    return path


def load_sidecar(path: str) -> Optional[Dict[str, Any]]:
    """The class raster and its vocabulary, or None when absent or unreadable."""
    if not path or not os.path.isfile(path):
        return None
    try:
        with np.load(path, allow_pickle=False) as data:
            if "class_index" not in data.files:
                return None
            raster = np.asarray(data["class_index"], dtype=np.uint8)
            ids = [str(v) for v in data["class_ids"]] if "class_ids" in data.files \
                else list(CLASS_IDS)
    except (OSError, ValueError):
        return None
    if raster.ndim != 2:
        return None
    return {"class_index": raster, "class_ids": ids}


def resize_classes(class_index: np.ndarray, width: int, height: int) -> np.ndarray:
    """Nearest-neighbour resample; classes must not blend."""
    raster = np.asarray(class_index, dtype=np.uint8)
    rows = np.clip((np.arange(height) + 0.5) * raster.shape[0] / height, 0,
                   raster.shape[0] - 1).astype(int)
    cols = np.clip((np.arange(width) + 0.5) * raster.shape[1] / width, 0,
                   raster.shape[1] - 1).astype(int)
    return raster[rows][:, cols]


# ---------------------------------------------------------------------------
# From classes to leanings
# ---------------------------------------------------------------------------

def _class_lookup(class_ids) -> Dict[int, Dict[str, Any]]:
    return {index: CLASSES.get(str(cid), CLASSES["unknown"])
            for index, cid in enumerate(class_ids)}


def intent_fields(class_index: np.ndarray, land: np.ndarray, grid,
                  class_ids=None) -> Dict[str, Any]:
    """Grid-sized leanings from a grid-sized class raster.

    ``moisture`` and ``temperature`` are 0..1 with NaN where the map has no
    opinion; ``confidence`` is how much of a cell's neighbourhood carried an
    opinion after smoothing, so a lone pixel steers little and a painted
    region steers fully. ``ridge`` and ``ice`` are the painted relief masks.
    """
    raster = np.asarray(class_index, dtype=np.uint8)
    land = np.asarray(land, dtype=bool)
    lookup = _class_lookup(class_ids or CLASS_IDS)
    moisture = np.full(raster.shape, np.nan, dtype=np.float64)
    temperature = np.full(raster.shape, np.nan, dtype=np.float64)
    ridge = np.zeros(raster.shape, dtype=bool)
    ice = np.zeros(raster.shape, dtype=bool)
    for index, spec in lookup.items():
        mask = (raster == index) & land
        if not mask.any():
            continue
        if spec["moisture"] is not None:
            moisture[mask] = spec["moisture"]
        if spec["temperature"] is not None:
            temperature[mask] = spec["temperature"]
        if spec["relief"] == "ridge":
            ridge[mask] = True
        if spec["relief"] == "high":
            ice[mask] = True

    def soften(values: np.ndarray):
        weight = (~np.isnan(values)).astype(np.float64)
        filled = np.where(weight > 0, values, 0.0)
        num = grid.smooth(filled * weight, passes=3, weight=0.5)
        den = grid.smooth(weight, passes=3, weight=0.5)
        out = np.where(den > 1e-6, num / np.maximum(den, 1e-6), np.nan)
        confidence = np.clip(den, 0.0, 1.0)
        out = np.where(confidence < 0.05, np.nan, out)
        return out, confidence

    moisture_s, moisture_c = soften(moisture)
    temperature_s, temperature_c = soften(temperature)
    share = float(land.sum() and (~np.isnan(moisture) & land).sum() / land.sum())
    # Classed dry land that is neither range, ice nor marsh: a colour map has
    # no relief of its own there, and perfectly flat wet lowland reads as
    # bog, so it gets a little undulation to drain.
    lowland = np.zeros(raster.shape, dtype=bool)
    for index, spec in lookup.items():
        if spec["water"] or spec["moisture"] is None or spec["relief"] in ("ridge", "high", "low"):
            continue
        lowland |= (raster == index) & land
    return {
        "moisture": moisture_s, "moisture_confidence": moisture_c,
        "temperature": temperature_s, "temperature_confidence": temperature_c,
        "ridge": ridge, "ice": ice, "lowland": lowland,
        "classed_land_share": round(share, 4),
    }


# ---------------------------------------------------------------------------
# Relief
# ---------------------------------------------------------------------------

def apply_relief(elevation: np.ndarray, land: np.ndarray, ridge: np.ndarray,
                 ice: np.ndarray, grid, *, seed: int = 1,
                 ridge_height_m: float = 2000.0,
                 ice_height_m: float = 320.0,
                 lowland: Optional[np.ndarray] = None,
                 texture_m: float = 160.0) -> Dict[str, Any]:
    """Raise painted ranges and ice on the imported surface, in place.

    Ridges rise toward the middle of the painted range (distance to its edge,
    normalised per map), with a little noise for peaks and passes, and never
    below the ground already there. Nothing outside the painted masks moves,
    so the confirmed coastline stays exactly where it was.
    """
    from .sphere import jump_flood_distance
    elevation = np.asarray(elevation)
    land = np.asarray(land, dtype=bool)
    ridge = np.asarray(ridge, dtype=bool) & land
    ice = np.asarray(ice, dtype=bool) & land
    lowland = (np.asarray(lowland, dtype=bool) & land & ~ridge & ~ice
               if lowland is not None else np.zeros(land.shape, dtype=bool))
    report: Dict[str, Any] = {"ridge_cells": int(ridge.sum()), "ice_cells": int(ice.sum()),
                              "textured_cells": int(lowland.sum())}
    if not ridge.any() and not ice.any() and not lowland.any():
        return report
    rng = np.random.default_rng(int(seed) & 0xFFFFFFFF)
    noise = grid.smooth(rng.normal(0.0, 1.0, elevation.shape), passes=4, weight=0.5)
    span = float(noise.std()) or 1.0
    noise = np.clip(0.5 + noise / (4.0 * span), 0.0, 1.0)

    def inward(mask: np.ndarray) -> np.ndarray:
        distance, _label = jump_flood_distance(grid, ~mask)
        inside = np.where(mask, distance, 0.0)
        reach = float(np.percentile(inside[mask], 92)) if mask.any() else 1.0
        return np.clip(inside / max(reach, 1e-6), 0.0, 1.0)

    if lowland.any():
        # A gentle dome rising away from the coast, with a little grain on
        # top: water drains outward instead of pooling in random hollows,
        # which is what pure noise made of a painted forest -- a lake field.
        dome = inward(land)
        fine = grid.smooth(rng.normal(0.0, 1.0, elevation.shape), passes=2, weight=0.5)
        fine = fine / (float(fine.std()) or 1.0)
        undulation = texture_m * (0.35 + 1.3 * np.sqrt(dome)) + fine * texture_m * 0.15
        low = lowland & (elevation < 700.0)
        textured = np.where(low, np.maximum(elevation + undulation, 6.0), elevation)
        report["texture_m"] = float(texture_m)
        elevation[...] = textured

    if ridge.any():
        core = inward(ridge)
        lift = (350.0 + ridge_height_m * np.sqrt(core)) * (0.7 + 0.6 * noise)
        base = np.maximum(elevation, 120.0)
        raised = np.where(ridge, np.maximum(elevation, base + lift), elevation)
        report["ridge_added_max_m"] = round(float((raised - elevation)[ridge].max()), 1)
        elevation[...] = raised
    if ice.any():
        core = inward(ice)
        lift = ice_height_m * (0.4 + 0.6 * core)
        base = np.maximum(elevation, 40.0)
        raised = np.where(ice, np.maximum(elevation, base + lift), elevation)
        report["ice_added_max_m"] = round(float((raised - elevation)[ice].max()), 1)
        elevation[...] = raised
    return report


# ---------------------------------------------------------------------------
# Climate steer
# ---------------------------------------------------------------------------

def moisture_target_mm(moisture: np.ndarray) -> np.ndarray:
    """What a moisture leaning asks for in annual rainfall, in millimetres."""
    m = np.clip(np.asarray(moisture, dtype=np.float64), 0.0, 1.0)
    return 150.0 + np.power(m, 1.5) * 1800.0


def temperature_target_c(temperature: np.ndarray) -> np.ndarray:
    """What a temperature leaning asks for as annual mean, in Celsius."""
    t = np.clip(np.asarray(temperature, dtype=np.float64), 0.0, 1.0)
    return -12.0 + t * 40.0


def apply_climate_intent(climate, fields: Mapping[str, Any], land: np.ndarray,
                         *, precip_steer: float = PRECIP_STEER,
                         temp_steer: float = TEMP_STEER) -> Dict[str, Any]:
    """Blend the solved climate part of the way toward the map's classes.

    One factor per cell scales every rainfall field; one delta per cell shifts
    every temperature field. Both fall to nothing where the map had no
    opinion. Returns what was done, in numbers the dossier can print.
    """
    land = np.asarray(land, dtype=bool)
    moisture = np.asarray(fields["moisture"], dtype=np.float64)
    m_conf = np.asarray(fields["moisture_confidence"], dtype=np.float64)
    temperature = np.asarray(fields["temperature"], dtype=np.float64)
    t_conf = np.asarray(fields["temperature_confidence"], dtype=np.float64)

    annual = np.asarray(climate.precip_annual, dtype=np.float64)
    has_m = ~np.isnan(moisture) & land
    factor = np.ones(annual.shape, dtype=np.float64)
    if has_m.any():
        target = moisture_target_mm(np.where(has_m, moisture, 0.5))
        blended = annual + (target - annual) * precip_steer * m_conf
        raw = np.where(annual > 1e-6, blended / np.maximum(annual, 1e-6),
                       np.where(blended > 0, 1e6, 1.0))
        factor = np.where(has_m, np.maximum(raw, PRECIP_FLOOR_FACTOR), 1.0)
        # Where the solve was bone dry the ratio is meaningless; write the
        # blended value itself by scaling from a small floor.
        dry = has_m & (annual <= 1e-6)
        if dry.any():
            annual = np.where(dry, 1e-6, annual)
            factor = np.where(dry, np.maximum(blended, 0.0) / 1e-6, factor)
        # Rain over the sea is the model's; the seam between steered land and
        # its coast should not be a step.
        factor = np.where(land, factor, 1.0)

    base_temp = np.asarray(climate.temp_annual, dtype=np.float64)
    has_t = ~np.isnan(temperature) & land
    delta = np.zeros(base_temp.shape, dtype=np.float64)
    if has_t.any():
        target_t = temperature_target_c(np.where(has_t, temperature, 0.5))
        raw_delta = (target_t - base_temp) * temp_steer * t_conf
        delta = np.where(has_t, np.clip(raw_delta, -TEMP_LIMIT_C, TEMP_LIMIT_C), 0.0)

    changed_precip = bool(np.any(factor != 1.0))
    changed_temp = bool(np.any(delta != 0.0))
    if changed_precip:
        for name in ("precip_annual", "precip_wettest", "precip_driest",
                     "precip_warm_season", "precip_cold_season",
                     "precip_cold_half", "precip_warm_half",
                     "precip_ocean_source_mm", "precip_recycled_source_mm",
                     "precip_unresolved_source_mm"):
            value = getattr(climate, name, None)
            if isinstance(value, np.ndarray) and value.shape == factor.shape:
                setattr(climate, name, (value * factor).astype(value.dtype, copy=False))
        for season in (vars(climate).get("seasons") or {}).values():
            for key in ("precip_mm", "precip_raw", "precip_source_raw"):
                value = season.get(key)
                if isinstance(value, np.ndarray) and value.shape == factor.shape:
                    season[key] = (value * factor).astype(value.dtype, copy=False)
    if changed_temp:
        for name in ("temp_annual", "temp_warmest", "temp_coldest"):
            value = getattr(climate, name, None)
            if isinstance(value, np.ndarray) and value.shape == delta.shape:
                setattr(climate, name, (value + delta).astype(value.dtype, copy=False))
        for season in (vars(climate).get("seasons") or {}).values():
            value = season.get("temperature")
            if isinstance(value, np.ndarray) and value.shape == delta.shape:
                season["temperature"] = (value + delta).astype(value.dtype, copy=False)

    steered = has_m | has_t
    # Ratios are only meaningful where something fell to begin with.
    measured = has_m & (annual >= 5.0)
    return {
        "applied": bool(changed_precip or changed_temp),
        "steered_land_share": round(float(steered[land].mean()) if land.any() else 0.0, 4),
        "rainfall_factor_range": [round(float(factor[measured].min()), 3),
                                  round(float(factor[measured].max()), 3)] if measured.any() else None,
        "rainfall_factor_mean": round(float(factor[measured].mean()), 3) if measured.any() else None,
        "temperature_shift_range_c": [round(float(delta[has_t].min()), 2),
                                      round(float(delta[has_t].max()), 2)] if has_t.any() else None,
        "rainfall_change_mm_range": [
            round(float(((annual * factor) - annual)[has_m].min()), 1),
            round(float(((annual * factor) - annual)[has_m].max()), 1)] if has_m.any() else None,
        "bounds": {
            "rainfall_floor_factor": PRECIP_FLOOR_FACTOR,
            "rainfall_ceiling": "never more than the steer fraction of the way to the class target",
            "temperature_shift_c": TEMP_LIMIT_C,
            "rainfall_steer": precip_steer,
            "temperature_steer": temp_steer,
        },
        "note": ("Rainfall and temperature over classed land were blended part "
                 "of the way toward what the map's classes imply, with one "
                 "factor per cell applied to every season. Unclassed land and "
                 "the sea are the model's own."),
    }
