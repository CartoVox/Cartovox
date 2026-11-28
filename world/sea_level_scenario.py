"""Reversible coastline scenarios derived from a saved canonical world.

The saved ``land`` mask is the canonical coastline. Scenario masks compare
that state with the saved elevation at a selected sea-level delta; they never
write either field or imply that downstream climate, rivers, settlements, or
politics have been re-simulated.
"""

from __future__ import annotations

from typing import Any

import numpy as np


SEA_LEVEL_DELTAS_M = (-200, -100, -50, -20, 0, 20, 50, 100, 200)
SEA_LEVEL_SCENARIO_SCHEMA_VERSION = 1


def validate_sea_level_delta(value: Any) -> float:
    """Return one of the deliberately bounded scenario deltas."""
    try:
        delta = float(value)
    except (TypeError, ValueError) as error:
        raise ValueError("sea-level delta must be a number") from error
    allowed = {float(item) for item in SEA_LEVEL_DELTAS_M}
    if delta not in allowed:
        choices = ", ".join(f"{item:+d}" for item in SEA_LEVEL_DELTAS_M)
        raise ValueError(f"sea-level delta must be one of {choices} metres")
    return delta


def scenario_coast(elevation: np.ndarray, canonical_land: np.ndarray,
                   delta_m: float) -> np.ndarray:
    """The land of a monotonic what-if coastline at any sea-level delta.

    The rule :func:`scenario_fields` applies to its bounded choices, for a
    caller with its own range (the Coast Lab's lowstand slider, -120 to 0 m):
    a rise only submerges canonical land, a fall only exposes canonical water.
    """
    elevation = np.asarray(elevation, dtype=float)
    canonical_land = np.asarray(canonical_land, dtype=bool)
    if elevation.ndim != 2 or canonical_land.shape != elevation.shape:
        raise ValueError("elevation and canonical land must share a 2D grid")
    delta = float(delta_m)
    if not np.isfinite(delta):
        raise ValueError("sea-level delta must be a number")
    finite = np.isfinite(elevation)
    if delta > 0.0:
        return canonical_land & finite & (elevation > delta)
    if delta < 0.0:
        return canonical_land | (finite & (elevation > delta))
    return canonical_land.copy()


def stage_rise(elevation: np.ndarray, land: np.ndarray, rise_m: float,
               connected: np.ndarray) -> list[dict[str, Any]]:
    """Encode an explicitly accepted scenario as ordinary undoable Sculpt edits.

    Saved terrain uses sea level zero. Lowering every height by the rise gives
    the new datum at any build resolution. Preserve enclosed low basins that
    the event's water could not enter as low land above that datum.
    """
    from .terrain_footprint import MAX_SPANS, encode_mask
    rise = float(rise_m)
    if not np.isfinite(rise) or not 1 <= rise <= 300:
        raise ValueError("Choose a rise between 1 and 300 metres.")
    scenario_land = scenario_coast(elevation, land, rise)
    operation = {"mode": "footprint_delta", "strength": 1.0,
                 "action": "sea_level_rise", "delta_m": -rise,
                 "footprint": encode_mask(np.ones((1, 1), dtype=bool))}
    dry_basins = land & ~scenario_land & ~connected
    edits = [operation]
    if np.any(dry_basins):
        footprint = encode_mask(dry_basins)
        spans = footprint["spans"]
        for start in range(0, len(spans), MAX_SPANS):
            edits.append({**operation, "delta_m": 0.0, "floor_m": 0.1,
                          "footprint": {**footprint, "spans": spans[start:start + MAX_SPANS]}})
    return edits


def scenario_fields(elevation: np.ndarray, canonical_land: np.ndarray,
                    delta_m: float) -> dict[str, np.ndarray]:
    """Calculate a monotonic what-if coastline without changing canon.

    A positive delta can only submerge canonical land. A negative delta can
    only expose canonical water. The zero scenario is therefore exactly the
    saved land mask even for an imported or legacy world whose mask does not
    perfectly match a fresh ``elevation > 0`` classification.
    """
    elevation = np.asarray(elevation, dtype=float)
    canonical_land = np.asarray(canonical_land, dtype=bool)
    delta = validate_sea_level_delta(delta_m)
    scenario_land = scenario_coast(elevation, canonical_land, delta)
    exposed = scenario_land & ~canonical_land
    submerged = canonical_land & ~scenario_land
    stable_land = canonical_land & scenario_land
    state = np.zeros(elevation.shape, dtype=np.float32)
    state[stable_land] = 1.0
    state[exposed] = 2.0
    state[submerged] = 3.0
    change = exposed.astype(np.float32) - submerged.astype(np.float32)
    return {
        "scenario_land": scenario_land,
        "sea_level_surface_state": state,
        "sea_level_change_class": change,
        "sea_level_relative_elevation_m": elevation - delta,
    }


