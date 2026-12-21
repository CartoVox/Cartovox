"""How far an edit reaches: the part of the world a rebuild has to solve again.

A rebuild used to re-simulate the whole planet for a sculpted hill. This
module says, before anything runs, which cells an edit can change and why,
component by component, and whether a local rebuild (world/local_rebuild.py)
can carry it:

* **Water** is exact, from the saved routing: every drainage basin the
  changed cells (or a neighbour across a divide) lie in, which reaches
  downstream through open lakes to the sea, a lake with no outlet or a closed
  hollow (``drainage_basin_id``, world/catchments.py), plus every lake or
  hollow whose depression the edit touches, plus the basins under the
  climate's footprint, whose rain changes, and the sea floor the edit moves.
  A new river line on a world with erosion passes changes the ground along
  it and its valley's banks (world/river_inclusion.carve_valleys), so those
  cells count as changed ground, for the climate too. A river the edit turns into
  another channel (a capture) can leave those basins; where it runs is
  known only once the edited ground is routed, so the local rebuild widens
  the footprint then by the old and new courses of every channel that turned,
  with the lakes and river reaches along them (:func:`captured_courses`,
  :meth:`Influence.widen`), and rebuilds the whole world if that takes it
  past the threshold below.
* **Climate** is bounded: the temperature of the changed cells (the lapse
  rate, spread two cells by the seasons' smoothing), and orographic rain and
  its shadow along each season's wind, out to :data:`CLIMATE_DECAY_KM`, fanned
  by the storm-track wander. The decay length is measured
  (docs/scientific-evidence/local-rebuilds-2026-10-16).
* **Ground, ecology and soils** are the union of the two.
* **Settlements, roads and realms** are the towns standing in that footprint
  or within :data:`SETTLEMENT_MARGIN_CELLS` of it, whose sites can score
  differently. A local rebuild places those again and holds every other
  town, the roads between held towns and the realms none of whose towns move
  as the saved world has them (world/local_peoples.py).
* **Living History** is marked out of date, not run.

The decision is "local" when the footprint covers less than
:data:`LOCAL_LAND_SHARE` of the land and nothing in the batch reaches the
whole planet (a coast moved far, or into a new or joined landmass or an
opened or closed strait, ice grown or melted, ground the ice age's
glaciers wore beside a fjord, a placed climate, an earlier edit changed, a
world whose saved ground cannot be read back). A coast moved a little along
its length is rebuilt locally on the land a full rebuild reads after the
sculpt (:func:`coast_reason`, world/local_rebuild.py).
"""

from __future__ import annotations

import math
import os
from typing import Any, Dict, Iterable, List, Mapping, Optional, Tuple

import numpy as np

from .edit_schema import EDIT_BUCKETS, enabled_operations, normalise_overrides
from .ui_text import Text

#: How far downwind rain and its shadow are followed from a changed cell.
CLIMATE_DECAY_KM = 1200.0
#: The fan either side of each season's wind, for the storm tracks' wander.
WANDER_DEG = 20.0
#: A height change smaller than this moves nothing the climate reads.
CLIMATE_MIN_HEIGHT_M = 8.0
#: A kilometre of lift or removal over roughly 300 km by 300 km can
#: redirect the storm track past the old winds' plume. Require several
#: samples so one coarse cell does not count as a resolved mountain range.
BARRIER_CHANGE_M = 1000.0
BARRIER_AREA_KM2 = 100_000.0
#: A consistent seasonal wind field carries a moderate range's rain along
#: its plume well enough for a local window; only this much more area, or
#: twice the height, hands the whole circulation back to the planet solve.
BARRIER_LOCAL_AREA_KM2 = 135_000.0
#: Towns this many cells outside the footprint can still score differently.
SETTLEMENT_MARGIN_CELLS = 2
#: A local rebuild carries a footprint below this share of the land.
LOCAL_LAND_SHARE = 0.15
#: Sea cells whose fjords stand at this density or more are troughs the ice
#: age cut below the sea (world/glaciation.py ``_fjords``).
FJORD_TROUGH_DENSITY = 0.5
#: How near the edited ground a trough must lie for the edit's climate to
#: decide whether the ice cuts it.
FJORD_TROUGH_REACH_KM = 200.0
#: The smallest height change a cell counts as changed (world/sculpt_preview).
CHANGE_EPSILON_M = 0.05
#: The most coast an edit may move and still be rebuilt locally, km² of
#: cells raised out of the sea or sunk under it (:func:`coast_reason`).
COAST_LOCAL_MAX_KM2 = 150_000.0


