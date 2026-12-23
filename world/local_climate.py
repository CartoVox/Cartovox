"""The climate of a window around an edit, solved again inside the saved world.

A sculpted ridge changes the air over it and downwind of it; it does not change
the planet's water budget, its ocean currents or the rain on the far side of
the world. A full rebuild nevertheless solves the whole planet again, and its
global calibrations (the rainfall scale that holds the planet's mean, the ice
cover held to its target) move every cell a little
(docs/scientific-evidence/local-rebuilds-2026-10-16). This module solves only a
window around the edit's climate footprint (world/edit_influence.py) with the
climate's own window solve (world/climate_window.py: ``Climate.run(window=,
boundary=)``), the saved world as its boundary:

* the window's moisture starts from and is held at the saved air (each
  season's ``moisture_frames``), the saved sea (currents and their surface
  temperature) stands, and rain is calibrated with the saved world's own scale;
* temperature, pressure and winds are the climate's own on the edited ground,
  the saved ones outside the window; the ice is the climate's own on it too,
  under the saved world's ice-cover calibration (its target offset), held as
  the rain's scale is;
* the window is solved twice, on the saved ground and on the edited one, and
  the edit's own change is laid on the saved climate: the ratio of the two
  rains (a change factor, the usual delta-change method of downscaling) and
  the difference of the two temperatures, pressures and winds. What the window
  cannot know about the world outside it is the same in both and cancels, so a
  cell the edit does not reach keeps its saved climate exactly rather than the
  window's millimetre of solver noise.

Only cells inside the footprint change; every change fades to nothing across
its last :data:`FOOTPRINT_TAPER_CELLS` cells, and a change smaller than its
floor (:data:`CHANGE_FLOOR` for rain) is no change.
"""

from __future__ import annotations

import copy
import math
import time
from typing import Any, Dict, Mapping, Optional, Tuple

import numpy as np

#: Relative rain change below which a cell keeps its saved rain exactly. The
#: far field of a full rebuild moves by more than this (the evidence).
CHANGE_FLOOR = 0.002
#: Temperature (°C), pressure (hPa) and wind (m/s) changes below these are no change.
TEMPERATURE_FLOOR_C = 1e-3
PRESSURE_FLOOR_HPA = 1e-3
WIND_FLOOR_MS = 1e-3
#: Ice cover (share) and sheet thickness (m) changes below these are no change.
ICE_FLOOR = {"ice_fraction": 1e-4, "ice_thickness_m": 0.5}
#: The change factor is held inside these bounds.
RATIO_LIMITS = (0.2, 5.0)
#: Rain below this share of the window's mean is read as no rain when the
#: change factor is taken, so a dry cell does not swing on noise.
RATIO_FLOOR_SHARE = 0.01
#: Every change fades to nothing across the footprint's last cells.
FOOTPRINT_TAPER_CELLS = 3
#: Window kept around the climate footprint (km). The footprint already runs
#: downwind to the decay length; with this the window reaches about 1,500 km
#: past a mountain, which keeps a mountain-sized edit within about 5% of a
#: whole-planet solve (docs/scientific-evidence/climate-algorithms-2026-10-16).
WINDOW_MARGIN_KM = 300.0
#: The annual and seasonal rain's final smoothing (Climate.run).
RAIN_MIXING = (1 - (1 - .4) ** 3, (1, 1, 1))
MIXING_REACH = 3


def _dilate(mask: np.ndarray, cells: int, east_west=None) -> np.ndarray:
    """``mask`` grown ``cells`` cells each way, and row ``j`` a further
    ``east_west[j]`` cells along itself (longitude wrapping)."""
    out = mask.copy()
    for _ in range(int(cells)):
        grown = out | np.roll(out, 1, axis=1) | np.roll(out, -1, axis=1)
        grown[1:] |= out[:-1]
        grown[:-1] |= out[1:]
        out = grown
    if east_west is None:
        return out
    w = out.shape[1]
    for j in np.flatnonzero((np.asarray(east_west) > 0) & out.any(axis=1)):
        r = int(east_west[j])
        if 2 * r + 1 >= w:
            out[j] = True
            continue
        padded = np.concatenate([out[j, w - r:], out[j], out[j, :r]]).astype(np.int64)
        total = np.concatenate([[0], np.cumsum(padded)])
        out[j] = (total[2 * r + 1:] - total[:w]) > 0
    return out


