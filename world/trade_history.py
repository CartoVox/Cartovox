"""Trade & empire growth. Deterministic annual simulation, with no world writes."""
from __future__ import annotations

import copy
import hashlib
import json

import numpy as np

from .history_engine import Engine, RunParams, year_rng
from .history_food import regions
from .history_pins import load_pins
from .names import installed_tongues
from .planar_grid import measuring
from .trade_empire import Life
from .trade_exchange import GOODS, exchange, renew, role
from .trade_ground import MODES, geographic, survey

STOCKS = ("soil", "fish", "forest", "metal", "fuel", "valuables")
# Scenario units per resident-year. A full site supports exports as well.
DEMAND = np.array([.02, .01, .01, .005])[:, None]
RESERVES = np.array([10., 180., 150., 200.])[:, None]


def _canonical(data):
    return json.dumps(data, allow_nan=False, sort_keys=True, separators=(",", ":"))


def _rounded(values):
    return np.round(values.astype(float), 6).tolist()


def _digest(*arrays):
    digest = hashlib.sha256()
    for array in arrays:
        digest.update(np.round(np.asarray(array, dtype="<f8"), 6).tobytes())
    return digest.hexdigest()


class TradeEngine(Engine):
    def __init__(self, ground, run_seed, params, pins=()):
        if type(run_seed) is not int or not 0 <= run_seed < 2**32:
            raise ValueError("Invalid trade seed")
        self.run_seed = run_seed
        key = f"trade/1/{ground.seed}/{run_seed}".encode()
        super().__init__(ground, int.from_bytes(hashlib.sha256(key).digest()[:8], "big"),
                         params, sorted(pins, key=lambda row: row["id"]))
        self.links = copy.deepcopy(ground.links)
        self.links.prospect = np.array([bool(ground.towns[a] and ground.towns[b])
                                        for a, b in zip(self.links.a, self.links.b)], bool)
        self.yields = ground.deposits * DEMAND * 4 * ground.capacity
        self.ceiling = np.vstack((ground.food_capacity*20, self.fish*8, self.yields*RESERVES))
        self.stock = self.ceiling.copy()
        self.stores = np.zeros_like(self.yields)
        self.activity = np.zeros(self.P, int)
        self.yearly = []
        self.timeline = []
        self.last_band = self.bands()
        self.roles = {}
        self.created = {}
        self.worst_error = 0.
        self.seats = {r["capital"] for r in self.realms if r["capital"] >= 0}
        self.load = np.zeros(len(self.links.a))
        self.accounts = None
        self.life = Life(self)

    def bands(self):
        # Five levels per stock. Missing resources have their own sentinel.
        return np.where(self.ceiling > 0, np.rint(4*self.stock/np.maximum(self.ceiling, 1e-12)), -1).astype(int)

    def _supply(self, parcels, pop, owners, harvest=1., years=(1., 1., 1.)):
        farm, fish, herd, wild = super()._supply(parcels, pop, owners, harvest, years)
        soil = self.stock[0, parcels]
        fraction = soil / np.maximum(self.ceiling[0, parcels], 1e-12)
        normal = np.minimum(farm*fraction, soil/np.maximum(harvest, 1e-12))
        return normal, np.minimum(fish, self.stock[1, parcels]), herd, wild

    def _balance_food(self, need, production, opening, groups, storage):
        for i, rate in enumerate((.25, .3)):
            self.stock[i], _ = renew(self.stock[i], self.ceiling[i], self.last_sources[i], rate)
        output = np.zeros_like(self.yields)
        for i, rate in enumerate((.12, 0., 0., 0.)):
            self.stock[i+2], output[i] = renew(self.stock[i+2], self.ceiling[i+2],
                                               np.minimum(self.yields[i], DEMAND[i]*need*3), rate)
        incoming = np.vstack((production, output))
        wants = np.vstack((need, DEMAND*need))
        stores = np.vstack((opening, self.stores))
        # Convert spare timber into fuel locally. Count the input and the
        # output separately. Half the timber is lost in conversion.
        self.burn = np.minimum(np.maximum(self.stores[0]-wants[1], 0.),
                               2*np.maximum(2*wants[3]-incoming[3], 0.))
        stores[1] -= self.burn
        incoming[3] += self.burn*.5
        links = self.links
        signal = (stores+incoming-wants)/np.maximum(stores+incoming+wants, 1.)
        self.seats = {r["capital"] for r in self.realms if r["ended"] is None and r["capital"] >= 0}
        links.scout(sorted(self.seats), self.owner, signal,
                    lambda seat: year_rng(self.seed, self.params.variant, self.year, f"scout/{seat}"))
        tech = np.minimum(self._levels(self.owner), (self.year-self.params.start_year)//100)
        tier = np.minimum(tech[links.a], tech[links.b])
        conduct, capacity, paid, maintenance, limit = links.capacity(
            self.owner, stores[3], stores[4], tier, need)
        # Wild ground, forms of rule, ties, raids and great works (ES-2).
        factor, open_ = self.life.link_factor(self.year)
        conduct, capacity = conduct*factor, capacity*open_
        stores[4] = np.maximum(0, stores[4]-maintenance)
        stores[3] = np.maximum(0, stores[3]-paid)
        ledger, self.flow = exchange(stores, incoming, wants, np.vstack((self.life.storage(storage), 2*wants[1:])),
                                     links.a, links.b, conduct, capacity)
        for i, debit in ((1, self.burn), (3, paid), (4, maintenance)):
            ledger["opening"][i] += debit
            ledger["need"][i] += debit
            ledger["consumed"][i] += debit
        self.load = np.abs(self.flow).sum(axis=0)
        closing = ledger["closing"]
        before = links.upgraded.copy()
        self.changed, fee = links.reinforce(self.load, limit, tier, closing[4], closing[3], closing[2])
        self.promoted = np.flatnonzero(links.upgraded & ~before).tolist()
        self.life.after_trade(self.year, self.load, limit, need)
        ledger["closing"][4] = np.maximum(0, ledger["closing"][4]-fee)
        ledger["need"][4] += fee
        ledger["consumed"][4] += fee
        self.stores = ledger["closing"][1:].copy()
        self.accounts = ledger
        supply = ledger["opening"] + ledger["production"] + ledger["net_transfer"]
        used = ledger["consumed"] + ledger["closing"] + ledger["discarded"]
        error = np.max(np.abs(supply-used)/np.maximum(1., used))
        if not np.isfinite(error) or error > 1e-9:
            raise ArithmeticError("Unbalanced annual accounts")
        self.worst_error = float(max(self.worst_error, ledger["max_relative_error"], error))
        # The political model must not offer migration over a failed service.
        edges = np.column_stack((links.a, links.b))[conduct > 0]
        self.food_links = [set() for _ in self.owner]
        for a, b in edges.tolist():
            self.food_links[a].add(b)
            self.food_links[b].add(a)
        food = {k: v[0] if isinstance(v, np.ndarray) else v for k, v in ledger.items()}
        # Recorded corridors may trade across realms. Balance the same
        # connected components that carried freight, including those borders.
        food["groups"] = regions(np.zeros_like(self.owner), edges)
        return food

    def _allow_secession(self, r, seat, group, year):
        if self.protects_from_ending(r, -1, year) or not self.seat_town(seat):
            return False
        if self.activity[seat] < 3 or self.last_food["unmet"][seat] > 1e-6:
            return False
        members = set(group.tolist())
        if any(t["parcel"] in members and self.town_pin(t) for t in self.towns):
            return False
        seen, stack = {seat}, [seat]
        while stack:
            p = stack.pop()
            for q in self.g.neighbours[p]:
                if q in members and q not in seen:
                    seen.add(q)
                    stack.append(q)
                other = int(self.owner[q])
                if other >= 0 and other != r and self.border_pin(r, other, year):
                    return False
        return seen == members

    def _roads(self, year, rng, sums):
        if not len(self.changed):
            return
        links = self.links
        for i in self.changed.tolist():
            self.created[i] = year
        # Replace only simulation additions. Invalidate every derived reach
        # cache even if an opening and closure leave equal edge counts.
        self.roads.clear()
        self.road_edges.clear()
        self._road_cache.clear()
        self._reach_graph = self._road_comp = None
        for row in self.g.recorded_routes:
            self._add_road(row["name"], row["parcels"], None, row["line"], kind=row["kind"],
                           source=row["id"], edge_km=row.get("edge_km"))
        for i in np.flatnonzero((links.mode > 0) & (links.recorded == 0)):
            pair = [int(links.a[i]), int(links.b[i])]
            line = [[float(axis[p]) for axis in self.g.seed_lonlat] for p in pair]
            if links.mode[i] == 4:
                line = self.g.courses[str(i)]["points"]
            self._add_road(" – ".join(self.seat_name(p) for p in pair), pair, self.created[i],
                           line, kind=MODES[links.mode[i]], edge_km=[float(links.km[i])])
        self.dirty(*range(len(self.realms)))

    def _found_town(self, year, parcel, realm):
        # Old roads and wells on a ruin draw settlers a year sooner.
        if not self.g.can_found[parcel] or self.activity[parcel] < (2 if parcel in self.life.ruins else 3):
            return None
        town = super()._found_town(year, parcel, realm)
        town["lon"], town["lat"] = (float(axis[parcel]) for axis in self.g.seed_lonlat)
        self.life.resettled(year, town)
        return town

    def _war_factor(self, a, b):
        return self.life.war_factor(a, b)

    def _learning_contacts(self):
        self.teachers = self.life.teachers(self._contacts())
        return self.teachers

    def _era_end(self, year):
        super()._era_end(year)
        self.life.taught(year, self.teachers)

    def _stability(self, year, sums):
        super()._stability(year, sums)
        self.life.steady()

    def _treasury(self, sums):
        super()._treasury(sums)
        self.life.upkeep(sums)

    def _towns(self, year, rng):
        links = self.links
        busy = (links.mode > 0) & (self.load > 0)
        def count(mask):
            return np.bincount(np.r_[links.a[mask], links.b[mask]], minlength=self.P)
        degree = count(busy)
        sea = count(busy & links.sea)
        multimodal = sum((count(busy & (links.mode == mode)) > 0) for mode in range(1, 5))
        crossing = count(busy & (self.owner[links.a] != self.owner[links.b]))
        self.activity = np.where(degree, self.activity+1, 0)
        transfers = self.accounts["net_transfer"]
        exports = ((transfers[1:] < -1e-6) & (self.yields > 0)).any(axis=0)
        diverse = (np.abs(transfers) > 1e-6).sum(axis=0) >= 3

        # A parcel may contain hundreds of named sites. Its aggregate
        # throughput is evidence for one centre, never hundreds of capitals.
        centres = {}
        for r, realm in enumerate(self.realms):
            p = realm["capital"]
            if not self.alive(r) or p < 0:
                continue
            if r < len(self.g.realms):
                wanted = self.g.realms[r]["capital"].casefold()
                centres[p] = next((self.towns[i] for i in self.g.towns[p]
                                   if self.towns[i]["name"].casefold() == wanted and self.towns[i]["alive"]), None)
            else:
                centres[p] = self.seat_town(p)

        def kind(p, port=False):
            peers = self.g.neighbours[p]
            return role(capital=bool(centres.get(p)), port=port and sea[p],
                        transfer=multimodal[p] >= 2,
                        checkpoint=crossing[p] > 0,
                        frontier=degree[p] and any(self.owner[q] != self.owner[p] for q in peers),
                        extraction=exports[p] and self.accounts["production"][1:, p].sum() > 0,
                        processing=self.burn[p] > 0 and transfers[3, p] < 0,
                        market=degree[p] >= 3 and diverse[p], stage=degree[p] >= 2)

        self.life.decline(year, degree)
        occupied = {t["parcel"] for t in self.towns if t["alive"]}
        ruins = np.isin(np.arange(self.P), sorted(self.life.ruins))
        viable = ((self.activity >= np.where(ruins, 2, 3)) & (self.owner >= 0) & (self.pop >= 100)
                  & self.g.can_found & (self.last_food["unmet"] < 1e-6))
        for p in np.flatnonzero(viable).tolist():
            if p in occupied or any(q in occupied for q in self.g.neighbours[p]) or not kind(p):
                continue
            self._found_town(year, p, self.realms[self.owner[p]])
            occupied.add(p)
        self.role_changes = []
        leaders = {p: self.seat_town(p) for p in occupied if p >= 0}
        for t in self.towns:
            p = t["parcel"]
            value = None
            if t["alive"] and t is (centres.get(p) or leaders.get(p)):
                value = kind(p, t["port"])
            elif t["alive"] and t["port"] and sea[p]:
                value = "port"
            if t["id"] not in self.roles or value != self.roles[t["id"]]:
                self.role_changes.append([t["id"], value])
                self.roles[t["id"]] = value

    def tick(self, year):
        super().tick(year)
        self.life.year_end(year)
        bands = self.bands()
        stocks = [[i, p, int(bands[i, p])] for i, p in np.argwhere(bands != self.last_band).tolist()]
        self.last_band = bands
        changes = [[i, int(self.links.mode[i])] for i in self.changed.tolist()]
        delta = dict(year=year, stocks=stocks, links=changes, upgrades=self.promoted, roles=self.role_changes,
                     **self.life.delta)
        if stocks or changes or self.promoted or self.role_changes or self.life.delta:
            self.timeline.append(delta)
        state = _digest(self.owner, self.pop, self.stock, self.stores, self.food_store,
                        self.links.strength, self.links.trail, self.links.mode,
                        self.links.funded, self.links.idle, self.flow, self.activity, *self.life.digest())
        political = [(r["id"], r["capital"], r["technology"], round(r["stability"], 6),
                      round(r["treasury"], 6)) for r in self.realms]
        self.yearly.append(hashlib.sha256((state+_canonical([delta, political])).encode()).hexdigest())

    def result(self):
        from .history_parcels import encode_labels
        from .history_engine import ENGINE_VERSION
        g, links = self.g, self.links
        towns = [{**{k: t[k] for k in ("id", "name", "parcel", "founded", "ended", "port")},
                  "at": geographic(g.frame, t["lon"], t["lat"]), "role": self.roles[t["id"]]}
                 for t in self.towns]
        # A realm's notes keep the year marks they were written with
        # (world/history_years.py); the saved run holds plain sentences.
        from .history_years import split
        realms = [{**r, "notes": [[row[0], row[1], split(row[2])[0], *row[3:]] for row in r.get("notes") or ()]}
                  for r in self.realms]
        return dict(schema_version=1, engine_version=ENGINE_VERSION, world_seed=g.seed,
                    labels=encode_labels(g.labels), events=self.events, realms=realms,
                    history_towns=self.towns, roads=self.roads, run_seed=self.run_seed,
                    params=self.params.as_dict(), fingerprint=g.fingerprint, native_shape=list(g.native_shape),
                    grid=list(g.shape), points=[geographic(g.frame, *pair) for pair in zip(*g.seed_lonlat)],
                    goods=list(GOODS), resources=list(STOCKS), modes=list(MODES),
                    edges=np.column_stack((links.a, links.b, links.recorded)).tolist(),
                    promotions={k: v for k, v in g.promotions.items() if links.upgraded[v["edges"]].all()},
                    courses=g.courses, upgrades=np.flatnonzero(links.upgraded).tolist(),
                    yearly_digests=self.yearly, changes=self.timeline, transfers=self.changes,
                    initial_owner=self.start_owner.tolist(),
                    max_relative_error=self.worst_error, empire=self.life.result(),
                    final=dict(towns=towns, modes=links.mode.tolist(), owner=self.owner.tolist(),
                               realms=[{k: r[k] for k in ("id", "name", "capital", "parent")} for r in self.realms],
                               stocks=_rounded(self.stock), ceilings=_rounded(self.ceiling),
                               stores=_rounded(np.vstack((self.food_store, self.stores))),
                               population=_rounded(self.pop), freight=_rounded(self.flow),
                               strength=_rounded(links.strength)))


def simulate(folder, params, run_seed, *, region=None, scope=None, resume_digests=(), progress=None, stop=None, checkpoints=(), save=None):
    """A restart verifies its world, settings and year before continuing."""
    from .trade_checkpoints import capture, restore
    params = RunParams.read(params)
    if len(resume_digests) > params.span:
        raise ValueError("Too many trade years")
    g = survey(folder, region, stop, scope)
    pins = load_pins(str(folder))["pins"]
    with measuring(g.sheet), installed_tongues(g.specs):
        engine = TradeEngine(g, run_seed, params, pins)
        points = list(checkpoints)
        if points:
            restore(engine, points[-1])
        def report(done, span):
            if done % 25 == 0 and done < span:
                points.append(capture(engine))
                if save:
                    save(points)
            if done <= len(resume_digests) and engine.yearly[-1] != resume_digests[done-1]:
                raise ValueError("The trade run no longer matches the saved world")
            if progress:
                progress(done, span)
        engine.run(report, stop)
        result = engine.result()
        result["checkpoints"] = points
        result["geometry"] = g.geometry
        if g.frame:
            from .trade_regions import local_sites
            result["local"] = local_sites(g, result)
        result["region"] = list(region) if region else None
        return result