def coast_moved(grid, elevation: np.ndarray, delta: np.ndarray
                ) -> Tuple[np.ndarray, np.ndarray]:
    """The cells ``delta`` raises out of the sea and sinks under it: (gained, lost)."""
    from .sea_basins import land_mask
    before = land_mask(grid, elevation)
    after = land_mask(grid, np.asarray(elevation, dtype=np.float64) + delta)
    return after & ~before, before & ~after


def coast_reason(grid, before: np.ndarray, gained: np.ndarray,
                 lost: np.ndarray, ground: Optional[np.ndarray] = None,
                 edited: Optional[np.ndarray] = None) -> Optional[Text]:
    """Why a coast the edit moves needs the whole planet solved, or None.

    The ocean's currents are solved over the whole sea, and a local rebuild
    holds the saved ones (world/local_climate.py). A coast moved a little
    along its length leaves them as they were within the far field a full
    rebuild moves anyway; a new or joined landmass, or a strait or sea opened
    or closed, routes the currents another way, and so does a coast moved
    over more than :data:`COAST_LOCAL_MAX_KM2`
    (docs/scientific-evidence/local-coasts-2-2026-11-11)."""
    from .sea_basins import water_components
    if ground is not None and edited is not None and (
            (gained & (edited <= 0.0)).any() or (lost & (ground <= 0.0)).any()):
        # Sea cut off by the edit stays below the datum as a hollow
        # (sea_basins.land_mask), and a hollow opened to the sea floods: a
        # lake made or drained, whole, however far it reaches from the edit.
        return Text("the edit closes water off from the sea or opens a hollow to it, and "
                    "the lake that makes or drains is settled by a whole rebuild")
    if float(grid.cell_area_km2[gained | lost].sum()) > COAST_LOCAL_MAX_KM2:
        return Text("the edit moves the coast, which reaches the ocean currents "
                    "and the planet's air")
    after = (before | gained) & ~lost
    for mask_before, mask_after, text in (
            (before, after, "the edit makes, joins or splits a landmass, which the ocean "
                            "currents and the planet's air answer"),
            (~before, ~after, "the edit opens or closes a strait or a sea, which the ocean "
                              "currents answer")):
        if (len(water_components(grid, mask_before)[1])
                != len(water_components(grid, mask_after)[1])):
            return Text(text)
    return None


def _changes(stored: Mapping[str, Any], effective: Mapping[str, Any]
             ) -> Dict[str, Dict[str, List[Dict[str, Any]]]]:
    """Per bucket: operations added, and earlier ones changed or removed."""
    out = {}
    for bucket in EDIT_BUCKETS:
        before = {op.get("id"): op for op in stored.get(bucket) or [] if isinstance(op, Mapping)}
        after = [op for op in effective.get(bucket) or [] if isinstance(op, Mapping)]
        after_ids = {op.get("id") for op in after}
        added = [dict(op) for op in after if op.get("id") not in before]
        changed = [dict(op) for op in after
                   if op.get("id") in before and before[op.get("id")] != op]
        removed = [dict(op) for key, op in before.items() if key not in after_ids]
        reordered = (not added and not changed and not removed
                     and [op.get("id") for op in after] != list(before))
        out[bucket] = {"added": added, "changed": changed, "removed": removed,
                       "reordered": bool(reordered)}
    return out


def _region_readings(regions: Iterable[Mapping[str, Any]]):
    from .region_briefs import normalise_region, read_region
    for index, raw in enumerate(regions or ()):
        region = normalise_region(raw, index)
        if region is not None and region["enabled"]:
            yield region, read_region(region)


def _plume(grid, seeds: np.ndarray, winds: List[Tuple[np.ndarray, np.ndarray]],
           decay_km: float) -> np.ndarray:
    """Cells downwind of ``seeds`` along each season's wind, to ``decay_km``."""
    rows, cols = np.nonzero(seeds)
    out = seeds.copy()
    if not len(rows):
        return out
    # Every cell would be thousands of rays on a long range; a ray every
    # other cell along it reaches the same ground.
    if len(rows) > 4000:
        keep = np.linspace(0, len(rows) - 1, 4000).astype(int)
        rows, cols = rows[keep], cols[keep]
    cell_km = math.pi * grid.radius_km / grid.h
    distances = np.arange(0.0, decay_km + cell_km, cell_km * 0.5)
    for u, v in winds:
        east = np.asarray(u, dtype=float)[rows, cols]
        north = np.asarray(v, dtype=float)[rows, cols]
        speed = np.hypot(east, north)
        moving = speed > 0.1
        if not moving.any():
            continue
        heading = np.arctan2(north[moving], east[moving])
        r0, c0 = rows[moving].astype(float), cols[moving].astype(float)
        dlon = np.asarray(grid.dlon_km)[rows[moving], cols[moving]]
        for turn in (-WANDER_DEG, 0.0, WANDER_DEG):
            angle = heading + math.radians(turn)
            de = np.cos(angle)[:, None] * distances[None, :]
            dn = np.sin(angle)[:, None] * distances[None, :]
            rr = np.rint(r0[:, None] - dn / grid.dlat_km).astype(np.int64)
            cc = np.rint(c0[:, None] + de / dlon[:, None]).astype(np.int64) % grid.w
            inside = (rr >= 0) & (rr < grid.h)
            out[rr[inside], cc[inside]] = True
    return out


