"""Regional conservation, boundary and parent-water agreement measurements."""

from __future__ import annotations

from typing import Any, Dict, Mapping

import numpy as np

from . import downscale as ds
from world.regional_refinement_geometry import _neighbourhood, _take
from world.regional_refinement_hydrology import _channel_receivers, _local, crosses_pole


# ---------------------------------------------------------------------------
# Measurements
# ---------------------------------------------------------------------------

def _round(value, digits=3):
    if value is None or not np.isfinite(value):
        return None
    return round(float(value), digits)


def _channel_length_km(rivers, receiver, dy_km, dx_km, width):
    rows, cols = np.nonzero(rivers)
    target = receiver[rows, cols]
    valid = target >= 0
    t_rows, t_cols = np.divmod(np.where(valid, target, 0), width)
    dx = np.asarray(dx_km)[rows] if np.ndim(dx_km) else np.full(rows.shape, float(dx_km))
    step = np.hypot((t_rows - rows) * dy_km, (t_cols - cols) * dx)
    # A channel that ends at the window edge still ran half a cell.
    return float(np.where(valid, step, 0.5 * dy_km).sum())


def _spacing_km(rivers, land, dx_km):
    """Mean east-west gap between channels crossed on a land transect."""
    gaps = []
    for row in range(rivers.shape[0]):
        cols = np.flatnonzero(rivers[row])
        if cols.size < 2:
            continue
        step = float(dx_km[row]) if np.ndim(dx_km) else float(dx_km)
        for a, b in zip(cols[:-1], cols[1:]):
            if b - a > 1 and land[row, a:b].all():
                gaps.append((b - a) * step)
    return (float(np.mean(gaps)) if gaps else None), len(gaps)


