"""Inspectable evidence for the kinematic tectonic snapshot.

This report deliberately separates what the generator calculates from what it
does not.  Plates have Euler rotations and boundaries are classified from their
relative motion.  The model does not integrate those plates through geological
time, so it must not be described as a simulated supercontinent cycle.
"""

from __future__ import annotations

import math
import os
from typing import Any, Dict, Optional

import numpy as np

from .sphere import jump_flood_distance
from .tectonics import (ARC, COLLIDE, RIFT, RIDGE, SUBDUCT, TRANSFORM,
                        BOUNDARY_NAMES, count_four_way_junctions)


BOUNDARY_ORDER = (COLLIDE, SUBDUCT, ARC, RIFT, RIDGE, TRANSFORM)


def _number(value: float, digits: int = 2) -> Optional[float]:
    return round(float(value), digits) if np.isfinite(value) else None


def _percentile(field: np.ndarray, mask: np.ndarray, q: float,
                digits: int = 1) -> Optional[float]:
    values = np.asarray(field)[mask]
    if not values.size:
        return None
    return _number(np.percentile(values, q), digits)


def _euler_pole(euler: np.ndarray) -> Dict[str, float]:
    vector = np.asarray(euler, dtype=float)
    lat = math.degrees(math.asin(float(np.clip(vector[2], -1.0, 1.0))))
    lon = math.degrees(math.atan2(float(vector[1]), float(vector[0])))
    return {"latitude_deg": round(lat, 3), "longitude_deg": round(lon, 3)}


def _response(elevation: np.ndarray, near: np.ndarray, reference: np.ndarray,
              expected: str) -> Dict[str, Any]:
    near_median = _percentile(elevation, near, 50)
    reference_median = _percentile(elevation, reference, 50)
    difference = None
    if near_median is not None and reference_median is not None:
        difference = round(near_median - reference_median, 1)
    return {
        "expected_signal": expected,
        "sample_cells": int(near.sum()),
        "median_near_m": near_median,
        "median_reference_m": reference_median,
        "difference_m": difference,
        "near_p10_m": _percentile(elevation, near, 10),
        "near_p90_m": _percentile(elevation, near, 90),
    }


