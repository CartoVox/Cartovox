"""A flat world's atlas (docs/design/flat-worlds.md, section 13).

A globe's atlas frames its plates in degrees of latitude and longitude and
sizes them by ``cos(latitude)`` (world/plates.py). A flat world is a sheet:
its cells are square, every cell the same size, and there is no projection
between the ground and the page. The plates are framed here in km on the
sheet and handed on in the sheet's frame degrees (world/planar_grid.py), so
every reader of a plate's ``region`` -- the renderer's cell window, the
plate editor's frame, the label editor, closer looks and the bound atlas --
reads it unchanged. A frame degree is a fixed number of km across and down
on a sheet, so a window of frame degrees is a rectangle of km.

* **Framing** (:func:`window_km`, :func:`bbox_window`, :func:`whole_window`):
  the planar twins of world/plates.py's three framers, which call them when
  their grid is a sheet. Windows keep inside the sheet; only a torus's are
  carried over its east-west seam, as a globe's are over the date line.
* **Rivers** (:func:`river_reaches`): the flat build traces no reaches, so
  they are traced here from the saved drainage tree, junction to junction,
  with the globe's reach fields (path, drainage, discharge, stream order).
* **The plan** (:func:`write`): the flat build writes ``atlas_source.json``
  and frames the plates for later -- the world sheet, its continents, a
  plate per realm and the author's own regions marked for the atlas -- as a
  globe's "later" atlas does, so the Atlas screen lists them to be drawn.
"""

from __future__ import annotations

import os
from typing import Any, Dict, List, Mapping, Optional

import numpy as np

def _span(grid):
    return float(grid.width_km), float(grid.height_km)


def frame_km(grid, region) -> Dict[str, float]:
    """A window in frame degrees as km from the sheet's middle (east and
    north positive): ``{"west", "east", "south", "north"}``."""
    south, north, west, east = (float(v) for v in region)
    width_km, height_km = _span(grid)
    return {"west": round(west / 360.0 * width_km, 1), "east": round(east / 360.0 * width_km, 1),
            "south": round(south / 180.0 * height_km, 1),
            "north": round(north / 180.0 * height_km, 1)}


def _region(grid, x0, x1, y0, y1):
    """km bounds from the sheet's middle as a frame-degree window."""
    width_km, height_km = _span(grid)
    return (float(y0 / height_km * 180.0), float(y1 / height_km * 180.0),
            float(x0 / width_km * 360.0), float(x1 / width_km * 360.0))


def _kept_inside(lo, hi, half):
    """A span slid back inside ``-half..half``, no wider than the sheet."""
    size = min(hi - lo, 2.0 * half)
    if lo < -half:
        lo = -half
    if lo + size > half:
        lo = half - size
    return lo, lo + size


def window_km(grid, lat_c, lon_c, height_km, aspect=1.35, wrap=False):
    """A window ``height_km`` high and ``aspect`` times as wide, centred on a
    frame point: ``world.plates._window_from_km`` on the sheet. It is slid
    back inside the sheet, except across a torus's east-west seam when
    ``wrap`` asks for it."""
    width_km, height_km_sheet = _span(grid)
    x_c, y_c = float(lon_c) / 360.0 * width_km, float(lat_c) / 180.0 * height_km_sheet
    h = min(float(height_km), height_km_sheet)
    w = min(h * float(aspect), width_km)
    y0, y1 = _kept_inside(y_c - h / 2.0, y_c + h / 2.0, height_km_sheet / 2.0)
    x0, x1 = x_c - w / 2.0, x_c + w / 2.0
    if not (wrap and getattr(grid, "wraps", False)):
        x0, x1 = _kept_inside(x0, x1, width_km / 2.0)
    elif x0 < -width_km / 2.0:
        # The western edge inside the sheet, the eastern past it.
        x0, x1 = x0 + width_km, x1 + width_km
    return _region(grid, x0, x1, y0, y1)


def _cells_km(grid, cells):
    """The cells' km extents ``(x0, x1, y0, y1)`` to their outer edges, and
    whether they run over a torus's seam (the east edge then past it)."""
    from .plates import _smallest_arc
    rows, cols = cells[:, 0], cells[:, 1]
    half = 0.5 * float(grid.cell_km)
    y = np.asarray(grid.y_km)[rows]
    lon = np.asarray(grid.lon_deg)[cols]
    if getattr(grid, "wraps", False):
        west, east = _smallest_arc(lon)
    else:
        west, east = float(lon.min()), float(lon.max())
    width_km = float(grid.width_km)
    x0, x1 = west / 360.0 * width_km - half, east / 360.0 * width_km + half
    return x0, x1, float(y.min()) - half, float(y.max()) + half, east > 180.0


