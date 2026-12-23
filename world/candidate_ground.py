"""Native globe ground for a chosen Create candidate.

Search cards and /api/preview remain approximate. Only the chosen candidate
needs this more expensive pass. The caller supplies the same validated
GenerationSpec as Build, including the resolved variation and Fit admission.
"""

from __future__ import annotations

import hashlib
import tempfile
from types import SimpleNamespace

import numpy as np

from .job_runners import (GenerationSpec, compose_config, effective_grid,
                          materialise_brief_ground)


def ground_frame(point: SimpleNamespace) -> dict:
    """Identify the native cell frame independently of the display resolution."""
    from .build_stamp import GENERATOR_EPOCH

    grid = point.tec.grid
    digest = hashlib.sha256()
    for field, dtype in ((point.land, "u1"), (point.tec.plate_id, "<i4")):
        digest.update(np.ascontiguousarray(field, dtype=dtype))
    return {
        "version": 1, "generator_epoch": GENERATOR_EPOCH,
        "width": grid.w, "height": grid.h, "radius_km": grid.radius_km,
        "seam_shift_cells": point.seam_shift, "shift_turns": point.seam_shift / grid.w,
        "held": point.frame_record["held"], "reason": point.frame_record["reason"],
        "ground_hash": digest.hexdigest(),
    }


def prepare_ground(spec: GenerationSpec, *, preflight=None) -> SimpleNamespace:
    """Return the editable ground with plates. Never write to the job's directory."""
    from .override import apply_ground_edits, get_world_overrides, prepare_terrain
    from .progress import FULL_PIPELINE, Progress, active_check, checkpoint
    from .sphere import Grid

    if (spec.terrain_preparation is None) != (spec.terrain_bytes is None):
        raise ValueError("Incomplete import cannot be previewed as a procedural seed")
    if spec.foundation_path or spec.discover_setup or spec.resolved_config:
        raise ValueError("Expected a new globe candidate")
    # The intent and the brief's guides are read back exactly as in a build.
    # The returned arrays and loaded intent are independent of these files.
    with tempfile.TemporaryDirectory(prefix="cartovox-candidate-") as folder:
        cfg, brief, _, _ = compose_config(spec, folder)
        cfg, _ = effective_grid(spec, cfg)
        if cfg.world_shape != "globe" or cfg.real_earth:
            raise ValueError("Expected a globe")
        if preflight is not None:
            preflight(cfg)
        if spec.terrain_preparation is not None:
            from .job_runners import write_terrain_files
            if spec.terrain_preparation.get("rebuild_snapshot") or spec.terrain_preparation.get("shape_placement"):
                raise ValueError("source")
            write_terrain_files(folder, spec)
        materialise_brief_ground(spec, brief, folder, radius_km=cfg.radius_km)
        ctx = SimpleNamespace(
            cfg=cfg, seed=spec.seed, grid=Grid(cfg.width, cfg.height, cfg.radius_km),
            out_dir=folder, previous_summary={}, terrain_protection=None,
            overrides_data=get_world_overrides(folder),
            prog=Progress(FULL_PIPELINE, cancel_check=active_check()),
            step=lambda *_args, **_kwargs: checkpoint())
        if spec.terrain_preparation is not None:
            from .candidate_import import constraints, original_coasts
            ctx.overrides_data["elevation_nudges"] = original_coasts(ctx)
        point = apply_ground_edits(ctx, prepare_terrain(ctx))
        if point.terrain_import is not None:
            point.held, point.sheet = constraints(ctx, point)
        return point
