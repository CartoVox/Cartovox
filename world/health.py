"""Evidence-backed quality checks for a finished simulated world.

The health report is intentionally diagnostic rather than prescriptive.  A
warning means "look here before adopting this world", not "this geography is
impossible".  Every non-global finding carries a map location and suggested
layer so Studio can take the author directly to the evidence.
"""

from __future__ import annotations

import os
from collections import Counter
from typing import Any, Dict, Iterable, Mapping, Optional, Sequence

import numpy as np

from .analysis import label_components
from .config import CONFIG, apply_dict_overrides
from .manifest import atomic_write_json, read_json
from .sphere import Grid
from .tectonics import ARC, COLLIDE, RIDGE, SUBDUCT


SCHEMA_VERSION = 4
FINDING_SCHEMA_VERSION = 1
_PENALTIES = {"error": 18, "warning": 5}

# Passed checks read as assurances; findings must name the actual problem. A
# positive title beside a warning icon forced authors to read the body merely
# to discover what failed.
_ISSUE_TITLES = {
    "data.production_resolution": "Committed world source resolution is too low",
    "data.field_shapes": "Simulation fields use incompatible grids",
    "data.finite_fields": "Core numerical fields contain invalid values",
    "terrain.land_water_balance": "The land or water surface has collapsed",
    "terrain.elevation_range": "Relief exceeds the compact model's calibrated range",
    "terrain.compact_inland_seas": "A large inland sea is unusually compact",
    "climate.nonnegative_precipitation": "Annual precipitation contains negative values",
    "climate.water_budget": "Global precipitation misses the configured water budget",
    "climate.moisture_budget_closure": "Moisture ledger is inconsistent",
    "climate.moisture_source_closure": "Rainfall source fields do not reproduce precipitation",
    "climate.moisture_transport_drift": "Numerical moisture transport needs review",
    "climate.unresolved_moisture": "Wet regions rely heavily on unresolved moisture",
    "climate.temperature_range": "Surface temperature exceeds compact-model rails",
    "climate.ice_target": "Realized ice cover misses the requested target",
    "ecology.biome_speckle": "Biome map contains isolated-cell noise",
    "hydrology.river_presence": "Land drainage produced no mapped river channels",
    "hydrology.river_standing_water_overlap": "River channels overlap standing water",
    "hydrology.dominant_basin": "One drainage basin overwhelms the land surface",
    "hydrology.river_loops": "River paths loop back on themselves",
    "hydrology.hairpin_turns": "River routing contains repeated raster hairpins",
    "hydrology.orthogonal_turns": "River geometry contains too many right-angle elbows",
    "hydrology.channel_graph": "The canonical channel graph contains invalid links or cycles",
    "hydrology.basin_coverage": "Some land cells lack a drainage basin",
    "hydrology.lake_outlets": "Lake outlets disagree with solved water regimes",
    "hydrology.lake_water_balance": "Lake water budgets do not conserve mass",
    "hydrology.reach_monotonicity": "Some river reaches flow uphill on the delivered terrain",
    "hydrology.dry_channel_heights": "Dry river channels climb the delivered terrain or lack valid evidence",
    "hydrology.network_form": "The river network branches outside the dendritic band",
    "civilization.suitability_bounds": "Settlement suitability escaped its normalized range",
    "civilization.hearths_on_land": "Civilization cradles were placed in open water",
    "tectonics.finite_motion_fields": "Plate motion fields contain invalid values",
    "tectonics.spreading_ridges_present": "The plate network has no spreading ridges",
    "tectonics.ridge_swell_signal_positive": "Ridge swell signal is missing",
    "tectonics.trench_low_tail_deepens": "Subduction trench signal is missing",
    "tectonics.collision_uplift_signal_positive": "Continental collision uplift is missing",
    "tectonics.leading_edge_uplift_signal_positive": "Leading-edge mountain uplift is missing",
    "tectonics.triple_junction_topology_only": "Plate junction topology is implausible",
    "tectonics.plate_motion_correlated_with_primary_ridges": "Plate motion is not coherent around primary ridges",
    "tectonics.primary_ridges_realized_as_divergent_boundaries": "Primary ridges did not resolve as divergent boundaries",
    "tectonics.coastal_elevation_transition_present": "Coasts lack an intermediate elevation transition",
    "tectonics.finite_foundation_fields": "Deep-time foundation fields contain invalid values",
}


def _json_number(value: Any, digits: int = 3) -> Optional[float]:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return round(number, digits) if np.isfinite(number) else None


def _location(grid: Grid, row: int, column: int, layer: str) -> Dict[str, Any]:
    row = int(np.clip(row, 0, grid.h - 1))
    column = int(column) % grid.w
    return {
        "row": row,
        "column": column,
        "latitude": round(float(grid.lat2d_deg[row, column]), 4),
        "longitude": round(float(grid.lon2d_deg[row, column]), 4),
        "layer": layer,
    }


def _first_location(grid: Grid, mask: np.ndarray,
                    layer: str) -> Optional[Dict[str, Any]]:
    cells = np.argwhere(mask)
    return _location(grid, *cells[0], layer) if cells.size else None


def _peak_location(grid: Grid, field: np.ndarray, mask: np.ndarray,
                   layer: str) -> Optional[Dict[str, Any]]:
    if not np.asarray(mask, dtype=bool).any():
        return None
    scored = np.where(mask, np.asarray(field, dtype=float), -np.inf)
    row, column = np.unravel_index(int(np.nanargmax(scored)), scored.shape)
    return _location(grid, row, column, layer)


class _Report:
    def __init__(self, source: str):
        self.source = source
        self.checks: list[Dict[str, Any]] = []

    def add(self, check_id: str, system: str, status: str, title: str,
            message: str, *, evidence: Optional[Mapping[str, Any]] = None,
            expectation: str = "", suggested_action: str = "",
            location: Optional[Mapping[str, Any]] = None,
            repair: Optional[Mapping[str, Any]] = None,
            affected_count: Optional[int] = None,
            affected_share: Optional[float] = None,
            units: Optional[str] = None,
            confidence: str = "high", caveat: str = "") -> None:
        if status not in {"pass", "warning", "error", "info", "not_applicable"}:
            raise ValueError(f"Unknown health status: {status}")
        if status in {"warning", "error"}:
            title = _ISSUE_TITLES.get(check_id, title)
        item: Dict[str, Any] = {
            "finding_schema_version": FINDING_SCHEMA_VERSION,
            "id": check_id,
            "system": system,
            "status": status,
            "category": ("health_failure" if status in {"warning", "error"}
                         else "health_check"),
            "severity": status if status in {"warning", "error"} else "none",
            "confidence": confidence,
            "score_effect": -_PENALTIES.get(status, 0),
            "title": title,
            "message": message,
            "affected_count": affected_count,
            "affected_share": affected_share,
            "units": units,
            "evidence": dict(evidence or {}),
            "caveat": caveat,
            "recommended_action": suggested_action,
        }
        if expectation:
            item["expectation"] = expectation
        if suggested_action:
            item["suggested_action"] = suggested_action
        if location:
            item["location"] = dict(location)
        if repair and location and status == "warning":
            item["repair"] = dict(repair)
        self.checks.append(item)

    def finish(self, model_scope: Sequence[Mapping[str, Any]]) -> Dict[str, Any]:
        counts = {
            "errors": sum(c["status"] == "error" for c in self.checks),
            "warnings": sum(c["status"] == "warning" for c in self.checks),
            "passed": sum(c["status"] == "pass" for c in self.checks),
            "information": sum(c["status"] in {"info", "not_applicable"}
                               for c in self.checks),
        }
        counts["physical_contradictions"] = sum(
            c["status"] == "error" and c["evidence"].get("failure_kind") == "physical_contradiction"
            for c in self.checks)
        penalty = sum(_PENALTIES.get(c["status"], 0) for c in self.checks)
        score = max(0, 100 - penalty)
        status = "attention" if counts["errors"] else (
            "review" if counts["warnings"] else "healthy")
        if status == "healthy":
            summary = "No blocking anomalies were detected; review the informational model limits."
        elif status == "review":
            summary = (f"{counts['warnings']} unusual pattern"
                       f"{'s deserve' if counts['warnings'] != 1 else ' deserves'} an author review.")
        elif counts["physical_contradictions"]:
            physical = counts["physical_contradictions"]
            other = counts["errors"] - physical
            summary = (f"{physical} physical contradiction{'s' if physical != 1 else ''} "
                       "should be resolved before treating this world as coherent."
                       + (f" {other} additional error{'s' if other != 1 else ''} needs review."
                          if other else ""))
        else:
            summary = (f"{counts['errors']} integrity issue"
                       f"{'s' if counts['errors'] != 1 else ''} should be resolved before export.")
        return {
            "schema_version": SCHEMA_VERSION,
            "finding_schema_version": FINDING_SCHEMA_VERSION,
            "generated_from": self.source,
            "status": status,
            "score": score,
            "counts": counts,
            "summary": summary,
            "checks": self.checks,
            "model_scope": list(model_scope),
        }


def _area_average(grid: Grid, field: np.ndarray,
                  mask: Optional[np.ndarray] = None) -> float:
    values = np.asarray(field, dtype=float)
    valid = np.isfinite(values)
    if mask is not None:
        valid &= np.asarray(mask, dtype=bool)
    if not valid.any():
        return float("nan")
    return float(np.average(values[valid], weights=grid.cell_area_km2[valid]))


