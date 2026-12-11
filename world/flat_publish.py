"""A flat world's peoples, written into its files (docs/design/flat-worlds.md, P5b).

world/flat_peoples.py ``flat_civilisation`` places a flat world's hearths,
regional centres and towns, lays its roads and sea lanes, seats its realms
and names it all. :func:`publish` writes what it returns where a globe's
build writes the same things (world/override.py ``_publish``), under the
same names, so the readers of saved worlds find them:

* ``world_summary.json``: the places (``cradles``, ``secondary_centres``,
  ``towns``), the held passes, who can reach whom (``contact``), the realms'
  reach, the measured features naming read (ranges, rivers, lakes, deserts,
  open sea and enclosed waters) and the names, with the author's chosen
  names laid over the generated ones;
* ``world_data.npz``: ``suitability``, ``realm`` and ``realm_growth_km``
  (:func:`archive_fields`), and the impossible layer's two fields;
* the names: ``world_names.generated.json`` (what the generator drew),
  ``name_registry.json`` (the Naming studio's record) and
  ``name_sites.json`` (where each named thing stood, for the next rebuild);
* the routes: ``transport_source.json`` (the roads and sea lanes by cell),
  and ``world_features.geojson``, the places and routes in the World map's
  frame degrees, which its overlays read. A flat world's own GeoJSON
  export, in km on the sheet, is world/flat_library.py ``geojson``.

A rebuild (a Sculpt mark, the Climate Lab's apply) reads the world as it
stood first (:func:`before`): the places whose ground did not change stand
where they stood and keep their numbers and names, and what the author
keyed by id follows its place or is released for review, as on a globe
(world/name_continuity.py, measured straight across the sheet).
"""

from __future__ import annotations

import os
from typing import Any, Callable, Dict, Mapping, Optional

import numpy as np

#: The summary's measured features, as the globe's summary keys them
#: (worldbook.measure_only), from :func:`world.flat_peoples.measure`.
FEATURE_KEYS = ("mountain_ranges", "rivers", "lakes", "deserts", "ocean_sites", "water_bodies")


def before(out_dir: str) -> Optional[Dict[str, Any]]:
    """The world as it stands, read before a rebuild writes anything: its
    names and sites (world/name_continuity.py ``previous``) and the ground
    each realm held. None for a new world."""
    from .name_continuity import previous
    names = previous(out_dir)
    if names is None:
        return None
    realm = None
    path = os.path.join(out_dir, "world_data.npz")
    if os.path.isfile(path):
        try:
            with np.load(path, allow_pickle=False) as data:
                if "realm" in data.files:
                    realm = np.asarray(data["realm"])
        except (OSError, ValueError):
            realm = None
    from . import rebuild_follow
    places = rebuild_follow.place_index(out_dir) if rebuild_follow.has_links(out_dir) else None
    return {"names": names, "realm": realm, "places": places}


def archive_fields(result) -> Dict[str, np.ndarray]:
    """The peoples' fields under the globe archive's names."""
    settle, civ, fant = result.settle, result.civ, result.fant
    realm = np.asarray(settle.realm)
    growth = getattr(settle, "realm_growth_km", None)
    return {
        "suitability": np.asarray(civ.suitability, dtype=np.float32),
        "realm": realm.astype(np.int16),
        "realm_growth_km": (np.asarray(growth, dtype=np.float32) if growth is not None
                            else np.full(realm.shape, -1.0, np.float32)),
        # The impossible layer, or empty fields where the world has none.
        "fantasy_id": (np.asarray(fant.id_map, dtype=np.int16) if fant is not None
                       else np.zeros(realm.shape, dtype=np.int16)),
        "fantasy_intensity": (np.asarray(fant.intensity, dtype=np.float32) if fant is not None
                              else np.zeros(realm.shape, dtype=np.float32)),
    }


def _located(grid, rows) -> list:
    """Measured rows with the frame degrees of their cell, where the
    readers look for ``lat``/``lon``."""
    out = []
    for row in rows or []:
        row = dict(row)
        if "row" in row and "col" in row and row.get("lat") is None:
            row["lat"] = round(float(grid.lat_deg[int(row["row"])]), 4)
            row["lon"] = round(float(grid.lon_deg[int(row["col"])]), 4)
        out.append(row)
    return out


