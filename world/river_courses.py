"""Named rivers that run through lakes: one course from source to end.

A traced river (``Hydrology.rivers``) ends where its channel meets standing
water, the sea or a closed hollow. A river that runs into a lake and out of
it again was therefore two rivers with two names, and the one below the lake
measured its length from the outlet: on the default world R2 read "174 km"
while its water had run thousands of kilometres, and seven of the twenty
"largest rivers" ended on a lake shore inside a bigger river's basin.

A *course* joins them the way a map does. Its main stem is followed upstream
from where it ends, at each confluence along the channel carrying the larger
catchment (the channel tree's area, which runs through lakes), and through
an open lake to the inflow carrying the most: a traced river met that way is
the course's upper reach, under the course's name. A river that feeds a lake
off the main stem stays a river of its own, ending in that lake, a tributary
of the course that drains it. A course ends at the sea, in a lake that does
not overflow, or in a closed hollow; where a lake overflows straight to the
sea with no traced river below it, the course runs on through the lake to
the sea.

Its length is the longest path from any of its own sources to where it
ends, crossing each of its lakes in a straight line from where the water
enters to the outlet: the traced rivers' own convention (the longest
headwater) carried through the lakes. A tributary that enters one of its
lakes counts toward the tributary, not the course. Discharge and basin are
read where the course ends.

A course is numbered and named under its lowest traced river's rank, and
that river is ranked by the whole course's basin (:func:`ranked`): the
traced rivers otherwise keep their ranks (largest basin first) and ``R<n>``
numbers, and the traced rivers above a lake a course runs through give up
theirs to it. Naming still draws a name for them and then drops it, so no
other name in the world changes.

This is attribution and measurement only: the ground, the water, the lakes
and the routed discharge are untouched, and a world whose rivers meet no
open lake has exactly one course per traced river, in the same order.
"""

from __future__ import annotations

from typing import Any, Dict, Iterator, List, Optional, Sequence, Tuple

import numpy as np

#: Saved beside the courses so a reader can tell which rule made them.
COURSE_MODEL_VERSION = 1
COURSE_BASIS = (
    "A river is followed upstream from where it ends along its main stem: at each confluence "
    "the channel draining the larger area, and through an open lake to the inflow draining the "
    "most. Traced rivers met that way are its upper course under one name; rivers feeding its "
    "lakes off the main stem are tributaries that end in the lake. Length is the longest path "
    "from its own sources to its end, crossing each of its lakes in a straight line from where "
    "the water enters to the outlet; basin and discharge are read at its end. It is numbered "
    "and named as its lowest traced river.")


def _key(path: Sequence[int], land: np.ndarray) -> int:
    """The last land cell of a traced river: the cell rivers are keyed by."""
    last = int(path[-1])
    return last if land[last] or len(path) < 2 else int(path[-2])


def _single(index: int, river: Dict[str, Any], key: int) -> Dict[str, Any]:
    path = np.asarray(river["path"], dtype=np.int64).reshape(-1)
    return {
        "key": int(key), "members": [int(index)], "path": river["path"],
        "mouth": int(river.get("mouth", path[-1] if path.size else key)),
        "drainage_km2": float(river.get("drainage_km2", 0.0)),
        "discharge_m3yr": float(river.get("discharge_m3yr", 0.0)),
        "length_km": float(river.get("length_km", 0.0)),
        "source_cell": int(path[0]) if path.size else int(key),
        "terminal_kind": str(river.get("terminal_kind", "ocean")),
        "terminal_lake_id": int(river.get("terminal_lake_id", -1)),
        "through_lakes": [], "flows_into": -1,
        "tributaries": int(river.get("tributaries", 1)),
    }


def courses_from_records(rivers: Sequence[Dict[str, Any]], land: Optional[np.ndarray] = None
                         ) -> List[Dict[str, Any]]:
    """One course per traced river, largest basin first: a world, or a
    stand-in hydrology, with no record of how its rivers cross lakes."""
    out = []
    for index in ranked(rivers):
        river = rivers[index]
        path = np.asarray(river["path"], dtype=np.int64).reshape(-1)
        key = (_key(path, land) if land is not None and path.size
               else int(river.get("mouth", path[-1] if path.size else -1)))
        out.append(_single(index, river, key))
    return out


