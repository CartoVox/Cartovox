"""Warnings for continent and region maps: the cheapest checks of a built
map's water, climate, ground and peoples, run at the end of generation as
world/scientific_validation.py runs for worlds (the audit that found what
they catch: docs/scientific-evidence/region-audit-2026-10-29/).

Every check warns and never fails a build. Each reads one tile at a time
(its ground, water and surface archives over the cells it owns), so the
memory is a tile's whatever the map's size. A check whose fields a tile
does not keep (a procedural step keeps no climate) is skipped there.
"""

from __future__ import annotations

import os
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence

import numpy as np

from .scientific_validation import InvariantResult, RIVER_RISE_WARNING_SHARE

VERSION = 1
#: Rain, runoff and evaporation are kept to a millimetre or two at a finer
#: step (half precision): a cell over by less is not counted.
WATER_TOLERANCE_MM = 6.0
#: A river cell whose next cell carries less than this share of its flow
#: (not into a lake, not off the land) has lost water on the way.
DISCHARGE_KEPT_SHARE = 0.8
#: Flows below this (m³/s) are not read for losses.
DISCHARGE_MIN_M3S = 1.0
#: A world cell whose river loses water to the air (an evaporating reach in
#: a dry land) may take a few fine cells' flow at once: losses warn only
#: above this share of river cells.
DISCHARGE_LOSS_WARNING_SHARE = 0.001
#: How far a river cell's next cell may stand above it (m) before it counts
#: as flowing uphill on the drawn ground.
RISE_TOLERANCE_M = 0.5
#: Dry ground this far below the surface of the lake beside it (m) would be
#: under its water.
SHORE_TOLERANCE_M = 1.0
#: Examples kept per check.
EXAMPLES = 5

#: Biomes and the climates they cannot stand in (world/biomes.py BIOME_NAMES).
TROPICAL_BIOMES = (2, 18, 19, 20, 22)
COLD_BIOMES = (5, 6, 7)
SEA_BIOMES = (0, 1, 2)
RAINFOREST_BIOMES = (13, 20)
RAINFOREST_MIN_MM = 1000.0
COLD_BIOME_MAX_C = 10.0

TILE_NAMES = ("elevation", "land", "precip_annual", "runoff_annual_mm",
              "land_evapotranspiration_mm", "temp_annual", "temp_warmest", "temp_coldest",
              "flow_direction", "discharge_mean_m3s", "is_river", "lake", "lake_depth_m",
              "biome_id", "soil_id")


class Tally:
    """One check's counts over every tile, with a few examples."""

    def __init__(self, check_id: str):
        self.id = check_id
        self.assessed = 0
        self.flagged = 0
        self.worst = 0.0
        self.examples: List[Dict[str, Any]] = []
        self.seen = False

    def add(self, assessed: int, flagged: np.ndarray, measure: Optional[np.ndarray] = None,
            where: str = "", rows: Optional[np.ndarray] = None,
            cols: Optional[np.ndarray] = None) -> None:
        self.seen = True
        self.assessed += int(assessed)
        flagged = np.asarray(flagged, dtype=bool)
        count = int(flagged.sum())
        self.flagged += count
        if not count:
            return
        if measure is not None:
            values = np.asarray(measure, dtype=float)[flagged]
            self.worst = max(self.worst, float(np.max(values)))
        if len(self.examples) < EXAMPLES and rows is not None and cols is not None:
            at = np.argwhere(flagged)[: EXAMPLES - len(self.examples)]
            for r, c in at.tolist():
                row = {"where": where, "row": int(rows[r, c]), "col": int(cols[r, c])}
                if measure is not None:
                    row["value"] = round(float(np.asarray(measure)[r, c]), 2)
                self.examples.append(row)


def _receivers(direction: np.ndarray):
    from .continent_hydrology import OFFSETS
    h, w = direction.shape
    rows, cols = np.indices(direction.shape)
    to_r = np.full(direction.shape, -1)
    to_c = np.full(direction.shape, -1)
    for k, (dy, dx) in enumerate(OFFSETS):
        m = direction == k
        to_r[m] = rows[m] + dy
        to_c[m] = cols[m] + dx
    inside = (to_r >= 0) & (to_r < h) & (to_c >= 0) & (to_c < w)
    return np.where(inside, to_r, 0), np.where(inside, to_c, 0), inside