def _core_checks(report: _Report, grid: Grid, arrays: Mapping[str, np.ndarray],
                 cfg: Any) -> None:
    expected = (grid.h, grid.w)
    undersampled = grid.w < 720 or grid.h < 360
    report.add(
        "data.production_resolution", "Data integrity",
        "warning" if undersampled else "pass",
        "The committed world has atlas-quality source resolution",
        (f"The saved simulation grid is only {grid.w} by {grid.h}; relief, "
         "biomes, coastlines, rivers, and data exports will look coarse."
         if undersampled else
         f"The {grid.w} by {grid.h} source grid can support crisp finished maps."),
        evidence={"width": grid.w, "height": grid.h,
                  "recommended_minimum": [720, 360]},
        expectation="Committed worlds should use at least the Quick tier's 720 by 360 grid.",
        suggested_action="Regenerate from the same seed with Quick or Full quality; Preview grids are not archival outputs.",
    )
    wrong_shapes = {
        key: list(np.asarray(value).shape)
        for key, value in arrays.items()
        if np.asarray(value).ndim >= 2 and np.asarray(value).shape != expected
    }
    report.add(
        "data.field_shapes", "Data integrity",
        "error" if wrong_shapes else "pass",
        "Simulation fields share one grid",
        ("Some saved fields do not match the configured world grid."
         if wrong_shapes else f"All inspected fields use the {grid.w} by {grid.h} grid."),
        evidence={"expected_shape": list(expected), "mismatches": wrong_shapes},
        expectation="Every cell field must align before layers can be compared.",
        suggested_action="Regenerate the world data from its recorded configuration.",
    )

    finite_keys = [key for key in (
        "elevation", "temp_annual", "temp_warmest", "temp_coldest",
        "precip_annual", "drainage_km2", "suitability") if key in arrays]
    invalid: Dict[str, int] = {}
    first = None
    for key in finite_keys:
        value = np.asarray(arrays[key])
        if value.shape != expected:
            continue
        bad = ~np.isfinite(value)
        if bad.any():
            invalid[key] = int(bad.sum())
            first = first or _first_location(
                grid, bad, "temperature" if key.startswith("temp") else "relief")
    report.add(
        "data.finite_fields", "Data integrity", "error" if invalid else "pass",
        "Core numerical fields are finite",
        ("Non-finite values would make map layers and exports unreliable."
         if invalid else f"{len(finite_keys)} core numerical fields contain no NaN or infinity."),
        evidence={"invalid_cells": invalid}, location=first,
        suggested_action="Regenerate; if this repeats, inspect the first marked cell and upstream solver.",
    )

    land = np.asarray(arrays.get("land", np.zeros(expected)), dtype=bool)
    if land.shape != expected:
        land = np.zeros(expected, dtype=bool)
    land_share = _area_average(grid, land.astype(float))
    degenerate = not land.any() or land.all()
    report.add(
        "terrain.land_water_balance", "Terrain", "error" if degenerate else "pass",
        "The planet contains land and open water",
        ("The land mask collapsed to a single surface type."
         if degenerate else f"Land covers {land_share * 100.0:.1f}% of the planetary surface."),
        evidence={"land_fraction": _json_number(land_share, 5),
                  "configured_target": _json_number(getattr(cfg, "target_land_fraction", None), 5)},
        expectation="A normal world needs both terrain and hydrosphere cells.",
        suggested_action="Review sea level, target land fraction, or the imported terrain threshold.",
    )

    if "elevation" in arrays and np.asarray(arrays["elevation"]).shape == expected:
        elev = np.asarray(arrays["elevation"], dtype=float)
        finite = np.isfinite(elev)
        if finite.any():
            lo, hi = float(np.nanmin(elev)), float(np.nanmax(elev))
            extreme = (elev < -30000.0) | (elev > 30000.0)
            unusual = (elev < -15000.0) | (elev > 15000.0)
            status = "error" if extreme.any() else ("warning" if unusual.any() else "pass")
            report.add(
                "terrain.elevation_range", "Terrain", status,
                "Elevation remains inside planetary relief rails",
                (f"Relief spans {lo:,.0f} to {hi:,.0f} metres."
                 + (" This is unusually extreme for the compact crust model."
                    if status != "pass" else "")),
                evidence={"minimum_m": round(lo, 1), "maximum_m": round(hi, 1)},
                location=_first_location(grid, extreme if extreme.any() else unusual, "relief"),
                expectation="The compact tectonic model is calibrated for roughly Earth-like relief.",
                suggested_action="Inspect terrain import scaling or tectonic relief multipliers.",
            )

    _compact_inland_water_check(report, grid, land)


def _compact_inland_water_check(report: _Report, grid: Grid,
                                land: np.ndarray) -> None:
    """Find large, near-circular enclosed seas on a cheap diagnostic grid."""
    stride = max(1, int(np.ceil(grid.h / 180.0)))
    water = ~land[::stride, ::stride]
    diagnostic = Grid(water.shape[1], water.shape[0], grid.radius_km)
    labels, components = label_components(diagnostic, water, min_area_km2=1.5e5)
    if len(components) <= 1:
        report.add(
            "terrain.compact_inland_seas", "Terrain", "pass",
            "No oversized circular inland sea was detected",
            "Enclosed water bodies are below the diagnostic size and compactness threshold.")
        return

    findings = []
    # The largest connected water component is the primary ocean. Other large
    # components are enclosed basins, even if a continent divides ocean basins.
    for component in components[1:]:
        mask = labels == component["id"]
        east_edge = mask != np.roll(mask, -1, axis=1)
        south_edge = np.zeros_like(mask)
        south_edge[:-1] = mask[:-1] != mask[1:]
        perimeter = (float(east_edge.sum()) * diagnostic.dlat_km
                     + float((south_edge * diagnostic.dlon_km).sum()))
        circularity = (4.0 * np.pi * component["area_km2"]
                       / max(perimeter * perimeter, 1.0))
        # Pixelated circles on the intentionally low-resolution diagnostic
        # grid measure near 0.5 rather than the analytic value of 1.0.
        if component["area_km2"] >= 2.5e5 and circularity >= 0.48:
            findings.append((component, circularity))
    if not findings:
        report.add(
            "terrain.compact_inland_seas", "Terrain", "pass",
            "Large inland seas have articulated outlines",
            "No enclosed sea combines exceptional area with high circular compactness.")
        return
    component, circularity = max(findings, key=lambda item: item[0]["area_km2"])
    row = int(np.clip(round((90.0 - component["centroid_lat"]) / 180.0 * grid.h),
                      0, grid.h - 1))
    column = int(round((component["centroid_lon"] + 180.0) / 360.0 * grid.w)) % grid.w
    report.add(
        "terrain.compact_inland_seas", "Terrain", "warning",
        "A large inland sea is unusually compact",
        "Large, nearly radial basins can reveal the generator's construction unless the shape is intentional.",
        evidence={"area_km2": round(component["area_km2"]),
                  "circularity": round(circularity, 3)},
        location=_location(grid, row, column, "relief"),
        expectation="Large enclosed seas usually develop elongated arms, shelves, and multiple lobes.",
        suggested_action="Inspect the marked basin; keep it for lore or reshape it with the basin/coast tools.",
        repair={
            "kind": "guided_sculpt",
            "tool": "roughen",
            "radius_km": int(np.clip(
                np.sqrt(component["area_km2"] / np.pi) * 0.38, 200, 800)),
            "intensity_m": 500,
            "bearing_deg": 45,
            "title": "Break up the basin outline",
            "guidance": (
                "Use one light terrain-detail stroke along the most artificial "
                "shore segment, then inspect the result before adding another."),
        },
    )


def _tectonic_checks(report: _Report, grid: Grid,
                     arrays: Mapping[str, np.ndarray],
                     provenance: Optional[Mapping[str, Any]]) -> None:
    checks = dict((provenance or {}).get("checks") or {})
    titles = {
        "finite_motion_fields": "Plate motion fields are finite",
        "spreading_ridges_present": "The plate network contains spreading ridges",
        "ridge_swell_signal_positive": "Ridges produce a positive seafloor swell",
        "trench_low_tail_deepens": "Subduction produces a deep trench signal",
        "collision_uplift_signal_positive": "Continental collisions produce uplift",
        "leading_edge_uplift_signal_positive": "Continental leading edges produce mountain uplift",
        "triple_junction_topology_only": "Plate junctions are topologically plausible",
        "plate_motion_correlated_with_primary_ridges": "Plate motions are correlated around primary spreading systems",
        "primary_ridges_realized_as_divergent_boundaries": "Primary spreading systems resolve as divergent boundaries",
        "coastal_elevation_transition_present": "Coasts retain intermediate elevation between mountains and deep water",
        "finite_foundation_fields": "Deep-time foundation fields are finite",
        "terrain_relief_derived_from_plate_model": "Relief is causally derived from plates",
        "coastline_derived_from_plate_model": "Coastline is causally derived from plates",
    }
    for key, value in checks.items():
        if key not in titles:
            continue
        if value is None:
            status = "not_applicable"
            message = "This signal cannot be tested for the current terrain source."
        elif value:
            status = "pass"
            message = "The recorded tectonic evidence satisfies this check."
        elif key in {"terrain_relief_derived_from_plate_model",
                     "coastline_derived_from_plate_model"}:
            status = "info"
            message = "This is an explicit model-scope limit, not a corrupt result."
        else:
            status = "error" if key in {"finite_motion_fields", "finite_foundation_fields"} else "warning"
            message = "The expected physical or topological signal was not found."
        location = None
        btype = arrays.get("boundary_type")
        intensity = arrays.get("boundary_intensity")
        if btype is not None and np.asarray(btype).shape == (grid.h, grid.w):
            kinds: Iterable[int] = ()
            if key == "ridge_swell_signal_positive" or key == "spreading_ridges_present":
                kinds = (RIDGE,)
            elif key == "trench_low_tail_deepens":
                kinds = (SUBDUCT, ARC)
            elif key == "collision_uplift_signal_positive":
                kinds = (COLLIDE,)
            elif key == "leading_edge_uplift_signal_positive":
                kinds = (SUBDUCT,)
            mask = np.isin(btype, list(kinds)) if kinds else np.zeros_like(btype, dtype=bool)
            location = _peak_location(
                grid, intensity if intensity is not None else mask.astype(float),
                mask, "tectonics")
        report.add(
            f"tectonics.{key}", "Tectonics", status, titles[key], message,
            location=location,
            suggested_action=("Open the tectonics layer at the marked boundary and compare it with relief."
                              if status in {"warning", "error"} else ""),
        )