def _dilate(mask: np.ndarray, cells: int) -> np.ndarray:
    out = mask.copy()
    for _ in range(int(cells)):
        grown = out | np.roll(out, 1, axis=1) | np.roll(out, -1, axis=1)
        grown[1:] |= out[:-1]
        grown[:-1] |= out[1:]
        out = grown
    return out


def _needs_global_rain(grid, relief_change, winds, config):
    """Decide before launching *either* local climate job.

    The plume follows the old seasonal surface winds. A range in the
    westerlies can turn a storm track out of that plume. A full year of
    consistent winds (trades or westerlies) carries a moderate range's rain
    along its old plume, so a local window holds it; very extensive or very
    tall ranges, missing wind frames and seasonal reversals keep the
    conservative whole-planet fallback.
    """
    barrier = relief_change >= BARRIER_CHANGE_M
    if np.count_nonzero(barrier) < 4:
        return False
    area = grid.cell_area_km2[barrier].sum()
    if area < BARRIER_AREA_KM2:
        return False
    if (area >= BARRIER_LOCAL_AREA_KM2 or relief_change[barrier].max() >= 2 * BARRIER_CHANGE_M
            or config.get("world_shape") != "globe"
            or config.get("illumination_mode") == "fixed"
            or config.get("spin_orbit_resonance") != "none"
            or config.get("rotation_direction") == "retrograde" or len(winds) < 4):
        return True
    west = all(np.all(u[barrier] < 0) for u, _ in winds)
    eastward = all(np.all(u[barrier] > 0) for u, _ in winds)
    return not (west or eastward)


