"""Persist the light object graph required to finish atlas plates later."""

from __future__ import annotations

import json
import os
from types import SimpleNamespace
from typing import Any, Callable, Mapping, Sequence

import numpy as np

from . import atlas
from .atlas_stages import stage_summary
from .ui_text import Joined, Text
from .config import CONFIG, apply_dict_overrides
from .manifest import atomic_write_json, read_json
from .plate_memory import deferred_plate, out_of_memory_note, saved_plate_width
from .allocator import trim as allocator_trim, allocation_scope
from .plates import (WORLD_PLATE_FILENAME, WORLD_UNLABELLED_FILENAME, choose_plates,
                     normalise_label_output, plate_output_paths,
                     plate_progress_label, plate_variant_records,
                     region_framing, region_framing_choice,
                     simulated_plate_count, subject_mask)
from .grid_for import grid_for
from .sheet_files import drop_png_twin, find_sheet
from .windows_safe import replace_file
from .atlas_subjects import slot as _subject_slot, subject_record


SOURCE_FILE = "atlas_source.json"


def _render_published(*args, expected, world_dir, **kwargs):
    """A failed drawing never truncates a finished sheet."""
    import tempfile
    from .atlas_freshness import sources, AtlasSourceChanged
    output = args[7]
    companion = kwargs.get('companion_path')
    with tempfile.TemporaryDirectory(prefix='.atlas-draw-', dir=world_dir) as directory:
        temporary = os.path.join(directory, os.path.basename(output))
        temporary_companion = os.path.join(directory, os.path.basename(companion)) if companion else None
        atlas.render_atlas(*args[:7], temporary, *args[8:],
                           **dict(kwargs, companion_path=temporary_companion))
        if sources(world_dir) != expected:
            raise AtlasSourceChanged('The world changed while drawing labels. Retry from the current saved world; previous sheets were kept.')
        if not os.path.isfile(temporary) or (temporary_companion and not os.path.isfile(temporary_companion)):
            raise FileNotFoundError('The renderer did not finish the requested sheet files; previous sheets were kept.')
        for temporary_path, target in ((temporary, output), (temporary_companion, companion)):
            if temporary_path and os.path.isfile(temporary_path):
                replace_file(temporary_path, target)
                drop_png_twin(target)
                audit = atlas.PLATE_AUDITS.get(temporary_path)
                if audit is not None:
                    atlas.PLATE_AUDITS[target] = audit


def _cached_plate(*args, cache, plate, quality, **kwargs):
    """A previous revision's plate may still match this frame and lettering.

    Only ever promote our own checked output paths, never paths from the
    cache. A missing, partial or modified pair is redrawn together.
    """
    if cache is None:
        return _render_published(*args, **kwargs)
    from .publication import _safe_path

    paths = [path for path in (args[7], kwargs.get('companion_path')) if path]
    files = [os.path.relpath(path, cache.root).replace(os.sep, '/') for path in paths]
    retired = ['plates/retired/' + os.path.basename(path) for path in paths]
    for name in files + retired:
        _safe_path(cache.root, name)
    product = files[0]
    key = cache.key((kwargs['expected'], plate, quality, kwargs.get('subject')))
    row = cache.old.get(product)
    if isinstance(row, dict) and isinstance(row.get('files'), dict):
        # Retirement moves a live pair together; check its *current* bytes.
        if set(row['files']) == set(files):
            cache.old[product] = dict(row, files={old: row['files'][new]
                                                  for old, new in zip(retired, files)})
        if cache.can_keep(product, key, retired):
            for old, path in zip(retired, paths):
                replace_file(str(cache.root / old), path)
                drop_png_twin(path)
                if audit := (row.get('audits') or {}).get(os.path.basename(path)):
                    atlas.PLATE_AUDITS[path] = audit
        else:
            _render_published(*args, **kwargs)
    else:
        _render_published(*args, **kwargs)
    cache.record(product, key, files)
    if product in cache.next:
        cache.next[product]['audits'] = {
            os.path.basename(path): _plain(atlas.PLATE_AUDITS[path])
            for path in paths if path in atlas.PLATE_AUDITS}
    cache.save()