def _climate_checks(report: _Report, grid: Grid,
                    arrays: Mapping[str, np.ndarray], cfg: Any) -> None:
    if "precip_annual" in arrays:
        precip = np.asarray(arrays["precip_annual"], dtype=float)
        if not np.isfinite(precip).any():
            report.add(
                "climate.precipitation_checks", "Climate", "not_applicable",
                "Precipitation checks could not run",
                "The data-integrity check already reports that no finite precipitation cells are available.")
            precip = None
    else:
        precip = None
    if precip is not None:
        negative = np.isfinite(precip) & (precip < -1e-6)
        report.add(
            "climate.nonnegative_precipitation", "Climate",
            "error" if negative.any() else "pass",
            "Annual precipitation is non-negative",
            ("Negative precipitation was found."
             if negative.any() else "The annual precipitation field contains no negative water flux."),
            evidence={"negative_cells": int(negative.sum())},
            location=_first_location(grid, negative, "precipitation"),
            suggested_action="Inspect climate normalization and moisture transport.",
        )
        mean = _area_average(grid, precip)
        target = float(getattr(cfg, "global_mean_precip_mm", mean))
        deviation = abs(mean - target) / max(abs(target), 1.0)
        status = "error" if deviation > 0.20 else ("warning" if deviation > 0.07 else "pass")
        report.add(
            "climate.water_budget", "Climate", status,
            "Global precipitation matches the configured water budget",
            f"Area-weighted precipitation is {mean:,.0f} mm/year against a {target:,.0f} mm/year target.",
            evidence={"mean_mm_year": round(mean, 2), "target_mm_year": round(target, 2),
                      "relative_deviation": round(deviation, 4)},
            expectation="The calibrated global mean should remain within 7% of its target.",
            suggested_action="Review precipitation calibration or unusual atmosphere settings.",
        )

        source_keys = (
            "precip_ocean_source_mm", "precip_recycled_source_mm",
            "precip_unresolved_source_mm")
        if all(key in arrays for key in source_keys):
            source_sum = sum(np.asarray(arrays[key], dtype=float)
                             for key in source_keys)
            residual = source_sum - precip
            relative = float(np.nanmax(np.abs(residual))
                             / max(float(np.nanmax(precip)), 1.0))
            bad = np.isfinite(residual) & (
                np.abs(residual) > np.maximum(0.5, np.abs(precip) * 1e-3))
            report.add(
                "climate.moisture_source_closure", "Climate",
                "error" if bad.any() else "pass",
                "Moisture source fields reproduce annual precipitation",
                (f"The largest source-field mismatch is {np.nanmax(np.abs(residual)):.3f} mm/year."
                 if bad.any() else
                 "Ocean, recycled, and unresolved source fields sum to annual rainfall."),
                evidence={
                    "maximum_absolute_residual_mm_year": _json_number(
                        np.nanmax(np.abs(residual)), 6),
                    "maximum_relative_residual": _json_number(relative, 8),
                    "tolerance": "max(0.5 mm/year, 0.1% of local precipitation)",
                },
                location=_first_location(grid, bad, "precipitation"),
                suggested_action=(
                    "Regenerate the climate provenance fields; do not use "
                    "source fractions from this save until they close."),
            )

        if "moisture_unresolved_fraction" in arrays:
            unresolved = np.asarray(
                arrays["moisture_unresolved_fraction"], dtype=float)
            land = np.asarray(arrays.get("land", np.zeros_like(precip)), dtype=bool)
            heavy = land & (precip > 1500.0) & (unresolved > 0.15)
            report.add(
                "climate.unresolved_moisture", "Climate",
                "warning" if heavy.any() else "pass",
                "Wet regions have attributable moisture sources",
                (f"{int(heavy.sum())} wet land cells receive over 15% unresolved moisture."
                 if heavy.any() else
                 "No heavily-rained land cell exceeds the unresolved-moisture threshold."),
                evidence={"affected_cells": int(heavy.sum()),
                          "unresolved_fraction_threshold": 0.15,
                          "precipitation_threshold_mm_year": 1500.0},
                affected_count=int(heavy.sum()),
                affected_share=float(heavy.sum() / max(int(land.sum()), 1)),
                location=_peak_location(grid, unresolved, heavy, "precipitation"),
                suggested_action=(
                    "Inspect source fractions and the numerical transport "
                    "adjustment before accepting broad unresolved regions."),
            )

    if "moisture_budget_closure_relative" in arrays:
        closure = float(np.ravel(np.asarray(
            arrays["moisture_budget_closure_relative"], dtype=float))[0])
        tolerance = 1e-8
        report.add(
            "climate.moisture_budget_closure", "Climate",
            "error" if not np.isfinite(closure) or closure > tolerance else "pass",
            "Moisture ledger is internally consistent",
            f"The ledger residual is {closure:.3g} against {tolerance:.0e}; measured numerical drift is included, so this is not independent physical conservation.",
            evidence={"relative_residual": _json_number(closure, 12),
                      "tolerance": tolerance},
            suggested_action=(
                "Inspect moisture_provenance.json and the transport accounting "
                "before comparing rainfall source fractions."),
        )

    if "moisture_transport_gross_relative" in arrays:
        drift = float(np.ravel(arrays["moisture_transport_gross_relative"])[0])
        report.add(
            "climate.moisture_transport_drift", "Climate",
            "error" if not np.isfinite(drift) or drift < 0 else "warning" if drift > 0.05 else "pass",
            "Numerical moisture transport drift is below the review threshold",
            f"Gross absolute transport drift is {drift:.3g} of declared ocean plus recycled sources. The 5% review threshold is a reporting policy, not a calibrated physical tolerance; spatial cancellations remain possible.",
            evidence={"gross_absolute_to_physical_source": _json_number(drift, 12),
                      "review_threshold": 0.05},
            suggested_action="Inspect signed and gross drift by operation in moisture_provenance.json before interpreting rainfall sources.",
        )

    if "temp_annual" in arrays:
        temp = np.asarray(arrays["temp_annual"], dtype=float)
        if not np.isfinite(temp).any():
            report.add(
                "climate.temperature_checks", "Climate", "not_applicable",
                "Temperature checks could not run",
                "The data-integrity check already reports that no finite temperature cells are available.")
            temp = None
    else:
        temp = None
    if temp is not None:
        extreme = np.isfinite(temp) & ((temp < -180.0) | (temp > 150.0))
        unusual = np.isfinite(temp) & ((temp < -100.0) | (temp > 80.0))
        status = "error" if extreme.any() else ("warning" if unusual.any() else "pass")
        report.add(
            "climate.temperature_range", "Climate", status,
            "Surface temperature remains inside compact-model rails",
            f"Annual cell temperatures span {np.nanmin(temp):.1f} to {np.nanmax(temp):.1f} °C.",
            evidence={"minimum_c": _json_number(np.nanmin(temp), 2),
                      "maximum_c": _json_number(np.nanmax(temp), 2)},
            location=_first_location(grid, extreme if extreme.any() else unusual, "temperature"),
            suggested_action="Review stellar flux, pressure, greenhouse forcing, and elevation scaling.",
        )

    if all(key in arrays for key in (
            "temp_annual", "temp_warmest", "temp_coldest")):
        annual = np.asarray(arrays["temp_annual"], dtype=float)
        warmest = np.asarray(arrays["temp_warmest"], dtype=float)
        coldest = np.asarray(arrays["temp_coldest"], dtype=float)
        compatible = all(field.shape == (grid.h, grid.w)
                         for field in (annual, warmest, coldest))
        finite = np.isfinite(annual) & np.isfinite(warmest) & np.isfinite(coldest)
        invalid = (finite & ((warmest < annual - 0.01)
                             | (coldest > annual + 0.01))) if compatible else np.zeros(
                                 (grid.h, grid.w), dtype=bool)
        count = int(invalid.sum())
        share = count / max(int(finite.sum()), 1) if compatible else 0.0
        report.add(
            "climate.season_ordering", "Climate", "error" if count else "pass",
            "Seasonal temperature extrema bracket the annual mean",
            (f"{count} cells report a warmest season below the annual mean or "
             "a coldest season above it." if count else
             "Every finite cell's warmest and coldest seasons bracket its annual mean."),
            evidence={"invalid_cells": count,
                      "relation": "warmest >= annual >= coldest"},
            affected_count=count, affected_share=round(share, 5), units="cells",
            location=_first_location(grid, invalid, "temperature") if count else None,
            expectation="Seasonal extrema must contain the annual aggregate.",
            suggested_action=(
                "Regenerate the climate fields and inspect seasonal aggregation "
                "at the marked cell."),
        )

    _earth_extreme_checks(report, grid, arrays)

    target_ice = float(getattr(cfg, "target_ice_fraction", -1.0))
    if "ice_fraction" in arrays and target_ice >= 0.0:
        realized = _area_average(grid, arrays["ice_fraction"])
        difference = abs(realized - target_ice)
        status = "warning" if difference > 0.015 else "pass"
        report.add(
            "climate.ice_target", "Climate", status,
            "Realized ice cover matches the requested target",
            f"Ice covers {realized * 100:.1f}% versus a {target_ice * 100:.1f}% target.",
            evidence={"realized_fraction": round(realized, 5),
                      "target_fraction": round(target_ice, 5)},
            suggested_action="Review the ice target temperature calibration.",
        )
    else:
        report.add(
            "climate.ice_target", "Climate", "info",
            "Ice cover is emergent",
            "No explicit ice percentage was requested; ice follows the simulated temperature field.")


