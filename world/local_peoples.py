"""The peoples of a local rebuild: the saved world's, placed again only near the edit.

A local rebuild (world/local_rebuild.py) solves the ground again where an edit
reaches. Its towns, roads and realms used to be placed again over the whole
world, because they hang on numbers taken across the planet: suitability is
scaled by the world's own range of ground and of rivers, ports are the better
half of the shore towns, and realms are seated by rank and grown at a reach
and a wilderness cut measured over every capital. An edit that moved one of
those numbers moved towns and borders on the far side of the planet.

:func:`hold` reads those numbers back from the saved world, with its towns,
roads and realms, and the peoples are placed against them:

* **Towns.** Suitability is scaled as the saved world scaled it, and outside
  the region (the edit's footprint and :data:`MARGIN_CELLS` round it) it is the
  saved suitability. Every hearth, centre and town outside the region keeps
  its saved record; inside it each tier takes back as many sites as it held
  there (:meth:`world.civilization.Civilization._pick_held`). A new site is a
  port by the saved world's cut.
* **Roads.** A road whose two places kept their sites and whose saved path
  stays out of the region is laid on its saved path; the rest are routed.
* **Realms.** Seated on the saved seats, in the saved order, grown at the
  saved reach and cut at the saved wilderness line. Only the realms whose
  towns were placed on other cells take their new borders; every other realm
  keeps its saved ground, cell for cell.
"""

from __future__ import annotations

import os
from typing import Any, Dict, List, Mapping, Optional, Tuple

import numpy as np

from .edit_influence import SETTLEMENT_MARGIN_CELLS, _dilate
from .manifest import read_json

#: Towns this many cells outside the edit's footprint can be placed again: the
#: footprint's own settlement margin (world/edit_influence.py).
MARGIN_CELLS = SETTLEMENT_MARGIN_CELLS


class HeldPeoples:
    """What the saved world's peoples were placed against, and where they stand."""

    def __init__(self, *, region: np.ndarray, suitability: np.ndarray,
                 scale: Mapping[str, Tuple[float, float]], sites: Mapping[str, List[dict]],
                 port_harbour: float, seat_roles: List[str], seat_reach: List[float],
                 wilderness_cut: Optional[float], realm: np.ndarray, realm_growth: np.ndarray,
                 roads: Mapping[Tuple[str, str], Tuple[List[str], np.ndarray]],
                 places: Mapping[str, Tuple[int, int]]):
        self.region = region
        self.suitability = suitability
        self.scale = {key: (float(lo), float(hi)) for key, (lo, hi) in scale.items()}
        self.sites = sites
        self.port_harbour = float(port_harbour)
        self.seat_roles = seat_roles
        self.seat_reach = seat_reach
        self.wilderness_cut = wilderness_cut
        self.realm = realm
        self.realm_growth = realm_growth
        self.roads = roads
        self.places = places
        self.kept_roads = 0
        self.touched_realms: List[int] = []

    def road(self, first: str, first_cell, second: str, second_cell) -> Optional[List[Tuple[int, int]]]:
        """The saved path between two places, where both stand where they stood."""
        saved = self.roads.get(tuple(sorted((str(first), str(second)))))
        if saved is None:
            return None
        if (tuple(self.places.get(str(first)) or ()) != tuple(int(v) for v in first_cell)
                or tuple(self.places.get(str(second)) or ()) != tuple(int(v) for v in second_cell)):
            return None
        ends, path = saved
        self.kept_roads += 1
        cells = path if list(ends) == [str(first), str(second)] else path[::-1]
        return [tuple(cell) for cell in cells.tolist()]

    def seat_records(self, civ: Any) -> Optional[List[dict]]:
        """The saved seats, by the slots their places hold now; None if one is gone."""
        lists = {"C": list(civ.cradles), "s": list(civ.secondary),
                 "t": list(getattr(civ, "towns", None) or [])}
        seats = []
        for role in self.seat_roles:
            rows = lists.get(role[:1]) or []
            index = int(role[1:]) - 1
            if not 0 <= index < len(rows):
                return None
            seats.append(rows[index])
        return seats

    def compose_realms(self, realm: np.ndarray, growth: np.ndarray, civ: Any
                       ) -> Tuple[np.ndarray, np.ndarray]:
        """New borders for the realms whose towns changed; the saved ones elsewhere.

        A realm keeps its saved ground unless one of its towns was placed on
        another cell, or a new town was placed on its ground: then its whole
        territory, as it was and as it is now, is drawn again.
        """
        before = {(int(rec["row"]), int(rec["col"])) for rows in self.sites.values() for rec in rows}
        now = {(int(rec["row"]), int(rec["col"])) for rec in
               list(civ.cradles) + list(civ.secondary) + list(getattr(civ, "towns", None) or [])}
        touched = ({int(self.realm[cell]) for cell in before - now}
                   | {int(realm[cell]) for cell in now - before}) - {-1}
        touched = sorted(touched)
        redrawn = np.isin(self.realm, touched) | np.isin(realm, touched)
        self.touched_realms = touched
        return (np.where(redrawn, realm, self.realm).astype(np.int16),
                np.where(redrawn, growth, self.realm_growth).astype(np.float32))

    def report(self, civ: Any, settle: Any) -> Dict[str, Any]:
        """What was held and what was placed again, for the world's record."""
        everyone = (list(civ.cradles) + list(civ.secondary)
                    + list(getattr(civ, "towns", None) or []))
        region = self.region
        placed = sum(1 for rec in everyone if region[int(rec["row"]), int(rec["col"])])
        return {
            "region_cells": int(region.sum()),
            "margin_cells": MARGIN_CELLS,
            "settlements_kept": len(everyone) - placed,
            "settlements_placed_again": placed,
            "roads_kept": int(self.kept_roads),
            "roads_routed": max(0, len(getattr(settle, "roads", []) or []) - int(self.kept_roads)),
            "realms_redrawn": len(self.touched_realms),
            "realms": int(len(self.seat_roles)),
        }