def _mixing_reach_east_west(grid):
    """Per row, the cells east-west the rain's final smoothing reaches past
    ``MIXING_REACH``: three standard deviations of the spread that makes it
    isotropic in km (GR3, ``moisture_transport.zonal_variance``)."""
    from .moisture_transport import zonal_variance
    variance = zonal_variance(grid, *RAIN_MIXING)
    if variance is None:
        return None
    return np.minimum(np.ceil(3.0 * np.sqrt(variance)), grid.w).astype(np.int64)


def _inner_taper(mask: np.ndarray, cells: int) -> np.ndarray:
    """1 deep inside ``mask``, falling to 0 at its edge over ``cells`` cells, 0 outside."""
    depth = np.zeros(mask.shape)
    current = mask.copy()
    for step in range(1, cells + 1):
        depth[current] = step
        shrunk = current & np.roll(current, 1, axis=1) & np.roll(current, -1, axis=1)
        shrunk[1:] &= current[:-1]
        shrunk[:-1] &= current[1:]
        shrunk[0] = shrunk[-1] = False
        current = shrunk
    depth[current] = cells + 1
    return np.clip((depth - 0.5) / (cells + 0.5), 0.0, 1.0)


def window_around(grid, footprint: np.ndarray, margin_cells: int):
    """The ``ClimateWindow`` around ``footprint`` plus ``margin_cells``, and its cells."""
    from .climate_window import ClimateWindow
    rows, cols = np.nonzero(footprint)
    r0 = max(0, int(rows.min()) - margin_cells)
    r1 = min(grid.h, int(rows.max()) + 1 + margin_cells)
    occupied = np.unique(cols)
    extended = np.r_[occupied, occupied[0] + grid.w]
    gaps = np.diff(extended) - 1
    largest = int(np.argmax(gaps))
    start = int(occupied[(largest + 1) % len(occupied)])
    span = grid.w - int(gaps[largest])
    width = min(grid.w, span + 2 * margin_cells)
    c0 = (start - margin_cells) % grid.w if width < grid.w else 0
    window = ClimateWindow((r0, r1), (c0, c0 + width))
    inside = np.zeros(footprint.shape, dtype=bool)
    inside[r0:r1, np.arange(c0, c0 + width) % grid.w] = True
    return window, inside


def saved_boundary(clim, shape):
    """The saved climate as a window's boundary (world/climate_window.py).

    Raises ``ValueError`` when the saved climate has no settled air to hold.
    """
    from .climate import moisture_states_from_frames
    from .climate_window import ClimateBoundary
    from .stage_checkpoint import CheckpointMiss
    provenance = dict(getattr(clim, "moisture_provenance", None) or {})
    scale = provenance.get("precip_calibration_scale")
    solver = (provenance.get("solver") or {}).get("seasons") or {}
    try:
        seasons = dict(clim.seasons)
        fields = {}
        for name, season in seasons.items():
            for tracer, plane in (season.get("moisture_frames") or {}).items():
                fields[f"season_{name}_moisture_{tracer}"] = plane
        held = {name: {"temperature": season["temperature"], "wind_u": season["wind_u"],
                       "wind_v": season["wind_v"], "precip_raw": season["precip_raw"]}
                for name, season in seasons.items()}
    except (CheckpointMiss, AttributeError, KeyError, TypeError) as exc:
        raise ValueError("the saved climate kept no settled air") from exc
    if scale is None or not fields:
        raise ValueError("the saved climate kept no settled air")
    phases = {name: (samples[0] or {}).get("end_phase", 0)
              for name, samples in solver.items() if samples}
    states = moisture_states_from_frames(fields, shape, list(seasons), phases)
    if set(states) != set(seasons):
        raise ValueError("the saved climate kept no settled air for every season")
    # The calibration each season read its dry ground in, so the window reads
    # the same (Climate._subcloud_keep).
    for name, samples in solver.items():
        ground = (samples[0] or {}).get("ground_scale") if samples else None
        if ground is not None and name in states:
            states[name] = [dict(state, ground_scale=float(ground)) for state in states[name]]
    offset = getattr(clim, "ice_target_temperature_offset_c", None)
    return ClimateBoundary(
        seasons={name: {"moisture_state": states[name], **held[name]} for name in seasons},
        precip_scale=float(scale), sst_anomaly=clim.sst_anomaly,
        current_u=clim.current_u, current_v=clim.current_v,
        ice_offset_c=None if offset is None else float(offset))


