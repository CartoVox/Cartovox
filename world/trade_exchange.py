"""Annual freight on Living History parcels. A proposal never creates inventory."""
from __future__ import annotations

import numpy as np

GOODS = ("food", "timber", "metal", "fuel", "valuables")
# Timber and metal share a construction channel, but cannot satisfy each other's bills.
CHANNEL = np.array([0, 1, 1, 2, 3])
ROLES = ("capital", "port", "break_of_bulk", "checkpoint", "frontier",
         "extraction", "processing", "market_hub", "waystation")


def role(*, capital=False, port=False, transfer=False, checkpoint=False, frontier=False,
         extraction=False, processing=False, market=False, stage=False):
    evidence = capital, port, transfer, checkpoint, frontier, extraction, processing, market, stage
    return next((kind for kind, present in zip(ROLES, evidence) if present), None)


def renew(stock, capacity, harvest, rate):
    """Finite mines have rate zero. One withdrawal per source, before regrowth."""
    if (not 0 <= rate <= 1 or np.any(stock < 0) or np.any(stock > capacity)
            or np.any(harvest < 0) or not np.isfinite(stock + capacity + harvest).all()):
        raise ValueError("stock")
    taken = np.minimum(stock, harvest)
    left = stock - taken
    return left + rate * (capacity - left), taken


def _total(indices, weights, n):
    return np.stack([np.bincount(indices, weights=w, minlength=n) for w in weights])


def exchange(opening, production, need, storage, a, b, conductance, capacity):
    """Four channel potentials and a feasible, signed shipment for every good.

    Relax the pressure gradient, then push available surplus down it. All
    withdrawals in a round see the same balance. A relay must have received
    a consignment before forwarding it. Opposing loads share the same limit.
    """
    n = need.shape[1]
    if any(not np.isfinite(v).all() or np.any(v < 0) for v in
           (opening, production, need, storage, conductance, capacity)):
        raise ValueError("negative or nonfinite trade account")
    initial = opening + production
    net = initial - need
    drive = net / np.maximum(initial + need, 1.)
    pressure = np.array([drive[0], (drive[1]+drive[2])/2, drive[3], drive[4]])
    base = pressure
    degree = np.bincount(a, conductance, n) + np.bincount(b, conductance, n)
    for _ in range(5):
        adjacent = (_total(a, pressure[:, b]*conductance, n)
                    + _total(b, pressure[:, a]*conductance, n))
        pressure = (base + adjacent)/(1 + degree)
    # Each construction good also responds to its own local shortages.
    head = pressure[CHANNEL] + .25*drive
    gradient = head[:, a] - head[:, b]
    forward = gradient >= 0
    conduct = np.abs(gradient)*conductance
    room = capacity.astype(float, copy=True)
    flow = np.zeros_like(gradient)
    for _ in range(4):
        offered = np.maximum(net, 0)
        wanted = conduct * np.where(forward, offered[:, a], offered[:, b])
        outgoing = _total(a, wanted*forward, n) + _total(b, wanted*~forward, n)
        share = np.minimum(1, offered/np.maximum(outgoing, 1e-12))
        sent = wanted*np.where(forward, share[:, a], share[:, b])
        sent *= np.minimum(1, room/np.maximum(sent.sum(axis=0), 1e-12))
        room = np.maximum(0, room-sent.sum(axis=0))
        signed = np.where(forward, sent, -sent)
        flow += signed
        net += _total(b, signed, n) - _total(a, signed, n)
    transfer = _total(b, flow, n) - _total(a, flow, n)
    available = initial + transfer
    consumed = np.minimum(need, np.maximum(0, available))
    left = np.maximum(0, available-consumed)
    closing = np.minimum(storage, left)
    loss = left-closing
    error = np.abs(available-consumed-closing-loss)/np.maximum(initial + np.abs(transfer), 1)
    residual = np.max(np.abs(transfer.sum(axis=1))/np.maximum(initial.sum(axis=1), 1))
    worst = float(max(error.max(), residual))
    if not np.isfinite(worst) or worst > 1e-9:
        raise ArithmeticError("freight imbalance")
    return dict(need=need.copy(), opening=opening.copy(), production=production.copy(),
                consumed=consumed, closing=closing, discarded=loss, unmet=need-consumed,
                net_transfer=transfer, max_relative_error=worst), flow


def fund(a, b, price, balances):
    """Pay both ends or neither. Never overdraw a hub serving several links."""
    total = np.bincount(a, price/2, len(balances)) + np.bincount(b, price/2, len(balances))
    ok = (price == 0) | ((balances[a] >= total[a]) & (balances[b] >= total[b]))
    cost = np.where(ok, price/2, 0.)
    return ok, np.bincount(a, cost, len(balances)) + np.bincount(b, cost, len(balances))


