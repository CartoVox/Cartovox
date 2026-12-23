"""Editable child maps anchored to a committed parent world.

Regional projects never resample or fork the physical simulation.  They keep
parent-world longitude/latitude coordinates and stable feature identifiers,
while allowing an author to add local notes, pins and routes independently.
"""

from __future__ import annotations

import copy
import math
import os
import threading
import time
from typing import Any, Dict, Mapping

from . import annotations as anno
from .lore_map import build_lore_overlay
from .manifest import atomic_write_json, read_json
from .planar_grid import sheet_of
from .regions import COUNTY_RADII_KM, REGION_VIEWS, _bounds, globe_radius_km, lens_summary


PROJECT_FILE = "regional_projects.json"
SCHEMA_VERSION = 1
#: Geometry each regional annotation contributes to the shared vocabulary.
PIN_KIND = anno.POINT
ROUTE_KIND = anno.LINE

MAX_PINS = 500
MAX_ROUTES = 120

#: Actions that simulate the child map again: seconds of work, done outside
#: the projects-file lock (see `_refine`).
REFINE_ACTIONS = ("refine", "sculpt", "undo_sculpt", "clear_sculpt")

# One lock per world around every read-modify-write of the projects file,
# and one per child map around its refinement. Refining takes seconds; a
# pin saved meanwhile must not be lost when the refinement is written back.
_LOCKS: Dict[tuple, threading.Lock] = {}
_LOCKS_GUARD = threading.Lock()


def _lock(*key: str) -> threading.Lock:
    with _LOCKS_GUARD:
        return _LOCKS.setdefault(key, threading.Lock())


def _file_lock(world_dir: str) -> threading.Lock:
    return _lock("file", os.path.realpath(world_dir))


def _refine_lock(world_dir: str, project_id: str) -> threading.Lock:
    return _lock("refine", os.path.realpath(world_dir), project_id)

_id = anno.identifier
_text = anno.text
_number = anno.number
_colour = anno.colour


def _frame(lat: float, lon: float, radius_km: float, world_dir: str | None = None) -> list[float]:
    """The window a child map shows, as the regional lens frames it on this
    world: on its own globe or its flat sheet; an Earth's without a world."""
    world = () if world_dir is None else (sheet_of(world_dir), globe_radius_km(world_dir))
    return [round(number, 6) for number in _bounds(lat, lon, radius_km, *world)]


def _project_bounds(value: Any, lat: float, lon: float, radius_km: float, world_dir: str | None) -> list[float]:
    """A child map's window. One saved when every world was framed as an Earth
    keeps that window, and the refinement made in it, until it is moved or
    resized."""
    earth = _frame(lat, lon, radius_km)
    try:
        if world_dir is None or (len(value) == 4 and all(
                abs(float(saved) - number) < 1e-4 for saved, number in zip(value, earth))):
            return earth
    except (TypeError, ValueError):
        pass
    return _frame(lat, lon, radius_km, world_dir)


def _normalise_pin(value: Mapping[str, Any]) -> Dict[str, Any]:
    from .pin_icons import clean_icon
    return {
        "id": _text(value.get("id"), 80) or _id("pin"),
        "title": _text(value.get("title"), 120) or "Untitled place",
        "summary": _text(value.get("summary"), 1200),
        "lat": anno.latitude(value.get("lat")),
        "lon": anno.longitude(value.get("lon")),
        "category": _text(value.get("category"), 40) or "author_pin",
        "colour": _colour(value.get("colour"), "#ef886f"),
        # The symbol it is drawn with (world/pin_icons.py); empty is a plain disc.
        "icon": clean_icon(value.get("icon")) or "",
        "player_visible": bool(value.get("player_visible", True)),
        "updated_at": anno.timestamp(value.get("updated_at")),
    }


def _normalise_route(value: Mapping[str, Any]) -> Dict[str, Any]:
    return {
        "id": _text(value.get("id"), 80) or _id("route"),
        "title": _text(value.get("title"), 120) or "Untitled route",
        "notes": _text(value.get("notes"), 1200),
        "coordinates": anno.vertices(value.get("coordinates"),
                                     label="regional route"),
        "colour": _colour(value.get("colour")),
        "player_visible": bool(value.get("player_visible", True)),
        "parent_track_id": _text(value.get("parent_track_id"), 80) or None,
        "updated_at": anno.timestamp(value.get("updated_at")),
    }