def river_courses(hydro: Any) -> List[Dict[str, Any]]:
    """The named-scale rivers of a hydrology, largest basin first.

    The courses traced at generation where there are any; otherwise each
    traced river as its own course (a stand-in hydrology or a sheet drawn
    from saved fields that kept no river records).
    """
    courses = getattr(hydro, "river_courses", None)
    if courses is not None:
        return list(courses)
    land = getattr(hydro, "land", None)
    return courses_from_records(list(getattr(hydro, "rivers", None) or []),
                                None if land is None else np.asarray(land, dtype=bool).reshape(-1))


def rank_area(river: Dict[str, Any]) -> float:
    """The basin a traced river is ranked by: the whole river's where it is
    the lowest stretch of a course (``course_drainage_km2``, the area where
    the course ends), else its own."""
    return float(river.get("course_drainage_km2", river.get("drainage_km2", 0.0)))


def ranked(rivers: Sequence[Dict[str, Any]]) -> List[int]:
    """Traced river indices, largest basin first: the order numbers are drawn in.

    A course is ranked by its whole system, through its lakes, under its
    lowest traced river. Where a traced river reaches the sea or the lake it
    ends in, that river's own basin already is the system's (the channel
    tree runs through lakes); where a lake spills straight to its end with
    no traced river below it, the course's basin, read at that end, is the
    larger, and ranking by the stretch above the lake put such a river
    behind smaller ones. Traced rivers above a lake keep their own basins:
    their ranks name nothing.
    """
    return sorted(range(len(rivers)), key=lambda i: -rank_area(rivers[i]))




def numbered_courses(hydro: Any, order: Optional[Sequence[int]] = None,
                     count: Optional[int] = None) -> Iterator[Tuple[int, Dict[str, Any]]]:
    """``(number, course)``: each named river under the number its lowest
    traced river is ranked at (world/analysis.numbered over the traced
    rivers, with the names' kept ``feature_order``), in number order.

    The traced rivers above a lake a course runs through hold numbers no
    river is named under; they are skipped. ``count`` caps how many courses
    are given (the numbers may then run past it).
    """
    from .analysis import numbered
    rivers = list(getattr(hydro, "rivers", None) or [])
    lowest = {course["members"][-1]: course for course in river_courses(hydro)
              if course.get("members")}
    given = 0
    for number, index in numbered(ranked(rivers), order):
        course = lowest.get(index)
        if course is None:
            continue
        if count is not None and given >= count:
            return
        given += 1
        yield number, course


def course_numbers(hydro: Any, order: Optional[Sequence[int]] = None) -> Dict[int, int]:
    """Each course's number by its place in ``river_courses``."""
    courses = river_courses(hydro)
    place = {id(course): index for index, course in enumerate(courses)}
    return {place[id(course)]: number for number, course in numbered_courses(hydro, order)}


def course_stretches(hydro: Any, course: Dict[str, Any]) -> List[Any]:
    """The paths of a course's traced rivers, lowest first: the river that
    reaches its end, then the stretch above each lake it runs through, going
    up. A course with no record of its traced rivers is its own path."""
    traced = list(getattr(hydro, "rivers", None) or [])
    paths = [traced[member]["path"] for member in reversed(course.get("members") or [])
             if 0 <= member < len(traced)]
    return paths or [course["path"]]


def drawn_mouth(hydro: Any, course: Dict[str, Any]) -> tuple:
    """Where a course's drawn line ends, as ``(cell, lake id or None)``.

    A course's ``mouth`` is where its water ends: the sea cell beyond the
    coast, or, for a river entering a lake that overflows to the sea with no
    river drawn below it, that lake's outlet, far from the line. Readers
    pinning the river (the summary, the gazetteer) want the line's own end:
    its last cell, beside the sea or on the lake's shore. The lake id is
    given when the line ends in a lake that the course runs on through."""
    path = np.asarray(course_stretches(hydro, course)[0], dtype=np.int64).reshape(-1)
    if not path.size:
        return int(course["mouth"]), None
    # The coast cell the line reaches: a line drawn on into the sea ends on
    # its last land cell. Read on ``land``, which both saved stages keep
    # (world/stage_checkpoint.py): a story-only rebuild resumes on them.
    land = np.asarray(hydro.land, dtype=bool).reshape(-1)
    on_land = np.flatnonzero(land[path])
    end = int(path[on_land[-1]]) if on_land.size else int(path[-1])
    if ends_in(course)[0] == "lake":
        return end, None
    down = getattr(hydro, "channel_downstream", None)
    if down is None:
        return end, None
    after = int(np.asarray(down, dtype=np.int64).reshape(-1)[end])
    if after < 0:
        return end, None
    # Lake cells by ``lake`` rather than ``water``: a story-only rebuild
    # restores only what the names stage keeps, and that holds the lakes.
    in_lake = bool(np.asarray(hydro.lake, dtype=bool).reshape(-1)[after])
    lake = int(np.asarray(hydro.lake_id, dtype=np.int64).reshape(-1)[after])
    return end, (lake if in_lake and lake >= 0 else None)


