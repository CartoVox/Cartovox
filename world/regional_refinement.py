"""Regional refinement: a finer simulation of one child map, nested in its world.

The HD region (`world.downscale`) answers "what might this rectangle look
like closer up?" for as long as the author looks at it. A refinement is the
same idea made into part of the world: a regional child map re-simulated at
2 to 16 times the parent's resolution, saved with the child map, and drawn
from its own data -- relief, rivers, rainfall and biomes -- wherever that
child map is shown.

What makes it a *nested* simulation rather than a sharper picture is that
the parent world supplies its boundary conditions, and the refinement is
checked against them:

* **Terrain.** Sub-cell relief is generated (fractal detail scaled by the
  relief the parent already has there), cut by stream-power erosion at the
  fine cell size, and corrected so every parent cell's mean height survives.
  The correction is spread smoothly, not per block, so no cell edges show.
* **Coast.** Wherever a parent cell and all its neighbours are land (or all
  sea) the fine cells stay land (or sea). Only the band of parent cells that
  touch the coast is free, so the refined shoreline stays within one parent
  cell of the parent's and gains its bays and headlands there. What the
  world saved below its cell size is drawn too (world/regional_coasts.py):
  fjords and drowned valleys reach inland up the child's own valleys, each
  parent land cell staying mostly land, and worn shores get their headlands,
  cliffs and platforms.
* **Rivers.** Every parent river's course is burned into the fine terrain as
  a shallow corridor half a parent cell wide (the AGREE method), so the
  trunk rivers run where the world says they do while the fine relief picks
  the exact line. Water leaves the window only where the parent's water
  leaves it; a river entering from outside brings its whole upstream
  catchment and discharge with it. Tributaries are not drawn: they are
  where water goes on the refined ground.
* **Climate.** Temperature follows the fine terrain by the world's own lapse
  rate; rainfall is redistributed onto windward slopes and away from lee
  slopes. Both are conserved per parent cell, so the refinement agrees with
  the parent at its edges and only moves heat and water about inside a cell.
* **Biomes.** Each fine cell takes whichever biome of its parent cell and the
  eight around it has the climate closest to the fine cell's own (analogue
  downscaling). A boundary therefore moves to where the finer climate puts
  it, but no biome the parent does not have nearby is invented. The
  exceptions are the two lines the fine relief genuinely resolves: the tree
  line, and the 10 C polar line. A fine cell takes only a class drawn on
  its own side of it, so no tundra or ice where its own warmest month
  reaches 10 C and no forest, steppe or desert where none does; with none
  within two parent cells it takes the classifier's class for that kind of
  ground there (tundra or boreal forest, polar or cold desert).
* **Settlements.** Each town stays in its parent cell and is placed on the
  best ground inside it: by a river if one runs there, on the gentlest
  slope, at the coast if it is a port.

The whole refinement is seeded on the world, the child map's bounds and the
factor, so refining the same child map twice gives the same arrays. It
reads the parent and never writes it: the parent's files are the same bytes
before and after.

Calculations live in the settings, geometry, hydrology, simulation, diagnostics
and render modules; this module owns saved-world reads and atomic publication.
"""

from __future__ import annotations

import json
import math
import os
import re
import shutil
import tempfile
import threading
import time
from typing import Any, Dict, Mapping, Optional

import numpy as np

from world import regional_refinement_simulation as simulation
from world.regional_refinement_diagnostics import measure
from world.regional_refinement_render import render_sheet
from world.regional_refinement_settings import (
    ALGORITHM,
    CACHE_DIR,
    DEFAULT_FACTOR,
    FACTORS,
    MARGIN_CELLS,
    PARENT_FIELDS,
    REFINED_VIEWS,
    SCHEMA_VERSION,
)
from .windows_safe import replace_file


# ---------------------------------------------------------------------------
# A child map's refinement, saved and served
# ---------------------------------------------------------------------------

_SAFE = re.compile(r"[^A-Za-z0-9_.-]+")


