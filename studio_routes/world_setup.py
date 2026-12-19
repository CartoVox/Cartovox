"""Read, review and apply Create choices on the saved world's own rebuild path."""
from __future__ import annotations

from world.build_process import BuildTask

import math
import os
from dataclasses import fields
from typing import Any, Mapping

from world.config import OPTIONAL_RING_DEFAULTS, load_saved_config
from world.manifest import load_manifest, read_json
from world.ui_text import Text, error_body

from .parsers import JsonResponse

# The settings used to lay out the planar grid and to raise its relief.
PLANAR_TERRAIN = frozenset("""
flat_outline flat_edge flat_width_km flat_height_km target_land_fraction craton_warp
max_orogeny_m trench_depth_m ring_landform ring_sectors ring_pattern_strength
ring_globe ring_globe_mode ring_path_offsets ring_globe_phase_deg ring_globe_land_mode ring_node_deg
ring_inclination_deg ring_rim_height_m ring_rim_sea_percent ring_air_holder
ring_spill_mountains ring_edge_treatment ring_wall_wear ring_field_inset_km torus_major_km torus_minor_km
torus_tube_scale torus_spin_hours torus_density_gcc torus_landform torus_pattern_strength
""".split())


def _same(left, right):
    if type(left) in (float, int) and type(right) in (float, int):
        return math.isclose(left, right, rel_tol=1e-12, abs_tol=1e-12)
    return left == right


def _source(world_dir, manifest, seed, saved):
    from world import flat_library, region_worlds
    from world.brief import normalize_brief
    from world.world_recipe import build_recipe
    if flat_library.is_flat_world(world_dir):
        card = flat_library.record(world_dir)
        if card.get("outline") == "mask":
            from world.flat_workshop import SHEET_FIELDS
            return {"kind": "flat", "seed": seed, "settings": {
                key: saved[key] for key in SHEET_FIELDS if key in saved}}
        if not card.get("workshop"):
            raise ValueError(Text("This world has no saved configuration to rebuild from"))
        kind = {"ring": "ringworld", "torus": "torus"}.get(card.get("edge"), "flat")
        return dict(card["workshop"], kind=kind)
    region = manifest.get(region_worlds.MANIFEST_KEY) or {}
    if region.get("disc"):
        return {"kind": "disc", "seed": seed, "record": region}
    recipe = build_recipe(world_dir, embed_terrain=False)
    return {"kind": "planet", "seed": recipe["seed"], "preset": recipe["preset"],
            "planet_profile": recipe["planet_profile"], "overrides": recipe["overrides"],
            "brief": normalize_brief(recipe["brief"] or {"topology": {"archetype": recipe["preset"]}})}


def _advanced_groups(cfg):
    from world.config import config_schema
    from world.setting_help import option_label, unit_for
    groups = config_schema(cfg)
    for group in groups:
        for field in group["fields"]:
            unit = unit_for(field["name"], getattr(cfg, field["name"]))
            field["label"] = option_label(field["name"], unit)
            field["unit"] = unit["label"] if unit["id"] not in {"boolean", "choice", "text", "dimensionless"} else ""
    return groups


def _advanced_edits(cfg, requested):
    from world.config import _coerce_config_value, clamp_field, config_schema
    if not isinstance(requested, dict):
        raise ValueError(Text("A world recipe must be a JSON object."))
    allowed = {f["name"]: f for group in config_schema(cfg) for f in group["fields"]}
    edits = {}
    for name, raw in requested.items():
        field = allowed.get(name)
        if field is None:
            raise ValueError(Text("A world recipe must be a JSON object."))
        value = _coerce_config_value(name, raw, getattr(cfg, name))
        value, clipped = clamp_field(name, value)
        if clipped or (field["choices"] and value not in {c["value"] for c in field["choices"]}):
            raise ValueError(Text("A world recipe must be a JSON object."))
        if not _same(getattr(cfg, name), value):
            edits[name] = value
    return edits


def _disc_composition(record):
    from world import disc_worlds as dw, region_worlds as rw
    from world.composition import compose
    brief = rw.host_brief(record.get("brief"), record.get("choices"))
    profile = rw.clean_planet(record.get("choices"))
    advanced = {**(record.get("orbit") or {}), **dw.host_overrides(record["disc"])}
    return compose(brief, profile, advanced)


