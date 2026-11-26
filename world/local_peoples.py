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
* **Roads.** A place that kept its site outside the region keeps the roads
  it had, to the same places (:meth:`HeldPeoples.road_pairs`). A road
  whose two places kept their sites and whose saved path stays out of the
  region is laid on its saved path, at its saved class (:meth:`HeldPeoples.hold_classes`);
  the rest are routed.
* **Realms.** Seated on the saved seats, in the saved order, grown at the
  saved reach and cut at the saved wilderness line. Only the realms whose
  towns were placed on other cells take their new borders, and only inside
  the region and away from the borders of the realms kept; every other
  realm, and every cell outside the region, keeps its saved ground.
* **Sea lanes.** A generated lane whose two harbours kept their sites, and
  whose saved course stays out of the region, is the saved lane; the lanes
  the network lays now are taken only where they reach the region.
* **Numbers.** Roads and sea lanes are numbered by their place in the list
  (``road_12``, the lore's ``trade_road_12``): each keeps its saved number,
  and a new one takes a number one that is gone left free (:func:`slots`).
* **Tongues.** Every hearth keeps the family it spoke (:meth:`HeldPeoples.languages`):
  the language regions are drawn over the whole world, and one hearth sited
  again in another region renumbered the regions' families after it.
* **Places of power.** Placed again from their saved draws
  (``impossible_layer`` in the summary, world/fantasy.py); only those sited
  inside the region are sited again.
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


def slots(saved: List[Any], keys: List[Any]) -> List[int]:
    """The order that keeps each key at its saved position: ``order[slot]`` is
    the index into ``keys`` that goes there.

    A key that was at a saved position inside the new list's length stays
    there; the rest, in their own order, fill the positions left free, so
    only a new key (or one whose number fell past the new list's end) takes a
    number another key had.
    """
    saved_at: Dict[Any, int] = {}
    for position, key in enumerate(saved):
        saved_at.setdefault(key, position)
    order: List[Optional[int]] = [None] * len(keys)
    rest = []
    for index, key in enumerate(keys):
        slot = saved_at.get(key)
        if slot is not None and slot < len(keys) and order[slot] is None:
            order[slot] = index
        else:
            rest.append(index)
    free = [slot for slot, index in enumerate(order) if index is None]
    for slot, index in zip(free, rest):
        order[slot] = index
    return [int(index) for index in order]


class HeldPeoples:
    """What the saved world's peoples were placed against, and where they stand."""

    def __init__(self, *, region: np.ndarray, suitability: np.ndarray,
                 scale: Mapping[str, Tuple[float, float]], sites: Mapping[str, List[dict]],
                 port_harbour: float, seat_roles: List[str], seat_reach: List[float],
                 wilderness_cut: Optional[float], realm: np.ndarray, realm_growth: np.ndarray,
                 roads: Mapping[Tuple[str, str], Tuple[List[str], np.ndarray, Optional[str]]],
                 places: Mapping[str, Tuple[int, int]],
                 road_order: List[Tuple[str, str]] = (),
                 sea_lanes: Optional[List[Tuple[List[str], np.ndarray, Any]]] = None,
                 fantasy_layout: Optional[Mapping[str, Any]] = None,
                 language_intent: Optional[Mapping[str, Any]] = None):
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
        self.road_order = list(road_order)
        self.sea_lanes = None if sea_lanes is None else list(sea_lanes)
        self.fantasy_layout = fantasy_layout
        self.language_intent = dict(language_intent or {})
        self.kept_roads = 0
        self.kept_road_keys: set = set()
        self.kept_lanes = 0
        self.resited_places: Optional[List[str]] = None
        self.touched_realms: List[int] = []

    def road(self, first: str, first_cell, second: str, second_cell) -> Optional[List[Tuple[int, int]]]:
        """The saved path between two places, where both stand where they stood."""
        key = tuple(sorted((str(first), str(second))))
        saved = self.roads.get(key)
        if saved is None:
            return None
        if (tuple(self.places.get(str(first)) or ()) != tuple(int(v) for v in first_cell)
                or tuple(self.places.get(str(second)) or ()) != tuple(int(v) for v in second_cell)):
            return None
        ends, path = saved[0], saved[1]
        self.kept_roads += 1
        self.kept_road_keys.add(key)
        cells = path if list(ends) == [str(first), str(second)] else path[::-1]
        return [tuple(cell) for cell in cells.tolist()]

    def road_pairs(self, pairs: List[Tuple[int, int]], roles: List[str], cells: List[Tuple[int, int]],
                   removed: Any = (), *, vectors: Optional[np.ndarray] = None,
                   radius_km: float = 0.0, max_link_km: float = float("inf")
                   ) -> List[Tuple[int, int]]:
        """The places the roads join: the saved world's at every place away from the region.

        Which places a road joins is decided over the whole network (each
        place's nearest neighbours, every group joined to the next), so a
        town placed again inside the region took a link from a place outside
        it: the road between two places outside went, or a new one reached a
        capital outside and its realm's lore counted another route. A place
        that stands where it stood outside the region keeps the roads it had,
        to the same places (one to a town placed again is routed again, if
        that town is still within a road's reach); a link the network finds
        now at such a place is taken only where nothing else joins its two
        ends. Roads between places inside the region are the network's.
        """
        index = {str(role): position for position, role in enumerate(roles)}
        region = self.region

        def stood(position: int) -> bool:
            cell = tuple(int(v) for v in cells[position])
            return tuple(self.places.get(str(roles[position])) or ()) == cell and not region[cell]

        def within_reach(a: int, b: int) -> bool:
            if vectors is None:
                return True
            dot = float(np.clip(np.dot(vectors[a], vectors[b]), -1.0, 1.0))
            return float(np.arccos(dot)) * float(radius_km) <= float(max_link_km)

        denied = {tuple(sorted(pair)) for pair in removed}
        saved = []
        for ends in self.road_order:
            if len(ends) != 2 or ends[0] not in index or ends[1] not in index:
                continue
            pair = tuple(sorted((index[ends[0]], index[ends[1]])))
            if (pair[0] != pair[1] and pair not in denied and (stood(pair[0]) or stood(pair[1]))
                    and (stood(pair[0]) and stood(pair[1]) or within_reach(*pair))):
                saved.append(pair)
        saved_set = set(saved)
        kept, drift = [], []
        for pair in pairs:
            pair = tuple(sorted(pair))
            if pair in saved_set:
                continue
            (drift if stood(pair[0]) or stood(pair[1]) else kept).append(pair)
        out = kept + saved
        parent = list(range(len(roles)))

        def root(a: int) -> int:
            while parent[a] != a:
                parent[a] = parent[parent[a]]
                a = parent[a]
            return a

        for a, b in out:
            parent[max(root(a), root(b))] = min(root(a), root(b))
        for a, b in drift:
            if root(a) != root(b):
                parent[max(root(a), root(b))] = min(root(a), root(b))
                out.append((a, b))
        return sorted(set(out))

    def hold_classes(self, settle: Any) -> None:
        """Each road laid on its saved path keeps its saved class.

        A road's class is its rank by traffic over the whole network
        (world/road_network.py ``ranks_by_traffic``), so the roads routed
        again round an edit moved the line between trunk and spur somewhere
        else in the world: a road on another continent became a spur, and
        every atlas plate it crossed was drawn again.
        """
        for index, ends in enumerate(settle.road_ends):
            key = tuple(sorted(str(end) for end in ends))
            saved = self.roads.get(key)
            if key in self.kept_road_keys and saved is not None and saved[2] is not None:
                settle.road_class[index] = saved[2]

    def number_roads(self, settle: Any) -> None:
        """The generated roads in their saved numbers (see :func:`slots`)."""
        keys = [tuple(sorted(str(end) for end in ends)) for ends in settle.road_ends]
        order = slots(self.road_order, keys)
        for name in ("roads", "road_ends", "road_class"):
            rows = list(getattr(settle, name))
            setattr(settle, name, [rows[index] for index in order])

    def hold_sea_lanes(self, settle: Any, civ: Any) -> None:
        """The saved generated lanes away from the region, the new ones that reach it.

        A saved lane is kept when its two harbours stand where they stood,
        neither inside the region, its course stays out of the region and the
        author has not edited it. A lane laid now is taken when it ends inside
        the region, crosses it, joins a harbour that moved or carries an edit;
        one laid now between two harbours away from the region that the saved
        world did not have is the network's drift and is left out. Each lane
        keeps its saved number.
        """
        if self.sea_lanes is None:
            return
        region = self.region
        records = {f"{prefix}{index}": rec for prefix, rows in
                   (("C", civ.cradles), ("s", civ.secondary),
                    ("t", getattr(civ, "towns", None) or []))
                   for index, rec in enumerate(rows, 1)}

        def cell(role):
            rec = records.get(str(role))
            return None if rec is None else (int(rec["row"]), int(rec["col"]))

        def away(ends, path):
            cells = np.asarray(path, dtype=int).reshape(-1, 2)
            if len(cells) and region[cells[:, 0], cells[:, 1]].any():
                return False
            if settle._route_change("sea_lane", ends[0], ends[1]) is not None:
                return False
            return all(cell(end) is not None and not region[cell(end)] for end in ends)

        # A lane laid now through one of the author's canals (world/canals.py)
        # takes the place of the saved lane between the same harbours, however
        # far round that one sailed from the edit: it is the way ships go now.
        canal = getattr(settle, "canal_mask", None)
        through = set()
        if canal is not None:
            for path, ends in zip(settle.sea_lanes, settle.sea_lane_roles):
                cells = np.asarray(path, dtype=int).reshape(-1, 2)
                if len(cells) and canal[cells[:, 0], cells[:, 1]].any():
                    through.add(tuple(sorted(ends)))
        kept, kept_keys = [], set()
        for ends, path, access in self.sea_lanes:
            if tuple(sorted(ends)) in through:
                continue
            if not away(ends, path) or any(
                    tuple(self.places.get(str(end)) or ()) != cell(end) for end in ends):
                continue
            first, second = (records[str(end)] for end in ends)
            g = settle.g
            km = float(np.arccos(np.clip(np.dot(g.xyz[cell(ends[0])], g.xyz[cell(ends[1])]),
                                         -1, 1)) * g.radius_km)
            kept.append((np.asarray(path, dtype=int), access, list(ends), (first, second, km)))
            kept_keys.add(tuple(sorted(ends)))
        laid = [(path, access, list(ends), record) for path, access, ends, record in
                zip(settle.sea_lanes, settle.sea_lane_access, settle.sea_lane_roles,
                    settle.sea_lane_ends)
                if tuple(sorted(ends)) not in kept_keys
                and (not away(ends, path) or tuple(sorted(ends)) in through)]
        lanes = kept + laid
        order = slots([tuple(sorted(ends)) for ends, _path, _access in self.sea_lanes],
                      [tuple(sorted(lane[2])) for lane in lanes])
        lanes = [lanes[index] for index in order]
        settle.sea_lanes = [lane[0] for lane in lanes]
        settle.sea_lane_access = [lane[1] for lane in lanes]
        settle.sea_lane_roles = [lane[2] for lane in lanes]
        settle.sea_lane_ends = [lane[3] for lane in lanes]
        self.kept_lanes = len(kept)

    def languages(self) -> Dict[str, Any]:
        """The saved tongue of every hearth, for :class:`world.names.NameForge`,
        with the saved families as ``"selected"``.

        A hearth sited again inside the region keeps its people's tongue as it
        keeps its number: given the tongue of the language region it lands in,
        the family it spoke could go unspoken, and every name in it, near the
        edit or not, would be drawn again. A hearth whose tongue the author
        asked for is given it as always.
        """
        held: Dict[str, Any] = {}
        for row in self.language_intent.get("assignments") or []:
            hearth = str(row.get("hearth_id") or "")
            if hearth and not row.get("requested_family"):
                held[hearth] = {key: row.get(key) for key in
                                ("family", "loan_from", "inherited_geographically")}
        if held:
            held["selected"] = list(self.language_intent.get("selected_families") or [])
        # A realm seated on a town or centre placed again keeps its tongue
        # too: its name is drawn in the tongue spoken at its seat, and one
        # sited again near another hearth renamed the realm, however far it
        # stood from the edit.
        seats = {f"C{owner}": self.places[role] for owner, role in enumerate(self.seat_roles, 1)
                 if not str(role).startswith("C") and role in self.places}
        if seats:
            held["realm_seats"] = seats
        return held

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
        another cell, or a new town was placed on its ground: then its
        territory inside the region, as it was and as it is now, is drawn
        again. Outside the region, and along the borders of every realm kept
        as it was, the ground keeps its saved realm: a realm redrawn from a
        seat placed again otherwise grew across the region's edge, or up to a
        realm the edit never reached, and that realm read new neighbours.
        """
        before = {(int(rec["row"]), int(rec["col"])) for rows in self.sites.values() for rec in rows}
        now = {(int(rec["row"]), int(rec["col"])) for rec in
               list(civ.cradles) + list(civ.secondary) + list(getattr(civ, "towns", None) or [])}
        left = {int(self.realm[cell]) for cell in before - now} - {-1}
        placed = sorted(now - before)
        touched = left | {int(realm[cell]) for cell in placed} | {int(self.realm[cell]) for cell in placed}
        touched -= {-1}
        # The realms redrawn are the ones a town left and the ones the towns
        # placed again stand in once redrawn; which ground a redrawn realm
        # may take depends on which realms are kept, so the two are settled
        # together.
        for _ in range(len(self.seat_roles) + 2):
            out, reach = self._redraw(realm, growth, sorted(touched))
            settled = (left | {int(out[cell]) for cell in placed}) - {-1}
            if settled == touched:
                break
            touched = settled
        self.touched_realms = sorted(touched)
        return out, reach

    def _redraw(self, realm: np.ndarray, growth: np.ndarray, touched: List[int]
                ) -> Tuple[np.ndarray, np.ndarray]:
        """The saved realms with ``touched`` drawn again inside the region."""
        open_ground = self.region & (np.isin(self.realm, touched) | np.isin(realm, touched))
        # Ground that shares an edge with a realm kept as it was keeps its
        # saved realm, so that realm's borders, its neighbours and the lore
        # read off them stand as they were; and a kept realm takes none of
        # the redrawn ground (it is left unclaimed), so it keeps its own.
        kept = (self.realm >= 0) & ~np.isin(self.realm, touched)
        beside = np.roll(kept, 1, axis=1) | np.roll(kept, -1, axis=1)
        beside[1:] |= kept[:-1]
        beside[:-1] |= kept[1:]
        open_ground &= ~beside
        takes = open_ground & np.isin(realm, touched)
        cleared = open_ground & ~takes
        out = np.where(takes, realm, np.where(cleared, -1, self.realm))
        reach = np.where(takes, growth, np.where(cleared, -1.0, self.realm_growth))
        return out.astype(np.int16), reach.astype(np.float32)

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
            "sea_lanes_kept": int(self.kept_lanes),
            "sea_lanes_laid": max(0, sum(1 for key in getattr(settle, "sea_lane_drawn", []) or []
                                         if not key) - int(self.kept_lanes)),
            "places_of_power_sited_again": (None if self.resited_places is None
                                            else list(self.resited_places)),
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
    roads, road_order = {}, []
    region = _dilate(np.asarray(influence.masks["ground"], dtype=bool), MARGIN_CELLS)
    classes = list(settled.get("road_class") or [])
    for number, (path, ends, drawn) in enumerate(zip(
            settled.get("roads") or [], settled.get("road_ends") or [],
            settled.get("road_drawn") or [])):
        cells = np.asarray(path, dtype=int).reshape(-1, 2)
        if drawn or len(ends) != 2 or not len(cells):
            continue
        road_order.append(tuple(sorted(str(end) for end in ends)))
        if region[cells[:, 0], cells[:, 1]].any():
            continue
        roads[tuple(sorted(str(end) for end in ends))] = (
            [str(end) for end in ends], cells, classes[number] if number < len(classes) else None)
    # The generated lanes, in their saved order; drawn ones are laid as drawn.
    lanes = [([str(end) for end in ends], np.asarray(path, dtype=int).reshape(-1, 2),
              list(access) if access is not None else None)
             for path, ends, drawn, access in zip(
                 settled.get("sea_lanes") or [], settled.get("sea_lane_roles") or [],
                 settled.get("sea_lane_drawn") or [], settled.get("sea_lane_access") or [])
             if not drawn and len(ends) == 2 and len(path)]
    if "sea_lanes" not in settled:
        lanes = None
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
        roads=roads, places=places, road_order=road_order, sea_lanes=lanes,
        fantasy_layout=summary.get("impossible_layer") or None,
        language_intent=(read_json(os.path.join(world_dir, "world_names.generated.json"), {})
                         or {}).get("language_intent")), ""