def bbox_window(grid, cells, margin=0.10, min_height_km=1500.0, aspect=1.35,
                max_expand=0.20):
    """``world.plates._bbox_window`` on the sheet: the cells, padded by
    ``margin``, widened or heightened toward ``aspect`` by at most
    ``max_expand`` of their own extent, never below ``min_height_km``."""
    x0, x1, y0, y1, across = _cells_km(grid, np.asarray(cells))
    dw, dh = (x1 - x0) * margin, (y1 - y0) * margin
    x0, x1, y0, y1 = x0 - dw, x1 + dw, y0 - dh, y1 + dh
    w, h = x1 - x0, y1 - y0
    x_c, y_c = (x0 + x1) / 2.0, (y0 + y1) / 2.0
    width_km, height_km = _span(grid)
    if h < min_height_km:
        return window_km(grid, y_c / height_km * 180.0, x_c / width_km * 360.0,
                         min_height_km, aspect, wrap=across)
    if w < h * aspect:
        w = min(h * aspect, w * (1.0 + max_expand))
    else:
        h = min(w / aspect, h * (1.0 + max_expand))
    return window_km(grid, y_c / height_km * 180.0, x_c / width_km * 360.0, h, w / h,
                     wrap=across)


def whole_window(grid, cells, min_height_km, aspect=(0.9, 1.6), margin=0.08):
    """``world.plates._whole_window`` on the sheet: a window holding every
    one of ``cells``, in their own proportions within ``aspect``."""
    x0, x1, y0, y1, across = _cells_km(grid, np.asarray(cells))
    w, h = (x1 - x0) * (1 + 2 * margin), (y1 - y0) * (1 + 2 * margin)
    shape = float(np.clip(w / max(h, 1e-6), aspect[0], aspect[1]))
    height = max(h, w / shape, float(min_height_km))
    width_km, height_km = _span(grid)
    return window_km(grid, (y0 + y1) / 2.0 / height_km * 180.0,
                     (x0 + x1) / 2.0 / width_km * 360.0, height, shape, wrap=across)


def world_window(grid) -> tuple:
    """The world sheet's window: the whole sheet, as nothing is cut away."""
    return (-90.0, 90.0, -180.0, 180.0)


# ---------------------------------------------------------------------------
# Rivers
# ---------------------------------------------------------------------------

