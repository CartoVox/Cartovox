"""Row-distance reuse preserves the existing scalar flood and its tie order."""
import heapq
import math

import numpy as np
import pytest

from world import divisions, provinces


def _reference(sub, seats, elevation, drainage, lat, radius_km, grid_w, grid_h, wraps):
    """Independent scalar Dijkstra reference, including disconnected islands.

    Each traversed edge evaluates the published division cost directly:
    row-dependent spherical length times destination terrain and seat weight,
    plus the river-entry penalty. Heap tuples retain distance/cell/seat order.
    """
    height, width = sub.shape
    dy = math.pi * radius_km / grid_h
    dx = np.maximum(2 * math.pi * radius_km / grid_w * np.cos(np.radians(lat)), .05 * dy)
    terrain = 1 + 2 * np.clip((elevation - 900) / 1800, 0, 1.5)
    distance = [math.inf] * sub.size
    owner = [-1] * sub.size
    queue = []
    for identity, seat in enumerate(seats):
        cell = seat['wr'] * width + seat['wc']
        if sub.flat[cell] and owner[cell] < 0:
            distance[cell], owner[cell] = 0., identity
            queue.append((0., cell, identity))
    heapq.heapify(queue)
    while queue:
        cost, cell, identity = heapq.heappop(queue)
        if cost > distance[cell] or owner[cell] != identity:
            continue
        row, col = divmod(cell, width)
        for dr, dc in provinces._NEIGHBOURS:
            rr, cc = row + dr, col + dc
            if not 0 <= rr < height:
                continue
            if not 0 <= cc < width:
                if not wraps:
                    continue
                cc %= width
            if not sub[rr, cc]:
                continue
            target = rr * width + cc
            length = math.hypot(dc * .5 * (float(dx[row]) + float(dx[rr])), dr * dy)
            edge = length * float(terrain[rr, cc]) * provinces.SEAT_WEIGHT[min(int(seats[identity]['tier']), 2)]
            if drainage[rr, cc] >= provinces.RIVER_KM2 and drainage[row, col] < provinces.RIVER_KM2:
                edge += provinces.RIVER_PENALTY * dy
            total = cost + edge
            if total < distance[target]:
                distance[target], owner[target] = total, identity
                heapq.heappush(queue, (total, target, identity))
    result = np.asarray(owner, np.int32).reshape(sub.shape)
    for row, col in zip(*np.nonzero(sub & (result < 0))):
        angles = []
        for seat in seats:
            a, b = np.radians(lat[row]), math.radians(lat[seat['wr']])
            delta = np.radians((col - seat['wc']) * 360 / grid_w)
            cosine = np.sin(a) * math.sin(b) + np.cos(a) * math.cos(b) * np.cos(delta)
            angles.append(np.arccos(np.clip(cosine, -1., 1.)))
        result[row, col] = np.argmin(angles)
    return result


@pytest.mark.parametrize('wraps', [False, True])
@pytest.mark.parametrize('case', ['nonuniform-latitude', 'river-ridge', 'disconnected-islands'])
def test_row_distance_reuse_matches_scalar_reference(case, wraps):
    rng = np.random.default_rng(6817)
    shape = 11, 17
    sub = np.ones(shape, bool)
    elevation = rng.uniform(-1200., 7000., shape).astype(np.float32)
    drainage = np.zeros(shape, np.float32)
    lat = np.array([89.99, 83., 64., 42., 18., 1., -12., -39., -63., -84., -89.99])
    seats = [{'wr': 3, 'wc': 1, 'tier': 0}, {'wr': 7, 'wc': 15, 'tier': 2},
             {'wr': 5, 'wc': 8, 'tier': 1}, {'wr': 5, 'wc': 8, 'tier': 0}]
    if case == 'river-ridge':
        drainage[:, 6:8] = provinces.RIVER_KM2
        elevation[:, 10:12] = 4200.
    elif case == 'disconnected-islands':
        sub[:] = False
        sub[2:5, :4] = True
        sub[6:9, -4:] = True
        sub[5, 8] = True
        sub[0, 6:11] = True  # no seat: uses the nearest-seat angular fallback
        sub[-1, 7:10] = True
    expected = _reference(sub, seats, elevation, drainage, lat, 6100., 1440, 720, wraps)
    actual = divisions._flood(sub, seats, elevation, drainage, lat,
                              radius_km=6100., grid_w=1440, grid_h=720, wraps=wraps)
    assert actual.dtype == np.int32
    assert np.array_equal(actual, expected)
    assert (actual[~sub] == -1).all()


def test_equal_distance_seats_keep_original_cell_then_seat_heap_ties():
    sub = np.ones((1, 7), bool)
    seats = [{'wr': 0, 'wc': 0, 'tier': 1}, {'wr': 0, 'wc': 6, 'tier': 1}]
    labels = divisions._flood(sub, seats, np.full(sub.shape, 300., np.float32),
                              np.zeros(sub.shape, np.float32), np.array([0.]),
                              radius_km=6100., grid_w=360, grid_h=180, wraps=False)
    assert labels.tolist() == [[0, 0, 0, 0, 1, 1, 1]]