def upper_courses(hydro: Any) -> set:
    """Traced rivers that are the upper course of a river running through a lake."""
    return {member for course in river_courses(hydro) for member in (course.get("members") or [])[:-1]}


def ends_in(course: Dict[str, Any]) -> tuple:
    """Where a course ends, as readers say it: ``("sea" | "lake" | "closed
    basin", lake id or -1)``. A dry salt flat with no lake is a closed basin."""
    kind = str(course.get("terminal_kind"))
    lake = int(course.get("terminal_lake_id", -1))
    if kind == "ocean":
        return "sea", -1
    if kind == "lake" and lake >= 0:
        return "lake", lake
    return "closed basin", -1


def course_number(index: Optional[int], order: Optional[Sequence[int]] = None,
                  limit: Optional[int] = None) -> Optional[int]:
    """The feature number (``R<n>``) of the traced river at measured rank
    ``index`` (0-based, largest basin first), if any: a course's number is
    its lowest traced river's (world/analysis.numbered's inverse)."""
    if index is None or int(index) < 0:
        return None
    if order:
        for number, rank in enumerate(order, 1):
            if limit is not None and number > limit:
                return None
            if int(rank) == int(index):
                return number
        return None
    number = int(index) + 1
    return number if limit is None or number <= limit else None


def trace_courses(hydro: Any) -> List[Dict[str, Any]]:
    """Chain the traced rivers through open lakes into named courses.

    Writes ``course`` (the course's index) on every river record and
    returns the courses, largest basin first. See the module docstring for
    the rule.
    """
    rivers = list(getattr(hydro, "rivers", None) or [])
    land = np.asarray(hydro.land, dtype=bool).reshape(-1)
    n = land.size
    keys = [_key(np.asarray(r["path"], dtype=np.int64).reshape(-1), land) for r in rivers]
    by_key = {key: index for index, key in enumerate(keys)}
    nodes = {int(node.id): node for node in getattr(hydro, "lake_nodes", None) or []}
    open_lakes = {lake for lake, node in nodes.items()
                  if node.hydrologically_open and int(node.outlet_cell) >= 0}
    feeds_open = any(r.get("terminal_kind") == "lake"
                     and int(r.get("terminal_lake_id", -1)) in open_lakes for r in rivers)
    if not feeds_open:
        courses = [_single(index, river, keys[index]) for index, river in enumerate(rivers)]
        return _finish(rivers, courses, hydro, keys)

    water = np.asarray(hydro.water, dtype=bool).reshape(-1)
    lake_id = np.asarray(hydro.lake_id, dtype=np.int64).reshape(-1)
    down = np.asarray(hydro.channel_downstream, dtype=np.int64).reshape(-1)
    sea = ~np.asarray(getattr(hydro, "routing_land", hydro.land), dtype=bool).reshape(-1)
    sink = np.asarray(hydro.is_sink, dtype=bool).reshape(-1)
    tree = np.asarray(hydro.channel_drainage_km2, dtype=float).reshape(-1)
    step = np.asarray(hydro.channel_step_km, dtype=float).reshape(-1)
    discharge = np.asarray(hydro.discharge_m3yr, dtype=float).reshape(-1)
    valid = down >= 0
    receiver = np.where(valid, down, 0)

    # Each open lake's routed surface: its cells, and the zero-depth necks of
    # ground at its level that the surface routing crosses (entered from the
    # lake and draining back into it).
    surface = np.full(n, -1, dtype=np.int64)
    if open_lakes:
        on_open = water & np.isin(lake_id, sorted(open_lakes))
        surface[on_open] = lake_id[on_open]
    while True:
        upstream = np.flatnonzero(valid & (surface >= 0))
        cells = down[upstream]
        neck = ((surface[cells] < 0) & ~water[cells] & valid[cells]
                & (surface[receiver[cells]] == surface[upstream]))
        if not neck.any():
            break
        surface[cells[neck]] = surface[upstream[neck]]

    # The main stem upstream of every cell: the contributor draining most.
    contributors = np.flatnonzero(valid)
    by_receiver = contributors[np.lexsort((contributors, -tree[contributors], down[contributors]))]
    first = np.ones(by_receiver.size, dtype=bool)
    first[1:] = down[by_receiver[1:]] != down[by_receiver[:-1]]
    up_main = np.full(n, -1, dtype=np.int64)
    up_main[down[by_receiver[first]]] = by_receiver[first]

    # What enters each open lake, and the inflow that carries the most.
    target = np.where(valid, surface[receiver], -1)
    entering = np.flatnonzero((target >= 0) & (surface != target))
    candidates: Dict[int, Dict[int, bool]] = {}
    for cell in entering.tolist():
        if int(down[cell]) in by_key:
            continue  # its water is the record keyed on the neck below it
        candidates.setdefault(int(target[cell]), {})[cell] = False
    for index, river in enumerate(rivers):
        lake = int(river.get("terminal_lake_id", -1))
        if river.get("terminal_kind") == "lake" and lake in open_lakes:
            candidates.setdefault(lake, {})[keys[index]] = True
    best_in = {lake: min(cells, key=lambda cell: (-float(tree[cell]), not cells[cell], cell))
               for lake, cells in candidates.items()}

    def follow(start: int) -> Dict[str, Any]:
        """Where the water of a river ending in an open lake goes next."""
        lakes: List[int] = []
        previous, cursor = start, int(down[start])
        for _ in range(n + 1):
            if cursor < 0:
                return {"kind": "sink", "key": previous, "mouth": previous, "lake": -1, "lakes": lakes}
            if water[cursor]:
                lake = int(surface[cursor])
                if lake < 0:
                    found = int(lake_id[cursor])
                    return {"kind": "lake" if found >= 0 else "sink", "key": previous,
                            "mouth": previous, "lake": found, "lakes": lakes}
                if lake not in lakes:
                    lakes.append(lake)
                previous, cursor = cursor, int(down[cursor])
                continue
            if sea[cursor] or sink[cursor]:
                key = cursor if land[cursor] else previous
                if key in by_key and key != start:
                    return {"next": by_key[key], "lakes": lakes}
                return {"kind": "ocean" if sea[cursor] else "sink", "key": key,
                        "mouth": cursor, "lake": -1, "lakes": lakes}
            following = int(down[cursor])
            inside = surface[cursor] >= 0 and surface[previous] == surface[cursor]
            if following >= 0 and water[following] and not inside \
                    and cursor in by_key and cursor != start:
                return {"next": by_key[cursor], "lakes": lakes}
            previous, cursor = cursor, following
        return {"kind": "sink", "key": previous, "mouth": previous, "lake": -1, "lakes": lakes}

    onward: Dict[int, Dict[str, Any]] = {}
    ends: Dict[int, Dict[str, Any]] = {}
    for index, river in enumerate(rivers):
        if river.get("terminal_kind") == "lake" and int(river.get("terminal_lake_id", -1)) in open_lakes:
            found = follow(keys[index])
            onward[index] = found
            if "next" not in found:
                ends.setdefault(int(found["key"]), found)

    def main_stem(start: int) -> tuple:
        """Traced rivers met going up the main stem, nearest first, and the
        lakes it crosses below the farthest of them, nearest first."""
        members: List[int] = []
        through: List[int] = []
        pending: List[int] = []
        seen = set()
        cursor = start if surface[start] >= 0 and start not in by_key else int(up_main[start])
        for _ in range(n + 1):
            if cursor < 0:
                break
            lake = int(surface[cursor])
            if lake < 0:
                cursor = int(up_main[cursor])
                continue
            if lake in seen:
                break
            seen.add(lake)
            pending.append(lake)
            inflow = best_in.get(lake, -1)
            if inflow < 0:
                break
            record = by_key.get(inflow)
            if record is not None and int(rivers[record].get("terminal_lake_id", -1)) == lake:
                members.append(record)
                through.extend(pending)
                pending = []
                if surface[inflow] >= 0:
                    break  # keyed on a neck of the lake itself
            cursor = inflow
        return members, through

    # Course ends, largest catchment first: every traced river, and the
    # shores past a lake no traced river leaves.
    order = sorted([(-float(tree[keys[index]]), 0, index, keys[index]) for index in range(len(rivers))]
                   + [(-float(tree[key]), 1, len(rivers) + position, key)
                      for position, key in enumerate(sorted(ends))])
    owner = [-1] * len(rivers)
    courses: List[Dict[str, Any]] = []
    past_lakes: Dict[int, int] = {}
    for _area, virtual, _index, key in order:
        record = None if virtual else by_key[key]
        if record is not None and owner[record] >= 0:
            continue
        members, through = main_stem(key) if not (record is not None and surface[key] >= 0) else ([], [])
        members = [member for member in members if owner[member] < 0]
        if virtual and not members:
            continue
        chain = list(reversed(members)) + ([record] if record is not None else [])
        number = len(courses)
        for member in chain:
            owner[member] = number
        lowest = rivers[chain[-1]]
        if record is not None:
            course = _single(record, lowest, key)
            course.update(members=[int(m) for m in chain], through_lakes=list(reversed(through)),
                          tributaries=sum(int(rivers[m].get("tributaries", 1)) for m in chain))
        else:
            # The course runs on through the lakes below its lowest river
            # (the main stem crossed them on its way up) to where it ends.
            end = ends[key]
            mouth = int(end["mouth"])
            course = _single(chain[-1], lowest, key)
            course.update(
                members=[int(m) for m in chain], through_lakes=list(reversed(through)),
                mouth=mouth, drainage_km2=float(tree[key]),
                discharge_m3yr=float(discharge[mouth] if water[key] and end["kind"] == "ocean"
                                     else discharge[key]),
                terminal_kind=end["kind"], terminal_lake_id=int(end["lake"]),
                tributaries=sum(int(rivers[m].get("tributaries", 1)) for m in chain))
            past_lakes[key] = len(courses)
        courses.append(course)

    # Where a river ending in an open lake hands its water on: the course of
    # the next traced river, or the course running on past the lake.
    for index, found in onward.items():
        course = courses[owner[index]]
        if course["members"][-1] != index or course["key"] != keys[index]:
            continue
        course["flows_into"] = (owner[found["next"]] if "next" in found
                                else past_lakes.get(int(found["key"]), -1))

    _measure(hydro, rivers, keys, courses, owner, surface, land, down, step)
    return _finish(rivers, courses, hydro, keys)


