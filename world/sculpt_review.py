"""Read-only, revision-bound review of a complete sculpt submission."""
import os
import numpy as np
from .edit_schema import EDIT_BUCKETS, normalise_overrides, enabled_operations
from .override import get_world_overrides, _merge_overrides, unbuilt_story_pins
from .manifest import load_manifest, read_json
from .jobs import REGISTRY
from .sculpt_preview import calculate_delta, _summary, _validated_operations
from .terrain_protection import sculpt_protection_mask, TerrainProtection
from .edit_plan import local_share_text, plan
from .build_history import load as load_build_history
from .generation_quality import tier_for_grid
from .local_regeneration import review_boundary
from .region_briefs import terrain_operations
from .build_stamp import world_generator_notice
from .ui_text import Text


def _revision(world_dir):
    return str((load_manifest(world_dir) or {}).get("active_revision") or "legacy")


#: What an edit's Overwrite adds to it (world/sculpt_stroke.OVERWRITE_TOOLS,
#: world/crisp_coasts.overwrites).
OVERWRITE_KEYS = ("overwrite", "overwrite_group")


def _say_when_overwrite_is_why(world_dir, stored, effective, report):
    """Put an ``overwrite`` blocker first in a whole rebuild's ``report``
    when the same pending edits without Overwrite would rebuild only the
    area round them: Overwrite flattens the ground under a Paint land
    stroke to its target both ways, so a stroke reaching a fraction of a
    percent of the land rebuilt the whole world, and the author, told only
    of rain shadows or glaciers, did not know a tick box was why."""
    from .edit_influence import analyse
    added = {op["id"] for op in effective["elevation_nudges"]} \
        - {op["id"] for op in normalise_overrides(stored)["elevation_nudges"]}
    pending = [op for op in effective["elevation_nudges"]
               if op["id"] in added and op.get("overwrite") is True]
    if not pending:
        return
    plain = {**effective, "elevation_nudges": [
        {k: v for k, v in op.items() if k not in OVERWRITE_KEYS} if op in pending else op
        for op in effective["elevation_nudges"]]}
    if analyse(world_dir, stored, plain).report.get("decision") != "local":
        return
    report["blockers"] = [{"code": "overwrite", "reason": Text(
        "Overwrite replaces the ground under the edit instead of building on it; without it "
        "only the area around the edit would be rebuilt")}, *(report.get("blockers") or [])]


