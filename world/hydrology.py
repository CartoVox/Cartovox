"""
Surface water: where it collects, which way it runs, and how it cuts.

Steps
  1. Fill depressions (Planchon-Darboux, vectorised) so every land cell has a
     downhill path to the sea, and record what got filled -- those are lakes.
  2. D8 flow directions on the filled surface.
  3. Accumulate precipitation-weighted discharge in descending elevation order.
  4. Trace river channels, measure their length, and find their mouths.
  5. Stream-power erosion, so the terrain carries the marks of its own rivers.

Endorheic basins are kept separate: a basin whose outlet is above sea level and
whose inflow cannot balance evaporation becomes a salt pan rather than a lake.
"""

import numpy as np

from .sphere import Grid

# D8 neighbour offsets, matching Grid.neighbors8 order (N,NE,E,SE,S,SW,W,NW)
D8_DY = np.array([-1, -1, 0, 1, 1, 1, 0, -1])    # row delta (row 0 = north pole)
D8_DX = np.array([0, 1, 1, 1, 0, -1, -1, -1])    # col delta (col + = east)


class Hydrology:
    def __init__(self, grid: Grid, cfg, elevation, land, precip_mm, temp_c):
        self.g = grid
        self.cfg = cfg
        self.elev = elevation.astype(np.float64)
        self.land = land
        self.precip = precip_mm
        self.temp = temp_c

    # ------------------------------------------------------------------

    def fill_depressions(self, eps=1e-3, max_iter=4000):
        """
        Planchon-Darboux: start every interior cell at +infinity, then let the
        surface relax down from the ocean. Vectorised, so it is a few hundred
        numpy passes instead of a million-element priority queue.
        """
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
        """Steepest-descent D8 on the filled surface."""
        g = self.g
        z = self.filled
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
        self.flow_dir = np.argmax(slope, axis=0).astype(np.int8)
        self.max_slope = slope.max(axis=0)
        # Flat or rising everywhere -> a sink (ocean, or a lake surface)
        self.is_sink = self.max_slope <= 0.0
        return self.flow_dir

    def _downstream_index(self):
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
        n = h * w

        # Runoff generated locally: rain minus a crude evapotranspiration term.
        et = np.clip(0.30 + 0.022 * np.clip(self.temp, -5, 35), 0.25, 0.92)
        runoff = np.maximum(self.precip * (1.0 - et), 0.0) / 1000.0     # m/yr
        vol = runoff * g.cell_area_km2 * 1e6                            # m^3/yr
        vol = np.where(self.land, vol, 0.0)

        area = np.where(self.land, g.cell_area_km2, 0.0)

        down = self._downstream_index().reshape(-1)
        order = np.argsort(self.filled.reshape(-1))[::-1]
        land_flat = self.land.reshape(-1)
        sink_flat = self.is_sink.reshape(-1)

        acc_a = area.reshape(-1).astype(np.float64).copy()
        acc_v = vol.reshape(-1).astype(np.float64).copy()

        for idx in order:
            if not land_flat[idx] or sink_flat[idx]:
                continue
            d = down[idx]
            acc_a[d] += acc_a[idx]
            acc_v[d] += acc_v[idx]

        self.drainage_km2 = acc_a.reshape(h, w)
        self.discharge_m3yr = acc_v.reshape(h, w)
        return self.drainage_km2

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
            np.asarray(g.cell_area_km2, dtype=float) * 5.0)
        effective_major_threshold = np.maximum(
            float(cfg.major_river_threshold_km2),
            np.asarray(g.cell_area_km2, dtype=float) * 24.0)
        is_river = self.land & (drain >= effective_threshold)

        down = self._downstream_index().reshape(-1)
        river_flat = is_river.reshape(-1)
        land_flat = self.land.reshape(-1)
        sink_flat = self.is_sink.reshape(-1)
        drain_flat = drain.reshape(-1)

        # A headwater is a river cell with no river cell flowing into it.
        inflow = np.zeros(h * w, dtype=np.int32)
        idxs = np.nonzero(river_flat & land_flat & ~sink_flat)[0]
        for idx in idxs:
            if river_flat[down[idx]]:
                inflow[down[idx]] += 1
        heads = [i for i in idxs if inflow[i] == 0]

        # Length of the step each cell actually takes, not a blanket diagonal:
        # using the diagonal everywhere inflates every river by up to 41%.
        jj, ii = np.meshgrid(np.arange(h), np.arange(w), indexing="ij")
        seg_len = self.step_len[self.flow_dir, jj, ii].reshape(-1)
        rivers = []
        visited_main = np.zeros(h * w, dtype=bool)

        for head in heads:
            path = [head]
            length = 0.0
            cur = head
            guard = 0
            while guard < 20000:
                guard += 1
                if sink_flat[cur] or not land_flat[cur]:
                    break
                nxt = down[cur]
                length += seg_len[cur]
                path.append(nxt)
                cur = nxt
                if not land_flat[cur]:
                    break
            if len(path) < 6:
                continue
            rivers.append(
                {
                    "path": np.array(path, dtype=np.int64),
                    "length_km": float(length),
                    "mouth": int(path[-1]),
                    "discharge_m3yr": float(self.discharge_m3yr.reshape(-1)[path[-2]]),
                    "drainage_km2": float(drain_flat[path[-2]]),
                }
            )

        # Preserve every headwater path for cartography. The public ``rivers``
        # list below remains one record per drainage basin, which is the useful
        # unit for naming and worldbook measurements.
        self.river_branches = list(rivers)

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
        self.is_major_river = self.land & (drain >= effective_major_threshold)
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
            "renderer": "supersampled smoothed vector branches",
        }
        return rivers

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
        """
        Stream-power incision plus hillslope diffusion.

        E = K * A^m * S^n. Running one round of this after the first flow
        solution is what turns smooth fractal slopes into terrain that looks
        like water has actually been running over it: valleys widen downstream,
        divides sharpen, and floodplains appear where the gradient dies.
        """
        g = self.g
        z = self.elev
        A = np.maximum(self.drainage_km2, 1.0)
        S = np.maximum(self.max_slope, 0.0)

        # The coefficient historically absorbed max_slope's accidental m/km
        # units. Raise it by the inverse conversion so stream incision retains
        # its calibrated magnitude while hillslope and threshold logic now see
        # the correct dimensionless grade.
        K = 2.6e-2 * strength * self.cfg.erosion_strength
        incision = K * (A ** 0.45) * (S ** 1.0)
        incision = np.where(self.land, incision, 0.0)
        # Cap so a single pass cannot punch through a mountain
        incision = np.minimum(incision, 260.0)

        # Hillslope diffusion moves material off steep faces into the valleys.
        diff = (g.smooth(z, passes=1, weight=1.0) - z)
        diff = np.where(self.land, diff * 0.22 * np.clip(S * 40.0, 0.0, 1.0), 0.0)

        z = z - incision + diff
        # Deposition: where discharge is high and slope low, build floodplain.
        depo = np.where(self.land & (S < 0.004) & (A > 20000.0), 12.0, 0.0)
        z = z + depo

        self.elev = np.maximum(z, np.where(self.land, 1.0, z))
        return self.elev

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