#: Arrays kept for a refinement. Enough to draw every refined sheet and to
#: measure it again; the rest is simulated on request.
SAVED_ARRAYS = ("elevation", "land", "lake", "lake_shown", "salt_pan", "receiver",
                "drainage_km2", "discharge_m3s", "is_river", "river_drawn", "temperature_c",
                "precip_mm", "biome_id", "dx_km", "realm", "canopy", "filled",
                "temp_warmest", "temp_coldest", "runoff_annual_mm", "wind_u", "wind_v",
                "soil_rockiness", "soil_drainage", "discharge_peak_m3s", "mean_flow_m3s",
                "coast_kind")


def refinement_dir(world_dir: str, project_id: str, input_digest: str = "") -> str:
    safe = _SAFE.sub("_", str(project_id))[:80] or "project"
    root = os.path.join(world_dir, CACHE_DIR, safe)
    if input_digest:
        return os.path.join(root, "generation-" + _SAFE.sub("_", str(input_digest))[:80])
    return root


def parent_stamp(world_dir: str) -> list:
    from .manifest import saved_world_stamp

    return [list(row) for row in saved_world_stamp(world_dir)]


def overlay_stamp(world_dir: str) -> list:
    """Inputs that can move inherited towns, realms or authored transport."""
    from .freshness import source_record

    return [source_record(world_dir, name) for name in (
        "world_summary.json", "world_lore.json", "world_features.geojson", "overrides.json",
        "terrain_import_recipe.json", "terrain_import.json")]


def _parent_fields(world_dir: str):
    from .config import load_saved_config
    from .manifest import read_json

    data_path = os.path.join(world_dir, "world_data.npz")
    if not os.path.isfile(data_path):
        raise FileNotFoundError("This world has no saved data grid")
    saved = read_json(os.path.join(world_dir, "world_config.json"), {}) or {}
    cfg, _report = load_saved_config(saved)
    with np.load(data_path, allow_pickle=False) as archive:
        fields = {name: np.asarray(archive[name]) for name in PARENT_FIELDS
                  if name in archive.files}
        if "lake" in fields and fields["lake"].any():
            fields["lake_displayed"] = _displayed_lakes(world_dir, archive, cfg)
    if "elevation" not in fields:
        raise ValueError("This world's data grid has no elevation")
    return fields, cfg


def _displayed_lakes(world_dir: str, archive, cfg) -> np.ndarray:
    """The parent's lakes its relief sheets draw (world/lake_display.py).

    A general map leaves out small unnamed lakes; the refined relief draws
    the same ones the parent's relief does, so a child map does not show
    lakes its world does not. The refined biomes keep every lake, as the
    parent's biome map does.
    """
    from types import SimpleNamespace

    from .lake_display import select_lakes_for_display
    from .manifest import read_json
    from .sphere import Grid

    summary = read_json(os.path.join(world_dir, "world_summary.json"), {}) or {}

    def optional(name, dtype):
        return np.asarray(archive[name], dtype=dtype) if name in archive.files else None

    lake = np.asarray(archive["lake"], dtype=bool)
    hydro = SimpleNamespace(
        lake=lake,
        salt_pan=optional("salt_pan", bool) if "salt_pan" in archive.files else np.zeros_like(lake),
        lake_id=optional("lake_id", np.int32), lake_regime_id=optional("lake_regime_id", np.int8),
        lake_depth_m=optional("lake_depth_m", float), lake_outlet=optional("lake_outlet", bool),
        lake_nodes=list((summary.get("standing_water") or {}).get("nodes") or []),
        names=summary.get("names") or {})
    grid = Grid(lake.shape[1], lake.shape[0], float(getattr(cfg, "radius_km", 6100.0)))
    return np.asarray(select_lakes_for_display(
        grid, hydro, names=hydro.names,
        profile=getattr(cfg, "lake_display_profile", "balanced")).lake, dtype=bool)


def _overlay(world_dir: str):
    from .lore_map import build_lore_overlay

    try:
        return build_lore_overlay(world_dir)
    except (OSError, ValueError, FileNotFoundError):
        return {}