def check_arrays(a: Mapping[str, np.ndarray], owned: np.ndarray, tallies: Dict[str, Tally],
                 *, where: str = "", origin: Sequence[int] = (0, 0)) -> None:
    """Add one window's cells to ``tallies``: ``a`` holds the window's
    fields, ``owned`` the cells it keeps (the rest are not read)."""
    import cv2
    owned = np.asarray(owned, dtype=bool)
    shape = owned.shape
    rows, cols = np.indices(shape)
    rows = rows + int(origin[0])
    cols = cols + int(origin[1])

    def tally(name):
        return tallies.setdefault(name, Tally(name))

    def has(*names):
        return all(n in a for n in names)

    land = owned & np.asarray(a["land"], dtype=bool) if "land" in a else owned
    lake = (np.asarray(a["lake"], dtype=bool) & land) if "lake" in a else np.zeros(shape, bool)
    if has("precip_annual", "runoff_annual_mm") and np.any(a["runoff_annual_mm"]):
        p = np.asarray(a["precip_annual"], dtype=float)
        r = np.asarray(a["runoff_annual_mm"], dtype=float)
        tally("water.runoff_within_rain").add(
            land.sum(), land & (r > p + WATER_TOLERANCE_MM), r - p, where, rows, cols)
        if "land_evapotranspiration_mm" in a:
            et = np.asarray(a["land_evapotranspiration_mm"], dtype=float)
            gap = np.abs(p - et - r)
            tally("water.year_closes").add(
                land.sum(), land & (gap > WATER_TOLERANCE_MM), gap, where, rows, cols)
    if has("flow_direction", "discharge_mean_m3s", "is_river", "elevation"):
        river = land & ~lake & np.asarray(a["is_river"], dtype=bool)
        q = np.asarray(a["discharge_mean_m3s"], dtype=float)
        z = np.asarray(a["elevation"], dtype=float)
        to_r, to_c, inside = _receivers(np.asarray(a["flow_direction"], dtype=np.int64))
        on = river & inside
        on &= owned[to_r, to_c] & land[to_r, to_c] & ~lake[to_r, to_c]
        if on.any():
            next_q = q[to_r, to_c]
            loses = on & (q > DISCHARGE_MIN_M3S) & (next_q < DISCHARGE_KEPT_SHARE * q)
            tally("water.discharge_downstream").add(
                (on & (q > DISCHARGE_MIN_M3S)).sum(), loses,
                1.0 - next_q / np.maximum(q, 1e-9), where, rows, cols)
            rise = z[to_r, to_c] - z
            tally("water.rivers_downhill").add(on.sum(), on & (rise > RISE_TOLERANCE_M), rise,
                                               where, rows, cols)
    if has("lake_depth_m", "elevation") and lake.any():
        z = np.asarray(a["elevation"], dtype=float)
        surface = np.where(lake, z + np.asarray(a["lake_depth_m"], dtype=float), -1e9)
        beside = cv2.dilate(surface.astype(np.float32), np.ones((3, 3), np.uint8)).astype(float)
        shore = land & ~lake & (beside > -1e8)
        tally("water.lake_shores").add(
            shore.sum(), shore & (z < beside - SHORE_TOLERANCE_M), beside - z, where, rows, cols)
    if has("temp_annual", "temp_warmest", "temp_coldest"):
        t = np.asarray(a["temp_annual"], dtype=float)
        warm = np.asarray(a["temp_warmest"], dtype=float)
        cold = np.asarray(a["temp_coldest"], dtype=float)
        tally("climate.temperature_order").add(
            land.sum(), land & ((warm < t - 0.05) | (cold > t + 0.05)), None, where, rows, cols)
    if has("biome_id", "temp_annual", "temp_coldest", "precip_annual") and np.any(a["biome_id"]):
        b = np.asarray(a["biome_id"], dtype=np.int64)
        t = np.asarray(a["temp_annual"], dtype=float)
        cold = np.asarray(a["temp_coldest"], dtype=float)
        p = np.asarray(a["precip_annual"], dtype=float)
        wrong = ((np.isin(b, TROPICAL_BIOMES) & (cold < 0.0))
                 | (np.isin(b, COLD_BIOMES) & (t > COLD_BIOME_MAX_C))
                 | (np.isin(b, RAINFOREST_BIOMES) & (p < RAINFOREST_MIN_MM))
                 | np.isin(b, SEA_BIOMES))
        tally("life.biome_climate").add(land.sum(), land & wrong, None, where, rows, cols)
    if "soil_id" in a and np.any(a["soil_id"]):
        soil = np.asarray(a["soil_id"], dtype=np.int64)
        sea = owned & ~land
        dry = land & ~lake
        tally("ground.soil_on_land").add(
            owned.sum(), (sea & (soil > 0)) | (dry & (soil == 0)), None, where, rows, cols)