def _normalise_project(value: Mapping[str, Any], world_dir: str | None = None) -> Dict[str, Any]:
    now = int(time.time())
    center = value.get("center") or {}
    lat = anno.latitude(center.get("lat", value.get("lat")), limit=89.5)
    lon = anno.longitude(center.get("lon", value.get("lon")))
    # The world's own floor (regions.lens_floor_km) is applied when a child
    # map is made; this is only the bound any world could have.
    radius = _number(value.get("radius_km", 1200), COUNTY_RADII_KM[0], 5000, "radius")
    view = _text(value.get("view"), 40)
    if view not in REGION_VIEWS:
        view = "relief"
    inherited = anno.unique_strings(
        value.get("inherited_feature_ids"), limit=500)
    pins = anno.normalise_children(value.get("pins"), _normalise_pin, MAX_PINS)
    routes = anno.normalise_children(value.get("routes"), _normalise_route,
                                     MAX_ROUTES)
    project = {
        "id": _text(value.get("id"), 80) or _id("regional"),
        "title": _text(value.get("title"), 120) or "Regional project",
        "description": _text(value.get("description"), 2000),
        "notes": _text(value.get("notes"), 12000),
        "center": {"lat": round(lat, 6), "lon": round(lon, 6)},
        "radius_km": round(radius),
        "bounds": _project_bounds(value.get("bounds"), lat, lon, radius, world_dir),
        "view": view,
        "inherited_feature_ids": inherited,
        "pins": pins,
        "routes": routes,
        "parent_world_id": _text(value.get("parent_world_id"), 120),
        "parent_revision": _text(value.get("parent_revision"), 80) or None,
        "created_at": int(value.get("created_at") or now),
        "updated_at": int(value.get("updated_at") or now),
    }
    # A child map opened on a realm or a division (world/divisions.py)
    # remembers which, so opening it again reopens this map.
    region_id = _text(value.get("region_id"), 120)
    if region_id:
        project["region_id"] = region_id
    # A county lens opened from another child map remembers it, so the way
    # back up leads there rather than to the world.
    parent_project_id = _text(value.get("parent_project_id"), 80)
    if parent_project_id:
        project["parent_project_id"] = parent_project_id
    changes = _rebuild_changes(value.get("rebuild_changes"))
    if changes:
        project["rebuild_changes"] = changes
    # A refinement (world/regional_refinement.py) belongs to the child map;
    # its arrays are a cache beside the world, simulated again on request.
    from world.regional_refinement import normalise_record
    refinement = normalise_record(value.get("refinement"))
    if refinement:
        project["refinement"] = refinement
    # Strokes sculpted on the refined ground (world/regional_sculpt.py) are
    # the child map's own: they outlive a refinement made stale by a world
    # rebuild, and are laid on the ground again when it is refined again.
    from .regional_sculpt import normalise_edits
    edits = normalise_edits(value.get("refined_edits"))
    if edits:
        project["refined_edits"] = edits
    return project


def _rebuild_changes(value: Any) -> Dict[str, Any] | None:
    """What the last rebuild that changed this region changed (world/rebuild_follow.py).

    Kept until the author dismisses it (action ``dismiss_rebuild_changes``).
    """
    if not isinstance(value, Mapping):
        return None
    lines = [_text(line, 400) for line in (value.get("lines") or [])[:8] if isinstance(line, str)]
    lines = [line for line in lines if line]
    return {"at": anno.timestamp(value.get("at")), "lines": lines} if lines else None