def _plan(source, body, saved):
    """Change only settings the edited choices moved. Keep unrelated saved edits."""
    from world import disc_worlds as dw, region_worlds as rw
    from world.composition import compose
    from world.planet_classes import planet_profile
    from .flat_worlds import generate_body
    cfg, _ = load_saved_config(saved)
    kind = source["kind"]
    metadata = {}
    advanced = {}
    if kind == "planet":
        brief = body["brief"]
        if not isinstance(brief, dict):
            raise ValueError(Text("A world recipe must be a JSON object."))
        profile = body.get("planet_profile") or "earthlike"
        planet_profile(profile)
        before = compose(source["brief"], source["planet_profile"], source["overrides"])
        advanced = _advanced_edits(cfg, body["advanced"]) if body.get("advanced") else {}
        overrides = {**source["overrides"], **advanced}
        after = compose(brief, profile, overrides)
        if advanced or before["brief"] != after["brief"] or before["planet_profile"] != after["planet_profile"]:
            metadata = {"brief": after["brief"], "planet_profile": after["planet_profile"],
                        "preset": after["archetype"], "advanced": overrides}
    elif kind == "disc":
        old = source["record"]
        disc = dw.clean_disc(body)
        record = rw.host_record(dw.region_size(disc), body.get("level", old["level"]),
                                body.get("brief"), None, body.get("choices"), body.get("orbit"), disc)
        before, after = _disc_composition(old), _disc_composition(record)
        if any(old.get(key) != record.get(key) for key in ("disc", "level", "brief", "choices", "orbit")):
            metadata = {"region": record, "brief": after["brief"]}
    else:
        if not isinstance(body.get("settings"), dict):
            raise ValueError(Text("A world recipe must be a JSON object."))
        requested = generate_body(dict(body, kind=kind))["overrides"]
        # Compare both sides through the Create normaliser, which derives
        # fields (e.g. a torus year) and omits neutral rim treatments.
        original = generate_body({"kind": kind, "settings": body["initial_settings"]})["overrides"]
        if kind == "flat" and cfg.flat_outline == "mask":
            # Create accepts new rectangles and ellipses. A saved mask can
            # also keep its own outline without accepting a new file path.
            original["flat_outline"] = "mask"
            if body["settings"].get("flat_outline") == "mask":
                requested["flat_outline"] = "mask"
        if kind == "ringworld":
            requested = {**OPTIONAL_RING_DEFAULTS, **requested}
            original = {**OPTIONAL_RING_DEFAULTS, **original}
        changes = {key: value for key, value in requested.items() if not _same(original.get(key), value)
                   and not _same(getattr(cfg, key), value)}
        return changes, metadata

    changes = {}
    for field in fields(cfg):
        key = field.name
        previous, wanted = getattr(before["config"], key), getattr(after["config"], key)
        if key in {"seed", "out_dir", "width", "height"}:
            continue
        choice_changed = key in advanced or not _same(previous, wanted)
        if choice_changed and not _same(getattr(cfg, key), wanted):
            changes[key] = wanted
    return changes, metadata


def _terrain(world_dir, kind, changes, saved=None):
    if not changes:
        return "keep"
    if kind in {"flat", "ringworld", "torus"}:
        ground = set(PLANAR_TERRAIN.intersection(changes))
        if "ring_globe_land_mode" in ground and saved:
            # Inheriting the source biomes can leave the same sampled coasts.
            if changes["ring_globe_land_mode"].removesuffix("_biomes") == saved.get("ring_globe_land_mode", "exact").removesuffix("_biomes"):
                ground.remove("ring_globe_land_mode")
        if ground and ground <= {"ring_air_holder", "ring_wall_wear", "ring_rim_height_m",
                                 "ring_spill_mountains", "ring_edge_treatment", "ring_rim_sea_percent",
                                 "ring_field_inset_km"}:
            return "rim"
        return "regenerate" if ground else "keep"
    from world.override import get_world_overrides
    from world.stage_checkpoint import would_resume_climate, would_resume_terrain
    keeps = (would_resume_terrain(world_dir, get_world_overrides(world_dir), changes)[0]
             or would_resume_climate(world_dir, changes)[0])
    return "keep" if keeps else "regenerate"