def _settlements_in(world_dir: str, bounds, overlay=None):
    overlay = _overlay(world_dir) if overlay is None else overlay
    south, north, west, east = bounds
    rows = []
    for feature in overlay.get("features") or []:
        if feature.get("category") not in ("capitals", "settlements", "ports"):
            continue
        lat = float(feature.get("lat", 0.0))
        lon = float(feature.get("lon", 0.0))
        middle = (west + east) / 2.0
        while lon < middle - 180.0:
            lon += 360.0
        while lon > middle + 180.0:
            lon -= 360.0
        if south <= lat <= north and west <= lon <= east:
            rows.append({"id": feature["id"], "lat": lat, "lon": lon,
                         "port": feature.get("category") == "ports"})
    return rows


#: World roads the refinement routes again: the generated roads between
#: capitals and seats, and roads the author drew or imported, which are the
#: world's roads like any other (world/recipe_roads.py).
ROAD_CATEGORIES = ("roads", "railways")


def roads_near(overlay, bounds, margin_deg: float = 0.0) -> list:
    """Transport intersecting the window, including between saved vertices."""
    south, north, west, east = (float(value) for value in bounds)
    middle = (west + east) / 2.0
    out = []
    for route in (overlay or {}).get("routes") or []:
        if route.get("category") not in ROAD_CATEGORIES:
            continue
        lines = [[[float(lon), float(lat)] for lon, lat in segment]
                 for segment in route.get("segments") or [] if len(segment) >= 2]
        near = False
        for line in lines:
            unwrapped = []
            for lon, lat in line:
                anchor = unwrapped[-1][0] if unwrapped else middle
                lon = anchor + (lon - anchor + 180) % 360 - 180
                unwrapped.append((lon, lat))
            from .regional_refinement_places import _clip_pieces
            for shift in (-360, 0, 360):
                points = [(lat - south + margin_deg, lon + shift - west + margin_deg)
                          for lon, lat in unwrapped]
                if list(_clip_pieces(points, north - south + 2 * margin_deg,
                                    east - west + 2 * margin_deg)):
                    near = True
                    break
            if near:
                break
        if near:
            out.append({"id": str(route.get("id")), "name": str(route.get("name") or ""),
                        "kind": str(route.get("kind") or "road"),
                        "category": route["category"],
                        "endpoints": [str(value) for value in route.get("endpoints") or []],
                        "lines": lines})
    return out


def run(world_dir: str, bounds, factor: int = DEFAULT_FACTOR, edits=()) -> Dict[str, Any]:
    """Simulate a refinement of a saved world (reads only) and measure it."""
    timings: Dict[str, float] = {}
    started = time.perf_counter()
    fields, cfg = _parent_fields(world_dir)
    overlay = _overlay(world_dir)
    # Towns and roads are read as far as the window's margin reaches beyond
    # the child map, so a road there still ends at its town's refined site.
    height, width = (int(value) for value in np.shape(fields["elevation"]))
    reach_lat = (MARGIN_CELLS + 1) * 180.0 / height
    reach_lon = (MARGIN_CELLS + 1) * 360.0 / width
    south, north, west, east = (float(value) for value in bounds)
    settlements = _settlements_in(world_dir, [south - reach_lat, north + reach_lat,
                                              west - reach_lon, east + reach_lon], overlay)
    roads = roads_near(overlay, bounds, reach_lat)
    timings["read"] = round(time.perf_counter() - started, 3)
    seed = int(getattr(cfg, "seed", 0))
    result = simulation.simulate(fields, cfg, bounds, factor, seed, settlements=settlements,
                      roads=roads, edits=edits, timings=timings)
    measure_start = time.perf_counter()
    result["measurements"] = measure(result, fields)
    timings["measure"] = round(time.perf_counter() - measure_start, 3)
    timings["total"] = round(time.perf_counter() - started, 3)
    result["timings"] = timings
    result["seed"] = seed
    return result