def _season_winds(saved, shape) -> List[Tuple[np.ndarray, np.ndarray]]:
    """Each season's surface wind on the full grid, from the saved frames."""
    winds = []
    names = sorted({key[len("season_"):-len("_wind_u")] for key in saved.files
                    if key.startswith("season_") and key.endswith("_wind_u")})
    for name in names:
        u = np.asarray(saved[f"season_{name}_wind_u"], dtype=float)
        v = np.asarray(saved[f"season_{name}_wind_v"], dtype=float)
        ry = max(1, shape[0] // u.shape[0])
        rx = max(1, shape[1] // u.shape[1])
        u = np.repeat(np.repeat(u, ry, axis=0), rx, axis=1)[:shape[0], :shape[1]]
        v = np.repeat(np.repeat(v, ry, axis=0), rx, axis=1)[:shape[0], :shape[1]]
        winds.append((u, v))
    if not winds and "wind_u" in saved.files:
        winds.append((np.asarray(saved["wind_u"], float), np.asarray(saved["wind_v"], float)))
    return winds


def _area(grid, mask: np.ndarray, land: np.ndarray) -> Dict[str, Any]:
    land_area = float(grid.cell_area_km2[land].sum()) or 1.0
    return {"cells": int(mask.sum()),
            "area_km2": round(float(grid.cell_area_km2[mask].sum()), 1),
            "share_of_land": round(float(grid.cell_area_km2[mask & land].sum()) / land_area, 5)}


def _downstream(receiver: np.ndarray, start: np.ndarray) -> np.ndarray:
    """``start`` and every cell its channels run on to along ``receiver``."""
    receiver = np.asarray(receiver, dtype=np.int64).reshape(-1)
    reached = np.asarray(start, dtype=bool).reshape(-1).copy()
    frontier = np.nonzero(reached)[0]
    while frontier.size:
        onward = receiver[frontier]
        onward = onward[(onward >= 0) & (onward < reached.size)]
        onward = np.unique(onward[~reached[onward]])
        reached[onward] = True
        frontier = onward
    return reached.reshape(np.shape(start))


def captured_courses(saved_receiver: np.ndarray, receiver: np.ndarray,
                     lake_ids: Iterable[np.ndarray] = (),
                     reaches: Iterable[Iterable[Mapping[str, Any]]] = ()) -> np.ndarray:
    """Every course a channel the edit turned another way runs along.

    A cell whose channel now runs on to another cell than the saved world's
    (``channel_receiver``) can carry its river into a neighbouring basin the
    footprint never held: a capture. Its new course down to the sea or a
    closed lake is where the river now runs, its old course where it no
    longer does. Each lake either crosses (``lake_ids``, saved and rebuilt)
    is taken whole, and so is each river reach on them (``reaches``, saved and
    rebuilt ``river_reaches``): a channel is sized by the largest flow along
    its reach, down to the confluence it ends at, so a tributary meeting the
    captured river is widened along its whole length. Known only once the
    rebuild has routed the edited ground.
    """
    saved_receiver = np.asarray(saved_receiver, dtype=np.int64)
    receiver = np.asarray(receiver, dtype=np.int64).reshape(saved_receiver.shape)
    return courses_from(saved_receiver != receiver, saved_receiver, receiver, lake_ids, reaches)


def courses_from(start: np.ndarray, saved_receiver: np.ndarray, receiver: np.ndarray,
                 lake_ids: Iterable[np.ndarray] = (),
                 reaches: Iterable[Iterable[Mapping[str, Any]]] = ()) -> np.ndarray:
    """``start`` and the courses its water runs along, saved and rebuilt,
    with each lake they cross and each river reach on them, as
    :func:`captured_courses` takes them."""
    saved_receiver = np.asarray(saved_receiver, dtype=np.int64)
    receiver = np.asarray(receiver, dtype=np.int64).reshape(saved_receiver.shape)
    start = np.asarray(start, dtype=bool).reshape(saved_receiver.shape)
    courses = _downstream(saved_receiver, start) | _downstream(receiver, start)
    if not courses.any():
        return courses
    for ids in lake_ids:
        ids = np.asarray(ids, dtype=np.int64).reshape(courses.shape)
        crossed = np.unique(ids[courses])
        # Lakes are numbered from 0; -1 is no lake.
        crossed = crossed[crossed >= 0]
        if len(crossed):
            courses |= np.isin(ids, crossed)
    flat = courses.reshape(-1)
    along = np.zeros(flat.shape, dtype=bool)
    for rows in reaches:
        for reach in rows or ():
            path = np.asarray(reach.get("path", ()), dtype=np.int64).reshape(-1)
            path = path[(path >= 0) & (path < flat.size)]
            if path.size and flat[path].any():
                along[path] = True
    return courses | along.reshape(courses.shape)


def _towns(world_dir: str, ground: np.ndarray) -> List[Dict[str, Any]]:
    """The settlements standing in ``ground`` or within the settlement margin."""
    from .manifest import read_json
    summary = read_json(os.path.join(world_dir, "world_summary.json"), {}) or {}
    reach = _dilate(ground, SETTLEMENT_MARGIN_CELLS)
    towns = []
    for key in ("cradles", "secondary_centres", "towns"):
        for town in summary.get(key) or []:
            try:
                row, col = int(town["row"]), int(town["col"])
            except (KeyError, TypeError, ValueError):
                continue
            if 0 <= row < reach.shape[0] and 0 <= col < reach.shape[1] and reach[row, col]:
                towns.append({"kind": key, "row": row, "col": col,
                              "lat": town.get("lat"), "lon": town.get("lon")})
    return towns


class Influence:
    """The analysis: masks for the rebuild, and a report for the author."""

    def __init__(self, report: Dict[str, Any], masks: Dict[str, np.ndarray],
                 delta: Optional[np.ndarray] = None,
                 operations: Optional[List[Dict[str, Any]]] = None):
        self.report = report
        self.masks = masks
        self.delta = delta
        # The pending terrain operations ``delta`` measures, for a local
        # rebuild to measure again on the ground a full rebuild sculpts
        # (world/local_rebuild.sculpted_ground).
        self.operations = list(operations or [])
        # The cells :meth:`widen` took into the footprints, all calls together.
        self.widened: Optional[np.ndarray] = None

    @property
    def local(self) -> bool:
        return self.report.get("decision") == "local"

    def widen(self, world_dir: str, grid, land: np.ndarray, cells: np.ndarray, *,
              reason: str = ("a river the edit turns into another channel, along its old and "
                             "new course and the lakes and river reaches on them")) -> np.ndarray:
        """Take ``cells`` (a captured river's courses, :func:`captured_courses`,
        or a delta a local rebuild built, ``reason`` says which) into the water
        and ground footprints, so the peoples, the roads and the ground's held
        readings beside them are read again; returns the cells added. The
        report's shares and towns follow."""
        cells = np.asarray(cells, dtype=bool)
        added = cells & ~self.masks["ground"]
        if not added.any():
            return added
        land = np.asarray(land, dtype=bool)
        self.masks["water"] = self.masks["water"] | cells
        self.masks["ground"] = ground = self.masks["ground"] | cells
        components = self.report["components"]
        components["water"].update(_area(grid, self.masks["water"], land))
        components["water"]["reasons"].append(reason)
        # Every cell any widening took in, not the last one's: a rebuild
        # widens for a captured river and for the ground its repair moved.
        self.widened = added if self.widened is None else self.widened | added
        components["water"]["captured"] = _area(grid, self.widened, land)
        components["ground"].update(_area(grid, ground, land))
        towns = _towns(world_dir, ground)
        components["settlements"].update({"towns": len(towns), "places": towns[:64]})
        self.report["share_of_land"] = components["ground"]["share_of_land"]
        self.report["share_of_world"] = round(
            float(grid.cell_area_km2[ground].sum() / grid.total_area_km2), 5)
        return added


def analyse(world_dir: str, stored: Mapping[str, Any], effective: Mapping[str, Any], *,
            check_saved_ground: bool = True) -> Influence:
    """The influence of the edits ``effective`` adds to ``stored`` on the saved world."""
    from .sculpt_preview import calculate_delta
    from .sea_basins import land_mask
    from .local_regeneration import _mask_for_operation
    from .region_briefs import terrain_operations, region_mask
    from .river_inclusion import VALLEY_CELLS, course_cells, is_line, replaces_course, shaped_lines
    from .drawn_rivers import river_cells
    from .manifest import read_json

    stored = normalise_overrides(dict(stored or {}))
    effective = normalise_overrides(dict(effective or {}))
    changes = _changes(stored, effective)
    blockers: List[Dict[str, str]] = []

    def block(code: str, text: str) -> None:
        if not any(row["code"] == code for row in blockers):
            blockers.append({"code": code, "reason": text})

    saved_config = read_json(os.path.join(world_dir, "world_config.json"), {}) or {}
    try:
        erosion_passes = int(saved_config.get("erosion_passes", 2) or 0)
    except (TypeError, ValueError):
        erosion_passes = 2
    if str(saved_config.get("terrain_heightmap_path") or "").strip():
        block("imported", Text("an imported map's land, rivers and biome guide are read from its "
                               "sheet on every rebuild"))
    for bucket in ("elevation_nudges", "region_briefs"):
        row = changes[bucket]
        if row["changed"] or row["removed"] or row["reordered"]:
            block("replay", Text("an earlier terrain edit or described region changed or was "
                                 "removed, so the ground is rebuilt from the first edit"))
    pending_nudges = [op for op in enabled_operations(changes["elevation_nudges"]["added"])]
    new_regions = changes["region_briefs"]["added"]
    region_terrain = terrain_operations(new_regions)

    with np.load(os.path.join(world_dir, "world_data.npz"), allow_pickle=False) as saved:
        fields = {name: np.asarray(saved[name]) for name in (
            "land", "drainage_basin_id", "lake_id", "depression_id", "temp_warmest",
            "ice_fraction", "delta_built_ground", "channel_receiver", "glacial_intensity",
            "temp_annual", "fjord_density") if name in saved.files}
        winds = _season_winds(saved, fields["land"].shape)
    grid, elevation, delta = calculate_delta(world_dir, pending_nudges + region_terrain)
    land = fields["land"].astype(bool)
    shape = land.shape
    ground_cover = np.zeros(shape, dtype=bool)
    valleys = np.zeros(shape, dtype=bool)
    height = np.abs(delta) > CHANGE_EPSILON_M
    new_elevation = elevation + delta

    # What each kind of edit touches directly.
    water_seeds = height.copy()
    reasons = {"water": [], "climate": [], "ground": []}
    if height.any():
        reasons["water"].append(f"{int(height.sum())} cells change height")
        gained, lost = coast_moved(grid, elevation, delta)
        if gained.any() or lost.any():
            reason = coast_reason(grid, land_mask(grid, elevation), gained, lost,
                                  elevation, new_elevation)
            if reason is not None:
                block("coast", reason)
            else:
                reasons["water"].append(
                    f"the coast moves on {int(gained.sum() + lost.sum())} cells")
    removals = changes["feature_removals"]
    from .lake_suggestions import is_fill
    if any(is_fill(op) for source in (stored, effective)
           for op in enabled_operations(source["feature_removals"])):
        block("lake_fill", Text("an authored lake level is settled by a whole rebuild"))
    for op in removals["added"] + removals["changed"] + removals["removed"]:
        if str(op.get("domain") or "") not in ("hydrology", "ecology"):
            continue
        if is_fill(op):
            continue
        if is_line(op):
            cells = np.zeros(shape, dtype=bool)
            for row, col in river_cells(op.get("points") or [], grid.w, grid.h):
                cells[row, col] = True
            if replaces_course(op):
                cells.reshape(-1)[course_cells(op["replaces"]["points"], grid.w, grid.h)] = True
            water_seeds |= cells
            reasons["water"].append("a river line")
            # A line cuts its valley in the erosion passes
            # (world/river_inclusion.carve_valleys). A local rebuild runs them
            # inside the footprint (world/local_rebuild.wear), so a new line
            # cuts its valley there; the valley of a line moved, switched off
            # or taken away is in the saved ground, and only a full rebuild
            # takes it out. A renamed line cuts the same valley.
            earlier = next((row for row in stored.get("feature_removals") or []
                            if isinstance(row, Mapping) and row.get("id") == op.get("id")), None)
            shaped = shaped_lines([op])
            if ((erosion_passes or shaped or shaped_lines([earlier])) and earlier is not None
                    and (op in removals["removed"]
                         or earlier.get("points") != op.get("points")
                         or earlier.get("valley_width_km") != op.get("valley_width_km")
                         or earlier.get("cut_depth_m") != op.get("cut_depth_m")
                         or earlier.get("enabled", True) != op.get("enabled", True))):
                block("valley", Text("a river line that was moved, switched off or taken away "
                                     "leaves a valley in the saved ground, which only a full "
                                     "rebuild takes out"))
            elif shaped and earlier is None:
                from .sphere import jump_flood_distance
                distance, _ = jump_flood_distance(grid, cells)
                valleys |= (cells | (distance < float(op["valley_width_km"]) / 2)) & land
            elif erosion_passes and earlier is None and op.get("enabled", True) is not False:
                # The valley's banks come down beside it: ground that changes
                # height, for the water and the air alike.
                valleys |= _dilate(cells, VALLEY_CELLS) & land
            continue
        try:
            mask, _evidence, _exact = _mask_for_operation(world_dir, grid, op)
        except (KeyError, TypeError, ValueError):
            block("geometry", Text("an edited river, lake or biome could not be found on the saved grid"))
            continue
        if op.get("domain") == "hydrology":
            water_seeds |= mask
            reasons["water"].append("a river or lake edit")
        else:
            ground_cover |= mask
            reasons["ground"].append("a biome edit")
    built = np.zeros(shape, dtype=bool)
    for region, reading in _region_readings(new_regions):
        mask = region_mask(grid, region)
        if reading.get("hydrology") == "sealed":
            built |= mask
        if reading.get("climate"):
            block("placed_climate", Text("a described region places a climate, which is "
                                         "steered with every other placed climate"))
        if reading.get("surface"):
            block("described_sand", Text("a described region names a desert's sand, which "
                                         "warms the air over it"))
        if reading.get("delta"):
            block("delta", Text("a described region asks for a delta, which is built with "
                                "the whole world's river mouths"))
        if reading.get("vegetation") or reading.get("wetland"):
            ground_cover |= mask
    if any(op.get("action") == "sea_level_rise" for op in pending_nudges):
        block("sea_level_rise", Text("a permanent sea-level rise changes the whole world's coasts"))
    from .coast_lasso import is_lasso
    if any(is_lasso(op) for op in pending_nudges):
        block("coast_lasso", Text("a coast lasso can change sea routes, so water is routed "
                                 "again around the reshaped shore"))
    if any(str(op.get("mode") or "") == "island_move" for op in pending_nudges):
        block("island_move", Text("a moved island takes its coast, its rain and its rivers to "
                                  "another part of the world, which the whole planet's air and "
                                  "sea answer"))
    if any(str(op.get("mode") or "") == "archipelago" for op in pending_nudges):
        block("archipelago", Text("an archipelago raises islands and shallow shelves, changing "
                                  "the coast, rain and rivers around them"))
    if any(str(op.get("mode") or "") == "plate_motion" for op in pending_nudges):
        block("plate_motion", Text("a plate's new motion reshapes the land along every boundary "
                                   "of that plate, so the world is rebuilt from its plates up"))
    if any(str(op.get("mode") or "") == "mountain_guide" for op in pending_nudges + region_terrain):
        block("mountain_guide", Text("a mountain guide moves where the plates raise their "
                                     "ranges, so the world is rebuilt from its plates up"))
    for op in pending_nudges:
        if str(op.get("mode") or "") == "built_island":
            # Paved and sealed: the water and the ground cover change under it.
            from .built_islands import island_mask
            cells = island_mask(grid, op)
            built |= cells
            ground_cover |= cells
    if built.any():
        water_seeds |= built
        reasons["water"].append("built ground")
    stroke_cover = np.zeros(shape, dtype=bool)
    for op in pending_nudges:
        if str(op.get("mode") or "") == "stroke" and not height.any():
            try:
                stroke_cover |= _mask_for_operation(world_dir, grid, op)[0]
            except (KeyError, TypeError, ValueError):
                pass
    ground_cover |= stroke_cover

    if valleys.any():
        water_seeds |= valleys
        reasons["water"].append(f"a new river line's valley on {int(valleys.sum())} cells")

    # Climate: the lapse rate on the changed cells, rain and its shadow downwind.
    relief_change = np.abs(np.maximum(new_elevation, 0.0) - np.maximum(elevation, 0.0))
    if _needs_global_rain(grid, relief_change, winds, saved_config):
        block("climate_barrier", Text("this change in relief can shift rain far beyond the edited area"))
    climate_seeds = (relief_change >= CLIMATE_MIN_HEIGHT_M) | valleys
    climate = np.zeros(shape, dtype=bool)
    if climate_seeds.any():
        temperature = _dilate(height | valleys, 2)
        plume = _plume(grid, climate_seeds, winds, CLIMATE_DECAY_KM)
        cell_km = math.pi * grid.radius_km / grid.h
        climate = temperature | _dilate(plume, max(1, int(round(200.0 / cell_km))))
        reasons["climate"].append(
            f"temperature on {int(temperature.sum())} cells; rain and its shadow along "
            f"the season winds to {CLIMATE_DECAY_KM:,.0f} km")
        # Ice on the edited ground, or ground raised to where summers keep
        # snow, is solved again in the climate's window under the saved
        # world's ice-cover calibration (world/local_climate.py), as its rain
        # is under the saved rain's.
        reasons["water"].append("rain changes under the climate's footprint")
    # Ground the last ice age's glaciers wore, or would grow on, is worn
    # again by them inside the footprint (world/local_rebuild.glaciate_again),
    # on the first climate cooled or warmed by the lapse rate where the edit
    # moved the ground and with the ice's flux scale held at the saved world's.
    # A trough the outlet glaciers cut below the sea beside the edit is cut
    # or left by the first climate there, which only a full rebuild solves.
    # Farther off, the glaciation the local rebuild runs again over the
    # whole planet answers for the edit's own ice, and refuses if a trough
    # anywhere is cut or filled; the edit's rain and shadow downwind moved
    # the full rebuild's temperature at the troughs by 0.01 C or less,
    # 155 to 712 km away, and local and full troughs agreed within 2.5 m
    # (docs/scientific-evidence/local-ice-troughs-2026-11-11).
    glacial = fields.get("glacial_intensity")
    fjords = fields.get("fjord_density")
    if glacial is not None and fjords is not None and height.any():
        from .glaciation import ICE_COVER_INTENSITY
        worn = _dilate(height, 1) & land & (np.asarray(glacial) > ICE_COVER_INTENSITY)
        troughs = (np.asarray(fjords) >= FJORD_TROUGH_DENSITY) & ~land
        cell_km = math.pi * grid.radius_km / grid.h
        reach = max(1, int(round(FJORD_TROUGH_REACH_KM / cell_km)))
        if worn.any() and np.any(_dilate(height, reach) & troughs):
            block("glacial_history", Text("the edit reshapes ground the glaciers of the last ice age "
                                          "wore beside a fjord they cut below the sea, and whether "
                                          "they cut it follows the climate the edit changes, which "
                                          "only a full rebuild solves first"))

    # Water: whole basins, through open lakes to their outlet.
    basin_id = fields["drainage_basin_id"].astype(np.int64)
    seeds = _dilate(water_seeds | climate, 1) & land
    basins = np.unique(basin_id[seeds])
    basins = basins[basins > 0]
    # The sea floor the edit raises or lowers too: the local rebuild wears the
    # edit inside this footprint (world/local_rebuild.wear) and keeps the
    # saved ground outside it, so a sculpt reaching out under the sea would
    # lose its offshore part there.
    water = (np.isin(basin_id, basins) & land) | (water_seeds & land) | height
    # A delta the world built splits its river among arms that reach the sea
    # as basins of their own: the whole fan, and the basins of its arms.
    fan = fields.get("delta_built_ground")
    if fan is not None and fan.any():
        fan = np.asarray(fan, dtype=bool)
        reached = _dilate(water, 1) & fan
        while True:
            grown = (_dilate(reached, 1) & fan) | reached
            if np.array_equal(grown, reached):
                break
            reached = grown
        if reached.any():
            arms = np.unique(basin_id[_dilate(reached, 1) & land])
            water |= (np.isin(basin_id, arms[arms > 0]) & land) | reached
    # The sea cells their rivers run out into: a mouth's discharge is the basin's,
    # and it is carried on offshore along the saved channels.
    water |= _dilate(water, 1) & ~land
    receiver = fields.get("channel_receiver")
    if receiver is not None:
        water = _downstream(receiver, water)
    for name in ("lake_id", "depression_id"):
        ids = fields.get(name)
        if ids is None:
            continue
        ids = ids.astype(np.int64)
        touched = np.unique(ids[_dilate(height | valleys, 1)])
        # Lakes and hollows are numbered from 0 (the first lake, often a
        # world's only one, was left out); -1 is none.
        touched = touched[touched >= 0]
        if len(touched):
            water |= np.isin(ids, touched)
            if name == "lake_id":
                reasons["water"].append(f"{len(touched)} lake(s) whose hollow changed")

    ground = climate | water | ground_cover
    if ground_cover.any():
        reasons["ground"].append("painted or described ground cover")
    reasons["ground"].append("the union of the climate and water footprints")

    # Settlements standing in it, or near enough to score differently.
    towns = _towns(world_dir, ground)
    history = os.path.isfile(os.path.join(world_dir, "history_run.json"))

    share = _area(grid, ground, land)["share_of_land"]
    if share >= LOCAL_LAND_SHARE:
        block("too_large", Text("the edit reaches {share} of the land, more than {limit}",
                                share=f"{share:.0%}", limit=f"{LOCAL_LAND_SHARE:.0%}"))
    if not ground.any() and not blockers:
        block("nothing", Text("nothing the simulation reads changes"))
    if check_saved_ground and not any(row["code"] in ("replay", "nothing") for row in blockers):
        reason = saved_ground_reason(world_dir, stored)
        if reason:
            block("updated" if isinstance(reason, Text) else "saved_ground", reason)

    report = {
        "schema_version": 1,
        "decision": "full" if blockers else "local",
        "blockers": blockers,
        "share_of_land": share,
        "share_of_world": round(float(grid.cell_area_km2[ground].sum() / grid.total_area_km2), 5),
        "threshold_share_of_land": LOCAL_LAND_SHARE,
        "climate_decay_km": CLIMATE_DECAY_KM,
        "components": {
            "water": {**_area(grid, water, land), "basins": int(len(basins)),
                      "reasons": reasons["water"],
                      "method": "whole drainage basins of the changed cells and of the climate's footprint, through open lakes to their outlet, and every lake or hollow the edit touches"},
            "climate": {**_area(grid, climate, land), "reasons": reasons["climate"],
                        "method": "lapse-rate temperature on the changed cells; orographic rain and its shadow along each season's wind to the decay length"},
            "ground": {**_area(grid, ground, land), "reasons": reasons["ground"],
                       "method": "biomes, soils, resources, dunes and aquifers: the union of the climate and water footprints"},
            "settlements": {"towns": len(towns), "places": towns[:64],
                            "margin_cells": SETTLEMENT_MARGIN_CELLS,
                            "method": "towns in the footprint or within its margin are placed again; every other town, the roads between them and every realm none of whose towns move are held as saved"},
            "living_history": {"out_of_date": history,
                               "method": "never run again by a rebuild; a run reads as out of date until the author runs it"},
        },
    }
    masks = {"water": water, "climate": climate, "ground": ground, "height": height,
             "built": built}
    return Influence(report, masks, delta, pending_nudges + region_terrain)


def saved_ground_reason(world_dir: str, stored: Mapping[str, Any]) -> str:
    """Why the saved ground cannot carry a local rebuild; empty when it can.

    Ground another version of CartoVox made differently is said once, as
    what it is and what happens next (a ``Text``); every other reason is the
    saved ground's own.
    """
    from .stage_checkpoint import GROUND_CODE_REASON, would_resume_terrain
    ok, reason = would_resume_terrain(world_dir, stored)
    if ok:
        return ""
    if reason == GROUND_CODE_REASON:
        return Text("this version of CartoVox makes the ground differently from the one "
                    "that saved this world's, so this rebuild solves the whole world once; "
                    "edits after it rebuild only the area they reach")
    return f"the saved ground cannot be read back: {reason}"
