"""Lava, pyroclastic flows and lahars over the ground the map draws.

The world's cells are kilometres apart, too coarse for a flow to choose a
valley by. Zoomed in, the World map draws the relief between them as a
seeded fractal held within the saved heights (world/relief_detail.py); the
flows run over that same ground, so they pour down the gullies the reader
sees and part round the spurs.

Each flow is a crowd of walkers (after DOWNFLOW, Favalli et al. 2005, and
the probabilistic flow paths of Felpeto et al. 2007). A walker steps to the
neighbour its slope, its own momentum and a seeded jitter favour most:
down steep ground every walker takes the steepest way and they run as one
tongue; on the flat the jitter wins and they part and rejoin, braided or
fanned. Lava ponds in a hollow and spills on once it has filled it; at the
sea it builds a delta. A pyroclastic flow runs while its energy line, falling
from the collapsing column, stands above the ground (Sheridan 1979). A lahar
runs down the channels from under the loose ash.

Where the walkers went, a flow is as wide as its volume spread over its
length allows: wider where many walkers ran and where the ground is flat,
narrower down steep slopes and tapering to its front. The near square holds
for each cell the hour the flow arrived, how much of it the flow covers
(smooth, so its edge is drawn finer than the cells) and how much of the
flow ran there (the channel). Nothing here writes beside the world.
"""

from __future__ import annotations

import math
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np

_STEPS = ((-1, 0, 1.0), (1, 0, 1.0), (0, -1, 1.0), (0, 1, 1.0),
          (-1, -1, math.sqrt(2.0)), (-1, 1, math.sqrt(2.0)), (1, -1, math.sqrt(2.0)),
          (1, 1, math.sqrt(2.0)))

#: Lava's thickness as it lies, by magma (m): runny basalt spreads thin,
#: sticky rhyolite stands as a thick coulee.
LAVA_THICK_M = {"basalt": 6.0, "andesite": 20.0, "rhyolite": 40.0}


# ---------------------------------------------------------------------------
# The ground
# ---------------------------------------------------------------------------

def drawn_ground(world: Any, near: Any, base: np.ndarray) -> np.ndarray:
    """``base`` (the saved heights read between cells) with the relief the
    World map draws between them at this square's scale: the same seeded
    fractal, held within the saved heights about each point."""
    from . import relief_detail
    from .eruption import sample_bilinear
    field = np.asarray(world.elevation_full, dtype=np.float32)
    rows, cols = field.shape
    gx = (near.lon_grid + 180.0) / 360.0 * cols - 0.5
    gy = (90.0 - near.lat_grid) / 180.0 * rows - 0.5
    world_cell_km = math.pi * float(world.radius_km) / rows
    fine = relief_detail.detail(gx, gy, cols, world_cell_km / near.cell_km)
    if fine is None:
        return base
    low, high = relief_detail.envelope(field)
    low = sample_bilinear(low, near.lat_grid, near.lon_grid)
    high = sample_bilinear(high, near.lat_grid, near.lon_grid)
    detailed = relief_detail.add(base, fine, low, high, relief_detail.LAND_SHARE)
    land = base > 0.0
    return np.where(land, np.maximum(detailed, 0.5), base).astype(float)


def slopes(ground: np.ndarray, cell_km: float) -> np.ndarray:
    """The ground's slope at each cell (rise over run)."""
    dy, dx = np.gradient(np.maximum(ground, 0.0), cell_km * 1000.0)
    return np.hypot(dx, dy)


# ---------------------------------------------------------------------------
# Walkers
# ---------------------------------------------------------------------------

