"""New-world generation job specification and runner."""

from __future__ import annotations

from collections.abc import Callable, Mapping
import dataclasses
from dataclasses import dataclass
import os
import time
from typing import TYPE_CHECKING, Any

from .jobs import GenerationCancelled, JobHandle
from .manifest import atomic_write_json, record_revision, save_world_brief, update_manifest
from world.job_runner_common import _discard_live_fields, _pct
from .windows_safe import atomic_write_bytes, replace_file
from .ui_text import Figure, Text

if TYPE_CHECKING:
    from .config import PlanetConfig


# ---------------------------------------------------------------------------
# Generation
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class GenerationSpec:
    world_id: str
    out_dir: str
    seed: int
    preset: str
    atlas: bool
    atlas_options: Mapping[str, Any]
    tier: str
    world_name: str
    user_overrides: Mapping[str, Any]
    world_brief: Mapping[str, Any] | None
    foundation_history_id: str
    foundation_path: str
    terrain_bytes: bytes | None
    terrain_filename: str
    terrain_source_bytes: bytes | None
    terrain_source_filename: str
    terrain_preparation: Mapping[str, Any] | None
    nation_brief: Mapping[str, Any] | None
    tectonic_intent: Mapping[str, Any] | None
    #: Where this build came from when it is a reseed of a saved world.
    lineage: Mapping[str, Any] | None = None
    resolved_config: Mapping[str, Any] | None = None
    #: Extra manifest keys written with the project's first manifest. The
    #: example world marks itself this way, so the marker exists before the
    #: build finishes and a second one can never be offered mid-run.
    manifest_extras: Mapping[str, Any] | None = None
    memory_profile: str = 'standard'
    #: The planet type, composed under the brief (world/composition.py);
    #: ``user_overrides`` are the Advanced changes alone.
    planet_profile: str | None = None
    discover_setup: Mapping[str, Any] | None = None
    #: Create's ruined or recovering home. Absent on an ordinary build, so
    #: the saved arrays stay the ones the climate grew.
    home_fate: str | None = None
    home_fate_language: str | None = None
    #: A fit-to-my-memory build replaces the tier's grid with the one the
    #: author's memory budget selected, after the tier's solver budgets are
    #: applied. The tier still names the resolution family it was built in.
    fit_grid: tuple[int, int] | None = None
    restore_faces: bool = False
    workshop_shapes: Mapping[str, Any] | None = None
    candidate_shape: Mapping[str, Any] | None = None
    candidate_setup: Mapping[str, Any] | None = None
    # Two parts of one live generation, never read from request paths.
    refine_to: str | None = None
    refinement_root: str | None = None
    recipe_point: Any = None


def kept_era_ice_age(cfg: PlanetConfig, foundation_path: str,
                     user_overrides: Mapping[str, Any]
                     ) -> tuple[PlanetConfig, dict[str, Any]]:
    """A world kept in an ice age starts glacial.

    It takes the Ice age planet's climate (the lowstand, the sheet hold and
    the colder, drier temperatures) in proportion to how deep in its ice
    age the era stood. A planet already that cold stands, and so does a
    value the author set in Advanced. Returns the config and the settings
    that changed; a greenhouse era changes none.
    """
    import json
    from .geologic_history import kept_era_severity
    from .presets import glacial_climate
    with open(foundation_path, encoding="utf-8") as stream:
        severity = kept_era_severity(json.load(stream))
    changes = glacial_climate(cfg, severity, keep=tuple(user_overrides))
    return (dataclasses.replace(cfg, **changes) if changes else cfg), changes