def _plan_ring_system_edits(ring_sys, active_ring, raw_edits):
    """Validate and diff ring-system edits (shared_story, clock, active ring plane)."""
    from world.ring_system import PLANE_NODE_LIMITS, PLANE_TILT_LIMITS
    if not isinstance(raw_edits, dict):
        return None
    next_sys = dict(ring_sys)
    rings = [dict(r) for r in (ring_sys.get("rings") or ())]
    next_sys["rings"] = rings
    clock = dict(ring_sys.get("clock") or {})
    shared_changed = False
    clock_changed = False
    plane_changed = False
    next_shared = bool(ring_sys.get("shared_story", False))

    if "shared_story" in raw_edits:
        val = raw_edits["shared_story"]
        if not isinstance(val, bool):
            raise ValueError(Text("A ring system setting is outside its allowed range."))
        next_shared = val
        shared_changed = next_shared != bool(ring_sys.get("shared_story", False))
        next_sys["shared_story"] = next_shared

    raw_clock = raw_edits.get("clock")
    if isinstance(raw_clock, dict):
        if "syzygy_days" in raw_clock:
            val = raw_clock["syzygy_days"]
            if isinstance(val, bool) or not isinstance(val, (int, float)) or not math.isfinite(val) or not 1.0 <= float(val) <= 100000.0:
                raise ValueError(Text("A ring system setting is outside its allowed range."))
            if not _same(float(clock.get("syzygy_days", 360.0)), float(val)):
                clock["syzygy_days"] = float(val)
                clock_changed = True
        for key in ("precession_enabled", "eclipses_enabled"):
            if key in raw_clock:
                val = raw_clock[key]
                if not isinstance(val, bool):
                    raise ValueError(Text("A ring system setting is outside its allowed range."))
                default_val = True if key == "eclipses_enabled" else False
                if bool(clock.get(key, default_val)) != val:
                    clock[key] = val
                    clock_changed = True
        next_sys["clock"] = clock

    raw_plane = raw_edits.get("plane")
    if isinstance(raw_plane, dict):
        for row in rings:
            if row["id"] != active_ring["id"]:
                continue
            plane = dict(row.get("plane") or {})
            if "tilt_deg" in raw_plane:
                val = raw_plane["tilt_deg"]
                if isinstance(val, bool) or not isinstance(val, (int, float)) or not math.isfinite(val) or not PLANE_TILT_LIMITS[0] <= float(val) <= PLANE_TILT_LIMITS[1]:
                    raise ValueError(Text("A ring system setting is outside its allowed range."))
                if not _same(float(plane.get("tilt_deg", 0.0)), float(val)):
                    plane["tilt_deg"] = float(val)
                    plane_changed = True
            if "node_deg" in raw_plane:
                val = raw_plane["node_deg"]
                if isinstance(val, bool) or not isinstance(val, (int, float)) or not math.isfinite(val) or not PLANE_NODE_LIMITS[0] <= float(val) <= PLANE_NODE_LIMITS[1]:
                    raise ValueError(Text("A ring system setting is outside its allowed range."))
                if not _same(float(plane.get("node_deg", 0.0)), float(val)):
                    plane["node_deg"] = float(val)
                    plane_changed = True
            row["plane"] = plane
            break

    return {
        "system": next_sys,
        "shared_story_changed": shared_changed,
        "next_shared_story": next_shared,
        "clock_changed": clock_changed,
        "plane_changed": plane_changed,
    }


