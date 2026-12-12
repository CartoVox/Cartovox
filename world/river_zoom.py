"""Rivers that find the finer ground as the map zooms in (RD46).

A saved river is a polyline through the world's cells. Zoomed in until a
cell spans hundreds of pixels, its straight legs lay across the finer relief
the tile draws (world/relief_detail.py) as ruled lines. Here each leg longer
than ``MAX_LEG_PX`` on the screen is split at its middle, and the new point
moves sideways to the lowest ground of that finer relief within a quarter of
the leg, again and again until every leg is short. The saved course is the
guide, never left by more than a quarter of a leg; the finer ground decides
the bends within it.

A leg's refinement reads only its two ends, the zoom (``cell_px``) and the
ground, so every tile that draws the same river at the same zoom draws the
same line and neighbouring tiles meet. Drawing only: nothing is saved.
"""

from __future__ import annotations

import numpy as np

#: The longest leg drawn as a straight line, in screen pixels.
MAX_LEG_PX = 10.0
#: How far, as a share of a leg's length, its middle may move sideways.
REACH = 0.25
#: Offsets tried across that reach (odd, so the straight middle is one).
PROBES = 9
#: Metres of height a full sideways move must save before it is taken, per
#: metre of the leg's local relief, so a nearly flat leg stays smooth.
BEND_COST = 0.02
#: Screen pixels between the points of a smoothed leg.
STEP_PX = 4.0
#: Most points one smoothed leg carries.
MAX_SAMPLES = 400
#: Width of the easing, a share of the leg's length (a Gaussian's sigma).
SMOOTH_SHARE = 0.06
#: Halvings at most per saved leg (2 ** 9 = 512 legs from one).
MAX_DEPTH = 9


def ground_sampler(source, cell_px: float):
    """Heights at run coordinates (a cell's centre at ``i + 0.5``) as the
    tile at ``cell_px`` pixels a cell shades them: the saved land heights
    read bilinearly, with the same finer relief laid within each cell's
    envelope. None when the zoom shows no finer relief."""
    from . import relief_detail

    if not relief_detail.shows(cell_px):
        return None
    z = np.asarray(source.land_side, dtype=np.float32)
    low, high = source.land_envelope
    rows, columns = z.shape

    def bilinear(field, gx, gy):
        x0 = np.floor(gx).astype(np.int64)
        y0 = np.clip(np.floor(gy).astype(np.int64), 0, rows - 1)
        y1 = np.clip(y0 + 1, 0, rows - 1)
        fx, fy = gx - np.floor(gx), np.clip(gy - np.floor(gy), 0.0, 1.0)
        xa, xb = x0 % columns, (x0 + 1) % columns
        top = field[y0, xa] * (1 - fx) + field[y0, xb] * fx
        bottom = field[y1, xa] * (1 - fx) + field[y1, xb] * fx
        return top * (1 - fy) + bottom * fy

    def heights(px, py):
        gx = np.asarray(px, dtype=np.float64) - 0.5
        gy = np.asarray(py, dtype=np.float64) - 0.5
        base = bilinear(z, gx, gy)
        lo, hi = bilinear(low, gx, gy), bilinear(high, gx, gy)
        noise = relief_detail.detail(gx, gy, columns, cell_px)
        return relief_detail.add(base, noise, lo, hi, relief_detail.LAND_SHARE), hi - lo

    return heights


