"""Built ground's drains: culverts, drain capacity and urban losses.

A described region read as built ground (world/region_briefs.py, "my
manmade city, all stone") is sealed: its rain and melt go to drains
(sealed runoff model 1, world/hydrology.py) and a river that reaches it runs
on beneath the streets. This module says what those drains do.

- **Culverts.** A river reaching built ground keeps its course through it on
  the routing graph: the reach above the town is linked across the culverted
  cells to the reach below it, the river's next lake, or the sea, as a lake
  links the reaches either side of it. The culverted cells carry the river's
  whole discharge (the routing is not changed) but are not drawn: maps lift
  the pen over the streets.
- **Drain capacity.** Each built area (a connected patch of built ground) has
  drains sized by the rational method for a design storm over its own area,
  ``Q = C i A``. The largest flow any of its drains carries in its wettest
  season, the river in its culverts included, is set against that. Water
  beyond it is recorded as overflow, the town's flooding risk; it stays in the
  channel: no cell is drowned and no discharge changes.
- **Urban losses.** A fixed share of the liquid reaching built ground never
  reaches its drains: wetting and puddle storage that dries after each storm,
  and leakage from the pipes into the ground. ``C = 1 - URBAN_LOSS_FRACTION``
  is the same runoff coefficient the capacity uses.

Seasonal flows are season means, not storm peaks, so overflow here means the
drains cannot carry even the wettest season's average flow: a lower bound on
flooding, not a flood forecast. Evidence:
docs/scientific-evidence/built-ground-drains-2026-10-15/README.md.
"""
from __future__ import annotations

from typing import Any, Dict, List

import numpy as np

MODEL_VERSION = 1

#: Share of the liquid on built ground lost before the drains: surface wetting
#: and depression storage that evaporates after each storm, and exfiltration
#: from leaking pipes. Rational-method runoff coefficients for paved and roofed
#: ground are 0.70-0.95 (ASCE & WEF 1992, Design and Construction of Urban
#: Stormwater Management Systems; Chow, Maidment & Mays 1988, Applied
#: Hydrology, table 15.1.1), so 5-30% is lost; 10% is a stone city's middle.
URBAN_LOSS_FRACTION = 0.10

#: The rainfall intensity a town's storm drains are built to carry over their
#: whole area: a 2-10 year storm of an hour or so in a temperate climate is
#: 15-50 mm/h (e.g. UK Sewers for Adoption design storms; NOAA Atlas 14
#: one-hour depths at mid-latitudes).
DESIGN_STORM_MM_H = 25.0


def drain_capacity_m3s(area_km2: float) -> float:
    """Rational-method capacity ``C i A`` of drains under ``area_km2`` of built ground."""
    return ((1. - URBAN_LOSS_FRACTION) * DESIGN_STORM_MM_H / 1000. / 3600.
            * float(area_km2) * 1e6)


def _areas(sealed: np.ndarray) -> List[np.ndarray]:
    """Connected patches of built ground (eight neighbours, longitude wraps),
    each as its flat cell indices in ascending order, largest first."""
    h, w = sealed.shape
    flat = sealed.reshape(-1)
    seen = np.zeros(flat.size, dtype=bool)
    out = []
    for start in np.flatnonzero(flat):
        if seen[start]:
            continue
        seen[start] = True
        stack, cells = [int(start)], []
        while stack:
            cell = stack.pop()
            cells.append(cell)
            row, col = divmod(cell, w)
            for dr in (-1, 0, 1):
                r = row + dr
                if not 0 <= r < h:
                    continue
                for dc in (-1, 0, 1):
                    other = r * w + (col + dc) % w
                    if flat[other] and not seen[other]:
                        seen[other] = True
                        stack.append(other)
        out.append(np.asarray(sorted(cells), dtype=np.int64))
    out.sort(key=lambda cells: (-cells.size, int(cells[0])))
    return out