def spherical_cell_areas_km2(shape: tuple[int, int],
                             radius_km: float) -> np.ndarray:
    """Return exact latitude-band cell areas for an equirectangular grid."""
    height, width = (int(shape[0]), int(shape[1]))
    radius = float(radius_km)
    if height < 1 or width < 1 or not np.isfinite(radius) or radius <= 0.0:
        raise ValueError("grid dimensions and radius must be positive")
    latitude_edges = np.linspace(np.pi / 2.0, -np.pi / 2.0, height + 1)
    band_area = (
        radius * radius * (2.0 * np.pi / width)
        * np.abs(np.sin(latitude_edges[:-1]) - np.sin(latitude_edges[1:]))
    )
    return np.repeat(band_area[:, None], width, axis=1)


def scenario_metrics(elevation: np.ndarray, canonical_land: np.ndarray,
                     delta_m: float, radius_km: float = 6371.0) -> dict:
    """Summarize exposed and submerged area on the saved simulation grid."""
    result = scenario_fields(elevation, canonical_land, delta_m)
    canonical = np.asarray(canonical_land, dtype=bool)
    scenario = result["scenario_land"]
    areas = spherical_cell_areas_km2(canonical.shape, radius_km)
    exposed = scenario & ~canonical
    submerged = canonical & ~scenario
    canonical_area = float(np.sum(areas[canonical]))
    return _metrics_from_masks(
        scenario, exposed, submerged, areas, canonical_area,
        delta_m)


def _metrics_from_masks(scenario: np.ndarray, exposed: np.ndarray,
                        submerged: np.ndarray,
                        areas: np.ndarray, canonical_area: float,
                        delta_m: float) -> dict:
    scenario_area = float(np.sum(areas[scenario]))
    changed_area = float(np.sum(areas[exposed | submerged]))
    return {
        "schema_version": SEA_LEVEL_SCENARIO_SCHEMA_VERSION,
        "delta_m": float(validate_sea_level_delta(delta_m)),
        "canonical_land_area_km2": canonical_area,
        "scenario_land_area_km2": scenario_area,
        "exposed_area_km2": float(np.sum(areas[exposed])),
        "submerged_area_km2": float(np.sum(areas[submerged])),
        "net_land_change_km2": scenario_area - canonical_area,
        "changed_area_km2": changed_area,
        "canonical_world_changed": False,
        "downstream_systems_resimulated": False,
    }


def scenario_parameter(elevation: np.ndarray, canonical_land: np.ndarray,
                       radius_km: float = 6371.0) -> dict:
    """Build the dashboard's bounded parameter and per-choice area evidence."""
    elevation = np.asarray(elevation, dtype=float)
    canonical_land = np.asarray(canonical_land, dtype=bool)
    areas = spherical_cell_areas_km2(canonical_land.shape, radius_km)
    canonical_area = float(np.sum(areas[canonical_land]))
    options = []
    for delta in SEA_LEVEL_DELTAS_M:
        scenario = scenario_fields(elevation, canonical_land, delta)[
            "scenario_land"]
        exposed = scenario & ~canonical_land
        submerged = canonical_land & ~scenario
        metrics = _metrics_from_masks(
            scenario, exposed, submerged, areas, canonical_area, delta)
        label = "Canonical (0 m)" if delta == 0 else (
            f"{abs(delta)} m lower" if delta < 0 else f"{delta} m higher")
        options.append({
            "key": str(delta),
            "label": label,
            "delta_m": delta,
            "metrics": [
                {
                    "label": "Exposed",
                    "value": metrics["exposed_area_km2"],
                    "unit": "km²",
                },
                {
                    "label": "Submerged",
                    "value": metrics["submerged_area_km2"],
                    "unit": "km²",
                },
                {
                    "label": "Net land change",
                    "value": metrics["net_land_change_km2"],
                    "unit": "km²",
                    "signed": True,
                },
            ],
            "scenario": metrics,
        })
    return {
        "key": "sea_level_delta", "label": "Sea level from canon",
        "default": "0", "options": options,
        "note": (
            "Preview only. Canonical elevation, coastline, revisions, and "
            "downstream simulations remain unchanged."
        ),
    }