def _measure(hydro, rivers, keys, courses, owner, surface, land, down, step):
    """Source-to-end length of every course that crosses a lake.

    The longest path from a traced river's headwater, down the channels and
    across each of the course's lakes in a straight line from where the
    water enters it to its outlet. The routed lake surface is a routing
    device, not a course (its tree zigzags across the water), so it is not
    walked. Water entering a course's lake from a tributary river counts for
    the tributary; a lake no course crosses ends every path into it, and its
    outlet starts afresh, as a traced river's own length does.
    """
    crossing = {lake: number for number, course in enumerate(courses)
                for lake in course["through_lakes"]}
    if not crossing:
        return
    n = land.size
    nodes = {int(node.id): node for node in getattr(hydro, "lake_nodes", None) or []}
    outlet = {lake: int(nodes[lake].outlet_cell) for lake in crossing}
    xyz = np.asarray(hydro.g.xyz, dtype=float).reshape(-1, 3)
    radius = float(hydro.g.radius_km)

    def km(a: int, b: int) -> float:
        return radius * float(np.arccos(np.clip(np.dot(xyz[a], xyz[b]), -1.0, 1.0)))

    record_course = {keys[index]: owner[index] for index in range(len(rivers)) if owner[index] >= 0}
    length = [-1.0] * n
    source = [-1] * n
    for branch in getattr(hydro, "river_branches", None) or []:
        path = np.asarray(branch["path"], dtype=np.int64).reshape(-1)
        if path.size:
            head = int(path[0])
            length[head] = 0.0
            source[head] = head
    down_list = down.tolist()
    step_list = step.tolist()
    surface_list = surface.tolist()

    def reach(cell: int, value: float, origin: int) -> None:
        if value > length[cell] or (value == length[cell] and origin < source[cell]):
            length[cell] = value
            source[cell] = origin

    def cross(cell: int, value: float, lake: int, origin: int) -> None:
        """Water entering a crossed lake comes out at its outlet."""
        seen = set()
        while lake in crossing and lake not in seen and outlet[lake] >= 0:
            seen.add(lake)
            target = outlet[lake]
            value += km(cell, target)
            cell = target
            # A lake that spills straight into the next one crosses it too.
            lake = surface_list[target]
        reach(cell, value, origin)

    for cell in np.asarray(hydro.channel_order, dtype=np.int64).tolist():
        run = length[cell]
        if run < 0.0 or surface_list[cell] >= 0:
            continue  # unreached, or on a lake: its water leaves only by the outlet
        nxt = down_list[cell]
        if nxt < 0:
            continue
        entering = surface_list[nxt]
        if entering < 0:
            reach(nxt, run + step_list[cell], source[cell])
            continue
        mine = record_course.get(cell)
        if entering in crossing and (mine is None or mine == crossing[entering]):
            cross(cell, run, entering, source[cell])
    for course in courses:
        if not course["through_lakes"]:
            continue
        key, mouth = int(course["key"]), int(course["mouth"])
        lake = surface_list[key]
        if lake >= 0:
            # A lake that spills straight to its end: the course ends where
            # its outlet leads, the sea or a closed lake.
            end = outlet.get(lake, -1)
            total = length[end] if end >= 0 else -1.0
            origin = source[end] if end >= 0 else -1
        elif course["terminal_kind"] == "lake":
            total, origin = length[key] + 0.5 * step_list[key], source[key]
        elif mouth == key:
            total, origin = length[key], source[key]
        else:
            total, origin = length[key] + step_list[key], source[key]
        if length[key] < 0.0 and lake < 0 or total < 0.0:
            continue
        course["length_km"] = float(total)
        course["source_cell"] = int(origin)


