"""Each saved lake's and closed hollow's water budget, and the named river
each channel cell runs in, for one inspected cell.

The hydrology graph records the settled budget of every lake and of every
hollow that receives water without holding a painted lake, and on every
channel reach the named river (its ``river_courses`` rank) its water runs
in. A click needs one row of it, and the graph of a default-size world is
several megabytes, so the rows are indexed once per saved graph (keyed by
its file stamp) and read from the index. Rates are the graph's annual
volumes over the world's own year.
"""
from __future__ import annotations

from functools import lru_cache
import os
from typing import Any, Mapping, Optional

from .manifest import read_json


def _rate(value: Any, year: float) -> Optional[float]:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number / year if year > 0 else None


@lru_cache(maxsize=8)
def _index(path: str, stamp: tuple, fallback_year: float) -> Mapping[str, Any]:
    graph = read_json(path, {}) or {}
    routing = graph.get("lake_routing") or {}
    year = float(routing.get("seconds_per_year") or fallback_year)
    model = routing.get("model_version")
    lakes = {}
    for node in graph.get("lakes") or []:
        try:
            lake_id = int(node["id"])
        except (KeyError, TypeError, ValueError):
            continue
        budget = node.get("annual_water_balance_m3") or {}
        extra = node.get("routing") or {}
        outlet = node.get("outlet") or None
        lakes[lake_id] = {
            "model_version": model,
            "spills": bool(node.get("hydrologically_open")),
            "level_basis": extra.get("level_basis"),
            "inflow_m3s": _rate(budget.get("inflow"), year),
            "direct_rain_m3s": _rate(budget.get("direct_precipitation"), year),
            "evaporation_m3s": _rate(budget.get("evaporation"), year),
            "seepage_m3s": _rate(budget.get("seepage"), year),
            "outflow_m3s": _rate(budget.get("outflow"), year),
            "storage_change_m3s": _rate(budget.get("storage_change"), year),
            "area_km2": node.get("area_km2"),
            "volume_km3": node.get("volume_km3"),
            "residence_years": node.get("residence_time_years"),
            "shoreline_share": extra.get("shoreline_fraction"),
            "outlet": ({"latitude": outlet.get("latitude"), "longitude": outlet.get("longitude")}
                       if isinstance(outlet, Mapping) else None),
        }
    hollows = {}
    for record in routing.get("terminal_hollow_records") or []:
        facts = {
            "kind": record.get("kind"),
            "inflow_m3s": _rate(record.get("inflow_m3yr"), year),
            "outflow_m3s": _rate(record.get("outflow_m3yr"), year),
            "wet_share": record.get("shoreline_fraction"),
            "wet_area_km2": record.get("wet_area_km2"),
        }
        cells = [record.get("pit"), *(record.get("shoreline_cells") or [])]
        for cell in cells:
            if isinstance(cell, int):
                hollows[cell] = facts
    # Which named river each channel cell runs in (world/river_courses), by
    # its measured rank; a reader numbers it with the names' feature order.
    # A reach's last cell is the confluence it ends at, the first cell of the
    # reach below: that river's, not the tributary's.
    river_cells, confluences = {}, {}
    for reach in graph.get("river_reaches") or []:
        rank = reach.get("river_course")
        if isinstance(rank, int) and rank > 0:
            cells = [cell for cell in reach.get("cells") or [] if isinstance(cell, int)]
            if cells and int(reach.get("downstream_reach", -1)) >= 0:
                confluences.setdefault(cells.pop(), rank)
            for cell in cells:
                river_cells.setdefault(cell, rank)
    for cell, rank in confluences.items():
        river_cells.setdefault(cell, rank)
    return {"lakes": lakes, "hollows": hollows, "river_cells": river_cells}


def saved_facts(world_dir: str) -> Mapping[str, Any]:
    """The indexed lake and hollow budgets of a saved world (empty if absent)."""
    from .freshness import stat_stamp
    path = os.path.join(world_dir, "hydrology_graph.json")
    if not os.path.isfile(path):
        return {"lakes": {}, "hollows": {}, "river_cells": {}}
    config = read_json(os.path.join(world_dir, "world_config.json"), {}) or {}
    year = (float(config.get("year_length_days") or 365.25)
            * float(config.get("day_length_hours") or 24.0) * 3600.0)
    return _index(os.path.realpath(path), tuple(stat_stamp(path)), year)
