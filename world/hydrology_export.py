"""Portable topology manifest for Hydrology V2.

The numerical archive carries cell fields; this companion file preserves the
graph structure that rasters cannot express: depression hierarchy, lake water
balances, watershed termini, and directed river reaches.
"""

from __future__ import annotations

from functools import lru_cache
import os
from typing import Any

import numpy as np

from .manifest import atomic_write_json


HYDROLOGY_GRAPH_SCHEMA_VERSION = 3



#: The digits the saved graph keeps of the values a river's course is drawn
#: from (world/river_course.py), and what a reach without one counts as.
DRAWN_VALUES = {
    "mean_discharge_m3s": (6, 0.0),
    "minimum_discharge_m3s": (6, 0.0),
    "peak_discharge_m3s": (6, 0.0),
    "bankfull_width_m": (4, 0.0),
    "bankfull_depth_m": (4, 0.0),
    "floodplain_width_km": (4, 0.0),
    "sinuosity_target": (6, 1.0),
    "confinement": (6, 0.0),
}


def drawn_values(reach: Any) -> dict:
    """The values ``reach`` is drawn from, as its saved record keeps them. A
    build draws its rivers from these too, so its courses are to the bit the
    ones any later reader draws from the saved graph (upsample.keep_drawn_courses)."""
    return {name: round(float(reach.get(name, default)), digits)
            for name, (digits, default) in DRAWN_VALUES.items()}


#: What each discharge value of a saved river reach measures.
REACH_DISCHARGE_BASIS = (
    "Per reach, mean_discharge_m3s is the largest mean discharge anywhere along it, "
    "minimum_discharge_m3s the lowest seasonal low and peak_discharge_m3s the highest "
    "peak (the envelope that sizes its channel); end_mean_discharge_m3s is the mean "
    "discharge at its last land cell, the value quoted at a river's mouth. A reach's "
    "cells run on to the confluence it ends at, which is the next reach's first cell; "
    "its figures are read above it, on its own water.")

def _location(hydrology: Any, cell: int) -> dict | None:
    if cell is None or int(cell) < 0:
        return None
    cell = int(cell)
    row, column = divmod(cell, hydrology.g.w)
    if not (0 <= row < hydrology.g.h):
        return None
    return {
        "cell": cell,
        "row": row,
        "column": column,
        "latitude": round(float(hydrology.g.lat_deg[row]), 6),
        "longitude": round(float(hydrology.g.lon_deg[column]), 6),
    }


