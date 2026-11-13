"""Which held passes belong to a named mountain range, and which are chokepoints.

A held pass is a col a generated road crosses (``Settlements.find_passes``).
It belongs to the range whose high ground flanks it: the Worldbook records
that attribution on each pass (``range``, the range's feature id, or None)
when it measures the ranges, and the range dossier, the realm prose and the
saved lore check all read it rather than each guessing from distances.

Whether another route avoids a pass is measured when it is found, for every
recorded road over its col (``Settlements._measure_crossings``): each road's
reading is saved in the pass's ``roads``, and the pass itself carries the
strictest (:func:`strictest`) as ``crossing``, with that detour's
``bypass_extra_cost`` and ``bypass_extra_length``. Every reader words it
through :func:`crossing_text` and counts chokepoints through
:func:`is_chokepoint`, so none of them re-derives it.
"""
from __future__ import annotations

import math
from typing import Any, Iterable, Mapping, Optional

import numpy as np


def range_reach_km(record: Mapping[str, Any]) -> float:
    """How far from a range's centroid its approaches are looked for."""
    def number(key: str) -> float:
        try:
            value = float(record.get(key) or 0.0)
        except (TypeError, ValueError):
            return 0.0
        return value if math.isfinite(value) else 0.0
    return max(400.0, number("length_km") * 0.5,
               math.sqrt(max(0.0, number("area_km2")) / math.pi) * 1.5)


def attribute_passes(passes: Iterable[dict], range_cells: Mapping[str, np.ndarray],
                     grid: Any) -> None:
    """Record on each pass the range whose high ground flanks it.

    A pass is a col with higher ground on both sides within
    ``PASS_FLANK_REACH_KM`` (never less than two cells), so the range it
    crosses is the one with a cell that near; when several are, the nearest.
    A pass with no measured range that near records None.
    """
    from .settlement import PASS_FLANK_REACH_KM
    reach = max(PASS_FLANK_REACH_KM, 2.0 * float(grid.dlat_km))
    xyz = np.asarray(grid.xyz)
    points = {key: xyz[cells[:, 0], cells[:, 1]] for key, cells in range_cells.items()
              if len(cells)}
    for row in passes:
        here = xyz[int(row["row"]), int(row["col"])]
        best = None
        for key, cells in points.items():
            km = float(np.arccos(np.clip(cells @ here, -1.0, 1.0)).min()) * float(grid.radius_km)
            if km <= reach and (best is None or km < best[0]):
                best = (km, key)
        row["range"] = best[1] if best else None


def pass_position(row: Mapping[str, Any], shape: tuple[int, int]
                  ) -> Optional[tuple[float, float]]:
    """A saved pass's cell centre as (latitude, longitude), or None."""
    height, width = shape
    try:
        r, c = int(row["row"]), int(row["col"])
    except (KeyError, TypeError, ValueError):
        return None
    if not (0 <= r < height):
        return None
    return (90.0 - (r + 0.5) * 180.0 / height,
            -180.0 + ((c % width) + 0.5) * 360.0 / width)


#: The SETTLEMENT_GROUPS' id letters (world/lore_map.py): a road's ends are
#: these ids.
_TOWN_GROUPS = (("cradles", "C"), ("secondary_centres", "s"), ("towns", "t"))


def pass_names(summary: Mapping[str, Any], shape: tuple[int, int] = (0, 0)
               ) -> list[Optional[str]]:
    """Each saved pass's name, in the summary's order, from the world's own
    names: a pass is named for the range it crosses (the range's stem, as
    "Pakihuira Pass"); the other passes over a range already named, and a
    pass over no named range, for the nearest town at an end of the roads
    over it ("Wakapara Pass", "Pass of Ururoa's Ford"). None where neither
    has a name: the reader numbers it then. A pass the summary names keeps
    its name.
    ``shape`` is the world's grid (rows, columns), where a pass's cell is.

    Passes were never named, so every map lettered them "Pass 1", "Pass 2"
    by their place in the list, which read as placeholders on the map."""
    rows = [row if isinstance(row, Mapping) else {} for row in summary.get("passes") or []]
    names = summary.get("names") if isinstance(summary.get("names"), Mapping) else {}
    stems = ((names.get("etymology") or {}).get("ranges") or {}) if isinstance(names, Mapping) else {}
    ranges = names.get("ranges") or {}
    cities = names.get("cities") or {}
    towns = {}
    for group, prefix in _TOWN_GROUPS:
        for index, town in enumerate(summary.get(group) or [], 1):
            if isinstance(town, Mapping) and town.get("lat") is not None and town.get("lon") is not None:
                towns[f"{prefix}{index}"] = (float(town["lat"]), float(town["lon"]))
    taken: set = set()
    out: list[Optional[str]] = []
    for row in rows:
        if row.get("name"):
            out.append(str(row["name"]))
            taken.add(str(row["name"]))
            continue
        name = None
        rid = row.get("range")
        stem = (stems.get(rid) or {}).get("stem") if isinstance(stems.get(rid), Mapping) else None
        stem = stem or (ranges.get(rid) if isinstance(ranges.get(rid), str)
                        and " " not in str(ranges.get(rid)) else None)
        if stem and f"{stem} Pass" not in taken:
            name = f"{stem} Pass"
        else:
            name = _town_pass(row, towns, cities, taken, shape)
        if name:
            taken.add(name)
        out.append(name)
    return out