def apply_setup(world_id: str, world_dir: str, body: Mapping[str, Any], context: Any) -> Any:
    from world.generation_preflight import saved_world_estimate_bytes
    from world.job_costs import machine_room, ring_system_rebuild_cost
    from world.jobs import JobLaunch
    from world.manager import saved_world_seed
    from world.ring_system import (
        is_ring_system, load_system, public_record, resolve_ring,
        ring_dir as resolve_ring_dir,
    )
    from .job_costs import precheck
    from .jobs import NO_SEED_ERROR, _held_world_refusal, _launch, _project_conflict

    manifest = load_manifest(world_dir) or {}
    ring_sys = load_system(world_dir) if is_ring_system(world_dir) else None
    active_ring = resolve_ring(ring_sys) if ring_sys is not None else None
    sheet_dir = resolve_ring_dir(world_dir, active_ring["id"]) if active_ring is not None else world_dir
    saved = read_json(os.path.join(sheet_dir, "world_config.json"), {})
    seed = active_ring["seed"] if active_ring is not None else saved_world_seed(world_dir)
    if seed is None or not saved:
        return JsonResponse(dict(NO_SEED_ERROR), 409)
    held = _held_world_refusal(world_dir)
    if held is not None:
        return held
    revision = manifest.get("active_revision") or "legacy"
    try:
        source = _source(sheet_dir, manifest, seed, saved)
        if body.get("read") is True:
            if source["kind"] == "planet":
                from world.presets import PRESETS
                from world.planet_classes import GEOGRAPHY_PRESETS, PLANET_PROFILES
                presets = dict.fromkeys((*GEOGRAPHY_PRESETS, source["preset"], source["brief"]["topology"]["archetype"]))
                source.pop("overrides", None)
                source.update(advanced=_advanced_groups(load_saved_config(saved)[0]),
                              planets=[{"id": p["profile_id"], "name": p["name"]} for p in PLANET_PROFILES], presets=[
                    {"id": key, "name": PRESETS[key]["name"]} for key in presets if key in PRESETS])
            display_name = (f"{manifest.get('name') or world_id} · {active_ring['name']}"
                            if active_ring is not None else (manifest.get("name") or world_id))
            out = dict(source, revision=revision, name=display_name)
            if ring_sys is not None:
                out["ring_system"] = public_record(world_dir, ring_sys, ring_id=active_ring["id"])
            return JsonResponse(out)
        if body.get("revision") != revision or body.get("kind") != source["kind"]:
            return JsonResponse(error_body(Text("This world changed after the edit list was loaded. Reload it before applying changes.")), 409)
        changes, setup = _plan(source, body, saved)
        sys_plan = (_plan_ring_system_edits(ring_sys, active_ring, body.get("ring_system_edits"))
                    if ring_sys is not None and body.get("ring_system_edits") is not None else None)
    except (ValueError, KeyError, TypeError) as exc:
        return JsonResponse(error_body(exc), 400)

    sys_changed = bool(sys_plan and (sys_plan["shared_story_changed"] or sys_plan["clock_changed"] or sys_plan["plane_changed"]))
    changed = bool(changes or setup or sys_changed)
    rings_to_rebuild: list[str] = []
    forecast = None
    if ring_sys is not None:
        if sys_plan and sys_plan["clock_changed"]:
            rings_to_rebuild = [str(r["id"]) for r in ring_sys["rings"]]
        elif sys_plan and sys_plan["plane_changed"]:
            active_r = float(active_ring.get("radius_km") or 0.0)
            rings_to_rebuild = [
                str(r["id"]) for r in ring_sys["rings"]
                if r["id"] == active_ring["id"] or float(r.get("radius_km") or 0.0) > active_r + 1e-3
            ]
        elif changes:
            rings_to_rebuild = [str(active_ring["id"])]
        story_pass = bool(
            (sys_plan and (sys_plan["shared_story_changed"] or sys_plan["next_shared_story"]))
            or (ring_sys.get("shared_story") and rings_to_rebuild)
        )
        if changed:
            from world.ring_system import system_members
            forecast = ring_system_rebuild_cost(
                system_members(ring_sys), rebuild_ids=rings_to_rebuild, story_pass=story_pass, room=machine_room(),
            )
    if body.get("preview") is True or not changed:
        resp = {"changed": changed, "terrain": _terrain(sheet_dir, source["kind"], changes, saved)}
        if forecast is not None:
            resp["cost"] = forecast
            resp["rings_to_rebuild"] = rings_to_rebuild
        if sys_plan is not None:
            resp["shared_story_changed"] = sys_plan["shared_story_changed"]
            resp["next_shared_story"] = sys_plan["next_shared_story"]
        return JsonResponse(resp)

    if forecast is not None:
        checked = precheck(body, forecast)
        if checked is not None:
            return checked

    label = Text("Edit world setup")
    preset = manifest.get("preset") or "balanced"

    run = BuildTask(_apply, world_id, world_dir, revision, ring_sys, active_ring, sheet_dir,
                    sys_changed, sys_plan, rings_to_rebuild, changes, setup, source["kind"],
                    seed, preset, saved, label)
    mem_bytes = int(forecast["peak_bytes"]) if forecast is not None else saved_world_estimate_bytes(sheet_dir)
    return _launch(context, JobLaunch(world_id=world_id, seed=seed, preset=preset,
        first_line=f"Rebuilding {world_id}", first_step=label, runner=run, kind="edit",
        cancellable=False, exclusive=True, world_dir=world_dir, memory_estimate_bytes=mem_bytes, world_conflict=_project_conflict(world_id)))


