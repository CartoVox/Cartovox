"""Dams the author builds, and the reservoirs they hold back.

A dam is drawn with the Sculptor's Road tool (its Kind list's Dam) across a
valley, from one side to the other, and kept in the record a drawn road is
kept in (``domain: settlement, action: draw, feature_type: dam``), so it is
listed, undone and withdrawn as any applied edit, and a rebuild that starts
at the peoples applies it.

The reservoir is the real ground's: the river the line crosses is the cell
under it that drains the most, the dam's crest stands as high as the lower
of its two ends (where the dam meets the valley sides), and the lake is
every cell upstream of the line, joined edge to edge to the river above the
dam, lying below that crest. The line itself bounds it. A fill that runs
round an end of the dam to the river below, or out to the sea, means the dam
does not close the valley: nothing is flooded and the report says so.

The reservoir is not cut into the height field or the rivers (a world-scale
cell is tens of kilometres across, and the saved hydrology stays the
simulation's). It is flooded ground for the peoples: no town is sited under
the water (world/civilization.py ``flooded``), so the villages there move
away and are named in the report; no generated road crosses it
(world/settlement.py ``reservoir_mask``); and every map draws it as a lake
behind its dam.

Downstream, the dam evens out the year: the reservoir stores the wet
season's surplus and releases it in the dry one, and loses what evaporates
from its surface. The river's monthly flow below the dam is reckoned from
the simulation's four seasonal discharges at the dam, before and after, by a
plain reservoir rule (release the year's mean inflow less evaporation, spill
what the reservoir cannot hold, give what it has when it runs low).

A world with no dam writes nothing here (:data:`SAVED_FILE` is written only
when a dam is drawn).
"""

from __future__ import annotations

import math
import os
from collections import deque
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence

import numpy as np

from .manifest import atomic_write_json, read_json

SAVED_FILE = "dams.json"
SCHEMA_VERSION = 1
DAM_PREFIX = "settlement:dam:drawn:"
MAX_DAMS = 16
#: A crest less than this far above the riverbed holds no reservoir worth the name.
MIN_HEAD_M = 5.0
#: A reservoir never floods more than this share of the world's land (a line
#: drawn across a continent's lowland is not a dam).
MAX_LAND_SHARE = 0.02
MONTHS = 12
#: The months the four simulated seasons stand at (midwinter, spring,
#: midsummer, autumn), counted from midwinter.
SEASON_MONTHS = (0, 3, 6, 9)
#: Open-water evaporation, mm a year per degree above -10 °C (a plain
#: temperature rule, capped at 2,500 mm).
EVAPORATION_MM_PER_DEGREE = 30.0


def is_author_dam(operation: Any) -> bool:
    """A dam the author drew with the Road tool's Dam kind."""
    return (isinstance(operation, Mapping) and operation.get("domain") == "settlement"
            and operation.get("action") == "draw" and operation.get("feature_type") == "dam")


def author_dams(operations: Iterable[Mapping[str, Any]]) -> tuple:
    """The enabled dams the author drew, in drawing order, and the ids of
    those with no line."""
    from .drawn_rivers import normalise_roads
    from .edit_schema import enabled_operations
    dams, invalid = [], []
    for operation in enabled_operations(operations):
        if not is_author_dam(operation):
            continue
        rows = normalise_roads([{"points": operation.get("points")}])
        if not rows:
            invalid.append(str(operation.get("id")))
            continue
        dams.append({"id": str(operation.get("id") or ""), "points": rows[0]["points"],
                     "name": str(operation.get("name") or "").strip()[:120]})
    return dams[:MAX_DAMS], invalid


