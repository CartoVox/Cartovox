"""One-way outfalls at the measured ground elevation of a storm drain's bank."""
from dataclasses import replace
import numpy as np

from .depression_hierarchy import SpillJunction, _height_sweep
from .depression_paths import _saddle_contacts


def drainage_hierarchy(elevation, land, area_m2, paved, near, basin_edges):
    """Sweep the two drainage domains with a separate outlet at each bank.

    The natural bank and the drain mouth there have the same real height.
    The mouth joins exterior drainage as soon as the sweep reaches it.
    This lets a town's full hollow spill out without furnishing a route
    back underneath the town for water arriving from the natural side.
    The extra vertices have no storage or catchment on the physical grid.
    """
    bank_edge = paved & ~paved[near] & land.ravel()[near]
    direction, inlet = np.nonzero(bank_edge)
    bank = near[direction, inlet]
    count = land.size
    size = bank.size
    mouth = np.arange(count, count + size)
    outside = mouth + size
    adjacent = np.hstack((basin_edges, np.broadcast_to(mouth, (near.shape[0], size)),
                          np.broadcast_to(outside, (near.shape[0], size))))
    adjacent[direction, inlet] = mouth
    adjacent[0, mouth] = inlet
    adjacent[1, mouth] = outside
    adjacent[0, outside] = mouth
    heights = np.r_[elevation.ravel(), elevation.ravel()[bank], elevation.ravel()[bank]]
    domain = np.r_[land.ravel(), np.ones(size, dtype=bool), np.zeros(size, dtype=bool)]
    areas = np.r_[area_m2.ravel(), np.zeros(2 * size)]
    raw = _height_sweep(heights, domain, areas, adjacent, land.shape)
    physical = np.r_[np.arange(count), bank, bank]
    def cell(index):
        return int(physical[index]) if index >= 0 else -1
    contacts = {}
    for node in raw.nodes:
        if not paved[node.pit] or node.junction < 0:
            continue
        junction = raw.junctions[node.junction]
        if not any(max(inside, plateau) >= count for _, inside, plateau in junction.contacts):
            continue
        paths = []
        for crest, inside in _saddle_contacts(node, junction, domain, heights, adjacent):
            # An outlet has absorbed this transfer as soon as the path
            # reaches its bank. From that cell the natural receiver takes it.
            route = [node.spill_from]
            for step in crest:
                route.append(cell(step))
                if step >= count:
                    break
            else:
                route.append(cell(inside))
                paths.append((tuple(route), len(route) - 2))
                continue
            paths.append((tuple(route), len(route) - 1))
        contacts[node.id] = paths
    nodes = tuple(replace(n, spill_from=cell(n.spill_from), spill_to=cell(n.spill_to))
                  for n in raw.nodes)
    junctions = tuple(SpillJunction(j.level_m, tuple((i, cell(a), cell(b)) for i, a, b in j.contacts))
                      for j in raw.junctions)
    return replace(raw, nodes=nodes, junctions=junctions), contacts