def review_world(world_dir, world_id, overrides, strategy, expected_revision):
    if REGISTRY.running(world_id):
        raise RuntimeError("This world is rebuilding. Wait for it to finish, then review again.")
    revision = _revision(world_dir)
    if not expected_revision:
        raise ValueError("Review requires the active world revision")
    if str(expected_revision) != revision:
        raise RuntimeError("The active revision changed. Reopen the world and review again.")
    if strategy not in {"append", "replace"}:
        raise ValueError("Review strategy must be append or replace")
    if not isinstance(overrides, dict):
        raise ValueError("Review overrides must be an object")
    data_path = os.path.join(world_dir, "world_data.npz")
    source_stat = os.stat(data_path)
    source_snapshot = {
        "relative_path": "world_data.npz",
        "size_bytes": int(source_stat.st_size),
        # Nanosecond timestamps exceed JavaScript's exact integer range. Keep
        # the freshness token byte-for-byte portable in downloaded evidence.
        "modified_ns": str(source_stat.st_mtime_ns),
    }
    incoming = normalise_overrides(overrides)
    if sum(len(incoming[bucket]) for bucket in EDIT_BUCKETS) > 512:
        raise ValueError("Review supports at most 512 submitted operations")
    _validated_operations(incoming["elevation_nudges"])
    stored = get_world_overrides(world_dir)
    effective = (_merge_overrides(stored, incoming) if strategy == "append"
                 else incoming)
    # A story pin saved since the last rebuild is in the saved edits but not
    # in the world yet: this rebuild is the one that adds it.
    unbuilt = set(unbuilt_story_pins(world_dir))
    built = {**stored, "custom_pois": [op for op in stored["custom_pois"]
                                       if op["id"] not in unbuilt]}
    changes = {bucket: [] for bucket in EDIT_BUCKETS}
    changed_records = []
    counts = {"added": 0, "changed": 0, "removed": 0}
    for bucket in EDIT_BUCKETS:
        old = {op["id"]: op for op in built[bucket]}
        new = {op["id"]: op for op in effective[bucket]}
        if len(new) != len(effective[bucket]):
            raise ValueError(Text(
                "Two of your edits are saved under the same name, so the review "
                "cannot tell them apart. Undo the latest edit and review again."))
        for key in sorted(old.keys() | new.keys()):
            if key not in old:
                counts["added"] += 1
                changes[bucket].append(new[key])
                changed_records.append({
                    "bucket": bucket, "change": "added", "after": new[key]})
            elif key not in new:
                counts["removed"] += 1
                changes[bucket].append(old[key])
                changed_records.append({
                    "bucket": bucket, "change": "removed", "before": old[key]})
            elif old[key] != new[key]:
                counts["changed"] += 1
                changes[bucket].append(new[key])
                changed_records.append({
                    "bucket": bucket, "change": "changed",
                    "before": old[key], "after": new[key]})
        # Order affects sculpt history even when every individual record is equal.
        if not changes[bucket] and list(old) != list(new):
            counts["changed"] += len(new)
            changes[bucket].extend(new.values())
            changed_records.extend({
                "bucket": bucket, "change": "reordered",
                "before": old[key], "after": new[key]}
                for key in new)
    previous = stored["elevation_nudges"]
    desired = effective["elevation_nudges"]
    replay = desired[:len(previous)] != previous
    previous_regions = stored["region_briefs"]
    desired_regions = effective["region_briefs"]
    replay = replay or desired_regions[:len(previous_regions)] != previous_regions
    pending = [] if replay else (
        desired[len(previous):]
        + terrain_operations(desired_regions[len(previous_regions):]))
    grid, elevation, delta = calculate_delta(world_dir, pending)
    zeros = np.zeros(elevation.shape, dtype=bool)
    def coverage(operations, scope):
        mask = zeros.copy()
        for op in enabled_operations(operations):
            if op.get("mode") == "protect" and op.get("protection_scope", "sculpt") == scope:
                mask |= sculpt_protection_mask(grid, op)
        return mask
    # Regions that say "keep this coastline" preserve ground as a Preserve
    # brush does, and the rebuild counts them in the same protection.
    def region_kept(briefs):
        return [op for op in terrain_operations(briefs) if op.get("mode") == "protect"]
    kept = coverage(desired + region_kept(desired_regions), "terrain")
    released = coverage(previous + region_kept(previous_regions), "terrain") & ~kept
    sculpt = coverage(desired, "sculpt")
    # Validate the saved preservation snapshot without writing it. In particular,
    # historical snapshots need not use the current archive's protected heights.
    preservation = TerrainProtection.from_world(
        grid, world_dir, desired + region_kept(desired_regions))
    snapshot_differs = preservation is not None and not np.array_equal(
        preservation.values, elevation[preservation.mask])
    replay = replay or snapshot_differs
    def area(mask):
        return {"cells": int(mask.sum()), "area_km2": float(grid.cell_area_km2[mask].sum())}
    # A batch that leaves everything the simulation reads as it was starts at
    # the names, and is priced and described that way.
    from .stage_checkpoint import would_resume, would_resume_terrain
    resumes, resume_reason = would_resume(world_dir, effective)
    # One that changes only the peoples starts at the civilisation phase.
    at_peoples = (not resumes) and would_resume_terrain(world_dir, effective)[0]
    from .stage_points import planned_after
    saved_stage = None if resumes else planned_after(world_dir, effective, at_peoples=at_peoples)
    # A terrain, river or built-ground batch that reaches a small part of the
    # world rebuilds only that part (world/edit_influence.py).
    local_rebuild = None
    influence = None
    if not resumes and not at_peoples and not getattr(grid, "plane", False):
        from .edit_influence import analyse
        try:
            influence = analyse(world_dir, stored, effective)
            local_rebuild = influence.report
            if local_rebuild.get("decision") != "local":
                _say_when_overwrite_is_why(world_dir, stored, effective, local_rebuild)
        except (OSError, KeyError, TypeError, ValueError) as exc:
            local_rebuild = {"decision": "full", "blockers": [{
                "code": "unmeasured",
                "reason": f"measuring it on the saved world failed ({exc}), so the whole world is the safe rebuild"}]}
    local_share = (local_rebuild["share_of_world"]
                   if local_rebuild and local_rebuild.get("decision") == "local" else None)
    # The plates the rebuild draws again, as its bar counts them: a local
    # rebuild keeps those framed away from its area.
    from .build_estimate import plates_to_draw
    summary = read_json(os.path.join(world_dir, "world_summary.json"), {}) or {}
    whole_plates = plates_to_draw(summary)
    plates = (plates_to_draw(summary, influence.masks["ground"])
              if local_share is not None and influence is not None else whole_plates)
    estimate_plan = plan(changes, history=load_build_history(), width=grid.w, height=grid.h,
                         tier=tier_for_grid(grid.w),
                         atlas=os.path.isdir(os.path.join(world_dir, "plates"))
                         or os.path.isfile(os.path.join(world_dir, "16_atlas_world.png")),
                         resumes=resumes, resumes_at_peoples=at_peoples,
                         saved_stage=saved_stage, local_share=local_share, plates=plates, whole_plates=whole_plates,
                         atlas_finish=summary.get("atlas_render"))
    local_regeneration = review_boundary(
        world_dir, world_id, grid, changed_records, estimate_plan, effective,
        active_revision=revision, override_strategy=strategy,
        source_snapshot=source_snapshot,
        measured_delta=None if replay else delta,
        terrain_protection=kept, released_terrain=released,
        sculpt_protection=sculpt, local_rebuild=local_rebuild,
        resume_reason=resume_reason)
    # Which maps the batch updates: the world, and each continent map its
    # change reaches or an edit in it was made on (world/continent_sculpt.py).
    from .continent_sculpt import maps_updated
    updated = maps_updated(world_dir, changed_records, None if replay else np.abs(delta) > 0.5)
    final_stat = os.stat(data_path)
    source_changed = (int(final_stat.st_size) != source_snapshot["size_bytes"]
                      or str(final_stat.st_mtime_ns)
                      != source_snapshot["modified_ns"])
    if REGISTRY.running(world_id) or _revision(world_dir) != revision or source_changed:
        raise RuntimeError(
            "The saved world data or active revision changed during review. "
            "Review again.")
    return {"schema_version": 1, "world_id": world_id, "active_revision": revision,
            "override_strategy": strategy, "changes": counts,
            "terrain": {"measured": not replay, "summary": None if replay else _summary(grid, elevation, delta),
                        "note": ("Applied terrain history or captured preservation requires replay from the generated base. Its elevation changes are not measured in this review."
                                 if replay else "Measured pending sculpt changes on saved terrain; final erosion and dependent world changes are not predicted.")},
            "preserved": area(kept), "released": area(released), "sculpt_only": area(sculpt),
            "maps": updated["maps"], "made_on": updated["made_on"],
            "local_regeneration": local_regeneration,
            "local_rebuild": local_rebuild,
            "plan": estimate_plan,
            "scope": (estimate_plan["restart"]["text"] if estimate_plan["applied_via"] == "resume_stage" else
                      "Apply starts at the names: terrain, climate, water, biomes, settlements, routes and borders are kept from the last rebuild, and names, lore and maps are drawn again."
                      if estimate_plan["applied_via"] == "resume" else
                      f"Apply rebuilds the area around your edit: {local_share_text(local_share)} of the world. Its climate, water and ground are solved again there with the rest of the world held as it is; away from it, settlements, routes, borders, places of power, natural regions, names and lore stay as they were, and the maps are drawn again."
                      if estimate_plan["applied_via"] == "local" else
                      "Apply runs the full world rebuild. Rivers, lakes, climate, biomes, settlements, routes, names, lore and maps can change outside and inside preservation boundaries."),
            # Only a full re-simulation reaches the ground: made by another
            # generator, the same seed gives different continents
            # (world/build_stamp.py). The editor puts this first.
            "generator": (None if resumes or at_peoples or saved_stage or local_share is not None
                          else world_generator_notice(world_dir)),
            "recovery": "The current revision keeps its recorded inputs. A new revision is saved after a successful rebuild; restoring an earlier revision also rebuilds the world."}