def river_reaches(river, downstream, drainage_km2, discharge_m3s, *,
                  elevation=None, land=None, discharge_min_m3s=None,
                  discharge_peak_m3s=None, cell_km: float = 10.0,
                  wraps=(False, False), cfg=None) -> List[Dict[str, Any]]:
    """The rivers as reaches, the records a globe's hydrology saves for the
    plates (world/hydrology.py ``river_reaches``): each runs from a source
    or a junction to the next junction or its mouth, the cell it flows into
    last so the lines join, with its catchment, its flow, Strahler order,
    junction links and hydraulic morphology (slope, valley width, confinement,
    sinuosity target, bankfull width, braided/meandering/confined class)."""
    river_2d = np.asarray(river, dtype=bool)
    shape = river_2d.shape
    river = river_2d.reshape(-1)
    down = np.asarray(downstream, dtype=np.int64).reshape(-1)
    drainage = np.asarray(drainage_km2, dtype=float).reshape(-1)
    flow = np.asarray(discharge_m3s, dtype=float).reshape(-1)
    flow_min = (flow if discharge_min_m3s is None
                else np.asarray(discharge_min_m3s, dtype=float).reshape(-1))
    flow_peak = (flow if discharge_peak_m3s is None
                 else np.asarray(discharge_peak_m3s, dtype=float).reshape(-1))
    n = river.size
    target = np.where(river & (down >= 0), down, -1)
    feeds = np.zeros(n, dtype=np.int32)
    into_river = (target >= 0) & river[np.clip(target, 0, n - 1)]
    np.add.at(feeds, target[into_river], 1)
    # Strahler order, headwaters first (pointer-jumped depth, deepest first).
    from .flat_hydrology import levels
    depth = levels(np.where(into_river, target, -1))
    order = np.zeros(n, dtype=np.int32)
    top = np.zeros(n, dtype=np.int32)     # the largest order flowing in
    count = np.zeros(n, dtype=np.int32)   # how many inflows carry it
    cells = np.flatnonzero(river)
    for cell in cells[np.argsort(-depth[cells], kind="stable")]:
        own = 1 if top[cell] == 0 else top[cell] + (1 if count[cell] >= 2 else 0)
        order[cell] = own
        nxt = target[cell]
        if nxt >= 0 and river[nxt]:
            if own > top[nxt]:
                top[nxt], count[nxt] = own, 1
            elif own == top[nxt]:
                count[nxt] += 1
    z_flat = None
    valley_w_flat = None
    if elevation is not None and len(shape) == 2:
        from .channel_wander import valley_width_field
        z_2d = np.asarray(elevation, dtype=float)
        land_2d = (np.asarray(land, dtype=bool) if land is not None else z_2d > 0.0)
        z_flat = z_2d.reshape(-1)
        valley_w_flat = (valley_width_field(
            z_2d, land_2d, float(cell_km),
            wraps_x=bool(wraps[0]), wraps_y=bool(wraps[1]),
        ).reshape(-1) * float(cell_km))
    from .river_course import classify_reach_morphology
    sed_scale = float(getattr(cfg, "sediment_supply_scale", 1.0)) if cfg is not None else 1.0
    braid_thr = float(getattr(cfg, "channel_braiding_threshold", 0.62)) if cfg is not None else 0.62
    fp_scale = float(getattr(cfg, "floodplain_development", 1.0)) if cfg is not None else 1.0
    age_myr = float(getattr(cfg, "landscape_erosional_age_myr", 15.0)) if cfg is not None else 15.0
    maturity = float(np.clip(np.log1p(age_myr) / np.log(81.0), 0.0, 1.0))
    cell_m = max(float(cell_km) * 1000.0, 1.0)

    reaches: List[Dict[str, Any]] = []
    start_reach: Dict[int, int] = {}
    starts = cells[(feeds[cells] != 1)]
    for start in starts:
        path = [int(start)]
        cell = int(start)
        while True:
            nxt = int(target[cell])
            if nxt < 0:
                break
            path.append(nxt)
            if not river[nxt] or feeds[nxt] != 1:
                break
            cell = nxt
        if len(path) < 2:
            continue
        # The reach's own last cell: the one it flows out of, not the
        # junction or the sea it joins.
        last = cell
        own_cells = np.asarray(path[:-1], dtype=np.int64)
        mean_q = float(flow[last])
        peak_q = float(np.max(flow_peak[own_cells]))
        min_q = float(np.min(flow_min[own_cells]))
        record: Dict[str, Any] = {
            "id": len(reaches),
            "path": path,
            "drainage_km2": float(drainage[last]),
            "mean_discharge_m3s": mean_q,
            "peak_discharge_m3s": peak_q,
            "minimum_discharge_m3s": min_q,
            "stream_order": int(order[last]),
            "mouth": bool(not river[path[-1]]),
            "upstream_reaches": [],
            "downstream_reach": -1,
        }
        if z_flat is not None:
            p_arr = np.asarray(path, dtype=np.int64)
            drops = np.maximum(z_flat[p_arr[:-1]] - z_flat[p_arr[1:]], 0.0)
            slope = float(np.median(drops / cell_m))
            vw_km = float(np.median(valley_w_flat[own_cells]))
            info = classify_reach_morphology(
                slope, mean_q, peak_q, min_q, vw_km,
                sediment_scale=sed_scale, braid_threshold=braid_thr,
                maturity=maturity, floodplain_scale=fp_scale,
            )
            record["slope"] = round(slope, 8)
            record.update(info)
        start_reach[int(start)] = record["id"]
        reaches.append(record)
    # Wire upstream/downstream reach links so river_course chains whole rivers
    # across confluences (valley-scale swings and tangential tributary joins).
    for reach in reaches:
        end_cell = int(reach["path"][-1])
        down_id = start_reach.get(end_cell)
        if down_id is not None and down_id != reach["id"]:
            reach["downstream_reach"] = int(down_id)
            reaches[down_id]["upstream_reaches"].append(int(reach["id"]))
    return reaches


# ---------------------------------------------------------------------------
# The plan
# ---------------------------------------------------------------------------

def sheet_reaches(fields, grid, cfg):
    """Same saved-precision inputs for the atlas and the slope carver."""
    land = np.asarray(fields["land"], dtype=bool)
    cell_km = float(getattr(grid, "cell_km", 10.0)) if grid is not None else 10.0
    wraps = (bool(getattr(grid, "wraps", False)), bool(getattr(grid, "wraps_y", False))) if grid is not None else (False, False)
    return river_reaches(
        np.asarray(fields["is_river"], dtype=bool) & land, fields["channel_receiver"],
        fields["drainage_km2"], fields["discharge_mean_m3s"],
        elevation=fields.get("elevation"), land=land,
        discharge_min_m3s=fields.get("discharge_min_m3s"),
        discharge_peak_m3s=fields.get("discharge_peak_m3s"),
        cell_km=cell_km, wraps=wraps, cfg=cfg)