def _plain(value: Any) -> Any:
    if isinstance(value, np.ndarray):
        return value.tolist()
    if isinstance(value, np.generic):
        return value.item()
    if isinstance(value, Mapping):
        return {str(key): _plain(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_plain(item) for item in value]
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    return str(value)


def _route_extras(settlement: Any) -> dict:
    """Road kinds and railways, saved only where a world has them, so a world
    without them saves exactly what it always has (world/route_kinds.py)."""
    out = {}
    classes = list(getattr(settlement, "road_class", []) or [])
    kinds = list(getattr(settlement, "road_kind", []) or [])
    if kinds and len(kinds) == len(classes) and any(
            kind != cls for kind, cls in zip(kinds, classes)):
        out["road_kind"] = _plain(kinds)
    if getattr(settlement, "railways", None):
        for key in ("railways", "railway_class", "railway_ends", "railway_drawn",
                    "railway_names"):
            out[key] = _plain(getattr(settlement, key, []) or [])
    if getattr(settlement, "river_services", None):
        for key in ("river_services", "river_service_class", "river_service_ends",
                    "river_service_drawn", "river_service_names",
                    "river_service_reaches", "river_service_direction"):
            out[key] = _plain(getattr(settlement, key, []) or [])
    return out


def write_atlas_source(world_dir: str, hydrology: Any, civilization: Any,
                       settlement: Any, fantasy: Any) -> str:
    """Save non-raster linework and point records used by atlas rendering."""
    lake_nodes = []
    for node in getattr(hydrology, "lake_nodes", []) or []:
        lake_nodes.append({
            "id": int(getattr(node, "id", -1)),
            "regime": str(getattr(node, "regime", "unknown")),
            "hydrologically_open": bool(getattr(
                node, "hydrologically_open", False)),
            "area_km2": float(getattr(node, "area_km2", 0.0)),
            "maximum_depth_m": float(getattr(
                node, "maximum_depth_m", 0.0)),
            "outlet_cell": int(getattr(node, "outlet_cell", -1)),
            "residence_time_years": float(getattr(
                node, "residence_time_years", 0.0)),
        })
    payload = {
        "schema_version": 2,
        "hydrology": {
            # A reach's lake crossing is drawn again with its course when
            # the source is read (``_recourse_reaches``).
            "river_reaches": _plain([
                {key: item for key, item in reach.items() if key != "lake_crossing_xy"}
                for reach in getattr(hydrology, "river_reaches", []) or []]),
            "deltas": _plain(getattr(hydrology, "deltas", []) or []),
            "lake_nodes": lake_nodes,
        },
        "civilization": {
            "cradles": _plain(getattr(civilization, "cradles", []) or []),
            "secondary": _plain(getattr(civilization, "secondary", []) or []),
            "towns": _plain(getattr(civilization, "towns", []) or []),
        },
        "settlement": {
            "roads": _plain(getattr(settlement, "roads", []) or []),
            "road_class": _plain(getattr(settlement, "road_class", []) or []),
            "road_ends": _plain(getattr(settlement, "road_ends", []) or []),
            # Per road: the author edit a drawn road came from, and its name.
            "road_drawn": _plain(getattr(settlement, "road_drawn", []) or []),
            "road_names": _plain(getattr(settlement, "road_names", []) or []),
            "sea_lanes": _plain(getattr(settlement, "sea_lanes", []) or []),
            "sea_lane_drawn": _plain(getattr(settlement, "sea_lane_drawn", []) or []),
            "sea_lane_names": _plain(getattr(settlement, "sea_lane_names", []) or []),
            "sea_lane_ends": _plain(getattr(settlement, "sea_lane_ends", []) or []),
            "sea_lane_roles": _plain(getattr(
                settlement, "sea_lane_roles", []) or []),
            "forts": _plain(getattr(settlement, "forts", []) or []),
            **_route_extras(settlement),
        },
        "fantasy": {
            "regions": _plain(getattr(fantasy, "regions", []) or []) if fantasy else [],
            "leylines": _plain(getattr(fantasy, "leylines", []) or []) if fantasy else [],
        },
    }
    path = os.path.join(world_dir, SOURCE_FILE)
    atomic_write_json(path, payload, compact=True)
    return path


def _records(rows: list[dict]) -> list[dict]:
    converted = []
    for row in rows or []:
        item = dict(row)
        for key in ("path", "geometry_xy"):
            if key in item:
                item[key] = np.asarray(item[key])
        converted.append(item)
    return converted


def _kept_reach_courses(reaches: list[dict], grid, world_dir: str) -> bool:
    """Give ``reaches`` the courses the world's maps keep, where every one was
    drawn from the same cells, values and neighbours; whether they were.

    The first open after a build or an edit draws the relief and biome
    sheets, and each drew every river of the world again beside the World map,
    4 s of one core apiece on a Quick world."""
    from .hydrology_export import drawn_values
    from .upsample import SIDE_CHANNELS, saved_river_reaches

    def read_from(row):
        return (int(row["id"]), drawn_values(row), str(row.get("morphology", "unknown")),
                int(row.get("downstream_reach", -1)),
                [int(value) for value in row.get("upstream_reaches") or []])

    try:
        kept = saved_river_reaches(world_dir, grid, as_lists=False)[:len(reaches)]
        if len(kept) != len(reaches) or not all(
                read_from(row) == read_from(other) and np.array_equal(row["path"], other["path"])
                for row, other in zip(reaches, kept)):
            return False
    except (OSError, ValueError, KeyError, TypeError):
        return False
    for row, other in zip(reaches, kept):
        for name in ("geometry_xy", "geometry_terrain_fallback",
                     "geometry_terrain_fallback_legs", "lake_crossing_xy",
                     *SIDE_CHANNELS):
            if name in other:
                value = other[name]
                row[name] = (value.copy() if isinstance(value, np.ndarray) else
                             [line.copy() for line in value] if isinstance(value, list)
                             else value)
    return True


def _recourse_reaches(reaches: list[dict], grid, land, hydrology,
                      world_dir: str | None = None) -> list[dict]:
    """Saved reaches take the current river-course model when their cells are kept."""
    from .river_course import courses_for_reaches
    if not reaches or not all(row.get("path") is not None for row in reaches):
        return reaches
    if world_dir is not None and _kept_reach_courses(reaches, grid, world_dir):
        return reaches
    water = np.asarray(getattr(hydrology, "lake", np.zeros(land.shape)), dtype=bool) \
        | np.asarray(getattr(hydrology, "salt_pan", np.zeros(land.shape)), dtype=bool)
    courses_for_reaches(
        reaches, int(grid.w), int(grid.h), land=np.asarray(land, dtype=bool), water=water,
        elevation=getattr(hydrology, "elev", None), lake=getattr(hydrology, "lake", None),
        flow_angle=getattr(hydrology, "flow_angle_rad", None),
        dlon_km=getattr(grid, "dlon_km", None), dlat_km=float(getattr(grid, "dlat_km", 1.0)),
        meander_scale=float(getattr(hydrology, "channel_meander_scale", 1.0)),
        seed=int(getattr(hydrology, "seed", 0) or 0),
        receiver=getattr(hydrology, "channel_receiver", None))
    return reaches


def _saved_atlas_inputs(world_dir: str, quality: str = "") -> dict:
    """Rebuild the light renderer object graph from authoritative saved data."""
    summary = read_json(os.path.join(world_dir, "world_summary.json"), {}) or {}
    source = read_json(os.path.join(world_dir, SOURCE_FILE), {}) or {}
    if not source:
        raise FileNotFoundError(
            "This world predates deferred-atlas sources; re-simulate it once "
            "to enable later plate rendering")
    config = read_json(os.path.join(world_dir, "world_config.json"), {}) or {}
    cfg = apply_dict_overrides(CONFIG, config)
    from dataclasses import replace
    cfg = replace(cfg, out_dir=world_dir)
    from world.generation_quality import apply_atlas_finish
    cfg = apply_atlas_finish(cfg, quality)
    data_path = os.path.join(world_dir, "world_data.npz")
    if not os.path.isfile(data_path):
        raise FileNotFoundError("This world has no saved numerical fields")

    with np.load(data_path, allow_pickle=False) as saved:
        land = np.asarray(saved["land"], dtype=bool)
        height, width = land.shape
        grid = grid_for(config, width, height, float(config.get("radius_km", cfg.radius_km)))
        hyd_source = source.get("hydrology") or {}
        hydrology = SimpleNamespace(
            elev=np.asarray(saved["elevation"], dtype=np.float32),
            channel_meander_scale=float(cfg.channel_meander_scale), seed=int(cfg.seed),
            flow_angle_rad=(np.asarray(saved["flow_angle_rad"], dtype=np.float32)
                            if "flow_angle_rad" in saved.files else None),
            is_river=np.asarray(saved["is_river"], dtype=bool),
            drainage_km2=np.asarray(saved["drainage_km2"], dtype=float),
            lake=np.asarray(saved["lake"], dtype=bool),
            salt_pan=np.asarray(saved["salt_pan"], dtype=bool),
            lake_id=(np.asarray(saved["lake_id"], dtype=np.int32)
                     if "lake_id" in saved.files else None),
            lake_regime_id=(np.asarray(saved["lake_regime_id"], dtype=np.int8)
                            if "lake_regime_id" in saved.files else None),
            lake_depth_m=(np.asarray(saved["lake_depth_m"], dtype=float)
                          if "lake_depth_m" in saved.files else None),
            lake_outlet=(np.asarray(saved["lake_outlet"], dtype=bool)
                         if "lake_outlet" in saved.files else None),
            channel_receiver=(np.asarray(saved["channel_receiver"], dtype=np.int64)
                              if "channel_receiver" in saved.files else None),
            lake_nodes=list(hyd_source.get("lake_nodes") or
                            (summary.get("standing_water") or {}).get("nodes") or []),
            river_reaches=_records(hyd_source.get("river_reaches") or []),
            deltas=list(hyd_source.get("deltas") or []),
        )
        civ_source = source.get("civilization") or {}
        hydrology.river_reaches = _recourse_reaches(
            hydrology.river_reaches, grid, land, hydrology, world_dir)
        # The named rivers, as generation traced and joined them through
        # their lakes: what a plate numbers, names and letters its rivers
        # by. Without them a plate drawn later drew every river and named
        # none.
        from .hydrology_export import saved_river_records
        rivers = saved_river_records(read_json(
            os.path.join(world_dir, "hydrology_graph.json"), {}) or {})
        if rivers is not None:
            hydrology.rivers, hydrology.river_courses = rivers
        civilization = SimpleNamespace(
            cradles=list(civ_source.get("cradles") or []),
            secondary=list(civ_source.get("secondary") or []),
            towns=list(civ_source.get("towns") or []),
        )
        settlement_source = source.get("settlement") or {}
        # The author's walls are saved beside the atlas source (world/walls.py).
        from .walls import saved_settlement_walls
        settlement = SimpleNamespace(
            **saved_settlement_walls(world_dir),
            realm=np.asarray(saved["realm"]),
            roads=[np.asarray(row) for row in settlement_source.get("roads") or []],
            road_class=list(settlement_source.get("road_class") or []),
            road_ends=list(settlement_source.get("road_ends") or []),
            road_drawn=list(settlement_source.get("road_drawn") or []),
            road_names=list(settlement_source.get("road_names") or []),
            road_kind=list(settlement_source.get("road_kind") or []),
            railways=[np.asarray(row) for row in settlement_source.get("railways") or []],
            railway_class=list(settlement_source.get("railway_class") or []),
            railway_ends=list(settlement_source.get("railway_ends") or []),
            railway_drawn=list(settlement_source.get("railway_drawn") or []),
            railway_names=list(settlement_source.get("railway_names") or []),
            river_services=[np.asarray(row) for row in settlement_source.get("river_services") or []],
            river_service_class=list(settlement_source.get("river_service_class") or []),
            river_service_ends=list(settlement_source.get("river_service_ends") or []),
            river_service_drawn=list(settlement_source.get("river_service_drawn") or []),
            river_service_names=list(settlement_source.get("river_service_names") or []),
            river_service_reaches=list(settlement_source.get("river_service_reaches") or []),
            river_service_direction=list(settlement_source.get("river_service_direction") or []),
            sea_lanes=[np.asarray(row) for row in settlement_source.get("sea_lanes") or []],
            sea_lane_drawn=list(settlement_source.get("sea_lane_drawn") or []),
            sea_lane_names=list(settlement_source.get("sea_lane_names") or []),
            sea_lane_ends=list(settlement_source.get("sea_lane_ends") or []),
            sea_lane_roles=list(settlement_source.get("sea_lane_roles") or []),
            forts=list(settlement_source.get("forts") or []),
        )
        fantasy_source = source.get("fantasy") or {}
        fantasy = SimpleNamespace(
            id_map=np.asarray(saved["fantasy_id"]),
            intensity=np.asarray(saved["fantasy_intensity"], dtype=float),
            regions=list(fantasy_source.get("regions") or []),
            leylines=list(fantasy_source.get("leylines") or []),
        )
        from .ridge_skeleton import saved_skeleton_mask
        tectonics = SimpleNamespace(
            btype=np.asarray(saved["boundary_type"]), hotspot_mask=None,
            ridge_skeleton_mask=saved_skeleton_mask(saved))
        return {
            "summary": summary,
            "cfg": cfg,
            "grid": grid,
            "elevation": np.asarray(saved["elevation"], dtype=float),
            "land": land,
            "biome_id": np.asarray(saved["biome_id"]),
            "canopy": np.asarray(saved["canopy"], dtype=float),
            "hydrology": hydrology,
            "civilization": civilization,
            "settlement": settlement,
            "fantasy": fantasy,
            "tectonics": tectonics,
            "names": summary.get("names") or {},
        }


@allocation_scope()
def render_deferred_atlas(
        world_dir: str,
        *,
        progress_callback: Callable[[float, str], None] | None = None,
        stop_callback: Callable[[], bool] | None = None,
        log_callback: Callable[[str], None] | None = None,
        quality: str = "",
        label_output: str = "",
        region_plates: str = "",
        region_frame: str = "",
        region_outline: bool | None = None,
        only_plate: str = "",
) -> dict:
    """Render deferred plate definitions from authoritative saved fields.

    ``quality="draft"`` retries at one sample per pixel and smaller sheets,
    which is what a plate deferred for want of memory needs: the same plate at
    the same settings would fail the same way.

    ``region_plates`` changes what the waiting regional plates are framed on
    before they are drawn: ``"mine"`` for the author's drawn realms and child
    maps (world/author_plates.py), ``"hearths"`` for the settlement model's.
    ``region_frame`` (``"whole"`` or ``"close"``) and ``region_outline``
    change how those plates are framed and whether their region is outlined
    (world/plates.py); left empty, each keeps the world's recorded choice.
    """
    summary_path = os.path.join(world_dir, "world_summary.json")
    summary = read_json(summary_path, {}) or {}
    render_state = dict(summary.get("atlas_render") or {})
    deferred = [subject_record(plate) for plate in render_state.get("deferred") or []]
    waiting = []
    if only_plate:
        # Select an existing plan, never a caller-supplied output path.
        # Reframing the batch would change the other, unopened subjects.
        selected = [p for p in deferred if p.get("file") == only_plate]
        if len(selected) != 1:
            raise ValueError(Text("Plate not found"))
        waiting = [p for p in deferred if p.get("file") != only_plate]
        deferred = selected
    elif deferred and (region_plates or region_frame or region_outline is not None):
        deferred = _replan_regions(world_dir, render_state, deferred,
                                   region_plates, log_callback,
                                   region_frame=region_frame,
                                   region_outline=region_outline)
    if not deferred:
        return {"completed": [], "deferred": [], "atlas_render": render_state}
    requested_label_output = (
        normalise_label_output(label_output, default="")
        if label_output else "")
    if label_output and not requested_label_output:
        raise ValueError("label_output must be named, unlabelled, or both")
    requested_deferred = [
        dict(plate, label_output=requested_label_output)
        if requested_label_output else dict(plate)
        for plate in deferred
    ]

    from .atlas_freshness import sources, stamp_plates, AtlasSourceChanged
    source_before = sources(world_dir)
    inputs = _saved_atlas_inputs(world_dir, quality)
    cfg = inputs["cfg"]
    grid = inputs["grid"]
    elevation = inputs["elevation"]
    land = inputs["land"]
    biome_id = inputs["biome_id"]
    canopy = inputs["canopy"]
    hydrology = inputs["hydrology"]
    civilization = inputs["civilization"]
    settlement = inputs["settlement"]
    fantasy = inputs["fantasy"]
    tectonics = inputs["tectonics"]
    names = inputs["names"]
    cache = None
    if summary.get('data_sheets'):
        from .publication_reuse import PublicationReuse
        cache = PublicationReuse(world_dir, name='deferred-plates')
        cache.next.update(cache.old)
    completed = []
    still_deferred = []
    plates_dir = os.path.join(world_dir, "plates")
    os.makedirs(plates_dir, exist_ok=True)
    total = len(deferred)

    def plate_width(plate: Mapping) -> int:
        width = int(plate.get("width_px") or cfg.plate_width_region)
        # A width recorded at publication size has to come down too, or asking
        # for Draft would retry the same doomed allocation.
        cap = {"world": cfg.plate_width_world,
               "continent": cfg.plate_width_continent,
               "region": cfg.plate_width_region}.get(str(plate.get("kind")))
        return min(width, int(cap)) if cap else width

    from . import atlas_plate_edits
    plate_edits = atlas_plate_edits.load(world_dir)
    resolved = [atlas_plate_edits.dress(dict(plate, width_px=plate_width(plate)), plate_edits)
                for plate in requested_deferred]
    allocator_trim()
    memory = atlas.atlas_memory_report(grid, cfg, resolved)
    if log_callback:
        for line in memory["lines"]:
            log_callback(line)

    for index, plate in enumerate(resolved):
        if stop_callback and stop_callback():
            # extend, not assign: a plate already deferred for memory earlier
            # in this batch must not be dropped by a later pause.
            still_deferred.extend(
                deferred_plate(plate) for plate in requested_deferred[index:])
            break
        # "Drawing the atlas plates · 7 of 24" leads every line, so the
        # dock's quiet line can say just that (web/generation-jobs.js);
        # the plate's name and its stage follow after a dash.
        count = Text("Drawing the atlas plates · {number} of {total}",
                     number=index + 1, total=total)
        heading = Joined((count, plate_progress_label(plate)), " — ")
        if progress_callback:
            progress_callback(index / max(total, 1), heading)

        def plate_progress(fraction, stage_label, index=index, heading=heading):
            if progress_callback:
                progress_callback((index + fraction) / max(total, 1),
                                  Joined((heading, stage_label), " — "))

        paths = plate_output_paths(plate, plates_dir)
        output_path = paths["named"] or paths["unlabelled"]
        companion_path = paths["unlabelled"] if paths["named"] else None
        try:
            _cached_plate(
                grid, cfg, elevation, land, hydrology, biome_id, canopy,
                output_path, cache=cache, plate=plate, quality=quality, civ=civilization, fantasy=fantasy,
                settle=settlement, tec=tectonics, names=names,
                region=tuple(plate.get("region") or (-90, 90, -180, 180)),
                width_px=plate["width_px"],
                title=plate.get("title"), mode=plate.get("mode"), seed=cfg.seed,
                label_mode="full" if paths["named"] else "none",
                companion_path=companion_path,
                **({"projection": plate["projection"]} if plate.get("projection") else {}),
                progress=plate_progress,
                subject=subject_mask(plate, grid, land, settlement, world_dir),
                **({"rotation": plate["rotation"]} if plate.get("rotation") else {}),
                expected=source_before, world_dir=world_dir,
            )
        except MemoryError as exc:
            # Keep it deferred rather than losing it, and say why. The other
            # plates in this batch still get their turn.
            note = out_of_memory_note(exc)
            if log_callback:
                log_callback(f"{plate['file']} deferred again — {note}")
            still_deferred.append(deferred_plate(
                requested_deferred[index], note))
            if progress_callback:
                progress_callback((index + 1) / max(total, 1),
                                  Joined((count, Text("left for later: not enough memory")), " — "))
            continue
        records = plate_variant_records(
            plate, world_dir, paths["named"], atlas.PLATE_AUDITS,
            paths["unlabelled"])
        if not stamp_plates(world_dir, records, expected=source_before):
            raise AtlasSourceChanged('The saved world changed while drawing. Review and retry.')
        completed.extend(records)
        timing = stage_summary(atlas.PLATE_AUDITS.get(str(output_path)))
        if log_callback and timing:
            log_callback(f"{plate['file']} drawn in {timing}")
        if progress_callback:
            progress_callback((index + 1) / max(total, 1),
                              Joined((count, Text("{plate} drawn", plate=plate_progress_label(plate))), " — "))
        if stop_callback and stop_callback() and index + 1 < total:
            still_deferred.extend(
                deferred_plate(plate)
                for plate in requested_deferred[index + 1:])
            break

    still_deferred.extend(waiting)
    previous = []
    for row in summary.get("atlas_plates") or []:
        current = dict(row)
        current.setdefault("variant", "named")
        current.setdefault("label_mode", "full")
        previous.append(current)
    by_file = {
        (str(row.get("file")), str(row.get("variant") or "named")): row
        for row in [*previous, *completed]
    }
    summary["atlas_plates"] = list(by_file.values())
    render_state.update({
        "requested": True,
        "available_later": False,
        "completed_count": simulated_plate_count(summary["atlas_plates"]),
        "output_count": len(summary["atlas_plates"]),
        "deferred": still_deferred,
        "complete": not still_deferred,
        "memory": memory,
        "label_profile": str(getattr(cfg, "atlas_label_profile", "balanced")),
        "lake_display_profile": str(getattr(
            cfg, "lake_display_profile", "balanced")),
    })
    if requested_label_output and not only_plate:
        selection = dict(render_state.get("selection") or {})
        selection["label_output"] = requested_label_output
        render_state["selection"] = selection
    summary["atlas_render"] = render_state
    if sources(world_dir) != source_before:
        raise AtlasSourceChanged('The saved world changed before recording the refreshed sheets. Review and retry.')
    atomic_write_json(summary_path, summary)
    return {"completed": completed,
            "completed_plate_count": simulated_plate_count(completed),
            "deferred": still_deferred,
            "atlas_render": render_state}


def _authored_completed_plates(records: list[dict]) -> list[dict]:
    """Collapse named/no-label products back to their authored sheet."""
    authored: dict[tuple[str, str], dict] = {}
    for row in records or []:
        variant = str(row.get("variant") or "named")
        source = str(row.get("source_file") or row.get("file") or "")
        if variant == "unlabelled" and not row.get("source_file"):
            source = source.removesuffix("-unlabelled")
        if not source:
            continue
        key = (str(row.get("kind") or "plate"), source)
        plate = subject_record(row)
        plate["file"] = source
        for field in ("variant", "label_mode", "path", "label_audit",
                      "source_file"):
            plate.pop(field, None)
        # The plan, not the author's frame over it: each redraw frames it
        # again from the edits (world/atlas_plate_edits.py ``dress``).
        if plate.get("planned_region") is not None:
            plate["region"] = plate.pop("planned_region")
        plate.pop("rotation", None)
        # Prefer the named record when both exist; its metadata is the original
        # authored plate record, while the companion is deliberately reduced.
        if key not in authored or variant == "named":
            authored[key] = plate
    return list(authored.values())


def _fresh_plates(inputs: Mapping[str, Any], world_dir: str,
                  selection: Mapping[str, Any] | None) -> tuple[list[dict], str | None]:
    """The plates a build would choose now, framed as ``selection`` asks.

    ``selection`` carries ``region_plates`` (world/author_plates.py) and the
    region framing keys (world/plates.py); absent keys are the defaults.
    """
    from .author_plates import plan
    selection = selection or {}
    framing = region_framing(selection)
    cfg = inputs["cfg"]
    from .atlas_subjects import plan as subject_plan
    include_regions = selection.get("include_regions") is not False
    subjects = subject_plan(inputs, selection) if include_regions else []
    fresh = choose_plates(
        inputs["grid"], cfg, inputs["land"], inputs["elevation"],
        inputs["hydrology"], inputs["civilization"], inputs["fantasy"],
        inputs["settlement"], inputs["names"],
        max_continents=cfg.plate_max_continents,
        max_regions=cfg.plate_max_regions, **framing,
    )
    if subjects is not None:
        return [row for row in fresh if row['kind']!='region']+subjects,None
    return plan(fresh, inputs["grid"], cfg, inputs["land"], world_dir,
                selection.get("region_plates"), outline=framing["outline"],
                realm_names=(inputs["names"] or {}).get("realms"))


#: The selection keys that decide how the regional plates are framed.
REGION_KEYS = ("region_plates", "region_bounds", "region_title", "region_frame", "region_outline")


def _region_choice(selection: Mapping[str, Any]) -> dict:
    """The regional-plate keys of a selection as a build records them."""
    from .atlas_subjects import regional_choice
    return regional_choice(selection)


def _replan_regions(world_dir: str, render_state: dict, deferred: list[dict],
                    region_plates: str, log_callback, *, region_frame: str = "",
                    region_outline: bool | None = None) -> list[dict]:
    """The waiting plan with its regional sheets framed as the author chose.

    Only plates not yet drawn are re-framed; a sheet already on disk stays
    what it is. The choice is recorded in the selection, so a later rebuild
    frames its plates the same way. An empty argument keeps the recorded
    choice for that key.
    """
    selection = dict(render_state.get("selection") or {})
    asked = dict(selection)
    if region_plates:
        asked["region_plates"] = region_plates
    if region_frame:
        asked["region_frame"] = region_frame
    if region_outline is not None:
        asked["region_outline"] = bool(region_outline)
    wanted = _region_choice(asked)
    previous = _region_choice(selection)
    identity = lambda choice: tuple(choice.get(key) for key in
                                    ("region_plates", "region_bounds", "region_title"))
    if identity(wanted) == identity(previous):
        deferred = _refresh_waiting_regions(world_dir, render_state, deferred, wanted)
        for key in REGION_KEYS:
            selection.pop(key, None)
        selection.update(wanted)
        render_state["selection"] = selection
        return deferred
    fresh, note = _fresh_plates(_saved_atlas_inputs(world_dir), world_dir, wanted)
    if note and log_callback:
        log_callback(note)
    regions = ([deferred_plate(plate) for plate in fresh if plate["kind"] == "region"]
               if selection.get("include_regions", True) else [])
    deferred = [plate for plate in deferred if plate.get("kind") != "region"] + regions
    for key in REGION_KEYS:
        selection.pop(key, None)
    selection.update(wanted)
    render_state["selection"] = selection
    render_state["deferred"] = deferred
    return deferred


def _refresh_waiting_regions(world_dir: str, render_state: dict,
                             deferred: list[dict], choice: Mapping[str, Any]
                             ) -> list[dict]:
    """The waiting regional plates as the current plan frames them.

    A plan saved by an earlier build can frame a plate differently from the
    choice the author can see -- before regional plates were framed whole,
    every waiting one was the close view without an outline. Each waiting
    regional plate takes the framing the current plan gives the plate in its
    slot; which plates are waiting, and why, is kept.
    """
    if not any(plate.get("kind") == "region" for plate in deferred):
        return deferred
    fresh, _note = _fresh_plates(_saved_atlas_inputs(world_dir), world_dir, choice)
    planned = {_subject_slot(plate): deferred_plate(plate)
               for plate in fresh if plate["kind"] == "region"}
    refreshed = [
        {**planned[_subject_slot(plate)], "file": plate["file"],
         **{key: plate[key] for key in ("label_output", "deferred_reason") if key in plate}}
        if plate.get("kind") == "region" and _subject_slot(plate) in planned else plate
        for plate in deferred]
    if refreshed == deferred:
        return deferred
    render_state["deferred"] = refreshed
    return refreshed


def _current_plate_titles(inputs: Mapping[str, Any],
                          world_dir: str = "") -> dict[tuple[str, str], tuple[str, str | None]]:
    """Current canon titles matched to stable numeric plate slots."""
    selection = (inputs["summary"].get("atlas_render") or {}).get("selection") or {}
    # Custom sheets already carry their framing/title. Planning them again
    # can make an unrelated world-sheet refresh depend on an obsolete realm
    # grid or rectangle. Only legacy suggested/author slots need replanning.
    title_choice = dict(selection)
    if title_choice.get("region_plates") in {"rectangle", "realms"}:
        title_choice = {"region_plates": "hearths"}
    title_choice["include_regions"] = True
    fresh, _note = _fresh_plates(inputs, world_dir, title_choice if world_dir else None)
    titles = {
        _subject_slot(plate): (str(plate.get("title") or ""), plate.get("title_ref"))
        for plate in fresh
    }
    # A later rectangle request does not remove earlier realm sheets. Their
    # names must still follow canon, even outside the suggested-plate limit.
    names = (inputs.get("names") or {}).get("realms") or {}
    for plate in _authored_completed_plates(inputs["summary"].get("atlas_plates") or []):
        if plate.get("realm_subject"):
            identifier = plate.get("realm_id")
            if identifier is not None and names.get(f"C{int(identifier) + 1}"):
                ref = f"C{int(identifier) + 1}"
                titles[_subject_slot(plate)] = (names[ref], f"realms:{ref}")
    return titles


def render_saved_atlas_variants(
        world_dir: str,
        *,
        label_output: str,
        missing_only: bool = False,
        progress_callback: Callable[[float, str], None] | None = None,
        stop_callback: Callable[[], bool] | None = None,
        log_callback: Callable[[str], None] | None = None,
        quality: str = "",
        atlas_options: Mapping[str, Any] | None = None,
        only: Sequence[str] = (),
) -> dict:
    """Render current-canon atlas variants without re-running simulation.

    This is intentionally honest about cost: it reconstructs the atlas object
    graph from saved fields and re-renders each selected sheet.  It avoids the
    physical and lore pipelines, but it is not advertised as an instant text
    overlay operation.

    The author's plate edits (world/atlas_plate_edits.py) are drawn: plates
    they deleted are left out, plates they added are drawn, and each plate
    is framed and titled as they left it. ``only`` names the plates (by
    stem) to draw, for a redraw after editing one plate; empty draws all.
    """
    requested = normalise_label_output(label_output, default="")
    if not requested:
        raise ValueError("label_output must be named, unlabelled, or both")
    from .atlas_freshness import sources, stamp_plates, AtlasSourceChanged
    source_before = sources(world_dir)
    inputs = _saved_atlas_inputs(world_dir, quality)
    summary_path = os.path.join(world_dir, "world_summary.json")
    summary = inputs["summary"]
    render_state = dict(summary.get("atlas_render") or {})
    authored = _authored_completed_plates(list(summary.get("atlas_plates") or []))
    regional_choice = None
    if atlas_options is not None:
        from .plates import select_plate_formats
        # The framing is what this request says (absent is the default); whose
        # regions they are keeps the recorded choice unless it is asked again.
        regional_choice = {key: value for key, value in (render_state.get("selection") or {}).items()
                           if key in REGION_KEYS}
        has_regions = atlas_options.get("include_regions", True)
        if has_regions and "region_plates" in atlas_options:
            for key in REGION_KEYS:
                regional_choice.pop(key, None)
        if has_regions:
            regional_choice.pop("region_frame", None)
            regional_choice.pop("region_outline", None)
            regional_choice.update({key: atlas_options[key] for key in REGION_KEYS if key in atlas_options})
            regional_choice = _region_choice(regional_choice)
        fresh, _note = _fresh_plates(inputs, world_dir, {
            **regional_choice, "include_regions": atlas_options.get("include_regions", True)})
        # Canon names can change a suggested filename. Reuse the existing
        # slot so a redesign replaces that sheet rather than leaving a second
        # copy with the old name in the collection.
        old_files = {_subject_slot(plate):
                     plate["file"] for plate in authored if plate.get("kind") != "world"}
        fresh = [dict(plate, file=old_files.get(
            _subject_slot(plate), plate["file"]))
                 for plate in fresh]
        authored = select_plate_formats(fresh, atlas_options)
        if not authored:
            raise ValueError("This world has no sheets of the selected types. Choose World or another sheet type.")
    from . import atlas_plate_edits
    plate_edits = atlas_plate_edits.load(world_dir)
    if not atlas_plate_edits.is_empty(plate_edits):
        authored = atlas_plate_edits.plan(authored, plate_edits, inputs["cfg"], dict(
            grid=inputs["grid"], cfg=inputs["cfg"], land=inputs["land"],
            settle=inputs["settlement"], civ=inputs["civilization"], names=inputs["names"],
            world_dir=world_dir))
    if only:
        wanted = {atlas_plate_edits.plate_stem(stem) for stem in only}
        authored = [plate for plate in authored if plate.get("file") in wanted]
    if not authored:
        raise FileNotFoundError(
            "This world has no completed atlas plate framing to redraw")

    titles = _current_plate_titles(inputs, world_dir)
    plates_dir = os.path.join(world_dir, "plates")
    os.makedirs(plates_dir, exist_ok=True)
    completed = []
    skipped = []
    # Plate -> the plan it was drawn to and its title, for the record a
    # local rebuild keeps plates by (stage_checkpoint.restamp_plates).
    from .stage_checkpoint import plan_row
    redrawn: dict = {}
    total = len(authored)
    stopped = False
    for index, source_plate in enumerate(authored):
        if stop_callback and stop_callback():
            stopped = True
            break
        plate = dict(source_plate, label_output=requested)
        slot = _subject_slot(plate)
        if slot in titles and titles[slot][0]:
            plate["title"], plate["title_ref"] = titles[slot]
        plate = atlas_plate_edits.dress(plate, plate_edits)
        paths = plate_output_paths(plate, plates_dir)
        if missing_only:
            missing_named = paths["named"] and not find_sheet(paths["named"])
            missing_unlabelled = (paths["unlabelled"]
                                  and not find_sheet(paths["unlabelled"]))
            if not (missing_named or missing_unlabelled):
                skipped.append(plate.get("file"))
                continue
            if requested == "both" and not (missing_named and missing_unlabelled):
                plate["label_output"] = (
                    "named" if missing_named else "unlabelled")
                paths = plate_output_paths(plate, plates_dir)

        heading = Joined((Text("Redrawing the atlas lettering · {number} of {total}",
                               number=index + 1, total=total),
                          plate_progress_label(plate)), " — ")
        if progress_callback:
            progress_callback(index / max(total, 1), heading)

        def plate_progress(fraction, stage_label, index=index, heading=heading):
            if progress_callback:
                progress_callback((index + fraction) / max(total, 1),
                                  Joined((heading, stage_label), " — "))

        output_path = paths["named"] or paths["unlabelled"]
        companion_path = paths["unlabelled"] if paths["named"] else None
        if log_callback:
            log_callback(
                f"redrawing {plate.get('file')} from saved atlas fields "
                f"({plate.get('label_output')})")
        previous_width = saved_plate_width(world_dir, plate) if atlas_options is None else None
        width = previous_width or int(plate.get("width_px") or inputs["cfg"].plate_width_region)
        if str(quality).lower() == "draft":
            cap = {"world": inputs["cfg"].plate_width_world,
                   "continent": inputs["cfg"].plate_width_continent,
                   "region": inputs["cfg"].plate_width_region}.get(str(plate.get("kind")))
            width = min(width, int(cap)) if cap else width
        drawn_plan: dict = {}
        _render_published(
            inputs["grid"], inputs["cfg"], inputs["elevation"],
            inputs["land"], inputs["hydrology"], inputs["biome_id"],
            inputs["canopy"], output_path, civ=inputs["civilization"],
            fantasy=inputs["fantasy"], settle=inputs["settlement"],
            tec=inputs["tectonics"], names=inputs["names"],
            region=tuple(plate.get("region") or (-90, 90, -180, 180)),
            width_px=width,
            title=plate.get("title"), mode=plate.get("mode"),
            seed=inputs["cfg"].seed,
            label_mode="full" if paths["named"] else "none",
            companion_path=companion_path,
            source_grid_limit=previous_width is None,
            **({"projection": plate["projection"]} if plate.get("projection") else {}),
            progress=plate_progress,
            subject=subject_mask(plate, inputs["grid"], inputs["land"],
                                 inputs["settlement"], world_dir),
            **({"rotation": plate["rotation"]} if plate.get("rotation") else {}),
            memory_report=lambda plan, box=drawn_plan: box.setdefault("plan", plan),
            expected=source_before, world_dir=world_dir,
        )
        records = plate_variant_records(
            plate, world_dir, paths["named"], atlas.PLATE_AUDITS,
            paths["unlabelled"])
        if not stamp_plates(world_dir, records, expected=source_before):
            raise AtlasSourceChanged('The saved world changed while refreshing. Review and retry.')
        completed.extend(records)
        # A sheet framed anew (atlas_options) is no longer the plate the
        # rebuild recorded; without a plan the record drops it.
        redrawn[str(plate.get("file"))] = {
            "plan": (plan_row(drawn_plan["plan"]) if "plan" in drawn_plan and atlas_options is None
                     else None),
            "title": plate.get("title")}
        if progress_callback:
            progress_callback(
                (index + 1) / max(total, 1),
                Text("Updated atlas plate {number} of {total}: {plate}",
                     number=index + 1, total=total, plate=plate_progress_label(plate)))

    def record_key(row):
        variant = str(row.get("variant") or "named")
        source = str(row.get("source_file") or row.get("file") or "")
        if variant == "unlabelled" and not row.get("source_file"):
            source = source.removesuffix("-unlabelled")
        return str(row.get("kind") or "plate"), source, variant

    merged = {record_key(row): dict(row)
              for row in summary.get("atlas_plates") or []}
    obsolete = []
    if atlas_options is not None:
        def framing(row):
            return (row.get("projection"), tuple(row.get("region") or ()),
                    row.get("width_px"), row.get("artwork_version"), row.get("subject") or {})

        new_frames = {record_key(row)[:2]: framing(row) for row in completed}
        completed_keys = {record_key(row) for row in completed}
        for key, row in list(merged.items()):
            if (key not in completed_keys and key[:2] in new_frames
                    and framing(row) != new_frames[key[:2]]):
                # A lettering choice is a companion only while its geography
                # matches. Keep an older counterpart recoverable, outside
                # the active collection, when the author changes the frame
                # or redraws only one variant in the new artwork.
                obsolete.append(row)
                del merged[key]
        for kind, stem in new_frames:
            for variant, name in (("named", stem), ("unlabelled", f"{stem}-unlabelled")):
                key = (kind, stem, variant)
                found = find_sheet(os.path.join(plates_dir, name))
                relative = f"plates/{os.path.basename(found)}" if found else None
                if (relative and key not in completed_keys and key not in merged
                        and not any(row.get("path") == relative for row in obsolete)):
                    obsolete.append({"path": relative})
    for row in completed:
        merged[record_key(row)] = row
    summary["atlas_plates"] = list(merged.values())
    render_state.update({
        "requested": True,
        "completed_count": simulated_plate_count(summary["atlas_plates"]),
        "output_count": len(summary["atlas_plates"]),
        "label_profile": str(getattr(
            inputs["cfg"], "atlas_label_profile", "balanced")),
    })
    if atlas_options is not None:
        selection = dict(render_state.get("selection") or {})
        # Recorded only when they differ from the default, so a request that
        # asks for the default has to clear an older choice.
        for key in REGION_KEYS:
            selection.pop(key, None)
        selection.update({key: value for key, value in atlas_options.items() if key not in REGION_KEYS},
                         **regional_choice, label_output=requested)
        render_state["selection"] = selection
        finished_files = {plate.get("source_file") or plate["file"]
                          for plate in completed} | set(skipped)
        waiting = {plate["file"]: plate for plate in render_state.get("deferred") or []}
        if stopped:
            for plate in authored:
                if plate["file"] not in finished_files:
                    waiting[plate["file"]] = dict(plate, label_output=requested)
        render_state["deferred"] = [plate for file, plate in waiting.items()
                                    if file not in finished_files]
        render_state["requested_count"] = render_state["completed_count"] + len(render_state["deferred"])
        render_state["complete"] = not render_state["deferred"] and not stopped
        render_state["available_later"] = bool(render_state["deferred"])
    if sources(world_dir) != source_before:
        raise AtlasSourceChanged('The saved world changed while refreshing. Review and retry.')
    for row in obsolete:
        from .freshness import file_hash
        relative = row.get("path") or str(row.get("file", ""))
        path = find_sheet(os.path.join(plates_dir, os.path.basename(str(relative))))
        if path:
            retired = os.path.join(plates_dir, "retired")
            os.makedirs(retired, exist_ok=True)
            stem, suffix = os.path.splitext(os.path.basename(path))
            replace_file(path, os.path.join(retired, f"{stem}-{file_hash(path)[:12]}{suffix}"))
    summary["atlas_render"] = render_state
    atomic_write_json(summary_path, summary)
    if redrawn:
        from .stage_checkpoint import restamp_plates
        try:
            restamp_plates(world_dir, redrawn, inputs["names"])
        except (OSError, ValueError) as exc:
            if log_callback:
                log_callback(f"the redrawn plates were not recorded for the next rebuild: {exc}")
    return {
        "completed": completed,
        "completed_plate_count": simulated_plate_count(completed),
        "requested_plate_count": total,
        "skipped": skipped,
        "stopped": stopped,
        "atlas_render": render_state,
    }


def render_unlabelled_world_plate(
        world_dir: str,
        *,
        progress_callback: Callable[[float, str], None] | None = None,
        log_callback: Callable[[str], None] | None = None,
        quality: str = "",
) -> dict:
    """Create the no-label world plate from saved fields, without simulation."""
    from .atlas_freshness import sources, stamp_plates, AtlasSourceChanged
    source_before = sources(world_dir)
    inputs = _saved_atlas_inputs(world_dir, quality)
    summary = inputs["summary"]
    records = list(summary.get("atlas_plates") or [])
    render_state = dict(summary.get("atlas_render") or {})
    candidates = [
        row for row in [*records, *(render_state.get("deferred") or [])]
        if row.get("kind") == "world"
        and not str(row.get("file") or "").startswith("00-world-rectangular")
        and str(row.get("variant") or "named") != "unlabelled"
    ]
    if not candidates:
        raise FileNotFoundError(
            "This world has no saved world-plate framing; re-simulate it once "
            "to create the no-label version")
    plate = dict(candidates[0])
    plate["file"] = "00-world"
    plate["mode"] = "world"
    plate["label_output"] = "both"

    cfg = inputs["cfg"]
    width = int(plate.get("width_px") or cfg.plate_width_world)
    previous_width = saved_plate_width(world_dir, plate)
    width = previous_width or width
    if str(quality).lower() == "draft":
        width = min(width, int(cfg.plate_width_world))
    plate["width_px"] = width
    plates_dir = os.path.join(world_dir, "plates")
    os.makedirs(plates_dir, exist_ok=True)
    output_path = os.path.join(plates_dir, WORLD_UNLABELLED_FILENAME)
    heading = Text("Rendering the no-label world plate from saved fields")
    if progress_callback:
        progress_callback(0.0, Text("Rendering the no-label world plate from saved fields…"))
    if log_callback:
        log_callback("rendering the no-label world plate without re-simulating the world")

    def plate_progress(fraction, stage_label):
        if progress_callback:
            progress_callback(float(fraction), Joined((heading, stage_label), " — "))

    _render_published(
        inputs["grid"], cfg, inputs["elevation"], inputs["land"],
        inputs["hydrology"], inputs["biome_id"], inputs["canopy"],
        output_path, civ=inputs["civilization"], fantasy=inputs["fantasy"],
        settle=inputs["settlement"], tec=inputs["tectonics"],
        names=inputs["names"],
        region=tuple(plate.get("region") or (-90, 90, -180, 180)),
        width_px=width, title=plate.get("title"), mode="world", seed=cfg.seed,
        label_mode="none", progress=plate_progress,
        source_grid_limit=previous_width is None,
        **({"projection": plate["projection"]} if plate.get("projection") else {}),
        expected=source_before, world_dir=world_dir,
    )

    named_path = (find_sheet(os.path.join(plates_dir, WORLD_PLATE_FILENAME))
                  or os.path.join(plates_dir, WORLD_PLATE_FILENAME))
    variants = plate_variant_records(
        plate, world_dir, named_path, atlas.PLATE_AUDITS)
    unlabelled = next(
        row for row in variants if row.get("variant") == "unlabelled")
    if not stamp_plates(world_dir, [unlabelled], expected=source_before):
        raise AtlasSourceChanged('The saved world changed while drawing. Review and retry.')

    # Normalize the legacy named record while adding the new companion.  The
    # two records describe two files, but completed_count still describes the
    # one simulated/authored world sheet.
    normalized = []
    for row in records:
        if (row.get("kind") == "world" and str(
                row.get("variant") or "named") == "unlabelled"
                and (row.get("source_file") or str(row.get("file") or "").removesuffix(
                    "-unlabelled")) == "00-world"):
            continue
        current = dict(row)
        current.setdefault("variant", "named")
        current.setdefault("label_mode", "full")
        normalized.append(current)
    if (os.path.isfile(named_path)
            and not any(row.get("kind") == "world"
                        and row.get("variant") == "named"
                        for row in normalized)):
        normalized.append(variants[0])
    normalized.append(unlabelled)
    summary["atlas_plates"] = normalized
    render_state.update({
        "completed_count": simulated_plate_count(normalized),
        "output_count": len(normalized),
        "label_profile": str(getattr(cfg, "atlas_label_profile", "balanced")),
        "lake_display_profile": str(getattr(
            cfg, "lake_display_profile", "balanced")),
    })
    summary["atlas_render"] = render_state
    if sources(world_dir) != source_before:
        raise AtlasSourceChanged('The saved world changed before recording the no-label sheet. Review and retry.')
    atomic_write_json(os.path.join(world_dir, "world_summary.json"), summary)
    if progress_callback:
        progress_callback(1.0, Text("The no-label world plate is ready."))
    return {"record": unlabelled, "atlas_render": render_state,
            "path": output_path}