def flood(elevation: np.ndarray, land: np.ndarray, drainage: np.ndarray,
          line: Sequence[Sequence[int]], *, max_cells: int, grid=None) -> Dict[str, Any]:
    """The reservoir one dam line holds back on this ground.

    Returns ``status`` (``applied``, ``no_river``, ``low``, ``leaks``,
    ``too_large``), the ``river`` cell, ``crest_m``, ``bed_m`` and the
    reservoir ``mask`` (applied only)."""
    from .canals import waterwork_neighbours
    height, width = land.shape
    cells = [(int(r), int(c)) for r, c in line]
    on = {cell for cell in cells}
    wet = [cell for cell in cells if land[cell]]
    if len(wet) < 1:
        return {"status": "no_river"}
    river = max(wet, key=lambda cell: (float(drainage[cell]), cell))
    ends = [cells[0], cells[-1]]
    crest = float(min(elevation[ends[0]], elevation[ends[1]]))
    bed = float(elevation[river])
    out = {"river": list(river), "crest_m": round(crest, 1), "bed_m": round(bed, 1)}
    if crest - bed < MIN_HEAD_M:
        return {**out, "status": "low"}
    # The river above the dam drains less than the dam's cell and runs into
    # it; the river below drains at least as much.
    around = [cell for cell in waterwork_neighbours(*river, land.shape, grid)
              if cell not in on and land[cell]]
    upstream = [cell for cell in around if drainage[cell] < drainage[river]]
    downstream = [cell for cell in around if drainage[cell] >= drainage[river]]
    if not upstream:
        return {**out, "status": "no_river"}
    seed = max(upstream, key=lambda cell: (float(drainage[cell]), cell))
    below = set(downstream)
    mask = np.zeros_like(land)
    if elevation[seed] >= crest:
        return {**out, "status": "low"}
    mask[seed] = True
    queue = deque([seed])
    count = 1
    while queue:
        cell = queue.popleft()
        if getattr(grid, "edge", None) == "sea" and (cell[0] in (0, height - 1) or cell[1] in (0, width - 1)):
            return {**out, "status": "leaks", "at": list(cell)}
        for near in waterwork_neighbours(*cell, land.shape, grid):
            if mask[near] or near in on:
                continue
            if not land[near]:
                # Open water beside the fill: the valley is open to the sea.
                return {**out, "status": "leaks", "at": list(near)}
            if elevation[near] >= crest:
                continue
            if near in below:
                return {**out, "status": "leaks", "at": list(near)}
            mask[near] = True
            count += 1
            if count > max_cells:
                return {**out, "status": "too_large"}
            queue.append(near)
    return {**out, "status": "applied", "mask": mask}


class DamWorks:
    """The author's dams laid on one rebuild's ground: each dam's line,
    reservoir and report, and the union of their reservoirs."""

    def __init__(self):
        self.dams: List[Dict[str, Any]] = []
        self.results: Dict[str, Dict[str, Any]] = {}
        self.mask: Optional[np.ndarray] = None


def lay_dams(grid, elevation: np.ndarray, land: np.ndarray, hyd: Any,
             operations: Iterable[Mapping[str, Any]], clim: Any = None) -> DamWorks:
    """Flood each dam's reservoir on the rebuilt ground (see :func:`flood`)."""
    from .canals import waterwork_cells
    works = DamWorks()
    dams, invalid = author_dams(operations)
    for key in invalid:
        works.results[key] = {"status": "invalid"}
    if not dams:
        return works
    land = np.asarray(land, dtype=bool)
    elevation = np.asarray(elevation, dtype=float)
    height, width = land.shape
    drainage = getattr(hyd, "drainage_km2", None) if hyd is not None else None
    drainage = (np.zeros_like(elevation) if drainage is None
                else np.asarray(drainage, dtype=float).reshape(height, width))
    area = np.asarray(getattr(grid, "cell_area_km2", np.ones_like(elevation)), dtype=float)
    area = np.broadcast_to(area, land.shape)
    union = np.zeros_like(land)
    max_cells = max(16, int(MAX_LAND_SHARE * land.sum()))
    for dam in dams:
        key = dam["id"]
        cells = waterwork_cells(dam["points"], land.shape, grid)
        if len(cells) < 2 or (getattr(grid, "plane", False) and any(not grid.inside[cell] for cell in cells)):
            works.results[key] = {"status": "invalid"}
            continue
        found = flood(elevation, land, drainage, cells, max_cells=max_cells, grid=grid)
        record = {"id": key, "name": dam["name"] or None, "points": dam["points"],
                  "cells": [list(cell) for cell in cells],
                  **{name: value for name, value in found.items() if name != "mask"}}
        mask = found.get("mask")
        if mask is not None:
            mask = mask & ~union
            depth = np.clip(found["crest_m"] - elevation, 0.0, None)
            record["area_km2"] = round(float(area[mask].sum()), 1)
            record["volume_km3"] = round(float((depth[mask] * area[mask]).sum()) / 1000.0, 3)
            record["max_depth_m"] = round(float(depth[mask].max()), 1) if mask.any() else 0.0
            record["reservoir_cells"] = int(mask.sum())
            record["flow"] = monthly_flow(grid, hyd, clim, tuple(found["river"]), mask,
                                          record["volume_km3"], area)
            union |= mask
            record["mask"] = mask
        works.results[key] = {"status": found["status"], "cells": len(cells),
                              **({"area_km2": record["area_km2"]} if "area_km2" in record else {})}
        works.dams.append(record)
    works.mask = union if union.any() else None
    return works