def walk(ground: List[List[float]], n: int, cell_km: float, start: Tuple[int, int],
         heading: Tuple[float, float], reach_km: float, rng: np.random.Generator, *,
         grade: float, momentum: float, jitter: float, climb_m: float = 0.0,
         energy: Optional[Tuple[float, float]] = None, sea_km: float = 0.0,
         stop_at_sea: bool = True) -> List[Tuple[int, int, float, bool]]:
    """One walker's way: its cells, the km run to each and whether it is
    at sea. ``grade`` is the slope at which falling ground outweighs the
    walker's momentum; ``climb_m`` how far above the lowest ground it has reached it may rise
    (filling a hollow to spill out of it);
    ``energy`` (top m, fall per m run) the energy line it must stay under;
    ``sea_km`` how far it runs on over the sea (a delta)."""
    r, c = start
    hy, hx = heading
    run_km = 0.0
    at_sea_km = 0.0
    path = [(r, c, 0.0, ground[r][c] <= 0.0)]
    seen = {(r, c)}
    limit = int(reach_km / cell_km * 2.5) + 4
    gumbel = rng.gumbel(size=(limit, 8)) * jitter
    # The lowest ground it has come down to: lava fills a hollow to its
    # own depth and spills on, but never climbs back up a slope.
    low = max(ground[r][c], 0.0)
    for step_index in range(limit):
        here = max(ground[r][c], 0.0)
        low = min(low, here)
        best = None
        for k, (dr, dc, length) in enumerate(_STEPS):
            rr, cc = r + dr, c + dc
            if not (0 <= rr < n and 0 <= cc < n) or (rr, cc) in seen:
                continue
            there = max(ground[rr][cc], 0.0)
            rise = there - here
            if energy is not None:
                top, fall = energy
                if top - fall * (run_km + length * cell_km) * 1000.0 <= there:
                    continue
            elif there > low + climb_m:
                continue
            fall_rate = -rise / (length * cell_km * 1000.0)
            align = (dr * hy + dc * hx) / length
            score = fall_rate / grade + momentum * align + gumbel[step_index, k]
            if best is None or score > best[0]:
                best = (score, rr, cc, length, dr, dc)
        if best is None:
            break
        _, r, c, length, dr, dc = best
        run_km += length * cell_km
        seen.add((r, c))
        sea = ground[r][c] <= 0.0
        if sea:
            if stop_at_sea and sea_km <= 0.0:
                path.append((r, c, run_km, True))
                break
            at_sea_km += length * cell_km
        hy = 0.65 * hy + 0.35 * dr / length
        hx = 0.65 * hx + 0.35 * dc / length
        norm = math.hypot(hy, hx) or 1.0
        hy, hx = hy / norm, hx / norm
        path.append((r, c, run_km, sea))
        if run_km >= reach_km or (sea and at_sea_km >= sea_km):
            break
    return path


def _shift(values: np.ndarray, dr: int, dc: int, fill: float) -> np.ndarray:
    """``values`` moved by (dr, dc), ``fill`` where nothing came in."""
    out = np.full(values.shape, fill, dtype=values.dtype)
    n0, n1 = values.shape
    src_r = slice(max(0, -dr), n0 - max(0, dr))
    dst_r = slice(max(0, dr), n0 - max(0, -dr))
    src_c = slice(max(0, -dc), n1 - max(0, dc))
    dst_c = slice(max(0, dc), n1 - max(0, -dc))
    out[dst_r, dst_c] = values[src_r, src_c]
    return out


def smooth(values: np.ndarray, passes: int = 1) -> np.ndarray:
    """A 1-2-1 blur, edges held."""
    out = np.asarray(values, dtype=float)
    for _ in range(passes):
        padded = np.pad(out, ((1, 1), (0, 0)), mode="edge")
        out = (padded[:-2] + 2 * padded[1:-1] + padded[2:]) / 4.0
        padded = np.pad(out, ((0, 0), (1, 1)), mode="edge")
        out = (padded[:, :-2] + 2 * padded[:, 1:-1] + padded[:, 2:]) / 4.0
    return out


class Trace:
    """What a crowd of walkers left on the near square."""

    def __init__(self, n: int):
        self.n = n
        self.visits = np.zeros((n, n))
        self.radius = np.zeros((n, n))          # cells, half the flow's width
        self.hours = np.full((n, n), np.inf)    # when the flow arrived

    def add(self, path: Sequence[Tuple[int, int, float, bool]], radius_at, hours_at) -> None:
        if not path:
            return
        total = max(path[-1][2], 1e-9)
        for r, c, km, sea in path:
            self.visits[r, c] += 1.0
            self.radius[r, c] = max(self.radius[r, c], radius_at(r, c, km / total, sea))
            self.hours[r, c] = min(self.hours[r, c], hours_at(km))

    def spread(self, cell_km: float, lateral_kmh: float, least: float = 1.0) -> Dict[str, np.ndarray]:
        """The flow at its width: each walked cell covers the cells within
        its radius, which it reaches a little later. Returns ``cover``
        (0..1, smooth: a half is the flow's edge), ``hours`` (inf where it
        never came, extended a little past the edge so it reads between
        cells) and ``channel`` (0..1, how much of the flow ran there)."""
        walked = self.visits > 0
        radius = np.where(walked, np.maximum(self.radius, 1.0), 0.0)
        hours = np.where(walked, self.hours, np.inf)
        delay = cell_km / max(lateral_kmh, 1e-6)
        for _ in range(int(math.ceil(radius.max())) + 1):
            changed = False
            for dr, dc, length in _STEPS:
                moved_r = _shift(radius, dr, dc, 0.0) - length
                moved_h = _shift(hours, dr, dc, np.inf) + length * delay
                better = moved_r > radius
                if better.any():
                    changed = True
                    radius = np.where(better, moved_r, radius)
                    hours = np.where(better, moved_h, hours)
            if not changed:
                break
        covered = radius > 0.0
        cover = smooth(covered.astype(float), 1)
        hours = np.where(covered, hours, np.inf)
        # A little past the edge, the hour of the nearest covered cell.
        extended = hours.copy()
        for _ in range(2):
            for dr, dc, length in _STEPS[:4]:
                extended = np.minimum(extended, _shift(extended, dr, dc, np.inf) + delay)
        top = max(float(self.visits.max()), 1.0)
        channel = smooth(np.sqrt(self.visits / top), 2)
        channel = channel / max(float(channel.max()), 1e-9)
        return {"cover": cover, "hours": np.where(cover > 0.02, extended, np.inf),
                "covered": cover >= 0.5, "channel": channel}


