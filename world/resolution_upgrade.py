"""Turn a saved world into a separate project at a finer simulation tier.

Drawing a larger PNG from saved fields is lossless with respect to the saved
simulation.  Increasing the grid is different: the same seed and author recipe
are evaluated on more cells, so coastlines, rivers, settlements, names, and lore
can move.  The upgrade therefore starts a new project and leaves the chosen
source world untouched -- a Sketch stays a Sketch even after it becomes the
parent of a Quick or Full world.
"""

from __future__ import annotations

import dataclasses
import os
import shutil
from typing import Any, Dict, Tuple

from .config import load_saved_config, write_world_config
from .generation_quality import enforce_studio_quality, normalise_tier
from .sheet_files import is_sheet
from .storage import classify_path
from .manifest import (AUTHORITATIVE_FILES, atomic_write_json, ensure_manifest,
                       load_manifest, read_json, update_manifest)


EXTRA_AUTHOR_FILES = (
    # This is author input but predates the revision-file registry.
    "nation_brief.json",
)

# Author content that belongs to the coarser world: what it read of its own
# grid, states saved of its history, and copies kept for the sync.
LEFT_WITH_SOURCE = frozenset({
    "detail_sections.json", "sculpt_levels.json", "climate_review.json",
    "history_states", "tester_reports", ".sync-preserved",
})

SOURCE_FIELDS = (
    "terrain_heightmap_path",
    "tectonic_intent_path",
    "geologic_foundation_path",
)


def _preserved_terrain(world_dir: str) -> int:
    """How many edits hold saved heights: kept rivers and lake basins,
    Preserve brush areas and described regions that keep their ground.

    Those heights were saved on this world's grid. A finer rebuild cannot
    read them (and a kept lake basin refuses any other grid), so it would
    stop part-way; the plan refuses before it starts instead."""
    from .edit_schema import enabled_operations
    from .region_briefs import terrain_operations
    overrides = read_json(os.path.join(world_dir, "overrides.json"), {}) or {}
    if not isinstance(overrides, dict):
        return 0
    nudges = overrides.get("elevation_nudges")
    operations = enabled_operations(nudges if isinstance(nudges, list) else [])
    briefs = overrides.get("region_briefs")
    operations += terrain_operations(briefs if isinstance(briefs, list) else [])
    return sum(1 for operation in operations
               if operation.get("mode") == "protect" and operation.get("protection_scope") == "terrain")


def resolution_upgrade_plan(world_dir: str,
                            target_tier: str = "full",
                            terrain_mode: str = "recipe") -> Dict[str, Any]:
    """Describe the finer-simulation rebuild available for ``world_dir``.

    ``target_tier`` names the tier to rebuild at. A Sketch world can become
    Quick without paying for Full, which is the point of having a ladder.
    """
    target_tier = normalise_tier(target_tier)
    if not isinstance(terrain_mode, str) or terrain_mode not in {"recipe", "keep_ground"}:
        raise ValueError("Terrain mode must be recipe or keep_ground.")
    saved = read_json(os.path.join(world_dir, "world_config.json"), {}) or {}
    if not isinstance(saved, dict) or not saved:
        raise ValueError(
            "This world has no saved simulation recipe to rebuild from.")
    cfg, migration = load_saved_config(saved)
    finer_cfg, adjustments = enforce_studio_quality(cfg, tier=target_tier)
    source = {
        "width": int(cfg.width),
        "height": int(cfg.height),
        "moisture_iterations": int(cfg.moisture_iterations),
        "current_iterations": int(cfg.current_iterations),
    }
    target = {
        "width": int(finer_cfg.width),
        "height": int(finer_cfg.height),
        "moisture_iterations": int(finer_cfg.moisture_iterations),
        "current_iterations": int(finer_cfg.current_iterations),
    }
    if source == target:
        raise ValueError(
            f"This world already uses the {target_tier} simulation tier.")
    kept = _preserved_terrain(world_dir)
    if kept and terrain_mode == "recipe":
        raise ValueError(
            f"This world keeps the saved heights of {kept} area{'s' if kept != 1 else ''} (kept rivers or "
            "lake basins, Preserve brush areas or regions described as kept). Those heights belong to "
            "this world's grid and a finer simulation cannot carry them, so the upgrade would stop "
            "part-way. Switch those edits off in Edits, upgrade, then keep them again in the finer world.")
    if terrain_mode == "keep_ground":
        from .datum_migration_validation import current_datum_recorded
        current_datum_recorded(saved)
        _validate_keep_ground(world_dir, cfg, finer_cfg)
    return {
        "terrain_mode": terrain_mode,
        "source": source,
        "target": target,
        "target_tier": target_tier,
        "adjustments": adjustments,
        "migration": migration,
        "notice": (
            "Saved ground elevations (rock under ice) are resampled in metres with bilinear interpolation within each coastline side; "
            "the saved categorical coastline uses nearest-neighbour resampling. Existing "
            "terrain edits are baked once. This adds simulation cells, not new measured "
            "terrain or exact subcell geography. Rivers, climate, ice, biomes, settlements, "
            "names and lore rebuild and can change. The source project stays untouched."
            if terrain_mode == "keep_ground" else
            "The same seed and saved author recipe will be evaluated on a "
            "finer simulation grid. Broad geography should remain familiar, "
            "but coastlines, rivers, climate boundaries, settlements, names, "
            "and generated lore can change. Names you gave follow each place "
            "that is still there; one whose place moved too far, and every "
            "renamed capital that is no longer a capital, waits in the name "
            "review for you to place."
        ),
    }


