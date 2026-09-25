#!/usr/bin/env python3
"""
Build the world, render the atlas, and write the dossier.

    python3 generate.py                 # full run at the configured resolution
    python3 generate.py --quick         # half resolution, for fast iteration
    python3 generate.py --seed 1234     # try a different world

Everything downstream of tectonics is derived, so changing one number in
world/config.py and re-running propagates through geology, climate, rivers,
biomes and settlement in one pass.
"""

import argparse
import dataclasses
import json
import os
import time

import numpy as np

from world.config import CONFIG, clamp_field
from world.sphere import Grid, best_seam_shift, recenter_fields
from world.tectonics import Tectonics, BOUNDARY_NAMES
from world.climate import Climate
# Seasonal frames live beside the model that produces them, because the
# re-simulation writes them too. The copy that lived only in this file is what
# let a sculpt edit strip a world's seasonal frames out and leave the Climate
# Lab scrubber with nothing to read.
from world.climate import (seasonal_frames as _seasonal_climate_frames,
                           SEASONAL_FRAME_FIELDS, SEASONAL_FRAME_DIVISOR)
from world.glaciation import Glaciation
from world.hydrology import Hydrology
from world.tides import Tides
from world.biomes import classify, BIOME_NAMES, BIOME_INDEX
from world.surface import SurfaceGeology
from world.resources import GeologicalResources
from world.civilization import Civilization
from world import render, analysis, atlas
from world.atlas import atlas_memory_report
from world.atlas_stages import stage_summary
from world.allocator import trim as allocator_trim, allocation_scope
from world.plate_memory import deferred_plate, out_of_memory_note
from world.plates import (choose_plates, normalise_label_output,
                          plate_output_paths, plate_progress_label,
                          plate_variant_records, reset_plate_dir,
                          simulated_plate_count)
from world.fantasy import Fantasy
from world.settlement import Settlements
from world.names import NameForge
from world.progress import Progress, FULL_PIPELINE, build_reporters
from worldbook import write_worldbook


def apply_overrides(cfg, assignments):
    """Apply `--set key=value` pairs, coercing to each field's declared type."""
    fields = {f.name: f for f in dataclasses.fields(cfg)}
    for item in assignments:
        if "=" not in item:
            raise SystemExit(f"--set expects KEY=VALUE, got {item!r}")
        key, raw = item.split("=", 1)
        key = key.strip()
        if key not in fields:
            close = [k for k in fields if key.lower() in k.lower()]
            hint = f"  Did you mean: {', '.join(sorted(close)[:6])}" if close else ""
            raise SystemExit(f"unknown config field {key!r}.{hint}\n"
                             f"  Run --list-config to see all {len(fields)} fields.")
        cur = getattr(cfg, key)
        try:
            # bool before int: bool is a subclass of int, so the int branch
            # would otherwise swallow it and turn "false" into an error.
            if isinstance(cur, bool):
                val = raw.strip().lower() in ("1", "true", "yes", "on")
            elif isinstance(cur, int):
                val = int(raw)
            elif isinstance(cur, float):
                val = float(raw)
            elif isinstance(cur, tuple):
                val = tuple(x.strip() for x in raw.split(","))
            else:
                val = raw
        except ValueError:
            raise SystemExit(f"cannot read {raw!r} as {type(cur).__name__} for {key}")
        # Same bounds the studio and the API apply. Without this the command
        # line was the one way to put a non-finite value into the simulation,
        # and `target_land_fraction=nan` silently produced a planet of nothing
        # but land rather than an error.
        try:
            val, clamped = clamp_field(key, val)
        except ValueError as exc:
            raise SystemExit(str(exc))
        if clamped:
            print(f"    note: {key} was outside its allowed range and has been "
                  f"clamped to {val}.", flush=True)
        cfg = dataclasses.replace(cfg, **{key: val})
        if key == "terrain_sea_level_fraction":
            # Naming the water line is choosing it. Without this the reader
            # would go on preferring the sheet's own histogram and the flag
            # the author typed would change nothing.
            cfg = dataclasses.replace(cfg, terrain_sea_level_auto=False)
    return cfg


def list_config(cfg):
    config_path = os.path.join(os.path.dirname(__file__), "world", "config.py")
    with open(config_path, "r", encoding="utf-8") as handle:
        src = handle.read()
    print(f"{'field':<34} {'type':<7} {'value'}")
    print("-" * 78)
    for f in dataclasses.fields(cfg):
        val = getattr(cfg, f.name)
        # Surface the trailing comment from config.py as the description.
        note = ""
        for line in src.splitlines():
            if line.strip().startswith(f.name + ":") and "#" in line:
                note = "  # " + line.split("#", 1)[1].strip()
                break
        print(f"{f.name:<34} {type(val).__name__:<7} {val}{note}")
    print(f"\n{len(dataclasses.fields(cfg))} fields. Override any of them:")
    print("  python3 generate.py --set n_cratons=16 --set axial_tilt_deg=32")


@allocation_scope()
def build_world(cfg, atlas_enabled=False, atlas_region=None, log_callback=None,
                progress_callback=None, cancel_callback=None,
                atlas_plan=None, atlas_stop_callback=None,
                prepare_deferred_atlas=False, preview_callback=None):
    """
    Run full world generation pipeline for a given configuration.
    Returns the stats dictionary.

    `progress_callback(fraction, label)` is called as each phase starts and,
    inside the two long phases (climate and atlas plates), as each of their
    sub-steps lands. Without it the run is silent but identical.

    The author's tongues (custom language families from the World Brief
    saved beside the world) are installed for the whole build, so naming,
    lore and the codex all speak them.
    """
    from world.names import installed_tongues
    from world.progress import cancel_scope
    from world.tongues import specs_from_world_dir
    # The cancel probe also reaches the long loops that report nothing
    # (`world.progress.checkpoint`).
    with installed_tongues(specs_from_world_dir(cfg.out_dir)), \
            cancel_scope(cancel_callback):
        return _build_world(cfg, atlas_enabled=atlas_enabled, atlas_region=atlas_region,
                            log_callback=log_callback, progress_callback=progress_callback,
                            cancel_callback=cancel_callback, atlas_plan=atlas_plan,
                            atlas_stop_callback=atlas_stop_callback,
                            prepare_deferred_atlas=prepare_deferred_atlas,
                            preview_callback=preview_callback)