class Links:
    """One state per undirected corridor in canonical endpoint order."""
    def __init__(self, pairs, distance, recorded, sea, grade, river):
        self.a, self.b = np.asarray(pairs, dtype=int).reshape(-1, 2).T
        self.km = np.maximum(distance, 1.)
        self.grade = grade
        self.recorded = recorded
        self.sea = sea
        self.river = river
        self.mode = recorded.copy()  # 0 prospect, 1 road, 2 shipping, 3 rail
        self.trail = np.zeros(len(pairs))
        self.strength = np.where(recorded, 1., .15)
        self.funded = np.zeros(len(pairs), int)
        self.idle = self.funded.copy()
        self.prospect = np.zeros(len(pairs), bool)
        self.service = self.recorded == 4
        self.upgraded = np.zeros(len(pairs), bool)
        self.rail_years = self.funded.copy()

    def scout(self, seats, owner, signal, stream):
        """Walk one scout per seat, attracted by the goods that seat lacks."""
        a, b = self.a, self.b
        self.trail *= .8
        if not len(seats) or not len(a):
            return
        # Sparse adjacency. A scout reinforces only the path to a surplus.
        adjacent = [[] for _ in owner]
        for i, (x, y) in enumerate(zip(a.tolist(), b.tolist())):
            if owner[x] >= 0 and owner[x] == owner[y]:
                adjacent[x].append((y, i))
                adjacent[y].append((x, i))
        cost = 1 + self.km/300
        surplus = np.maximum(signal, 0)
        for seat in seats:
            rng = stream(seat)
            shortage = np.maximum(-signal[:, seat], 0)
            if not shortage.any():
                continue
            seen, path, node = {seat}, [], seat
            for _ in range(6):
                candidates = [(y, i) for y, i in adjacent[node] if y not in seen]
                if not candidates:
                    break
                def score(pair):
                    y, i = pair
                    return (float(shortage @ surplus[:, y]) + self.trail[i] + rng.random()*.15)/cost[i]
                node, edge = max(candidates, key=score)
                seen.add(node)
                path.append(edge)
                if shortage @ surplus[:, node] > .05:
                    self.trail[path] = np.minimum(1., self.trail[path]+.4)
                    break

    def capacity(self, owner, fuel, money, tier, demand):
        a, b = self.a, self.b
        opened = (owner[a] >= 0) & (owner[b] >= 0) & ((owner[a] == owner[b]) | (self.recorded > 0))
        # An unfunded service remains on the map during its grace period,
        # but cannot collect freight to pay for its own departure.
        service = opened & (self.mode > 0) & (self.recorded == 0)
        paid, maintenance = fund(a, b, np.where(service, self.km*.001, 0.), money)
        opened &= paid
        motor = (self.mode == 3) | ((self.mode == 2) & (tier >= 2))
        paid, spent = fund(a, b, np.where(opened & motor, self.km*.02, 0.), fuel)
        access = opened & paid
        friction = (1+self.grade*20) * (1+self.km/350)
        friction *= np.where(self.river, .72, 1.)
        # Scouts can find a buyer, but a trial shipment cannot itself
        # earn a road. Only a sustained trail opens commercial capacity.
        speed = np.take([.35, 1., 1.3, 2., 1.2], self.mode)*(1+.1*tier)
        speed = np.where((self.mode == 0) & (self.trail < .10) & ~self.prospect, .015, speed)
        speed *= np.where(self.upgraded, 1.3, 1.)
        conductance = access*(self.strength + self.trail*.3)*speed/friction
        limit = np.maximum(1., np.minimum(demand[a], demand[b]))*.15
        return conductance, limit*speed*access, spent, maintenance, limit

    def reinforce(self, load, limit, tier, money, fuel, metal):
        q = np.round(load/limit, 8)
        self.strength = np.round(np.clip(.86*self.strength+.65*q*q/(1+q*q), .12, 2), 8)
        rail = (tier >= 2) & ~self.sea & ~self.service & (self.grade <= .025) & (q >= .25)
        rail &= np.minimum(fuel[self.a], fuel[self.b]) >= self.km*.01
        rail &= np.minimum(metal[self.a], metal[self.b]) >= self.km*.01
        candidate = np.where(self.service, 4, np.where(self.sea, 2, 1))
        active = (q >= np.where((self.mode > 0) & (self.recorded == 0), .075, .18))
        active &= (self.recorded == 0) | ((self.recorded == 1) & ~self.upgraded)
        funded, spent = fund(self.a, self.b, np.where(active, self.km*.003, 0.), money)
        active &= funded
        self.funded = np.where(active, self.funded+1, 0)
        self.idle = np.where(active, 0, self.idle+1)
        before = self.mode.copy()
        build = (self.funded >= 3) & (self.mode == 0)
        self.mode[build] = candidate[build]
        self.upgraded |= (self.recorded == 1) & (self.funded >= 3)
        self.rail_years = np.where(rail & active, self.rail_years+1, 0)
        upgrade = (self.mode == 1) & (self.recorded == 0) & (self.rail_years >= 3)
        self.mode[upgrade] = 3
        self.mode[(self.idle >= 5) & (self.recorded == 0)] = 0
        return np.flatnonzero(self.mode != before), spent
