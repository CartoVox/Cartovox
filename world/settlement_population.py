"""How many people live in each of the World map's settlements.

Until now the World map's places had a tier and nothing else: every town was
the same 800 people to Settlement Studio, every regional centre 3,000 and
every capital 12,000, whatever ground it stood on. A rank-size plot of such a
world is three flat steps, where real urban systems fall away smoothly (the
rank-size rule: the n-th city about 1/n the size of the first).

Each place is sized from the ground that feeds it, the way central place
theory reads a landscape:

* its *hinterland* is the farmland nearer to it than to any other place,
  out to :data:`HINTERLAND_KM`; the people that ground supports follow the
  same density the history engine's ground uses (``PEAK_DENSITY`` on the
  best ground, nothing below ``SUITABILITY_FLOOR``);
* :data:`URBAN_SHARE` of them live in the place itself, more where the
  place is central to a well-peopled country and less where it is remote:
  the share follows its *market potential* (Harris 1954), the people of
  every hinterland it can reach, weighed down with distance
  (:data:`POTENTIAL_DECAY_KM`), against the world's median place, to the
  power :data:`POTENTIAL_GAIN`. Hinterlands alone are much alike, since the
  places are spaced on the best ground, and gave a rank-size slope of -0.48
  on a Quick world; with the potential it is -0.81;
* every town also serves as a market to the countryside, and looks in turn
  to the nearest larger place: a regional centre takes :data:`MARKET_SHARE`
  of the towns that look to it, a capital the same of its regional centres
  and of the towns that look to it directly, so the larger places grow out
  of the system rather than being stamped on it;
* trade lifts a port and a town on a great river (:data:`PORT_TRADE`,
  :data:`RIVER_TRADE`), and a capital's court and offices
  (:data:`SEAT_GAIN`).

A reference figure for a pre-industrial world, not a census; the bounds by
tier (:data:`BOUNDS`) keep a frozen trading post from rounding to nobody and
a capital on the richest plain on the planet below a million.
"""

from __future__ import annotations

import numpy as np

#: How far a place's farmland reaches. Beyond it the ground is farmed from
#: villages the World map does not show, or not at all.
HINTERLAND_KM = 260.0
#: The share of its hinterland's people a place holds itself; pre-industrial
#: market towns held a few percent of the countryside they served.
URBAN_SHARE = 0.008
#: How fast a hinterland's pull on a place falls with distance, and how
#: strongly a place's market potential sets its share.
POTENTIAL_DECAY_KM = 600.0
POTENTIAL_GAIN = 1.5
#: The share of a smaller place's people its market and court draw to the
#: larger place it looks to.
MARKET_SHARE = 0.18
#: Trade: a port in full harbour, and a town on a river of this discharge.
PORT_TRADE = 0.7
RIVER_TRADE = 0.35
RIVER_TRADE_M3YR = (3.0e9, 6.0e10)
#: How much larger a place is than the largest place that looks to it.
OUTGROWS = 1.15
#: A capital's court, offices and garrison.
SEAT_GAIN = 1.6
#: The least and most people by tier.
BOUNDS = {"capital": (8000, 1_000_000), "regional": (2500, 250_000), "town": (250, 60_000)}

#: People per km^2 on the best ground, and the score below which ground
#: holds no farm (world/history_ground.py reads the same figures).
from .history_ground import PEAK_DENSITY, SUITABILITY_FLOOR  # noqa: E402


def _rounded(value: float) -> int:
    """A figure a reader takes as an estimate: two significant digits."""
    value = max(1.0, float(value))
    digits = int(np.floor(np.log10(value))) - 1
    step = 10 ** max(0, digits)
    return int(round(value / step) * step)


def _nearest(xyz_sites, xyz):
    """Index of the nearest site to each vector, by the largest dot product."""
    return np.argmax(xyz @ xyz_sites.T, axis=1)


