"""Route seasonal water on mapped channels and fixed, surveyed lake shorelines."""

from collections import deque
from types import SimpleNamespace

import numpy as np

from .depression_hierarchy import native_drainage
from .hydrography import LakeNode
from .lake_forcing import prepare_hydrology_storage_cycle
from .surface_flow import forest_accumulate, forest_layers
from .surface_topology import neighbours, step_lengths_m


def receivers(grid, elevations, land, mapped, channels, lake_ids, native=None):
    """Dry slopes feed the channel forest; lake interiors drain to mapped reaches."""
    shape = land.shape
    adjacent = neighbours(grid)
    if native is None:
        native = native_drainage(grid, elevations, land, adjacent=adjacent).receiver
    dry = native.ravel().copy()
    line = channels.ravel()
    lakes = lake_ids.ravel()
    surveyed = mapped.ravel()
    dry[line] = surveyed[line]
    dry[~land.ravel()] = -1
    # A surveyed mouth in the last land cell discharges into adjacent sea.
    ends = np.flatnonzero(line & land.ravel() & (dry < 0))
    if ends.size:
        coast = ~land.ravel()[adjacent[:, ends]]
        chosen = ends[coast.any(axis=0)]
        dry[chosen] = adjacent[coast[:, coast.any(axis=0)].argmax(axis=0), chosen]
    # Each wet lake component drains across its flat surface to its mapped
    # channel. Without an observed outlet, keep water inside the lake.
    wet = (lakes > 0) & land.ravel()
    dry[wet & ~line] = -1
    seen = line.copy()

    def flood(queue):
        while queue:
            cell = queue.popleft()
            for other in adjacent[:, cell]:
                if not seen[other] and wet[other] and lakes[other] == lakes[cell]:
                    dry[other] = cell
                    seen[other] = True
                    queue.append(other)

    flood(deque(np.flatnonzero(line & wet)))
    for cell in np.flatnonzero(wet & ~seen):
        if not seen[cell]:
            seen[cell] = True
            flood(deque([cell]))
    return dry