def compose_config(spec: GenerationSpec, out_dir: str,
                   log: Callable[[str], None] = lambda _line: None,
                   ) -> tuple[PlanetConfig, dict[str, Any] | None, list, str]:
    """The build's config before its tier and memory profile are applied.

    The brief (or the land shape, planet and Advanced changes), a kept era,
    the author's tectonic drawing (written beside the world) and an imported
    map's settings, as the build reads them. The Import/Draw candidate cards
    are drawn from this same config (world/import_candidates.py), so a card
    and the build of its seed are given the same inputs.

    Returns the config, the resolved brief, the brief's messages and the
    preset's name.
    """
    from .brief import compile_brief, refusal_for
    from .config import clamp_field
    seed = spec.seed
    atlas_options = dict(spec.atlas_options)
    user_overrides = dict(spec.user_overrides)
    if spec.resolved_config:
        from .config import load_saved_config
        cfg, _migration = load_saved_config(dict(spec.resolved_config))
        cfg = dataclasses.replace(cfg, seed=seed)
        resolved_brief = spec.world_brief
        brief_messages = []
        preset_name = spec.preset
    elif spec.world_brief:
        cfg, resolved_brief, brief_messages = compile_brief(
            spec.world_brief, seed=seed, expert_overrides=user_overrides,
            planet_profile=spec.planet_profile)
        # The generate route refuses these before a job exists; this is
        # for any other way in. An error is not built around and logged.
        refusal = refusal_for(brief_messages)
        if refusal:
            raise ValueError(refusal)
        preset_name = resolved_brief["topology"]["archetype"]
    else:
        # No brief: the land shape, the planet, then the Advanced changes.
        from .composition import compose
        cfg = compose(None, spec.planet_profile, user_overrides,
                      preset=spec.preset)["config"]
        cfg = dataclasses.replace(cfg, seed=seed)
        resolved_brief = None
        brief_messages = []
        preset_name = spec.preset
    if spec.foundation_path:
        cfg = dataclasses.replace(
            cfg, geologic_foundation_path=spec.foundation_path)
    if spec.foundation_path and not spec.resolved_config:
        # A reseed already carries the kept era's levers in its config.
        cfg, glacial = kept_era_ice_age(cfg, spec.foundation_path, user_overrides)
        if glacial:
            log("[deep-time] the kept era is an ice age: " + ", ".join(
                f"{name} {value:g}" for name, value in glacial.items()))
    cfg = dataclasses.replace(cfg, out_dir=out_dir)
    if "city_maps" in atlas_options:
        cfg = dataclasses.replace(cfg, generate_city_maps=atlas_options["city_maps"])
    if spec.tectonic_intent is not None:
        os.makedirs(out_dir, exist_ok=True)
        atomic_write_json(
            os.path.join(out_dir, "tectonic_intent.json"),
            dict(spec.tectonic_intent))
        cfg = dataclasses.replace(
            cfg, tectonic_intent_path="tectonic_intent.json")
    terrain_preparation = spec.terrain_preparation
    if (terrain_preparation or {}).get("rebuild_snapshot"):
        cfg = dataclasses.replace(cfg, terrain_source_sea_level_m=0.0, sea_level_m=0.0,
                                  geologic_foundation_path='',
                                  tectonic_intent_path='' if terrain_preparation.get("tectonic_guide") else cfg.tectonic_intent_path)
    if spec.terrain_bytes is not None and terrain_preparation is not None:
        cfg = dataclasses.replace(
            cfg, terrain_heightmap_path=spec.terrain_filename,
            terrain_image_mode=terrain_preparation["terrain_image_mode"],
            # Through the setting's bounds, as every rebuild will load it, so
            # a first build never cuts at a level its rebuilds cannot.
            terrain_sea_level_fraction=clamp_field(
                "terrain_sea_level_fraction",
                float(terrain_preparation["terrain_sea_level_fraction"]))[0],
            terrain_sea_level_auto=bool(terrain_preparation.get(
                "terrain_sea_level_auto", False)),
            terrain_complete_world=bool(
                terrain_preparation["report"]["world_completion"]["enabled"]),
            terrain_completion_fill=str(
                terrain_preparation["report"]["world_completion"].get("fill", "generated")))
        if terrain_preparation["report"].get("real_earth"):
            cfg = dataclasses.replace(cfg, real_earth=terrain_preparation["report"]["real_earth"])
        # The outcome the author chose at the import door, as the ordinary
        # settings it stands for; a reconstructed import sets none.
        from .import_outcomes import config_fields as outcome_config, road_fields
        cfg = dataclasses.replace(cfg, **outcome_config(terrain_preparation["report"]))
        if not spec.resolved_config:
            # Whose roads and sea lanes, when the drawing or the file brought
            # some and the author did not say (a reseed keeps what its world had).
            cfg = dataclasses.replace(cfg, **{
                key: value for key, value in road_fields(terrain_preparation["report"], cfg).items()
                if key not in user_overrides})
    return cfg, resolved_brief, brief_messages, preset_name