def link_culverts(hydrology, reaches: List[Dict[str, Any]], river: np.ndarray,
                  downstream: np.ndarray) -> List[Dict[str, Any]]:
    """Culverts carrying rivers under built ground, linked into the reach graph.

    A reach that stops at the edge of built ground (its next receiver is
    sealed) is followed down the channel receivers through the sealed cells
    to where its water comes out: a reach (its start, or part-way along it),
    a lake, the sea, or a closed sink. The reach above gets
    ``culvert`` and, where a reach receives the water, ``culvert_outlet_reach``;
    that reach lists it in ``culvert_inflow_reaches``.

    A river drawn for only one cell above built ground (it begins, or leaves
    a lake, right above the town) forms no reach: a reach needs two cells.
    Its water still runs under the town, so it gets a culvert too, after
    the others, with ``inlet_reach`` -1 and its ``inlet_cell``; the town
    names the river the culvert comes out into.

    A lake whose outflow runs straight into built ground (the town stands at
    its outlet) has no reach between them either: the channel stops at the
    shore and its outflow is never drawn. Its water runs under the town as
    well, so it gets a culvert last of all, with ``inlet_lake`` and the
    lake-shore ``inlet_cell``; the town names the river that runs through
    the lake.

    Tributaries that enter built ground by the same cell, or meet at a
    junction right above it, share one culvert: its ``inlet_reaches`` lists
    them all, ``inlet_reach`` is the one bringing the most water and
    ``inflow_m3s`` is all they bring (``inlet_reaches`` is empty where no
    reach leads in).
    """
    sealed = getattr(hydrology, "sealed", None)
    if getattr(hydrology, "sealed_runoff_schema", None) != 1 or sealed is None:
        return []
    sealed = np.asarray(sealed, dtype=bool).reshape(-1)
    land = np.asarray(hydrology.land, dtype=bool).reshape(-1)
    sea = ~np.asarray(getattr(hydrology, "routing_land", hydrology.land), dtype=bool).reshape(-1)
    water = np.asarray(getattr(hydrology, "water", np.zeros(hydrology.land.shape)),
                       dtype=bool).reshape(-1)
    lake_id = np.asarray(getattr(hydrology, "lake_id", np.full(hydrology.land.shape, -1)),
                         dtype=np.int64).reshape(-1)
    downstream = np.asarray(downstream, dtype=np.int64).reshape(-1)
    river = np.asarray(river, dtype=bool).reshape(-1)
    q = np.asarray(getattr(hydrology, "discharge_mean_m3s", np.zeros(hydrology.land.shape)),
                   dtype=float).reshape(-1)
    step_km = np.asarray(hydrology.channel_step_km, dtype=float).reshape(-1)
    starts: Dict[int, int] = {}
    interior: Dict[int, int] = {}
    for reach in reaches:
        starts.setdefault(int(reach["start"]), int(reach["id"]))
        for cell in np.asarray(reach["path"])[1:]:
            interior.setdefault(int(cell), int(reach["id"]))

    culverts = []
    inlets = [(reach, int(reach["end"])) for reach in reaches]
    drawn = set(starts) | set(interior)
    inlets += [(None, int(cell)) for cell in np.flatnonzero(river & ~sealed & (downstream >= 0))
               if int(cell) not in drawn and sealed[downstream[cell]]]
    # A lake's outflow, followed from the shore over ground too small to draw
    # a channel on, to the town it runs into.
    lakes = {}
    for node in sorted(getattr(hydrology, "lake_nodes", None) or [], key=lambda node: int(node.id)):
        shore, cursor, seen = int(node.spill_cell), int(node.outlet_cell), set()
        while 0 <= cursor and land[cursor] and not sealed[cursor] and not water[cursor] \
                and not river[cursor] and cursor not in seen:
            seen.add(cursor)
            shore, cursor = cursor, int(downstream[cursor])
        if 0 <= shore and 0 <= cursor and sealed[cursor] and int(downstream[shore]) == cursor:
            lakes[len(inlets)] = int(node.id)
            inlets.append((None, shore))
    # One culvert per cell the water enters built ground by: tributaries
    # meeting there, or at the junction right above it, run under the town
    # as one river.
    entering: Dict[int, Dict[str, Any]] = {}
    ends: Dict[int, set] = {}
    for index, (reach, end) in enumerate(inlets):
        cursor = int(downstream[end])
        if cursor < 0 or not sealed[cursor]:
            continue
        shared = entering.get(cursor)
        if shared is not None:
            # Water arriving by another cell adds to the culvert's inflow; a
            # second tributary ending at the same junction was already in it.
            if end not in ends[shared["id"]]:
                ends[shared["id"]].add(end)
                shared["inflow_m3s"] += float(q[end])
            if reach is not None:
                _join_culvert(shared, reach, reaches, q)
            continue
        entry = cursor
        cells, seen = [], set()
        while 0 <= cursor and sealed[cursor] and land[cursor] and not water[cursor] \
                and cursor not in seen:
            seen.add(cursor)
            cells.append(cursor)
            cursor = int(downstream[cursor])
        if not cells:
            continue
        record = {"id": len(culverts), "inlet_reach": -1 if reach is None else int(reach["id"]),
                  "inlet_reaches": [] if reach is None else [int(reach["id"])],
                  "cells": cells, "outlet_kind": "sink", "outlet_reach": -1, "outlet_lake": -1,
                  "length_km": float(step_km[cells].sum()),
                  "inflow_m3s": float(q[end]), "outflow_m3s": float(q[cells[-1]])}
        # Below the town the water may run a few cells before it gathers into
        # a drawn channel again; it is followed there as a lake's outflow is.
        for _ in range(downstream.size):
            if cursor < 0 or cursor in seen:
                break
            if sea[cursor]:
                record["outlet_kind"] = "sea"
                break
            if water[cursor]:
                record["outlet_kind"] = "lake"
                record["outlet_lake"] = int(lake_id[cursor])
                break
            if river[cursor] and (cursor in starts or cursor in interior):
                record["outlet_kind"] = "reach"
                record["outlet_reach"] = starts.get(cursor, interior.get(cursor))
                break
            seen.add(cursor)
            cursor = int(downstream[cursor])
        entering[entry], ends[record["id"]] = record, {end}
        culverts.append(record)
        if reach is None:
            record["inlet_cell"] = end
            if index in lakes:
                record["inlet_lake"] = lakes[index]
            continue
        _link_reach(record, reach, reaches)
    return culverts