def _current_solver_check(report: _Report, solver: Optional[Mapping[str, Any]]) -> None:
    """How far from solved the ocean-current streamfunction stopped.

    The solve runs a fixed number of sweeps. Its residual is reported, not
    judged: there is no measured threshold past which the currents read
    wrong, so this is information, as the solver note in the scope says.
    """
    if not solver:
        return
    residual = float(solver.get("relative_residual") or 0.0)
    change = float(solver.get("last_step_relative_change") or 0.0)
    report.add(
        "climate.current_solver", "Climate", "info",
        "Ocean-current solve residual",
        (f"The wind-driven circulation stopped after {int(solver.get('iterations') or 0)} sweeps "
         f"with a residual of {residual * 100:.1f}% of its forcing; the last sweep still moved "
         f"the solution by {change * 100:.2f}%."),
        evidence={key: (round(float(value), 6) if isinstance(value, float) else value)
                  for key, value in solver.items()},
        expectation=("A fixed sweep budget, not a tolerance: the gyres' shape settles long before the "
                     "residual reaches zero. More current iterations lower it at the cost of time."),
    )


def _local_solve_check(report: _Report, solves: Optional[Sequence[Mapping[str, Any]]]) -> None:
    """Which windows of the climate a local rebuild solved again (world/local_climate.py).

    Information, not a judgement: inside each window the climate is the
    saved world's with the edit's own effect added, and outside it the
    climate is the last full rebuild's, cell for cell.
    """
    if not solves:
        return
    cells = sum(int((row.get("window") or {}).get("cells") or 0) for row in solves)
    report.add(
        "climate.local_solves", "Climate", "info",
        "Climate solved again around local edits",
        (f"{len(solves)} local rebuild{'s' if len(solves) != 1 else ''} since the last full one "
         f"solved the climate again in windows of {cells:,} cells in all; outside them the "
         "climate is the last full rebuild's."),
        evidence={"solves": [{"window": row.get("window"),
                              "rain_changed_cells": row.get("rain_changed_cells"),
                              "max_rain_change_mm": row.get("max_rain_change_mm"),
                              "max_temperature_change_c": row.get("max_temperature_change_c")}
                             for row in solves]},
        expectation=("Each window holds the saved world's moisture at its frame and the planet's "
                     "rainfall calibration, ice and ocean currents; a full rebuild solves the "
                     "whole planet again."),
    )


#: A closed basin whose sink is this many cells or fewer is reported as a pit.
PIT_MAX_CELLS = 3


def _closed_basin_check(report: _Report, grid: Grid, hydrology: Any, cfg: Any) -> None:
    """Closed basins, told apart by shape: broad sinks, and pits.

    Every closed basin here is one whose water balance closes by evaporation
    -- the lake model keeps no closed lake that its inflow would overfill --
    so the balance cannot tell a real one from a hole the relief generator
    left. Shape can say something: a real endorheic basin is broad, and a
    sink of one to three cells hundreds of metres deep is usually a pit.
    Some pits are real (rift and basin-and-range sinks are narrow and deep),
    so this is information with the lever that drains them, never a fault.
    """
    conditioning = getattr(hydrology, "conditioning", None) if hydrology is not None else None
    basins = {int(basin.id): basin for basin in (getattr(conditioning, "basins", None) or [])}
    closed = [lake for lake in (getattr(hydrology, "lake_nodes", None) or [])
              if not lake.hydrologically_open and int(lake.basin_id) in basins]
    if not closed:
        return
    # Settled lakes are pools within depressions; several closed pools can
    # share one depression, which is still one sink of its own shape.
    sinks = [basins[basin_id] for basin_id in sorted({int(lake.basin_id) for lake in closed})]
    pits = [basin for basin in sinks if len(basin.cells) <= PIT_MAX_CELLS]
    broad = len(sinks) - len(pits)
    breach = float(getattr(cfg, "hydro_breach_max_depth_m", 0.0) or 0.0)
    evidence: Dict[str, Any] = {
        "closed_basins": len(sinks), "broad_basins": broad, "pits": len(pits),
        "pit_max_cells": PIT_MAX_CELLS, "breach_max_depth_m": breach,
        "regimes": dict(sorted(Counter(str(lake.regime) for lake in closed).items())),
    }
    location = None
    counted = (f"{len(sinks):,} closed basins end" if len(sinks) != 1 else "1 closed basin ends")
    message = f"{counted} in a lake or salt pan, {'all broad sinks' if len(sinks) != 1 else 'a broad sink'}."
    action = ""
    if pits:
        depths = np.array([float(basin.maximum_depth_m) for basin in pits])
        evidence.update(pit_depth_median_m=round(float(np.median(depths))),
                        pit_depth_p75_m=round(float(np.percentile(depths, 75))),
                        pit_depth_max_m=round(float(depths.max())))
        deepest = pits[int(np.argmax(depths))]
        row, column = divmod(int(deepest.pit), grid.w)
        location = _location(grid, row, column, "relief")
        span = {2: "two", 3: "three", 4: "four"}.get(PIT_MAX_CELLS, str(PIT_MAX_CELLS))
        message = (f"{counted} in a lake or salt pan: {broad:,} broad "
                   f"sink{'s' if broad != 1 else ''} and {len(pits):,} pit{'s' if len(pits) != 1 else ''} "
                   f"of one to {span} cells, {evidence['pit_depth_median_m']:,} m deep at the median.")
        # The same lever drains any broad sink as shallow, and says so.
        level = evidence["pit_depth_p75_m"]
        swept = sum(len(basin.cells) > PIT_MAX_CELLS and float(basin.maximum_depth_m) <= level
                    for basin in sinks)
        evidence["broad_basins_within_p75"] = int(swept)
        action = (f"To drain pits into the rivers around them, raise hydro_breach_max_depth_m "
                  f"(now {breach:g} m); {level:,} m would breach about three in four"
                  + ("." if not swept else ", and the broad sink with it." if broad == 1
                     else ", and every broad sink with them." if swept == broad
                     else f", and {swept:,} of the {broad:,} broad sinks with them."))
    report.add(
        "hydrology.closed_basins", "Hydrology", "info",
        "Closed basins and pits",
        message, evidence=evidence, location=location,
        affected_count=len(pits), units="basins",
        expectation=("A real closed basin is a broad sink whose water evaporates. A sink one to "
                     "three cells wide and hundreds of metres deep is usually a pit the relief "
                     "generator left, though rift and basin-and-range sinks can be as narrow."),
        suggested_action=action,
        confidence="medium",
        caveat="Shape is the only evidence: the water balance of every closed basin closes by evaporation.",
    )


#: Earth's recorded extremes for the annual land fields, with where they are.
#: A world past one is not wrong -- another sun, tilt or atmosphere can go
#: further -- so crossing one is reported as information, never as a fault.
EARTH_EXTREMES = {
    "temp_annual_min_c": (-57.0, "about −57 °C on the East Antarctic plateau "
                                 "(Plateau Station, 1966–68)"),
    "temp_annual_max_c": (35.0, "about 34.4 °C at Dallol, Ethiopia (1960–66)"),
    "precip_annual_max_mm": (13300.0, "about 11,900 mm at Mawsynram, India, "
                                      "and 13,300 mm estimated at Lloró, Colombia"),
}


def _earth_extreme_checks(report: _Report, grid: Grid,
                          arrays: Mapping[str, np.ndarray]) -> None:
    if not {"land", "temp_annual", "precip_annual"} <= set(arrays):
        return
    land = np.asarray(arrays["land"], dtype=bool)
    temp = np.asarray(arrays["temp_annual"], dtype=float)
    rain = np.asarray(arrays["precip_annual"], dtype=float)
    usable = land & np.isfinite(temp) & np.isfinite(rain)
    if not usable.any():
        return
    coldest = float(temp[usable].min())
    hottest = float(temp[usable].max())
    wettest = float(rain[usable].max())
    beyond = []
    location = None
    for key, value, past, field, sign in (
            ("temp_annual_min_c", coldest, coldest < EARTH_EXTREMES["temp_annual_min_c"][0], temp, -1.0),
            ("temp_annual_max_c", hottest, hottest > EARTH_EXTREMES["temp_annual_max_c"][0], temp, 1.0),
            ("precip_annual_max_mm", wettest, wettest > EARTH_EXTREMES["precip_annual_max_mm"][0], rain, 1.0)):
        if past:
            beyond.append(key)
            if location is None:
                layer = "precipitation" if field is rain else "temperature"
                location = _peak_location(grid, field * sign, usable, layer)
    words = {"temp_annual_min_c": f"a coldest annual mean of {coldest:.1f} °C",
             "temp_annual_max_c": f"a hottest annual mean of {hottest:.1f} °C",
             "precip_annual_max_mm": f"up to {wettest:,.0f} mm of rain a year"}
    report.add(
        "climate.earth_extremes", "Climate", "info" if beyond else "pass",
        ("Annual land climate goes past Earth's records" if beyond
         else "Annual land climate within Earth's recorded extremes"),
        (("Beyond Earth's records: " + "; ".join(words[key] for key in beyond) + ".")
         if beyond else
         f"Land annual means run from {coldest:.1f} to {hottest:.1f} °C, with up to {wettest:,.0f} mm of rain a year."),
        evidence={"temp_annual_min_c": round(coldest, 2), "temp_annual_max_c": round(hottest, 2),
                  "precip_annual_max_mm": round(wettest, 1),
                  "earth_records": {key: value for key, (value, _where) in EARTH_EXTREMES.items()},
                  "beyond": beyond},
        location=location,
        expectation=("Earth's records: coldest annual mean " + EARTH_EXTREMES["temp_annual_min_c"][1]
                     + "; hottest " + EARTH_EXTREMES["temp_annual_max_c"][1] + "; wettest "
                     + EARTH_EXTREMES["precip_annual_max_mm"][1] + ". A world with another sun, tilt or "
                     "atmosphere can go past them; on an Earth-like world, a value beyond them is worth a look."),
    )