def _build_world(cfg, atlas_enabled=False, atlas_region=None, log_callback=None,
                 progress_callback=None, cancel_callback=None,
                 atlas_plan=None, atlas_stop_callback=None,
                 prepare_deferred_atlas=False, preview_callback=None):
    os.makedirs(cfg.out_dir, exist_ok=True)
    t_start = time.time()

    skip = []
    if not (atlas_enabled or atlas_region):
        skip.append("plates")
    if not cfg.fantasy_enabled:
        skip.append("fantasy")
    prog = Progress(FULL_PIPELINE, progress_callback, skip=skip,
                    cancel_check=cancel_callback)

    step, build_timings = build_reporters(prog, t_start, log_callback)
    # Drawing a world while it is still being built changes nothing about the
    # build: the frames are read from fields the pipeline had already computed.
    from world.live_preview import emitter as _preview_emitter
    emit_preview = _preview_emitter(cfg.out_dir, preview_callback)

    step(f"seed {cfg.seed} — grid {cfg.width}x{cfg.height} "
         f"({cfg.width * cfg.height / 1e6:.2f}M cells)")

    grid = Grid(cfg.width, cfg.height, cfg.radius_km)
    rng = np.random.default_rng(cfg.seed)
    # The story seed follows the world seed unless set on its own; then
    # places of power, names, lore and city plans draw from their own stream
    # while every physical field stays exactly what the world seed made.
    from world.generation_policy import story_config
    story_cfg = story_config(cfg)
    story_seed = int(story_cfg.seed)
    if story_seed != int(cfg.seed):
        step(f"  story seed {story_seed} for places of power, names and lore")

    # ---- 1. tectonics -------------------------------------------------
    step("tectonics: plates, cratons, boundaries, orogeny", phase="tectonics")
    tec = Tectonics(grid, cfg, rng)
    if tec.intent is not None:
        from world.tectonic_intent import describe
        step(f"  {describe(tec.intent)}")
    elev = tec.run(progress=prog.subfn())
    land = tec.land
    if tec.intent is not None:
        # Copied beside the world so the run stays reproducible even if the
        # author edits or moves the file they generated from.
        from world.manifest import atomic_write_json
        atomic_write_json(f"{cfg.out_dir}/tectonic_intent.json", tec.intent)
    foundation_manifest = None
    if tec.foundation is not None:
        from world.geologic_history import write_foundation_copy
        foundation_manifest = write_foundation_copy(tec.foundation, cfg.out_dir)
        step(f"  promoted geological era "
             f"{tec.foundation_selected_age_myr:g} Myr as tectonic foundation")

    terrain_import = None
    if cfg.terrain_heightmap_path:
        if tec.foundation is not None:
            raise ValueError(
                "Choose either an imported heightfield or a selected deep-time era, not both")
        from world.terrain_import import import_heightfield
        terrain_import = import_heightfield(
            cfg, grid, reference_elevation=elev)
        elev, land = terrain_import.elevation, terrain_import.land
        tec.elevation, tec.land = elev, land
        # The imported outline establishes continental surface crust. A soft
        # band beneath its coast supplies shelves for downstream diagnostics.
        tec.continental_mask = grid.smooth(
            land.astype(float), passes=5, weight=0.45) > 0.12
        tec.terrain_import = terrain_import.report
        # The mosaic was drawn around continents that no longer exist. Fit it
        # to the ones the author supplied, as every rebuild does: without it
        # a new imported world kept plates that crossed its own coastline
        # until its first rebuild redrew them, and that rebuild moved its
        # geology, resources, towns and realms with them.
        refit = tec.refit_plates_to_land(land)
        if refit:
            tec.terrain_import = dict(tec.terrain_import or {})
            tec.terrain_import["plate_refit"] = refit
            step(f"  plates re-fitted to {refit['landmasses_fitted']} "
                 "imported landmass"
                 f"{'' if refit['landmasses_fitted'] == 1 else 'es'}")
        if terrain_import.intent is not None:
            # On the tectonics object so a seam shift rolls them with the map.
            tec.map_moisture_intent = terrain_import.intent["moisture"]
            tec.map_moisture_confidence = terrain_import.intent["moisture_confidence"]
            tec.map_temperature_intent = terrain_import.intent["temperature"]
            tec.map_temperature_confidence = terrain_import.intent["temperature_confidence"]
        step(f"  imported author heightfield: {terrain_import.report['realized_land_fraction']:.1%} land")

    # Flat land, for an author who will sculpt every range themselves.
    from world.flat_land import apply_land_relief
    elev, levelled = apply_land_relief(cfg, grid, elev)
    if levelled:
        tec.elevation = elev
        step(f"  land levelled to a plain to sculpt: highest ground "
             f"{levelled['highest_before_m']:.0f} m became {levelled['highest_after_m']:.0f} m")

    # Put the map seam in open water so continents are drawn whole rather than
    # sliced in half across the left and right edges.
    # An author who pinned coordinates gets those coordinates: recentering
    # rotates every longitude, so a shield placed at 34W would surface at
    # 20E. Holding the frame is the default whenever an intent is present.
    from world.frame import resolve_seam_shift
    seam_shift, frame_record = resolve_seam_shift(
        grid, land, cfg, tec.intent, None,
        terrain_import=terrain_import is not None)
    if seam_shift:
        recenter_fields(tec, seam_shift, grid.h, grid.w)
        elev, land = tec.elevation, tec.land
        step(f"  seam moved into open ocean "
             f"({seam_shift * 360.0 / grid.w:+.0f}° of longitude)")
    elif frame_record.get("held"):
        step("  seam left where it is so the pinned longitudes still hold")

    step(f"  land {grid.cell_area_km2[land].sum() / grid.total_area_km2:.1%}, "
         f"relief {elev.min():.0f} m to {elev.max():.0f} m")
    # The first moment there is a world to look at, rather than a bar.
    emit_preview("relief", grid=grid, elevation=elev, land=land)

    # ---- 2. climate ---------------------------------------------------
    step("climate: insolation, pressure, winds, currents, moisture transport",
         phase="climate")
    selected_orbit = None
    if tec.foundation is not None:
        selected_orbit = (tec.foundation.manifest.get("metrics") or {}).get(
            "orbital_state")
    clim = Climate(
        grid, cfg, elev, land, orbital_state=selected_orbit).run(
            progress=prog.subfn())
    if terrain_import is not None and getattr(tec, "map_moisture_intent", None) is not None:
        from world.map_intent import apply_configured_climate_intent
        steer = apply_configured_climate_intent(clim, tec, land, cfg)
        terrain_import.report["climate_steer"] = steer
        from world.manifest import atomic_write_json as _write_import
        _write_import(f"{cfg.out_dir}/terrain_import.json", terrain_import.report)
        if steer["applied"]:
            step(f"  climate steered toward the map's classes on "
                 f"{steer['steered_land_share']:.0%} of land")
    # Climates the author placed in the World Brief ("a large desert in the
    # centre of the continent"), resolved on the land that now exists.
    from world.climate_zones import apply_zones, describe_zone, load_zones
    _zones = load_zones(cfg.out_dir)
    climate_zone_report = apply_zones(clim, grid, land, _zones, seed=cfg.seed)
    for _zone in _zones:
        step(f"  placed {describe_zone(_zone)}")
    step(f"  temp {clim.temp_annual[land].min():.1f}..{clim.temp_annual[land].max():.1f} C, "
         f"precip {clim.precip_annual[land].min():.0f}..{clim.precip_annual[land].max():.0f} mm")

    # ---- 2b. glacial history -----------------------------------------
    step("glacial history: ice extent, flow, erosion and retreat deposits",
         phase="glaciation")
    glacial = Glaciation(grid, cfg, elev, land, clim, tectonics=tec).run()
    elev = glacial.elevation
    step(f"  {glacial.summary['glaciated_land_share']:.1%} of land carries "
         f"a cold-phase glacial legacy")

    # ---- 3. hydrology -------------------------------------------------
    step("hydrology: depression filling, flow routing, rivers, erosion",
         phase="hydrology")
    if terrain_import is not None:
        # The author's own rivers, drawn or read off their map, cut into the
        # surface as descending channels before anything solves on it. The
        # solver is not told where water goes; the ground is.
        from world.author_rivers import (author_rivers_from_recipe,
                                         force_channels, forced_rivers)
        _author_rivers = forced_rivers(author_rivers_from_recipe(cfg.out_dir))
        if _author_rivers:
            _forced = force_channels(
                elev, land, _author_rivers,
                sea_level_m=float(cfg.sea_level_m),
                within=getattr(terrain_import, "coverage", None))
            terrain_import.report["forced_rivers"] = _forced
            if _forced["forced"]:
                step(f"  author rivers forced: {_forced['count']} lines cut "
                     f"into {_forced['cells']} channel cells, "
                     f"mean {_forced['mean_cut_m']:.0f} m deep")
    hyd = Hydrology(
        grid, cfg, elev, land, clim.precip_annual, clim.temp_annual,
        climate=clim, glaciation=glacial, tectonics=tec)
    hyd.land = land
    hyd.run()
    elev = hyd.elev
    step(f"  {len(hyd.rivers)} river systems, longest "
         f"{max((r['length_km'] for r in hyd.rivers), default=0):.0f} km")
    if terrain_import is not None:
        # Hand-drawn rivers were carved into the imported surface as
        # valleys. Say how much of each the solver actually followed, rather
        # than letting the author assume the line on the canvas is canon.
        from world.drawn_rivers import evaluate_from_recipe
        _drawn_rivers = evaluate_from_recipe(cfg.out_dir, hyd)
        if _drawn_rivers is not None:
            terrain_import.report["drawn_rivers"] = _drawn_rivers
            from world.manifest import atomic_write_json as _write_drawn
            _write_drawn(f"{cfg.out_dir}/terrain_import.json",
                         terrain_import.report)
            step(f"  drawn rivers: {_drawn_rivers['followed_count']} of "
                 f"{_drawn_rivers['count']} followed by simulated channels "
                 f"({_drawn_rivers['followed_share']:.0%} of drawn cells)")
    hyd.tides = Tides(
        grid, cfg, elev, land, orbital_state=clim.orbital_state).run()
    if hyd.tides.enabled:
        step(f"  tides {hyd.tides.stats['median_coastal_range_m']:.1f} m median, "
             f"{hyd.tides.stats['maximum_coastal_range_m']:.1f} m maximum coastal range")

    step("mountain structure: deriving ridge evidence and centerlines")
    from world.ridge_skeleton import (build_ridge_skeleton,
                                      write_ridge_skeleton)
    ridge_analysis = build_ridge_skeleton(
        grid, elev, land, boundary_type=tec.btype,
        boundary_intensity=tec.b_intensity,
        igneous_intensity=getattr(tec, "igneous_province_intensity", None))
    tec.ridge_analysis = ridge_analysis
    tec.ridge_skeleton_mask = ridge_analysis["skeleton"]
    write_ridge_skeleton(cfg.out_dir, ridge_analysis)
    step(f"  {ridge_analysis['report']['system_count']} connected ridge systems")

    # ---- 4. biomes ----------------------------------------------------
    step("biomes: Koeppen classification and canopy", phase="biomes")
    biome_id, canopy, aridity = classify(grid, cfg, elev, land, clim, hyd)
    _land_area = grid.cell_area_km2[land].sum()
    _desert_area = grid.cell_area_km2[land & np.isin(
        biome_id, [BIOME_INDEX[n] for n in ("hot_desert", "cold_desert")])].sum()
    _dry_area = grid.cell_area_km2[land & np.isin(
        biome_id, [BIOME_INDEX[n] for n in ("hot_desert", "cold_desert", "semi_arid",
                                             "cold_steppe", "temperate_grass")])].sum()
    step(f"  deserts {_desert_area / max(_land_area, 1.0):.0%} of land, "
         f"drylands {_dry_area / max(_land_area, 1.0):.0%} "
         f"(planetary rainfall {cfg.global_mean_precip_mm:.0f} mm)")
    emit_preview("biomes", biome_id=biome_id, land=land)

    step("surface geology: bedrock, soil depth, fertility and rockiness")
    surface = SurfaceGeology(
        grid, cfg, elev, land, tec, clim, hyd, biome_id, aridity,
        glaciation=glacial).run()

    step("geological resources: basin, shield and hydrothermal prospectivity",
         phase="resources")
    resources = GeologicalResources(
        grid, cfg, elev, land, tec, clim, hyd, surface,
        glaciation=glacial).run()

    # ---- 5. civilisation ----------------------------------------------
    step("domestication: wild crop packages and where farming could begin")
    from world.domestication import build_domestication
    domestication = build_domestication(
        grid, land, temp_annual=clim.temp_annual,
        temp_coldest=clim.temp_coldest, precip_mm=clim.precip_annual,
        moisture=aridity, elevation=elev, biome_id=biome_id,
        soil_fertility=getattr(surface, "fertility", None),
        slope=getattr(hyd, "max_slope", None))
    step(f"  {domestication['centre_count']} cradles of agriculture; "
         f"farming reaches {domestication['farmed_land_share']:.0%} of land"
         + (" (hearths follow them)" if cfg.use_domestication_hearths
            else " (reported only)"))

    # An author's nation brief, if one was placed beside the world, and the
    # cities they drew on the canvas. Both pin where settlement begins;
    # everything else is selected as always.
    _nation_brief = None
    _brief_anchors = []
    _drawn_cities = []
    from world.nation_brief import BRIEF_FILE as _BRIEF_FILE
    _has_brief = os.path.isfile(os.path.join(cfg.out_dir, _BRIEF_FILE))
    if _has_brief or terrain_import is not None:
        from world.drawn_rivers import drawn_cities_from_recipe as _drawn_cities_of
        _drawn_cities = _drawn_cities_of(cfg.out_dir)
    if _has_brief or _drawn_cities:
        from world.nation_brief import Ground, anchors as _anchors, load_brief
        _nation_brief = load_brief(cfg.out_dir) if _has_brief else None
        _pre = Civilization(grid, cfg, elev, land, clim, hyd, biome_id, canopy,
                            aridity, surface=surface, resources=resources)
        _pre.score()
        _ground = Ground(grid, land, suitability=_pre.suitability,
                         biome_id=biome_id, biome_names=BIOME_NAMES,
                         resource=getattr(resources, "prospectivity", None))
        if _nation_brief is not None:
            _brief_anchors = _anchors(_nation_brief, _ground)
            step(f"  nation brief: {len(_nation_brief['realms'])} realms described, "
                 f"{len(_brief_anchors)} homelands pinned")
        if _drawn_cities:
            # Each realm's main capital is already its pinned homeland. Towns
            # and additional capitals need anchors of their own; otherwise a
            # co-capital the author placed is silently discarded.
            from world.drawn_rivers import town_anchors as _town_anchors
            _primary_capitals = [
                realm.get("capital") for realm in (_nation_brief or {}).get("realms", [])
                if realm.get("capital")]
            _drawn_anchors = _town_anchors(
                _drawn_cities, _ground, primary_capitals=_primary_capitals)
            _brief_anchors = _brief_anchors + _drawn_anchors
            step(f"  drawn canvas: {len(_drawn_anchors)} additional cities and "
                 "towns pinned where they were placed")

    step("civilisation: suitability and hearth selection", phase="civilisation")
    civ = Civilization(
        grid, cfg, elev, land, clim, hyd, biome_id, canopy, aridity,
        surface=surface, resources=resources,
        farming=domestication["farming_potential"],
        anchors=_brief_anchors).run()
    step(f"  {len(civ.cradles)} cradles, {len(civ.secondary)} secondary centres")
    if _drawn_cities:
        from world.drawn_rivers import write_placement_report as _placement_report
        _placed = _placement_report(
            cfg.out_dir, _drawn_cities, civ, _ground,
            brief=_nation_brief, anchors=_brief_anchors)
        _stranded = _placed["open_water_count"]
        step(f"  {_placed['placed_count']} of {_placed['count']} drawn cities "
             f"stand where they were drawn"
             + (f"; {_placed['moved_count']} sit further off than a cell"
                if _placed["moved_count"] else "")
             + (f"; {_stranded} were drawn in open water" if _stranded else "")
             + (f"; {_placed['unplaced_count'] - _stranded} found no settlement"
                if _placed["unplaced_count"] - _stranded else ""))

    # ---- 5b. the impossible layer, then roads and realms ---------------
    # Fantasy first so a blight can raise the travel cost of the ground it
    # sits on: roads go around it, and the realm frontier hardens on its edge.
    fant = None
    if cfg.fantasy_enabled:
        step("the impossible layer", phase="fantasy")
        fant = Fantasy(grid, story_cfg, elev, land, clim, hyd, biome_id, canopy,
                       aridity, civ, np.random.default_rng(story_seed + 4242),
                       tec=tec).run()
        step(f"  {len(fant.regions)} places of power across "
             f"{len(getattr(fant, 'themes', []))} themes")

    step("roads, realms", phase="settlement")
    _drawn_borders = []
    if terrain_import is not None:
        from world.drawn_rivers import drawn_realms_from_recipe as _drawn_realms_of
        _drawn_borders = _drawn_realms_of(cfg.out_dir)
    settle = Settlements(grid, cfg, elev, land, hyd, biome_id, civ,
                         fantasy=fant, surface=surface,
                         drawn_realms=_drawn_borders).run()
    step(f"  {len(settle.roads)} roads")

    # ---- 5c. names -----------------------------------------------------
    step("physiography: the world's natural regions")
    from world.physiography import build_physiography, name_regions
    physiography = build_physiography(
        grid, elev, land,
        moisture=aridity, temperature=clim.temp_annual, biome_id=biome_id,
        bedrock_id=getattr(surface, "bedrock_id", None),
        drainage_km2=getattr(hyd, "drainage_km2", None),
        is_river=getattr(hyd, "is_river", None))
    step(f"  {physiography['region_count']} natural regions "
         f"({physiography['major_region_count']} major, "
         f"{physiography['island_count']} islands)")

    step("aquifers: water-bearing bodies and their geometry")
    from world.aquifers import build_aquifers
    from world.surface import BEDROCK_INDEX
    aquifers = build_aquifers(
        grid, elev, land,
        permeability=getattr(hyd, "substrate_permeability", None),
        storage_mm=getattr(hyd, "groundwater_storage_mm", None),
        bedrock_id=surface.bedrock_id, bedrock_index=BEDROCK_INDEX,
        recharge_mm=(getattr(hyd, "runoff_annual_mm", None) * 0.25
                     if getattr(hyd, "runoff_annual_mm", None) is not None
                     else None),
        moisture=aridity,
        surface_water=(np.asarray(hyd.is_river, dtype=bool)
                       | np.asarray(hyd.lake, dtype=bool)))
    step(f"  {aquifers['aquifer_count']} aquifers over "
         f"{aquifers['land_share_over_aquifer']:.0%} of land "
         f"({aquifers['fossil_aquifer_count']} fossil, "
         f"{aquifers['arid_settlement_aquifer_count']} able to carry a "
         f"settlement in dry country)")

    _brief_report = None
    if _nation_brief is not None:
        from world.nation_brief import Ground as _Ground, reconcile as _reconcile
        from world.nation_brief import name_locks as _name_locks
        _report = _reconcile(_nation_brief, _Ground(
            grid, land, suitability=civ.suitability, biome_id=biome_id,
            biome_names=BIOME_NAMES,
            resource=getattr(resources, "prospectivity", None),
            fantasy=getattr(fant, "intensity", None)))
        _write = __import__("world.manifest", fromlist=["atomic_write_json"])
        _write.atomic_write_json(f"{cfg.out_dir}/nation_brief_report.json",
                                 _report)
        _brief_report = _report
        step(f"  brief reconciled: {_report['counts']['satisfied']} satisfied, "
             f"{_report['counts']['compromised']} compromised, "
             f"{_report['counts']['impossible']} impossible")
        # Locked names enter the stable-identity path before anything is
        # named, so every map, export and page agrees from this revision on.
        from world.naming import load_name_choices, save_name_choices
        _choices = load_name_choices(cfg.out_dir)
        _choices["entities"].update(_name_locks(_nation_brief)["entities"])
        save_name_choices(cfg.out_dir, _choices)

    step("naming the world", phase="names")
    forge = NameForge(grid, cfg, civ, story_seed, nation_brief=_nation_brief)
    name_regions(forge, physiography["regions"], grid)
    # The author's region renames survive regeneration like every other edit.
    from world.lore_override import (get_lore_overrides as _lore_overrides,
                                     rename_regions as _rename_regions)
    _rename_regions(physiography["regions"],
                    (_lore_overrides(cfg.out_dir).get("renames") or {}).get("regions"))

    # ---- 6. render ----------------------------------------------------
    step("measuring for names")
    from worldbook import measure_only
    _pre = measure_only(grid, cfg, tec, clim, hyd, civ, elev, land, biome_id,
                        aridity, fantasy=fant)
    step("assigning names to measured features")
    named = forge.name_world(_pre, hyd, fantasy=fant, settle=settle)
    if _nation_brief is not None:
        # The brief's names, now that each briefed realm is a known hearth:
        # written under the registry's own ids so apply_name_choices below
        # puts them on every map and page, and kept locked for every rebuild.
        from world.nation_brief import resolve_name_locks as _resolve_name_locks
        from world.drawn_rivers import city_sites_from_recipe as _city_sites
        from world.naming import load_name_choices as _load_choices
        from world.naming import save_name_choices as _save_choices
        _resolved = _resolve_name_locks(
            _nation_brief, civ.cradles, civ.secondary, getattr(civ, "towns", []),
            getattr(settle, "realm", None), _city_sites(cfg.out_dir))
        if _resolved["entities"]:
            _choices = _load_choices(cfg.out_dir)
            _choices["entities"].update(_resolved["entities"])
            _save_choices(cfg.out_dir, _choices)
            step(f"  brief names locked: {len(_resolved['entities'])} on the map")
    # Where each name stood, so a later re-simulation can keep it there.
    from world.name_continuity import current_sites, write_sites
    write_sites(cfg.out_dir, current_sites(grid, _pre, civ, named, fant, settle), story_seed)
    from world.naming import (write_name_registry, load_name_choices,
                              apply_name_choices)
    name_registry = write_name_registry(cfg.out_dir, named, story_seed)
    from world.lore_override import save_generated_names
    save_generated_names(cfg.out_dir, named)
    generated_names = named  # apply_name_choices returns a separate deep copy
    named = apply_name_choices(named, load_name_choices(cfg.out_dir))
    if terrain_import is not None:
        # Drawn borders seeded realms; say how much of each the realm holds,
        # by the names the locks above put on the map.
        from world.drawn_rivers import evaluate_realms_from_recipe
        _drawn_realms = evaluate_realms_from_recipe(
            cfg.out_dir, getattr(settle, "realm", None), named, land=land)
        if _drawn_realms is not None:
            terrain_import.report["drawn_realms"] = _drawn_realms
            from world.manifest import atomic_write_json as _write_realms
            _write_realms(f"{cfg.out_dir}/terrain_import.json",
                          terrain_import.report)
            step(f"  drawn borders: {_drawn_realms['honoured_count']} of "
                 f"{_drawn_realms['count']} held by the realm drawn there")
    if atlas_enabled or atlas_region or prepare_deferred_atlas:
        from world.deferred_atlas import write_atlas_source
        write_atlas_source(cfg.out_dir, hyd, civ, settle, fant)

    step("rendering maps and visualizations", phase="maps")
    o = cfg.out_dir
    relief = render.render_relief(grid, cfg, elev, land, hyd,
                                  f"{o}/01_relief.png",
                                  title="Physical relief, rivers and lakes",
                                  names=named, biome_id=biome_id,
                                  canopy=canopy)
    biome_img = render.render_biomes(grid, cfg, elev, land, hyd, biome_id, canopy,
                                     f"{o}/02_biomes.png", title="Biomes and vegetation")
    projection_sources = os.path.join(o, "projection_sources")
    os.makedirs(projection_sources, exist_ok=True)
    relief.save(os.path.join(projection_sources, "01_relief.png"))
    biome_img.save(os.path.join(projection_sources, "02_biomes.png"))
    render.render_globes(grid, relief, f"{o}/03_globes.png")
    render.render_plates(grid, tec, land, f"{o}/04_tectonics.png")
    render.render_biome_legend(grid, land, biome_id, f"{o}/05_biome_key.png")

    render.render_scalar(grid, land, clim.temp_annual, f"{o}/06_temperature_annual.png",
                         "Mean annual surface temperature", "RdYlBu_r", "°C",
                         vmin=-45, vmax=35)
    render.render_precipitation_products(
        grid, land, clim.precip_annual, o)
    render.render_scalar(grid, land, clim.temp_warmest - clim.temp_coldest,
                         f"{o}/08_seasonal_range.png",
                         "Seasonal temperature range (continentality)", "magma",
                         "°C between coldest and warmest season", vmin=0, vmax=55)
    render.render_scalar(grid, land, aridity, f"{o}/09_aridity.png",
                         "Aridity index (precipitation / Koeppen threshold; <1 is dry)",
                         "BrBG", "index", vmin=0, vmax=3, mask_ocean=True)
    render.render_scalar(grid, land, hyd.drainage_km2, f"{o}/10_drainage.png",
                         "Drainage area (log scale)", "Blues", "log10 km²",
                         mask_ocean=True, log=True, vmin=2, vmax=7)

    render.render_currents(grid, land, clim, f"{o}/11_ocean_currents.png")
    render.render_civilization(grid, land, civ, hyd,
                                f"{o}/12_civilisation.png", names=named,
                                settlement=settle)

    render.render_season_panel(grid, land, clim, f"{o}/13_seasonal_temperature.png",
                               "temperature", "Seasonal surface temperature",
                               "RdYlBu_r", "°C", -50, 40)
    render.render_season_panel(grid, land, clim, f"{o}/14_seasonal_precipitation.png",
                               "precip_mm", "Seasonal precipitation",
                               "YlGnBu", "mm / year rate", 0, 4000)
    for i, (name, data) in enumerate(clim.seasons.items(), 1):
        render.render_winds(grid, land, name, data, f"{o}/15_winds_{i}_{name}.png")
    tidal_values = hyd.tides.coastal_range_m[
        hyd.tides.coastal_range_m > 0]
    tidal_vmax = max(4.0, float(np.percentile(
        tidal_values, 99))) if tidal_values.size else 4.0
    render.render_scalar(
        grid, land, hyd.tides.coastal_range_m, f"{o}/16_tidal_range.png",
        "Typical coastal tidal range", "viridis", "metres, low to high tide",
        vmin=0, vmax=tidal_vmax)
    render.render_soils(
        grid, cfg, elev, land, hyd, surface, f"{o}/17_soils.png",
        title="Surface geology and soils")
    render.render_scalar(
        grid, land, glacial.intensity, f"{o}/18_glacial_legacy.png",
        "Cold-phase glacial legacy", "Blues",
        "maximum reconstructed ice influence (0 to 1)",
        vmin=0, vmax=1, mask_ocean=True)
    render.render_resources(
        grid, cfg, elev, land, hyd, resources, f"{o}/19_resources.png",
        title="Geological resource prospectivity")
    render.render_landmarks_routes(
        grid, elev, land, civ, hyd, f"{o}/20_landmarks_routes.png",
        names=named, settlement=settle, fantasy=fant)

    plates_meta = []
    deferred_plates = []
    requested_plate_count = 0
    atlas_memory = None
    if atlas_enabled or atlas_region or prepare_deferred_atlas:
        if atlas_enabled or atlas_region:
            step("choosing atlas plates", phase="plates")
        else:
            step("preparing the later publication-atlas plan")
        plates = choose_plates(grid, cfg, land, elev, hyd, civ, fant, settle,
                               named, max_continents=cfg.plate_max_continents,
                               max_regions=cfg.plate_max_regions)
        if atlas_region:
            box = [float(v) for v in atlas_region.split(",")]
            plates = [p for p in plates if p["kind"] == "world"] + [{
                "kind": "region", "file": "custom-region", "title": None,
                "mode": None, "region": (box[0], box[1], box[2], box[3]),
                "width_px": 2600, "why": "window given on the command line",
            }]
        if atlas_region and not atlas_enabled:
            plates = [p for p in plates if p["kind"] != "world"]

        plan = dict(atlas_plan or {})
        requested_label_output = (
            normalise_label_output(plan.get("label_output"))
            if "label_output" in plan else None)
        if requested_label_output:
            plates = [dict(plate, label_output=requested_label_output)
                      for plate in plates]
        if (atlas_enabled or prepare_deferred_atlas) and not atlas_region:
            include = {
                "world": bool(plan.get("include_world", True)),
                "continent": bool(plan.get("include_continents", True)),
                "region": bool(plan.get("include_regions", True)),
            }
            plates = [plate for plate in plates if include.get(plate["kind"], True)]
        requested_plate_count = len(plates)

        # What the atlas will cost, said before the stage rather than after a
        # plate dies in the middle of it. A tester lost a complete 1440x720
        # world this way: forty-three minutes in, the second continent plate
        # asked for 1.89 GiB it could not have and took the run with it.
        allocator_trim()
        atlas_memory = atlas_memory_report(grid, cfg, plates)
        for line in atlas_memory["lines"]:
            step(f"  {line}")

        if prepare_deferred_atlas and not (atlas_enabled or atlas_region):
            deferred_plates = [deferred_plate(plate) for plate in plates]
            step(f"  saved framing for {len(plates)} publication plate"
                 f"{'s' if len(plates) != 1 else ''}; no plate was rendered")
        else:
            pdir = reset_plate_dir(os.path.join(o, "plates"))
            step(f"rendering {len(plates)} plates")
            for i, pl in enumerate(plates):
                if atlas_stop_callback is not None and atlas_stop_callback():
                    deferred_plates.extend(deferred_plate(p) for p in plates[i:])
                    step(f"  atlas paused with {len(plates) - i} plate"
                         f"{'s' if len(plates) - i != 1 else ''} remaining")
                    break
                # Announce the plate before drawing it, not after: each one
                # takes a minute or more, and a bar that only moves on
                # completion looks stalled for the whole expensive unit.
                prog.sub(i, len(plates),
                         f"plate {i + 1} of {len(plates)}, "
                         f"{plate_progress_label(pl)}")
                paths = plate_output_paths(pl, pdir)
                path = paths["named"] or paths["unlabelled"]
                companion_path = (paths["unlabelled"]
                                  if paths["named"] else None)

                def plate_progress(fraction, stage_label, i=i, pl=pl):
                    # The bar moves inside the plate, stage by stage, so a
                    # slow machine can be told apart from a stuck one.
                    prog.sub(i + fraction, len(plates),
                             f"plate {i + 1} of {len(plates)}, "
                             f"{plate_progress_label(pl)} — {stage_label}")

                try:
                    atlas.render_atlas(
                        grid, cfg, elev, land, hyd, biome_id, canopy, path,
                        civ=civ, fantasy=fant, settle=settle, tec=tec,
                        names=named, region=pl["region"],
                        width_px=pl["width_px"], title=pl["title"],
                        mode=pl["mode"], seed=cfg.seed,
                        label_mode="full" if paths["named"] else "none",
                        companion_path=companion_path,
                        progress=plate_progress)
                except MemoryError as exc:
                    # One plate, not the whole generation. The world is
                    # finished and saved; this sheet is marked for a later,
                    # smaller retry.
                    note = out_of_memory_note(exc)
                    step(f"  {pl['kind']:<9} {pl['file']} deferred — {note}")
                    deferred_plates.append(deferred_plate(pl, note))
                    prog.sub(
                        i + 1, len(plates),
                        f"deferred plate {i + 1} of {len(plates)}: "
                        f"{pl['file'][3:]}")
                    continue
                records = plate_variant_records(
                    pl, o, paths["named"], atlas.PLATE_AUDITS,
                    paths["unlabelled"])
                plates_meta.extend(records)
                variants = " + no labels" if len(records) == 2 else ""
                step(f"  {pl['kind']:<9} {pl['file']}{variants}")
                timing = stage_summary(atlas.PLATE_AUDITS.get(str(path)))
                if timing:
                    step(f"    drawn in {timing}")
                prog.sub(i + 1, len(plates),
                         f"completed plate {i + 1} of {len(plates)}: "
                         f"{plate_progress_label(pl)}")
                if (atlas_stop_callback is not None and atlas_stop_callback()
                        and i + 1 < len(plates)):
                    deferred_plates.extend(
                        deferred_plate(p) for p in plates[i + 1:])
                    step(f"  atlas paused with {len(plates) - i - 1} plate"
                         f"{'s' if len(plates) - i - 1 != 1 else ''} remaining")
                    break

    # ---- 7. dossier, lore + data --------------------------------------
    step("measuring world and writing dossier", phase="dossier")
    stats = write_worldbook(grid, cfg, tec, clim, hyd, civ, elev, land,
                            biome_id, canopy, aridity, f"{o}/WORLDBOOK.md",
                            fantasy=fant, settle=settle, names=named)
    stats["ridge_skeleton"] = ridge_analysis["report"]
    stats["frame"] = frame_record
    stats["names"] = named
    stats["name_registry"] = name_registry
    stats["atlas_plates"] = plates_meta
    stats["atlas_render"] = {
        "quality": str((atlas_plan or {}).get("quality") or "publication"),
        "requested": bool(atlas_enabled or atlas_region),
        "available_later": bool(
            prepare_deferred_atlas and not (atlas_enabled or atlas_region)),
        "selection": {
            "include_world": bool((atlas_plan or {}).get("include_world", True)),
            "include_continents": bool((atlas_plan or {}).get(
                "include_continents", True)),
            "include_regions": bool((atlas_plan or {}).get("include_regions", True)),
            "label_output": (
                normalise_label_output((atlas_plan or {}).get("label_output"))
                if "label_output" in (atlas_plan or {}) else "mixed"),
        },
        "requested_count": requested_plate_count,
        "completed_count": simulated_plate_count(plates_meta),
        "output_count": len(plates_meta),
        # Already reduced to the record that can rebuild each plate, including
        # why it was left — a pause and an out-of-memory plate are both
        # "deferred", and the author should be able to tell them apart.
        "deferred": list(deferred_plates),
        "complete": not deferred_plates,
        "memory": atlas_memory,
        "label_profile": str(getattr(cfg, "atlas_label_profile", "balanced")),
        "lake_display_profile": str(getattr(
            cfg, "lake_display_profile", "balanced")),
    }
    from world.lake_display import select_lakes_for_display
    stats["lake_display"] = select_lakes_for_display(
        grid, hyd, names=named,
        profile=getattr(cfg, "lake_display_profile", "balanced")).provenance
    stats["generation_intent"] = {
        "magic_source": cfg.magic_source,
        "magic_cost": cfg.magic_cost,
        "name_max_syllables": cfg.name_max_syllables,
        "name_apostrophe_policy": cfg.name_apostrophe_policy,
        "language_families": named.get("language_intent"),
    }
    stats["surface_geology"] = surface.summary
    from world.manifest import atomic_write_json as _write_json
    _physiography_report = {key: value for key, value
                            in physiography.items() if key != "region_map"}
    _write_json(f"{o}/physiography.json", _physiography_report)
    _aquifer_report = {key: value for key, value in aquifers.items()
                       if key not in ("aquifer_map", "depth_to_water_m",
                                      "saturated_thickness_m",
                                      "productivity_field")}
    _write_json(f"{o}/aquifers.json", _aquifer_report)
    from world.domestication import summarise as _summarise_domestication
    _domestication_report = _summarise_domestication(domestication)
    _domestication_report["influenced_hearths"] = bool(
        cfg.use_domestication_hearths)
    _write_json(f"{o}/domestication.json", _domestication_report)

    # User extensions, if any. They read the finished world and return data;
    # a broken one is reported and stepped over rather than failing the run.
    if getattr(cfg, "extensions_enabled", False):
        from world import paths as _paths
        from world.extensions import (ExtensionContext, collect_findings,
                                      collect_lines, discover, summarise)
        _ext = discover(str(_paths.data_root()), str(_paths.worlds_root()),
                        enabled=True)
        _context = ExtensionContext(
            o, os.path.basename(os.path.realpath(o)), config=cfg,
            fields={"elevation": elev, "land": land, "biome_id": biome_id,
                    "temp_annual": clim.temp_annual,
                    "precip_annual": clim.precip_annual},
            summary=stats)
        _lines = collect_lines(_ext, _context)
        _findings = collect_findings(_ext, _context)
        stats["extensions"] = {
            **summarise(_ext),
            "dossier_lines": _lines["lines"],
            "findings": _findings["findings"],
            "failures": _lines["failures"] + _findings["failures"],
        }
        if _ext["loaded"]:
            step(f"  {len(_ext['loaded'])} extension(s) contributed "
                 f"{len(_lines['lines'])} note(s)")
        for _failure in stats["extensions"]["failures"]:
            step(f"  extension {_failure['extension']} failed "
                 f"{_failure['hook']}: {_failure['error']}")
    stats["domestication"] = {key: value for key, value
                              in _domestication_report.items()
                              if key not in ("centres", "crops")}
    if _brief_report is not None:
        stats["nation_brief"] = {"counts": _brief_report["counts"],
                                 "settled": _brief_report["settled"],
                                 "realms_described": len(
                                     _nation_brief["realms"])}
    # Declared, not silent: a reader should never mistake a drawn shoreline
    # for a resolved one.
    from world.subcell import describe as _describe_detail
    _detail_note = _describe_detail(
        getattr(cfg, "data_map_detail_scale", 1),
        getattr(cfg, "data_map_coast_detail", 0.0))
    if _detail_note:
        stats["data_map_detail"] = {
            "scale": int(cfg.data_map_detail_scale),
            "coast_detail": float(cfg.data_map_coast_detail),
            "note": _detail_note,
        }
    stats["aquifers"] = {key: value for key, value in _aquifer_report.items()
                         if key != "aquifers"}
    stats["physiography"] = {key: value for key, value
                             in _physiography_report.items()
                             if key != "regions"}
    stats["igneous_provinces"] = [
        {key: value for key, value in province.items() if key != "xyz"}
        for province in getattr(tec, "igneous_provinces", [])
    ]
    stats["glacial_history"] = glacial.summary
    if climate_zone_report:
        stats["climate_zones"] = climate_zone_report
    stats["geological_resources"] = resources.summary
    from world.tectonic_provenance import write_tectonic_provenance
    stats["tectonic_provenance"] = write_tectonic_provenance(
        o, grid, tec, elev, land)
    if terrain_import is not None:
        stats["terrain_import"] = terrain_import.report
    from world.orbit import write_orbital_provenance
    stats["orbital_forcing"] = write_orbital_provenance(
        o, clim, hyd.tides)
    from world.moisture import write_moisture_provenance
    stats["moisture_provenance"] = write_moisture_provenance(o, clim)
    if foundation_manifest is not None:
        stats["geologic_foundation"] = {
            "selected_age_myr": tec.foundation_selected_age_myr,
            "source_seed": foundation_manifest.get("seed"),
            "phase": foundation_manifest.get("phase"),
            "plate_count": len(tec.plates),
            "sutured_plate_group_count": int(len(np.unique(
                tec.foundation_plate_group_id))),
            "manifest": "geologic_foundation.json",
            "data": "geologic_foundation.npz",
        }

    # Turn silent model anomalies into inspectable evidence before lore treats
    # the result as canon. Studio can jump from every located finding to the
    # relevant map layer and cell.
    from world.health import write_simulation_health
    stats["simulation_health"] = write_simulation_health(
        o, grid, cfg, elevation=elev, land=land, climate=clim,
        hydrology=hyd, civilization=civ, settlement=settle,
        biome_id=biome_id, tectonics=tec,
        tectonic_provenance=stats["tectonic_provenance"],
    )

    step("measuring realm and natural-region overlap", phase="handbooks")
    from world.handbook import (build_handbooks, measure_natural_region_links,
                                measure_realm_geography)
    stats["realm_geography"] = measure_realm_geography(
        grid, land, elev, hyd, civ, settle, fant, biome_id, named,
        physiographic_region=physiography["region_map"],
        physiographic_regions=physiography["regions"])
    stats["natural_region_links"] = measure_natural_region_links(
        physiography["region_map"], physiography["regions"],
        stats["realm_geography"], stats.get("cradles") or [],
        stats.get("secondary_centres") or [])

    step("forging world lore, geopolitics, history, and Obsidian vault",
         phase="lore")
    from world.lore import LoreForge
    from world.codex import build_codex_vault
    from world.lore_override import (get_lore_overrides, apply_lore_overrides,
                                     save_generated_lore)
    lore_forge = LoreForge(story_seed, named, civ, hyd, fant, settle, stats)
    generated_lore = lore_forge.generate_all_lore()
    save_generated_lore(o, generated_lore, generated_names=generated_names,
                        names_used=named)
    # The author's text edits survive every regeneration.
    lore_data = apply_lore_overrides(generated_lore, get_lore_overrides(cfg.out_dir),
                                     names=named)
    stats["lore"] = lore_data

    # Every capital and seat gets a drawn plan, read from the ground it
    # stands on and the government it answers to. Drawn before the Codex so
    # the city pages can point at their sheets.
    step("drawing city plans")
    from world.city_plans import build_city_plans, fields_from_objects
    stats["city_plans"] = build_city_plans(
        o, names=named, cradles=list(stats.get("cradles") or civ.cradles),
        secondary=list(stats.get("secondary_centres") or civ.secondary),
        realms=list(lore_data.get("realms") or []),
        fields=fields_from_objects(land, elev, hyd, canopy, settle, radius_km=cfg.radius_km), seed=story_seed)
    build_codex_vault(o, lore_data, stats)

    step("writing novel handbooks", phase="handbooks")
    build_handbooks(o, lore_data, stats)

    step("rendering visual styles and vector exports",
         phase="styles")
    from world.styles import STYLE_RENDERERS, PreparedStyleFields
    from world.export import export_vector_bundle
    styles_dir = os.path.join(o, "styles")
    os.makedirs(styles_dir, exist_ok=True)
    prepared_styles = PreparedStyleFields()
    for skey, (sname, renderer) in STYLE_RENDERERS.items():
        step(f"rendering visual style: {sname}")
        try:
            sim = renderer(grid, elev, land, hyd, names=named, width_px=1440,
                           biome_id=biome_id, canopy=canopy, fantasy=fant,
                           settle=settle, _prepared=prepared_styles)
            sim.save(os.path.join(styles_dir, f"style_{skey}.png"))
        except Exception as e:
            print(f"Warning: Failed to render style {skey}: {e}")
    del prepared_styles
    step("writing vector exports")
    try:
        export_vector_bundle(o, grid, land, hyd, civ, fant, settle, named,
                             elevation=elev)
    except Exception as e:
        print(f"Warning: Failed to export vector bundle: {e}")
    from world.hydrology_export import write_hydrology_graph
    write_hydrology_graph(o, hyd)

    if cfg.save_npz:
        step("writing numerical archive")
        from world.moisture import moisture_export_fields
        from world.ridge_skeleton import ridge_export_fields
        geologic_arrays = {}
        if tec.foundation is not None:
            geologic_arrays = {
                "geologic_terrane_id": tec.foundation_terrane_id,
                "geologic_crust_age_myr": tec.foundation_crust_age_myr,
                "geologic_crust_thickness_km": tec.foundation_crust_thickness_km,
                "geologic_foundation_age_myr": np.array(
                    [tec.foundation_selected_age_myr], dtype=np.float32),
            }
        from world.manifest import atomic_savez_compressed
        atomic_savez_compressed(
            f"{o}/world_data.npz",
            elevation=elev.astype(np.float32),
            land=land,
            plate_id=tec.plate_id.astype(np.int16),
            boundary_type=tec.btype,
            boundary_intensity=tec.b_intensity.astype(np.float32),
            plate_velocity_east=tec.vel_e.astype(np.float32),
            plate_velocity_north=tec.vel_n.astype(np.float32),
            continental_crust=tec.continental_mask,
            temp_annual=clim.temp_annual.astype(np.float32),
            temp_warmest=clim.temp_warmest.astype(np.float32),
            temp_coldest=clim.temp_coldest.astype(np.float32),
            precip_annual=clim.precip_annual.astype(np.float32),
            **moisture_export_fields(clim),
            **ridge_export_fields(ridge_analysis),
            wind_u=clim.wind_u_annual.astype(np.float32),
            wind_v=clim.wind_v_annual.astype(np.float32),
            current_u=clim.current_u.astype(np.float32),
            current_v=clim.current_v.astype(np.float32),
            sst_anomaly=clim.sst_anomaly.astype(np.float32),
            **hyd.export_fields(),
            tidal_range_m=hyd.tides.tidal_range_m,
            coastal_tidal_range_m=hyd.tides.coastal_range_m,
            intertidal_fraction=hyd.tides.intertidal_fraction,
            orbital_obliquity_deg=np.array(
                [clim.orbital_state["obliquity_deg"]], dtype=np.float32),
            orbital_eccentricity=np.array(
                [clim.orbital_state["eccentricity"]], dtype=np.float32),
            orbital_precession_deg=np.array(
                [clim.orbital_state["precession_deg"]], dtype=np.float32),
            orbital_distance_au=np.array(
                [clim.orbital_state["semi_major_axis_au"]], dtype=np.float32),
            annual_mean_stellar_flux_wm2=np.array([
                clim.orbital_state["annual_mean_stellar_flux_wm2"]],
                dtype=np.float32),
            ice_fraction=clim.ice_fraction.astype(np.float32),
            biome_id=biome_id,
            canopy=canopy.astype(np.float32),
            aridity=aridity.astype(np.float32),
            **_seasonal_climate_frames(clim),
            physiographic_region=physiography["region_map"].astype(np.int16),
            aquifer_id=aquifers["aquifer_map"].astype(np.int16),
            farming_potential=domestication["farming_potential"].astype(np.float32),
            farming_origin=domestication["farming_origin"].astype(np.int16),
            wild_crop_count=domestication["stand_count"].astype(np.int16),
            depth_to_water_m=aquifers["depth_to_water_m"].astype(np.float32),
            aquifer_thickness_m=aquifers["saturated_thickness_m"].astype(np.float32),
            bedrock_id=surface.bedrock_id,
            soil_id=surface.soil_id,
            soil_depth_m=surface.soil_depth_m.astype(np.float32),
            soil_fertility=surface.fertility.astype(np.float32),
            soil_rockiness=surface.rockiness.astype(np.float32),
            soil_drainage=surface.drainage.astype(np.float32),
            soil_organic_carbon=surface.organic_carbon.astype(np.float32),
            surface_crust_age_myr=surface.crust_age_myr.astype(np.float32),
            igneous_province_intensity=np.asarray(
                getattr(tec, 'igneous_province_intensity',
                        np.zeros_like(elev)), dtype=np.float32),
            glacial_intensity=glacial.intensity.astype(np.float32),
            glacial_maximum_ice_thickness_m=(
                glacial.maximum_ice_thickness_m.astype(np.float32)),
            glacial_ice_flux=glacial.ice_flux.astype(np.float32),
            glacial_erosion_m=glacial.erosion_m.astype(np.float32),
            glacial_deposition_m=glacial.deposition_m.astype(np.float32),
            glacial_lake_potential=glacial.lake_potential.astype(np.float32),
            glacial_lake_density_per_10000_km2=(
                glacial.lake_density_per_10000_km2.astype(np.float32)),
            resource_primary_id=resources.primary_id.astype(np.int16),
            resource_prospectivity=resources.prospectivity.astype(np.float32),
            resource_diversity=resources.diversity.astype(np.int16),
            resource_development_potential=(
                resources.development_potential.astype(np.float32)),
            resource_hydrocarbons=resources.hydrocarbons_potential.astype(np.float32),
            resource_coal=resources.coal_potential.astype(np.float32),
            resource_iron=resources.iron_potential.astype(np.float32),
            resource_banded_iron=resources.banded_iron_potential.astype(np.float32),
            resource_copper=resources.copper_potential.astype(np.float32),
            resource_precious=resources.precious_potential.astype(np.float32),
            resource_evaporites=resources.evaporites_potential.astype(np.float32),
            resource_strategic=resources.strategic_potential.astype(np.float32),
            resource_geothermal=resources.geothermal_potential.astype(np.float32),
            suitability=civ.suitability.astype(np.float32),
            realm=settle.realm,
            fantasy_id=(fant.id_map if fant is not None else np.zeros_like(biome_id)),
            fantasy_intensity=(fant.intensity.astype(np.float32) if fant is not None
                               else np.zeros(biome_id.shape, np.float32)),
            **geologic_arrays,
        )
    # The exact configuration this world was built from, next to the world.
    #
    # Without it a saved world cannot be reproduced or diagnosed. A world
    # generated from the studio's settings tab carried no record of the
    # settings at all, so when one of them turned out to have four inland
    # canals through its continents there was no way to tell whether the code
    # or the settings had produced them -- neither the shipped preset nor the
    # commit before it rebuilt that coastline, and the answer was simply lost.
    from world.manifest import atomic_write_json
    from world.config import write_world_config
    # Stamped with the schema, so a later CartoVox can say exactly which
    # settings it had to fill in.
    local_paths = {}
    if foundation_manifest is not None:
        local_paths["geologic_foundation_path"] = "geologic_foundation.json"
    if tec.intent is not None:
        # Point at the copy beside the world, so re-simulating rebuilds the
        # same planet even if the original intent file has since moved.
        local_paths["tectonic_intent_path"] = "tectonic_intent.json"
    if terrain_import is not None:
        local_paths["terrain_heightmap_path"] = terrain_import.local_source
    write_world_config(o, cfg, **local_paths)

    if cfg.save_json:
        stats["build_timings"] = build_timings(cfg.width, cfg.height)
        atomic_write_json(f"{o}/world_summary.json", stats)

    # Snapshot for continuity diffing: the next sculpt can be explained.
    from world.diff import snapshot_world
    try:
        snapshot_world(o, stats=stats, label="generation")
    except Exception as e:
        print(f"Warning: snapshot failed: {e}")

    prog.finish()
    if prepare_deferred_atlas and deferred_plates and not plates_meta:
        completion = ("maps, dossier, lore vault and data; publication-atlas "
                      "framing saved for later")
    elif deferred_plates:
        completion = ("maps, a partial illustrated atlas, dossier, lore vault and data "
                      f"({len(deferred_plates)} plates deferred)")
    elif plates_meta:
        completion = "maps, illustrated atlas, dossier, lore vault and data"
    elif atlas_enabled or atlas_region:
        completion = "maps, dossier, lore vault and data (no atlas sheet types selected)"
    else:
        completion = "maps, dossier, lore vault and data (illustrated atlas skipped)"
    step(f"done — {completion} all in {o}/")

    # What this build actually took, so the review step can estimate the next
    # one from this machine rather than from a number somebody else measured.
    # Best-effort on purpose: losing a timing record must never lose a world
    # that has just finished being built.
    _seconds = time.time() - t_start
    stats["build_seconds"] = round(_seconds, 1)
    try:
        from world.build_history import record as record_build, directory_size
        from world.generation_quality import tier_for_grid
        _atlas_requested = bool(atlas_enabled or atlas_region)
        _atlas_selection = {
            "world": bool((atlas_plan or {}).get("include_world", True)),
            "continents": bool((atlas_plan or {}).get(
                "include_continents", True)),
            "regions": bool((atlas_plan or {}).get("include_regions", True)),
        }
        record_build(_seconds,
                     phases=(stats.get("build_timings") or {}).get("phases"),
                     tier=tier_for_grid(cfg.width),
                     atlas=_atlas_requested,
                     width=int(cfg.width), height=int(cfg.height),
                     samples_per_year=int(
                         getattr(cfg, "climate_samples_per_year", 4)),
                     atlas_quality=str(
                         (atlas_plan or {}).get("quality") or "publication"),
                     atlas_supersample=int(getattr(cfg, "atlas_supersample", 1)),
                     label_output=(
                         normalise_label_output(
                             (atlas_plan or {}).get("label_output"))
                         if "label_output" in (atlas_plan or {}) else "mixed"),
                     sheet_types=[name for name, selected in
                                  _atlas_selection.items() if selected]
                     if _atlas_requested else [],
                     requested_plate_count=int(requested_plate_count),
                     completed_plate_count=int(simulated_plate_count(plates_meta)),
                     render_bundles=["maps", "vectors", "record", "writing"]
                     + (["atlas"] if _atlas_requested else []),
                     atlas_source=os.path.exists(
                         os.path.join(o, "atlas_source.json")),
                     output_bytes=directory_size(o))
    except Exception as exc:                      # noqa: BLE001 - never fatal
        print(f"Warning: could not record build time: {exc}")
    return stats


