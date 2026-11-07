"""Volcanoes, hot springs, seafloor vents and their interpreted ground."""

from __future__ import annotations

import math
from typing import Any, Dict, List, Mapping, Sequence, Tuple

import numpy as np

from world.geosite_candidates import _pick, _rank_status, _record, _unitv
from world.geosite_ground import (
    _Ground,
    _component_cells,
    _components,
    _dilate,
    _rng,
    _window_max,
    smoothstep,
)
from world.geosite_specs import BLACK_SMOKER_C, VOLCANO_VIEW_KINDS


def _atoll(g: _Ground, r: int, c: int, tropical: bool, z: float) -> bool:
    """Whether a sunken summit is an atoll: where the world saved the reefs
    the sea grew (world/coastal_deposits.py), where they made one here
    (``reef_kind`` 4 within a cell); else a summit just under warm water."""
    if "reef_kind" in g.has:
        rows = slice(max(r - 1, 0), min(r + 2, g.rows))
        cols = [(c + d) % g.cols for d in (-1, 0, 1)]
        return bool((g.reef_kind[rows][:, cols] == 4).any())
    return tropical and z > -150.0


def _hotspot_volcanoes(g: _Ground, plumes: Sequence[Mapping[str, Any]], seed: int
                       ) -> List[Dict[str, Any]]:
    """Each plume's chain read against the relief it built: a shield where the
    edifice stands above the sea (a caldera where the plume sits under a
    continent), a seamount, guyot or atoll where it does not."""
    out: List[Dict[str, Any]] = []
    for plume in plumes or []:
        chain = list(plume.get("chain") or [])
        seen = set()
        # A moon's tidal plume is kept hot by its giant host's tide
        # (world/exomoon.py); every other is a mantle plume.
        source = ("a plume the giant host's tide keeps hot"
                  if plume.get("source") == "tidal" else "a mantle plume")
        for k, link in enumerate(chain):
            try:
                lat, lon = float(link["lat"]), float(link["lon"])
            except (KeyError, TypeError, ValueError):
                continue
            r, c = g.snap_peak(*g.cell(lat, lon), radius=1)
            if (r, c) in seen:
                continue
            seen.add((r, c))
            raw_age = link.get("age_myr")
            age = float(raw_age) if isinstance(raw_age, (int, float)) \
                else 20.0 * float(link.get("age_fraction") or 0.0)
            z = float(g.elevation[r, c])
            tropical = abs(lat) <= 28.0 or float(g.temp[r, c]) >= 20.0
            if k == 0 or age <= 0.4:
                status = "active"
            elif age <= 3.0:
                status = "dormant"
            else:
                status = "extinct"
            common = {"plume": plume.get("id"), "age_myr": round(age, 1), "chain_index": k}
            on_continent = g.land[r, c] and bool(g.continental[r, c]) and g.d_sea[r, c] > 150.0
            if on_continent and k not in (0, 2):
                # Thick crust buries the older centres under later lava, as on
                # the Snake River Plain: the live caldera and one before it.
                continue
            if on_continent:
                out.append(_record(g, "caldera", r, c, status=status, setting="continental_plume",
                                   reason=(f"{source.capitalize()} under a continent: a supervolcano's caldera"
                                           if k == 0 else
                                           f"An older caldera on the plume's track, about {age:.0f} "
                                           "million years old"), **common))
            elif g.land[r, c] and k > 0 and int(g.reef_kind[r, c]) == 4:
                # The low island the reef built on a sunken summit
                # (world/coastal_deposits.py): an atoll, not a volcano.
                out.append(_record(g, "atoll", r, c, status="extinct", setting="hotspot",
                                   reason=(f"A hotspot volcano about {age:.1f} million years old, sunk "
                                           "below warm water while its reef kept growing"), **common))
            elif g.land[r, c]:
                out.append(_record(g, "shield", r, c, status=status, setting="hotspot",
                                   reason=(f"Standing over {source} today" if k == 0 else
                                           f"Built over {source}; the plate has carried it "
                                           f"about {age:.1f} million years away"), **common))
            elif _atoll(g, r, c, tropical, z) and k > 0:
                out.append(_record(g, "atoll", r, c, status="extinct", setting="hotspot",
                                   reason=(f"A hotspot volcano about {age:.1f} million years old, sunk "
                                           "below warm water while its reef kept growing"), **common))
            elif k > 0 and age >= 4.0 and -2600.0 < z <= -150.0:
                out.append(_record(g, "guyot", r, c, status="extinct", setting="hotspot",
                                   reason=(f"A hotspot island about {age:.1f} million years old, planed "
                                           "flat by the waves and then carried down"), **common))
            elif z > -4500.0:
                out.append(_record(g, "seamount", r, c, status=status if k == 0 else "extinct",
                                   setting="hotspot",
                                   reason=(f"Rising over {source}, still below the sea" if k == 0 else
                                           f"A hotspot volcano about {age:.1f} million years old, "
                                           "under the sea"), **common))
    return out