def _ecology_checks(report: _Report, grid: Grid,
                    arrays: Mapping[str, np.ndarray]) -> None:
    if "biome_id" not in arrays or "land" not in arrays:
        return
    biome = np.asarray(arrays["biome_id"])
    land = np.asarray(arrays["land"], dtype=bool)
    agreement = (grid.neighbors8(biome) == biome).sum(axis=0)
    speckle = land & (agreement <= 1)
    share = float(speckle.sum()) / max(int(land.sum()), 1)
    status = "warning" if share > 0.025 else "pass"
    visible_speckle = speckle & (np.abs(grid.lat2d_deg) < 72.0)
    if not visible_speckle.any():
        visible_speckle = speckle
    speckle_location = _first_location(grid, visible_speckle, "biomes")
    expectation = "Transitions may be sharp, but widespread one-cell noise is a raster artifact."
    if status == "warning" and grid.w < 1440:
        # Measured on the mountain-grain evidence seeds (2026-09-12): the same
        # world has about 40% fewer isolated cells at 1440 by 720, because a
        # mountain biome mosaic narrower than one coarse cell reads as speckle.
        expectation += (
            f" On this {grid.w} by {grid.h} grid a biome mosaic narrower than one cell, such as "
            "the alpine and montane belts of a mountain range, reads as isolated cells, so part "
            "of this share is the grid rather than the biomes; the Full tier's 1440 by 720 grid "
            "measured about 40% fewer on the same seed.")
    report.add(
        "ecology.biome_speckle", "Ecology", status,
        "Biome regions are spatially coherent",
        f"{share * 100:.2f}% of land cells are isolated from nearly all same-biome neighbours.",
        evidence={"isolated_land_cell_share": round(share, 5), "grid": [grid.w, grid.h]},
        location=speckle_location,
        expectation=expectation,
        suggested_action="Inspect the marked area; if the pattern is visible, increase biome smoothing by one pass and regenerate.",
        repair={
            "kind": "generation_setting",
            "setting": "biome_smoothing_passes",
            "value": 2,
            "title": "Smooth isolated biome cells",
            "guidance": (
                "This changes only isolated categorical biome cells; it does "
                "not blur elevation, coastlines, rivers, lakes, or climate."),
        } if status == "warning" else None,
    )


def _hydrology_checks(report: _Report, grid: Grid,
                      arrays: Mapping[str, np.ndarray], hydrology: Any = None) -> None:
    land = np.asarray(arrays.get("land", np.zeros((grid.h, grid.w))), dtype=bool)
    rivers = np.asarray(arrays.get("is_river", np.zeros_like(land)), dtype=bool)
    lakes = np.asarray(arrays.get("lake", np.zeros_like(land)), dtype=bool)
    salt_pans = np.asarray(arrays.get("salt_pan", np.zeros_like(land)), dtype=bool)
    river_cells = int(rivers.sum())
    status = "warning" if land.any() and river_cells == 0 else "pass"
    report.add(
        "hydrology.river_presence", "Hydrology", status,
        "Land drainage produces mapped river channels",
        ("No river cells crossed the configured drainage threshold."
         if status == "warning" else f"{river_cells:,} cells form the rendered river network."),
        evidence={"river_cells": river_cells},
        suggested_action="Lower the river drainage threshold or review the precipitation field.",
    )

    overlap = rivers & (lakes | salt_pans)
    overlap_cells = int(overlap.sum())
    overlap_share = overlap_cells / max(river_cells, 1)
    status = "error" if overlap_cells else "pass"
    report.add(
        "hydrology.river_standing_water_overlap", "Hydrology", status,
        "River channels terminate at standing-water shorelines",
        (f"{overlap_cells:,} river cells ({overlap_share:.1%}) also belong to a "
         "lake or salt pan."
         if overlap_cells else
         "No rendered river cell lies inside a lake or salt pan."),
        evidence={"overlap_cells": overlap_cells,
                  "river_overlap_share": round(overlap_share, 6)},
        location=_first_location(grid, overlap, "relief"),
        expectation=(
            "Incoming rivers stop at a shoreline; an open lake emits one distinct "
            "outlet reach from its spill saddle."),
        suggested_action="Rebuild this world's hydrology with the current water-system model.",
    )

    drainage = arrays.get("drainage_km2")
    if drainage is not None and land.any():
        drainage = np.asarray(drainage, dtype=float)
        max_drainage = float(np.nanmax(np.where(land, drainage, np.nan)))
        land_area = float(grid.cell_area_km2[land].sum())
        share = max_drainage / max(land_area, 1.0)
        status = "warning" if share > 0.72 else "pass"
        basin_location = _peak_location(grid, drainage, land, "relief")
        report.add(
            "hydrology.dominant_basin", "Hydrology", status,
            "No single drainage basin overwhelms the land surface",
            f"The largest recorded catchment is {share * 100:.1f}% of all land area.",
            evidence={"largest_drainage_km2": round(max_drainage),
                      "land_area_share": round(share, 4)},
            location=basin_location,
            expectation="A planet-spanning basin can be valid, but should be an intentional world-defining feature.",
            suggested_action="Inspect the outlet and divides; sculpt a saddle if regional drainage is preferred.",
            repair={
                "kind": "guided_sculpt",
                "tool": "ridge",
                "radius_km": 450,
                "intensity_m": 700,
                "bearing_deg": 45,
                "title": "Subtle drainage divide",
                "guidance": (
                    "Draw a low ridge across a plausible saddle near the marked "
                    "catchment, not directly over its river mouth: click each "
                    "point along the divide, then finish on the last one."),
            } if status == "warning" else None,
        )

    branches = list(getattr(hydrology, "river_branches", []) or [])
    if branches:
        looping = []
        sharp_turns = 0
        orthogonal_turns = 0
        routed_turns = 0
        first_turn = None
        first_orthogonal = None
        for branch in branches:
            path = np.asarray(branch.get("path", []), dtype=np.int64)
            if path.size != np.unique(path).size:
                looping.append(path)
            if path.size < 3:
                continue
            rows, columns = np.unravel_index(path, (grid.h, grid.w))
            dy = np.diff(rows).astype(float)
            dx = np.diff(columns).astype(float)
            dx[dx > grid.w / 2] -= grid.w
            dx[dx < -grid.w / 2] += grid.w
            vectors = np.column_stack((dx, -dy))
            norms = np.linalg.norm(vectors, axis=1)
            valid = (norms[:-1] > 0) & (norms[1:] > 0)
            if not valid.any():
                continue
            dots = np.einsum("ij,ij->i", vectors[:-1], vectors[1:])
            cosines = dots / np.maximum(norms[:-1] * norms[1:], 1e-9)
            sharp = valid & (cosines < -0.70)
            orthogonal = valid & (np.abs(cosines) < 0.08)
            sharp_turns += int(sharp.sum())
            orthogonal_turns += int(orthogonal.sum())
            routed_turns += int(valid.sum())
            if first_turn is None and sharp.any():
                index = int(np.flatnonzero(sharp)[0]) + 1
                first_turn = _location(grid, int(rows[index]), int(columns[index]), "relief")
            if first_orthogonal is None and orthogonal.any():
                index = int(np.flatnonzero(orthogonal)[0]) + 1
                first_orthogonal = _location(
                    grid, int(rows[index]), int(columns[index]), "relief")
        loop_location = None
        if looping:
            row, column = np.unravel_index(int(looping[0][0]), (grid.h, grid.w))
            loop_location = _location(grid, row, column, "relief")
        report.add(
            "hydrology.river_loops", "Hydrology", "error" if looping else "pass",
            "River paths do not loop back on themselves",
            (f"{len(looping)} traced branches revisit an earlier cell."
             if looping else f"All {len(branches)} traced headwater paths terminate without a loop."),
            evidence={"looping_branches": len(looping)}, location=loop_location,
            suggested_action="Inspect the conditioned basin graph and canonical channel receiver at the marked cell.",
        )
        turn_share = sharp_turns / max(routed_turns, 1)
        status = "warning" if turn_share > 0.02 else "pass"
        report.add(
            "hydrology.hairpin_turns", "Hydrology", status,
            "River routing avoids repeated raster hairpins",
            f"{turn_share * 100:.2f}% of routed bends reverse by more than about 135°.",
            evidence={"sharp_turns": sharp_turns, "routed_turns": routed_turns,
                      "sharp_turn_share": round(turn_share, 5)},
            location=first_turn,
            expectation="A few mountain hairpins are plausible; widespread reversals make rivers look synthetic.",
            suggested_action="Inspect the marked branch and smooth only the local drainage surface if needed.",
            repair={
                "kind": "guided_sculpt",
                "tool": "smooth",
                "radius_km": 150,
                "intensity_m": 500,
                "bearing_deg": 45,
                "title": "Local drainage smoothing",
                "guidance": (
                    "Apply one conservative smoothing stroke around the hairpin; "
                    "the next simulation will reroute the full drainage network."),
            } if status == "warning" else None,
        )
        raster_orthogonal_share = orthogonal_turns / max(routed_turns, 1)
        geometry_diag = dict(
            getattr(hydrology, "river_geometry_diagnostics", {}) or {})
        orthogonal_share = float(
            geometry_diag.get("orthogonal_turn_share", raster_orthogonal_share))
        status = "warning" if orthogonal_share > 0.045 else "pass"
        report.add(
            "hydrology.orthogonal_turns", "Hydrology", status,
            "River geometry is not dominated by right-angle raster elbows",
            (f"{orthogonal_share * 100:.2f}% of delivered sub-cell bends turn by "
             f"about 90 degrees (the underlying raster path is "
             f"{raster_orthogonal_share * 100:.2f}%)."),
            evidence={"orthogonal_turns": orthogonal_turns,
                      "routed_turns": routed_turns,
                      "raster_orthogonal_turn_share": round(
                          raster_orthogonal_share, 5),
                      "delivered_orthogonal_turn_share": round(
                          orthogonal_share, 5),
                      "geometry_model": geometry_diag.get("geometry", "raster centres")},
            location=first_orthogonal,
            expectation=(
                "Individual sharp bends can be real, but repeated one-cell right-angle "
                "turns reveal centre-to-centre raster routing."),
            suggested_action=(
                "Rebuild the network with continuous flow angles and sub-cell channel geometry."),
        )
    else:
        report.add(
            "hydrology.river_geometry", "Hydrology", "info",
            "Detailed river path geometry is unavailable",
            "This saved world predates path-level diagnostics; cell-level drainage checks still ran.")

    reaches = list(getattr(hydrology, "river_reaches", []) or [])
    if reaches:
        graph_loops = []
        invalid_links = []
        from .hydrology_metrics import network_downstream

        # Links through lakes are part of the graph Strahler order is
        # computed on, so they are held to the same rule.
        for reach in reaches:
            rid = int(reach.get("id", -1))
            downstream = int(reach.get("downstream_reach", -1))
            through_lake = int(reach.get("lake_outlet_reach", -1))
            if (downstream >= len(reaches) or downstream == rid
                    or through_lake >= len(reaches) or through_lake == rid):
                invalid_links.append(rid)
                continue
            cursor = rid
            seen = set()
            for _ in range(len(reaches) + 1):
                if cursor < 0:
                    break
                if cursor in seen:
                    graph_loops.append(rid)
                    break
                seen.add(cursor)
                cursor = network_downstream(reaches[cursor])
        status = "error" if graph_loops or invalid_links else "pass"
        report.add(
            "hydrology.channel_graph", "Hydrology", status,
            "The canonical channel graph is directed and acyclic",
            (f"{len(graph_loops)} reaches enter a graph cycle and "
             f"{len(invalid_links)} have an invalid downstream link."
             if status == "error" else
             f"All {len(reaches)} reaches have at most one valid downstream reach and no cycle."),
            evidence={
                "reach_count": len(reaches),
                "looping_reaches": len(graph_loops),
                "invalid_downstream_links": len(invalid_links),
                "maximum_strahler_order": max(
                    int(reach.get("stream_order", 0)) for reach in reaches),
            },
            suggested_action="Rebuild channel segmentation from the canonical receiver field.",
        )

    routing = getattr(hydrology, "delta_routing", None) or {}
    if routing.get("arms"):
        from .delta_building import check_distributaries
        found = check_distributaries(hydrology, routing, grid=grid,
                                     elevation=arrays.get("elevation"),
                                     land=arrays.get("land"))
        report.add(
            "hydrology.distributaries", "Hydrology",
            "error" if found["problems"] else "pass",
            "Delta distributaries leave their trunk, run downhill to the sea and share all its water",
            (f"{len(found['problems'])} distributary problem(s): "
             + "; ".join(found["problems"][:3])
             if found["problems"] else
             f"{found['arms']} channels over {found['deltas']} built deltas; each "
             "delta's shares sum to one and its arms carry all the water at its apex."),
            evidence=found,
            suggested_action="Rebuild the world so the deltas are planned on its final ground.",
        )

    basin_ids = getattr(hydrology, "drainage_basin_id", None)
    if basin_ids is not None:
        basin_ids = np.asarray(basin_ids)
        missing = land & (basin_ids <= 0)
        report.add(
            "hydrology.basin_coverage", "Hydrology",
            "error" if missing.any() else "pass",
            "Every land cell belongs to an outlet-defined drainage basin",
            (f"{int(missing.sum()):,} land cells lack a watershed identifier."
             if missing.any() else
             f"All land cells are assigned across {int(np.max(basin_ids)):,} watershed IDs."),
            evidence={
                "unassigned_land_cells": int(missing.sum()),
                "basin_count": int(np.max(basin_ids)),
            },
            location=_first_location(grid, missing, "drainage") if missing.any() else None,
            suggested_action="Rebuild terminal tracing from the conditioned receiver forest.",
        )

    lake_nodes = list(getattr(hydrology, "lake_nodes", []) or [])
    if lake_nodes:
        invalid_outlets = [
            node for node in lake_nodes
            if (bool(node.hydrologically_open)
                != (int(node.outlet_cell) >= 0))
        ]
        invalid_location = None
        if invalid_outlets:
            row, column = divmod(int(invalid_outlets[0].pit), grid.w)
            invalid_location = _location(grid, row, column, "drainage")
        report.add(
            "hydrology.lake_outlets", "Hydrology",
            "error" if invalid_outlets else "pass",
            "Every hydraulically open lake has one outlet and every closed lake has none",
            (f"{len(invalid_outlets)} lake nodes have an outlet inconsistent with "
             "their solved water regime."
             if invalid_outlets else
             f"All {len(lake_nodes)} lake nodes have a valid outlet topology."),
            evidence={
                "lake_nodes": len(lake_nodes),
                "open_lakes": sum(
                    bool(node.hydrologically_open) for node in lake_nodes),
                "invalid_outlets": len(invalid_outlets),
            },
            location=invalid_location,
            suggested_action="Rebuild the basin graph and lake water balance.",
        )

        residuals = []
        for node in lake_nodes:
            residual = (
                float(node.inflow_m3yr) + float(node.precipitation_m3yr)
                - float(node.evaporation_m3yr) - float(node.seepage_m3yr)
                - float(node.outflow_m3yr) - float(node.storage_change_m3yr))
            scale = max(
                abs(float(node.inflow_m3yr)) + abs(float(node.precipitation_m3yr)),
                1.0)
            residuals.append(abs(residual) / scale)
        worst = max(residuals, default=0.0)
        report.add(
            "hydrology.lake_water_balance", "Hydrology",
            "error" if worst > 1e-8 else "pass",
            "Lake water budgets conserve mass",
            f"The worst normalized lake-node balance residual is {worst:.2e}.",
            evidence={"maximum_normalized_residual": worst},
            expectation=(
                "Inflow plus direct precipitation equals evaporation, seepage, "
                "outflow, and storage change."),
            suggested_action="Inspect the lake-node routing ledger.",
        )