def _save_arrays(folder: str, result: Mapping[str, Any], input_digest: str = "") -> None:
    os.makedirs(folder, exist_ok=True)
    arrays = {}
    arrays["input_digest"] = np.array(input_digest)
    arrays["inheritance_fields_version"] = np.array(1, dtype=np.int8)
    for name in SAVED_ARRAYS:
        value = result.get(name)
        if value is None:
            continue
        value = np.asarray(value)
        if value.dtype == np.float64:
            value = value.astype(np.float32)
        arrays[name] = value
    window = result["window"]
    arrays["window"] = np.array([window["row0"], window["row1"], window["col0"],
                                 window["col1"], window["factor"]], dtype=np.int64)
    arrays["geometry"] = np.array([window["dlat"], window["dlon"], result["dy_km"],
                                   result["sea_level"],
                                   float((result.get("parent_thresholds") or {}).get("area_km2", 0.0))],
                                  dtype=np.float64)
    fd, temporary = tempfile.mkstemp(prefix=".refinement-", suffix=".npz", dir=folder)
    os.close(fd)
    try:
        np.savez_compressed(temporary, **arrays)
        replace_file(temporary, os.path.join(folder, "refinement.npz"))
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def _load_arrays(folder: str, *, body: Optional[bytes] = None) -> Optional[Dict[str, Any]]:
    # Exporters pass confined bytes and never regenerate a missing simulation.
    import io
    path = os.path.join(folder, "refinement.npz")
    if body is None and not os.path.isfile(path):
        return None
    with np.load(io.BytesIO(body) if body is not None else path, allow_pickle=False) as archive:
        data = {name: np.asarray(archive[name]) for name in archive.files}
    row0, row1, col0, col1, factor = (int(value) for value in data.pop("window"))
    dlat, dlon, dy_km, sea_level, parent_river_km2 = (float(value) for value in data.pop("geometry"))
    data["window"] = {"row0": row0, "row1": row1, "col0": col0, "col1": col1,
                      "factor": factor, "dlat": dlat, "dlon": dlon}
    data["factor"] = factor
    data["dy_km"] = dy_km
    data["sea_level"] = sea_level
    data["parent_river_km2"] = parent_river_km2
    data["input_digest"] = str(data.pop("input_digest", ""))
    data["inheritance_fields_version"] = int(data.pop("inheritance_fields_version", 0))
    for name in ("elevation", "drainage_km2", "temperature_c", "precip_mm", "dx_km", "canopy"):
        if name in data:
            data[name] = data[name].astype(np.float64)
    return data


def _plan_sites(world_dir: str) -> Dict[str, Dict[str, Any]]:
    """The world's capitals and seats as city plans know them, by key."""
    from .city_plans import city_sites
    from .manifest import read_json

    summary = read_json(os.path.join(world_dir, "world_summary.json"), {}) or {}
    realm_grid = None
    path = os.path.join(world_dir, "world_data.npz")
    if os.path.isfile(path):
        with np.load(path, allow_pickle=False) as archive:
            if "realm" in archive.files:
                realm_grid = np.asarray(archive["realm"])
    sites = city_sites(summary.get("names") or {}, list(summary.get("cradles") or []),
                       list(summary.get("secondary_centres") or []),
                       list((summary.get("lore") or {}).get("realms") or []), realm_grid,
                       max_plans=10_000, towns=summary.get("towns") or [])
    return {site["key"]: site for site in sites}


def _city_plans(world_dir: str, result: Mapping[str, Any], sites=None) -> list:
    """A plan for every capital and seat on the refined map, from its refined site."""
    from . import regional_refinement_places as places
    from .city_plans import plan_city, terrain_context
    from .manifest import read_json

    if (read_json(os.path.join(world_dir, 'world_config.json'), {}) or {}).get('generate_city_maps') is False:
        return []

    placed = result.get("settlements") or {}
    sites = _plan_sites(world_dir) if sites is None else sites
    wanted = [key for key in sites if key in placed]
    if not wanted:
        return []
    fields = places.plan_fields(result, _radius_km(world_dir))
    seed = int(result.get("seed") or 0)
    out = []
    for key in wanted:
        site = places.refined_site(sites[key], placed[key], result, fields)
        plan = plan_city(site, terrain_context(site, fields), seed)
        out.append(places.plan_summary(site, plan))
    return out


