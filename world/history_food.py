"""Conserved scenario food, in person-years, on an explicitly reachable network.

One unit covers one person's annual need. Regions pool food without transport
cost/capacity limits; this is a declared scenario approximation, not a crop or
shipping simulation. Stocks belong to parcels, never to population percentages.
"""
from __future__ import annotations

import numpy as np

MODEL = {
    "version": 4,
    "units": "person-years of food (one person's annual need)",
    "production": "Annual harvest is min(population × 1.15, the local agrarian food ceiling) × the year's harvest factor. Growing conditions limit food independently of settlement appeal. Older archives without growing inputs explicitly fall back to the legacy suitability ceiling. The hands the fields cannot employ (population over the ceiling ÷ 1.15) go to the parcel's fisheries, herds and wild food, best paid first: 1.3, 1.2 and 1.0 person-years a hand, each up to the parcel's ceiling for it (world/history_wild.py). In a bad year the hands of the failed share of the fields join them: in the water and the herds up to half their ceiling for a harvest lost entirely (in proportion for less), in the wild as far as it gives. The catch varies about 12% a year zone by zone on its own; herds and wild food follow the rain more gently than crops. A realm's technology raises its fields' ceiling 8% and its fisheries' and herds' 5% a step. These are scenario estimates, not measured yields.",
    "storage": "Every province starts with a quarter-year food stock once, claimed or not: unclaimed ground is lived on too. Every province has a fixed scenario storage ceiling of 0.6 times its population capacity, in person-years of food. Population or crown changes do not resize the store or its ceiling. Surplus beyond storage is recorded as discarded; unclaimed provinces can store locally but do not pool.",
    "access": "Pooling requires a chain of land edges or recorded roads, railways or sea crossings controlled by the same realm. Unclaimed parcels feed locally. Foreign transit, shipping capacity, transport loss and technology-specific logistics are not simulated.",
    "mortality": "After reachable stores and harvest are consumed, the scenario applies deaths equal to half the unmet annual food need. This is a storytelling rule, not a calibrated mortality law. A realm's year of hunger is told as a famine when it kills 1.5% of one province's people, however small a share of the realm that is, and as a lean year when it kills under that in every province but 0.1% of the realm's people or more, which shakes the realm as a famine of that toll does. Hunger on unclaimed ground, where no realm records a famine, is told by one hunger event for each ten years of the run that has any, every death of it. The run's stats keep the ledger's total and the part each kind of event tells; only a realm's hunger under both thresholds, which shakes nothing, is told by none. A recorded famine or lean year can raise the scenario chance of a neighbour's war for four years. The strongest qualifying annual realm mortality share is used once: 0.1% is the floor, 1.0% gives the full opening, and the hunger term is multiplied by up to 2.5. Repeated years and famine plus lean years do not stack. Lean years require dated annual food receipts; legacy labels alone give no opening. Other war terms and the 25% annual hazard cap still apply. This is a storytelling assumption, not a calibrated forecast or evidence that hunger caused a historical war.",
    "migration": "Famine migration starts in an affected connected region and enters a directly linked, fed region with harvest surplus and spare scenario capacity. Movement conserves people; stored food stays on its parcel. Arrivals join next year's food demand.",
}


def lowest_parcels(owners, edges):
    """Each parcel's region named by its lowest parcel, joining only equal
    nonnegative owners: the root a union-find that hangs the larger root under
    the smaller arrives at.

    Each edge's labels are hooked to the lower and pointers jumped until no
    edge joins two labels: array steps rather than a Python step per edge,
    which every year of a history took for each of its regions.
    """
    owners = np.asarray(owners)
    label = np.arange(len(owners))
    pairs = np.asarray(edges, dtype=np.int64).reshape(-1, 2)
    if not len(pairs):
        return label
    a, b = pairs[:, 0], pairs[:, 1]
    keep = (owners[a] >= 0) & (owners[a] == owners[b])
    a, b = a[keep], b[keep]
    while True:
        la, lb = label[a], label[b]
        joined = la != lb
        if not joined.any():
            return label
        low = np.minimum(la[joined], lb[joined])
        np.minimum.at(label, la[joined], low)
        np.minimum.at(label, lb[joined], low)
        while True:
            jumped = label[label]
            if np.array_equal(jumped, label):
                break
            label = jumped


def regions(owners, edges):
    """Dense component IDs, joining only equal nonnegative owners."""
    return np.unique(lowest_parcels(owners, edges), return_inverse=True)[1]