# ---------------------------------------------------------------------------
# The river below the dam
# ---------------------------------------------------------------------------

def _seasonal_inflow(grid, hyd: Any, river: tuple) -> Optional[np.ndarray]:
    """The four seasons' discharge at the dam, m³/s, from the simulation."""
    seasonal = getattr(hyd, "discharge_seasonal_m3yr", None)
    weights = getattr(hyd, "discharge_season_weights", None)
    if seasonal is None or weights is None:
        return None
    seasonal = np.asarray(seasonal, dtype=float)
    count = seasonal.shape[0]
    if count < 4:
        return None
    seasonal = seasonal.reshape(count, -1)
    index = river[0] * grid.w + river[1]
    cfg = getattr(hyd, "cfg", None)
    year_s = (float(getattr(cfg, "year_length_days", 365.25)) * float(getattr(cfg, "day_length_hours", 24.0))
              * 3600.0)
    weights = np.maximum(np.asarray(weights, dtype=float), 1e-6)
    return np.array([seasonal[i, index] / (year_s * weights[i]) for i in range(4)])


def _months(seasons: Sequence[float]) -> np.ndarray:
    """Twelve monthly values from the four seasons', joined round the year."""
    at = np.array(SEASON_MONTHS + (MONTHS,), dtype=float)
    values = np.append(np.asarray(seasons, dtype=float), seasons[0])
    return np.interp(np.arange(MONTHS, dtype=float), at, values)


def monthly_flow(grid, hyd: Any, clim: Any, river: tuple, mask: np.ndarray, volume_km3: float,
                 area: np.ndarray) -> Optional[Dict[str, Any]]:
    """The river's monthly flow below the dam before and after it, m³/s.

    The reservoir releases the year's mean inflow less what evaporates from
    its surface, banks the surplus while it has room, spills the rest, and
    gives what it holds when it runs low; three years are run from half full
    and the third is reported."""
    monthly = getattr(hyd, "discharge_monthly_m3s", None) if getattr(grid, "plane", False) else None
    if monthly is None:
        seasons = _seasonal_inflow(grid, hyd, river)
        if seasons is None:
            return None
        inflow = _months(seasons)
    else:
        inflow = np.asarray(monthly)[:, river[0], river[1]]
    inflow = np.clip(inflow, 0.0, None)
    month_s = 365.25 * 86400.0 / MONTHS
    surface_m2 = float(area[mask].sum()) * 1e6
    mean_t = _cell_value(clim, "temp_annual", river, 10.0)
    warm = _cell_value(clim, "temp_warmest", river, mean_t + 8.0)
    cold = _cell_value(clim, "temp_coldest", river, mean_t - 8.0)
    rain_mm = _cell_value(clim, "precip_annual", river, 0.0)
    temps = mean_t + (warm - cold) / 2.0 * -np.cos(2.0 * np.pi * np.arange(MONTHS) / MONTHS)
    gross = np.clip(EVAPORATION_MM_PER_DEGREE * (temps + 10.0), 0.0, 2500.0) / MONTHS
    net_mm = np.clip(gross - rain_mm / MONTHS, 0.0, None)
    evaporation = net_mm / 1000.0 * surface_m2 / month_s
    capacity = max(volume_km3, 0.0) * 1e9
    target = max(0.0, float(inflow.mean() - evaporation.mean()))
    storage = capacity / 2.0
    released = np.zeros(MONTHS)
    for _year in range(3):
        for month in range(MONTHS):
            storage += (inflow[month] - evaporation[month] - target) * month_s
            out = target
            if storage > capacity:
                out += (storage - capacity) / month_s
                storage = capacity
            elif storage < 0.0:
                out = max(0.0, out + storage / month_s)
                storage = 0.0
            released[month] = out
    before = [round(float(value), 2) for value in inflow]
    after = [round(float(value), 2) for value in released]
    low, high = int(np.argmin(inflow)), int(np.argmax(inflow))
    return {"before_m3s": before, "after_m3s": after,
            "evaporation_m3s": round(float(evaporation.mean()), 3),
            "fill_years": round(capacity / max(float(inflow.mean()) * 365.25 * 86400.0, 1e-9), 2),
            "low_month": low, "high_month": high,
            "low_change": _change(inflow[low], released[low]),
            "high_change": _change(inflow[high], released[high]),
            "months_from": "midwinter"}