def refine_leg(a, b, heights, cell_px: float, depth: int = 0) -> list:
    """Points strictly between ``a`` and ``b`` (run coordinates) that carry
    the leg along the finer ground's low line."""
    a = np.asarray(a, dtype=np.float64)
    b = np.asarray(b, dtype=np.float64)
    delta = b - a
    length = float(np.hypot(*delta))
    if length * cell_px <= MAX_LEG_PX or depth >= MAX_DEPTH or length == 0.0:
        return []
    middle = (a + b) / 2.0
    across = np.array((-delta[1], delta[0])) / length
    offsets = np.linspace(-REACH, REACH, PROBES) * length
    probes = middle + offsets[:, None] * across
    z, relief = heights(probes[:, 0], probes[:, 1])
    z = np.asarray(z, dtype=np.float64)
    # A move must earn its bend: a flat leg's noise alone does not swing it.
    cost = z + BEND_COST * np.maximum(np.asarray(relief, dtype=np.float64), 1.0) \
        * np.abs(offsets) / max(REACH * length, 1e-12)
    if not np.all(np.isfinite(cost)):
        cost = np.where(np.isfinite(cost), cost, np.inf)
        if not np.isfinite(cost).any():
            return []
    point = probes[int(np.argmin(cost))]
    return (refine_leg(a, point, heights, cell_px, depth + 1) + [point]
            + refine_leg(point, b, heights, cell_px, depth + 1))


def refine_run(points, heights, cell_px: float, reach=None) -> np.ndarray:
    """A run with its legs inside ``reach`` (x0, y0, x1, y1 in run
    coordinates, None for all) refined on the finer ground and eased
    through its saved vertices; legs outside it are kept as they are (they
    are clipped by the tile anyway). A leg's curve reads only that leg and
    its two neighbours, so every tile that draws it draws the same one."""
    points = np.asarray(points, dtype=np.float64)
    if heights is None or len(points) < 2:
        return points
    legs = len(points) - 1
    refined = {}

    def leg_line(j):
        if j not in refined:
            inner = refine_leg(points[j], points[j + 1], heights, cell_px)
            refined[j] = np.vstack([points[j], *inner]) if inner else points[j:j + 1]
        return refined[j]

    out = [points[0]]
    for j in range(legs):
        a, b = points[j], points[j + 1]
        if reach is not None:
            # Refined points stay within half a leg of it (a quarter, then
            # an eighth...), so a leg that ends just off the tile can still
            # bend into it.
            pad = 0.5 * float(np.hypot(*(b - a)))
            lo, hi = np.minimum(a, b) - pad, np.maximum(a, b) + pad
            if hi[0] < reach[0] or lo[0] > reach[2] or hi[1] < reach[1] or lo[1] > reach[3]:
                out.append(b)
                continue
        near = range(max(0, j - 1), min(legs, j + 2))
        line = np.vstack([leg_line(k) for k in near] + [points[near[-1] + 1][None]])
        start = sum(len(leg_line(k)) for k in near if k < j)
        stop = start + len(leg_line(j))
        out.extend(eased_leg(line, start, stop, cell_px)[1:])
    return np.asarray(out)


def eased_leg(line, start: int, stop: int, cell_px: float) -> np.ndarray:
    """The leg ``line[start]`` to ``line[stop]`` eased along ``line`` (it and
    its neighbouring legs): resampled every ``STEP_PX`` and smoothed over
    ``SMOOTH_SHARE`` of the leg, its ends held where the saved course puts
    them, so a curve runs on through a saved vertex instead of turning at
    it."""
    step = np.hypot(*np.diff(line, axis=0).T)
    along = np.concatenate(([0.0], np.cumsum(step)))
    s0, s1 = along[start], along[stop]
    length = s1 - s0
    if length <= 0.0 or stop - start < 2 and len(line) < 3:
        return line[start:stop + 1]
    count = int(min(max(length * cell_px / STEP_PX, 3), MAX_SAMPLES))
    h = length / count
    sigma = SMOOTH_SHARE * count
    radius = max(1, int(3 * sigma))
    at = s0 + h * np.arange(-radius, count + radius + 1)
    # Past the run's own ends the line is carried on straight, not folded.
    samples = np.column_stack([np.interp(at, along, line[:, k]) for k in (0, 1)])
    for end, edge, inward in ((at < 0.0, 0, 1), (at > along[-1], -1, -2)):
        if end.any():
            direction = line[edge] - line[inward]
            norm = float(np.hypot(*direction)) or 1.0
            over = np.abs(at[end] - (0.0 if edge == 0 else along[-1]))
            samples[end] = line[edge] + over[:, None] * direction / norm
    kernel = np.exp(-0.5 * (np.arange(-radius, radius + 1) / max(sigma, 1e-6)) ** 2)
    kernel /= kernel.sum()
    eased = np.column_stack([np.convolve(samples[:, k], kernel, mode="valid") for k in (0, 1)])
    t = np.linspace(0.0, 1.0, count + 1)[:, None]
    eased += (1 - t) * (line[start] - eased[0]) + t * (line[stop] - eased[-1])
    return eased