def _hydrology_network_checks(report: _Report, grid: Grid,
                              arrays: Mapping[str, np.ndarray],
                              reaches: Sequence[Mapping[str, Any]],
                              radius_km: float) -> None:
    """The validator's river-network metrics, scored where they can be.

    ``validate_science.py --world`` has measured these for a while and the
    documentation called them warning-level, but the health report never
    asked, so a world with rivers climbing hills scored 100. Uphill reaches
    and a non-dendritic branching ratio are warnings; Hack's exponent is
    reported for information because a single fit over every basin is a
    coarse instrument on a small world.
    """
    from .hydrology_metrics import REFERENCE_RANGES, network_form_metrics

    if not reaches:
        return
    from .channel_validation import channel_height_check
    channel = channel_height_check(arrays.get("elevation"), arrays.get("land"),
                                   arrays.get("lake"), reaches)
    location = (_location(grid, channel.location["row"], channel.location["column"], "relief")
                if channel.location else None)
    report.add(
        channel.id, "Hydrology", channel.status,
        "Dry river channels agree with the delivered terrain", channel.message,
        evidence=channel.evidence, location=location, units="m",
        affected_count=channel.evidence.get("uphill_dry_edges"),
        expectation="Every dry surface channel edge descends or is level within saved height precision.",
        suggested_action="Inspect the marked river segment, delivered relief and lake boundary; reconcile terrain, flow and lake budgets together.",
        caveat="Wet contacts are counted separately. This checks native channel cells, not spline artwork or a solved lake water surface.",
    )
    form = network_form_metrics(
        reaches, elevation=arrays.get("elevation"),
        drainage_km2=arrays.get("drainage_km2"), radius_km=radius_km)
    monotonic = form["monotonicity"]
    share = monotonic.get("uphill_share")
    if share is not None:
        low, high = REFERENCE_RANGES["reach_uphill_share"]
        status = "warning" if share > high else "pass"
        report.add(
            "hydrology.reach_monotonicity", "Hydrology", status,
            "River reaches descend on the delivered terrain",
            (f"{monotonic['uphill_count']:,} of {monotonic['reach_count']:,} "
             f"reaches ({share:.1%}) end higher than they start; the largest "
             f"rise is {monotonic['maximum_rise_m']:.0f} m."
             if monotonic["uphill_count"] else
             f"All {monotonic['reach_count']:,} reaches end at or below their start."),
            evidence={"uphill_count": int(monotonic["uphill_count"]),
                      "reach_count": int(monotonic["reach_count"]),
                      "uphill_share": round(float(share), 6),
                      "maximum_rise_m": round(float(monotonic["maximum_rise_m"]), 3),
                      "reference_range": [low, high]},
            affected_count=int(monotonic["uphill_count"]),
            affected_share=round(float(share), 6),
            expectation=("This legacy network statistic compares reach endpoints; "
                         "the separate dry-channel check assesses every native edge. "
                         "Its broad reference band is not permission for uphill dry rivers."),
            suggested_action=("Compare the routing water surface (ground and lake "
                              "levels) before attributing this to routing; heavy "
                              "sculpt edits and low-resolution grids raise it."),
            caveat="Measured on delivered elevation, not the routing water surface.",
        )
    tokunaga = form["tokunaga"]
    ratio = tokunaga.get("ratio")
    if ratio is not None:
        low, high = REFERENCE_RANGES["bifurcation_ratio_tokunaga"]
        median = form["basin_orders"].get("median")
        pooled = form["orders"].get("bifurcation_ratio_mean")

        def rounded(value):
            return round(float(value), 4) if value is not None else None

        status = "warning" if not (low <= float(ratio) <= high) else "pass"
        report.add(
            "hydrology.network_form", "Hydrology", status,
            "River networks branch like dendritic drainage",
            (f"Streams take {tokunaga['t1']:.2f} side tributaries one order "
             f"lower and {tokunaga['t2']:.2f} two orders lower, which implies "
             f"a Horton bifurcation ratio of {ratio:.2f} against a "
             f"{low:.0f}–{high:.0f} dendritic band"
             + (f"; the per-basin median is {median:.2f}." if median is not None
                else ".")),
            evidence={"bifurcation_ratio_tokunaga": rounded(ratio),
                      "tokunaga_a": rounded(tokunaga.get("a")),
                      "tokunaga_c": rounded(tokunaga.get("c")),
                      "bifurcation_ratio_basin_median": rounded(median),
                      "bifurcation_ratio_mean": rounded(pooled),
                      "stream_order_max": form["orders"].get("maximum_order"),
                      "reference_range": [low, high]},
            expectation=("Strahler stream counts fall by 3–5× per order in a "
                         "large basin."),
            suggested_action=("Side-branching follows the valley pattern of "
                              "the terrain more than the channel threshold; "
                              "see docs/HYDROLOGY-VALIDATION.md."),
            caveat=("Read from side tributaries over the whole map, so it does "
                    "not depend on where a basin stops. The per-basin median "
                    "reads low on basins of three or four orders, and the "
                    "pooled ratio runs high because many basins never reach "
                    "the top order; both are recorded, not judged."),
        )
    exponent = form["hack"].get("exponent")
    if exponent is not None:
        low, high = REFERENCE_RANGES["hack_exponent"]
        inside = low <= float(exponent) <= high
        report.add(
            "hydrology.hack_exponent", "Hydrology", "info",
            "Hack's law exponent",
            (f"Main-stem length scales with basin area to the power "
             f"{exponent:.2f} across {form['hack']['sample']} basins; the "
             f"Earth-like band is {low:.1f}–{high:.1f}"
             + ("." if inside else ", so this world sits outside it.")),
            evidence={"hack_exponent": round(float(exponent), 4),
                      "sample": int(form["hack"]["sample"]),
                      "reference_range": [low, high]},
            confidence="medium",
            caveat="One log-log fit over every terminal basin; informational only.",
        )