def _radius_km(world_dir: str) -> float:
    from .manifest import read_json

    config = read_json(os.path.join(world_dir, "world_config.json"), {}) or {}
    return float(config.get("radius_km", 6371.0))


def _region_rings(world_dir: str, project: Mapping[str, Any], result: Mapping[str, Any]):
    """The outline of the realm a child map was opened on, on the refined grid."""
    from . import regional_refinement_places as places

    region_id = str(project.get("region_id") or "")
    if not region_id.startswith("realm:") or result.get("realm") is None:
        return None
    from .divisions import _applied_lore
    from .provinces import _realm_rows
    owners = {str(row["id"]): value for value, row in _realm_rows(_applied_lore(world_dir)).items()}
    value = owners.get(region_id.partition(":")[2])
    if value is None:
        return None
    return places.realm_rings(result["realm"], int(value), result["window"])


def refine_project(world_dir: str, project: Mapping[str, Any],
                   factor: int = DEFAULT_FACTOR) -> Dict[str, Any]:
    """Refine a child map, keep its arrays, and return its record.

    The child map's sculpting strokes (`refined_edits`) are laid on the
    refined ground; they belong to the child map and outlive the record.
    """
    from .regional_sculpt import digest, normalise_edits

    bounds = [float(value) for value in project["bounds"]]
    edits = normalise_edits(project.get("refined_edits"))
    stamp = parent_stamp(world_dir)
    overlay_inputs = overlay_stamp(world_dir)
    result = _run_project(world_dir, project, factor, edits)
    from .regional_inheritance import ALGORITHM as NESTED_ALGORITHM, fingerprint
    inputs = fingerprint({"parent_stamp": stamp, "overlay_stamp": overlay_inputs,
                          "bounds": bounds, "factor": int(factor),
                          "edits_digest": digest(edits),
                          "source_fingerprint": result.get("source_fingerprint", "")})
    if stamp != parent_stamp(world_dir) or overlay_inputs != overlay_stamp(world_dir):
        raise ValueError("The world changed while this working map was being refined. Refine it again.")
    if result.get("source_project_id"):
        from .regional_inheritance import parent_fingerprint, projects_by_id
        parent = projects_by_id(world_dir).get(result["source_project_id"])
        if parent is None or not is_fresh(world_dir, parent) or parent_fingerprint(parent) != result["source_fingerprint"]:
            raise ValueError("The parent changed while this working map was being refined. Refine it again.")
    folder = refinement_dir(world_dir, project["id"], inputs)
    # Sheets and city plans are drawn the first time each is asked for
    # (refined_sheet, refined_city_plan): most child maps are only ever
    # looked at in one or two views.
    _save_arrays(folder, result, inputs)
    record_extra: Dict[str, Any] = {
        "edits_digest": digest(edits), "edit_count": len(edits),
        "roads": [{**road, "coordinates": [[round(lon, 4), round(lat, 4)]
                                           for lon, lat in road["coordinates"]]}
                  for road in result.get("roads") or []],
        "city_plans": _city_plans(world_dir, result),
        "input_digest": inputs,
    }
    rings = _region_rings(world_dir, project, result)
    if rings:
        record_extra["region_rings"] = rings
    return {
        **record_extra,
        "schema_version": SCHEMA_VERSION,
        "algorithm": NESTED_ALGORITHM if project.get("parent_project_id") else ALGORITHM,
        "factor": int(result.get("effective_factor", result["factor"])),
        "relative_factor": int(result["factor"]),
        "source_factor": int(result.get("source_factor", 1)),
        "source_project_id": result.get("source_project_id"),
        "source_fingerprint": result.get("source_fingerprint"),
        "requested_factor": int(factor),
        "seed": int(result["seed"]),
        "bounds": [round(value, 6) for value in bounds],
        "fine_cell_km": round(float(result["dy_km"]), 3),
        "shape": [int(value) for value in result["elevation"].shape],
        "parent_stamp": stamp,
        "overlay_stamp": overlay_inputs,
        "created_at": int(time.time()),
        "seconds": result["timings"].get("total"),
        "measurements": result["measurements"],
        "settlements": result["settlements"],
        "thresholds": {key: round(float(value), 3) for key, value in result["thresholds"].items()},
    }