def publish(out_dir: str, grid, cfg, result, world_summary: Dict[str, Any], *,
            before: Optional[Mapping[str, Any]] = None,
            log: Optional[Callable[[str], None]] = None) -> Dict[str, Any]:
    """Write a flat world's peoples (``result``, flat_civilisation's) into its
    folder and into ``world_summary`` (changed in place, written by the
    caller). Returns the names as they read, the author's choices laid over."""
    from . import name_continuity as continuity
    from .export import export_geojson
    from .lore_override import save_generated_names
    from .naming import (apply_name_choices, apply_name_meanings, load_name_choices,
                         write_name_registry)
    from .transport_facts import write_transport_source

    def say(text):
        if log is not None:
            log(text)

    civ, settle = result.civ, result.settle
    story_seed = int(result.story_seed)
    generated = result.names
    carried = None
    if result.kept is not None and before:
        # What the author keyed by id follows its place; what was written for
        # a place the rebuild did not find goes to the released-names review.
        carried = continuity.carry_author_data(out_dir, result.kept["pairs"], before.get("names"))
        if carried["moved"]:
            say(f"  {len(carried['moved'])} of your names or notes followed their place to "
                f"its new number")
        released = len(carried["released_names"]) + len(carried["released_entries"])
        if released:
            say(f"  {released} of your names or notes were written for a place this rebuild "
                f"did not find; they are held in the naming studio, under Released in a rebuild")
    # The roster's names and the drawn towns' locked under the places' ids
    # now, after the carry above moved the author's own to theirs.
    author = getattr(result, "author", None)
    if author is not None:
        from .flat_author import lock_names
        lock_names(out_dir, grid, author, civ, settle, result.views, cfg, result.fant, say)
    continuity.write_sites(out_dir, result.sites, story_seed, grid_rows=int(grid.h))
    registry = write_name_registry(out_dir, generated, story_seed)
    save_generated_names(out_dir, generated)
    named = apply_name_choices(generated, load_name_choices(out_dir))
    from .lexicon import root_meanings
    apply_name_meanings(named, load_name_choices(out_dir), root_meanings(out_dir))
    # The walls the author drew, named and saved for the maps and pages
    # that read them (world/walls.py); a world with none writes nothing.
    from .walls import name_walls, write_saved_walls
    name_walls(settle, named, story_seed, out_dir)
    write_saved_walls(out_dir, settle, grid)
    from .canals import name_canals, write_saved_canals
    name_canals(settle, named.get("cities") or {})
    write_saved_canals(out_dir, settle, grid)
    from .dams import name_dams, write_saved_dams
    works = getattr(result, "dam_works", None)
    if works is not None:
        name_dams(works, named.get("cities") or {}, named)
        write_saved_dams(out_dir, works)
        settle.dam_points = [dam["points"] for dam in works.dams]
        settle.reservoir_masks = [dam["mask"] for dam in works.dams if dam.get("mask") is not None]
    write_transport_source(out_dir, settle, grid, named)
    fant = result.fant
    export_geojson(out_dir, grid, result.views.land, result.views.hyd, civ, fant, settle, named)
    stats = result.stats
    world_summary.update({
        "names": named,
        "name_registry": registry,
        "world_name": named.get("world") or "",
        "cradles": list(civ.cradles),
        "secondary_centres": list(civ.secondary),
        "towns": list(getattr(civ, "towns", []) or []),
        "passes": list(getattr(settle, "forts", []) or []),
        "realm_reach": dict(getattr(settle, "realm_reach", None) or {}),
        "contact": civ.contact.summary() if getattr(civ, "contact", None) is not None else None,
        "peoples": result.summary["counts"],
        "feature_edits": getattr(result, "feature_edits", None) or {},
    })
    if fant is not None and getattr(fant, "layout", None):
        world_summary["impossible_layer"] = fant.layout
    for key in FEATURE_KEYS:
        if stats.get(key):
            world_summary[key] = _located(grid, stats[key])
    write_lore(out_dir, grid, cfg, result, world_summary, named, generated, log=say)
    # Publishing the generated names and lore invalidates the old review.
    # Write the surviving and newly released entries after both snapshots.
    if carried is not None:
        continuity.write_released(out_dir, carried, generated)
        continuity.remap_scene_links(carried["scenes"])
        from .city_world import apply_moves
        from .manifest import atomic_write_json
        from .planar_grid import sheet_of
        from .rebuild_follow import Anchors, follow_marks
        apply_moves(out_dir, carried.get("cities") or [], named.get("cities") or {})
        anchors = Anchors(result.kept["pairs"], before["names"]["sites"], result.sites,
                          radius_km=grid.radius_km, cell_km=grid.cell_km, sheet=sheet_of(grid))
        follow_marks(out_dir, anchors, write=lambda name, data: atomic_write_json(os.path.join(out_dir, name), data))
    return named