def settle(water):
    """Prescribe geography, then accumulate actual model runoff on its graph.

    Rain and melt on lake surfaces replace land runoff. Open-water evaporation
    and seepage use the common seasonal model. Deficits and closed-lake
    surpluses are a storage residual under the prescribed shoreline.
    """
    from .settled_water import REGIME_IDS, _bearing

    g, obs, cfg = water.g, water.observations, water.cfg
    shape = water.land.shape
    land = water.land.ravel()
    area = np.broadcast_to(g.cell_area_km2, shape).ravel()
    ids = np.where(water.land, obs.lakes, 0).ravel()
    wet = ids != 0
    surface = water.elev.copy()
    levels = np.zeros(int(ids.max()) + 1)
    for i in np.unique(ids[wet]):
        levels[i] = obs.levels[str(i)]
    surface.ravel()[wet] = levels[ids[wet]]
    native = native_drainage(g, surface, water.land).receiver
    down = receivers(g, water.elev, water.land, obs.downstream, obs.channels, ids.reshape(shape), native)
    arms = getattr(obs, "branches", None)
    if arms is None:
        arms = np.array([], np.intp), np.array([], np.intp), np.array([], float)
    # Shoreline conditioning can flood a former land fork. Once runoff
    # reaches that marine receiver it has left the terrestrial network.
    split, arm, share = arms
    valid = (down[split] >= 0) & (down[split] != arm)
    split, arm, share = arms = (split[valid], arm[valid], share[valid])
    layers = forest_layers(down, arms)
    second = np.full(down.size, -1, np.int32)
    fraction = np.zeros(down.size)
    second[split], fraction[split] = arm, share
    water.delta_routing = {
        "arms": [
            {"delta": i, "trunk": False, "cells": [int(s), int(t)], "share": float(q)}
            for i, (s, t, q) in enumerate(zip(*arms))
        ]
    }
    order = np.concatenate(layers)
    season = prepare_hydrology_storage_cycle(
        SimpleNamespace(elevation=water.elev, land=water.land, areas=area * 1e6), water
    )
    sources = np.stack(
        [np.where(wet, s["rain_m"].ravel() * area * 1e6, s["runoff_m3"].ravel()) for s in season.steps]
    )
    losses = np.stack(
        [(s["evaporation_m"] + s["seepage_m"]).ravel()[wet] * area[wet] * 1e6 for s in season.steps]
    )
    discharge = sources.copy()
    discharge[:, wet] -= losses
    # Accumulate before estimating each lake's inflow and outflow. Negative
    # local balances draw on storage, never on a negative outgoing discharge.
    for band in layers:
        discharge[:, band] = np.maximum(0.0, discharge[:, band])
        take = band[down[band] >= 0]
        fork = take[second[take] >= 0]
        np.add.at(discharge, (slice(None), down[take]), discharge[:, take] * (1 - fraction[take]))
        np.add.at(discharge, (slice(None), second[fork]), discharge[:, fork] * fraction[fork])
    drainage = forest_accumulate(down, np.where(land, area, 0.0), layers=layers).ravel()
    has = down >= 0
    target = np.maximum(down, 0)
    cells = np.flatnonzero(has)
    adj = neighbours(g)
    direction = np.zeros(down.size, np.int8)
    match = adj[:, cells] == down[cells]
    if not match.any(axis=0).all():
        raise ValueError("Non-local observed receiver")
    direction[cells] = match.argmax(axis=0)
    distance = np.zeros(down.size)
    distance[cells] = step_lengths_m(g, adj)[direction[cells], cells] / 1000
    angle = np.zeros(down.size)
    angle[cells] = _bearing(g, cells, down[cells])
    water.flow_dir = direction.reshape(shape)
    water.channel_step_km = distance.reshape(shape)
    water.flow_angle_rad = angle.reshape(shape)
    water.channel_order = order
    water.channel_downstream = down
    water.channel_inclusion_routed = obs.channels & water.land & ~wet.reshape(shape)
    # The terrain flow field stops at standing water. A wet lake surface
    # carries the channel onward independently of which way its bed slopes.
    water.flow_receiver_a = np.where(wet.reshape(shape), -1, native.reshape(shape))
    water.flow_receiver_b = np.full(shape, -1, np.int32)
    water.flow_fraction_a = (water.flow_receiver_a >= 0).astype(float)
    water.flow_fraction_b = np.zeros(shape)
    water.is_sink = (~has).reshape(shape)
    water.routing_land = water.land
    water.drainage_km2 = drainage.reshape(shape)
    weights = water.discharge_season_weights
    year = cfg.year_length_days * cfg.day_length_hours * 3600.0
    water.discharge_seasonal_m3yr = discharge.reshape(-1, *shape)
    water.discharge_m3yr = water.discharge_seasonal_m3yr.sum(axis=0)
    water.discharge_mean_m3s = water.discharge_m3yr / year
    rates = water.discharge_seasonal_m3yr / (weights[:, None, None] * year)
    water.discharge_min_m3s, water.discharge_peak_m3s = rates.min(axis=0), rates.max(axis=0)
    water.permanence_index = water.discharge_min_m3s / np.maximum(water.discharge_mean_m3s, 1e-9)
    water.observed_lake_fraction = (
        obs.coverage if obs.coverage is not None else wet.reshape(shape).astype(float)
    )
    water.observed_lake_subcells = getattr(obs,"lake_bits",None)
    water.observed_named_rivers = obs.river_ids
    water.observed_shore_id = obs.shore_ids if obs.shore_ids is not None else obs.lakes
    water.lake = wet.reshape(shape)
    water.water = water.lake
    water.salt_pan = np.zeros(shape, bool)
    water.lake_id = np.full(shape, -1, np.int32)
    water.lake_regime_id = np.zeros(shape, np.int8)
    water.lake_outlet = np.zeros(shape, bool)
    water.lake_depth = np.zeros(shape)
    water.routing_elevation = water.elev.copy()
    water.shoreline_wet_fraction = np.zeros(shape)
    water.terminal_hollows = []
    water.lake_nodes = []
    passed = np.flatnonzero(has & (ids != ids[target]))
    max_id = int(ids.max())

    def totals(group, samples):
        return np.stack([np.bincount(group, weights=row, minlength=max_id + 1) for row in samples])

    carried = discharge[:, passed] * (1 - fraction[passed])
    incoming = totals(ids[target[passed]], carried)
    outgoing = totals(ids[passed], carried)
    cross = ids[split] != ids[arm]
    carried = discharge[:, split[cross]] * share[cross]
    incoming += totals(ids[arm[cross]], carried)
    outgoing += totals(ids[split[cross]], carried)
    rain = totals(ids[wet], sources[:, wet])
    evaporation = totals(
        ids[wet], [s["evaporation_m"].ravel()[wet] * area[wet] * 1e6 for s in season.steps]
    )
    seep = totals(ids[wet], [s["seepage_m"].ravel()[wet] * area[wet] * 1e6 for s in season.steps])
    wet_cells = np.flatnonzero(wet)
    by_lake = wet_cells[np.argsort(ids[wet_cells], kind="stable")]
    for group in np.split(by_lake, np.flatnonzero(np.diff(ids[by_lake])) + 1):
        if not len(group):
            continue
        i = ids[group[0]]
        level = obs.levels[str(i)]
        pit = int(group[water.elev.ravel()[group].argmin()])
        depth = np.maximum(0.0, level - water.elev.ravel()[group])
        exits = group[has[group] & (ids[target[group]] != i)]
        spill = int(exits[drainage[exits].argmax()]) if exits.size else -1
        outlet = int(down[spill]) if spill >= 0 else -1
        regime = "open" if outlet >= 0 else "closed_fresh"
        if outlet >= 0:
            water.lake_outlet.flat[outlet] = True
        volume = float(np.dot(area[group], depth) * 1e6)
        inc, out, direct, evap, leak = (
            float(x[:, i].sum()) for x in (incoming, outgoing, rain, evaporation, seep)
        )
        drainage[group] = drainage[group].max() if has[group].any() else drainage[group].sum()
        water.lake_id.ravel()[group] = pit
        water.lake_regime_id.ravel()[group] = REGIME_IDS[regime]
        water.lake_depth.ravel()[group] = depth
        water.routing_elevation.ravel()[group] = level
        water.lake_nodes.append(
            LakeNode(
                id=pit,
                basin_id=int(water.depression_id.flat[pit]) if hasattr(water, "depression_id") else -1,
                cells=np.column_stack(np.unravel_index(group, shape)),
                regime=regime,
                hydrologically_open=outlet >= 0,
                level_m=level,
                area_km2=float(area[group].sum()),
                volume_km3=volume / 1e9,
                maximum_depth_m=float(depth.max()),
                pit=pit,
                spill_cell=spill,
                outlet_cell=outlet,
                inflow_m3yr=inc,
                precipitation_m3yr=direct,
                evaporation_m3yr=evap,
                seepage_m3yr=leak,
                outflow_m3yr=out,
                seasonal_outflow_m3yr=tuple(outgoing[:, i]),
                storage_change_m3yr=inc + direct - evap - leak - out,
                residence_time_years=volume / max(out, inc, 1.0),
                routing={
                    "level_basis": "HydroLAKES",
                    "source_index": int(i),
                    "surface_liquid_schema": 1,
                    "direct_liquid_seasonal_m3": rain[:, i].tolist(),
                },
            )
        )
    water.lake_routing = {
        "model_version": 3,
        "distributary_splits": [dict(cell=int(s), arm=int(t), share=float(q)) for s, t, q in zip(*arms)],
        "method": "Observed lake footprints and levels; seasonal runoff on surveyed channels.",
        "surface_liquid": {
            "schema_version": 1,
            "snow_model_version": int(water.snow_model_version),
            "annual_field": "surface_liquid_annual_mm",
            "seasonal_fields": [f"surface_liquid_{s}_mm" for s in water.discharge_season_names],
        },
        "season_weights": weights.tolist(),
        "seconds_per_year": year,
        "solved_basins": len(water.lake_nodes),
        "limits": "Discharge, evaporation and storage residuals are modelled. Surveyed levels prescribe lake extent.",
    }