def build_hydrology_graph(hydrology: Any) -> dict:
    if getattr(hydrology, 'finite_hydrology_schema', None) is not None:
        from .finite_hydrology import validate_finite_observation
        validate_finite_observation(hydrology)
        return hydrology.manifest()
    from .hydrology import STREAM_POWER_K
    depressions = []
    for basin in getattr(hydrology, "depression_basins", []):
        depressions.append({
            "id": int(basin.id),
            "parent_id": int(basin.parent_id),
            "conditioning": str(basin.conditioning),
            'repair_proposal': getattr(basin, 'repair_proposal', None),
            "cell_count": int(len(basin.cells)),
            "area_km2": round(float(basin.area_km2), 6),
            "pit": _location(hydrology, basin.pit),
            "spill": _location(hydrology, basin.spill_cell),
            "outlet": _location(hydrology, basin.outlet_cell),
            "pit_elevation_m": round(float(basin.pit_elevation_m), 4),
            "spill_elevation_m": round(float(basin.spill_elevation_m), 4),
            "maximum_depth_m": round(float(basin.maximum_depth_m), 4),
            "mean_depth_m": round(float(basin.mean_depth_m), 4),
        })

    lakes = []
    connections = getattr(hydrology, "lake_connections", {})
    for lake in getattr(hydrology, "lake_nodes", []):
        link = connections.get(int(lake.id), {})
        lakes.append({
            "id": int(lake.id),
            "depression_basin_id": int(lake.basin_id),
            "regime": str(lake.regime),
            "hydrologically_open": bool(lake.hydrologically_open),
            "cell_count": int(len(lake.cells)),
            "area_km2": round(float(lake.area_km2), 6),
            "level_m": round(float(lake.level_m), 4),
            "volume_km3": round(float(lake.volume_km3), 6),
            "maximum_depth_m": round(float(lake.maximum_depth_m), 4),
            "pit": _location(hydrology, lake.pit),
            "spill": _location(hydrology, lake.spill_cell),
            "outlet": _location(hydrology, lake.outlet_cell),
            "annual_water_balance_m3": {
                "inflow": round(float(lake.inflow_m3yr), 3),
                "direct_precipitation": round(float(lake.precipitation_m3yr), 3),
                "evaporation": round(float(lake.evaporation_m3yr), 3),
                "seepage": round(float(lake.seepage_m3yr), 3),
                "outflow": round(float(lake.outflow_m3yr), 3),
                "storage_change": round(float(lake.storage_change_m3yr), 3),
                **({"author_exchange": round(float(lake.routing["author_exchange_m3yr"]), 3)}
                   if "author_exchange_m3yr" in (getattr(lake, "routing", None) or {}) else {}),
            },
            "seasonal_outflow_m3": [round(float(value), 3)
                                      for value in lake.seasonal_outflow_m3yr],
            "residence_time_years": round(float(lake.residence_time_years), 6),
            "inlet_branch_ids": [int(value) for value in
                                  link.get("inlet_branch_ids", [])],
            "outlet_branch_ids": [int(value) for value in
                                   link.get("outlet_branch_ids", [])],
            **({"routing": dict(lake.routing)} if getattr(lake, "routing", None) else {}),
        })

    _index_of, course_rank = _course_ranks(getattr(hydrology, "rivers", None) or [],
                                           getattr(hydrology, "river_courses", None) or [])
    reaches = []
    for reach in getattr(hydrology, "river_reaches", []):
        drawn = drawn_values(reach)
        record = {
            "id": int(reach["id"]),
            "start": _location(hydrology, reach["start"]),
            "end": _location(hydrology, reach["end"]),
            "cell_count": int(len(reach["path"])),
            # The routed cells themselves: a redraw rebuilds the course from
            # them, so a saved world's rivers bend as the live one's did.
            "cells": [int(value) for value in np.asarray(reach["path"]).reshape(-1)],
            "upstream_reaches": [int(value) for value in
                                  reach.get("upstream_reaches", [])],
            "downstream_reach": int(reach.get("downstream_reach", -1)),
            "stream_order": int(reach.get("stream_order", 1)),
            "morphology": str(reach.get("morphology", "unknown")),
            "length_km": round(float(reach.get("length_km", 0.0)), 4),
            "mean_discharge_m3s": drawn["mean_discharge_m3s"],
            "end_mean_discharge_m3s": round(float(
                reach.get("end_mean_discharge_m3s", reach.get("mean_discharge_m3s", 0.0))), 6),
            "minimum_discharge_m3s": drawn["minimum_discharge_m3s"],
            "peak_discharge_m3s": drawn["peak_discharge_m3s"],
            "bankfull_width_m": drawn["bankfull_width_m"],
            "bankfull_depth_m": drawn["bankfull_depth_m"],
            "floodplain_width_km": drawn["floodplain_width_km"],
            "slope": round(float(reach.get("slope", 0.0)), 8),
            "sinuosity_target": drawn["sinuosity_target"],
            "sediment_supply": round(float(
                reach.get("sediment_supply", 0.0)), 6),
            "sediment_concentration_kg_m3": round(float(
                reach.get("sediment_concentration_kg_m3", 0.0)), 6),
            "channel_gradient": round(float(reach.get("channel_gradient", 0.0)), 8),
            "bed": str(reach.get("bed", "gravel")),
            "bed_d50_mm": round(float(reach.get("bed_d50_mm", 0.0)), 3),
            "bank_cohesion": round(float(
                reach.get("bank_cohesion", 0.0)), 6),
            "confinement": drawn["confinement"],
        }
        # The links through lakes are written only where a river meets one,
        # so the graph of a world whose rivers cross no lake is unchanged.
        if "lake_outlet_reach" in reach:
            record["lake_outlet_reach"] = int(reach["lake_outlet_reach"])
            record["through_lakes"] = [int(value) for value in reach["through_lakes"]]
        if "lake_inflow_reaches" in reach:
            record["lake_inflow_reaches"] = [
                int(value) for value in reach["lake_inflow_reaches"]]
            record["source_lakes"] = [int(value) for value in reach["source_lakes"]]
        if reach.get("authored"):
            record["authored"] = True
        # A river under built ground runs on in a culvert to the reach below
        # (world/built_ground.link_culverts), written only where one does.
        if "culvert" in reach:
            record["culvert"] = int(reach["culvert"])
        if "culvert_outlet_reach" in reach:
            record["culvert_outlet_reach"] = int(reach["culvert_outlet_reach"])
        if "culvert_inflow_reaches" in reach:
            record["culvert_inflow_reaches"] = sorted(
                int(value) for value in reach["culvert_inflow_reaches"])
        if "distributary_of" in reach:
            # A delta's arm: the trunk reach it leaves at its first cell, and
            # its share of the river's water at the delta's apex.
            record["distributary_of"] = int(reach["distributary_of"])
            record["delta_index"] = int(reach["delta_index"])
            record["discharge_share"] = round(float(reach["discharge_share"]), 6)
        if "distributary_reaches" in reach:
            record["distributary_reaches"] = [
                int(value) for value in reach["distributary_reaches"]]
        if "course" in reach:
            # The named river this reach's water runs in (its river_courses
            # rank); 0 for a channel too short to be one.
            record["river_course"] = course_rank.get(int(reach["course"]), 0)
        reaches.append(record)

    # The named main stems, one per mouth, in the order the simulation traced
    # them (largest stretch basin first; a course's ``rank`` says where its
    # number is drawn from). Their courses are already in the reaches above
    # (source reach to mouth); what the reaches cannot say is which headwater
    # is a mouth's longest, or the channel catchment the cartographic styles
    # rank rivers by -- that tree is not saved. With these two, a style
    # redrawn from the saved world draws the same rivers as the one drawn at
    # generation.
    graph_extra = {}
    main = getattr(hydrology, "rivers", None)
    courses = getattr(hydrology, "river_courses", None)
    if main is not None and courses is not None:
        graph_extra.update(_course_records(hydrology, main, courses))
    if main is not None:
        graph_extra["main_rivers"] = [{
            "head": int(np.asarray(river["path"]).reshape(-1)[0]),
            "mouth": int(river["mouth"]),
            "drainage_km2": round(float(river["drainage_km2"]), 3),
        } for river in main if len(np.asarray(river["path"]).reshape(-1))]

    return {
        "schema_version": HYDROLOGY_GRAPH_SCHEMA_VERSION,
        "model": "Hydrology V2",
        "snow": {
            "model_version": int(getattr(hydrology, "snow_model_version", 1)),
            "initialization": ("minimum climatological seasonal store; annual surplus retained"
                               if getattr(hydrology, "snow_model_version", 1) == 2
                               else "ten-year empty-store spin-up with 20000 mm cap"),
            "scope": "Snow-water equivalent; not glacier age, ice flow or lake ice",
            'reflection': ({
                'model_version': int(hydrology.snow_reflection_model_version),
                'seasons': list(hydrology.snow_reflection_season_names),
                'season_weights': list(np.asarray(hydrology.discharge_season_weights, dtype=float)),
                'recipe': 'Mean 10–200mm water-equivalent smoothstep along uniform seasonal snowfall-minus-melt-capacity storage',
                'scope': 'Reference-year land snow reflection proxy; not measured albedo or glacier age',
            } if hasattr(hydrology, 'snow_reflection_seasonal_fraction') else {
                'model_version': None, 'scope': 'No saved seasonal reflection; UV uses a legacy end-storage proxy'}),
        },
        "groundwater": {
            "model_version": int(getattr(hydrology, "groundwater_model_version", 1)),
            "initialization": ("periodic final-year recharge" if getattr(
                hydrology, "groundwater_model_version", 1) == 2 else "ten-year empty-store spin-up"),
            **({'flux': {
                'schema_version': 1,
                'recharge_field': 'groundwater_recharge_mm_yr',
                'baseflow_field': 'groundwater_baseflow_mm_yr',
                'scope': 'Local annual shallow-reservoir depths before surface routing/source exclusions; baseflow is already part of runoff. No lake-seepage return or deep aquifer flux.'
            }} if getattr(hydrology, 'groundwater_flux_schema', None) == 1 else {}),
        },
        "routing": "Actual-ground split hillslopes, settled lake surfaces and native spill paths",
        "reach_discharge_basis": REACH_DISCHARGE_BASIS,
        **({'erosion': {
            'catchment_model_version': int(hydrology.erosion_flow_model_version),
            'catchment_basis': 'Actual-ground split flow with native flat routes and true pit terminals, its headings turned by the channel wander fields; ocean surface at terrain datum zero',
            'scope': 'Geometric contributing area for heuristic incision/deposition; not lake spill discharge, a sediment budget or time integration',
            'incision': 'E = K A^0.45 S per pass (A in km2, S in m/m), solved implicitly down the branch carrying the larger stream (the steepest descent where the wander fields are absent) toward the sea datum or a pit, so no cell is cut below the cell it drains to',
            'incision_coefficient': STREAM_POWER_K,
        }} if getattr(hydrology, 'erosion_flow_model_version', None) is not None else {}),
        **({"lake_routing": dict(hydrology.lake_routing)}
           if getattr(hydrology, "lake_routing", None) else {}),
        **({"built_ground": _built_ground_record(hydrology.built_ground_drains)}
           if getattr(hydrology, "built_ground_drains", None) else {}),
        "season_names": [str(value) for value in
                         getattr(hydrology, "discharge_season_names", ())],
        "conditioning": dict(getattr(
            hydrology, "conditioning_diagnostics", {})),
        "geometry": dict(getattr(
            hydrology, "river_geometry_diagnostics", {})),
        "river_diagnostics": dict(getattr(
            hydrology, "river_diagnostics", {})),
        "drainage_basins": list(getattr(hydrology, "drainage_basins", [])),
        "feature_ids": {
            "scheme": "native-cell-anchors-1",
            "lake_id": "lowest native cell; -1 means none",
            "depression_id": "lowest native cell; -1 means none",
            "drainage_basin_id": "terminal native cell plus one; 0 means none",
            "cell_order": "row * width + column; lowest breaks height ties by cell",
            "scope": "this native grid; area rank and internal hierarchy indices are separate",
        },
        "depressions": depressions,
        "lakes": lakes,
        "river_nodes": list(getattr(hydrology, "river_nodes", [])),
        "river_reaches": reaches,
        **graph_extra,
    }