def normalise_record(value: Any) -> Optional[Dict[str, Any]]:
    """A saved refinement record, JSON-clean and bounded, or None."""
    if not isinstance(value, Mapping):
        return None
    try:
        factor = int(value.get("factor"))
        bounds = [float(number) for number in value.get("bounds") or []]
    except (TypeError, ValueError):
        return None
    if factor not in FACTORS or len(bounds) != 4 or not all(map(math.isfinite, bounds)):
        return None
    try:
        record = json.loads(json.dumps(dict(value), allow_nan=False, default=str))
    except (TypeError, ValueError):
        return None
    if len(json.dumps(record)) > 400_000:
        record["settlements"] = {}
    if len(json.dumps(record)) > 400_000:
        # The roads are drawn from the record; past the bound they are the
        # world's lines again rather than a record too big to keep.
        record["roads"] = []
    record.pop("stale", None)
    return record


def is_fresh(world_dir: str, project: Mapping[str, Any], *, _projects=None, _seen=None) -> bool:
    """Whether a child map's refinement still describes its parent and bounds."""
    record = project.get("refinement")
    if not isinstance(record, Mapping):
        return False
    from .regional_inheritance import ALGORITHM as NESTED_ALGORITHM, parent_for, parent_fingerprint, projects_by_id
    nested = bool(project.get("parent_project_id"))
    if record.get("algorithm") != (NESTED_ALGORITHM if nested else ALGORITHM):
        return False
    seen = set() if _seen is None else set(_seen)
    key = project.get("id")
    if key in seen:
        return False
    seen.add(key)
    try:
        same_bounds = np.allclose([float(v) for v in record.get("bounds") or []],
                                  [float(v) for v in project.get("bounds") or []], atol=1e-5)
    except (TypeError, ValueError):
        return False
    from .regional_sculpt import digest, normalise_edits
    same_edits = record.get("edits_digest", "") == digest(normalise_edits(project.get("refined_edits")))
    if not (bool(same_bounds) and same_edits and record.get("parent_stamp") == parent_stamp(world_dir)):
        return False
    if "overlay_stamp" in record and record["overlay_stamp"] != overlay_stamp(world_dir):
        return False
    if nested:
        projects = projects_by_id(world_dir) if _projects is None else _projects
        try:
            parent = parent_for(project, projects)
        except ValueError:
            return False
        return (record.get("source_project_id") == parent["id"]
                and record.get("source_fingerprint") == parent_fingerprint(parent)
                and is_fresh(world_dir, parent, _projects=projects, _seen=seen))
    return True


def refined_height_at(world_dir: str, project: Mapping[str, Any], lon: float, lat: float) -> Optional[float]:
    """Height of the fine cell shown under a point on a fresh working map."""
    from .regional_refinement_places import _to_fine

    if not (-180.0 <= lon <= 180.0 and -90.0 <= lat <= 90.0) or not is_fresh(world_dir, project):
        return None
    data = _cached_arrays(world_dir, project)
    ground = data["elevation"]
    row, col = map(math.floor, _to_fine(data["window"], lon, lat))
    if 0 <= row < ground.shape[0] and 0 <= col < ground.shape[1]:
        return float(ground[row, col])
    return None