def _civilization_checks(report: _Report, grid: Grid,
                         arrays: Mapping[str, np.ndarray], civilization: Any = None) -> None:
    if "suitability" in arrays:
        fit = np.asarray(arrays["suitability"], dtype=float)
        bad = np.isfinite(fit) & ((fit < -1e-6) | (fit > 1.000001))
        report.add(
            "civilization.suitability_bounds", "Civilization",
            "error" if bad.any() else "pass",
            "Settlement suitability remains normalized",
            ("Suitability escaped the expected zero-to-one interval."
             if bad.any() else "All saved suitability values lie between zero and one."),
            evidence={"out_of_bounds_cells": int(bad.sum())},
            location=_first_location(grid, bad, "civilization"),
            suggested_action="Inspect civilization suitability normalization.",
        )
    hearths = list(getattr(civilization, "cradles", []) or [])
    if hearths and "land" in arrays:
        land = np.asarray(arrays["land"], dtype=bool)
        misplaced = []
        for hearth in hearths:
            if isinstance(hearth, Mapping):
                row = hearth.get("row", hearth.get("y"))
                column = hearth.get("column", hearth.get("col", hearth.get("x")))
            else:
                try:
                    row, column = hearth[:2]
                except (TypeError, ValueError):
                    continue
            if row is not None and column is not None and not land[int(row), int(column)]:
                misplaced.append((int(row), int(column)))
        report.add(
            "civilization.hearths_on_land", "Civilization",
            "error" if misplaced else "pass",
            "Civilization cradles begin on land",
            (f"{len(misplaced)} cradle locations fall on open water."
             if misplaced else f"All {len(hearths)} civilization cradles begin on land."),
            evidence={"misplaced_hearths": len(misplaced)},
            location=_location(grid, *misplaced[0], "civilization") if misplaced else None,
            suggested_action="Re-run cradle selection after hydrology and coastline changes.",
        )


def build_simulation_health(
        grid: Grid, cfg: Any, *, elevation: np.ndarray, land: np.ndarray,
        climate: Any = None, hydrology: Any = None, civilization: Any = None,
        settlement: Any = None, biome_id: Optional[np.ndarray] = None,
        tectonics: Any = None,
        tectonic_provenance: Optional[Mapping[str, Any]] = None,
        arrays: Optional[Mapping[str, np.ndarray]] = None,
        river_reaches: Optional[Sequence[Mapping[str, Any]]] = None,
        source: str = "live simulation") -> Dict[str, Any]:
    """Build a JSON-safe health report from live objects or supplied fields.

    ``river_reaches`` are the channel-graph reaches: the live hydrology's
    records during a build, or the saved ``hydrology_graph.json`` reaches for
    a world inspected later. When neither is available the network checks
    are skipped rather than guessed.
    """
    fields: Dict[str, np.ndarray] = dict(arrays or {})
    if river_reaches is None and hydrology is not None:
        river_reaches = getattr(hydrology, "river_reaches", None)
    fields.setdefault("elevation", np.asarray(elevation))
    fields.setdefault("land", np.asarray(land))
    if climate is not None:
        for key, attribute in (
                ("temp_annual", "temp_annual"),
                ("temp_warmest", "temp_warmest"),
                ("temp_coldest", "temp_coldest"),
                ("precip_annual", "precip_annual"),
                ("ice_fraction", "ice_fraction")):
            if hasattr(climate, attribute):
                fields.setdefault(key, np.asarray(getattr(climate, attribute)))
        for key in (
                "precip_ocean_source_mm", "precip_recycled_source_mm",
                "precip_unresolved_source_mm", "moisture_unresolved_fraction"):
            if hasattr(climate, key):
                fields.setdefault(key, np.asarray(getattr(climate, key)))
        provenance = getattr(climate, "moisture_provenance", {}) or {}
        if "closure_relative" in provenance:
            fields.setdefault("moisture_budget_closure_relative", np.asarray(
                [provenance["closure_relative"]], dtype=float))
        if "transport_gross_absolute_to_physical_source" in provenance:
            fields.setdefault("moisture_transport_gross_relative", np.asarray(
                [provenance["transport_gross_absolute_to_physical_source"]], dtype=float))
    if hydrology is not None:
        for key in ("drainage_km2", "is_river", "lake", "salt_pan"):
            if hasattr(hydrology, key):
                fields.setdefault(key, np.asarray(getattr(hydrology, key)))
    if civilization is not None and hasattr(civilization, "suitability"):
        fields.setdefault("suitability", np.asarray(civilization.suitability))
    if settlement is not None and hasattr(settlement, "realm"):
        fields.setdefault("realm", np.asarray(settlement.realm))
    if biome_id is not None:
        fields.setdefault("biome_id", np.asarray(biome_id))
    if tectonics is not None:
        fields.setdefault("boundary_type", np.asarray(tectonics.btype))
        fields.setdefault("boundary_intensity", np.asarray(tectonics.b_intensity))

    report = _Report(source)
    _core_checks(report, grid, fields, cfg)
    valid_fields = {
        key: value for key, value in fields.items()
        if np.asarray(value).ndim < 2 or np.asarray(value).shape == (grid.h, grid.w)
    }
    _tectonic_checks(report, grid, valid_fields, tectonic_provenance)
    _climate_checks(report, grid, valid_fields, cfg)
    _current_solver_check(report, getattr(climate, "current_solver", None) if climate is not None else None)
    _local_solve_check(report, ((getattr(climate, "moisture_provenance", None) or {})
                                if climate is not None else {}).get("local_solves"))
    _ecology_checks(report, grid, valid_fields)
    _hydrology_checks(report, grid, valid_fields, hydrology)
    _closed_basin_check(report, grid, hydrology, cfg)
    _hydrology_network_checks(
        report, grid, valid_fields, list(river_reaches or []),
        float(getattr(cfg, "radius_km", grid.radius_km)))
    _civilization_checks(report, grid, valid_fields, civilization)
    # Information only, and only for a planet left as Earth's.
    from .earth_reference import report_rows as _earth_rows
    _earth_rows(report, grid, valid_fields, cfg)

    tectonic_scope = dict((tectonic_provenance or {}).get("model_scope") or {})
    model_scope = [
        {
            "system": "Tectonics",
            "scope": tectonic_scope.get("kind", "saved tectonic snapshot"),
            "limit": tectonic_scope.get(
                "causal_warning",
                "The health report tests the recorded snapshot; it does not prove every geological history is unique."),
        },
        {
            "system": "Orbit and seasons",
            "scope": "inverse-square stellar forcing, eccentricity, obliquity, precession, and seasonal sampling",
            "limit": "Orbital cycles are compact quasiperiodic forcing, not an N-body integration.",
        },
        {
            "system": "Tides",
            "scope": "equilibrium forcing plus shelf and coastal-shape amplification",
            "limit": "Tidal output is climatological and is not an hourly hydrodynamic tide table.",
        },
        {
            "system": "Glaciation",
            "scope": "one bounded cold-phase reconstruction: ice from polar and alpine accumulation, flux-dependent erosion and retreat deposits",
            "limit": ("No glacial isostatic adjustment: land that carried ice is neither depressed "
                      "under it nor rebounding after it, and ice volume does not move sea level. "
                      "Deep Time's optional ice, isostasy and sea-level feedback models both "
                      "through a history."),
        },
        {
            "system": "Moisture",
            "scope": "climatological column-moisture transport with ocean, recycled, and unresolved source tracers",
            "limit": "Source accounting and calibrated rainfall are explanatory proxies, not CFD or a prognostic atmospheric water cycle.",
        },
    ]
    return report.finish(model_scope)