def _finish(rivers: List[Dict[str, Any]], courses: List[Dict[str, Any]],
            hydro: Any = None, keys: Optional[Sequence[int]] = None) -> List[Dict[str, Any]]:
    """Largest basin first; every river record and channel reach told its course."""
    by_basin = sorted(range(len(courses)), key=lambda number: -courses[number]["drainage_km2"])
    position = {number: rank for rank, number in enumerate(by_basin)}
    out = []
    for number in by_basin:
        course = courses[number]
        flows = int(course.get("flows_into", -1))
        course["flows_into"] = position[flows] if flows >= 0 else -1
        out.append(course)
    for rank, course in enumerate(out):
        for member in course["members"]:
            rivers[member]["course"] = rank
        if course["members"]:
            # The lowest stretch is ranked, and so numbered, by the whole river.
            rivers[course["members"][-1]]["course_drainage_km2"] = float(course["drainage_km2"])
    if hydro is not None and keys is not None:
        _attribute_reaches(hydro, rivers, keys)
    return out


def _attribute_reaches(hydro: Any, rivers: Sequence[Dict[str, Any]], keys: Sequence[int]) -> None:
    """Write on each channel reach the course its water runs in (-1: none,
    a channel too short to be traced as a river), so a reader that finds a
    reach at a place finds the river by its saved record."""
    reaches = getattr(hydro, "river_reaches", None) or []
    if not reaches:
        return
    course_at = {int(key): int(rivers[index].get("course", -1)) for index, key in enumerate(keys)}
    down = np.asarray(hydro.channel_downstream, dtype=np.int64).reshape(-1)
    water = np.asarray(getattr(hydro, "water", np.zeros(hydro.land.shape)), dtype=bool).reshape(-1)
    sea = ~np.asarray(getattr(hydro, "routing_land", hydro.land), dtype=bool).reshape(-1)
    found: Dict[int, int] = {}
    for reach in reaches:
        path = np.asarray(reach["path"], dtype=np.int64).reshape(-1)
        visited: List[int] = []
        cursor = int(path[0]) if path.size else -1
        result = -1
        for _ in range(down.size):
            if cursor < 0 or water[cursor]:
                break
            if cursor in found:
                result = found[cursor]
                break
            visited.append(cursor)
            if cursor in course_at:
                result = course_at[cursor]
                break
            if sea[cursor]:
                break
            cursor = int(down[cursor])
        for cell in visited:
            found[cell] = result
        reach["course"] = result


def diagnostics(courses: Sequence[Dict[str, Any]], rivers: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
    """Counts the river diagnostics carry."""
    return {
        "river_courses": len(courses),
        "river_systems": sum(int(course.get("flows_into", -1)) < 0 for course in courses),
        "courses_through_lakes": sum(bool(course.get("through_lakes")) for course in courses),
        "upper_courses_joined": sum(len(course.get("members") or ()) - 1 for course in courses),
        "traced_river_ends": len(rivers),
        "course_model_version": COURSE_MODEL_VERSION,
    }