def refined_sheet(world_dir: str, project: Mapping[str, Any], view: str) -> Optional[bytes]:
    """The refined sheet of a child map, or None when it has no fresh one.

    The arrays are a cache of a seeded simulation: when they are missing
    (cleared to save space) the refinement is simulated again, identically.
    """
    if view not in REFINED_VIEWS or not is_fresh(world_dir, project):
        return None
    folder = refinement_dir(world_dir, project["id"], project["refinement"].get("input_digest", ""))
    from .regional_art import ART_VIEWS, cache_name
    path = os.path.join(folder, cache_name(view) if view in ART_VIEWS else f"{view}.png")
    # An empty sheet is a render that died half way (before sheets were
    # written whole); it is drawn again rather than served forever.
    if not os.path.isfile(path) or os.path.getsize(path) == 0:
        record = project["refinement"]
        data = _cached_arrays(world_dir, project)
        # Drawn in memory and put in place whole: a render that fails
        # leaves no sheet behind, and a reader never sees half of one.
        from .nations import author_colours
        sheet = render_sheet(data, record["bounds"], view, realm_colours=(
            author_colours(world_dir) if view == "realms" else None))
        os.makedirs(folder, exist_ok=True)
        temporary = f"{path}.{os.getpid()}.{threading.get_ident()}.tmp"
        try:
            with open(temporary, "wb") as handle:
                handle.write(sheet)
            replace_file(temporary, path)
        finally:
            if os.path.exists(temporary):
                os.remove(temporary)
        return sheet
    with open(path, "rb") as handle:
        return handle.read()


def _run_project(world_dir, project, factor, edits):
    if project.get("parent_project_id"):
        from .regional_inheritance import run as run_nested
        return run_nested(world_dir, project, factor, edits)
    return run(world_dir, project["bounds"], factor, edits=edits)


def _cached_arrays(world_dir: str, project: Mapping[str, Any], *, _require_parent=False) -> Dict[str, Any]:
    """A fresh refinement's arrays, simulated again (identically) if missing."""
    from .regional_sculpt import normalise_edits

    folder = refinement_dir(world_dir, project["id"], project["refinement"].get("input_digest", ""))
    if not is_fresh(world_dir, project):
        raise ValueError("This working map's inherited ground is stale. Refine its ancestry first.")
    try:
        data = _load_arrays(folder)
    except (OSError, ValueError, EOFError):
        data = None
    record = project["refinement"]
    if (data is None or data.get("input_digest", "") != record.get("input_digest", "")
            or (_require_parent and not data.get("inheritance_fields_version"))):
        result = _run_project(world_dir, project, int(record.get("requested_factor") or record["factor"]),
                              normalise_edits(project.get("refined_edits")))
        # A parent rebuilt during reconstruction cannot publish data for the
        # earlier saved record, even though the simulation itself succeeded.
        if not is_fresh(world_dir, project):
            raise ValueError("The parent changed while its saved cells were being restored. Refine again.")
        _save_arrays(folder, result, record.get("input_digest", ""))
        # Read back from the archive, never from the run in memory, so what
        # is drawn is the same bytes however the arrays came to be there.
        data = _load_arrays(folder)
    return data


#: Ground a town's plan reads its relief and slope from, around its refined
#: site: about the reach of a town and its fields.
SITE_REACH_KM = 2.5