def compare_health_reports(
        current: Mapping[str, Any], previous: Mapping[str, Any],
        repair_attempts: Optional[Sequence[Mapping[str, Any]]] = None,
        ) -> Dict[str, Any]:
    """Describe diagnostic changes between two consecutive world revisions.

    Check identifiers are intentionally stable, so the comparison does not
    depend on wording or ordering.  A warning or error is a finding; moving to
    pass/info/not-applicable (or disappearing from the available checks) marks
    it resolved.  Error-to-warning transitions remain persistent but are also
    called out as improved.
    """
    problem_statuses = {"warning", "error"}
    severity = {"warning": 1, "error": 2}

    def indexed(report: Mapping[str, Any]) -> Dict[str, Mapping[str, Any]]:
        checks = report.get("checks", [])
        if not isinstance(checks, list):
            return {}
        return {
            str(check["id"]): check
            for check in checks
            if isinstance(check, Mapping) and check.get("id")
        }

    old_checks = indexed(previous)
    new_checks = indexed(current)
    old_problems = {
        check_id for check_id, check in old_checks.items()
        if check.get("status") in problem_statuses
    }
    new_problems = {
        check_id for check_id, check in new_checks.items()
        if check.get("status") in problem_statuses
    }

    def record(check_id: str) -> Dict[str, Any]:
        old = old_checks.get(check_id, {})
        new = new_checks.get(check_id, {})
        representative = new or old
        return {
            "id": check_id,
            "system": representative.get("system", "Simulation"),
            "title": representative.get("title", check_id),
            "previous_status": old.get("status", "absent"),
            "current_status": new.get("status", "absent"),
        }

    persistent_ids = old_problems & new_problems
    resolved = [record(check_id) for check_id in sorted(
        old_problems - new_problems)]
    introduced = [record(check_id) for check_id in sorted(
        new_problems - old_problems)]
    persistent = [record(check_id) for check_id in sorted(persistent_ids)]
    improved = [
        record(check_id) for check_id in sorted(persistent_ids)
        if severity.get(str(new_checks[check_id].get("status")), 0)
        < severity.get(str(old_checks[check_id].get("status")), 0)
    ]
    worsened = [
        record(check_id) for check_id in sorted(persistent_ids)
        if severity.get(str(new_checks[check_id].get("status")), 0)
        > severity.get(str(old_checks[check_id].get("status")), 0)
    ]
    previous_score = int(previous.get("score", 0) or 0)
    current_score = int(current.get("score", 0) or 0)
    outcome_by_id = {
        **{item["id"]: "resolved" for item in resolved},
        **{item["id"]: "persistent" for item in persistent},
        **{item["id"]: "new" for item in introduced},
    }
    outcome_by_id.update({item["id"]: "improved" for item in improved})
    outcome_by_id.update({item["id"]: "worsened" for item in worsened})
    attempted_repairs = []
    seen_attempts = set()
    for attempt in repair_attempts or []:
        if not isinstance(attempt, Mapping):
            continue
        check_id = str(attempt.get("check_id") or attempt.get("checkId") or "")
        if not check_id or check_id in seen_attempts:
            continue
        seen_attempts.add(check_id)
        check = new_checks.get(check_id) or old_checks.get(check_id) or {}
        attempted_repairs.append({
            "check_id": check_id,
            "title": attempt.get("title") or check.get("title") or check_id,
            "tool": attempt.get("tool"),
            "outcome": outcome_by_id.get(check_id, "unchanged"),
            "current_status": new_checks.get(check_id, {}).get(
                "status", "absent"),
        })

    return {
        "previous_score": previous_score,
        "current_score": current_score,
        "score_delta": current_score - previous_score,
        "resolved": resolved,
        "introduced": introduced,
        "persistent": persistent,
        "improved": improved,
        "worsened": worsened,
        "attempted_repairs": attempted_repairs,
        "summary": (
            f"{len(resolved)} resolved, {len(persistent)} persistent, "
            f"and {len(introduced)} newly introduced since the previous revision."
        ),
    }


def normalize_simulation_health(
        report: Mapping[str, Any]) -> Optional[Dict[str, Any]]:
    """Upgrade a readable older health report without touching its sidecar.

    Version 2 reports already contain stable check identifiers, locations,
    evidence, status, and score. Rebuilding them just to add presentation
    metadata can discard findings that were captured for a specific revision.
    This additive migration retains every recorded field and supplies the
    explicit finding contract introduced in version 3.
    """
    try:
        schema_version = int(report.get("schema_version", 0) or 0)
    except (TypeError, ValueError):
        return None
    raw_checks = report.get("checks")
    if schema_version < 2 or schema_version > SCHEMA_VERSION:
        return None
    if not isinstance(raw_checks, list):
        return None

    checks: list[Dict[str, Any]] = []
    for raw in raw_checks:
        if not isinstance(raw, Mapping):
            continue
        item = dict(raw)
        status = str(item.get("status") or "info")
        scored = status in {"warning", "error"}
        item.setdefault("finding_schema_version", FINDING_SCHEMA_VERSION)
        item.setdefault("category", "health_failure" if scored else "health_check")
        item.setdefault("severity", status if scored else "none")
        item.setdefault("confidence", "high")
        item.setdefault("score_effect", -_PENALTIES.get(status, 0))
        item.setdefault("affected_count", None)
        item.setdefault("affected_share", None)
        item.setdefault("units", None)
        if not isinstance(item.get("evidence"), Mapping):
            item["evidence"] = {}
        item.setdefault("caveat", "")
        item.setdefault(
            "recommended_action", str(item.get("suggested_action") or ""))
        checks.append(item)

    normalized = dict(report)
    normalized["schema_version"] = SCHEMA_VERSION
    normalized["finding_schema_version"] = FINDING_SCHEMA_VERSION
    normalized["checks"] = checks
    return normalized


def write_simulation_health(out_dir: str, grid: Grid, cfg: Any, *,
                            previous_report: Optional[Mapping[str, Any]] = None,
                            repair_attempts: Optional[
                                Sequence[Mapping[str, Any]]] = None,
                            **kwargs: Any) -> Dict[str, Any]:
    report = build_simulation_health(grid, cfg, **kwargs)
    return finish_simulation_health(out_dir, report, previous_report=previous_report,
                                    repair_attempts=repair_attempts)


def finish_simulation_health(out_dir: str, report: Dict[str, Any], *,
                             previous_report: Optional[Mapping[str, Any]] = None,
                             repair_attempts: Optional[
                                 Sequence[Mapping[str, Any]]] = None) -> Dict[str, Any]:
    """Compare a built report with the one it replaces, and save it.

    The comparison is the only part that reads the world as it stood before
    the rebuild, so a rebuild that resumes from a saved simulation reuses the
    built report and still compares it with the report it replaces.
    """
    report = dict(report)
    previous = (normalize_simulation_health(previous_report)
                if isinstance(previous_report, Mapping) else None)
    if previous is not None:
        report["comparison"] = compare_health_reports(
            report, previous, repair_attempts=repair_attempts)
    atomic_write_json(os.path.join(out_dir, "simulation_health.json"), report)
    return report


def build_saved_simulation_health(world_dir: str) -> Dict[str, Any]:
    """Run the available checks for a legacy world without mutating it."""
    data_path = os.path.join(world_dir, "world_data.npz")
    if not os.path.isfile(data_path):
        raise FileNotFoundError("This world has no saved numerical data to inspect")
    saved_cfg = read_json(os.path.join(world_dir, "world_config.json"), {}) or {}
    cfg = apply_dict_overrides(CONFIG, saved_cfg if isinstance(saved_cfg, dict) else {})
    with np.load(data_path, allow_pickle=False) as archive:
        if "elevation" not in archive or "land" not in archive:
            raise ValueError("Saved world data is missing elevation or land")
        elevation = np.asarray(archive["elevation"])
        land = np.asarray(archive["land"], dtype=bool)
        height, width = elevation.shape
        grid = Grid(width, height, float(getattr(cfg, "radius_km", 6100.0)))
        wanted = {
            "elevation", "land", "boundary_type", "boundary_intensity",
            "temp_annual", "temp_warmest", "temp_coldest", "precip_annual",
            "precip_ocean_source_mm", "precip_recycled_source_mm",
            "precip_unresolved_source_mm", "moisture_unresolved_fraction",
            "drainage_km2", "is_river", "lake", "salt_pan", "ice_fraction",
            "biome_id", "suitability", "realm",
        }
        arrays = {key: np.asarray(archive[key]) for key in wanted if key in archive}
    moisture = read_json(
        os.path.join(world_dir, "moisture_provenance.json"), {}) or {}
    if "closure_relative" in moisture:
        arrays["moisture_budget_closure_relative"] = np.asarray(
            [moisture["closure_relative"]], dtype=float)
    if "transport_gross_absolute_to_physical_source" in moisture:
        arrays["moisture_transport_gross_relative"] = np.asarray(
            [moisture["transport_gross_absolute_to_physical_source"]], dtype=float)
    provenance = read_json(os.path.join(world_dir, "tectonic_provenance.json"), {}) or {}
    graph = read_json(os.path.join(world_dir, "hydrology_graph.json"), {}) or {}
    reaches = graph.get("river_reaches") if isinstance(graph, dict) else None
    return build_simulation_health(
        grid, cfg, elevation=elevation, land=land, arrays=arrays,
        tectonic_provenance=provenance,
        river_reaches=reaches if isinstance(reaches, list) else None,
        source="saved numerical fields",
    )


def load_or_build_simulation_health(world_dir: str) -> Dict[str, Any]:
    saved = read_json(os.path.join(world_dir, "simulation_health.json"))
    if isinstance(saved, dict):
        normalized = normalize_simulation_health(saved)
        if normalized is not None:
            # Preserve revision-specific recorded findings, but do not let an
            # older healthy score conceal the newly checked native channels.
            from .channel_validation import CHECK_ID
            if (not any(row.get("id") == CHECK_ID for row in normalized["checks"])
                    and os.path.isfile(os.path.join(world_dir, "world_data.npz"))):
                current = build_saved_simulation_health(world_dir)
                channel = next((row for row in current["checks"] if row["id"] == CHECK_ID), None)
                if channel is not None:
                    merged = _Report(str(normalized.get("generated_from", "saved report")))
                    merged.checks = [*normalized["checks"], channel]
                    totals = merged.finish(normalized.get("model_scope", []))
                    normalized.update({key: totals[key] for key in ("checks", "counts", "status", "summary")})
                    normalized["score"] = max(0, int(normalized.get("score", 100)) + channel["score_effect"])
                    normalized["supplemental_checks_source"] = "Current saved native channels; original recorded findings retained"
            return normalized
    return build_saved_simulation_health(world_dir)