def _built_ground_record(drains: dict) -> dict:
    """The built ground's drains and culverts as the graph keeps them."""
    def plain(value):
        if isinstance(value, dict):
            return {key: plain(item) for key, item in value.items()}
        if isinstance(value, (list, tuple)):
            return [plain(item) for item in value]
        if isinstance(value, float):
            return round(value, 6)
        return value
    return plain(drains)


def _seconds_per_year(hydrology: Any) -> float | None:
    cfg = getattr(hydrology, "cfg", None)
    try:
        return float(cfg.year_length_days) * float(cfg.day_length_hours) * 3600.0
    except (AttributeError, TypeError, ValueError):
        seconds = (getattr(hydrology, "lake_routing", None) or {}).get("seconds_per_year")
        return float(seconds) if seconds else None


def _course_ranks(rivers: list, courses: list) -> tuple:
    """Each traced river's index in ``main_rivers``, and each course's rank:
    its lowest traced river's place, from 1, among the traced rivers ranked
    as numbers are drawn (world/river_courses.ranked: a river through a lake
    by its whole basin)."""
    from .river_courses import ranked
    index_of, kept = {}, 0
    for index, river in enumerate(rivers):
        if len(np.asarray(river["path"]).reshape(-1)):
            index_of[index] = kept
            kept += 1
    place = {index: rank for rank, index in
             enumerate((index for index in ranked(rivers) if index in index_of), 1)}
    rank_of = {number: place[course["members"][-1]]
               for number, course in enumerate(courses)
               if course.get("members") and course["members"][-1] in place}
    return index_of, rank_of