def write_source(out_dir: str, fields: Mapping[str, np.ndarray], peoples,
                 *, grid=None, cfg=None) -> str:
    """``atlas_source.json`` for a flat world: its traced reaches and the
    peoples' places, routes and places of power, as a globe's build saves
    them (world/deferred_atlas.py ``write_atlas_source``)."""
    from types import SimpleNamespace
    from .deferred_atlas import write_atlas_source
    hydrology = SimpleNamespace(
        river_reaches=sheet_reaches(fields, grid, cfg),
        deltas=[], lake_nodes=[])
    return write_atlas_source(out_dir, hydrology, peoples.civ, peoples.settle, peoples.fant)


#: What a flat world's atlas plans by default: every plate, the world sheet
#: drawn on the sheet itself, the realms' plates framed whole and outlined.
DEFAULT_SELECTION = {"include_world": True, "include_continents": True,
                     "include_regions": True}


def plan(out_dir: str, previous: Optional[Mapping[str, Any]] = None) -> Dict[str, Any]:
    """The flat world's plates, framed and waiting to be drawn:
    ``{"atlas_render": ..., "atlas_plates": [...]}`` for its summary.

    ``previous`` is the summary the world had before this build. Its drawn
    plates' records are kept (their freshness says whether this build moved
    what they show; world/atlas_freshness.py) and its atlas choices are
    framed again; every plate not on disk waits to be drawn.
    """
    from .deferred_atlas import _fresh_plates, _saved_atlas_inputs
    from .plates import select_plate_formats
    from .plate_memory import deferred_plate
    from . import atlas, atlas_plate_edits
    from .atlas_subjects import slot
    previous = previous or {}
    before = dict(previous.get("atlas_render") or {})
    selection = dict(DEFAULT_SELECTION, **dict(before.get("selection") or {}))
    # A world sheet on a flat world is the sheet; there is no projection to
    # choose and no rectangular twin to add.
    selection.pop("projection", None)
    selection["world_format"] = "projected"
    inputs = _saved_atlas_inputs(out_dir)
    cfg, grid = inputs["cfg"], inputs["grid"]
    try:
        plates, _note = _fresh_plates(inputs, out_dir, selection)
    except ValueError:
        # A saved choice this world can no longer frame (a realm grid gone):
        # the default plan instead.
        plates, _note = _fresh_plates(inputs, out_dir, DEFAULT_SELECTION)
    plates = select_plate_formats(plates, selection)
    edits = atlas_plate_edits.load(out_dir)
    if not atlas_plate_edits.is_empty(edits):
        plates = atlas_plate_edits.plan(plates, edits, cfg, dict(
            grid=grid, cfg=cfg, land=inputs["land"], settle=inputs["settlement"],
            civ=inputs["civilization"], names=inputs["names"], world_dir=out_dir))
        plates = [atlas_plate_edits.dress(plate, edits) for plate in plates]
    drawn = [dict(row) for row in previous.get("atlas_plates") or []
             if isinstance(row, Mapping) and row.get("path")
             and os.path.isfile(os.path.join(out_dir, str(row["path"])))]
    on_disk = {slot(row) for row in drawn}
    waiting = [deferred_plate(plate) for plate in plates if slot(plate) not in on_disk]
    # What the plates will cost, from their sizes alone: the build's own
    # record never reads the machine, so a world is the same world twice.
    import dataclasses
    memory = atlas.atlas_memory_report(
        grid, dataclasses.replace(cfg, atlas_memory_guard=False), plates)
    render = {
        "quality": str(before.get("quality") or "publication"),
        "requested": bool(drawn),
        "available_later": bool(waiting),
        "selection": dict(selection, label_output=selection.get("label_output") or "mixed"),
        "requested_count": len(on_disk) + len(waiting),
        "completed_count": len(on_disk),
        "output_count": len(drawn),
        "deferred": waiting,
        "complete": not waiting,
        "memory": memory,
        "label_profile": str(getattr(cfg, "atlas_label_profile", "balanced")),
        "lake_display_profile": str(getattr(cfg, "lake_display_profile", "balanced")),
        "sheet": True,
    }
    return {"atlas_render": render, "atlas_plates": drawn}