def _change(before: float, after: float) -> Optional[float]:
    return None if before <= 1e-9 else round((after - before) / before, 3)


def _cell_value(source: Any, name: str, cell: tuple, default: float) -> float:
    field = getattr(source, name, None) if source is not None else None
    if field is None:
        return float(default)
    field = np.asarray(field, dtype=float)
    try:
        value = float(field.reshape(-1)[cell[0] * field.shape[-1] + cell[1]] if field.ndim == 1
                      else field[cell])
    except (IndexError, ValueError):
        return float(default)
    return value if math.isfinite(value) else float(default)


# ---------------------------------------------------------------------------
# Reports and the saved record
# ---------------------------------------------------------------------------

def submerged(works: DamWorks, world_dir: str) -> None:
    """Name, for each reservoir, the towns of the saved world that stood
    where its water lies now: they move away on this rebuild. A dam applied
    before keeps the towns it drowned then."""
    summary = read_json(os.path.join(world_dir, "world_summary.json"), {}) or {}
    cities = (summary.get("names") or {}).get("cities") or {}
    places = []
    for prefix, key in (("C", "cradles"), ("s", "secondary_centres"), ("t", "towns")):
        for number, row in enumerate(summary.get(key) or [], 1):
            if isinstance(row, Mapping) and "row" in row and "col" in row:
                role = f"{prefix}{number}"
                places.append((int(row["row"]), int(row["col"]), str(cities.get(role) or role)))
    before = {row.get("edit_id"): row for row in saved_dams(world_dir)}
    for dam in works.dams:
        mask = dam.get("mask")
        drowned = []
        if mask is not None:
            drowned = sorted({name for row, col, name in places
                              if 0 <= row < mask.shape[0] and 0 <= col < mask.shape[1] and mask[row, col]})
        kept = before.get(dam["id"]) or {}
        if kept.get("crest_m") == dam.get("crest_m"):
            drowned = sorted(set(drowned) | set(kept.get("submerged") or []))
        dam["submerged"] = drowned
        if dam["id"] in works.results and mask is not None:
            works.results[dam["id"]]["submerged"] = len(drowned)


def report_author_dams(works: Optional[DamWorks], operations: Iterable[Mapping[str, Any]]) -> list:
    """Say, dam by dam, whether it holds a reservoir, and how large."""
    from .edit_schema import enabled_operations
    from .feature_edits import _result
    results = works.results if works is not None else {}
    reports = []
    for operation in enabled_operations(operations):
        if not is_author_dam(operation):
            continue
        row = results.get(str(operation.get("id"))) or {"status": "invalid"}
        extra = {key: row[key] for key in ("area_km2", "submerged") if key in row}
        reports.append(_result(operation, row.get("status", "invalid"), int(row.get("cells", 0)),
                               action="draw", **extra))
    return reports


def _outline(mask: np.ndarray) -> List[List[List[float]]]:
    """A reservoir's shore as rings of [lon, lat], cell edges traced."""
    import cv2
    height, width = mask.shape
    contours, _ = cv2.findContours(mask.astype(np.uint8), cv2.RETR_CCOMP, cv2.CHAIN_APPROX_SIMPLE)
    rings = []
    for contour in contours:
        points = contour.reshape(-1, 2)
        if len(points) < 3:
            continue
        rings.append([[round(-180.0 + (float(x) + 0.5) * 360.0 / width, 4),
                       round(90.0 - (float(y) + 0.5) * 180.0 / height, 4)] for x, y in points])
    return rings


def name_dams(works: DamWorks, cities: Mapping[str, str], names: Mapping[str, Any]) -> None:
    """A dam the author left unnamed is named after the river it holds back,
    else numbered; its reservoir after the dam."""
    for number, dam in enumerate(works.dams, 1):
        if not dam.get("name"):
            dam["name"] = f"Dam {number}"
        base = str(dam["name"])
        dam["reservoir_name"] = (base[:-4].strip() + " Reservoir" if base.endswith(" Dam")
                                 else f"{base} Reservoir")