def _course_records(hydrology: Any, rivers: list, courses: list) -> dict:
    """The named rivers as generation traced them (world/river_courses).

    Each lists its traced rivers by their index in ``main_rivers`` (upper
    course first), the lakes it runs through, where it rises and ends, and
    its length from its farthest source; readers name and measure a river
    from these, never by chaining reaches again. ``rank`` is its lowest
    traced river's place from 1 among the traced rivers ranked as numbers
    are drawn (world/river_courses.ranked: a river through a lake by its
    whole basin), the rank its ``R<n>`` number is drawn from (with the names'
    ``feature_order``); rows run in that order, and ``flows_into`` and each
    reach's ``river_course`` use it.
    """
    from .river_courses import COURSE_BASIS, COURSE_MODEL_VERSION, ends_in
    index_of, rank_of = _course_ranks(rivers, courses)
    seconds = _seconds_per_year(hydrology)
    rows = []
    for number, course in sorted(enumerate(courses), key=lambda item: rank_of.get(item[0], 1 << 30)):
        if number not in rank_of:
            continue
        end, lake = ends_in(course)
        flows = int(course.get("flows_into", -1))
        row = {
            "rank": rank_of[number],
            "main_rivers": [index_of[m] for m in course["members"] if m in index_of],
            "through_lakes": [int(value) for value in course.get("through_lakes") or []],
            "length_km": round(float(course["length_km"]), 4),
            "drainage_km2": round(float(course["drainage_km2"]), 3),
            "source": _location(hydrology, course.get("source_cell")),
            "end": _location(hydrology, course["mouth"]),
            "ends_in": end,
            "end_lake_id": lake,
            "flows_into": rank_of.get(flows) if flows >= 0 else None,
        }
        if seconds:
            row["end_mean_discharge_m3s"] = round(float(course["discharge_m3yr"]) / seconds, 6)
        rows.append(row)
    return {"river_course_model": {"model_version": COURSE_MODEL_VERSION, "basis": COURSE_BASIS},
            "river_courses": rows}