def main():
    ap = argparse.ArgumentParser(
        description="Generate a physically-derived fantasy world.")
    ap.add_argument("--seed", type=int, default=None)
    ap.add_argument("--quick", action="store_true", help="half resolution")
    ap.add_argument("--out", default=None, help="output directory")
    ap.add_argument("--heightmap", default=None,
                    help="PNG/JPEG/TIFF luminance heightfield or .npy elevations in metres")
    ap.add_argument("--set", action="append", default=[], metavar="KEY=VALUE",
                    dest="overrides",
                    help="override any config field; repeatable")
    ap.add_argument("--list-config", action="store_true",
                    help="print every config field and exit")
    ap.add_argument("--atlas", action="store_true",
                    help="render the full illustrated atlas: world, continent "
                         "and regional plates, framed automatically")
    ap.add_argument("--prepare-atlas-source", action="store_true",
                    help="save the deferred-atlas source alongside the world so "
                         "illustrated plates can be drawn later without "
                         "re-simulating. Studio does this for you; it is opt-in "
                         "here because it adds roughly a quarter to the size of "
                         "a world you may only be sketching. Implied by --atlas")
    ap.add_argument("--atlas-region", default=None,
                    metavar="LAT0,LAT1,LON0,LON1",
                    help="render an illustrated regional map of this window")
    ap.add_argument("--mercator", action="store_true",
                    help="also export clean relief and biome maps in Web Mercator")
    args = ap.parse_args()

    from world.allocator import install as install_allocator
    allocator = install_allocator()
    if allocator.get("active"):
        print(f"numpy buffer cache: {allocator['reason']}", flush=True)

    cfg = CONFIG
    if args.seed is not None:
        cfg = dataclasses.replace(cfg, seed=args.seed)
    if args.quick:
        cfg = dataclasses.replace(cfg, width=cfg.width // 2, height=cfg.height // 2,
                                  moisture_iterations=140, current_iterations=500)
    if args.out:
        cfg = dataclasses.replace(cfg, out_dir=args.out)
    if args.heightmap:
        cfg = dataclasses.replace(
            cfg, terrain_heightmap_path=os.path.abspath(args.heightmap))
    cfg = apply_overrides(cfg, args.overrides)

    if args.list_config:
        list_config(cfg)
        return

    build_world(cfg, atlas_enabled=args.atlas, atlas_region=args.atlas_region,
                prepare_deferred_atlas=args.prepare_atlas_source)
    if args.mercator:
        from world.projection import export_mercator_bundle
        manifest = export_mercator_bundle(cfg.out_dir)
        print(f"mercator: wrote {len(manifest['products'])} map(s) to "
              f"{os.path.join(cfg.out_dir, 'projections', 'mercator')}/")


if __name__ == "__main__":
    main()