# ---------------------------------------------------------------------------
# The three flows
# ---------------------------------------------------------------------------

def _widths(trace: Trace, area_km2: float, cell_km: float, slope: np.ndarray,
            share_of_reach, least: float = 1.0) -> None:
    """Scale the trace's radii so the flow covers about ``area_km2``:
    first as walked, then once more against what that covered."""
    walked = trace.visits > 0
    if not walked.any():
        return
    for _ in range(3):
        covered = trace.spread(cell_km, 1.0, least)["covered"]
        have = float(covered.sum()) * cell_km ** 2
        # A long flow's area grows about as its width does, a short one's
        # as its width squared: between the two.
        factor = (max(area_km2, 1e-6) / max(have, 1e-6)) ** 0.75
        trace.radius = np.where(walked, np.clip(trace.radius * factor, 0.0, share_of_reach), 0.0)


def lava(ground: np.ndarray, cell_km: float, length_km: float, lava_km3: float, magma: str,
         duration_h: float, seed: int, paths: int = 120) -> Dict[str, Any]:
    """Lava from the vent: tongues down the steepest ground for its reach,
    a channel down the middle of each, a delta where it meets the sea."""
    n = ground.shape[0]
    rng = np.random.default_rng(seed)
    rows = ground.tolist()
    slope = slopes(ground, cell_km)
    relief = float(np.percentile(ground, 95) - np.percentile(ground, 5))
    climb = max(4.0, 0.02 * relief) + LAVA_THICK_M.get(magma, 10.0)
    sea_km = float(np.clip(0.12 * length_km, 0.4, 8.0))
    trace = Trace(n)
    walks: List[List[Tuple[int, int, float]]] = []
    seas: List[Tuple[int, int, float]] = []
    reference = max(float(np.median(slope[ground > 0])) if (ground > 0).any() else 0.02, 0.005)
    # The front races out at first and slows as the flow spreads and
    # crusts: three fifths of its reach in the first third of the eruption.
    front_h = 0.75 * max(duration_h, 1.0)

    def hours_at(km: float) -> float:
        return front_h * (km / max(length_km, 1e-6)) ** 1.6

    c = n // 2
    # Lava leaves the vent down the flank: the way the ground falls over
    # the first kilometres.
    near = max(2, int(round(1.5 / cell_km)))
    patch = smooth(ground, 3)[c - near:c + near + 1, c - near:c + near + 1]
    gy, gx = np.gradient(patch)
    downhill = math.atan2(-float(gy.mean()), -float(gx.mean())) if (gx.any() or gy.any()) else 0.0
    for index in range(paths):
        reach = length_km * float(rng.uniform(0.45, 1.0)) ** 0.6
        angle = downhill + rng.normal(0.0, 0.7)
        path = walk(rows, n, cell_km, (c, c), (math.sin(angle), math.cos(angle)), reach, rng,
                    grade=0.5 * reference, momentum=0.9, jitter=0.4, climb_m=climb,
                    sea_km=sea_km, stop_at_sea=False)

        def radius_at(r, cc, share, sea):
            flat = float(np.clip((reference / max(slope[r, cc], 1e-4)) ** 0.4, 0.5, 2.2))
            taper = 0.3 + 0.7 * math.sqrt(max(0.0, 1.0 - share ** 3))
            return flat * taper * (1.7 if sea else 1.0)

        trace.add(path, radius_at, hours_at)
        walks.append([(r, cc, km) for r, cc, km, _ in path])
        entry = next((step for step in path if step[3]), None)
        if entry is not None:
            seas.append((entry[0], entry[1], hours_at(entry[2])))
    thick = LAVA_THICK_M.get(magma, 10.0)
    least = max(2.0, 0.025 * paths)
    _widths(trace, lava_km3 * 1e9 / thick / 1e6, cell_km, slope, 0.25 * length_km / cell_km, least)
    spread = trace.spread(cell_km, 0.6, least)
    longest = max((w[-1][2] for w in walks), default=0.0)
    return {**spread, "walks": walks, "km": longest, "sea": _entries(seas, n)}