def saved_course_reaches(graph: dict | None) -> dict[int, list[list[int]]]:
    """Each named river's reaches as generation traced them, by its rank.

    For each ``river_courses`` row, under its ``rank`` less one (the 0-based
    rank its number is drawn from): the reach ids of each of its traced
    rivers, lowest first, each from its farthest headwater to where it
    ends. A graph without courses gives nothing.
    """
    graph = graph or {}
    rows = graph.get("river_courses")
    ranked = graph.get("main_rivers")
    if not isinstance(rows, list) or not isinstance(ranked, list):
        return {}
    reaches = {int(row["id"]): row for row in graph.get("river_reaches") or []
               if row.get("cells")}
    heads = {int(row["cells"][0]): row for row in reaches.values()
             if not row.get("upstream_reaches")}

    def chain(index: int) -> list[int]:
        if not 0 <= index < len(ranked):
            return []
        reach, out = heads.get(int(ranked[index].get("head", -1))), []
        while reach is not None and int(reach["id"]) not in out:
            out.append(int(reach["id"]))
            reach = reaches.get(int(reach.get("downstream_reach", -1)))
        return out

    return {int(row["rank"]) - 1: [chain(int(index)) for index in reversed(row.get("main_rivers") or [])]
            for row in rows if isinstance(row, dict) and isinstance(row.get("rank"), int)}


@lru_cache(maxsize=8)
def _course_reaches_at(path: str, stamp: tuple) -> dict[int, list[list[int]]]:
    from .manifest import read_json
    return saved_course_reaches(read_json(path, {}) or {})


def saved_course_reaches_of(world_dir: str) -> dict[int, list[list[int]]]:
    """:func:`saved_course_reaches` of a saved world's graph, read once per
    graph file (keyed by its stamp, world/freshness.stat_stamp, so a rebuilt
    world is read afresh). The graph of a default-size world is several
    megabytes; a sheet drawn again, or drawn in another format, reads it
    only for this. The result is shared: read it, never change it."""
    from .freshness import stat_stamp
    path = os.path.realpath(os.path.join(world_dir, "hydrology_graph.json"))
    return _course_reaches_at(path, tuple(stat_stamp(path)))