def write_saved_dams(world_dir: str, works: Optional[DamWorks]) -> None:
    """Save the dams a rebuild laid, or take away the file of a world whose
    last dam was withdrawn; a world that never had one writes nothing."""
    path = os.path.join(world_dir, SAVED_FILE)
    rows = []
    for number, dam in enumerate(works.dams if works is not None else [], 1):
        row = {key: value for key, value in dam.items() if key not in ("mask", "id")}
        mask = dam.get("mask")
        row.update({"id": f"{DAM_PREFIX}{dam['id']}", "edit_id": dam["id"], "number": number})
        if mask is not None:
            row["reservoir"] = np.argwhere(mask).tolist()
            row["shore"] = _outline(mask)
        rows.append(row)
    if not rows:
        if os.path.exists(path):
            os.remove(path)
        return
    atomic_write_json(path, {"schema_version": SCHEMA_VERSION, "dams": rows}, compact=True)


def saved_dams(world_dir: str) -> List[dict]:
    """The dams a saved world holds; none for a world that has none."""
    data = read_json(os.path.join(world_dir, SAVED_FILE), {}) or {}
    if not isinstance(data, Mapping) or data.get("schema_version") != SCHEMA_VERSION:
        return []
    return [row for row in data.get("dams") or [] if isinstance(row, Mapping)
            and isinstance(row.get("points"), list) and len(row["points"]) >= 2]


def saved_reservoir_mask(world_dir: str, shape: tuple) -> Optional[np.ndarray]:
    """The saved reservoirs as one mask on the world's grid, or None."""
    mask = None
    for row in saved_dams(world_dir):
        cells = np.asarray(row.get("reservoir") or [], dtype=np.int64).reshape(-1, 2)
        if not len(cells):
            continue
        if mask is None:
            mask = np.zeros(shape, dtype=bool)
        keep = (cells[:, 0] < shape[0]) & (cells[:, 1] < shape[1])
        mask[cells[keep, 0], cells[keep, 1]] = True
    return mask


def dam_features(world_dir: str) -> List[dict]:
    """The saved dams and their reservoirs as GeoJSON."""
    from .walls import _rounded, wall_segments
    out = []
    for row in saved_dams(world_dir):
        runs = wall_segments(row["points"])
        if runs:
            geometry = ({"type": "LineString", "coordinates": runs[0]} if len(runs) == 1
                        else {"type": "MultiLineString", "coordinates": runs})
            out.append({"type": "Feature", "geometry": _rounded(geometry), "properties": {
                "id": f"dam_{row['number']}", "name": row.get("name"), "type": "Dam",
                "source": "author", "edit_id": row.get("edit_id"), "status": row.get("status"),
                "crest_m": row.get("crest_m")}})
        if row.get("shore"):
            out.append({"type": "Feature", "geometry": {
                "type": "Polygon", "coordinates": [ring + ring[:1] for ring in row["shore"]]},
                "properties": {"id": f"reservoir_{row['number']}", "name": row.get("reservoir_name"),
                               "type": "Reservoir", "source": "author",
                               "area_km2": row.get("area_km2"), "volume_km3": row.get("volume_km3"),
                               "submerged": row.get("submerged") or []}})
    return out


def waterworks(world_dir: str) -> Dict[str, Any]:
    """What the last build made of each canal and dam the author drew, by the
    edit that drew it, for the Sculptor's Applied edits and World map card."""
    from .canals import saved_canals
    canals = [{"id": row.get("edit_id"), "name": row.get("name"), "status": row.get("status"),
               "length_km": row.get("length_km"), "cut_km": row.get("cut_km"),
               "lanes": len(row.get("lanes") or []), "lanes_new": row.get("lanes_new", 0),
               "km_saved": row.get("km_saved_most", 0.0), "days_saved": row.get("days_saved_most", 0.0)}
              for row in saved_canals(world_dir)]
    dams = [{"id": row.get("edit_id"), "name": row.get("name"), "status": row.get("status"),
             "reservoir": row.get("reservoir_name"), "crest_m": row.get("crest_m"), "bed_m": row.get("bed_m"),
             "area_km2": row.get("area_km2"), "volume_km3": row.get("volume_km3"),
             "max_depth_m": row.get("max_depth_m"),
             "submerged": list(row.get("submerged") or []), "flow": row.get("flow")}
            for row in saved_dams(world_dir)]
    return {"schema_version": 1, "canals": canals, "dams": dams}


