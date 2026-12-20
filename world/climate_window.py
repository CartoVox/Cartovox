"""Re-solving the climate's moisture on part of the planet.

A local edit (a sculpted range, a drawn lake) changes the rain near it and
almost nowhere else, yet a whole moisture solve is most of a climate stage.
``Climate.run(window=..., boundary=...)`` solves the moisture only inside a
rectangle of the grid, with the saved climate as its surroundings:

* temperature, pressure and winds are recomputed for the whole planet (they
  are cheap); outside the window the boundary's saved values replace them
  when it carries them, so the window's edge sees the saved world's air;
* the moisture starts from the saved air (``ClimateBoundary``'s moisture
  state, see ``climate.moisture_state_frames``), which is the warm start: a
  small edit settles in a few cycles of the storm wander rather than the
  hundred-odd steps a dry sky needs;
* around the window a margin of cells is solved too and reset to the saved
  air after every step, wide enough that nothing the step does at the crop's
  own edge can reach the window; carrier cells just outside the crop feed it
  the saved air as fixed inflow, through the same compiled transport kernel
  and with the same edge order as a whole-planet solve;
* rain is calibrated with the saved world's own scale (``precip_scale``), so
  millimetres inside the window are the saved world's millimetres.

Outside the window the returned fields are the boundary's (whatever it
carries: rain, sources, evaporation; zero where it carries nothing). A caller
splices the window back into the saved world; the outermost three cells of
the window are smoothed together with the boundary's rain, as every saved
rain field is.

The window is ``rows`` by ``cols`` in grid cells, half-open, ``cols`` may run
past the grid's width to cross the date line. A window reaching the polar
rows where the transport groups cells is solved on full-width rows, so no
group is cut.
"""
from __future__ import annotations

from dataclasses import dataclass
from types import SimpleNamespace
from typing import Any, Mapping, Optional

import numpy as np

from . import transport_kernel
from .moisture_transport import _reduced_geometry


@dataclass(frozen=True)
class ClimateWindow:
    """The rectangle of the grid to re-solve: rows and columns, half-open."""

    rows: tuple[int, int]
    cols: tuple[int, int]

    def validate(self, h: int, w: int) -> None:
        r0, r1 = (int(x) for x in self.rows)
        c0, c1 = (int(x) for x in self.cols)
        if not (0 <= r0 < r1 <= h):
            raise ValueError(f"window rows {self.rows} must lie within 0..{h}")
        if not (c1 > c0 and c1 - c0 <= w and -w <= c0 < 2 * w):
            raise ValueError(f"window columns {self.cols} must span 1..{w} columns")


@dataclass
class ClimateBoundary:
    """The saved climate around a window.

    ``seasons`` maps each named season to what was saved for it, on the full
    grid: ``moisture_state`` (required: one ``{"tracers": {...}, "phase": n}``
    per solved sample, as ``Climate.moisture_states()`` returns or
    ``moisture_states_from_frames`` rebuilds) and, optionally, the saved
    ``temperature``, ``wind_u`` and ``wind_v`` (surface winds), and the raw
    ``precip_raw``, ``precip_source_raw`` (a dict of tracers),
    ``evaporation_raw`` and ``evapotranspiration_raw`` to fill outside the
    window. ``precip_scale`` is the saved rain calibration, raw solver units to
    mm/year (``moisture_provenance.json``'s ``precip_calibration_scale``), and
    ``ice_offset_c`` the saved ice-cover calibration.

    ``sst_anomaly``, ``current_u`` and ``current_v`` (the saved fields of
    those names), given together, keep the saved sea: the currents and their
    surface temperature are not solved again, which is most of a window's
    fixed cost. Leave them out when the edit moves a coast.
    """

    seasons: Mapping[str, Mapping[str, Any]]
    precip_scale: float
    sst_anomaly: Optional[np.ndarray] = None
    current_u: Optional[np.ndarray] = None
    current_v: Optional[np.ndarray] = None
    #: The saved world's ice-cover calibration (``Climate``'s
    #: ``ice_target_temperature_offset_c``): a window holds it, as it holds
    #: the rain's, so ice answers the edited ground under the planet's own
    #: offset instead of a cover recalibrated to a target over the whole
    #: planet. None: calibrated again, as a whole solve does.
    ice_offset_c: Optional[float] = None


