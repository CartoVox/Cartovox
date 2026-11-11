"""Immediate-parent inputs for nested child maps, without a virtual planet array.

Window coordinates remain in the planet's frame; array indices are local to
the saved parent patch. Factors exposed to authors are always relative to the
world grid, including a 16x parent whose child simply retains its cells.
"""

from __future__ import annotations

import copy
import math
import time

import numpy as np

from .freshness import digest
from world import (
    regional_refinement_diagnostics,
    regional_refinement_geometry,
    regional_refinement_hydrology,
    regional_refinement_settings,
    regional_refinement_simulation,
)

#: v2: the runoff kept over the fine land within the rain (refinement v13).
ALGORITHM = "cartovox-nested-refinement-v2"


def fingerprint(value) -> str:
    return digest(value, ensure_ascii=True, allow_nan=False)


def projects_by_id(world_dir):
    from .regional_projects import load_regional_projects
    return {row["id"]: row for row in load_regional_projects(world_dir, decorate=False)["projects"]}


def parent_fingerprint(parent) -> str:
    record = dict(parent.get("refinement") or {})
    # Timings and display-only decorations cannot change simulation inputs.
    for name in ("seconds", "created_at", "stale", "measurements", "city_plans"):
        record.pop(name, None)
    return fingerprint({"id": parent["id"], "bounds": parent["bounds"],
                        "created_at": parent["created_at"], "refinement": record,
                        "edits": parent.get("refined_edits") or []})


def contained(bounds, parent_bounds) -> bool:
    south, north, west, east = map(float, bounds)
    ps, pn, pw, pe = map(float, parent_bounds)
    shift = 360 * round(((pw + pe) - (west + east)) / 720)
    return (south >= ps - 1e-5 and north <= pn + 1e-5
            and west + shift >= pw - 1e-5 and east + shift <= pe + 1e-5)


def parent_for(project, projects):
    """Validate the saved ancestry, including imported or edited old records."""
    seen = {project["id"]}
    child = project
    immediate = None
    while child.get("parent_project_id"):
        key = child["parent_project_id"]
        if key in seen:
            raise ValueError("These working maps have a circular parent link. Choose a different parent.")
        seen.add(key)
        parent = projects.get(key)
        if parent is None:
            raise ValueError("This working map's parent is missing. Restore its parent before refining it.")
        if not contained(child["bounds"], parent["bounds"]):
            raise ValueError("This working map extends beyond its parent. Choose a smaller radius or move it inside its parent.")
        if immediate is None:
            immediate = parent
        child = parent
    return immediate


def status(world_dir, project, projects=None):
    """A bounded, reviewable reason why inheritance can or cannot be used."""
    from world.regional_refinement import is_fresh
    if not project.get("parent_project_id"):
        return None
    projects = projects_by_id(world_dir) if projects is None else projects
    try:
        parent = parent_for(project, projects)
    except ValueError as exc:
        return {"ready": False, "message": str(exc)}
    ready = is_fresh(world_dir, parent, _projects=projects)
    return {"parent_id": parent["id"], "parent_title": parent["title"],
            "source_factor": (parent.get("refinement") or {}).get("factor"),
            "ready": ready,
            "legacy": bool(project.get("refinement") and
                           project["refinement"].get("algorithm") != ALGORITHM),
            "message": (f"Inherits refined ground, water, towns and transport from {parent['title']}."
                        if ready else f"Refine {parent['title']} first so this child can inherit its current ground.")}


def inherited_annotations(project, projects):
    pins, routes = {}, {}
    seen = {project["id"]}
    child = project
    chain = []
    while child.get("parent_project_id"):
        key = child["parent_project_id"]
        if key in seen or key not in projects:
            break
        seen.add(key)
        child = projects[key]
        chain.append(child)
    for parent in reversed(chain):
        pins.update({row["id"]: {**copy.deepcopy(row), "source_project_id": parent["id"]}
                     for row in parent.get("pins") or []})
        routes.update({row["id"]: {**copy.deepcopy(row), "source_project_id": parent["id"]}
                       for row in parent.get("routes") or []})
    return {"parent_pins": list(pins.values()), "parent_routes": list(routes.values())}