def measure(result: Mapping[str, Any], fields: Mapping[str, np.ndarray]) -> Dict[str, Any]:
    """What the refinement added, and how well it agrees with its parent."""
    window = result["window"]
    factor = result["factor"]
    height, width = fields["elevation"].shape
    r0, r1, c0, c1 = window["inner"]
    fine = (slice(r0 * factor, r1 * factor), slice(c0 * factor, c1 * factor))
    dy_km = result["dy_km"]
    dx_fine = result["dx_km"][fine[0]]
    dx_coarse = dx_fine[::factor] * factor
    fine_w = result["elevation"].shape[1]

    coarse_z = _take(fields, "elevation", window)[r0:r1, c0:c1]
    coarse_land = (_take(fields, "land", window, bool) if "land" in fields
                   else _take(fields, "elevation", window) > 0.0)
    coarse_land_all = coarse_land
    coarse_land = coarse_land[r0:r1, c0:c1]
    coarse_rivers = _take(fields, "is_river", window, bool)
    coarse_drainage = _take(fields, "drainage_km2", window)
    receiver_global = _channel_receivers(fields)[np.ix_(window["rows"], window["cols"])]

    z = result["elevation"][fine]
    land = result["land"][fine]
    rivers = result["is_river"][fine]
    drainage = result["drainage_km2"][fine]

    out: Dict[str, Any] = {"factor": factor,
                           "parent_cell_km": _round(dy_km * factor, 2),
                           "fine_cell_km": _round(dy_km, 3)}
    fine_area = float((np.broadcast_to(dx_fine[:, None], land.shape) * dy_km)[land].sum())
    coarse_area = float((np.broadcast_to(dx_coarse[:, None], coarse_land.shape)
                         * dy_km * factor)[coarse_land].sum())

    # Detail gained: channel length per area and the spacing between them.
    parent = {}
    if coarse_rivers is not None:
        inner_rivers = coarse_rivers[r0:r1, c0:c1]
        local_receiver = np.full(coarse_rivers.shape, -1, dtype=np.int64)
        rows_w = window["row1"] - window["row0"]
        cols_w = window["col1"] - window["col0"]
        for (row, col) in zip(*np.nonzero(coarse_rivers)):
            target = int(receiver_global[row, col])
            # A link over a pole leaves at the pole edge, not across the map.
            if target < 0 or ("source_origin" not in window and crosses_pole(
                    int(window["rows"][row]) * width + int(window["cols"][col]), target, width, height)):
                continue
            t_row, t_col, inside = _local(target, window, width)
            t_row, t_col = int(round(t_row)), int(round(t_col))
            local_receiver[row, col] = (t_row * cols_w + t_col) if inside else -1
        inner_receiver = np.full(inner_rivers.shape, -1, dtype=np.int64)
        for (row, col) in zip(*np.nonzero(inner_rivers)):
            target = local_receiver[row + r0, col + c0]
            if target < 0:
                inner_receiver[row, col] = -1
                continue
            t_row, t_col = divmod(int(target), cols_w)
            t_row -= r0
            t_col -= c0
            inner_receiver[row, col] = (t_row * (c1 - c0) + t_col
                                        if 0 <= t_row < r1 - r0 and 0 <= t_col < c1 - c0 else -1)
        parent_length = _channel_length_km(inner_rivers, inner_receiver, dy_km * factor,
                                           dx_coarse, c1 - c0)
        parent_spacing, parent_gaps = _spacing_km(inner_rivers, coarse_land, dx_coarse)
        parent = {
            "drainage_density_km_per_km2": _round(parent_length / coarse_area, 5) if coarse_area else None,
            "channel_spacing_km": _round(parent_spacing, 1), "spacing_samples": parent_gaps,
            "river_cells": int(inner_rivers.sum()),
        }
    # The fine receivers index the whole patch; re-index them to the crop.
    crop_receiver = np.full(rivers.shape, -1, dtype=np.int64)
    full_receiver = result["receiver"][fine]
    valid = full_receiver >= 0
    t_rows, t_cols = np.divmod(np.where(valid, full_receiver, 0), fine_w)
    t_rows -= r0 * factor
    t_cols -= c0 * factor
    inside = valid & (t_rows >= 0) & (t_rows < rivers.shape[0]) & (t_cols >= 0) & (t_cols < rivers.shape[1])
    crop_receiver[inside] = (t_rows * rivers.shape[1] + t_cols)[inside]
    fine_length = _channel_length_km(rivers, crop_receiver, dy_km, dx_fine, rivers.shape[1])
    fine_spacing, fine_gaps = _spacing_km(rivers, land, dx_fine)
    refined = {
        "drainage_density_km_per_km2": _round(fine_length / fine_area, 5) if fine_area else None,
        "channel_spacing_km": _round(fine_spacing, 1), "spacing_samples": fine_gaps,
        "river_cells": int(rivers.sum()),
    }
    # Relief: the mean slope, and how much height varies inside a parent cell.
    gy, gx = np.gradient(z)
    fine_slope = np.hypot(gy / dy_km, gx / dx_fine[:, None])
    cy, cx = np.gradient(coarse_z) if min(coarse_z.shape) > 1 else (np.zeros_like(coarse_z),) * 2
    coarse_slope = np.hypot(cy / (dy_km * factor), cx / dx_coarse[:, None])
    sub_cell = z.reshape(r1 - r0, factor, c1 - c0, factor).std(axis=(1, 3))
    refined["mean_slope_m_per_km"] = _round(fine_slope[land].mean(), 2) if land.any() else None
    parent["mean_slope_m_per_km"] = _round(coarse_slope[coarse_land].mean(), 2) if coarse_land.any() else None
    refined["sub_cell_relief_m"] = _round(sub_cell[coarse_land].mean(), 1) if coarse_land.any() else None
    out["parent"] = parent
    out["refined"] = refined
    if parent.get("drainage_density_km_per_km2") and refined.get("drainage_density_km_per_km2"):
        out["drainage_density_gain"] = _round(refined["drainage_density_km_per_km2"]
                                              / parent["drainage_density_km_per_km2"], 2)

    # Rivers: do the parent's rivers run in the refinement, carrying as much?
    if coarse_rivers is not None and coarse_drainage is not None:
        inner_rivers = coarse_rivers[r0:r1, c0:c1]
        inner_drainage = coarse_drainage[r0:r1, c0:c1]
        # A river is kept when a refined channel runs in its parent cell or
        # along its edge; its catchment is the most any fine cell of the
        # parent cell gathers, which is where the river leaves the cell.
        # A river whose lower course the coast forms drowned runs on as the
        # estuary or the drowned valley (world/regional_coasts.py).
        running = result["is_river"]
        if result.get("coast_kind") is not None:
            from .regional_coasts import drawn_water
            running = running | drawn_water(np.asarray(result["coast_kind"]))
        grown = _neighbourhood(running, np.max)[fine]
        present_blocks = grown.reshape(r1 - r0, factor, c1 - c0, factor).any(axis=(1, 3))
        block_best = drainage.reshape(r1 - r0, factor, c1 - c0, factor).max(axis=(1, 3))
        present = present_blocks[inner_rivers]
        ratio = block_best[inner_rivers] / np.maximum(inner_drainage[inner_rivers], 1e-6)
        out["rivers"] = {
            "parent_river_cells": int(inner_rivers.sum()),
            "catchment_matched_share": _round(catchment_matched_share(
                result["is_river"], result["drainage_km2"], inner_rivers, inner_drainage,
                factor, (r0, c0)), 3),
            "reproduced_share": _round(present.mean(), 3) if present.size else None,
            "catchment_ratio_median": _round(np.median(ratio[present]), 3) if present.any() else None,
            "catchment_within_factor_1_5_share": _round(np.mean((ratio[present] > 1 / 1.5)
                                                                 & (ratio[present] < 1.5)), 3)
            if present.any() else None,
        }
        out["rivers"].update(_edge_agreement(result, fields, window, receiver_global,
                                             coarse_rivers, coarse_drainage))

    # Coast: does the refined land stand where the parent's does?
    block_land = land.reshape(r1 - r0, factor, c1 - c0, factor).mean(axis=(1, 3))
    agree = (block_land >= 0.5) == coarse_land
    out["coast"] = {"parent_cells_agreeing_share": _round(agree.mean(), 4)}
    if result.get("coast_forms"):
        out["coast"]["forms"] = dict(result["coast_forms"])
    if result.get("coast_settled"):
        out["coast"]["settled"] = dict(result["coast_settled"])
    distance = _coast_distance_km(result, coarse_land_all, window, fine, dy_km)
    if distance is not None:
        out["coast"].update(distance)

    # Conservation: each parent cell's mean, back from the fine cells (the
    # world's, moved by whatever the author sculpted into that cell).
    blocks = lambda values: values.reshape(r1 - r0, factor, c1 - c0, factor).mean(axis=(1, 3))
    target = result.get("elevation_target")
    error = np.abs(blocks(z) - (coarse_z if target is None else np.asarray(target)[r0:r1, c0:c1]))
    conservation = {"elevation_max_error_m": _round(error.max(), 3),
                    "elevation_median_error_m": _round(np.median(error), 4)}
    temperature = result.get("temperature_c")
    coarse_temp = _take(fields, "temp_annual", window)
    if coarse_temp is not None and target is not None:
        sea = float(result.get("sea_level", 0.0))
        coarse_temp = coarse_temp - float(result.get("lapse_c_per_km", 6.2)) * (
            np.maximum(target, sea) - np.maximum(_take(fields, "elevation", window), sea)) / 1000.0
    if temperature is not None and coarse_temp is not None:
        conservation["temperature_max_error_c"] = _round(
            np.abs(blocks(temperature[fine]) - coarse_temp[r0:r1, c0:c1]).max(), 4)
        lapse_spread = temperature[fine].reshape(r1 - r0, factor, c1 - c0, factor)
        out["climate"] = {"sub_cell_temperature_range_c": _round(
            (lapse_spread.max(axis=(1, 3)) - lapse_spread.min(axis=(1, 3)))[coarse_land].mean(), 2)
            if coarse_land.any() else None}
    rain = result.get("precip_mm")
    coarse_rain = _take(fields, "precip_annual", window)
    if rain is not None and coarse_rain is not None:
        target = coarse_rain[r0:r1, c0:c1]
        conservation["rainfall_max_error_share"] = _round(
            np.max(np.abs(blocks(rain[fine]) - target) / np.maximum(target, 1.0)), 5)
        spread = rain[fine].reshape(r1 - r0, factor, c1 - c0, factor)
        out.setdefault("climate", {})["sub_cell_rain_ratio"] = _round(
            np.median((spread.max(axis=(1, 3)) / np.maximum(spread.min(axis=(1, 3)), 1.0))[coarse_land]), 2) \
            if coarse_land.any() else None
    out["conservation"] = conservation

    # Biomes: finer boundaries, the same biomes.
    coarse_biome = _take(fields, "biome_id", window, np.int64)
    if coarse_biome is not None:
        fine_biome = result["biome_id"][fine]
        home = ds._expand(coarse_biome[r0:r1, c0:c1], factor)
        out["biomes"] = {
            "same_as_parent_cell_share": _round(np.mean(fine_biome[land] == home[land]), 4)
            if land.any() else None,
            "parent_boundary_km_per_1000km2": _round(
                _boundary_km(coarse_biome[r0:r1, c0:c1], coarse_land, dy_km * factor, dx_coarse)
                / max(coarse_area, 1e-6) * 1000.0, 3),
            "refined_boundary_km_per_1000km2": _round(
                _boundary_km(fine_biome, land, dy_km, dx_fine) / max(fine_area, 1e-6) * 1000.0, 3),
        }
    out["water"] = _water_agreement(result, fields, window, factor, fine)
    from . import regional_refinement_places as places
    coarse_realm = _take(fields, "realm", window, np.int64)
    if coarse_realm is not None and result.get("realm") is not None:
        out["realms"] = places.realm_agreement(result["realm"], coarse_realm, factor, fine,
                                               result["elevation"], result["land"],
                                               result["is_river"], dy_km)
    roads = result.get("roads") or []
    if roads:
        ends = [end for road in roads for end in (road["from"], road["to"])]
        out["roads"] = {
            "pieces": len(roads),
            "rim_ends": sum(1 for end in ends if end == "rim"),
            "town_ends": sum(1 for end in ends if end not in ("rim", "line")),
            "world_line_kept": sum(1 for road in roads if road.get("world_line_kept")),
            "cost_ratio_median": _round(np.median([road["cost_ratio"] for road in roads]), 3),
            "length_ratio_median": _round(np.median([
                road["length_km"] / max(road["world_length_km"], 1e-6) for road in roads]), 3),
            "max_offset_km": _round(max(road["max_offset_km"] for road in roads), 1),
        }
    if result.get("edit_count"):
        out["sculpted"] = {"strokes": int(result["edit_count"]),
                           "cells_changed": int(np.sum(np.abs(blocks(z) - coarse_z) > 1.0))}
    # Towns inside the child map (the margin's are placed too, so roads
    # reach them, but are not the child map's to report).
    def inside(row):
        y, x = places._to_fine(window, row["from_lon"], row["from_lat"])
        return r0 * factor <= y < r1 * factor and c0 * factor <= x < c1 * factor

    placed = {key: row for key, row in (result.get("settlements") or {}).items() if inside(row)}
    if placed:
        moved = [row["moved_km"] for row in placed.values()]
        out["settlements"] = {
            "count": len(placed),
            "by_river_share": _round(np.mean([row["by_river"] for row in placed.values()]), 3),
            "mean_moved_km": _round(np.mean(moved), 1),
            "max_moved_km": _round(np.max(moved), 1),
        }
    return out