def _copy_author_file(source_dir: str, target_dir: str, filename: str) -> bool:
    source = os.path.join(source_dir, filename)
    if not os.path.isfile(source):
        return False
    shutil.copy2(source, os.path.join(target_dir, filename))
    return True


def _carry_author_folders(source_dir: str, target_dir: str) -> None:
    """Copy what the author wrote and drew that is kept in folders.

    Chapters and Compendium pages, city plans, map documents, drawn region
    maps and pictures: the finer world is the same world, and it used to open
    without a word of the book. The rebuild that follows moves each to the
    place it belongs to, as it does for a world rebuilt in place.
    """
    for folder, _folders, names in os.walk(source_dir):
        for name in names:
            source = os.path.join(folder, name)
            relative = os.path.relpath(source, source_dir).replace(os.sep, "/")
            target = os.path.join(target_dir, relative)
            if (relative.split("/", 1)[0] in LEFT_WITH_SOURCE or os.path.islink(source)
                    or os.path.exists(target) or classify_path(relative) != "authored"):
                continue
            os.makedirs(os.path.dirname(target), exist_ok=True)
            shutil.copy2(source, target)


def _copy_configured_source(source_dir: str, target_dir: str,
                            configured_path: str) -> str:
    """Copy one recipe input beside the derivative and return its local name."""
    configured_path = str(configured_path or "").strip()
    if not configured_path:
        return ""
    source = (configured_path if os.path.isabs(configured_path)
              else os.path.join(source_dir, configured_path))
    source = os.path.realpath(source)
    if not os.path.isfile(source):
        raise FileNotFoundError(
            f"Saved simulation input is missing: {os.path.basename(configured_path)}")
    filename = os.path.basename(source)
    shutil.copy2(source, os.path.join(target_dir, filename))
    return filename


def _carry_foundation_guides(source_dir: str, target_dir: str,
                             configured_path: str, local_name: str) -> None:
    """Copy the guides kept beside an imported foundation with it.

    A build reads them from beside the file the config names: the plates the
    import confirmed, the map's painted classes and the mountain guide. The
    finer rebuild must read the same ones, or it rebuilds the world without
    the author's plates, ranges and mountains.
    """
    from .map_intent import sidecar_path as class_sidecar
    from .mountain_guide import carry_sidecar
    from .tectonic_guide import sidecar_path as plate_sidecar
    source = configured_path if os.path.isabs(configured_path) else os.path.join(
        source_dir, configured_path)
    source = os.path.realpath(source)
    target = os.path.join(target_dir, local_name)
    for companion in (plate_sidecar, class_sidecar):
        if os.path.isfile(companion(source)):
            shutil.copy2(companion(source), companion(target))
    carry_sidecar(source, target)


def _stamp_source_grid(target_dir: str, source: Dict[str, Any]) -> None:
    """Say on the copied records which grid they were counted on.

    The saved seam shift is a count of grid columns and the saved places
    were placed on the source's cells. The finer rebuild reads both: the
    shift is rescaled to the same longitude (world/frame.py) and places are
    matched within the coarser grid's reach (world/name_continuity.py). A
    world saved before either record carried its grid gets it here, from the
    plan that measured the source.
    """
    summary_path = os.path.join(target_dir, "world_summary.json")
    summary = read_json(summary_path, None)
    frame = summary.get("frame") if isinstance(summary, dict) else None
    if isinstance(frame, dict) and not frame.get("grid_width"):
        frame["grid_width"] = int(source["width"])
        atomic_write_json(summary_path, summary)
    sites_path = os.path.join(target_dir, "name_sites.json")
    sites = read_json(sites_path, None)
    if isinstance(sites, dict) and not sites.get("grid_rows"):
        sites["grid_rows"] = int(source["height"])
        atomic_write_json(sites_path, sites)


