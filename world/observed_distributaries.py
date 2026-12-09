"""Retain observed alternative channel crossings in the gridded coastal network."""

import numpy as np

from .surface_flow import forest_layers


def select(down, mapped, land, lakes, edges):
    """Select one surveyed branch per split, without recirculating discharge.

    At a coarse-cell crossing keep the arm reaching a distinct outlet before a
    side channel that rejoins the trunk. Within either group use contributing
    area. Width supplies a reproducible split estimate at each retained fork.
    """
    down = down.ravel()
    valid = mapped.ravel() & land.ravel() & ~lakes.ravel() & (down >= 0)
    ends = np.arange(down.size)
    for band in reversed(forest_layers(down)):
        cells = band[down[band] >= 0]
        ends[cells] = ends[down[cells]]
    widths = {(int(s), int(t)): int(width) for s, t, _, width in edges}
    options = sorted(
        (ends[s] == ends[t], -area, s, t, width)
        for s, t, area, width in edges
        if valid[s] and mapped.flat[t] and not lakes.flat[t] and t != down[s]
    )
    extra = {}
    for _, _, src, dst, width in options:
        if src in extra:
            continue
        stack = [int(dst)]
        seen = set(stack)
        for cell in stack:
            if cell == src:
                break
            for other in (down[cell], extra.get(cell, (-1, 0))[0]):
                if other >= 0 and other not in seen:
                    stack.append(other)
                    seen.add(other)
        else:
            primary = widths.get((src, down[src]), width)
            extra[int(src)] = (int(dst), width / (width + primary))
    src = np.array(list(extra), np.intp)
    return src, np.array([extra[s][0] for s in src], np.intp), np.array([extra[s][1] for s in src], float)


def marine_crossings(marine, downstream):
    """Confirm the receiving water along the channel, including its mapped endpoint.

    One cell can straddle the bank of a large river, an island or a lagoon.
    Require a majority of marine samples along the next degree of the
    surveyed watercourse. Never add marine water beyond a surveyed crossing.
    """
    h, w = marine.shape
    sea = marine.ravel()
    down = downstream.ravel()
    at = down.copy()
    seen = np.ones(down.size, np.int16)
    salt = sea.astype(np.int16)
    for _ in range(max(1, round(h / 180)) - 1):
        active = at >= 0
        salt[active] += sea[at[active]]
        seen[active] += 1
        at[active] = down[at[active]]
    return (sea & (2 * salt > seen)).reshape(h, w)