def build_tectonic_provenance(grid, tectonics, elevation: np.ndarray,
                              land: Optional[np.ndarray] = None) -> Dict[str, Any]:
    """Return a JSON-safe audit of plates, boundaries, motion, and relief."""
    elev = np.asarray(elevation, dtype=float)
    land = np.asarray(tectonics.land if land is None else land, dtype=bool)
    area = np.asarray(grid.cell_area_km2, dtype=float)
    total_area = max(float(area.sum()), 1.0)

    plates = []
    continental = np.asarray(tectonics.continental_mask, dtype=bool)
    for plate in tectonics.plates:
        mask = tectonics.plate_id == plate.id
        plate_area = float(area[mask].sum())
        continental_area = float(area[mask & continental].sum())
        plates.append({
            "id": int(plate.id),
            "area_mkm2": round(plate_area / 1e6, 3),
            "planet_area_share": round(plate_area / total_area, 5),
            "continental_crust_share": round(
                continental_area / max(plate_area, 1.0), 5),
            "oceanic_crust_reference_age_myr": round(float(plate.age_myr), 2),
            "angular_speed_deg_per_myr": round(float(plate.omega), 4),
            "euler_pole": _euler_pole(plate.euler),
            "primary_ridge_id": getattr(plate, "motion_anchor_id", None),
            "motion_alignment": _number(
                getattr(plate, "motion_alignment", float("nan")), 4),
        })

    ridge_anchors = []
    for anchor in getattr(tectonics, "primary_ridge_anchors", []):
        plate_a, plate_b = anchor["pair"]
        contact = tectonics.is_boundary & (
            ((tectonics.plate_id == plate_a)
             & (tectonics.other_plate == plate_b))
            | ((tectonics.plate_id == plate_b)
               & (tectonics.other_plate == plate_a)))
        divergent = contact & np.isin(tectonics.btype, (RIFT, RIDGE))
        ridge = contact & (tectonics.btype == RIDGE)
        ridge_anchors.append({
            "id": int(anchor["id"]),
            "plate_pair": [int(plate_a), int(plate_b)],
            "location": _euler_pole(anchor["xyz"]),
            "sampled_boundary_cells": int(anchor["boundary_cells"]),
            "approx_contact_length_km": round(
                float(anchor["boundary_length_km"])),
            "oceanic_contact_share": round(float(anchor["oceanic_share"]), 4),
            "active_contact_cells": int(contact.sum()),
            "divergent_contact_share": round(
                float(divergent.sum()) / max(int(contact.sum()), 1), 4),
            "spreading_ridge_contact_share": round(
                float(ridge.sum()) / max(int(contact.sum()), 1), 4),
        })

    alignments = [
        plate["motion_alignment"] for plate in plates
        if plate["motion_alignment"] is not None
    ]
    divergent_shares = [
        anchor["divergent_contact_share"] for anchor in ridge_anchors
        if anchor["active_contact_cells"]
    ]
    motion_summary = {
        "kind": getattr(tectonics, "motion_model", "deep_time_euler_motions"),
        **({"reference_grid": list(tectonics.motion_reference_grid)}
           if hasattr(tectonics, "motion_reference_grid") else {}),
        "primary_ridge_count": len(ridge_anchors),
        "mean_plate_alignment_away_from_ridges": (
            round(float(np.mean(alignments)), 4) if alignments else None),
        "mean_primary_contact_divergent_share": (
            round(float(np.mean(divergent_shares)), 4)
            if divergent_shares else None),
        "primary_ridges": ridge_anchors,
    }

    boundary_rows = []
    for boundary_type in BOUNDARY_ORDER:
        mask = tectonics.btype == boundary_type
        # Boundaries occupy cells on both sides of a seam. Half of the local
        # square-cell span is therefore a more useful line-length estimate than
        # counting the whole double-width raster band.
        span_km = np.sqrt(area)
        approx_length = float((span_km[mask] * 0.5).sum())
        boundary_rows.append({
            "type": BOUNDARY_NAMES[boundary_type],
            "code": int(boundary_type),
            "cells": int(mask.sum()),
            "approx_length_km": round(approx_length),
            "median_relative_speed_cm_per_year": _number(
                np.percentile(tectonics.rel_speed[mask], 50)
                * grid.radius_km * 0.1, 3) if mask.any() else None,
            "median_normalized_intensity": _percentile(
                tectonics.b_intensity, mask, 50, digits=3),
            "land_share": round(float(mask[land].sum()) / max(int(mask.sum()), 1), 4),
            "elevation_p10_m": _percentile(elev, mask, 10),
            "elevation_median_m": _percentile(elev, mask, 50),
            "elevation_p90_m": _percentile(elev, mask, 90),
        })

    if np.asarray(tectonics.is_boundary).any():
        distance_to_boundary, _ = jump_flood_distance(
            grid, np.asarray(tectonics.is_boundary, dtype=bool))
    else:
        distance_to_boundary = np.full(elev.shape, np.inf)
    stable_ocean = (~land) & (distance_to_boundary >= 700.0)
    stable_land = land & (distance_to_boundary >= 700.0)

    boundary_distances = {}

    def near_boundary(boundary_type: int, reach_km: float) -> np.ndarray:
        source = tectonics.btype == boundary_type
        if not source.any():
            return np.zeros(elev.shape, dtype=bool)
        if boundary_type not in boundary_distances:
            boundary_distances[boundary_type] = jump_flood_distance(grid, source)[0]
        distance = boundary_distances[boundary_type]
        return distance <= reach_km

    ridge_near = near_boundary(RIDGE, 260.0) & ~land
    collision_near = near_boundary(COLLIDE, 320.0) & land
    leading_edge_near = near_boundary(SUBDUCT, 520.0) & land
    rift_near = near_boundary(RIFT, 220.0) & land
    trench_near = (near_boundary(SUBDUCT, 180.0)
                   | near_boundary(ARC, 160.0)) & ~land

    signals = {
        "spreading_ridge_swell": _response(
            elev, ridge_near, stable_ocean,
            "ocean floor near spreading ridges should stand above old basin floor"),
        "subduction_trench": _response(
            elev, trench_near, stable_ocean,
            "the low tail near convergent ocean boundaries should deepen"),
        "continental_collision_uplift": _response(
            elev, collision_near, stable_land,
            "continental collision zones should rise above stable continental crust"),
        "leading_edge_orogeny": _response(
            elev, leading_edge_near, stable_land,
            "continental leading edges near subduction should rise above stable crust"),
        "continental_rift_relief": _response(
            elev, rift_near, stable_land,
            "rift floors and shoulders should widen the local elevation range"),
    }
    # Trench depth is a lower-tail signal; make the directly comparable value
    # explicit instead of asking a reader to infer it from the medians.
    trench = signals["subduction_trench"]
    stable_ocean_p10 = _percentile(elev, stable_ocean, 10)
    trench["reference_p10_m"] = stable_ocean_p10
    trench["p10_difference_m"] = (
        round(trench["near_p10_m"] - stable_ocean_p10, 1)
        if trench["near_p10_m"] is not None and stable_ocean_p10 is not None
        else None)

    ridge_delta = signals["spreading_ridge_swell"]["difference_m"]
    collision_delta = signals["continental_collision_uplift"]["difference_m"]
    leading_edge_delta = signals["leading_edge_orogeny"]["difference_m"]
    trench_delta = trench["p10_difference_m"]
    checks = {
        "finite_motion_fields": bool(
            np.isfinite(tectonics.vel_e).all()
            and np.isfinite(tectonics.vel_n).all()
            and np.isfinite(tectonics.rel_speed).all()),
        "spreading_ridges_present": bool((tectonics.btype == RIDGE).any()),
        "ridge_swell_signal_positive": None if ridge_delta is None else ridge_delta > 0,
        "trench_low_tail_deepens": None if trench_delta is None else trench_delta < 0,
        "collision_uplift_signal_positive": (
            None if collision_delta is None else collision_delta > 0),
        "leading_edge_uplift_signal_positive": (
            None if leading_edge_delta is None else leading_edge_delta > 0),
        "triple_junction_topology_only": (
            count_four_way_junctions(tectonics.plate_id) == 0),
        "plate_motion_correlated_with_primary_ridges": (
            None if not alignments else float(np.mean(alignments)) >= 0.55),
        "primary_ridges_realized_as_divergent_boundaries": (
            None if not divergent_shares
            else float(np.mean(divergent_shares)) >= 0.50),
        "coastal_elevation_transition_present": (
            None if not getattr(tectonics, "coastal_transition", None)
            else bool(tectonics.coastal_transition.get("applied"))
            and tectonics.coastal_transition.get(
                "intermediate_elevation_share", 0.0) >= 0.50
            and tectonics.coastal_transition.get(
                "shoreline_jump_p90_after_m", float("inf"))
            <= tectonics.coastal_transition.get(
                "shoreline_jump_p90_before_m", -float("inf"))),
    }
    foundation = getattr(tectonics, "foundation", None)
    terrain_import = getattr(tectonics, "terrain_import", None)
    imported_coast_with_generated_relief = bool(
        terrain_import is not None
        and str((terrain_import.get("mapping") or {}).get(
            "relief_basis", "")).startswith("author coastline"))
    if terrain_import is not None and not imported_coast_with_generated_relief:
        checks["ridge_swell_signal_positive"] = None
        checks["trench_low_tail_deepens"] = None
        checks["collision_uplift_signal_positive"] = None
        checks["leading_edge_uplift_signal_positive"] = None
        checks["coastal_elevation_transition_present"] = None
        checks["terrain_relief_derived_from_plate_model"] = False
        model_scope = {
            "kind": "author-supplied heightfield with diagnostic plate overlay",
            "simulates_geological_time": False,
            "simulates_supercontinent_cycle": False,
            "boundary_basis": (
                "generated relative Euler-rotation velocities, retained as an "
                "inspectable diagnostic overlay"),
            "relief_basis": "author-supplied heightfield; see terrain_import.json",
            "causal_warning": (
                "Plate boundaries did not generate the imported mountains, "
                "trenches, coastlines, or continental divisions."),
        }
    elif imported_coast_with_generated_relief:
        checks["terrain_relief_derived_from_plate_model"] = True
        checks["coastline_derived_from_plate_model"] = False
        model_scope = {
            "kind": "author-supplied coastline with generated tectonic relief",
            "simulates_geological_time": False,
            "simulates_supercontinent_cycle": False,
            "boundary_basis": (
                "relative Euler-rotation velocity projected onto generated "
                "plate boundaries"),
            "relief_basis": (
                "generated tectonic relief rescaled inside the author's land "
                "and water masks; see terrain_import.json"),
            "causal_warning": (
                "The imported coastline and continental outline were authored, "
                "not generated by the plate model."),
        }
    elif foundation is not None:
        checks["finite_foundation_fields"] = bool(all(
            np.isfinite(field).all() for field in (
                tectonics.foundation_crust_age_myr,
                tectonics.foundation_crust_thickness_km,
                tectonics.foundation_elevation_m)))
        model_scope = {
            "kind": "selected deep-time era refined as a finished world",
            "simulates_geological_time": True,
            "simulates_supercontinent_cycle": True,
            "selected_age_myr": tectonics.foundation_selected_age_myr,
            "history_phase": foundation.manifest.get("phase"),
            "boundary_basis": (
                "evolved persistent plate Euler motions projected onto each "
                "active, unsutured boundary"),
            "relief_basis": (
                "inherited deep-time crust age, thickness and relief, refined "
                "with high-resolution boundary response profiles"),
        }
    else:
        model_scope = {
            "kind": "single kinematic snapshot",
            "simulates_geological_time": False,
            "simulates_supercontinent_cycle": False,
            "boundary_basis": (
                "Euler-rotation velocities organized around a few primary "
                "spreading systems, then projected onto each plate boundary"),
            "relief_basis": (
                "distance-decayed profiles for collisions, subduction, arcs, "
                "rifts, ridges, transforms, hotspot tracks, and resolved "
                "coastal elevation envelopes"),
        }

    guide_report = getattr(tectonics, "tectonic_guide_report", None)
    if guide_report is not None:
        directed = str(guide_report.get("motion_source") or "").startswith("author motions")
        model_scope["boundary_basis"] = (
            ("Author-supplied plate geometry; " + guide_report["motion_source"]
             + ". Boundary types are classified from those motions. "
             if directed else
             "Author-supplied plate geometry; relative Euler-rotation motion and boundary types are simulated. "
             "The image supplies no speed or direction. ")
            + ("Supplied heights keep their relief priority; the plates are a kinematic overlay."
               if guide_report.get("supplied_height_priority") else
               "Generated tectonic relief follows these contacts inside the confirmed coastline."))

    return {
        "schema_version": 1,
        "model_scope": model_scope,
        "plate_count": len(plates),
        "plate_topology": {
            "four_way_junction_blocks": count_four_way_junctions(
                tectonics.plate_id),
            "four_way_junction_blocks_before_repair": int(
                getattr(tectonics, "plate_junctions_before", 0)),
            "cells_reassigned_to_resolve_junctions": int(
                getattr(tectonics, "plate_junction_cells_reassigned", 0)),
            "sutured_plate_group_count": (
                int(len(np.unique(tectonics.foundation_plate_group_id)))
                if foundation is not None else None),
            "continental_boundary_share": round(
                float((tectonics.is_boundary & continental).sum())
                / max(int(tectonics.is_boundary.sum()), 1), 5),
            "note": (
                "Continents are buoyant crust carried across plates; they are "
                "not themselves plate IDs. Continental plate boundaries become "
                "rifts, collisions, or transforms according to relative motion."),
        },
        "plates": plates,
        "plate_motion": motion_summary,
        "boundaries": boundary_rows,
        "relief_signals": signals,
        "coastal_transition": (
            None if terrain_import is not None
            else getattr(tectonics, "coastal_transition", None)),
        # What the author pinned by hand, if anything. Absent on every world
        # the generator laid out on its own.
        "author_intent": _author_intent(tectonics),
        # Plates the author turned with the editor's Plate motion tool.
        **({"author_motions": tectonics.author_motion_report}
           if getattr(tectonics, "author_motion_report", None) else {}),
        # Where the author marked mountains, and how the finished ground
        # answered (world/mountain_guide.py).
        **({"mountain_guide": _mountain_review(grid, tectonics, elev, land)}
           if getattr(tectonics, "mountain_guide", None) is not None else {}),
        **({"tectonic_guide": guide_report} if guide_report is not None else {}),
        "checks": checks,
    }