def _apply(handle, world_id, world_dir, revision, ring_sys, active_ring, sheet_dir,
           sys_changed, sys_plan, rings_to_rebuild, changes, setup, kind, seed, preset, saved, label):
    from world.ring_system import resolve_ring, ring_dir as resolve_ring_dir, save_system, sync_primary_root
    from world.world_update_job_runners import ErosionAcceptSpec, run_erosion_accept
    from .flat_world_edits import rebuild_flat_settings
    if ((load_manifest(world_dir) or {}).get("active_revision") or "legacy") != revision:
        handle.fail(ValueError(Text("This world changed after the edit list was loaded. Reload it before applying changes.")))
    elif ring_sys is not None and sys_changed:
        import dataclasses
        import time
        from world.flat_world import build as build_flat
        from world.manager import rebuild_index
        from world.manifest import atomic_write_json, record_revision, update_manifest
        from world.ring_system_story import unweave_shared_story, weave_shared_story
        from world.ui_text import Figure
        started = time.time()
        updated_sys = sys_plan["system"]
        # Persist active ring setting updates into ring_system.json too.
        if changes:
            for row in updated_sys["rings"]:
                if row["id"] == active_ring["id"]:
                    row["settings"] = {**dict(row.get("settings") or {}), **changes}
                    break
        save_system(world_dir, updated_sys)
        total_steps = max(1, len(rings_to_rebuild) + (1 if (sys_plan["next_shared_story"] or sys_plan["shared_story_changed"]) else 0))
        done = 0
        last_cfg = None
        try:
            for rid in rings_to_rebuild:
                r_dir = resolve_ring_dir(world_dir, rid)
                r_saved = read_json(os.path.join(r_dir, "world_config.json"), {}) or {}
                if rid == active_ring["id"] and changes:
                    r_saved = {**r_saved, **changes}
                cfg_r, _ = load_saved_config(r_saved)
                cfg_r = dataclasses.replace(cfg_r, out_dir=r_dir)
                handle.progress(done / total_steps, label)
                build_flat(cfg_r, log_callback=handle.log)
                from world.ring_system import _stamp_ring_name_in_summary
                r_entry = resolve_ring(updated_sys, rid)
                _stamp_ring_name_in_summary(r_dir, str(r_entry["name"]))
                last_cfg = cfg_r
                done += 1
            if sys_plan["next_shared_story"]:
                handle.progress(done / total_steps, Text("Weaving shared story across rings…"))
                weave_shared_story(world_dir, updated_sys, log_callback=handle.log)
            elif sys_plan["shared_story_changed"]:
                handle.progress(done / total_steps, Text("Restoring independent ring histories…"))
                unweave_shared_story(world_dir, updated_sys, log_callback=handle.log)
            sync_primary_root(world_dir, updated_sys)
            if last_cfg is None:
                last_cfg, _ = load_saved_config(read_json(os.path.join(sheet_dir, "world_config.json"), {}) or {})
            record_revision(
                world_dir, kind="edit", label=str(label), resolved_config=last_cfg,
                extra={"ring_system_edits": {
                    "shared_story": updated_sys["shared_story"],
                    "clock": updated_sys["clock"],
                    "rings_rebuilt": rings_to_rebuild,
                }},
            )
            update_manifest(world_dir, {"project_status": "completed"})
            rebuild_index()
        except Exception as exc:
            handle.fail(exc, Text("Failed: {error}", error=str(exc)))
            return
        handle.complete(Text("Finished in {seconds}s", seconds=Figure(time.time() - started, ".1f")),
                        outputs={"rings_rebuilt": rings_to_rebuild, "shared_story": updated_sys["shared_story"]})
    elif kind in {"flat", "torus", "ringworld"}:
        rebuild_flat_settings(handle, world_dir, kind="edit", label=label, settings=changes, sheet_dir=sheet_dir)
    else:
        target_dir = sheet_dir if ring_sys is not None else world_dir
        run_erosion_accept(handle, ErosionAcceptSpec(
            world_id, target_dir, seed, preset, label, changes, {**saved, **changes},
            revision_kind="edit", subject="world_setup", setup=setup))
        if ring_sys is not None and ring_sys.get("shared_story"):
            from world.ring_system_story import weave_shared_story
            weave_shared_story(world_dir, ring_sys, log_callback=handle.log)