def prepare_resolution_upgrade(source_dir: str, target_dir: str,
                               target_world_id: str,
                               target_tier: str = "full",
                               terrain_mode: str = "recipe",
                               ) -> Tuple[Any, Dict[str, Any]]:
    """Create the isolated project shell consumed by the finer re-simulation."""
    plan = resolution_upgrade_plan(source_dir, target_tier, terrain_mode)
    saved = read_json(os.path.join(source_dir, "world_config.json"), {}) or {}
    cfg, _migration = load_saved_config(saved)
    cfg, _adjustments = enforce_studio_quality(
        cfg, tier=plan["target_tier"])
    source_manifest = load_manifest(source_dir) or {}
    seed = source_manifest.get("seed", saved.get("seed"))
    if seed is None:
        raise ValueError(
            "This world does not record the seed needed for a full rebuild.")
    preset = str(source_manifest.get("preset") or "balanced")
    source_name = str(source_manifest.get("name") or f"World {seed}")
    target_name = f"{source_name} - {plan['target_tier'].capitalize()} simulation"

    terrain_snapshot = None
    if terrain_mode == "keep_ground":
        from .terrain_snapshot import capture
        terrain_snapshot = capture(source_dir)
    os.makedirs(target_dir, exist_ok=False)
    try:
        for filename in (*AUTHORITATIVE_FILES, *EXTRA_AUTHOR_FILES):
            if filename != "world_config.json":
                _copy_author_file(source_dir, target_dir, filename)

        _carry_author_folders(source_dir, target_dir)

        path_updates = {}
        for field in SOURCE_FIELDS:
            path_updates[field] = ("" if terrain_snapshot is not None else _copy_configured_source(
                source_dir, target_dir, getattr(cfg, field, "")))

        if path_updates.get("terrain_heightmap_path"):
            _carry_foundation_guides(source_dir, target_dir, cfg.terrain_heightmap_path,
                                     path_updates["terrain_heightmap_path"])

        # A foundation manifest refers to its numeric companion.  Keep the
        # pair local even though only the manifest is named in the config.
        if path_updates.get("geologic_foundation_path"):
            _copy_author_file(
                source_dir, target_dir, "geologic_foundation.npz")

        _stamp_source_grid(target_dir, plan["source"])

        cfg = dataclasses.replace(
            cfg, seed=int(seed), out_dir=target_dir,
            # Flattening was already applied to the saved ground; applying it
            # to this imported snapshot would level it a second time.
            land_relief="generated" if terrain_snapshot is not None else cfg.land_relief,
            **path_updates)
        write_world_config(target_dir, cfg)
        if terrain_snapshot is not None:
            from .terrain_snapshot import install
            install(target_dir, terrain_snapshot)
            cfg, _migration = load_saved_config(read_json(
                os.path.join(target_dir, "world_config.json"), {}))
            _carry_terrain_protection(target_dir, cfg)

        # An existing illustrated atlas should be rebuilt against the finer
        # simulation.  The re-simulator uses directory presence as that intent.
        source_plates = os.path.join(source_dir, "plates")
        if (os.path.isdir(source_plates)
                and any(is_sheet(name) for name in os.listdir(source_plates))):
            os.makedirs(os.path.join(target_dir, "plates"), exist_ok=True)

        ensure_manifest(
            target_dir, world_id=target_world_id, seed=int(seed), preset=preset,
            name=target_name, resolved_config=cfg, project_status="generating")
        update_manifest(target_dir, {
            "name": target_name,
            # Finer detail is no longer Low memory: do not reapply its Quick
            # bounds or its one-season-at-a-time limit.
            "memory_profile": 'standard',
            "tags": list(source_manifest.get("tags") or []),
            "notes": source_manifest.get("notes") or "",
            # The same world: its name is drawn from the same recipe.
            **({"creation_name_key": source_manifest["creation_name_key"]}
               if source_manifest.get("creation_name_key") else {}),
        })
        atomic_write_json(os.path.join(target_dir, "resolution_upgrade.json"), {
            "source_world_id": os.path.basename(os.path.abspath(source_dir)),
            "target_world_id": target_world_id,
            **plan,
        })
    except Exception:
        # The caller owns failed-project cleanup after the directory exists.
        raise

    return cfg, {**plan, "seed": int(seed), "preset": preset,
                 "target_name": target_name}



