"""What the author drew and wrote into a flat world's peoples
(docs/design/flat-worlds.md, P6).

A globe's rebuild of its peoples (world/override.py ``_simulate_peoples``)
reads the author's own peoples before and around the model's: the realm
roster (``nation_brief.json``: homelands pinned, borders traced, names
locked, strength, naval reach and natural borders), the cities and borders
drawn on a canvas (``terrain_import_recipe.json``), and the Sculptor's and
Nations panel's staged edits (``overrides.json`` ``feature_removals``:
settlements moved, added or removed, realms painted, merged or removed,
roads rerouted, kept or drawn, walls drawn). A flat world's peoples
(world/flat_peoples.py ``flat_civilisation``) read the same files through
this module, in the same order, with every distance measured on the sheet
(the plane branches of world/nation_brief.py, world/drawn_rivers.py,
world/settlement.py and world/walls.py).

:func:`read` gathers it once; :func:`anchors` pins the roster's homelands
and the drawn cities before the hearths are chosen; :func:`shape_places`
applies the settlement and realm edits once they are; :func:`configure`
hands the settlements the roster's powers, the route edits, the drawn roads
and walls; :func:`finish` applies the realm edits after them; and
:func:`lock_names` writes the roster's names where the names are read
(``name_choices.json``) and its report (``nation_brief_report.json``).
"""

from __future__ import annotations

import os
from types import SimpleNamespace
from typing import Any, Callable, Dict, List, Optional

import numpy as np


def read(out_dir: Optional[str]) -> SimpleNamespace:
    """The author's peoples in ``out_dir`` (none for a new world)."""
    empty = SimpleNamespace(roster={"realms": []}, drawn_cities=[], drawn_realms=[],
                            operations=[], realm_id_powers={})
    if not out_dir or not os.path.isdir(out_dir):
        return empty
    from .drawn_rivers import drawn_cities_from_recipe, drawn_realms_from_recipe
    from .edit_schema import normalise_overrides
    from .manifest import read_json
    from .nation_brief import load_roster, powers_by_realm
    roster = load_roster(out_dir)
    drawn_realms = drawn_realms_from_recipe(out_dir)
    # A border traced on a saved world (the Sculptor's Realm tool writes it
    # onto the roster) holds the ground inside it, as on a globe.
    traced = {str(realm.get("name") or "").strip().lower() for realm in drawn_realms}
    drawn_realms += [
        {"name": realm["name"], "colour": realm.get("colour") or "#e4b85f",
         "points": realm["border"]}
        for realm in roster.get("realms") or []
        if realm.get("border") and str(realm.get("name") or "").strip().lower() not in traced]
    overrides = normalise_overrides(read_json(os.path.join(out_dir, "overrides.json"), {}) or {})
    return SimpleNamespace(
        roster=roster, drawn_cities=drawn_cities_from_recipe(out_dir), drawn_realms=drawn_realms,
        operations=list(overrides.get("feature_removals") or []),
        realm_id_powers=powers_by_realm(read_json(os.path.join(out_dir, "lore_overrides.json"),
                                                  {}) or {}))


def anchors(grid, cfg, view, author: SimpleNamespace,
            say: Callable[[str], None]) -> SimpleNamespace:
    """The roster's homelands and the drawn cities as hearth anchors, on the
    ground the model scores (world/nation_brief.py ``Ground``)."""
    from .biomes import BIOME_NAMES
    from .civilization import Civilization
    from .drawn_rivers import town_anchors
    from .nation_brief import Ground, anchors as nation_anchors, unhomed_realms
    roster, cities = author.roster, author.drawn_cities
    pinned: List[Dict[str, Any]] = []
    ground = None
    if roster.get("realms") or cities:
        scored = Civilization(
            grid, cfg, view.elevation, view.land, view.clim, view.hyd, view.biome_id,
            view.canopy, view.aridity, surface=view.surface, resources=view.resources,
            groundwater=view.groundwater)
        scored.score()
        ground = Ground(grid, view.land, suitability=scored.suitability, biome_id=view.biome_id,
                        biome_names=BIOME_NAMES,
                        resource=getattr(view.resources, "prospectivity", None))
        if roster.get("realms"):
            pinned = nation_anchors(roster, ground)
            say(f"  realm roster: {len(roster['realms'])} realms, {len(pinned)} homelands pinned")
        if cities:
            capitals = [realm.get("capital") for realm in roster.get("realms") or []
                        if realm.get("capital")]
            pinned += town_anchors(cities, ground, primary_capitals=capitals,
                                   taken=[anchor["index"] for anchor in pinned])
    return SimpleNamespace(anchors=pinned, adopt=unhomed_realms(roster, pinned), ground=ground)


