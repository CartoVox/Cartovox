"""Portable topology manifest for Hydrology V2.

The numerical archive carries cell fields; this companion file preserves the
graph structure that rasters cannot express: depression hierarchy, lake water
balances, watershed termini, and directed river reaches.
"""

from __future__ import annotations

import os
from typing import Any

import numpy as np

from .manifest import atomic_write_json


HYDROLOGY_GRAPH_SCHEMA_VERSION = 2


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
    depressions = []
    for basin in getattr(hydrology, "depression_basins", []):
        depressions.append({
            "id": int(basin.id),
            "parent_id": int(basin.parent_id),
            "conditioning": str(basin.conditioning),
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
            },
            "seasonal_outflow_m3": [round(float(value), 3)
                                      for value in lake.seasonal_outflow_m3yr],
            "residence_time_years": round(float(lake.residence_time_years), 6),
            "inlet_branch_ids": [int(value) for value in
                                  link.get("inlet_branch_ids", [])],
            "outlet_branch_ids": [int(value) for value in
                                   link.get("outlet_branch_ids", [])],
        })

    reaches = []
    for reach in getattr(hydrology, "river_reaches", []):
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
            "mean_discharge_m3s": round(float(
                reach.get("mean_discharge_m3s", 0.0)), 6),
            "minimum_discharge_m3s": round(float(
                reach.get("minimum_discharge_m3s", 0.0)), 6),
            "peak_discharge_m3s": round(float(
                reach.get("peak_discharge_m3s", 0.0)), 6),
            "bankfull_width_m": round(float(
                reach.get("bankfull_width_m", 0.0)), 4),
            "bankfull_depth_m": round(float(
                reach.get("bankfull_depth_m", 0.0)), 4),
            "floodplain_width_km": round(float(
                reach.get("floodplain_width_km", 0.0)), 4),
            "slope": round(float(reach.get("slope", 0.0)), 8),
            "sinuosity_target": round(float(
                reach.get("sinuosity_target", 1.0)), 6),
            "sediment_supply": round(float(
                reach.get("sediment_supply", 0.0)), 6),
            "bank_cohesion": round(float(
                reach.get("bank_cohesion", 0.0)), 6),
            "confinement": round(float(reach.get("confinement", 0.0)), 6),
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
        reaches.append(record)

    return {
        "schema_version": HYDROLOGY_GRAPH_SCHEMA_VERSION,
        "model": "Hydrology V2",
        "routing": "D-infinity distributed hillslopes and canonical channel DAG",
        "season_names": [str(value) for value in
                         getattr(hydrology, "discharge_season_names", ())],
        "conditioning": dict(getattr(
            hydrology, "conditioning_diagnostics", {})),
        "geometry": dict(getattr(
            hydrology, "river_geometry_diagnostics", {})),
        "river_diagnostics": dict(getattr(
            hydrology, "river_diagnostics", {})),
        "drainage_basins": list(getattr(hydrology, "drainage_basins", [])),
        "depressions": depressions,
        "lakes": lakes,
        "river_nodes": list(getattr(hydrology, "river_nodes", [])),
        "river_reaches": reaches,
    }


def write_hydrology_graph(world_dir: str, hydrology: Any) -> str:
    path = os.path.join(world_dir, "hydrology_graph.json")
    atomic_write_json(path, build_hydrology_graph(hydrology), compact=True)
    return path