def _isolated(g: _Ground, r: int, c: int, radius: int, drop_m: float) -> Tuple[int, float]:
    """How many cells within ``radius`` stand within ``drop_m`` of this one,
    and how far it rises above their mean: a lone edifice has few of the first
    and much of the second; a shelf edge or a ridge has many."""
    rows_ = range(max(r - radius, 0), min(r + radius + 1, g.rows))
    cols_ = [(c + d) % g.cols for d in range(-radius, radius + 1)]
    window = g.elevation[np.ix_(list(rows_), cols_)]
    z = float(g.elevation[r, c])
    return int((window > z - drop_m).sum()), z - float(window.mean())


def _detected_hotspots(g: _Ground, seed: int) -> List[Dict[str, Any]]:
    """Hotspot volcanoes of a world built before the plumes were saved: lone
    edifices on ocean crust away from ridges and arcs, and volcanic rock
    standing alone far from any arc on land."""
    rng = _rng(seed, "hotspot-detect")
    radius = max(3, int(round(150.0 / g.cell_km)))
    volcanic = g.rock.get("volcanic_arc", np.zeros(g.shape, bool))
    candidates = g.peak3 & (g.d_ridge > 260.0) & (g.d_arc > 350.0) & (
        (~g.continental & (g.elevation > -3400.0)) | (g.ground & volcanic))
    picks = []
    for r, c in np.argwhere(candidates):
        crowd, rise = _isolated(g, int(r), int(c), radius, 1500.0)
        limit = 0.12 * (2 * radius + 1) ** 2
        if crowd <= limit and rise >= (1800.0 if not g.land[r, c] else 1000.0):
            picks.append((rise, int(r), int(c)))
    if not picks:
        return []
    picks.sort(key=lambda t: (-t[0], t[1], t[2]))
    score = np.zeros(g.shape)
    eligible = np.zeros(g.shape, dtype=bool)
    for rise, r, c in picks:
        score[r, c] = rise
        eligible[r, c] = True
    land_mkm2 = float(g.area[g.land].sum()) / 1e6
    count = int(np.clip(round(4 + 0.25 * land_mkm2), 3, 24))
    chosen = _pick(g, score, eligible, count, 200.0, rng)
    out = []
    island_rows, island_activity = [], []
    for r, c, rise in chosen:
        z = float(g.elevation[r, c])
        lat = float(g.lat_c[r])
        tropical = abs(lat) <= 28.0 or float(g.temp[r, c]) >= 20.0
        if g.land[r, c]:
            row = _record(g, "shield", r, c, status="extinct", setting="hotspot",
                          reason="A lone volcanic high far from any plate boundary: a hotspot volcano")
            island_rows.append(row)
            island_activity.append(min(rise / 4000.0, 1.0))
        elif _atoll(g, r, c, tropical, z):
            row = _record(g, "atoll", r, c, status="extinct", setting="hotspot",
                          reason="A sunken volcano in warm water, ringed by reef")
        elif -2200.0 < z <= -150.0:
            row = _record(g, "guyot", r, c, status="extinct", setting="hotspot",
                          reason="A flat-topped volcano under the sea, far from any boundary")
        else:
            row = _record(g, "seamount", r, c, status="extinct", setting="hotspot",
                          reason="A lone volcano on the ocean floor")
        out.append(row)
    # The tallest island shields are the youngest; without the plume's own
    # track that is the best reading of which still erupt.
    _rank_status(island_rows, island_activity, rng, shares=(0.25, 0.3))
    return out


