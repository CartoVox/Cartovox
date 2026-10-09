"""Evidence for a bounded climate/hydrology solve on the finished terrain.

Historic erosion runs once. Present climate is solved on the result, and water
is routed again without further erosion. This is not iterative landscape or
climate equilibrium; author climate interventions remain explicit overrides.
"""
from __future__ import annotations

import hashlib
import numpy as np

MODEL_VERSION = 1
FILE = "climate_coupling.json"


def field_fingerprint(values, *, mask=False):
    """Identity at archive precision, independent of array layout and endianness."""
    array = np.ascontiguousarray(values, dtype=np.uint8 if mask else "<f4")
    value = hashlib.sha256(str(array.shape).encode("ascii"))
    value.update(array.tobytes())
    return value.hexdigest()


def terrain_change(grid, before, after, land, lapse_rate):
    from .measurements import area_mean
    difference = np.asarray(after) - np.asarray(before)
    absolute = np.abs(difference)
    return {
        "changed_cells": int(np.count_nonzero(difference)),
        "land_mean_absolute_m": area_mean(absolute, grid.cell_area_km2, land),
        "land_max_absolute_m": float(absolute[land].max()) if land.any() else 0.,
        "land_mean_absolute_lapse_estimate_c": area_mean(
            np.abs(np.maximum(after, 0) - np.maximum(before, 0)) * lapse_rate / 1000,
            grid.cell_area_km2, land),
    }


def report(grid, initial, final, land, climate, *, recomputed):
    return {
        "schema_version": MODEL_VERSION,
        "method": "final_terrain_climate_and_fixed_terrain_routing",
        "climate_passes": 2 if recomputed else 1,
        "final_routing_erosion_passes": 0 if recomputed else None,
        "terrain_change": initial,
        "shape": [grid.h, grid.w], "radius_km": grid.radius_km,
        "final_fields": {
            "elevation": field_fingerprint(final),
            "land": field_fingerprint(land, mask=True),
            "temp_annual": field_fingerprint(climate.temp_annual),
            "precip_annual": field_fingerprint(climate.precip_annual),
        },
        "scope": "One erosion history, then climate on final terrain and water routing without further erosion; not iterative equilibrium.",
    }


def saved_check(root, archive):
    import json
    from .scientific_validation import InvariantResult
    if "climate_coupling_schema" not in archive:
        return InvariantResult("climate.final_terrain", "warning",
                               "This world predates final-terrain climate evidence", {})
    try:
        with open(root / FILE, encoding="utf-8") as handle:
            evidence = json.load(handle)
        if evidence["schema_version"] != MODEL_VERSION or int(archive["climate_coupling_schema"]) != MODEL_VERSION:
            raise ValueError("Unsupported coupling evidence version")
        if evidence["climate_passes"] not in (1, 2):
            raise ValueError("The climate pass count is invalid")
        if evidence["climate_passes"] == 2 and evidence["final_routing_erosion_passes"] != 0:
            raise ValueError("Final water routing must not erode the climate's terrain")
        if list(np.asarray(archive["elevation"]).shape) != evidence["shape"]:
            raise ValueError("The climate input grid shape is stale")
        config_path = root / "world_config.json"
        if config_path.is_file():
            with open(config_path, encoding="utf-8") as handle:
                config = json.load(handle)
            if float(config["radius_km"]) != evidence["radius_km"]:
                raise ValueError("The climate planet radius differs from the saved settings")
            summary_path = root / "world_summary.json"
            if config.get("save_json", True) and summary_path.is_file():
                with open(summary_path, encoding="utf-8") as handle:
                    summary = json.load(handle)
                if summary.get("climate_coupling") != evidence:
                    raise ValueError("The summary's climate/terrain evidence is stale")
        for key in ("elevation", "land", "temp_annual", "precip_annual"):
            if field_fingerprint(archive[key], mask=key == "land") != evidence["final_fields"][key]:
                raise ValueError(f"{key} differs from final climate/routing evidence")
    except (OSError, ValueError, KeyError, TypeError, IndexError) as error:
        return InvariantResult("climate.final_terrain", "error", str(error), {"file": FILE})
    return InvariantResult("climate.final_terrain", "pass",
                           "Saved terrain and climate agree with the final routing pass",
                           {key: evidence[key] for key in ("climate_passes", "terrain_change", "scope")})