def balance(need, production, opening, groups, storage_capacity):
    """Pool by component; return every term of a per-parcel mass balance.

Food and storage are distributed in proportion to need and storage capacity.
Unused food beyond storage is discarded in proportion to its source supply.
Net transfer accounts for that redistribution, and sums to zero in each region.
"""
    need, production, opening, storage_capacity = [np.asarray(v, np.float64) for v in
                                                  (need, production, opening, storage_capacity)]
    groups = np.asarray(groups)
    if (need.ndim != 1 or not need.size or groups.shape != need.shape or groups.dtype.kind not in 'iu'
            or groups.min() < 0 or groups.max() >= need.size
            or any(v.shape != need.shape or not np.isfinite(v).all() or (v < 0).any()
                   for v in (need, production, opening, storage_capacity))):
        raise ValueError('History food needs matching finite nonnegative quantities and valid regions.')
    size = int(groups.max()) + 1

    def total(values):
        return np.bincount(groups, weights=values, minlength=size)

    def ratio(a, b):
        return np.divide(a, b, out=np.zeros_like(a), where=b > 0)

    available = opening + production
    available_r, need_r = total(available), total(need)
    consumed = need * np.minimum(ratio(available_r, need_r), 1)[groups]
    remainder_r = np.maximum(available_r - total(consumed), 0)
    capacity_r = total(storage_capacity)
    closing = storage_capacity * np.minimum(ratio(remainder_r, capacity_r), 1)[groups]
    discard_r = np.maximum(remainder_r - total(closing), 0)
    discarded = available * ratio(discard_r, available_r)[groups]
    transfers = consumed + closing + discarded - available
    error = np.abs(total(transfers)) / np.maximum(available_r, 1)
    if not np.isfinite(error).all() or (error > 1e-10).any():
        raise ValueError('History food did not conserve its regional supply.')
    return {'need': need.copy(), 'production': production.copy(), 'opening': opening.copy(),
            'consumed': consumed, 'closing': closing, 'discarded': discarded,
            'unmet': np.maximum(need-consumed, 0), 'net_transfer': transfers,
            'groups': groups.copy(), 'max_relative_error': float(error.max())}


def summary(ledger, *, year, mask=None):
    """Annual quantities, without rounding away a conservation discrepancy."""
    mask = np.ones(ledger['need'].shape, bool) if mask is None else np.asarray(mask, bool)
    result = {key: float(ledger[key][mask].sum()) for key in
              ('need', 'production', 'opening', 'consumed', 'closing', 'discarded', 'unmet')}
    result.update(year=int(year), regions=int(np.unique(ledger['groups'][mask]).size),
                  hungry_regions=int(np.unique(ledger['groups'][mask & (ledger['unmet'] > 1e-8)]).size),
                  max_relative_error=ledger['max_relative_error'])
    return result


def restored_ledger(value, stock):
    """A finished checkpoint must not publish a damaged last-year food proof."""
    groups = np.asarray(value['groups'])
    count = len(stock)
    if (groups.shape != (count,) or groups.dtype.kind not in 'iu'
            or groups.min() < 0 or groups.max() >= count):
        raise ValueError('The checkpoint food regions are invalid.')
    result = {'groups': groups.astype(np.int64, copy=False)}
    for key in ('need', 'production', 'opening', 'consumed', 'closing', 'discarded', 'unmet', 'net_transfer'):
        array = np.asarray(value[key], np.float64)
        if (array.shape != (count,) or not np.isfinite(array).all()
                or (key != 'net_transfer' and (array < 0).any())):
            raise ValueError('The checkpoint food ledger is invalid.')
        result[key] = array
    available = result['opening'] + result['production']
    scale = np.maximum(available + np.abs(result['net_transfer']), 1)
    per_cell = np.abs(available + result['net_transfer'] - result['consumed']
                      - result['closing'] - result['discarded']) / scale
    per_region = np.abs(np.bincount(groups, weights=result['net_transfer'])) / np.maximum(
        np.bincount(groups, weights=available), 1)
    need_error = np.abs(result['need'] - result['consumed'] - result['unmet']) / np.maximum(result['need'], 1)
    worst = max(float(per_cell.max()), float(per_region.max()), float(need_error.max()))
    if worst > 1e-10 or not np.array_equal(result['closing'], stock):
        raise ValueError('The checkpoint food ledger does not match its stored food.')
    result['max_relative_error'] = worst
    return result