def _window(grid, cfg, clim, footprint: np.ndarray):
    """The window around ``footprint``, the saved boundary and the reach of
    the soil years the window's moisture reads."""
    cell_km = math.pi * grid.radius_km / grid.h
    window, inside = window_around(grid, footprint, int(math.ceil(WINDOW_MARGIN_KM / cell_km)))
    boundary = saved_boundary(clim, footprint.shape)
    # Evaporation is consumed only after the moisture solver crops its
    # source fields. Include its entire margin and any full-width polar
    # carrier rows, not merely the edit footprint or the visible window.
    from .climate_window import MoistureCrop, moisture_margin
    from .moisture_transport import eddy_offsets
    crop = MoistureCrop(grid, window, moisture_margin(
        grid, eddy_offsets(grid, cfg.eddy_length_km)))
    soil_reach = np.zeros(footprint.shape, dtype=bool)
    soil_reach[np.ix_(np.arange(crop.rows.start, crop.rows.stop), crop.cols)] = True
    return window, inside, boundary, soil_reach


class SavedSolve:
    """The window's solve on the saved ground, started before the edited
    ground is known (:func:`solve_saved_ahead`).

    It reads only the saved world and the climate footprint, which the
    ground's stages never widen, so a local rebuild starts it as it begins
    and the wear, the lakes and the rivers run beside it. :func:`solve`
    takes it only when the footprint, the saved ground and the saved land it
    was given are the ones it is asked about; otherwise it solves them again.
    """

    def __init__(self, grid, cfg, clim, old_elev: np.ndarray, old_land: np.ndarray,
                 footprint: np.ndarray):
        from .generation_performance import SidePool
        from .allocator import allocation_scope
        from .generation_performance import current_limit, worker_limit
        from .progress import active_check, cancel_scope
        self.clim, self.elev = clim, old_elev
        self.grid, self.cfg = grid, cfg
        self.land = np.array(old_land, dtype=bool, copy=True)
        self.footprint = np.array(footprint, dtype=bool, copy=True)
        check, limit = active_check(), current_limit()

        def scoped(fn, *args):
            with worker_limit(limit), allocation_scope(), cancel_scope(check):
                return fn(*args)

        # The edited ground needs the same saved soil years and boundary.
        # Expose them before starting the saved air so the two climates
        # can still overlap. One queue keeps the preparation first.
        pool = SidePool(max_workers=1, thread_name_prefix="local-climate-saved")
        self.inputs = pool.submit(scoped, _prepare, grid, cfg, clim, self.land, self.footprint)
        self._job = pool.submit(scoped, _saved_run, grid, cfg, clim, self.elev, self.land,
                                self.inputs)
        pool.shutdown(wait=False)

    def answers(self, grid, cfg, clim, old_elev: np.ndarray, old_land: np.ndarray,
                footprint: np.ndarray) -> bool:
        return (grid is self.grid and cfg is self.cfg and clim is self.clim
                and (old_elev is self.elev or np.array_equal(old_elev, self.elev))
                and np.array_equal(old_land, self.land)
                and np.array_equal(footprint, self.footprint))

    def result(self):
        return self._job.result()

    def drop(self) -> None:
        # Not wanted: it runs to its end on its own thread, and is let go.
        self._job.cancel()
        self.inputs.cancel()


#: What :func:`solve` lays on the saved climate from a window's air.
_SEASON_AIR = ("precip_raw", "temperature", "pressure", "wind_u", "wind_v")
_YEAR_AIR = ("temp_annual", "temp_warmest", "temp_coldest", "ocean_evaporation_mm",
             "land_evapotranspiration_mm", "ice_fraction", "ice_thickness_m")

#: The saved climate a process of its own holds between its two calls.
_HELD: list = []


