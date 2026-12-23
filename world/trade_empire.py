"""Empire life on a trade run (ES-2): wild ground and raids, trade ties,
forms of rule, great works and ruins.

Only :class:`world.trade_history.TradeEngine` builds a :class:`Life`; an
ordinary Living History run never does. Every draw has its own stream from
``year_rng``; dict state is visited in sorted order and every stored value is
rounded, so a run, a resumed run and a run with its inputs listed in another
order tell the same years.
"""
from __future__ import annotations

import math

import numpy as np

from . import history_events as ev
from .history_engine import year_rng

FORMS = ("chiefdom", "crown", "merchant_republic", "federation", "theocracy")
FORM_TEXT = ("a chiefdom", "a crown", "a merchant republic", "a federation", "a theocracy")
#: What each form does to its freight, upkeep, overstretch and appetite for war.
TRADE = np.array([.85, .95, 1.25, 1.12, .85])
UPKEEP = (.85, 1., .95, 1.1, .95)
STRETCH = (1.25, 1.15, .95, .65, .9)
WAR = (1., 1.15, .7, .6, 1.)
#: Stances in rising warmth. War is an embargo; bitter neighbours trade little.
STANCES = ("war", "bitter", "hostile", "wary", "cordial", "allied")
CROSS = (0., .3, .7, 1., 1., 1.15)
WORKS = ("harbour", "market", "granary", "sanctuary", "foundry")
WORK_TEXT = {"harbour": "great harbour", "market": "great market hall", "granary": "great granary",
             "sanctuary": "great sanctuary", "foundry": "great foundry"}
WORK_YEARS = 6
WORK_COST = .3
WORK_GAP = 35
RAID_YEARS = 3
RAID_WILD = .26
RAID_HAZARD = .06
QUIET_YEARS = 15
FORM_YEARS = 24
AUTHORED_YEARS = 40
#: Mean freight per parcel (load over a link's reference capacity) of a busy network.
BUSY = .3
MODE_TEXT = ("", "road", "sea lane", "railway", "river service")


def wild_ceiling(g):
    """How wild each parcel's ground would be untended: high mountains, deep
    forest and desert, from its own elevation, canopy and rainfall."""
    alpine = .6 * np.clip((np.asarray(g.elevation, float) - 1500.) / 1500., 0., 1.)
    canopy = g.deposits[0] if len(g.deposits) else np.zeros(g.count)
    forest = .55 * np.clip((canopy - .55) / .45, 0., 1.)
    desert = .6 * np.clip((250. - np.asarray(g.precip, float)) / 200., 0., 1.)
    return np.round(np.clip(alpine + forest + desert, 0., 1.), 6)


def bands(values):
    return np.rint(4 * np.asarray(values)).astype(int)


def _key(a, b):
    return (a, b) if a < b else (b, a)