def _town_pass(row: Mapping[str, Any], towns, cities, taken, shape) -> Optional[str]:
    """A pass named for the nearest named town at an end of its roads."""
    ends = []
    for road in row.get("roads") or []:
        if isinstance(road, Mapping):
            ends.extend(str(end) for end in road.get("ends") or [])
    at = pass_position(row, shape) if all(shape) else None
    best = None
    for end in dict.fromkeys(ends):
        name = cities.get(end)
        if not isinstance(name, str) or not name or {f"{name} Pass", f"Pass of {name}"} & taken:
            continue
        place = towns.get(end)
        if at is not None and place is not None:
            p0, p1 = math.radians(at[0]), math.radians(place[0])
            cos_d = (math.sin(p0) * math.sin(p1)
                     + math.cos(p0) * math.cos(p1) * math.cos(math.radians(place[1] - at[1])))
            distance = math.acos(min(1.0, max(-1.0, cos_d)))
        else:
            distance = float(len(ends))
        if best is None or distance < best[0]:
            best = (distance, name)
    if best is None:
        return None
    # "Wakapara Pass", but "Pass of Ururoa's Ford".
    return f"Pass of {best[1]}" if " " in best[1] else f"{best[1]} Pass"


def range_passes(passes: Iterable[Any], range_id: str, shape: tuple[int, int]
                 ) -> list[tuple[Mapping[str, Any], float, float]]:
    """The saved passes attributed to one range: ``(pass, latitude, longitude)``."""
    found = []
    for row in passes or []:
        if not isinstance(row, Mapping) or row.get("range") != range_id:
            continue
        at = pass_position(row, shape)
        if at is not None:
            found.append((row, at[0], at[1]))
    return found


#: A held pass's measured ``crossing``: what closing it costs a traveller.
ONLY_CROSSING = "only practical crossing"
DEARER_CROSSING = "dearer alternative"
BYPASSED = "easily bypassed"


#: How hard closing a pass hits a road, the strictest highest.
_SEVERITY = {BYPASSED: 1, DEARER_CROSSING: 2, ONLY_CROSSING: 3}


def crossing(row: Any) -> Optional[str]:
    """A saved pass's measured crossing, or None when it was not measured."""
    value = row.get("crossing") if isinstance(row, Mapping) else None
    return value if value in (ONLY_CROSSING, DEARER_CROSSING, BYPASSED) else None


def strictest(rows: Iterable[Mapping[str, Any]]) -> dict:
    """A pass's own reading from its roads': the road closing it costs most.

    A col one of its roads cannot go round is that road's only practical
    crossing, however easily another road over it could; otherwise the
    dearest detour stands for the pass. Roads that could not be measured are
    left out, and a pass none of whose roads was measured reads None.
    """
    measured = [row for row in rows if crossing(row) is not None]
    if not measured:
        return {"crossing": None, "bypass_extra_cost": None, "bypass_extra_length": None}
    worst = max(measured, key=lambda row: (_SEVERITY[crossing(row)],
                                           math.inf if _extra(row) is None else _extra(row)))
    return {key: worst.get(key) for key in ("crossing", "bypass_extra_cost", "bypass_extra_length")}


def road_readings(row: Any) -> list:
    """The measured readings of the roads over a saved pass (may be empty)."""
    roads = row.get("roads") if isinstance(row, Mapping) else None
    return [road for road in roads or [] if crossing(road) is not None]


def _roads_over(row: Any) -> tuple[int, int]:
    """How many measured roads cross the pass, and for how many of them it is
    the only practical crossing; one road for a pass saved without them."""
    roads = road_readings(row)
    if not roads:
        return 1, int(is_chokepoint(row))
    return len(roads), sum(is_chokepoint(road) for road in roads)


def is_chokepoint(row: Any) -> bool:
    """Measured as the only practical crossing of its high ground."""
    return crossing(row) == ONLY_CROSSING


def detour_limit() -> str:
    """How much dearer a detour may be before a pass is the only crossing."""
    from .settlement import PASS_BYPASS_SEARCH_COST
    return {2.0: "twice", 3.0: "three times"}.get(float(PASS_BYPASS_SEARCH_COST),
                                                 f"{PASS_BYPASS_SEARCH_COST:g} times")


def _extra(row: Mapping[str, Any]) -> Optional[float]:
    """The detour's extra cost as a fraction of the crossing's, if measured."""
    try:
        value = float(row.get("bypass_extra_cost"))
    except (TypeError, ValueError):
        return None
    return value if math.isfinite(value) else None


