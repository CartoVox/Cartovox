"""Native ground for decision-map proxies, sharing Travel's physical barriers.

The proxy friction/assistance equations remain separate from Travel's itinerary
model. They cannot invent a physical connection or a finite unreachable time.
"""
import heapq
import math

import numpy as np

from . import route_kernel
from .progress import checkpoint
from .transport_routing import NativeRouter
from .travel_geometry import TravelGrid

MODEL_VERSION = 2


def spread_proxy(values, passable, radius_km, *, decay_km, floor=.01):
    """Maximum source strength * exp(-native path km / decay_km).

    Taking -log(strength) converts multiplicative decay to a multi-source
    shortest-path problem. Values below the declared display floor become0;
    no influence crosses a forbidden edge, corner, lake or disconnected basin.
    """
    if not math.isfinite(decay_km) or decay_km <= 0 or not 0 < floor < 1:
        raise ValueError('Proxy decay must be positive and floor must lie in (0,1)')
    values = np.asarray(values,dtype=float)
    if values.shape != passable.shape or not np.isfinite(values).all() or np.any((values<0)|(values>1)):
        raise ValueError('Proxy sources must be finite strengths in [0,1] on the native grid')
    router = NativeRouter(passable,radius_km)
    distance = np.full(passable.size,np.inf)
    flat = values.ravel()
    queue = []
    for node in np.flatnonzero(passable & (values>=floor)):
        score = -math.log(float(flat[node]))
        distance[node] = score
        queue.append((score,int(node)))
    limit,width,expanded = -math.log(floor),passable.shape[1],0
    # The same search, compiled (world/route_kernel.py), when it takes it.
    if route_kernel.spread(router, distance, [node for _score, node in queue], decay_km, limit):
        queue = []
    heapq.heapify(queue)
    while queue:
        score,node = heapq.heappop(queue)
        if score != distance[node]:
            continue
        expanded += 1
        if not expanded & 2047:
            checkpoint()
        for rr,cc,km in router.neighbours(*divmod(node,width)):
            other = rr*width+cc
            candidate = score+km/decay_km
            if candidate <= limit and candidate < distance[other]:
                distance[other] = candidate
                heapq.heappush(queue,(candidate,other))
    return np.exp(-distance.reshape(passable.shape))


def marine_access(land, lake, ports, radius_km, reach_km):
    """Reachable quay per marine basin, with exact saved-settlement approaches."""
    marine = ~land & ~lake
    water = NativeRouter(marine, radius_km)
    ground = NativeRouter(land & ~lake, radius_km)
    reach = max(float(reach_km), ground.vertical)
    result = {}
    for port in ports:
        cell = int(port['row']), int(port['col'])
        if not (0 <= cell[0] < land.shape[0] and 0 <= cell[1] < land.shape[1]):
            raise ValueError('A saved port lies outside the terrain grid')
        if marine[cell]:
            result[str(port['id'])] = {int(water.labels[cell]): (0., [cell])}
        else:
            result[str(port['id'])] = ground.shore_access(cell, water.labels, reach)
    return result


def sailing_cost_surface(passable, cell_cost, wind_u, wind_v, current_u,
                         current_v, start, direction, radius_km, *, with_km=False, grid=None):
    """Directional proxy cost and assistance on a native, corner-safe tree.

    Multiple origins represent the nearest reachable quay in each marine
    basin accessible from the named settlement. Land approaches are excluded.
    ``with_km`` adds a fourth plane: the ground km along each cell's
    cheapest way (the reach map, world/travel_reach.py, runs this search
    over any mode's ground).

    ``grid`` a flat world's sheet (world/travel_geometry.py
    ``SheetTravelGrid``) searches its plane: straight steps, and on a sheet
    that is not a torus a twin one closed column wider, so the search, in
    Python or compiled, never steps across the seam.
    """
    if getattr(grid, "plane", False):
        return _sheet_sailing(passable, cell_cost, wind_u, wind_v, current_u, current_v,
                              start, direction, grid, with_km)
    router = NativeRouter(passable, radius_km)
    height, width = passable.shape
    grid = TravelGrid(width, height, radius_km)
    return _sailing(router, grid, passable, cell_cost, wind_u, wind_v, current_u, current_v,
                    start, direction, with_km)


def _sheet_sailing(passable, cell_cost, wind_u, wind_v, current_u, current_v, start,
                   direction, grid, with_km):
    from .transport_routing import PlanarRouter
    from .travel_geometry import SheetTravelGrid
    if grid.wraps:
        return _sailing(PlanarRouter(passable, grid), grid, passable, cell_cost, wind_u, wind_v,
                        current_u, current_v, start, direction, with_km)
    height, width = passable.shape

    def wider(values, fill):
        out = np.full((height, width + 1), fill, dtype=np.asarray(values).dtype)
        out[:, :width] = values
        return out

    twin = SheetTravelGrid(width + 1, height, grid.cell_km, wraps=True)
    closed = wider(passable, False)
    planes = _sailing(PlanarRouter(closed, twin, wrap_rows=False), twin, closed, wider(cell_cost, 1.0),
                      wider(wind_u, 0.0), wider(wind_v, 0.0), wider(current_u, 0.0),
                      wider(current_v, 0.0), start, direction, with_km)
    return tuple(np.ascontiguousarray(plane[:, :width]) for plane in planes)