def refined_site_ground(world_dir: str, project: Mapping[str, Any],
                        key: str) -> Optional[Dict[str, Any]]:
    """What a fresh refinement says of the ground at one town's refined site.

    None when the child map has no fresh refinement or the town is not on
    it. Read from the refinement's arrays (simulated again, identically, if
    they were cleared): the fine cell's height, temperature, rainfall and
    biome; the relief and uphill direction within `SITE_REACH_KM`; and
    whether a refined river runs beside it. Everything else a town plan
    reads (river regime and width, groundwater, crops) stays the world's.
    """
    if not is_fresh(world_dir, project):
        return None
    record = project["refinement"]
    site = (record.get("settlements") or {}).get(str(key))
    if not site:
        return None
    data = _cached_arrays(world_dir, project)
    window = data["window"]
    factor = int(data["factor"])
    z = data["elevation"]
    height, width = z.shape
    columns = int(round(360.0 / window["dlon"]))
    row = int(math.floor(((90.0 - float(site["lat"])) / window["dlat"] - window["row0"]) * factor))
    col = int(math.floor((((float(site["lon"]) + 180.0) / window["dlon"] - window["col0"])
                          % columns) * factor))
    if not (0 <= row < height and 0 <= col < width):
        return None
    dy_km = float(data["dy_km"])
    dx_km = float(np.asarray(data["dx_km"])[row])
    reach = max(1, int(math.ceil(SITE_REACH_KM / dy_km)))
    rows = slice(max(0, row - reach), min(height, row + reach + 1))
    cols = slice(max(0, col - reach), min(width, col + reach + 1))
    patch = z[rows, cols][data["land"][rows, cols]]
    relief = float(patch.max() - patch.min()) if patch.size else None
    up, down = max(0, row - reach), min(height - 1, row + reach)
    west, east = max(0, col - reach), min(width - 1, col + reach)
    eastward = (z[row, east] - z[row, west]) / max(1e-9, (east - west) * dx_km * 1000.0)
    southward = (z[down, col] - z[up, col]) / max(1e-9, (down - up) * dy_km * 1000.0)
    rivers = data.get("is_river")
    beside = (bool(np.asarray(rivers)[max(0, row - 1):row + 2, max(0, col - 1):col + 2].any())
              if rivers is not None else False)

    def at(name):
        values = data.get(name)
        if values is None:
            return None
        value = float(values[row, col])
        return value if math.isfinite(value) else None

    biome = data.get("biome_id")
    return {
        "lat": float(site["lat"]), "lon": float(site["lon"]),
        "factor": factor, "fine_cell_km": round(dy_km, 3),
        "fine_cell_east_km": round(dx_km, 3),
        "elevation": at("elevation"), "temp_annual": at("temperature_c"),
        "precip_annual": at("precip_mm"),
        "biome_id": None if biome is None else int(biome[row, col]),
        "relief_m": None if relief is None else round(relief, 1),
        "relief_reach_km": round(reach * dy_km, 2),
        "uphill_angle_rad": (math.atan2(southward, eastward)
                             if abs(eastward) + abs(southward) > 1e-12 else None),
        "beside_river": beside,
    }


def refined_city_plan(world_dir: str, project: Mapping[str, Any], key: str) -> Optional[bytes]:
    """The plan of a capital or seat on its refined site, or None.

    Drawn from the refinement's arrays (world/city_plans.py) the first time
    it is asked for, and kept with them.
    """
    from . import regional_refinement_places as places
    from .city_plans import plan_city, render_city_plan, terrain_context

    if not is_fresh(world_dir, project):
        return None
    record = project["refinement"]
    if not any(row.get("key") == key for row in record.get("city_plans") or []):
        return None
    placed = (record.get("settlements") or {}).get(key)
    site = _plan_sites(world_dir).get(key)
    if placed is None or site is None:
        return None
    folder = refinement_dir(world_dir, project["id"], project["refinement"].get("input_digest", ""))
    path = os.path.join(folder, "plans", f"{_SAFE.sub('_', key)}.png")
    if not os.path.isfile(path):
        data = _cached_arrays(world_dir, project)
        fields = places.plan_fields(data, _radius_km(world_dir))
        site = places.refined_site(site, placed, data, fields)
        plan = plan_city(site, terrain_context(site, fields), int(record.get("seed") or 0))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        fd, temporary = tempfile.mkstemp(prefix=".plan-", suffix=".png", dir=os.path.dirname(path))
        os.close(fd)
        try:
            render_city_plan(plan, temporary, seed=int(record.get("seed") or 0))
            replace_file(temporary, path)
        finally:
            if os.path.exists(temporary):
                os.unlink(temporary)
    with open(path, "rb") as handle:
        return handle.read()


def discard(world_dir: str, project_id: str) -> None:
    """Remove a child map's refinement cache."""
    shutil.rmtree(refinement_dir(world_dir, project_id), ignore_errors=True)


def prune(world_dir: str, project: Mapping[str, Any]) -> None:
    """Remove old derived generations only after the new record is saved."""
    root = refinement_dir(world_dir, project["id"])
    keep = refinement_dir(world_dir, project["id"], project["refinement"].get("input_digest", ""))
    if keep == root or not os.path.isdir(keep):
        return
    for name in os.listdir(root):
        path = os.path.join(root, name)
        if path == keep:
            continue
        if os.path.isdir(path) and not os.path.islink(path):
            shutil.rmtree(path, ignore_errors=True)
        else:
            try:
                os.unlink(path)
            except OSError:
                pass