def _water_agreement(result, fields, window, factor, fine):
    """Lakes, salt pans and dry washes against the parent's, inside the map.

    A dry wash is a parent land cell with a river-sized catchment that the
    world draws no river in because too little water reaches it (neither
    its mean nor its flood peak makes the world's minimum): it should not
    become a river-sized channel in the refinement.
    """
    r0, r1, c0, c1 = window["inner"]

    def parent(name, dtype=float):
        value = _take(fields, name, window, dtype)
        return None if value is None else value[r0:r1, c0:c1]

    out: Dict[str, Any] = {}
    lake = parent("lake", bool)
    if lake is not None and lake.any():
        out["lake_area_ratio"] = _round(result["lake"][fine].sum() / (lake.sum() * factor ** 2), 3)
    pans = parent("salt_pan", bool)
    fine_pan = result.get("salt_pan")
    if pans is not None and pans.any() and fine_pan is not None:
        out["salt_pan_area_ratio"] = _round(fine_pan[fine].sum() / (pans.sum() * factor ** 2), 3)
    land = parent("land", bool)
    rivers = parent("is_river", bool)
    drainage = parent("drainage_km2")
    mean = parent("discharge_mean_m3s")
    peak = parent("discharge_peak_m3s")
    thresholds = result.get("parent_thresholds") or {}
    if all(value is not None for value in (land, rivers, drainage, mean, peak)) and thresholds:
        dry = (land & ~rivers & (drainage >= thresholds["area_km2"])
               & (mean < thresholds["mean_m3s"]) & (peak < thresholds["peak_m3s"]))
        if lake is not None:
            dry &= ~lake
        carried = np.where(result["is_river"][fine], result["drainage_km2"][fine], 0.0)
        carried = carried.reshape(r1 - r0, factor, c1 - c0, factor).max(axis=(1, 3))
        out["dry_wash_cells"] = int(dry.sum())
        out["dry_washes_drawn_share"] = _round(np.mean(carried[dry] >= 0.5 * drainage[dry]), 3) \
            if dry.any() else None
    return out