def _mountain_review(grid, tectonics, elevation, land) -> Dict[str, Any]:
    from .mountain_guide import review
    guide = tectonics.mountain_guide
    return review(grid, tectonics.mountain_guide_level, elevation, land,
                  own_ranges=guide.own_ranges, sources=guide.sources)


def _author_intent(tectonics) -> Optional[Dict[str, Any]]:
    """The author-supplied tectonic inputs this world was built from.

    Provenance, not configuration: a reader of a finished world should be able
    to tell which of its plates and shields were decided by a person and which
    the solver placed.
    """
    report = getattr(tectonics, "intent_report", None)
    intent = getattr(tectonics, "intent", None)
    if not report or not intent:
        return None
    return {
        **report,
        "name": intent.get("name") or "",
        "notes": intent.get("notes") or "",
        "plates": [
            {"id": row["id"], "name": row["name"],
             "latitude_deg": row["lat"], "longitude_deg": row["lon"],
             "drift_bearing_deg": row.get("drift_bearing_deg"),
             "speed_scale": row.get("speed_scale"),
             **({"speed_cm_yr": row["speed_cm_yr"]}
                if row.get("speed_cm_yr") is not None else {})}
            for row in intent.get("plates") or []
        ],
        "cratons": [
            {"id": row["id"], "name": row["name"],
             "latitude_deg": row["lat"], "longitude_deg": row["lon"],
             "requested_radius_km": row["radius_km"]}
            for row in intent.get("cratons") or []
        ],
    }


def write_tectonic_provenance(out_dir: str, grid, tectonics,
                              elevation: np.ndarray,
                              land: Optional[np.ndarray] = None) -> Dict[str, Any]:
    """Build and atomically save `tectonic_provenance.json`."""
    from .manifest import atomic_write_json
    report = build_tectonic_provenance(grid, tectonics, elevation, land)
    atomic_write_json(os.path.join(out_dir, "tectonic_provenance.json"), report)
    return report