def _decorate(world_dir: str, data: Dict[str, Any]) -> Dict[str, Any]:
    result = copy.deepcopy(data)
    from .regions import regional_view_options
    from .regional_art import ART_VIEWS
    result["views"] = regional_view_options(world_dir)
    result["art_directions"] = copy.deepcopy([
        direction for key, direction in ART_VIEWS.items()
        if any(row["id"] == key for row in result["views"])])
    # Most worlds do not have a child map yet.  Avoid rebuilding the complete
    # lore overlay on every world-open merely to return an empty project list.
    if not result["projects"]:
        return result
    overlay = build_lore_overlay(world_dir)
    by_id = {row["id"]: row for row in overlay.get("features") or []}
    from world.regional_refinement import is_fresh, roads_near
    from .regional_inheritance import factor_options, status, parent_for
    from .regions import COUNTY_RADII_KM, radius_options, world_grid
    grid = world_grid(world_dir)
    # The county lens: the smallest lens this world shows honestly, when it
    # has one below the regional sizes (None on a coarse world).
    county = [radius for radius in radius_options(world_dir) if radius in COUNTY_RADII_KM]
    result["county_radius_km"] = county[0] if county else None
    projects = {row["id"]: row for row in data["projects"]}
    for project in result["projects"]:
        # The factors this child map can be refined at, with their cell size.
        project["refine_options"] = factor_options(world_dir, project, grid, projects)
        inheritance = status(world_dir, project, projects)
        if inheritance:
            project["inheritance"] = inheritance
        # The world's roads across this map, drawn over any view; a fresh
        # refinement draws its own, routed on its ground, instead.
        project["world_roads"] = roads_near(overlay, project["bounds"])
        project["inherited_features"] = [
            by_id[feature_id] for feature_id in project["inherited_feature_ids"]
            if feature_id in by_id
        ]
        if inheritance and inheritance["ready"]:
            parent = parent_for(project, projects)
            sites = parent["refinement"].get("settlements") or {}
            project["inherited_features"] = [
                {**row, "lat": sites[row["id"]]["lat"], "lon": sites[row["id"]]["lon"],
                 "source_project_id": parent["id"]} if row["id"] in sites else row
                for row in project["inherited_features"]]
            project["world_roads"] = [{**road, "lines": [road["coordinates"]]}
                                      for road in parent["refinement"].get("roads") or []]
        # Parent annotations stay in their owning map. Descendants display
        # them read-only, with the nearest ancestor taking precedence by ID.
        from .regional_inheritance import inherited_annotations
        project.update(inherited_annotations(project, projects))
        refinement = project.get("refinement")
        if refinement:
            refinement["stale"] = not is_fresh(world_dir, project, _projects=projects)
            sites = refinement.get("settlements") or {}
            if not refinement["stale"] and sites:
                # On a refined map a town stands where the refined ground
                # put it, inside its own parent cell.
                project["inherited_features"] = [
                    {**row, "lat": sites[row["id"]]["lat"], "lon": sites[row["id"]]["lon"],
                     "refined_site": True} if row["id"] in sites else row
                    for row in project["inherited_features"]]
        if project.get("region_id"):
            from .divisions import region_outline
            outline = region_outline(world_dir, project["region_id"])
            if outline:
                if refinement and not refinement["stale"] and refinement.get("region_rings"):
                    # A realm's border on a refined map follows the refined
                    # ground; its provinces' borders are still the world's.
                    outline = {**outline, "rings": refinement["region_rings"], "refined": True}
                project["region_outline"] = outline
        project["missing_feature_ids"] = [
            feature_id for feature_id in project["inherited_feature_ids"]
            if feature_id not in by_id
        ]
    return result


def pin_shape(pin: Mapping[str, Any]) -> Dict[str, Any]:
    """A regional pin in the shared geometry vocabulary."""
    return anno.point_shape(pin)


def route_shape(route: Mapping[str, Any]) -> Dict[str, Any]:
    """A regional route in the shared geometry vocabulary."""
    return anno.line_shape(route)


def _normalise_all(rows: Any, world_dir: str) -> tuple[list[Dict[str, Any]], int]:
    return anno.normalise_all(rows, lambda row: _normalise_project(row, world_dir))


def load_regional_projects(world_dir: str, *, decorate: bool = True) -> Dict[str, Any]:
    raw = read_json(os.path.join(world_dir, PROJECT_FILE), {}) or {}
    projects, skipped = _normalise_all(raw.get("projects"), world_dir)
    active = anno.resolve_active(projects, raw.get("active_id"))
    data = {"schema_version": SCHEMA_VERSION, "active_id": active,
            "projects": projects, "skipped_records": skipped}
    return _decorate(world_dir, data) if decorate else data


