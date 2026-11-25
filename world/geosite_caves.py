"""Saved carbonate and volcanic cave-potential interpretation."""

from __future__ import annotations

import math
from typing import Any, Dict, List, Mapping, Optional, Sequence

import numpy as np

from world.geosite_candidates import _pick, _record, _unitv
from world.geosite_ground import (
    _Ground,
    _dilate,
    _rng,
    _window_max,
    _window_min,
    smoothstep,
)


# ---------------------------------------------------------------------------
# Karst and caves
# ---------------------------------------------------------------------------

def karst_fields(fields: Mapping[str, Any], *, radius_km: float = 6100.0,
                 ground: Optional[_Ground] = None) -> Dict[str, np.ndarray]:
    """``sinkhole_potential`` and ``cave_potential``, 0..1 over the land,
    with the share of the sinkhole ground whose pits hold water
    (``cenote_potential``: warm, wet, the water table a few metres down)
    and the tower karst's (``tower_potential``: hot, very wet limestone
    uplands, where rain dissolves all but steep towers)."""
    g = ground or _Ground(fields, radius_km=radius_km)
    none = np.zeros(g.shape, bool)
    platform = g.rock.get("carbonate_platform", none)
    basin = g.rock.get("sedimentary_basin", none)
    carbonate = platform.astype(float)
    # Sedimentary basins carry limestone among their shales and sands, and a
    # young mountain belt beside a platform or basin has folded its limestone
    # up into the light (the Dinaric karst, the Picos de Europa, the Zagros).
    carbonate = np.maximum(carbonate, 0.35 * basin)
    folded = g.rock.get("young_orogen", none) & _dilate(platform | basin,
                                                       max(1, int(round(300.0 / g.cell_km))))
    carbonate = np.maximum(carbonate, 0.6 * folded)
    wet = smoothstep(250.0, 1600.0, g.precip)
    warm = 0.55 + 0.45 * smoothstep(-2.0, 24.0, g.temp)
    frozen = 1.0 - 0.9 * np.maximum(g.permafrost, g.ice)
    perm = smoothstep(0.08, 0.42, g.permeability)
    soluble = carbonate * wet * warm * frozen * (0.4 + 0.6 * perm) * g.ground
    relief = _window_max(g.elevation, 2) - _window_min(np.where(g.land, g.elevation, 0.0), 2)
    flat = smoothstep(450.0, 60.0, relief)
    shallow = smoothstep(120.0, 8.0, g.water_depth)
    low = smoothstep(500.0, 40.0, g.elevation)
    sinkhole = soluble * flat * (0.45 + 0.55 * shallow) * (0.5 + 0.5 * low)
    vadose = smoothstep(15.0, 250.0, g.water_depth)
    steep = smoothstep(120.0, 1100.0, relief)
    cave = soluble * (0.3 + 0.7 * steep) * (0.4 + 0.6 * vadose)
    # Cenotes: the pits reach the water table in warm, wet lowland (Yucatan).
    pit_water = smoothstep(17.0, 23.0, g.temp) * smoothstep(800.0, 1400.0, g.precip) \
        * smoothstep(30.0, 5.0, g.water_depth)
    cenote = sinkhole * pit_water
    # Tower karst: the same rock in hot, very wet uplands with relief to
    # stand towers in (Guilin, the Chocolate Hills, Mulu).
    tropic = smoothstep(18.0, 25.0, g.temp) * smoothstep(1300.0, 2200.0, g.precip)
    towers = soluble * tropic * smoothstep(150.0, 700.0, relief) * smoothstep(2200.0, 900.0, g.elevation)
    return {"sinkhole_potential": np.clip(sinkhole, 0.0, 1.0).astype(np.float32),
            "cave_potential": np.clip(cave, 0.0, 1.0).astype(np.float32),
            "cenote_potential": np.clip(cenote, 0.0, 1.0).astype(np.float32),
            "tower_potential": np.clip(towers, 0.0, 1.0).astype(np.float32)}