def pyroclastic(ground: np.ndarray, cell_km: float, top_m: float, mu: float, near_km3: float,
                volume_km3: float, duration_h: float, onset_h: float, pulses: int, kmh: float,
                seed: int, per_pulse: int = 40) -> Dict[str, Any]:
    """Pyroclastic flows from a collapsing column, pulse by pulse: each
    pours out in every direction, keeps its heading on the flat and runs
    while its energy line stands above the ground, so it fills the valleys
    in lobes and fans out where they open."""
    n = ground.shape[0]
    rng = np.random.default_rng(seed ^ 0xF10)
    rows = ground.tolist()
    slope = slopes(ground, cell_km)
    reference = max(float(np.median(slope[ground > 0])) if (ground > 0).any() else 0.02, 0.005)
    c = n // 2
    vent = max(float(ground[c, c]), 0.0)
    trace = Trace(n)
    spread = float(np.clip(0.55 + 0.5 * math.log10(max(volume_km3, 0.1)), 0.55, 3.0))
    # A small flow is led by every valley; a great one's momentum carries it
    # straight over the lesser ridges.
    steer = float(np.clip(top_m / 1000.0, 0.5, 4.0))
    # A caldera-forming eruption opens with its column falling all round
    # at once: a ring of flows racing out from the vent.
    ring = volume_km3 >= 10.0
    for pulse in range(pulses):
        start = onset_h + (duration_h - onset_h) * pulse / max(pulses, 1)
        # Each collapse has its own height and leans its own way.
        first = ring and pulse == 0
        top = vent + top_m * (1.0 if first else float(rng.uniform(0.5, 1.0)))
        lean = rng.uniform(-math.pi, math.pi)
        for k in range(per_pulse * (3 if first else 1)):
            # A small collapse pours down one flank; a caldera-forming one
            # from a ring of vents in every direction at once.
            angle = (2 * math.pi * (k + rng.uniform()) / (3 * per_pulse) if first
                     else lean + rng.normal(0.0, spread))
            path = walk(rows, n, cell_km, (c, c), (math.sin(angle), math.cos(angle)),
                        (top - vent) / max(mu, 1e-3) / 1000.0 + 1.0, rng,
                        grade=steer * reference, momentum=1.0, jitter=0.35,
                        energy=(top, mu), stop_at_sea=False, sea_km=1e9)

            def radius_at(r, cc, share, sea):
                # Narrow down the steep upper valleys, broadening into a
                # lobe where the ground opens, rounded at its tip.
                flat = float(np.clip((reference / max(slope[r, cc], 1e-4)) ** 0.5, 0.6, 2.6))
                return flat * (0.35 + 0.9 * share) * math.sqrt(max(0.05, 1.0 - share ** 6))

            trace.add(path, radius_at, lambda km, s=start: s + km / kmh)
    if not (trace.visits > 0).any():
        return {"cover": np.zeros((n, n)), "hours": np.full((n, n), np.inf),
                "covered": np.zeros((n, n), dtype=bool), "channel": np.zeros((n, n)), "km": 0.0}
    walked = np.argwhere(trace.visits > 0)
    reach = float(np.hypot(walked[:, 0] - c, walked[:, 1] - c).max()) * cell_km
    # Valley-ponded ignimbrite lies some metres deep, more for bigger flows.
    # A great sheet spreads thinner and wider, filling the valleys and
    # mantling the ground between them over much of its reach.
    thick = float(np.clip(6.0 * volume_km3 ** 0.25, 2.0, 15.0))
    least = max(2.0, 0.01 * pulses * per_pulse)
    area = min(near_km3 * 1e9 / thick / 1e6, 0.45 * math.pi * reach ** 2)
    _widths(trace, area, cell_km, slope, 0.3 * max(reach, cell_km) / cell_km, least)
    spread = trace.spread(cell_km, kmh, least)
    return {**spread, "km": reach}