def _hold(world: bytes) -> None:
    """Keep the saved climate in this process, with its window's soil years."""
    import pickle
    from .ground_products import unpacked_grid
    grid, cfg, clim, land, footprint = pickle.loads(world)
    grid = unpacked_grid(grid)
    _HELD[:] = [grid, cfg, clim, land, footprint, _prepare(grid, cfg, clim, land, footprint)]


def _let_go() -> None:
    _HELD.clear()


def _solve_held(elev, land, narrow: bool, cores: int, world: Optional[bytes] = None) -> Tuple[Any, ...]:
    """The window's air over ``elev``, on the held climate (or ``world``,
    :func:`_hold`'s) and the saved coast, or the edited world's ``land``.
    ``narrow`` drives it from the strip round the window (climate_strip).
    Only the cells of the window's reach come back."""
    from . import climate_strip
    from .climate import Climate
    from .generation_performance import lent_cores
    with lent_cores(cores):
        if world is not None:
            _hold(world)
        grid, cfg, clim, saved_land, footprint, prepared = _HELD
        window, inside, boundary, soil_reach, evaporation = prepared
        strip = climate_strip.strip_around(grid, cfg, clim, window) if narrow else None
        if land is not None and not np.array_equal(land[soil_reach], saved_land[soil_reach]):
            from .soil_water import climate_evaporation
            evaporation = climate_evaporation(grid, cfg, clim, land, precip_scale=boundary.precip_scale,
                                              within=soil_reach)
        land = saved_land if land is None else land
        if strip is not None:
            air = climate_strip.run(strip, cfg, clim, elev, land, boundary, evaporation)
        else:
            air = Climate(grid, cfg, elev, land, orbital_state=clim.orbital_state).run(
                window=window, boundary=boundary, land_evaporation=evaporation)
    reach = footprint & inside

    def cells(value):
        return None if value is None else np.asarray(value)[reach]
    return (window, inside, float(boundary.precip_scale), soil_reach,
            int(strip[0].grid.w) if strip is not None else None,
            {name: {key: cells(season[key]) for key in _SEASON_AIR} for name, season in air.seasons.items()},
            {name: cells(getattr(air, name, None)) for name in _YEAR_AIR})