def caves(g: _Ground, seed: int, volcano_rows: Sequence[Mapping[str, Any]]) -> List[Dict[str, Any]]:
    rng = _rng(seed, "caves")
    karst = karst_fields({}, ground=g)
    cave = karst["cave_potential"].astype(float)
    sink = karst["sinkhole_potential"].astype(float)
    out: List[Dict[str, Any]] = []
    land_mkm2 = float(g.area[g.land].sum()) / 1e6
    karst_km2 = float(g.area[cave > 0.25].sum())
    # Grows with the square root of the karst: a world with ten times the
    # limestone has more great caves, not ten times as many.
    count = int(np.clip(round(math.sqrt(karst_km2 / 20000.0)), 0, 12)) if cave.max() >= 0.3 else 0
    best = float(cave.max())
    for r, c, s in _pick(g, cave, g.ground & (cave >= max(0.25, 0.5 * best)), count, 420.0, rng):
        draw = rng.random(2)
        length = int(round(8.0 + 640.0 * (s ** 2.2) * (0.35 + 0.65 * draw[0])))
        depth = int(round(min(2200.0, 80.0 + float(g.water_depth[r, c]) * (0.8 + 1.4 * draw[1])
                                + 900.0 * s)))
        out.append(_record(g, "karst_cave", r, c, setting="karst", potential=round(s, 2),
                           length_km=length, depth_m=depth,
                           reason="Wet limestone above a deep water table: rain has cut caves through it"))
    taken = [_unitv(row["lat"], row["lon"]) for row in out]
    # Sinkhole fields are the dry pits: where they hold water they are
    # cenotes (below, after the lava tubes so their ids hold).
    cenote = karst["cenote_potential"].astype(float)
    wet_pits = cenote >= 0.5 * np.maximum(sink, 1e-6)
    sbest = float(sink.max())
    s_count = int(np.clip(round(float(g.area[sink > 0.25].sum()) / 1500000.0), 0, 8)) if sbest >= 0.3 else 0
    # Ranked by the dry pits alone over the same ground as before, so the
    # draws (and the lava tubes after them) hold.
    dry = np.where(wet_pits, 0.0, sink)
    for r, c, s in _pick(g, dry, g.ground & (sink >= max(0.3, 0.55 * sbest)), s_count, 500.0, rng,
                         taken, 150.0):
        if s <= 0.0:
            continue
        out.append(_record(g, "sinkholes", r, c, setting="karst", potential=round(s, 2),
                           depth_to_water_m=round(float(g.water_depth[r, c]), 1),
                           reason="Flat limestone with its water table out of reach: the roof falls "
                                  "into dry sinkholes"))
    # Lava tubes: on the flanks of young basaltic volcanoes above the sea.
    hosts = [row for row in volcano_rows if row["kind"] in ("shield", "fissure")
             and row.get("status") in ("active", "dormant") and row["elevation_m"] > 0]
    hosts.sort(key=lambda row: (row["kind"], row["row"], row["col"]))
    picked = 0
    for row in hosts:
        if picked >= 6 or rng.random() > 0.55:
            continue
        r, c = row["row"], row["col"]
        out.append(_record(g, "lava_tube", r, c, setting="basalt", host=row.get("id"),
                           length_km=int(round(2 + 60 * rng.random() ** 2)),
                           reason="A drained lava river on the flank of a young basalt volcano"))
        picked += 1
    # Cenotes: collapse pits holding the water table, in warm, wet lowland.
    taken = [_unitv(row["lat"], row["lon"]) for row in out]
    cbest = float(cenote.max())
    c_count = int(np.clip(round(float(g.area[cenote > 0.25].sum()) / 600000.0), 1, 6)) \
        if cbest >= 0.3 else 0
    for r, c, s in _pick(g, cenote, g.ground & (cenote >= max(0.3, 0.5 * cbest)), c_count, 450.0,
                         _rng(seed, "cenotes"), taken, 150.0):
        out.append(_record(g, "cenote", r, c, setting="karst", potential=round(s, 2),
                           depth_to_water_m=round(float(g.water_depth[r, c]), 1),
                           reason="Warm, wet limestone lowland with the water table a few metres "
                                  "down: its collapse pits are pools"))
    return out