def _carry_terrain_protection(target_dir: str, cfg) -> None:
    """Rebind kept areas to the resampled snapshot, never to old-grid samples.

    Geographic brushes and polygons already scale by coordinates. Feature
    footprints carry their coverage onto the new grid, including kept lake
    basins whose safety check requires explicit current-grid provenance.
    """
    from .terrain_import import import_heightfield
    from .terrain_protection import TerrainProtection
    from .region_briefs import terrain_operations
    from .sphere import Grid
    edits_path = os.path.join(target_dir, "overrides.json")
    edits = read_json(edits_path, {}) or {}
    shape = (int(cfg.height), int(cfg.width))
    edits = _resample_protection_edits(edits, shape, cfg.radius_km)
    atomic_write_json(edits_path, edits)
    old = os.path.join(target_dir, "terrain_preservation.npz")
    if os.path.exists(old):
        os.unlink(old)
    operations = list(edits.get("elevation_nudges", [])) + terrain_operations(edits.get("region_briefs", []))
    grid = Grid(cfg.width, cfg.height, cfg.radius_km)
    terrain = import_heightfield(cfg, grid)
    protection = TerrainProtection.from_elevation(grid, terrain.elevation, operations)
    if protection is not None:
        protection.save(target_dir, grid)



def _resample_protection_edits(edits, shape, radius_km):
    from copy import deepcopy
    from .terrain_footprint import decode_mask, encode_mask
    edits = deepcopy(edits)
    for operation in edits.get("elevation_nudges", []):
        if operation.get("mode") == "protect" and operation.get("footprint") is not None:
            operation["footprint"] = encode_mask(decode_mask(operation["footprint"], shape))
            operation["source_radius_km"] = radius_km
    return edits


def _validate_keep_ground(world_dir, cfg, finer_cfg):
    import numpy as np
    from .edit_schema import enabled_operations
    from .override import get_world_overrides
    from .region_briefs import terrain_operations
    from .sphere import Grid
    from .terrain_protection import TerrainProtection, sculpt_protection_mask
    from .terrain_snapshot import saved_plates, bake_edits
    with np.load(os.path.join(world_dir, "world_data.npz"), allow_pickle=False) as saved:
        if not {"elevation", "land"}.issubset(saved.files):
            raise ValueError("Keep current ground requires saved elevations and a categorical coastline.")
        elevation, land = saved["elevation"], saved["land"]
        if (elevation.shape != (cfg.height, cfg.width) or land.shape != elevation.shape
                or not np.isfinite(elevation).all() or not np.isin(land, (0, 1)).all()):
            raise ValueError("Keep current ground requires finite saved elevations and a categorical coastline on the saved recipe grid.")
        if "plate_id" in saved.files:
            saved_plates(saved["plate_id"])
            if saved["plate_id"].shape != elevation.shape:
                raise ValueError("Saved plate regions must match the saved terrain grid.")
    edits = get_world_overrides(world_dir)
    operations = list(edits.get("elevation_nudges", [])) + terrain_operations(edits.get("region_briefs", []))
    # Refuse corrupt or mismatched original preservation records before making
    # a target directory. Do not quietly substitute today's heights for them.
    TerrainProtection.from_world(Grid(cfg.width, cfg.height, cfg.radius_km), world_dir, operations)
    target_edits = _resample_protection_edits(bake_edits(edits),
                                            (finer_cfg.height, finer_cfg.width), cfg.radius_km)
    operations = list(target_edits.get("elevation_nudges", [])) + terrain_operations(target_edits.get("region_briefs", []))
    grid = Grid(finer_cfg.width, finer_cfg.height, finer_cfg.radius_km)
    from .terrain_import import _confirmed_coast, _resize_float
    from .surface_water_boundary import surface_heads
    coast, heights, _moved = _confirmed_coast(land.astype(bool), elevation, elevation,
        _resize_float(elevation, grid.w, grid.h), grid)
    # A preserved coastline cannot silently flood or acquire an above-water
    # ocean floor. Report unsupported saved/resampled terrain before a job
    # creates a derivative, rather than clamping away its requested heights.
    surface_heads(grid, heights, coast)
    for operation in enabled_operations(operations):
        if operation.get("mode") == "protect":
            sculpt_protection_mask(grid, operation)