def shape_places(grid, cfg, civ, author: SimpleNamespace, placed: SimpleNamespace,
                 out_dir: Optional[str], say: Callable[[str], None]) -> Dict[str, Any]:
    """The settlement and realm edits on the hearths and towns just chosen:
    moved, added and removed places, removed realms and "only the realms I
    draw". Returns the edit report's ``civilization`` and the realm removals."""
    from .feature_edits import (apply_civilization_feature_changes, apply_realm_removals,
                                apply_realm_source)
    report = {"civilization": apply_civilization_feature_changes(grid, civ, author.operations),
              "realm_removals": apply_realm_removals(grid, civ, author.operations)}
    source = apply_realm_source(civ, cfg)
    if source["stepped_down"] or (source["source"] == "authored"
                                  and getattr(cfg, "civilisation", "full") != "none"):
        say(f"  only the realms you drew: {source['kept']} kept, "
            f"{source['stepped_down']} generated hearths are towns")
    if (getattr(cfg, "civilisation", "full") == "none"
            and (author.roster.get("realms") or author.drawn_cities)):
        say(f"  Towns and settlements is set to no peoples at all, so the "
            f"{len(author.roster.get('realms') or [])} realms and "
            f"{len(author.drawn_cities)} cities you drew or described were left out")
    if author.drawn_cities and out_dir and placed.ground is not None:
        from .drawn_rivers import write_placement_report
        report_rows = write_placement_report(
            out_dir, author.drawn_cities, civ, placed.ground,
            roster=author.roster if author.roster.get("realms") else None,
            anchors=placed.anchors)
        say(f"  {report_rows['placed_count']} of {report_rows['count']} drawn cities stand "
            f"where they were drawn")
    return report


def configure(settle, author: SimpleNamespace, grid) -> None:
    """The roster's and the Nations panel's powers, the route edits, and the
    roads and walls the author drew, handed to the settlements before they run."""
    from .feature_edits import configure_author_roads, configure_route_feature_changes
    from .nation_brief import powers_by_id
    from .walls import configure_author_walls
    settle.realm_powers = powers_by_id(author.roster)
    settle.realm_id_powers = author.realm_id_powers
    configure_route_feature_changes(grid, settle, author.operations)
    configure_author_roads(settle, author.operations)
    if settle.author_river_services:
        # Use the sheet atlas's reach ids when validating both landings.
        from .flat_atlas import river_reaches
        h = settle.hyd
        h.river_reaches = river_reaches(
            h.is_river & settle.land, h.channel_downstream, h.drainage_km2,
            h.discharge_mean_m3s, elevation=h.elev, land=settle.land,
            discharge_min_m3s=h.discharge_min_m3s, discharge_peak_m3s=h.discharge_peak_m3s,
            cell_km=grid.cell_km, wraps=(grid.wraps, grid.wraps_y), cfg=settle.cfg)
    configure_author_walls(settle, author.operations)
    from .canals import configure_author_canals
    configure_author_canals(settle, author.operations)