def catchment_matched_share(fine_rivers, fine_drainage, parent_rivers, parent_drainage,
                            factor: int, offset=(0, 0), tolerance: float = 1.5):
    """Share of parent river cells with a refined channel of the same size near.

    A refined channel carrying between 1/1.5 and 1.5 times the parent
    cell's catchment must run within one parent cell of it. Within one
    cell, because the refined river may run anywhere in its corridor and
    join its tributaries a cell earlier or later than the parent did.
    """
    carried = np.where(fine_rivers, fine_drainage, 0.0)
    row0, col0 = offset
    hits = []
    for row, col in zip(*np.nonzero(parent_rivers)):
        top = (row + row0 - 1) * factor
        left = (col + col0 - 1) * factor
        near = carried[max(0, top):top + 3 * factor, max(0, left):left + 3 * factor]
        values = near[near > 0] / max(float(parent_drainage[row, col]), 1e-6)
        hits.append(bool(((values > 1 / tolerance) & (values < tolerance)).any()))
    return float(np.mean(hits)) if hits else None


def _boundary_km(classes, land, dy_km, dx_km):
    """Length of boundary between different land classes, in km."""
    dx = np.asarray(dx_km).reshape(-1, 1) if np.ndim(dx_km) else float(dx_km)
    east = (classes[:, 1:] != classes[:, :-1]) & land[:, 1:] & land[:, :-1]
    south = (classes[1:, :] != classes[:-1, :]) & land[1:, :] & land[:-1, :]
    # An east-west neighbour pair shares a north-south edge, and vice versa.
    return float(east.sum() * dy_km + (south * np.broadcast_to(dx, classes.shape)[1:, :]).sum())