def _write_projects(world_dir: str, data: Mapping[str, Any]) -> tuple[Dict[str, Any], int]:
    projects, skipped = _normalise_all(data.get("projects"), world_dir)
    projects = projects[:80]
    active = anno.resolve_active(projects, data.get("active_id"))
    payload = {"schema_version": SCHEMA_VERSION, "active_id": active,
               "projects": projects}
    atomic_write_json(os.path.join(world_dir, PROJECT_FILE), payload)
    return payload, skipped


def _decorated(world_dir: str, payload: Dict[str, Any], skipped: int) -> Dict[str, Any]:
    decorated = _decorate(world_dir, payload)
    decorated["skipped_records"] = skipped
    return decorated


def save_regional_projects(world_dir: str, data: Mapping[str, Any]) -> Dict[str, Any]:
    with _file_lock(world_dir):
        payload, skipped = _write_projects(world_dir, data)
    return _decorated(world_dir, payload, skipped)


def _find(data: Dict[str, Any], project_id: str) -> Dict[str, Any]:
    project = next((row for row in data["projects"]
                    if row["id"] == project_id), None)
    if project is None:
        raise KeyError("Regional project not found")
    return project


def update_regional_projects(world_dir: str,
                             command: Mapping[str, Any]) -> Dict[str, Any]:
    action = str(command.get("action") or "update")
    if action in REFINE_ACTIONS:
        return _refine(world_dir, command, action)
    with _file_lock(world_dir):
        payload, skipped = _update(world_dir, command, action)
    return _decorated(world_dir, payload, skipped)


def _update(world_dir: str, command: Mapping[str, Any], action: str) -> tuple[Dict[str, Any], int]:
    """One quick read-modify-write of the projects file, under its lock."""
    data = load_regional_projects(world_dir, decorate=False)
    if action == "open_region":
        # A child map of one realm or division, framed on its ground: the
        # one already made for it if there is one, else a new one.
        from .divisions import region_frame
        frame = region_frame(world_dir, _text(command.get("region_id"), 120))
        existing = next((row for row in data["projects"] if row.get("region_id") == frame["region_id"]), None)
        if existing is not None:
            data["active_id"] = existing["id"]
            return _write_projects(world_dir, data)
        command = {**command, "title": command.get("title") or frame["title"],
                   "lat": frame["center"]["lat"], "lon": frame["center"]["lon"],
                   "radius_km": frame["radius_km"], "region_id": frame["region_id"]}
        action = "create"
    if action == "create":
        # Without a location this reached float(None) and put a raw Python
        # TypeError in front of the author.
        try:
            lat = anno.latitude(command.get("lat"), limit=89.5)
            lon = anno.longitude(command.get("lon"))
        except ValueError as exc:
            raise ValueError(
                "Pick a location on the map before creating a regional "
                "project") from exc
        lens = lens_summary(world_dir, lat, lon,
                            command.get("radius_km", 1200))
        manifest = read_json(os.path.join(world_dir, "world.json"), {}) or {}
        project = _normalise_project({
            "title": command.get("title") or lens["title"],
            "description": command.get("description") or ". ".join(lens.get("narrative") or []),
            "center": lens["center"], "radius_km": lens["radius_km"],
            "bounds": lens["bounds"], "view": command.get("view") or "relief",
            "inherited_feature_ids": [row["id"] for row in lens.get("nearby_features") or []],
            "parent_world_id": os.path.basename(os.path.realpath(world_dir)),
            "parent_revision": manifest.get("active_revision"),
            "region_id": command.get("region_id"),
            "parent_project_id": command.get("parent_project_id"),
        }, world_dir)
        if project.get("parent_project_id"):
            from .regional_inheritance import parent_for
            parent_for(project, {row["id"]: row for row in data["projects"]})
        data["projects"].append(project)
        data["active_id"] = project["id"]
    elif not data["projects"]:
        raise ValueError("Create a regional project first")
    elif action == "activate":
        project = _find(data, _text(command.get("project_id"), 80))
        data["active_id"] = project["id"]
    elif action == "delete":
        project_id = _text(command.get("project_id"), 80)
        _find(data, project_id)
        data["projects"] = [row for row in data["projects"] if row["id"] != project_id]
        # Its hotspots were drawn on this map and nowhere else.
        from .world_hotspots import drop_map
        drop_map(world_dir, project_id)
        from world.regional_refinement import discard
        discard(world_dir, project_id)
        if data["active_id"] == project_id:
            data["active_id"] = data["projects"][0]["id"] if data["projects"] else None
    else:
        project = _find(data, _text(command.get("project_id") or data.get("active_id"), 80))
        if action == "update":
            merged = {**project, **copy.deepcopy(dict(command.get("updates") or {}))}
            updated = _normalise_project(merged, world_dir)
            if updated.get("parent_project_id"):
                from .regional_inheritance import parent_for
                parent_for(updated, {row["id"]: row for row in data["projects"]})
            project.update(updated)
        elif action == "save_pin":
            pin = _normalise_pin(command.get("pin") or {})
            project["pins"] = [row for row in project["pins"] if row["id"] != pin["id"]]
            project["pins"].append(pin)
        elif action == "delete_pin":
            pin_id = _text(command.get("pin_id"), 80)
            project["pins"] = [row for row in project["pins"] if row["id"] != pin_id]
        elif action == "save_route":
            route = _normalise_route(command.get("route") or {})
            project["routes"] = [row for row in project["routes"] if row["id"] != route["id"]]
            project["routes"].append(route)
        elif action == "delete_route":
            route_id = _text(command.get("route_id"), 80)
            project["routes"] = [row for row in project["routes"] if row["id"] != route_id]
        elif action == "dismiss_rebuild_changes":
            project.pop("rebuild_changes", None)
        elif action == "clear_refinement":
            from world.regional_refinement import discard
            project.pop("refinement", None)
            discard(world_dir, project["id"])
        elif action == "refresh_inherited_features":
            lens = lens_summary(world_dir, project["center"]["lat"],
                                project["center"]["lon"], project["radius_km"])
            project["inherited_feature_ids"] = [
                row["id"] for row in lens.get("nearby_features") or []]
        else:
            raise ValueError("Unknown regional project action")
        project["updated_at"] = int(time.time())
    return _write_projects(world_dir, data)