def finish(grid, land, settle, author: SimpleNamespace, report: Dict[str, Any],
           say: Callable[[str], None]) -> Dict[str, Any]:
    """The realm edits after the settlements ran, and the edit report as a
    globe's build saves it (``feature_edits``)."""
    from .feature_edits import (apply_realm_feature_changes, report_author_roads,
                                report_route_feature_changes)
    from .canals import report_author_canals
    from .walls import report_author_walls
    operations = author.operations
    from .trade_features import apply_promotions
    apply_promotions(settle)
    settlement = (report_route_feature_changes(settle, operations)
                  + report_author_roads(settle, operations)
                  + report_author_walls(settle, operations)
                  + report_author_canals(settle, operations)
                  + report.pop("realm_removals", [])
                  + apply_realm_feature_changes(grid, land, settle, operations))
    drawn = sum(1 for key in getattr(settle, "road_drawn", []) or [] if key)
    walls = len(getattr(settle, "walls", []) or [])
    if drawn or walls:
        say(f"  {drawn} of the roads and {walls} walls are yours")
    return {"requested": len(_enabled(operations)), "civilization": report.get("civilization") or [],
            "settlement": settlement, "hydrology": [], "ecology": [], "fantasy": []}


def _enabled(operations) -> list:
    from .edit_schema import enabled_operations
    return list(enabled_operations(operations))


def lock_names(out_dir: Optional[str], grid, author: SimpleNamespace, civ, settle, view,
               cfg, fant, say: Callable[[str], None]) -> None:
    """The roster checked against the world this build made
    (``nation_brief_report.json``) and its names, with the drawn towns',
    locked in ``name_choices.json`` before the names are published, as a
    globe's build locks them."""
    if not out_dir:
        return
    roster = author.roster
    pinned_towns = any(record.get("pinned_name") for record in
                       list(civ.secondary) + list(getattr(civ, "towns", []) or []))
    if roster.get("realms") or pinned_towns:
        _lock_roster(out_dir, grid, roster, civ, settle, view, cfg, fant, say)
    # A realm name read off the author's imported map and accepted names
    # the realm the world grew under it, as on a globe (world/map_text.py);
    # a frame degree is a cell's place on the sheet, so it reads unchanged.
    from .map_text import lock_realm_names
    read = lock_realm_names(out_dir, getattr(settle, "realm", None))
    if read["named"] or read["unplaced"] or read["taken"]:
        say(f"  realm names read off the map: {len(read['named'])} named their realm"
            + (f"; not over any realm: {', '.join(read['unplaced'])}" if read["unplaced"] else "")
            + (f"; a realm already named: {', '.join(read['taken'])}" if read["taken"] else ""))


def _lock_roster(out_dir: str, grid, roster, civ, settle, view, cfg, fant,
                 say: Callable[[str], None]) -> None:
    """The roster's report and its names, and the drawn towns', locked."""
    from .biomes import BIOME_NAMES
    from .drawn_rivers import city_sites_from_recipe
    from .manifest import atomic_write_json
    from .nation_brief import Ground, name_locks, reconcile, resolve_name_locks
    from .naming import load_name_choices, save_name_choices
    from .planar_grid import measuring, sheet_of
    from .ui_text import Text
    choices = load_name_choices(out_dir)
    if roster.get("realms"):
        report = reconcile(roster, Ground(
            grid, view.land, suitability=civ.suitability, biome_id=view.biome_id,
            biome_names=BIOME_NAMES, resource=getattr(view.resources, "prospectivity", None),
            fantasy=getattr(fant, "intensity", None)),
            founded=[record.get("nation_realm_id") for record in civ.cradles
                     if record.get("nation_realm_id")],
            unfounded_reason=(Text("Realms & settlements is set to no peoples at all")
                              if getattr(cfg, "civilisation", "full") == "none" else ""))
        atomic_write_json(os.path.join(out_dir, "nation_brief_report.json"), report)
        say(f"  realm roster checked: {report['counts']['satisfied']} satisfied, "
            f"{report['counts']['compromised']} compromised, "
            f"{report['counts']['impossible']} impossible")
        choices["entities"].update(name_locks(roster)["entities"])
    with measuring(sheet_of(grid)):
        resolved = resolve_name_locks(roster, civ.cradles, civ.secondary,
                                      getattr(civ, "towns", []) or [],
                                      np.asarray(getattr(settle, "realm", None)),
                                      city_sites_from_recipe(out_dir))
    choices["entities"].update(resolved["entities"])
    save_name_choices(out_dir, choices)
