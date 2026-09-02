"""
Surface water: where it collects, which way it runs, and how it cuts.

Steps
  1. Inventory depressions with Priority-Flood and choose fill, breach, or
     preservation while retaining spill and parent-basin topology.
  2. Route D-infinity-style hillslope flow between two receivers, then collapse
     it into one convergent directed channel graph.
  3. Accumulate seasonal rain, snow/glacier melt, infiltration and baseflow.
  4. Solve preserved depressions as open, closed, saline, or seasonal lake
     nodes, with explicit inlets, water budgets, storage, and one open outlet.
  5. Derive river permanence, Strahler order, hydraulic dimensions, channel
     morphology, continuous geometry, and stream-power erosion.

Endorheic basins are kept separate: a basin whose outlet is above sea level and
whose inflow cannot balance evaporation becomes a salt pan rather than a lake.
"""

import numpy as np

from .hydrography import LakeNode, condition_terrain
from .sphere import Grid

# D8 neighbour offsets, matching Grid.neighbors8 order (N,NE,E,SE,S,SW,W,NW)
D8_DY = np.array([-1, -1, 0, 1, 1, 1, 0, -1])    # row delta (row 0 = north pole)
D8_DX = np.array([0, 1, 1, 1, 0, -1, -1, -1])    # col delta (col + = east)

CHANNEL_REGIME_NAMES = {
    0: "none", 1: "perennial", 2: "seasonal", 3: "ephemeral",
}
CHANNEL_MORPHOLOGY_IDS = {
    "none": 0,
    "confined": 1,
    "wandering": 2,
    "meandering": 3,
    "braided": 4,
    "anastomosing": 5,
}
LAKE_REGIME_NAMES = {
    0: "none",
    1: "open",
    2: "closed_fresh",
    3: "closed_saline",
    4: "seasonal_lake",
    5: "seasonal_salt_pan",
}



# ---------------------------------------------------------------------------
# The erosion kernel, shared with the Erosion Lab
# ---------------------------------------------------------------------------

#: A single pass cannot punch through a mountain.
MAX_INCISION_PER_PASS_M = 260.0

#: Floodplain build-up where a large river has run out of gradient.
FLOODPLAIN_DEPOSITION_M = 12.0
FLOODPLAIN_MAX_SLOPE = 0.004
FLOODPLAIN_MIN_DRAINAGE_KM2 = 20000.0
# Cell-count floors under the physical km2 thresholds so a coarse grid never
# calls every rainy cell a river (see trace_rivers).
CHANNEL_MIN_CELLS = 5.0
MAJOR_CHANNEL_MIN_CELLS = 24.0


def channel_continuity(river_flat: np.ndarray, down: np.ndarray,
                       order: np.ndarray, allowed: np.ndarray,
                       regime_flat: np.ndarray):
    """A channel, once begun, runs to the sea: continuity along the tree.

    The convergence test decides where a channel *starts*.  It must not also
    decide where one stops: a long trunk crossing a plain with few
    tributaries gathers path faster than area, and without this pass its
    ratio could dip below the minimum mid-course and cut one river into
    several.  Every cell downstream of a channel cell along the single
    receiver graph is therefore a channel too, until the flow leaves the
    ``allowed`` cells (sea, lakes, excluded cells, terminal sinks).  Cells
    added this way inherit the regime of the channel that reaches them.

    ``order`` visits contributors before receivers, so one pass suffices.
    Returns ``(river_flat, regime_flat)`` as new arrays.
    """
    river = np.asarray(river_flat, dtype=bool).copy()
    regime = np.asarray(regime_flat).copy()
    down = np.asarray(down, dtype=np.int64)
    allowed = np.asarray(allowed, dtype=bool)
    for idx in order:
        if not river[idx]:
            continue
        destination = int(down[idx])
        if destination < 0 or not allowed[destination]:
            continue
        if not river[destination]:
            river[destination] = True
            regime[destination] = regime[idx]
        elif regime[destination] == 0:
            regime[destination] = regime[idx]
    return river, regime


def channel_tree(down: np.ndarray, order: np.ndarray, land_flat: np.ndarray,
                 sink_flat: np.ndarray, area_flat: np.ndarray):
    """Accumulate area along the single-receiver channel tree.

    D-infinity spreads hillslope runoff across every downslope cell, which is
    right for gathering water but wrong for deciding where a channel is: on a
    plain below a range every cell inherits a slice of the whole mountain's
    area, passes the drainage threshold, and the lowland draws as a solid
    sheet.  A channel is a tree: each cell hands its whole catchment to the
    one receiver the thalweg chose.  This walks that tree once, in the same
    contributor-before-receiver ``order`` ``accumulate`` uses, and also
    measures the longest upstream path so a caller can tell convergent flow
    (many contributing cells per cell of path) from sheet flow (about one).

    Returns ``(tree_area, path_cells)``.
    """
    down = np.asarray(down, dtype=np.int64)
    land = np.asarray(land_flat, dtype=bool)
    sink = np.asarray(sink_flat, dtype=bool)
    tree = np.where(land, np.asarray(area_flat, dtype=float), 0.0).copy()
    path = np.ones(down.size, dtype=np.int32)
    for idx in order:
        if not land[idx] or sink[idx]:
            continue
        destination = int(down[idx])
        if destination < 0:
            continue
        tree[destination] += tree[idx]
        if path[destination] <= path[idx]:
            path[destination] = path[idx] + 1
    return tree, path
    for _round in range(max_rounds):
        removed = 0
        for head in heads:
            run = [head]
            cur = head
            junction = -1
            for _guard in range(min_cells + 1):
                nxt = int(down[cur])
                if nxt < 0 or not river[nxt] or not land[nxt] or sink[nxt]:
                    break
                if inflow[nxt] >= 2:
                    junction = nxt
                    break
                run.append(nxt)
                cur = nxt
            if junction < 0 or len(run) >= min_cells:
                continue
            others = [cell for cell in arrivals.get(junction, ()) if cell != cur]
            if not others:
                continue
            if float(drain[cur]) >= max(float(drain[cell]) for cell in others):
                continue          # this stub is the mainstem here; keep it
            for cell in run:
                river[cell] = False
            removed += 1
        if not removed:
            break
        heads, arrivals = recompute()
    return river, inflow, heads


def erosion_increment(grid, elevation, land, drainage_km2, max_slope, cfg, *,
                      strength=1.0, area_scale=1.0):
    """One erosion pass, and what each of its three terms moved.

    E = K * A^m * S^n for the channel, Laplacian smoothing for the slope, and
    a flat build-up where a big river has lost its gradient. Returned as parts
    rather than only as a new surface, because the Erosion Lab's whole job is
    to show which of the three did what — and because the parts are what make
    the mass imbalance measurable instead of merely admitted.
    """
    z = np.asarray(elevation, dtype=float)
    A = np.maximum(drainage_km2, 1.0)
    S = np.maximum(max_slope, 0.0)

    # The coefficient historically absorbed max_slope's accidental m/km
    # units. Raise it by the inverse conversion so stream incision retains
    # its calibrated magnitude while hillslope and threshold logic now see
    # the correct dimensionless grade.
    K = (2.6e-2 * strength * cfg.erosion_strength
         * getattr(cfg, "fluvial_erosion_scale", 1.0))
    incision = K * (A ** 0.45) * (S ** 1.0)
    incision = np.where(land, incision, 0.0)
    incision = np.minimum(incision, MAX_INCISION_PER_PASS_M)

    # Hillslope diffusion moves material off steep faces into the valleys.
    diff = (grid.smooth(z, passes=1, weight=1.0) - z)
    diff = np.where(land, diff * 0.22 * np.clip(S * 40.0, 0.0, 1.0), 0.0)
    diff = diff * getattr(cfg, "hillslope_diffusion_scale", 1.0)

    # `area_scale` exists for the Erosion Lab, which runs this kernel on a
    # coarsened copy of a world. The floodplain test is an absolute catchment
    # area, so on cells sixteen times larger it fires almost everywhere and
    # the bench builds four million cubic kilometres of floodplain that the
    # real run never would. Scaling the threshold by the cell-area ratio makes
    # the bench a scale model rather than a different model. The simulation
    # itself passes 1.0 and is untouched.
    floodplain_minimum = FLOODPLAIN_MIN_DRAINAGE_KM2 * float(area_scale)
    deposition = np.where(
        land & (S < FLOODPLAIN_MAX_SLOPE) & (A > floodplain_minimum),
        FLOODPLAIN_DEPOSITION_M, 0.0)

    out = z - incision + diff + deposition
    out = np.maximum(out, np.where(land, 1.0, out))
    return {"elevation": out, "incision": incision, "diffusion": diff,
            "deposition": deposition}