def assign(grid, suitability, land, lake, tiers):
    """Write ``population`` (and ``hinterland_people``) on every record.

    ``tiers`` is ``(capitals, regional centres, towns)``, the record lists
    as Civilization keeps them. Returns the rank-size reading of the result.
    """
    from .history_ground import _cell_area_km2
    capitals, regional, towns = (list(rows) for rows in tiers)
    everyone = capitals + regional + towns
    if not everyone:
        return rank_size([])
    h, w = grid.h, grid.w
    flat_xyz = grid.xyz.reshape(-1, 3)
    cells = np.array([int(rec["row"]) * w + int(rec["col"]) for rec in everyone])
    sites = flat_xyz[cells]

    # Each farmed cell's people, and the place it is nearest to.
    ground = np.asarray(land, bool) & ~np.asarray(lake, bool)
    area = _cell_area_km2(h, w, grid.radius_km)
    density = PEAK_DENSITY * np.clip(np.asarray(suitability, float) - SUITABILITY_FLOOR, 0.0, None) ** 1.6
    people = np.where(ground, area * density, 0.0).reshape(-1)
    farmed = np.flatnonzero(people > 0)
    hinterland = np.zeros(len(everyone))
    if farmed.size:
        best = np.empty(farmed.size, dtype=np.int64)
        reach = np.empty(farmed.size)
        # In slices, so a fine grid never holds a cells-by-places matrix.
        step = max(1, 4_000_000 // max(1, len(everyone)))
        for start in range(0, farmed.size, step):
            chunk = flat_xyz[farmed[start:start + step]]
            dots = chunk @ sites.T
            pick = np.argmax(dots, axis=1)
            best[start:start + step] = pick
            reach[start:start + step] = np.arccos(np.clip(
                dots[np.arange(len(pick)), pick], -1.0, 1.0)) * grid.radius_km
        inside = reach <= HINTERLAND_KM
        hinterland = np.bincount(best[inside], weights=people[farmed[inside]],
                                 minlength=len(everyone))

    tier_of = ["capital"] * len(capitals) + ["regional"] * len(regional) + ["town"] * len(towns)
    apart = np.arccos(np.clip(sites @ sites.T, -1.0, 1.0)) * grid.radius_km
    potential = (hinterland[None, :] * np.exp(-apart / POTENTIAL_DECAY_KM)).sum(axis=1)
    middle = float(np.median(potential))
    central = (potential / middle) ** POTENTIAL_GAIN if middle > 0 else np.ones(len(everyone))
    own = URBAN_SHARE * hinterland * central
    for k, rec in enumerate(everyone):
        trade = 1.0 + PORT_TRADE * bool(rec.get("port")) * min(1.0, 2.0 * float(rec.get("harbour") or 0.0) + 0.5)
        if rec.get("discharge_m3yr") is not None:
            flow = float(rec.get("discharge_m3yr") or 0.0)
            lo, hi = RIVER_TRADE_M3YR
            trade += RIVER_TRADE * float(np.clip((np.log10(max(flow, 1.0)) - np.log10(lo))
                                                 / (np.log10(hi) - np.log10(lo)), 0.0, 1.0))
        own[k] *= trade

    # Each smaller place looks to the nearest larger one: a town to its
    # nearest regional centre or capital, a regional centre to its nearest
    # capital. Larger places are summed after the places that look to them.
    # A larger place also outgrows every place that looks to it
    # (:data:`OUTGROWS`): a port town may be busy, but the centre its
    # trade answers to is the bigger place.
    size = own.copy()
    larger = len(capitals) + len(regional)
    if larger and towns:
        up = _nearest(sites[:larger], sites[larger:])
        np.add.at(size, up, MARKET_SHARE * size[larger:])
        np.maximum.at(size, up, OUTGROWS * size[larger:])
    if capitals and regional:
        up = _nearest(sites[:len(capitals)], sites[len(capitals):larger])
        np.add.at(size, up, MARKET_SHARE * size[len(capitals):larger])
        np.maximum.at(size, up, OUTGROWS * size[len(capitals):larger])
    size[:len(capitals)] *= SEAT_GAIN

    for k, rec in enumerate(everyone):
        lo, hi = BOUNDS[tier_of[k]]
        rec["population"] = _rounded(min(max(size[k], lo), hi))
        rec["hinterland_people"] = _rounded(hinterland[k]) if hinterland[k] >= 1 else 0
    return rank_size([rec["population"] for rec in everyone])


def rank_size(populations):
    """The rank-size reading: the slope of log population on log rank
    (Zipf's rule has it near -1) and how well a straight line fits."""
    values = np.sort(np.asarray([p for p in populations if p and p > 0], float))[::-1]
    if len(values) < 3:
        return {"places": int(len(values)), "slope": None, "r2": None}
    x = np.log10(np.arange(1, len(values) + 1))
    y = np.log10(values)
    slope, intercept = np.polyfit(x, y, 1)
    fit = slope * x + intercept
    r2 = 1.0 - float(np.sum((y - fit) ** 2)) / max(float(np.sum((y - y.mean()) ** 2)), 1e-12)
    return {"places": int(len(values)), "slope": round(float(slope), 3), "r2": round(r2, 3),
            "largest": int(values[0]), "median": int(np.median(values))}