def lahars(ground: np.ndarray, cell_km: float, loose: np.ndarray, length_km: float,
           volume_km3: float, start_h: float, kmh: float, seed: int,
           limit: int = 70) -> Dict[str, Any]:
    """Lahars in the rains after: from the heads of the channels under the
    loose ash, down them -- joining, widening as they gather, braiding
    where the valley floor opens -- until their reach or the sea."""
    n = ground.shape[0]
    rng = np.random.default_rng(seed ^ 0x1A4)
    rows = ground.tolist()
    slope = slopes(ground, cell_km)
    land = ground > 0.0
    # Where water gathers: how many cells drain through each, down the
    # steepest way.
    gathered = np.ones(ground.shape)
    padded = np.pad(ground, 1, mode="constant", constant_values=np.inf)
    best = np.zeros(ground.shape)
    to = np.full(ground.shape, -1)
    for k, (dr, dc, length) in enumerate(_STEPS):
        drop = (ground - padded[1 + dr:1 + dr + n, 1 + dc:1 + dc + n]) / length
        better = drop > best
        best = np.where(better, drop, best)
        to = np.where(better, k, to)
    for flat in np.argsort(-ground, axis=None):
        r, c = divmod(int(flat), n)
        k = int(to[r, c])
        if k >= 0:
            dr, dc, _ = _STEPS[k]
            gathered[r + dr, c + dc] += gathered[r, c]
    candidates = loose & land & (gathered >= 3.0) & (to >= 0) & (slope > 0.01)
    sources = np.argwhere(candidates)
    trace = Trace(n)
    if not len(sources):
        return {"cover": np.zeros((n, n)), "hours": np.full((n, n), np.inf),
                "covered": np.zeros((n, n), dtype=bool), "channel": np.zeros((n, n)), "km": 0.0}
    # The heads of the biggest channels under the ash, spread apart.
    weight = gathered[sources[:, 0], sources[:, 1]] * slope[sources[:, 0], sources[:, 1]]
    order = np.argsort(-weight, kind="stable")
    chosen: List[Tuple[int, int]] = []
    apart = max(2.0, 0.04 * n)
    for index in order:
        r, c = map(int, sources[index])
        if all(abs(r - a) + abs(c - b) >= apart for a, b in chosen):
            chosen.append((r, c))
        if len(chosen) >= limit:
            break
    reference = max(float(np.median(slope[land])) if land.any() else 0.02, 0.005)
    width_km = float(np.clip(1.2 * volume_km3 ** 0.25, 0.4, 5.0))
    longest = 0.0
    for (r, c), twin in ((place, twin) for place in chosen for twin in range(3)):
        k = int(to[r, c])
        dr, dc, length = _STEPS[k]
        reach = length_km * float(rng.uniform(0.6, 1.0))
        path = walk(rows, n, cell_km, (r, c), (dr / length, dc / length), reach, rng,
                    grade=0.5 * reference, momentum=0.6, jitter=0.35, climb_m=3.0,
                    sea_km=0.6, stop_at_sea=False)
        if len(path) < 3:
            continue
        longest = max(longest, path[-1][2])

        def radius_at(rr, cc, share, sea):
            flat = float(np.clip((reference / max(slope[rr, cc], 1e-4)) ** 0.5, 0.6, 2.4))
            gather = math.sqrt(min(gathered[rr, cc], 4000.0) / 400.0)
            return (0.5 * width_km / cell_km) * float(np.clip(gather, 0.35, 1.6)) * flat \
                * (0.4 + 0.6 * math.sqrt(max(0.0, 1.0 - share ** 4)))

        trace.add(path, radius_at, lambda km: start_h + km / kmh)
    spread = trace.spread(cell_km, kmh / 4.0)
    return {**spread, "km": longest}


def _entries(seas: Sequence[Tuple[int, int, float]], n: int) -> List[Tuple[int, int, float]]:
    """Where lava met the sea, a few points apart, earliest first."""
    kept: List[Tuple[int, int, float]] = []
    for r, c, h in sorted(seas, key=lambda item: item[2]):
        if all(abs(r - a) + abs(c - b) > max(3, n // 40) for a, b, _ in kept):
            kept.append((r, c, h))
        if len(kept) >= 6:
            break
    return kept