class Life:
    def __init__(self, engine):
        self.e = e = engine
        g, links = e.g, e.links
        self.ceiling = wild_ceiling(g)
        touched = np.zeros(e.P, bool)
        recorded = links.recorded > 0
        touched[links.a[recorded]] = touched[links.b[recorded]] = True
        self.wild = np.round(self.ceiling * np.where(touched, .5, 1.), 6)
        self.start_wild = bands(self.wild)
        self.last_wild = self.start_wild.copy()
        self.raided = np.full(len(links.a), -10**6, np.int64)
        self.factor = np.ones(len(links.a))
        self.open = np.ones(len(links.a), bool)
        self.sea_load = np.zeros(e.P)
        self.quiet = {}
        self.ruins = {}
        self.ruin_log = []
        self.works = []
        self.series = []
        self.form, self.since, self.design, self.commerce, self.initial = [], [], [], [], []
        self.governments = dict(getattr(g, "governments", None) or {})
        for realm in e.realms:
            self._add(realm)
        index = {r["id"]: i for i, r in enumerate(e.realms)}
        self.anchor, self.score = {}, {}
        for i, realm in enumerate(e.realms):
            for ids, value in ((realm["rivals"], -40.), (realm["allies"], 40.)):
                for rid in ids:
                    j = index.get(rid)
                    if j is not None and j != i:
                        self.anchor[_key(i, j)] = self.score[_key(i, j)] = value
        self.known = sorted({_key(*pair) for pair in e._contacts()})
        self.traded = []
        self.hostile = {}
        self.stance = {k: self.stance_of(k, e.params.start_year - 1) for k in sorted(self.score)}
        self.start_ties = [[a, b, STANCES.index(s)] for (a, b), s in sorted(self.stance.items())]
        self.flows = {}
        self.delta = {}
        self._form_changes = []

    # -- realms ---------------------------------------------------------

    def _add(self, realm):
        e = self.e
        design = self.governments.get(realm["id"])
        form = None
        if design:
            authority = design.get("authority")
            trade = "merchant_guilds" in design.get("pillars", []) or "trade" in design.get("values", [])
            form = {"hereditary": 1, "autocrat": 1, "priesthood": 4, "council": 3, "decentralized": 3,
                    "collective": 3, "elected": 2 if trade else 3}.get(authority)
        if form is None and realm.get("parent"):
            parent = next((i for i, r in enumerate(e.realms) if r["id"] == realm["parent"]), None)
            form = self.form[parent] if parent is not None and parent < len(self.form) else None
        if form is None:
            towns = sum(1 for t in e.towns if t["alive"] and t["parcel"] >= 0
                        and e.owner[t["parcel"]] == realm["index"])
            form = 1 if towns >= 3 else 0
        self.form.append(int(form))
        self.initial.append(int(form))
        self.since.append(int(e.params.start_year if realm.get("founded") is None else realm["founded"]))
        self.design.append(design or {})
        self.commerce.append(0.)

    def _grow(self):
        while len(self.form) < len(self.e.realms):
            self._add(self.e.realms[len(self.form)])

    def faithful(self, r):
        d = self.design[r]
        return "faith" in d.get("values", []) or bool({"clergy", "monastic_orders"} & set(d.get("pillars", [])))

    # -- ties -----------------------------------------------------------

    def stance_of(self, key, year):
        if self.hostile.get(key, -10**6) >= year:
            return "war"
        score = self.score.get(key, 0.)
        return ("bitter" if score < -55 else "hostile" if score < -25 else "wary" if score < 15
                else "cordial" if score < 50 else "allied")

    def war_factor(self, a, b):
        """Trade since the run began warms a pair; war sours it. Lore allies and
        rivals are already Living History's own, so only the change counts."""
        self._grow()
        key = _key(a, b)
        drift = self.score.get(key, 0.) - self.anchor.get(key, 0.)
        return float(np.clip(math.exp(-drift / 50.), .4, 2.)) * WAR[self.form[a]]

    def teachers(self, contacts):
        """Trade partners in good standing teach as neighbours do, even overseas."""
        out = dict(contacts)
        for a, b in self.traded:
            if self.e.alive(a) and self.e.alive(b) and self.stance_of((a, b), self.e.year) in ("wary", "cordial", "allied"):
                for pair in ((a, b), (b, a)):
                    out.setdefault(pair, {"land": [], "sea": [], "mine": [], "trade": True})
        return out

    def taught(self, year, contacts):
        """An overseas teacher is a trade partner, not a neighbour: say so."""
        for event in reversed(self.e.events):
            if event["year"] != year:
                break
            if event["kind"] != "advance" or not event.get("learned_from"):
                continue
            ids = {r["id"]: i for i, r in enumerate(self.e.realms)}
            pair = (ids.get(event["realms"][0]), ids.get(event["learned_from"]))
            if contacts.get(pair, {}).get("trade"):
                teacher = self.e.realms[pair[1]]["name"]
                event["causes"] = [ev.cause("Trade partners", f"{teacher}, a trade partner, already knew more.",
                                            "trade ties") if row["label"] == "Neighbours" else row
                                   for row in event["causes"]]

    # -- the year's freight ---------------------------------------------

    def link_factor(self, year):
        e, L = self.e, self.e.links
        self._grow()
        wild = np.maximum(self.wild[L.a], self.wild[L.b])
        factor = 1. / (1. + 1.5 * wild)
        oa, ob = e.owner[L.a], e.owner[L.b]
        rate = np.append(TRADE[np.asarray(self.form, int)], 1.)
        factor *= (rate[oa] + rate[ob]) / 2
        cross = np.flatnonzero((oa >= 0) & (ob >= 0) & (oa != ob))
        for i in cross.tolist():
            factor[i] *= CROSS[STANCES.index(self.stance_of(_key(int(oa[i]), int(ob[i])), year))]
        for work in self.works:
            if work["completed"] is None or work["ended"] is not None:
                continue
            touching = (L.a == work["parcel"]) | (L.b == work["parcel"])
            if work["kind"] == "harbour":
                touching &= L.sea
            factor[touching] *= {"harbour": 1.3, "market": 1.15, "foundry": 1.1}.get(work["kind"], 1.)
        self.open = (self.raided < year) & (factor > 0)
        self.factor = np.round(np.where(self.open, factor, 0.), 8)
        return self.factor, self.open

    def storage(self, storage):
        storage = np.asarray(storage, float).copy()
        for work in self.works:
            if work["kind"] == "granary" and work["completed"] is not None and work["ended"] is None:
                storage[work["parcel"]] *= 1.5
        return storage

    def after_trade(self, year, load, limit, need):
        e, L = self.e, self.e.links
        q = np.round(load / np.maximum(limit, 1e-12), 8)
        busy = (L.mode > 0) & (load > 0)
        tamed = np.zeros(e.P, bool)
        tamed[L.a[busy]] = tamed[L.b[busy]] = True
        cap, rate = self.ceiling.copy(), np.full(e.P, .004)
        for p in sorted(self.ruins):
            cap[p], rate[p] = max(cap[p], .3), .01
        grown = np.where(self.wild < cap, np.minimum(cap, self.wild + rate), self.wild)
        self.wild = np.round(np.where(tamed, np.maximum(0., self.wild - .02), grown), 6)
        sea = busy & L.sea
        self.sea_load = (np.bincount(L.a[sea], load[sea], e.P) + np.bincount(L.b[sea], load[sea], e.P))
        oa, ob = e.owner[L.a], e.owner[L.b]
        flows = {}
        for i in np.flatnonzero(busy & (oa >= 0) & (ob >= 0) & (oa != ob)).tolist():
            key = _key(int(oa[i]), int(ob[i]))
            flows[key] = flows.get(key, 0.) + float(min(q[i], 2.))
        self.flows = flows
        firsts = []
        for key in sorted(set(self.score) | set(flows)):
            x = flows.get(key, 0.)
            score = .97 * self.score.get(key, 0.) + .03 * self.anchor.get(key, 0.) + 8. * x / (1. + x)
            self.score[key] = round(float(np.clip(score, -100., 100.)), 6)
            if x >= .05 and key not in self.traded:
                self.traded.append(key)
                firsts.append(key)
        self.traded.sort()
        R = len(e.realms)
        busy_q = np.where(busy, np.minimum(q, 2.), 0.)
        mine = np.zeros(R)
        np.add.at(mine, oa[oa >= 0], busy_q[oa >= 0])
        other = (ob >= 0) & (ob != oa)
        np.add.at(mine, ob[other], busy_q[other])
        owned = e.owner >= 0
        count = np.bincount(e.owner[owned], minlength=R)
        self._grow()
        for r in range(R):
            self.commerce[r] = round(.9 * self.commerce[r] + .1 * float(mine[r] / max(1, count[r])), 8)
        for a, b in firsts:
            self._first_trade(year, a, b, flows[(a, b)])

    def _first_trade(self, year, a, b, volume):
        e = self.e
        A, B = e.realms[a], e.realms[b]
        met = (a, b) not in self.known
        title = (f"{A['name']} and {B['name']} meet through trade" if met
                 else f"{A['name']} and {B['name']} open trade")
        causes = [ev.cause("Trade", f"Goods first crossed between them in {ev.dated(year)}, "
                                    f"{volume:.2f} of a route's reference load.", "trade freight across borders")]
        if met:
            causes.append(ev.cause("Contact", "They shared no border when the run began.", "realm contacts"))
        L = e.links
        at = next((i for i in np.flatnonzero((L.mode > 0)).tolist()
                   if {int(e.owner[L.a[i]]), int(e.owner[L.b[i]])} == {a, b}), None)
        geometry = (ev.line_geometry([(e.g.lon[L.a[at]], e.g.lat[L.a[at]]), (e.g.lon[L.b[at]], e.g.lat[L.b[at]])])
                    if at is not None else None)
        e.events.append(ev.make_event(year=year, kind="first_trade", title=title, subject=f"{A['id']}-{B['id']}",
                                      participants=[A["name"], B["name"]], realms=[A["id"], B["id"]],
                                      causes=causes, geometry=geometry, prominence=2 if met else 1))

    # -- political adjustments ------------------------------------------

    def steady(self):
        """Correct the year's stability step for each form's overstretch (the
        same linear step Living History takes), and a sanctuary's calm."""
        e = self.e
        self._grow()
        calm = {w["realm"] for w in self.works if w["kind"] == "sanctuary" and w["completed"] is not None
                and w["ended"] is None}
        for r, realm in enumerate(e.realms):
            if not e.alive(r) or "stretch" not in realm:
                continue
            stretch = realm["stretch"]
            before = min(.35, .45 * stretch)
            after = min(.35, .45 * stretch * STRETCH[self.form[r]])
            value = realm["stability"] + .12 * (before - after) + (.01 if realm["id"] in calm else 0.)
            realm["stability"] = float(min(1., max(0., value)))

    def upkeep(self, sums):
        e = self.e
        self._grow()
        for r, realm in enumerate(e.realms):
            if not e.alive(r):
                continue
            count = int(sums["count"][r]) if r < len(sums["count"]) else 1
            extra = (UPKEEP[self.form[r]] - 1.) * .025 * math.log2(1. + count / e.typical_parcels)
            realm["treasury"] = min(4., realm["treasury"] - extra)

    # -- the year's end -------------------------------------------------

    def year_end(self, year):
        e = self.e
        self._grow()
        self._wars(year)
        self._raids(year)
        self._forms(year)
        self._works(year)
        L = e.links
        self.series.append([year, round(float(e.load.sum()), 4),
                            int(((L.mode > 0) & (L.recorded == 0)).sum()),
                            sum(1 for t in e.towns if t["alive"]), round(float(e.pop.sum()), 1)])
        wild = bands(self.wild)
        stances = {k: self.stance_of(k, year) for k in sorted(self.score)}
        self.delta = {key: value for key, value in dict(
            wild=[[p, int(wild[p])] for p in np.flatnonzero(wild != self.last_wild).tolist()],
            ties=[[a, b, STANCES.index(s)] for (a, b), s in stances.items() if self.stance.get((a, b)) != s],
            raids=[[i, int(self.raided[i])] for i in np.flatnonzero(self.raided == year + RAID_YEARS).tolist()],
            forms=self._form_changes).items() if value}
        self.last_wild, self.stance = wild, stances

    def _wars(self, year):
        e = self.e
        ids = {r["id"]: i for i, r in enumerate(e.realms)}
        for event in reversed(e.events):
            if event["year"] != year:
                break
            if event["kind"] not in ("war", "conquest", "annexation") or len(event["realms"]) < 2:
                continue
            a, b = (ids.get(x) for x in event["realms"][:2])
            if a is None or b is None or a == b:
                continue
            key = _key(a, b)
            self.score[key] = round(max(-100., self.score.get(key, 0.) - 35.), 6)
            self.hostile[key] = max(self.hostile.get(key, -10**6), int(event.get("end_year") or year))

    def _raids(self, year):
        e, L = self.e, self.e.links
        wild = np.maximum(self.wild[L.a], self.wild[L.b])
        load = e.load
        candidate = np.isin(L.mode, (1, 3, 4)) & (load > 0) & (wild >= RAID_WILD)
        for r, realm in enumerate(e.realms):
            if not e.alive(r):
                continue
            mine = candidate & (self.raided < year) & ((e.owner[L.a] == r) | (e.owner[L.b] == r))
            if not mine.any():
                continue
            i = max(np.flatnonzero(mine).tolist(), key=lambda k: (round(float(load[k] * wild[k]), 8), -k))
            if year_rng(e.seed, e.params.variant, year, f"raid/{realm['id']}").random() >= RAID_HAZARD * e.tempo * wild[i]:
                continue
            self.raided[i] = year + RAID_YEARS
            a, b = int(L.a[i]), int(L.b[i])
            noun = MODE_TEXT[int(L.mode[i])]
            ends = [e.place_name(p) for p in (a, b)]
            e.events.append(ev.make_event(
                year=year, kind="raid", title=f"Raiders cut the {noun} between {ends[0]} and {ends[1]}",
                subject=f"{realm['id']}-{a}-{b}", participants=[realm["name"]], realms=[realm["id"]],
                causes=[ev.cause("Wild ground", f"The {noun} crossed ground {ev.pct(float(wild[i]))} wild "
                                                "(high mountains, deep forest or desert) that no busy route had tamed.",
                                 "parcel elevation, canopy and rainfall; route traffic")],
                consequence=f"It carried no goods until {ev.dated(year + RAID_YEARS + 1)}.",
                geometry=ev.line_geometry([(e.g.lon[a], e.g.lat[a]), (e.g.lon[b], e.g.lat[b])]),
                end_year=year + RAID_YEARS))

    def _evidence(self, r, year):
        e = self.e
        parcels = e.parcels_of(r)
        realm = e.realms[r]
        food = getattr(e, "last_food", None) or {}
        need = float(np.asarray(food.get("need", np.zeros(e.P)))[parcels].sum()) if parcels.size else 0.
        unmet = float(np.asarray(food.get("unmet", np.zeros(e.P)))[parcels].sum()) if parcels.size else 0.
        ports = int(np.count_nonzero(e.g.port[parcels] & (self.sea_load[parcels] > 0))) if parcels.size else 0
        return dict(trade=self.commerce[r], ports=ports, war=year - realm["last_war"] <= 10,
                    peace=year - realm["last_war"] > 20, hungry=need > 0 and unmet / need >= .2,
                    size=parcels.size / max(1., e.typical_parcels), tech=int(realm.get("technology", 0)),
                    stability=float(realm["stability"]))

    def _forms(self, year):
        e = self.e
        self._form_changes = []
        for r, realm in enumerate(e.realms):
            if not e.alive(r):
                continue
            first = self.since[r] == (e.params.start_year if realm.get("founded") is None else realm["founded"])
            if year - self.since[r] < (AUTHORED_YEARS if first and self.design[r] else FORM_YEARS):
                continue
            x = self._evidence(r, year)
            busy = x["trade"] >= BUSY
            form, why = FORMS[self.form[r]], None
            if form == "chiefdom":
                if busy and x["ports"] >= 1:
                    new, why = 2, "merchant houses grew rich on its trade"
                elif x["war"] or x["size"] >= 1:
                    new, why = 1, "war and growth gathered power into one hand"
                elif self.faithful(r) and x["stability"] < .4:
                    new, why = 4, "in hard years the temples held it together"
                elif x["tech"] >= 1:
                    new, why = 1, "its court grew with its learning"
            elif form == "crown":
                if x["tech"] >= 2 and x["stability"] < .35:
                    new, why = 3, "unrest forced a charter on the crown"
                elif busy and x["peace"] and x["ports"] >= 2:
                    new, why = 2, "a long peace put its ports in charge"
            elif form == "merchant_republic":
                if x["war"] and x["hungry"]:
                    new, why = 1, "war and hunger raised a strongman"
                elif x["size"] >= 1.5 and x["tech"] >= 1:
                    new, why = 3, "its provinces outgrew one city's council"
            elif form == "theocracy":
                if x["tech"] >= 2 and (x["stability"] < .35 or busy):
                    new, why = 3, "learning and trade loosened the temples' hold"
                elif x["war"] and x["stability"] < .3:
                    new, why = 1, "a war captain set the priests aside"
            elif form == "federation":
                if x["war"] and x["hungry"]:
                    new, why = 1, "war and hunger raised a strongman"
            if why is None or new == self.form[r]:
                continue
            old = self.form[r]
            self.form[r], self.since[r] = new, year
            self._form_changes.append([r, new])
            cap = realm["capital"]
            e.events.append(ev.make_event(
                year=year, kind="reform", title=f"{realm['name']} becomes {FORM_TEXT[new]}", subject=realm["id"],
                participants=[realm["name"]], realms=[realm["id"]],
                causes=[ev.cause("Politics", f"It had been {FORM_TEXT[old]}; {why}.", "trade run form of rule"),
                        ev.cause("Evidence", f"Freight per province {x['trade']:.2f} (busy from {BUSY:.2f}), "
                                             f"{x['ports']} busy port{'s' if x['ports'] != 1 else ''}, "
                                             f"stability {x['stability']:.2f}, technology {x['tech']}"
                                             + (", at war" if x["war"] else "") + (", hungry" if x["hungry"] else "") + ".",
                                 "trade freight, ports, wars, food and stability")],
                consequence=f"Its trade runs at {TRADE[new]:.2f}× and its upkeep at {UPKEEP[new]:.2f}× "
                            f"a crown's{', and distance weighs less on it' if STRETCH[new] < 1 else ''}.",
                geometry=ev.point_geometry(e.g.lon[cap], e.g.lat[cap]) if cap >= 0 else None,
                extra={"form": FORMS[new], "previous_form": FORMS[old]}))

    def _site(self, r, kind):
        e = self.e
        towns = [t for t in e.towns if t["alive"] and t["parcel"] >= 0 and e.owner[t["parcel"]] == r]
        if not towns:
            return None
        def best(score):
            return max(towns, key=lambda t: (round(float(score(t)), 8), -t["index"]))
        capital = e.realms[r]["capital"]
        if kind == "harbour":
            ports = [t for t in towns if t["port"] and self.sea_load[t["parcel"]] > 0]
            return max(ports, key=lambda t: (round(float(self.sea_load[t["parcel"]]), 8), -t["index"])) if ports else None
        if kind == "market":
            hubs = [t for t in towns if e.roles.get(t["id"]) == "market_hub"]
            return hubs and best(lambda t: e.pop[t["parcel"]])
        if kind == "foundry":
            works = [t for t in towns if e.roles.get(t["id"]) in ("extraction", "processing")]
            return works and best(lambda t: e.pop[t["parcel"]])
        if kind == "granary":
            production = np.asarray((e.accounts or {}).get("production", np.zeros((1, e.P))))[0]
            return best(lambda t: production[t["parcel"]])
        return best(lambda t: t["parcel"] == capital) if capital >= 0 else best(lambda t: e.pop[t["parcel"]])

    def _works(self, year):
        e = self.e
        for work in self.works:
            if work["ended"] is not None:
                continue
            r = work["realm_index"]
            town = e.towns[work["town_index"]]
            if not town["alive"] or (work["completed"] is None and (not e.alive(r) or e.owner[work["parcel"]] != r)):
                # A finished work outlives its builder, but not its town.
                work["ended"] = year
                continue
            if work["completed"] is not None:
                continue
            realm = e.realms[r]
            if realm["treasury"] < WORK_COST:
                continue
            realm["treasury"] -= WORK_COST
            work["progress"] += 1
            if work["progress"] < WORK_YEARS:
                continue
            work["completed"] = year
            text = WORK_TEXT[work["kind"]]
            effect = {"harbour": "its sea lanes carry 30% more", "market": "every route there carries 15% more",
                      "granary": "it stores half as much food again", "sanctuary": "the realm settles a little each year",
                      "foundry": "every route there carries 10% more"}[work["kind"]]
            e.events.append(ev.make_event(
                year=year, kind="great_work", title=f"{realm['name']} completes the {text} of {town['name']}",
                subject=work["id"], participants=[realm["name"], town["name"]], realms=[realm["id"]],
                causes=[ev.cause("Treasury", f"Begun in {ev.dated(work['started'])} from a treasury of {work['treasury']:.2f} "
                                             f"years' revenue, at {WORK_COST:.1f} a year for {WORK_YEARS} years.",
                                 "realm treasury and stability"),
                        ev.cause("Site", work["reason"], "trade roles and freight")],
                consequence=f"From {ev.dated(year + 1)} {effect}.", settlements=[town["id"]],
                geometry=ev.point_geometry(town["lon"], town["lat"]), extra={"work": work["kind"]}))
        if len(self.works) >= 60:
            return
        for r, realm in enumerate(e.realms):
            mine = [w for w in self.works if w["realm_index"] == r]
            if (not e.alive(r) or realm["treasury"] < 2. or realm["stability"] < .5
                    or any(w["completed"] is None and w["ended"] is None for w in mine)
                    or year - max([w["started"] for w in mine], default=-10**6) < WORK_GAP
                    or sum(w["completed"] is not None for w in mine) >= 2 + int(realm.get("technology", 0))):
                continue
            if year_rng(e.seed, e.params.variant, year, f"work/{realm['id']}").random() >= .15 * e.tempo:
                continue
            order = ["sanctuary"] if FORMS[self.form[r]] == "theocracy" or self.faithful(r) else []
            order += [k for k in ("harbour", "market", "foundry", "granary", "sanctuary") if k not in order]
            built = {w["kind"] for w in mine if w["ended"] is None}
            for kind in order:
                town = self._site(r, kind) if kind not in built else None
                if town:
                    break
            else:
                continue
            reason = {"harbour": f"{town['name']} was its busiest port.",
                      "market": f"{town['name']} was a market hub.",
                      "foundry": f"{town['name']} mined or worked its metal and fuel.",
                      "granary": f"{town['name']}'s country grew the most food.",
                      "sanctuary": f"{town['name']} was its seat" + (", and its faith ran deep." if self.faithful(r) or FORMS[self.form[r]] == "theocracy" else ".")}[kind]
            self.works.append(dict(id=f"work_{realm['id']}_{year}", kind=kind, realm=realm["id"], realm_index=r,
                                   parcel=int(town["parcel"]), town=town["name"], town_id=town["id"],
                                   town_index=int(town["index"]), lon=float(town["lon"]), lat=float(town["lat"]),
                                   started=year, completed=None, ended=None, progress=0,
                                   treasury=round(float(realm["treasury"]), 4), reason=reason))

    # -- towns ----------------------------------------------------------

    def decline(self, year, degree):
        """A town the run founded and its trade then left is abandoned after
        :data:`QUIET_YEARS`; its ground is a ruin the wild takes back."""
        e = self.e
        for town in e.towns:
            if not town["alive"] or town["founded"] is None or town["parcel"] < 0:
                continue
            p = town["parcel"]
            quiet = 0 if degree[p] else self.quiet.get(town["id"], 0) + 1
            self.quiet[town["id"]] = quiet
            owner = int(e.owner[p])
            if quiet < QUIET_YEARS or owner < 0 or p == e.realms[owner]["capital"] or e.town_pin(town):
                continue
            e._end_town(town, year, "abandoned")
            self.ruins[p] = [town["id"], town["name"], year]
            self.ruin_log.append([p, town["id"], town["name"], year, None])
            realm = e.realms[owner]
            e.events.append(ev.make_event(
                year=year, kind="town_abandoned", title=f"{town['name']} is abandoned", subject=town["id"],
                participants=[realm["name"], town["name"]], realms=[realm["id"]],
                causes=[ev.cause("Trade", f"No route had carried goods to {town['name']} for {quiet} years.",
                                 "trade freight")],
                consequence="Its ruins stand, and the wild comes back around them.",
                geometry=ev.point_geometry(town["lon"], town["lat"]), settlements=[town["id"]],
                ends=[town["name"]]))

    def resettled(self, year, town):
        ruin = self.ruins.pop(town["parcel"], None)
        if not ruin:
            return
        next(row for row in reversed(self.ruin_log) if row[0] == town["parcel"])[4] = year
        realm = self.e.realms[int(self.e.owner[town["parcel"]])]
        town["history"].append([year, "resettled", ruin[1]])
        self.e.events.append(ev.make_event(
            year=year, kind="settled", title=f"{town['name']} rises on the ruins of {ruin[1]}", subject=town["id"],
            participants=[realm["name"], town["name"]], realms=[realm["id"]],
            causes=[ev.cause("Ruins", f"{ruin[1]} was abandoned in {ev.dated(ruin[2])}; its old roads and wells drew "
                                      "settlers back a year sooner.", "trade run ruins")],
            geometry=ev.point_geometry(town["lon"], town["lat"]), settlements=[town["id"]]))

    # -- records --------------------------------------------------------

    def digest(self):
        ties = sorted(self.score.items())
        return [self.wild, self.raided, np.asarray(self.commerce), np.asarray(self.form),
                np.asarray([[a, b, s] for (a, b), s in ties]).reshape(-1, 3),
                np.asarray([[w["parcel"], w["progress"], -1 if w["completed"] is None else w["completed"]]
                            for w in self.works]).reshape(-1, 3)]

    def capture(self):
        return dict(wild=self.wild.tolist(), last_wild=self.last_wild.tolist(), raided=self.raided.tolist(),
                    quiet=sorted(self.quiet.items()), ruins=sorted([p, *row] for p, row in self.ruins.items()),
                    ruin_log=self.ruin_log,
                    works=self.works, series=self.series, form=self.form, since=self.since, initial=self.initial,
                    commerce=self.commerce, score=sorted([*k, v] for k, v in self.score.items()),
                    traded=[list(k) for k in self.traded],
                    hostile=sorted([*k, v] for k, v in self.hostile.items()),
                    stance=sorted([*k, s] for k, s in self.stance.items()))

    def restore(self, data):
        e = self.e
        for name in ("wild", "last_wild", "raided"):
            before = getattr(self, name)
            array = np.asarray(data[name], dtype=before.dtype)
            if array.shape != before.shape or not np.isfinite(array).all():
                raise ValueError("Trade checkpoint shape")
            setattr(self, name, array)
        self.quiet = {k: int(v) for k, v in data["quiet"]}
        self.ruins = {int(p): [a, b, int(c)] for p, a, b, c in data["ruins"]}
        self.ruin_log = data["ruin_log"]
        self.works, self.series = data["works"], data["series"]
        self.form, self.since, self.commerce = data["form"], data["since"], data["commerce"]
        self.initial = data["initial"]
        self.design = [self.governments.get(r["id"]) or {} for r in e.realms[:len(self.form)]]
        self.score = {(a, b): float(v) for a, b, v in data["score"]}
        self.traded = [tuple(k) for k in data["traded"]]
        self.hostile = {(a, b): int(v) for a, b, v in data["hostile"]}
        self.stance = {(a, b): s for a, b, s in data["stance"]}
        if any(s not in STANCES for s in self.stance.values()) or any(not 0 <= f < len(FORMS) for f in self.form):
            raise ValueError("Damaged trade checkpoint")

    def result(self):
        e = self.e
        self._grow()
        return dict(
            forms=list(FORMS), stances=list(STANCES), works_kinds=list(WORKS),
            start_forms=self.initial, start_ties=self.start_ties, start_wild=self.start_wild.tolist(),
            final_forms=list(self.form), final_ties=[[a, b, STANCES.index(s)] for (a, b), s in sorted(self.stance.items())],
            works=[{k: w[k] for k in ("id", "kind", "realm", "town", "town_id", "started", "completed", "ended")}
                   | {"at": [round(float(x), 6) for x in _at(e, w)], "realm_name": e.realms[w["realm_index"]]["name"]}
                   for w in self.works],
            ruins=self.ruin_log,
            realm_years=[[r.get("founded"), r.get("ended")] for r in e.realms],
            series=self.series)


def _at(e, work):
    from .trade_ground import geographic
    return geographic(e.g.frame, work["lon"], work["lat"])