def effective_grid(spec: GenerationSpec, cfg: PlanetConfig,
                   log: Callable[[str], None] = lambda _line: None) -> tuple[PlanetConfig, dict]:
    """Resolve the simulation grid once, in build order, including an admitted Fit."""
    from .generation_quality import enforce_studio_quality
    from .low_memory import resolve as resolve_memory, validate_run

    # Reseeds already carry the effective grid and solver budgets. Applying
    # Quick again would shrink the saved grid a second time.
    quality_adjustments = {}
    if not spec.resolved_config:
        cfg, quality_adjustments = enforce_studio_quality(
            cfg, tier=spec.tier)
    validate_run(spec.memory_profile, tier=spec.tier, atlas=spec.atlas)
    cfg, memory_adjustments = resolve_memory(cfg, spec.memory_profile)
    quality_adjustments.update(memory_adjustments)
    if (spec.terrain_preparation or {}).get("rebuild_grid"):
        rows, columns = spec.terrain_preparation["rebuild_grid"]
        cfg = dataclasses.replace(cfg, width=columns, height=rows)
        for name in ("width", "height"):
            quality_adjustments.pop(name, None)
        log(f"[import] keeping the rebuild map's native {columns}×{rows} simulation grid")
    if spec.fit_grid:
        columns, rows = (int(value) for value in spec.fit_grid)
        cfg = dataclasses.replace(cfg, width=columns, height=rows)
        for name in ("width", "height"):
            quality_adjustments.pop(name, None)
        log(f"[fit] fit-to-memory grid {columns}×{rows}")
    return cfg, quality_adjustments


def materialise_brief_ground(spec: GenerationSpec, resolved_brief: Mapping[str, Any] | None,
                             out_dir: str, log: Callable[[str], None] = lambda _line: None, *,
                             radius_km: float | None = None) -> None:
    """Install the same initial area and mountain edits for the candidate and
    build, the areas measured on the new world's own globe."""
    if resolved_brief:
        from .thesis_places import materialise_places
        materialise_places(out_dir, resolved_brief, radius_km)
        if spec.terrain_preparation is None:
            # Mountains marked in Create become the new world's guide record
            # (world/mountain_guide.py); an import marks its own on its guide
            # page.
            from .mountain_guide import materialise as materialise_mountains
            if materialise_mountains(out_dir, resolved_brief):
                log("[brief] the mountains marked on the sheet are the world's mountain guide")


