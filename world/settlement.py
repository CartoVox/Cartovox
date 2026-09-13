"""
Roads and realms.

Two things a fantasy map has that a physical atlas does not: lines showing where
people actually travel, and boundaries showing who claims what. Both are derived
from the terrain rather than drawn on top of it.

Roads take the cheapest ground, not the straight line: a route pays for slope,
for altitude, for swamp and for crossing a river, so it hugs valleys, runs along
the flat, and finds the pass instead of climbing the peak. Realms grow outward
from each hearth by the same travel cost, so a range or a strait becomes a
frontier without anyone having to say so.
"""

import heapq

import numpy as np

from .sphere import smoothstep
from .biomes import BIOME_INDEX


class Settlements:
    def __init__(self, grid, cfg, elev, land, hydro, biome_id, civ,
                 fantasy=None, surface=None, drawn_realms=None):
        self.g = grid
        self.cfg = cfg
        self.elev = elev
        self.land = land
        self.hyd = hydro
        self.biome = biome_id
        self.civ = civ
        self.fant = fantasy
        self.surface = surface
        # Borders the author drew on the canvas, if any. They bias the realm
        # flood; they do not draw the frontier. See `build_realms`.
        self.drawn_realms = list(drawn_realms or [])

    @staticmethod
    def _place_roles(civilization):
        """Stable editor roles for route-capable generated places."""
        return ([f"C{i + 1}" for i in range(len(civilization.cradles))]
                + [f"s{i + 1}" for i in range(len(civilization.secondary))])

    @staticmethod
    def _route_key(kind, first, second):
        return str(kind), tuple(sorted((str(first), str(second))))

    def _route_change(self, kind, first, second):
        return (getattr(self, "route_feature_changes", {}) or {}).get(
            self._route_key(kind, first, second))

    def _edited_route_cost(self, base, change, k, start, goal):
        """Add a local avoid zone while retaining the least-cost route solve."""
        if not change or change.get("action") != "reroute":
            return base
        row, col = change.get("anchor", (-1, -1))
        if not (0 <= row < self.g.h and 0 <= col < self.g.w):
            return base
        result = np.asarray(base, dtype=float).copy()
        radius_km = max(25.0, float(change.get("avoid_radius_km", 180.0)))
        coarse_km = max(float(self.g.dlat_km) * k, 1.0)
        radius = max(1, int(np.ceil(radius_km / coarse_km)))
        cy = min(result.shape[0] - 1, row // k)
        cx = min(result.shape[1] - 1, col // k)
        yy = np.arange(result.shape[0])[:, None]
        xx = np.arange(result.shape[1])[None, :]
        dx = np.minimum(np.abs(xx - cx), result.shape[1] - np.abs(xx - cx))
        cos_lat = max(0.15, np.cos(np.deg2rad(
            90.0 - (row + 0.5) * 180.0 / self.g.h)))
        avoid = ((yy - cy) ** 2 + (dx * cos_lat) ** 2) <= radius ** 2
        result[avoid] += 5000.0
        # Never wall off the endpoints themselves.
        result[start] = base[start]
        result[goal] = base[goal]
        return result

    def _record_route_edit(self, change):
        operation_id = change.get("id") if change else None
        if operation_id:
            counts = getattr(self, "route_edit_counts", None)
            if counts is not None:
                counts[operation_id] = counts.get(operation_id, 0) + 1

    # ------------------------------------------------------------------

    def _cost_field(self):
        """Cost per cell of moving through it. High is impassable-ish."""
        cfg = self.cfg
        slope = self.hyd.max_slope
        elev = self.elev
        L = self.land

        cost = np.ones(elev.shape, np.float64)
        cost += 22.0 * np.clip(slope, 0, 0.25) / 0.25          # climbing hurts
        cost += 6.0 * smoothstep(700.0, 3200.0, elev)          # altitude hurts
        # And above the wall height a road simply does not go: it detours to a
        # pass, however far round, which is what real routes do and what makes
        # the pass worth fortifying.
        cost += 90.0 * smoothstep(cfg.road_wall_elev_m - 700.0,
                                  cfg.road_wall_elev_m, elev)
        # Soft ground and permanent ice, by trait: a road is slowed by what
        # the ground is like, not by what this planet calls it.
        from .biome_traits import get_vocabulary
        _terrain = get_vocabulary(getattr(self.cfg, "biome_vocabulary",
                                          "terran"))
        cost += 5.0 * _terrain.weight(self.biome, "waterlogged")  # marsh hurts
        cost += 4.0 * _terrain.weight(self.biome, "impassable_cold")
        cost += 3.0 * self.hyd.is_river                         # fords and bridges
        if self.surface is not None:
            # Rocky shield ground and waterlogged organic soils do not make
            # travel impossible, but they measurably redirect roads toward
            # deeper, better-drained corridors.
            cost += 3.4 * np.asarray(self.surface.rockiness, dtype=float)
            cost += 2.6 * (1.0 - np.asarray(self.surface.drainage, dtype=float))
        # A blight (and the ash that rides with a volcanic theme) is ground
        # people stop travelling through. Roads bend around it; the realm
        # frontier hardens on its edge and the interior goes unclaimed.
        if self.fant is not None and getattr(self.fant, "id_map", None) is not None:
            from .fantasy import FANTASY_INDEX
            fid = self.fant.id_map
            cost += 22.0 * (fid == FANTASY_INDEX["blightland"])
            cost += 10.0 * (fid == FANTASY_INDEX["ashland"])
            cost += 14.0 * (fid == FANTASY_INDEX["firelands"])
        cost = np.where(L, cost, 260.0)                         # sea is not a road
        return cost

    def _coarse(self, a, k, how="mean"):
        h, w = a.shape
        hh, ww = h // k, w // k
        b = a[: hh * k, : ww * k].reshape(hh, k, ww, k)
        return b.mean(axis=(1, 3)) if how == "mean" else b.max(axis=(1, 3))

    def build_routes(self):
        """
        Least-cost paths between nearby settlements, solved on a coarsened grid.

        Dijkstra over a million cells for every pair of towns is needlessly
        expensive; the route only has to be right at the scale a road is drawn,
        and coarsening by 4 cuts the search space by 16 with no visible loss.
        """
        cfg, g = self.cfg, self.g
        if not cfg.build_roads:
            self.roads = []
            self.road_class = []
            self.road_ends = []
            return self.roads

        k = max(1, int(cfg.road_coarsen))
        cost = self._cost_field()
        cc = self._coarse(cost, k)
        ch, cw = cc.shape
        land_c = self._coarse(self.land.astype(float), k) > 0.4

        nodes = self.civ.cradles + self.civ.secondary
        roles = self._place_roles(self.civ)
        pts = []
        for n in nodes:
            r, c = n["row"] // k, n["col"] // k
            pts.append((min(r, ch - 1), min(c, cw - 1)))

        xyz = g.xyz
        self.roads = []
        self.road_class = []
        self.road_ends = []
        seen_pairs = set()

        for a in range(len(pts)):
            # Connect each settlement to its few nearest neighbours only, or the
            # map turns into a spider web rather than a road network.
            d = []
            for b in range(len(pts)):
                if a == b:
                    continue
                pa = xyz[nodes[a]["row"], nodes[a]["col"]]
                pb = xyz[nodes[b]["row"], nodes[b]["col"]]
                dist = np.arccos(np.clip(np.dot(pa, pb), -1, 1)) * g.radius_km
                d.append((dist, b))
            d.sort()
            for dist, b in d[:3]:
                if dist > cfg.road_max_link_km:
                    continue
                key = (min(a, b), max(a, b))
                if key in seen_pairs:
                    continue
                seen_pairs.add(key)
                change = self._route_change("road", roles[a], roles[b])
                if change and change.get("action") == "remove":
                    self._record_route_edit(change)
                    continue
                edited_cost = self._edited_route_cost(
                    cc, change, k, pts[a], pts[b])
                path = self._dijkstra(edited_cost, land_c, pts[a], pts[b])
                if path:
                    self.roads.append(np.array(path) * k + k // 2)
                    self.road_ends.append([roles[a], roles[b]])
                    self._record_route_edit(change)
                    # A road's rank is the rank of what it joins. Drawing every
                    # route at one weight is why the network read as a spider
                    # web instead of as a trunk with spurs hanging off it.
                    n_cradles = len(self.civ.cradles)
                    prime = (a < n_cradles) + (b < n_cradles)
                    self.road_class.append("trunk" if prime == 2
                                           else "spur" if prime == 1 else "track")
        return self.roads

    def _dijkstra(self, cost, land_c, start, goal, max_expand=900000):
        h, w = cost.shape
        sy, sx = start
        gy, gx = goal
        if not land_c[sy, sx] or not land_c[gy, gx]:
            return None

        INF = np.inf
        dist = np.full((h, w), INF)
        prev = np.full((h, w, 2), -1, np.int32)
        dist[sy, sx] = 0.0
        pq = [(0.0, sy, sx)]
        steps = ((-1, 0, 1.0), (1, 0, 1.0), (0, -1, 1.0), (0, 1, 1.0),
                 (-1, -1, 1.414), (-1, 1, 1.414), (1, -1, 1.414), (1, 1, 1.414))
        expanded = 0

        while pq:
            dcur, y, x = heapq.heappop(pq)
            if dcur > dist[y, x]:
                continue
            if (y, x) == (gy, gx):
                break
            expanded += 1
            if expanded > max_expand:
                return None
            for dy, dx, mul in steps:
                ny = y + dy
                nx = (x + dx) % w                     # longitude wraps
                if ny < 0 or ny >= h:
                    continue
                nd = dcur + cost[ny, nx] * mul
                if nd < dist[ny, nx]:
                    dist[ny, nx] = nd
                    prev[ny, nx] = (y, x)
                    heapq.heappush(pq, (nd, ny, nx))

        if not np.isfinite(dist[gy, gx]):
            return None
        path = [(gy, gx)]
        while path[-1] != (sy, sx):
            py, px = prev[path[-1][0], path[-1][1]]
            if py < 0:
                return None
            path.append((int(py), int(px)))
        path.reverse()
        return path

    # ------------------------------------------------------------------

    def _drawn_claims(self, coarsen, shape):
        """The drawn borders on the realm flood's own coarse grid.

        Nearest-neighbour, never averaged: a claim is a realm index, and the
        mean of two realm indices is a third realm that does not exist.
        """
        if not self.drawn_realms or not getattr(self, "realm_seats", None):
            return None
        from .drawn_rivers import realm_claims
        claims = realm_claims(self.drawn_realms, self.realm_seats,
                              self.land.shape)
        if claims is None:
            return None
        height, width = shape
        rows = np.minimum(np.arange(height) * coarsen, claims.shape[0] - 1)
        columns = np.minimum(np.arange(width) * coarsen, claims.shape[1] - 1)
        return claims[np.ix_(rows, columns)]

    def build_realms(self):
        """
        Grow a realm outward from each hearth by travel cost.

        Using travel cost rather than straight-line distance is what makes the
        frontiers fall on the ranges and the straits, which is where real
        borders end up.
        """
        cfg, g = self.cfg, self.g
        if not cfg.build_realms or not self.civ.cradles:
            self.realm = np.full(self.land.shape, -1, np.int16)
            return self.realm

        k = max(1, int(cfg.road_coarsen))
        cc = self._coarse(self._cost_field(), k)
        h, w = cc.shape
        owner = np.full((h, w), -1, np.int16)
        dist = np.full((h, w), np.inf)

        # Seed from the cradles *and* the strongest secondary centres. Seven
        # travel-cost blobs covering the planet is a Risk board; a medieval map
        # has a dozen-plus polities and a great deal of land nobody rules.
        seeds = [(c, True) for c in self.civ.cradles]
        # A centre that is its continent's only city sorts first: it has to
        # clear the cut, or that continent stays unruled however good the
        # farmland is elsewhere.
        extra = sorted(self.civ.secondary,
                       key=lambda c: (not c.get("landmass_seat", False),
                                      -c["suitability"]))
        n_minor = max(0, cfg.n_minor_realms)
        n_seats = sum(1 for c in extra if c.get("landmass_seat", False))
        seeds += [(c, False) for c in extra[:max(n_minor, n_seats)]]
        self.realm_seats = [c for c, _ in seeds]

        # A border drawn on the canvas, where the author has one. It does not
        # draw the frontier: the flood still runs on travel cost from the same
        # hearths, and a realm that cannot reach ground it was drawn still does
        # not hold it. What the border changes is price. Ground inside your own
        # drawn border is cheap to hold and ground inside somebody else's is
        # dear, which is what a border *is* — not a line on the map but the
        # reason the next valley is somebody else's problem.
        #
        # Without this the drawn border reached the solver only as the homeland
        # point its capital sat on, so a realm drawn across a continent was
        # seeded in the right place and then took whatever share of it the
        # greedy flood happened to leave. On the measured world this was built
        # against, the realm held 10.3% of its own drawn ground and a stranger
        # held the rest of it.
        hold = float(np.clip(getattr(cfg, "drawn_realm_hold", 1.0), 0.0, 1.0))
        claims = self._drawn_claims(k, (h, w)) if hold > 0.0 else None
        mine_cost = 1.0 - 0.55 * hold
        theirs_cost = 1.0 + 2.4 * hold

        # A hearth inside somebody's drawn border is one of that realm's
        # cities, not the capital of a rival.
        #
        # Pricing alone cannot say this. A hearth that *starts* inside the
        # border starts at cost zero, so it founds a country in the middle of
        # the one the author drew and carves it up from within: five of them
        # took two fifths of one measured realm's ground. The obvious remedy
        # is the wrong one. Stopping the settlement model founding hearths
        # there would hand the author a continent-sized realm with nothing in
        # it, which is worse than the fault it fixes -- and it would answer a
        # request nobody made, because drawing a border says whose ground this
        # is, not that the ground is empty.
        #
        # So every hearth is founded exactly where it always was, keeps its
        # city, its roads, its port and its name, and simply does not raise a
        # flag of its own. It holds its seat for the indices downstream, which
        # key realms and their languages by position, and the ground beneath
        # it goes to whichever realm's flood reaches it -- normally the one
        # whose border it stands in, which is the point, and sometimes nobody,
        # which is a city outside anyone's writ and a thing this world already
        # has plenty of.
        absorbed = []
        pq = []
        for i, (c, is_cradle) in enumerate(seeds):
            y, x = min(c["row"] // k, h - 1), min(c["col"] // k, w - 1)
            if claims is not None:
                claimed = int(claims[y, x])
                if claimed >= 0 and claimed != i:
                    absorbed.append({"seat": i, "into": claimed,
                                     "row": int(c["row"]), "col": int(c["col"]),
                                     "cradle": bool(is_cradle)})
                    continue
            # A minor seat starts with a handicap, so it ends up with a smaller
            # territory than a cradle rather than an equal share.
            start = 0.0 if is_cradle else cfg.realm_max_cost * 0.22
            dist[y, x] = start
            owner[y, x] = i
            heapq.heappush(pq, (start, y, x, i))
        self.absorbed_seats = absorbed

        steps = ((-1, 0, 1.0), (1, 0, 1.0), (0, -1, 1.0), (0, 1, 1.0),
                 (-1, -1, 1.414), (-1, 1, 1.414), (1, -1, 1.414), (1, 1, 1.414))
        while pq:
            dcur, y, x, who = heapq.heappop(pq)
            if dcur > dist[y, x]:
                continue
            for dy, dx, mul in steps:
                ny = y + dy
                nx = (x + dx) % w
                if ny < 0 or ny >= h:
                    continue
                price = mul
                if claims is not None:
                    claimed = int(claims[ny, nx])
                    if claimed == who:
                        price = mul * mine_cost
                    elif claimed >= 0:
                        price = mul * theirs_cost
                nd = dcur + cc[ny, nx] * price
                if nd < dist[ny, nx] and nd < cfg.realm_max_cost:
                    dist[ny, nx] = nd
                    owner[ny, nx] = who
                    heapq.heappush(pq, (nd, ny, nx, who))

        # Wilderness.
        #
        # A fixed cost ceiling cannot produce it: the same number that leaves a
        # third of one world unclaimed swallows the next one whole, because the
        # cost field's scale depends on the relief. With the shipped ceiling
        # every world came out 99% claimed -- a Risk board, with a frontier
        # everywhere and a wilderness nowhere.
        #
        # So the reach is solved instead of declared: take the travel-cost
        # distance the flood produced and cut it at whatever level leaves the
        # requested share of the land outside anyone's writ. That share is the
        # thing a worldbuilder actually has an opinion about.
        land_c = self._coarse(self.land.astype(float), k) > 0.4
        share = float(np.clip(cfg.wilderness_share, 0.0, 0.9))
        reach = dist[land_c & np.isfinite(dist)]
        if share > 0 and reach.size:
            cut = float(np.percentile(reach, 100.0 * (1.0 - share)))
            owner = np.where(dist > cut, np.int16(-1), owner)

        full = np.repeat(np.repeat(owner, k, axis=0), k, axis=1)
        H, W = self.land.shape
        out = np.full((H, W), -1, np.int16)
        out[: full.shape[0], : full.shape[1]] = full[:H, :W]
        self.realm = np.where(self.land, out, -1).astype(np.int16)
        return self.realm

    # ------------------------------------------------------------------

    def build_sea_lanes(self):
        """
        Shipping between ports.

        The land cost field makes the sea impassable, which is wrong for a world
        whose settlement model already rewards harbours: several hearths here
        are maritime, and without lanes an island realm cannot exist. Water is
        cheap, the open ocean slightly less cheap than the coast, and land is a
        wall -- the mirror of the road problem.
        """
        cfg, g = self.cfg, self.g
        self.sea_lanes = []
        self.sea_lane_ends = []
        self.sea_lane_roles = []
        if not cfg.build_sea_lanes:
            return self.sea_lanes

        k = max(1, int(cfg.road_coarsen))
        elev_c = self._coarse(self.elev, k)
        land_c = self._coarse(self.land.astype(float), k) > 0.4
        # Hug the coast: shallow water is cheaper than the deep ocean.
        cost = np.where(land_c, 400.0, 1.0 + 2.2 * np.clip(-elev_c / 4000.0, 0, 1))
        h, w = cost.shape

        ports = []
        nodes = self.civ.cradles + self.civ.secondary
        roles = self._place_roles(self.civ)
        for role, c in zip(roles, nodes):
            if c["coast_distance_km"] > cfg.port_max_coast_km:
                continue
            y, x = min(c["row"] // k, h - 1), min(c["col"] // k, w - 1)
            # step the node onto water so the search can leave the quay
            best = None
            for dy in range(-3, 4):
                for dx in range(-3, 4):
                    ny, nx = y + dy, (x + dx) % w
                    if 0 <= ny < h and not land_c[ny, nx]:
                        dd = dy * dy + dx * dx
                        if best is None or dd < best[0]:
                            best = (dd, ny, nx)
            if best:
                ports.append((best[1], best[2], c, role))
        self.ports = [p[2] for p in ports]

        xyz = g.xyz
        seen = set()
        for a in range(len(ports)):
            d = []
            for b in range(len(ports)):
                if a == b:
                    continue
                pa = xyz[ports[a][2]["row"], ports[a][2]["col"]]
                pb = xyz[ports[b][2]["row"], ports[b][2]["col"]]
                d.append((float(np.arccos(np.clip(np.dot(pa, pb), -1, 1)) * g.radius_km), b))
            d.sort()
            for dist, b in d[:2]:
                if dist > cfg.sea_lane_max_km:
                    continue
                key = (min(a, b), max(a, b))
                if key in seen:
                    continue
                seen.add(key)
                change = self._route_change(
                    "sea_lane", ports[a][3], ports[b][3])
                if change and change.get("action") == "remove":
                    self._record_route_edit(change)
                    continue
                start = (ports[a][0], ports[a][1])
                goal = (ports[b][0], ports[b][1])
                edited_cost = self._edited_route_cost(
                    cost, change, k, start, goal)
                path = self._dijkstra(edited_cost, ~land_c, start, goal)
                if path:
                    self.sea_lanes.append(np.array(path) * k + k // 2)
                    self.sea_lane_roles.append([ports[a][3], ports[b][3]])
                    self._record_route_edit(change)
                    # Remember which two harbours a lane joins, so the plate can
                    # name it. A trade route with no name is a dotted line; with
                    # one it is a thing a character can be sailing on.
                    self.sea_lane_ends.append((ports[a][2], ports[b][2], dist))
        return self.sea_lanes

    def find_passes(self):
        """
        The places worth fortifying: where a road has to climb.

        A fortress is not a decoration scattered on high ground -- it is built
        where traffic has no choice but to come to you. The roads are already
        solved as least-cost paths, so the summit of a road that crosses real
        relief *is* a pass, and the map can mark it because the simulation
        found it rather than because a mountain looked good there.

        Also marks where a road runs out at a frontier crossing between two
        realms, which is the other place a keep gets built.
        """
        cfg = self.cfg
        self.forts = []
        taken = []
        for road in getattr(self, "roads", []):
            if len(road) < 6:
                continue
            ys = np.clip(road[:, 0], 0, self.land.shape[0] - 1)
            xs = np.mod(road[:, 1], self.land.shape[1])
            prof = self.elev[ys, xs]
            k = int(np.argmax(prof))
            # Ignore the ends: a road's highest point being its own start is a
            # hill town, not a pass.
            if k < 2 or k > len(prof) - 3:
                continue
            summit = float(prof[k])
            approach = float(min(prof[0], prof[-1]))
            if summit < cfg.pass_min_elev_m or summit - approach < cfg.pass_min_climb_m:
                continue
            y, x = int(ys[k]), int(xs[k])
            p = self.g.xyz[y, x]
            if any(np.arccos(np.clip(float(np.dot(p, q)), -1, 1)) * self.g.radius_km
                   < cfg.pass_min_separation_km for q in taken):
                continue
            taken.append(p)
            realm = int(self.realm[y, x]) if getattr(self, "realm", None) is not None else -1
            self.forts.append({"row": y, "col": x, "elev_m": summit,
                               "climb_m": summit - approach, "realm": realm})
        return self.forts

    def run(self):
        self.build_routes()
        self.build_realms()
        self.build_sea_lanes()
        self.find_passes()
        return self