MESSAGES = {
    "water.runoff_within_rain": "{flagged:,} land cells run off more than their rain and snow "
                                "(by up to {worst:,.0f} mm a year)",
    "water.year_closes": "{flagged:,} land cells' rain is not their runoff and evaporation "
                         "together (off by up to {worst:,.0f} mm a year)",
    "water.discharge_downstream": "{flagged:,} river cells ({share:.1%}) lose more than a "
                                  "fifth of their flow to the next cell, away from any lake",
    "water.rivers_downhill": "{share:.1%} of river cells flow up the drawn ground "
                             "(by up to {worst:,.0f} m)",
    "water.lake_shores": "{flagged:,} dry shore cells stand more than a metre below the "
                         "lake beside them (by up to {worst:,.0f} m)",
    "climate.temperature_order": "{flagged:,} land cells have a warmest month colder than "
                                 "the year, or a coldest month warmer",
    "life.biome_climate": "{flagged:,} land cells have a biome their climate cannot hold "
                          "(sea biomes on land, tropical life in frost, ice or tundra "
                          "above 10 °C, rainforest under 1,000 mm)",
    "ground.soil_on_land": "{flagged:,} cells have soil at sea or none on dry land",
    "peoples.places_on_land": "{flagged:,} places stand in the sea or a lake",
    "peoples.roads_over_water": "{flagged:,} roads that are not ferries cross the sea "
                                "or a lake",
    "peoples.names_unique": "{flagged:,} names are held by more than one place or "
                            "division",
}


def _result(tally: Tally) -> Dict[str, Any]:
    share = tally.flagged / tally.assessed if tally.assessed else 0.0
    if tally.id == "water.rivers_downhill":
        warn = share > RIVER_RISE_WARNING_SHARE
    elif tally.id == "water.discharge_downstream":
        warn = share > DISCHARGE_LOSS_WARNING_SHARE
    else:
        warn = tally.flagged > 0
    evidence = {"assessed": tally.assessed, "flagged": tally.flagged,
                "share": round(share, 5), "worst": round(tally.worst, 2),
                "examples": tally.examples}
    message = (MESSAGES[tally.id].format(flagged=tally.flagged, worst=tally.worst, share=share)
               if warn else f"{tally.id}: nothing out of place in {tally.assessed:,} cells")
    return InvariantResult(tally.id, "warning" if warn else "pass", message,
                           evidence).to_dict()


def report(tallies: Mapping[str, Tally], extra: Iterable[Mapping[str, Any]] = ()
           ) -> Dict[str, Any]:
    """The checks, their counts, and the warnings as plain sentences."""
    checks = [_result(t) for t in tallies.values() if t.seen] + list(extra)
    warnings = [row["message"] for row in checks if row["status"] == "warning"]
    return {"version": VERSION, "checks": checks,
            "counts": {status: sum(row["status"] == status for row in checks)
                       for status in ("pass", "warning")},
            "warnings": warnings}


def _load(paths: Sequence[Optional[str]], names: Sequence[str]) -> Dict[str, np.ndarray]:
    from .region_steps import decode
    raw: Dict[str, np.ndarray] = {}
    for path in paths:
        if not path or not os.path.isfile(path):
            continue
        with np.load(path, allow_pickle=False) as data:
            raw.update({name: np.asarray(data[name]) for name in
                        ("owned", "window", "elevation_q", "elevation_offset", "elevation_step",
                         *names) if name in data.files and name not in raw})
    return decode(raw) if raw else {}


def check_tiles(tiles: Iterable[Sequence[Optional[str]]], *, where: str = "",
                tallies: Optional[Dict[str, Tally]] = None) -> Dict[str, Tally]:
    """Every tile's archives (``(ground, water, surface)`` paths) checked."""
    tallies = {} if tallies is None else tallies
    for ground, water, *rest in tiles:
        # The water archive first: its heights are the ground with the
        # rivers' channels cut in, the ground every view draws.
        arrays = _load((water, ground, *rest), TILE_NAMES)
        if "owned" not in arrays:
            continue
        r0, _r1, c0, _c1, _f = (int(v) for v in arrays["window"])
        check_arrays(arrays, arrays["owned"], tallies, where=where, origin=(r0, c0))
    return tallies