def _saved_reaches(graph: dict) -> tuple[dict, dict]:
    """The saved reaches by id, and the headwater reaches by their first cell."""
    reaches = {int(row["id"]): row for row in graph.get("river_reaches") or []
               if row.get("cells")}
    heads = {int(row["cells"][0]): row for row in reaches.values()
             if not row.get("upstream_reaches")}
    return reaches, heads


def _reach_cells(reaches: dict, head_reach: dict | None) -> list[int]:
    """A headwater reach followed downstream to where its river ends, cell
    for cell the path generation traced."""
    cells, seen, reach = [], set(), head_reach
    while reach is not None and int(reach["id"]) not in seen:
        seen.add(int(reach["id"]))
        run = [int(value) for value in reach["cells"]]
        if cells and run and run[0] == cells[-1]:
            run = run[1:]
        cells.extend(run)
        reach = reaches.get(int(reach.get("downstream_reach", -1)))
    return cells


def saved_river_records(graph: dict | None) -> tuple[list[dict], list[dict]] | None:
    """The traced rivers and the named rivers through them as generation
    saved them, in the shape world/river_courses reads (``Hydrology.rivers``
    and ``Hydrology.river_courses``): what a sheet drawn later from the saved
    world numbers, names and letters its rivers by.

    ``rivers`` run in the order their numbers are drawn from (world/river_courses.ranked):
    each named river's lowest traced river at its saved ``rank``, ranked by
    its whole basin, and the traced rivers above its lakes in the places
    left, by their own basins, largest first. Each is its headwater reach
    followed down to where it ends. ``courses`` list each named river's
    traced rivers by their place in ``rivers``, upper course first, as
    generation joined them; nothing is traced or joined again. A graph
    written without courses gives None.
    """
    graph = graph or {}
    rows, mains = graph.get("river_courses"), graph.get("main_rivers")
    if not isinstance(rows, list) or not isinstance(mains, list):
        return None
    rows = [row for row in rows if isinstance(row, dict) and isinstance(row.get("rank"), int)
            and row.get("main_rivers")]
    place = {int(row["main_rivers"][-1]): int(row["rank"]) - 1 for row in rows}
    taken = set(place.values())
    free = (rank for rank in range(len(mains) + len(rows)) if rank not in taken)
    for index in sorted((index for index in range(len(mains)) if index not in place),
                        key=lambda index: (-float(mains[index].get("drainage_km2") or 0.0), index)):
        place[index] = next(free)
    order = sorted((index for index in place if 0 <= index < len(mains)), key=place.__getitem__)
    position = {index: at for at, index in enumerate(order)}
    reaches, heads = _saved_reaches(graph)
    rivers = []
    for index in order:
        row = mains[index]
        path = _reach_cells(reaches, heads.get(int(row.get("head", -1))))
        rivers.append({"path": np.asarray(path, dtype=np.int64),
                       "mouth": int(row.get("mouth", path[-1] if path else -1)),
                       "drainage_km2": float(row.get("drainage_km2") or 0.0)})
    courses = []
    for row in rows:
        members = [position[int(index)] for index in row["main_rivers"] if int(index) in position]
        if not members:
            continue
        lowest = rivers[members[-1]]
        # The lowest stretch is ranked, and so numbered, by the whole river.
        lowest["course_drainage_km2"] = float(row.get("drainage_km2") or 0.0)
        courses.append({
            "members": members, "path": lowest["path"], "mouth": lowest["mouth"],
            "drainage_km2": float(row.get("drainage_km2") or 0.0),
            "length_km": float(row.get("length_km") or 0.0),
            "through_lakes": [int(value) for value in row.get("through_lakes") or []],
        })
    return rivers, courses