def _refinement_cost(world_dir, project, projects, factor):
    from .job_costs import cost, machine_room, refinement_cost
    from .regional_inheritance import factor_options, parent_for
    from .regional_refinement_geometry import _extent, fit_factor
    from .regional_refinement_settings import FACTORS
    from .regions import world_grid
    from .ui_text import Text

    grid = world_grid(world_dir)
    if grid is None:
        raise ValueError("This world has no saved grid to refine")
    height, width, _ = grid
    bounds = project["bounds"]
    parent = parent_for(project, projects) if project.get("parent_project_id") else None
    if parent:
        options = factor_options(world_dir, project, grid, projects)
        eligible = [row["factor"] for row in options if row["factor"] <= factor]
        if factor not in FACTORS or not eligible:
            from .regional_inheritance import status
            inheritance = status(world_dir, project, projects)
            raise ValueError(inheritance["message"] if not inheritance["ready"] else
                             "The child must retain at least its parent's resolution, within the world's 16x limit.")
        source = parent["refinement"]
        source_factor = int(source["factor"])
        parent_cells = math.prod(source["shape"])
    else:
        chosen = fit_factor(bounds, factor, height, width)
        eligible = [candidate for candidate in FACTORS if candidate <= chosen]
        source_factor = 1
        parent_cells = height * width
    rows, cols = _extent(bounds, height * source_factor, width * source_factor)

    def at(target):
        relative = target // source_factor
        return refinement_cost(math.ceil(rows) * math.ceil(cols) * relative ** 2, parent_cells)

    peak, seconds = at(eligible[-1])
    smaller = ((Text("Choose {factor}× refinement.", factor=level), at(level)[0])
               for level in reversed(eligible[:-1]))
    return cost(peak, seconds, room=machine_room(reclaim=False), smaller=smaller,
                fallback=Text("Choose a smaller region or free some memory."))