def _link_reach(record: Dict[str, Any], reach: Dict[str, Any],
                reaches: List[Dict[str, Any]]) -> None:
    """Link a reach above built ground to its culvert and the reach below."""
    reach["culvert"] = record["id"]
    if record["outlet_reach"] >= 0 and record["outlet_reach"] != int(reach["id"]):
        reach["culvert_outlet_reach"] = int(record["outlet_reach"])
        below = reaches[record["outlet_reach"]]
        below.setdefault("culvert_inflow_reaches", []).append(int(reach["id"]))


def _join_culvert(record: Dict[str, Any], reach: Dict[str, Any],
                  reaches: List[Dict[str, Any]], q: np.ndarray) -> None:
    """A further tributary entering built ground where a culvert already
    does: listed on that culvert, whose ``inlet_reach`` is whichever
    tributary brings the most water."""
    def arriving(reach_id: int) -> float:
        path = np.asarray(reaches[reach_id]["path"])
        return float(q[int(path[-2])])
    _link_reach(record, reach, reaches)
    record["inlet_reaches"] = sorted(record["inlet_reaches"] + [int(reach["id"])])
    record["inlet_reach"] = max(record["inlet_reaches"], key=lambda rid: (arriving(rid), -rid))


def drain_report(hydrology, culverts: List[Dict[str, Any]], reaches: List[Dict[str, Any]],
                 river: np.ndarray, downstream: np.ndarray) -> Dict[str, Any] | None:
    """Each built area's drains: capacity, wettest-season load, overflow and losses.

    A river's water follows its channel (``downstream``, the channel
    receivers), so the rivers that reach a town's drains are those whose
    channel runs into it, and a delta's trunk whose arm does so carries the
    arm's share there. ``inflow_reaches`` are the reaches with a cell whose
    channel or delta arm enters the area, culverted or not;
    ``mean_load_m3s`` is the largest mean flow any of its drains carries.
    """
    sealed = getattr(hydrology, "sealed", None)
    if getattr(hydrology, "sealed_runoff_schema", None) != 1 or sealed is None:
        return None
    sealed = np.asarray(sealed, dtype=bool)
    shape = sealed.shape
    cell_area = np.broadcast_to(np.asarray(hydrology.g.cell_area_km2, dtype=float), shape).reshape(-1)
    names = [str(name) for name in hydrology.discharge_season_names]
    weights = np.maximum(np.asarray(hydrology.discharge_season_weights, dtype=float), 1e-6)
    cfg = hydrology.cfg
    seconds_year = float(cfg.year_length_days) * float(cfg.day_length_hours) * 3600.
    seasonal = np.asarray(hydrology.discharge_seasonal_m3yr, dtype=float).reshape(len(names), -1)
    rates = seasonal / (seconds_year * weights[:, None])
    runoff = np.asarray(hydrology.runoff_annual_mm, dtype=float).reshape(-1)
    loss = np.asarray(hydrology.sealed_urban_loss_mm_yr, dtype=float).reshape(-1)
    q = np.asarray(hydrology.discharge_mean_m3s, dtype=float).reshape(-1)
    river = np.asarray(river, dtype=bool).reshape(-1)
    flat_sealed = sealed.reshape(-1)
    reach_of: Dict[int, List[int]] = {}
    for reach in reaches:
        for cell in np.asarray(reach["path"]):
            reach_of.setdefault(int(cell), []).append(int(reach["id"]))
    # Drawn river cells whose channel, or delta arm, runs into built ground,
    # by receiving cell.
    downstream = np.asarray(downstream, dtype=np.int64).reshape(-1)
    arms = [(int(arm["cells"][0]), int(arm["cells"][1]))
            for arm in (getattr(hydrology, "delta_routing", None) or {}).get("arms") or []
            if not arm.get("trunk") and len(arm.get("cells") or ()) > 1]
    source = np.flatnonzero(river & ~flat_sealed & (downstream >= 0))
    source = source[flat_sealed[downstream[source]]]
    entering: Dict[int, List[int]] = {}
    for cell, target in [(int(cell), int(downstream[cell])) for cell in source] + arms:
        if river[cell] and not flat_sealed[cell] and 0 <= target < flat_sealed.size and flat_sealed[target]:
            entering.setdefault(target, []).append(cell)
    culvert_area: Dict[int, List[int]] = {}
    areas = []
    for number, cells in enumerate(_areas(sealed)):
        members = set(int(cell) for cell in cells)
        area_km2 = float(cell_area[cells].sum())
        capacity = drain_capacity_m3s(area_km2)
        # The largest flow any drain or culvert in the area carries, season by
        # season: the trunk the rest of the town's water joins.
        load = rates[:, cells].max(axis=1)
        wettest = int(np.argmax(load))
        over = np.maximum(load - capacity, 0.)
        ids = [int(c["id"]) for c in culverts if c["cells"] and int(c["cells"][0]) in members]
        inflow_reaches = sorted({reach for cell in cells for source in entering.get(int(cell), ())
                                 for reach in reach_of.get(source, ())})
        for culvert in ids:
            culvert_area.setdefault(culvert, []).append(number)
        areas.append({
            "id": number,
            "cells": [int(cell) for cell in cells],
            "area_km2": area_km2,
            "capacity_m3s": capacity,
            "season_load_m3s": [float(value) for value in load],
            "wettest_season": names[wettest],
            "wettest_load_m3s": float(load[wettest]),
            "overflow_m3s": float(over[wettest]),
            "overflow_m3": float(over[wettest] * seconds_year * weights[wettest]),
            "overflow_seasons": [names[index] for index in np.flatnonzero(over > 0.)],
            "runoff_m3yr": float((runoff[cells] * cell_area[cells] * 1000.).sum()),
            "urban_loss_m3yr": float((loss[cells] * cell_area[cells] * 1000.).sum()),
            "culverts": ids,
            "inflow_reaches": inflow_reaches,
            "mean_load_m3s": float(q[cells].max()),
        })
    for culvert in culverts:
        culvert["area"] = (culvert_area.get(int(culvert["id"])) or [-1])[0]
    return {
        "model_version": MODEL_VERSION,
        "design_storm_mm_h": DESIGN_STORM_MM_H,
        "urban_loss_fraction": URBAN_LOSS_FRACTION,
        "season_names": names,
        "areas": areas,
        "culverts": culverts,
        "scope": ("Rational-method drains (C i A, C = 1 - urban loss fraction) set against the largest "
                  "season-mean flow any drain or culvert of a built area carries; overflow is recorded as "
                  "flooding risk and stays in the channel. Season means, not storm peaks: a lower bound on "
                  "flooding, not a forecast. Urban losses are a fixed share of the liquid on built ground."),
    }