def _junction_candidates(starts, ends, tips, tolerance):
    """Leg and tip indices whose bounding boxes meet, in bounded batches.

    Searching the sorted tips along the wider axis avoids comparing every
    tributary with every leg on Earth. One long leg can span many tips, so
    batch the matches, not the legs, before checking the other axis.
    """
    axis = int(np.argmax(np.ptp(tips, axis=0)))
    other = 1 - axis
    order = np.argsort(tips[:, axis])
    along = tips[order, axis]
    low = np.minimum(starts, ends)
    high = np.maximum(starts, ends)
    begin = np.searchsorted(along + tolerance, low[:, axis])
    stop = np.searchsorted(along - tolerance, high[:, axis], side="right")
    # A flattened list of matches would concatenate order[begin:stop]
    # for each leg. Recover the leg and position without building that list.
    offsets = np.cumsum(stop - begin)
    total = int(offsets[-1]) if offsets.size else 0
    batch = 65536
    for base in range(0, total, batch):
        match = np.arange(base, min(base + batch, total))
        index = np.searchsorted(offsets, match, side="right")
        tip = order[stop[index] - (offsets[index] - match)]
        across = tips[tip, other]
        near = ((low[index, other] <= across + tolerance)
                & (high[index, other] >= across - tolerance))
        yield index[near], tip[near]


def with_junctions(runs) -> list:
    """``runs`` (points, weight) with a vertex added wherever another run
    ends partway along one of their legs, so refining that leg keeps the
    confluence where the tributary meets it."""
    if len(runs) < 2:
        return list(runs)
    starts = np.vstack([points[:-1] for points, _ in runs])
    ends = np.vstack([points[1:] for points, _ in runs])
    owner = np.concatenate([np.full(len(points) - 1, k) for k, (points, _) in enumerate(runs)])
    first = np.concatenate(([0], np.cumsum([len(points) - 1 for points, _ in runs])))
    leg = ends - starts
    length2 = np.maximum((leg * leg).sum(axis=1), 1e-12)
    tips = np.vstack([(points[0], points[-1]) for points, _ in runs])
    extra = {}
    for index, tip in _junction_candidates(starts, ends, tips, 1e-3):
        foreign = owner[index] != tip // 2
        index, tip = index[foreign], tip[foreign]
        t = ((tips[tip] - starts[index]) * leg[index]).sum(axis=1) / length2[index]
        gap = np.hypot(*(starts[index] + t[:, None] * leg[index] - tips[tip]).T)
        keep = (gap < 1e-3) & (t > 1e-3) & (t < 1 - 1e-3)
        for i, at, point in zip(index[keep], t[keep], tip[keep]):
            # Break ties in the original run and endpoint order.
            extra.setdefault(int(i), []).append((float(at), int(point)))
    if not extra:
        return list(runs)
    out = []
    for k, (points, weight) in enumerate(runs):
        legs = [index for index in range(first[k], first[k + 1]) if index in extra]
        if not legs:
            out.append((points, weight))
            continue
        built = [points[0]]
        for j in range(len(points) - 1):
            for _, tip in sorted(extra.get(first[k] + j, [])):
                built.append(np.asarray(tips[tip], dtype=np.float64))
            built.append(points[j + 1])
        out.append((np.asarray(built), weight))
    return out