def moisture_margin(grid, eddy_offsets) -> int:
    """Cells around a window that one moisture step can disturb from the crop edge.

    The eddy mixing reaches the sum of its offsets, the land-recycling spread
    three cells and the grid smoothing one; one more for good measure.
    """
    return int(sum(int(o) for o in eddy_offsets)) + 3 + 1 + 1


class MoistureCrop:
    """The cells a window's moisture solve runs on, and how they map back.

    ``rows`` is a slice of grid rows and ``cols`` an index array of grid
    columns (wrapping), so ``full[rows][:, cols]`` is the crop. ``interior``
    marks the window inside the crop; the rest is the margin, reset to the
    boundary's air after every step.
    """

    def __init__(self, grid, window: ClimateWindow, margin: int):
        h, w = grid.h, grid.w
        window.validate(h, w)
        r0, r1 = int(window.rows[0]), int(window.rows[1])
        c0, c1 = int(window.cols[0]), int(window.cols[1])
        top, bottom = max(0, r0 - margin), min(h, r1 + margin)
        cells = _reduced_geometry(grid)[0]
        grouped_rows = np.any(cells[top:bottom, 1:] == cells[top:bottom, :-1])
        if grouped_rows or (c1 - c0) + 2 * margin >= w:
            # Whole rows: no transport group is cut, and the longitude wrap of
            # every exchange is the planet's own.
            cols = np.arange(w)
            west = None
        else:
            west = c0 - margin
            cols = (west + np.arange((c1 - c0) + 2 * margin)) % w
        self.rows = slice(top, bottom)
        self.cols = cols
        self.shape = (bottom - top, len(cols))
        interior = np.zeros(self.shape, dtype=bool)
        if west is None:
            in_cols = np.zeros(w, dtype=bool)
            in_cols[np.arange(c0, c1) % w] = True
        else:
            in_cols = np.zeros(len(cols), dtype=bool)
            in_cols[margin:margin + (c1 - c0)] = True
        interior[r0 - top:r1 - top] = in_cols[None, :]
        # The same write locations are used by every seasonal air, rain
        # and evaporation plane. No need to copy the entire halo back.
        self._inside = np.nonzero(interior)
        self._destination = (self._inside[0] + top, cols[self._inside[1]])
        self.interior = interior
        self.margin = ~interior
        self.window = window
        self.margin_cells = int(margin)
        area = np.ascontiguousarray(self.take(grid.cell_area_km2))
        # What `exchange_mix` reads of a grid: the crop's own areas and rows.
        self.grid = SimpleNamespace(cell_area_km2=area, h=self.shape[0],
                                    w=self.shape[1],
                                    zonal_stretch=grid.zonal_stretch[self.rows])
        self.area = area
        self.interior_area = np.where(interior, area, 0.0)
        self._carrier = None
        self._grid = grid

    def take(self, full):
        """The crop of a full-grid plane."""
        # Advanced column indexing leaves a Fortran-order view. An
        # unresolved tracer can stay untouched for the entire run, making
        # every step decline the row-major rain kernel. Gather rows in
        # kernel order once, including the wrapped columns.
        return np.take(np.asarray(full)[self.rows], self.cols, axis=1)

    def paste(self, full, crop):
        """``full`` with the window's cells replaced from ``crop``."""
        out = np.array(full, dtype=float, copy=True)
        out[self._destination] = np.asarray(crop)[self._inside]
        return out

    def total(self, field):
        """Area total over the window, as ``Climate._area_total`` sums the planet."""
        return float(np.sum(np.asarray(field, dtype=float) * self.interior_area,
                            dtype=np.float64))

    # -- transport -------------------------------------------------------

    def _carrier_cells(self):
        if self._carrier is None:
            cells = _reduced_geometry(self._grid)[0]
            crop_cells = self.take(cells)
            total = np.bincount(cells.ravel())
            inside = np.bincount(crop_cells.ravel(), minlength=len(total))
            active = (inside == total) & (total > 0)
            self._carrier = (cells, crop_cells, active)
        return self._carrier

    def _carrier_air(self, plane, cells, area):
        """A boundary plane on the carrier grid, once per plane, not per flow."""
        cache = self.__dict__.setdefault("_air", {})
        found = cache.get(id(plane))
        if found is None or found[0] is not plane:
            sums = np.bincount(cells.ravel(), weights=(
                np.asarray(plane, dtype=float) * self._grid.cell_area_km2).ravel(),
                minlength=len(area)) / area
            found = cache[id(plane)] = (plane, sums)
        return found[1]

    def sampler(self, apply, boundary_tracers):
        """``apply`` (a whole-planet ``projected_sampler``) on this crop.

        The crop's carrier cells keep their incoming edges in the planet's
        own order; the cells feeding them from outside the crop hold the
        boundary's air (``boundary_tracers``: full-grid planes by tracer) as
        fixed inflow. Returns a function of ``{tracer: crop plane}``.
        """
        cells, crop_cells, active = self._carrier_cells()
        flow = apply.flow
        area = flow['area']
        # A flow grouped for the kernel keeps only its grouped edges; each
        # cell's edges are still in the planet's order (receiver_groups).
        edges_to = flow['receiver']
        if edges_to is None:
            edges_to = transport_kernel.receivers(flow['starts'])
        feeds = active[edges_to]
        donor, receiver = flow['donor'][feeds], edges_to[feeds]
        volume = flow['volume'][feeds]
        active_ids = np.flatnonzero(active)
        ghost_ids = np.unique(donor[~active[donor]])
        local = np.full(len(area), -1, dtype=np.int64)
        local[active_ids] = np.arange(len(active_ids))
        local[ghost_ids] = len(active_ids) + np.arange(len(ghost_ids))
        count = len(active_ids) + len(ghost_ids)
        keep = np.ascontiguousarray(np.r_[flow['keep'][active_ids],
                                          np.ones(len(ghost_ids))])
        carrier_area = np.ascontiguousarray(np.r_[area[active_ids],
                                                  area[ghost_ids]])
        donor_local, receiver_local = local[donor], local[receiver]
        grouped = transport_kernel.receiver_groups(
            receiver_local, donor_local, volume, count)
        reach = transport_kernel.edge_reach(receiver_local, donor_local)
        substeps, pace = flow['substeps'], flow['pace']
        crop_local = local[crop_cells]
        # When any row groups polar cells the crop takes entire rows.
        # Otherwise each cell owns its carrier. Either way no group
        # straddles the crop. Reuse this gather/scatter layout for every
        # step instead of indexing two full boolean masks per tracer.
        indices = crop_local.ravel()
        if np.any(indices < 0) or np.any(indices >= len(active_ids)):
            raise ValueError("moisture crop splits a carrier")
        weights = self.area
        ghosts = {key: self._carrier_air(plane, cells, area)[ghost_ids]
                  for key, plane in boundary_tracers.items()}
        zeros = np.zeros(len(ghost_ids))

        def gather(key, plane):
            q = np.bincount(indices, weights=(plane * weights).ravel(), minlength=count)
            q[:len(active_ids)] /= carrier_area[:len(active_ids)]
            q[len(active_ids):] = ghosts.get(key, zeros)
            return q

        def move(planes):
            keys = list(planes)
            qs = [gather(key, np.asarray(planes[key], dtype=float)) for key in keys]
            advanced = transport_kernel.run_substeps_many(
                grouped[1], grouped[2], keep, carrier_area, grouped[0], qs,
                substeps, pace=pace, minimum=1, reach=reach)
            if advanced is None:
                advanced = []
                for q in qs:
                    for step in range(substeps):
                        mass = np.bincount(receiver_local, weights=volume * q[donor_local],
                                           minlength=count)
                        q = keep * q + mass / carrier_area
                        if pace is not None:
                            pace((step + 1) / substeps)
                    advanced.append(q)
            return {key: q[indices].reshape(self.shape) for key, q in zip(keys, advanced)}

        move.diagnostics = dict(getattr(apply, 'diagnostics', {}),
                                window_carrier_cells=int(len(active_ids)),
                                window_inflow_cells=int(len(ghost_ids)))
        return move


def boundary_planes(boundary_season: Mapping[str, Any], name: str, shape):
    """A boundary season's saved plane, or ``None`` when it was not given."""
    value = boundary_season.get(name)
    if value is None:
        return None
    value = np.asarray(value, dtype=float)
    if value.shape != tuple(shape):
        raise ValueError(f"boundary {name} has shape {value.shape}, the grid is {tuple(shape)}")
    return value


def window_state(state: Optional[Mapping[str, Any]], shape) -> Mapping[str, Any]:
    """Check a saved moisture state against the grid before a window uses it."""
    if state is None or not state.get("tracers"):
        raise ValueError("a climate window needs the saved moisture state of every season")
    for key, value in state["tracers"].items():
        if np.shape(value) != tuple(shape):
            raise ValueError(f"saved moisture {key} has shape {np.shape(value)}, "
                             f"the grid is {tuple(shape)}")
    return state