def rename_waterwork(world_dir: str, edit_id: str, new_name: str) -> Dict[str, Any]:
    """Rename a saved canal or dam (and its matching applied edit in
    ``world_edits.json`` so rebuilds keep the author's chosen name)."""
    from . import canals as canals_mod
    from .map_documents import synchronized
    from .ui_text import Text

    target_id = str(edit_id or "").strip()
    clean_name = " ".join(str(new_name or "").split()).strip()[:120]
    if not target_id or not clean_name:
        raise ValueError(Text("Give the canal or dam a name."))

    @synchronized
    def _apply(_world_dir: str) -> Dict[str, Any]:
        found = False
        # 1. Check canals.json
        cpath = os.path.join(_world_dir, canals_mod.SAVED_FILE)
        cdata = read_json(cpath, None)
        if isinstance(cdata, Mapping) and isinstance(cdata.get("canals"), list):
            changed = False
            rows = []
            for row in cdata["canals"]:
                item = dict(row)
                if str(item.get("edit_id") or "") == target_id or str(item.get("id") or "") == target_id:
                    item["name"] = clean_name
                    target_key = str(item.get("edit_id") or target_id)
                    changed = True
                    found = True
                rows.append(item)
            if changed:
                atomic_write_json(cpath, {**dict(cdata), "canals": rows}, compact=True)
        # 2. Check dams.json
        dpath = os.path.join(_world_dir, SAVED_FILE)
        ddata = read_json(dpath, None)
        if isinstance(ddata, Mapping) and isinstance(ddata.get("dams"), list):
            changed = False
            rows = []
            for row in ddata["dams"]:
                item = dict(row)
                if str(item.get("edit_id") or "") == target_id or str(item.get("id") or "") == target_id:
                    item["name"] = clean_name
                    item["reservoir_name"] = (
                        clean_name[:-4].strip() + " Reservoir" if clean_name.endswith(" Dam")
                        else f"{clean_name} Reservoir"
                    )
                    changed = True
                    found = True
                rows.append(item)
            if changed:
                atomic_write_json(dpath, {**dict(ddata), "dams": rows}, compact=True)
        if not found:
            raise LookupError(Text("No saved canal or dam with that identity."))
        # 3. Mirror the name onto world_edits.json so future rebuilds preserve it.
        epath = os.path.join(_world_dir, "world_edits.json")
        edata = read_json(epath, None)
        if isinstance(edata, Mapping) and isinstance(edata.get("operations"), list):
            ops = []
            touched = False
            for op in edata["operations"]:
                if isinstance(op, Mapping) and str(op.get("id") or "") == target_id:
                    ops.append({**dict(op), "name": clean_name})
                    touched = True
                else:
                    ops.append(op)
            if touched:
                atomic_write_json(epath, {**dict(edata), "operations": ops})
        return {**waterworks(_world_dir), "renamed": {"id": target_id, "name": clean_name}}

    return _apply(world_dir)


def footprint(world_dir: str, grid, operation: Mapping[str, Any]) -> np.ndarray:
    """The cells one dam reaches on the saved world: its line and the
    reservoir it would flood there (world/local_regeneration.py)."""
    from .canals import waterwork_cells
    mask = np.zeros((grid.h, grid.w), dtype=bool)
    dams, _invalid = author_dams([operation])
    if not dams:
        return mask
    cells = waterwork_cells(dams[0]["points"], mask.shape, grid)
    for row, col in cells:
        mask[row, col] = True
    try:
        with np.load(os.path.join(world_dir, "world_data.npz"), allow_pickle=False) as saved:
            elevation = np.asarray(saved["elevation"], dtype=float)
            land = np.asarray(saved["land"], dtype=bool)
            drainage = np.asarray(saved["drainage_km2"], dtype=float)
    except (OSError, KeyError, ValueError):
        return mask
    if elevation.shape != mask.shape or len(cells) < 2:
        return mask
    found = flood(elevation, land, drainage, cells, max_cells=max(16, int(MAX_LAND_SHARE * land.sum())), grid=grid)
    if found.get("mask") is not None:
        mask |= found["mask"]
    return mask