def summary_records(hydrology, river_numbers: Dict[int, int]) -> List[Dict[str, Any]]:
    """Each built area as the world summary keeps it, for the gazetteer and
    the worldbook: its cells, drains and the numbered rivers (``R<n>``) its
    culverts carry. ``river_numbers`` maps a course's place in
    ``river_courses`` to its number (world/river_courses.course_numbers)."""
    drains = getattr(hydrology, "built_ground_drains", None)
    if not drains:
        return []
    reaches = {int(reach["id"]): reach for reach in getattr(hydrology, "river_reaches", None) or []}
    culverts = {int(row["id"]): row for row in drains["culverts"]}
    # The river a lake's outflow continues: the course that runs through it.
    from .river_courses import river_courses
    through = {int(lake): place for place, course in enumerate(river_courses(hydrology))
               for lake in course.get("through_lakes") or ()}
    out = []
    def number(reach_id):
        found = river_numbers.get(int(reaches.get(int(reach_id), {}).get("course", -1)))
        return None if found is None else f"R{found}"
    for area in drains["areas"]:
        rivers, length = [], 0.
        for culvert in (culverts[value] for value in area["culverts"]):
            length = max(length, float(culvert["length_km"]))
            # A river drawn for one cell above the town is named for the
            # reach its culvert comes out into, a lake's outflow for the river
            # that runs through the lake.
            inlet = int(culvert["inlet_reach"])
            key = None
            if "inlet_lake" in culvert:
                found = river_numbers.get(through.get(int(culvert["inlet_lake"]), -1))
                key = None if found is None else f"R{found}"
            if key is None:
                key = number(inlet if inlet >= 0 else culvert["outlet_reach"])
            # Tributaries meeting above the town run under it in one culvert,
            # each named; the one bringing the most water first.
            keys = [key] + [number(value) for value in culvert.get("inlet_reaches") or ()
                            if int(value) != inlet]
            for key in keys:
                if key is not None and key not in rivers:
                    rivers.append(key)
        # Rivers that send some of their water through its drains without
        # running under it: a delta's trunk whose arm enters the town.
        through = []
        for reach_id in area["inflow_reaches"]:
            key = number(reach_id)
            if key is not None and key not in rivers and key not in through:
                through.append(key)
        out.append({
            "id": int(area["id"]), "cells": list(area["cells"]),
            "area_km2": round(float(area["area_km2"]), 3),
            "capacity_m3s": round(float(area["capacity_m3s"]), 3),
            "wettest_season": area["wettest_season"],
            "wettest_load_m3s": round(float(area["wettest_load_m3s"]), 3),
            "overflow_m3s": round(float(area["overflow_m3s"]), 3),
            "overflow_seasons": list(area["overflow_seasons"]),
            "urban_loss_m3yr": round(float(area["urban_loss_m3yr"]), 1),
            "culverts": len(area["culverts"]),
            "culvert_km": round(length, 1),
            "rivers": rivers,
            "drained_rivers": through,
            "mean_load_m3s": round(float(area["mean_load_m3s"]), 3),
        })
    return out