def validate_continent(world_dir: str, number: int, level: str = "standard") -> Dict[str, Any]:
    """A built continent's warnings, tile by tile."""
    from . import continent_generation as cg
    from . import continents as cn
    from .continent_surface import surface_path
    cf = cn._find(cn.analyse(world_dir), number)["frames"][level]
    tiles = [(cg.tile_path(world_dir, number, t["id"], level),
              cg.water_path(world_dir, number, t["id"], level),
              surface_path(world_dir, number, t["id"], level)) for t in cf.tiles]
    return report(check_tiles(tiles, where=f"continent {number}"))


def validate_region(world_dir: str, rid: str, level: str) -> Dict[str, Any]:
    """A built region level's warnings, every step's tiles."""
    from . import region_generation as rg
    from . import region_maps as rm
    plan = rm.plan_level(world_dir, rm.read_spec(world_dir, rid), level)
    tallies: Dict[str, Tally] = {}
    for sf in plan["steps"]:
        tiles = [(t["path"], t.get("water"), t.get("surface"))
                 for t in rg._step_tiles(world_dir, rid, level, sf)]
        check_tiles(tiles, where=f"step {sf.step + 1}", tallies=tallies)
    return report(tallies)


def peoples_checks(world_dir: str, rid: str, level: str,
                   record: Optional[Mapping[str, Any]] = None) -> List[Dict[str, Any]]:
    """A settled region's places, roads and names against its working ground."""
    from . import region_generation as rg
    from . import region_maps as rm
    from . import region_peoples as rp
    record = record or rp.read(world_dir, rid, level, build_missing=False)
    plan = rm.plan_level(world_dir, rm.read_spec(world_dir, rid), level)
    work = record["work"]
    sf = plan["steps"][int(work["step"])]
    pool = int(work.get("pool") or 1)
    fields = rg.level_fields(world_dir, rid, level, ["land", "lake"], step=sf.step, plan=plan)
    land = np.asarray(fields["land"], dtype=bool)
    wet = ~land | (np.asarray(fields["lake"], dtype=bool) & land)
    return peoples_results(record, wet, pool)


def peoples_results(record: Mapping[str, Any], wet: np.ndarray, pool: int = 1
                    ) -> List[Dict[str, Any]]:
    """The places, roads and names checks of a peoples ``record`` on its
    working step, whose sea and lakes are ``wet`` (the step's own cells;
    the record's working cells are ``pool`` of them across)."""
    from collections import Counter
    h, w = wet.shape

    def at(cell):
        r, c = (int(v) for v in cell)
        return min(h - 1, r * pool + pool // 2), min(w - 1, c * pool + pool // 2)

    out = []
    places = record.get("places") or []
    wet_places = [p["id"] for p in places if wet[at(p["work_cell"])]]
    out.append(_people_result("peoples.places_on_land", len(places), wet_places))
    roads = record.get("roads") or []
    over = []
    for road in roads:
        if road.get("kind") == "ferry":
            continue
        path = road.get("work_path") or []
        crossed = False
        for (ra, ca), (rb, cb) in zip(path, path[1:]):
            n = max(abs(rb - ra), abs(cb - ca), 1)
            for t in np.linspace(0.0, 1.0, int(n) + 1):
                if wet[at((round(ra + (rb - ra) * t), round(ca + (cb - ca) * t)))]:
                    crossed = True
                    break
            if crossed:
                break
        if crossed:
            over.append(road["id"])
    out.append(_people_result("peoples.roads_over_water", len(roads), over))
    names = Counter(str(p.get("name")) for p in places if p.get("name"))
    names.update(str(d.get("name")) for d in record.get("divisions") or [] if d.get("name"))
    twice = sorted(name for name, count in names.items() if count > 1)
    out.append(_people_result("peoples.names_unique", sum(names.values()), twice))
    return out


def _people_result(check_id: str, assessed: int, flagged: Sequence[str]) -> Dict[str, Any]:
    tally = Tally(check_id)
    tally.seen = True
    tally.assessed = int(assessed)
    tally.flagged = len(flagged)
    tally.examples = [{"id": value} for value in list(flagged)[:EXAMPLES]]
    return _result(tally)