def _sailing(router, grid, passable, cell_cost, wind_u, wind_v, current_u, current_v, start,
             direction, with_km):
    """:func:`sailing_cost_surface`'s search with ``router`` on ``grid``."""
    height, width = passable.shape
    for values in (cell_cost, wind_u, wind_v, current_u, current_v):
        if values.shape != passable.shape or not np.isfinite(values[passable]).all():
            raise ValueError('Navigation fields must be finite on their native marine grid')
    if np.any(cell_cost[passable] <= 0):
        raise ValueError('Navigation friction must be positive')
    distance = np.full(passable.size, np.inf)
    physical = np.full(passable.size, np.inf)
    wind_total, current_total = np.zeros(passable.size), np.zeros(passable.size)
    starts = [start] if len(start) == 2 and np.isscalar(start[0]) else start
    queue = []
    for row, col in sorted(set(map(tuple, starts))):
        if not passable[row, col]:
            raise ValueError('A sailing origin must be on reachable marine water')
        node = row * width + col
        distance[node] = physical[node] = 0.
        queue.append((0., node))
    heapq.heapify(queue)
    speeds = np.hypot(current_u[passable], current_v[passable])
    current_scale = max(float(np.percentile(speeds, 90.)) if speeds.size else 0., .05)
    # The same search, compiled (world/route_kernel.py), when it takes it.
    searched = route_kernel.sailing(
        router, grid, (cell_cost, wind_u, wind_v, current_u, current_v),
        [node for _score, node in queue], direction, current_scale)
    if searched is not None:
        distance, physical, wind_total, current_total = searched
        queue = []
    expanded = 0
    while queue:
        score, node = heapq.heappop(queue)
        if score != distance[node]:
            continue
        expanded += 1
        if not expanded & 2047:
            checkpoint()
        cell = divmod(node, width)
        for rr, cc, km in router.neighbours(*cell):
            neighbour = rr * width + cc
            other = (rr, cc)
            left, right = (cell, other) if direction == 'outbound' else (other, cell)
            east, north = grid.bearing(left, right)
            wind = max(-1., min(1., (.5*(wind_u[left]+wind_u[right])*east
                + .5*(wind_v[left]+wind_v[right])*north)/12.))
            current = max(-1., min(1., (.5*(current_u[left]+current_u[right])*east
                + .5*(current_v[left]+current_v[right])*north)/current_scale))
            factor = max(.55, min(1.75, 1.-.28*wind-.22*current))
            candidate = score + km*.5*(cell_cost[left]+cell_cost[right])*factor
            if candidate < distance[neighbour]:
                distance[neighbour] = candidate
                physical[neighbour] = physical[node] + km
                wind_total[neighbour] = wind_total[node] + wind*km
                current_total[neighbour] = current_total[node] + current*km
                heapq.heappush(queue,(candidate,neighbour))
    known = np.isfinite(physical) & (physical > 0)
    wind_mean = np.divide(wind_total,physical,out=np.zeros_like(physical),where=known)
    current_mean = np.divide(current_total,physical,out=np.zeros_like(physical),where=known)
    planes = (distance, wind_mean, current_mean) + ((physical,) if with_km else ())
    return tuple(values.reshape(passable.shape) for values in planes)


def land_access_days(passable, cell_cost, seeds, radius_km):
    """Proxy caravan days to a recorded network on exact native ground."""
    router = NativeRouter(passable, radius_km)
    if cell_cost.shape != passable.shape or seeds.shape != passable.shape:
        raise ValueError('Network access inputs must share their native grid')
    if not np.isfinite(cell_cost[passable]).all() or np.any(cell_cost[passable] <= 0):
        raise ValueError('Network access friction must be finite and positive')
    distance = np.full(passable.size,np.inf)
    queue = [(0.,int(node)) for node in np.flatnonzero(seeds & passable)]
    for _,node in queue:
        distance[node] = 0.
    heapq.heapify(queue)
    width, expanded = passable.shape[1], 0
    while queue:
        score,node = heapq.heappop(queue)
        if score != distance[node]:
            continue
        expanded += 1
        if not expanded & 2047:
            checkpoint()
        row,col = divmod(node,width)
        for rr,cc,km in router.neighbours(row,col):
            other = rr*width+cc
            candidate = score+km*.5*(cell_cost[row,col]+cell_cost[rr,cc])
            if candidate < distance[other]:
                distance[other] = candidate
                heapq.heappush(queue,(candidate,other))
    return distance.reshape(passable.shape)/24.