def saved_main_rivers(world_dir: str, graph: dict | None = None) -> list[dict]:
    """The main stems as the styles draw them, rebuilt from the saved graph.

    Each course is its headwater reach followed downstream to the mouth, cell
    for cell the path generation traced. A graph written before the ranking
    was kept has no ``main_rivers``; its stems are then every mouth's longest
    course, ranked by the saved drainage-basin area, the closest saved
    stand-in for the channel catchment: on seed 991 it picks 65 of the 70
    rivers the grimdark style draws, and 83 of Imhof's 90.
    """
    if graph is None:
        from .manifest import read_json
        graph = read_json(os.path.join(world_dir, "hydrology_graph.json"), {}) or {}
    reaches, heads = _saved_reaches(graph)
    ranked = graph.get("main_rivers")
    if isinstance(ranked, list):
        rivers = []
        for row in ranked:
            head = heads.get(int(row.get("head", -1)))
            if head is None:
                continue
            path = _reach_cells(reaches, head)
            if not path or path[-1] != int(row.get("mouth", -2)):
                continue
            rivers.append({"path": np.asarray(path, dtype=np.int64),
                           "mouth": path[-1],
                           "drainage_km2": float(row["drainage_km2"])})
        return rivers

    basins = {int(row["id"]): float(row.get("area_km2") or 0.0)
              for row in graph.get("drainage_basins") or []}
    lengths = {int(row["id"]): float(row.get("length_km") or 0.0)
               for row in reaches.values()}
    by_mouth = {}
    for head in heads.values():
        path = _reach_cells(reaches, head)
        if len(path) < 6:
            continue
        length, reach, seen = 0.0, head, set()
        while reach is not None and int(reach["id"]) not in seen:
            seen.add(int(reach["id"]))
            length += lengths[int(reach["id"])]
            reach = reaches.get(int(reach.get("downstream_reach", -1)))
        current = by_mouth.get(path[-1])
        if current is None or length > current[0]:
            by_mouth[path[-1]] = (length, path)
    basin_id = None
    data_path = os.path.join(world_dir, "world_data.npz")
    if os.path.isfile(data_path):
        with np.load(data_path, allow_pickle=False) as data:
            if "drainage_basin_id" in data.files and "land" in data.files:
                basin_id = np.asarray(data["drainage_basin_id"]).reshape(-1)
                land = np.asarray(data["land"], dtype=bool).reshape(-1)
    rivers = []
    for mouth, (_length, path) in by_mouth.items():
        last_land = path[-1]
        if basin_id is not None and not land[last_land] and len(path) > 1:
            last_land = path[-2]
        area = (basins.get(int(basin_id[last_land]), 0.0)
                if basin_id is not None else 0.0)
        rivers.append({"path": np.asarray(path, dtype=np.int64),
                       "mouth": mouth, "drainage_km2": area})
    rivers.sort(key=lambda river: -river["drainage_km2"])
    return rivers


def saved_named_rivers(world_dir: str, land: Any = None) -> Any:
    """A saved world's rivers numbered as their names are: a hydrology
    stand-in for world/river_courses.numbered_courses, whose ``R<n>`` is the
    river the name forge called ``R<n>``.

    The named courses come from the graph as generation joined them through
    their lakes (:func:`saved_river_records`). The bare main stems
    (:func:`saved_main_rivers`) are ranked by their own basins, with every
    upper stretch above a lake holding a number of its own, so numbering
    them put most names on another river: the World map lettered
    "Mississippi" across the Amazon. A graph saved without courses gives the
    stems, the closest it holds. None if the world saved no rivers.
    """
    from types import SimpleNamespace
    from .manifest import read_json
    graph = read_json(os.path.join(world_dir, "hydrology_graph.json"), {}) or {}
    records = saved_river_records(graph)
    if records is not None:
        rivers, courses = records
        return SimpleNamespace(rivers=rivers, river_courses=courses, land=land)
    rivers = saved_main_rivers(world_dir, graph)
    return SimpleNamespace(rivers=rivers, land=land) if rivers else None


def write_hydrology_graph(world_dir: str, hydrology: Any) -> str:
    path = os.path.join(world_dir, "hydrology_graph.json")
    atomic_write_json(path, build_hydrology_graph(hydrology), compact=True)
    return path