def factor_options(world_dir, project, grid, projects=None):
    from . import regional_refinement as rr
    if not grid:
        return []
    if not project.get("parent_project_id"):
        return regional_refinement_geometry.factor_options(project["bounds"], *grid)
    projects = projects_by_id(world_dir) if projects is None else projects
    state = status(world_dir, project, projects)
    if not state["ready"]:
        return []
    source_factor = int(state["source_factor"])
    rows, cols = regional_refinement_geometry._extent(project["bounds"], grid[0] * source_factor, grid[1] * source_factor)
    cell = math.pi * grid[2] / grid[0]
    return [{"factor": target, "fine_cell_km": round(cell / target, 2)}
            for target in regional_refinement_settings.FACTORS if target >= source_factor
            and rows * cols * (target // source_factor) ** 2 <= regional_refinement_settings.MAX_FINE_CELLS]


def source_window(bounds, grid, factor):
    from . import regional_refinement as rr
    if factor not in (1, 2, 4, 8):
        raise ValueError("Invalid relative refinement factor")
    west, east = float(bounds[2]), float(bounds[3])
    middle = -180 + (grid["col0"] + grid["cols"] / 2) * 360 / grid["width"]
    shift = 360 * round((middle - (west + east) / 2) / 360)
    window = regional_refinement_geometry._window([bounds[0], bounds[1], west + shift, east + shift],
                        grid["height"], grid["width"], factor)
    # The parent's saved margin contains these cells, even at the edge of
    # its visible sheet. Clip only the computational margin if necessary.
    r0, r1 = max(window["row0"], grid["row0"]), min(window["row1"], grid["row0"] + grid["rows"])
    c0, c1 = max(window["col0"], grid["col0"]), min(window["col1"], grid["col0"] + grid["cols"])
    if r1 - r0 < 3 or c1 - c0 < 3:
        raise ValueError("The parent does not contain enough saved cells for this working map.")
    ir0, ir1, ic0, ic1 = window["inner"]
    inner = (max(0, ir0 + window["row0"] - r0), min(r1 - r0, ir1 + window["row0"] - r0),
             max(0, ic0 + window["col0"] - c0), min(c1 - c0, ic1 + window["col0"] - c0))
    if inner[1] <= inner[0] or inner[3] <= inner[2]:
        raise ValueError("This working map lies outside its parent's saved cells.")
    window.update(row0=r0, row1=r1, col0=c0, col1=c1, inner=inner,
                  rows=np.arange(r0, r1) - grid["row0"],
                  cols=np.arange(c0, c1) - grid["col0"],
                  shape=((r1 - r0) * factor, (c1 - c0) * factor),
                  source_origin=(grid["row0"], grid["col0"]), source_width=grid["width"])
    if math.prod(window["shape"]) > regional_refinement_settings.MAX_FINE_CELLS:
        raise ValueError("This working map is too large for its inherited resolution. Choose a smaller radius.")
    return window


_FIELDS = {"temperature_c": "temp_annual", "precip_mm": "precip_annual",
           "lake_shown": "lake_displayed", "discharge_m3s": "discharge_mean_m3s",
           "filled": "hydrology_routing_elevation_m"}


def parent_inputs(world_dir, parent):
    from . import regional_refinement as rr
    data = rr._cached_arrays(world_dir, parent, _require_parent=True)
    window = data["window"]
    relative = int(window["factor"])
    grid = {"height": round(180 / window["dlat"] * relative),
            "width": round(360 / window["dlon"] * relative),
            "row0": window["row0"] * relative, "col0": window["col0"] * relative,
            "rows": data["elevation"].shape[0], "cols": data["elevation"].shape[1]}
    fields = {name: np.asarray(data[name]) for name in regional_refinement_settings.PARENT_FIELDS if name in data}
    for saved, name in _FIELDS.items():
        if data.get(saved) is not None:
            fields[name] = np.asarray(data[saved])
    fields["flow_receiver_a"] = np.asarray(data["receiver"])
    # Saved refined channels use a single receiver, not the world's split flow.
    fields["flow_receiver_b"] = fields["flow_receiver_a"]
    fields["flow_fraction_a"] = np.ones(data["elevation"].shape)
    fields["flow_fraction_b"] = np.zeros(data["elevation"].shape)
    fields["river_drawn"] = np.asarray(data["river_drawn"])
    fields["discharge_mean_m3s"] = np.asarray(data.get("mean_flow_m3s", data["discharge_m3s"]))
    fields["raw_discharge_m3s"] = np.asarray(data["discharge_m3s"])
    sites = [{"id": key, **copy.deepcopy(site)}
             for key, site in (parent["refinement"].get("settlements") or {}).items()]
    roads = [{**copy.deepcopy(road), "lines": [road["coordinates"]]}
             for road in parent["refinement"].get("roads") or []]
    return fields, grid, sites, roads


def retain_cells(fields, cfg, window, settlements, roads):
    """A child at the world's resolution cap inherits exact physical cells."""
    from . import regional_refinement as rr
    from .regional_refinement_places import _clip_pieces, _to_fine, _to_lonlat
    out = {}
    reverse = {name: saved for saved, name in _FIELDS.items()}
    for name, array in fields.items():
        if name.startswith("flow_"):
            continue
        out[reverse.get(name, name)] = regional_refinement_geometry._take(fields, name, window, np.asarray(array).dtype)
    receivers = regional_refinement_geometry._take(fields, "flow_receiver_a", window, np.int64)
    local = np.full(receivers.shape, -1, dtype=np.int64)
    for row, col in zip(*np.nonzero(receivers >= 0)):
        y, x, inside = regional_refinement_hydrology._local(receivers[row, col], window, fields["elevation"].shape[1])
        if inside:
            local[row, col] = int(y) * local.shape[1] + int(x)
    out["receiver"] = local
    out["mean_flow_m3s"] = out["discharge_m3s"]
    out["discharge_m3s"] = out.pop("raw_discharge_m3s")
    out["window"], out["factor"] = window, 1
    out["sea_level"] = float(cfg.sea_level_m)
    out["dy_km"], out["dx_km"], out["fine_lat"] = regional_refinement_geometry._grid_geometry(window, cfg.radius_km, round(180 / window["dlat"]))
    out["settlements"] = {row["id"]: {key: value for key, value in row.items() if key != "id"}
                          for row in settlements if 0 <= _to_fine(window, row["lon"], row["lat"])[0] < window["shape"][0]
                          and 0 <= _to_fine(window, row["lon"], row["lat"])[1] < window["shape"][1]}
    out["roads"] = []
    for road in roads:
        for line in road["lines"]:
            for points, start, end in _clip_pieces([_to_fine(window, lon, lat) for lon, lat in line], *window["shape"]):
                out["roads"].append({**{k: v for k, v in road.items() if k != "lines"},
                                     "coordinates": [_to_lonlat(window, y, x) for y, x in points],
                                     "from": "rim" if start else road.get("from", "line"),
                                     "to": "rim" if end else road.get("to", "line"),
                                     "world_line_kept": True})
    area = out["dy_km"] * out["dx_km"]
    out["boundary"] = regional_refinement_hydrology.parent_boundary(fields, window, out["land"], area)
    out["thresholds"] = {"area_km2": cfg.river_threshold_km2,
                         "discharge_m3s": cfg.river_min_mean_discharge_m3s}
    out["parent_thresholds"] = {"area_km2": cfg.river_threshold_km2,
                                "mean_m3s": cfg.river_min_mean_discharge_m3s,
                                "peak_m3s": cfg.river_min_peak_discharge_m3s}
    return out


def run(world_dir, project, factor, edits):
    from . import regional_refinement as rr
    from .config import load_saved_config
    from .manifest import read_json
    import os
    started = time.perf_counter()
    if int(factor) not in regional_refinement_settings.FACTORS:
        raise ValueError("Refinement must use 2x, 4x, 8x or 16x the world resolution; the limit is 16x.")
    projects = projects_by_id(world_dir)
    parent = parent_for(project, projects)
    if not rr.is_fresh(world_dir, parent, _projects=projects):
        raise ValueError(f"Refine {parent['title']} first so this child can inherit its current ground.")
    from .regions import world_grid
    options = factor_options(world_dir, project, world_grid(world_dir), projects)
    eligible = [row["factor"] for row in options if row["factor"] <= int(factor)]
    if not eligible:
        raise ValueError("The child must retain at least its parent's resolution, within the world's 16x limit.")
    target = max(eligible)
    source_factor = int(parent["refinement"]["factor"])
    fields, grid, sites, roads = parent_inputs(world_dir, parent)
    cfg, _ = load_saved_config(read_json(os.path.join(world_dir, "world_config.json"), {}) or {})
    cfg.river_threshold_km2 = float(parent["refinement"]["thresholds"]["area_km2"])
    # The physical minimum flows remain the world's; the parent's density
    # threshold has already been reduced once, so only the relative factor applies.
    timings = {"read": round(time.perf_counter() - started, 3)}
    result = regional_refinement_simulation.simulate(fields, cfg, project["bounds"], target // source_factor,
                         cfg.seed, settlements=sites, roads=roads, edits=edits,
                         source_grid=grid, timings=timings)
    measure_start = time.perf_counter()
    result["measurements"] = regional_refinement_diagnostics.measure(result, fields)
    timings["measure"] = round(time.perf_counter() - measure_start, 3)
    timings["total"] = round(time.perf_counter() - started, 3)
    result.update(timings=timings, seed=cfg.seed, effective_factor=target,
                  source_factor=source_factor, source_project_id=parent["id"],
                  source_fingerprint=parent_fingerprint(parent))
    return result