def write_lore(out_dir: str, grid, cfg, result, world_summary: Dict[str, Any],
               named: Mapping[str, Any], generated: Mapping[str, Any], *,
               log: Optional[Callable[[str], None]] = None) -> Dict[str, Any]:
    """The world's lore, its realms' provinces, arms and flags, and the
    Compendium, as a globe's build writes them (world/override.py
    ``_publish``): LoreForge over the flat world's peoples and names, the
    realms divided among their towns and the provinces below them, the
    reference populations read back
    from the saved archive, the markets and garrisons, the author's lore
    edits laid over, then ``world_lore.json``, the Compendium vault and the
    novel handbooks. ``world_summary`` gains ``lore``, ``arms``, ``flags``
    and the measures the lore reads. Returns the lore."""
    from . import flags, heraldry, provinces
    from .codex import build_codex_vault
    from .handbook import build_handbooks, measure_natural_region_links, measure_realm_geography
    from .lore import LoreForge, apply_generated_lore_setting
    from .lore_override import apply_lore_overrides, get_lore_overrides, save_generated_lore
    from .markets import generated as generated_markets
    from .names import installed_specs
    from .population import saved_reference
    from .regiments import stations as regiment_stations
    from .transport_facts import transport_records

    def say(text):
        if log is not None:
            log(text)

    from .planar_grid import measuring, sheet_of
    civ, settle, view = result.civ, result.settle, result.views
    fant = result.fant
    radius = float(grid.radius_km)
    # Provinces, divisions and markets measured straight on the sheet.
    sheet = sheet_of(grid)
    say("forging the lore: histories, faiths, governments and the Compendium")
    # The natural regions on the sheet (world/flat_regions.py): which
    # realms and towns each holds, for the gazetteer's Lands and the links.
    physiography = getattr(result, "physiography", None) or {}
    region_map = physiography.get("region_map")
    regions = physiography.get("regions") or []
    world_summary["realm_geography"] = measure_realm_geography(
        grid, view.land, view.elevation, view.hyd, civ, settle, fant, view.biome_id, named,
        physiographic_region=region_map, physiographic_regions=regions if regions else None)
    world_summary["natural_region_links"] = measure_natural_region_links(
        region_map, regions, world_summary["realm_geography"], world_summary["cradles"],
        world_summary["secondary_centres"], names=named, towns=world_summary.get("towns") or [])
    if physiography:
        world_summary["physiography"] = {key: value for key, value in physiography.items()
                                         if key not in ("region_map", "regions")}
    lore = LoreForge(int(result.story_seed), dict(named), civ, view.hyd, fant, settle,
                     world_summary, nation_brief=getattr(result, "roster", None) or {}
                     ).generate_all_lore()
    lore = apply_generated_lore_setting(lore, cfg)
    save_generated_lore(out_dir, lore, generated_names=generated, names_used=named)
    author = get_lore_overrides(out_dir)
    geometry, raster = provinces.divide(
        np.asarray(settle.realm), view.elevation, view.hyd.drainage_km2, world_summary, lore,
        radius_km=radius, seed=int(cfg.seed),
        size=provinces.clean_overrides(author.get("provinces"))["size"],
        names=named, specs=installed_specs(), sheet=sheet)
    lore["provinces"] = geometry["provinces"]
    provinces.write(out_dir, geometry, raster)
    # Each province divided further, two levels deep unless the author
    # chose otherwise, as on a globe.
    from . import divisions
    political = author.get("provinces") or {}
    if divisions.deepest(political) > 1 and geometry["provinces"]:
        division_geometry, division_rasters = divisions.divide(
            raster, geometry["provinces"], view.elevation, view.hyd.drainage_km2, world_summary,
            radius_km=radius, seed=int(cfg.seed), depth=divisions.depth_of(political),
            size=provinces.clean_overrides(political)["size"], names=named,
            specs=installed_specs(), realm_depths=divisions.realm_depths_of(political), sheet=sheet)
        divisions.write(out_dir, division_geometry, division_rasters)
    else:
        divisions.remove(out_dir)
    # The reference residents, read back from the archive just saved, as
    # every later lore save reads them.
    reference = saved_reference(out_dir, world_summary, lore)
    if reference is not None:
        world_summary["population_reference"] = reference
    lore["realm_settlements"] = regiment_stations(geometry["realms"], world_summary, named)
    with measuring(sheet):
        lore["markets"] = generated_markets(lore, world_summary, geometry["realms"], named, radius,
                                            transport=transport_records(settle, named, grid=grid))
        lore = apply_lore_overrides(lore, author, names=dict(named), regiment_context={
            "summary": world_summary, "realms": geometry["realms"],
            "population": world_summary.get("population_reference"), "previous": []})
    # The Library and World map read the summary title. The generated names
    # above stay intact for later lore edits and rebuilds.
    if lore.get("world_name"):
        world_summary["names"] = {**named, "world": lore["world_name"]}
        world_summary["world_name"] = lore["world_name"]
    world_summary["lore"] = lore
    world_summary["arms"] = heraldry.summary_rows(
        heraldry.write(out_dir, lore=lore, summary=world_summary, seed=int(cfg.seed)))
    world_summary["flags"] = flags.write(out_dir, lore)
    build_codex_vault(out_dir, lore, world_summary)
    build_handbooks(out_dir, lore, world_summary)
    say(f"  {len(lore.get('realms') or [])} realms' histories, "
        f"{len(lore.get('religions') or [])} faiths, {len(geometry['provinces'])} provinces")
    return lore
