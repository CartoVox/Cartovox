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
from .health_places import (PLACE_KINDS, AuthorGround, author_ground, boundary_place,
                            ground_reading, mark_cells, mask_place, point_place,
                            shore_stroke, smoothing_stroke)
from .manifest import atomic_write_json, read_json
from .sphere import Grid
from .tectonics import ARC, COLLIDE, RIDGE, SUBDUCT
from .ui_text import Figure, Joined, Text, english, messages


SCHEMA_VERSION = 4
FINDING_SCHEMA_VERSION = 1
_PENALTIES = {"error": 18, "warning": 5}

# Passed checks read as assurances; findings must name the actual problem. A
# positive title beside a warning icon forced authors to read the body merely
# to discover what failed.
# Each says what is wrong with the world in an author's words, not in the
# model's ("repeated raster hairpins" is "some rivers zigzag back and forth");
# the message beneath it carries the measurement.
_ISSUE_TITLES = {
    "data.production_resolution": Text("The world is too coarse to show fine detail"),
    "data.field_shapes": Text("The world’s saved maps do not line up"),
    "data.finite_fields": Text("Some of the world’s saved numbers are broken"),
    "terrain.land_water_balance": Text("The world is nearly all land or nearly all sea"),
    "terrain.elevation_range": Text("Heights go past what the model is built for"),
    "terrain.compact_inland_seas": Text("A large inland sea is oddly round and compact"),
    "climate.nonnegative_precipitation": Text("Some places get less than no rain"),
    "climate.water_budget": Text("The total rain misses the planet’s setting"),
    "climate.moisture_budget_closure": Text("The rain’s bookkeeping does not add up"),
    "climate.moisture_source_closure": Text("The rain’s sources do not add up to the rain"),
    "climate.moisture_transport_drift": Text("The rain was carried with some numerical error"),
    "climate.unresolved_moisture": Text("Some wet places get rain the model cannot trace"),
    "climate.temperature_range": Text("Temperatures go past what the model is built for"),
    "climate.ice_target": Text("The ice cover misses the amount asked for"),
    "ecology.biome_speckle": Text("Some biomes are scattered as single specks"),
    "hydrology.river_presence": Text("The land has no rivers"),
    "hydrology.river_standing_water_overlap": Text("Some rivers run through lakes or the sea"),
    "hydrology.dominant_basin": Text("One river basin drains most of the land"),
    "hydrology.river_loops": Text("Some rivers loop back on themselves"),
    "hydrology.hairpin_turns": Text("Some rivers zigzag back and forth"),
    "hydrology.orthogonal_turns": Text("Some rivers turn in sharp right angles"),
    "hydrology.channel_graph": Text("The river map has broken links or circles"),
    "hydrology.basin_coverage": Text("Some land drains nowhere"),
    "hydrology.lake_outlets": Text("Some lakes drain in a way their water does not explain"),
    "hydrology.lake_water_balance": Text("Some lakes gain or lose water from nowhere"),
    "hydrology.reach_monotonicity": Text("Some rivers run uphill"),
    "hydrology.dry_channel_heights": Text("Some dry riverbeds climb uphill"),
    "hydrology.network_form": Text("Rivers branch unlike real river networks"),
    "civilization.suitability_bounds": Text("Some places scored impossibly for settlement"),
    "civilization.hearths_on_land": Text("Some peoples began in open water"),
    "tectonics.finite_motion_fields": Text("The plates’ movements have broken values"),
    "tectonics.spreading_ridges_present": Text("No plates pull apart anywhere"),
    "tectonics.ridge_swell_signal_positive": Text("The sea floor does not rise where plates pull apart"),
    "tectonics.trench_low_tail_deepens": Text("No deep trenches where plates dive under"),
    "tectonics.collision_uplift_signal_positive": Text("Colliding continents raised no mountains"),
    "tectonics.leading_edge_uplift_signal_positive": Text("The plates’ leading edges raised no mountains"),
    "tectonics.triple_junction_topology_only": Text("Plates meet at odd four-way corners"),
    "tectonics.plate_motion_correlated_with_primary_ridges": Text("Plates do not move away from the main ridges"),
    "tectonics.primary_ridges_realized_as_divergent_boundaries": Text("The main ridges did not become places where plates part"),
    "tectonics.coastal_elevation_transition_present": Text("Coasts rise straight from the sea to high ground"),
    "tectonics.finite_foundation_fields": Text("The deep-time history has broken values"),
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


def _reach_cells(grid: Grid, reaches: Sequence[Mapping[str, Any]],
                 ids: Iterable[int]) -> np.ndarray:
    """The cells of the river reaches ``ids``, as a mask."""
    wanted = {int(value) for value in ids}
    mask = np.zeros((grid.h, grid.w), dtype=bool)
    for index, reach in enumerate(reaches):
        if int(reach.get("id", index)) not in wanted:
            continue
        try:
            mark_cells(mask, reach.get("cells", reach.get("path")))
        except (TypeError, ValueError):
            continue
    return mask


def _cells_mask(grid: Grid, cells: Iterable[Sequence[int]]) -> np.ndarray:
    mask = np.zeros((grid.h, grid.w), dtype=bool)
    for row, column in cells:
        if 0 <= int(row) < grid.h:
            mask[int(row), int(column) % grid.w] = True
    return mask


def _uphill_reaches(reaches: Sequence[Mapping[str, Any]], elevation: Any) -> list:
    """The ids of the reaches that end higher than they start
    (world/hydrology_metrics.reach_monotonicity's test)."""
    if elevation is None:
        return []
    heights = np.asarray(elevation, dtype=float).reshape(-1)

    def cell(end: Any) -> int:
        try:
            return int(end.get("cell") if isinstance(end, Mapping) else end)
        except (TypeError, ValueError):
            return -1

    found = []
    for index, reach in enumerate(reaches):
        start, end = cell(reach.get("start")), cell(reach.get("end"))
        if (0 <= start < heights.size and 0 <= end < heights.size
                and heights[end] - heights[start] > 1e-6):
            found.append(int(reach.get("id", index)))
    return found


def _basin_outside_band(reaches: Sequence[Mapping[str, Any]], low: float, high: float,
                        ratio: float) -> list:
    """The reaches of the basin that branches furthest outside the band on
    the same side as the whole network does.

    The network's ratio is read from side tributaries over the whole map, and
    a basin of three or four orders can sit inside the band while the map
    does not; then the basin nearest the network's side is the one shown.
    """
    from .hydrology_metrics import horton_bifurcation_ratio, strahler_stream_ends, terminal_reach_of

    terminal_of = terminal_reach_of(reaches)
    ends = strahler_stream_ends(reaches)
    counts: Dict[int, Dict[int, int]] = {}
    members: Dict[int, list] = {}
    for reach in reaches:
        try:
            reach_id = int(reach.get("id"))
        except (TypeError, ValueError):
            continue
        if reach_id not in terminal_of:
            continue
        basin = terminal_of[reach_id]
        members.setdefault(basin, []).append(reach_id)
        order = int(reach.get("stream_order") or 0)
        if order > 0 and reach_id in ends:
            counts.setdefault(basin, {})
            counts[basin][order] = counts[basin].get(order, 0) + 1
    low_side = ratio < low
    chosen, best = None, None
    for basin, orders in counts.items():
        value = horton_bifurcation_ratio(orders)
        if value is None:
            continue
        # Furthest towards the network's side first, the larger basin on a tie.
        key = (-value if low_side else value, len(members[basin]))
        if best is None or key > best:
            chosen, best = basin, key
    return members.get(chosen, []) if chosen is not None else []


class _Report:
    def __init__(self, source: str):
        self.source = source
        self.checks: list[Dict[str, Any]] = []

    def add(self, check_id: str, system: str, status: str, title: str,
            message: str, *, evidence: Optional[Mapping[str, Any]] = None,
            expectation: str = "", suggested_action: str = "",
            location: Optional[Mapping[str, Any]] = None,
            repair: Optional[Mapping[str, Any]] = None,
            place: Any = None,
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
        # The cells the finding is about (world/health_places.py), worked
        # out only for a finding or a check offering a repair: a passed check
        # has no place to show. ``place`` may be a callable, so that a
        # passing check never pays for it.
        if place is not None and (status in {"warning", "error"} or repair):
            found = place() if callable(place) else place
            if found:
                item["place"] = dict(found)
        if repair and location and (status == "warning" or "place" in item):
            item["repair"] = dict(repair)
            said = messages(item["repair"], ("title", "guidance"))
            if said is not None:
                item["repair"]["i18n"] = said
        # The English stays in each field; the sidecar lets the client say
        # it in the reader's language (world/ui_text.py).
        said = messages(item, ("title", "message", "expectation", "suggested_action",
                               "recommended_action", "caveat"))
        if said is not None:
            item["i18n"] = said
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
            summary = Text("No blocking anomalies were detected; review the informational model limits.")
        elif status == "review":
            warnings = counts["warnings"]
            summary = (Text("1 unusual pattern deserves an author review.") if warnings == 1
                       else Text("{count} unusual patterns deserve an author review.", count=warnings))
        elif counts["physical_contradictions"]:
            physical = counts["physical_contradictions"]
            other = counts["errors"] - physical
            if physical == 1:
                if not other:
                    summary = Text("1 physical contradiction should be resolved before treating "
                                   "this world as coherent.")
                elif other == 1:
                    summary = Text("1 physical contradiction should be resolved before treating "
                                   "this world as coherent. 1 additional error needs review.")
                else:
                    summary = Text("1 physical contradiction should be resolved before treating "
                                   "this world as coherent. {other} additional errors needs review.",
                                   other=other)
            elif not other:
                summary = Text("{count} physical contradictions should be resolved before treating "
                               "this world as coherent.", count=physical)
            elif other == 1:
                summary = Text("{count} physical contradictions should be resolved before treating "
                               "this world as coherent. 1 additional error needs review.",
                               count=physical)
            else:
                summary = Text("{count} physical contradictions should be resolved before treating "
                               "this world as coherent. {other} additional errors needs review.",
                               count=physical, other=other)
        else:
            errors = counts["errors"]
            summary = (Text("1 integrity issue should be resolved before export.") if errors == 1
                       else Text("{count} integrity issues should be resolved before export.",
                                 count=errors))
        said = messages({"summary": summary}, ("summary",))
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
            **({"i18n": said} if said is not None else {}),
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


def _sketch_grid(width: Any, height: Any) -> bool:
    """Whether a grid is the Sketch tier's own, which only that tier makes."""
    from .generation_quality import SKETCH_MINIMUMS
    return (width, height) == (SKETCH_MINIMUMS["width"], SKETCH_MINIMUMS["height"])


def _add_sketch_note(report: "_Report", width: int, height: int) -> None:
    """The coarse grid of a Sketch the author chose, said as a note.

    It is what the tier is for, not a fault to repair, so it costs the check
    score nothing and is kept apart from the findings that ask for review.
    """
    report.add(
        "data.production_resolution", "Data integrity", "info",
        Text("You built a Sketch: coarse by design"),
        Text("A Sketch is simulated on a {width} by {height} grid, so relief, biomes, "
             "coastlines, rivers and data exports look coarse. That is the draft you "
             "chose, not a fault, and it costs the check score nothing.",
             width=width, height=height),
        evidence={"width": width, "height": height, "draft_tier": "sketch",
                  "recommended_minimum": [720, 360]},
        expectation=Text("Committed worlds should use at least the Quick tier's 720 by 360 grid."),
        suggested_action=Text("For more detail, choose Rebuild at full simulation resolution "
                              "in this overview; this Sketch stays as it is."),
    )


def draft_tier_as_note(report: Dict[str, Any]) -> Dict[str, Any]:
    """A saved report's Sketch-grid warning, said as the note it now is.

    A report saved before the note counted a chosen Sketch as a defect. Its
    evidence names the grid, so the same note replaces it and the counts,
    score, status and summary are said again without it.
    """
    checks = [check for check in report.get("checks") or [] if isinstance(check, Mapping)]
    index = next((position for position, check in enumerate(checks)
                  if check.get("id") == "data.production_resolution"
                  and check.get("status") == "warning"
                  and _sketch_grid((check.get("evidence") or {}).get("width"),
                                   (check.get("evidence") or {}).get("height"))), None)
    if index is None:
        return report
    old = checks[index]
    note = _Report(str(report.get("generated_from", "saved report")))
    _add_sketch_note(note, int(old["evidence"]["width"]), int(old["evidence"]["height"]))
    tally = _Report(note.source)
    # Counted as finish() counts its own checks, from an older report too.
    tally.checks = [{**check, "status": str(check.get("status") or "info"),
                     "evidence": dict(check.get("evidence") or {})}
                    for check in [*checks[:index], note.checks[0], *checks[index + 1:]]]
    totals = tally.finish(report.get("model_scope", []))
    updated = dict(report)
    updated.update({key: totals[key] for key in ("checks", "counts", "status", "summary")})
    said = {key: value for key, value in (report.get("i18n") or {}).items() if key != "summary"}
    said.update(totals.get("i18n") or {})
    if said:
        updated["i18n"] = said
    else:
        updated.pop("i18n", None)
    updated["score"] = min(100, max(0, int(report.get("score", 100) or 0)
                                    - int(old.get("score_effect", -_PENALTIES["warning"]) or 0)))
    return updated


def _core_checks(report: _Report, grid: Grid, arrays: Mapping[str, np.ndarray],
                 cfg: Any) -> None:
    expected = (grid.h, grid.w)
    undersampled = grid.w < 720 or grid.h < 360
    # A Sketch's grid is the tier the author chose: a note, not a finding.
    # Any other coarse grid is still one to review.
    if _sketch_grid(grid.w, grid.h):
        _add_sketch_note(report, grid.w, grid.h)
    else:
        report.add(
            "data.production_resolution", "Data integrity",
            "warning" if undersampled else "pass",
            Text("The committed world has atlas-quality source resolution"),
            (Text("The saved simulation grid is only {width} by {height}; relief, "
                  "biomes, coastlines, rivers, and data exports will look coarse.",
                  width=grid.w, height=grid.h)
             if undersampled else
             Text("The {width} by {height} source grid can support crisp finished maps.",
                  width=grid.w, height=grid.h)),
            evidence={"width": grid.w, "height": grid.h,
                      "recommended_minimum": [720, 360]},
            expectation=Text("Committed worlds should use at least the Quick tier's 720 by 360 grid."),
            suggested_action=Text("Regenerate from the same seed with Quick or Full quality; "
                                  "Preview grids are not archival outputs."),
        )
    wrong_shapes = {
        key: list(np.asarray(value).shape)
        for key, value in arrays.items()
        if np.asarray(value).ndim >= 2 and np.asarray(value).shape != expected
    }
    report.add(
        "data.field_shapes", "Data integrity",
        "error" if wrong_shapes else "pass",
        Text("Simulation fields share one grid"),
        (Text("Some saved fields do not match the configured world grid.")
         if wrong_shapes else
         Text("All inspected fields use the {width} by {height} grid.",
              width=grid.w, height=grid.h)),
        evidence={"expected_shape": list(expected), "mismatches": wrong_shapes},
        expectation=Text("Every cell field must align before layers can be compared."),
        suggested_action=Text("Regenerate the world data from its recorded configuration."),
    )

    finite_keys = [key for key in (
        "elevation", "temp_annual", "temp_warmest", "temp_coldest",
        "precip_annual", "drainage_km2", "suitability") if key in arrays]
    invalid: Dict[str, int] = {}
    first = None
    unusable = np.zeros(expected, dtype=bool)
    for key in finite_keys:
        value = np.asarray(arrays[key])
        if value.shape != expected:
            continue
        bad = ~np.isfinite(value)
        if bad.any():
            invalid[key] = int(bad.sum())
            unusable |= bad
            first = first or _first_location(
                grid, bad, "temperature" if key.startswith("temp") else "relief")
    report.add(
        "data.finite_fields", "Data integrity", "error" if invalid else "pass",
        Text("Core numerical fields are finite"),
        (Text("Non-finite values would make map layers and exports unreliable.")
         if invalid else
         Text("{count} core numerical fields contain no NaN or infinity.", count=len(finite_keys))),
        evidence={"invalid_cells": invalid}, location=first,
        place=lambda: mask_place(unusable, "cells"),
        suggested_action=Text("Regenerate; if this repeats, inspect the first marked cell and upstream solver."),
    )

    land = np.asarray(arrays.get("land", np.zeros(expected)), dtype=bool)
    if land.shape != expected:
        land = np.zeros(expected, dtype=bool)
    land_share = _area_average(grid, land.astype(float))
    degenerate = not land.any() or land.all()
    report.add(
        "terrain.land_water_balance", "Terrain", "error" if degenerate else "pass",
        Text("The planet contains land and open water"),
        (Text("The land mask collapsed to a single surface type.")
         if degenerate else
         Text("Land covers {percent}% of the planetary surface.",
              percent=Figure(land_share * 100.0, ".1f"))),
        evidence={"land_fraction": _json_number(land_share, 5),
                  "configured_target": _json_number(getattr(cfg, "target_land_fraction", None), 5)},
        expectation=Text("A normal world needs both terrain and hydrosphere cells."),
        suggested_action=Text("Review sea level, target land fraction, or the imported terrain threshold."),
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
                Text("Elevation remains inside planetary relief rails"),
                (Text("Relief spans {low} to {high} metres.",
                      low=Figure(lo, "z,.0f"), high=Figure(hi, "z,.0f"))
                 if status == "pass" else
                 Text("Relief spans {low} to {high} metres. This is unusually extreme "
                      "for the compact crust model.", low=Figure(lo, "z,.0f"), high=Figure(hi, "z,.0f"))),
                evidence={"minimum_m": round(lo, 1), "maximum_m": round(hi, 1)},
                location=_first_location(grid, extreme if extreme.any() else unusual, "relief"),
                place=lambda: mask_place(extreme if extreme.any() else unusual, "cells"),
                expectation=Text("The compact tectonic model is calibrated for roughly Earth-like relief."),
                suggested_action=Text("Inspect terrain import scaling or tectonic relief multipliers."),
            )

    elevation = (np.asarray(arrays["elevation"], dtype=float)
                 if "elevation" in arrays and np.asarray(arrays["elevation"]).shape == land.shape
                 else None)
    _compact_inland_water_check(report, grid, land, elevation)


def _compact_inland_water_check(report: _Report, grid: Grid,
                                land: np.ndarray,
                                elevation: Optional[np.ndarray] = None) -> None:
    """Find large, near-circular enclosed seas on a cheap diagnostic grid."""
    stride = max(1, int(np.ceil(grid.h / 180.0)))
    water = ~land[::stride, ::stride]
    diagnostic = Grid(water.shape[1], water.shape[0], grid.radius_km)
    labels, components = label_components(diagnostic, water, min_area_km2=1.5e5)
    if len(components) <= 1:
        report.add(
            "terrain.compact_inland_seas", "Terrain", "pass",
            Text("No oversized circular inland sea was detected"),
            Text("Enclosed water bodies are below the diagnostic size and compactness threshold."))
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
            Text("Large inland seas have articulated outlines"),
            Text("No enclosed sea combines exceptional area with high circular compactness."))
        return
    component, circularity = max(findings, key=lambda item: item[0]["area_km2"])
    row = int(np.clip(round((90.0 - component["centroid_lat"]) / 180.0 * grid.h),
                      0, grid.h - 1))
    column = int(round((component["centroid_lon"] + 180.0) / 360.0 * grid.w)) % grid.w
    # The basin on the full grid: each diagnostic cell stands for a block.
    basin = np.repeat(np.repeat(labels == component["id"], stride, axis=0),
                      stride, axis=1)[:grid.h, :grid.w]
    radius_km = int(np.clip(np.sqrt(component["area_km2"] / np.pi) * 0.38, 200, 800))
    stroke = shore_stroke(basin, land, radius_km=radius_km, relief_m=500,
                          elevation=elevation)
    shallows = bool(stroke) and stroke.get("tool") == "land"
    report.add(
        "terrain.compact_inland_seas", "Terrain", "warning",
        Text("A large inland sea is unusually compact"),
        Text("Large, nearly radial basins can reveal the generator's construction unless the shape is intentional."),
        evidence={"area_km2": round(component["area_km2"]),
                  "circularity": round(circularity, 3)},
        location=_location(grid, row, column, "relief"),
        place=lambda: mask_place(basin, "region", focus=(row, column), whole=True),
        expectation=Text("Large enclosed seas usually develop elongated arms, shelves, and multiple lobes."),
        suggested_action=Text("Inspect the marked basin; keep it for lore or reshape it with the basin/coast tools."),
        repair={
            "kind": "prepared_sculpt" if stroke else "guided_sculpt",
            "tool": "land" if shallows else "roughen",
            "radius_km": radius_km,
            "intensity_m": 80 if shallows else 500,
            "bearing_deg": 45,
            "title": Text("Break up the basin outline"),
            "guidance": (Text(
                "The water under this shore is too deep for roughening, so one stroke "
                "that raises shallows and headlands along half of the shore is drawn for you. "
                "Look at it on the map, then apply it or discard it.") if shallows else Text(
                "One light Roughen stroke along half of the shore is drawn for you. "
                "Look at it on the map, then apply it or discard it.") if stroke else Text(
                "Use one light terrain-detail stroke along the most artificial "
                "shore segment, then inspect the result before adding another.")),
            **({"edit": stroke} if stroke else {}),
        },
    )


def _tectonic_checks(report: _Report, grid: Grid,
                     arrays: Mapping[str, np.ndarray],
                     provenance: Optional[Mapping[str, Any]]) -> None:
    checks = dict((provenance or {}).get("checks") or {})
    titles = {
        "finite_motion_fields": Text("Plate motion fields are finite"),
        "spreading_ridges_present": Text("The plate network contains spreading ridges"),
        "ridge_swell_signal_positive": Text("Ridges produce a positive seafloor swell"),
        "trench_low_tail_deepens": Text("Subduction produces a deep trench signal"),
        "collision_uplift_signal_positive": Text("Continental collisions produce uplift"),
        "leading_edge_uplift_signal_positive": Text("Continental leading edges produce mountain uplift"),
        "triple_junction_topology_only": Text("Plate junctions are topologically plausible"),
        "plate_motion_correlated_with_primary_ridges": Text("Plate motions are correlated around primary spreading systems"),
        "primary_ridges_realized_as_divergent_boundaries": Text("Primary spreading systems resolve as divergent boundaries"),
        "coastal_elevation_transition_present": Text("Coasts retain intermediate elevation between mountains and deep water"),
        "finite_foundation_fields": Text("Deep-time foundation fields are finite"),
        "terrain_relief_derived_from_plate_model": Text("Relief is causally derived from plates"),
        "coastline_derived_from_plate_model": Text("Coastline is causally derived from plates"),
    }
    for key, value in checks.items():
        if key not in titles:
            continue
        if value is None:
            status = "not_applicable"
            message = Text("This signal cannot be tested for the current terrain source.")
        elif value:
            status = "pass"
            message = Text("The recorded tectonic evidence satisfies this check.")
        elif key in {"terrain_relief_derived_from_plate_model",
                     "coastline_derived_from_plate_model"}:
            status = "info"
            message = Text("This is an explicit model-scope limit, not a corrupt result.")
        else:
            status = "error" if key in {"finite_motion_fields", "finite_foundation_fields"} else "warning"
            message = Text("The expected physical or topological signal was not found.")
        location = None
        place = None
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
            # The place is the boundary the signal belongs to; the ridge
            # checks that have no marked cell of their own point at ridges.
            shown = kinds or ((RIDGE,) if key in {
                "plate_motion_correlated_with_primary_ridges",
                "primary_ridges_realized_as_divergent_boundaries"} else ())
            if shown and PLACE_KINDS.get(f"tectonics.{key}") == "boundary":
                place = (lambda shown=shown: boundary_place(
                    btype, intensity, shown, arrays.get("plate_id")))
        report.add(
            f"tectonics.{key}", "Tectonics", status, titles[key], message,
            location=location, place=place,
            suggested_action=(Text("Open the tectonics layer at the marked boundary and compare it with relief.")
                              if status in {"warning", "error"} else ""),
        )


def _climate_checks(report: _Report, grid: Grid,
                    arrays: Mapping[str, np.ndarray], cfg: Any) -> None:
    if "precip_annual" in arrays:
        precip = np.asarray(arrays["precip_annual"], dtype=float)
        if not np.isfinite(precip).any():
            report.add(
                "climate.precipitation_checks", "Climate", "not_applicable",
                Text("Precipitation checks could not run"),
                Text("The data-integrity check already reports that no finite precipitation cells are available."))
            precip = None
    else:
        precip = None
    if precip is not None:
        negative = np.isfinite(precip) & (precip < -1e-6)
        report.add(
            "climate.nonnegative_precipitation", "Climate",
            "error" if negative.any() else "pass",
            Text("Annual precipitation is non-negative"),
            (Text("Negative precipitation was found.")
             if negative.any() else
             Text("The annual precipitation field contains no negative water flux.")),
            evidence={"negative_cells": int(negative.sum())},
            location=_first_location(grid, negative, "precipitation"),
            place=lambda: mask_place(negative, "cells"),
            suggested_action=Text("Inspect climate normalization and moisture transport."),
        )
        mean = _area_average(grid, precip)
        target = float(getattr(cfg, "global_mean_precip_mm", mean))
        deviation = abs(mean - target) / max(abs(target), 1.0)
        status = "error" if deviation > 0.20 else ("warning" if deviation > 0.07 else "pass")
        report.add(
            "climate.water_budget", "Climate", status,
            Text("Global precipitation matches the configured water budget"),
            Text("Area-weighted precipitation is {mean} mm/year against a {target} mm/year target.",
                 mean=Figure(mean, ",.0f"), target=Figure(target, ",.0f")),
            evidence={"mean_mm_year": round(mean, 2), "target_mm_year": round(target, 2),
                      "relative_deviation": round(deviation, 4)},
            expectation=Text("The calibrated global mean should remain within 7% of its target."),
            suggested_action=Text("Review precipitation calibration or unusual atmosphere settings."),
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
                Text("Moisture source fields reproduce annual precipitation"),
                (Text("The largest source-field mismatch is {residual} mm/year.",
                      residual=Figure(np.nanmax(np.abs(residual)), ".3f"))
                 if bad.any() else
                 Text("Ocean, recycled, and unresolved source fields sum to annual rainfall.")),
                evidence={
                    "maximum_absolute_residual_mm_year": _json_number(
                        np.nanmax(np.abs(residual)), 6),
                    "maximum_relative_residual": _json_number(relative, 8),
                    "tolerance": "max(0.5 mm/year, 0.1% of local precipitation)",
                },
                location=_first_location(grid, bad, "precipitation"),
                place=lambda: mask_place(bad, "cells"),
                suggested_action=Text(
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
                Text("Wet regions have attributable moisture sources"),
                (Text("{count} wet land cells receive over 15% unresolved moisture.",
                      count=int(heavy.sum()))
                 if heavy.any() else
                 Text("No heavily-rained land cell exceeds the unresolved-moisture threshold.")),
                evidence={"affected_cells": int(heavy.sum()),
                          "unresolved_fraction_threshold": 0.15,
                          "precipitation_threshold_mm_year": 1500.0},
                affected_count=int(heavy.sum()),
                affected_share=float(heavy.sum() / max(int(land.sum()), 1)),
                location=_peak_location(grid, unresolved, heavy, "precipitation"),
                place=lambda: mask_place(heavy, "cells"),
                suggested_action=Text(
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
            Text("Moisture ledger is internally consistent"),
            Text("The ledger residual is {residual} against {tolerance}; measured numerical drift "
                 "is included, so this is not independent physical conservation.",
                 residual=f"{closure:.3g}", tolerance=f"{tolerance:.0e}"),
            evidence={"relative_residual": _json_number(closure, 12),
                      "tolerance": tolerance},
            suggested_action=Text(
                "Inspect moisture_provenance.json and the transport accounting "
                "before comparing rainfall source fractions."),
        )

    if "moisture_transport_gross_relative" in arrays:
        drift = float(np.ravel(arrays["moisture_transport_gross_relative"])[0])
        report.add(
            "climate.moisture_transport_drift", "Climate",
            "error" if not np.isfinite(drift) or drift < 0 else "warning" if drift > 0.05 else "pass",
            Text("Numerical moisture transport drift is below the review threshold"),
            Text("Gross absolute transport drift is {drift} of declared ocean plus recycled sources. "
                 "The 5% review threshold is a reporting policy, not a calibrated physical tolerance; "
                 "spatial cancellations remain possible.", drift=f"{drift:.3g}"),
            evidence={"gross_absolute_to_physical_source": _json_number(drift, 12),
                      "review_threshold": 0.05},
            suggested_action=Text("Inspect signed and gross drift by operation in moisture_provenance.json "
                                  "before interpreting rainfall sources."),
        )

    if "temp_annual" in arrays:
        temp = np.asarray(arrays["temp_annual"], dtype=float)
        if not np.isfinite(temp).any():
            report.add(
                "climate.temperature_checks", "Climate", "not_applicable",
                Text("Temperature checks could not run"),
                Text("The data-integrity check already reports that no finite temperature cells are available."))
            temp = None
    else:
        temp = None
    if temp is not None:
        extreme = np.isfinite(temp) & ((temp < -180.0) | (temp > 150.0))
        unusual = np.isfinite(temp) & ((temp < -100.0) | (temp > 80.0))
        status = "error" if extreme.any() else ("warning" if unusual.any() else "pass")
        report.add(
            "climate.temperature_range", "Climate", status,
            Text("Surface temperature remains inside compact-model rails"),
            Text("Annual cell temperatures span {low} to {high} °C.",
                 low=Figure(np.nanmin(temp), "z.1f"), high=Figure(np.nanmax(temp), "z.1f")),
            evidence={"minimum_c": _json_number(np.nanmin(temp), 2),
                      "maximum_c": _json_number(np.nanmax(temp), 2)},
            location=_first_location(grid, extreme if extreme.any() else unusual, "temperature"),
            place=lambda: mask_place(extreme if extreme.any() else unusual, "cells"),
            suggested_action=Text("Review stellar flux, pressure, greenhouse forcing, and elevation scaling."),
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
            Text("Seasonal temperature extrema bracket the annual mean"),
            (Text("{count} cells report a warmest season below the annual mean or "
                  "a coldest season above it.", count=count) if count else
             Text("Every finite cell's warmest and coldest seasons bracket its annual mean.")),
            evidence={"invalid_cells": count,
                      "relation": "warmest >= annual >= coldest"},
            affected_count=count, affected_share=round(share, 5), units="cells",
            location=_first_location(grid, invalid, "temperature") if count else None,
            place=lambda: mask_place(invalid, "cells"),
            expectation=Text("Seasonal extrema must contain the annual aggregate."),
            suggested_action=Text(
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
            Text("Realized ice cover matches the requested target"),
            Text("Ice covers {realized}% versus a {target}% target.",
                 realized=Figure(realized * 100, ".1f"), target=Figure(target_ice * 100, ".1f")),
            evidence={"realized_fraction": round(realized, 5),
                      "target_fraction": round(target_ice, 5)},
            suggested_action=Text("Review the ice target temperature calibration."),
        )
    else:
        report.add(
            "climate.ice_target", "Climate", "info",
            Text("Ice cover is emergent"),
            Text("No explicit ice percentage was requested; ice follows the simulated temperature field."))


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
        Text("Climate solved again around local edits"),
        (Text("1 local rebuild since the last full one solved the climate again in windows of "
              "{cells} cells in all; outside them the climate is the last full rebuild's.",
              cells=Figure(cells, ","))
         if len(solves) == 1 else
         Text("{count} local rebuilds since the last full one solved the climate again in windows of "
              "{cells} cells in all; outside them the climate is the last full rebuild's.",
              count=len(solves), cells=Figure(cells, ","))),
        evidence={"solves": [{"window": row.get("window"),
                              "rain_changed_cells": row.get("rain_changed_cells"),
                              "max_rain_change_mm": row.get("max_rain_change_mm"),
                              "max_temperature_change_c": row.get("max_temperature_change_c")}
                             for row in solves]},
        expectation=Text("Each window holds the saved world's moisture at its frame and the planet's "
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
    pit_place = None
    repair = None
    count = f"{len(sinks):,}"
    message = (Text("1 closed basin ends in a lake or salt pan, a broad sink.") if len(sinks) == 1
               else Text("{count} closed basins end in a lake or salt pan, all broad sinks.",
                         count=count))
    action = ""
    if pits:
        depths = np.array([float(basin.maximum_depth_m) for basin in pits])
        evidence.update(pit_depth_median_m=round(float(np.median(depths))),
                        pit_depth_p75_m=round(float(np.percentile(depths, 75))),
                        pit_depth_max_m=round(float(depths.max())))
        deepest = pits[int(np.argmax(depths))]
        row, column = divmod(int(deepest.pit), grid.w)
        location = _location(grid, row, column, "relief")
        span = {2: Text("two"), 3: Text("three"), 4: Text("four")}.get(PIT_MAX_CELLS, str(PIT_MAX_CELLS))
        said = {"count": count, "broad": f"{broad:,}", "pits": f"{len(pits):,}", "span": span,
                "depth": f"{evidence['pit_depth_median_m']:,}"}
        if len(sinks) == 1:
            # The one sink is the pit, so there is no broad sink beside it.
            message = Text("1 closed basin ends in a lake or salt pan: {broad} broad sinks and 1 pit "
                           "of one to {span} cells, {depth} m deep at the median.",
                           broad=said["broad"], span=span, depth=said["depth"])
        elif broad == 1 and len(pits) == 1:
            message = Text("{count} closed basins end in a lake or salt pan: 1 broad sink and 1 pit "
                           "of one to {span} cells, {depth} m deep at the median.",
                           count=count, span=span, depth=said["depth"])
        elif broad == 1:
            message = Text("{count} closed basins end in a lake or salt pan: 1 broad sink and {pits} pits "
                           "of one to {span} cells, {depth} m deep at the median.",
                           count=count, pits=said["pits"], span=span, depth=said["depth"])
        elif len(pits) == 1:
            message = Text("{count} closed basins end in a lake or salt pan: {broad} broad sinks and 1 pit "
                           "of one to {span} cells, {depth} m deep at the median.",
                           count=count, broad=said["broad"], span=span, depth=said["depth"])
        else:
            message = Text("{count} closed basins end in a lake or salt pan: {broad} broad sinks and "
                           "{pits} pits of one to {span} cells, {depth} m deep at the median.", **said)
        # The same lever drains any broad sink as shallow, and says so.
        level = evidence["pit_depth_p75_m"]
        swept = sum(len(basin.cells) > PIT_MAX_CELLS and float(basin.maximum_depth_m) <= level
                    for basin in sinks)
        evidence["broad_basins_within_p75"] = int(swept)
        lever = {"breach": f"{breach:g}", "level": f"{level:,}"}
        if not swept:
            action = Text("To drain pits into the rivers around them, raise hydro_breach_max_depth_m "
                          "(now {breach} m); {level} m would breach about three in four.", **lever)
        elif broad == 1:
            action = Text("To drain pits into the rivers around them, raise hydro_breach_max_depth_m "
                          "(now {breach} m); {level} m would breach about three in four, and the "
                          "broad sink with it.", **lever)
        elif swept == broad:
            action = Text("To drain pits into the rivers around them, raise hydro_breach_max_depth_m "
                          "(now {breach} m); {level} m would breach about three in four, and every "
                          "broad sink with them.", **lever)
        else:
            action = Text("To drain pits into the rivers around them, raise hydro_breach_max_depth_m "
                          "(now {breach} m); {level} m would breach about three in four, and {swept} "
                          "of the {broad} broad sinks with them.",
                          swept=Figure(swept, ","), broad=Figure(broad, ","), **lever)
        pit_cells = np.zeros((grid.h, grid.w), dtype=bool)
        for basin in pits:
            mark_cells(pit_cells, basin.cells)
        evidence["outlet_candidates"] = [
            {"cell": int(basin.pit), "depth_m": round(float(basin.maximum_depth_m)),
             **_location(grid, *divmod(int(basin.pit), grid.w), "relief")}
            for basin in sorted(pits, key=lambda item: (-item.maximum_depth_m, item.pit))[:200]]
        pit_place = mask_place(pit_cells, "cells", focus=(row, column))
        # The lever as a repair: the setting raised to the depth the pits
        # say, the rebuild doing the draining. It reaches the whole world,
        # so the repair says how far.
        target = float(min(level, 3000))
        drained = [basin for basin in pits if float(basin.maximum_depth_m) <= target]
        if target > breach and drained:
            repair = {
                "kind": "generation_setting",
                "setting": "hydro_breach_max_depth_m",
                "current": breach,
                "value": target,
                "title": Text("Drain the pits into their rivers"),
                "guidance": Text(
                    "Raises the depth drainage may cut through from {now} m to {level} m, "
                    "everywhere on this world. Pits that shallow drain into the rivers around "
                    "them, and so does any broad sink as shallow.",
                    now=f"{breach:g}", level=Figure(target, ",.0f")),
                "reach": {"pits": len(pits), "drained_pits": len(drained),
                          "broad_basins": broad, "drained_broad_basins": int(swept)},
                "drained": [{"cell": int(basin.pit), "depth_m": round(float(basin.maximum_depth_m))}
                            for basin in drained[:200]],
            }
    report.add(
        "hydrology.closed_basins", "Hydrology", "info",
        Text("Closed basins and pits"),
        message, evidence=evidence, location=location,
        place=pit_place, repair=repair,
        affected_count=len(pits), units="basins",
        expectation=Text("A real closed basin is a broad sink whose water evaporates. A sink one to "
                         "three cells wide and hundreds of metres deep is usually a pit the relief "
                         "generator left, though rift and basin-and-range sinks can be as narrow."),
        suggested_action=action,
        confidence="medium",
        caveat=Text("Shape is the only evidence: the water balance of every closed basin closes by evaporation."),
    )


#: Earth's recorded extremes for the annual land fields, with where they are.
#: A world past one is not wrong -- another sun, tilt or atmosphere can go
#: further -- so crossing one is reported as information, never as a fault.
EARTH_EXTREMES = {
    "temp_annual_min_c": (-57.0, Text("about −57 °C on the East Antarctic plateau "
                                      "(Plateau Station, 1966–68)")),
    "temp_annual_max_c": (35.0, Text("about 34.4 °C at Dallol, Ethiopia (1960–66)")),
    "precip_annual_max_mm": (13300.0, Text("about 11,900 mm at Mawsynram, India, "
                                           "and 13,300 mm estimated at Lloró, Colombia")),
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
    words = {"temp_annual_min_c": Text("a coldest annual mean of {value} °C", value=Figure(coldest, "z.1f")),
             "temp_annual_max_c": Text("a hottest annual mean of {value} °C", value=Figure(hottest, "z.1f")),
             "precip_annual_max_mm": Text("up to {value} mm of rain a year", value=Figure(wettest, ",.0f"))}
    report.add(
        "climate.earth_extremes", "Climate", "info" if beyond else "pass",
        (Text("Annual land climate goes past Earth's records") if beyond
         else Text("Annual land climate within Earth's recorded extremes")),
        (Text("Beyond Earth's records: {records}.",
              records=Joined((words[key] for key in beyond), "; "))
         if beyond else
         Text("Land annual means run from {coldest} to {hottest} °C, with up to {wettest} mm of rain a year.",
              coldest=Figure(coldest, "z.1f"), hottest=Figure(hottest, "z.1f"), wettest=Figure(wettest, ",.0f"))),
        evidence={"temp_annual_min_c": round(coldest, 2), "temp_annual_max_c": round(hottest, 2),
                  "precip_annual_max_mm": round(wettest, 1),
                  "earth_records": {key: value for key, (value, _where) in EARTH_EXTREMES.items()},
                  "beyond": beyond},
        location=location,
        expectation=Text("Earth's records: coldest annual mean {coldest}; hottest {hottest}; wettest "
                         "{wettest}. A world with another sun, tilt or atmosphere can go past them; "
                         "on an Earth-like world, a value beyond them is worth a look.",
                         coldest=EARTH_EXTREMES["temp_annual_min_c"][1],
                         hottest=EARTH_EXTREMES["temp_annual_max_c"][1],
                         wettest=EARTH_EXTREMES["precip_annual_max_mm"][1]),
    )


def _ecology_checks(report: _Report, grid: Grid,
                    arrays: Mapping[str, np.ndarray], cfg: Any = None) -> None:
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
    passes = int(getattr(cfg if cfg is not None else CONFIG, "biome_smoothing_passes", 1))
    expectation = Text("Transitions may be sharp, but widespread one-cell noise is a raster artifact.")
    if status == "warning" and grid.w < 1440:
        # Measured on the mountain-grain evidence seeds (2026-09-12): the same
        # world has about 40% fewer isolated cells at 1440 by 720, because a
        # mountain biome mosaic narrower than one coarse cell reads as speckle.
        expectation = Text(
            "Transitions may be sharp, but widespread one-cell noise is a raster artifact."
            " On this {width} by {height} grid a biome mosaic narrower than one cell, such as "
            "the alpine and montane belts of a mountain range, reads as isolated cells, so part "
            "of this share is the grid rather than the biomes; the Full tier's 1440 by 720 grid "
            "measured about 40% fewer on the same seed.", width=grid.w, height=grid.h)
    report.add(
        "ecology.biome_speckle", "Ecology", status,
        Text("Biome regions are spatially coherent"),
        Text("{percent}% of land cells are isolated from nearly all same-biome neighbours.",
             percent=Figure(share * 100, ".2f")),
        evidence={"isolated_land_cell_share": round(share, 5), "grid": [grid.w, grid.h]},
        location=speckle_location,
        place=lambda: mask_place(visible_speckle, "cells"),
        expectation=expectation,
        suggested_action=Text("Inspect the marked area; if the pattern is visible, increase biome "
                              "smoothing by one pass and regenerate."),
        # One pass more than the world has, up to the setting's three.
        repair={
            "kind": "generation_setting",
            "setting": "biome_smoothing_passes",
            "current": passes,
            "value": passes + 1,
            "title": Text("Smooth isolated biome cells"),
            "guidance": Text(
                "This changes only isolated categorical biome cells; it does "
                "not blur elevation, coastlines, rivers, lakes, or climate."),
        } if status == "warning" and passes < 3 else None,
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
        Text("Land drainage produces mapped river channels"),
        (Text("No river cells crossed the configured drainage threshold.")
         if status == "warning" else
         Text("{count} cells form the rendered river network.", count=Figure(river_cells, ","))),
        evidence={"river_cells": river_cells},
        suggested_action=Text("Lower the river drainage threshold or review the precipitation field."),
    )

    overlap = rivers & (lakes | salt_pans)
    overlap_cells = int(overlap.sum())
    overlap_share = overlap_cells / max(river_cells, 1)
    status = "error" if overlap_cells else "pass"
    report.add(
        "hydrology.river_standing_water_overlap", "Hydrology", status,
        Text("River channels terminate at standing-water shorelines"),
        (Text("{count} river cells ({share}) also belong to a lake or salt pan.",
              count=Figure(overlap_cells, ","), share=f"{overlap_share:.1%}")
         if overlap_cells else
         Text("No rendered river cell lies inside a lake or salt pan.")),
        evidence={"overlap_cells": overlap_cells,
                  "river_overlap_share": round(overlap_share, 6)},
        location=_first_location(grid, overlap, "relief"),
        place=lambda: mask_place(overlap, "cells"),
        expectation=Text(
            "Incoming rivers stop at a shoreline; an open lake emits one distinct "
            "outlet reach from its spill saddle."),
        suggested_action=Text("Rebuild this world's hydrology with the current water-system model."),
    )

    drainage = arrays.get("drainage_km2")
    if drainage is not None and land.any():
        drainage = np.asarray(drainage, dtype=float)
        max_drainage = float(np.nanmax(np.where(land, drainage, np.nan)))
        land_area = float(grid.cell_area_km2[land].sum())
        share = max_drainage / max(land_area, 1.0)
        status = "warning" if share > 0.72 else "pass"
        basin_location = _peak_location(grid, drainage, land, "relief")

        def largest_basin():
            # The basin whose outlet drains the most land, by its own id
            # where the world saved one, else the land that drains to it.
            ids = arrays.get("drainage_basin_id")
            if ids is None and hydrology is not None:
                ids = getattr(hydrology, "drainage_basin_id", None)
            row, column = basin_location["row"], basin_location["column"]
            if ids is not None and np.asarray(ids).shape == land.shape:
                ids = np.asarray(ids)
                if int(ids[row, column]) > 0:
                    return mask_place(ids == ids[row, column], "basin",
                                      focus=(row, column), whole=True)
            return mask_place(land, "basin", focus=(row, column), whole=True)

        report.add(
            "hydrology.dominant_basin", "Hydrology", status,
            Text("No single drainage basin overwhelms the land surface"),
            Text("The largest recorded catchment is {percent}% of all land area.",
                 percent=Figure(share * 100, ".1f")),
            evidence={"largest_drainage_km2": round(max_drainage),
                      "land_area_share": round(share, 4)},
            location=basin_location,
            place=largest_basin,
            expectation=Text("A planet-spanning basin can be valid, but should be an intentional "
                             "world-defining feature."),
            suggested_action=Text("Inspect the outlet and divides; sculpt a saddle if regional "
                                  "drainage is preferred."),
            repair={
                "kind": "guided_sculpt",
                "tool": "ridge",
                "radius_km": 450,
                "intensity_m": 700,
                "bearing_deg": 45,
                "title": Text("Subtle drainage divide"),
                "guidance": Text(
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
        hairpins = np.zeros((grid.h, grid.w), dtype=bool)
        elbows = np.zeros((grid.h, grid.w), dtype=bool)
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
            # The bend is at the middle cell of each pair of steps.
            hairpins[rows[1:-1][sharp], columns[1:-1][sharp]] = True
            elbows[rows[1:-1][orthogonal], columns[1:-1][orthogonal]] = True
            if first_turn is None and sharp.any():
                index = int(np.flatnonzero(sharp)[0]) + 1
                first_turn = _location(grid, int(rows[index]), int(columns[index]), "relief")
            if first_orthogonal is None and orthogonal.any():
                index = int(np.flatnonzero(orthogonal)[0]) + 1
                first_orthogonal = _location(
                    grid, int(rows[index]), int(columns[index]), "relief")
        loop_location = None
        loop_cells = np.zeros((grid.h, grid.w), dtype=bool)
        if looping:
            row, column = np.unravel_index(int(looping[0][0]), (grid.h, grid.w))
            loop_location = _location(grid, row, column, "relief")
            loop_cells.ravel()[looping[0]] = True
        report.add(
            "hydrology.river_loops", "Hydrology", "error" if looping else "pass",
            Text("River paths do not loop back on themselves"),
            (Text("{count} traced branches revisit an earlier cell.", count=len(looping))
             if looping else
             Text("All {count} traced headwater paths terminate without a loop.", count=len(branches))),
            evidence={"looping_branches": len(looping)}, location=loop_location,
            place=lambda: mask_place(loop_cells, "reach", whole=True),
            suggested_action=Text("Inspect the conditioned basin graph and canonical channel receiver "
                                  "at the marked cell."),
        )
        turn_share = sharp_turns / max(routed_turns, 1)
        status = "warning" if turn_share > 0.02 else "pass"
        hairpin_place = mask_place(hairpins, "cells") if status == "warning" else None
        # One conservative Smooth stroke through the densest hairpins, drawn
        # for the author to look at; the rebuild reroutes the whole network.
        stroke = (smoothing_stroke(hairpins, (hairpin_place["center"]["row"],
                                              hairpin_place["center"]["column"]),
                                   radius_km=150)
                  if hairpin_place else None)
        report.add(
            "hydrology.hairpin_turns", "Hydrology", status,
            Text("River routing avoids repeated raster hairpins"),
            Text("{percent}% of routed bends reverse by more than about 135°.",
                 percent=Figure(turn_share * 100, ".2f")),
            evidence={"sharp_turns": sharp_turns, "routed_turns": routed_turns,
                      "sharp_turn_share": round(turn_share, 5)},
            location=first_turn,
            place=hairpin_place,
            expectation=Text("A few mountain hairpins are plausible; widespread reversals make "
                             "rivers look synthetic."),
            suggested_action=Text("Inspect the marked branch and smooth only the local drainage "
                                  "surface if needed."),
            repair={
                "kind": "prepared_sculpt" if stroke else "guided_sculpt",
                "tool": "smooth",
                "radius_km": 150,
                "intensity_m": 500,
                "bearing_deg": 45,
                "title": Text("Local drainage smoothing"),
                "guidance": (Text(
                    "One conservative Smooth stroke through the densest hairpins is drawn "
                    "for you; the rebuild reroutes the whole drainage network.") if stroke
                    else Text(
                    "Apply one conservative smoothing stroke around the hairpin; "
                    "the next simulation will reroute the full drainage network.")),
                **({"edit": stroke} if stroke else {}),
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
            Text("River geometry is not dominated by right-angle raster elbows"),
            Text("{percent}% of delivered sub-cell bends turn by about 90 degrees (the underlying "
                 "raster path is {raster}%).",
                 percent=Figure(orthogonal_share * 100, ".2f"),
                 raster=Figure(raster_orthogonal_share * 100, ".2f")),
            evidence={"orthogonal_turns": orthogonal_turns,
                      "routed_turns": routed_turns,
                      "raster_orthogonal_turn_share": round(
                          raster_orthogonal_share, 5),
                      "delivered_orthogonal_turn_share": round(
                          orthogonal_share, 5),
                      "geometry_model": geometry_diag.get("geometry", "raster centres")},
            location=first_orthogonal,
            place=lambda: mask_place(elbows, "cells"),
            expectation=Text(
                "Individual sharp bends can be real, but repeated one-cell right-angle "
                "turns reveal centre-to-centre raster routing."),
            suggested_action=Text(
                "Rebuild the network with continuous flow angles and sub-cell channel geometry."),
        )
    else:
        report.add(
            "hydrology.river_geometry", "Hydrology", "info",
            Text("Detailed river path geometry is unavailable"),
            Text("This saved world predates path-level diagnostics; cell-level drainage checks still ran."))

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
            Text("The canonical channel graph is directed and acyclic"),
            (Text("{looping} reaches enter a graph cycle and {invalid} have an invalid downstream link.",
                  looping=len(graph_loops), invalid=len(invalid_links))
             if status == "error" else
             Text("All {count} reaches have at most one valid downstream reach and no cycle.",
                  count=len(reaches))),
            evidence={
                "reach_count": len(reaches),
                "looping_reaches": len(graph_loops),
                "invalid_downstream_links": len(invalid_links),
                "maximum_strahler_order": max(
                    int(reach.get("stream_order", 0)) for reach in reaches),
            },
            place=lambda: mask_place(_reach_cells(grid, reaches, {*graph_loops, *invalid_links}),
                                     "reach", whole=True),
            suggested_action=Text("Rebuild channel segmentation from the canonical receiver field."),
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
            Text("Delta distributaries leave their trunk, run downhill to the sea and share all its water"),
            # The problems are delta_building's own words, each its own message.
            (Text("{count} distributary problem(s): {problems}",
                  count=len(found["problems"]), problems=Joined(found["problems"][:3], "; "))
             if found["problems"] else
             Text("{arms} channels over {deltas} built deltas; each delta's shares sum to one "
                  "and its arms carry all the water at its apex.",
                  arms=f"{found['arms']}", deltas=f"{found['deltas']}")),
            evidence=found,
            suggested_action=Text("Rebuild the world so the deltas are planned on its final ground."),
        )

    basin_ids = getattr(hydrology, "drainage_basin_id", None)
    if basin_ids is not None:
        basin_ids = np.asarray(basin_ids)
        missing = land & (basin_ids <= 0)
        basin_count = int(np.unique(basin_ids[land & (basin_ids > 0)]).size)
        report.add(
            "hydrology.basin_coverage", "Hydrology",
            "error" if missing.any() else "pass",
            Text("Every land cell belongs to an outlet-defined drainage basin"),
            (Text("{count} land cells lack a watershed identifier.", count=Figure(int(missing.sum()), ","))
             if missing.any() else
             Text("All land cells are assigned across {count} watershed IDs.",
                  count=Figure(basin_count, ","))),
            evidence={
                "unassigned_land_cells": int(missing.sum()),
                "basin_count": basin_count,
            },
            location=_first_location(grid, missing, "drainage") if missing.any() else None,
            place=lambda: mask_place(missing, "cells"),
            suggested_action=Text("Rebuild terminal tracing from the conditioned receiver forest."),
        )

    lake_nodes = list(getattr(hydrology, "lake_nodes", []) or [])

    def lake_place(nodes):
        # Each lake whole: its own cells, or its pit when it kept none.
        mask = np.zeros(land.shape, dtype=bool)
        for node in nodes:
            cells = getattr(node, "cells", None)
            mark_cells(mask, cells if cells is not None and len(cells) else [int(node.pit)])
        return mask_place(mask, "lakes", whole=True)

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
            Text("Every hydraulically open lake has one outlet and every closed lake has none"),
            (Text("{count} lake nodes have an outlet inconsistent with their solved water regime.",
                  count=len(invalid_outlets))
             if invalid_outlets else
             Text("All {count} lake nodes have a valid outlet topology.", count=len(lake_nodes))),
            evidence={
                "lake_nodes": len(lake_nodes),
                "open_lakes": sum(
                    bool(node.hydrologically_open) for node in lake_nodes),
                "invalid_outlets": len(invalid_outlets),
            },
            location=invalid_location,
            place=lambda: lake_place(invalid_outlets[:12]),
            suggested_action=Text("Rebuild the basin graph and lake water balance."),
        )

        residuals = []
        authored_levels = False
        for node in lake_nodes:
            routing = getattr(node, "routing", None) or {}
            authored_levels |= bool(routing.get("authored_level"))
            exchange = float(routing.get("author_exchange_m3yr", 0.))
            residual = (
                float(node.inflow_m3yr) + float(node.precipitation_m3yr)
                + exchange
                - float(node.evaporation_m3yr) - float(node.seepage_m3yr)
                - float(node.outflow_m3yr) - float(node.storage_change_m3yr))
            scale = max(
                abs(float(node.inflow_m3yr)) + abs(float(node.precipitation_m3yr)),
                abs(exchange), 1.0)
            residuals.append(abs(residual) / scale)
        worst = max(residuals, default=0.0)
        worst_lake = lake_nodes[int(np.argmax(residuals))] if residuals else None
        report.add(
            "hydrology.lake_water_balance", "Hydrology",
            "error" if worst > 1e-8 else "pass",
            Text("Lake water budgets conserve mass"),
            Text("The worst normalized lake-node balance residual is {residual}.",
                 residual=f"{worst:.2e}"),
            evidence={"maximum_normalized_residual": worst},
            place=lambda: lake_place([worst_lake]) if worst_lake is not None else None,
            expectation=Text(
                "Inflow, direct precipitation and authored water exchange balance evaporation, "
                "seepage, outflow and storage change.") if authored_levels else Text(
                "Inflow plus direct precipitation equals evaporation, seepage, "
                "outflow, and storage change."),
            suggested_action=Text("Inspect the lake-node routing ledger."),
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
        Text("Dry river channels agree with the delivered terrain"), channel.message,
        evidence=channel.evidence, location=location, units="m",
        place=lambda: mask_place(_reach_cells(
            grid, reaches, [(channel.evidence.get("worst_edge") or {}).get("reach_id", -1)]),
            "reach", focus=(channel.location["row"], channel.location["column"]), whole=True)
        if channel.location else None,
        affected_count=channel.evidence.get("uphill_dry_edges"),
        expectation=Text("Every dry surface channel edge descends or is level within saved height precision."),
        suggested_action=Text("Inspect the marked river segment, delivered relief and lake boundary; "
                              "reconcile terrain, flow and lake budgets together."),
        caveat=Text("Wet contacts are counted separately. This checks native channel cells, not spline "
                    "artwork or a solved lake water surface."),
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
            Text("River reaches descend on the delivered terrain"),
            (Text("{uphill} of {count} reaches ({share}) end higher than they start; the largest "
                  "rise is {rise} m.",
                  uphill=Figure(monotonic['uphill_count'], ","), count=Figure(monotonic['reach_count'], ","),
                  share=f"{share:.1%}", rise=Figure(monotonic['maximum_rise_m'], ".0f"))
             if monotonic["uphill_count"] else
             Text("All {count} reaches end at or below their start.",
                  count=Figure(monotonic['reach_count'], ","))),
            evidence={"uphill_count": int(monotonic["uphill_count"]),
                      "reach_count": int(monotonic["reach_count"]),
                      "uphill_share": round(float(share), 6),
                      "maximum_rise_m": round(float(monotonic["maximum_rise_m"]), 3),
                      "reference_range": [low, high]},
            affected_count=int(monotonic["uphill_count"]),
            affected_share=round(float(share), 6),
            place=lambda: mask_place(_reach_cells(
                grid, reaches, _uphill_reaches(reaches, arrays.get("elevation"))), "cells"),
            expectation=Text("This legacy network statistic compares reach endpoints; "
                             "the separate dry-channel check assesses every native edge. "
                             "Its broad reference band is not permission for uphill dry rivers."),
            suggested_action=Text("Compare the routing water surface (ground and lake "
                                  "levels) before attributing this to routing; heavy "
                                  "sculpt edits and low-resolution grids raise it."),
            caveat=Text("Measured on delivered elevation, not the routing water surface."),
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
            Text("River networks branch like dendritic drainage"),
            (Text("Streams take {t1} side tributaries one order lower and {t2} two orders lower, "
                  "which implies a Horton bifurcation ratio of {ratio} against a {low}–{high} "
                  "dendritic band.",
                  t1=Figure(tokunaga['t1'], ".2f"), t2=Figure(tokunaga['t2'], ".2f"), ratio=Figure(ratio, ".2f"),
                  low=Figure(low, ".0f"), high=Figure(high, ".0f"))
             if median is None else
             Text("Streams take {t1} side tributaries one order lower and {t2} two orders lower, "
                  "which implies a Horton bifurcation ratio of {ratio} against a {low}–{high} "
                  "dendritic band; the per-basin median is {median}.",
                  t1=Figure(tokunaga['t1'], ".2f"), t2=Figure(tokunaga['t2'], ".2f"), ratio=Figure(ratio, ".2f"),
                  low=Figure(low, ".0f"), high=Figure(high, ".0f"), median=Figure(median, ".2f"))),
            evidence={"bifurcation_ratio_tokunaga": rounded(ratio),
                      "tokunaga_a": rounded(tokunaga.get("a")),
                      "tokunaga_c": rounded(tokunaga.get("c")),
                      "bifurcation_ratio_basin_median": rounded(median),
                      "bifurcation_ratio_mean": rounded(pooled),
                      "stream_order_max": form["orders"].get("maximum_order"),
                      "reference_range": [low, high]},
            place=lambda: mask_place(_reach_cells(
                grid, reaches, _basin_outside_band(reaches, low, high, float(ratio))),
                "basin", whole=True),
            expectation=Text("Strahler stream counts fall by 3–5× per order in a "
                             "large basin."),
            suggested_action=Text("Side-branching follows the valley pattern of "
                                  "the terrain more than the channel threshold; "
                                  "see docs/HYDROLOGY-VALIDATION.md."),
            caveat=Text("Read from side tributaries over the whole map, so it does "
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
            Text("Hack's law exponent"),
            (Text("Main-stem length scales with basin area to the power {exponent} across {sample} "
                  "basins; the Earth-like band is {low}–{high}.",
                  exponent=Figure(exponent, ".2f"), sample=f"{form['hack']['sample']}",
                  low=Figure(low, ".1f"), high=Figure(high, ".1f"))
             if inside else
             Text("Main-stem length scales with basin area to the power {exponent} across {sample} "
                  "basins; the Earth-like band is {low}–{high}, so this world sits outside it.",
                  exponent=Figure(exponent, ".2f"), sample=f"{form['hack']['sample']}",
                  low=Figure(low, ".1f"), high=Figure(high, ".1f"))),
            evidence={"hack_exponent": round(float(exponent), 4),
                      "sample": int(form["hack"]["sample"]),
                      "reference_range": [low, high]},
            confidence="medium",
            caveat=Text("One log-log fit over every terminal basin; informational only."),
        )


def _civilization_checks(report: _Report, grid: Grid,
                         arrays: Mapping[str, np.ndarray], civilization: Any = None) -> None:
    if "suitability" in arrays:
        fit = np.asarray(arrays["suitability"], dtype=float)
        bad = np.isfinite(fit) & ((fit < -1e-6) | (fit > 1.000001))
        report.add(
            "civilization.suitability_bounds", "Civilization",
            "error" if bad.any() else "pass",
            Text("Settlement suitability remains normalized"),
            (Text("Suitability escaped the expected zero-to-one interval.")
             if bad.any() else Text("All saved suitability values lie between zero and one.")),
            evidence={"out_of_bounds_cells": int(bad.sum())},
            location=_first_location(grid, bad, "civilization"),
            place=lambda: mask_place(bad, "cells"),
            suggested_action=Text("Inspect civilization suitability normalization."),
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
            Text("Civilization cradles begin on land"),
            (Text("{count} cradle locations fall on open water.", count=len(misplaced))
             if misplaced else
             Text("All {count} civilization cradles begin on land.", count=len(hearths))),
            evidence={"misplaced_hearths": len(misplaced)},
            location=_location(grid, *misplaced[0], "civilization") if misplaced else None,
            place=lambda: mask_place(_cells_mask(grid, misplaced), "cells"),
            suggested_action=Text("Re-run cradle selection after hydrology and coastline changes."),
        )


def build_simulation_health(
        grid: Grid, cfg: Any, *, elevation: np.ndarray, land: np.ndarray,
        climate: Any = None, hydrology: Any = None, civilization: Any = None,
        settlement: Any = None, biome_id: Optional[np.ndarray] = None,
        tectonics: Any = None,
        tectonic_provenance: Optional[Mapping[str, Any]] = None,
        arrays: Optional[Mapping[str, np.ndarray]] = None,
        river_reaches: Optional[Sequence[Mapping[str, Any]]] = None,
        author: Optional[AuthorGround] = None,
        source: str = "live simulation") -> Dict[str, Any]:
    """Build a JSON-safe health report from live objects or supplied fields.

    ``river_reaches`` are the channel-graph reaches: the live hydrology's
    records during a build, or the saved ``hydrology_graph.json`` reaches for
    a world inspected later. When neither is available the network checks
    are skipped rather than guessed.

    ``author`` is the ground the author supplied on an imported, drawn or
    preserved world (world/health_places.author_ground); a finding whose
    place lies in it says so.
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
        for key in ("drainage_km2", "is_river", "lake", "salt_pan", "drainage_basin_id"):
            if getattr(hydrology, key, None) is not None:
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
        if getattr(tectonics, "plate_id", None) is not None:
            fields.setdefault("plate_id", np.asarray(tectonics.plate_id))

    report = _Report(source)
    _core_checks(report, grid, fields, cfg)
    valid_fields = {
        key: value for key, value in fields.items()
        if np.asarray(value).ndim < 2 or np.asarray(value).shape == (grid.h, grid.w)
    }
    _tectonic_checks(report, grid, valid_fields, tectonic_provenance)
    _climate_checks(report, grid, valid_fields, cfg)
    _local_solve_check(report, ((getattr(climate, "moisture_provenance", None) or {})
                                if climate is not None else {}).get("local_solves"))
    _ecology_checks(report, grid, valid_fields, cfg)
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
            # The provenance's own kind and warning are passed through as written.
            "scope": tectonic_scope.get("kind", Text("saved tectonic snapshot")),
            "limit": tectonic_scope.get(
                "causal_warning",
                Text("The health report tests the recorded snapshot; it does not prove every "
                     "geological history is unique.")),
        },
        {
            "system": "Orbit and seasons",
            "scope": Text("inverse-square stellar forcing, eccentricity, obliquity, precession, and "
                          "seasonal sampling"),
            "limit": Text("Orbital cycles are compact quasiperiodic forcing, not an N-body integration."),
        },
        {
            "system": "Tides",
            "scope": Text("equilibrium forcing plus shelf and coastal-shape amplification"),
            "limit": Text("Tidal output is climatological and is not an hourly hydrodynamic tide table."),
        },
        {
            "system": "Glaciation",
            "scope": Text("one bounded cold-phase reconstruction: ice from polar and alpine accumulation, "
                          "flux-dependent erosion and retreat deposits"),
            "limit": Text("No glacial isostatic adjustment: land that carried ice is neither depressed "
                          "under it nor rebounding after it, and ice volume does not move sea level. "
                          "Deep Time's optional ice, isostasy and sea-level feedback models both "
                          "through a history."),
        },
        {
            "system": "Moisture",
            "scope": Text("climatological column-moisture transport with ocean, recycled, and "
                          "unresolved source tracers"),
            "limit": Text("Source accounting and calibrated rainfall are explanatory proxies, not CFD "
                          "or a prognostic atmospheric water cycle."),
        },
    ]
    for entry in model_scope:
        said = messages(entry, ("scope", "limit"))
        if said is not None:
            entry["i18n"] = said
    _settle_places(report, grid, author)
    return report.finish(model_scope)


def _settle_places(report: _Report, grid: Grid, author: Optional[AuthorGround]) -> None:
    """Give every finding a place, and say whose ground it is on.

    A finding about the whole world says so; one that only knows its cell
    gets that cell. On an imported or drawn world a finding carries the
    words for whose ground it is about -- the author's, CartoVox's, or
    both -- and a repair that works through the rebuild's drainage repair is
    withdrawn where the author's kept ground holds the drainage as drawn:
    the rebuild would leave it as it is.
    """
    for check in report.checks:
        if check["status"] not in {"warning", "error"} and "place" not in check:
            continue
        if "place" not in check:
            if PLACE_KINDS.get(check["id"]) == "world":
                check["place"] = {"kind": "world"}
            elif check.get("location"):
                found = point_place(check["location"], grid.h, grid.w,
                                    PLACE_KINDS.get(check["id"], "cells"))
                if found:
                    check["place"] = found
        reading = ground_reading(check["id"], check.get("place"), author)
        if reading is None:
            continue
        if reading["source"] in {"simulated", "partly"} and check["status"] not in {"warning", "error"}:
            # Only a finding needs saying whose ground it is about.
            continue
        check["ground"] = reading
        repair = check.get("repair") or {}
        if (reading["kept"] and repair.get("kind") == "generation_setting"
                and repair.get("setting") == "hydro_breach_max_depth_m"):
            check.pop("repair")


#: The number each repairable finding is measured by, smaller being better,
#: for a repair that eased a finding without clearing it.
REPAIR_MEASURES = {
    "ecology.biome_speckle": "isolated_land_cell_share",
    "hydrology.hairpin_turns": "sharp_turn_share",
    "terrain.compact_inland_seas": "circularity",
    "hydrology.closed_basins": "pits",
    "hydrology.dominant_basin": "land_area_share",
}


def _title_message(record: Mapping[str, Any], title: Any) -> Optional[Any]:
    """The saved message for ``record``'s title, if it still says ``title``.

    Saved reports are plain JSON, so the message is read from the record's
    "i18n" sidecar rather than from a ``Text``.
    """
    sidecar = record.get("i18n") if isinstance(record, Mapping) else None
    said = sidecar.get("title") if isinstance(sidecar, Mapping) else None
    return said if said is not None and english(said) == str(title or "") else None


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
        item = {
            "id": check_id,
            "system": representative.get("system", "Simulation"),
            "title": representative.get("title", check_id),
            "previous_status": old.get("status", "absent"),
            "current_status": new.get("status", "absent"),
        }
        said = _title_message(representative, item["title"])
        if said is not None:
            item["i18n"] = {"title": said}
        return item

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
        repaired = {
            "check_id": check_id,
            "title": attempt.get("title") or check.get("title") or check_id,
            "tool": attempt.get("tool"),
            "outcome": outcome_by_id.get(check_id, "unchanged"),
            "current_status": new_checks.get(check_id, {}).get(
                "status", "absent"),
        }
        # A repair that left the finding standing can still have moved its
        # measure: say so, with the two numbers.
        measure = REPAIR_MEASURES.get(check_id)
        if measure and repaired["outcome"] in {"persistent", "unchanged"}:
            before = _json_number((old_checks.get(check_id, {}).get("evidence") or {}).get(measure), 6)
            after = _json_number((new_checks.get(check_id, {}).get("evidence") or {}).get(measure), 6)
            if before is not None and after is not None and after < before:
                repaired.update(outcome="reduced", measure=measure, before=before, after=after)
        said = (_title_message(check, repaired["title"])
                or _title_message(check.get("repair") or {}, repaired["title"]))
        if said is not None:
            repaired["i18n"] = {"title": said}
        attempted_repairs.append(repaired)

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
    return draft_tier_as_note(normalized)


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
            "biome_id", "suitability", "realm", "plate_id", "drainage_basin_id",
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
        author=author_ground(cfg, world_dir, land),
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
                    # The summary was said again, so its message follows it.
                    said = {key: value for key, value in (normalized.get("i18n") or {}).items()
                            if key != "summary"}
                    said.update(totals.get("i18n") or {})
                    if said:
                        normalized["i18n"] = said
                    else:
                        normalized.pop("i18n", None)
                    normalized["score"] = max(0, int(normalized.get("score", 100)) + channel["score_effect"])
                    normalized["supplemental_checks_source"] = "Current saved native channels; original recorded findings retained"
            return normalized
    return build_saved_simulation_health(world_dir)
