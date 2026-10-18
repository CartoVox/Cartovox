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
from .manifest import (AUTHORITATIVE_FILES, atomic_write_json, ensure_manifest,
                       load_manifest, read_json, update_manifest)


EXTRA_AUTHOR_FILES = (
    # This is author input but predates the revision-file registry.
    "nation_brief.json",
)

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
                            target_tier: str = "full") -> Dict[str, Any]:
    """Describe the finer-simulation rebuild available for ``world_dir``.

    ``target_tier`` names the tier to rebuild at. A Sketch world can become
    Quick without paying for Full, which is the point of having a ladder.
    """
    target_tier = normalise_tier(target_tier)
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
    if kept:
        raise ValueError(
            f"This world keeps the saved heights of {kept} area{'s' if kept != 1 else ''} (kept rivers or "
            "lake basins, Preserve brush areas or regions described as kept). Those heights belong to "
            "this world's grid and a finer simulation cannot carry them, so the upgrade would stop "
            "part-way. Switch those edits off in Edits, upgrade, then keep them again in the finer world.")
    return {
        "source": source,
        "target": target,
        "target_tier": target_tier,
        "adjustments": adjustments,
        "migration": migration,
        "notice": (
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
                               ) -> Tuple[Any, Dict[str, Any]]:
    """Create the isolated project shell consumed by the finer re-simulation."""
    plan = resolution_upgrade_plan(source_dir, target_tier)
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

    os.makedirs(target_dir, exist_ok=False)
    try:
        for filename in (*AUTHORITATIVE_FILES, *EXTRA_AUTHOR_FILES):
            if filename != "world_config.json":
                _copy_author_file(source_dir, target_dir, filename)

        path_updates = {}
        for field in SOURCE_FIELDS:
            path_updates[field] = _copy_configured_source(
                source_dir, target_dir, getattr(cfg, field, ""))

        # A foundation manifest refers to its numeric companion.  Keep the
        # pair local even though only the manifest is named in the config.
        if path_updates.get("geologic_foundation_path"):
            _copy_author_file(
                source_dir, target_dir, "geologic_foundation.npz")

        _stamp_source_grid(target_dir, plan["source"])

        cfg = dataclasses.replace(
            cfg, seed=int(seed), out_dir=target_dir, **path_updates)
        write_world_config(target_dir, cfg)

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