class Hydrology:
    def __init__(self, grid: Grid, cfg, elevation, land, precip_mm, temp_c,
                 climate=None, glaciation=None, tectonics=None):
        self.g = grid
        self.cfg = cfg
        self.elev = elevation.astype(np.float64)
        self.land = land
        self.precip = precip_mm
        self.temp = temp_c
        self.climate = climate
        self.glaciation = glaciation
        self.tectonics = tectonics

    # ------------------------------------------------------------------

    def fill_depressions(self, eps=1e-3, max_iter=4000):
        """
        Planchon-Darboux: start every interior cell at +infinity, then let the
        surface relax down from the ocean. Vectorised, so it is a few hundred
        numpy passes instead of a million-element priority queue.
        """
        if int(getattr(self.cfg, "hydrology_model_version", 1)) >= 2:
            conditioned = condition_terrain(
                self.g, self.cfg, self.elev, self.land)
            self.conditioning = conditioned
            self.filled = conditioned.filled_elevation
            self.routing_elevation = conditioned.routing_elevation
            self.lake_depth = conditioned.depression_depth
            self.depression_depth = conditioned.depression_depth
            self.depression_id = conditioned.depression_id
            self.flood_parent = conditioned.flood_parent
            self.flat_distance = conditioned.flat_distance
            self.depression_basins = list(conditioned.basins)
            self.conditioning_diagnostics = dict(conditioned.diagnostics)
            return self.filled

        g = self.g
        z = self.elev
        BIG = float(z.max()) + 5000.0

        w = np.where(self.land, BIG, z)
        # The sea is the boundary condition; it never rises.
        fixed = ~self.land

        for it in range(max_iter):
            prev = w
            nb = g.neighbors8(w)
            # A cell can be no higher than its lowest neighbour plus epsilon,
            # but never below its own original ground.
            cand = np.minimum(nb.min(axis=0) + eps, w)
            w = np.where(fixed, z, np.maximum(z, cand))
            if it % 25 == 0 and np.allclose(w, prev, atol=1e-4):
                break
        self.filled = w
        self.lake_depth = np.where(self.land, w - z, 0.0)
        return w

    # ------------------------------------------------------------------

    def flow_directions(self):
        """Continuous downslope routing with a Priority-Flood flat fallback.

        Hydrology V2 accumulates hillslope runoff along a D-infinity-style flow
        angle and proportions it between the two bracketing downslope cells.
        The canonical channel later chooses one receiver, but its sub-cell
        geometry retains the continuous angle.  V1 worlds keep their exact D8
        behaviour for reproducibility.
        """
        g = self.g
        z = getattr(self, "routing_elevation", self.filled)
        nb = g.neighbors8(z)

        # Physical step length differs N-S vs E-W and with latitude.
        step = np.empty((8,) + z.shape)
        for k in range(8):
            de = D8_DX[k] * g.dlon_km
            dn = D8_DY[k] * g.dlat_km
            step[k] = np.hypot(de, dn)

        self.step_len = step
        # Elevation is metres and horizontal step is kilometres. All consumers
        # (wetlands, roads, deltas, erosion and surface geology) specify m/m,
        # so convert the denominator here once instead of leaking a 1000x unit
        # error into every downstream system.
        slope = (z[None, :, :] - nb) / np.maximum(step * 1000.0, 1e-9)
        self.max_slope = slope.max(axis=0)
        if int(getattr(self.cfg, "hydrology_model_version", 1)) < 2:
            self.flow_dir = np.argmax(slope, axis=0).astype(np.int8)
            # Flat or rising everywhere -> a sink (ocean, or a lake surface)
            self.is_sink = self.max_slope <= 0.0
            return self.flow_dir

        neighbours = g.neighbors8(
            np.arange(g.h * g.w, dtype=np.int64).reshape(g.h, g.w))
        de, dn = g.gradient(z)
        east = -de
        north = -dn
        theta = np.mod(np.arctan2(east, north), 2.0 * np.pi)
        sector = theta / (np.pi / 4.0)
        k0 = np.floor(sector).astype(np.int8) % 8
        k1 = (k0 + 1) % 8
        frac1 = sector - np.floor(sector)
        frac0 = 1.0 - frac1

        jj, ii = np.indices(z.shape)
        s0 = slope[k0, jj, ii]
        s1 = slope[k1, jj, ii]
        receiver0 = neighbours[k0, jj, ii]
        receiver1 = neighbours[k1, jj, ii]
        valid0 = s0 > 1e-12
        valid1 = s1 > 1e-12
        # A locally lower cell can still point back into a filled depression.
        # Require every distributed edge to also descend the Priority-Flood
        # topological key: lower filled level, or shorter flat distance at the
        # same level. This makes accumulation and the later channel graph DAGs.
        filled_flat = np.asarray(self.filled, dtype=float).reshape(-1)
        flat_distance = np.asarray(
            getattr(self, "flat_distance", np.zeros(z.shape, dtype=np.int32)),
            dtype=np.int32)
        distance_flat = flat_distance.reshape(-1)
        land_flat = self.land.reshape(-1)
        current_level = np.asarray(self.filled, dtype=float)
        current_distance = flat_distance

        def topologically_downstream(receiver):
            next_level = filled_flat[receiver]
            same_level = np.abs(next_level - current_level) <= 1e-9
            return ((~land_flat[receiver])
                    | (next_level < current_level - 1e-9)
                    | (same_level & (distance_flat[receiver] < current_distance)))

        valid0 &= topologically_downstream(receiver0)
        valid1 &= topologically_downstream(receiver1)
        frac0 = np.where(valid0, frac0, 0.0)
        frac1 = np.where(valid1, frac1, 0.0)
        total = frac0 + frac1
        frac0 = np.divide(frac0, total, out=np.zeros_like(frac0), where=total > 0)
        frac1 = np.divide(frac1, total, out=np.zeros_like(frac1), where=total > 0)

        needs_parent = self.land & (total <= 0.0)
        parent = np.asarray(
            getattr(self, "flood_parent", np.full(z.shape, -1, dtype=np.int64)),
            dtype=np.int64)
        for direction in range(8):
            use = needs_parent & (neighbours[direction] == parent)
            k0[use] = direction
            receiver0[use] = parent[use]
            receiver1[use] = parent[use]
            frac0[use] = 1.0
            frac1[use] = 0.0
            theta[use] = direction * (np.pi / 4.0)

        # Ocean is a boundary, not another routed surface cell.
        frac0 = np.where(self.land, frac0, 0.0)
        frac1 = np.where(self.land, frac1, 0.0)
        receiver0 = np.where(self.land, receiver0, -1)
        receiver1 = np.where(self.land, receiver1, -1)
        self.flow_angle_rad = theta
        self.flow_receiver_a = receiver0.astype(np.int64)
        self.flow_receiver_b = receiver1.astype(np.int64)
        self.flow_fraction_a = frac0.astype(np.float64)
        self.flow_fraction_b = frac1.astype(np.float64)
        self.flow_direction_a = k0.astype(np.int8)
        self.flow_direction_b = k1.astype(np.int8)
        choose_b = frac1 > frac0
        self.flow_dir = np.where(choose_b, k1, k0).astype(np.int8)
        self.channel_downstream = np.where(
            choose_b, self.flow_receiver_b, self.flow_receiver_a).astype(np.int64)
        self.is_sink = ~self.land | (self.channel_downstream < 0)
        return self.flow_dir

    def _downstream_index(self):
        if hasattr(self, "channel_downstream"):
            return np.asarray(self.channel_downstream, dtype=np.int64)
        g = self.g
        h, w = g.h, g.w
        jj, ii = np.meshgrid(np.arange(h), np.arange(w), indexing="ij")
        dy = D8_DY[self.flow_dir]
        dx = D8_DX[self.flow_dir]
        ny = jj + dy
        nx = (ii + dx) % w
        # Reflect at the poles the same way Grid.roll_y does
        over_n = ny < 0
        over_s = ny > h - 1
        ny = np.clip(ny, 0, h - 1)
        nx = np.where(over_n | over_s, (nx + w // 2) % w, nx)
        return ny * w + nx

    def accumulate(self):
        """
        Flow accumulation, weighted by local precipitation.

        Processing cells in order of descending filled elevation guarantees a
        cell is only visited after everything that drains into it, so a single
        pass is enough -- no iteration to convergence.
        """
        g = self.g
        h, w = g.h, g.w
        area = np.where(self.land, g.cell_area_km2, 0.0)
        if int(getattr(self.cfg, "hydrology_model_version", 1)) >= 2:
            seasonal_runoff_mm, names, weights = self._seasonal_runoff()
            local_volumes = (
                seasonal_runoff_mm / 1000.0
                * g.cell_area_km2[None, :, :] * 1.0e6)
            local_volumes = np.where(self.land[None, :, :], local_volumes, 0.0)
        else:
            et = np.clip(0.30 + 0.022 * np.clip(self.temp, -5, 35), 0.25, 0.92)
            runoff = np.maximum(self.precip * (1.0 - et), 0.0) / 1000.0
            local_volumes = np.where(
                self.land, runoff * g.cell_area_km2 * 1e6, 0.0)[None, :, :]
            names, weights = ("annual",), np.array([1.0])

        down = self._downstream_index().reshape(-1)
        if int(getattr(self.cfg, "hydrology_model_version", 1)) >= 2:
            # Higher filled surfaces route first.  Across a flat, Priority-Flood
            # distance decreases toward the outlet, so the secondary key keeps
            # every parent after all of its contributors.
            order = np.lexsort((
                np.asarray(self.flat_distance).reshape(-1),
                self.filled.reshape(-1)))[::-1]
        else:
            order = np.argsort(self.filled.reshape(-1))[::-1]
        land_flat = self.land.reshape(-1)
        sink_flat = self.is_sink.reshape(-1)

        acc_a = area.reshape(-1).astype(np.float64).copy()
        acc_v = local_volumes.reshape(local_volumes.shape[0], -1).astype(
            np.float64).copy()

        if int(getattr(self.cfg, "hydrology_model_version", 1)) >= 2:
            recv_a = self.flow_receiver_a.reshape(-1)
            recv_b = self.flow_receiver_b.reshape(-1)
            weight_a = self.flow_fraction_a.reshape(-1)
            weight_b = self.flow_fraction_b.reshape(-1)
            for idx in order:
                if not land_flat[idx] or sink_flat[idx]:
                    continue
                a = int(recv_a[idx]); b = int(recv_b[idx])
                wa = float(weight_a[idx]); wb = float(weight_b[idx])
                if a >= 0 and wa > 0.0:
                    acc_a[a] += acc_a[idx] * wa
                    acc_v[:, a] += acc_v[:, idx] * wa
                if b >= 0 and b != a and wb > 0.0:
                    acc_a[b] += acc_a[idx] * wb
                    acc_v[:, b] += acc_v[:, idx] * wb
        else:
            for idx in order:
                if not land_flat[idx] or sink_flat[idx]:
                    continue
                d = down[idx]
                acc_a[d] += acc_a[idx]
                acc_v[:, d] += acc_v[:, idx]

        self.drainage_km2 = acc_a.reshape(h, w)
        self.discharge_seasonal_m3yr = acc_v.reshape(
            local_volumes.shape[0], h, w)
        self.discharge_m3yr = self.discharge_seasonal_m3yr.sum(axis=0)
        seconds_year = (
            float(self.cfg.year_length_days)
            * float(self.cfg.day_length_hours) * 3600.0)
        durations = np.maximum(np.asarray(weights, dtype=float), 1e-6)
        seasonal_rate = self.discharge_seasonal_m3yr / (
            durations[:, None, None] * seconds_year)
        self.discharge_mean_m3s = self.discharge_m3yr / seconds_year
        self.discharge_min_m3s = seasonal_rate.min(axis=0)
        self.discharge_peak_m3s = seasonal_rate.max(axis=0)
        self.discharge_season_names = tuple(names)
        self.discharge_season_weights = durations
        self.permanence_index = np.divide(
            self.discharge_min_m3s, np.maximum(self.discharge_mean_m3s, 1e-9),
            out=np.zeros((h, w), dtype=float),
            where=self.discharge_mean_m3s > 0.0)
        if int(getattr(self.cfg, "hydrology_model_version", 1)) >= 2:
            self._select_channel_receivers()
        return self.drainage_km2

    def _select_channel_receivers(self):
        """Collapse the distributed hillslope field into a convergent channel tree.

        D-infinity is intentionally dispersive while gathering hillslope runoff.
        A river channel is not: once water organizes into a thalweg it follows a
        single downstream branch until a legitimate delta.  Prefer the receiver
        already carrying the greater accumulated discharge, with the angular
        fraction as a tie-breaker, so neighbouring flow lines converge rather
        than becoming parallel one-cell combs.
        """

        shape = self.land.shape
        qa = np.zeros(shape, dtype=float)
        qb = np.zeros(shape, dtype=float)
        # A bracketing cell with zero angular fraction is not a receiver. It
        # can be uphill or level and was previously allowed to win on its large
        # accumulated discharge, which could redirect a channel into a cycle.
        valid_a = (self.flow_receiver_a >= 0) & (self.flow_fraction_a > 1e-12)
        valid_b = (self.flow_receiver_b >= 0) & (self.flow_fraction_b > 1e-12)
        discharge = self.discharge_m3yr.reshape(-1)
        qa[valid_a] = discharge[self.flow_receiver_a[valid_a]]
        qb[valid_b] = discharge[self.flow_receiver_b[valid_b]]
        scale = np.maximum(qa + qb, 1.0)
        score_a = qa + self.flow_fraction_a * scale * 0.08
        score_b = qb + self.flow_fraction_b * scale * 0.08
        choose_b = valid_b & (~valid_a | (score_b > score_a))
        self.channel_downstream = np.where(
            choose_b, self.flow_receiver_b,
            np.where(valid_a, self.flow_receiver_a, -1)).astype(np.int64)
        self.flow_dir = np.where(
            choose_b, self.flow_direction_b, self.flow_direction_a).astype(np.int8)
        self.is_sink = ~self.land | (self.channel_downstream < 0)

    def _substrate_permeability(self):
        """Pre-soil infiltration capacity from geology and glacial legacy."""

        L = self.land
        slope = np.asarray(self.max_slope, dtype=float)
        permeability = np.full(L.shape, 0.40, dtype=float)
        tectonics = self.tectonics
        if tectonics is not None:
            continental = np.asarray(
                getattr(tectonics, "continental_mask", L), dtype=bool)
            permeability += np.where(continental, -0.03, 0.08)
            craton = getattr(tectonics, "craton_field", None)
            if isinstance(craton, np.ndarray) and craton.shape == L.shape:
                scale = np.nanpercentile(np.maximum(craton[L], 0.0), 85) \
                    if L.any() else 1.0
                shield = np.clip(np.maximum(craton, 0.0) / max(scale, 1.0), 0.0, 1.0)
                permeability -= 0.15 * shield
            boundary = getattr(tectonics, "btype", None)
            if isinstance(boundary, np.ndarray) and boundary.shape == L.shape:
                # Rifted, volcanic and fractured boundary rocks admit more deep
                # drainage than intact continental interiors.
                permeability += 0.13 * np.isin(boundary, (3, 4, 5))

        glaciation = self.glaciation
        if glaciation is not None:
            deposition = np.asarray(
                getattr(glaciation, "deposition_m", np.zeros(L.shape)), dtype=float)
            erosion = np.asarray(
                getattr(glaciation, "erosion_m", np.zeros(L.shape)), dtype=float)
            permeability -= 0.22 * np.clip(deposition / max(
                float(getattr(self.cfg, "glacial_max_deposition_m", 75.0)), 1.0), 0, 1)
            permeability -= 0.08 * np.clip(erosion / max(
                float(getattr(self.cfg, "glacial_max_erosion_m", 185.0)), 1.0), 0, 1)

        # Water runs off steep ground before it can enter even permeable rock.
        permeability *= 1.0 - 0.62 * np.clip(slope / 0.08, 0.0, 1.0)
        permeability = np.where(L, np.clip(permeability, 0.03, 0.82), 0.0)
        self.substrate_permeability = permeability
        return permeability

    def _seasonal_runoff(self):
        """Return per-season runoff depths whose sum is one climatological year."""

        cfg = self.cfg
        climate = self.climate
        if climate is not None and getattr(climate, "seasons", None):
            names = tuple(climate.seasons.keys())
            precip = np.stack([
                np.asarray(climate.seasons[name]["precip_mm"], dtype=float)
                for name in names])
            temperature = np.stack([
                np.asarray(climate.seasons[name]["temperature"], dtype=float)
                for name in names])
            weights = np.asarray(
                getattr(climate, "season_weights", np.full(len(names), 1.0 / len(names))),
                dtype=float)
            weights = weights / max(float(weights.sum()), 1e-9)
        else:
            names = ("annual",)
            precip = np.asarray(self.precip, dtype=float)[None, :, :]
            temperature = np.asarray(self.temp, dtype=float)[None, :, :]
            weights = np.array([1.0], dtype=float)

        permeability = self._substrate_permeability()
        cold = np.clip((-np.asarray(self.temp, dtype=float) - 1.0) / 12.0, 0.0, 1.0)
        self.permafrost_fraction = np.where(self.land, cold, 0.0)
        humid = np.clip(np.asarray(self.precip, dtype=float) / 1500.0, 0.0, 1.0)
        warm = np.clip((np.asarray(self.temp, dtype=float) + 5.0) / 28.0, 0.0, 1.0)
        potential_vegetation = humid * warm
        self.vegetation_interception = (
            float(cfg.vegetation_interception_max) * potential_vegetation)

        glacial_intensity = np.asarray(
            getattr(self.glaciation, "intensity", np.zeros(self.land.shape)),
            dtype=float)
        snow = np.zeros(self.land.shape, dtype=float)
        groundwater = np.zeros(self.land.shape, dtype=float)
        runoff = np.zeros_like(precip, dtype=float)
        melt_record = np.zeros_like(precip, dtype=float)

        # Iterate the cyclic stores to a stable climatological year.  Only the
        # last cycle is reported; previous cycles spin up snow and groundwater.
        for cycle in range(10):
            for index, weight in enumerate(weights):
                t = temperature[index]
                p_depth = np.maximum(precip[index], 0.0) * weight
                snow_fraction = np.clip((2.0 - t) / 6.0, 0.0, 1.0)
                snow += p_depth * snow_fraction
                melt_capacity = (
                    np.maximum(t - float(cfg.snowmelt_base_temperature_c), 0.0)
                    * float(cfg.snowmelt_factor_mm_c_day)
                    * float(cfg.year_length_days) * weight)
                melt = np.minimum(snow, melt_capacity)
                snow -= melt
                snow = np.minimum(snow, 20000.0)
                glacier_melt = (
                    float(cfg.glacier_melt_mm_yr) * glacial_intensity
                    * np.clip((t + 5.0) / 15.0, 0.0, 1.0) * weight)
                liquid = p_depth * (1.0 - snow_fraction) + melt + glacier_melt
                interception = liquid * self.vegetation_interception
                available = np.maximum(liquid - interception, 0.0)

                frozen = np.clip((-t + 1.0) / 10.0, 0.0, 1.0)
                infiltration_fraction = (
                    permeability * float(cfg.runoff_infiltration_scale)
                    * (1.0 - 0.86 * frozen))
                infiltration = available * np.clip(infiltration_fraction, 0.0, 0.92)
                recharge = infiltration * float(cfg.groundwater_baseflow_fraction)
                groundwater += recharge
                release_fraction = 1.0 - np.exp(
                    -float(cfg.groundwater_recession_per_year) * weight)
                release = groundwater * release_fraction
                groundwater -= release

                # Warm vegetation consumes a share of surface water; frozen and
                # arid ground retains little evapotranspiration capacity.
                et_fraction = np.clip(
                    0.08 + 0.50 * np.clip((t + 2.0) / 32.0, 0.0, 1.0)
                    * potential_vegetation, 0.02, 0.62)
                quickflow = np.maximum(available - infiltration, 0.0)
                seasonal = quickflow * (1.0 - et_fraction) + release
                if cycle == 9:
                    runoff[index] = np.where(self.land, seasonal, 0.0)
                    melt_record[index] = np.where(
                        self.land, melt + glacier_melt, 0.0)

        self.runoff_seasonal_mm = runoff
        self.runoff_annual_mm = runoff.sum(axis=0)
        self.snowpack_mm = np.where(self.land, snow, 0.0)
        self.groundwater_storage_mm = np.where(self.land, groundwater, 0.0)
        self.snowmelt_fraction = np.divide(
            melt_record.sum(axis=0), np.maximum(self.runoff_annual_mm, 1e-9),
            out=np.zeros(self.land.shape, dtype=float),
            where=self.runoff_annual_mm > 0.0)
        return runoff, names, weights

    # ------------------------------------------------------------------

    def classify_water(self):
        """
        Split standing water into freshwater lakes and endorheic salt pans.

        Every test here is asked of the *basin*, not of the cell.

        That distinction is the whole of it. Depression filling leaves water
        over every closed hollow, and the obvious way to thin that down is to
        require each cell to have real depth and real inflow. The depth test is
        fine per cell. The inflow test is not: drainage accumulates *along* a
        valley, so the cells carrying a large catchment are precisely the
        thalweg threading the basin, and the margins -- where the water has not
        gathered yet -- carry almost none. Intersecting a filled basin with
        "cells with big catchments" therefore keeps the valley line and deletes
        the lake around it, and what comes out is a body 400 km long and 25 km
        wide: a lake shaped like a river, because a river is what was left.

        Every world had one, which is what gave the whole atlas its tell.

        A basin either receives a river or it does not, so inflow is measured
        once per basin, and the basin is then kept or dropped whole.

        A lake is also traced at its *shoreline*, not at its deepest contour.
        Requiring every cell of a lake to be hundreds of metres deep sounds
        conservative and is actually a way of having no lakes at all: applied to
        Earth it rejects Victoria (84 m at its deepest), Erie (64 m) and
        Titicaca, and it left this generator with 21 lake cells on a whole
        planet -- 0.009% of land where Earth is near 1.8%. Depth is a property
        of the deepest point of a basin, so that is where it is asked.

        What the deep contour was really buying was protection from ribbons: at
        a shoreline contour a river valley floors out into a one-cell string,
        and a string that qualifies as a lake is the old lake-shaped-like-a-
        river bug wearing a different hat. That is a question about *width*, so
        it is asked directly -- a lake has to survive a one-cell erosion, i.e.
        have an interior and not just a thalweg. Across six worlds that takes
        the worst aspect ratio from degenerate to under 5 while leaving lake
        cover at a median 1.7% of land.
        """
        if int(getattr(self.cfg, "hydrology_model_version", 1)) >= 2:
            return self._solve_lake_nodes()

        g, cfg = self.g, self.cfg
        from .analysis import label_components

        aridity = np.clip(1.0 - self.precip / 850.0, 0.0, 1.0)
        warm = np.clip((self.temp - 6.0) / 22.0, 0.0, 1.0)
        evaporative = aridity * warm
        supply = self.discharge_m3yr / np.maximum(g.cell_area_km2 * 1e6, 1.0)

        lake = self._basins(
            self.land & (self.lake_depth > cfg.lake_shore_depth_m),
            min_area=cfg.lake_min_area_km2,
            min_inflow=cfg.lake_min_drainage_km2,
            min_deep=cfg.lake_min_depth_m,
            reject=lambda ys, xs: (
                float(evaporative[ys, xs].mean()) > cfg.saltpan_evaporative_threshold
                and float(supply[ys, xs].mean()) < 0.35))

        # Pans are shallow by definition, so they ask for no deep point at all
        # -- only that the basin's climate cannot keep it filled. They still
        # have to be wide enough to draw.
        pan = self._basins(
            self.land & (self.lake_depth > cfg.saltpan_min_depth_m) & ~lake,
            min_area=cfg.lake_min_area_km2 * 0.5,
            min_inflow=cfg.saltpan_min_drainage_km2,
            keep=lambda ys, xs: (
                float(evaporative[ys, xs].mean()) > cfg.saltpan_evaporative_threshold
                and float(supply[ys, xs].mean()) < 0.35))

        self.lake = lake
        self.salt_pan = pan
        self.water = self.lake | self.salt_pan
        return self.lake

    def _solve_lake_nodes(self):
        """Solve equilibrium levels and outlets for preserved depressions."""

        g, cfg = self.g, self.cfg
        shape = self.land.shape
        z = np.asarray(self.elev, dtype=float)
        area = np.asarray(g.cell_area_km2, dtype=float)
        lake = np.zeros(shape, dtype=bool)
        pan = np.zeros(shape, dtype=bool)
        lake_id = np.full(shape, -1, dtype=np.int32)
        water_depth = np.zeros(shape, dtype=np.float32)
        regime_id = np.zeros(shape, dtype=np.int8)
        nodes = []

        preserved_basins = [
            basin for basin in getattr(self, "depression_basins", [])
            if basin.conditioning == "preserve"]
        by_id = {int(basin.id): basin for basin in preserved_basins}

        def upstream_depth(basin):
            depth = 0
            parent_id = int(basin.parent_id)
            seen = {int(basin.id)}
            while parent_id in by_id and parent_id not in seen:
                seen.add(parent_id)
                depth += 1
                parent_id = int(by_id[parent_id].parent_id)
            return depth

        # A child's parent is the next depression downstream. Solving deepest
        # children first lets each lake's corrected outflow feed the next lake
        # in a chain instead of double-counting the raw filled-surface route.
        preserved_basins.sort(key=upstream_depth, reverse=True)
        for basin in preserved_basins:
            cells = np.asarray(basin.cells, dtype=np.int64)
            ys, xs = cells[:, 0], cells[:, 1]
            if cells.size == 0:
                continue
            basin_area = float(area[ys, xs].sum())
            if basin_area < min(float(cfg.lake_min_area_km2) * 0.35, 2000.0):
                continue

            precipitation_mm = float(np.average(
                self.precip[ys, xs], weights=area[ys, xs]))
            temperature_c = float(np.average(
                self.temp[ys, xs], weights=area[ys, xs]))
            aridity = float(np.average(
                np.clip(1.0 - self.precip[ys, xs] / 850.0, 0.0, 1.0),
                weights=area[ys, xs]))
            potential_evap_mm = max(
                220.0, 520.0 + 32.0 * max(temperature_c, 0.0))
            potential_evap_mm *= float(cfg.lake_evaporation_scale)
            seepage_mm = float(cfg.lake_seepage_mm_yr) * (
                0.55 + 0.90 * np.clip(aridity, 0.0, 1.0))

            basin_discharge = np.asarray(self.discharge_m3yr[ys, xs], dtype=float)
            inlet_index = int(np.argmax(basin_discharge))
            inlet_y, inlet_x = int(ys[inlet_index]), int(xs[inlet_index])
            if hasattr(self, "discharge_seasonal_m3yr"):
                routed_seasonal_inflow = np.asarray(
                    self.discharge_seasonal_m3yr[:, inlet_y, inlet_x], dtype=float)
                season_weights = np.asarray(
                    self.discharge_season_weights, dtype=float)
            else:
                routed_seasonal_inflow = np.array(
                    [float(basin_discharge[inlet_index])], dtype=float)
                season_weights = np.array([1.0], dtype=float)
            ground = z[ys, xs]
            order = np.argsort(ground)
            cumulative_area = np.cumsum(area[ys[order], xs[order]])
            spill_level = float(basin.spill_elevation_m)
            spill_wet = ground < spill_level + 1e-6
            spill_area = float(area[ys[spill_wet], xs[spill_wet]].sum())
            if spill_area <= 0.0:
                continue

            # m3/yr: one millimetre over one square kilometre is 1,000 m3.
            if self.climate is not None and getattr(self.climate, "seasons", None):
                seasonal_precip_mm = np.array([
                    float(np.average(
                        self.climate.seasons[name]["precip_mm"][ys, xs],
                        weights=area[ys, xs])) * season_weights[index]
                    for index, name in enumerate(self.discharge_season_names)
                ])
                seasonal_temp_c = np.array([
                    float(np.average(
                        self.climate.seasons[name]["temperature"][ys, xs],
                        weights=area[ys, xs]))
                    for name in self.discharge_season_names
                ])
                seasonal_evap_mm = np.maximum(
                    220.0, 520.0 + 32.0 * np.maximum(seasonal_temp_c, 0.0))
                seasonal_evap_mm *= (
                    float(cfg.lake_evaporation_scale) * season_weights)
            else:
                seasonal_precip_mm = np.array([precipitation_mm], dtype=float)
                seasonal_evap_mm = np.array([potential_evap_mm], dtype=float)
            seasonal_seep_mm = seepage_mm * season_weights

            def external_inflow(wet_mask):
                """Remove runoff generated on the future water surface.

                That precipitation is accounted for explicitly below. Without
                this subtraction a lake receives its own rain twice: once as
                routed terrestrial runoff and again as direct precipitation.
                """
                if hasattr(self, "runoff_seasonal_mm"):
                    local = np.sum(
                        self.runoff_seasonal_mm[:, ys[wet_mask], xs[wet_mask]]
                        * area[ys[wet_mask], xs[wet_mask]][None, :] * 1000.0,
                        axis=1)
                    return np.maximum(routed_seasonal_inflow - local, 0.0)
                local = float(np.sum(
                    self.runoff_annual_mm[ys[wet_mask], xs[wet_mask]]
                    * area[ys[wet_mask], xs[wet_mask]] * 1000.0))
                return np.maximum(routed_seasonal_inflow - local, 0.0)

            seasonal_inflow = external_inflow(spill_wet)
            inflow = float(seasonal_inflow.sum())

            precip_spill = float(seasonal_precip_mm.sum()) * spill_area * 1000.0
            evap_spill = float(seasonal_evap_mm.sum()) * spill_area * 1000.0
            seep_spill = float(seasonal_seep_mm.sum()) * spill_area * 1000.0
            available_at_spill = inflow + precip_spill - evap_spill - seep_spill
            open_lake = available_at_spill > 0.0

            if open_lake:
                level = spill_level
            else:
                level = spill_level
                for _ in range(3):
                    trial_wet = ground < level
                    seasonal_inflow = external_inflow(trial_wet)
                    inflow = float(seasonal_inflow.sum())
                    net_loss_mm = max(
                        potential_evap_mm + seepage_mm - precipitation_mm, 1.0)
                    target_area = inflow / (net_loss_mm * 1000.0)
                    target_area = float(np.clip(
                        target_area, area[ys, xs].min(), spill_area))
                    index = int(np.searchsorted(
                        cumulative_area, target_area, side="left"))
                    index = min(index, len(order) - 1)
                    level = min(
                        spill_level, float(ground[order[index]]) + 0.01)

            wet = ground < level
            if not wet.any():
                continue
            wy, wx = ys[wet], xs[wet]
            lake_exclusions = np.asarray(getattr(
                self, "lake_exclusion_mask", np.zeros(shape, dtype=bool)),
                dtype=bool)
            excluded_anchors = lake_exclusions[wy, wx]
            if excluded_anchors.any():
                counts = getattr(self, "lake_exclusion_counts", {})
                for anchor_y, anchor_x in zip(
                        wy[excluded_anchors], wx[excluded_anchors]):
                    counts[(int(anchor_y), int(anchor_x))] = int(wet.sum())
                self.lake_exclusion_counts = counts
                continue
            seasonal_inflow = external_inflow(wet)
            inflow = float(seasonal_inflow.sum())
            wet_area = float(area[ys[wet], xs[wet]].sum())
            maximum_depth = float(level - ground[wet].min())
            deep_enough = maximum_depth >= float(cfg.lake_min_depth_m)
            large_enough = wet_area >= float(cfg.lake_min_area_km2)
            permanent = deep_enough and large_enough
            saline = (not open_lake and aridity >= float(
                cfg.lake_closed_salinity_aridity))
            if permanent:
                regime = "open" if open_lake else (
                    "closed_saline" if saline else "closed_fresh")
            else:
                regime = "seasonal_salt_pan" if saline else "seasonal_lake"

            node_id = len(nodes)
            if permanent:
                lake[wy, wx] = True
                regime_id[wy, wx] = {
                    "open": 1, "closed_fresh": 2, "closed_saline": 3}[regime]
            else:
                pan[wy, wx] = True
                regime_id[wy, wx] = (
                    5 if regime == "seasonal_salt_pan" else 4)
            lake_id[wy, wx] = node_id
            water_depth[wy, wx] = np.maximum(level - z[wy, wx], 0.0)

            seasonal_precipitation = seasonal_precip_mm * wet_area * 1000.0
            seasonal_evaporation = seasonal_evap_mm * wet_area * 1000.0
            seasonal_seepage = seasonal_seep_mm * wet_area * 1000.0
            precipitation_volume = float(seasonal_precipitation.sum())
            evaporation_volume = float(seasonal_evaporation.sum())
            seepage_volume = float(seasonal_seepage.sum())
            outflow = max(
                0.0, inflow + precipitation_volume
                - evaporation_volume - seepage_volume) if open_lake else 0.0
            seasonal_net = np.maximum(
                seasonal_inflow + seasonal_precipitation
                - seasonal_evaporation - seasonal_seepage, 0.0)
            if open_lake and outflow > 0.0:
                variable = seasonal_net / max(float(seasonal_net.sum()), 1.0)
                allocation = 0.62 * season_weights + 0.38 * variable
                allocation /= max(float(allocation.sum()), 1e-9)
                seasonal_outflow = outflow * allocation
            else:
                seasonal_outflow = np.zeros_like(seasonal_inflow)
            storage_change = (
                inflow + precipitation_volume - evaporation_volume
                - seepage_volume - outflow)
            volume_m3 = float((
                np.maximum(level - z[wy, wx], 0.0)
                * area[wy, wx] * 1.0e6).sum())
            residence = volume_m3 / max(outflow, inflow, 1.0)
            nodes.append(LakeNode(
                id=node_id,
                basin_id=int(basin.id),
                cells=np.column_stack((wy, wx)).astype(np.int64),
                regime=regime,
                hydrologically_open=bool(open_lake),
                level_m=float(level),
                area_km2=wet_area,
                volume_km3=volume_m3 / 1.0e9,
                maximum_depth_m=maximum_depth,
                pit=int(basin.pit),
                spill_cell=int(basin.spill_cell),
                outlet_cell=int(basin.outlet_cell) if open_lake else -1,
                inflow_m3yr=inflow,
                precipitation_m3yr=precipitation_volume,
                evaporation_m3yr=evaporation_volume,
                seepage_m3yr=seepage_volume,
                outflow_m3yr=outflow,
                seasonal_outflow_m3yr=tuple(
                    float(value) for value in seasonal_outflow),
                storage_change_m3yr=storage_change,
                residence_time_years=residence,
            ))
            self._route_lake_flux(
                int(basin.outlet_cell), outflow, seasonal_outflow)

        self.lake = lake
        self.salt_pan = pan
        self.water = lake | pan
        self.lake_id = lake_id
        self.lake_regime_id = regime_id
        self.lake_depth = water_depth
        self.lake_nodes = nodes
        self.lake_outlet = np.zeros(shape, dtype=bool)
        for node in nodes:
            if node.outlet_cell >= 0:
                oy, ox = divmod(int(node.outlet_cell), g.w)
                if self.land[oy, ox] and not self.water[oy, ox]:
                    self.lake_outlet[oy, ox] = True
        return self.lake

    def _route_lake_flux(self, outlet_cell, annual_outflow, seasonal_outflow):
        """Replace raw through-basin flux along the downstream channel path."""

        if outlet_cell < 0:
            return
        downstream = self._downstream_index().reshape(-1)
        land = self.land.reshape(-1)
        annual = self.discharge_m3yr.reshape(-1)
        seasonal_grid = getattr(self, "discharge_seasonal_m3yr", None)
        seasonal_flat = (seasonal_grid.reshape(seasonal_grid.shape[0], -1)
                         if seasonal_grid is not None else None)
        seasonal_target = np.asarray(seasonal_outflow, dtype=float)
        annual_delta = float(annual_outflow) - float(annual[outlet_cell])
        seasonal_delta = None
        if seasonal_flat is not None and seasonal_target.size == seasonal_flat.shape[0]:
            seasonal_delta = seasonal_target - seasonal_flat[:, outlet_cell]

        cursor = int(outlet_cell)
        seen = set()
        for _ in range(self.g.h * self.g.w):
            if cursor < 0 or cursor in seen or not land[cursor]:
                break
            seen.add(cursor)
            annual[cursor] = max(0.0, annual[cursor] + annual_delta)
            if seasonal_delta is not None:
                seasonal_flat[:, cursor] = np.maximum(
                    seasonal_flat[:, cursor] + seasonal_delta, 0.0)
                annual[cursor] = float(seasonal_flat[:, cursor].sum())
            cursor = int(downstream[cursor])

        if seasonal_flat is not None:
            seconds_year = (
                float(self.cfg.year_length_days)
                * float(self.cfg.day_length_hours) * 3600.0)
            weights = np.maximum(
                np.asarray(self.discharge_season_weights, dtype=float), 1e-6)
            for cell in seen:
                rates = seasonal_flat[:, cell] / (weights * seconds_year)
                y, x = divmod(cell, self.g.w)
                self.discharge_mean_m3s[y, x] = annual[cell] / seconds_year
                self.discharge_min_m3s[y, x] = float(rates.min())
                self.discharge_peak_m3s[y, x] = float(rates.max())
                self.permanence_index[y, x] = (
                    self.discharge_min_m3s[y, x]
                    / max(self.discharge_mean_m3s[y, x], 1e-9))

    def _basins(self, candidate, min_area, min_inflow, min_deep=0.0,
                keep=None, reject=None):
        """
        Connected basins of `candidate` that receive a real river and are worth
        drawing, tested whole rather than cell by cell.

        `min_deep` is asked of the basin's deepest point, not of every cell.
        Width is asked morphologically: the basin must survive a one-cell
        erosion, which is the difference between a lake and a flooded thalweg.
        """
        from .analysis import label_components
        out = np.zeros_like(candidate)
        if not candidate.any():
            return out
        h, w = candidate.shape
        _lab, comps = label_components(self.g, candidate, min_area_km2=min_area)
        for c in comps:
            ys, xs = c["cells"][:, 0], c["cells"][:, 1]
            if min_deep > 0.0 and float(self.lake_depth[ys, xs].max()) < min_deep:
                continue
            if not self._has_interior(candidate, ys, xs, h, w):
                continue
            if float(self.drainage_km2[ys, xs].max()) <= min_inflow:
                continue
            if reject is not None and reject(ys, xs):
                continue
            if keep is not None and not keep(ys, xs):
                continue
            out[ys, xs] = True
        return out

    @staticmethod
    def _has_interior(mask, ys, xs, h, w):
        """True if any cell of the basin has all four neighbours inside it."""
        up = mask[np.clip(ys - 1, 0, h - 1), xs]
        down = mask[np.clip(ys + 1, 0, h - 1), xs]
        left = mask[ys, (xs - 1) % w]
        right = mask[ys, (xs + 1) % w]
        return bool((up & down & left & right).any())

    # ------------------------------------------------------------------

    def trace_rivers(self):
        """
        Walk every headwater downstream to its mouth, collecting polylines and
        measuring true along-channel length.
        """
        g, cfg = self.g, self.cfg
        h, w = g.h, g.w
        drain = self.drainage_km2
        # At Preview/Quick resolution a single cell can cover more area than
        # the configured river threshold. Without a cell-count floor every
        # rainy land cell becomes a "river", producing the blue smudge users
        # see on coarse maps. Require a channel to gather at least five local
        # cells while retaining the physical km2 threshold at full resolution.
        effective_threshold = np.maximum(
            float(cfg.river_threshold_km2),
            np.asarray(g.cell_area_km2, dtype=float) * CHANNEL_MIN_CELLS)
        effective_major_threshold = np.maximum(
            float(cfg.major_river_threshold_km2),
            np.asarray(g.cell_area_km2, dtype=float) * MAJOR_CHANNEL_MIN_CELLS)
        water = np.asarray(getattr(self, "water", np.zeros_like(self.land)), dtype=bool)
        excluded = np.asarray(getattr(
            self, "channel_exclusion_mask", np.zeros((h, w), dtype=bool)),
            dtype=bool)
        down = self._downstream_index().reshape(-1)
        land_flat = self.land.reshape(-1)
        sink_flat = self.is_sink.reshape(-1)
        convergent = np.ones((h, w), dtype=bool)
        if int(getattr(cfg, "hydrology_model_version", 1)) >= 3:
            # Model version 3 decides where a channel is on the channel tree,
            # not on the dispersed hillslope field: area accumulated along
            # the single receiver each cell's thalweg chose, and only where
            # that flow has converged (more contributing cells than cells of
            # upstream path).  Without both, a wet plain below a range drew
            # as a solid sheet of "river" and a smooth mountain front as a
            # fan of parallel strips.  The saved drainage, discharge, lakes
            # and erosion are untouched; only which cells are drawn and
            # graphed as channels changes.
            flat_distance = np.asarray(getattr(
                self, "flat_distance", np.zeros((h, w), dtype=np.int32)))
            order = np.lexsort((flat_distance.reshape(-1),
                                np.asarray(self.filled).reshape(-1)))[::-1]
            area_flat = np.broadcast_to(
                np.asarray(g.cell_area_km2, dtype=float), (h, w)).reshape(-1)
            # A receiver that carries no flow fraction is a placeholder from
            # the distributed routing, not a channel edge: a level cell with
            # nowhere to go ends the tree instead of leaking area sideways.
            routed = np.ones(h * w, dtype=bool)
            if hasattr(self, "flow_fraction_a"):
                routed = ((np.asarray(self.flow_fraction_a).reshape(-1) > 0.0)
                          | (np.asarray(self.flow_fraction_b).reshape(-1) > 0.0))
            tree_km2, path_cells = channel_tree(
                down, order, land_flat, sink_flat | ~routed, area_flat)
            drain = tree_km2.reshape(h, w)
            self.channel_drainage_km2 = drain
            self.flow_path_cells = path_cells.reshape(h, w)
            self.flow_convergence = (
                tree_km2 / np.maximum(area_flat, 1e-9)
                / np.maximum(path_cells, 1)).reshape(h, w)
            min_convergence = float(getattr(cfg, "river_convergence_min", 1.5))
            if min_convergence > 0.0:
                convergent = self.flow_convergence >= min_convergence
        base_channel = (
            self.land & ~water & ~excluded & convergent
            & (drain >= effective_threshold))
        if hasattr(self, "discharge_mean_m3s"):
            perennial = (
                (self.discharge_min_m3s >= float(
                    cfg.river_perennial_min_discharge_m3s))
                & (self.permanence_index >= float(
                    cfg.river_perennial_min_fraction)))
            seasonal = (
                self.discharge_mean_m3s >= float(
                    cfg.river_min_mean_discharge_m3s))
            ephemeral = (
                self.discharge_peak_m3s >= float(
                    cfg.river_min_peak_discharge_m3s))
            active_channel = perennial | seasonal | ephemeral
            is_river = base_channel & active_channel
            self.channel_regime_id = np.zeros((h, w), dtype=np.int8)
            self.channel_regime_id[is_river & ephemeral] = 3
            self.channel_regime_id[is_river & seasonal] = 2
            self.channel_regime_id[is_river & perennial] = 1
        else:
            is_river = base_channel
            self.channel_regime_id = np.where(is_river, 1, 0).astype(np.int8)

        if (int(getattr(cfg, "hydrology_model_version", 1)) >= 3
                and hasattr(self, "flow_convergence")):
            # Convergence starts channels; continuity keeps them whole.
            allowed = (land_flat & ~water.reshape(-1) & ~excluded.reshape(-1)
                       & ~sink_flat)
            river_flat, regime_flat = channel_continuity(
                is_river.reshape(-1), down, order, allowed,
                self.channel_regime_id.reshape(-1))
            is_river = river_flat.reshape(h, w)
            self.channel_regime_id = regime_flat.reshape(h, w).astype(np.int8)

        river_flat = is_river.reshape(-1)
        water_flat = water.reshape(-1)
        lake_id_flat = np.asarray(
            getattr(self, "lake_id", np.full((h, w), -1)), dtype=np.int32).reshape(-1)
        drain_flat = drain.reshape(-1)

        # A headwater is a river cell with no river cell flowing into it.
        inflow = np.zeros(h * w, dtype=np.int32)
        idxs = np.nonzero(river_flat & land_flat & ~sink_flat)[0]
        for idx in idxs:
            destination = int(down[idx])
            if destination >= 0 and river_flat[destination]:
                inflow[destination] += 1
        heads = [i for i in idxs if inflow[i] == 0]
        # Length of the step each cell actually takes, not a blanket diagonal:
        # using the diagonal everywhere inflates every river by up to 41%.
        jj, ii = np.meshgrid(np.arange(h), np.arange(w), indexing="ij")
        seg_len = self.step_len[self.flow_dir, jj, ii].reshape(-1)
        rivers = []
        visited_main = np.zeros(h * w, dtype=bool)

        for head in heads:
            path = [head]
            seen = {head}
            length = 0.0
            cur = head
            guard = 0
            terminal_kind = "sink"
            terminal_lake_id = -1
            while guard < 20000:
                guard += 1
                if sink_flat[cur] or not land_flat[cur]:
                    terminal_kind = "ocean" if not land_flat[cur] else "sink"
                    break
                nxt = int(down[cur])
                if nxt < 0:
                    terminal_kind = "sink"
                    break
                if water_flat[nxt]:
                    # Stop at the shore.  The lake node transports discharge to
                    # its one solved outlet; a visible channel never crosses the
                    # standing-water polygon.
                    length += seg_len[cur] * 0.5
                    terminal_kind = "lake"
                    terminal_lake_id = int(lake_id_flat[nxt])
                    break
                if nxt in seen:
                    terminal_kind = "loop"
                    break
                length += seg_len[cur]
                path.append(nxt)
                seen.add(nxt)
                cur = nxt
                if not land_flat[cur]:
                    terminal_kind = "ocean"
                    break
            if len(path) < 6:
                continue
            last_land = int(path[-1]) if land_flat[int(path[-1])] else int(path[-2])
            rivers.append(
                {
                    "path": np.array(path, dtype=np.int64),
                    "length_km": float(length),
                    "mouth": int(path[-1]),
                    "discharge_m3yr": float(
                        self.discharge_m3yr.reshape(-1)[last_land]),
                    "drainage_km2": float(drain_flat[last_land]),
                    "terminal_kind": terminal_kind,
                    "terminal_lake_id": terminal_lake_id,
                }
            )

        # Preserve every headwater path for cartography. The public ``rivers``
        # list below remains one record per drainage basin, which is the useful
        # unit for naming and worldbook measurements.
        self.river_branches = list(rivers)
        self.is_river = is_river
        self._build_channel_graph(is_river, down, inflow)
        connections = {
            int(node.id): {"inlet_branch_ids": [], "outlet_branch_ids": []}
            for node in getattr(self, "lake_nodes", [])}
        outlet_to_lake = {
            int(node.outlet_cell): int(node.id)
            for node in getattr(self, "lake_nodes", []) if node.outlet_cell >= 0}
        for branch_id, branch in enumerate(self.river_branches):
            lake_id = int(branch.get("terminal_lake_id", -1))
            if lake_id in connections:
                connections[lake_id]["inlet_branch_ids"].append(branch_id)
            source_lake = outlet_to_lake.get(int(branch["path"][0]))
            if source_lake in connections:
                connections[source_lake]["outlet_branch_ids"].append(branch_id)
        self.lake_connections = connections

        # Every headwater traces to the sea, so a single large basin yields one
        # entry per tributary -- all sharing a mouth, a basin area and a
        # discharge. Collapse them to one record per outlet and quote the
        # longest headwater-to-mouth path, which is how river length is
        # conventionally measured.
        by_mouth = {}
        for r in rivers:
            cur = by_mouth.get(r["mouth"])
            if cur is None:
                r["tributaries"] = 1
                by_mouth[r["mouth"]] = r
                continue
            cur["tributaries"] += 1
            cur["drainage_km2"] = max(cur["drainage_km2"], r["drainage_km2"])
            cur["discharge_m3yr"] = max(cur["discharge_m3yr"], r["discharge_m3yr"])
            if r["length_km"] > cur["length_km"]:
                cur["length_km"] = r["length_km"]
                cur["path"] = r["path"]
        rivers = list(by_mouth.values())

        rivers.sort(key=lambda r: -r["drainage_km2"])
        self.rivers = rivers
        self.is_river = is_river
        self.is_major_river = is_river & (drain >= effective_major_threshold)
        self._label_drainage_basins()
        self.effective_river_threshold_km2 = effective_threshold
        self.effective_major_river_threshold_km2 = effective_major_threshold
        self.deltas = self.find_deltas(rivers)
        branch_lengths = [float(r["length_km"]) for r in self.river_branches]
        outlet_count = sum(
            not bool(land_flat[int(r["path"][-1])]) for r in self.river_branches)
        routed_steps = []
        for branch in self.river_branches:
            path = np.asarray(branch["path"], dtype=np.int64)
            if path.size > 1:
                routed_steps.extend(self.flow_dir.reshape(-1)[path[:-1]].tolist())
        diagonal_steps = sum(int(direction) in (1, 3, 5, 7)
                             for direction in routed_steps)
        self.river_diagnostics = {
            "routed_river_cells": int(is_river.sum()),
            "headwater_branches": len(self.river_branches),
            "river_systems": len(rivers),
            "major_river_cells": int(self.is_major_river.sum()),
            "longest_channel_km": round(max(branch_lengths, default=0.0), 1),
            "median_channel_km": round(float(np.median(branch_lengths)), 1)
                if branch_lengths else 0.0,
            "ocean_outlet_share": round(
                outlet_count / max(len(self.river_branches), 1), 4),
            "endorheic_outlet_share": round(
                1.0 - outlet_count / max(len(self.river_branches), 1), 4),
            "diagonal_step_share": round(
                diagonal_steps / max(len(routed_steps), 1), 4),
            "lake_inlet_branches": sum(
                len(value["inlet_branch_ids"]) for value in connections.values()),
            "lake_outlet_branches": sum(
                len(value["outlet_branch_ids"]) for value in connections.values()),
            "open_lakes": sum(
                node.hydrologically_open
                for node in getattr(self, "lake_nodes", [])),
            "closed_lakes": sum(
                node.regime.startswith("closed")
                for node in getattr(self, "lake_nodes", [])),
            "renderer": "canonical D-infinity tangent-constrained vector reaches",
        }
        return rivers

    def _label_drainage_basins(self):
        """Assign every land cell to its ocean or closed-basin terminus.

        Open lakes are transparent graph nodes: upstream cells follow their
        solved outlet and retain the downstream basin identifier. Closed lakes
        are terminal basins. The resulting raster powers watershed inspection,
        filtering, and scientific export without recomputing graph topology.
        """

        g = self.g
        n = g.h * g.w
        land = np.asarray(self.land, dtype=bool).reshape(-1)
        water = np.asarray(
            getattr(self, "water", np.zeros(self.land.shape)),
            dtype=bool).reshape(-1)
        downstream = self._downstream_index().reshape(-1)
        cell_area = np.broadcast_to(
            np.asarray(g.cell_area_km2, dtype=float), self.land.shape).reshape(-1)
        drainage = np.asarray(self.drainage_km2, dtype=float).reshape(-1)
        lake_id = np.asarray(
            getattr(self, "lake_id", np.full(self.land.shape, -1)),
            dtype=np.int32).reshape(-1)
        nodes = {int(node.id): node for node in getattr(self, "lake_nodes", [])}

        # Terminal keys are separate from presentation IDs. Ocean outlets use
        # their cell index; closed lakes and defensive sink fallbacks live in a
        # disjoint namespace above the raster's cell count.
        terminal = np.full(n, -1, dtype=np.int64)
        terminal[~land] = np.flatnonzero(~land)
        closed_offset = n
        for flat_cell in np.flatnonzero(water):
            lid = int(lake_id[flat_cell])
            node = nodes.get(lid)
            if (node is None or node.outlet_cell < 0
                    or not node.hydrologically_open):
                terminal[flat_cell] = closed_offset + max(lid, 0)

        visiting = np.zeros(n, dtype=np.int8)
        for start_value in np.flatnonzero(land):
            start = int(start_value)
            if terminal[start] >= 0:
                continue
            path = []
            cursor = start
            terminus = -1
            for _ in range(n + 1):
                if cursor < 0 or cursor >= n:
                    terminus = closed_offset + n + start
                    break
                if terminal[cursor] >= 0:
                    terminus = int(terminal[cursor])
                    break
                if visiting[cursor] == 1:
                    # Conditioning should make this impossible. A stable sink
                    # key still keeps corrupt imported terrain finite.
                    cycle = path[path.index(cursor):] if cursor in path else [cursor]
                    terminus = closed_offset + n + min(cycle)
                    break
                visiting[cursor] = 1
                path.append(cursor)
                if water[cursor]:
                    node = nodes.get(int(lake_id[cursor]))
                    if (node is not None and node.hydrologically_open
                            and node.outlet_cell >= 0):
                        cursor = int(node.outlet_cell)
                        continue
                    terminus = closed_offset + max(int(lake_id[cursor]), 0)
                    break
                nxt = int(downstream[cursor])
                if nxt < 0:
                    terminus = closed_offset + n + cursor
                    break
                cursor = nxt
            if terminus < 0:
                terminus = closed_offset + n + start
            for cell in path:
                terminal[cell] = terminus
                visiting[cell] = 2

        land_keys = terminal[land]
        unique, inverse = np.unique(land_keys, return_inverse=True)
        areas = np.bincount(inverse, weights=cell_area[land])
        maximum_drainage = np.zeros(len(unique), dtype=float)
        np.maximum.at(maximum_drainage, inverse, drainage[land])
        order = np.argsort(-areas, kind="stable")
        key_to_id = {int(unique[index]): rank + 1
                     for rank, index in enumerate(order)}
        basin = np.zeros(n, dtype=np.int32)
        basin[land] = np.array(
            [key_to_id[int(key)] for key in land_keys], dtype=np.int32)
        self.drainage_basin_id = basin.reshape(self.land.shape)

        summaries = []
        for rank, source_index in enumerate(order, 1):
            key = int(unique[source_index])
            closed = key >= closed_offset
            lake_node = None
            if closed and key < closed_offset + n:
                lake_node = nodes.get(key - closed_offset)
            terminal_cell = (
                int(lake_node.pit) if lake_node is not None else
                key if not closed else max(key - closed_offset - n, -1))
            summaries.append({
                "id": int(rank),
                "area_km2": float(areas[source_index]),
                "maximum_drainage_km2": float(maximum_drainage[source_index]),
                "terminal_kind": (
                    "closed_lake" if lake_node is not None else
                    "closed_sink" if closed else "ocean"),
                "terminal_cell": int(terminal_cell),
                "lake_id": int(lake_node.id) if lake_node is not None else -1,
            })
        self.drainage_basins = summaries

    def _build_channel_graph(self, is_river, downstream, inflow):
        """Split the canonical channel forest into source/confluence reaches."""

        g = self.g
        river = np.asarray(is_river, dtype=bool).reshape(-1)
        downstream = np.asarray(downstream, dtype=np.int64).reshape(-1)
        inflow = np.asarray(inflow, dtype=np.int32).reshape(-1)
        water = np.asarray(
            getattr(self, "water", np.zeros((g.h, g.w))), dtype=bool).reshape(-1)
        nodes = np.flatnonzero(river & (inflow != 1))
        reaches = []
        for start in nodes:
            start = int(start)
            path = [start]
            cursor = start
            seen = {start}
            for _ in range(g.h * g.w):
                nxt = int(downstream[cursor])
                if nxt < 0:
                    break
                if water[nxt]:
                    break
                path.append(nxt)
                if not river[nxt]:
                    break
                if nxt in seen:
                    break
                seen.add(nxt)
                cursor = nxt
                if inflow[cursor] != 1:
                    break
            if len(path) < 2:
                continue
            reaches.append({
                "id": len(reaches),
                "start": start,
                "end": int(path[-1]),
                "path": np.asarray(path, dtype=np.int64),
                "upstream_reaches": [],
                "downstream_reach": -1,
            })

        starts = {}
        for reach in reaches:
            starts.setdefault(int(reach["start"]), []).append(int(reach["id"]))
        ends = {}
        for reach in reaches:
            ends.setdefault(int(reach["end"]), []).append(int(reach["id"]))
        for reach in reaches:
            rid = int(reach["id"])
            end = int(reach["end"])
            candidates = [value for value in starts.get(end, []) if value != rid]
            if candidates:
                reach["downstream_reach"] = int(candidates[0])
            reach["upstream_reaches"] = [
                int(value) for value in ends.get(int(reach["start"]), [])
                if value != rid]

        self.river_reaches = reaches
        self.river_nodes = [
            {"cell": int(cell), "upstream_count": int(inflow[cell]),
             "kind": ("source" if inflow[cell] == 0 else "confluence")}
            for cell in nodes
        ]
        self._characterize_reaches()

    def _characterize_reaches(self):
        """Attach physical hierarchy, dimensions, morphology, and geometry."""

        reaches = self.river_reaches
        if not reaches:
            shape = self.land.shape
            self.stream_order = np.zeros(shape, dtype=np.int16)
            self.channel_morphology_id = np.zeros(shape, dtype=np.int8)
            self.channel_width_m = np.zeros(shape, dtype=np.float32)
            self.channel_depth_m = np.zeros(shape, dtype=np.float32)
            self.floodplain_width_km = np.zeros(shape, dtype=np.float32)
            self.river_geometry_diagnostics = {
                "reach_count": 0, "orthogonal_turn_share": 0.0}
            return
        g, cfg = self.g, self.cfg
        q_mean = np.asarray(
            getattr(self, "discharge_mean_m3s", self.discharge_m3yr), dtype=float).reshape(-1)
        q_min = np.asarray(
            getattr(self, "discharge_min_m3s", q_mean.reshape(self.land.shape)),
            dtype=float).reshape(-1)
        q_peak = np.asarray(
            getattr(self, "discharge_peak_m3s", q_mean.reshape(self.land.shape)),
            dtype=float).reshape(-1)
        slope_field = np.asarray(self.max_slope, dtype=float).reshape(-1)
        vegetation = np.asarray(
            getattr(self, "vegetation_interception", np.zeros(self.land.shape)),
            dtype=float).reshape(-1)
        permeability = np.asarray(
            getattr(self, "substrate_permeability", np.full(self.land.shape, 0.4)),
            dtype=float).reshape(-1)
        glacial = np.asarray(
            getattr(self.glaciation, "erosion_m", np.zeros(self.land.shape)),
            dtype=float).reshape(-1)
        max_glacial = max(float(getattr(cfg, "glacial_max_erosion_m", 185.0)), 1.0)

        for reach in reaches:
            path = np.asarray(reach["path"], dtype=np.int64)
            land_path = path[self.land.reshape(-1)[path]]
            sample = land_path if land_path.size else path[:1]
            mean_q = float(np.nanmax(q_mean[sample]))
            minimum_q = float(np.nanmin(q_min[sample]))
            peak_q = float(np.nanmax(q_peak[sample]))
            slope = float(np.nanmedian(np.maximum(slope_field[sample], 0.0)))
            variability = peak_q / max(mean_q, 1e-6)
            permanence = minimum_q / max(mean_q, 1e-6)
            confinement = float(np.clip(
                0.18 + 18.0 * slope + 0.28 * np.nanmedian(
                    glacial[sample] / max_glacial), 0.0, 1.0))
            sediment = float(np.clip(
                float(cfg.sediment_supply_scale)
                * (0.18 + 12.0 * slope
                   + 0.42 * np.nanmedian(glacial[sample] / max_glacial)),
                0.0, 1.0))
            cohesion = float(np.clip(
                float(cfg.bank_cohesion_scale)
                * (0.28 + 3.2 * np.nanmedian(vegetation[sample])
                   + 0.22 * (1.0 - np.nanmedian(permeability[sample]))),
                0.0, 1.0))
            maturity = float(np.clip(
                np.log1p(float(cfg.landscape_erosional_age_myr)) / np.log(81.0),
                0.0, 1.0))

            if slope > 0.010 or confinement > 0.78:
                morphology = "confined"
                sinuosity = 1.04
            elif (sediment >= float(cfg.channel_braiding_threshold)
                  and variability > 1.55 and slope > 0.0007):
                morphology = "braided"
                sinuosity = 1.10
            elif (slope < 0.00035 and cohesion > 0.62 and sediment < 0.45
                  and confinement < 0.38 and mean_q > 220.0
                  and permanence > 0.52):
                morphology = "anastomosing"
                sinuosity = 1.28
            elif slope < 0.0035 and confinement < 0.62:
                morphology = "meandering"
                sinuosity = 1.20 + 0.42 * maturity * (1.0 - confinement)
            else:
                morphology = "wandering"
                sinuosity = 1.10 + 0.16 * maturity

            # Regional hydraulic-geometry relationships.  Exact cross-sections
            # are unresolved, but downstream reaches are now consistently wider
            # and deeper in physical units rather than only thicker ink.
            bankfull = max(peak_q, mean_q, 0.01)
            width_m = float(np.clip(4.8 * bankfull ** 0.50, 1.2, 2600.0))
            depth_m = float(np.clip(0.42 * bankfull ** 0.30, 0.18, 45.0))
            floodplain_km = float(np.clip(
                width_m / 1000.0 * (8.0 + 34.0 * (1.0 - confinement))
                * float(cfg.floodplain_development), 0.0, 95.0))
            path_rows, path_cols = np.unravel_index(path, (g.h, g.w))
            if path.size > 1:
                length_km = float(np.sum(
                    self.step_len[
                        self.flow_dir[path_rows[:-1], path_cols[:-1]],
                        path_rows[:-1], path_cols[:-1]]))
            else:
                length_km = 0.0

            reach.update({
                "mean_discharge_m3s": mean_q,
                "minimum_discharge_m3s": minimum_q,
                "peak_discharge_m3s": peak_q,
                "variability": variability,
                "permanence": permanence,
                "slope": slope,
                "confinement": confinement,
                "sediment_supply": sediment,
                "bank_cohesion": cohesion,
                "morphology": morphology,
                "sinuosity_target": sinuosity,
                "bankfull_width_m": width_m,
                "bankfull_depth_m": depth_m,
                "floodplain_width_km": floodplain_km,
                "length_km": length_km,
            })

        # Strahler order is evaluated on the reach DAG.
        orders = np.zeros(len(reaches), dtype=np.int16)
        for _ in range(len(reaches) + 1):
            changed = False
            for reach in reaches:
                rid = int(reach["id"])
                upstream = [int(value) for value in reach["upstream_reaches"]]
                if not upstream:
                    value = 1
                elif any(orders[value] == 0 for value in upstream):
                    continue
                else:
                    incoming = orders[upstream]
                    maximum = int(incoming.max())
                    value = maximum + 1 if int((incoming == maximum).sum()) >= 2 else maximum
                if orders[rid] != value:
                    orders[rid] = value
                    changed = True
            if not changed:
                break
        for reach in reaches:
            rid = int(reach["id"])
            reach["stream_order"] = int(max(orders[rid], 1))
            reach["geometry_xy"] = self._reach_geometry(reach)

        # Rasterize the canonical graph back into queryable physical fields.
        # Shared confluence cells retain the largest hierarchy/dimensions.
        shape = self.land.shape
        self.stream_order = np.zeros(shape, dtype=np.int16)
        self.channel_morphology_id = np.zeros(shape, dtype=np.int8)
        self.channel_width_m = np.zeros(shape, dtype=np.float32)
        self.channel_depth_m = np.zeros(shape, dtype=np.float32)
        self.floodplain_width_km = np.zeros(shape, dtype=np.float32)
        flat_order = self.stream_order.reshape(-1)
        flat_morphology = self.channel_morphology_id.reshape(-1)
        flat_width = self.channel_width_m.reshape(-1)
        flat_depth = self.channel_depth_m.reshape(-1)
        flat_floodplain = self.floodplain_width_km.reshape(-1)
        for reach in sorted(reaches, key=lambda value: (
                int(value["stream_order"]), float(value["mean_discharge_m3s"]))):
            cells = np.asarray(reach["path"], dtype=np.int64)
            cells = cells[self.is_river.reshape(-1)[cells]]
            if cells.size == 0:
                continue
            flat_order[cells] = np.maximum(
                flat_order[cells], int(reach["stream_order"]))
            flat_morphology[cells] = CHANNEL_MORPHOLOGY_IDS[
                str(reach["morphology"])]
            flat_width[cells] = np.maximum(
                flat_width[cells], float(reach["bankfull_width_m"]))
            flat_depth[cells] = np.maximum(
                flat_depth[cells], float(reach["bankfull_depth_m"]))
            flat_floodplain[cells] = np.maximum(
                flat_floodplain[cells], float(reach["floodplain_width_km"]))

        turns = 0
        orthogonal = 0
        for reach in reaches:
            points = np.asarray(reach["geometry_xy"], dtype=float)
            if len(points) < 3:
                continue
            vectors = np.diff(points, axis=0)
            norms = np.linalg.norm(vectors, axis=1)
            valid = (norms[:-1] > 1e-8) & (norms[1:] > 1e-8)
            if not valid.any():
                continue
            cosines = np.einsum("ij,ij->i", vectors[:-1], vectors[1:]) / np.maximum(
                norms[:-1] * norms[1:], 1e-9)
            turns += int(valid.sum())
            orthogonal += int((valid & (np.abs(cosines) < 0.08)).sum())
        self.river_geometry_diagnostics = {
            "reach_count": len(reaches),
            "orthogonal_turns": orthogonal,
            "routed_turns": turns,
            "orthogonal_turn_share": round(orthogonal / max(turns, 1), 6),
            "geometry": "D-infinity tangent-constrained cubic reaches",
        }

    def _reach_geometry(self, reach):
        """Construct a seam-safe cubic flow line aligned to continuous angles."""

        path = np.asarray(reach["path"], dtype=np.int64)
        rows, columns = np.unravel_index(path, (self.g.h, self.g.w))
        x = columns.astype(float) + 0.5
        y = rows.astype(float) + 0.5
        for index in range(1, len(x)):
            delta = x[index] - x[index - 1]
            if delta > self.g.w / 2:
                x[index:] -= self.g.w
            elif delta < -self.g.w / 2:
                x[index:] += self.g.w
        centres = np.column_stack((x, y))
        if len(centres) < 2:
            return centres

        theta = np.asarray(
            getattr(self, "flow_angle_rad", self.flow_dir * (np.pi / 4.0)),
            dtype=float).reshape(-1)[path]
        # Convert physical east/north bearings into equirectangular cell-space
        # tangents.  Longitude cells narrow poleward, so the x component must
        # account for the local metric before normalization.
        dlon = np.maximum(self.g.dlon_km[rows, columns], 1e-6)
        tx = np.sin(theta) / dlon
        ty = -np.cos(theta) / max(float(self.g.dlat_km), 1e-6)
        norm = np.maximum(np.hypot(tx, ty), 1e-9)
        tangent = np.column_stack((tx / norm, ty / norm))

        pieces = [centres[0]]
        samples = 4
        for index in range(len(centres) - 1):
            p0, p1 = centres[index], centres[index + 1]
            distance = float(np.linalg.norm(p1 - p0))
            m0 = tangent[index] * distance * 0.42
            m1 = tangent[index + 1] * distance * 0.42
            for value in np.linspace(0.0, 1.0, samples + 1)[1:]:
                t2, t3 = value * value, value * value * value
                point = (
                    (2 * t3 - 3 * t2 + 1) * p0
                    + (t3 - 2 * t2 + value) * m0
                    + (-2 * t3 + 3 * t2) * p1
                    + (t3 - t2) * m1)
                pieces.append(point)
        points = np.asarray(pieces, dtype=float)

        morphology = reach["morphology"]
        if morphology in ("meandering", "wandering", "anastomosing") and len(points) > 4:
            segments = np.linalg.norm(np.diff(points, axis=0), axis=1)
            distance = np.concatenate(([0.0], np.cumsum(segments)))
            direction = np.gradient(points, axis=0)
            dn = np.maximum(np.linalg.norm(direction, axis=1), 1e-9)
            normal = np.column_stack((-direction[:, 1] / dn, direction[:, 0] / dn))
            amplitude = float(np.clip(
                0.08 + 0.34 * (float(reach["sinuosity_target"]) - 1.0)
                * float(self.cfg.channel_meander_scale), 0.0, 0.42))
            wavelength = max(2.8, 5.5 - 2.0 * float(reach["confinement"]))
            phase = (int(reach["id"]) * 0.754877666) % (2.0 * np.pi)
            offset = np.sin(distance * 2.0 * np.pi / wavelength + phase) * amplitude
            taper = np.clip(np.minimum(distance, distance[-1] - distance)
                            / max(distance[-1] * 0.10, 1e-6), 0.0, 1.0)
            points += normal * (offset * taper)[:, None]

        points[:, 0] = np.mod(points[:, 0], self.g.w)
        points[:, 1] = np.clip(points[:, 1], 0.0, self.g.h - 1e-6)
        return points

    # ------------------------------------------------------------------

    def find_deltas(self, rivers):
        """
        Which mouths build a delta, decided by the simulation rather than the pen.

        A delta forms where a big river arrives with almost no gradient left and
        drops its load onto a shelf shallow enough to build on. All three of
        those are already fields here, so the renderer never has to guess: it
        asks, and draws a fan only where one is owed.

        Returns the mouth cell, the outward bearing of the channel, and how far
        the fan reaches, which scales with the load the river is carrying.
        """
        g, cfg = self.g, self.cfg
        h, w = g.h, g.w
        out = []
        for r in rivers:
            path = r["path"]
            if len(path) < 6 or r["drainage_km2"] < cfg.delta_min_drainage_km2:
                continue
            mouth = int(path[-1])
            my, mx = divmod(mouth, w)
            if self.land[my, mx]:
                continue                    # ends in a sink, not at the sea
            # Slope over the last stretch of channel, in m per m.
            a = int(path[max(0, len(path) - 6)])
            ay, ax = divmod(a, w)
            b = int(path[-2])
            by, bx = divmod(b, w)
            drop = float(self.elev[ay, ax] - self.elev[by, bx])
            run_km = 0.0
            for k in range(max(0, len(path) - 6), len(path) - 2):
                cy, cx = divmod(int(path[k]), w)
                run_km += float(self.step_len[self.flow_dir[cy, cx], cy, cx])
            slope = drop / max(run_km * 1000.0, 1.0)
            if slope > cfg.delta_max_slope:
                continue
            if self.elev[my, mx] < cfg.delta_max_depth_m:
                continue                    # drops straight into deep water
            # Outward bearing, from the last land cell to the mouth.
            dy, dx = my - by, mx - bx
            if dx > w // 2:
                dx -= w
            if dx < -w // 2:
                dx += w
            if dy == 0 and dx == 0:
                continue
            grade = (np.log10(max(r["drainage_km2"], 1.0))
                     - np.log10(max(cfg.delta_min_drainage_km2, 1.0)))
            reach = float(np.clip(0.42 + grade * 0.65, 0.42, 1.0)) * cfg.delta_reach_km
            out.append({"row": my, "col": mx, "dy": float(dy), "dx": float(dx),
                        "drainage_km2": r["drainage_km2"], "reach_km": reach})
        return out

    # ------------------------------------------------------------------

    def erode(self, strength=1.0):
        """One round of stream-power incision plus hillslope diffusion.

        The arithmetic lives in `erosion_increment` so the Erosion Lab can
        preview exactly what a run would do rather than an approximation of
        it. A lab that models the model is worse than no lab.
        """
        self.elev = erosion_increment(
            self.g, self.elev, self.land, self.drainage_km2, self.max_slope,
            self.cfg, strength=strength)["elevation"]
        return self.elev

    # ------------------------------------------------------------------

    def export_fields(self):
        """Return stable, lossless cell fields for the saved world archive."""

        fields = {
            "drainage_km2": self.drainage_km2.astype(np.float32),
            "is_river": self.is_river,
            "lake": self.lake,
            "salt_pan": self.salt_pan,
        }
        if int(getattr(self.cfg, "hydrology_model_version", 1)) < 2:
            return fields

        fields.update({
            "flow_angle_rad": self.flow_angle_rad.astype(np.float32),
            "flow_receiver_a": self.flow_receiver_a.astype(np.int32),
            "flow_receiver_b": self.flow_receiver_b.astype(np.int32),
            "flow_fraction_a": self.flow_fraction_a.astype(np.float32),
            "flow_fraction_b": self.flow_fraction_b.astype(np.float32),
            "drainage_basin_id": self.drainage_basin_id.astype(np.int32),
            "depression_id": self.depression_id.astype(np.int32),
            "depression_depth_m": self.depression_depth.astype(np.float32),
            "lake_id": self.lake_id.astype(np.int32),
            "lake_regime_id": self.lake_regime_id.astype(np.int8),
            "lake_depth_m": self.lake_depth.astype(np.float32),
            "lake_outlet": self.lake_outlet,
            "runoff_annual_mm": self.runoff_annual_mm.astype(np.float32),
            "snowpack_mm": self.snowpack_mm.astype(np.float32),
            "snowmelt_fraction": self.snowmelt_fraction.astype(np.float32),
            "groundwater_storage_mm": self.groundwater_storage_mm.astype(np.float32),
            "substrate_permeability": self.substrate_permeability.astype(np.float32),
            "permafrost_fraction": self.permafrost_fraction.astype(np.float32),
            "discharge_mean_m3s": self.discharge_mean_m3s.astype(np.float32),
            "discharge_min_m3s": self.discharge_min_m3s.astype(np.float32),
            "discharge_peak_m3s": self.discharge_peak_m3s.astype(np.float32),
            "permanence_index": self.permanence_index.astype(np.float32),
            "channel_regime_id": self.channel_regime_id.astype(np.int8),
            "stream_order": self.stream_order.astype(np.int16),
            "channel_morphology_id": self.channel_morphology_id.astype(np.int8),
            "channel_width_m": self.channel_width_m.astype(np.float32),
            "channel_depth_m": self.channel_depth_m.astype(np.float32),
            "floodplain_width_km": self.floodplain_width_km.astype(np.float32),
        })
        season_keys = ("midwinter", "spring", "midsummer", "autumn")
        for index, key in enumerate(season_keys):
            if index < self.runoff_seasonal_mm.shape[0]:
                fields[f"runoff_{key}_mm"] = self.runoff_seasonal_mm[
                    index].astype(np.float32)
            if index < self.discharge_seasonal_m3yr.shape[0]:
                seconds = (float(self.cfg.year_length_days)
                           * float(self.cfg.day_length_hours) * 3600.0
                           * max(float(self.discharge_season_weights[index]), 1e-6))
                fields[f"discharge_{key}_m3s"] = (
                    self.discharge_seasonal_m3yr[index] / seconds).astype(np.float32)
        return fields

    # ------------------------------------------------------------------

    def run(self, erosion_passes=None):
        if erosion_passes is None:
            erosion_passes = self.cfg.erosion_passes
        for i in range(erosion_passes + 1):
            self.fill_depressions()
            self.flow_directions()
            self.accumulate()
            if i < erosion_passes:
                self.erode()
        self.classify_water()
        self.trace_rivers()
        return self