def _refine(world_dir: str, command: Mapping[str, Any], action: str) -> Dict[str, Any]:
    """Refine or sculpt a child map without holding the projects file.

    The child map is read under the file lock, simulated (seconds) with the
    file free, and the new record is merged into the file as it is then:
    pins, routes and other child maps saved meanwhile are kept. Refinements
    of one child map queue behind each other, so a sculpting stroke is laid
    on the strokes before it.
    """
    from world.regional_refinement_settings import DEFAULT_FACTOR, FACTORS
    from world.regional_refinement import discard, is_fresh, refine_project

    with _file_lock(world_dir):
        data = load_regional_projects(world_dir, decorate=False)
        if not data["projects"]:
            raise ValueError("Create a regional project first")
        project_id = _find(data, _text(command.get("project_id") or data.get("active_id"), 80))["id"]
    with _refine_lock(world_dir, project_id):
        with _file_lock(world_dir):
            data = load_regional_projects(world_dir, decorate=False)
            project = copy.deepcopy(_find(data, project_id))
        base_bounds = list(project["bounds"])
        base_edits = list(project.get("refined_edits") or [])
        if action == "refine":
            # A finer simulation of this child map, nested in the world:
            # at the factor asked for, or ("auto") the finest it fits.
            asked = command.get("factor") or DEFAULT_FACTOR
            if asked == "auto":
                from .regional_inheritance import factor_options
                from .regions import world_grid
                grid = world_grid(world_dir)
                if grid is None:
                    raise ValueError("This world has no saved grid to refine")
                options = factor_options(world_dir, project, grid,
                                         {row["id"]: row for row in data["projects"]})
                if not options:
                    from .regional_inheritance import status
                    inheritance = status(world_dir, project)
                    raise ValueError(inheritance["message"] if inheritance and not inheritance["ready"]
                                     else "This working map is too large to refine. Choose a smaller radius.")
                asked = options[-1]["factor"]
            try:
                factor = int(asked)
            except (TypeError, ValueError) as exc:
                raise ValueError(f"Refinement must be one of {FACTORS}") from exc
        else:
            # Sculpting shapes this child map's refined ground only: the
            # stroke is kept with the child map and the refinement is
            # simulated again with it. The world is not touched.
            from .regional_sculpt import MAX_EDITS, normalise_edit
            record = project.get("refinement")
            if not record or not is_fresh(world_dir, project):
                raise ValueError("Refine this working map first: sculpting shapes its refined ground")
            edits = list(base_edits)
            if action == "sculpt":
                if len(edits) >= MAX_EDITS:
                    raise ValueError(f"A working map keeps at most {MAX_EDITS} sculpting strokes")
                edits.append(normalise_edit(command.get("edit")))
            elif action == "undo_sculpt":
                edits = edits[:-1]
            else:
                edits = []
            project["refined_edits"] = edits
            factor = int(record.get("requested_factor") or record.get("factor"))
        if action == "refine":
            forecast = _refinement_cost(world_dir, project,
                                        {row["id"]: row for row in data["projects"]}, factor)
            if forecast["fits"] is False or command.get("estimate_only") is True:
                return {"cost": forecast}
        refinement = refine_project(world_dir, project, factor)
        with _file_lock(world_dir):
            data = load_regional_projects(world_dir, decorate=False)
            current = next((row for row in data["projects"] if row["id"] == project_id), None)
            if current is None:
                # Deleted while it was being refined: its cache goes too.
                discard(world_dir, project_id)
                raise KeyError("Regional project not found")
            if (list(current["bounds"]) != base_bounds
                    or list(current.get("refined_edits") or []) != base_edits
                    or current.get("parent_project_id") != project.get("parent_project_id")):
                raise ValueError("This working map was changed while it was being "
                                 "refined; refine it again")
            from world.regional_refinement import parent_stamp, overlay_stamp
            from .regional_inheritance import parent_fingerprint
            parent = next((row for row in data["projects"]
                           if row["id"] == refinement.get("source_project_id")), None)
            if (refinement["parent_stamp"] != parent_stamp(world_dir)
                    or refinement["overlay_stamp"] != overlay_stamp(world_dir)
                    or (refinement.get("source_project_id") and
                        (parent is None or not is_fresh(world_dir, parent)
                         or parent_fingerprint(parent) != refinement["source_fingerprint"]))):
                raise ValueError("The parent changed while this working map was being refined. Refine again.")
            current["refinement"] = refinement
            if action != "refine":
                current["refined_edits"] = project["refined_edits"]
            current["updated_at"] = int(time.time())
            payload, skipped = _write_projects(world_dir, data)
            from world.regional_refinement import prune
            prune(world_dir, current)
    return _decorated(world_dir, payload, skipped)
