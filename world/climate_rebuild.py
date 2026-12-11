"""A rebuild that keeps the terrain and solves the climate on it again.

A tester asked for a way to "add rainfall onto the entire globe" after a world
was built. The planet's water budget (``global_mean_precip_mm``) and its
greenhouse warming (``atmospheric_greenhouse_c``) are settings the climate
model already reads: the first sets how much water the planet evaporates and
rains out each year, and with it every season's evaporation, recycling over
land and the rain on the ground; the second is added to every temperature
before the air, its saturation and its moisture transport are solved. Changing
either on a saved world used to run the whole rebuild from tectonics, and the
erosion and the ice then wore the ground again under the new climate, so the
author's mountains, coasts and valleys moved a little everywhere.

Neither setting is read before the first climate solve
(tests/test_climate_rebuild.py records every setting read up to it), so the
terrain the last rebuild finished is the terrain a climate change stands on.
:func:`rebuild_ground` reads it back from the saved ground
(world/stage_checkpoint.py, :func:`resume_climate_ground`) and runs the
rebuild's second half from the climate onward:

1. **Climate.** Solved twice on the finished ground, as a full rebuild solves
   its final climate: once from still air, then again from where that left
   the air with the first solve's soil returning its water to it
   (world/soil_water.py). The author's placed climates and described sand
   are laid on each, as in a full rebuild.
2. **Water.** Routed over the whole world on the same ground without erosion,
   as the last step of every full rebuild routes it: rivers, lakes, salt pans,
   wetlands' water and the aquifers' recharge follow the new rain.
3. **Ground read off it.** Biomes, soils, resources, dunes, wild life, crops,
   natural regions and aquifers, over the whole world, by the code a full
   rebuild runs (``override._finish_ground``).

What it keeps: the heights to the byte, the plates, the ice age's landforms
(the glaciers' history, not today's ice, which the climate decides), the
lake outlets, deltas, drowned valleys and coastal deposits the last full
rebuild built, the tides, and every author edit. The peoples, names, lore and
maps then run as after any rebuild. A later whole rebuild (an edit too large
for a local rebuild) wears the ground again under the climate the world has
then.
"""

from __future__ import annotations

import time
from types import SimpleNamespace
from typing import Any, Dict

import numpy as np


class ClimateRebuildUnavailable(Exception):
    """The terrain cannot be kept for this change; the rebuild runs in full."""


