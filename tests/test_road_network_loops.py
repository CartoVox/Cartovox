"""The generated road network is a mesh with loops, and its ranks follow traffic."""
import numpy as np

from world import road_network
from world.road_network import candidate_pairs, ranks_by_traffic, traffic


def _ring(count, radius_km=6371.0, spread_deg=8.0):
    angles = np.linspace(0, 2 * np.pi, count, endpoint=False)
    lat = np.radians(spread_deg * np.sin(angles))
    lon = np.radians(spread_deg * np.cos(angles))
    return np.stack([np.cos(lat) * np.cos(lon), np.cos(lat) * np.sin(lon), np.sin(lat)], axis=1)


def test_a_ring_of_towns_is_closed_into_a_loop():
    xyz = _ring(12)
    pairs = candidate_pairs(xyz, np.ones(12, int), major_count=0, radius_km=6371.0,
                            max_link_km=3000.0)
    # A forest of 12 places has 11 roads; the ring's last link closes it,
    # since round the other way is many times the straight line.
    assert len(pairs) >= 12
    degree = np.bincount(np.array(pairs).ravel(), minlength=12)
    assert degree.min() >= 2


def test_loops_respect_ground_and_removed_roads():
    xyz = _ring(12)
    labels = np.ones(12, int)
    labels[6:] = 2
    pairs = candidate_pairs(xyz, labels, major_count=0, radius_km=6371.0, max_link_km=3000.0,
                            removed={(0, 11)})
    assert all(labels[a] == labels[b] for a, b in pairs)
    assert (0, 11) not in pairs


def test_loop_rule_takes_no_road_the_network_already_serves():
    # Three places on a line: the outer pair is served by the middle one at
    # no detour, so no third road.
    lon = np.radians([0.0, 1.0, 2.0])
    xyz = np.stack([np.cos(lon), np.sin(lon), np.zeros(3)], axis=1)
    pairs = candidate_pairs(xyz, np.ones(3, int), major_count=0, radius_km=6371.0,
                            max_link_km=3000.0)
    assert pairs == [(0, 1), (1, 2)]
    assert road_network.LOOP_DETOUR > 1.0


def test_traffic_follows_people_and_distance():
    # A big pair joined through a small town: their traffic rides both roads.
    flow = traffic([(0, 1), (1, 2), (2, 3)], [100.0, 100.0, 100.0], [100000, 1000, 100000, 500])
    assert flow[0] > flow[2] and flow[1] > flow[2]
    ranks = ranks_by_traffic(flow)
    assert ranks[2] == "track"
    assert ranks_by_traffic([]) == []


def test_ranks_split_by_share():
    ranks = ranks_by_traffic(np.arange(20, 0, -1, dtype=float))
    assert ranks.count("trunk") == round(road_network.TRUNK_SHARE * 20)
    assert ranks[:3] == ["trunk"] * 3 and ranks[-1] == "track"