def _coast_distance_km(result, coarse_land_all, window, fine, dy_km):
    """How far the refined coast lies from the parent's, in km."""
    try:
        import cv2
    except ImportError:  # pragma: no cover - cv2 ships with the app
        return None
    factor = result["factor"]
    parent_land = ds._expand(coarse_land_all, factor).astype(bool)
    land = result["land"]
    parent_coast = parent_land & ~_neighbourhood(parent_land, np.min) | (
        ~parent_land & _neighbourhood(parent_land, np.max))
    coast = land & ~_neighbourhood(land, np.min)
    # The shores of the fjords, drowned valleys, barriers and spits the child
    # drew below the parent's cell size (world/regional_coasts.py) run inland
    # or offshore by design: the offset is the open coast's, and they are
    # counted on their own.
    formed = result.get("coast_kind")
    formed_shore = None
    if formed is not None:
        from .regional_coasts import drawn_land, drawn_water
        formed = np.asarray(formed)
        beside = coast & _neighbourhood(drawn_water(formed) | drawn_land(formed), np.max)
        formed_shore = beside[fine]
        coast = coast & ~beside
    coast = coast[fine]
    if not coast.any() or not parent_coast.any():
        return None
    # Distance in fine cells to the nearest cell on either side of the
    # parent's coastline, so a refined coast exactly on it reads zero.
    source = np.where(parent_coast, 0, 255).astype(np.uint8)
    distance = cv2.distanceTransform(source, cv2.DIST_L2, 5)[fine]
    values = distance[coast] * dy_km
    return {"mean_offset_km": _round(values.mean(), 2),
            "p95_offset_km": _round(np.percentile(values, 95), 2),
            "max_offset_km": _round(values.max(), 2),
            "parent_cell_km": _round(dy_km * factor, 2),
            **({} if formed_shore is None else
               {"formed_shore_share": _round(formed_shore.sum()
                                             / max(int(formed_shore.sum() + coast.sum()), 1), 3)})}