class ReaderSolve:
    """The window's two solves in a local rebuild's readers
    (world/publication_readers.py): the saved ground's at once, as
    :class:`SavedSolve` starts it, and the edited ground's when it is known,
    neither taking turns with the build under the interpreter lock.

    :func:`solve` finds here the air each was asked for, or solves the pair
    itself when a reader was lost.
    """

    def __init__(self, readers, grid, cfg, clim, old_elev, old_land, footprint):
        import pickle
        from types import SimpleNamespace
        from .generation_performance import build_cores
        from .ground_products import packed_grid
        self.grid, self.cfg, self.clim = grid, cfg, clim
        self.elev = old_elev
        self.land = np.array(old_land, dtype=bool, copy=True)
        self.footprint = np.array(footprint, dtype=bool, copy=True)
        self.readers = readers
        # The build itself runs on one core or two meanwhile.
        self.cores = max(1, build_cores() // 2)
        world = pickle.dumps((packed_grid(grid), cfg, SimpleNamespace(**vars(clim)), self.land, self.footprint),
                             protocol=pickle.HIGHEST_PROTOCOL)
        self._saved = readers.submit("ground", "local_climate", "_solve_held", None,
                                     old_elev, None, True, self.cores, world)
        readers.submit("goods", "local_climate", "_hold", None, world)

        self._spent = False

    def answers(self, *question) -> bool:
        # The lanes let the climate go after one pair.
        return not self._spent and SavedSolve.answers(self, *question)

    def drop(self) -> None:
        """Not wanted, or done: each lane lets the climate go after its call."""
        self._spent = True
        for lane in ("ground", "goods"):
            self.readers.submit(lane, "local_climate", "_let_go", None)

    def both(self, new_elev, new_land):
        """The airs of the saved and the edited ground, or None when they
        must be solved here. ``new_land`` is the edited coast when it moved:
        neither is then driven from the strip."""
        from .publication_readers import result_or

        def ask(lane, elev, land):
            return self.readers.submit(lane, "local_climate", "_solve_held", None,
                                       elev, land, new_land is None, self.cores)
        new = ask("goods", new_elev, new_land)
        old = self._saved if new_land is None else ask("ground", self.elev, None)
        self.drop()
        old, new = result_or(old, lambda: None), result_or(new, lambda: None)
        return None if old is None or new is None else (old, new)


def _on_map(air, reach: np.ndarray):
    """A window's air from a reader, laid back on the world's grid; what lies
    outside its reach is never read."""
    from types import SimpleNamespace
    seasons, year = air

    def full(cells):
        if cells is None:
            return None
        out = np.zeros(reach.shape, dtype=cells.dtype)
        out[reach] = cells
        return out
    return SimpleNamespace(seasons={name: {key: full(cells) for key, cells in season.items()}
                                    for name, season in seasons.items()},
                           **{name: full(cells) for name, cells in year.items()})


def _prepare(grid, cfg, clim, land, footprint):
    from .soil_water import climate_evaporation
    window, inside, boundary, soil_reach = _window(grid, cfg, clim, footprint)
    evaporation = climate_evaporation(grid, cfg, clim, land,
                                      precip_scale=boundary.precip_scale, within=soil_reach)
    return window, inside, boundary, soil_reach, evaporation


def _saved_run(grid, cfg, clim, old_elev, old_land, inputs):
    from .climate import Climate
    from . import climate_strip
    window, _, boundary, _, evaporation = inputs.result()
    strip = climate_strip.strip_around(grid, cfg, clim, window)
    if strip is not None:
        return climate_strip.run(strip, cfg, clim, old_elev, old_land, boundary, evaporation)
    return Climate(grid, cfg, old_elev, old_land, orbital_state=clim.orbital_state).run(
        window=window, boundary=boundary, land_evaporation=evaporation)


def solve_saved_ahead(grid, cfg, clim, old_elev: np.ndarray, old_land: np.ndarray,
                      footprint: np.ndarray, readers=None):
    """The saved ground's window solve started on a worker thread, when the
    two solves would run side by side anyway (memory allows); else None."""
    from .generation_performance import workers_for
    if not np.any(footprint) or workers_for(cfg) <= 1:
        return None
    if readers is not None and readers.count > 1:
        import pickle
        from .stage_checkpoint import CheckpointMiss
        try:
            return ReaderSolve(readers, grid, cfg, clim, old_elev, old_land, footprint)
        except (pickle.PicklingError, TypeError, AttributeError, CheckpointMiss):
            pass  # a climate that cannot be handed over is solved here
    return SavedSolve(grid, cfg, clim, old_elev, old_land, footprint)


def _solve_pair(grid, cfg, clim, old_elev, new_elev, lands, footprint, *, moved: bool,
                ahead: Optional[SavedSolve]):
    """Both solves of :func:`solve` in this process."""
    from .climate import Climate
    from . import climate_strip
    from .soil_water import climate_evaporation
    prepared = (ahead.inputs.result() if ahead is not None
                else _prepare(grid, cfg, clim, lands["new"], footprint))
    window, inside, boundary, soil_reach, new_soil = prepared
    strip = climate_strip.strip_around(grid, cfg, clim, window) if not moved else None
    # A moving coast invalidates the speculative strip. Only a change
    # inside the actual soil halo needs a second pair of soil years.
    evaporation = {"new": new_soil, "old": new_soil}
    if moved and not np.array_equal(
            lands["old"][soil_reach], lands["new"][soil_reach]):
        evaporation["old"] = climate_evaporation(
            grid, cfg, clim, lands["old"], precip_scale=boundary.precip_scale, within=soil_reach)

    def run(key, elev):
        if strip is not None:
            return climate_strip.run(strip, cfg, clim, elev, lands[key], boundary, evaporation[key])
        return Climate(grid, cfg, elev, lands[key], orbital_state=clim.orbital_state).run(
            window=window, boundary=boundary, land_evaporation=evaporation[key])

    # The two solves are independent: side by side when memory allows, as the
    # climate's own seasons are (world/generation_performance.py).
    from .generation_performance import workers_for
    if ahead is not None:
        runs = {"new": run("new", new_elev), "old": ahead.result()}
    elif workers_for(cfg) > 1:
        from .generation_performance import SidePool
        from .allocator import allocation_scope
        from .progress import active_check, cancel_scope
        check = active_check()

        def scoped(key, elev):
            with allocation_scope(), cancel_scope(check):
                return run(key, elev)

        with SidePool(max_workers=2, thread_name_prefix="local-climate") as pool:
            runs = dict(zip(("old", "new"), pool.map(scoped, ("old", "new"),
                                                     (old_elev, new_elev))))
    else:
        runs = {"old": run("old", old_elev), "new": run("new", new_elev)}
    return (window, inside, float(boundary.precip_scale), soil_reach,
            int(strip[0].grid.w) if strip is not None else None, runs)


def solve(grid, cfg, clim, old_elev: np.ndarray, new_elev: np.ndarray,
          land: np.ndarray, footprint: np.ndarray, *, step=None,
          old_land: Optional[np.ndarray] = None,
          ahead: Optional[SavedSolve] = None) -> Tuple[Any, Dict[str, Any]]:
    """The saved climate with the edit's climate footprint solved again.

    ``clim`` is the saved climate (read back from the saved ground) and is not
    changed; the result is a copy holding the new fields. ``land`` is the
    edited world's; ``old_land``, when given, the saved world's, which the
    saved ground is solved on (a local rebuild that drowned a valley again
    moved the coast). ``ahead``, the saved ground's solve already started
    (:func:`solve_saved_ahead`), is taken when it answers the same question.
    Raises ``ValueError`` when the saved climate cannot be a window's boundary.
    """
    from .moisture_transport import exchange_mix
    started = time.perf_counter()
    # The land evaporates what the saved world's soil did, season by season,
    # as the full rebuild's final solve evaporates its first solve's soil.
    lands = {"old": land if old_land is None else np.asarray(old_land, dtype=bool),
             "new": land}
    airs = None
    if isinstance(ahead, ReaderSolve):
        if ahead.answers(grid, cfg, clim, old_elev, lands["old"], footprint):
            airs = ahead.both(new_elev, None if old_land is None else lands["new"])
        else:
            ahead.drop()
        ahead = None
    if ahead is not None and (old_land is not None or not ahead.answers(
            grid, cfg, clim, old_elev, lands["old"], footprint)):
        ahead.drop()
        ahead = None
    if airs is not None:
        (window, inside, scale, soil_reach, columns, *saved_air), (*_, seasons, year) = airs
        runs = {"old": _on_map(saved_air, footprint & inside),
                "new": _on_map((seasons, year), footprint & inside)}
    else:
        window, inside, scale, soil_reach, columns, runs = _solve_pair(
            grid, cfg, clim, old_elev, new_elev, lands, footprint, moved=old_land is not None,
            ahead=ahead)
    reach = footprint & inside
    taper = _inner_taper(reach, FOOTPRINT_TAPER_CELLS)
    old, new = runs["old"], runs["new"]
    names = list(clim.seasons.keys())
    weights = np.asarray(clim.season_weights, dtype=float)

    def change(before, after, floor):
        delta = (np.asarray(after, dtype=float)[reach]
                 - np.asarray(before, dtype=float)[reach]) * taper[reach]
        out = np.zeros(land.shape, dtype=float)
        out[reach] = np.where(np.abs(delta) > floor, delta, 0.0)
        return out

    raw_ratio, deltas = {}, {}
    for name in names:
        before, after = old.seasons[name], new.seasons[name]
        floor = RATIO_FLOOR_SHARE * max(float(np.mean(before["precip_raw"][reach])), 1e-12)
        ratio = np.clip((after["precip_raw"] + floor) / (before["precip_raw"] + floor),
                        *RATIO_LIMITS)
        ratio = 1.0 + (ratio - 1.0) * taper
        raw_ratio[name] = np.where(reach & (np.abs(ratio - 1.0) > CHANGE_FLOOR), ratio, 1.0)
        deltas[name] = {key: change(before[key], after[key], floor_value)
                        for key, floor_value in (("temperature", TEMPERATURE_FLOOR_C),
                                                 ("pressure", PRESSURE_FLOOR_HPA),
                                                 ("wind_u", WIND_FLOOR_MS),
                                                 ("wind_v", WIND_FLOOR_MS))}
    rain_changed = np.zeros(land.shape, dtype=bool)
    for ratio in raw_ratio.values():
        rain_changed |= ratio != 1.0
    rain_mask = _dilate(rain_changed, MIXING_REACH, _mixing_reach_east_west(grid)) & reach

    out = copy.copy(clim)
    out.seasons = {name: copy.copy(season) for name, season in clim.seasons.items()}
    strength, offsets = RAIN_MIXING

    def splice(saved, values, mask):
        return np.where(mask, values, np.asarray(saved, dtype=float))

    raw_all = np.zeros(land.shape)
    for index, name in enumerate(names):
        season = out.seasons[name]
        raw = np.asarray(season["precip_raw"], dtype=float) * raw_ratio[name]
        raw_all += weights[index] * raw
        if rain_mask.any():
            season["precip_raw"] = splice(season["precip_raw"], raw, rain_mask)
            season["precip_mm"] = splice(
                season["precip_mm"], exchange_mix(grid, raw * scale, strength, offsets),
                rain_mask)
        for key, delta in deltas[name].items():
            if delta.any():
                season[key] = np.asarray(season[key], dtype=float) + delta
    temp_mask = np.zeros(land.shape, dtype=bool)
    for name in ("temp_annual", "temp_warmest", "temp_coldest"):
        delta = change(getattr(old, name), getattr(new, name), TEMPERATURE_FLOOR_C)
        temp_mask |= delta != 0.0
        if delta.any():
            setattr(out, name, np.asarray(getattr(clim, name), dtype=float) + delta)
    wind_mask = np.zeros(land.shape, dtype=bool)
    for delta in deltas.values():
        wind_mask |= (delta["wind_u"] != 0.0) | (delta["wind_v"] != 0.0)
    if wind_mask.any():
        for name, key in (("wind_u_annual", "wind_u"), ("wind_v_annual", "wind_v")):
            annual = sum(weights[index] * np.asarray(out.seasons[season][key], dtype=float)
                         for index, season in enumerate(names))
            setattr(out, name, splice(getattr(clim, name), annual, wind_mask))
    if rain_mask.any():
        annual_old = np.asarray(clim.precip_annual, dtype=float)
        annual_new = exchange_mix(grid, raw_all, strength, offsets) * scale
        out.precip_annual = splice(annual_old, annual_new, rain_mask)
        factor = np.divide(out.precip_annual, annual_old, out=np.ones_like(annual_old),
                           where=annual_old > 0)
        for name in ("precip_ocean_source_mm", "precip_recycled_source_mm",
                     "precip_unresolved_source_mm"):
            setattr(out, name, np.asarray(getattr(clim, name), dtype=float) * factor)
        for name in ("ocean_evaporation_mm", "land_evapotranspiration_mm"):
            before = np.asarray(getattr(old, name), dtype=float)
            after = np.asarray(getattr(new, name), dtype=float)
            small = RATIO_FLOOR_SHARE * max(float(np.mean(np.abs(before[reach]))), 1e-12)
            ratio = 1.0 + (np.clip((after + small) / (before + small), *RATIO_LIMITS) - 1.0) * taper
            saved = np.asarray(getattr(clim, name), dtype=float)
            setattr(out, name, splice(saved, saved * ratio, rain_mask))
        out.evaporation_annual_mm = out.ocean_evaporation_mm + out.land_evapotranspiration_mm
    changed = rain_mask | temp_mask
    if changed.any():
        _season_statistics(out, changed, weights, names)
    # The ice on the edited ground, under the saved world's calibration (both
    # solves hold it, saved_boundary): ground raised into the cold takes ice,
    # ground lowered out of it sheds it, and the sheet's thickness follows.
    ice_mask = np.zeros(land.shape, dtype=bool)
    for name in ("ice_fraction", "ice_thickness_m"):
        before, after, saved = (getattr(solved, name, None) for solved in (old, new, clim))
        if before is None or after is None or saved is None:
            continue
        step_ = (np.asarray(after, dtype=float) - np.asarray(before, dtype=float)) * taper
        moved = reach & (np.abs(step_) > ICE_FLOOR.get(name, 0.0))
        if moved.any():
            value = np.asarray(saved, dtype=float) + np.where(moved, step_, 0.0)
            if name == "ice_fraction":
                value = np.clip(value, 0.0, 1.0)
            setattr(out, name, np.maximum(value, 0.0).astype(np.asarray(saved).dtype))
            ice_mask |= moved

    seconds = time.perf_counter() - started
    record = {
        "method": ("climate window solved twice, on the saved and the edited ground, with the "
                   "saved world as its boundary; the change laid on the saved climate"),
        "window": {"rows": [int(window.rows[0]), int(window.rows[1])],
                   "columns": [int(window.cols[0]), int(window.cols[1])],
                   "cells": int(inside.sum()),
                   "share_of_planet": round(float(inside.sum()) / inside.size, 6)},
        "soil_evaporation_cells": {key: int(np.count_nonzero(value & soil_reach))
                                    for key, value in lands.items()},
        "changed_cells": int((changed | wind_mask).sum()),
        "rain_changed_cells": int(rain_mask.sum()),
        "temperature_changed_cells": int(temp_mask.sum()),
        "wind_changed_cells": int(wind_mask.sum()),
        "ice_changed_cells": int(ice_mask.sum()),
        "max_rain_change_mm": round(float(np.max(np.abs(
            np.asarray(out.precip_annual) - np.asarray(clim.precip_annual)))), 3),
        "max_temperature_change_c": round(float(np.max(np.abs(
            np.asarray(out.temp_annual) - np.asarray(clim.temp_annual)))), 3),
        "held": ["rainfall calibration scale", "the ice cover's calibration (its target offset)",
                 "ocean currents and sea-surface anomalies",
                 "every cell outside the edit's climate footprint"],
        "solved": ["season temperature, pressure and winds",
                   "the ice on the edited ground, under the held calibration",
                   "season rain (moisture transport, warm from the saved air)",
                   "rain sources and evaporation (change factor)"],
        "seconds": round(seconds, 2),
    }
    if columns is not None:
        record["atmosphere_columns"] = columns
    report(step, record)
    return out, record


def report(step, record: Mapping[str, Any]) -> None:
    """The line a solve says of itself (:func:`solve`), for a caller that ran
    it on another thread and says it on its own."""
    if step is None:
        return
    window = record["window"]
    step(f"  climate solved again in a window of {window['rows'][1] - window['rows'][0]}x"
         f"{window['columns'][1] - window['columns'][0]} cells "
         f"({window['share_of_planet']:.1%} of the planet) in {record['seconds']:.1f} s: "
         f"rain changed on {record['rain_changed_cells']} cells, "
         f"temperature on {record['temperature_changed_cells']}, "
         f"winds on {record['wind_changed_cells']}")


def _season_statistics(out, mask: np.ndarray, weights: np.ndarray, names) -> None:
    """Wettest, driest, warm and cold seasons and halves, as Climate.run derives them."""
    # Statistics are cellwise. Stack only affected cells, retaining the
    # season order and tie-breaking used by the full-grid reading.
    precs = np.stack([np.asarray(out.seasons[name]["precip_mm"], dtype=float)[mask] for name in names])
    temps = np.stack([np.asarray(out.seasons[name]["temperature"], dtype=float)[mask] for name in names])
    cells = np.arange(np.count_nonzero(mask))
    warm_idx, cold_idx = temps.argmax(axis=0), temps.argmin(axis=0)
    weighted = precs * np.asarray(weights, dtype=float)[:, None]
    order = np.argsort(temps, axis=0)
    cold = weighted[order[0], cells] + weighted[order[1], cells]
    warm = weighted[order[2], cells] + weighted[order[3], cells]
    values = {
        "precip_wettest": precs.max(axis=0), "precip_driest": precs.min(axis=0),
        "precip_warm_season": precs[warm_idx, cells],
        "precip_cold_season": precs[cold_idx, cells],
        "precip_cold_half": cold, "precip_warm_half": warm,
        "precip_warm_half_share": warm / np.maximum(cold + warm, 1e-9),
    }
    for name, value in values.items():
        field = np.array(getattr(out, name), dtype=float, copy=True)
        field[mask] = value
        setattr(out, name, field)