def write_terrain_files(out_dir: str, spec: GenerationSpec) -> None:
    """An imported map's files beside the world, as its build reads them.

    The prepared foundation, its plate and class sidecars, the author's
    guide layers and original file, and the import's recipe and report.
    Nothing is written for a world without an imported map.
    """
    terrain_preparation = spec.terrain_preparation
    if spec.terrain_bytes is None or terrain_preparation is None:
        return
    os.makedirs(out_dir, exist_ok=True)
    terrain_path = os.path.join(out_dir, spec.terrain_filename)
    atomic_write_bytes(terrain_path, spec.terrain_bytes)
    if terrain_preparation.get("tectonic_guide") is not None:
        from .tectonic_guide import sidecar_path as plate_sidecar, write_sidecar as write_plates
        write_plates(plate_sidecar(terrain_path), terrain_preparation["tectonic_guide"])
    else:
        from .tectonic_guide import sidecar_path as plate_sidecar
        try:
            os.unlink(plate_sidecar(terrain_path))
        except FileNotFoundError:
            pass
    # Where the author marked mountains, beside the foundation the
    # tectonics read it with (world/mountain_guide.py).
    from .mountain_guide import sidecar_path as mountain_sidecar, write_sidecar as write_mountains
    if terrain_preparation.get("mountain_guide") is not None:
        guide = terrain_preparation["mountain_guide"]
        write_mountains(mountain_sidecar(terrain_path), guide["level"], guide["report"])
    else:
        try:
            os.unlink(mountain_sidecar(terrain_path))
        except FileNotFoundError:
            pass
    snapshot = terrain_preparation.get("rebuild_snapshot")
    if snapshot:
        atomic_write_json(os.path.join(out_dir, "overrides.json"), snapshot["author_edits"])
    class_raster = terrain_preparation.get("class_index")
    biome_author = terrain_preparation.get("biome_author")
    if class_raster is not None:
        # The map's classes ride beside the heightfield so the build can
        # honour them; without this file the world is built as before.
        # A painted biome rides in the same file, and only when painted.
        from .map_intent import sidecar_path, write_sidecar
        write_sidecar(sidecar_path(terrain_path), class_raster,
                      class_ids=terrain_preparation.get("class_ids"),
                      flags=terrain_preparation.get("class_flags"),
                      biome_author=biome_author)
    elif biome_author is not None:
        import numpy as np
        from .map_intent import NO_READING, sidecar_path, write_sidecar
        painted = np.asarray(biome_author)
        if painted.ndim == 2 and bool((painted != NO_READING).any()):
            blank = np.full(painted.shape, NO_READING, dtype=np.uint8)
            write_sidecar(sidecar_path(terrain_path), blank, biome_author=painted)
    # Guide layers (a heightmap, a biome map) as the author supplied
    # them: their effect is already in the foundation and the sidecar,
    # and these copies let a recipe or backup carry them again.
    def _write_or_copy(target: str, payload) -> None:
        if isinstance(payload, (str, os.PathLike)):
            import shutil
            tmp = f"{target}.part.{os.getpid()}"
            try:
                shutil.copyfile(os.fspath(payload), tmp)
                replace_file(tmp, target)
            except BaseException:
                try:
                    os.unlink(tmp)
                except OSError:
                    pass
                raise
        else:
            atomic_write_bytes(target, payload)

    for guide_name, guide_bytes in terrain_preparation.get("guide_files") or ():
        guide_path = os.path.join(out_dir, os.path.basename(str(guide_name)))
        _write_or_copy(guide_path, guide_bytes)
    source_path = os.path.join(out_dir, spec.terrain_source_filename)
    if os.path.normcase(os.path.abspath(source_path)) != os.path.normcase(os.path.abspath(terrain_path)) and spec.terrain_source_bytes:
        _write_or_copy(source_path, spec.terrain_source_bytes)
    atomic_write_json(
        os.path.join(out_dir, "terrain_import_recipe.json"),
        terrain_preparation["report"])
    from .import_workshop import write_import_report
    write_import_report(out_dir, terrain_preparation["report"])


def run_generation(handle: JobHandle, spec: GenerationSpec) -> None:
    setup = spec.discover_setup or {}
    if "era_myr" in setup:
        import tempfile
        from .geologic_history import CycleConfig, GeologicCycle, save_foundation
        # The ordinary build copies the kept foundation into its permanent
        # world directory. The intermediate files belong only to this job.
        age = setup["era_myr"]
        cfg = CycleConfig(seed=spec.seed, width=180, height=90, duration_myr=age,
                          lookahead_myr=0, snapshot_interval_myr=20)
        with tempfile.TemporaryDirectory(prefix="cvx-discover-era-") as folder:
            try:
                history = GeologicCycle(cfg).run(cancel_callback=handle.cancel)
            except GenerationCancelled as exc:
                handle.cancelled(exc, Text("Cancelled."), str(exc))
                return
            save_foundation(history.nearest_snapshot(age), cfg, folder)
            path = os.path.join(folder, "selected_foundation.json")
            spec = dataclasses.replace(spec, foundation_path=path)
            _build_generation(handle, spec)
        return
    _build_generation(handle, spec)


def _build_generation(handle: JobHandle, spec: GenerationSpec) -> None:
    try:
        _build_generation_steps(handle, spec)
    except GenerationCancelled as exc:
        # Stopped while the build was still being set up: the brief composed,
        # the manifest written, the first log lines sent. The child's first
        # report after Cancel raises here, before the steps' own handler, and
        # was recorded as a failed build that left its folder behind
        # (REGION-CANCEL, 20 Dec 2026). It ends as any cancel does.
        _cancelled_generation(handle, spec, exc)