def rebuild_ground(ctx: SimpleNamespace, saved: SimpleNamespace) -> SimpleNamespace:
    """The ground of the world with its climate solved again on its terrain.

    ``saved`` is the saved ground read back for a climate-only change
    (:func:`world.stage_checkpoint.resume_climate_ground`).
    """
    from .climate import Climate
    from .climate_coupling import report as coupling_report
    from .coastal_deposits import FIELDS as DEPOSIT_FIELDS
    from .craters import hold_kept
    from .drainage_terrain import MODEL_VERSION as DRAINAGE_REPAIR_VERSION
    from .drainage_validation import reach_elevation_report
    from .feature_edits import (apply_hydrology_feature_removals,
                                configure_hydrology_feature_removals)
    from .built_islands import sealed_ground
    from .hydrology import Hydrology
    from .local_rebuild import first_climate
    from .override import _finish_ground, placed_climates, steer_climate
    from .region_briefs import delta_requests, terrain_operations
    from .soil_water import climate_evaporation
    from .stage_checkpoint import round_ground

    cfg, grid, step, prog = ctx.cfg, ctx.grid, ctx.step, ctx.prog
    if str(getattr(cfg, "terrain_heightmap_path", "") or "").strip():
        raise ClimateRebuildUnavailable("an imported map is simulated again whole")
    started = time.perf_counter()
    overrides = ctx.overrides_data
    region_briefs = overrides.get("region_briefs", [])
    nudges = list(overrides.get("elevation_nudges", [])) + terrain_operations(region_briefs)
    feature_removals = overrides.get("feature_removals", [])
    tec, glacial, hyd_saved = saved.tec, saved.glacial, saved.hyd
    published = saved.published or {}
    elev = np.asarray(saved.elev, dtype=np.float64)
    land = np.asarray(saved.land, dtype=bool)
    before = elev.copy()

    # 1. The climate, solved on the finished ground as a full rebuild's final
    # climate is: from still air, then again with the soil's own water.
    selected_orbit = None
    if tec.foundation is not None:
        selected_orbit = (tec.foundation.manifest.get("metrics") or {}).get("orbital_state")
    placed = placed_climates(grid, cfg, region_briefs, seam_shift=int(saved.seam_shift),
                             from_card=tec.foundation is None)

    def solve(warm_start=None, land_evaporation=None):
        clim = Climate(grid, cfg, elev, land, orbital_state=selected_orbit).run(
            progress=prog.subfn(), warm_start=warm_start, land_evaporation=land_evaporation)
        zones, sand = steer_climate(clim, grid, cfg, land, elev, placed, region_briefs, step)
        return clim, zones, sand

    step("climate: the planet's new rainfall and warmth on the terrain as it stands",
         phase="climate")
    first, _zones, _sand = solve()
    # What the next local rebuild's first outlet pass settles its lakes on
    # (world/local_rebuild.first_climate): this climate's, not the old one's.
    first_record = first_climate(first)
    warm_start = first.moisture_states()
    land_evaporation = climate_evaporation(grid, cfg, first, first.land)
    first = None
    step("climate: settling the rain with the soil's own water", phase="climate_final")
    clim, zone_report, sand_report = solve(warm_start, land_evaporation)
    warm_start = land_evaporation = None
    round_ground(grid, clim)

    # 2. The water, routed on the same ground without erosion.
    step("hydrology: routing the new rainfall on the terrain as it stands")
    unworn = getattr(hyd_saved, "erosion_before_m", None)
    wear_protection = hold_kept(
        grid, nudges, elev if unworn is None else np.asarray(unworn, dtype=np.float64),
        ctx.terrain_protection)
    water = Hydrology(
        grid, cfg, elev, land, clim.precip_annual, clim.temp_annual,
        climate=clim, glaciation=glacial, tectonics=tec,
        sealed=sealed_ground(grid, region_briefs, nudges),
        terrain_protection=wear_protection)
    water.delta_requests = delta_requests(grid, region_briefs)
    water.built_deltas = list(getattr(hyd_saved, "built_deltas", None) or [])
    water.estuary_mouths = list((published.get("delta_building") or {}).get("estuaries") or [])
    configure_hydrology_feature_removals(grid, water, feature_removals)
    hyd = water.run(erosion_passes=0)
    water = None
    if not np.array_equal(hyd.elev, before):
        raise ClimateRebuildUnavailable("routing the water moved the terrain")
    # The ground the last full rebuild built, as it stands.
    for name in ("erosion_flow_model_version", "line_valley_cut_m", "erosion_before_m",
                 "terrain_repair_delta_m", "terrain_repair_before_m",
                 "terrain_repair_protected", "outlet_incision_m", "outlet_incision_late_m",
                 "coastal_form_m",
                 "coastal_deposit_m", *DEPOSIT_FIELDS):
        value = getattr(hyd_saved, name, None)
        if value is not None:
            setattr(hyd, name, value)
    hyd.terrain_repair_model_version = DRAINAGE_REPAIR_VERSION
    hyd.tides = hyd_saved.tides
    hyd.first_climate = first_record
    feature_edit_report = {
        "hydrology": apply_hydrology_feature_removals(grid, hyd, feature_removals),
        "ecology": [],
    }
    saved_coupling = published.get("climate_coupling") or {}
    terrain_repair = dict(saved_coupling.get("terrain_repair") or {})
    terrain_repair.update(reach_elevation_report(elev, hyd.river_reaches))
    coupling = coupling_report(grid, saved_coupling.get("terrain_change") or {}, elev, land,
                               clim, recomputed=True)
    coupling["terrain_repair"] = terrain_repair
    if saved_coupling.get("outlet_cuts_after_climate"):
        coupling["outlet_cuts_after_climate"] = saved_coupling["outlet_cuts_after_climate"]

    # 3. Everything read off the ground, over the whole world.
    terrain = _finish_ground(ctx, SimpleNamespace(
        tec=tec, clim=clim, glacial=glacial, hyd=hyd, elev=elev, land=land,
        region_briefs=region_briefs, nudges=nudges, terrain_import=None,
        feature_removals=feature_removals, feature_edit_report=feature_edit_report,
        climate_zone_report=zone_report, sand_air_report=sand_report,
        climate_coupling=coupling,
        coastal_erosion_report=published.get("coastal_erosion"),
        delta_report=published.get("delta_building"),
        coastal_forms_report=published.get("coastal_forms"),
        coastal_deposits_report=published.get("coastal_deposits"),
        frame_record=saved.frame_record, seam_shift=saved.seam_shift))
    terrain.published["climate_rebuild"] = record(cfg, time.perf_counter() - started)
    return terrain


def record(cfg: Any, seconds: float) -> Dict[str, Any]:
    """What the world says of the climate solved on its kept terrain."""
    from .stage_checkpoint import CLIMATE_ONWARD_FIELDS
    return {
        "schema_version": 1,
        "statement": ("The planet's rainfall or temperature was changed after the world was "
                      "built. Its terrain was kept as it stood, and the climate, water, "
                      "biomes, soils and peoples were solved again on it. The next whole "
                      "rebuild wears the ground again under this climate."),
        "settings": {name: getattr(cfg, name) for name in sorted(CLIMATE_ONWARD_FIELDS)},
        "seconds": round(float(seconds), 2),
    }