def _roles(world_dir: str, summary: Mapping[str, Any]) -> Tuple[Dict[str, Tuple[int, int]], List[str]]:
    """Each saved place's cell by id, and the saved realm seats' ids in order."""
    places: Dict[str, Tuple[int, int]] = {}
    for prefix, key in (("C", "cradles"), ("s", "secondary_centres"), ("t", "towns")):
        for index, rec in enumerate(summary.get(key) or [], 1):
            places[f"{prefix}{index}"] = (int(rec["row"]), int(rec["col"]))
    sites = (read_json(os.path.join(world_dir, "name_sites.json"), {}) or {}).get("sites") or {}
    cities = sites.get("cities") or {}
    by_point = {}
    for role, point in cities.items():
        if str(role)[:1] in "st":
            by_point.setdefault(tuple(point), role)
    cradles = len(summary.get("cradles") or [])
    minors = sorted(((int(key[1:]), tuple(point)) for key, point in
                     (sites.get("realm_seats") or {}).items()), key=lambda row: row[0])
    roles = [f"C{index}" for index in range(1, cradles + 1)]
    for number, point in minors:
        if number != len(roles) + 1 or point not in by_point:
            raise ValueError("a saved realm seat is not one of the saved places")
        roles.append(by_point[point])
    return places, roles


def hold(world_dir: str, influence: Any, shape: Tuple[int, int]
         ) -> Tuple[Optional[HeldPeoples], str]:
    """The saved world's peoples, held outside the region; or None and why not."""
    summary = read_json(os.path.join(world_dir, "world_summary.json"), {}) or {}
    scale = summary.get("suitability_scale")
    reach = summary.get("realm_reach") or {}
    if not isinstance(scale, Mapping) or not {"river", "raw"} <= set(scale):
        return None, "the saved world does not record how its ground was scored"
    if reach and "seat_reach" not in reach:
        return None, "the saved world does not record how far its realms reach"
    try:
        places, seat_roles = _roles(world_dir, summary)
    except (KeyError, TypeError, ValueError) as exc:
        return None, f"the saved realm seats cannot be read back ({exc})"
    if reach and len(seat_roles) != len(reach["seat_reach"]):
        return None, "the saved realm seats and their reach disagree"
    with np.load(os.path.join(world_dir, "world_data.npz"), allow_pickle=False) as saved:
        if not {"suitability", "realm", "realm_growth_km"} <= set(saved.files):
            return None, "the saved world has no suitability or realm fields"
        suitability = np.asarray(saved["suitability"], dtype=np.float64)
        realm = np.asarray(saved["realm"], dtype=np.int16)
        growth = np.asarray(saved["realm_growth_km"], dtype=np.float32)
    if suitability.shape != tuple(shape):
        return None, "the saved world is on a different grid"
    transport = read_json(os.path.join(world_dir, "transport_source.json"), {}) or {}
    settled = transport.get("settlement") or {}
    roads = {}
    region = _dilate(np.asarray(influence.masks["ground"], dtype=bool), MARGIN_CELLS)
    for path, ends, drawn in zip(settled.get("roads") or [], settled.get("road_ends") or [],
                                 settled.get("road_drawn") or []):
        cells = np.asarray(path, dtype=int).reshape(-1, 2)
        if drawn or len(ends) != 2 or not len(cells):
            continue
        if region[cells[:, 0], cells[:, 1]].any():
            continue
        roads[tuple(sorted(str(end) for end in ends))] = ([str(end) for end in ends], cells)
    sites = {"cradles": list(summary.get("cradles") or []),
             "secondary": list(summary.get("secondary_centres") or []),
             "towns": list(summary.get("towns") or [])}
    harbours = [float(rec.get("harbour") or 0.0) for rows in sites.values() for rec in rows
                if rec.get("port")]
    return HeldPeoples(
        region=region, suitability=suitability, scale=scale, sites=sites,
        port_harbour=min(harbours) if harbours else float("inf"),
        seat_roles=seat_roles, seat_reach=[float(value) for value in reach.get("seat_reach") or []],
        wilderness_cut=reach.get("wilderness_cut"), realm=realm, realm_growth=growth,
        roads=roads, places=places), ""