def _more(row: Mapping[str, Any]) -> str:
    extra = _extra(row)
    if extra is None:
        return "more"
    return f"{round(extra * 100):,}% more" if extra >= 0.005 else "no more"


def _for_roads(row: Any) -> str:
    """Which of a chokepoint's roads it is the only practical crossing for."""
    count, only = _roads_over(row)
    if count <= 1:
        return ""
    return (f" for each of the {count} roads over it" if only == count else
            f" for {only} of the {count} roads over it")


def crossing_text(row: Any, *, brief: bool = False) -> str:
    """The measured crossing in plain words; ``brief`` for a table cell.

    A pass several roads cross reads as the one closing it costs most and
    says so: how many of its roads it is the only practical crossing for, or
    "up to" the dearest of their detours.
    """
    kind = crossing(row)
    if kind is None:
        return "not measured" if brief else "whether another route avoids it was not measured"
    count, only = _roads_over(row)
    if kind == ONLY_CROSSING:
        if brief:
            return ONLY_CROSSING + ("" if count <= 1 else
                                    f" for all {count} roads" if only == count else
                                    f" for {only} of {count} roads")
        return (f"the only practical crossing{_for_roads(row)}: no overland route avoids it "
                f"for less than {detour_limit()} the cost")
    more = _more(row)
    if count > 1 and more != "no more":
        more = f"up to {more}"
    several = "" if count <= 1 else f" for the {count} roads over it"
    if kind == DEARER_CROSSING:
        if brief:
            return f"alternative costs {more}" + ("" if count <= 1 else f" ({count} roads)")
        return f"an alternative crossing costs {more}{several}"
    if brief:
        return (f"easily bypassed (alternative costs {more}"
                + ("" if count <= 1 else f", {count} roads") + ")")
    return f"easily bypassed: an alternative crossing costs {more}{several}"


def range_crossings_text(name: str, rows: Iterable[Any]) -> str:
    """What the roads across a range hang on, as its held passes were measured.

    Only a pass measured as the only practical crossing is called one. When
    other crossings avoid them all, the dearest detour says by how much, and
    the passes are called easily bypassed only if every one was measured so.
    """
    rows = [row for row in rows if isinstance(row, Mapping)]
    count = len(rows)
    roads = (f"Roads across [[{name}]] climb through {count} held "
             f"pass{'es' if count != 1 else ''}")
    chokepoints = sum(is_chokepoint(row) for row in rows)
    if chokepoints:
        # A pass several roads cross is a chokepoint for the ones that cannot
        # go round it, not necessarily for all of them.
        one_road = all(_roads_over(row)[0] <= 1 for row in rows if is_chokepoint(row))
        if count == 1:
            its = _for_roads(rows[0]).removeprefix(" for ") or "its road"
            return (f"{roads}, the only practical crossing for {its}: no overland "
                    f"route goes round it for less than {detour_limit()} the cost.")
        if chokepoints == count:
            its = "its road" if one_road else "at least one road over it"
            return (f"{roads}, each the only practical crossing for {its}, with no "
                    f"overland route round for less than {detour_limit()} the cost.")
        if one_road:
            its = f"{'its' if chokepoints == 1 else 'their'} road{'' if chokepoints == 1 else 's'}"
        else:
            its = f"at least one road over {'it' if chokepoints == 1 else 'each'}"
        return (f"{roads}; {chokepoints} of them {'is' if chokepoints == 1 else 'are'} the "
                f"only practical crossing for {its}, with no overland route round for "
                f"less than {detour_limit()} the cost.")
    measured = [row for row in rows if crossing(row) is not None]
    if not measured:
        return (f"{roads}, {'a col' if count == 1 else 'each a col'} between higher ground; "
                f"whether another route avoids {'it' if count == 1 else 'them'} was not measured.")
    dearest = _more(max(measured, key=lambda row: _extra(row) or 0.0))
    easy = all(crossing(row) == BYPASSED for row in measured)
    if len(measured) < count:
        missing = count - len(measured)
        which = ('the one measured for' if len(measured) == 1
                 else f'each of the {len(measured)} measured for at most')
        return (f"{roads}; another crossing avoids {which} {dearest}, and {missing} "
                f"{'was' if missing == 1 else 'were'} not measured.")
    if count == 1:
        several = _roads_over(rows[0])[0]
        if several > 1:
            dearest = (dearest if dearest == "no more" else f"up to {dearest}") + (
                f" for the {several} roads over it")
        return (f"{roads}, but it is easily bypassed: another crossing costs {dearest}."
                if easy else f"{roads}; going round it by another crossing costs {dearest}.")
    return (f"{roads}, but all are easily bypassed: another crossing avoids each for at "
            f"most {dearest}." if easy else
            f"{roads}; another crossing avoids each, for at most {dearest}.")