def _cancelled_generation(handle: JobHandle, spec: GenerationSpec,
                          exc: GenerationCancelled) -> None:
    """A cancelled build's folder goes, and the job says it was cancelled."""
    from .manager import delete_world, rebuild_index
    out_dir = spec.out_dir
    _discard_live_fields(out_dir)
    if spec.refinement_root is not None:
        handle.cancelled(exc, Text("Cancelled."), str(exc))
        return
    # A new world is built in its own opaque folder. Move the incomplete
    # folder to project-local trash so cancellation can never leave a
    # half-world in the Library; a region world's host planet is deleted
    # outright instead, however far it got, so it never shows in the Trash.
    from .region_worlds import MANIFEST_KEY, remove_host
    host = bool(spec.manifest_extras and MANIFEST_KEY in spec.manifest_extras)
    if host:
        remove_host(out_dir)
        rebuild_index()
    else:
        delete_world(spec.world_id)
    handle.cancelled(
        exc, (Text("Cancelled safely; the unfinished planet was deleted") if host
              else Text("Cancelled safely; incomplete files moved to trash")),
        "[cancelled] The run stopped at a safe pipeline boundary.")


def _build_generation_steps(handle: JobHandle, spec: GenerationSpec) -> None:
    from generate import build_world
    from .manager import rebuild_index, register_world
    from .manifest import ensure_manifest

    world_id = spec.world_id
    out_dir = spec.out_dir
    seed = spec.seed
    atlas = spec.atlas
    atlas_options = dict(spec.atlas_options)
    user_overrides = dict(spec.user_overrides)
    t0 = time.time()
    # The handle is read only when there is a line to log, so a brief
    # the composition refuses is refused before the job is touched.
    private = spec.refinement_root is not None
    if private:
        cfg, resolved_brief, brief_messages, preset_name = spec.recipe_point.resume(out_dir, seed)
        if spec.tectonic_intent is not None:
            atomic_write_json(os.path.join(out_dir, "tectonic_intent.json"), dict(spec.tectonic_intent))
    else:
        cfg, resolved_brief, brief_messages, preset_name = compose_config(
            spec, out_dir, lambda line: handle.log(line))
        if spec.refine_to:
            from .stage_checkpoint import RecipePoint
            handle.publication("recipe", RecipePoint(cfg, resolved_brief, preset_name))
    terrain_preparation = spec.terrain_preparation
    if spec.nation_brief is not None:
        from .nation_brief import ROSTER_FILE, fit_homelands
        os.makedirs(out_dir, exist_ok=True)
        atomic_write_json(os.path.join(out_dir, ROSTER_FILE),
                          fit_homelands(spec.nation_brief, cfg.radius_km))
    cfg, quality_adjustments = effective_grid(spec, cfg, handle.log)
    # This is a renderer policy shared by relief and illustrated sheets, so it
    # remains meaningful when the atlas itself is disabled.
    cfg = dataclasses.replace(
        cfg, lake_display_profile=atlas_options["lake_profile"])
    if atlas:
        atlas_updates = {
            "atlas_label_profile": atlas_options["label_profile"],
        }
        # Old clients may still send the former header value. It remains a
        # compatible Advanced multiplier, but is no longer the product-level
        # label policy.
        if atlas_options["village_label_density"] is not None:
            atlas_updates["atlas_village_label_density"] = (
                atlas_options["village_label_density"])
        cfg = dataclasses.replace(cfg, **atlas_updates)
    if atlas:
        from .generation_quality import apply_atlas_finish
        cfg = apply_atlas_finish(cfg, atlas_options["quality"])
    for field_name, adjustment in quality_adjustments.items():
        handle.log(
            "[quality] "
            f"{field_name} {adjustment['requested']} -> "
            f"{adjustment['effective']} for the "
            f"{adjustment['tier']} tier")
    write_terrain_files(out_dir, spec)
    if spec.lineage:
        os.makedirs(out_dir, exist_ok=True)
        atomic_write_json(os.path.join(out_dir, "lineage.json"),
                          dict(spec.lineage))
    # The presentation the author chose is part of the world from its first
    # file: every sheet drawn below, and the viewer, read it from here.
    from .presentation import save_presentation
    presentation = {"projection": atlas_options.get("projection")}
    imported_look = (((terrain_preparation or {}).get("report") or {})
                     .get("drawn_canvas") or {}).get("map_look")
    if imported_look:
        # An imported Azgaar map opens in the look its own style was nearest.
        presentation["map_style"] = imported_look
    if terrain_preparation is not None:
        # Kept as the map: the world opens on the author's own picture.
        from .import_outcomes import presentation_fields
        presentation.update(presentation_fields(terrain_preparation["report"]))
    save_presentation(out_dir, presentation)
    if resolved_brief:
        save_world_brief(out_dir, resolved_brief)
        materialise_brief_ground(spec, resolved_brief, out_dir, handle.log, radius_km=cfg.radius_km)
    if spec.workshop_shapes:
        from .workshop_shape import install
        install(out_dir, spec.workshop_shapes)
    if spec.candidate_shape:
        from .candidate_build import install
        install(out_dir, spec.candidate_shape, setup=spec.candidate_setup)
    ensure_manifest(out_dir, world_id=world_id, seed=seed,
                    preset=preset_name,
                    name=spec.world_name or f"World {seed}",
                    resolved_config=cfg, project_status="generating")
    # Straight after the manifest: a region world's host planet says so
    # before anything else can be cut short (world/region_worlds.py).
    if spec.manifest_extras:
        update_manifest(out_dir, dict(spec.manifest_extras))
    from .creation_names import recipe_key
    update_manifest(out_dir, {"memory_profile": spec.memory_profile,
                             "creation_name_key": recipe_key(
        cfg, brief=resolved_brief, nation_brief=spec.nation_brief,
        tectonic_intent=spec.tectonic_intent, terrain_bytes=spec.terrain_bytes,
        foundation_path=spec.foundation_path)})
    if spec.world_name:
        from .lore_override import get_lore_overrides, save_lore_overrides
        author = get_lore_overrides(out_dir)
        author["renames"]["world"] = spec.world_name
        save_lore_overrides(out_dir, author)
    # A new world gives the people it makes a feminine, masculine or neutral
    # name from the start (world/given_forms.py); one made before has no
    # switch and keeps its people's names.
    from .given_forms import begin_world
    begin_world(out_dir)
    if not private:
        rebuild_index()
    handle.checkpoint.world_dir = out_dir
    for message in brief_messages:
        handle.log(f"[brief:{message['level']}] {message['message']}")

    from .low_memory import worker_policy
    # Every build solves its climate seasons side by side when this machine
    # has spare memory for them; Low memory keeps to one at a time.
    try:
        if spec.discover_setup and "moons" in spec.discover_setup:
            from . import sky_observatory
            os.makedirs(spec.out_dir, exist_ok=True)
            sky_observatory.save(spec.out_dir, {
                "revision": sky_observatory.revision(spec.out_dir),
                "setup": {"moons": spec.discover_setup["moons"]},
            })
        if (terrain_preparation or {}).get('world_reproduction') is not None:
            from .world_reproduction import restore
            cfg = restore(out_dir, terrain_preparation['world_reproduction'],
                          terrain_filename=spec.terrain_filename)
            seed = int(cfg.seed)
        with worker_policy(spec.memory_profile):
            stats = build_world(cfg, atlas_enabled=atlas,
                                log_callback=handle.log,
                                progress_callback=handle.progress,
                                cancel_callback=handle.cancel,
                                # Frames of the world as it is built. Carried on
                                # the job the browser is already polling, so the
                                # wait shows the world rather than only a bar.
                                preview_callback=None if private else lambda frame: handle.update(
                                    live_preview=frame),
                                atlas_plan=atlas_options,
                                atlas_stop_callback=handle.skip_atlas_requested,
                                # Save the light renderer source and exact plate
                                # framing for non-atlas commits. Later atlas
                                # creation is a render batch, not a simulation.
                                prepare_deferred_atlas=not atlas)
        if spec.candidate_shape:
            from .candidate_build import complete
            complete(out_dir, stats["candidate_shape"])
        archive_cfg = (dataclasses.replace(
            cfg, geologic_foundation_path="geologic_foundation.json")
            if spec.foundation_path else cfg)
        actual_name = ((stats.get("names") or {}).get("world")
                       or spec.world_name or f"World {seed}")
        # The folder takes the world's name now the build has given it one
        # (world/world_move.py), before the world is saved as complete; the
        # job reports the new id, so the page that polls it opens it there.
        from .world_move import name_new_world
        display_name = spec.world_name or actual_name
        handle.update(world_name=display_name)
        if private:
            # Relocate the saved inputs before S1 seals their digests.
            from .rebuild_drafts import _relocate_config
            _relocate_config(out_dir, out_dir, spec.refinement_root)
            archive_cfg = dataclasses.replace(archive_cfg, out_dir=spec.refinement_root)
            named = None
        else:
            named = name_new_world(handle, os.path.dirname(out_dir), world_id, display_name)
        if named:
            world_id, out_dir = named
            cfg = dataclasses.replace(cfg, out_dir=out_dir)
            archive_cfg = dataclasses.replace(archive_cfg, out_dir=out_dir)

        # Archive the FULL run's real measurements, not a low-res preview.
        p = stats.get("planet", {})
        from .analysis import CONTINENT_MIN_AREA_KM2, landmass_counts, landmasses_by_area
        landmasses = [row for _, row in landmasses_by_area(stats.get("landmasses", []))]
        conts = [lm for lm in landmasses if lm.get("area_km2", 0) >= CONTINENT_MIN_AREA_KM2]
        # Counted as the Library counts them (world/manager.py): an island
        # from 40,000 km², not every row of the 8,000 km² landmass list.
        reg_stats = {
            "continent_count": len(conts),
            "island_count": landmass_counts(
                lm.get("area_km2", 0) for lm in landmasses)[1],
            "largest_continent_mkm2": round(
                landmasses[0]["area_km2"] / 1e6, 2) if landmasses else 0.0,
            "top_continents_mkm2": [
                round(lm["area_km2"] / 1e6, 2) for lm in conts[:4]],
            "total_land_mkm2": round(p.get("land_area_km2", 0) / 1e6, 2),
            "land_fraction_pct": round(p.get("land_fraction", 0) * 100, 1),
            "polar_land_pct": _pct(p.get("polar_land_fraction")),
            "usable_land_pct": _pct(p.get("usable_land_fraction")),
            "northern_hemisphere_pct": _pct(p.get("northern_land_fraction")),
            "highest_peak_m": round(p.get("highest_point_m", 0)),
            "deepest_trench_m": round(p.get("deepest_point_m", 0)),
            # Which settings this world was actually built from. The full
            # resolved config is in world_config.json; the overrides are kept
            # here too so the library can show at a glance that a world is
            # not a plain preset run.
            "overrides": dict(user_overrides),
            "tier": spec.tier,
            "memory_profile": spec.memory_profile,
            "quality_adjustments": quality_adjustments,
        }
        if private:
            ensure_manifest(out_dir, name=actual_name, resolved_config=archive_cfg)
        else:
            register_world(world_id, seed=seed, name=actual_name,
                           preset=preset_name, stats=reg_stats,
                           resolved_config=archive_cfg)
        # A Create preset asked for a ruined or recovering home. The build
        # itself is unchanged; the sidecar, the ash palette and the ruins
        # are written onto the world that was just named.
        if spec.home_fate in ("ruined", "recovering"):
            from .home_fate import apply_created
            apply_created(out_dir, spec.home_fate, name=display_name or actual_name,
                          code=spec.home_fate_language)
        record_revision(
            out_dir, kind="generation", label="Initial generation",
            resolved_config=archive_cfg,
            extra={"atlas": atlas, "atlas_options": atlas_options,
                   "atlas_render": stats.get("atlas_render"),
                   "tier": spec.tier,
                   "memory_profile": spec.memory_profile,
                   "overrides": dict(user_overrides),
                   # The overrides are the Advanced changes alone; the
                   # planet is its own input (world/composition.py).
                   "planet_profile": spec.planet_profile,
                   "quality_adjustments": quality_adjustments,
                   "geologic_history_id": spec.foundation_history_id or None,
                   "lineage": dict(spec.lineage) if spec.lineage else None,
                   "terrain_import": (
                       terrain_preparation["report"]
                       if terrain_preparation else None)},
        )
        # An imported picture stays one of the world's maps, placed where the
        # import put it. Never a reason to fail a finished world.
        if terrain_preparation is not None:
            try:
                from .imported_map import write as write_imported_map
                write_imported_map(out_dir)
            except (OSError, ValueError, KeyError, TypeError) as exc:
                handle.log(f"[import] the imported map was not kept as a sheet: {exc}")
        placement = (terrain_preparation or {}).get("shape_placement")
        if (placement and placement.disc) or spec.restore_faces:
            from .continent_generation import GenerationStopped
            from .disc_worlds import extent, region_size, two_sided
            from .region_generation import generate
            from .region_maps import create_region
            from .region_peoples import build as settle_face
            from .region_worlds import MANIFEST_KEY, record_choice

            disc = spec.manifest_extras[MANIFEST_KEY]["disc"]
            level = spec.manifest_extras[MANIFEST_KEY]["level"] if spec.restore_faces else "standard"
            front = create_region(out_dir, extent(disc), display_name)
            chosen = record_choice(out_dir, front["id"], 90.0, 0.0, region_size(disc), level)
            faces = [front]
            if two_sided(disc):
                back = create_region(out_dir, extent(disc, "back"), display_name)
                faces.append(back)
                update_manifest(out_dir, {MANIFEST_KEY: {**chosen, "back_region": back["id"]}})
            for face in faces:
                if handle.stop_requested():
                    raise GenerationCancelled()
                handle.update(current_step=Text("Drawing the imported disc face…"))
                try:
                    generate(out_dir, face["id"], level, log=handle.log, stop=handle.stop_requested)
                except GenerationStopped as exc:
                    raise GenerationCancelled() from exc
                settle_face(out_dir, face["id"], level, log=handle.log)
            if handle.stop_requested():
                raise GenerationCancelled()
        _discard_live_fields(out_dir)
        update_manifest(out_dir, {"project_status": "completed"})
        # The world's own recipe: what it was built from, in one readable
        # file, so it can be shared and rebuilt without digging through the
        # manifest and revision metadata.
        try:
            from .world_recipe import write_world_recipe
            write_world_recipe(out_dir)
        except (OSError, ValueError, TypeError) as exc:
            handle.log(f"[recipe] could not write world_recipe.json: {exc}")
        if not private:
            rebuild_index()
        # The Atlas Edition: the bound book, asked for in Create, made once
        # the plates it binds are drawn. The world is already saved, so a
        # book that cannot be bound is logged, never a failed build.
        edition = {"state": "none", "books": []}
        if atlas:
            from .atlas_edition import after_plates, normalise_edition
            if normalise_edition(atlas_options.get("edition")) != "none":
                handle.update(current_step=Text("Binding the Atlas Edition"))
                edition = after_plates(
                    out_dir, atlas_options.get("edition"),
                    atlas_options.get("label_output"), stats.get("atlas_render"),
                    log=handle.log)
        try:
            from .world_collection import ensure
            if not private:
                ensure(out_dir, stats=reg_stats)
        except (OSError, ValueError) as exc:
            handle.log(f"[collection] Card will be recovered on the next Library visit: {exc}")
        handle.complete(
            Text("Finished in {seconds}s", seconds=Figure(time.time() - t0, ".1f")),
            outputs={"atlas_requested": atlas, "tier": spec.tier,
                     **({"refining": spec.refine_to} if spec.refine_to else {}),
                     "atlas_render": stats.get("atlas_render") or {},
                     "atlas_edition": edition})
        # The map catalogue its first open waits for, kept while the author
        # reads the finished notice (world/kept_answers.py).
        from .kept_answers import warm_in_background
        if not private:
            warm_in_background(os.path.basename(out_dir), out_dir)
    except GenerationCancelled as exc:
        _cancelled_generation(handle, spec, exc)
    except Exception as exc:
        _discard_live_fields(out_dir)
        if not private and os.path.isdir(out_dir):
            try:
                update_manifest(out_dir, {"project_status": "failed"})
                rebuild_index()
            except OSError:
                pass
        handle.fail(exc, Text("Failed: {error}", error=str(exc)))