def _arc_volcanoes(g: _Ground, seed: int, taken: List[np.ndarray]) -> List[Dict[str, Any]]:
    rng = _rng(seed, "arc")
    front = smoothstep(420.0, 160.0, g.d_arc) * smoothstep(25.0, 80.0, g.d_arc)
    raised = smoothstep(-600.0, 1200.0, g.elevation)
    volcanic = g.rock.get("volcanic_arc", np.zeros(g.shape, bool)).astype(float)
    score = front * raised * (0.75 + 0.25 * volcanic)
    eligible = (front > 0.25) & g.peak2 & (g.elevation > -250.0) & ~g.lake
    arc_km = float(g._arc_mask.sum()) * g.cell_km
    count = int(np.clip(round(arc_km / 380.0), 0, 45))
    picked = _pick(g, score, eligible, count, 200.0, rng, taken, 150.0)
    out: List[Dict[str, Any]] = []
    activity: List[float] = []
    young = smoothstep(1400.0, 320.0, g.age)
    for r, c, _s in picked:
        convergence = float(np.clip(g.arc_intensity[r, c] / g.bint_top, 0.0, 1.0))
        on_sea_crust = not bool(g.continental[r, c])
        youth = 1.0 if on_sea_crust else float(young[r, c])
        activity.append(0.65 * convergence + 0.35 * youth)
        reason = ("A volcanic island above an ocean plate sinking under another" if on_sea_crust else
                  "On the volcanic front above an ocean plate sinking under the continent")
        out.append(_record(g, "stratovolcano", r, c, status="extinct",
                           setting="island_arc" if on_sea_crust else "continental_arc",
                           reason=reason, convergence=round(convergence, 2)))
    _rank_status(out, activity, rng)
    # Calderas: the largest silicic centres sit on thick continental crust,
    # high on the arc. About one in eight continental arc volcanoes.
    # On a high plateau rather than the tallest summit: a caldera is a cone
    # that fell in, so the arc's highest peaks are the ones that did not.
    def plateau(row):
        z = float(row["elevation_m"])
        return float(smoothstep(800.0, 2000.0, z) * smoothstep(6500.0, 4000.0, z))
    continental = [row for row in out if row["setting"] == "continental_arc"
                   and plateau(row) > 0.2 and g.ice[row["row"], row["col"]] < 0.5]
    continental.sort(key=lambda row: (-(plateau(row) + row["convergence"]), row["row"], row["col"]))
    for row in continental[:len(continental) // 8]:
        row["kind"] = "caldera"
        row["reason"] = ("A great silicic centre on thick continental crust above a subduction zone, "
                         "fallen in on itself")
    # Relict arcs: old arc rock with no trench left beside it.
    relict = g.peak3 & g.ground & g.rock.get("volcanic_arc", np.zeros(g.shape, bool)) \
        & (g.d_arc > 450.0) & (g.d_rift > 250.0) & (g.elevation > 900.0)
    taken2 = taken + [_unitv(row["lat"], row["lon"]) for row in out]
    rel_count = int(np.clip(round(count / 8), 0, 6))
    for r, c, _s in _pick(g, g.elevation / 6000.0, relict, rel_count, 350.0, rng, taken2, 250.0):
        out.append(_record(g, "stratovolcano", r, c, status="extinct", setting="relict_arc",
                           reason="Old arc rock with no subduction zone left beside it: long extinct",
                           convergence=0.0))
    return out


def _rift_volcanoes(g: _Ground, seed: int, taken: List[np.ndarray]) -> List[Dict[str, Any]]:
    rng = _rng(seed, "rift")
    out: List[Dict[str, Any]] = []
    basalt = g.rock.get("rift_basalt", np.zeros(g.shape, bool))
    # A spreading ridge that comes ashore (Iceland, Afar): fissure fields.
    ridge_land = g.ground & (g.d_ridge < 140.0)
    ridge_count = int(np.clip(round(float(g.area[ridge_land].sum()) / 80000.0), 0, 5))
    for r, c, _s in _pick(g, smoothstep(160.0, 0.0, g.d_ridge), ridge_land, ridge_count, 300.0,
                          rng, taken, 150.0):
        out.append(_record(g, "fissure", r, c, status="active", setting="ridge",
                           reason="Where a spreading ridge comes ashore, lava wells from open fissures"))
    taken = taken + [_unitv(row["lat"], row["lon"]) for row in out]
    rift_zone = g.ground & (g.d_rift < 220.0) & ~ridge_land
    activity = np.clip(g.rift_intensity / g.bint_top, 0.0, 1.0)
    score = smoothstep(240.0, 20.0, g.d_rift) * (0.6 + 0.4 * basalt) * (0.5 + 0.5 * activity)
    rift_km = float(g._rift_mask.sum()) * g.cell_km
    count = int(np.clip(round(rift_km / 900.0), 0, 12))
    rift_rows: List[Dict[str, Any]] = []
    rift_activity: List[float] = []
    for r, c, _s in _pick(g, score, rift_zone & (score > 0.2), count, 300.0, rng, taken, 180.0):
        floor = g.d_rift[r, c] < 70.0
        kind = "fissure" if floor else "cinder"
        reason = ("Lava from fissures along the floor of a continental rift" if floor else
                  "Scoria cones on the shoulder of a continental rift")
        rift_rows.append(_record(g, kind, r, c, status="extinct", setting="rift", reason=reason))
        rift_activity.append(0.3 + 0.7 * float(activity[r, c]))
    _rank_status(rift_rows, rift_activity, rng, shares=(0.3, 0.35))
    out.extend(rift_rows)
    # Flood basalt: the feeders of each trap province, long extinct.
    traps = g.ground & (np.maximum(g.igneous, 0.0) > 0.35)
    if traps.any():
        labels, n = _components(traps)
        provinces = []
        for cells in _component_cells(labels, n):
            if cells.shape[0] < 6:
                continue
            values = g.igneous[cells[:, 0], cells[:, 1]]
            r, c = cells[int(np.argmax(values))]
            provinces.append((float(g.area[cells[:, 0], cells[:, 1]].sum()), int(r), int(c)))
        provinces.sort(reverse=True)
        for _area, r, c in provinces[:4]:
            out.append(_record(g, "fissure", r, c, status="extinct", setting="flood_basalt",
                               reason="The feeder fissures of a flood-basalt province, cold for ages"))
    return out


def _geysers(g: _Ground, seed: int, live: Sequence[Mapping[str, Any]],
             taken: List[np.ndarray]) -> List[Dict[str, Any]]:
    rng = _rng(seed, "geyser")
    live_v = np.asarray([_unitv(row["lat"], row["lon"]) for row in live
                         if row.get("status") in ("active", "dormant") and row["elevation_m"] > -50],
                        dtype=float).reshape(-1, 3)
    hot = g.ground & (g.ice < 0.4)
    if not live_v.shape[0] or not hot.any():
        return []
    xyz = g.grid.xyz.reshape(-1, 3)
    flat = np.flatnonzero(hot.reshape(-1))
    best = np.max(xyz[flat] @ live_v.T, axis=1)
    near = np.zeros(g.shape)
    near.reshape(-1)[flat] = smoothstep(math.cos(260.0 / g.radius_km), math.cos(40.0 / g.radius_km), best)
    score = g.geothermal * near
    threshold = max(0.45, float(np.quantile(g.geothermal[g.ground], 0.97)))
    eligible = hot & (g.geothermal >= threshold) & (near > 0.2)
    land_mkm2 = float(g.area[g.land].sum()) / 1e6
    count = int(np.clip(round(1 + 0.08 * land_mkm2), 1, 6))
    out = []
    for r, c, _s in _pick(g, score, eligible, count, 500.0, rng, taken, 30.0):
        out.append(_record(g, "geyser", r, c, status="active", setting="geothermal",
                           reason="The hottest ground beside a live volcano: geysers, fumaroles and hot springs"))
    return out


def volcanoes(g: _Ground, seed: int, plumes: Sequence[Mapping[str, Any]]) -> List[Dict[str, Any]]:
    hot = _hotspot_volcanoes(g, plumes, seed) if plumes else _detected_hotspots(g, seed)
    taken = [_unitv(row["lat"], row["lon"]) for row in hot]
    arc = _arc_volcanoes(g, seed, taken)
    taken += [_unitv(row["lat"], row["lon"]) for row in arc]
    rift = _rift_volcanoes(g, seed, taken)
    taken += [_unitv(row["lat"], row["lon"]) for row in rift]
    geysers = _geysers(g, seed, hot + arc + rift, taken)
    return hot + arc + rift + geysers


# ---------------------------------------------------------------------------
# Hot springs and sea-floor vents
# ---------------------------------------------------------------------------
#
# Read after every other site and placed clear of them, so adding them moved
# no volcano, cave or coast and renamed none.

#: Why a hot spring is where it is, by the setting that heats it.
_SPRING_REASONS = {
    "volcanic": "Ground water heated by the magma under a live volcano",
    "rift": "Water rising hot along the faults of a continental rift",
    "fault": "Water circulating deep along a young fault and rising hot",
    "range_front": "Rain sinks kilometres into the mountains and rises warm at their foot",
    "young_crust": "Hot, young crust close below heats the ground water",
}


_SPRING_SETTINGS = tuple(_SPRING_REASONS)


def _boiling_c(elevation_m: float) -> float:
    """Water boils about a degree cooler for every 300 m of height."""
    return 100.0 - max(float(elevation_m), 0.0) / 300.0


def spring_class(temperature_c: float, elevation_m: float = 0.0) -> str:
    """Warm below 40 C, boiling within 5 C of the boiling point, else hot."""
    if temperature_c >= _boiling_c(elevation_m) - 5.0:
        return "boiling"
    return "hot" if temperature_c >= 40.0 else "warm"


def _spring_heat(g: _Ground, volcano_rows: Sequence[Mapping[str, Any]]) -> Dict[str, np.ndarray]:
    """How much each setting heats the ground water of every cell, 0..1."""
    zero = np.zeros(g.shape)
    terms: Dict[str, np.ndarray] = {}
    live = [(row, 1.0 if row.get("status") == "active" else 0.65) for row in volcano_rows
            if row.get("status") in ("active", "dormant") and row["elevation_m"] > 0
            and row["kind"] != "geyser"]
    near = zero.copy()
    if live and g.ground.any():
        xyz = g.grid.xyz.reshape(-1, 3)
        flat = np.flatnonzero(g.ground.reshape(-1))
        reach = np.zeros(flat.size)
        lo, hi = math.cos(170.0 / g.radius_km), math.cos(25.0 / g.radius_km)
        for row, weight in live:
            dot = xyz[flat] @ _unitv(row["lat"], row["lon"])
            reach = np.maximum(reach, weight * smoothstep(lo, hi, dot))
        near.reshape(-1)[flat] = reach
    terms["volcanic"] = near * (0.7 + 0.3 * np.clip(g.geothermal / 0.8, 0.0, 1.0))
    rift_activity = np.clip(g.rift_intensity / g.bint_top, 0.0, 1.0)
    terms["rift"] = 0.8 * smoothstep(190.0, 15.0, g.d_rift) * (0.4 + 0.6 * rift_activity) \
        * smoothstep(60.0, 160.0, g.d_ridge)
    fault_activity = np.clip(_window_max(np.where(g._fault_mask, g.bint, 0.0),
                                         max(2, int(round(150.0 / g.cell_km)))) / g.bint_top, 0.0, 1.0)
    terms["fault"] = 0.62 * smoothstep(160.0, 10.0, g.d_fault) * (0.5 + 0.5 * fault_activity)
    # Deep circulation: high ground within a hundred kilometres, the foot of it
    # low, and rain enough to feed the water down.
    reach = max(2, int(round(100.0 / g.cell_km)))
    rise = _window_max(np.where(g.land, g.elevation, -1e4), reach) - g.elevation
    terms["range_front"] = 0.5 * smoothstep(900.0, 2400.0, rise) * smoothstep(1600.0, 400.0, g.elevation) \
        * smoothstep(350.0, 1100.0, g.precip)
    terms["young_crust"] = 0.62 * smoothstep(0.25, 0.7, g.geothermal) * smoothstep(450.0, 80.0, g.age)
    usable = g.ground & (g.ice < 0.6)
    return {key: np.where(usable, value, 0.0) for key, value in terms.items()}


def hot_springs(g: _Ground, seed: int, volcano_rows: Sequence[Mapping[str, Any]],
                taken: List[np.ndarray]) -> List[Dict[str, Any]]:
    """Hot springs, volcanic and not: each setting gets its share of the
    world's springs first, so a rift or a range front with no volcano near it
    still has its own, then the hottest ground left takes the rest."""
    rng = _rng(seed, "hot-springs")
    terms = _spring_heat(g, volcano_rows)
    stack = np.stack([terms[key] for key in _SPRING_SETTINGS])
    heat = stack.max(axis=0)
    setting = stack.argmax(axis=0)
    land_mkm2 = float(g.area[g.land].sum()) / 1e6
    count = int(np.clip(round(2 + 0.1 * land_mkm2), 2, 14))
    share = {"volcanic": 0.3, "rift": 0.2, "fault": 0.15, "range_front": 0.2, "young_crust": 0.15}
    eligible = [(setting == k) & (heat >= 0.3) for k in range(len(_SPRING_SETTINGS))]
    active = [k for k, cells in enumerate(eligible) if cells.any()]
    count = max(count, len(active))
    budgets = {k: 1 for k in active}
    if active:
        remaining = count - len(active)
        total_share = sum(share[_SPRING_SETTINGS[k]] for k in active)
        quotas = {k: remaining * share[_SPRING_SETTINGS[k]] / total_share for k in active}
        budgets = {k: 1 + int(quotas[k]) for k in active}
        leftovers = count - sum(budgets.values())
        for k in sorted(active, key=lambda k: (-(quotas[k] % 1), k))[:leftovers]:
            budgets[k] += 1
    picks: List[Tuple[int, int, float]] = []
    held = list(taken)
    for k, key in enumerate(_SPRING_SETTINGS):
        got = _pick(g, heat, eligible[k], budgets.get(k, 0), 320.0, rng,
                    held + [_unitv(*g.latlon(r, c)) for r, c, _s in picks], 90.0)
        picks.extend(got)
    if len(picks) < count:
        more = _pick(g, heat, heat >= 0.3, count - len(picks), 320.0, rng,
                     held + [_unitv(*g.latlon(r, c)) for r, c, _s in picks], 90.0)
        picks.extend(more)
    out = []
    for r, c, h in picks[:count]:
        key = _SPRING_SETTINGS[int(setting[r, c])]
        z = float(g.elevation[r, c])
        air = float(g.temp[r, c])
        # Deeper heat, hotter water: a range-front spring comes up warm, one
        # beside a live volcano at the boil.
        temperature = min(air + 4.0 + 100.0 * h ** 1.5, _boiling_c(z))
        temperature = int(round(temperature))
        row = _record(g, "hot_spring", r, c, setting=key, temperature_c=temperature,
                      temperature_class=spring_class(temperature, z), heat=round(float(h), 2),
                      reason=_SPRING_REASONS[key])
        out.append(row)
    return out


#: Why a vent field is where it is.
_VENT_REASONS = {
    "ridge": "On a spreading ridge, where sea water meets new crust and comes back scalding",
    "back_arc": "In a basin pulling apart behind an island arc",
    "submarine_arc": "On a volcano of the island arc that stays below the sea",
    "seamount": "On a live seamount over a mantle plume",
    "passive_margin": "Methane and brine from buried oil and salt, seeping out on a quiet margin",
}


def _rank01(values: np.ndarray, mask: np.ndarray) -> np.ndarray:
    """Each cell's value as its rank among the masked cells, 0..1: the
    boundary intensities bunch near their top, so a fast ridge and a slow
    one would otherwise read alike."""
    out = np.zeros(values.shape)
    pool = np.sort(values[mask])
    if pool.size:
        out = np.searchsorted(pool, values, side="right") / float(pool.size)
    return np.clip(out, 0.0, 1.0)


def _vent_type(temperature_c: float) -> str:
    return "black smokers" if temperature_c >= BLACK_SMOKER_C else "white smokers"


def sea_vents(g: _Ground, seed: int, volcano_rows: Sequence[Mapping[str, Any]],
              taken: List[np.ndarray]) -> List[Dict[str, Any]]:
    """Hydrothermal vent fields on spreading ridges, in back-arc basins and
    on submarine arc volcanoes and live seamounts; cold seeps where a quiet
    margin's oil and salt run out under the sea."""
    rng = _rng(seed, "sea-vents")
    out: List[Dict[str, Any]] = []
    sea = g.sea & (g.elevation < -200.0)
    held = list(taken)

    def take(rows):
        held.extend(_unitv(row["lat"], row["lon"]) for row in rows)

    # Spreading ridges: the axis, at the depth a ridge crest stands.
    spreading = _rank01(_window_max(np.where(g._ridge_mask, g.bint, 0.0), 2), g._ridge_mask)
    axis = sea & (g.d_ridge < 45.0) & (g.elevation > -4300.0) & (g.elevation < -1200.0)
    ridge_km = float(g._ridge_mask.sum()) * g.cell_km
    ridge_count = int(np.clip(round(ridge_km / 9000.0), 1, 8)) if axis.any() else 0
    ridge_rows = []
    for r, c, s in _pick(g, 0.3 + spreading, axis, ridge_count, 900.0, rng, held, 120.0):
        activity = float(spreading[r, c])
        temperature = int(round(270.0 + 130.0 * activity))
        ridge_rows.append(_record(g, "vent_field", r, c, setting="ridge", temperature_c=temperature,
                                  vent_type=_vent_type(temperature), reason=_VENT_REASONS["ridge"]))
    out.extend(ridge_rows)
    take(ridge_rows)

    # Back-arc basins: deep sea further from the trench than an island arc's
    # volcanoes and on their side of it -- nearer the volcano than the trench
    # is far.
    island = [row for row in volcano_rows if row.get("setting") == "island_arc"]
    if island:
        xyz = g.grid.xyz.reshape(-1, 3)
        band = sea & (g.d_arc > 150.0) & (g.d_arc < 700.0) & (g.elevation < -1000.0) \
            & (g.elevation > -4800.0) & (g.d_ridge > 200.0)
        flat = np.flatnonzero(band.reshape(-1))
        behind = np.zeros(flat.size, dtype=bool)
        d_cell = g.d_arc.reshape(-1)[flat]
        for row in island:
            v = _unitv(row["lat"], row["lon"])
            dist = np.arccos(np.clip(xyz[flat] @ v, -1.0, 1.0)) * g.radius_km
            d_v = float(g.d_arc[row["row"], row["col"]])
            behind |= (dist < 500.0) & (dist + 0.5 * d_v < d_cell)
        mask = np.zeros(g.shape, dtype=bool)
        mask.reshape(-1)[flat[behind]] = True
        arc_activity = _rank01(g.arc_intensity, g._arc_mask)
        count = int(np.clip(math.ceil(len(island) / 6.0), 0, 5))
        rows_ = []
        for r, c, s in _pick(g, 0.3 + arc_activity, mask, count, 600.0, rng, held, 150.0):
            temperature = int(round(240.0 + 120.0 * float(arc_activity[r, c])))
            rows_.append(_record(g, "vent_field", r, c, setting="back_arc", temperature_c=temperature,
                                 vent_type=_vent_type(temperature), reason=_VENT_REASONS["back_arc"]))
        out.extend(rows_)
        take(rows_)

    # Submarine arc volcanoes: summits of the volcanic front under the sea.
    front = smoothstep(420.0, 160.0, g.d_arc) * smoothstep(25.0, 80.0, g.d_arc)
    summits = sea & ~g.continental & (front > 0.35) & g.peak2 & (g.elevation > -2600.0)
    arc_activity = _rank01(g.arc_intensity, g._arc_mask)
    count = int(np.clip(round(float(g._arc_mask.sum()) * g.cell_km / 4000.0), 0, 6))
    rows_ = []
    for r, c, s in _pick(g, front * (0.4 + arc_activity), summits, count, 500.0, rng, held, 110.0):
        temperature = int(round(180.0 + 160.0 * float(arc_activity[r, c])))
        rows_.append(_record(g, "vent_field", r, c, setting="submarine_arc", temperature_c=temperature,
                             vent_type=_vent_type(temperature), reason=_VENT_REASONS["submarine_arc"]))
    # A live seamount over a plume (Loihi) vents too.
    for row in volcano_rows:
        if row["kind"] == "seamount" and row.get("status") == "active":
            temperature = 200
            rows_.append(_record(g, "vent_field", row["row"], row["col"], setting="seamount",
                                 temperature_c=temperature, vent_type=_vent_type(temperature),
                                 host=row.get("id"), reason=_VENT_REASONS["seamount"]))
    out.extend(rows_)
    take(rows_)

    # Cold seeps: the continental slope of a margin far from any boundary,
    # below a coast whose basins hold oil or salt.
    reach = max(2, int(round(250.0 / g.cell_km)))
    source = _window_max(np.where(g.land, np.maximum(g.hydrocarbons, 0.8 * g.evaporites), 0.0), reach)
    quiet = (g.d_arc > 700.0) & (g.d_ridge > 500.0) & (g.d_rift > 400.0) & (g.d_fault > 400.0)
    near_land = _dilate(g.land, max(1, int(round(300.0 / g.cell_km))))
    slope = sea & (g.elevation < -400.0) & (g.elevation > -3200.0) & near_land & quiet
    score = source * smoothstep(-3600.0, -1200.0, g.elevation)
    count = int(np.clip(round(float(g.area[slope & (source >= 0.35)].sum()) / 250000.0), 0, 6))
    rows_ = []
    for r, c, s in _pick(g, score, slope & (source >= 0.35), count, 700.0, rng, held, 150.0):
        rows_.append(_record(g, "cold_seep", r, c, setting="passive_margin",
                             temperature_c=int(round(max(2.0, min(float(g.temp[r, c]), 4.0)))),
                             vent_type="cold seep", reason=_VENT_REASONS["passive_margin"]))
    out.extend(rows_)
    return out


def volcanic_ground(g: _Ground, sites: Sequence[Mapping[str, Any]]) -> np.ndarray:
    """The ground the Volcanoes view tints, as the class value (1-based
    index in VOLCANO_VIEW_KINDS) of the kind it makes: an arc's volcanic
    front, rifts, ridges ashore and flood basalt, the swell around hotspot
    volcanoes, and the hot ground of the geyser fields; 0 elsewhere."""
    value = {kind: k for k, kind in enumerate(VOLCANO_VIEW_KINDS, 1)}
    out = np.zeros(g.shape, dtype=np.int16)
    front = smoothstep(420.0, 160.0, g.d_arc) * smoothstep(25.0, 80.0, g.d_arc)
    out[(front > 0.35) & (g.elevation > -800.0)] = value["stratovolcano"]
    rift = g.ground & ((g.d_rift < 120.0) | (g.d_ridge < 100.0)
                       | (np.maximum(g.igneous, 0.0) > 0.35))
    out[rift] = value["fissure"]
    reach = max(1, int(round(110.0 / g.cell_km)))
    hot = np.zeros(g.shape, dtype=bool)
    geyser = np.zeros(g.shape, dtype=bool)
    for site in sites:
        if site["kind"] in ("shield", "seamount", "guyot", "atoll") or (
                site["kind"] == "caldera" and site.get("setting") == "continental_plume"):
            hot[site["row"], site["col"]] = True
        elif site["kind"] == "geyser":
            geyser[site["row"], site["col"]] = True
    out[_dilate(hot, reach)] = value["shield"]
    out[_dilate(geyser, reach) & g.ground] = value["geyser"]
    return out