def _edge_agreement(result, fields, window, receiver_global, coarse_rivers, coarse_drainage):
    """Where a parent river crosses the child map's edge, is a refined one?

    For every parent river link that crosses the edge of the measured area,
    the distance from the point where it crosses to the nearest refined
    channel carrying between half and twice its catchment. Distance to a
    channel rather than to a refined crossing, because a parent river that
    runs along the edge crosses it back and forth cell by cell, and its
    refined course crosses it somewhere else in the same stretch.
    """
    factor = result["factor"]
    width = fields["elevation"].shape[1]
    r0, r1, c0, c1 = window["inner"]
    dy_km = result["dy_km"]
    dx_km = result["dx_km"]
    cell_km = dy_km * factor

    def inside_inner(row, col):
        return r0 <= row < r1 and c0 <= col < c1

    fine_rivers = result["is_river"]
    rows, cols = np.nonzero(fine_rivers)
    fine_drainage = result["drainage_km2"][rows, cols]
    offsets = []
    for row, col in zip(*np.nonzero(coarse_rivers)):
        target = int(receiver_global[row, col])
        if target < 0:
            continue
        t_row, t_col, inside = _local(target, window, width)
        if not inside or inside_inner(row, col) == inside_inner(int(t_row), int(t_col)):
            continue
        at_row = ((row + 0.5) + (t_row + 0.5)) / 2 * factor
        at_col = ((col + 0.5) + (t_col + 0.5)) / 2 * factor
        parent_drainage = float(coarse_drainage[row, col])
        match = (fine_drainage >= 0.5 * parent_drainage) & (fine_drainage <= 2.0 * parent_drainage)
        if not match.any():
            offsets.append(None)
            continue
        step = float(dx_km[int(np.clip(at_row, 0, len(dx_km) - 1))])
        distance = np.hypot((rows[match] + 0.5 - at_row) * dy_km,
                            (cols[match] + 0.5 - at_col) * step)
        offsets.append(float(distance.min()))
    found = [value for value in offsets if value is not None]
    return {
        "edge_crossings": len(offsets),
        "edge_crossings_matched": sum(1 for value in found if value <= 2.0 * cell_km),
        "edge_offset_median_km": _round(np.median(found), 1) if found else None,
        "edge_within_one_parent_cell_share": _round(
            sum(1 for value in found if value <= cell_km) / len(offsets), 3) if offsets else None,
        "edge_offsets_km": [None if value is None else round(value, 1) for value in offsets[:60]],
    }
